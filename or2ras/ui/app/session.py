"""One .ork being converted in the window: the answers so far and the next question.

The converter asks its questions from deep inside one call (Resolver.ask), which suits a terminal but not a window.
So the window re-runs the whole conversion after every answer (30-130 ms on the examples, ~0.9 s at worst): the
answers so far go in as overrides, and the first question without an answer stops the run by raising Pending. The
run that raises nothing is the finished conversion. Previews are the same trick with one more answer filled in and
every later question taking its recommendation. Decision ids are stable across re-runs (steps.common._Ids), which is
what makes this work. Same converter, same questions, same log as the command line; nothing is converted twice
differently.
"""

from __future__ import annotations

from pathlib import Path

from ...convert import ConversionError, ConversionResult, convert_file
from ...decisions import Decision, DecisionError, Resolver
from ...issues import IssueLog
from ...ork import OrkRocket, load


class Pending(Exception):
    """The first question that has no answer yet (not a ValueError, so nothing in the converter swallows it)."""

    def __init__(self, decision: Decision, limit: float | None = None):
        super().__init__(decision.id)
        self.decision = decision
        # upper bound for a number question (Resolver.ask_number), None for a pick-one question
        self.limit = limit


class StepResolver(Resolver):
    """Answers from the window's overrides; stops at the first question the user has not answered."""

    def ask(self, d: Decision) -> str:
        # a one-choice question is never asked, as at the command line
        if d.id not in self.overrides and d.asked:
            raise Pending(d)
        key = super().ask(d)
        if d.id in self.overrides:
            d.source = "user"  # answered in the window: the log says "answered at the prompt"
        return key

    def ask_number(self, d: Decision, limit: float) -> float | None:
        d.numeric = True  # set by super() too, but the window needs it before that
        if d.id not in self.overrides:
            raise Pending(d, limit)
        value = super().ask_number(d, limit)
        d.source = "user"
        return value


class Session:
    """The answers given for one file, in order, so Back can undo the last one."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        # parsed once for the OpenRocket view; OrkError / OSError / ValueError go to the caller
        self.rocket: OrkRocket = load(self.path, IssueLog(echo=False))
        self.answers: dict[str, str] = {}
        self.order: list[str] = []
        self.result: ConversionResult | None = None

    def _convert(self, resolver: Resolver) -> ConversionResult:
        # a fresh parse every run: the converter is free to annotate the tree it is given
        return convert_file(self.path, resolver, IssueLog(echo=False))

    def next(self) -> Pending | None:
        """The next question, or None when every question is answered (then self.result is the conversion)."""
        try:
            self.result = self._convert(StepResolver("recommended", dict(self.answers)))
        except Pending as p:
            self.result = None
            return p
        return None

    def take_recommended(self) -> None:
        """Answer every question still open with its recommendation (the window's "Use recommended for the rest")."""
        self.result = self._convert(Resolver("recommended", dict(self.answers)))
        for d in self.result.decisions:  # what the user picked stays "answered at the prompt" in the log
            if d.id in self.answers:
                d.source = "user"

    def answer(self, decision_id: str, key: str) -> None:
        if decision_id not in self.answers:
            self.order.append(decision_id)
        self.answers[decision_id] = key

    def back(self) -> tuple[str, str] | None:
        """Forget the last answer and return it (id, key), so the window can show it selected; None if none."""
        if not self.order:
            return None
        did = self.order.pop()
        return did, self.answers.pop(did)

    def preview(self, decision_id: str, key: str) -> ConversionResult | str:
        """The conversion if this answer were given (later questions take their recommendation), or why not."""
        try:
            return self._convert(Resolver("recommended", {**self.answers, decision_id: key}))
        except (ConversionError, DecisionError, ValueError) as e:
            return f"This choice cannot be converted: {e}"

    def asked(self) -> int:
        return len(self.order)

"""Choices an engineer must make when OpenRocket and RASAero cannot represent the same thing.

Every decision has a recommended option. Modes:
- ``interactive``: ask in the terminal (Enter takes the recommendation);
- ``recommended``: take every recommendation silently (``--yes``);
- ``overrides``: ``{decision_id: choice_key}`` always wins, in either mode.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Choice:
    key: str
    label: str
    detail: str = ""


@dataclass
class Decision:
    id: str  # stable id usable with --choice id=key
    title: str
    why: str  # why no exact conversion exists
    choices: list[Choice]
    recommended: str
    chosen: str | None = None
    source: str = ""  # "recommended" | "user" | "override"

    def __post_init__(self) -> None:
        keys = [c.key for c in self.choices]
        assert len(keys) == len(set(keys)), f"duplicate choice keys in {self.id}"
        assert self.recommended in keys, f"{self.id}: recommended {self.recommended!r} not in {keys}"

    def choice(self, key: str) -> Choice:
        return next(c for c in self.choices if c.key == key)


class DecisionError(ValueError):
    pass


@dataclass
class Resolver:
    mode: str = "interactive"
    overrides: dict[str, str] = field(default_factory=dict)
    input_fn: object = None  # injectable for tests
    out: object = None
    made: list[Decision] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.mode not in ("interactive", "recommended"):
            raise DecisionError(f"unknown mode {self.mode!r}")
        self._used_overrides: set[str] = set()
        self._eof = False

    def ask(self, d: Decision) -> str:
        keys = [c.key for c in d.choices]
        if d.id in self.overrides:
            key = self.overrides[d.id]
            if key not in keys:
                raise DecisionError(f"--choice {d.id}={key}: valid keys are {', '.join(keys)}")
            d.chosen, d.source = key, "override"
            self._used_overrides.add(d.id)
        elif self.mode == "recommended" or len(d.choices) == 1:
            d.chosen, d.source = d.recommended, "recommended"
        else:
            d.chosen, d.source = self._prompt(d), "user"
        self.made.append(d)
        return d.chosen

    def unused_overrides(self) -> list[str]:
        return sorted(set(self.overrides) - self._used_overrides)

    def _prompt(self, d: Decision) -> str:
        out = self.out or sys.stderr
        read = self.input_fn or input
        if self._eof:
            return d.recommended
        if self.input_fn is None and not sys.stdin.isatty():
            print(f"[DECIDE] {d.title}: no terminal, taking recommended '{d.recommended}'", file=out)
            return d.recommended
        print("", file=out)
        print(f"== DECISION [{d.id}] {d.title}", file=out)
        print(f"   {d.why}", file=out)
        for n, c in enumerate(d.choices, 1):
            star = "  (recommended)" if c.key == d.recommended else ""
            print(f"   {n}) {c.label}{star}", file=out)
            if c.detail:
                print(f"      {c.detail}", file=out)
        default_n = [c.key for c in d.choices].index(d.recommended) + 1
        for _ in range(5):
            try:
                ans = str(read(f"   choose 1-{len(d.choices)} [Enter = {default_n}]: ")).strip()
            except EOFError:  # input closed mid-run (piped answers ran out): stop asking
                self._eof = True
                print(f"\n   input closed: taking recommended '{d.recommended}' here and for every later decision",
                      file=out)
                return d.recommended
            if ans == "":
                return d.recommended
            if ans.isdigit() and 1 <= int(ans) <= len(d.choices):
                return d.choices[int(ans) - 1].key
            if ans in [c.key for c in d.choices]:
                return ans
            print("   not a valid choice", file=out)
        print(f"   too many invalid answers, taking recommended '{d.recommended}'", file=out)
        return d.recommended

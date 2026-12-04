"""Choices an engineer must make when OpenRocket and RASAero cannot represent the same thing.

Every decision has a recommended option. The command line asks (``interactive``; Enter takes the recommendation,
``all`` takes it for every remaining choice) unless started with ``--yes`` (``recommended``: nothing is asked).
``overrides`` ({decision_id: choice_key}) answer single questions for tests and scripts.
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Choice:
    key: str
    label: str
    detail: str = ""


@dataclass(frozen=True)
class Custom:
    """A typed value a pick-one question also takes (the window's dropdown, ``prefix<value>`` at the prompt).

    The answer's key is ``prefix`` + the number (``ramp22.5``), so the converter reads it like a listed key.
    `presets` fill the dropdown. `rise` > 0 means the value is a cone angle over that rise (in): the window
    then also takes the cone's length, length = rise / tan(angle), held to `cap` (the longest cone the
    converter writes, in).
    """

    label: str  # e.g. "Cone angle"
    unit: str  # e.g. "deg"
    lo: float
    hi: float
    prefix: str
    presets: tuple[float, ...] = ()
    rise: float = 0.0
    cap: float = math.inf

    def length(self, value: float) -> float:
        """The cone length (in) the converter writes for angle `value`: rise / tan(value), at most `cap`."""
        return min(self.rise / math.tan(math.radians(value)), self.cap)

    def key(self, text: str) -> str | None:
        """The answer key for `text` (``ramp22.5`` or ``22.5``) when its number is in [lo, hi], else None."""
        try:
            v = float(text.strip().removeprefix(self.prefix))
        except ValueError:
            return None
        return f"{self.prefix}{v:g}" if math.isfinite(v) and self.lo <= v <= self.hi else None

    def cone(self, value: float) -> str:
        """' cone (2.20 in)', or ' cone, held to 57 deg (0.38 in)' when `cap` makes it steeper than `value`."""
        n = self.length(value)
        if n < self.rise / math.tan(math.radians(value)) - 1e-9:
            return f" cone, held to {math.degrees(math.atan(self.rise / n)):.0f} deg ({n:.2f} in)"
        return f" cone ({n:.2f} in)"

    def label_of(self, value: float) -> str:
        cone = self.cone(value) if self.rise > 0 else ""
        return f"{value:g} {self.unit}{cone}, custom"


@dataclass
class Decision:
    id: str  # stable id, the key in Resolver.overrides
    title: str
    why: str  # why no exact conversion exists
    choices: list[Choice]
    recommended: str
    chosen: str | None = None
    source: str = ""  # "recommended" | "user" | "override"
    # A number question (Resolver.ask_number): no recommendation, `recommended`
    # is only the "unknown" answer that Enter gives
    numeric: bool = False
    # A number question's value read from the source file (as text, inches): taken by Enter and the
    # ``recommended`` mode instead of unknown. Empty when the file has none (OpenRocket 26.11 nozzle exit)
    suggested: str = ""
    # A pick-one question that also takes a typed value (fin can shoulder angle)
    custom: Custom | None = None

    def __post_init__(self) -> None:
        keys = [c.key for c in self.choices]
        assert len(keys) == len(set(keys)), f"duplicate choice keys in {self.id}"
        assert self.recommended in keys, (
            f"{self.id}: recommended {self.recommended!r} not in {keys}"
        )

    @property
    def asked(self) -> bool:
        """Whether the user is asked: more than one choice, or a typed value is also taken."""
        return len(self.choices) > 1 or self.custom is not None

    def choice(self, key: str) -> Choice:
        return next(c for c in self.choices if c.key == key)

    def take_custom(self, ans: str) -> str | None:
        """The key of a typed custom answer, added to choices so the log lists it; None if not one."""
        key = self.custom.key(ans) if self.custom else None
        if key is not None and key not in [c.key for c in self.choices]:
            self.choices.append(Choice(key, self.custom.label_of(float(key.removeprefix(self.custom.prefix)))))
        return key


class DecisionError(ValueError):
    pass


def _positive(text: str) -> float | None:
    """The number in `text` if it is finite and above 0, else None."""
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


# Wrong answers allowed at one prompt before it gives up and takes the default
MAX_TRIES = 5


@dataclass
class Resolver:
    """Answers the converter's questions and keeps every Decision it made (`made`, for the log).

    ``interactive`` asks at the terminal; ``recommended`` takes every
    recommendation without asking. ``overrides`` ({decision id: key}) answer
    single questions for tests and scripts. Once the input closes, nothing more is asked.
    """

    mode: str = "interactive"
    overrides: dict[str, str] = field(default_factory=dict)
    input_fn: object = None  # injectable for tests
    out: object = None
    made: list[Decision] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.mode not in ("interactive", "recommended"):
            raise DecisionError(f"unknown mode {self.mode!r}")
        self._eof = False

    def ask(self, d: Decision) -> str:
        """Answer d (override, then mode, then the prompt) and return the chosen key.

        A question with one choice is never asked.
        """
        keys = [c.key for c in d.choices]
        if d.id in self.overrides:
            key = self.overrides[d.id]
            if key not in keys and d.take_custom(key) is None:
                raise DecisionError(
                    f"choice {d.id}={key}: valid keys are {', '.join(keys)}"
                )
            d.chosen, d.source = key, "override"
        elif self.mode == "recommended" or not d.asked:
            d.chosen, d.source = d.recommended, "recommended"
        else:
            # "user" unless the prompt falls back to the recommendation (it then sets the source)
            d.source = "user"
            d.chosen = self._prompt(d)
        self.made.append(d)
        return d.chosen

    def ask_number(self, d: Decision, limit: float) -> float | None:
        """Ask for a positive number up to `limit`; None when it is unknown.

        There is no recommendation: Enter, a closed input, no terminal and the
        ``recommended`` mode all mean unknown (d.recommended, its only choice).
        A number given is added to d.choices so the log lists it like any answer.
        An override is the number as text, or the unknown key.
        """
        d.numeric = True
        if d.id in self.overrides:
            ans, d.source = self.overrides[d.id], "override"
            # Script input: only parsed, the limit is left to the GUI-rule check
            value = None if ans == d.recommended else _positive(ans)
            if ans != d.recommended and value is None:
                raise DecisionError(f"choice {d.id}={ans}: give a number > 0 or {d.recommended}")
        elif self.mode == "recommended":
            value, d.source = _positive(d.suggested), "recommended"
        else:
            d.source = "user"
            value = self._prompt_number(d, limit)
        if value is None:
            d.chosen = d.recommended
        else:
            d.chosen = f"{value:g}"
            if d.chosen not in [c.key for c in d.choices]:
                d.choices.append(Choice(d.chosen, f"{value:g} in"))
        self.made.append(d)
        return value

    def _can_ask(self, d: Decision, fallback: str) -> bool:
        """False, with d marked as recommended, once the input has closed or when there is no terminal.

        `fallback` says what is taken instead; it ends the "[DECIDE] ... no terminal" line.
        """
        if not self._eof and (self.input_fn is not None or sys.stdin.isatty()):
            return True
        if not self._eof:
            print(f"[DECIDE] {d.title}: no terminal, {fallback}", file=self.out or sys.stderr)
        d.source = "recommended"
        return False

    def _prompt_number(self, d: Decision, limit: float) -> float | None:
        """Print d and read a number in (0, limit]; None for Enter or no usable answer."""
        given = _positive(d.suggested)
        if not self._can_ask(d, f"taking {d.suggested} in from the file" if given else "left unknown"):
            return given
        out = self.out or sys.stderr
        read = self.input_fn or input
        print("", file=out)
        print(f"== QUESTION [{d.id}] {d.title}", file=out)
        print(f"   {d.why}", file=out)
        enter = f"{d.suggested} in, from the file" if given else "unknown, written as 0"
        for _ in range(MAX_TRIES):
            try:
                ans = str(read(f"   inches, at most {limit:.3f} [Enter = {enter}]: ")).strip()
            except EOFError:  # input closed mid-run: stop asking
                self._eof = True
                print("\n   input closed: " + ("kept the file's value" if given else "left unknown"), file=out)
                d.source = "recommended"
                return given
            if ans == "":
                d.source = "recommended" if given else d.source
                return given
            if ans == d.recommended:
                return None
            value = _positive(ans)
            # Equal is allowed; wider makes RAS's power-on base drag negative (G12)
            if value is not None and value <= limit + 1e-9:
                return value
            print(f"   give a number above 0 and at most {limit:.3f}", file=out)
        print("   too many invalid answers, left unknown", file=out)
        d.source = "recommended"
        return None

    def _prompt(self, d: Decision) -> str:
        """Print d with numbered choices and read the answer: a number, a key, or Enter."""
        if not self._can_ask(d, f"taking recommended '{d.recommended}'"):
            return d.recommended
        out = self.out or sys.stderr
        read = self.input_fn or input
        print("", file=out)
        print(f"== DECISION [{d.id}] {d.title}", file=out)
        print(f"   {d.why}", file=out)
        for n, c in enumerate(d.choices, 1):
            star = "  (recommended)" if c.key == d.recommended else ""
            print(f"   {n}) {c.label}{star}", file=out)
            if c.detail:
                print(f"      {c.detail}", file=out)
        if d.custom:
            cu = d.custom
            print(f"   or type {cu.prefix}<{cu.label.lower()}> for any {cu.lo:g}-{cu.hi:g} {cu.unit}", file=out)
        default_n = [c.key for c in d.choices].index(d.recommended) + 1
        for _ in range(MAX_TRIES):
            try:
                prompt = f"   choose 1-{len(d.choices)} [Enter = {default_n}, all = recommended for the rest]: "
                ans = str(read(prompt)).strip()
            except EOFError:  # input closed mid-run (piped answers ran out): stop asking
                self._eof = True
                print(
                    f"\n   input closed: taking recommended '{d.recommended}' here and for every later decision",
                    file=out,
                )
                d.source = "recommended"
                return d.recommended
            if ans == "":
                return d.recommended
            # isdecimal, not isdigit: "²" is a digit that int() cannot read (audit M17)
            if ans.isdecimal() and 1 <= int(ans) <= len(d.choices):
                return d.choices[int(ans) - 1].key
            if ans in [c.key for c in d.choices]:
                return ans
            if d.custom and ans.startswith(d.custom.prefix) and d.take_custom(ans):
                return d.take_custom(ans)
            # Escape hatch for a long design: stop asking and take every recommendation from here on (the log
            # still lists each one). Checked after the keys so a choice that is itself called "all" still wins
            if ans.lower() == "all":
                self.mode = "recommended"
                print("   taking the recommended answer here and for every later choice", file=out)
                d.source = "recommended"
                return d.recommended
            print("   not a valid choice", file=out)
        print(
            f"   too many invalid answers, taking recommended '{d.recommended}'",
            file=out,
        )
        d.source = "recommended"
        return d.recommended

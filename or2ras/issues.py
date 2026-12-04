"""Warnings collected during a conversion, ranked by how much they can change RASAero's answer."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field

LEVELS = ("info", "warn", "major", "error")  # error = output would be wrong or unusable
IMPACTS = ("none", "minor", "drag", "stability", "drag+stability", "descent", "flight sim")


@dataclass
class Issue:
    """One warning: how bad it is, which part it is about, and what it changes in RASAero."""

    level: str
    component: str
    message: str
    impact: str = "none"  # what the compromise affects in RASAero's results
    fix: str = ""  # what the engineer can do about it

    def __post_init__(self) -> None:
        assert self.level in LEVELS, self.level
        assert self.impact in IMPACTS, self.impact

    def line(self) -> str:
        """The issue as one log line (plus an indented fix line when there is a fix)."""
        # padded to 5 so the messages line up: [INFO ] / [WARN ] / [MAJOR] / [ERROR]
        tag = f"{self.level.upper():<5}"
        out = f"[{tag}] {self.component}: {self.message}"
        if self.impact != "none":
            out += f" (affects: {self.impact})"
        if self.fix:
            out += f"\n         -> {self.fix}"
        return out


@dataclass
class IssueLog:
    """Every issue of one conversion, in the order found; non-info ones are also printed as they happen."""

    issues: list[Issue] = field(default_factory=list)
    echo: bool = True  # print warnings to the terminal as they happen
    stream: object = None

    def add(self, level: str, component: str, message: str, impact: str = "none", fix: str = "") -> Issue:
        issue = Issue(level, component, message, impact, fix)
        self.issues.append(issue)
        if self.echo and level != "info":
            print(issue.line(), file=self.stream or sys.stderr)
        return issue

    def count(self, level: str) -> int:
        return sum(1 for i in self.issues if i.level == level)

    def worst(self) -> str | None:
        """The highest level present (error > major > warn > info), or None for no issues."""
        present = [i.level for i in self.issues]
        for level in reversed(LEVELS):
            if level in present:
                return level
        return None

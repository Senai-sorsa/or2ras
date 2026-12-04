"""Plain-text conversion log written next to every .CDX1. What does not transfer comes first, in a box (user
11-30: warnings on top, like OpenRocket's export-issues dialog); then which RAS configuration to analyse, what
became what, every choice with its reason and alternatives, and last the info notes."""

from __future__ import annotations

import textwrap

from .decisions import Decision
from .issues import IssueLog

SECTIONS = (  # issue level -> heading in the log
    ("error", "ERRORS - the output will not analyse correctly"),
    ("major", "MAJOR CHANGES - features dropped or geometry changed noticeably"),
    ("warn", "SIMPLIFICATIONS AND MINOR INACCURACIES"),
    ("info", "NOTES - exact or harmless conversions, explained"),
)
# Everything above info is something that does not transfer as drawn; it goes in the box at the top
BOXED = ("error", "major", "warn")


# How each answer was given, appended after "recommended" / "NOT the recommended ..."
ANSWERED_BY = {"user": "; answered at the prompt", "override": "; set in code"}


def _wrap(text: str, indent: str) -> list[str]:
    """`text` as lines of at most 110 characters; continuation lines are indented 2 more."""
    return textwrap.wrap(
        " ".join(str(text).split()),
        110,
        initial_indent=indent,
        subsequent_indent=indent + "  ",
        break_on_hyphens=False,
        break_long_words=False,
    ) or [indent]


def render_log(
    source: str,
    out: str,
    issues: IssueLog,
    decisions: list[Decision] = (),
    mapping: list[tuple[str, str]] = (),
    config: str = "",
) -> str:
    """The log text: header, the boxed "does not transfer" issues worst first, part mapping, choices, notes."""
    counts = ", ".join(f"{issues.count(lv)} {lv}" for lv, _ in SECTIONS)
    L = [
        f"or2ras conversion log: {source} -> {out}",
        f"summary: {counts}, {len(decisions)} choices",
    ]
    if config:
        line = f"analyse in RASAero as: {config}"
        if config == "stack":
            line += " (Booster parts attached: pick the full stack)"
        L.append(line)
    L.append("")
    # user 12-03: each warning in its own box, worst first, like OpenRocket's warning list (a text file has no
    # yellow or red, so the box's top edge names the level)
    boxed = sorted((i for i in issues.issues if i.level in BOXED), key=lambda i: BOXED.index(i.level))
    if boxed:
        L += [f"WARNINGS ({len(boxed)}) - read these before using RASAero's numbers"]
        for i in boxed:
            L += _box(i)
        L.append("")
    if mapping:
        L += ["PART MAPPING (converted part <- source component)"]
        L += [f"  {i:>2}. {ras} <- {src}" for i, (ras, src) in enumerate(mapping, 1)]
        L.append("")
    if decisions:
        L += ["CHOICES (re-run to answer differently)"]
        for d in decisions:
            if d.numeric and d.suggested:
                how = "from the OpenRocket file" if d.chosen == d.suggested else f"the file gives {d.suggested}"
            elif d.numeric:
                how = "no recommendation"
            elif d.chosen == d.recommended:
                how = "recommended"
            else:
                how = f"NOT the recommended '{d.recommended}'"
            L += _wrap(f"{d.id}: {d.title}", "  ")
            by = ANSWERED_BY.get(d.source, "")
            L += _wrap(f"-> {d.chosen}: {d.choice(d.chosen).label} ({how}{by})", "     ")
            L += _wrap(f"why: {d.why}", "     ")
            # The alternatives not taken, so the log shows what a re-run could pick
            for c in d.choices:
                if c.key == d.chosen:
                    continue
                alt = f"or {c.key}: {c.label}"
                if c.detail:
                    alt += f" - {c.detail}"
                L += _wrap(alt, "     ")
        L.append("")
    notes = _issue_lines(issues, ("info",), "")
    if notes:
        L += notes + [""]
    return "\n".join(L)


BOX_W = 104  # inside width of a warning box
TAG = {"error": "ERROR", "major": "MAJOR", "warn": "WARNING"}


def _box(i) -> list[str]:
    """One issue as an ASCII rectangle: level on the top edge, message (and fix) inside."""
    line = f"{i.component}: {i.message}" + (f" [affects {i.impact}]" if i.impact != "none" else "")
    body = textwrap.wrap(" ".join(line.split()), BOX_W, break_on_hyphens=False, break_long_words=False)
    if i.fix:
        body += textwrap.wrap(" ".join(f"fix: {i.fix}".split()), BOX_W - 2, initial_indent="  ",
                              subsequent_indent="  ", break_on_hyphens=False, break_long_words=False)
    top = f"+-- {TAG[i.level]} "
    return [top + "-" * (BOX_W + 4 - len(top) - 1) + "+"] + [f"| {b:<{BOX_W}} |" for b in body]         + ["+" + "-" * (BOX_W + 2) + "+"]


def _issue_lines(issues: IssueLog, levels: tuple[str, ...], pre: str) -> list[str]:
    """A heading per level that has issues, then each issue with what it affects and its fix. `pre` starts every
    line (the box border)."""
    L = []
    for lv, head in SECTIONS:
        items = [i for i in issues.issues if i.level == lv]
        if lv not in levels or not items:
            continue
        if L:
            L.append(pre.rstrip())
        L += [f"{pre}{head} ({len(items)})"]
        for i in items:
            line = f"- {i.component}: {i.message}"
            if i.impact != "none":
                line += f" [affects {i.impact}]"
            L += _wrap(line, pre + "  ")
            if i.fix:
                L += _wrap(f"fix: {i.fix}", pre + "      ")
    return L

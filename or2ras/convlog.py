"""Plain-text conversion log written next to every output: what became what, every choice, and every
simplification, inaccuracy or dropped feature, worst first. The .report.md is the readable summary; this is the
complete record."""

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


def _wrap(text: str, indent: str) -> list[str]:
    return textwrap.wrap(" ".join(str(text).split()), 110, initial_indent=indent, subsequent_indent=indent + "  ",
                         break_on_hyphens=False, break_long_words=False) or [indent]


def render_log(source: str, out: str, issues: IssueLog, decisions: list[Decision] = (),
               mapping: list[tuple[str, str]] = ()) -> str:
    counts = ", ".join(f"{issues.count(lv)} {lv}" for lv, _ in SECTIONS)
    L = [f"or2ras conversion log: {source} -> {out}", f"summary: {counts}, {len(decisions)} choices", ""]
    if mapping:
        L += ["PART MAPPING (converted part <- source component)"]
        L += [f"  {i:>2}. {ras} <- {src}" for i, (ras, src) in enumerate(mapping, 1)]
        L.append("")
    if decisions:
        L += ["CHOICES (re-run with --choice ID=KEY to change one)"]
        for d in decisions:
            how = "recommended" if d.chosen == d.recommended else f"NOT the recommended '{d.recommended}'"
            L += _wrap(f"{d.id}: {d.title}", "  ")
            by = {"user": "; answered at the prompt", "override": "; set with --choice"}.get(d.source, "")
            L += _wrap(f"-> {d.chosen}: {d.choice(d.chosen).label} ({how}{by})", "     ")
        L.append("")
    for lv, head in SECTIONS:
        items = [i for i in issues.issues if i.level == lv]
        if not items:
            continue
        L += [f"{head} ({len(items)})"]
        for i in items:
            L += _wrap(f"- {i.component}: {i.message}" + (f" [affects {i.impact}]" if i.impact != "none" else ""), "  ")
            if i.fix:
                L += _wrap(f"fix: {i.fix}", "      ")
        L.append("")
    return "\n".join(L)

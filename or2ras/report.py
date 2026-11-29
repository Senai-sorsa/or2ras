"""Human-readable conversion report (Markdown) written next to the .CDX1."""

from __future__ import annotations

from .convert import ConversionResult
from .issues import LEVELS


def cell(x) -> str:
    """Text safe inside a Markdown table cell (OpenRocket names are free text)."""
    return " ".join(str(x).split()).replace("|", "\\|")


def render(res: ConversionResult, source: str, out_path: str, compare_rows: list[dict] | None = None) -> str:
    d, L = res.design, []
    L += [f"# or2ras conversion report: {source}", "",
          f"- output: `{out_path}`",
          f"- RASAero configuration to analyse: **{res.config}**"
          + (" (Booster parts attached: pick the full stack in RASAero)" if res.config == "stack" else ""),
          f"- surface: {d.surface}; turbulence: {'on (fully turbulent, like OpenRocket)' if d.turbulence else 'off'}",
          "- result: " + ("OK" if res.ok else "**ERRORS - the file will not analyse correctly**"), ""]
    counts = ", ".join(f"{res.issues.count(lv)} {lv}" for lv in reversed(LEVELS))
    L += ["## Summary", "", counts, ""]

    L += ["## Part mapping", "", "| # | RAS part | length in | dia in | fins | from OpenRocket |", "|---|---|---|---|---|---|"]
    for i, p in enumerate(d.parts, 1):
        fin = (f"{p.fin.count}x root {p.fin.chord:.3f} span {p.fin.span:.3f} {p.fin.airfoil}" if p.fin else "")
        L.append(f"| {i} | {p.kind} | {p.length:.3f} | {p.diameter:.3f} | {fin} | {cell(p.source)} |")
    L.append("")

    if res.decisions:
        L += ["## Decisions", "", "Re-run with `--choice ID=KEY` to change any of these.", "",
              "| id | chosen | recommended | how | question |", "|---|---|---|---|---|"]
        for x in res.decisions:
            L.append(f"| `{cell(x.id)}` | {x.chosen} | {x.recommended} | {x.source} | {cell(x.title)} |")
        L.append("")
        for x in res.decisions:
            L += [f"### `{x.id}`", "", x.why, ""]
            for c in x.choices:
                mark = " **(chosen)**" if c.key == x.chosen else ""
                rec = " (recommended)" if c.key == x.recommended else ""
                L.append(f"- `{c.key}`: {c.label}{rec}{mark}" + (f" - {c.detail}" if c.detail else ""))
            L.append("")

    for lv in reversed(LEVELS):
        items = [i for i in res.issues.issues if i.level == lv]
        if items:
            L += [f"## {lv.upper()} ({len(items)})", ""]
            for i in items:
                imp = f" *(affects {i.impact})*" if i.impact != "none" else ""
                L.append(f"- **{i.component}**: {i.message}{imp}" + (f"  \n  fix: {i.fix}" if i.fix else ""))
            L.append("")

    if compare_rows:
        L += compare_table(compare_rows)
    return "\n".join(L)


def compare_table(rows: list[dict]) -> list[str]:
    L = ["## OpenRocket vs RASAero (for understanding, not a pass/fail)", "",
         "RAS fin 'friction' includes blunt-edge pressure drag and OR's does not: compare total CD only. "
         "Above about M1.5 OpenRocket's fin lift is half of linear theory (#36), so supersonic CNa/CP differ "
         "by model, not by conversion.", "",
         "| Mach | OR CD | RAS CD | OR CNa | RAS CNa | OR CP in | RAS CP in |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['mach']:.2f} | {r['or_cd']:.3f} | {r['ras_cd']:.3f} | {r['or_cna']:.2f} | "
                 f"{r['ras_cna']:.2f} | {r['or_cp_in']:.2f} | {r['ras_cp_in']:.2f} |")
    return L + [""]

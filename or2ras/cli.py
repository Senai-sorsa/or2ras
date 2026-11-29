"""python -m or2ras rocket.ork|design.CDX1 [-o out] [--yes] [--choice id=key ...] [--nozzle-in X] [--compare] [--quiet]

Writes the output, <out>.log (every choice, simplification, inaccuracy and dropped feature) and <out>.report.md.

Exit codes: 0 converted, 1 converted with errors (or the input could not be read), 2 bad usage / bad --choice.
130 aborted with Ctrl-C (nothing written).
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from .convert import ConversionError, convert_file
from .convlog import render_log
from .decisions import DecisionError, Resolver
from .issues import IssueLog


def _parse_choices(items: list[str]) -> dict[str, str]:
    out = {}
    for it in items:
        k, sep, v = it.partition("=")
        if not sep or not k or not v:
            raise DecisionError(f"--choice needs ID=KEY, got {it!r}")
        out[k.strip()] = v.strip()
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="or2ras", description="Convert an OpenRocket .ork into a RASAero II .CDX1, "
                                 "asking about (or warning on) everything that cannot convert exactly.")
    ap.add_argument("ork", help="OpenRocket design (.ork, zipped or plain XML); a RASAero .CDX1 converts the other "
                    "way, into an .ork")
    ap.add_argument("-o", "--out", help="output .CDX1 / .ork (default: next to the input)")
    ap.add_argument("-y", "--yes", action="store_true", help="take every recommended choice without asking")
    ap.add_argument("-c", "--choice", action="append", default=[], metavar="ID=KEY",
                    help="answer one decision up front (ids are listed in the report); repeatable")
    ap.add_argument("--nozzle-in", type=float, help="motor nozzle exit diameter [in] (sets RAS base drag)")
    ap.add_argument("--rasp-eng", help="RASAero's motor list for engine names (default: Documents/RASAero II/rasp.eng)")
    ap.add_argument("--compare", action="store_true", help="run OpenRocket and RASAero on both designs and add a "
                    "CD/CNa/CP table to the report (needs Java + RASAero installed)")
    ap.add_argument("--no-report", action="store_true", help="do not write the .report.md")
    ap.add_argument("-q", "--quiet", action="store_true", help="no live warnings; summary only")
    ap.add_argument("-f", "--force", action="store_true", help="overwrite an existing output file")
    a = ap.parse_args(argv)

    src = Path(a.ork)
    if not src.is_file():
        print(f"or2ras: no such file: {src}", file=sys.stderr)
        return 2
    reverse = src.suffix.lower() == ".cdx1"
    out = Path(a.out) if a.out else src.with_suffix(".ork" if reverse else ".CDX1")
    if out.resolve() == src.resolve():
        print("or2ras: output would overwrite the input", file=sys.stderr)
        return 2
    if out.exists() and not a.force:
        print(f"or2ras: {out} exists (use --force to overwrite)", file=sys.stderr)
        return 2
    if reverse:
        return _ras2or(src, out, a)
    try:
        res_ = Resolver("recommended" if a.yes else "interactive", _parse_choices(a.choice))
    except DecisionError as e:
        print(f"or2ras: {e}", file=sys.stderr)
        return 2

    log = IssueLog(echo=not a.quiet)
    try:
        res = convert_file(src, res_, log, a.nozzle_in, a.rasp_eng)
    except DecisionError as e:
        print(f"or2ras: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # Ctrl-C at a prompt: nothing has been written yet
        print("\nor2ras: aborted, nothing written", file=sys.stderr)
        return 130
    except (ConversionError, OSError, ValueError) as e:  # unreadable / unsupported input
        print(f"or2ras: cannot convert {src.name}: {e}", file=sys.stderr)
        return 1
    for k in res_.unused_overrides():
        print(f"[WARN ] --choice {k}: no such decision in this design (typo?)", file=sys.stderr)

    out.write_text(res.xml, encoding="utf-8")
    out.with_suffix(".log").write_text(render_log(src.name, out.name, res.issues, res.decisions, res.mapping),
                                       encoding="utf-8")
    rows = None
    if a.compare:
        from .oracles import OracleError, compare
        try:
            rows = compare(src, res.xml, config=res.config)
        except (OracleError, OSError) as e:
            print(f"[WARN ] compare skipped: {e}", file=sys.stderr)
    if not a.no_report:
        from .report import render
        rep = out.with_suffix(".report.md")
        rep.write_text(render(res, src.name, str(out), rows), encoding="utf-8")

    n = {lv: res.issues.count(lv) for lv in ("error", "major", "warn", "info")}
    print(f"or2ras: wrote {out} ({len(res.design.parts)} parts, config '{res.config}'): "
          f"{n['error']} errors, {n['major']} major, {n['warn']} warnings, {len(res.decisions)} decisions"
          + f"; log {out.with_suffix('.log').name}"
          + ("" if a.no_report else f", report {out.with_suffix('.report.md').name}"), file=sys.stderr)
    return 0 if res.ok else 1


def _ras2or(src: Path, out: Path, a) -> int:
    """RASAero .CDX1 -> OpenRocket .ork; RAS has no choices to make here, so only issues are reported."""
    from .ras2or import convert_cdx1_file
    for flag, given in (("--choice", a.choice), ("--nozzle-in", a.nozzle_in)):
        if given:
            print(f"[WARN ] {flag} ignored for a .CDX1 input", file=sys.stderr)
    log = IssueLog(echo=not a.quiet)
    try:
        res = convert_cdx1_file(src, log)
    except (OSError, ValueError, KeyError, ET.ParseError) as e:  # unreadable / unsupported input
        print(f"or2ras: cannot convert {src.name}: {e}", file=sys.stderr)
        return 1
    out.write_text(res.xml, encoding="utf-8")
    out.with_suffix(".log").write_text(render_log(src.name, out.name, res.issues), encoding="utf-8")
    rows = None
    if a.compare:  # RAS on the original, OR on the converted .ork (all stages, like OR's full-rocket probe)
        from .oracles import OracleError, compare
        try:
            rows = compare(out, src.read_text(encoding="utf-8-sig"),
                           config="stack" if len(res.stages) > 1 else "sustainer")
        except (OracleError, OSError) as e:
            print(f"[WARN ] compare skipped: {e}", file=sys.stderr)
    if not a.no_report:
        from .report import cell, compare_table
        lines = [f"# {src.name} -> {out.name}", "", "| level | part | issue | affects | fix |", "|---|---|---|---|---|"]
        lines += [f"| {i.level} | {cell(i.component)} | {cell(i.message)} | {i.impact or ''} | {cell(i.fix or '')} |"
                  for i in res.issues.issues]
        if rows:
            lines += [""] + compare_table(rows)
        out.with_suffix(".report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    n = {lv: res.issues.count(lv) for lv in ("error", "major", "warn", "info")}
    print(f"or2ras: wrote {out} ({len(res.stages)} stages, finish '{res.finish}'): {n['error']} errors, "
          f"{n['major']} major, {n['warn']} warnings; log {out.with_suffix('.log').name}", file=sys.stderr)
    return 1 if n["error"] else 0

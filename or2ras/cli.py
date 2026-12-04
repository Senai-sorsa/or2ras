"""python -m or2ras.type rocket.ork [-o out.CDX1 | -o folder] [-y] [--no-log] [--force]    (the window: python -m or2ras)

Asks every choice the conversion needs (Enter takes the recommendation, ``all`` takes it for every remaining
choice; -y asks nothing), then writes out.CDX1 and out.log (every choice, simplification, inaccuracy and
dropped feature; --no-log skips it).

Exit codes: 0 converted, 1 converted with errors (or the input could not be read, or the output could not be
written), 2 bad usage.
130 aborted with Ctrl-C (nothing written).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .convert import ConversionError, convert_file
from .convlog import render_log
from .decisions import Resolver
from .issues import IssueLog


def _same(a: Path, b: Path) -> bool:
    """True when two paths name one file (case-insensitively on Windows)."""
    return os.path.normcase(a.resolve()) == os.path.normcase(b.resolve())


def output_clash(src: Path, out: Path, log: bool = True) -> str:
    """Why writing out (and its .log) would destroy a file this run needs, or "" when it is safe.

    audit M3: -o x.log wrote the log over the new .CDX1, and an input named r.log was overwritten by its own log.
    """
    if _same(out, src):
        return "output would overwrite the input"
    if log and _same(out.with_suffix(".log"), out):
        return "the .log would overwrite the .CDX1 (pick a name that does not end in .log, or --no-log)"
    if log and _same(out.with_suffix(".log"), src):
        return "the .log would overwrite the input (rename the input, or --no-log)"
    return ""


def write_outputs(res, src: Path, out: Path, log: bool = True) -> str:
    """Write out.CDX1 and (unless log=False) out.log for a finished conversion; return the one-line summary.

    Shared by the command line and the window, so both write exactly the same files.
    Raises FileExistsError (an OSError, which both callers report) before writing anything on an output_clash.
    """
    if clash := output_clash(src, out, log):
        raise FileExistsError(clash)
    out.write_text(res.xml, encoding="utf-8")
    wrote = str(out)
    if log:
        text = render_log(src.name, out.name, res.issues, res.decisions, res.mapping, res.config)
        out.with_suffix(".log").write_text(text, encoding="utf-8")
        wrote += f" and {out.with_suffix('.log').name}"
    n = {lv: res.issues.count(lv) for lv in ("error", "major", "warn")}
    return (
        f"or2ras: wrote {wrote} ({len(res.design.parts)} parts, analyse as '{res.config}'): "
        f"{n['error']} errors, {n['major']} major, {n['warn']} warnings, {len(res.decisions)} choices"
    )


def main(argv: list[str] | None = None) -> int:
    """Run one conversion and return the exit code (see the module docstring).

    The paths are checked before any question is asked, so a bad command line
    fails at once instead of after the user has answered every choice.
    With no arguments at all the window opens instead (same questions, same files, version 2).
    """
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        from .ui2 import run

        return run()
    ap = argparse.ArgumentParser(
        prog="python -m or2ras.type",
        description="Convert an OpenRocket .ork into a RASAero II .CDX1, "
        "asking about everything that cannot convert exactly.",
    )
    ap.add_argument("ork", help="OpenRocket design (.ork, zipped or plain XML)")
    ap.add_argument("-o", "--out", help="output .CDX1, or a folder to put it in (default: next to the input)")
    ap.add_argument("-y", "--yes", action="store_true",
                    help="take every recommended answer without asking (nozzle exits are left unknown)")
    ap.add_argument("--no-log", action="store_true", help="write only the .CDX1, not the .log")
    ap.add_argument("-f", "--force", action="store_true", help="overwrite an existing output file")
    a = ap.parse_args(argv)

    src = Path(a.ork)
    if not src.is_file():
        print(f"or2ras: no such file: {src}", file=sys.stderr)
        return 2
    if src.suffix.lower() == ".cdx1":
        print("or2ras: converts OpenRocket .ork -> RASAero .CDX1 only", file=sys.stderr)
        return 2
    out = Path(a.out) if a.out else src.with_suffix(".CDX1")
    if out.is_dir():  # -o some/folder: keep the input's name
        out = out / src.with_suffix(".CDX1").name
    if clash := output_clash(src, out, log=not a.no_log):  # even with --force
        print(f"or2ras: {clash}", file=sys.stderr)
        return 2
    if not out.parent.is_dir():  # checked now, not after every question has been answered
        print(f"or2ras: no such folder: {out.parent}", file=sys.stderr)
        return 2
    if out.exists() and not a.force:
        print(f"or2ras: {out} exists (use --force to overwrite)", file=sys.stderr)
        return 2

    if not a.yes:
        print(f"or2ras: converting {src.name}. Enter takes the recommended answer, 'all' takes it for every "
              "remaining choice, Ctrl-C quits without writing.", file=sys.stderr)
    try:
        res = convert_file(src, Resolver("recommended" if a.yes else "interactive"), IssueLog())
    except KeyboardInterrupt:  # Ctrl-C at a prompt: nothing has been written yet
        print("\nor2ras: aborted, nothing written", file=sys.stderr)
        return 130
    except (ConversionError, OSError, ValueError) as e:  # unreadable / unsupported input
        print(f"or2ras: cannot convert {src.name}: {e}", file=sys.stderr)
        return 1

    try:
        msg = write_outputs(res, src, out, log=not a.no_log)
    except OSError as e:  # read-only, or locked by another program: a message, not a traceback
        print(f"or2ras: cannot write {out.name}: {e}", file=sys.stderr)
        return 1
    print(msg, file=sys.stderr)
    return 0 if res.ok else 1

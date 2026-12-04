"""Flag every blocked dialog in RAS GUI runner logs (run_save.py), so no run is summed up as 'all saved' by eye.

12-03: the 12-02 team run log had 'part 3 ... save False' for Lumina, but its summary said every part saved.
Usage: python -B tools/probes/gui_log_check.py LOG [LOG ...]   (exit 1 if any problem)
A .CDX1 found next to the log (or one folder down) tells which parts carry fins, so a greyed Fins OK on a finned
part is flagged too (the G4 overhang lock); finless tubes always show it greyed.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from or2ras.cdx1 import read_string  # noqa: E402

# ERROR: a file that failed to open (12-03 run 9); NOT ANSWERING: RAS hung before a part
BAD = re.compile(r"\bsave False\b|\bclosed False\b|\bPOPUP\b|Traceback|NotRas|\bERROR\b|NOT ANSWERING")
FINS_OK_OFF = re.compile(r"\bpart (\d+) .*\['OK', False\]\]")
FILE = re.compile(r"\bFILE (.+?)\s*$")  # the name runs to the line end: OR example names have spaces (12-03)


def problems(lines, finned=None):
    """[(file, line)] for each runner line that shows a blocked Save, a dialog left open, a popup or a crash.

    finned maps a file name to the part indices that carry fins; those parts are also flagged when their Fins
    dialog's OK is greyed. A file missing from it gets only the other checks."""
    out, current = [], "?"
    for line in lines:
        m = FILE.search(line)
        if m:
            current = m.group(1)
            continue
        lock = FINS_OK_OFF.search(line)
        if BAD.search(line) or (lock and int(lock.group(1)) in (finned or {}).get(current, ())):
            out.append((current, line.strip()))
    return out


def finned_parts(log: Path, names):
    """{file: {part index with fins}} for each runner file whose .CDX1 is next to the log or one folder down."""
    out = {}
    for name in names:
        hits = [p for p in (log.parent / name, *log.parent.glob(f"*/{name}")) if p.is_file()]
        if hits:
            design = read_string(hits[0].read_text(encoding="utf-8", errors="replace"))
            out[name] = {i for i, part in enumerate(design.parts) if part.fin is not None}
    return out


def main(paths):
    bad = 0
    for p in paths:
        lines = Path(p).read_text(encoding="utf-8", errors="replace").splitlines()
        names = [m.group(1) for x in lines if (m := FILE.search(x))]
        finned = finned_parts(Path(p), set(names))
        found = problems(lines, finned)
        bad += len(found)
        print(f"{p}: {len(names)} files ({len(finned)} with their .CDX1), {len(found)} problems")
        for f, line in found:
            print(f"  {f}: {line}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

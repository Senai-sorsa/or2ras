"""Cross-check (12-01): every e2e base rocket (recommended answers) against dynamics' tools/openrocket/ork_vs_ras.py.

Read-only use of the dynamics repo (no __pycache__ written). Run: .venv/Scripts/python -B tools/probes/ork_vs_ras_check.py OUT_DIR
Expected mismatches: multi-stage (ork_vs_ras ignores Booster parts), FinCan fins (it reads BodyTube fins only),
merged fin sets / fin counts RAS cannot hold, and launch mass of OR simulations other than the one written.
"""
import sys
sys.dont_write_bytecode = True  # never write __pycache__ into the dynamics repo
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parent), str(HERE)]
sys.path.insert(0, "C:/Users/Senai/dynamics/tools/openrocket")
# ruff: noqa: E402
import xml.etree.ElementTree as ET
import ork_vs_ras
from e2e_bases import BASES, conv
from or2ras.ork import read_xml_bytes
OUT = Path(sys.argv[1])
for b in BASES:
    rr = conv(ET.fromstring(read_xml_bytes(b)))
    if not rr.ok:
        print("CONVERSION ERROR", b); continue
    p = OUT / (Path(b).stem + ".CDX1")
    x = rr.xml
    p.write_bytes(x.encode("utf-8") if isinstance(x, str) else x)
    res = ork_vs_ras.compare_files(b, p)
    print(f"=== {Path(b).stem}: {ork_vs_ras.headline(res)}")
    for line in ork_vs_ras.describe(res, "imperial"):
        print("   ", line)

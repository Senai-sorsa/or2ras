"""Every example / dynamics OR rocket -> or2ras (recommended + each alternative) -> or2ras.gui_rules, no RAS needed.
Lists every RAS GUI rule (user's geometry guide) a written design breaks (11-29).

Run: .venv/Scripts/python tools/probes/gui_audit.py [name filter...]
"""
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e2e_bases import BASES, conv  # noqa: E402
from or2ras.gui_rules import gui_violations  # noqa: E402
from or2ras.ork import read_xml_bytes  # noqa: E402

if __name__ == "__main__":
    seen = Counter()
    for b in [b for b in BASES if len(sys.argv) < 2 or any(a in b for a in sys.argv[1:])]:
        root = ET.fromstring(read_xml_bytes(b))
        r = conv(root)
        runs = [("rec", r)] + [(f"{d.id}={c.key}", conv(root, {d.id: c.key}))
                               for d in r.decisions for c in d.choices if c.key != d.chosen]
        for tag, rr in runs:
            if rr.ok:
                for v in gui_violations(rr.design):
                    seen[v.split(":")[-1][:70]] += 1
                    print(f"{Path(b).stem[:24]:24s} {tag[:36]:36s} {v}", flush=True)
    print("runs done; distinct rules hit:", len(seen))
    for k, n in seen.most_common():
        print(f"{n:4d} {k}")

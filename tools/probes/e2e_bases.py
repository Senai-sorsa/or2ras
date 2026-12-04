"""Every example / dynamics OR rocket -> or2ras (recommended + each alternative choice) -> RAS headless, in the
sustainer config and, for boosters, the stack config. Lists any CDX1 RAS refuses (11-29).

Run: .venv/Scripts/python tools/probes/e2e_bases.py [name filter...]
"""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/verify
# ruff: noqa: E402
from or2ras.convert import convert_tree
from or2ras.decisions import Resolver
from or2ras.issues import IssueLog
from verify.oracles import RasHost
from or2ras.ork import parse, read_xml_bytes
from tests.conftest import EXAMPLES

D = "C:/Users/Senai/dynamics/aero_modeling/"  # read only
BASES = [str(e) for e in EXAMPLES] + [D + p for p in (
    "AIRMAIL/OpenRocket/AIRMAIL.ork", "NIMITZ/Nimitz.ork", "SOL_INVICTUS/OpenRocket/SOL_4_30.ork",
    "LUMINA/OpenRocket/Lumina.ork", "SOL_INVICTUS/OpenRocket/Invictus_RSE.ork")]


def conv(root, ov=None):
    log = IssueLog(echo=False)
    ov = {"nozzle:sustainer": "1.0", **(ov or {})}  # a 1.0 in exit, as before the nozzle became a question
    return convert_tree(parse(root, log), Resolver("recommended", ov), log, source="b.ork")


if __name__ == "__main__":
    bases = [b for b in BASES if len(sys.argv) < 2 or any(a in b for a in sys.argv[1:])]
    bad = 0
    with RasHost() as h:
        for b in bases:
            root = ET.fromstring(read_xml_bytes(b))
            r = conv(root)
            runs = [("rec", r)] + [(f"{d.id}={c.key}", conv(root, {d.id: c.key}))
                                   for d in r.decisions for c in d.choices if c.key != d.chosen]
            for tag, rr in runs:
                if not rr.ok:
                    print(f"{Path(b).stem[:30]:30s} {tag:40s} conversion error", flush=True)
                    continue
                for cfg in ("sustainer", "stack") if rr.config == "stack" else ("sustainer",):
                    try:
                        a = h.aero(rr.xml, (0.3, 2.0), config=cfg)
                        msg = "OK cd " + " ".join(f"{x['cd']:.3f}" for x in a)
                        if any(x["cd"] <= 0 for x in a):
                            msg, bad = "NONPOSITIVE " + msg, bad + 1
                    except Exception as e:  # noqa: BLE001
                        msg, bad = f"RAS-ERROR {str(e)[:120]}", bad + 1
                    print(f"{Path(b).stem[:30]:30s} {tag[:40]:40s} {cfg[:5]} {msg}", flush=True)
    print("problems", bad)

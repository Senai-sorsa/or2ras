"""Probe (12-02, audit M2): how do RAS's launch lug and rail guide drag change with Mach?

The notes rate a guide by its M0.3 dCD (RAS_QUESTIONS #15 / #16: lug 5.75 (d/Dref)^2, rail 6.73 d h / Dref^2).
#65 showed a lug costing ~1.5x more at M2, so this measures K(M) = dCD / (d/Dref)^2 (lug) or dCD Dref^2 / (d h)
(rail) at M0.3-3 on two lug sizes and two rail sizes, Dref 4 in, finned tube, headless.
Run: .venv/Scripts/python -B tools/probes/ras_guide_mach.py > tools/probes/ras_guide_mach_out.txt
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/verify, tools/probes
from or2ras.cdx1 import RasDesign, RasPart, write_string  # noqa: E402
from probes.ras_counts import FIN, chain  # noqa: E402
from verify.oracles import RasHost  # noqa: E402

M = (0.3, 0.6, 0.9, 1.1, 1.5, 2.0, 3.0)
D = 4.0


def cd(h, **kw):
    nose = RasPart("NoseCone", 16, D, shape="Tangent Ogive")
    xml = write_string(RasDesign(chain([nose, RasPart("BodyTube", 30, D, fin=FIN, **kw)]), surface="Smooth Paint"))
    return [r["cd"] for r in h.aero(xml, M, config="sustainer")]


if __name__ == "__main__":
    print("M:            " + "  ".join(f"{m:>6}" for m in M))
    with RasHost() as h:
        base = cd(h)
        for label, kw, area in [("lug d0.25", dict(lug_diameter=0.25, lug_length=3), 0.25**2 / D**2),
                                ("lug d0.5", dict(lug_diameter=0.5, lug_length=3), 0.5**2 / D**2),
                                ("rail 0.4x0.3", dict(rail_diameter=0.4, rail_height=0.3), 0.4 * 0.3 / D**2),
                                ("rail 0.8x0.5", dict(rail_diameter=0.8, rail_height=0.5), 0.8 * 0.5 / D**2)]:
            k = [(c - b) / area for c, b in zip(cd(h, **kw), base)]
            print(f"K {label:<12}" + "  ".join(f"{v:6.3f}" for v in k), flush=True)

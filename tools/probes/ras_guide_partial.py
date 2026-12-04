"""Probe launch guides with only one of their two fields set (11-29, audit C7 partial guide pairs).
Run: .venv/Scripts/python tools/probes/ras_guide_partial.py > tools/probes/ras_guide_partial_out.txt
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ras_counts import FIN, RasHost, RasPart, run  # noqa: E402

if __name__ == "__main__":
    nose = RasPart("NoseCone", 16, 4, shape="Tangent Ogive")
    with RasHost() as h:
        for label, kw in [("no guide", {}), ("lug d0.5 L6", dict(lug_diameter=0.5, lug_length=6)),
                          ("lug d0.5 L0", dict(lug_diameter=0.5)), ("lug d0 L6", dict(lug_length=6)),
                          ("rail d0.4 h0.3", dict(rail_diameter=0.4, rail_height=0.3)),
                          ("rail d0.4 h0", dict(rail_diameter=0.4)), ("rail d0 h0.3", dict(rail_height=0.3)),
                          ("shoe area 0.5", dict(shoe_area=0.5))]:
            run(h, label, [nose, RasPart("BodyTube", 30, 4, fin=FIN, **kw)], config="sustainer")

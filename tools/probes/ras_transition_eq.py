"""Probe a Transition whose aft diameter equals (or nearly equals) the diameter ahead (11-29, audit C7).
Run: .venv/Scripts/python tools/probes/ras_transition_eq.py > tools/probes/ras_transition_eq_out.txt
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ras_counts import FIN, RasHost, RasPart, run  # noqa: E402

if __name__ == "__main__":
    nose = RasPart("NoseCone", 16, 4, shape="Tangent Ogive")
    with RasHost() as h:
        for aft in (5.0, 4.01, 4.001, 4.0005, 4.0001, 4.0, 3.9999, 3.999, 3.0):
            ps = [nose, RasPart("BodyTube", 10, 4), RasPart("Transition", 3, 4, rear_diameter=aft),
                  RasPart("BodyTube", 30, aft, fin=FIN)]
            run(h, f"transition 4 -> {aft}", ps, config="sustainer")
        run(h, "transition right after nose 4 -> 5", [nose, RasPart("Transition", 3, 4, rear_diameter=5),
                                                     RasPart("BodyTube", 30, 5, fin=FIN)], config="sustainer")
        run(h, "transition right after nose 4 -> 4", [nose, RasPart("Transition", 3, 4, rear_diameter=4),
                                                     RasPart("BodyTube", 30, 4, fin=FIN)], config="sustainer")

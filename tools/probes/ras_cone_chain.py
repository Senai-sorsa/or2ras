"""Probe audit C4 (11-30): does RAS charge every contracting part's supersonic wave drag with the angle of the
last one? Compare a tail split into a shallow + steep pair against the steep + shallow mirror (same ends).
Run: .venv/Scripts/python tools/probes/ras_cone_chain.py > tools/probes/ras_cone_chain_out.txt
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ras_counts import FIN, RasHost, RasPart, run  # noqa: E402

if __name__ == "__main__":
    head = [RasPart("NoseCone", 16, 4, shape="Tangent Ogive"), RasPart("BodyTube", 40, 4, fin=FIN)]
    with RasHost() as h:
        run(h, "one cone 4 -> 3 (6 in)", head + [RasPart("BoatTail", 6, 4, rear_diameter=3)], config="sustainer")
        run(h, "collinear 4 -> 3.5 -> 3", head + [RasPart("Transition", 3, 4, rear_diameter=3.5),
                                                 RasPart("BoatTail", 3, 3.5, rear_diameter=3)], config="sustainer")
        run(h, "shallow then steep 4 -> 3.8 -> 3", head + [RasPart("Transition", 3, 4, rear_diameter=3.8),
                                                          RasPart("BoatTail", 3, 3.8, rear_diameter=3)], config="sustainer")
        run(h, "steep then shallow 4 -> 3.2 -> 3", head + [RasPart("Transition", 3, 4, rear_diameter=3.2),
                                                          RasPart("BoatTail", 3, 3.2, rear_diameter=3)], config="sustainer")
        run(h, "no tail, tube ends at 4", head, config="sustainer")

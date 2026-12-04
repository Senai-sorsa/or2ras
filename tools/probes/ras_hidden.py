"""Probe part orders RAS's GUI may not offer but its engine may run (11-29, user: "RAS lets you create several
sustainers ... find more things like this"). Each candidate is compared with a single-body twin (sustainer config,
plain BodyTubes / Transitions) that has the same outline: equal numbers mean RAS models the candidate as geometry.

Run: .venv/Scripts/python tools/probes/ras_hidden.py > tools/probes/ras_hidden_out.txt   (-> RAS_QUESTIONS #62)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ras_counts import FIN, run  # noqa: E402
from or2ras.cdx1 import RasPart  # noqa: E402
from verify.oracles import RasHost  # noqa: E402
from or2ras.cdx1 import RasDesign, write_string  # noqa: E402
from or2ras.steps.common import _place  # noqa: E402
from dataclasses import replace  # noqa: E402

M = (0.3, 2.0)


def run_placed(h, label, parts, config):
    x = write_string(RasDesign(parts, surface="Smooth Paint"))
    try:
        r = h.aero(x, M, config=config)
        print(f"{label:52s} " + "  ".join(f"M{m}: CD={a['cd']:.5f} CNa={a['cn_alpha_0_4_per_rad']:.4f} "
                                          f"CP={a['cp_in']:.3f}" for m, a in zip(M, r)), flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"{label:52s} ERROR {str(e)[:160]}", flush=True)

F3 = FIN.__class__(3, 5, 2.5, 3, 1.5, 0.15, 5, "Double Wedge", fx1=1, fx3=1)


def P(kind, L, d, **k):
    return RasPart(kind, L, d, **k)


if __name__ == "__main__":
    nose = P("NoseCone", 16, 4, shape="Tangent Ogive")
    sus = P("BodyTube", 30, 4, fin=FIN)
    with RasHost() as h:
        cases = [
            ("1 Booster + plain BodyTube after it", [nose, sus, P("Booster", 20, 4, fin=FIN), P("BodyTube", 10, 4)],
             [nose, sus, P("BodyTube", 20, 4, fin=FIN), P("BodyTube", 10, 4)]),
            ("2 Booster + finned BodyTube (2 fin sets/stage)", [nose, sus, P("Booster", 20, 4, fin=FIN),
                                                                P("BodyTube", 10, 4, fin=F3)],
             [nose, sus, P("BodyTube", 20, 4, fin=FIN), P("BodyTube", 10, 4, fin=F3)]),
            ("3 Booster, BodyTube, Booster", [nose, sus, P("Booster", 20, 4, fin=FIN), P("BodyTube", 10, 4),
                                              P("Booster", 20, 4, fin=FIN)],
             [nose, sus, P("BodyTube", 20, 4, fin=FIN), P("BodyTube", 10, 4), P("BodyTube", 20, 4, fin=FIN)]),
            ("4 Booster, Transition 4->5, Booster 5", [nose, sus, P("Booster", 20, 4, fin=FIN),
                                                       P("Transition", 3, 4, rear_diameter=5),
                                                       P("Booster", 20, 5, fin=FIN)],
             [nose, sus, P("BodyTube", 20, 4, fin=FIN), P("Transition", 3, 4, rear_diameter=5),
              P("BodyTube", 20, 5, fin=FIN)]),
            ("5 Booster + FinCan after it", [nose, sus, P("Booster", 20, 4), P("FinCan", 8, 4.4, fin=FIN,
                                                                               inside_diameter=4)],
             [nose, sus, P("BodyTube", 20, 4), P("FinCan", 8, 4.4, fin=FIN, inside_diameter=4)]),
            ("6 BoatTail mid-sustainer, tube after", [nose, P("BodyTube", 20, 4), P("BoatTail", 3, 4, rear_diameter=3),
                                                      P("BodyTube", 20, 3, fin=F3)],
             [nose, P("BodyTube", 20, 4), P("Transition", 3, 4, rear_diameter=3), P("BodyTube", 20, 3, fin=F3)]),
            ("7 two BoatTails", [nose, P("BodyTube", 20, 4), P("BoatTail", 3, 4, rear_diameter=3),
                                 P("BodyTube", 20, 3, fin=F3), P("BoatTail", 3, 3, rear_diameter=2)],
             [nose, P("BodyTube", 20, 4), P("Transition", 3, 4, rear_diameter=3), P("BodyTube", 20, 3, fin=F3),
              P("BoatTail", 3, 3, rear_diameter=2)]),
            ("8 sustainer BoatTail then Booster", [nose, sus, P("BoatTail", 3, 4, rear_diameter=3),
                                                   P("Booster", 20, 4, fin=FIN, shoulder_length=3,
                                                     inside_diameter=3)],
             [nose, sus, P("Transition", 3, 4, rear_diameter=3), P("Transition", 3, 3, rear_diameter=4),
              P("BodyTube", 20, 4, fin=FIN)]),
            ("9 second NoseCone mid-body", [nose, P("BodyTube", 20, 4), P("NoseCone", 8, 4, shape="Conical"),
                                            P("BodyTube", 20, 4, fin=FIN)], None),
            ("10 two NoseCones at the front", [P("NoseCone", 8, 2, shape="Conical"), nose, sus], None),
            ("11 Booster right behind the nose", [nose, P("Booster", 30, 4, fin=FIN)],
             [nose, P("BodyTube", 30, 4, fin=FIN)]),
            ("12 sustainer with no NoseCone", [sus, P("Booster", 20, 4, fin=FIN)], None),
        ]
        # redo of 5 / 8 with or2ras's own placement (FinCan = sleeve over the tube in front #21; BoatTail before a
        # Booster nests in it #34): these use _place, the others chain()
        placed = [
            ("5b Booster + FinCan sleeve (placed)", [nose, sus, P("Booster", 20, 4), P("FinCan", 8, 4.4, fin=FIN,
                                                                                    inside_diameter=4)],
             [nose, sus, P("BodyTube", 20, 4), P("FinCan", 8, 4.4, fin=FIN, inside_diameter=4)]),
            ("8b BoatTail nested in Booster (placed)", [nose, sus, P("BoatTail", 3, 4, rear_diameter=3),
                                                        P("Booster", 20, 4, fin=FIN)],
             [nose, sus, P("BodyTube", 20, 4, fin=FIN)]),
        ]
        for label, cand, twin in placed:
            for ps, cfg, tag in ((cand, "stack", "stack"), (cand, "sustainer", "sustainer"), (twin, "sustainer", "twin")):
                ps = [replace(p) for p in ps]
                _place(ps)
                run_placed(h, f"{label} [{tag}]", ps, cfg)
        for label, cand, twin in cases:
            run(h, label + " [stack]", cand)
            run(h, label + " [sustainer]", cand, config="sustainer")
            if twin is not None:
                run(h, label + " [twin]", twin, config="sustainer")

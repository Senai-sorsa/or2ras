"""Probe RAS part-count limits headless (11-29, user: "as many transitions and boosters as you want").

N boosters in the stack config vs N-1 (does RAS count the extra booster?) and N transitions in one body.
Run: .venv/Scripts/python tools/probes/ras_counts.py > tools/probes/ras_counts_out.txt   (-> RAS_QUESTIONS #61)
"""
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/verify
from or2ras.cdx1 import RasDesign, RasFin, RasPart, write_string  # noqa: E402
from verify.oracles import RasHost  # noqa: E402

FIN = RasFin(4, 6, 3, 4, 2, 0.15, 6, "Double Wedge", fx1=1, fx3=1)
M = (0.3, 2.0)


def chain(parts):
    x, out = 0.0, []
    for p in parts:
        out.append(replace(p, location=x))
        x += p.length + (p.shoulder_length if p.kind == "Booster" else 0.0)
    return out


def run(h, label, parts, config="stack"):
    x = write_string(RasDesign(chain(parts), surface="Smooth Paint"))
    try:
        r = h.aero(x, M, config=config)
        print(f"{label:52s} " + "  ".join(f"M{m}: CD={a['cd']:.5f} CNa={a['cn_alpha_0_4_per_rad']:.4f} "
                                          f"CP={a['cp_in']:.3f}" for m, a in zip(M, r)), flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"{label:52s} ERROR {str(e)[:160]}", flush=True)


if __name__ == "__main__":
    nose = RasPart("NoseCone", 16, 4, shape="Tangent Ogive")
    sus = RasPart("BodyTube", 30, 4, fin=FIN)
    with RasHost() as h:
        for n in range(0, 7):
            boosters = [RasPart("Booster", 20, 4, fin=FIN) for _ in range(n)]
            run(h, f"{n} equal boosters (stack)", [nose, sus] + boosters)
        for n in range(0, 7):  # the single-body twin: each booster -> a finned BodyTube in the sustainer
            run(h, f"twin: sustainer + {n} finned tubes", [nose, sus] + [RasPart("BodyTube", 20, 4, fin=FIN)
                                                                       for _ in range(n)], config="sustainer")
        for n in (3, 4):  # wider boosters, each with a shoulder
            bs = [RasPart("Booster", 20, 4 + k + 1, fin=FIN, shoulder_length=2, inside_diameter=4 + k)
                  for k in range(n)]
            run(h, f"{n} boosters, each 1 in wider (shoulders)", [nose, sus] + bs)
        for n in (1, 2, 5, 10, 25, 50, 100):  # N transitions alternating 4 -> 5 -> 4, tube between each
            ps = [nose]
            for k in range(n):
                a, b = (4, 5) if k % 2 == 0 else (5, 4)
                ps += [RasPart("BodyTube", 3, a), RasPart("Transition", 2, a, rear_diameter=b)]
            ps.append(RasPart("BodyTube", 30, 4 if n % 2 == 0 else 5, fin=FIN))
            run(h, f"{n} transitions (4<->5 in), 3 in tubes between", ps, config="sustainer")
        for n in (2, 5, 20):  # back-to-back transitions, no tube between
            ps = [nose, RasPart("BodyTube", 3, 4)]
            for k in range(n):
                a, b = (4, 5) if k % 2 == 0 else (5, 4)
                ps.append(RasPart("Transition", 2, a, rear_diameter=b))
            ps.append(RasPart("BodyTube", 30, 4 if n % 2 == 0 else 5, fin=FIN))
            run(h, f"{n} transitions back to back", ps, config="sustainer")

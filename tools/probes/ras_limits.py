"""Probe RASAero II limits headless (plan D, 11-29): part counts, whole-rocket scale, fin extremes, Mach range.

Run: .venv/Scripts/python tools/probes/ras_limits.py > tools/probes/ras_limits_out.txt   (-> RAS_QUESTIONS #58, #59)
"""
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/verify
from or2ras.cdx1 import RasDesign, RasFin, RasPart, write_string  # noqa: E402
from verify.oracles import RasHost  # noqa: E402

FIN = RasFin(4, 8, 4, 4, 3, 0.15, 8, "Double Wedge", fx1=1, fx3=1)


def chain(parts):
    x, out = 0.0, []
    for p in parts:
        out.append(replace(p, location=x))
        x += p.length
    return out


def rocket(n_tubes=1, scale=1.0, fin=FIN, nose_len=16.0):
    nose = RasPart("NoseCone", nose_len * scale, 4 * scale, 0, shape="Tangent Ogive")
    L = 48 * scale / n_tubes
    tubes = [RasPart("BodyTube", L, 4 * scale, 0) for _ in range(n_tubes)]
    if fin is not None:
        f = fin if scale == 1 else replace(fin, chord=fin.chord * scale, span=fin.span * scale,
                                           sweep=fin.sweep * scale, tip_chord=fin.tip_chord * scale,
                                           thickness=fin.thickness * scale, location=fin.location * scale)
        tubes[-1] = replace(tubes[-1], fin=f)
    return chain([nose] + tubes)


def run(h, label, parts, machs=(0.3, 2.0)):
    x = write_string(RasDesign(parts, surface="Smooth Paint"))
    try:
        r = h.aero(x, machs)
        s = "  ".join(f"M{m}: CD={a['cd']:.5f} CNa={a['cn_alpha_0_4_per_rad']:.4f} CP={a['cp_in']:.3f}"
                      for m, a in zip(machs, r))
        print(f"{label:46s} {s}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"{label:46s} ERROR {str(e)[:160]}", flush=True)


if __name__ == "__main__":
    with RasHost() as h:
        for n in (1, 2, 5, 20, 50, 100):
            run(h, f"{n} body tubes (same 48 in total)", rocket(n))
        for s in (0.01, 0.05, 0.2, 1, 10, 50):
            run(h, f"whole rocket x{s}", rocket(scale=s))
        run(h, "nose 0.1 in on 4 in tube", rocket(nose_len=0.1))
        run(h, "nose 400 in", rocket(nose_len=400))
        for lab, f in (("sweep -2 (forward swept LE)", replace(FIN, sweep=-2)),
                       ("sweep 0", replace(FIN, sweep=0)),
                       ("sweep 20 (tip behind root TE)", replace(FIN, sweep=20)),
                       ("tip 0 (pointed)", replace(FIN, tip_chord=0)),
                       ("tip 12 > root 8", replace(FIN, tip_chord=12)),
                       ("thickness 0", replace(FIN, thickness=0)),
                       ("thickness 3 (> chord/3)", replace(FIN, thickness=3)),
                       ("span 0.01", replace(FIN, span=0.01)),
                       ("span 40", replace(FIN, span=40)),
                       ("chord 0.05", replace(FIN, chord=0.05, tip_chord=0.02, sweep=0.03)),
                       ("location 0 (LE at tube end)", replace(FIN, location=0)),
                       ("location 60 (LE ahead of tube)", replace(FIN, location=60))):
            run(h, "fin " + lab, rocket(fin=f))
        run(h, "finless", rocket(fin=None))
        for k in (0.5, 1.0, 1.001, 1.005):  # RAS_QUESTIONS #59: Elliptical L <= R errors
            n = rocket(nose_len=2 * k)
            run(h, f"Elliptical nose L = {k} R", chain([replace(n[0], shape="Elliptical")] + n[1:]))
        run(h, "Mach range", rocket(), machs=(0.01, 5.0, 8.0, 10.0, 15.0, 25.0, 30.0))

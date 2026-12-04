"""Probe (12-02, audit M1 -> RAS_QUESTIONS #24): is RAS's 5-8 fin factor a flat 0.875, or does it follow span / radius?

Nose 16 x 4 in + 30 in tube with one fin set (chord 6, tip 4, sweep 2 in), R = 2 in, span 0.5-8 in, 3-8 fins, headless.
Fin CNa = rocket CNa - the finless rocket's; factor = fin CNa(n) / (n/4 x fin CNa(4)), at M0.3 and M2.
Run: .venv/Scripts/python -B tools/probes/ras_fin_count.py > tools/probes/ras_fin_count_out.txt
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/verify, tools/probes
from or2ras.cdx1 import RasDesign, RasFin, RasPart, write_string  # noqa: E402
from probes.ras_counts import chain  # noqa: E402
from verify.oracles import RasHost  # noqa: E402

M = (0.3, 2.0)


def cna(h, parts):
    r = h.aero(write_string(RasDesign(chain(parts), surface="Smooth Paint")), M, config="sustainer")
    return [a["cn_alpha_0_4_per_rad"] for a in r]


if __name__ == "__main__":
    nose = RasPart("NoseCone", 16, 4, shape="Tangent Ogive")
    with RasHost() as h:
        base = cna(h, [nose, RasPart("BodyTube", 30, 4)])
        for s in (0.5, 1, 2, 4, 8):  # R = 2 in, so s/R = 0.25 .. 4
            f = {}
            for n in range(3, 9):
                fin = RasFin(n, 6, s, 2, 4, 0.15, 6, "Square")
                f[n] = [c - b for c, b in zip(cna(h, [nose, RasPart("BodyTube", 30, 4, fin=fin)]), base)]
            row = "  ".join(f"n{n}: " + "/".join(f"{f[n][i] / (n / 4 * f[4][i]):.4f}" for i in range(2))
                            for n in range(5, 9))
            print(f"s/R={s / 2:<5} {row}   (factor, M0.3/M2)", flush=True)

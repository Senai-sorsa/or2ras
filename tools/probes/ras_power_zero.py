"""Probe audit C12 (11-30): does RAS run a Power Law nose with n = 0 (guide §3.1 allows 0..1)?
Run: .venv/Scripts/python tools/probes/ras_power_zero.py > tools/probes/ras_power_zero_out.txt
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ras_counts import FIN, RasHost, RasPart, run  # noqa: E402

if __name__ == "__main__":
    with RasHost() as h:
        for n in (0.0, 0.001, 0.01, 0.1, 0.5):
            ps = [RasPart("NoseCone", 8, 4, shape="Power Law", power_law=n), RasPart("BodyTube", 40, 4, fin=FIN)]
            run(h, f"power law n = {n}", ps, config="sustainer")

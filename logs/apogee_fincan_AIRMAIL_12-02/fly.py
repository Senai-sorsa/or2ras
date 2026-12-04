"""Fly CDX1 variants on the Rocket-Profile-Analysis headless RAS host (read-only use), same motor/weight/CG."""
import json, subprocess, sys
from pathlib import Path
EXE = Path(r"C:/Users/Senai/Rocket-Profile-Analysis/native/RasaeroHost/bin/Release/net8.0/rasaero-host.exe")
ENG = r"C:/Users/Senai/Rocket-Profile-Analysis/vendor/rasaero/rasp.eng"
motor, wt, cg = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
files = sys.argv[4:]
p = subprocess.Popen([str(EXE)], cwd=str(EXE.parent), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
def req(**k):
    p.stdin.write(json.dumps(k) + "\n"); p.stdin.flush()
    return json.loads(p.stdout.readline())
print(req(op="ping"))
m = req(op="motors", files=[ENG]); print("motors", len(m.get("names", [])), motor in m.get("names", []))
row = {"name": "r", "sustainer_engine": motor, "sustainer_wt_lb": wt, "sustainer_cg_in": cg, "include_booster": False}
base = None
for f in files:
    r = req(op="fly", cdx1=f, rows=[row], dt=0.01)
    res = r["rows"][0] if r.get("ok", True) else r
    alt = res.get("max_alt_ft") if isinstance(res, dict) else None
    base = base or alt
    d = f"{(alt - base) / base * 100:+.2f} %" if alt and base else ""
    print(f"{Path(f).stem:28s} apogee {alt and round(alt)} ft  vmax {res.get('max_vel_fps') and round(res['max_vel_fps'])} ft/s  {d}  {res.get('error') or ''}")
p.stdin.close(); p.wait(timeout=10)

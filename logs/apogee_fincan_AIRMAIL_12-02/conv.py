import sys
from pathlib import Path
from or2ras import convert_file, Resolver
ork = sys.argv[1]; out = Path(sys.argv[2])
C = "OX Tank + CC"
variants = {
    "A_fincan_15deg": {},
    "B_fincan_30deg": {f"fincan-shoulder:{C}": "ramp30"},
    "C_ramp": {f"step:{C}": "ramp"},
    "D_dropped_as_OR": {"sleeve:fin can": "inside"},
}
for name, ov in variants.items():
    r = convert_file(ork, Resolver("recommended", overrides=ov))
    (out / f"AIRMAIL_{name}.CDX1").write_text(r.xml, encoding="utf-8")
    parts = [p.kind if hasattr(p, "kind") else type(p).__name__ for p in r.design.parts] if hasattr(r.design, "parts") else "?"
    print(name, [(d.id, d.chosen) for d in r.decisions if d.id.startswith(("sleeve", "step", "fincan"))])

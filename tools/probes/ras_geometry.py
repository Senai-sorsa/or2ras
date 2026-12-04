"""Probe RASAero II geometry semantics with or2ras's own writer (results -> RAS_QUESTIONS.md)."""
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/verify
from or2ras.cdx1 import RasDesign, RasFin, RasPart, write_string  # noqa: E402
from verify.oracles import RasHost  # noqa: E402

FIN = RasFin(4, 8, 4, 4, 3, 0.15, 8, "Double Wedge", fx1=1, fx3=1)


def base(**kw):
    nose = RasPart("NoseCone", 16, 4, 0, shape="Tangent Ogive")
    body = RasPart("BodyTube", 48, 4, 16, fin=FIN)
    return [nose, body]


def run(h, label, parts, machs=(0.3, 2.0), **dkw):
    x = write_string(RasDesign(parts, surface="Smooth Paint", **dkw))
    try:
        r = h.aero(x, machs)
        s = "  ".join(f"M{m}: CD={a['cd']:.5f} CNa={a['cn_alpha_0_4_per_rad']:.4f} CP={a['cp_in']:.3f} "
                      f"bf={a['cd_body_frict']:.5f} ff={a['cd_fin_frict']:.5f} base={a['cd_base']:.5f} pr={a['cd_protub']:.5f}"
                      for m, a in zip(machs, r))
        print(f"{label:44s} {s}")
    except Exception as e:  # noqa: BLE001
        print(f"{label:44s} ERROR {str(e)[:160]}")


if __name__ == "__main__":
    with RasHost() as h:
        n, b = base()
        run(h, "base", [n, b])
        run(h, "body Location 99 (nonsense)", [n, replace(b, location=99)])
        run(h, "body Diameter 6 (nose 4)", [n, replace(b, diameter=6)])
        run(h, "nose Diameter 3 (body 4)", [replace(n, diameter=3), b])
        b1 = replace(b, length=24, fin=None)
        b2 = replace(b, length=24, location=40)
        run(h, "two tubes 24+24, fins on 2nd", [n, b1, b2])
        run(h, "two tubes 24+24, fins on 1st", [n, replace(b1, fin=FIN), replace(b2, fin=None)])
        run(h, "transition 4->4 L0.001 between", [n, b1, RasPart("Transition", 0.001, 4, 40, rear_diameter=4), b2])
        run(h, "transition 4->6 L4 then tube D6 fins", [n, b1, RasPart("Transition", 4, 4, 40, rear_diameter=6),
                                                     replace(b2, diameter=6, location=44)])
        run(h, "transition 4->6, tube file D4", [n, b1, RasPart("Transition", 4, 4, 40, rear_diameter=6),
                                               replace(b2, diameter=4, location=44)])
        run(h, "transition 4->3 L4 at end (as boattail)", [n, b, RasPart("Transition", 4, 4, 64, rear_diameter=3)])
        run(h, "boattail 4->3 L4", [n, b, RasPart("BoatTail", 4, 4, 64, rear_diameter=3)])
        run(h, "boattail 4->3 L4 w/ fins, body none", [n, replace(b, fin=None), RasPart("BoatTail", 4, 4, 64, rear_diameter=3,
                                                                                       fin=replace(FIN, chord=4, tip_chord=2, sweep=2, location=4))])
        can = RasPart("FinCan", 10, 4.5, 64, inside_diameter=4, shoulder_length=1, offset=-10, fin=FIN)
        run(h, "fincan L10 OD4.5 ID4 loc64 off-10 sh1", [n, replace(b, fin=None), can])
        run(h, "fincan same, off 0", [n, replace(b, fin=None), replace(can, offset=0)])
        run(h, "fincan same, loc 54", [n, replace(b, fin=None), replace(can, location=54)])
        run(h, "fincan same, shoulder 0.01", [n, replace(b, fin=None), replace(can, shoulder_length=0.01)])
        run(h, "fincan same, shoulder 3", [n, replace(b, fin=None), replace(can, shoulder_length=3)])
        run(h, "fincan ID 3.5 (body 4)", [n, replace(b, fin=None), replace(can, inside_diameter=3.5)])
        run(h, "body 38 + fincan 10 (no sleeve)", [n, replace(b, fin=None, length=38), replace(can, location=54, offset=0)])
        run(h, "lug D0.25 L2", [n, replace(b, lug_diameter=0.25, lug_length=2)])
        run(h, "lug D0.25 L4", [n, replace(b, lug_diameter=0.25, lug_length=4)])
        run(h, "rail button D0.4 H0.3", [n, replace(b, rail_diameter=0.4, rail_height=0.3)])
        run(h, "shoe area 0.1", [n, replace(b, shoe_area=0.1)])
        run(h, "nose blunt 0.2", [replace(n, blunt_radius=0.2), b])
        for s in ("Conical", "Tangent Ogive", "Von Karman Ogive", "LV-Haack", "Elliptical", "Parabolic"):
            run(h, f"nose {s}", [replace(n, shape=s), b])
        for k in (0.25, 0.5, 0.75, 1.0):
            run(h, f"nose Power Law {k}", [replace(n, shape="Power Law", power_law=k), b])
        run(h, "fin LE radius 0.05 (Square)", [n, replace(b, fin=replace(FIN, airfoil="Square", le_radius=0.05))])
        run(h, "fin LE radius 0.05 (Double Wedge)", [n, replace(b, fin=replace(FIN, le_radius=0.05))])
        run(h, "fin Hexagonal FX 1/1", [n, replace(b, fin=replace(FIN, airfoil="Hexagonal"))])
        run(h, "fin Hexagonal FX 0.5/0.5", [n, replace(b, fin=replace(FIN, airfoil="Hexagonal", fx1=0.5, fx3=0.5))])
        run(h, "fin tip chord 0 (delta)", [n, replace(b, fin=replace(FIN, tip_chord=0))])
        run(h, "fin negative sweep -1", [n, replace(b, fin=replace(FIN, sweep=-1))])
        run(h, "fin 6 count", [n, replace(b, fin=replace(FIN, count=6))])
        run(h, "nozzle 2 (power-off unaffected?)", [n, b], sustainer_nozzle=2)
        run(h, "modified barrowman", [n, b], modified_barrowman=True)
        bst = RasPart("Booster", 30, 4, 64, inside_diameter=4, shoulder_length=0, fin=replace(FIN, chord=10, tip_chord=4, location=10))
        run(h, "booster D4 L30 (stack)", [n, b, bst])
        run(h, "booster D5 L30 sh2", [n, b, replace(bst, diameter=5, shoulder_length=2)])

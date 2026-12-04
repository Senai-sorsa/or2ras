"""Odd OpenRocket geometries -> or2ras with every answer, no RAS run (12-01, user: weird designs, silent losses).

Flags a run whose RAS length differs from OpenRocket's, breaks a RAS GUI rule, or has fewer finned parts than
OpenRocket has fin sets, with no warning in the log. 12-01: 15 designs, nothing silent (RAS accepts the odd fins
as given, RAS_QUESTIONS #5 / #58); boosters added the next run. Run: PYTHONPATH=. .venv/Scripts/python tools/probes/odd_geometry.py
"""
from tests.conftest import conv, doc, stage, nose, tube, transition, trap, freeform, lug
from or2ras.gui_rules import gui_violations
from or2ras.steps.common import ConversionError

F = trap()
N = nose()
ring = "<centeringring><name>BigRing</name><length>0.01</length><outerradius>0.08</outerradius><innerradius>0.0</innerradius></centeringring>"
C = {
 # (body xml, or a tuple of stage xml for boosters; OR length in m along the axis)
 "forward-swept fins": (N + tube(children=trap(sw=-0.08)), 1.3),
 "forward swept past root LE": (N + tube(children=trap(cr=0.1, ct=0.1, sw=-0.15)), 1.3),
 "tip ahead and aft (big sweep)": (N + tube(children=trap(sw=0.4)), 1.3),
 "fins on transition (tail)": (N + tube() + transition(L=0.2, R0=0.05, R1=0.03, extra=f"<subcomponents>{trap(cr=0.15, ct=0.08)}</subcomponents>"), 1.5),
 "no body tube (nose+tail)": (N + transition(L=0.3, R0=0.05, R1=0.03), 0.6),
 "nose only": (N, 0.3),
 "two nose cones": (N + tube(L=0.5) + nose(L=0.2) + tube(L=0.5, children=F), 1.5),
 "ring wider than body": (N + tube(children=F + ring), 1.3),
 "fins wider tip than root": (N + tube(children=trap(cr=0.05, ct=0.2, sw=0.0)), 1.3),
 "fin offset past tube aft end": (N + tube(children=trap(off=0.15)), 1.3),
 "fin offset ahead of tube": (N + tube(L=0.3, children=trap(method="top", off=-0.1)), 0.6),
 "lug outside tube length": (N + tube(children=F + lug(off=1.5)), 1.3),
 "freeform zigzag fin": (N + tube(children=freeform([(0,0),(0.1,0.08),(0.05,0.08),(0.2,0.1),(0.25,0)])), 1.3),
 "zero-length tube between": (N + tube(L=0.0) + tube(children=F), 1.3),
 "negative-ish tiny radius tube": (N + tube(L=0.5) + tube(L=0.5, R=1e-5) + tube(L=0.3, children=F), 1.6),
}
SUS = stage(N + tube(children=F), "Sus")
BF = trap(name="BF")
C.update({
 "booster forward-swept fins": ((SUS, stage(tube(L=0.5, children=trap(sw=-0.08, name="BF")), "B")), 1.8),
 "booster fins wider tip": ((SUS, stage(tube(L=0.5, children=trap(cr=0.05, ct=0.2, sw=0, name="BF")), "B")), 1.8),
 "booster no tube (tail only)": ((SUS, stage(transition(L=0.3, R0=0.05, R1=0.03), "B")), 1.6),
 "booster fins on its tail": ((SUS, stage(tube(L=0.4) + transition(
     L=0.2, R0=0.05, R1=0.03, extra=f"<subcomponents>{BF}</subcomponents>"), "B")), 1.9),
 "booster ring wider": ((SUS, stage(tube(L=0.5, children=BF + ring), "B")), 1.8),
 "booster lug outside tube": ((SUS, stage(tube(L=0.5, children=BF + lug(off=1.0)), "B")), 1.8),
 "booster zigzag freeform": ((SUS, stage(tube(L=0.5, children=freeform(
     [(0, 0), (0.1, 0.08), (0.05, 0.08), (0.2, 0.1), (0.25, 0)], name="BF")), "B")), 1.8),
 "booster with a nose cone": ((SUS, stage(nose(L=0.2) + tube(L=0.5, children=BF), "B")), 2.0),
 "booster zero-length tube": ((SUS, stage(tube(L=0.0) + tube(L=0.5, children=BF), "B")), 1.8),
})
IN = 0.0254
silent = 0
for lab, (body, L) in C.items():
    xml = doc(*body) if isinstance(body, tuple) else doc(stage(body))
    try:
        r = conv(xml)
    except ConversionError as e:
        print(f"{lab:32s} REJECT  {str(e)[:110]}")
        continue
    runs = [("rec", {})] + [(f"{d.id}={c.key}", {d.id: c.key}) for d in r.decisions for c in d.choices
                            if c.key != d.chosen]
    for tag, answers in runs:
        rr = conv(xml, answers) if answers else r
        parts = rr.design.parts
        ras_len = sum(p.length for p in parts)
        # every booster carries the nozzle warning, so it must not count as explaining a geometry loss
        warns = [i for i in rr.issues.issues if i.level != "info" and i.component != "nozzle"]
        gv = gui_violations(rr.design)
        lost_fins = sum(1 for p in parts if p.fin) < xml.count("finset>") // 2
        if (abs(ras_len - L / IN) > 0.01 or gv or lost_fins) and not warns:
            silent += 1
            print(f"{lab:32s} {tag:28s} SILENT len {ras_len:.2f}/{L / IN:.2f} gui {gv[:1]} fins lost {lost_fins}")
    print(f"{lab:32s} ok ({len(runs)} runs)")
print("silent", silent)

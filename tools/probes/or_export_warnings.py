"""OpenRocket's own RASAero export warnings vs or2ras (12-01, user: "make sure we have all of these warnings too").

OpenRocket 24.12 keeps its CDX1 exporter's messages in l10n/messages.properties (RASAeroExport.warning1-13,
error1-33). Many of its errors are refusals where or2ras converts and logs instead, so a case passes when the
or2ras log (warn / major / error, or a decision the engineer answers) names the same loss. Each case builds the
smallest design that triggers OpenRocket's message. Run: PYTHONPATH=. .venv/Scripts/python tools/probes/or_export_warnings.py
"""
from tests.conftest import conv, doc, stage, nose, tube, transition, trap, freeform, rail, lug
from or2ras.steps.common import ConversionError

F = trap()
N = nose()
SUS = stage(N + tube(children=F), "Sus")
para = ("<parachute><name>Chute</name><deployevent>lowerstageseparation</deployevent><deployaltitude>100</deployaltitude>"
        "<diameter>0.5</diameter><cd>0.8</cd></parachute>")
pod = ("<podset><name>Pods</name><instancecount>2</instancecount><radiusoffset method=\"relative\">0.1</radiusoffset>"
       f"<subcomponents>{nose(L=0.1, R=0.02)}{tube(L=0.3, R=0.02, name='PodTube')}</subcomponents></podset>")
ogive_tr = transition(L=0.2, R0=0.05, R1=0.03).replace("<shape>conical</shape>", "<shape>ogive</shape>")

# (OpenRocket message, our case label, xml); one design per message that or2ras can be asked about
CASES = [
    ("warning1 nose may not be flipped", doc(stage(N.replace("<length>", "<isflipped>true</isflipped><length>")
                                                   + tube(children=F)))),
    ("warning2 booster's first part must be a tube", doc(SUS, stage(transition(L=0.1, R0=0.05, R1=0.06)
                                                                    + tube(L=0.5, R=0.06, children=F), "B"))),
    ("warning3/6 lug and rail on one rocket", doc(stage(N + tube(children=F + lug() + rail())))),
    ("warning5 lug count not 2", doc(stage(N + tube(children=F + lug(n=1))))),
    ("warning8 rail count not 2", doc(stage(N + tube(children=F + rail(n=3))))),
    ("warning9 unsupported component (pod)", doc(stage(N + tube(children=F + pod)))),
    ("warning10 more than 3 stages", doc(SUS, *[stage(tube(L=0.4, children=trap(name=f"F{i}")), f"B{i}")
                                             for i in range(3)])),
    ("error2/17 length 0", doc(stage(N + tube(L=0.0) + tube(children=F)))),
    ("error3/18 diameter 0", doc(stage(N + tube(L=0.5, R=0.0) + tube(children=F)))),
    ("error4 lug diameter 0", doc(stage(N + tube(children=F + lug(R=0.0))))),
    ("error5 lug length 0", doc(stage(N + tube(children=F + lug(L=0.0))))),
    ("error6 rail diameter 0", doc(stage(N + tube(children=F + rail(D=0.0))))),
    ("error7 rail height 0", doc(stage(N + tube(children=F + rail(H=0.0))))),
    ("error10 empty stage", doc(SUS, stage("", "B"))),
    ("error11/12 booster starts with transition", doc(SUS, stage(transition(L=0.1, R0=0.05, R1=0.07)
                                                                 + tube(L=0.5, R=0.07, children=F), "B"))),
    ("error14/15/28 diameter step", doc(stage(N + tube(L=0.5) + tube(L=0.5, R=0.06, children=F)))),
    ("error16 finless booster tube", doc(SUS, stage(tube(L=0.5), "B"))),
    ("error20 fin count 2", doc(stage(N + tube(children=trap(n=2))))),
    ("error20 fin count 10", doc(stage(N + tube(children=trap(n=10))))),
    ("error21 chute at stage separation", doc(stage(N + tube(children=F + para)))),
    ("error22 no nose first", doc(stage(tube(children=F)))),
    ("error23 nose then transition", doc(stage(N + transition(L=0.1, R0=0.05, R1=0.06) + tube(R=0.06, children=F)))),
    ("error24 second nose", doc(stage(N + tube(L=0.5) + nose(L=0.2) + tube(L=0.5, children=F)))),
    ("error26 non-conical transition", doc(stage(N + tube(children=F) + ogive_tr))),
    ("error32 boattail not on last stage", doc(stage(N + tube(children=F) + transition(L=0.1, R0=0.05, R1=0.04),
                                                     "Sus"), stage(tube(L=0.5, R=0.04, children=F), "B"))),
    ("error33 freeform fins in sustainer", doc(stage(N + tube(children=freeform([(0, 0), (0.1, 0.1), (0.2, 0)]))))),
]
for label, xml in CASES:
    try:
        r = conv(xml)
    except ConversionError as e:
        print(f"{label:44s} REFUSED  {str(e)[:110]}")
        continue
    said = [f"{i.level}: {i.component}: {i.message}" for i in r.issues.issues
            if i.level in ("warn", "major", "error") and i.component not in ("nozzle", "launch site")]
    asked = [d.id for d in r.decisions if len(d.choices) > 1 and not d.id.startswith(("nozzle", "modified"))]
    print(f"{label:44s} {len(said)} msgs, asked {asked}")
    for s in said:
        print(f"{'':46s}{s[:150]}")

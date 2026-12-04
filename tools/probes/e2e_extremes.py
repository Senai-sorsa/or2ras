"""Extreme OR rockets -> or2ras -> RAS headless, every alternative choice too; lists any CDX1 RAS refuses (11-29).

Run: .venv/Scripts/python tools/probes/e2e_extremes.py [label filter...]   (-> RAS_QUESTIONS #59)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tools/verify
# ruff: noqa: E402
from tests.conftest import conv, doc, stage, nose, tube, transition, trap, lug, rail
from verify.oracles import RasHost
from or2ras.steps.common import ConversionError

F = trap()
N = nose()
C = {
 "tail near-equal 0.05->0.04999": N + tube(children=F) + transition(R0=0.05, R1=0.04999),
 "tail 0.05->0.0499": N + tube(children=F) + transition(R0=0.05, R1=0.0499),
 "tail 0.05->0.0495": N + tube(children=F) + transition(R0=0.05, R1=0.0495),
 "tail to point": N + tube(children=F) + transition(R0=0.05, R1=0.0),
 "tail L 1e-4": N + tube(children=F) + transition(L=1e-4, R0=0.05, R1=0.03),
 "tail L 50 (very long)": N + tube(children=F) + transition(L=50, R0=0.05, R1=0.03),
 "flare tail 0.05->0.15": N + tube(children=F) + transition(R0=0.05, R1=0.15),
 "mid near-equal": N + tube(L=0.5) + transition(R0=0.05, R1=0.04999) + tube(L=0.5, R=0.04999, children=F),
 "mid step L 1e-4": N + tube(L=0.5) + transition(L=1e-4, R0=0.05, R1=0.03) + tube(L=0.5, R=0.03, children=F),
 "mid expansion x3": N + tube(L=0.5) + transition(R0=0.05, R1=0.15) + tube(L=0.5, R=0.15, children=F),
 "abrupt step down (no transition)": N + tube(L=0.5) + tube(L=0.5, R=0.03, children=F),
 "abrupt step up (fin can-ish)": N + tube(L=0.8) + tube(L=0.2, R=0.052, children=F),
 "step up tiny 0.05->0.05001": N + tube(L=0.8) + tube(L=0.2, R=0.05001, children=F),
 "lug tiny": N + tube(children=F + lug(R=1e-4, L=1e-4)),
 "lug huge": N + tube(children=F + lug(R=0.04, L=0.9)),
 "rail tiny": N + tube(children=F + rail(D=1e-4, H=1e-4)),
 "power p 0.01": nose(shape="power", p=0.01) + tube(children=F),
 "power p 1": nose(shape="power", p=1.0) + tube(children=F),
 "haack p 0.333": nose(shape="haack", p=0.333) + tube(children=F),
 "ogive p 0.01": nose(shape="ogive", p=0.01) + tube(children=F),
 "parabolic p 0": nose(shape="parabolic", p=0.0) + tube(children=F),
 "nose ogive L 0.005": nose(L=0.005) + tube(children=F),
 "nose conical L 0.005": nose(L=0.005, shape="conical") + tube(children=F),
 "nose power L 0.005": nose(L=0.005, shape="power", p=0.5) + tube(children=F),
 "nose haack L 0.005": nose(L=0.005, shape="haack") + tube(children=F),
 "fins 1 tiny cr": N + tube(children=trap(cr=1e-4, ct=1e-4, s=0.1, sw=0)),
 "fins t > cr": N + tube(children=trap(t=0.3)),
 "fincan step 0.05->0.0502": N + tube(L=0.8) + tube(L=0.2, R=0.0502, children=F),
 "fincan step x2": N + tube(L=0.8) + tube(L=0.2, R=0.1, children=F),
 "fincan L 1e-3": N + tube(L=0.8) + tube(L=1e-3, R=0.052, children=trap(cr=1e-3, ct=5e-4, sw=0)),
 "fincan + tail": N + tube(L=0.8) + tube(L=0.2, R=0.052, children=F) + transition(R0=0.052, R1=0.03),
}
SUS = stage(N + tube(children=F), "Sus")
SUST = stage(N + tube(children=F) + transition(L=0.05, R0=0.05, R1=0.04, name="Tail"), "Sus")


def boost(body, name="Boost"):
    return stage(body, name)


C.update({
 "booster same D": (SUS, boost(tube(L=0.5, children=trap(name="BF")))),
 "booster narrower": (SUS, boost(tube(L=0.5, R=0.03, children=trap(name="BF")))),
 "booster x3 wider + shoulder": (SUS, boost(transition(L=0.05, R0=0.05, R1=0.15) + tube(L=0.5, R=0.15,
                                                                                       children=trap(name="BF")))),
 "booster shoulder 1e-4": (SUS, boost(transition(L=1e-4, R0=0.05, R1=0.07) + tube(L=0.5, R=0.07,
                                                                                 children=trap(name="BF")))),
 "booster abrupt wider (no shoulder)": (SUS, boost(tube(L=0.5, R=0.07, children=trap(name="BF")))),
 "booster L 1e-3": (SUS, boost(tube(L=1e-3, children=trap(name="BF", cr=1e-3, ct=5e-4, sw=0)))),
 "booster tail to point": (SUS, boost(tube(L=0.5, children=trap(name="BF")) + transition(L=0.06, R1=0.0))),
 "booster tail near-equal": (SUS, boost(tube(L=0.5, children=trap(name="BF")) + transition(L=0.06, R1=0.0499))),
 "booster flare tail": (SUS, boost(tube(L=0.5, children=trap(name="BF")) + transition(L=0.06, R1=0.1))),
 "sustainer tail nests in booster": (SUST, boost(transition(L=0.03, R0=0.05, R1=0.06) + tube(L=0.4, R=0.06,
                                                                                            children=trap(name="BF")))),
 "booster finless": (SUS, boost(tube(L=0.5))),
 "booster fins 8": (SUS, boost(tube(L=0.5, children=trap(n=8, name="BF")))),
 "booster fins 1": (SUS, boost(tube(L=0.5, children=trap(n=1, name="BF")))),
 "3 stages": (SUS, boost(tube(L=0.4, children=trap(name="B1")), "B1"),
              boost(tube(L=0.4, R=0.07, children=trap(name="B2")), "B2")),
 "5 stages": (SUS,) + tuple(boost(tube(L=0.3, children=trap(name=f"B{i}")), f"B{i}") for i in range(4)),
})


def mk(v):
    return doc(*v) if isinstance(v, tuple) else doc(stage(v))


if len(sys.argv) > 1:
    C = {k: v for k, v in C.items() if any(a in k for a in sys.argv[1:])}
with RasHost() as h:
    for lab, body in C.items():
        try:
            r = conv(mk(body))
        except ConversionError as e:
            print(f"{lab:36s} CONV-REJECT {str(e)[:120]}", flush=True)
            continue
        runs = [("rec", r)]
        for d in r.decisions:
            for c in d.choices:
                if c.key != d.chosen:
                    try:
                        runs.append((f"{d.id}={c.key}", conv(mk(body), {d.id: c.key})))
                    except Exception as e:  # noqa: BLE001
                        print(f"{lab:36s} {d.id}={c.key} CONV-CRASH {e}", flush=True)
        for tag, rr in runs:
            if not rr.ok:
                print(f"{lab:36s} {tag} not ok", flush=True)
                continue
            for cfg in ("sustainer", "stack") if rr.config == "stack" else ("sustainer",):  # boosters: stack only
                try:
                    a = h.aero(rr.xml, (0.3, 2.0), config=cfg)
                    s = " ".join(f"{x['cd']:.3f}" for x in a)
                    print(f"{lab:36s} {tag:30s} {cfg[:5]} OK cd {s} parts {[p.kind for p in rr.design.parts]}",
                          flush=True)
                except Exception as e:  # noqa: BLE001
                    print(f"{lab:36s} {tag:30s} {cfg[:5]} RAS-ERROR {str(e)[:140]}", flush=True)

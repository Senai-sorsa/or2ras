"""OpenRocket's 'base drag hack' cone: dropped by default as non-airframe geometry (geometry-first audit 11-29)."""

from or2ras.convert import convert_file
from or2ras.decisions import Resolver
from or2ras.issues import IssueLog

from .conftest import EXAMPLES, body, conv, decided, doc, msgs, nose, stage, transition, tube


def hack(R1=0.05, cd=True, R0=0.00002):
    return transition(L=0.3, R0=R0, R1=R1, name="Hack", extra="<overridecd>0.0</overridecd>" if cd else "")


def test_hack_dropped_by_default_with_or_without_cd_override():
    for cd in (True, False):
        r = conv(doc(stage(nose() + tube() + hack(cd=cd))))
        assert decided(r)["cd-override:Hack"] == "drop"
        assert [p.kind for p in body(r)] == ["NoseCone", "BodyTube"]
        assert any("not airframe geometry" in m for m in msgs(r, "info"))


def test_keep_writes_the_cone_behind_a_neck():
    r = conv(doc(stage(nose() + tube() + hack())), {"cd-override:Hack": "keep"})
    assert len(body(r)) > 2 and all(p.kind != "BodyTube" or p.source != "Hack" for p in body(r))
    assert any("cone kept" in m for m in msgs(r, "warn"))  # a stretch: never silent (user 11-29)


def test_not_a_hack_when_not_from_a_point():
    r = conv(doc(stage(nose() + tube() + transition(L=0.1, R0=0.05, R1=0.06, name="Flare"))))
    assert "cd-override:Flare" not in decided(r)
    assert not any(k.startswith("cd-override") for k in decided(conv(doc(stage(nose() + hack(R0=0.01))))))


def test_example_drops_its_hack():
    p = next(e for e in EXAMPLES if e.name == "Base drag hack (short-wide).ork")
    r = convert_file(p, Resolver("recommended"), IssueLog(echo=False), 1.0)
    assert [p.kind for p in r.design.parts] == ["NoseCone", "BodyTube"]

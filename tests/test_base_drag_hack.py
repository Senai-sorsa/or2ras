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
        assert any("not part of the airframe" in m for m in msgs(r, "info"))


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
    r = convert_file(p, Resolver("recommended"), IssueLog(echo=False))
    assert [p.kind for p in r.design.parts] == ["NoseCone", "BodyTube"]


def test_hack_found_behind_a_zero_length_part():
    # a zero-length tube after the cone used to hide it, writing a neck + flare unasked (audit M7)
    r = conv(doc(stage(nose() + tube() + hack() + tube(L=0.0, name="Zero"))))
    assert decided(r)["cd-override:Hack"] == "drop"
    assert [p.kind for p in body(r)] == ["NoseCone", "BodyTube"]


def test_hack_on_the_last_booster_is_dropped_not_cylinder():
    # it used to be silently written as extra Booster cylinder (audit M7)
    from .conftest import trap

    def booster(extra):
        r = conv(doc(stage(nose() + tube(children=trap()), name="Sus"),
                     stage(tube(L=0.5, children=trap(name="BF")) + extra, name="Boost")))
        return r, r.design.boosters[0]

    r, b = booster(hack())
    assert decided(r)["cd-override:Hack"] == "drop"
    assert any("not part of the airframe" in m for m in msgs(r, "info"))
    _, plain = booster("")
    assert abs(b.length - plain.length) < 1e-9 and b.fin.location == plain.fin.location

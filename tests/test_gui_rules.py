"""gui_rules: the user's guide's RAS GUI geometry rules (rasaero_ii_geometry_rules_complete.md), one test per rule,
plus every example rocket converting with no violation. User 11-29: what RAS's GUI cannot open is not valid geometry."""
import re
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from or2ras.cdx1 import RasDesign, RasFin, RasPart
from or2ras.gui_rules import gui_edit_traps, gui_violations

F = RasFin(4, 6, 4, 3, 3, 0.2, 6)  # flush with the aft end: Location == chord


def N(**k):
    return RasPart("NoseCone", 15, 4, **{"shape": "Tangent Ogive", **k})


def T(L=40, d=4, **k):
    return RasPart("BodyTube", L, d, **k)


def B(L=30, d=4, **k):
    return RasPart("Booster", L, d, **{"fin": F, **k})


def bad(*parts, **design) -> list[str]:
    return gui_violations(RasDesign(list(parts), **design))


def traps(*parts, **design) -> list[str]:
    return gui_edit_traps(RasDesign(list(parts), **design))


def test_clean_rocket_has_no_violation():
    assert bad(N(), T(fin=F)) == []
    assert bad(N(), T(fin=F), B(), B(boattail_length=3, rear_diameter=3)) == []


@pytest.mark.parametrize("parts,needle", [
    ((T(), N()), "exactly one NoseCone"),
    ((N(), N(), T()), "exactly one NoseCone"),
    ((N(), T(), RasPart("BoatTail", 3, 4, rear_diameter=3), RasPart("BoatTail", 3, 3, rear_diameter=2)),
     "only one Boattail"),
    ((N(), T(fin=F), B(), B(), B()), "3 Boosters"),
    ((N(), T(fin=F), B(), RasPart("FinCan", 2, 4.4, inside_diameter=4, shoulder_length=1, fin=F)), "nothing but a Booster can follow a Booster"),
    ((N(), T(fin=F), B(), RasPart("BoatTail", 3, 4, rear_diameter=3), B()), "nothing but a Booster"),
    ((N(), T(fin=F), B(), RasPart("BoatTail", 3, 4, rear_diameter=3), B()), "leaves out of the Booster's Location"),
    ((N(), T(fin=F), B(), RasPart("Transition", 3, 4, rear_diameter=5), RasPart("FinCan", 2, 4.4, inside_diameter=4, shoulder_length=1, fin=F)), "nothing but a Booster"),
    ((N(), T(), RasPart("BoatTail", 3, 4, rear_diameter=3), T(d=3)), "only a Booster can follow the Boattail"),
    ((N(), RasPart("Transition", 3, 4, rear_diameter=3, lug_diameter=0.2)), "cannot carry launch guides"),
    ((N(), T(lug_diameter=0.2, rail_diameter=0.3)), "one launch-guide type"),
    ((N(), T(), RasPart("Transition", 3, 4, rear_diameter=0)), "rear diameter must be > 0"),
    ((N(), T(), RasPart("BoatTail", 3, 4, rear_diameter=3.9995)), "front - 0.001"),
    ((N(), T(), RasPart("BoatTail", 3, 4, rear_diameter=0)), "front - 0.001"),
    ((N(), T(), RasPart("BoatTail", 3, 4, rear_diameter=3, lug_diameter=0.2)), "cannot carry launch guides"),
    ((RasPart("NoseCone", 1.5, 4, shape="Elliptical"), T()), "Elliptical L < D/2"),
    ((N(blunt_radius=2.5), T()), "tip radius"),
    ((N(), T(fin=F), B(d=3)), "narrower than the stage ahead"),
    ((N(), T(fin=F), B(d=5)), "needs a transition length > 0"),
    ((N(), T(fin=F), RasPart("Booster", 30, 4)), "a Booster needs fins"),
])
def test_topology_and_part_rules(parts, needle):
    out = bad(*parts)
    assert any(needle in m for m in out), out


@pytest.mark.parametrize("parts,needle", [
    ((N(), T(fin=replace(F, location=4)), RasPart("Transition", 3, 4, rear_diameter=3)), "overhanging 2.0000"),
    ((N(), T(fin=replace(F, location=4)), B()), "overhanging 2.0000"),
    ((N(), T(L=0.00001)), "rounds to 0"),
    ((N(), T(fin=replace(F, location=4)), T(L=1.5, fin=replace(F, chord=1, location=1))), "inside the 2.0000 in overhang"),
    ((N(), T(fin=replace(F, location=4)), T(L=20, fin=replace(F, location=19))), "inside the 2.0000 in overhang"),
])
def test_edit_traps_open_but_lock_a_dialog(parts, needle):
    """user GUI checks G4, G7, G9, G13: these open, save and compute as written; only an Edit dialog locks"""
    assert bad(*parts) == []
    out = traps(*parts)
    assert any(needle in m for m in out), out


def test_tails_after_the_last_booster_are_valid():
    """user GUI checks G2 / G3 / G14: a BoatTail or a flare Transition after the last Booster opens, edits and
    computes; a finned BodyTube after a Booster opens and is part of that booster's stage (G14b)"""
    bt = RasPart("BoatTail", 3, 4, rear_diameter=3)
    flare = RasPart("Transition", 3, 4, rear_diameter=5)
    for parts in [(N(), T(fin=F), B(), bt), (N(), T(fin=F), B(), B(), bt), (N(), T(fin=F), B(), flare),
                  (N(), T(fin=F), B(), flare, B(d=5)), (N(), T(fin=F), B(), B(), flare),
                  (N(), T(fin=F), B(), T(fin=F)), (N(), T(fin=F), B(), T(fin=F), B()),
                  (N(), T(fin=F), B(), B(), T(fin=F), bt), (N(), T(fin=F), B(), flare, T(d=5, fin=F))]:
        assert bad(*parts) == [] and traps(*parts) == [], parts


def test_boattail_fin_overhang_past_the_rear():
    """G11: fins on a Boattail are fine within it; RAS extrapolates the taper for an overhang past its rear"""
    bt = lambda f: RasPart("BoatTail", 6, 4, rear_diameter=3, fin=f)
    assert bad(N(), T(), bt(replace(F, chord=4, location=4))) == []
    assert any("G11" in m for m in bad(N(), T(), bt(replace(F, chord=4, location=3))))
    assert any("G5" in m for m in bad(N(), T(), bt(replace(F, chord=4, location=6.5))))


def test_wider_booster_with_shoulder_and_boattail_skip_are_fine():
    assert bad(N(), T(fin=replace(F, location=4)), T(L=20, fin=F)) == []  # overhang clear of the next fins
    assert bad(N(), T(fin=F), B(d=5, shoulder_length=2)) == []
    # the stage diameter skips a BoatTail nested in front of the Booster (guide §2.3)
    assert bad(N(), T(fin=F), RasPart("BoatTail", 3, 4, rear_diameter=3), B()) == []


@pytest.mark.parametrize("fin,needle", [
    (replace(F, count=2), "RAS allows 3-8"),
    (replace(F, count=9), "RAS allows 3-8"),
    (replace(F, span=0), "must be > 0"),
    (replace(F, sweep=-2001), "sweep"),
    (replace(F, location=-0.5), "distance from base"),
    (replace(F, location=41), "distance from base"),
    (replace(F, location=40), "equals the tube length"),  # GUI check 12-03: LE on the front end greys Save
    (replace(F, airfoil="Hexagonal", fx1=0.05, fx3=1), "Hexagonal needs"),  # LE < t/2
    (replace(F, airfoil="Hexagonal", fx1=3, fx3=2), "Hexagonal needs"),  # LE + TE > mean chord 4.5
    (replace(F, airfoil="Hexagonal Blunt Base", fx1=2.5), "Hexagonal Blunt Base"),
    (replace(F, airfoil="Double Wedge", fx1=4.45), "Double Wedge"),
    (replace(F, airfoil="Double Wedge", fx1=2, le_radius=0.2), "LE radius"),
])
def test_fin_rules(fin, needle):
    out = bad(N(), T(fin=fin))
    assert any(needle in m for m in out), out


def test_fins_on_a_boattail_front_end():
    # GUI check 12-03 (btedge): a BoatTail greys Save with distance from base == its length too; 0.0001 in less saves
    bt = lambda loc: RasPart("BoatTail", 3, 4, rear_diameter=3, fin=replace(F, location=loc, chord=2))
    assert any("equals the tube length" in m for m in bad(N(), T(), bt(3)))
    assert not bad(N(), T(), bt(2.9999))


@pytest.mark.parametrize("fin", [
    replace(F, count=3), replace(F, count=8), replace(F, location=39.9999), replace(F, location=0),
    replace(F, airfoil="Hexagonal", fx1=0.1, fx3=0.1), replace(F, airfoil="Hexagonal", fx1=2.25, fx3=2.25),
    replace(F, airfoil="Hexagonal Blunt Base", fx1=2.25), replace(F, airfoil="Double Wedge", fx1=4.4),
    replace(F, airfoil="Rounded", le_radius=1.0),  # not a diamond: the LE radius rule does not apply
])
def test_fin_rule_boundaries_pass(fin):
    assert bad(N(), T(fin=fin)) == []


def test_fincan_rules():
    can = RasPart("FinCan", 8, 4.2, inside_diameter=4, shoulder_length=1, fin=F)
    assert bad(N(), T(), can) == []
    for parts, needle in [((N(), T(fin=F), can), "FinCan can only be added"),
                          ((N(), T(), replace(can, fin=None)), "needs fins"),
                          ((N(), T(), replace(can, shoulder_length=0)), "OD > ID"),
                          ((N(), T(), replace(can, inside_diameter=4.2)), "OD > ID"),
                          ((N(), T(L=9), can), "negative exposed tube")]:
        out = bad(*parts)
        assert any(needle in m for m in out), (needle, out)


def test_nozzle_wider_than_base():
    assert any("nozzle exit" in m for m in bad(N(), T(fin=F), sustainer_nozzle=4.5))
    assert bad(N(), T(fin=F), sustainer_nozzle=4.0) == []


def test_examples_convert_gui_clean():
    """the bundled OpenRocket examples with recommended answers produce GUI-buildable files (no 'RAS GUI' major),
    except the known cases documented in RAS_GEOMETRY_QUESTIONS.md"""
    from pathlib import Path

    from or2ras.convert import convert_file
    from or2ras.decisions import Resolver
    from or2ras.issues import IssueLog
    known: set[str] = set()  # Pods' 0.004 in fin overhang before its Booster is an edit trap, not a violation (G4)
    ex = sorted(Path(__file__).parent.joinpath("fixtures").glob("**/*.ork"))
    if not ex:
        pytest.skip("no example .ork fixtures")
    for f in ex:
        log = IssueLog(echo=False)
        convert_file(f, Resolver("recommended", {}), log)
        hits = [i.message for i in log.issues if i.component == "RAS GUI"]
        assert not hits or f.stem in known, (f.stem, hits)


def test_tiny_fin_overhang_before_a_booster_kept_or_snapped():
    """guide §2.2.7: no Booster behind a fin overhang. OR example Pods has a strake 2.54e-4 m aft of flush: kept exact
    by default (geometry first, flagged), 'flush' is the warned non-recommended option (G4)."""
    from or2ras.convert import convert_file
    from or2ras.decisions import Resolver
    from or2ras.issues import IssueLog

    from .conftest import EXAMPLES, decided
    f = next(e for e in EXAMPLES if e.stem.startswith("Pods--powered"))
    log = IssueLog(echo=False)
    r = convert_file(f, Resolver("recommended", {}), log)
    fin = r.design.parts[2].fin
    assert 0 < fin.chord - fin.location <= 0.01
    assert any(i.component == "RAS GUI edit" and i.level == "warn" and "overhanging" in i.message for i in log.issues)
    key = next(k for k, v in decided(r).items() if k.startswith("fin-overhang:") and v == "keep")
    log2 = IssueLog(echo=False)
    fin2 = convert_file(f, Resolver("recommended", {key: "flush"}), log2).design.parts[2].fin
    assert fin2.location == fin2.chord
    assert not [i for i in log2.issues if i.component.startswith("RAS GUI")]
    assert any("flush with the aft end" in i.message and i.level == "warn" for i in log2.issues)


def test_large_overhang_is_not_offered_flush():
    from .conftest import conv, decided, doc, nose, stage, trap, tube
    r = conv(doc(stage(nose() + tube(children=trap(method="bottom", off=0.01)), "S"),
                 stage(tube(L=0.3, children=trap(name="BF")), "B")))
    assert not any(k.startswith("fin-overhang") for k in decided(r))
    assert any(i.component == "RAS GUI edit" and "overhanging" in i.message for i in r.issues.issues)


def test_transition_equal_to_the_diameter_ahead_errors():
    # probed 11-29 (#64): exact equality -> "Value was either too large or too small for a Decimal"; 0.0001 runs
    tr = RasPart("Transition", 3, 4, rear_diameter=4)
    assert any("equals" in v for v in bad(N(), T(10), tr, T(30, fin=F)))
    assert any("equals" in v for v in bad(N(), tr, T(30, fin=F)))  # right after the nose too
    near = replace(tr, rear_diameter=4.00002)
    assert not bad(N(), T(10), near, T(30, 4.00002, fin=F))
    assert any("rounds it equal" in t for t in traps(N(), T(10), near, T(30, 4.00002, fin=F)))
    assert not traps(N(), T(10), replace(tr, rear_diameter=4.0001), T(30, 4.0001, fin=F))


@pytest.mark.parametrize("nose", [replace(N(), length=0), replace(N(), diameter=0)])
def test_nose_needs_length_and_diameter(nose):
    assert any("length and diameter must be > 0" in v for v in bad(nose, T(fin=F)))


def test_read_string_keeps_transition_fore_diameter():
    from or2ras.cdx1 import read_string, write_string
    ps = [N(), T(10), RasPart("Transition", 3, 4, location=25, rear_diameter=5), T(30, 5, location=28, fin=F)]
    back = read_string(write_string(RasDesign(ps))).parts[2]
    assert (back.diameter, back.rear_diameter) == (4, 5)


@pytest.mark.parametrize("kw, needle", [
    (dict(lug_diameter=0.5), "full lug drag"), (dict(lug_length=6), "adds no drag"),
    (dict(rail_diameter=0.4), "adds no drag"), (dict(rail_height=0.3), "adds no drag")])
def test_half_filled_launch_guide_is_flagged(kw, needle):
    # probed 11-29 (#65): lug drag uses only the OD; a rail with either size 0 adds nothing
    assert any(needle in v for v in bad(N(), T(fin=F, **kw)))


def test_complete_launch_guides_pass():
    assert not bad(N(), T(fin=F, lug_diameter=0.5, lug_length=6))
    assert not bad(N(), T(fin=F, rail_diameter=0.4, rail_height=0.3))


def test_booster_right_behind_the_nose_is_fine():
    """#62 + G16 (12-01 RAS GUI edit pass): the engine runs NoseCone -> Booster and the GUI opens, edits and saves it"""
    assert bad(N(), B(fin=F)) == []
    assert traps(N(), B(fin=F)) == traps(N(), T(fin=F), B(fin=F)) == []


def test_booster_inherits_the_aft_diameter_not_the_widest():
    """audit C7.1 / guide §2.3: a sustainer that narrows 4 -> 3 hands 3 in on, so a 3 in Booster is not narrower"""
    narrowed = (N(), T(20), RasPart("Transition", 3, 4, rear_diameter=3), T(20, 3, fin=F))
    assert bad(*narrowed, B(d=3)) == []
    assert any("narrower than the stage ahead 3.0000" in v for v in bad(*narrowed, B(d=2.5)))


def test_overhang_across_a_short_finless_tube_is_a_trap():
    """audit C7.5 + G17 (12-01 RAS GUI: OK greyed): fins overhanging 2 in past a 1 in finless tube reach 1 in into the Booster"""
    over = RasFin(4, 6, 4, 3, 3, 0.2, 4)  # chord 6, Location 4: 2 in overhang
    assert any("overhang 1.0000 in past the 1.0000 in" in t for t in traps(N(), T(fin=over), T(1), B(fin=F)))
    assert not any("G17" in t for t in traps(N(), T(fin=over), T(3), B(fin=F)))
    assert bad(N(), T(fin=over), T(1), B(fin=F)) == []


def test_overhang_onto_a_finless_tube_is_a_trap():
    """G20 (12-03 RAS GUI, Nimitz part 5): a root overhanging onto the finless tube behind locks OK even when it ends
    on that tube; fins flush with their tube's aft end do not"""
    over = RasFin(4, 6, 4, 3, 3, 0.2, 4)  # chord 6, Location 4: 2 in overhang
    assert any("2.0000 in onto this tube" in t and "G20" in t for t in traps(N(), T(fin=over), T(3)))
    assert not any("G20" in t for t in traps(N(), T(fin=F), T(3)))
    assert not any("G20" in t for t in traps(N(), T(fin=over), T(1), B(fin=F)))  # G17's case
    assert bad(N(), T(fin=over), T(3)) == []


# Random rockets (nose, finned tube, optionally a transition and a second tube) from OpenRocket XML, whole
# pipeline: probed 12-02 on 2000 designs with no crash and nothing but G5. Fins longer than their tube are G5,
# a known open question (HANDOFF 6(a)), logged as major; anything else breaking a GUI rule is a converter bug.
_SHAPES = ["ogive", "conical", "ellipsoid", "power", "parabolic", "haack"]


@settings(max_examples=60, deadline=None)
@given(R=st.floats(0.005, 0.15), Ln=st.floats(0.01, 1.0), shape=st.sampled_from(_SHAPES),
       p=st.sampled_from([0.0, 0.3, 0.5, 0.75, 1.0]), Lb=st.floats(0.02, 2.0), n=st.sampled_from([3, 4, 6]),
       cr=st.floats(0.01, 0.4), ct=st.floats(0.0, 0.3), s=st.floats(0.005, 0.3), sw=st.floats(-0.1, 0.4),
       t=st.floats(0.0005, 0.01), aft=st.none() | st.tuples(st.floats(0.005, 0.4), st.floats(0.003, 0.2),
                                                             st.floats(0.02, 1.0)))
def test_random_rockets_keep_the_gui_rules(R, Ln, shape, p, Lb, n, cr, ct, s, sw, t, aft):
    from or2ras.cdx1 import read_string, write_string

    from .conftest import IN, conv, doc, nose, stage, transition, trap, tube

    body = nose(Ln, R, shape, p) + tube(Lb, R, children=trap(n, cr, ct, s, sw, t))
    total = Ln + Lb
    if aft:
        Lt, R1, L2 = aft
        body += transition(Lt, R, R1) + tube(L2, R1)
        total += Lt + L2
    res = conv(doc(stage(body)), nozzle_in=None)  # nozzle left unknown, the recommended answer
    d = res.design
    assert [v for v in gui_violations(d) if "G5" not in v] == []
    majors = [i.message for i in res.issues.issues if i.level == "major" and i.component == "RAS GUI"]
    assert len(majors) == len(gui_violations(d))  # every violation reaches the log
    assert all(abs(a.location + a.length - b.location) < 1e-3 for a, b in zip(d.parts, d.parts[1:]))  # no gaps
    # an elliptical nose of length <= radius cannot run in RAS (#59): it is written longer, and the log says by how much
    longer = sum(float(m) for i in res.issues.issues for m in re.findall(r"written ([\d.]+) in longer", i.message))
    assert sum(q.length for q in d.parts) == pytest.approx(total / IN + longer, abs=1e-3)
    assert write_string(read_string(res.xml)) == res.xml


# Same for a sustainer with a booster stage under it (same diameter, or wider behind a transition) and freeform
# fins drawn from random points: probed 12-02 on 800 designs, all clean.
_FIN = st.one_of(
    st.tuples(st.just("trap"), st.sampled_from([3, 4]), st.floats(0.02, 0.3), st.floats(0.0, 0.2), st.floats(0.01, 0.2),
              st.floats(-0.05, 0.3)),
    st.tuples(st.just("free"), st.sampled_from([3, 4]), st.floats(0.02, 0.3),
              st.lists(st.tuples(st.floats(0.0, 1.0), st.floats(0.01, 0.15)), min_size=1, max_size=4)))


def _fins(f):
    from .conftest import freeform, trap

    if f[0] == "trap":
        return trap(*f[1:], t=0.003)
    _, n, root, mid = f
    return freeform([(0.0, 0.0)] + [(x * root, y) for x, y in mid] + [(root, 0.0)], n)


@settings(max_examples=40, deadline=None)
@given(R=st.floats(0.01, 0.1), Ln=st.floats(0.05, 0.6), Lb=st.floats(0.1, 1.5), f1=_FIN,
       booster=st.none() | st.tuples(st.floats(1.0, 1.5), st.floats(0.01, 0.2), st.floats(0.1, 1.0), _FIN))
def test_random_staged_rockets_keep_the_gui_rules(R, Ln, Lb, f1, booster):
    from or2ras.cdx1 import read_string, write_string

    from .conftest import conv, doc, nose, stage, transition, tube

    stages = [stage(nose(Ln, R) + tube(Lb, R, children=_fins(f1)), "Sustainer")]
    if booster:
        k, Lt, L2, f2 = booster
        Rb = R * k if k > 1.05 else R  # same diameter about a third of the time
        stages.append(stage((transition(Lt, R, Rb, name="Int") if Rb != R else "")
                            + tube(L2, Rb, name="BT", children=_fins(f2)), "Booster"))
    res = conv(doc(*stages), nozzle_in=None)
    d = res.design
    assert [v for v in gui_violations(d) if "G5" not in v] == []
    assert any(q.kind == "Booster" for q in d.parts) == bool(booster)  # the lower stage really is a RAS Booster
    assert all(abs(a.location + a.length - b.location) < 1e-3 for a, b in zip(d.parts, d.parts[1:]))
    assert write_string(read_string(res.xml)) == res.xml


# 1 to 4 stages with a launch lug / rail buttons on the sustainer, stages answered either way: never more than 2
# RAS Boosters (a 3rd crashes RAS's GUI), and the rules hold. Probed 12-02 on 2400 designs, all clean.
@settings(max_examples=40, deadline=None)
@given(R=st.floats(0.01, 0.1), Lb=st.floats(0.1, 1.5), n=st.integers(1, 4), boosters=st.booleans(),
       lg=st.none() | st.tuples(st.floats(0.001, 0.01), st.floats(0.005, 0.2), st.floats(-0.1, 1.0), st.integers(1, 2)),
       rb=st.none() | st.tuples(st.floats(0.002, 0.02), st.floats(0.001, 0.02), st.floats(-0.1, 1.0), st.integers(1, 3)))
def test_random_stacks_and_launch_guides_keep_the_gui_rules(R, Lb, n, boosters, lg, rb):
    from or2ras.cdx1 import read_string, write_string

    from .conftest import conv, doc, lug, nose, rail, stage, trap, tube

    kids = trap() + (lug(*lg[:2], off=lg[2] * Lb, n=lg[3]) if lg else "")
    kids += rail(*rb[:2], off=rb[2] * Lb, n=rb[3]) if rb else ""
    stages = [stage(nose(0.3, R) + tube(Lb, R, children=kids), "Sustainer")]
    stages += [stage(tube(0.5, R, name=f"B{j}", children=trap()), f"Booster{j}") for j in range(n - 1)]
    res = conv(doc(*stages), {"stages": "boosters"} if boosters and n > 1 else None, nozzle_in=None)
    d = res.design
    assert sum(q.kind == "Booster" for q in d.parts) <= 2
    assert [v for v in gui_violations(d) if "G5" not in v] == []
    assert all(abs(a.location + a.length - b.location) < 1e-3 for a, b in zip(d.parts, d.parts[1:]))
    assert write_string(read_string(res.xml)) == res.xml

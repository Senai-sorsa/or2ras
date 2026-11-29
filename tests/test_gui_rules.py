"""gui_rules: the user's guide's RAS GUI geometry rules (rasaero_ii_geometry_rules_complete.md), one test per rule,
plus every example rocket converting with no violation. User 11-29: what RAS's GUI cannot open is not valid geometry."""
from dataclasses import replace

import pytest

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
    (replace(F, airfoil="Hexagonal", fx1=0.05, fx3=1), "Hexagonal needs"),  # LE < t/2
    (replace(F, airfoil="Hexagonal", fx1=3, fx3=2), "Hexagonal needs"),  # LE + TE > mean chord 4.5
    (replace(F, airfoil="Hexagonal Blunt Base", fx1=2.5), "Hexagonal Blunt Base"),
    (replace(F, airfoil="Double Wedge", fx1=4.45), "Double Wedge"),
    (replace(F, airfoil="Double Wedge", fx1=2, le_radius=0.2), "LE radius"),
])
def test_fin_rules(fin, needle):
    out = bad(N(), T(fin=fin))
    assert any(needle in m for m in out), out


@pytest.mark.parametrize("fin", [
    replace(F, count=3), replace(F, count=8), replace(F, location=40), replace(F, location=0),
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
    assert any("G4" in i.message and i.level == "warn" for i in log2.issues)


def test_large_overhang_is_not_offered_flush():
    from .conftest import conv, decided, doc, nose, stage, trap, tube
    r = conv(doc(stage(nose() + tube(children=trap(method="bottom", off=0.01)), "S"),
                 stage(tube(L=0.3, children=trap(name="BF")), "B")))
    assert not any(k.startswith("fin-overhang") for k in decided(r))
    assert any(i.component == "RAS GUI edit" and "overhanging" in i.message for i in r.issues.issues)

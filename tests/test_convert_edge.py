"""Synthetic edge cases: one awkward OpenRocket feature per test."""

import math
import re

import pytest

from or2ras.cdx1 import read_string
from or2ras.decisions import DecisionError
from or2ras.gui_rules import gui_violations
from or2ras.oracles import ras_available

from .conftest import IN, body, conv, decided, doc, freeform, lug, msgs, nose, rail, stage, transition, trap, tube


def simple(children=trap(), extra_body=""):
    return doc(stage(nose() + tube(children=children) + extra_body))


def test_plain_rocket_maps_one_to_one():
    r = conv(simple())
    kinds = [p.kind for p in r.design.parts]
    assert kinds == ["NoseCone", "BodyTube"]
    nc, bt = r.design.parts
    assert nc.shape == "Tangent Ogive" and nc.length == pytest.approx(0.3 / IN)
    assert bt.diameter == pytest.approx(0.1 / IN) and bt.length == pytest.approx(1.0 / IN)
    f = bt.fin
    assert (f.count, f.chord, f.span, f.sweep, f.tip_chord) == pytest.approx((4, 0.2 / IN, 0.1 / IN, 0.05 / IN, 0.1 / IN))
    assert f.location == pytest.approx(f.chord)  # flush with the aft end
    assert {d.id for d in r.decisions} <= {"surface", "turbulence", "modified-barrowman"}


def test_fin_offset_from_bottom():
    r = conv(simple(trap(method="bottom", off=-0.1)))
    f = r.design.parts[1].fin
    assert f.location == pytest.approx((0.2 + 0.1) / IN)


def test_fin_offset_from_top():
    r = conv(simple(trap(method="top", off=0.5)))
    f = r.design.parts[1].fin
    assert f.location == pytest.approx((1.0 - 0.5) / IN)


@pytest.mark.parametrize("cs,airfoil", [("square", "Square"), ("rounded", "Rounded")])
def test_cross_sections(cs, airfoil):
    f = conv(simple(trap(cs=cs))).design.parts[1].fin
    assert f.airfoil == airfoil
    if cs == "rounded":
        assert f.le_radius == pytest.approx(0.004 / IN / 2)


@pytest.mark.parametrize("mach,expect", [(None, "Subsonic NACA"), (0.5, "Subsonic NACA"), (2.0, "Subsonic NACA")])
def test_airfoil_recommends_the_rounded_section_at_any_mach(mach, expect):
    """geometry first (user 11-28): OpenRocket's airfoil has a rounded nose, so Subsonic NACA whatever the speed"""
    sim = "" if mach is None else (f"<simulations><simulation><flightdata maxmach=\"{mach}\"/></simulation>"
                                   "</simulations>")
    r = conv(doc(stage(nose() + tube(children=trap(cs="airfoil"))), sim=sim))
    assert r.design.parts[1].fin.airfoil == expect
    assert any(k.startswith("fin-airfoil") for k in decided(r))
    assert conv(doc(stage(nose() + tube(children=trap(cs="airfoil"))), sim=sim),
                {"fin-airfoil:Fins": "Biconvex"}).design.parts[1].fin.airfoil == "Biconvex"


@pytest.mark.parametrize("n", [3, 5, 6, 7, 8])
def test_counts_ras_takes_directly(n):
    r = conv(simple(trap(n=n)))
    assert r.design.parts[1].fin.count == n and not any(k.startswith("fin-count") for k in decided(r))


@pytest.mark.parametrize("n,expect", [(1, 3), (2, 3), (9, 8), (12, 8)])
def test_fin_count_out_of_range_recommends_same_shape(n, expect):
    """geometry first (user 11-28): the recommended answer keeps the fin planform; only the count changes"""
    r = conv(simple(trap(n=n)))
    f = r.design.parts[1].fin
    assert f.count == expect and decided(r)["fin-count:Fins"] == "nearest"
    assert (f.chord, f.tip_chord, f.span, f.sweep) == pytest.approx((0.2 / IN, 0.1 / IN, 0.1 / IN, 0.05 / IN))


def test_fin_count_has_no_cna_resizing_choice():
    """geometry-first (permanent rule, user 11-29): no span-scaled-for-CNa option"""
    with pytest.raises(DecisionError):
        conv(simple(trap(n=2)), {"fin-count:Fins": "cna"})


@pytest.mark.parametrize("n,note", [(4, False), (5, True), (6, True), (8, True)])
def test_valid_many_fins_note_ras_count_factor(n, note):
    r = conv(simple(trap(n=n)))
    assert r.design.parts[1].fin.count == n and "fin-count:Fins" not in decided(r)
    assert any("0.875" in i.message for i in r.issues.issues) == note


def test_fin_count_nearest_and_drop():
    r = conv(simple(trap(n=2)), {"fin-count:Fins": "nearest"})
    assert r.design.parts[1].fin.count == 3 and r.design.parts[1].fin.span == pytest.approx(0.1 / IN)
    r = conv(simple(trap(n=2)), {"fin-count:Fins": "drop"})
    assert r.design.parts[1].fin is None and any("dropped" in m for m in msgs(r, "major"))


def test_invalid_override_key_raises():
    with pytest.raises(DecisionError):
        conv(simple(trap(n=2)), {"fin-count:Fins": "banana"})


def test_freeform_fins_best_fit_outline():
    pts = [(0, 0), (0.05, 0.08), (0.12, 0.1), (0.15, 0.02), (0.2, 0)]
    r = conv(simple(freeform(pts, n=3)))
    f = r.design.parts[1].fin
    assert f.chord == pytest.approx(0.2 / IN) and f.count == 3 and f.span == pytest.approx(0.1 / IN)
    assert f.location == pytest.approx(f.chord)
    assert any("best-fit trapezoid" in m for m in msgs(r, "warn"))
    assert "fin-shape:FF" not in decided(r)  # one geometric answer: no area/centroid-equivalent option


def test_trapezoid_drawn_as_freeform_converts_exactly():
    pts = [(0, 0), (0.06, 0.08), (0.11, 0.08), (0.15, 0)]
    r = conv(simple(freeform(pts, n=4)))
    f = r.design.parts[1].fin
    assert (f.chord, f.tip_chord, f.span, f.sweep) == pytest.approx((0.15 / IN, 0.05 / IN, 0.08 / IN, 0.06 / IN),
                                                                    abs=1e-4)
    assert any("0.0% of the fin area" in m for m in msgs(r, "warn"))


def test_freeform_that_no_trapezoid_fits_is_major():
    pts = [(0, 0), (0.0, 0.1), (0.02, 0.1), (0.02, 0.01), (0.15, 0.01), (0.15, 0)]  # L-shape: tall thin + flat strip
    r = conv(simple(freeform(pts, n=3)))
    assert any("best-fit trapezoid" in m for m in msgs(r, "major"))


def test_boattail():
    r = conv(simple(extra_body=transition(L=0.1, R0=0.05, R1=0.035)))
    kinds = [p.kind for p in r.design.parts]
    assert kinds == ["NoseCone", "BodyTube", "BoatTail"]
    assert r.design.parts[2].rear_diameter == pytest.approx(0.07 / IN)


def test_mid_body_transition():
    xml = doc(stage(nose() + tube(L=0.5, name="Upper") + transition(L=0.1, R0=0.05, R1=0.04)
                    + tube(L=0.6, R=0.04, children=trap())))
    kinds = [p.kind for p in conv(xml).design.parts]
    assert kinds == ["NoseCone", "BodyTube", "Transition", "BodyTube"]


def test_zero_length_transition_skipped():
    xml = doc(stage(nose() + tube(L=0.5, name="A") + transition(L=0.0, R0=0.05, R1=0.05)
                    + tube(L=0.5, name="B", children=trap())))
    kinds = [p.kind for p in conv(xml).design.parts]
    assert "Transition" not in kinds


def test_equal_diameter_tubes_merge_or_chain():
    xml = doc(stage(nose() + tube(L=0.5, name="A") + tube(L=0.5, name="B", children=trap())))
    parts = body(conv(xml))
    assert sum(p.length for p in parts[1:]) == pytest.approx(1.0 / IN)
    assert all(p.diameter == pytest.approx(0.1 / IN) for p in parts)


def test_step_up_becomes_fincan():
    xml = doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=trap())))
    r = conv(xml)
    assert decided(r)["step:Can"] == "fincan"
    fc = r.design.parts[-1]
    assert fc.kind == "FinCan" and fc.fin is not None
    rise = (0.11 - 0.10) / 2 / IN  # recommended: a 15 deg cone (RAS shoulders are cones only, #47)
    assert decided(r)["fincan-shoulder:Can"] == "ramp15"
    assert fc.shoulder_length == pytest.approx(rise / math.tan(math.radians(15)))


def test_fincan_shoulder_steeper_choice():
    xml = doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=trap())))
    rise = (0.11 - 0.10) / 2 / IN
    r = conv(xml, {"fincan-shoulder:Can": "ramp30"})
    assert r.design.parts[-1].shoulder_length == pytest.approx(rise / math.tan(math.radians(30)))
    assert [m for m in msgs(r, "warn") if "30 deg cone shoulder" in m]


def test_fincan_overlays_a_tube_so_length_is_kept():
    # RAS FinCan is a sleeve over the aft end of the tube in front (probed #21): the tube must be written under it
    xml = doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=trap())))
    parts = conv(xml).design.parts
    under, fc = parts[-2], parts[-1]
    assert under.kind == "BodyTube" and under.length == pytest.approx(fc.length) and under.fin is None
    assert under.diameter == pytest.approx(0.1 / IN) and fc.inside_diameter == pytest.approx(under.diameter)
    assert sum(p.length for p in parts if p.kind != "FinCan") == pytest.approx((0.3 + 1.1) / IN)
    plain = conv(doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, name="T", children=trap())))).design.parts
    assert fc.fin.location == pytest.approx(next(p for p in plain if p.fin).fin.location)  # same station from the aft end


def test_small_step_still_recommends_ramp():
    r = conv(doc(stage(nose() + tube(L=0.6, name="A") + tube(L=0.5, R=0.0495, name="B", children=trap()))))
    assert decided(r)["step:B"] == "ramp"  # 1 %: the ramp keeps the diameter (geometry-first)


def test_step_down_needs_ramp():
    xml = doc(stage(nose() + tube(L=0.6, name="A") + tube(L=0.5, R=0.04, name="B", children=trap())))
    r = conv(xml)
    assert decided(r)["step:B"] == "ramp"
    assert any(p.kind == "Transition" for p in r.design.parts)
    assert sum(p.length for p in r.design.parts) == pytest.approx((0.3 + 1.1) / IN)  # length kept
    r2 = conv(xml, {"step:B": "ignore"})
    assert any("step" in m.lower() for m in msgs(r2))


def lug_entries(r):
    tubes = [p for p in r.design.parts if p.kind == "BodyTube"]
    return tubes, sum(p.lug_length > 0 for p in tubes)


def test_lugs_pair_into_ras_entries():
    """RAS User's Manual pp. 21-22 (#8): one launch lug entry is two lugs, entered by one lug's OD / length"""
    r = conv(simple(trap() + lug(name="L1", off=0.1) + lug(name="L2", off=0.6)))
    tubes, n = lug_entries(r)
    assert n == 1 and any("2 launch lugs -> 1 RAS entry" in m for m in msgs(r, "info"))
    assert not any("RAS counts" in m for m in msgs(r, "warn"))
    r = conv(simple(trap() + lug(name="L1", off=0.1, n=2) + lug(name="L2", off=0.6, n=2)))
    tubes, n = lug_entries(r)  # 4 lugs -> 2 entries on consecutive tube sections
    assert len(tubes) >= 2 and n == 2
    assert sum(p.length for p in tubes) == pytest.approx(1.0 / IN)
    assert sum(p.fin is not None for p in tubes) == 1 and tubes[-1].fin is not None
    r = conv(simple(trap() + lug()))  # one lug: RAS still charges a pair
    assert lug_entries(r)[1] == 1 and any("RAS counts 2" in m for m in msgs(r, "warn"))


def test_odd_rail_button_count_warns():
    r = conv(simple(trap() + rail(n=3)))
    assert sum(p.rail_diameter > 0 for p in r.design.parts) == 2 and any("RAS counts 4" in m for m in msgs(r, "warn"))


@pytest.mark.parametrize("R,level", [(0.004, "info"), (0.01, "warn")])
def test_lug_drag_note_scales_with_diameter_squared(R, level):
    r = conv(simple(trap() + lug(R=R)))
    notes = [m for m in msgs(r, level) if "lug" in m and "dCD" in m]
    assert len(notes) == 1 and f"{5.75 * (2 * R / 0.1) ** 2:.3f}" in notes[0]



@pytest.mark.parametrize("D,H,level", [(0.006, 0.005, "info"), (0.01, 0.008, "warn")])
def test_rail_buttons_map_to_one_guide_entry(D, H, level):
    r = conv(simple(trap() + rail(D=D, H=H, n=2)))
    bt = r.design.parts[1]
    assert (bt.rail_diameter, bt.rail_height) == pytest.approx((D / IN, H / IN))  # one button's size (#2)
    assert any("2 rail guides -> 1 RAS entry" in m for m in msgs(r, "info"))
    dcd = 6.73 * D * H / 0.1 ** 2  # d*h/Dref^2 is unit-free
    assert sum(f"dCD {dcd:.3f}" in m and "rail guide" in m for m in msgs(r, level)) == 1


def test_canards_and_main_fins_split_tube():
    r = conv(simple(trap(name="Main") + trap(name="Canard", method="top", off=0.05, cr=0.06, ct=0.03, s=0.03)))
    tubes = [p for p in r.design.parts if p.kind == "BodyTube"]
    assert sum(p.fin is not None for p in tubes) == 2


def test_unlike_sets_at_one_station_combine():
    """geometry-first: the combined set takes the per-fin average of every dimension, not an area/CNa match"""
    r = conv(simple(trap(n=1, name="Vertical") + trap(n=2, name="Ventral", cr=0.12, ct=0.04, s=0.07)))
    assert decided(r)["fin-combine:Vertical"] == "combine"
    f = r.design.parts[1].fin
    assert f.count == 3
    avg = lambda a, b: (a + 2 * b) / 3 / IN  # noqa: E731  1 vertical + 2 ventral
    assert (f.chord, f.tip_chord, f.span) == pytest.approx((avg(0.2, 0.12), avg(0.1, 0.04), avg(0.1, 0.07)))
    assert any("per-fin average outline" in m for m in msgs(r, "warn"))


def test_unlike_sets_separate_keeps_each_shape():
    r = conv(simple(trap(n=1, name="Vertical") + trap(n=2, name="Ventral", s=0.07)), {"fin-combine:Vertical": "separate"})
    spans = sorted(round(p.fin.span * IN, 6) for p in r.design.parts if p.fin is not None)
    assert spans == [0.07, 0.1]


def _tf(n=6, L=0.1, radius="0.02", t=0.001):
    return (f"<tubefinset><name>TF</name><finish>normal</finish><fincount>{n}</fincount><length>{L}</length>"
            f"<radius>{radius}</radius><thickness>{t}</thickness></tubefinset>")


def _g(s, R, L):  # Barrowman rectangular-fin CNa shape, independent of the converter's copy
    return (1 + R / (s + R)) * s * s / (1 + math.sqrt(1 + (s / L) ** 2))


def test_tube_fins_default_to_planar_fins_of_the_same_size():
    r = conv(simple(_tf()))
    assert decided(r)["tube-fins:TF"] == "same"
    f = next(p.fin for p in r.design.parts if p.fin is not None)
    assert f.count == 6 and f.chord == pytest.approx(0.1 / IN) and f.tip_chord == pytest.approx(f.chord)
    assert f.span == pytest.approx(0.04 / IN) and f.thickness == pytest.approx(0.001 / IN)  # tube D, tube wall
    assert f.sweep == pytest.approx(0.0)
    assert any("same size" in m and "tube interior" in m for m in msgs(r, "warn"))


def test_tube_fins_have_no_lift_sized_standin():
    with pytest.raises(DecisionError):
        conv(simple(_tf()), {"tube-fins:TF": "standin"})


def test_booster_only_tube_fins_offer_no_drop():
    """fuzz 11-29: a booster whose only fins are tube fins was offered 'drop', which always fails (finless booster)"""
    sus = stage(nose() + tube(children=trap()), "Sust")
    r = conv(doc(sus, stage(tube(L=0.3, children=_tf()), "B")), {"stages": "boosters"})
    d = next(x for x in r.decisions if x.id == "tube-fins:TF")
    assert [c.key for c in d.choices] == ["same"] and r.ok and r.design.parts[-1].fin.count == 6
    with pytest.raises(DecisionError):
        conv(doc(sus, stage(tube(L=0.3, children=_tf()), "B")), {"stages": "boosters", "tube-fins:TF": "drop"})
    # with planar fins beside them the tube fins may still be dropped
    r = conv(doc(sus, stage(tube(L=0.3, children=trap(name="F") + _tf()), "B")), {"stages": "boosters"})
    assert "drop" in [c.key for c in next(x for x in r.decisions if x.id == "tube-fins:TF").choices]
    # two tube-fin sets only: the first is locked, dropping the second still leaves the booster finned
    tf2 = _tf(L=0.05).replace("<name>TF</name>", "<name>TF2</name>")
    r = conv(doc(sus, stage(tube(L=0.3, children=_tf() + tf2), "B")), {"stages": "boosters", "tube-fins:TF2": "drop"})
    assert r.ok and r.design.parts[-1].kind == "Booster" and r.design.parts[-1].fin.count == 6


def test_tube_fins_drop_choice():
    r = conv(simple(trap() + _tf()), {"tube-fins:TF": "drop"})
    assert any("tube fins dropped" in m for m in msgs(r, "major"))
    assert sum(p.fin is not None for p in r.design.parts) == 1


@pytest.mark.parametrize("radius", ["auto", "auto 0.0123", "0.0123"])
def test_tube_fin_radius_auto_and_cached(radius):
    """auto with no cached value -> touching tubes (n=6: ro = R); 'auto X' -> X, like OpenRocket stores it."""
    f = next(p.fin for p in conv(simple(_tf(radius=radius))).design.parts if p.fin is not None)
    ro = 0.05 if radius == "auto" else 0.0123
    assert f.span * IN == pytest.approx(2 * ro, rel=1e-6)


def test_tube_fins_without_size_dropped():
    r = conv(simple(trap() + _tf(L=0.0)))
    assert any("no length / radius" in m for m in msgs(r, "major"))


def test_booster_tube_fins_same_size():
    xml = doc(stage(nose() + tube(children=trap()), "Sust"), stage(tube(L=0.5, children=_tf(n=4)), "Boost"))
    r = conv(xml)
    b = r.design.boosters[0]
    assert b.fin is not None and b.fin.count == 4 and not any("without fins" in m for m in msgs(r, "error"))


def test_fins_on_nose_dropped():
    xml = doc(stage(nose(children=trap(name="NoseFins", cr=0.05, ct=0.02, s=0.02)) + tube(children=trap())))
    r = conv(xml)
    assert r.design.parts[0].fin is None


def test_two_stage_booster():
    xml = doc(stage(nose() + tube(children=trap()), "Sust"), stage(tube(L=0.5, children=trap(name="BF")), "Boost"))
    r = conv(xml)
    assert r.config == "stack" and len(r.design.boosters) == 1
    b = r.design.boosters[0]
    assert b.fin is not None and b.length == pytest.approx(0.5 / IN)


def test_booster_shoulder_is_outside_length():
    """probed: RAS puts ShoulderLength in front of Length, so Length + shoulder = OR stage length."""
    xml = doc(stage(nose() + tube(children=trap()), "Sust"),
              stage(transition(L=0.05, R0=0.05, R1=0.07) + tube(L=0.5, R=0.07, children=trap(name="BF")), "Boost"))
    b = conv(xml).design.boosters[0]
    assert b.shoulder_length == pytest.approx(0.05 / IN) and b.length == pytest.approx(0.5 / IN)
    assert b.diameter == pytest.approx(0.14 / IN) and b.inside_diameter == pytest.approx(0.1 / IN)


def test_booster_tail_becomes_trailing_boattail():
    """probed #19: Booster boattail fields are aero-ignored and a BoatTail part after the last Booster is modelled.
    User GUI checks 11-29: both open and save (G1, G2), so the modelled BoatTail part is the default; the fields add
    no length in RAS (G8) and are the warned alternative."""
    xml = doc(stage(nose() + tube(children=trap()), "Sust"),
              stage(tube(L=0.5, children=trap(name="BF", method="bottom", off=0.0)) + transition(L=0.06, R1=0.035),
                    "Boost"))
    assert decided(conv(xml))["booster-tail:Boost"] == "boattail-part"
    d = conv(xml, {"booster-tail:Boost": "booster-fields"})
    b = d.design.parts[-1]
    assert b.kind == "Booster" and b.length == pytest.approx(0.5 / IN)
    assert b.boattail_length == pytest.approx(0.06 / IN) and b.rear_diameter == pytest.approx(0.07 / IN)
    assert b.fin.location == pytest.approx(b.fin.chord)
    back = read_string(d.xml).parts[-1]
    assert back.boattail_length == pytest.approx(0.06 / IN, abs=1e-5) and back.rear_diameter == pytest.approx(0.07 / IN, abs=1e-5)
    assert any("#19" in m and "ignore" in m and "G8" in m for m in msgs(d, "warn"))
    from or2ras.gui_rules import gui_edit_traps, gui_violations
    assert gui_violations(d.design) == [] and gui_edit_traps(d.design) == []
    r = conv(xml)
    kinds = [p.kind for p in r.design.parts]
    assert kinds[-2:] == ["Booster", "BoatTail"]
    b, bt = r.design.parts[-2:]
    assert b.boattail_length == 0 and b.length == pytest.approx(0.5 / IN)
    assert bt.length == pytest.approx(0.06 / IN) and bt.rear_diameter == pytest.approx(0.07 / IN)
    assert b.fin.location == pytest.approx(b.fin.chord)  # measured from the cylinder's aft end, not the tail's
    assert read_string(r.xml).parts[-1].kind == "BoatTail"
    assert gui_violations(r.design) == [] and gui_edit_traps(r.design) == []  # G2
    assert any("G2" in m and "Location skips" in m for m in msgs(r, "warn"))


def test_booster_flare_becomes_trailing_transition():
    """probed #60: a flare at the last booster's end; a Transition after the Booster runs in the engine (exact
    geometry). User GUI check 11-29 (G3): it opens, computes and saves, so it is the default."""
    xml = doc(stage(nose() + tube(children=trap()), "Sust"),
              stage(tube(L=0.5, children=trap(name="BF")) + transition(L=0.06, R0=0.05, R1=0.1), "Boost"))
    assert decided(conv(xml))["booster-flare:Boost"] == "transition"
    r = conv(xml)
    b, tr = r.design.parts[-2:]
    assert (b.kind, tr.kind) == ("Booster", "Transition")
    assert b.length == pytest.approx(0.5 / IN) and tr.length == pytest.approx(0.06 / IN)
    assert tr.rear_diameter == pytest.approx(0.2 / IN) and b.fin.location == pytest.approx(b.fin.chord)
    assert tr.location == pytest.approx(b.location + b.length)
    assert any("#60" in m and "G3" in m for m in msgs(r, "warn"))
    from or2ras.gui_rules import gui_violations
    assert gui_violations(r.design) == []
    parts = read_string(r.xml).parts
    assert parts[-1].kind == "Transition" and parts[-1].rear_diameter == pytest.approx(0.2 / IN, abs=1e-5)
    c = conv(xml, {"booster-flare:Boost": "cylinder"})
    assert c.design.parts[-1].kind == "Booster" and c.design.parts[-1].length == pytest.approx(0.56 / IN)
    assert any("flare" in m and "dropped" in m for m in msgs(c, "warn"))


def test_inner_booster_flare_kept_as_transition():
    """user GUI check G15 (11-29): Booster, flare Transition, Booster opens; booster 2's Prev. Stage Diameter is the
    flare's rear and its OD is kept, so it needs no shoulder. Engine: = single-body twin (#62 case 4)."""
    boost = lambda n, R=0.05, extra="": stage(tube(L=0.3, R=R, children=trap(name=n)) + extra, n)
    xml = doc(stage(nose() + tube(children=trap()), "Sust"),
              boost("B1", extra=transition(L=0.04, R0=0.05, R1=0.07)), boost("B2", R=0.07))
    r = conv(xml, {"stages": "boosters"})
    assert decided(r)["booster-flare:B1"] == "transition"
    b1, tr, b2 = r.design.parts[-3:]
    assert [b1.kind, tr.kind, b2.kind] == ["Booster", "Transition", "Booster"]
    assert tr.rear_diameter == pytest.approx(0.14 / IN) and b2.diameter == pytest.approx(0.14 / IN)
    assert b2.shoulder_length == 0 and b1.length == pytest.approx(0.3 / IN)
    assert tr.location == pytest.approx(b1.location + b1.length) and b2.location == pytest.approx(tr.location + tr.length)
    assert any("G15" in m for m in msgs(r, "warn"))
    from or2ras.gui_rules import gui_edit_traps, gui_violations
    assert gui_violations(r.design) == [] and gui_edit_traps(r.design) == []
    back = read_string(r.xml).parts
    assert [p.kind for p in back][-3:] == ["Booster", "Transition", "Booster"]
    c = conv(xml, {"stages": "boosters", "booster-flare:B1": "cylinder"})
    assert [p.kind for p in c.design.parts][-2:] == ["Booster", "Booster"]
    assert c.design.parts[-2].length == pytest.approx(0.34 / IN)
    assert any("flare" in m and "plain cylinder" in m for m in msgs(c, "warn"))


def test_inner_booster_flare_into_narrower_booster():
    """flare wider than booster 2: a Transition would leave booster 2 narrower than the stage ahead (G6 violation),
    so the cylinder is recommended there; the Transition stays a choice and gets the G6 shoulder and violation"""
    boost = lambda n, extra="": stage(tube(L=0.3, children=trap(name=n)) + extra, n)
    xml = doc(stage(nose() + tube(children=trap()), "Sust"),
              boost("B1", transition(L=0.04, R0=0.05, R1=0.07)), boost("B2"))
    from or2ras.gui_rules import gui_violations
    r = conv(xml, {"stages": "boosters"})
    assert decided(r)["booster-flare:B1"] == "cylinder"
    assert [p.kind for p in r.design.parts][-2:] == ["Booster", "Booster"] and gui_violations(r.design) == []
    t = conv(xml, {"stages": "boosters", "booster-flare:B1": "transition"})
    assert [p.kind for p in t.design.parts][-3:] == ["Booster", "Transition", "Booster"]
    assert t.design.parts[-1].shoulder_length > 0 and any("G6" in v for v in gui_violations(t.design))


def test_stack_locations_are_cumulative_with_shoulder_and_tail():
    """probed #34: RAS places BoatTail lift by <Location> (0 moved the stack CP 6-14 in). Fore end from the tip,
    over the whole stack; a Booster's shoulder sits in front of its Length."""
    xml = doc(stage(nose(L=0.3) + tube(L=0.8, children=trap()), "Sust"),
              stage(transition(L=0.05, R0=0.05, R1=0.07) + tube(L=0.5, R=0.07, children=trap(name="BF"))
                    + transition(L=0.06, R0=0.07, R1=0.05), "Boost"))
    fields = read_string(conv(xml, {"booster-tail:Boost": "booster-fields"}).xml).parts[-1]
    assert fields.boattail_length == pytest.approx(0.06 / IN, abs=1e-5)
    parts = read_string(conv(xml).xml).parts
    assert [p.kind for p in parts] == ["NoseCone", "BodyTube", "Booster", "BoatTail"]
    assert parts[1].location == pytest.approx(0.3 / IN)
    assert parts[2].location == pytest.approx(1.10 / IN)  # the shoulder's fore end (probed: sets its lift station)
    assert parts[3].location == pytest.approx(1.65 / IN)  # Location + shoulder + Length


def test_sustainer_tail_nests_in_booster_which_absorbs_its_length():
    """probed #34: RAS stacks a booster right after the last non-BoatTail part (the tail nests inside it). The
    booster is lengthened by the tail so its fins and aft end stay at OR's stations."""
    sus = nose(L=0.3) + tube(L=0.6, children=trap(name="SF")) + transition(L=0.05, R0=0.05, R1=0.04, name="Tail")
    boost = transition(L=0.03, R0=0.05, R1=0.06, name="Sh") + tube(L=0.4, R=0.06, name="BT", children=trap(name="BF"))
    r = conv(doc(stage(sus, "Sus"), stage(boost, "Boost")), {"stages": "boosters"})
    parts = read_string(r.xml).parts
    tail, b = parts[-2], parts[-1]
    assert tail.kind == "BoatTail" and b.kind == "Booster"
    assert tail.location == pytest.approx(0.9 / IN)
    assert b.shoulder_length == pytest.approx(0.03 / IN) and b.length == pytest.approx(0.45 / IN)
    assert b.location == pytest.approx(0.95 / IN)  # shoulder lift where OR has the shoulder, behind the tail
    assert b.inside_diameter == pytest.approx(0.1 / IN)  # from the tube the tail nests behind
    assert b.fin.location == pytest.approx(b.fin.chord)


def test_fincan_location_is_the_tube_under_it():
    xml = doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=trap())))
    under, fc = conv(xml).design.parts[-2:]
    assert fc.location == pytest.approx(under.location)


def test_intermediate_booster_tail_dropped():
    boost = lambda n: stage(tube(L=0.3, children=trap(name=n)) + transition(L=0.04, R1=0.04), n)
    r = conv(doc(stage(nose() + tube(children=trap()), "Sust"), boost("B1"), boost("B2")), {"stages": "boosters"})
    kinds = [p.kind for p in r.design.parts]
    assert kinds[-3:] == ["Booster", "Booster", "BoatTail"]  # only the last booster keeps its tail (G2)
    assert r.design.parts[-3].boattail_length == 0 and r.design.parts[-2].boattail_length == 0
    assert any("dropped" in m and "next booster" in m for m in msgs(r, "warn"))


def test_booster_too_short_after_shoulder_is_clamped():
    xml = doc(stage(nose() + tube(children=trap()), "Sust"),
              stage(transition(L=0.05, R0=0.05, R1=0.07) + tube(L=0.01, R=0.07, children=trap(name="BF", cr=0.01, ct=0.005)),
                    "Boost"))
    r = conv(xml)
    assert r.design.boosters[0].length == pytest.approx(1.0)
    assert any("cylinder only" in m for m in msgs(r, "warn"))


def test_booster_only_fin_set_cannot_be_dropped():  # plan C: 'drop' was offered there and then failed the run
    xml = doc(stage(nose() + tube(children=trap()), "Sust"), stage(tube(L=0.5, children=trap(name="BF", n=12)), "Boost"))
    r = conv(xml)
    d = next(d for d in r.decisions if d.id == "fin-count:BF")
    assert [c.key for c in d.choices] == ["nearest"] and r.ok and r.design.boosters[0].fin.count == 8
    with pytest.raises(Exception, match="valid keys are nearest"):
        conv(xml, {"fin-count:BF": "drop"})
    r2 = conv(doc(stage(nose() + tube(children=trap(name="F", n=12)))), {"fin-count:F": "drop"})
    assert r2.ok and r2.design.parts[1].fin is None  # a sustainer set may still be dropped

def test_finless_booster_recommends_merge():
    xml = doc(stage(nose() + tube(children=trap()), "Sust"), stage(tube(L=0.5), "Boost"))
    r = conv(xml)
    assert decided(r)["stages"] == "merge" and not r.design.boosters and r.ok
    r2 = conv(xml, {"stages": "boosters"})
    assert not r2.ok and any("--choice stages=merge" in i.fix for i in r2.issues.issues if i.level == "error")


def test_more_than_two_boosters():
    st = [stage(nose() + tube(children=trap()), "S")] + [stage(tube(L=0.3, name=f"B{i}", children=trap(name=f"F{i}")),
                                                               f"B{i}") for i in range(3)]
    r = conv(doc(*st))  # #61: RAS's GUI crashes opening a 3rd Booster (user 11-29), so never write one
    assert decided(r)["stages"] == "merge" and not r.design.boosters
    d = next(d for d in r.decisions if d.id == "stages")
    assert [c.key for c in d.choices] == ["boosters", "merge"]
    b = conv(doc(*st), {"stages": "boosters"})
    assert len(b.design.boosters) == 2 and any("only 2 of 3" in m for m in msgs(b, "major"))
    # merged B1+B2 fins one behind the other: the 2nd set on a BodyTube after Booster 2 (G14/G14b)
    assert decided(b)["booster-fins:B1 + B2"] == "tube" and [p.kind for p in b.design.parts][-3:] == [
        "Booster", "Booster", "BodyTube"] and b.design.parts[-1].fin is not None
    k = conv(doc(*st), {"stages": "boosters", "booster-fins:B1 + B2": "drop"})
    assert any("dropped: a RAS booster carries one fin set" in m for m in msgs(k, "major"))
    e = conv(doc(*st), {"stages": "merge"})
    end = lambda d: max(p.location + p.length + p.shoulder_length for p in d.parts)  # noqa: E731
    assert end(b.design) == pytest.approx(end(e.design))  # merging the lowest stages keeps the length
    assert decided(conv(doc(*st[:3])))["stages"] == "boosters"  # 2 boosters: the GUI opens it


def test_cd_override_warns():
    r = conv(simple(extra_body="").replace("<finish>normal</finish><length>1.0", "<finish>normal</finish>"
                                           "<overridecd>0.5</overridecd><length>1.0", 1))
    assert any("CD override" in m for m in msgs(r, "warn"))


@pytest.mark.parametrize("finish,best", [("polished", "Smooth"), ("rough", None)])
def test_surface_decision(finish, best):
    r = conv(doc(stage(nose(finish=finish) + tube(finish=finish, children=trap()))))
    s = r.design.surface
    if best:
        assert best.lower() in s.lower() or "polish" in s.lower()


def test_nose_shape_decision_for_ogive_fraction():
    r = conv(doc(stage(nose(shape="ogive", p=0.5) + tube(children=trap()))))
    assert "nose-shape" in decided(r) and r.design.parts[0].shape


@pytest.mark.parametrize("shape,p,rec", [("parabolic", 1.0, "named:Tangent Ogive"), ("haack", 0.2, "named:LV-Haack"),
                                         ("ogive", 0.5, "power-fit")])
def test_nose_shape_recommends_closest_profile(shape, p, rec):
    """geometry-first: the recommended RAS nose is the one whose radius profile is closest, not equal volume"""
    from or2ras import nose as N
    r = conv(doc(stage(nose(shape=shape, p=p) + tube(children=trap()))))
    assert decided(r)["nose-shape"] == rec
    assert any("closest profile" in m for m in msgs(r, "warn"))
    n, gap = N.power_n_by_profile("power", 0.37, 0.3, 0.05)
    assert n == pytest.approx(0.37, abs=1e-6) and gap < 1e-6  # the fit recovers an exact power law


def test_hemisphere_nose_written_just_longer():
    """#59: RAS cannot run an Elliptical nose of L <= R; a hemisphere is written 0.1 % longer, no question"""
    r = conv(doc(stage(nose(L=0.05, shape="ellipsoid") + tube(children=trap()))))
    nc, body = r.design.parts[0], r.design.parts[1]
    assert nc.shape == "Elliptical" and nc.length == pytest.approx(1.001 * 0.05 / IN) and nc.length > nc.diameter / 2
    assert body.location == pytest.approx(nc.length) and "nose-short:Nose" not in decided(r)
    assert any("#59" in i.message for i in r.issues.issues if i.level == "info")
    r2 = conv(doc(stage(nose(L=0.06, shape="ellipsoid") + tube(children=trap()))))  # L > R: unchanged
    assert r2.design.parts[0].length == pytest.approx(0.06 / IN) and not any("#59" in i.message for i in r2.issues.issues)


def test_short_approximate_nose_never_offers_elliptical():
    # haack p=1 is closest to an Elliptical; at L < R that crashes RAS (#59), so it must not be a choice
    long = conv(doc(stage(nose(L=0.3, shape="haack", p=1.0) + tube(children=trap()))))
    assert long.design.parts[0].shape == "Elliptical"
    r = conv(doc(stage(nose(L=0.005, shape="haack", p=1.0) + tube(children=trap()))))
    d = next(x for x in r.decisions if x.id.startswith("nose-shape"))
    assert "named:Elliptical" not in [c.key for c in d.choices]
    assert r.design.parts[0].shape != "Elliptical"


def test_oblate_nose_asks_lengthen_or_power_law():
    xml = doc(stage(nose(L=0.02, shape="ellipsoid") + tube(children=trap())))
    r = conv(xml)
    rec = decided(r)["nose-short:Nose"]
    d = next(d for d in r.decisions if d.id == "nose-short:Nose")
    assert {c.key for c in d.choices} == {"lengthen", "power-fit"} and d.recommended == rec
    r_l, r_p = conv(xml, {"nose-short:Nose": "lengthen"}), conv(xml, {"nose-short:Nose": "power-fit"})
    nl, np_ = r_l.design.parts[0], r_p.design.parts[0]
    assert nl.shape == "Elliptical" and nl.length > nl.diameter / 2
    assert np_.shape == "Power Law" and np_.length == pytest.approx(0.02 / IN) and 0 < np_.power_law <= 1
    assert all(any("#59" in m for m in msgs(x, "warn")) for x in (r_l, r_p))

def test_power_series_nose_maps_exactly():
    r = conv(doc(stage(nose(shape="power", p=0.5) + tube(children=trap()))))
    nc = r.design.parts[0]
    assert nc.shape == "Power Law" and nc.power_law == pytest.approx(0.5) and "nose-shape" not in decided(r)


def test_output_is_deterministic():
    assert conv(simple()).xml == conv(simple()).xml


@pytest.mark.parametrize("R1,warned", [(0.04, True), (0.05, False)])
def test_sustainer_tail_before_booster_warns_stack_cp(R1, warned):
    # probed #22: RAS keeps the tail's -CNa in the stack but gives the refilling booster shoulder none
    sus = nose() + tube(L=0.6, children=trap(name="SF")) + transition(L=0.05, R0=0.05, R1=R1, name="Tail")
    r = conv(doc(stage(sus, "Sus"), stage(tube(L=0.4, name="BT", children=trap(name="BF")), "Boost")),
             {"stages": "boosters"})
    hits = [i for i in r.issues.issues if "notch" in i.message]
    assert bool(hits) == warned
    if warned:
        assert hits[0].level == "warn" and "-0.72/rad" in hits[0].message  # 2*((0.04/0.05)^2 - 1)


def test_sustainer_tail_without_booster_no_notch_note():
    sus = nose() + tube(L=0.6, children=trap()) + transition(L=0.05, R0=0.05, R1=0.04, name="Tail")
    assert not [i for i in conv(doc(stage(sus))).issues.issues if "notch" in i.message]


def test_surface_choices_flag_ras_smooth_plateau():
    r = conv(doc(stage(nose() + tube(children=trap()))))
    d = next(d for d in r.decisions if d.id == "surface")
    flagged = {c.key for c in d.choices if "same RAS drag as Smooth" in c.detail}
    assert flagged == {"Smooth (Zero Roughness)", "Polished", "Sheet Metal", "Smooth Paint", "Camouflage Paint"}
    assert "0.0004 in" in d.why
    assert "M0.8" in d.why and all("not at M0.8+" in c.detail for c in d.choices if c.key in flagged)


def _site_doc(cond):
    sim = f"<simulations><simulation><conditions>{cond}</conditions></simulation></simulations>"
    return doc(stage(nose() + tube(children=trap())), sim=sim)


def test_site_isa_keeps_ras_standard_atmosphere():
    s = conv(_site_doc('<launchaltitude>1000</launchaltitude><launchrodlength>2.4384</launchrodlength>'
                       '<launchrodangle>5.0</launchrodangle><windaverage>4.4704</windaverage>'
                       '<atmosphere model="isa"/>')).design.site
    assert s["Altitude"] == pytest.approx(3280.84, abs=0.01) and s["RodLength"] == pytest.approx(8.0)
    assert s["RodAngle"] == pytest.approx(5.0) and s["WindSpeed"] == pytest.approx(10.0, abs=1e-3)
    assert s["Temperature"] == pytest.approx(59.0) and s["Pressure"] == 0.0  # RAS standard day


def test_site_extended_isa_reads_base_values():
    # OpenRocketSaver: <atmosphere model="extendedisa"><basetemperature> K, <basepressure> Pa
    s = conv(_site_doc('<atmosphere model="extendedisa"><basetemperature>300.0</basetemperature>'
                       '<basepressure>90000</basepressure></atmosphere>')).design.site
    assert s["Temperature"] == pytest.approx(80.33, abs=0.01)
    assert s["Pressure"] == pytest.approx(26.577, abs=1e-3)  # inHg


@pytest.mark.parametrize("cond", ["", "<atmosphere/>", '<atmosphere model="extendedisa"/>'])
def test_site_missing_values_fall_back_to_standard(cond):
    s = conv(_site_doc(cond)).design.site
    assert s["Temperature"] == pytest.approx(59.0) and s["Pressure"] == 0.0 and s["Altitude"] == 0.0


def test_flipped_nose_tail_cone_becomes_boattail_to_a_point():
    tail = nose(L=0.1, shape="conical", extra="<isflipped>true</isflipped>").replace("<name>Nose</name>", "<name>TC</name>")
    r = conv(doc(stage(nose() + tube(children=trap()) + tail)))
    bt = r.design.parts[-1]
    assert bt.kind == "BoatTail" and bt.rear_diameter == 0.0 and bt.length == pytest.approx(0.1 / IN)
    assert not any(i.component == "TC" and i.level == "warn" for i in r.issues.issues)  # a cone is exact (#27)
    assert any(i.component == "TC" and i.level == "info" and "to a point" in i.message for i in r.issues.issues)
    assert "<RearDiameter>0.01<" in r.xml and "<BoattailRearDiameter>0.01<" in r.xml  # #30: exactly 0 breaks RAS's CP


def _fins_over_tail(choices=None):
    return conv(doc(stage(nose() + tube(L=0.8, children=trap(cr=0.15, off=0.2))
                          + transition(0.2, 0.05, 0.035, name="Tail"))), choices or {})


def test_fins_over_a_tail_stay_on_the_tube_by_default():
    """geometry-first: OR's fin root stays at the tube radius over the cone; a tube host with a negative Location
    is that exact outline (RAS's BoatTail host measures from the cone, #30)"""
    r = _fins_over_tail()
    bt, tb = r.design.parts[-1], r.design.parts[-2]
    assert decided(r)["fin-host:Fins"] == "tube"
    assert bt.kind == "BoatTail" and not bt.fin and tb.fin
    assert tb.fin.location == pytest.approx(-0.05 / IN) and tb.fin.chord == pytest.approx(0.15 / IN)
    assert any("1.97 in behind" in m for m in msgs(r, "info"))


def test_fins_over_a_tail_boattail_choice():
    r = _fins_over_tail({"fin-host:Fins": "boattail"})
    bt, tb = r.design.parts[-1], r.design.parts[-2]
    assert bt.kind == "BoatTail" and bt.fin and not tb.fin
    assert bt.fin.location == pytest.approx(0.15 / IN) and bt.fin.chord == pytest.approx(0.15 / IN)
    assert any("local cone radius" in m for m in msgs(r, "warn"))


def test_fins_inside_the_tube_ask_nothing():
    r = conv(doc(stage(nose() + tube(L=0.8, children=trap()) + transition(0.2, 0.05, 0.035, name="Tail"))))
    assert "fin-host:Fins" not in decided(r)


def test_flipped_nose_first_is_rejected():
    from or2ras.convert import ConversionError
    with pytest.raises(ConversionError):
        conv(doc(stage(nose(extra="<isflipped>true</isflipped>") + tube(children=trap()))))


def test_fin_tabs_are_ignored_with_a_note():
    tab = trap(extra='<tabheight>0.01</tabheight><tablength>0.1</tablength><tabposition relativeto="center">0</tabposition>')
    a, b = conv(doc(stage(nose() + tube(children=tab)))), conv(doc(stage(nose() + tube(children=trap()))))
    assert a.xml == b.xml
    assert [i.level for i in a.issues.issues if "fin tabs" in i.message] == ["info"]


@pytest.mark.parametrize("cr,s", [(0.2, 0.1), (0.05, 0.15), (0.3, 0.02)])  # normal, tall narrow, long stubby
def test_elliptical_fins_best_fit_outline(cr, s):
    import math
    ell = (f'<ellipticalfinset><name>E</name><finish>normal</finish><axialoffset method="bottom">0</axialoffset>'
           f'<fincount>3</fincount><thickness>0.003</thickness><crosssection>rounded</crosssection>'
           f'<rootchord>{cr}</rootchord><height>{s}</height></ellipticalfinset>')
    r = conv(doc(stage(nose() + tube(children=ell))))
    f = r.design.parts[-1].fin
    assert f.chord == pytest.approx(cr / IN) and f.span == pytest.approx(s / IN)
    # closest outline (geometry-first), not an area/centroid equivalent: symmetric about mid-chord, area near pi/4
    assert f.sweep + f.tip_chord / 2 == pytest.approx(cr / 2 / IN, rel=0.02)
    assert (f.chord + f.tip_chord) / 2 * f.span == pytest.approx(math.pi / 4 * cr * s / IN ** 2, rel=0.08)
    assert any("elliptical fins -> best-fit trapezoid" in m for m in msgs(r, "warn"))


@pytest.mark.parametrize("cs,t,level", [("rounded", 0.003, "warn"), ("square", 0.003, "warn"),
                                        ("rounded", 0.0001, "info"), ("airfoil", 0.003, None)])
def test_blunt_fin_edge_drag_note(cs, t, level):
    r = conv(doc(stage(nose(R=0.0125) + tube(R=0.0125, children=trap(n=3, t=t, s=0.03, cs=cs)))))
    notes = [i for i in r.issues.issues if "edge fins" in i.message]
    if level is None:
        assert not notes
        return
    from or2ras.convert import _Converter as C
    x = 0.03 / 0.0125
    k = C.fin_edge_k(cs.capitalize(), x, 0.1 / 0.2, 0.2)  # fixture fin: root 0.2 m, tip 0.1 m
    assert k < C.fin_edge_k(cs.capitalize(), x)  # #39: a 0.2 m root chord reads lower than a short one
    frontal = 3 * t * 0.03 / (3.141592653589793 * 0.0125 ** 2)
    assert len(notes) == 1 and notes[0].level == level and f"CD {k * frontal:.3f}" in notes[0].message
    assert ("well above" in notes[0].message) == (level == "warn")


@pytest.mark.parametrize("x,sq", [(0.5, 8.17), (1, 4.46), (2, 2.94), (4, 2.28), (8, 1.98)])
def test_fin_edge_factor_matches_probed_ras(x, sq):
    """#31: RAS's Square cd_fin_frict per frontal/Aref (chord = R, both probe scales agree); Rounded = 0.356 x."""
    from or2ras.convert import _Converter as C
    assert C.fin_edge_k("Square", x) - 0.29 == pytest.approx(sq, rel=0.012)
    assert C.fin_edge_k("Rounded", x) - 0.29 == pytest.approx(0.356 * sq, rel=0.012)


@pytest.mark.parametrize("sr,lam,cr,k", [(2.4, 1.0, 0.2, 0.622), (1.0, 0.0, 0.025, 1.465), (6.0, 0.5, 0.8, 0.295),
                                         (2.4, 0.25, 0.4, 0.500)])
def test_fin_edge_table_grid_points(sr, lam, cr, k):
    """#39: on the probe grid the factor is f(s/R) x the probed RAS ratio exactly"""
    from or2ras.convert import _Converter as C
    f = 1.684 + 2.309 / sr + 0.467 / sr ** 2
    assert C.fin_edge_k("Square", sr, lam, cr) == pytest.approx(0.29 + f * k, rel=1e-9)


def test_fin_edge_table_interpolates_and_clamps():
    """between grid points it stays between neighbours; outside the table it clamps (no extrapolation blow-up)"""
    from or2ras.convert import _Converter as C
    k = lambda *a: C.fin_edge_k("Square", *a)  # noqa: E731
    assert k(2.4, 1.0, 0.25) < k(2.4, 1.0, 0.2) and k(2.4, 1.0, 0.25) > k(2.4, 1.0, 0.3)
    assert k(2.4, 1.0, 5.0) == k(2.4, 1.0, 0.8) and k(2.4, 1.0, 0.001) == k(2.4, 1.0, 0.025)
    assert k(2.4, 1.7, 0.2) == k(2.4, 1.0, 0.2) and k(2.4, -0.5, 0.2) == k(2.4, 0.0, 0.2)
    f = lambda x: 1.684 + 2.309 / x + 0.467 / x ** 2  # noqa: E731
    assert (k(20.0, 1.0, 0.2) - 0.29) / f(20.0) == pytest.approx(0.671, abs=1e-9)  # s/R beyond 6 keeps the 6 row
    assert C.fin_edge_k("Rounded", 2.4, 1.0, 0.2) - 0.29 == pytest.approx(0.356 * (k(2.4, 1.0, 0.2) - 0.29))


def test_fin_edge_note_uses_local_radius_and_reference_area():
    """#31: on a narrower fin section RAS's factor follows span / local radius (probed within 0.5 %), frontal / Aref."""
    from or2ras.convert import _Converter as C
    r = conv(doc(stage(nose(R=0.04) + tube(R=0.04, L=0.3) + transition(0.05, 0.04, 0.02, name="Neck")
                       + tube(R=0.02, L=0.3, name="Aft", children=trap(n=3, cr=0.02, ct=0.01, s=0.04, sw=0.005, t=0.003)))))
    note = next(i.message for i in r.issues.issues if "edge fins" in i.message)
    frontal = 3 * 0.003 * 0.04 / (math.pi * 0.04 ** 2)
    assert f"CD {C.fin_edge_k('Square', 2.0) * frontal:.3f}" in note  # RAS gave k 3.232 vs fit 3.245


def test_step_ramp_warns_about_lift_openrocket_leaves_out():
    """#32: OpenRocket gives a bare step no lift; the RAS ramp adds 2 (d1^2 - d0^2) / Dref^2 at the step."""
    neck = nose(R=0.03) + tube(R=0.03, L=0.4) + tube(R=0.025, L=0.3, name="Mid") + tube(
        R=0.03, L=0.3, name="Aft", children=trap(s=0.06, cr=0.08, ct=0.04))
    r = conv(doc(stage(neck)), {"step:Aft": "ramp"})  # recommended there: a FinCan (last fin set, +20 %)
    w = [i for i in r.issues.issues if "conical ramp" in i.message]
    assert [i.component for i in w] == ["Mid", "Aft"] and all(i.impact == "drag+stability" for i in w)
    assert "CNa -0.61" in w[0].message and "CNa +0.61" in w[1].message and "neck" in w[0].message
    assert "OpenRocket" in next(d for d in r.decisions if d.id == "step:Mid").choice("ignore").detail


@pytest.mark.parametrize("off,level,over", [(0.0, None, 0), (0.05, "info", 0.05), (0.25, "warn", 0)])
def test_fin_overhang_notes(off, level, over):
    r = conv(simple(trap(off=off)))
    notes = [i for i in r.issues.issues if "aft end" in i.message and "fins" in i.message]
    if level is None:
        assert not notes
        return
    assert len(notes) == 1 and notes[0].level == level
    if over:
        assert f"by {over / IN:.2f} in" in notes[0].message


def test_fins_overhanging_onto_next_tube_need_no_note():
    r = conv(doc(stage(nose() + tube(children=trap(off=0.05)) + tube(L=0.3, name="Aft"))))
    assert not [i for i in r.issues.issues if "aft end" in i.message]


@pytest.mark.parametrize("shape,clip,R1,or_shift", [
    # OpenRocket CP(cone) - CP(shape), probed 11-28 (#27) on nose 0.3 + tube 0.8 + 0.2 m tail from R 0.05
    ("ogive", "true", 0.025, 0.201), ("power", "true", 0.025, 0.062), ("power", "false", 0.025, 0.185),
    ("parabolic", "true", 0.025, 0.063), ("haack", "true", 0.025, 0.127), ("haack", "false", 0.025, 0.174),
    ("ellipsoid", "true", 0.025, 0.248), ("ellipsoid", "false", 0.025, 0.336), ("ellipsoid", "true", 0.0, 0.517)])
def test_curved_tail_cone_cp_shift_note(shape, clip, R1, or_shift):
    p = {"ogive": 1, "power": 0.5, "parabolic": 0.5, "haack": 0, "ellipsoid": 1}[shape]
    t = transition(0.2, 0.05, R1, name="Tail").replace("<shape>conical", f"<shape>{shape}").replace(
        "</aftradius>", f"</aftradius><shapeclipped>{clip}</shapeclipped><shapeparameter>{p}</shapeparameter>")
    r = conv(doc(stage(nose() + tube(L=0.8, children=trap()) + t)), {"taper-shape:Tail": "cone"})
    assert r.design.parts[-1].kind == "BoatTail"
    note = next(i for i in r.issues.issues if "taper -> conical" in i.message)
    got = float(re.search(r"about ([\d.]+) in .*? aft", note.message).group(1))
    assert got == pytest.approx(or_shift, rel=0.08, abs=0.01)  # CNa estimate is RAS-like (10.2 vs OR's 10.4)
    assert note.level == ("warn" if got >= 0.1 * 0.1 / IN else "info")


def test_conical_and_flipped_nose_taper_notes():
    r = conv(doc(stage(nose() + tube(children=trap()) + transition(0.2, 0.05, 0.03))))
    assert not [i for i in r.issues.issues if "taper" in i.message]
    flipped = nose(L=0.15, shape="haack", p=0.0, extra="<isflipped>true</isflipped>").replace(
        "<name>Nose</name>", "<name>TC</name>")
    r = conv(doc(stage(nose() + tube(children=trap()) + flipped)), {"taper-shape:TC": "cone"})
    notes = [i.message for i in r.issues.issues if "taper" in i.message]
    assert r.design.parts[-1].kind == "BoatTail"
    assert len(notes) == 1 and "flipped haack nose cone" in notes[0] and "aft" in notes[0]


def _curved_tail(shape="ogive", p=1, R1=0.025, clip="true", children=""):
    t = transition(0.2, 0.05, R1, name="Tail").replace("<shape>conical", f"<shape>{shape}").replace(
        "</aftradius>", f"</aftradius><shapeclipped>{clip}</shapeclipped><shapeparameter>{p}</shapeparameter>")
    return doc(stage(nose() + tube(L=0.8, children=trap()) + t.replace("</transition>", f"<subcomponents>{children}</subcomponents></transition>" if children else "</transition>")))


def test_curved_tail_recommends_chained_cones_on_the_curve():
    """geometry-first (11-29): chained cones with joints on OpenRocket's curve are the closer outline"""
    from or2ras.nose import transition_radii
    r = conv(_curved_tail())
    k = int(decided(r)["taper-shape:Tail"][5:])
    tail = r.design.parts[-k:]
    assert [q.kind for q in tail] == ["Transition"] * (k - 1) + ["BoatTail"]
    assert all(q.source == "Tail" for q in tail)
    assert sum(q.length for q in tail) == pytest.approx(0.2 / IN, abs=1e-6)
    assert tail[0].diameter == pytest.approx(0.1 / IN) and tail[-1].rear_diameter == pytest.approx(0.05 / IN)
    for q in tail:  # each part starts where the one in front ends; every joint is on the OR curve
        assert q.rear_diameter < q.diameter
    x, joints = 0.0, []
    for q in tail[:-1]:
        x += q.length * IN
        joints.append((x, q.rear_diameter * IN / 2))
    true = transition_radii("ogive", 1, 0.2, 0.05, 0.025, True, [j[0] for j in joints])
    assert [j[1] for j in joints] == pytest.approx(true, rel=1e-6)
    note = next(i for i in r.issues.issues if f"taper -> {k} chained cones" in i.message)
    assert note.level == "info" and not note.fix  # the chain's CP shift is tiny


def test_curved_tail_cone_choice_is_one_boattail_with_fix_hint():
    r = conv(_curved_tail(), {"taper-shape:Tail": "cone"})
    assert [q.kind for q in r.design.parts[-2:]] == ["BodyTube", "BoatTail"]
    note = next(i for i in r.issues.issues if "taper -> conical" in i.message)
    assert note.fix.startswith("--choice taper-shape:Tail=cones")


def test_curved_tail_with_fins_stays_one_cone():
    r = conv(_curved_tail(children=trap(name="TF", cr=0.1, ct=0.05, s=0.05, sw=0.02)))
    assert "taper-shape:Tail" not in decided(r)
    assert r.design.parts[-1].kind == "BoatTail" and r.design.parts[-1].fin is not None
    assert any("carries fins" in i.message for i in r.issues.issues)


def test_curved_mid_body_transition_chains_as_transitions():
    t = transition(0.1, 0.04, 0.05, name="Sh").replace("<shape>conical", "<shape>ogive").replace(
        "</aftradius>", "</aftradius><shapeparameter>1</shapeparameter>")
    r = conv(doc(stage(nose(R=0.04) + tube(R=0.04, L=0.3) + t + tube(L=0.5, children=trap()))))
    k = int(decided(r)["taper-shape:Sh"][5:])
    mid = [q for q in r.design.parts if q.source == "Sh"]
    assert len(mid) == k and all(q.kind == "Transition" and q.rear_diameter > q.diameter for q in mid)
    assert r.design.parts[-1].kind == "BodyTube" and r.design.parts[-1].fin is not None


def test_cone_chain_helper():
    from or2ras.nose import cone_chain, chain_gap_single, transition_radii
    nodes, gap = cone_chain("ogive", 1, 0.2, 0.05, 0.025, True)
    assert gap <= 0.005 < chain_gap_single("ogive", 1, 0.2, 0.05, 0.025, True)
    assert nodes[0] == 0.05 and nodes[-1] == 0.025 and nodes == sorted(nodes, reverse=True)
    # a cone is its own chain (k = 2, zero gap); direction flips the curve end for end
    assert cone_chain("conical", 1, 0.2, 0.05, 0.025, True)[1] == pytest.approx(0.0, abs=1e-12)
    a = transition_radii("power", 0.5, 1.0, 1.0, 0.5, False, [0.25])[0]
    b = transition_radii("power", 0.5, 1.0, 0.5, 1.0, False, [0.75])[0]
    assert a == pytest.approx(b)
    # capped at 8 cones where the curve is vertical at a point
    assert len(cone_chain("ellipsoid", 1, 0.2, 0.05, 0.0, True)[0]) == 9


def test_transition_volume_helper():
    from or2ras.nose import transition_volume, volume
    import math
    assert transition_volume("conical", 1, 1.0, 1.0, 0.5) == pytest.approx(math.pi * (1 + 0.5 + 0.25) / 3, rel=1e-5)
    assert transition_volume("ogive", 1, 1.0, 0.0, 1.0) == pytest.approx(volume("ogive", 1, 1.0, 1.0), rel=1e-6)
    # direction does not matter; clipping only for the clippable shapes and a nonzero narrow end
    assert transition_volume("power", 0.5, 1.0, 1.0, 0.5) == pytest.approx(transition_volume("power", 0.5, 1.0, 0.5, 1.0))
    assert transition_volume("parabolic", 0.5, 1, 1, .5, True) == transition_volume("parabolic", 0.5, 1, 1, .5, False)
    assert transition_volume("power", 0.5, 1, 1, .5, True) < transition_volume("power", 0.5, 1, 1, .5, False)
    assert transition_volume("ogive", 1, 1.0, 0.5, 0.5) == pytest.approx(math.pi * 0.25)


def test_analysis_settings_are_questions_and_finless_sustainer_keeps_stages():
    """user 11-28: Modified Barrowman / Turbulence are asked (RAS example defaults recommended); a finless top
    stage keeps its staging geometry (#29: RAS solves it) instead of being merged"""
    xml = doc(stage(nose() + tube(L=0.6)), stage(tube(L=0.4, children=trap()), name="B"))
    r = conv(xml)
    d = decided(r)
    assert d["modified-barrowman"] == "off" and d["turbulence"] == "on" and d["stages"] == "boosters"
    assert "<ModifiedBarrowman>False<" in r.xml and "<Turbulence>True<" in r.xml
    assert [p.kind for p in r.design.parts] == ["NoseCone", "BodyTube", "Booster"] and r.config == "stack"
    assert any("no fins" in m for m in msgs(r, "info"))
    o = conv(xml, {"modified-barrowman": "on", "turbulence": "off", "stages": "merge"})
    assert "<ModifiedBarrowman>True<" in o.xml and "<Turbulence>False<" in o.xml
    assert "Booster" not in [p.kind for p in o.design.parts]


@pytest.mark.parametrize("mach,fins,noted", [(None, True, False), (0.9, True, False), (1.0, True, True),
                                             (2.5, True, True), (2.5, False, False)])
def test_supersonic_fin_model_note(mach, fins, noted):
    sim = "" if mach is None else (f"<simulations><simulation><flightdata maxmach=\"{mach}\"/></simulation>"
                                   "</simulations>")
    r = conv(doc(stage(nose() + tube(children=trap() if fins else "")), sim=sim))
    hit = [i for i in r.issues.issues if "Ackeret" in i.message]
    assert bool(hit) == noted
    if noted:
        assert hit[0].level == "info" and f"M{mach:.2f}" in hit[0].message


@pytest.mark.parametrize("xml, needle", [
    (simple(children=""), None),  # control: converts
    (doc(stage(nose() + tube(R=0))), "radius"),  # a zero-radius tube used to divide by zero
    (doc(stage(nose() + tube(L=1e308))), "plausible"),  # used to overflow in the nose maths
    (doc(stage(nose() + tube(children=lug(L=1e308)))), "plausible"),  # a child part: inf reached the CDX1 writer
    (doc(stage(nose(shape="bogus") + tube())), "unknown OpenRocket shape"),  # was a raw ValueError (plan C)
    (doc(stage(nose() + tube(children=trap(t=-0.002)))), "fin thickness"),  # was written negative to RAS (plan C)
    (doc(stage(nose() + tube(children=trap(ct=-0.05)))), "fin tipchord"),
    (doc(stage(nose() + tube() + transition(R1=-0.01))), "aft radius is -0.01"),  # was written to RAS (plan C)
])
def test_impossible_sizes_are_conversion_errors(xml, needle):
    from or2ras.convert import ConversionError
    if needle is None:
        conv(xml)
        return
    with pytest.raises(ConversionError, match=needle):
        conv(xml)


def test_tube_after_pointed_tail_does_not_divide_by_zero():
    from or2ras.convert import ConversionError
    xml = doc(stage(nose() + tube() + transition(R0=0.05, R1=0.0) + tube(L=0.2, R=0.02)))
    with pytest.raises(ConversionError, match="ends in a point"):  # used to be a ZeroDivisionError
        conv(xml)


@pytest.mark.parametrize("tag,body,x", [
    ("trapezoidfinset", "<fincount>4</fincount><rootchord>0.1</rootchord><height>0.05</height>", 1.2),
    ("tubefinset", "<fincount>6</fincount><length>0.1</length><radius>0.02</radius>", 1.2),
    ("innertube", "<outerradius>0.02</outerradius><length>0.2</length>", 1.1),
    ("launchlug", "<radius>0.01</radius><length>0.1</length>", 0.75),
    ("masscomponent", "<length>0.1</length><mass>0.1</mass>", 0.3)])
def test_no_position_element_uses_openrocket_default(tag, body, x, tmp_path):
    """probed (ORProbe x_abs): fins / inner tubes default to bottom, lugs to middle, the rest to top."""
    from or2ras.issues import IssueLog
    from or2ras.ork import load
    f = tmp_path / "t.ork"
    f.write_text(doc(stage(nose(L=0.3) + tube(L=1.0, children=f"<{tag}><name>K</name>{body}</{tag}>"))))
    k = next(c for st in load(f, IssueLog(echo=False)).stages for c in st.all() if c.name == "K")
    assert k.x == pytest.approx(x)


def test_ras_effective_nose_volume():
    """#4: RAS's Tangent Ogive volume is 0.534 pi R^2 L at any fineness; LV-Haack 0.9929 x OR; others exact"""
    from or2ras import nose as N
    for L in (0.1, 0.4, 1.6):
        assert N.ras_volume("Tangent Ogive", L, 0.05) == pytest.approx(0.534 * math.pi * 0.05 ** 2 * L)
    assert N.ras_volume("LV-Haack", 0.4, 0.05) == pytest.approx(0.9929 * N.volume("haack", 1 / 3, 0.4, 0.05))
    assert N.ras_volume("Von Karman Ogive", 0.4, 0.05) == N.volume("haack", 0.0, 0.4, 0.05)
    # slender ogive tends to RAS's constant; a stubby one holds more volume
    assert N.volume("ogive", 1.0, 0.8, 0.05) / N.ras_volume("Tangent Ogive", 0.8, 0.05) == pytest.approx(1.0, abs=0.001)
    assert N.volume("ogive", 1.0, 0.1, 0.05) / N.ras_volume("Tangent Ogive", 0.1, 0.05) > 1.06


@pytest.mark.parametrize("L,level", [(0.4, None), (0.2, "info"), (0.1, "warn")])
def test_stubby_tangent_ogive_cp_note(L, level):
    """#4: RAS CP of a tangent ogive is 0.466 L; OR's true ogive moves forward as L/D drops (3.6 % L at L/D 1)"""
    r = conv(doc(stage(nose(L=L, R=0.05) + tube(R=0.05))))
    nc = r.design.parts[0]
    assert nc.shape == "Tangent Ogive"
    notes = [i for i in r.issues.issues if "0.466 L" in i.message]
    assert [i.level for i in notes] == ([level] if level else [])
    assert "nose-ogive" not in decided(r)  # the tangent ogive is exact: always kept


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_stubby_ogive_cp_live():
    """#4 live: RAS 'Tangent Ogive' CP = 0.466 L at L/D 1 (the shape is exact; the CP gap is a RAS model fact)"""
    from or2ras.oracles import RasHost
    L, R = 0.1, 0.05
    keep = conv(doc(stage(nose(L=L, R=R) + tube(L=0.6, R=R))))
    with RasHost() as h:
        a = h.aero(keep.xml, (0.3,), config=keep.config)[0]["cp_in"] * IN
    assert a == pytest.approx(0.466 * L, rel=0.002)


def test_narrower_booster_gets_a_shoulder_and_no_extra_length():
    """#42: RAS ignores a narrower booster Diameter unless it has a ShoulderLength; that shoulder adds no length"""
    sus = nose(L=0.3) + tube(L=0.6, children=trap(name="SF"))
    r = conv(doc(stage(sus, "Sus"), stage(tube(L=0.5, R=0.04, name="BT", children=trap(name="BF")), "Boost")),
             {"stages": "boosters"})
    b = read_string(r.xml).parts[-1]
    assert b.kind == "Booster" and b.diameter == pytest.approx(0.08 / IN)
    assert b.shoulder_length == pytest.approx(1.0) and b.length == pytest.approx(0.5 / IN)
    assert b.location == pytest.approx(0.9 / IN)
    assert [m for m in msgs(r, "major")] == [m for m in msgs(r, "major") if "narrower than the stage ahead" in m] != []
    lead = transition(L=0.05, R0=0.05, R1=0.04, name="Neck") + tube(L=0.45, R=0.04, name="BT", children=trap())
    r = conv(doc(stage(sus, "Sus"), stage(lead, "Boost")), {"stages": "boosters"})
    b = read_string(r.xml).parts[-1]
    assert b.shoulder_length == pytest.approx(0.05 / IN) and b.length == pytest.approx(0.5 / IN)
    assert any("Neck" in m for m in msgs(r, "warn"))


def test_fincan_offered_before_a_tail():
    """probed #6: a BoatTail behind a FinCan starts from the can's OD, so a can followed only by a tail is a FinCan"""
    xml = doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=trap())
                    + transition(L=0.08, R0=0.055, R1=0.04, name="Tail")))
    r = conv(xml)
    assert decided(r)["step:Can"] == "fincan"
    fc, bt = r.design.parts[-2:]
    assert fc.kind == "FinCan" and bt.kind == "BoatTail"
    assert bt.diameter == pytest.approx(0.11 / IN) and bt.rear_diameter == pytest.approx(0.08 / IN)
    assert bt.location == pytest.approx(1.4 / IN)  # the can adds no length
    mid = doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=trap())
                    + tube(L=0.2, R=0.055, name="After")))
    assert "step:Can" not in decided(conv(mid)) or decided(conv(mid))["step:Can"] != "fincan"


def test_report_tables_survive_pipes_and_newlines_in_names():
    """OpenRocket names are free text: a '|' or newline must not split a report table row"""
    from or2ras.report import cell, render
    assert cell("a|b\n c") == "a" + chr(92) + "|b c"
    r = conv(doc(stage(nose() + tube(L=0.8, name="Body | main", children=trap(name="Fins|aft\nrear")))))
    for table in render(r, "x.ork", "x.CDX1").split("\n\n"):
        rows = [ln for ln in table.splitlines() if ln.startswith("|")]
        counts = {ln.count("|") - ln.count(chr(92) + "|") for ln in rows}
        assert len(counts) <= 1, rows


def test_names_are_folded_to_one_line():
    """a newline/tab in an OpenRocket name would make decision ids untypeable; a blank name falls back to the tag"""
    xml = doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.06, name="Big\n\ttube")
                    + tube(L=0.3, R=0.06, name="   ", children=trap())))
    ids = list(decided(conv(xml)))
    assert "step:Big tube" in ids and all("\n" not in i and "\t" not in i for i in ids)
    assert not any(i.endswith(":") for i in ids)


@pytest.mark.parametrize("extra,level,needle", [
    ("<cant>1.0</cant>", "warn", "fin cant 1 deg dropped"),  # .ork stores degrees (examples: 1.0, -3.98)
    ("<cant>-3.981951543512645</cant>", "warn", "fin cant -3.98195 deg"),
    ("<filletradius>0.005</filletradius>", "info", "aerodynamics ignore them too"),
])
def test_cant_and_fillets_are_reported_not_written(extra, level, needle):
    plain = conv(doc(stage(nose() + tube(L=0.8, children=trap()))))
    r = conv(doc(stage(nose() + tube(L=0.8, children=trap(extra=extra)))))
    assert any(needle in m for m in msgs(r, level))
    assert r.xml == plain.xml  # RAS has no input for either: geometry unchanged


def test_zero_cant_and_fillet_are_silent():
    r = conv(doc(stage(nose() + tube(L=0.8, children=trap(extra="<cant>0.0</cant><filletradius>0</filletradius>")))))
    assert not any("cant" in m or "fillet" in m for m in msgs(r))


def _guide_v(r):
    return [m for m in gui_violations(r.design) if "launch guide" in m]


def test_fincan_second_lug_and_rail_ride_on_the_tube_under_it():
    """probed 11-28: RAS lug drag is position-free, so a 2nd lug on the under-tube gives the same CD as on the can"""
    kids = trap() + lug(name="L1", n=2) + lug(R=0.005, name="L2", off=0.2, n=2)
    r = conv(doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=kids))),
             {"step:Can": "fincan"})
    under, can = r.design.parts[-2:]
    assert under.kind == "BodyTube" and can.kind == "FinCan"
    assert can.lug_diameter > 0 and under.lug_diameter > 0 and under.lug_diameter != can.lug_diameter
    assert not [m for m in msgs(r, "warn") if "dropped" in m] and not _guide_v(r)
    # guide §3.8 (one launch-guide type per part): lug on the can, rail on the tube under it; a 3rd entry is dropped
    lr = trap() + lug(name="L1", n=2) + rail(name="R1")
    r = conv(doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=lr))),
             {"step:Can": "fincan"})
    under, can = r.design.parts[-2:]
    assert (can.lug_diameter > 0 and not can.rail_diameter and under.rail_diameter > 0 and not under.lug_diameter
            and not _guide_v(r))
    three = kids + rail(name="R1")
    r3 = conv(doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=three))),
              {"step:Can": "fincan"})
    assert [m for m in msgs(r3, "warn") if "1 extra entry dropped" in m] and not _guide_v(r3)


def test_lug_and_rail_on_one_tube_get_separate_parts():
    """guide §3.8: a RAS part takes one launch-guide type; drag is position-free (#15), so the tube is split"""
    r = conv(doc(stage(nose() + tube(L=0.6, children=trap() + lug(n=2) + rail()))))
    tubes = [p for p in r.design.parts if p.kind == "BodyTube"]
    assert len(tubes) == 2 and sum(p.length for p in tubes) == pytest.approx(0.6 / IN)
    assert [bool(p.lug_diameter) for p in tubes] == [True, False] and [bool(p.rail_diameter) for p in tubes] == [False, True]
    assert tubes[1].fin is not None and not gui_violations(r.design)


def test_booster_lug_and_rail():
    """guide §3.8 on a booster: the lug stays on the Booster, the rail goes on a G14 tube behind it, else dropped"""
    sus = stage(nose() + tube(children=trap()), "Sust")
    r = conv(doc(sus, stage(tube(L=0.6, children=trap(name="BF", cr=0.06, ct=0.03) + lug() + rail()), "B")),
             {"stages": "boosters"})
    b = r.design.parts[-1]
    assert b.kind == "Booster" and b.lug_diameter > 0 and not b.rail_diameter and not gui_violations(r.design)
    assert any("dropped" in m and "also has launch lug" in m for m in msgs(r, "warn"))
    kids = trap(name="BF", cr=0.06, ct=0.03) + trap(name="Fwd", cr=0.04, ct=0.02, off=-0.3) + lug() + rail()
    r = conv(doc(sus, stage(tube(L=0.6, children=kids), "B")), {"stages": "boosters"})
    b, t = r.design.parts[-2:]
    assert (b.kind, t.kind) == ("Booster", "BodyTube") and b.lug_diameter > 0 and t.rail_diameter > 0
    assert not t.lug_diameter and not b.rail_diameter and not gui_violations(r.design)


def _mismatch(choice=None, R0=0.06):
    return conv(doc(stage(nose() + tube(L=0.5, R=0.05, name="A") + transition(L=0.1, R0=R0, R1=0.04, name="T")
                          + tube(L=0.3, R=0.04, name="B"))), {"tail-start:T": choice} if choice else None)


def test_transition_fore_mismatch_start_keeps_ras_default():
    r = _mismatch("start")
    w = [i for i in r.issues.issues if "transition starts at" in i.message]
    assert len(w) == 1 and w[0].impact == "drag+stability" and "tail-start:T=step" in w[0].fix
    t = [p for p in r.design.parts if p.kind == "Transition"]
    assert len(t) == 1 and t[0].diameter == pytest.approx(0.1 / IN) and t[0].length == pytest.approx(0.1 / IN)


def test_transition_fore_mismatch_step_keeps_or_cone():
    for r in (_mismatch("step"), _mismatch()):  # 20 % mismatch: step is the recommendation
        a, b = [p for p in r.design.parts if p.kind == "Transition"]
        ramp = (0.12 - 0.10) / IN / 2 / math.tan(math.radians(15))
        d_mid = (0.12 + (0.08 - 0.12) * ramp / (0.1 / IN)) / IN  # OR cone diameter where the step ends
        assert a.length == pytest.approx(ramp) and a.diameter == pytest.approx(0.1 / IN)
        assert a.rear_diameter == pytest.approx(d_mid) and b.diameter == pytest.approx(d_mid)
        assert a.length + b.length == pytest.approx(0.1 / IN)  # total length kept
        assert b.rear_diameter == pytest.approx(0.08 / IN)
        assert [m for m in msgs(r, "warn") if "bare step" in m]


def test_transition_fore_small_mismatch_still_recommends_step_and_tiny_is_silent():
    r = _mismatch(R0=0.0505)  # 1 %: the step is still the closer outline (geometry-first)
    assert decided(r)["tail-start:T"] == "step"
    assert len([p for p in r.design.parts if p.kind == "Transition"]) == 2
    r = _mismatch(R0=0.05005)  # 0.1 %: below the threshold, no question, no warning
    assert not [m for m in msgs(r, "warn") if "starts at" in m]


def test_tail_after_fincan_steps_down_from_can_od():
    kids = trap(name="F")
    r = conv(doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=kids)
                       + transition(L=0.1, R0=0.05, R1=0.04, name="Tail"))), {"step:Can": "fincan"})
    kinds = [p.kind for p in r.design.parts]
    assert kinds[-3:] == ["FinCan", "Transition", "BoatTail"]
    step, tail = r.design.parts[-2:]
    assert step.diameter == pytest.approx(0.11 / IN) and step.rear_diameter < step.diameter
    assert tail.rear_diameter == pytest.approx(0.08 / IN)


def test_flat_transition_becomes_body_tube():
    r = conv(doc(stage(nose() + tube(L=0.5, R=0.05, name="A") + transition(L=0.1, R0=0.05, R1=0.05, name="T")
                       + tube(L=0.3, R=0.05, name="B"))))
    assert not [p for p in r.design.parts if p.kind == "Transition"]
    assert [m for m in msgs(r, "info") if "BodyTube" in m]


def test_zero_span_fin_set_is_dropped_as_major():
    r = conv(doc(stage(nose() + tube(L=0.5, name="A", children=trap(s=0.0)))))
    assert not [p for p in r.design.parts if p.fin]
    assert [m for m in msgs(r, "major") if "no area" in m]


def test_booster_second_fin_set_on_trailing_tube():
    """G14 (user GUI check 11-29: opens) + G14b (answer 11-29: RAS cuts stages only at Booster parts, so a finned
    BodyTube after a Booster is part of that booster's stage and drops with it): fin sets one behind the other on a
    booster each keep their station; the Booster ends at the aft set's root LE."""
    fins = trap(name="Fwd", cr=0.1, off=-0.3) + trap(name="Aft", cr=0.2)
    xml = doc(stage(nose() + tube(children=trap()), "Sust"), stage(tube(L=0.6, children=fins), "B"))
    r = conv(xml, {"stages": "boosters"})
    assert decided(r)["booster-fins:B"] == "tube"
    b, t = r.design.parts[-2:]
    assert [b.kind, t.kind] == ["Booster", "BodyTube"] and b.fin is not None and t.fin is not None
    assert b.length == pytest.approx(0.4 / IN) and t.length == pytest.approx(0.2 / IN)
    assert b.fin.location == pytest.approx(0.2 / IN) and b.fin.chord == pytest.approx(0.1 / IN)
    assert t.fin.location == pytest.approx(0.2 / IN) and t.fin.chord == pytest.approx(0.2 / IN)
    assert t.diameter == b.diameter and t.location == pytest.approx(b.location + b.length)
    assert not any("dropped: a RAS booster" in m for m in msgs(r))
    assert any("G14" in m for m in msgs(r, "warn"))
    from or2ras.gui_rules import gui_edit_traps, gui_violations
    assert gui_violations(r.design) == [] and gui_edit_traps(r.design) == []
    back = read_string(r.xml).parts
    assert [p.kind for p in back][-2:] == ["Booster", "BodyTube"] and back[-1].fin is not None
    k = conv(xml, {"stages": "boosters", "booster-fins:B": "drop"})
    assert [p.kind for p in k.design.parts][-1] == "Booster" and k.design.parts[-1].length == pytest.approx(0.6 / IN)
    assert any("dropped: a RAS booster carries one fin set (kept 'Aft')" in m for m in msgs(k, "major"))


def test_booster_overlapping_fin_sets_still_drop():
    """overlapping fin sets cannot be cut apart: no G14 tube, the smaller set is dropped and the message says why"""
    fins = trap(name="Fwd", cr=0.1, off=-0.15) + trap(name="Aft", cr=0.2)
    r = conv(doc(stage(nose() + tube(children=trap()), "Sust"), stage(tube(L=0.6, children=fins), "B")),
             {"stages": "boosters"})
    assert "booster-fins:B" not in decided(r) and r.design.parts[-1].kind == "Booster"
    assert any("kept 'Aft'" in m and "G14" in m for m in msgs(r, "major"))
    # fuzz 11-29: a forward set reaching ahead of the booster's front would sit off the Booster (G5): drop instead
    fins = trap(name="Fwd", cr=0.1, off=-0.55) + trap(name="Aft", cr=0.2)
    r = conv(doc(stage(nose() + tube(children=trap()), "Sust"), stage(tube(L=0.6, children=fins), "B")),
             {"stages": "boosters"})
    from or2ras.gui_rules import gui_violations
    assert "booster-fins:B" not in decided(r) and gui_violations(r.design) == []
    # fuzz 11-29: the bigger set reaching ahead of the stage is not the one kept (it would break G5 on its own)
    fins = trap(name="Big", cr=0.3, off=-0.45) + trap(name="Aft", cr=0.1)
    r = conv(doc(stage(nose() + tube(children=trap()), "Sust"), stage(tube(L=0.6, children=fins), "B")),
             {"stages": "boosters"})
    assert any("kept 'Aft'" in m for m in msgs(r, "major")) and gui_violations(r.design) == []


def test_booster_fin_tube_then_boattail_and_inner_booster():
    """a finned tube before the last booster's BoatTail, and between two boosters (Location chains through it)"""
    fins = trap(name="Fwd", cr=0.1, off=-0.3) + trap(name="Aft", cr=0.2)
    tail = transition(L=0.1, R0=0.05, R1=0.04)
    r = conv(doc(stage(nose() + tube(children=trap()), "Sust"), stage(tube(L=0.6, children=fins) + tail, "B")),
             {"stages": "boosters"})
    assert [p.kind for p in r.design.parts][-3:] == ["Booster", "BodyTube", "BoatTail"]
    from or2ras.gui_rules import gui_violations
    assert gui_violations(r.design) == []
    r2 = conv(doc(stage(nose() + tube(children=trap()), "Sust"), stage(tube(L=0.6, children=fins), "B1"),
                  stage(tube(L=0.3, children=trap(name="F2")), "B2")), {"stages": "boosters"})
    ps = r2.design.parts
    assert [p.kind for p in ps][-3:] == ["Booster", "BodyTube", "Booster"] and gui_violations(r2.design) == []
    assert ps[-1].location == pytest.approx(ps[-2].location + ps[-2].length)


def test_booster_fin_tube_equals_single_body_in_ras():
    """engine 11-29: Booster + finned BodyTube (G14) in the stack config = the merged single body exactly
    (M0.3 CD 1.9207, CNa 29.911, CP 55.044 both); dropping the 2nd fin set lost 29 % of CNa"""
    from or2ras.oracles import RasHost, ras_available
    if not ras_available():
        pytest.skip("RASAero host not available")
    fins = trap(name="Fwd", cr=0.1, off=-0.3) + trap(name="Aft", cr=0.2)
    xml = doc(stage(nose() + tube(children=trap()), "Sust"), stage(tube(L=0.6, children=fins), "B"))
    t, m = conv(xml, {"stages": "boosters"}), conv(xml, {"stages": "merge"})
    with RasHost() as h:
        a, b = h.aero(t.xml, (0.3, 1.5), config="stack"), h.aero(m.xml, (0.3, 1.5), config="sustainer")
    for x, y in zip(a, b):
        for key in ("cd", "cn_alpha_0_4_per_rad", "cp_in"):
            assert x[key] == pytest.approx(y[key], rel=1e-5)

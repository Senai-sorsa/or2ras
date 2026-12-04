"""RASAero .CDX1 -> OpenRocket .ork (ras2or): structure, edge cases, what cannot transfer, and the round trip."""

import copy
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from or2ras.cdx1 import RasDesign, RasFin, RasPart, read_string, write_string
from or2ras.convert import convert_tree
from or2ras.decisions import Resolver
from or2ras.issues import IssueLog
from verify.oracles import OR_VERSION, or_available, or_probe, ras_available
from or2ras.ork import parse
from verify.ras2or import convert_cdx1_file, convert_design, nearest_or_finish

IN = 0.0254
AEROPAC = Path("C:/Program Files (x86)/RASAero II/AeroPac104KStageOne&Two-2.CDX1")
FIN = RasFin(4, 6, 3, 3, 3, 0.125, 6, "Square")


def N(**k):
    return RasPart("NoseCone", 15, 4, **{"shape": "Tangent Ogive", **k})


def T(L=40, d=4, **k):
    return RasPart("BodyTube", L, d, **k)


def fin(**k):
    return copy.replace(FIN, **k) if hasattr(copy, "replace") else RasFin(**{**FIN.__dict__, **k})


def r2o(parts, **design):
    res = convert_design(RasDesign(parts, **design))
    log = IssueLog(echo=False)
    return res, parse(ET.fromstring(res.xml), log), log


def msgs(res, level=None):
    return [i.message for i in res.issues.issues if level is None or i.level == level]


def body(rk, stage=0):
    return [(c.tag, round(c.x / IN, 3), round(c.length / IN, 3), round(c.fore_r / IN * 2, 3),
             round(c.aft_r / IN * 2, 3)) for c in rk.stages[stage].body]


def fins_of(rk):
    return [c for st in rk.stages for b in st.body for c in b.walk() if c.tag == "trapezoidfinset"]


def back(res):
    """OR -> RAS again with the forward converter (recommended choices, standard Barrowman like the original)."""
    log = IssueLog(echo=False)
    return convert_tree(parse(ET.fromstring(res.xml), log), Resolver("recommended", {"modified-barrowman": "off"}), log,
                        source="rt.ork")


# ------------------------------------------------------------------ geometry


def test_simple_rocket_geometry_and_fins():
    res, rk, log = r2o([N(), T(fin=fin())])
    assert not [i for i in log.issues if i.level != "info"]  # OR parser accepts it cleanly
    assert body(rk) == [("nosecone", 0, 15, 0, 4), ("bodytube", 15, 40, 4, 4)]
    (f,) = fins_of(rk)
    assert f.num("fincount") == 4 and f.num("rootchord") == pytest.approx(6 * IN)
    assert f.num("height") == pytest.approx(3 * IN) and f.num("sweeplength") == pytest.approx(3 * IN)
    assert (f.x + f.num("rootchord")) / IN == pytest.approx(55)  # Location 6 = chord: TE flush with the aft end
    assert rk.reference_type == "maximum" if hasattr(rk, "reference_type") else True


@pytest.mark.parametrize("loc", [6, 8, 3])  # flush, forward, overhanging
def test_fin_location_maps_to_bottom_offset(loc):
    res, rk, _ = r2o([N(), T(fin=fin(location=loc))])
    (f,) = fins_of(rk)
    assert (f.x + f.num("rootchord")) / IN == pytest.approx(55 - (loc - 6))


@pytest.mark.parametrize("ras,shape,param", [("Conical", "conical", 0), ("Tangent Ogive", "ogive", 1),
                                             ("Von Karman Ogive", "haack", 0), ("Elliptical", "ellipsoid", None),
                                             ("Parabolic", "power", 0.5)])
def test_nose_shapes(ras, shape, param):
    res, rk, _ = r2o([N(shape=ras), T(fin=fin())])
    nc = rk.stages[0].body[0]
    assert nc.text("shape") == shape
    if param is not None:
        assert nc.num("shapeparameter") == pytest.approx(param)


def test_power_law_nose_keeps_exponent():
    res, rk, _ = r2o([N(shape="Power Law", power_law=0.6), T(fin=fin())])
    nc = rk.stages[0].body[0]
    assert nc.text("shape") == "power" and nc.num("shapeparameter") == pytest.approx(0.6)


def test_blunt_tip_dropped_with_warning():
    res, _, _ = r2o([N(blunt_radius=0.25), T(fin=fin())])
    assert any("blunt tip" in m for m in msgs(res, "warn"))


def test_nose_not_first_is_an_error():
    res, _, _ = r2o([N(), T(), RasPart("NoseCone", 5, 4, shape="Conical"), T(fin=fin())])
    assert any("NoseCone after the first part" in m for m in msgs(res, "error"))


def test_fincan_cuts_the_tube_in_front():
    # probed #21/#35: a FinCan sleeves the aft end of the tube in front (no length); its shoulder is a cone
    # in front of it, cut out of that tube (tube40+can10 sh s == tube(30-s)+cone s+tube10 to 4 digits)
    res, rk, _ = r2o([N(), T(40), RasPart("FinCan", 10, 4.4, inside_diameter=4, shoulder_length=1, fin=fin())])
    assert body(rk) == [("nosecone", 0, 15, 0, 4), ("bodytube", 15, 29, 4, 4), ("transition", 44, 1, 4, 4.4),
                        ("bodytube", 45, 10, 4.4, 4.4)]
    (f,) = fins_of(rk)
    assert f.parent.x / IN == pytest.approx(45)
    assert not msgs(res, "warn")


@pytest.mark.parametrize("L,loc", [(40, 20), (11, 8)])  # tube cut / tube used up by can + shoulder
def test_fincan_cut_keeps_the_front_tube_fins_in_place(L, loc):
    """audit H14: cutting the tube in front moves its aft end forward, so its fins' bottom offset grows to match;
    a tube the cut uses up hands its fins and guides to the can instead of losing them"""
    tube = T(L, fin=fin(location=loc), rail_diameter=0.4, rail_height=0.35)  # RAS fin TE (loc - 6) in ahead of the aft end
    res, rk, _ = r2o([N(), tube, RasPart("FinCan", 10, 4.4, inside_diameter=4, shoulder_length=1, fin=fin())])
    fwd = min(fins_of(rk), key=lambda f: f.x)
    assert len(fins_of(rk)) == 2 and (fwd.x + fwd.num("rootchord")) / IN == pytest.approx(15 + L - (loc - 6))
    assert sum(c.tag == "railbutton" for st in rk.stages for b in st.body for c in b.walk()) == 1


def test_fincan_over_whole_tube_flags_step_and_replaced_guide():
    """audit H14: a can as long as the tube widens it; the step from the nose and the lost tube rail are flagged"""
    tube = T(10, rail_diameter=0.4, rail_height=0.35)
    can = RasPart("FinCan", 10, 4.4, inside_diameter=4, shoulder_length=1, fin=fin(), rail_diameter=0.5, rail_height=0.4)
    res, rk, _ = r2o([N(), tube, can])
    warns = msgs(res, "warn")
    assert any("diameter step 4.000 -> 4.400" in m for m in warns)
    assert any("rail guide on 'BodyTube 2 + FinCan 3' replaced" in m for m in warns)


def test_boattail_behind_fincan_starts_at_can_od():
    # probed #43: RAS ignores a BoatTail's own Diameter behind a FinCan and starts it from the can OD
    can = RasPart("FinCan", 10, 4.4, inside_diameter=4, shoulder_length=1, fin=fin())
    res, rk, _ = r2o([N(), T(40), can, RasPart("BoatTail", 3, 2, rear_diameter=3)])
    assert body(rk)[-2:] == [("bodytube", 45, 10, 4.4, 4.4), ("transition", 55, 3, 4.4, 3)]
    assert any("starts from the part in front" in m for m in msgs(res, "info"))


def test_fincan_longer_than_tube_warns():
    res, _, _ = r2o([N(), T(5), RasPart("FinCan", 10, 4.4, inside_diameter=4, shoulder_length=1, fin=fin())])
    assert any("longer" in m for m in msgs(res, "warn"))


def test_fincan_shoulder_clipped_to_tube():
    res, rk, _ = r2o([N(), T(12), RasPart("FinCan", 10, 4.4, inside_diameter=4, shoulder_length=3, fin=fin())])
    assert body(rk) == [("nosecone", 0, 15, 0, 4), ("transition", 15, 2, 4, 4.4), ("bodytube", 17, 10, 4.4, 4.4)]
    assert any("runs past" in m for m in msgs(res, "warn"))


@pytest.mark.parametrize("od,sh,needle", [(4.4, 0, "divide by zero"), (4, 1, "overflow")])
def test_fincan_ras_cannot_solve(od, sh, needle):
    # probed #35: RAS itself fails on these source files; the .ork is still written (bare step / plain tube)
    res, rk, _ = r2o([N(), T(40), RasPart("FinCan", 10, od, inside_diameter=4, shoulder_length=sh, fin=fin())])
    assert any(needle in m for m in msgs(res, "warn"))
    assert [b[0] for b in body(rk)] == ["nosecone", "bodytube", "bodytube"]


def test_transition_diameter_field_ignored_like_ras():
    res, rk, _ = r2o([N(), T(30), RasPart("Transition", 2, 9, rear_diameter=4.4), T(10, 4.4, fin=fin())])
    assert body(rk)[2] == ("transition", 45, 2, 4, 4.4)
    assert any("RAS ignores it" in m for m in msgs(res, "info"))


def test_boattail_is_a_conical_transition():
    res, rk, _ = r2o([N(), T(fin=fin()), RasPart("BoatTail", 4, 4, rear_diameter=3)])
    assert body(rk)[-1] == ("transition", 55, 4, 4, 3)
    assert rk.stages[0].body[-1].text("shape") == "conical"


def test_boattail_fins_move_to_the_tube_overhanging():
    # OR forbids fins on a transition; RAS measures BoatTail fins from the tail's aft end (#30)
    res, rk, _ = r2o([N(), T(), RasPart("BoatTail", 4, 4, rear_diameter=3, fin=fin(location=5))])
    (f,) = fins_of(rk)
    assert f.parent.tag == "bodytube"
    assert (f.x + f.num("rootchord")) / IN == pytest.approx(59 - (5 - 6))  # TE 1 in behind the tail's aft end
    assert any("BoatTail" in m for m in msgs(res, "warn"))


def test_fins_on_nose_or_transition_dropped():
    res, rk, _ = r2o([N(), T(20), RasPart("Transition", 4, 4, rear_diameter=3, fin=fin()), T(10, 3)])
    assert not fins_of(rk) and any("dropped" in m for m in msgs(res, "major"))


def test_bare_diameter_step_warns():
    res, _, _ = r2o([N(), T(20), T(20, 5, fin=fin())])
    assert any("step" in m for m in msgs(res, "warn"))


# ------------------------------------------------------------------ boosters


def test_booster_with_shoulder_is_a_cone_then_tube():
    # probed #33: the shoulder is a cone from the stage-above diameter; Length follows it (#18)
    res, rk, _ = r2o([N(), T(fin=fin()), RasPart("Booster", 30, 5, shoulder_length=2, inside_diameter=4,
                                                  fin=fin())])
    assert len(rk.stages) == 2
    assert body(rk, 1) == [("transition", 55, 2, 4, 5), ("bodytube", 57, 30, 5, 5)]


def test_equal_diameter_booster_shoulder_is_plain_tube():
    res, rk, _ = r2o([N(), T(fin=fin()), RasPart("Booster", 30, 4, shoulder_length=2, fin=fin())])
    assert body(rk, 1) == [("bodytube", 55, 30, 4, 4)]  # probed #42: the shoulder adds no length


def test_narrower_booster_is_a_bare_step():
    """#42: with a shoulder RAS uses the narrow diameter (lift-free step); without one it ignores it"""
    res, rk, _ = r2o([N(), T(d=5, fin=fin()), RasPart("Booster", 30, 4, shoulder_length=2, fin=fin())])
    assert body(rk, 1) == [("bodytube", 55, 30, 4, 4)]
    assert any("bare step" in m for m in msgs(res, "warn")) and not msgs(res, "major")
    res, rk, _ = r2o([N(), T(d=5, fin=fin()), RasPart("Booster", 30, 4, fin=fin())])
    assert body(rk, 1) == [("bodytube", 55, 30, 5, 5)]
    assert any("ignores it" in m for m in msgs(res, "warn"))


def test_nested_sustainer_tail_shortens_booster_tube():
    # probed #34: RAS nests a BoatTail in front of a Booster inside it; OR stages cannot overlap
    res, rk, _ = r2o([N(), T(fin=fin()), RasPart("BoatTail", 3, 4, rear_diameter=3.5),
                      RasPart("Booster", 30, 5, shoulder_length=2, inside_diameter=4, fin=fin())])
    assert body(rk, 0)[-1] == ("transition", 55, 3, 4, 3.5)
    assert body(rk, 1) == [("transition", 58, 2, 4, 5), ("bodytube", 60, 27, 5, 5)]  # aft end 87 as in RAS
    assert any("nests" in m for m in msgs(res, "warn"))


def test_nested_tail_longer_than_booster_is_major():
    res, rk, _ = r2o([N(), T(fin=fin()), RasPart("BoatTail", 6, 4, rear_diameter=3.5),
                      RasPart("Booster", 3, 4, fin=fin(chord=2, tip_chord=1, location=2, sweep=1))])
    assert any("does not clear" in m for m in msgs(res, "major"))
    assert body(rk, 1)[-1][2] == pytest.approx(0.1)


def test_booster_boattail_fields_become_a_tail_transition():
    """geometry first: the GUI's booster tail (guide §3.7) is real geometry even though RAS's aero ignores it (#19)"""
    res, rk, _ = r2o([N(), T(fin=fin()), RasPart("Booster", 30, 4, boattail_length=3, rear_diameter=3,
                                                  fin=fin())])
    assert body(rk, 1)[0] == ("bodytube", 55, 30, 4, 4) and body(rk, 1)[1][0] == "transition"
    assert body(rk, 1)[1][2:] == (3, 4, 3)
    assert any("BoattailLength" in m and "#19" in m for m in msgs(res, "info"))


def test_recovery_drop_is_logged():
    from or2ras.cdx1 import RECOVERY_NONE
    res, _, _ = r2o([N(), T(fin=fin())], recovery={**RECOVERY_NONE, "DeviceType1": "Parachute", "Event1": "True"})
    assert any("recovery (Parachute) not written" in m for m in msgs(res, "info"))
    res, _, _ = r2o([N(), T(fin=fin())])
    assert not any("recovery" in m for m in msgs(res))


def test_inner_booster_boattail_fields_do_not_move_the_next_booster():
    """G8: the fields add no Location, so booster 2 starts at booster 1's aft end (55 + 30), not behind a tail"""
    res, rk, _ = r2o([N(), T(fin=fin()), RasPart("Booster", 30, 4, boattail_length=3, rear_diameter=3, fin=fin()),
                      RasPart("Booster", 30, 4, fin=fin())])
    assert body(rk, 1) == [("bodytube", 55, 30, 4, 4)]
    assert body(rk, 2) == [("bodytube", 85, 30, 4, 4)]
    assert not msgs(res, "warn")  # no fake 3 -> 4 in step
    assert any("another Booster follows" in m for m in msgs(res, "info"))


# ------------------------------------------------------------------ guides, surface, rocket-level


def test_guides():
    res, rk, _ = r2o([N(), T(fin=fin(), lug_diameter=0.25, lug_length=2, rail_diameter=0.4, rail_height=0.3,
                             shoe_area=0.05)])
    tags = [c.tag for b in rk.stages[0].body for c in b.walk()]
    assert "launchlug" in tags and "railbutton" in tags
    rb = next(c for b in rk.stages[0].body for c in b.walk() if c.tag == "railbutton")
    assert rb.num("instancecount") == 2
    lg = next(c for b in rk.stages[0].body for c in b.walk() if c.tag == "launchlug")
    assert lg.num("instancecount") == 2  # one RAS entry is a pair (#8)
    assert any("shoe" in m for m in msgs(res, "warn"))


@pytest.mark.parametrize("surface", ["Smooth Paint", "Rough Camouflage Paint", "Cast Iron (Very Rough)"])
def test_surface_finish_on_every_part(surface):
    res, rk, _ = r2o([N(), T(fin=fin())], surface=surface)
    finishes = {c.finish for b in rk.stages[0].body for c in b.walk()}
    assert len(finishes) == 1 and res.finish in finishes


def test_nearest_finish_is_monotonic():
    order = [nearest_or_finish(k) for k in (1e-7, 2e-6, 2e-5, 1e-4, 5e-4)]
    assert order[0] != order[-1]


def test_rocket_level_notes():
    res, _, _ = r2o([N(), T(fin=fin())], modified_barrowman=True, turbulence=False, sustainer_nozzle=1.5)
    assert any("Barrowman" in m for m in msgs(res, "major"))
    assert any("urbulence" in m for m in msgs(res, "warn"))
    assert any("nozzle" in m for m in msgs(res, "info"))
    assert any("masses" in m for m in msgs(res, "info"))


def test_turbulence_off_note_is_quantitative():
    """#41: Turbulence = False is Prandtl-Schlichting transition; the cut shrinks with rocket length"""
    from or2ras.finish import laminar_body_ratio
    assert laminar_body_ratio(1.4e6 / 2.33e7 / 0.3) == pytest.approx(0.711, abs=0.002)
    assert laminar_body_ratio(4.19e6 / 2.33e7 / 0.3) == pytest.approx(0.883, abs=0.002)
    assert laminar_body_ratio(1e-4) == laminar_body_ratio(0.01)  # all-laminar floor, no blow-up at tiny Re
    short, long_ = (next(m for m in msgs(r2o([N(), T(L=L)], turbulence=False)[0], "warn") if "urbulence" in m)
                    for L in (5, 200))
    assert "Prandtl" in short and "roughness" not in short
    pct = [int(m.split("about ")[1].split("%")[0]) for m in (short, long_)]
    assert pct[0] > 10 > pct[1] > 0
    rough = next(m for m in msgs(r2o([N(), T()], turbulence=False, surface="Galvanized Metal")[0], "warn")
                 if "urbulence" in m)
    assert "roughness penalty" in rough
    assert not any("urbulence" in m for m in msgs(r2o([N(), T()])[0]))


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_turbulence_off_body_friction_live():
    """#41: RAS's own laminar/turbulent body-friction ratio equals the Prandtl-Schlichting formula"""
    from or2ras.finish import laminar_body_ratio
    from verify.oracles import RasHost
    d = RasDesign([N(), T(L=25)], surface="Smooth (Zero Roughness)")
    on = write_string(d)
    off = on.replace("<Turbulence>True</Turbulence>", "<Turbulence>False</Turbulence>")
    assert off != on
    with RasHost() as h:
        a, b = (h.aero(x, (0.3,))[0] for x in (on, off))
    assert b["cd_body_frict"] / a["cd_body_frict"] == pytest.approx(laminar_body_ratio(40 * 0.0254), rel=0.03)


# ------------------------------------------------------------------ round trip RAS -> OR -> RAS


def _parts_sig(d):
    return [(p.kind, round(p.length, 3), round(p.diameter, 3), round(p.rear_diameter, 3) if p.kind in (
        "Transition", "BoatTail") else 0) for p in d.parts]


@pytest.mark.parametrize("parts", [
    [N(), T(fin=fin())],
    [N(shape="Von Karman Ogive"), T(20), RasPart("Transition", 3, 4, rear_diameter=3), T(20, 3, fin=fin())],
    [N(), T(fin=fin()), RasPart("BoatTail", 4, 4, rear_diameter=3)],
    [N(), T(fin=fin()), RasPart("Booster", 30, 5, shoulder_length=2, inside_diameter=4, fin=fin())],
])
def test_round_trip_geometry(parts):
    res = convert_design(RasDesign(copy.deepcopy(parts)))
    out = back(res).design
    assert _parts_sig(out) == _parts_sig(RasDesign(parts))
    for a, b in zip(out.parts, parts):
        if b.fin:
            assert a.fin.location == pytest.approx(b.fin.location, abs=1e-3)
            assert a.fin.span == pytest.approx(b.fin.span, abs=1e-3)


@pytest.mark.skipif(not AEROPAC.exists(), reason="RASAero sample not installed")
def test_aeropac_round_trip():
    res = convert_cdx1_file(AEROPAC)
    out = back(res).design
    orig = read_string(AEROPAC.read_text(encoding="utf-8-sig"))
    assert _parts_sig(out) == _parts_sig(orig)
    assert out.parts[-1].location == pytest.approx(68.5)  # RAS: 63; OR cannot nest the tail (shoulder lift aft)
    assert any("shoe" in m for m in msgs(res, "warn")) and any("nests" in m for m in msgs(res, "warn"))


@pytest.mark.skipif(not (AEROPAC.exists() and or_available()), reason="OpenRocket or RAS sample not available")
def test_aeropac_loads_cleanly_in_openrocket(tmp_path):
    p = tmp_path / "aeropac.ork"
    p.write_text(convert_cdx1_file(AEROPAC).xml, encoding="utf-8")
    o = or_probe(p, (0.3,))
    assert o["load_warnings"] in ("", "Messages[]")  # OR WarningSet.toString() when empty
    assert o["ref_area"] > 0 and o["aero"][0]["cna"] > 0


# ------------------------------------------------------------------ CLI


def test_cdx1_to_ork_then_cli_back(tmp_path):
    """verification round trip: RAS -> OR (tools/verify) -> RAS through the one-way command line"""
    from or2ras.cli import main
    res = convert_design(RasDesign([N(), T(fin=fin(), shoe_area=0.05)]))
    assert any("shoe" in i.message and i.level == "warn" for i in res.issues.issues)
    ork = tmp_path / "r.ork"
    ork.write_text(res.xml, encoding="utf-8")
    assert main([str(ork), "-o", str(tmp_path / "rt.CDX1")]) in (0, 1)
    rt = read_string((tmp_path / "rt.CDX1").read_text(encoding="utf-8"))
    assert [p.kind for p in rt.parts] == ["NoseCone", "BodyTube"]


def test_garbage_cdx1_is_a_clean_error(tmp_path):
    bad = tmp_path / "bad.cdx1"
    bad.write_text("not xml", encoding="utf-8")
    with pytest.raises(ET.ParseError):
        convert_cdx1_file(bad)


# ------------------------------------------------------------------ live: RAS on the original vs the round trip (#35)

def _live_cases():
    F, NC = fin, lambda: RasPart("NoseCone", 15, 4, shape="Conical")
    can = lambda sh: RasPart("FinCan", 10, 4.4, inside_diameter=4, shoulder_length=sh, fin=F())
    boo = lambda L, d: RasPart("Booster", L, d, shoulder_length=2, fin=F())
    return {
        "fincan": [NC(), T(), can(1)],
        "fincan sh3": [NC(), T(), can(3)],
        "fincan+booster": [NC(), T(), can(1), boo(30, 5)],
        "2 boosters": [NC(), T(fin=F()), boo(30, 5), boo(20, 6)],
        "tube after booster": [NC(), T(fin=F()), boo(30, 5), T(10, 5)],
    }


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_live_round_trip_matches_ras():
    from or2ras.convert import _place
    from verify.oracles import RasHost
    with RasHost() as h:
        for name, parts in _live_cases().items():
            _place(parts)
            d0 = RasDesign(copy.deepcopy(parts), surface="Sheet Metal")  # a grade OR has, so no finish loss
            d1 = back(convert_design(d0)).design
            for cfg in ("sustainer", "stack"):
                a, b = (h.aero(write_string(d), (0.3, 1.5), config=cfg) for d in (d0, d1))
                for x, y in zip(a, b):
                    ctx = (name, cfg, x["mach"])
                    assert y["cn_alpha_0_4_per_rad"] == pytest.approx(x["cn_alpha_0_4_per_rad"], abs=1e-3), ctx
                    assert y["cp_in"] == pytest.approx(x["cp_in"], abs=0.02), ctx
                    assert y["cd"] == pytest.approx(x["cd"], abs=2e-3), ctx


# ------------------------------------------------------------------ --compare for a .CDX1 input

def test_compare_tolerates_ras_transonic_gap(monkeypatch):
    """RAS returns no friction / base split inside its transonic fairing (M0.95): compare must not crash."""
    import verify.oracles as o
    monkeypatch.setattr(o, "or_probe", lambda ork, machs: {"aero": [
        {"mach": m, "cd": 0.5, "cna": 10.0, "cp_x": None if m == 0.95 else 1.0, "cd_friction": 0.3, "cd_base": 0.05}
        for m in machs]})

    class Host:
        def __enter__(self):
            return self

        def __exit__(self, *e):
            pass

        def aero(self, xml, machs, config):
            return [{"cd": 0.7, "cn_alpha_0_4_per_rad": 11.0, "cp_in": 40.0, "cd_base": None,
                     "cd_body_frict": None if m == 0.95 else 0.2, "cd_fin_frict": None if m == 0.95 else 0.1}
                    for m in machs]
    monkeypatch.setattr(o, "RasHost", Host)
    rows = o.compare("x.ork", "<x/>", machs=(0.8, 0.95))
    assert rows[0]["ras_cd_friction"] == pytest.approx(0.3) and rows[1]["ras_cd_friction"] is None
    # audit M19: an OpenRocket CP it could not compute stays None instead of reading as 0 in
    assert rows[0]["or_cp_in"] == pytest.approx(1.0 / IN) and rows[1]["or_cp_in"] is None


def test_or_probe_timeout_is_an_oracle_error(monkeypatch):
    """Audit M19: a hung ORProbe raised subprocess.TimeoutExpired, which callers catching OracleError missed."""
    import subprocess
    import verify.oracles as o

    def hang(cmd, **k):
        raise subprocess.TimeoutExpired(cmd, k["timeout"])
    monkeypatch.setattr(o, "or_available", lambda: True)
    monkeypatch.setattr(o.subprocess, "run", hang)
    with pytest.raises(o.OracleError, match="no answer in 3 s"):
        o.or_probe("x.ork", timeout=3)


# 26.11 adds NACA 1307 fin-body interference (finned CNa ~27% higher, finless unchanged): this pins 24.12's model
@pytest.mark.skipif(not or_available() or OR_VERSION != "24.12", reason="needs OpenRocket 24.12's fin model")
def test_openrocket_supersonic_fin_lift_is_half_ackeret(tmp_path):
    """#36: OR's fin CNa above M1.5 = 0.5 x Ackeret 4/beta (strip theory, Barrowman 1 + r/(s+r) interference)."""
    import math
    from or2ras.convert import _place
    M = (2.0, 3.0)
    cna = {}
    for k, f in (("none", None), ("rect", RasFin(4, 3, 6, 0, 3, 0.125, 3)), ("delta", RasFin(4, 6, 3, 6, 0.01, 0.125, 6))):
        parts = [RasPart("NoseCone", 15, 4, shape="Conical"), T(fin=f)]
        _place(parts)
        p = tmp_path / f"{k}.ork"
        p.write_text(convert_design(RasDesign(parts)).xml, encoding="utf-8")
        cna[k] = [a["cna"] for a in or_probe(p, M)["aero"]]
    for k in ("rect", "delta"):
        f = {"rect": (3, 3, 6), "delta": (6, 0.01, 3)}[k]
        area, s = 0.5 * (f[0] + f[1]) * f[2], f[2]
        for i, m in enumerate(M):
            ackeret = 2 * 4 / math.sqrt(m * m - 1) * area / (math.pi * 4) * (1 + 2 / (s + 2))
            assert (cna[k][i] - cna["none"][i]) / ackeret == pytest.approx(0.5, abs=0.02), (k, m)


# ------------------------------------------------------------------ bad input (reverse fuzz, 11-28)

def _seed() -> str:
    from or2ras.convert import _place
    parts = [RasPart("NoseCone", 15, 4, shape="Conical"), T(30, 4, fin=fin()), RasPart("Booster", 30, 5, fin=fin())]
    _place(parts)
    return write_string(RasDesign(parts))


@pytest.mark.parametrize("tag, val, needle", [
    ("Length", "nan", "Length: 'nan' is not a finite"),  # used to be written into the .ork as NaN
    ("Diameter", "inf", "not a finite"),
    ("Count", "inf", "Count: 'inf'"),  # used to be an uncaught OverflowError in int()
    ("Span", "zz", "Span: 'zz' is not a number"),  # the bare float() error named no field
    ("Length", "0", "must be > 0"),
    ("Diameter", "-1", "must be > 0"),
    ("Chord", "0", "chord/span > 0"),
    ("Count", "0", "count 1-8"),
    ("Thickness", "-1", "negative or over 4000"),
    ("Chord", "1e308", "negative or over 4000"),
])
def test_bad_cdx1_values_are_named_value_errors(tag, val, needle):
    import re
    xml = re.sub(rf"<{tag}>[^<]*</{tag}>", f"<{tag}>{val}</{tag}>", _seed(), count=1)
    with pytest.raises(ValueError, match=re.escape(needle)):
        convert_design(read_string(xml))


def test_seed_converts_and_two_fins_still_allowed():
    convert_design(read_string(_seed()))  # control
    import re
    two = re.sub(r"<Count>\d+</Count>", "<Count>2</Count>", _seed())
    assert "<Count>2</Count>" in two
    assert "<fincount>2</fincount>" in convert_design(read_string(two)).xml  # OR has 2-fin sets; RAS does not


def test_bad_cdx1_number_is_a_clean_error(tmp_path):
    src = tmp_path / "bad.CDX1"
    src.write_text(_seed().replace("<Length>15", "<Length>nan<!--", 1).replace("</Length>", "--></Length>", 1),
                   encoding="utf-8")
    with pytest.raises(ValueError, match="not a finite number"):
        convert_cdx1_file(src)


@pytest.mark.parametrize("L,level", [(15, None), (8, "info"), (4, "warn")])
def test_stubby_tangent_ogive_cp_note(L, level):
    """#4: RAS's tangent ogive CP is 0.466 L at any fineness; OR's true ogive moves it forward on stubby noses"""
    nose = RasPart("NoseCone", L, 4, shape="Tangent Ogive")
    res, _, _ = r2o([nose, T()])
    notes = [i for i in res.issues.issues if "0.466 L" in i.message]
    assert [i.level for i in notes] == ([level] if level else [])


def _sig(parts):
    r = lambda v: round(v, 3)
    return [(p.kind, r(p.length), r(p.diameter), r(p.location), r(p.rear_diameter), r(p.shoulder_length),
             None if p.fin is None else (p.fin.count, r(p.fin.chord), r(p.fin.span), r(p.fin.sweep),
                                         r(p.fin.tip_chord), r(p.fin.location), p.fin.airfoil)) for p in parts]


def test_round_trip_is_stable(example, tmp_path):
    """ork -> CDX1 -> ork -> CDX1 reproduces the same RAS parts (both directions agree on every mapping rule)"""
    from or2ras.convert import convert_file
    r1 = convert_file(example, Resolver("recommended", {}), IssueLog(echo=False))
    back = tmp_path / "back.ork"
    back.write_text(convert_design(read_string(r1.xml), IssueLog(echo=False)).xml, encoding="utf-8")
    r2 = convert_file(back, Resolver("recommended", {}), IssueLog(echo=False))
    assert _sig(r2.design.parts) == _sig(r1.design.parts)
    assert (r2.design.surface, r2.config) == (r1.design.surface, r1.config)


def _rt_cases():
    from .conftest import doc, nose, stage, transition, trap, tube
    sus = nose(L=0.3) + tube(L=0.6, children=trap(name="SF"))
    a = nose() + tube(L=0.8, name="A")
    can = tube(L=0.3, R=0.055, name="Can", children=trap())
    boost = {"stages": "boosters"}
    return {
        "fincan": (doc(stage(a + can)), {}),
        "fincan+tail (#43)": (doc(stage(a + can + transition(L=0.08, R0=0.055, R1=0.04, name="Tail"))), {}),
        "ramp": (doc(stage(a + tube(L=0.3, R=0.055, name="W") + tube(L=0.3, R=0.055, children=trap()))), {}),
        "narrow booster (#42)": (doc(stage(sus, "Sus"), stage(tube(L=0.5, R=0.04, children=trap()), "B")), boost),
        "wide booster (#18)": (doc(stage(sus, "Sus"), stage(transition(L=0.05, R0=0.05, R1=0.06)
                                                             + tube(L=0.5, R=0.06, children=trap()), "B")), boost),
    }


@pytest.mark.parametrize("case", list(_rt_cases()))
def test_round_trip_synthetic(case):
    from .conftest import conv
    x, ch = _rt_cases()[case]
    r1 = conv(x, ch)
    log = IssueLog(echo=False)
    back = parse(ET.fromstring(convert_design(read_string(r1.xml), log).xml), log)
    r2 = convert_tree(back, Resolver("recommended", ch), log)
    if case.startswith("fincan"):
        # RAS cuts a FinCan's shoulder cone out of the tube ahead (#35); ras2or writes that cone, so the second pass
        # sees tube + cone + finned tube: the same outline and fins, as other part kinds (audit C2 merge, 11-29)
        f1, f2 = (_fins(r.design.parts) for r in (r1, r2))
        assert f1 == f2 and _outline(r2.design.parts) == pytest.approx(_outline(r1.design.parts), abs=1e-4)
        return
    assert _sig(r2.design.parts) == _sig(r1.design.parts)


def _fins(parts):
    f = [(p.location + p.length - p.fin.location, p.fin) for p in parts if p.fin]  # fin location: from the aft end
    return [(round(x, 3), round(q.chord, 3), round(q.span, 3), round(q.sweep, 3), q.count) for x, q in f]


def _outline(parts, n=400):
    """Outer diameter sampled along the body, the FinCan sleeve and its shoulder cone drawn over the tube (#21/#35)."""
    end = max(p.location + p.length for p in parts)
    xs = [end * (i + 0.5) / n for i in range(n)]
    out = [0.0] * n
    for p in parts:
        for i, x in enumerate(xs):
            if p.kind == "FinCan" and p.location - p.shoulder_length <= x < p.location:
                t = (x - p.location + p.shoulder_length) / p.shoulder_length
                out[i] = p.inside_diameter + t * (p.diameter - p.inside_diameter)
            elif p.location <= x < p.location + p.length:
                t = (x - p.location) / p.length
                out[i] = p.diameter + t * ((p.rear_diameter or p.diameter) - p.diameter) if p.kind in (
                    "Transition", "BoatTail") else p.diameter
    return out

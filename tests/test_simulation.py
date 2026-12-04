"""SimulationList: launch weight / CG / staging delays from OpenRocket's saved simulation; engines left blank."""

import xml.etree.ElementTree as ET

import pytest

from or2ras.cdx1 import read_string
from or2ras.convert import convert_file, convert_tree
from or2ras.decisions import Resolver
from or2ras.issues import IssueLog
from or2ras.ork import parse

from .conftest import EXAMPLES, doc, msgs, nose, stage, trap, tube

def mount(des="H148R", mfr="AeroTech", cid="A", cluster=""):
    cl = f"<clusterconfiguration>{cluster}</clusterconfiguration>" if cluster else ""
    return (f'<motormount><motor configid="{cid}"><manufacturer>{mfr}</manufacturer><designation>{des}</designation>'
            f"<delay>6</delay></motor></motormount>{cl}")


def motor_tube(name="Body", **kw):
    return tube(name=name).replace("<subcomponents>", mount(**kw) + "<subcomponents>", 1)


def flight(mass=1.5, cg=0.8, status="uptodate", cid="A", rows=(), seps=(), events=()):
    """rows: later (t, mass, cg) data points; seps: stage separation times of the main branch;
    events: other (t, type) events, e.g. (1.0, "burnout")."""
    pts = "".join(f"<datapoint>{t},10,{m},{c}</datapoint>" for t, m, c in ((0, mass, cg),) + tuple(rows))
    ev = "".join(f'<event time="{t}" type="{k}"/>' for t, k in [(t, "stageseparation") for t in seps] + list(events))
    return (f'<simulations><simulation status="{status}"><conditions><configid>{cid}</configid></conditions>'
            f'<flightdata maxmach="0.5"><databranch name="Main" types="Time,Altitude,Mass,CG location">'
            f"{ev}{pts}</databranch></flightdata></simulation></simulations>")


def run(xml, choices=None):
    log = IssueLog(echo=False)
    ch = {"nozzle:sustainer": "1.0", **(choices or {})}
    return convert_tree(parse(ET.fromstring(xml), log), Resolver("recommended", ch), log, source="t.ork")


def one(sim="", **kw):
    return doc(stage(nose() + motor_tube(**kw), "Sustainer"), sim=sim)


def test_weight_cg_converted_and_engine_left_blank():
    r = run(one(flight()))
    s = r.design.simulation
    assert s["SustainerEngine"] == "" and "<SustainerEngine>" not in r.xml  # RAS's reader rejects an empty one
    assert any("engines left blank" in m for m in msgs(r, "info"))
    assert s["SustainerLaunchWt"] == pytest.approx(1.5 * 2.20462262)
    assert s["SustainerCG"] == pytest.approx(0.8 / 0.0254)
    assert (s["IncludeBooster1"], s["IncludeBooster2"]) == ("False", "False")
    assert s["SustainerNozzleDiameter"] == pytest.approx(1.0)
    back = read_string(r.xml).simulation  # round trip through the writer
    assert back["SustainerCG"] == pytest.approx(s["SustainerCG"])
    why = next(d.why for d in r.decisions if d.id == "nozzle:sustainer")
    assert "mount inside" in why  # the mount size is shown as a hint, never recommended


def test_openrocket_26_11_column_keys_read_like_24_12_names():
    # OpenRocket 26.11 (format 1.11) writes types="time,altitude,mass,cg_location" instead of display names
    keys = flight(rows=[(1.0, 1.2, 0.85)], seps=[1.0]).replace("Time,Altitude,Mass,CG location", "time,altitude,mass,cg_location")
    a, b = run(one(flight(rows=[(1.0, 1.2, 0.85)], seps=[1.0]))).design.simulation, run(one(keys)).design.simulation
    assert b is not None and b == a


def test_no_saved_simulation_writes_none():
    for xml in (doc(stage(nose() + tube())), one()):
        r = run(xml)
        assert r.design.simulation is None and "<SimulationList>" not in r.xml


def test_outdated_sim_warns():
    r = run(one(flight(status="outdated")))
    assert r.design.simulation["SustainerLaunchWt"] > 0 and any("outdated" in m for m in msgs(r, "warn"))


def staged(sim, n=2, choices=None):
    fins = trap()
    sts = [stage(nose() + motor_tube(des="C6", mfr="Estes").replace("<subcomponents>", "<subcomponents>" + fins, 1),
                 "Sustainer")]
    sts += [stage(motor_tube(f"B{i}", des="H148R").replace("<subcomponents>", "<subcomponents>" + fins, 1), f"B{i}")
            for i in range(1, n)]
    return run(doc(*sts, sim=sim), choices=choices)


def test_staged_booster_is_whole_stack_sustainer_is_after_separation():
    # the point at t = 1.0 already shows the separated mass (OpenRocket's way); RAS flies each phase with its own
    # weight only (#49), so Booster1 = launch stack, Sustainer = what is left after separation
    r = staged(flight(2.5, 1.3, rows=((0.5, 2.4, 1.29), (1.0, 1.4, 0.95), (1.1, 1.39, 0.95)), seps=(1.0,)))
    s = r.design.simulation
    assert s["IncludeBooster1"] == "True"
    assert s["Booster1LaunchWt"] == pytest.approx(2.5 * 2.20462262) and s["Booster1CG"] == pytest.approx(1.3 / 0.0254)
    assert s["SustainerLaunchWt"] == pytest.approx(1.4 * 2.20462262) and s["SustainerCG"] == pytest.approx(0.95 / 0.0254)


def test_separation_point_still_carrying_the_booster_takes_the_next_point():
    s = staged(flight(2.5, 1.3, rows=((1.0, 2.3, 1.2), (1.01, 1.4, 0.95)), seps=(1.0,))).design.simulation
    assert s["SustainerLaunchWt"] == pytest.approx(1.4 * 2.20462262)


def test_three_stages_and_missing_separation():
    rows = ((1.0, 2.0, 1.0), (2.0, 1.0, 0.5))
    s = staged(flight(3.0, 1.5, rows=rows, seps=(1.0, 2.0)), n=3).design.simulation
    assert [round(s[k + "LaunchWt"] / 2.20462262, 3) for k in ("Booster2", "Booster1", "Sustainer")] == [3.0, 2.0, 1.0]
    assert s["IncludeBooster2"] == "True"
    r = staged(flight(3.0, 1.5, rows=rows, seps=(1.0,)), n=3)  # the sim never reached the second separation
    assert r.design.simulation["SustainerLaunchWt"] == 0.0 and r.design.simulation["Booster1LaunchWt"] > 0
    assert any("no separation" in m for m in msgs(r, "warn"))


def test_staging_delays_come_from_openrocket_events():
    """audit C11: RAS's delays (manual p.85) = burnout -> separation coast, separation -> next ignition coast"""
    ev = ((0, "ignition"), (1.0, "burnout"), (2.0, "ignition"), (3.0, "burnout"))
    r = staged(flight(2.5, 1.3, rows=((1.5, 1.4, 0.95),), seps=(1.5,), events=ev))
    s = r.design.simulation
    assert (s["Booster1SeparationDelay"], s["SustainerIgnitionDelay"]) == (0.5, 0.5)
    assert s["Booster1IgnitionDelay"] == 0.0
    assert any("staging delays" in m for m in msgs(r, "info"))
    assert "<SustainerIgnitionDelay>0.5<" in r.xml


def test_three_stage_delays_and_unwritten_booster2_coast():
    ev = ((0.6, "burnout"), (1.2, "ignition"), (2.0, "burnout"), (2.3, "ignition"))
    rows = ((1.0, 2.0, 1.0), (2.3, 1.0, 0.5))
    r = staged(flight(3.0, 1.5, rows=rows, seps=(1.0, 2.3), events=ev), n=3)
    s = r.design.simulation
    assert (s["Booster1IgnitionDelay"], s["Booster1SeparationDelay"], s["SustainerIgnitionDelay"]) == (0.2, 0.3, 0.0)
    assert s["Booster2Delay"] == 0.0 and any("booster 2 coasts 0.40 s" in m for m in msgs(r, "warn"))


def test_merged_stages_fly_the_launch_stack():
    s = staged(flight(2.5, 1.3, rows=((1.0, 1.4, 0.95),), seps=(1.0,)), choices={"stages": "merge"}).design.simulation
    assert s["IncludeBooster1"] == "False" and s["SustainerLaunchWt"] == pytest.approx(2.5 * 2.20462262)


def test_two_stage_example():
    p = next(e for e in EXAMPLES if e.name == "Two stage high power rocket.ork")
    s = convert_file(p, Resolver("recommended"), IssueLog(echo=False)).design.simulation
    assert (s["SustainerEngine"], s["Booster1Engine"]) == ("", "")
    # OpenRocket data: 2.574 kg at launch, 1.435 kg sustainer at separation (t = 1.535 s)
    assert s["Booster1LaunchWt"] == pytest.approx(2.574 * 2.20462262, abs=0.01)
    assert s["SustainerLaunchWt"] == pytest.approx(1.435 * 2.20462262, abs=0.01)


def test_lengthened_short_ellipse_moves_the_launch_cg_aft():
    # audit C12: RAS CGs are from the nose tip (#49), so the inches a too-short ellipse gains (#59) move the CG aft
    def ell(L, pick):
        xml = doc(stage(nose(L=L, shape="ellipsoid") + motor_tube(), "Sustainer"), sim=flight())
        r = run(xml, choices={"nose-short:Nose": pick})
        return r.design.simulation["SustainerCG"], r.design.parts[0].length - L / 0.0254
    cg, added = ell(0.02, "lengthen")
    assert added > 0 and cg == pytest.approx(0.8 / 0.0254 + added)
    assert ell(0.02, "power-fit")[0] == pytest.approx(0.8 / 0.0254)  # true length: CG unchanged
    cg, added = ell(0.0499, "lengthen")  # near-hemisphere, lengthened without asking
    assert added > 0 and cg == pytest.approx(0.8 / 0.0254 + added)


def _nozzle_tube(motors, cluster="", R=0.05):
    """A motor tube whose <motor> elements carry OpenRocket 26.11's <nozzleexitdiameter> (m): {configid: exit}."""
    ms = "".join(f'<motor configid="{c}"><manufacturer>AeroTech</manufacturer><designation>H148R</designation>'
                 f"<delay>6</delay><nozzleexitdiameter>{e}</nozzleexitdiameter></motor>" for c, e in motors.items())
    cl = f"<clusterconfiguration>{cluster}</clusterconfiguration>" if cluster else ""
    return tube(R=R).replace("<subcomponents>", f"<motormount>{ms}</motormount>{cl}<subcomponents>", 1)


def _no_answer(xml, choices=None):
    log = IssueLog(echo=False)
    return convert_tree(parse(ET.fromstring(xml), log), Resolver("recommended", choices or {}), log, source="t.ork")


def test_openrocket_26_11_nozzle_exit_is_taken_from_the_motor():
    r = _no_answer(doc(stage(nose() + _nozzle_tube({"A": 0.02})), sim=flight()))
    assert r.design.sustainer_nozzle == pytest.approx(0.02 / 0.0254)
    d = next(d for d in r.decisions if d.id == "nozzle:sustainer")
    assert d.suggested and d.chosen == d.suggested and "OpenRocket's motor configuration" in d.why
    assert not any("nozzle exit diameter unknown" in m for m in msgs(r, "warn"))
    # a typed answer still wins over the file's value
    r = _no_answer(doc(stage(nose() + _nozzle_tube({"A": 0.02})), sim=flight()), {"nozzle:sustainer": "0.5"})
    assert r.design.sustainer_nozzle == pytest.approx(0.5)


def test_clustered_nozzles_become_one_exit_of_the_same_area():
    r = _no_answer(doc(stage(nose() + _nozzle_tube({"A": 0.01}, cluster="4-ring")), sim=flight()))
    assert r.design.sustainer_nozzle == pytest.approx(0.01 * 2 / 0.0254)  # d * sqrt(4)


def test_nozzle_exit_follows_the_picked_simulations_configuration():
    sims = "".join(f"<simulation><name>{n}</name><conditions><configid>{c}</configid></conditions></simulation>"
                   for n, c in (("small", "A"), ("big", "B")))
    xml = doc(stage(nose() + _nozzle_tube({"A": 0.01, "B": 0.03})), sim=f"<simulations>{sims}</simulations>")
    assert _no_answer(xml).design.sustainer_nozzle == pytest.approx(0.01 / 0.0254)
    assert _no_answer(xml, {"simulation": "2: big"}).design.sustainer_nozzle == pytest.approx(0.03 / 0.0254, rel=1e-5)  # 6 figures, as a typed answer


def test_nozzle_exit_wider_than_the_base_or_missing_is_left_unknown():
    r = _no_answer(doc(stage(nose() + _nozzle_tube({"A": 0.2})), sim=flight()))  # 7.9 in exit on a 3.9 in base
    assert r.design.sustainer_nozzle == 0 and any("wider than the base" in m for m in msgs(r, "warn"))
    r = _no_answer(one(flight()))  # OpenRocket 24.12: no tag, asked with no recommendation as before
    d = next(d for d in r.decisions if d.id == "nozzle:sustainer")
    assert r.design.sustainer_nozzle == 0 and not d.suggested and d.chosen == "unknown"


@pytest.mark.parametrize("cluster,cid,warned", [("4-ring", "A", True), ("single", "A", False), ("4-ring", "B", False)])
def test_a_motor_cluster_is_warned_once_as_one_ras_motor(cluster, cid, warned):
    """OpenRocket 26.11's export warns that RAS flies one motor; or2ras too, only for a cluster that holds a motor
    in the simulated configuration, and never as an aero issue."""
    r = run(doc(stage(nose() + motor_tube(cluster=cluster, cid=cid, name="Mount")), sim=flight()))
    hits = [i for i in r.issues.issues if "clustered motors" in i.message]
    assert len(hits) == warned
    if warned:
        assert hits[0].component == "Mount" and hits[0].impact == "flight sim" and "4 clustered" in hits[0].message

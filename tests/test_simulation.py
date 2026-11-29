"""SimulationList: engines matched by name in RAS's rasp.eng, launch weight / CG from OpenRocket's saved simulation."""

import xml.etree.ElementTree as ET

import pytest

from or2ras import motors
from or2ras.cdx1 import read_string
from or2ras.convert import convert_file, convert_tree
from or2ras.decisions import Resolver
from or2ras.issues import IssueLog
from or2ras.ork import parse

from .conftest import EXAMPLES, FIX, decided, doc, msgs, nose, stage, trap, tube

ENG = FIX / "mini_rasp.eng"


def mount(des="H148R", mfr="AeroTech", cid="A", cluster=""):
    cl = f"<clusterconfiguration>{cluster}</clusterconfiguration>" if cluster else ""
    return (f'<motormount><motor configid="{cid}"><manufacturer>{mfr}</manufacturer><designation>{des}</designation>'
            f"<delay>6</delay></motor></motormount>{cl}")


def motor_tube(name="Body", **kw):
    return tube(name=name).replace("<subcomponents>", mount(**kw) + "<subcomponents>", 1)


def flight(mass=1.5, cg=0.8, status="uptodate", cid="A", rows=(), seps=()):
    """rows: later (t, mass, cg) data points; seps: stage separation times of the main branch."""
    pts = "".join(f"<datapoint>{t},10,{m},{c}</datapoint>" for t, m, c in ((0, mass, cg),) + tuple(rows))
    ev = "".join(f'<event time="{t}" type="stageseparation"/>' for t in seps)
    return (f'<simulations><simulation status="{status}"><conditions><configid>{cid}</configid></conditions>'
            f'<flightdata maxmach="0.5"><databranch name="Main" types="Time,Altitude,Mass,CG location">'
            f"{ev}{pts}</databranch></flightdata></simulation></simulations>")


def run(xml, rasp=ENG, choices=None):
    log = IssueLog(echo=False)
    return convert_tree(parse(ET.fromstring(xml), log), Resolver("recommended", dict(choices or {})), log,
                        nozzle_in=1.0, source="t.ork", rasp_eng=rasp)


def one(sim="", **kw):
    return doc(stage(nose() + motor_tube(**kw), "Sustainer"), sim=sim)


def test_exact_name_is_picked_without_asking_and_weight_cg_converted():
    r = run(one(flight()))
    s = r.design.simulation
    assert s["SustainerEngine"] == "H148R  (AT)" and not [d for d in decided(r) if d.startswith("motor")]
    assert s["SustainerLaunchWt"] == pytest.approx(1.5 * 2.20462262)
    assert s["SustainerCG"] == pytest.approx(0.8 / 0.0254)
    assert (s["IncludeBooster1"], s["IncludeBooster2"]) == ("False", "False")
    assert s["SustainerNozzleDiameter"] == pytest.approx(1.0)
    back = read_string(r.xml).simulation  # round trip through the writer
    assert back["SustainerEngine"] == "H148R  (AT)" and back["SustainerCG"] == pytest.approx(s["SustainerCG"])


def test_suffix_name_is_asked_recommends_it_and_warns():
    r = run(one(des="I59WN"))
    assert decided(r)["motor:sustainer"] == "m1"
    assert r.design.simulation["SustainerEngine"] == "I59WN-P  (AT)"
    assert any("another name" in m for m in msgs(r, "warn"))
    r = run(one(des="I59WN"), choices={"motor:sustainer": "none"})
    assert r.design.simulation["SustainerEngine"] == ""
    assert "<SustainerEngine>" not in r.xml  # RAS's writer omits an empty engine; its reader rejects an empty one


def test_hybrid_designation_matches_by_dash_part():
    r = run(one(des="2800CC172L-L540", mfr="HyperTEK"))
    assert r.design.simulation["SustainerEngine"] == "L540  (HT)"


def test_same_name_other_maker_ambiguity_stays_within_maker():
    assert run(one(des="C6", mfr="Estes")).design.simulation["SustainerEngine"] == "C6  (ES)"
    assert run(one(des="C6", mfr="Quest")).design.simulation["SustainerEngine"] == "C6  (QU)"


@pytest.mark.parametrize("des,mfr", [("Z9", "AeroTech"), ("H148R", "Nobody Rocketry")])
def test_unknown_motor_or_maker_leaves_engine_blank(des, mfr):
    r = run(one(des=des, mfr=mfr))
    assert r.design.simulation["SustainerEngine"] == ""
    assert any("not in RASAero's motor list" in m for m in msgs(r, "warn"))


def test_missing_or_unreadable_motor_list_warns(monkeypatch, tmp_path):
    r = run(one(), rasp=tmp_path / "nope.eng")
    assert r.design.simulation["SustainerEngine"] == "" and any("cannot read" in m for m in msgs(r, "warn"))
    monkeypatch.setattr(motors, "default_path", lambda: None)
    r = run(one(), rasp=None)
    assert any("not found" in m for m in msgs(r, "warn"))


def test_no_motor_writes_no_simulation():
    r = run(doc(stage(nose() + tube())))
    assert r.design.simulation is None and "<SimulationList>" not in r.xml


def test_motor_of_the_simulated_config_only():
    assert run(one(flight(cid="B"), cid="A")).design.simulation is None  # mount has no motor in config B


def test_no_sim_data_and_outdated_sim_warn():
    r = run(one())
    assert r.design.simulation["SustainerLaunchWt"] == 0.0 and any("no saved" in m for m in msgs(r, "warn"))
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
    assert (s["SustainerEngine"], s["Booster1Engine"]) == ("C6  (ES)", "H148R  (AT)")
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


def test_merged_stages_fly_the_launch_stack():
    s = staged(flight(2.5, 1.3, rows=((1.0, 1.4, 0.95),), seps=(1.0,)), choices={"stages": "merge"}).design.simulation
    assert s["IncludeBooster1"] == "False" and s["SustainerLaunchWt"] == pytest.approx(2.5 * 2.20462262)


def test_weight_not_above_ras_motor_weight_warns():
    # H148R is 0.2044 kg in rasp.eng: RAS's Flight Simulation refuses a phase that is not heavier than its motor
    assert any("refuse to run" in m for m in msgs(run(one(flight(mass=0.2))), "warn"))
    assert not any("refuse to run" in m for m in msgs(run(one(flight(mass=0.25))), "warn"))
    assert not any("refuse to run" in m for m in msgs(run(one()), "warn"))  # no sim data: weight 0 warned elsewhere


def test_cluster_and_second_mount_warn_and_keep_first():
    r = run(one(cluster="4-ring"))
    assert r.design.simulation["SustainerEngine"] == "H148R  (AT)" and any("cluster" in m for m in msgs(r, "warn"))
    xml = doc(stage(nose() + motor_tube() + motor_tube("Aft", des="C6", mfr="Estes"), "Sustainer"))
    r = run(xml)
    assert r.design.simulation["SustainerEngine"] == "H148R  (AT)" and any("2 motor mounts" in m for m in msgs(r, "warn"))


def test_ras_maker_and_load_parse_like_ras():
    assert motors.ras_maker("AeroTech") == "AT" and motors.ras_maker("Cesaroni Technology Inc.") == "CTI"
    db = motors.load(ENG)
    names = [motors.ras_name(n, m) for n, m, _ in db]
    assert "B6-0  (ES)" in names and "L540  (HT)" in names
    assert db[0] == ("H148R", "AT", pytest.approx(0.2044))  # total kg: the 6th header field, as RAS reads it


@pytest.mark.parametrize("name,engines", [("Two stage high power rocket.ork", ("H148R  (AT)", "H148R  (AT)")),
                                          ("Simulation extensions.ork", ("L540  (HT)", ""))])
def test_examples(name, engines):
    p = next(e for e in EXAMPLES if e.name == name)
    s = convert_file(p, Resolver("recommended"), IssueLog(echo=False), 1.0, ENG).design.simulation
    assert (s["SustainerEngine"], s["Booster1Engine"]) == engines
    if engines[1]:  # OpenRocket data: 2.574 kg at launch, 1.435 kg sustainer at separation (t = 1.535 s)
        assert s["Booster1LaunchWt"] == pytest.approx(2.574 * 2.20462262, abs=0.01)
        assert s["SustainerLaunchWt"] == pytest.approx(1.435 * 2.20462262, abs=0.01)

"""Recovery: sustainer parachutes -> RASAero's apogee device (1) and altitude device (2)."""

import pytest

from or2ras.cdx1 import RECOVERY_NONE, read_string
from or2ras.convert import convert_file
from or2ras.decisions import Resolver
from or2ras.issues import IssueLog

from .conftest import EXAMPLES, conv, doc, msgs, nose, stage, tube


def chute(name="Main", ev="apogee", alt=150.0, d=0.9144, cd="1.5", delay=0.0, configs="", tag="parachute"):
    size = f"<diameter>{d}</diameter>" if tag == "parachute" else "<striplength>1.0</striplength>"
    return (f"<{tag}><name>{name}</name><cd>{cd}</cd><deployevent>{ev}</deployevent>"
            f"<deployaltitude>{alt}</deployaltitude><deploydelay>{delay}</deploydelay>{size}{configs}</{tag}>")


def rocket(*chutes, booster="", extra_rocket="", sim=""):
    st = [stage(nose() + tube(children="".join(chutes)), "Sustainer")]
    if booster:
        st.append(stage(tube(name="BoosterTube", children=booster), "Booster"))
    return doc(*st, sim=sim, extra_rocket=extra_rocket)


def test_no_chute_writes_ras_default_block():
    r = conv(doc(stage(nose() + tube())))
    assert r.design.recovery == RECOVERY_NONE
    assert "<DeviceType1>None</DeviceType1>" in r.xml


def test_dual_deploy_maps_apogee_to_1_and_altitude_to_2():
    r = conv(rocket(chute("Drogue", "apogee", d=0.3048, cd="0.61"), chute("Main", "altitude", alt=152.4)))
    rec = r.design.recovery
    assert (rec["DeviceType1"], rec["EventType1"], rec["Event1"]) == ("Parachute", "Apogee", "True")
    assert rec["Size1"] == pytest.approx(12.0) and rec["CD1"] == pytest.approx(0.61)
    assert (rec["DeviceType2"], rec["EventType2"]) == ("Parachute", "Altitude")
    assert rec["Size2"] == pytest.approx(36.0) and rec["Altitude2"] == pytest.approx(500.0)
    back = read_string(r.xml).recovery  # round trip through the writer
    assert back["Altitude2"] == pytest.approx(500.0) and back["EventType2"] == "Altitude"
    assert not [m for m in msgs(r, "warn") if "parachute" in m.lower()]


@pytest.mark.parametrize("alt", [1e9, -10.0])
def test_absurd_deploy_altitude_is_a_conversion_error(alt):
    """fuzz: a 1e9 m altitude-chute deploy altitude was written to RAS; an apogee chute's unused one is ignored."""
    from or2ras.convert import ConversionError
    with pytest.raises(ConversionError, match="Main: deployaltitude .* m is not a plausible deploy altitude"):
        conv(rocket(chute("Main", "altitude", alt=alt)))
    assert conv(rocket(chute("Drogue", "apogee", alt=alt))).design.recovery["DeviceType1"] == "Parachute"


@pytest.mark.parametrize("cd", ["1e9", "0", "-1"])
def test_absurd_chute_cd_is_a_conversion_error(cd):
    from or2ras.convert import ConversionError
    with pytest.raises(ConversionError, match="Main: parachute CD .* is not a plausible drag coefficient"):
        conv(rocket(chute("Main", cd=cd)))


def test_ejection_is_apogee_with_warning_and_auto_cd_is_08():
    r = conv(rocket(chute(ev="ejection", cd="auto", delay=1.5)))
    assert r.design.recovery["EventType1"] == "Apogee" and r.design.recovery["CD1"] == pytest.approx(0.8)
    w = " ".join(msgs(r, "warn"))
    assert "ejection" in w and "deploy delay" in w


def test_only_altitude_chute_leaves_device_1_empty():
    r = conv(rocket(chute(ev="altitude", alt=300.0)))
    assert r.design.recovery["DeviceType1"] == "None" and r.design.recovery["DeviceType2"] == "Parachute"
    assert any("no apogee device" in m for m in msgs(r, "warn"))  # audit C5: manual p.63 always pairs Event 2 with 1
    assert not any("no apogee device" in m for m in msgs(conv(rocket(chute("D"), chute(ev="altitude"))), "warn"))


def test_streamer_extra_chute_odd_event_and_never():
    r = conv(rocket(chute("A"), chute("B"), chute("S", tag="streamer"), chute("L", "lowerstageseparation"),
                    chute("N", "never")))
    w = " ".join(msgs(r, "warn"))
    assert "second apogee" in w and "streamer" in w and "lowerstageseparation" in w
    assert "'N'" not in w and "N" not in [i.component for i in r.issues.issues]
    assert r.design.recovery["DeviceType2"] == "None"


def test_booster_chute_is_noted_not_written():
    r = conv(rocket(booster=chute("BoosterChute")))
    assert r.design.recovery["DeviceType1"] == "None"
    assert any("booster stage" in m for m in msgs(r, "info"))


def test_per_config_override_follows_first_simulation():
    cfgs = ('<deploymentconfiguration configid="A"><deployevent>altitude</deployevent>'
            "<deployaltitude>91.44</deployaltitude></deploymentconfiguration>"
            '<deploymentconfiguration configid="B"><deployevent>never</deployevent></deploymentconfiguration>')
    mc = '<motorconfiguration configid="B"/><motorconfiguration configid="A" default="true"/>'
    r = conv(rocket(chute(ev="ejection", configs=cfgs), extra_rocket=mc))  # no simulation: default config A
    assert r.design.recovery["EventType2"] == "Altitude" and r.design.recovery["Altitude2"] == pytest.approx(300.0)
    sim = "<simulations><simulation><conditions><configid>B</configid></conditions></simulation></simulations>"
    r = conv(rocket(chute(ev="ejection", configs=cfgs), extra_rocket=mc, sim=sim))  # simulation flies B: never
    assert r.design.recovery == RECOVERY_NONE


@pytest.mark.parametrize("name, dev1, dev2", [
    ("Dual parachute deployment.ork", ("Parachute", 12.0), ("Parachute", 42.0)),
    ("Two stage high power rocket.ork", ("Parachute", 12.0), ("Parachute", 36.0)),
])
def test_examples(name, dev1, dev2):
    p = next(e for e in EXAMPLES if e.name == name)
    res = convert_file(p, Resolver("recommended"), IssueLog(echo=False))
    rec = res.design.recovery
    assert (rec["DeviceType1"], round(rec["Size1"], 1)) == dev1
    assert (rec["DeviceType2"], round(rec["Size2"], 1)) == dev2
    assert rec["Altitude2"] == pytest.approx(500.0)

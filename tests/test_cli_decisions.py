"""CLI, interactive decisions and the optional live OpenRocket/RASAero cross-check."""

import io

import pytest

from or2ras.cdx1 import read_string
from or2ras.cli import main
from or2ras.decisions import Choice, Decision, DecisionError, Resolver
from or2ras.oracles import or_available, or_probe, ras_available

from .conftest import EXAMPLES, FIX

BASIC = FIX / "basic.ork"


def _d():
    return Decision("x:y", "pick", "because", [Choice("a", "A"), Choice("b", "B")], "b")


@pytest.mark.parametrize("answers,expect", [([""], "b"), (["1"], "a"), (["a"], "a"), (["9", "zz", "2"], "b"),
                                            (["9"] * 6, "b")])
def test_interactive_prompt(answers, expect):
    it = iter(answers)
    r = Resolver("interactive", input_fn=lambda _: next(it), out=io.StringIO())
    assert r.ask(_d()) == expect and r.made[0].source == "user"


def test_input_closed_takes_recommended_for_the_rest():
    def eof(_):
        raise EOFError
    out = io.StringIO()
    r = Resolver("interactive", input_fn=eof, out=out)
    assert r.ask(_d()) == "b" and r.ask(_d()) == "b"
    assert out.getvalue().count("input closed") == 1  # asked once, then stops asking


def test_cli_ctrl_c_writes_nothing(tmp_path, monkeypatch, capsys):
    import or2ras.cli as cli
    def boom(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(cli, "convert_file", boom)
    out = tmp_path / "x.CDX1"
    assert cli.main([str(BASIC), "-o", str(out)]) == 130
    assert not out.exists() and not out.with_suffix(".report.md").exists()
    assert "aborted" in capsys.readouterr().err


def test_override_and_unused():
    r = Resolver("recommended", {"x:y": "a", "nope": "z"})
    assert r.ask(_d()) == "a" and r.made[0].source == "override"
    assert r.unused_overrides() == ["nope"]
    with pytest.raises(DecisionError):
        Resolver("recommended", {"x:y": "c"}).ask(_d())


def test_cli_writes_cdx1_and_report(tmp_path, capsys):
    out = tmp_path / "basic.CDX1"
    assert main([str(BASIC), "-o", str(out), "--yes", "--nozzle-in", "1.5"]) == 0
    d = read_string(out.read_text(encoding="utf-8"))
    assert d.parts[0].kind == "NoseCone" and d.sustainer_nozzle == pytest.approx(1.5)
    rep = (tmp_path / "basic.report.md").read_text(encoding="utf-8")
    assert "Part mapping" in rep and "NoseCone" in rep
    assert "wrote" in capsys.readouterr().err


@pytest.mark.parametrize("ex", EXAMPLES, ids=[p.stem for p in EXAMPLES])
def test_cli_log_records_every_issue_choice_and_part(tmp_path, ex):
    out = tmp_path / "o.CDX1"
    assert main([str(ex), "-o", str(out), "--yes", "-q", "--no-report", "--choice", "turbulence=off"]) in (0, 1)
    log = (tmp_path / "o.log").read_text(encoding="utf-8")
    flat = " ".join(log.split())
    from or2ras.convert import convert_file
    res = convert_file(ex, Resolver("recommended", {"turbulence": "off"}))
    for i in res.issues.issues:  # every simplification / inaccuracy / drop, verbatim
        assert " ".join(i.message.split()) in flat, i.message
    for d in res.decisions:
        assert d.id in log
    assert "turbulence: " in log and "NOT the recommended 'on'" in log
    assert all(f"{ras} <- {src}" in log for ras, src in res.mapping)
    assert not (tmp_path / "o.report.md").exists()


def test_cli_refuses_overwrite_and_bad_args(tmp_path):
    out = tmp_path / "o.CDX1"
    out.write_text("keep")
    assert main([str(BASIC), "-o", str(out), "--yes"]) == 2 and out.read_text() == "keep"
    assert main([str(BASIC), "-o", str(out), "--yes", "--force", "--no-report"]) == 0
    assert main([str(tmp_path / "missing.ork")]) == 2
    assert main([str(BASIC), "-o", str(tmp_path / "x.CDX1"), "--choice", "noequals"]) == 2


def test_cli_bad_choice_key(tmp_path):
    two = next(p for p in EXAMPLES if "two" in p.stem.lower() or "three" in p.stem.lower())
    assert main([str(two), "-o", str(tmp_path / "t.CDX1"), "--yes", "--choice", "stages=nonsense", "-q"]) == 2


def test_cli_garbage_input(tmp_path):
    bad = tmp_path / "bad.ork"
    bad.write_bytes(b"not a rocket")
    assert main([str(bad), "-o", str(tmp_path / "b.CDX1"), "--yes", "-q"]) == 1


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_accepts_converted_basic():
    from or2ras.convert import convert_file
    from or2ras.oracles import RasHost
    res = convert_file(BASIC, nozzle_in=1.0)
    with RasHost() as h:
        rows = h.aero(res.xml, (0.3, 0.6), config=res.config)
    assert all(r["cd"] > 0 and r["cn_alpha_0_4_per_rad"] > 0 for r in rows)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_lug_rule_still_holds():
    """Guards the probed lug rule the converter's drag note quotes (dCD = 5.75 (d/Dref)^2, length-free)."""
    import re
    from or2ras.convert import _Converter as Converter, convert_file
    from or2ras.oracles import RasHost
    res = convert_file(BASIC, nozzle_in=1.0)
    dref = max(p.diameter for p in res.design.parts)
    d = 0.1 * dref

    def with_lug(L):
        x = re.sub(r"<LaunchLugDiameter>[^<]*<", "<LaunchLugDiameter>0<", res.xml)
        x = re.sub(r"<LaunchLugLength>[^<]*<", "<LaunchLugLength>0<", x)
        return x.replace("<LaunchLugDiameter>0<", f"<LaunchLugDiameter>{d}<", 1).replace(
            "<LaunchLugLength>0<", f"<LaunchLugLength>{L}<", 1)
    with RasHost() as h:
        cds = [h.aero(with_lug(L), (0.3,), config=res.config)[0].get("cd_protub", 0.0) for L in (0.5, 3.0)]
    assert cds == pytest.approx([Converter.LUG_K * 0.01] * 2, rel=0.01)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_rail_rule_still_holds():
    """Guards the probed rail-guide rule (dCD = 6.73 d h / Dref^2 at M0.3) the converter's note quotes."""
    import re
    from or2ras.convert import _Converter as Converter, convert_file
    from or2ras.oracles import RasHost
    res = convert_file(BASIC, nozzle_in=1.0)
    x = res.xml
    for t in ("LaunchLugDiameter", "LaunchLugLength", "RailGuideDiameter", "RailGuideHeight", "LaunchShoeArea"):
        x = re.sub(rf"<{t}>[^<]*<", f"<{t}>0<", x)
    dref = max(p.diameter for p in res.design.parts)
    d, h = 0.1 * dref, 0.06 * dref
    x = x.replace("<RailGuideDiameter>0<", f"<RailGuideDiameter>{d}<", 1).replace(
        "<RailGuideHeight>0<", f"<RailGuideHeight>{h}<", 1)
    with RasHost() as host:
        cd = host.aero(x, (0.3,), config=res.config)[0].get("cd_protub", 0.0)
    assert cd == pytest.approx(Converter.RAIL_K * 0.1 * 0.06, rel=0.01)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_runs_every_converted_stack():
    """Every converted multi-stage example (incl. a trailing booster BoatTail) must solve in the stack config."""
    from or2ras.convert import convert_file
    from or2ras.oracles import RasHost
    done = 0
    with RasHost() as h:
        for p in EXAMPLES:
            res = convert_file(p, nozzle_in=1.0)
            if res.config != "stack":
                continue
            rows = h.aero(res.xml, (0.3, 0.6), config="stack")
            assert all(r["cd"] > 0 and r["cn_alpha_0_4_per_rad"] > 0 for r in rows), p.stem
            done += 1
    assert done >= 3


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_fincan_is_a_sleeve():
    """Probed #21: a FinCan adds no length, so the converted can must keep OR's CP station; CNa is per the can's Aref."""
    from .conftest import conv, doc, nose, stage, trap, tube
    from or2ras.oracles import RasHost
    can = conv(doc(stage(nose() + tube(L=0.6) + tube(L=0.3, R=0.06, name="Can", children=trap()))))
    plain = conv(doc(stage(nose() + tube(L=0.6) + tube(L=0.3, name="T", children=trap()))))
    big = conv(doc(stage(nose(R=0.06) + tube(L=0.6, R=0.06) + tube(L=0.3, R=0.06, children=trap()))))
    assert any(p.kind == "FinCan" for p in can.design.parts)
    with RasHost() as h:
        rc, rp, rb = (h.aero(r.xml, (0.3,), config=r.config)[0] for r in (can, plain, big))
    assert abs(rc["cp_in"] - rp["cp_in"]) < 0.5  # was 10 in forward when the can was stacked behind the tube
    assert rc["cn_alpha_0_4_per_rad"] == pytest.approx(rb["cn_alpha_0_4_per_rad"], rel=1e-3)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_two_fin_set_becomes_three_fins():
    """#24: RAS is linear in fin count for 3-4 fins and uses 0.875 x linear for 5-8. The finless baseline is
    CNa(3) - 3 (CNa(4) - CNa(3)); 2 OR fins -> 3 identical RAS fins (shape kept) add 3 fins' worth."""
    from .conftest import conv, doc, nose, stage, trap, tube
    from or2ras.oracles import RasHost
    rs = [conv(doc(stage(nose() + tube(children=trap(n=n)))), {"fin-count:Fins": "nearest"} if n == 2 else {})
          for n in (3, 4, 2, 6)]
    with RasHost() as h:
        a3, a4, a2, a6 = (h.aero(r.xml, (0.3,), config=r.config)[0]["cn_alpha_0_4_per_rad"] for r in rs)
    per = a4 - a3
    base = a3 - 3 * per
    assert a2 - base == pytest.approx(3 * per, rel=1e-3)
    assert a6 - base == pytest.approx(0.875 * 6 * per, rel=1e-3)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_blunt_fin_wave_rule_still_holds():
    """#25: subsonic cd_wave of Rounded / Square fins = 0.29 x n t s / Aref, the rule the fin-edge note quotes."""
    from .conftest import conv, doc, nose, stage, trap, tube
    from or2ras.oracles import RasHost
    r = conv(doc(stage(nose(R=0.025) + tube(R=0.025, children=trap(n=3, t=0.003, s=0.1, cs="rounded")))))
    with RasHost() as h:
        w = h.aero(r.xml, (0.3,), config=r.config)[0]["cd_wave"]
    assert w == pytest.approx(0.29 * 3 * 0.003 * 0.1 / (3.141592653589793 * 0.025 ** 2), rel=0.03)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_modified_barrowman_and_finless_sustainer():
    """#9: ModifiedBarrowman=True raises subsonic CNa a lot (why the converter writes False) and leaves M1.5 alone.
    #8: a finless sustainer with a finned Booster gives exactly the merged body's stack aero."""
    from .conftest import conv, doc, nose, stage, trap, tube
    from or2ras.oracles import RasHost
    x = doc(stage(nose() + tube(L=0.6)), stage(tube(L=0.4, children=trap()), name="B"))
    b, m = conv(x, {"stages": "boosters"}), conv(x, {"stages": "merge"})
    with RasHost() as h:
        rb, rm = (h.aero(r.xml, (0.3, 1.5), config=r.config) for r in (b, m))
        mb = h.aero(m.xml.replace("<ModifiedBarrowman>False<", "<ModifiedBarrowman>True<"), (0.3, 1.5))
    for u, v in zip(rb, rm):
        assert u["cn_alpha_0_4_per_rad"] == pytest.approx(v["cn_alpha_0_4_per_rad"], rel=1e-4)
        assert u["cp_in"] == pytest.approx(v["cp_in"], abs=0.01) and u["cd"] == pytest.approx(v["cd"], rel=1e-4)
    assert mb[0]["cn_alpha_0_4_per_rad"] > 1.3 * rm[0]["cn_alpha_0_4_per_rad"]
    assert mb[1]["cn_alpha_0_4_per_rad"] == pytest.approx(rm[1]["cn_alpha_0_4_per_rad"], rel=1e-4)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_tail_to_a_point_needs_a_nonzero_aft_diameter():
    """#30: RAS's CP jumps ~12 in aft for a BoatTail ending at exactly 0; the writer's 0.01 in matches 0.004 in."""
    from .conftest import conv, doc, nose, stage, trap, tube, transition
    from or2ras.oracles import RasHost
    r = conv(doc(stage(nose() + tube(L=0.8, children=trap(off=0.2)) + transition(0.2, 0.05, 0.0, name="Tail"))))
    with RasHost() as h:
        ok, zero, tiny = (h.aero(r.xml.replace("<RearDiameter>0.01<", f"<RearDiameter>{v}<").replace(
            "<BoattailRearDiameter>0.01<", f"<BoattailRearDiameter>{v}<"), (0.3,), config=r.config)[0]
            for v in ("0.01", "0", "0.004"))
    assert ok["cp_in"] == pytest.approx(tiny["cp_in"], abs=0.05)
    assert zero["cp_in"] > ok["cp_in"] + 5  # remove the clamp if RAS ever fixes this


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_square_fin_friction_fit_still_holds():
    """#31: Square cd_fin_frict = f(s/R) x n t s / Aref (scale-free at chord <= 2R), the fit the fin-edge note uses."""
    from .conftest import conv, doc, nose, stage, trap, tube
    from or2ras.convert import _Converter as C
    from or2ras.oracles import RasHost
    R, s, t = 0.02, 0.05, 0.003
    r = conv(doc(stage(nose(R=R) + tube(R=R, children=trap(n=3, cr=R, ct=R / 2, s=s, sw=R / 4, t=t)))))
    with RasHost() as h:
        a = h.aero(r.xml, (0.3,), config=r.config)[0]
    frontal = 3 * t * s / (3.141592653589793 * R ** 2)
    assert a["cd_fin_frict"] + a["cd_wave"] == pytest.approx(C.fin_edge_k("Square", s / R) * frontal, rel=0.03)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
@pytest.mark.parametrize("cr,lam,sr", [(0.3, 1.0, 4.0), (0.5, 0.3, 4.0), (0.15, 0.6, 1.5)])
def test_ras_long_chord_fin_drag_table_still_holds(cr, lam, sr):
    """#39: long root chords and taper cut RAS's blunt-fin drag (the old short-chord fit read up to 3x high)"""
    from .conftest import conv, doc, nose, stage, trap, tube
    from or2ras.convert import _Converter as C
    from or2ras.oracles import RasHost
    R, t = 0.025, 0.003
    s = sr * R
    r = conv(doc(stage(nose(R=R) + tube(R=R, L=1.2, children=trap(n=3, cr=cr, ct=lam * cr, s=s,
                                                                    sw=(1 - lam) * cr / 2, t=t)))))
    with RasHost() as h:
        a = h.aero(r.xml, (0.3,), config=r.config)[0]
    frontal = 3 * t * s / (3.141592653589793 * R ** 2)
    assert a["cd_fin_frict"] + a["cd_wave"] == pytest.approx(C.fin_edge_k("Square", sr, lam, cr) * frontal, rel=0.06)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_boattail_behind_fincan_starts_at_can_od():
    """#6: RAS ignores a BoatTail's own Diameter and starts it from the FinCan OD (same as ramp + wide tube)"""
    from .conftest import conv, doc, nose, stage, transition, trap, tube
    from or2ras.oracles import RasHost
    x = doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=trap())
                  + transition(L=0.08, R0=0.055, R1=0.04, name="Tail")))
    can, ramp = conv(x, {"step:Can": "fincan"}), conv(x, {"step:Can": "ramp"})
    head, sep, tail = can.xml.rpartition("<Diameter>4.330709")  # the last one is the BoatTail's own Diameter
    assert sep and "<BoatTail>" in head[-200:]
    odd = head + "<Diameter>2" + tail
    with RasHost() as h:
        a, b, c = (h.aero(z, (0.3,))[0] for z in (can.xml, ramp.xml, odd))
    assert a["cn_alpha_0_4_per_rad"] == pytest.approx(b["cn_alpha_0_4_per_rad"], rel=0.005)
    assert a["cp_in"] == pytest.approx(b["cp_in"], abs=0.1)
    assert (c["cn_alpha_0_4_per_rad"], c["cp_in"], c["cd"]) == pytest.approx(
        (a["cn_alpha_0_4_per_rad"], a["cp_in"], a["cd"]), rel=1e-6)  # BoatTail Diameter ignored


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_narrow_booster_needs_its_shoulder():
    """#42: without ShoulderLength RAS treats a narrower booster as the stage-above diameter; the converter's
    shoulder makes RAS use the narrow tube, adds no length and no step lift (OR within 0.3 in CP when available)"""
    from .conftest import conv, doc, nose, stage, trap, tube
    from or2ras.oracles import RasHost
    x = doc(stage(nose(L=0.3) + tube(L=0.6, children=trap(name="SF")), "Sus"),
            stage(tube(L=0.5, R=0.04, name="BT", children=trap(name="BF", s=0.08)), "Boost"))
    r = conv(x, {"stages": "boosters"})
    bare = r.xml.replace("<ShoulderLength>1</ShoulderLength>", "<ShoulderLength>0</ShoulderLength>")
    wide = bare.replace("<Diameter>3.149606", "<Diameter>3.937008")
    assert bare != r.xml and wide != bare
    with RasHost() as h:
        a, b, c = (h.aero(z, (0.3,), config="stack")[0] for z in (r.xml, bare, wide))
    assert (b["cp_in"], b["cd"]) == pytest.approx((c["cp_in"], c["cd"]))  # bare narrow == wide
    assert a["cd"] < b["cd"] - 0.01 and a["cn_alpha_0_4_per_rad"] < b["cn_alpha_0_4_per_rad"]
    if or_available():
        import tempfile
        from pathlib import Path
        f = Path(tempfile.mkdtemp()) / "narrow.ork"
        f.write_text(x, encoding="utf-8")
        o = or_probe(f, (0.3,))["aero"][0]
        assert a["cp_in"] == pytest.approx(o["cp_x"] / 0.0254, abs=0.3)
        assert a["cn_alpha_0_4_per_rad"] == pytest.approx(o["cna"], rel=0.03)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_step_ramp_pair_moves_cp_by_slender_body_lift():
    """#32: a neck written as two ramps moves RAS's CP aft by about c * dx / CNa (c = 2 (d1^2 - d0^2) / Dref^2);
    OpenRocket's CP equals the step-ignored one."""
    from .conftest import conv, doc, nose, stage, trap, tube
    from or2ras.oracles import RasHost
    x = doc(stage(nose(R=0.03) + tube(R=0.03, L=0.4) + tube(R=0.025, L=0.3, name="Mid") + tube(
        R=0.03, L=0.3, name="Aft", children=trap(s=0.06, cr=0.08, ct=0.04))))
    ramp, ign = conv(x, {"step:Mid": "ramp", "step:Aft": "ramp"}), conv(x, {"step:Mid": "ignore", "step:Aft": "ignore"})
    with RasHost() as h:
        a, b = (h.aero(r.xml, (0.3,), config=r.config)[0] for r in (ramp, ign))
    c = 2 * (0.025 ** 2 - 0.03 ** 2) / 0.03 ** 2
    assert a["cp_in"] - b["cp_in"] == pytest.approx(-c * 0.3 / 0.0254 / b["cn_alpha_0_4_per_rad"], rel=0.15)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_stack_locations_and_tail_nesting():
    """#34: a converted shoulder + trailing-tail stack equals its single-body twin (Locations right), and a BoatTail
    in front of a Booster adds no stack length (only its lift), unlike a tube."""
    import copy
    from .conftest import conv, doc, nose, stage, trap, tube, transition
    from or2ras.cdx1 import RasDesign, RasPart, write_string
    from or2ras.oracles import RasHost
    r = conv(doc(stage(nose() + tube(L=0.8, children=trap()), "S"),
                 stage(transition(L=0.05, R0=0.05, R1=0.065) + tube(L=0.5, R=0.065, children=trap(name="BF"))
                       + transition(L=0.06, R0=0.065, R1=0.05), "B")), {"booster-tail:B": "boattail-part"})
    n, t, b, bt = copy.deepcopy(r.design.parts)
    single = RasDesign([n, t, RasPart("Transition", b.shoulder_length, b.diameter, location=b.location,
                                      rear_diameter=b.diameter),
                        RasPart("BodyTube", b.length, b.diameter, location=b.location + b.shoulder_length, fin=b.fin),
                        bt], surface=r.design.surface)
    n2, t2 = (copy.deepcopy(p) for p in r.design.parts[:2])
    B = lambda loc: RasPart("Booster", 20, t2.diameter, location=loc, fin=copy.deepcopy(t2.fin))
    end = t2.location + t2.length
    plain = RasDesign([n2, t2, B(end)])
    tailed = RasDesign([n2, t2, RasPart("BoatTail", 3, t2.diameter, location=end, rear_diameter=t2.diameter * 0.9),
                        B(end)])
    tubed = RasDesign([n2, t2, RasPart("BodyTube", 3, t2.diameter, location=end), B(end + 3)])
    with RasHost() as h:
        a, s, p, tl, tb = (h.aero(x, (0.3,), config=c)[0] for x, c in (
            (r.xml, "stack"), (write_string(single), "sustainer"), (write_string(plain), "stack"),
            (write_string(tailed), "stack"), (write_string(tubed), "stack")))
    assert a["cp_in"] == pytest.approx(s["cp_in"], abs=0.02)
    assert a["cn_alpha_0_4_per_rad"] == pytest.approx(s["cn_alpha_0_4_per_rad"], rel=1e-3)
    assert abs(tl["cp_in"] - p["cp_in"]) < 0.2 < 1.0 < tb["cp_in"] - p["cp_in"]


def test_cli_survives_a_legacy_console_code_page(tmp_path):
    """names reach the terminal: a CJK name on a cp1252 console must not crash (all output goes to stderr,
    which Python writes with backslashreplace; stdout would raise UnicodeEncodeError)"""
    import os
    import subprocess
    import sys as _sys
    from pathlib import Path
    from .conftest import doc, nose, stage, trap, tube
    src = tmp_path / "Rakete-ü.ork"
    src.write_text(doc(stage(nose() + tube(L=0.8, name="A")
                             + tube(L=0.3, R=0.06, name="火箭 tube", children=trap()))), encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    p = subprocess.run([_sys.executable, "-m", "or2ras", str(src), "-y"], capture_output=True, env=env, timeout=120)
    assert p.returncode == 0, p.stderr.decode("cp1252", "replace")[-500:]
    assert src.with_suffix(".CDX1").is_file() and p.stdout == b""


@pytest.mark.skipif(not or_available(), reason="OpenRocket probe not available")
def test_or_ignores_fillets_and_barely_feels_cant(tmp_path):
    """backs the cant/fillet notes: OR's static aero is fillet-free and moves < 0.5 % with 5 deg cant"""
    from .conftest import doc, nose, stage, trap, tube
    rows = {}
    for tag, extra in (("plain", ""), ("cant", "<cant>5.0</cant>"), ("fillet", "<filletradius>0.02</filletradius>")):
        p = tmp_path / f"{tag}.ork"
        p.write_text(doc(stage(nose() + tube(L=0.8, children=trap(extra=extra)))), encoding="utf-8")
        rows[tag] = or_probe(p, (0.3,))["aero"][0]
    for k in ("cd", "cna", "cp_x"):
        assert rows["fillet"][k] == pytest.approx(rows["plain"][k], rel=1e-9)
        assert rows["cant"][k] == pytest.approx(rows["plain"][k], rel=5e-3)

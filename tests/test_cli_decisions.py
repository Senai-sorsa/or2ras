"""CLI, interactive decisions and the optional live OpenRocket/RASAero cross-check."""

import io

import pytest

from or2ras.cdx1 import read_string
from or2ras.cli import main
from or2ras.decisions import Choice, Decision, DecisionError, Resolver
from verify.oracles import OR_VERSION, or_available, or_probe, ras_available

from .conftest import EXAMPLES, FIX

BASIC = FIX / "basic.ork"


def _d():
    return Decision("x:y", "pick", "because", [Choice("a", "A"), Choice("b", "B")], "b")


@pytest.mark.parametrize("answers,expect,source", [([""], "b", "user"), (["1"], "a", "user"), (["a"], "a", "user"),
                                                   (["9", "zz", "2"], "b", "user"), (["²", "1"], "a", "user"),
                                                   (["9"] * 6, "b", "recommended")])
def test_interactive_prompt(answers, expect, source):
    """A real answer (Enter included) is the user's; giving up after bad answers takes the recommendation, so the
    log does not say "answered at the prompt" (audit M17). A superscript 2 is rejected instead of crashing int()."""
    it = iter(answers)
    r = Resolver("interactive", input_fn=lambda _: next(it), out=io.StringIO())
    assert r.ask(_d()) == expect and r.made[0].source == source


def test_input_closed_takes_recommended_for_the_rest():
    def eof(_):
        raise EOFError
    out = io.StringIO()
    r = Resolver("interactive", input_fn=eof, out=out)
    assert r.ask(_d()) == "b" and r.ask(_d()) == "b"
    assert out.getvalue().count("input closed") == 1  # asked once, then stops asking
    assert [d.source for d in r.made] == ["recommended", "recommended"]


def test_cli_ctrl_c_writes_nothing(tmp_path, monkeypatch, capsys):
    import or2ras.cli as cli
    def boom(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(cli, "convert_file", boom)
    out = tmp_path / "x.CDX1"
    assert cli.main([str(BASIC), "-o", str(out)]) == 130
    assert not out.exists() and not out.with_suffix(".report.md").exists()
    assert "aborted" in capsys.readouterr().err


def test_override():
    r = Resolver("recommended", {"x:y": "a", "nope": "z"})  # unknown ids are ignored
    assert r.ask(_d()) == "a" and r.made[0].source == "override"
    with pytest.raises(DecisionError):
        Resolver("recommended", {"x:y": "c"}).ask(_d())


def _nozzle_q():
    return Decision("nozzle:sustainer", "exit", "why", [Choice("unknown", "unknown, written as 0")], "unknown")


def test_number_question_validates_and_has_no_recommendation():
    out = io.StringIO()
    answers = iter(["abc", "-1", "inf", "2.5", "0.8"])
    r = Resolver(input_fn=lambda _: next(answers), out=out)
    assert r.ask_number(_nozzle_q(), 1.0) == pytest.approx(0.8)  # 2.5 is wider than the 1.0 in base
    d = r.made[0]
    assert d.chosen == "0.8" and d.choice("0.8").label == "0.8 in" and d.numeric
    assert out.getvalue().count("give a number above 0") == 4
    assert Resolver(input_fn=lambda _: "").ask_number(_nozzle_q(), 1.0) is None  # Enter = unknown
    assert Resolver("recommended").ask_number(_nozzle_q(), 1.0) is None


def test_number_question_overrides():
    assert Resolver("recommended", {"nozzle:sustainer": "1.2"}).ask_number(_nozzle_q(), 9) == pytest.approx(1.2)
    assert Resolver("recommended", {"nozzle:sustainer": "unknown"}).ask_number(_nozzle_q(), 9) is None
    with pytest.raises(DecisionError):
        Resolver("recommended", {"nozzle:sustainer": "0"}).ask_number(_nozzle_q(), 9)


def test_number_question_takes_the_files_value():
    def q():
        d = _nozzle_q()
        d.suggested = "0.75"  # OpenRocket 26.11's motor nozzle exit
        return d
    assert Resolver("recommended").ask_number(q(), 1.0) == pytest.approx(0.75)
    asked = []
    r = Resolver(input_fn=lambda t: asked.append(t) or "", out=io.StringIO())
    assert r.ask_number(q(), 1.0) == pytest.approx(0.75) and r.made[0].source == "recommended"
    assert "Enter = 0.75 in, from the file" in asked[0]
    assert Resolver(input_fn=lambda _: "unknown", out=io.StringIO()).ask_number(q(), 1.0) is None
    assert Resolver("recommended", {"nozzle:sustainer": "unknown"}).ask_number(q(), 9) is None
    assert Resolver(input_fn=lambda _: "0.6", out=io.StringIO()).ask_number(q(), 1.0) == pytest.approx(0.6)

def test_prompt_takes_a_custom_value():
    from or2ras.decisions import Custom

    def q():
        return Decision("fincan-shoulder:Can", "cone", "why", [Choice("ramp15", "15 deg"), Choice("ramp30", "30 deg")],
                        "ramp15", custom=Custom("Cone angle", "deg", 5.0, 45.0, "ramp", (10, 20), 0.1))
    out = io.StringIO()
    answers = iter(["ramp90", "ramp20"])  # out of range first: asked again
    r = Resolver(input_fn=lambda _: next(answers), out=out)
    assert r.ask(q()) == "ramp20" and r.made[0].choice("ramp20").label.startswith("20 deg cone (0.27 in)")
    assert "or type ramp<cone angle> for any 5-45 deg" in out.getvalue()
    assert "not a valid choice" in out.getvalue()
    # without a Custom the same text is rejected
    assert Resolver(input_fn=lambda _: "ramp20", out=io.StringIO()).ask(_d()) == "b"


def test_cli_writes_cdx1_and_log_only(tmp_path, capsys):
    out = tmp_path / "basic.CDX1"
    assert main([str(BASIC), "-o", str(out)]) == 0
    d = read_string(out.read_text(encoding="utf-8"))
    assert d.parts[0].kind == "NoseCone" and d.sustainer_nozzle == 0  # no terminal: the nozzle is left unknown
    assert sorted(x.name for x in tmp_path.iterdir()) == ["basic.CDX1", "basic.log"]
    assert "analyse in RASAero as: sustainer" in (tmp_path / "basic.log").read_text(encoding="utf-8")
    assert "wrote" in capsys.readouterr().err


def test_cli_always_asks_at_a_terminal(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: asked.append(prompt) or "")
    assert main([str(BASIC), "-o", str(tmp_path / "b.CDX1")]) == 0
    assert asked  # every multi-option decision reached the prompt; Enter took the recommendation


@pytest.mark.parametrize("ex", EXAMPLES, ids=[p.stem for p in EXAMPLES])
def test_cli_log_records_every_issue_choice_and_part(tmp_path, ex, monkeypatch):
    import or2ras.cli as cli
    monkeypatch.setattr(cli, "Resolver", lambda *_: Resolver("recommended", {"turbulence": "off"}))
    out = tmp_path / "o.CDX1"
    assert cli.main([str(ex), "-o", str(out)]) in (0, 1)
    log = (tmp_path / "o.log").read_text(encoding="utf-8")
    flat = " ".join(t for t in log.split() if t != "!!")  # drop the box border that starts each boxed line
    from or2ras.convert import convert_file
    res = convert_file(ex, Resolver("recommended", {"turbulence": "off"}))
    for i in res.issues.issues:  # every simplification / inaccuracy / drop, verbatim
        assert " ".join(i.message.split()) in flat, i.message
    for d in res.decisions:
        assert d.id in log and " ".join(d.why.split()) in flat  # each choice with its reason
        for c in d.choices:  # and every option not taken, so the log says what a re-run could pick (HANDOFF 5b.2)
            assert c.key == d.chosen or " ".join(f"or {c.key}: {c.label}".split()) in flat, (d.id, c.key)
    assert "turbulence: " in log and "NOT the recommended 'on'" in log and "or on: " in log  # and its alternative
    assert all(f"{ras} <- {src}" in log for ras, src in res.mapping)


def test_cli_refuses_overwrite_and_bad_args(tmp_path):
    out = tmp_path / "o.CDX1"
    out.write_text("keep")
    assert main([str(BASIC), "-o", str(out)]) == 2 and out.read_text() == "keep"
    assert main([str(BASIC), "-o", str(out), "--force"]) == 0
    assert main([str(tmp_path / "missing.ork")]) == 2


def test_cli_never_overwrites_its_input_or_writes_into_a_missing_folder(tmp_path):
    # -o pointing at the .ork itself must refuse even with --force, and a missing folder is caught before any question
    src = tmp_path / "r.ork"
    src.write_bytes(BASIC.read_bytes())
    assert main([str(src), "-o", str(src), "-f", "-y"]) == 2 and src.read_bytes() == BASIC.read_bytes()
    assert main([str(src), "-o", str(tmp_path / "nope" / "r.CDX1"), "-y"]) == 2
    assert sorted(x.name for x in tmp_path.iterdir()) == ["r.ork"]


def test_cli_log_never_overwrites_the_cdx1_or_the_input(tmp_path):
    """audit M3: -o x.log used to write the log over the new .CDX1 (exit 0), and an input named r.log was
    overwritten by its own log; both are refused before any question, even with --force; --no-log is fine"""
    src = tmp_path / "r.log"
    src.write_bytes(BASIC.read_bytes())
    assert main([str(src), "-y", "-f"]) == 2 and src.read_bytes() == BASIC.read_bytes()
    assert main([str(BASIC), "-o", str(tmp_path / "x.LOG"), "-y", "-f"]) == 2
    assert sorted(x.name for x in tmp_path.iterdir()) == ["r.log"]
    assert main([str(src), "-y", "--no-log"]) == 0 and src.read_bytes() == BASIC.read_bytes()
    # the window goes through write_outputs: the same clash is an OSError it reports, with nothing written
    from or2ras.cli import write_outputs
    from or2ras.convert import convert_file
    with pytest.raises(OSError, match="overwrite the .CDX1"):
        write_outputs(convert_file(BASIC, Resolver("recommended")), BASIC, tmp_path / "y.log")
    assert not (tmp_path / "y.log").exists()


def test_cli_unwritable_output_is_a_message(tmp_path, capsys):
    # a read-only (or locked) .CDX1 with --force: one line and exit 1, not a PermissionError traceback
    import os
    import stat

    out = tmp_path / "ro.CDX1"
    out.write_text("keep")
    os.chmod(out, stat.S_IREAD)
    try:
        assert main([str(BASIC), "-o", str(out), "-f", "-y"]) == 1
    finally:
        os.chmod(out, stat.S_IREAD | stat.S_IWRITE)
    assert out.read_text() == "keep"
    assert "or2ras: cannot write ro.CDX1: " in capsys.readouterr().err


def test_cli_is_one_way(tmp_path):
    cdx = tmp_path / "d.CDX1"
    cdx.write_text("<RASAeroDocument/>")
    assert main([str(cdx)]) == 2 and not (tmp_path / "d.ork").exists()


def test_cli_garbage_input(tmp_path):
    bad = tmp_path / "bad.ork"
    bad.write_bytes(b"not a rocket")
    assert main([str(bad), "-o", str(tmp_path / "b.CDX1")]) == 1


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_accepts_converted_basic():
    from or2ras.convert import convert_file
    from verify.oracles import RasHost
    res = convert_file(BASIC)
    with RasHost() as h:
        rows = h.aero(res.xml, (0.3, 0.6), config=res.config)
    assert all(r["cd"] > 0 and r["cn_alpha_0_4_per_rad"] > 0 for r in rows)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_lug_rule_still_holds():
    """Guards the probed lug rule the converter's drag note quotes (dCD = 5.75 (d/Dref)^2, length-free)."""
    import re
    from or2ras.convert import _Converter as Converter, convert_file
    from verify.oracles import RasHost
    res = convert_file(BASIC)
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
    from verify.oracles import RasHost
    res = convert_file(BASIC)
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
    from verify.oracles import RasHost
    done = 0
    with RasHost() as h:
        for p in EXAMPLES:
            res = convert_file(p)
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
    from verify.oracles import RasHost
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
    """#24: RAS is linear in fin count for 3-4 fins and uses (1 + k/2) / (1 + k) x linear for 5-8, k = r / (s + r):
    0.875 for these fins (s = 2r, audit M1). The finless baseline is
    CNa(3) - 3 (CNa(4) - CNa(3)); 2 OR fins -> 3 identical RAS fins (shape kept) add 3 fins' worth."""
    from .conftest import conv, doc, nose, stage, trap, tube
    from or2ras.fins import ras_count_factor
    from verify.oracles import RasHost
    rs = [conv(doc(stage(nose() + tube(children=trap(n=n)))), {"fin-count:Fins": "nearest"} if n == 2 else {})
          for n in (3, 4, 2, 6)]
    with RasHost() as h:
        a3, a4, a2, a6 = (h.aero(r.xml, (0.3,), config=r.config)[0]["cn_alpha_0_4_per_rad"] for r in rs)
    per = a4 - a3
    base = a3 - 3 * per
    assert a2 - base == pytest.approx(3 * per, rel=1e-3)
    assert a6 - base == pytest.approx(ras_count_factor(6, 0.1, 0.05) * 6 * per, rel=1e-3)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_blunt_fin_wave_rule_still_holds():
    """#25: subsonic cd_wave of Rounded / Square fins = 0.29 x n t s / Aref, the rule the fin-edge note quotes."""
    from .conftest import conv, doc, nose, stage, trap, tube
    from verify.oracles import RasHost
    r = conv(doc(stage(nose(R=0.025) + tube(R=0.025, children=trap(n=3, t=0.003, s=0.1, cs="rounded")))))
    with RasHost() as h:
        w = h.aero(r.xml, (0.3,), config=r.config)[0]["cd_wave"]
    assert w == pytest.approx(0.29 * 3 * 0.003 * 0.1 / (3.141592653589793 * 0.025 ** 2), rel=0.03)


@pytest.mark.skipif(not ras_available(), reason="RASAero host not available")
def test_ras_modified_barrowman_and_finless_sustainer():
    """#9: ModifiedBarrowman=True raises subsonic CNa a lot (so RAS and OpenRocket differ there) and leaves M1.5 alone.
    #8: a finless sustainer with a finned Booster gives exactly the merged body's stack aero."""
    from .conftest import conv, doc, nose, stage, trap, tube
    from verify.oracles import RasHost
    x = doc(stage(nose() + tube(L=0.6)), stage(tube(L=0.4, children=trap()), name="B"))
    off = {"modified-barrowman": "off"}  # standard Barrowman, so the replace below makes the only difference
    b, m = conv(x, {"stages": "boosters", **off}), conv(x, {"stages": "merge", **off})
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
    from verify.oracles import RasHost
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
    from verify.oracles import RasHost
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
    from verify.oracles import RasHost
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
    from verify.oracles import RasHost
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
    from verify.oracles import RasHost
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
    # OR 26.11's fin-body interference (NACA 1307) moves its finned CP ~0.6 in aft: the 0.3 in check is 24.12's
    if or_available() and OR_VERSION == "24.12":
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
    from verify.oracles import RasHost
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
    from verify.oracles import RasHost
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
    p = subprocess.run([_sys.executable, "-m", "or2ras.type", str(src)], input=b"", capture_output=True, env=env, timeout=120)
    assert p.returncode == 0, p.stderr.decode("cp1252", "replace")[-500:]
    assert src.with_suffix(".CDX1").is_file() and p.stdout == b""


@pytest.mark.parametrize("name", ["Two stage high power rocket", "Pods--powered with recovery deployment"])
def test_output_does_not_depend_on_hash_seed(tmp_path, name):
    """set / dict ordering must not leak into the files: same .ork under two PYTHONHASHSEEDs, byte-identical output"""
    import os
    import subprocess
    import sys as _sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    src = root / "tests" / "fixtures" / "or_examples" / f"{name}.ork"
    out = []
    for seed in ("1", "987654"):
        d = tmp_path / seed
        d.mkdir()
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": str(root)}
        p = subprocess.run([_sys.executable, "-m", "or2ras.type", str(src), "-o", str(d), "-y"], capture_output=True,
                           env=env, timeout=120)
        assert p.returncode == 0, p.stderr[-500:]
        out.append([(f.name, f.read_bytes()) for f in sorted(d.iterdir())])
    assert out[0] == out[1] and len(out[0]) == 2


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


def test_ras_host_times_out_instead_of_hanging():
    """audit H11: a host that never answers raises after the timeout (plain python stands in: it reads stdin to EOF)"""
    import sys
    import time

    from verify.oracles import OracleError, RasHost

    t = time.monotonic()
    with pytest.raises(OracleError, match="no answer in 1 s"):
        with RasHost(sys.executable, timeout=1.0) as h:
            h.aero("<x/>", [0.3])
    assert time.monotonic() - t < 15


def test_all_takes_the_recommendation_for_the_rest():
    """'all' at a prompt stops asking: this and every later choice take the recommendation (user 12-01)."""
    asked = []
    r = Resolver("interactive", input_fn=lambda q: asked.append(q) or "all", out=io.StringIO())
    d1 = Decision("x:1", "pick", "because", [Choice("p", "P"), Choice("q", "Q")], "q")
    d2 = Decision("x:2", "pick", "because", [Choice("p", "P"), Choice("q", "Q")], "p")
    assert r.ask(d1) == "q" and r.ask(d2) == "p" and len(asked) == 1
    assert [d.source for d in r.made] == ["recommended", "recommended"]
    # a choice whose key is "all" is still that choice
    keyed = Resolver("interactive", input_fn=lambda _: "all", out=io.StringIO())
    assert keyed.ask(Decision("x:3", "t", "w", [Choice("all", "All"), Choice("one", "One")], "one")) == "all"


def test_cli_yes_no_log_and_output_folder(tmp_path, monkeypatch):
    """-y asks nothing, --no-log writes only the .CDX1, -o <folder> keeps the input's name (user 12-01)."""
    monkeypatch.setattr("builtins.input", lambda *_: pytest.fail("-y must not ask"))
    assert main([str(BASIC), "-o", str(tmp_path), "-y", "--no-log"]) in (0, 1)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["basic.CDX1"]
    # a folder that does not exist fails before any question, not after
    assert main([str(BASIC), "-o", str(tmp_path / "nope" / "x.CDX1")]) == 2


@pytest.mark.parametrize("name", ["r.CDX1", "r.cdx1"])
def test_cli_refuses_a_cdx1_input(tmp_path, capsys, name):
    """HANDOFF 5b.3: a RASAero file given as the input exits 2, says why, and writes nothing (case-insensitive)."""
    src = tmp_path / name
    src.write_bytes(b"<RASAeroDocument/>")
    assert main([str(src), "-o", str(tmp_path / "out"), "-y", "-f"]) == 2
    assert "converts OpenRocket .ork -> RASAero .CDX1 only" in capsys.readouterr().err
    assert [p.name for p in tmp_path.iterdir()] == [name] and src.read_bytes() == b"<RASAeroDocument/>"


def test_cli_xml_escapes_the_input_name(tmp_path):
    """the .ork's file name goes into the CDX1's Comments: '&' and quotes (legal in Windows names) stay well-formed"""
    import shutil
    import xml.etree.ElementTree as ET
    src = tmp_path / "R&D 's' #1.ork"
    shutil.copy(BASIC, src)
    assert main([str(src), "-y"]) == 0
    out = src.with_suffix(".CDX1")
    assert "R&D 's' #1.ork" in ET.parse(out).findtext(".//Comments")
    assert read_string(out.read_text(encoding="utf-8")).comments == ET.parse(out).findtext(".//Comments")

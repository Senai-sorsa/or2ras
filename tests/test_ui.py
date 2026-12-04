"""The window (or2ras.ui): drawings, the step-by-step session and the wizard, all without showing anything.

The session must give exactly the command line's conversion when every answer is the recommended one; that is
what makes the window a front end and not a second converter. The wizard test drives the real Tk window at alpha 0
and saves into tmp_path; it is skipped where Tk cannot start (no display).
"""

from __future__ import annotations

import pytest

from or2ras import cli
from or2ras.convert import convert_file
from or2ras.decisions import Resolver
from or2ras.issues import IssueLog
from or2ras.ui.app.session import Session
from or2ras.ui.app.wizard import changed_parts, decision_target, or_comps, target_parts
from or2ras.ui.orview import or_scene
from or2ras.ui.rasview import fin_dialog_scene, fin_fields, nose_dialog_scene, part_fields, ras_scene

from .conftest import EXAMPLES

IDS = [p.stem for p in EXAMPLES]


def _recommended(path):
    return convert_file(path, Resolver("recommended", {}), IssueLog(echo=False))


def _example(word: str):
    hit = next((p for p in EXAMPLES if word.lower() in p.stem.lower()), None)
    if hit is None:
        pytest.skip(f"OpenRocket example '{word}' not found (set OR2RAS_EXAMPLES)")
    return hit


@pytest.mark.parametrize("path", EXAMPLES, ids=IDS)
def test_drawings_have_content(path):
    """Both side views and every part dialog draw something with a finite extent."""
    s = Session(path)
    sc = or_scene(s.rocket)
    assert sc.items and sc.bounds()[2] > sc.bounds()[0]
    design = _recommended(path).design
    assert len(ras_scene(design).items) >= len(design.parts)
    for p in design.parts:
        assert part_fields(p)[0] == ("Part", p.kind)
        if p.fin is not None:
            assert len(fin_fields(p)) == 9 and fin_dialog_scene(p).items
        if p.kind == "NoseCone":
            assert nose_dialog_scene(p).items


@pytest.mark.parametrize("word,n", [("clustered motors", 4), ("base drag hack", 0)])
def test_or_view_motors_like_openrocket(word, n):
    """OpenRocket draws the default config's motors, one per tube of a cluster (Clustered motors: 4-ring), and
    none when no config is marked default (Base drag hack); checked pixel for pixel by tools/orfigure/compare.py."""
    from or2ras.ui.orview.side import MOTOR_FILL

    s = Session(_example(word))
    motors = [it for it in or_scene(s.rocket).items if getattr(it, "fill", None) == MOTOR_FILL]
    assert len(motors) == n
    assert len({round(min(y for _, y in m.pts), 6) for m in motors}) == min(n, 2)  # a 4-ring shows 2 rows side on


@pytest.mark.parametrize("path", EXAMPLES, ids=IDS)
def test_session_recommended_matches_command_line(path):
    """Answering every question with its recommendation gives the command line's file, byte for byte."""
    s = Session(path)
    asked = 0
    while (p := s.next()) is not None:
        d = p.decision
        assert d.id not in s.answers, "a question was asked twice"
        s.answer(d.id, d.recommended)
        asked += 1
        assert asked < 60
    assert s.result is not None and s.result.xml == _recommended(path).xml
    # every question goes through the window, so the log says the user answered it
    assert {d.source for d in s.result.decisions if d.asked or d.numeric} <= {"user"}


def test_session_back_and_preview():
    s = Session(_example("two stage"))
    first = s.next()
    d = first.decision
    assert len(d.choices) > 1
    s.answer(d.id, d.recommended)
    second = s.next()
    assert second.decision.id != d.id
    assert s.back() == (d.id, d.recommended)
    assert s.next().decision.id == d.id and s.back() is None
    # a preview of each option is a full conversion (or a reason why not), and leaves the answers alone
    for c in d.choices:
        res = s.preview(d.id, c.key)
        assert isinstance(res, str) or res.design.parts
    assert s.answers == {}


def test_number_question_is_numeric():
    """Nozzle exits are typed-in numbers with an upper limit, not pick-one questions."""
    s = Session(_example("simple model"))
    while (p := s.next()) is not None and not p.decision.id.startswith("nozzle"):
        s.answer(p.decision.id, p.decision.recommended)
    assert p is not None and p.decision.numeric and p.limit and p.limit > 0


def test_decision_target():
    assert decision_target("surface") == ("", 1)
    assert decision_target("fin-count:Fins#2") == ("Fins", 2)
    # a '#' inside the component's own name is not the counter (steps.common._Ids appends '#n' with no space)
    assert decision_target("fin-combine:Fin Set #2") == ("Fin Set #2", 1)


@pytest.mark.parametrize("word, did, kinds", [
    ("simulation extensions", "fin-airfoil:CONTROL", ["BodyTube"]),
    ("pods--powered", "fin-combine:main Strake Trapezoidal Fin Set #2", ["BodyTube"]),
    ("pods--powered", "booster-tail:Booster", ["Booster", "BoatTail"]),
    # a whole stage and a base name no component: the lower stage, and the part each nozzle sits in
    ("two stage high", "stages", ["Booster"]),
    ("two stage high", "nozzle:sustainer", ["BodyTube"]),
    ("two stage high", "nozzle:booster1", ["Booster"]),
])
def test_target_parts(word, did, kinds):
    """The blue parts are the ones the question is about: fins map to their tube, at the tube's position."""
    path = _example(word)
    res = _recommended(path)
    assert did in [d.id for d in res.decisions]
    hit = sorted(target_parts(Session(path).rocket, res.design.parts, did))
    assert [res.design.parts[i].kind for i in hit] == kinds
    if did.startswith("fin"):
        assert any(res.design.parts[i].fin for i in hit)


def test_highlight_dropped_and_stage():
    """A dropped part shows where it was (the part ahead of it); a stage choice gets OR components by position."""
    did = "cd-override:Base-Drag Hack Transition"
    path = _example("base drag hack")
    res = convert_file(path, Resolver("recommended", {did: "drop"}), IssueLog(echo=False))
    hit = target_parts(Session(path).rocket, res.design.parts, did)
    assert [res.design.parts[i].kind for i in hit] == ["BodyTube"]
    path = _example("two stage high")
    rocket, parts = Session(path).rocket, _recommended(path).design.parts
    comps = or_comps(rocket, parts, target_parts(rocket, parts, "stages"))
    assert comps and all(c not in comps for c in rocket.stages[0].body)
    assert any(getattr(it, "width", 1) == 2 for it in or_scene(rocket, "", comps).items)


def test_write_outputs(tmp_path):
    path = _example("simple model")
    res = _recommended(path)
    msg = cli.write_outputs(res, path, tmp_path / "out.CDX1")
    assert (tmp_path / "out.CDX1").read_text(encoding="utf-8") == res.xml
    assert (tmp_path / "out.log").stat().st_size > 0
    assert msg.startswith("or2ras: wrote") and "0 errors" in msg


def test_wizard_walks_to_save(tk_root, tmp_path):
    """Overview -> every choice (recommended) -> ready -> compare -> save, in the real window, off screen."""
    from or2ras.ui.app.wizard import App

    path = _example("two stage")
    app = App(tk_root, path)
    assert app.page == "overview"
    app.on_next()
    seen = 0
    while app.page == "choice":
        d = app.pending.decision
        if not d.numeric:
            for c in d.choices:  # every option's preview draws without error
                app.choice_var.set(c.key)
                app.update_preview()
            app.choice_var.set(d.recommended)
        app.on_next()
        seen += 1
        assert seen < 60
    assert app.page == "ready" and seen == app.session.asked()
    app.show_compare()
    assert app.page == "compare"
    # user 12-03: every warning and note in its own box, worst first; a warning box is yellow
    levels = [lv for lv, _ in app.issue_boxes]
    order = {"error": 0, "major": 1, "warn": 2, "info": 3}
    assert levels == sorted(levels, key=order.get) and len(levels) == len(app.final.issues.issues)
    warn = [lab for lv, lab in app.issue_boxes if lv == "warn"]
    assert any("nozzle exit diameter unknown" in lab.cget("text") for lab in warn)
    assert warn[0].cget("bg") == "#fff4c2"
    # saving over the .ork itself is refused
    app.save(path)
    assert "overwrite" in app.saved_var.get()
    out = tmp_path / "two.CDX1"
    app.save(out)
    assert out.read_text(encoding="utf-8") == _recommended(path).xml
    assert out.with_suffix(".log").exists()
    # Back from compare returns to the answers, and Back again un-answers the last question
    app.on_back()
    assert app.page == "ready"
    app.on_back()
    assert app.page == "choice"



@pytest.mark.parametrize("w,h", [(1100, 230), (420, 600), (300, 120)])
@pytest.mark.parametrize("word", ["two stage", "dual parachute"])
def test_drawings_keep_equal_axes_and_fit(word, w, h):
    """Both drawings use one scale for x and y (a 4 in tube is drawn 4 in wide, never stretched to fill the box),
    and every line stays inside the box, in a wide, a tall and a small window."""
    from or2ras.ui.draw.scene import Line, Poly

    res = _recommended(_example(word))
    for sc in (or_scene(res.rocket), ras_scene(res.design)):
        s, px, _ = sc.transform(w, h)
        (x0, y0), (x1, y1) = px(0.0, 0.0), px(1.0, 1.0)
        assert x1 - x0 == pytest.approx(y0 - y1) == pytest.approx(s)
        pts = [q for it in sc.render(w, h) if isinstance(it, (Line, Poly)) for q in it.pts]
        assert pts and all(-1 <= x <= w + 1 and -1 <= y <= h + 1 for x, y in pts)

@pytest.mark.parametrize("n,rows", [(3, [1.0, -0.5]), (4, [1.0, -1.0])])
def test_ras_fins_projected_like_ras(n, rows):
    """RASAero guide Figs. 20 / 110: 3 fins = a full fin above and a half-height one below; 4 fins = full both ways."""
    import dataclasses

    from or2ras.ui.draw.scene import Scene
    from or2ras.ui.rasview.rocket import _draw_fins

    p = next(p for p in _recommended(_example("simple model")).design.parts if p.fin is not None)
    p = dataclasses.replace(p, fin=dataclasses.replace(p.fin, count=n))
    sc = Scene()
    _draw_fins(sc, p, 10.0, "#000", 1)
    tip = p.diameter / 2 + p.fin.span
    assert sorted(max(it.pts, key=lambda q: abs(q[1]))[1] / tip for it in sc.items) == pytest.approx(sorted(rows))


def test_wizard_recommended_for_the_rest(tk_root, tmp_path):
    """'Use recommended for the rest' after one answer: ready page lists every choice, log checkbox off -> no .log."""
    from or2ras.ui.app.wizard import App

    path = _example("two stage")
    app = App(tk_root, path)
    app.on_next()
    assert app.page == "choice"
    app.on_next()  # answer the first question (its recommendation, since nothing was changed)
    app.on_rest()
    assert app.page == "ready" and app.session.asked() == 1
    assert app.final.xml == _recommended(path).xml
    assert sum(d.source == "user" for d in app.final.decisions) == 1
    app.show_compare()
    app.log_var.set(False)
    out = tmp_path / "rest.CDX1"
    app.save(out)
    assert out.exists() and not out.with_suffix(".log").exists()


def test_wizard_open_refuses_unreadable_files(tk_root, tmp_path):
    """A file that is not an OpenRocket design leaves the window on the start page with the reason (no traceback,
    no session); a good file opened afterwards still works, and a bad one after it drops the old session."""
    from or2ras.ui.app.wizard import App

    app = App(tk_root)
    assert app.page == "start"
    (tmp_path / "bad.ork").write_text("hello world")
    (tmp_path / "x.CDX1").write_text("<RASAeroDocument/>")
    app.open(tmp_path / "bad.ork")
    assert app.page == "start" and app.session is None
    assert app.status.get().startswith("Cannot read bad.ork: ") and "not valid OpenRocket XML" in app.status.get()
    app.open(tmp_path / "x.CDX1")
    assert app.page == "start" and "converts OpenRocket .ork -> RASAero .CDX1 only" in app.status.get()
    app.open(tmp_path / "missing.ork")  # gone between picking and opening: an OSError, also shown
    assert app.page == "start" and app.status.get().startswith("Cannot read missing.ork: ")
    app.open(_example("simple model"))
    assert app.page == "overview" and app.session is not None
    app.open(tmp_path / "bad.ork")
    assert app.page == "start" and app.session is None


def test_wizard_options_pictures_and_custom_cone(tk_root, tmp_path):
    """user 12-02: every option is shown as a cut-out of what it changes, a click picks it, and the fin can's
    shoulder takes any angle (or the cone length it gives) from a dropdown, with the pictures following it."""
    import math

    import tkinter as tk

    from or2ras.ui.app.wizard import App
    from or2ras.ui.rasview import changed_box, zoom

    from .conftest import IN, doc, nose, stage, trap, tube

    path = tmp_path / "can.ork"
    path.write_text(doc(stage(nose() + tube(L=0.8, name="A") + tube(L=0.3, R=0.055, name="Can", children=trap()))),
                    encoding="utf-8")
    app = App(tk_root, path)
    app.on_next()
    seen = 0
    while app.pending.decision.id != "step:Can":
        app.on_next()
        seen += 1
        assert seen < 20
    d = app.pending.decision
    frames = app.options_box.winfo_children()
    assert len(frames) == len(d.choices) and all(isinstance(f, tk.Frame) for f in frames)
    blue = [f for f in frames if f.cget("highlightbackground") == "#0000ff"]
    assert len(blue) == 1  # the selected one
    app._pick("fincan")
    assert app.choice_var.get() == "fincan"
    assert app.options_box.winfo_children()[[c.key for c in d.choices].index("fincan")].cget(
        "highlightbackground") == "#0000ff"
    app.on_next()
    d = app.pending.decision
    assert d.id == "fincan-shoulder:Can" and d.custom is not None
    rise = (0.11 - 0.10) / 2 / IN
    # a typed angle: the cone length and the pictures follow
    app.custom_var.set("22.5")
    app.choice_var.set("#custom")
    app.update_preview()
    assert float(app.length_var.get()) == pytest.approx(rise / math.tan(math.radians(22.5)), rel=1e-3)
    assert len(app.options_box.winfo_children()) == len(d.choices) + 1  # the custom one gets its own picture
    # a typed length gives the angle
    app.length_var.set(f"{rise / math.tan(math.radians(40)):.6f}")
    app.length_typed()  # what <Return> in the length box runs
    assert app._chosen_key() == "ramp40"
    # out of range is refused with a message, nothing is answered
    app.custom_var.set("80")
    assert app._chosen_key() is None and "5 to 45 deg" in app.status.get()
    app.custom_var.set("30   (0.0679 in long)")  # a preset as the dropdown shows it
    assert app._chosen_key() == "ramp30"
    app.custom_var.set("22.5")
    app.on_next()
    assert app.session.answers["fincan-shoulder:Can"] == "ramp22.5"
    # Back keeps the typed value
    app.on_back()
    assert app.choice_var.get() == "#custom" and app.custom_var.get() == "22.5"
    # the cut-out: only the changed parts (padded), not the whole rocket
    res = app._preview("ramp22.5")
    sc = ras_scene(res.design, {len(res.design.parts) - 1})
    box = changed_box(sc)
    whole = sc.bounds()
    assert zoom(sc, box).bounds()[2] - zoom(sc, box).bounds()[0] < whole[2] - whole[0]
    # the FinCan's shoulder is drawn (a cone in front of the sleeve, as RAS draws it, G18), so the pictures of
    # 15 and 30 deg differ, and only at the can's front
    from or2ras.ui.rasview import diff_box
    fc = res.design.parts[-1]
    scenes = [ras_scene(app._preview(k).design) for k in ("ramp15", "ramp30")]
    x0, y0, x1, y1 = diff_box(scenes)
    assert x0 == pytest.approx(fc.location - rise / math.tan(math.radians(15)), abs=1e-3)
    assert x1 == pytest.approx(fc.location, abs=1e-3) and y1 == pytest.approx(fc.diameter / 2, abs=1e-3)
    assert y0 == pytest.approx(fc.inside_diameter / 2, abs=1e-3)


def test_wizard_fin_shape_takes_a_typed_tip_chord(tk_root, tmp_path):
    """user 12-02: a freeform fin's trapezoid is the best fit or any typed tip chord, from the dropdown; the typed
    one gets its own fin picture and is what the session answers."""
    from or2ras.ui.app.wizard import App

    from .conftest import doc, freeform, nose, stage, tube

    path = tmp_path / "ff.ork"
    pts = [(0, 0), (0.05, 0.08), (0.12, 0.1), (0.15, 0.02), (0.2, 0)]
    path.write_text(doc(stage(nose() + tube(children=freeform(pts)))), encoding="utf-8")
    app = App(tk_root, path)
    app.on_next()
    seen = 0
    while app.pending.decision.id != "fin-shape:FF":
        app.on_next()
        seen += 1
        assert seen < 20
    d = app.pending.decision
    assert [c.key for c in d.choices] == ["fit"] and d.custom.prefix == "tip"
    assert len(app.options_box.winfo_children()) == 0  # one option alone: nothing to compare, no picture row
    app.custom_var.set("1.5")
    app.choice_var.set("#custom")
    app.update_preview()
    assert app._chosen_key() == "tip1.5"
    assert len(app.options_box.winfo_children()) == 2  # the typed tip gets its own picture
    app.custom_var.set("999")
    assert app._chosen_key() is None  # above 2x root: refused
    app.custom_var.set("1.5")
    app.on_next()
    assert app.session.answers["fin-shape:FF"] == "tip1.5"


def test_wizard_step_takes_a_typed_ramp_angle(tk_root, tmp_path):
    """user 12-02 dropdowns: the step question also takes a typed ramp angle (or the length it gives), the ramp
    gets its own picture and the typed key is what the session answers."""
    import math

    from or2ras.ui.app.wizard import App

    from .conftest import IN, doc, nose, stage, trap, tube

    path = tmp_path / "step.ork"
    path.write_text(doc(stage(nose() + tube(L=0.6, name="A") + tube(L=0.5, R=0.04, name="B", children=trap()))),
                    encoding="utf-8")
    app = App(tk_root, path)
    app.on_next()
    seen = 0
    while app.pending.decision.id != "step:B":
        app.on_next()
        seen += 1
        assert seen < 20
    d = app.pending.decision
    assert [c.key for c in d.choices] == ["ramp", "ignore"] and d.custom.prefix == "ramp"
    rise = 0.01 / IN
    app.custom_var.set("30")
    app.choice_var.set("#custom")
    app.update_preview()
    assert float(app.length_var.get()) == pytest.approx(rise / math.tan(math.radians(30)), rel=1e-3)
    assert len(app.options_box.winfo_children()) == len(d.choices) + 1
    app.custom_var.set("60")
    assert app._chosen_key() is None  # above 45 deg: refused
    app.custom_var.set("30")
    app.on_next()
    assert app.session.answers["step:B"] == "ramp30"


def test_wizard_ramp_length_shows_the_held_ramp(tk_root, tmp_path):
    """12-03: on a short tube the window showed ramp5 as a 4.50 in cone; the converter writes 2.95 in (half the
    tube), so the dropdown and the length box now say 2.95."""
    from or2ras.ui.app.wizard import App

    from .conftest import doc, nose, stage, trap, tube

    path = tmp_path / "short.ork"
    path.write_text(doc(stage(nose() + tube(L=0.6, name="A") + tube(L=0.15, R=0.04, name="B", children=trap()))),
                    encoding="utf-8")
    app = App(tk_root, path)
    app.on_next()
    seen = 0
    while app.pending.decision.id != "step:B":
        app.on_next()
        seen += 1
        assert seen < 20
    assert "5   (2.95 in long)" in app.custom_box.cget("values")
    assert "20   (1.08 in long)" in app.custom_box.cget("values")  # under the cap: rise / tan(20)
    app.custom_var.set("5")
    app.choice_var.set("#custom")
    app.update_preview()
    assert app.length_var.get() == "2.953"


def test_changed_parts_marks_only_what_an_option_changes():
    """Blue in the preview = the parts that differ between the options; the source label alone is no change."""
    import dataclasses

    parts = _recommended(EXAMPLES[0]).design.parts
    assert changed_parts(parts, [parts]) == set()
    assert changed_parts(parts, [[dataclasses.replace(p, source="x") for p in parts]]) == set()
    other = list(parts)
    other[0] = dataclasses.replace(parts[0], length=parts[0].length + 1.0)
    assert changed_parts(parts, [other]) == {0}

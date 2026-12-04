"""Version 2 window (or2ras.ui2): the extras work, and none of them changes what is saved."""

from __future__ import annotations

import math

import pytest

from or2ras.ui2.app import UNITS, convert_rows, num, rocket_dims, round_up

from .test_ui import _example, _recommended


def test_convert_rows():
    rows = [("Number of Fins", "3"), ("Span (in)", "2"), ("Rail Guide", "dia 0.25, height 0.5"),
            ("Launch Shoe", "area 1 sq in"), ("Airfoil", "Hexagonal")]
    assert convert_rows(rows, "in", 1.0) is rows
    assert convert_rows(rows, "mm", UNITS["mm"]) == [
        ("Number of Fins", "3"), ("Span (mm)", "50.8"), ("Rail Guide (mm)", "dia 6.35, height 12.7"),
        ("Launch Shoe", "area 645.2 sq mm"), ("Airfoil", "Hexagonal")]


@pytest.mark.parametrize("x,sig,want", [(2052.3, 3, "2050"), (80.8, 3, "80.8"), (102, 3, "102"), (25400, 4, "25400"),
                                        (1e-5, 3, "0.00001"), (0.5, 4, "0.5")])
def test_num_never_writes_an_exponent(x, sig, want):
    """12-02 v2 shot: a 2 m rocket in mm read "Length 2.05e+03 mm"; same sig figs, no exponent"""
    assert num(x, sig) == want


@pytest.mark.parametrize("x,want", [(177.8, 200), (0.1778, 0.2), (2, 2), (0.583, 1), (12.1, 20), (3, 5)])
def test_round_up(x, want):
    assert round_up(x) == pytest.approx(want)


def test_rocket_dims_agree():
    """OpenRocket and the converted design have the same length and diameter (geometry is kept)."""
    from or2ras.ui.app.session import Session

    path = _example("simple model")
    dims = {w: (a, b) for w, a, b in rocket_dims(Session(path).rocket, _recommended(path).design)}
    for w in ("Length", "Max body diameter"):
        assert dims[w][0] == pytest.approx(dims[w][1], rel=1e-3), w
    assert dims["Fin sets"][0] == dims["Fin sets"][1] >= 1


def test_v2_walks_to_save_in_mm(tk_root, tmp_path, monkeypatch):
    """Whole wizard in mm with every extra used: the saved file is still the command line's, byte for byte."""
    from or2ras.ui2.app import App2

    path = _example("simple model")
    app = App2(tk_root, path)
    app.set_unit("mm")
    app.on_next()
    seen = 0
    while app.page == "choice":
        d = app.pending.decision
        assert app.status.get().startswith("Choice ") and " of about " not in app.status.get()
        if d.numeric:  # typed in mm, answered in inches (the .CDX1 unit)
            half = app.pending.limit / 2
            u, k = app.unit  # mm or cm: the unit alternates per question
            app.number_var.set(f"{half * k:.12g}")
            app.choice_var.set("#number")
            assert float(app._chosen_key()) == pytest.approx(half, rel=1e-5)
            app.number_var.set(f"{app.pending.limit * k * 1.01:g}")  # over the limit, said in that unit
            assert app._chosen_key() is None and f" {u}," in app.status.get()
        app.set_unit("cm" if seen % 2 else "mm")  # switching unit mid-question keeps the selection
        app.choice_var.set(d.recommended)
        app.on_next()
        seen += 1
        assert seen < 60
    assert app.page == "ready"
    app.show_compare()
    app.set_unit("m")
    assert app.page == "compare"
    out = tmp_path / "s.CDX1"
    app.save(out)
    assert out.read_text(encoding="utf-8") == _recommended(path).xml
    assert app.saved_path == out and app.folder_btn.instate(["!disabled"])
    app.save_picture(tmp_path / "s.png")
    assert (tmp_path / "s.png").stat().st_size > 0
    # a picture name PIL has no format for is a message, not a traceback
    app.save_picture(tmp_path / "s.foo")
    assert app.saved_var.get().startswith("Could not write the picture: ") and not (tmp_path / "s.foo").exists()
    # Open folder goes to the file picked in the dialog, even in a folder named like the message's " and " / " ("
    import or2ras.ui.app.wizard as wz

    picked = tmp_path / "Tom and Jerry (v2)" / "t.CDX1"
    picked.parent.mkdir()
    for log in (True, False):
        monkeypatch.setattr(wz.filedialog, "asksaveasfilename", lambda **k: str(picked))
        app.log_var.set(log)
        app.save()
        assert app.saved_path == picked and picked.exists()


@pytest.mark.parametrize("unit, k, width", [("mm", 25.4, 470), ("m", 0.0254, 470), ('"', 1.0, 1150), ("mm", 25.4, 1150)])
def test_grid_labels_never_overlap(unit, k, width):
    """12-03 v2 shots: a 2 m rocket in mm on the small choice preview wrote '200mm400mm600mm...'."""
    from or2ras.ui.draw.scene import Grid, Scene, Text, nice_step

    step = round_up(nice_step(80.8) * k) / k
    sc = Scene(grid=Grid(step=step, unit=unit, per_in=k), extent=(0, -2, 80.8, 2))
    top = sorted((t for t in sc.render(width, 360) if isinstance(t, Text) and t.anchor == "n" and t.y == 2),
                 key=lambda t: t.x)
    assert len(top) >= 3
    # ~7 px a character at bold 8: neighbours' half-widths fit between their centres
    assert all(b.x - a.x >= 3.5 * (len(a.text) + len(b.text)) for a, b in zip(top, top[1:]))
    assert all(t.x + 3.5 * len(t.text) <= width for t in top)  # none cut at the right edge
    if unit == '"':  # inch labels still on every line, as before
        assert len(top) >= math.floor(80.8 / step) - 1


def test_tiny_canvas_still_draws_quickly():
    """12-03: a canvas no bigger than its 60 px of margins (to_canvas floors at 50 px) took the 1e-9 scale floor,
    so _grid walked ~1e11 lines and the window froze."""
    from or2ras.ui.draw.scene import Grid, Scene

    for w, h in ((500, 50), (500, 60), (50, 300), (50, 50)):
        out = Scene(grid=Grid(step=4.0), extent=(0, -2, 80.8, 2)).render(w, h)
        assert 0 < len(out) < 5000, (w, h)


def test_grid_left_labels_not_cut_at_the_bottom():
    """12-03 label scan: AIRMAIL's choice preview (351 px high) drew '-56"' at y 343-357, half off the canvas."""
    from or2ras.ui.draw.scene import Grid, Scene, Text

    seen = 0
    for h in range(300, 400):
        out = Scene(grid=Grid(step=4.0), extent=(0, -30, 80.8, 30)).render(560, h)
        left = [t for t in out if isinstance(t, Text) and t.anchor == "w" and t.x == 2]
        assert left and all(t.y + 7 <= h for t in left), h
        seen += len(left)
    assert seen > 100 * 3  # the labels are still there
    # a 115 px option picture (Tube fin rocket): rows 0.5" apart were closer than a label is high
    for h in (115, 200):
        out = Scene(grid=Grid(step=0.5), extent=(0, -3, 20, 3)).render(222, h)
        ys = sorted(t.y for t in out if isinstance(t, Text) and t.anchor == "w" and t.x == 2)
        assert ys and all(b - a >= 14 - 1e-6 for a, b in zip(ys, ys[1:])), h

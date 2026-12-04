"""RASAero II part dialogs (user guide: Nose Cone p10, Body Tube p11, Fins p12) as field lists plus a small drawing.

The window shows the fields as plain label / value rows and the drawing beside them, the way RAS lays out its
dialogs. The Fins dialog draws the planform in red on a grey grid with the chord running down the page (leading
edge at the top) and the span to the right; the nose dialog draws the nose profile side on.
"""

from __future__ import annotations

from ...cdx1 import RasPart
from ..draw.scene import Grid, Poly, Scene, nice_step
from .rocket import nose_profile

RED = "#ff0000"
DIALOG_GREY = "#d4d0c8"


def _in(v: float) -> str:
    return f"{v:.4g}"


def part_fields(p: RasPart) -> list[tuple[str, str]]:
    """(label, value) rows as the part's RAS dialog shows them."""
    rows = [("Part", p.kind)]
    if p.kind == "NoseCone":
        rows += [("Shape", p.shape + (f" (n = {p.power_law:.3g})" if p.power_law else "")),
                 ("Diameter (in)", _in(p.diameter)), ("Length (in)", _in(p.length)),
                 ("Nose Tip Radius (in)", _in(p.blunt_radius))]
    elif p.kind in ("Transition", "BoatTail"):
        rows += [("Diameter (in)", _in(p.diameter)), ("Length (in)", _in(p.length)),
                 ("Rear Diameter (in)", _in(p.rear_diameter))]
    else:
        rows += [("Diameter (in)", _in(p.diameter)), ("Length (in)", _in(p.length))]
        if p.kind in ("FinCan", "Booster"):
            rows += [("Inside Diameter (in)", _in(p.inside_diameter)),
                     ("Shoulder Length (in)", _in(p.shoulder_length))]
        if p.kind == "Booster":
            rows += [("Nozzle Exit Diameter (in)", _in(p.nozzle_exit)),
                     ("Boattail Length (in)", _in(p.boattail_length)),
                     ("Boattail Rear Diameter (in)", _in(p.rear_diameter))]
    rows += [("Location (in)", _in(p.location))]
    if p.rail_diameter > 0:
        rows += [("Rail Guide", f"dia {_in(p.rail_diameter)}, height {_in(p.rail_height)}")]
    if p.lug_diameter > 0:
        rows += [("Launch Lug", f"dia {_in(p.lug_diameter)}, length {_in(p.lug_length)}")]
    if p.shoe_area > 0:
        rows += [("Launch Shoe", f"area {_in(p.shoe_area)} sq in")]
    return rows


def fin_fields(p: RasPart) -> list[tuple[str, str]]:
    """The Fins dialog's fields."""
    f = p.fin
    return [
        ("Number of Fins", str(f.count)),
        ("Root Chord (in)", _in(f.chord)),
        ("Span (in)", _in(f.span)),
        ("Sweep Distance (in)", _in(f.sweep)),
        ("Tip Chord (in)", _in(f.tip_chord)),
        ("Fin Thickness (in)", _in(f.thickness)),
        ("Fin Location (in)", _in(f.location)),
        ("Airfoil", f.airfoil),
        ("LE Radius (in)", _in(f.le_radius)),
    ]


def fin_dialog_scene(p: RasPart) -> Scene:
    """Fin planform as the Fins dialog draws it: root on the left edge, chord down the page, LE at the top."""
    f = p.fin
    pts = [(0.0, 0.0), (f.span, -f.sweep), (f.span, -(f.sweep + f.tip_chord)), (0.0, -f.chord)]
    sc = Scene(background=DIALOG_GREY, margin=(22, 12, 12, 30))
    sc.add(Poly(pts, RED, width=2))
    sc.grid = Grid(nice_step(max(f.span, f.chord, f.sweep + f.tip_chord, 0.1), 6), color="#a0a0a0")
    return sc


def nose_dialog_scene(p: RasPart) -> Scene:
    """The nose profile side on (tip left), as the nose dialog shows it."""
    n = 40
    top = [(p.length * i / n, nose_profile(p, p.length * i / n)) for i in range(n + 1)]
    sc = Scene(background=DIALOG_GREY, margin=(22, 12, 12, 30))
    sc.add(Poly(top + [(x, -y) for x, y in reversed(top)], "#000000"))
    sc.grid = Grid(nice_step(max(p.length, 0.1), 8), color="#a0a0a0")
    return sc

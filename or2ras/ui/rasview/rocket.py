"""The converted design as RASAero II draws it on its main screen, as a Scene (inches, x aft from the nose tip).

RAS look (RASAero II user guide, main-screen figures): white drawing area, dashed grey grid on whole-inch steps with
bold inch labels along the top and left (minus below the centre line), a dashed centre line, thin black outlines,
fin sets seen side on (guide Fig. 20, 3 fins: full fin above, a half-height outline below that starts inside the
tube; Fig. 110, 4 fins: full above and below), and rail guides / launch lugs / launch shoes as small marks half way
up the radius, just inside the fore and aft ends of the part that carries them (Figs. 20, 110). Parts are placed by
RasPart.location, which steps.common._place already wrote (the same placement RAS uses), so the picture is what RAS
will show.
"""

from __future__ import annotations

import dataclasses
import math

from ...cdx1 import RasDesign, RasPart
from ... import nose
from ..draw.scene import Dot, Grid, Line, Poly, Scene, nice_step

INK = "#000000"
# a part the current choice changes; RAS itself only draws black, the colour is ours to point at the change
HIGHLIGHT = "#0000ff"
TOL = 1e-6


def nose_profile(p: RasPart, x: float) -> float:
    """Radius [in] of a RAS nose cone x inches behind its tip."""
    shape, par = nose.RAS_NAMED.get(p.shape, ("power", p.power_law or 0.5))
    if p.shape == "Power Law":
        shape, par = "power", p.power_law or 0.5
    return nose.profile(shape, par, p.length, p.diameter / 2, x)


def ras_scene(design: RasDesign, highlight: set[int] | None = None) -> Scene:
    """Main-screen drawing. highlight = indexes of parts to draw in the highlight colour."""
    hl = highlight or set()
    # right margin leaves room for the last inch label, which is centred on its grid line
    sc = Scene(background="#ffffff", margin=(22, 26, 12, 30))
    d_up = 0.0
    parts = design.parts
    total = 0.0
    for i, p in enumerate(parts):
        col = HIGHLIGHT if i in hl else INK
        w = 2 if i in hl else 1
        aft = _draw_part(sc, p, d_up, col, w)
        total = max(total, aft)
        if p.fin is not None:
            _draw_fins(sc, p, aft if p.kind != "Booster" else _booster_cyl_end(p, d_up), col, w)
        _draw_guides(sc, p, aft)
        # the diameter ahead skips a FinCan (a sleeve) and a BoatTail nested in the Booster behind it, as in _place
        nested = p.kind == "BoatTail" and i + 1 < len(parts) and parts[i + 1].kind == "Booster"
        if p.kind != "FinCan" and not nested:
            d_up = p.aft_diameter
    sc.grid = Grid(nice_step(max(total, 1.0)))
    return sc


def changed_box(sc: Scene) -> tuple[float, float, float, float] | None:
    """World box of the highlighted (width 2) outlines, None when nothing is highlighted."""
    pts = [p for it in sc.items if isinstance(it, (Line, Poly)) and it.width == 2 for p in it.pts]
    if not pts:
        return None
    xs, ys = zip(*pts)
    return (min(xs), min(ys), max(xs), max(ys))


def _edge(sc: Scene) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Segments of the body's upper edge: the top halves of the mirrored part outlines (_poly), not fins or guides."""
    segs = []
    for it in sc.items:
        if isinstance(it, Poly) and len(it.pts) >= 4 and it.pts[-1] == (it.pts[0][0], -it.pts[0][1]):
            top = it.pts[:len(it.pts) // 2]
            segs += list(zip(top, top[1:]))
    return segs


def _radius(segs, x: float) -> float:
    """The body's outer radius at x: the widest piece there (both sides of a step at a joint)."""
    r = 0.0
    for (xa, ya), (xb, yb) in segs:
        if xa - 1e-9 <= x <= xb + 1e-9:
            r = max(r, ya, yb) if xb - xa < 1e-9 else max(r, ya + (yb - ya) * (x - xa) / (xb - xa))
    return r


def diff_box(scenes: list[Scene]) -> tuple[float, float, float, float] | None:
    """Upper-half world box of where the scenes' outlines first differ: the body's edge (a 15 vs 30 deg shoulder
    gives just the can's front; where tubes are split does not count), else the fins and guides, else the
    highlighted parts. None if nothing differs and nothing is highlighted."""
    edges = [_edge(sc) for sc in scenes]
    bps = sorted({round(x, 6) for e in edges for seg in e for x, _ in seg})
    xs = [v for a, b in zip(bps, bps[1:]) for v in (a, (a + b) / 2)] + bps[-1:]  # breakpoints and midpoints
    rs = [[_radius(e, x) for e in edges] for x in xs]
    bad = [i for i, r in enumerate(rs) if max(r) - min(r) > 1e-4]
    if len(scenes) > 1 and bad:
        i0 = i1 = bad[0]  # the first run of differing samples, out to the samples around it
        while i1 + 1 in bad:
            i1 += 1
        i0, i1 = max(i0 - 1, 0), min(i1 + 1, len(xs) - 1)
        ys = [y for r in rs[i0:i1 + 1] for y in r]
        return (xs[i0], min(ys), xs[i1], max(ys))

    def joint(x: float, y: float) -> bool:
        # a point on every outline's edge: where a tube is split, which does not change the drawing
        return all(abs(_radius(e, x) - y) < 1e-4 for e in edges)

    def pts(sc: Scene, hl_only: bool) -> set[tuple[float, float]]:
        return {(round(x, 4), round(y, 4)) for it in sc.items if isinstance(it, (Line, Poly))
                and (it.width == 2 or not hl_only) for x, y in it.pts if y >= -1e-9 and (hl_only or not joint(x, y))}

    every = [pts(sc, False) for sc in scenes]
    differ = set().union(*every) - set.intersection(*every) if every else set()
    if not differ:
        differ = set().union(*(pts(sc, True) for sc in scenes))
    if not differ:
        return None
    xs, ys = zip(*differ)
    return (min(xs), min(ys), max(xs), max(ys))


def close_up(box: tuple[float, float, float, float], size: float) -> tuple[float, float, float, float]:
    """box grown about its centre to at least size x size: a 0.15 in ramp shows with a bit of the parts around it
    (user 12-04: a ramp barely showed when the view held 8 diameters)."""
    x0, y0, x1, y1 = box
    hx, hy = max(x1 - x0, size) / 2, max(y1 - y0, size) / 2
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    return (cx - hx, cy - hy, cx + hx, cy + hy)


def zoom(sc: Scene, box: tuple[float, float, float, float], pad: float = 0.3) -> Scene:
    """sc cut down to `box` plus `pad` of its larger side around it, with a grid step to suit the smaller view."""
    x0, y0, x1, y1 = box
    m = pad * max(x1 - x0, y1 - y0, 1e-6)
    sc.view = (x0 - m, y0 - m, x1 + m, y1 + m)
    if sc.grid is not None:
        sc.grid = dataclasses.replace(sc.grid, step=nice_step(x1 - x0 + 2 * m, 5))
    return sc


def _poly(sc: Scene, top: list[tuple[float, float]], col: str, w: int) -> None:
    """Closed outline from the top edge (fore to aft) and its mirror."""
    sc.add(Poly(top + [(x, -y) for x, y in reversed(top)], col, width=w))


def _booster_cyl_end(p: RasPart, d_up: float) -> float:
    """Aft end of a booster's cylinder (its fins are measured from here, its boattail starts here)."""
    sh = p.shoulder_length if p.diameter > d_up + TOL else 0.0
    return p.location + sh + p.length


def _draw_part(sc: Scene, p: RasPart, d_up: float, col: str, w: int) -> float:
    """Outline of one part; returns its aft x."""
    x0, L, r = p.location, p.length, p.diameter / 2
    if p.kind == "NoseCone":
        n = 40
        _poly(sc, [(x0 + L * i / n, nose_profile(p, L * i / n)) for i in range(n + 1)], col, w)
        return x0 + L
    if p.kind in ("Transition", "BoatTail"):
        _poly(sc, [(x0, r), (x0 + L, p.rear_diameter / 2)], col, w)
        return x0 + L
    if p.kind == "Booster":
        top = [(x0, d_up / 2)]
        x = x0
        if p.diameter > d_up + TOL and p.shoulder_length > 0:
            # the shoulder cone up to the booster's diameter
            x += p.shoulder_length
        top += [(x, r), (x + L, r)]
        x += L
        if p.boattail_length > 0:
            x += p.boattail_length
            top.append((x, p.rear_diameter / 2))
        _poly(sc, top, col, w)
        return x
    # BodyTube, FinCan (a FinCan is a sleeve over the aft end of the tube ahead, location already set back)
    top = [(x0, r), (x0 + L, r)]
    if p.kind == "FinCan" and p.shoulder_length > 0 and 0 < p.inside_diameter < p.diameter:
        # its shoulder: a cone in front of the sleeve, from the tube up to the can (RAS draws it so, G18)
        top.insert(0, (x0 - p.shoulder_length, p.inside_diameter / 2))
    _poly(sc, top, col, w)
    return x0 + L


def fin_outline(p: RasPart, ref_aft: float) -> list[tuple[float, float]]:
    """Fin planform above the body [in]: root LE, tip LE, tip TE, root TE."""
    f = p.fin
    r = p.diameter / 2
    le = ref_aft - f.location
    return [(le, r), (le + f.sweep, r + f.span), (le + f.sweep + f.tip_chord, r + f.span), (le + f.chord, r)]


def _draw_fins(sc: Scene, p: RasPart, ref_aft: float, col: str, w: int) -> None:
    """Fin k of n at 360k/n deg from the top, its planform projected y' = y cos(angle), as RAS shows it (guide
    Figs. 20 and 110). Fins seen edge on (cos 0) and repeats (3 fins: the two lower ones coincide) are not drawn."""
    top = fin_outline(p, ref_aft)
    n = max(p.fin.count, 1)
    seen = set()
    for k in range(n):
        c = round(math.cos(2 * math.pi * k / n), 9)
        if c == 0 or c in seen:
            continue
        seen.add(c)
        sc.add(Poly([(x, y * c) for x, y in top], col, width=w))


def _draw_guides(sc: Scene, p: RasPart, aft: float) -> None:
    """Rail guide = filled square, launch lug = hollow square, launch shoe = filled bar; half way up the radius,
    about 2.5 % of the part's length in from each end (measured off guide Figs. 20 and 110; RAS draws marks there,
    not to scale)."""
    if p.rail_diameter <= 0 and p.lug_diameter <= 0 and p.shoe_area <= 0:
        return
    x0 = p.location
    span = aft - x0
    y = p.diameter / 4
    for x in (x0 + 0.025 * span, x0 + 0.975 * span):
        if p.rail_diameter > 0:
            sc.add(Dot(x, y, 3, INK, INK))
        if p.lug_diameter > 0:
            sc.add(Dot(x, y, 3, INK, None))
        if p.shoe_area > 0:
            dx = min(span * 0.02, (aft - x) if x > x0 + span / 2 else (x - x0))  # keep the bar inside the part
            sc.add(Poly([(x - dx, y - 0.04), (x + dx, y - 0.04), (x + dx, y + 0.04), (x - dx, y + 0.04)], INK, INK))

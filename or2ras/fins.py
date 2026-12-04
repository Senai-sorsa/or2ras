"""Fin planforms: OpenRocket allows trapezoidal, elliptical and freeform fins; RASAero only trapezoids.

Equivalent trapezoid (recommended): same root chord, span and planform area (-> same aspect ratio, so the same
Barrowman normal-force slope), and the same area centroid x (-> about the same fin CP). For a trapezoid with LE
sweep distance m:  A = s (cr + ct) / 2,  x_c = (cr^2 + cr ct + ct^2 + m (cr + 2 ct)) / (3 (cr + ct)).
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class Trap:
    """A trapezoidal fin; all four lengths in one unit."""

    root: float
    tip: float
    span: float
    sweep: float  # LE sweep distance (root LE to tip LE, along the body)
    note: str = ""

    @property
    def area(self) -> float:
        return self.span * (self.root + self.tip) / 2.0

    @property
    def centroid_x(self) -> float:
        """x of the area centroid from the root LE (module docstring formula); 0 for no chord."""
        cr, ct, m = self.root, self.tip, self.sweep
        if cr + ct <= 0:
            return 0.0
        return (cr * cr + cr * ct + ct * ct + m * (cr + 2 * ct)) / (3 * (cr + ct))


def _above_root(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """The outline cut at the root line y = 0, keeping the part outside the body.

    A plain max(y, 0) clamp is only right when the edge crossing y = 0 is vertical; a slanted
    crossing kept a sliver of area that is really inside the body (audit M13, 12-01).
    """
    out = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        if y0 >= 0:
            out.append((x0, y0))
        if (y0 < 0) != (y1 < 0):  # the edge crosses the root line: keep the crossing point
            out.append((x0 + (0 - y0) * (x1 - x0) / (y1 - y0), 0.0))
    return out


def polygon_area_centroid(pts: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Area, x_c, y_c of the outline closed back along the root (y < 0 clipped: root is the body line)."""
    p = _above_root(pts)
    if len(p) < 3:
        return 0.0, 0.0, 0.0
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(p, p[1:] + p[:1]):
        c = x0 * y1 - x1 * y0
        a += c
        cx += (x0 + x1) * c
        cy += (y0 + y1) * c
    if abs(a) < 1e-15:
        return 0.0, 0.0, 0.0
    return abs(a) / 2, cx / (3 * a), cy / (3 * a)


def equivalent(root: float, span: float, area: float, xc: float) -> Trap:
    """Trapezoid with this root, span, area and centroid. Clamps tip >= 0 (keeps area by stretching the root)."""
    if span <= 0 or area <= 0:
        return Trap(root, 0.0, max(span, 0.0), 0.0, "degenerate fin (no area)")
    note = ""
    tip = 2 * area / span - root
    if tip < 0:
        root, tip = 2 * area / span, 0.0
        note = f"outline is pointier than a delta on its root chord; root chord set to {root:.4g} to keep area"
    t = Trap(root, tip, span, 0.0, note)
    # the centroid formula solved for the sweep m
    t.sweep = (3 * xc * (root + tip) - (root * root + root * tip + tip * tip)) / (root + 2 * tip)
    return t


def outline(pts: list[tuple[float, float]]) -> Trap:
    """Trapezoid through the freeform's own root chord and outermost edge (keeps the look, not the area)."""
    span = max(y for _, y in pts)
    tip_pts = [x for x, y in pts if y >= span * (1 - 1e-6)]
    # OpenRocket: first and last freeform points are the root LE and TE
    root = pts[-1][0] - pts[0][0]
    return Trap(root, max(tip_pts) - min(tip_pts), span, min(tip_pts) - pts[0][0])


def _cuts(pts: list[tuple[float, float]], y: float) -> list[tuple[float, float]]:
    """x intervals inside the outline (closed back along the root) at height y."""
    xs = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        if (y0 <= y < y1) or (y1 <= y < y0):
            xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
    xs.sort()
    return list(zip(xs[::2], xs[1::2]))


def _rows(p: list[tuple[float, float]], span: float, strips: int) -> list[tuple[float, list[tuple[float, float]]]]:
    """(height as a fraction of the span, x intervals inside the outline) at the middle of each strip."""
    return [((k + 0.5) / strips, _cuts(p, (k + 0.5) * span / strips)) for k in range(strips)]


def _diff(rows, x0: float, dy: float, root: float, m: float, ct: float) -> float:
    """Area where a trapezoid (root, sweep m, tip ct, LE of the root at x0) and the strip outline differ."""
    tot = 0.0
    for f, cuts in rows:
        a, b = x0 + m * f, x0 + root + (m + ct - root) * f
        inside = sum(hi - lo for lo, hi in cuts)
        over = sum(max(0.0, min(b, hi) - max(a, lo)) for lo, hi in cuts)
        tot += inside + (b - a) - 2 * over
    return tot * dy


def mismatch(pts: list[tuple[float, float]], t: Trap, strips: int = 400) -> float:
    """Share of the fin's area that lies inside the outline or trapezoid `t` but not both (0 = a perfect match)."""
    p = _above_root(pts)
    span, area = max(y for _, y in p), polygon_area_centroid(p)[0]
    if span <= 0 or area <= 0:
        return 0.0
    return _diff(_rows(p, span, strips), p[0][0], span / strips, t.root, t.sweep, t.tip) / area


def best_fit(pts: list[tuple[float, float]], strips: int = 400, tip: float | None = None) -> tuple[Trap, float]:
    """Trapezoid on the freeform's own root chord and span whose tip chord and LE sweep minimise the area where
    the two shapes differ (symmetric difference). Returns (trapezoid, mismatch as a fraction of the fin's area).
    With `tip` given, only the sweep is fitted (the user's own tip chord)."""
    p = _above_root(pts)
    x0, root, span = p[0][0], p[-1][0] - p[0][0], max(y for _, y in p)
    area = polygon_area_centroid(p)[0]
    if span <= 0 or root <= 0 or area <= 0:
        return Trap(root, 0.0, max(span, 0.0), 0.0, "degenerate fin (no area)"), 0.0
    rows, dy = _rows(p, span, strips), span / strips

    def diff(m: float, ct: float) -> float:
        return _diff(rows, x0, dy, root, m, ct)

    ol, eq = outline(p), equivalent(root, span, area, polygon_area_centroid(p)[1] - x0)
    # start from whichever of the two simple fits differs least
    starts = ((ol.sweep, ol.tip), (eq.sweep, max(eq.tip, 0.0)))
    if tip is not None:
        starts = tuple((m0, tip) for m0, _ in starts)
    m, ct = min(starts, key=lambda v: diff(*v))
    moves = ((1, 0), (-1, 0)) if tip is not None else ((1, 0), (-1, 0), (0, 1), (0, -1))
    best, step = diff(m, ct), root / 4
    while step > root * 1e-6:  # pattern search; the cost is piecewise smooth in (m, ct)
        for dm, dc in moves:
            dm, dc = dm * step, dc * step
            if ct + dc >= 0 and (c := diff(m + dm, ct + dc)) < best - 1e-15:
                m, ct, best = m + dm, ct + dc, c
                break
        else:
            step /= 2
    return Trap(root, ct, span, m), best / area


def elliptical(root: float, span: float) -> Trap:
    """Equivalent trapezoid of an elliptical fin: area pi cr s / 4, centroid at mid-root."""
    return equivalent(root, span, math.pi * root * span / 4.0, root / 2.0)


def barrowman_cna(t: Trap, n: int, body_r: float) -> float:
    """Barrowman fin-set CNa [/rad, on the body's own area] with the fin-body interference 1 + r/(s + r).
    For 1-2 fins this is the roll-averaged value (sum of sin^2 over the fins = n/2)."""
    s, cr, ct = t.span, t.root, t.tip
    if s <= 0 or cr + ct <= 0 or body_r <= 0:
        return 0.0
    lf = math.hypot(s, t.sweep + ct / 2 - cr / 2)  # mid-chord line length
    d = 2 * body_r
    interference = 1 + body_r / (s + body_r)
    return interference * 4 * n * (s / d) ** 2 / (1 + math.sqrt(1 + (2 * lf / (cr + ct)) ** 2))


# fin-set CNa / (n x one fin), probed 11-28 (RAS_QUESTIONS #24). OpenRocket: classic Barrowman table, and
# more than 8 fins give the 8-fin value; 1-2 fins are the roll average (OR itself varies 0..2x with roll).
_OR_K = {5: 0.948, 6: 0.913, 7: 0.854, 8: 0.810}


def or_count_factor(n: int) -> float:
    """OpenRocket's fin-set CNa over n single fins."""
    return _OR_K.get(n, 1.0) if n <= 8 else 8 * _OR_K[8] / n


def ras_count_factor(n: int, span: float, radius: float) -> float:
    """RASAero's subsonic fin-set CNa over n single fins, for a fin span and body radius in the same units.

    RAS halves the body-interference term r / (s + r) for 5-8 fins, so the factor is (1 + k/2) / (1 + k),
    k = r / (s + r): 0.875 only at s = 2 r (probed 12-02, audit M1: s/R 0.25-4 -> 0.778-0.917, any count 5-8).
    Supersonic RAS scales 5-8 fins up instead (M2: x1.15-1.25); this factor is the subsonic one.
    """
    if n <= 4 or span + radius <= 0:
        return 1.0
    k = radius / (span + radius)
    return (1 + k / 2) / (1 + k)

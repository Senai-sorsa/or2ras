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
        cr, ct, m = self.root, self.tip, self.sweep
        return (cr * cr + cr * ct + ct * ct + m * (cr + 2 * ct)) / (3 * (cr + ct)) if cr + ct > 0 else 0.0


def polygon_area_centroid(pts: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Area, x_c, y_c of the outline closed back along the root (y < 0 clipped: root is the body line)."""
    p = [(x, max(y, 0.0)) for x, y in pts]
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
    t.sweep = (3 * xc * (root + tip) - (root * root + root * tip + tip * tip)) / (root + 2 * tip)
    return t


def outline(pts: list[tuple[float, float]]) -> Trap:
    """Trapezoid through the freeform's own root chord and outermost edge (keeps the look, not the area)."""
    span = max(y for _, y in pts)
    tip_pts = [x for x, y in pts if y >= span * (1 - 1e-6)]
    root = pts[-1][0] - pts[0][0]  # OpenRocket: first and last freeform points are the root LE and TE
    return Trap(root, max(tip_pts) - min(tip_pts), span, min(tip_pts) - pts[0][0])


def _cuts(pts: list[tuple[float, float]], y: float) -> list[tuple[float, float]]:
    """x intervals inside the outline (closed back along the root) at height y."""
    xs = []
    for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
        if (y0 <= y < y1) or (y1 <= y < y0):
            xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
    xs.sort()
    return list(zip(xs[::2], xs[1::2]))


def best_fit(pts: list[tuple[float, float]], strips: int = 400) -> tuple[Trap, float]:
    """Trapezoid on the freeform's own root chord and span whose tip chord and LE sweep minimise the area where
    the two shapes differ (symmetric difference). Returns (trapezoid, mismatch as a fraction of the fin's area)."""
    p = [(x, max(y, 0.0)) for x, y in pts]
    x0, root, span = p[0][0], p[-1][0] - p[0][0], max(y for _, y in p)
    area = polygon_area_centroid(p)[0]
    if span <= 0 or root <= 0 or area <= 0:
        return Trap(root, 0.0, max(span, 0.0), 0.0, "degenerate fin (no area)"), 0.0
    dy = span / strips
    rows = [((k + 0.5) / strips, _cuts(p, (k + 0.5) * dy)) for k in range(strips)]

    def diff(m: float, ct: float) -> float:
        tot = 0.0
        for f, cuts in rows:
            a, b = x0 + m * f, x0 + root + (m + ct - root) * f
            inside = sum(hi - lo for lo, hi in cuts)
            over = sum(max(0.0, min(b, hi) - max(a, lo)) for lo, hi in cuts)
            tot += inside + (b - a) - 2 * over
        return tot * dy

    ol, eq = outline(p), equivalent(root, span, area, polygon_area_centroid(p)[1] - x0)
    m, ct = min(((ol.sweep, ol.tip), (eq.sweep, max(eq.tip, 0.0))), key=lambda v: diff(*v))
    best, step = diff(m, ct), root / 4
    while step > root * 1e-6:  # pattern search; the cost is piecewise smooth in (m, ct)
        for dm, dc in ((step, 0), (-step, 0), (0, step), (0, -step)):
            if ct + dc >= 0 and (c := diff(m + dm, ct + dc)) < best - 1e-15:
                m, ct, best = m + dm, ct + dc, c
                break
        else:
            step /= 2
    return Trap(root, ct, span, m), best / area


def elliptical(root: float, span: float) -> Trap:
    return equivalent(root, span, math.pi * root * span / 4.0, root / 2.0)


def barrowman_cna(t: Trap, n: int, body_r: float) -> float:
    """Barrowman fin-set CNa [/rad, on the body's own area] with the fin-body interference 1 + r/(s + r).
    For 1-2 fins this is the roll-averaged value (sum of sin^2 over the fins = n/2)."""
    s, cr, ct = t.span, t.root, t.tip
    if s <= 0 or cr + ct <= 0 or body_r <= 0:
        return 0.0
    lf = math.hypot(s, t.sweep + ct / 2 - cr / 2)  # mid-chord line length
    d = 2 * body_r
    return (1 + body_r / (s + body_r)) * 4 * n * (s / d) ** 2 / (1 + math.sqrt(1 + (2 * lf / (cr + ct)) ** 2))


# fin-set CNa / (n x one fin), probed 11-28 (RAS_QUESTIONS #24). OpenRocket: classic Barrowman table, and
# more than 8 fins give the 8-fin value; 1-2 fins are the roll average (OR itself varies 0..2x with roll).
_OR_K = {5: 0.948, 6: 0.913, 7: 0.854, 8: 0.810}


def or_count_factor(n: int) -> float:
    return _OR_K.get(n, 1.0) if n <= 8 else 8 * _OR_K[8] / n


def ras_count_factor(n: int) -> float:
    return 1.0 if n <= 4 else 0.875  # RASAero: exactly 0.875 for every count 5-8


def span_scale_for_cna(t: Trap, n: int, n_new: int, body_r: float) -> float:
    """Span (and LE sweep) factor f so that RAS's n_new fins of span f*s give OpenRocket's CNa of the n real
    fins (Barrowman incl. each tool's fin-count factor)."""
    target = barrowman_cna(t, n, body_r) * or_count_factor(n)
    if target <= 0:
        return math.sqrt(n / n_new)

    def cna(f):
        return barrowman_cna(Trap(t.root, t.tip, t.span * f, t.sweep * f), n_new, body_r) * ras_count_factor(n_new)
    lo, hi = 0.0, 1.0
    while cna(hi) < target:  # more fins than real: f < 1; fewer: grow the bracket
        hi *= 2
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if cna(mid) < target else (lo, mid)
    return (lo + hi) / 2

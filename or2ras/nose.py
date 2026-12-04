"""Nose cone shapes: OpenRocket's profile definitions, RASAero's named shapes, and the best match between them.

OpenRocket profiles (Transition.Shape in OpenRocket's source), x from tip, R base radius, L length, p = shape parameter:
  conical   y = R x/L
  ogive     secant ogive, p in [0, 1] (1 = tangent ogive, 0 = cone)
  ellipsoid y = R sqrt(2 xi - xi^2), xi = x/L
  power     y = R xi^p
  parabolic y = R (2 xi - p xi^2) / (2 - p)   (p = 0 cone, 1 = full parabola; NOT RASAero's "Parabolic")
  haack     y = R sqrt((t - sin(2t)/2 + p sin^3 t) / pi), t = acos(1 - 2 xi)  (p = 0 Von Karman, 1/3 LV-Haack)

RASAero names (probed with RASAero's own solver, tools/probes): "Parabolic" == "Power Law" n = 0.5, so it is
OpenRocket's *power* 0.5, not OpenRocket's *parabolic* series. When RASAero has no identical profile we offer the
geometrically closest shapes (RMS radius gap along the length), never a volume / CP match (geometry-first rule).
"""

from __future__ import annotations

import math

TOL = 1e-6


def profile(shape: str, p: float, L: float, R: float, x: float) -> float:
    """Radius of an OpenRocket nose profile at x from the tip (module docstring formulas)."""
    if L <= 0 or R <= 0:
        return 0.0
    xi = min(max(x / L, 0.0), 1.0)
    if shape == "conical":
        return R * xi
    if shape == "ogive":
        if p < 0.001:
            return R * xi
        # secant ogive: arc radius rho, centre lo behind the tip and y0 below the axis
        rho = math.sqrt((L * L + R * R) * (((2 - p) * L) ** 2 + (p * R) ** 2) / (4 * (p * R) ** 2))
        lo = L / p
        y0 = math.sqrt(max(rho * rho - lo * lo, 0.0))
        return max(math.sqrt(max(rho * rho - (lo - xi * L) ** 2, 0.0)) - y0, 0.0)
    if shape == "ellipsoid":
        return R * math.sqrt(max(2 * xi - xi * xi, 0.0))
    if shape == "power":
        return R * xi**p if p > 0 else (R if xi > 0 else 0.0)
    if shape == "parabolic":
        return R * (2 * xi - p * xi * xi) / (2 - p)
    if shape == "haack":
        t = math.acos(1 - 2 * xi)
        return R * math.sqrt(max((t - math.sin(2 * t) / 2 + p * math.sin(t) ** 3) / math.pi, 0.0))
    raise ValueError(f"unknown OpenRocket nose shape {shape!r}")


def volume(shape: str, p: float, L: float, R: float, n: int = 2000) -> float:
    """pi * integral y^2 dx (midpoint rule; profiles with sqrt tips converge fine at n=2000)."""
    h = L / n
    return math.pi * h * sum(profile(shape, p, L, R, (i + 0.5) * h) ** 2 for i in range(n))


# probed 11-28: OpenRocket clips these transition shapes, not parabolic
CLIPPABLE = ("ogive", "power", "haack", "ellipsoid")


def _transition_fn(shape: str, p: float, L: float, rs: float, rb: float, clipped: bool):
    """Radius of an OpenRocket transition vs distance from its NARROW end (rs < rb)."""
    if clipped and shape in CLIPPABLE and rs > TOL:
        # audit M10: a fixed 1000 L bound fell short when rs is within ~0.1 % of rb on near-linear shapes
        # (power n = 1 needs rs L / (rb - rs)), so the curve started below rs; grow it until it brackets
        lo, hi = 0.0, L
        while profile(shape, p, L + hi, rb, hi) < rs and hi < 1e12 * L:
            hi *= 2
        for _ in range(100):  # extra length l0 in front so that profile(l0) == rs
            m = (lo + hi) / 2
            lo, hi = (m, hi) if profile(shape, p, L + m, rb, m) < rs else (lo, m)
        l0 = (lo + hi) / 2
        return lambda x: profile(shape, p, L + l0, rb, x + l0)
    return lambda x: rs + profile(shape, p, L, rb - rs, x)


def transition_volume(
    shape: str, p: float, L: float, r_fore: float, r_aft: float, clipped: bool = True, n: int = 2000
) -> float:
    """Volume of an OpenRocket transition. Unclipped: the narrow end plus a nose profile of height |dr|.
    Clipped (OpenRocket's default): a full nose of the wide radius, cut where it reaches the narrow radius."""
    rs, rb = sorted((r_fore, r_aft))
    if L <= 0 or rb - rs <= TOL:
        return math.pi * rb * rb * max(L, 0.0)
    f = _transition_fn(shape, p, L, rs, rb, clipped)
    h = L / n
    return math.pi * h * sum(f((i + 0.5) * h) ** 2 for i in range(n))


def transition_radii(
    shape: str, p: float, L: float, r_fore: float, r_aft: float, clipped: bool, xs: list[float]
) -> list[float]:
    """OpenRocket transition radius at each x measured from its FORE end (the curve runs from the narrow end)."""
    rs, rb = sorted((r_fore, r_aft))
    if L <= 0:
        return [r_aft for _ in xs]
    if rb - rs <= TOL:  # a plain cone (or a tube)
        return [r_fore + (r_aft - r_fore) * min(max(x / L, 0.0), 1.0) for x in xs]
    f = _transition_fn(shape, p, L, rs, rb, clipped)
    return [f(x if r_fore <= r_aft else L - x) for x in xs]


def cone_chain(
    shape: str,
    p: float,
    L: float,
    r_fore: float,
    r_aft: float,
    clipped: bool,
    max_gap: float = 0.005,
    k_max: int = 8,
) -> tuple[list[float], float]:
    """(radii at k+1 equally spaced stations, max radius gap / wide radius): the fewest chained cones (2..k_max)
    with their joints on OpenRocket's curve whose outline stays within max_gap of it (geometry only)."""
    rb = max(r_fore, r_aft)
    xs = [L * (i + 0.5) / 400 for i in range(400)]
    true = transition_radii(shape, p, L, r_fore, r_aft, clipped, xs)
    for k in range(2, k_max + 1):
        nodes = transition_radii(shape, p, L, r_fore, r_aft, clipped, [L * i / k for i in range(k + 1)])
        nodes[0], nodes[-1] = r_fore, r_aft
        poly = []
        for x in xs:
            j = min(int(x / L * k), k - 1)
            poly.append(nodes[j] + (nodes[j + 1] - nodes[j]) * (x / L * k - j))
        gap = max(abs(a - b) for a, b in zip(true, poly)) / rb
        if gap <= max_gap or k == k_max:
            return nodes, gap
    raise AssertionError("unreachable")


def chain_gap_single(shape: str, p: float, L: float, r_fore: float, r_aft: float, clipped: bool) -> float:
    """Max radius gap / wide radius of one cone with the same ends."""
    xs = [L * (i + 0.5) / 400 for i in range(400)]
    true = transition_radii(shape, p, L, r_fore, r_aft, clipped, xs)
    gap = max(abs(t - (r_fore + (r_aft - r_fore) * x / L)) for t, x in zip(true, xs))
    return gap / max(r_fore, r_aft)


def wet_area(shape: str, p: float, L: float, R: float, n: int = 2000) -> float:
    """Wetted area of a nose profile, summed as n conical frustums."""
    h = L / n
    a, y0 = 0.0, profile(shape, p, L, R, 0.0)
    for i in range(1, n + 1):
        y1 = profile(shape, p, L, R, i * h)
        a += math.pi * (y0 + y1) * math.hypot(h, y1 - y0)
        y0 = y1
    return a


# RASAero named shape -> OpenRocket (shape, parameter) with the same profile
RAS_NAMED = {
    "Conical": ("conical", 0.0),
    "Tangent Ogive": ("ogive", 1.0),
    "Von Karman Ogive": ("haack", 0.0),
    "LV-Haack": ("haack", 1.0 / 3.0),
    "Elliptical": ("ellipsoid", 0.0),
    "Parabolic": ("power", 0.5),
}


def exact_ras(shape: str, p: float) -> tuple[str, float | None] | None:
    """(RAS shape, power-law n or None) when RASAero has the identical profile, else None."""
    if shape == "conical" or (shape == "ogive" and p < 0.001) or (shape == "parabolic" and abs(p) < TOL):
        return "Conical", None
    if shape == "ogive" and abs(p - 1) < 1e-3:
        return "Tangent Ogive", None
    if shape == "ellipsoid":
        return "Elliptical", None
    if shape == "haack" and abs(p) < 1e-3:
        return "Von Karman Ogive", None
    if shape == "haack" and abs(p - 1 / 3) < 1e-3:
        return "LV-Haack", None
    if shape == "power":
        if abs(p - 1) < TOL:
            return "Conical", None
        return "Power Law", p
    return None


# probed 11-28 (RAS_QUESTIONS #4): RAS subsonic nose CP = L - V/A for every shape, but its "Tangent Ogive" uses
# V = 0.534 pi R^2 L at any fineness (Barrowman's classic Xn = 0.466 L), and its LV-Haack 0.9929 x OR's C = 1/3
RAS_OGIVE_VFRAC = 0.534
RAS_LVHAACK_VRATIO = 0.9929


def ras_volume(name: str, L: float, R: float) -> float:
    """The nose volume RASAero's subsonic CP implies for one of its named shapes (not Power Law)."""
    if name == "Tangent Ogive":
        return RAS_OGIVE_VFRAC * math.pi * R * R * L
    s, p = RAS_NAMED[name]
    return volume(s, p, L, R) * (RAS_LVHAACK_VRATIO if name == "LV-Haack" else 1.0)


def profile_gap(
    shape: str, p: float, ras_shape: str, ras_p: float, L: float, R: float, n: int = 400
) -> float:
    """RMS radius difference between two profiles of the same L and R, as a fraction of R (0 = identical)."""
    xs = [(i + 0.5) * L / n for i in range(n)]
    sq = sum((profile(shape, p, L, R, x) - profile(ras_shape, ras_p, L, R, x)) ** 2 for x in xs)
    return math.sqrt(sq / n) / R


def named_by_profile(shape: str, p: float, L: float, R: float) -> list[tuple[str, float]]:
    """RAS named shapes sorted by profile gap to the OpenRocket profile."""
    gaps = [(nm, profile_gap(shape, p, *RAS_NAMED[nm], L, R)) for nm in RAS_NAMED]
    return sorted(gaps, key=lambda t: t[1])


def power_n_by_profile(
    shape: str, p: float, L: float, R: float, lo: float = 0.05, hi: float = 1.0
) -> tuple[float, float]:
    """(n, gap): the RAS Power Law exponent in [lo, hi] whose profile is closest to the OpenRocket profile."""
    grid = [lo + (hi - lo) * i / 40 for i in range(41)]
    k = min(range(41), key=lambda i: profile_gap(shape, p, "power", grid[i], L, R, 200))
    a, b = grid[max(k - 1, 0)], grid[min(k + 1, 40)]
    def gap(n: float) -> float:
        return profile_gap(shape, p, "power", n, L, R, 200)

    g = (math.sqrt(5) - 1) / 2
    for _ in range(40):  # golden section inside the bracketing grid cells
        c, d = b - g * (b - a), a + g * (b - a)
        if gap(c) < gap(d):
            b = d
        else:
            a = c
    n = (a + b) / 2
    return n, profile_gap(shape, p, "power", n, L, R)

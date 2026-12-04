"""Pure-geometry helpers: nose volumes, fin equivalence, surface finish, CDX1 round trip."""

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from or2ras import fins, finish, nose
from or2ras.cdx1 import AIRFOILS, NOSE_SHAPES, SURFACES, RasDesign, RasFin, RasPart, read_string, write_string

L, R = 0.5, 0.05
CYL = math.pi * R * R * L


@pytest.mark.parametrize("shape,p,frac", [("conical", 0, 1 / 3), ("ellipsoid", 0, 2 / 3), ("power", 0.5, 1 / 2),
                                          ("power", 0.25, 1 / 1.5), ("parabolic", 1.0, 8 / 15)])
def test_nose_volume_closed_forms(shape, p, frac):
    assert nose.volume(shape, p, L, R) / CYL == pytest.approx(frac, rel=2e-3)


@pytest.mark.parametrize("shape,p,name", [("conical", 0, "Conical"), ("ogive", 1.0, "Tangent Ogive"),
                                          ("haack", 0.0, "Von Karman Ogive"), ("haack", 1 / 3, "LV-Haack"),
                                          ("ellipsoid", 0, "Elliptical"), ("power", 0.4, "Power Law"),
                                          ("power", 1.0, "Conical"), ("ogive", 0.0, "Conical")])
def test_exact_nose_names(shape, p, name):
    assert nose.exact_ras(shape, p)[0] == name


@pytest.mark.parametrize("shape,p", [("ogive", 0.5), ("parabolic", 0.75), ("parabolic", 1.0), ("haack", 0.15)])
def test_no_exact_name(shape, p):
    assert nose.exact_ras(shape, p) is None  # these need the volume decision


def test_ogive_profile_ends():
    for p in (0.3, 0.7, 1.0):
        assert nose.profile("ogive", p, L, R, 0) == pytest.approx(0, abs=1e-9)
        assert nose.profile("ogive", p, L, R, L) == pytest.approx(R, rel=1e-6)


def test_ras_named_profiles_are_known_shapes():
    assert set(nose.RAS_NAMED) <= set(NOSE_SHAPES)


def test_trapezoid_polygon_area_and_centroid():
    t = fins.Trap(0.2, 0.1, 0.1, 0.05)
    a, xc, _ = fins.polygon_area_centroid([(0, 0), (0.05, 0.1), (0.15, 0.1), (0.2, 0)])
    assert a == pytest.approx(t.area) and xc == pytest.approx(t.centroid_x)


@settings(max_examples=200, deadline=None)
@given(st.floats(0.02, 0.5), st.floats(0.0, 1.0), st.floats(0.01, 0.4), st.floats(-0.2, 0.6))
def test_equivalent_trapezoid_keeps_area_and_centroid(root, tipf, span, sweep):
    t = fins.Trap(root, root * tipf, span, sweep)
    e = fins.equivalent(root, span, t.area, t.centroid_x)
    assert e.area == pytest.approx(t.area, rel=1e-9)
    assert e.centroid_x == pytest.approx(t.centroid_x, rel=1e-6, abs=1e-12)
    assert e.tip == pytest.approx(t.tip, abs=1e-9) and e.sweep == pytest.approx(t.sweep, abs=1e-9)


def test_outline_dipping_below_the_root_is_cut_at_the_root_line():
    # audit M13: a slanted edge crossing y = 0 must be cut where it crosses, not flattened onto it
    a, xc, _ = fins.polygon_area_centroid([(0, 0), (0.1, -0.05), (0.2, 0.1), (0.3, 0)])
    assert a == pytest.approx((0.3 - 0.4 / 3) * 0.1 / 2)  # triangle on the root from x 0.1333 to 0.3, 0.1 high
    assert xc == pytest.approx((0.4 / 3 + 0.2 + 0.3) / 3)
    # the order the points come in does not matter
    assert fins.polygon_area_centroid([(0.3, 0), (0.2, 0.1), (0.1, -0.05), (0, 0)])[0] == pytest.approx(a)


def test_elliptical_equivalent_area():
    e = fins.elliptical(0.2, 0.1)
    assert e.area == pytest.approx(math.pi * 0.2 * 0.1 / 4) and e.centroid_x == pytest.approx(0.1)


def test_equivalent_clamps_pointy_outline():
    e = fins.equivalent(0.2, 0.1, 0.004, 0.1)  # area < root*span/2: a delta on this root is already too big
    assert e.tip == 0 and e.area == pytest.approx(0.004) and e.note


@settings(max_examples=60, deadline=None)
@given(st.floats(0.05, 0.5), st.floats(0.0, 1.0), st.floats(0.02, 0.4), st.floats(-0.2, 0.6))
def test_best_fit_recovers_a_trapezoid_drawn_as_points(root, tipf, span, sweep):
    ct = root * tipf
    pts = [(0.0, 0.0), (sweep, span), (sweep + ct, span), (root, 0.0)] if ct > 1e-9 else         [(0.0, 0.0), (sweep, span), (root, 0.0)]
    t, miss = fins.best_fit(pts)
    assert miss < 2e-3
    assert (t.root, t.span) == pytest.approx((root, span))
    assert t.tip == pytest.approx(ct, abs=2e-3 * root) and t.sweep == pytest.approx(sweep, abs=2e-3 * root)


def _xor_area(pts, t, n=300):  # independent check: grid sampling with even-odd point-in-polygon
    def inside(poly, x, y):
        c = False
        for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
            if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
                c = not c
        return c
    trap = [(0, 0), (t.sweep, t.span), (t.sweep + t.tip, t.span), (t.root, 0)]
    xs = [min(x for x, _ in pts + trap), max(x for x, _ in pts + trap)]
    h, w = t.span / n, (xs[1] - xs[0]) / n
    return sum(inside(pts, xs[0] + (i + .5) * w, (j + .5) * h) != inside(trap, xs[0] + (i + .5) * w, (j + .5) * h)
               for i in range(n) for j in range(n)) * h * w


@pytest.mark.parametrize("pts", [
    [(0, 0), (0.05, 0.08), (0.12, 0.1), (0.15, 0.02), (0.2, 0)],  # swept, rounded tip
    [(0, 0), (0.0, 0.06), (0.04, 0.06), (0.04, 0.1), (0.1, 0.1), (0.16, 0)],  # stepped (notched) LE
    [(0.1 - 0.1 * math.cos(a), 0.08 * math.sin(a)) for a in [k * math.pi / 40 for k in range(41)]],  # elliptical
])
def test_best_fit_beats_the_other_trapezoids(pts):
    t, miss = fins.best_fit(pts)
    area = fins.polygon_area_centroid(pts)[0]
    ol = fins.outline(pts)
    eq = fins.equivalent(t.root, t.span, area, fins.polygon_area_centroid(pts)[1])
    got = _xor_area(pts, t)
    assert got == pytest.approx(miss * area, rel=0.05, abs=area * 0.005)
    assert got <= _xor_area(pts, ol) + area * 0.005 and got <= _xor_area(pts, eq) + area * 0.005
    assert t.root == pytest.approx(pts[-1][0]) and t.span == pytest.approx(max(y for _, y in pts))


def test_best_fit_degenerate():
    t, miss = fins.best_fit([(0, 0), (0.1, 0), (0.2, 0)])
    assert t.note and miss == 0


def test_effective_ks():
    assert finish.effective_ks([]) == 0
    assert finish.effective_ks([(1, 60e-6), (3, 60e-6)]) == pytest.approx(60e-6)
    mixed = finish.effective_ks([(1, 0.0), (1, 500e-6)])
    assert 0 < mixed < 500e-6


def test_ranked_surfaces():
    assert finish.ranked_surfaces(0.0)[0][0] == "Smooth (Zero Roughness)"
    assert finish.ranked_surfaces(0.01 * 0.0254)[0][0] == "Cast Iron (Very Rough)"
    assert set(finish.BY_NAME.values()) <= set(SURFACES)


def test_cdx1_round_trip():
    fin = RasFin(4, 5.0, 3.0, 2.0, 2.5, 0.125, 5.0, "Rounded", 0.0625)
    d = RasDesign([RasPart("NoseCone", 10, 4, shape="Von Karman Ogive", source="n"),
                   RasPart("BodyTube", 40, 4, lug_diameter=0.3, lug_length=2, fin=fin),
                   RasPart("BoatTail", 3, 4, rear_diameter=3.2)], surface="Smooth Paint")
    back = read_string(write_string(d))
    assert [p.kind for p in back.parts] == ["NoseCone", "BodyTube", "BoatTail"]
    assert back.parts[1].fin.count == 4 and back.parts[1].fin.chord == pytest.approx(5.0)
    assert back.parts[1].fin.airfoil == "Rounded" and back.parts[0].shape == "Von Karman Ogive"
    assert back.parts[2].rear_diameter == pytest.approx(3.2) and back.surface == "Smooth Paint"
    assert all(a in AIRFOILS for a in ("Square", "Rounded", "Biconvex", "Subsonic NACA"))

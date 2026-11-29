"""Barrowman fin CNa and the span solver used for out-of-range fin counts."""

import pytest


def test_barrowman_cna_and_span_solver():
    from or2ras.fins import Trap, barrowman_cna, span_scale_for_cna
    t = Trap(0.05, 0.05, 0.1, 0.0)
    assert barrowman_cna(t, 4, 0.05) == pytest.approx(2 * barrowman_cna(t, 2, 0.05))  # linear in count
    assert barrowman_cna(Trap(0.05, 0.05, 0.0, 0.0), 3, 0.05) == 0.0
    from or2ras.fins import or_count_factor, ras_count_factor
    assert [or_count_factor(n) for n in (3, 4, 8)] == [1, 1, 0.81] and or_count_factor(16) == pytest.approx(0.405)
    assert ras_count_factor(4) == 1 and ras_count_factor(5) == ras_count_factor(8) == 0.875
    for n, m in ((1, 3), (2, 3), (9, 8), (16, 8)):
        f = span_scale_for_cna(t, n, m, 0.05)
        out = barrowman_cna(Trap(0.05, 0.05, 0.1 * f, 0.0), m, 0.05) * ras_count_factor(m)
        assert out == pytest.approx(barrowman_cna(t, n, 0.05) * or_count_factor(n))
        assert f < 1  # 9+ fins: OR's 8-fin cap (0.81) is below RAS's 0.875, so span shrinks a little
    assert span_scale_for_cna(Trap(0.05, 0.05, 0.0, 0.0), 2, 3, 0.05) == pytest.approx((2 / 3) ** 0.5)  # degenerate

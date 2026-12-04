"""Barrowman fin CNa and the two tools' fin-count factors."""

import pytest


def test_barrowman_cna_and_count_factors():
    from or2ras.fins import Trap, barrowman_cna
    t = Trap(0.05, 0.05, 0.1, 0.0)
    assert barrowman_cna(t, 4, 0.05) == pytest.approx(2 * barrowman_cna(t, 2, 0.05))  # linear in count
    assert barrowman_cna(Trap(0.05, 0.05, 0.0, 0.0), 3, 0.05) == 0.0
    from or2ras.fins import or_count_factor, ras_count_factor
    assert [or_count_factor(n) for n in (3, 4, 8)] == [1, 1, 0.81] and or_count_factor(16) == pytest.approx(0.405)
    assert ras_count_factor(4, 2, 2) == 1 and ras_count_factor(5, 4, 2) == ras_count_factor(8, 4, 2) == pytest.approx(0.875)
    # audit M1, probed in RAS 12-02 (R 2 in, any count 5-8): the factor follows the span, 0.875 only at s = 2R
    for s, k in ((0.5, 0.7778), (1, 0.8), (2, 0.8333), (8, 0.9167)):
        assert ras_count_factor(6, s, 2) == pytest.approx(k, abs=1e-4)
    assert ras_count_factor(6, 0, 0) == 1  # no size: no factor rather than a division by zero

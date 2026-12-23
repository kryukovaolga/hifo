"""hfo_detect.sll helpers that the MATLAB references do not reach directly."""

import numpy as np
import pytest

from hfo_detect.sll import edf_index, gausswin, kth_smallest, sll_epochs


@pytest.mark.parametrize("seed", range(5))
def test_kth_smallest_in_blocks_equals_sort(seed):
    """Block by block (histograms) = sort(x)(k), also with many ties and a heavy tail."""
    rng = np.random.default_rng(seed)
    x = np.concatenate([rng.exponential(1, 50_000) ** 3, np.zeros(5_000), np.full(3_000, 2.5)])
    rng.shuffle(x)
    s = np.sort(x)
    for k in (1, 2, 5_000, 5_001, 30_000, len(x) - 1, len(x)):
        assert kth_smallest(x, k, chunk=997) == s[k - 1]
        assert kth_smallest(x, k, chunk=len(x)) == s[k - 1]


def test_kth_smallest_all_equal():
    assert kth_smallest(np.full(10_000, 3.0), 4_000, chunk=100) == 3.0


def test_edf_index_matches_matlab_rule():
    """find((1:n)'/n <= p, 1, 'last')."""
    for n in (1, 7, 40, 120_001, 480_001):
        for p in (0.5, 0.975, 0.99, 0.995, 0.999999, 1.0):
            expected = np.flatnonzero(np.arange(1, n + 1) / n <= p)
            assert edf_index(n, p) == (expected[-1] + 1 if expected.size else 0)


def test_gausswin_and_epochs():
    w = gausswin(6, 5.25)                      # MATLAB: gausswin(6, 5.25)
    assert np.allclose(w, [1.0348542111093753e-06, 0.0070041671493624221, 0.57622907367179987,
                           0.57622907367179987, 0.0070041671493624221, 1.0348542111093753e-06],
                       rtol=1e-15)
    assert sll_epochs(100, 30) == [(0, 30), (30, 60), (60, 90)]    # round(100/30) = 3; tail 91..99
    assert sll_epochs(100, 40) == [(0, 40), (40, 80), (80, 99)]    # round(2.5) = 3, last clamped

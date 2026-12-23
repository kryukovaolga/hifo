"""Unit tests for the MATLAB re-implementations (expected values worked out from MATLAB semantics)."""

import numpy as np
import pytest
from scipy import signal

from hfo_detect.detectors import estimate_nb_cycles
from hfo_detect.filters import _filtfilt, fir1
from hfo_detect.matlab import buffer_nodelay, findpeaks_locs, movmean_movstd, num2str, num2str_int_row


def test_findpeaks_plateau_takes_first_sample_and_skips_endpoints():
    y = np.array([5, 1, 3, 3, 1, 2, 0, 4])
    assert findpeaks_locs(y).tolist() == [2, 5]


def test_findpeaks_min_height_is_strict():
    y = np.array([0, 1, 0, 2, 0])
    assert findpeaks_locs(y, min_height=1).tolist() == [3]


@pytest.mark.parametrize("k", [1, 2, 3, 4, 7, 10])
def test_movmean_movstd_match_bruteforce(k):
    rng = np.random.default_rng(0)
    x = rng.normal(size=25)
    mu, sd = movmean_movstd(x, k)
    before = k // 2 if k % 2 == 0 else (k - 1) // 2
    after = k // 2 - 1 if k % 2 == 0 else (k - 1) // 2
    for i in range(x.size):
        w = x[max(i - before, 0):min(i + after, x.size - 1) + 1]
        assert mu[i] == pytest.approx(w.mean())
        assert sd[i] == pytest.approx(w.std(ddof=1) if w.size > 1 else 0.0)


def test_buffer_nodelay():
    assert buffer_nodelay(10, 4) == [(0, 4), (4, 8), (8, 10)]
    assert buffer_nodelay(10, 9) == [(0, 9), (9, 10)]


def test_num2str():
    assert num2str(4000.0) == "4000"
    assert num2str(368641 / 2048) == "180.0005"
    assert num2str_int_row([302076, 302164]) == "302076  302164"
    assert num2str_int_row([8981, 9085]) == "8981  9085"
    assert num2str_int_row([999, 1005]) == "999  1005"


def test_fir1_is_unit_gain_at_band_centre():
    b = fir1(120, (100 / 2000, 800 / 2000))
    w, h = signal.freqz(b, worN=[np.pi * (450 / 2000)])
    assert abs(h[0]) == pytest.approx(1.0, abs=1e-12)
    assert np.allclose(b, b[::-1])


def test_filtfilt_matches_fieldtrip_reflection():
    """FieldTrip filtfilt.m: odd reflection of 3*(n-1) samples, steady-state initial conditions."""
    rng = np.random.default_rng(1)
    x = rng.normal(size=500)
    b = fir1(20, (0.1, 0.4))
    n = len(b)
    lr = 3 * (n - 1)
    v = np.concatenate([2 * x[0] - x[lr:0:-1], x, 2 * x[-1] - x[-2:-lr - 2:-1]])
    si = np.cumsum(b[::-1])[::-1][1:]  # b - kdc*a, reversed cumsum, first element dropped
    v = signal.lfilter(b, 1, v, zi=si * v[0])[0]
    v = signal.lfilter(b, 1, v[::-1], zi=si * v[-1])[0][::-1]
    assert np.allclose(_filtfilt(b, np.array([1.0]), x), v[lr:lr + x.size])


def test_estimate_nb_cycles_on_sine():
    fs, f = 4000, 200
    v = np.sin(2 * np.pi * f * np.arange(100) / fs)
    nb, avg = estimate_nb_cycles(v, fs)
    assert avg == pytest.approx(f)
    assert nb == pytest.approx(100 / (fs / f))


def test_zscore_single_sample_is_zero():
    from hfo_detect.matlab import zscore
    assert zscore(np.array([3.0])).tolist() == [0.0]
    assert zscore(np.array([1.0, 2.0, 3.0])).tolist() == [-1.0, 0.0, 1.0]


def test_lean_filtfilt_and_envelope_equal_scipy():
    from hfo_detect.filters import envelope
    rng = np.random.default_rng(2)
    for n in (1001, 1000):
        x = rng.normal(size=n)
        b = fir1(30, (0.1, 0.4))
        assert np.array_equal(_filtfilt(b, np.array([1.0]), x),
                              signal.filtfilt(b, [1.0], x, padtype="odd", padlen=90))
        assert np.array_equal(envelope(x), np.abs(signal.hilbert(x)))


def test_moving_zscore_equals_movmean_movstd():
    from hfo_detect.matlab import moving_zscore
    x = np.random.default_rng(3).normal(size=3000)
    mu, sd = movmean_movstd(x, 999)
    assert np.array_equal(moving_zscore(x, 999), (x - mu) / sd)

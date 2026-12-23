"""Scratch arrays on a byte store (scratch.py) must behave like the memory maps they replace.

The block code is run twice, with np.memmap scratch arrays (native default) and with
ScratchArray on plain files (as in the browser, where OPFS handles replace the files):
the results must be bit-identical, not just close.
"""

import numpy as np
import pytest

from hfo_detect import blocked
from hfo_detect.detectors import detect_hilbert_blocked
from hfo_detect.scratch import FileStore, ScratchArray


@pytest.fixture
def pair(tmp_path):
    rng = np.random.default_rng(0)
    ref = rng.normal(size=1000)
    a = ScratchArray(FileStore(tmp_path / "a", ref.nbytes), ref.size)
    a[:] = ref
    yield ref, a
    a.store.close()


def test_read_access(pair):
    ref, a = pair
    assert len(a) == len(ref)
    np.testing.assert_array_equal(np.asarray(a), ref)
    assert a[0] == ref[0] and a[-1] == ref[-1] and a[517] == ref[517]
    v = a[100:900]                        # lazy view, sliced again
    assert isinstance(v, ScratchArray) and len(v) == 800
    np.testing.assert_array_equal(np.asarray(v[50:60]), ref[150:160])
    np.testing.assert_array_equal(np.asarray(v[-5:]), ref[895:900])
    np.testing.assert_array_equal(np.asarray(a[990:2000]), ref[990:])  # clipped like numpy
    np.testing.assert_array_equal(np.array(a[10:20][::-1]), ref[10:20][::-1])
    np.testing.assert_array_equal(a[3:30:4], ref[3:30:4])
    np.testing.assert_array_equal(a[30:3:-3], ref[30:3:-3])
    np.testing.assert_array_equal(np.asarray(v, dtype=np.float64), ref[100:900])


def test_gather(pair):
    ref, a = pair
    n = len(ref)
    idx = np.arange(900, 1150) % n                      # circular, as envelope_blocked
    np.testing.assert_array_equal(a[idx], ref[idx])
    i = np.arange(0, 300)
    hi = np.minimum(i + 499, n - 1) + 1                 # clipped, as _moving_stats
    lo = np.maximum(i - 500, 0)
    np.testing.assert_array_equal(a[hi[hi < n]], ref[hi[hi < n]])
    np.testing.assert_array_equal(a[lo], ref[lo])
    np.testing.assert_array_equal(a[np.array([5, 999, 0, 5])], ref[[5, 999, 0, 5]])


def test_write_access(pair):
    ref, a = pair
    ref = ref.copy()
    a[3] = 1.5; ref[3] = 1.5
    a[-1] = 2.5; ref[-1] = 2.5
    a[10:20] = np.arange(10.0); ref[10:20] = np.arange(10.0)
    a[20:25] = 7.0; ref[20:25] = 7.0
    v = a[100:900]
    v[0:10] = -1.0; ref[100:110] = -1.0
    a[200:300] += 0.25; ref[200:300] += 0.25
    v[300:400] += 1.0; ref[400:500] += 1.0
    a[0] = a[1] = 9.0; ref[0] = ref[1] = 9.0
    np.testing.assert_array_equal(np.asarray(a), ref)
    with pytest.raises(ValueError):
        a[0:3] = np.zeros(4)


def _run_blocked(signal, srate, **kw):
    return detect_hilbert_blocked(lambda s, e: signal[s:e], signal.size, srate, block=6000,
                                  margin=4000, **kw)


@pytest.mark.parametrize("notch", [False, True])
@pytest.mark.parametrize("avg_method", ["mov", "epoch"])
def test_blocked_identical_with_file_store(tmp_path, monkeypatch, notch, avg_method):
    rng = np.random.default_rng(1)
    srate = 2000.0
    t = np.arange(40000) / srate
    x = rng.normal(size=t.size)
    for c in rng.integers(1000, t.size - 1000, 30):    # bursts at 150 Hz
        x[c - 60:c + 60] += 6 * np.sin(2 * np.pi * 150 * t[:120]) * np.hanning(120)
    kw = dict(bpfreq=(80, 250), notch=notch, notch_freq=50, epoch=7.0, z_thresh=3,
              peak_thresh=4, nocycle_thresh=3 if avg_method == "mov" else None,
              dur_thresh=None if avg_method == "mov" else 0.01, avg_method=avg_method)
    ref = _run_blocked(x, srate, tmp_dir=tmp_path, **kw)
    monkeypatch.setattr(blocked.Workspace, "store_factory",
                        staticmethod(lambda name, nbytes: FileStore(tmp_path / f"{name}.bin", nbytes)))
    got = _run_blocked(x, srate, tmp_dir=tmp_path, **kw)
    assert len(ref) > 5
    for field in ("location", "no_cycles", "peak_zscore", "avg_freq"):
        np.testing.assert_array_equal(getattr(got, field), getattr(ref, field))
    assert not list(tmp_path.glob("*.bin"))             # stores removed after use


@pytest.mark.parametrize("n,k", [(1000, 101), (1000, 100), (1000, 999), (1000, 1000),
                                 (5000, 1234), (7, 3), (2, 2)])
def test_moving_zscore_stream_identical(n, k):
    """z computed while reading (block processing) = stored moving z-score, bit for bit."""
    from hfo_detect.matlab import moving_zscore, moving_zscore_stream
    x = np.abs(np.random.default_rng(n + k).normal(size=n)) * 3
    shift = float(x.mean())
    ref = moving_zscore(x, k, shift=shift, chunk=97)
    for chunk, req in [(13, 50), (1000, 1000), (64, 7), (3, 1)]:
        get = moving_zscore_stream(x, k, shift=shift, chunk=chunk)
        got = np.concatenate([get(s, min(s + req, n)) for s in range(0, n, req)])
        np.testing.assert_array_equal(got, ref)

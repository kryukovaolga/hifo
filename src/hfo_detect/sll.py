"""SLL detector (Short Line Length): HFOApp's Functions/HFOAutoDetectorSLL.m, from RippleLab.

1. optional spectral equalization of the raw signal (external/ripplelab/f_EqualizerFreqFilter.m),
   then band-pass (and notch) as the Hilbert detector, without the envelope;
2. line length: |difference| of the filtered signal, moving mean over window_ms, centred, x10;
   multiplied at both ends by half a Gaussian window (1 % of the recording);
3. threshold per epoch: the value at the `percentile` of the epoch's empirical distribution
   (wafo's edfcnd, method 3);
4. events: runs at or above the threshold longer than min_dur_ms. PeakZscore = the highest
   line length in the event (not a z-score, as HFOApp).

HFOApp's details kept: the epochs are round(n / epoch) windows of epoch + 1 samples (each
overlapping the next by one sample, which takes the next threshold); samples after the last
epoch keep threshold 0, so they are all above it; the cycles of an event are counted on the
filtered signal shifted by one sample (HFOApp prepends its first sample before the line
length and indexes that vector with the event's samples).

The same code serves whole signals (arrays) and block processing (memory-mapped arrays);
the equalization needs the whole signal in memory.
"""

from __future__ import annotations

import numpy as np

from .blocked import Workspace, hfo_filt_data_blocked
from .detectors import Events, estimate_nb_cycles, find_clusters
from .filters import hfo_filt_data
from .matlab import mround


def gausswin(n: int, alpha: float) -> np.ndarray:
    """MATLAB gausswin(n, alpha)."""
    if n <= 1:
        return np.ones(max(n, 0))
    k = np.arange(n, dtype=np.float64)
    return np.exp(-2 * (alpha * (k - (n - 1) / 2) / (n - 1)) ** 2)


def edge_window(n: int) -> tuple[np.ndarray, np.ndarray]:
    """The two ends of HFOAutoDetectorSLL.m's edge window (ones in between): a Gaussian of
    round(1 % of n) samples split after its (first) maximum."""
    g = gausswin(int(mround(n * 0.01)), 5.25)
    if g.size == 0:
        raise ValueError("recording too short for the SLL detector (under 50 samples)")
    c = int(np.argmax(g))
    return g[:c + 1], g[c + 1:]


def line_length(x, n: int, w: int, out, chunk: int):
    """v_Energy of HFOAutoDetectorSLL.m: 10 * filter(ones(1,w),1,|diff([x(1); x])|)/w shifted by
    ceil(w/2)-1 (last samples 0), times the edge window. out: array of length n."""
    h = (w + 1) // 2
    left, right = edge_window(n)
    for s in range(0, n, chunk):
        e = min(s + chunk, n)
        j0, j1 = s + h - 1, min(e + h - 1, n)            # filter outputs needed: j0 .. j1-1
        m = max(j1 - j0, 0)
        if m:
            lo = max(j0 - w + 1, 0)                      # |diff| samples lo .. j1-1
            xs = np.asarray(x[max(lo - 1, 0):j1], dtype=np.float64)
            d = np.abs(np.diff(xs)) if lo > 0 else np.concatenate([[0.0], np.abs(np.diff(xs))])
            if lo > j0 - w + 1:                          # before the first sample: zeros
                d = np.concatenate([np.zeros(lo - (j0 - w + 1)), d])
            out[s:s + m] = 10 * (np.convolve(d, np.ones(w), mode="valid") / w)
        if e > s + m:
            out[s + m:e] = 0.0
    for a, win in ((0, left), (n - right.size, right)):     # the edges, in place
        out[a:a + win.size] = np.asarray(out[a:a + win.size], dtype=np.float64) * win
    return out


def kth_smallest(x, k: int, chunk: int) -> float:
    """The k-th smallest value (1-based) of an array-like, as sort(x)(k), reading it block by
    block when it is longer than chunk: histograms narrow the value range until what is left
    fits in one block."""
    n = len(x)
    if n <= chunk:
        return float(np.partition(np.asarray(x, dtype=np.float64), k - 1)[k - 1])
    lo, hi = np.inf, -np.inf
    for s in range(0, n, chunk):
        a = np.asarray(x[s:s + chunk], dtype=np.float64)
        lo, hi = min(lo, float(a.min())), max(hi, float(a.max()))
    below, bins = 0, 4096                        # below: values < lo
    while lo < hi:
        edges = np.linspace(lo, hi, bins + 1)
        counts = np.zeros(bins, dtype=np.int64)
        for s in range(0, n, chunk):
            a = np.asarray(x[s:s + chunk], dtype=np.float64)
            a = a[(a >= lo) & (a <= hi)]
            counts += np.bincount(np.searchsorted(edges[1:-1], a, side="right"), minlength=bins)
        j = int(np.searchsorted(np.cumsum(counts), k - below))      # first bin reaching k
        below += int(counts[:j].sum())
        lo, hi = float(edges[j]), (hi if j == bins - 1 else float(np.nextafter(edges[j + 1], -np.inf)))
        if counts[j] <= chunk:
            vals = []
            for s in range(0, n, chunk):
                a = np.asarray(x[s:s + chunk], dtype=np.float64)
                vals.append(a[(a >= lo) & (a <= hi)])
            v = np.concatenate(vals)
            return float(np.partition(v, k - below - 1)[k - below - 1])
    return lo


def edf_index(n: int, p: float) -> int:
    """find((1:n)'/n <= p, 1, 'last') of edfcnd method 3 (1-based; 0 if none)."""
    k = min(max(int(np.floor(p * n)), 0), n)
    while k < n and (k + 1) / n <= p:
        k += 1
    while k > 0 and k / n > p:
        k -= 1
    return k


def sll_epochs(n: int, epoch_len: int) -> list[tuple[int, int]]:
    """HFOAutoDetectorSLL.m's epochs, 0-based inclusive [first, last]: round(n / L) of them,
    the k-th from (k-1)L to (k-1)L + L, the last clamped to n - 1."""
    if epoch_len < 1:
        raise ValueError("epoch shorter than one sample")
    return [((k - 1) * epoch_len, min((k - 1) * epoch_len + epoch_len, n - 1))
            for k in range(1, int(mround(n / epoch_len)) + 1)]


def _thresholds(energy, n, epochs, p, chunk) -> list[tuple[int, int, float]]:
    """Per-sample thresholds as segments [start, stop) (later epochs overwrite the shared
    sample, as HFOApp); after the last epoch, 0."""
    segs: list[tuple[int, int, float]] = []
    for a, b in epochs:
        k = edf_index(b - a + 1, p)
        if k == 0:
            raise ValueError("SLL percentile below the first value of an epoch")
        thr = kth_smallest(energy[a:b + 1], k, chunk)
        if segs:
            s0, _, t0 = segs[-1]
            segs[-1] = (s0, a, t0)
        segs.append((a, b + 1, thr))
    end = segs[-1][1] if segs else 0
    if end < n:
        segs.append((end, n, 0.0))
    return segs


def _events(filt, energy, n, srate, segs, min_dur, chunk, bpfreq) -> Events:
    starts = np.array([s for s, _, _ in segs])
    thrs = np.array([t for _, _, t in segs])

    def get(s, e):                       # energy where >= its threshold, else -1 (energy >= 0)
        en = np.asarray(energy[s:e], dtype=np.float64)
        thr = thrs[np.searchsorted(starts, np.arange(s, e), side="right") - 1]
        return np.where(en >= thr, en, -1.0)

    on, off, peak = find_clusters(get, [(0, n)], 0.0, chunk)
    keep = (off - on + 1) > min_dur
    loc, cyc, freq, pk = [], [], [], []
    for a, b, m in zip(on[keep].tolist(), off[keep].tolist(), peak[keep].tolist()):
        # HFOApp counts the cycles on [x(1); x](a:b): the filtered signal one sample earlier
        seg = np.asarray(filt[max(a - 1, 0):b], dtype=np.float64)
        if a == 0:
            seg = np.concatenate([seg[:1], seg])
        nb, f = estimate_nb_cycles(seg, srate)
        loc.append((a + 1, b + 1))
        cyc.append(nb)
        freq.append(f)
        pk.append(m)
    return Events(location=np.array(loc, dtype=np.int64).reshape(-1, 2), no_cycles=np.array(cyc),
                  peak_zscore=np.array(pk), avg_freq=np.array(freq),
                  bpfreq=(float(bpfreq[0]), float(bpfreq[1])))


def equalize(v: np.ndarray, srate: float, band) -> np.ndarray:
    """f_EqualizerFreqFilter(v, srate, 1, band) of RippleLab: in the band, the log spectrum
    minus its straight-line fit (log-log), joined to the rest of the spectrum; phase kept."""
    y = np.asarray(v, dtype=np.float64)
    n0 = y.size
    if n0 % 2 == 0:
        y = y[:-1]
    m = y.size
    spec = np.fft.fft(y)[:m // 2 + 1]
    freq = (srate / 2) * np.linspace(0, 1, spec.size)
    with np.errstate(divide="ignore"):
        log_y = np.log10(np.abs(spec))
    log_f = np.log10(freq + (freq[1] - freq[0]))
    ind = []
    for lim in band:
        i = np.flatnonzero(freq >= lim)
        i = int(i[0]) if i.size else freq.size - 1
        if i > 0 and abs(lim - freq[i - 1]) < abs(lim - freq[i]):
            i -= 1
        ind.append(i)
    i1, i2 = ind[0], ind[-1]
    ly, lf = log_y[i1:i2 + 1], log_f[i1:i2 + 1]
    if not np.all(np.isfinite(ly)):
        raise ValueError("SLL equalization: zero in the spectrum of the band")
    resid = ly - np.polyval(np.polyfit(lf, ly, 1), lf)
    pol = log_y.copy()
    pol[i1:i2 + 1] = resid
    K = pol.size
    for c, cur in enumerate((i1, i2 + 1)):          # 0-based; MATLAB s_CurrentFreqLim = cur + 1
        if cur == 0:
            continue
        if cur + 1 >= K:
            break
        first = 0 if c == 0 else i1
        last = i2 if c == 0 else K - 1
        dis = min(cur - first, last - cur)
        dis = max(1, int(mround(dis * 0.01)))
        mean1 = pol[cur - dis:cur].mean()
        pol[cur:last + 1] = pol[cur:last + 1] - pol[cur:cur + dis + 1].mean()
        pol[cur:last + 1] = pol[cur:last + 1] + mean1
    half = (10.0 ** pol) * np.exp(1j * np.angle(spec))
    full = np.concatenate([half, np.conj(half[::-1])])
    full[0] = full[0].real
    full = full[:m]
    out = np.zeros(n0)
    out[:m] = np.fft.ifft(full).real
    if m < n0:
        out[-1] = out[-3:-1].mean()
    return out


def _samples(srate, epoch, n, window_ms, min_dur_ms):
    w = int(mround(window_ms / 1000 * srate))
    epoch_len = n if epoch is None else int(mround(epoch * srate))
    return w, int(mround(min_dur_ms / 1000 * srate)), sll_epochs(n, epoch_len)


def detect_sll(v: np.ndarray, srate: float, *, bpfreq, bptype="fir", notch=False, notch_freq=60,
               notch_type="fir", notch_bandwidth=4, epoch: float | None, window_ms=5,
               percentile=97.5, min_dur_ms=12, equalize_spectrum=False) -> Events:
    """HFOAutoDetectorSLL.m, whole signal in memory. epoch in seconds (None: one epoch)."""
    n = v.size
    w, min_dur, epochs = _samples(srate, epoch, n, window_ms, min_dur_ms)
    x = equalize(v, srate, bpfreq) if equalize_spectrum else v
    filt, _ = hfo_filt_data(x, srate, tuple(bpfreq), bptype, notch, notch_freq, notch_type,
                            notch_bandwidth, with_envelope=False)
    del v, x
    chunk = max(n, 1)
    energy = line_length(filt, n, w, np.empty(n), chunk)
    segs = _thresholds(energy, n, epochs, percentile / 100, chunk)
    return _events(filt, energy, n, srate, segs, min_dur, chunk, bpfreq)


def detect_sll_blocked(read, n: int, srate: float, *, block: int, margin: int, tmp_dir=None,
                       bpfreq, bptype="fir", notch=False, notch_freq=60, notch_type="fir",
                       notch_bandwidth=4, epoch: float | None, window_ms=5, percentile=97.5,
                       min_dur_ms=12, equalize_spectrum=False) -> Events:
    """Same as detect_sll, for signals that do not fit in memory (scratch files in tmp_dir).
    The equalization needs the whole signal: refused here."""
    if equalize_spectrum:
        raise ValueError("SLL equalization needs the whole recording in memory: "
                         "use processing mode 'whole', or turn equalization off")
    w, min_dur, epochs = _samples(srate, epoch, n, window_ms, min_dur_ms)
    with Workspace(tmp_dir) as ws:
        filt, _ = hfo_filt_data_blocked(read, n, srate, ws, block, margin, bpfreq, bptype, notch,
                                        notch_freq, notch_type, notch_bandwidth, with_envelope=False)
        energy = line_length(filt, n, w, ws.array("energy", n), block)
        segs = _thresholds(energy, n, epochs, percentile / 100, block)
        return _events(filt, energy, n, srate, segs, min_dur, block, bpfreq)

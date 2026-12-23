"""MNI detector (Zelmann et al. 2012): HFOApp's Functions/HFOAutoDetectorMNI.m, from RippleLab.

1. band-pass (and notch) as the Hilbert detector, without the envelope; RMS over 2 ms;
2. baseline: windows of the filtered signal (baseline_window_ms, shifted by baseline_shift of
   a window) whose wavelet entropy of the autocorrelation is below baseline_thresh times the
   entropy of white noise (median over 100 segments of uniform random numbers);
3. threshold: with at least baseline_min_s of baseline per minute of recording, per `epoch`
   inside the baseline, the RMS at `percentile` of a gamma distribution fitted to it
   (freetb4matlab's fb_gamfit, a simplex search); otherwise (continuous high-frequency
   activity), per chf_epoch_s, an iterative gamma fit (MATLAB's gamfit) at chf_percentile,
   removing long supra-threshold runs;
4. events: runs of RMS at or above the threshold longer than min_dur_ms; runs less than
   min_gap_ms apart joined. PeakZscore = the highest RMS of the event (not a z-score).

HFOApp's details kept: samples with no threshold window keep threshold 0 (so they are all
above it); the random numbers are MATLAB's (rand after rng(seed, 'twister'), seed 0 =
MATLAB's default), drawn channel after channel as in one HFOApp run; the entropy is
computed from the spectrum of the autocorrelation (|FFT|^2 of the window), which is what
the wavelet energies of HFOSpectrogram.m sum to.
"""

from __future__ import annotations

import numpy as np
from scipy import optimize, special

from .blocked import Workspace, hfo_filt_data_blocked
from .detectors import Events, estimate_nb_cycles, find_clusters
from .filters import hfo_filt_data
from .matlab import mround
from .ste import _merge, rms_centered


# ---- MATLAB's random numbers ---------------------------------------------------------------
def matlab_rand(seed: int) -> np.random.RandomState:
    """A generator whose random_sample() gives MATLAB's rand after rng(seed, 'twister')
    (Mersenne Twister seeded with init_genrand; MATLAB's seed 0 is 5489)."""
    s = 5489 if seed == 0 else int(seed)
    mt = np.empty(624, dtype=np.uint64)
    mt[0] = s & 0xFFFFFFFF
    for i in range(1, 624):
        prev = int(mt[i - 1])
        mt[i] = (1812433253 * (prev ^ (prev >> 30)) + i) & 0xFFFFFFFF
    r = np.random.RandomState()
    r.set_state(("MT19937", mt.astype(np.uint32), 624))
    return r


# ---- wavelet entropy (HFOSpectrogram.m) --------------------------------------------------------
def _entropy_weights(nseg: int, srate: float, foi: np.ndarray) -> np.ndarray:
    """Weights G (frequencies x half spectrum) so that the wavelet energy of each frequency of
    HFOSpectrogram(xcorr(x), srate, foi, 3 cycles) is proportional to |fft(x, 2n-1)|^4 @ G.T."""
    m = 2 * nseg - 1
    half = m // 2 + 1
    w = np.linspace(0, 2 * np.pi, m + 1)[:half] * srate
    g = np.empty((foi.size, half))
    for i, f in enumerate(foi):
        sd = (1 / f) * 3
        win = np.exp(-0.5 * (w - 2 * np.pi * f) ** 2 * sd ** 2)
        g[i] = win ** 2 / np.sum(win ** 2) / sd
    return g


def _entropies(segments: np.ndarray, g: np.ndarray) -> np.ndarray:
    """Wavelet entropy of the autocorrelation of each row."""
    nseg = segments.shape[1]
    p4 = np.abs(np.fft.rfft(segments, 2 * nseg - 1, axis=1)) ** 4
    e = p4[:, :g.shape[1]] @ g.T
    with np.errstate(divide="ignore", invalid="ignore"):
        p = e / e.sum(axis=1, keepdims=True)
        return -np.sum(p * np.log(p), axis=1)


def _baseline_runs(filt, n, srate, bpfreq, seg_ms, shift, thresh, seed, channel_index,
                   chunk) -> list[tuple[int, int]]:
    """The baseline of HFOAutoDetectorMNI.m as runs, 0-based inclusive."""
    nseg = int(mround(seg_ms / 1000 * srate))
    lo, hi = float(bpfreq[0]), float(bpfreq[1])
    nfreq = int(np.floor((hi - lo) / 5 + 1e-10)) + 1              # numel(lo:5:hi)
    foi = np.linspace(lo, hi, nfreq)
    g = _entropy_weights(nseg, srate, foi)
    rng = matlab_rand(seed)
    rng.random_sample(channel_index * 100 * nseg)                 # the channels before this one
    noise = np.stack([rng.random_sample(nseg) for _ in range(100)])
    we_max = float(np.median(_entropies(noise, g)))

    step = int(mround(nseg * shift))
    starts = np.arange(0, n, step)
    starts = starts[starts + nseg - 1 <= n - 1]
    runs: list[tuple[int, int]] = []
    per = max(1, chunk // max(step, 1))                           # windows per batch
    for k in range(0, starts.size, per):
        st = starts[k:k + per]
        a, b = int(st[0]), int(st[-1]) + nseg
        x = np.asarray(filt[a:b], dtype=np.float64)
        idx = (st - a)[:, None] + np.arange(nseg)[None, :]
        we = _entropies(x[idx], g)
        for s in st[we < thresh * we_max].tolist():
            e = s + nseg - 1
            if runs and s <= runs[-1][1] + 1:
                runs[-1] = (runs[-1][0], max(runs[-1][1], e))
            else:
                runs.append((s, e))
    return runs


# ---- gamma fits ---------------------------------------------------------------------------------
def _nmsmax(fun, x0: float) -> float:
    """freetb4matlab's nmsmax (Nelder-Mead simplex, maximization) for one variable, with its
    default options (tolerance 1e-3 on the relative simplex size)."""
    def order(V, f):
        j = np.argsort(np.array(f), kind="stable")[::-1]
        return [V[i] for i in j], [f[i] for i in j]
    V = [x0, x0 + 1.0]                       # alpha(1) = scale/(n*sqrt(2))*(sqrt(n+1)-1+n) = 1
    f = [fun(V[0]), fun(V[1])]
    V, f = order(V, f)
    while True:
        if abs(V[1] - V[0]) / max(1.0, abs(V[0])) <= 1e-3:
            break
        vbar = V[0]
        vr = 2 * vbar - V[1]
        fr = fun(vr)
        vk, fk = vr, fr
        if fr > f[0]:                        # f(n) = f(1) for n = 1
            ve = 2 * vr - vbar
            fe = fun(ve)
            if fe > f[0]:
                vk, fk = ve, fe
        else:
            vt, ft = V[1], f[1]
            if fr > ft:
                vt, ft = vr, fr
            vc = 0.5 * vt + 0.5 * vbar
            fc = fun(vc)
            if fc > f[0]:
                vk, fk = vc, fc
            else:
                vk = (V[0] + V[1]) / 2
                fk = fun(vk)
        V[1], f[1] = vk, fk
        V, f = order(V, f)
    return V[0]


def _fb_loglike(x: np.ndarray, a: float, b: float) -> float:
    """sum(log(fb_gampdf(x, a, b))) (freetb4matlab / Octave gampdf)."""
    if not (a > 0 and b > 0):
        return np.nan
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        pdf = np.zeros_like(x)
        pos = x > 0
        if a <= 1:
            pdf[pos] = x[pos] ** (a - 1) * np.exp(-x[pos] / b) / special.gamma(a) / b ** a
        else:
            pdf[pos] = np.exp(-a * np.log(b) + (a - 1) * np.log(x[pos]) - x[pos] / b - special.gammaln(a))
        return float(np.sum(np.log(pdf)))


def fb_gamfit(x: np.ndarray) -> tuple[float, float]:
    """freetb4matlab's fb_gamfit: shape by nmsmax from 1, scale = mean / shape."""
    avg = np.float64(np.mean(x))

    def scale(a):                        # 1 / (a / avg) with MATLAB's arithmetic (a = 0: Inf)
        with np.errstate(divide="ignore", invalid="ignore"):
            return float(np.float64(1) / (np.float64(a) / avg))
    a = _nmsmax(lambda a: _fb_loglike(x, a, scale(a)), 1.0)
    return a, scale(a)


def matlab_gamfit(x: np.ndarray) -> tuple[float, float]:
    """MATLAB's gamfit (Statistics toolbox), uncensored: maximum likelihood; with zeros in the
    data, the method-of-moments estimate (as gamfit does, with a warning)."""
    n = x.size
    scalex = float(np.sum(x)) / n
    if scalex < np.finfo(float).tiny:
        return np.nan, 0.0
    xs = x / scalex
    s2 = float(np.sum((xs - 1) ** 2)) / n
    if s2 <= 100 * np.spacing(1.0):
        return np.inf, 0.0
    s2 = s2 * n / (n - 1)
    ahat, bhat = 1 / s2, s2
    if np.any(xs == 0):
        return ahat, bhat * scalex
    const = float(np.sum(np.log(xs))) / n

    def lkeqn(a):
        return -const - np.log(a) + special.psi(a)
    if lkeqn(ahat) > 0:
        upper, lower = ahat, 0.5 * ahat
        while lkeqn(lower) > 0:
            upper, lower = lower, 0.5 * lower
    else:
        lower, upper = ahat, 2 * ahat
        while lkeqn(upper) < 0:
            lower, upper = upper, 2 * upper
    a = optimize.brentq(lkeqn, lower, upper, xtol=1e-300, rtol=4 * np.finfo(float).eps)
    return a, (1 / a) * scalex


def _gamcdf(x: np.ndarray, a: float, b: float) -> np.ndarray:
    out = np.zeros_like(x)
    pos = x > 0
    out[pos] = special.gammainc(a, x[pos] / b)
    return out


def _last_le(v: np.ndarray, p: float) -> int:
    i = np.flatnonzero(v <= p)
    return int(i[-1]) if i.size else -1


def _last_cdf_le(sec: np.ndarray, a: float, b: float, p: float) -> int:
    """find(gamcdf(sec, a, b) <= p, 1, 'last') - 1 for sorted sec, without the CDF of every
    value: a binary search (the CDF grows with x), then the full rule on a window around the
    result, which makes it exact even if rounding made the CDF not quite monotonic there."""
    n = sec.size
    lo, hi = 0, n                        # the first index with cdf > p is in [lo, hi]
    while lo < hi:
        mid = (lo + hi) // 2
        if _gamcdf(sec[mid:mid + 1], a, b)[0] <= p:
            lo = mid + 1
        else:
            hi = mid
    s, e = max(lo - 64, 0), min(lo + 64, n)
    i = _last_le(_gamcdf(sec[s:e], a, b), p)
    if i >= 0:
        return s + i
    return _last_le(_gamcdf(sec[:s], a, b), p) if s else -1


# ---- thresholds -----------------------------------------------------------------------------------
def _pos_baseline(rms, n, runs, win, p) -> list[tuple[int, int, float]]:
    segs = []
    starts = [s for a, b in runs for s in range(a, b + 1, win)]
    for s in starts:
        e = s + win - 1
        if e > n - 1:
            continue
        sec = np.sort(np.asarray(rms[s:e + 1], dtype=np.float64))
        a, b = fb_gamfit(sec)
        i = _last_cdf_le(sec, a, b, p)
        if i < 0:
            raise ValueError("MNI: no RMS value below the threshold percentile in a baseline epoch")
        segs.append((s, e + 1, float(sec[i])))
    return segs


def _neg_baseline(rms, n, win, p, min_win) -> list[tuple[int, int, float]]:
    segs = []
    for s in range(0, n, win):
        e = s + win - 1
        if e > n - 1:
            continue
        sec = np.sort(np.asarray(rms[s:e + 1], dtype=np.float64))
        last = float(sec.max())
        while True:
            if np.sum(np.abs(sec)) == 0:
                break
            a, b = matlab_gamfit(sec)
            i = _last_cdf_le(sec, a, b, p)
            if i < 0:
                break
            new = float(sec[i])
            over = np.concatenate([[0], (sec >= new).astype(np.int8), [0]])
            d = np.diff(over)
            up, down = np.flatnonzero(d == 1), np.flatnonzero(d == -1) - 1
            sel = (down - up) > min_win
            if not sel.any():
                break
            runs = list(zip(up[sel].tolist(), down[sel].tolist()))
            if len(runs) == 1 and runs[0][1] == sec.size - 1:
                # one run at the top (always, sec being sorted): zeroing it and sorting puts
                # the zeros first, then the other values, still in order
                u, w = runs[0]
                sec = np.concatenate([np.zeros(w - u + 1), sec[:u]])
            else:
                for u, w in runs:
                    sec[u:w + 1] = 0
                    sec.sort()
            last = new
        segs.append((s, e + 1, last))
    return segs


def _overwrite(segs, n) -> tuple[np.ndarray, np.ndarray]:
    """Per-sample thresholds from windows assigned in order (later ones overwrite), 0 elsewhere,
    as piecewise-constant pieces (starts, values)."""
    bounds = sorted({0, n} | {s for s, _, _ in segs} | {e for _, e, _ in segs})
    starts = np.array(bounds[:-1], dtype=np.int64)
    vals = np.zeros(starts.size)
    for s, e, t in segs:                          # in order: the last one wins
        i0, i1 = np.searchsorted(starts, s), np.searchsorted(starts, e)
        vals[i0:i1] = t
    return starts, vals


# ---- detector -----------------------------------------------------------------------------------
def _detect(filt, n, srate, chunk, rms, *, bpfreq, epoch, chf_epoch_s, chf_percentile,
            min_dur_ms, min_gap_ms, percentile, baseline_window_ms, baseline_shift,
            baseline_thresh, baseline_min_s, seed, channel_index) -> Events:
    runs = _baseline_runs(filt, n, srate, bpfreq, baseline_window_ms, baseline_shift,
                          baseline_thresh, seed, channel_index, chunk)
    min_win = (min_dur_ms / 1000) * srate
    if sum(b - a + 1 for a, b in runs) >= (baseline_min_s / 60) * n:
        segs = _pos_baseline(rms, n, runs, int(mround(epoch * srate)), percentile / 100)
    else:
        segs = _neg_baseline(rms, n, int(mround(chf_epoch_s * srate)), chf_percentile / 100, min_win)
    starts, vals = _overwrite(segs, n)

    def get(s, e):                       # RMS where >= its threshold, else -1 (RMS >= 0)
        r = np.asarray(rms[s:e], dtype=np.float64)
        thr = vals[np.searchsorted(starts, np.arange(s, e), side="right") - 1]
        return np.where(r >= thr, r, -1.0)

    on, off, _ = find_clusters(get, [(0, n)], 0.0, chunk)
    keep = (off - on + 1) > min_win
    ini, end = _merge(on[keep], off[keep] + 1, (min_gap_ms / 1000) * srate)   # end: exclusive
    loc, cyc, freq, pk = [], [], [], []
    for a, e in zip(ini.tolist(), end.tolist()):
        nb, f = estimate_nb_cycles(np.asarray(filt[a:e], dtype=np.float64), srate)
        loc.append((a + 1, e))
        cyc.append(nb)
        freq.append(f)
        pk.append(float(np.max(np.asarray(rms[a:e], dtype=np.float64))))
    return Events(location=np.array(loc, dtype=np.int64).reshape(-1, 2), no_cycles=np.array(cyc),
                  peak_zscore=np.array(pk), avg_freq=np.array(freq),
                  bpfreq=(float(bpfreq[0]), float(bpfreq[1])))


def _rms_window(srate: float) -> int:
    w = int(mround(0.002 * srate))
    return w + 1 if w % 2 == 0 else w


def detect_mni(v: np.ndarray, srate: float, *, bpfreq, bptype="fir", notch=False, notch_freq=60,
               notch_type="fir", notch_bandwidth=4, epoch: float, chf_epoch_s=60,
               chf_percentile=95, min_dur_ms=10, min_gap_ms=10, percentile=99.9999,
               baseline_window_ms=125, baseline_shift=0.5, baseline_thresh=0.67,
               baseline_min_s=5, seed=0, channel_index=0) -> Events:
    """HFOAutoDetectorMNI.m, whole signal in memory. epoch, chf_epoch_s in seconds;
    channel_index: how many channels were analyzed before this one (random numbers)."""
    n = v.size
    filt, _ = hfo_filt_data(v, srate, tuple(bpfreq), bptype, notch, notch_freq, notch_type,
                            notch_bandwidth, with_envelope=False)
    del v
    chunk = max(n, 1)
    rms = rms_centered(filt, n, _rms_window(srate), np.empty(n), chunk)
    return _detect(filt, n, srate, chunk, rms, bpfreq=bpfreq, epoch=epoch, chf_epoch_s=chf_epoch_s,
                   chf_percentile=chf_percentile, min_dur_ms=min_dur_ms, min_gap_ms=min_gap_ms,
                   percentile=percentile, baseline_window_ms=baseline_window_ms,
                   baseline_shift=baseline_shift, baseline_thresh=baseline_thresh,
                   baseline_min_s=baseline_min_s, seed=seed, channel_index=channel_index)


def detect_mni_blocked(read, n: int, srate: float, *, block: int, margin: int, tmp_dir=None,
                       bpfreq, bptype="fir", notch=False, notch_freq=60, notch_type="fir",
                       notch_bandwidth=4, epoch: float, chf_epoch_s=60, chf_percentile=95,
                       min_dur_ms=10, min_gap_ms=10, percentile=99.9999, baseline_window_ms=125,
                       baseline_shift=0.5, baseline_thresh=0.67, baseline_min_s=5, seed=0,
                       channel_index=0) -> Events:
    """Same as detect_mni, for signals that do not fit in memory (scratch files in tmp_dir)."""
    with Workspace(tmp_dir) as ws:
        filt, _ = hfo_filt_data_blocked(read, n, srate, ws, block, margin, bpfreq, bptype, notch,
                                        notch_freq, notch_type, notch_bandwidth, with_envelope=False)
        rms = rms_centered(filt, n, _rms_window(srate), ws.array("rms", n), block)
        return _detect(filt, n, srate, block, rms, bpfreq=bpfreq, epoch=epoch,
                       chf_epoch_s=chf_epoch_s, chf_percentile=chf_percentile,
                       min_dur_ms=min_dur_ms, min_gap_ms=min_gap_ms, percentile=percentile,
                       baseline_window_ms=baseline_window_ms, baseline_shift=baseline_shift,
                       baseline_thresh=baseline_thresh, baseline_min_s=baseline_min_s, seed=seed,
                       channel_index=channel_index)

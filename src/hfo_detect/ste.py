"""STE detector (Short Time Energy, RMS): HFOApp's Functions/HFOAutoDetectorSTE.m, from RippleLab.

1. band-pass (and notch) as the Hilbert detector, without the envelope;
2. RMS of the filtered signal over a centred window (rms_window_ms, made odd in samples);
3. per epoch: runs of RMS above mean + rms_sd_thresh SD of the epoch, longer than
   min_dur_ms; runs closer than min_gap_ms merged;
4. a run is an event if |filtered| has at least min_peaks peaks above mean + peak_sd_thresh SD
   of |filtered| in the epoch.

PeakZscore is not defined for this detector (NaN, as HFOApp). The same code serves whole
signals (arrays) and block processing (memory-mapped arrays read block by block).
"""

from __future__ import annotations

import numpy as np

from .blocked import Workspace, hfo_filt_data_blocked
from .detectors import Events, estimate_nb_cycles, find_clusters
from .filters import hfo_filt_data
from .matlab import findpeaks_locs, mean_std, mround


class _Abs:
    """|x| of an array-like, read slice by slice (for mean_std on memory-mapped arrays)."""

    def __init__(self, x):
        self.x = x

    def __len__(self) -> int:
        return len(self.x)

    def __getitem__(self, key: slice) -> np.ndarray:
        return np.abs(np.asarray(self.x[key], dtype=np.float64))

    def __array__(self, dtype=None, copy=None):
        return self[0:len(self.x)]


def ste_epochs(n: int, epoch_len: int) -> list[tuple[int, int]]:
    """HFOAutoDetectorSTE.m's epochs, 0-based [start, stop): starts 1:L:n, n added when the
    last start is before it, each epoch ending one sample before the next start (so the
    last sample of the recording is in no epoch)."""
    if epoch_len < 1:
        raise ValueError("epoch shorter than one sample")
    starts = list(range(0, n, epoch_len))
    if starts and starts[-1] < n - 1:
        starts.append(n - 1)
    return list(zip(starts[:-1], starts[1:]))


def rms_centered(x, n: int, w: int, out, chunk: int):
    """sqrt(filter(ones(1,w),1,x.^2)/w) shifted by ceil(w/2)-1 (centred for odd w), the last
    ceil(w/2)-1 samples 0: v_RMS of HFOAutoDetectorSTE.m. out: array of length n."""
    h = (w + 1) // 2
    for s in range(0, n, chunk):
        e = min(s + chunk, n)
        j0, j1 = s + h - 1, min(e + h - 1, n)          # filter outputs needed: j0 .. j1-1
        if j1 > j0:
            lo = max(j0 - w + 1, 0)
            seg = np.asarray(x[lo:j1], dtype=np.float64) ** 2
            if lo > j0 - w + 1:                        # before the first sample: zeros
                seg = np.concatenate([np.zeros(lo - (j0 - w + 1)), seg])
            acc = np.convolve(seg, np.ones(w), mode="valid") / w
            out[s:s + (j1 - j0)] = np.sqrt(acc)
        if e > s + (j1 - j0):
            out[s + max(j1 - j0, 0):e] = 0.0
    return out


def _merge(ini: np.ndarray, end: np.ndarray, min_gap: int) -> tuple[np.ndarray, np.ndarray]:
    """The merge loop of HFOAutoDetectorSTE.m, step by step (runs closer than min_gap)."""
    while ini.size > 1:
        idx = (ini[1:] - end[:-1]) < min_gap
        if not idx.any():
            break
        last = end[:-1].copy()
        last[idx] = end[1:][idx]
        end = np.concatenate([last, end[-1:]])
        keep = np.diff(np.concatenate([[-1], end])) != 0
        ini, end = ini[keep], end[keep]
    return ini, end


def _select(filt, rms, n, srate, epochs, chunk, *, bpfreq, rms_sd_thresh, min_dur, min_gap,
            peak_sd_thresh, min_peaks) -> Events:
    rows = []
    for es, ee in epochs:
        m, sd = mean_std(rms[es:ee], chunk)
        thr = np.nextafter(m + rms_sd_thresh * sd, np.inf)     # RMS > threshold
        on, off, _ = find_clusters(lambda s, e: rms[s:e], [(es, ee)], thr, chunk)
        long = (off - on + 1) > min_dur
        ini, end = _merge(on[long], off[long], min_gap)
        if ini.size == 0:
            continue
        pm, psd = mean_std(_Abs(filt[es:ee]), chunk)
        peak_thr = pm + peak_sd_thresh * psd
        for a, b in zip(ini.tolist(), end.tolist()):
            seg = np.abs(np.asarray(filt[a:b + 1], dtype=np.float64))
            if seg.size < 3:
                continue
            npk = findpeaks_locs(seg, min_height=peak_thr).size
            if npk == 0 or npk < min_peaks:
                continue
            rows.append((a, b))
    loc, cyc, freq = [], [], []
    for a, b in rows:
        nb, f = estimate_nb_cycles(np.asarray(filt[a:b + 1], dtype=np.float64), srate)
        loc.append((a + 1, b + 1))
        cyc.append(nb)
        freq.append(f)
    return Events(location=np.array(loc, dtype=np.int64).reshape(-1, 2), no_cycles=np.array(cyc),
                  peak_zscore=np.full(len(loc), np.nan), avg_freq=np.array(freq),
                  bpfreq=(float(bpfreq[0]), float(bpfreq[1])))


def _samples(srate, epoch, n, rms_window_ms, min_dur_ms, min_gap_ms):
    w = int(mround(rms_window_ms / 1000 * srate))
    if w % 2 == 0:
        w += 1
    epoch_len = n if epoch is None else int(mround(epoch * srate))
    return (w, int(mround(min_dur_ms / 1000 * srate)), int(mround(min_gap_ms / 1000 * srate)),
            ste_epochs(n, epoch_len))


def detect_ste(v: np.ndarray, srate: float, *, bpfreq, bptype="fir", notch=False, notch_freq=60,
               notch_type="fir", notch_bandwidth=4, epoch: float | None, rms_window_ms=3,
               rms_sd_thresh=5, min_dur_ms=6, min_gap_ms=10, peak_sd_thresh=3,
               min_peaks=6) -> Events:
    """HFOAutoDetectorSTE.m, whole signal in memory. epoch in seconds (None: one epoch)."""
    n = v.size
    w, min_dur, min_gap, epochs = _samples(srate, epoch, n, rms_window_ms, min_dur_ms, min_gap_ms)
    filt, _ = hfo_filt_data(v, srate, tuple(bpfreq), bptype, notch, notch_freq, notch_type,
                            notch_bandwidth, with_envelope=False)
    del v
    chunk = max(n, 1)
    rms = rms_centered(filt, n, w, np.empty(n), chunk)
    return _select(filt, rms, n, srate, epochs, chunk, bpfreq=bpfreq, rms_sd_thresh=rms_sd_thresh,
                   min_dur=min_dur, min_gap=min_gap, peak_sd_thresh=peak_sd_thresh,
                   min_peaks=min_peaks)


def detect_ste_blocked(read, n: int, srate: float, *, block: int, margin: int, tmp_dir=None,
                       bpfreq, bptype="fir", notch=False, notch_freq=60, notch_type="fir",
                       notch_bandwidth=4, epoch: float | None, rms_window_ms=3,
                       rms_sd_thresh=5, min_dur_ms=6, min_gap_ms=10, peak_sd_thresh=3,
                       min_peaks=6) -> Events:
    """Same as detect_ste, for signals that do not fit in memory (scratch files in tmp_dir)."""
    w, min_dur, min_gap, epochs = _samples(srate, epoch, n, rms_window_ms, min_dur_ms, min_gap_ms)
    with Workspace(tmp_dir) as ws:
        filt, _ = hfo_filt_data_blocked(read, n, srate, ws, block, margin, bpfreq, bptype, notch,
                                        notch_freq, notch_type, notch_bandwidth, with_envelope=False)
        rms = rms_centered(filt, n, w, ws.array("rms", n), block)
        return _select(filt, rms, n, srate, epochs, block, bpfreq=bpfreq,
                       rms_sd_thresh=rms_sd_thresh, min_dur=min_dur, min_gap=min_gap,
                       peak_sd_thresh=peak_sd_thresh, min_peaks=min_peaks)

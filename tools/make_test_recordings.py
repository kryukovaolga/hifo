"""Make the synthetic recordings of tests/data/recordings/ (EDF, with known HFOs).

    python3 tools/make_test_recordings.py [OUT_DIR]      # default: tests/data/recordings

Each recording is background noise (1/f-like spectrum) with bursts added at known times:
ripples (100-250 Hz) and fast ripples (250-800 Hz), Gaussian-windowed sine waves. Some
channels also carry 50 Hz line noise or sharp artifacts. Next to each EDF, <name>_bursts.csv
lists the bursts (channel, time of the peak, frequency, cycles, amplitude), the ground truth.

The files in the repository are the reference: the MATLAB results in tests/data/matlab/ were
computed on them. Running this script again gives the same files with the same numpy
version; another version may give other random numbers (then run the MATLAB step again,
docs/hfoapp-validation.md). Needs numpy only.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[1] / "tests" / "data" / "recordings"

# int16 samples, 0.1 uV each: physical range -3276.8 .. 3276.7 uV
DIG_MIN, DIG_MAX = -32768, 32767
PHYS_MIN, PHYS_MAX = -3276.8, 3276.7
LSB = (PHYS_MAX - PHYS_MIN) / (DIG_MAX - DIG_MIN)


@dataclass
class Channel:
    label: str
    noise_uv: float = 40.0          # RMS of the background
    ripples: int = 0                # bursts in 100-250 Hz
    fast_ripples: int = 0           # bursts in 250-800 Hz
    line_uv: float = 0.0            # amplitude of a 50 Hz sine
    artifacts: int = 0              # sharp transients (steps of a few samples)


@dataclass
class Recording:
    name: str
    srate: int
    seconds: int
    seed: int
    channels: list[Channel] = field(default_factory=list)


RECORDINGS = [
    Recording("synthetic_4k", srate=4000, seconds=120, seed=1, channels=[
        Channel("CH1", ripples=12, fast_ripples=12),
        Channel("CH2", ripples=6),
        Channel("CH3", ripples=8, fast_ripples=4, line_uv=60.0),
        Channel("CH4", fast_ripples=6, artifacts=5),
    ]),
    Recording("synthetic_2k", srate=2048, seconds=90, seed=2, channels=[
        Channel("CH1", ripples=8, fast_ripples=4),
        Channel("CH2", noise_uv=25.0, ripples=4, artifacts=3),
    ]),
]


def background(rng, n: int, srate: int, rms: float) -> np.ndarray:
    """Noise with a 1/f^0.8 spectrum above 1 Hz, scaled to the given RMS."""
    f = np.fft.rfftfreq(n, 1 / srate)
    shape = 1 / np.maximum(f, 1.0) ** 0.8
    spec = (rng.normal(size=f.size) + 1j * rng.normal(size=f.size)) * shape
    x = np.fft.irfft(spec, n)
    return x * (rms / x.std())


def burst_times(rng, k: int, seconds: float, taken: list[float]) -> list[float]:
    """k peak times at least 1 s apart from each other and from the earlier ones."""
    out: list[float] = []
    while len(out) < k:
        t = float(rng.uniform(2.0, seconds - 2.0))
        if all(abs(t - u) > 1.0 for u in taken + out):
            out.append(round(t, 3))
    return out


def make(rec: Recording) -> tuple[np.ndarray, list[dict]]:
    rng = np.random.default_rng(rec.seed)
    n = rec.srate * rec.seconds
    t = np.arange(n) / rec.srate
    data, truth = np.empty((len(rec.channels), n)), []
    for i, ch in enumerate(rec.channels):
        x = background(rng, n, rec.srate, ch.noise_uv)
        if ch.line_uv:
            x += ch.line_uv * np.sin(2 * np.pi * 50 * t + rng.uniform(0, 2 * np.pi))
        taken: list[float] = []
        for kind, k, (f_lo, f_hi), (a_lo, a_hi) in (
                ("ripple", ch.ripples, (120, 220), (3, 8)),
                ("fastripple", ch.fast_ripples, (300, 600), (1.5, 4))):
            for t0 in burst_times(rng, k, rec.seconds, taken):
                taken.append(t0)
                freq = round(float(rng.uniform(f_lo, f_hi)), 1)
                cycles = int(rng.integers(5, 12))
                amp = round(float(rng.uniform(a_lo, a_hi)) * ch.noise_uv, 1)
                sigma = cycles / freq / 4              # ~95% of the energy within the cycles
                w = slice(max(0, int((t0 - 5 * sigma) * rec.srate)), int((t0 + 5 * sigma) * rec.srate) + 1)
                tt = t[w] - t0
                x[w] += amp * np.exp(-tt ** 2 / (2 * sigma ** 2)) * np.sin(2 * np.pi * freq * tt)
                truth.append({"channel": ch.label, "type": kind, "time_s": t0, "freq_hz": freq,
                              "cycles": cycles, "amplitude_uv": amp})
        for t0 in burst_times(rng, ch.artifacts, rec.seconds, taken):
            s = int(t0 * rec.srate)
            x[s:s + 3] += float(rng.choice([-1, 1])) * 20 * ch.noise_uv
            truth.append({"channel": ch.label, "type": "artifact", "time_s": t0, "freq_hz": "",
                          "cycles": "", "amplitude_uv": round(20 * ch.noise_uv, 1)})
        data[i] = x
    truth.sort(key=lambda r: (r["channel"], r["time_s"]))
    return data, truth


def _field(value, width: int) -> bytes:
    s = str(value).encode("ascii")
    if len(s) > width:
        raise ValueError(f"{value!r} longer than {width} characters")
    return s.ljust(width)


def write_edf(path: Path, rec: Recording, data: np.ndarray) -> None:
    """Plain EDF (not EDF+): 1-s data records, int16 samples of LSB uV."""
    ns = len(rec.channels)
    digital = np.clip(np.round(data / LSB), DIG_MIN, DIG_MAX).astype("<i2")
    head = b"".join([
        _field(0, 8), _field("X X X synthetic", 80), _field("Startdate 01-JAN-2000 X X X", 80),
        _field("01.01.00", 8), _field("00.00.00", 8), _field(256 * (ns + 1), 8), _field("", 44),
        _field(rec.seconds, 8), _field(1, 8), _field(ns, 4)])
    cols = [
        [_field(c.label, 16) for c in rec.channels],
        [_field("", 80)] * ns,
        [_field("uV", 8)] * ns,
        [_field(PHYS_MIN, 8)] * ns, [_field(PHYS_MAX, 8)] * ns,
        [_field(DIG_MIN, 8)] * ns, [_field(DIG_MAX, 8)] * ns,
        [_field("", 80)] * ns,
        [_field(rec.srate, 8)] * ns,
        [_field("", 32)] * ns]
    head += b"".join(b"".join(c) for c in cols)
    # records: [channel 1: srate samples][channel 2: ...] ...
    body = digital.reshape(ns, rec.seconds, rec.srate).transpose(1, 0, 2)
    path.write_bytes(head + body.tobytes())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out", nargs="?", default=str(OUT))
    out = Path(ap.parse_args().out)
    out.mkdir(parents=True, exist_ok=True)
    for rec in RECORDINGS:
        data, truth = make(rec)
        write_edf(out / f"{rec.name}.edf", rec, data)
        with open(out / f"{rec.name}_bursts.csv", "w", newline="") as fh:
            w = csv.DictWriter(fh, list(truth[0]), lineterminator="\n")
            w.writeheader()
            w.writerows(truth)
        print(f"{rec.name}.edf: {len(rec.channels)} channels, {rec.srate} Hz, {rec.seconds} s, "
              f"{len(truth)} bursts/artifacts")


if __name__ == "__main__":
    main()

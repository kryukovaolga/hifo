# Validation against HFOApp

hifo's detectors must give the same events as HFOApp. The repository carries what is needed
to check it, with no real recording:

| Folder / file | Content |
|---|---|
| `tests/data/recordings/` | two synthetic EDF recordings and their ground truth (`*_bursts.csv`) |
| `tests/data/matlab/cases.yaml` | the test cases: one hfo_detect configuration each |
| `tests/data/matlab/<case>/<recording>.csv` | HFOApp's events for that case, computed in MATLAB |
| `tests/test_matlab_reference.py` | hfo_detect vs these files, at every `pytest` run |

## The recordings

Made by `tools/make_test_recordings.py`: background noise with a 1/f-like spectrum, plus
bursts at known times.

| Recording | Channels | Rate | Length | Inserted |
|---|---|---|---|---|
| `synthetic_4k.edf` | 4 | 4000 Hz | 120 s | 26 ripples, 22 fast ripples, 50 Hz line noise on CH3, 5 sharp artifacts on CH4 |
| `synthetic_2k.edf` | 2 | 2048 Hz | 90 s | 12 ripples, 4 fast ripples, 3 sharp artifacts on CH2 |

A burst is a sine wave in a Gaussian window: ripples 120–220 Hz, fast ripples 300–600 Hz,
5 to 11 cycles. `*_bursts.csv` gives the channel, time of the peak, frequency, cycles and
amplitude of each one.

The files in the repository are the reference. Running the script again gives the same
files with the same numpy version, another version may not. If the recordings change, the
MATLAB results must be made again (below).

## The cases

`cases.yaml` covers, for each detector:

- **HFOApp Hilbert**: HFOApp's defaults, hifo's two default bands, epochs that divide the
  recording and epochs that do not, IIR band-pass, FIR notch at 50 Hz, other thresholds, a
  fast-ripple band, a subset of channels;
- **RippleLab Hilbert**: whole recording and 30-s epochs;
- **STE**: HFOApp's defaults, other thresholds and epochs, a fast-ripple band, IIR band-pass
  with FIR notch;
- **SLL**: HFOApp's defaults, 30-s epochs, 7-s epochs that leave a last part with threshold 0,
  a fast-ripple band with IIR band-pass, the spectral equalization (whole recording only:
  block processing refuses it);
- **MNI**: HFOApp's defaults, other epochs, thresholds, seeds and bands; both ways to the
  threshold (from the baseline, and iterative). MATLAB draws the random numbers after
  `rng(seed, 'twister')`, with the case's `seed`.

Left out: the IIR notch. Its filter is numerically ill-conditioned, so MATLAB and numpy give
slightly different signals and the events can differ.

## What the test checks

For every case and recording, with whole-recording and with block processing (30-s blocks):

- the same events: channel, first and last sample;
- NoCycles, PeakZscore and AvgFreq equal to rounding (relative difference below 1e-8 for
  whole recordings, 1e-4 for blocks, where samples near a block's edge are filtered with a
  margin instead of the whole recording).

It also checks that hifo's default bands find every inserted burst.

Result when the references were made (HFOApp of 2024-03-06, MATLAB R2026b): 3984 events, all
the same.

| Detectors | Events | Largest relative difference |
|---|---|---|
| Hilbert (both) | 459 | 1.5e-9 (PeakZscore, IIR band-pass), the others about 1e-14; with blocks 6e-6 |
| STE | 152 | NoCycles and AvgFreq exactly equal |
| SLL | 273 | 3.5e-13 (the line length, IIR) |
| MNI | 3100 | 4.6e-12 (the RMS, IIR) |

## Making the MATLAB results again

Needs MATLAB with the Signal Processing Toolbox and the Statistics and Machine Learning
Toolbox, and [HFOApp](https://github.com/zelanolab/hfoapp) (the unzipped folder).

```bash
python3 tools/make_test_recordings.py                                  # only if the recordings change
python3 tools/matlab_reference.py make --hfoapp PATH/TO/hfoapp --matlab PATH/TO/matlab
python3 tools/matlab_reference.py compare                             # table: case, events, differences
```

`make` runs `tools/matlab/run_hfoapp.m` for every case. It does what the Run button of
HFOApp's Auto Detectors dialog does (same file reading, same detection function), without
the GUI. It writes every event at full precision. To add a case, add it to `cases.yaml`,
then run `make --only CASE` and `compare`.

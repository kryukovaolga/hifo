# How the detector works

hifo has these automatic detectors of HFOApp:

| Detector (`detector:`) | What it is |
|---|---|
| `hfoapp_hilbert` (default) | HFOApp's own Hilbert detector |
| `ripplelab_hilbert` | the RippleLab variant that HFOApp also offers |
| `ste` | Short Time Energy (RMS), from RippleLab (Staba 2002) |
| `sll` | Short Line Length, from RippleLab (Gardner 2007) |

They are ported from HFOApp's MATLAB code (`Functions/HFOAutoDetectorHil.m`, `HFOAutoDetectorSTE.m`, `HFOAutoDetectorSLL.m` in the [HFOApp repository](https://github.com/zelanolab/hfoapp)) and give the same events ([validation](hfoapp-validation.md)).

## The band defines the event

No detector tells ripples from fast ripples. Each finds bursts of activity **inside the band you choose**: 100–250 Hz finds ripples, 250–800 Hz fast ripples, with the same algorithm. The *event type* (`ripple`, `fastripple`, …) is only a label written in the results; keeping band and label consistent is up to you. One band = one run of the detector; hifo runs one per band.

## HFOApp Hilbert, step by step

```mermaid
flowchart LR
    x["signal<br/>(one channel)"] --> bp["band-pass filter<br/>(+ optional notch)"]
    bp --> env["envelope<br/>|Hilbert|"]
    env --> z["z-score<br/>moving mean and SD"]
    z --> cl["clusters<br/>above z_thresh"]
    cl --> keep["keep: peak ≥ peak_thresh<br/>and cycles ≥ nocycle_thresh"]
    keep --> ev["events"]
```

1. **Filter**: band-pass in two passes (FIR of order 3·fs / low edge, or IIR Butterworth of order 4); optionally a notch at 50 or 60 Hz.
2. **Envelope**: the absolute value of the Hilbert transform of the filtered signal.
3. **z-score**: each sample of the envelope minus the moving mean, divided by the moving SD, over a window of `epoch` seconds.
4. **Clusters**: runs of consecutive samples with z ≥ `z_thresh`.
5. **Keep** a cluster if its highest z ≥ `peak_thresh` and it has at least `nocycle_thresh` cycles.

**Cycles**: the peaks of the filtered signal inside the event; cycle length = mean distance between peaks; cycles = event length / cycle length; mean frequency = sampling rate / cycle length. Fewer than 2 peaks: 0 cycles.

| Setting | hifo's default bands | HFOApp's defaults |
|---|---|---|
| band | HFO 100–250 Hz, pHFO 250–800 Hz | 80–250 Hz |
| `z_thresh` (onset) | 2 (HFO), 3 (pHFO) | 3 |
| `peak_thresh` (inclusion) | 2 (HFO), 3 (pHFO) | 5 |
| `nocycle_thresh` | 4 | 3 |
| `epoch` | 600 s | the whole recording |

hifo's bands, with every key: [`configs/pipeline.yaml`](../configs/pipeline.yaml). HFOApp's defaults are what an empty settings file gives (`hfo-detect RECORDING -c empty.yaml`).

## RippleLab Hilbert

The same steps, except: the z-score is computed per epoch (not moving); one threshold (`sd_thresh`) for onset and peak; a minimum duration (`min_dur_ms`) instead of the cycles.

## STE (Short Time Energy)

1. **Filter**: as above (no envelope).
2. **RMS**: square root of the mean of the squared filtered signal over a centred window of `rms_window_ms` (made an odd number of samples).
3. **Candidates**: per epoch, runs of samples with RMS above its mean + `rms_sd_thresh` SD in the epoch, longer than `min_dur_ms`; candidates less than `min_gap_ms` apart are joined.
4. **Keep** a candidate if the absolute filtered signal has at least `min_peaks` peaks above its mean + `peak_sd_thresh` SD in the epoch.

There is no z-score: `PeakZscore` is `NaN` in the events file, as in HFOApp.

| Setting (`params:`) | HFOApp's default |
|---|---|
| `epoch` | the whole recording |
| `rms_window_ms` | 3 |
| `rms_sd_thresh` | 5 |
| `min_dur_ms` | 6 |
| `min_gap_ms` | 10 |
| `peak_sd_thresh` | 3 |
| `min_peaks` | 6 |

In HFOApp's Auto Detectors dialog, STE takes its epoch from the RippleLab Hilbert field, not from its own; hifo uses `epoch` as written.

## SLL (Short Line Length)

1. **Filter**: as above (no envelope); optionally, before it, the spectrum of the raw signal is flattened inside the band (`equalize`).
2. **Line length**: absolute difference between consecutive samples of the filtered signal, averaged over a centred window of `window_ms`, times 10. In the first and last 0.5 % of the recording it is damped by half a Gaussian window.
3. **Threshold**: per epoch, the value below which `percentile` % of the epoch's line length lies.
4. **Events**: runs at or above the threshold longer than `min_dur_ms`.

`PeakZscore` in the events file is the highest line length of the event, not a z-score (as in HFOApp).

| Setting (`params:`) | HFOApp's default |
|---|---|
| `epoch` | the whole recording |
| `window_ms` | 5 |
| `percentile` | 97.5 |
| `min_dur_ms` | 12 |
| `equalize` | false |

The threshold is a percentile, so SLL always marks a share of each epoch: many more events than the other detectors on a quiet recording. Two HFOApp details are kept: the epochs are the recording length divided by `epoch`, rounded, so when it rounds down the last part of the recording (less than half an epoch) has threshold 0 and becomes one event; and the cycles are counted on the filtered signal shifted by one sample. `equalize` needs the whole recording in memory (`processing: {mode: whole}`), and is not offered in the web app. In HFOApp's dialog, SLL takes its epoch from the RippleLab Hilbert field, as STE.

## In HFOApp but not in hifo

- **Semi-automatic marking**: the user clicks on an event; HFOApp searches ±0.5 s around the click, with the z-score of a 5-s baseline.
- **Spectrogram-guided marking**: the band is taken from the spectrum around the click.
- **RippleLab detectors**:

| Detector | Idea |
|---|---|
| MNI (Zelmann 2012) | RMS over 2 ms; threshold from a baseline of low wavelet entropy, or iterative when there is too little baseline |

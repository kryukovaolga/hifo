# hfo_detect — `hfo-detect`

Detects HFOs in one recording. A Python port of the automatic detection of [HFOApp](https://www.eneuro.org/content/8/5/ENEURO.0509-20.2021) (Zhou et al., eNeuro 2021): the same algorithms, checked event by event against HFOApp in MATLAB.

## Use

```bash
hfo-detect recording.adicht -o out/
```

For each band it writes HFOApp's events file and its summary, e.g. `out/recording_HFO_100-250Hz_events.txt` and `…_summary.txt`. It reads LabChart, Neuralynx (folder, `.zip` or `.ncs`) and EDF.

| Option | Meaning |
|---|---|
| `-c FILE` | the bands of a settings file like [`configs/pipeline.yaml`](../../configs/pipeline.yaml) (default: HFO 100–250 Hz and pHFO 250–800 Hz) |
| `-o DIR` | output folder (default: next to the recording) |
| `--strict-hfoapp` | HFOApp's original header, without the settings used |
| `--processing blocks` | process in pieces, for recordings larger than memory (default `auto`: chosen by size) |
| `--tmp-dir DIR` | folder for the temporary files of `blocks` |
| `-v` | events per channel |

For a whole folder: [`hfo-pipeline`](../hfo_pipeline/README.md), with the same settings file.

## Status

All of HFOApp's automatic detectors (the two Hilbert ones, STE, SLL, MNI) give exactly HFOApp's events: [validation](../../docs/hfoapp-validation.md); `tools/compare.py REF.txt OUT.txt -v` compares two events files. Not ported yet: montages. How it works: [`docs/algorithms.md`](../../docs/algorithms.md).

## As a library

```python
from hfo_detect import config, pipeline, writer
res = pipeline.run("recording.edf", config.load("band.yaml"))
writer.write(res, *writer.output_paths("recording.edf", "out"))
```

A detector alone, on an array: `hfo_detect.detectors.detect_hilbert(signal, srate, ...)`; `ste.detect_ste`, `sll.detect_sll`, `mni.detect_mni` likewise.

## Code

| Modules | Role |
|---|---|
| `filters.py`, `detectors.py`, `ste.py`, `sll.py`, `mni.py`, `matlab.py` | the algorithms, on arrays (`detectors.py`: Hilbert; one module per other detector); `matlab.py`: MATLAB-compatible helpers |
| `blocked.py`, `scratch.py` | processing in pieces, temporary files |
| `edf.py`, `source.py` | reading EDF and the original recordings |
| `writer.py`, `tables.py` | HFOApp's text files, tables |
| `config.py`, `pipeline.py`, `cli.py` | settings and default bands, `run`, the command |

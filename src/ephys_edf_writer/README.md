# ephys_edf_writer

Copies a recording to EDF **without loss**, for programs that read only EDF (EDF Viewer, HFOApp). Detection does not need it: it reads the originals. With the pipeline: `steps: {edf: true}` in the settings.

```python
from ephys_edf_writer import write_edf
write_edf("recording.adicht", "out/")      # -> out/recording.edf (one per block and subject)
```

It reads LabChart and Neuralynx (folder, `.zip` or `.ncs`).

## Without loss

- The samples are the stored integers, unchanged.
- The scale is written so that it is exact in EDF's 8-character header fields; in the rare case where this is impossible, the tiny rounding (about 1e-7) is reported.
- The record length divides the block exactly, so no padding (otherwise the padding is reported).

## Code

| Module | Role |
|---|---|
| `export.py` | one recording → one EDF per block and subject |
| `writer.py` | one block → one EDF file |

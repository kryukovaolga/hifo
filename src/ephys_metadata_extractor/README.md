# ephys_metadata_extractor

Writes what a recording says about itself as tables: who was recorded, when, which channels, which comments. The pipeline uses it for the comments file and the subject.

```python
from ephys_metadata_extractor import extract
extract("recording.adicht", "out/")
```

| File | Content |
|---|---|
| `recording_rec_comments.csv` | the comments written in the recording, in EDF Viewer's columns |
| `recording_channels.csv` | the channels: units, sampling rate, hardware filters, reference |
| `recording_recording.json` | subject (and how it was found), start time, sampling rate, scale |

The comments file is the same as `hfo-pipeline`'s ([`docs/outputs.md`](../../docs/outputs.md)). One set per block (`recording_block01_…`). It reads LabChart, Neuralynx (folder, `.zip` or `.ncs`) and EDF.

## The subject

| Format | Where it comes from |
|---|---|
| Neuralynx | the prefix of the channel names (`R1 CA1` → `R1`) |
| EDF | the patient field of the header, unless empty or anonymized |
| LabChart | the first comment, if written in the first 5 s (a habit of who records, so it is reported as a guess) |
| otherwise | `unknown` |

## Code

| Module | Role |
|---|---|
| `extract.py` | one recording → its tables |
| `subject.py` | who was recorded |
| `tables.py` | the tables' columns |

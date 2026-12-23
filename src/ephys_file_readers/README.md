# ephys_file_readers

Opens recordings in their original formats and shows all of them the same way: blocks, channels, samples, comments. Nothing is converted.

```python
from ephys_file_readers import open_recording
with open_recording("session/") as rec:
    for block in rec.blocks:
        counts = block.read(0, 0, 4000)      # channel 0, first 4000 samples (x channel.lsb = volts)
```

## Formats

| Format | Notes |
|---|---|
| LabChart `.adicht` | read with [adichtion](https://github.com/emilwalsted/adichtion) (installed by `requirements.txt`; as a library: `pip install 'hifo[adicht]'`); LabChart for Windows files, one sampling rate per block |
| Neuralynx `.ncs` | a session folder, a `.zip` of it, or one of its `.ncs`; comments from Persyst `.lay` files; a channel saved in several files (`name.ncs`, `name_0001.ncs`, …) is joined |
| EDF / EDF+ | the channels at the main sampling rate; EDF+ annotations are not read |

What a reader cannot read exactly is refused with a message, never converted.

**Neuralynx subjects**: the part of a channel's name before the last space is the subject (`R1 CA1` → subject `R1`, channel `CA1`), so one session can hold several subjects. A jump in the timestamps starts a new block.

## The model

A recording is a list of blocks: continuous pieces, each with its own start time. All channels of a block share one sampling rate and keep the samples as stored (integers and a scale), so they can be copied to EDF without loss.

## Code

| Module | Role |
|---|---|
| `__init__.py` | `open_recording`: chooses the reader from the file's extension |
| `recording.py` | the model: `Recording`, `Block`, `Channel`, `Comment` |
| `adicht.py`, `adicht_lazy.py` | LabChart; `adicht_lazy`: reads the file in pieces (for the browser) |
| `neuralynx.py` | Neuralynx and `.lay` comments |
| `edf.py` | EDF / EDF+ |

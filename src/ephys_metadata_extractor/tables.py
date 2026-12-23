"""The metadata files of one block, (extract() and hfo-pipeline write the same comments file):

- <stem>_rec_comments.csv  the comments, in EDF Viewer's annotation columns:
                           onset, duration, text, channel, note, then sample and datetime;
- <stem>_channels.csv      the channels: name, units, sampling rate, hardware filters, reference;
- <stem>_recording.json    subject (and how it was found), exact start, sampling rate, scale.

CSV as RFC 4180 (comma, UTF-8, quotes when needed), decimal point; dates and times as the
recording's local wall-clock time, YYYY-MM-DD HH:MM:SS.mmm.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
from pathlib import Path
from typing import Iterable

from ephys_file_readers.recording import Block, Recording

from .subject import subject_of

__version__ = "0.2.0"
UNIT = "mV"                      # physical unit of the tables (and of the EDF files)
TO_UNIT = {"V": 1e3}

COMMENTS_SUFFIX = "_rec_comments.csv"
CHANNELS_SUFFIX = "_channels.csv"
RECORDING_SUFFIX = "_recording.json"

COMMENT_COLUMNS = ["onset", "duration", "text", "channel", "note", "sample", "datetime"]
ALL_CHANNELS = "ALL"             # a comment attached to no channel in particular
CHANNEL_COLUMNS = ["name", "units", "sampling_frequency", "low_cutoff", "high_cutoff", "reference"]

GENERATED_BY = {"Name": "ephys_metadata_extractor", "Version": __version__,
                "Description": "metadata of an original recording, per block"}


def _cell(v) -> str:
    # one row per line: no line breaks inside a cell; None = empty
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:g}"
    return " ".join(str(v).split())


def write_csv(path: Path, columns: list[str], rows: Iterable[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(columns)
        w.writerows([_cell(r.get(c)) for c in columns] for r in rows)


def write_json(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def local_datetime(start: dt.datetime, seconds: float = 0.0) -> str:
    """start + seconds as local wall-clock time, YYYY-MM-DD HH:MM:SS.mmm (offset dropped)."""
    return (start + dt.timedelta(seconds=seconds)).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def comment_rows(block: Block) -> list[dict]:
    rows = []
    for c in sorted(block.comments, key=lambda c: c.sample):
        onset = c.sample / block.srate
        rows.append(dict(onset=f"{onset:.6f}", duration="0", text=c.text, channel=c.channel or ALL_CHANNELS,
                         note="", sample=c.sample, datetime=local_datetime(block.start, onset)))
    return rows


def channel_rows(block: Block) -> list[dict]:
    return [dict(name=c.label, units=UNIT, sampling_frequency=f"{block.srate:g}",
                 low_cutoff=c.highpass_hz, high_cutoff=c.lowpass_hz, reference=c.reference)
            for c in block.channels]


def recording_json(rec: Recording, block: Block) -> dict:
    subject = subject_of(rec, block)
    out = {
        "SourceFile": rec.path.name,
        "SourceFormat": rec.format,
        "Subject": subject.id,
        "SubjectSource": subject.source,
        **({"Group": block.group} if block.group else {}),
        "Block": block.index,
        "BlocksInSource": sum(b.group == block.group for b in rec.blocks),
        "RecordingStart": block.start.isoformat(timespec="microseconds"),
        "SamplingFrequency": block.srate,
        "Samples": block.n_samples,
        "DurationSeconds": block.n_samples / block.srate,
        "Channels": [{"Label": c.label, "Unit": UNIT, "LSB": c.lsb * TO_UNIT[c.unit],
                      **({"Source": c.source} if c.source else {})} for c in block.channels],
        "GeneratedBy": [GENERATED_BY],
    }
    if block.source:
        out["Source"] = block.source
    return out

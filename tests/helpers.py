"""Shared test helper: metadata tables and EDF of a recording, one object per block."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ephys_edf_writer import EdfInfo, write_edf
from ephys_metadata_extractor import extract


@dataclass
class Converted:
    edf: Path
    info: EdfInfo
    comments: Path
    channels: Path
    recording: Path
    n_comments: int


def convert(path, out_dir, **_) -> list[Converted]:
    """ephys_metadata_extractor.extract + ephys_edf_writer.write_edf, zipped by block."""
    tables, edfs = extract(path, out_dir), write_edf(path, out_dir)
    return [Converted(e.edf, e.info, t.comments, t.channels, t.recording, t.n_comments)
            for t, e in zip(tables, edfs)]

"""One recording -> its metadata tables, one set per block (and subject), named after <stem>."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ephys_file_readers import open_recording

from . import tables
from .subject import subject_of


@dataclass
class MetadataOutput:
    stem: str
    subject: str
    recording: Path              # <stem>_recording.json
    comments: Path               # <stem>_rec_comments.csv
    channels: Path               # <stem>_channels.csv
    n_comments: int

    @property
    def files(self) -> list[Path]:
        return [self.recording, self.comments, self.channels]


def extract(path: str | Path, out_dir: str | Path, fmt: str = "auto", name: str = "") -> list[MetadataOutput]:
    """name: base of the file names instead of the recording's own."""
    path, out_dir = Path(path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    outputs = []
    with open_recording(path, fmt) as rec:
        rec.name = name or rec.name
        for block in rec.blocks:
            stem = rec.stem(block)
            o = MetadataOutput(stem=stem, subject=subject_of(rec, block).id,
                               recording=out_dir / f"{stem}{tables.RECORDING_SUFFIX}",
                               comments=out_dir / f"{stem}{tables.COMMENTS_SUFFIX}",
                               channels=out_dir / f"{stem}{tables.CHANNELS_SUFFIX}", n_comments=len(block.comments))
            tables.write_csv(o.comments, tables.COMMENT_COLUMNS, tables.comment_rows(block))
            tables.write_csv(o.channels, tables.CHANNEL_COLUMNS, tables.channel_rows(block))
            tables.write_json(o.recording, tables.recording_json(rec, block))
            outputs.append(o)
    return outputs

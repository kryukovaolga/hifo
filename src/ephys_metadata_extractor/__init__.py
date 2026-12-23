"""Extract the metadata of a recording (ephys_file_readers) and write it as tables:

- <stem>_rec_comments.csv  the comments written in the original, in EDF Viewer's annotation columns;
- <stem>_channels.csv      the channels: units, sampling rate, hardware filters, reference;
- <stem>_recording.json    subject (and how it was found), start time, sampling rate, scale.

    from ephys_metadata_extractor import extract
    outputs = extract("recording.adicht", "out/")

The comments file is the same as the pipeline's (CSV, RFC 4180).
"""

from .extract import MetadataOutput, extract
from .subject import Subject, subject_of

__version__ = "0.2.1"
__all__ = ["extract", "MetadataOutput", "subject_of", "Subject"]

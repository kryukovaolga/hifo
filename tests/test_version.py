"""One version everywhere: pyproject.toml and every package's __version__."""

import re
from pathlib import Path

import ephys_edf_writer
import ephys_file_readers
import ephys_metadata_extractor
import hfo_detect
import hfo_pipeline

ROOT = Path(__file__).resolve().parents[1]


def test_one_version():
    project = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
    cff = re.search(r"^version: (\S+)", (ROOT / "CITATION.cff").read_text(), re.M).group(1)
    modules = {m.__name__: m.__version__ for m in
               (hfo_detect, hfo_pipeline, ephys_file_readers, ephys_metadata_extractor, ephys_edf_writer)}
    assert {project, cff, *modules.values()} == {project}, (project, cff, modules)

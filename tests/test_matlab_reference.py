"""hfo_detect = HFOApp (MATLAB) on the synthetic recordings of tests/data/.

The MATLAB results (tests/data/matlab/<case>/<recording>.csv) were computed with HFOApp
itself by tools/matlab_reference.py; see docs/hfoapp-validation.md. Every event must be the same:
channel, first and last sample exactly, NoCycles / PeakZscore / AvgFreq to rounding (PeakZscore
NaN for STE, the line length for SLL, the RMS for MNI, as in HFOApp); with
whole-recording and with block processing.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import matlab_reference as mr  # noqa: E402
from hfo_detect import config  # noqa: E402
from hfo_detect.edf import read_header  # noqa: E402

RECORDINGS, CASES = mr.load_cases()
# largest relative differences: whole 1.5e-9 (IIR band-pass), else ~1e-13; blocks 6e-6
# (PeakZscore: the samples near a block's edges are filtered with a margin, not the whole
# recording; the events themselves are the same)
REL = {"whole": 1e-8, "blocks": 1e-4}


def _processing(cfg: config.Config, processing: dict) -> config.Config:
    d = config.as_dict(cfg)
    d["processing"] = processing
    return config.from_dict(d, source="test")


@pytest.mark.parametrize("processing", [{"mode": "whole"},
                                        {"mode": "blocks", "block_seconds": 30, "margin_seconds": 10}],
                         ids=["whole", "blocks"])
@pytest.mark.parametrize("recording", RECORDINGS)
@pytest.mark.parametrize("case", list(CASES))
def test_same_events_as_matlab(case, recording, processing):
    if processing["mode"] == "blocks" and CASES[case].params.get("equalize"):
        with pytest.raises(ValueError, match="equalization needs the whole recording"):
            mr.port_events(recording, _processing(CASES[case], processing))
        return
    m = mr.matlab_events(case, recording)
    p = mr.port_events(recording, _processing(CASES[case], processing))
    assert m, "the reference has no events: nothing would be checked"
    assert sorted(p) == sorted(m)
    for k in m:
        for a, b in zip(m[k], p[k]):
            assert mr.rel(a, b) < REL[processing["mode"]], (k, m[k], p[k])


@pytest.mark.parametrize("recording", RECORDINGS)
def test_default_bands_find_the_inserted_bursts(recording):
    """Ground truth: every burst inserted by tools/make_test_recordings.py is inside (±20 ms)
    an event of its band, with hifo's default bands."""
    with open(mr.RECORDINGS / f"{recording}_bursts.csv", newline="") as fh:
        truth = list(csv.DictReader(fh))
    srate = read_header(mr.RECORDINGS / f"{recording}.edf").srate
    for case, kind in (("band-hfo", "ripple"), ("band-phfo", "fastripple")):
        events = mr.port_events(recording, CASES[case])
        for t in (t for t in truth if t["type"] == kind):
            at = float(t["time_s"])
            assert any(ch == t["channel"] and a / srate - 0.02 <= at <= b / srate + 0.02
                       for ch, a, b in events), (case, t)

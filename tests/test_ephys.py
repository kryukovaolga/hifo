"""LabChart .adicht -> metadata tables + EDF (ephys_file_readers, ephys_metadata_extractor,
ephys_edf_writer), on synthetic files written with adichtion's own test writer."""

import csv
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("adichtion")
from adichtion.synth import SynthChannel, SynthRecord, write_synthetic  # noqa: E402

from ephys_edf_writer import writer as edf_write  # noqa: E402
from helpers import convert  # noqa: E402
from hfo_detect.edf import EdfReader, read_header  # noqa: E402



def _digital(path: Path) -> np.ndarray:
    """(channels, samples) int16 digital values of an EDF with equal channel rates."""
    h = read_header(path)
    raw = np.fromfile(path, dtype="<i2", offset=h.header_bytes)
    spr = h.samples_per_record[0]
    return raw.reshape(h.n_records, h.n_channels, spr).transpose(1, 0, 2).reshape(h.n_channels, -1)


def _csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


@pytest.fixture
def synthetic(tmp_path):
    rng = np.random.default_rng(0)
    rate = 4000
    a = {0: rng.integers(-2000, 2000, 40000), 1: rng.integers(-32000, 32000, 40000),
         2: np.r_[rng.integers(-100, 100, 39998), [-32768, 32767]]}
    b = {c: rng.integers(-500, 500, 22222) for c in range(3)}
    channels = [SynthChannel("A-R"), SynthChannel("B-L"), SynthChannel("Sat")]
    records = [
        SynthRecord(ticks=40000, start_utc=1_602_092_861.668, utc_offset_s=7200.0, data=a,
                    comments=[(367369 % 40000, 0, "HFO?"), (1000, -1, "Movement\tlong\nnote")]),
        SynthRecord(ticks=22222, start_utc=1_602_096_000.0, utc_offset_s=7200.0, data=b,
                    comments=[(5, 1, "after pause")]),
    ]
    path = tmp_path / "synth.adicht"
    write_synthetic(path, channels, records, tick_rate=rate)
    return path, records


def test_synthetic_blocks_lossless(synthetic, tmp_path):
    path, records = synthetic
    outs = convert(path, tmp_path / "out")
    assert [o.edf.name for o in outs] == ["synth_block01.edf", "synth_block02.edf"]
    for o, r in zip(outs, records):
        d = _digital(o.edf)
        n = r.ticks
        for c in range(3):
            assert np.array_equal(d[c, :n], r.data[c])
        assert not d[:, n:].any()                                   # padding, if any, is zeros
        assert d.shape[1] - n == o.info.padding

    # block 1 divides into 1-s records; block 2 (22222 samples) has no divisor: 1 s + padding
    assert (outs[0].info.record_duration, outs[0].info.padding) == ("1", 0)
    assert (outs[1].info.record_duration, outs[1].info.padding) == ("1", 6 * 4000 - 22222)


def test_synthetic_scale(synthetic, tmp_path):
    path, _ = synthetic
    out = convert(path, tmp_path / "out")[0]
    h = read_header(out.edf)
    lsb_mv = 10 * 1.024 / 32768 * 1e3                               # adichtion synth: range 10 V
    assert h.phys_dim == ["mV"] * 3
    # nominal range when the data fit; exact scale in both cases
    assert (h.dig_min[0], h.dig_max[0], h.phys_max[0]) == (-32000, 32000, 32000 * lsb_mv)
    assert out.info.scales[1].exact and out.info.scales[1].dig_max >= 32000
    # a channel reaching -32768: full int16 range, rounded scale, reported
    s = out.info.scales[2]
    assert (s.dig_min, s.dig_max, s.exact) == (-32768, 32767, False)
    assert s.relative_error < 1e-6
    # readable by the detector's reader, physical values = counts x lsb
    with EdfReader(out.edf) as r:
        x = r.read_channel(0)
    assert np.allclose(x[:100], _digital(out.edf)[0, :100] * lsb_mv, rtol=1e-12)


def test_synthetic_sidecars(synthetic, tmp_path):
    path, _ = synthetic
    out = convert(path, tmp_path / "out")[0]
    assert out.comments.name.endswith("_rec_comments.csv") and out.channels.name.endswith("_channels.csv")
    rows = _csv(out.comments)
    assert list(rows[0]) == ["onset", "duration", "text", "channel", "note", "sample", "datetime"]  # EDF Viewer's
    assert [r["text"] for r in rows] == ["Movement long note", "HFO?"]      # sorted by time; one line each
    first = rows[0]
    assert first["channel"] == "ALL" and first["duration"] == "0" and first["note"] == ""
    assert first["sample"] == "1000" and float(first["onset"]) == 0.25
    start = dt.datetime.fromtimestamp(1_602_092_861.668, dt.timezone(dt.timedelta(hours=2)))
    assert first["datetime"] == (start + dt.timedelta(seconds=0.25)).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    rec = json.loads(out.recording.read_text())
    assert rec["Block"] == 1 and rec["BlocksInSource"] == 2 and rec["Samples"] == 40000
    assert [r["name"] for r in _csv(out.channels)] == ["A-R", "B-L", "Sat"]


def test_float_channel_refused(tmp_path):
    path = tmp_path / "calc.adicht"
    write_synthetic(path, [SynthChannel("raw"), SynthChannel("calc", dtype="float32")],
                    [SynthRecord(ticks=1000, data={0: np.zeros(1000, int), 1: np.zeros(1000)})])
    with pytest.raises(ValueError, match="calculated"):
        convert(path, tmp_path / "out")


@pytest.mark.parametrize("d,srate,expected", [(14394000, 4000, (3000, "0.75")), (4000, 4000, (4000, "1")),
                                              (22222, 4000, (4000, "1"))])
def test_record_length(d, srate, expected):
    assert edf_write.record_length(d, srate) == expected


@pytest.mark.parametrize("fragment", [False, True])
def test_read_in_pieces_same_samples(tmp_path, fragment):
    """adicht_lazy (browser) gives what adichtion's own reader gives, also when the
    container's streams are fragmented into non-contiguous cluster chains."""
    from ephys_file_readers.adicht import open_adicht
    rng = np.random.default_rng(5)
    recs = [SynthRecord(ticks=t, data={c: rng.integers(-32768, 32767, t) for c in range(3)},
                        comments=[(t // 2, c % 3 - 1, f"c{c}") for c in range(4)])
            for t in (50000, 16000, 7)]
    path = tmp_path / "f.adicht"
    write_synthetic(path, [SynthChannel("A"), SynthChannel("B"), SynthChannel("C")], recs,
                    tick_rate=2000, fragment=fragment)
    with open_adicht(path, in_pieces=False) as a, open_adicht(path, in_pieces=True) as b:
        assert len(a.blocks) == len(b.blocks) == 3
        for x, y, r in zip(a.blocks, b.blocks, recs):
            assert (x.channels, x.comments, x.n_samples, x.start) == (y.channels, y.comments, y.n_samples, y.start)
            for i in range(3):
                assert np.array_equal(y.read(i, 0, y.n_samples), r.data[i])
                assert np.array_equal(y.read(i, 3, y.n_samples - 1), x.read(i, 3, x.n_samples - 1))

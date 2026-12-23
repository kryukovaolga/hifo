"""Neuralynx .ncs (+ Persyst .lay) -> EDF per group and block (ephys_file_readers.neuralynx).

Synthetic sessions are written here; the real session in data/neuralynx/ (git-ignored)
is used if present.
"""

import zipfile
from pathlib import Path

import numpy as np
import pytest

from ephys_file_readers import open_recording
from helpers import convert
from ephys_file_readers.neuralynx import RECORD, parse_lay_comments
from hfo_detect.edf import read_header

FS = 4000


def write_ncs(path: Path, name: str, samples: np.ndarray, ts0: int = 1_000_000_000,
              first_valid: int = 512, gap_after: int | None = None, gap_us: int = 5_000_000) -> None:
    """One .ncs: first record with `first_valid` samples, then full records; optional pause."""
    header = (f"######## Neuralynx Data File Header\r\n-FileType NCS\r\n-AcqEntName {name}\r\n"
              f"-SamplingFrequency {FS}\r\n-ADBitVolts 0.000000061035156250000001\r\n-InputRange 2000\r\n"
              f"-InputInverted True\r\n-ReferenceChannel \"AD Channel 0003\"\r\n-ADChannel 2\r\n"
              f"-DSPLowCutFilterEnabled True\r\n-DspLowCutFrequency 0.3\r\n"
              f"-DSPHighCutFilterEnabled True\r\n-DspHighCutFrequency 1000\r\n").encode("latin-1")
    recs, pos, ts, k = [], 0, ts0, 0
    while pos < samples.size:
        n = min(first_valid if k == 0 else 512, samples.size - pos)
        r = np.zeros(1, RECORD)
        r["ts"], r["ch"], r["fs"], r["n"] = ts, 0, FS, n
        r["s"][0, :n] = samples[pos:pos + n]
        recs.append(r)
        pos, ts, k = pos + n, ts + round(n / FS * 1e6), k + 1
        if gap_after is not None and k == gap_after:
            ts += gap_us
    path.write_bytes(header.ljust(16384, b"\0") + np.concatenate(recs).tobytes())


def session(folder: Path, gap_after=None, lay=True) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(3)
    data = {}
    for group in ("R1", "R2"):
        for label in ("C1", "C2"):
            x = rng.integers(-32768, 32767, 20000).astype(np.int16)
            data[(group, label)] = x
            write_ncs(folder / f"{group} {label}.ncs", f"{group} {label}", x, first_valid=256, gap_after=gap_after)
    if lay:
        (folder / f"R1 C1.lay").write_text(
            "[FileInfo]\nFile=R1 C1.ncs\nFileType=Neuralynx\n\n[Comments]\n"
            "0.5,0.000000,0,65536,start, with comma\n2.25,1.5,0,65536,Seizure (R2)\n")
    return data


def test_lay_comments():
    assert parse_lay_comments("[Comments]\n1.5,0,0,65536,a, b\n\n[Other]\n2,0,0,1,x\n") == [(1.5, 0.0, "a, b")]


def test_groups_partial_record_comments(tmp_path):
    data = session(tmp_path / "sess")
    with open_recording(tmp_path / "sess") as rec:
        assert rec.format == "neuralynx" and rec.name == "sess"
        assert [(b.group, b.n_samples) for b in rec.blocks] == [("R1", 20000), ("R2", 20000)]
        b = rec.blocks[1]
        assert [c.label for c in b.channels] == ["C1", "C2"]
        assert b.channels[0].reference == "AD Channel 0003" and b.channels[0].source["InputInverted"] == "True"
        assert (b.channels[0].highpass_hz, b.channels[0].lowpass_hz) == (0.3, 1000.0)
        for i, label in enumerate(["C1", "C2"]):
            assert np.array_equal(b.read(i, 0, 20000), data[("R2", label)])
            assert np.array_equal(b.read(i, 200, 1300), data[("R2", label)][200:1300])
        assert [(c.sample, c.text) for c in b.comments] == [(2000, "start, with comma"), (9000, "Seizure (R2)")]
    outs = convert(tmp_path / "sess", tmp_path / "out")
    assert [o.edf.name for o in outs] == ["sess_R1.edf", "sess_R2.edf"]
    h = read_header(outs[0].edf)
    assert h.labels == ["C1", "C2"] and h.phys_dim == ["mV", "mV"]
    raw = np.fromfile(outs[0].edf, "<i2", offset=h.header_bytes)
    d = raw.reshape(h.n_records, 2, -1).transpose(1, 0, 2).reshape(2, -1)
    assert np.array_equal(d[0, :20000], data[("R1", "C1")]) and outs[0].n_comments == 2
    assert "reference" in outs[0].channels.read_text().splitlines()[0]


def test_pause_makes_blocks(tmp_path):
    data = session(tmp_path / "s", gap_after=10)     # 256 + 9 x 512 samples, then a 5-s pause
    with open_recording(tmp_path / "s") as rec:
        first = 256 + 9 * 512
        assert [(b.group, b.index, b.n_samples) for b in rec.blocks] == [
            ("R1", 1, first), ("R1", 2, 20000 - first), ("R2", 1, first), ("R2", 2, 20000 - first)]
        assert rec.stem(rec.blocks[1]) == "s_R1_block02"
        b2 = rec.blocks[1]
        assert np.array_equal(b2.read(0, 0, b2.n_samples), data[("R1", "C1")][first:])
        assert (b2.start - rec.blocks[0].start).total_seconds() == pytest.approx(first / FS + 5)
        # comments go to the block that contains their time: 0.5 s in block 1, 2.25 s in the pause -> none
        assert [c.text for c in rec.blocks[0].comments] == ["start, with comma"] and not b2.comments


def test_zip_and_single_file_input(tmp_path):
    data = session(tmp_path / "sess")
    z = tmp_path / "sess.zip"
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as f:
        for p in sorted((tmp_path / "sess").iterdir()):
            f.write(p, f"sess/{p.name}")
    for src in (z, tmp_path / "sess" / "R1 C2.ncs"):
        with open_recording(src) as rec:
            b = rec.blocks[0]
            assert rec.name == "sess" and len(rec.blocks) == 2 and len(b.comments) == 2
            # backwards reads re-open the zip member
            assert np.array_equal(b.read(1, 5000, 6000), data[("R1", "C2")][5000:6000])
            assert np.array_equal(b.read(1, 100, 900), data[("R1", "C2")][100:900])


def test_misaligned_channels_refused(tmp_path):
    folder = tmp_path / "bad"
    folder.mkdir()
    x = np.zeros(3000, np.int16)
    write_ncs(folder / "a.ncs", "A1", x)
    write_ncs(folder / "b.ncs", "A2", x, ts0=1_000_000_500)
    with pytest.raises(ValueError, match="record timelines"):
        open_recording(folder)


def split_session(folder: Path, gap_us: int = 0) -> dict:
    """Each channel in 3 consecutive files (Cheetah segments "name.ncs", "name_0001.ncs", ...)."""
    folder.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(5)
    sizes, data = (5000, 6000, 3000), {}
    for label in ("C1", "C2"):
        x = rng.integers(-32768, 32767, sum(sizes)).astype(np.int16)
        data[label] = x
        pos, ts = 0, 1_000_000_000
        for k, n in enumerate(sizes):
            suffix = f"_{k:04d}" if k else ""
            write_ncs(folder / f"R1 {label}{suffix}.ncs", f"R1 {label}", x[pos:pos + n], ts0=ts,
                      first_valid=200 if k else 512)
            pos, ts = pos + n, ts + round(n / FS * 1e6) + gap_us
    return data


def test_split_files_joined(tmp_path):
    data = split_session(tmp_path / "s")
    with open_recording(tmp_path / "s") as rec:
        assert [(b.group, b.n_samples) for b in rec.blocks] == [("R1", 14000)]
        b = rec.blocks[0]
        assert [c.label for c in b.channels] == ["C1", "C2"] and b.source["Files"] == 3
        for i, label in enumerate(["C1", "C2"]):
            assert np.array_equal(b.read(i, 0, 14000), data[label])
            assert np.array_equal(b.read(i, 4900, 11100), data[label][4900:11100])   # across both boundaries
            assert np.array_equal(b.read(i, 5000, 5001), data[label][5000:5001])


def test_split_files_with_pause_and_zip(tmp_path):
    data = split_session(tmp_path / "s", gap_us=3_000_000)
    z = tmp_path / "s.zip"
    with zipfile.ZipFile(z, "w") as f:
        for p in sorted((tmp_path / "s").iterdir(), reverse=True):
            f.write(p, f"s/{p.name}")
    for src in (tmp_path / "s", z):
        with open_recording(src) as rec:
            assert [(b.index, b.n_samples) for b in rec.blocks] == [(1, 5000), (2, 6000), (3, 3000)]
            b3 = rec.blocks[2]
            assert (b3.start - rec.blocks[0].start).total_seconds() == pytest.approx(11000 / FS + 6)
            assert np.array_equal(b3.read(1, 0, 3000), data["C2"][11000:])
            assert np.array_equal(rec.blocks[1].read(0, 10, 20), data["C1"][5010:5020])


def test_overlapping_split_files_refused(tmp_path):
    folder = tmp_path / "bad"
    folder.mkdir()
    x = np.zeros(3000, np.int16)
    write_ncs(folder / "A1.ncs", "A1", x)
    write_ncs(folder / "A1_0001.ncs", "A1", x, ts0=1_000_000_000 + 500_000)
    with pytest.raises(ValueError, match="overlap"):
        open_recording(folder)

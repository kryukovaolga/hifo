"""hfo_pipeline: a folder tree in, the same tree of results out, never stopping on an error.

The MATLAB check runs only if the reference data are in data/reference/ (git-ignored).
"""

import importlib.util
import json
import re
import time
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("adichtion")
from adichtion.synth import SynthChannel, SynthRecord, write_synthetic  # noqa: E402

from hfo_pipeline import settings as settings_mod  # noqa: E402
from hfo_pipeline.cli import main  # noqa: E402
from hfo_pipeline.discover import discover  # noqa: E402
from hfo_pipeline.report import last_run_items, read_csv, read_recording_log  # noqa: E402
from hfo_pipeline.run import run  # noqa: E402
from test_neuralynx import session  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("compare", ROOT / "tools" / "compare.py")
compare = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compare)


def _synth(path: Path, seed: int, first_comment: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    t = np.arange(80000) / 4000
    burst = (np.abs(t - 10) < 0.02) * 3000 * np.sin(2 * np.pi * 150 * t)     # one 150-Hz burst
    data = {c: np.round(rng.normal(0, 100, t.size) + burst).astype(int) for c in range(2)}
    comments = ([(10, -1, first_comment)] if first_comment else []) + [(40000, 0, "HFO?, maybe")]
    write_synthetic(path, [SynthChannel("A"), SynthChannel("B")],
                    [SynthRecord(ticks=t.size, data=data, comments=comments)], tick_rate=4000)


def _tree(root: Path) -> None:
    _synth(root / "2020" / "r1.adicht", 1, first_comment="Subject 7")
    _synth(root / "2020" / "deep" / "r2.adicht", 2)
    session(root / "2023" / "sess")
    (root / "2023" / "sess" / "notes.cfg").write_text("x")                  # not part of the session
    (root / "notes.txt").write_text("ignored")
    (root / ".DS_Store").write_text("ignored")
    (root / "lonely").mkdir()
    (root / "lonely" / "x.lay").write_text("[Comments]\n")
    (root / "broken").mkdir()
    (root / "broken" / "bad.adicht").write_bytes(b"not a LabChart file" * 100)


def _summary(out: Path) -> dict:
    """The items of the last run in _log.jsonl, by path."""
    return {i["path"]: i for i in last_run_items(out)}


def _lines(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines()]


def _top(out: Path, suffix: str) -> Path:
    """The newest run log or report at the top of out."""
    return sorted(out.glob(f"*{suffix}"), key=lambda p: p.stat().st_mtime)[-1]


def _report(out: Path) -> list[dict]:
    return read_csv(_top(out, "_report.csv"))


def test_discover(tmp_path):
    _tree(tmp_path)
    items = {str(i.path.relative_to(tmp_path)): i for i in discover(tmp_path)}
    assert {k for k, i in items.items() if i.is_recording} == {
        "2020/r1.adicht", "2020/deep/r2.adicht", "2023/sess", "broken/bad.adicht"}
    assert "2023/sess/R1 C1.ncs" not in items                             # part of the session
    assert items["notes.txt"].reason.startswith("not a recording format")
    assert items[".DS_Store"].reason == "hidden file"
    assert ".lay without .ncs" in items["lonely/x.lay"].reason
    assert items["2023/sess/notes.cfg"].reason.startswith("not a recording format")


def test_run_tree(tmp_path):
    """As few files as possible: per recording HFOApp's files, the comments and one log
    (JSON lines); at the top the run's log and the report."""
    _tree(tmp_path / "in")
    out = tmp_path / "out"
    assert main(["run", str(tmp_path / "in"), "-o", str(out)]) == 2            # 2: one recording failed
    rows = _summary(out)
    assert rows["2020/r1.adicht"]["status"] == "processed" and rows["2020/r1.adicht"]["subjects"] == "Subject 7"
    assert rows["2020/deep/r2.adicht"]["subjects"] == "unknown"
    assert rows["2023/sess"]["subjects"] == "R1, R2" and rows["2023/sess"]["blocks"] == 2
    assert rows["2023/sess"]["duration_s"] == 5                                 # subjects not added up
    assert rows["broken/bad.adicht"]["status"] == "failed" and rows["broken/bad.adicht"]["reason"]
    assert rows["notes.txt"]["status"] == "ignored" and rows["notes.txt"]["reason"]
    top = sorted(p.name for p in out.iterdir())
    assert top[:3] == ["2020", "2023", "broken"] and len(top) == 5                 # + the run's log and report
    assert re.fullmatch(r"in_\d{4}-\d\d-\d\d_\d{6}_log\.jsonl", top[3]) and top[4] == top[3].replace("_log.jsonl", "_report.csv")
    assert sorted(p.name for p in (out / "2020" / "r1").iterdir()) == [
        "r1_HFO_100-250Hz_events.txt", "r1_HFO_100-250Hz_summary.txt", "r1_log.jsonl",
        "r1_pHFO_250-800Hz_events.txt", "r1_pHFO_250-800Hz_summary.txt", "r1_rec_comments.csv"]
    assert len(list((out / "2023" / "sess").iterdir())) == 2 * (4 + 1) + 1         # two subjects, one log
    assert not (out / "notes").exists() and not list(out.rglob("*.edf"))
    path = out / "2020" / "r1" / "r1_rec_comments.csv"
    assert path.read_text().splitlines()[0] == "onset,duration,text,channel,note,sample,datetime"   # EDF Viewer's first five
    comments = read_csv(path)
    assert comments[-1]["text"] == "HFO?, maybe" and comments[0]["duration"] == "0" and comments[0]["note"] == ""
    assert comments[0]["channel"] == "ALL" and comments[-1]["channel"] == "A"                 # not attached / channel A
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}", comments[0]["datetime"])

    lines = _lines(out / "2020" / "r1" / "r1_log.jsonl")
    assert lines[0]["type"] == "start" and lines[-1]["type"] == "end" and lines[-1]["status"] == "processed"
    log = read_recording_log(out / "2020" / "r1" / "r1_log.jsonl")
    block = log["blocks"][0]
    assert block["subject"] == "Subject 7" and "inferred" in block["subject_source"]
    assert [c["name"] for c in block["channels"]] == ["A", "B"] and block["channels"][0]["scale"] > 0
    assert block["hfo"]["HFO"]["per_channel"].keys() == {"A", "B"}             # also channels without events
    ev = compare.parse(out / "2020" / "r1" / "r1_HFO_100-250Hz_events.txt")
    assert ev and all(abs(e["s"] / 4000 - 10) < 0.05 for es in ev.values() for e in es)    # the 150-Hz burst at 10 s
    assert sum(len(es) for es in ev.values()) == block["hfo"]["HFO"]["events"]

    runlog = _lines(_top(out, "_log.jsonl"))
    assert runlog[0]["type"] == "run_start" and runlog[-1]["type"] == "run_end"
    assert runlog[-1]["counts"] == {"processed": 3, "failed": 1, "ignored": 4}
    bad = [x for x in runlog if x["type"] == "result" and x["status"] == "failed"][0]
    assert bad["recording"] == "broken/bad.adicht" and "Traceback" in bad["traceback"]
    assert any(x["type"] == "progress" and x["text"].startswith("metadata done") for x in runlog)


def test_resume_force_and_settings(tmp_path):
    _synth(tmp_path / "in" / "r.adicht", 1)
    out = tmp_path / "out"
    run(tmp_path / "in", out, settings_mod.load(), say=lambda s: None)
    run(tmp_path / "in", out, settings_mod.load(), say=lambda s: None)
    assert _summary(out)["r.adicht"]["status"] == "skipped"
    run(tmp_path / "in", out, settings_mod.load(), force=True, say=lambda s: None)
    assert _summary(out)["r.adicht"]["status"] == "processed"
    yml = tmp_path / "s.yaml"
    yml.write_text("steps: {edf: true}\n")
    run(tmp_path / "in", out, settings_mod.load(yml), say=lambda s: None)      # other settings: done again
    names = {p.name for p in (out / "r").iterdir()}
    assert _summary(out)["r.adicht"]["status"] == "processed"
    assert {"r.edf", "r_HFO_100-250Hz_events.txt", "r_pHFO_250-800Hz_summary.txt"} <= names
    yml.write_text("steps: {nonsense: true}\n")
    with pytest.raises(ValueError, match="unknown setting"):
        settings_mod.load(yml)


def test_dry_run(tmp_path):
    _tree(tmp_path / "in")
    out = tmp_path / "out"
    run(tmp_path / "in", out, settings_mod.load(), dry_run=True, say=lambda s: None)
    rows = _summary(out)
    assert rows["2020/r1.adicht"]["status"] == "to process" and rows["broken/bad.adicht"]["status"] == "unreadable"
    assert sorted(p.suffix for p in out.iterdir()) == [".csv", ".jsonl"]
    assert {r["Status"] for r in _report(out)} >= {"to process (dry run)", "unreadable", "not analyzed"}


def test_workers_same_outputs(tmp_path):
    for k in (1, 2):
        _synth(tmp_path / "in" / f"r{k}.adicht", k)
    for w in (1, 2):
        run(tmp_path / "in", tmp_path / f"w{w}", settings_mod.load(), workers=w, say=lambda s: None)
    def outputs(w):                                 # the run's date and time left out of the report's name
        return {re.sub(r"_\d{4}-\d\d-\d\d_\d{6}_", "_", str(p.relative_to(tmp_path / w))): p.read_text()
                for p in (tmp_path / w).rglob("*") if p.suffix in (".csv", ".txt")}
    w1, w2 = outputs("w1"), outputs("w2")
    assert len(w1) == 2 * (4 + 1) + 1                   # 4 HFOApp files, comments; the report
    assert w1 == w2


def test_settings_of_older_versions(tmp_path):
    yml = tmp_path / "s.yaml"
    yml.write_text("detect: {hfoapp_txt: true}\n")
    assert "hfoapp_txt" not in settings_mod.load(yml).detect                    # accepted: always on now
    yml.write_text("steps: {report: true}\nreport: {comment_window_s: 30}\n")             # report: always made
    settings_mod.load(yml)
    yml.write_text("detect: {hfoapp_txt: false}\n")
    with pytest.raises(ValueError, match="hold the events"):
        settings_mod.load(yml)


def test_report_rebuilt_from_the_logs(tmp_path):
    """`hfo-pipeline report` rebuilds _report.csv from the logs only, without detecting again."""
    _tree(tmp_path / "in")
    out = tmp_path / "out"
    run(tmp_path / "in", out, settings_mod.load(), say=lambda s: None)
    first = _top(out, "_report.csv")
    before = {p: p.stat().st_mtime_ns for p in out.rglob("*Hz_events.txt")}
    time.sleep(1.1)                                                              # a new name: one second later
    assert main(["report", str(out)]) == 0
    new = _top(out, "_report.csv")
    assert new != first and new.name.startswith("in_") and new.read_text() == first.read_text()
    assert {p: p.stat().st_mtime_ns for p in out.rglob("*Hz_events.txt")} == before          # not detected again


def test_interrupted_recording_logged_and_redone(tmp_path, monkeypatch):
    """A recording stopped in the middle (process killed) keeps a log saying where; it is redone."""
    from hfo_pipeline import process as process_mod
    _synth(tmp_path / "in" / "r.adicht", 1)
    out = tmp_path / "out"

    def killed(*a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(process_mod, "_detect", killed)
    with pytest.raises(KeyboardInterrupt):
        run(tmp_path / "in", out, settings_mod.load(), say=lambda s: None)
    log = read_recording_log(out / "r" / "r_log.jsonl")["run"]
    assert log["status"] == "running" and log["current_step"] == "detect"
    assert [(s["step"], s["status"]) for s in log["steps"]] == [
        ("describe", "done"), ("metadata", "done"), ("detect", "running")]
    assert any(x.get("recording") == "r.adicht" and x.get("text", "").startswith("metadata done") for x in _lines(_top(out, "_log.jsonl")))
    monkeypatch.undo()
    run(tmp_path / "in", out, settings_mod.load(), say=lambda s: None)
    assert _summary(out)["r.adicht"]["status"] == "processed"


def test_edf_inputs(tmp_path):
    """EDF files: ignored by default, analyzed with inputs: edf: true, same events as the original."""
    from ephys_edf_writer import write_edf
    _synth(tmp_path / "orig" / "r.adicht", 1)
    write_edf(tmp_path / "orig" / "r.adicht", tmp_path / "in")                  # in/r.edf
    out = tmp_path / "out"
    run(tmp_path / "in", out, settings_mod.load(), say=lambda s: None)
    assert _summary(out)["r.edf"]["status"] == "ignored"
    yml = tmp_path / "s.yaml"
    yml.write_text("inputs: {edf: true}\nsteps: {edf: true}\n")
    run(tmp_path / "in", out, settings_mod.load(yml), say=lambda s: None)
    assert _summary(out)["r.edf"]["status"] == "processed"
    assert not (out / "r" / "r.edf").exists()                                   # no EDF copy of an EDF
    run(tmp_path / "orig", tmp_path / "out2", settings_mod.load(), say=lambda s: None)
    for txt in ("r_HFO_100-250Hz_events.txt", "r_pHFO_250-800Hz_events.txt"):     # same events as the original
        assert compare.parse(out / "r" / txt) == compare.parse(tmp_path / "out2" / "r" / txt)
    assert read_recording_log(out / "r" / "r_log.jsonl")["source"]["kind"] == "edf"


def test_formats_selected(tmp_path):
    """Only the selected kinds are recordings; the others are listed with the reason."""
    _tree(tmp_path)
    items = {str(i.path.relative_to(tmp_path)): i for i in discover(tmp_path, formats={"neuralynx"})}
    assert items["2023/sess"].is_recording
    assert not items["2020/r1.adicht"].is_recording
    assert items["2020/r1.adicht"].reason == "LabChart recording: format not selected"


def test_report_table(tmp_path):
    """_report.csv: one row per recording, subject and channel (montage, comments, events per
    band); one row per failed recording and per file not analyzed, with the reason."""
    _tree(tmp_path / "in")
    out = tmp_path / "out"
    run(tmp_path / "in", out, settings_mod.load(), say=lambda s: None)
    rows = _report(out)
    assert list(rows[0])[:13] == ["Recording", "Subject", "Block", "Channel", "Status", "Problem", "Start",
                                  "Duration (h)", "Sampling rate (Hz)", "Reference", "Low cutoff (Hz)",
                                  "High cutoff (Hz)", "Comments"]
    assert {"HFO events", "HFO per hour", "pHFO events", "pHFO per hour"} <= set(rows[0])
    r1 = {r["Channel"]: r for r in rows if r["Recording"] == "2020/r1.adicht"}
    assert set(r1) == {"A", "B"} and r1["A"]["Status"] == "done" and r1["A"]["Subject"] == "Subject 7"
    assert r1["A"]["Comments"] == "2" and r1["A"]["Sampling rate (Hz)"] == "4000"
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}", r1["A"]["Start"])
    assert int(r1["A"]["HFO events"]) + int(r1["B"]["HFO events"]) > 0
    sess = [r for r in rows if r["Recording"] == "2023/sess"]
    assert {(r["Subject"], r["Channel"]) for r in sess} == {("R1", "C1"), ("R1", "C2"), ("R2", "C1"), ("R2", "C2")}
    bad = [r for r in rows if r["Recording"] == "broken/bad.adicht"]
    assert len(bad) == 1 and bad[0]["Status"] == "failed" and bad[0]["Problem"] and bad[0]["Channel"] == ""
    notes = [r for r in rows if r["Recording"] == "notes.txt"]
    assert len(notes) == 1 and notes[0]["Status"] == "not analyzed" and notes[0]["Problem"]
    run(tmp_path / "in", out, settings_mod.load(), say=lambda s: None)          # resumed
    assert {r["Status"] for r in _report(out) if r["Recording"] == "2020/r1.adicht"} == {"done in an earlier run"}


@pytest.mark.parametrize("workers", [1, 2])
def test_default_output_and_temporary_files(tmp_path, monkeypatch, workers):
    """No -o: results in <input>_results next to the input; block processing's temporary
    files inside it (hidden folder), removed at the end."""
    import tempfile
    from hfo_detect import blocked
    rec = tmp_path / "recs"
    _synth(rec / "r1.adicht", 1)
    _synth(rec / "r2.adicht", 2)
    seen = []
    original = blocked.Workspace.__init__

    def spy(self, tmp_dir=None):
        original(self, tmp_dir)
        seen.append(str(self.path))
    if workers == 1:
        monkeypatch.setattr(blocked.Workspace, "__init__", spy)
    (tmp_path / "s.yaml").write_text("detect: {processing: {mode: blocks}}\n")
    before = tempfile.gettempdir()
    assert main(["run", str(rec), "-c", str(tmp_path / "s.yaml"), "-w", str(workers)]) == 0
    out = tmp_path / "recs_results"
    assert (out / "r1" / "r1_log.jsonl").exists() and (out / "r2" / "r2_log.jsonl").exists()
    assert not list(out.glob(".tmp-*"))                                  # removed
    assert tempfile.gettempdir() == before                               # restored
    if workers == 1:
        assert seen and all(Path(p).parent.parent == out and Path(p).parent.name.startswith(".tmp-") for p in seen)
    assert {i["status"] for i in _summary(out).values()} == {"processed"}


@pytest.mark.parametrize("band", ["{name: X, detector: foo}", "{name: X, detector: ste, params: {sd_thresh: 3}}"])
def test_wrong_bands_stop_before_the_run(tmp_path, band, capsys):
    _tree(tmp_path / "in")
    (tmp_path / "s.yaml").write_text(f"detect:\n  bands:\n    - {band}\n")
    assert main(["run", str(tmp_path / "in"), "-o", str(tmp_path / "out"), "-c", str(tmp_path / "s.yaml"),
                 "--dry-run"]) == 1
    assert "error:" in capsys.readouterr().err and not (tmp_path / "out").exists()


def test_band_above_half_the_sampling_rate_skipped(tmp_path):
    """A 1-kHz recording: the 250-800 Hz band cannot be filtered, the 100-250 Hz one is analyzed."""
    (tmp_path / "in").mkdir()
    rng = np.random.default_rng(0)
    write_synthetic(tmp_path / "in" / "r.adicht", [SynthChannel("A")],
                    [SynthRecord(ticks=60000, data={0: np.round(rng.normal(0, 100, 60000)).astype(int)})],
                    tick_rate=1000)
    run(tmp_path / "in", tmp_path / "out", settings_mod.load(), say=lambda s: None)
    files = sorted(p.name for p in (tmp_path / "out" / "r").iterdir())
    assert "r_HFO_100-250Hz_events.txt" in files and not any("pHFO" in f for f in files)
    rows = _report(tmp_path / "out")
    assert rows[0]["Status"] == "done" and rows[0]["HFO events"] != "" and rows[0]["pHFO events"] == ""
    assert "pHFO (250-800 Hz) skipped" in rows[0]["Problem"]

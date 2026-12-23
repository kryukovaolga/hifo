"""Browser adapter: runs the pipeline (hfo_pipeline) inside Pyodide, in a Web Worker.

The packages of src/ are used as they are. Browser-specific parts:
- readers without memory map (np.memmap cannot map a browser File): WebEdfReader reads the
  same EDF records with seek/read (same samples, same numbers); WebBlockSource keeps no
  count cache (it would live in WebAssembly memory, 4 GB at most); .adicht files are read in
  pieces (ephys_file_readers.adicht_lazy);
- block processing's scratch arrays on the browser's private disk (OPFS), through the sync
  access handles worker.js opens (HandleStore, see hfo_detect.scratch);
- EDF copies and the results .zip written to the private disk (HandleFile);
- the pipeline's log lines relayed to the page (_Relay).

Entry points (worker.js; test/check.mjs runs the same ones in Node): pipeline_discover,
pipeline_check, pipeline_process, pipeline_finish, pipeline_edf_names, pipeline_edf,
zip_start / zip_add / zip_finish.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import numpy as np

import ephys_file_readers.adicht
from hfo_detect import __version__, blocked, pipeline, source
from hfo_detect.edf import EdfReader, read_header

CHUNK_BYTES = 32 << 20  # raw bytes read at a time

# Names of the scratch arrays blocked.py, ste.py and sll.py ask for (worker.js opens one OPFS file each).
SCRATCH_NAMES = ("bandpass", "notch_a", "notch_b", "envelope", "rms", "energy")

# .adicht files are read in pieces: mmap would copy them whole into WebAssembly memory.
ephys_file_readers.adicht.READ_IN_PIECES = True


class WebEdfReader(EdfReader):
    """EdfReader without memory map: records are read with seek/read."""

    def __init__(self, path):
        self.header = read_header(path)
        h = self.header
        self._record_len = sum(h.samples_per_record)
        self._offsets = np.concatenate([[0], np.cumsum(h.samples_per_record)[:-1]])
        self._f = open(h.path, "rb")

    def _records(self, r0: int, r1: int) -> np.ndarray:
        self._f.seek(self.header.header_bytes + r0 * self._record_len * 2)
        buf = self._f.read((r1 - r0) * self._record_len * 2)
        return np.frombuffer(buf, dtype="<i2").reshape(r1 - r0, self._record_len)

    def read_range(self, index: int, start: int, stop: int) -> np.ndarray:
        h = self.header
        spr = h.samples_per_record[index]
        o = self._offsets[index]
        r0, r1 = start // spr, (stop - 1) // spr + 1
        out = np.empty((r1 - r0) * spr, dtype=np.float64)
        step = max(1, CHUNK_BYTES // (self._record_len * 2))
        for r in range(r0, r1, step):
            e = min(r + step, r1)
            raw = self._records(r, e)[:, o:o + spr]
            np.multiply(raw, h.calibration[index], out=out[(r - r0) * spr:(e - r0) * spr]
                        .reshape(e - r, spr), dtype=np.float64)
        return out[start - r0 * spr:stop - r0 * spr]

    def read_channel(self, index: int) -> np.ndarray:
        return self.read_range(index, 0, self.header.n_samples)

    def close(self) -> None:
        self._f.close()


pipeline.EdfReader = WebEdfReader


class WebBlockSource(source.BlockSource):
    """A block of an original recording, without count cache: in the browser a scratch file
    would live in WebAssembly memory (4 GB at most), so block processing decodes the samples
    again for each band."""

    cached = None


class HandleStore:
    """Byte store (see hfo_detect.scratch) on an OPFS FileSystemSyncAccessHandle, or any JS
    object with the same read/write/truncate/flush methods (the Node test uses files)."""

    def __init__(self, handle, nbytes: int):
        from js import Object  # Pyodide only
        from pyodide.ffi import to_js
        self.handle = handle
        self._at = lambda offset: to_js({"at": offset}, dict_converter=Object.fromEntries)
        handle.truncate(nbytes)

    def read_into(self, offset: int, out: memoryview) -> None:
        from js import Uint8Array
        buf = Uint8Array.new(len(out))
        if self.handle.read(buf, self._at(offset)) != len(out):
            raise OSError("short read from scratch storage")
        buf.assign_to(out)

    def write(self, offset: int, data: memoryview) -> None:
        from js import Uint8Array
        buf = Uint8Array.new(len(data))
        buf.assign(data)
        self.handle.write(buf, self._at(offset))

    def close(self) -> None:
        self.handle.truncate(0)  # frees the disk space; the handle stays open for reuse
        self.handle.flush()


class _Relay(logging.Handler):
    """Forward the pipeline's log lines (one per channel) to the page."""

    def __init__(self, post):
        super().__init__(logging.INFO)
        self.post = post

    def emit(self, record):
        self.post(json.dumps({"level": record.levelname, "msg": record.getMessage()}))


class HandleFile:
    """Writable, seekable binary file on a sync access handle (ephys_edf_writer.writer)."""

    def __init__(self, handle):
        from js import Object  # Pyodide only
        from pyodide.ffi import to_js
        self.handle, self.pos = handle, 0
        self._at = lambda offset: to_js({"at": offset}, dict_converter=Object.fromEntries)
        handle.truncate(0)

    def write(self, data) -> int:
        from js import Uint8Array
        data = memoryview(data).cast("B")
        buf = Uint8Array.new(len(data))
        buf.assign(data)
        if self.handle.write(buf, self._at(self.pos)) != len(data):
            raise OSError("short write to the browser's disk")
        self.pos += len(data)
        return len(data)

    def seek(self, offset: int, whence: int = 0) -> int:
        self.pos = offset + (0, self.pos, int(self.handle.getSize()))[whence]
        return self.pos

    def tell(self) -> int:
        return self.pos

    def seekable(self) -> bool:
        return True

    def truncate(self, size: int | None = None) -> int:
        size = self.pos if size is None else size
        self.handle.truncate(size)
        return size

    def flush(self) -> None:
        self.handle.flush()

    def close(self) -> None:
        self.handle.flush()

    def __enter__(self) -> "HandleFile":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


# ---- the pipeline in the browser (hfo_pipeline): the folder the user chose is mounted at
# IN_ROOT (worker.js), results go to OUT_ROOT (memory) and are handed to the page, which
# writes them into the chosen folder or a .zip. Same functions as `hfo-pipeline run`.

IN_ROOT, OUT_ROOT, FINAL_ROOT = "/data", "/results", "/final"

# the browser readers (no memory map; no count cache in WebAssembly memory; progress hooks)
source.BlockSource = WebBlockSource
source.EdfReader = WebEdfReader


def pipeline_discover(formats_json: str) -> str:
    """Recordings and ignored files of the mounted folder; formats_json: the kinds selected
    in the page (["labchart", "neuralynx", "edf"])."""
    from hfo_pipeline.discover import discover
    items = discover(IN_ROOT, formats=set(json.loads(formats_json)))
    return json.dumps([{"path": str(i.path.relative_to(IN_ROOT)), "kind": i.kind, "reason": i.reason}
                       for i in items])


def _item(path: str, kind: str):
    from hfo_pipeline.discover import Item
    return Item(Path(IN_ROOT) / path, kind)


def pipeline_check(path: str, kind: str) -> str:
    """Dry run of one recording: its blocks (subject, start, length, channels, comments)."""
    from hfo_pipeline.process import describe
    try:
        return json.dumps({"path": path, "blocks": describe(_item(path, kind))})
    except Exception as e:                              # unreadable: reported, the check goes on
        return json.dumps({"path": path, "error": f"{type(e).__name__}: {e}"})


def pipeline_edf_names(path: str) -> str:
    """Names of the EDF copies the pipeline's EDF step will write for a recording (one per
    block and subject, as ephys_edf_writer names them), so that the worker can open their
    files beforehand; none if the recording cannot be read (the EDF step then reports why)."""
    from ephys_file_readers import open_recording
    try:
        with open_recording(Path(IN_ROOT) / path) as rec:
            return json.dumps([f"{rec.stem(b)}.edf" for b in rec.blocks])
    except ValueError:
        return json.dumps([])


def pipeline_process(path: str, kind: str, settings_json: str, post, scratch=None) -> str:
    """Process one recording (hfo_pipeline.process) into OUT_ROOT; return its log and all the
    files written (text), then free them. post(message JSON): steps and channels done."""
    import shutil
    from hfo_pipeline import settings as settings_mod
    from hfo_pipeline.process import output_folder, process
    st = settings_mod.from_dict(json.loads(settings_json), source="web app")
    handler = _Relay(post)
    lg = logging.getLogger("hfo_detect")
    lg.addHandler(handler)
    lg.setLevel(logging.INFO)
    if scratch is not None and type(scratch).__name__ != "JsNull":
        blocked.Workspace.store_factory = staticmethod(
            lambda name, nbytes: HandleStore(getattr(scratch, name), nbytes))
    item = _item(path, kind)
    try:
        log = process(item, Path(IN_ROOT), Path(OUT_ROOT), st,
                      notify=lambda label, text: post(json.dumps({"step": text, "recording": path})))
    finally:
        blocked.Workspace.store_factory = None
        lg.removeHandler(handler)
    folder = output_folder(item, Path(IN_ROOT), Path(OUT_ROOT))
    files = [{"path": str(f.relative_to(OUT_ROOT)), "text": f.read_text(encoding="utf-8")}
             for f in sorted(folder.rglob("*")) if f.is_file()]
    shutil.rmtree(folder, ignore_errors=True)
    return json.dumps({"log": log, "files": files})


def pipeline_finish(items_json: str, logs_json: str, settings_json: str, progress_json: str, started: str,
                    input_name: str = "input") -> str:
    """The run's files (the same functions as the command line): _log.jsonl (run_start, the
    progress lines the page collected, one result and one item per file, run_end) and
    _report.csv, from the recordings' logs. logs_json: {input path: {"path": the log's path in
    the results, "text": its lines}}."""
    import shutil
    from hfo_pipeline import run as run_mod
    from hfo_pipeline import settings as settings_mod
    from hfo_pipeline.discover import Item
    from hfo_pipeline.process import append_line
    import datetime as dt
    from hfo_pipeline.report import LOG_SUFFIX, read_recording_log, run_prefix, write_report
    shutil.rmtree(FINAL_ROOT, ignore_errors=True)
    out = Path(FINAL_ROOT)
    out.mkdir(parents=True)
    st = settings_mod.from_dict(json.loads(settings_json), source="web app")
    prefix = run_prefix(input_name, dt.datetime.fromisoformat(started.replace("Z", "+00:00")).astimezone())
    run_log = out / f"{prefix}{LOG_SUFFIX}"

    def log(line_type, /, **fields):
        append_line(run_log, {"type": line_type, "time": fields.pop("time", None) or run_mod._now(), **fields})

    items = [Item(Path(IN_ROOT) / i["path"], i["kind"], i["reason"]) for i in json.loads(items_json)]
    n_rec = sum(i.is_recording for i in items)
    log("run_start", time=started, input="(folder chosen in the browser)", input_name=input_name,
        output="(hfo-results.zip)", dry_run=False,
        settings={"source": "web app", "fingerprint": st.fingerprint(), "values": st.values},
        versions={"hfo_detect": __version__, "browser": True}, recordings=n_rec, others=len(items) - n_rec)
    for line in json.loads(progress_json):
        log(line.pop("type", "progress"), **line)
    rows = {i.path: {"status": "ignored", "reason": i.reason} for i in items if not i.is_recording}
    for k, (path, f) in enumerate(json.loads(logs_json).items(), 1):
        target = out / f["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f["text"], encoding="utf-8")
        rec = read_recording_log(target)
        rec["output"] = str(target.parent)
        rows[Path(IN_ROOT) / path] = run_mod.row(rec)
        r = rec["run"]
        log("result", recording=path, n=k, of=n_rec, status=r["status"], seconds=r["seconds"],
            warnings=r["warnings"], error=r["error"], traceback=r["traceback"])
    counts = run_mod.write_items(items, rows, Path(IN_ROOT), out, log)
    report = write_report(out, prefix)
    log("run_end", counts=counts, report=report.name)
    files = {p.name: p.read_text(encoding="utf-8") for p in (run_log, report)}
    return json.dumps({"counts": counts, "files": files})


def pipeline_edf(path: str, kind: str, handles, post) -> str:
    """EDF copies of one recording (the pipeline's EDF step, ephys_edf_writer), written through
    handles {edf name: sync access handle} (the browser's private disk); returns the folder
    they belong to, relative to the results (the same tree as the tables)."""
    from ephys_edf_writer import write_edf
    from hfo_pipeline.process import output_folder
    item = _item(path, kind)
    folder = output_folder(item, Path(IN_ROOT), Path(OUT_ROOT))
    last = [0.0]

    def progress(block, fraction):
        now = time.monotonic()
        if now - last[0] > 0.5 or fraction >= 1:
            last[0] = now
            post(json.dumps({"edf": {"block": block, "fraction": fraction}}))

    handler = _Relay(post)
    lg = logging.getLogger("ephys_edf_writer")
    lg.addHandler(handler)
    try:
        outs = write_edf(item.path, folder, edf_opener=lambda p: HandleFile(getattr(handles, p.name)), progress=progress)
    finally:
        lg.removeHandler(handler)
    return json.dumps({"folder": str(folder.relative_to(OUT_ROOT)), "files": [o.edf.name for o in outs]})


# ---- the results .zip, built one recording at a time on the browser's private disk (the
# texts of a large run do not fit in memory); the page downloads the file from there.
_ZIP = None


def zip_start(handle) -> None:
    import zipfile
    global _ZIP
    _ZIP = zipfile.ZipFile(HandleFile(handle), "w", zipfile.ZIP_DEFLATED)


def zip_add(files_json: str) -> None:
    """{path: text} appended to the open .zip."""
    for path, text in json.loads(files_json).items():
        _ZIP.writestr(path, text)


def zip_finish() -> None:
    global _ZIP
    _ZIP.close()
    _ZIP = None



VERSION = __version__

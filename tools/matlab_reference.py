"""HFOApp's results on the test recordings, computed in MATLAB: make them, compare with hifo.

    python3 tools/matlab_reference.py make --hfoapp HFOAPP_DIR [--matlab PATH]
    python3 tools/matlab_reference.py compare

make: runs HFOApp's automatic detection without its GUI (tools/matlab/run_hfoapp.m) for
every case of tests/data/matlab/cases.yaml on every recording of tests/data/recordings/,
and writes tests/data/matlab/<case>/<recording>.csv (one row per event, full precision).
Needs MATLAB with the Signal Processing Toolbox (fir1, findpeaks, buffer) and, for the
RippleLab cases, the Statistics and Machine Learning Toolbox (zscore); `make --only CASE...`
runs some cases only; HFOApp from
https://github.com/zelanolab/hfoapp (unzipped folder, used as it is).

compare: runs hfo_detect on the same cases and prints, per case and recording, the events
found by both, by one only, and the largest relative differences of NoCycles, PeakZscore
and AvgFreq. tests/test_matlab_reference.py checks the same thing.
"""

from __future__ import annotations

import argparse
import csv
import math
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hfo_detect import config, pipeline  # noqa: E402

DATA = ROOT / "tests" / "data"
CASES = DATA / "matlab" / "cases.yaml"
RECORDINGS = DATA / "recordings"
MFILES = ROOT / "tools" / "matlab"


def load_cases() -> tuple[list[str], dict[str, config.Config]]:
    d = yaml.safe_load(CASES.read_text())
    cases = {name: config.from_dict({**(c or {}), "processing": {"mode": "whole"}}, source=name)
             for name, c in d["cases"].items()}
    return d["recordings"], cases


def matlab_struct(cfg: config.Config) -> str:
    """The cfg_in struct of run_hfoapp.m for one config."""
    d = config.as_dict(cfg)
    p = d["params"]
    v = {
        "detector": {"ripplelab_hilbert": "ripplelab", "ste": "ste", "sll": "sll", "mni": "mni"}.get(d["detector"], "hfoapp"),
        "low": d["bandpass"]["freq"][0], "high": d["bandpass"]["freq"][1],
        "bptype": d["bandpass"]["type"],
        "notch": int(d["notch"]["enabled"]), "notch_freq": d["notch"]["freq"],
        "notch_type": d["notch"]["type"], "notch_bandwidth": d["notch"]["bandwidth"],
        "epoch": None if p["epoch"] == "whole" else p["epoch"],
        "onset": p.get("z_thresh", 3), "inclusion": p.get("peak_thresh", 5),
        "cycles": p.get("nocycle_thresh", 3),
        "sd": p.get("sd_thresh", 5), "min_dur_ms": p.get("min_dur_ms", 10),
        "rms_win_ms": p.get("rms_window_ms", 3), "rms_sd": p.get("rms_sd_thresh", 5),
        "rms_min_ms": p.get("min_dur_ms", 6), "rms_gap_ms": p.get("min_gap_ms", 10),
        "rms_peaks": p.get("min_peaks", 6), "rms_peak_sd": p.get("peak_sd_thresh", 3),
        "sll_win_ms": p.get("window_ms", 5), "sll_percent": p.get("percentile", 97.5),
        "sll_min_ms": p.get("min_dur_ms", 12), "sll_equal": int(bool(p.get("equalize", False))),
        "mni_chf_epoch": p.get("chf_epoch_s", 60), "mni_chf_pct": p.get("chf_percentile", 95),
        "mni_min_ms": p.get("min_dur_ms", 10), "mni_gap_ms": p.get("min_gap_ms", 10),
        "mni_pct": p.get("percentile", 99.9999), "mni_bs_ms": p.get("baseline_window_ms", 125),
        "mni_bs_shift": p.get("baseline_shift", 0.5), "mni_bs_thr": p.get("baseline_thresh", 0.67),
        "mni_bs_min": p.get("baseline_min_s", 5), "seed": p.get("seed", 0),
        "channels": [] if d["channels"] == "all" else d["channels"],
        "evtype": d["event_type"],
    }

    def m(x):
        if x is None:
            return "[]"
        if isinstance(x, str):
            return f"'{x}'"
        if isinstance(x, list):    # a cell array, wrapped once more: struct() would expand it
            return "{{" + ",".join(f"'{c}'" for c in x) + "}}"
        return repr(x)
    return "struct(" + ",".join(f"'{k}',{m(x)}" for k, x in v.items()) + ")"


def make(hfoapp: Path, matlab: str, only: list[str] | None = None) -> None:
    recordings, cases = load_cases()
    if only:
        unknown = set(only) - set(cases)
        if unknown:
            raise SystemExit(f"unknown case(s): {sorted(unknown)}")
        cases = {k: v for k, v in cases.items() if k in only}
    lines = [f"addpath('{MFILES}');"]
    for name, cfg in cases.items():
        (DATA / "matlab" / name).mkdir(parents=True, exist_ok=True)
        for r in recordings:
            lines.append(f"run_hfoapp('{hfoapp.resolve()}', '{RECORDINGS / (r + '.edf')}', "
                         f"'{DATA / 'matlab' / name / (r + '.csv')}', {matlab_struct(cfg)});")
    script = DATA / "matlab" / "make_all_cases.m"   # a MATLAB name: no leading "_"
    script.write_text("\n".join(lines) + "\n")
    try:
        subprocess.run([matlab, "-batch", f"run('{script}')"], check=True)
    finally:
        script.unlink()


Key = tuple[str, int, int]          # channel, first and last sample (1-based, as MATLAB)


def port_events(recording: str, cfg: config.Config) -> dict[Key, tuple[float, float, float]]:
    res = pipeline.run(RECORDINGS / f"{recording}.edf", cfg)
    return {(c.label, int(c.events.location[k][0]), int(c.events.location[k][1])):
            (float(c.events.no_cycles[k]), float(c.events.peak_zscore[k]), float(c.events.avg_freq[k]))
            for c in res.channels for k in range(len(c.events))}


def matlab_events(case: str, recording: str) -> dict[Key, tuple[float, float, float]]:
    with open(DATA / "matlab" / case / f"{recording}.csv", newline="") as fh:
        return {(r["channel"], int(r["start"]), int(r["end"])):
                (float(r["no_cycles"]), float(r["peak_zscore"]), float(r["avg_freq"]))
                for r in csv.DictReader(fh)}


def rel(a: float, b: float) -> float:
    """Relative difference; 0 when both are NaN (STE has no PeakZscore)."""
    if a == b or (math.isnan(a) and math.isnan(b)):
        return 0.0
    return abs(a - b) / max(abs(a), abs(b))


def compare() -> int:
    recordings, cases = load_cases()
    print(f"{'case':20} {'recording':14} {'MATLAB':>6} {'hifo':>6} {'same':>6} {'only M':>6} {'only h':>6}"
          "  max rel diff (cycles, peak z, freq)")
    bad = 0
    for name, cfg in cases.items():
        for r in recordings:
            m, p = matlab_events(name, r), port_events(r, cfg)
            same = m.keys() & p.keys()
            diffs = [max((rel(m[k][i], p[k][i]) for k in same), default=0.0) for i in range(3)]
            bad += len(m.keys() ^ p.keys())
            print(f"{name:20} {r:14} {len(m):6} {len(p):6} {len(same):6} {len(m.keys() - p.keys()):6} "
                  f"{len(p.keys() - m.keys()):6}  " + ", ".join(f"{d:.1e}" for d in diffs))
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    mk = sub.add_parser("make", help="run HFOApp in MATLAB, write tests/data/matlab/")
    mk.add_argument("--hfoapp", type=Path, required=True, help="HFOApp folder")
    mk.add_argument("--matlab", default="matlab", help="the matlab executable (default: on PATH)")
    mk.add_argument("--only", nargs="+", metavar="CASE", help="only these cases")
    sub.add_parser("compare", help="compare hfo_detect with the MATLAB results")
    a = ap.parse_args()
    if a.cmd == "make":
        make(a.hfoapp, a.matlab, a.only)
        return 0
    return compare()


if __name__ == "__main__":
    sys.exit(main())

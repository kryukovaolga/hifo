"""EDF (or a block of an original recording) + Config -> per-channel events
(HFOApp automatic mode, all selected channels)."""

from __future__ import annotations

import logging
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path

from .config import Config
from .detectors import Events, detect_hilbert, detect_hilbert_blocked
from .mni import detect_mni, detect_mni_blocked
from .sll import detect_sll, detect_sll_blocked
from .ste import detect_ste, detect_ste_blocked
from .edf import EdfHeader, EdfReader

log = logging.getLogger(__name__)


@dataclass
class ChannelResult:
    label: str
    events: Events


@dataclass
class RunResult:
    header: EdfHeader               # or source.SourceHeader (same fields used)
    labels: list[str]            # all channel labels after duplicate handling (EDF order)
    channels: list[ChannelResult]
    config: Config


def _labels(raw: list[str], policy: str) -> tuple[list[str], list[int]]:
    """Return (labels, indices to analyze).

    'hfoapp': HFOApp looks channels up by label (ismember -> first match), so a
              duplicated label is analyzed once, with the data of its first channel.
    'rename': duplicates become 'A1#2', 'A1#3', ... and every channel is analyzed.
    """
    if policy == "rename":
        seen: dict[str, int] = {}
        out = []
        for lab in raw:
            seen[lab] = seen.get(lab, 0) + 1
            out.append(lab if seen[lab] == 1 else f"{lab}#{seen[lab]}")
        return out, list(range(len(raw)))
    first = {}
    for i, lab in enumerate(raw):
        first.setdefault(lab, i)
    for lab in {l for l in raw if raw.count(l) > 1}:
        log.warning("duplicate channel label %r: only the first one is analyzed (HFOApp behavior)", lab)
    return list(raw), sorted(first.values())


@dataclass
class _Plan:
    """What one config does on one recording: channels, detector arguments, processing."""
    labels: list[str]
    to_analyze: list[int]
    kwargs: dict                 # common + detector arguments
    blocks: bool
    whole_fn: object = detect_hilbert
    blocked_fn: object = detect_hilbert_blocked
    channel_index: bool = False  # the detector takes the channel's position (MNI's random numbers)
    block: int = 0
    margin: int = 0


def _plan(h, cfg: Config) -> _Plan:
    labels, to_analyze = _labels(h.labels, cfg.duplicate_labels)
    if cfg.channels != "all":
        wanted = list(cfg.channels)
        missing = set(wanted) - set(labels)
        if missing:
            raise ValueError(f"channels not found in EDF: {sorted(missing)}")
        to_analyze = [i for i in to_analyze if labels[i] in wanted]

    srate = h.srate
    n = h.n_samples
    p = cfg.params
    # HFOApp's default epoch is the "length" of the time range: diff(xrange) / srate,
    # i.e. (n - 1) samples, not n.
    epoch = (n - 1) / srate if p.get("epoch", "whole") == "whole" else float(p["epoch"])
    common = dict(bpfreq=cfg.bpfreq, bptype=cfg.bptype, notch=cfg.notch,
                  notch_freq=cfg.notch_freq, notch_type=cfg.notch_type,
                  notch_bandwidth=cfg.notch_bandwidth, epoch=epoch)

    fns = (detect_hilbert, detect_hilbert_blocked)
    if cfg.detector == "hfoapp_hilbert":
        det = dict(z_thresh=p["z_thresh"], peak_thresh=p["peak_thresh"],
                   nocycle_thresh=p["nocycle_thresh"], avg_method="mov")
    elif cfg.detector == "ripplelab_hilbert":
        det = dict(z_thresh=p["sd_thresh"], peak_thresh=p["sd_thresh"],
                   dur_thresh=p["min_dur_ms"] / 1000, avg_method="epoch")
    elif cfg.detector == "ste":
        det = {k: p[k] for k in ("rms_window_ms", "rms_sd_thresh", "min_dur_ms", "min_gap_ms",
                                 "peak_sd_thresh", "min_peaks")}
        fns = (detect_ste, detect_ste_blocked)
    elif cfg.detector == "sll":
        det = dict(window_ms=p["window_ms"], percentile=p["percentile"],
                   min_dur_ms=p["min_dur_ms"], equalize_spectrum=bool(p["equalize"]))
        fns = (detect_sll, detect_sll_blocked)
    else:  # mni
        det = {k: p[k] for k in ("chf_epoch_s", "chf_percentile", "min_dur_ms", "min_gap_ms",
                                 "percentile", "baseline_window_ms", "baseline_shift",
                                 "baseline_thresh", "baseline_min_s", "seed")}
        fns = (detect_mni, detect_mni_blocked)

    proc = cfg.processing
    blocks = proc["mode"] == "blocks" or (proc["mode"] == "auto" and n > proc["max_whole_samples"])
    plan = _Plan(labels, to_analyze, {**common, **det}, blocks, *fns, channel_index=cfg.detector == "mni")
    if blocks:
        plan.block = int(round(proc["block_seconds"] * srate))
        plan.margin = int(round(proc["margin_seconds"] * srate))
        log.info("block processing: %d-sample blocks, %d-sample envelope margins", plan.block, plan.margin)
    return plan


def skip_reason(cfg: Config, srate: float) -> str | None:
    """Why a band cannot be analyzed at this sampling rate (None if it can): its upper edge
    must be below half the sampling rate, or the band-pass filter cannot be made."""
    low, high = cfg.bpfreq
    if high >= srate / 2:
        name = f"{cfg.name} " if cfg.name else ""
        return (f"band {name}({low:g}-{high:g} Hz) skipped: its upper edge is not below half the "
                f"sampling rate ({srate / 2:g} Hz)")
    return None


def run(source, cfg: Config) -> RunResult:
    """source: an EDF path, or an open reader with the same interface (source.BlockSource:
    a block of an original recording, read directly)."""
    ctx = EdfReader(source) if isinstance(source, (str, Path)) else nullcontext(source)
    with ctx as reader:
        res = run_bands(reader, [cfg])[0]
        if res is None:
            raise ValueError(skip_reason(cfg, reader.header.srate))
        return res


def run_bands(source, cfgs: list[Config]) -> list[RunResult | None]:
    """Several configs (bands) on one recording, one RunResult each, the same as calling
    run() once per config; None for a band the sampling rate does not allow (skip_reason,
    logged as a warning), so the other bands are still analyzed. Each channel is read once for all of them: in memory for
    whole-signal processing; for block processing a reader with a `cached` method (an
    original recording, whose samples must be decoded) keeps the channel's integer counts
    in memory or in a scratch file, while an EDF is read again (memory-mapped, cheap)."""
    ctx = EdfReader(source) if isinstance(source, (str, Path)) else nullcontext(source)
    with ctx as reader:
        h = reader.header
        srate, n = h.srate, h.n_samples
        skipped = [skip_reason(cfg, srate) for cfg in cfgs]
        for why in filter(None, skipped):
            log.warning(why)
        keep = [k for k, why in enumerate(skipped) if why is None]
        if not keep:
            return [None] * len(cfgs)
        out = run_bands(reader, [cfgs[k] for k in keep]) if len(keep) < len(cfgs) else None
        if out is not None:
            full: list[RunResult | None] = [None] * len(cfgs)
            for k, r in zip(keep, out):
                full[k] = r
            return full
        plans = [_plan(h, cfg) for cfg in cfgs]
        results: list[list[ChannelResult]] = [[] for _ in cfgs]
        for i in sorted(set().union(*(p.to_analyze for p in plans))):
            todo = [(k, p) for k, p in enumerate(plans) if i in p.to_analyze]
            # read once when several whole-signal bands need it; with one, pass it directly
            # (no local name) so the detector can free it early, as before
            signal = reader.read_channel(i) if sum(not p.blocks for _, p in todo) > 1 else None
            cache = (reader.cached(i, cfgs[0].processing["tmp_dir"])
                     if callable(getattr(reader, "cached", None)) and sum(p.blocks for _, p in todo) > 1
                     else nullcontext(None))
            with cache as cached:
                read = cached.read_range if cached is not None else (lambda s, e, i=i: reader.read_range(i, s, e))
                for k, p in todo:
                    extra = {"channel_index": p.to_analyze.index(i)} if p.channel_index else {}
                    if p.blocks:
                        ev = p.blocked_fn(read, n, srate, block=p.block, margin=p.margin,
                                      tmp_dir=cfgs[k].processing["tmp_dir"], **p.kwargs, **extra)
                    else:
                        # the detector does not modify the signal: the same array serves every band
                        ev = p.whole_fn(signal if signal is not None else reader.read_channel(i),
                                      srate, **p.kwargs, **extra)
                    log.info("%s: %d events", p.labels[i], len(ev))
                    results[k].append(ChannelResult(p.labels[i], ev))
            del signal

    return [RunResult(header=h, labels=p.labels, channels=res, config=cfg)
            for p, res, cfg in zip(plans, results, cfgs)]

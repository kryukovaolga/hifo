"""Original recordings read directly (no EDF) give the same events as through an EDF; the
default bands; each channel read once for all bands."""

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("adichtion")
from adichtion.synth import SynthChannel, SynthRecord, write_synthetic  # noqa: E402

from helpers import convert  # noqa: E402
from hfo_detect import cli, config, pipeline, source  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def _synth(path: Path, seed: int = 1) -> None:
    rng = np.random.default_rng(seed)
    t = np.arange(80000) / 4000
    burst = (np.abs(t - 10) < 0.02) * 3000 * np.sin(2 * np.pi * 150 * t)     # one 150-Hz burst
    data = {c: np.round(rng.normal(0, 100, t.size) + burst).astype(int) for c in range(2)}
    write_synthetic(path, [SynthChannel("A"), SynthChannel("B")],
                    [SynthRecord(ticks=t.size, data=data, comments=[(40000, 0, "HFO?")])], tick_rate=4000)


def _same_events(a, b) -> None:
    assert [c.label for c in a.channels] == [c.label for c in b.channels]
    for ca, cb in zip(a.channels, b.channels):
        ea, eb = ca.events, cb.events
        assert np.array_equal(ea.location, eb.location), ca.label
        for name in ("avg_freq", "peak_zscore", "no_cycles"):
            assert np.allclose(getattr(ea, name), getattr(eb, name), rtol=1e-9, atol=0), (ca.label, name)


def _direct_vs_edf(original: Path, tmp_path: Path, cfg) -> int:
    """Events read from the original = events read from its EDF; returns the number of events."""
    outs = convert(original, tmp_path, edf=True)
    n = 0
    with source.open_sources(original) as items:
        assert [stem for stem, _ in items] == [o.edf.stem for o in outs]
        for (stem, reader), out in zip(items, outs):
            direct = pipeline.run(reader, cfg)
            via_edf = pipeline.run(out.edf, cfg)
            _same_events(direct, via_edf)
            assert direct.header.start.replace(microsecond=0, tzinfo=None) == via_edf.header.start
            n += sum(len(c.events) for c in direct.channels)
    return n


def test_settings_file_matches_code(tmp_path):
    """configs/pipeline.yaml = the built-in defaults, for the pipeline and for hfo-detect."""
    from hfo_pipeline import settings
    as_list = lambda cfgs: [(c.name, config.as_dict(c)) for c in cfgs]          # noqa: E731
    st = settings.load(ROOT / "configs" / "pipeline.yaml")
    assert as_list(st.bands()) == as_list(config.default_bands())
    assert as_list(config.load_all([ROOT / "configs" / "pipeline.yaml"])) == as_list(config.default_bands())
    assert {k: v for k, v in st.values.items() if k != "detect"} == \
        {k: v for k, v in settings.from_dict({}).values.items() if k != "detect"}
    # band files named in a settings file: relative to it
    (tmp_path / "b.yaml").write_text("name: x\nbandpass: {freq: [40, 80]}\n")
    (tmp_path / "s.yaml").write_text("detect: {bands: [b.yaml], processing: {mode: whole}}\n")
    [c] = config.load_all([tmp_path / "s.yaml"])
    assert (c.name, c.bpfreq, c.processing["mode"]) == ("x", (40.0, 80.0), "whole")


def test_several_configs_need_names(tmp_path):
    for name in ("a", "b"):
        (tmp_path / f"{name}.yaml").write_text("bandpass: {freq: [100, 250]}\n")
    with pytest.raises(ValueError, match="own 'name'"):
        config.load_all([tmp_path / "a.yaml", tmp_path / "b.yaml"])
    assert config.from_dict({"name": "fast ripple!"}).name == "fast-ripple-"


def test_direct_equals_edf_synthetic(tmp_path):
    _synth(tmp_path / "r.adicht")
    cfg = config.default_bands()[0]
    assert _direct_vs_edf(tmp_path / "r.adicht", tmp_path / "out", cfg) >= 1


def test_cli_original_default_bands(tmp_path, capsys):
    _synth(tmp_path / "r.adicht")
    assert cli.main([str(tmp_path / "r.adicht"), "-o", str(tmp_path / "out")]) == 0
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [
        "r_HFO_100-250Hz_events.txt", "r_HFO_100-250Hz_summary.txt",
        "r_pHFO_250-800Hz_events.txt", "r_pHFO_250-800Hz_summary.txt"]
    # one config without a name: HFOApp's file names, as before
    (tmp_path / "empty.yaml").write_text("")                     # = HFOApp's own defaults
    assert cli.main([str(tmp_path / "r.adicht"), "-c", str(tmp_path / "empty.yaml"),
                     "-o", str(tmp_path / "out2")]) == 0
    assert sorted(p.name for p in (tmp_path / "out2").iterdir()) == ["HFOEvents_r.txt", "HFOEvents_r_summary.txt"]


@pytest.mark.parametrize("mode", ["whole", "blocks", "blocks-scratch"])
def test_bands_read_once_same_events(tmp_path, monkeypatch, mode):
    """run_bands (each channel read once for all bands) = one run per band."""
    _synth(tmp_path / "r.adicht")
    if mode == "blocks-scratch":
        monkeypatch.setattr(source, "CACHE_RAM_BYTES", 0)          # counts cached in a scratch file
    cfgs = config.default_bands()
    for c in cfgs:
        c.processing.update(mode="whole" if mode == "whole" else "blocks", block_seconds=5,
                            margin_seconds=1, tmp_dir=str(tmp_path))
    with source.open_sources(tmp_path / "r.adicht") as items:
        reader = items[0][1]
        together = pipeline.run_bands(reader, cfgs)
        for res, cfg in zip(together, cfgs):
            _same_events(res, pipeline.run(reader, cfg))
    assert sum(len(c.events) for r in together for c in r.channels) >= 1
    assert not list(tmp_path.glob("hfo-counts-*"))                    # scratch file removed

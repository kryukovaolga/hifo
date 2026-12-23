# Development

## Environment

```bash
git clone https://github.com/kryukovaolga/hifo.git && cd hifo
python3 -m venv .venv                            # Python >= 3.12
.venv/bin/pip install -r requirements-dev.txt    # exact versions used for validation, + pytest
.venv/bin/pip install -e . --no-deps             # the packages, editable (distribution hifo)
```

| File | Purpose |
|---|---|
| `pyproject.toml` | the distribution `hifo`: packages, commands, **minimum** versions (for use as a library: Python ≥ 3.10) |
| `requirements.txt` | the **exact** versions validated against HFOApp in MATLAB (numpy, scipy, PyYAML, adichtion); Python ≥ 3.12 |
| `requirements-dev.txt` | the above + tests (pytest) + documentation figures |

**Changing a pinned version**: run the tests first. The results depend on numpy and scipy down to the last printed digit, and `adicht_lazy.py` uses internals of adichtion 1.1.0.

## Version

One version for the whole project, in `pyproject.toml`, `CITATION.cff` and every package's `__version__`; `tests/test_version.py` checks they are equal. The web page shows it.

## Tests

```bash
.venv/bin/python -m pytest          # synthetic recordings only, about half a minute
```

No real data is needed or included. Most tests make their own small recordings; `tests/test_matlab_reference.py` compares the detector with HFOApp's results on the two synthetic recordings of `tests/data/` ([validation](hfoapp-validation.md)). GitHub Actions runs the tests at every push (Python 3.12 and 3.13).

## Repository layout

| Folder | Content |
|---|---|
| `src/` | the packages: [`hfo_detect`](../src/hfo_detect/README.md), [`hfo_pipeline`](../src/hfo_pipeline/README.md), [`ephys_file_readers`](../src/ephys_file_readers/README.md), [`ephys_metadata_extractor`](../src/ephys_metadata_extractor/README.md), [`ephys_edf_writer`](../src/ephys_edf_writer/README.md) |
| `configs/` | `pipeline.yaml`: the default settings and bands, every key written out (a test keeps it equal to the code) |
| `tests/` | synthetic tests; `tests/data/` the test recordings and HFOApp's results on them |
| `web/` | the web app ([`web/README.md`](../web/README.md)); `.github/workflows/pages.yml` publishes it on GitHub Pages |
| `hpc/` | scripts for a SLURM cluster ([`docs/hpc.md`](hpc.md)) |
| `tools/` | small scripts, below |
| `docs/` | user documentation |

## Tools

| Script | Use |
|---|---|
| `tools/make_test_recordings.py` | the synthetic recordings of `tests/data/recordings/` |
| `tools/matlab_reference.py make / compare` | HFOApp's results on them, in MATLAB; the comparison ([validation](hfoapp-validation.md)) |
| `tools/compare.py REF.txt PORT.txt [-v]` | compare two HFOApp events files, channel by channel (e.g. HFOApp in MATLAB vs `hfo-detect`) |

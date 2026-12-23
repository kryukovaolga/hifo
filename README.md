# hifo

HFO analysis of LabChart, Neuralynx and EDF recordings — in your browser or on the command line.

- Reads the original files: LabChart `.adicht`, Neuralynx sessions (folder or `.zip`), EDF.
- Detects HFOs with HFOApp's automatic detectors (Hilbert, STE, SLL, MNI), ported from MATLAB and checked event by event.
- Processes whole folder trees, logs errors without stopping, resumes interrupted runs.
- Writes the events in HFOApp's files (they open in EDF Viewer) and one CSV report.
- Gives the same results in the browser, on a laptop or on a cluster.

A research tool, not a medical device: automatic detections must be reviewed by a person.

## Quick start

### In the browser

Open **https://kryukovaolga.github.io/hifo/**, choose the folder with the recordings, follow the steps.
Nothing to install; the recordings never leave the computer. Chrome or Edge recommended.

### Command line

Python ≥ 3.12.

```bash
git clone https://github.com/kryukovaolga/hifo.git && cd hifo
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt && .venv/bin/pip install -e . --no-deps
.venv/bin/hfo-pipeline run RECORDINGS_FOLDER
```

The results go to `RECORDINGS_FOLDER_results`, next to it. Open its `…_report.csv` first: one row per recording, subject and channel.

## Documentation

| Document | Content |
|---|---|
| [What the results contain](docs/outputs.md) | every file and column |
| [How the detectors work](docs/algorithms.md) | step by step |
| [Pipeline](src/hfo_pipeline/README.md) | `hfo-pipeline`: commands, settings, resume, parallel runs |
| [Detector](src/hfo_detect/README.md) | `hfo-detect`: one recording, configuration, as a library |
| [Readers](src/ephys_file_readers/README.md) · [Metadata](src/ephys_metadata_extractor/README.md) · [EDF copies](src/ephys_edf_writer/README.md) | formats, tables, conversion to EDF |
| [On a cluster (SLURM)](docs/hpc.md) | install, jobs, resources |
| [Web app](web/README.md) | how the page works, build, checks |
| [Validation](docs/hfoapp-validation.md) | the same events as HFOApp: test recordings, MATLAB results |
| [Development](docs/development.md) | environment, pinned versions, tests |

## Credits

Designed by **M. Giugliano** and **O. Kryukova** for **G. Curia's Laboratory**.\
Code written with Claude (Anthropic), reviewed and [validated](docs/hfoapp-validation.md) by O. Kryukova.

Detection re-implemented from [HFOApp](https://www.eneuro.org/content/8/5/ENEURO.0509-20.2021) (Zhou et al., eNeuro 2021; [MATLAB code](https://github.com/zelanolab/hfoapp)).\
Results open in [EDF Viewer](https://blog.giugliano.info/EDFviewer/) ([source](https://github.com/mgiugliano/EDFviewer)).\
LabChart files are read with [adichtion](https://github.com/emilwalsted/adichtion).

## License

[GNU GPL v3.0 or later](LICENSE), as HFOApp.

<sub>LabChart, ADInstruments, Neuralynx, Cheetah and Persyst are trademarks of their owners; this project is not affiliated with them.</sub>

# hfo_pipeline — `hfo-pipeline`

Analyzes a whole folder of recordings with one command, and writes the results into a folder with the same structure.

## Use

```bash
hfo-pipeline run RECORDINGS              # analyze; results in RECORDINGS_results, next to it
hfo-pipeline run RECORDINGS --dry-run    # only list what would be analyzed, with a time estimate
hfo-pipeline report RECORDINGS_results   # make the report again from the logs
```

| Option of `run` | Meaning |
|---|---|
| `-o DIR` | the results folder (default: `RECORDINGS_results`) |
| `-c FILE` | settings file ([`configs/pipeline.yaml`](../../configs/pipeline.yaml) lists every key with its default) |
| `-w N` | analyze N recordings at the same time |
| `--force` | analyze again the recordings already done |
| `-v` | more messages |

The settings choose the kinds of file, the steps (metadata, EDF copies, detection), the bands (default: HFO 100–250 Hz and pHFO 250–800 Hz), the workers and the resume.

## What it analyzes

Every LabChart `.adicht` file and Neuralynx session (folder or `.zip`) in the folder and its subfolders; EDF files too with `inputs: {edf: true}`. Other files are listed as ignored, with the reason.

## Results

```
RECORDINGS_results/
  <input>_<date>_<time>_report.csv   open this first: one row per recording, subject and channel
  <input>_<date>_<time>_log.jsonl    the run: settings, versions, progress, errors
  <same subfolders>/<recording>/
    <stem>_<band>_events.txt, _summary.txt   the events, in HFOApp's files
    <stem>_rec_comments.csv                  the comments of the recording
    <name>_log.jsonl                         what was done on this recording
```

Every file and column: [`docs/outputs.md`](../../docs/outputs.md).

## Good to know

- An error in one recording is logged, and the run goes on.
- After a stop, run the same command again: recordings already done with the same settings and files are skipped.
- Never run two `hfo-pipeline run` on the same folders at the same time.
- On a cluster: [`docs/hpc.md`](../../docs/hpc.md).

## Code

| Module | Role |
|---|---|
| `cli.py` | the command |
| `discover.py` | finds the recordings in the folder tree |
| `settings.py` | reads the settings, fills in the defaults |
| `process.py` | analyzes one recording, writes its log |
| `run.py` | the whole run: resume, workers, the run's log |
| `report.py` | the CSV report |

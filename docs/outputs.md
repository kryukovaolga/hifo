# What the pipeline writes

The same files come from `hfo-pipeline run RECORDINGS` (in `RECORDINGS_results`, or the folder given with `-o`) and from the web app (there in one `.zip`): per recording the events, the comments and a log; per run one report and one log.

## Folder layout

```
RESULTS/
  my-recordings_2026-12-02_101530_report.csv   one row per recording, subject and channel: open this first
  my-recordings_2026-12-02_101530_log.jsonl    the run: settings, versions, progress, errors, every file found
  2024/subjectA/rec01/                ← RECORDINGS/2024/subjectA/rec01.adicht
    rec01_HFO_100-250Hz_events.txt    the events of one band (HFOApp's format)
    rec01_HFO_100-250Hz_summary.txt   events and their duration per channel (HFOApp's format)
    rec01_pHFO_250-800Hz_events.txt, rec01_pHFO_250-800Hz_summary.txt
    rec01_rec_comments.csv            the comments written in the recording
    rec01_log.jsonl                   the recording and what was done
    rec01.edf                         an EDF copy (only when switched on)
  2024/session02/                     ← RECORDINGS/2024/session02/ (Neuralynx, two subjects)
    session02_R1_…, session02_R2_…    the files above, per subject
    session02_log.jsonl               one log for the recording
```

The run's two files are named after the input folder and the time the run started. Results take about 11 MB per 24 h of recording (6 files for one subject and two bands). Files that are not recordings get no folder: they are listed in the report and the run's log.

| Name | Meaning |
|---|---|
| block | a continuous piece of a recording: a LabChart block, a Neuralynx stretch between pauses; each Neuralynx subject separately |
| `<stem>` | the recording's name, then the subject, then `_blockNN` if there are several blocks: `rec01`, `session02_R1`, `rec05_block02` |

## The report: `…_report.csv`

One row per recording, block, subject and channel; one row per recording that failed and per file not analyzed, with the reason. It is written at the end of every run and covers every recording in the results folder, also from earlier runs. `hfo-pipeline report RESULTS` writes a new one at any time, without detecting again.

| Column | Meaning |
|---|---|
| Recording | the recording, as found in the input folder |
| Subject | Neuralynx channel-name prefix; LabChart first comment within 5 s of the start (a guess: check it); EDF patient field; or `unknown` |
| Block | 1, 2, … when the recording was stopped and restarted |
| Channel | the channel |
| Status | `done`, `done in an earlier run`, `failed`, `not analyzed` (not a recording), `unreadable`, `to process (dry run)` |
| Problem | why it failed or was not analyzed; otherwise the first warnings |
| Start, Duration (h) | the block's start (local time) and length |
| Sampling rate (Hz), Reference, Low cutoff (Hz), High cutoff (Hz) | the channel's montage, where the file states it |
| Comments | how many comments the block has |
| `<band>` events, `<band>` per hour | the channel's events in each band; empty when the band was skipped (see below) |

```
Recording,Subject,Block,Channel,Status,Problem,Start,Duration (h),Sampling rate (Hz),Reference,Low cutoff (Hz),High cutoff (Hz),Comments,HFO events,HFO per hour,pHFO events,pHFO per hour
2024/subjectA/rec01.adicht,A01,1,A,done,,2023-11-14 23:13:20.000,0.01,4000,,,,2,1,180.00,0,0.00
notes.txt,,,,not analyzed,not a recording format handled (.txt),,,,,,,,,,,
```

What to check first:

1. Is every recording `done`? If not, read its *Problem*.
2. Is a subject `unknown`, or a duration odd?
3. Does a channel have 0 events, or many more than the others? (a broken channel, noise, a wrong reference)
4. Open a recording with its `_events.txt` in EDF Viewer and look at some events on each channel.

A band is **skipped** in a recording whose sampling rate is too low for it (its upper edge must be below half the sampling rate: 250–800 Hz needs more than 1600 Hz): no files for that band, empty columns, the reason in *Problem*; the other bands are analyzed.

## The events: HFOApp's files

`<stem>_<band>_<low>-<high>Hz_events.txt` holds every event of one band, written as HFOApp writes it. Open it with the recording in [EDF Viewer](https://blog.giugliano.info/EDFviewer/) or HFOApp to see the events on the traces. It is the only copy of the events.

The header gives the file, start and end time, channels, length and sampling rate, then, in the lines starting with `#`, the settings actually used. (The line `Onset threshold … Baseline` above them repeats HFOApp's fixed header values, not the settings used.) Then one row per event:

| Column | Meaning |
|---|---|
| Trial, Channel | always 1; the channel |
| EventLocation(sample) | first and last sample (counted from 1) |
| EventType | the band's label (`ripple`, `fastripple`, …) |
| AverageFreq(Hz), PeakZscore, NoCycles | mean frequency, highest z-score (`NaN` with the STE detector, which has none; the highest line length with SLL, the highest RMS with MNI), number of cycles |
| BPFreq | the band's edges |
| Onset(s), Duration(ms), StartTime | added by hifo: start in seconds, length, local date and time |

`<stem>_<band>_<low>-<high>Hz_summary.txt` is HFOApp's summary: per channel, the number of events and their total duration.

## The comments: `<stem>_rec_comments.csv`

The comments written by people in the recording (LabChart comments; Persyst `.lay` comments for Neuralynx), in time order. The first five columns are those of EDF Viewer's annotation files, so the file can be dropped on the recording there.

| Column | Meaning |
|---|---|
| onset | seconds from the start of the block |
| duration | always 0 (a comment is a point in time) |
| text | the text, as written |
| channel | the channel it is attached to; `ALL` = not attached to one |
| note | empty |
| sample | sample from the start of the block (counted from 0) |
| datetime | local date and time |

```
onset,duration,text,channel,note,sample,datetime
0.002500,0,A01,ALL,,10,2023-11-14 23:13:20.002
10.000000,0,"HFO?, maybe",A,,40000,2023-11-14 23:13:30.000
```

## The logs: `…_log.jsonl`

One JSON object per line, added as things happen and never rewritten: an interrupted run keeps everything up to its last line. To read one: pandas `pd.read_json(path, lines=True)`, or any text editor.

**Per recording** (`<name>_log.jsonl`):

| `type` | Content |
|---|---|
| `start` | source, kind, fingerprint of the files, output folder, fingerprint of the settings, steps |
| `block` | per block and subject: name, subject and how it was found, exact start, length, sampling rate, comments, channels (units, scale, hardware filters, reference) |
| `step` | each step (`describe`, `metadata`, `edf`, `detect`): `started`, `done` (seconds, files) or `failed` |
| `hfo` | per block and band: edges, files, events in total and per channel; or `skipped` and why |
| `warning` | a message from the readers or the detector |
| `end` | `processed` or `failed`, seconds, error |

A recording with `end` = `processed` and the same two fingerprints is skipped by the next run; any other is processed again.

**Per run** (`<input>_<date>_<time>_log.jsonl`):

| `type` | Content |
|---|---|
| `run_start` | folders, dry run or not, workers, resume, the settings, software versions, recordings found |
| `progress` | a recording's step started or done |
| `result` | per recording: status, seconds, warnings, error |
| `estimate` | a dry run's time estimate |
| `item` | every file found: kind, status, reason, subjects, blocks, length, output folder |
| `run_end` | seconds, counts per status, the report's name |

## File formats

- Tables are CSV ([RFC 4180](https://www.rfc-editor.org/rfc/rfc4180)): comma-separated, UTF-8, one header line, decimal point. In a spreadsheet that uses a decimal comma: *Data > From Text/CSV*, comma as separator, point as decimal separator.
- Dates and times are the recording's local time, `YYYY-MM-DD HH:MM:SS.mmm`, without time zone (most recording formats do not store it).

## Settings that change the results

[`configs/pipeline.yaml`](../configs/pipeline.yaml): the kinds of file, the steps, the bands, the processing. Changing them makes the next run process every recording again.

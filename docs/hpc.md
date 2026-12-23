# On a cluster (SLURM)

`user@cluster` is your login on the cluster and `/scratch/user` a folder on a large disk there: replace them with yours.

## 1. Install (once, on the login node)

```bash
git clone https://github.com/kryukovaolga/hifo.git ~/hifo && cd ~/hifo
module avail python                                      # the Python versions of the cluster
HIFO_PYTHON_MODULE=python/3.13 bash hpc/setup_env.sh     # a name from that list, Python >= 3.12
```

Everything goes into `~/envs/hifo`: nothing system-wide, no administrator rights. Update: `git pull`, then the last command again.

## 2. Copy the recordings

From your computer:

```bash
rsync -av --partial --progress /path/to/recordings/ user@cluster:/scratch/user/recordings/
```

If the copy stops, the same command goes on from there. Cluster disks usually have no backup: keep the originals elsewhere.

## 3. Run

```bash
cp ~/hifo/hpc/run_pipeline.sbatch ~/run.sbatch
nano ~/run.sbatch          # or any editor
sbatch ~/run.sbatch
```

In `~/run.sbatch`, change:

- `RECORDINGS`: the folder with the recordings;
- if needed, the `#SBATCH` lines: CPUs (recordings analyzed at the same time), memory, time, and the partition (remove one `#` from `##SBATCH --partition`).

The results go to `/scratch/user/recordings_results`, next to the recordings, created by the job. Temporary files go to a hidden folder inside it and are removed at the end.

Then:

```bash
squeue --me                  # PD = waiting, R = running
tail -f hifo-<jobid>.out     # the job's messages
scancel <jobid>              # stop it
```

## 4. Get the results back

From your computer:

```bash
rsync -av user@cluster:/scratch/user/recordings_results/ /path/to/results/
```

Open `…_report.csv` first: one row per recording, subject and channel. Every file: [`outputs.md`](outputs.md).

## 5. Clean up

When the results are on your computer and checked, remove the copies of the recordings from the cluster (they are copies: the originals stay where they were):

```bash
ssh user@cluster rm -r /scratch/user/recordings
```

Keep `/scratch/user/recordings_results` only if you still need it there. Cluster disks are shared and often cleaned automatically.

## Good to know

- **Other bands or thresholds**: `cp ~/hifo/configs/pipeline.yaml ~/my-settings.yaml`, edit it (every key has a comment), and write its path in `SETTINGS`.
- **Check first**, without analyzing: `~/envs/hifo/bin/hfo-pipeline run /scratch/user/recordings --dry-run` (add `-c ~/my-settings.yaml` if you use one) lists what would be analyzed and estimates the time.
- **After a stop** (time limit, node failure): `sbatch ~/run.sbatch` again; recordings already done are skipped.
- **Other settings**: recordings already done are analyzed again and their results replaced; to keep the old ones, rename the `_results` folder first.
- **Never two jobs on the same folders** at the same time.
- **Resources**: about 1 GB of memory and 5 GB of temporary disk per CPU for 24-h recordings (on the same disk as the results; `run_pipeline.sbatch` asks for 2 GB of memory per CPU, for margin); about 25–60 s per CPU per recording-hour with the Hilbert detector (6 channels, 4 kHz, two bands), about 3 times more with MNI.
- **No internet on the cluster**: on a computer with internet, `pip download -r requirements.txt "setuptools>=77" -d wheels --only-binary=:all: --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 --python-version 3.13`, copy `wheels/` to the cluster and add `--no-index --find-links /path/to/wheels` to the `pip install` lines of `hpc/setup_env.sh`.

#!/bin/bash -l
# hfo-pipeline on a folder of recordings, as one SLURM job (after hpc/setup_env.sh; docs/hpc.md).
#
#   cp ~/hifo/hpc/run_pipeline.sbatch ~/run.sbatch    # your copy: git pull never touches it
#   (edit RECORDINGS below, and the #SBATCH lines if needed)
#   sbatch ~/run.sbatch
#
# Results: RECORDINGS_results, next to the recordings (created if missing). Temporary files: a
# hidden folder inside it, removed at the end. Run the same job again after a stop: recordings
# already done are skipped.
#SBATCH --job-name=hifo
#SBATCH --cpus-per-task=16        # recordings analyzed at the same time
#SBATCH --mem=32G                 # 2 GB per CPU (about 1 GB used, the rest margin)
#SBATCH --time=1-00:00:00         # days-hours:minutes:seconds
#SBATCH --output=hifo-%j.out      # the job's messages (%j = job number)
##SBATCH --partition=NAME         # remove one '#' and write the cluster's queue
##SBATCH --account=NAME           # only if the cluster asks for one

# ---- change these ----
RECORDINGS=/scratch/user/recordings     # the folder with the recordings (searched at any depth)
SETTINGS=                               # optional: your copy of configs/pipeline.yaml
# ----------------------

set -euo pipefail
OPTS=()
[ -n "$SETTINGS" ] && OPTS+=(-c "$SETTINGS")

ENV=${HIFO_ENV:-$HOME/envs/hifo}
MODULE=$(cat "$ENV/hifo-python-module" 2>/dev/null || true)
[ -n "$MODULE" ] && module load "$MODULE"           # the Python the environment was made with
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1   # one core per worker

WORKERS=${SLURM_CPUS_PER_TASK:-1}
echo "node $(hostname), $WORKERS worker(s), start $(date)"
echo "recordings: $RECORDINGS"
"$ENV/bin/hfo-pipeline" run "$RECORDINGS" --workers "$WORKERS" ${OPTS[@]+"${OPTS[@]}"} "$@"
echo "end $(date)"

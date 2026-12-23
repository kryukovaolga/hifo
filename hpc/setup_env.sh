#!/bin/bash -l
# Make a Python environment for hifo on a cluster and install it there (once, on a login node).
#
#   module avail python                                   # the Python versions the cluster offers
#   HIFO_PYTHON_MODULE=python/3.13 bash hpc/setup_env.sh  # from the clone
#
# Settings (environment variables):
#   HIFO_PYTHON_MODULE  module that provides Python >= 3.12 (the pinned versions of requirements.txt need it); empty: the python3 already on PATH
#   HIFO_ENV            environment folder (default ~/envs/hifo)
# The module's name is saved in the environment, and hpc/run_pipeline.sbatch loads the same one.
# Everything is installed inside HIFO_ENV (and pip's cache in ~/.cache/pip): nothing system-wide.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
ENV=${HIFO_ENV:-$HOME/envs/hifo}
MODULE=${HIFO_PYTHON_MODULE:-}

[ -n "$MODULE" ] && module load "$MODULE"
python3 -c 'import sys; assert sys.version_info >= (3, 12), \
  f"Python {sys.version.split()[0]}: >= 3.12 needed, set HIFO_PYTHON_MODULE (module avail python)"'

[ -x "$ENV/bin/python" ] || python3 -m venv "$ENV"
printf '%s\n' "$MODULE" > "$ENV/hifo-python-module"
"$ENV/bin/pip" install --upgrade pip
"$ENV/bin/pip" install -r "$REPO/requirements.txt"     # the exact versions the tools were validated with
"$ENV/bin/pip" install --no-deps "$REPO"

"$ENV/bin/hfo-pipeline" --version
echo "OK: environment ready in $ENV"

#!/usr/bin/env bash
#SBATCH --job-name=izh_packed
#SBATCH --partition=batch
#SBATCH --nodes=1
#SBATCH --exclusive
#SBATCH --ntasks=12
#SBATCH --cpus-per-task=4
#SBATCH --mem=180G

set -euo pipefail
cd "${SLURM_SUBMIT_DIR:?Submit from repository root}"
run="$(realpath -e "${1:?Usage: sbatch ... submit_packed.sbatch RUN audit|thread-test|reference-test|run [OPTIONS]}")"
project_runs="$(realpath -e /users/project1/pt01269/runs)"
case "$run" in "$project_runs"/*) ;; *) echo 'Invalid run path' >&2; exit 2;; esac
action="${2:?Specify audit, thread-test, reference-test or run}"
case "$action" in audit|thread-test|reference-test|run) ;; *) echo 'Invalid action' >&2; exit 2;; esac
shift 2
git diff --quiet HEAD -- || { echo 'Commit modifications before submitting' >&2; exit 2; }
export MATLAB_MODULE="${MATLAB_MODULE:-trytonp/matlab/R2024b}"
module load "$MATLAB_MODULE"
mkdir -p "$run/tmp"
export TMPDIR="$run/tmp"
echo "JOB=$SLURM_JOB_ID HOST=$(hostname) CPUS=$(nproc) MODULE=$MATLAB_MODULE"
python3 -u campaign/node_campaign.py "$action" --run "$run" \
  --workers "$SLURM_NTASKS" --threads "$SLURM_CPUS_PER_TASK" "$@"

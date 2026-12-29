#!/usr/bin/env bash
set -euo pipefail
root=${BENCH_EVAL_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}
job=${SLURM_JOB_ID:-}
while (($#)); do
    case "$1" in
        --jobid) job=$2 ;;
        --instance) instance=$2 ;;
        --chips) chips=$2 ;;
        --port) port=$2 ;;
        *) exit 2 ;;
    esac
    shift 2
done
[[ $job =~ ^[0-9]+$ ]]
instance=$(BENCH_EVAL_ROOT="$root" PYTHONPATH="$root/Eval" python3 -c \
    'from lib.paths import P,beneath; from pathlib import Path; import sys; print(beneath(Path(sys.argv[1]), P.runtime/"services"))' "$instance")
read -r step node actual bound < "$instance/instance.txt"
[[ $step =~ ^${job}\.[0-9]+$ && "$actual" == "$chips" && "$bound" == "$port" ]]
lookup() { squeue -h -s -j "$job" -o '%i|%j'; }
rows=$(lookup)
if grep -Fxq "$step|be-$port" <<<"$rows"; then
    scancel "$step"
    for ((i=0; i<90; i++)); do
        rows=$(lookup)
        grep -Fxq "$step|be-$port" <<<"$rows" || exit 0
        sleep 2
    done
    exit 1
fi
if grep -Fq "$step|" <<<"$rows"; then echo "Step ownership mismatch" >&2; exit 1; fi

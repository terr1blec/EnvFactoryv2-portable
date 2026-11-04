#!/usr/bin/env bash
# Submit to an independent CPU-capable partition with --mem=64G.
# Scripts and logs use shared storage, not login-node-local /tmp.
# Usage: sbatch --partition=<cpu-partition> --gpus=0 --exclude=ACD1-27 --cpus-per-task=4 --mem=64G \
#   --time=00:30:00 --output=/data/user/mxubh/ToolAgent/reports/old4b-hf-%j.log \
#   /data/user/mxubh/ToolAgent/scripts/slime/toolagent_export_old4b_cpu_20261103.sh
set -euo pipefail
[[ -n "${SLURM_JOB_ID:-}" ]] || { printf 'Independent CPU Slurm job required.\n' >&2; exit 1; }
[[ "$SLURM_JOB_ID" != 781708 ]] || { printf 'Refusing training allocation 781708.\n' >&2; exit 1; }
[[ "${SLURMD_NODENAME:-}" != ACD1-27 ]] || { printf 'Refusing training node ACD1-27.\n' >&2; exit 1; }
[[ -z "${SLURM_JOB_GPUS:-}" && -z "${SLURM_STEP_GPUS:-}" ]] || {
    printf 'Refusing an allocation with GPUs.\n' >&2; exit 1;
}
export CUDA_VISIBLE_DEVICES=""
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
export OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
export PYTHONDONTWRITEBYTECODE=1
PYTHON=/data/user/mxubh/anaconda3/envs/slime_v2/bin/python3.12
EXPORTER=/data/user/mxubh/ToolAgent/scripts/slime/toolagent_export_old4b_hf_20261103.py
[[ -x "$PYTHON" && -f "$EXPORTER" ]] || { printf 'Python/export script missing.\n' >&2; exit 1; }
RUN=ToolAgent3.5-4B-grpo-8gpu-128k-32k-40turn-N8-GB256-50steps-eval600-256k-50turn-limitedzapier-20261101T191543Z
TAG="$(date -u +%Y%m%dT%H%M%SZ)_cpu${SLURM_JOB_ID}_${RANDOM}"
OUTPUT_ROOT="/data/user/mxubh/models/ToolAgent3.5-4B-RL-HF/${RUN}/export_${TAG}"
REPORT="/data/user/mxubh/ToolAgent/reports/toolagent_old4b_hf_${TAG}.json"
if [[ "${1:-}" == --finalize-verified-report && $# == 2 ]]; then
    printf 'CPU_FINALIZE job=%s node=%s source_report=%s report=%s\n' "$SLURM_JOB_ID" \
        "${SLURMD_NODENAME:-unknown}" "$2" "$REPORT"
    exec "$PYTHON" -u "$EXPORTER" --finalize-verified-report "$2" --report "$REPORT"
fi
[[ $# == 0 ]] || { printf 'Unsupported arguments.\n' >&2; exit 1; }
printf 'CPU_EXPORT job=%s node=%s output=%s report=%s\n' "$SLURM_JOB_ID" \
    "${SLURMD_NODENAME:-unknown}" "$OUTPUT_ROOT" "$REPORT"
exec "$PYTHON" -u "$EXPORTER" --convert --output-root "$OUTPUT_ROOT" --report "$REPORT"

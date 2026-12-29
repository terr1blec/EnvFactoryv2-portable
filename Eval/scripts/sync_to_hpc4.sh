#!/usr/bin/env bash
set -euo pipefail
root=${BENCH_EVAL_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}
[[ $# == 0 || ( $# == 1 && ${1:-} == --dry-run ) ]] || exit 2
exec rsync -av --safe-links "$@" --exclude='.git/' --exclude='.hpc4_legacy_ref/' \
    --include='/Bench/' --include='/Bench/manifest.json' --exclude='/Bench/***' \
    --exclude='/Eval/runtime/' --exclude='/Eval/secrets/' --exclude='/Eval/runs/' \
    --exclude='__pycache__/' --exclude='.pytest_cache/' --exclude='.DS_Store' \
    --include='/.gitignore' --include='/Eval/***' --exclude='/*' "$root/" hkust-hpc4:/data/user/hxu827/Envfactory/Bench_Eval/

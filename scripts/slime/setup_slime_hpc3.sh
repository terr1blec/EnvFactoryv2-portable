#!/usr/bin/env bash
# Restore only trusted, same-cluster conda-pack and source archives.
set -euo pipefail
die() { echo "$*" >&2; exit 1; }
PROJECT_DIR=$(cd "${PROJECT_DIR:-/data/user/wangzilin/Projects/EnvFactoryv2}" && pwd)
root=${SLIME_ENV_ROOT:-/data/user/wangzilin/envs/slime_v2}
env_tar=${SLIME_ENV_ARCHIVE:-/data/share/mx2cx/slime.tar.gz}
src_tar=${SLIME_SRC_ARCHIVE:-/data/share/mx2cx/slime-build-src.tgz}
SLIME_ENV_ARCHIVE_SHA256=${SLIME_ENV_ARCHIVE_SHA256-7cf1de6c61dac0d1d964e3fa717ce97e07a0feb0023357fc21078139264ddbd8}
SLIME_SRC_ARCHIVE_SHA256=${SLIME_SRC_ARCHIVE_SHA256-4be755426ed9b27de33ccda47eb593d226d1c1208c241408c0d60f4b40468827}
pin=269f46ad083118c0e1fb75398fb6c7d844febdef
slime_sha=$(git -C "$PROJECT_DIR/slime" rev-parse HEAD 2>/dev/null || cat "$PROJECT_DIR/slime/.slime_commit" 2>/dev/null || true)
[[ -f $PROJECT_DIR/slime/train.py && $slime_sha == "$pin" ]] ||
    die "Stage the project with its slime submodule at $pin."
mkdir -p "$root"
root=$(cd "$root" && pwd -P)
exec 9>"$root/.setup.lock"
flock -n 9 || die "Setup already running at $root."
stage=$(mktemp -d "$root/.setup.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
record_archive() {
    local file=$1 expected=$2 receipt
    receipt=$(sha256sum -- "$file")
    [[ -z $expected || ${receipt%% *} == "$expected" ]] || die "SHA256 mismatch: $file"
    printf '%s\n' "$receipt"
}
record_archive "$env_tar" "$SLIME_ENV_ARCHIVE_SHA256" > "$stage/archives"
record_archive "$src_tar" "$SLIME_SRC_ARCHIVE_SHA256" >> "$stage/archives"
if [[ -f $root/.unpacked-archives ]]; then
    cmp -s "$stage/archives" "$root/.unpacked-archives" || die "Archives changed; use a fresh SLIME_ENV_ROOT."
else
    for name in conda Megatron-LM sglang activate.sh; do
        [[ ! -e $root/$name ]] || die "Unmanaged or partial $root/$name; preserve it and choose a fresh SLIME_ENV_ROOT."
    done
    mkdir "$stage/env" "$stage/src"
    tar -xzf "$env_tar" -C "$stage/env"
    tar -xzf "$src_tar" -C "$stage/src"
    unique_path() {
        local matches=()
        mapfile -t matches < <(find "$1" -path "$2")
        (( ${#matches[@]} == 1 )) || die "Expected exactly one $2 in $1."
        printf '%s\n' "${matches[0]}"
    }
    unpack=$(unique_path "$stage/env" '*/bin/conda-unpack')
    megatron=$(unique_path "$stage/src" '*/Megatron-LM/megatron/core')
    sglang=$(unique_path "$stage/src" '*/sglang/python/sglang')
    mv "${unpack%/bin/conda-unpack}" "$root/conda"
    mv "${megatron%/megatron/core}" "$root/Megatron-LM"
    mv "${sglang%/python/sglang}" "$root/sglang"
    # Relocate at the final path, not under the temporary extraction prefix.
    "$root/conda/bin/python" -I "$root/conda/bin/conda-unpack"
    mv "$stage/archives" "$root/.unpacked-archives"
fi

cat > "$stage/activate.sh" <<'ACTIVATE'
# Source in Bash from a clean shell, not on top of the SFT or eval runtime.
_slime_root=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
if ! command -v module >/dev/null && [[ -r /etc/profile.d/modules.sh ]]; then
    source /etc/profile.d/modules.sh
fi
if command -v module >/dev/null; then
    module load cuda/12.8 gcc/13.3 || return 1
else
    echo "No module command; using toolchain from PATH." >&2
fi
source "$_slime_root/conda/bin/activate" || return 1
export MEGATRON_LM_DIR="$_slime_root/Megatron-LM" SGLANG_DIR="$_slime_root/sglang"
export PYTHONPATH="$MEGATRON_LM_DIR:$SGLANG_DIR/python${PYTHONPATH:+:$PYTHONPATH}"
CC=$(command -v gcc) && CXX=$(command -v g++) || return 1
export CC CXX NVCC_CCBIN="$CXX" PYTHONNOUSERSITE=1
unset _slime_root
ACTIVATE
mv "$stage/activate.sh" "$root/activate.sh"
source "$root/activate.sh"
# common.sh supplies a fresh PYTHONPATH to Ray workers; keep restored SGLang
# discoverable by the packed interpreter even without the shell's PYTHONPATH.
site=$("$root/conda/bin/python" -I -c 'import sysconfig; print(sysconfig.get_path("purelib"))')
rm -f -- "$site"/__editable__.sglang*.pth "$site"/__editable___sglang*_finder.py
printf '%s\n' "$SGLANG_DIR/python" > "$site/hpc3-sglang.pth"
(
export PYTHONPATH="$MEGATRON_LM_DIR"
python - "$root" <<'PY'
import sys
from pathlib import Path
root = Path(sys.argv[1])
assert Path(sys.prefix).resolve() == root / "conda" and sys.version_info[:2] == (3, 12)
import torch, ray, sglang, megatron, megatron.core, transformers
assert Path(sglang.__file__).resolve().is_relative_to((root / "sglang" / "python").resolve()), sglang.__file__
assert Path(megatron.core.__file__).resolve().is_relative_to((root / "Megatron-LM").resolve()), megatron.core.__file__
for mod in (torch, ray, sglang, megatron.core, transformers):
    print(mod.__name__, getattr(mod, "__version__", ""), mod.__file__)
PY
)
{
    repo_sha=$(git -C "$PROJECT_DIR" rev-parse HEAD 2>/dev/null || cat "$PROJECT_DIR/.envfactory_commit" 2>/dev/null || echo "unknown")
    printf '# EnvFactoryv2 %s\n# slime %s\n' "$repo_sha" "$pin"
    sed 's/^/# sha256 /' "$root/.unpacked-archives"
    python -m pip freeze
} > "$stage/freeze"
mv "$stage/freeze" "$root/env_manifest.freeze.txt"
echo "Verified imports; source $root/activate.sh in a fresh Bash shell for RL."

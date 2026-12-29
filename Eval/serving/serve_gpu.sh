#!/usr/bin/env bash
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
exec python3 "$here/gpu_service.py" serve "$@"

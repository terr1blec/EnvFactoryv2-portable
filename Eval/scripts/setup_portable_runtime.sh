#!/usr/bin/env bash
# Usage: setup_portable_runtime.sh [--benchmarks KEY[,KEY...] ...]
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
export BENCH_EVAL_ROOT=${BENCH_EVAL_ROOT:-$(cd "$here/../.." && pwd)}
export PYTHONPATH="$BENCH_EVAL_ROOT/Eval" PYTHONDONTWRITEBYTECODE=1
cd "$BENCH_EVAL_ROOT"
python3 - "$here" "$@" <<'PY'
import argparse
import os
from pathlib import Path
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile

from lib import config
from lib.paths import P, beneath
from lib.run_meta import lock, verify
from lib.source import materialize, overlay

scripts = Path(sys.argv[1])
parser = argparse.ArgumentParser()
parser.add_argument("--benchmarks", nargs="+", default=config.GPU_DEFAULTS)
args = parser.parse_args(sys.argv[2:])
profiles = [config.benchmark(k) for k in config.GPU_DEFAULTS]
requested = {key for arg in args.benchmarks for key in arg.split(",")}
selected = [b for b in profiles if requested.intersection((b["name"], b["repository"]))]
if requested - {b[k] for b in selected for k in ("name", "repository")}:
    parser.error("Expected a portable benchmark key or repository name")


def private(filename, value):
    path = P.secrets / filename
    if path.is_symlink():
        raise ValueError("Refusing linked secrets")
    if not path.exists():
        with path.open("x") as stream:
            stream.write(value)
    path.chmod(0o600)


def credentials():
    if P.secrets.is_symlink():
        raise ValueError("Refusing linked secrets directory")
    P.secrets.mkdir(mode=0o700, exist_ok=True)
    P.secrets.chmod(0o700)
    key = os.environ.pop("VLLM_API_KEY", "") or secrets.token_urlsafe(32)
    if any(c.isspace() for c in key):
        raise ValueError("Invalid VLLM_API_KEY")
    private("vllm_api_key", key + "\n")
    keys = ("EVAL_LLM_MODEL", "EVAL_LLM_BASE_URL", "EVAL_LLM_API_KEY")
    fields = {k: os.environ.pop(k, "") for k in keys}
    if all(fields.values()) and not any("\n" in v or "\r" in v for v in fields.values()):
        private("judge.env", "".join(f"{k}={shlex.quote(v)}\n" for k, v in fields.items()))
    elif any("judge.env" in b["secrets"] for b in selected):
        if not (P.secrets / "judge.env").exists():
            raise ValueError("Set " + ", ".join(keys) + " for Banking/Claw")
        private("judge.env", "")


def run(*cmd):
    subprocess.run(cmd, check=True)


def install(b):
    key, repo = b["name"], b["repository"]
    ab = key in ("automationbench", config.AB15)
    py = os.getenv("PYTHON313", "python3.13") if ab else os.getenv("PYTHON312", "python3.12")
    env = P.runtime / "envs" / b["environment"]
    if env.is_symlink() or (env.exists() and not (env / ".portable").is_file()):
        raise ValueError(f"Refusing nonportable environment {env}")
    beneath(env, P.runtime)
    if not env.exists():
        run(py, "-m", "venv", env)
        (env / ".portable").touch()
    python = env / "bin/python"
    pip = [python, "-m", "pip", "install"]
    run(*pip, "--upgrade", "pip", "wheel", "setuptools")
    # Build from a disposable export: pip/setuptools can write into its source.
    with tempfile.TemporaryDirectory(dir=P.runtime) as scratch:
        src = Path(scratch) / repo
        materialize(P.bench / repo, src)
        if ab:
            if (P.runtime / "automationbench/context-patch").is_symlink():
                raise ValueError("Refusing to overwrite the HPC4 context patch")
            run(*pip, "-c", P.root / "scripts/eval/automationbench-constraints.txt", src, "verifiers==0.2.1")
            run(python, scripts / "build_verifiers_context_patch.py")
            run(python, "-c", "import automationbench.runner, datasets")
        elif key == "tau3_banking":
            run(*pip, str(src) + "[knowledge]")
        elif key == "bfcl_v4_memory":
            run(*pip, src / "berkeley-function-call-leaderboard")
            run(python, "-c", "from sentence_transformers import SentenceTransformer; "
                "SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2', device='cpu')")
        elif key == "claw_eval":
            run(*pip, str(src) + "[mock,sandbox]", "pillow", "huggingface_hub")
            run(python, P.adapters / "claw_eval/portable.py", overlay(repo, key))
            if os.getenv("CLAW_SANDBOX_RUNTIME", "docker") == "docker" and os.getenv("SKIP_DOCKER_BUILD") != "1":
                run("docker", "build", "--build-arg", "REGISTRY=" + os.getenv("DOCKER_REGISTRY", "docker.io"),
                    "-f", src / "Dockerfile.agent", "-t", os.getenv("CLAW_DOCKER_IMAGE", "claw-eval-agent:latest"), src)


with lock(P.runtime / "locks/setup-portable", blocking=False):
    credentials()
    repos = [b["repository"] for b in selected]
    run("bash", scripts / "bootstrap_bench.sh", "--fetch", *repos)
    for b in selected:
        install(b)
    verify(repos)
PY

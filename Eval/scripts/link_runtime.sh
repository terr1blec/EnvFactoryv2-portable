#!/usr/bin/env bash
set -euo pipefail
umask 077
root=${BENCH_EVAL_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}
export BENCH_EVAL_ROOT="$root" PYTHONPATH="$root/Eval" PYTHONDONTWRITEBYTECODE=1
python3 - <<'PY'
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from lib.paths import P
from lib.run_meta import lock
from lib.secrets import env_file

home = Path("/data/user/hxu827/Envfactory")
project = home / "Toolagent_eval"
tool = home / "ToolAgent"
early = project / "tmp/benchmark_setup_20261028"
later = project / "tmp/benchmark_setup_20261029"
claw = project / ".runtime/benchmarks/claw-hpc4"
frozen = project / "runs/benchmarks_20261201"
resume = frozen / "resume_20261202"
atlas = early / "atlas_hpc4/runtime"
fixture = project / "runs/rl_bfcl_20261130/claw-eval-rl"
shared = early / "shared-npu"
vita = project / "runs/baseline_20261129/vitabench/roles"
vibe = early / "vibelife_hpc4/runtime"
latest = frozen / "rl_4b_sft447_grpo100_20261209"
links = {
    "envs/automationbench": early / "automationbench_hpc4/runtime/automationbench",
    "automationbench/context-patch": early / "automationbench_hpc4/dev/tmp/benchmark_setup_20261022/automationbench/context_budget_patch",
    "envs/bfcl": later / "bfcl_v4_hpc4/runtime/venv",
    "envs/claw_eval": claw / "venv", "envs/mcp_atlas": atlas / "eval-venv",
    "envs/tau3_banking": tool / ".runtime/benchmarks/tau3-banking/venv",
    "envs/vitabench": later / "vitabench_hpc4/runtime/venv",
    "envs/toolathlon": frozen / "toolathlon-client/venv", "envs/vibelife": vibe / "venv",
    "claw/apptainer": claw / "apptainer", "claw/apptainer.conf": claw / "apptainer.conf",
    "claw/claw-eval-arm64.sif": claw / "claw-eval-arm64.sif",
    "claw/fixtures": fixture / "fixture-project", "claw/ffmpeg": fixture / "ffmpeg",
    "claw/tasks.txt": latest / "claw/iter_0000024/tasks.txt",
    "atlas/runtime": atlas, "atlas/harness": home / "Bench/MCP-Atlas-Apptainer/services/agent-harness",
    "atlas/selection.json": next((p for p in (latest / "atlas/selection.json", resume / "atlas/selection.json") if p.is_file()), resume / "atlas/selection.json"), "atlas/stable.csv": resume / "atlas/stable.csv",
    "atlas/original.csv": project / "runs/baseline_20261129/mcp_atlas/full-menu-93/stable.csv",
    "bfcl/v3-task-ids.json": fixture.parent / "historical-v3-task-ids.json",
    "vibelife/assets": vibe, "shared-npu": shared,
    "ascend": project / "tmp/hpc4_compatibility_20261029/upgrade",
}
private = {
    "judge.env": frozen / "sft_9b_20261202/judge.env", "vllm_api_key": shared / "api-key",
    "mcp_atlas.env": home / "Bench/MCP-Atlas-Apptainer/.env", "vita_models.yaml": vita / "models.private.yaml",
}
with lock(P.runtime / "locks/link-runtime"):
    missing = []
    for name, source in links.items():
        dest = P.runtime / name
        if dest.exists():
            continue
        if dest.is_symlink() or not source.exists():
            missing.append(name)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.symlink_to(source)
    P.secrets.mkdir(mode=0o700, exist_ok=True)
    if P.secrets.is_symlink():
        raise ValueError("Expected a private local secrets directory")
    P.secrets.chmod(0o700)
    def materialize_judge_env(source):
        keys = ("EVAL_LLM_MODEL", "EVAL_LLM_BASE_URL", "EVAL_LLM_API_KEY")
        try:
            parsed = env_file(source)
            if all(parsed.get(k) for k in keys):
                return "".join(f"{k}={shlex.quote(parsed[k])}\n" for k in keys).encode()
        except ValueError:
            pass
        # Legacy HPC4 judge.env is a shell wrapper sourcing deepseek/.env; resolve once into static KEY=VALUE.
        raw = subprocess.check_output(
            ["env", "-i", "PATH=/usr/bin:/bin", "bash", "-c",
             'set -euo pipefail; source "$1"; printf "%s\\0%s\\0%s\\0" "$EVAL_LLM_MODEL" "$EVAL_LLM_BASE_URL" "$EVAL_LLM_API_KEY"',
             "_", str(source)],
        )
        values = [part.decode() for part in raw.split(b"\0")[:3]]
        if len(values) != 3 or not all(values):
            raise ValueError("Failed to resolve required judge.env fields from legacy shell script")
        return "".join(f"{k}={shlex.quote(v)}\n" for k, v in zip(keys, values)).encode()

    for name, source in private.items():
        dest = P.secrets / name
        if dest.exists() or dest.is_symlink():
            continue
        if not source.is_file():
            missing.append(name)
            continue
        with tempfile.NamedTemporaryFile(dir=P.secrets) as f:
            if name == "judge.env":
                f.write(materialize_judge_env(source))
            else:
                with source.open("rb") as src:
                    shutil.copyfileobj(src, f)
            f.flush()
            os.fchmod(f.fileno(), 0o600)
            os.link(f.name, dest)
    if missing:
        raise SystemExit("Missing runtime inputs: " + ", ".join(missing))
PY
python3 "$root/Eval/adapters/claw_eval/overlay.py"
python3 "$root/Eval/adapters/mcp_atlas/overlay.py"

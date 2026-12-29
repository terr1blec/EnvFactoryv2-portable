#!/usr/bin/env bash
# AutomationBench-only preflight and Ray environment wiring; sourcing has no effects.

automationbench_preflight() {
    local benchmark_paths
    benchmark_paths=$("${PYTHON_BIN:-python3}" - "${BASH_SOURCE[0]}" "$@" <<'PY_EVAL'
import argparse
import math
import importlib.util
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import yaml

helper, config_path, project, *arguments = sys.argv[1:]
sys.path.insert(0, str(Path(helper).resolve().parents[2]))
from src.eval.automationbench.protocol import RELEASES, release_for
from src.eval.eval_rollout import eval_sampling_params

parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
parser.add_argument("--version", choices=RELEASES)
parser.add_argument("--custom-config-path", default=config_path)
parser.add_argument("--n-samples-per-eval-prompt", type=int, default=argparse.SUPPRESS)
cli, _ = parser.parse_known_args(arguments)
if cli.version:
    os.environ["AB_VERSION"] = cli.version
project = Path(project).resolve()
config = {**vars(cli), **(yaml.safe_load(Path(cli.custom_config_path).read_text()) or {})}
try:
    settings = SimpleNamespace(**config)
    release = release_for(settings)
    eval_sampling_params(settings)
except ValueError as exc:
    raise SystemExit(str(exc)) from exc
root = Path(config.get("eval_automationbench_root") or os.environ.get("AUTOMATIONBENCH_ROOT") or project.parent / release.directory).expanduser().resolve()
# Preserve the venv executable path: resolving its symlink changes its interpreter environment.
python = Path(config.get("eval_python") or os.environ.get("TOOLAGENT_EVAL_PYTHON") or root / ".venv/bin/python").expanduser().absolute()
if config.get("eval_dataset", "automationbench") == "automationbench" and not config.get("eval_backend"):
    setup = "Run scripts/eval/setup_automationbench.sh, then set AUTOMATIONBENCH_ROOT and TOOLAGENT_EVAL_PYTHON."
    if not (root / "automationbench/runner.py").is_file():
        raise SystemExit(f"AutomationBench checkout not found at {root}. {setup}")
    if not python.is_file() or not os.access(python, os.X_OK):
        raise SystemExit(f"AutomationBench Python runtime not found at {python}. {setup}")
    timeout_value = config.get("eval_worker_timeout")
    timeout = float(120 if timeout_value is None else timeout_value)
    if not math.isfinite(timeout) or timeout <= 0:
        raise SystemExit("eval_worker_timeout must be finite and positive")
    # Exercise the effective task selection before Ray/GPU startup, including
    # world construction, tool filtering, native grading, and terminal validation.
    adapter_path = project / "src/eval/automationbench/backend.py"
    spec = importlib.util.spec_from_file_location("automationbench_preflight_backend", adapter_path)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    worker = None
    try:
        worker = adapter._Worker(adapter._configuration(SimpleNamespace(**{
            **config, "eval_automationbench_root": str(root), "eval_python": str(python),
        })))
        for row in worker.description["rows"]:
            task = row["metadata"]["automationbench"]
            session = worker.request("create", task=task)["session"]
            terminal = worker.request("close", session=session)
            worker.request("grade", task=task, final_state=terminal)
        print(f"AutomationBench preflight: {len(worker.description['rows'])} tasks validated", file=sys.stderr)
    except Exception as exc:
        raise SystemExit(f"AutomationBench runtime check failed: {exc}. {setup}") from exc
    finally:
        if worker is not None:
            worker.close()
print(release.version)
print(root)
print(python)
PY_EVAL
    ) || return
    AB_VERSION=${benchmark_paths%%$'\n'*}
    benchmark_paths=${benchmark_paths#*$'\n'}
    AUTOMATIONBENCH_ROOT=${benchmark_paths%%$'\n'*}
    TOOLAGENT_EVAL_PYTHON=${benchmark_paths#*$'\n'}
    export AB_VERSION AUTOMATIONBENCH_ROOT TOOLAGENT_EVAL_PYTHON
}

automationbench_ray_runtime_env() {
    "${PYTHON_BIN:-python3}" -c '
import json
import os
from pathlib import Path
import sys

runtime = json.load(sys.stdin)
project = Path(runtime["working_dir"]).resolve()
runtime.setdefault("env_vars", {}).update({name: os.environ[name] for name in (
    "AB_VERSION", "AUTOMATIONBENCH_ROOT", "TOOLAGENT_EVAL_PYTHON")})
excludes = runtime.setdefault("excludes", [])
for directory in (Path(os.environ["AUTOMATIONBENCH_ROOT"]), Path(os.environ["TOOLAGENT_EVAL_PYTHON"]).parent.parent):
    if directory.is_relative_to(project) and directory != project:
        exclusion = "/" + directory.relative_to(project).as_posix()
        if exclusion not in excludes:
            excludes.append(exclusion)
print(json.dumps(runtime))
'
}

# Standalone preflight accepts the same flags as the sourced helper.
if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    set -euo pipefail
    if [[ ${1:-} == --* || $# -eq 0 ]]; then
        project=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
        set -- "${CUSTOM_CONFIG:-$project/configs/slime/slime_config.yaml}" "$project" "$@"
    fi
    automationbench_preflight "$@"
    printf 'export AB_VERSION=%q\nexport AUTOMATIONBENCH_ROOT=%q\nexport TOOLAGENT_EVAL_PYTHON=%q\n' \
        "$AB_VERSION" "$AUTOMATIONBENCH_ROOT" "$TOOLAGENT_EVAL_PYTHON"
fi

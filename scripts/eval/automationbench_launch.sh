#!/usr/bin/env bash
# AutomationBench-only preflight and Ray environment wiring; sourcing has no effects.

automationbench_preflight() {
    local benchmark_paths
    benchmark_paths=$("${PYTHON_BIN:-python3}" - "$@" <<'PY_EVAL'
import math
import importlib.util
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import yaml

config_path, project, *arguments = sys.argv[1:]
for index, argument in enumerate(arguments):
    if argument == "--custom-config-path":
        if index + 1 >= len(arguments):
            raise SystemExit("--custom-config-path requires a value")
        config_path = arguments[index + 1]
    elif argument.startswith("--custom-config-path="):
        config_path = argument.split("=", 1)[1]
project = Path(project).resolve()
config = yaml.safe_load(Path(config_path).read_text()) or {}
root = Path(config.get("eval_automationbench_root") or os.environ.get("AUTOMATIONBENCH_ROOT") or project.parent / "AutomationBench").expanduser().resolve()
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
print(root)
print(python)
PY_EVAL
    ) || return
    AUTOMATIONBENCH_ROOT=${benchmark_paths%%$'\n'*}
    TOOLAGENT_EVAL_PYTHON=${benchmark_paths#*$'\n'}
    export AUTOMATIONBENCH_ROOT TOOLAGENT_EVAL_PYTHON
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
    "AUTOMATIONBENCH_ROOT", "TOOLAGENT_EVAL_PYTHON")})
excludes = runtime.setdefault("excludes", [])
for directory in (Path(os.environ["AUTOMATIONBENCH_ROOT"]), Path(os.environ["TOOLAGENT_EVAL_PYTHON"]).parent.parent):
    if directory.is_relative_to(project) and directory != project:
        exclusion = "/" + directory.relative_to(project).as_posix()
        if exclusion not in excludes:
            excludes.append(exclusion)
print(json.dumps(runtime))
'
}

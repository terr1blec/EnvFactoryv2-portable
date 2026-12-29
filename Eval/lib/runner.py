import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from lib import config, secrets
from lib.paths import P, beneath
from lib.results import native_file
from lib.run_meta import implementation, lock, now, record, verify, write_json
from lib.source import workspace

WORKERS = {
    config.AB15: "automationbench.worker",
    "automationbench": "automationbench.worker", "bfcl_v3": "bfcl.v3_parallel",
    "bfcl_v4_memory": "bfcl.agentic_run", "claw_eval": "claw_eval.worker",
    "mcp_atlas": "mcp_atlas.atlas_runner", "tau3_banking": "tau3_banking.worker",
    "vitabench": "vitabench.vita_native", "toolathlon": "toolathlon.worker",
    "vibelife": "vibelife.harbor",
}


def claw_settings(b):
    runtime = os.getenv("CLAW_SANDBOX_RUNTIME", "apptainer")
    field = os.getenv("CLAW_REASONING_FIELD", "reasoning")
    if runtime not in ("docker", "apptainer") or field not in ("reasoning", "reasoning_content"):
        raise ValueError("Invalid Claw sandbox runtime or reasoning field")
    if runtime == "docker":
        b["assets"] = ["claw/fixtures/tasks", "claw/tasks.txt"]
        b["docker_image"] = os.getenv("CLAW_DOCKER_IMAGE", "claw-eval-agent:latest")
    if os.getenv("CLAW_TASKS_FILE"):
        b["assets"].remove("claw/tasks.txt")
        b["tasks_file"] = str(Path(os.environ["CLAW_TASKS_FILE"]).resolve())
    b.update(sandbox_runtime=runtime, reasoning_field=field,
             task_count=config.positive(int(os.getenv("CLAW_TASK_COUNT", b["task_count"]))))


def preflight(b, include_live=True):
    commits = verify([b["repository"]])
    if b["name"] == config.AB15 and commits[b["repository"]] != config.AB15_REVISION:
        raise ValueError("Wrong AutomationBench 1.5 commit")
    if b["name"] == "claw_eval" and "sandbox_runtime" in b:
        tasks = Path(b.get("tasks_file", P.runtime / "claw/tasks.txt"))
        b["tasks_sha256"] = hashlib.sha256(tasks.read_bytes()).hexdigest()
    needed = [P.runtime / asset for asset in b["assets"]]
    if include_live:
        needed.extend(P.runtime / asset for asset in b.get("live_assets", []))
    needed += [P.runtime / "envs" / b["environment"] / "bin/python"]
    needed += [P.secrets / filename for filename in b["secrets"]]
    missing = [str(p) for p in needed if not p.exists() or (p.is_file() and not p.stat().st_size)]
    if missing:
        raise ValueError("Missing runtime inputs: " + ", ".join(missing))
    if not os.access(P.runtime / "envs" / b["environment"] / "bin/python", os.X_OK):
        raise ValueError("Worker interpreter is not executable")
    secrets.vllm_key()
    if "judge.env" in b["secrets"]:
        secrets.judge()
    return commits


def execute(j, command, resume, recover_proxy=False):
    b = j["benchmark"]
    commits = preflight(b)
    run = beneath(Path(j["run_dir"]), P.runs)
    with lock(run / ".lock", blocking=False):
        protocol = dict(j, upstream=commits, implementation_sha256=implementation(WORKERS[b["name"]], b["name"]))
        meta = record(run, protocol, resume)
        receipt = run / "status.json"
        if resume and not recover_proxy and receipt.exists() and config.read(receipt)["state"] == "completed":
            score = native_file(run, b["name"], j["smoke"])
            if score:
                config.read(score)
                return 0
        src = workspace(run, b, meta["instance_id"])
        paths = [P.eval, src / "berkeley-function-call-leaderboard", src / "src", src]
        inherited = {k: v for k, v in os.environ.items()
                     if not k.endswith(("_API_KEY", "_API_KEYS", "_TOKEN", "_PASSWORD"))
                     and k not in {"OPENAI_DEFAULT_HEADERS", "CODEX_AUTH_JSON_PATH", "CODEX_FORCE_AUTH_JSON",
                                   "OPENAI_BASE_URL", "PYTHONOPTIMIZE"}}
        env = dict(inherited, PATH=str(Path(command[0]).parent) + os.pathsep + os.environ["PATH"],
                   PYTHON_DOTENV_DISABLED="1", PYTHONPATH=os.pathsep.join(map(str, paths)), BENCH_EVAL_ROOT=str(P.root),
                   BENCH_SOURCE=str(src), BENCH_JOB=json.dumps(j), BENCH_RESUME=str(int(resume)),
                   ATLAS_RECOVER_PROXY=str(int(recover_proxy)), PYTHONDONTWRITEBYTECODE="1",
                   PYTHONUNBUFFERED="1", HF_HUB_OFFLINE="1", HF_DATASETS_OFFLINE="1",
                   OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
                   TOKENIZERS_PARALLELISM="false", LITELLM_LOCAL_MODEL_COST_MAP="True")
        if "judge.env" in b["secrets"]:
            env.update(secrets.judge())
        hosts = [env.get("NO_PROXY", ""), "localhost", "127.0.0.1"]
        if "EVAL_LLM_BASE_URL" in env:
            hosts.append(urlsplit(env["EVAL_LLM_BASE_URL"]).hostname)
        env["NO_PROXY"] = env["no_proxy"] = ",".join(filter(None, hosts))
        started = time.monotonic()
        status = dict(state="running", started_at=now())
        write_json(receipt, status)
        try:
            subprocess.run([sys.executable, str(P.serving / "verify_service.py"), "--model-config",
                            j["model_config"], "--context", str(b["context"]), "--port", str(j["port"]),
                            "--timeout", "10", *(["--gpu"] if "engine" in j else []),
                            *(["--allow-sglang-root"] if j.get("engine") == "sglang" else [])], env=env, check=True)
            with (run / "worker.log").open("a") as log:
                # VibeLife ships its own top-level lib package.
                cwd = src.parent if b["name"] == "vibelife" else src
                subprocess.run(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
            score = native_file(run, b["name"], j["smoke"])
            if not score:
                raise RuntimeError("Worker exited without its native score artifact")
            config.read(score)
            verify([b["repository"]])
            status["state"] = "completed"
        except BaseException:
            status["state"] = "failed"
            raise
        finally:
            status.update(finished_at=now(), elapsed_seconds=time.monotonic() - started)
            write_json(receipt, status)
    return 0


def main(key):
    p = argparse.ArgumentParser(description=f"Run native {key} evaluation")
    p.add_argument("--model-config", type=Path, default=P.configs / "models/example_qwen35_4b.json")
    p.add_argument("--bench-config", type=Path)
    p.add_argument("--run-dir", type=Path)
    p.add_argument("--port", type=int)
    p.add_argument("--chips", help="Logical devices used by this serving lane")
    p.add_argument("--engine", choices=("vllm", "sglang"), help="Enable portable CUDA serving")
    p.add_argument("--tp", type=int, default=1)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--dry-run", action="store_true")
    modes.add_argument("--preflight", action="store_true")
    p.add_argument("--concurrency", type=int)
    p.add_argument("--resume", action="store_true")
    if key in config.SMOKE_BENCHMARKS:
        p.add_argument("--smoke", action="store_true")
    if key == "tau3_banking":
        p.add_argument("--num-trials", type=int)
    if key == config.AB15:
        p.add_argument("--repeats", type=int)
    if key in ("automationbench", config.AB15):
        p.add_argument("--toolset", choices=config.LIMITED_TOOLSETS if key == config.AB15 else None)
        p.add_argument("--nonefix", action="store_true", help="Convert top-level 'None' tool arguments to null for diagnostics")
    if key == "mcp_atlas":
        p.add_argument("--recover-proxy", action="store_true", help="Replay the staged affected cohort on resume")
    if key == "vibelife":
        p.add_argument("--task")
    a = p.parse_args()
    if getattr(a, "recover_proxy", False) and not a.resume:
        p.error("--recover-proxy requires --resume")
    b, m = config.benchmark(key, a.bench_config), config.model(a.model_config, gpu=bool(a.engine))
    if key == "claw_eval" and (a.engine or any(os.getenv(k) for k in (
            "CLAW_SANDBOX_RUNTIME", "CLAW_REASONING_FIELD", "CLAW_TASKS_FILE", "CLAW_TASK_COUNT"))):
        claw_settings(b)
    if key == config.AB15 and a.repeats is not None:
        b["repeats"] = config.positive(a.repeats)
    if key == "tau3_banking" and a.num_trials is not None:
        b["num_trials"] = config.positive(a.num_trials)
    if key in ("automationbench", config.AB15) and a.nonefix:
        b["nonefix"] = True
    devices = (config.gpu_chips if a.engine else config.chips)(a.chips or m["chips"])
    if len(devices) % config.positive(a.tp) or (not a.engine and a.tp != 1):
        p.error("--tp must divide the GPU lane size")
    for field in ("toolset", "task"):
        if getattr(a, field, None):
            b[field] = getattr(a, field)
    run = beneath(a.run_dir or P.runs / m["variant"] / key, P.runs)
    if key in ("automationbench", config.AB15) and run.name in ({"automationbench", config.AB15} - {key}):
        p.error("Refusing to mix AutomationBench version directories")
    j = dict(benchmark=b, model=m, model_config=str(a.model_config.resolve()), run_dir=str(run),
             sampling=config.sampling(), chips=devices, port=config.positive(m["port"] if a.port is None else a.port, 65535),
             concurrency=config.positive(b["concurrency"] if a.concurrency is None else a.concurrency),
             smoke=getattr(a, "smoke", False))
    if a.engine:
        j.update(engine=a.engine, tp=a.tp, dp=len(devices) // a.tp)
    if key.startswith("bfcl_"):
        b["protocol"]["serving"].update(data_parallel_size=len(devices) // a.tp, tensor_parallel_size=a.tp,
                                         workers=j["concurrency"])
    cmd = [str(P.runtime / "envs" / b["environment"] / "bin/python"), "-m", "adapters." + WORKERS[key]]
    if a.dry_run:
        print(json.dumps(dict(j, command=cmd), indent=2))
        return 0
    if a.preflight:
        preflight(b)
        print(f"{key} inputs verified")
        return 0
    os.umask(0o077)
    return execute(j, cmd, a.resume, getattr(a, "recover_proxy", False))

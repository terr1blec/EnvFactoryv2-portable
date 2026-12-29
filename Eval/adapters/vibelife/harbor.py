"""Generate Harbor profiles from the pinned task Compose definitions and run its native verifier."""
import os
from pathlib import Path
import subprocess
import time
import tomllib

import yaml
from harbor.models.job.config import JobConfig

from adapters.vibelife.verify_trial import VALID_TERMINALS, inspect_task
from lib.job import job, output, source
from lib.paths import P, beneath
from lib.run_meta import lock, write_json
from lib.secrets import vllm_key


def profiles(task, runtime, jobs, j):
    model = j["model"]["model"]
    url = f"http://127.0.0.1:{j['port']}/v1"
    params = dict(j["sampling"], max_tokens=16384)
    thinking = dict(params.pop("chat_template_kwargs"), preserve_thinking=True)
    settings = {"$version": 4, "model": dict(name=model, enableOpenAILogging=True, openAILoggingDir="/logs/agent/qwen-wire"),
                "modelProviders": {"openai": [dict(id=model, name=model, envKey="OPENAI_API_KEY", baseUrl=url,
                generationConfig=dict(contextWindowSize=122880, timeout=600000, streamIdleTimeoutMs=600000,
                                      samplingParams=params, extra_body=dict(chat_template_kwargs=thinking)))]}}
    write_json(runtime / "profiles/qwen-settings.json", settings)
    services = yaml.safe_load((task / "environment/docker-compose.yaml").read_text())["services"]
    names = sorted(set(services) - {"main", "workspace-init", "world-controller"})
    module = "adapters.vibelife.provider:"
    profile = dict(job_name=task.name, jobs_dir=str(jobs), n_attempts=1, n_concurrent_trials=1,
                   retry={"max_retries": 0}, environment=dict(type=None, import_path=module+"VibeLifeApptainerEnvironment",
                   kwargs={"runtime_root": str(runtime)}), tasks=[{"path": str(task)}],
                   agents=[dict(name=None, import_path=module+"PreinstalledQwenCode", model_name="openai/"+model,
                   resume_trajectory=True, kwargs=dict(version="0.26.0", base_url=url),
                   env=dict(QWEN_CODE_SYSTEM_SETTINGS_PATH="/etc/qwen-code/hpc3-settings.json",
                            QWEN_CODE_MAX_OUTPUT_TOKENS="16384", NO_PROXY="*", no_proxy="*"),
                   mcp_servers=[dict(name=n, transport="streamable-http", url=f"http://{n}:8000/mcp") for n in names])])
    JobConfig.model_validate(profile)
    path = runtime / "profiles" / (task.name + ".json")
    write_json(path, profile)
    steps = tomllib.loads((task / "task.toml").read_text())["steps"]
    return dict(task=task.name, job_dir=str(jobs / task.name), config=str(path),
                expected_steps=[s["name"] for s in steps],
                expected_stages=sorted({int(s["verifier"]["env"]["VIRTUAL_STAGE"]) for s in steps}))


def main():
    j, run, src = job(), output(), source()
    assets = P.runtime / "vibelife/assets"
    runtime = src.parent / "harbor-runtime"
    runtime.mkdir(exist_ok=True)
    images = runtime / "images"
    if not images.exists():
        images.symlink_to(assets / "images")
    env = dict(os.environ, OPENAI_API_KEY=vllm_key(), APPTAINER_CONFIGDIR=str(runtime / "apptainer-config"),
               APPTAINER_CACHEDIR=str(runtime / "cache"), PATH=str(assets / "apptainer-auto/bin") + ":" + os.environ["PATH"])
    cohort = src / "harbor"
    selection = j["benchmark"]["smoke_task"] if j["smoke"] else j["benchmark"]["task"]
    tasks = sorted(t.parent for t in cohort.glob("*/*/task.toml")) if selection == "all" else [beneath(cohort / selection, cohort)]
    if selection == "all" and len(tasks) != 100:
        raise ValueError("Expected the 100-task Harbor cohort")
    scores = {}
    # The controller owns a fixed port shared by every Harbor profile on this node.
    import socket
    with lock(P.runtime / "locks" / ("vibelife-" + socket.gethostname())):
        for task in tasks:
            spec = profiles(task, runtime, runtime / "jobs", j)
            report = inspect_task(spec)
            if report["status"] not in VALID_TERMINALS:
                previous = Path(spec["job_dir"])
                if previous.exists():
                    previous.rename(previous.with_name(previous.name + "-interrupted-" + str(time.time_ns())))
                command = [str(P.runtime / "envs/vibelife/bin/harbor"), "run", "--config", spec["config"]]
                subprocess.run(command, env=env, check=False)
                report = inspect_task(spec)
            write_json(run / "acceptance" / (task.name + ".json"), report)
            if report["status"] not in VALID_TERMINALS:
                raise RuntimeError(f"Harbor trial incomplete for {task.name}: {report['status']}")
            scores[task.name] = report["score"]
    write_json(run / "summary.json", dict(tasks=len(scores), mean_reward=sum(scores.values()) / len(scores), scores=scores))


if __name__ == "__main__":
    main()

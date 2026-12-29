import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from adapters.claw_eval.finish_claw import finish
from lib.job import job, output, source
from lib.paths import P
from lib.run_meta import write_json
from lib.secrets import vllm_key


def stage_fixtures(fixture_source, src):
    fixtures = src.parent / "fixture-project"
    if fixtures.exists():
        return fixtures
    with tempfile.TemporaryDirectory(dir=src.parent) as tmp:
        tree = Path(tmp) / "fixtures"
        shutil.copytree(fixture_source, tree, symlinks=True,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", ".env", ".venv"))
        services = tree / "mock_services"
        if services.is_symlink() or services.is_file():
            services.unlink()
        elif services.exists():
            shutil.rmtree(services)
        services.symlink_to(src / "mock_services", target_is_directory=True)

        grader = Path("tasks/T001zh_email_triage/grader.py")
        original = fixture_source / grader
        if original.is_symlink() or original.exists():
            # Keep linked task data shared, but make each parent of the patched grader private.
            for parent in (grader.parent.parent, grader.parent):
                staged = tree / parent
                if staged.is_symlink():
                    staged.unlink()
                    staged.mkdir()
                    for child in (fixture_source / parent).iterdir():
                        (staged / child.name).symlink_to(child)
            target_grader = tree / grader
            if target_grader.is_symlink():
                target_grader.unlink()
            shutil.copy2(src / grader, target_grader)
        tree.rename(fixtures)
    return fixtures


def main():
    j, run, src = job(), output(), source()
    os.environ["CLAW_CONTEXT_LIMIT"] = str(j["benchmark"]["context"])
    runtime = P.runtime / "claw"
    fixtures = stage_fixtures(runtime / "fixtures", src)
    task_list = j["benchmark"].get("tasks_file", os.getenv("CLAW_TASKS_FILE", runtime / "tasks.txt"))
    raw = Path(task_list).read_bytes()
    digest = j["benchmark"].get("tasks_sha256")
    if digest and hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Claw task list changed after preflight")
    tasks = raw.decode().splitlines()
    count = int(os.getenv("CLAW_TASK_COUNT", j["benchmark"]["task_count"]))
    if count <= 0 or len(tasks) != len(set(tasks)) or len(tasks) != count or not all(tasks):
        raise ValueError("Invalid frozen Claw task list")
    sandbox = os.getenv("CLAW_SANDBOX_RUNTIME", "apptainer")
    field = os.getenv("CLAW_REASONING_FIELD", "reasoning")
    if sandbox not in ("docker", "apptainer") or field not in ("reasoning", "reasoning_content"):
        raise ValueError("Invalid Claw sandbox runtime or reasoning field")
    if j["smoke"]:
        tasks = tasks[:1]
    (run / "tasks.txt").write_text("\n".join(tasks) + "\n")
    traces = run / "traces"
    traces.mkdir(exist_ok=True)
    helper = dict(api_key="${DS_API_KEY}", base_url="${DEEPSEEK_OPENAI_BASE_URL}", model_id="${EVAL_LLM_MODEL}")
    params = dict(j["sampling"], max_tokens=j["benchmark"]["max_tokens"])
    model = dict(api_key="${CLAW_NPU_API_KEY}", base_url=f"http://127.0.0.1:{j['port']}/v1",
                 model_id=j["model"]["model"], context_window=j["benchmark"]["context"],
                 temperature=params.pop("temperature"), extra_body=params,
                 input_modalities=["text", "image"], reasoning_field=field)
    config = dict(model=model, judge=dict(helper, enabled=True, temperature=0.0), user_agent_model=helper,
                  defaults=dict(tasks_dir=str(fixtures / "tasks"), trace_dir=str(traces)), media=dict(strict_mode=True),
                  sandbox=dict(enabled=True, runtime="apptainer", apptainer_config=str(runtime / "apptainer.conf"),
                               runtime_dir=str(src.parent / "sandboxes"), image=str(runtime / "claw-eval-arm64.sif"),
                               memory_limit="4g", cpu_limit=2))
    if sandbox == "docker":
        config["sandbox"].pop("apptainer_config")
        config["sandbox"].update(runtime="docker", image=os.getenv("CLAW_DOCKER_IMAGE", "claw-eval-agent:latest"))
    # JSON is valid YAML and leaves native credential placeholders unexpanded.
    path = run / "config.yaml"
    write_json(path, config)
    env = dict(os.environ, DS_API_KEY=os.environ["EVAL_LLM_API_KEY"], CLAW_NPU_API_KEY=vllm_key(),
               DEEPSEEK_OPENAI_BASE_URL=os.environ["EVAL_LLM_BASE_URL"].rstrip("/").removesuffix("/v1") + "/v1",
               PATH=os.pathsep.join(map(str, (runtime / "ffmpeg/bin", runtime / "apptainer/bin",
                                              P.runtime / "envs/claw_eval/bin", os.environ["PATH"]))),
               APPTAINER_CACHEDIR=str(src.parent / "apptainer-cache"))
    cmd = [sys.executable, "-c", "from claw_eval.cli import main; main()", "batch", "--tasks-dir",
           str(fixtures / "tasks"), "--task-list", str(run / "tasks.txt"), "--config", str(path),
           "--sandbox", "--trials", "3", "--parallel", str(j["concurrency"]),
           "--port-base-offset", str(j["benchmark"].get("port_offset", 17000)), "--continue", str(traces)]
    subprocess.run(cmd, env=env, cwd=fixtures, check=False)
    finish(run, set(tasks))


if __name__ == "__main__":
    main()

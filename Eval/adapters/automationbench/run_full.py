#!/usr/bin/env python3
"""Run the pinned official CLI once per task slot and retain native results."""

from __future__ import annotations

import argparse
from datetime import datetime
import importlib.metadata
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.parse
import urllib.request


from lib.job import job, source
from lib.paths import P
from adapters.automationbench.hooks import install
from adapters.automationbench.repeats import expand, metrics
from lib.config import AB15, AB15_REVISION
from lib.run_meta import verify_repo

JOB = job()
SOURCE = source()
PYTHON = Path(sys.executable)
V15 = JOB["benchmark"]["name"] == AB15
SLOT = "index" if V15 else "name"
REPEATS = JOB["benchmark"]["repeats"] if V15 else 1
PATCH = install(SOURCE, V15)
PATCH_LABEL = "adapter_patch" if V15 else "source_registry_repair"
REVISION = AB15_REVISION if V15 else "4a8e1061254004d9dac807054eed33fad7d1ff14"
DOMAINS = ("sales", "marketing", "operations", "support", "finance", "hr")
TASK_TIMEOUT_SECONDS = 3600
CONTEXT_PATCH = P.runtime / "automationbench/context-patch"
PROTOCOL = {
    "model": JOB["model"]["model"],
    "model_revision": JOB["model"]["checkpoint"],
    "serving_stack": JOB.get("engine", "vLLM 0.30.0 / Ascend 0.30.0rc2 / CANN 9.2.0"),
    "toolset": JOB["benchmark"]["toolset"], "repetitions": REPEATS,
    "context_limit": 262144, "max_tokens_per_response": JOB["benchmark"]["max_tokens"],
    "max_steps": 50, "client_concurrency": JOB["concurrency"], "replicas": JOB.get("dp", len(JOB["chips"])),
    **JOB["sampling"], "ensure_complete": False,
    "helper_tools": "upstream_no_key_simulation", "strict_assertions": True,
}


def now():
    return datetime.now().astimezone().isoformat()


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def catalog():
    revision = REVISION  # The launcher verifies the pristine checkout before export.
    if V15:
        verify_repo(P.bench / "automationbench-1.5", AB15_REVISION)
        PROTOCOL["nonefix"] = JOB["benchmark"].get("nonefix", False)
    import sysconfig
    installed = Path(sysconfig.get_paths()["purelib"])
    for relative in ("verifiers/clients/openai_chat_completions_client.py", "verifiers/envs/multiturn_env.py"):
        if (installed / relative).read_bytes() != (CONTEXT_PATCH / "modified" / relative).read_bytes():
            raise RuntimeError(f"The reviewed provider context patch is missing: {relative}")
    if importlib.metadata.version("verifiers") != "0.2.1":
        raise RuntimeError("This run requires the verified verifiers==0.2.1 environment")
    sys.path.insert(0, str(SOURCE))
    from automationbench.domains import get_domain_dataset
    rows = []
    per_domain = 5 if V15 else 100
    for domain in DOMAINS:
        dataset = get_domain_dataset(domain)
        if len(dataset) != per_domain:
            raise RuntimeError(f"Expected {per_domain} {domain} tasks; found {len(dataset)}")
        for row in dataset:
            info = row["info"]
            if isinstance(info, str):
                info = json.loads(info)
            name = info["task_name"]
            if not name.startswith(domain + ".") or "," in name:
                raise RuntimeError(f"Unexpected official task name: {name!r}")
            rows.append({"index": len(rows) + 1, "domain": domain, "name": name})
    if len({row["name"] for row in rows}) != per_domain * len(DOMAINS):
        raise RuntimeError("Duplicate official task names")
    if JOB["smoke"]:
        rows = rows[:1]
    if V15:
        rows = expand(rows, REPEATS)
    return {"upstream_revision": revision, "protocol": PROTOCOL, "tasks": rows}


def native_result(path, task):
    data = json.loads(path.read_text())
    meta, summary, rows = data["meta"], data["summary"], data["tasks"]
    if meta["total_tasks"] != 1 or len(rows) != 1 or rows[0]["name"] != task["name"]:
        raise RuntimeError(f"Wrong official task selection in {path}")
    if (meta["model"], meta["toolset"], meta["max_steps"], meta["domains"]) != (
        PROTOCOL["model"], PROTOCOL["toolset"], 50, [task["domain"]]
    ):
        raise RuntimeError(f"Native protocol mismatch in {path}")
    if summary["tasks_with_errors"] or summary["aborted_tasks"]:
        raise RuntimeError(f"Native infrastructure error in {path}: {summary}")
    row = rows[0]
    context_stop = row.get("stop_condition") == "context_budget_exhausted"
    if context_stop:
        budget = row.get("context_budget") or {}
        if not (row.get("error") is None and row.get("is_completed") is True
                and row.get("is_truncated") is True and row.get("prompt_too_long") is True
                and budget.get("exhausted") is True
                and budget.get("context_limit") == PROTOCOL["context_limit"]
                and type(budget.get("prompt_tokens")) is int
                and budget["prompt_tokens"] >= PROTOCOL["context_limit"]
                and budget.get("requested_max_tokens") == PROTOCOL["max_tokens_per_response"]
                and budget.get("applied_max_tokens") == 0):
            raise RuntimeError(f"Unverified context-budget stop in {path}")
    score = float(row["score"])
    if not math.isfinite(score) or not 0 <= score <= 1 or not isinstance(row["passed"], bool):
        raise RuntimeError(f"Invalid native score in {path}")
    if not row.get("end_state") or not isinstance(row.get("assertion_results"), list) or not row["assertion_results"]:
        raise RuntimeError(f"Missing native terminal state/assertions in {path}")
    if summary["passed_count"] != int(row["passed"]):
        raise RuntimeError(f"Native pass count mismatch in {path}")
    tools = sum(message.get("role") == "tool" for message in row["messages"])
    if tools != row["num_tool_calls"]:
        raise RuntimeError(f"Native executed-tool count mismatch in {path}")
    return {
        **task, "passed": row["passed"], "score": score,
        "assertions_passed": row["assertions_passed"], "assertions_total": row["assertions_total"],
        "executed_tools": tools, "model_calls": row["num_model_calls"],
        "last_stop_reason": (row.get("stop_reasons") or [None])[-1],
        "context_budget_stopped": context_stop, "context_budget": row.get("context_budget"),
        "duration_seconds": meta["duration_seconds"], "native_result": str(path),
        "native_reported_input_tokens": row["input_tokens"],
        "native_reported_output_tokens": row["output_tokens"],
    }


def completed(run, manifest):
    results = []
    for task in manifest["tasks"]:
        case = run / "cases" / f"{task['index']:04d}"
        valid = []
        for attempt in sorted(case.glob("attempt-*")) if case.exists() else []:
            if (attempt / "verification_error.json").exists():
                continue
            exit_path = attempt / "exit_code"
            if not exit_path.exists():
                continue
            code = exit_path.read_text().strip()
            if code == "124" and (attempt / "timeout.json").exists():
                valid.append(timeout_result(attempt / "timeout.json", task))
            elif code == "0":
                valid.append(native_result(attempt / "official.json", task))
        if len(valid) > 1:
            raise RuntimeError(f"Duplicate successful attempts for {task['name']}")
        results.extend(valid)
    return results


def terminate_task(child):
    """Stop the task and any tool subprocesses in its process group."""
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    child.wait()


def wait_for_task(child, attempt, task):
    started = time.monotonic()
    marker = attempt / "tokenization.pending"
    try:
        code = child.wait(timeout=TASK_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        pending = marker.exists()
        terminate_task(child)
        if pending or marker.exists():
            raise RuntimeError(f"context_tokenization_error at task deadline: {attempt}")
        write_json(attempt / "timeout.json", {
            "task": task, "reason": "task_wall_time_exceeded",
            "timeout_seconds": TASK_TIMEOUT_SECONDS,
            "duration_seconds": time.monotonic() - started,
            "terminated_at": now(), "passed": False, "score": 0,
            "grading_source": "wall_time_policy",
        })
        return 124
    if marker.exists():
        raise RuntimeError(f"context_tokenization_error: {attempt}")
    return code


def timeout_result(path, task):
    data = json.loads(path.read_text())
    if not (data["task"] == task and data["reason"] == "task_wall_time_exceeded"
            and data["passed"] is False and data["score"] == 0
            and data["timeout_seconds"] == TASK_TIMEOUT_SECONDS
            and data["duration_seconds"] >= TASK_TIMEOUT_SECONDS):
        raise RuntimeError(f"Invalid wall-time failure in {path}")
    return {
        **task, "passed": False, "score": 0,
        "assertions_passed": None, "assertions_total": None,
        "executed_tools": None, "model_calls": None,
        "last_stop_reason": "task_wall_time_exceeded",
        "context_budget_stopped": False, "context_budget": None,
        "duration_seconds": data["duration_seconds"], "native_result": None,
        "timeout_result": str(path), "grading_source": "wall_time_policy",
        "native_reported_input_tokens": None, "native_reported_output_tokens": None,
    }


def aggregate(manifest, results):
    domain_results = {}
    for domain in DOMAINS:
        selected = [row for row in results if row["domain"] == domain]
        passed = sum(row["passed"] for row in selected)
        domain_results[domain] = {"expected": sum(t["domain"] == domain for t in manifest["tasks"]), "completed": len(selected), "passed": passed,
                                  "pass_rate": passed / len(selected) if selected else None}
    count = len(results)
    names = [row[SLOT] for row in results]
    expected_names = {row[SLOT] for row in manifest.get("tasks", [])}
    complete = len(names) == len(expected_names) and set(names) == expected_names
    summary = {
        "updated_at": now(), "status": "complete" if complete else "incomplete",
        "upstream_revision": manifest["upstream_revision"], "protocol": PROTOCOL,
        "expected_tasks": len(manifest["tasks"]), "completed_tasks": count, "passed_tasks": sum(row["passed"] for row in results),
        "native_scored_tasks": sum(row["native_result"] is not None for row in results),
        "timeout_tasks": sum(row["last_stop_reason"] == "task_wall_time_exceeded" for row in results),
        "scope": "smoke" if JOB["smoke"] else "full",
        "full_benchmark_pass_rate": sum(row["passed"] for row in results) / count if complete and not JOB["smoke"] else None,
        "smoke_pass_rate": sum(row["passed"] for row in results) / count if complete and JOB["smoke"] else None,
        "by_domain": domain_results,
        "length_stops": sum(row["last_stop_reason"] == "length" for row in results),
        "context_budget_stops": sum(row["context_budget_stopped"] for row in results),
        "step_limit_stops": sum(row["model_calls"] == 50 and row["last_stop_reason"] == "tool_calls" for row in results),
        "executed_tools": sum(row["executed_tools"] or 0 for row in results),
        "model_calls": sum(row["model_calls"] or 0 for row in results),
        "native_token_accounting": "Native totals omit each task's final response and exclude unfinished timed-out trajectories.",
        "tasks": results,
    }
    if V15:
        summary["adapter_patch"] = str(PATCH)
        summary["unique_tasks"] = len({r["name"] for r in manifest["tasks"]})
        summary.update(metrics(manifest["tasks"], results, REPEATS))
        for domain, stats in domain_results.items():
            stats.update(metrics([r for r in manifest["tasks"] if r["domain"] == domain],
                                 [r for r in results if r["domain"] == domain], REPEATS))
    else:
        summary["source_registry_repair"] = {"patch": str(PATCH), "affected_task": "hr.performance_feedback_logging", "description": "Register existing slack_find_user_by_id in ALL_TOOLS; tasks, tools implementation, rubric unchanged"}
        summary["comparison"] = f"Public 600-task {PROTOCOL['model']} run; only limited_zapier is aligned with SpecAgent. Existing sampling, budgets, official runner/scorer and source revision retained."
    return summary


def claim_tasks(queue, tasks):
    import fcntl
    cursor = queue / "queue.next"
    with (queue / "queue.lock").open("a") as lock:
        while True:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                index = int(cursor.read_text())
                if index >= len(tasks):
                    return
                cursor.write_text(str(index + 1))
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
            yield tasks[index]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", type=Path, required=True)
    parser.add_argument("--base-url", default=os.environ.get("AB_BASE_URL"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare-only", action="store_true")
    mode.add_argument("--verify-only", action="store_true")
    parser.add_argument("--shard-index", type=int, default=0)
    parser.add_argument("--shard-count", type=int, default=1)
    parser.add_argument("--task-list", type=Path)
    parser.add_argument("--queue", type=Path)
    parser.add_argument("--rank", type=int, choices=range(8))
    args = parser.parse_args()
    if not 0 <= args.shard_index < args.shard_count:
        parser.error("Invalid shard index/count")
    run = args.run_dir.resolve()
    run.mkdir(parents=True, exist_ok=True)
    manifest = catalog()
    manifest_path = run / "manifest.json"
    if manifest_path.exists() and json.loads(manifest_path.read_text()) != manifest:
        raise RuntimeError("Existing run manifest differs; keep this run's task list and protocol fixed")
    if not manifest_path.exists():
        write_json(manifest_path, manifest)
    results = completed(run, manifest)
    progress = aggregate(manifest, results)
    if args.verify_only:
        import fcntl
        with (run / "summary.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            progress = aggregate(manifest, completed(run, manifest))
            write_json(run / "aggregate.json", progress)
        print(json.dumps({k: v for k, v in progress.items() if k != "tasks"}, ensure_ascii=False))
        return 0 if progress["status"] == "complete" else 2
    progress_path = run / ("aggregate.json" if args.prepare_only else f"resume-worker-{args.shard_index}.json")
    write_json(progress_path, progress)
    if args.prepare_only or progress["status"] == "complete":
        print(json.dumps({"status": progress["status"], "expected_tasks": len(manifest["tasks"]), "completed_tasks": len(results)}))
        return 0
    if not args.base_url or not args.base_url.rstrip("/").endswith("/v1"):
        raise RuntimeError("Supply the allocated GPU service URL ending in /v1")
    base_url = args.base_url.rstrip("/")
    root_url = base_url[:-3]
    api_key = (P.secrets / "vllm_api_key").read_text().strip()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(base_url + "/models", headers={"Authorization": "Bearer " + api_key})
    with opener.open(request, timeout=15) as response:
        models = json.load(response)
    selected = [m for m in models["data"] if m["id"] == PROTOCOL["model"]]
    if len(selected) != 1 or selected[0].get("max_model_len") != PROTOCOL["context_limit"]:
        raise RuntimeError("The service must retain the 262144-token context")
    server = {"backend": JOB.get("engine", "vllm-ascend"), "context_length": selected[0]["max_model_len"]}
    if not any(model["id"] == PROTOCOL["model"] for model in models["data"]):
        raise RuntimeError("The allocated service is not serving the requested RL1 model")
    receipt = run / f"launch-{os.environ.get('SLURM_JOB_ID', 'manual')}-worker-{args.shard_index}.json"
    write_json(receipt, {"started_at": now(), "base_url": base_url,
                         "job_id": os.environ.get("SLURM_JOB_ID"), "server_info": server, "models": models,
                         "model_revision": PROTOCOL["model_revision"], "serving_stack": PROTOCOL["serving_stack"], "source_root": str(SOURCE), PATCH_LABEL: str(PATCH),
                         "context_patch": str(CONTEXT_PATCH),
                         "context_budget_policy": "Full prompt; min(65536, 262144 - exact chat token count); unchanged native world rubric"})
    env = dict(os.environ, AB_MODEL_API_KEY=api_key, OPENAI_API_KEY="", AUTOMATIONBENCH_STRICT_ASSERTIONS="1")
    excluded_proxy_hosts = [env.get("NO_PROXY", env.get("no_proxy", "")), "localhost", "127.0.0.1", urllib.parse.urlsplit(base_url).hostname]
    env["NO_PROXY"] = env["no_proxy"] = ",".join(host for host in excluded_proxy_hosts if host)
    done = {row[SLOT] for row in results}
    active_child = None
    def stop(signum, _frame):
        if active_child is not None:
            terminate_task(active_child)
        raise SystemExit(128 + signum)
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    by_name = {t[SLOT]: t for t in manifest["tasks"]}
    if args.queue:
        names = json.loads((args.queue / "tasks.json").read_text())
        assigned = claim_tasks(args.queue, [by_name[name] for name in names])
    elif args.task_list:
        names = json.loads(args.task_list.read_text())
        assigned = [by_name[name] for name in names]
    else:
        raise RuntimeError("Supply a task list or shared queue")
    finished = []
    for task in assigned:
        if task[SLOT] in done:
            continue
        case = run / "cases" / f"{task['index']:04d}"
        case.mkdir(parents=True, exist_ok=True)
        attempt = case / f"attempt-{len(list(case.glob('attempt-*'))) + 1:03d}"
        attempt.mkdir()
        result_path = attempt / "official.json"
        command = [str(PYTHON), "-m", "adapters.automationbench.cli", str(attempt / "model-http.jsonl"), "--model", PROTOCOL["model"], "--base-url", base_url,
                   "--api", "chat_completions", "--api-key-var", "AB_MODEL_API_KEY", "--toolset", PROTOCOL["toolset"],
                   "--domains", task["domain"], "--tasks", task["name"], "--num-examples", "1",
                   "--max-steps", "50", "--max-concurrent", "1",
                   "--extra-body", json.dumps({"max_tokens": PROTOCOL["max_tokens_per_response"], "_sglang_context_limit": PROTOCOL["context_limit"], "_context_tokenizer_api": JOB.get("engine", "vllm"), "chat_template_kwargs": {"enable_thinking": True}, **{
                       key: PROTOCOL[key] for key in ("temperature", "top_p", "top_k", "min_p",
                                                      "presence_penalty", "repetition_penalty")}}),
                   "--no-ensure-complete", "--export-json", str(result_path)]
        if args.rank is not None:
            command += ["--headers", f"X-data-parallel-rank={args.rank}"]
        write_json(attempt / "request.json", {"task": task, "protocol": PROTOCOL,
                   "task_timeout_seconds": TASK_TIMEOUT_SECONDS,
                   "started_at": now(), "command": command, "dp_rank": args.rank,
                   "job_id": os.environ.get("SLURM_JOB_ID"), "source_root": str(SOURCE),
                   PATCH_LABEL: str(PATCH)})
        print(json.dumps({"event": "start", **task, "attempt": str(attempt), "time": now()}), flush=True)
        with (attempt / "official.log").open("w") as log:
            env["BENCH_TOKENIZATION_MARKER"] = str(attempt / "tokenization.pending")
            active_child = subprocess.Popen(command, cwd=attempt, env=env, stdout=log,
                                            stderr=subprocess.STDOUT, start_new_session=True)
            returncode = wait_for_task(active_child, attempt, task)
            active_child = None
        (attempt / "exit_code").write_text(str(returncode) + "\n")
        if returncode == 124 and (attempt / "timeout.json").exists():
            row = timeout_result(attempt / "timeout.json", task)
        elif returncode:
            raise RuntimeError(f"Official CLI failed for {task['name']} (exit {returncode}); inspect {attempt}")
        else:
            try:
                row = native_result(result_path, task)
            except Exception as error:
                write_json(attempt / "verification_error.json", {"time": now(), "error": str(error)})
                raise
        finished.append(task)
        results.append(row)
        results.sort(key=lambda item: item["index"])
        write_json(progress_path, aggregate(manifest, results))
        print(json.dumps({"event": "completed", "completed": len(results), **row}, ensure_ascii=False), flush=True)
    verified = {r[SLOT] for r in completed(run, manifest)}
    if any(t[SLOT] not in verified for t in finished):
        raise RuntimeError("This worker has unverified tasks")
    print(json.dumps({"event": "worker_complete", "shard_index": args.shard_index,
                      "verified_assigned_tasks": len(finished)}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

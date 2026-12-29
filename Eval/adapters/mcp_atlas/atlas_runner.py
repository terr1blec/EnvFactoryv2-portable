
"""Run native Atlas evaluation and native claim scoring with task checkpoints."""
import argparse
import asyncio
import csv
import json
from multiprocessing import get_context
import os
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from time import monotonic, sleep, time_ns

import aiohttp
import httpx


from adapters.mcp_atlas.atlas_env import ATLAS, LIVE, RECOVER, ROOT, harness, mcp, redact, write_json, prepare_harness
from lib.job import job
from lib.paths import P

sys.path.insert(0, str(ATLAS))
import run_eval

csv.field_size_limit(1 << 27)
FIELDS = ("task_id","raw_conversation_history","response")
JUDGE = os.environ["EVAL_LLM_MODEL"]


def write_csv(path, fields, rows):
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(path)


async def candidate(task, model, harness_url):
    run_eval.HARNESS_URL = harness_url
    profile = job()["benchmark"]
    opts = argparse.Namespace(
        model=model, image=run_eval.DEFAULT_SANDBOX_IMAGE, timeout=profile["timeout_seconds"],
        max_turns=profile["max_turns"], max_tool_calls=profile["max_tool_calls"],
        extra_llm_params=profile["extra_llm_params"], tool_output_cap=None,
        context_window_management=None, system_prompt=None,
    )
    async with aiohttp.ClientSession(trust_env=False) as client:
        return await run_eval.run_one_task(client, task, opts, asyncio.Semaphore(1))


def run_task(model, port, task, selected):
    task_id = task["TASK"]
    directory = ROOT / model / "tasks"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{task_id}.json"
    if path.exists():
        return
    attempt = ROOT / model / "attempts" / task_id / str(time_ns())
    receipt = {"task_id":task_id,"port":port,"verbatim_tool_menu":selected["tool_names"],"status":"error"}
    print(f"{model} {task_id} started on port {port}", flush=True)
    try:
        with mcp(attempt, selected["routes"]) as sandbox:
            with httpx.Client(trust_env=False, timeout=90) as client:
                response = client.post(sandbox + "/list-tools")
                response.raise_for_status()
                live = {t["name"] for t in response.json() if not t.get("disabled")}
                if missing := set(selected["tool_names"]) - live:
                    raise RuntimeError(f"Original menu cannot be advertised: {sorted(missing)}")
            assert run_eval.parse_enabled_tools(task["ENABLED_TOOLS"]) == selected["tool_names"]
            with harness(attempt, port, sandbox) as endpoint:
                native = asyncio.run(candidate(task, job()["model"]["model"], endpoint))
        receipt["native"] = native
        if rollout_completed(native):
            receipt["status"] = "completed"
            write_json(path, receipt)
    except Exception as exc:
        receipt["error_type"] = type(exc).__name__
        receipt["reason"] = redact(str(exc))[:1000]
    write_json(attempt/"receipt.json", {
        k:v for k,v in receipt.items() if k != "native"
    } | ({"native_error":receipt["native"]["response"]} if receipt["status"] == "error" and "native" in receipt else {}))
    print(f"{model} {task_id} {receipt['status']}", flush=True)


def load_selected():
    with (P.runtime / "atlas/stable.csv").open(newline="") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames
        tasks = list(reader)
    manifest = json.loads((P.runtime / "atlas/selection.json").read_text())["selected"]
    assert [t["TASK"] for t in tasks] == [t["task_id"] for t in manifest]
    return fields, tasks, manifest


def rollout_completed(native):
    history = native.get("raw_conversation_history")
    if isinstance(history, str):
        try:
            history = json.loads(history)
        except ValueError:
            return False
    return bool(history) and not native["response"].startswith("ERROR:")


def score_chunk(source, model, chunk, fields, rows):
    out = source / "scoring" / f"chunk-{chunk}"
    out.mkdir(parents=True, exist_ok=True)
    name = os.environ.get("ATLAS_REPORT_MODEL_NAME", job()["model"]["model"])
    complete = {}
    canonical = out / "scores.json"
    if canonical.exists():
        complete = json.loads(canonical.read_text())
    pending = [r for r in rows if r["TASK"] not in complete]
    if not pending:
        return complete
    # One scorer invocation per chunk preserves native aggregation and avoids
    # repeating claims that already received a finite score.
    attempt = out / str(time_ns())
    attempt.mkdir()
    write_csv(attempt/"groundtruth.csv", fields, pending)
    candidate_rows = []
    for row in pending:
        p = source / "tasks" / f"{row['TASK']}.json"
        candidate_rows.append(json.loads(p.read_text())["native"])
    write_csv(attempt/"model_outputs.csv", FIELDS, candidate_rows)
    env = dict(os.environ, MPLBACKEND="Agg", MPLCONFIGDIR=str(attempt / "mpl"))
    env["EVAL_LLM_BASE_URL"] = env["EVAL_LLM_BASE_URL"].rstrip("/").removesuffix("/v1")
    cmd = [sys.executable, str(ATLAS/"services/scoring/score_claims.py"),
           "--groundtruth-file",str(attempt/"groundtruth.csv"),
           "--model-file",str(attempt/"model_outputs.csv"), "--model-name",name,
           "--output-dir",str(attempt), "--concurrency","4"]
    proc = subprocess.Popen(cmd, env=env, cwd=attempt, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    with (attempt/"score.log").open("w") as log:
        for line in proc.stdout:
            log.write(redact(line.decode(errors="replace")))
            log.flush()
    proc.wait()
    scored = attempt / f"scored_{name}.csv"
    if scored.exists():
        allowed = {r["TASK"] for r in pending}
        for row in csv.DictReader(scored.open()):
            assert row["TASK"] in allowed
            try:
                score = float(row["coverage_score"])
            except (ValueError, TypeError):
                continue
            if 0 <= score <= 1:
                complete[row["TASK"]] = row
    write_json(canonical, complete)
    return complete


def score_model(model, allow_partial=False):
    source = ROOT/model
    fields,tasks,_ = load_selected()
    chunks = [[r for r in tasks[i:i+16] if (source/"tasks"/f"{r['TASK']}.json").exists()]
              for i in range(0,len(tasks),16)]
    outputs = [json.loads((source/"tasks"/f"{r['TASK']}.json").read_text())["native"]
               for part in chunks for r in part]
    write_csv(source/"model_outputs.csv", FIELDS, [
        {k:v if k=="task_id" else run_eval.neutralize_csv_formula(v) for k,v in row.items()}
        for row in outputs
    ])
    name = os.environ.get("ATLAS_REPORT_MODEL_NAME", job()["model"]["model"])
    scored = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(score_chunk,source,model,idx,fields,rows)
                for idx,rows in enumerate(chunks) if rows]
        for future in as_completed(jobs):
            scored.update(future.result())
    if scored:
        path = source/"scoring"/f"scored_{name}.csv"
        ref = next(iter(scored.values()))
        write_csv(path, list(ref), [scored[r["TASK"]] for r in tasks if r["TASK"] in scored])
    report = {
        "candidate":name,"judge":JUDGE,"num_trials":1,"context":262144,"max_tokens":16384,
        "tasks_selected":len(tasks),"rollouts_complete":len(outputs),"native_claim_scores":len(scored),
        "rollout_failed_or_missing":len(tasks)-len(outputs),"judge_failed_or_missing":len(outputs)-len(scored),
        "excluded_from_500":500-len(tasks),
        "mean_coverage":sum(float(r["coverage_score"]) for r in scored.values())/len(scored) if scored else None,
        "complete":len(scored)==len(tasks),
        "missing_scores":[r["TASK"] for r in tasks if r["TASK"] not in scored],
    }
    write_json(source/"summary.json",report)
    print(json.dumps({k:v for k,v in report.items() if k!="missing_scores"}),flush=True)
    if not report["complete"] and not allow_partial:
        raise SystemExit("Atlas needs resume; see summary and attempts")


def main():
    from concurrent.futures import wait, FIRST_COMPLETED
    from adapters.mcp_atlas.atlas_preflight import preflight
    from adapters.mcp_atlas.atlas_monitor import inspect_attempts, finish
    j = job()
    model = j["model"]["variant"]
    work = ROOT / model
    _, tasks, menu = load_selected()
    selected = {row["task_id"]: row for row in menu}
    if len(tasks) != len(selected) or len(selected) != 197:
        raise ValueError("Expected the frozen 197-task Atlas cohort")
    from adapters.mcp_atlas import proxy_recovery
    if RECOVER:
        proxy_recovery.stage(LIVE, model, selected)
    work.mkdir(parents=True, exist_ok=True)
    if not RECOVER and os.environ.get("BENCH_RESUME") == "1":
        proxy_recovery.retire_failed(work, selected)
    prepare_harness()
    preflight(selected)
    for workers in (j["concurrency"], min(2, j["concurrency"])):
        pending = iter((task, row) for task, row in zip(tasks, menu)
                       if not (work / "tasks" / (task["TASK"] + ".json")).exists())
        with ProcessPoolExecutor(max_workers=workers, mp_context=get_context("spawn")) as pool:
            active = set()
            last_check = last_progress = monotonic()
            while True:
                while len(active) < workers:
                    pair = next(pending, None)
                    if pair is None:
                        break
                    active.add(pool.submit(run_task, model, j["port"], *pair))
                if not active:
                    break
                done, active = wait(active, timeout=15, return_when=FIRST_COMPLETED)
                for future in done:
                    future.result()
                    last_progress = monotonic()
                if monotonic() - last_check > 300:
                    inspect_attempts(work, selected)
                    preflight(selected, https_only=True)
                    last_check = monotonic()
                if monotonic() - last_progress > 1800:
                    raise RuntimeError("Atlas made no progress for 30 minutes")
    inspect_attempts(work, selected)
    score_model(model)
    finish(work, selected)
    if RECOVER:
        proxy_recovery.publish(LIVE, model, selected)


if __name__ == "__main__":
    main()

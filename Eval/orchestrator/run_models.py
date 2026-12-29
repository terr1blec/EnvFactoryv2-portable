"""Run a queue of model suites on independent serving lanes in one allocation."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from threading import Lock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib import config
from lib.paths import P, beneath
from lib.run_meta import lock, now, record, write_json
from orchestrator import collect_scores, run_suite


def write_scores(cohort, model_status):
    scores = {}
    sections = ["# Cohort scores"]
    for variant, row in model_status.items():
        run = beneath(P.runs / row["run_id"], P.runs)
        try:
            scores[variant] = collect_scores.collect(run)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            scores[variant] = {}
            row.update(state="failed", score_error=str(exc))
        sections.append(f"## {variant} ({row['state']})")
        if scores[variant]:
            sections.append(collect_scores.markdown_table(scores[variant], f"../{row['run_id']}/").rstrip())
        else:
            sections.append("No scores available.")
    write_json(cohort / "cohort_scores.json", scores)
    (cohort / "cohort_scores.md").write_text("\n\n".join(sections) + "\n")


def run_cohort(a, cohort, protocol):
    models = protocol["models"]
    status_path = cohort / "cohort_status.json"
    previous = config.read(status_path)["models"] if a.resume and status_path.exists() else {}
    status = {"state": "running", "started_at": now(), "models": {}}
    pending = Queue()
    reserved = {lane: [] for lane in protocol["lanes"]}
    for variant, model in models.items():
        # Suite and runner manifests both include the lane. Preserve it on retries.
        lane = previous.get(variant, {}).get("lane")
        status["models"][variant] = dict(run_id=model["run_id"], state="queued", lane=lane)
        if lane is None:
            pending.put(variant)
        else:
            reserved[lane].append(variant)
    for group in reserved.values():
        if not group and not pending.empty():
            group.append(pending.get_nowait())
    write_json(status_path, status)
    status_lock = Lock()

    def assignments(lane):
        yield from reserved[lane]
        while True:
            try:
                variant = pending.get_nowait()
            except Empty:
                return
            yield variant

    def update(variant, **changes):
        with status_lock:
            status["models"][variant].update(changes)
            write_json(status_path, status)

    def work(lane):
        for variant in assignments(lane):
            model = models[variant]
            cmd = [sys.executable, P.eval / "orchestrator/run_suite.py", "--model-config", model["model_config"],
                   "--run-id", model["run_id"], "--lane", lane, "--allocated-chips", str(protocol["allocated_chips"]),
                   "--jobid", a.jobid, "--benchmarks", *protocol["benchmarks"], *run_suite.runner_flags(a)]
            log_path = cohort / (variant + ".log")
            update(variant, state="running", lane=lane, started_at=now(), log=log_path.name)
            try:
                with log_path.open("a") as log:
                    subprocess.run(cmd, check=True, stdout=log, stderr=subprocess.STDOUT)
            except (OSError, subprocess.SubprocessError) as exc:
                update(variant, state="failed", error=str(exc), finished_at=now())
            else:
                update(variant, state="completed", finished_at=now())

    with ThreadPoolExecutor(max_workers=len(reserved)) as pool:
        list(pool.map(work, reserved))

    write_scores(cohort, status["models"])
    failed = any(row["state"] == "failed" for row in status["models"].values())
    status.update(state="failed" if failed else "completed", finished_at=now())
    write_json(status_path, status)
    return int(failed)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    run_suite.add_suite_arguments(p)
    p.add_argument("--models", nargs="+", type=Path, required=True, metavar="CONFIG")
    p.add_argument("--run-prefix", required=True)
    a = p.parse_args()
    try:
        prefix = config.name(a.run_prefix)
        cohort = beneath(P.runs / (prefix + "_cohort"), P.runs)
        models = {}
        outputs = {cohort}
        profiles = [(path.resolve(), config.model(path)) for path in a.models]
        keys, lanes, allocated = run_suite.selection(a, profiles[0][1])
        for path, m in profiles:
            variant = m["variant"]
            run_id = f"{prefix}_{variant}"
            run = beneath(P.runs / run_id, P.runs)
            if run in outputs:
                raise ValueError(f"Duplicate model or cohort run directory: {run}")
            outputs.add(run)
            models[variant] = dict(model_config=str(path), run_id=run_id)
    except (KeyError, OSError, ValueError) as exc:
        p.error(str(exc))
    protocol = dict(models=models, benchmarks=keys, lanes=[f"{chips}:{port}" for chips, port in lanes],
                    allocated_chips=allocated, num_trials=a.num_trials, concurrency=a.concurrency, smoke=a.smoke)
    if a.dry_run:
        print(json.dumps(protocol, indent=2))
        return 0
    os.umask(0o077)
    with lock(cohort / ".suite.lock", blocking=False):
        record(cohort, protocol, a.resume)
        return run_cohort(a, cohort, protocol)


if __name__ == "__main__":
    sys.exit(main())

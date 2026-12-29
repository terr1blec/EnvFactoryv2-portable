"""Isolate each native multi-turn trajectory, reuse validated results and replay successful prefixes."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from adapters.bfcl.registry import dp_rank, install
from lib.job import job, output
from lib.paths import P
from lib.run_meta import write_json

CATEGORIES = ("multi_turn_base", "multi_turn_miss_func", "multi_turn_miss_param", "multi_turn_long_context")
CONTEXT_FULL_EXIT = 3


def native_entry(ident, target):
    alias = install()
    from adapters.bfcl.qwen35_hpc4_handler import CONTEXT_FULL_MESSAGE
    from bfcl_eval._llm_response_generation import build_handler, multi_threaded_inference
    from bfcl_eval.utils import load_dataset_entry
    category = ident.rsplit("_", 1)[0]
    entry = next(row for row in load_dataset_entry(category) if row["id"] == ident)
    handler = build_handler(alias, job()["benchmark"]["protocol"]["temperature"])
    result = multi_threaded_inference(handler, entry, True, False)
    handler.write(result, result_dir=target / "result", update_mode=False)
    traceback = result.get("traceback")
    response = str(result.get("result", ""))
    if CONTEXT_FULL_MESSAGE in str(traceback) or CONTEXT_FULL_MESSAGE in response:
        return CONTEXT_FULL_EXIT
    if traceback or response.startswith("Error during inference"):
        raise RuntimeError(f"Incomplete native inference for {ident}")
    return 0


def main():
    from bfcl_eval.utils import load_dataset_entry
    j, root = job(), output()
    alias = j["model"]["model"] + "-HPC4-FC"
    groups = {category: [row["id"] for row in load_dataset_entry(category)] for category in CATEGORIES}
    ids = [i for entries in groups.values() for i in entries]
    frozen = json.loads((P.runtime / "bfcl/v3-task-ids.json").read_text())
    if len(ids) != 800 or len(frozen) != 800 or len(set(ids)) != 800 or set(ids) != set(frozen):
        raise ValueError("BFCL native catalog differs from frozen 800 IDs")
    if j["smoke"]:
        groups = {k: v[:1] for k, v in groups.items()}
    selected = [i for entries in groups.values() for i in entries]
    write_json(root / "task_ids.json", selected)

    def generate(idx, ident):
        task = root / "tasks" / ident
        canonical = task / "row.json"
        # Preserve the worker's outcome on resume even if BFCL omits the traceback from its row.
        context_marker = task / "context_exhausted"
        if canonical.is_file():
            return context_marker.is_file()
        attempt = task / str(time.time_ns())
        attempt.mkdir(parents=True)
        traces = sorted(task.glob("*/requests/" + ident + ".jsonl"))
        env = dict(os.environ, BFCL_PROJECT_ROOT=str(attempt), BFCL_TRACE_DIR=str(attempt / "requests"))
        rank = dp_rank(j, idx)
        if rank is None:
            env.pop("BFCL_DP_RANK", None)
        else:
            env["BFCL_DP_RANK"] = str(rank)
        if traces:
            env["BFCL_REPLAY"] = str(max(traces, key=lambda p: p.stat().st_size))
        with (attempt / "worker.log").open("w") as log:
            worker = subprocess.run([sys.executable, "-m", "adapters.bfcl.v3_parallel", ident, str(attempt)],
                                    env=env, stdout=log, stderr=subprocess.STDOUT)
        exhausted = worker.returncode == CONTEXT_FULL_EXIT
        if not exhausted:
            worker.check_returncode()
        result, = (attempt / "result").rglob("*_result.json")
        row, = [json.loads(line) for line in result.read_text().splitlines() if line]
        if row["id"] != ident or "result" not in row:
            raise ValueError(f"Unexpected BFCL result for {ident}")
        if exhausted:
            context_marker.touch()
        else:
            context_marker.unlink(missing_ok=True)
        write_json(canonical, row)
        return exhausted

    context_exhausted = set()
    failures = []
    with ThreadPoolExecutor(max_workers=j["concurrency"]) as pool:
        tasks = {ident: pool.submit(generate, idx, ident) for idx, ident in enumerate(selected)}
        for ident, task in tasks.items():
            try:
                if task.result():
                    context_exhausted.add(ident)
            except Exception as exc:
                failures.append(f"{ident}: {exc}")
    if failures:
        raise RuntimeError("Failed BFCL tasks: " + "; ".join(failures))
    scores = {}
    for category, entries in groups.items():
        folder = root / "result" / alias / "multi_turn"
        folder.mkdir(parents=True, exist_ok=True)
        with (folder / f"BFCL_v4_{category}_result.json").open("w") as stream:
            for ident in entries:
                row = json.loads((root / "tasks" / ident / "row.json").read_text())
                if row["id"] != ident:
                    raise ValueError(f"Invalid saved task {ident}")
                stream.write(json.dumps(row) + "\n")
    cmd = [sys.executable, "-m", "adapters.bfcl.registry", "evaluate", "--model", alias,
           "--test-category", ",".join(groups), "--result-dir", str(root / "result"), "--score-dir", str(root / "score")]
    subprocess.run(cmd + (["--partial-eval"] if j["smoke"] else []), check=True)
    for category, entries in groups.items():
        path, = (root / "score").rglob(f"BFCL_v4_{category}_score.json")
        header = json.loads(path.read_text().splitlines()[0])
        if header["total_count"] != len(entries):
            raise ValueError(f"Incomplete scores for {category}")
        scores[category] = header
    write_json(root / "summary.json", {"categories": scores, "expected_total": len(selected),
               "context_exhausted_ids": sorted(context_exhausted),
               "multi_turn_accuracy": sum(v["accuracy"] for v in scores.values()) / len(scores)})


if __name__ == "__main__":
    os.environ.setdefault("BFCL_PROJECT_ROOT", str(output()))
    if len(sys.argv) == 3:
        sys.exit(native_entry(sys.argv[1], Path(sys.argv[2])))
    else:
        main()

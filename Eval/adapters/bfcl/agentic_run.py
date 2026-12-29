"""Run the three BFCL Memory backends with their native prerequisite graph and scorer."""
import json
import os
import subprocess
import sys
import time

from lib.job import job, output
from lib.run_meta import write_json

MEMORY = ("memory_kv", "memory_vector", "memory_rec_sum")


def main():
    j, run = job(), output()
    phase = run / "memory"
    phase.mkdir(exist_ok=True)
    os.environ.update(BFCL_PROJECT_ROOT=str(phase), BFCL_TRACE_DIR=str(phase / "requests"))
    from bfcl_eval.utils import load_dataset_entry
    rows = {c: list(load_dataset_entry(c)) for c in MEMORY}
    ids = {r["id"] for entries in rows.values() for r in entries}
    if (len(ids) != 576 or sum("_prereq_" not in i for i in ids) != 465 or
            any(set(r.get("depends_on", [])) - ids for entries in rows.values() for r in entries)):
        raise ValueError("Unexpected official Memory catalog")
    write_json(run / "entry-ids.json", {c: [r["id"] for r in entries] for c, entries in rows.items()})
    alias = j["model"]["model"] + "-HPC4-FC"
    cli = [sys.executable, "-m", "adapters.bfcl.registry"]
    selection = ["--model", alias, "--test-category", ",".join(MEMORY)]
    if not (phase / "generation-complete.json").exists():
        # Partial snapshots depend on their prerequisite conversations. Restart as a unit.
        if any((phase / "result").rglob("*_result.json")) or (phase / "requests").exists():
            phase.rename(run / f"memory-interrupted-{time.time_ns()}")
            phase.mkdir()
        subprocess.run(cli + ["generate", *selection, "--num-threads", str(j["concurrency"]),
                              "--temperature", str(j["benchmark"]["protocol"]["temperature"]), "--include-input-log"], check=True)
        seen = []
        for path in (phase / "result").rglob("*_result.json"):
            for line in path.read_text().splitlines():
                row = json.loads(line)
                if row.get("traceback") or str(row["result"]).startswith("Error during inference"):
                    raise ValueError(f"Failed generation for {row['id']}")
                seen.append(row["id"])
        if len(seen) != len(ids) or set(seen) != ids:
            raise ValueError("Missing or repeated Memory generation")
        write_json(phase / "generation-complete.json", {"entries": len(seen)})
    subprocess.run(cli + ["evaluate", *selection, "--partial-eval"], check=True)
    scores = {}
    for category in MEMORY:
        path, = (phase / "score").rglob(f"BFCL_v4_{category}_score.json")
        head = json.loads(path.read_text().splitlines()[0])
        if head["total_count"] != 155:
            raise ValueError(f"Incomplete {category} scores")
        scores[category] = {k: head[k] for k in ("accuracy", "correct_count", "total_count")}
    write_json(run / "summary.json", {"categories": scores, "scored_tasks": 465, "generated": 576,
               "memory_accuracy": sum(v["correct_count"] for v in scores.values()) / 465})


if __name__ == "__main__":
    main()

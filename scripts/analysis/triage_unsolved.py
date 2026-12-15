"""Route frozen teacher gaps by task, not by the number of unsuccessful samples.

The best observed attempt selects a diagnostic queue. A successful reference
does not by itself prove that the public task was unambiguous or discoverable.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from scripts.analysis.audit_delivery_gaps import disputed_tasks
from scripts.sft.plan_teacher import index_catalog, write
from scripts.sft.prepare_curriculum import index


def route(attempts, status, disputed):
    if not attempts:
        return "infrastructure"
    if any(r["success"] for r in attempts):
        return "reported_success"
    if status != "ready":
        return "reference_review"
    if disputed:
        return "grade_review"
    done = [r for r in attempts if r["status"] == "verified" and r["term"] == "completed"]
    if not done:
        return "budget"
    safe = [r for r in done if not r["constraints"] and r["collateral"]]
    if any(not r["missed"] and r.get("delivery") for r in safe):
        return "delivery"
    if any(not r["missed"] for r in done):
        return "constraint_or_collateral"
    if not safe:
        return "only_gate_failures"
    return "partial" if any(r["shaped"] > 0 for r in safe) else "no_progress"


def gate_case(r):
    return (r["status"] == "verified" and r["term"] == "completed" and not r["success"]
            and not r["missed"] and (r["constraints"] or not r["collateral"])
            and r["step_status"] == "hard_gate" and not r["invalid"] and bool(r["changes"]))


def triage(receipts, catalog, disputed):
    by_task = defaultdict(list)
    for (tid, rep), r in receipts.items():
        if (not 0 <= rep < 8 or catalog[tid]["input_sha256"] != r["input_sha256"]
                or catalog[tid]["grade_fcn_sha256"] != r["grade_fcn_sha256"]):
            raise ValueError("Unexpected teacher replicate or task identity")
        by_task[tid].append(r)
    tasks, gates = [], []
    for tid, task in catalog.items():
        if "reference_review" not in task:
            raise ValueError("Run archived reference review first")
        group = by_task[tid]
        reason = route(group, task["status"], tid in disputed)
        tasks.append(dict(task_id=tid, input_sha256=task["input_sha256"], route=reason,
                          status=task["status"], difficulty=task["difficulty"], attempts=len(group),
                          completed=sum(r["term"] == "completed" for r in group),
                          completion_tokens=sum((r.get("usage") or {}).get("completion_tokens", 0) for r in group)))
        if task["status"] != "ready" or tid in disputed:
            continue
        for r in group:
            if gate_case(r):
                gates.append({k: r[k] for k in ("task_id", "rep", "input_sha256", "actions_sha256")})
    return tasks, gates


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("catalog", "delivery", "out"):
        parser.add_argument("--" + flag, type=Path, required=True)
    parser.add_argument("--replays", nargs="+", type=Path, required=True)
    args = parser.parse_args()
    receipts = index(args.replays)
    tasks, gates = triage(receipts, index_catalog([args.catalog]), disputed_tasks(receipts, args.delivery))
    args.out.mkdir(parents=True, exist_ok=False)
    write(args.out / "tasks.jsonl", tasks)
    write(args.out / "gate_cases.jsonl", gates)
    summary = dict(tasks=Counter(t["route"] for t in tasks), gate_cases=len(gates))
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(summary)

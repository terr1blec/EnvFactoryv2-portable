"""Create a stricter, separate catalog without editing the archive or teacher labels."""
from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path

from scripts.sft.plan_teacher import index_catalog, write
from src.utils.hashing import sha256_json


def review_reason(task, ref):
    """A replay is a witness for reachability, not a teacher demonstration."""
    if any(not task.get(k) or task[k] != ref.get(k)
           for k in ("task_id", "input_sha256", "grade_fcn_sha256", "difficulty")):
        raise ValueError("Reference does not belong to this task")
    if ref["status"] != "verified":
        return "unverified_reference"
    mode = ref.get("expected_action_mode")
    if (any(task.get(k) != ref.get(k) for k in ("family_id", "split_group", "base_world_sha256"))
            or bool(task.get("family_id")) != bool(mode)
            or task.get("expected_action_mode", mode) != mode
            or mode and not ref.get("family_sha256")):
        raise ValueError("Missing or inconsistent family evidence")
    if not ref["state"] or not ref["success"] or not ref["collateral"] or ref["constraints"] or ref["missing"]:
        return "reference_grade_review"
    if ref["invalid"]:
        return "reference_schema"
    if mode in {"readonly_reply", "noop_hold"}:
        if ref["trace_error"] or ref["changed_calls"] is None:
            return "unverified_effect"
        if ref["final_changed"] or ref["changed_calls"] or ref["changed_records"]:
            # A hold may be conditional or local. This is an inspection queue,
            # not a new success definition or a blanket zero-write reward.
            return "readonly_effect" if mode == "readonly_reply" else "hold_review"
    return None


def review(catalog, oracles):
    if not catalog or catalog.keys() != oracles.keys():
        raise ValueError("Incomplete or extra reference evidence")
    for tid, task in catalog.items():
        ref = oracles[tid]
        reason = review_reason(task, ref)
        if "reference_review" in task:
            raise ValueError("Start with the original preflight catalog")
        # Keep the old metadata under its original hash. In particular don't
        # inject a newly recovered mode into a signed native Swift row.
        yield dict(task, status=reason if reason and task["status"] == "ready" else task["status"],
                   reference_review=dict(preflight=task["status"], reason=reason,
                                         expected_action_mode=ref.get("expected_action_mode"),
                                         evidence_sha256=sha256_json(ref, strict=True)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, nargs="+", required=True)
    parser.add_argument("--oracles", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    records = list(review(index_catalog(args.catalog), index_catalog(args.oracles)))
    write(args.out, records)
    print(Counter(item["status"] for item in records))

"""Deterministic held-out selection and one-wave teacher planning. No model calls."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from scripts.analysis.sft_coverage import rows
from src.utils.hashing import sha256_json


def keys(row):
    # No inference of a missing base world from a phase's opening state.
    identity = {("lineage", row[k]) for k in ("family_id", "split_group", "base_world_sha256",
                                             "lifecycle", "opening_sha256") if row.get(k)}
    return identity | {("id", row["task_id"]), ("query", row["query_sha256"]),
                       ("menu", tuple(sorted(row["ecosystem"]))), ("input", row["input_sha256"])}


def index_catalog(paths):
    tasks = {}
    for path in paths:
        for item in rows(path):
            if item["task_id"] in tasks:
                raise ValueError("Duplicate task in catalog")
            tasks[item["task_id"]] = item
    return tasks


def freeze(old, candidates, quotas, seed):
    """Use input identities only. Do not look at teacher or student outcomes."""
    forbidden = set().union(*(keys(r) for r in old))
    eligible = [r for r in candidates if r["status"] == "ready" and not forbidden & keys(r)]
    order = sorted(eligible, key=lambda x: sha256_json([seed, x["input_sha256"]]))
    available = Counter(r["difficulty"] for r in eligible)
    chosen, reserved = [], set()
    for level in sorted(quotas, key=lambda k: (available[k] - quotas[k], k)):
        remaining = quotas[level]
        for row in order:
            if not remaining:
                break
            if row["difficulty"] == level and not reserved & keys(row):
                chosen.append(row)
                reserved.update(keys(row))
                remaining -= 1
        if remaining:
            raise ValueError(f"Insufficient disjoint {level} tasks; missing {remaining}. Never relax keys silently.")
    return chosen, [r for r in candidates if keys(r) & reserved]


def stable_students(receipts, catalog, model):
    """Exactly four complete, independent and clean in-training probes for this checkpoint."""
    seen = defaultdict(dict)
    runs = {}
    for r in receipts:
        if not model or r["model_sha256"] != model:
            raise ValueError("Student checkpoint mismatch")
        task = r["task_id"]
        if r["input_sha256"] != catalog[task]["input_sha256"]:
            raise ValueError("Student probe identity mismatch")
        rep = r["rep"]
        if type(rep) is not int or not 0 <= rep < 4 or rep in seen[task]:
            raise ValueError("Expected unique student probes 0..3")
        if not r.get("run_id") or runs.setdefault(task, r["run_id"]) != r["run_id"]:
            raise ValueError("Mixed or missing run identity for student probes")
        # An offline parse without the real generation prefixes cannot
        # establish mastery. Missing diagnostics must never stop sampling.
        probe = r.get("rollout")
        seen[task][rep] = (
            r.get("status") == "verified" and r.get("parser") == "schema-v2"
            and r.get("grade_fcn_sha256") == catalog[task]["grade_fcn_sha256"]
            and r.get("tools_sha256") == catalog[task]["tools_sha256"]
            and isinstance(probe, dict) and probe.get("reason") == "exact" and bool(probe.get("grade_sha256"))
            and r.get("graded") == 1 and r.get("completed") is True and r.get("term") == "completed"
            and r.get("success") == 1 and r.get("collateral") == 1 and r.get("constraints") == 0
            and r.get("invalid") == [] and r.get("blocked") == [] and r.get("feedback_spans") == 0
            and r.get("parse_failures") == 0 and r.get("tool_errors") == 0
        )
    return {tid for tid, probes in seen.items() if len(probes) == 4 and all(probes.values())}


def plan_wave(catalog, heldout, replays, admitted, stable):
    """Open at most one wave. Never use a later replicate to justify an earlier stop."""
    forbidden = set().union(*(keys(r) for r in heldout))
    attempts = defaultdict(dict)
    strategies = defaultdict(dict)
    for r in replays:
        tid, rep = r["task_id"], r["rep"]
        if tid not in catalog:
            continue
        if r["input_sha256"] != catalog[tid]["input_sha256"]:
            raise ValueError("Stale teacher attempt")
        if r["term"] in {"api_error", "runner_error"}:
            continue
        if rep in attempts[tid] or type(rep) is not int or not 0 <= rep < 8:
            raise ValueError("Duplicated or out-of-range teacher replicate")
        attempts[tid][rep] = r
    for a in admitted:
        tid, rep = a["task_id"], a["rep"]
        if tid not in catalog:
            continue
        r = attempts[tid][rep]
        if (a["input_sha256"] != r["input_sha256"] or a["actions_sha256"] != r["actions_sha256"]
                or not r["success"] or r["status"] != "verified" or r["term"] != "completed"):
            raise ValueError("Unverified or stale admitted trajectory")
        if a["clean"] and not a.get("action_only") and a["tokens"] <= 65536:
            strategies[tid][rep] = a["strategy"]
    for tid, row in sorted(catalog.items()):
        data = attempts[tid]
        if forbidden & keys(row):
            reason, pending = "reserved", []
        elif row["status"] != "ready":
            reason, pending = row["status"], []
        elif any(r["status"] != "verified" for r in data.values()):
            reason, pending = "review_replay", []
        else:
            reason, pending = "complete", []
            for k in (2, 4, 8):
                missing = sorted(set(range(k)) - data.keys())
                if missing:
                    reason, pending = f"wave_{k}", missing
                    break
                if k < 8 and tid in stable and len({s for i, s in strategies[tid].items() if i < k}) >= 2:
                    reason = "student_stable"
                    break
                if all(not data[i]["success"] and not data[i]["shaped"] for i in range(k)):
                    reason = "review_zero"
                    break
        yield {"task_id": tid, "input_sha256": row["input_sha256"], "route": reason, "reps": pending}


def write(path, records):
    with path.open("x") as f:
        for r in records:
            f.write(json.dumps(r, sort_keys=True, allow_nan=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    dev = sub.add_parser("freeze")
    dev.add_argument("--exclude", nargs="+", type=Path, required=True)
    dev.add_argument("--candidates", nargs="+", type=Path, required=True)
    dev.add_argument("--previous", type=Path, help="Keep the prior development inputs and siblings reserved")
    dev.add_argument("--seed", type=int, default=20261213)
    dev.add_argument("--quotas", nargs=3, type=int, default=(24, 18, 18), metavar=("HARD", "MEDIUM", "EASY"))
    dev.add_argument("--out", type=Path, required=True)
    wave = sub.add_parser("wave")
    wave.add_argument("--catalog", type=Path, required=True)
    wave.add_argument("--heldout", nargs="+", type=Path, required=True)
    wave.add_argument("--replays", nargs="+", type=Path, default=[])
    wave.add_argument("--admitted", type=Path)
    wave.add_argument("--student", type=Path)
    wave.add_argument("--model-sha256")
    wave.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "freeze":
        if min(args.quotas) < 0 or not sum(args.quotas):
            parser.error("Invalid quotas")
        old = list(index_catalog(args.exclude).values())
        candidates = index_catalog(args.candidates)
        pool = list(candidates.values())
        chosen, reserved = freeze(old, pool, dict(zip(("hard", "medium", "easy"), args.quotas)), args.seed)
        locked = {r["task_id"]: r for r in chosen}
        if args.previous:
            for tid, prior in index_catalog([args.previous]).items():
                current = candidates[tid]
                if keys(prior) != keys(current) or prior["grade_fcn_sha256"] != current["grade_fcn_sha256"]:
                    raise ValueError(f"Previous development task changed: {tid}")
                locked[tid] = current
            reserved_keys = set().union(*(keys(r) for r in locked.values()))
            reserved = [r for r in pool if keys(r) & reserved_keys]
        args.out.mkdir(parents=True, exist_ok=False)
        write(args.out / "development.jsonl", chosen)
        write(args.out / "reserved.jsonl", locked.values())
        write(args.out / "exclude.jsonl", reserved)
        print("tasks", len(chosen), "reserved", len(reserved), "sha256", sha256_json(chosen))
    else:
        catalog = index_catalog([args.catalog])
        stable = stable_students(rows(args.student), catalog, args.model_sha256) if args.student else set()
        plan = list(plan_wave(catalog, index_catalog(args.heldout).values(),
                              (r for p in args.replays for r in rows(p)),
                              rows(args.admitted) if args.admitted else (), stable))
        write(args.out, plan)
        print(Counter(r["route"] for r in plan), "new attempts", sum(len(r["reps"]) for r in plan))


if __name__ == "__main__":
    main()

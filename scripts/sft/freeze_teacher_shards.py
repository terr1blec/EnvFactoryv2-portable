"""Snapshot existing teacher shards, excluding reserved lineages before reading outcomes.

For a batch already scheduled at K=8, not a request for more samples. Only
materialize closed tasks; never infer a pass/fail from an infrastructure error.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path

from scripts.analysis.sft_coverage import rows
from scripts.sft.plan_teacher import index_catalog, keys
from scripts.sft.preflight_teacher import copy_snapshots, task_identity
from src.utils.hashing import sha256_json


def committed(path, inflight, receipt):
    """Bound an append-only log by the opening file size, never a live EOF."""
    h = hashlib.sha256()
    with path.open("rb") as stream:
        size = remaining = os.fstat(stream.fileno()).st_size
        while remaining:
            line = stream.readline(remaining)
            if not line:
                raise ValueError("Teacher shard truncated during snapshot")
            if not line.endswith(b"\n"):
                if not inflight:
                    raise ValueError("Incomplete final teacher record")
                break
            h.update(line)
            remaining -= len(line)
            yield json.loads(line)
        receipt.update(bytes=size - remaining, sha256=h.hexdigest())


def eligible_tasks(source, catalog, plan, heldout):
    if not heldout or not catalog or catalog.keys() != plan.keys():
        raise ValueError("Need full plan, catalog and non-empty reservation")
    forbidden = set().union(*(keys(item) for item in heldout.values()))
    eligible, hashes = set(), {}
    for row in rows(source):
        tid = row["id"]
        task = catalog[tid]
        if (tid in hashes or plan[tid]["input_sha256"] != task["input_sha256"]
                or any(task.get(k) != v for k, v in task_identity(row).items())):
            raise ValueError("Duplicate or stale task identity")
        hashes[tid] = sha256_json(row, strict=True)
        if plan[tid]["route"] == "wave_2":
            if task["status"] != "ready" or keys(task) & forbidden or plan[tid]["reps"] != [0, 1]:
                raise ValueError("Ineligible task in teacher plan")
            eligible.add(tid)
    if hashes.keys() != plan.keys() or not eligible:
        raise ValueError("Missing source tasks or empty eligibility")
    return eligible, hashes


def freeze(source, shards, catalog, plan, heldout, destination, *, inflight=False):
    if destination.exists():
        raise FileExistsError(destination)
    eligible, hashes = eligible_tasks(source, catalog, plan, heldout)
    owner, slots = {}, defaultdict(dict)
    infra, receipts = Counter(), []
    for part, log in shards:
        tasks = []
        for row in rows(part):
            tid = row["id"]
            if tid in owner or hashes.get(tid) != sha256_json(row, strict=True):
                raise ValueError("Shard differs from source or overlaps another shard")
            owner[tid] = len(receipts)
            tasks.append((tid, row["prompt"]))
        info = {"shard": part.name, "log": log.name, "tasks": len(tasks)}
        models = set()
        for a in committed(log, inflight, info):
            index, rep, tid = a["row_idx"], a["replicate"], a["task_id"]
            if (type(index) is not int or not 1 <= index <= len(tasks) or tasks[index - 1][0] != tid
                    or type(rep) is not int or not 0 <= rep < 8):
                raise ValueError("Invalid shard row or teacher replicate")
            if tid not in eligible:
                continue
            if a.get("error") or a["termination_reason"] in {"api_error", "runner_error"}:
                infra[tid] += 1
                slots[tid].setdefault(rep, None)
                continue
            prompt = tasks[index - 1][1]
            if a["messages"][:len(prompt)] != prompt or slots[tid].get(rep) is not None:
                raise ValueError("Unbound or duplicate teacher trajectory")
            models.add(a["model"])
            slots[tid][rep] = a
        if len(models) > 1:
            raise ValueError("Mixed teacher models within one shard")
        receipts.append(dict(info, models=sorted(models)))
    if owner.keys() != hashes.keys():
        raise ValueError("Shards are not a partition of the batch")
    closed = {tid for tid in eligible if len(slots[tid]) == 8}
    if not closed or (not inflight and closed != eligible):
        raise ValueError("Incomplete teacher slots")
    out = destination.with_name(destination.name + ".incomplete")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    (out / "envs").mkdir(mode=0o700)
    counts = Counter()
    with ((out / "frozen_train.jsonl").open("x") as tasks_out,
          (out / "attempts_k8.jsonl").open("x") as attempts_out,
          (out / "receipt.jsonl").open("x") as ledger):
        for row in rows(source):
            tid = row["id"]
            if tid not in closed:
                continue
            if sha256_json(row, strict=True) != hashes[tid]:
                raise ValueError("Batch changed during snapshot")
            copy_snapshots(row["metadata"]["envs"], source.parent, out)
            tasks_out.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            valid = [i for i in range(8) if slots[tid][i] is not None]
            for rep in valid:
                attempts_out.write(json.dumps(slots[tid][rep], ensure_ascii=False, allow_nan=False) + "\n")
            counts[len(valid)] += 1
            ledger.write(json.dumps(dict(task_id=tid, source_sha256=hashes[tid], shard=owner[tid],
                                         valid=valid, infrastructure=infra[tid])) + "\n")
    if sum(counts.values()) != len(closed):
        raise ValueError("Incomplete or changed source batch")
    summary = dict(eligible=len(eligible), closed=len(closed), valid_slots=counts, shards=receipts,
                   inflight=inflight, infrastructure=sum(infra[t] for t in closed))
    summary["sha256"] = {}
    for p in sorted(out.glob("*.jsonl")):
        with p.open("rb") as stream:
            summary["sha256"][p.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    (out / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    out.rename(destination)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--shard", nargs=2, action="append", metavar=("BUNDLE", "ATTEMPTS"), type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--heldout", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--inflight", action="store_true")
    args = parser.parse_args()
    print(freeze(args.source, args.shard, index_catalog([args.catalog]), index_catalog([args.plan]),
                 index_catalog(args.heldout), args.out, inflight=args.inflight))

"""Separate unmet goals from broken protections using the pinned initial world.

Run with AutomationBench's Python, not the training interpreter. No tool calls,
terminal-world reconstruction or rescoring. Only aggregate counts leave this process.
"""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import json
from pathlib import Path

from scripts.analysis.audit_ab_transfer import checked_result, comparable
from scripts.eval.run_automationbench_sglang import PIN, attempts, read
from src.eval.automationbench.worker import _prepare
from src.utils.hashing import sha256_json


def initial_results(runtime, domains):
    """Ask the upstream rubric, not a heuristic based on assertion names."""
    results = {}
    strip = runtime["strip_none_values"]
    for domain in domains:
        for row in runtime["get_domain_dataset"](domain):
            info = row["info"]
            info = json.loads(info) if isinstance(info, str) else deepcopy(info)
            key = (domain, info["task_name"])
            initial = strip(info["initial_state"])
            if key in results or not initial:
                raise ValueError("Duplicate or missing initial world")
            info["assertions"] = [strip(a) for a in info["assertions"]]
            state = dict(info=info, initial_state=initial, world=runtime["WorldState"](**deepcopy(initial)))
            runtime["partial_credit"](state)
            results[key] = state["_assertion_results"]
    return results


def diagnose(initial, row):
    """Compare identical assertion contracts, preserving the official denominator."""
    if row is None:
        return {"status": "timeout"}
    targets, guards, ignored = 0, 0, 0
    missed, broken = [], []
    scored = initial_scored = initial_hits = 0
    for before, after in zip(initial, row["assertion_results"], strict=True):
        name, params = before["type"], before["params"]
        if name != after["type"] or sha256_json(params, strict=True) != sha256_json(after["params"], strict=True):
            raise ValueError("Official assertion identity changed")
        informational = params.get("scored") is False or params.get("excluded") is True
        forced = params.get("excluded") is False
        # Free successes disappear from the denominator. Breaking one adds a
        # scored failure. Explicit opt-outs never enter either denominator.
        for assertion in (before, after):
            free = before["passed"] and assertion["passed"] and not forced
            if assertion["excluded"] != (informational or free):
                raise ValueError("Unexpected assertion exclusion")
        if informational:
            ignored += 1
            continue
        initial_scored += not before["excluded"]
        initial_hits += before["passed"] and not before["excluded"]
        scored += not after["excluded"]
        if before["passed"]:
            guards += 1
            if not after["passed"]:
                broken.append(name)
        else:
            targets += 1
            if not after["passed"]:
                missed.append(name)
    if row["passed"] != (scored > 0 and not missed and not broken):
        raise ValueError("Unexplained official outcome")
    if not scored:
        status = "no_scored"
    elif broken and missed:
        status = "both"
    elif broken:
        status = "broken_only"
    elif missed:
        status = "missed_only"
    else:
        status = "pass"
    return dict(status=status, initial_pass=initial_scored > 0 and initial_hits == initial_scored,
                targets=targets, guards=guards, ignored=ignored, missed=missed, broken=broken)


def summarize(rows):
    counts = Counter(planned=len(rows))
    failures = defaultdict(Counter)
    for row in rows:
        counts[row["status"]] += 1
        if row["status"] == "timeout":
            continue
        counts["official"] += 1
        for key in ("targets", "guards", "ignored", "initial_pass"):
            counts[key] += row[key]
        counts["requires_change"] += bool(row["targets"])
        counts["changed_to_pass"] += row["status"] == "pass" and bool(row["targets"])
        counts["kept_initial_pass"] += row["status"] == "pass" and row["initial_pass"]
        counts["broke_initial_pass"] += row["status"] != "pass" and row["initial_pass"]
        counts["tasks_breaking_guard"] += bool(row["broken"])
        counts["tasks_with_guard"] += bool(row["guards"])
        single = len(row["missed"]) + len(row["broken"]) == 1
        for key in ("missed", "broken"):
            counts[key] += len(row[key])
            for name, n in Counter(row[key]).items():
                failures[name].update({key: n, key + "_tasks": 1, key + "_sole": int(single)})
    return dict(counts=counts, by_type=dict(failures))


def transitions(control, treatment):
    counts, matrix = Counter(), Counter()
    for old, new in zip(control, treatment, strict=True):
        a, b = old["status"], new["status"]
        if "timeout" in (a, b):
            counts["unknown"] += 1
            continue
        counts["paired"] += 1
        matrix[f"{a}_to_{b}"] += 1
        counts["new_guard_failure"] += not old["broken"] and bool(new["broken"])
        counts["cleared_guard_failure"] += bool(old["broken"]) and not new["broken"]
        counts["gained_initial_pass"] += old["initial_pass"] and a != "pass" and b == "pass"
        counts["lost_initial_pass"] += old["initial_pass"] and a == "pass" and b != "pass"
    return dict(counts=counts, matrix=matrix)


def audit(roots, checkout):
    manifests = [read(root / "manifest.json") for root in roots]
    tasks = manifests[0]["tasks"]
    protocol = manifests[0]["protocol"]
    if (protocol["revision"] != PIN or protocol["toolset"] != "limited_zapier"
            or protocol["strict_assertions"] is not True):
        raise ValueError("Expected pinned, strict limited_zapier receipts")
    for manifest in manifests:
        comparable(manifests[0], manifest)
    models = [m["protocol"]["model"] for m in manifests]
    if len(set(models)) != len(models):
        raise ValueError("Use distinct model identities")
    initial = initial_results(_prepare(checkout), sorted({t["domain"] for t in tasks}))
    selected = [initial[t["domain"], t["name"]] for t in tasks]
    runs, reports = [], {}
    for model, root, manifest in zip(models, roots, manifests, strict=True):
        rows, scores = [], []
        by_domain = defaultdict(list)
        for i, task in enumerate(tasks):
            paths = attempts(root, i)
            if not paths:
                raise ValueError(f"Missing attempt for task {i}")
            result = checked_result(paths[-1], task, manifest["protocol"])
            scores.append(result["score"] if result else None)
            item = diagnose(selected[i], result)
            rows.append(item)
            by_domain[task["domain"]].append(item)
        reports[model] = dict(manifest_sha256=sha256_json(manifest, strict=True),
                              scores_sha256=sha256_json(scores, strict=True), **summarize(rows),
                              by_domain={d: summarize(group)["counts"] for d, group in by_domain.items()})
        runs.append(rows)
    return dict(revision=PIN, initial_sha256=sha256_json(selected, strict=True), runs=reports,
                treatment=models[0], versus={m: transitions(rows, runs[0])
                                            for m, rows in zip(models[1:], runs[1:], strict=True)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("treatment", type=Path)
    parser.add_argument("--control", type=Path, action="append", default=[])
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = audit([args.treatment, *args.control], args.checkout.resolve())
    with args.out.open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    for name, result in report["runs"].items():
        print(name, dict(result["counts"]))


if __name__ == "__main__":
    main()

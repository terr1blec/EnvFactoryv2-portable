"""Join independent frozen-world ID interventions. Never alter a grader or rollout."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path

from scripts.sft.prepare_curriculum import index
from src.utils.hashing import sha256_json


def checked_trials(probes):
    """A rejected edit is not a failed task. A broken grader is not usable evidence."""
    for t in probes:
        if t["outcome"] == "schema_rejected":
            continue
        if (t["outcome"] not in {"passed", "gate", "missed"} or not math.isfinite(t["delta"])
                or type(t["new_errors"]) is not int or t["new_errors"] < 0
                or type(t["same_report"]) is not bool or type(t["same_state"]) is not bool):
            raise ValueError("Invalid or incomplete counterfactual trial")
        yield t


def interventions(trajectory, first, others, multi, absence):
    """One result per funded edge, irrespective of ID count and number of alternatives."""
    n = first["witnesses"]
    if type(n) is not int or n < 1:
        raise ValueError("Missing witness")
    if n > 1:
        if (first["outcome"] != "multiple_ids" or others["outcome"] != "multiple_ids"
                or len(multi["probes"]) != n):
            raise ValueError("Incomplete multi-ID audit")
        witnesses = multi["probes"]
        swaps = [trial for witness in witnesses for trial in witness["swaps"]]
    elif first.get("outcome") == "no_sibling":
        if others["outcome"] != "no_sibling":
            raise ValueError("Inconsistent lack of siblings")
        witnesses, swaps = [], []
    else:
        size = first["alternatives"]
        if type(size) is not int or size < 1 or others["alternatives"] != size:
            raise ValueError("Changed alternatives")
        pick = int(sha256_json([trajectory, first["source"], first["target"]], strict=True), 16) % size
        if others["original_index"] != pick or sorted([pick] + [r["index"] for r in others["others"]]) != list(range(size)):
            raise ValueError("Missing or repeated sibling")
        witnesses, swaps = [], [first, *others["others"]]
    omitted = absence["probes"] if absence else []
    if absence and len(omitted) != n:
        raise ValueError("Incomplete argument audit")
    for field in ("matched", "observed"):
        for probe in (witnesses, omitted):
            if probe and any(p[field] for p in probe) != others["any_" + field]:
                raise ValueError("Changed evidence")
        if witnesses and omitted and [p[field] for p in witnesses] != [p[field] for p in omitted]:
            raise ValueError("Changed witness order")
    optional = [p for p in omitted if p["outcome"] not in {"required", "nested"}]
    return list(checked_trials(swaps)), list(checked_trials(optional))


def links(row, record, subset):
    if row["receipt_sha256"] != sha256_json(record, strict=True):
        raise ValueError("Different source trajectory or verdict")
    entries = {(e["source"], e["target"]): e for e in row["links"]}
    if len(entries) != len(row["links"]) or entries.keys() != subset:
        raise ValueError("Duplicate, missing or unexpected link")
    return entries


def summarize(records, draw, remaining, multiple, omit):
    if not records or not records.keys() == draw.keys() == remaining.keys() == omit.keys():
        raise ValueError("Incomplete link receipts")
    needed = {k for k, r in draw.items() if any(e["witnesses"] > 1 for e in r["links"])}
    if not needed <= multiple.keys() <= records.keys():
        raise ValueError("Missing or unexpected multi-ID trajectories")
    stats = {k: Counter() for k in ("swap", "omit")}
    tasks = {k: set() for k in stats}
    classes, mass, review = Counter(), Counter(), []
    for key, rec in records.items():
        n = rec["n_calls"]
        pairs = {(i, j): value for i, j, value in rec["links"]}
        if (not pairs or len(pairs) != len(rec["links"]) or rec["step_status"] != "ok"
                or not rec["success"] or rec["status"] != "verified"):
            raise ValueError("Expected verified successful traces with funded links")
        one = links(draw[key], rec, pairs.keys())
        rest = links(remaining[key], rec, pairs.keys())
        many = links(multiple[key], rec, {k for k, e in one.items() if e["witnesses"] > 1}) if key in multiple else {}
        absent = links(omit[key], rec, {k for k in pairs if k[1] < n})
        gains = {i: value for i, _, value in rec["positive"]}
        for (i, j), value in pairs.items():
            first = one[i, j]
            group = [m[i, j] for m in (one, rest, many, absent) if (i, j) in m]
            if (not 0 <= i < j <= n or not 0 < value <= 1 or i not in gains or j not in gains
                    or any(e["credit"] != value or e["role"] != ("answer" if j == n else "write")
                           or e["witnesses"] != first["witnesses"] for e in group)):
                raise ValueError("Changed credit or endpoint")
            trials = interventions(rec["trajectory_sha256"], first, rest[i, j],
                                   many.get((i, j)), absent.get((i, j)))
            survived = []
            for kind, tests in zip(stats, trials, strict=True):
                if not tests:
                    continue
                tasks[kind].add(key[0])
                passed = [r for r in tests if r["outcome"] == "passed"]
                stats[kind].update(edges=1, trials=len(tests), passed=len(passed),
                                   edges_with_pass=int(bool(passed)),
                                   same_report_changed_state=sum(r["same_report"] and not r["same_state"] for r in passed),
                                   without_new_errors=sum(not r["new_errors"] for r in tests),
                                   edges_without_new_errors=int(any(not r["new_errors"] for r in tests)))
                if passed:
                    survived.append(kind)
            # A surviving edit puts the whole edge on hold. Do not redistribute
            # its share to other reads, inflate the outcome, or penalize the writer.
            label = ("review" if survived else "swap_sensitive" if trials[0] else
                     "omission_only" if trials[1] else "untested")
            classes[label] += 1
            mass[label] += value
            if survived:
                gains[i] -= value
                gains[j] += value
                review.append(dict(task_id=key[0], rep=key[1], source=i, target=j,
                                   returned=value, survives=survived))
        if min(gains.values()) < -1e-9 or not math.isclose(sum(gains.values()), rec["mass"], abs_tol=1e-9):
            raise ValueError("Non-conserving shadow return")
    return dict(trajectories=len(records), tasks=len({t for t, _ in records}), edges=sum(classes.values()),
                classes=classes, credit=mass, review=review,
                **{k: dict(v, tasks=len(tasks[k])) for k, v in stats.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("records", "draw", "remaining", "multiple", "omit"):
        parser.add_argument("--" + name, type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = summarize(*(index(getattr(args, k)) for k in ("records", "draw", "remaining", "multiple", "omit")))
    with args.out.open("x") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
    print(json.dumps({k: v for k, v in result.items() if k != "review"}))

"""Offline coverage and sampling diagnostics for completed K=8 teacher batches.

Pass the exact *train.jsonl inputs, not all_qualified files or partial exports.
Reads task metadata and attempts; prints counts only. No grading or model calls.
"""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path


def rows(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            yield json.loads(line)


def audit(inputs):
    totals = defaultdict(Counter)
    tasks = set()
    terms = Counter()
    for source in inputs:
        labels = {}
        for row in rows(source):
            key = row["id"]
            if key in tasks:
                raise ValueError(f"Duplicate task: {key}")
            tasks.add(key)
            md = row["metadata"]
            labels[key] = (md["difficulty"]["level"], md.get("metrics", {}).get("solver_probe"))

        attempts = defaultdict(dict)
        for row in rows(source.parent / "attempts_k8.jsonl"):
            term = row["termination_reason"]
            terms[term] += 1
            if term == "api_error":
                continue
            key, rep = row["task_id"], row["replicate"]
            if (key not in labels or type(rep) is not int or not 0 <= rep < 8
                    or rep in attempts[key] or type(row["success"]) is not bool):
                raise ValueError(f"Unmatched, invalid or duplicate attempt: {key}/{rep}")
            attempts[key][rep] = row["success"]

        main, extended = defaultdict(set), defaultdict(set)
        selected = set()
        for bucket, filename in ((main, "sft_swift.jsonl"), (extended, "sft_swift_extended.jsonl")):
            for row in rows(source.parent / "sft_export_k8" / filename):
                md = row["metadata"]
                key, rep = md["task_id"], md["rep"]
                if not attempts.get(key, {}).get(rep) or (key, rep) in selected:
                    raise ValueError(f"Unverified or duplicate export: {key}/{rep}")
                selected.add((key, rep))
                bucket[key].add(rep)

        for key, (level, probe) in labels.items():
            results = attempts[key]
            wins = sum(results.values())
            counts = Counter(
                input_tasks=1, missing_probe=int(probe in (None, "missing")),
                attempts=len(results), successes=wins, solved=int(wins > 0),
                covered=int(bool(main[key])), rows=len(main[key]), extended_rows=len(extended[key]),
                extended_only=int(not main[key] and bool(extended[key])),
                solved_unexported=int(wins > 0 and not main[key] and not extended[key]),
                perfect_tasks=int(wins == 8), perfect_rows=len(main[key]) if wins == 8 else 0,
            )
            if len(results) == 8:
                counts["complete"] = 1
                for k in (1, 2, 4, 6, 8):
                    counts[f"solved_by_{k}"] = int(any(results[i] for i in range(k)))
                # Already exported IDs give a conservative replay, not an online top-K policy.
                counts["first_two_wins"] = int(results[0] and results[1])
                counts["first_two_exported"] = int({0, 1} <= main[key])
                counts["early_win_but_late_export"] = int(
                    results[0] and results[1] and bool(main[key]) and min(main[key]) >= 2)
            for group in ("total", level, source.parent.name):
                totals[group].update(counts)
    return {"raw_termination_counts": terms, "coverage": totals}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path, nargs="+")
    print(json.dumps(audit(parser.parse_args().inputs), indent=2, sort_keys=True))

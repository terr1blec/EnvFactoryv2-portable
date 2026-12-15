"""Compare fixed teacher credit receipts; paired worker timeouts are censored, not wins."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import statistics

from scripts.sft.plan_teacher import write
from scripts.sft.prepare_curriculum import index
from src.rewards.grade_runtime import GRADE_TIMEOUT
from src.utils.hashing import sha256_json


def select(reference, probes):
    """Freeze the training diagnostic and a separate, intentionally slow stress set."""
    if not probes or not probes.keys() <= reference.keys():
        raise ValueError("Missing or unknown training probes")
    result = []
    for k, r in sorted(reference.items()):
        if k not in probes and r.get("step_seconds", 0) < GRADE_TIMEOUT:
            continue
        if (r.get("step_status") != "ok" or r["status"] != "verified" or
                k in probes and any(probes[k][field] != r[field] for field in ("input_sha256", "actions_sha256"))):
            raise ValueError(f"Invalid timing anchor: {k}")
        result.append(dict(task_id=k[0], rep=k[1], input_sha256=r["input_sha256"],
                           actions_sha256=r["actions_sha256"], split="probe" if k in probes else "stress"))
    return result


def _stats(times):
    if not times:
        return {}
    if any(t < 0 or not math.isfinite(t) for t in times):
        raise ValueError("Bad worker timing")
    samples = sorted(times)
    return dict(count=len(samples), total=round(sum(samples), 5), p50=statistics.median(samples),
                p95=samples[math.ceil(len(samples) * .95) - 1], p99=samples[math.ceil(len(samples) * .99) - 1],
                maximum=max(samples), over_budget=sum(t >= GRADE_TIMEOUT for t in samples))


def _fixed(row):
    # Reconstructing an identical tool menu can require different enum-order
    # paths across interpreters. Compare the actual menu and all score fields.
    return {k: v for k, v in row.items()
            if k not in ("menu_status", "step_seconds", "prefix_control", "isolated_worker")}


def audit(reference, runs, selection=None):
    expected = reference if selection is None else selection
    if not runs or runs.keys() != expected.keys() or not runs.keys() <= reference.keys():
        raise ValueError("Incomplete, mixed or extra timing receipts")
    if selection is not None:
        for key, chosen in selection.items():
            if (chosen["split"] not in {"probe", "stress"}
                    or any(chosen[f] != reference[key][f] for f in ("input_sha256", "actions_sha256"))):
                raise ValueError(f"Unknown selection or changed action: {key}")
    result = {}
    for split in (("probe", "stress") if selection is not None else ("archive",)):
        keys = sorted(k for k in runs if selection is None or selection[k]["split"] == split)
        records = [runs[k] for k in keys]
        if not records:
            continue
        for k in keys:
            item = runs[k]
            if item.get("isolated_worker", False) != (selection is not None):
                raise ValueError("Cannot mix isolated and local receipts")
            if sha256_json(_fixed(item), strict=True) != sha256_json(_fixed(reference[k]), strict=True):
                raise ValueError(f"Changed replay or lost signal: {k}")
        out = result[split] = dict(tasks=len({k[0] for k in keys}), attempts=len(keys),
                                  scored=Counter(r.get("step_status", r["status"]) for r in records),
                                  fast_seconds=_stats([r["step_seconds"] for r in records if "step_seconds" in r]))
        if selection is None:
            out["archived_seconds"] = _stats([reference[k]["step_seconds"] for k in keys if "step_seconds" in reference[k]])
            continue
        timed = []
        for row in records:
            ctl = row["prefix_control"]
            if ctl["status"] == "timeout" and ctl["equal"] is None:
                continue
            if ctl["equal"] is not True or ctl["status"] != row["step_status"] or ctl["status"] != "ok":
                raise ValueError("Paired result mismatch")
            timed.append((ctl["seconds"], row["step_seconds"]))
        out.update(control_timeouts=len(keys) - len(timed), fast_first=sum(r["prefix_control"]["fast_first"] for r in records),
                   paired_equal=len(timed), paired_faster=sum(a > b for a, b in timed),
                   paired_control_seconds=_stats([a for a, _ in timed]), paired_fast_seconds=_stats([b for _, b in timed]))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--select", type=Path, help="Probe pairs to augment with all archived slow attempts")
    action.add_argument("--runs", type=Path, nargs="+")
    parser.add_argument("--selection", type=Path, help="The exact --select output for --worker --compare-prefix")
    args = parser.parse_args()
    ref = index(args.reference)
    if args.select:
        picked = select(ref, index([args.select]))
        write(args.out, picked)
        print(Counter(r["split"] for r in picked))
    else:
        report = audit(ref, index(args.runs), index([args.selection]) if args.selection else None)
        with args.out.open("x") as f:
            json.dump(report, f, indent=2, sort_keys=True, allow_nan=False)
        print(json.dumps(report, sort_keys=True))

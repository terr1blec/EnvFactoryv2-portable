"""Summarize bounded Swift step profiles, rejecting missing or disagreeing SP replicas."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import statistics

from scripts.analysis.sft_coverage import rows
from src.utils.hashing import sha256_json


def summarize(records):
    by_step = defaultdict(dict)
    run = None
    for item in records:
        info = {key: item[key] for key in ("world", "sp", "warmup", "steps", "capture")}
        info.update(align=item.get("align", False), protocol=item.get("protocol"),
                    layout=item.get("layout"), updates=item.get("updates"), expected=item.get("expected"))
        run = run or info
        rank, step = item["rank"], item["step"]
        if run != info or rank in by_step[step] or not 0 <= item["fetch"] <= item["wall"] < math.inf:
            raise ValueError("Duplicate profile rank or inconsistent settings or clock")
        if not item["batches"] or any(not 0 <= weight <= n <= length or length <= 0
                                      for length, n, weight in item["batches"]):
            raise ValueError("Invalid label counts")
        by_step[step][rank] = item
    if (not run or run["sp"] < 1 or run["world"] % run["sp"] or not 0 <= run["warmup"] < run["steps"]
            or by_step.keys() != set(range(1, run["steps"] + 1))):
        raise ValueError("Incomplete profile or invalid SP size")
    world, sp = run["world"], run["sp"]
    topology = run["layout"] == "topology"
    if topology and (world != 4 or sp not in (2, 4) or (run["align"] and sp != 2)
                     or run["capture"] or not run["expected"] or not run["protocol"]):
        raise ValueError("Invalid SP topology profile")
    observed = []
    rank_seconds = Counter()
    fetch, walls, sizes, signatures, lanes = [], [], [], [], []
    synchronized_tokens = 0
    tokens = labels = effective = peak = 0
    for step, ranks in sorted(by_step.items()):
        if ranks.keys() != set(range(world)):
            raise ValueError("Missing rank")
        duplicates = Counter(r["dp"] for r in ranks.values())
        if duplicates != Counter({dp: sp for dp in range(world // sp)}):
            raise ValueError("Unexpected SP replication")
        counts, original = {}, {}
        for rank, r in ranks.items():
            if counts.setdefault(r["dp"], r["batches"]) != r["batches"]:
                raise ValueError("SP replicas disagree on pre-split labels")
            lengths = [b[0] for b in r["batches"]]
            prior = r.get("original", lengths)
            if (original.setdefault(r["dp"], prior) != prior or (run["align"] and "original" not in r)
                    or (sorted(prior, reverse=True) if run["align"] else prior) != lengths):
                raise ValueError("Inconsistent prefetch or rank-local microbatch order")
            if step > run["warmup"]:
                rank_seconds[rank] += r["wall"]
                peak = max(peak, r["peak_bytes"])
        lanes.append([(original[dp], sorted(counts[dp])) for dp in sorted(counts)])
        if run["layout"]:
            # Swift SP runs outside Accelerate's parallelism_config. HF gathers
            # every replica and Swift's GatherLoss.backward multiplies by SP.
            expected = sp * sum(n for lane in counts.values() for _, n, _ in lane)
            if (not run["updates"] or not expected
                    or any(r.get("denominator") != expected for r in ranks.values())):
                raise ValueError("Global label denominator drift")
        if topology:
            if (any(len(group) != 8 * sp for group in counts.values())
                    or any(n != weight for group in counts.values() for _, n, weight in group)):
                raise ValueError("Unexpected global batch or loss weights")
            # Interleave the pre-alignment lanes in sampler order. A shuffle
            # inside one update can change the timing even at identical totals.
            raw = [original[dp] for dp in sorted(original)]
            observed.append(([length for wave in zip(*raw, strict=True) for length in wave],
                             sorted([length, n, float(weight)] for group in counts.values()
                                    for length, n, weight in group)))
        if step <= run["warmup"]:
            continue
        synchronized_tokens += sum(max(b[0] for b in wave) for wave in zip(*counts.values(), strict=True))
        fetch.append(max(r["fetch"] for r in ranks.values()))
        walls.append(max(r["wall"] for r in ranks.values()))
        batches = sorted(b for group in counts.values() for b in group)
        signatures.append(sha256_json(batches))
        sizes.append(len(batches))
        for length, n, weight in batches:
            tokens += length
            labels += n
            effective += weight
    if topology and sha256_json(observed, strict=True) != run["expected"]:
        raise ValueError("Observed SP batches differ from the verified reference")
    seconds = max(rank_seconds.values())
    if seconds <= 0:
        raise ValueError("Invalid duration")
    summary = dict(**run, measured_steps=len(walls), wall_seconds=seconds, peak_bytes=peak,
                   median_step_max_rank=statistics.median(walls), median_fetch_max_rank=statistics.median(fetch),
                   microbatches_per_update=dict(Counter(sizes)), batch_lengths_sha256=sha256_json(signatures),
                   lane_lengths_sha256=sha256_json(lanes), sum_microbatch_max_tokens=synchronized_tokens,
                   tokens=tokens, labels=labels, weighted=effective, label_fraction=labels / tokens)
    if not run["capture"]:
        summary.update(tokens_per_gpu_s=tokens / seconds / world, labels_per_gpu_s=labels / seconds / world,
                       weighted_per_gpu_s=effective / seconds / world)
    return summary


def compare_alignment(control, aligned, *, waves=False):
    if waves:
        treatment = (not aligned["align"] and control["layout"] == "control" and aligned["layout"] == "waves"
                     and control["updates"] and control["updates"] == aligned["updates"])
    else:
        treatment = (aligned["align"] and control["layout"] == aligned["layout"] != "waves"
                     and control["lane_lengths_sha256"] == aligned["lane_lengths_sha256"])
    if (control["align"] or not treatment or not control["protocol"] or control["capture"]
            or control["world"] != 4 or control["sp"] != 2
            or any(control[k] != aligned[k] for k in ("world", "sp", "steps", "warmup", "capture", "protocol",
                                                        "updates", "expected", "batch_lengths_sha256"))):
        raise ValueError("Need the same SP2/DP2 inputs, settings and optimizer batches, changing only alignment")
    return dict(control=control, aligned=aligned, **changes(control, aligned))


def compare_topology(control, treatment):
    if (control["world"] != 4 or (control["sp"], treatment["sp"]) != (4, 2)
            or control["layout"] != "topology" or control["align"] or control["capture"]
            or not all(control[k] for k in ("protocol", "expected", "updates"))
            or any(control[k] != treatment[k] for k in ("world", "steps", "warmup", "align", "capture",
                                                        "layout", "protocol", "updates", "expected",
                                                        "batch_lengths_sha256"))):
        raise ValueError("Need matched, unaligned SP4 and SP2 profiles")
    return dict(control=control, sp2=treatment, **changes(control, treatment))


def changes(control, treatment):
    return dict(wall_reduction=1 - treatment["wall_seconds"] / control["wall_seconds"],
                throughput_ratio=control["wall_seconds"] / treatment["wall_seconds"],
                peak_byte_change=treatment["peak_bytes"] - control["peak_bytes"])


def from_folder(path):
    return summarize(r for p in path.glob("rank-*.jsonl") for r in rows(p))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="envfactory_profile folder in a single Swift output")
    controls = parser.add_mutually_exclusive_group()
    controls.add_argument("--control", type=Path, help="For PROFILE_ALIGN=1, compare against an unaligned profile")
    controls.add_argument("--wave-control", type=Path, help="For paired waves, compare against original updates")
    controls.add_argument("--sp-control", type=Path, help="For unaligned SP2, compare against verified SP4")
    args = parser.parse_args()
    result = from_folder(args.directory)
    if args.control:
        result = compare_alignment(from_folder(args.control), result)
    if args.wave_control:
        result = compare_alignment(from_folder(args.wave_control), result, waves=True)
    if args.sp_control:
        result = compare_topology(from_folder(args.sp_control), result)
    print(json.dumps(result, indent=2))

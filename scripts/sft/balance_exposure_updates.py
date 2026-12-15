"""Reposition existing matched pairs using a measured 4B SP2/DP2 Swift order.

Only a common permutation of the two files is allowed. No new replacement,
mask, token, or example. Purely a design check, not a gradient equivalence test.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import shutil

import numpy as np
from scipy.optimize import linear_sum_assignment

from scripts.analysis.sft_coverage import rows
from scripts.sft.audit_swift_schedule import update_fingerprint
from scripts.sft.pair_exposure import BUDGETS
from scripts.sft.plan_teacher import write
from scripts.sft.prepare_curriculum import identity, index
from scripts.sft.verify_curriculum_views import digest
from src.utils.hashing import sha256_json

ARMS = ("paired_equal", "paired_saturated")


def batches_of(receipt, summary):
    record = dict(receipt)
    signature, sources = record.pop("order_sha256"), record.pop("sources")
    if (signature != sha256_json(record, strict=True) or record["seed"] != summary["seed"]
            or (record["sp"], record["dp"], record["accum"], record["dataset_num_proc"]) != (2, 2, 16, 16)
            or any(sources[arm] != summary["sha256"][arm + ".jsonl"]
                   or record["rows"] != summary["arms"][arm]["rows"] for arm in ARMS)):
        raise ValueError("Source, sampler or protocol mismatch")
    a, b = record["order"]
    if (len(a) != len(b) or record["rows"] % 4 or sorted(a + b) != list(range(record["rows"]))
            or any(type(i) is not int for i in a + b)):
        raise ValueError("Sampler is not a full permutation")
    return [a[i:i + 16] + b[i:i + 16] for i in range(0, len(a), 16)]


def group_changes(pairs, delta, steps, rng):
    """Coordinate descent: rematch one slot in every update by linear assignment."""
    changed = [i for i, (left, right) in enumerate(pairs) if identity(left) != identity(right)]
    if steps < 2 or len(changed) < 2 * steps:
        raise ValueError("Not enough repeats to balance changes across updates")
    width = math.ceil(len(changed) / steps) + 1
    blank = len(pairs)
    grid = np.full((steps, width), blank)
    # No collision in either arm, including when moving an empty slot.
    ids = {t: i for i, t in enumerate(sorted({x["task_id"] for pair in pairs for x in pair}))}
    arm_ids = [np.array([ids[p[side]["task_id"]] for p in pairs] + [-1]) for side in range(2)]
    d = np.vstack([delta, np.zeros(len(BUDGETS))])

    def loss(v):
        # Penalize large residuals more strongly than a sum of squares.
        return np.sum((v / .01) ** 2 + .1 * (v / .01) ** 4, axis=-1)

    for i in sorted(changed, key=lambda j: -loss(d[j])):
        sizes = (grid != blank).sum(axis=1)
        occupied = (sizes == width) | np.logical_or.reduce([(v[grid] == v[i]).any(1) for v in arm_ids])
        if occupied.all():
            raise ValueError("Cannot assign repeats to distinct updates")
        minimum = sizes[~occupied].min()
        if minimum < 2:
            occupied |= sizes > minimum
        prev = d[grid].sum(axis=1)
        increase = loss(prev + d[i]) - loss(prev) + .1 * sizes + rng.random(steps) * .03
        j = int(np.argmin(np.where(occupied, np.inf, increase)))
        grid[j, sizes[j]] = i

    for _ in range(200):
        where = np.arange(steps), rng.integers(width, size=steps)
        picked = grid[where]
        grid[where] = blank
        sizes = (grid != blank).sum(axis=1)[:, None] + (picked != blank)[None, :]
        cost = loss(d[grid].sum(axis=1)[:, None, :] + d[picked][None, :, :])
        cost += .13 * (sizes - len(changed) / steps) ** 2
        dup = np.logical_or.reduce([(v[grid][:, None, :] == v[picked][None, :, None]).any(2) for v in arm_ids])
        cost[(dup & (picked != blank)[None, :]) | (sizes < 2)] = np.inf
        _, assignment = linear_sum_assignment(cost + rng.random(cost.shape) * 1e-5)
        grid[where] = picked[assignment]
    return [[int(i) for i in group if i != blank] for group in grid]


def metrics(pairs, budgets, groups):
    totals = np.stack([budgets[g].sum(axis=0) for g in groups])
    discrepancy = abs(totals[:, 1] - totals[:, 0]) / np.maximum(1, totals[:, 0])
    duplicate = {arm: sum(len(group) - len({pairs[i][side]["task_id"] for i in group}) for group in groups)
                 for side, arm in enumerate(ARMS)}
    changes = [sum(identity(pairs[i][0]) != identity(pairs[i][1]) for i in g) for g in groups]
    # Sensitivity to the intended 5% warmup and cosine schedule. Not a
    # gradient or an estimate of loss after a model update.
    steps, warm = len(groups), math.ceil(.05 * len(groups))
    lr = np.array([i / warm if i < warm else .5 * (1 + math.cos(math.pi * (i - warm) / (steps - warm)))
                   for i in range(steps)])
    weighted = (totals * lr[:, None, None]).sum(axis=0)
    relative = abs(weighted[1] - weighted[0]) / np.maximum(weighted[0], 1)
    return dict(repeated_tasks=duplicate, changed_per_step=changes,
                cosine_weighted_relative=dict(zip(BUDGETS, relative.tolist())),
                max_relative=dict(zip(BUDGETS, discrepancy.max(axis=0).tolist())),
                p95_relative=dict(zip(BUDGETS, np.quantile(discrepancy, .95, axis=0).tolist())))


def reposition(pairs, batches, seed):
    budgets = np.asarray([[[r[k] for k in BUDGETS] for r in pair] for pair in pairs])
    before = metrics(pairs, budgets, batches)
    # A single discrete null can dwarf the continuous token errors in the
    # placement objective. Retry with common rows covering null imbalances.
    # The acceptance tests are independent of the search weights.
    for null_weight in (1., .5, .25, .125, .0625):
        permutation, groups = _place(pairs, batches, seed, budgets, null_weight)
        after = metrics(pairs, budgets, groups)
        if sorted(permutation) != list(range(len(pairs))) or any(after["repeated_tasks"].values()):
            raise ValueError("Invalid common permutation or duplicate tasks")
        if (max(after["max_relative"][k] for k in BUDGETS if k != "required_nulls") <= .02
                and after["max_relative"]["required_nulls"] <= before["max_relative"]["required_nulls"]):
            stats = dict(before=before, after=after)
            if null_weight != 1:
                stats["placement_null_weight"] = null_weight
            return permutation, stats
    raise ValueError("Per-update calipers failed; leaving the original pair intact")


def _place(pairs, batches, seed, budgets, null_weight):
    rng = np.random.default_rng(seed)
    scale = np.maximum(budgets[:, 0].sum(axis=0) / len(batches), 1)
    delta = (budgets[:, 1] - budgets[:, 0]) / scale
    column = BUDGETS.index("required_nulls")
    delta[:, column] *= null_weight
    # Leave the zero-LR opening and the possibly partial final step identical.
    groups = [[]] + group_changes(pairs, delta, len(batches) - 2, rng) + [[]]
    by_task = defaultdict(list)
    common = [i for i, (left, right) in enumerate(pairs) if identity(left) == identity(right)]
    for i in rng.permutation(common):
        by_task[pairs[i][0]["task_id"]].append(int(i))
    taken = [{p["task_id"] for i in g for p in pairs[i]} for g in groups]
    reserved = set.union(*taken)
    free = np.array([len(b) - len(g) for b, g in zip(batches, groups, strict=True)])
    nulls = budgets[:, :, column]
    counts = np.asarray([nulls[g].sum(axis=0) for g in groups])
    # In retry passes, prioritize adding enough shared nulls to bring a
    # count gap below 5% (a placement target, not a new acceptance bound).
    needed = 20 * abs(counts[:, 0] - counts[:, 1]) - counts[:, 0]
    for task in sorted(by_task, key=lambda t: (t not in reserved, -len(by_task[t]))):
        slots = by_task[task]
        eligible = np.array([task not in block for block in taken]) & (free > 0)
        if eligible.sum() < len(slots):
            raise ValueError("Cannot place common tasks without repeating one in an update")
        priority = free - rng.random(len(groups))
        if null_weight != 1 and nulls[slots, 0].any():
            priority += np.maximum(0, needed)
            slots.sort(key=lambda i: -nulls[i, 0])
        order = np.argsort(np.where(eligible, -priority, np.inf))
        for j, i in zip(order[:len(slots)], slots, strict=True):
            groups[j].append(i)
            free[j] -= 1
            needed[j] -= nulls[i, 0]
    permutation = [None] * len(pairs)
    for batch, group in zip(batches, groups, strict=True):
        rng.shuffle(group)
        for position, i in zip(batch, group, strict=True):
            permutation[position] = i
    return permutation, groups


def pair_waves(pairs, batches, seed):
    """Optional profile only. Minimize length skew across DP, not across updates.

    Adjacent sorted lengths minimize the sum of maxima for a single arm.
    Use the same order for both arms by sorting their mean. Shuffle wave
    order and orientation to avoid a monotone curriculum or a long lane.
    """
    rng = np.random.default_rng(seed)
    lengths = np.array([[r["tokens"] for r in pair] for pair in pairs], dtype=np.int64)
    if lengths.shape != (len(pairs), 2) or not np.all((lengths > 0) & (lengths <= 65536)):
        raise ValueError("Need native lengths for both arms")
    permutation = [None] * len(pairs)
    peaks = defaultdict(list)
    for batch in batches:
        if not 2 <= len(batch) <= 32 or len(batch) % 2:
            raise ValueError("Uneven DP2 optimizer update")
        raw = lengths[batch]
        waves = np.asarray(batch)[np.argsort(raw.sum(axis=1), kind="stable")].reshape(-1, 2)
        rng.shuffle(waves)
        for wave in waves:
            if rng.integers(2):
                wave[:] = wave[::-1]
        new = waves.T.flatten().tolist()
        if sorted(batch) != sorted(new):
            raise ValueError("Changed update")
        for pos, slot in zip(batch, new, strict=True):
            permutation[pos] = slot
        peaks["control"].append(raw.reshape(2, -1, 2).max(axis=0))
        peaks["lane_sort"].append(np.sort(raw.reshape(2, -1, 2), axis=1).max(axis=0))
        peaks["joint"].append(lengths[waves].max(axis=1))
        peaks["independent_lower_bound"].append(np.sort(raw, axis=0)[1::2])
    if sorted(permutation) != list(range(len(pairs))):
        raise ValueError("Incomplete optimizer order")
    stats = {}
    for kind, steps in peaks.items():
        values = np.concatenate(steps)
        stats[kind] = dict(max_tokens=values.sum(axis=0).tolist(),
                           max_squared=np.square(values).sum(axis=0).tolist())
    if any(x > y for k, v in stats["joint"].items() for x, y in zip(v, stats["control"][k])):
        raise ValueError("Pairing increased predicted work")
    return permutation, stats


def prepare(parent, pool, schedule, destination, *, waves=False):
    summary = json.loads((parent / "summary.json").read_text())
    receipt = json.loads(schedule.read_text())
    if (destination.exists() or ("update_schedule" in summary) != waves or "wave_schedule" in summary
            or "review" not in summary
            or summary["epochs"] != 1 or summary["world_size"] != 4
            or summary["pool_sha256"] != digest(pool / "pool.jsonl")):
        raise ValueError("Need the correct reviewed parent and a fresh destination")
    has_sources = "source_only" in summary["review"].get("supervision", {})
    files = ["positions.jsonl", "paired_equal.jsonl", "paired_saturated.jsonl"]
    if has_sources:
        files.append("source_holds.jsonl")
    for name in files:
        if digest(parent / name) != summary["sha256"][name]:
            raise ValueError("Parent exposure file changed")
    batches = batches_of(receipt, summary)
    manifest = index([pool / "admitted.jsonl"])
    if digest(pool / "admitted.jsonl") != json.loads((pool / "summary.json").read_text())["sha256"]["admitted.jsonl"]:
        raise ValueError("Changed label counts")
    positions = list(rows(parent / "positions.jsonl"))
    pairs = [(manifest[tuple(p["equal"])], manifest[tuple(p["saturated"])]) for p in positions]
    if waves and summary["update_schedule"]["order_sha256"] != receipt["order_sha256"]:
        raise ValueError("Sampler order changed since update placement")
    permutation, stats = (pair_waves if waves else reposition)(pairs, batches, summary["seed"])
    out = destination.with_name(destination.name + ".incomplete")
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    for side, arm in enumerate(ARMS):
        with (parent / f"{arm}.jsonl").open("rb") as f, (out / f"{arm}.jsonl").open("xb") as target:
            offsets = []
            for pair in pairs:
                offsets.append(f.tell())
                row = json.loads(f.readline())
                if (identity(row["metadata"]) != identity(pair[side])
                        or sha256_json(row, strict=True) != pair[side]["row_sha256"]):
                    raise ValueError("Position and manifest mismatch")
            if f.readline():
                raise ValueError("Incomplete position manifest")
            for i in permutation:
                f.seek(offsets[i])
                target.write(f.readline())
    write(out / "positions.jsonl", (positions[i] for i in permutation))
    if has_sources:
        shutil.copyfile(parent / "source_holds.jsonl", out / "source_holds.jsonl")
    if waves:
        updates = {}
        for arm in ARMS:
            name = arm + ".jsonl"
            updates[arm] = update_fingerprint(parent / name, receipt["order"])
            if updates[arm] != update_fingerprint(out / name, receipt["order"]):
                raise ValueError("Optimizer membership changed")
        summary["wave_schedule"] = dict(estimated_work=stats, updates=updates,
                                        parent_sha256=digest(parent / "summary.json"))
    else:
        summary["update_schedule"] = dict(**stats, parent_sha256=digest(parent / "summary.json"),
                                          order_sha256=receipt["order_sha256"], seed=summary["seed"], sp=2, dp=2)
    summary["sha256"] = {p.name: digest(p) for p in sorted(out.glob("*.jsonl"))}
    (out / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
    out.rename(destination)
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("parent", "pool", "schedule", "out"):
        parser.add_argument("--" + k, required=True, type=Path)
    parser.add_argument("--pair-waves", action="store_true", help="Profile only; input must be update-balanced")
    args = parser.parse_args()
    print(prepare(args.parent, args.pool, args.schedule, args.out, waves=args.pair_waves))

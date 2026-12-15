"""Match task-equal vs saturated-repeat schedules on identical admitted trajectories.

Only repeat positions can change. This is a controlled stress test of repetition,
not an attempt to re-create a legacy teacher mix. No training or model calls.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from scripts.analysis.audit_delivery_gaps import disputed_tasks
from scripts.sft.plan_teacher import index_catalog, write
from scripts.sft.prepare_curriculum import identity, index, rotation, summarize
from scripts.sft.verify_curriculum_views import digest
from src.utils.hashing import sha256_json

BUDGETS = ("labels", "tokens", "call", "think", "final", "required_nulls")
ROUNDS = 4
TOLERANCE = .001


def stratum(r):
    return r["difficulty"], r["clean"], bool(r["required_nulls"])


def match(source, targets, treatment):
    """Use one-to-one assignment, with shadow prices for aggregate token budgets."""
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    def counts(records):
        return np.array([[r[k] for k in BUDGETS] for r in records], dtype=float)

    if not source or len(targets) < len(source):
        raise ValueError("Insufficient distinct saturated repeats")
    wanted = counts(source)
    candidates = counts(targets)
    total = counts(treatment).sum(axis=0)
    delta = (candidates[None] - wanted[:, None]) / np.maximum(wanted.std(axis=0), 1)
    weights = np.array([1., 2., 1., 1., 1., 2.])
    distance = (delta ** 2 * weights).sum(axis=-1)
    codes = {s: i for i, s in enumerate(sorted(set(map(stratum, targets))))}
    mask = np.not_equal.outer([codes[stratum(r)] for r in source], [codes[stratum(r)] for r in targets])
    distance[mask] = np.inf
    prices = np.zeros(len(BUDGETS))
    best_gap, closest = np.inf, None
    # Sparse exact-null strata can need more price updates than the token
    # budgets. Take the first feasible assignment; never enlarge a caliper.
    for attempt in range(150):
        indices, selection = linear_sum_assignment(distance + (delta * prices).sum(axis=-1))
        relative = (candidates[selection] - wanted).sum(axis=0) / np.maximum(total, 1)
        gap = max(abs(relative))
        if gap <= TOLERANCE:
            return [targets[i] for i in selection]
        if gap < best_gap:
            best_gap, closest = gap, selection
        prices += delta[indices, selection].mean(axis=0) * weights * 3 / (1 + attempt / 10)
    # Discrete counts can stall between two assignments. Try replacing one
    # position with an unused same-stratum candidate, under the same bounds.
    difference = (candidates[closest] - wanted).sum(axis=0)
    feasible = ~mask
    feasible[:, closest] = False
    for col, limit in enumerate(TOLERANCE * np.maximum(total, 1)):
        feasible &= abs(difference[col] + candidates[None, :, col] - candidates[closest, None, col]) <= limit
    if feasible.any():
        cost = distance - distance[np.arange(len(source)), closest, None]
        i, j = np.unravel_index(np.argmin(np.where(feasible, cost, np.inf)), cost.shape)
        closest[i] = j
        return [targets[k] for k in closest]
    raise ValueError("Cannot match all six budgets; do not silently relax the calipers")


def schedules(records, seed):
    grouped = defaultdict(list)
    for r in records:
        grouped[r["task_id"]].append(r)
    bank = {k: rotation(v, seed) for k, v in grouped.items()}
    # Four real exposures per task is divisible by 4. Swift's training SP
    # sampler drops the tail before shuffling when size % world_size != 0.
    common, repeats = [], []
    for group in bank.values():
        if len({r["teacher_8_of_8"] for r in group}) != 1:
            raise ValueError("Inconsistent teacher stratum")
        common.extend(group[:ROUNDS])
        repeats.extend(group[i % len(group)] for i in range(len(group), ROUNDS))
    targets = [r for r in common if r["teacher_8_of_8"] and len(bank[r["task_id"]]) >= ROUNDS]
    # Unsupported strata stay in the same positions in both arms.
    slots = Counter(map(stratum, targets))
    positions = []
    for i, r in enumerate(repeats):
        if not r["teacher_8_of_8"] and slots[stratum(r)]:
            positions.append(len(common) + i)
            slots[stratum(r)] -= 1
    treatment = common + repeats
    control = treatment.copy()
    replacements = match([treatment[i] for i in positions], targets, treatment)
    for i, r in zip(positions, replacements, strict=True):
        control[i] = r
    if ({identity(r) for r in control} != {identity(r) for r in treatment}
            or set(Counter(r["task_id"] for r in treatment).values()) != {ROUNDS}):
        raise ValueError("Changed support or task counts")
    order = sorted(range(len(treatment)), key=lambda i: sha256_json([seed, i]))
    return {name: [records[i] for i in order] for name, records in
            (("paired_equal", treatment), ("paired_saturated", control))}


def review_holds(receipts, path):
    """A review can only remove a whole task, tied to every replay of that grader."""
    holds = index_catalog([path])
    if not holds or holds.keys() - {t for t, _ in receipts}:
        raise ValueError("Empty or unknown review hold")
    for (tid, _), row in receipts.items():
        if tid not in holds:
            continue
        hold = holds[tid]
        if (not isinstance(hold.get("reason"), str) or not hold["reason"].strip()
                or any(not row.get(k) or hold.get(k) != row[k]
                       for k in ("input_sha256", "grade_fcn_sha256"))):
            raise ValueError("Missing reason or stale review hold")
    return set(holds)


def prepare(directory, destination, *, delivery=None, replay=None, hold=None, supervision=None,
            require_sources=False):
    summary = json.loads((directory / "summary.json").read_text())
    for name in ("admitted.jsonl", "pool.jsonl"):
        if not summary["double_replay"] or digest(directory / name) != summary["sha256"][name]:
            raise ValueError("Need unchanged double-replay pool")
    records = index([directory / "admitted.jsonl"])
    if (delivery is None) != (replay is None) or ((hold is not None or supervision is not None) and replay is None):
        raise ValueError("Supply both delivery diagnostics and replay receipts")
    if require_sources and not supervision:
        raise ValueError("Source checks require a complete supervision audit")
    blocked = set()
    if delivery is not None:
        receipts = index([replay])
        blocked = disputed_tasks(receipts, delivery)
        disputes = len(blocked)
        if hold is not None:
            held = review_holds(receipts, hold)
            blocked.update(held)
        for key, row in records.items():
            receipt = receipts[key]
            if (receipt["status"] != "verified" or not receipt["success"] or receipt["term"] != "completed"
                    or any(receipt[k] != row[k] for k in ("input_sha256", "state_sha256", "actions_sha256"))):
                raise ValueError("Exposure pool no longer matches replay")
    selected = {k: row for k, row in records.items() if k[0] not in blocked}
    if supervision is not None:
        from scripts.analysis.audit_supervised_path import approved_keys

        source_holds = {} if require_sources else None
        eligible = approved_keys(directory, receipts, supervision, source_holds=source_holds)
        if require_sources:
            source_only = selected.keys() & eligible & source_holds.keys()
            eligible.difference_update(source_only)
        removed = selected.keys() - eligible
        lost_tasks = sorted({t for t, _ in removed} - {t for t, _ in eligible})
        selected = {k: row for k, row in selected.items() if k in eligible}
    arms = schedules(selected.values(), summary["seed"])
    if destination.exists():
        raise FileExistsError(destination)
    out = destination.with_name(destination.name + ".incomplete")
    out.mkdir(parents=True, exist_ok=False)
    stats = {}
    with (directory / "pool.jsonl").open("rb") as pool:
        offsets = {}
        while True:
            position = pool.tell()
            line = pool.readline()
            if not line:
                break
            row = json.loads(line)
            key = identity(row["metadata"])
            if key in offsets or sha256_json(row, strict=True) != records[key]["row_sha256"]:
                raise ValueError("Pool content or manifest changed")
            offsets[key] = position
        if offsets.keys() != records.keys():
            raise ValueError("Incomplete source")
        for name, plan in arms.items():
            with (out / f"{name}.jsonl").open("xb") as f:
                for r in plan:
                    pool.seek(offsets[identity(r)])
                    f.write(pool.readline())
            stats[name] = dict(**summarize(plan), distinct=len(set(map(identity, plan))),
                               difficulty=Counter(r["difficulty"] for r in plan),
                               saturated_labels=sum(r["labels"] for r in plan if r["teacher_8_of_8"]))
    left, right = arms.values()
    write(out / "positions.jsonl", ({"equal": identity(a), "saturated": identity(b)}
                                    for a, b in zip(left, right, strict=True)))
    result = dict(arms=stats, world_size=4, epochs=1, seed=summary["seed"],
                  pool_sha256=summary["sha256"]["pool.jsonl"],
                  changed_positions=sum(identity(a) != identity(b) for a, b in zip(left, right, strict=True)),
                  sha256={p.name: digest(p) for p in sorted(out.glob("*.jsonl"))})
    if delivery is not None:
        result["review"] = dict(replay_sha256=digest(replay), delivery_sha256=digest(delivery),
                                disputed_tasks=disputes, excluded_tasks=sorted(blocked & {t for t, _ in records}),
                                excluded_rows=sum(t in blocked for t, _ in records))
        if hold is not None:
            result["review"].update(hold_sha256=digest(hold), held_tasks=sorted(held))
        if supervision is not None:
            result["review"]["supervision"] = dict(
                sha256=sorted(digest(p) for p in supervision), excluded_rows=len(removed),
                lost_tasks=lost_tasks, eligible_rows=len(selected))
            if require_sources:
                witness = [dict(task_id=k[0], rep=k[1], **source_holds[k]) for k in sorted(source_only)]
                write(out / "source_holds.jsonl", witness)
                result["sha256"]["source_holds.jsonl"] = digest(out / "source_holds.jsonl")
                result["review"]["supervision"]["source_only"] = len(witness)
    (out / "summary.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    out.rename(destination)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pool", type=Path)
    parser.add_argument("--delivery", type=Path, help="Exclude disputed tasks, not just the rejected attempt")
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--hold", type=Path, help="Additional task-wide review holds (input and grader bound JSONL)")
    parser.add_argument("--supervision", type=Path, nargs="+",
                        help="Require identical outcomes from supervised actions and no masked state changes")
    parser.add_argument("--require-sources", action="store_true",
                        help="Also hold ID uses with evidence only in masked observations")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.pool, args.out, delivery=args.delivery, replay=args.replay,
                             hold=args.hold, supervision=args.supervision,
                             require_sources=args.require_sources), indent=2))

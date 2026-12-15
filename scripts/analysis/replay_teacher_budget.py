"""Replay a prefix-only teacher allocation rule on previously collected K=8.

The horizon is matched retrospectively to uniform K=4. No live sampling,
no truncating a paid attempt, and no inference of student mastery.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import heapq
import json
import math
from pathlib import Path
import random

from scripts.sft.plan_teacher import index_catalog, keys
from scripts.sft.prepare_curriculum import index
from src.utils.hashing import sha256_json


def cohort(catalog, heldout, replay, admitted):
    """Only verified, metered, complete slot sets can simulate both arms."""
    reserved = set().union(*(keys(r) for r in heldout))
    groups, exclusions = {}, Counter()
    for task, row in sorted(catalog.items()):
        if reserved & keys(row) or row["status"] != "ready":
            exclusions["reserved_or_unready"] += 1
            continue
        records = [replay.get((task, i)) for i in range(8)]
        if any(not r or r["status"] != "verified" for r in records):
            exclusions["incomplete_or_disputed"] += 1
            continue
        if any(type(r["usage"].get(k)) is not int or r["usage"][k] <= 0 for r in records
               for k in ("prompt_tokens", "completion_tokens")):
            exclusions["unmetered"] += 1
            continue
        group = []
        for i, r in enumerate(records):
            if any(r[k] != row[k] for k in ("input_sha256", "grade_fcn_sha256", "difficulty")):
                raise ValueError("Changed task or grade")
            item = admitted.get((task, i))
            success = r["success"] and r["term"] == "completed"
            if item and (not success or item["action_only"] or not item["strategy"]
                         or any(r[k] != item[k] for k in ("input_sha256", "actions_sha256", "state_sha256"))):
                raise ValueError("Admission does not belong to this attempt")
            # In particular, never read teacher_8_of_8, sibling failures,
            # or any other post-hoc task aggregate in the policy.
            group.append(dict(success=success, progress=r["shaped"] > 0, hard=row["difficulty"] == "hard",
                              strategy=item["strategy"] if item else None,
                              prompt=r["usage"]["prompt_tokens"], completion=r["usage"]["completion_tokens"]))
        groups[task] = group
    if not groups:
        raise ValueError("No complete training groups")
    return groups, exclusions


def priority(seen):
    """Fewer than two paths is a diversity opportunity, not a graduation rule."""
    paths = {r["strategy"] for r in seen if r["strategy"]}
    if paths:
        rank = 2 if len(paths) == 1 else 4
    elif any(r["success"] for r in seen):
        rank = 0  # Succeeded but no usable demonstration yet.
    elif any(r["progress"] for r in seen):
        rank = 1
    else:
        rank = 3  # Still eligible; do not permanently drop zero starts.
    return rank + 2 * (len(seen) >= 4), len(seen)


def summary(prefixes):
    counts = Counter()
    for group in prefixes.values():
        paths = [r["strategy"] for r in group if r["strategy"]]
        counts.update(slots=len(group), completion=sum(r["completion"] for r in group),
                      prompt=sum(r["prompt"] for r in group), rows=len(paths), tasks=bool(paths),
                      hard=bool(paths) and group[0]["hard"], two_paths=len(set(paths)) >= 2,
                      strategies=len(set(paths)), solved=any(r["success"] for r in group))
    return dict(counts)


def _allocate(groups, limits, seed):
    """Stop after the first paid call reaching ANY cap, recording any overrun."""
    seen = {task: group[:2] for task, group in groups.items()}
    cost = summary(seen)
    order = sorted(groups, key=lambda t: sha256_json([seed, t]))
    queue = [(*priority(seen[t]), i) for i, t in enumerate(order)]
    heapq.heapify(queue)
    last = None
    while queue and all(cost[k] < limits[k] for k in ("slots", "prompt", "completion")):
        _, k, i = heapq.heappop(queue)
        task = order[i]
        last = task
        item = groups[task][k]
        seen[task].append(item)
        cost["slots"] += 1
        for metric in ("prompt", "completion"):
            cost[metric] += item[metric]
        if k + 1 < 8:
            heapq.heappush(queue, (*priority(seen[task]), i))
    return seen, last


def allocate(groups, limits, seed):
    return _allocate(groups, limits, seed)[0]


def compare(groups, seed):
    four = {t: g[:4] for t, g in groups.items()}
    control = summary(four)
    trial, last = _allocate(groups, control, seed)
    outcome = summary(trial)
    # A paid call can cross the token cap. Show the strictly in-envelope
    # prefix separately, never refund that final call or choose it by cost.
    prefix = outcome
    if any(outcome[k] > control[k] for k in ("slots", "prompt", "completion")):
        if last is None:
            raise ValueError("Even the mandatory prefix exceeds the budget")
        prefix = summary({**trial, last: trial[last][:-1]})
        if any(prefix[k] > control[k] for k in ("slots", "prompt", "completion")):
            raise ValueError("Invalid budget stopping boundary")
    covered = lambda plan: {t for t, g in plan.items() if any(r["strategy"] for r in g)}
    delta = {k: outcome[k] - v for k, v in control.items()}
    delta.update(new=len(covered(trial) - covered(four)), lost=len(covered(four) - covered(trial)))
    return dict(uniform4=control, priority=outcome, before_overrun=prefix, delta=delta,
                consumed=Counter(len(g) for g in trial.values()))


def report(groups, seed, draws):
    if draws < 1:
        raise ValueError("Need a positive replicate permutation count")
    result = compare(groups, seed)
    result.update(seed=seed, tasks=len(groups), uniform8=summary(groups),
                  uniform2=summary({t: g[:2] for t, g in groups.items()}))
    zero = [g for g in groups.values() if not any(r["progress"] or r["success"] for r in g[:2])]
    result["zero_after_two"] = dict(tasks=len(zero), later_admitted=sum(any(r["strategy"] for r in g) for g in zero))
    rng = random.Random(seed)
    trials = [compare({t: rng.sample(groups[t], 8) for t in sorted(groups)}, seed)["delta"] for _ in range(draws)]
    result["slot_permutations"] = dict(draws=draws, delta_p05_p50_p95={
        k: [sorted(t[k] for t in trials)[math.ceil(q * draws) - 1] for q in (.05, .5, .95)]
        for k in trials[0]})
    return result


def _clusters(tasks, catalog):
    """Resample overlapping menus or world lineages together, including transitive ties."""
    postings = defaultdict(set)
    for tid in tasks:
        for key in keys(catalog[tid]):
            postings[key].add(tid)
    remaining = set(tasks)
    for tid in sorted(tasks):
        if tid not in remaining:
            continue
        cluster, stack = [], [tid]
        while stack:
            current = stack.pop()
            if current in remaining:
                remaining.remove(current)
                cluster.append(current)
                for key in keys(catalog[current]):
                    stack.extend(postings.pop(key, ()))
        yield sorted(cluster)


def forward_check(catalog, heldout, replay, witnesses, seed, draws=2000):
    """Freeze sampling probabilities without requiring the second K4 to exist.

    A missing group is not a zero-reward rollout. Count *observed usable*
    nonflat groups per planned group, then bound the paired delta allowing
    every unavailable outcome to turn out either way in both arms together.
    """
    from scripts.analysis.summarize_credit import group_signal, lagged_ratios, percentile

    if draws < 1:
        raise ValueError("Need positive cluster draws")
    reserved = set().union(*(keys(r) for r in heldout))

    def observe(tid, start):
        slots = [(tid, i) for i in range(start, start + 4)]
        group = [replay.get(key) for key in slots]
        for key, row in zip(slots, group, strict=True):
            if key not in replay:
                continue
            fields = ("input_sha256", "grade_fcn_sha256", "tools_sha256", "difficulty")
            if (not isinstance(row, dict) or (row.get("task_id"), row.get("rep")) != key
                    or type(row.get("rep")) is not int or not row.get("status")
                    or any(row.get(k) != catalog[tid][k] for k in fields)):
                raise ValueError("Changed pilot or follow-up identity")
        if any(k in witnesses or (row is not None and row["status"] != "verified")
               for k, row in zip(slots, group, strict=True)):
            return "dispute", None
        if any(row is None for row in group):
            return "missing", None
        if any(row["term"] != "completed" for row in group):
            return "unfinished", None
        return "complete", group_signal(group)[1]

    pilots, stages = {}, Counter()
    for tid, row in sorted(catalog.items()):
        if row["status"] != "ready" or keys(row) & reserved:
            continue
        status, signal = observe(tid, 0)
        stages[status] += 1
        if status != "dispute":
            pilots[tid] = signal["shaped"] if signal else None
    if not pilots:
        raise ValueError("No eligible pilot tasks")

    def weights(sample):
        tiers = defaultdict(list)
        for tid in sample:
            tiers[catalog[tid]["difficulty"]].append(tid)
        for members in tiers.values():
            _, ratios = lagged_ratios([pilots[tid] for tid in members])
            yield from zip(members, ratios, strict=True)

    allocation = dict(weights(pilots))
    outcome = {tid: observe(tid, 4) for tid in pilots}
    n = len(pilots)
    arm, tilted = Counter(), Counter()
    lower = upper = 0.
    active = {}
    for tid, ratio in allocation.items():
        _, signal = outcome[tid]
        active[tid] = bool(signal and signal["shaped"])
        for key in ("shaped", "supported", "linked"):
            if signal and signal[key]:
                arm[key] += 1
                tilted[key] += ratio
        if not signal:
            lower += min(0., ratio - 1.)
            upper += max(0., ratio - 1.)
    delta = tilted["shaped"] - arm["shaped"]
    clusters = list(_clusters(pilots, catalog))
    rng = random.Random(seed)
    bootstrap = []
    for _ in range(draws):
        sample = [tid for c in rng.choices(clusters, k=len(clusters)) for tid in c]
        bootstrap.append(sum(r - 1 for tid, r in weights(sample) if active[tid]) / len(sample))
    return dict(tasks=n, pilot=stages, followup=Counter(s for s, _ in outcome.values()),
                allocation_sha256=sha256_json(allocation, strict=True),
                pilot_active=sum(bool(p) for p in pilots.values()),
                task_mass_ess=n * n / sum(r * r for r in allocation.values()),
                uniform_usable=arm, priority_expected_usable=tilted, active_delta=delta / n,
                active_delta_missing_bounds=[(delta + lower) / n, (delta + upper) / n],
                cluster_bootstrap=dict(clusters=len(clusters), largest=max(map(len, clusters)),
                                       seed=seed, draws=draws, p025=percentile(bootstrap, .025),
                                       p975=percentile(bootstrap, .975)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("catalog", "heldout", "replays", "admitted"):
        parser.add_argument("--" + name, type=Path, nargs="+", required=True)
    parser.add_argument("--draws", type=int, default=100)
    parser.add_argument("--seed", type=int, default=20261213)
    parser.add_argument("--delivery", type=Path, help="Also show a retrospective sensitivity excluding disputed tasks")
    parser.add_argument("--credit-splits", action="store_true",
                        help="On undisputed full groups only, measure disjoint K4 host support (not learner gain)")
    parser.add_argument("--forward-check", action="store_true",
                        help="Also freeze pilot-only weights before censoring, with menu/lineage cluster resampling")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if (args.credit_splits or args.forward_check) and not args.delivery:
        parser.error("--credit-splits and --forward-check require --delivery")
    replay = index(args.replays)
    catalog, heldout = index_catalog(args.catalog), index_catalog(args.heldout).values()
    data, excluded = cohort(catalog, heldout, replay, index(args.admitted))
    result = dict(report(data, args.seed, args.draws), exclusions=excluded)
    if args.delivery:
        from scripts.analysis.audit_delivery_gaps import disputed_tasks
        disputed = disputed_tasks(replay, args.delivery)
        clean = {tid: g for tid, g in data.items() if tid not in disputed}
        # This filter needs future evidence. It must never enter priority().
        result["without_disputes"] = report(clean, args.seed, args.draws) if clean else None
        if args.credit_splits:
            from scripts.analysis.summarize_credit import group_opportunity
            result["credit_splits"] = group_opportunity(clean, replay)
        if args.forward_check:
            witnesses = {k for k, gap in index([args.delivery]).items() if gap["scope_witness"]}
            result["forward_check"] = forward_check(catalog, heldout, replay, witnesses, args.seed)
    with args.out.open("x") as stream:
        json.dump(result, stream, allow_nan=False, indent=2, sort_keys=True)
    print(result["delta"], result["slot_permutations"]["delta_p05_p50_p95"]["tasks"])

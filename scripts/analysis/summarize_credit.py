"""Teacher replay sensitivity analysis, not an on-policy learning curve."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from itertools import combinations
import json
import math
from pathlib import Path
import statistics

from scripts.sft.plan_teacher import write
from scripts.sft.prepare_curriculum import index
from src.rollout.slime.step_feedback import MAX_RELATIVE_L1, evidence_tilt


def percentile(values, p):
    return sorted(values)[math.ceil(p * len(values)) - 1] if values else None


def group_signal(group):
    """Host support only, before student token alignment, local losses or filtering."""
    scores = [[r[key] + .3 * r["success"] for r in group] for key in ("coarse", "shaped")]
    means = [statistics.fmean(s) for s in scores]
    coarse, shaped = [sum((v - m) ** 2 for v in s) > len(s) * 1e-12
                      for s, m in zip(scores, means, strict=True)]
    supported = [r for v, r in zip(scores[1], group, strict=True)
                 if shaped and abs(v - means[1]) > 1e-8 and r["step_status"] == "ok" and r["mass"] > 1e-9]
    passed = sum(r["success"] for r in group)
    if passed == len(group):
        band = "all_pass"
    elif passed:
        band = "mixed_pass"
    else:
        band = "failed_nonflat" if shaped else "failed_flat"
    return band, dict(coarse=coarse, shaped=shaped, added=shaped and not coarse, lost=coarse and not shaped,
                      pass_rate=passed / len(group),
                      supported=bool(supported), linked=any(r["links"] for r in supported),
                      supported_attempt_fraction=len(supported) / len(group),
                      mean_abs_advantage=statistics.fmean(abs(v - means[1]) for v in scores[1]))


def lagged_ratios(pilots):
    """One difficulty stratum. An unavailable pilot retains uniform mass."""
    known = [p for p in pilots if p is not None]
    if any(type(p) is not bool for p in known):
        raise ValueError("Pilot flags must be boolean or missing")
    p = sum(known) / len(known) if known else 0.
    mix = min(.5, 2 * p / (1 - p)) if 0 < p < 1 else 0.
    ratios = [1. if active is None else 1 - mix + (mix / p if active else 0.) for active in pilots]
    if ratios and (not math.isclose(sum(ratios), len(pilots))
                   or min(ratios) < .5 or max(ratios) > 3 + 1e-9):
        raise ValueError("Invalid lagged sampling weights")
    return mix, ratios


def lagged_mix(groups):
    """Counterfactual next-group mix, not a sampler or an optimizer.

    Keep each tier's mass. Tilt at most half toward *previously* nonflat
    prompts and cap any prompt at three times its original probability.
    """
    n = sum(map(len, groups.values()))
    if not n:
        return None
    weighted, uniform, strata = Counter(), Counter(), {}
    ratios = []
    for tier, pairs in groups.items():
        pilots = [active for active, _ in pairs]
        mix, weights = lagged_ratios(pilots)
        strata[tier] = dict(tasks=len(pairs), pilot_active=sum(pilots), mix=mix)
        for ratio, (_, signals) in zip(weights, pairs, strict=True):
            ratios.append(ratio)
            for key, value in signals.items():
                uniform[key] += value / n
                weighted[key] += ratio * value / n
    for arm in (uniform, weighted):
        if arm.get("completion"):
            arm["active_per_million_completion"] = 1e6 * arm["shaped"] / arm["completion"]
    return dict(tasks=n, strata=strata, min_ratio=min(ratios), max_ratio=max(ratios),
                task_mass_ess=n * n / sum(r * r for r in ratios), uniform=uniform, priority=weighted)


def group_opportunity(tasks, replay):
    """Average over all same-size subsets, not independent new generations.

    For K4 only, stratify by the *other* four outcomes. Never use a group's
    own results as its pilot. Do not mix truncation protocols into the proxy.
    """
    totals, conditional = defaultdict(Counter), defaultdict(Counter)
    fixed = defaultdict(list)
    eligible = 0
    difficulty = Counter()
    slots = range(8)
    for tid in sorted(tasks):
        rows = [replay[tid, i] for i in slots]
        if any(r["status"] != "verified" for r in rows) or any(
                len({r[k] for r in rows}) != 1 for k in ("input_sha256", "grade_fcn_sha256", "tools_sha256")):
            raise ValueError("Inconsistent K8 group")
        if not all(r["term"] == "completed" for r in rows):
            continue
        eligible += 1
        difficulty[rows[0]["difficulty"]] += 1
        for k in (2, 4, 8):
            subsets = {indices: group_signal([rows[i] for i in indices]) for indices in combinations(slots, k)}
            if k == 4:
                pilot = subsets[0, 1, 2, 3][1]["shaped"]
                followup = dict(subsets[4, 5, 6, 7][1])
                for name in ("prompt", "completion"):
                    followup[name] = sum(r["usage"][name + "_tokens"] for r in rows[4:])
                fixed[rows[0]["difficulty"]].append((pilot, followup))
            for indices, (_, signals) in subsets.items():
                totals[k].update(draws=1, **signals)
                if k == 4:
                    pilot = tuple(i for i in slots if i not in indices)
                    conditional[subsets[pilot][0]].update(draws=1, **signals)

    def rates(counts):
        n = counts["draws"]
        return dict(subsets=n, **{name: value / n for name, value in counts.items() if name != "draws"})

    return dict(complete=eligible, excluded_unfinished=len(tasks) - eligible, difficulty=difficulty,
                uniform={k: rates(counts) for k, counts in totals.items()},
                first_four_predict_last_four=lagged_mix(fixed),
                disjoint_pilot_k4={band: rates(counts) for band, counts in conditional.items()})


def direct_gains(record):
    """Undo read transfers to recover the original per-decision support."""
    count = record["n_calls"]
    direct = [0.] * (count + 1)
    for i, _, gain in record["positive"]:
        if not 0 <= i <= count or direct[i] or not record["eligible"][i] or not 0 < gain <= 1.0000001:
            raise ValueError("Incorrect credit support")
        direct[i] = gain
    moved = Counter()
    seen = set()
    for source, target, amount in record["links"]:
        if (not 0 <= source < target <= count or (source, target) in seen
                or source in record["changes"] or source in record["failed"]
                or target not in record["changes"] and target != count or not 0 < amount <= 1):
            raise ValueError("Bad credit edge")
        seen.add((source, target))
        direct[source] -= amount
        direct[target] += amount
        moved[target] += amount
    if (min(direct) < -1e-8 or not math.isclose(sum(direct), record["mass"], abs_tol=1e-8)
            or any(not math.isclose(v, direct[i] * record["link_share"], abs_tol=1e-8)
                   for i, v in moved.items())):
        raise ValueError("Nonconservative read transfer")
    return direct


def compare_links(control, treatment):
    """Compare disclosure rules (or share=0). Require identical host outcomes."""
    if not control or treatment.keys() != control.keys():
        raise ValueError("Need all trajectories for the same prompts")
    stats = Counter()
    for k, a in control.items():
        b = treatment[k]
        for field in ("status", "term", "success", "coarse", "shaped", "input_sha256", "tools_sha256",
                      "grade_fcn_sha256", "collateral", "constraints", "missed"):
            if a[field] != b[field]:
                raise ValueError(f"Host drift: {k} {field}")
        if a["status"] != "verified":
            if any(a.get(k) != b.get(k) for k in ("report_drift", "new_success", "new_reward", "delivery_changed")):
                raise ValueError("Disputed replay changed")
            continue
        for field in ("step_status", "trajectory_sha256", "state_sha256", "actions_sha256", "n_calls",
                      "grade_report_sha256", "delivery", "subgoals", "invalid", "failed", "changes"):
            if a.get(field) != b.get(field):
                raise ValueError(f"Replay drift: {k} {field}")
        stats["verified"] += 1
        if a["step_status"] != "ok":
            continue
        old_edges, new_edges = [{(i, j) for i, j, _ in r["links"]} for r in (a, b)]
        if a["link_share"] and (a["link_share"] != b["link_share"] or not new_edges <= old_edges):
            raise ValueError("Expected a stricter link policy at the same share")
        if (not math.isclose(a["direct_read_gain"], b["direct_read_gain"], abs_tol=1e-8)
                or any(abs(x - y) > 1e-8 for x, y in zip(direct_gains(a), direct_gains(b), strict=True))):
            raise ValueError(f"Direct credit changed: {k}")
        for prefix, row in (("control", a), ("treatment", b)):
            stats[prefix + "_links"] += len(row["links"])
            stats[prefix + "_linked_rows"] += bool(row["links"])
            stats[prefix + "_linked_finals"] += sum(j == row["n_calls"] for _, j, _ in row["links"])
            stats[prefix + "_read_support"] += row["read_gain"] > 1e-9
            stats[prefix + "_read_gain"] += row["read_gain"]
        stats["compared"] += 1
        stats["mass"] += b["mass"]
        stats["changed_links"] += old_edges != new_edges
        stats["direct_read_support"] += b["direct_read_gain"] > 1e-9
        stats["direct_read_gain"] += b["direct_read_gain"]
    return dict(stats)


def token_tilt(record, lengths, linked, action_count, diagnostics=None):
    if len(record["eligible"]) != len(lengths):
        raise ValueError("Mismatched number of decisions")
    gains = {i: g for i, _, g in record["positive"]}
    if not linked:
        for source, target, amount in record["links"]:
            gains[source] -= amount
            gains[target] = gains.get(target, 0.0) + amount
            if abs(gains[source]) < 1e-9:
                gains[source] = 0.
    start, spans, indices = 0, [], []
    for i, (size, eligible) in enumerate(zip(lengths, record["eligible"], strict=True)):
        if size and eligible and gains.get(i):
            spans.append((start, start + size, gains[i]))
            indices.append(i)
        start += size
    tilt = evidence_tilt(spans, max(start, action_count), action_count, .25)
    change = sum((b - a) * w for a, b, w in tilt)
    if change > MAX_RELATIVE_L1 * action_count + 1e-7 or any(not 0 < w <= .25 + 1e-7 for _, _, w in tilt):
        raise ValueError("Credit exceeded the actor budget")
    if diagnostics is not None and spans:
        for i, (_, _, w) in zip(indices, tilt, strict=True):
            if i == len(lengths) - 1:
                diagnostics["earned_delivery"] += 1
                diagnostics["delivery_up"] += w > 0
            elif i in record["changes"]:
                diagnostics["write_up"] += 1
            else:
                diagnostics["read_up"] += 1
    return change


def summarize(replay, native, wire, reference=None):
    groups = defaultdict(list)
    counts, full, trials = Counter(), Counter(), Counter()
    times, magnitudes = [], defaultdict(list)
    for key, r in replay.items():
        counts[r["status"]] += 1
        if r["status"] != "verified":
            continue
        if reference is not None and key in reference and reference[key]["status"] == "verified":
            counts["compared_states"] += 1
            if reference[key]["state_sha256"] != r["state_sha256"]:
                counts["unstable_states"] += 1
        counts["step_" + r["step_status"]] += 1
        if r["term"] == "completed":
            groups[key[0]].append(r)
        if "step_seconds" in r:
            times.append(r["step_seconds"])
        if r["step_status"] != "ok":
            continue
        if (r["mass"] > r["shaped"] + 1e-6 or r["mass"] < 0
                or any(not r["eligible"][i] for i, _, _ in r["positive"])):
            raise ValueError("Unbounded or ineligible gain")
        counts["direct_read"] += r["direct_read_gain"] > 1e-9
        counts["linked"] += bool(r["links"])
        counts["row_splits"] += r.get("row_splits", 0)
        counts["split_trajectories"] += bool(r.get("row_splits"))
        counts["protected_writes"] += r.get("protected_writes", 0)
        counts["protected_trajectories"] += bool(r.get("protected_writes"))
        counts["any_read"] += r["read_gain"] > 1e-9
        counts["delivery"] += r["final_gain"] > 1e-9
        counts["positive"] += r["mass"] > 1e-9
        counts["partial_with_gain"] += not r["success"] and r["mass"] > 1e-9
        counts["over_10s"] += r["step_seconds"] >= 10
    for tid, group in groups.items():
        if {r["rep"] for r in group} != set(range(8)):
            continue
        full["tasks"] += 1
        coarse, shaped = [[r[key] + .3 * r["success"] for r in group] for key in ("coarse", "shaped")]
        active = [statistics.pstdev(scores) > 1e-6 for scores in (coarse, shaped)]
        full["coarse_active"] += active[0]
        full["shaped_active"] += active[1]
        full["new_variance"] += active[1] and not active[0]
        full["all_pass"] += all(r["success"] for r in group)
        for r, value in zip(group, shaped, strict=True):
            key = tid, r["rep"]
            test = wire.get(key)
            if not test or test["issues"] or r["step_status"] != "ok":
                continue
            n = native[key]
            if test["target_sha256"] != n["target_sha256"]:
                raise ValueError("Mismatched render and label audit")
            trials["rendered_positives"] += 1
            if abs(value - statistics.fmean(shaped)) < 1e-9:
                trials["flat"] += 1
                continue
            if r["step_seconds"] >= 10:
                trials["over_10s"] += 1
                continue
            trials["nonflat_under_10s"] += 1
            for linked, arm in [(False, "direct"), (True, "linked")]:
                tilt = token_tilt(r, test["lengths"], linked, n["native"]["labels"], trials if linked else None)
                trials[arm + "_moved"] += bool(tilt)
                magnitudes[arm].append(tilt / n["native"]["labels"])
    return dict(teacher=counts, complete_groups=full, synthetic_tilt=trials,
                median_l1_over_native_labels={k: statistics.median(v) for k, v in magnitudes.items()},
                seconds={"p50": percentile(times, .50), "p95": percentile(times, .95),
                         "p99": percentile(times, .99)})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replays", nargs="+", required=True, type=Path)
    parser.add_argument("--reference", nargs="+", type=Path)
    parser.add_argument("--verify-transfer", action="store_true")
    parser.add_argument("--merged", type=Path, help="Save all primary receipts (including disputed) after comparison")
    parser.add_argument("--native", required=True, type=Path)
    parser.add_argument("--wire", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    if args.merged and not args.verify_transfer:
        parser.error("--merged requires --verify-transfer")
    if args.verify_transfer and (not args.reference or any(
            a.samefile(b) for a in args.replays for b in args.reference)):
        parser.error("Supply independent reference files to verify transfers")
    replay = index(args.replays)
    reference = index(args.reference) if args.reference else None
    summary = summarize(replay, index([args.native]), index([args.wire]), reference)
    if args.verify_transfer:
        summary["link_check"] = compare_links(reference, replay)
    if args.merged:
        write(args.merged, (replay[key] for key in sorted(replay)))
    with args.out.open("x") as dst:
        json.dump(summary, dst, indent=2)
    print(json.dumps(summary, indent=2))

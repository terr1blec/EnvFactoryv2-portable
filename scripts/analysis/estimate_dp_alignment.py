"""Estimate the synchronized length cost from observed SP2/DP2 training steps.

This is an out-of-sample timing check on an unmodified run, NOT an observed
speedup. Run paired profiles before enabling an optimized order in training.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import statistics

import numpy as np
from scipy.optimize import nnls

from scripts.analysis.sft_coverage import rows


def work(order, length):
    """One fetched optimizer update: two ranks of 1..16 non-padded microbatches."""
    a, b = order
    if (len(a) != len(b) or not 1 <= len(a) <= 16 or len(set(a + b)) != 2 * len(a)
            or any(type(i) is not int or not 0 <= i < len(length) for i in a + b)):
        raise ValueError("Bad DP lanes")
    lanes = np.asarray(length, dtype=float)[order] / 1000
    aligned = np.sort(lanes, axis=1)[:, ::-1]
    slow = lanes.max(axis=0)
    matched = aligned.max(axis=0)
    if matched.sum() > slow.sum() + 1e-8 or matched @ matched > slow @ slow + 1e-8:
        raise ValueError("Reordering increased the synchronized cost")
    return ([1., slow.sum(), slow @ slow], [1., matched.sum(), matched @ matched],
            [1., lanes.sum(), np.square(lanes).sum()])


def check_single_lane(schedule, control):
    """The *hypothetical* DP2 pairing must use the exact DP1 minibatches."""
    fields = ("sha256", "sampler_sha256", "seed", "swift", "torch", "lengths", "labels", "dropped", "oversize")
    if ((control["sp"], control["dp"], control["accum"]) != (4, 1, 32)
            or any(control[k] != schedule[k] for k in fields)
            or len(schedule["order"]) != len(control["order"])):
        raise ValueError("Single-lane control differs in protocol or data")
    for lanes, single in zip(schedule["order"], control["order"], strict=True):
        if len(lanes) != 2 or single != [[i for pair in zip(*lanes, strict=True) for i in pair]]:
            raise ValueError("Single-lane control differs in original row order")


def estimate(schedule, logs, *, fit_end=70, single_lane=None):
    if (schedule["sp"], schedule["dp"], schedule["accum"]) != (2, 2, 16) or not schedule["order"]:
        raise ValueError("Expected an exact SP2/DP2 order with no lazy replacement")
    if single_lane is not None:
        check_single_lane(schedule, single_lane)
    lengths = schedule["lengths"]
    if not all(type(n) is int and n > 0 for n in lengths):
        raise ValueError("Expected positive native sequence lengths")
    dropped = set(schedule["dropped"])
    valid = set(range(len(lengths))) - dropped
    oversize = {i for i, n in enumerate(lengths) if n > 65536}
    if (not valid or len(valid) % 4 or not len(dropped) == len(schedule["dropped"]) == len(lengths) % 4
            or set(schedule["oversize"]) != oversize or oversize - dropped):
        raise ValueError("Cannot infer actual examples under fallback tokenization")
    all_steps, main = [], []
    for epoch_index, lanes in enumerate(schedule["order"]):
        if len(lanes) != 2 or sorted(lanes[0] + lanes[1]) != sorted(valid):
            raise ValueError("Missing or repeated optimizer input")
        for start in range(0, len(lanes[0]), 16):
            group = [lane[start:start + 16] for lane in lanes]
            # Partial updates and the first fetch after saving a checkpoint
            # are not comparable to steady-state training.
            main.append(len(all_steps) >= 10 and len(group[0]) == 16 and not (epoch_index and not start))
            all_steps.append(work(group, lengths))
    seconds, previous = [], 0.
    runtime = None
    for item in logs:
        if "global_step/max_steps" not in item:
            continue
        i, total = map(int, item["global_step/max_steps"].split("/"))
        # Swift emits a final summary with the same step number as the last
        # update. It includes checkpoint overhead, not another optimizer step.
        if "train_runtime" in item and "train_loss" in item and "loss" not in item:
            elapsed = float(item["train_runtime"])
            if (runtime is not None or not i == total == len(all_steps) == len(seconds)
                    or not math.isfinite(elapsed) or elapsed < previous - .01):
                raise ValueError("Training summary and schedule disagree")
            runtime = elapsed
            continue
        if total != len(all_steps) or i != len(seconds) + 1 or i > total:
            raise ValueError("Training log and schedule disagree")
        # Swift logs 6+ digits on the cumulative s/it and only integer seconds
        # on elapsed_time. Reconstruct intervals without rounding to seconds.
        current = float(item["train_speed(s/it)"]) * i
        if not math.isfinite(current) or current <= previous:
            raise ValueError("Invalid cumulative training clock")
        seconds.append(current - previous)
        previous = current
    observed = np.array(seconds)
    fit = np.flatnonzero(main[:fit_end])
    valid = np.flatnonzero(main[:len(seconds)])
    held = valid[valid >= fit_end]
    if fit_end < 1 or len(fit) < 20 or len(held) < 10:
        raise ValueError("Need at least 20 calibration and 10 held-out steps")
    baseline, aligned, total = map(np.asarray, zip(*all_steps, strict=True))

    def predict(matrix, beta):
        # Only three to five columns. Sum directly instead of dispatching a
        # BLAS matrix-vector multiply for these small timing regressors.
        estimates = (matrix * beta).sum(axis=1)
        if not np.isfinite(estimates).all() or (estimates <= 0).any():
            raise ValueError("Invalid step prediction")
        return estimates

    def model(matrix):
        beta = nnls(matrix[fit], observed[fit])[0]
        predicted = predict(matrix, beta)
        y, yhat = observed[held], predicted[held]
        corr = float(np.corrcoef(y, yhat)[0, 1]) if min(y.std(), yhat.std()) > 1e-8 else None
        return beta, dict(coefficients=beta.tolist(), correlation=corr,
                          mae_seconds=float(np.abs(y - yhat).mean()), observed_mean=float(y.mean()),
                          predicted_mean=float(yhat.mean()))

    beta, synced = model(baseline)
    before, after = predict(baseline, beta), predict(aligned, beta)
    mask = np.flatnonzero(main)
    low, high = baseline[fit, 1:].min(axis=0), baseline[fit, 1:].max(axis=0)
    outside = ((aligned[mask, 1:] < low) | (aligned[mask, 1:] > high)).any(axis=1)
    # Sensitivity check. Restrict both arms to the marginal ranges seen in
    # calibration. This is still a projection, not an aligned observation.
    supported = mask[~outside & ((baseline[mask, 1:] >= low) & (baseline[mask, 1:] <= high)).all(axis=1)]
    # Allow both total work and the straggler gap in the same non-negative
    # model. Only the latter can change when reordering within a DP lane.
    def mixed_work(sync):
        return np.column_stack([total, 2 * sync[:, 1:] - total[:, 1:]])

    extra, mixed = model(mixed_work(baseline))
    report = dict(source_sha256=schedule["sha256"], sampler_sha256=schedule["sampler_sha256"],
                  steps_logged=len(seconds), train_runtime_seconds=runtime,
                  fit_through=fit_end, fitted=len(fit), held_out=len(held),
                  held_out_throughput_baseline=model(total)[1], held_out_synchronized=synced, held_out_mixed=mixed)
    if single_lane is not None:
        # Only one data replica actually ran, so the DP2 straggler features
        # are a negative control. Never output a synthetic "speedup" for it.
        return dict(report, single_lane_control=True, model=single_lane["model"])
    fitted_baseline, fitted_aligned = predict(mixed_work(baseline), extra), predict(mixed_work(aligned), extra)
    return dict(report, steady_steps=len(mask), projected_only=True, outside_fit_range=int(outside.sum()),
                within_range_steps=len(supported),
                projected_within_range_reduction=(
                    float(1 - after[supported].sum() / before[supported].sum()) if len(supported) else None),
                projected_mixed_reduction=float(1 - fitted_aligned[mask].sum() / fitted_baseline[mask].sum()),
                projected_baseline_step_seconds=statistics.fmean(before[mask]),
                projected_aligned_step_seconds=statistics.fmean(after[mask]),
                projected_wall_reduction=float(1 - after[mask].sum() / before[mask].sum()),
                projected_minutes_saved=float((before[mask] - after[mask]).sum() / 60),
                max_length_reduction=float(1 - aligned[mask, 1].sum() / baseline[mask, 1].sum()),
                max_squared_reduction=float(1 - aligned[mask, 2].sum() / baseline[mask, 2].sum()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("schedule", type=Path)
    parser.add_argument("logging", type=Path)
    parser.add_argument("--single-lane-control", type=Path,
                        help="Use this SP4 schedule and its log to falsify the DP2 wait model, no projections")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    control = json.loads(args.single_lane_control.read_text()) if args.single_lane_control else None
    result = estimate(json.loads(args.schedule.read_text()), rows(args.logging), single_lane=control)
    with args.out.open("x") as out:
        json.dump(result, out, indent=2, allow_nan=False)
    print(json.dumps(result, allow_nan=False))

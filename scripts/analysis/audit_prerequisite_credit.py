"""Paired K4 audit of write prerequisites on trusted, frozen teacher bundles.

Predict on factual traces first. Only then obtain sensitivity labels by
re-executing the suffix after omitting each write. No model or judge calls.
"""
import argparse
from collections import defaultdict
import json
import math
import os
from pathlib import Path
from statistics import fmean, pstdev

from scripts.analysis.audit_write_ablation import run_fixed
from scripts.analysis.replay_teacher_credit import checked_tools, execute_frozen_calls, read_context
from scripts.analysis.sft_coverage import rows
from src.rewards.grade_runtime import GRADE_TIMEOUT, compile_grade_fcn
from src.rewards.step_credit import STEP_CREDIT_VERSION, compute_credit
from src.tools.tool_manager import get_snapshot_tool_manager
from src.utils.hashing import sha256_file, sha256_json
from src.utils.trajectory import normalize_trajectory


def active_records(receipts, tasks):
    grouped = defaultdict(dict)
    for r in receipts:
        task, rep = r["task_id"], r["rep"]
        if task not in tasks or not 0 <= rep < 8:
            continue
        group = grouped[task, rep // 4]
        if rep in group or r["credit_version"] != STEP_CREDIT_VERSION:
            raise ValueError("Duplicate or incompatible teacher receipt")
        group[rep] = r
    active = {}
    for (task, _), group in grouped.items():
        if len(group) != 4 or any(r["status"] != "verified" or r["term"] != "completed"
                                  or r["step_status"] not in {"ok", "hard_gate", "zero"}
                                  for r in group.values()):
            continue
        scores = {i: r["shaped"] + .3 * r["success"] for i, r in group.items()}
        if pstdev(scores.values()) > 1e-6:
            mean = fmean(scores.values())
            for i, r in group.items():
                if abs(scores[i] - mean) > 1e-8:
                    active[task, i] = r
    return active


def audit(row, attempt, ref, orders, share):
    md = row["metadata"]
    initial = md["initial_state"]
    traj = attempt["executed_trajectory"]
    events = normalize_trajectory(traj)
    manager = get_snapshot_tool_manager(md["envs"])
    tools, status = checked_tools(row, manager, orders)
    if (status == "tool_identity_mismatch" or md["input_identity"]["digest"] != ref["input_sha256"]
            or md["grade_fcn_sha256"] != ref["grade_fcn_sha256"]
            or sha256_json(tools, strict=True) != ref["tools_sha256"]
            or sha256_json(traj, strict=True) != ref["trajectory_sha256"]
            or attempt["messages"][:len(row["prompt"])] != row["prompt"]):
        raise ValueError("Unmatched task or trajectory")
    schemas = {t["function"]["name"]: t for t in tools}
    factual = execute_frozen_calls(manager, schemas, initial, events[:-1])
    if (factual["status"] != "exact" or factual["trace"].error or factual["invalid"] != ref["invalid"]
            or sha256_json(factual["actual"], strict=True) != ref["state_sha256"]):
        raise ValueError("Factual replay drift")
    grade = compile_grade_fcn(md["grade_fcn"], execution_timeout=GRADE_TIMEOUT)
    context = read_context(row, attempt, tools, len(events) - 1, 0.)
    if not context:
        raise ValueError("Unaligned tool calls")
    expected = dict(coarse_reward=ref["coarse"], shaped_reward=ref["shaped"], success=ref["success"],
                    grade_report_sha256=ref["grade_report_sha256"])
    result = compute_credit(grade, initial, factual["actual"], traj, factual["trace"].updates, expected,
                            shaped=True, blocked=factual["invalid"], link_context=dict(context, prerequisite_share=share))
    if result["status"] != ref["step_status"]:
        raise ValueError("Terminal or step status drift")

    # Undo any historical read transfers to reconstruct the paired direct baseline.
    before = [0.] * len(events)
    for i, _, gain in ref.get("positive", ()):
        before[i] = gain
    for i, j, gain in ref.get("links", ()):
        before[i] -= gain
        before[j] += gain
    check = before.copy()
    links = result.get("prerequisites", [])
    for i, j, amount in links:
        if not (0 <= i < j < len(events) - 1 and before[i] == 0 and before[j] > 0 and amount > 0
                and result["eligible"][i] and i not in ref["failed"] and i not in ref["invalid"]):
            raise ValueError("Invalid transfer")
        check[j] -= amount
        check[i] += amount
    after = result.get("gains", [0.] * len(events))
    if (not math.isclose(sum(before), sum(after), abs_tol=1e-8)
            or any(abs(x - y) > 1e-8 for x, y in zip(check, after, strict=True))):
        raise ValueError("Non-conserving or unpaired step attribution")

    base, state, changed, errors = run_fixed(manager, grade, initial, events, schemas=schemas)
    if (base.error or changed or errors or sha256_json(state, strict=True) != ref["state_sha256"]
            or sha256_json(base.to_dict(), strict=True) != ref["grade_report_sha256"]):
        raise ValueError("Ablation baseline drift")
    changes = [i for i, update in enumerate(factual["trace"].updates) if update is not None]
    if changes != ref["changes"]:
        raise ValueError("Write set drift")
    writes = []
    for i in changes:
        alt, _, changed, errors = run_fixed(manager, grade, initial, events, omit=i, schemas=schemas)
        if alt.error:
            raise ValueError("Incomplete ablation")
        writes.append(dict(i=i, tool=events[i]["name"], before=before[i], after=after[i],
                           delta=base.shaped_reward - alt.shaped_reward, changed=changed, new_errors=errors,
                           strict=int(base.success) - int(alt.success)))
    return dict(task_id=row["id"], rep=ref["rep"], trajectory_sha256=ref["trajectory_sha256"],
                share=share, mass=sum(after), links=links, writes=writes)


def summarize(records, refs, share, version):
    """Require all planned trajectories and write positions, never impute missing labels."""
    seen = set()
    batches = defaultdict(list)
    for item in records:
        key = item["task_id"], item["rep"]
        ref = refs.get(key)
        if (key in seen or not ref or item["trajectory_sha256"] != ref["trajectory_sha256"]
                or item["share"] != share or item["version"] != version
                or [w["i"] for w in item["writes"]] != ref["changes"]):
            raise ValueError("Duplicate, partial or mismatched audit receipt")
        seen.add(key)
        batches[key[1] // 4].append(item)
    if not refs or seen != refs.keys():
        raise ValueError("Missing audit receipts")

    def stats(items):
        writes = [w for r in items for w in r["writes"]]
        if any(not math.isfinite(w[k]) for w in writes for k in ("delta", "before", "after")):
            raise ValueError("Non-finite audit")
        if any(w["before"] > 1e-8 >= w["after"] for w in writes):
            raise ValueError("Lost a directly credited write")
        necessary = sum(w["delta"] > 1e-7 for w in writes)

        def rates(paid):
            hits = sum(w["delta"] > 1e-7 for w in paid)
            return dict(paid=len(paid), hits=hits, precision=hits / len(paid) if paid else None,
                        recall=hits / necessary if necessary else None)

        return dict(tasks=len({r["task_id"] for r in items}), active=len(items),
                    affected_tasks=len({r["task_id"] for r in items if r["links"]}),
                    writes=len(writes), necessary=necessary, mass=sum(r["mass"] for r in items),
                    transferred=sum(link[2] for r in items for link in r["links"]),
                    direct=rates([w for w in writes if w["before"] > 1e-8]),
                    v2=rates([w for w in writes if w["after"] > 1e-8]),
                    added=rates([w for w in writes if w["before"] <= 1e-8 < w["after"]]))

    return {str(b): stats(items) for b, items in sorted(batches.items())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundles", type=Path, nargs="+", required=True)
    parser.add_argument("--credit", type=Path, nargs="+", required=True)
    parser.add_argument("--orders", type=Path, required=True)
    parser.add_argument("--probe", type=Path, help="Optional frozen prompt list to restrict the task IDs")
    parser.add_argument("--share", type=float, default=.10)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--summarize", action="store_true", help="Verify all shards instead of replaying")
    args = parser.parse_args()
    if not 0 < args.share <= .25:
        parser.error("share must be in (0, .25]")
    selected = {r["id"] for r in rows(args.probe)} if args.probe else None
    rank = int(os.environ.get("SLURM_PROCID", 0))
    size = int(os.environ.get("SLURM_NTASKS", 1))
    orders = json.loads(args.orders.read_text())
    tasks = {}
    for bundle in args.bundles:
        for row in rows(bundle):
            t = row["id"]
            if selected is not None and t not in selected:
                continue
            if t in tasks:
                raise ValueError("Duplicate task")
            tasks[t] = bundle, row
    if selected is not None and tasks.keys() != selected:
        raise ValueError("Incomplete probe")
    refs = active_records((r for p in args.credit for r in rows(p)), tasks)
    version = sha256_file(Path(__file__).resolve().parents[2] / "src/rewards/step_credit.py")
    if args.summarize:
        records = (r for path in sorted(args.out.glob("part-*.jsonl")) for r in rows(path))
        print(json.dumps(summarize(records, refs, args.share, version), indent=2, allow_nan=False))
        return
    keys = set(sorted(refs)[rank::size])
    print("Active records", len(refs), "shard", rank, len(keys), flush=True)
    args.out.mkdir(exist_ok=True, parents=True)
    with (args.out / f"part-{rank:03}.jsonl").open("x") as dst:
        for bundle in args.bundles:
            os.environ["TOOLAGENT_ROOT"] = str(bundle.resolve().parent)
            for a in rows(bundle.parent / "attempts_k8.jsonl"):
                key = a["task_id"], a["replicate"]
                if key not in keys or a.get("error") or a["termination_reason"] != "completed":
                    continue
                source, row = tasks[key[0]]
                if source != bundle:
                    raise ValueError("Wrong bundle")
                item = audit(row, a, refs[key], orders, args.share)
                print(json.dumps(dict(item, version=version), allow_nan=False), file=dst, flush=True)
                keys.remove(key)
    if keys:
        raise ValueError(f"Missing {len(keys)} attempts")
    print("Complete", rank, flush=True)


if __name__ == "__main__":
    main()

"""Counterfactual stress test on trusted frozen worlds; never train or rescore an original.

Hold subsequent arguments and the visible answer fixed, but re-execute calls,
including their observations, on a fresh client. This tests trajectory dependence,
not how a policy would adapt to changing the prefix. No model or judge.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import uuid

from scripts.analysis.replay_teacher_credit import checked_tools
from scripts.analysis.sft_coverage import rows
from scripts.analysis.triage_unsolved import gate_case
from scripts.sft.prepare_curriculum import index
from src.rewards.grade_runtime import GRADE_TIMEOUT, compile_grade_fcn
from src.rewards.step_credit import STEP_CREDIT_VERSION, safe
from src.tools.tool_manager import get_snapshot_tool_manager
from src.utils.hashing import sha256_json
from src.utils.tool_result import is_error_tool_response
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


def run_fixed(manager, grade, initial, events, omit=None, *, schemas=None):
    if not events or events[-1]["name"] != FINAL_REPLY:
        raise ValueError("Missing final reply")
    session, clients, altered = uuid.uuid4().hex, {}, []
    world = deepcopy(initial)
    changed = errors = 0
    try:
        for pos, action in enumerate(events[:-1]):
            if pos == omit:
                continue
            name = action["name"]
            if schemas is not None and name not in schemas:
                # Match the frozen runner, including unknown calls in a valid namespace.
                result = f"Unknown function '{name}'. Available tools: {sorted(schemas)}"
            else:
                env = manager.resolve_server(name)
                if env not in clients:
                    cid = f"{env}-{session}"
                    manager.get_or_create_client(cid, world[env])
                    clients[env] = cid
                result = manager.call_tool(clients[env], name, deepcopy(action["arguments"]))
            if result != action["result"]:
                changed += 1
                errors += is_error_tool_response(result) and not is_error_tool_response(action["result"])
            altered.append(dict(action, result=result, call_id=2 * len(altered)))
    finally:
        for env, cid in clients.items():
            world[env] = manager.close_client(cid)
    altered.append(dict(events[-1], call_id=2 * len(altered)))
    report = grade.evaluate(normalize_trajectory(altered), initial, world, include_final_reply=True)
    return report, world, changed, errors


def compare(row, attempt, receipt, orders, *, failures=False):
    md = row["metadata"]
    manager = get_snapshot_tool_manager(md["envs"])
    tools, status = checked_tools(row, manager, orders)
    trajectory = attempt["executed_trajectory"]
    eligible = gate_case(receipt) if failures else receipt["success"] and receipt["step_status"] == "ok"
    if (status == "tool_identity_mismatch" or receipt["status"] != "verified" or not eligible
            or receipt["credit_version"] not in {"record-v2", "record-v3", STEP_CREDIT_VERSION}
            or receipt["input_sha256"] != md["input_identity"]["digest"]
            or receipt["grade_fcn_sha256"] != md["grade_fcn_sha256"]
            or sha256_json(tools) != receipt["tools_sha256"]
            or sha256_json(trajectory, strict=True) != receipt["trajectory_sha256"]):
        raise ValueError("Unexpected baseline")
    events = normalize_trajectory(trajectory)
    grade = compile_grade_fcn(md["grade_fcn"], execution_timeout=GRADE_TIMEOUT)
    initial = md["initial_state"]
    base, world, changed, errors = run_fixed(manager, grade, initial, events)
    if (base.error or base.success != receipt["success"] or changed or errors
            or base.reward != receipt["coarse"] or base.shaped_reward != receipt["shaped"]
            or base.collateral.get("passed", True) != receipt["collateral"]
            or len(base.failed_constraint_ids) != receipt["constraints"]
            or len(base.failed_subgoal_ids) != receipt["missed"] or len(events) != receipt["n_calls"] + 1
            or (not failures and len(events) != len(receipt["eligible"]))
            or sha256_json(world, strict=True) != receipt["state_sha256"]):
        raise ValueError("Unstable factual replay")
    sizes = [len(turn["tools"]) for turn in trajectory if turn["role"] == "assistant"
             for _ in turn.get("tools", [])]
    if len(sizes) != receipt["n_calls"]:
        raise ValueError("Assistant rounds do not match call positions")
    gains = {i for i, _, g in receipt.get("positive", ()) if g > 0}
    names = {events[i]["name"] for i in receipt["changes"] if i in gains}
    for i in receipt["changes"]:
        if failures:
            kind = "gate"
        elif not receipt["eligible"][i]:
            kind = "protected" if events[i]["name"] in names and i not in receipt["failed"] else "excluded"
        else:
            kind = "credited" if i in gains else "candidate_donor"
        report, state, changed, errors = run_fixed(manager, grade, initial, events, omit=i)
        outcome = ("grader_error" if report.error else "hard_gate" if not safe(report)
                   else "passed" if report.success else "missed")
        extra = (dict(single_call=sizes[i] == 1, failed_action=i in receipt["failed"],
                      actions_sha256=receipt["actions_sha256"], state_sha256=receipt["state_sha256"],
                      trajectory_sha256=receipt["trajectory_sha256"],
                      delivery_passed=base.delivery.get("passed", True),
                      constraints=receipt["constraints"], collateral=receipt["collateral"]) if failures else {})
        yield dict(task_id=row["id"], rep=receipt["rep"], call=i, tool=events[i]["name"], kind=kind,
                   outcome=outcome, changed_observations=changed, new_errors=errors,
                   same_state=sha256_json(state, strict=True) == receipt["state_sha256"],
                   lost_units=len(report.failed_subgoal_ids),
                   delta=None if report.error else base.shaped_reward - report.shaped_reward, **extra)


def audit(bundles, pairs, credit, orders, out, *, failures=False, shard=0, shards=1):
    wanted = index([pairs])
    if shards > 1:
        tasks = set(sorted({key[0] for key in wanted})[shard::shards])
        wanted = {k: r for k, r in wanted.items() if k[0] in tasks}
    receipts = index(credit)
    for key, r in wanted.items():
        if any(r[field] != receipts[key][field] for field in ("input_sha256", "actions_sha256")):
            raise ValueError("Unmatched probe")
    remaining = set(wanted)
    counts = Counter()
    with out.open("x") as dst:
        for source in bundles:
            os.environ["TOOLAGENT_ROOT"] = str(source.resolve().parent)
            tasks = {r["id"]: r for r in rows(source)}
            for a in rows(source.parent / "attempts_k8.jsonl"):
                key = a["task_id"], a["replicate"]
                if (key not in wanted or a.get("error") or a["termination_reason"] != "completed"
                        or a["success"] != receipts[key]["success"]):
                    continue
                remaining.remove(key)
                for item in compare(tasks[key[0]], a, receipts[key], orders, failures=failures):
                    counts[item["kind"], item["outcome"]] += 1
                    dst.write(json.dumps(item, allow_nan=False) + "\n")
            print(source.stem, len(remaining), dict(counts), flush=True)
            dst.flush()
    if remaining:
        raise ValueError(f"Incomplete counterfactual audit: {len(remaining)} missing")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundles", nargs="+", type=Path)
    parser.add_argument("--credit", nargs="+", type=Path, required=True)
    parser.add_argument("--gate-failures", action="store_true", help="Audit failed hard gates, not successes")
    parser.add_argument("--shard-tasks", action="store_true")
    for name in ("pairs", "orders", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    shard, shards = 0, 1
    out = args.out
    if args.shard_tasks:
        shard, shards = int(os.environ["SLURM_PROCID"]), int(os.environ["SLURM_NTASKS"])
        out.mkdir(exist_ok=True, parents=True)
        out = out / f"omissions.{shard}.jsonl"
    audit(args.bundles, args.pairs, args.credit, json.loads(args.orders.read_text()), out,
          failures=args.gate_failures, shard=shard, shards=shards)

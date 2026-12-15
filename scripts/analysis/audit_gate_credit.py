"""Can a terminal violation identify ONE bad action without searching all deletions?

Offline diagnostic only. Predict from the factual trace first; score against
independent fixed-suffix replays second. No negative targets or reward changes.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path

from scripts.analysis.replay_teacher_credit import checked_tools, execute_frozen_calls
from scripts.analysis.sft_coverage import rows
from scripts.analysis.triage_unsolved import gate_case
from scripts.sft.plan_teacher import write
from scripts.sft.prepare_curriculum import identity, index
from src.gen.grade_gen.helpers import _gg_added, _gg_touched
from src.rewards.grade_runtime import GRADE_TIMEOUT, compile_grade_fcn
from src.tools.tool_manager import get_snapshot_tool_manager
from src.utils.hashing import sha256_json
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


def edits(before, after):
    changed = {(env, table, record): frozenset(fields)
               for env, tables in _gg_touched(before, after).items()
               for table, records in tables.items() for record, fields in records.items()}
    changed.update({(env, table, record): None for env, tables in _gg_added(before, after).items()
                    for table, records in tables.items() for record in records})
    return changed


def predict(initial, updates, problems):
    """No votes from verb names or the final answer. Abstain on censored reports."""
    if not problems or len(problems) >= 20:
        return {"status": "no_inventory"}
    unclaimed = {}
    for p in problems:
        key = p["env"], p["collection"], p["id"]
        if key in unclaimed or (p.get("added") and p.get("fields")):
            return {"status": "partial_record"}
        unclaimed[key] = None if p.get("added") else frozenset(p["fields"])
    world, owners, writes = dict(initial), defaultdict(list), {}
    for i, update in enumerate(updates):
        if update is None:
            continue
        env, state = update
        writes[i] = edits({env: world[env]}, {env: state})
        for key in unclaimed.keys() & writes[i].keys():
            owners[key].append(i)
        world[env] = state
    if owners.keys() != unclaimed.keys() or any(len(indices) != 1 for indices in owners.values()):
        return {"status": "unknown_or_rewritten"}
    writers = {indices[0] for indices in owners.values()}
    if len(writers) != 1:
        return {"status": "multiple_writers"}
    writer, = writers
    return dict(status="sole_writer", call=writer, isolated=writes[writer] == unclaimed)


def factual(row, attempt, receipt, orders):
    md, trajectory = row["metadata"], attempt["executed_trajectory"]
    manager = get_snapshot_tool_manager(md["envs"])
    tools, menu = checked_tools(row, manager, orders)
    events = normalize_trajectory(trajectory)
    if (not gate_case(receipt) or not events or events[-1]["name"] != FINAL_REPLY
            or menu == "tool_identity_mismatch" or sha256_json(tools) != receipt["tools_sha256"]
            or receipt["trajectory_sha256"] != sha256_json(trajectory, strict=True)
            or receipt["grade_fcn_sha256"] != md["grade_fcn_sha256"]
            or receipt["input_sha256"] != md["input_identity"]["digest"]):
        raise ValueError("Unbound failure")
    calls = events[:-1]
    schemas = {tool["function"]["name"]: tool for tool in tools}
    initial = md["initial_state"]
    replay = execute_frozen_calls(manager, schemas, initial, calls)
    if (replay["status"] != "exact" or replay["trace"].error or replay["invalid"]
            or [i for i, u in enumerate(replay["trace"].updates) if u] != receipt["changes"]
            or sha256_json(replay["actual"], strict=True) != receipt["state_sha256"]):
        raise ValueError("Factual execution drift")
    grade = compile_grade_fcn(md["grade_fcn"], execution_timeout=GRADE_TIMEOUT)
    report = grade.evaluate(trajectory, initial, replay["actual"], include_final_reply=True)
    if (report.error or report.success or report.failed_subgoal_ids
            or len(report.failed_constraint_ids) != receipt["constraints"]
            or report.collateral.get("passed", True) != receipt["collateral"]):
        raise ValueError("Unstable factual grade")
    if report.failed_constraint_ids or not report.delivery.get("passed", True):
        return {"status": "other_failure"}
    problems = report.collateral.get("evidence", {}).get("unrequested_changes")
    result = predict(initial, replay["trace"].updates, problems)
    if result["status"] == "sole_writer":
        i = result["call"]
        env = manager.resolve_server(calls[i]["name"])
        result["last_in_env"] = all(manager.resolve_server(c["name"]) != env for c in calls[i + 1:])
    return result


def predictions(sources, receipts, orders):
    pending = set(receipts)
    for source in sources:
        os.environ["TOOLAGENT_ROOT"] = str(source.resolve().parent)
        tasks = {row["id"]: row for row in rows(source)}
        for a in rows(source.parent / "attempts_k8.jsonl"):
            k = a["task_id"], a["replicate"]
            if k not in receipts or a.get("error") or a["termination_reason"] != "completed":
                continue
            pending.remove(k)
            result = factual(tasks[k[0]], a, receipts[k], orders)
            yield dict(task_id=k[0], rep=k[1], actions_sha256=receipts[k]["actions_sha256"], **result)
    if pending:
        raise ValueError("Missing gate replays")


def score(receipts, candidates, omissions):
    if not receipts or candidates.keys() != receipts.keys():
        raise ValueError("Missing gate candidates")
    outcomes = {}
    for item in omissions:
        k = identity(item)
        key = k, item["call"]
        if (k not in receipts or key in outcomes or item["kind"] != "gate"
                or any(item[field] != receipts[k][field] for field in
                       ("actions_sha256", "state_sha256", "trajectory_sha256"))
                or item["call"] not in receipts[k]["changes"] or item["outcome"] == "grader_error"
                or item["constraints"] != receipts[k]["constraints"] or item["collateral"] != receipts[k]["collateral"]):
            raise ValueError("Mismatched gate evidence")
        outcomes[key] = item
    if len(outcomes) != sum(len(r["changes"]) for r in receipts.values()):
        raise ValueError("Incomplete deletion sweep")
    groups = defaultdict(list)
    for (k, i), result in outcomes.items():
        groups["all"].append(result)
        c = candidates[k]
        if c["actions_sha256"] != receipts[k]["actions_sha256"]:
            raise ValueError("Stale predicted action")
        if c["status"] == "sole_writer" and c["call"] not in receipts[k]["changes"]:
            raise ValueError("Unknown predicted action")
        if c["status"] != "sole_writer" or c["call"] != i:
            continue
        if result["failed_action"] or not result["delivery_passed"] or result["constraints"]:
            continue
        groups["sole_writer"].append(result)
        if c["isolated"]:
            groups["isolated"].append(result)
            if c["last_in_env"]:
                groups["last"].append(result)
                if result["single_call"]:
                    groups["single"].append(result)
    summary = dict(reasons=Counter(r["status"] for r in candidates.values()))
    for group, values in groups.items():
        passed = [x for x in values if x["outcome"] == "passed"]
        unchanged = [x for x in passed if not x["changed_observations"] and not x["same_state"]]
        summary[group] = dict(tested=len(values), tasks=len({x["task_id"] for x in values}),
                              passed=len(passed), trajectories=len(set(map(identity, passed))),
                              unchanged=len(unchanged), unchanged_tasks=len({x["task_id"] for x in unchanged}))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path)
    for key in ("orders", "pairs", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--replay", nargs="+", type=Path, required=True)
    parser.add_argument("--omissions", nargs="+", type=Path, required=True)
    args = parser.parse_args()
    full = index(args.replay)
    selected = {}
    for key, item in index([args.pairs]).items():
        if any(item[field] != full[key][field] for field in ("input_sha256", "actions_sha256")):
            raise ValueError("Changed anchor")
        selected[key] = full[key]
    args.out.mkdir(parents=True, exist_ok=False)
    path = args.out / "candidates.jsonl"
    write(path, predictions(args.inputs, selected, json.loads(args.orders.read_text())))
    report = score(selected, index([path]), (v for f in args.omissions for v in rows(f)))
    (args.out / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(report)

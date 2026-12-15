"""CPU-only replay of trusted, frozen EnvFactory teacher batches.

Run as python -m scripts.analysis.replay_teacher_credit --out NEW_DIR .../*train.jsonl.
Only compact audit receipts leave the worker. No model, external tools or judge.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import time
import uuid

from scripts.analysis.sft_coverage import rows
from scripts.sft import build_teacher_sft as sft
from src.rewards.grade_runtime import GRADE_TIMEOUT, compile_grade_fcn
from src.rewards.step_credit import STEP_CREDIT_VERSION, StepTrace, compute_credit, in_worker, mentioned_ids
from src.tools.tool_manager import get_snapshot_tool_manager
from src.tools.frozen_menu import MenuMismatch, pinned_menu
from src.utils.hashing import sha256_json, sha256_text
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


def object_ids(value):
    """A high-precision ID reuse proxy, not a claim of causal dependency."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return set()
    return {v for v in sft._leaves(value) if isinstance(v, str)
            and re.fullmatch(r"(?=.*[A-Za-z])(?=.*[0-9])[A-Za-z0-9_:-]{6,96}", v)
            and not re.match(r"^\d{4}-\d\d-\d\dT", v)}


def routes(events, updates, rounds, prompt):
    """Trace origins of IDs to earlier public results, never sibling calls."""
    reads, writes, used = {}, {}, set()
    discovery, readback, failed = [], [], []
    for i, (event, update, turn) in enumerate(zip(events, updates, rounds, strict=True)):
        env = event["name"].partition("_")[0]
        inputs = object_ids(event["arguments"])
        outputs = object_ids(event["result"])
        if not event["ok"] or sft.is_error_tool_response(event["result"]):
            failed.append(i)
            used.update(inputs)
            continue
        for value in sorted(inputs):
            if value in reads:
                j, source, when = reads[value]
                if when < turn and source != env:
                    discovery.append((j, i))
            if not update and (env, value) in writes:
                j, when = writes[env, value]
                if when < turn:
                    readback.append((j, i))
        used.update(inputs)
        if update:
            for value in inputs | outputs:
                writes[env, value] = i, turn
        else:
            for value in outputs - used:
                if value not in prompt:
                    reads[value] = i, env, turn
        used.update(outputs)
    return dict(discovery=sorted(set(discovery)), readback=sorted(set(readback)), failed=failed)


def validate_task(row, tools):
    md = row["metadata"]
    hashes = md["input_identity"]["component_hashes"]
    if (md["grade_trustworthy"] is not True or md["qualification"]["status"] != "qualified"
            or md["grade_fcn_sha256"] != sha256_text(md["grade_fcn"])
            or md["qualification"]["grade_fcn_sha256"] != md["grade_fcn_sha256"]
            or md["qualification"]["input_sha256"] != md["input_identity"]["digest"]
            or md["input_identity"].get("version") != 2
            or hashes["implementations"] != sha256_json({e: d["sha256"] for e, d in md["envs"].items()})
            or hashes["opening_time"] != sha256_json(md["start_time"])
            or hashes["schema_exporter_version"] != sha256_json(md["schema_exporter_version"])
            or hashes["opening"] != sha256_json(md["initial_state"])
            or hashes["query"] != sha256_json(row["prompt"][-1]["content"])):
        raise ValueError(f"Task/grade identity mismatch: {row['id']}")
    return hashes["tools"] == sha256_json(tools)


def checked_tools(row, manager, orders=None):
    md = row["metadata"]
    original = manager.filter_tools(list(md["envs"]), exporter_version=md["schema_exporter_version"])
    if validate_task(row, original):
        return original, "exact"
    try:
        return pinned_menu(original, md, archived_orders=orders), "restored_enum_order"
    except MenuMismatch:
        return original, "tool_identity_mismatch"


def execute_frozen_calls(manager, tools, initial, calls):
    trace = StepTrace(initial)
    session = uuid.uuid4().hex
    clients = {}
    invalid = []
    actual = dict(initial)
    try:
        for i, event in enumerate(calls):
            name, args = event["name"], event["arguments"]
            if sft.validate_tool_args_against_schema(name, args, tools):
                invalid.append(i)
            if name not in tools:
                trace.append()
                result = f"Unknown function '{name}'. Available tools: {sorted(tools)}"
            else:
                env = manager.resolve_server(name)
                if env not in clients:
                    clients[env] = f"{env}-{session}"
                    manager.get_or_create_client(clients[env], initial[env])
                    trace.check_opening(env, manager.get_config(clients[env]))
                client = clients[env]
                result = manager.call_tool(client, name, args)
                state = manager.get_config(client)
                actual[env] = state
                trace.append(env, state)
            if result != event["result"]:
                return {"status": "observation_mismatch", "call": i, "tool": name}
    finally:
        for client in clients.values():
            manager.close_client(client)
    return dict(status="exact", trace=trace, actual=actual, invalid=invalid)


def _time_worker(code, payload, fast):
    start = time.perf_counter()
    try:
        result = in_worker(dict(code=code, **payload, fast_prefix=fast))
    except subprocess.TimeoutExpired:
        result = {"status": "timeout"}
    return result, round(time.perf_counter() - start, 5)


def grade_drift(report, attempt):
    """A failed hard gate can hide changed delivery facts behind an unchanged zero."""
    logged = attempt.get("grade_report")
    actual = report.to_dict()
    fields = []
    if isinstance(logged, dict):
        for field in sorted(logged.keys() | actual.keys()):
            if (field not in logged or field not in actual or
                    sha256_json(logged[field], strict=True) != sha256_json(actual[field], strict=True)):
                fields.append(field)
    else:
        fields.append("missing_grade_report")
    if attempt.get("delivery") != actual.get("delivery") and "delivery" not in fields:
        fields.append("delivery")
    return fields


def read_context(row, attempt, tools, n_calls, share):
    actions = [m for m in attempt["messages"][len(row["prompt"]):]
               if m["role"] == "assistant" and m.get("tool_calls")]
    turns = [i for i, m in enumerate(actions) for _ in m["tool_calls"]]
    if len(turns) != n_calls:
        return None
    return dict(share=share, known=mentioned_ids(json.dumps([row["prompt"], tools], ensure_ascii=False)),
                actions=[mentioned_ids(json.dumps(m, ensure_ascii=False)) for m in actions], turns=turns)


def replay(row, attempt, manager, tools, grade, link_share=0.0, *, worker=False, legacy_assertion=False,
           compare_prefix=False):
    md = row["metadata"]
    initial = md["initial_state"]
    traj = attempt["executed_trajectory"]
    events = normalize_trajectory(traj)
    calls = [e for e in events if e["name"] != FINAL_REPLY]
    rounds = [turn for turn, msg in enumerate(traj) if msg["role"] == "assistant"
              for _ in msg.get("tools", [])]
    if (len(calls) != len(rounds) or len(calls) != attempt["tool_calls"]
            or attempt["messages"][:len(row["prompt"])] != row["prompt"]):
        return {"status": "source_mismatch"}
    executed = execute_frozen_calls(manager, tools, initial, calls)
    if executed["status"] != "exact":
        return executed
    trace, actual, invalid = executed["trace"], executed["actual"], executed["invalid"]

    report = grade.evaluate(traj, initial, actual, include_final_reply=True)
    drift = grade_drift(report, attempt)
    if (drift or report.error or report.success != attempt["success"]
            or report.reward != attempt["reward"] or report.shaped_reward != attempt["shaped_reward"]
            or report.failed_constraint_ids != attempt["failed_constraints"]
            or report.failed_subgoal_ids != attempt["failed_subgoals"]
            or report.collateral.get("passed", True) != attempt["collateral_passed"]):
        return {"status": "grade_mismatch", "new_success": report.success, "new_reward": report.reward,
                "report_drift": drift,
                "delivery_changed": report.delivery.get("passed") != (attempt.get("delivery") or {}).get("passed")}
    info = dict(status="verified", state_sha256=sha256_json(actual, strict=True), invalid=invalid,
                grade_report_sha256=sha256_json(report.to_dict(), strict=True),
                trajectory_sha256=sha256_json(traj, strict=True),
                actions_sha256=sha256_json([(e["name"], e["arguments"]) for e in calls], strict=True),
                n_calls=len(calls), delta_bytes=trace.nbytes)
    if trace.error:
        return dict(info, step_status=trace.error)
    links = routes(calls, trace.updates, rounds, json.dumps(row["prompt"], ensure_ascii=False))
    changes = [i for i, u in enumerate(trace.updates) if u is not None]
    info.update(links, changes=changes, delivery=bool(report.delivery), subgoals=len(report.subgoals))
    if attempt["termination_reason"] != "completed":
        return dict(info, step_status="truncated")
    context = None
    if link_share:
        context = read_context(row, attempt, tools, len(calls), link_share)
        if context is None:
            return dict(info, step_status="unaligned")
    payload = dict(initial=initial, final=actual, trajectory=traj, updates=trace.updates,
                   expected=dict(coarse_reward=report.reward, shaped_reward=report.shaped_reward,
                                 success=report.success, grade_report_sha256=info["grade_report_sha256"]),
                   shaped=True, link_context=context, blocked=invalid,
                   legacy_assertion=legacy_assertion)
    if compare_prefix:
        # Interleave the two implementations on precisely the same frozen
        # inputs and CPU. A timeout isn't agreement, even if both time out.
        first = bool(int(info["trajectory_sha256"][0], 16) % 2)
        runs = {fast: _time_worker(md["grade_fcn"], payload, fast) for fast in (first, not first)}
        result, seconds = runs[True]
        reference, ref_seconds = runs[False]
        comparable = "timeout" not in (result["status"], reference["status"])
        info["prefix_control"] = dict(seconds=ref_seconds, status=reference["status"], fast_first=first,
                                      equal=result == reference if comparable else None)
    elif worker:
        result, seconds = _time_worker(md["grade_fcn"], payload, True)
    else:
        start = time.perf_counter()
        result = compute_credit(grade, **payload)
        seconds = round(time.perf_counter() - start, 5)
    info.update(step_status=result.pop("status"), step_seconds=seconds)
    if info["step_status"] == "ok":
        info.update({k: result[k] for k in ("mass", "initial", "read_gain", "final_gain",
                                           "direct_read_gain", "links", "eligible", "row_splits", "protected_writes")})
        info["positive"] = [(i, calls[i]["name"] if i < len(calls) else FINAL_REPLY, g)
                            for i, g in enumerate(result["gains"]) if g > 1e-9]
    return info


def audit(source, out, limit=0, *, link_share=0.0, shard=0, shards=1, orders=None, selected=None,
          worker=False, pairs=None, legacy_assertion=False, compare_prefix=False):
    if compare_prefix and not worker:
        raise ValueError("Paired prefix timing requires isolated workers")
    if pairs is not None:
        selected = {tid for tid, _ in pairs}
    os.environ["TOOLAGENT_ROOT"] = str(source.resolve().parent)
    tasks = {}
    for idx, row in enumerate(rows(source)):
        if idx % shards != shard or (selected is not None and row["id"] not in selected):
            continue
        if row["id"] in tasks:
            raise ValueError(f"Duplicate task: {row['id']}")
        tasks[row["id"]] = row
    if not tasks:
        return
    counts, seen = Counter(), set()
    grouped = {}
    for a in rows(source.parent / "attempts_k8.jsonl"):
        if a["task_id"] not in tasks:
            if shards > 1 or selected is not None:
                continue
            raise ValueError("Unmatched teacher attempt")
        if a["termination_reason"] in {"api_error", "runner_error"} or a.get("error"):
            counts["infrastructure"] += 1
            continue
        if pairs is not None and (a["task_id"], a["replicate"]) not in pairs:
            continue
        grouped.setdefault(a["task_id"], []).append(a)
    with out.open("x") as target:
        last = None
        for a in (item for group in grouped.values() for item in group):
            term = a["termination_reason"]
            tid, rep = a["task_id"], a["replicate"]
            if (tid, rep) in seen or tid not in tasks:
                raise ValueError(f"Unmatched or repeated: {tid}/{rep}")
            seen.add((tid, rep))
            row = tasks[tid]
            md = row["metadata"]
            if tid != last:
                manager = get_snapshot_tool_manager(md["envs"])
                tools, menu_status = checked_tools(row, manager, orders)
                schemas = {t["function"]["name"]: t for t in tools}
                grade = compile_grade_fcn(md["grade_fcn"], execution_timeout=GRADE_TIMEOUT)
                last = tid
            item = (replay(row, a, manager, schemas, grade, link_share, worker=worker,
                           legacy_assertion=legacy_assertion, compare_prefix=compare_prefix)
                    if menu_status != "tool_identity_mismatch"
                    else {"status": "tool_identity_mismatch"})
            item["credit_version"] = "assertion-v1" if legacy_assertion else STEP_CREDIT_VERSION
            if worker:
                item["isolated_worker"] = True
            item.update(link_share=link_share, menu_status=menu_status)
            item.update(task_id=tid, rep=rep, term=term, coarse=a["reward"], shaped=a["shaped_reward"],
                        success=a["success"], collateral=a["collateral_passed"], usage=a["usage"],
                        missed=len(a["failed_subgoals"]), constraints=len(a["failed_constraints"]),
                        difficulty=a["difficulty"], ecosystem=a["ecosystem"],
                        tools_sha256=md["input_identity"]["component_hashes"]["tools"],
                        input_sha256=md["input_identity"]["digest"],
                        **{k: md[k] for k in ("phase_id", "family_id", "split_group", "variant_id",
                                               "base_world_sha256", "grade_fcn_sha256") if md.get(k)})
            counts[item["status"]] += 1
            counts[item.get("step_status", "not_scored")] += 1
            target.write(json.dumps(item, allow_nan=False) + "\n")
            if len(seen) % 200 == 0:
                print(source.parent.name, len(seen), dict(counts), flush=True)
                target.flush()
            if limit and len(seen) >= limit:
                break
    print(source.parent.name, len(seen), dict(counts), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--link-share", type=float, default=0)
    parser.add_argument("--slurm-shard", action="store_true")
    parser.add_argument("--shard-tasks", action="store_true")
    parser.add_argument("--orders", type=Path, help="Frozen enum permutations indexed by full menu SHA-256")
    parser.add_argument("--worker", action="store_true", help="Use the real isolated worker including its deadline")
    parser.add_argument("--compare-prefix", action="store_true",
                        help="With --worker, time the original and optimized prefix copies in alternating order")
    parser.add_argument("--legacy-assertion", action="store_true",
                        help="Diagnostic only: reproduce the old last-action bias before record protection")
    subset = parser.add_mutually_exclusive_group()
    subset.add_argument("--task-ids", type=Path, help="JSONL subset with task_id, e.g. an audit quarantine")
    subset.add_argument("--pairs", type=Path, help="JSONL subset with task_id and rep, e.g. one per prompt")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    inputs = args.inputs
    if args.slurm_shard and args.shard_tasks:
        parser.error("Shard by bundle or task, not both")
    if not 0 <= args.link_share <= .25:
        parser.error("Invalid transfer share")
    shard, shards = 0, 1
    if args.slurm_shard:
        inputs = inputs[int(os.environ["SLURM_PROCID"])::int(os.environ["SLURM_NTASKS"])]
    if args.shard_tasks:
        shard, shards = int(os.environ["SLURM_PROCID"]), int(os.environ["SLURM_NTASKS"])
    orders = json.loads(args.orders.read_text()) if args.orders else None
    selected = {x["task_id"] for x in rows(args.task_ids)} if args.task_ids else None
    pairs = {(x["task_id"], x["rep"]) for x in rows(args.pairs)} if args.pairs else None
    for source in inputs:
        audit(source, args.out / f"{source.parent.name}.{shard}.jsonl", args.limit,
              link_share=args.link_share, shard=shard, shards=shards, orders=orders, selected=selected,
              worker=args.worker, pairs=pairs, legacy_assertion=args.legacy_assertion, compare_prefix=args.compare_prefix)

"""Test the sufficiency of the supervised actions, not teacher-forced accuracy.

Never send a request to a model. Keep later arguments and the visible answer
fixed, but execute on a fresh world, recomputing every observation. The sibling
counterfactual is diagnostic only: it must never unmask an old training row.
"""
from __future__ import annotations

import argparse
from collections import deque
import json
import os
from pathlib import Path

from scripts.analysis.audit_write_ablation import run_fixed
from scripts.analysis.replay_teacher_credit import checked_tools
from scripts.analysis.sft_coverage import rows
from scripts.sft.build_teacher_sft import current_phase_start
from scripts.sft.plan_teacher import write
from scripts.sft.prepare_curriculum import calls_of, identity, index
from scripts.sft.verify_curriculum_views import digest
from src.rewards.grade_runtime import GRADE_TIMEOUT, compile_grade_fcn
from src.rewards.step_credit import mentioned_ids, object_ids
from src.tools.tool_manager import get_snapshot_tool_manager
from src.utils.hashing import sha256_json
from src.utils.qwen_tool_serialization import visible_final
from src.utils.tool_result import is_error_tool_response
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


def signature(value):
    return sha256_json(value, strict=True)


def masked_sources(row, masked, failed):
    """Find uses of IDs disclosed only in a masked, successful observation.

    Count exact structured IDs in arguments and recognizable IDs in the
    visible reply. Ignore novel IDs with no witness; this is a lower bound,
    not a general hallucination detector. Assistant guesses are not sources.
    """
    messages = row["messages"]
    start = current_phase_start(messages)
    public = json.dumps([messages[:start], row["tools"]], ensure_ascii=False)
    masked, failed = set(masked), set(failed)
    calls = calls_of(messages)
    pending = deque()
    visible, hidden, used, lost = [], {}, set(), []
    count = 0

    def unsupported(value):
        return value in hidden and value not in public and not any(value in text for text in visible)

    for i, msg in enumerate(messages[start:], start):
        if msg["role"] == "tool_call":
            pos, fn = calls[count]
            if pos != i:
                raise ValueError("Call positions changed")
            if count not in masked:
                args = object_ids(fn["arguments"])
                for value in sorted(args - used):
                    if unsupported(value):
                        lost.append((hidden[value], count))
                used.update(args)
            pending.append(count)
            count += 1
        elif msg["role"] == "tool_response":
            if not pending:
                raise ValueError("Unmatched tool observation")
            j = pending.popleft()
            if j in failed:
                continue
            text = msg["content"]
            if j not in masked:
                visible.append(text)
                continue
            try:
                values = object_ids(json.loads(text))
            except ValueError:
                continue
            for value in values:
                hidden.setdefault(value, j)
    if pending or count != len(calls) or messages[-1]["role"] != "assistant":
        raise ValueError("Incomplete source trace")
    reply, complete = visible_final(messages[-1]["content"])
    if not complete:
        raise ValueError("Unclosed final reply")
    terminal = [hidden[v] for v in mentioned_ids(reply) if unsupported(v)]
    return lost, terminal


def plan(directory, receipts, *, source_holds=None):
    summary = json.loads((directory / "summary.json").read_text())
    for name in ("pool.jsonl", "admitted.jsonl"):
        if not summary["double_replay"] or digest(directory / name) != summary["sha256"][name]:
            raise ValueError("Need an unchanged double-replay pool")
    manifest = index([directory / "admitted.jsonl"])
    for row in rows(directory / "pool.jsonl"):
        md = row["metadata"]
        key = identity(md)
        record = manifest.pop(key)
        receipt = receipts[key]
        calls = calls_of(row["messages"])
        actions = [(c["name"], c["arguments"]) for _, c in calls]
        masked = [j for j, (i, _) in enumerate(calls) if row["messages"][i].get("loss") is False]
        if (signature(row) != record["row_sha256"] or signature(actions) != receipt["actions_sha256"]
                or receipt["status"] != "verified" or receipt["success"] is not True or receipt["invalid"]
                or receipt["term"] != "completed" or len(calls) != receipt["n_calls"]
                or any(receipt[f] != md[f] for f in ("input_sha256", "trajectory_sha256", "grade_fcn_sha256"))
                or any(receipt[f] != record[f] for f in ("actions_sha256", "state_sha256"))
                or set(receipt["failed"]) - set(masked)):
            raise ValueError("Changed replay or supervised failure")
        if source_holds is not None and masked:
            lost, terminal = masked_sources(row, masked, receipt["failed"])
            if lost or terminal:
                source_holds[key] = {"arguments": lost, "terminal": terminal}
        fields = ("task_id", "rep", "input_sha256", "grade_fcn_sha256", "tools_sha256", "trajectory_sha256",
                  "actions_sha256", "state_sha256", "grade_report_sha256", "changes", "failed", "n_calls")
        yield dict({k: receipt[k] for k in fields}, row_sha256=record["row_sha256"], masked=masked,
                   hidden_changes=sorted(set(masked) & set(receipt["changes"])),
                   hidden_positive=sorted(i for i, _, v in receipt["positive"] if i in masked and v > 0))
    if manifest:
        raise ValueError("Incomplete pool")


def projections(trajectory, record):
    """Never select earlier history or an unrelated masked repeat."""
    events = normalize_trajectory(trajectory)
    n = record["n_calls"]
    if (len(events) != n + 1 or events[-1]["name"] != FINAL_REPLY
            or signature([(e["name"], e["arguments"]) for e in events[:-1]]) != record["actions_sha256"]):
        raise ValueError("Action or answer mismatch")
    masked = set(record["masked"])
    # Older masks can conservatively exclude a failed *business record*. Never
    # re-enable it as a sibling on the basis of the newer classifier alone.
    failed = set(record["failed"])
    errors = {i for i, e in enumerate(events[:-1]) if not e["ok"] or is_error_tool_response(e["result"])}
    if (errors - failed or failed - masked or masked - set(range(n))
            or len(masked) != len(record["masked"])):
        raise ValueError("Failure/mask mismatch")
    for i in failed - errors:
        obj = events[i]["result"]
        obj = json.loads(obj) if isinstance(obj, str) else obj
        if not isinstance(obj, dict) or str(obj.get("status", "")).strip().lower() != "failed":
            raise ValueError("Unknown historical mask reason")
    siblings = set()
    start = 0
    for message in trajectory:
        if message["role"] != "assistant" or not message.get("tools"):
            continue
        end = start + len(message["tools"])
        group = set(range(start, end))
        if masked & group and group - masked:
            raise ValueError("Partial parallel mask")
        if group & failed:
            siblings.update(group - failed)
        start = end
    if start != n:
        raise ValueError("Assistant batches do not cover all calls")
    return events, sorted(siblings)


def evaluate_path(manager, grade, initial, events, omitted, record):
    kept = [e for i, e in enumerate(events) if i not in omitted]
    report, world, changed, errors = run_fixed(manager, grade, initial, kept)
    state = signature(world)
    evidence = signature(report.to_dict()) if not report.error else None
    return dict(omitted=sorted(omitted), changed_observations=changed, new_errors=errors,
                state_sha256=state, grade_report_sha256=evidence, success=bool(report.success and not report.error),
                same_state=state == record["state_sha256"], same_report=evidence == record["grade_report_sha256"],
                grader_error=bool(report.error))


def equivalent(result):
    return (result["success"] is True and result["grader_error"] is False
            and result["same_state"] is True and result["same_report"] is True
            and result["changed_observations"] == result["new_errors"] == 0)


def audit_task(row, attempt, record, orders):
    md = row["metadata"]
    manager = get_snapshot_tool_manager(md["envs"])
    tools, status = checked_tools(row, manager, orders)
    trajectory = attempt["executed_trajectory"]
    if (status == "tool_identity_mismatch" or sha256_json(tools) != record["tools_sha256"]
            or record["input_sha256"] != md["input_identity"]["digest"]
            or record["grade_fcn_sha256"] != md["grade_fcn_sha256"]
            or record["trajectory_sha256"] != signature(trajectory)):
        raise ValueError("Input, grader, tool menu or trajectory mismatch")
    events, siblings = projections(trajectory, record)
    grade = compile_grade_fcn(md["grade_fcn"], execution_timeout=GRADE_TIMEOUT)

    def run(omit):
        return evaluate_path(manager, grade, md["initial_state"], events, omit, record)

    base = run(set())
    if not equivalent(base):
        raise ValueError("Factual replay no longer matches the original evidence")
    masked = set(record["masked"])
    labels = run(masked) if masked else base
    restored = run(masked - set(siblings)) if siblings else labels
    return dict(**record, siblings=siblings, labels=labels, with_siblings=restored)


def source_attempts(sources, records, shard, shards):
    if not 0 <= shard < shards:
        raise ValueError("Invalid shard")
    tasks = set(sorted({k[0] for k in records})[shard::shards])
    pending = {k for k in records if k[0] in tasks}
    for source in sources:
        os.environ["TOOLAGENT_ROOT"] = str(source.resolve().parent)
        selected = {r["id"]: r for r in rows(source) if r["id"] in tasks}
        for attempt in rows(source.parent / "attempts_k8.jsonl"):
            key = attempt["task_id"], attempt["replicate"]
            if key not in pending or key[0] not in selected or attempt.get("error") or not attempt.get("success"):
                continue
            yield selected[key[0]], attempt, records[key]
            pending.remove(key)
    if pending:
        raise ValueError(f"Missing {len(pending)} factual attempts")


def audit(sources, records, orders, shard, shards):
    for row, attempt, record in source_attempts(sources, records, shard, shards):
        yield audit_task(row, attempt, record, orders)


def approved_keys(directory, receipts, paths, *, source_holds=None):
    """Recompute the plan; a partial, stale or extra receipt must never widen admission."""
    checked = index(paths)
    keep = set()
    for expected in plan(directory, receipts, source_holds=source_holds):
        key = identity(expected)
        row = checked.pop(key, None)
        if (not row or any(row.get(k) != v for k, v in expected.items())
                or row["labels"]["omitted"] != expected["masked"]):
            raise ValueError("Missing or mismatched supervision receipt")
        result = row["labels"]
        if equivalent(result) and not expected["hidden_changes"]:
            if any(result[k] != expected[k] for k in ("state_sha256", "grade_report_sha256")):
                raise ValueError("Unbound label replay")
            keep.add(key)
    if checked or not keep:
        raise ValueError("Unmatched or empty supervision selection")
    return keep


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("plan")
    build.add_argument("directory", type=Path)
    build.add_argument("--replay", type=Path, required=True)
    run = sub.add_parser("audit")
    run.add_argument("sources", nargs="+", type=Path)
    run.add_argument("--plan", type=Path, required=True)
    run.add_argument("--orders", type=Path, required=True)
    run.add_argument("--shard", type=int, default=0)
    run.add_argument("--shards", type=int, default=1)
    for command in (build, run):
        command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "plan":
        write(args.out, plan(args.directory, index([args.replay])))
    else:
        write(args.out, audit(args.sources, index([args.plan]), json.loads(args.orders.read_text()),
                              args.shard, args.shards))

"""Check executable reference routes, including tasks no teacher solved.

Run only on trusted frozen exports and their original construction archives.
No model calls. References are audit witnesses, never appended to SFT or RL.
Only counts and digests leave the process; a successful replay is not proof
that a solver could discover the same inputs from the public interface.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path

from scripts.analysis.replay_teacher_credit import checked_tools, execute_frozen_calls
from scripts.analysis.sft_coverage import rows
from src.gen.grade_gen.helpers import _gg_added, _gg_touched
from src.rewards.grade_runtime import GRADE_TIMEOUT, compile_grade_fcn
from src.rewards.step_credit import mentioned_ids, object_ids
from src.tools.tool_manager import get_snapshot_tool_manager
from src.utils.hashing import sha256_json
from src.utils.tool_result import is_error_tool_response
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


def visibility(trajectory, wanted, shown=""):
    """First public result before first use; a sibling call cannot see that result."""
    unknown = wanted - set(mentioned_ids(shown))
    used, found = set(), set()
    for message in trajectory:
        if message["role"] == "assistant":
            for call in message.get("tools") or ():
                args = call["arguments"]
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        continue
                used.update(unknown & object_ids(args))
        elif message["role"] == "tool":
            for reply in message.get("tools") or ():
                value = reply.get("result")
                if value is None or is_error_tool_response(value):
                    continue
                text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
                seen = (unknown - used).intersection(mentioned_ids(text))
                found.update(seen)
                unknown -= seen
    return used, found


def family_contract(md, construction, folder):
    """A variant name is not a contract. Join two independent archive records."""
    family = construction.get("family")
    if not family and not any(md.get(k) for k in ("family_id", "variant_id", "expected_action_mode")):
        return {}
    if not family or not md.get("variant_id"):
        raise ValueError("Missing family identity")
    root = folder.parent
    manifest = json.loads((root.parent / "family.json").read_bytes())
    variants = [v for v in manifest["variants"] if v["variant_id"] == md["variant_id"]]
    if len(variants) != 1:
        raise ValueError("Missing or duplicate family variant")
    variant = variants[0]
    match = ("family_id", "split_group", "variant_id", "archetype", "base_world_sha256")
    mode = variant["expected_action_mode"]
    if (not mode or family.get("expected_action_mode") != mode or md.get("expected_action_mode", mode) != mode
            or any(not md.get(k) or not md[k] == variant.get(k) == family.get(k) for k in match)
            or any(variant[k] != manifest[k] for k in ("family_id", "split_group"))
            or any(variant.get(k) != family[k] for k in family)
            or not variant.get("folder") or Path(variant["folder"]).resolve() != root.resolve()):
        raise ValueError("Family contract mismatch")
    return dict(expected_action_mode=mode, mode_recovered="expected_action_mode" not in md,
                family_sha256=sha256_json(family, strict=True), **{k: md[k] for k in match})


def original_join(row, folder):
    task = json.loads((folder / "task.json").read_bytes())
    construction = json.loads((folder / "construction.json").read_bytes())["construction"]
    best = task["best_task"]
    ref = best["reference"]
    md = row["metadata"]
    hashes = md["input_identity"]["component_hashes"]
    events = normalize_trajectory(ref["trajectory"])
    if not events or events[-1]["name"] != FINAL_REPLY:
        return None, "incomplete_reference"
    calls = [{k: e[k] for k in ("name", "arguments")} for e in events[:-1]]
    if (hashlib.sha256(md["grade_fcn"].encode()).hexdigest() != md["grade_fcn_sha256"]
            or md["input_identity"] != construction["input_identity"]
            or md["qualification"] != construction["qualification"]
            or not best["grade_trustworthy"] or ref["tool_calls"] != len(calls)
            or hashes["tool_calls"] != sha256_json(construction["tool_calls"])
            or sha256_json(row["label"]["ground_truth"], strict=True) != sha256_json(calls, strict=True)
            or sha256_json(md["final_state"], strict=True) != sha256_json(ref["final_state"], strict=True)
            or (construction.get("reference_reply") or "").strip() != events[-1]["result"]):
        return None, "construction_mismatch"
    return (ref, family_contract(md, construction, folder)), None


def check(row, folder, orders):
    joined, error = original_join(row, folder)
    if error:
        return {"status": error}, set()
    ref, family = joined
    md = row["metadata"]
    manager = get_snapshot_tool_manager(md["envs"])
    tools, menu = checked_tools(row, manager, orders)
    if menu == "tool_identity_mismatch":
        return {"status": menu}, set()
    calls = normalize_trajectory(ref["trajectory"])[:-1]
    schemas = {x["function"]["name"]: x for x in tools}
    replay = execute_frozen_calls(manager, schemas, md["initial_state"], calls)
    if replay["status"] != "exact":
        return {"status": replay["status"], "stop": replay["call"]}, set()
    actual = replay["actual"]
    digest = sha256_json(actual, strict=True)
    if digest != sha256_json(md["final_state"], strict=True):
        return {"status": "final_state_drift"}, set()
    grader = compile_grade_fcn(md["grade_fcn"], execution_timeout=GRADE_TIMEOUT)
    report = grader.evaluate(ref["trajectory"], md["initial_state"], actual, include_final_reply=True)
    if report.error:
        return {"status": "grader_error"}, set()
    # A deliberately narrow ID heuristic. Dates and pure numbers do not
    # count. A reference can use a derivable or independently guessable ID.
    wanted = object_ids([e["arguments"] for e in calls]) & object_ids(md["initial_state"])
    shown = json.dumps([row["prompt"], tools], ensure_ascii=False)
    unseen, _ = visibility(ref["trajectory"], wanted, shown)
    trace = replay["trace"]
    record_changes = sum(len(rows) for diff in (_gg_touched, _gg_added)
                         for tables in diff(md["initial_state"], actual).values() for rows in tables.values())
    return dict(status="verified", final_sha256=digest, steps=len(calls), invalid=len(replay["invalid"]),
                **family, trace_error=trace.error, changed_calls=sum(map(bool, trace.updates)) if not trace.error else None,
                final_changed=digest != sha256_json(md["initial_state"], strict=True), changed_records=record_changes,
                state=report.state_success, delivery=bool(report.delivery), success=report.success,
                constraints=len(report.failed_constraint_ids), missing=len(report.failed_subgoal_ids),
                collateral=report.collateral.get("passed", True), reference_ids=len(wanted),
                unseen_ids=len(unseen), teacher_found=0), unseen


def audit(path, originals, orders):
    os.environ["TOOLAGENT_ROOT"] = str(path.resolve().parent)
    records, suspects = {}, {}
    for row in rows(path):
        tid = row["id"]
        if tid in records:
            raise ValueError("Duplicate reference task")
        md = row["metadata"]
        folder = originals.get(md["grade_fcn_sha256"])
        if folder is None:
            result, unseen = dict(status="missing_archive"), set()
        else:
            result, unseen = check(row, folder, orders)
        records[tid] = dict(task_id=tid, difficulty=md["difficulty"]["level"],
                            input_sha256=md["input_identity"]["digest"], grade_fcn_sha256=md["grade_fcn_sha256"],
                            **result)
        if unseen:
            suspects[tid] = unseen
    for item in rows(path.parent / "attempts_k8.jsonl"):
        tid = item["task_id"]
        if (not suspects.get(tid) or item.get("error")
                or item["termination_reason"] in ("runner_error", "api_error")):
            continue
        _, found = visibility(item["executed_trajectory"], suspects[tid])
        records[tid]["teacher_found"] += len(found)
        suspects[tid] -= found
    return records.values()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--roots", nargs="+", type=Path, required=True)
    parser.add_argument("--orders", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--slurm-shard", action="store_true")
    args = parser.parse_args()
    originals = {}
    for root in args.roots:
        for pattern in ("*/*/phase_*/reward.py", "*/*/variant_*/phase_*/reward.py"):
            for path in root.glob(pattern):
                key = hashlib.sha256(path.read_bytes()).hexdigest()
                if key in originals:
                    raise ValueError(f"Duplicate original grader: {key}")
                originals[key] = path.parent
    args.out.mkdir(parents=True, exist_ok=True)
    orders = json.loads(args.orders.read_text())
    sources = args.inputs
    if args.slurm_shard:
        sources = sources[int(os.environ["SLURM_PROCID"])::int(os.environ["SLURM_NTASKS"])]
    for path in sources:
        counts = Counter()
        with (args.out / path.name).open("x") as out:
            for item in audit(path, originals, orders):
                counts[item["status"]] += 1
                out.write(json.dumps(item, sort_keys=True, allow_nan=False) + "\n")
        print(path.name, counts, flush=True)


if __name__ == "__main__":
    main()

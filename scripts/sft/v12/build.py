"""On HPC4, compare both executions before admitting any Swift candidates."""

import hashlib
import json
import os
import sys
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

from scripts.analysis.replay_teacher_credit import (
    GRADE_TIMEOUT,
    checked_tools,
    compile_grade_fcn,
    get_snapshot_tool_manager,
    grade_drift,
    normalize_trajectory,
    sft,
    sha256_json,
)
from scripts.sft.preflight_teacher import matches_evidence
from src.tools.frozen_menu import menu_order
from src.tools.v12.compact import VERSION, CompactManager, activate
from src.utils.tool_result import is_error_tool_response

from .freeze import OLD, dump, read


def digest(v):
    return sha256_json(v, strict=True)


def execute(manager, initial, traj):
    state = dict(initial)
    clients = {}
    try:
        for event in normalize_trajectory(traj)[:-1]:
            name = event["name"]
            env = manager.resolve_server(name)
            if env not in clients:
                clients[env] = env + "-v12"
                manager.get_or_create_client(clients[env], initial[env])
            result = manager.call_tool(clients[env], name, event["arguments"])
            if "missing" in result and "required positional argument" in result:
                return "missing"
            if result != event["result"]:
                return "observation"
        for env, client in clients.items():
            state[env] = manager.get_config(client)
        return state
    finally:
        for client in clients.values():
            manager.close_client(client)


def classify(events):
    errors = [i for i, e in enumerate(events) if is_error_tool_response(e["result"])]
    if len(errors) > 1:
        return "multi_error"
    pairs = Counter(digest([e["name"], e["arguments"], e["result"]]) for e in events)
    if max(pairs.values(), default=0) >= 3:
        return "loop"
    if not errors:
        return "clean"
    (i,) = errors
    bad = events[i]
    # Demand an observable repair rather than a successful but unrelated ending.
    if any(
        e["name"] == bad["name"] and e["arguments"] != bad["arguments"]
        for e in events[i + 1 :]
    ):
        return "recovery"
    return "unresolved"


def candidate(row, a, view, schemas, grade, info):
    if not matches_evidence(row["prompt"], a):
        return "evidence"
    orig = a["executed_trajectory"]
    traj = deepcopy(orig)
    stripped = 0
    for msg in traj:
        if msg["role"] != "assistant":
            continue
        for fn in msg.get("tools", []):
            raw = fn["arguments"]
            args = sft.loads_strict(raw) if isinstance(raw, str) else raw
            if fn["name"] not in schemas:
                return "unknown"
            obj = view.compact(fn["name"], args)
            if obj != args:
                stripped += len(args) - len(obj)
                fn["arguments"] = (
                    json.dumps(obj, ensure_ascii=False) if isinstance(raw, str) else obj
                )
    events = normalize_trajectory(traj)[:-1]
    kind = classify(events)
    if kind not in ("clean", "recovery"):
        return kind
    messages = deepcopy(a["messages"])
    view.history(messages)
    ms = sft.openai_to_swift_messages(messages)
    for msg in ms:
        if msg["role"] != "tool_call":
            continue
        fn = sft.loads_strict(msg["content"])
        args = fn["arguments"]
        if any(x is None for x in sft._leaves(args)):
            return "null"
        if sft.validate_tool_args_against_schema(fn["name"], args, schemas):
            return "schema"
    if sft.mask_call_batches(ms)["adjacent_duplicate_pairs"]:
        return "duplicate"
    audit = sft.audit_swift_row(row["id"], ms, schemas)
    if not audit["passed"] or not audit["has_think"]:
        return "format"
    initial = row["metadata"]["initial_state"]
    old = execute(view.original, initial, orig)
    if isinstance(old, str):
        return "original_" + old
    new = execute(view, initial, traj)
    if isinstance(new, str):
        return "compact_" + new
    if digest(old) != digest(new):
        return "state"
    for tag, path, state in [("orig", orig, old), ("new", traj, new)]:
        report = grade.evaluate(path, initial, state, include_final_reply=True)
        drift = grade_drift(report, a)
        if drift or not report.success or report.error or report.reward != a["reward"]:
            return tag + "_grade_" + "+".join(drift)
    return {
        "messages": ms,
        "metadata": {
            "task": row["id"],
            "rep": a["replicate"],
            "phase": info["phase"],
            "level": info["level"],
            "batch": info["batch"],
            "kind": kind,
            "stripped": stripped,
            "menu": view.digest,
            "state": digest(new),
            "grade": digest(report.to_dict()),
            "calls": len(events),
            "actions": digest([(e["name"], e["arguments"]) for e in events]),
        },
    }


def run(lock, out, b):
    split = json.loads((lock / "split.json").read_text())
    batch = split["batches"][b]
    path = Path(batch["path"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != batch["sha"]:
        raise ValueError("Input drift")
    os.environ["TOOLAGENT_ROOT"] = str(path.parent.resolve())
    orders = json.loads((OLD / "menu_full.json").read_text())
    attempts = defaultdict(dict)
    count = Counter()
    for a in read(Path(batch["attempts"])):
        count["attempts"] += 1
        if a["task_id"] not in split["train"]:
            count["reserved"] += 1
        elif (
            a["error"]
            or not a["success"]
            or a["termination_reason"] != "completed"
            or not a["collateral_passed"]
        ):
            count["failed"] += 1
        else:
            rep = a["replicate"]
            group = attempts[a["task_id"]]
            if rep in group:
                raise ValueError("Duplicate successful replicate")
            group[rep] = a
    menus = {}
    with (out / f"{b}.jsonl").open("x") as f, (out / f"{b}.rl.jsonl").open("x") as rl:
        for row in read(path):
            t, md = row["id"], row["metadata"]
            if t not in split["train"] and t not in split["dev"]:
                continue
            manager = get_snapshot_tool_manager(md["envs"])
            tools, status = checked_tools(row, manager, orders)
            if status == "tool_identity_mismatch":
                count["menu_mismatch_tasks"] += 1
                count["menu_mismatch"] += len(attempts.pop(t, {}))
                continue
            orig_digest = digest(row)
            view = CompactManager(manager, tools)
            md.update(
                menu_order(tools),
                tool_contract={"version": VERSION, "sha256": view.digest},
            )
            view, _ = activate(manager, tools, md, deepcopy(row["prompt"]))
            menus[view.digest] = view.menu
            print(json.dumps(row, ensure_ascii=False), file=rl)
            if t in split["dev"]:
                continue
            schemas = {v["function"]["name"]: v for v in view.menu}
            grade = compile_grade_fcn(md["grade_fcn"], execution_timeout=GRADE_TIMEOUT)
            for rep, a in sorted(attempts.pop(t, {}).items()):
                try:
                    if a.get("row_sha256") and orig_digest != a["row_sha256"]:
                        count["source_hash"] += 1
                        continue
                    item = candidate(row, a, view, schemas, grade, split["pool"][t])
                except (ValueError, KeyError, TypeError) as e:
                    if not count[type(e).__name__]:
                        print(t, rep, type(e).__name__, str(e)[:90], flush=True)
                    count[type(e).__name__] += 1
                    continue
                if isinstance(item, str):
                    count[item] += 1
                else:
                    count[item["metadata"]["kind"]] += 1
                    print(json.dumps(item, ensure_ascii=False), file=f)
    if attempts:
        raise ValueError("Unmatched attempts")
    print(b, count, flush=True)
    with (out / f"{b}.menus.json").open("x") as f:
        json.dump(menus, f, ensure_ascii=False)
    dump(
        out / f"{b}.stats.json",
        {
            "counts": count,
            "attempts_sha256": hashlib.sha256(
                Path(batch["attempts"]).read_bytes()
            ).hexdigest(),
        },
    )


if __name__ == "__main__":
    lock, out = map(Path, sys.argv[1:3])
    rank, size = (
        int(os.getenv("SLURM_PROCID", "0")),
        int(os.getenv("SLURM_NTASKS", "1")),
    )
    for b in sys.argv[3:][rank::size]:
        run(lock, out, b)

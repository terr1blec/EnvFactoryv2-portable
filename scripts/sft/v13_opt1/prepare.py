"""Opt1: preserve the frozen menu independently of all trajectory targets."""

import json
import os
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

from scripts.sft.v12.build import (
    GRADE_TIMEOUT,
    checked_tools,
    compile_grade_fcn,
    digest,
    execute,
    get_snapshot_tool_manager,
    grade_drift,
    matches_evidence,
    sft,
)
from scripts.sft.v12.freeze import OLD, dump, read
from scripts.sft.v12.native import groups, require
from src.tools.argument_schema import _is_nullable_prop
from src.utils.qwen_tool_serialization import loads_strict, serialize_tool_call
from src.utils.tool_result import is_error_tool_response

O = Path("outputs/sft_v12_20261215")
M = Path("/data/share/mxubh/data/multi_teacher_20261205/sft/train.jsonl")
SPLIT = "7a803fa75248f450876a76e22c212546455b8a8f9fefb7cc5f202814a1e9f732"
MINRUI = "960ce88304ec009fcc989c64ece06c29f0f1c1a6c7ce487436b1c2a869e7dcbf"


def prompts(ms):
    return [
        sha256(m["content"].strip().encode()).hexdigest()
        for m in ms
        if m["role"] == "user"
    ]


def clean(ms, tools, task, phase, rep, batch):
    menu = digest(tools)
    schemas = {t["function"]["name"]: t for t in tools}
    require(len(schemas) == len(tools), "duplicate tools")
    stripped = errors = 0
    actions = []
    for hist, _, cc, rr in groups(ms):
        for call, resp in zip(cc, rr, strict=True):
            fn = loads_strict(call["content"])
            name, args = fn["name"], fn["arguments"]
            if name not in schemas or not isinstance(args, dict):
                return "schema"
            props = schemas[name]["function"]["parameters"].get("properties", {})
            if args.keys() - props.keys():
                return "undeclared_keyword"
            if any(
                isinstance(v, str) and v.strip() == "None" for v in sft._leaves(args)
            ):
                return "literal_None"
            for k, v in list(args.items()):
                if v is None:
                    if not _is_nullable_prop(props[k]):
                        return "null"
                    del args[k]
                    stripped += 1
            if any(v is None for v in sft._leaves(args)):
                return "nested_null"
            if sft.validate_tool_args_against_schema(
                name, args, schemas, allow_omitted_nullable_required=True
            ):
                return "schema"
            call["content"] = serialize_tool_call(name, args)
            if not hist:
                errors += int(is_error_tool_response(resp["content"]))
                actions.append([name, args])
    if errors > 2:
        return "multi_error"
    if sft.mask_call_batches(ms)["adjacent_duplicate_pairs"]:
        return "loop"
    if not sft.has_nonempty_think([m for m in ms if m.get("loss") is not False]):
        return "no_think"
    if not sft.audit_swift_row(task, ms, schemas, allow_omitted_nullable_required=True)[
        "passed"
    ]:
        return "format"
    require(menu == digest(tools), "menu drift")
    return {
        "messages": ms,
        "metadata": {
            "task": task,
            "phase": phase,
            "rep": rep,
            "batch": batch,
            "menu": menu,
            "stripped": stripped,
            "errors": errors,
            "kind": "recovery" if errors else "clean",
            "actions": digest(actions),
            "prompt": prompts(ms)[0],
        },
    }


def save(out, b, menus, stats, sha):
    with (out / f"{b}.menus.json").open("x") as f:
        json.dump(menus, f, ensure_ascii=False)
    dump(out / f"{b}.stats.json", {"counts": stats, "sha256": sha})
    print(b, stats, flush=True)


def external(out, split):
    dev = list(read(O / "locked/development.jsonl"))
    require({r["id"] for r in dev} == set(split["dev"]), "dev IDs")
    protected = {prompts(r["prompt"])[0] for r in dev}
    lives = {split["pool"][t]["life"] for t in split["dev"]}
    dump(
        out / "reserved.json",
        {
            "dev": split["dev"],
            "lives": sorted(lives),
            "prompts": sorted(protected),
            "split_sha256": SPLIT,
            "batches": sorted(split["batches"]),
        },
    )
    menus, stats = {}, Counter()
    h = sha256()
    with (out / "minrui.jsonl").open("x") as f, M.open("rb") as src:
        for i, line in enumerate(src):
            h.update(line)
            r = json.loads(line)
            md, ms = r["metadata"], r["messages"]
            stats["input"] += 1
            if md.get("solver") is None or md["trajectory_source"] == "reference":
                stats["reference"] += 1
                continue
            if not sft.has_nonempty_think(ms):
                stats["no_think"] += 1
                continue
            if md["sft_selection"]["selected_trajectory_reward"] != 1:
                stats["failed"] += 1
                continue
            life = md["lifecycle_id"]
            if life in lives or prompts(ms)[0] in protected:
                stats["dev_filtered"] += 1
                continue
            tools = loads_strict(r["tools"])
            try:
                item = clean(
                    ms, tools, life + ":" + md["phase"], md["phase"], i, "minrui"
                )
            except (ValueError, KeyError, TypeError) as exc:
                item = type(exc).__name__
                if not stats[item]:
                    print(i, item, str(exc)[:80])
            if isinstance(item, str):
                stats[item] += 1
            else:
                m = item["metadata"]
                stats[m["kind"]] += 1
                menus[m["menu"]] = tools
                print(json.dumps(item, ensure_ascii=False, allow_nan=False), file=f)
    require(h.hexdigest() == MINRUI and stats["input"] == 4814, "Minrui drift")
    save(out, "minrui", menus, stats, MINRUI)


def env(out, split, b):
    batch = split["batches"][b]
    path = Path(batch["path"])
    require(sha256(path.read_bytes()).hexdigest() == batch["sha"], "tasks drift")
    os.environ["TOOLAGENT_ROOT"] = str(path.parent.resolve())
    orders = json.loads((OLD / "menu_full.json").read_text())
    # Sidecars contain permutations only; the original task's frozen digest decides.
    for root in (
        O / "pre",
        O / "last",
        O / "optB_full/extra",
        Path("outputs/sft_v13_20261216/delta"),
    ):
        side = root / f"{b}.rl.jsonl"
        if side.exists():
            for r in read(side):
                md = r["metadata"]
                orders[md["input_identity"]["component_hashes"]["tools"]] = {
                    k: md[k] for k in ("tool_enum_order", "tool_union_order")
                }
    attempts = defaultdict(dict)
    menus, stats = {}, Counter()
    source = Path(batch["attempts"])
    for a in read(source):
        stats["input"] += 1
        t = a["task_id"]
        if t in split["dev"]:
            stats["reserved"] += 1
        elif (
            a["error"]
            or not a["success"]
            or a["termination_reason"] != "completed"
            or not a["collateral_passed"]
        ):
            stats["failed"] += 1
        else:
            require(a["replicate"] not in attempts[t], "duplicate attempt")
            attempts[t][a["replicate"]] = a
    with (out / f"{b}.jsonl").open("x") as f:
        for row in read(path):
            t, md = row["id"], row["metadata"]
            if t not in attempts:
                continue
            info = split["pool"][t]
            require(info["batch"] == b, "batch")
            manager = get_snapshot_tool_manager(md["envs"])
            tools, status = checked_tools(row, manager, orders)
            require(status != "tool_identity_mismatch", "menu mismatch " + t)
            menus[digest(tools)] = tools
            grade = compile_grade_fcn(md["grade_fcn"], execution_timeout=GRADE_TIMEOUT)
            orig = digest(row)
            for rep, a in sorted(attempts.pop(t).items()):
                if a.get("row_sha256") and a["row_sha256"] != orig:
                    stats["source_hash"] += 1
                    continue
                if not matches_evidence(row["prompt"], a):
                    stats["evidence"] += 1
                    continue
                try:
                    item = clean(
                        sft.openai_to_swift_messages(a["messages"]),
                        tools,
                        t,
                        info["phase"],
                        rep,
                        b,
                    )
                except (TypeError, ValueError, KeyError) as exc:
                    item = type(exc).__name__
                    if not stats[item]:
                        print(b, t, rep, item, str(exc)[:80])
                if isinstance(item, str):
                    stats[item] += 1
                    continue
                # Only the original executed trace is replayed. Omitted SFT targets
                # are deliberately not a new runtime contract.
                initial, traj = md["initial_state"], a["executed_trajectory"]
                state = execute(manager, initial, traj)
                if isinstance(state, str):
                    stats["replay_" + state] += 1
                    continue
                report = grade.evaluate(traj, initial, state, include_final_reply=True)
                if (
                    grade_drift(report, a)
                    or not report.success
                    or report.error
                    or report.reward != a["reward"]
                ):
                    stats["grade_drift"] += 1
                    continue
                stats[item["metadata"]["kind"]] += 1
                print(json.dumps(item, ensure_ascii=False, allow_nan=False), file=f)
    require(not attempts, "unmatched attempts")
    save(out, b, menus, stats, sha256(source.read_bytes()).hexdigest())


if __name__ == "__main__":
    src = (O / "locked/split.json").read_bytes()
    require(sha256(src).hexdigest() == SPLIT, "split drift")
    split = json.loads(src)
    rank, size = int(os.environ["SLURM_PROCID"]), int(os.environ["SLURM_NTASKS"])
    out = Path(sys.argv[1])
    for b in (sys.argv[2:] or ["minrui", *sorted(split["batches"])])[rank::size]:
        if b == "minrui":
            external(out, split)
        else:
            env(out, split, b)

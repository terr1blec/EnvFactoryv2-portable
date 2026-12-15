"""Select disjoint diagnostic prompts and validate their frozen RL bundle. Never generate responses."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from itertools import combinations
import json
import os
from pathlib import Path

from scripts.analysis.audit_delivery_gaps import disputed_tasks
from scripts.analysis.sft_coverage import rows
from scripts.sft.plan_teacher import index_catalog, keys, write
from scripts.sft.prepare_curriculum import identity, index
from scripts.sft.verify_curriculum_views import digest
from src.utils.hashing import sha256_json


def checked(directory, names):
    summary = json.loads((directory / "summary.json").read_text())
    for name in names:
        if digest(directory / name) != summary["sha256"][name]:
            raise ValueError(f"Changed artifact: {name}")


def select(catalog, reserved, buckets, seed, count):
    """One prompt per known lineage and menu. Evidence of multiple skills is allowed."""
    if count <= 0:
        raise ValueError("Need a positive count per stratum")
    blocked = set().union(*(keys(row) for row in reserved))
    plan = []
    for kind in sorted(buckets, key=lambda k: (len(buckets[k]), k)):
        n = 0
        for tid in sorted(buckets[kind], key=lambda t: sha256_json([seed, kind, t])):
            task = catalog[tid]
            if task["status"] != "ready" or blocked & keys(task):
                continue
            plan.append(dict(task, stratum=kind))
            blocked.update(keys(task))
            n += 1
            if n == count:
                break
        if n != count:
            raise ValueError(f"Only {n} independent {kind} tasks available")
    return sorted(plan, key=lambda r: sha256_json([seed, r["task_id"]]))


def delivery_pairs(views, admitted, receipts, gaps, suspect):
    """Match verified final-only positives to same-world misses. Never splice in a different reply."""
    candidates = defaultdict(list)
    for key, gap in gaps.items():
        r = receipts[key]
        if (r["status"] == "verified" and r["term"] == "completed" and r["delivery"]
                and not r["constraints"] and not r["missed"] and r["collateral"]
                and not r["invalid"] and not r["failed"] and not r["success"]
                and not gap["passed"] and not gap["scope_witness"]):
            candidates[key[0]].append((key, gap))
    for view in views:
        if view["view"] != "delivery" or view["task_id"] in suspect:
            continue
        key = identity(view)
        positive = receipts[key]
        parent = admitted[key]
        if (view["call"] or view["think"] or not view["final"] or not positive["delivery"]
                or positive["status"] != "verified" or positive["term"] != "completed"
                or not positive["success"] or not gaps[key]["passed"]
                or any(positive[k] != parent[k] for k in ("input_sha256", "actions_sha256", "state_sha256"))):
            raise ValueError("Changed delivery evidence")
        if not parent["clean"] or positive["invalid"] or positive["failed"]:
            continue
        matches = []
        for other, gap in sorted(candidates[key[0]]):
            miss = receipts[other]
            if any(positive[k] != miss[k] for k in ("input_sha256", "grade_fcn_sha256", "tools_sha256")):
                raise ValueError("Conflicting delivery task")
            if positive["state_sha256"] == miss["state_sha256"]:
                matches.append(dict(rep=other[1], absent=gap["absent"], shaped=miss["shaped"],
                                    same_actions=positive["actions_sha256"] == miss["actions_sha256"]))
        if matches:
            yield dict(view, difficulty=parent["difficulty"], input_sha256=parent["input_sha256"],
                       state_sha256=parent["state_sha256"], misses=matches)


def plan_probe(catalog, heldout, pool, views, delivery, replay, seed, count):
    checked(pool, ["admitted.jsonl", "repair_review.jsonl"])
    checked(views, ["manifest.jsonl"])
    receipts = index([replay])
    suspect = disputed_tasks(receipts, delivery)
    admitted = index([pool / "admitted.jsonl"])
    strata = {k: set() for k in ("cross_write", "precision", "recovery", "delivery", "hard_near_miss", "saturated")}
    for key, row in admitted.items():
        tid, _ = key
        if (catalog[tid]["input_sha256"] != row["input_sha256"] or not receipts[key]["success"]
                or receipts[key]["actions_sha256"] != row["actions_sha256"]):
            raise ValueError(f"Not the verified task and action: {key}")
        if row["teacher_8_of_8"] and tid not in suspect:
            strata["saturated"].add(tid)
    for item in rows(views / "manifest.jsonl"):
        tid, key = item["task_id"], identity(item)
        if item["view"] != "bridge" and not admitted[key]["teacher_8_of_8"] and tid not in suspect:
            strata[item["view"]].add(tid)
    for item in rows(pool / "repair_review.jsonl"):
        tid = item["task_id"]
        if (item["route"] == "near_miss" and item["verified_siblings"]
                and catalog[tid]["difficulty"] == "hard" and tid not in suspect):
            strata["hard_near_miss"].add(tid)
    plan = select(catalog, heldout, strata, seed, count)
    return plan


def length_pairs(admitted, receipts, suspect):
    """Find real compact successes for inspection, not synthetic shortening or preference labels."""
    clean = defaultdict(list)
    for key, row in admitted.items():
        r = receipts[key]
        if (r["status"] != "verified" or not r["success"] or r["term"] != "completed"
                or any(r[k] != row[k] for k in ("input_sha256", "actions_sha256", "state_sha256"))):
            raise ValueError("Changed length-pair evidence")
        if row["clean"] and not row["action_only"] and key[0] not in suspect:
            clean[key[0]].append(row)
    for tid, candidates in sorted(clean.items()):
        options = []
        for a, b in combinations(sorted(candidates, key=lambda r: (r["labels"], r["rep"])), 2):
            if any(a[k] != b[k] for k in ("input_sha256", "state_sha256", "strategy",
                                         "required_nulls", "cross_write", "precision")):
                continue
            if (not b["think"] or 5 * a["labels"] > 4 * b["labels"] or 10 * a["think"] > 7 * b["think"]
                    or a["tokens"] > b["tokens"]):
                continue
            if any(10 * abs(a[k] - b[k]) > max(a[k], b[k]) for k in ("call", "final")):
                continue
            options.append((a, b))
        if options:
            short, long = max(options, key=lambda pair: pair[1]["labels"] - pair[0]["labels"])
            def member(row):
                return dict(n_calls=receipts[identity(row)]["n_calls"],
                            **{k: row[k] for k in ("rep", "row_sha256", "tokens", "labels", "think", "call", "final")})
            yield dict(task_id=tid, difficulty=short["difficulty"], input_sha256=short["input_sha256"],
                       state_sha256=short["state_sha256"], strategy=short["strategy"],
                       shorter=member(short), longer=member(long))


def check_history(messages, rendered, tools):
    from src.tools.tool_parser import Qwen35ToolParser
    from src.utils.qwen_tool_serialization import loads_strict

    expected = [(call["function"]["name"], call["function"]["arguments"])
                for m in messages if m["role"] == "assistant" for call in m.get("tool_calls", ())]
    parser = Qwen35ToolParser()
    actual = [(call.name, loads_strict(call.arguments))
              for turn in rendered.split("<|im_start|>assistant\n")[1:]
              for call in parser.extract_tool_calls(turn.partition("<|im_end|>")[0], tools)]
    if sha256_json(actual, strict=True) != sha256_json(expected, strict=True):
        raise ValueError("Training history did not survive the Qwen wire round trip")
    return len(actual)


def materialize(manifests, inputs, orders, model, destination):
    """Copy only hash-verified frozen snapshots. Keep stratum labels out of the prompts."""
    from transformers import AutoTokenizer

    from scripts.sft.preflight_teacher import copy_snapshots, inspect_task
    from src.tools.frozen_menu import menu_order, pinned_menu
    from src.utils.qwen_tool_serialization import patch_tokenizer_chat_template

    wanted = index_catalog(manifests)
    by_id, measured = {}, []
    if destination.exists():
        raise FileExistsError(destination)
    out = destination.with_name(destination.name + ".incomplete")
    (out / "envs").mkdir(mode=0o700, parents=True, exist_ok=False)
    tokenizer = AutoTokenizer.from_pretrained(str(model), local_files_only=True)
    patch_tokenizer_chat_template(tokenizer)
    for source in inputs:
        root = source.parent.resolve()
        os.environ["TOOLAGENT_ROOT"] = str(root)
        for row in rows(source):
            tid = row["id"]
            if tid not in wanted:
                continue
            if tid in by_id:
                raise ValueError(f"Duplicate probe: {tid}")
            md = row["metadata"]
            copy_snapshots(md["envs"], root, out)
            item, tools = inspect_task(row, orders)
            if (item["status"] != "ready" or any(v != wanted[tid].get(k)
                                               for k, v in item.items() if k != "menu_status")):
                raise ValueError(f"Eligibility or identity changed: {tid}")
            md.update(menu_order(tools))
            pinned_menu(tools, md)
            prompt = tokenizer.apply_chat_template(row["prompt"], tools=tools, tokenize=False,
                                                   add_generation_prompt=True)
            calls = check_history(row["prompt"], prompt, tools)
            tokens = len(tokenizer.encode(prompt, add_special_tokens=False))
            if tokens > 98304 or not tokens or row["prompt"][-1]["role"] != "user":
                raise ValueError("Invalid or over-budget prompt")
            by_id[tid] = row
            measured.append(dict(task_id=tid, prompt_tokens=tokens, history_calls=calls, prompt_sha256=sha256_json(prompt),
                                 input_sha256=item["input_sha256"], difficulty=item["difficulty"]))
    if by_id.keys() != wanted.keys() or not wanted:
        raise ValueError("Missing tasks")
    # Keep original tool-schema and message ordering, as in the input bundles.
    with (out / "prompts.jsonl").open("x") as stream:
        for tid in wanted:
            stream.write(json.dumps(by_id[tid], ensure_ascii=False, allow_nan=False) + "\n")
    write(out / "receipt.jsonl", measured)
    summary = dict(tasks=len(measured), max_tokens=max(r["prompt_tokens"] for r in measured),
                   history_calls=sum(r["history_calls"] for r in measured),
                   snapshots=len(list((out / "envs").iterdir())), tokenizer=digest(model / "tokenizer.json"),
                   prompts=digest(out / "prompts.jsonl"), receipt=digest(out / "receipt.jsonl"))
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    out.rename(destination)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    plan = sub.add_parser("plan")
    for k in ("catalog", "heldout"):
        plan.add_argument("--" + k, nargs="+", required=True, type=Path)
    for k in ("pool", "views", "delivery", "replay", "out"):
        plan.add_argument("--" + k, required=True, type=Path)
    plan.add_argument("--seed", type=int, default=20261213)
    plan.add_argument("--count", type=int, default=16)
    for kind in ("length-pairs", "delivery-pairs"):
        pairs = sub.add_parser(kind, help="Review manifest, never a training file")
        for key in ("pool", "delivery", "replay", "out"):
            pairs.add_argument("--" + key, type=Path, required=True)
        if kind == "delivery-pairs":
            pairs.add_argument("--views", type=Path, required=True)
    export = sub.add_parser("export")
    export.add_argument("inputs", nargs="+", type=Path)
    for key in ("orders", "model", "manifest", "out"):
        export.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    if args.action == "plan":
        selection = plan_probe(index_catalog(args.catalog), index_catalog(args.heldout).values(),
                               args.pool, args.views, args.delivery, args.replay, args.seed, args.count)
        write(args.out, selection)
        print(Counter(r["stratum"] for r in selection), Counter(r["difficulty"] for r in selection))
    elif args.action == "delivery-pairs":
        checked(args.pool, ["admitted.jsonl"])
        checked(args.views, ["manifest.jsonl", "delivery.jsonl"])
        replay = index([args.replay])
        selection = list(delivery_pairs(rows(args.views / "manifest.jsonl"), index([args.pool / "admitted.jsonl"]),
                                        replay, index([args.delivery]), disputed_tasks(replay, args.delivery)))
        write(args.out, selection)
        misses = [m for r in selection for m in r["misses"]]
        print(Counter(r["difficulty"] for r in selection), "misses", len(misses),
              "same actions", sum(m["same_actions"] for m in misses))
    elif args.action == "length-pairs":
        checked(args.pool, ["admitted.jsonl"])
        replay = index([args.replay])
        selection = list(length_pairs(index([args.pool / "admitted.jsonl"]), replay,
                                      disputed_tasks(replay, args.delivery)))
        write(args.out, selection)
        print(Counter(r["difficulty"] for r in selection))
        for arm in ("shorter", "longer"):
            print(arm, {k: sum(r[arm][k] for r in selection)
                        for k in ("tokens", "labels", "call", "think", "final", "n_calls")})
    else:
        print(materialize([args.manifest], args.inputs, json.loads(args.orders.read_text()), args.model, args.out))

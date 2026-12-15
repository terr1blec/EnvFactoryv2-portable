"""Recover schema choice orders from archived Swift menus. Never edit source bundles."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from scripts.analysis.sft_coverage import rows
from scripts.sft.plan_teacher import write
from scripts.sft.prepare_curriculum import index
from src.tools.frozen_menu import menu_order
from src.utils.hashing import sha256_json
from src.utils.qwen_tool_serialization import loads_strict


def archived_orders(paths):
    orders = {}
    for path in paths:
        for row in rows(path):
            tools = row["tools"]
            if isinstance(tools, str):
                tools = loads_strict(tools)
            digest = sha256_json(tools, strict=True)
            if digest not in orders:
                orders[digest] = menu_order(tools)
    return orders


def extend_orders(orders, sources):
    """Pin even the tasks without an archived Swift success, never by guessing.

    A fresh snapshot process may produce the original order even if a long
    process hit Python's type cache. Only admit the exact qualified digest.
    """
    from scripts.analysis.replay_teacher_credit import checked_tools
    from src.tools.tool_manager import get_snapshot_tool_manager

    result = dict(orders)
    missing = set()
    for source in sources:
        os.environ["TOOLAGENT_ROOT"] = str(source.resolve().parent)
        for row in rows(source):
            md = row["metadata"]
            expected = md["input_identity"]["component_hashes"]["tools"]
            if expected in result:
                continue
            tools, status = checked_tools(row, get_snapshot_tool_manager(md["envs"]), result)
            if status == "tool_identity_mismatch":
                missing.add(expected)
                continue
            if sha256_json(tools, strict=True) != expected:
                raise ValueError("Menu does not match the qualified digest")
            result[expected] = menu_order(tools)
    if missing - result.keys():
        raise ValueError(f"Unresolved menus: {sorted(missing - result.keys())}")
    return result


def merge(original, rerun):
    """Only a freshly replayed instance of the exact failed attempt may replace it."""
    expected = {key for key, r in original.items() if r["status"] == "tool_identity_mismatch"}
    if rerun.keys() != expected:
        raise ValueError("Rerun must cover exactly the menu quarantine")
    for key in sorted(expected):
        old, new = original[key], rerun[key]
        if (new["status"] != "verified" or any(old.get(k) != new.get(k) for k in (
                "credit_version", "link_share",
                "tools_sha256", "grade_fcn_sha256", "input_sha256", "coarse", "shaped", "term",
                "success", "missed", "constraints", "collateral", "usage"))):
            raise ValueError(f"Not the same verified attempt: {key}")
    return {**original, **rerun}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_subparsers(dest="mode", required=True)
    recover = command.add_parser("orders")
    recover.add_argument("archive", type=Path, nargs="+")
    extend = command.add_parser("extend")
    extend.add_argument("--base", type=Path, required=True)
    extend.add_argument("inputs", type=Path, nargs="+")
    for sub in ("identify", "merge"):
        p = command.add_parser(sub)
        p.add_argument("--original", type=Path, nargs="+", required=True)
        if sub == "merge":
            p.add_argument("--rerun", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.mode in {"orders", "extend"}:
        orders = (archived_orders(args.archive) if args.mode == "orders"
                  else extend_orders(loads_strict(args.base.read_text()), args.inputs))
        with args.out.open("x") as out:
            json.dump(orders, out, sort_keys=True)
        print("Distinct historical menus:", len(orders))
    elif args.mode == "identify":
        targets = {r["task_id"] for r in index(args.original).values() if r["status"] == "tool_identity_mismatch"}
        write(args.out, ({"task_id": tid} for tid in sorted(targets)))
        print("Tasks needing fresh replay:", len(targets))
    else:
        fresh = index(args.rerun)
        combined = merge(index(args.original), fresh)
        write(args.out, combined.values())
        print("Verified replacements:", len(fresh), "Total attempts:", len(combined))

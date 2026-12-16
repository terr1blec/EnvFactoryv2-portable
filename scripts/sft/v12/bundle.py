"""Publish development and train *tasks* separately; never use .rl staging shards as training files."""

import json
import os
import sys
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

from scripts.analysis.replay_teacher_credit import (
    checked_tools,
    get_snapshot_tool_manager,
)
from scripts.sft.preflight_teacher import copy_snapshots
from src.tools.argument_schema import history_schema_errors
from src.tools.frozen_menu import menu_order, pinned_menu
from src.tools.v12.compact import VERSION, CompactManager, activate

from .freeze import OLD, dump, read


def bundle(lock, dest, staging):
    split = json.loads((lock / "split.json").read_text())
    dest.mkdir(parents=True, exist_ok=False)
    (dest / "envs").mkdir()
    orders = json.loads((OLD / "menu_full.json").read_text())
    for shard in sorted(staging.glob("*.rl.jsonl")):
        for staged in read(shard):
            meta = staged["metadata"]
            key = meta["input_identity"]["component_hashes"]["tools"]
            orders[key] = {k: meta[k] for k in ("tool_enum_order", "tool_union_order")}
    status = Counter()
    held = {}
    fields = set()
    digests = {}
    os.environ["TOOLAGENT_ROOT"] = str(dest.resolve())
    with (
        (dest / "development.jsonl").open("x") as dev,
        (dest / "train.jsonl").open("x") as train,
    ):
        for b, info in split["batches"].items():
            path = Path(info["path"])
            if sha256(path.read_bytes()).hexdigest() != info["sha"]:
                raise ValueError("Input drift")
            for r in read(path):
                tid, md = r["id"], r["metadata"]
                if tid in split["quarantine"]:
                    continue
                copy_snapshots(md["envs"], path.parent, dest)
                manager = get_snapshot_tool_manager(md["envs"])
                tools, result = checked_tools(r, manager, orders)
                if result == "tool_identity_mismatch":
                    held[tid] = [result]
                    continue
                md.update(
                    menu_order(tools),
                    tool_contract={
                        "version": VERSION,
                        "sha256": CompactManager(manager, tools).digest,
                    },
                )
                # Reopen using only the published metadata, without archival hints.
                original = manager.filter_tools(
                    list(md["envs"]), exporter_version=md["schema_exporter_version"]
                )
                prompt = deepcopy(r["prompt"])
                view, menu = activate(manager, pinned_menu(original, md), md, prompt)
                for name, names in view.fill.items():
                    env = manager.resolve_server(name)
                    fields.update((md["envs"][env]["sha256"], name, k) for k in names)
                errors = history_schema_errors(
                    prompt, {v["function"]["name"]: v for v in menu}
                )
                if errors:
                    held[tid] = errors
                    continue
                digests[tid] = view.digest
                is_dev = tid in split["dev"]
                print(json.dumps(r, ensure_ascii=False), file=dev if is_dev else train)
                status["dev" if is_dev else "train"] += 1
            print(b, status, flush=True)
    dump(dest / "menus.json", digests)
    dump(
        dest / "audit.json",
        {
            "tasks": status,
            "held": held,
            "fields": len(fields),
            "envs": len(list((dest / "envs").glob("*.py"))),
        },
    )
    if status["dev"] != 60:
        raise ValueError("Incomplete development pool")


if __name__ == "__main__":
    bundle(*map(Path, sys.argv[1:]))

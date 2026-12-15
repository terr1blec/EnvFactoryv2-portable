"""Check frozen tasks before teacher spend. Optionally reconstruct *candidate* Swift rows.

The JSONL catalog stores hashes, not prompts, states, answers or reference calls.
Reconstruction uses the original teacher transcript (including optional nulls)
and never emits a reference trace as a learning target. Run on trusted v2 bundles.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path

from scripts.analysis.replay_teacher_credit import checked_tools
from scripts.analysis.sft_coverage import rows
from scripts.sft import build_teacher_sft as sft
from src.rewards.step_credit import mentioned_ids, object_ids
from src.tools.argument_schema import history_schema_errors
from src.tools.frozen_menu import pinned_menu
from src.tools import tool_manager
from src.tools.tool_schema import validate_schema_exporter_version
from src.utils.hashing import sha256_json
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


def copy_snapshots(bindings, root, out):
    """Copy a frozen environment only from the signed, bundle-local envs/ tree."""
    for binding in bindings.values():
        rel = Path(binding["path"])
        src, dst = root / rel, out / rel
        if rel.parent != Path("envs") or rel.suffix != ".py" or not src.resolve().is_relative_to(root.resolve()):
            raise ValueError("Unexpected snapshot path")
        payload = src.read_bytes()
        if hashlib.sha256(payload).hexdigest() != binding["sha256"]:
            raise ValueError("Snapshot changed")
        if not dst.exists():
            with dst.open("xb") as stream:
                stream.write(payload)
        if dst.is_symlink() or dst.read_bytes() != payload:
            raise ValueError("Conflicting snapshot")


def task_identity(row):
    md = row["metadata"]
    identity = md["input_identity"]
    hashes = identity["component_hashes"]
    return {
        "task_id": row["id"],
        "lifecycle": row["id"].split(":")[0].split("__")[0],
        "ecosystem": sorted(md["envs"]),
        "input_sha256": identity["digest"],
        "difficulty": md["difficulty"]["level"],
        "grade_fcn_sha256": md["grade_fcn_sha256"],
        **{key + "_sha256": hashes[key] for key in ("query", "opening", "tools")},
        **{key: md[key] for key in ("base_world_sha256", "family_id", "split_group", "phase_id",
                                    "expected_action_mode") if md.get(key)},
    }


def menu_hints(row, tools):
    """Count first-call shortcuts for review, not automatic rejection.

    Known enum values and defaults are part of the public interface. A live
    record ID illustrated in prose alone may accidentally give away a lookup.
    """
    described, interface = set(), set()

    def visit(value):
        if isinstance(value, list):
            for item in value:
                visit(item)
        elif isinstance(value, dict):
            for key, item in value.items():
                interface.update(mentioned_ids(key))
                if key == "description" and isinstance(item, str):
                    described.update(mentioned_ids(item))
                else:
                    visit(item)
        elif isinstance(value, str):
            interface.update(mentioned_ids(value))

    visit(tools)
    prompt = set(mentioned_ids(json.dumps(row["prompt"], ensure_ascii=False)))
    opening = object_ids(row["metadata"]["initial_state"])
    reference = [call["arguments"] for call in row["label"]["ground_truth"]]
    candidates = (described & opening) - interface - prompt
    return dict(description_only=len(candidates),
                first_reference=len(candidates & object_ids(reference[:1])),
                any_reference=len(candidates & object_ids(reference)))


def inspect_task(row, orders=None, *, manager=None, hints=True):
    md = row["metadata"]
    mgr = manager if manager is not None else tool_manager.get_snapshot_tool_manager(md["envs"])
    tools, menu_status = checked_tools(row, mgr, orders)
    schemas = {tool["function"]["name"]: tool for tool in tools}
    reference = row["label"]["ground_truth"]
    errors = [e for c in reference for e in sft.validate_tool_args_against_schema(c["name"], c["arguments"], schemas)]
    history = history_schema_errors(row["prompt"], schemas)
    status = "reference_schema" if errors else "history_schema" if history else "ready"
    if (md.get("expected_action_mode") == "readonly_reply"
            and sha256_json(md.get("final_state"), strict=True) != sha256_json(md["initial_state"], strict=True)):
        status = "readonly_effect"
    if menu_status == "tool_identity_mismatch":
        status = menu_status
    return dict(task_identity(row), status=status, menu_status=menu_status, reference_errors=len(errors),
                examples=sorted(set(e.split(":")[1] for e in errors + history)),
                **({"menu_hints": menu_hints(row, tools)} if hints and menu_status != "tool_identity_mismatch" else {}),
                **({"history_errors": len(history)} if history else {})), tools


def split_reservations(rows, catalogs):
    """Apply the exact same identity keys as the frozen teacher planner, before sampling."""
    from scripts.sft.plan_teacher import index_catalog, keys

    if not catalogs:
        return None
    reserved = index_catalog(catalogs)
    if not reserved:
        raise ValueError("Empty teacher reservation")
    forbidden = set().union(*(keys(r) for r in reserved.values()))
    excluded = []
    for idx, row in enumerate(rows, 1):
        matches = {key for key, _ in keys(task_identity(row)) & forbidden}
        if matches:
            excluded.append(dict(row_idx=idx, task_id=row["id"], matches=sorted(matches)))
    return dict(catalog_sha256=sha256_json(reserved, strict=True), tasks=excluded)


def prepare_requests(rows, scheduled, orders, *, quarantine_out=None, plan=None, model, reservation=None):
    """Pin all pending inputs before opening a client. Never compact original row indices."""
    from src.rewards.grade_runtime import compile_grade_fcn

    ready, held = {}, []
    for idx in sorted(scheduled):
        row = rows[idx - 1]
        md = row["metadata"]
        if (not isinstance(row["prompt"], list) or not row["prompt"]
                or any(not isinstance(m, dict) for m in row["prompt"])
                or not isinstance(md["initial_state"], (dict, str)) or not isinstance(md["grade_fcn"], str)):
            raise ValueError(f"Invalid teacher task structure at row {idx}")
        version = validate_schema_exporter_version(md.get("schema_exporter_version", 1))
        manager = tool_manager.get_snapshot_tool_manager(md["envs"])
        if version >= 2 or plan is not None or (md.get("input_identity") or {}).get("version") == 2:
            # A missing snapshot, unreliable grade or broken input identity is NOT a
            # row-level exclusion: stop the whole run even in quarantine mode.
            audit, tools = inspect_task(row, orders, manager=manager, hints=False)
            if audit["status"] != "ready":
                held.append(dict(row_idx=idx, **{key: audit[key] for key in (
                    "task_id", "input_sha256", "status", "menu_status", "examples")}))
                continue
            # Catch invalid modules up front, but never share mutable grade globals across replicates.
            compile_grade_fcn(md["grade_fcn"], execution_timeout=10.0)
        else:
            original = manager.filter_tools(list(md["envs"]), exporter_version=version)
            tools = pinned_menu(original, md, archived_orders=orders)
        ready[idx] = (manager, tools, sha256_json(row, strict=True))
    if held:
        reasons = dict(Counter(row["status"] for row in held))
        sample = ", ".join(f"{r['row_idx']}:{r['task_id']}:{r['status']}" for r in held[:5])
        summary = f"{len(held)} held tasks {reasons}; first rows: {sample}"
        if quarantine_out is None:
            raise ValueError(f"Teacher preflight failed: {summary}. No requests sent. "
                             "Use --quarantine-out with --check-only to review exclusions.")
        print(f"[quarantine] {summary}", flush=True)
    if quarantine_out is not None:
        receipt = dict(version=1, model=model, rows_sha256=sha256_json(rows, strict=True),
                       plan_sha256=sha256_json(plan, strict=True) if plan is not None else None, held=held)
        if reservation is not None:
            receipt["reservation"] = reservation
        quarantine_out.parent.mkdir(parents=True, exist_ok=True)
        if quarantine_out.exists():
            if sft.loads_strict(quarantine_out.read_text()) != receipt:
                raise ValueError("Quarantine changed: review a new --quarantine-out before resuming")
        else:
            with quarantine_out.open("x") as stream:
                json.dump(receipt, stream, ensure_ascii=False, sort_keys=True, indent=2)
                stream.write("\n")
    return ready


def matches_evidence(prompt, attempt):
    """Don't train a different branch than the one the simulator actually executed."""
    messages = attempt["messages"]
    if messages[:len(prompt)] != prompt:
        return False
    current = messages[len(prompt):]
    if not current or current[-1].get("role") != "assistant" or current[-1].get("tool_calls"):
        return False
    events = normalize_trajectory(attempt["executed_trajectory"])
    if not events or events[-1]["name"] != FINAL_REPLY or events[-1]["result"] != current[-1]["content"].strip():
        return False
    calls = [tc["function"] for msg in current if msg["role"] == "assistant" for tc in msg.get("tool_calls", [])]
    results = [m["content"] for m in current if m["role"] == "tool"]
    if not len(calls) == len(results) == len(events) - 1 == attempt["tool_calls"]:
        return False
    for call, obs, event in zip(calls, results, events[:-1], strict=True):
        raw = call["arguments"]
        args = sft.loads_strict(raw) if isinstance(raw, str) else raw
        if (call["name"] != event["name"] or obs != event["result"]
                or sha256_json(args, strict=True) != sha256_json(event["arguments"], strict=True)):
            return False
    return True


def inspect_bundle(source, out, rebuild=False, orders=None):
    os.environ["TOOLAGENT_ROOT"] = str(source.resolve().parent)
    attempts = defaultdict(list)
    counts = Counter()
    if rebuild:
        for a in rows(source.parent / "attempts_k8.jsonl"):
            if a["success"] and not a.get("error") and a["termination_reason"] == "completed":
                attempts[a["task_id"]].append(a)
    seen = set()
    out.mkdir(parents=True, exist_ok=False)
    with (out / "catalog.jsonl").open("x") as catalog, (out / "candidates.jsonl").open("x") as pool:
        for row in rows(source):
            tid = row["id"]
            if tid in seen:
                raise ValueError("Duplicate task id")
            seen.add(tid)
            receipt, tools = inspect_task(row, orders)
            counts[receipt["status"]] += 1
            for key, n in receipt.get("menu_hints", {}).items():
                counts["tasks_with_hint_" + key] += int(n > 0)
            catalog.write(json.dumps(receipt) + "\n")
            successes = attempts.pop(tid, [])
            if receipt["status"] == "tool_identity_mismatch":
                counts["identity_quarantine"] += len(successes)
                continue
            for a in sorted(successes, key=lambda item: item["replicate"]):
                if not matches_evidence(row["prompt"], a):
                    counts["evidence_mismatch"] += 1
                    continue
                # Native Swift admission (length, masks, exact reparse) follows separately.
                result = sft.build_sft_dataset([row], [a], lambda _: tools, null_policy="keep",
                                               max_length=10**9, length_margin=0)
                if not result["swift_rows"]:
                    counts.update({k: v for k, v in result["audit"].items() if k.startswith("dropped_") and v})
                    continue
                [candidate] = result["swift_rows"]
                candidate["metadata"].update(
                    input_sha256=receipt["input_sha256"], reference_contract=receipt["status"],
                    trajectory_sha256=sha256_json(a["executed_trajectory"], strict=True),
                )
                pool.write(json.dumps(candidate, ensure_ascii=False, allow_nan=False) + "\n")
                counts["candidates"] += 1
    if attempts:
        raise ValueError("Attempts file contains tasks outside the bundle")
    print(source.parent.name, dict(counts), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--slurm-shard", action="store_true")
    parser.add_argument("--orders", type=Path)
    args = parser.parse_args()
    sources = args.inputs
    if args.slurm_shard:
        sources = sources[int(os.environ["SLURM_PROCID"])::int(os.environ["SLURM_NTASKS"])]
    orders = json.loads(args.orders.read_text()) if args.orders else None
    for bundle in sources:
        inspect_bundle(bundle, args.out / bundle.stem, args.rebuild, orders)

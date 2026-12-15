"""Export matched controls and task-specific ablations from an admitted Swift pool.

No reference text, stitched branches, regenerated answers, or failures as targets.
Each view stands alone; their tasks intentionally overlap. Run on CPU in Swift.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
from copy import deepcopy
import json
from pathlib import Path

from scripts.analysis.sft_coverage import rows
from scripts.sft import build_teacher_sft as sft
from scripts.sft.audit_native_swift import LabelAudit
from scripts.sft.clean_shared_sft import decode_row
from scripts.sft.prepare_curriculum import identity, index, recovery_suffix
from src.utils.hashing import sha256_file as digest, sha256_json


def signature(row):
    """The old arm must have the same inputs, labels and ordering, not merely the same rep."""
    return sha256_json([row["tools"], [(m["role"], m["content"], m.get("loss") is not False,
                                       m.get("loss_scale")) for m in row["messages"]]], strict=True)


def legacy_rows(source, native, fingerprint):
    checked = index([native])
    eligible = {}
    for r in rows(source):
        key = identity(r["metadata"])
        receipt = checked.pop(key)
        if (receipt["tokenizer_sha256"] != fingerprint or receipt["sha256"] != sha256_json(r, strict=True)
                or receipt["argument_parser"] != "schema-v2" or receipt["max_length"] != 65536):
            raise ValueError("Wrong legacy bundle or native template")
        if not receipt["problems"] and receipt["target_sha256"] == receipt["sha256"]:
            eligible[key] = signature(r)
    if checked:
        raise ValueError("Missing legacy records")
    return eligible


def delivery_suffix(row):
    last = row["messages"][-1]
    if last["role"] != "assistant" or not last["content"].strip() or "<think>" in last["content"]:
        raise ValueError("Delivery is not a standalone visible answer")
    for m in row["messages"][:-1]:
        if m["role"] in ("assistant", "tool_call"):
            m["loss"] = False
            if "loss_scale" in m:
                m["loss_scale"] = 0.0
    row["metadata"].update(sft.phase_behavior(row["messages"]), supervised_state_changes=0)


def check_pair(base, masked, measured, parent, kind, audit):
    if base["input_ids"] != masked["input_ids"]:
        raise ValueError("Mask changed model inputs")
    if any(b != -100 and a != b for a, b in zip(base["labels"], masked["labels"], strict=True)):
        raise ValueError("New or switched target in suffix")
    if measured["labels"] > parent["labels"] or measured["final"] > parent["final"]:
        raise ValueError("Lost delivery or added labels")
    if measured["final"] < parent["final"]:
        # Swift attaches the newline after </think> to the thought. It loses
        # its label together with the thought; no visible text may disappear.
        cut = max(i for i, t in enumerate(base["input_ids"])
                  if audit.tags.get(t) in ("</think>", "<|im_start|>"))
        lost = [i for i in range(cut + 1, len(base["labels"]))
                if base["labels"][i] != -100 and masked["labels"][i] == -100]
        if (kind != "delivery" or lost != list(range(cut + 1, cut + 1 + parent["final"] - measured["final"]))
                or audit.tokenizer.decode([base["input_ids"][i] for i in lost]).strip()):
            raise ValueError("Lost visible final tokens")
    if kind == "delivery" and (measured.get("think") or measured.get("call")):
        raise ValueError("Delivery view still supervises the action prefix")
    if kind == "recovery" and not measured["calls"]:
        raise ValueError("No supervised repair")


def build(directory, replays, baseline, native, model, destination):
    checks = json.loads((directory / "summary.json").read_text())
    if not checks["double_replay"] or destination.exists():
        raise ValueError("Expected double replay and fresh output")
    for filename in ("pool.jsonl", "admitted.jsonl", "repair_review.jsonl", "recovery_staging.jsonl"):
        if digest(directory / filename) != checks["sha256"][filename]:
            raise ValueError(f"Admission artifact changed: {filename}")
    admitted = index([directory / "admitted.jsonl"])
    failures = {r["task_id"] for r in rows(directory / "repair_review.jsonl") if r["route"] == "delivery_only"}
    replay = index([replays])
    by_task = defaultdict(list)
    for item in admitted.values():
        by_task[item["task_id"]].append(item)
    selected = defaultdict(set)
    for task, candidates in by_task.items():
        for kind in ("cross_write", "precision", "delivery"):
            group = [c for c in candidates if (task in failures if kind == "delivery" else c[kind])]
            if group:
                pick = min(group, key=lambda c: (c["failures"], c["tokens"], c["rep"]))
                selected[identity(pick)].add(kind)
    legacy = legacy_rows(baseline, native, digest(model / "tokenizer.json"))
    template = sft.native_swift_template(model)
    audit = LabelAudit(template.tokenizer)
    out = destination.with_name(destination.name + ".incomplete")
    out.mkdir(parents=True, exist_ok=False)
    summary = defaultdict(Counter)
    seen = defaultdict(set)
    recovery = iter(rows(directory / "recovery_staging.jsonl"))

    def encode(r):
        return template.encode({"messages": deepcopy(r["messages"]), "tools": r["tools"]})

    with ExitStack() as stack:
        handles = {kind: stack.enter_context((out / (kind + ".jsonl")).open("x"))
                   for kind in ("cross_write", "precision", "delivery", "recovery", "bridge", "manifest")}
        for line in stack.enter_context((directory / "pool.jsonl").open()):
            row = json.loads(line)
            key = identity(row["metadata"])
            parent = admitted.pop(key)
            receipt = replay[key]
            if (sha256_json(row, strict=True) != parent["row_sha256"]
                    or receipt["status"] != "verified" or not receipt["success"]
                    or receipt["trajectory_sha256"] != row["metadata"]["trajectory_sha256"]
                    or any(receipt[k] != parent[k] for k in ("input_sha256", "actions_sha256", "state_sha256"))):
                raise ValueError(f"Pool row mismatch: {key}")
            kinds = selected[key]
            if key in legacy and signature(row) == legacy[key]:
                kinds.add("bridge")
            base = None
            if replay[key]["failed"]:
                repaired = deepcopy(row)
                if recovery_suffix(repaired, replay[key]["failed"]):
                    if sha256_json(next(recovery), strict=True) != sha256_json(repaired, strict=True):
                        raise ValueError("Recovery prefix or order changed")
                    kinds.add("recovery")
            for kind in sorted(kinds):
                variant = row
                labels = parent
                if kind in {"delivery", "recovery"}:
                    if kind == "delivery":
                        variant = deepcopy(row)
                        delivery_suffix(variant)
                    else:
                        variant = repaired
                    if base is None:
                        _, _, schemas, _ = decode_row(line)
                        base = encode(row)
                    masked = encode(variant)
                    labels = audit.measure(masked, variant["messages"], schemas)
                    check_pair(base, masked, labels, parent, kind, audit)
                    if kind == "recovery" and masked["labels"] == base["labels"]:
                        summary[kind]["already_suffix_only"] += 1
                handles[kind].write(json.dumps(variant, ensure_ascii=False, allow_nan=False) + "\n")
                metrics = {field: labels.get(field, 0) for field in ("think", "call", "final", "labels", "tokens")}
                handles["manifest"].write(json.dumps(dict(task_id=key[0], rep=key[1], view=kind,
                    row_sha256=sha256_json(variant, strict=True), **metrics)) + "\n")
                seen[kind].add(key[0])
                summary[kind].update(rows=1, **metrics)
                if kind == "recovery" and summary[kind]["rows"] % 100 == 0:
                    print("Verified recovery pairs:", summary[kind]["rows"], flush=True)
    if admitted or next(recovery, None) is not None or summary["recovery"]["rows"] != checks["recovery_staging"]:
        raise ValueError("Incomplete pool or recovery join")
    for kind in summary:
        summary[kind]["tasks"] = len(seen[kind])
    results = {"views": summary, "sha256": {path.name: digest(path) for path in sorted(out.glob("*.jsonl"))}}
    (out / "summary.json").write_text(json.dumps(results, sort_keys=True, indent=2) + "\n")
    out.rename(destination)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    for name in ("replays", "baseline", "native", "model", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    print(build(args.directory, args.replays, args.baseline, args.native, args.model, args.out))

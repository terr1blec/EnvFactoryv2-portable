"""Paired Swift ablation, adapted from ToolAgent 5111e0b. No filtering or resampling."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path

from scripts.sft import build_teacher_sft as sft
from scripts.sft.audit_native_swift import LabelAudit
from scripts.sft.clean_shared_sft import decode_row


def weighted(row, weight):
    """Only isolated thought messages change. Hard masks always win."""
    if type(weight) not in (int, float) or not math.isfinite(weight) or not 0 <= weight <= 1:
        raise ValueError("Use a finite reasoning loss weight between zero and one")
    result = deepcopy(row)
    for m in result["messages"]:
        if m.get("loss_scale") not in (None, 0, 1):
            raise ValueError("Input is already weighted")
        if m["role"] != "assistant" or "<think>" not in m["content"]:
            continue
        if sft.visible_final(m["content"]) != ("", True):
            raise ValueError("Mixed reasoning and visible text cannot be reweighted as one message")
        active = m.get("loss") is not False and m.get("loss_scale") != 0
        m.update(loss=active and weight > 0, loss_scale=float(weight) if active else 0.0)
    result["metadata"]["reasoning_loss_weight"] = float(weight)
    return result


def verify_pair(original, variant, audit, weight):
    """Verify actual token IDs, history masks, labels, and per-token scales (not just fields)."""
    if original["input_ids"] != variant["input_ids"]:
        raise ValueError("Changing loss weights modified model inputs")
    if variant.get("loss_scale") is None or original.get("loss_scale") is None:
        raise ValueError("Numeric loss scale was discarded by the template")
    active, whitespace = False, False
    counts = Counter()
    for token, old, new, old_scale, scale in zip(
        original["input_ids"], original["labels"], variant["labels"],
        original["loss_scale"], variant["loss_scale"], strict=True,
    ):
        tag = audit.tags.get(token)
        if tag == "<think>":
            active = True
        if whitespace and audit.tokenizer.decode([token]).strip():
            whitespace = False
        if old == -100:
            if new != -100 or scale != 0:
                raise ValueError("Re-enabled a masked token")
        elif active:
            if scale != weight or new != (token if weight else -100):
                raise ValueError("Unexpected reasoning scale")
            counts["think"] += 1
        elif whitespace and scale == weight and new == (token if weight else -100):
            counts["whitespace"] += 1
        elif scale != old_scale or new != old:
            raise ValueError(f"Changed a non-reasoning target: {tag or 'text'}")
        if tag == "</think>":
            active, whitespace = False, True
    if active:
        raise ValueError("Unclosed reasoning block")
    return counts


def run(source, directory, model, weight):
    template = sft.native_swift_template(model, numeric_loss=True)
    audit = LabelAudit(template.tokenizer)
    directory.mkdir(parents=True, exist_ok=False)
    output = directory / "weighted.incomplete"
    counts = Counter()
    with source.open() as data, output.open("x") as dst:
        for line in data:
            row, _, schemas, _ = decode_row(line)
            other = weighted(row, weight)
            original, variant = [template.encode({"messages": deepcopy(r["messages"]), "tools": r["tools"]})
                                 for r in (row, other)]
            if len(original["input_ids"]) > 65536:
                raise ValueError("A candidate exceeds the 64k arm")
            labels = audit.measure(original, row["messages"], schemas)
            proof = verify_pair(original, variant, audit, weight)
            if proof["think"] != labels.get("think", 0):
                raise ValueError("Incomplete reasoning accounting")
            counts.update(proof)
            counts.update(rows=1, labels=labels["labels"], call=labels.get("call", 0), final=labels["final"])
            dst.write(json.dumps(other, ensure_ascii=False, allow_nan=False) + "\n")
    if not counts["rows"]:
        raise ValueError("Empty input")
    with output.open("rb") as data, source.open("rb") as src:
        summary = dict(counts, weight=weight, sha256=hashlib.file_digest(data, "sha256").hexdigest(),
                       source_sha256=hashlib.file_digest(src, "sha256").hexdigest())
    (directory / "weighted.jsonl.weights.json").write_text(json.dumps(summary, indent=2) + "\n")
    output.rename(directory / "weighted.jsonl")
    print(summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--weight", type=float, default=.5)
    args = parser.parse_args()
    run(args.source, args.directory, args.model, args.weight)

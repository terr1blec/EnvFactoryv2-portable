"""Verify Swift's actual Arrow preprocessing against the native label audit, offline."""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import random

from scripts.sft.build_teacher_sft import native_swift_template
from scripts.sft.verify_curriculum_views import digest
from src.utils.hashing import sha256_json
from src.utils.qwen_tool_serialization import loads_strict


def check_content(row, processed):
    # Dict equality accepts 1 == True and ignores insertion order. Keep exact JSON
    # scalar types and the order in which tool parameters are shown to the policy.
    tools = loads_strict(row["tools"]) if isinstance(row["tools"], str) else row["tools"]
    actual = processed["tools"]
    if isinstance(actual, str):
        actual = loads_strict(actual)
    if json.dumps(tools, allow_nan=False) != json.dumps(actual, allow_nan=False):
        raise ValueError("Swift loader changed the menu or parameter order")
    for a, b in zip(row["messages"], processed["messages"], strict=True):
        if (a["role"] != b["role"] or a["content"] != b["content"] or a.get("loss") is not b.get("loss")
                or a.get("loss_scale") != b.get("loss_scale")):
            raise ValueError("Swift loader changed a message, mask or scale")


def shuffled_view(path, seed):
    """Resolve original rows after the same 16-process preprocessing and shuffle as training."""
    import swift
    import torch
    from scripts.sft.audit_swift_schedule import load_order

    summary = loads_strict((path.parent / "summary.json").read_text())
    if (torch.cuda.is_available() or seed != summary["seed"] or summary["epochs"] != 1
            or summary["world_size"] != 4 or digest(path) != summary["sha256"][path.name]):
        raise ValueError("Expected a verified, one-epoch CPU audit")
    dataset, positions, order, fingerprint = load_order(path, seed, num_proc=16)
    proof = dict(rows=len(dataset), order=order[0], sampler_sha256=fingerprint, seed=seed,
                 sp=2, dp=2, accum=16, dataset_num_proc=16, swift=swift.__version__)
    if (len(dataset) % 4 or proof["rows"] != summary["arms"][path.stem]["rows"]
            or sha256_json(proof, strict=True) != summary["update_schedule"]["order_sha256"]):
        raise ValueError("Unexpected split or sampler")
    reverse = {pos: i for i, pos in enumerate(positions)}
    return (dataset[reverse[i]] for i in range(len(dataset))), proof, summary["arms"][path.stem]


def check_dataset(path, template, *, sample=12, seed=42, paired=False):
    from swift.dataset import load_dataset

    if paired:
        if sample:
            raise ValueError("Use --sample 0 with the paired sampler")
        dataset, proof, arm = shuffled_view(path, seed)
        size = proof["rows"]
    else:
        dataset, _ = load_dataset(str(path.resolve()), strict=True, shuffle=False, load_from_cache_file=False, num_proc=1)
        size = len(dataset)
    if not size:
        raise ValueError("Empty dataset")
    chosen = set(random.Random(seed).sample(range(size), min(sample, size)))
    chosen.update((0, size - 1))
    n = tokens = labels = longest = 0
    signatures = []
    with path.open() as source:
        for i, (line, loaded) in enumerate(zip(source, dataset, strict=True)):
            row = loads_strict(line)
            check_content(row, loaded)
            if i in chosen or not sample:
                inputs = {k: deepcopy(row[k]) for k in ("messages", "tools")}
                expected = template.encode(inputs)
                actual = template.encode(loaded)
                if any(expected.get(k) != actual.get(k) for k in ("input_ids", "labels", "loss_scale")):
                    raise ValueError(f"Loaded Swift labels differ at row {i}")
                if paired:
                    length = len(actual["input_ids"])
                    count = sum(v != -100 for v in actual["labels"][1:])
                    if not 0 < count <= length <= 65536 or actual["labels"][0] != -100:
                        raise ValueError("Invalid loss mask or potential lazy replacement")
                    longest = max(length, longest)
                    labels += count
                    tokens += length
                    signatures.append(sha256_json([actual.get(k) for k in ("input_ids", "labels", "loss_scale")],
                                                  strict=True))
                n += 1
    result = dict(source=path.parent.name + "/" + path.name, sha256=digest(path), rows=size, encoded_pairs=n, seed=seed)
    if paired:
        if labels != arm["labels"] or tokens != arm["tokens"]:
            raise ValueError("Paired label or token budget changed")
        a, b = proof["order"]
        updates = [sorted(signatures[j] for j in a[i:i+16] + b[i:i+16]) for i in range(0, len(a), 16)]
        result.update(tokens=tokens, labels=labels, longest=longest, steps=len(updates),
                      encoded_updates_sha256=sha256_json(updates, strict=True))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="+")
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--sample", type=int, default=12, help="Random encodings plus endpoints, 0 for all")
    parser.add_argument("--paired", action="store_true", help="Audit every encoded SP2/DP2 update with 16 workers")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.sample < 0:
        parser.error("Sample count cannot be negative")
    templates, receipts = {}, []
    for path in args.paths:
        sidecar = Path(str(path) + ".weights.json")
        numeric = sidecar.exists()
        if numeric and digest(path) != loads_strict(sidecar.read_text())["sha256"]:
            raise ValueError("Wrong weights receipt")
        if numeric not in templates:
            templates[numeric] = native_swift_template(args.model, numeric_loss=numeric)
        result = check_dataset(path, templates[numeric], sample=args.sample, paired=args.paired)
        receipts.append(dict(result, numeric=numeric))
        print(receipts[-1], flush=True)
    with args.out.open("x") as f:
        json.dump(receipts, f, indent=2)


if __name__ == "__main__":
    main()

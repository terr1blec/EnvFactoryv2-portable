"""Recover the training order from installed Swift and measure the real token lengths.

CPU only. One fixed JSONL, train split only, Swift 4.7 SP, seed=42, no
packing, microbatch=1, no skipped batches. This does NOT run a model. Refuse
to infer the consumed order after any lazy-tokenization length fallback.
"""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src.utils.hashing import sha256_file as digest, sha256_json, sha256_text


def sampler_orders(dataset, positions, sp, epochs, seed):
    """Use real __init__, set_epoch and __iter__; stand in only for the DP device mesh."""
    import torch.distributed as dist
    from swift.sequence_parallel import SequenceParallelSampler

    if dist.is_initialized() or sp not in (2, 4):
        raise ValueError("Expected a single, offline process enumerating four ranks")
    dp = 4 // sp
    data = SimpleNamespace(size=lambda: dp, get_group=lambda: None)
    mesh = SimpleNamespace(device_mesh={"data": data}, world_size=sp)
    lanes = []
    for rank in range(dp):
        with patch.object(dist, "get_rank", return_value=rank):
            sampler = SequenceParallelSampler(mesh, dataset, shuffle=True, seed=seed, round_up=False)
        lane = []
        for epoch in range(epochs):
            sampler.set_epoch(epoch)
            lane.append([positions[i] for i in sampler])
        lanes.append(lane)
    order = [[lane[epoch] for lane in lanes] for epoch in range(epochs)]
    for groups in order:
        seen = sorted(i for lane in groups for i in lane)
        if seen != sorted(positions[:len(dataset) // 4 * 4]):
            raise ValueError("Unexpected Swift SP sampling coverage")
    return order, sha256_text(inspect.getsource(SequenceParallelSampler))


def load_order(source, seed, sp=2, epochs=1, *, num_proc=1):
    from swift.dataset import load_dataset

    data, val = load_dataset(str(source.resolve()), shuffle=True, seed=seed, split_dataset_ratio=0.,
                             num_proc=num_proc, strict=True, load_from_cache_file=True)
    if not len(data) or val is not None or data._indices is None:
        raise ValueError("Expected the shuffled train split with an index mapping")
    positions = data._indices.column("indices").to_pylist()
    if sorted(positions) != list(range(len(data))):
        raise ValueError("Arrow shuffle is not a permutation")
    order, fingerprint = sampler_orders(data, positions, sp, epochs, seed)
    return data, positions, order, fingerprint


def update_fingerprint(source, order):
    """Bind every actual row to its update, independent of DP lane and micro order."""
    with source.open("rb") as stream:
        hashes = [hashlib.sha256(line).hexdigest() for line in stream]
    left, right = order
    if (not hashes or len(left) != len(right) or sorted(left + right) != list(range(len(hashes)))
            or any(type(i) is not int for i in left + right)):
        raise ValueError("Incomplete update membership")
    return sha256_json([sorted(hashes[j] for j in left[i:i + 16] + right[i:i + 16])
                        for i in range(0, len(left), 16)], strict=True)


def paired_order(directory, seed):
    """Both arms must see identical positions, including the final partial update."""
    import swift
    import torch

    summary = json.loads((directory / "summary.json").read_text())
    if torch.cuda.is_available() or seed != summary["seed"] or summary["epochs"] != 1 or summary["world_size"] != 4:
        raise ValueError("Need a CPU-only audit of a paired, one-epoch Swift dataset")
    sources = {}
    proof = None
    for arm in ("paired_equal", "paired_saturated"):
        source = directory / f"{arm}.jsonl"
        sources[arm] = digest(source)
        if sources[arm] != summary["sha256"][source.name]:
            raise ValueError("Changed paired dataset")
        data, _, order, fingerprint = load_order(source, seed, num_proc=16)
        if len(data) != summary["arms"][arm]["rows"] or len(data) % 4:
            raise ValueError("Unexpected or truncated split")
        receipt = dict(rows=len(data), order=order[0], sampler_sha256=fingerprint,
                       seed=seed, sp=2, dp=2, accum=16, dataset_num_proc=16, swift=swift.__version__)
        if ("wave_schedule" in summary and
                update_fingerprint(source, order[0]) != summary["wave_schedule"]["updates"][arm]):
            raise ValueError("Paired wave optimizer membership changed")
        if proof is not None and proof != receipt:
            raise ValueError("Arms received different Swift sampler orders")
        proof = receipt
    signature = sha256_json(proof, strict=True)
    if "update_schedule" in summary and signature != summary["update_schedule"]["order_sha256"]:
        raise ValueError("Sampler order changed after placement")
    return dict(**proof, sources=sources, order_sha256=signature)


def topology_proof(reference, dataset_digest, sampler_digest, order, sp, steps):
    """Bind SP4 and SP2 profiles to the same original rows, including warmup."""
    if (type(sp) is not int or sp not in (2, 4) or len(order) != 4 // sp
            or (reference["sp"], reference["dp"], reference["accum"]) != (4, 1, 32)
            or reference["sha256"] != dataset_digest or reference["sampler_sha256"] != sampler_digest
            or type(steps) is not int or steps <= 0 or type(reference["seed"]) is not int
            or not reference["order"] or len(reference["order"][0]) != 1):
        raise ValueError("Expected an unmodified SP4 reference and a matching sampler")
    expected = reference["order"][0][0]
    actual = [i for lanes in zip(*order, strict=True) for i in lanes]
    labels, lengths = reference["labels"], reference["lengths"]
    if (actual != expected or steps * 32 > len(actual) or len(labels) != len(lengths)
            or len(actual) != len(labels) // 4 * 4
            or sorted(actual + reference["dropped"]) != list(range(len(labels)))
            or any(type(i) is not int or type(labels[i]) is not int or type(lengths[i]) is not int
                   or not 0 < labels[i] <= lengths[i] <= 65536 for i in actual)):
        raise ValueError("Changed optimizer order, invalid lengths or incomplete profile steps")
    batches = [actual[j:j + 32] for j in range(0, steps * 32, 32)]
    counts = [([lengths[i] for i in group], sorted([lengths[i], labels[i], float(labels[i])] for i in group))
              for group in batches]
    proof = [dataset_digest, sampler_digest, reference["seed"], batches]
    return sha256_json(proof, strict=True), sha256_json(counts, strict=True)


def profile_topology(source, model, reference, sp, steps):
    import swift
    import torch

    receipt = json.loads(reference.read_text())
    if (torch.cuda.is_available() or receipt["model"] != model.name or receipt["swift"] != swift.__version__
            or receipt["torch"] != str(torch.__version__)):
        raise ValueError("Expected the reference model and runtime in a CPU-only profile preflight")
    data, _, order, sampler = load_order(source, receipt["seed"], sp=sp, num_proc=16)
    if len(data) != len(receipt["lengths"]):
        raise ValueError("Swift changed the source length")
    return receipt["seed"], *topology_proof(receipt, digest(source), sampler, order[0], sp, steps)


def measure(source, model, seed, sp, epochs):
    import swift
    import torch
    from scripts.sft.audit_swift_loader import check_content
    from scripts.sft.build_teacher_sft import native_swift_template

    if torch.cuda.is_available() or epochs < 1:
        raise ValueError("Use CPU only and a positive epoch count")
    original = digest(source)
    data, positions, order, fingerprint = load_order(source, seed, sp, epochs)
    template = native_swift_template(model)
    reverse = {source_pos: index for index, source_pos in enumerate(positions)}
    lengths, labels, estimates = [], [], []
    with source.open() as stream:
        for i, line in enumerate(stream):
            loaded = data[reverse[i]]
            raw = json.loads(line)
            check_content(raw, loaded)
            encoded = template.encode(loaded)
            length = len(encoded["input_ids"])
            label_count = sum(y != -100 for y in encoded["labels"][1:])
            if not 0 < label_count <= length or length != len(encoded["labels"]):
                raise ValueError("Invalid native token counts")
            lengths.append(length)
            labels.append(label_count)
            estimates.append(raw.get("metadata", {}).get("token_length"))
            if (i + 1) % 500 == 0:
                print("encoded", i + 1, flush=True)
    if len(lengths) != len(data) or original != digest(source):
        raise ValueError("Data changed during measurement")
    oversize = [i for i, n in enumerate(lengths) if n > 65536]
    dropped = sorted(set(positions) - set().union(*map(set, order[0])))
    return dict(swift=swift.__version__, torch=str(torch.__version__), model=model.name, sha256=original,
                seed=seed, sp=sp, dp=4 // sp, accum=8 * sp, sampler_sha256=fingerprint,
                lengths=lengths, labels=labels, estimates=estimates, dropped=dropped, oversize=oversize,
                order=None if set(oversize) - set(dropped) else order)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--paired-order", action="store_true", help="Check both arms in a paired directory, no encoding")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--sp", type=int, choices=(2, 4), default=2)
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.out.exists():
        raise FileExistsError(args.out)
    if args.paired_order:
        if args.epochs != 1 or args.sp != 2:
            parser.error("--paired-order requires one epoch and SP2")
        receipt = paired_order(args.input, args.seed)
    else:
        if not args.model:
            parser.error("--model is required for length measurement")
        receipt = measure(args.input, args.model, args.seed, args.sp, args.epochs)
    with args.out.open("x") as out:
        json.dump(receipt, out, allow_nan=False)
    if args.paired_order:
        print("rows", receipt["rows"], "order", receipt["order_sha256"])
    else:
        print("rows", len(receipt["lengths"]), "max", max(receipt["lengths"]), "oversize", len(receipt["oversize"]),
              "dropped", receipt["dropped"], "sampler", receipt["sampler_sha256"])

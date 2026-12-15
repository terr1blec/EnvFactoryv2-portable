"""Bind two numeric Swift views to the same 4B updates and measure their true loss mass."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from scripts.sft.audit_swift_schedule import load_order
from src.utils.hashing import sha256_file, sha256_json


ARMS = {"full": 1., "half": .5}


def update_counts(counts, order):
    if (len(order) != 2 or not counts or len(counts) % 4 or any(len(lane) * 2 != len(counts) for lane in order)
            or sorted(order[0] + order[1]) != list(range(len(counts)))):
        raise ValueError("Incomplete reasoning pair order")
    return [[[counts[i] for i in lane[j:j + 16]] for lane in order] for j in range(0, len(order[0]), 16)]


def denominators(lanes):
    """SP2 repeats both the label count and the weighted denominator exactly twice."""
    if len(lanes) != 2 or not 0 < len(lanes[0]) == len(lanes[1]) <= 16:
        raise ValueError("Expected two DP lanes from one update")
    n = half = 0
    for lane in lanes:
        for length, labels, discounted in lane:
            if (not all(type(x) is int for x in (length, labels, discounted))
                    or not 0 <= discounted <= labels <= length <= 65536 or not labels):
                raise ValueError("Invalid Swift supervision counts")
            n += labels
            half += discounted
    return {"full": 2 * n, "half": 2 * n - half}


def normalized(batches, denominator, lanes, dp, arm):
    """Check the complete local prefetch before Swift shards and shifts the labels."""
    import torch

    expected = denominators(lanes)
    if (dp not in (0, 1) or arm not in ARMS or len(batches) != len(lanes[dp])
            or not torch.is_tensor(denominator) or denominator.numel() != 1):
        raise ValueError("Unexpected global batch in reasoning pair")
    checks = []
    for batch, (length, n, discounted) in zip(batches, lanes[dp], strict=True):
        y, s = batch["labels"], batch.get("loss_scale")
        if s is None or y.shape != (1, length) or s.shape != y.shape:
            raise ValueError("Unexpected numeric mask or length")
        valid = y != -100
        checks.append(torch.stack([
            y[0, 0] == -100, valid.sum() == n, (s == .5).sum() == (discounted if arm == "half" else 0),
            torch.where(valid, (s == 1) | (s == .5), s == 0).all(),
        ]))
    if not torch.stack(checks).all() or denominator.item() != expected["full"]:
        raise ValueError("Observed Swift weights or global label count differ from the verified pair")
    # SP2 makes this exact in the trainer's original integer dtype, even when
    # a single half-weight label makes the global loss mass fractional.
    return denominator.new_full(denominator.shape, expected[arm])


def verify(root, reference, model):
    import swift
    import torch
    from scripts.sft.audit_native_swift import LabelAudit
    from scripts.sft.audit_swift_loader import check_content
    from scripts.sft.build_teacher_sft import native_swift_template
    from scripts.sft.reweight_reasoning import weighted, verify_pair

    summary = json.loads((reference.parent / "summary.json").read_text())
    seed = summary["seed"]
    stats = summary["arms"][reference.stem]
    source = sha256_file(reference)
    if (torch.cuda.is_available() or model.name != "Qwen3.5-4B" or reference.name != "paired_equal.jsonl"
            or source != summary["sha256"][reference.name] or "wave_schedule" in summary
            or sha256_file(reference.parent / "source_holds.jsonl") != summary["sha256"]["source_holds.jsonl"]
            or summary["epochs"] != 1 or summary["world_size"] != 4 or type(seed) is not int):
        raise ValueError("Need a verified, update-balanced equal source and CPU Swift")

    datasets, paths, files = {}, {}, {}
    for arm, weight in ARMS.items():
        path = paths[arm] = root / arm / "weighted.jsonl"
        files[arm] = sha256_file(path)
        receipt = json.loads(path.with_suffix(".jsonl.weights.json").read_text())
        if (receipt["weight"] != weight or receipt["sha256"] != files[arm] or receipt["source_sha256"] != source
                or any(receipt[k] != stats[k] for k in ("rows", "labels", "think", "call", "final"))):
            raise ValueError(f"Changed {arm} data or receipt")
        data, positions, epochs, fingerprint = load_order(path, seed, num_proc=16)
        order = epochs[0]
        proof = dict(rows=len(data), order=order, sampler_sha256=fingerprint, seed=seed, sp=2, dp=2,
                     accum=16, dataset_num_proc=16, swift=swift.__version__)
        if sha256_json(proof, strict=True) != summary["update_schedule"]["order_sha256"]:
            raise ValueError("The paired optimizer order changed")
        datasets[arm] = data, {pos: i for i, pos in enumerate(positions)}

    template = native_swift_template(model, numeric_loss=True)
    audit = LabelAudit(template.tokenizer)
    counts = []
    with reference.open() as src, paths["full"].open() as full, paths["half"].open() as half:
        for i, (line, a, b) in enumerate(zip(src, full, half, strict=True)):
            original = json.loads(line)
            encoded = {}
            for (arm, weight), variant in zip(ARMS.items(), (a, b), strict=True):
                row = json.loads(variant)
                if json.dumps(row, allow_nan=False) != json.dumps(weighted(original, weight), allow_nan=False):
                    raise ValueError(f"Changed non-treatment fields at {i}")
                data, reverse = datasets[arm]
                loaded = data[reverse[i]]
                check_content(row, loaded)
                encoded[arm] = template.encode(loaded)
            left, right = encoded["full"], encoded["half"]
            changed = verify_pair(left, right, audit, .5)
            labels = left["labels"]
            if (labels != right["labels"] or labels[0] != -100
                    or any(s != int(t != -100) for t, s in zip(labels, left["loss_scale"], strict=True))):
                raise ValueError("Numeric control changed the binary label mask")
            counts.append([len(labels), sum(t != -100 for t in labels), sum(changed.values())])
    updates = update_counts(counts, order)
    totals = [sum(x) for x in zip(*counts, strict=True)]
    if (totals[:2] != [stats["tokens"], stats["labels"]] or not totals[2] or len(counts) != stats["rows"]
            or sha256_file(reference) != source or any(sha256_file(p) != files[k] for k, p in paths.items())):
        raise ValueError("Unstable source or incorrect totals")
    for lanes in updates:
        denominators(lanes)
    return dict(arms=files, source=source, seed=seed, order=summary["update_schedule"]["order_sha256"],
                tokenizer=sha256_file(model / "tokenizer.json"), swift=swift.__version__, torch=str(torch.__version__),
                totals=totals, updates=updates)


def launch(proof_path, dataset, model):
    """The callback must see exactly the same preflight as the launcher."""
    import swift
    import torch

    proof = json.loads(proof_path.read_text())
    arm = dataset.parent.name
    receipt = json.loads(dataset.with_suffix(".jsonl.weights.json").read_text())
    counts = [row for step in proof["updates"] for lane in step for row in lane]
    if (torch.cuda.is_available() or model.name != "Qwen3.5-4B" or arm not in ARMS
            or proof["swift"] != swift.__version__ or proof["torch"] != str(torch.__version__)
            or sha256_file(model / "tokenizer.json") != proof["tokenizer"] or type(proof["seed"]) is not int
            or not proof["updates"] or sha256_file(dataset) != proof["arms"][arm]
            or receipt["sha256"] != proof["arms"][arm] or receipt["source_sha256"] != proof["source"]
            or receipt["weight"] != ARMS[arm] or receipt["rows"] != len(counts)
            or receipt["labels"] != proof["totals"][1] or not proof["totals"][2]
            or [sum(x) for x in zip(*counts, strict=True)] != proof["totals"]
            or dataset.resolve() != (proof_path.parent / arm / "weighted.jsonl").resolve()):
        raise ValueError("Changed reasoning pair, model or runtime")
    for lanes in proof["updates"]:
        denominators(lanes)
    return arm, proof["seed"], sha256_json(proof, strict=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Contains full/ and half/ weighted.jsonl with receipts")
    parser.add_argument("reference", type=Path, help="paired_equal.jsonl, update-balanced, no wave sorting")
    parser.add_argument("--model", type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.root, args.reference, args.model)
    with (args.root / "pair.json").open("x") as stream:
        json.dump(result, stream, allow_nan=False)
    print(result["totals"], len(result["updates"]), sha256_json(result, strict=True))

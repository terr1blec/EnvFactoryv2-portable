"""Build a seeded, untruncated mix and publish only after full native Arrow agreement."""

import json
import os
import random
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from statistics import mean

from scripts.sft.v12.freeze import dump, read
from scripts.sft.v12.native import candidates, groups, require
from scripts.sft.v12.select_rows import receipts
from src.utils.hashing import sha256_file, sha256_text

OLD = Path("../sft_v12_20261215")
DEST = Path("../../data/sft/v13_opt1_megamix_0null")
INPUTS = Path("inputs")
MIX = Path("train_swift.jsonl")
SEED = 20261216
LOCK = "7a803fa75248f450876a76e22c212546455b8a8f9fefb7cc5f202814a1e9f732"
MINRUI = "960ce88304ec009fcc989c64ece06c29f0f1c1a6c7ce487436b1c2a869e7dcbf"
THINK = re.compile(r"<think>(.*?)</think>", re.DOTALL)
FIELDS = (
    "tokens",
    "labels",
    "think",
    "call",
    "final",
    "other",
    "masked",
    "errors",
    "over",
    "leak",
    "null",
    "contract",
    "required_nullable",
    "required_nullable_omitted",
    "masked_required_nullable",
    "masked_required_nullable_omitted",
)


def profile(ms):
    turns = list(groups(ms))
    thinks = [
        (m, block.strip())
        for m in ms
        if m["role"] == "assistant"
        for block in THINK.findall(m["content"])
    ]
    return {
        "turns": len(turns),
        "current_turns": sum(not hist for hist, *_ in turns),
        "think_chars": sum(len(t) for m, t in thinks),
        "supervised_think_chars": sum(len(t) for m, t in thinks if m["loss"]),
    }


def assemble():
    require(sha256_file(OLD / "split.json") == LOCK, "dev split")
    split = json.loads((OLD / "split.json").read_text())
    dev = set(split["dev"])
    lives = {split["pool"][t]["life"] for t in dev}
    reserved = json.loads((INPUTS / "reserved.json").read_text())
    require(
        len(dev) == 60
        and dev == set(reserved["dev"])
        and lives == set(reserved["lives"])
        and reserved["split_sha256"] == LOCK,
        "dev reference",
    )
    batches = sorted([*split["batches"], "minrui"])
    require(
        sorted(p.name.split(".")[0] for p in INPUTS.glob("*.stats.json")) == batches,
        "coverage",
    )
    inputs = {k: json.loads((INPUTS / f"{k}.stats.json").read_text()) for k in batches}
    require(
        inputs["minrui"]["sha256"] == MINRUI
        and inputs["minrui"]["counts"]["input"] == 4814,
        "Minrui",
    )
    require(
        inputs["10b"]["sha256"]
        == "1ad86afd5f97ad1b44e3550daa30e44b0cf2e839966cbd900099b3d0da498d88",
        "10b",
    )
    data, expected, ids = [], [], set()
    u0 = {"envfactory": set(), "minrui": set()}
    counts, over = Counter(), Counter()
    for row, s in zip(
        candidates(INPUTS, batches), receipts(Path("measured")), strict=True
    ):
        m = row["metadata"]
        require(all(s[k] == v for k, v in m.items()), "metadata drift")
        batch = m["batch"]
        counts[batch] += 1
        if "reject" in s:
            require(s["reject"] == "over", "unexpected reject: " + s["reject"])
            over[batch] += 1
            continue
        source = "minrui" if batch == "minrui" else "envfactory"
        t = m["task"]
        require(t not in dev and s["think"] > 0, "dev or no reasoning")
        key = (source, t, m["rep"])
        require(key not in ids, "duplicate replicate")
        ids.add(key)
        ms = row["messages"]
        prompt = sha256_text(
            next(v["content"].strip() for v in ms if v["role"] == "user")
        )
        require(prompt == m["prompt"], "prompt drift")
        if source == "minrui":
            require(
                t.rsplit(":", 1)[0] not in lives and prompt not in reserved["prompts"],
                "Minrui dev overlap",
            )
        else:
            info = split["pool"][t]
            require(
                info["batch"] == batch and info["phase"] == m["phase"],
                "task provenance",
            )
        u0[source].add(prompt)
        m.update(source=source, **profile(ms))
        expected.append({**m, **{k: s.get(k, 0) for k in FIELDS}})
        data.append(json.dumps(row, ensure_ascii=False, allow_nan=False))
    require(not u0["minrui"].intersection(u0["envfactory"]), "shared first prompt")
    for b, v in inputs.items():
        c = v["counts"]
        require(
            counts[b] == c.get("clean", 0) + c.get("recovery", 0) > 0,
            "missing batch " + b,
        )
        require(sum(c.values()) == 2 * c["input"], "counts " + b)
    order = list(range(len(data)))
    random.Random(SEED).shuffle(order)
    with MIX.open("x") as f, Path("expected.jsonl").open("x") as g:
        for i in order:
            print(data[i], file=f)
            print(json.dumps(expected[i]), file=g)
    plan = {
        "sha256": sha256_file(MIX),
        "rows": len(data),
        "seed": SEED,
        "inputs": inputs,
        "native_over_excluded": over,
        "unique_first_prompts": {k: len(v) for k, v in u0.items()},
        "minrui_dev_first_prompt_overlap": 0,
        "minrui_dev_lifecycle_overlap": 0,
        "envfactory_dev_shared_first_prompts_allowed": len(
            u0["envfactory"].intersection(reserved["prompts"])
        ),
        "dev_overlap": 0,
        "first_prompt_overlap": 0,
        "split_sha256": LOCK,
        "dev_policy": "EnvFactory: exact task ID only. Minrui: lifecycle and first user prompt.",
    }
    dump(Path("plan.json"), plan)
    print(plan, flush=True)


def summarize(rows):
    total = Counter()
    mass = Counter()
    for r in rows:
        total.update({k: r.get(k, 0) for k in FIELDS})
        mass[r["phase"]] += r["labels"]
        if r["kind"] == "recovery":
            mass["recovery"] += r["labels"]
    for k in ("phase_0", "phase_1", "phase_2", "phase_3", "recovery"):
        mass.setdefault(k, 0)
    steps = (len(rows) + 31) // 32
    return dict(
        rows=len(rows),
        tasks=len({(r["source"], r["task"]) for r in rows}),
        phase_labels=mass,
        percent={k: round(100 * v / total["labels"], 5) for k, v in mass.items()},
        max_length=max(r["tokens"] for r in rows),
        kind=Counter(r["kind"] for r in rows),
        by_batch=Counter(r["batch"] for r in rows),
        stripped=sum(r["stripped"] for r in rows),
        errors_per_row=Counter(r["errors"] for r in rows),
        steps_2epochs=steps * 2,
        steps_3epochs=steps * 3,
        **{
            "avg_" + k: round(mean(r[k] for r in rows), 3)
            for k in ("turns", "current_turns", "think_chars", "supervised_think_chars")
        },
        **dict(total),
    )


def publish():
    result = json.loads(Path("plan.json").read_text())
    require(sha256_file(MIX) == result["sha256"], "file drift")
    rows = receipts(Path("arrow4"), result["sha256"])
    require(len(rows) == result["rows"], "row count")
    model = json.loads(Path("arrow4/done0").read_text())["model"]
    require(model.endswith("Qwen3.5-4B"), "model")
    for r, e in zip(rows, read(Path("expected.jsonl")), strict=True):
        require(
            "reject" not in r and all(r.get(k, 0) == v for k, v in e.items()),
            "Arrow drift",
        )
    result.update(summarize(rows))
    require(
        result["max_length"] <= 65536
        and result["required_nullable_omitted"] > 0
        and not any(
            result[k]
            for k in (
                "leak",
                "contract",
                "null",
                "over",
                "dev_overlap",
                "first_prompt_overlap",
            )
        ),
        "hard gates",
    )
    sources = {
        k: summarize([r for r in rows if r["source"] == k])
        for k in ("envfactory", "minrui")
    }
    result.update(
        sources=sources,
        model=model,
        arrow_pairs=len(rows),
        undeclared_keyword=0,
        original_trace_replay_rows=sources["envfactory"]["rows"],
        schema_policy="Original menu hash preserved. Only top-level required nullable omissions allowed in SFT; not a runtime schema change.",
        error_policy="mask batch; at most two current-phase error responses",
        literal_None=0,
        menu_drift=0,
        schema_cleaned_only_rows=sources["minrui"]["rows"],
        global_bs=32,
        release=True,
        turn_definition="assistant batches including final; avg_turns includes history",
        think_definition="characters inside stripped think blocks per trajectory; recovery share is label mass",
    )
    stage = DEST.with_name(".opt1-megamix-" + result["sha256"][:12])
    require(not DEST.exists() and not DEST.is_symlink(), "destination exists")
    stage.mkdir(mode=0o700)
    shutil.copyfile(MIX, stage / MIX)
    require(sha256_file(stage / MIX) == result["sha256"], "copy mismatch")
    dump(stage / "acceptance.json", result)
    require(not DEST.exists() and not DEST.is_symlink(), "destination taken")
    os.rename(stage, DEST)
    dump(Path("acceptance.json"), result)
    print(DEST.resolve(), result["rows"], result["sha256"])


if __name__ == "__main__":
    {"assemble": assemble, "publish": publish}[sys.argv[1]]()

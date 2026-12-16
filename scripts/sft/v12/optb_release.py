"""Merge and release every Opt B eligible trajectory, not a resampled subset."""

import json
import os
import shutil
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path

from .freeze import dump
from .native import candidates, require
from .optb import LOCK
from .select_rows import receipts, totals

D = Path("optB_full")
FILE = D / "train_swift.jsonl"


def file_hash(path):
    h = sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def key(r):
    return r["task"], r["rep"]


def collect():
    require(file_hash(Path("split.json")) == LOCK, "lock")
    s = json.loads((D / "split.json").read_text())
    old = json.loads(Path("split.json").read_text())
    expected = {
        t for t, v in old["pool"].items() if t not in old["dev"] and v["batch"] != "10b"
    }
    require(
        s["source_split"] == LOCK
        and s["pool"] == old["pool"]
        and s["dev"] == old["dev"]
        and set(s["train"]) == expected
        and len(expected) == 1365,
        "Opt B partition",
    )
    require(set(s["batches"]) == old["batches"].keys() - {"10b"}, "batch scope")
    menus = json.loads(Path("menus.json").read_text())
    more = json.loads((D / "added_menus.json").read_text())
    require(set(more) == expected.intersection(old["quarantine"]), "delta")
    menus.update(more)
    stats = Counter()
    digests = {}
    rows = []
    for folder, measured in [
        (Path("pre"), Path("strict_measured")),
        (D / "extra", D / "measured"),
    ]:
        group = receipts(measured)
        count = Counter()
        for b in s["batches"]:
            stat = json.loads((folder / f"{b}.stats.json").read_text())
            require(
                digests.setdefault(b, stat["attempts_sha256"])
                == stat["attempts_sha256"],
                "attempt drift",
            )
            count.update(stat["counts"])
        require(count["clean"] + count["recovery"] == len(group), "partial measurement")
        if folder == Path("pre"):
            stats["attempts"] = count["attempts"]
        stats.update(
            {k: v for k, v in count.items() if k not in ("reserved", "attempts")}
        )
        rows.extend(group)
    stats["reserved"] = 2 * stats["attempts"] - sum(stats.values())
    rejected = Counter(r["reject"] for r in rows if "reject" in r)
    require(
        set(rejected) <= {"over", "undeclared_keyword"}, "unexpected native rejection"
    )
    valid = [r for r in rows if "reject" not in r]
    require(len(set(map(key, valid))) == len(valid), "duplicate replicate")
    for r in valid:
        t = r["task"]
        require(
            t in expected
            and menus.get(t) == r["menu"]
            and all(r[k] == s["pool"][t][k] for k in ("level", "phase", "batch")),
            "task/menu",
        )
        require(
            r["tokens"] <= 65536
            and not any(r[k] for k in ("leak", "null", "contract", "over")),
            "quality",
        )
    valid.sort(key=lambda r: sha256(f"12/{r['task']}/{r['rep']}".encode()).hexdigest())
    result = totals(valid)
    # The original quotas, volume windows and recovery floor are diagnostics only.
    result["old_policy_only"] = result.pop("blocked")
    result.update(
        version=s["version"],
        scope=s["scope"],
        replay=stats,
        rejects=rejected,
        source_sha256=digests,
        split_sha256=file_hash(D / "split.json"),
        dev_overlap=0,
        by_batch=Counter(r["batch"] for r in valid),
        by_level=Counter(r["level"] for r in valid),
        restored_tasks=len(set(more) & {r["task"] for r in valid}),
        restored_rows=sum(r["task"] in more for r in valid),
        changed_rows=sum(r["stripped"] > 0 for r in valid),
    )
    return valid, result


def assemble():
    rows, result = collect()
    ids = {key(r): i for i, r in enumerate(rows)}
    data = {}
    for folder in (Path("pre"), D / "extra"):
        for item in candidates(folder, sorted(result["source_sha256"])):
            m = item["metadata"]
            idx = ids.get(key(m))
            if idx is not None:
                require(
                    idx not in data and all(rows[idx][k] == v for k, v in m.items()),
                    "candidate drift",
                )
                data[idx] = json.dumps(item, allow_nan=False, ensure_ascii=False)
    require(len(data) == len(rows), "partial merge")
    with FILE.open("x") as f:
        for i in range(len(rows)):
            print(data[i], file=f)
    result["sha256"] = file_hash(FILE)
    dump(D / "plan.json", result)
    print(result["rows"], result["labels"], result["sha256"])


def publish():
    expected, result = collect()
    result["sha256"] = file_hash(FILE)
    plan = json.loads((D / "plan.json").read_text())
    require(json.loads(json.dumps(result)) == plan, "plan drift")
    audit = D / "arrow4"
    actual = receipts(audit, result["sha256"])
    model = json.loads((audit / "done0").read_text())["model"]
    require(model.endswith("Qwen3.5-4B"), "wrong tokenizer")
    for i, (a, b) in enumerate(zip(actual, expected, strict=True)):
        require(a == {**b, "index": i}, "changed labels or missing candidate")
    result.update(
        model=model,
        arrow_pairs=len(actual),
        rl_menu_pairs=len(actual),
        undeclared_keyword=0,
        release=True,
        policy="all eligible, task-ID isolation only",
    )
    dest = Path("../../data/sft/v12_optB_concise_b1_10a")
    require(not dest.exists() and not dest.is_symlink(), "destination exists")
    stage = dest.with_name(".optB_accepted_" + result["sha256"][:12])
    stage.mkdir(mode=0o700)
    shutil.copyfile(FILE, stage / FILE.name)
    require(file_hash(stage / FILE.name) == result["sha256"], "copy mismatch")
    dump(stage / "acceptance.json", result)
    dump(D / "acceptance.json", result)
    require(not dest.exists() and not dest.is_symlink(), "destination appeared")
    os.rename(stage, dest)
    print(dest.resolve(), result["sha256"])


if __name__ == "__main__":
    {"assemble": assemble, "publish": publish}[sys.argv[1]]()

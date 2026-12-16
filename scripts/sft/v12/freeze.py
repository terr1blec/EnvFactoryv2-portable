"""Freeze on task inputs only, before accessing any teacher attempts (HPC4)."""

import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

ROOT = Path("outputs")
OLD = ROOT / "p1_step_20261213"


def sources():
    for b in range(1, 11):
        (root,) = ROOT.glob(f"sft_batch{b}_*")
        for part in "ab" if b >= 7 else [""]:
            prefix = f"batch{b}{part}" if b > 1 else "hard229"
            if part:
                prefix += "_b200" if part == "a" else "_h100"
            path = root / (
                prefix + ("_train_clean.jsonl" if b == 8 else "_train.jsonl")
            )
            attempts = (
                "attempts_"
                + (f"b{b}{part}_" if part else "")
                + ("dynk" if b >= 8 else "k8")
            )
            yield str(b) + part, path, root / (attempts + ".jsonl")


def read(path):
    with path.open() as f:
        for line in f:
            yield json.loads(line)


def dump(path, obj):
    with path.open("x") as f:
        json.dump(obj, f, sort_keys=True, indent=2)


def keys(r):
    return {("env", e) for e in r["envs"]} | {
        (k, r[k])
        for k in ("eco", "family", "group", "base", "life", "query", "opening", "input")
    }


def freeze(dest):
    dest.mkdir(parents=True, exist_ok=False)
    mapping = json.loads(Path("configs/ecosystem_config_verified.json").read_text())
    old = {r["task_id"] for r in read(OLD / "dev_locked/development.jsonl")}
    pool, batches, eligible, raw = {}, {}, defaultdict(list), {}
    for b, path, attempts in sources():
        batches[b] = {
            "path": str(path),
            "attempts": str(attempts),
            "sha": sha256(path.read_bytes()).hexdigest(),
        }
        for row in read(path):
            t, m = row["id"], row["metadata"]
            envs = sorted(m["envs"])
            (eco,) = [
                k for k, v in mapping.items() if set(envs) <= v["environments"].keys()
            ]
            i = m["input_identity"]
            life = t.split(":")[0].split("__")[0]
            # Non-family exports carry no base digest. Keep their entire ecosystem
            # and all constituent environments disjoint, not just the opening.
            legacy = "legacy:" + life
            if "__" in t and not m.get("base_world_sha256"):
                raise ValueError(t)
            r = {
                "batch": b,
                "eco": eco,
                "envs": envs,
                "family": m.get("family_id", legacy),
                "group": m.get("split_group", legacy),
                "life": life,
                "base": m.get("base_world_sha256", legacy),
                "input": i["digest"],
                "query": i["component_hashes"]["query"],
                "opening": i["component_hashes"]["opening"],
                "phase": m["phase_id"][:7],
                "level": m["difficulty"]["level"],
            }
            if not all(r.values()) or t in pool:
                raise ValueError(f"Missing lineage or duplicate task {t}")
            pool[t] = r
            if b in ("8a", "8b", "9a", "9b", "10a", "10b") and t not in old:
                eligible[eco].append(t)
                raw[t] = row

    # Use unseen batches only. Reserve entire named ecosystems, not just exact menus.
    # Prefer distinct worlds, then balance within each phase/difficulty stratum.
    chosen, blocked, strata = [], set(), Counter()

    def rank(t):
        r = pool[t]
        return (
            strata[r["level"], r["phase"]],
            sha256(("v12/" + t).encode()).hexdigest(),
        )

    for eco in sorted(
        eligible, key=lambda e: (-len({pool[t]["base"] for t in eligible[e]}), e)
    ):
        pending = set(eligible[eco])
        while pending and len(chosen) < 60:
            t = min(pending, key=rank)
            pending.remove(t)
            r = pool[t]
            lineage = {
                r[k] for k in ("family", "group", "base", "life", "opening", "query")
            }
            if blocked & lineage:
                continue
            chosen.append(t)
            blocked.update(lineage)
            strata[r["level"], r["phase"]] += 1
    if len(chosen) != 60:
        raise ValueError("Insufficient held-out tasks")
    forbidden = set.union(*(keys(pool[t]) for t in chosen))
    train = sorted(t for t in pool if not forbidden & keys(pool[t]))
    unused = sorted(pool.keys() - set(chosen) - set(train))
    dump(
        dest / "split.json",
        {
            "pool": pool,
            "batches": batches,
            "train": train,
            "dev": chosen,
            "quarantine": unused,
        },
    )
    with (dest / "development.jsonl").open("x") as f:
        for t in chosen:
            for item in raw[t]["metadata"]["envs"].values():
                rel = Path(item["path"])
                if rel.parent != Path("envs"):
                    raise ValueError(rel)
                payload = (
                    Path(batches[pool[t]["batch"]]["path"]).parent / rel
                ).read_bytes()
                if sha256(payload).hexdigest() != item["sha256"]:
                    raise ValueError(rel)
                (dest / "envs").mkdir(exist_ok=True)
                if not (dest / rel).exists():
                    (dest / rel).write_bytes(payload)
                if (dest / rel).read_bytes() != payload:
                    raise ValueError(rel)
            print(json.dumps(raw[t], ensure_ascii=False), file=f)
    for ids in (pool, train, chosen, unused):
        print(
            len(ids),
            Counter(pool[t]["batch"] for t in ids),
            Counter(pool[t]["phase"] for t in ids),
            Counter(pool[t]["level"] for t in ids),
        )
    print("reserved ecosystems", Counter(pool[t]["eco"] for t in chosen))
    print("split", sha256((dest / "split.json").read_bytes()).hexdigest())


if __name__ == "__main__":
    freeze(Path(sys.argv[1]))

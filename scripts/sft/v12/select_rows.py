"""Integer selection on measured label counts. Never relax gates for a release."""

import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

from .freeze import dump, keys, read

CAP = {"easy": 2, "medium": 3, "hard": 4}
BOUNDS = {
    "phase_0": (45, 50),
    "phase_1": (43, 48),
    "phase_2": (5, 8),
    "recovery": (10, 15),
}


def receipts(path, arrow=None):
    done = json.loads((path / "done0").read_text())
    rows = []
    for i in range(done["ranks"]):
        if json.loads((path / f"done{i}").read_text())["rows"] != done["rows"]:
            raise ValueError("Shard length mismatch")
        shard = json.loads((path / f"done{i}").read_text())
        if shard["sha256"] != arrow or shard["model"] != done["model"]:
            raise ValueError("Stale acceptance shard")
        rows.extend(read(path / f"rank{i}.jsonl"))
    rows.sort(key=lambda r: r["index"])
    if [r["index"] for r in rows] != list(range(done["rows"])):
        raise ValueError("Missing native receipts")
    return rows


def totals(rows):
    labels = sum(r["labels"] for r in rows)
    mass = {
        k: sum(r["labels"] for r in rows if k in (r["phase"], r["kind"]))
        for k in BOUNDS
    }
    counts = Counter(r["task"] for r in rows)
    flags = [
        k
        for k, (lo, hi) in BOUNDS.items()
        if not lo * labels <= 100 * mass[k] <= hi * labels
    ]
    if not 3300 <= len(rows) <= 4000:
        flags.append("rows")
    if not 25_000_000 <= labels <= 30_000_000:
        flags.append("labels")
    return dict(
        rows=len(rows),
        tasks=len(counts),
        distribution=Counter(counts.values()),
        max_length=max(r["tokens"] for r in rows),
        phase_labels=mass,
        percent={k: round(v * 100 / labels, 4) for k, v in mass.items()},
        blocked=flags,
        steps_3epochs=3 * ((len(rows) + 31) // 32),
        kind=Counter(r["kind"] for r in rows),
        **{
            k: sum(r.get(k, 0) for r in rows)
            for k in (
                "labels",
                "think",
                "call",
                "final",
                "other",
                "tokens",
                "calls",
                "errors",
                "masked",
                "stripped",
                "leak",
                "over",
                "null",
                "contract",
            )
        },
    )


def validate(rows, split):
    held = set.union(*(keys(split["pool"][t]) for t in split["dev"]))
    n, rec, actions = Counter(), Counter(), set()
    for r in rows:
        t = r["task"]
        item = split["pool"][t]
        n[t] += 1
        rec[t] += int(r["kind"] == "recovery")
        if (
            t not in split["train"]
            or keys(item) & held
            or n[t] > CAP[item["level"]]
            or rec[t] > 1
            or (t, r["actions"]) in actions
            or "reject" in r
            or r["tokens"] > 65536
            or any(item[k] != r[k] for k in ("level", "phase", "batch"))
        ):
            raise ValueError("Isolation, quota, duplicate or admission failure")
        actions.add((t, r["actions"]))


def choose(rows):
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import coo_matrix

    groups = defaultdict(list)
    for i, r in enumerate(rows):
        groups[r["task"]].append(i)
    rr, cc, vv, lb, ub = [], [], [], [], []

    def add(ids, low, high, weights=None):
        rr.extend([len(lb)] * len(ids))
        cc.extend(ids)
        vv.extend([1] * len(ids) if weights is None else weights)
        lb.append(low)
        ub.append(high)

    caps = Counter()
    for ids in groups.values():
        by_action = defaultdict(list)
        rec = []
        for i in ids:
            by_action[rows[i]["actions"]].append(i)
            if rows[i]["kind"] == "recovery":
                rec.append(i)
        cap = CAP[rows[ids[0]]["level"]]
        add(ids, 1, cap)
        clean = [i for i in ids if rows[i]["kind"] == "clean"]
        if clean and rec:
            add(clean, 1, cap)
        if rec:
            add(rec, 0, 1)
        for same in by_action.values():
            if len(same) > 1:
                add(same, 0, 1)
        # Relax duplicate constraints for a conservative upper bound on labels.
        possible = sorted(clean, key=lambda i: -rows[i]["labels"])
        if rec:
            best = max(rows[i]["labels"] for i in rec)
            caps["recovery_labels"] += best
        weights = [rows[i]["labels"] for i in possible] + ([best] if rec else [])
        caps["labels"] += sum(sorted(weights, reverse=True)[:cap])
        caps["rows"] += min(len(by_action), cap, len(weights))

    n = len(rows)
    labels = np.array([r["labels"] for r in rows])
    for k, (lo, hi) in BOUNDS.items():
        mask = np.array([k in (r["phase"], r["kind"]) for r in rows])
        add(range(n), 0, np.inf, labels * (100 * mask - lo) / 100000)
        add(range(n), -np.inf, 0, labels * (100 * mask - hi) / 100000)

    def solve(strict):
        if strict:
            add(range(n), 3300, 4000)
            add(range(n), 25000, 30000, labels / 1000)
        mat = coo_matrix((vv, (rr, cc)), shape=(len(lb), n)).tocsc()
        result = milp(
            -1 - labels / 10000,
            integrality=np.ones(n),
            bounds=Bounds(0, 1),
            constraints=LinearConstraint(mat, lb, ub),
            options={"mip_rel_gap": 0.0005, "time_limit": 90},
        )
        if result.x is None:
            raise ValueError(result.message)
        return [r for r, x in zip(rows, result.x) if x > 0.5]

    caps["with_recovery_share"] = 10 * caps["recovery_labels"]
    feasible = (
        caps["rows"] >= 3300
        and min(caps["labels"], caps["with_recovery_share"]) >= 25_000_000
    )
    return solve(feasible), caps


def plan(root, dest, dirs):
    split = json.loads((root / "split.json").read_text())
    all_rows = [r for d in dirs for r in receipts(d)]
    valid = [r for r in all_rows if "reject" not in r]
    valid.sort(key=lambda r: (r["task"], r["rep"]))
    selected, caps = choose(valid)
    validate(selected, split)
    selected.sort(
        key=lambda r: sha256(f"12/{r['task']}/{r['rep']}".encode()).hexdigest()
    )
    summary = {
        "eligible": totals(valid),
        "maximum": caps,
        "selected": totals(selected),
        "rejects": Counter(r["reject"] for r in all_rows if "reject" in r),
    }
    print(summary)
    dest.mkdir(parents=True, exist_ok=False)
    dump(dest / "plan.json", summary)
    dump(dest / "chosen.json", selected)
    selected_count = Counter(r["task"] for r in selected)
    potential = defaultdict(set)
    for r in valid:
        potential[r["task"]].add(r["actions"])
    dump(
        dest / "shortfall.json",
        {
            t: dict(
                **split["pool"][t],
                actions=len(potential[t]),
                selected=selected_count[t],
                cap=CAP[split["pool"][t]["level"]],
            )
            for t in split["train"]
            if selected_count[t] < CAP[split["pool"][t]["level"]]
        },
    )


if __name__ == "__main__":
    root, dest, *dirs = map(Path, sys.argv[1:])
    plan(root, dest, dirs)

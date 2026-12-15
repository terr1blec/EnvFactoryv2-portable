"""Measure environment reuse across frozen bundles; plan, never change, a cold split.

Selection sees task IDs, difficulty and snapshot identities only. The main
training pair, development set and probe remain read-only.
"""
import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
from pathlib import Path

from scripts.analysis.sft_coverage import rows
from src.utils.hashing import sha256_file, sha256_json


@dataclass(frozen=True)
class Task:
    difficulty: str
    identity: str
    names: frozenset[str]
    sources: frozenset[str]
    states: frozenset[tuple[str, str]]

    @property
    def keys(self):
        return {("name", v) for v in self.names} | {("source", v) for v in self.sources}


def bundle(folder):
    summary = json.loads((folder / "summary.json").read_text())
    for key in ("receipt", "prompts"):
        if sha256_file(folder / (key + ".jsonl")) != summary[key]:
            raise ValueError("Frozen prompt bundle changed")
    # Measurements follow source order; prompts follow the probe selection.
    receipts = {}
    for receipt in rows(folder / "receipt.jsonl"):
        tid = receipt["task_id"]
        if tid in receipts:
            raise ValueError("Duplicate measurement")
        receipts[tid] = receipt
    checked, result = {}, {}
    for row in rows(folder / "prompts.jsonl"):
        tid, md = row["id"], row["metadata"]
        receipt = receipts.pop(tid, None)
        envs, state = md["envs"], md["initial_state"]
        level, digest = md["difficulty"]["level"], md["input_identity"]["digest"]
        if (receipt is None or digest != receipt["input_sha256"]
                or level != receipt["difficulty"] or not envs or set(envs) != set(state)):
            raise ValueError("Unmatched task, difficulty or initial state")
        parts = md["input_identity"]["component_hashes"]
        if (parts["opening"] != sha256_json(state)
                or parts["implementations"] != sha256_json({k: ref["sha256"] for k, ref in envs.items()})):
            raise ValueError("Opening or code differs from the graded task")
        for ref in envs.values():
            path = (folder / ref["path"]).resolve()
            if not path.is_relative_to((folder / "envs").resolve()):
                raise ValueError("Environment outside the snapshot directory")
            if path not in checked:
                checked[path] = sha256_file(path)
            if checked[path] != ref["sha256"]:
                raise ValueError("Environment implementation changed")
        result[tid] = Task(level, digest, frozenset(name.casefold() for name in envs),
                           frozenset(ref["sha256"] for ref in envs.values()),
                           frozenset((ref["sha256"], sha256_json(state[name], strict=True))
                                     for name, ref in envs.items()))
    if not result or receipts or len(result) != summary["tasks"]:
        raise ValueError("Missing tasks")
    return result


def select_training(prompts, pair):
    path = pair / "paired_equal.jsonl"
    summary = json.loads((pair / "summary.json").read_text())
    if sha256_file(path) != summary["sha256"][path.name]:
        raise ValueError("Training pair changed")
    counts = Counter()
    for row in rows(path):
        md = row["metadata"]
        tid = md["task_id"]
        if tid not in prompts or prompts[tid].identity != md["input_sha256"]:
            raise ValueError("Unverified training task")
        counts[tid] += 1
    if not counts or set(counts.values()) != {4}:
        raise ValueError("Expected four equal-arm positions per task")
    return {key: prompts[key] for key in counts}


def compare(train, dev):
    if not train or not dev:
        raise ValueError("Empty train or holdout")
    seen = set().union(*(t.sources for t in train.values()))
    tested = set().union(*(t.sources for t in dev.values()))
    states = set().union(*(t.states for t in train.values()))
    keys = set().union(*(t.keys for t in train.values()))
    menus = {t.sources for t in train.values()}
    identities = {t.identity for t in train.values()}
    return dict(train=len(train), dev=len(dev), common_ids=len(train.keys() & dev.keys()),
                common_inputs=sum(t.identity in identities for t in dev.values()),
                train_sources=len(seen), dev_sources=len(tested), shared_sources=len(seen & tested),
                identical_source_sets=sum(t.sources in menus for t in dev.values()),
                all_sources_seen=sum(t.sources <= seen for t in dev.values()),
                no_sources_seen=sum(t.sources.isdisjoint(seen) for t in dev.values()),
                cold=sum(t.keys.isdisjoint(keys) for t in dev.values()),
                tasks_sharing_initial_component=sum(bool(t.states & states) for t in dev.values()))


def plan(train, dev, quota, *, require_seen=False, seed=20261213):
    """Minimize the union of removed training tasks, not individual overlap counts."""
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp
    from scipy.sparse import coo_matrix

    if (not quota or any(type(n) is not int or n < 0 for n in quota.values())
            or not sum(quota.values())):
        raise ValueError("Need nonnegative integer stratum quotas")
    seen = set().union(*(t.sources for t in train.values()))
    candidates = sorted(i for i, t in dev.items() if t.difficulty in quota
                        and (not require_seen or t.sources <= seen))
    if not candidates or not train:
        raise ValueError("No eligible split")
    owners = defaultdict(set)
    train_ids = sorted(train)
    for tid in train_ids:
        for key in train[tid].keys:
            owners[key].add(tid)
    conflicts = {i: set().union(*(owners[k] for k in dev[i].keys)) for i in candidates}
    m, n = len(candidates), len(train) + len(candidates)
    col = {t: j for j, t in enumerate(train_ids, m)}
    # One inequality per edge: selecting a dev task forces every neighbor out.
    edges = [(j, col[t]) for j, i in enumerate(candidates) for t in sorted(conflicts[i])]
    entries = [(r, j, sign) for r, edge in enumerate(edges) for j, sign in zip(edge, (1, -1))]
    for r, level in enumerate(quota, len(edges)):
        entries.extend((r, j, 1) for j, i in enumerate(candidates) if dev[i].difficulty == level)
    row, column, data = zip(*entries)
    matrix = coo_matrix((data, (row, column)), shape=(len(edges) + len(quota), n)).tocsc()
    limits = list(quota.values())
    constraints = LinearConstraint(matrix, [-np.inf] * len(edges) + limits, [0] * len(edges) + limits)
    # The whole tie-break term is smaller than one training task.
    cost = np.r_[np.random.default_rng(seed).random(m) / (m + 1), np.ones(len(train))]
    solution = milp(cost, integrality=1, bounds=Bounds(0, 1), constraints=constraints,
                    options={"mip_rel_gap": 0.0, "time_limit": 60})
    if not solution.success:
        raise ValueError("No certified split for these quotas")
    selected = {k: dev[k] for j, k in enumerate(candidates) if solution.x[j] > .5}
    dropped = set().union(*(conflicts[k] for k in selected))
    kept = {k: v for k, v in train.items() if k not in dropped}
    if (Counter(t.difficulty for t in selected.values()) != Counter(quota)
            or len(dropped) != int(solution.fun) or not kept):
        raise ValueError("Invalid split certificate")
    after = compare(kept, selected)
    if after["cold"] != len(selected) or after["common_inputs"] or after["common_ids"]:
        raise ValueError("Cold split still overlaps")
    return dict(seed=seed, quota=quota, require_seen=require_seen, selected=sorted(selected),
                excluded_train=sorted(dropped), retained_train=sorted(kept),
                before=compare(train, selected), after=after, full_dev_after=compare(kept, dev))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("train_prompts", type=Path)
    parser.add_argument("dev_prompts", type=Path)
    parser.add_argument("--pair", type=Path, required=True)
    parser.add_argument("--quota", type=int, nargs=3, metavar=("EASY", "MEDIUM", "HARD"))
    parser.add_argument("--require-seen", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.require_seen and not args.quota:
        parser.error("--require-seen needs --quota")
    train = select_training(bundle(args.train_prompts), args.pair)
    dev = bundle(args.dev_prompts)
    report = dict(overlap=compare(train, dev),
                  sources=[sha256_file(d / "summary.json") for d in (args.train_prompts, args.dev_prompts, args.pair)])
    if args.quota:
        report["plan"] = plan(train, dev, dict(zip(("easy", "medium", "hard"), args.quota)),
                              require_seen=args.require_seen)
    with args.out.open("x") as out:
        json.dump(report, out, indent=2)
    print(report["overlap"])


if __name__ == "__main__":
    main()

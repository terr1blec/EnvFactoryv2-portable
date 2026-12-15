"""Join actual Swift labels to independent replay receipts and sample by task.

Run on a fresh directory. pool.jsonl and task_equal.jsonl are the primary SFT views.
action_rescue.jsonl is a separate, thought-free ablation for uncovered tasks.
recovery_staging.jsonl changes the labels; audit it separately before use.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryFile

from scripts.analysis.sft_coverage import rows
from scripts.sft import build_teacher_sft as sft
from scripts.sft.clean_shared_sft import decode_row
from scripts.sft.plan_teacher import index_catalog, keys, write
from scripts.sft.screen_reasoning import flagged
from src.utils.hashing import sha256_json


def identity(record):
    return record["task_id"], record["rep"]


def index(paths):
    result = {}
    for path in paths:
        for item in rows(path):
            key = identity(item)
            if key in result or type(key[1]) is not int:
                raise ValueError(f"Invalid or duplicate receipt: {key}")
            result[key] = item
    return result


def calls_of(messages):
    start = sft.current_phase_start(messages)
    return [(i, sft.loads_strict(m["content"])) for i, m in enumerate(messages)
            if i >= start and m["role"] == "tool_call"]


def saturated_tasks(replay):
    """Require every teacher slot, not eight positives including retries or cutoffs."""
    wins = defaultdict(set)
    for (task, rep), item in replay.items():
        if item["status"] == "verified" and item["term"] == "completed" and item["success"] is True:
            wins[task].add(rep)
    return {task for task, reps in wins.items() if reps == set(range(8))}


def consistent_replay(primary, other):
    """Check the executed trace and verdict, not version-specific credit weights."""
    if primary["status"] != "verified" or other["status"] != "verified":
        return False
    fields = ("task_id", "rep", "input_sha256", "tools_sha256", "grade_fcn_sha256", "trajectory_sha256",
              "actions_sha256", "state_sha256", "grade_report_sha256", "difficulty", "n_calls", "term", "success", "coarse",
              "shaped", "constraints", "collateral", "delivery", "subgoals", "missed", "failed",
              "invalid", "changes")
    return all(field in primary and field in other and primary[field] == other[field] for field in fields)


def action_mode(task):
    return task.get("expected_action_mode") or task.get("reference_review", {}).get("expected_action_mode")


def check_wire(row, native, wire):
    if (not wire or identity(wire) != identity(native) or wire["argument_parser"] != "schema-v2"
            or wire["tokenizer_sha256"] != native["tokenizer_sha256"]
            or wire["target_sha256"] != native["target_sha256"]):
        raise ValueError("Missing or mismatched Qwen history receipt")
    if wire["issues"]:
        return "wire_" + sorted(wire["issues"])[0]
    messages = row["messages"]
    flags = [m.get("loss") is not False for m in messages[sft.current_phase_start(messages):]
             if m["role"] == "tool_call"]
    lengths = wire["lengths"]
    n_context = sum(m["role"] == "tool_call" for m in row["messages"]) - sum(flags)
    if (not lengths or any(type(x) is not int or x < 0 for x in lengths) or lengths[-1] == 0
            or flags != [size > 0 for size in lengths[:-1]] or wire["context_calls"] != n_context):
        raise ValueError("Qwen call or mask alignment changed")
    return None


def check(row, tools, native, replay, task, wire):
    """Never trust a join on row number, or a 'success' inferred from the transcript."""
    md = row["metadata"]
    if identity(md) != identity(native) or sha256_json(row, strict=True) != native["sha256"]:
        raise ValueError("Wrong Swift row for native receipt")
    if not native["upstream_mask"] or native["argument_parser"] != "schema-v2" or native["max_length"] != 65536:
        raise ValueError("Wrong native protocol")
    sft.mask_call_batches(row["messages"])
    if sha256_json(row, strict=True) != native["target_sha256"]:
        raise ValueError("Masks changed since native admission")
    if native["problems"]:
        return native["problems"][0]
    if issue := check_wire(row, native, wire):
        return issue
    if flagged(row["messages"]):
        return "grader_speculation"
    if md.get("reasoning_view") == "action_only" and (native["native"].get("think") or not md.get("original_row_sha256")):
        raise ValueError("Invalid action-only provenance or reasoning labels")
    if not replay or replay["status"] != "verified":
        return replay["status"] if replay else "missing_replay"
    if (identity(replay) != identity(md) or task["task_id"] != md["task_id"]
            or md["trajectory_sha256"] != replay["trajectory_sha256"]
            or task["input_sha256"] != md["input_sha256"] or task["input_sha256"] != replay["input_sha256"]
            or task["grade_fcn_sha256"] != md["grade_fcn_sha256"]
            or task["grade_fcn_sha256"] != replay["grade_fcn_sha256"]
            or task["tools_sha256"] != replay["tools_sha256"] or task["tools_sha256"] != sha256_json(tools)
            or task["difficulty"] != md["difficulty"] or md["difficulty"] != replay["difficulty"]):
        raise ValueError("Frozen task, menu, grade or trajectory changed")
    calls = calls_of(row["messages"])
    actions = [(c["name"], c["arguments"]) for _, c in calls]
    if sha256_json(actions, strict=True) != replay["actions_sha256"] or len(calls) != replay["n_calls"]:
        raise ValueError("Not the actions actually executed")
    if (replay["term"] != "completed" or replay["success"] is not True or replay["coarse"] != 1
            or replay["collateral"] is not True or replay["constraints"] or replay["missed"]):
        return "not_strict"
    if task["status"] != "ready":
        return task["status"]
    if replay["step_status"] != "ok":
        return replay["step_status"]
    if md.get("expected_action_mode") != task.get("expected_action_mode"):
        raise ValueError("Action mode differs from the qualified task")
    if action_mode(task) == "readonly_reply" and replay["changes"]:
        return "readonly_effect"
    if replay["invalid"]:
        return "invalid_context_call"
    if any(row["messages"][calls[i][0]].get("loss") is not False for i in replay["failed"]):
        return "supervised_failure"
    measured = native["native"]
    if (not 0 < measured["labels"] <= measured["tokens"] <= 65536 or not measured["final"]
            or measured["calls"] != sum(row["messages"][i].get("loss") is not False for i, _ in calls)):
        raise ValueError("Invalid supervision counts")
    return None


def characterize(row, replay, native):
    messages = row["messages"]
    calls = calls_of(messages)
    names = [c["name"] for _, c in calls]
    supervised = {j for j, (i, _) in enumerate(calls) if messages[i].get("loss") is not False}
    changes = set(replay["changes"])

    def paths(field):
        return sorted({(names[a], names[b]) for a, b in replay[field] if {a, b} <= supervised})

    discovery, readback = paths("discovery"), paths("readback")
    linked = {(a, b) for a, b, amount in replay.get("links", []) if amount > 0}
    credited = {i for i, _, gain in replay.get("positive", []) if gain > 0}
    cross_write = [(a, b) for a, b in replay["discovery"]
                   if {a, b} <= supervised and b in changes and (a, b) in linked]
    checked_write = [(a, b) for a, b in replay["readback"]
                     if {a, b} <= supervised and a in credited]
    # Strategy proxy: implementation path, not argument IDs or permutations of a read batch.
    writes = [names[i] for i in sorted(changes & supervised)]
    signature = [name for i, name in enumerate(writes) if not i or name != writes[i - 1]]
    strategy = sha256_json([signature or sorted(set(names)), discovery, readback])
    labels = native["native"]
    md = row["metadata"]
    md.update(sft.phase_behavior(messages))
    md.update(actual_state_changes=len(changes), supervised_state_changes=len(changes & supervised),
              token_length=labels["tokens"], tokenizer_mode="swift_template_exact:qwen3_5:" + native["model"])
    _, longest, meta = sft.reasoning_metrics(messages)
    return dict(task_id=md["task_id"], rep=md["rep"], difficulty=md["difficulty"],
                action_only=md.get("reasoning_view") == "action_only",
                input_sha256=md["input_sha256"], state_sha256=replay["state_sha256"],
                actions_sha256=replay["actions_sha256"], strategy=strategy,
                clean=not replay["failed"] and not meta, failures=len(replay["failed"]),
                discovery=bool(discovery), readback=bool(readback),
                cross_write=bool(cross_write), cross_write_steps=cross_write,
                precision=bool(checked_write and (replay["delivery"] or replay["subgoals"] > 1)),
                readback_steps=checked_write,
                long_think_chars=longest, meta_gaming=bool(meta), required_nulls=native["required_nulls"],
                labels=labels["labels"], tokens=labels["tokens"], think=labels.get("think", 0),
                call=labels.get("call", 0), final=labels["final"], row_sha256=sha256_json(row, strict=True))


def rotation(candidates, seed):
    """Prefer a different strategy first, a different trace second, then wrap."""
    variants, seen = defaultdict(list), set()
    for c in sorted(candidates, key=lambda x: (x["meta_gaming"], x["failures"], x["tokens"],
                                                sha256_json([seed, x["actions_sha256"]]))):
        if c["actions_sha256"] in seen:
            continue
        seen.add(c["actions_sha256"])
        variants[c["strategy"]].append(c)
    return [group[i] for i in range(max(map(len, variants.values()))) for group in variants.values() if i < len(group)]


def recovery_suffix(row, failed):
    """Retain the real observation context. Never splice branches or teach the failed prefix."""
    if not failed:
        return False
    messages = row["messages"]
    calls = calls_of(messages)
    end = calls[max(failed)][0]
    while end < len(messages) and messages[end]["role"] == "tool_call":
        end += 1
    if not any(i > end and messages[i].get("loss") is not False for i, _ in calls):
        return False
    for m in messages[:end]:
        if m["role"] in ("assistant", "tool_call"):
            m["loss"] = False
            if "loss_scale" in m:
                m["loss_scale"] = 0.0
    row["metadata"].update(sft.phase_behavior(messages))
    row["metadata"].pop("supervised_state_changes", None)
    return True


def repair_queue(replays, pool):
    for r in replays.values():
        if r["status"] != "verified" or r["success"]:
            continue
        if not r["collateral"] or r["constraints"]:
            route = "safety_review"
        elif r["term"] != "completed":
            route = "budget"
        elif r["missed"] == 0 and r.get("delivery"):
            route = "delivery_only"
        elif r["coarse"] > 0 and r["missed"] == 1:
            route = "near_miss"
        elif r["shaped"] > 0:
            route = "partial"
        else:
            route = "reachability"
        yield {**{k: r[k] for k in ("task_id", "rep", "input_sha256", "state_sha256", "missed", "term")},
               "route": route, "verified_siblings": [c["rep"] for c in pool.get(r["task_id"], ())]}


def summarize(records):
    return dict(rows=len(records), tasks=len({r["task_id"] for r in records}),
                hard_tasks=len({r["task_id"] for r in records if r["difficulty"] == "hard"}),
                strategies=len({(r["task_id"], r["strategy"]) for r in records}),
                required_null_rows=sum(bool(r["required_nulls"]) for r in records),
                **{k: sum(r[k] for r in records) for k in (
                    "tokens", "labels", "think", "call", "final", "discovery", "cross_write", "readback", "precision",
                    "clean", "teacher_8_of_8", "required_nulls", "meta_gaming")})


def effect_summary(records):
    """Report observed effects, not verbs. A no-op or refusal is not necessarily a read."""
    counts = Counter()
    for r in records:
        n = r["changes"]
        counts["no_change" if not n else "change_1_to_3" if n <= 3 else "change_4_plus"] += 1
        counts["name_count_disagrees"] += n != r["name_write_calls"]
        counts["name_readonly_but_changed"] += bool(n) and not r["name_write_calls"]
        counts["readonly_contract_no_change"] += r.get("expected_action_mode") == "readonly_reply" and n == 0
    return counts


def prepare(sources, native_file, replay_files, catalog, heldout, out, rounds=3, seed=42, *,
            wire_file, reference_files=()):
    natives, replay = index([native_file]), index(replay_files)
    wire = index([wire_file])
    reference = index(reference_files)
    if set(wire) != {k for k, r in natives.items() if not r["problems"]}:
        raise ValueError("Incomplete or extra Qwen history receipts")
    if reference_files and replay.keys() != reference.keys():
        raise ValueError("Incomplete double replay")
    if any(a.samefile(b) for a in replay_files for b in reference_files):
        raise ValueError("Independent replay files required")
    if reference_files and any(r["status"] == "verified" and (
            not r.get("trajectory_sha256") or not r.get("grade_report_sha256"))
            for group in (replay, reference) for r in group.values()):
        raise ValueError("Regenerate legacy receipts with trajectory_sha256 and grade_report_sha256")
    if rounds < 1 or len({n["tokenizer_sha256"] for n in natives.values()}) != 1:
        raise ValueError("Need positive rounds and exactly one native tokenizer")
    reserved = set().union(*(keys(x) for x in heldout))
    stable = {k: v for k, v in replay.items() if not reference_files or consistent_replay(v, reference[k])}
    saturated = saturated_tasks(stable)
    destination = out
    if destination.exists():
        raise FileExistsError(destination)
    out = destination.with_name(destination.name + ".incomplete")
    out.mkdir(parents=True, exist_ok=False)
    pool, offsets, rejected, recovery = defaultdict(list), {}, [], 0
    effects = {}
    alternatives = defaultdict(list)
    with ((out / "pool.jsonl").open("x+b") as spool,
          (out / "recovery_staging.jsonl").open("x") as repairs,
          TemporaryFile(dir=out) as actions):
        for source in sources:
            with source.open() as lines:
                for line in lines:
                    row, tools, _, _ = decode_row(line)
                    key = identity(row["metadata"])
                    tid, rep = key
                    task, receipt, r = catalog[tid], natives.pop(key), replay.get(key)
                    reason = check(row, tools, receipt, r, task, wire.get(key))
                    if reason is None and key not in stable:
                        reason = "unstable_replay"
                    if reason is None and reserved & keys(task):
                        reason = "held_out"
                    if reason:
                        rejected.append(dict(task_id=tid, rep=rep, reason=reason))
                        continue
                    record = characterize(row, r, receipt)
                    record["teacher_8_of_8"] = tid in saturated
                    if record["action_only"]:
                        alternatives[tid].append(record)
                        offsets[key] = actions.tell()
                        actions.write((json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n").encode())
                        continue
                    effects[key] = dict(task_id=tid, rep=rep, expected_action_mode=action_mode(task),
                                        name_write_calls=row["metadata"]["actual_write_calls"],
                                        changes=len(r["changes"]), supervised_changes=row["metadata"]["supervised_state_changes"])
                    pool[tid].append(record)
                    offsets[key] = spool.tell()
                    spool.write((json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n").encode())
                    if recovery_suffix(row, r["failed"]):
                        repairs.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                        recovery += 1
        if natives or not pool:
            raise ValueError("Incomplete candidate set or empty pool")
        # A separate ablation, never silently mixed with full-thought supervision.
        rescue = []
        with (out / "action_rescue.jsonl").open("xb") as target:
            for tid in sorted(alternatives.keys() - pool.keys()):
                candidate = rotation(alternatives[tid], seed)[0]
                actions.seek(offsets[identity(candidate)])
                target.write(actions.readline())
                rescue.append(candidate)
        order = {tid: rotation(candidates, seed) for tid, candidates in pool.items()}
        schedule = []
        with (out / "task_equal.jsonl").open("xb") as target:
            for i in range(rounds):
                for tid in sorted(order, key=lambda x: sha256_json([seed, i, x])):
                    c = order[tid][i % len(order[tid])]
                    spool.seek(offsets[identity(c)])
                    target.write(spool.readline())
                    schedule.append(dict(c, round=i + 1))
    admitted = [r for group in pool.values() for r in group]
    write(out / "admitted.jsonl", admitted)
    write(out / "rescue_manifest.jsonl", rescue)
    write(out / "rounds.jsonl", schedule)
    write(out / "quarantine.jsonl", rejected)
    queue = list(repair_queue({k: v for k, v in stable.items() if k[0] in catalog
                               and not reserved & keys(catalog[k[0]]) and catalog[k[0]]["status"] == "ready"}, pool))
    write(out / "repair_review.jsonl", queue)
    write(out / "effects.jsonl", effects.values())
    summary = dict(seed=seed, rounds=rounds, double_replay=bool(reference_files), pool=summarize(admitted),
                   pool_effects=effect_summary(effects.values()),
                   equal=summarize(schedule), action_rescue=summarize(rescue),
                   action_only_candidates=sum(map(len, alternatives.values())),
                   recovery_staging=recovery, repair_routes=Counter(r["route"] for r in queue),
                   exclusions=Counter(x["reason"] for x in rejected))
    summary["sha256"] = {}
    for path in sorted(out.glob("*.jsonl")):
        with path.open("rb") as data:
            summary["sha256"][path.name] = hashlib.file_digest(data, "sha256").hexdigest()
    (out / "summary.json").write_text(json.dumps(summary, sort_keys=True, indent=2) + "\n")
    out.rename(destination)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", nargs="+", type=Path, required=True)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--wire", type=Path, required=True)
    parser.add_argument("--replays", nargs="+", type=Path, required=True)
    parser.add_argument("--reference", nargs="+", type=Path, default=[])
    parser.add_argument("--catalog", nargs="+", type=Path, required=True)
    parser.add_argument("--heldout", nargs="+", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(prepare(args.sources, args.native, args.replays, index_catalog(args.catalog),
                  index_catalog(args.heldout).values(), args.out, args.rounds, args.seed,
                  wire_file=args.wire, reference_files=args.reference))

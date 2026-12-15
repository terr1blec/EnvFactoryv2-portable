"""Stress-test funded ID links on frozen training worlds only.

First make the ID public to the attribution rule, without changing the world
or the policy. Then, where possible, swap just the consumer's ID with a real
sibling from the same observation. A failure shows sensitivity to the ID,
not that this particular lookup was necessary for a different policy.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import re

from scripts.analysis.audit_supervised_path import signature, source_attempts
from scripts.analysis.audit_write_ablation import run_fixed
from scripts.analysis.replay_teacher_credit import checked_tools, execute_frozen_calls, read_context
from scripts.sft.build_teacher_sft import validate_tool_args_against_schema
from scripts.sft.plan_teacher import write
from scripts.sft.prepare_curriculum import index
from src.rewards.grade_runtime import GRADE_TIMEOUT, assertion_outcomes, compile_grade_fcn
from src.rewards.step_credit import (
    STEP_CREDIT_VERSION, _link_reads, compute_credit, mentioned_ids, object_ids, safe,
)
from src.tools.tool_manager import get_snapshot_tool_manager
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory


def id_paths(value, path=()):
    """Keep object keys; two values in different array rows can be siblings."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from id_paths(item, path + (key,))
    elif isinstance(value, list):
        for item in value:
            yield from id_paths(item, path + (None,))
    elif object_ids(value):
        yield path, value


def alternatives(observation, old, used):
    def shape(s):
        return re.sub(r"[0-9]+", "#", re.sub(r"[A-Za-z]+", "A", s))

    paths = list(id_paths(observation))
    positions = {path for path, v in paths if v == old}
    return sorted({v for path, v in paths if path in positions and v not in used
                   and v != old and shape(v) == shape(old)})


def swap(event, old, new):
    """Only exact scalar fields or delimited IDs in the terminal delivery."""
    if event["name"] == FINAL_REPLY:
        pattern = rf"(?<![A-Za-z0-9_:-]){re.escape(old)}(?![A-Za-z0-9_:-])"
        return dict(event, result=re.sub(pattern, new, event["result"]))

    def replace(value):
        if isinstance(value, list):
            return [replace(v) for v in value]
        if isinstance(value, dict):
            return {k: replace(v) for k, v in value.items()}
        return new if value == old else value

    return dict(event, arguments=replace(event["arguments"]))


def witnesses(edges, candidates, probe):
    """One link can have several supporting IDs; don't pick the first one."""
    if set(probe(set())) != edges or probe(candidates):
        raise ValueError("Public-ID intervention did not suppress exactly the funded links")
    result = defaultdict(list)
    for value in sorted(candidates):
        for pair in probe(candidates - {value}):
            result[pair].append(value)
    if set(result) != edges:
        raise ValueError("Cannot reconstruct individual link support")
    return result


def fact_ids(report):
    """An offline precision/coverage ablation, not a condition on actor credit."""
    observed, matched = set(), set()
    for item in report.subgoals:
        for name, passed in assertion_outcomes(item).items():
            if passed:
                fact = item["evidence"][name]
                ids = object_ids(fact.get("observed"))
                observed.update(ids)
                matched.update(ids & object_ids(fact.get("expected")))
    return observed, matched


def trial(events, j, modified, schema, manager, grade, initial, base, rec):
    if modified == events[j]:
        raise ValueError("Intervention missed the target")
    if events[j]["name"] != FINAL_REPLY and validate_tool_args_against_schema(
            modified["name"], modified["arguments"], schema):
        return dict(outcome="schema_rejected")
    altered = events.copy()
    altered[j] = modified
    report, state, changed, errors = run_fixed(manager, grade, initial, altered)
    outcome = ("grader_error" if report.error else "gate" if not safe(report)
               else "passed" if report.success else "missed")
    return dict(outcome=outcome, changed_observations=changed, new_errors=errors,
                same_state=signature(state) == rec["state_sha256"],
                same_report=not report.error and signature(report.to_dict()) == rec["grade_report_sha256"],
                delta=None if report.error else base.shaped_reward - report.shaped_reward)


def multi_trials(ids, observation, used, observed, matched, run):
    """Vary one witness at a time, without dividing a link's credit across IDs."""
    plans = [(old, alternatives(observation, old, used)) for old in sorted(ids)]
    if len(plans) < 2 or sum(len(choices) for _, choices in plans) > 128:
        raise ValueError("Expected a bounded multi-ID experiment")
    return [dict(observed=old in observed, matched=old in matched,
                 swaps=[run(old, new) for new in choices]) for old, choices in plans]


def omission(event, value, schema, run):
    """Omit only this ID, never a containing list or another required value."""
    paths = [path for path, v in id_paths(event["arguments"]) if v == value]
    if not paths or any(len(p) != 1 for p in paths):
        return dict(outcome="nested")
    fields = sorted(p[0] for p in paths)
    if set(fields).intersection(schema.get("required", ())):
        return dict(outcome="required", fields=fields)
    kept = {k: v for k, v in event["arguments"].items() if k not in fields}
    return dict(fields=fields, **run(dict(event, arguments=kept)))


def audit_task(row, attempt, rec, orders, *, remaining=False, multiple=False, omit_optional=False):
    if remaining + multiple + omit_optional > 1:
        raise ValueError("Keep each intervention in a separate receipt")
    md, initial = row["metadata"], row["metadata"]["initial_state"]
    manager = get_snapshot_tool_manager(md["envs"])
    tools, status = checked_tools(row, manager, orders)
    schema = {t["function"]["name"]: t for t in tools}
    traj = attempt["executed_trajectory"]
    events = normalize_trajectory(traj)
    calls = events[:-1]
    if (rec["credit_version"] != STEP_CREDIT_VERSION or rec["status"] != "verified" or not rec["success"]
            or rec["term"] != "completed" or attempt["termination_reason"] != "completed"
            or not rec["links"] or rec["step_status"] != "ok" or rec["failed"] or rec["invalid"]
            or status == "tool_identity_mismatch" or signature(tools) != rec["tools_sha256"]
            or md["input_identity"]["digest"] != rec["input_sha256"]
            or md["grade_fcn_sha256"] != rec["grade_fcn_sha256"] or signature(traj) != rec["trajectory_sha256"]
            or attempt["messages"][:len(row["prompt"])] != row["prompt"] or events[-1]["name"] != FINAL_REPLY
            or rec["n_calls"] != len(calls)
            or signature([(e["name"], e["arguments"]) for e in calls]) != rec["actions_sha256"]):
        raise ValueError("Expected an unchanged, clean training attempt with a funded link")
    factual = execute_frozen_calls(manager, schema, initial, calls)
    if (factual["status"] != "exact" or factual["trace"].error or factual["invalid"]
            or signature(factual["actual"]) != rec["state_sha256"]):
        raise ValueError("Factual trajectory changed")
    final, updates = factual["actual"], factual["trace"].updates
    grade = compile_grade_fcn(md["grade_fcn"], execution_timeout=GRADE_TIMEOUT)
    base = grade.evaluate(traj, initial, final, include_final_reply=True)
    context = read_context(row, attempt, tools, len(calls), rec["link_share"])
    if (not context or base.error or not base.success or signature(base.to_dict()) != rec["grade_report_sha256"]):
        raise ValueError("Factual grade or calling turns changed")
    expected = dict(success=True, coarse_reward=rec["coarse"], shaped_reward=rec["shaped"],
                    grade_report_sha256=rec["grade_report_sha256"])
    direct = compute_credit(grade, initial, final, traj, updates, expected, shaped=True)
    if direct["status"] != "ok" or not math.isclose(direct["mass"], rec["mass"], abs_tol=1e-9):
        raise ValueError("Direct support changed")
    amounts = {(i, j): gain for i, j, gain in rec["links"]}
    if len(amounts) != len(rec["links"]):
        raise ValueError("Duplicate link")

    def probe(public):
        ctx = dict(context, known=set(context["known"]) | public)
        # Only clean, schema-valid and successful calls enter this experiment.
        links = _link_reads(grade, base, events, updates, initial, final, ctx, direct["gains"].copy(),
                            [True] * len(calls) + [bool(base.delivery)])
        if not public and {(i, j): g for i, j, g in links} != amounts:
            raise ValueError("Factual attribution changed")
        return {(i, j) for i, j, _ in links}

    observations, used = {}, {}
    candidates = set()
    for i, j in amounts:
        raw = events[i]["result"]
        observations[i] = json.loads(raw) if isinstance(raw, str) else raw
        used[j] = (set(mentioned_ids(events[j]["result"])) if j == len(calls)
                   else object_ids(events[j]["arguments"]))
        candidates.update(used[j] & object_ids(observations[i]))
    support = witnesses(set(amounts), candidates, probe)
    observed, matched = fact_ids(base)
    for (i, j), gain in sorted(amounts.items()):
        ids = support[i, j]
        info = dict(source=i, target=j, credit=gain, role="answer" if j == len(calls) else "write",
                    witnesses=len(ids))

        def evaluate(event, target=j):
            return trial(events, target, event, schema, manager, grade, initial, base, rec)

        if omit_optional:
            if j < len(calls):
                spec = schema[events[j]["name"]]["function"]["parameters"]
                probes = [dict(observed=v in observed, matched=v in matched,
                               **omission(events[j], v, spec, evaluate)) for v in sorted(ids)]
                yield dict(info, probes=probes)
            continue
        if multiple:
            if len(ids) > 1:
                def run(old, new, event=events[j]):
                    return evaluate(swap(event, old, new))

                yield dict(info, probes=multi_trials(ids, observations[i], used[j], observed, matched, run))
            continue
        if remaining:
            info.update(any_observed=bool(observed.intersection(ids)), any_matched=bool(matched.intersection(ids)))
        if len(ids) != 1:
            yield dict(info, outcome="multiple_ids")
            continue
        old, = ids
        if remaining and j < len(calls):
            info["fields"] = sorted({p[0] for p, v in id_paths(calls[j]["arguments"]) if v == old and p})
        choices = alternatives(observations[i], old, used[j])
        if not choices:
            yield dict(info, outcome="no_sibling")
            continue
        pick = int(signature([rec["trajectory_sha256"], i, j]), 16) % len(choices)

        def change(position):
            return evaluate(swap(events[j], old, choices[position]))

        if remaining:
            if len(choices) > 16:
                raise ValueError("Too many alternatives; do not silently select a subset")
            # Do not run or impute the original draw. Join that receipt by
            # trajectory, source, target and the same deterministic index.
            others = [dict(index=p, **change(p)) for p in range(len(choices)) if p != pick]
            yield dict(info, alternatives=len(choices), original_index=pick, others=others)
        else:
            yield dict(info, alternatives=len(choices), **change(pick))


def audit(sources, records, orders, shard, shards, *, remaining=False, multiple=False, omit_optional=False):
    for row, attempt, record in source_attempts(sources, records, shard, shards):
        yield dict(task_id=record["task_id"], rep=record["rep"], receipt_sha256=signature(record),
                   links=list(audit_task(row, attempt, record, orders, remaining=remaining,
                                         multiple=multiple, omit_optional=omit_optional)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--records", type=Path, required=True)
    parser.add_argument("--orders", type=Path, required=True)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    extra = parser.add_mutually_exclusive_group()
    extra.add_argument("--remaining", action="store_true",
                       help="Audit all other siblings, excluding the default draw; keep both receipts")
    extra.add_argument("--multiple", action="store_true",
                       help="Only links with multiple witnesses; vary each eligible ID separately")
    extra.add_argument("--omit-optional", action="store_true",
                       help="Omit an ID from optional scalar write arguments, not from the source observation")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    write(args.out, audit(args.sources, index([args.records]), json.loads(args.orders.read_text()),
                          args.shard, args.shards, remaining=args.remaining, multiple=args.multiple,
                          omit_optional=args.omit_optional))

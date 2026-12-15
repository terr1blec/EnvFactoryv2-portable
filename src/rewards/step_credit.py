"""Bounded, retrospective credit from host-executed prefixes of frozen tasks.

No prefix score is shown to the policy. The normal terminal grader stays in
charge. Credit is a local policy-weighting signal, not an additive scalar reward.
"""
from __future__ import annotations

from collections import Counter
from contextlib import redirect_stdout
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from src.rewards.grade_runtime import GRADE_TIMEOUT, assertion_outcomes, compile_grade_fcn, progress_units
from src.rewards.prefix_copy import prefix_grader
from src.utils.hashing import sha256_json
from src.utils.tool_result import is_error_tool_response
from src.utils.trajectory import FINAL_REPLY, normalize_trajectory

STEP_CREDIT_VERSION = "record-v4"
MAX_STEPS = 96
MAX_DELTA_BYTES = 4 * 1024 * 1024


class StepTrace:
    """One sparse world update per executed call. ToolManager returns fresh dumps."""

    def __init__(self, initial_state):
        self.world = dict(initial_state)
        self.updates = []
        self.nbytes = 0
        self.error = None
        self.spans = []
        self.link_context = None
        self.blocked = []

    def check_opening(self, env, state):
        # Loading defaults or timestamps is not a policy action.
        if sha256_json(self.world[env], strict=True) != sha256_json(state, strict=True):
            self.error = "opening_drift"

    def append(self, env=None, state=None):
        if self.error:
            return
        if len(self.updates) >= MAX_STEPS:
            self.error = "call_budget"
        elif env is None or sha256_json(self.world[env], strict=True) == sha256_json(state, strict=True):
            self.updates.append(None)
        else:
            self.nbytes += len(json.dumps(state, ensure_ascii=False, allow_nan=False).encode())
            if self.nbytes > MAX_DELTA_BYTES:
                self.error = "snapshot_budget"
            else:
                self.world[env] = state
                self.updates.append((env, state))
        if self.error:
            self.updates.clear()


def lasting_gains(progress):
    """Attribute only net new progress that survives to termination.

    A unit initially satisfied earns nothing for breaking then restoring it.
    For 0 -> 1 -> 0 -> 1, only the last transition receives the unit.
    """
    if not progress or not progress[0] or any(len(p) != len(progress[0]) for p in progress):
        raise ValueError("Inconsistent progress vectors")
    gains = [0.0] * (len(progress) - 1)
    for levels in zip(*progress, strict=True):
        if not all(math.isfinite(x) and 0 <= x <= 1 for x in levels):
            raise ValueError("Invalid unit progress")
        retained = levels[-1]
        for t in range(len(levels) - 1, 0, -1):
            before = min(retained, levels[t - 1])
            gains[t - 1] += (max(retained, levels[0]) - max(before, levels[0])) / len(progress[0])
            retained = before
    return gains


def safe(report):
    return (not report.error and all(c["passed"] for c in report.constraints)
            and report.collateral.get("passed", True))


def _facts(rows):
    # Stricter than the general grader (which supports predicates, alternatives
    # and numeric coercion). Only split a demonstrably exact record multiset.
    if not isinstance(rows, list) or len(rows) > 128 or not all(isinstance(r, dict) and r for r in rows):
        return None
    return Counter(sha256_json(r, strict=True) for r in rows)


class _RowProgress:
    """Record occurrence-level proofs for already earned, all-or-nothing assertions."""

    def __init__(self, subgoals):
        self.targets, self.levels = {}, {}
        self.splits = 0
        for j, item in enumerate(subgoals):
            facts = item.get("evidence", {})
            if "_matched_branch" in facts:
                continue
            for key, passed in assertion_outcomes(item).items():
                if not passed:
                    continue
                target = _facts(facts[key].get("expected"))
                if target and target.total() > 1 and target == _facts(facts[key].get("observed")):
                    self.targets[j, key] = target
                    self.levels[j, key] = []

    def observe(self, subgoals):
        for (j, key), target in list(self.targets.items()):
            facts = subgoals[j]["evidence"]
            proof = facts.get(key)
            if (not isinstance(proof, dict) or "_matched_branch" in facts
                    or _facts(proof.get("expected")) != target or (seen := _facts(proof.get("observed"))) is None):
                del self.targets[j, key]
                continue
            self.levels[j, key].append(tuple(int(seen[r] >= n) for r, count in target.items()
                                             for n in range(1, count + 1)))

    def distribute(self, j, key, earned):
        if not any(earned) or (j, key) not in self.targets:
            return earned
        split = lasting_gains(self.levels[j, key])
        # If removing an extra row triggered success, completion is not
        # explained by the target records alone. Do not guess who earned it.
        if (sum(g > 0 for g in split) < 2
                or any(a and not b for a, b in zip(earned, split, strict=True))):
            return earned
        self.splits += 1
        scale = sum(earned) / sum(split)
        return [g * scale for g in split]


def _unit_gains(progress, evidence, rows):
    """Use stable assertion IDs to avoid paying for a swapped-out assertion.

    Variable evidence/alternative branches fall back to the authoritative
    subgoal fraction. Cap each unit by its net increase since the opening.
    """
    for j in range(len(progress[0])):
        gains = lasting_gains([(p[j],) for p in progress])
        if evidence and j < len(evidence[0]) and (keys := evidence[0][j].keys()):
            if all(row[j].keys() == keys and math.isclose(sum(row[j].values()) / len(keys), p[j])
                   for row, p in zip(evidence, progress, strict=True)):
                if any((j, key) in rows.targets for key in keys):
                    parts = []
                    for key in keys:
                        earned = lasting_gains([(float(row[j][key]),) for row in evidence])
                        parts.append(rows.distribute(j, key, earned))
                    gains = [sum(part) / len(keys) for part in zip(*parts, strict=True)]
                else:
                    gains = lasting_gains([tuple(float(row[j][key]) for key in keys) for row in evidence])
        net = max(0, progress[-1][j] - progress[0][j])
        scale = min(1.0, net / sum(gains)) if sum(gains) else 0.0
        yield [g * scale for g in gains]


_IDENTIFIER = re.compile(r"[A-Za-z0-9_:-]{6,96}")


def object_ids(value):
    """Only exact scalar IDs, not substrings in prose, prices or timestamps."""
    if isinstance(value, dict):
        return set().union(*(object_ids(v) for v in value.values()))
    if isinstance(value, (list, tuple)):
        return set().union(*(object_ids(v) for v in value))
    if (isinstance(value, str) and _IDENTIFIER.fullmatch(value) and re.search("[a-zA-Z]", value)
            and re.search("[0-9]", value) and not re.match(r"^\d{4}-\d\d-\d\dT", value)):
        return {value}
    return set()


def mentioned_ids(text):
    return sorted({s for s in _IDENTIFIER.findall(text) if object_ids(s)})


def _new_values(before, after):
    """Conservative subset: newly recorded IDs, not an unchanged field in a modified row."""
    return object_ids(after) - object_ids(before)


def _aligned_turns(context, count):
    turns = context["turns"]
    return (len(turns) == count and all(type(t) is int for t in turns)
            and turns == sorted(turns) and set(turns) == set(range(len(context["actions"]))))


def prerequisite_links(events, updates, initial, context, gains, allowed):
    """One-hop write dependencies, using only the factual trace and direct gains.

    A producer must mint a new ID in its own world and return it. A later
    funded write must actually pass that ID back while it is still live.
    Seeing the same entity in two responses is not sufficient evidence.
    """
    share = context.get("prerequisite_share", 0.)
    if (isinstance(share, bool) or not isinstance(share, (int, float))
            or not 0 <= share <= .25 or share + context["share"] > .25):
        raise ValueError("Invalid prerequisite or combined transfer share")
    if not share or not _aligned_turns(context, len(updates)):
        return []
    turns = context["turns"]
    seen, providers, links = {}, {}, []
    for i, change in enumerate(updates):
        if change is None:
            continue
        env, state = change
        if env not in seen:
            seen[env] = object_ids(initial[env])
            providers[env] = {}
        live = providers[env]
        args = object_ids(events[i]["arguments"])
        if allowed[i] and gains[i] > 0:
            parents = sorted({live[k] for k in args & live.keys() if turns[live[k]] < turns[i]})
            if parents:
                amount = gains[i] * share / len(parents)
                links.extend((j, i, amount) for j in parents)

        after = object_ids(state)
        # A consumed ID may disappear in this call. A later reissue must
        # never resurrect the old producer, including across blocked writes.
        for k in live.keys() - after:
            del live[k]
        if allowed[i] and not gains[i] and (fresh := after - seen[env] - args):
            result = events[i]["result"]
            try:
                returned = object_ids(json.loads(result) if isinstance(result, str) else result)
            except ValueError:
                returned = set()
            for k in fresh & returned:
                live[k] = i
        seen[env].update(after)
    return links


def _link_reads(grade, terminal, events, updates, initial, final, context, gains, allowed):
    """Transfer only from a paid recipient to unambiguous prior evidence.

    Multiple tools may disclose the same ID in one assistant turn. Their
    serialization order is not evidence for one being the useful source.
    Freeze provenance at first argument use: a later echo cannot retroactively
    invalidate the only source available for that call.
    """
    share = context["share"]
    if not 0 <= share <= .25:
        raise ValueError("Invalid link share")
    turns = context["turns"]
    if not share or not _aligned_turns(context, len(updates)):
        return []
    arguments = [object_ids(event["arguments"]) for event in events[:-1]]
    first_use = {}
    for turn, inputs in zip(turns, arguments, strict=True):
        for value in inputs:
            first_use.setdefault(value, turn)
    used = set(context["known"])
    sources, links, world = {}, [], dict(initial)
    for i, event in enumerate(events):
        if i == len(updates):
            if not terminal.delivery.get("passed") or not gains[i]:
                break
            # No arbitrary text match: require an ID in a fully delivered host contract.
            wanted = object_ids([d["expected"] for d in grade.delivery]) & set(mentioned_ids(event["result"]))
            turn = len(context["actions"])
        else:
            turn = turns[i]
            used.update(context["actions"][turn])
            inputs = arguments[i]
            used.update(inputs)
            try:
                result = event["result"]
                values = object_ids(json.loads(result) if isinstance(result, str) else result)
            except ValueError:
                values = set()
            visible = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
            disclosed = values | set(mentioned_ids(visible))
            for value in disclosed & sources.keys():
                if turn < first_use.get(value, len(context["actions"])):
                    del sources[value]
            if updates[i] is None:
                if allowed[i]:
                    for value in values - used:
                        if turn < first_use.get(value, len(context["actions"])):
                            sources[value] = i, turn
                used.update(disclosed)
                continue
            env, state = updates[i]
            wanted = inputs & _new_values(world[env], state) & object_ids(final[env]) if gains[i] else set()
            world[env] = state
            used.update(disclosed)
        providers = sorted({sources[v][0] for v in wanted if v in sources and sources[v][1] < turn})
        if providers and allowed[i]:
            budget = gains[i] * share
            gains[i] -= budget
            for j in providers:
                gains[j] += budget / len(providers)
                links.append((j, i, budget / len(providers)))
    return links


def compute_credit(grade, initial, final, trajectory, updates, expected, *, shaped=False,
                   link_context=None, blocked=(), legacy_assertion=False, fast_prefix=True):
    """Recheck terminal consistency before grading prefixes on an isolated worker.

    Prefix constraints can include obligations not yet met. They are not a
    potential: opening a gate cannot assign earlier achievements to a later call.
    """
    events = normalize_trajectory(trajectory)
    if not events or events[-1]["name"] != FINAL_REPLY or not str(events[-1]["result"]).strip():
        return {"status": "no_final"}
    if (len(events) != len(updates) + 1 or len(updates) > MAX_STEPS
            or any(e["name"] == FINAL_REPLY for e in events[:-1])):
        return {"status": "unaligned"}
    terminal = grade.evaluate(events, initial, final)
    if terminal.error:
        return {"status": "terminal_error"}
    if (not math.isclose(terminal.reward, expected["coarse_reward"], abs_tol=1e-7)
            or not math.isclose(terminal.shaped_reward, expected["shaped_reward"], abs_tol=1e-7)
            or terminal.success != bool(expected["success"])):
        return {"status": "terminal_mismatch"}
    if not expected.get("grade_report_sha256") or terminal.evidence_digest() != expected["grade_report_sha256"]:
        return {"status": "evidence_mismatch"}
    if not safe(terminal):
        return {"status": "hard_gate"}
    if not (terminal.shaped_reward if shaped else terminal.reward):
        return {"status": "zero"}
    world = dict(initial)
    progress = []
    evidence = []
    rows = _RowProgress(terminal.subgoals if shaped and not legacy_assertion else [])
    prefix = prefix_grader(grade) if fast_prefix else grade
    # Evaluate empty prefix too: initial state/preservation credit isn't earned.
    for t in range(len(events)):
        if t and (change := updates[t - 1]) is not None:
            env, state = change
            if env not in initial or not isinstance(state, dict):
                return {"status": "invalid_update"}
            world[env] = state
        report = prefix.evaluate(events[:t], initial, world)
        if report.error:
            return {"status": "prefix_error"}
        progress.append(progress_units(report.subgoals, report.delivery, shaped=shaped))
        if shaped:
            evidence.append([assertion_outcomes(item) for item in report.subgoals])
            rows.observe(report.subgoals)
    if sha256_json(world, strict=True) != sha256_json(final, strict=True):
        return {"status": "state_mismatch"}
    if prefix is not grade and report.subgoals != terminal.subgoals:
        return {"status": "prefix_mismatch"}
    end = progress_units(terminal.subgoals, terminal.delivery, shaped=shaped)
    progress.append(end)
    if shaped:
        evidence.append([assertion_outcomes(item) for item in terminal.subgoals])
        rows.observe(terminal.subgoals)
    by_unit = list(_unit_gains(progress, evidence, rows))
    gains = [sum(parts) / len(end) for parts in zip(*by_unit, strict=True)]
    funded = {events[i]["name"] for i, change in enumerate(updates) if change and gains[i]}
    eligible = []
    for i, event in enumerate(events):
        if event["name"] == FINAL_REPLY:
            allowed = bool(terminal.delivery)
        else:
            allowed = event["ok"] and not is_error_tool_response(event["result"])
        allowed = allowed and i not in blocked
        if not allowed:
            gains[i] = 0.0
        elif gains[i] and i < len(updates) and updates[i] is None:
            # No state change: require independent evidence of a trace check.
            # Removing this recorded read is a grader ablation, not a new rollout.
            without = grade.evaluate(events[:i] + events[i + 1:], initial, final)
            if not safe(without):
                gains[i] = 0.0
            else:
                ablated = progress_units(without.subgoals, without.delivery, shaped=shaped)
                gains[i] = sum(min(unit[i], max(0.0, a - b))
                               for unit, a, b in zip(by_unit, end, ablated, strict=True)) / len(end)
        eligible.append(allowed)
    direct = sum(g for g, u in zip(gains[:-1], updates, strict=True) if u is None)
    # Both budgets use original gains. Transferred credit cannot fund another hop.
    prerequisites = (prerequisite_links(events, updates, initial, link_context, gains, eligible)
                     if link_context else [])
    links = (_link_reads(grade, terminal, events, updates, initial, final, link_context, gains, eligible)
             if link_context else [])
    for source, target, amount in prerequisites:
        gains[target] -= amount
        gains[source] += amount
    # No debit for a neutral lookup or another write in the same funded
    # operation family. The latter may be a prerequisite of a batch check.
    protected = 0
    for i, change in enumerate(updates):
        if change is None and not gains[i]:
            eligible[i] = False
        elif not legacy_assertion and eligible[i] and not gains[i] and events[i]["name"] in funded:
            eligible[i] = False
            protected += 1
    return {
        "status": "ok", "gains": gains, "eligible": eligible,
        "row_splits": rows.splits, "protected_writes": protected,
        "initial": sum(progress[0]) / len(end),
        "read_gain": sum(g for g, u in zip(gains[:-1], updates, strict=True) if u is None),
        "direct_read_gain": direct, "links": links, "prerequisites": prerequisites,
        "final_gain": gains[-1], "mass": sum(gains),
    }


def in_worker(payload, *, deadline=None):
    """An optional diagnostic must never consume the terminal grader's deadline."""
    command = [sys.executable, "-m", "src.rewards.step_credit"]
    if deadline is not None and time.monotonic() >= deadline:
        raise subprocess.TimeoutExpired(command, 0)
    data = json.dumps(payload, allow_nan=False)
    limit = GRADE_TIMEOUT if deadline is None else min(GRADE_TIMEOUT, deadline - time.monotonic())
    if limit <= 0:
        raise subprocess.TimeoutExpired(command, 0)
    result = subprocess.run(
        command, input=data, text=True, stdout=subprocess.PIPE,
        timeout=limit, check=True, cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "PYTHONHASHSEED": "0"},
    )
    return json.loads(result.stdout)


if __name__ == "__main__":
    inputs = json.load(sys.stdin)
    with redirect_stdout(sys.stderr):
        grader = compile_grade_fcn(inputs.pop("code"), execution_timeout=GRADE_TIMEOUT)
        output = compute_credit(grader, **inputs)
    json.dump(output, sys.stdout, allow_nan=False)

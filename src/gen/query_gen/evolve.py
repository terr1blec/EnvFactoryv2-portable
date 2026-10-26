"""Evolve an easy or medium judged task into harder children before GradeGen; each parent's own solution is the witness."""
from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict
from typing import TYPE_CHECKING

from src.gen.grade_gen.helpers import _gg_same
from src.gen.task_contract import MAX_CHECKS
from src.utils.parser import truncate
from src.gen.query_gen.complexity import difficulty_level, reference_profile
from src.gen.query_gen.query import Task

from . import design, execute, propose

if TYPE_CHECKING:
    from .run import QueryGenContext


async def _witness(gen, context: QueryGenContext, parent: Task, child: Task, operator: dict, witness: dict) -> str:
    """The first failed witness (W3 more work, then W2 the parent's own solution), else empty."""
    before, after = parent.construction["evolution"]["profile"], child.construction["evolution"]["profile"]
    # A derived value may rewrite an existing write after new reads (smoke446_0002); one extra read is no harder task
    witness["W3"] = (after["writes"] > before["writes"] or after["write_values"] > before["write_values"]
                     or after["calls"] >= before["calls"] + 2)
    if not witness["W3"]:
        return "W3"
    # W2: the parent's calls, executed under the child request, fail a named check and pass the rest
    attempt, error = execute.execute_calls(
        gen, context, child.query, parent.construction["tool_calls"], parent.construction["reference_reply"],
        f"{context.id}-evolve:{len(context.turns)}:{child.candidate_index}",
    )
    witness["parent_attempt"] = asdict(attempt)
    if error: # On the parent's own world its calls must replay; a failure here is not a harder child
        witness["W2_error"] = truncate(error, 500)
        return "W2"
    named = set(operator["check_ids"])
    sub_id = f"{gen.backward_judge_agent.name}:{len(context.turns)}:{child.candidate_index}:parent"
    # A rerun on disagreement rescued 0 of 3 children (gen447) and never fired in gen449-451
    gen.context_manager.close_session(context.id, sub_id)
    try:
        await execute.judge_backward(gen, context, sub_id=sub_id, task=child, attempt=attempt)
    finally:
        witness["parent_attempt"] = asdict(attempt)
        gen.context_manager.close_session(context.id, sub_id)
    labels = witness["W2"] = dict(attempt.judge.check_results)
    if set(labels) != {check.id for check in child.spec.checks} or any(type(value) is not bool for value in labels.values()):
        return "W2"
    kept = all(passed for check_id, passed in labels.items() if check_id not in named)
    return "" if kept and any(labels.get(check_id) is False for check_id in named) else "W2"


async def evolve(gen, context: QueryGenContext, task: Task) -> Task:
    """Up to `max_task_evolve` rounds; an evolved child is the next round's parent, and a kept parent ends them."""
    for _ in range(gen.config.max_task_evolve):
        child = await evolve_round(gen, context, task)
        if child is task:
            break
        task = child
    return task


async def evolve_round(gen, context: QueryGenContext, parent: Task) -> Task:
    """One evolution round for a gated parent; the parent stays selected unless a child passes every witness."""
    turn = context.current_turn
    profile = reference_profile(parent.reference.trajectory)
    record = parent.construction.setdefault("evolution", {"role": "parent"})
    record.update(profile=profile, level=difficulty_level(profile, len(parent.spec.checks)))
    if record["level"] not in gen.config.task_evolve_levels:
        return parent
    headroom = {"checks": MAX_CHECKS - len(parent.spec.checks), "calls": gen.config.max_plan_calls - profile["calls"]}
    record["headroom"] = headroom
    if headroom["calls"] < 1:
        record["outcome"] = "no_headroom"
        return parent
    chosen = parent
    try:
        proposal = await design.evolve_design(
            gen, context, parent,
            headroom=json.dumps({
                "level": record["level"], **profile, "max_plan_calls": gen.config.max_plan_calls,
                "calls_left": headroom["calls"], "checks": len(parent.spec.checks), "max_checks": MAX_CHECKS,
                "checks_left": headroom["checks"],
                **({"note": "No check can be added: use breadth."} if headroom["checks"] < 1 else {}),
            }, ensure_ascii=False),
            sub_id=f"{gen.design_agent.name}:{len(context.turns)}:{len(turn.tasks)}:evolve",
        )
        if proposal is None:
            record["outcome"] = "no_supported_change"
            return parent
        spec, operator = proposal
        record["child_operator"] = operator
        child = await gen.construct_task(context, spec=spec, start_plan=propose.start_plan(parent))
        if child is None:
            record["outcome"] = "child_failed"
            return parent
        record["child"] = child.candidate_index
        child_profile = reference_profile(child.reference.trajectory)
        witness: dict = {}
        child.construction.setdefault("evolution", {}).update({
            "role": "child", "parent": parent.candidate_index, "round": record.get("round", 0) + 1,
            "operator": operator, "profile": child_profile,
            "level": difficulty_level(child_profile, len(child.spec.checks)), "witness": witness,
        })
        # Unchanged outcomes retain their check, public basis and full binding.
        # Request quote text may refresh to cite the child request.
        named = set(operator["check_ids"])
        old_entries = parent.construction.get("evidence", {})
        new_entries = child.construction.get("evidence", {})
        new_checks = {check.id: check for check in child.spec.checks}
        for check in parent.spec.checks:
            kept = new_checks.get(check.id)
            if check.id not in named and (kept is None or
                    (check.kind, check.intent, check.evidence_kind) != (kept.kind, kept.intent, kept.evidence_kind)):
                record["outcome"] = "unchanged_binding_drift"
                return parent

        def semantics(entry):
            frozen = deepcopy(entry)
            if "task_description" in frozen:
                frozen["task_description"] = ""
            for assertion in frozen.get("binding", {}).get("assertions", []):
                for source in assertion.get("sources", []):
                    if source.get("kind") == "request":
                        source.pop("quote", None)
            return frozen

        for check_id, entry in old_entries.items():
            if check_id in named:
                continue
            if check_id not in new_entries or not _gg_same(semantics(entry), semantics(new_entries[check_id])):
                record["outcome"] = "unchanged_binding_drift"
                return parent
        failed = await _witness(gen, context, parent, child, operator, witness)
        record["outcome"] = f"witness_failed:{failed}" if failed else "evolved"
        if not failed:
            chosen = child
    except Exception as exc:
        # Evolution never costs the phase its judged parent
        record["outcome"] = f"error:{type(exc).__name__}"
        record["error"] = truncate(str(exc), 500)
        gen.logger.logger.warning("⚠️ Evolve failed, keeping the parent: %s: %s", type(exc).__name__, exc)
    finally:
        turn.best_task = chosen
        gen.logger.logger.info("🧬 Evolve | round %d | %s | candidate %d",
                               record.get("round", 0) + 1, record.get("outcome", "interrupted"), chosen.candidate_index)
    return chosen

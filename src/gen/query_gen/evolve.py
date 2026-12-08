"""Decision hardening before GradeGen, preserving the judged parent unless evidence supports its child."""
from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict
from typing import TYPE_CHECKING

from src.gen import past_soft_deadline
from src.gen.task_contract import MAX_CHECKS
from src.utils.parser import truncate
from src.gen.query_gen.complexity import workload_level, reference_profile
from src.gen.query_gen.query import Task

from . import design, execute, propose

if TYPE_CHECKING:
    from .run import QueryGenContext


def _review_items(task: Task) -> dict:
    return ((task.construction.get("judges") or {}).get("review") or {}).get("items") or {}


def _has_decision_delta(task: Task) -> bool:
    """The current Review must evidence new, non-leaked work, including after binding repair."""
    reviewed = _review_items(task)
    delta = reviewed.get("quality", {}).get("decision_delta")
    return isinstance(delta, str) and bool(delta.strip()) and any(
        item.get("kind") == "consumer_selected"
        and isinstance(item.get("decision"), str) and item["decision"].strip()
        and isinstance(item.get("evidence"), str) and item["evidence"].strip()
        for item in reviewed.get("quality", {}).get("choices", [])
    )


async def _witness(gen, context: QueryGenContext, parent: Task, child: Task, operator: dict, witness: dict) -> str:
    """Require reviewed novel decision evidence, then the legal parent replay (W2)."""
    witness["decision_delta"] = bool(_review_items(parent) and _has_decision_delta(child))
    if not witness["decision_delta"]:
        return "decision_delta"
    # W2: the parent's replay must leave the child request unmet, fail a named check and keep the rest.
    attempt, error = execute.execute_calls(
        gen, context, child.query, parent.construction["tool_calls"], parent.construction["reference_reply"],
        f"{context.id}-evolve:{len(context.turns)}:{child.candidate_index}",
    )
    if error or attempt.termination_reason != "assistant_final":
        witness["parent_attempt"] = asdict(attempt)
        witness["W2_error"] = truncate(error or f"Parent replay did not finish ({attempt.termination_reason}).", 500)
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
    return "" if (attempt.judge.request_satisfied is False and kept
                  and any(labels.get(check_id) is False for check_id in named)) else "W2"


def repaired_witness(context: QueryGenContext, task: Task) -> bool:
    """Recheck the saved parent's outcome against repaired bindings without another execution or judge."""
    record = task.construction.get("evolution") or {}
    if record.get("role") != "child":
        return True
    witness = record.get("witness") or {}
    attempt = witness.get("parent_attempt")
    if witness.get("invalidated") or not _has_decision_delta(task):
        return False
    operator = record.get("operator") or {}
    named = operator.get("check_ids")
    if (not isinstance(attempt, dict) or attempt.get("termination_reason") != "assistant_final"
            or not isinstance(attempt.get("trajectory"), list) or not isinstance(attempt.get("final_state"), dict)
            or not isinstance(named, list) or not named or any(not isinstance(check_id, str) for check_id in named)):
        return False
    judge = attempt.get("judge") or {}
    if (not isinstance(judge, dict) or judge.get("request_satisfied") is not False
            or judge.get("termination_reason") in {"error", "missing_verdict"}):
        return False
    from src.rewards.grade_runtime import GRADE_TIMEOUT, compile_grade_fcn
    from src.utils.hashing import sha256_text

    report = compile_grade_fcn(task.grade_fcn, execution_timeout=GRADE_TIMEOUT).evaluate(
        attempt["trajectory"], context.current_turn.init_state, attempt["final_state"],
    )
    labels = {item["id"]: item["passed"] for item in [*report.constraints, *report.subgoals]}
    witness["binding_repair"] = {"grade_fcn_sha256": sha256_text(task.grade_fcn), "report": report.to_dict()}
    named = set(named)
    check_ids = {check.id for check in task.spec.checks}
    return (not report.error and report.collateral.get("passed", True)
            and set(labels) == check_ids and named <= check_ids
            and all(type(passed) is bool for passed in labels.values())
            and all(passed for check_id, passed in labels.items() if check_id not in named)
            and any(labels.get(check_id) is False for check_id in named))


async def evolve(gen, context: QueryGenContext, task: Task) -> Task:
    """Up to `max_task_evolve` rounds (capped at 1 when starting at medium); a kept parent ends them."""
    initial_level = workload_level(reference_profile(task.reference.trajectory), task.spec.checks)
    rounds = gen.config.max_task_evolve
    if initial_level == "medium":
        rounds = min(rounds, 1)
    for _ in range(rounds):
        child = await evolve_round(gen, context, task)
        if child is task:
            break
        task = child
    return task


def _latest_child_rejection(turn, start_count: int) -> str:
    for candidate in reversed(turn.tasks[start_count:]):
        rej = (candidate.construction or {}).get("rejection")
        if rej:
            return truncate(json.dumps(rej, ensure_ascii=False), 800)
        if candidate.validity_evidence:
            return truncate(str(candidate.validity_evidence), 800)
    return "Child construction failed Review/Judges or conflicted with host-preserved parent bindings."


async def evolve_round(gen, context: QueryGenContext, parent: Task) -> Task:
    """One evolution round for a gated parent; the parent stays selected unless a child passes every witness."""
    turn = context.current_turn
    profile = reference_profile(parent.reference.trajectory)
    record = parent.construction.setdefault("evolution", {"role": "parent"})
    record.update(profile=profile, level=workload_level(profile, parent.spec.checks), purpose="decision_hardening")
    if _review_items(parent).get("quality", {}).get("family") == "routine_execution":
        record["outcome"] = "preserved_routine"
        return parent
    if record["level"] not in gen.config.task_evolve_levels:
        record["outcome"] = "ineligible_workload"
        return parent
    headroom = {"checks": MAX_CHECKS - len(parent.spec.checks), "calls": gen.config.max_plan_calls - profile["calls"]}
    record["headroom"] = headroom
    chosen = parent
    try:
        rejected_attempt = ""
        for design_attempt in range(2):
            evolve_kwargs = {
                "headroom": json.dumps({
                    "workload_level": record["level"], **profile, "max_plan_calls": gen.config.max_plan_calls,
                    "calls_left": headroom["calls"], "checks": len(parent.spec.checks), "max_checks": MAX_CHECKS,
                    "checks_left": headroom["checks"],
                    **({"note": "No check can be added: use breadth."} if headroom["checks"] < 1 else {}),
                }, ensure_ascii=False),
                "sub_id": f"{gen.design_agent.name}:{len(context.turns)}:{len(turn.tasks)}:evolve"
                          + (f"_r{design_attempt}" if design_attempt else ""),
            }
            if rejected_attempt:
                evolve_kwargs["rejected_attempt"] = rejected_attempt
            proposal = await design.evolve_design(gen, context, parent, **evolve_kwargs)
            if proposal is None:
                record["outcome"] = "no_supported_change"
                return parent
            spec, operator = proposal
            record["child_operator"] = operator
            named = set(operator["check_ids"])
            preserved_evidence = {
                check_id: deepcopy(entry)
                for check_id, entry in parent.construction["evidence"].items() if check_id not in named
            }
            tasks_before = len(turn.tasks)
            child = await gen.construct_task(
                context, spec=spec, start_plan=propose.start_plan(parent, operator),
                preserved_evidence=preserved_evidence,
            )
            if child is None:
                if design_attempt == 0 and not past_soft_deadline():
                    rejected_attempt = (
                        f"Operator {json.dumps(operator, ensure_ascii=False)} failed: "
                        + _latest_child_rejection(turn, tasks_before)
                    )
                    record["retry_after_child_failed"] = True
                    continue
                record["outcome"] = "child_failed"
                return parent
            break
        record["child"] = child.candidate_index
        # Construction may relabel noop-satisfied subgoals after Design validation.
        # Unnamed inherited checks must keep their reward kind and evidence contract.
        new_checks = {check.id: check for check in child.spec.checks}
        if any(check.id not in named and (
                check.id not in new_checks or
                (new_checks[check.id].kind, new_checks[check.id].intent, new_checks[check.id].evidence_kind)
                != (check.kind, check.intent, check.evidence_kind)) for check in parent.spec.checks):
            record["outcome"] = "inherited_check_drift"
            return parent
        child_profile = reference_profile(child.reference.trajectory)
        witness: dict = {}
        child.construction.setdefault("evolution", {}).update({
            "role": "child", "parent": parent.candidate_index, "round": record.get("round", 0) + 1,
            "operator": operator, "profile": child_profile,
            "level": workload_level(child_profile, child.spec.checks), "witness": witness,
            "purpose": "decision_hardening",
        })
        failed = await _witness(gen, context, parent, child, operator, witness)
        child.construction["evolution"]["outcome"] = f"witness_failed:{failed}" if failed else "witness_passed"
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

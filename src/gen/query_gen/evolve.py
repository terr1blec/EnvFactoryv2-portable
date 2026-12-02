"""Evolve an easy or medium judged task into harder children before GradeGen; each parent's own solution is the witness."""
from __future__ import annotations

import asyncio
import json
import time
from copy import deepcopy
from dataclasses import asdict, dataclass
from src.utils.hashing import sha256_json
from typing import TYPE_CHECKING

from src.gen import BATCH_SOFT_DEADLINE, past_soft_deadline
from src.gen.task_contract import MAX_CHECKS
from src.utils.parser import truncate
from src.gen.query_gen.complexity import canonical_arguments, difficulty_level, reference_profile, state_check_count
from src.gen.query_gen.query import Task

from . import design, execute, propose

if TYPE_CHECKING:
    from .run import QueryGenContext


@dataclass
class TypedRouteBlocker:
    opening_sha256: str
    env: str
    tool: str
    error_code: str
    error_field: str
    reason: str
    evidence: object
    round_index: int


def _collect_route_blockers(turn, record):
    opening = sha256_json(turn.init_state)
    blockers = record.setdefault('typed_route_blockers', [])
    for candidate in turn.tasks:
        for block in (candidate.construction or {}).get('hard_blocks', []):
            item = asdict(TypedRouteBlocker(
                opening, block.get('env', ''), block.get('tool', ''),
                block.get('error_code', block.get('category', '')),
                block.get('error_field', ''), block.get('reason', block.get('goal', '')),
                {'design': block.get('design'), 'evidence': block.get('evidence')}, record.get('round', 0)))
            if not any(all(old.get(k) == v for k, v in item.items() if k != 'round_index') for old in blockers):
                blockers.append(item)
    return [b for b in blockers if b['opening_sha256'] == opening]


def _write_call_signature(task: Task) -> str:
    """Resolved write calls, so changing call IDs or $from spelling is not additional work."""
    from src.gen.env_gen.checks import is_read_tool
    calls = [call for step in task.reference.trajectory if step.get("role") == "assistant"
             for call in step.get("tools") or []]
    writes = [
        {"tool": call["name"], "arguments": canonical_arguments(call.get("arguments"))}
        for call in calls
        if not is_read_tool(call["name"].split("_", 1)[-1])
    ]
    return json.dumps(writes, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


async def _witness(gen, context: QueryGenContext, parent: Task, child: Task, operator: dict, witness: dict) -> str:
    """The first failed witness (W3 more work, then W2 the parent's own solution), else empty."""
    before, after = parent.construction["evolution"]["profile"], child.construction["evolution"]["profile"]
    # Require substantive write/env/decision growth; pure read padding without a write rewrite or new state check fails W3.
    write_growth = (
        after["writes"] > before["writes"]
        or after.get("write_envs", 0) > before.get("write_envs", 0)
        or after.get("unique_write_tools", 0) > before.get("unique_write_tools", 0)
        or after.get("capped_write_values", after["write_values"]) > before.get("capped_write_values", before["write_values"])
    )
    derived_rewrite = (
        after["calls"] >= before["calls"] + 2
        and (
            state_check_count(child.spec.checks) > state_check_count(parent.spec.checks)
            or _write_call_signature(child) != _write_call_signature(parent)
        )
    )
    witness["W3"] = write_growth or derived_rewrite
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


def repaired_witness(context: QueryGenContext, task: Task) -> bool:
    """Recheck the saved parent's outcome against repaired bindings without another execution or judge."""
    record = task.construction.get("evolution") or {}
    if record.get("role") != "child":
        return True
    witness = record.get("witness") or {}
    attempt = witness.get("parent_attempt")
    operator = record.get("operator") or {}
    named = operator.get("check_ids")
    if (not isinstance(attempt, dict) or attempt.get("termination_reason") != "assistant_final"
            or not isinstance(attempt.get("trajectory"), list) or not isinstance(attempt.get("final_state"), dict)
            or not isinstance(named, list) or not named or any(not isinstance(check_id, str) for check_id in named)):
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


def _remaining_before_soft_deadline() -> float | None:
    deadline = BATCH_SOFT_DEADLINE.get()
    return deadline - time.monotonic() if deadline is not None else None


async def evolve(gen, context: QueryGenContext, task: Task) -> Task:
    """Up to `max_task_evolve` rounds (capped at 1 when starting at medium); a kept parent ends them."""
    initial_level = difficulty_level(reference_profile(task.reference.trajectory), task.spec.checks)
    rounds = gen.config.max_task_evolve
    if initial_level == "medium":
        rounds = min(rounds, 1)
    for _ in range(rounds):
        if past_soft_deadline():
            task.construction.setdefault("evolution", {"role": "parent"}).setdefault("outcome", "skipped_soft_deadline")
            gen.logger.logger.info("Skipping evolution at soft deadline; keeping candidate %d", task.candidate_index)
            break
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
    record = parent.construction.setdefault("evolution", {"role": "parent"})
    remaining = _remaining_before_soft_deadline()
    if remaining is not None and remaining <= 0:
        record["outcome"] = "skipped_soft_deadline"
        turn.best_task = parent
        return parent
    profile = reference_profile(parent.reference.trajectory)
    record.update(profile=profile, level=difficulty_level(profile, parent.spec.checks))
    if record["level"] not in gen.config.task_evolve_levels:
        return parent
    headroom = {"checks": MAX_CHECKS - len(parent.spec.checks), "calls": gen.config.max_plan_calls - profile["calls"]}
    record["headroom"] = headroom
    if headroom["calls"] < 1:
        record["outcome"] = "no_headroom"
        return parent

    async def _run_round() -> Task:
        rejected_attempt = ""
        for design_attempt in range(2):
            blockers = _collect_route_blockers(turn, record)
            evolve_kwargs = {
                "headroom": json.dumps({
                    "level": record["level"], **profile, "max_plan_calls": gen.config.max_plan_calls,
                    "calls_left": headroom["calls"], "checks": len(parent.spec.checks), "max_checks": MAX_CHECKS,
                    "checks_left": headroom["checks"],
                    **({"note": "No check can be added: use breadth."} if headroom["checks"] < 1 else {}),
                }, ensure_ascii=False),
                "sub_id": f"{gen.design_agent.name}:{len(context.turns)}:{len(turn.tasks)}:evolve"
                          + (f"_r{design_attempt}" if design_attempt else ""),
            }
            if rejected_attempt:
                evolve_kwargs["rejected_attempt"] = rejected_attempt
            if blockers:
                evolve_kwargs['rejected_attempt'] = evolve_kwargs.get('rejected_attempt', '') + '\nAvoid these evidenced routes only in their exact opening/design/tool scope; error codes are not global bans:\n' + json.dumps(blockers, ensure_ascii=False)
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
                _collect_route_blockers(turn, record)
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
            **({"typed_route_blockers": deepcopy(record["typed_route_blockers"])}
               if record.get("typed_route_blockers") else {}),
            "role": "child", "parent": parent.candidate_index, "round": record.get("round", 0) + 1,
            "operator": operator, "profile": child_profile,
            "level": difficulty_level(child_profile, child.spec.checks), "witness": witness,
        })
        failed = await _witness(gen, context, parent, child, operator, witness)
        record["outcome"] = f"witness_failed:{failed}" if failed else "evolved"
        return parent if failed else child

    chosen = parent
    try:
        if remaining is None:
            chosen = await _run_round()
        else:
            try:
                chosen = await asyncio.wait_for(_run_round(), timeout=remaining)
            except TimeoutError:
                if not past_soft_deadline():
                    raise  # A stage timed out independently of the batch deadline.
                record["outcome"] = "soft_deadline_kept_parent"
                gen.logger.logger.info("⏭️ Soft deadline reached during evolution; keeping judged parent %d",
                                       parent.candidate_index)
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

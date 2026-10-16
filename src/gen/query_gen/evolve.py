"""Evolve an easy or medium judged task into harder children before GradeGen; each parent's own solution is the witness."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Dict, Iterator, List, Tuple

from src.gen.task_contract import MAX_CHECKS
from src.utils.parser import truncate
from src.gen.query_gen.complexity import canonical_arguments, difficulty_level, reference_profile
from src.gen.query_gen.query import Task

from . import design, execute, propose

if TYPE_CHECKING:
    from .run import QueryGenContext


def _executed_calls(trajectory: list) -> List[Tuple[str, str]]:
    return [
        (call["name"], canonical_arguments(call.get("arguments")))
        for step in trajectory if step.get("role") == "assistant" for call in step.get("tools") or []
    ]


def _from_refs(value) -> Iterator[str]:
    """The call ids a planned argument takes `$from` values of."""
    if isinstance(value, dict):
        if set(value) == {"$from"}:
            if isinstance(value["$from"], dict):
                yield value["$from"].get("call")
            return
        for item in value.values():
            yield from _from_refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from _from_refs(item)


def builds_on_parent(parent: Task, child: Task) -> bool:
    """A child write the parent never made takes a `$from` value from a call the parent also made."""
    from src.gen.env_gen.checks import is_read_tool # env_gen imports query_gen, so import lazily

    made = set(_executed_calls(parent.reference.trajectory))
    steps = child.construction["tool_calls"]
    executed = dict(zip((step["id"] for step in steps), _executed_calls(child.reference.trajectory)))
    return any(
        not is_read_tool(step["tool"].split("_", 1)[-1]) and executed.get(step["id"]) not in made
        and any(executed.get(ref) in made for ref in _from_refs(step["arguments"]))
        for step in steps
    )


async def parent_labels(
    gen, context: QueryGenContext, parent: Task, child: Task, *, sub_id: str,
) -> Tuple[Dict[str, bool], str]:
    """The Backward Judge's child check labels on the parent's own calls, executed under the child request."""
    attempt, error = execute.execute_calls(
        gen, context, child.query, parent.construction["tool_calls"], parent.construction["reference_reply"],
        f"{context.id}-evolve:{len(context.turns)}:{child.candidate_index}",
    )
    if error:
        return {}, error
    await execute.judge_backward(gen, context, sub_id=sub_id, task=child, attempt=attempt)
    return dict(attempt.judge.check_results), ""


async def _witness(gen, context: QueryGenContext, parent: Task, child: Task, operator: dict, witness: dict) -> str:
    """The first failed witness (W1-W4), else empty; the judge call runs only after the free checks pass."""
    if "lever_leaks" in child.construction:
        return "W1"
    before, after = parent.construction["evolution"]["profile"], child.construction["evolution"]["profile"]
    witness["W3"] = after["writes"] > before["writes"] or after["write_values"] > before["write_values"]
    if not witness["W3"]:
        return "W3"
    if operator["name"] == "depth":
        witness["W4"] = builds_on_parent(parent, child)
        if not witness["W4"]:
            return "W4"
    named = set(operator["check_ids"])
    sub_id = f"{gen.backward_judge_agent.name}:{len(context.turns)}:{child.candidate_index}:parent"
    labels, error = await parent_labels(gen, context, parent, child, sub_id=sub_id)
    if error: # On the parent's own world its calls must replay; a failure here is not a harder child
        witness["W2_error"] = truncate(error, 500)
        return "W2"
    if not all(passed for check_id, passed in labels.items() if check_id not in named):
        # An unchanged check the parent's solution fails is a judge disagreement: ask once more, fresh
        labels, _ = await parent_labels(gen, context, parent, child, sub_id=f"{sub_id}:rerun")
        witness["W2_rerun"] = True
    witness["W2"] = labels
    kept = all(passed for check_id, passed in labels.items() if check_id not in named)
    return "" if kept and any(not labels[check_id] for check_id in named) else "W2"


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
        child.construction["evolution"] = {
            "role": "child", "parent": parent.candidate_index, "round": record.get("round", 0) + 1,
            "operator": operator, "profile": child_profile,
            "level": difficulty_level(child_profile, len(child.spec.checks)), "witness": witness,
        }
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
                               record.get("round", 0) + 1, record.get("outcome"), chosen.candidate_index)
    return chosen

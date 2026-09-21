"""Bind a sketch to a query and review its task contract."""
from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict
from typing import TYPE_CHECKING

from src.gen.task_contract import DecisionSketch, parse_proposal, render_decision_sketch
from src.gen.grade_gen import GradeGenContext
from src.gen.grade_gen.state import last_payload
from src.tools.tool_template import render_tools
from src.utils.decorator import retry
from src.gen.query_gen.query import Task, render_ladder
from src.gen.query_gen.prompts import PROPOSE_CONTEXT_USER_PROMPT, PROPOSE_USER_PROMPT

from .design import render_state

if TYPE_CHECKING:
    from .run import QueryGenContext


def render_context(gen, context: QueryGenContext) -> str:
    """The authoring view of the frozen opening; locked envs pass through un-rendered."""
    turn = context.current_turn
    active = set(gen._active_envs(context))
    pending = context.current_scenario.pending_phases
    return PROPOSE_CONTEXT_USER_PROMPT.format(
        scenario=context.current_scenario.narrative,
        persona=context.persona,
        ladder=render_ladder(context.current_scenario),
        clock=context.current_time or "unspecified",
        event=pending[0].event.description,
        tools=render_tools(context.assistant_tools, mode="md"),
        init_state=render_state({env: state for env, state in turn.init_state.items() if env in active}),
        history=gen._render_turns(context.turns),
    )


@retry("propose_agent", max_retries=1)
async def propose(
    gen,
    context: QueryGenContext,
    sketch: DecisionSketch,
    *,
    sub_id: str,
    feedback: str = "",
) -> dict:
    """Propose: bind a design to the frozen state, query and task criteria."""
    agent = gen.propose_agent
    active = set(gen._active_envs(context))
    init_state = {env: state for env, state in context.current_turn.init_state.items() if env in active}
    # Session, mailbox, and retry contract share `sub_id`: one candidate, one binding session
    output_json = await gen._run_stage(
        agent,
        id=context.id,
        sub_id=sub_id,
        context=context,
        tags=("proposal",),
        bare_json_tag="proposal",
        build_prompt=lambda: PROPOSE_USER_PROMPT.format(
            context=render_context(gen, context),
            sketch=render_decision_sketch(sketch),
            feedback=(
                "# Prior Binding/Audit Failure\n"
                f"{feedback}\nCorrect only this demonstrated defect; keep the decision unchanged.\n\n"
                if feedback else ""
            ),
            max_required_steps=gen.config.max_required_steps,
        ),
    )
    return parse_proposal(last_payload(output_json["proposal"]), state=init_state)


async def review_contract(gen, context: QueryGenContext, task: Task) -> Task:
    """Finish Propose by reviewing the task criteria before execution."""
    turn = context.current_turn
    active = gen._active_envs(context)
    turn_idx, step = len(context.turns), task.evolve_step
    # Review and freeze the authoritative contract before execution evidence can bias it.
    review_context = GradeGenContext(
        config=gen.grade_gen.config,
        id=context.id,
        run_id=f"{turn_idx}:{step}",
        query=task.query,
        design_note=task.design_note,
        decision_sketch=deepcopy(task.construction["sketch"]),
        history=gen._render_turns(context.turns),
        phase_scope=render_ladder(context.current_scenario),
        initial_state={
            env: turn.init_state[env]
            for env in active
            if env in turn.init_state
        },
        evidence_schema=(
            "# Tools\n"
            + render_tools(
                gen.tool_manager.filter_tools(active),
                mode="compact",
            )
            + "\n\n# State Schema\n"
            + gen.tool_manager.get_config_schema(active, mode="Python")
        ),
    )
    try:
        review = await gen.grade_gen.review_contract(review_context)
    except Exception as exc:
        return gen._reject(
            task,
            "unverified",
            f"Contract review failed: {type(exc).__name__}: {exc}",
        )
    task.construction["contract_review"] = review
    if not review["accepted"]:
        return gen._reject(
            task,
            "defect",
            "Contract review: "
            + json.dumps(review["feedback"], ensure_ascii=False),
        )

    return task


def proposal_feedback(task: Task, failure: str) -> str:
    """Give a rebind the rejected contract so it cannot silently weaken the task."""
    if not task.query or task.design_note is None:
        return failure
    proposal = {
        "query": task.query,
        "design_note": asdict(task.design_note),
        "decision": task.construction.get("decision"),
    }
    return (
        f"{failure}\n"
        "# Rejected bound contract\n"
        f"{json.dumps(proposal, ensure_ascii=False, indent=2)}\n"
        "Preserve its authorized outcome and semantic relationships. If the demonstrated "
        "defect cannot be corrected without weakening them, return a classified rejection."
    )

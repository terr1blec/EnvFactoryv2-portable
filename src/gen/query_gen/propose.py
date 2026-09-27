"""Match Design goals to a task and executable reference calls."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING

from src.gen.task_contract import TaskSpec, parse_proposal, render_task_spec
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import parse_structured_output
from src.gen.query_gen.query import Task, render_ladder, render_turns
from src.gen.query_gen.prompts import PROPOSE_CONTEXT_USER_PROMPT, PROPOSE_USER_PROMPT

from .execute import run_public_tool_loop

if TYPE_CHECKING:
    from .run import QueryGenContext


def render_context(gen, context: QueryGenContext) -> str:
    """Render public lifecycle context; state discovery happens through tools."""
    pending = context.current_scenario.pending_phases
    return PROPOSE_CONTEXT_USER_PROMPT.format(
        scenario=context.current_scenario.narrative,
        persona=context.persona,
        ladder=render_ladder(context.current_scenario),
        clock=context.current_time or "unspecified",
        event=pending[0].event.description,
        history=render_turns(context.turns),
    )


@retry("propose_agent", max_retries=1, fresh_session_on_retry=True)
async def propose(
    gen,
    context: QueryGenContext,
    design: TaskSpec,
    *,
    sub_id: str,
    feedback: str = "",
) -> dict:
    """Realize the Design spec after exploring public tools on a disposable world."""
    agent = gen.propose_agent
    prompt = PROPOSE_USER_PROMPT.format(
        context=render_context(gen, context),
        design=render_task_spec(design),
        feedback=(
            "# Prior Proposal or Judge Failure\n"
            f"{feedback}\nCorrect the task, tool_calls or evidence while preserving Design. "
            "Reject it if the Design spec itself is infeasible.\n\n"
            if feedback else ""
        ),
        max_required_steps=gen.config.max_required_steps,
    )
    trajectory, _, reason, _ = await run_public_tool_loop(
        gen, context, agent, prompt, sub_id=sub_id,
        use_mailbox=True, raise_on_error=True,
    )
    if reason != "assistant_final":
        raise ModelOutputValidationError(f"Propose did not finish a valid final reply ({reason}).")
    final_text = trajectory[-1].get("content", "")
    payload = parse_structured_output(final_text).get("proposal", final_text)
    tool_names = {tool["function"]["name"] for tool in context.assistant_tools}
    proposal = parse_proposal(
        payload,
        design=design,
        tool_names=tool_names,
        max_steps=gen.config.max_required_steps,
    )
    calls = [
        call["name"]
        for step in trajectory if step.get("role") == "assistant"
        for call in step.get("tools", [])
    ]
    if "rejection" not in proposal and not tool_names.intersection(calls):
        raise ModelOutputValidationError(
            "A proposal needs at least one exploratory public tool call."
        )
    proposal["exploration"] = {
        "tool_calls": len(calls), "tools": calls, "log_sub_id": sub_id,
    }
    return proposal


def proposal_feedback(task: Task, failure: str) -> str:
    """Give Propose its failed task/call/evidence packet for repair."""
    if not task.query or task.spec is None:
        return failure
    proposal = {
        "task": {
            "request": task.query,
            "reference_reply": task.construction.get("reference_reply"),
        },
        "tool_calls": task.construction.get("tool_calls", []),
        "evidence": task.construction.get("evidence", {}),
    }
    return (
        f"{failure}\n"
        "# Failed proposal\n"
        f"{json.dumps(proposal, ensure_ascii=False, indent=2)}"
    )

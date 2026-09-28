"""Review the bound QueryGen task before accepting its reference trajectory."""
from __future__ import annotations

import json
from dataclasses import dataclass

from src.gen.evidence import FINAL_REPLY, normalize_trajectory
from src.gen.task_contract import OUTCOME_CONTRACT, TaskSpec, render_task_spec
from src.tools.tool_template import render_tools
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import strip_code_fences, truncate

from .query import Task, render_ladder, render_turns
from .prompts import REVIEW_AGENT_PROMPT, REVIEW_AGENT_USER_PROMPT, REVIEW_TAG


@dataclass
class ReviewContext:
    id: str
    query: str
    spec: TaskSpec
    evidence: dict
    executed_calls: list
    state_diff: str
    reference_reply: str
    history: str
    phase_scope: str
    initial_state: dict
    evidence_schema: str


def get_review_agent_instructions(context, agent) -> str:
    del agent
    ctx = context.context
    return f"""# Query
{ctx.query}

# Committed Conversation
{ctx.history}

# Phase Boundary
{ctx.phase_scope}

# Initial State
{json.dumps(ctx.initial_state, ensure_ascii=False, indent=2)}

# Evidence Schema
{ctx.evidence_schema}

# Design Goals
{render_task_spec(ctx.spec)}

# Goal-to-Task Evidence
{json.dumps(ctx.evidence, ensure_ascii=False, indent=2)}

# Executed Reference Calls
{json.dumps(ctx.executed_calls, ensure_ascii=False, indent=2)}

# Reference State Diff
{ctx.state_diff}

# Reference Reply
{ctx.reference_reply}

{OUTCOME_CONTRACT}

{REVIEW_AGENT_PROMPT}"""


def parse_review(value: object, spec) -> dict:
    """Validate a routed Review verdict against the frozen check identifiers."""
    if isinstance(value, list):
        value = value[-1]
    if isinstance(value, str):
        raw = value.strip()
        if raw.startswith("<![CDATA[") and raw.endswith("]]>"):
            raw = raw[len("<![CDATA["):-len("]]>")].strip()
        try:
            value = json.loads(strip_code_fences(raw))
        except json.JSONDecodeError as exc:
            raise ModelOutputValidationError(
                f"Review must contain valid JSON: {exc.msg}."
            ) from exc
    assert isinstance(value, dict), "Review must return a JSON object."
    assert set(value) == {"accepted", "feedback"}, (
        "Review must contain exactly accepted and feedback."
    )
    assert type(value.get("accepted")) is bool, "Review.accepted must be boolean."
    feedback = value.get("feedback")
    assert isinstance(feedback, list), "Review.feedback must be a list."
    assert bool(feedback) != value["accepted"], "Review acceptance and feedback conflict."
    check_ids = {check.id for check in spec.checks}
    for item in feedback:
        assert isinstance(item, dict) and set(item) == {
            "check_id", "owner", "problem", "suggestion",
        }, "Review feedback must contain exactly check_id, owner, problem, and suggestion."
        assert all(isinstance(item.get(key), str) and item[key].strip() for key in
                   ("check_id", "owner", "problem", "suggestion")), "Review feedback fields must be nonempty strings."
        assert item["owner"] in {"design", "propose"}, "Review owner must be design or propose."
        assert item["check_id"] in check_ids | {"task", "evidence", "tool_calls"}, "Review check_id is unknown."
        if item["check_id"] in {"task", "evidence", "tool_calls"}:
            assert item["owner"] == "propose", "Task, evidence, and tool-call feedback belongs to Propose."
    return value


def executed_calls(task: Task, max_len: int) -> list[dict]:
    """Pair each reference call ID with its resolved arguments and recorded result."""
    events = [
        event for event in normalize_trajectory(task.reference.trajectory)
        if event["name"] != FINAL_REPLY
    ]
    return [
        {
            "id": step["id"], "tool": step["tool"], "arguments": event["arguments"],
            "result": truncate(str(event["result"]), max_len),
        }
        for step, event in zip(task.construction["tool_calls"], events)
    ]


@retry("review_agent", fresh_session=True)
async def review(gen, context, task: Task, *, sub_id: str) -> dict:
    """Inspect the frozen task contract and route any defect to its owner."""
    active = gen._active_envs(context)
    review_context = ReviewContext(
        id=context.id,
        query=task.query,
        spec=task.spec,
        evidence=task.construction["evidence"],
        executed_calls=executed_calls(task, gen.config.max_tool_response_len),
        state_diff=task.reference.state_diff,
        reference_reply=task.construction["reference_reply"],
        history=render_turns(context.turns),
        phase_scope=render_ladder(context.current_scenario),
        initial_state={env: context.current_turn.init_state[env] for env in active
                       if env in context.current_turn.init_state},
        evidence_schema=(
            "# Tools\n" + render_tools(gen.tool_manager.filter_tools(active), mode="md")
            + "\n\n# State Schema\n" + gen.tool_manager.get_config_schema(active, mode="Python")
        ),
    )
    result = await gen._run_stage(
        gen.review_agent,
        id=context.id,
        sub_id=sub_id,
        context=review_context,
        tags=(REVIEW_TAG,),
        build_prompt=lambda: REVIEW_AGENT_USER_PROMPT,
    )
    return parse_review(result[REVIEW_TAG], task.spec)

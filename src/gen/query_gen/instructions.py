"""Dynamic instructions for the QueryGen pipeline."""
import json

from agents import Agent, RunContextWrapper

from src.gen.query_gen.prompts import (
    SEED_AGENT_PROMPT, JUDGE_AGENT_PROMPT,
    GRADE_AGENT_PROMPT, GRADE_AGENT_CONTEXT_PROMPT,
    GRADE_AUDIT_AGENT_PROMPT, GRADE_AUDIT_CONTEXT_PROMPT,
)


def get_seed_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the SeedAgent system prompt"""
    return SEED_AGENT_PROMPT.format(scenario=context.context.scenario)


def get_solve_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the SolveAgent system prompt, stamped with the simulated clock when there is one."""
    ctx = context.context
    clock = getattr(ctx, "clock", "")
    return f"{ctx.assistant_prompt}\n\nCurrent time: {clock}" if clock else ctx.assistant_prompt


def get_grade_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the GradeAgent system prompt with the task's fixed evidence appended, so per-round user messages carry only what varies."""
    ctx = context.context
    task = ctx.current_turn.current_task
    return GRADE_AGENT_PROMPT + GRADE_AGENT_CONTEXT_PROMPT.format(
        query=task.query,
        rubric=task.rubric_draft or "No rubric draft provided.",
        init_state=json.dumps(ctx.current_turn.init_state, ensure_ascii=False, indent=2),
    )


def get_grade_audit_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the GradeAuditAgent system prompt with the task's fixed evidence appended."""
    ctx = context.context
    return GRADE_AUDIT_AGENT_PROMPT + GRADE_AUDIT_CONTEXT_PROMPT.format(
        query=ctx.current_turn.current_task.query,
        init_state=json.dumps(ctx.current_turn.init_state, ensure_ascii=False, indent=2),
    )


def get_judge_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the JudgeAgent system prompt based on the judge backend."""
    ctx = context.context
    if ctx.config.judge_backend == "agent":
        return ctx.agent_judge_prompt
    return JUDGE_AGENT_PROMPT

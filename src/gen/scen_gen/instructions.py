"""Dynamic instructions for the ScenGen pipeline."""

from agents import RunContextWrapper, Agent

from src.gen.scen_gen.prompts import (
    PLAN_AGENT_PROMPT,
    PLAN_SCOPE_GUIDELINE_OPEN,
    PLAN_SCOPE_GUIDELINE_SCOPED,
    PLAN_TODO_SCHEMA_OPEN,
    PLAN_TODO_SCHEMA_SCOPED,
)


def get_plan_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for PlanAgent: the scope guideline and todo schema follow enable_env_gen."""
    scoped = not context.context.config.enable_env_gen
    return PLAN_AGENT_PROMPT.format(
        scope_guideline=PLAN_SCOPE_GUIDELINE_SCOPED if scoped else PLAN_SCOPE_GUIDELINE_OPEN,
        todo_schema=PLAN_TODO_SCHEMA_SCOPED if scoped else PLAN_TODO_SCHEMA_OPEN,
    )

"""Dynamic instructions for the ScenGen pipeline."""

from agents import RunContextWrapper, Agent

from src.gen.scen_gen.prompts import (
    PLAN_AGENT_PROMPT,
    PLAN_SCOPE_GUIDELINE_SCOPED,
    PLAN_PHASE_SCHEMA_SCOPED,
)


def get_plan_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Plan only within supplied ecosystem capabilities."""
    config = context.context.config
    return PLAN_AGENT_PROMPT.format(
        max_envs=config.max_lifecycle_envs,
        max_phases=config.max_phases,
        scope_guideline=PLAN_SCOPE_GUIDELINE_SCOPED,
        phase_schema=PLAN_PHASE_SCHEMA_SCOPED,
    )

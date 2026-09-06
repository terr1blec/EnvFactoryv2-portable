"""Dynamic instructions for the ScenGen pipeline."""

from agents import RunContextWrapper, Agent

from src.gen.scen_gen.prompts import (
    PLAN_AGENT_PROMPT,
    PLAN_SCOPE_GUIDELINE_OPEN,
    PLAN_SCOPE_GUIDELINE_SCOPED,
    PLAN_PHASE_SCHEMA_OPEN,
    PLAN_PHASE_SCHEMA_SCOPED,
)


def get_plan_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for PlanAgent: enable_env_gen picks the scope contract."""
    config = context.context.config
    scoped = not config.enable_env_gen
    return PLAN_AGENT_PROMPT.format(
        max_envs=config.max_lifecycle_envs,
        max_phases=config.max_phases,
        scope_guideline=PLAN_SCOPE_GUIDELINE_SCOPED if scoped else PLAN_SCOPE_GUIDELINE_OPEN,
        phase_schema=PLAN_PHASE_SCHEMA_SCOPED if scoped else PLAN_PHASE_SCHEMA_OPEN,
    )

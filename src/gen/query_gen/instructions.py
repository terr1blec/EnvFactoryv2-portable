"""Dynamic instructions for the QueryGen pipeline."""

from agents import Agent, RunContextWrapper


def get_solve_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the SolveAgent system prompt, stamped with the simulated clock when there is one."""
    ctx = context.context
    return f"{ctx.assistant_prompt}\n\nCurrent time: {ctx.current_time or 'unspecified'}"


def get_judge_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the JudgeAgent system prompt, rendered with the environment's tools."""
    return context.context.judge_prompt


def get_world_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the system prompt of the agent authoring the world (Seed or Advance), rendered with its tools."""
    return context.context.world_prompt

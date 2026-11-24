"""Dynamic instructions for the QueryGen pipeline."""

from agents import Agent, RunContextWrapper


def get_propose_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Give Propose the public tool syntax and active tool boundary."""
    return context.context.propose_prompt


def get_backward_judge_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the JudgeAgent system prompt, rendered with the environment's tools."""
    return context.context.backward_judge_prompt


def get_world_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the system prompt of the agent authoring the world (Seed or Advance), rendered with its tools."""
    return context.context.world_prompt

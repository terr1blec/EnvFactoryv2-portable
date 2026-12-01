"""Dynamic instructions for the QueryGen pipeline."""

from agents import Agent, RunContextWrapper

from .writing import ORIGINAL_WRITING_RULE, render_writing_rules


def get_propose_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Give Propose the public tool syntax and active tool boundary."""
    ctx = context.context
    auto_diff = bool(getattr(getattr(ctx, "config", None), "enable_auto_diff_binding", False))
    guidance = (
        "\nWhen filling the evidence scaffold, never freeze tool-allocated IDs as literal expected values; "
        "compare their relationships using dynamic join keys instead."
        if auto_diff else ""
    )
    style = getattr(ctx, "_propose_writing_style", None)
    if style is None:
        return ctx.propose_prompt + guidance
    return ctx.propose_prompt.replace(ORIGINAL_WRITING_RULE, render_writing_rules(style), 1) + guidance


def get_backward_judge_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the JudgeAgent system prompt, rendered with the environment's tools."""
    return context.context.backward_judge_prompt


def get_world_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the system prompt of the agent authoring the world (Seed or Advance), rendered with its tools."""
    return context.context.world_prompt

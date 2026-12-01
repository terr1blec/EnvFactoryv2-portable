"""Dynamic instructions for the QueryGen pipeline."""

from agents import Agent, RunContextWrapper

from .writing import ORIGINAL_WRITING_RULE, render_writing_rules


def get_propose_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Give Propose the public tool syntax and active tool boundary."""
    ctx = context.context
    auto_diff = bool(getattr(getattr(ctx, "config", None), "enable_auto_diff_binding", False))
    guidance = (
        "\nWhen filling the evidence scaffold: (1) never freeze tool-allocated or operator-invented IDs "
        "(e.g. allocation_id, order_id, version) as exact literals — compare relationships via dynamic joins "
        "or attach structured predicates; (2) on rows_equal/rows_include assertions you may use optional "
        "\"predicates\": {\"field\": {\"op\": \"non_empty\" | \"one_of\" (with \"values\":[...]) | "
        "\"numeric_range\" (with \"min\",\"max\") | \"contains_tokens\" (with \"tokens\":[...])}} for fields "
        "that are legally bounded rather than uniquely fixed to one literal, OR state the user's explicit "
        "selection criterion in task.request so every exact literal cell is uniquely grounded; "
        "(3) only declare binding.supported_variations when a distinct whole-task alternative route truly "
        "satisfies EVERY check AND yields a different final business state (e.g. a higher revision version "
        "or an optional faithful peer mirror; never declare an in-place edit that ends in the identical final state "
        "or a single-check shortcut that violates another check); use [] otherwise."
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

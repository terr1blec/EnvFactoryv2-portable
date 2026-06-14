"""Dynamic instructions for the EnvGen pipeline."""

from agents import RunContextWrapper, Agent

from src.utils.mapping import AVAILABLE_DOMAINS
from src.gen.env_gen.prompts import (
    # Research Agent
    RESEARCH_AGENT_PROMPT,
    RESEARCH_AGENT_MODE_GENERAL,
    RESEARCH_AGENT_MODE_COMPLEX,
    RESEARCH_AGENT_MODE_MANUAL,
    RESEARCH_AGENT_OUTPUT_FORMAT,
    # Draft Agent
    DRAFT_AGENT_ROLE,
    DRAFT_AGENT_MODE_GENERAL,
    DRAFT_AGENT_MODE_COMPLEX,
    DRAFT_AGENT_WORKFLOW,
    DRAFT_AGENT_DESIGN_CONSTRAINTS,
    DRAFT_AGENT_OUTPUT_FORMAT,
)


# =============================================================================
# Research Agent
# =============================================================================

def get_research_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for ResearchAgent."""
    mode = context.context.config.mode.value

    # Select mode-specific guidance
    if mode == "general":
        mode_guidance = RESEARCH_AGENT_MODE_GENERAL
    elif mode == "complex":
        mode_guidance = RESEARCH_AGENT_MODE_COMPLEX
    elif mode == "manual":
        mode_guidance = RESEARCH_AGENT_MODE_MANUAL
    else:
        raise ValueError(f"Unknown mode: {mode}")

    # Format the base prompt with available domains
    prompt = RESEARCH_AGENT_PROMPT.format(
        available_domains=", ".join(AVAILABLE_DOMAINS)
    )

    # Build the complete instructions
    return (
        f"{prompt}"
        f"\n\n"
        f"{mode_guidance}"
        f"\n\n"
        f"{RESEARCH_AGENT_OUTPUT_FORMAT}"
    )


# =============================================================================
# Draft Agent
# =============================================================================

def get_draft_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for DraftAgent.

    Accesses mode from context.context.config.mode to select mode-specific guidance.
    """
    from src.gen.env_gen import EnvGenContext
    ctx: EnvGenContext = context.context
    mode = ctx.config.mode.value

    # Select mode-specific guidance
    mode_guidance = DRAFT_AGENT_MODE_GENERAL if mode == "general" else DRAFT_AGENT_MODE_COMPLEX

    # Build the complete instructions
    return (
        f"{DRAFT_AGENT_ROLE}"
        f"\n\n"
        f"{mode_guidance}"
        f"\n\n"
        f"{DRAFT_AGENT_WORKFLOW}"
        f"\n\n"
        f"{DRAFT_AGENT_DESIGN_CONSTRAINTS}"
        f"\n\n"
        f"{DRAFT_AGENT_OUTPUT_FORMAT}"
    )

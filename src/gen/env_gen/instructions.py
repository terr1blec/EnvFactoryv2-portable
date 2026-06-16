"""Dynamic instructions for the EnvGen pipeline."""

from agents import RunContextWrapper, Agent

from src.gen.env_gen.prompts import (
    # Research Agent
    RESEARCH_AGENT_PROMPT_REAL,
    RESEARCH_AGENT_PROMPT_GUIDED,
    RESEARCH_AGENT_PROMPT_COMPLEX,
    # Draft Agent
    DRAFT_AGENT_ROLE,
    DRAFT_AGENT_MODE_REAL,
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
    from src.gen.env_gen import EnvGenContext
    ctx: EnvGenContext = context.context
    mode = ctx.config.mode.value

    # Select mode-specific prompt (each is a complete, standalone prompt).
    # Runtime data (available domains, catalogue, sketch folder) is supplied via
    # the user prompt, so the system prompt needs no formatting.
    if mode == "real":
        return RESEARCH_AGENT_PROMPT_REAL
    elif mode == "guided":
        return RESEARCH_AGENT_PROMPT_GUIDED
    elif mode == "complex":
        return RESEARCH_AGENT_PROMPT_COMPLEX
    else:
        raise ValueError(f"Unknown mode: {mode}")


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
    mode_guidance = DRAFT_AGENT_MODE_REAL if mode == "real" else DRAFT_AGENT_MODE_COMPLEX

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

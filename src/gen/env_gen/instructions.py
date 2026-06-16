"""Dynamic instructions for the EnvGen pipeline."""

from agents import RunContextWrapper, Agent

from src.gen.env_gen.prompts import (
    # Research Agent
    RESEARCH_AGENT_PROMPT_FAITHFUL,
    RESEARCH_AGENT_PROMPT_COMPLEX,
    RESEARCH_AGENT_GUIDANCE,
    # Draft Agent
    DRAFT_AGENT_ROLE,
    DRAFT_AGENT_MODE_FAITHFUL,
    DRAFT_AGENT_MODE_COMPLEX,
    DRAFT_AGENT_GUIDANCE,
    DRAFT_AGENT_WORKFLOW,
    DRAFT_AGENT_DESIGN_CONSTRAINTS,
    DRAFT_AGENT_RUBRIC_FAITHFUL,
    DRAFT_AGENT_RUBRIC_COMPLEX,
    DRAFT_AGENT_DESIGN_GUIDELINES,
    DRAFT_AGENT_OUTPUT_FORMAT,
)


# =============================================================================
# Research Agent
# =============================================================================

def get_research_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for ResearchAgent.

    Two modes (faithful / complex). `user_guidence` is orthogonal: when present it
    appends a guidance block that makes the guidance the primary research direction.
    """
    from src.gen.env_gen import EnvGenContext
    ctx: EnvGenContext = context.context
    mode = ctx.config.mode.value

    # Select mode-specific prompt (each is a complete, standalone prompt).
    # Runtime data (available domains, catalogue, sketch folder, guidance text) is
    # supplied via the user prompt, so the system prompt needs no formatting.
    if mode == "faithful":
        base = RESEARCH_AGENT_PROMPT_FAITHFUL
    elif mode == "complex":
        base = RESEARCH_AGENT_PROMPT_COMPLEX
    else:
        raise ValueError(f"Unknown mode: {mode}")

    if ctx.config.user_guidence:
        base = f"{base}\n\n{RESEARCH_AGENT_GUIDANCE}"
    return base


# =============================================================================
# Draft Agent
# =============================================================================

def get_draft_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for DraftAgent.

    Two modes (faithful / complex) select the sketch + rubric guidance. When
    `user_guidence` is present, a guidance block is appended so the guidance is
    folded into both the design_guidelines and the rubric.
    """
    from src.gen.env_gen import EnvGenContext
    ctx: EnvGenContext = context.context
    mode = ctx.config.mode.value

    # Select mode-specific sketch guidance and rubric guidance.
    mode_guidance = {
        "faithful": DRAFT_AGENT_MODE_FAITHFUL,
        "complex": DRAFT_AGENT_MODE_COMPLEX,
    }.get(mode)
    rubric_guidance = {
        "faithful": DRAFT_AGENT_RUBRIC_FAITHFUL,
        "complex": DRAFT_AGENT_RUBRIC_COMPLEX,
    }.get(mode)
    if mode_guidance is None or rubric_guidance is None:
        raise ValueError(f"Unknown mode: {mode}")

    # Assemble: role, mode guidance, workflow, constraints, rubric + design-guideline
    # guidance, an optional user-guidance block, then the output format.
    parts = [
        DRAFT_AGENT_ROLE,
        mode_guidance,
        DRAFT_AGENT_WORKFLOW,
        DRAFT_AGENT_DESIGN_CONSTRAINTS,
        rubric_guidance,
        DRAFT_AGENT_DESIGN_GUIDELINES,
    ]
    if ctx.config.user_guidence:
        parts.append(DRAFT_AGENT_GUIDANCE)
    parts.append(DRAFT_AGENT_OUTPUT_FORMAT)

    return "\n\n".join(parts)

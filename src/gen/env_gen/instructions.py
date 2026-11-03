"""Dynamic instructions for the EnvGen pipeline."""

from agents import RunContextWrapper, Agent

from src.utils.agent_tools import web_enabled
from src.gen.env_gen.prompts import (
    CONTRACT_CONFLICT_PROMPT,
    OFFLINE_RESEARCH_NOTE,
    RESEARCH_AGENT_PROMPT_REAL,
    RESEARCH_AGENT_PROMPT_COMPLEX,
    DRAFT_AGENT_PROMPT_REAL,
    DRAFT_AGENT_PROMPT_COMPLEX,
)


def get_research_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for ResearchAgent."""
    ctx = context.context
    mode = ctx.config.mode.value
    if mode == "real":
        prompt = RESEARCH_AGENT_PROMPT_REAL
    elif mode == "complex":
        prompt = RESEARCH_AGENT_PROMPT_COMPLEX
    else:
        raise ValueError(f"Unknown mode: {mode}")
    prompt += CONTRACT_CONFLICT_PROMPT
    return prompt if web_enabled() and not getattr(ctx, "offline_research", False) else prompt + OFFLINE_RESEARCH_NOTE


def get_draft_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for DraftAgent."""
    ctx = context.context
    mode = ctx.config.mode.value
    if mode == "real":
        prompt = DRAFT_AGENT_PROMPT_REAL
    elif mode == "complex":
        prompt = DRAFT_AGENT_PROMPT_COMPLEX
    else:
        raise ValueError(f"Unknown mode: {mode}")
    return (
        (prompt + CONTRACT_CONFLICT_PROMPT)
        .replace("{max_guidelines}", str(ctx.config.max_guidelines))
        .replace("{max_tools}", str(ctx.config.max_tools))
        .replace("{max_entities}", str(ctx.config.max_entities))
    )


def get_agent_judge_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for JudgeAgent (agent-as-judge)."""
    return context.context.judge_prompt

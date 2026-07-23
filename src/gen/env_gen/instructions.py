"""Dynamic instructions for the EnvGen pipeline."""

from agents import RunContextWrapper, Agent

from src.gen.env_gen.prompts import (
    RESEARCH_AGENT_PROMPT_REAL,
    RESEARCH_AGENT_PROMPT_COMPLEX,
    DRAFT_AGENT_PROMPT_REAL,
    DRAFT_AGENT_PROMPT_COMPLEX,
    VALIDATE_AGENT_PROMPT_REAL,
    VALIDATE_AGENT_PROMPT_COMPLEX,
)


def get_research_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for ResearchAgent."""
    ctx = context.context
    mode = ctx.config.mode.value
    if mode == "real":
        return RESEARCH_AGENT_PROMPT_REAL
    elif mode == "complex":
        return RESEARCH_AGENT_PROMPT_COMPLEX
    else:
        raise ValueError(f"Unknown mode: {mode}")


def get_draft_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for DraftAgent."""
    ctx = context.context
    mode = ctx.config.mode.value
    if mode == "real":
        return DRAFT_AGENT_PROMPT_REAL
    elif mode == "complex":
        return DRAFT_AGENT_PROMPT_COMPLEX
    else:
        raise ValueError(f"Unknown mode: {mode}")


def get_test_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for TestAgent (judge_backend="test")."""
    ctx = context.context
    mode = ctx.config.mode.value
    if mode == "real":
        return VALIDATE_AGENT_PROMPT_REAL
    elif mode == "complex":
        return VALIDATE_AGENT_PROMPT_COMPLEX
    else:
        raise ValueError(f"Unknown mode: {mode}")


def get_agent_judge_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for JudgeAgent (judge_backend="agent_as_judge")."""
    return context.context.judge_prompt

"""Dynamic instructions for the EnvGen pipeline."""

import json

from agents import RunContextWrapper, Agent

from src.gen.env_gen.prompts import (
    RESEARCH_AGENT_PROMPT_REAL,
    RESEARCH_AGENT_PROMPT_COMPLEX,
    DRAFT_AGENT_PROMPT_REAL,
    DRAFT_AGENT_PROMPT_COMPLEX,
    DB_TEST_AGENT_PROMPT,
    TEST_AGENT_PROMPT,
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


def get_db_test_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for DBTestAgent."""
    ctx = context.context
    db_code = ctx.extra_info["db_code"]

    return DB_TEST_AGENT_PROMPT.format(db_code=db_code)

def get_test_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for TestAgent."""
    ctx = context.context
    code = ctx.extra_info.get("code", "")

    return TEST_AGENT_PROMPT.format(code=code)
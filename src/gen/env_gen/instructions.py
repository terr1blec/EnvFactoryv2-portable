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
    schema_code = ctx.extra_info.get("schema_code", "")

    return (
        f"{DB_TEST_AGENT_PROMPT}\n\n"
        f"# Database Schema Under Test\n"
        f"```python\n"
        f"{schema_code}\n"
        f"```"
    )


def get_test_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for TestAgent."""
    ctx = context.context
    full_code = ctx.extra_info.get("full_code", "")
    sketch = ctx.extra_info.get("sketch", {})
    sketch_text = json.dumps(sketch, ensure_ascii=False, indent=2) if sketch else "{}"

    return (
        f"{TEST_AGENT_PROMPT}\n\n"
        f"# Environment Under Test\n"
        f"```python\n"
        f"{full_code}\n"
        f"```\n\n"
        f"# Sketch\n"
        f"{sketch_text}"
    )

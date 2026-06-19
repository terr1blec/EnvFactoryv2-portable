"""Dynamic instructions for the EnvGen pipeline."""

from agents import RunContextWrapper, Agent

from src.gen.env_gen.prompts import (
    # Draft Agent
    DRAFT_AGENT_PROMPT,
    DRAFT_AGENT_MODE_REAL,
    DRAFT_AGENT_MODE_COMPLEX,
    # DB Test Agent
    DB_TEST_AGENT_PROMPT,
    # Test Agent
    TEST_AGENT_PROMPT,
)

# =============================================================================
# Draft Agent
# =============================================================================

def get_draft_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for DraftAgent.

    Appends mode-specific guidance (REAL or COMPLEX) to the base prompt.
    """
    from src.gen.env_gen import EnvGenContext
    ctx: EnvGenContext = context.context
    mode = ctx.config.mode.value

    mode_guidance = {
        "real": DRAFT_AGENT_MODE_REAL,
        "complex": DRAFT_AGENT_MODE_COMPLEX,
    }.get(mode)
    if mode_guidance is None:
        raise ValueError(f"Unknown mode: {mode}")

    return f"{DRAFT_AGENT_PROMPT}\n\n{mode_guidance}"


# =============================================================================
# DB Test Agent
# =============================================================================

def get_db_test_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for DBTestAgent.

    Injects the schema code from context into the system prompt so the user
    prompt can focus on the task (rubric evaluation or test generation).
    """
    from src.gen.env_gen import EnvGenContext
    ctx: EnvGenContext = context.context
    schema_code = ctx.extra_info.get("schema_code", "")

    return (
        f"{DB_TEST_AGENT_PROMPT}\n\n"
        f"# Database Schema Under Test\n"
        f"```python\n"
        f"{schema_code}\n"
        f"```"
    )


# =============================================================================
# Test Agent
# =============================================================================

def get_test_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for TestAgent.

    Injects the full code and sketch from context into the system prompt so
    the user prompt can focus on the task (rubric evaluation or test generation).
    """
    import json
    from src.gen.env_gen import EnvGenContext
    ctx: EnvGenContext = context.context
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

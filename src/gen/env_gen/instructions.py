"""Dynamic instructions for the EnvGen pipeline."""

from agents import RunContextWrapper, Agent

from src.utils.agent_tools import web_enabled
from src.gen.env_gen.prompts import (
    CONTRACT_CONFLICT_PROMPT,
    ENVIRONMENT_NAMING_PROMPT,
    OFFLINE_RESEARCH_NOTE,
    RESEARCH_AGENT_PROMPT_REAL,
    RESEARCH_AGENT_PROMPT_COMPLEX,
    DRAFT_AGENT_PROMPT_REAL,
    DRAFT_AGENT_PROMPT_COMPLEX,
)


def draft_tool_limit(config, name: str | None) -> int:
    """Reserve modest local workflow room beyond unique mandatory wire endpoints."""
    endpoints = {
        contract[operation]
        for contract in getattr(config, "handoff_contracts", ())
        for role, operation in (("producer", "produce_tool"), ("recipient", "receive_tool"))
        if contract[role] == name
    }
    return max(config.max_tools, len(endpoints) + 6) if endpoints else config.max_tools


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
    prompt += ENVIRONMENT_NAMING_PROMPT + CONTRACT_CONFLICT_PROMPT
    if getattr(ctx.config, "research_guidance", None):
        prompt += """
# Directed Research
Use the supplied research guidance as a starting point for independent search and
source selection within the assigned environment and shared contracts. Compare useful
primary sources, pursue consequential questions and choose the most suitable supported
approach. Suggested products and benchmarks are references, not mandatory blueprints,
unless the user explicitly fixes the target. A benchmark or simulator may itself be the reproduction target
when explicitly requested. When useful, inspect its state models, implementations and
tests together; use task examples to understand workflows rather than fix their structure.
Distinguish observed simulator behavior from vendor API guarantees and required local
adaptations. Unsupported or inaccessible details remain unknown. Scope retrieval to
the selected environment and unresolved questions within the normal research budget.
"""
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
        (prompt + ENVIRONMENT_NAMING_PROMPT + CONTRACT_CONFLICT_PROMPT)
        .replace("{max_guidelines}", str(ctx.config.max_guidelines))
        .replace("{max_tools}", str(draft_tool_limit(ctx.config, getattr(ctx.config, "expected_name", None) or ctx.env_name)))
        .replace("{max_entities}", str(ctx.config.max_entities))
    )


def get_agent_judge_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for JudgeAgent (agent-as-judge)."""
    return context.context.judge_prompt

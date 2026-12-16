"""Dynamic instructions for the EnvGen pipeline."""

from agents import RunContextWrapper, Agent

from src.utils.agent_tools import web_enabled
from src.gen.env_gen.profiles import render_profile_prompt, simulated_auth
from src.gen.env_gen.prompts import (
    CONTRACT_CONFLICT_PROMPT,
    ENVIRONMENT_NAMING_PROMPT,
    OFFLINE_RESEARCH_NOTE,
    RESEARCH_AGENT_PROMPT_REAL,
    RESEARCH_AGENT_PROMPT_COMPLEX,
    DRAFT_AGENT_PROMPT_REAL,
    STRUCTURED_HANDOFF_DRAFT_PROMPT,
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
    prompt = render_profile_prompt(prompt, ctx.config, "research")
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
    online = not simulated_auth(ctx.config) and web_enabled() and not getattr(ctx, "offline_research", False)
    return prompt if online else prompt + OFFLINE_RESEARCH_NOTE


def get_draft_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for DraftAgent."""
    ctx = context.context
    mode = ctx.config.mode.value
    if mode == "real":
        prompt = DRAFT_AGENT_PROMPT_REAL
        if getattr(ctx.config, "handoff_contracts", ()):
            prompt += STRUCTURED_HANDOFF_DRAFT_PROMPT
    elif mode == "complex":
        prompt = DRAFT_AGENT_PROMPT_COMPLEX
    else:
        raise ValueError(f"Unknown mode: {mode}")
    prompt = render_profile_prompt(prompt, ctx.config, "draft")
    tool_limit = draft_tool_limit(ctx.config, getattr(ctx.config, "expected_name", None) or ctx.env_name)
    prompt += ("\nLet business needs determine the tool count; tool and entity limits are ceilings, not targets. "
               "Keep mandatory ecosystem wire endpoints and the operations needed to complete core workflows; "
               "do not add tools just to reach a count.")
    prompt += ("\nWhen a negative outcome stores a record, put writes:true on that output example, beside "
               "return, and show the completed business record. A native refusal stores nothing, even for "
               "audit. Keep its receipt lifecycle and the shared interface consistent.")
    if (parts := getattr(ctx, "draft_parts", None)) is not None:
        prompt += (
            "\n# Submitting the initial Draft in parts\n"
            "Use save_draft_items in small batches (at most 3 to 4 entities or 3 to 4 tools per call) so each "
            "response stays short under high reasoning and avoids gateway timeouts. Start saving as soon as "
            "the first definitions are ready. Use the full entry schema above, including the same wire, "
            "state and behavior obligations (every tool must declare boolean writes, and every parameter must "
            "declare boolean required and a JSON Schema type: string, integer, number, boolean, array, or object). "
            "A later call with the same name replaces that entry. "
            "In your final <sketch>, list the saved entity and tool names in the desired order instead of "
            "repeating their definitions. Include all other sketch fields and the complete <guidelines> as usual. "
            f"Already saved entities: {list(parts['entities'])}. Already saved tools: {list(parts['tools'])}."
        )
    return (
        (prompt + ENVIRONMENT_NAMING_PROMPT + CONTRACT_CONFLICT_PROMPT)
        .replace("{max_guidelines}", str(ctx.config.max_guidelines))
        .replace("{max_tools}", str(tool_limit))
        .replace("{max_entities}", str(ctx.config.max_entities))
    )


def get_agent_judge_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Dynamic instructions for JudgeAgent (agent-as-judge)."""
    return context.context.judge_prompt

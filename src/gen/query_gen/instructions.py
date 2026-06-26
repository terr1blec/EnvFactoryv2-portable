"""Dynamic, mode-aware instructions for the QueryGen pipeline.

Each function receives the OpenAI Agent SDK ``RunContextWrapper`` whose ``.context`` is a
``QueryGenContext``. Anything an instruction needs from the live run (the rendered tool
schemas for the current scope, the scenario text, the running conversation) is stashed
into ``context.extra_info`` by the corresponding state method *before* ``Runner.run`` —
the instruction only formats it. This keeps tool rendering (which needs the ToolManager)
out of these free functions.
"""

from agents import Agent, RunContextWrapper

from src.gen.query_gen.prompts import (
    SOLVE_AGENT_PROMPT,
    USER_AGENT_PROMPT,
    END_CONVERSATION_PROMPT,
)


def get_solve_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """SolveAgent system prompt: tools + (mode-dependent) interaction rule."""
    info = context.context.extra_info
    # `interaction_rule` is empty in NoUser mode; in User mode it tells the assistant it
    # may ask the user for genuinely missing, non-derivable information.
    interaction_rule = info.get("solve_interaction_rule", "")
    return SOLVE_AGENT_PROMPT.format(
        tools=info.get("solve_tools_text", ""),
        interaction_rule=interaction_rule,
    )


def get_user_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """UserAgent system prompt (User mode only)."""
    info = context.context.extra_info
    return USER_AGENT_PROMPT.format(
        scenario=info.get("scenario", ""),
        user_intent=info.get("user_intent", ""),
        conversation=info.get("conversation", ""),
    )


def get_end_conversation_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """EndConversation judge system prompt (User mode only)."""
    info = context.context.extra_info
    return END_CONVERSATION_PROMPT.format(
        scenario=info.get("scenario", ""),
        user_intent=info.get("user_intent", ""),
        conversation=info.get("conversation", ""),
    )

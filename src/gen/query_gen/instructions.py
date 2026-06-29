"""Dynamic, mode-aware instructions for the QueryGen pipeline.

Each function receives the OpenAI Agent SDK ``RunContextWrapper`` whose ``.context`` is a
``QueryGenContext``. Anything an instruction needs from the live run is stashed into
``context.extra_info`` by the corresponding state method *before* ``Runner.run``.

The SolveAgent's full system prompt (role instruction + tool block) is rendered once by the
pipeline via ``self.template.build_system`` — which keeps tool rendering and the model-family
template out of these free functions — and stored under ``solve_system``.
"""

from agents import Agent, RunContextWrapper

from src.gen.query_gen.prompts import (
    USER_AGENT_PROMPT,
    END_CONVERSATION_PROMPT,
)


def get_solve_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """SolveAgent system prompt: the template-rendered role + tools block."""
    return context.context.extra_info.get("solve_system", "")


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

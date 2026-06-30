"""Dynamic, mode-aware instructions for the QueryGen pipeline.

Each function receives the OpenAI Agent SDK ``RunContextWrapper`` whose ``.context`` is a
``QueryGenContext`` — the live run's typed state. Instructions read the fields they need
directly off that context (e.g. ``scenario``, ``assistant_prompt``, the current turn's goals).

The SolveAgent's full system prompt (role instruction + tool block) is rendered once by the
pipeline via ``self.template.build_system`` — which keeps tool rendering and the model-family
template out of these free functions — and stored on ``context.assistant_prompt``.
"""

from agents import Agent, RunContextWrapper

from src.gen.query_gen.prompts import (
    USER_AGENT_PROMPT,
    END_CONVERSATION_PROMPT,
)


def get_solve_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """SolveAgent system prompt: the template-rendered role + tools block."""
    return context.context.assistant_prompt


def get_user_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """UserAgent system prompt (User mode only)."""
    ctx = context.context
    goals = ctx.current_turn.goals if ctx.current_turn else ""
    return USER_AGENT_PROMPT.format(
        scenario=ctx.scenario,
        goals=goals,
        conversation="",
    )


def get_end_conversation_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """EndConversation judge system prompt (User mode only)."""
    ctx = context.context
    goals = ctx.current_turn.goals if ctx.current_turn else ""
    return END_CONVERSATION_PROMPT.format(
        scenario=ctx.scenario,
        goals=goals,
        conversation="",
    )

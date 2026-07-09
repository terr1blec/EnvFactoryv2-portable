"""Dynamic instructions for the QueryGen pipeline."""
from agents import Agent, RunContextWrapper

from src.gen.query_gen.prompts import SEED_AGENT_PROMPT


def get_seed_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the SeedAgent system prompt"""
    return SEED_AGENT_PROMPT.format(scenario=context.context.scenario)


def get_solve_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the SolveAgent system prompt."""
    return context.context.assistant_prompt


def get_agent_judge_teacher_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the Agent-as-a-Judge teacher system prompt."""
    return context.context.agent_judge_teacher_prompt

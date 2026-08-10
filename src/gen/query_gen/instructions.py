"""Dynamic instructions for the QueryGen pipeline."""
from agents import Agent, RunContextWrapper

from src.gen.query_gen.prompts import SEED_AGENT_PROMPT, JUDGE_AGENT_PROMPT


def get_seed_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the SeedAgent system prompt"""
    return SEED_AGENT_PROMPT.format(scenario=context.context.scenario)


def get_solve_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the SolveAgent system prompt, stamped with the simulated clock when there is one."""
    ctx = context.context
    clock = getattr(ctx, "clock", "")
    return f"{ctx.assistant_prompt}\n\nCurrent time: {clock}" if clock else ctx.assistant_prompt


def get_judge_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the JudgeAgent system prompt based on the judge backend."""
    ctx = context.context
    if ctx.config.judge_backend == "agent":
        return ctx.agent_judge_prompt
    return JUDGE_AGENT_PROMPT

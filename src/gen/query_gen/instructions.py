"""Dynamic instructions for the QueryGen pipeline."""
from agents import Agent, RunContextWrapper

def get_solve_agent_instructions(context: RunContextWrapper, agent: Agent) -> str:
    """Get the SolveAgent system prompt."""
    return context.context.assistant_prompt
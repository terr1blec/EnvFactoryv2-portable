import traceback
from functools import wraps
from typing import Callable

from agents.exceptions import MaxTurnsExceeded


def tool(func: Callable) -> Callable:
    """Mark a decorated method as an agent tool.
    
    Example:
        @tool
        def search(self, query: str) -> str: ...
    """
    func._is_agent_tool = True
    return func


def retry(agent_name: str):
    """Enable a decorated async method retry on exception.

    Args:
        agent_name: Name of the agent to retry.

    Example:
        @retry('search_agent')
        async def search(self, context) -> EnvGenState:
            result = await Runner.run(self.search_agent, context.prompt)
            return EnvGenState.Coding
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(self, context, *args, **kwargs):
            max_retries = self.config.max_retries
            agent = getattr(self, agent_name)
            sub_id = kwargs.get("sub_id", agent.name)

            for attempt in range(max_retries + 1):
                try:
                    return await func(self, context, *args, **kwargs)
                except Exception as e:
                    traceback.print_exc()

                    if attempt == max_retries:
                        raise Exception(f"❌ Max retries reached for agent {agent.name}.")

                    if isinstance(e, MaxTurnsExceeded):
                        retry_msg = ("⚠️ Maximum turns reached. Stop and finalize your output now.")
                    else:
                        retry_msg = f"⚠️ Error attempt: {repr(e)}. Please retry...\n"
                    self.context_manager.set_prompt(context.id, sub_id, retry_msg)

        return wrapper
    return decorator

import traceback
from functools import wraps
from typing import Callable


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

    On each failed attempt it prints the traceback and appends an error message
    to the agent's context via add_prompt so the next attempt can see it. When
    all attempts are exhausted it raises `MaxRetriesExceeded`, chaining the last
    underlying exception as the cause.

    Args:
        agent_name: Name of the attribute on self that holds the agent (e.g. 'search_agent')

    Raises:
        MaxRetriesExceeded: when every attempt fails.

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

            for attempt in range(max_retries + 1):
                try:
                    return await func(self, context, *args, **kwargs)
                except Exception as e:
                    traceback.print_exc()

                    if attempt == max_retries:
                        raise Exception(f"Max retries reached for agent {agent.name}.")

                    err_msg = f"Error attempt: {repr(e)}. Please retry...\n"
                    if agent.name == "CodeAgent":
                        self.context_manager.set_prompt(agent.name, context.id, err_msg)
                    else:
                        self.context_manager.add_prompt(agent.name, context.id, err_msg)

        return wrapper
    return decorator

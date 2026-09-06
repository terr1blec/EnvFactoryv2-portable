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

    Args:
        agent_name: Name of the agent to retry.

    Example:
        @retry('search_agent')
        async def search(self, context) -> EnvGenState:
            result = await Runner.run(self.search_agent, context.prompt)
            return EnvGenState.Coding
    """
    # Imported here, not at module scope: every tool module imports `tool` from
    # this file, and the sandbox image carries the tools without the agents SDK
    # that only `retry` needs.
    from agents.exceptions import MaxTurnsExceeded

    def decorator(func):
        @wraps(func)
        async def wrapper(self, *args, **kwargs):
            max_retries = self.config.max_retries
            agent = getattr(self, agent_name)
            keyed = args[0] if args else kwargs["context"]
            sub_id = kwargs.get("sub_id", agent.name)

            for attempt in range(max_retries + 1):
                try:
                    return await func(self, *args, **kwargs)
                except Exception as e:
                    traceback.print_exc()

                    if attempt == max_retries:
                        raise Exception(f"❌ Max retries reached for agent {agent.name}.")

                    if isinstance(e, MaxTurnsExceeded):
                        retry_msg = ("⚠️ Maximum turns reached. Stop and finalize your output now.")
                    elif isinstance(e, AssertionError):
                        retry_msg = f"{e}\n"
                    else:
                        retry_msg = f"⚠️ Error attempt: {e}. Please retry...\n"
                    self.context_manager.set_prompt(keyed.id, sub_id, retry_msg)

        return wrapper
    return decorator

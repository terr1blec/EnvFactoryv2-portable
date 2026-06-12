import traceback
from functools import wraps


def retry(agent_name: str):
    """
    Decorator that retries an async method on exception up to max_retries times.

    When an exception occurs, it:
    1. Prints the traceback
    2. Appends error message to context manager via add_prompt
    3. Retries the function

    Args:
        agent_name: Name of the attribute on self that holds the agent (e.g. 'search_agent')

    The decorated method must have signature: async def method(self, context) -> StateEnum
    And the class must have:
    - self.context_manager with add_prompt method
    - self.config.max_retries
    - self.{agent_name} Agent instance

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
                    if attempt == max_retries:
                        raise
                    
                    traceback.print_exc()
                    
                    err_msg = f"Error attempt: {repr(e)}. Please retry...\n"
                    self.context_manager.add_prompt(agent.name, context.id, err_msg)
        
        return wrapper
    return decorator

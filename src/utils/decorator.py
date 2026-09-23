import traceback
from functools import wraps
from typing import Callable


class ModelOutputError(RuntimeError):
    """Model-correctable output failed the bounded validation retry budget."""


class ModelOutputValidationError(ValueError):
    """A parsed model response violates the stage's output contract."""


def tool(func: Callable) -> Callable:
    """Mark a decorated method as an agent tool.
    
    Example:
        @tool
        def search(self, query: str) -> str: ...
    """
    func._is_agent_tool = True
    return func


def retry(
    agent_name: str,
    *,
    max_retries: int | None = None,
    fresh_session_on_retry: bool = False,
):
    """Retry model-correctable output failures only after a full task was sent.

        Args:
            agent_name: Name of the agent to retry.
            fresh_session_on_retry: Close the current agent session before a
                model-output retry while preserving the retry mailbox and
                original prompt contract.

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
            retry_limit = (
                self.config.max_retries
                if max_retries is None
                else max_retries
            )
            agent = getattr(self, agent_name)
            keyed = args[0] if args else kwargs["context"]
            sub_id = kwargs.get("sub_id", agent.name)

            try:
                for attempt in range(retry_limit + 1):
                    try:
                        return await func(self, *args, **kwargs)
                    except (AssertionError, ModelOutputValidationError, MaxTurnsExceeded) as e:
                        get_contract = getattr(self.context_manager, "get_prompt_contract", None)
                        original = get_contract(keyed.id, sub_id) if get_contract else None
                        # No task was sent: this is a construction failure, not bad model output.
                        if not original:
                            raise
                        traceback.print_exc()

                        if attempt == retry_limit:
                            raise ModelOutputError(f"Max output retries reached for {agent.name}: {e}") from e

                        if isinstance(e, MaxTurnsExceeded):
                            retry_msg = ("⚠️ Maximum turns reached. Stop and finalize your output now.")
                        else:
                            retry_msg = f"{e}\n"
                        retry_msg += (
                            "\nCorrect the issue above while preserving the full task "
                            "contract below.\n\n" + original
                        )
                        if fresh_session_on_retry:
                            reset_session = getattr(
                                self.context_manager, "reset_session", None
                            )
                            if reset_session:
                                reset_session(keyed.id, sub_id)
                        self.context_manager.set_prompt(keyed.id, sub_id, retry_msg)
            finally:
                context_manager = getattr(self, "context_manager", None)
                clear_contract = getattr(context_manager, "clear_prompt_contract", None)
                if clear_contract:
                    clear_contract(keyed.id, sub_id)

        return wrapper
    return decorator

import logging
from functools import wraps
from typing import Callable

logger = logging.getLogger(__name__)


class ModelOutputError(RuntimeError):
    """Model-correctable output failed the bounded validation retry budget."""


class ModelOutputValidationError(ValueError):
    """A parsed model response violates the stage's output contract."""


class ContextOverflowError(ModelOutputError):
    """The session's prompt alone leaves no room for a completion; resending it cannot succeed."""


def provider_failure_kind(error: BaseException) -> str:
    """Keep provider failures separate from generated-code and output-contract defects."""
    import litellm
    from openai import APIError, APIConnectionError

    if not isinstance(error, Exception):
        return "" # A cancellation is never a provider failure, even one raised during a retry's backoff
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, ContextOverflowError):
            return "" # Caused by this session's own history, not by the provider
        if isinstance(error, (APIError, APIConnectionError, litellm.APIError)):
            status = getattr(error, "status_code", None)
            if status == 402 or "insufficient balance" in str(error).lower():
                return "balance"
            if status == 429:
                return "rate_limit"
            if "unauthorized_access_rejected" in str(error):
                return "content" # A gateway content filter refuses this payload every time
            return "provider"
        error = error.__cause__ or error.__context__
    return ""


def tool(func: Callable) -> Callable:
    """Mark a decorated method as an agent tool.
    
    Example:
        @tool
        def search(self, query: str) -> str: ...
    """
    func._is_agent_tool = True
    return func


def _retry_prompt(error: BaseException, contract: str, *, fresh_session: bool, out_of_turns: bool) -> str:
    """The next prompt after a rejected output.

    A kept session already holds the task and the rejected output, so it needs only the correction;
    a fresh session holds neither, so it gets the full task and then the latest failure.
    """
    if fresh_session:
        if out_of_turns:
            failure = "it ran out of turns before finishing"
        elif isinstance(error, ContextOverflowError):
            failure = "its conversation filled the context window before it finished; write less prose and reach the output in fewer turns"
        else:
            failure = str(error)
        return f"{contract}\n\nA previous attempt at this task was rejected: {failure}\nAvoid that failure."
    if out_of_turns:
        return "⚠️ Maximum turns reached. Stop and finalize your output now."
    if "Reply with only" in str(error): # The error already names the reply format
        return str(error)
    return f"{error}\n\nCorrect the issue above. The task and its output format are unchanged."


def retry(agent_name: str, *, max_retries: int | None = None, fresh_session: bool = False):
    """Retry an agent stage whose output failed its contract.

    Only failures raised after the stage recorded its prompt contract are retried; earlier ones are
    construction bugs and propagate. `fresh_session` sets what a retry remembers: False keeps the
    session, so the rejected output stays part of the agent's experience (producers such as Design,
    Propose and Grade); True restarts it, so a verdict is formed again without anchoring
    on the rejected one (judges and auditors). A context overflow always restarts the session, since
    the kept one cannot take another turn. `max_retries` defaults to `config.output_max_retries`.

    Example:
        @retry("judge_agent", fresh_session=True)
        async def judge(self, context, *, sub_id): ...
    """
    # Imported here, not at module scope: every tool module imports `tool` from
    # this file, and the sandbox image carries the tools without the agents SDK
    # that only `retry` needs.
    from agents.exceptions import MaxTurnsExceeded

    retryable = (AssertionError, ModelOutputValidationError, MaxTurnsExceeded, ContextOverflowError)

    def decorator(func):
        @wraps(func)
        async def wrapper(self, *args, **kwargs):
            limit = self.config.output_max_retries if max_retries is None else max_retries
            agent = getattr(self, agent_name)
            run_id = (args[0] if args else kwargs["context"]).id
            sub_id = kwargs.get("sub_id", agent.name)
            manager = self.context_manager
            try:
                for attempt in range(limit + 1):
                    try:
                        return await func(self, *args, **kwargs)
                    except retryable as exc:
                        contract = manager.get_prompt_contract(run_id, sub_id)
                        if not contract:
                            raise # No task was sent: a construction failure, not a model output
                        overflow = isinstance(exc, ContextOverflowError)
                        if attempt == limit:
                            if overflow:
                                raise
                            raise ModelOutputError(f"Max output retries reached for {agent.name}: {exc}") from exc
                        logger.warning("🔁 %s output rejected (retry %d/%d): %s", agent.name, attempt + 1, limit, exc)
                        if record_retry := getattr(getattr(self, "logger", None), "record_retry", None):
                            record_retry(run_id, agent.name, "context_overflow" if overflow else
                                         "max_turns" if isinstance(exc, MaxTurnsExceeded) else "output_format")
                        if fresh_session or overflow: # An overflowed session cannot take another turn
                            manager.reset_session(run_id, sub_id)
                        manager.set_prompt(run_id, sub_id, _retry_prompt(
                            exc, contract, fresh_session=fresh_session or overflow,
                            out_of_turns=isinstance(exc, MaxTurnsExceeded),
                        ))
            finally:
                manager.clear_prompt_contract(run_id, sub_id)

        return wrapper
    return decorator

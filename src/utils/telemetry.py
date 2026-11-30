"""Agent-run telemetry: wall time, categorized retries and one row per provider request.

Stdlib only, so `src.utils.decorator` and sandboxed tools can import it without the agents SDK.
Rows never hold prompts, outputs, keys or full URLs: identities are random UUIDs and errors
are recorded as a category plus exception class name.
"""
from __future__ import annotations

import contextvars
import math
import re
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Callable, Iterator, Optional

SCHEMA = 1
BUCKET = "_telemetry"  # Log bucket holding agent_run and retry rows; never a usage summary

TRANSPORT_RETRIES = ("network", "timeout", "rate_limit", "server_error", "provider_error")
RETRY_CATEGORIES = (
    *TRANSPORT_RETRIES,
    "context_shrink",  # The transport resent with a smaller completion limit
    "reasoning_replay",  # The transport resent without replayed reasoning a gateway rejected
    "degenerate",  # A degenerate response was resampled
    "output_format",  # The stage rejected the parsed output
    "max_turns",
    "context_overflow",
    "missing_tag",  # One nudge for a reply without its required tags
)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


_URL = re.compile(r"\b([a-zA-Z][a-zA-Z0-9+.-]*)://(?:[^\s/@]+@)?([^\s/?#'\"]+)[^\s'\"]*")
_SECRET_VALUE = re.compile(r"\b(?:sk|pk|rk|ak|key|tok)[-_][A-Za-z0-9_\-]{12,}|\bBearer\s+\S+", re.IGNORECASE)


def redact(text: str) -> str:
    """Reduce URLs to scheme://host and mask secret-looking tokens."""
    return _SECRET_VALUE.sub("[redacted]", _URL.sub(r"\1://\2", str(text)))


def sanitize_model(model) -> str:
    """A transport model id without any endpoint: `openai/x`, never a URL."""
    text = str(model or "")
    if "://" in text:
        text = text.rsplit("/", 1)[-1]
    return redact(text)[:200]


def error_category(error: BaseException) -> str:
    """Classify by class names and HTTP status so this module needs no SDK imports."""
    if not isinstance(error, Exception):
        return "cancelled"
    names = {cls.__name__ for cls in type(error).__mro__}
    # LiteLLM reports a dropped connection as a 500; the transport cause underneath tells them apart
    causes, cause, seen = set(names), error, set()
    while cause is not None and id(cause) not in seen and len(seen) < 8:
        seen.add(id(cause))
        causes.update(cls.__name__ for cls in type(cause).__mro__)
        cause = cause.__cause__ or cause.__context__
    status = getattr(error, "status_code", None)
    if names & {"ContextOverflowError", "ContextWindowExceededError"}:
        return "context_overflow"
    if status == 429 or "RateLimitError" in names:
        return "rate_limit"
    if causes & {"Timeout", "APITimeoutError", "TimeoutError", "TimeoutException"}:
        return "timeout"
    if causes & {"APIConnectionError", "ConnectionError", "NetworkError", "RemoteProtocolError"}:
        return "network"
    if (isinstance(status, int) and status >= 500) or names & {
        "InternalServerError", "BadGatewayError", "ServiceUnavailableError",
    }:
        return "server_error"
    if "BadRequestError" in names or (isinstance(status, int) and 400 <= status < 500):
        return "bad_request"
    if "APIError" in names:
        return "provider_error"
    return "other"


def transport_retry(error: BaseException) -> str:
    """The category of an error the connection loop resends; anything unclassified is a provider error."""
    category = error_category(error)
    return category if category in TRANSPORT_RETRIES else "provider_error"


class AgentRun:
    """One Runner invocation of one agent, including its connection retries."""

    def __init__(self, stage: str, agent: str):
        self.run_id = uuid.uuid4().hex
        self.stage = stage
        self.agent = agent
        self.started_at = utc_now()
        self._started = time.monotonic()
        self.retries: dict[str, int] = {}
        self.requests: list[dict] = []

    def row(self, outcome: str, error_type: str) -> dict:
        return {
            "kind": "agent_run", "schema": SCHEMA, "run_id": self.run_id,
            "stage": self.stage, "agent": self.agent,
            "started_at": self.started_at, "ended_at": utc_now(),
            "duration_seconds": round(time.monotonic() - self._started, 6),
            "outcome": outcome, "error_type": error_type,
            "retries": dict(self.retries), "requests": list(self.requests),
        }


_CURRENT: contextvars.ContextVar[Optional[AgentRun]] = contextvars.ContextVar("agent_run", default=None)


@contextmanager
def agent_run(stage: str, agent: str, persist: Callable[[dict], None]) -> Iterator[AgentRun]:
    """Scope one agent run; `persist` receives its row on success, failure and cancellation alike."""
    run = AgentRun(stage, agent)
    token = _CURRENT.set(run)
    outcome, error_type = "ok", ""
    try:
        yield run
    except BaseException as exc:
        outcome = "error" if isinstance(exc, Exception) else "cancelled"
        error_type = type(exc).__name__
        raise
    finally:
        _CURRENT.reset(token)
        persist(run.row(outcome, error_type))


def count_retry(category: str) -> None:
    """Count a retry against the current agent run; outside a run there is nothing to attribute."""
    if category not in RETRY_CATEGORIES:
        raise ValueError(f"Unknown retry category {category!r}")
    if (run := _CURRENT.get()) is not None:
        run.retries[category] = run.retries.get(category, 0) + 1


def retry_row(stage: str, agent: str, category: str) -> dict:
    """A retry decided between agent runs (output contract, turn limit, overflow, tag nudge)."""
    if category not in RETRY_CATEGORIES:
        raise ValueError(f"Unknown retry category {category!r}")
    return {"kind": "retry", "schema": SCHEMA, "event_id": uuid.uuid4().hex,
            "stage": stage, "agent": agent, "category": category, "at": utc_now()}


def _count(value) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def usage(prompt_tokens, completion_tokens, cache_hit_tokens=None, reasoning_tokens=None) -> Optional[dict]:
    """Provider-reported usage. An omitted or malformed count stays None, never a fabricated zero;
    a reported 0 is kept. Usage with no readable count at all is None."""
    counts = {"prompt_tokens": _count(prompt_tokens), "completion_tokens": _count(completion_tokens),
              "cache_hit_tokens": _count(cache_hit_tokens), "reasoning_tokens": _count(reasoning_tokens)}
    return None if all(value is None for value in counts.values()) else counts


class Request:
    """One network attempt. The row joins the current run when finished; without a run it is dropped."""

    def __init__(self, model):
        self._run = _CURRENT.get()
        self._started = time.monotonic()
        self._row: Optional[dict] = {"request_id": uuid.uuid4().hex, "model": sanitize_model(model),
                                     "started_at": utc_now()}

    def finish(self, *, usage: Optional[dict] = None, error: Optional[BaseException] = None,
               usage_status: Optional[str] = None) -> None:
        if self._row is None:
            return
        row, self._row = self._row, None
        row.update(
            duration_seconds=round(time.monotonic() - self._started, 6),
            outcome="ok" if error is None else "cancelled" if not isinstance(error, Exception) else "error",
            error=None if error is None else error_category(error),
            error_type=None if error is None else type(error).__name__,
            usage=usage,
            usage_status=usage_status or ("reported" if usage is not None and usage["prompt_tokens"] is not None and usage["completion_tokens"] is not None
                                          else "incomplete" if usage is not None else "unreturned" if error is not None else "missing"),
        )
        if self._run is not None:
            self._run.requests.append(row)


def parse_prices(table) -> dict:
    """Validate a `prices` table: exact model id -> currency and per-million token prices."""
    if not isinstance(table, dict):
        raise ValueError("prices must be a mapping of model id to price entries.")
    parsed = {}
    for model, entry in table.items():
        if not isinstance(model, str) or not model.strip():
            raise ValueError("prices keys must be non-empty model ids.")
        if not isinstance(entry, dict) or not {"currency", "input", "output"} <= set(entry) \
                or set(entry) - {"currency", "input", "output", "cached_input"}:
            raise ValueError(f"prices.{model} needs currency, input and output, and optionally cached_input.")
        if not isinstance(entry["currency"], str) or not entry["currency"].strip():
            raise ValueError(f"prices.{model}.currency must be a non-empty string.")
        for key in ("input", "output", "cached_input"):
            value = entry.get(key, entry["input"])
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"prices.{model}.{key} must be a non-negative number per million tokens.")
        parsed[model] = {"currency": entry["currency"].strip(), "input": float(entry["input"]),
                         "cached_input": float(entry.get("cached_input", entry["input"])),
                         "output": float(entry["output"])}
    return parsed


def cost(price: Optional[dict], prompt_tokens, cache_hit_tokens, completion_tokens) -> Optional[float]:
    """Cost in the price's currency; None when unpriced or when unknown cache tokens change the price."""
    if price is None or prompt_tokens is None or completion_tokens is None:
        return None
    if cache_hit_tokens is None:
        if price["cached_input"] != price["input"]:
            return None
        cache_hit_tokens = 0
    if not 0 <= cache_hit_tokens <= prompt_tokens:
        return None
    return ((prompt_tokens - cache_hit_tokens) * price["input"] + cache_hit_tokens * price["cached_input"]
            + completion_tokens * price["output"]) / 1e6


def priced(request: dict, prices: dict) -> dict:
    """A request row with its price snapshot and cost; an unconfigured model stays unpriced."""
    price = prices.get(request.get("model"))
    used = request.get("usage")
    amount = None if used is None else cost(
        price, used["prompt_tokens"], used["cache_hit_tokens"], used["completion_tokens"])
    return {**request, "price": dict(price) if price else None,
            "cost": amount, "currency": price["currency"] if price else None}
class DurableLedgerWriter:
    """Opt-in process-safe append-only request and event journal."""

    def __init__(self, path):
        from pathlib import Path
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, record):
        import fcntl
        import json
        import os
        from src.utils.mapping import redacted_effective_request_config
        payload = json.dumps(redacted_effective_request_config(record), sort_keys=True, allow_nan=False) + '\n'
        with self.path.open('a', encoding='utf-8') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())

    def request_started(self, request_id, **fields):
        self.append(dict(fields, record_type='request', transition='started', request_id=request_id))

    def request_finished(self, request_id, *, status, usage=None, usage_status=None, **fields):
        if status not in {'ok', 'failed', 'cancelled'}:
            raise ValueError('Invalid request status')
        self.append(dict(fields, record_type='request', transition='finished', request_id=request_id,
                         status=status, usage=usage, usage_status=usage_status or ('known' if usage is not None else 'unknown')))

    def event(self, **fields):
        self.append(dict(fields, record_type='event'))

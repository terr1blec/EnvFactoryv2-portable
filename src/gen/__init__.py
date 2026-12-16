import asyncio
import contextvars
import json
import logging
import math
import os
import random
import re
import sys
import time
from abc import ABC, abstractmethod
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, ClassVar, Dict, Optional, Tuple, Type, TypeVar
from uuid import uuid4

import aiofiles
import litellm
import yaml
from dotenv import load_dotenv
from openai import APIConnectionError, APITimeoutError, AsyncOpenAI, InternalServerError, RateLimitError
from openai.types.shared import Reasoning

from agents import Agent, ModelSettings, RunConfig, Runner, SQLiteSession, set_tracing_disabled
from agents.extensions.models.litellm_model import LitellmModel
from agents.items import (
    MessageOutputItem, ReasoningItem, ToolCallItem, ToolCallOutputItem
)
from agents.result import RunResult

from src.gen.prompts import EMPTY_REPLY_PROMPT, FINALIZING_PROMPT, MISSING_TAG_PROMPT, TOOL_PARSE_ERROR
from src.tools.tool_manager import AUTHOR_ENV
from src.tools.world_author import WorldAuthor
from src.tools.tool_template import get_template
from src.utils.litellm import DegenGuardLitellmModel, DegenGuardResponsesModel
from src.utils.mapping import PROVIDER_MAPPING, PROVIDER_MAX_TOKENS
from src.utils.parser import json_error_context, json_object, parse_bare_json, parse_structured_output, strip_code_fences
from src.utils import telemetry

def runtime_overrides() -> dict:
    """Serving settings from the environment, shared by every entry point that loads a Gen config."""
    overrides = {}
    if model := os.getenv("GEN_MODEL"):
        overrides["model"] = model
    if family := os.getenv("GEN_MODEL_FAMILY"):
        overrides["model_family"] = family
    for env, name in (("GEN_FREQUENCY_PENALTY", "frequency_penalty"), ("GEN_PRESENCE_PENALTY", "presence_penalty")):
        if (value := os.getenv(env)) is not None:
            overrides[name] = float(value)
    if cap := os.getenv("GEN_MAX_TOKENS_CAP"):
        overrides["max_tokens_cap"] = int(cap)
    if effort := os.getenv("GEN_EFFORT_CAP"):
        overrides["effort_cap"] = effort
    if concurrency := os.getenv("GEN_MAX_CONCURRENT_REQUESTS"):
        overrides["max_concurrent_agent_runs"] = int(concurrency)
    if retries := os.getenv("GEN_CONNECTION_MAX_RETRIES"):
        overrides["connection_max_retries"] = int(retries)
    # Seconds: total cap per request (raised to max_tokens / 15) and longest silence between streamed chunks
    for env, name in (("GEN_REQUEST_TIMEOUT", "request_timeout"), ("GEN_IDLE_TIMEOUT", "idle_timeout")):
        if (value := os.getenv(env)) is not None:
            overrides[name] = float(value)
    return overrides


_FENCED_CODE = re.compile(r"^```([\w-]*)[ \t]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)

load_dotenv()
set_tracing_disabled(True)
litellm.drop_params = True

ConfigT = TypeVar("ConfigT", bound="GenConfig")
EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")
_LOGGING_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
_RUN_SECTIONS = frozenset({
    "shared", "library", "runner",
    "scen_gen", "eco_gen", "env_gen", "query_gen", "grade_gen",
})
_LIBRARY_FIELDS = frozenset({
    "environment_config_path", "ecosystem_config_path",
    "tool_folder", "sketch_folder", "research_folder",
    "judge_folder", "temp_folder", "rejected_folder", "interface_folder",
})
_INTERNAL_ONLY_FIELDS = frozenset({
    "expected_name", "expected_initial_time",
})
_SECTION_RUNNER_FIELDS = {
    "env_gen": frozenset({"num_envs", "concurrency"}),
    "eco_gen": frozenset({"count"}),
}
_SECTION_BY_CONFIG = {
    "GenConfig": None,
    "ScenGenConfig": "scen_gen",
    "EcoGenConfig": "eco_gen",
    "EnvGenConfig": "env_gen",
    "QueryGenConfig": "query_gen",
    "GradeGenConfig": "grade_gen",
}


_BLOCKED_PLACEHOLDER = "specific unsupported requirement"  # The prompt's example reason, never a real one


def _final_blocked_reason(final_output, parsed: dict) -> str:
    """The reason of a <blocked> that ends the reply, else ''; a quoted instruction or a later <summary> is no block."""
    text = str(final_output or "")
    if "blocked" not in parsed or text.rfind("<blocked>") < text.rfind("<summary>"):
        return ""
    reason = parsed["blocked"]
    reason = str(reason[-1] if isinstance(reason, list) and reason else reason).strip()
    return "" if reason.lower() == _BLOCKED_PLACEHOLDER else reason or "no reason given"


class WorldBlocked(Exception):
    """A world-authoring agent replied <blocked>: the tools cannot make the requested facts true."""


class WorldAuthoringExhausted(RuntimeError):
    """Operational budget exhaustion, not evidence that a world is impossible."""


# Configure logging from environment
LOGGING_LEVEL = os.getenv("LOGGING_LEVEL", "INFO").upper()
logging.getLogger("LiteLLM").setLevel(logging.WARNING)
logging.basicConfig(
    level=getattr(logging, LOGGING_LEVEL, logging.INFO),
    format="%(asctime)s | %(levelname)s | %(batch)s%(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
# The batch a console line belongs to; run_gen sets it in each batch's task
LOG_BATCH: contextvars.ContextVar[str] = contextvars.ContextVar("log_batch", default="")
# time.monotonic() after which a batch starts no new phase or task evolution; run_gen sets it per batch
BATCH_SOFT_DEADLINE: contextvars.ContextVar[Optional[float]] = contextvars.ContextVar("batch_soft_deadline", default=None)


def past_soft_deadline() -> bool:
    deadline = BATCH_SOFT_DEADLINE.get()
    return deadline is not None and time.monotonic() > deadline


class _BatchFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        batch = LOG_BATCH.get()
        record.batch = f"{batch} | " if batch else ""
        return True


for _handler in logging.getLogger().handlers:
    _handler.addFilter(_BatchFilter())


class GenLogger:
    def __init__(self, log_folder: str | Path, stage: str = "", prices: Optional[dict] = None):
        self.log_folder = Path(log_folder)
        self.stage = stage or self.log_folder.name
        self.prices = telemetry.parse_prices(prices or {})
        # Lifecycle id -> its task's `logs/` folder; shared by the stages of one pipeline
        self.task_logs: Dict[str, Path] = {}
        self.logs: Dict[str, Dict[str, list]] = {}
        self._usage_pending: Dict[Tuple[str, str], dict] = {}
        self._log_pending: Dict[Tuple[str, str], dict] = {}
        # Reconciliation: what the provider billed (per model) vs what runs kept
        self._models: list = []
        self._logged_totals: Dict[str, dict] = {}
        self._discarded_reported: Dict[str, dict] = {}
        self._aborted_reported = 0
        self._runs_in_flight = 0

        # Logger for terminal output
        self.logger = logging.getLogger(__name__)

    def track_model(self, model) -> None:
        """Follow a model's billed usage so discarded responses can be reconciled."""
        self._models.append(model)

    @contextmanager
    def run_in_flight(self):
        """Mark a run as executing: its tokens are billed before they are logged."""
        self._runs_in_flight += 1
        try:
            yield
        finally:
            self._runs_in_flight -= 1

    @staticmethod
    def _empty_totals() -> dict:
        return {
            "requests": 0, "prompt_tokens": 0, "cache_hit_tokens": 0,
            "completion_tokens": 0, "reasoning_tokens": 0,
        }

    def _record_logged(self, usage: dict) -> None:
        """Accumulate one kept run's usage against its model."""
        totals = self._logged_totals.setdefault(usage["model"], self._empty_totals())
        for key in ("requests", "prompt_tokens", "completion_tokens", "reasoning_tokens"):
            totals[key] += usage[key]
        totals["cache_hit_tokens"] += usage["cache_hit_tokens"] or 0

    def _discarded_delta(self) -> Dict[str, dict]:
        """Per-model tokens billed but kept by no run, since the last call.

        Billed minus logged: covers degenerate resamples, runs aborted by a turn
        limit, and the completed turns of a run that later hit a connection error.
        Empty while any run is executing, since its spend is not yet logged.
        """
        if self._runs_in_flight:
            # A run bills its turns before it logs them; reporting the gap now would
            # count them as discarded and then again as logged. A later dump takes it.
            return {}

        billed: Dict[str, dict] = {}
        for model in self._models:
            totals = billed.setdefault(model.model, self._empty_totals())
            for key, value in model.billed.items():
                totals[key] += value

        delta = {}
        for name, totals in billed.items():
            logged = self._logged_totals.get(name, self._empty_totals())
            reported = self._discarded_reported.setdefault(name, self._empty_totals())
            # Floored: an untracked logged model must never make spend go negative
            step = {k: max(0, totals[k] - logged[k] - reported[k]) for k in totals}
            if step["requests"]:
                for key, value in step.items():
                    reported[key] += value
                delta[name] = step
        return delta

    def _cost(self, model: str, prompt_tokens: int, cache_hit_tokens: Optional[int],
              completion_tokens: int) -> Tuple[Optional[float], Optional[str]]:
        price = self.prices.get(model)
        return (telemetry.cost(price, prompt_tokens, cache_hit_tokens, completion_tokens),
                price["currency"] if price else None)

    def record_telemetry(self, id: str, row: dict) -> None:
        """Keep one telemetry row in its own bucket; a failed run is snapshotted now, since no log() follows it."""
        if row.get("kind") == "agent_run":
            row = {**row, "requests": [telemetry.priced(request, self.prices) for request in row["requests"]]}
        self.add_log(id, telemetry.BUCKET, row)
        if row.get("kind") == "agent_run" and row["outcome"] != "ok":
            self.save_progress(id)

    def record_retry(self, id: str, agent: str, category: str) -> None:
        self.record_telemetry(id, telemetry.retry_row(self.stage, agent, category))

    def aborted_requests(self) -> int:
        """Requests killed by the wall-clock guard, whose usage never came back."""
        return sum(model.aborted_requests for model in self._models)

    def add_log(self, id: str, sub_id: str, log: dict) -> None:
        if id not in self.logs:
            self.logs[id] = {}

        if sub_id not in self.logs[id]:
            self.logs[id][sub_id] = []

        self.logs[id][sub_id].append(log)

    def save_progress(self, id: str) -> None:
        """Snapshot completed agent results without consuming logs or settling usage."""
        if id not in self.logs:
            return
        path = self.folder(id) / "in_progress" / f"{id}.json"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # Replace a complete snapshot so readers never see half-written JSON.
            pending = path.with_suffix(".tmp")
            pending.write_text(json.dumps(self.logs[id], ensure_ascii=True, indent=2), encoding="utf-8")
            pending.replace(path)
        except OSError as exc:
            self.logger.warning("Could not save progress log %s: %s", path, exc)

    async def dump_log(self, id: str, name: str):
        if id not in self.logs:
            return

        self._log_discarded(id)
        # Detach before the await. Concurrent work for the same id starts a new
        # pending bucket instead of being deleted when this write completes.
        payload = self.logs.pop(id)
        folder = self.folder(id)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            async with aiofiles.open(folder / name, 'w', encoding='utf-8') as f:
                await f.write(json.dumps(payload, ensure_ascii=True, indent=2))
        except BaseException:
            queued = self.logs.setdefault(id, {})
            for sub_id, entries in payload.items():
                queued.setdefault(sub_id, [])[:0] = entries
            raise
        if id not in self.logs:
            # A Plan snapshot taken before the task folder existed sits in log_folder
            for stale in {folder, self.log_folder}:
                try:
                    (stale / "in_progress" / f"{id}.json").unlink(missing_ok=True)
                except OSError as exc:
                    self.logger.warning("Could not remove progress log for %s: %s", id, exc)

    def folder(self, id: str) -> Path:
        """A lifecycle's logs live in its task (`logs/<stage>`); other runs use log_folder."""
        return self.task_logs[id] / self.stage if id in self.task_logs else self.log_folder

    def _log_discarded(self, id: str) -> None:
        """Attach the unkept spend since the last dump to this run's log.

        Runs are dumped one id at a time while several execute concurrently, so the
        delta lands on whichever run dumps next; only the per-batch total is exact.
        """
        for model, step in self._discarded_delta().items():
            cost, currency = self._cost(model, step["prompt_tokens"], step["cache_hit_tokens"], step["completion_tokens"])
            usage = {
                "model": model,
                **step,
                "cache_miss_tokens": step["prompt_tokens"] - step["cache_hit_tokens"],
                "total_tokens": step["prompt_tokens"] + step["completion_tokens"],
                "cost": cost,
                "currency": currency,
                # Its requests are rows of the _telemetry ledger; reports must not add this summary again
                "telemetry_schema": telemetry.SCHEMA,
            }
            self.add_log(id, "_discarded", {
                "agent": "Discarded",
                "system": "",
                "input": "Responses the provider billed that no run kept: degenerate resamples, "
                         "runs aborted by a turn limit, and turns of runs that hit a connection error.",
                "messages": [],
                "output": "",
                "usage": usage,
            })
            self._print_usage("Discarded", usage)

        aborted = self.aborted_requests() - self._aborted_reported
        if aborted:
            self._aborted_reported += aborted
            self.logger.warning(
                "⏱️ %d request(s) timed out before returning usage; their tokens are billed but unmeasurable.",
                aborted,
            )

    def _usage_summary(self, output: RunResult, agent: Agent) -> dict:
        """Compute the per-run usage summary without terminal output."""
        usage = output.context_wrapper.usage
        model = output.last_agent.model.model
        reasoning_tokens = usage.output_tokens_details.reasoning_tokens if usage.output_tokens_details else 0

        cache_hit_tokens = getattr(usage.input_tokens_details, "cached_tokens", None)
        cache_miss_tokens = usage.input_tokens - cache_hit_tokens if cache_hit_tokens is not None else None
        cost, currency = self._cost(model, usage.input_tokens, cache_hit_tokens, usage.output_tokens)
        return {
            "model": model,
            "requests": usage.requests,
            "prompt_tokens": usage.input_tokens,
            "cache_hit_tokens": cache_hit_tokens,
            "cache_miss_tokens": cache_miss_tokens,
            "completion_tokens": usage.output_tokens,
            "reasoning_tokens": reasoning_tokens,
            "total_tokens": usage.total_tokens,
            "cost": cost,
            "currency": currency,
            "telemetry_schema": telemetry.SCHEMA,
        }

    def _print_usage(self, agent_name: str, usage: dict) -> None:
        """Print one token-usage summary line."""
        cache_hit_tokens = usage["cache_hit_tokens"]
        prompt_tokens = usage["prompt_tokens"]
        cache_hit_rate = (
            round(cache_hit_tokens / prompt_tokens, 4)
            if cache_hit_tokens is not None and prompt_tokens else None
        )
        cache_hit_rate = "N/A" if cache_hit_rate is None else f"{cache_hit_rate * 100:.0f}%"
        cost, currency = self._cost(usage["model"], prompt_tokens, cache_hit_tokens, usage["completion_tokens"])
        self.logger.info(
            "🤖 %s | Model: %s | Steps: %d | Prompt: %d (Cache Hit Rate %s) | Completion: %d | Reasoning: %d | Cost: %s",
            agent_name, usage["model"], usage["requests"], prompt_tokens, cache_hit_rate,
            usage["completion_tokens"], usage["reasoning_tokens"],
            "N/A" if cost is None else f"{cost:.4f} {currency}",
        )

    def reset_run(self, id: str, sub_id: str, agent: Agent) -> None:
        """Start a fresh aggregated run for (id, sub_id); drops any stale accumulation."""
        self._log_pending.pop((id, sub_id), None)
        self._usage_pending[(id, sub_id)] = {
            "agent": agent.name,
            "model": "",
            "requests": 0,
            "prompt_tokens": 0,
            "cache_hit_tokens": None,
            "cache_miss_tokens": None,
            "completion_tokens": 0,
            "reasoning_tokens": 0,
            "total_tokens": 0,
        }

    async def log_token_usage(
        self, output: RunResult, agent: Agent, *, pending_key: Optional[Tuple[str, str]] = None, run: str = "",
    ) -> dict:
        """Record a token-usage summary for the terminal and structured log; `run` labels concurrent runs."""
        usage_summary = self._usage_summary(output, agent)
        self._record_logged(usage_summary)
        if pending_key is None:
            self._print_usage(f"{agent.name} [{run[:8]}]" if run else agent.name, usage_summary)
            return usage_summary

        pending = self._usage_pending.setdefault(
            pending_key,
            {"agent": agent.name, "model": "", "requests": 0, "prompt_tokens": 0,
             "cache_hit_tokens": None, "cache_miss_tokens": None, "completion_tokens": 0,
             "reasoning_tokens": 0, "total_tokens": 0},
        )
        pending["agent"] = agent.name
        pending["model"] = usage_summary["model"]
        for key in ("requests", "prompt_tokens", "completion_tokens", "reasoning_tokens", "total_tokens"):
            pending[key] += usage_summary[key]
        if usage_summary["cache_hit_tokens"] is not None:
            pending["cache_hit_tokens"] = (pending["cache_hit_tokens"] or 0) + usage_summary["cache_hit_tokens"]
        if usage_summary["cache_miss_tokens"] is not None:
            pending["cache_miss_tokens"] = (pending["cache_miss_tokens"] or 0) + usage_summary["cache_miss_tokens"]
        return usage_summary

    def flush_run(self, id: str, sub_id: str) -> None:
        """Finalize an aggregated run: seal its merged log entry and print one usage line."""
        self._log_pending.pop((id, sub_id), None)
        pending = self._usage_pending.pop((id, sub_id), None)
        if pending is None or not pending["requests"]:
            return
        self._print_usage(f"{pending['agent']} [{id[:8]}]", pending)

    def merge_log(self, id: str, sub_id: str, content: dict) -> None:
        """Merge one step into the run's single log entry (system prompt stored once)."""
        entry = self._log_pending.get((id, sub_id))
        if entry is None:
            self._log_pending[(id, sub_id)] = content
            self.add_log(id, sub_id, content)
            return
        entry["messages"].append({"user": content["input"]})
        entry["messages"].extend(content["messages"])
        entry["output"] = content["output"]
        entry["history"] = content["history"]
        usage, step_usage = entry["usage"], content["usage"]
        usage["model"] = step_usage["model"]
        for key in ("requests", "prompt_tokens", "completion_tokens", "reasoning_tokens", "total_tokens"):
            usage[key] += step_usage[key]
        for key in ("cache_hit_tokens", "cache_miss_tokens", "cost"):
            if step_usage[key] is not None:
                usage[key] = (usage[key] or 0) + step_usage[key]


@dataclass
class GenConfig:
    """Shared defaults; children declare only their own generation controls."""

    # Model configuration
    agent_names: ClassVar[tuple[str, ...]] = ()
    extra_body: dict = field(default_factory=dict)
    model: str = "deepseek" # Provider alias; agent_settings.<agent>.model overrides it
    temperature: float = 1.0
    top_p: float = 1.0
    presence_penalty: float = 0.0
    frequency_penalty: float = 0.0
    max_tokens: int = 131072
    max_tokens_cap: Optional[int] = None  # Completion ceiling, including per-agent overrides
    effort_cap: Optional[str] = None  # Serving limit: higher configured efforts run at this one
    request_timeout: float = 900.0  # Pre-header deadline; total response cap is raised to max_tokens / 15
    idle_timeout: float = 300.0  # Longest silence between streamed chunks
    connection_retry_delay: float = 10.0
    connection_max_retries: int = 5
    max_concurrent_agent_runs: int = 4 # Concurrent Runner.run calls per Gen; QueryGen shares its gate with GradeGen
    max_sdk_turns: int = 15 # Internal SDK turns per Runner.run, not the host's interaction-step budget
    reasoning_effort: str = "high" # Default for agents absent from agent_settings; "none" disables thinking
    # Per agent: model, effort, max_tokens; omitted keys inherit the defaults above
    agent_settings: Dict[str, Dict[str, object]] = field(default_factory=dict)

    # Output-contract retries per agent stage (see utils.decorator.retry)
    output_max_retries: int = 3

    # Exact transport model id -> {currency, input, output, cached_input?} per million tokens.
    # Empty by default: telemetry leaves an unconfigured model's cost unknown, never zero.
    prices: Dict[str, Dict[str, object]] = field(default_factory=dict)

    # Log configuration
    log_folder: str = "log"
    logging_level: str = "INFO"
    environment_config_path: str = "configs/environment_config.json"

    # Tool configuration
    model_family: str = "Qwen3"

    def __post_init__(self):
        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError("model must be a non-empty provider alias.")
        if self.reasoning_effort not in EFFORTS:
            raise ValueError(f"reasoning_effort must be one of {EFFORTS}")
        if self.effort_cap is not None and self.effort_cap not in EFFORTS:
            raise ValueError(f"effort_cap must be one of {EFFORTS}")
        if not isinstance(self.logging_level, str) or self.logging_level.upper() not in _LOGGING_LEVELS:
            raise ValueError(f"logging_level must be one of {_LOGGING_LEVELS}")
        self.logging_level = self.logging_level.upper()
        for name in ("output_max_retries", "connection_max_retries"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a non-negative integer.")
        for name in ("max_tokens", "max_sdk_turns", "max_concurrent_agent_runs"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer.")
        if self.max_tokens_cap is not None and (type(self.max_tokens_cap) is not int or self.max_tokens_cap < 1):
            raise ValueError("max_tokens_cap must be a positive integer or null.")
        if not isinstance(self.agent_settings, dict):
            raise ValueError("agent_settings must be a mapping.")
        self.prices = telemetry.parse_prices(self.prices)
        for name, setting in self.agent_settings.items():
            if self.agent_names and name not in self.agent_names:
                raise ValueError(f"Unknown agent_settings agent {name!r}; expected one of {self.agent_names}.")
            if not isinstance(setting, dict) or set(setting) - {"model", "effort", "max_tokens"}:
                raise ValueError(f"agent_settings.{name} accepts only model, effort and max_tokens.")
            if "model" in setting and (not isinstance(setting["model"], str) or not setting["model"].strip()):
                raise ValueError(f"agent_settings.{name}.model must be a non-empty provider alias.")
            if "effort" in setting and setting["effort"] not in EFFORTS:
                raise ValueError(f"agent_settings.{name}.effort must be one of {EFFORTS}")
            if "max_tokens" in setting and (type(setting["max_tokens"]) is not int or setting["max_tokens"] < 1):
                raise ValueError(f"agent_settings.{name}.max_tokens must be a positive integer.")
        self.log_folder = Path(self.log_folder)
        self.environment_config_path = Path(self.environment_config_path)

    def model_alias(self, agent: str) -> str:
        """Resolve an agent's provider alias from its override or the shared default."""
        return self.agent_settings.get(agent, {}).get("model", self.model)


@dataclass
class RunnerConfig:
    """Batch runner settings configured under the `runner` section of gen.yaml."""

    num_batches: int = 1
    concurrency: int = 3
    save_folder: Path | str = "tasks"
    ecosystem_probability: float = 0.15
    batch_timeout: Optional[float | str] = None
    batch_soft_timeout: Optional[float] = None
    health_url: Optional[str] = None

    def __post_init__(self):
        for name in ("num_batches", "concurrency"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer.")
        if (isinstance(self.ecosystem_probability, bool)
                or not isinstance(self.ecosystem_probability, (int, float))
                or not math.isfinite(self.ecosystem_probability)
                or not 0.0 <= float(self.ecosystem_probability) <= 1.0):
            raise ValueError("ecosystem_probability must be between 0 and 1.")
        self.ecosystem_probability = float(self.ecosystem_probability)
        if self.batch_timeout is not None:
            if isinstance(self.batch_timeout, str) and self.batch_timeout.lower() == "auto":
                self.batch_timeout = "auto"
            elif (isinstance(self.batch_timeout, bool)
                  or not isinstance(self.batch_timeout, (int, float))
                  or not math.isfinite(self.batch_timeout)
                  or self.batch_timeout < 0):
                raise ValueError("batch_timeout must be 'auto', finite and nonnegative, or null.")
            else:
                self.batch_timeout = float(self.batch_timeout)
        if self.batch_soft_timeout is not None:
            if (isinstance(self.batch_soft_timeout, bool)
                    or not isinstance(self.batch_soft_timeout, (int, float))
                    or not math.isfinite(self.batch_soft_timeout)
                    or self.batch_soft_timeout < 0):
                raise ValueError("batch_soft_timeout must be finite and nonnegative or null.")
            self.batch_soft_timeout = float(self.batch_soft_timeout)
        if self.health_url is not None and (not isinstance(self.health_url, str) or not self.health_url.strip()):
            raise ValueError("health_url must be a non-empty string or null.")
        self.save_folder = Path(self.save_folder)


def apply_logging_level(level: str) -> None:
    """Apply the configured logging level to the root logger."""
    logging.getLogger().setLevel(getattr(logging, level.upper(), logging.INFO))


class GenContextManager:
    """Manage agent sessions and prompt queues, keyed by f"{id}:{sub_id}"."""

    def __init__(self):
        self.prompts: Dict[str, list] = {}
        self.prompt_contracts: Dict[str, str] = {}
        self.sessions: Dict[str, SQLiteSession] = {}
        self.session_steps: Dict[str, int] = {}

    @staticmethod
    def _key(id: str, sub_id: str) -> str:
        return f"{id}:{sub_id}"

    def set_prompt(self, id: str, sub_id: str, new_prompt: str):
        """Deposit the pending prompt for a session (the mailbox holds at most one)."""
        self.prompts[self._key(id, sub_id)] = [new_prompt]

    def get_prompt(self, id: str, sub_id: str) -> Optional[str]:
        """Pop and return the latest pending prompt, or None."""
        try:
            return self.prompts[self._key(id, sub_id)].pop()
        except (KeyError, IndexError):
            return None

    def remember_prompt_contract(self, id: str, sub_id: str, prompt: str) -> None:
        """Keep the initial full stage prompt while its one-shot mailbox is consumed."""
        self.prompt_contracts.setdefault(self._key(id, sub_id), prompt)

    def get_prompt_contract(self, id: str, sub_id: str) -> Optional[str]:
        """Return the full prompt retained for the active retry scope."""
        return self.prompt_contracts.get(self._key(id, sub_id))

    def clear_prompt_contract(self, id: str, sub_id: str) -> None:
        """Discard a completed stage's retry contract."""
        self.prompt_contracts.pop(self._key(id, sub_id), None)

    def get_session(self, id: str, sub_id: str) -> SQLiteSession:
        """Get or create a session."""
        key = self._key(id, sub_id)
        if key not in self.sessions:
            self.sessions[key] = SQLiteSession(session_id=key)
        return self.sessions[key]

    def reset_session(self, id: str, sub_id: str) -> None:
        """Replace one session while retaining its retry mailbox and contract."""
        key = self._key(id, sub_id)
        session = self.sessions.pop(key, None)
        if session is not None:
            session.close()
        self.session_steps.pop(key, None)

    def get_session_steps(self, id: str, sub_id: str) -> Dict[str, int]:
        """Return a session's steps and turns."""
        return dict(self.session_steps.get(self._key(id, sub_id), {"steps": 0, "turns": 0}))

    def add_session_steps(self, id: str, sub_id: str, requests: int) -> None:
        """Record a session step and turn."""
        key = self._key(id, sub_id)
        entry = self.session_steps.setdefault(key, {"steps": 0, "turns": 0})
        entry["steps"] += requests
        entry["turns"] += 1

    def close_session(self, id: str, sub_id: Optional[str] = None):
        """Close one session (with sub_id) or every session under id (without sub_id)."""
        if sub_id is not None:
            targets = {self._key(id, sub_id)}
        else:
            prefix = f"{id}:"
            targets = {
                k for k in (
                    *self.sessions,
                    *self.prompts,
                    *self.prompt_contracts,
                    *self.session_steps,
                )
                if k == id or k.startswith(prefix)
            }

        for key in targets:
            session = self.sessions.pop(key, None)
            if session is not None:
                session.close()
            self.prompts.pop(key, None)
            self.prompt_contracts.pop(key, None)
            self.session_steps.pop(key, None)


class Gen(ABC):
    """Base generation class."""

    def __init__(self, config: GenConfig):
        self.config = config
        self.context_manager = GenContextManager()
        self._request_gate = asyncio.Semaphore(config.max_concurrent_agent_runs)
        self.logger = GenLogger(
            log_folder = self.config.log_folder,
            stage = type(self).__name__,
            prices = self.config.prices,
        )
        self.template = get_template(self.config.model_family)

        self.load_models()
        self.load_agents()

    def _load_model(self, model_name: str, replay_reasoning: bool = True) -> LitellmModel | DegenGuardResponsesModel:
        """Load the configured transport; LiteLLM can omit prior reasoning on replay."""
        if model_name in PROVIDER_MAPPING:
            MODEL_KEY, API_KEY, URL_KEY = PROVIDER_MAPPING[model_name]
            model = os.environ.get(MODEL_KEY)
            api_key = os.environ.get(API_KEY)
            base_url = os.environ.get(URL_KEY)
            if model_name == "deepseek-hpc4":
                missing = [name for name in (MODEL_KEY, API_KEY, URL_KEY) if not os.environ.get(name)]
                if missing:
                    raise ValueError(f"{model_name} requires {', '.join(missing)}")
        else:
            model = os.environ.get("BASE_MODEL")
            api_key = os.environ.get("BASE_API")
            base_url = os.environ.get("BASE_URL")

        if getattr(getattr(self, "template", None), "responses_api", False):
            if not model:
                raise ValueError("Responses transport requires a configured model identifier")
            loaded = DegenGuardResponsesModel(
                model=model.removeprefix("openai/"),
                openai_client=AsyncOpenAI(api_key=api_key, base_url=base_url, max_retries=0),
            )
        else:
            # Custom OpenAI aliases may be unknown to LiteLLM's model-name inference.
            if model_name in ("openai", "deepseek-hpc4") and model and "/" not in model:
                model = f"openai/{model}"
            loaded = DegenGuardLitellmModel(
                model = model,
                api_key = api_key,
                base_url = base_url,
                # Native interleaved tool turns retain the reasoning attached to their calls.
                should_replay_reasoning_content = None if replay_reasoning or self.template.native_tool_calls
                else (lambda ctx: False),
            )
            loaded.hpc4_sse = model_name == "deepseek-hpc4"
        loaded.idle_timeout = self.config.idle_timeout
        loaded.request_timeout = self.config.request_timeout
        self.logger.track_model(loaded)
        return loaded

    def agent_model_settings(self, name: str) -> ModelSettings:
        """Settings for one agent from config.agent_settings, falling back to the defaults."""
        setting = self.config.agent_settings.get(name, {})
        max_tokens = setting.get("max_tokens", self.config.max_tokens)
        if cap := PROVIDER_MAX_TOKENS.get(self.config.model_alias(name)):
            max_tokens = min(max_tokens, cap)
        return self._load_model_setting(effort=setting.get("effort"), max_tokens=max_tokens, provider=self.config.model_alias(name))

    def _load_model_setting(self, effort: Optional[str] = None, max_tokens: Optional[int] = None, provider=None) -> ModelSettings:
        """Build settings for the selected transport and reasoning effort ("none" disables thinking)."""
        effort = effort or self.config.reasoning_effort
        if effort not in EFFORTS:
            raise ValueError(f"Unsupported reasoning effort: {effort}")
        if self.config.effort_cap and EFFORTS.index(effort) > EFFORTS.index(self.config.effort_cap):
            effort = self.config.effort_cap
        from src.utils.mapping import PROVIDER_PROFILES, ProviderProfile, deep_merge_extra_body
        profile = PROVIDER_PROFILES.get(provider or getattr(self.config, "model", None), ProviderProfile())
        if profile.supported_efforts and effort not in profile.supported_efforts:
            cap_idx = EFFORTS.index(self.config.effort_cap) if self.config.effort_cap else len(EFFORTS) - 1
            candidates = [e for e in profile.supported_efforts if e in EFFORTS and EFFORTS.index(e) <= cap_idx]
            if not candidates:
                candidates = [e for e in profile.supported_efforts if e in EFFORTS]
            req_idx = EFFORTS.index(effort)
            if effort == "none" and "none" in candidates:
                effort = "none"
            else:
                higher = [e for e in candidates if EFFORTS.index(e) >= req_idx]
                lower = [e for e in candidates if EFFORTS.index(e) <= req_idx]
                if self.config.effort_cap and EFFORTS.index(self.config.effort_cap) < EFFORTS.index("high"):
                    effort = lower[-1] if lower else candidates[0]
                else:
                    effort = higher[0] if higher else (lower[-1] if lower else candidates[-1])
        max_tokens = self.config.max_tokens if max_tokens is None else max_tokens
        if self.config.max_tokens_cap:
            max_tokens = min(max_tokens, self.config.max_tokens_cap)
        thinking = effort != "none"
        extra_body = {"enable_thinking": thinking, "thinking": {"type": "enabled" if thinking else "disabled"}}
        if thinking:
            extra_body["reasoning_effort"] = effort
        extra_body = deep_merge_extra_body(extra_body, profile.extra_body)
        if not thinking:
            extra_body = deep_merge_extra_body(extra_body, profile.non_thinking_extra_body)
        extra_body = deep_merge_extra_body(extra_body, getattr(self.config, "extra_body", None) or {})
        if not thinking and (extra_body.get('enable_thinking') is True
                             or extra_body.get('chat_template_kwargs', {}).get('thinking') is True
                             or extra_body.get('thinking') is True
                             or isinstance(extra_body.get('thinking'), dict) and extra_body['thinking'].get('type') == 'enabled'):
            raise ValueError('Thinking override conflicts with effort=none')
        if getattr(getattr(self, "template", None), "responses_api", False):
            body = deep_merge_extra_body(profile.extra_body, profile.non_thinking_extra_body if not thinking else {})
            body = deep_merge_extra_body(body, self.config.extra_body)
            return ModelSettings(
                reasoning=Reasoning(effort=effort), parallel_tool_calls=False,
                max_tokens=max_tokens, extra_body=body or None,
                store=False, response_include=["reasoning.encrypted_content"],
                extra_args={"timeout": self.config.request_timeout},
            )
        return ModelSettings(
            temperature = self.config.temperature,
            top_p = self.config.top_p,
            presence_penalty = self.config.presence_penalty,
            frequency_penalty = self.config.frequency_penalty,
            max_tokens = max_tokens,
            extra_body = extra_body,
            # These requests carry plain JSON; make encoding explicit for gateway decoders.
            extra_headers = {"Content-Encoding": "identity", "Accept-Encoding": "identity"},
            # Transport retries off: _run_agent_attempts is the only retry layer. The SDK lifts reasoning_effort
            # to a top-level arg that drop_params strips for openai/* models; sglang only enables thinking from it
            extra_args = {
                "timeout": self.config.request_timeout, "num_retries": 0, "max_retries": 0,
                "allowed_openai_params": ["reasoning_effort"],
                # Keep the selected Chat Completions transport; GPT families use Responses explicitly.
                "_skip_responses_api_bridge": True,
            },
        )

    @abstractmethod
    def load_models(self):
        """Load pipeline-specific models through the litellm entrypoint."""
        raise NotImplementedError

    @staticmethod
    def _load_yaml_mapping(path: Path, description: str) -> dict:
        values = yaml.safe_load(path.read_text(encoding="utf-8"))
        if values is None:
            return {}
        if not isinstance(values, dict):
            raise ValueError(f"{path} must define a YAML mapping of {description}")
        return values

    @staticmethod
    def load_config(config_cls: Type[ConfigT], path: str | Path, **overrides) -> ConfigT:
        """Load either a unified gen.yaml or a standalone stage YAML.

        Unified gen.yaml order: dataclass defaults < shared < library < component section < serving env < keywords.
        Standalone stage YAML order: dataclass defaults < sibling gen.yaml < stage YAML < serving env < keywords.
        Agent overrides merge per field, so changing effort keeps that agent's model and token limit.
        """
        path = Path(path)
        config_fields = fields(config_cls)
        config_field_names = {f.name for f in config_fields}
        payload = {"agent_settings": {}}
        raw = Gen._load_yaml_mapping(path, f"{config_cls.__name__} fields")
        layers = []

        if set(raw) & _RUN_SECTIONS:
            unknown_sections = sorted(set(raw) - _RUN_SECTIONS)
            if unknown_sections:
                raise ValueError(f"{path} sets unknown gen.yaml sections: {unknown_sections}")
            sections = {}
            for name, content in raw.items():
                if content is None:
                    content = {}
                if not isinstance(content, dict):
                    raise ValueError(f"{path} section {name!r} must be a YAML mapping")
                sections[name] = content

            shared = dict(sections.get("shared", {}))
            if "agent_settings" in shared:
                raise ValueError(f"{path}: agent_settings belongs in the component section, not shared")
            forbidden_shared = sorted(set(shared) & _INTERNAL_ONLY_FIELDS)
            if forbidden_shared:
                raise ValueError(f"{path} sets internal-only fields in shared: {forbidden_shared}")
            unknown_shared = sorted(set(shared) - {f.name for f in fields(GenConfig)})
            if unknown_shared:
                raise ValueError(f"{path} sets unknown GenConfig fields in shared: {unknown_shared}")
            if shared:
                layers.append(shared)

            library = dict(sections.get("library", {}))
            unknown_lib = sorted(set(library) - _LIBRARY_FIELDS)
            if unknown_lib:
                raise ValueError(f"{path} sets unknown library fields: {unknown_lib}")
            lib_layer = {k: v for k, v in library.items() if k in config_field_names}
            if lib_layer:
                layers.append(lib_layer)

            section_name = _SECTION_BY_CONFIG.get(config_cls.__name__)
            if section_name is not None:
                component = dict(sections.get(section_name, {}))
                forbidden = sorted(set(component) & _INTERNAL_ONLY_FIELDS)
                if forbidden:
                    raise ValueError(f"{path} section {section_name!r} sets internal-only fields: {forbidden}")
                for key in _SECTION_RUNNER_FIELDS.get(section_name, ()):
                    component.pop(key, None)
                unknown_comp = sorted(set(component) - config_field_names)
                if unknown_comp:
                    raise ValueError(f"{path} section {section_name!r} sets unknown {config_cls.__name__} fields: {unknown_comp}")
                if (config_cls.__name__ == "EcoGenConfig"
                        and "env_gen_config_path" not in component
                        and "env_gen_config_path" not in overrides):
                    layers.append({"env_gen_config_path": str(path)})
                if component:
                    layers.append(component)
            elif config_cls.__name__ == "EcoGenConfig" and "env_gen_config_path" not in overrides:
                layers.append({"env_gen_config_path": str(path)})
        else:
            common = path.with_name("gen.yaml")
            if common != path and common.is_file():
                common_raw = Gen._load_yaml_mapping(common, "GenConfig fields")
                if set(common_raw) & _RUN_SECTIONS:
                    unknown_sections = sorted(set(common_raw) - _RUN_SECTIONS)
                    if unknown_sections:
                        raise ValueError(f"{common} sets unknown gen.yaml sections: {unknown_sections}")
                    shared = dict(common_raw.get("shared") or {})
                    if not isinstance(shared, dict):
                        raise ValueError(f"{common} section 'shared' must be a YAML mapping")
                    if "agent_settings" in shared:
                        raise ValueError(f"{common}: agent_settings belongs in the component section, not shared")
                    forbidden_shared = sorted(set(shared) & _INTERNAL_ONLY_FIELDS)
                    if forbidden_shared:
                        raise ValueError(f"{common} sets internal-only fields in shared: {forbidden_shared}")
                    unknown_shared = sorted(set(shared) - {f.name for f in fields(GenConfig)})
                    if unknown_shared:
                        raise ValueError(f"{common} sets unknown GenConfig fields in shared: {unknown_shared}")
                    if shared:
                        layers.append(shared)
                    library = dict(common_raw.get("library") or {})
                    if not isinstance(library, dict):
                        raise ValueError(f"{common} section 'library' must be a YAML mapping")
                    unknown_lib = sorted(set(library) - _LIBRARY_FIELDS)
                    if unknown_lib:
                        raise ValueError(f"{common} sets unknown library fields: {unknown_lib}")
                    lib_layer = {k: v for k, v in library.items() if k in config_field_names}
                    if lib_layer:
                        layers.append(lib_layer)
                    sources = [(path, config_cls)]
                else:
                    sources = [(common, GenConfig), (path, config_cls)]
            else:
                sources = [(path, config_cls)]
            for source, schema in sources:
                values = raw if source == path else common_raw
                if source != path and "agent_settings" in values:
                    raise ValueError(f"{source}: agent_settings belongs in the stage config, not gen.yaml")
                forbidden = sorted(set(values) & _INTERNAL_ONLY_FIELDS)
                if forbidden:
                    raise ValueError(f"{source} sets internal-only fields: {forbidden}")
                unknown = sorted(set(values) - {f.name for f in fields(schema)})
                if unknown:
                    raise ValueError(f"{source} sets unknown {schema.__name__} fields: {unknown}")
                layers.append(values)

        layers.extend((runtime_overrides(), overrides))
        for values in layers:
            values = dict(values)
            if "agent_settings" in values:
                settings = values.pop("agent_settings")
                if not isinstance(settings, dict):
                    raise ValueError("agent_settings must be a mapping.")
                for name, setting in settings.items():
                    if not isinstance(setting, dict):
                        raise ValueError(f"agent_settings.{name} must be a mapping.")
                    payload["agent_settings"][name] = {**payload["agent_settings"].get(name, {}), **setting}
            payload.update(values)
        unknown = sorted(set(payload) - config_field_names)
        if unknown:
            raise ValueError(f"{path} sets unknown {config_cls.__name__} fields: {unknown}")
        return config_cls(**payload)

    @staticmethod
    def load_runner_config(path: str | Path, **overrides) -> RunnerConfig:
        """Load the `runner` section from a unified gen.yaml (or defaults for standalone YAML)."""
        path = Path(path)
        raw = Gen._load_yaml_mapping(path, "RunnerConfig fields") if path.is_file() else {}
        if set(raw) & _RUN_SECTIONS:
            unknown_sections = sorted(set(raw) - _RUN_SECTIONS)
            if unknown_sections:
                raise ValueError(f"{path} sets unknown gen.yaml sections: {unknown_sections}")
            section = raw.get("runner")
            if section is None:
                section = {}
            if not isinstance(section, dict):
                raise ValueError(f"{path} section 'runner' must be a YAML mapping")
            allowed = {f.name for f in fields(RunnerConfig)}
            unknown = sorted(set(section) - allowed)
            if unknown:
                raise ValueError(f"{path} section 'runner' sets unknown RunnerConfig fields: {unknown}")
            return RunnerConfig(**{**section, **overrides})
        return RunnerConfig(**overrides)

    @staticmethod
    def load_section_runner_options(path: str | Path, section: str) -> dict:
        """Load runner-only counts (`num_envs`, `concurrency`, `count`) for standalone stage scripts."""
        path = Path(path)
        defaults = {"env_gen": {"num_envs": 1, "concurrency": 2}, "eco_gen": {"count": 1}}[section]
        raw = Gen._load_yaml_mapping(path, f"{section} options") if path.is_file() else {}
        if not (set(raw) & _RUN_SECTIONS):
            return dict(defaults)
        content = raw.get(section)
        if content is None:
            content = {}
        if not isinstance(content, dict):
            raise ValueError(f"{path} section {section!r} must be a YAML mapping")
        result = {key: content.get(key, default) for key, default in defaults.items()}
        for key, value in result.items():
            if type(value) is not int or value < 1:
                raise ValueError(f"{section}.{key} must be a positive integer.")
        return result

    def _replace_config(self, **overrides) -> GenConfig:
        """Apply per-run config overrides; an unknown key raises TypeError. Agents are not rebuilt."""
        if overrides:
            self.config = replace(self.config, **overrides)
        return self.config

    @abstractmethod
    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        raise NotImplementedError

    @abstractmethod
    def gen(self):
        """Main generation pipeline."""
        raise NotImplementedError

    async def _run_agent(self, agent: Agent, *, tool_schemas=None, call_tool=None, shown_result=None, **kwargs) -> RunResult:
        """Runner.run with retries on connection errors; a session run resumes from its persisted turns instead of resending the input."""
        if getattr(getattr(self, "template", None), "native_tool_calls", False):
            kwargs["run_config"] = replace(
                kwargs.get("run_config") or RunConfig(), tool_not_found_behavior="return_error_to_model",
            )
            if tool_schemas is not None:
                agent = agent.clone(
                    tools=self.template.build_tools(tool_schemas, call_tool),
                    tool_use_behavior=self.template.pause_after_tools,
                )
        session = kwargs.get("session")
        baseline = len(await session.get_items()) if session else None
        log_id = getattr(kwargs.get("context"), "id", None) or "unattributed"
        record = getattr(self.logger, "record_telemetry", lambda *_: None)
        stage = getattr(self.logger, "stage", type(self).__name__)
        with self.logger.run_in_flight(), telemetry.agent_run(stage, agent.name, lambda row: record(log_id, row)):
            output = await self._run_agent_attempts(agent, baseline, **kwargs)
        if session and shown_result and getattr(self.template, "native_tool_calls", False):
            # Runner already persisted the raw results. Cap only the model's session copy;
            # RunResult and the replay/audit trajectory keep the full tool output.
            call_ids = {item.raw_item["call_id"] for item in output.new_items
                        if isinstance(item, ToolCallOutputItem)}
            if call_ids:
                items = await session.get_items()
                changed = False
                for item in items:
                    if item.get("type") == "function_call_output" and item.get("call_id") in call_ids:
                        raw = item.get("output")
                        if isinstance(raw, str):
                            item["output"] = shown_result(raw)
                            changed |= item["output"] != raw
                if changed:
                    await session.clear_session()
                    await session.add_items(items)
        return output

    async def _run_agent_attempts(self, agent: Agent, baseline: Optional[int], **kwargs) -> RunResult:
        """The retry loop behind `_run_agent`; `session` stays in kwargs for Runner.run."""
        session = kwargs.get("session")
        stalled_requests = 0
        progress = baseline
        for attempt in range(self.config.connection_max_retries + 1):
            try:
                # Bound case/Judge fan-out as well as task concurrency. Release before backoff.
                async with self._request_gate:
                    return await Runner.run(agent, **kwargs)
            except (
                APIConnectionError,
                InternalServerError,
                RateLimitError,
                ConnectionError,
                litellm.APIError, # Unparseable or empty provider responses; request errors are not subclasses
                litellm.BadGatewayError,
                litellm.ServiceUnavailableError,
            ) as e:
                current = len(await session.get_items()) if baseline is not None else None
                if current is not None and current > progress:
                    stalled_requests = 0 # Persisted turns advanced to a different request.
                progress = current
                # Give a stalled request one retry; successfully persisted turns reset the budget.
                stalled_requests += isinstance(e, APITimeoutError) or getattr(e, "status_code", None) == 502
                # A gateway content rejection refuses this payload every time; resending it only burns minutes
                if attempt == self.config.connection_max_retries or stalled_requests > 1 or "unauthorized_access_rejected" in str(e):
                    raise
                telemetry.count_retry(telemetry.transport_retry(e))

                resume = current is not None and current > baseline
                if resume:
                    kwargs["input"] = [] # Resume generation from session and set input to empty

                # Jitter spreads the retries of concurrent batches after a shared outage
                delay = min(self.config.connection_retry_delay * 2 ** attempt, 300.0) * random.uniform(0.5, 1.5)
                self.logger.logger.warning(
                    "🔌 %s: %r; %s in %.0fs",
                    agent.name, e, "resuming from the session" if resume else "retrying the same request", delay,
                )
                await asyncio.sleep(delay)

    async def _run_stage(
        self,
        agent: Agent,
        *,
        id: str,
        sub_id: str,
        context,
        build_prompt: Callable[[], str],
        tags: Tuple[str, ...] = (),
        alternative_tag: Optional[str] = None,
        bare_json_tag: Optional[str] = None,
        bare_code_tag: Optional[str] = None,
        max_turns: Optional[int] = None,
    ) -> dict:
        """Run one contract-bound agent turn: retry prompt or built prompt, run, log, tag checks.

        `sub_id` keys the session and the retry mailbox; `@retry` deposits under the same key.
        `bare_json_tag` / `bare_code_tag` accept an untagged JSON object / single fenced code block as that tag.
        `alternative_tag` returns an alternate outcome before normal tag nudges; the caller validates it.
        """
        session = self.context_manager.get_session(id=id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=id, sub_id=sub_id)
        if prompt is None:
            prompt = build_prompt()
        # The stage's first prompt (built or pre-seeded) is the contract a fresh-session retry resends
        self.context_manager.remember_prompt_contract(id, sub_id, prompt)

        def fill_bare(output, output_json: dict) -> None:
            # An alternate outcome must be deliberate, not a repaired tag mention in prose.
            raw = strip_code_fences(str(getattr(output, "final_output", "") or "")).strip()
            object_pairs_hook = None
            if bare_json_tag == "review":
                # Review must validate original tagged and bare JSON before duplicate
                # keys are lost by the generic logging parser. Import lazily: the
                # task contract itself imports parser utilities.
                from src.gen.task_contract import unique_json_keys
                object_pairs_hook = unique_json_keys
                output_json.update(parse_structured_output(raw, object_pairs_hook=object_pairs_hook))
            if alternative_tag and not re.fullmatch(
                rf"<{re.escape(alternative_tag)}>.*?</{re.escape(alternative_tag)}>", raw, re.DOTALL,
            ):
                output_json.pop(alternative_tag, None)
            # Repair only this stage's outer wrapper. Vendor XML inside a report
            # must not be mistaken for the block whose closing tag is missing.
            if (tags == ("research_report",) and "research_report" not in output_json
                    and "<research_report>" in raw and "</research_report>" not in raw):
                output_json.update(parse_structured_output(raw + "\n</research_report>"))
            if (
                bare_json_tag
                and tags == (bare_json_tag,)
                and bare_json_tag not in output_json
            ):
                try:
                    bare = strip_code_fences(output.final_output.strip()) # A ```json fence is still bare JSON
                    bare_payload = parse_bare_json(bare, bare_json_tag, object_pairs_hook=object_pairs_hook)
                except json.JSONDecodeError as exc:
                    if bare.startswith("{"):
                        raise AssertionError(
                            f"Your {bare_json_tag} packet must contain valid JSON: {exc.msg} at "
                            f"{json_error_context(bare, exc)}. Check brackets and "
                            "braces there, and escape quotes and line breaks inside strings."
                        ) from exc
                except AttributeError:
                    pass
                else:
                    if isinstance(bare_payload, dict):
                        output_json[bare_json_tag] = bare_payload

            if bare_code_tag and bare_code_tag not in output_json:
                blocks = [code for info, code in _FENCED_CODE.findall(str(output.final_output or ""))
                          if info in ("", "python", "py", bare_code_tag)]
                if len(blocks) == 1:
                    # A fence that carries the stage tags keeps the code between them
                    output_json[bare_code_tag] = re.sub(
                        rf"\A\s*<{bare_code_tag}>[ \t]*\n?|\n?[ \t]*</{bare_code_tag}>\s*\Z", "", blocks[0],
                    )

        turn_limit = self.config.max_sdk_turns if max_turns is None else max_turns
        output = await self._run_agent(
            agent, input=prompt, session=session, context=context,
            max_turns=turn_limit,
        )
        output_json = await self.log(id=id, sub_id=sub_id, agent=agent, output=output)
        fill_bare(output, output_json)
        if alternative_tag and alternative_tag in output_json:
            return output_json

        missing = [tag for tag in tags if tag not in output_json]
        if missing and str(getattr(output, "final_output", "") or "").strip():
            # A reply that reasoned up to its answer but never wrote the block gets one nudge, not a full retry
            if record_retry := getattr(getattr(self, "logger", None), "record_retry", None):
                record_retry(id, agent.name, "missing_tag")
            output = await self._run_agent(
                agent, input=MISSING_TAG_PROMPT.format(tags=", ".join(f"<{tag}>...</{tag}>" for tag in missing)),
                session=session, context=context, max_turns=turn_limit,
            )
            output_json.update(await self.log(id=id, sub_id=sub_id, agent=agent, output=output))
            fill_bare(output, output_json)
            if alternative_tag and alternative_tag in output_json:
                return output_json

        for tag in tags:
            assert tag in output_json, f"Your final output must include the XML tag <{tag}></{tag}>."
        return output_json

    @staticmethod
    def _extract_reasoning_content(item: ReasoningItem) -> str:
        """Extract reasoning content from ReasoningItem."""
        summary = getattr(item.raw_item, "summary", None)
        if summary:
            return "\n".join(s.text for s in summary if getattr(s, "text", "")).strip()
        return ""

    def _parse_run_result(self, output: RunResult) -> list:
        """Parse a RunResult's new_items into an ordered message trace."""
        messages: list = []

        for item in output.new_items:
            if isinstance(item, MessageOutputItem):
                content = item.raw_item.content[0].text if item.raw_item.content else ""
                messages.append({"assistant": content})
            elif isinstance(item, ReasoningItem):
                messages.append({"reasoning_content": self._extract_reasoning_content(item)})
            elif isinstance(item, ToolCallItem):
                messages.append({
                    "tool_call": {
                        "name": item.raw_item.name,
                        "arguments": item.raw_item.arguments,
                        "call_id": item.raw_item.call_id,
                    }
                })
            elif isinstance(item, ToolCallOutputItem):
                messages.append({
                    "tool_response": item.raw_item.get("output", ""),
                    "call_id": item.raw_item.get("call_id"),
                })

        return messages

    def _handle_agent_output(
        self, trajectory: list, output: str | RunResult, reasoning_content: str, call_tool: Callable[..., str],
        shown_result: Optional[Callable[[str], str]] = None,
    ) -> Tuple[Optional[str | list], Optional[str]]:
        """Process an agent output with tool manager; `shown_result` shortens only what the model is sent back."""
        parser = self.template.tool_parser

        if getattr(getattr(self, "template", None), "native_tool_calls", False):
            if parser.extract_tool_calls(output):
                trajectory.extend(parser.reconstruct_trajectory(output))
                # Runner already executed the calls and persisted their native results.
                if isinstance(output, RunResult) and str(output.final_output or "").strip():
                    return None, "assistant_final"
                return [], None
            output = output.final_output if isinstance(output, RunResult) else output

        # Malformed tool calls: reasoning trap
        if not output:
            tool_calls = parser.extract_tool_calls(reasoning_content)
            source = reasoning_content
        else:
            tool_calls = parser.extract_tool_calls(output)
            source = output

        if tool_calls:
            trajectory.append({
                "role": "assistant",
                "content": parser.strip_tool_calls(source),
                "reasoning_content": reasoning_content,
                "tools": [{"name": tc.name, "arguments": json_object(tc.arguments)} for tc in tool_calls],
            })
            tool_responses = [{"name": tc.name, "result": call_tool(tc)} for tc in tool_calls]

            trajectory.append({"role": "tool", "content": "", "tools": tool_responses})
            formatted_tool_responses = parser.format_tool_responses([
                {**response, "result": shown_result(response["result"])} if shown_result else response
                for response in tool_responses
            ])
            return formatted_tool_responses, None

        trajectory.append({"role": "assistant", "content": output, "reasoning_content": reasoning_content, "tools": []})

        # Malformed tool calls: invalid format
        if parser.is_tool_call_attempt(output) or (not output and parser.is_tool_call_attempt(reasoning_content)):
            trajectory.append({"role": "user", "content": TOOL_PARSE_ERROR})
            return TOOL_PARSE_ERROR, None
        # An empty message (e.g. reasoning cut by the token cap) is not a final reply
        if not (output or "").strip():
            trajectory.append({"role": "user", "content": EMPTY_REPLY_PROMPT})
            return EMPTY_REPLY_PROMPT, None

        return None, "assistant_final"

    async def _finalize(
        self, trajectory: list, agent: Agent, prompt: Optional[str], *,
        session, context, sub_id: str, max_turns: int, aggregate: bool = False,
        id: Optional[str] = None,
    ) -> dict:
        """Finalize the output when the tool-calling budget is exhausted."""
        if isinstance(prompt, list):
            final_prompt = prompt + [{"role": "user", "content": FINALIZING_PROMPT}]
        else:
            final_prompt = f"{prompt}\n\n{FINALIZING_PROMPT}" if prompt else FINALIZING_PROMPT
        output = await self._run_agent(
            agent, input=final_prompt, session=session, context=context, max_turns=max_turns,
        )
        output_json = await self.log(
            id=id or context.id, sub_id=sub_id, agent=agent, output=output, aggregate=aggregate,
        )
        trajectory.append({
            "role": "assistant",
            "content": output.final_output,
            "reasoning_content": output_json["reasoning_content"],
        })
        return output_json

    async def _advance_world(
        self, agent: Agent, *, id: str, sub_id: str, context, system_prompt: str, prompt: str,
        state: Dict[str, dict], envs: list, max_steps: int, manifest_out: Optional[list] = None,
    ) -> Tuple[str, Dict[str, dict], list]:
        """Apply one later Event as replayable edits; return its summary, state and calls."""
        mode = "advance"
        author = WorldAuthor(self.tool_manager, state, envs, mode)
        # A replan is a new construction, never a continuation of an abandoned candidate.
        sub_id = f"{sub_id}:{uuid4().hex[:8]}"
        contract = prompt + f"\n\n# Authoring mode\n{mode}\n\n# Runtime authoring policy\n" + json.dumps(author.policies, ensure_ascii=False)
        tools = self.tool_manager.filter_tools([AUTHOR_ENV])
        context.world_prompt = self.template.build_system(system_prompt, tools)
        session = self.context_manager.get_session(id=id, sub_id=sub_id)
        trajectory = [{"role": "user", "content": contract}]
        calls = []
        self.logger.reset_run(id, sub_id, agent)

        def call_tool(tc):
            try:
                args = json.loads(tc.arguments) if isinstance(tc.arguments, str) else tc.arguments
                if not isinstance(args, dict):
                    raise ValueError("Arguments must be an object")
                if tc.name == "author_inspect_state":
                    return json.dumps(author.inspect(**args), ensure_ascii=False)
                if tc.name != "author_apply_changes":
                    raise ValueError("Only author_inspect_state and author_apply_changes are available")
                if set(args) != {"edits"}:
                    raise ValueError("apply_changes requires only edits")
                result = author.apply(args["edits"])
                calls.append({
                    "name": tc.name,
                    "arguments": deepcopy(args),
                    "mode": mode,
                    "envs": list(envs),
                })
                return json.dumps(result)
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                return json.dumps({"error": str(exc)})

        try:
            prompt = contract
            for _ in range(max_steps):
                output = await self._run_agent(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_sdk_turns,
                    tool_schemas=tools, call_tool=call_tool,
                )
                output_json = await self.log(id=id, sub_id=sub_id, agent=agent, output=output, aggregate=True)
                prompt, _ = self._handle_agent_output(
                    trajectory, output if getattr(getattr(self, "template", None), "native_tool_calls", False) else output.final_output,
                    output_json["reasoning_content"], call_tool,
                )
                if prompt is not None:
                    continue
                if reason := _final_blocked_reason(output.final_output, output_json):
                    raise WorldBlocked(reason)
                try:
                    author.validate()
                except ValueError as exc:
                    # The session and the applied edits stay: repair what validation rejected
                    prompt = f"The authored world failed validation: {exc}\nApply corrective edits, then finish."
                    trajectory.append({"role": "user", "content": prompt})
                    continue
                break
            else:
                raise WorldAuthoringExhausted(f"{agent.name} exhausted {max_steps} authoring rounds")
        finally:
            self.logger.flush_run(id, sub_id)

        # Replay from this exact boundary baseline before any candidate can be published.
        from src.gen.lifecycle.runtime import replay_author_calls
        if replay_author_calls(self.tool_manager, state, calls, mode=mode, envs=envs) != author.state:
            raise ValueError("World authoring replay diverged")
        # A reply without <summary> still describes what it realized
        summary = str(output_json.get("summary") or "").strip() or str(output.final_output or "").strip()[:4000]
        if manifest_out is not None and "manifest" in output_json:
            from src.gen.scen_gen import _seed_manifest
            checked_manifest, _ = _seed_manifest(output_json.get("manifest"), author.state)
            manifest_out[:] = checked_manifest
        return summary, author.state, calls

    async def dump_log(self, id: str, *tags: str) -> Optional[str]:
        """Write a run's pending agent logs and return the filename when written."""
        if id not in self.logger.logs:
            return None
        suffix = () if id in self.logger.task_logs else (f"id{id[:8]}",)
        name = "_".join((datetime.now().strftime("%Y%m%d_%H%M%S_%f"), *tags, *suffix)) + ".json"
        await self.logger.dump_log(id, name)
        self.logger.logger.info("💾 Logs dumped to %s", name)
        return name

    async def dump_pending_logs(self, *tags: str) -> None:
        """Write every run still in memory. Safe when some ids were already dumped."""
        for id_ in list(self.logger.logs):
            await self.dump_log(id_, *tags)

    async def log(
        self, id: str, sub_id: str, agent: Agent, output: RunResult, *, aggregate: bool = False
    ) -> dict:
        """Log structured, multi-step content for an agent run."""
        # Get history steps and turns
        history = self.context_manager.get_session_steps(id, sub_id)

        # Log token usage
        usage = await self.logger.log_token_usage(
            output, agent, pending_key=(id, sub_id) if aggregate else None, run=id,
        )
        self.context_manager.add_session_steps(id, sub_id, usage["requests"])

        # Get system prompt
        if isinstance(agent.instructions, str):
            system_prompt = agent.instructions
        elif callable(agent.instructions):
            system_prompt = agent.instructions(context=output.context_wrapper, agent=agent)
        else:
            system_prompt = f"Unable to get system prompt for instruction type: {type(agent.instructions)}."

        # Get user input; a resumed step's input is the whole session, already logged step by step
        if isinstance(output.input, list) and output.input:
            last = output.input[-1]
            user_input = last["content"] if isinstance(last, dict) and "content" in last else f"[resumed session: {len(output.input)} items]"
        else:
            user_input = output.input

        # Parse the per-step message trace
        messages = self._parse_run_result(output)

        # Unify log format
        content = {
            "agent": agent.name,
            "system": system_prompt,
            "input": user_input,
            "messages": messages,
            "output": output.final_output,
            "history": history,
            "usage": usage,
        }
        if aggregate:
            self.logger.merge_log(id, sub_id, content)
        else:
            self.logger.add_log(id, sub_id, content)
        self.logger.save_progress(id)

        # Parse the structured output and attach the latest reasoning content
        structured_output = parse_structured_output(output.final_output)
        structured_output["reasoning_content"] = next(
            (m["reasoning_content"] for m in reversed(messages) if "reasoning_content" in m), ""
        )

        return structured_output


async def cleanup_log_and_session(generator, id: str, *tags: str, close: bool = True) -> Optional[str]:
    """Flush `id`'s logs and close its session without masking an active primary exception."""
    primary = sys.exc_info()[1]
    try:
        return await generator.dump_log(id, *tags)
    except BaseException:
        if primary is None:
            raise
        log = getattr(getattr(generator, "logger", None), "logger", None)
        if log is not None:
            log.exception("Log flush failed for %s; preserving primary %s.", id, type(primary).__name__)
        return None
    finally:
        if close:
            generator.context_manager.close_session(id)

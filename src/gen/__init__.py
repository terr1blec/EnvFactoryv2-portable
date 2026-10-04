import asyncio
import json
import logging
import os
from abc import ABC, abstractmethod
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple, Type, TypeVar
from uuid import uuid4

import aiofiles
import litellm
import yaml
from dotenv import load_dotenv
from openai import APIConnectionError, AsyncOpenAI, InternalServerError, RateLimitError
from openai.types.shared import Reasoning

from agents import Agent, ModelSettings, Runner, SQLiteSession, set_tracing_disabled
from agents.extensions.models.litellm_model import LitellmModel
from agents.items import (
    MessageOutputItem, ReasoningItem, ToolCallItem, ToolCallOutputItem
)
from agents.result import RunResult

from src.gen.prompts import EMPTY_REPLY_PROMPT, FINALIZING_PROMPT, TOOL_PARSE_ERROR
from src.tools.tool_manager import AUTHOR_ENV, CLOCK_ENV
from src.tools.world_author import WorldAuthor, changed_record_paths, parts
from src.tools.tool_template import get_template
from src.utils.litellm import DegenGuardLitellmModel, DegenGuardResponsesModel
from src.utils.mapping import PROVIDER_MAPPING
from src.utils.parser import json_error_context, parse_structured_output
from src.utils.pricing import estimate_cost

load_dotenv()
set_tracing_disabled(True)
litellm.drop_params = True

ConfigT = TypeVar("ConfigT", bound="GenConfig")


class WorldBlocked(Exception):
    """A world-authoring agent replied <blocked>: the tools cannot make the requested facts true."""


class WorldAuthoringExhausted(RuntimeError):
    """Operational budget exhaustion, not evidence that a world is impossible."""

# Configure logging from environment
def _parse_world_audit_verdict(result: dict) -> tuple[bool, str] | None:
    """Return one canonical world-audit verdict, or None for a format failure."""
    payload = result.get("world_audit")
    if (
        not isinstance(payload, dict)
        or set(payload) != {"valid", "evidence"}
        or type(payload["valid"]) is not bool
        or not isinstance(payload["evidence"], str)
        or not payload["evidence"].strip()
    ):
        return None
    return payload["valid"], payload["evidence"].strip()


def _is_discovery_error(result: object) -> bool:
    """Recognize explicit call failures without treating domain statuses as errors."""
    if not isinstance(result, str):
        return False
    if result.startswith("Error calling "):
        return True
    try:
        payload = json.loads(result)
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    if not isinstance(payload, dict):
        return False
    if (
        "error" in payload
        or payload.get("success") is False
        or isinstance(payload.get("errorCode"), str)
        or isinstance(payload.get("errorSummary"), str)
    ):
        return True
    issues = payload.get("issue")
    return (
        payload.get("resourceType") == "OperationOutcome"
        and isinstance(issues, list)
        and any(
            isinstance(issue, dict)
            and issue.get("severity") in {"error", "fatal"}
            for issue in issues
        )
    )


LOGGING_LEVEL = os.getenv("LOGGING_LEVEL", "INFO").upper()
logging.getLogger("LiteLLM").setLevel(logging.WARNING)
logging.basicConfig(
    level=getattr(logging, LOGGING_LEVEL, logging.INFO),
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)


class GenLogger:
    def __init__(self, log_folder: str | Path):
        self.log_folder = Path(log_folder)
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
        path = self.log_folder / "in_progress" / f"{id}.json"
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
        self.log_folder.mkdir(parents=True, exist_ok=True)
        log_path = self.log_folder / name
        async with aiofiles.open(log_path, 'w', encoding='utf-8') as f:
            await f.write(json.dumps(payload, ensure_ascii=True, indent=2))
        if id not in self.logs:
            try:
                (self.log_folder / "in_progress" / f"{id}.json").unlink(missing_ok=True)
            except OSError as exc:
                self.logger.warning("Could not remove progress log for %s: %s", id, exc)

    def _log_discarded(self, id: str) -> None:
        """Attach the unkept spend since the last dump to this run's log.

        Runs are dumped one id at a time while several execute concurrently, so the
        delta lands on whichever run dumps next; only the per-batch total is exact.
        """
        for model, step in self._discarded_delta().items():
            usage = {
                "model": model,
                **step,
                "cache_miss_tokens": step["prompt_tokens"] - step["cache_hit_tokens"],
                "total_tokens": step["prompt_tokens"] + step["completion_tokens"],
                "cost": estimate_cost(
                    model, step["prompt_tokens"], step["cache_hit_tokens"], step["completion_tokens"]
                ),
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

    @staticmethod
    def _usage_summary(output: RunResult, agent: Agent) -> dict:
        """Compute the per-run usage summary without terminal output."""
        usage = output.context_wrapper.usage
        model = output.last_agent.model.model
        reasoning_tokens = usage.output_tokens_details.reasoning_tokens if usage.output_tokens_details else 0

        cache_hit_tokens = getattr(usage.input_tokens_details, "cached_tokens", None)
        cache_miss_tokens = usage.input_tokens - cache_hit_tokens if cache_hit_tokens is not None else None
        return {
            "model": model,
            "requests": usage.requests,
            "prompt_tokens": usage.input_tokens,
            "cache_hit_tokens": cache_hit_tokens,
            "cache_miss_tokens": cache_miss_tokens,
            "completion_tokens": usage.output_tokens,
            "reasoning_tokens": reasoning_tokens,
            "total_tokens": usage.total_tokens,
            "cost": estimate_cost(model, usage.input_tokens, cache_hit_tokens, usage.output_tokens),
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
        cost = estimate_cost(usage["model"], prompt_tokens, cache_hit_tokens, usage["completion_tokens"])
        self.logger.info(
            "🤖 %s | Model: %s | Steps: %d | Prompt: %d (Cache Hit Rate %s) | Completion: %d | Reasoning: %d | Cost: %s",
            agent_name, usage["model"], usage["requests"], prompt_tokens, cache_hit_rate,
            usage["completion_tokens"], usage["reasoning_tokens"],
            "N/A" if cost is None else f"${cost:.4f}",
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
        self, output: RunResult, agent: Agent, *, pending_key: Optional[Tuple[str, str]] = None
    ) -> dict:
        """Record a token-usage summary for the terminal and structured log."""
        usage_summary = self._usage_summary(output, agent)
        self._record_logged(usage_summary)
        if pending_key is None:
            self._print_usage(agent.name, usage_summary)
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
        self._print_usage(pending["agent"], pending)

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
    """Base configuration for generation pipeline."""

    # Model configuration
    temperature: float = 1.0
    top_p: float = 1.0
    presence_penalty: float = 0.0
    frequency_penalty: float = 0.3
    max_tokens: int = 131072
    request_timeout: float = 900.0
    connection_retry_delay: float = 10.0
    connection_max_retries: int = 5
    max_concurrent_requests: int = 4
    max_agent_turns: int = 15
    reasoning_effort: str = "high" # Default for agents absent from agent_settings; "none" disables thinking
    # Per agent: {"effort": none|low|high|max, "max_tokens": int}; missing keys use the defaults above
    agent_settings: Dict[str, Dict[str, object]] = field(default_factory=dict)

    # Output-contract retries per agent stage (see utils.decorator.retry)
    max_retries: int = 3

    # Log configuration
    log_folder: str = "log"

    # Tool configuration
    model_family: str = "Qwen3"

    def __post_init__(self):
        if self.max_retries < 0:
            raise ValueError("max_retries must be non-negative.")
        if self.max_concurrent_requests < 1:
            raise ValueError("max_concurrent_requests must be positive.")
        for name, setting in self.agent_settings.items():
            if not isinstance(setting, dict) or set(setting) - {"effort", "max_tokens"}:
                raise ValueError(f"agent_settings.{name} accepts only effort and max_tokens.")
        self.log_folder = Path(self.log_folder)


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
        self._request_gate = asyncio.Semaphore(config.max_concurrent_requests)
        self.logger = GenLogger(
            log_folder = self.config.log_folder,
        )
        self.template = get_template(self.config.model_family)

        self.model_settings = self._load_model_setting()

        self.load_models()
        self.load_agents()

    def _load_model(self, model_name: str, replay_reasoning: bool = True) -> LitellmModel | DegenGuardResponsesModel:
        """Load the configured transport; LiteLLM can omit prior reasoning on replay."""
        if model_name in PROVIDER_MAPPING:
            MODEL_KEY, API_KEY, URL_KEY = PROVIDER_MAPPING[model_name]
            model = os.environ.get(MODEL_KEY)
            api_key = os.environ.get(API_KEY)
            base_url = os.environ.get(URL_KEY)
        else:
            model = os.environ.get("BASE_MODEL")
            api_key = os.environ.get("BASE_API")
            base_url = os.environ.get("BASE_URL")

        if getattr(getattr(self, "template", None), "native_tool_calls", False):
            if not model:
                raise ValueError("Native GPT-6 requires a configured model identifier")
            loaded = DegenGuardResponsesModel(
                model=model.removeprefix("openai/"),
                openai_client=AsyncOpenAI(api_key=api_key, base_url=base_url, max_retries=0),
            )
        else:
            loaded = DegenGuardLitellmModel(
                model = model,
                api_key = api_key,
                base_url = base_url,
                should_replay_reasoning_content = None if replay_reasoning else (lambda ctx: False),
            )
        self.logger.track_model(loaded)
        return loaded

    def agent_model_settings(self, name: str) -> ModelSettings:
        """Settings for one agent from config.agent_settings, falling back to the defaults."""
        setting = self.config.agent_settings.get(name, {})
        return self._load_model_setting(effort=setting.get("effort"), max_tokens=setting.get("max_tokens"))

    def _load_model_setting(self, effort: Optional[str] = None, max_tokens: Optional[int] = None) -> ModelSettings:
        """Build settings for the selected transport and reasoning effort ("none" disables thinking)."""
        effort = effort or self.config.reasoning_effort
        if effort not in {"none", "low", "medium", "high", "xhigh", "max"}:
            raise ValueError(f"Unsupported reasoning effort: {effort}")
        max_tokens = self.config.max_tokens if max_tokens is None else max_tokens
        if getattr(getattr(self, "template", None), "native_tool_calls", False):
            return ModelSettings(
                reasoning=Reasoning(effort=effort), parallel_tool_calls=False,
                max_tokens=max_tokens,
                store=False, response_include=["reasoning.encrypted_content"],
                extra_args={"timeout": self.config.request_timeout},
            )
        thinking = effort != "none"
        extra_body = {"enable_thinking": thinking, "thinking": {"type": "enabled" if thinking else "disabled"}}
        if thinking:
            extra_body["reasoning_effort"] = effort
        return ModelSettings(
            temperature = self.config.temperature,
            top_p = self.config.top_p,
            presence_penalty = self.config.presence_penalty,
            frequency_penalty = self.config.frequency_penalty,
            max_tokens = max_tokens,
            extra_body = extra_body,
            extra_args = {"timeout": self.config.request_timeout},
        )

    @abstractmethod
    def load_models(self):
        """Load pipeline-specific models through the litellm entrypoint."""
        raise NotImplementedError

    @staticmethod
    def load_config(config_cls: Type[ConfigT], path: str | Path, **overrides) -> ConfigT:
        """Build one Gen config from its YAML definition file, applying keyword overrides."""
        path = Path(path)
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(payload, dict):
            raise ValueError(f"{path} must define a YAML mapping of {config_cls.__name__} fields")

        payload.update(overrides)
        unknown = sorted(set(payload) - {field.name for field in fields(config_cls)})
        if unknown:
            raise ValueError(f"{path} sets unknown {config_cls.__name__} fields: {unknown}")
        return config_cls(**payload)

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
    def gen(self, **overrides):
        """Main generation pipeline."""
        raise NotImplementedError

    async def _run_agent(self, agent: Agent, *, tool_schemas=None, call_tool=None, **kwargs) -> RunResult:
        """Runner.run with retries on connection errors; a session run resumes from its persisted turns instead of resending the input."""
        if getattr(getattr(self, "template", None), "native_tool_calls", False) and tool_schemas is not None:
            agent = agent.clone(
                tools=self.template.build_tools(tool_schemas, call_tool),
                tool_use_behavior=self.template.pause_after_tools,
            )
        session = kwargs.get("session")
        baseline = len(await session.get_items()) if session else None
        with self.logger.run_in_flight():
            return await self._run_agent_attempts(agent, baseline, **kwargs)

    async def _run_agent_attempts(self, agent: Agent, baseline: Optional[int], **kwargs) -> RunResult:
        """The retry loop behind `_run_agent`; `session` stays in kwargs for Runner.run."""
        session = kwargs.get("session")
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
                litellm.APIConnectionError,
                litellm.APIError, # Unparseable or empty provider responses; request errors are not subclasses
                litellm.InternalServerError,
                litellm.RateLimitError,
                litellm.ServiceUnavailableError,
                litellm.Timeout,
            ) as e:
                if attempt == self.config.connection_max_retries:
                    raise

                resume = baseline is not None and len(await session.get_items()) > baseline
                if resume:
                    kwargs["input"] = [] # Resume generation from session and set input to empty

                delay = self.config.connection_retry_delay * 2 ** attempt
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
        bare_json_tag: Optional[str] = None,
    ) -> dict:
        """Run one contract-bound agent turn: retry prompt or built prompt, run, log, tag checks.

        `sub_id` keys the session and the retry mailbox; `@retry` deposits under the same key.
        """
        session = self.context_manager.get_session(id=id, sub_id=sub_id)
        prompt = self.context_manager.get_prompt(id=id, sub_id=sub_id)
        if prompt is None:
            prompt = build_prompt()
        # The stage's first prompt (built or pre-seeded) is the contract a fresh-session retry resends
        self.context_manager.remember_prompt_contract(id, sub_id, prompt)

        output = await self._run_agent(
            agent, input=prompt, session=session, context=context,
            max_turns=self.config.max_agent_turns,
        )
        output_json = await self.log(id=id, sub_id=sub_id, agent=agent, output=output)

        if (
            bare_json_tag
            and tags == (bare_json_tag,)
            and bare_json_tag not in output_json
        ):
            try:
                bare_payload = json.loads(output.final_output.strip(), strict=False)
            except json.JSONDecodeError as exc:
                if output.final_output.lstrip().startswith("{"):
                    raise AssertionError(
                        f"Your {bare_json_tag} packet must contain valid JSON: {exc.msg} at "
                        f"{json_error_context(output.final_output.strip(), exc)}. Check brackets and "
                        "braces there, and escape quotes and line breaks inside strings."
                    ) from exc
            except AttributeError:
                pass
            else:
                if isinstance(bare_payload, dict):
                    output_json[bare_json_tag] = bare_payload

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
        self, trajectory: list, output: str | RunResult, reasoning_content: str, call_tool: Callable[..., str]
    ) -> Tuple[Optional[str | list], Optional[str]]:
        """Process an agent output with tool manager."""
        parser = self.template.tool_parser

        if getattr(getattr(self, "template", None), "native_tool_calls", False):
            if parser.extract_tool_calls(output):
                trajectory.extend(parser.reconstruct_trajectory(output))
                # Runner already executed the calls and persisted their native results.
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
                "tools": [{"name": tc.name, "arguments": tc.arguments} for tc in tool_calls],
            })
            tool_responses = [{"name": tc.name, "result": call_tool(tc)} for tc in tool_calls]

            trajectory.append({"role": "tool", "content": "", "tools": tool_responses})
            formatted_tool_responses = parser.format_tool_responses(tool_responses)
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
        state: Dict[str, dict], envs: list, max_steps: int,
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
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
                    tool_schemas=tools, call_tool=call_tool,
                )
                output_json = await self.log(id=id, sub_id=sub_id, agent=agent, output=output, aggregate=True)
                prompt, _ = self._handle_agent_output(
                    trajectory, output if getattr(getattr(self, "template", None), "native_tool_calls", False) else output.final_output,
                    output_json["reasoning_content"], call_tool,
                )
                if prompt is not None:
                    continue
                if "blocked" in output_json:
                    raise WorldBlocked(str(output_json["blocked"]).strip() or "no reason given")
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
        return str(output_json.get("summary") or "").strip(), author.state, calls

    async def _run_world_audit_pass(
        self, agent: Agent, *, id: str, sub_id: str, context, system_prompt: str,
        tools: list, prompt: str, call_tool: Callable, gate: Callable[[], bool],
        gate_message: str, max_steps: int, mode: str,
    ) -> tuple[str, list]:
        """Run one bounded audit pass with one mechanical evidence gate."""
        from src.gen.prompts import WORLD_AUDIT_FORMAT_PROMPT

        context.world_prompt = self.template.build_system(system_prompt, tools)
        session = self.context_manager.get_session(id=id, sub_id=sub_id)
        trajectory = [{"role": "user", "content": prompt}]
        self.logger.reset_run(id, sub_id, agent)
        current_prompt = prompt
        try:
            for _ in range(max_steps):
                output = await self._run_agent(
                    agent,
                    input=current_prompt,
                    session=session,
                    context=context,
                    max_turns=self.config.max_agent_turns,
                    tool_schemas=tools, call_tool=call_tool,
                )
                result = await self.log(
                    id=id, sub_id=sub_id, agent=agent, output=output, aggregate=True,
                )
                current_prompt, _ = self._handle_agent_output(
                    trajectory,
                    output if getattr(getattr(self, "template", None), "native_tool_calls", False) else output.final_output,
                    result["reasoning_content"],
                    call_tool,
                )
                if current_prompt is not None:
                    continue
                verdict = _parse_world_audit_verdict(result)
                if verdict is not None:
                    valid, evidence = verdict
                    if not valid:
                        raise WorldBlocked(f"World audit rejected {mode}: {evidence}")
                    if gate():
                        return evidence, trajectory
                elif gate():
                    result = await self._finalize(
                        trajectory,
                        agent,
                        WORLD_AUDIT_FORMAT_PROMPT,
                        session=session,
                        context=context,
                        id=id,
                        sub_id=sub_id,
                        max_turns=self.config.max_agent_turns,
                        aggregate=True,
                    )
                    verdict = _parse_world_audit_verdict(result)
                    if verdict is None:
                        raise WorldAuthoringExhausted(
                            f"{agent.name} exhausted world audit verdict formatting"
                        )
                    valid, evidence = verdict
                    if not valid:
                        raise WorldBlocked(f"World audit rejected {mode}: {evidence}")
                    return evidence, trajectory
                current_prompt = gate_message
                trajectory.append({"role": "user", "content": current_prompt})

            result = await self._finalize(
                trajectory,
                agent,
                current_prompt,
                session=session,
                context=context,
                id=id,
                sub_id=sub_id,
                max_turns=self.config.max_agent_turns,
                aggregate=True,
            )
            verdict = _parse_world_audit_verdict(result)
            if verdict is None:
                raise WorldAuthoringExhausted(
                    f"{agent.name} exhausted world audit verdict formatting"
                )
            valid, evidence = verdict
            if not valid:
                raise WorldBlocked(f"World audit rejected {mode}: {evidence}")
            if gate():
                return evidence, trajectory
            raise WorldAuthoringExhausted(
                f"{agent.name} exhausted world validation: {gate_message}"
            )
        finally:
            self.logger.flush_run(id, sub_id)

    async def _verify_authored_world(
        self, agent: Agent, *, id: str, sub_id: str, context, author: WorldAuthor,
        public_contract: str, max_steps: int,
        private_contract: str | None = None,
        probe_envs: list | None = None,
    ) -> None:
        """Verify public discovery before exposing private authored state."""
        from src.gen.prompts import (
            PRIVATE_WORLD_AUDIT_PROMPT,
            PUBLIC_WORLD_AUDIT_PROMPT,
        )

        envs = list(author.policies) if probe_envs is None else probe_envs
        public_tools = self.tool_manager.filter_tools(
            [env for env in envs if env not in {AUTHOR_ENV, CLOCK_ENV}]
        )
        clients = {}
        public_calls = []
        public_probed = False

        def call_public_tool(tc):
            nonlocal public_probed
            try:
                args = json.loads(tc.arguments) if isinstance(tc.arguments, str) else tc.arguments
                if not isinstance(args, dict):
                    raise ValueError("Arguments must be an object")
                env = self.tool_manager.resolve_server(tc.name)
                if env not in envs or env in {AUTHOR_ENV, CLOCK_ENV}:
                    raise ValueError("Unknown discovery tool")
                if env not in clients:
                    clients[env] = f"{env}-{id}-{sub_id}:public"
                    self.tool_manager.get_or_create_client(
                        clients[env], deepcopy(author.state[env]),
                    )
                before = self.tool_manager.get_config(clients[env])
                result = self.tool_manager.call_tool(clients[env], tc.name, args)
                after = self.tool_manager.get_config(clients[env])
                if after != before:
                    raise WorldAuthoringExhausted(
                        "Public discovery tool changed disposable state; "
                        "the audit candidate was discarded."
                    )
                if not _is_discovery_error(result):
                    public_probed = True
                    public_calls.append({
                        "name": tc.name,
                        "arguments": deepcopy(args),
                        "result": str(result)[:8000],
                    })
                return result
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                return json.dumps({"error": str(exc)})

        public_steps = max(1, min(max_steps, 4))
        try:
            public_evidence, _ = await self._run_world_audit_pass(
                agent,
                id=id,
                sub_id=f"{sub_id}:public",
                context=context,
                system_prompt=PUBLIC_WORLD_AUDIT_PROMPT,
                tools=public_tools,
                prompt=public_contract,
                call_tool=call_public_tool,
                gate=lambda: public_probed,
                gate_message=(
                    "A pass requires at least one successful public discovery call and no "
                    "state-changing probe. Return a false verdict when the required actor, "
                    "target, or prerequisite cannot be discovered."
                ),
                max_steps=public_steps,
                mode=author.mode,
            )
        finally:
            for client in clients.values():
                self.tool_manager.close_client(client)

        changed = {
            env: changed_record_paths(
                author.baseline[env],
                author.state[env],
                author.policies[env],
            )
            for env in author.policies
        }
        private_prompt = (
            (private_contract or public_contract)
            + "\n\n# Recorded public discovery\n"
            + json.dumps({
                "verdict_evidence": public_evidence,
                "calls": public_calls,
            }, ensure_ascii=False, indent=2)
            + "\n\n# Host changed-path summary\n"
            + json.dumps(changed, ensure_ascii=False, indent=2)
            + "\n\n# Host authoring policy\n"
            + json.dumps(author.policies, ensure_ascii=False, indent=2)
        )
        inspector = [
            tool for tool in self.tool_manager.filter_tools([AUTHOR_ENV])
            if tool["function"]["name"] == "author_inspect_state"
        ]
        inspected_candidate = False
        required_changed = {
            (env, path)
            for env, paths_ in changed.items()
            for path in paths_
        }
        inspected_changed = set()
        inspected_pages = {}

        def call_private_tool(tc):
            nonlocal inspected_candidate
            try:
                args = json.loads(tc.arguments) if isinstance(tc.arguments, str) else tc.arguments
                if tc.name != "author_inspect_state" or not isinstance(args, dict):
                    raise ValueError("Only author_inspect_state is available")
                value = author.inspect(**args)
                if args.get("snapshot", "candidate") == "candidate" and "value" in value:
                    inspected_candidate = True
                    env = args.get("env")
                    inspected_path = args.get("path", "")
                    inspected_parts = tuple(parts(inspected_path))
                    for required_env, required_path in required_changed:
                        required_parts = tuple(parts(required_path))
                        if (
                            required_env != env
                            or required_parts[:len(inspected_parts)] != inspected_parts
                        ):
                            continue
                        nested = value["value"]
                        suffix = required_parts[len(inspected_parts):]
                        offset = args.get("offset", 0)
                        if not suffix:
                            size = len(nested) if isinstance(nested, (dict, list, str)) else 1
                            seen = inspected_pages.setdefault((env, required_path), set())
                            seen.update(range(offset, offset + size))
                            if len(seen) != value["total"]:
                                continue
                        try:
                            for index, key in enumerate(suffix):
                                if isinstance(nested, list):
                                    position = int(key) - (offset if index == 0 else 0)
                                    if position < 0:
                                        raise IndexError("Record precedes the returned page")
                                    nested = nested[position]
                                else:
                                    nested = nested[key]
                        except (KeyError, IndexError, TypeError, ValueError):
                            continue
                        inspected_changed.add((required_env, required_path))
                return json.dumps(value, ensure_ascii=False)
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                return json.dumps({"error": str(exc)})

        await self._run_world_audit_pass(
            agent,
            id=id,
            sub_id=f"{sub_id}:private",
            context=context,
            system_prompt=PRIVATE_WORLD_AUDIT_PROMPT,
            tools=inspector,
            prompt=private_prompt,
            call_tool=call_private_tool,
            gate=lambda: (
                inspected_candidate
                and required_changed.issubset(inspected_changed)
            ),
            gate_message=(
                "A pass requires observing every candidate record path named by the changed-path "
                "summary, either directly or in a complete parent result, and binding those rows "
                "to the recorded public discovery."
            ),
            max_steps=max(1, min(max_steps, 4)),
            mode=author.mode,
        )

    async def dump_log(self, id: str, *tags: str) -> str:
        """Dump one run's accumulated agent logs to `{timestamp}_{tags}_id{id[:8]}.json` in the log folder."""
        name = "_".join((datetime.now().strftime("%Y%m%d_%H%M%S"), *tags, f"id{id[:8]}")) + ".json"
        if id in self.logger.logs:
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
            output, agent, pending_key=(id, sub_id) if aggregate else None,
        )
        self.context_manager.add_session_steps(id, sub_id, usage["requests"])

        # Get system prompt
        if isinstance(agent.instructions, str):
            system_prompt = agent.instructions
        elif callable(agent.instructions):
            system_prompt = agent.instructions(context=output.context_wrapper, agent=agent)
        else:
            system_prompt = f"Unable to get system prompt for instruction type: {type(agent.instructions)}."

        # Get user input
        if isinstance(output.input, list) and output.input:
            user_input = output.input[-1].get("content", output.input)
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

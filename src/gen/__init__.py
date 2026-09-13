import asyncio
import json
import logging
import os
from abc import ABC, abstractmethod
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple, Type, TypeVar
from uuid import uuid4

import aiofiles
import litellm
import yaml
from dotenv import load_dotenv
from openai import APIConnectionError

from agents import Agent, ModelSettings, Runner, SQLiteSession, set_tracing_disabled
from agents.extensions.models.litellm_model import LitellmModel
from agents.items import (
    MessageOutputItem, ReasoningItem, ToolCallItem, ToolCallOutputItem
)
from agents.result import RunResult

from src.gen.prompts import FINALIZING_PROMPT, TOOL_PARSE_ERROR
from src.tools.tool_manager import AUTHOR_ENV, CLOCK_ENV
from src.tools.world_author import WorldAuthor
from src.tools.tool_template import get_template
from src.utils.litellm import DegenGuardLitellmModel
from src.utils.mapping import PROVIDER_MAPPING
from src.utils.parser import parse_structured_output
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

    async def dump_log(self, id: str, name: str):
        if id not in self.logs:
            return

        self._log_discarded(id)
        self.log_folder.mkdir(parents=True, exist_ok=True)
        log_path = self.log_folder / name
        async with aiofiles.open(log_path, 'w', encoding='utf-8') as f:
            await f.write(json.dumps(self.logs[id], ensure_ascii=True, indent=2))

        self.logs.pop(id)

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
    model_name: str = "deepseek"
    temperature: float = 1.0
    top_p: float = 1.0
    presence_penalty: float = 0.0
    frequency_penalty: float = 0.3
    max_tokens: int = 131072
    request_timeout: float = 1800.0
    connection_retry_delay: float = 10.0
    connection_max_retries: int = 5
    max_agent_turns: int = 15
    can_disable_thinking: bool = True
    # Log configuration
    log_folder: str = "log"

    # Tool configuration
    model_family: str = "Qwen3"

    def __post_init__(self):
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
        self.logger = GenLogger(
            log_folder = self.config.log_folder,
        )
        self.template = get_template(self.config.model_family)

        self.model_settings = self._load_model_setting()
        self.non_think_model_settings = (
            self._load_model_setting(enable_thinking=False)
            if self.config.can_disable_thinking
            else self.model_settings
        )

        self.load_models()
        self.load_agents()

    def _load_model(self, model_name: str, replay_reasoning: bool = True) -> LitellmModel:
        """Load model through litellm entrypoint; `replay_reasoning=False` stops resending prior reasoning content."""
        if model_name in PROVIDER_MAPPING:
            MODEL_KEY, API_KEY, URL_KEY = PROVIDER_MAPPING[model_name]
            model = os.environ.get(MODEL_KEY)
            api_key = os.environ.get(API_KEY)
            base_url = os.environ.get(URL_KEY)
        else:
            model = os.environ.get("BASE_MODEL")
            api_key = os.environ.get("BASE_API")
            base_url = os.environ.get("BASE_URL")

        loaded = DegenGuardLitellmModel(
            model = model,
            api_key = api_key,
            base_url = base_url,
            should_replay_reasoning_content = None if replay_reasoning else (lambda ctx: False),
        )
        self.logger.track_model(loaded)
        return loaded

    def _load_model_setting(self, enable_thinking: bool = True, max_tokens: Optional[int] = None) -> ModelSettings:
        """Load model setting through litellm entrypoint; thinking is on unless explicitly disabled."""
        extra_body = {"enable_thinking": enable_thinking}
        if not enable_thinking:
            extra_body["thinking"] = {"type": "disabled"}
        return ModelSettings(
            temperature = self.config.temperature,
            top_p = self.config.top_p,
            presence_penalty = self.config.presence_penalty,
            frequency_penalty = self.config.frequency_penalty,
            max_tokens = self.config.max_tokens if max_tokens is None else max_tokens,
            extra_body = extra_body,
            extra_args = {"timeout": self.config.request_timeout},
        )

    def load_models(self):
        """Load models through litellm entrypoint."""
        self.model = self._load_model(self.config.model_name)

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

    async def _run_agent(self, agent: Agent, **kwargs) -> RunResult:
        """Runner.run with retries on connection errors; a session run resumes from its persisted turns instead of resending the input."""
        session = kwargs.get("session")
        baseline = len(await session.get_items()) if session else None
        with self.logger.run_in_flight():
            return await self._run_agent_attempts(agent, baseline, **kwargs)

    async def _run_agent_attempts(self, agent: Agent, baseline: Optional[int], **kwargs) -> RunResult:
        """The retry loop behind `_run_agent`; `session` stays in kwargs for Runner.run."""
        session = kwargs.get("session")
        for attempt in range(self.config.connection_max_retries + 1):
            try:
                return await Runner.run(agent, **kwargs)
            except (
                APIConnectionError,
                ConnectionError,
                litellm.APIConnectionError,
                litellm.InternalServerError,
                litellm.RateLimitError,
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
        mailbox_sub_id: Optional[str] = None,
        max_turns: Optional[int] = None,
        bare_json_tag: Optional[str] = None,
    ) -> dict:
        """Run one contract-bound agent turn: mailbox or built prompt, run, log, tag checks.

        `mailbox_sub_id` overrides the retry-mailbox key when it differs from the
        session `sub_id` (the retry decorator deposits under its own `sub_id` kwarg
        or the agent name). `max_turns` defaults to the config's `max_agent_turns`.
        """
        session = self.context_manager.get_session(id=id, sub_id=sub_id)
        prompt_key = mailbox_sub_id or sub_id
        prompt = self.context_manager.get_prompt(id=id, sub_id=prompt_key)
        if prompt is None:
            prompt = build_prompt()
        # The mailbox is deliberately consumed for each run. Keep its initial
        # contract separately so every validator retry can retain the context.
        remember_contract = getattr(self.context_manager, "remember_prompt_contract", None)
        if remember_contract:
            remember_contract(id, prompt_key, prompt)

        output = await self._run_agent(
            agent, input=prompt, session=session, context=context,
            max_turns=self.config.max_agent_turns if max_turns is None else max_turns,
        )
        output_json = await self.log(id=id, sub_id=sub_id, agent=agent, output=output)

        if (
            bare_json_tag
            and tags == (bare_json_tag,)
            and bare_json_tag not in output_json
        ):
            try:
                bare_payload = json.loads(output.final_output.strip())
            except (AttributeError, json.JSONDecodeError):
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
                    }
                })
            elif isinstance(item, ToolCallOutputItem):
                messages.append({
                    "tool_response": item.raw_item.get("output", "")
                })

        return messages

    def _handle_agent_output(
        self, trajectory: list, output: str, reasoning_content: str, call_tool: Callable[..., str]
    ) -> Tuple[Optional[str], Optional[str]]:
        """Process an agent output with tool manager."""
        parser = self.template.tool_parser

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

    async def _author_world(
        self, agent: Agent, *, id: str, sub_id: str, context, system_prompt: str, prompt: str,
        state: Dict[str, dict], envs: list, mode: str, max_steps: int,
        probe_envs: list | None = None,
    ) -> Tuple[list, Dict[str, dict], list]:
        """Shared Seed/Advance implementation: construct privately, verify on a clone."""
        author = WorldAuthor(self.tool_manager, state, envs, mode)
        # A replan is a new construction, never a continuation of an abandoned candidate.
        sub_id = f"{sub_id}:{uuid4().hex[:8]}"
        contract = prompt + f"\n\n# Authoring mode\n{mode}\n\n# Runtime authoring policy\n" + json.dumps(author.policies, ensure_ascii=False)
        context.world_prompt = self.template.build_system(
            system_prompt, self.tool_manager.filter_tools([AUTHOR_ENV]),
        )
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
                )
                output_json = await self.log(id=id, sub_id=sub_id, agent=agent, output=output, aggregate=True)
                prompt, _ = self._handle_agent_output(
                    trajectory, output.final_output, output_json["reasoning_content"], call_tool,
                )
                if prompt is not None:
                    continue
                if "blocked" in output_json:
                    raise WorldBlocked(str(output_json["blocked"]).strip() or "no reason given")
                author.validate()
                break
            else:
                raise WorldAuthoringExhausted(f"{agent.name} exhausted {max_steps} authoring rounds")
        finally:
            self.logger.flush_run(id, sub_id)

        # Replay from this exact boundary baseline before any candidate can be published.
        from src.gen.lifecycle.runtime import replay_author_calls
        if replay_author_calls(self.tool_manager, state, calls, mode=mode, envs=envs) != author.state:
            raise ValueError("World authoring replay diverged")
        await self._verify_authored_world(
            agent, id=id, sub_id=f"{sub_id}:audit", context=context,
            author=author, contract=contract, max_steps=max_steps,
            probe_envs=envs if probe_envs is None else probe_envs,
        )
        return trajectory, author.state, calls

    async def _verify_authored_world(
        self, agent: Agent, *, id: str, sub_id: str, context, author: WorldAuthor,
        contract: str, max_steps: int,
        probe_envs: list | None = None,
    ) -> None:
        """Independent session; all user-tool effects are confined to disposable clients."""
        from src.gen.prompts import WORLD_AUDIT_PROMPT
        # Future/locked environments may be inspected for consistency, but must
        # never be used to prove discovery that the next Solve cannot perform.
        envs = list(author.policies) if probe_envs is None else probe_envs
        inspector = [t for t in self.tool_manager.filter_tools([AUTHOR_ENV])
                     if t["function"]["name"] == "author_inspect_state"]
        tools = self.tool_manager.filter_tools([e for e in envs if e not in {AUTHOR_ENV, CLOCK_ENV}])
        context.world_prompt = self.template.build_system(WORLD_AUDIT_PROMPT, tools + inspector)
        session = self.context_manager.get_session(id=id, sub_id=sub_id)
        prompt = contract
        trajectory = [{"role": "user", "content": prompt}]
        clients = {}
        inspected_candidate = False
        probed_user_tools = False
        self.logger.reset_run(id, sub_id, agent)

        def call_tool(tc):
            nonlocal inspected_candidate, probed_user_tools
            try:
                args = json.loads(tc.arguments) if isinstance(tc.arguments, str) else tc.arguments
                if tc.name == "author_inspect_state":
                    value = author.inspect(**args)
                    if args.get("snapshot", "candidate") == "candidate" and "value" in value:
                        inspected_candidate = True
                    return json.dumps(value, ensure_ascii=False)
                env = self.tool_manager.resolve_server(tc.name)
                if env not in envs or env in {AUTHOR_ENV, CLOCK_ENV}:
                    raise ValueError("Unknown validation tool")
                if env not in clients:
                    clients[env] = f"{env}-{id}-{sub_id}"
                    self.tool_manager.get_or_create_client(clients[env], deepcopy(author.state[env]))
                result = self.tool_manager.call_tool(clients[env], tc.name, args)
                if not str(result).startswith("Error calling"):
                    probed_user_tools = True
                return result
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                return json.dumps({"error": str(exc)})

        try:
            for _ in range(max_steps):
                output = await self._run_agent(
                    agent, input=prompt, session=session, context=context, max_turns=self.config.max_agent_turns,
                )
                result = await self.log(id=id, sub_id=sub_id, agent=agent, output=output, aggregate=True)
                prompt, _ = self._handle_agent_output(
                    trajectory, output.final_output, result["reasoning_content"], call_tool,
                )
                if prompt is not None:
                    continue
                valid = result.get("valid")
                evidence = str(result.get("evidence") or "").strip()
                if valid in (True, "true", "True") and evidence and inspected_candidate and probed_user_tools:
                    return
                if valid in (False, "false", "False") and evidence:
                    raise WorldBlocked(f"World audit rejected {author.mode}: {evidence}")
                prompt = (
                    "A pass requires inspecting actual candidate state and probing required discovery through "
                    "available user tools. These probes are necessary, not sufficient: verify the full contract. "
                    "Return <valid>true or false</valid> and <evidence>specific verified facts or defect</evidence>."
                )
                trajectory.append({"role": "user", "content": prompt})
            result = await self._finalize(
                trajectory, agent, prompt, session=session, context=context, id=id,
                sub_id=sub_id, max_turns=self.config.max_agent_turns, aggregate=True,
            )
            valid = result.get("valid")
            evidence = str(result.get("evidence") or "").strip()
            if valid in (True, "true", "True") and evidence and inspected_candidate and probed_user_tools:
                return
            if valid in (False, "false", "False") and evidence:
                raise WorldBlocked(f"World audit rejected {author.mode}: {evidence}")
            raise WorldAuthoringExhausted(f"{agent.name} exhausted world validation rounds")
        finally:
            for client in clients.values():
                self.tool_manager.close_client(client)  # intentionally discard probe effects
            self.logger.flush_run(id, sub_id)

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
        if isinstance(output.input, list):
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

        # Parse the structured output and attach the latest reasoning content
        structured_output = parse_structured_output(output.final_output)
        structured_output["reasoning_content"] = next(
            (m["reasoning_content"] for m in reversed(messages) if "reasoning_content" in m), ""
        )

        return structured_output

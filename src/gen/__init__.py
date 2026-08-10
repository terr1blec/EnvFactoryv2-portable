import asyncio
import json
import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

import aiofiles
from dotenv import load_dotenv
from openai import APIConnectionError

from agents import Agent, ModelSettings, Runner, SQLiteSession, set_tracing_disabled
from agents.extensions.models.litellm_model import LitellmModel
from agents.items import (
    MessageOutputItem, ReasoningItem, ToolCallItem, ToolCallOutputItem
)
from agents.result import RunResult

from src.gen.prompts import FINALIZING_PROMPT, TOOL_PARSE_ERROR
from src.tools.tool_template import get_template
from src.utils.litellm import DegenGuardLitellmModel
from src.utils.mapping import PROVIDER_MAPPING
from src.utils.parser import parse_structured_output
from src.utils.pricing import estimate_cost

load_dotenv()
set_tracing_disabled(True)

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
        self.log_folder.mkdir(parents=True, exist_ok=True)
        self.logs: Dict[str, Dict[str, list]] = {}
        self._usage_pending: Dict[Tuple[str, str], dict] = {}
        self._log_pending: Dict[Tuple[str, str], dict] = {}

        # Logger for terminal output
        self.logger = logging.getLogger(__name__)

    def add_log(self, id: str, sub_id: str, log: dict) -> None:
        if id not in self.logs:
            self.logs[id] = {}

        if sub_id not in self.logs[id]:
            self.logs[id][sub_id] = []

        self.logs[id][sub_id].append(log)

    async def dump_log(self, id: str, name: str):
        if id not in self.logs:
            return

        log_path = self.log_folder / name
        async with aiofiles.open(log_path, 'w', encoding='utf-8') as f:
            await f.write(json.dumps(self.logs[id], ensure_ascii=True, indent=2))

        self.logs.pop(id)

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
    # Log configuration
    log_folder: str = "log"

    # Tool configuration
    model_family: str = "Qwen3"

    def __post_init__(self):
        self.log_folder = Path(self.log_folder)
        self.log_folder.mkdir(parents=True, exist_ok=True)


class GenContextManager:
    """Manage agent sessions and prompt queues, keyed by f"{id}:{sub_id}"."""

    def __init__(self):
        self.prompts: Dict[str, list] = {}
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

    def reset_session(self, id: str, sub_id: str) -> SQLiteSession:
        """Close a session but keep its step accounting; return a fresh session."""
        key = self._key(id, sub_id)
        steps = self.session_steps.get(key)
        self.close_session(id, sub_id)
        if steps is not None:
            self.session_steps[key] = steps
        return self.get_session(id, sub_id)

    def close_session(self, id: str, sub_id: Optional[str] = None):
        """Close one session (with sub_id) or every session under id (without sub_id)."""
        if sub_id is not None:
            targets = {self._key(id, sub_id)}
        else:
            prefix = f"{id}:"
            targets = {
                k for k in (*self.sessions, *self.prompts, *self.session_steps)
                if k == id or k.startswith(prefix)
            }

        for key in targets:
            session = self.sessions.pop(key, None)
            if session is not None:
                session.close()
            self.prompts.pop(key, None)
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
        self.non_think_model_settings = self._load_model_setting(enable_thinking=False)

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

        return DegenGuardLitellmModel(
            model = model,
            api_key = api_key,
            base_url = base_url,
            should_replay_reasoning_content = None if replay_reasoning else (lambda ctx: False),
        )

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
        for attempt in range(self.config.connection_max_retries + 1):
            try:
                return await Runner.run(agent, **kwargs)
            except (APIConnectionError, ConnectionError) as e:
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
            id=context.id, sub_id=sub_id, agent=agent, output=output, aggregate=aggregate,
        )
        trajectory.append({
            "role": "assistant",
            "content": output.final_output,
            "reasoning_content": output_json["reasoning_content"],
        })
        return output_json

    async def dump_log(self, id: str, *tags: str) -> str:
        """Dump one run's accumulated agent logs to `{timestamp}_{tags}_id{id[:8]}.json` in the log folder."""
        name = "_".join((datetime.now().strftime("%Y%m%d_%H%M%S"), *tags, f"id{id[:8]}")) + ".json"
        await self.logger.dump_log(id, name)
        self.logger.logger.info("💾 Logs dumped to %s", name)
        return name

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

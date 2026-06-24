import json
import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

import aiofiles
from dotenv import load_dotenv

from agents import Agent, ModelSettings, SQLiteSession, set_tracing_disabled
from agents.extensions.models.litellm_model import LitellmModel
from agents.items import (
    MessageOutputItem, ReasoningItem, ToolCallItem, ToolCallOutputItem
)
from agents.result import RunResult

from src.tools.tool_parser import get_tool_parser
from src.utils.mapping import PROVIDER_MAPPING
from src.utils.parser import parse_structured_output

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
    def __init__(self, log_folder: str | Path, enable_dump_token_usage: bool = False):
        self.log_folder = Path(log_folder)
        self.log_folder.mkdir(parents=True, exist_ok=True)
        self.logs: Dict[str, Dict[str, list]] = {}
        
        # Token usage configuration - automatically under log_folder
        self.usage_dump_path = self.log_folder / "token_usage.jsonl"
        self.enable_dump_token_usage = enable_dump_token_usage
        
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
    
        log = self.logs.pop(id)
        log_path = self.log_folder / name

        async with aiofiles.open(log_path, 'w', encoding='utf-8') as f:
            await f.write(json.dumps(log, ensure_ascii=True, indent=2))

    async def log_token_usage(self, output: RunResult, agent: Agent):
        """Log token usage - always logs summary to terminal, optionally dumps detailed usage to file."""
        # Aggregate usage in a single pass over the raw responses.
        # `steps` = number of model requests made during this agent run.
        total_input = total_output = total_tokens = reasoning_tokens = 0
        for r in output.raw_responses:
            usage = r.usage
            total_input += usage.input_tokens
            total_output += usage.output_tokens
            total_tokens += usage.total_tokens
            if usage.output_tokens_details:
                reasoning_tokens += usage.output_tokens_details.reasoning_tokens

        steps = len(output.raw_responses)
        model = output.last_agent.model.model

        # Always log summary to terminal
        self.logger.info(
            "🤖 %s | Model: %s | Steps: %d | Prompt: %d | Completion: %d | Reasoning: %d",
            agent.name, model, steps, total_input, total_output, reasoning_tokens,
        )

        # Only dump detailed usage to file if enabled
        if self.enable_dump_token_usage and self.usage_dump_path:
            usage = {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "model": model,
                "prompt_tokens": total_input,
                "completion_tokens": total_output,
                "reasoning_tokens": reasoning_tokens,
                "total_tokens": total_tokens,
                "num_requests": steps,
                "agent_name": agent.name,
            }

            async with aiofiles.open(self.usage_dump_path, 'a', encoding='utf-8') as f:
                await f.write(json.dumps(usage, ensure_ascii=False) + '\n')


@dataclass
class GenConfig:
    """Base configuration for generation pipeline."""

    # Model configuration
    model_name: str = "deepseek"
    temperature: float = 1.0
    top_p: float = 0.95
    presence_penalty: float = 1.5
    enable_thinking: bool = True

    # Log configuration
    log_folder: str = "log"
    enable_dump_token_usage: bool = False # If disable, token usage statistics will not be logged.

    # Tool configuration
    tool_parser_name: str = "hermes"

    def __post_init__(self):
        self.log_folder = Path(self.log_folder)
        self.log_folder.mkdir(parents=True, exist_ok=True)


class GenContextManager:
    """
    Context manager for managing agent sessions and prompts.
    
    """
    
    def __init__(self):
        self.prompts: Dict[str, Dict[str, list]] = {}
        self.sessions: Dict[str, Dict[str, SQLiteSession]] = {}

    def add_prompt(self, agent: str, id: str, new_prompt: str):
        """Add new prompt to agent's context."""
        if agent not in self.prompts:
            self.prompts[agent] = {}
        
        if id not in self.prompts[agent]:
            self.prompts[agent][id] = []

        self.prompts[agent][id].append(new_prompt)

    def get_prompt(self, agent: str, id: str) -> Optional[str]:
        """Pop and return latest prompt from agent's context."""
        try:
            return self.prompts[agent][id].pop()
        except (KeyError, IndexError):
            return None

    def clear_prompt(self, agent: str, id: str) -> None:
        """Clear all pending prompts for an agent on a specific request id."""
        self.prompts.get(agent, {}).pop(id, None)

    def get_session(self, agent: str, id: str) -> SQLiteSession:
        """Get or create session for agent."""
        if agent not in self.sessions:
            self.sessions[agent] = {}
        
        if id in self.sessions[agent]:
            session = self.sessions[agent][id]
        else:
            session = SQLiteSession(session_id=id)
            self.sessions[agent][id] = session

        return session

    def close_session(self, id: str):
        """Close and drop all sessions and prompts associated with a request id."""
        for agent in list(self.sessions.keys()):
            session = self.sessions[agent].pop(id, None)
            if session is not None:
                session.close()

        for agent in list(self.prompts.keys()):
            self.prompts[agent].pop(id, None)


class Gen(ABC):
    "Base generation class."

    def __init__(self, config: GenConfig):
        self.config = config
        self.context_manager = GenContextManager()
        self.logger = GenLogger(
            log_folder = self.config.log_folder,
            enable_dump_token_usage = self.config.enable_dump_token_usage,
        )
        self.tool_parser = get_tool_parser(self.config.tool_parser_name)

        self.load_models()
        self.load_agents()

    def _load_model(self, model_name: str) -> LitellmModel:
        """Load model through litellm entrypoint."""
        if model_name in PROVIDER_MAPPING:
            MODEL_KEY, API_KEY, URL_KEY = PROVIDER_MAPPING[model_name]
            model = os.environ.get(MODEL_KEY)
            api_key = os.environ.get(API_KEY)
            base_url = os.environ.get(URL_KEY)
        else:
            model = os.environ.get("BASE_MODEL")
            api_key = os.environ.get("BASE_API")
            base_url = os.environ.get("BASE_URL")

        return LitellmModel(
            model = model,
            api_key = api_key,
            base_url = base_url,
        )

    def _load_model_setting(self) -> ModelSettings:
        """Load model setting through litellm entrypoint."""
        return ModelSettings(
            temperature = self.config.temperature,
            top_p = self.config.top_p,
            presence_penalty = self.config.presence_penalty,
            extra_body = {
                "enable_thinking": self.config.enable_thinking
            },
        )

    def load_models(self):
        """Load models and settings through litellm entrypoint."""
        self.model = self._load_model(self.config.model_name)
        self.model_settings = self._load_model_setting()

    @abstractmethod
    def load_agents(self):
        """Load and initialize agents using OpenAI Agent SDK."""
        raise NotImplementedError

    @abstractmethod
    def gen(self, **kwargs):
        """Main generation pipeline."""
        raise NotImplementedError

    def _parse_run_result(self, output: RunResult) -> dict:
        """Parse RunResult for structured output of single-turn agent run."""
        result = {"prompt": None, "think": None, "non_think": None, "messages": []}

        # Extract input prompt
        result["prompt"] = output.input
        result["messages"].append({"user": output.input})

        # Extract message flow from new_items
        think = None
        for item in output.new_items:
            if isinstance(item, MessageOutputItem):
                content = item.raw_item.content[0].text if item.raw_item.content else ""
                result["messages"].append({"assistant": content})
            elif isinstance(item, ReasoningItem):
                summary = getattr(item.raw_item, "summary", None)
                if summary:
                    think = "\n".join(s.text for s in summary if getattr(s, "text", "")).strip()
                else:
                    think = ""
                result["messages"].append({"think": think})
            elif isinstance(item, ToolCallItem):
                result["messages"].append({
                    "tool_call": {
                        "name": item.raw_item.name,
                        "arguments": item.raw_item.arguments,
                    }
                })
            elif isinstance(item, ToolCallOutputItem):
                result["messages"].append({
                    "tool_response": item.raw_item.get("output", "")
                })

        result["think"] = think
        return result

    async def log(self, id: str, sub_id: str, agent: Agent, output: RunResult):
        """Log structured content for single-turn agent run."""
        # Log token usage
        await self.logger.log_token_usage(output, agent)

        # Get system prompt
        if isinstance(agent.instructions, str):
            system_prompt = agent.instructions
        elif callable(agent.instructions):
            system_prompt = agent.instructions(context=output.context_wrapper, agent=agent)
        else:
            system_prompt = f"Unable to get system prompt for instruction type: {type(agent.instructions)}."

        # Parse run output
        parsed_output = self._parse_run_result(output)
        structured_output = parse_structured_output(output.final_output)

        # Get thinking content
        assistant_think = parsed_output.get("think") or structured_output.get("think")

        # Unify log format
        content = {
            "agent": agent.name,
            "system": system_prompt,
            "user": parsed_output["prompt"],
            "assistant_think": assistant_think,
            "assistant": structured_output["non_think"],
        }
        self.logger.add_log(id, sub_id, content)

        return structured_output
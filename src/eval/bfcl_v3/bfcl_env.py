"""BFCL v3 environment executor for the rollout loop."""

from __future__ import annotations

import copy
import importlib
import json
import logging
import os
from typing import Any

from src.eval.bfcl_v3.checkers.executable_backend_config import (
    CLASS_FILE_PATH_MAPPING,
    STATELESS_CLASSES,
)
from src.eval.bfcl_v3.constants import BFCL_EVAL_NAME

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))


class BfclEnvironment:
    def __init__(self, metadata: dict) -> None:
        if metadata.get("eval_name") != BFCL_EVAL_NAME:
            raise ValueError(f"Expected a {BFCL_EVAL_NAME} eval sample, got {metadata.get('eval_name')}")
        self.class_names = list(metadata.get("involved_classes") or [])
        self.initial_config = dict(metadata.get("initial_state") or {})
        self.holdout_turns = metadata.get("bfcl_holdout_turns") or {}
        self._user_turn_index = 0

        docs_by_class = dict(metadata.get("bfcl_function_docs_by_class") or {})
        self.function_docs = [doc for class_name in self.class_names for doc in docs_by_class.get(class_name, [])]
        self.tool_schemas = [{"type": "function", "function": dict(doc)} for doc in self.function_docs]
        self.tools = {doc.get("name") for doc in self.function_docs if doc.get("name")}
        self.long_context = "long_context" in str(metadata.get("bfcl_category") or "") or "composite" in str(metadata.get("bfcl_category") or "")

        self._tool_to_class = dict(metadata.get("bfcl_tool_to_class") or {})
        if not self._tool_to_class:
            self._tool_to_class = {
                doc["name"]: class_name
                for class_name in self.class_names
                for doc in docs_by_class.get(class_name, [])
                if doc.get("name")
            }
        self._class_types = {}
        for class_name in self.class_names:
            module = importlib.import_module(CLASS_FILE_PATH_MAPPING[class_name])
            self._class_types[class_name] = getattr(module, class_name)
        self._instances: dict[str, Any] = {}

    def _get_instance(self, class_name: str) -> Any:
        if class_name not in self._instances:
            instance = self._class_types[class_name]()
            if class_name not in STATELESS_CLASSES:
                instance._load_scenario(copy.deepcopy(self.initial_config.get(class_name, {})), long_context=self.long_context)
            self._instances[class_name] = instance
        return self._instances[class_name]

    def call(self, name: str, arguments: dict | str) -> str:
        class_name = self._tool_to_class.get(name)
        if class_name is None:
            return f"Unknown function '{name}'. Available tools: {sorted(self.tools)}"
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except (json.JSONDecodeError, TypeError) as e:
                return f"Invalid JSON in arguments for '{name}': {e}"
        try:
            method = getattr(self._get_instance(class_name), name, None)
            if method is None:
                return f"Unknown function '{name}' for environment {class_name}."
            result = method(**arguments)
            return json.dumps(result, ensure_ascii=False) if isinstance(result, dict) else str(result)
        except Exception as e:
            return f"Error when executing tool {name}: {e}"

    def call_tools(self, tool_calls: list, tools: set[str], session_id: str) -> list[str]:
        """Execute tool calls; mirrors the train-side call_tools name."""
        results = []
        for tool_call in tool_calls:
            name = tool_call.name
            if name not in tools:
                results.append(f"Unknown function '{name}'. Available tools: {sorted(tools)}")
                continue
            try:
                arguments = json.loads(tool_call.arguments)
            except (json.JSONDecodeError, TypeError) as e:
                results.append(f"Invalid JSON in arguments for '{name}': {e}")
                continue
            results.append(self.call(name, arguments))
        return results

    def take_user_turn(self, metadata: dict) -> list[dict] | None:
        """Pop the next scripted user turn, re-adding any held-out functions first."""
        user_turns = metadata.get("user_turns")
        if not isinstance(user_turns, list) or not user_turns:
            return None
        self._user_turn_index += 1
        for doc in self.holdout_turns.get(str(self._user_turn_index)) or []:
            schema = {"type": "function", "function": dict(doc)}
            if schema not in self.tool_schemas:
                self.tool_schemas.append(schema)
            if doc.get("name"):
                self.tools.add(doc["name"])
        return user_turns.pop(0)

    def close_all(self) -> dict[str, dict]:
        final_state = {
            class_name: {k: v for k, v in vars(instance).items() if not k.startswith("_")}
            for class_name, instance in self._instances.items()
        }
        self._instances.clear()
        return final_state

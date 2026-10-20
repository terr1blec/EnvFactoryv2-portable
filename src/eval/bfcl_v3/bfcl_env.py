"""BFCL v3 environment executor for the rollout loop."""

from __future__ import annotations

import logging
import os
from typing import Any

from src.eval.bfcl_v3.bfcl_reward import _call_string
from src.eval.bfcl_v3.checkers.multi_turn_utils import execute_multi_turn_func_call
from src.eval.bfcl_v3.constants import BFCL_EVAL_NAME, MAXIMUM_STEP_LIMIT

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))


class BfclEnvironment:
    # Upstream force-quits an entry after this many executed steps in one user turn.
    max_steps_per_user_turn = MAXIMUM_STEP_LIMIT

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
        self._instances: dict[str, Any] = {}

    def call_tools(self, tool_calls: list, tools: set[str], session_id: str) -> list[str]:
        """Execute tool calls exactly as the grader replays them.

        Upstream executes any public method of the involved classes, including a
        held-out one, and returns its error text; it does not filter by the
        advertised tool list.
        """
        results = []
        for tool_call in tool_calls:
            try:
                call = _call_string(tool_call.name, tool_call.arguments)
            except (TypeError, ValueError) as e:
                results.append(f"Error during execution: {e}")
                continue
            [result], _ = execute_multi_turn_func_call(
                [call], self.initial_config, self.class_names, self._instances, long_context=self.long_context
            )
            results.append(result)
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

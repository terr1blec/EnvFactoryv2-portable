"""SDK function tools and executed-call traces for Chat and Responses APIs."""

import json
import re
from inspect import isawaitable

from agents import FunctionTool
from agents.agent import ToolsToFinalOutputResult
from pydantic import BaseModel


_TOOL_CALL_MARKUP = re.compile(
    r"<(?:tool_calls?|[｜|]{1,2}DSML[｜|]{1,2}\s*(?:tool_calls?|calls|invoke))(?=[>\s])"
)


class NativeToolCall(BaseModel):
    name: str
    arguments: str
    call_id: str


class NativeToolParser:
    """Read SDK items, never execute function-call text from a model message."""

    @staticmethod
    def items(output) -> list:
        if isinstance(output, str) or output is None:
            return []
        items = getattr(output, "new_items", getattr(output, "output", output))
        if not isinstance(items, list):
            raise TypeError("Expected structured SDK output items")
        return [
            raw if isinstance(raw, dict) else raw.model_dump()
            for item in items
            for raw in [getattr(item, "raw_item", item)]
        ]

    def extract_tool_calls(self, output) -> list:
        return [
            NativeToolCall.model_validate(item)
            for item in self.items(output)
            if item.get("type") == "function_call"
        ]

    def is_tool_call_attempt(self, output) -> bool:
        if isinstance(output, str):
            return bool(_TOOL_CALL_MARKUP.search(output))
        return any(item.get("type") == "function_call" for item in self.items(output))

    def reconstruct_trajectory(self, output) -> list:
        if isinstance(output, str):
            raise TypeError("Expected structured SDK output items, not a text transcript")
        trajectory = []
        pending = {}
        seen = set()

        def assistant_step():
            if not trajectory or trajectory[-1]["role"] != "assistant":
                trajectory.append({"role": "assistant", "content": "", "reasoning_content": "", "tools": []})
            return trajectory[-1]

        for item in self.items(output):
            kind = item.get("type")
            if kind == "function_call":
                call = NativeToolCall.model_validate(item).model_dump()
                if call["call_id"] in seen:
                    raise ValueError(f"Duplicate native tool call id: {call['call_id']}")
                seen.add(call["call_id"])
                pending[call["call_id"]] = call["name"]
                assistant_step()["tools"].append(call)
            elif kind == "function_call_output":
                if item["call_id"] not in pending:
                    raise ValueError(f"Unmatched native tool result: {item['call_id']}")
                if not trajectory or trajectory[-1]["role"] != "tool":
                    trajectory.append({"role": "tool", "content": "", "tools": []})
                trajectory[-1]["tools"].append({
                    "name": pending.pop(item["call_id"]),
                    "call_id": item["call_id"], "result": item["output"],
                })
            elif kind == "message" and item.get("role") == "assistant":
                content = "\n".join(
                    part["text"] for part in item.get("content", [])
                    if part.get("type") == "output_text"
                )
                step = assistant_step()
                step["content"] = "\n".join(text for text in (step["content"], content) if text)
            elif kind == "reasoning":
                summary = "\n".join(part["text"] for part in item.get("summary", []) if part.get("type") == "summary_text")
                if summary:
                    step = assistant_step()
                    step["reasoning_content"] = "\n".join(text for text in (step["reasoning_content"], summary) if text)
        if pending:
            raise ValueError("Native trajectory has tool calls without results")
        # Host replay pairs results positionally, so restore call order.
        for index, step in enumerate(trajectory):
            if step["role"] != "tool":
                continue
            calls = trajectory[index - 1]["tools"]
            results = {result["call_id"]: result for result in step["tools"]}
            if set(results) != {call["call_id"] for call in calls}:
                raise ValueError("Native trajectory has an incomplete tool batch")
            step["tools"] = [results[call["call_id"]] for call in calls]
        return trajectory


def parse_tool_arguments(arguments: str | dict) -> dict:
    """Validate the same object contract for live SDK calls and host replay."""
    value = json.loads(arguments) if isinstance(arguments, str) else arguments
    if not isinstance(value, dict):
        raise ValueError("Tool arguments must be a JSON object")
    return value


def build_tools(tools: list, call_tool) -> list:
    """Bind public schemas to one session's ToolManager callback."""
    def handler(name):
        async def invoke(context, arguments):
            try:
                parse_tool_arguments(arguments)
            except (TypeError, ValueError) as exc:
                return json.dumps({"error": str(exc)})
            result = call_tool(NativeToolCall(
                name=name, arguments=arguments, call_id=context.tool_call_id,
            ))
            return await result if isawaitable(result) else result
        return invoke

    functions = []
    for tool in tools:
        if tool.get("type", "function") != "function":
            raise ValueError("Native tool adapter requires function schemas")
        fn = tool.get("function", tool)
        functions.append(FunctionTool(
            name=fn["name"], description=fn.get("description", ""),
            params_json_schema=fn.get("parameters", {"type": "object", "properties": {}}),
            on_invoke_tool=handler(fn["name"]), strict_json_schema=fn.get("strict", False),
        ))
    return functions


def pause_after_tools(context, results):
    """Give the host control after a batch for budgets, receipts and state checks."""
    return ToolsToFinalOutputResult(is_final_output=True, final_output="")

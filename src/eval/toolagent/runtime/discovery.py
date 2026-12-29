"""Adapt frozen OpenAI histories and live attempts to hierarchical discovery."""
import json

from src.tools.discovery import CALL, Discovery as ToolDiscovery, PROTOCOL
from src.utils.strict_json import parse_json


class Discovery(ToolDiscovery):
    def __init__(self, manager, task):
        super().__init__(manager.discovery_groups(task["envs"], task["business_tools"]), tools=task["tools"])


def render_history(messages, manager, task):
    history = []
    protocol = Discovery(manager, task)
    for message in messages:
        if message["role"] == "user":
            protocol.loaded.clear()
            protocol.browsed.clear()
        if message.get("tool_calls"):
            wrapped = []
            for call in message["tool_calls"]:
                function = call["function"]
                name = function["name"]
                for action, args, result in protocol.discovery_steps(name):
                    history.extend([
                        {"role": "assistant", "content": "", "tool_calls": [
                            {"type": "function", "function": {"name": action, "arguments": args}}]},
                        {"role": "tool", "name": action, "content": result},
                    ])
                args = function["arguments"]
                if isinstance(args, str):
                    args = parse_json(args)
                wrapped.append({**call, "function": {"name": CALL, "arguments": {
                    "agent_tool_name": name, "arguments": json.dumps(args, ensure_ascii=False, allow_nan=False),
                }}})
            message = {**message, "tool_calls": wrapped}
        elif message["role"] == "tool":
            message = {**message, "name": CALL}
        history.append(message)
    return history

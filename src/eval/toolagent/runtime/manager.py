"""ToolAgent evaluation's execution policy for environment failures."""

import json

from src.tools.tool_manager import ToolManager


class EvaluationToolManager(ToolManager):
    def call_tool(self, client_id, tool_name, tool_args, *, raise_execution_errors=False):
        if not raise_execution_errors:
            return super().call_tool(client_id, tool_name, tool_args)
        if "_" not in tool_name:
            return super().call_tool(client_id, tool_name, tool_args)
        server, tool = tool_name.split("_", 1)
        args = json.loads(tool_args) if isinstance(tool_args, str) else tool_args
        session = self._clients[client_id]
        bound = session.get("server")
        fn = None if (bound is not None and server.lower() != bound.lower()) else session["tools"].get(tool)
        if fn is None:
            return super().call_tool(client_id, tool_name, tool_args)
        try:
            result = fn(**args)
            return json.dumps(result, ensure_ascii=False) if isinstance(result, (dict, list)) else str(result)
        except (TypeError, ValueError) as exc:
            return f"Error calling {tool_name}: {exc}"

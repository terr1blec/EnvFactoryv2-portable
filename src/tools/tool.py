import inspect
import json
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Optional

from .tool_schema import OpenAIFunctionToolSchema, build_schema_from_fn


def tool(fn=None, *, name: Optional[str] = None):
    """Decorator to mark a method as a tool for agents.

    Can be used bare::

        @tool
        def search(self, query: str) -> str: ...

    Or with a custom name::

        @tool(name="web_search")
        def search(self, query: str) -> str: ...

    Args:
        fn: The method to decorate.
        name: Override tool name exposed to the LLM. Defaults to method name.
    """
    def decorator(func: Callable) -> Callable:
        func._is_tool = True
        func._tool_name = name or func.__name__
        return func

    if fn is not None:
        # @tool without parentheses
        return decorator(fn)
    # @tool(...) with arguments
    return decorator


class BaseTool(ABC):
    """Abstract base class for tool environments."""

    def __init__(self):
        self._tools: Dict[str, OpenAIFunctionToolSchema] = {}
        self._tool_methods: Dict[str, Callable] = {}
        self._instance_ids: List[str] = []
        self._instance_configs: Dict[str, dict] = {}

        for attr_name in dir(self):
            if attr_name.startswith("_"):
                continue
            attr = getattr(self, attr_name, None)
            if attr is None or not callable(attr):
                continue
            if not getattr(attr, "_is_tool", False):
                continue

            tool_name: str = attr._tool_name
            schema = build_schema_from_fn(attr, tool_name)
            self._tools[tool_name] = schema
            self._tool_methods[tool_name] = attr

        if not self._tools:
            raise TypeError(
                f"{type(self).__name__} has no @tool-decorated methods. "
                f"Define at least one method decorated with @tool."
            )

    @property
    def tool_schemas(self) -> List[OpenAIFunctionToolSchema]:
        """Return the list of tool schemas for all ``@tool`` methods."""
        return list(self._tools.values())

    @property
    def tool_names(self) -> List[str]:
        """Return the list of registered tool names."""
        return list(self._tools.keys())

    async def create(self, instance_id: str, config: dict):
        """Create a tool instance and load the initial config."""
        if instance_id not in self._instance_ids:
            self._instance_ids.append(instance_id)
            self._instance_configs[instance_id] = config

    async def execute(self, instance_id: str, tool_name: str, tool_args: str) -> str:
        """Execute a tool by name."""
        method = self._tool_methods.get(tool_name)
        if method is None:
            return f"Unknown tool: {tool_name}"

        args = json.loads(tool_args) if isinstance(tool_args, str) else tool_args
        result = method(**args)
        if isinstance(result, dict):
            return json.dumps(result, ensure_ascii=False)
        return str(result)

    async def release(self, instance_id: str) -> dict:
        """Release the tool instance and return the final config.

        Override in subclasses to perform custom cleanup (e.g. closing
        connections, saving state).

        Args:
            instance_id: The instance to release.

        Returns:
            The final configuration/state for this instance.
        """
        if instance_id not in self._instance_ids:
            return {}
        self._instance_ids.remove(instance_id)
        return self._instance_configs.pop(instance_id, {})

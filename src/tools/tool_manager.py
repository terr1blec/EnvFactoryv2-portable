"""Tool manager for agent tool execution."""

import importlib.util
import inspect
import json
import logging
import os
import sys
import types
import typing
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from .tool_schema import OpenAIFunctionToolSchema, build_schema_from_fn

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))


ALLOWED_TYPES = (str, int, float, bool, list, dict)
ALLOWED_UNION_TYPES = (typing.Union, types.UnionType)


class ToolManager:
    """Manage multiple tool clients."""

    def __init__(self, server_config_path: str = None) -> None:
        """Initialize tool manager from config file."""
        self._servers: Dict[str, Dict[str, Any]] = {}  # server_name -> {tool_class, tool_names, database_schema}
        self._clients: Dict[str, Dict[str, Any]] = {}   # client_id -> {instance, tools}
        self._tool_schemas: Dict[str, OpenAIFunctionToolSchema] = {}  # full_name -> schema

        if server_config_path:
            self._load_config(server_config_path)

    # ------------------------------------------------------------------
    # Construction & registration
    # ------------------------------------------------------------------

    def _load_config(self, config_path: str) -> None:
        """Load tool servers from the environment registry."""
        with open(config_path, "r", encoding="utf-8") as f:
            servers = json.load(f)

        for server_name, server_info in servers.items():
            self._register_server(
                server_name = server_name,
                server_path = server_info["path"],
            )

        logger.info(f"✅ Load {len(self._servers)} / {len(servers)} servers from {config_path}.")


    def _register_server(self, server_name: str, server_path: str) -> None:
        """Register a tool server and extract its schemas."""
        try:
            module = self._load_module(server_name, server_path)
            tool_class = self._get_tool_class(module)
            self.validate_server(tool_class)
            database_schema = self._get_database_schema(module)
            instance = tool_class({})
            tools = self._get_tools(instance)
        except Exception as e:
            logger.warning(f"❌ Fail to load server {server_name}: {e}")
            return

        self._servers[server_name] = {
            "tool_class": tool_class,
            "tool_names": list(tools.keys()),
            "database_schema": database_schema,
        }

        # Register tool schemas
        for tool_name, (schema, _) in tools.items():
            full_name = f"{server_name.lower()}_{tool_name}"
            schema.function.name = full_name
            self._tool_schemas[full_name] = schema

    # ------------------------------------------------------------------
    # Module loading
    # ------------------------------------------------------------------

    @staticmethod
    def _load_module(server_name: str, server_path: str):
        """Import a Python module from server_path."""
        spec = importlib.util.spec_from_file_location(
            f"agent_tools.{server_name}", server_path
        )
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load module from {server_path}")

        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module

    @staticmethod
    def _get_tool_class(module) -> type:
        """Get the tool class via TOOL_CLASS attribute."""
        if not hasattr(module, "TOOL_CLASS"):
            raise AttributeError(f"Module '{module.__name__}' must define TOOL_CLASS")
        return getattr(module, "TOOL_CLASS")

    @staticmethod
    def _get_database_schema(module) -> list:
        """Get the database schema via DATABASE_SCHEMA attribute."""
        if not hasattr(module, "DATABASE_SCHEMA"):
            raise AttributeError(f"Module '{module.__name__}' must define DATABASE_SCHEMA")
        return getattr(module, "DATABASE_SCHEMA")

    @staticmethod
    def _get_tools(instance) -> Dict[str, tuple]:
        """Get @tool-decorated methods and their schemas."""
        tools: Dict[str, tuple] = {}
        for name, method in inspect.getmembers(instance, predicate=inspect.ismethod):
            if getattr(method, "_is_agent_tool", False):
                schema = build_schema_from_fn(method, name)
                tools[name] = (schema, method)
        return tools

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    @staticmethod
    def _is_allowed_param_type(ann) -> bool:
        """Check whether a paramter type hint is allowed."""
        if ann is inspect.Parameter.empty:
            return False
        if ann is typing.Any:
            return False
        if ann in ALLOWED_TYPES:
            return True

        # Recursively check union types
        origin = typing.get_origin(ann)
        if origin in ALLOWED_UNION_TYPES: # Optional, Union
            non_none = [a for a in typing.get_args(ann) if a is not type(None)]
            return len(non_none) >= 1 and all(ToolManager._is_allowed_param_type(a) for a in non_none)
        if origin in (list, dict): # List, Dict
            return True
        return False

    @staticmethod
    def _validate_param_types(tool_name: str, params: list, resolved_hints: Optional[Dict[str, Any]] = None) -> List[str]:
        """Validate type hints for each parameters."""
        errors: List[str] = []
        for p in params:
            ann = resolved_hints.get(p.name, p.annotation) if resolved_hints else p.annotation
            if ann is inspect.Parameter.empty:
                errors.append(
                    f"- Tool `{tool_name}` parameter `{p.name}` has no type hint."
                )
            elif not ToolManager._is_allowed_param_type(ann):
                type_name = getattr(ann, "__name__", str(ann))
                errors.append(
                    f"- Tool `{tool_name}` parameter `{p.name}` is annotated as unallowed `{type_name}`."
                    f"Allowed: str/int/float/bool/list/dict/Optional."
                )
        return errors

    @staticmethod
    def validate_server(tool_class):
        """Validate the server by 1) Instantiate from empty dict; 2) Check type hints; 3) Build schema."""

        errors: List[str] = []

        # Instantiate from empty dict
        try:
            instance = tool_class({})
        except Exception as e:
            return [f"Cannot instantiate the tool class with an empty config `{{}}`: {e!r}"]

        for name, method in inspect.getmembers(instance, predicate=inspect.ismethod):
            if not getattr(method, "_is_agent_tool", False):
                continue

            # Resolve string annotations (handles `from __future__ import annotations`)
            try:
                resolved_hints = typing.get_type_hints(method)
            except Exception:
                resolved_hints = None

            # Check type hints
            signature = inspect.signature(method)
            params = [param for name, param in signature.parameters.items() if name != "self"]
            type_errors = ToolManager._validate_param_types(name, params, resolved_hints)
            if type_errors:
                errors.extend(type_errors)
                continue

            # Build schema from function
            try:
                schema = build_schema_from_fn(method, name)
            except Exception as e:
                errors.append(f"- Tool `{name}` cannot be loaded as an agent tool: {e}")

        if errors:
            raise ValueError("Fail to validate the implemented code:\n" + "\n".join(errors))

    # ------------------------------------------------------------------
    # Tool schemas
    # ------------------------------------------------------------------

    @property
    def servers(self) -> List[str]:
        """Registered server (environment) names."""
        return list(self._servers.keys())

    @property
    def tools(self) -> Dict[str, dict]:
        return {
            full_name: schema.model_dump(exclude_unset=True, exclude_none=True)
            for full_name, schema in self._tool_schemas.items()
        }

    @property
    def tool_schemas(self) -> List[dict]:
        return [s.model_dump(exclude_unset=True, exclude_none=True) for s in self._tool_schemas.values()]

    def filter_tools(
        self, servers: Optional[List[str]] = None, return_dict: bool = True
    ) -> List[dict] | List[OpenAIFunctionToolSchema]:
        """Filter tools by server names."""
        server_names = None if servers is None else {s.lower() for s in servers}
        schemas = [
            schema
            for full_name, schema in self._tool_schemas.items()
            if server_names is None or full_name.split("_", 1)[0] in server_names
        ]
        if return_dict:
            return [s.model_dump(exclude_unset=True, exclude_none=True) for s in schemas]
        return schemas

    # ------------------------------------------------------------------
    # Client lifecycle
    # ------------------------------------------------------------------

    def get_config_schema(self, servers: str | List[str], mode: str = "Python") -> str:
        """Get the config schema(s) for one or more servers as a combined, labeled string.

        Each server's schema is rendered as Python source code (``mode="Python"``) or JSON
        schema (``mode="JSON"``) and prefixed with a ``## <server>`` header so multiple
        environments stay distinguishable.
        """
        if isinstance(servers, str):
            servers = [servers]

        blocks = []
        for server_name in servers:
            database_schema = self._servers[server_name]["database_schema"]
            if mode == "Python":
                body = "\n\n".join(inspect.getsource(model) for model in database_schema)
            elif mode == "JSON":
                body = json.dumps(database_schema[-1].model_json_schema(), ensure_ascii=False, indent=2)
            else:
                raise ValueError(f"Unknown mode '{mode}'. Use 'Python' or 'JSON'.")
            blocks.append(f"## {server_name}\n{body}")
        return "\n\n".join(blocks)

    def validate_config(self, server_name: str, config: dict = {}) -> str:
        """Validate a config for given server."""
        try:
            config_model = self._servers[server_name]["database_schema"][-1]
            config_model(**config)
            return f"Successfully validate config for {server_name}."
        except Exception as e:
            return f"Fail to validate config for {server_name}: {e}."

    def resolve_server(self, tool_name: str) -> str:
        """Resolve a namespaced tool name (``envname_tool``) to its server key (``EnvName``)."""
        prefix = tool_name.split("_", 1)[0] # envname
        for server_name in self._servers:
            if server_name.lower() == prefix:
                return server_name
        raise KeyError(f"No registered server for tool '{tool_name}'.")

    def get_or_create_client(self, client_id: str, config: Dict = {}) -> Dict[str, Any]:
        """Get or create a client instance."""
        if client_id in self._clients:
            return self._clients[client_id]

        # Parse server name from client_id
        server_name = client_id.split("-")[0]
        server_info = self._servers[server_name]

        # Validate config
        result = self.validate_config(server_name, config)
        if not result.startswith("Successfully"):
            raise ValueError(result)

        # Create new instance
        instance = server_info["tool_class"](config)

        # Bind methods by name
        tools = {name: getattr(instance, name) for name in server_info["tool_names"]}

        session = {"instance": instance, "tools": tools}
        self._clients[client_id] = session
        return session

    def call_tool(self, client_id: str, tool_name: str, tool_args: dict | str) -> str:
        """Execute a tool."""
        # Process tool name and arguments
        server, tool = tool_name.split("_", 1)
        args = json.loads(tool_args) if isinstance(tool_args, str) else tool_args

        # Get client session
        session = self._clients[client_id]

        # Execute tool
        try:
            fn = session["tools"].get(tool)
            if fn is None:
                raise ValueError(f"Unknown tool '{tool}' for server '{server}'")

            result = fn(**args)

            if isinstance(result, dict):
                return json.dumps(result, ensure_ascii=False)
            return str(result)

        except Exception as e:
            return f"Error calling {tool_name}: {e}"

    def get_config(self, client_id: str) -> dict:
        """Get current config for given client."""
        session = self._clients.get(client_id)
        if session is None:
            return {}
        instance = session["instance"]
        if hasattr(instance, "config") and hasattr(instance.config, "model_dump"):
            return instance.config.model_dump(mode="json")
        return {}

    def close_client(self, client_id: str) -> dict:
        """Close a client and return its final config."""
        config = self.get_config(client_id)
        self._clients.pop(client_id, None)
        return config

    def close_all_clients(self) -> None:
        """Close all clients."""
        client_ids = list(self._clients.keys())
        for client_id in client_ids:
            self.close_client(client_id)

    def shutdown(self) -> None:
        """Shutdown the tool manager."""
        self.close_all_clients()

    def __del__(self):
        self.shutdown()


@lru_cache(maxsize=None)
def get_tool_manager(server_config_path: str) -> ToolManager:
    """Return a process-wide cached ToolManager for a registry path.

    Servers/schemas are static and shared; only clients are per-rollout, so a
    single manager is reused across all rollouts in a worker process.
    """
    return ToolManager(server_config_path)

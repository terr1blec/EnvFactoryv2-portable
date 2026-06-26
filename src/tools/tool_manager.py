"""Tool manager for agent tool execution."""

import importlib.util
import inspect
import json
import logging
import os
import sys
from typing import Any, Dict, List, Optional

from .tool_schema import OpenAIFunctionToolSchema, build_schema_from_fn

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))


class ToolManager:
    """Manage multiple tool clients."""

    def __init__(self, server_config_path: str = None) -> None:
        """Initialize tool manager from config file."""
        self._servers: Dict[str, Dict[str, Any]] = {}  # server_name -> {tool_class, tool_names, database_schema}
        self._clients: Dict[str, Dict[str, Any]] = {}   # client_id -> {instance, fns}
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

        for server_name, server_path in servers.items():
            self._register_server(server_name, server_path)

        logger.info(f"✅ Load {len(self._servers)} / {len(servers)} servers from {config_path}.")

    def _register_server(self, server_name: str, server_path: str) -> None:
        """Register a tool server and extract its schemas."""
        try:
            module = self._load_module(server_name, server_path)
            tool_class = self._get_tool_class(module)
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

        # Register tool schemas with full names
        for tool_name, (schema, _) in tools.items():
            full_name = f"{server_name}-{tool_name}"
            self._tool_schemas[full_name] = schema

    # ------------------------------------------------------------------
    # Module loading & introspection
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
    # Tool schemas
    # ------------------------------------------------------------------

    @property
    def tools(self) -> Dict[str, OpenAIFunctionToolSchema]:
        """Return all registered tool schemas."""
        return dict(self._tool_schemas)

    @property
    def tool_schemas(self) -> List[dict]:
        """Return all registered tool schemas as dictionaries."""
        return [s.model_dump(exclude_unset=True, exclude_none=True) for s in self._tool_schemas.values()]

    def filter_tools(self, servers: Optional[List[str]] = None) -> List[OpenAIFunctionToolSchema]:
        """Filter tools by server names."""
        if servers is None:
            return list(self._tool_schemas.values())

        result = []
        for full_name, schema in self._tool_schemas.items():
            server_name = full_name.split("-")[0]
            if server_name in servers:
                result.append(schema)
        return result

    # ------------------------------------------------------------------
    # Client lifecycle
    # ------------------------------------------------------------------

    def get_config_schema(self, server_name: str, mode: str = "Python") -> str:
        """Get a server's config schema by Python source code or JSON schema."""
        database_schema = self._servers[server_name]["database_schema"]
        if mode == "Python":
            return "\n\n".join(inspect.getsource(model) for model in database_schema)
        elif mode == "JSON":
            return json.dumps(database_schema[-1].model_json_schema(), ensure_ascii=False, indent=2)
        else:
            raise ValueError(f"Unknown mode '{mode}'. Use 'Python' or 'JSON'.")

    def validate_config(self, server_name: str, config: dict = {}) -> str:
        """Validate a config for given server."""
        try:
            config_model = self._servers[server_name]["database_schema"][-1]
            config_model(**config)
            return f"Successfully validate config for {server_name}."
        except Exception as e:
            return f"Fail to validate config for {server_name}: {e}."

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
        fns = {name: getattr(instance, name) for name in server_info["tool_names"]}

        session = {"instance": instance, "fns": fns}
        self._clients[client_id] = session
        return session

    def call_tool(self, client_id: str, tool_name: str, tool_args: dict | str) -> str:
        """Execute a tool."""
        # Process tool name and arguments
        server, name = tool_name.split("-")
        args = json.loads(tool_args) if isinstance(tool_args, str) else tool_args

        # Get client session
        session = self._clients[client_id]

        # Execute tool
        try:
            fn = session["fns"].get(name)
            if fn is None:
                raise ValueError(f"Unknown tool '{name}' for server '{server}'")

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
            return instance.config.model_dump()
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

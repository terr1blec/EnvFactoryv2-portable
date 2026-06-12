import importlib.util
import inspect
import json
import logging
import os
import sys
from typing import Any, Callable, Dict, List, Optional

from pydantic import BaseModel

from .tool_schema import OpenAIFunctionToolSchema, build_schema_from_fn

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))


class ToolManager:
    """Manages local tool modules: loading, schema extraction, and per-session execution."""

    _instance = None

    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super(ToolManager, cls).__new__(cls, *args, **kwargs)
        return cls._instance

    def __init__(self):
        if not hasattr(self, "_initialized"):
            self._initialized = False
            self.server_to_path_mapping: Dict[str, str] = {}
            self.tools: Dict[str, OpenAIFunctionToolSchema] = {}
            # Prototype state per server (shared instance + fns for schema extraction)
            self._prototypes: Dict[str, Dict[str, Any]] = {}
            # Per-session state: client_id -> {instance, fns, loaded}
            self.clients: Dict[str, Dict[str, Any]] = {}

    # ------------------------------------------------------------------
    # Module loading & tool extraction (absorbed from ToolClient)
    # ------------------------------------------------------------------

    @staticmethod
    def _find_tool_class(module) -> type:
        """Find the main tool class in a module.

        Looks for:
        1. A TOOL_CLASS attribute in the module
        2. A class that has load_scenario and save_scenario methods
        3. The first non-Pydantic BaseModel class with public methods
        """
        if hasattr(module, "TOOL_CLASS"):
            return getattr(module, "TOOL_CLASS")

        candidates = []
        for name, obj in inspect.getmembers(module, inspect.isclass):
            if obj.__module__ != module.__name__:
                continue
            if issubclass(obj, BaseModel):
                continue
            public_methods = [
                m
                for m in dir(obj)
                if not m.startswith("_")
                and callable(getattr(obj, m))
                and not isinstance(getattr(obj, m), type)
            ]
            if public_methods:
                candidates.append((name, obj))

        if not candidates:
            raise AttributeError(
                f"No suitable tool class found in {module}. "
                "Module must contain a class with public methods or define TOOL_CLASS."
            )

        for name, cls in candidates:
            if hasattr(cls, "load_scenario") and hasattr(cls, "save_scenario"):
                return cls

        return candidates[0][1]

    @staticmethod
    def _load_module(server_name: str, server_path: str):
        """Import a Python module from *server_path* and register it in sys.modules."""
        spec = importlib.util.spec_from_file_location(
            f"toolagent.tools.{server_name}", server_path
        )
        if spec is None or spec.loader is None:
            raise ImportError(f"Cannot load module from {server_path}")

        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        return module

    @staticmethod
    def _extract_tools(instance) -> Dict[str, tuple]:
        """Extract tool schemas and bound methods from a tool class instance.

        Returns:
            Dict mapping full tool name -> (schema, bound_method).
        """
        tools: Dict[str, tuple] = {}
        for name, method in inspect.getmembers(instance, predicate=inspect.ismethod):
            if name.startswith("_"):
                continue
            if name in ("load_scenario", "save_scenario"):
                continue
            schema = build_schema_from_fn(method, name)
            tools[name] = (schema, method)
        return tools

    # ------------------------------------------------------------------
    # Server registration
    # ------------------------------------------------------------------

    def register_server(self, server_name: str, server_path: str) -> None:
        """Register a tool server, extract its schemas, and cache a prototype."""
        module = self._load_module(server_name, server_path)
        tool_class = self._find_tool_class(module)
        instance = tool_class()
        tools = self._extract_tools(instance)

        self.server_to_path_mapping[server_name] = server_path
        self._prototypes[server_name] = {"instance": instance, "tools": tools}
        for tool_name, (schema, _method) in tools.items():
            full_name = f"{server_name}-{tool_name}"
            self.tools[full_name] = schema

    def init_config(self, config_path: str) -> None:
        """Initialize manager from config file."""
        if self._initialized:
            return

        with open(config_path, "r", encoding="utf-8") as f:
            config = json.load(f)

        servers = config.get("mcpServers", config.get("servers", {}))
        logger.info(f"Initializing {len(servers)} tool servers from: {config_path}...")
        for server_name, server_config in servers.items():
            self.register_server(server_name, server_config["tool_path"])

        self._initialized = True

    # ------------------------------------------------------------------
    # Schema accessors
    # ------------------------------------------------------------------

    def get_tools(self) -> Dict[str, OpenAIFunctionToolSchema]:
        """Return all registered tool schemas (name -> schema)."""
        return dict(self.tools)

    def get_tool_schemas(self) -> List[OpenAIFunctionToolSchema]:
        """Return all registered tool schemas as a list."""
        return list(self.tools.values())

    def get_tool_schemas_as_dicts(self) -> List[dict]:
        """Return all registered tool schemas as dictionaries."""
        return [s.model_dump(exclude_unset=True, exclude_none=True) for s in self.tools.values()]

    def filter_tools(self, servers: Optional[List[str]] = None) -> List[OpenAIFunctionToolSchema]:
        """Filter tools by server names."""
        if servers is None:
            return list(self.tools.values())

        result = []
        for name, schema in self.tools.items():
            server_name, _, _ = name.partition("-")
            if server_name in servers:
                result.append(schema)
        return result

    # ------------------------------------------------------------------
    # Per-session client management
    # ------------------------------------------------------------------

    def _get_or_create_session(self, client_id: str) -> Dict[str, Any]:
        """Get or create a per-session state dict for *client_id*.

        *client_id* format: ``{server_name}-{request_id}``
        Each unique client_id gets its own tool class instance.
        """
        if client_id in self.clients:
            return self.clients[client_id]

        server_name = client_id.split("-")[0]
        server_path = self.server_to_path_mapping.get(server_name)
        if server_path is None:
            raise ValueError(f"No server path registered for '{server_name}'")

        module = self._load_module(server_name, server_path)
        tool_class = self._find_tool_class(module)
        instance = tool_class()
        tools = self._extract_tools(instance)
        fns = {name: method for name, (_schema, method) in tools.items()}

        session = {
            "instance": instance,
            "fns": fns,
            "loaded": False,
        }
        self.clients[client_id] = session
        return session

    # ------------------------------------------------------------------
    # Tool execution
    # ------------------------------------------------------------------

    def call_tool(
        self, client_id: str, tool_name: str, tool_args: dict | str
    ) -> str:
        """Execute a tool with proper session handling.

        Args:
            client_id: ``{server_name}-{request_id}`` identifying the client session.
            tool_name: Full tool name ``{server_name}-{tool_func}`` or just ``{tool_func}``.
            tool_args: Arguments as dict or JSON string.
        """
        name = tool_name.split("-")[-1]
        args = json.loads(tool_args) if isinstance(tool_args, str) else tool_args
        session = self._get_or_create_session(client_id)

        if name == "load_scenario" and session["loaded"]:
            return "Already loaded scenario, skipping load."

        try:
            if name == "load_scenario":
                result = session["instance"].load_scenario(args)
                session["loaded"] = True
            elif name == "save_scenario":
                result = json.dumps(session["instance"].save_scenario(), ensure_ascii=False)
            else:
                fn = session["fns"].get(name)
                if fn is None:
                    raise ValueError(f"Unknown tool '{name}' in session '{client_id}'")
                result = fn(**args)
                if isinstance(result, dict):
                    return json.dumps(result, ensure_ascii=False)
                return str(result)
            return result
        except TimeoutError:
            return f"The {tool_name} timed out."
        except Exception as exc:
            return f"The {tool_name} error: {exc}."

    def load_scenario(self, client_id: str, scenario: dict) -> str:
        """Load scenario for a specific client."""
        session = self._get_or_create_session(client_id)
        session["instance"].load_scenario(scenario)
        session["loaded"] = True
        return "Scenario loaded successfully."

    def save_scenario(self, client_id: str) -> dict:
        """Save scenario for a specific client."""
        session = self._get_or_create_session(client_id)
        return session["instance"].save_scenario()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def close_client(self, client_id: str) -> None:
        """Close a specific client by client_id."""
        session = self.clients.pop(client_id, None)
        if session:
            session["instance"] = None
            session["fns"].clear()

    def save_and_close_clients(self, client_ids: List[str]) -> Dict[str, Any]:
        """Save scenarios and close clients."""
        results = {}
        for client_id in client_ids:
            server_name = client_id.split("-")[0]
            try:
                result = self.call_tool(client_id, f"{server_name}-save_scenario", {})
            except Exception as e:
                logger.info(f"Error saving scenario for {server_name}: {e}")
                result = str(e)
            try:
                self.close_client(client_id)
            except Exception:
                pass
            results[server_name] = result
        return results

    def close_all_clients(self) -> None:
        """Close all clients."""
        clients = list(self.clients.values())
        self.clients.clear()
        for session in clients:
            try:
                session["instance"] = None
                session["fns"].clear()
            except Exception:
                pass

    def shutdown(self) -> None:
        """Shutdown the tool manager."""
        self.close_all_clients()

    def __del__(self):
        self.shutdown()

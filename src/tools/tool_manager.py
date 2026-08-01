"""Tool manager for agent tool execution."""

import inspect
import json
import logging
import os
from functools import lru_cache
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from .tool_schema import OpenAIFunctionToolSchema
from .tool_validation import validate_env_file

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))


class ToolManager:
    """Manage multiple tool clients."""

    def __init__(self, server_config_path: str = None, check_behavior: bool = True) -> None:
        """Initialize tool manager from config file.

        `check_behavior` runs the same behavioral gate as EnvGen (round-trip /
        determinism) at registration; set False to register on structural checks only.
        """
        self._servers: Dict[str, Dict[str, Any]] = {}  # server_name -> {tool_class, tool_names, database_schema}
        self._clients: Dict[str, Dict[str, Any]] = {}   # client_id -> {instance, tools}
        self._tool_schemas: Dict[str, OpenAIFunctionToolSchema] = {}  # full_name -> schema
        self._check_behavior = check_behavior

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
            self.register_server(
                server_name = server_name,
                server_path = server_info["path"],
            )

        logger.info(f"✅ Load {len(self._servers)} / {len(servers)} servers from {config_path}.")


    def register_server(self, server_name: str, server_path: str) -> bool:
        """Register a tool server."""
        try:
            result = validate_env_file(server_name, server_path, check_behavior=self._check_behavior)
        except Exception as e:
            logger.warning(f"❌ Fail to load server {server_name}: {e}")
            return False

        if server_name in self._servers:
            self.unregister_server(server_name)

        self._servers[server_name] = {
            "tool_class": result.tool_class,
            "tool_names": list(result.tools.keys()),
            "database_schema": result.database_schema,
        }

        # Register tool schemas
        for tool_name, schema in result.tools.items():
            prefix = f"{server_name.lower()}_"
            full_name = tool_name if tool_name.lower().startswith(prefix) else f"{prefix}{tool_name}"
            schema.function.name = full_name
            self._tool_schemas[full_name] = schema
        return True

    def unregister_server(self, server_name: str) -> bool:
        """Remove a registered server with its tool schemas and live clients; return whether it existed."""
        if server_name not in self._servers:
            return False

        # Close any live clients belonging to this server (client_id -> "server-...").
        stale_clients = [cid for cid in self._clients if self._client_server(cid) == server_name]
        for client_id in stale_clients:
            self.close_client(client_id)

        # Drop the server's namespaced tool schemas.
        prefix = server_name.lower()
        stale_schemas = [name for name in self._tool_schemas if name.split("_", 1)[0] == prefix]
        for full_name in stale_schemas:
            self._tool_schemas.pop(full_name, None)

        self._servers.pop(server_name, None)
        return True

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

    def _client_server(self, client_id: str) -> str:
        """Server a ``<server>-<session>`` client id belongs to."""
        for server_name in self._servers:
            if client_id.startswith(f"{server_name}-"):
                return server_name
        return client_id.split("-")[0]

    def get_or_create_client(self, client_id: str, config: Dict = {}) -> Dict[str, Any]:
        """Get or create a client instance."""
        if client_id in self._clients:
            return self._clients[client_id]

        # Parse server name from client_id
        server_name = self._client_server(client_id)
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
        # Validate tool name and arguments
        if "_" not in tool_name:
            return f"Error calling {tool_name}: unknown tool. Tools are namespaced as '<server>_<tool>'."
        server, tool = tool_name.split("_", 1)
        try:
            args = json.loads(tool_args) if isinstance(tool_args, str) else tool_args
        except (json.JSONDecodeError, TypeError) as e:
            return f"Error calling {tool_name}: invalid arguments ({e})."

        # Get client session
        session = self._clients[client_id]
        fn = session["tools"].get(tool)
        if fn is None:
            available = [f"{server.lower()}_{name}" for name in session["tools"]]
            return f"Error calling {tool_name}: unknown tool for environment {server}. Available tools: {available}"

        # Execute tool
        try:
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
        config = getattr(session["instance"], "config", None)
        if isinstance(config, BaseModel):
            return BaseModel.model_dump(config, mode="json")
        if hasattr(config, "model_dump"):
            return config.model_dump(mode="json")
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

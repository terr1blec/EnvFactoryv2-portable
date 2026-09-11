"""Tool manager for agent tool execution."""

from copy import deepcopy
import inspect
import json
import logging
import os
import re
from functools import lru_cache
from typing import Any, Dict, List, Optional

from pydantic import BaseModel

from .tool_schema import OpenAIFunctionToolSchema
from .tool_validation import validate_env_file

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

# The built-in world clock; every environment clock follows it when a world author sets it
CLOCK_ENV = "Clock"
# Seed/Advance-only state authoring; hidden from the Solve agent
AUTHOR_ENV = "Author"

_AUTHOR_KEY_FIELDS = ("id", "mid", "lot_id")
_NON_RECORD_TABLES = frozenset(
    {"current_time", "current_date", "id_counters", "counters", "next_ids"}
)
_AUTHOR_UPDATE_ONLY = frozenset({
    "custom_fields", "labels", "skill_catalog", "lead_statuses", "call_outcomes",
})
_AUTHOR_UPDATE_ONLY_SUFFIXES = ("_statuses", "_outcomes", "_types")


def _bump_id_counters(env_state: dict, table: str, row_id: str) -> None:
    """Push every id counter named after ``table`` past ``row_id``'s numeric suffix so user tools never reuse it."""
    match = re.search(r"(\d+)$", row_id)
    if not match:
        return
    floor = int(match.group(1)) + 1
    singular = table[:-3] + "y" if table.endswith("ies") else table.rstrip("s")

    def bump(holder: dict, key: str) -> None:
        value = holder.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and singular in key.lower():
            holder[key] = max(value, floor)

    for key, value in env_state.items():
        if isinstance(value, dict) and value and all(isinstance(v, int) for v in value.values()):
            for sub in list(value):
                bump(value, sub)
        else:
            bump(env_state, key)


def _record_table_kind(name: str, value: Any) -> str | None:
    """Return ``dict`` or ``list`` when ``value`` is a table of row objects."""
    if name in _NON_RECORD_TABLES or name.startswith("next_"):
        return None
    if isinstance(value, dict):
        if not value or all(isinstance(item, dict) for item in value.values()):
            return "dict"
        return None
    if isinstance(value, list):
        if not value or all(isinstance(item, dict) for item in value):
            return "list"
        return None
    return None



class ToolManager:
    """Manage multiple tool clients."""

    def __init__(
        self,
        server_config_path: str = None,
        check_determinism: bool = True,
        builtin_config_path: str = "configs/environment_builtin_config.json",
    ) -> None:
        """Initialize tool manager from config file."""
        self._servers: Dict[str, Dict[str, Any]] = {}  # server_name -> {tool_class, tool_names, database_schema, module}
        self._clients: Dict[str, Dict[str, Any]] = {}   # client_id -> {instance, tools}
        self._tool_schemas: Dict[str, OpenAIFunctionToolSchema] = {}  # full_name -> schema
        self._builtin_servers: List[str] = []  # Registered from environment_builtin_config.json, hidden from the planners
        self._check_determinism = check_determinism

        if server_config_path:
            self._load_config(server_config_path)

        # Registered last so the always-on tools render after the task's own environments
        if builtin_config_path:
            self._load_config(builtin_config_path, hidden=True)

    # ------------------------------------------------------------------
    # Construction & registration
    # ------------------------------------------------------------------

    def _load_config(self, config_path: str, *, hidden: bool = False) -> None:
        """Load tool servers from an environment registry file.

        `hidden` marks every server this call registers as builtin: provisioned for every
        task like any other server, but left out of `servers` so planners never see or bind to it.
        """
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                servers = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError) as e:
            if hidden:
                logger.warning(f"⚠️ Builtin registry {config_path} unavailable ({e}); no builtin servers loaded.")
                return
            raise

        loaded = 0
        for server_name, server_info in servers.items():
            ok = self.register_server(
                server_name = server_name,
                server_path = server_info["path"],
            )
            if ok:
                loaded += 1
                if hidden:
                    self._builtin_servers.append(server_name)

        kind = "builtin " if hidden else ""
        logger.info(f"✅ Load {loaded} / {len(servers)} {kind}server(s) from {config_path}.")

    def register_server(self, server_name: str, server_path: str) -> bool:
        """Register a tool server."""
        try:
            result = validate_env_file(server_name, server_path, check_determinism=self._check_determinism)
        except Exception as e:
            logger.warning(f"❌ Fail to load server {server_name}: {e}")
            return False

        if server_name in self._servers:
            self.unregister_server(server_name)

        self._servers[server_name] = {
            "tool_class": result.tool_class,
            "tool_names": list(result.tools.keys()),
            "database_schema": result.database_schema,
            "module": result.module,
            "path": str(server_path),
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
        """Registered environment names the planners may bind to, excluding the built-ins."""
        return [name for name in self._servers if name not in self._builtin_servers]

    @property
    def builtin_servers(self) -> List[str]:
        """Servers registered from code and provisioned for every task."""
        return list(self._builtin_servers)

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
                domains = self._value_domains(server_name)
                if domains:
                    body += (
                        "\n\n# Module constants (reference values; enforcement depends"
                        " on field declarations or explicit tool contracts)\n" + domains
                    )
            elif mode == "JSON":
                body = json.dumps(database_schema[-1].model_json_schema(), ensure_ascii=False, indent=2)
            else:
                raise ValueError(f"Unknown mode '{mode}'. Use 'Python' or 'JSON'.")
            blocks.append(f"## {server_name}\n{body}")
        return "\n\n".join(blocks)

    def _value_domains(self, server_name: str, max_chars: int = 2000) -> str:
        """Render a server module's ALL-CAPS string collections as reference constants."""
        lines = []
        for name, value in vars(self._servers[server_name]["module"]).items():
            if name.startswith("__"):
                continue
            exposed = name[1:] if name.startswith("_") else name
            if not exposed.isupper():
                continue
            if not isinstance(value, (list, tuple)) or not value:
                continue
            if not all(isinstance(item, str) for item in value):
                continue
            rendered = f"{name} = {list(value)!r}"
            if len(rendered) <= max_chars:
                lines.append(rendered)
        return "\n".join(lines)

    def validate_config(
        self,
        server_name: str,
        config: dict = {},
        *,
        forbid_extra: bool = False,
    ) -> str:
        """Validate a config for given server."""
        try:
            config_model = self._servers[server_name]["database_schema"][-1]
            config_model.model_validate(
                config,
                extra="forbid" if forbid_extra else None,
            )
            return f"Successfully validate config for {server_name}."
        except Exception as e:
            return f"Fail to validate config for {server_name}: {e}."

    def canonicalize_config(self, server_name: str, config: dict) -> dict:
        """Round-trip one environment state through its authoritative model."""
        config_model = self._servers[server_name]["database_schema"][-1]
        return config_model.model_validate(
            config,
            extra="forbid",
        ).model_dump(mode="json")

    def default_world(self, server_name: str) -> dict:
        """The environment's built-in opening state, including rows filled in ``__init__``."""
        instance = self._servers[server_name]["tool_class"]({})
        config = instance.config
        if isinstance(config, BaseModel):
            return BaseModel.model_dump(config, mode="json")
        return config.model_dump(mode="json")

    def is_author_tool(self, tool_name: str) -> bool:
        """True when ``tool_name`` belongs to the authoring builtin."""
        try:
            return self.resolve_server(tool_name) == AUTHOR_ENV
        except KeyError:
            return False

    def record_tables(self, env_state: dict) -> list[str]:
        """Top-level tables that hold records (list or dict of row objects)."""
        return [name for name, value in env_state.items() if _record_table_kind(name, value)]

    def authoring_policy(self, server_name: str) -> dict:
        """Explicit module-owned permissions; legacy modules are read-only to authors."""
        policy = getattr(self._servers[server_name]["module"], "AUTHORING_POLICY", None)
        return deepcopy(policy) if policy is not None else {"seed": [], "advance": []}

    def validate_authoring(self, server_name: str, before: dict, after: dict, mode: str) -> None:
        """Optional pure domain invariant hook, in addition to full schema validation."""
        hook = getattr(self._servers[server_name]["module"], "validate_authoring", None)
        if hook is not None:
            hook(deepcopy(before), deepcopy(after), mode)

    def apply_author_upsert(self, state: dict, arguments: dict | str) -> str:
        """Insert or replace one row in ``state[env][table]`` and canonicalize.

        Legacy checkpoint replay only. New authoring uses WorldAuthor.
        ``state`` is mutated in place on success.
        """
        try:
            args = json.loads(arguments) if isinstance(arguments, str) else dict(arguments or {})
        except (json.JSONDecodeError, TypeError) as e:
            return f"Error calling author_upsert_row: invalid arguments ({e})."

        env = str(args.get("env") or "").strip()
        table = str(args.get("table") or "").strip()
        row_id = str(args.get("id") or "").strip()
        record = args.get("record")
        if isinstance(record, str):
            try:
                record = json.loads(record)
            except (json.JSONDecodeError, TypeError) as e:
                return f"Error calling author_upsert_row: record is not JSON ({e})."

        bound = [name for name in state if name not in {CLOCK_ENV, AUTHOR_ENV}]
        if env and env not in state:
            match = next((name for name in bound if name.lower() == env.lower()), None)
            if match:
                env = match
        if not env or env not in state or env in {CLOCK_ENV, AUTHOR_ENV}:
            return (
                f"Error calling author_upsert_row: env {env!r} is not a bound environment. "
                f"Bound environments: {bound}."
            )
        if not table or not row_id:
            return "Error calling author_upsert_row: both table and id are required."
        if "probe" in table.lower() or "probe" in row_id.lower() or table.startswith("zz_"):
            available = self.record_tables(state[env]) if env in state else []
            return (
                "Error calling author_upsert_row: do not probe with dummy rows. "
                f"Write the real fact into an existing table. Record tables: {available}."
            )
        if not isinstance(record, dict) or not record:
            return "Error calling author_upsert_row: record must be a non-empty JSON object."

        for field in _AUTHOR_KEY_FIELDS:
            if field in record and str(record[field]) != row_id:
                return (
                    f"Error calling author_upsert_row: record.{field} ({record[field]!r}) "
                    f"must equal id ({row_id!r})."
                )
            if field in record:
                break

        candidate = deepcopy(state[env])
        if table not in candidate:
            available = self.record_tables(candidate)
            return (
                f"Error calling author_upsert_row: {env} has no table {table!r}. "
                f"Record tables: {available}."
            )
        kind = _record_table_kind(table, candidate[table])
        if kind is None:
            available = self.record_tables(candidate)
            return (
                f"Error calling author_upsert_row: {table!r} is not a record table. "
                f"Record tables: {available}."
            )

        catalog = table in _AUTHOR_UPDATE_ONLY or table.endswith(_AUTHOR_UPDATE_ONLY_SUFFIXES)
        existed = False
        if kind == "dict":
            rows = dict(candidate[table])
            existed = row_id in rows
            if catalog and not existed:
                return (
                    f"Error calling author_upsert_row: {table!r} is a catalog; "
                    f"update an existing id, do not invent a new key. "
                    f"Existing ids: {list(rows)[:12]}."
                )
            rows[row_id] = record
            candidate[table] = rows
            if not existed:
                _bump_id_counters(candidate, table, row_id)
        else:
            rows = [dict(row) if isinstance(row, dict) else row for row in candidate[table]]
            index = next(
                (
                    i for i, row in enumerate(rows)
                    if isinstance(row, dict) and any(
                        str(row.get(field)) == row_id for field in _AUTHOR_KEY_FIELDS
                    )
                ),
                None,
            )
            if index is None:
                rows.append(record)
                _bump_id_counters(candidate, table, row_id)
            else:
                existed = True
                rows[index] = record
            candidate[table] = rows

        try:
            state[env] = self.canonicalize_config(env, candidate)
        except Exception as e:
            return f"Error calling author_upsert_row: schema rejected the row ({e})."

        return json.dumps(
            {
                "env": env,
                "table": table,
                "id": row_id,
                "status": "updated" if existed else "created",
            },
            ensure_ascii=False,
        )

    def advance_state(self, server_name: str, state: dict, new_time: str) -> dict:
        """Move a server's saved state to `new_time`.

        Environment hooks may apply time-driven side effects. Otherwise the top-level
        clock fields (``current_time``, date-only ``current_date``) are synchronized
        without inventing domain events.
        """
        module = self._servers[server_name]["module"]
        advance_fn = getattr(module, "advance", None)
        if advance_fn is not None:
            return advance_fn(state, new_time)
        result = deepcopy(state)
        for clock_field in ("current_time", "current_date"):
            current = result.get(clock_field)
            if isinstance(current, str):
                result[clock_field] = new_time.split("T", 1)[0] if "T" not in current else new_time
        return self.canonicalize_config(server_name, result)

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
        client_ids = list(getattr(self, "_clients", {}))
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

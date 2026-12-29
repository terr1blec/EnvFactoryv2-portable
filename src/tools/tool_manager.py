"""Tool manager for agent tool execution."""

from contextlib import contextmanager
from copy import deepcopy
from collections import OrderedDict
import ast
import ctypes
import hashlib
import inspect
import json
import logging
import os
import re
import signal
import symtable
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, get_args

from pydantic import BaseModel
from src.utils.data_root import resolve_data_path

from .tool_schema import (OpenAIFunctionToolSchema, build_schema_from_fn,
                          SCHEMA_EXPORTER_VERSION, validate_schema_exporter_version)
from .tool_validation import release_module, validate_env_file

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

# Reserved generation helpers; the host advances business-environment clocks.
CLOCK_ENV = "Clock"
# State authoring for generation; never a public task tool.
AUTHOR_ENV = "Author"
BUILTIN_ENVS = frozenset({AUTHOR_ENV, CLOCK_ENV})
_BUILTINS_DIR = Path(__file__).resolve().parent / "builtins"
_DEFAULT_BUILTINS: Any = object()

def _snapshot_sources(envs: dict, base_path: Path | None = None, *, require_hash: bool = True) -> list:
    """Capture sources before import; recorded hashes are always verified."""
    if not isinstance(envs, dict) or not envs:
        raise ValueError("Snapshot envs must be a nonempty mapping of environment bindings.")
    sources, names = [], set()
    for name, binding in envs.items():
        if not isinstance(name, str) or not ENVIRONMENT_NAME.fullmatch(name) or name.lower() in names:
            raise ValueError(f"Invalid or duplicate snapshot environment name: {name!r}")
        names.add(name.lower())
        if not isinstance(binding, dict):
            raise ValueError(f"{name} snapshot binding must contain path and sha256.")
        path, digest = binding.get("path"), binding.get("sha256")
        if (not isinstance(path, str) or not path.strip()
                or (digest is None and require_hash)
                or (digest is not None and (not isinstance(digest, str)
                    or not re.fullmatch(r"[0-9a-fA-F]{64}", digest)))):
            raise ValueError(f"{name} snapshot binding must contain path and a SHA-256 hash.")
        resolved = str((base_path / path if base_path is not None else Path(resolve_data_path(path))).resolve())
        source = Path(resolved).read_bytes()
        actual = hashlib.sha256(source).hexdigest()
        if digest is not None and actual != digest.lower():
            raise ValueError(f"{name} snapshot SHA-256 mismatch: {resolved}")
        sources.append((name, resolved, actual, source))
    return sorted(sources, key=lambda item: item[0])


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 15] + " ...(truncated)"


_ALIAS_BASES = {"Literal", "Optional", "Union", "Annotated", "List", "Dict", "Tuple", "Set", "list", "dict", "tuple", "set", "frozenset"}


TOOL_CALL_TIMEOUT = 20.0 # Seconds; a generated tool that loops would otherwise freeze the event loop


class ToolCallTimeout(BaseException):
    """Raised inside a tool that overran its deadline; a BaseException so `except Exception` cannot swallow it."""


@contextmanager
def _thread_deadline(seconds: float):
    """Raise ToolCallTimeout in a worker thread after `seconds`, where no signal can reach it."""
    thread_id, lock, state = threading.get_ident(), threading.Lock(), {"done": False}

    def interrupt():
        with lock:
            if not state["done"]:
                ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(thread_id), ctypes.py_object(ToolCallTimeout))

    timer = threading.Timer(seconds, interrupt)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        with lock:
            state["done"] = True
        timer.cancel()


@contextmanager
def _tool_deadline(seconds: float):
    """Interrupt a tool call after `seconds`: a signal on the main thread, an async exception elsewhere."""
    if threading.current_thread() is not threading.main_thread() or not hasattr(signal, "setitimer"):
        with _thread_deadline(seconds):
            yield
        return

    def handle_timeout(_signum, _frame):
        raise ToolCallTimeout

    previous_handler = signal.signal(signal.SIGALRM, handle_timeout)
    previous_timer = signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, *previous_timer)
        signal.signal(signal.SIGALRM, previous_handler)


class ToolManager:
    """Manage multiple tool clients."""

    def __init__(
        self,
        server_config_path: str = None,
        check_determinism: bool = True,
        builtin_config_path: Optional[str] = _DEFAULT_BUILTINS,
        require_snapshot_hashes: bool = False,
        server_names: Optional[set[str] | list[str]] = None,
    ) -> None:
        """Initialize tool manager from config file."""
        self._servers: Dict[str, Dict[str, Any]] = {}  # server_name -> {tool_class, tool_names, database_schema, module}
        self._clients: Dict[str, Dict[str, Any]] = {}   # client_id -> {instance, tools}
        self._tool_schemas: Dict[str, OpenAIFunctionToolSchema] = {}  # full_name -> schema
        self._versioned_tool_schemas = {}
        self._builtin_servers: List[str] = []  # Registered from src/tools/builtins, hidden from the planners
        self._check_determinism = check_determinism
        self._require_snapshot_hashes = require_snapshot_hashes

        bundled = self._load_config(server_config_path, server_names=server_names) if server_config_path else False

        # Registered last so the always-on tools render after the task's own environments
        if not bundled:
            if builtin_config_path is _DEFAULT_BUILTINS:
                self._register_builtin_servers()
            elif builtin_config_path:
                self._load_config(builtin_config_path, hidden=True)

    # ------------------------------------------------------------------
    # Construction & registration
    # ------------------------------------------------------------------

    def _register_builtin_servers(self) -> None:
        """Register host built-in tool servers directly from src/tools/builtins."""
        for name in (AUTHOR_ENV, CLOCK_ENV):
            path = _BUILTINS_DIR / f"{name}.py"
            if self.register_server(server_name=name, server_path=str(path)) and name not in self._builtin_servers:
                self._builtin_servers.append(name)

    def _load_config(
        self, config_path: str, *, hidden: bool = False,
        server_names: Optional[set[str] | list[str]] = None,
    ) -> bool:
        """Load tool servers from an environment registry file.

        `hidden` marks every server this call registers as builtin: provisioned for every
        task like any other server, but left out of `servers` so planners never see or bind to it.
        `server_names` filters exact normal-registry keys only; None loads all and an empty
        scope loads none. Hidden builtins and complete frozen bundles are never filtered.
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
        bundled = "environment_bindings" in servers
        frozen = {}
        if bundled:
            servers = servers["environment_bindings"]
            frozen = {name: (path, source) for name, path, _, source
                      in _snapshot_sources(servers, Path(config_path).parent,
                                           require_hash=self._require_snapshot_hashes)}
        elif not hidden and server_names is not None:
            allowed = set(server_names)
            servers = {name: info for name, info in servers.items() if name in allowed}
        for server_name, server_info in servers.items():
            path = server_info["path"]
            if bundled:
                path = frozen[server_name][0]
            source_code = frozen[server_name][1] if bundled else None
            if not bundled and not hidden and "code_sha256" in server_info:
                try:
                    digest = server_info["code_sha256"]
                    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                        raise ValueError("Invalid declared source SHA-256")
                    resolved_path = resolve_data_path(path)
                    source_code = Path(resolved_path).read_bytes()
                    if hashlib.sha256(source_code).hexdigest() != digest.lower():
                        raise ValueError("Declared source SHA-256 mismatch")
                    path = resolved_path
                except (OSError, TypeError, ValueError) as exc:
                    logger.warning(f"❌ Fail to load server {server_name}: {exc}")
                    continue
            ok = self.register_server(
                server_name = server_name,
                server_path = path,
                source_code = source_code,
            )
            if ok:
                if bundled:
                    self._servers[server_name]["source_path"] = server_info["source_path"]
                loaded += 1
                if hidden or server_name.lower() in {name.lower() for name in BUILTIN_ENVS}:
                    self._builtin_servers.append(server_name)
            elif bundled:
                self.shutdown()
                raise ValueError(f"Cannot load frozen environment {server_name}: {path}")

        kind = "builtin " if hidden else ""
        logger.info(f"✅ Load {loaded} / {len(servers)} {kind}server(s) from {config_path}.")
        return bundled

    def register_server(self, server_name: str, server_path: str, *, source_code: bytes | None = None) -> bool:
        """Register a tool server."""
        try:
            result = validate_env_file(server_name, server_path, check_determinism=self._check_determinism,
                                       source_code=source_code)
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
            "source_code": result.source_code,
        }

        # Register tool schemas
        for tool_name, schema in result.tools.items():
            prefix = f"{server_name.lower()}_"
            full_name = tool_name if tool_name.lower().startswith(prefix) else f"{prefix}{tool_name}"
            schema.function.name = full_name
            self._tool_schemas[full_name] = schema
        self._versioned_tool_schemas.clear()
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

        self._versioned_tool_schemas.clear()
        release_module((self._servers.pop(server_name, None) or {}).get("module"))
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
        """Public task tools; generation helpers require an explicit filter."""
        return {
            schema.function.name: schema.model_dump(exclude_unset=True, exclude_none=True)
            for schema in self.filter_tools(return_dict=False)
        }

    @property
    def tool_schemas(self) -> List[dict]:
        return self.filter_tools()

    def filter_tools(
        self, servers: Optional[List[str]] = None, return_dict: bool = True,
        *, exporter_version: int = SCHEMA_EXPORTER_VERSION,
    ) -> List[dict] | List[OpenAIFunctionToolSchema]:
        """Return public tools by default, or explicitly requested servers (including builtins)."""
        exporter_version = validate_schema_exporter_version(exporter_version)
        if exporter_version == SCHEMA_EXPORTER_VERSION:
            versioned = self._tool_schemas
        else:
            if exporter_version not in self._versioned_tool_schemas:
                schemas = {}
                for server, info in self._servers.items():
                    instance = info["tool_class"]({})
                    prefix = f"{server.lower()}_"
                    for name in info["tool_names"]:
                        full_name = name if name.lower().startswith(prefix) else prefix + name
                        schemas[full_name] = build_schema_from_fn(
                            getattr(instance, name), full_name, exporter_version=exporter_version,
                        )
                self._versioned_tool_schemas[exporter_version] = schemas
            versioned = self._versioned_tool_schemas[exporter_version]
        server_names = {s.lower() for s in (self.servers if servers is None else servers)}
        # Servers in snapshot-binding (sorted name) order, so a reloaded task hashes the same tool list
        rank = {name.lower(): name for name in self._servers}
        schemas = [
            schema
            for full_name, schema in sorted(
                versioned.items(), key=lambda item: rank.get(item[0].split("_", 1)[0], ""),
            )
            if full_name.split("_", 1)[0] in server_names
        ]
        if return_dict:
            return [s.model_dump(exclude_unset=True, exclude_none=True) for s in schemas]
        return schemas

    # ------------------------------------------------------------------
    # Client lifecycle
    # ------------------------------------------------------------------

    def discovery_groups(self, environments, tools):
        """Group a frozen menu by the server that will execute each call."""
        groups = {name: [] for name in environments}
        for schema in tools:
            groups[self.resolve_server(schema["function"]["name"])].append(schema)
        return groups

    def _model_source(self, server_name: str, model: type[BaseModel]) -> str:
        """Return Python source for a schema model, supporting dynamically created models."""
        try:
            return inspect.getsource(model)
        except (OSError, TypeError):
            pass
        source_bytes = self._servers.get(server_name, {}).get("source_code")
        if source_bytes:
            try:
                source = source_bytes.decode("utf-8")
                tree = ast.parse(source)
            except (SyntaxError, UnicodeDecodeError):
                tree = None
                source = ""
            if tree is not None:
                for node in tree.body:
                    names: List[str] = []
                    if isinstance(node, ast.Assign):
                        names = [t.id for t in node.targets if isinstance(t, ast.Name)]
                    elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                        names = [node.target.id]
                    if model.__name__ in names:
                        segment = ast.get_source_segment(source, node)
                        if segment:
                            return segment
        lines = [f"class {model.__name__}(BaseModel):"]
        if model.__doc__:
            lines.append(f"    {model.__doc__!r}")
        for field_name, field_info in model.model_fields.items():
            ann = getattr(field_info.annotation, "__name__", None) or repr(field_info.annotation)
            parts = []
            if not field_info.is_required():
                factory = getattr(field_info, "default_factory", None)
                if factory is not None:
                    parts.append(f"default_factory={getattr(factory, '__name__', repr(factory))}")
                else:
                    parts.append(f"default={field_info.default!r}")
            if field_info.alias and field_info.alias != field_name:
                parts.append(f"alias={field_info.alias!r}")
            if field_info.description:
                parts.append(f"description={field_info.description!r}")
            for constraint in getattr(field_info, "metadata", ()) or ():
                for name in ("gt", "ge", "lt", "le", "multiple_of", "min_length", "max_length", "pattern"):
                    value = getattr(constraint, name, None)
                    if value is not None:
                        parts.append(f"{name}={value!r}")
            rhs = f" = Field({', '.join(parts)})" if parts else ""
            lines.append(f"    {field_name}: {ann}{rhs}")
        return "\n".join(lines)

    def get_config_schema(self, servers: str | List[str]) -> str:
        """Render the database models of one or more servers as labeled Python source.

        Source keeps defaults, default factories and validators that a JSON schema drops; each
        server is prefixed with a ``## <server>`` header, followed by its reference constants.
        """
        if isinstance(servers, str):
            servers = [servers]

        blocks = []
        for server_name in servers:
            database_schema = self._servers[server_name]["database_schema"]
            models, seen, rendered = [], set(), set()

            def include(annotation):
                if isinstance(annotation, type) and issubclass(annotation, BaseModel):
                    if annotation in seen:
                        return
                    seen.add(annotation)
                    for field in annotation.model_fields.values():
                        include(field.annotation)
                    origin = annotation.__pydantic_generic_metadata__.get("origin") or annotation
                    if origin not in rendered:
                        rendered.add(origin)
                        models.append(origin)
                else:
                    for argument in get_args(annotation):
                        include(argument)

            for model in database_schema:
                include(model)
            body = "\n\n".join(self._model_source(server_name, model) for model in models)
            if aliases := self._type_aliases(server_name, body):
                body = "# Value domains the models name (module type aliases)\n" + aliases + "\n\n" + body
            domains = self._value_domains(server_name)
            if domains:
                body += (
                    "\n\n# Module constants (reference values; enforcement depends"
                    " on field declarations or explicit tool contracts)\n" + domains
                )
            blocks.append(f"## {server_name}\n{body}")
        return "\n\n".join(blocks)

    def seed_context(self, servers: List[str], max_chars: int = 6000) -> str:
        """Per server, the authoring-hook source and the default world's reference data a Seed author must match."""
        blocks = []
        for name in servers:
            hook = self._hook_source(name, max_chars)
            reference = self._reference_data(name, max_chars)
            if hook or reference:
                blocks.append(f"## {name}\n" + "\n\n".join(filter(None, (
                    f"Domain invariants and storage key builders (source):\n{hook}" if hook else "",
                    f"Default reference data (the keys the tools read; reuse them):\n{reference}" if reference else "",
                ))))
        return "\n\n".join(blocks)

    def _hook_source(self, server_name: str, max_chars: int) -> str:
        """Bound hook/helper prose while preserving complete referenced constant definitions."""
        try:
            source = self._servers[server_name]["source_code"].decode("utf-8")
            tree = ast.parse(source)
            symbols = symtable.symtable(source, server_name, "exec")
        except (KeyError, SyntaxError, UnicodeDecodeError):
            return ""
        top, function_scopes = {}, {scope.get_name(): scope for scope in symbols.get_children()
                                    if scope.get_type() == "function"}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                top[node.name] = node
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        top[target.id] = node
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.value is not None:
                    top[node.target.id] = node

        def globals_read(scope):
            names = {symbol.get_name() for symbol in scope.get_symbols()
                     if symbol.is_global() and symbol.is_referenced()}
            for child in scope.get_children():
                names.update(globals_read(child))
            return names

        def dependencies(name):
            node = top[name]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                definition_values = [*node.args.defaults, *node.args.kw_defaults, *node.decorator_list]
                definition_names = {item.id for value in definition_values if value is not None
                                    for item in ast.walk(value)
                                    if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load)}
                return (globals_read(function_scopes[name]) | definition_names) & top.keys()
            return {item.id for item in ast.walk(node.value)
                    if isinstance(item, ast.Name) and isinstance(item.ctx, ast.Load)} & top.keys()

        pending, seen, constant_dependencies = [
            name for name in ("validate_authoring", "validate_state") if name in top
        ], set(), set()
        while pending:
            name = pending.pop(0)
            if name in seen:
                continue
            seen.add(name)
            pending.extend(sorted(dependencies(name) - seen))
        pending = [name for name in seen if isinstance(top[name], (ast.Assign, ast.AnnAssign))]
        while pending:
            name = pending.pop(0)
            if name in constant_dependencies:
                continue
            constant_dependencies.add(name)
            pending.extend(sorted(dependencies(name) - constant_dependencies))
        # Keep construction helpers with the constants they build; ordinary validator prose is bounded.
        constants, hooks, key_builders, emitted = [], [], [], set()
        for name, node in top.items():
            if name not in seen or name == "AUTHORING_POLICY" or id(node) in emitted:
                continue
            emitted.add(id(node))
            piece = ast.get_source_segment(source, node) or ""
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.decorator_list:
                decorators = ["@" + (ast.get_source_segment(source, decorator) or ast.unparse(decorator))
                              for decorator in node.decorator_list]
                piece = "\n".join([*decorators, piece])
            if name in constant_dependencies:
                constants.append(piece)
            elif isinstance(node, ast.FunctionDef) and name.endswith("_key"):
                key_builders.append(piece)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                hooks.append(piece)
        key_builders.extend(
            ast.get_source_segment(source, node) or ""
            for owner in tree.body
            for node in (owner.body if isinstance(owner, ast.ClassDef) else [owner])
            if isinstance(node, ast.FunctionDef) and node.name.endswith("_key") and id(node) not in emitted
        )
        return "\n\n".join(filter(None, (
            "# Complete reference constants used by the invariants\n" + "\n".join(constants) if constants else "",
            _clip("\n\n".join(piece for piece in hooks if piece), max_chars),
            "# Storage keys used by tool lookups; preserve these formats in authored mappings\n"
            + _clip("\n\n".join(key_builders), max_chars) if key_builders else "",
        )))

    def _reference_data(self, server_name: str, max_chars: int) -> str:
        """Compact reference/config/rate tables of the default world, one line per entry; bulk records are left out."""
        try:
            world = self.default_world(server_name)
        except Exception:
            return ""

        def compact(value):
            if isinstance(value, dict):
                value = {k: compact(v) for k, v in value.items()}
                return {k: v for k, v in value.items() if v not in ("", None, {}, [])}
            return [compact(v) for v in value] if isinstance(value, list) else value

        lines = []
        for field, value in world.items():
            if not isinstance(value, (dict, list)) or not value or not re.search(
                    r"refer|catalog|rate|schedul|table|lookup|polic|config|setting|constant|fee|tax|threshold", field, re.I):
                continue
            groups = {}
            for key, item in (value.items() if isinstance(value, dict) else [("", value)]):
                groups.setdefault(str(key).split("|")[0] if "|" in str(key) else None, []).append((key, item))
            for group, entries in groups.items():
                # A table spread over `table|code` keys shows a few rows, since the rest repeat their shape
                shown = entries[:3] if group is not None and len(entries) > 5 else entries
                for key, item in shown:
                    dumped = json.dumps(compact(item), ensure_ascii=False, separators=(",", ":"), default=str)
                    lines.append(f"/{field}" + (f"/{key}" if key != "" else "") + f" = {_clip(dumped, 400)}")
                if len(shown) < len(entries):
                    lines.append(f"/{field}/{group}|... (+{len(entries) - len(shown)} more rows of the same shape)")
        return _clip("\n".join(lines), max_chars)

    def _type_aliases(self, server_name: str, body: str, max_chars: int = 8000) -> str:
        """Module-level type aliases (`Code = Literal[...]`) the model source names, which getsource omits."""
        try:
            source = self._servers[server_name]["source_code"].decode("utf-8")
            tree = ast.parse(source)
        except (KeyError, SyntaxError, UnicodeDecodeError):
            return ""

        def typed(value) -> bool:
            if isinstance(value, ast.BinOp):
                return isinstance(value.op, ast.BitOr)
            if isinstance(value, ast.Call):
                return getattr(value.func, "id", getattr(value.func, "attr", None)) in {"TypeVar", "ParamSpec", "TypeVarTuple"}
            base = value.value if isinstance(value, ast.Subscript) else None
            return getattr(base, "id", getattr(base, "attr", None)) in _ALIAS_BASES

        aliases = {}
        for node in tree.body:
            target = node.targets[0] if isinstance(node, ast.Assign) and len(node.targets) == 1 else getattr(node, "target", None)
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(target, ast.Name) and node.value is not None and typed(node.value):
                aliases[target.id] = node
        named, pending = set(), set(re.findall(r"\b[A-Za-z_]\w*\b", body)) & set(aliases)
        while pending: # An alias may name other aliases
            name = pending.pop()
            named.add(name)
            pending |= {item.id for item in ast.walk(aliases[name].value) if isinstance(item, ast.Name)} & set(aliases) - named
        pieces = [ast.get_source_segment(source, node) or "" for name, node in aliases.items() if name in named]
        return _clip("\n".join(piece for piece in pieces if piece), max_chars)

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

    def authoring_policy(self, server_name: str) -> dict:
        """Return explicit module-owned authoring permissions."""
        policy = getattr(self._servers[server_name]["module"], "AUTHORING_POLICY", None)
        return deepcopy(policy) if policy is not None else {"seed": [], "advance": []}

    def validate_authoring(self, server_name: str, before: dict, after: dict, mode: str) -> None:
        """Optional pure domain invariant hook, in addition to full schema validation."""
        hook = getattr(self._servers[server_name]["module"], "validate_authoring", None)
        if hook is not None:
            hook(deepcopy(before), deepcopy(after), mode)

    def validate_state(self, server_name: str, state: dict) -> None:
        """Validate one complete state without applying transition permissions."""
        module = self._servers[server_name]["module"]
        hook = getattr(module, "validate_state", None)
        if hook is not None:
            hook(deepcopy(state))
            return
        authoring_hook = getattr(module, "validate_authoring", None)
        if authoring_hook is not None:
            # Existing environment hooks validate domain invariants over `after`.
            # An identical before/after bypasses transition-only permission checks.
            snapshot = deepcopy(state)
            authoring_hook(snapshot, deepcopy(snapshot), "seed")

    def advance_state(self, server_name: str, state: dict, new_time: str) -> dict:
        """Move a server's saved state to `new_time`.

        Environment hooks may apply time-driven side effects. Otherwise the top-level
        clock fields (``current_time``, date-only ``current_date``) are synchronized
        without inventing domain events.
        """
        module = self._servers[server_name]["module"]
        advance_fn = getattr(module, "advance", None)
        result = deepcopy(state)
        if advance_fn is not None:
            return advance_fn(result, new_time)
        for clock_field in ("current_time", "current_date"):
            current = result.get(clock_field)
            if isinstance(current, str):
                result[clock_field] = new_time.split("T", 1)[0] if "T" not in current else new_time
        return self.canonicalize_config(server_name, result)

    def resolve_server(self, tool_name: str) -> str:
        """Resolve a namespaced tool name (``envname_tool``) to its server key (``EnvName``)."""
        if tool_name not in self._tool_schemas:
            raise KeyError(f"No registered tool '{tool_name}'.")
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
        """Get or create a client whose validation and constructor own an isolated config."""
        if client_id in self._clients:
            return self._clients[client_id]

        # Parse server name from client_id
        server_name = self._client_server(client_id)
        server_info = self._servers[server_name]

        config = deepcopy(config)

        # Validate config
        result = self.validate_config(server_name, config)
        if not result.startswith("Successfully"):
            raise ValueError(result)

        # Create new instance
        instance = server_info["tool_class"](config)

        # Bind methods by name
        tools = {name: getattr(instance, name) for name in server_info["tool_names"]}

        session = {"server": server_name, "instance": instance, "tools": tools}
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

        # Get client session and enforce bound server ownership when known
        session = self._clients[client_id]
        bound = session.get("server")
        owner = bound if bound is not None else server
        fn = None if (bound is not None and server.lower() != bound.lower()) else session["tools"].get(tool)
        if fn is None:
            available = [f"{owner.lower()}_{name}" for name in session["tools"]]
            return f"Error calling {tool_name}: unknown tool for environment {owner}. Available tools: {available}"

        # Models often write a nullable string's null as the text "null"; the schema declares JSON null
        schema = getattr(self, "_tool_schemas", {}).get(f"{owner.lower()}_{tool}")
        if schema is not None and isinstance(args, dict):
            properties = schema.function.parameters.properties
            args = {key: None if value == "null" and key in properties
                    and (properties[key].model_extra or {}).get("nullable") is True else value
                    for key, value in args.items()}

        # Execute tool
        try:
            with _tool_deadline(TOOL_CALL_TIMEOUT):
                result = fn(**args)

            if isinstance(result, (dict, list)):
                return json.dumps(result, ensure_ascii=False)
            return str(result)

        except ToolCallTimeout:
            return f"Error calling {tool_name}: the call did not return within {TOOL_CALL_TIMEOUT:g}s (an endless loop?)"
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
        try:
            return self.get_config(client_id)
        finally:
            self._clients.pop(client_id, None)

    def close_all_clients(self) -> None:
        """Discard all sessions without serializing worlds nobody will consume."""
        getattr(self, "_clients", {}).clear()

    def shutdown(self) -> None:
        """Shutdown the tool manager; its env modules leave sys.modules so a long run does not accumulate them."""
        self.close_all_clients()
        for server in getattr(self, "_servers", {}).values():
            release_module(server.get("module"))

    def __del__(self):
        self.shutdown()


# Tools are namespaced "<lowercased env>_<tool>", so an env name cannot contain "_".
ENVIRONMENT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9]*")

_SNAPSHOT_MANAGERS: OrderedDict = OrderedDict()
_SNAPSHOT_MANAGER_LOCK = threading.Lock()
_SNAPSHOT_CACHE_SIZE = 128 # Above the distinct env sets one oversampled rollout step touches


def get_snapshot_tool_manager(envs: dict) -> ToolManager:
    """Load only a row's active frozen environments, checked by path and source hash.

    Managers share immutable code and schemas; each rollout owns separate clients.
    Verify every file even on cache hits, so changed snapshots cannot hide behind a
    previously loaded version. Eviction releases only the cache's reference: live
    rollouts may still be using that manager.
    """
    if isinstance(envs, dict):
        for name in envs:
            if isinstance(name, str) and name.lower() in {env.lower() for env in BUILTIN_ENVS}:
                raise ValueError(f"Builtin environment {name} cannot be loaded for training.")
    sources = _snapshot_sources(envs)
    key = tuple((name, path, digest) for name, path, digest, _ in sources)
    with _SNAPSHOT_MANAGER_LOCK:
        if key in _SNAPSHOT_MANAGERS:
            _SNAPSHOT_MANAGERS.move_to_end(key)
            return _SNAPSHOT_MANAGERS[key]
        manager = ToolManager(check_determinism=False, builtin_config_path="")
        try:
            for name, path, _, source in sources:
                if (not manager.register_server(name, path, source_code=source)
                        or not manager._servers[name]["tool_names"]):
                    raise ValueError(f"Cannot load frozen environment {name}: {path}")
        except BaseException:
            manager.shutdown()
            raise
        _SNAPSHOT_MANAGERS[key] = manager
        if len(_SNAPSHOT_MANAGERS) > _SNAPSHOT_CACHE_SIZE:
            _SNAPSHOT_MANAGERS.popitem(last=False)
        return manager

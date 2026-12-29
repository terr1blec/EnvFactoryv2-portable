import ast
import importlib.util
import inspect
import itertools
import sys
import traceback
import typing
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from pydantic_core import PydanticSerializationError

from .tool_schema import (
    SCHEMA_EXPORTER_VERSION, OpenAIFunctionToolSchema, _json_annotation_schema,
    build_schema_from_fn, validate_schema_exporter_version,
    _TYPE_HINT_LOCK, _clear_type_cache, _resolved_type_hints,
)

# Unique module name to prevent collision
_load_counter = itertools.count()


NONDET_TIME_ATTRS = {
    "now": {"datetime"},
    "utcnow": {"datetime"},
    "today": {"datetime", "date"},
    "time": {"time"},
    "monotonic": {"time"},
    "perf_counter": {"time"},
    "time_ns": {"time"},
    "monotonic_ns": {"time"},
}
NONDET_ROOTS = {"random", "secrets", "uuid"}
# RNG constructors that are deterministic WHEN passed an explicit seed argument.
SEEDED_RNG_CTORS = {"Random", "RandomState", "default_rng"}


class ToolValidationError(Exception):
    def __init__(self, errors: List[str]):
        self.errors = list(errors)
        body = "\n".join(f"- {p}" for p in self.errors)
        super().__init__(f"Environment failed {len(self.errors)} validation check(s):\n{body}")


@dataclass
class ToolValidationResult:
    module: object
    tool_class: type
    database_schema: list
    tools: Dict[str, OpenAIFunctionToolSchema]
    source_code: bytes


def load_module_from_path(server_name: str, path: str, *, source_code: bytes | None = None):
    """Execute captured source bytes, bypassing timestamp-based bytecode caches."""
    source_code = Path(path).read_bytes() if source_code is None else source_code
    module_name = f"agent_tools.{server_name}_{next(_load_counter)}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load module from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        with _TYPE_HINT_LOCK:
            _clear_type_cache()
            exec(compile(source_code, str(path), "exec", dont_inherit=True), module.__dict__)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    return module


def release_module(module) -> None:
    """Drop a loaded env module from sys.modules; each load has a unique name, so nothing else shares it."""
    name = getattr(module, "__name__", None)
    if name and sys.modules.get(name) is module:
        del sys.modules[name]

def _where(error: Exception, path: str) -> str:
    """The innermost line of the generated file on an exception's traceback."""
    frames = [f for f in traceback.extract_tb(error.__traceback__) if f.filename == str(path)]
    return f" at line {frames[-1].lineno} in `{frames[-1].name}`: `{frames[-1].line}`" if frames else ""

def _require_attrs(module):
    """Required module-level attributes must be present."""
    required = {"TOOL_CLASS", "DATABASE_SCHEMA"}
    missing = [a for a in required if not hasattr(module, a)]
    if missing:
        raise ToolValidationError([f"Miss required attribution `{a}`" for a in missing])
    return module.TOOL_CLASS, module.DATABASE_SCHEMA

def _check_no_excluded_fields(database_schema: list) -> List[str]:
    """Reject any schema field declared with `Field(exclude=True)`."""
    errors: List[str] = []
    for model in database_schema:
        for field_name, field_info in model.model_fields.items():
            if field_info.exclude:
                errors.append(
                    f"`{model.__name__}.{field_name}` uses `Field(exclude=True)`, which is not allowed since it breaks consistency for `MainModel(**config).model_dump() == config`."
                )
    return errors

def _check_no_unordered_fields(database_schema: list) -> List[str]:
    """Reject any schema field typed as `set`/`frozenset`.

    Their serialized order is salted per process (PYTHONHASHSEED): the same
    underlying elements can dump to different JSON list orders across runs,
    so `TOOL_CLASS(config.model_dump()) == TOOL_CLASS(config)` can fail
    nondeterministically depending on the hash seed of the process that
    happens to run the check. Catch it statically instead of by luck.
    """
    errors: List[str] = []
    for model in database_schema:
        for field_name, field_info in model.model_fields.items():
            origin = typing.get_origin(field_info.annotation)
            if origin in (set, frozenset):
                errors.append(
                    f"`{model.__name__}.{field_name}` is typed as `{origin.__name__}`, which is not allowed: "
                    "its serialized order is salted per process (PYTHONHASHSEED) and breaks "
                    "`MainModel(**config).model_dump() == config` nondeterministically. Use `List[...]` instead."
                )
    return errors

def _check_load_dump_consistency(tool_class) -> List[str]:
    """Check consistency for `MainModel(**config).model_dump() == config`."""
    try:
        base = tool_class({}).config.model_dump(mode="json", warnings="error")
    except PydanticSerializationError as e:
        return [
            f"Default state does not match its declared schema: {e}. Every default (including `default_factory`) must produce the declared model type, not a plain dict."
        ]
    except Exception:
        return []

    try:
        if tool_class(base).config.model_dump(mode="json", warnings="error") != base:
            return ["Inconsistent state: `TOOL_CLASS(config.model_dump())` produced a different state."]
    except Exception as e:
        return [f"Inconsistent state: `TOOL_CLASS(config.model_dump())` raised {e!r}."]
    return []

def _iter_agent_tools(instance):
    """Yield name and method for every @tool-decorated method."""
    for name, method in inspect.getmembers(instance, predicate=inspect.ismethod):
        if getattr(method, "_is_agent_tool", False):
            yield name, method

def _is_allowed_param_type(ann) -> bool:
    try:
        _json_annotation_schema(ann)
    except (TypeError, ValueError):
        return False
    return True

def _check_type_hints(tool_name: str, method) -> List[str]:
    """Type-hint allow-list errors for one @tool method."""
    try:
        resolved = _resolved_type_hints(method)
    except Exception as exc:
        return [f"Tool `{tool_name}` cannot resolve type hints: {exc}"]

    errors: List[str] = []
    for name, p in inspect.signature(method).parameters.items():
        if name == "self":
            continue
        ann = resolved.get(name, p.annotation)
        if ann is inspect.Parameter.empty:
            errors.append(f"Tool `{tool_name}` parameter `{name}` has no type hint.")
        else:
            try:
                _json_annotation_schema(ann, path=name)
            except (TypeError, ValueError) as exc:
                errors.append(
                    f"Tool `{tool_name}` parameter `{name}` is annotated as unallowed: {exc}. "
                    "Allowed: JSON scalars, list/dict/object, nested TypedDict, Optional/Union, "
                    "and Literal of str or int values; typed dict keys must be str."
                )

    return errors

def _build_tools(instance, *, exporter_version: int = SCHEMA_EXPORTER_VERSION) -> Tuple[Dict[str, OpenAIFunctionToolSchema], List[str]]:
    """Validate type hints and build tool schemas."""
    tools: Dict[str, OpenAIFunctionToolSchema] = {}
    errors: List[str] = []
    for name, method in _iter_agent_tools(instance):
        errs = _check_type_hints(name, method)
        if errs:
            errors.extend(errs)
            continue
        try:
            tools[name] = build_schema_from_fn(method, name, exporter_version=exporter_version)
        except Exception as e:
            errors.append(f"Tool `{name}` cannot be loaded as an agent tool: {e}")
    return tools, errors

def _capture_outcome(fn):
    """Capture ("ok", result) / ("err", repr) so a deterministic raise still matches."""
    try:
        return ("ok", fn())
    except Exception as e:
        return ("err", repr(e))

def _check_tool_determinism(tool_class) -> List[str]:
    """All agent tools with full default parameters must behave identically on identical fresh state."""
    errors: List[str] = []
    for name, method in _iter_agent_tools(tool_class({})):
        params = [p for n, p in inspect.signature(method).parameters.items() if n != "self"]
        if any(p.default is inspect.Parameter.empty for p in params):
            continue

        a = _capture_outcome(getattr(tool_class({}), name))
        b = _capture_outcome(getattr(tool_class({}), name))
        try:
            same = a == b
        except Exception:
            same = False

        if not same:
            errors.append(
                f"Nondeterministic tool `{name}`: two calls on identical fresh state produced different results."
            )
    return errors

def _dotted_name(node) -> str:
    """Dotted path for an attribute/name chain (e.g. `np.random.rand`); empty when it is not rooted in a name."""
    parts: List[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return "" # `datetime.fromisoformat(x).time()` is a method on a value, not `time.time()`
    parts.append(node.id)
    return ".".join(reversed(parts))

def _check_determinism(tool_class, source_code: bytes) -> List[str]:
    """Static nondeterministic-call scan plus determinism checks."""
    errors: List[str] = []

    # Static scan: nondeterminism stable within a process but varying across processes (e.g. `hash()`).
    try:
        tree = ast.parse(source_code)
    except Exception:
        tree = None
    seen = set()
    for node in ast.walk(tree) if tree is not None else ():
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        hit = None
        if isinstance(func, ast.Name) and func.id == "hash":
            hit = "builtin `hash()` (randomized per process via PYTHONHASHSEED)"
        elif isinstance(func, ast.Attribute):
            dotted = _dotted_name(func)
            root = dotted.split(".")[0]
            # A seeded RNG constructor (`random.Random(seed)`) is deterministic; bare `random.Random()` is not.
            seeded_rng = func.attr in SEEDED_RNG_CTORS and bool(node.args or node.keywords)
            if func.attr in NONDET_TIME_ATTRS and root in NONDET_TIME_ATTRS[func.attr]:
                hit = f"`{dotted}()` (wall-clock)"
            elif root in NONDET_ROOTS and not seeded_rng:
                hit = f"`{dotted}()`"
            elif root in {"np", "numpy"} and "random" in dotted.split(".") and not seeded_rng:
                hit = f"`{dotted}()`"
        line = getattr(node, "lineno", 0)
        if hit and (hit, line) not in seen:
            seen.add((hit, line))
            errors.append(
                f"Nondeterministic call at line {line}: {hit}. Derive varying values "
                "deterministically from state (e.g. an incrementing counter in self.config)."
            )

    # Determinism, which needs a dumpable `self.config`.
    try:
        base = tool_class({}).config.model_dump()
    except AttributeError:
        errors.append("State must live in a Pydantic `self.config`; `model_dump()` is unavailable.")
        return errors
    except Exception as e:
        errors.append(f"Could not read initial state via `self.config.model_dump()`: {e!r}.")
        return errors

    if tool_class({}).config.model_dump() != base:
        errors.append("Nondeterministic default state: two fresh `TOOL_CLASS({})` differ.")

    errors += _check_tool_determinism(tool_class)
    return errors

def validate_env_file(
    server_name: str,
    path: str,
    *,
    check_determinism: bool = True,
    max_tools: Optional[int] = None,
    source_code: bytes | None = None,
    exporter_version: int = SCHEMA_EXPORTER_VERSION,
) -> ToolValidationResult:
    """Validate environment file from `.py` under an explicit exporter identity."""
    validate_schema_exporter_version(exporter_version)
    # Load module and attributes; an import-time exception is a defect in the generated code
    if source_code is None and not Path(path).is_file():
        raise ImportError(f"Cannot load module from {path}")
    source_code = Path(path).read_bytes() if source_code is None else source_code
    try:
        module = load_module_from_path(server_name, path, source_code=source_code)
    except Exception as e:
        raise ToolValidationError([f"Importing the module raised {type(e).__name__}: {e}{_where(e, path)}"]) from e
    try:
        return _validate_module(module, path, source_code=source_code,
                                check_determinism=check_determinism, max_tools=max_tools,
                                exporter_version=exporter_version)
    except BaseException:
        release_module(module) # A rejected file's module must not outlive its check
        raise


def _validate_module(module, path: str, *, source_code: bytes, check_determinism: bool,
                     max_tools: Optional[int], exporter_version: int = SCHEMA_EXPORTER_VERSION) -> ToolValidationResult:
    tool_class, database_schema = _require_attrs(module)

    # Check consistency
    errors = _check_no_excluded_fields(database_schema)
    errors += _check_no_unordered_fields(database_schema)

    # Instantiate from empty dict
    try:
        instance = tool_class({})
    except Exception as e:
        raise ToolValidationError(errors + [
            f"Cannot instantiate TOOL_CLASS with empty config {{}}{_where(e, path)}: {e!r}\n"
            "The default world is built there: give a required field a default, or pass it where the record is created."
        ])

    # The host builds worlds through the main model, not only through TOOL_CLASS.__init__
    try:
        database_schema[-1].model_validate({})
    except Exception as e:
        errors.append(
            f"The main model `{database_schema[-1].__name__}` cannot be built from an empty dict: {e}. "
            "Give every field a default (use `default_factory` for nested models) instead of filling it in `__init__`."
        )
    errors += _check_load_dump_consistency(tool_class)

    # Validate and build tool schemas
    actual_tool_names = {name for name, _ in _iter_agent_tools(instance)}
    built_tools, build_errors = _build_tools(instance, exporter_version=exporter_version)
    errors += build_errors
    if max_tools is not None and len(actual_tool_names) > max_tools:
        errors.append(
            f"Too many public tools ({len(actual_tool_names)} > {max_tools})."
        )

    # Check for nondeterministic behaviors
    if check_determinism:
        errors += _check_determinism(tool_class, source_code)

    # Raise on errors
    if errors:
        raise ToolValidationError(errors)

    return ToolValidationResult(module, tool_class, database_schema, built_tools, source_code)

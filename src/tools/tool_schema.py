import inspect
import json
import re
import types
import typing
from functools import lru_cache
from threading import RLock
from typing import Any, Callable, Optional

from pydantic import BaseModel, ConfigDict, Field
from transformers.utils import get_json_schema
from typing_extensions import is_typeddict


_TYPE_HINT_LOCK = RLock()


def normalize_schema_for_validation(schema):
    """Normalize validation-only nullable/type unions without walking literal data."""
    if not isinstance(schema, dict):
        return schema
    result = {key: value for key, value in schema.items() if key != "nullable"}
    # Native Transformers can emit repeated primitive types for distinct list[T]
    # union branches. They mean the same allowed types, but fail check_schema.
    # Copy only schema nodes: advertised tools and enum/const/default stay intact.
    kind = result.get("type")
    if isinstance(kind, list) and all(isinstance(value, str) for value in kind):
        result["type"] = list(dict.fromkeys(kind))
    for key in ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas"):
        if isinstance(result.get(key), dict):
            result[key] = {name: normalize_schema_for_validation(value) for name, value in result[key].items()}
    for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
        if isinstance(result.get(key), list):
            result[key] = [normalize_schema_for_validation(value) for value in result[key]]
    for key in ("items", "additionalItems", "additionalProperties", "unevaluatedItems",
                "unevaluatedProperties", "contains", "propertyNames", "not", "if", "then", "else",
                "contentSchema"):
        value = result.get(key)
        if isinstance(value, (dict, bool)):
            result[key] = normalize_schema_for_validation(value)
        elif key == "items" and isinstance(value, list):
            result[key] = [normalize_schema_for_validation(item) for item in value]
    if schema.get("nullable") is True:
        return {"anyOf": [result, {"type": "null"}]}
    return result


@lru_cache(maxsize=2048)
def schema_validator(schema_json):
    """Compile and cache a validator for an advertised JSON schema."""
    from jsonschema.validators import validator_for
    from referencing import Registry

    schema = normalize_schema_for_validation(json.loads(schema_json))
    validator = validator_for(schema)
    validator.check_schema(schema)
    return validator(schema, registry=Registry())


def _clear_type_cache():
    # Literal equality ignores order; cached enclosing aliases (List/Union/etc.)
    # can otherwise inherit enum order from a previously imported environment.
    for cleanup in getattr(typing, "_cleanups", ()):
        cleanup()


def _resolved_type_hints(value):
    # Future/string annotations are evaluated after import, so the import-time
    # reset alone is insufficient. Serialize our resets and evaluations.
    with _TYPE_HINT_LOCK:
        _clear_type_cache()
        return typing.get_type_hints(value, include_extras=True)


LEGACY_SCHEMA_EXPORTER_VERSION = 1
STRUCTURED_SCHEMA_EXPORTER_VERSION = 2
SCHEMA_EXPORTER_VERSION = 3


def validate_schema_exporter_version(value: int) -> int:
    """Exporter identity is host-owned metadata, not a JSON Schema keyword."""
    if type(value) is not int or value not in (LEGACY_SCHEMA_EXPORTER_VERSION, STRUCTURED_SCHEMA_EXPORTER_VERSION, SCHEMA_EXPORTER_VERSION):
        raise ValueError(f"Unsupported schema exporter version: {value!r}")
    return value


class OpenAIFunctionPropertySchema(BaseModel):
    """The schema of a parameter in OpenAI format."""

    # Keep nested JSON Schema keywords from transformers (items, anyOf, nullable,
    # additionalProperties, constraints, ...), rather than flattening the contract.
    model_config = ConfigDict(extra="allow")

    # Complex unions use anyOf without a top-level type; scalar unions use a list.
    type: str | list[str] | None = None
    description: str | None = None
    # JSON Schema's ``enum`` accepts any JSON value, not just strings, so
    # ``Literal[1, 2, 3]`` -> ``enum: [1, 2, 3]`` is a valid schema.
    enum: list[Any] | None = None


class OpenAIFunctionParametersSchema(BaseModel):
    """The schema of parameters in OpenAI format."""

    model_config = ConfigDict(extra="allow")

    type: str
    properties: dict[str, OpenAIFunctionPropertySchema]
    # ``required`` can be omitted when no parameter is required.
    required: list[str] = Field(default_factory=list)


class OpenAIFunctionSchema(BaseModel):
    """The schema of a function in OpenAI format."""

    name: str
    description: str
    parameters: OpenAIFunctionParametersSchema = Field(
        default_factory=lambda: OpenAIFunctionParametersSchema(type="object", properties={}, required=[])
    )
    strict: bool = False


class OpenAIFunctionToolSchema(BaseModel):
    """The schema of a tool in OpenAI format."""

    type: str
    function: OpenAIFunctionSchema


def _annotation_schema(annotation) -> dict | None:
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    scalar_types = {str: "string", int: "integer", float: "number", bool: "boolean", type(None): "null"}
    if origin is None and annotation in scalar_types:
        return {"type": scalar_types[annotation]}
    if annotation is Any:
        return {}
    if origin is typing.Annotated:
        schema = _annotation_schema(args[0])
        if schema is not None and (temporal_format := _temporal_format(annotation)):
            schema["format"] = temporal_format
        return schema
    if origin is typing.Literal:
        kinds = list(dict.fromkeys(scalar_types[type(value)] for value in args))
        return {"type": kinds[0] if len(kinds) == 1 else kinds, "enum": list(args)}
    if origin in (typing.Union, types.UnionType):
        branches = [_annotation_schema(arg) for arg in args if arg is not type(None)]
        if any(branch is None for branch in branches):
            return None
        if len(branches) == 1:
            schema = branches[0]
        elif all(set(branch) == {"type"} and branch["type"] in scalar_types.values() for branch in branches):
            schema = {"type": sorted({branch["type"] for branch in branches})}
        else:
            schema = {"anyOf": branches}
        if type(None) in args:
            schema["nullable"] = True
        return schema
    if origin is tuple:
        children = [_annotation_schema(arg) for arg in args]
        if any(child is None for child in children):
            return None
        return {"type": "array", **({"prefixItems": children} if args else {})}
    if annotation in (list, dict) or origin in (list, dict):
        kind = origin or annotation
        schema = {"type": "array" if kind is list else "object"}
        if args:
            child = _annotation_schema(args[0] if kind is list else args[1])
            if child is None:
                return None
            schema["items" if kind is list else "additionalProperties"] = child
        return schema
    return None


def _json_annotation_schema(
    annotation, *, path="parameter", active=(),
    exporter_version=STRUCTURED_SCHEMA_EXPORTER_VERSION,
) -> dict:
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    scalars = {str: "string", int: "integer", float: "number", bool: "boolean", type(None): "null"}
    if origin is None and annotation in scalars:
        return {"type": scalars[annotation]}
    if annotation is object and exporter_version == SCHEMA_EXPORTER_VERSION:
        return {}  # Python's top type denotes JSON values, not only mapping objects.
    if annotation in (list, dict, object):
        return {"type": "array" if annotation is list else "object"}
    if origin is typing.Annotated:
        schema = _json_annotation_schema(args[0], path=path, active=active, exporter_version=exporter_version)
        if temporal_format := _temporal_format(annotation):
            schema["format"] = temporal_format
        return schema
    if is_typeddict(annotation):
        if annotation in active:
            raise ValueError(f"{path}: recursive TypedDict {annotation.__name__} is not supported")
        try:
            fields = _resolved_type_hints(annotation)
        except Exception as exc:
            raise ValueError(f"{path}: cannot resolve TypedDict {annotation.__name__}: {exc}") from exc
        properties, required = {}, []
        for name, field in fields.items():
            # Resolved wrappers override key metadata: with future annotations,
            # __required_keys__/__optional_keys__ can be incorrect. For inherited
            # unwrapped fields, the key sets retain the declaring class's totality.
            needed = name in annotation.__required_keys__
            wrappers = []
            while typing.get_origin(field) in (typing.Annotated, typing.Required, typing.NotRequired):
                kind, children = typing.get_origin(field), typing.get_args(field)
                if kind is typing.Required:
                    needed = True
                elif kind is typing.NotRequired:
                    needed = False
                else:
                    wrappers.extend(children[1:])
                field = children[0]
            if wrappers:
                field = typing.Annotated[field, *wrappers]
            properties[name] = _json_annotation_schema(
                field, path=f"{path}.{name}", active=(*active, annotation), exporter_version=exporter_version)
            if needed:
                required.append(name)
        return {"type": "object", "properties": properties, "required": required}
    if origin in (typing.Union, types.UnionType):
        branches = [_json_annotation_schema(arg, path=path, active=active, exporter_version=exporter_version)
                    for arg in args if arg is not type(None)]
        if len(branches) == 1:
            schema = branches[0]
        elif all(set(branch) == {"type"} and isinstance(branch["type"], str) for branch in branches):
            schema = {"type": sorted({branch["type"] for branch in branches})}
        else:
            schema = {"anyOf": branches}
        if type(None) in args:
            schema["nullable"] = True
        return schema
    if origin in (list, dict):
        schema = {"type": "array" if origin is list else "object"}
        if not args:
            return schema
        if origin is dict and args[0] is not str:
            raise ValueError(f"{path}.<key>: dict keys must be str, not {args[0]!r}")
        child = args[0] if origin is list else args[1]
        schema["items" if origin is list else "additionalProperties"] = _json_annotation_schema(
            child, path=f"{path}[]" if origin is list else f"{path}.*", active=active,
            exporter_version=exporter_version)
        return schema
    if origin is typing.Literal and args and all(type(value) in (str, int) for value in args):
        kinds = list(dict.fromkeys(scalars[type(value)] for value in args))
        return {"type": kinds[0] if len(kinds) == 1 else kinds, "enum": list(args)}
    raise ValueError(f"{path}: unsupported JSON parameter annotation {annotation!r}")


def _upstream_hint(annotation):
    """A private callable facade keeps unsupported leaves out of Transformers.

    It is used only for docstrings/choices/requiredness. Never mutate the public
    callable, or ask upstream to understand a TypedDict (including return hints).
    """
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if origin is typing.Annotated:
        return _upstream_hint(args[0])
    if origin in (typing.Union, types.UnionType):
        return typing.Union[tuple(_upstream_hint(arg) for arg in args)]
    if origin is list and args:
        return list[_upstream_hint(args[0])]
    if origin is dict and args:
        return dict[str, _upstream_hint(args[1])]
    if origin is tuple and args:
        return tuple[tuple(_upstream_hint(arg) for arg in args)]
    if origin is None and annotation not in (str, int, float, bool, type(None), Any, list, dict):
        return dict
    return annotation


def _docstring_schema(fn, sig, hints, exporter_version):
    def facade():
        pass

    facade.__name__ = fn.__name__
    facade.__doc__ = inspect.getdoc(fn)
    if facade.__doc__ and exporter_version != LEGACY_SCHEMA_EXPORTER_VERSION:
        # Normalize fixed v2 docs before upstream sees them: old SDK parsers
        # otherwise reject typed argument labels or truncate colon continuations.
        main, descriptions, returns = _parse_exporter_docs(facade.__doc__, exporter_version)
        facade.__doc__ = main + "\n\nArgs:\n" + "\n".join(
            f"    {name}: {description}" for name, description in descriptions.items())
        if returns is not None:
            facade.__doc__ += "\n\nReturns:\n" + returns
    facade.__annotations__ = {
        name: _upstream_hint(hint) for name, hint in hints.items()
        if name in sig.parameters or name == "return"
    }
    facade.__signature__ = sig.replace(parameters=[
        p.replace(annotation=facade.__annotations__.get(name, p.annotation))
        for name, p in sig.parameters.items()
    ], return_annotation=facade.__annotations__.get("return", sig.return_annotation))
    return get_json_schema(facade)


def _parse_exporter_docs(doc, exporter_version):
    """Frozen Google-doc semantics: historical 5.13 v1, fixed 5.24 v2.

    Both are owned by exporter identity, never the installed SDK's version.
    """
    doc = doc.strip()
    main = re.search(r"^(.*?)[\n\s]*(Args:|Returns:|Raises:|\Z)", doc, re.DOTALL)
    args_pattern = (r"\n\s*Args:\n\s*(.*?)[\n\s]*(Returns:|Raises:|\Z)"
                    if exporter_version == LEGACY_SCHEMA_EXPORTER_VERSION else
                    r"\n\s*Args:\n(.*?)[\n\s]*(Returns:|Raises:|\Z)")
    arguments = re.search(args_pattern, doc, re.DOTALL)
    returns = re.search(r"\n\s*Returns:\n\s*(.*?)[\n\s]*(Raises:|\Z)", doc, re.DOTALL)
    block = arguments.group(1) if arguments else ""
    if exporter_version == LEGACY_SCHEMA_EXPORTER_VERSION:
        block = block.strip()
    block = "\n".join(line for line in block.split("\n") if line.strip())
    if exporter_version == LEGACY_SCHEMA_EXPORTER_VERSION:
        matches = re.findall(r"(?:^|\n)\s*(\w+):\s*(.*?)\s*(?=\n\s*\w+:|\Z)", block, re.DOTALL)
    else:
        matches = [(name, description) for _indent, name, description in re.findall(
            r"(?:^|\n)([ \t]*)(\w+)(?:[ \t]*\([^()\n]*\))?:\s*"
            r"(.*?)\s*(?=\n(?!\1[ \t])[ \t]*\w+(?:[ \t]*\([^()\n]*\))?:|\Z)", block, re.DOTALL)]
    descriptions = {name: re.sub(r"\s*\n+\s*", " ", description.strip()) for name, description in matches}
    return (main.group(1).strip() if main else "", descriptions,
            returns.group(1).strip() if returns else None)


def _freeze_exporter_docs(raw, fn, exporter_version):
    main, descriptions, returns = _parse_exporter_docs(inspect.getdoc(fn), exporter_version)
    function = raw["function"]
    function["description"] = main
    for name, prop in function["parameters"]["properties"].items():
        if name not in descriptions:
            raise ValueError(f"Cannot generate JSON schema for {fn.__name__} because the docstring has no description for the argument '{name}'")
        description = descriptions[name]
        choices = re.search(r"\(choices:\s*(.*?)\)\s*$", description, flags=re.IGNORECASE)
        # The local shape restores Literal enums; these are documentation choices.
        prop.pop("enum", None)
        if choices:
            prop["enum"] = [value.strip() if isinstance(value, str) else value for value in json.loads(choices.group(1))]
            description = description[:choices.start()].strip()
        prop["description"] = description
    if "return" in function:
        function["return"].pop("description", None)
        if returns is not None:
            function["return"]["description"] = returns


def _legacy_upstream_schema(annotation):
    """Frozen Transformers 5.13 fallback, for trees local v1 could not rebuild.

    In particular, unions containing TypedDict used to discard child constraints.
    Letting a newer upstream reinterpret those trees would change frozen identity.
    """
    origin, args = typing.get_origin(annotation), typing.get_args(annotation)
    if origin is typing.Annotated:
        return _legacy_upstream_schema(args[0])
    if origin in (typing.Union, types.UnionType):
        branches = [_legacy_upstream_schema(arg) for arg in args if arg is not type(None)]
        if len(branches) == 1:
            schema = branches[0]
        elif all("type" in branch and isinstance(branch["type"], str) for branch in branches):
            schema = {"type": sorted(branch["type"] for branch in branches)}
        else:
            schema = {"anyOf": branches}
        if type(None) in args:
            schema["nullable"] = True
        return schema
    if origin in (list, dict):
        schema = {"type": "array" if origin is list else "object"}
        if args:
            schema["items" if origin is list else "additionalProperties"] = _legacy_upstream_schema(
                args[0] if origin is list else args[1])
        return schema
    if origin is tuple:
        return {"type": "array", "prefixItems": [_legacy_upstream_schema(arg) for arg in args]}
    if origin is typing.Literal:
        return _annotation_schema(annotation)
    if annotation is Any:
        return {}
    return {"type": {str: "string", int: "integer", float: "number", bool: "boolean", type(None): "null"}.get(annotation, "object")}


def _temporal_format(annotation):
    """transformers drops Annotated metadata; keep explicit temporal string formats."""
    args = typing.get_args(annotation)
    if typing.get_origin(annotation) is typing.Annotated:
        base = args[0]
        if (base is str or typing.get_origin(base) in (typing.Union, types.UnionType)
                and set(typing.get_args(base)) <= {str, type(None)}):
            for metadata in args[1:]:
                extra = getattr(metadata, "json_schema_extra", None)
                if isinstance(extra, dict) and extra.get("format") in {"date", "date-time"}:
                    return extra["format"]
    elif typing.get_origin(annotation) in (typing.Union, types.UnionType):
        formats = [_temporal_format(arg) for arg in args if arg is not type(None)]
        if formats and all(value == formats[0] for value in formats):
            return formats[0]
    return None


def _declare_json_null(schema: dict) -> None:
    # transformers 用 nullable 标记 Optional。JSON Schema 校验器只认显式的 null 类型。
    for child in (schema.get("items"), schema.get("additionalProperties"), *schema.get("anyOf", []),
                  *schema.get("prefixItems", []), *schema.get("properties", {}).values()):
        if isinstance(child, dict):
            _declare_json_null(child)
    if schema.get("nullable") is not True:
        return
    kind = schema.get("type")
    if isinstance(kind, str) and kind != "null":
        schema["type"] = [kind, "null"]
    elif isinstance(kind, list) and "null" not in kind:
        kind.append("null")
    if "anyOf" in schema and {"type": "null"} not in schema["anyOf"]:
        schema["anyOf"].append({"type": "null"})
    if "enum" in schema and None not in schema["enum"]:
        schema["enum"].append(None)


def build_schema_from_fn(
    fn: Callable, tool_name: Optional[str] = None, *, exporter_version: int = SCHEMA_EXPORTER_VERSION,
) -> OpenAIFunctionToolSchema:
    """Infer a versioned OpenAI tool schema with upstream documentation parsing.

    V1 and v2 freeze historical parameter shapes and documentation identities.
    V3 keeps v2 structure while describing ``object`` leaves as JSON values.
    A private facade avoids passing unsupported original hints to Transformers.

    Args:
        fn: The function to extract schema from.
        tool_name: Override tool name. Defaults to ``fn.__name__``.
        exporter_version: Explicit schema identity; defaults to JSON-value leaves v3.

    Returns:
        OpenAIFunctionToolSchema for the function.
    """
    validate_schema_exporter_version(exporter_version)
    sig = inspect.signature(fn)
    variadic = [
        name
        for name, p in sig.parameters.items()
        if p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
    ]
    if variadic:
        raise ValueError(
            f"Function '{fn.__name__}' has variadic parameter(s) {variadic}, "
            f"which can't be expressed in JSON Schema. Use explicit named parameters."
        )

    hints = _resolved_type_hints(fn)
    shapes = {}
    for name in sig.parameters:
        if name not in hints:
            continue  # Upstream retains its missing-annotation diagnostic.
        if exporter_version == LEGACY_SCHEMA_EXPORTER_VERSION:
            shape = _annotation_schema(hints[name])
            shapes[name] = shape if shape is not None else _legacy_upstream_schema(hints[name])
        else:
            shapes[name] = _json_annotation_schema(hints[name], path=name, exporter_version=exporter_version)
    raw = _docstring_schema(fn, sig, hints, exporter_version)
    _freeze_exporter_docs(raw, fn, exporter_version)
    # Transformers also reads annotations for arguments omitted from a decorated public signature.
    parameters = raw["function"]["parameters"]
    properties = parameters.get("properties", {})
    for name in properties.keys() - sig.parameters.keys():
        del properties[name]
    if "required" in parameters:
        parameters["required"] = [name for name in parameters["required"] if name in properties]
    for name, prop in properties.items():
        if name in shapes:
            shape = shapes[name]
            if "enum" in prop:
                shape["enum"] = prop["enum"]
            description = prop.get("description")
            prop.clear()
            prop.update(shape)
            if description is not None:
                prop["description"] = description
        if temporal_format := _temporal_format(hints.get(name)):
            prop["format"] = temporal_format
        _declare_json_null(prop)
    # OpenAI function tools describe inputs only. Carry the public result contract
    # in description so both native tools and text templates expose Returns docs.
    result_description = raw["function"].pop("return", {}).get("description")
    if result_description:
        raw["function"]["description"] += f"\n\nReturns:\n{result_description}"
    if tool_name:
        raw["function"]["name"] = tool_name
    return OpenAIFunctionToolSchema.model_validate(raw)

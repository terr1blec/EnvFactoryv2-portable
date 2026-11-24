import inspect
import types
import typing
from typing import Any, Callable, Optional

from pydantic import BaseModel, ConfigDict, Field
from transformers.utils import get_json_schema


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


def build_schema_from_fn(fn: Callable, tool_name: Optional[str] = None) -> OpenAIFunctionToolSchema:
    """Infer the OpenAI tool schema for *fn* via ``transformers``.

    Signature inspection and Google-style docstring parsing are delegated to
    :func:`transformers.utils.get_json_schema`. Supported parameter type trees
    are rebuilt locally to preserve constrained unions across transformers versions.

    Args:
        fn: The function to extract schema from.
        tool_name: Override tool name. Defaults to ``fn.__name__``.

    Returns:
        OpenAIFunctionToolSchema for the function.
    """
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

    raw = get_json_schema(fn)
    # Transformers also reads annotations for arguments omitted from a decorated public signature.
    parameters = raw["function"]["parameters"]
    properties = parameters.get("properties", {})
    for name in properties.keys() - sig.parameters.keys():
        del properties[name]
    if "required" in parameters:
        parameters["required"] = [name for name in parameters["required"] if name in properties]
    # Rebuild supported type trees locally; transformers versions can discard union constraints.
    try:
        hints = typing.get_type_hints(fn, include_extras=True)
    except Exception:
        hints = {}
    for name, prop in properties.items():
        if (shape := _annotation_schema(hints.get(name))) is not None:
            if "enum" in prop:
                shape["enum"] = prop["enum"]
            for key in ("type", "anyOf", "items", "additionalProperties", "prefixItems", "nullable"):
                prop.pop(key, None)
            prop.update(shape)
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

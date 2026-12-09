import functools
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


def _json_value_annotation(annotation):
    """Map Python's unconstrained object values, not object-shaped models, to Any.

    Transformers falls back to JSON ``object`` for the Python ``object`` type,
    although its instances also include strings, numbers, arrays and null. Reuse
    its correct Any mapping through an annotation-only facade; never erase JSON
    object schemas by shape or traverse TypedDict/model field declarations.
    """
    if annotation is object:
        return Any
    if annotation is list:
        return list[Any]
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    if origin is typing.Annotated:
        return typing.Annotated[_json_value_annotation(args[0]), *args[1:]]
    if origin not in (list, dict, tuple, typing.Union, types.UnionType) or not args:
        return annotation
    # JSON dictionary keys are strings; only the value annotation needs mapping.
    mapped = (args[0], _json_value_annotation(args[1])) if origin is dict else tuple(
        _json_value_annotation(arg) for arg in args
    )
    if mapped == args:
        return annotation
    if hasattr(annotation, "copy_with"):
        return annotation.copy_with(mapped)
    if origin is types.UnionType:
        return typing.Union[mapped]
    return origin[mapped]


def _bare_list(annotation) -> bool:
    if annotation is list:
        return True
    if typing.get_origin(annotation) is typing.Annotated:
        return _bare_list(typing.get_args(annotation)[0])
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        return any(_bare_list(arg) for arg in typing.get_args(annotation) if arg is not type(None))
    return False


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

    The heavy lifting (signature inspection + Google-style docstring parsing
    + JSON-Schema type mapping) is delegated to
    :func:`transformers.utils.get_json_schema`.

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

    try:
        hints = typing.get_type_hints(fn, include_extras=True)
    except Exception:
        hints = {}
    mapped_hints = {name: _json_value_annotation(hint) for name, hint in hints.items()}
    schema_fn = fn
    if mapped_hints != hints:
        @functools.wraps(fn)
        def schema_fn():
            """Used for schema inspection only; the original tool is never changed."""

        schema_fn.__annotations__ = mapped_hints
        schema_fn.__signature__ = sig
    raw = get_json_schema(schema_fn)
    # Transformers also reads annotations for arguments omitted from a decorated public signature.
    parameters = raw["function"]["parameters"]
    properties = parameters.get("properties", {})
    for name in properties.keys() - sig.parameters.keys():
        del properties[name]
    if "required" in parameters:
        parameters["required"] = [name for name in parameters["required"] if name in properties]
    # Older transformers versions render a bare `list` as an object.
    for name, prop in properties.items():
        if prop.get("type") == "object" and _bare_list(hints.get(name)):
            prop["type"] = "array"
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

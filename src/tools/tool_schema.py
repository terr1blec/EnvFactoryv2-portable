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


def _bare_list(annotation) -> bool:
    if annotation is list:
        return True
    if typing.get_origin(annotation) in (typing.Union, types.UnionType):
        return any(_bare_list(arg) for arg in typing.get_args(annotation) if arg is not type(None))
    return False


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

    raw = get_json_schema(fn)
    # transformers renders a bare `list` as an object; the model must see an array
    try:
        hints = typing.get_type_hints(fn)
    except Exception:
        hints = {}
    for name, prop in raw["function"]["parameters"].get("properties", {}).items():
        if prop.get("type") == "object" and _bare_list(hints.get(name)):
            prop["type"] = "array"
    # OpenAI function tools describe inputs only. Carry the public result contract
    # in description so both native tools and text templates expose Returns docs.
    result_description = raw["function"].pop("return", {}).get("description")
    if result_description:
        raw["function"]["description"] += f"\n\nReturns:\n{result_description}"
    if tool_name:
        raw["function"]["name"] = tool_name
    return OpenAIFunctionToolSchema.model_validate(raw)

import inspect
import json
from typing import Any, Callable, Dict, List, Optional, Union

from pydantic import BaseModel, Field


class OpenAIFunctionPropertySchema(BaseModel):
    """The schema of a parameter in OpenAI format."""

    type: str
    description: Optional[str] = None
    enum: Optional[List[Any]] = None


class OpenAIFunctionParametersSchema(BaseModel):
    """The schema of parameters in OpenAI format."""

    type: str = "object"
    properties: Dict[str, OpenAIFunctionPropertySchema] = Field(default_factory=dict)
    required: List[str] = Field(default_factory=list)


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

    type: str = "function"
    function: OpenAIFunctionSchema



def _python_type_to_property_schema(py_type: Any) -> OpenAIFunctionPropertySchema:
    """Convert Python type annotation to OpenAIFunctionPropertySchema."""
    if py_type is str:
        return OpenAIFunctionPropertySchema(type="string")
    elif py_type is int:
        return OpenAIFunctionPropertySchema(type="integer")
    elif py_type is float:
        return OpenAIFunctionPropertySchema(type="number")
    elif py_type is bool:
        return OpenAIFunctionPropertySchema(type="boolean")
    elif py_type is list or py_type is List:
        return OpenAIFunctionPropertySchema(type="array")
    elif py_type is dict or py_type is Dict:
        return OpenAIFunctionPropertySchema(type="object")
    elif hasattr(py_type, "__origin__"):
        origin = py_type.__origin__
        if origin is list:
            return OpenAIFunctionPropertySchema(type="array")
        elif origin is dict:
            return OpenAIFunctionPropertySchema(type="object")
        elif origin is Optional:
            args = py_type.__args__
            if args:
                return _python_type_to_property_schema(args[0])
    return OpenAIFunctionPropertySchema(type="string")


def _parse_docstring_params(docstring: str) -> Dict[str, str]:
    """Extract parameter descriptions from Google-style docstring.

    Expects format:
        Args:
            param_name: Description of the parameter.
            another_param: Description.
    """
    param_descriptions = {}
    in_args_section = False

    for line in docstring.split("\n"):
        stripped = line.strip()

        if stripped.startswith("Args:") or stripped.startswith("Arguments:"):
            in_args_section = True
            continue

        if in_args_section:
            if stripped and not stripped[0].isspace() and ":" in stripped:
                # Check if we've left the Args section
                if stripped.startswith("Returns:") or stripped.startswith("Raises:") or stripped.startswith("Note:"):
                    break
                param_name, _, desc = stripped.partition(":")
                param_descriptions[param_name.strip()] = desc.strip()
            elif stripped.startswith("Returns:") or stripped.startswith("Raises:"):
                break

    return param_descriptions


def build_schema_from_fn(fn: Callable, tool_name: Optional[str] = None) -> OpenAIFunctionToolSchema:
    """Build OpenAI tool schema from a function's signature and docstring.

    The function should have:
    - Type hints on every parameter
    - A docstring with description and Args section

    Args:
        fn: The function to extract schema from.
        tool_name: Override tool name. Defaults to function name.

    Returns:
        OpenAIFunctionToolSchema for the function.
    """
    sig = inspect.signature(fn)
    docstring = inspect.getdoc(fn) or ""

    # Extract description (first line of docstring)
    description = docstring.split("\n")[0].strip() if docstring else fn.__name__

    # Parse parameter descriptions from docstring
    param_descriptions = _parse_docstring_params(docstring)

    # Build properties
    properties = {}
    required = []

    for param_name, param in sig.parameters.items():
        if param_name == "self":
            continue

        # Get type annotation
        param_type = param.annotation if param.annotation != inspect.Parameter.empty else str
        param_schema = _python_type_to_property_schema(param_type)

        # Add description if available
        if param_name in param_descriptions:
            param_schema.description = param_descriptions[param_name]

        properties[param_name] = param_schema

        # Check if required (no default value)
        if param.default == inspect.Parameter.empty:
            required.append(param_name)

    # Build parameters schema
    parameters = OpenAIFunctionParametersSchema(
        type="object",
        properties=properties,
        required=required,
    )

    # Build function schema
    name = tool_name or fn.__name__
    function_schema = OpenAIFunctionSchema(
        name=name,
        description=description,
        parameters=parameters,
    )

    return OpenAIFunctionToolSchema(function=function_schema)


def build_schema_from_dict(schema_dict: dict) -> OpenAIFunctionToolSchema:
    """Build OpenAI tool schema from a dictionary.

    Args:
        schema_dict: Dictionary matching OpenAIFunctionToolSchema shape.

    Returns:
        OpenAIFunctionToolSchema validated from the dict.
    """
    return OpenAIFunctionToolSchema.model_validate(schema_dict)

"""The same cached OpenAPI/JSON Schema contract for SFT and Slime."""
from functools import lru_cache
import json
from typing import Any

from src.utils.qwen_tool_serialization import serialize_tool_call


def _is_nullable_prop(prop):
    if not isinstance(prop, dict):
        return False
    if prop.get("nullable") is True:
        return True
    kind = prop.get("type")
    if kind is not None:
        return kind == "null" or (isinstance(kind, list) and "null" in kind)
    return any(_is_nullable_prop(branch) for key in ("anyOf", "oneOf")
               for branch in prop.get(key, []))


def _json_schema_with_nullable(schema):
    """Translate advertised OpenAPI nullable without walking literal data."""
    if not isinstance(schema, dict):
        return schema
    result = {key: value for key, value in schema.items() if key != "nullable"}
    kind = result.get("type")
    if isinstance(kind, list) and all(isinstance(value, str) for value in kind):
        result["type"] = list(dict.fromkeys(kind))
    for key in ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas"):
        if isinstance(result.get(key), dict):
            result[key] = {name: _json_schema_with_nullable(value) for name, value in result[key].items()}
    for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
        if isinstance(result.get(key), list):
            result[key] = [_json_schema_with_nullable(value) for value in result[key]]
    for key in ("items", "additionalItems", "additionalProperties", "unevaluatedItems",
                "unevaluatedProperties", "contains", "propertyNames", "not", "if", "then", "else",
                "contentSchema"):
        value = result.get(key)
        if isinstance(value, (dict, bool)):
            result[key] = _json_schema_with_nullable(value)
        elif key == "items" and isinstance(value, list):
            result[key] = [_json_schema_with_nullable(item) for item in value]
    if schema.get("nullable") is True:
        return {"anyOf": [result, {"type": "null"}]}
    return result


@lru_cache(maxsize=2048)
def schema_validator(schema_json):
    from jsonschema.validators import validator_for

    schema = _json_schema_with_nullable(json.loads(schema_json))
    validator = validator_for(schema)
    validator.check_schema(schema)
    return validator(schema)


def validate_tool_args_against_schema(
    name: str, args_obj: Any, schema_by_name: dict[str, dict],
    *, allow_omitted_nullable_required: bool = False,
) -> list[str]:
    """Use the same nested schema and OpenAPI nullable semantics as RL feedback."""
    if name not in schema_by_name:
        return [f"unknown_tool:{name}"]
    if not isinstance(args_obj, dict):
        return [f"non_dict_args:{name}"]
    params = (schema_by_name[name].get("function") or {}).get("parameters") or {}
    if allow_omitted_nullable_required and params.get("required"):
        props = params.get("properties", {})
        params = params.copy()
        required = [key for key in params.pop("required") if not _is_nullable_prop(props.get(key))]
        if required:
            params["required"] = required
    missing = sorted(set(params.get("required") or []) - args_obj.keys())
    if missing:
        return [f"missing_required:{name}:{missing}"]
    try:
        serialize_tool_call(name, args_obj)
    except (TypeError, ValueError):
        return [f"non_json_args:{name}"]
    validator = schema_validator(json.dumps(params, sort_keys=True))
    return [f"schema:{name}:{'/'.join(map(str, err.absolute_path))}:{err.validator}"
            for err in validator.iter_errors(args_obj)]


def reference_schema_error(trajectory, tools):
    """Check executed, resolved reference calls; never validate $from placeholders."""
    schemas = {tool["function"]["name"]: tool for tool in tools or ()}
    if not schemas:
        return ""
    index = 0
    for step in trajectory:
        if step.get("role") != "assistant":
            continue
        for call in step.get("tools") or ():
            index += 1
            problems = validate_tool_args_against_schema(call["name"], call.get("arguments", {}), schemas)
            if problems:
                return (f"Reference call #{index} violates the public schema: {problems[0]}. "
                        "Use declared types and every required key, including required nullable keys. "
                        "If there is no valid public call, reject this proposal.")
    return ""


def history_schema_errors(prompt, schemas):
    """History calls are structured objects in the training prompt, not wire strings."""
    errors = []
    for message in prompt:
        if message.get("role") != "assistant":
            continue
        for call in message.get("tool_calls") or ():
            fn = call["function"]
            errors.extend(validate_tool_args_against_schema(fn["name"], fn.get("arguments", {}), schemas))
    return errors

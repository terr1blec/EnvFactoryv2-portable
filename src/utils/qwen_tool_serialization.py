"""Canonical JSON literals in Qwen's otherwise unquoted XML parameters.

Adapted from ToolAgent minrui/slime-refinement at 9fa4fb8.
Strings must stay raw: JSON-quoting them would change the argument seen by the
schema-aware parser. Never replace the *string* "None" with a null value.
"""
from functools import lru_cache
import json
import re


# Match the known upstream Qwen3-Coder / Qwen3.5 assignment, not arbitrary
# occurrences of None/True/False in tool descriptions, strings, or reasoning.
_LEGACY_VALUE = re.compile(
    r"(?P<prefix>\{%-?\s*set\s+args_value\s*=\s*)"
    r"args_value\s*\|\s*tojson\s*(?:\|\s*safe\s*)?"
    r"if\s+args_value\s+is\s+mapping\s+or\s*"
    r"\(\s*args_value\s+is\s+sequence\s+and\s+args_value\s+is\s+not\s+string\s*\)"
    r"\s+else\s+args_value\s*\|\s*string(?P<suffix>\s*-?%\})"
)
_CANONICAL_VALUE = "args_value | tojson | safe if args_value is not string else args_value"


def serialize_tool_call(name: str, arguments: dict) -> str:
    """Keep Swift's structured tool-call envelope and nulls, rejecting NaN/Inf."""
    if not isinstance(arguments, dict):
        raise ValueError("Tool-call arguments must be a JSON object")
    return json.dumps({"name": name, "arguments": arguments}, ensure_ascii=False, allow_nan=False)


@lru_cache(maxsize=128)
def _canonicalize_text(template: str) -> str:
    return _LEGACY_VALUE.sub(lambda match: match["prefix"] + _CANONICAL_VALUE + match["suffix"], template)


def canonicalize_chat_template(template):
    """Patch only the known Qwen scalar-rendering expression, idempotently.

    Hugging Face tokenizers can carry either one template or a named template
    dictionary. All unrelated templates and surrounding markup are unchanged.
    """
    if isinstance(template, str):
        return _canonicalize_text(template)
    if isinstance(template, dict):
        return {key: canonicalize_chat_template(value) for key, value in template.items()}
    return template


def patch_tokenizer_chat_template(tokenizer) -> bool:
    """Update the in-memory template; save_pretrained will persist the fixed text."""
    template = getattr(tokenizer, "chat_template", None)
    fixed = canonicalize_chat_template(template)
    if fixed == template:
        return False
    tokenizer.chat_template = fixed
    return True


def schema_type(schema):
    """Flatten resolved nested unions, failing closed on an unknown branch."""
    if not isinstance(schema, dict):
        return None
    kind = schema.get("type")
    if kind is not None:
        if schema.get("nullable") is True:
            return [*(kind if isinstance(kind, list) else [kind]), "null"]
        return kind
    types = []
    for member in schema.get("anyOf") or schema.get("oneOf") or ():
        part = schema_type(member)
        if part is None:
            return "string"
        types.extend(part if isinstance(part, list) else [part])
    if schema.get("nullable") is True:
        types.append("null")
    return types or None


def decode_argument(raw, schema, *, version="schema-v2"):
    """Match ToolAgent's Qwen JSON scalars, without guessing ambiguous unions."""
    if version not in {"schema-v1", "schema-v2"}:
        raise ValueError(f"Unknown Qwen argument protocol: {version}")
    if not isinstance(schema, dict):
        return raw
    if version == "schema-v2":
        kind = schema_type(schema)
        types = set(kind if isinstance(kind, list) else [kind])
    else:
        variants = schema.get("anyOf") or schema.get("oneOf") or [schema]
        types = set()
        for variant in variants:
            if not isinstance(variant, dict) or "type" not in variant:
                return raw
            kind = variant["type"]
            types.update(kind if isinstance(kind, list) else [kind])
    token = raw.strip(" \t\r\n")
    if token == "null" and ("null" in types or schema.get("nullable") is True):
        return None
    types.discard("null")
    if version == "schema-v2" and types == {"number", "integer"}:
        types = {"number"}  # Same JSON family. String|number remains ambiguous.
    if len(types) != 1 or "string" in types:
        return raw
    # No Python literal fallback: None, True and invalid booleans must stay visible.
    try:
        value = loads_strict(token) if version == "schema-v2" else json.loads(token)
        if version == "schema-v1":
            json.dumps(value, allow_nan=False)
    except (ValueError, RecursionError):
        return raw
    kind = types.pop()
    if kind == "number" and type(value) in (int, float):
        return value
    expected = {"integer": int, "boolean": bool, "object": dict, "array": list}
    return value if type(value) is expected.get(kind) else raw


def loads_strict(text: str):
    """Reject ambiguous calls before normalizing the JSON, including nested keys."""
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Duplicate JSON object key")
        return result

    value = json.loads(text, object_pairs_hook=unique)
    json.dumps(value, allow_nan=False)
    return value


def visible_final(text: str) -> tuple[str, bool]:
    """Extract visible text while distinguishing an unclosed terminal thought."""
    depth, visible = 0, []
    for part in re.split(r"(</?think>)", text):
        if part == "<think>":
            depth += 1
        elif part == "</think>":
            if not depth:
                return "", False
            depth -= 1
        elif not depth:
            visible.append(part)
    return "".join(visible).strip(), depth == 0

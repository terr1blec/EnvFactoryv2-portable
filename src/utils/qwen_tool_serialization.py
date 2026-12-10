"""Canonical JSON literals in Qwen's otherwise unquoted XML parameters.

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


def parameter_text(value) -> str:
    """Preserve raw strings; use JSON spelling for every non-string value."""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def serialize_tool_call(name: str, arguments: dict) -> str:
    """Keep Swift's structured envelope and explicit nulls, rejecting NaN/Inf."""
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

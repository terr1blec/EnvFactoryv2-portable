"""Locate malformed call tokens without changing the engine's sampled IDs."""

from bisect import bisect_left
from functools import lru_cache
import json

from src.tools.tool_parser import Qwen35ToolParser, _assistant_action_bounds, _tool_call_blocks
from src.rollout.slime.repetition import canonical_json


def _json_schema_with_nullable(schema):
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
def _schema_validator(schema_json):
    from jsonschema.validators import validator_for

    schema = _json_schema_with_nullable(json.loads(schema_json))
    validator = validator_for(schema)
    validator.check_schema(schema)
    return validator(schema)


def _invalid_qwen_spans(parser, text, tools):
    """Training-only contract feedback; preserve execution and benchmark parsing."""
    if not isinstance(parser, Qwen35ToolParser):
        return []
    schemas = {tool.get("function", tool)["name"]: tool.get("function", tool) for tool in tools or []}
    bounds = _assistant_action_bounds(text, parser.tool_call_start_token, parser.tool_call_end_token)
    spans, wrappers = [], []
    for start, end, body_start, body_end in _tool_call_blocks(
        text, parser.tool_call_start_token, parser.tool_call_end_token
    ):
        wrappers.append((start, end))
        if start < bounds[0] or end > bounds[1]:
            continue
        for function in parser.function_regex.finditer(text, body_start, body_end):
            fragment = function.group()
            calls = parser.extract_tool_calls("<tool_call>" + fragment + "</tool_call>", tools)
            if not calls:
                continue  # Already selected by malformed_call_spans.
            call = calls[0]
            raw = function.group(1) or function.group(2)
            param_names = [
                value.split(">", 1)[0].strip()
                for value in parser.parameter_regex.findall(raw.split(">", 1)[1]) if ">" in value
            ]
            invalid = len(param_names) != len(set(param_names))
            if tools is not None and call.name not in schemas:
                invalid = True
            schema = schemas.get(call.name, {}).get("parameters")
            if schema:
                invalid |= not _schema_validator(json.dumps(schema, sort_keys=True)).is_valid(json.loads(call.arguments))
            if invalid:
                spans.append(function.span())
    # Assistant-written observations outside a tool call are protocol errors.
    # Literal tags in call arguments and examples in reasoning remain untouched.
    cursor = bounds[0]
    while cursor < bounds[1]:
        start = text.find(parser.tool_response_start_token, cursor, bounds[1])
        if start < 0:
            break
        wrapper = next(((left, right) for left, right in wrappers if left <= start < right), None)
        if wrapper:
            cursor = wrapper[1]
            continue
        close = text.find(parser.tool_response_end_token, start, bounds[1])
        end = close + len(parser.tool_response_end_token) if close >= 0 else bounds[1]
        spans.append((start, end))
        cursor = end
    return spans


def locate_malformed_token_spans(
    parser, tokenizer, gen_ids, gen_text: str, tools=None, *, validate_schema=False, truncated=False,
) -> list[tuple[int, int]]:
    """Return half-open original-token spans, or fail on uncertain alignment.

    This receives one assistant generation, never a transcript with tool
    observations. No decoding work is needed for ordinary valid generations.
    On a budget cut, only completed malformed calls/observations receive
    feedback; an unfinished trailing fragment remains under task supervision.
    """
    eos = getattr(tokenizer, "eos_token", None)

    def strip_eos(text):
        return text.removesuffix(eos) if isinstance(eos, str) and eos else text

    # EOS ends generation; it is not part of an unfinished malformed call.
    content = strip_eos(gen_text)
    spans = list(parser.malformed_call_spans(content, tools))
    if validate_schema:
        spans.extend(_invalid_qwen_spans(parser, content, tools))
    spans = sorted(set(spans))
    if truncated and spans:
        complete_blocks = [
            (start, end) for start, end, _, _ in _tool_call_blocks(
                content, parser.tool_call_start_token, parser.tool_call_end_token
            ) if content.endswith(parser.tool_call_end_token, start, end)
        ]
        spans = [(start, end) for start, end in spans if (
            any(left <= start < end <= right for left, right in complete_blocks)
            or isinstance(parser, Qwen35ToolParser) and content.endswith("</function>", start, end)
            or (content.startswith(parser.tool_response_start_token, start, end)
                and content.endswith(parser.tool_response_end_token, start, end))
        )]
    if not spans:
        return []
    return align_token_spans(tokenizer, gen_ids, gen_text, spans)


def locate_tool_call_token_spans(parser, tokenizer, gen_ids, gen_text, tools, calls, selected):
    """Align selected executed calls individually, including mixed parallel batches."""
    if not selected:
        return []
    eos = getattr(tokenizer, "eos_token", None)
    content = gen_text.removesuffix(eos) if isinstance(eos, str) and eos else gen_text
    fragments = []
    bounds = _assistant_action_bounds(content, parser.tool_call_start_token, parser.tool_call_end_token)
    for start, end, body_start, body_end in _tool_call_blocks(
        content, parser.tool_call_start_token, parser.tool_call_end_token
    ):
        if not bounds[0] <= start < end <= bounds[1]:
            continue
        if isinstance(parser, Qwen35ToolParser):
            for function in parser.function_regex.finditer(content, body_start, body_end):
                parsed = parser.extract_tool_calls("<tool_call>" + function.group() + "</tool_call>", tools)
                if parsed:
                    fragments.append((function.span(), parsed))
        else:
            parsed = parser.extract_tool_calls(content[start:end], tools)
            if parsed:
                fragments.append(((start, end), parsed))
    flattened = [call for _, parsed in fragments for call in parsed]
    expected = [(call.name, canonical_json(json.loads(call.arguments))) for call in calls]
    actual = [(call.name, canonical_json(json.loads(call.arguments))) for call in flattened]
    if actual != expected or any(len(parsed) != 1 for _, parsed in fragments):
        raise ValueError("Cannot align repetition feedback to individual executed tool calls.")
    if any(isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(calls) for index in selected):
        raise ValueError("Repetition call index is outside the executed batch.")
    return align_token_spans(tokenizer, gen_ids, gen_text, [fragments[index][0] for index in sorted(selected)])


def align_token_spans(tokenizer, gen_ids, gen_text, spans):
    """Map character ranges to the original sampled IDs, trimming shared BPE tokens."""
    eos = getattr(tokenizer, "eos_token", None)

    def strip_eos(text):
        return text.removesuffix(eos) if isinstance(eos, str) and eos else text

    def decode(ids):
        try:
            return tokenizer.decode(ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)
        except TypeError:
            return tokenizer.decode(ids)

    decoded = decode(gen_ids)
    if strip_eos(decoded) != strip_eos(gen_text):
        raise ValueError("Cannot align malformed call spans to original generated tokens: decoded text differs.")

    verified = {0: 0, len(gen_ids): len(decoded)}

    def verified_length(count):
        if count not in verified:
            prefix = decode(gen_ids[:count])
            # A token can contain only part of a UTF-8 character. Such a prefix
            # decodes with replacement characters; do not count them as text.
            length = 0
            for expected, actual in zip(decoded, prefix):
                if expected != actual:
                    break
                length += 1
            verified[count] = length
        return verified[count]

    boundaries = range(len(gen_ids) + 1)
    result = []
    for start, end in spans:
        if not 0 <= start < end <= len(decoded):
            raise ValueError("Malformed call character span is outside the decoded generation.")
        left = bisect_left(boundaries, start + 1, key=verified_length) - 1
        right = bisect_left(boundaries, end, key=verified_length)
        if left < 0 or right > len(gen_ids) or left >= right:
            raise ValueError("Malformed call character span has no aligned generated tokens.")
        # A BPE token can straddle the call boundary (e.g. "><" between
        # functions). Leave that shared token under task supervision instead
        # of penalizing part of a valid call or preceding reasoning.
        before = decoded[verified_length(left):start]
        after = decoded[end:verified_length(right)]
        if before.strip():
            left += 1
        if after.strip():
            right -= 1
        if left >= right:
            raise ValueError("Malformed call has no complete tokens separate from unrelated assistant text.")
        if result and left < result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], right))
        else:
            result.append((left, right))
    return result

"""Native duplicate-type schemas remain valid without changing prompts or masks."""

import copy
import json

import pytest
from jsonschema import Draft202012Validator, SchemaError

from src.rollout.slime.format_mask import _json_schema_with_nullable, _schema_validator, locate_malformed_token_spans
from src.tools.tool_parser import get_tool_parser


# Exact failing keyword path seen in the native R9a rollout, including its
# duplicate "array" type from the native Transformers complex-union parser.
NATIVE_SCHEMA = {
    "type": "object",
    "properties": {
        "authors": {
            "anyOf": [
                {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": {
                            "anyOf": [
                                {"type": ["array", "array", "integer", "string", "null"]},
                                {"type": "object"},
                            ]
                        },
                    },
                },
                {"type": "null"},
            ]
        }
    },
    "required": ["authors"],
    "additionalProperties": False,
}


class ByteTokenizer:
    eos_token = "<eos>"

    def decode(self, ids, **kwargs):
        return bytes(ids).decode("utf-8", errors="replace")


def test_native_failure_is_reproduced_and_repaired_only_for_validation():
    original = copy.deepcopy(NATIVE_SCHEMA)
    with pytest.raises(SchemaError):
        Draft202012Validator.check_schema(NATIVE_SCHEMA)
    normalized = _json_schema_with_nullable(NATIVE_SCHEMA)
    union = normalized["properties"]["authors"]["anyOf"][0]["items"]["additionalProperties"]["anyOf"][0]
    assert union["type"] == ["array", "integer", "string", "null"]
    Draft202012Validator.check_schema(normalized)
    validator = _schema_validator(json.dumps(NATIVE_SCHEMA, sort_keys=True))
    assert validator.is_valid({"authors": [{"name": "Alice", "year": 2026, "tags": ["x"], "ref": None}]})
    assert validator.is_valid({"authors": None})
    assert not validator.is_valid({"authors": [{"name": True}]})
    assert not validator.is_valid({"authors": "not-an-array"})
    assert not validator.is_valid({})
    assert not validator.is_valid({"authors": [], "unexpected": 1})
    assert NATIVE_SCHEMA == original
    # The same advertised schema stays the cache key; no caller-side mutation.
    assert validator is _schema_validator(json.dumps(NATIVE_SCHEMA, sort_keys=True))


def test_valid_and_invalid_calls_keep_parser_ids_and_only_invalid_mask():
    tools = [{"function": {"name": "lookup", "parameters": copy.deepcopy(NATIVE_SCHEMA)}}]
    original = copy.deepcopy(tools)
    parser = get_tool_parser("qwen3_coder")
    good = '<function=lookup><parameter=authors>[{"name":"Alice"}]</parameter></function>'
    bad = '<function=lookup><parameter=authors>[{"name":true}]</parameter></function>'
    text = "<think>检查 🧪</think><tool_call>" + good + bad + "</tool_call>完成"
    ids = list(text.encode())
    before_ids = ids.copy()
    before_calls = parser.extract_tool_calls(text, tools)
    spans = locate_malformed_token_spans(parser, ByteTokenizer(), ids, text, tools, validate_schema=True)
    assert [bytes(ids[start:end]).decode() for start, end in spans] == [bad]
    assert parser.extract_tool_calls(text, tools) == before_calls
    assert ids == before_ids
    assert tools == original


@pytest.mark.parametrize("keyword", ["properties", "patternProperties", "$defs", "definitions", "dependentSchemas"])
def test_duplicate_types_in_schema_maps_only(keyword):
    original = {keyword: {"field": {"type": ["string", "string", "null"], "nullable": True}}}
    before = copy.deepcopy(original)
    out = _json_schema_with_nullable(original)
    assert out[keyword]["field"]["anyOf"][0]["type"] == ["string", "null"]
    assert original == before


@pytest.mark.parametrize("keyword", ["allOf", "anyOf", "oneOf", "prefixItems"])
def test_duplicate_types_in_schema_arrays(keyword):
    original = {keyword: [{"type": ["integer", "integer", "number"]}]}
    before = copy.deepcopy(original)
    out = _json_schema_with_nullable(original)
    assert out[keyword][0]["type"] == ["integer", "number"]
    assert original == before


@pytest.mark.parametrize("keyword", [
    "items", "additionalItems", "additionalProperties", "unevaluatedItems", "unevaluatedProperties",
    "contains", "propertyNames", "not", "if", "then", "else", "contentSchema",
])
def test_duplicate_types_in_single_schema_keywords(keyword):
    original = {keyword: {"type": ["array", "array"]}}
    before = copy.deepcopy(original)
    assert _json_schema_with_nullable(original)[keyword]["type"] == ["array"]
    assert original == before


def test_literal_data_and_a_property_named_type_are_not_walked_as_keywords():
    literal = {"type": ["array", "array"], "nullable": True, "properties": {"x": {"type": ["string", "string"]}}}
    schema = {
        "type": "object",
        "properties": {"type": {"enum": [["array", "array"]]}},
        "enum": [literal], "const": literal, "default": literal, "examples": [literal],
        "x-extension": literal,
    }
    original = copy.deepcopy(schema)
    out = _json_schema_with_nullable(schema)
    for key in ("enum", "const", "default", "examples", "x-extension"):
        assert out[key] == original[key]
    assert out["properties"]["type"] == original["properties"]["type"]
    assert schema == original


@pytest.mark.parametrize("invalid_type", [[], [True, True], [{"type": "string"}], ["bad", "bad"], ["string", 1]])
def test_other_invalid_schemas_still_raise_schema_error(invalid_type):
    with pytest.raises(SchemaError):
        _schema_validator(json.dumps({"type": invalid_type}, sort_keys=True))


def test_old_draft_tuple_items_and_boolean_schemas_keep_existing_semantics():
    original = {
        "$schema": "http://json-schema.org/draft-04/schema#",
        "type": "array", "items": [{"type": ["string", "string"]}], "additionalItems": False,
    }
    before = copy.deepcopy(original)
    validator = _schema_validator(json.dumps(original, sort_keys=True))
    assert validator.is_valid(["ok"])
    assert not validator.is_valid([1])
    assert not validator.is_valid(["ok", "extra"])
    assert original == before
    assert _json_schema_with_nullable(True) is True
    assert _json_schema_with_nullable(False) is False

"""Cross-check the Qwen wire contract against the isolated SGLang adapter."""
import json
from types import SimpleNamespace

import pytest
from jinja2 import Environment

from scripts.eval.launch_qwen_sglang import decode_argument
from src.tools.tool_parser import GLM53ToolParser, Qwen35ToolParser
from src.utils.qwen_tool_serialization import patch_tokenizer_chat_template, serialize_tool_call


@pytest.mark.parametrize("kind,raw", [
    ("integer", "42"), ("integer", "001"), ("number", "0.25"), ("number", "1e999"),
    ("boolean", " true "), ("boolean", "False"), ("boolean", "0"), ("boolean", "None"),
    ("boolean", "maybe"), ("string", "null"), ("string", "NULL"), ("string", "None"),
    ("array", "[1,null,false]"), ("array", "[None]"), ("object", "{'flag': False}"),
])
@pytest.mark.parametrize("shape", ["plain", "nullable", "anyOf", "oneOf", "type"])
def test_qwen_shared_argument_contract(kind, raw, shape):
    prop = {"type": kind}
    if shape == "nullable":
        prop["nullable"] = True
    elif shape in ("anyOf", "oneOf"):
        prop = {shape: [prop, {"type": "null"}]}
    elif shape == "type":
        prop = {"type": ["null", kind]}
    tools = [{"name": "f", "parameters": {"properties": {"x": prop}}}]
    xml = f"<tool_call><function=f><parameter=x>{raw}</parameter></function></tool_call>"
    [parsed] = Qwen35ToolParser().extract_tool_calls(xml, tools)
    value = json.loads(parsed.arguments)["x"]
    expected = decode_argument(raw, prop)
    assert type(value) is type(expected) and value == expected


def test_jinja_history_with_mixed_literals_and_unrelated_template():
    legacy = """{%- for name,args_value in args.items() %}
<parameter={{ name }}>
{%- set args_value = args_value | tojson | safe if args_value is mapping or (args_value is sequence and args_value is not string) else args_value | string %}
{{ args_value }}
</parameter>{% endfor %}"""
    tok = SimpleNamespace(chat_template={"default": "None=True", "tool_use": legacy})
    assert patch_tokenizer_chat_template(tok)
    assert not patch_tokenizer_chat_template(tok)
    assert tok.chat_template["default"] == "None=True"
    payload = {"v": None, "x": True, "s": "None", "t": "null", "tags": [None, False]}
    schema = {"v": {"type": ["integer", "null"]}, "x": {"type": "boolean"},
              "s": {"type": "string"}, "t": {"type": "string"}, "tags": {"type": "array"}}
    body = Environment().from_string(tok.chat_template["tool_use"]).render(args=payload)
    xml = f"<tool_call><function=f>{body}</function></tool_call>"
    [call] = Qwen35ToolParser().extract_tool_calls(xml, [{"name": "f", "parameters": {"properties": schema}}])
    assert json.loads(call.arguments) == payload
    assert json.loads(serialize_tool_call("f", payload))["arguments"] == payload
    with pytest.raises(ValueError):
        serialize_tool_call("f", {"foo": [float("nan")]})


def test_glm_retains_legacy_boolean_and_qwen_preserves_ambiguous_strings():
    [call] = GLM53ToolParser().extract_tool_calls(
        "<tool_call>f<arg_key>x</arg_key><arg_value>True</arg_value></tool_call>",
        [{"name": "f", "parameters": {"properties": {"x": {"type": "boolean"}}}}])
    assert json.loads(call.arguments)["x"] is True
    assert Qwen35ToolParser._coerce("002", ["integer", "string"]) == "002"


def test_schema_v2_collapses_only_the_numeric_family():
    for value in (1680, 6111.8):
        raw = str(value)
        schema = {"type": ["number", "integer", "null"]}
        assert decode_argument(raw, schema, version="schema-v1") == raw
        assert decode_argument(raw, schema, version="schema-v2") == value
        assert Qwen35ToolParser._coerce(raw, schema["type"]) == value
        assert Qwen35ToolParser._coerce(raw, ["number", "string", "null"]) == raw


@pytest.mark.parametrize("schema,raw,expected", [
    ({"anyOf": [{"type": "null"}, {"oneOf": [{"type": "number"}, {"type": "integer"}]}]}, "8.5", 8.5),
    ({"oneOf": [{"type": "null"}, {"anyOf": [{"type": "boolean"}]}]}, "false", False),
    ({"anyOf": [{"type": "null"}, {"$ref": "#/$defs/text"}]}, "null", "null"),
    ({"type": "object"}, '{"key":false,"key":true}', '{"key":false,"key":true}'),
])
def test_qwen_strict_nested_unions_are_identical_across_eval_and_rl(schema, raw, expected):
    tools = [{"name": "f", "parameters": {"properties": {"a": schema}}}]
    wire = f"<tool_call><function=f><parameter=a>{raw}</parameter></function></tool_call>"
    [call] = Qwen35ToolParser().extract_tool_calls(wire, tools)
    actual = json.loads(call.arguments)["a"]
    assert type(actual) is type(expected) and actual == expected
    assert actual == decode_argument(raw, schema, version="schema-v2")

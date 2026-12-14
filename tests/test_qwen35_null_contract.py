"""Qwen JSON null/bool tokens must not be rescued from Python literals."""

import copy
import json

import pytest

from src.rollout.slime.format_mask import _schema_validator, locate_malformed_token_spans
from src.tools.tool_parser import DeepSeek_V4ToolParser, GLM53ToolParser, Qwen35ToolParser, get_tool_parser


_TYPES = ("string", "integer", "number", "boolean", "object", "array")
_SCHEMAS = [pytest.param({}, id="unknown"), pytest.param({"type": "null"}, id="null-only")]
for _kind in _TYPES:
    _SCHEMAS.append(pytest.param({"type": _kind}, id=_kind))
    for _members in ((_kind, "null"), ("null", _kind)):
        for _keyword in ("type", "anyOf", "oneOf"):
            _schema = {_keyword: list(_members) if _keyword == "type" else [{"type": t} for t in _members]}
            _SCHEMAS.append(pytest.param(_schema, id=f"{'-'.join(_members)}-{_keyword}"))
_SCHEMAS.append(pytest.param({"type": "mystery"}, id="unknown-type"))
_SCHEMAS.append(pytest.param({"type": "boolean", "nullable": True}, id="openapi-nullable"))


def _tools(schema, *, wrapped=True):
    function = {
        "name": "probe",
        "parameters": {
            "type": "object", "properties": {"value": schema}, "required": ["value"],
        },
    }
    return [{"type": "function", "function": function} if wrapped else function]


def _function(raw):
    return f"<function=probe><parameter=value>{raw}</parameter></function>"


def _parse(raw, tools=None, *, parser=None):
    parser = parser or Qwen35ToolParser()
    [call] = parser.extract_tool_calls(f"<tool_call>{_function(raw)}</tool_call>", tools)
    assert call.name == "probe"
    return json.loads(call.arguments)["value"]


@pytest.mark.parametrize("schema", _SCHEMAS)
def test_scalar_spelling_and_whitespace_for_every_schema_shape(schema):
    tools = _tools(schema)
    original = copy.deepcopy(tools)
    # Keep every schema/token pair, without collecting a separate fixture for
    # each spelling. Failure messages still identify the precise raw token.
    for raw in ("None", " None ", "\tNone\r", "\nNone\n", "\n\nNone\n\n",
                "NULL", "Null", "nUlL", "True", "False", "TRUE", "FALSE"):
        assert _parse(raw, tools) == Qwen35ToolParser._strip_newlines(raw), repr(raw)
    for raw in ("null", " null ", "\t null\r\n"):
        actual = _parse(raw, tools)
        if schema.get("type") == "string":
            assert actual == Qwen35ToolParser._strip_newlines(raw), repr(raw)
        else:
            assert actual is None, repr(raw)
    assert tools == original


@pytest.mark.parametrize("schema", [
    {"type": "string"}, {"type": "string", "nullable": True},
    {"type": ["string", "integer"]}, {"type": ["integer", "string"]},
    {"type": ["object", "string"]}, {"type": ["mystery", "string"]},
    {"anyOf": [{"type": "string"}, {"type": "integer"}]},
    {"oneOf": [{"type": "integer"}, {"type": "string"}]},
])
@pytest.mark.parametrize("raw", ["null", " null ", "\t null\r\n", "\n\nnull\n\n"])
def test_nonnullable_string_null_token_preserves_raw_whitespace(schema, raw):
    tools = _tools(schema)
    original = copy.deepcopy(tools)
    assert _parse(raw, tools) == Qwen35ToolParser._strip_newlines(raw)
    assert tools == original


@pytest.mark.parametrize("schema_type", ["string", "str", "text", "varchar", "char", "enum", " STRING "])
def test_string_aliases_and_nullable_member_order(schema_type):
    for members in (schema_type, [schema_type, "integer"], ["integer", schema_type]):
        assert Qwen35ToolParser._coerce(" null ", members) == " null "
    for members in ([schema_type, "null"], ["null", schema_type], (schema_type, "integer", "null")):
        assert Qwen35ToolParser._coerce(" null ", members) is None
    assert Qwen35ToolParser._coerce("null", schema_type, strict_json_tokens=False) is None


@pytest.mark.parametrize("tools", [None, [], _tools({}), _tools({}, wrapped=False)])
@pytest.mark.parametrize("raw", ["None", " None ", "True", " False ", "NULL"])
def test_no_schema_or_unknown_schema_does_not_enable_literal_rescue(tools, raw):
    assert _parse(raw, tools) == raw


@pytest.mark.parametrize("schema", [{}, {"type": "boolean"}, {"type": "string"}])
@pytest.mark.parametrize("raw", ["\u00a0null\u00a0", "\vtrue\v", "\ffalse\f"])
def test_non_json_whitespace_does_not_make_scalar_tokens_valid(schema, raw):
    assert _parse(raw, _tools(schema)) == raw


def test_unadvertised_parameter_has_the_same_strict_contract():
    tools = [{"name": "probe", "parameters": {"type": "object", "properties": {}}}]
    assert _parse(" None ", tools) == " None "
    assert _parse("null", tools) is None


@pytest.mark.parametrize("schema", [
    {"type": "boolean"}, {"type": ["boolean", "null"]},
    {"anyOf": [{"type": "boolean"}, {"type": "null"}]},
    {"oneOf": [{"type": "boolean"}, {"type": "null"}]},
])
def test_boolean_tokens_never_silently_coerce_invalid_values(schema):
    tools = _tools(schema)
    for raw in ("None", "none", "NONE", "True", "False", "0", "1", "", "maybe", " false tail "):
        assert _parse(raw, tools) == raw, repr(raw)
    for raw, expected in (("true", True), ("false", False), (" true ", True), ("\tfalse\r", False)):
        assert _parse(raw, tools) is expected, repr(raw)


@pytest.mark.parametrize("raw, schema, expected", [
    ("None", {"type": "string"}, "None"),
    ("None", {"type": ["string", "null"]}, "None"),
    ('"None"', {}, "None"),
    ("'None'", {}, "None"),
    ("null", {}, None),
    ("true", {}, True), ("false", {}, False), (" true ", {}, True), ("\tfalse\r", {}, False),
    ("0", {}, 0),
    ("0.5", {}, 0.5),
    ('{"x": null, "flag": true}', {}, {"x": None, "flag": True}),
    ('[null, false, 1, "None"]', {}, [None, False, 1, "None"]),
    ("0", {"type": ["integer", "null"]}, 0),
    ("42", {"anyOf": [{"type": "integer"}, {"type": "null"}]}, 42),
    ("0.5", {"oneOf": [{"type": "number"}, {"type": "null"}]}, 0.5),
    ('{"null": null, "literal": "None", "flag": false, "count": 0}', {"type": ["object", "null"]},
     {"null": None, "literal": "None", "flag": False, "count": 0}),
    ('[null, "None", false, 0, ""]', {"type": ["array", "null"]}, [None, "None", False, 0, ""]),
    ("{'literal': 'None', 'count': 1}", {"type": "object"}, {"literal": "None", "count": 1}),
    ("(1, 'None')", {"type": "array"}, [1, "None"]),
])
def test_legitimate_strings_json_values_and_compatible_literals_survive(raw, schema, expected):
    actual = _parse(raw, _tools(schema))
    assert actual == expected
    assert type(actual) is type(expected)


@pytest.mark.parametrize("schema", [{}, {"type": "object"}, {"type": "array"}, {"type": ["object", "array", "null"]}])
@pytest.mark.parametrize("raw", [
    "{'x': None}", "[None]", "(None,)", "{'x': [None]}", "{None: 1}",
    "{'x': True}", "[False]", "(True,)", "{False: 'None'}", "(None)",
])
def test_python_null_and_bool_are_not_rescued_inside_literal_fallback(schema, raw):
    assert _parse(raw, _tools(schema)) == raw


@pytest.mark.parametrize("schema_type, legacy_value", [
    ("boolean", False), ("object", None), ("array", None), (None, None),
])
def test_overlay_removal_alone_would_leave_independent_legacy_coercion_paths(schema_type, legacy_value):
    # GLM retains the old coercion independently of the removed Qwen overlay.
    # This establishes parser mechanisms, not any benchmark-score attribution.
    assert Qwen35ToolParser._coerce("None", schema_type, strict_json_tokens=False) is legacy_value
    assert Qwen35ToolParser._coerce("None", schema_type) == "None"


class _ByteTokenizer:
    eos_token = None

    @staticmethod
    def decode(ids, **kwargs):
        return bytes(ids).decode("utf-8", errors="replace")


@pytest.mark.parametrize("schema", [
    {"type": ["integer", "null"]},
    {"anyOf": [{"type": "boolean"}, {"type": "null"}]},
    {"oneOf": [{"type": "object"}, {"type": "null"}]},
])
@pytest.mark.parametrize("bad_raw", ["None", " None ", "NULL", "True", "False"])
def test_schema_feedback_rejects_none_but_accepts_null_without_changing_parser_recovery(schema, bad_raw):
    parser = Qwen35ToolParser()
    tools = _tools(schema)
    validator = _schema_validator(json.dumps(tools[0]["function"]["parameters"], sort_keys=True))
    assert validator.is_valid({"value": _parse("null", tools)})
    assert not validator.is_valid({"value": _parse(bad_raw, tools)})
    good = _function("null")
    bad = _function(bad_raw)
    prefix = f"<think>检查</think><tool_call>{good}"
    text = prefix + bad + "</tool_call>"
    ids = list(text.encode())
    original = ids.copy()
    # Parsing preserves raw values; type validation is a separate opt-in gate.
    assert parser.malformed_call_spans(text, tools) == []
    assert locate_malformed_token_spans(parser, _ByteTokenizer(), ids, text, tools) == []
    spans = locate_malformed_token_spans(parser, _ByteTokenizer(), ids, text, tools, validate_schema=True)
    assert spans == [(len(prefix.encode()), len((prefix + bad).encode()))]
    assert bytes(ids[slice(*spans[0])]).decode() == bad
    assert ids == original


def test_pydantic_optional_string_without_top_level_type_keeps_null_priority():
    from pydantic import BaseModel

    class Payload(BaseModel):
        value: str | None = None

    schema = Payload.model_json_schema()["properties"]["value"]
    assert "type" not in schema and "anyOf" in schema
    assert _parse("null", _tools(schema)) is None
    assert _parse("None", _tools(schema)) == "None"
    assert _parse('"None"', _tools(schema)) == '"None"'


def test_nonnullable_string_null_passes_schema_feedback_without_changing_tokens():
    tools = _tools({"type": "string"})
    parser = Qwen35ToolParser()
    text = f"<tool_call>{_function('null')}</tool_call>"
    ids = list(text.encode())
    original = ids.copy()
    validator = _schema_validator(json.dumps(tools[0]["function"]["parameters"], sort_keys=True))
    assert validator.is_valid({"value": _parse("null", tools)})
    assert not validator.is_valid({"value": None})
    assert locate_malformed_token_spans(parser, _ByteTokenizer(), ids, text, tools, validate_schema=True) == []
    assert ids == original


def test_string_none_insurance_label_remains_a_valid_string():
    tools = _tools({"type": "string", "enum": ["None", "Basic"]})
    validator = _schema_validator(json.dumps(tools[0]["function"]["parameters"], sort_keys=True))
    assert _parse("None", tools) == "None"
    assert validator.is_valid({"value": _parse("None", tools)})
    assert not validator.is_valid({"value": None})


def test_legitimate_string_none_is_not_a_schema_error():
    tools = _tools({"type": ["string", "null"]})
    text = f"<tool_call>{_function('None')}</tool_call>"
    assert locate_malformed_token_spans(Qwen35ToolParser(), _ByteTokenizer(), list(text.encode()),
                                        text, tools, validate_schema=True) == []


@pytest.mark.parametrize("parser_name", ["qwen35", "qwen3_coder", "mimo", "mimo_v26"])
def test_all_qwen_aliases_use_the_strict_scalar_contract(parser_name):
    parser = get_tool_parser(parser_name)
    assert _parse("None", _tools({"type": ["boolean", "null"]}), parser=parser) == "None"
    assert _parse("True", parser=parser) == "True"
    assert _parse("null", parser=parser) is None
    assert _parse("null", _tools({"type": "string"}), parser=parser) == "null"
    assert _parse("null", _tools({"type": ["string", "null"]}), parser=parser) is None


def test_missing_closing_tags_still_recover_without_rescuing_none():
    parser = Qwen35ToolParser()
    tools = _tools({"type": ["boolean", "null"]})
    text = "<tool_call><function=probe><parameter=value>None"
    [call] = parser.extract_tool_calls(text, tools)
    assert json.loads(call.arguments) == {"value": "None"}
    assert parser.malformed_call_spans(text, tools) == []


@pytest.mark.parametrize("raw", ["null", "NULL", "Null"])
def test_glm_nonnullable_string_keeps_legacy_null_coercion(raw):
    tools = _tools({"type": "string"})
    text = f"<tool_call>probe<arg_key>value</arg_key><arg_value>{raw}</arg_value></tool_call>"
    [call] = GLM53ToolParser().extract_tool_calls(text, tools)
    assert json.loads(call.arguments)["value"] is None


def test_other_formats_keep_their_existing_scalar_and_literal_compatibility():
    tools = [{"name": "probe", "parameters": {"properties": {
        "flag": {"type": "boolean"}, "value": {"type": "object"}, "nothing": {"type": "string"},
    }}}]
    glm = (
        "<tool_call>probe<arg_key>flag</arg_key><arg_value>True</arg_value>"
        "<arg_key>value</arg_key><arg_value>{'x': None}</arg_value>"
        "<arg_key>nothing</arg_key><arg_value>NULL</arg_value></tool_call>"
    )
    [call] = GLM53ToolParser().extract_tool_calls(glm, tools)
    assert json.loads(call.arguments) == {"flag": True, "value": {"x": None}, "nothing": None}
    dsml = '<invoke name="probe"><parameter name="value" string="true">None</parameter></invoke>'
    [call] = DeepSeek_V4ToolParser().extract_tool_calls(dsml)
    assert json.loads(call.arguments) == {"value": "None"}
    json_call = '<tool_call>{"name":"probe","arguments":{"value":null,"flag":true}}</tool_call>'
    [call] = get_tool_parser("qwen3").extract_tool_calls(json_call)
    assert json.loads(call.arguments) == {"value": None, "flag": True}

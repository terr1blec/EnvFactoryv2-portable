"""Strict typed DSML arguments reject a batch before public tools execute."""

import json
from types import SimpleNamespace

import pytest

from src.gen import Gen
from src.gen.prompts import TOOL_PARSE_ERROR
from src.tools.tool_parser import DeepSeek_V4ToolParser


# Actual assistant text from gen464c_0001 ProposeAgent, before parser changes.
# Source receipt: docs/2026-10-24/gradegen_iteration/gen464c_dsml_argument_receipt.json
# Clean raw SHA256: 61cd557849c445fa57625015718b0c6e4bf934f72b485326787a5de31f958d12
CLEAN_RAW = """<｜｜DSML｜｜ calls>
<｜｜DSML｜｜ invoke name="shopifymerchantops_list_orders">
<｜｜DSML｜｜ parameter name="created_at_min" string="true">2026-07-31T00:00:00Z</｜｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="limit" string="false">50</｜｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="status" string="true">any</｜｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
<｜｜DSML｜｜ invoke name="freightshipoperationsdesk_list_shipments">
<｜｜DSML｜｜ parameter name="limit" string="false">50</｜｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="reference" string="true">#1041</｜｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
</｜｜DSML｜｜ calls>"""

# Mixed valid/invalid raw SHA256: 4ed332e1025194db1244bd3575707c2fb303777b141a6d0e8a39e0ca44bf06b3
MALFORMED_RAW = """<｜｜DSML｜｜ calls>
<｜｜DSML｜｜ invoke name="freightshipoperationsdesk_list_shipments">
<｜｜DSML｜｜ parameter name="limit" string="false">50</｜｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="reference" string="true">#1042｜</｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
<｜｜DSML｜｜ invoke name="freightshipoperationsdesk_list_shipments">
<｜｜DSML｜｜ parameter name="limit" string="false">50｜</｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="reference" string="true">#1043｜</｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
<｜｜DSML｜｜ invoke name="freightshipoperationsdesk_list_shipments">
<｜｜DSML｜｜ parameter name="limit" string="false">50｜</｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="reference" string="true">#1044｜</｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
<｜｜DSML｜｜ invoke name="freightshipoperationsdesk_list_shipments">
<｜｜DSML｜｜ parameter name="limit" string="false">50｜</｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="reference" string="true">#1045｜</｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
<｜｜DSML｜｜ invoke name="freightshipoperationsdesk_list_shipments">
<｜｜DSML｜｜ parameter name="limit" string="false">50｜</｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="reference" string="true">#1046｜</｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
<｜｜DSML｜｜ invoke name="freightshipoperationsdesk_list_shipments">
<｜｜DSML｜｜ parameter name="limit" string="false">50｜</｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="reference" string="true">#1047｜</｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
<｜｜DSML｜｜ invoke name="freightshipoperationsdesk_list_shipments">
<｜｜DSML｜｜ parameter name="limit" string="false">50｜</｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="reference" string="true">#1048｜</｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
</｜｜DSML｜｜ calls>"""


def _calls(text):
    return [(call.name, json.loads(call.arguments)) for call in DeepSeek_V4ToolParser().extract_tool_calls(text)]


def test_clean_raw_dsml_batch_preserves_arguments_and_dispatch():
    expected = [
        ("shopifymerchantops_list_orders", {
            "created_at_min": "2026-07-31T00:00:00Z", "limit": 50, "status": "any",
        }),
        ("freightshipoperationsdesk_list_shipments", {"limit": 50, "reference": "#1041"}),
    ]
    assert _calls(CLEAN_RAW) == expected
    gen = SimpleNamespace(template=SimpleNamespace(tool_parser=DeepSeek_V4ToolParser(), native_tool_calls=False))
    executed = []

    def call_tool(call):
        executed.append((call.name, json.loads(call.arguments)))
        return "ok"

    trajectory = []
    feedback, stop = Gen._handle_agent_output(gen, trajectory, CLEAN_RAW, "", call_tool)
    assert executed == expected
    assert stop is None
    assert feedback == "<tool_result>ok</tool_result>\n<tool_result>ok</tool_result>"
    assert trajectory[0]["tools"] == [{"name": name, "arguments": args} for name, args in expected]


def test_malformed_raw_dsml_rejects_the_preceding_valid_call_too():
    # The first call is valid (limit=50), but a later explicit JSON limit is 50｜.
    assert _calls(MALFORMED_RAW) == []


@pytest.mark.parametrize("in_reasoning", [False, True])
def test_mixed_batch_never_executes_a_valid_write_before_invalid_json(in_reasoning):
    raw = (
        '<｜｜DSML｜｜ invoke name="Env_update_record">'
        '<｜｜DSML｜｜ parameter name="value" string="true">keep ｜ verbatim</｜｜DSML｜｜ parameter>'
        '</｜｜DSML｜｜ invoke>\n' + MALFORMED_RAW
    )
    gen = SimpleNamespace(template=SimpleNamespace(tool_parser=DeepSeek_V4ToolParser(), native_tool_calls=False))
    executed = []
    trajectory = []
    feedback, stop = Gen._handle_agent_output(
        gen, trajectory, "" if in_reasoning else raw, raw if in_reasoning else "",
        lambda call: executed.append(call.name),
    )
    assert executed == []
    assert feedback == TOOL_PARSE_ERROR
    assert stop is None
    assert trajectory[0]["tools"] == []
    assert trajectory[-1] == {"role": "user", "content": TOOL_PARSE_ERROR}


@pytest.mark.parametrize("raw", ["50｜", "", "undefined", '{"x":1}tail'])
def test_explicit_non_string_invalid_json_is_not_coerced(raw):
    text = f'<invoke name="read"><parameter name="value" string="false">{raw}</parameter></invoke>'
    assert _calls(text) == []


@pytest.mark.parametrize("raw", ['50', '-2.5', '1e308', '-1e308', 'true', 'null',
                                 '[1, false]', '{"x": [1]}', '"quoted ｜"'])
def test_explicit_non_string_valid_json_values_are_preserved(raw):
    text = f'<invoke name="read"><parameter name="value" string="false">{raw}</parameter></invoke>'
    assert _calls(text) == [("read", {"value": json.loads(raw)})]


def test_string_true_keeps_literal_bars_and_whitespace():
    text = '<invoke name="read"><parameter name="value" string="true"> #1042｜ | </parameter></invoke>'
    assert _calls(text) == [("read", {"value": " #1042｜ | "})]


@pytest.mark.parametrize("raw, expected", [('50', 50), ('[1]', [1]), ('50｜', '50｜'), ('', '')])
def test_omitted_string_attribute_keeps_best_effort_compatibility(raw, expected):
    text = f'<invoke name="read"><parameter name="value">{raw}</parameter></invoke>'
    assert _calls(text) == [("read", {"value": expected})]


# Actual gen464h ProposeAgent:0:1 text, user-message index50.
# Source: docs/2026-10-24/gradegen_iteration/gen464h_candidate1_malformed_invoice_call.json
# Raw SHA256: a29905bec234b63df776e3ae8891c7c2ecd85dd8b6501ff6c0a42bcf3243f4c4
MALFORMED_INVOICE_RAW = """<｜｜DSML｜｜ calls>
<｜｜DSML｜｜ invoke name="receivablescollectiondesk_pay_invoice">
<｜｜DSML｜｜ invoice_id" string="true">in_1001</｜｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="off_session" string="false">true</｜｜DSML｜｜ parameter>
</｜｜DSML｜｜ parameter name="t" string="true">x</｜｜DSML｜｜ parameter>
</｜｜DSML｜｜ parameter>
</invoke>
</｜｜DSML｜｜ calls>"""


def _dispatch(raw, *, in_reasoning=False):
    gen = SimpleNamespace(template=SimpleNamespace(tool_parser=DeepSeek_V4ToolParser(), native_tool_calls=False))
    executed, trajectory = [], []

    def call_tool(call):
        executed.append((call.name, json.loads(call.arguments)))
        return "ok"

    feedback, stop = Gen._handle_agent_output(
        gen, trajectory, "" if in_reasoning else raw, raw if in_reasoning else "", call_tool,
    )
    return executed, trajectory, feedback, stop


@pytest.mark.parametrize("in_reasoning", [False, True])
def test_malformed_invoice_parameter_prevents_any_partial_batch_dispatch(in_reasoning):
    raw = '<invoke name="Env_update_record"><parameter name="value" string="true">keep</parameter></invoke>\n' + MALFORMED_INVOICE_RAW
    executed, trajectory, feedback, stop = _dispatch(raw, in_reasoning=in_reasoning)
    assert executed == []
    assert feedback == TOOL_PARSE_ERROR
    assert stop is None
    assert trajectory[0]["tools"] == []
    assert trajectory[-1] == {"role": "user", "content": TOOL_PARSE_ERROR}


@pytest.mark.parametrize("body", [
    '<parameter name="limit" string="false">50</parameter>broken',
    '<parameter name="limit" string="false">50</parameter>broken<parameter name="id" string="true">a</parameter>',
    '<parameter name="" string="true">a</parameter>',
    '<parameter></parameter>',
    '{"invoice_id":',
    '[1, 2]',
])
def test_malformed_call_body_never_dispatches_an_earlier_valid_write(body):
    raw = '<invoke name="Env_update_record" />\n<invoke name="read">' + body + '</invoke>'
    executed, trajectory, feedback, stop = _dispatch(raw)
    assert executed == []
    assert feedback == TOOL_PARSE_ERROR
    assert stop is None
    assert trajectory[0]["tools"] == []


@pytest.mark.parametrize("raw, expected", [
    ('<invoke name="read">{"invoice_id":"in_1007","limit":50}</invoke>',
     {"invoice_id": "in_1007", "limit": 50}),
    ('<invoke name="read"> \n </invoke>', {}),
    ('<invoke name="read" />', {}),
])
def test_complete_json_and_parameterless_calls_still_dispatch_unchanged(raw, expected):
    executed, trajectory, feedback, stop = _dispatch(raw)
    assert executed == [("read", expected)]
    assert trajectory[0]["tools"] == [{"name": "read", "arguments": expected}]
    assert feedback == "<tool_result>ok</tool_result>"
    assert stop is None


def _assert_batch_rejected(raw, *, in_reasoning=False):
    assert _calls(raw) == []
    executed, trajectory, feedback, stop = _dispatch(raw, in_reasoning=in_reasoning)
    assert executed == []
    assert feedback == TOOL_PARSE_ERROR
    assert stop is None
    assert trajectory[0]["tools"] == []
    assert trajectory[-1] == {"role": "user", "content": TOOL_PARSE_ERROR}


@pytest.mark.parametrize("markup", [
    '</parameter>',
    '<parameter name="value" string="true">orphan</parameter>',
    '</invoke>',
    '<invoke name="read">',
    '<invoke name="read" extra="bad">{}</invoke>',
    '<invoke name="read" extra="bad" />',
    '<invoke',
    '<parameter',
])
@pytest.mark.parametrize("position", ["before", "between", "after"])
@pytest.mark.parametrize("dsml", [False, True])
@pytest.mark.parametrize("in_reasoning", [False, True])
def test_unmatched_markup_rejects_every_call_in_the_batch(markup, position, dsml, in_reasoning):
    if dsml:
        markup = markup.replace("invoke", "｜｜DSML｜｜ invoke").replace("parameter", "｜｜DSML｜｜ parameter")
    calls = [
        '<invoke name="Env_update_record"><parameter name="value" string="true">keep</parameter></invoke>',
        '<invoke name="read" />',
    ]
    calls.insert(["before", "between", "after"].index(position), markup)
    _assert_batch_rejected("\n".join(calls), in_reasoning=in_reasoning)


@pytest.mark.parametrize("markup", ['<｜｜DSML｜｜ invok', '</｜｜DSML｜｜ invok'])
@pytest.mark.parametrize("position", ["before", "between", "after"])
@pytest.mark.parametrize("in_reasoning", [False, True])
def test_truncated_dsml_residue_prevents_prefix_dispatch(markup, position, in_reasoning):
    calls = ['<invoke name="Env_update_record" />', '<invoke name="read" />']
    calls.insert(["before", "between", "after"].index(position), markup)
    _assert_batch_rejected("\n".join(calls), in_reasoning=in_reasoning)


@pytest.mark.parametrize("values", [
    ('string="true">first', 'string="true">second'),
    ('string="true">same', 'string="true">same'),
    ('string="false">1', 'string="false">2'),
    ('string="false">1', 'string="false">1'),
    ('string="true">1', 'string="false">1'),
    ('>1', '>1'),
])
@pytest.mark.parametrize("in_reasoning", [False, True])
def test_duplicate_parameter_names_reject_the_whole_batch(values, in_reasoning):
    body = "".join(f'<parameter name="value" {value}</parameter>' for value in values)
    raw = '<invoke name="Env_update_record" />\n<invoke name="read">' + body + '</invoke>'
    _assert_batch_rejected(raw, in_reasoning=in_reasoning)


@pytest.mark.parametrize("body", [
    '{"value":1,"value":2}',
    '{"value":1,"value":1}',
    '{"value":1,"\\u0076alue":2}',
    '{"nested":{"value":1,"value":2}}',
    '{"nested":[{"value":1,"value":1}]}',
])
@pytest.mark.parametrize("parameter_body", [False, True])
@pytest.mark.parametrize("in_reasoning", [False, True])
def test_duplicate_json_keys_reject_the_whole_batch(body, parameter_body, in_reasoning):
    if parameter_body:
        body = f'<parameter name="value" string="false">{body}</parameter>'
    raw = '<invoke name="Env_update_record" />\n<invoke name="read">' + body + '</invoke>'
    _assert_batch_rejected(raw, in_reasoning=in_reasoning)


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity", "1e309", "-1e309"])
@pytest.mark.parametrize("shape", ["scalar_parameter", "nested_parameter", "direct_body"])
@pytest.mark.parametrize("in_reasoning", [False, True])
def test_nonfinite_json_values_reject_the_whole_batch(constant, shape, in_reasoning):
    body = constant if shape == "scalar_parameter" else f'{{"nested":[{constant}]}}'
    if shape != "direct_body":
        body = f'<parameter name="value" string="false">{body}</parameter>'
    raw = '<invoke name="Env_update_record" />\n<invoke name="read">' + body + '</invoke>'
    _assert_batch_rejected(raw, in_reasoning=in_reasoning)


@pytest.mark.parametrize("raw, expected", [
    (
        '<invoke name="read"><parameter name="value" string="true">'
        'literal <invoke name="shadow" extra="bad"> <parameter name="shadow" extra="bad">'
        '</parameter></invoke>',
        {"value": 'literal <invoke name="shadow" extra="bad"> <parameter name="shadow" extra="bad">'},
    ),
    (
        '<invoke name="read">'
        + json.dumps({"value": '</parameter> <invoke name="shadow" extra="bad"> <parameter'})
        + '</invoke>',
        {"value": '</parameter> <invoke name="shadow" extra="bad"> <parameter'},
    ),
    (
        '<invoke name="read"><parameter name="value" string="false">'
        + json.dumps({"text": 'literal <parameter name="shadow" extra="bad"> <invoke'})
        + '</parameter></invoke>',
        {"value": {"text": 'literal <parameter name="shadow" extra="bad"> <invoke'}},
    ),
    (
        '<invoke name="read">'
        '<parameter name="value" string="true"><think>literal</think></parameter>'
        '<parameter name="limit" string="false">2</parameter>'
        '<parameter name="enabled" string="false">true</parameter>'
        '</invoke>',
        {"value": "<think>literal</think>", "limit": 2, "enabled": True},
    ),
    (
        '<invoke name="read"><parameter name="value" string="true">'
        '<｜｜DSML｜｜ invok</parameter></invoke>',
        {"value": "<｜｜DSML｜｜ invok"},
    ),
    (
        '<invoke name="read">' + json.dumps({"value": "</｜｜DSML｜｜ invok"}) + '</invoke>',
        {"value": "</｜｜DSML｜｜ invok"},
    ),
])
@pytest.mark.parametrize("in_reasoning", [False, True])
def test_valid_argument_contents_and_distinct_parameters_still_dispatch(raw, expected, in_reasoning):
    executed, trajectory, feedback, stop = _dispatch(raw, in_reasoning=in_reasoning)
    assert executed == [("read", expected)]
    assert trajectory[0]["tools"] == [{"name": "read", "arguments": expected}]
    assert trajectory[0]["reasoning_content"] == (raw if in_reasoning else "")
    assert feedback == "<tool_result>ok</tool_result>"
    assert stop is None


@pytest.mark.parametrize("in_reasoning", [False, True])
def test_distinct_json_keys_and_repeated_parameter_names_in_separate_calls_are_valid(in_reasoning):
    raw = (
        '<invoke name="read">{"value":{"left":1,"right":2},"other":{"left":3}}</invoke>'
        '<invoke name="read"><parameter name="value" string="false">4</parameter></invoke>'
    )
    expected = [("read", {"value": {"left": 1, "right": 2}, "other": {"left": 3}}), ("read", {"value": 4})]
    executed, trajectory, feedback, stop = _dispatch(raw, in_reasoning=in_reasoning)
    assert executed == expected
    assert trajectory[0]["tools"] == [{"name": name, "arguments": args} for name, args in expected]
    assert feedback == "<tool_result>ok</tool_result>\n<tool_result>ok</tool_result>"
    assert stop is None


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize("shape", ["string_parameter", "json_parameter", "direct_body"])
@pytest.mark.parametrize("in_reasoning", [False, True])
def test_constant_names_are_valid_string_values(constant, shape, in_reasoning):
    if shape == "direct_body":
        body = json.dumps({"value": constant})
    elif shape == "string_parameter":
        body = f'<parameter name="value" string="true">{constant}</parameter>'
    else:
        body = f'<parameter name="value" string="false">{json.dumps(constant)}</parameter>'
    raw = f'<invoke name="read">{body}</invoke>'
    executed, trajectory, feedback, stop = _dispatch(raw, in_reasoning=in_reasoning)
    assert executed == [("read", {"value": constant})]
    assert trajectory[0]["tools"] == [{"name": "read", "arguments": {"value": constant}}]
    assert feedback == "<tool_result>ok</tool_result>"
    assert stop is None


@pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity", "1e309", "-1e309",
                                '{"nested":[NaN,Infinity,-Infinity]}'])
@pytest.mark.parametrize("in_reasoning", [False, True])
def test_omitted_string_attribute_preserves_nonstandard_constant_compatibility(raw, in_reasoning):
    text = f'<invoke name="read"><parameter name="value">{raw}</parameter></invoke>'
    executed, trajectory, feedback, stop = _dispatch(text, in_reasoning=in_reasoning)
    assert len(executed) == 1
    assert executed[0][0] == "read"
    assert json.dumps(executed[0][1]) == json.dumps({"value": json.loads(raw)})
    assert json.dumps(trajectory[0]["tools"][0]["arguments"]) == json.dumps(executed[0][1])
    assert feedback == "<tool_result>ok</tool_result>"
    assert stop is None

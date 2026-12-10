"""Tool and stage-output protocols: typed batches, markup recovery, and Qwen spans."""

import json
from types import SimpleNamespace

import pytest

from src.gen import Gen
from src.gen.prompts import TOOL_PARSE_ERROR
from src.tools.tool_parser import DeepSeek_V4ToolParser, GLM53ToolParser, Qwen35ToolParser
from src.utils.parser import parse_structured_output


# Actual assistant text from gen464c_0001 ProposeAgent, before parser changes.
# Source receipt: docs/2026-10-24/gradegen_iteration/gen464c_dsml_argument_receipt.json
# Clean raw SHA256: 61cd557849c445fa57625015718b0c6e4bf934f72b485326787a5de31f958d12
_DSML_CLEAN_RAW = """<｜｜DSML｜｜ calls>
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

# A valid call followed by invalid typed JSON, retaining mixed DSML closing delimiters.
_DSML_MALFORMED_RAW = """<｜｜DSML｜｜ calls>
<｜｜DSML｜｜ invoke name="freightshipoperationsdesk_list_shipments">
<｜｜DSML｜｜ parameter name="limit" string="false">50</｜｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="reference" string="true">#1042｜</｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
<｜｜DSML｜｜ invoke name="freightshipoperationsdesk_list_shipments">
<｜｜DSML｜｜ parameter name="limit" string="false">50｜</｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="reference" string="true">#1043｜</｜DSML｜｜ parameter>
</｜｜DSML｜｜ invoke>
</｜｜DSML｜｜ calls>"""

# Actual gen464h ProposeAgent:0:1 text, user-message index50.
# Source: docs/2026-10-24/gradegen_iteration/gen464h_candidate1_malformed_invoice_call.json
# Raw SHA256: a29905bec234b63df776e3ae8891c7c2ecd85dd8b6501ff6c0a42bcf3243f4c4
_DSML_MALFORMED_INVOICE_RAW = """<｜｜DSML｜｜ calls>
<｜｜DSML｜｜ invoke name="receivablescollectiondesk_pay_invoice">
<｜｜DSML｜｜ invoice_id" string="true">in_1001</｜｜DSML｜｜ parameter>
<｜｜DSML｜｜ parameter name="off_session" string="false">true</｜｜DSML｜｜ parameter>
</｜｜DSML｜｜ parameter name="t" string="true">x</｜｜DSML｜｜ parameter>
</｜｜DSML｜｜ parameter>
</invoke>
</｜｜DSML｜｜ calls>"""


class TestDSML:
    @staticmethod
    def _calls(text):
        return [(call.name, json.loads(call.arguments)) for call in DeepSeek_V4ToolParser().extract_tool_calls(text)]

    def test_clean_raw_dsml_batch_preserves_arguments_and_dispatch(self):
        expected = [
            ("shopifymerchantops_list_orders", {
                "created_at_min": "2026-07-31T00:00:00Z", "limit": 50, "status": "any",
            }),
            ("freightshipoperationsdesk_list_shipments", {"limit": 50, "reference": "#1041"}),
        ]
        assert TestDSML._calls(_DSML_CLEAN_RAW) == expected
        executed, trajectory, _, stop = TestDSML._dispatch(_DSML_CLEAN_RAW)
        assert executed == expected
        assert stop is None
        assert trajectory[0]["tools"] == [{"name": name, "arguments": args} for name, args in expected]

    @pytest.mark.parametrize("in_reasoning", [False, True])
    def test_mixed_batch_never_executes_a_valid_write_before_invalid_json(self, in_reasoning):
        raw = (
            '<｜｜DSML｜｜ invoke name="Env_update_record">'
            '<｜｜DSML｜｜ parameter name="value" string="true">keep ｜ verbatim</｜｜DSML｜｜ parameter>'
            '</｜｜DSML｜｜ invoke>\n' + _DSML_MALFORMED_RAW
        )
        TestDSML._assert_batch_rejected(raw, in_reasoning=in_reasoning)

    @pytest.mark.parametrize("raw", ["50｜", "", "undefined", '{"x":1}tail'])
    def test_explicit_non_string_invalid_json_is_not_coerced(self, raw):
        text = f'<invoke name="read"><parameter name="value" string="false">{raw}</parameter></invoke>'
        assert TestDSML._calls(text) == []

    @pytest.mark.parametrize("raw", ['50', '-2.5', '1e308', '-1e308', 'true', 'null',
                                     '[1, false]', '{"x": [1]}', '"quoted ｜"'])
    def test_explicit_non_string_valid_json_values_are_preserved(self, raw):
        text = f'<invoke name="read"><parameter name="value" string="false">{raw}</parameter></invoke>'
        assert TestDSML._calls(text) == [("read", {"value": json.loads(raw)})]

    def test_string_true_keeps_literal_bars_and_whitespace(self):
        text = '<invoke name="read"><parameter name="value" string="true"> #1042｜ | </parameter></invoke>'
        assert TestDSML._calls(text) == [("read", {"value": " #1042｜ | "})]

    @pytest.mark.parametrize("raw, expected", [('50', 50), ('[1]', [1]), ('50｜', '50｜'), ('', '')])
    def test_omitted_string_attribute_keeps_best_effort_compatibility(self, raw, expected):
        text = f'<invoke name="read"><parameter name="value">{raw}</parameter></invoke>'
        assert TestDSML._calls(text) == [("read", {"value": expected})]

    @staticmethod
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
    def test_malformed_invoice_parameter_prevents_any_partial_batch_dispatch(self, in_reasoning):
        raw = '<invoke name="Env_update_record"><parameter name="value" string="true">keep</parameter></invoke>\n' + _DSML_MALFORMED_INVOICE_RAW
        TestDSML._assert_batch_rejected(raw, in_reasoning=in_reasoning)

    @pytest.mark.parametrize("body", [
        '<parameter name="limit" string="false">50</parameter>broken',
        '<parameter name="limit" string="false">50</parameter>broken<parameter name="id" string="true">a</parameter>',
        '<parameter name="" string="true">a</parameter>',
        '<parameter></parameter>',
        '{"invoice_id":',
        '[1, 2]',
    ])
    def test_malformed_call_body_never_dispatches_an_earlier_valid_write(self, body):
        raw = '<invoke name="Env_update_record" />\n<invoke name="read">' + body + '</invoke>'
        TestDSML._assert_batch_rejected(raw)

    @pytest.mark.parametrize("raw, expected", [
        ('<invoke name="read">{"invoice_id":"in_1007","limit":50}</invoke>',
         {"invoice_id": "in_1007", "limit": 50}),
        ('<invoke name="read"> \n </invoke>', {}),
        ('<invoke name="read" />', {}),
    ])
    def test_complete_json_and_parameterless_calls_still_dispatch_unchanged(self, raw, expected):
        executed, trajectory, feedback, stop = TestDSML._dispatch(raw)
        assert executed == [("read", expected)]
        assert trajectory[0]["tools"] == [{"name": "read", "arguments": expected}]
        assert stop is None

    @staticmethod
    def _assert_batch_rejected(raw, *, in_reasoning=False):
        assert TestDSML._calls(raw) == []
        executed, trajectory, feedback, stop = TestDSML._dispatch(raw, in_reasoning=in_reasoning)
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
    def test_unmatched_markup_rejects_every_call_in_the_batch(self, markup, position, dsml):
        if dsml:
            markup = markup.replace("invoke", "｜｜DSML｜｜ invoke").replace("parameter", "｜｜DSML｜｜ parameter")
        calls = [
            '<invoke name="Env_update_record"><parameter name="value" string="true">keep</parameter></invoke>',
            '<invoke name="read" />',
        ]
        calls.insert(["before", "between", "after"].index(position), markup)
        TestDSML._assert_batch_rejected("\n".join(calls))

    @pytest.mark.parametrize("markup", ['<｜｜DSML｜｜ invok', '</｜｜DSML｜｜ invok'])
    @pytest.mark.parametrize("position", ["before", "between", "after"])
    def test_truncated_dsml_residue_prevents_prefix_dispatch(self, markup, position):
        calls = ['<invoke name="Env_update_record" />', '<invoke name="read" />']
        calls.insert(["before", "between", "after"].index(position), markup)
        TestDSML._assert_batch_rejected("\n".join(calls))

    @pytest.mark.parametrize("values", [
        ('string="true">first', 'string="true">second'),
        ('string="true">same', 'string="true">same'),
        ('string="false">1', 'string="false">2'),
        ('string="false">1', 'string="false">1'),
        ('string="true">1', 'string="false">1'),
        ('>1', '>1'),
    ])
    def test_duplicate_parameter_names_reject_the_whole_batch(self, values):
        body = "".join(f'<parameter name="value" {value}</parameter>' for value in values)
        raw = '<invoke name="Env_update_record" />\n<invoke name="read">' + body + '</invoke>'
        TestDSML._assert_batch_rejected(raw)

    @pytest.mark.parametrize("body", [
        '{"value":1,"value":2}',
        '{"value":1,"value":1}',
        '{"value":1,"\\u0076alue":2}',
        '{"nested":{"value":1,"value":2}}',
        '{"nested":[{"value":1,"value":1}]}',
    ])
    @pytest.mark.parametrize("parameter_body", [False, True])
    def test_duplicate_json_keys_reject_the_whole_batch(self, body, parameter_body):
        if parameter_body:
            body = f'<parameter name="value" string="false">{body}</parameter>'
        raw = '<invoke name="Env_update_record" />\n<invoke name="read">' + body + '</invoke>'
        TestDSML._assert_batch_rejected(raw)

    @pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity", "1e309", "-1e309"])
    @pytest.mark.parametrize("shape", ["scalar_parameter", "nested_parameter", "direct_body"])
    def test_nonfinite_json_values_reject_the_whole_batch(self, constant, shape):
        body = constant if shape == "scalar_parameter" else f'{{"nested":[{constant}]}}'
        if shape != "direct_body":
            body = f'<parameter name="value" string="false">{body}</parameter>'
        raw = '<invoke name="Env_update_record" />\n<invoke name="read">' + body + '</invoke>'
        TestDSML._assert_batch_rejected(raw)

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
    def test_valid_argument_contents_and_distinct_parameters_still_dispatch(self, raw, expected, in_reasoning):
        executed, trajectory, feedback, stop = TestDSML._dispatch(raw, in_reasoning=in_reasoning)
        assert executed == [("read", expected)]
        assert trajectory[0]["tools"] == [{"name": "read", "arguments": expected}]
        assert trajectory[0]["reasoning_content"] == (raw if in_reasoning else "")
        assert stop is None

    def test_distinct_json_keys_and_repeated_parameter_names_in_separate_calls_are_valid(self):
        raw = (
            '<invoke name="read">{"value":{"left":1,"right":2},"other":{"left":3}}</invoke>'
            '<invoke name="read"><parameter name="value" string="false">4</parameter></invoke>'
        )
        expected = [("read", {"value": {"left": 1, "right": 2}, "other": {"left": 3}}), ("read", {"value": 4})]
        executed, trajectory, feedback, stop = TestDSML._dispatch(raw)
        assert executed == expected
        assert trajectory[0]["tools"] == [{"name": name, "arguments": args} for name, args in expected]
        assert stop is None

    @pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
    @pytest.mark.parametrize("shape", ["string_parameter", "json_parameter", "direct_body"])
    def test_constant_names_are_valid_string_values(self, constant, shape):
        if shape == "direct_body":
            body = json.dumps({"value": constant})
        elif shape == "string_parameter":
            body = f'<parameter name="value" string="true">{constant}</parameter>'
        else:
            body = f'<parameter name="value" string="false">{json.dumps(constant)}</parameter>'
        raw = f'<invoke name="read">{body}</invoke>'
        executed, trajectory, feedback, stop = TestDSML._dispatch(raw)
        assert executed == [("read", {"value": constant})]
        assert trajectory[0]["tools"] == [{"name": "read", "arguments": {"value": constant}}]
        assert stop is None

    @pytest.mark.parametrize("raw", ["NaN", "Infinity", "-Infinity", "1e309", "-1e309",
                                    '{"nested":[NaN,Infinity,-Infinity]}'])
    def test_omitted_string_attribute_preserves_nonstandard_constant_compatibility(self, raw):
        text = f'<invoke name="read"><parameter name="value">{raw}</parameter></invoke>'
        executed, trajectory, feedback, stop = TestDSML._dispatch(text)
        assert len(executed) == 1
        assert executed[0][0] == "read"
        assert json.dumps(executed[0][1]) == json.dumps({"value": json.loads(raw)})
        assert json.dumps(trajectory[0]["tools"][0]["arguments"]) == json.dumps(executed[0][1])
        assert stop is None

    def test_deepseek_parses_spaced_dsml_calls_from_live_generation(self):
        parser = DeepSeek_V4ToolParser()
        text = (
            "I'll inspect the exact current state.\n"
            '<｜｜DSML｜｜ calls>\n'
            '<｜｜DSML｜｜ invoke name="author_inspect_state">\n'
            '<｜｜DSML｜｜ parameter name="env" string="true">'
            'AAPCCPCMeazureScheduler</｜｜DSML｜｜ parameter>\n'
            '</｜｜DSML｜｜ invoke>\n'
            '</｜｜DSML｜｜ calls>'
        )

        calls = parser.extract_tool_calls(text)

        assert len(calls) == 1
        assert calls[0].name == "author_inspect_state"
        assert json.loads(calls[0].arguments) == {
            "env": "AAPCCPCMeazureScheduler",
        }
        assert parser.strip_tool_calls(text) == "I'll inspect the exact current state."

    def test_deepseek_parses_spaced_dsml_non_string_parameter(self):
        parser = DeepSeek_V4ToolParser()
        text = (
            '<｜DSML｜ tool_calls>'
            '<｜DSML｜ invoke name="author_apply_changes">'
            '<｜DSML｜ parameter name="edits" string="false">'
            '[{"env":"Portal","op":"replace","path":"/profile/name","value":"Mirna"}]'
            '</｜DSML｜ parameter>'
            '</｜DSML｜ invoke>'
            '</｜DSML｜ tool_calls>'
        )

        calls = parser.extract_tool_calls(text)

        assert len(calls) == 1
        assert calls[0].name == "author_apply_changes"
        assert json.loads(calls[0].arguments) == {
            "edits": [
                {
                    "env": "Portal",
                    "op": "replace",
                    "path": "/profile/name",
                    "value": "Mirna",
                }
            ]
        }


class TestGLM:
    _tools = [
        {
            "type": "function",
            "function": {
                "name": "search",
                "description": "Search for matching items.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "limit": {"type": "integer"},
                        "exact": {"type": "boolean"},
                        "filters": {"type": "object"},
                    },
                    "required": ["query"],
                },
            },
        }
    ]

    def test_extracts_glm53_flash_call_with_schema_types(self):
        parser = GLM53ToolParser()
        text = (
            "<think>I'll search.</think>"
            "<tool_call>search"
            "<arg_key>query</arg_key><arg_value>weather in Beijing</arg_value>"
            "<arg_key>limit</arg_key><arg_value>5</arg_value>"
            "<arg_key>exact</arg_key><arg_value>true</arg_value>"
            '<arg_key>filters</arg_key><arg_value>{"lang":"zh"}</arg_value>'
            "</tool_call>"
        )

        calls = parser.extract_tool_calls(text, self._tools)

        assert len(calls) == 1
        assert calls[0].name == "search"
        assert json.loads(calls[0].arguments) == {
            "query": "weather in Beijing",
            "limit": 5,
            "exact": True,
            "filters": {"lang": "zh"},
        }

    def test_extracts_zero_argument_and_adjacent_parallel_calls(self):
        parser = GLM53ToolParser()
        text = (
            "<tool_call>ping</tool_call>"
            "<tool_call>search<arg_key>query</arg_key><arg_value>docs</arg_value></tool_call>"
        )

        calls = parser.extract_tool_calls(text, self._tools)

        assert [(call.name, json.loads(call.arguments)) for call in calls] == [
            ("ping", {}),
            ("search", {"query": "docs"}),
        ]

    def test_rejects_malformed_argument_markup_but_keeps_other_calls(self):
        parser = GLM53ToolParser()
        text = (
            "<tool_call>search<arg_key>query</arg_key>missing value tag</tool_call>"
            "<tool_call>ping</tool_call>"
        )

        calls = parser.extract_tool_calls(text, self._tools)

        assert [(call.name, json.loads(call.arguments)) for call in calls] == [("ping", {})]
        assert parser.count_tool_call_attempts(text) == 2

    def test_recovers_argument_with_missing_value_opener(self):
        parser = GLM53ToolParser()
        text = "<tool_call>search<arg_key>query</arg_key>release notes</arg_value></tool_call>"

        calls = parser.extract_tool_calls(text, self._tools)

        assert len(calls) == 1
        assert json.loads(calls[0].arguments) == {"query": "release notes"}

    def test_formats_responses_and_reconstructs_glm_trajectory(self):
        parser = GLM53ToolParser()
        response = parser.format_tool_responses([{"result": '{"ok":true}'}])
        text = (
            "[gMASK]<sop><|assistant|><think>checking</think>"
            "<tool_call>ping</tool_call><|observation|>"
            + response
            + "<|assistant|>done"
        )

        assert parser.reconstruct_trajectory(text) == [
            {
                "role": "assistant",
                "content": "<think>checking</think>",
                "reasoning_content": "",
                "tools": [{"name": "ping", "arguments": "{}"}],
            },
            {"role": "tool", "content": "", "tools": [{"name": "ping", "result": '{"ok":true}'}]},
            {"role": "assistant", "content": "done", "reasoning_content": "", "tools": None},
        ]


class TestQwen:
    _tools = [
        {
            "type": "function",
            "function": {
                "name": "api_fetch",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string"},
                        # Pydantic's rendering of Optional[str]: no top-level type.
                        "body": {"anyOf": [{"type": "string"}, {"type": "null"}], "default": None},
                        "limit": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                        "filters": {"anyOf": [{"type": "object"}, {"type": "null"}]},
                    },
                },
            },
        }
    ]

    @classmethod
    def _call(cls, **values):
        params = "".join(f"<parameter={key}>\n{value}\n</parameter>\n" for key, value in values.items())
        text = f"<tool_call>\n<function=api_fetch>\n{params}</function>\n</tool_call>"
        [tool_call] = Qwen35ToolParser().extract_tool_calls(text, cls._tools)
        return json.loads(tool_call.arguments)

    def test_optional_string_keeps_the_raw_value(self):
        body = "{'name': 'Ada', 'active': True}"
        assert self._call(url="/v1/users", body=body)["body"] == body
        assert self._call(url="/v1/users", body='[{"id": 1}]')["body"] == '[{"id": 1}]'

    def test_optional_non_string_members_are_still_coerced(self):
        arguments = self._call(url="/v1/users", limit="5", filters='{"team": "core"}', body="null")
        assert arguments["limit"] == 5
        assert arguments["filters"] == {"team": "core"}
        assert arguments["body"] is None

    def test_python_none_literal_is_never_silently_coerced_to_null(self):
        # Optional string, optional object, and untyped parameters must all keep
        # Python keyword "None" as a string (matching standard vLLM/SGLang parsers).
        arguments = self._call(url="/v1/users", body="None", filters="None", extra="None")
        assert arguments["body"] == "None"
        assert arguments["filters"] == "None"
        assert arguments["extra"] == "None"
        assert Qwen35ToolParser._coerce("None", None) == "None"
        assert Qwen35ToolParser._coerce("None", "object") == "None"
        assert Qwen35ToolParser._coerce("null", None) is None

    def test_malformed_spans_preserve_valid_parallel_calls_and_reasoning(self):
        parser = Qwen35ToolParser()
        bad = "<function=>bad</function>"
        good = "<function=api_fetch><parameter=url>/v1</parameter></function>"
        text = f"<think>Example: <tool_call>{bad}</tool_call></think><tool_call>{good}{bad}</tool_call>"
        spans = parser.malformed_call_spans(text, self._tools)
        assert len(spans) == 1
        assert text[slice(*spans[0])] == bad
        assert spans[0][0] > text.index("</think>")

    def test_malformed_spans_find_bare_function_alongside_valid_wrapper(self):
        parser = Qwen35ToolParser()
        bare = "<function=api_fetch></function>"
        text = bare + "<tool_call>" + bare + "</tool_call>"
        assert parser.malformed_call_spans(text, self._tools) == [(0, len(bare))]

    def test_malformed_spans_keep_existing_missing_closing_tag_recovery(self):
        parser = Qwen35ToolParser()
        text = "<tool_call><function=api_fetch><parameter=url>/v1"
        assert len(parser.extract_tool_calls(text, self._tools)) == 1
        assert parser.malformed_call_spans(text, self._tools) == []

    @pytest.mark.parametrize("body", [
        "literal <function=>", "literal <tool_call>", "<tool_call><function=>",
        "literal <think><function=>", "literal </think><function=>",
    ])
    @pytest.mark.parametrize("prefix", ["", "<think>plan</think>"])
    @pytest.mark.parametrize("closing_wrapper", ["", "</tool_call>"])
    def test_literal_markup_in_valid_arguments_is_not_an_extra_malformed_call(self, body, prefix, closing_wrapper):
        parser = Qwen35ToolParser()
        good = f"<function=api_fetch><parameter=body>{body}</parameter></function>"
        bad = "<function=></function>"
        assert parser.malformed_call_spans(f"{prefix}<tool_call>{good}{closing_wrapper}", self._tools) == []
        text = f"{prefix}<tool_call>{good}{bad}{closing_wrapper}"
        [parsed] = parser.extract_tool_calls(text, self._tools)
        assert json.loads(parsed.arguments) == {"body": body}
        # An unfinished wrapper crossing a reasoning marker is ambiguous: skip
        # its local feedback rather than reinterpreting argument text as a call.
        expected = [] if not closing_wrapper and "think>" in body else [bad]
        assert [text[start:end] for start, end in parser.malformed_call_spans(text, self._tools)] == expected

    def test_malformed_spans_detect_empty_wrapper_and_unfinished_function(self):
        parser = Qwen35ToolParser()
        text = "<tool_call>not a function</tool_call><tool_call><function="
        spans = parser.malformed_call_spans(text, self._tools)
        assert [text[start:end] for start, end in spans] == [
            "<tool_call>not a function</tool_call>", "<function=",
        ]

    @pytest.mark.parametrize("text", [
        "<think>Consider <tool_call><function=>bad</function></tool_call>",
        "Example: <tool_call><function=>bad</function>\n</think>\nfinal answer",
    ])
    def test_malformed_spans_ignore_explicit_or_implicit_reasoning(self, text):
        parser = Qwen35ToolParser()
        assert parser.malformed_call_spans(text) == []


def test_a_misspelled_closing_tag_still_names_its_opening_tag():
    # AdvanceAgent blocked with </blocktext>; the two repair passes nested it into the wrong key
    parsed = parse_structured_output("<blocked>The HOLD cannot be represented truthfully.</blocktext>")

    assert parsed == {"blocked": "The HOLD cannot be represented truthfully."}


def test_an_ambiguous_close_tag_mismatch_is_left_alone():
    # Two orphan closes give no single repair; guessing one would invent a key the model never wrote
    parsed = parse_structured_output("<blocked>x</foo>y</bar>")

    assert "blocked" not in parsed


def test_a_prose_mention_of_the_tag_does_not_open_the_block():
    text = "I need exactly one `<plan>` block.\n\n<plan>\n{\"a\": 1}\n</plan>"
    assert parse_structured_output(text)["plan"] == {"a": 1}


def test_repeated_tag_prefers_the_last_parsed_json_block():
    from src.gen.evidence import last_payload
    text = ('Return <ecosystem_batch>...</ecosystem_batch> as asked.\n'
            '<ecosystem_batch>{"ecosystems": [], "remaining": {}}</ecosystem_batch>\n'
            'Emit <ecosystem_batch>...</ecosystem_batch>.')
    assert last_payload(parse_structured_output(text)["ecosystem_batch"]) == {"ecosystems": [], "remaining": {}}
    assert last_payload(["draft", "final"]) == "final"


def test_an_unclosed_json_block_closes_before_the_next_tag():
    # DeepSeek-V4.1 Seed wrote <seed>{...} straight into <manifest> (evo444_0008, 4 attempts)
    parsed = parse_structured_output('<seed> {"Env": {"x": 1}}\n<manifest>[{"claim": "c"}]</manifest>')
    assert parsed["seed"] == {"Env": {"x": 1}} and parsed["manifest"] == [{"claim": "c"}]
    assert parse_structured_output('<seed>{"a": 1}</seed> <manifest>[2]')["manifest"] == [2]
    assert parse_structured_output('<seed>{"a": 1}\n<manifest>[2]') == {"seed": {"a": 1}, "manifest": [2]}
    # A tag-like string inside the open block is content, not the next block
    parsed = parse_structured_output('<seed>{"fmt": "INV-<year>"}\n<manifest>[]</manifest>')
    assert parsed == {"seed": {"fmt": "INV-<year>"}, "manifest": []}


def test_text_inside_a_complete_block_is_never_repaired():
    grader = '<grade>\nA = "<pending>"\nB = "  <status>"\n</grade>'
    assert parse_structured_output(grader) == {"grade": 'A = "<pending>"\nB = "  <status>"'}
    sketch = '<sketch>{"behavior": "returns <record_id> and <status>"}</sketch>'
    assert parse_structured_output(sketch) == {"sketch": {"behavior": "returns <record_id> and <status>"}}


def test_a_mention_or_a_quoted_placeholder_never_becomes_a_block():
    # Prose naming another tag must not outrank the real block (Seed reads seed before fix)
    text = 'I will fix the <seed> instead of resending it.\n<fix>[{"op": "replace"}]</fix>'
    assert parse_structured_output(text) == {"fix": [{"op": "replace"}]}
    # amounts=["<amt1>", "<amt2>"] in a reply: the JSON string between them is not a body (fix423_0007)
    assert "amt1" not in parse_structured_output('call verify(amounts=["<amt1>", "<amt2>"]) next.')
    assert "blocked" not in parse_structured_output("I should not emit <blocked> here.\n<summary>done</summary>")

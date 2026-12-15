"""Tool and stage-output protocols: typed batches, markup recovery, and Qwen spans."""

import json
from types import SimpleNamespace

import pytest

from src.gen import Gen
from src.gen.prompts import TOOL_PARSE_ERROR
from src.tools.tool_parser import DeepSeek_V4ToolParser, GLM53ToolParser, Qwen35ToolParser, get_tool_parser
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


    @pytest.mark.parametrize("prefix,wrapper_suffix,expected_count", [
        ("", "</tool_call>", 1), ("", "", 1),
        ("<function=api_fetch></function>", "</tool_call>", 1),
        ("", None, 0),
    ])
    def test_wrapper_recovery_never_scans_bare_functions(self, prefix, wrapper_suffix, expected_count):
        parser = Qwen35ToolParser()
        function = "<function=api_fetch><parameter=url>/v1</parameter></function>"
        text = prefix + (function if wrapper_suffix is None else "<tool_call>" + function + wrapper_suffix)
        calls = parser.extract_tool_calls(text, self._tools)
        assert len(calls) == expected_count
        if calls:
            assert json.loads(calls[0].arguments) == {"url": "/v1"}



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


class TestQwenStrictNull:
    """Real-row regressions require JSON null; Python None is never a null alias."""

    _SCALAR_TOOLS = [
        {
            "type": "function",
            "function": {
                "name": "scalar_matrix",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "req_str": {"type": "string"},
                        "req_int": {"type": "integer"},
                        "req_bool": {"type": "boolean"},
                        "opt_str": {"type": ["string", "null"], "nullable": True},
                        "opt_int": {"type": ["integer", "null"], "nullable": True},
                        "opt_num": {"type": ["number", "null"], "nullable": True},
                        "opt_bool": {"type": ["boolean", "null"], "nullable": True},
                        "any_str": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                        "one_int": {"oneOf": [{"type": "integer"}, {"type": "null"}]},
                        "only_null": {"type": "null"},
                    },
                    "required": ["req_str"],
                },
            },
        }
    ]

    @classmethod
    def _parse_scalar(cls, **values):
        params = "".join(f"<parameter={key}>\n{value}\n</parameter>\n" for key, value in values.items())
        text = f"<tool_call>\n<function=scalar_matrix>\n{params}</function>\n</tool_call>"
        [call] = Qwen35ToolParser().extract_tool_calls(text, cls._SCALAR_TOOLS)
        return json.loads(call.arguments)

    def test_scalar_null_false_zero_empty_and_literal_strings(self):
        # Exact TitleCase None stays raw even on schemas that accept JSON null.
        recovered = self._parse_scalar(
            req_str="None",
            req_int="None",
            req_bool="None",
            opt_str="None",
            opt_int="None",
            opt_num="None",
            opt_bool="None",
            any_str="None",
            one_int="None",
            only_null="None",
        )
        assert recovered == {
            "req_str": "None",
            "req_int": "None",
            "req_bool": "None",
            "opt_str": "None",
            "opt_int": "None",
            "opt_num": "None",
            "opt_bool": "None",
            "any_str": "None",
            "one_int": "None",
            "only_null": "None",
        }

        # Case-distinct "none" / "NONE" are legitimate strings and must never become None.
        lower = self._parse_scalar(req_str="ok", opt_str="none", any_str="none", opt_bool="none", opt_int="none")
        assert lower["opt_str"] == "none"
        assert lower["any_str"] == "none"
        assert lower["opt_bool"] == "none"
        assert lower["opt_int"] == "none"

        upper = self._parse_scalar(req_str="ok", opt_str="NONE", any_str="NONE", opt_bool="NONE", opt_int="NONE")
        assert upper["opt_str"] == "NONE"
        assert upper["any_str"] == "NONE"
        assert upper["opt_bool"] == "NONE"
        assert upper["opt_int"] == "NONE"

        # Non-nullable strings preserve literal null; nullable strings decode it.
        nulls = self._parse_scalar(req_str="null", opt_str="null", any_str="null")
        assert nulls == {"req_str": "null", "opt_str": None, "any_str": None}

        # Booleans, numeric zero, and empty strings stay distinct.
        falsy = self._parse_scalar(
            req_str="",
            opt_str="",
            any_str="null",
            opt_int="0",
            opt_num="0.0",
            opt_bool="false",
            req_bool="false",
        )
        assert falsy["req_str"] == ""
        assert falsy["opt_str"] == ""
        assert falsy["any_str"] is None
        assert falsy["opt_int"] == 0 and type(falsy["opt_int"]) is int
        assert falsy["opt_num"] == 0 and type(falsy["opt_num"]) is int
        assert falsy["opt_bool"] is False
        assert falsy["req_bool"] is False

        decimal = self._parse_scalar(req_str="x", opt_str="0", opt_num="0.5", opt_bool="true")
        assert decimal == {"req_str": "x", "opt_str": "0", "opt_num": 0.5, "opt_bool": True}

        # _strip_newlines removes at most one leading and one trailing newline; padded values stay strings.
        parser = Qwen35ToolParser()
        for raw, expected in [
            ("\n None\n", " None"),
            ("\nNone \n", "None "),
            ("\nNone\n\n", "None\n"),
            ("\n\nNone\n", "\nNone"),
            ("", ""),
        ]:
            xml = (
                "<tool_call><function=scalar_matrix>"
                "<parameter=req_str>x</parameter>"
                f"<parameter=opt_str>{raw}</parameter>"
                "</function></tool_call>"
            )
            [call] = parser.extract_tool_calls(xml, self._SCALAR_TOOLS)
            parsed = json.loads(call.arguments)
            assert parsed["opt_str"] == expected
            assert parsed["opt_str"] is not None

    def test_optional_clear_vs_omission_and_build_schema_from_fn(self):
        from typing import Optional

        from src.tools.tool_schema import build_schema_from_fn

        def update_ticket(
            ticket_id: str,
            assignee: Optional[str] = None,
            priority: Optional[int] = None,
            escalated: Optional[bool] = None,
            budget: Optional[float] = None,
        ) -> dict:
            """Update ticket fields.

            Args:
                ticket_id: Ticket identifier.
                assignee: Optional assignee handle.
                priority: Optional priority level.
                escalated: Optional escalation flag.
                budget: Optional budget cap.
            """
            return {"ticket_id": ticket_id}

        wrapped_tool = build_schema_from_fn(update_ticket).model_dump(exclude_unset=True, exclude_none=True)
        unwrapped_tool = wrapped_tool["function"]

        clear_xml = (
            "<tool_call>\n<function=update_ticket>\n"
            "<parameter=ticket_id>\nT-100\n</parameter>\n"
            "<parameter=assignee>\nnull\n</parameter>\n"
            "<parameter=priority>\nnull\n</parameter>\n"
            "<parameter=escalated>\nnull\n</parameter>\n"
            "<parameter=budget>\nnull\n</parameter>\n"
            "</function>\n</tool_call>"
        )
        omit_xml = (
            "<tool_call>\n<function=update_ticket>\n"
            "<parameter=ticket_id>\nT-100\n</parameter>\n"
            "</function>\n</tool_call>"
        )

        for tools_arg in ([wrapped_tool], [unwrapped_tool]):
            for parser_name in ("qwen35", "qwen3_coder"):
                parser = get_tool_parser(parser_name)
                [cleared] = parser.extract_tool_calls(clear_xml, tools_arg)
                assert json.loads(cleared.arguments) == {
                    "ticket_id": "T-100",
                    "assignee": None,
                    "priority": None,
                    "escalated": None,
                    "budget": None,
                }
                [omitted] = parser.extract_tool_calls(omit_xml, tools_arg)
                assert json.loads(omitted.arguments) == {"ticket_id": "T-100"}

        # Null parsing no longer depends on a schema-validation rescue overlay.
        # Even an unstripped schema cannot turn malformed Python None into null.
        unstripped_tool = build_schema_from_fn(update_ticket).model_dump()
        [fallback] = Qwen35ToolParser().extract_tool_calls(clear_xml, [unstripped_tool])
        assert json.loads(fallback.arguments) == {
            "ticket_id": "T-100",
            "assignee": None,
            "priority": None,
            "escalated": None,
            "budget": None,
        }
        [raw_none] = Qwen35ToolParser().extract_tool_calls(clear_xml.replace("\nnull\n", "\nNone\n"), [unstripped_tool])
        assert json.loads(raw_none.arguments) == {
            "ticket_id": "T-100", "assignee": "None", "priority": "None", "escalated": "None", "budget": "None",
        }

    def test_nested_objects_arrays_xml_markup_and_parallel_calls(self):
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "batch_sync",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "note": {"type": ["string", "null"]},
                            "payload": {"type": ["object", "null"]},
                            "items": {"type": ["array", "null"]},
                        },
                        "required": ["title"],
                    },
                },
            }
        ]
        nested_obj = {
            "literal_none": "None",
            "lower": "none",
            "upper": "NONE",
            "literal_null": "null",
            "actual_null": None,
            "flag": False,
            "zero": 0,
            "empty": "",
        }
        nested_arr = ["None", "none", "NONE", "null", None, False, 0, ""]
        markup = 'literal <note attr="None"><item>None</item></note>'
        text = (
            "<tool_call>\n"
            "<function=batch_sync>\n"
            f"<parameter=title>\n{markup}\n</parameter>\n"
            "<parameter=note>\nNone\n</parameter>\n"
            f"<parameter=payload>\n{json.dumps(nested_obj)}\n</parameter>\n"
            f"<parameter=items>\n{json.dumps(nested_arr)}\n</parameter>\n"
            "</function>\n"
            "<function=batch_sync>\n"
            "<parameter=title>\nNone\n</parameter>\n"
            "<parameter=payload>\nNone\n</parameter>\n"
            "<parameter=items>\nNone\n</parameter>\n"
            "</function>\n"
            "</tool_call>"
        )
        parser = Qwen35ToolParser()
        assert parser.malformed_call_spans(text, tools) == []
        calls = [json.loads(c.arguments) for c in parser.extract_tool_calls(text, tools)]
        assert calls == [
            {
                "title": markup,
                "note": "None",
                "payload": nested_obj,
                "items": nested_arr,
            },
            {
                "title": "None",
                "payload": "None",
                "items": "None",
            },
        ]

    @pytest.mark.parametrize("schema", [
        {"type": "string"},
        {"type": "integer"},
        {"type": "boolean"},
        # OpenAPI nullable and explicit JSON Schema null are not Python None aliases.
        {"type": "string", "nullable": True},
        # Parsing requires no JSON reference resolution.
        {"$ref": "#/$defs/NullableStr", "type": ["string", "null"]},
        {"anyOf": [{"$dynamicRef": "#node"}, {"type": "null"}]},
        {"anyOf": [{"$recursiveRef": "#"}, {"type": "null"}]},
        # Neither accepting nor conflicting null schemas rescue Python None.
        {"type": ["string", "null"], "enum": ["ISSUED", "VOID"]},
        {"type": ["string", "null"], "enum": ["ISSUED", None]},
        {"type": ["string", "null"], "not": {"type": "null"}},
        {"type": ["string", "null"], "allOf": [{"type": "string"}]},
        {"oneOf": [{"type": "null"}, {"type": ["string", "null"]}]},
        {"oneOf": [{"type": "string"}, {"type": "null"}]},
        {"anyOf": [{"type": "number"}, {"type": "null"}]},
    ])
    def test_none_stays_raw_for_nullable_conflicting_and_reference_schemas(self, schema):
        tools = [{
            "type": "function",
            "function": {
                "name": "probe",
                "parameters": {"type": "object", "properties": {"val": schema}},
            },
        }]
        xml = "<tool_call>\n<function=probe>\n<parameter=val>\nNone\n</parameter>\n</function>\n</tool_call>"
        [call] = Qwen35ToolParser().extract_tool_calls(xml, tools)
        parsed = json.loads(call.arguments)["val"]
        assert parsed == "None"

    def test_slime_format_mask_accepts_nullable_null_and_isolates_python_none(self):
        from src.rollout.slime.format_mask import locate_malformed_token_spans

        class _ByteTokenizer:
            eos_token = "<eos>"

            @staticmethod
            def decode(ids, **kwargs):
                return bytes(ids).decode("utf-8", errors="replace")

        tools = [{
            "type": "function",
            "function": {
                "name": "check_ver",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "req_int": {"type": "integer"},
                        "opt_int": {"type": ["integer", "null"], "nullable": True},
                    },
                    "required": ["req_int"],
                },
            },
        }]
        parser = get_tool_parser("qwen35")
        tokenizer = _ByteTokenizer()

        good_fn = (
            "<function=check_ver>\n"
            "<parameter=req_int>\n1\n</parameter>\n"
            "<parameter=opt_int>\nnull\n</parameter>\n"
            "</function>"
        )
        bad_fn = (
            "<function=check_ver>\n"
            "<parameter=req_int>\nNone\n</parameter>\n"
            "<parameter=opt_int>\nNone\n</parameter>\n"
            "</function>"
        )

        valid_text = f"<think>plan</think><tool_call>\n{good_fn}\n</tool_call>"
        assert parser.malformed_call_spans(valid_text, tools) == []
        assert locate_malformed_token_spans(
            parser, tokenizer, list(valid_text.encode()), valid_text, tools, validate_schema=True
        ) == []

        prefix = f"<think>plan</think><tool_call>\n{good_fn}\n"
        mixed_text = f"{prefix}{bad_fn}\n</tool_call>"
        mixed_ids = list(mixed_text.encode())
        assert parser.malformed_call_spans(mixed_text, tools) == []
        spans = locate_malformed_token_spans(
            parser, tokenizer, mixed_ids, mixed_text, tools, validate_schema=True
        )
        assert spans == [(len(prefix.encode()), len((prefix + bad_fn).encode()))]
        assert bytes(mixed_ids[slice(*spans[0])]).decode() == bad_fn

    def test_sft_ground_truth_examples_and_negative_control(self):
        from jsonschema.validators import validator_for
        from src.rollout.slime.format_mask import locate_malformed_token_spans

        class _ByteTokenizer:
            eos_token = "<eos>"

            @staticmethod
            def decode(ids, **kwargs):
                return bytes(ids).decode("utf-8", errors="replace")

        parser = Qwen35ToolParser()

        # 1) data_rebuilt row 1 / msg 70: optional nullable string: the historical XML None spelling stays raw.
        democalendar_tool = {
            "name": "democalendar_record_opportunity_reference",
            "parameters": {
                "type": "object",
                "properties": {
                    "opportunity_reference": {"type": "string"},
                    "opportunity_version": {"type": "integer"},
                    "organization_reference": {"type": "string"},
                    "contact_reference": {"type": "string"},
                    "stage": {"type": "string"},
                    "estimate_usd": {"type": "number"},
                    "contact_email": {"type": ["string", "null"], "nullable": True},
                    "owner": {"type": ["string", "null"], "nullable": True},
                    "source_reference": {"type": ["string", "null"], "nullable": True},
                },
                "required": [
                    "opportunity_reference",
                    "opportunity_version",
                    "organization_reference",
                    "contact_reference",
                    "stage",
                    "estimate_usd",
                ],
            },
        }
        row1_wire = (
            "<tool_call>\n<function=democalendar_record_opportunity_reference>\n"
            "<parameter=opportunity_reference>\nOPP-4005\n</parameter>\n"
            "<parameter=opportunity_version>\n2\n</parameter>\n"
            "<parameter=organization_reference>\nORG-1005\n</parameter>\n"
            "<parameter=contact_reference>\nCON-2005\n</parameter>\n"
            "<parameter=stage>\nQUALIFIED\n</parameter>\n"
            "<parameter=estimate_usd>\n34500\n</parameter>\n"
            "<parameter=contact_email>\nNone\n</parameter>\n"
            "<parameter=owner>\nUSR-SR-02\n</parameter>\n"
            "<parameter=source_reference>\nLEAD-4475\n</parameter>\n"
            "</function>\n</tool_call>"
        )
        [row1_call] = parser.extract_tool_calls(row1_wire, [democalendar_tool])
        assert json.loads(row1_call.arguments) == {
            "opportunity_reference": "OPP-4005",
            "opportunity_version": 2,
            "organization_reference": "ORG-1005",
            "contact_reference": "CON-2005",
            "stage": "QUALIFIED",
            "estimate_usd": 34500,
            "contact_email": "None",
            "owner": "USR-SR-02",
            "source_reference": "LEAD-4475",
        }

        [corrected_row1] = parser.extract_tool_calls(row1_wire.replace("\nNone\n", "\nnull\n"), [democalendar_tool])
        assert json.loads(corrected_row1.arguments)["contact_email"] is None

        # 2) data_rebuilt row 6 / msg 4: a required nullable integer needs JSON null.
        manifest_params = {
            "type": "object",
            "properties": {
                "manifest_id": {"type": "string"},
                "manifest_version": {"type": "integer"},
                "cultivator_license_id": {"type": "string"},
                "transporter_license_id": {"type": "string"},
                "harvest_batch_id": {"type": "string"},
                "package_lot_id": {"type": "string"},
                "coa_id": {"type": "string"},
                "coa_version": {"type": "integer"},
                "coa_result": {"type": "string", "enum": ["PASS", "FAIL"]},
                "release_decision_id": {"type": "string"},
                "product_form": {"type": "string", "enum": ["FLOWER", "PREROLL"]},
                "package_count": {"type": "integer"},
                "net_weight_grams": {"type": "number"},
                "origin_facility_id": {"type": "string"},
                "destination_license_id": {"type": "string"},
                "scheduled_pickup_at": {"type": "string", "format": "date-time"},
                "status": {"type": "string", "enum": ["ISSUED", "CORRECTED", "VOID"]},
                "supersedes_version": {"type": ["integer", "null"], "nullable": True},
            },
            "required": [
                "manifest_id", "manifest_version", "cultivator_license_id",
                "transporter_license_id", "harvest_batch_id", "package_lot_id",
                "coa_id", "coa_version", "coa_result", "release_decision_id",
                "product_form", "package_count", "net_weight_grams",
                "origin_facility_id", "destination_license_id",
                "scheduled_pickup_at", "status", "supersedes_version",
            ],
        }
        manifest_tool = {"name": "valleycannabisdistribution_import_transfer_manifest", "parameters": manifest_params}
        row6_wire = (
            "<tool_call>\n<function=valleycannabisdistribution_import_transfer_manifest>\n"
            "<parameter=manifest_id>\nTM-2026-0088\n</parameter>\n"
            "<parameter=manifest_version>\n1\n</parameter>\n"
            "<parameter=cultivator_license_id>\nCUL-0142\n</parameter>\n"
            "<parameter=transporter_license_id>\nTRA-0214\n</parameter>\n"
            "<parameter=harvest_batch_id>\nHB-2026-0142\n</parameter>\n"
            "<parameter=package_lot_id>\nLOT-2026-0142\n</parameter>\n"
            "<parameter=coa_id>\nCOA-2026-0118\n</parameter>\n"
            "<parameter=coa_version>\n1\n</parameter>\n"
            "<parameter=coa_result>\nPASS\n</parameter>\n"
            "<parameter=release_decision_id>\nRD-2026-0044\n</parameter>\n"
            "<parameter=product_form>\nFLOWER\n</parameter>\n"
            "<parameter=package_count>\n48\n</parameter>\n"
            "<parameter=net_weight_grams>\n4800\n</parameter>\n"
            "<parameter=origin_facility_id>\nFAC-CUL-0142\n</parameter>\n"
            "<parameter=destination_license_id>\nRET-0311\n</parameter>\n"
            "<parameter=scheduled_pickup_at>\n2026-10-08T14:00:00Z\n</parameter>\n"
            "<parameter=status>\nISSUED\n</parameter>\n"
            "<parameter=supersedes_version>\nNone\n</parameter>\n"
            "</function>\n</tool_call>"
        )
        [row6_call] = parser.extract_tool_calls(row6_wire, [manifest_tool])
        row6_args = json.loads(row6_call.arguments)
        assert row6_args["supersedes_version"] == "None"
        assert row6_args["manifest_version"] == 1
        assert row6_args["package_count"] == 48
        assert row6_args["net_weight_grams"] == 4800
        schema_copy = json.loads(json.dumps(manifest_params))
        schema_copy["properties"]["supersedes_version"].pop("nullable", None)
        assert not validator_for(schema_copy)(schema_copy).is_valid(row6_args)
        assert locate_malformed_token_spans(
            parser, _ByteTokenizer(), list(row6_wire.encode()), row6_wire, [manifest_tool], validate_schema=True
        )
        corrected_row6 = row6_wire.replace("\nNone\n", "\nnull\n")
        [corrected_call] = parser.extract_tool_calls(corrected_row6, [manifest_tool])
        assert json.loads(corrected_call.arguments)["supersedes_version"] is None
        assert validator_for(schema_copy)(schema_copy).is_valid(json.loads(corrected_call.arguments))
        assert locate_malformed_token_spans(
            parser, _ByteTokenizer(), list(corrected_row6.encode()), corrected_row6, [manifest_tool], validate_schema=True
        ) == []

        # 3) data_rebuilt row 263 / msg 4 + row 264 / msg 4 negative control (NetworkDesk filter semantics).
        networkdesk_tool = {
            "name": "networkdesk_list_provisioning_requests",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {"type": ["string", "null"], "nullable": True},
                    "line_id": {"type": ["string", "null"], "nullable": True},
                    "case_id": {"type": ["string", "null"], "nullable": True},
                    "is_current": {"type": ["boolean", "null"], "nullable": True},
                },
            },
        }
        stored_requests = [
            SimpleNamespace(request_id="PRV-2026-0644", line_id="LN-30251", case_id="CW-2026-0412", is_current=True),
            SimpleNamespace(request_id="PRV-2026-0645", line_id="LN-30385", case_id="CW-2026-0413", is_current=True),
            SimpleNamespace(request_id="PRV-2026-0646", line_id="LN-30377", case_id="CW-2026-0414", is_current=True),
            SimpleNamespace(request_id="PRV-2026-0647", line_id="LN-30361", case_id="CW-2026-0415", is_current=True),
            SimpleNamespace(request_id="PRV-2026-0648", line_id="LN-30392", case_id="CW-2026-0416", is_current=True),
            SimpleNamespace(request_id="PRV-2026-0649", line_id="LN-30403", case_id="CW-2026-0417", is_current=True),
            SimpleNamespace(request_id="PRV-2026-0650", line_id="LN-30411", case_id="CW-2026-0418", is_current=True),
        ]

        def filter_requests(request_id=None, line_id=None, case_id=None, is_current=None):
            matched = []
            for version in stored_requests:
                if request_id is not None and version.request_id != request_id:
                    continue
                if line_id is not None and version.line_id != line_id:
                    continue
                if case_id is not None and version.case_id != case_id:
                    continue
                if is_current is not None and version.is_current != is_current:
                    continue
                matched.append(version)
            return len(matched)

        row263_wire = (
            "<tool_call>\n<function=networkdesk_list_provisioning_requests>\n"
            "<parameter=request_id>\nNone\n</parameter>\n"
            "<parameter=line_id>\nNone\n</parameter>\n"
            "<parameter=case_id>\nNone\n</parameter>\n"
            "<parameter=is_current>\nNone\n</parameter>\n"
            "</function>\n</tool_call>"
        )
        [row263_call] = parser.extract_tool_calls(row263_wire, [networkdesk_tool])
        row263_args = json.loads(row263_call.arguments)
        assert row263_args == {
            "request_id": "None",
            "line_id": "None",
            "case_id": "None",
            "is_current": "None",
        }
        assert filter_requests(**row263_args) == 0
        [corrected_row263] = parser.extract_tool_calls(row263_wire.replace("\nNone\n", "\nnull\n"), [networkdesk_tool])
        assert json.loads(corrected_row263.arguments) == {
            "request_id": None, "line_id": None, "case_id": None, "is_current": None,
        }
        assert filter_requests(**json.loads(corrected_row263.arguments)) == 7
        assert filter_requests() == 7
        assert filter_requests(request_id="None", line_id="None", case_id="None", is_current=False) == 0

        row264_wire = (
            "<tool_call>\n<function=networkdesk_list_provisioning_requests>\n"
            "<parameter=is_current>\nTrue\n</parameter>\n"
            "</function>\n</tool_call>"
        )
        [row264_call] = parser.extract_tool_calls(row264_wire, [networkdesk_tool])
        row264_args = json.loads(row264_call.arguments)
        assert row264_args == {"is_current": "True"}
        assert filter_requests(**row264_args) == 0
        [corrected_row264] = parser.extract_tool_calls(row264_wire.replace("\nTrue\n", "\ntrue\n"), [networkdesk_tool])
        assert json.loads(corrected_row264.arguments) == {"is_current": True}
        assert filter_requests(**json.loads(corrected_row264.arguments)) == 7

    def test_glm53_parser_remains_isolated_from_qwen_native_none(self):
        tools = [{
            "type": "function",
            "function": {
                "name": "net_list",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "request_id": {"type": ["string", "null"], "nullable": True},
                        "is_current": {"type": ["boolean", "null"], "nullable": True},
                    },
                },
            },
        }]
        glm_wire = (
            "<tool_call>net_list"
            "<arg_key>request_id</arg_key><arg_value>None</arg_value>"
            "<arg_key>is_current</arg_key><arg_value>None</arg_value>"
            "</tool_call>"
        )
        [call] = GLM53ToolParser().extract_tool_calls(glm_wire, tools)
        assert json.loads(call.arguments) == {"request_id": "None", "is_current": False}

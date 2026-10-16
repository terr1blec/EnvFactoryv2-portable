import json

from src.tools.tool_parser import DeepSeek_V4ToolParser, GLM53ToolParser, get_tool_parser
from src.tools.tool_template import GLM53Flash_Template, get_template


TOOLS = [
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


def test_extracts_glm53_flash_call_with_schema_types():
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

    calls = parser.extract_tool_calls(text, TOOLS)

    assert len(calls) == 1
    assert calls[0].name == "search"
    assert json.loads(calls[0].arguments) == {
        "query": "weather in Beijing",
        "limit": 5,
        "exact": True,
        "filters": {"lang": "zh"},
    }


def test_extracts_zero_argument_and_adjacent_parallel_calls():
    parser = GLM53ToolParser()
    text = (
        "<tool_call>ping</tool_call>"
        "<tool_call>search<arg_key>query</arg_key><arg_value>docs</arg_value></tool_call>"
    )

    calls = parser.extract_tool_calls(text, TOOLS)

    assert [(call.name, json.loads(call.arguments)) for call in calls] == [
        ("ping", {}),
        ("search", {"query": "docs"}),
    ]


def test_rejects_malformed_argument_markup_but_keeps_other_calls():
    parser = GLM53ToolParser()
    text = (
        "<tool_call>search<arg_key>query</arg_key>missing value tag</tool_call>"
        "<tool_call>ping</tool_call>"
    )

    calls = parser.extract_tool_calls(text, TOOLS)

    assert [(call.name, json.loads(call.arguments)) for call in calls] == [("ping", {})]
    assert parser.count_tool_call_attempts(text) == 2


def test_recovers_argument_with_missing_value_opener():
    parser = GLM53ToolParser()
    text = "<tool_call>search<arg_key>query</arg_key>release notes</arg_value></tool_call>"

    calls = parser.extract_tool_calls(text, TOOLS)

    assert len(calls) == 1
    assert json.loads(calls[0].arguments) == {"query": "release notes"}


def test_formats_responses_and_reconstructs_glm_trajectory():
    parser = GLM53ToolParser()
    response = parser.format_tool_responses([{"result": '{"ok":true}'}])
    text = (
        "[gMASK]<sop><|assistant|><think>checking</think>"
        "<tool_call>ping</tool_call><|observation|>"
        + response
        + "<|assistant|>done"
    )

    assert response == '<tool_response>{"ok":true}</tool_response>'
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


def test_registry_and_template_support_glm53_flash():
    assert isinstance(get_tool_parser("glm53"), GLM53ToolParser)
    assert get_template("GLM-5.3-Flash") is GLM53Flash_Template

    system = GLM53Flash_Template.build_system("Be concise.", TOOLS)
    assert "Be concise." in system
    assert "<tool_call>{function-name}<arg_key>" in system
    assert '"name": "search"' in system
    assert '"type": "function"' not in system


def test_deepseek_parses_spaced_dsml_calls_from_live_generation():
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


def test_deepseek_parses_spaced_dsml_non_string_parameter():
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

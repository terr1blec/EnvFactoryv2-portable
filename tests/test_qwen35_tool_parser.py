import json

import pytest

from src.tools.tool_parser import get_tool_parser


TOOLS = [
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


def call(**values):
    params = "".join(f"<parameter={key}>\n{value}\n</parameter>\n" for key, value in values.items())
    text = f"<tool_call>\n<function=api_fetch>\n{params}</function>\n</tool_call>"
    [tool_call] = get_tool_parser("qwen3_coder").extract_tool_calls(text, TOOLS)
    return json.loads(tool_call.arguments)


def test_optional_string_keeps_the_raw_value():
    body = "{'name': 'Ada', 'active': True}"
    assert call(url="/v1/users", body=body)["body"] == body
    assert call(url="/v1/users", body='[{"id": 1}]')["body"] == '[{"id": 1}]'


def test_optional_non_string_members_are_still_coerced():
    arguments = call(url="/v1/users", limit="5", filters='{"team": "core"}', body="null")
    assert arguments["limit"] == 5
    assert arguments["filters"] == {"team": "core"}
    assert arguments["body"] is None


def test_malformed_spans_preserve_valid_parallel_calls_and_reasoning():
    parser = get_tool_parser("qwen3_coder")
    bad = "<function=>bad</function>"
    good = "<function=api_fetch><parameter=url>/v1</parameter></function>"
    text = f"<think>Example: <tool_call>{bad}</tool_call></think><tool_call>{good}{bad}</tool_call>"
    spans = parser.malformed_call_spans(text, TOOLS)
    assert len(spans) == 1
    assert text[slice(*spans[0])] == bad
    assert spans[0][0] > text.index("</think>")


def test_malformed_spans_find_bare_function_alongside_valid_wrapper():
    parser = get_tool_parser("qwen3_coder")
    bare = "<function=api_fetch></function>"
    text = bare + "<tool_call>" + bare + "</tool_call>"
    assert parser.malformed_call_spans(text, TOOLS) == [(0, len(bare))]


def test_malformed_spans_keep_existing_missing_closing_tag_recovery():
    parser = get_tool_parser("qwen3_coder")
    text = "<tool_call><function=api_fetch><parameter=url>/v1"
    assert len(parser.extract_tool_calls(text, TOOLS)) == 1
    assert parser.malformed_call_spans(text, TOOLS) == []


@pytest.mark.parametrize("body", [
    "literal <function=>", "literal <tool_call>", "<tool_call><function=>",
    "literal <think><function=>", "literal </think><function=>",
])
@pytest.mark.parametrize("prefix", ["", "<think>plan</think>"])
@pytest.mark.parametrize("closing_wrapper", ["", "</tool_call>"])
def test_literal_markup_in_valid_arguments_is_not_an_extra_malformed_call(body, prefix, closing_wrapper):
    parser = get_tool_parser("qwen3_coder")
    good = f"<function=api_fetch><parameter=body>{body}</parameter></function>"
    bad = "<function=></function>"
    assert parser.malformed_call_spans(f"{prefix}<tool_call>{good}{closing_wrapper}", TOOLS) == []
    text = f"{prefix}<tool_call>{good}{bad}{closing_wrapper}"
    [parsed] = parser.extract_tool_calls(text, TOOLS)
    assert json.loads(parsed.arguments) == {"body": body}
    # An unfinished wrapper crossing a reasoning marker is ambiguous: skip
    # its local feedback rather than reinterpreting argument text as a call.
    expected = [] if not closing_wrapper and "think>" in body else [bad]
    assert [text[start:end] for start, end in parser.malformed_call_spans(text, TOOLS)] == expected


def test_malformed_spans_detect_empty_wrapper_and_unfinished_function():
    parser = get_tool_parser("qwen3_coder")
    text = "<tool_call>not a function</tool_call><tool_call><function="
    spans = parser.malformed_call_spans(text, TOOLS)
    assert [text[start:end] for start, end in spans] == [
        "<tool_call>not a function</tool_call>", "<function=",
    ]


@pytest.mark.parametrize("text", [
    "<think>Consider <tool_call><function=>bad</function></tool_call>",
    "Example: <tool_call><function=>bad</function>\n</think>\nfinal answer",
])
def test_malformed_spans_ignore_explicit_or_implicit_reasoning(text):
    parser = get_tool_parser("qwen3_coder")
    assert parser.malformed_call_spans(text) == []

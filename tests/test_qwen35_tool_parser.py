import json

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

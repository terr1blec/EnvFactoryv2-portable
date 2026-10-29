"""Behavior evidence for review covers both tool-call transports."""
import json

from src.gen.env_gen.validation import _recorded_calls


def test_recorded_calls_include_text_tool_sessions_and_deduplicate_native_calls(tmp_path):
    logs = tmp_path / "logs/QueryGen"
    logs.mkdir(parents=True)
    (logs / "propose.json").write_text(json.dumps({"ProposeAgent": [{"messages": [
        {"assistant": '<tool_calls><invoke name="counter_add"><parameter name="amount" '
                      'string="false">2</parameter></invoke></tool_calls>'},
        {"assistant": '<invoke name="counter_add">{"amount": 5}</invoke>'},
        {"tool_call": {"name": "counter_add", "arguments": '{"amount": 2}'}},
        {"assistant": '<invoke name="other_add">{"amount": 1}</invoke>'},
        {"user": '<invoke name="counter_add">{"amount": 99}</invoke>'},
    ]}]}))
    assert _recorded_calls(tmp_path, "Counter") == [
        ("counter_add", {"amount": 2}), ("counter_add", {"amount": 5})]


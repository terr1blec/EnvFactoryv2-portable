"""Canonical tool spelling shared by SFT preprocessing and RL history."""
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest
from jinja2 import Environment

from src.utils.qwen_tool_serialization import (
    canonicalize_chat_template, patch_tokenizer_chat_template, serialize_tool_call,
)
from src.data import process_data
from src.tools.tool_parser import Qwen35ToolParser
from src.eval.toolagent.runtime.common import _render_messages as render_eval_messages
from test_slime_evaluation_adapter import adapter


LEGACY_EXPRESSION = (
    "args_value | tojson | safe if args_value is mapping or "
    "(args_value is sequence and args_value is not string) else args_value | string"
)
LEGACY_TEMPLATE = """{%- for message in messages %}
{%- for call in message.tool_calls|default([]) %}
{{- '<tool_call>\\n<function=' + call.function.name + '>\\n' }}
{%- for args_name, args_value in call.function.arguments.items() %}
{{- '<parameter=' + args_name + '>\\n' }}
{%- set args_value = """ + LEGACY_EXPRESSION + """ %}
{{- args_value }}{{- '\\n</parameter>\\n' }}
{%- endfor %}{{- '</function>\\n</tool_call>' }}
{%- endfor %}{%- endfor %}"""
ARGS = {
    "required_null": None, "optional_null": None, "yes": True, "no": False,
    "number": 7, "fraction": 0.5, "empty": "", "label": 'REL-2026-0093 "quoted" 中文',
    "literal_none": "None", "literal_true": "True",
    "object": {"empty": None, "yes": True, "no": False, "text": "None"},
    "array": [None, True, False, "None", 0],
}
TOOLS = [{"type": "function", "function": {"name": "probe", "parameters": {
    "type": "object", "properties": {
        "required_null": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        "optional_null": {"type": ["string", "null"]},
        "yes": {"type": "boolean"}, "no": {"type": "boolean"},
        "number": {"type": "integer"}, "fraction": {"type": "number"},
        **{key: {"type": "string"} for key in ("empty", "label", "literal_none", "literal_true")},
        "object": {"type": "object"}, "array": {"type": "array"},
    }, "required": ["required_null"],
}}}]


class Tokenizer:
    def __init__(self, text=LEGACY_TEMPLATE):
        self.chat_template = text

    def apply_chat_template(self, messages, **kwargs):
        return Environment().from_string(self.chat_template).render(messages=messages, **kwargs)


def messages(arguments=ARGS):
    return [{"role": "user", "content": "probe"}, {"role": "assistant", "content": "",
            "tool_calls": [{"type": "function", "function": {"name": "probe", "arguments": arguments}}]}]


def assert_arguments(text, expected=ARGS):
    calls = Qwen35ToolParser().extract_tool_calls(text, TOOLS)
    assert len(calls) == 1
    assert json.loads(calls[0].arguments) == expected
    for key, value in expected.items():
        if value is None or type(value) is bool:
            assert f"<parameter={key}>\n{json.dumps(value)}\n</parameter>" in text
    assert '<parameter=label>\nREL-2026-0093 "quoted" 中文\n</parameter>' in text
    assert "<parameter=literal_none>\nNone\n</parameter>" in text


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_nonfinite_values_fail_instead_of_emitting_non_json(value):
    with pytest.raises(ValueError):
        serialize_tool_call("probe", {"value": value})
    with pytest.raises(ValueError):
        serialize_tool_call("probe", {"nested": [value]})


def test_non_object_arguments_fail():
    with pytest.raises(ValueError, match="JSON object"):
        serialize_tool_call("probe", [None])


@pytest.mark.parametrize("runtime", ["eval", "rollout"])
def test_jinja_fix_and_runtime_rl_history_preserve_arguments(runtime, adapter):
    render_messages = render_eval_messages if runtime == "eval" else adapter._render_messages
    tokenizer = Tokenizer()
    legacy = tokenizer.apply_chat_template(messages())
    assert "<parameter=required_null>\nNone\n</parameter>" in legacy
    assert "<parameter=yes>\nTrue\n</parameter>" in legacy
    original = deepcopy(messages())
    fixed = render_messages(tokenizer, original, TOOLS, False)
    assert_arguments(fixed)
    assert original == messages()
    assert not patch_tokenizer_chat_template(tokenizer), "Second install must be a no-op"


def test_named_templates_and_unrelated_text_are_not_rewritten():
    text = "Unrelated description: None True False; string literal None; " + LEGACY_EXPRESSION
    templates = {"default": text, "tool_use": LEGACY_TEMPLATE}
    fixed = canonicalize_chat_template(templates)
    assert fixed["default"] == text
    assert templates["tool_use"] == LEGACY_TEMPLATE
    assert canonicalize_chat_template(fixed) == fixed
    assert canonicalize_chat_template(None) is None


def test_spacing_variants_of_upstream_expression_are_patched():
    variant = LEGACY_TEMPLATE.replace(LEGACY_EXPRESSION, LEGACY_EXPRESSION.replace(" | ", "|").replace(" or ", "\n or "))
    assert_arguments(Tokenizer(canonicalize_chat_template(variant)).apply_chat_template(messages()))


@pytest.mark.parametrize("sorted_arguments", [False, True], ids=["row4560", "row4562"])
def test_real_riverview_string_null_fields_roundtrip_with_nullable_control(sorted_arguments):
    # Two supervised calls from the same frozen phase, with different key orders.
    name = "riverviewdental_import_delivery_confirmation"
    arguments = {
        "shipment_id": "MDC-2026-0311", "confirmation_version": 1, "supersedes_version": None,
        "status": "DELIVERY_EXCEPTION", "shipment_request_id": "SHPREQ-2026-0084",
        "shipment_request_version": 2, "case_id": "CASE-2026-0412", "case_version": 1,
        "courier_id": "COURIER-004", "delivered_at": "2026-08-06T14:20:00Z", "received_by": "null",
        "package_count": 1, "condition": "SEALED_INTACT", "signature_ref": "null",
    }
    if sorted_arguments:
        arguments = dict(sorted(arguments.items()))
    properties = {key: {"type": "integer" if type(value) is int else "string"}
                  for key, value in arguments.items()}
    properties["supersedes_version"] = {"type": ["integer", "null"], "nullable": True}
    tools = [{"type": "function", "function": {"name": name, "parameters": {
        "type": "object", "properties": properties, "required": list(arguments),
    }}}]

    tokenizer = Tokenizer(canonicalize_chat_template(LEGACY_TEMPLATE))
    text = tokenizer.apply_chat_template([{"role": "assistant", "tool_calls": [
        {"function": {"name": name, "arguments": arguments}},
    ]}])
    [parsed] = Qwen35ToolParser().extract_tool_calls(text, tools)
    decoded = json.loads(parsed.arguments)
    assert decoded == arguments
    assert decoded["received_by"] == "null" and type(decoded["received_by"]) is str
    assert decoded["signature_ref"] == "null" and type(decoded["signature_ref"]) is str
    assert decoded["supersedes_version"] is None
    assert process_data._sft_call_schema_issue({"name": name, "arguments": decoded}, tools) is None
    damaged = {**decoded, "received_by": None}
    assert process_data._sft_call_schema_issue({"name": name, "arguments": damaged}, tools).endswith(":type")


def test_sft_export_preserves_required_optional_null_and_literal_strings(monkeypatch, tmp_path):
    arguments = {"required_null": None, "optional_null": None, "enabled": True, "disabled": False,
                 "literal": "None", "payload": {"empty": None}}
    attempt = {"judge": {"decision": True}, "termination_reason": "assistant_final", "trajectory": [
        {"role": "user", "content": "probe"},
        {"role": "assistant", "content": "", "tools": [{"name": "probe", "arguments": arguments}]},
        {"role": "tool", "content": "", "tools": [{"name": "probe", "result": {"success": True}}]},
        {"role": "assistant", "content": "done"},
    ]}
    turn = {"best_task": {}}
    monkeypatch.setattr(process_data, "_training_turns", lambda *args, **kwargs: [(turn, [], [({}, [attempt])])])
    monkeypatch.setattr(process_data, "unlocked_envs", lambda *args, **kwargs: ["Env"])
    manager = SimpleNamespace(filter_tools=lambda _envs, *, exporter_version: [])
    original = deepcopy(attempt)
    rows = process_data.convert_to_swift_format({"id": "test", "envs": ["Env"]}, manager)
    assert len(rows) == 1
    call, = [message for message in rows[0]["messages"] if message["role"] == "tool_call"]
    assert call["loss"] is True
    assert json.loads(call["content"]) == {"name": "probe", "arguments": arguments}
    assert '"required_null": null' in call["content"] and '"optional_null": null' in call["content"]
    assert '"enabled": true' in call["content"] and '"disabled": false' in call["content"]
    assert rows[0]["metadata"]["sft_tool_serialization"] == {
        "policy": "json-literals-v1",
        "backend": "ms-swift-native",
    }
    masking = rows[0]["metadata"]["sft_call_masking"]
    assert masking["granularity"] == "tool_call_batch_and_reasoning"
    assert attempt == original


def test_rl_frozen_history_preserves_native_null_bool_and_string():
    arguments = {"empty": None, "enabled": True, "literal": "None", "payload": {"empty": None}}
    history = process_data._trajectory_to_messages([
        {"role": "assistant", "content": "", "tools": [{"name": "probe", "arguments": json.dumps(arguments)}]},
    ])
    assert history[0]["tool_calls"][0]["function"]["arguments"] == arguments

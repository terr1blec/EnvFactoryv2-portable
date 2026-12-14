"""Malformed-call supervision stays aligned to sampled IDs, including UTF-8."""

import pytest

from src.rollout.slime.format_mask import locate_malformed_token_spans
from src.tools.tool_parser import get_tool_parser


class ByteTokenizer:
    eos_token = "<eos>"

    def decode(self, ids, **kwargs):
        return bytes(ids).decode("utf-8", errors="replace")


def test_local_mask_excludes_reasoning_valid_calls_and_unicode_neighbors():
    parser = get_tool_parser("qwen3_coder")
    bad = "<function=>錯誤 🧪</function>"
    prefix = "<think>先检查 🧪</think><tool_call><function=good><parameter=body>literal <function=></parameter></function>"
    suffix = "</tool_call>完成"
    text = prefix + bad + suffix
    ids = list(text.encode())
    original = ids.copy()
    spans = locate_malformed_token_spans(parser, ByteTokenizer(), ids, text)
    assert spans == [(len(prefix.encode()), len((prefix + bad).encode()))]
    assert ids == original
    assert bytes(ids[slice(*spans[0])]).decode() == bad


def test_valid_generation_does_not_decode_tokens():
    class NoDecode:
        def decode(self, *args, **kwargs):
            pytest.fail("Valid generation should not decode sampled IDs")

    text = "<tool_call><function=good></function></tool_call>"
    assert locate_malformed_token_spans(get_tool_parser("qwen3_coder"), NoDecode(), [1], text) == []


@pytest.mark.parametrize("closed, text_includes_eos", [(True, False), (True, True), (False, True)])
def test_eos_is_not_penalized_even_after_an_unfinished_call(closed, text_includes_eos):
    text = "<tool_call>bad" + ("</tool_call>" if closed else "")
    ids = list((text + "<eos>").encode())
    output = text + ("<eos>" if text_includes_eos else "")
    spans = locate_malformed_token_spans(get_tool_parser("qwen3_coder"), ByteTokenizer(), ids, output)
    assert spans == [(0, len(text))]


def test_alignment_mismatch_is_explicit():
    with pytest.raises(ValueError, match="decoded text differs"):
        locate_malformed_token_spans(get_tool_parser("qwen3_coder"), ByteTokenizer(), list(b"other"), "<tool_call>bad</tool_call>")


def test_merged_token_with_unrelated_text_is_not_penalized():
    class MergedTokenizer:
        eos_token = None

        def decode(self, ids, **kwargs):
            return "".join(["reasoning<tool_call>", "bad</tool_call>"][i] for i in ids)

    text = "reasoning<tool_call>bad</tool_call>"
    assert locate_malformed_token_spans(get_tool_parser("qwen3_coder"), MergedTokenizer(), [0, 1], text) == [(1, 2)]


def test_mixed_bpe_boundary_trims_valid_call_delimiter():
    pieces = ["<tool_call>", "<function=good></function", "><", "function=></function>", "</tool_call>"]

    class MergedTokenizer:
        eos_token = None

        def decode(self, ids, **kwargs):
            return "".join(pieces[i] for i in ids)

    text = "".join(pieces)
    assert locate_malformed_token_spans(get_tool_parser("qwen3_coder"), MergedTokenizer(), list(range(5)), text) == [(3, 4)]


def test_fully_merged_bad_call_is_an_explicit_alignment_failure():
    class MergedTokenizer:
        eos_token = None

        def decode(self, ids):
            return "reasoning<tool_call>bad</tool_call>" if ids else ""

    text = "reasoning<tool_call>bad</tool_call>"
    with pytest.raises(ValueError, match="no complete tokens"):
        locate_malformed_token_spans(get_tool_parser("qwen3_coder"), MergedTokenizer(), [1], text)


def test_base_parser_labels_only_bad_wrapper_among_valid_parallel_calls():
    parser = get_tool_parser("glm53")
    bad = "<tool_call>search<arg_key>query</arg_key>missing value tag</tool_call>"
    good = "<tool_call>ping</tool_call>"
    text = bad + good
    assert locate_malformed_token_spans(parser, ByteTokenizer(), list(text.encode()), text) == [(0, len(bad))]


def test_adjacent_bad_calls_keep_individual_spans_for_per_call_weighting():
    bad = "<function=></function>"
    prefix = "<tool_call>"
    text = prefix + bad * 2 + "</tool_call>"
    begin = len(prefix)
    assert locate_malformed_token_spans(get_tool_parser("qwen3_coder"), ByteTokenizer(), list(text.encode()), text) == [
        (begin, begin + len(bad)), (begin + len(bad), begin + len(bad) * 2),
    ]


SCHEMAS = [{"function": {"name": "lookup", "parameters": {
    "type": "object", "properties": {"id": {"type": "string"}},
    "required": ["id"], "additionalProperties": False,
}}}]


@pytest.mark.parametrize("bad", [
    "<function=unknown><parameter=id>x</parameter></function>",
    "<function=lookup></function>",
    "<function=lookup><parameter=id>x</parameter><parameter=extra>y</parameter></function>",
    "<function=lookup><parameter=id>x</parameter><parameter=id>y</parameter></function>",
])
def test_training_schema_feedback_selects_only_invalid_parallel_call(bad):
    good = "<function=lookup><parameter=id>ok</parameter></function>"
    text = "<think>plan</think><tool_call>" + good + bad + "</tool_call>"
    parser = get_tool_parser("qwen3_coder")
    before = parser.extract_tool_calls(text, SCHEMAS)
    spans = locate_malformed_token_spans(parser, ByteTokenizer(), list(text.encode()), text,
                                         SCHEMAS, validate_schema=True)
    assert [bytes(text.encode()[start:end]).decode() for start, end in spans] == [bad]
    assert parser.extract_tool_calls(text, SCHEMAS) == before
    assert locate_malformed_token_spans(parser, ByteTokenizer(), list(text.encode()), text, SCHEMAS) == []


def test_training_protocol_feedback_excludes_reasoning_and_literal_argument_tags():
    literal = "<tool_response>example</tool_response>"
    good = f"<function=lookup><parameter=id>{literal}</parameter></function>"
    text = f"<think>{literal}</think><tool_call>{good}</tool_call>{literal}"
    spans = locate_malformed_token_spans(get_tool_parser("qwen3_coder"), ByteTokenizer(),
                                         list(text.encode()), text, SCHEMAS, validate_schema=True)
    assert spans == [(len(text) - len(literal), len(text))]


def test_schema_feedback_preserves_optional_null_and_allowed_extra_arguments():
    tools = [{"function": {"name": "lookup", "parameters": {
        "type": "object", "properties": {"id": {"type": ["string", "null"]}},
    }}}]
    text = "<tool_call><function=lookup><parameter=id>null</parameter><parameter=extra>x</parameter></function>"
    assert locate_malformed_token_spans(get_tool_parser("qwen3_coder"), ByteTokenizer(),
                                         list(text.encode()), text, tools, validate_schema=True) == []


@pytest.mark.parametrize("unfinished", [
    "<tool_call><function=lookup>",
    "<tool_call>broken",
    "<tool_call><function=lookup><parameter=id>",
    "<tool_call><function=><parameter=note><tool_response>example</tool_response>",
])
def test_budget_cut_keeps_completed_bad_calls_without_penalizing_unfinished_calls(unfinished):
    bad = "<function=unknown><parameter=id>x</parameter></function>"
    prefix = "<think>reason</think><tool_call>" + bad + "</tool_call>"
    text = prefix + unfinished
    parser = get_tool_parser("qwen3_coder")
    ids = list(text.encode())
    spans = locate_malformed_token_spans(parser, ByteTokenizer(), ids, text, SCHEMAS,
                                         validate_schema=True, truncated=True)
    assert [bytes(ids[start:end]).decode() for start, end in spans] == [bad]


def test_budget_cut_keeps_complete_malformed_wrapper_but_not_partial_wrapper():
    bad = "<tool_call>broken</tool_call>"
    text = bad + "<tool_call>unfinished"
    assert locate_malformed_token_spans(get_tool_parser("qwen3_coder"), ByteTokenizer(),
                                         list(text.encode()), text, truncated=True) == [(0, len(bad))]


def test_real_built_nullable_tool_executes_null_without_negative_schema_feedback():
    import copy
    import json
    from typing import Optional

    from src.rollout.slime.format_mask import _invalid_qwen_spans
    from src.tools.tool_manager import ToolManager
    from src.tools.tool_schema import build_schema_from_fn

    def accept_nullable(note: Optional[str] = None, items: Optional[list] = None) -> str:
        """Accept absent optional values.

        Args:
            note: Optional textual note.
            items: Optional list of items.

        Returns:
            Accepted optional values.
        """
        return "accepted" if note is None and items is None else "provided"

    built = build_schema_from_fn(accept_nullable, tool_name="test_accept_nullable")
    tools = [built.model_dump(exclude_none=True)]
    original = copy.deepcopy(tools)
    parser = get_tool_parser("qwen3_coder")
    good = "<function=test_accept_nullable><parameter=note>null</parameter><parameter=items>null</parameter></function>"
    bad = "<function=test_accept_nullable><parameter=note>null</parameter><parameter=items>not-an-array</parameter></function>"
    text = "<tool_call>" + good + bad + "</tool_call>"
    calls = parser.extract_tool_calls(text, tools)
    assert json.loads(calls[0].arguments) == {"note": None, "items": None}

    manager = object.__new__(ToolManager)
    manager._servers = {"Test": {}}
    manager._tool_schemas = {"test_accept_nullable": built}
    manager._clients = {"Test-smoke": {"tools": {"accept_nullable": accept_nullable}}}
    try:
        assert manager.call_tool("Test-smoke", calls[0].name, calls[0].arguments) == "accepted"
    finally:
        manager.shutdown()
    spans = _invalid_qwen_spans(parser, text, tools)
    assert [text[start:end] for start, end in spans] == [bad]
    assert tools == original


def test_nested_nullable_unions_preserve_enum_const_and_default_literal_data():
    import copy
    import json

    from src.rollout.slime.format_mask import _invalid_qwen_spans, _schema_validator

    literal = {"nullable": True, "type": "string", "properties": {"x": {"nullable": True, "type": "string"}}}
    payload_schema = {"type": "object", "properties": {
        "choice": {"type": "string", "enum": ["yes"], "nullable": True},
        "branch": {"anyOf": [{"type": "integer"}, {"type": "string", "nullable": True}]},
        "literal": {"type": "object", "enum": [literal], "const": literal, "default": literal},
    }, "required": ["choice", "branch", "literal"]}
    schema = {"type": "object", "properties": {"payload": payload_schema}, "required": ["payload"]}
    tools = [{"function": {"name": "lookup", "parameters": schema}}]
    original = copy.deepcopy(tools)
    good_payload = {"choice": None, "branch": None, "literal": literal}

    def function(payload):
        return "<function=lookup><parameter=payload>" + json.dumps(payload) + "</parameter></function>"

    good = function(good_payload)
    bad_calls = [function({**good_payload, "choice": "not-in-enum"}),
                 function({**good_payload, "branch": {}}),
                 function({**good_payload, "literal": {**literal, "nullable": False}})]
    text = "<tool_call>" + good + "".join(bad_calls) + "</tool_call>"
    spans = _invalid_qwen_spans(get_tool_parser("qwen3_coder"), text, tools)
    assert [text[start:end] for start, end in spans] == bad_calls
    compiled = _schema_validator(json.dumps(schema, sort_keys=True))
    assert compiled.schema["properties"]["payload"]["properties"]["literal"]["default"] == literal
    assert tools == original


def test_repetition_alignment_selects_only_executed_function_in_mixed_parallel_batch():
    from src.rollout.slime.format_mask import locate_tool_call_token_spans

    parser = get_tool_parser("qwen3_coder")
    first = "<function=lookup><parameter=id>first</parameter></function>"
    second = "<function=lookup><parameter=id>第二个 🧪</parameter></function>"
    text = "<think>reason</think><tool_call>" + first + second + "</tool_call>"
    calls = parser.extract_tool_calls(text, SCHEMAS)
    spans = locate_tool_call_token_spans(parser, ByteTokenizer(), list(text.encode()), text, SCHEMAS, calls, [1])
    assert [bytes(text.encode()[start:end]).decode() for start, end in spans] == [second]


def test_repetition_alignment_trims_bpe_shared_with_good_call():
    from src.rollout.slime.format_mask import locate_tool_call_token_spans

    pieces = ["<tool_call>", "<function=good></function", "><", "function=bad></function>", "</tool_call>"]

    class Tokenizer:
        eos_token = None

        def decode(self, ids, **kwargs):
            return "".join(pieces[index] for index in ids)

    text = "".join(pieces)
    parser = get_tool_parser("qwen3_coder")
    calls = parser.extract_tool_calls(text)
    assert locate_tool_call_token_spans(parser, Tokenizer(), list(range(5)), text, None, calls, [1]) == [(3, 4)]


def test_repetition_alignment_is_explicit_on_unmatched_execution_or_token_ids():
    from src.rollout.slime.format_mask import locate_tool_call_token_spans

    text = "<tool_call><function=lookup><parameter=id>x</parameter></function></tool_call>"
    parser = get_tool_parser("qwen3_coder")
    calls = parser.extract_tool_calls(text, SCHEMAS)
    with pytest.raises(ValueError, match="executed"):
        locate_tool_call_token_spans(parser, ByteTokenizer(), list(text.encode()), text, SCHEMAS, [], [0])
    with pytest.raises(ValueError, match="decoded text differs"):
        locate_tool_call_token_spans(parser, ByteTokenizer(), list(b"other"), text, SCHEMAS, calls, [0])


@pytest.mark.parametrize("generated, executed", [("true", "1"), ("1", "1.0")])
def test_repetition_alignment_preserves_executed_argument_types(generated, executed):
    from types import SimpleNamespace
    from src.rollout.slime.format_mask import locate_tool_call_token_spans

    text = f'<tool_call>{{"name":"lookup","arguments":{{"id":{generated}}}}}</tool_call>'
    parser = get_tool_parser("qwen3")
    calls = [SimpleNamespace(name="lookup", arguments=f'{{"id":{executed}}}')]
    with pytest.raises(ValueError, match="executed"):
        locate_tool_call_token_spans(parser, ByteTokenizer(), list(text.encode()), text, None, calls, [0])

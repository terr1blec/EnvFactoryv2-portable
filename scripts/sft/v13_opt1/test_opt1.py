"""Small regressions for the opt-in recipe, without needing a model."""

import functools
import json
import operator
from copy import deepcopy

import pytest

from scripts.sft.v12.native import check
from scripts.sft.v13_opt1.prepare import clean
from src.utils.hashing import sha256_json

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "id": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    "opt": {"type": ["string", "null"]},
                },
                "required": ["query", "id"],
            },
        },
    }
]


def msg(role, content):
    m = {"role": role, "content": content}
    if role in ("assistant", "tool_call"):
        m["loss"] = True
    return m


def batch(*args, errors=()):
    calls = [
        msg("tool_call", json.dumps({"name": "search", "arguments": x})) for x in args
    ]
    results = [
        msg("tool_response", json.dumps({"success": i not in errors}))
        for i in range(len(args))
    ]
    return [msg("assistant", "<think>check</think>"), *calls, *results]


def make(*turns):
    return [
        msg("system", "tools"),
        msg("user", "q"),
        *functools.reduce(operator.iadd, turns, []),
        msg("assistant", "<think>done</think>reply"),
    ]


def convert(ms):
    return clean(ms, TOOLS, "task", "phase_0", 0, "1")


def test_projection_fixed_schema_history_and_parallel_mask():
    before = deepcopy(TOOLS)
    args = {"query": "a", "id": None, "opt": None}
    ms = make(
        batch(args),
        [msg("user", "next")],
        batch(args, {"query": "b"}, errors=[1]),
        batch({"query": "c"}, errors=[0]),
        batch({"query": "d", "id": None}),
    )
    row = convert(ms)
    assert row["metadata"]["errors"] == 2 and row["metadata"]["kind"] == "recovery"
    assert row["metadata"]["stripped"] == 5
    assert TOOLS == before
    other = convert(make(batch({"query": "other", "id": "abc"})))
    assert (
        row["metadata"]["menu"]
        == other["metadata"]["menu"]
        == sha256_json(before, strict=True)
    )
    assert [m["loss"] for m in ms if m["role"] == "tool_call"] == [
        False,
        False,
        False,
        False,
        True,
    ]
    assert [m["loss"] for m in ms if m["role"] == "assistant"] == [
        False,
        False,
        False,
        True,
        True,
    ]
    assert all(
        list(json.loads(m["content"])["arguments"]) == ["query"]
        for m in ms
        if m["role"] == "tool_call"
    )


@pytest.mark.parametrize(
    "arg,reason",
    [
        ({}, "schema"),
        ({"query": None}, "null"),
        ({"query": "None"}, "literal_None"),
        ({"query": "a", "typo": 5}, "undeclared_keyword"),
        ({"query": 1}, "schema"),
    ],
)
def test_bad_masked_call(arg, reason):
    assert convert(make(batch(arg, errors=[0]))) == reason


def test_limits():
    turn = batch({"query": "a"})
    assert convert(make(turn, deepcopy(turn))) == "loop"
    assert (
        convert(make(batch(*[{"query": x} for x in "abc"], errors=[0, 1, 2])))
        == "multi_error"
    )


def test_native_counts_only_paid_omissions():
    ms = make(batch({"query": "a"}, errors=[0]), batch({"query": "b"}))
    row = convert(ms)
    row["tools"] = json.dumps(TOOLS)
    spec = ([1], 2, 3, 4, 5, 6)
    # Mock token boundaries only; actual release must use the cluster tokenizer.
    call = [1, 5, 8, 6, 3, 7, 4, 2, 9]
    final = [1, 5, 8, 6, 7, 2]

    class Template:
        def encode(self, inputs):
            return {
                "input_ids": call * 2 + final,
                "labels": [-100] * len(call) + call + final,
            }

    result = check(row, Template(), spec, opt1=True)
    assert result["required_nullable_omitted"] == 1
    assert result["masked_required_nullable_omitted"] == 1
    with pytest.raises(ValueError, match="contract"):
        check(row, Template(), spec)

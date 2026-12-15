"""Unit tests for scripts/sft/build_teacher_sft.py and scripts/sft/run_swift.sh."""
from __future__ import annotations

import copy
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.sft import build_teacher_sft as sft  # noqa: E402


SAMPLE_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "LedgerBooks__get_bill",
            "parameters": {
                "type": "object",
                "properties": {"bill_id": {"type": "string"}},
                "required": ["bill_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "LedgerBooks__post_credit",
            "parameters": {
                "type": "object",
                "properties": {
                    "bill_id": {"type": "string"},
                    "amount": {"type": "number"},
                },
                "required": ["bill_id", "amount"],
                "additionalProperties": False,
            },
        },
    },
]


def _make_messages(
    *,
    think: bool = True,
    err_count: int = 0,
    include_write: bool = True,
    final_reply: str = "Done. Credit applied cleanly.",
    leak_text: str = "",
) -> list[dict]:
    msgs: list[dict] = [
        {"role": "system", "content": "You are a helpful tool-using assistant."},
        {"role": "user", "content": "Apply the unapplied credit to bill NW-4471."},
    ]
    # Read step
    read_asst: dict = {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "id": "call_read_1",
                "type": "function",
                "function": {"name": "LedgerBooks__get_bill", "arguments": '{"bill_id": "NW-4471"}'},
            }
        ],
    }
    if think:
        read_asst["reasoning_content"] = "First inspect bill NW-4471."
    msgs.append(read_asst)
    msgs.append({"role": "tool", "tool_call_id": "call_read_1", "content": '{"bill_id": "NW-4471", "balance": 855.0}'})

    # Optional errored tool calls
    for idx in range(err_count):
        msgs.append({
            "role": "assistant",
            "content": "",
            **({"reasoning_content": f"Attempt {idx}."} if think else {}),
            "tool_calls": [
                {
                    "id": f"call_err_{idx}",
                    "type": "function",
                    "function": {"name": "LedgerBooks__post_credit", "arguments": '{"bill_id": "NW-4471", "amount": -1}'},
                }
            ],
        })
        msgs.append({
            "role": "tool",
            "tool_call_id": f"call_err_{idx}",
            "content": json.dumps({"status": "error", "error": "amount must be positive"}),
        })

    # Optional clean write call
    if include_write:
        msgs.append({
            "role": "assistant",
            "content": "",
            **({"reasoning_content": "Now post the valid credit."} if think else {}),
            "tool_calls": [
                {
                    "id": "call_write_1",
                    "type": "function",
                    "function": {"name": "LedgerBooks__post_credit", "arguments": '{"bill_id": "NW-4471", "amount": 855.0}'},
                }
            ],
        })
        msgs.append({"role": "tool", "tool_call_id": "call_write_1", "content": '{"ok": true, "balance": 0.0}'})

    msgs.append({
        "role": "assistant",
        "content": final_reply + leak_text,
        **({"reasoning_content": "Verified final balance is zero."} if think else {}),
    })
    return msgs


def test_is_error_tool_response_and_counting():
    assert sft.is_error_tool_response("Unknown function 'foo'") is True
    assert sft.is_error_tool_response("Invalid JSON in arguments for 'foo': bad") is True
    assert sft.is_error_tool_response('{"status": "error", "message": "nope"}') is True
    assert sft.is_error_tool_response('{"ok": false, "detail": "denied"}') is True
    assert sft.is_error_tool_response('{"error": "missing id"}') is True
    assert sft.is_error_tool_response("Error: timeout") is True
    assert sft.is_error_tool_response('{"ok": true, "error": null}') is False
    assert sft.is_error_tool_response('{"status": "posted", "id": "JE-1"}') is False

    msgs = _make_messages(err_count=2)
    assert sft.count_tool_response_errors(msgs) == 2


@pytest.mark.parametrize("first_response,second_response,think_loss", [
    ('{"ok": true}', '{"error": "negative amount"}', True),
    ('{"error": "missing bill"}', '{"error": "negative amount"}', False),
    ('{"ok": true}', "Unknown function 'BadTool'.", False),
])
def test_parallel_error_masks_call_group_independently_of_think(first_response, second_response, think_loss):
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "do it"},
        {
            "role": "assistant",
            "content": "",
            "reasoning_content": "Try two calls in parallel.",
            "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "LedgerBooks__get_bill", "arguments": '{"bill_id":"B1"}'}},
                {"id": "c2", "type": "function", "function": {"name": "LedgerBooks__post_credit", "arguments": '{"bill_id":"B1","amount":-5}'}},
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": first_response},
        {"role": "tool", "tool_call_id": "c2", "content": second_response},
        {"role": "assistant", "content": "Done.", "reasoning_content": "All set."},
    ]
    swift_msgs = sft.openai_to_swift_messages(msgs, think=True, mask_errored_tool_calls=True)
    tc_msgs = [m for m in swift_msgs if m["role"] == "tool_call"]
    assert len(tc_msgs) == 2
    assert tc_msgs[0]["loss"] is False
    assert tc_msgs[1]["loss"] is False
    assert swift_msgs[2]["content"] == "<think>\nTry two calls in parallel.\n</think>\n"
    assert swift_msgs[2]["loss"] is think_loss


def test_malformed_call_masks_turn():
    bad_msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "do it"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "BadTool", "arguments": "{}"}},
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "Unknown function 'BadTool'."},
        {"role": "assistant", "content": "Oops."},
    ]
    bad_swift = sft.openai_to_swift_messages(bad_msgs, think=True, mask_errored_tool_calls=True)
    bad_tcs = [m for m in bad_swift if m["role"] == "tool_call"]
    assert bad_tcs[0]["loss"] is False


def test_prior_phase_is_context_only():
    history = _make_messages(err_count=1, include_write=False)
    history[2]["content"] = "<think>old</think> fetching now"
    msgs = history + _make_messages(think=False, include_write=False)[1:]
    stats = Counter()
    swift = sft.openai_to_swift_messages(msgs, stats=stats)
    past = swift[:next(i for i, m in enumerate(swift) if i > 1 and m["role"] == "user")]
    assert [m["content"] for m in past if m["role"] == "assistant"] == [history[2]["content"], history[-1]["content"]]
    assert all(m["loss"] is False for m in past if m["role"] in ("assistant", "tool_call"))
    assert not stats and sft.count_tool_response_errors(msgs) == 0
    attempt = dict(task_id="t", success=True, reward=1, collateral_passed=True,
                   termination_reason="completed", messages=msgs)
    result = sft.build_sft_dataset([{"id": "t"}], [attempt], lambda _: SAMPLE_TOOLS, max_tool_errors=0)
    assert result["audit"]["dropped_missing_think"] == 1 and not result["swift_rows"]


@pytest.mark.parametrize("history", [False, True])
def test_leakage_before_stripping(history):
    msgs = _make_messages()
    msgs[2]["reasoning_content" if history else "content"] = "Check reference_reply."
    if history:
        msgs.extend(_make_messages()[1:])
    attempt = dict(task_id="t", success=True, reward=1, collateral_passed=True,
                   termination_reason="completed", messages=msgs)
    result = sft.build_sft_dataset([{"id": "t"}], [attempt], lambda _: SAMPLE_TOOLS)
    assert result["audit"]["leak_hits"] and result["audit"]["dropped_audit_failed"] == 1
    assert not result["openai_rows"] and not result["swift_rows"]


@pytest.mark.parametrize("narration", ["", " Fetching. "])
def test_inline_reasoning_masked_independently_of_call_loss(narration):
    msgs = _make_messages(think=False, include_write=False)
    msgs[2]["content"] = f"<think>inspect</think>{narration}<think>retry</think>"
    msgs[3]["content"] = '{"ok":false}'
    stats = Counter()
    swift = sft.openai_to_swift_messages(msgs, mask_errored_tool_calls=False, stats=stats)
    assert swift[2] == dict(role="assistant", content="<think>inspect</think>\n<think>retry</think>\n", loss=False)
    assert swift[3]["role"] == "tool_call" and swift[3]["loss"] is True
    assert stats["masked_all_error_turn_thinks"] == 1 and stats["stripped_tool_turn_texts"] == bool(narration)
    keep_stats = Counter()
    kept_swift = sft.openai_to_swift_messages(
        msgs, mask_errored_tool_calls=False, strip_tool_turn_text=False, stats=keep_stats,
    )
    assert kept_swift[2] == dict(role="assistant", content=msgs[2]["content"], loss=False)
    assert keep_stats["masked_all_error_turn_thinks"] == 1 and keep_stats["stripped_tool_turn_texts"] == 0


def test_tool_turn_hygiene_and_supervised_think_limit():
    msgs = _make_messages(think=False, include_write=False)
    msgs[2].update(reasoning_content="too long", content="Fetching now.")
    msgs[3]["content"] = '{"error":"failed"}'
    attempt = dict(task_id="t", success=True, reward=1, collateral_passed=True,
                   termination_reason="completed", messages=msgs)
    original = json.dumps(attempt)

    def build(**options):
        return sft.build_sft_dataset([{"id": "t"}], [attempt, attempt], lambda _: SAMPLE_TOOLS, **options)

    result = build(max_single_think_chars=1)
    swift = result["swift_rows"][0]["messages"]
    assert [m["role"] for m in swift[2:]] == ["assistant", "tool_call", "tool_response", "assistant"]
    assert swift[2] == dict(role="assistant", content="<think>\ntoo long\n</think>\n", loss=False)
    assert swift[-1] == dict(role="assistant", content=msgs[-1]["content"], loss=True)
    assert result["audit"]["masked_all_error_turn_thinks"] == result["audit"]["stripped_tool_turn_texts"] == 1
    assert result["openai_rows"][0]["messages"] == msgs and json.dumps(attempt) == original

    kept = build(strip_tool_turn_text=False)["swift_rows"][0]["messages"]
    assert kept[3] == dict(role="assistant", content="Fetching now.", loss=False)
    dropped = build(mask_all_error_turn_think=False, max_single_think_chars=7)
    assert not dropped["swift_rows"] and dropped["audit"]["dropped_long_think"] == 2
    assert dropped["audit"]["stripped_tool_turn_texts"] == 0
    assert build(mask_all_error_turn_think=False, max_single_think_chars=8)["swift_rows"]


def test_build_sft_dataset_cleanliness_dedup_length_and_taxonomy():
    slime_rows = [
        {
            "id": "task_01",
            "metadata": {"ecosystem": "AccountsOffice", "family_variant": "variant_readonly_synthesis_audit"},
        },
        {
            "id": "task_02",
            "metadata": {"ecosystem": "RequisitionDesk", "family_variant": "variant_baseline_execute"},
        },
    ]

    # Task 1: rep0 clean (1 err), rep1 noisy (5 errs -> dropped), rep2 exact duplicate of rep0 -> dropped, rep3 clean (0 errs, ranked #1!)
    m_clean0 = _make_messages(err_count=0, include_write=True)
    m_clean1 = _make_messages(err_count=1, include_write=True)
    m_noisy = _make_messages(err_count=5, include_write=True)
    m_readonly = _make_messages(err_count=0, include_write=False)

    attempts = [
        {
            "row_idx": 1, "task_id": "task_01", "ecosystem": "AccountsOffice", "difficulty": "hard",
            "replicate": 0, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "completed",
            "turns": 3, "tool_calls": 3, "reasoning_chars": 500,
            "messages": m_clean1,
        },
        {
            "row_idx": 1, "task_id": "task_01", "ecosystem": "AccountsOffice", "difficulty": "hard",
            "replicate": 1, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "completed",
            "turns": 8, "tool_calls": 7, "reasoning_chars": 900,
            "messages": m_noisy,
        },
        {
            "row_idx": 1, "task_id": "task_01", "ecosystem": "AccountsOffice", "difficulty": "hard",
            "replicate": 2, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "completed",
            "turns": 3, "tool_calls": 3, "reasoning_chars": 600,
            "messages": m_clean1,  # duplicate tool-call sequence of rep 0
        },
        {
            "row_idx": 1, "task_id": "task_01", "ecosystem": "AccountsOffice", "difficulty": "hard",
            "replicate": 3, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "completed",
            "turns": 2, "tool_calls": 2, "reasoning_chars": 200,
            "messages": m_clean0,
        },
        # Task 2: exceeds max_length=1000, fits in extended_max_length=2000
        {
            "row_idx": 2, "task_id": "task_02", "ecosystem": "RequisitionDesk", "difficulty": "hard",
            "replicate": 0, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "completed",
            "turns": 2, "tool_calls": 1, "reasoning_chars": 100,
            "messages": m_readonly,
        },
    ]

    # Deterministic mock token counter: task_02's readonly message gets 1500 tokens (>1000, <=2000)
    def mock_counter(swift_msgs, tools, tools_str):
        if any("post_credit" in m["content"] for m in swift_msgs):
            return 400
        return 1500

    res = sft.build_sft_dataset(
        slime_rows,
        attempts,
        lambda _row: SAMPLE_TOOLS,
        max_per_task=2,
        max_tool_errors=2,
        max_length=1000,
        extended_max_length=2000,
        token_counter=mock_counter,
        tokenizer_mode="mock_exact",
    )
    audit = res["audit"]
    assert audit["passed_attempts"] == 5
    assert audit["dropped_tool_errors"] == 1
    assert audit["dropped_dedup"] == 1
    assert audit["dropped_over_max_length"] == 1
    assert audit["extended_bucket_rows"] == 1
    assert audit["selected_sft_rows"] == 2
    assert audit["format_errors"] == []
    assert audit["schema_errors"] == []
    assert audit["leak_hits"] == []
    assert audit["masked_tool_calls"] == 1  # the single errored call in rep 0

    # Cleanest trajectory (rep 3, 0 errors) is ranked before rep 0 (1 error)
    assert [r["metadata"]["rep"] for r in res["swift_rows"]] == [3, 0]
    # Real write-action taxonomy catches that variant_readonly_synthesis_audit actually executed writes!
    assert res["swift_rows"][0]["metadata"]["behavior_bucket"] == "guarded_write_1_to_3"
    assert res["swift_rows"][0]["metadata"]["actual_write_calls"] == 1
    assert res["swift_extended_rows"][0]["metadata"]["behavior_bucket"] == "read_only"


def test_leak_detection_and_missing_think_filter():
    slime_rows = [{"id": "t1", "metadata": {"ecosystem": "Eco"}}]
    attempts = [
        {
            "row_idx": 1, "task_id": "t1", "ecosystem": "Eco", "difficulty": "hard",
            "replicate": 0, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "completed", "turns": 2, "tool_calls": 2,
            "messages": _make_messages(think=False),
        },
        {
            "row_idx": 1, "task_id": "t1", "ecosystem": "Eco", "difficulty": "hard",
            "replicate": 1, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "completed", "turns": 2, "tool_calls": 2,
            "messages": _make_messages(think=True, leak_text=" See reward.py grade_fcn."),
        },
    ]
    res = sft.build_sft_dataset(slime_rows, attempts, lambda _row: SAMPLE_TOOLS, require_think=True)
    assert res["audit"]["dropped_missing_think"] == 1
    assert len(res["audit"]["leak_hits"]) == 1
    # Hard blocking gate: leaking row must NOT be emitted!
    assert res["audit"]["dropped_audit_failed"] == 1
    assert res["swift_rows"] == []
    assert res["openai_rows"] == []


def test_blocking_gates_for_non_completed_extended_audit_and_length_margin():
    slime_rows = [{"id": "t1", "metadata": {"ecosystem": "Eco"}}]
    # 1. Non-completed (length truncated) passing attempt is dropped
    attempts = [
        {
            "row_idx": 1, "task_id": "t1", "ecosystem": "Eco", "difficulty": "hard",
            "replicate": 0, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "length",
            "turns": 2, "tool_calls": 2, "messages": _make_messages(think=True),
        },
        # 2. Extended-bucket row with a leak must ALSO be audited and blocked!
        {
            "row_idx": 1, "task_id": "t1", "ecosystem": "Eco", "difficulty": "hard",
            "replicate": 1, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "completed",
            "turns": 2, "tool_calls": 2, "messages": _make_messages(think=True, leak_text=" grade_fcn"),
        },
        # 3. Clean boundary row at 64,800 tokens under piecewise estimator (margin=2048 -> effective_max=63488)
        #    must be routed out of primary 65536 bucket into extended bucket instead of risking truncation!
        {
            "row_idx": 1, "task_id": "t1", "ecosystem": "Eco", "difficulty": "hard",
            "replicate": 2, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "completed",
            "turns": 2, "tool_calls": 2, "messages": _make_messages(think=True, include_write=False),
        },
    ]

    def mock_piecewise(swift_msgs, tools, tools_str):
        if any("grade_fcn" in m["content"] for m in swift_msgs):
            return 75000
        return 64800

    res = sft.build_sft_dataset(
        slime_rows,
        attempts,
        lambda _row: SAMPLE_TOOLS,
        max_length=65536,
        extended_max_length=98304,
        token_counter=mock_piecewise,
        tokenizer_mode="hf_piecewise_est:Qwen3.5-4B",
    )
    audit = res["audit"]
    assert audit["length_margin"] == 2048
    assert audit["effective_max_length"] == 63488
    assert audit["dropped_non_completed"] == 1
    assert audit["dropped_audit_failed"] == 1
    assert audit["selected_sft_rows"] == 0
    assert audit["extended_bucket_rows"] == 1
    assert len(res["swift_extended_rows"]) == 1
    assert res["swift_extended_rows"][0]["metadata"]["rep"] == 2


def test_load_completed_keys_checkpoint_resume(tmp_path: Path):
    p = tmp_path / "attempts.jsonl"
    rows = [
        {"task_id": "t1", "replicate": 0, "success": True, "reward": 1.0, "collateral_passed": True, "error": "", "termination_reason": "completed"},
        {"task_id": "t1", "replicate": 1, "success": False, "reward": 0.0, "collateral_passed": True, "error": "timeout", "termination_reason": "api_error"},
        {"task_id": "t1", "replicate": 2, "success": True, "reward": 1.0, "collateral_passed": True, "error": "", "termination_reason": "length"},
    ]
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    done, passes = sft.load_completed_keys(p, retry_api_errors=False)
    assert done == {("t1", 0), ("t1", 1), ("t1", 2)}
    # Only the completed success counts toward early-stop quota, never a length-truncated one
    assert passes["t1"] == 1

    done_retry, passes_retry = sft.load_completed_keys(p, retry_api_errors=True)
    assert done_retry == {("t1", 0), ("t1", 2)}
    assert passes_retry["t1"] == 1


def test_clean_duplicate_survives_when_earlier_replicate_fails_audit():
    slime_rows = [{"id": "t1", "metadata": {"ecosystem": "Eco"}}]
    attempts = [
        {
            "row_idx": 1, "task_id": "t1", "ecosystem": "Eco", "difficulty": "hard",
            "replicate": 0, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "completed",
            "turns": 2, "tool_calls": 2, "reasoning_chars": 100,
            "messages": _make_messages(think=True, leak_text=" reward.py"),
        },
        {
            "row_idx": 1, "task_id": "t1", "ecosystem": "Eco", "difficulty": "hard",
            "replicate": 1, "model": "ds", "reward": 1.0, "shaped_reward": 1.0, "success": True,
            "collateral_passed": True, "error": "", "termination_reason": "completed",
            "turns": 2, "tool_calls": 2, "reasoning_chars": 200,
            "messages": _make_messages(think=True, leak_text=""),
        },
    ]
    res = sft.build_sft_dataset(slime_rows, attempts, lambda _row: SAMPLE_TOOLS)
    assert res["audit"]["dropped_audit_failed"] == 1
    assert res["audit"]["dropped_dedup"] == 0
    assert res["audit"]["selected_sft_rows"] == 1
    assert res["swift_rows"][0]["metadata"]["rep"] == 1


def test_swift_template_counter_v4_api_train_mode_and_errors(monkeypatch):
    from types import ModuleType

    with pytest.raises(ValueError, match="requires --tokenizer-path"):
        sft.build_token_length_counter(None, use_swift_template=True)

    class MaxLengthError(Exception):
        pass

    state = {"mode": "infer", "max_length": 32768}

    class FakeTemplate:
        def __init__(self):
            self.max_length = 32768

        def set_mode(self, mode):
            state["mode"] = mode

        def encode(self, row):
            state["max_length"] = self.max_length
            if any("OVERSIZE" in m.get("content", "") for m in row["messages"]):
                raise MaxLengthError("too long")
            return {"input_ids": [1, 2, 3, 4, 5]}

    swift_pkg = ModuleType("swift")
    swift_model = ModuleType("swift.model")
    swift_template = ModuleType("swift.template")
    swift_model.get_model_processor = lambda path, load_model=False: (None, "FAKE_PROC")
    swift_template.get_template = lambda proc, agent_template="qwen3_5", max_length=None: FakeTemplate()
    monkeypatch.setitem(sys.modules, "swift", swift_pkg)
    monkeypatch.setitem(sys.modules, "swift.model", swift_model)
    monkeypatch.setitem(sys.modules, "swift.template", swift_template)

    counter, mode = sft.build_token_length_counter("/models/Qwen3.5-4B", use_swift_template=True, agent_template="qwen3_5")
    assert mode == "swift_template_exact:qwen3_5:Qwen3.5-4B"
    assert state["mode"] == "train"
    assert counter([{"role": "user", "content": "hi"}], [], "[]") == 5
    assert state["max_length"] is None
    assert counter([{"role": "user", "content": "OVERSIZE"}], [], "[]") == sys.maxsize


@pytest.mark.parametrize("policy", ["strip-optional", "drop-any-null", "keep"])
def test_builder_null_policy_before_counting(policy):
    msgs = _make_messages()
    args = '{"bill_id": null, "comment": null}'
    msgs[2]["tool_calls"][0]["function"]["arguments"] = args
    attempt = dict(task_id="t", success=True, reward=1, collateral_passed=True, termination_reason="completed",
                   messages=msgs)
    seen = []

    def count(messages, tools, raw):
        seen.append(json.loads(next(m["content"] for m in messages if m["role"] == "tool_call"))["arguments"])
        return 100

    tools = copy.deepcopy(SAMPLE_TOOLS)
    params = tools[0]["function"]["parameters"]
    params["properties"].update(bill_id={"type": ["null", "string"]}, comment={"type": "string"})
    result = sft.build_sft_dataset([{"id": "t"}], [attempt], lambda _: tools, null_policy=policy, token_counter=count)
    if policy == "drop-any-null":
        assert not seen and not result["swift_rows"] and result["audit"]["dropped_null_policy"] == 1
    else:
        assert seen == [json.loads(args) if policy == "keep" else {"bill_id": None}]
        assert result["audit"]["optional_nulls_stripped"] == int(policy != "keep")
        assert result["audit"]["required_null_calls"] == result["audit"]["required_null_rows"] == 1
        exported = result["openai_rows"][0]["messages"][2]["tool_calls"][0]["function"]["arguments"]
        assert json.loads(exported) == seen[0]
    assert msgs[2]["tool_calls"][0]["function"]["arguments"] == args


@pytest.mark.parametrize("prop", [
    {"nullable": True}, {"type": "null"}, {"type": ["string", "null"]},
    {"anyOf": [False, {"nullable": True}]}, {"oneOf": [{"anyOf": [{"type": "null"}]}]},
])
def test_strip_nullable_required_only_syncs_exports(prop):
    tools = copy.deepcopy(SAMPLE_TOOLS)
    tools[0]["function"]["parameters"]["properties"]["bill_id"] = prop
    schema = copy.deepcopy(tools)
    msgs = _make_messages()
    msgs[2]["tool_calls"][0]["function"]["arguments"] = '{"bill_id": null}'
    attempt = dict(task_id="t", success=True, reward=1, collateral_passed=True,
                   termination_reason="completed", messages=msgs)
    result = sft.build_sft_dataset([{"id": "t"}], [attempt], lambda _: tools, null_policy="strip-nullable")
    swift = result["swift_rows"][0]
    assert json.loads(next(m["content"] for m in swift["messages"] if m["role"] == "tool_call"))["arguments"] == {}
    assert json.loads(result["openai_rows"][0]["messages"][2]["tool_calls"][0]["function"]["arguments"]) == {}
    assert json.loads(swift["tools"]) == tools == schema
    assert result["audit"]["nullable_required_nulls_stripped"] == 1
    assert result["audit"]["required_null_calls"] == result["audit"]["required_null_rows"] == 0
    name = tools[0]["function"]["name"]
    assert "missing_required" in sft.validate_tool_args_against_schema(name, {}, {name: tools[0]})[0]


@pytest.mark.parametrize("final,error", [
    ("<think>unfinished", "unclosed"), ("<think>x</think>answer<think>", "unclosed"),
    ("<think>a</think>\n<think>b</think> ", "no visible answer"),
    ("<think>a</think>\nFinal answer", None), ("Final answer", None),
])
def test_builder_terminal_think_audit(final, error):
    attempt = dict(task_id="t", success=True, reward=1, collateral_passed=True,
                   termination_reason="completed", messages=_make_messages(final_reply=final))
    result = sft.build_sft_dataset([{"id": "t"}], [attempt], lambda _: SAMPLE_TOOLS)
    assert len(result["swift_rows"]) == int(error is None)
    if error:
        assert result["audit"]["dropped_audit_failed"] == 1
        assert error in result["audit"]["format_errors"][0]


def test_rank_prefers_no_meta_then_shorter_think_then_fewer_required_nulls():
    attempts = []
    for rep, (think, value) in enumerate([("grader", "meta"), ("x" * 12001, "ok"), ("short", None),
                                         ("short", "winner")]):
        msgs = _make_messages()
        msgs[2]["reasoning_content"] = think
        msgs[2]["tool_calls"][0]["function"]["arguments"] = json.dumps({"bill_id": value})
        attempts.append(dict(task_id="t", replicate=rep, success=True, reward=1, collateral_passed=True,
                             termination_reason="completed", messages=msgs))
    result = sft.build_sft_dataset([{"id": "t"}], attempts, lambda _: SAMPLE_TOOLS, max_per_task=4)
    assert [r["metadata"]["rep"] for r in result["swift_rows"]] == [3, 2, 1, 0]
    assert result["audit"]["max_single_think_gt12k_rows"] == result["audit"]["meta_gaming_rows"] == 1


def test_run_swift_sh_defaults_to_safe_delete_truncation():
    script = (REPO_ROOT / "scripts/ms-swift/run_sft.sh").read_text(encoding="utf-8")
    assert "TRUNCATION_STRATEGY:-delete" in script
    assert "truncation_strategy=right" not in script


def test_maybe_configure_toolagent_root_autodiscovers_bundled_envs(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("TOOLAGENT_ROOT", raising=False)
    (tmp_path / "envs").mkdir()
    slime = tmp_path / "train.jsonl"
    slime.write_text("", encoding="utf-8")
    sft._maybe_configure_toolagent_root(slime)
    assert Path(sft.os.environ["TOOLAGENT_ROOT"]) == tmp_path.resolve()


def test_split_rows_by_group_prevents_family_and_ecosystem_leakage():
    rows = []
    for fam_idx in range(5):
        eco = f"Eco{fam_idx // 2}"
        for var in ("variant_baseline_execute", "variant_partial_write_scope", "variant_threshold_branch_flip"):
            rows.append({
                "id": f"fam{fam_idx}_{var}",
                "metadata": {
                    "ecosystem": eco,
                    "source_folder": f"/tmp/prod/{eco}_s300{fam_idx}_hard_family3/run0/{var}",
                },
            })

    tr_f, va_f, stats_f = sft.split_rows_by_group(rows, val_ratio=0.2, group_by="family", seed=42)
    assert stats_f["overlap_groups"] == 0
    assert len(tr_f) + len(va_f) == len(rows)
    assert len(va_f) == 3  # exactly 1 complete 3-variant family

    tr_e, va_e, stats_e = sft.split_rows_by_group(rows, val_ratio=0.3, group_by="ecosystem", seed=42)
    assert stats_e["overlap_groups"] == 0
    assert len(tr_e) + len(va_e) == len(rows)
    train_ecos = {r["metadata"]["ecosystem"] for r in tr_e}
    val_ecos = {r["metadata"]["ecosystem"] for r in va_e}
    assert train_ecos.isdisjoint(val_ecos)


def test_audit_hard_pool_and_reward_density():
    from scripts.analysis import audit_hard_pool as ahp

    pool_rows = [
        {
            "ecosystem": "EcoA", "kind": "hard_family3", "variant": "variant_baseline_execute",
            "variant_dir": "/tmp/EcoA_s1/run/variant_baseline_execute",
            "tool_calls": 20, "distinct_tools": 10, "subgoals": 4, "constraints": 2,
            "query": "Please reconcile all July purchase orders for Northwind and post approved credit notes today.",
        },
        {
            "ecosystem": "EcoA", "kind": "hard_family3", "variant": "variant_partial_write_scope",
            "variant_dir": "/tmp/EcoA_s1/run/variant_partial_write_scope",
            "tool_calls": 18, "distinct_tools": 9, "subgoals": 3, "constraints": 2,
            "query": "Only settle the approved July purchase orders for Northwind while holding disputed drafts.",
        },
        {
            "ecosystem": "EcoB", "kind": "hard", "task_dir": "/tmp/EcoB_s1/run",
            "tool_calls": 24, "distinct_tools": 12, "subgoals": 5, "constraints": 1,
            "query": "Review the August safety inspection batch and archive superseded records cleanly.",
        },
    ]
    report = ahp.audit_pool_rows(pool_rows, verified_ecosystems={"EcoA", "EcoB", "EcoC"})
    assert report["total_tasks"] == 3
    assert report["missing_ecosystems"] == ["EcoC"]
    assert report["single_task_ecosystems"] == ["EcoB"]
    assert report["contrastive_family_completeness"] == {"2_of_3": 1}
    assert report["cross_family_near_duplicates_count"] == 0

    attempts = [
        {"task_id": "t1", "reward": 0.0, "shaped_reward": 0.0, "success": False, "collateral_passed": True},
        {"task_id": "t1", "reward": 0.0, "shaped_reward": 0.5, "success": False, "collateral_passed": True},
        {"task_id": "t2", "reward": 0.0, "shaped_reward": 0.0, "success": False, "collateral_passed": False},
        {"task_id": "t2", "reward": 1.0, "shaped_reward": 1.0, "success": True, "collateral_passed": True},
    ]
    dens = ahp.audit_attempts_reward_density(attempts)
    assert dens["multi_rollout_groups"] == 2
    assert dens["coarse_active_groups"] == 1
    assert dens["shaped_active_groups"] == 2
    assert dens["shaped_variance_gain_groups"] == 1
    assert dens["collateral_failures"] == 1


def test_mask_long_thinks_preserves_actions_and_final_reply():
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "past"},
        {"role": "assistant", "content": "<think>\n" + ("p" * 9000) + "\n</think>\n", "loss": False},
        {"role": "user", "content": "current"},
        {"role": "assistant", "content": "<think>\n" + ("a" * 8001) + "\n</think>\n", "loss": True},
        {"role": "tool_call", "content": '{"name":"get_bill","arguments":{"bill_id":"b1"}}', "loss": True},
        {"role": "tool_response", "content": '{"ok": true}'},
        {"role": "assistant", "content": "<think>\n" + ("b" * 7999) + "\n</think>\n", "loss": True},
        {"role": "assistant", "content": "short reply", "loss": True},
        {"role": "assistant", "content": "<think>\n" + ("c" * 9000) + "\n</think>\nvisible answer", "loss": True},
    ]
    assert sft.mask_long_thinks(msgs, 0) == 0
    assert msgs[4]["loss"] is True

    masked = sft.mask_long_thinks(msgs, 8000)
    assert masked == 1
    assert msgs[2]["loss"] is False  # past phase untouched
    assert msgs[4]["loss"] is False  # >8000 standalone think masked
    assert msgs[5]["loss"] is True   # following tool_call kept
    assert msgs[7]["loss"] is True   # <=8000 think kept
    assert msgs[8]["loss"] is True   # final reply kept
    assert msgs[9]["loss"] is True   # mixed think+visible NOT masked
    assert sft.mask_long_thinks(msgs, 8000) == 0  # idempotent


def test_build_sft_dataset_mask_long_think_chars():
    msgs = _make_messages()
    msgs[2]["reasoning_content"] = "x" * 8500
    attempt = dict(task_id="t", replicate=0, success=True, reward=1, collateral_passed=True,
                   termination_reason="completed", messages=msgs)
    res = sft.build_sft_dataset([{"id": "t"}], [attempt], lambda _: SAMPLE_TOOLS, mask_long_think_chars=8000)
    assert res["audit"]["masked_long_thinks"] == 1
    assert len(res["swift_rows"]) == 1
    row_msgs = res["swift_rows"][0]["messages"]
    think_msg = next(m for m in row_msgs if m["role"] == "assistant" and "<think>" in m["content"])
    tc_msg = next(m for m in row_msgs if m["role"] == "tool_call")
    assert think_msg["loss"] is False
    assert tc_msg["loss"] is True




import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.sft import clean_shared_sft as clean


def call(args, **extra):
    return dict(role="tool_call", content=json.dumps(dict(name="tool", arguments=args)), **extra)


def row(args=None, *, think="inspect", **md):
    return dict(tools=json.dumps([{"function": {"name": "tool", "parameters": {
        "type": "object", "required": ["r"], "properties": {"r": {"type": ["string", "null"]}},
    }}}]), metadata=md, messages=[
        dict(role="system", content="provide complete, valid parameters"),
        dict(role="user", content="hi"),
        dict(role="assistant", content=f"<think>{think}</think>"),
        call({"r": "x"} if args is None else args),
        dict(role="tool_response", content='{"ok": true}'),
        dict(role="assistant", content="done"),
    ])


def run(tmp, rows, *flags):
    path = tmp / "input.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    opts = clean.parser().parse_args(["--input", str(path), "--out-dir", str(tmp), *flags])
    stats = clean.clean(opts)
    assert stats == json.loads((tmp / "clean_stats.json").read_text())
    return [json.loads(s) for s in (tmp / "train_clean.jsonl").read_text().splitlines()], stats


@pytest.mark.parametrize("policy", ["strip-optional", "drop-any-null", "keep"])
def test_null_policies(tmp_path, policy):
    args = {"r": None, "o": None, "nested": [{"a": None}], "string": "None"}
    rows, stats = run(tmp_path, [row(args), row({"r": "x", "o": None})], "--null-policy", policy)
    strict = policy == "drop-any-null"
    assert len(rows) == (1 if strict else 2)
    assert stats["required_null_rows_remaining"] == stats["required_null_calls_remaining"] == int(not strict)
    assert stats["before"]["required_nulls"] == stats["before"]["nested_null_tcs"] == 1
    assert stats["before"]["literal_None_str_tcs"] == 1
    assert stats["optional_nulls_stripped"] == (0 if policy == "keep" else len(rows))
    for kept in rows:
        parsed = json.loads(kept["messages"][3]["content"])["arguments"]
        assert "r" in parsed and ("o" in parsed) == (policy == "keep")
        if parsed["r"] is None:
            assert parsed["nested"] == args["nested"] and parsed["string"] == "None"


def test_strip_nullable_mixed_required_and_before_after_metrics(tmp_path):
    args = {"r": None, "strict": None, "o": None, "nested": [None]}
    source = row()
    tools = json.loads(source["tools"])
    params = tools[0]["function"]["parameters"]
    params["required"].append("strict")
    params["properties"]["strict"] = {"oneOf": [{"type": "string"}, {"nullable": "true"}]}
    source["tools"] = json.dumps(tools)
    source["messages"][3] = call(json.dumps(args))
    missing = {**source, "messages": [*source["messages"]]}
    missing["messages"][3] = call({})
    kept, stats = run(tmp_path, [source, row({"r": None}), missing], "--null-policy", "strip-nullable")
    assert stats["dropped"] == {"audit_failed": 1}
    assert stats["before"]["required_nulls"] == stats["before"]["supervised_required_nulls"] == 3
    assert stats["before"]["required_null_calls"] == stats["before"]["required_null_rows"] == 2
    assert stats["after"]["required_nulls"] == stats["after"]["supervised_required_nulls"] == 3
    assert stats["required_null_calls_remaining"] == stats["required_null_rows_remaining"] == 2
    assert stats["nullable_required_nulls_stripped"] == 0 and stats["optional_nulls_stripped"] == 1
    mixed = next(r for r in kept if r["tools"] == source["tools"])
    assert json.loads(mixed["messages"][3]["content"])["arguments"] == {"r": None, "strict": None, "nested": [None]}


def test_strip_all_nullable_counts_only_remaining_required_nulls(tmp_path):
    source = row({"r": None, "o": None, "strict": None, "nested": [None]})
    tools = json.loads(source["tools"])
    params = tools[0]["function"]["parameters"]
    params["required"].append("strict")
    params["properties"]["strict"] = {"nullable": "true"}
    source["tools"] = json.dumps(tools)
    missing = {**row({}), "tools": source["tools"]}
    kept, stats = run(tmp_path, [source, row({"r": None}), missing], "--null-policy", "strip-all-nullable")
    assert stats["dropped"] == {"audit_failed": 1}
    assert stats["nullable_required_nulls_stripped"] == 2 and stats["optional_nulls_stripped"] == 1
    assert stats["before"]["required_nulls"] == stats["before"]["supervised_required_nulls"] == 3
    assert stats["before"]["required_null_calls"] == stats["before"]["required_null_rows"] == 2
    assert stats["after"]["required_nulls"] == stats["after"]["supervised_required_nulls"] == 1
    assert stats["after"]["required_null_calls"] == stats["after"]["required_null_rows"] == 1
    by_tools = {r["tools"]: json.loads(r["messages"][3]["content"])["arguments"] for r in kept}
    assert by_tools == {source["tools"]: {"strict": None, "nested": [None]}, row()["tools"]: {}}


def test_legacy_flag_rejects_previously_stripped_targets_and_masked_final(tmp_path):
    masked = row()
    masked["messages"][-1]["loss"] = False
    dup = row()
    dup["messages"][3]["content"] = '{"name":"tool","arguments":{"r":"x","r":"y"}}'
    kept, stats = run(tmp_path, [row({}), masked, dup], "--null-policy", "strip-nullable")
    assert not kept and stats["dropped"] == {"audit_failed": 3}


def test_cleaner_terminal_think_audit(tmp_path):
    finals = ["<think>x</think><think>unfinished", "<think>x</think> ", "<think>x</think>\ndone", "done"]
    rows = [row() for _ in finals]
    for r, final in zip(rows, finals):
        r["messages"][-1]["content"] = final
    kept, stats = run(tmp_path, rows)
    assert stats["dropped"] == {"audit_failed": 2}
    assert {r["messages"][-1]["content"] for r in kept} == set(finals[2:])


@pytest.mark.parametrize("first,second,duplicate", [
    ("AB", "BC", False), ("AB", "BBC", False), ("AB", "BA", False),
    ("AB", "AB", True), ("A", "A", True), ("A", "BB", True),
])
def test_adjacent_duplicates_compare_complete_batches(first, second, duplicate):
    def batch(names):
        return ([dict(role="assistant", content="<think>inspect</think>")]
                + [call({"r": name}) for name in names]
                + [dict(role="tool_response", content="{}") for _ in names])

    a, b = batch(first), batch(second)
    stats = clean.sft.mask_call_batches(a + b)
    assert stats["adjacent_duplicate_pairs"] == int(duplicate)
    assert all((m.get("loss") is False) == duplicate for m in b[:1 + len(second)])
    assert all("loss" not in m for m in a)
    b = batch(first)
    b[-1]["content"] = '{"changed":true}'
    assert clean.sft.mask_call_batches(a + b)["adjacent_duplicate_pairs"] == 0


@pytest.mark.parametrize("mask", [{"loss": False}, {"loss_scale": 0}])
@pytest.mark.parametrize("bad", ["tool_call", "tool_response"])
def test_raw_identity_fallback_only_for_previously_masked_calls(mask, bad):
    msgs = row()["messages"]
    next(m for m in msgs if m["role"] == bad)["content"] = "{broken"
    with pytest.raises(ValueError):
        clean.sft.mask_call_batches(msgs)
    msgs[3].update(mask)
    clean.sft.mask_call_batches(msgs)
    assert msgs[2]["loss"] is msgs[3]["loss"] is False


def test_mask_pairing_and_history(tmp_path):
    r = row()
    msgs = r["messages"]
    msgs[2:2] = [call({"r": "history"}, loss=False), dict(role="tool_response", content='{"error":"old"}'),
                 dict(role="user", content="current")]
    msgs[6]["loss"] = False
    msgs[7:7] = [call({"r": "sibling"}, loss=False), dict(role="tool_response", content='{"error":"bad"}')]
    msgs[-1]["content"] = "<think>check result</think>done"
    kept, stats = run(tmp_path, [r], "--error-policy", "mask")
    assert stats["error_calls_before"] == stats["error_calls_after"] == 1
    assert stats["after"]["supervised_error_calls"] == 0
    assert [m["loss"] for m in kept[0]["messages"] if m["role"] == "tool_call"] == [False, False, False]
    assert kept[0]["messages"][5]["loss"] is False
    assert kept[0]["messages"][-1] == msgs[-1]
    assert not run(tmp_path, [r])[0]
    assert run(tmp_path, [r], "--max-tool-errors", "1")[0]
    msgs[7], msgs[-1] = msgs[-1], msgs[7]
    assert not run(tmp_path, [r], "--error-policy", "mask")[0]


def test_default_drop_policy_does_not_supervise_earlier_phases(tmp_path):
    r = row()
    previous = row({"r": None})["messages"]
    previous[2]["loss_scale"] = 0.5
    r["messages"] = previous + r["messages"][1:]
    kept, stats = run(tmp_path, [r])
    history = kept[0]["messages"][:len(previous)]
    assert all(m["loss"] is False for m in history if m["role"] in ("assistant", "tool_call"))
    assert history[2]["loss_scale"] == 0
    assert stats["after"]["supervised_required_nulls"] == 0


def test_tool_turn_hygiene_at_phase_and_turn_boundaries(tmp_path):
    r = row()
    history = r["messages"] + [dict(role="user", content="next")]
    history[2].update(content="<think>past</think> old narration")
    history[3]["loss"] = False
    failed = dict(role="tool_response", content='{"error":"bad"}')
    inline = dict(role="assistant", content="grader <think>one</think> then <think>two</think>.")
    narration = dict(role="assistant", content="Running now.")
    partial = dict(role="assistant", content="<think>parallel</think>", loss=True)
    final = dict(role="assistant", content="<think>finished</think> Done.")
    r["messages"] = history + [inline, narration, call({"r": "a"}), failed,
                               partial, call({"r": "b"}), call({"r": "c"}), failed,
                               dict(role="tool_response", content="{}"), final]
    kept, stats = run(tmp_path, [r], "--error-policy", "mask", "--drop-meta-gaming", "--batch-mask", "legacy")
    messages = kept[0]["messages"]
    assert messages[:len(history)] == history
    current = messages[len(history):]
    assert current[0] == dict(role="assistant", content="<think>one</think>\n<think>two</think>\n", loss=False)
    assert current[1]["role"] == "tool_call" and current[1]["loss"] is False
    assert current[3] == partial and [m["loss"] for m in current[4:6]] == [False, False]
    assert current[-1] == final
    assert stats["masked_all_error_turn_thinks"] == 1 and stats["stripped_tool_turn_texts"] == 2
    assert stats["before"]["meta_gaming_rows"] == 1 and stats["after"]["meta_gaming_rows"] == 0

    kept, stats = run(tmp_path, [r], "--error-policy", "mask", "--keep-tool-turn-text", "--no-mask-all-error-turn-think")
    assert kept[0]["messages"][len(history):][:2] == [inline, narration]
    assert stats["masked_all_error_turn_thinks"] == stats["stripped_tool_turn_texts"] == 0


def test_drop_policy_never_supervises_tolerated_failure_except_explicit_legacy(tmp_path):
    r = row()
    msgs = r["messages"]
    msgs[4]["content"] = '{"ok":false}'
    msgs.insert(3, dict(role="assistant", content="Checking now."))
    msgs[-1]["content"] = "<think>review</think> Done."
    flags = ("--error-policy", "drop", "--max-tool-errors", "1", "--keep-tool-turn-text")
    kept, stats = run(tmp_path, [r], *flags)
    assert all(m["loss"] is False for m in kept[0]["messages"][2:5])
    assert stats["after"]["supervised_error_calls"] == 0
    kept, stats = run(tmp_path, [r], *flags, "--batch-mask", "legacy")
    result = kept[0]["messages"]
    assert result[2:4] == [dict(msg, loss=False) for msg in msgs[2:4]]
    assert result[4:] == msgs[4:]
    assert stats["masked_all_error_turn_thinks"] == 1 and stats["stripped_tool_turn_texts"] == 0


def test_cleaner_rejects_prestrip_leak_and_respects_legacy_success_think(tmp_path):
    leaked = row()
    leaked["messages"].insert(3, dict(role="assistant", content="See reference_reply before calling."))
    masked_ok = row()
    masked_ok["messages"][3]["loss"] = False
    kept, stats = run(tmp_path, [leaked, masked_ok], "--batch-mask", "legacy")
    assert len(kept) == 1 and stats["dropped"] == {"audit_failed": 1}
    assert kept[0]["messages"][2].get("loss") is not False and stats["masked_all_error_turn_thinks"] == 0
    kept, stats = run(tmp_path, [leaked, masked_ok], "--allow-no-think")
    assert len(kept) == 1 and stats["dropped"] == {"audit_failed": 1}
    assert kept[0]["messages"][2]["loss"] is False


def test_hygiene_and_flags(tmp_path):
    ref = row(trajectory_source="reference")
    no = row()
    no["messages"][2]["loss"] = False
    leak = row(think="grade_fcn")
    invalid = row({"extra": 1})
    meta = row(think="task designer")
    long = row(think="x" * 12001)
    data = [ref, no, leak, invalid, meta, long]
    kept, stats = run(tmp_path, data, "--max-single-think-chars", "12000", "--drop-meta-gaming")
    assert not kept and stats["dropped"] == dict(reference=1, missing_think=1, audit_failed=2,
                                                  long_think=1, meta_gaming=1)
    kept, stats = run(tmp_path, data, "--keep-reference", "--allow-no-think", "--keep-schema-errors",
                      "--normalize-system-prompt")
    assert len(kept) == 6 and stats["max_think_gt12k_rows"] == stats["meta_gaming_rows"] == 1
    assert all("omit unused optional arguments" in r["messages"][0]["content"] for r in kept)


def test_deterministic_caps_splits_and_missing_identity(tmp_path):
    data = [row({"r": value}, think=think, lifecycle_id="L", phase=phase, reward_split={"student_reward": rew})
            for value, think, phase, rew in [
                (None, "longer", 0, 1), ("v", "grader", 0, 1), ("v", "ok", 0, 0.1),
                ("v", "y", 1, 0.9), ("v", "long", 2, 0.9)]]
    data += [row(reward_split={"student_reward": v}) for v in (0.2, 0.8)]
    kept, stats = run(tmp_path, data)
    assert len(kept) == 4 and stats["before"]["unique_phases"] == 3
    assert stats["after"]["unique_phases"] == 2 and stats["after"]["unique_lifecycles"] == 1
    for phase, bucket in enumerate(("hard", "easy")):
        assert json.loads((tmp_path / f"train_clean_{bucket}.jsonl").read_text())["metadata"]["phase"] == phase
    assert run(tmp_path, list(reversed(data)))[0] == kept
    assert len(run(tmp_path, data, "--max-per-phase", "3", "--max-phases-per-lifecycle", "3")[0]) == 7


def test_margin_and_counter_see_clean_data(tmp_path, monkeypatch):
    def counter(messages, tools, raw):
        assert "optional" not in json.loads(messages[3]["content"])["arguments"]
        return 64000
    monkeypatch.setattr(clean.sft, "build_token_length_counter", lambda *a, **kw: (counter, "hf_piecewise_est:test"))
    r = row({"r": "ok", "optional": None})
    kept, stats = run(tmp_path, [r], "--null-policy", "strip-optional")
    assert not kept and stats["length_margin"] == 2048
    assert run(tmp_path, [r], "--length-margin", "0", "--null-policy", "strip-optional")[0]


def test_unknown_or_uninspectable_never_bypasses_strict_policy(tmp_path):
    unknown = row({"r": None})
    unknown["tools"] = []
    unknown["messages"][3]["loss"] = False
    unknown["messages"][-1]["content"] = "<think>report result</think> Done."
    invalid = row()
    invalid["messages"][3]["content"] = "{"
    kept, stats = run(tmp_path, [unknown, invalid], "--keep-schema-errors", "--null-policy", "drop-any-null")
    assert not kept and stats["dropped"]["null_policy"] == 2
    kept, _ = run(tmp_path, [unknown])
    assert json.loads(kept[0]["messages"][3]["content"])["arguments"] == {"r": None}


def test_strict_checks_masked_history_and_encoded_arguments(tmp_path):
    r = row()
    r["messages"][2:2] = [
        call('{"r":null,"o":null}', loss=False), dict(role="tool_response", content="{}"),
        dict(role="user", content="Next task"),
    ]
    kept, stats = run(tmp_path, [r], "--null-policy", "strip-optional")
    assert stats["before"].get("supervised_required_nulls", 0) == 0
    assert json.loads(kept[0]["messages"][2]["content"])["arguments"] == {"r": None}
    assert not run(tmp_path, [r], "--null-policy", "drop-any-null")[0]


def test_meta_and_think_are_supervision_scoped(tmp_path):
    r = row()
    r["messages"].insert(2, dict(role="assistant", content="<think>grader" + "x" * 12000 + "</think>", loss=False))
    kept, stats = run(tmp_path, [r], "--drop-meta-gaming", "--max-single-think-chars", "7")
    assert len(kept) == 1
    assert stats["meta_gaming_rows"] == stats["max_think_gt12k_rows"] == 0
    assert kept[0]["messages"][0]["content"] == r["messages"][0]["content"]

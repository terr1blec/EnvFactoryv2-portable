import json
from pathlib import Path

import pytest

from scripts.eval.launch_qwen_sglang import decode_argument, install_decode_audit
from scripts.eval.resolve_swift_checkpoint import resolve_checkpoint
from scripts.analysis.audit_ab_transfer import (
    audit, budget_receipt, budget_summary, comparable, join_decode_counts, paired_budget, paired_delta, paired_reasoning,
    budget_frontier, reasoning_receipt, repetition_evidence, sheet_provenance,
)


def test_initial_world_separates_unmet_targets_from_guard_failures():
    from scripts.analysis.audit_ab_guards import diagnose, summarize, transitions

    # A negative-looking check may require a new message. An initially
    # satisfied assertion can have an entirely ordinary positive name.
    initial = [dict(type="message_not_containing", passed=False, excluded=False, params={"to": "a"}),
               dict(type="row_exists", passed=True, excluded=True, params={"id": 3}),
               dict(type="for_info", passed=False, excluded=True, params={"scored": False})]

    def observe(created, preserved):
        after = [dict(initial[0], passed=created), dict(initial[1], passed=preserved, excluded=preserved),
                 initial[2]]
        return diagnose(initial, dict(passed=created and preserved, assertion_results=after))

    missing, broken, both, ok = (observe(*pair) for pair in [(False, True), (True, False),
                                                           (False, False), (True, True)])
    unknown = diagnose(initial, None)
    summary = summarize([missing, broken, both, ok, unknown])
    assert summary["counts"]["ignored"] == summary["counts"]["official"] == 4
    assert summary["counts"]["changed_to_pass"] == summary["counts"]["timeout"] == 1
    assert summary["counts"]["tasks_breaking_guard"] == 2
    assert summary["by_type"]["row_exists"]["broken_sole"] == 1
    assert summary["by_type"]["message_not_containing"]["missed"] == 2
    assert "for_info" not in summary["by_type"]
    paired = transitions([ok, broken, both, unknown], [both, ok, broken, ok])
    assert paired["counts"]["unknown"] == paired["counts"]["cleared_guard_failure"] == 1
    assert paired["counts"]["new_guard_failure"] == 1
    assert paired["matrix"] == {"pass_to_both": 1, "broken_only_to_pass": 1, "both_to_broken_only": 1}


def test_initial_world_keeps_forced_inverse_and_rejects_contract_drift():
    from scripts.analysis.audit_ab_guards import diagnose

    start = dict(type="x", passed=True, excluded=False, params={"excluded": False})
    assert diagnose([start], dict(passed=True, assertion_results=[start]))["initial_pass"]
    lost = diagnose([start], dict(passed=False, assertion_results=[dict(start, passed=False)]))
    assert lost["initial_pass"] and lost["status"] == "broken_only" and not lost["targets"]
    free = dict(start, params={}, excluded=True)
    empty = diagnose([free], dict(passed=False, assertion_results=[free]))
    assert empty["status"] == "no_scored" and not empty["initial_pass"]
    with pytest.raises(ValueError, match="exclusion"):
        diagnose([free], dict(passed=True, assertion_results=[dict(free, excluded=False)]))
    with pytest.raises(ValueError, match="identity"):
        diagnose([start], dict(passed=True, assertion_results=[dict(start, params={"excluded": 0})]))
    with pytest.raises(ValueError):
        diagnose([start], dict(passed=True, assertion_results=[]))


def test_budget_frontier_keeps_all_tasks_and_censors_only_possible_missing_successes():
    def row(tokens, *flags):
        return {"observed_tokens": tokens}, set(flags)

    current = [row(8192, "passed"), row(8193, "passed"), row(10, "missing_usage"),
               row(3, "passed", "missing_usage"), row(9000, "timeout"), row(7)]
    control = [row(8200, "passed"), row(4, "passed"), row(9, "timeout"),
               row(1, "passed"), row(4), row(18)]
    result = budget_frontier(current, control)
    assert result["8192"] == dict(tasks=6, passed=1, unknown=1, control_passed=2, control_unknown=1,
                                  complete_pairs=4, wins=1, losses=1, net_pass_bounds=[-2, 0])
    assert result["16384"]["net_pass_bounds"] == [-2, 1]
    assert budget_frontier(current)["65536"] == dict(tasks=6, passed=2, unknown=2)
    with pytest.raises(ValueError):
        budget_frontier(current, control[:-1])


def test_error_streak_counts_rounds_not_parallel_calls_and_does_not_assume_success():
    from scripts.analysis.tool_turns import summarize

    events, messages = [], []
    error, ok = '{"error":"missing"}', '{"success":true}'
    for i, results in enumerate(([error] * 5, ["{}"], [error, ok], [error], [error], [error], [ok], [])):
        calls = [json.dumps({"id": str(j)}) for j in range(len(results))]
        messages.append(dict(role="assistant", tool_calls=calls))
        messages.extend(dict(role="tool", tool_call_id=str(j), content=value) for j, value in enumerate(results))
        events.append(dict(status_code=200, completion_tokens=10, tool_calls=len(results),
                           finish_reason="length" if i == 2 else "stop"))
    row = dict(messages=messages, passed=True, num_model_calls=len(events))
    stats = summarize(events, row)
    assert (stats["error_calls"], stats["success_calls"], stats["unknown_calls"]) == (9, 2, 1)
    assert stats["error_turns"] == 4 and stats["mixed_turns"] == stats["length_with_success"] == 1
    assert stats["errors3_suffix_tokens"] == stats["errors3_passed_suffix_tokens"] == 20
    assert stats["errors3_later_success"] == stats["errors3_passed"] == 1
    assert stats["mixed_suffix_tokens"] == 50
    assert summarize(events[:-1], row) == {"unaligned": 1}
    assert summarize(events, dict(row, messages=messages[:1] + messages[2:])) == {"unaligned": 1}
    assert summarize(events, None) == {"timeout": 1}
    clipped = dict(row, messages=messages[:-2], num_model_calls=7)
    stats = summarize(events[:-1], clipped)
    assert stats["open_final_tasks"] == stats["unanswered_calls"] == stats["aligned"] == 1
    assert stats["error_turns"] == 4 and not stats["errors3_later_success"]


@pytest.mark.parametrize("variant", ["type", "anyOf", "oneOf"])
@pytest.mark.parametrize("kind,raw,expected", [
    ("integer", "20", 20), ("integer", "0", 0), ("integer", "false", "false"),
    ("integer", "3.5", "3.5"), ("integer", "1_0", "1_0"),
    ("boolean", "false", False), ("boolean", " true ", True),
    ("boolean", "False", "False"), ("boolean", "0", "0"), ("boolean", "None", "None"),
    ("number", "0.5", 0.5), ("number", "NaN", "NaN"), ("number", "1e999", "1e999"),
    ("string", "00123", "00123"), ("string", "42", "42"), ("string", "None", "None"),
    ("string", "null", None), ("integer", "null", None),
    ("array", '[0,false,"None"]', [0, False, "None"]), ("array", "[None]", "[None]"),
    ("object", '{"x":null}', {"x": None}), ("object", "[]", "[]"),
])
def test_qwen_nullable(variant, kind, raw, expected):
    types = ["null", kind]
    schema = {variant: types if variant == "type" else [{"type": t} for t in types]}
    value = decode_argument(raw, schema)
    assert type(value) is type(expected) and value == expected


def test_ambiguous_and_plain_strings_are_not_guessed():
    assert decode_argument("20", {"type": ["integer", "string"]}) == "20"
    assert decode_argument("20", {"anyOf": [{"type": "integer"}, {"$ref": "#/id"}]}) == "20"
    assert decode_argument("null", {"type": "string"}) == "null"
    assert decode_argument("false", {}) == "false"


def test_reasoning_audit_does_not_join_repeated_text_across_turns():
    from types import SimpleNamespace
    tokenizer = SimpleNamespace(encode=lambda text, add_special_tokens: SimpleNamespace(ids=list(map(ord, text))))
    text = "abc" * 500
    assistant = dict(role="assistant", reasoning_content=text)
    row = dict(messages=[assistant, assistant], passed=True, num_model_calls=2)
    event = dict(status_code=200, completion_tokens=1600, reasoning_chars=len(text), tool_calls=0, finish_reason="stop")
    counts = reasoning_receipt([event, event], row, tokenizer)
    assert counts["reasoning"] == 3000 and counts["repeated32"] == 2 * (1500 - 31 - 3)
    assert not counts["alarms"] and counts["aligned_output"] == 3200
    row["messages"] = [assistant, dict(assistant, reasoning_content=text * 2)]
    capped = dict(event, reasoning_chars=len(text) * 2, finish_reason="length", completion_tokens=3000)
    counts = reasoning_receipt([event, capped], row, tokenizer)
    assert counts["capped_alarms"] == counts["alarm_passed"] == counts["length_tasks_with_alarm"] == 1
    assert counts["post_alarm_reasoning"] == 3000 - 2048
    assert repetition_evidence(list(range(5000))) == (0, None)
    assert reasoning_receipt([event, event], row, tokenizer) == {"unaligned": 1}
    assert reasoning_receipt([event, None], row, tokenizer) == {"unaligned": 1}
    assert reasoning_receipt([event], None, tokenizer) == {"timeout": 1}
    assert reasoning_receipt([event, capped], row, tokenizer, check_tokenizer=tokenizer) == counts
    other_tokens = SimpleNamespace(encode=lambda text, add_special_tokens: SimpleNamespace(ids=[1] * len(text)))
    with pytest.raises(ValueError, match="tokenize"):
        reasoning_receipt([event, capped], row, tokenizer, check_tokenizer=other_tokens)
    other = dict(aligned_tasks=1, turns=3, reasoning=450)
    pairs = paired_reasoning([(counts, other), (other, {"timeout": 1}), (other, other)])
    assert pairs["matched"]["tasks"] == 2 and pairs["matched"]["control"]["reasoning"] == 4950
    assert pairs["neither_capped"]["tasks"] == 1 and pairs["neither_capped"]["treatment"]["turns"] == 3


def test_decode_audit_is_count_only_and_never_changes_the_response(tmp_path):
    from collections import Counter
    from hashlib import sha256
    class Server:
        def _decode_response(self, item):
            return item["text"]

    target = tmp_path / "counts.jsonl"
    install_decode_audit(Server, target)
    text = "private</think><tool_call>private</tool_call>" + " " * 4096
    item = {"text": text, "output_ids": [4] * 4096, "meta_info": {"id": "request-id", "completion_tokens": 4096}}
    assert Server()._decode_response(item) is text
    logged = target.read_text()
    assert "private" not in logged and "request-id" not in logged and not target.stat().st_mode & 0o077
    data = json.loads(logged)
    key = sha256(b"request-id").hexdigest()
    assert data["decode_sha256"] == key
    assert data["suffix_bytes"] == 4096 and data["suffix_trimmed_bytes"] == 0 and data["closes"] == 1
    event = dict(decode_sha256=key, finish_reason="length", completion_tokens=4096, status_code=200)
    counts, pending = Counter(), {key: data}
    join_decode_counts([event], pending, counts)
    assert not pending and counts["joined"] == counts["length_majority_suffix"] == 1
    assert counts["length_last_512_at_most_8_ids"] == counts["suffix_whitespace_only"] == 1
    with pytest.raises(ValueError, match="Missing"):
        join_decode_counts([event], pending, counts)
    with pytest.raises(ValueError, match="usage"):
        join_decode_counts([event], {key: dict(data, completion_tokens=20)}, counts)
    for field, update in [("more_opens", {"suffix_opens": 1}), ("unverified_id_count", {"output_ids_count": None}),
                          ("short_before_parse", {"raw_bytes": 16}), ("no_close", {"closes": 0})]:
        join_decode_counts([event], {key: dict(data, **update)}, counts)
        assert counts["length_" + field] == 1
    target.unlink()
    assert Server()._decode_response(item) is text


def test_budget_separates_state_rechecks_from_identical_observations(tmp_path):
    def executed(values):
        messages = []
        for i, result in enumerate(values):
            call = {"id": str(i), "name": "get", "arguments": '{"id": 22}'}
            messages.append({"role": "assistant", "tool_calls": [json.dumps(call)]})
            messages.append({"role": "tool", "tool_call_id": str(i), "content": result})
        return {"messages": messages, "passed": True}

    path = tmp_path / "model-http.jsonl"
    path.write_text(json.dumps({"completion_tokens": 200, "seen_identical_tool_calls": True}) + "\n")
    first = budget_receipt(tmp_path, executed(["x", "x", "y", "x"]))
    assert first[1] == {"changed_result", "same_result_3", "repeat", "passed"}
    assert "consecutive_same_result_3" in budget_receipt(tmp_path, executed(["x"] * 3))[1]
    assert "same_result_3" not in budget_receipt(tmp_path, executed(["x", "y", "z"]))[1]
    partial = budget_receipt(tmp_path, dict(executed(["a", "b"]), num_model_calls=3),
                             events=[dict(completion_tokens=10), dict(completion_tokens=10)])
    assert "missing_usage" in partial[1]
    path.write_text(json.dumps({"completion_tokens": 800, "finish_reason": "length"}) + "\n{")
    result = budget_summary([first, budget_receipt(tmp_path, None)])
    assert result["official_results"] == 1 and result["observed_tokens_per_pass"] == 1000
    assert result["length_stops"] == 1 and result["observed_task_p95"] == 800
    assert result["slices"]["length"]["token_share"] == .8
    assert result["slices"]["missing_usage"]["tasks"] == result["slices"]["length"]["timeout"] == 1
    assert budget_summary([budget_receipt(tmp_path, None)])["observed_tokens_per_pass"] is None


def test_sheet_lookup_does_not_treat_guesses_and_error_echoes_as_sources():
    tool = "google_sheets_get_spreadsheet_by_id"

    def batch(*ids):
        return dict(role="assistant", tool_calls=[
            json.dumps(dict(name=tool, arguments=json.dumps({"id": val}))) for val in ids
        ])

    result = sheet_provenance([
        dict(role="user", content="sheet key-x"),
        batch("key-x", "guess-1", "guess-1", ""),
        dict(role="tool", content=json.dumps({"error": "echoed-2 not found"})),
        dict(role="tool", content=json.dumps({"success": True, "url": "/d/given-3/"})),
        batch("guess-1", "echoed-2", "given-3", "guess-4"),
    ])
    assert result["calls"] == 8 and result["distinct_per_task_sum"] == 5
    assert result["lookup_turns"] == result["multi_turns"] == 2
    assert result["same_turn_reuse"] == result["prior_turn_reuse"] == result["missing_handle"] == 1
    assert result["first_in_prompt"] == result["first_in_result"] == result["turns_with_many_handles"] == 1
    assert result["first_no_match"] == 3 and "guess" not in str(result)


def test_length_audit_counts_only_matched_turns_with_known_prompt_size():
    from types import SimpleNamespace
    tokenizer = SimpleNamespace(encode=lambda *a, **k: SimpleNamespace(ids=[]))
    row = dict(messages=[dict(role="assistant", tool_calls=["{}"])] * 5, passed=False, num_model_calls=5)
    events = [dict(status_code=200, completion_tokens=65536, reasoning_chars=0, tool_calls=1,
                   finish_reason="length", prompt_tokens=size) for size in (1000, 1500, 67000, 65500, None)]
    result = reasoning_receipt(events, row, tokenizer)
    assert result["length_turns"] == 5 and result["capped_with_next"] == 3
    assert result["next_prompt_smaller"] == result["next_prompt_small_increment"] == 1
    assert result["next_prompt_large_increment"] == 1


def test_paired_comparison_never_mixes_decoders_and_keeps_timeouts_in_denominator():
    tasks = [dict(domain="sales" if i < 3 else "hr", name=str(i)) for i in range(5)]
    protocol = dict(model="control", base_url="http://localhost:1", qwen_argument_parser="schema-v1",
                    max_steps=50, temperature=1.)
    base = dict(tasks=tasks, protocol=protocol)
    candidate = dict(protocol, model="new", base_url="http://localhost:2")
    comparable(base, dict(tasks=tasks, protocol=candidate))
    for change in (dict(qwen_argument_parser="schema-v2"), dict(max_steps=99), dict(temperature=.9)):
        with pytest.raises(ValueError, match="identical"):
            comparable(base, dict(tasks=tasks, protocol=dict(candidate, **change)))
    with pytest.raises(ValueError, match="identical"):
        comparable(base, dict(tasks=tasks[::-1], protocol=candidate))
    ctl = [0, 1, .5, None, 0]
    new = [1, None, .5, 1, 0]
    result = paired_delta(tasks, ctl, new, draws=50)
    assert result["wins"] == 2 and result["losses"] == 1
    assert result["strict_pass_delta"] == result["strict_partial_delta"] == .2
    assert result["missing_outcome_bounds"] == [0., .4]
    assert result["unknown_pairs"] == 2
    assert result["complete_pairs"] == dict(n=3, wins=1, losses=0, retained=0, neither=2,
                                             near_to_pass=0, pass_to_near=0)
    assert result["by_domain"]["hr"]["complete_pairs"]["wins"] == 0
    assert result["by_domain"]["sales"]["strict_pass_delta"] == 0
    assert result == paired_delta(tasks, ctl, new, draws=50)
    with pytest.raises(ValueError):
        paired_delta(tasks, ctl, new[:-1])


def test_matched_budget_keeps_missing_cost_and_unknown_outcome_separate():
    def cost(n, *flags):
        return {"observed_tokens": n}, set(flags)

    result = paired_budget([cost(12, "passed"), cost(80, "length"), cost(9, "passed"), cost(2, "timeout")],
                           [cost(20, "consecutive_same_result_3"), cost(25, "passed"),
                            cost(30, "timeout", "missing_usage"), cost(3, "passed")])
    assert result["unknown"]["tasks"] == 2 and result["unknown"]["treatment"]["observed_tokens"] == 33
    assert result["unknown"]["treatment"]["missing_usage"] == 1
    assert result["regressed"]["tasks"] == 1 and result["regressed"]["treatment"]["repeat"] == 1
    assert result["gained"]["control"]["length"] == 1
    with pytest.raises(ValueError):
        paired_budget([cost(1)], [])


def test_unfinished_or_wrong_budget_timeout_cannot_complete_an_audit(tmp_path):
    from scripts.eval.run_automationbench_sglang import PIN, write

    task = dict(domain="hr", name="lookup")
    protocol = dict(revision=PIN, toolset="limited_zapier", task_timeout=1800, model="v08")
    write(tmp_path / "manifest.json", dict(tasks=[task], protocol=protocol))
    with pytest.raises(ValueError, match="Unattempted"):
        audit(tmp_path, False)
    path = tmp_path / "tasks/0000/attempt-1"
    path.mkdir(parents=True)
    write(path / "timeout.json", {"exit_code": 124, "seconds": 1800})
    with pytest.raises(ValueError, match="Inconsistent timeout"):
        audit(tmp_path, False)
    write(path / "exit.json", {"exit_code": 124})
    report = audit(tmp_path, False)
    assert not report["official_complete"] and report["missing_outcome_bounds"] == [0, 1]
    assert report["strict_pass"] == 0 and report["counts"]["timeout"] == 1
    write(path / "timeout.json", {"exit_code": 124, "seconds": 30})
    with pytest.raises(ValueError, match="Inconsistent timeout"):
        audit(tmp_path, False)
    write(tmp_path / "manifest.json", dict(tasks=[task, task], protocol=protocol))
    with pytest.raises(ValueError, match="distinct tasks"):
        audit(tmp_path, False)


@pytest.fixture
def trained(tmp_path):
    root = tmp_path / "Qwen3.5-9B-SFT-v08-b16-nonull"
    run = root / "v0-20261213-003801"
    for epoch, step in enumerate((97, 194, 291), 1):
        path = run / f"checkpoint-{step}"
        path.mkdir(parents=True)
        (path / "trainer_state.json").write_text(json.dumps(dict(
            epoch=epoch, num_train_epochs=3, global_step=step, max_steps=291)))
        (path / "config.json").write_text("{}")
        (path / "model.safetensors").write_bytes(b"weights")
    log = tmp_path / "sft_9b_v08_123.err"
    log.write_text(f"[INFO:swift] last_model_checkpoint: {path}\n")
    return root, log, path


def test_select_job_bound_checkpoint(trained):
    root, log, path = trained
    (root / "v1-newer").mkdir()
    assert resolve_checkpoint(root, log, 3) == path
    with pytest.raises(ValueError, match="outside"):
        resolve_checkpoint(root.parent, log, 3)
    log.write_text(log.read_text().replace("291", "97"))
    with pytest.raises(ValueError, match="completed"):
        resolve_checkpoint(root, log, 3)


def test_refuse_unverified_checkpoint(trained):
    root, log, path = trained
    index = path / "model.safetensors.index.json"
    index.write_text(json.dumps({"weight_map": {"a": "missing.safetensors"}}))
    with pytest.raises(ValueError, match="invalid checkpoint file"):
        resolve_checkpoint(root, log, 3)
    index.write_text(json.dumps({"weight_map": {
        "model.language_model.model.language_model.a": "model.safetensors"}}))
    with pytest.raises(ValueError, match="unrepaired"):
        resolve_checkpoint(root, log, 3)
    for content in ("", log.read_text() + log.read_text().replace("291", "97")):
        log.write_text(content)
        with pytest.raises(ValueError, match="Expected one"):
            resolve_checkpoint(root, log, 3)

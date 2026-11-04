"""Host grading helpers, their injection, tool-use-only grading and the negative-coverage gate."""

import json
from copy import deepcopy
from datetime import date
from types import SimpleNamespace

import pytest

from src.gen.evidence import normalize_trajectory
from src.gen.grade_gen.grade import (
    CheckSpec,
    GradeSpec,
    bind_grade_spec,
    compile_grade_fcn,
)
from src.gen.grade_gen.helpers import (
    _gg_claims, _gg_touched, _gg_unclaimed, calls, day, delta, same_records, table,
)
from src.gen.grade_gen.state import factor_attempts, render_json, uncovered_checks, validate_context
from src.gen.task_contract import TaskCheck


def test_calls_use_the_host_success_flag_and_decode_values():
    trajectory = normalize_trajectory([
        {"call_id": 0, "name": "Env_triage", "arguments": '{"id": "R1"}', "result": '{"error": "409 conflict"}'},
        {"call_id": 2, "name": "Env_triage", "arguments": '{"id": "R1"}', "result": '{"status": "triaged"}'},
    ])
    assert [event["ok"] for event in trajectory] == [False, True]
    assert [call["call_id"] for call in calls(trajectory, "Env_triage")] == [2]
    assert calls(trajectory, "Env_triage")[0]["arguments"] == {"id": "R1"}
    assert len(calls(trajectory, ok=None)) == 2 and len(calls(trajectory, ok=False)) == 1
    # Normalization is idempotent
    assert normalize_trajectory(trajectory) == trajectory


def test_table_delta_and_day_are_total():
    initial = {"Env": {"tickets": {"T1": {"status": "open"}, "T2": {"status": "open"}}}}
    final = {"Env": {"tickets": {"T1": {"status": "closed"}, "T3": {"status": "open"}}}}
    changes = delta(initial, final, "tickets")
    assert changes["changed"] == {"T1": {"status": ("open", "closed")}}
    assert set(changes["added"]) == {"T3"} and set(changes["removed"]) == {"T2"}
    assert table(final, "missing") == {} and table({"Env": {"rows": [{"id": "a"}]}}, "rows") == {"a": {"id": "a", "@record": ["Env", "rows", "a"]}}
    assert day("2026-10-03T09:00:00Z") == date(2026, 10, 3) and day("2026-10-03") == date(2026, 10, 3)
    assert day("soon") is None and day(None) is None and day(date(2026, 1, 2)) == date(2026, 1, 2)


def _spec():
    return GradeSpec(subgoals=[CheckSpec("finish", "Mark Alice done")],
                     constraints=[CheckSpec("keep", "Leave Bob open")])


def test_bound_module_carries_helpers_and_verdict_fails_missing_checks():
    code = bind_grade_spec(_spec(), '''
from __future__ import annotations
def evaluate(trajectory, initial_state, final_state):
    done = table(final_state, "people").get("alice", {}).get("done") is True
    return verdict({"finish": (done, {"events": [event["name"] for event in trajectory]})})
''')
    grade_fcn = compile_grade_fcn(code, execution_timeout=5)
    trajectory = [
        {"call_id": 0, "name": "Env_mark", "arguments": "{}", "result": '{"done": true}'},
        {"call_id": 2, "name": "final_reply", "arguments": None, "result": "Alice is done."},
    ]
    report = grade_fcn.evaluate(trajectory, {}, {"Env": {"people": {"alice": {"done": True}}}})
    assert [item["passed"] for item in report.subgoals] == [True]
    # The grader sees tool use only: the final reply never reaches evaluate()
    assert report.subgoals[0]["evidence"] == {"events": ["Env_mark"]}
    assert report.constraints[0]["passed"] is False and report.constraints[0]["evidence"] == {"missing": True}


def test_dates_in_grader_evidence_are_saved_as_strings():
    # evo445: a qualified grader returned a date in its evidence and construction.json failed to save
    code = bind_grade_spec(_spec(), '''
from datetime import date
def evaluate(trajectory, initial_state, final_state):
    return verdict({"finish": (True, {"due": date(2026, 3, 1)}), "keep": (True, {})})
''')
    report = compile_grade_fcn(code, execution_timeout=5).evaluate([], {}, {})
    assert report.subgoals[0]["evidence"] == {"due": "2026-03-01"}

def test_model_cannot_redefine_a_host_helper():
    with pytest.raises(ValueError, match="calls is provided by the host"):
        bind_grade_spec(_spec(), "def calls(t):\n    return []\ndef evaluate(t, i, f):\n    pass\n")


@pytest.mark.parametrize("source", ["import re", "from re import search", "import difflib"])
def test_grader_cannot_pattern_match_text(source):
    with pytest.raises(ValueError, match="never patterns in text"):
        bind_grade_spec(_spec(), f"{source}\ndef evaluate(t, i, f):\n    pass\n")


def _context(*kinds: str):
    checks = [TaskCheck(f"c{index}", "subgoal", "Alice is done", kind, "Leave Alice pending")
              for index, kind in enumerate(kinds)]
    reference = {
        "id": "reference", "provenance": "reference", "final_state": {"Env": {"done": True}},
        "state_diff": "done", "judge_decision": True,
        "check_results": {check.id: True for check in checks}, "target_check_ids": [],
        "trajectory": normalize_trajectory([
            {"call_id": 0, "name": "Env_mark", "arguments": "{}", "result": '{"done": true}'},
        ]),
    }
    return SimpleNamespace(
        spec=SimpleNamespace(checks=checks), trials=[reference],
        audit_trials=[], audit_rejections=[], env_refused_checks=[],
        review={"accepted": True}, query="Finish Alice.",
    )


def test_legacy_report_checks_are_refused():
    with pytest.raises(ValueError, match="no longer read"):
        validate_context(_context("state", "report"))


def test_coverage_needs_an_executed_judged_negative_per_check():
    context = _context("state", "state")
    assert uncovered_checks(context) == ["c0", "c1"]
    context.audit_trials = [{
        "id": "audit_1", "provenance": "near_miss", "judge_decision": False, "target_check_ids": ["c1"],
        "check_results": {"c0": True, "c1": False}, "trajectory": [],
    }]
    assert uncovered_checks(context) == ["c0"]
    # A refused mistake says nothing about other reachable violations of the check.
    context.env_refused_checks = ["c0"]
    assert uncovered_checks(context) == ["c0"]


def test_a_passing_audit_attack_does_not_supply_negative_coverage():
    context = _context("state", "state")
    # Rejected attempts carry no usable labels, whatever they reported
    context.audit_rejections = [{"kind": "audit_case_invalid", "check_id": "c0", "check_held": True},
                                {"kind": "audit_case_invalid", "check_id": "c1", "check_held": False}]
    assert uncovered_checks(context) == ["c0", "c1"]
    context.audit_trials = [{"id": "audit_2", "audit_expect": "fail", "judge_decision": True,
                             "target_check_ids": ["c1"], "check_results": {"c0": True, "c1": True}}]
    assert uncovered_checks(context) == ["c0", "c1"]


def test_helpers_accept_list_pairs_and_missing_state():
    assert table(None, "rows", env="Env") == {}
    code = bind_grade_spec(_spec(), "def evaluate(t, i, f):\n    return verdict({'finish': [False, {}], 'keep': True})\n")
    report = compile_grade_fcn(code, execution_timeout=5).evaluate([], {}, {})
    assert report.subgoals[0]["passed"] is False and report.constraints[0]["passed"] is True


def test_reply_only_difference_is_not_new_evidence():
    from src.gen.grade_gen.state import validate_contrast_unique

    calls_only = [{"call_id": 0, "name": "Env_mark", "arguments": "{}", "result": '{"done": true}'}]
    reference = {"id": "reference", "trajectory": calls_only, "final_state": {"Env": {}}}
    replied = {**reference, "id": "alternative", "trajectory": [
        *calls_only, {"call_id": 2, "name": "final_reply", "arguments": None, "result": "Done."},
    ]}
    with pytest.raises(ValueError, match="duplicates a development case"):
        validate_contrast_unique(replied, [reference])


def test_syntax_error_quotes_the_offending_and_previous_line():
    source = "def evaluate(t, i, f):\n    x = 1\n    return verdict({'a': True)\n    y = 2\n"
    with pytest.raises(SyntaxError) as info:
        bind_grade_spec(_spec(), source)
    message = str(info.value)
    assert "line 3" in message and "return verdict({'a': True)" in message
    assert "x = 1" in message and "y = 2" not in message


def test_stray_tag_line_is_visible_in_the_syntax_error():
    with pytest.raises(SyntaxError, match=r"<grade>"):
        bind_grade_spec(_spec(), "<grade>\ndef evaluate(t, i, f):\n    pass\n")


def test_moment_compares_zulu_offset_and_naive_times():
    from src.gen.grade_gen.helpers import moment
    assert moment("2026-08-05T06:00:00Z") == moment("2026-08-05T08:00:00+02:00") == moment("2026-08-05T06:00:00")
    assert moment(None) is None and moment("soon") is None


def _expand(packet):
    return [{
        **{key: value for key, value in attempt.items() if key != "trajectory_refs"},
        "trajectory": [packet["events"][index] for index in attempt["trajectory_refs"]],
    } for attempt in packet["attempts"]]


def test_event_factoring_preserves_values_ids_errors_order_and_repeated_occurrences():
    events = [
        {"call_id": 2, "name": "Env_write", "arguments": {"value": None}, "result": None, "ok": False},
        {"call_id": 3, "name": "Env_read", "arguments": {}, "result": '{"value":true}', "ok": True},
        {"call_id": 3, "name": "Env_read", "arguments": {}, "result": '{"value":1}', "ok": True},
        {"call_id": 2, "name": "Env_write", "arguments": {}, "result": None, "ok": False},
    ]
    attempts = [
        {"trial_id": "one", "check_results": {"done": False}, "trajectory": [*events, events[0]]},
        {"trial_id": "two", "judge_evidence": 'Quoted "事实"\nnext', "trajectory": events[:2]},
        {"trial_id": "empty", "trajectory": []},
    ]
    original = deepcopy(attempts)
    packet = json.loads(render_json(factor_attempts(attempts)))
    assert len(packet["events"]) == 4
    assert packet["attempts"][0]["trajectory_refs"] == [0, 1, 2, 3, 0]
    assert json.dumps(_expand(packet), ensure_ascii=False) == json.dumps(original, ensure_ascii=False)
    assert attempts == original


def test_factoring_keeps_boolean_numeric_and_null_events_distinct():
    events = [{"call_id": 0, "arguments": {"value": value}} for value in [None, False, 0, True, 1, 1.0]]
    attempts = [{"trajectory": events}]
    packet = factor_attempts(attempts)
    assert len(packet["events"]) == len(events)
    assert json.dumps(_expand(packet)) == json.dumps(attempts)


OPENING = {"Env": {
    "invoices": {"in_1": {"id": "in_1", "status": "open"}, "in_2": {"id": "in_2", "status": "open"}},
    "events": [], "counters": {"seq": 1},
}}


def _final(**statuses):
    final = {"Env": {**OPENING["Env"], "invoices": {
        key: {**row, "status": statuses.get(key, row["status"])} for key, row in OPENING["Env"]["invoices"].items()
    }}}
    return final


def _claims(*keys):
    return {("Env", "invoices", key) for key in keys}


def test_every_changed_or_added_record_needs_a_claim():
    assert not _gg_unclaimed(_claims("in_1"), {}, OPENING, _final(in_1="paid"))
    assert _gg_unclaimed(_claims("in_1"), {}, OPENING, _final(in_1="paid", in_2="paid")) == [
        {"env": "Env", "collection": "invoices", "id": "in_2", "fields": ["status"]}]
    added = _final(in_1="paid")
    added["Env"]["invoices"]["in_3"] = {"id": "in_3", "status": "open"}
    added["Env"]["counters"] = {"seq": 2}
    added["Env"]["events"] = [{"id": "ev_1", "kind": "paid"}]
    # An extra record in a collection the work also writes fails; counters and logs are not records
    assert _gg_unclaimed(_claims("in_1"), {}, OPENING, added) == [
        {"env": "Env", "collection": "invoices", "id": "in_3", "added": True}]
    assert not _gg_unclaimed(_claims("in_1", "in_3"), {}, OPENING, added)
    # A claim from a payload-level table() names no env and matches any env
    assert not _gg_unclaimed({(None, "invoices", "in_1"), (None, "invoices", "in_3")}, {}, OPENING, added)
    # What the env changes merely on opening is exempt
    assert not _gg_unclaimed(_claims("in_1"), {"Env": {"invoices": {"*new": ["*"]}}}, OPENING, added)


def test_removed_records_fail_and_volatile_timestamps_do_not():
    removed = _final()
    del removed["Env"]["invoices"]["in_2"]
    assert _gg_unclaimed(set(), {}, OPENING, removed)
    touched = _final()
    touched["Env"]["invoices"]["in_2"] = {**touched["Env"]["invoices"]["in_2"], "updated_at": "2026-08-04", "is_read": True}
    assert _gg_touched(OPENING, touched) == {}


def test_list_collections_without_unique_ids_are_keyed_by_position():
    opening = {"Env": {"orders": [{"order_id": "o1", "version": 1, "current": True}]}}
    final = {"Env": {"orders": [{"order_id": "o1", "version": 1, "current": False},
                                {"order_id": "o1", "version": 2, "current": True}]}}
    assert _gg_unclaimed(set(), {}, opening, final) == [
        {"env": "Env", "collection": "orders", "id": "0", "fields": ["current"]},
        {"env": "Env", "collection": "orders", "id": "1", "added": True}]
    rows = table(final, "orders")
    assert rows["1"]["@record"] == ["Env", "orders", "1"]
    assert _gg_claims(list(rows.values())) == {("Env", "orders", "0"), ("Env", "orders", "1")}
    with pytest.raises(ValueError, match="@record"):
        _gg_claims([{"@record": "orders/1"}])


def test_text_compares_without_case_spacing_or_punctuation():
    assert same_records([{"name": "Dr. Whitfield ", "n": 2}], [{"name": "dr whitfield", "n": 2.0}], ["name", "n"])
    assert not same_records([{"t": "-5"}], [{"t": "5"}], ["t"])
    assert not same_records([{"name": "Whitfield"}], [{"name": "Whitford"}], ["name"])


def _collateral_spec():
    binding = {"assertions": [{
        "id": "paid", "op": "rows_equal", "scope": "invoice in_1", "fields": ["id", "status"],
        "expected": [{"id": "in_1", "status": "paid"}], "sources": [{"kind": "request", "quote": "Pay in_1"}],
    }], "allowed_variation": "none"}
    return GradeSpec(subgoals=[CheckSpec(id="pay", description="Pay in_1", binding=binding)])


OBSERVER = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [row for row in table(final_state, "invoices", env="Env").values() if row["id"] == "in_1"]
"""


def test_a_bound_grader_zeroes_a_change_no_observed_row_claims():
    grader = compile_grade_fcn(bind_grade_spec(_collateral_spec(), OBSERVER, drift={}))
    good = grader.evaluate([], OPENING, _final(in_1="paid"))
    assert good.success and good.reward == 1.0 and good.collateral["passed"]
    bad = grader.evaluate([], OPENING, _final(in_1="paid", in_2="paid"))
    assert not bad.success and bad.reward == 0.0 and bad.collateral["evidence"]["unrequested_changes"] == [
        {"env": "Env", "collection": "invoices", "id": "in_2", "fields": ["status"]}]
    # A row without its "@record" claims nothing, so even the requested change fails
    bare = OBSERVER.replace("return [row for", "return [{key: row[key] for key in ('id', 'status')} for")
    unclaimed = compile_grade_fcn(bind_grade_spec(_collateral_spec(), bare, drift={})).evaluate([], OPENING, _final(in_1="paid"))
    assert not unclaimed.success and not unclaimed.collateral["passed"]
    legacy = compile_grade_fcn(bind_grade_spec(_collateral_spec(), OBSERVER)).evaluate([], OPENING, _final(in_1="paid", in_2="paid"))
    assert legacy.success and not legacy.collateral # Without a drift map the host adds no collateral check


def test_the_whole_request_verdict_is_lenient_and_keeps_only_quoted_gaps():
    from src.gen.query_gen.execute import _parse_request_verdict
    request = "Pay Alice. Do not pay anyone else."
    gap = '{"quote": "Do not pay anyone else.", "problem": "Bob was paid"}'
    assert _parse_request_verdict({"request_satisfied": "true"}, request, True) == (True, {})
    assert _parse_request_verdict({}, request, True) == (None, {})
    assert _parse_request_verdict({"request_satisfied": "false", "request_gap": gap}, request, True) == (
        False, {"quote": "Do not pay anyone else.", "problem": "Bob was paid"})
    invented = '{"quote": "never pay Bob", "problem": "Bob was paid"}'
    assert _parse_request_verdict({"request_satisfied": "false", "request_gap": invented}, request, True)[1]["quote"] == ""
    # A failing check already explains the failure; no gap is recorded
    assert _parse_request_verdict({"request_satisfied": "false", "request_gap": gap}, request, False) == (False, {})


def test_variation_edits_resolve_like_near_misses_and_are_capped():
    from src.gen.grade_gen.state import MAX_VARIATIONS, parse_edits
    plan = [{"id": "mark", "tool": "Env_mark", "arguments": {"id": "a"}}]
    split = {"claim": "a split write", "reply": "Done.", "tool_calls": [
        "mark", {"id": "again", "tool": "Env_mark", "arguments": {"id": "b"}}]}
    edits = parse_edits({"near_misses": {}, "variations": [split, {**split, "claim": ""}, {**split, "tool_calls": ["mark"]}]},
                        plan=plan, check_ids=["finish"], tools={"Env_mark"})
    assert [route["claim"] for route in edits["variations"]] == ["a split write"]
    assert edits["variations"][0]["tool_calls"][0] == plan[0]
    assert set(edits["rejected"]) == {"variation_2", "variation_3"}
    # A redo round asks for near-misses only
    assert parse_edits({"near_misses": {}, "variations": [split]}, plan=plan, check_ids=["finish"],
                       tools={"Env_mark"}, variations=False)["variations"] == []
    with pytest.raises(AssertionError, match="variations"):
        parse_edits({"near_misses": {}, "variations": [split] * (MAX_VARIATIONS + 1)},
                    plan=plan, check_ids=["finish"], tools={"Env_mark"})


def test_an_accepted_case_the_closed_world_rejects_is_a_blocking_finding():
    from src.gen.grade_gen.state import BLOCKING_KINDS, evaluate_trials
    grader = compile_grade_fcn(bind_grade_spec(_collateral_spec(), OBSERVER, drift={}))
    labels = {"check_results": {"pay": True}, "judge_decision": True, "trajectory": [], "target_check_ids": ["pay"]}
    context = SimpleNamespace(
        trials=[{"id": "reference", "provenance": "reference", "final_state": _final(in_1="paid"), **labels},
                {"id": "variation_1", "provenance": "alternative", "request_satisfied": True,
                 "final_state": _final(in_1="paid", in_2="paid"), **labels}],
        audit_trials=[], initial_state=OPENING, noop_check_results={"pay": False},
        spec=SimpleNamespace(checks=[SimpleNamespace(id="pay", kind="subgoal")]),
    )
    evaluate_trials(context, grader)
    found = [item for item in context.validation_findings if item["kind"] == "collateral_mismatch"]
    assert "collateral_mismatch" in BLOCKING_KINDS
    assert [item["trial_id"] for item in found] == ["variation_1"] and found[0]["unclaimed"][0]["id"] == "in_2"


def test_records_stored_as_version_lists_are_inside_the_closed_world():
    opening = {"Env": {"orders": {"o1": [{"version": 1, "status": "OPEN"}]}}}
    final = {"Env": {"orders": {"o1": [{"version": 1, "status": "SUPERSEDED"}, {"version": 2, "status": "OPEN"}],
                                "o2": [{"version": 1, "status": "OPEN"}]}}}
    assert _gg_unclaimed(set(), {}, opening, final) == [
        {"env": "Env", "collection": "orders", "id": "o1", "fields": ["0.status", "1.status", "1.version"]},
        {"env": "Env", "collection": "orders", "id": "o2", "added": True}]
    versions = table(final, "orders")["o1"]
    assert [row["@record"] for row in versions] == [["Env", "orders", "o1"]] * 2
    assert not _gg_unclaimed(_gg_claims(versions + table(final, "orders")["o2"]), {}, opening, final)

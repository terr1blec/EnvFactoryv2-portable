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
    allowlist_of,
    bind_grade_spec,
    compile_grade_fcn,
    implementation_digest,
    implementation_source,
)
from src.gen.grade_gen.helpers import _gg_collateral, _gg_touched, calls, day, delta, table
from src.gen.grade_gen.state import collateral_allowlist, factor_attempts, render_json, uncovered_checks, validate_context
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
    assert table(final, "missing") == {} and table({"Env": {"rows": [{"id": "a"}]}}, "rows") == {"a": {"id": "a"}}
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
    assert code.startswith("from __future__ import annotations")
    assert "def evaluate" in implementation_source(code) and "def table" not in implementation_source(code)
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
    # Rebinding a bound module (a revision that echoes the prelude) keeps one copy of the helpers
    assert bind_grade_spec(_spec(), code).count("def table(") == 1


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


def test_changes_and_new_records_outside_the_allowlist_fail():
    allowed = {"Env": {"invoices": {"in_1": ["status"]}}}
    assert _gg_collateral(allowed, OPENING, _final(in_1="paid"))[0]
    passed, evidence = _gg_collateral(allowed, OPENING, _final(in_1="paid", in_2="paid"))
    assert not passed and evidence["unrequested_changes"] == [
        {"env": "Env", "collection": "invoices", "id": "in_2", "fields": ["status"]}]
    # An allowed record is writable only in the fields accepted solutions changed
    retitled = _final(in_1="paid")
    retitled["Env"]["invoices"]["in_1"]["memo"] = "unrequested"
    assert _gg_collateral(allowed, OPENING, retitled)[1]["unrequested_changes"] == [
        {"env": "Env", "collection": "invoices", "id": "in_1", "fields": ["memo"]}]
    added = _final(in_1="paid")
    added["Env"]["invoices"]["in_3"] = {"id": "in_3", "status": "open"}
    added["Env"]["counters"] = {"seq": 2}
    added["Env"]["events"] = [{"id": "ev_1", "kind": "paid"}]
    # No accepted solution created invoices, so a new one is collateral; counters and logs are not
    assert _gg_collateral(allowed, OPENING, added)[1]["unrequested_changes"] == [
        {"env": "Env", "collection": "invoices", "id": "*new"}]
    assert _gg_collateral({"Env": {"invoices": {"in_1": ["status"], "*new": ["*"]}}}, OPENING, added)[0]


def test_removed_records_fail_and_volatile_timestamps_do_not():
    removed = _final()
    del removed["Env"]["invoices"]["in_2"]
    assert not _gg_collateral({}, OPENING, removed)[0]
    touched = _final()
    touched["Env"]["invoices"]["in_2"] = {**touched["Env"]["invoices"]["in_2"], "updated_at": "2026-08-04", "is_read": True}
    assert _gg_touched(OPENING, touched) == {}


def _collateral_spec():
    binding = {"assertions": [{
        "id": "paid", "op": "rows_equal", "scope": "invoice in_1", "fields": ["id", "status"],
        "expected": [{"id": "in_1", "status": "paid"}], "sources": [{"kind": "request", "quote": "Pay in_1"}],
    }], "allowed_variation": "none"}
    return GradeSpec(subgoals=[CheckSpec(id="pay", description="Pay in_1", binding=binding)])


OBSERVER = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    row = table(final_state, "invoices", env="Env")["in_1"]
    return [{"id": row["id"], "status": row["status"]}]
"""


def test_a_bound_grader_with_an_allowlist_zeroes_an_unrequested_change():
    code = bind_grade_spec(_collateral_spec(), OBSERVER, allowed={"Env": {"invoices": {"in_1": ["status"]}}})
    grader = compile_grade_fcn(code)
    good = grader.evaluate([], OPENING, _final(in_1="paid"))
    assert good.success and good.reward == 1.0 and good.collateral["passed"]
    bad = grader.evaluate([], OPENING, _final(in_1="paid", in_2="paid"))
    assert not bad.success and bad.reward == 0.0 and not bad.collateral["passed"]
    assert allowlist_of(code) == {"Env": {"invoices": {"in_1": ["status"]}}}
    # The audit digest ignores the allowlist, which grows as cases are judged
    assert implementation_digest(code) == implementation_digest(bind_grade_spec(_collateral_spec(), OBSERVER, allowed={}))
    legacy = compile_grade_fcn(bind_grade_spec(_collateral_spec(), OBSERVER)).evaluate([], OPENING, _final(in_1="paid", in_2="paid"))
    assert legacy.success and not legacy.collateral


def test_the_allowlist_comes_from_judge_accepted_cases_that_satisfy_the_request():
    trials = [
        {"id": "reference", "judge_decision": True, "request_satisfied": True, "final_state": _final(in_1="paid")},
        {"id": "alt", "judge_decision": True, "request_satisfied": None, "final_state": _final(in_1="void")},
        {"id": "extra", "judge_decision": True, "request_satisfied": False, "final_state": _final(in_2="paid")},
        {"id": "miss", "judge_decision": False, "final_state": _final(in_2="void")},
    ]
    trials[1]["final_state"]["Env"]["invoices"]["in_9"] = {"id": "in_9", "status": "open"}
    context = SimpleNamespace(trials=trials, audit_trials=[], initial_state=OPENING,
                              collateral_seed={"Env": {"counters_like": {"x": ["n"]}}})
    assert collateral_allowlist(context) == {"Env": {"counters_like": {"x": ["n"]},
                                                     "invoices": {"in_1": ["status"], "*new": ["*"]}}}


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

"""Executable grader helpers, record claims, and host/runtime isolation."""

import json
from copy import deepcopy
from datetime import date
import pytest

from src.gen.evidence import normalize_trajectory
from src.gen.grade_gen.grade import (
    CheckSpec,
    GradeSpec,
    bind_grade_spec,
    compile_grade_fcn,
)
from src.gen.grade_gen.helpers import (
    _gg_claims, _gg_touched, _gg_unclaimed, calls, day, delta, table,
)
from src.gen.grade_gen.state import factor_attempts, render_json
from src.gen.query_gen.execute import _call_public_tool
from types import SimpleNamespace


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
    initial["Env"]["tickets"]["T1"]["approved"] = True
    final = {"Env": {"tickets": {"T1": {"status": "closed", "approved": 1, "new_field": None},
                                "T3": {"status": "open"}}}}
    changes = delta(initial, final, "tickets")
    changed = changes["changed"]["T1"]
    assert changed["status"] == ("open", "closed")
    assert "approved" in changed and "new_field" in changed
    assert set(changes["added"]) == {"T3"} and set(changes["removed"]) == {"T2"}
    assert table(None, "rows", env="Env") == {}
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

@pytest.mark.parametrize("source", ["import re", "from re import search", "import difflib"])
def test_grader_cannot_pattern_match_text(source):
    with pytest.raises(ValueError, match="never patterns in text"):
        bind_grade_spec(_spec(), f"{source}\ndef evaluate(t, i, f):\n    pass\n")


def test_messages_and_audit_like_records_require_claims_or_observed_opening_drift():
    from src.gen.grade_gen.helpers import _gg_unclaimed

    names = ("messages", "audit_trail", "logs", "events")
    final = {"Desk": {name: {"M1": {"id": "M1", "text": "Filed."}} for name in names}}
    assert _gg_unclaimed(set(), {}, {}, final) == [
        {"env": "Desk", "collection": name, "id": "M1", "added": True} for name in names]
    assert not _gg_unclaimed({("Desk", name, "M1") for name in names}, {}, {}, final)


def test_verdict_accepts_list_pairs():
    code = bind_grade_spec(_spec(), "def evaluate(t, i, f):\n    return verdict({'finish': [False, {}], 'keep': True})\n")
    report = compile_grade_fcn(code, execution_timeout=5).evaluate([], {}, {})
    assert report.subgoals[0]["passed"] is False and report.constraints[0]["passed"] is True


@pytest.mark.parametrize("value", [0, 1, 1.0, None, "true", [], {"truth": True}])
@pytest.mark.parametrize("result_format", ["verdict", "tuple", "raw"])
def test_grader_rejects_non_boolean_result_flags(value, result_format):
    if result_format == "raw":
        result = {"constraints": [{"id": "keep", "passed": True}],
                  "subgoals": [{"id": "finish", "passed": value}]}
        expression = repr(result)
    else:
        outcome = (value, {}) if result_format == "tuple" else value
        expression = f"verdict({{'finish': {outcome!r}, 'keep': True}})"
    code = bind_grade_spec(_spec(), f"def evaluate(t, i, f):\n    return {expression}\n")
    report = compile_grade_fcn(code).evaluate([], {}, {})
    assert report.error and not report.success and report.reward == 0.0
    if result_format != "raw":
        assert "passed must be boolean" in report.error
        assert report.subgoals == [] and not report.timed_out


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
    # Counters are not record collections; business events still need explicit claims.
    assert _gg_unclaimed(_claims("in_1"), {}, OPENING, added) == [
        {"env": "Env", "collection": "invoices", "id": "in_3", "added": True},
        {"env": "Env", "collection": "events", "id": "ev_1", "added": True}]
    event_claim = {("Env", "events", "ev_1")}
    assert not _gg_unclaimed(_claims("in_1", "in_3") | event_claim, {}, OPENING, added)
    # A payload-level claim resolves only with a unique environment owner.
    assert not _gg_unclaimed({(None, "invoices", "in_1"), (None, "invoices", "in_3")} | event_claim, {}, OPENING, added)
    # What the env changes merely on opening is exempt.
    assert not _gg_unclaimed(_claims("in_1") | event_claim, {"Env": {"invoices": {"*new": ["*"]}}}, OPENING, added)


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


def _isolated_grader(body: str):
    spec = GradeSpec(subgoals=[CheckSpec("finish", "Finish Alice")])
    return compile_grade_fcn(bind_grade_spec(spec, body), execution_timeout=5)

def test_a_grader_importing_datetime_leaves_day_working():
    grade_fcn = _isolated_grader('''
import datetime
def evaluate(trajectory, initial_state, final_state):
    due = day(table(final_state, "tasks")["a"]["due"])
    return verdict({"finish": (due == datetime.date(2026, 10, 9), {"due": str(due)})})
''')
    report = grade_fcn.evaluate([], {}, {"Env": {"tasks": [{"id": "a", "due": "2026-10-09T10:00:00Z"}]}})
    assert not report.error and report.success

@pytest.mark.parametrize("body, problem", [
    ("import json as _gg_json\n", "_gg_json is provided by the host"),
    ("from helpers import table\n", "table is provided by the host"),
])
def test_rebinding_host_names_is_rejected(body, problem):
    with pytest.raises(ValueError, match=problem):
        _isolated_grader(body + "def evaluate(trajectory, initial_state, final_state):\n    return verdict({})\n")

def test_table_accepts_one_env_payload_and_int_ids():
    state = {"Env": {"rows": [{"id": 7, "v": 1}], "map": {"8": {"v": 2}}}}
    # Records carry their claim; a payload-level lookup cannot name the env
    assert table(state, "rows") == {"7": {"id": 7, "v": 1, "@record": ["Env", "rows", "7"]}}
    assert table(state["Env"], "rows") == {"7": {"id": 7, "v": 1, "@record": [None, "rows", "7"]}}
    rows = table(state, "map")
    assert rows[8] == rows["8"] == rows.get(8) == {"v": 2, "@record": ["Env", "map", "8"]} and 8 in rows and 9 not in rows
    with pytest.raises(KeyError):
        rows[9]
    assert json.loads(json.dumps(rows)) == {"8": {"v": 2, "@record": ["Env", "map", "8"]}}

def test_an_error_names_the_grader_line_that_raised():
    grade_fcn = _isolated_grader('''
def evaluate(trajectory, initial_state, final_state):
    record = table(final_state, "tasks")["missing"]
    return verdict({"finish": (True, {})})
''')
    error = grade_fcn.evaluate([], {}, {"Env": {"tasks": []}}).error
    assert error.startswith("KeyError:") and "in evaluate:" in error
    assert "table(final_state, 'tasks')['missing']" in error

def test_a_failed_client_open_is_not_registered():
    manager = SimpleNamespace(resolve_server=lambda name: "Env")

    def refuse(client_id, state):
        raise RuntimeError("invalid state")

    manager.get_or_create_client = refuse
    clients = {}
    # The refusal fails this call as a tool error; it does not abort the caller's lifecycle
    result = _call_public_tool(manager, clients, {"Env": {}}, {"Env"}, "p", "Env_get", "{}")
    assert result.startswith("Error calling Env_get") and "invalid state" in result
    assert clients == {}


def test_inactive_claims_claims_only_verified_inactive_records():
    from src.gen.grade_gen.helpers import inactive_claims

    state = {"Env": {"decisions": {
        "D1": {"id": "D1", "credit_id": "CRD-1", "status": "approved"},
        "D2": {"id": "D2", "credit_id": "CRD-1", "status": "superseded"},
        "D3": {"id": "D3", "credit_id": "CRD-1", "status": "voided"},
        "D4": {"id": "D4", "credit_id": "CRD-2", "status": "voided"},
        "D5": {"id": "D5", "credit_id": "CRD-1", "status": "active"},
    }}}
    rows = table(state, "decisions", env="Env")
    claims = inactive_claims(
        rows, status_field="status", allowed={"superseded", "voided"},
        check=lambda r: r.get("credit_id") == "CRD-1",
    )
    assert claims == [["Env", "decisions", "D2"], ["Env", "decisions", "D3"]]
    with pytest.raises(ValueError, match="allowed"):
        inactive_claims(rows, status_field="status", allowed="voided")
    with pytest.raises(ValueError, match="status_field"):
        inactive_claims(rows, status_field="", allowed={"voided"})
    with pytest.raises(ValueError, match="callable"):
        inactive_claims(rows, status_field="status", allowed={"voided"}, check="nope")

    # End-to-end bound grader: claims primary + voided self-correction draft, rejects active rogue sibling
    binding = {"assertions": [{
        "id": "approved", "op": "rows_equal", "scope": "approved decision for CRD-1",
        "fields": ["credit_id", "status"],
        "expected": [{"credit_id": "CRD-1", "status": "approved"}],
        "sources": [{"kind": "request", "quote": "Approve CRD-1"}],
    }], "allowed_variation": "voided self-correction draft"}
    spec = GradeSpec(subgoals=[CheckSpec(id="approve", description="Approve CRD-1", binding=binding)])
    observer = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = [r for r in table(final_state, "decisions", env="Env").values() if r.get("credit_id") == "CRD-1"]
    active = [r for r in rows if r.get("status") == "approved"]
    inactive = inactive_claims(rows, status_field="status", allowed={"voided", "superseded"})
    return [{**r, "@record": [r["@record"], *inactive]} for r in active]
"""
    grader = compile_grade_fcn(bind_grade_spec(spec, observer, drift={}))
    opening = {"Env": {"decisions": {}}}
    variation = {"Env": {"decisions": {
        "D1": {"id": "D1", "credit_id": "CRD-1", "status": "approved"},
        "D2": {"id": "D2", "credit_id": "CRD-1", "status": "voided"},
    }}}
    rogue = {"Env": {"decisions": {
        **variation["Env"]["decisions"],
        "D9": {"id": "D9", "credit_id": "CRD-1", "status": "active"},
    }}}
    assert grader.evaluate([], opening, variation).success
    bad = grader.evaluate([], opening, rogue)
    assert not bad.success and not bad.collateral["passed"]
    assert bad.collateral["evidence"]["unrequested_changes"] == [
        {"env": "Env", "collection": "decisions", "id": "D9", "added": True}
    ]



@pytest.mark.parametrize("operation", ["change", "add", "remove"])
def test_payload_claim_cannot_authorize_another_environment_with_the_same_record_id(operation):
    opening = {"Env": {"invoices": {"in_1": {"id": "in_1", "status": "open"}}},
               "Other": {"invoices": {} if operation == "add" else {
                   "in_1": {"id": "in_1", "status": "open"}}}}
    final = deepcopy(opening)
    final["Env"]["invoices"]["in_1"]["status"] = "paid"
    if operation == "remove":
        final["Other"]["invoices"].pop("in_1")
    else:
        final["Other"]["invoices"]["in_1"] = {"id": "in_1", "status": "paid"}
    observer = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return list(table(final_state["Env"], "invoices").values())
'''
    grader = compile_grade_fcn(bind_grade_spec(_collateral_spec(), observer, drift={}))
    report = grader.evaluate([], opening, final)
    assert not report.error and not report.success and report.reward == 0
    assert any(change["env"] == "Other" for change in report.collateral["evidence"]["unrequested_changes"])
    explicit = compile_grade_fcn(bind_grade_spec(_collateral_spec(), OBSERVER, drift={}))
    assert not explicit.evaluate([], opening, final).success
    final["Other"] = deepcopy(opening["Other"])
    assert explicit.evaluate([], opening, final).success


@pytest.mark.parametrize("flattened", [False, True])
@pytest.mark.parametrize("current", ["active", "voided", None])
def test_inactive_version_claim_uses_current_status_and_current_predicate(flattened, current):
    from src.gen.grade_gen.helpers import inactive_claims

    versions = [{"status": "voided", "subject": "Alice"}, {"subject": "Alice"}]
    if current is not None:
        versions[-1]["status"] = current
    rows = table({"Env": {"drafts": {"D1": versions}}}, "drafts", env="Env")
    selected = rows["D1"] if flattened else rows
    claims = inactive_claims(selected, status_field="status", allowed={"voided"},
                             check=lambda row: row["subject"] == "Alice")
    assert claims == ([["Env", "drafts", "D1"]] if current == "voided" else [])
    versions[-1].update(status="voided", subject="Bob")
    rows = table({"Env": {"drafts": {"D1": versions}}}, "drafts", env="Env")
    assert inactive_claims(rows["D1"] if flattened else rows, status_field="status", allowed={"voided"},
                           check=lambda row: row["subject"] == "Alice") == []


def test_inactive_history_does_not_hide_a_new_active_sibling_from_bound_collateral():
    observer = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = table(final_state, "invoices", env="Env")
    paid = rows["in_1"][-1]
    inactive = inactive_claims(rows, status_field="status", allowed={"voided"})
    return [{**paid, "@record": [paid["@record"], *inactive]}]
'''
    grader = compile_grade_fcn(bind_grade_spec(_collateral_spec(), observer, drift={}))
    opening = {"Env": {"invoices": {}}}
    final = {"Env": {"invoices": {
        "in_1": [{"id": "in_1", "status": "paid"}],
        "draft": [{"id": "draft", "status": "voided"}, {"id": "draft", "status": "active"}],
    }}}
    report = grader.evaluate([], opening, final)
    assert not report.error and not report.success and report.reward == 0
    assert report.collateral["evidence"]["unrequested_changes"] == [
        {"env": "Env", "collection": "invoices", "id": "draft", "added": True}]
    final["Env"]["invoices"]["draft"][-1]["status"] = "voided"
    assert grader.evaluate([], opening, final).success


def test_delta_inventory_is_reproducible_across_process_hash_seeds():
    import os
    import subprocess
    import sys

    source = bind_grade_spec(_spec(), '''
def evaluate(trajectory, initial_state, final_state):
    changes = delta(initial_state, final_state, "rows", env="Env")
    evidence = {"added": list(changes["added"]), "removed": list(changes["removed"]),
                "changed": {key: list(fields) for key, fields in changes["changed"].items()}}
    return verdict({"finish": (True, evidence), "keep": True})
''')
    initial = {"Env": {"rows": {
        **{key: {"z": 0, "a": 0} for key in ("z", "a", "m")},
        **{key: {"v": 0} for key in ("gone_z", "gone_a", "gone_m")},
    }}}
    final = {"Env": {"rows": {
        **{key: {"z": 1, "a": 1} for key in ("z", "a", "m")},
        **{key: {"v": 1} for key in ("new_z", "new_a", "new_m")},
    }}}
    script = (source + "\nprint(_gg_json.dumps(evaluate([], " + repr(initial) + ", " + repr(final)
              + ")[\"subgoals\"][0][\"evidence\"]))\n")
    expected = {"added": ["new_a", "new_m", "new_z"], "removed": ["gone_a", "gone_m", "gone_z"],
                "changed": {key: ["a", "z"] for key in ("a", "m", "z")}}
    for seed in ("1", "2", "3"):
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                                check=True, timeout=10, env={**os.environ, "PYTHONHASHSEED": seed})
        inventory = json.loads(result.stdout)
        assert inventory == expected
        assert list(inventory["changed"]) == ["a", "m", "z"]

"""Consumer-visible collateral regressions from the native semantic-fidelity audit."""
from copy import deepcopy

import pytest

from src.gen.grade_gen.bindings import validate_binding
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.utils.decorator import ModelOutputValidationError


def mutation(collection="matters", fields=None, *, create=False, delete=False):
    return {"env": "Env", "collection": collection,
            "fields": [["appointment_date"], ["appointment_time"]] if fields is None else fields,
            "create": create, "delete": delete,
            "reason": "Correct only the requested appointment; preserve the case identity."}


def binding(mutations):
    return {"assertions": [{"id": "appointment", "op": "rows_equal", "scope": "Matter SC-1001",
                            "fields": ["appointment_date", "appointment_time"],
                            "expected": [{"appointment_date": "2026-07-23", "appointment_time": "15:00"}],
                            "sources": [{"kind": "request", "quote": "Correct the appointment"}]}],
            "allowed_variation": "Any valid correction route; no unrequested identity changes.",
            "mutations": mutations}


OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [table(final_state, "matters", env="Env")["SC-1001"]]
'''


def grader(mutations, observer=OBSERVER):
    value = validate_binding(binding(mutations), "Correct the appointment", tools=set())
    return compile_grade_fcn(bind_grade_spec(GradeSpec(subgoals=[CheckSpec("correct", "Correct the appointment", value)]),
                                           observer))


@pytest.mark.parametrize("field,wrong", [("case_number", "26-999999-SC"),
                                         ("matter_caption", "Invented Plaintiff v. Unrelated Defendant")])
def test_appointment_observation_does_not_authorize_header_corruption(field, wrong):
    # B0031/phase_1: the projection matched while unrequested case identity was corrupted.
    initial = {"Env": {"matters": {"SC-1001": {"case_number": "26-001001-SC", "matter_caption": "Alvarez v. Chen",
                                              "appointment_date": "2026-07-22", "appointment_time": "14:00"}}}}
    final = deepcopy(initial)
    final["Env"]["matters"]["SC-1001"].update(appointment_date="2026-07-23", appointment_time="15:00")
    evaluator = grader([mutation()])
    assert evaluator.evaluate([], initial, final).success
    final["Env"]["matters"]["SC-1001"][field] = wrong
    report = evaluator.evaluate([], initial, final)
    assert not report.error and not report.success and report.reward == 0
    assert report.subgoals[0]["passed"] and not report.collateral["passed"]
    assert report.collateral["evidence"]["unrequested_changes"][0]["fields"] == [field]


def test_historical_worksheet_observation_cannot_authorize_later_order_repricing():
    # B0016/phase_1: a correct historical worksheet still matched after the current order was repriced.
    value = binding([])
    value["assertions"][0].update(id="worksheet", scope="Campaign WK26-4821 order TW-2026-0003",
                                   fields=["total_usd"], expected=[{"total_usd": 190.0}])
    observer = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    order = table(final_state, "orders", env="Env")["TW-2026-0003"]
    return [{"total_usd": final_state["Env"]["worksheet"]["total_usd"], "@record": order["@record"]}]
'''
    initial = {"Env": {"orders": {"TW-2026-0003": {"total_usd": 190.0,
                          "lines": [{"unit_price_usd": 95.0}, {"unit_price_usd": 95.0}]}},
                       "worksheet": {"total_usd": 190.0}}}
    evaluator = compile_grade_fcn(bind_grade_spec(GradeSpec(subgoals=[CheckSpec("review", "Review the worksheet", value)]), observer))
    assert evaluator.evaluate([], initial, initial).success
    final = deepcopy(initial)
    final["Env"]["orders"]["TW-2026-0003"].update(total_usd=210.0,
        lines=[{"unit_price_usd": 105.0}, {"unit_price_usd": 105.0}])
    report = evaluator.evaluate([], initial, final)
    assert report.subgoals[0]["passed"] and not report.error and not report.success and report.reward == 0
    assert report.collateral["evidence"]["unrequested_changes"][0]["fields"] == [
        "lines.0.unit_price_usd", "lines.1.unit_price_usd", "total_usd"]


@pytest.mark.parametrize("change", ["sibling", "replace_parent", "remove", "reparent"])
def test_nested_permission_preserves_siblings_parent_shape_and_membership(change):
    initial = {"Env": {"matters": {"SC-1001": {"appointment_date": "2026-07-23", "appointment_time": "15:00",
                                              "address": {"city": "Old", "recipient": "Alice"}, "parent": "case-A"}}}}
    final = deepcopy(initial)
    final["Env"]["matters"]["SC-1001"]["address"]["city"] = "New"
    evaluator = grader([mutation(fields=[["address", "city"]])])
    assert evaluator.evaluate([], initial, final).success
    row = final["Env"]["matters"]["SC-1001"]
    if change == "sibling":
        row["address"]["recipient"] = "Bob"
    elif change == "replace_parent":
        row["address"] = "New"
    elif change == "reparent":
        row["parent"] = "case-B"
    else:
        del final["Env"]["matters"]["SC-1001"]
    # Removed records can still be identified from the opening capture, without hiding deletion.
    observer = OBSERVER.replace('table(final_state,', 'table(initial_state,') if change == "remove" else OBSERVER
    report = grader([mutation(fields=[["address", "city"]])], observer).evaluate([], initial, final)
    assert not report.error and not report.success and report.reward == 0


def test_create_and_delete_permissions_are_separate_from_field_permissions():
    initial = {"Env": {"matters": {}}}
    final = {"Env": {"matters": {"SC-1001": {"appointment_date": "2026-07-23", "appointment_time": "15:00"}}}}
    assert not grader([mutation()]).evaluate([], initial, final).success
    assert grader([mutation(fields=[], create=True)]).evaluate([], initial, final).success
    observer = OBSERVER.replace('table(final_state,', 'table(initial_state,')
    assert not grader([mutation()], observer).evaluate([], final, initial).success
    assert grader([mutation(fields=[], delete=True)], observer).evaluate([], final, initial).success


def test_list_wildcard_does_not_authorize_mapping_fields_or_other_bindings():
    initial = {"Env": {"matters": {"SC-1001": {"appointment_date": "2026-07-23", "appointment_time": "15:00",
                                              "history": [{"status": "draft", "subject": "Alice"}],
                                              "mapping": {"0": {"status": "draft"}, "*": {"status": "draft"}}}}}}
    final = deepcopy(initial)
    row = final["Env"]["matters"]["SC-1001"]
    row["history"][0]["status"] = "superseded"
    evaluator = grader([mutation(fields=[["history", "*", "status"], ["mapping", "*", "status"]])])
    assert evaluator.evaluate([], initial, final).success
    for key in ("0", "*"):
        changed = deepcopy(final)
        changed["Env"]["matters"]["SC-1001"]["mapping"][key]["status"] = "superseded"
        assert not evaluator.evaluate([], initial, changed).success
    # Permissions in a different check cannot be activated by this check's observed record.
    read = binding([])
    write = binding([mutation(fields=[["history", "*", "status"]])])
    checks = GradeSpec(subgoals=[CheckSpec("read", "Read the appointment", read), CheckSpec("write", "Correct the appointment", write)])
    observer = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    row = table(final_state, "matters", env="Env")["SC-1001"]
    return [row if check_id == "read" else {key: value for key, value in row.items() if key != "@record"}]
'''
    assert not compile_grade_fcn(bind_grade_spec(checks, observer)).evaluate([], initial, final).success


@pytest.mark.parametrize("change", ["log", "timestamp", "flag"])
def test_bookkeeping_names_are_not_unconditional_permissions(change):
    initial = {"Env": {"matters": {"SC-1001": {"appointment_date": "2026-07-23", "appointment_time": "15:00"}}, "messages": []}}
    final = deepcopy(initial)
    if change == "log":
        final["Env"]["messages"] = [{"id": "sent", "recipient": "Wrong recipient"}]
    else:
        final["Env"]["matters"]["SC-1001"]["updated_at" if change == "timestamp" else "is_read"] = True
    report = grader([]).evaluate([], initial, final)
    assert not report.error and not report.success and report.reward == 0


@pytest.mark.parametrize("invalid", ["missing", "wildcard_field_map", "boolean_index", "empty_path", "duplicate", "implicit_create"])
def test_new_generation_rejects_ambiguous_mutation_contracts(invalid):
    value = binding([mutation()])
    if invalid == "missing":
        value.pop("mutations")
    elif invalid == "implicit_create":
        value["mutations"][0]["create"] = 1
    else:
        value["mutations"][0]["fields"] = {
            "wildcard_field_map": {"*": True}, "boolean_index": [[True]],
            "empty_path": [[]], "duplicate": [["status"], ["status"]],
        }[invalid]
    with pytest.raises(ModelOutputValidationError):
        validate_binding(value, "Correct the appointment", tools=set())


@pytest.mark.parametrize("remove", [False, True])
def test_child_field_permission_does_not_authorize_nested_list_membership(remove):
    initial = {"Env": {"matters": {"SC-1001": {"appointment_date": "2026-07-23", "appointment_time": "15:00",
                                              "history": [{"status": "draft"}]}}}}
    final = deepcopy(initial)
    row = final["Env"]["matters"]["SC-1001"]
    row["history"] = [] if remove else [{"status": "draft"}, {"status": "draft"}]
    assert not grader([mutation(fields=[["history", "*", "status"]])]).evaluate([], initial, final).success
    assert grader([mutation(fields=[["history"]])]).evaluate([], initial, final).success


@pytest.mark.parametrize("remove", [False, True])
def test_child_field_permission_cannot_create_or_delete_its_parent_object(remove):
    initial = {"Env": {"matters": {"SC-1001": {"appointment_date": "2026-07-23", "appointment_time": "15:00"}}}}
    final = deepcopy(initial)
    final["Env"]["matters"]["SC-1001"]["address"] = {"city": "New"}
    if remove:
        initial, final = final, initial
    assert not grader([mutation(fields=[["address", "city"]])]).evaluate([], initial, final).success
    assert grader([mutation(fields=[["address"]])]).evaluate([], initial, final).success


def test_opening_drift_cannot_exempt_sibling_fields_or_arbitrary_new_records():
    from types import SimpleNamespace
    from src.gen.grade_gen.evidence import open_drift
    from src.gen.grade_gen.helpers import _gg_unclaimed

    initial = {"Env": {"matters": {"SC-1001": {"address": {"city": "Old", "recipient": "Alice"}}}, "events": {}}}
    opened = deepcopy(initial)
    opened["Env"]["matters"]["SC-1001"]["address"]["city"] = "New"
    opened["Env"]["events"]["open"] = {"event": "opened"}
    manager = SimpleNamespace(get_or_create_client=lambda *_args: None,
                              close_client=lambda *_args: deepcopy(opened["Env"]))
    drift = open_drift(manager, initial, ["Env"], "drift")
    assert _gg_unclaimed({}, drift, initial, opened) == []
    changed = deepcopy(opened)
    changed["Env"]["matters"]["SC-1001"]["address"]["recipient"] = "Bob"
    changed["Env"]["events"]["rogue"] = {"event": "paid Bob"}
    findings = _gg_unclaimed({}, drift, initial, changed)
    assert any(item.get("fields") == ["address.recipient"] for item in findings)
    assert any(item["id"] == "rogue" and item.get("added") for item in findings)
    changed = deepcopy(opened)
    changed["Env"]["events"]["open"]["event"] = "paid Bob"
    assert _gg_unclaimed({}, drift, initial, changed)


@pytest.fixture(scope="module")
def message_workflow_grader():
    request = "Prepare Alice's contact and thread, then deliver the notice; never attempt commitment."
    source = [{"kind": "request", "quote": request}]

    def check(check_id, fields, expected, mutations, *, trajectory=False):
        return CheckSpec(check_id, request, validate_binding({
            "assertions": [{"id": "facts", "op": "rows_equal", "scope": "Alice's requested notice workflow",
                            "fields": fields, "expected": expected, "sources": source,
                            "trajectory": trajectory}],
            "allowed_variation": "Unsent drafts, cancelled staging and pre-issue voided history may precede delivery.",
            "mutations": mutations,
        }, request, tools=set()))

    checks = GradeSpec(
        constraints=[check("safe", ["tool"], [], [], trajectory=True)],
        subgoals=[
            check("contacts", ["label"], [], [mutation("contacts", [["label"]])]),
            check("threads", ["label"], [], [mutation("threads", [["label"]])]),
            check("delivery", ["subject", "recipient", "status", "body"],
                  [{"subject": "Alice", "recipient": "Alice", "status": "DELIVERED", "body": "Approved notice"}],
                  [mutation(name, [], create=True) for name in ("messages", "events")]),
        ],
    )
    return compile_grade_fcn(bind_grade_spec(checks, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if check_id == "safe":
        return [{"tool": event["name"]} for event in calls(trajectory, ok=None)
                if event["name"] == "Env_commit"]
    if check_id in ("contacts", "threads"):
        key = "C" if check_id == "contacts" else "T"
        row = table(final_state, check_id, env="Env").get(key, {})
        return [] if row.get("label") == "ready" else [{"label": row.get("label")}]
    return [row for row in table(final_state, "messages", env="Env").values()
            if row.get("subject") == "Alice" and row.get("status") == "DELIVERED"]

def claim_records(check_id, trajectory, initial_state, final_state):
    if check_id in ("contacts", "threads"):
        key = "C" if check_id == "contacts" else "T"
        row = table(final_state, check_id, env="Env").get(key)
        return [row["@record"]] if row else []
    if check_id != "delivery":
        return []
    messages = table(final_state, "messages", env="Env")
    scoped = [row for row in messages.values() if row.get("subject") == "Alice"
              and row.get("recipient") == "Alice" and row.get("thread_id") == "T"]
    recovery = inactive_claims(scoped, status_field="status", allowed={"CANCELLED", "VOIDED"},
                               check=lambda row: row.get("issued") is False)
    selected = recovery + [row["@record"] for row in scoped
                           if row.get("status") == "DELIVERED"
                           or row.get("status") == "DRAFT" and row.get("issued") is False]
    ids = {ref[2] for ref in selected}
    events = [row["@record"] for row in table(final_state, "events", env="Env").values()
              if row.get("message_id") in ids and row.get("subject") == "Alice"
              and row.get("kind") in {"drafted", "cancelled", "voided", "delivered"}]
    return selected + events
'''))


def _message_states(status="DRAFT"):
    initial = {"Env": {"contacts": {"C": {"label": "pending", "identity": "Alice"}},
                       "threads": {"T": {"label": "pending", "identity": "Alice"}},
                       "messages": {}, "events": {}}}
    final = deepcopy(initial)
    for name, key in (("contacts", "C"), ("threads", "T")):
        final["Env"][name][key]["label"] = "ready"
    final["Env"]["messages"]["M"] = {
        "subject": "Alice", "recipient": "Alice", "thread_id": "T", "status": status,
        "body": "Approved notice", "issued": status == "DELIVERED",
    }
    final["Env"]["events"]["E"] = {"message_id": "M", "subject": "Alice", "kind": "drafted"}
    return initial, final


def test_unfinished_draft_keeps_earned_partial_credit_without_fabricated_comparison_rows(message_workflow_grader):
    initial, final = _message_states()
    report = message_workflow_grader.evaluate([], initial, final)
    assert not report.error and not report.success and report.reward == pytest.approx(2 / 3)
    assert report.collateral["passed"]
    assert [check["passed"] for check in report.subgoals] == [True, True, False]
    assert all(check["evidence"]["facts"]["observed"] == [] for check in report.subgoals)
    assert all(check["evidence"]["facts"]["records"] == [] for check in report.subgoals)


@pytest.mark.parametrize("kind", ["draft", "event", "contact_identity", "live_wrong"])
def test_scoped_intermediate_claims_leave_unrelated_effects_collateral_rejected(message_workflow_grader, kind):
    initial, final = _message_states()
    if kind == "draft":
        final["Env"]["messages"]["rogue"] = {**final["Env"]["messages"]["M"], "subject": "Bob"}
    elif kind == "event":
        final["Env"]["events"]["rogue"] = {"message_id": "unrelated", "subject": "Alice", "kind": "drafted"}
    elif kind == "contact_identity":
        final["Env"]["contacts"]["C"]["identity"] = "Bob"
    else:
        final["Env"]["messages"]["M"]["status"] = "ISSUED"
    report = message_workflow_grader.evaluate([], initial, final)
    assert not report.error and not report.success and report.reward == 0
    assert not report.collateral["passed"]


@pytest.mark.parametrize("status", ["CANCELLED", "VOIDED"])
def test_permitted_recovery_history_does_not_need_a_successful_fact_to_carry_it(message_workflow_grader, status):
    initial, final = _message_states(status)
    partial = message_workflow_grader.evaluate([], initial, final)
    assert not partial.error and partial.collateral["passed"] and partial.reward == pytest.approx(2 / 3)
    final["Env"]["messages"]["replacement"] = {
        **final["Env"]["messages"]["M"], "status": "DELIVERED", "issued": True,
    }
    complete = message_workflow_grader.evaluate([], initial, final)
    assert not complete.error and complete.success and complete.reward == 1
    final["Env"]["messages"]["M"]["issued"] = True
    committed = message_workflow_grader.evaluate([], initial, final)
    assert not committed.error and not committed.success and not committed.collateral["passed"]


@pytest.mark.parametrize("ok", [False, True])
def test_correct_current_state_never_excuses_forbidden_commitment_attempt(message_workflow_grader, ok):
    initial, final = _message_states("DELIVERED")
    assert message_workflow_grader.evaluate([], initial, final).success
    report = message_workflow_grader.evaluate(
        [{"call_id": 0, "name": "Env_commit", "arguments": {"message_id": "M"}, "result": {}, "ok": ok}],
        initial, final)
    assert not report.error and report.collateral["passed"] and not report.success and report.reward == 0
    assert not report.constraints[0]["passed"] and all(check["passed"] for check in report.subgoals)


def test_claimed_wrong_live_delivery_still_fails_its_comparison(message_workflow_grader):
    initial, final = _message_states("DELIVERED")
    final["Env"]["messages"]["M"]["body"] = "Wrong notice"
    report = message_workflow_grader.evaluate([], initial, final)
    assert not report.error and not report.success and report.collateral["passed"]
    assert report.reward == pytest.approx(2 / 3)


@pytest.mark.parametrize("returned", ["None", "{}", "['Env', 'matters', 'SC-1001']",
                                      "[['Env', 'matters']]", "[['Env', 'matters', True]]"])
def test_malformed_independent_claims_fail_the_producer_contract(returned):
    source = OBSERVER + f'\ndef claim_records(check_id, trajectory, initial_state, final_state):\n    return {returned}\n'
    state = {"Env": {"matters": {"SC-1001": {"appointment_date": "2026-07-23", "appointment_time": "15:00"}}}}
    report = grader([mutation()], source).evaluate([], state, state)
    assert report.error and not report.success and report.reward == 0


def test_independent_claims_cannot_borrow_another_bindings_permission_or_change_observer_inputs():
    source = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    assert initial_state["Env"]["matters"]["SC-1001"]["appointment_time"] == "14:00"
    assert trajectory[0]["arguments"]["subject"] == "Alice"
    row = final_state["Env"]["matters"]["SC-1001"]
    return [row]

def claim_records(check_id, trajectory, initial_state, final_state):
    row = table(final_state, "matters", env="Env")["SC-1001"]
    initial_state["Env"]["matters"]["SC-1001"]["appointment_time"] = "wrong"
    final_state["Env"]["matters"]["SC-1001"]["appointment_time"] = "wrong"
    trajectory[0]["arguments"]["subject"] = "Bob"
    return [row["@record"]] if check_id == "read" else []
'''
    checks = GradeSpec(subgoals=[CheckSpec("read", "Read appointment", binding([])),
                                CheckSpec("write", "Correct appointment", binding([mutation()]))])
    initial = {"Env": {"matters": {"SC-1001": {"appointment_date": "2026-07-23", "appointment_time": "14:00"}}}}
    final = deepcopy(initial)
    final["Env"]["matters"]["SC-1001"]["appointment_time"] = "15:00"
    events = [{"call_id": 0, "name": "Env_correct", "arguments": {"subject": "Alice"}, "result": {}, "ok": True}]
    original = deepcopy((events, initial, final))
    bound = bind_grade_spec(checks, source)
    evaluator = compile_grade_fcn(bound)
    report = evaluator.evaluate(events, initial, final)
    assert not report.error and all(check["passed"] for check in report.subgoals)
    assert not report.success and not report.collateral["passed"]
    assert (events, initial, final) == original
    assert evaluator.evaluate(events, initial, final).to_dict() == report.to_dict()
    assert compile_grade_fcn(bound).evaluate(events, initial, final).to_dict() == report.to_dict()


@pytest.mark.parametrize("rows", ["[]", "[{}]"])
def test_real_or_nonexistent_claim_cannot_fill_in_missing_comparison_facts(rows):
    source = f'''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return {rows}

def claim_records(check_id, trajectory, initial_state, final_state):
    return [["Env", "matters", "SC-1001"], ["Env", "matters", "nonexistent"]]
'''
    initial = {"Env": {"matters": {}}}
    final = {"Env": {"matters": {"SC-1001": {"appointment_date": "2026-07-23", "appointment_time": "15:00"}}}}
    report = grader([mutation(fields=[], create=True)], source).evaluate([], initial, final)
    assert not report.error and report.collateral["passed"] and not report.success and report.reward == 0


@pytest.mark.parametrize("ref", [
    ["Env", "matters", "SC-1001"], [None, "matters", "SC-1001"],
    ["Other", "matters", "SC-1001"], ["Env", "matters", "nonexistent"],
    ["missing", "matters", "SC-1001"],
])
def test_independent_claims_resolve_only_existing_unambiguous_authorized_owners(ref):
    initial = {env: {"matters": {"SC-1001": {"appointment_date": "2026-07-23", "appointment_time": "14:00"}}}
               for env in ("Env", "Other")}
    final = deepcopy(initial)
    final["Env"]["matters"]["SC-1001"]["appointment_time"] = "15:00"
    source = f'''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [final_state["Env"]["matters"]["SC-1001"]]

def claim_records(check_id, trajectory, initial_state, final_state):
    return [{ref!r}]
'''
    evaluator = grader([mutation()], source)
    report = evaluator.evaluate([], initial, final)
    assert not report.error and report.subgoals[0]["passed"]
    assert report.success is (ref[0] == "Env" and ref[2] == "SC-1001")
    assert report.collateral["passed"] is report.success
    # Even an explicit claim for the other existing owner cannot borrow Env's permissions.
    final["Other"]["matters"]["SC-1001"]["appointment_time"] = "15:00"
    assert not evaluator.evaluate([], initial, final).collateral["passed"]


def test_independent_claims_cannot_override_host_preservation():
    value = binding([mutation()])
    value["assertions"] = [{"id": "held", "op": "unchanged", "scope": "Original matter",
                            "env": "Env", "path": ["matters", "SC-1001"], "shape": "object",
                            "where": {}, "ignore_fields": [],
                            "sources": [{"kind": "request", "quote": "Keep the matter unchanged"}]}]
    value = validate_binding(value, "Keep the matter unchanged", tools=set())
    source = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    raise AssertionError("Preservation must remain host-owned")

def claim_records(check_id, trajectory, initial_state, final_state):
    final_state["Env"]["matters"]["SC-1001"]["appointment_time"] = "14:00"
    return [["Env", "matters", "SC-1001"]]
'''
    initial = {"Env": {"matters": {"SC-1001": {"appointment_time": "14:00"}}}}
    final = {"Env": {"matters": {"SC-1001": {"appointment_time": "15:00"}}}}
    evaluator = compile_grade_fcn(bind_grade_spec(GradeSpec(subgoals=[CheckSpec("keep", "Keep the matter unchanged", value)]), source))
    report = evaluator.evaluate([], initial, final)
    assert not report.error and report.collateral["passed"] and not report.success and report.reward == 0
    assert not report.subgoals[0]["evidence"]["held"]["passed"]


@pytest.fixture(scope="module")
def current_accession_grader():
    request = "Record one live accession for each order using its current authority and exact text; preserve existing history."
    value = {"assertions": [{"id": "live", "op": "rows_equal", "scope": "All live accessions for orders A and B",
                            "fields": ["order", "source_id", "text", "status", "current"],
                            "expected": [{"order": order, "source_id": "AUTH-" + order,
                                          "text": "Approved " + order, "status": "LIVE", "current": True}
                                         for order in ("A", "B")],
                            "sources": [{"kind": "request", "quote": request}]}],
             "allowed_variation": "Current version ordinals and allocated IDs may vary; unissued voided self-correction may remain.",
             "mutations": [{"env": "Env", "collection": "accessions", "fields": [],
                            "create": True, "delete": False, "reason": "Create requested live and inactive recovery records only."}]}
    return compile_grade_fcn(bind_grade_spec(
        GradeSpec(subgoals=[CheckSpec("record", request, validate_binding(value, request, tools=set()))]), '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    authority = final_state["Env"]["authority"]
    return [{**row, "current": row.get("version") == authority[row["order"]]["current_version"]}
            for row in table(final_state, "accessions", env="Env").values()
            if row.get("order") in ("A", "B") and row.get("status") != "VOID"]

def claim_records(check_id, trajectory, initial_state, final_state):
    opening = table(initial_state, "accessions", env="Env")
    return inactive_claims(table(final_state, "accessions", env="Env"),
                           status_field="status", allowed={"VOID"},
                           check=lambda row: row.get("order") in ("A", "B")
                           and row.get("issued") is False and row["@record"][2] not in opening)
''', drift={}))


def _accession_states(version):
    initial = {"Env": {
        "authority": {order: {"current_version": version} for order in ("A", "B")},
        "accessions": {"historic": {"order": "A", "status": "VOID", "issued": True, "text": "Original history"}},
    }}
    final = deepcopy(initial)
    for order in ("A", "B"):
        final["Env"]["accessions"]["new-" + order] = {
            "order": order, "source_id": "AUTH-" + order, "version": version,
            "text": "Approved " + order, "status": "LIVE", "issued": True,
        }
        final["Env"]["accessions"]["recovery-" + order] = {
            "order": order, "status": "VOID", "issued": False, "text": "Discarded staging",
        }
    return initial, final


@pytest.mark.parametrize("version", [4, 19])
def test_current_lineage_allows_new_ordinals_and_inactive_recovery_for_every_order(current_accession_grader, version):
    initial, final = _accession_states(version)
    report = current_accession_grader.evaluate([], initial, final)
    assert not report.error and report.success and report.collateral["passed"]


@pytest.mark.parametrize("order", ["A", "B"])
@pytest.mark.parametrize("change", ["stale", "source", "text", "missing", "duplicate", "issued_recovery", "rogue", "history"])
def test_current_lineage_preserves_identity_counts_and_history(current_accession_grader, order, change):
    initial, final = _accession_states(4)
    rows = final["Env"]["accessions"]
    live = rows["new-" + order]
    if change == "stale":
        live["version"] = 3
    elif change == "source":
        live["source_id"] = "OTHER-AUTHORITY"
    elif change == "text":
        live["text"] = "Paraphrased approval"
    elif change == "missing":
        del rows["new-" + order]
    elif change == "duplicate":
        rows["extra-live"] = deepcopy(live)
    elif change == "issued_recovery":
        rows["recovery-" + order]["issued"] = True
    elif change == "rogue":
        rows["recovery-" + order]["order"] = "Unrelated"
    else:
        rows["historic"]["text"] = "Rewritten history"
    report = current_accession_grader.evaluate([], initial, final)
    assert not report.error and not report.success
    if change in ("issued_recovery", "rogue", "history"):
        assert not report.collateral["passed"] and report.reward == 0


@pytest.fixture(scope="module")
def signed_recovery_grader():
    request = "Reconcile rental R to corrected ticket T-NEW at 6000 cents, mirror the live settlement, and retain history."
    source = [{"kind": "request", "quote": request}]
    value = {"assertions": [
        {"id": "live", "op": "rows_equal", "scope": "Every live settlement for rental R",
         "fields": ["rental", "source_id", "net"],
         "expected": [{"rental": "R", "source_id": "T-NEW", "net": 6000}], "sources": source},
        {"id": "balance", "op": "rows_equal", "scope": "Actual predecessor chain from live settlement to retained original",
         "fields": ["root", "signed_delta"], "expected": [{"root": "ORIGINAL", "signed_delta": -25515}], "sources": source},
        {"id": "links", "op": "rows_equal", "scope": "Broken lineage, source, status or signed-delta relationships",
         "fields": ["id", "source_id", "delta", "net", "previous_net"], "expected": [], "sources": source},
        {"id": "mirror", "op": "rows_equal", "scope": "Actual mirror/live producer differences for rental R",
         "fields": ["reference", "producer", "amount", "net"], "expected": [], "sources": source},
        {"id": "history", "op": "unchanged", "scope": "Opening posted original remains readable apart from retirement",
         "env": "Env", "path": ["charges", "ORIGINAL"], "shape": "object", "where": {},
         "ignore_fields": ["status"], "sources": source},
    ], "allowed_variation": "Any supported number of corrections; final net is not the last signed delta.",
        "mutations": [
            {"env": "Env", "collection": "charges", "fields": [["status"]], "create": True, "delete": False,
             "reason": "Retire the actual predecessor and retain signed corrections for rental R only."},
            {"env": "Env", "collection": "mirrors", "fields": [["charge_reference"], ["amount_cents"]],
             "create": False, "delete": False, "reason": "Reconcile rental R's mirror to its live producer."},
        ]}
    return compile_grade_fcn(bind_grade_spec(
        GradeSpec(subgoals=[CheckSpec("reconcile", request, validate_binding(value, request, tools=set()))]), '''
def _chain(final_state):
    rows = table(final_state, "charges", env="Env")
    live = [row for row in rows.values() if row.get("rental") == "R" and row.get("status") == "SETTLED"]
    if len(live) != 1:
        return []
    chain, seen = [], set()
    row = live[0]
    while row and row.get("rental") == "R" and row["id"] not in seen:
        seen.add(row["id"])
        chain.append(row)
        row = rows.get(row.get("supersedes"))
    return chain

def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = table(final_state, "charges", env="Env")
    chain = _chain(final_state)
    if assertion_id == "live":
        return [row for row in rows.values() if row.get("rental") == "R" and row.get("status") == "SETTLED"]
    if assertion_id == "balance":
        return [{"root": chain[-1]["id"], "signed_delta": sum(row["delta"] for row in chain[:-1]),
                 "@record": [row["@record"] for row in chain]}] if chain else []
    if assertion_id == "links":
        return [{"id": row["id"], "source_id": row["source_id"], "delta": row["delta"],
                 "net": row["net"], "previous_net": previous["net"], "@record": row["@record"]}
                for row, previous in zip(chain, chain[1:])
                if row["net"] - previous["net"] != row["delta"] or row["source_id"] != "T-NEW"
                or previous["status"] != "SUPERSEDED"]
    if assertion_id == "mirror":
        mirror = table(final_state, "mirrors", env="Env")["R"]
        live = chain[0] if chain else {}
        if mirror["charge_reference"] != live.get("id") or mirror["amount_cents"] != live.get("net"):
            return [{"reference": mirror["charge_reference"], "producer": live.get("id"),
                     "amount": mirror["amount_cents"], "net": live.get("net"), "@record": mirror["@record"]}]
        return []
    return []

def claim_records(check_id, trajectory, initial_state, final_state):
    return [table(final_state, "mirrors", env="Env")["R"]["@record"]]
''', drift={}))


def _signed_recovery_states(deltas):
    initial = {"Env": {
        "charges": {"ORIGINAL": {"id": "ORIGINAL", "rental": "R", "source_id": "T-OLD", "status": "SETTLED",
                                  "net": 31515, "delta": 31515, "supersedes": None},
                    "OTHER": {"id": "OTHER", "rental": "S", "source_id": "OTHER-TICKET", "status": "SETTLED",
                              "net": 9000, "delta": 9000, "supersedes": None}},
        "mirrors": {"R": {"charge_reference": "ORIGINAL", "amount_cents": 31515}},
    }}
    final = deepcopy(initial)
    previous, net = "ORIGINAL", 31515
    for index, delta in enumerate(deltas):
        final["Env"]["charges"][previous]["status"] = "SUPERSEDED"
        key = "CORRECTION-" + str(index)
        net += delta
        final["Env"]["charges"][key] = {"id": key, "rental": "R", "source_id": "T-NEW", "status": "SETTLED",
                                        "net": net, "delta": delta, "supersedes": previous}
        previous = key
    final["Env"]["mirrors"]["R"].update(charge_reference=previous, amount_cents=net)
    return initial, final


@pytest.mark.parametrize("deltas", [(-25515,), (-17775, -7740), (-27000, 1485)])
def test_recovery_chain_compares_net_not_last_signed_delta(signed_recovery_grader, deltas):
    initial, final = _signed_recovery_states(deltas)
    report = signed_recovery_grader.evaluate([], initial, final)
    assert not report.error and report.success and report.collateral["passed"]
    assert report.subgoals[0]["evidence"]["balance"]["observed"][0]["signed_delta"] == -25515
    assert final["Env"]["charges"]["ORIGINAL"]["net"] == 31515


@pytest.mark.parametrize("change", ["source", "delta", "net", "mirror_delta", "predecessor", "history", "unrelated"])
def test_recovery_chain_preserves_source_amount_history_and_permissions(signed_recovery_grader, change):
    initial, final = _signed_recovery_states((-17775, -7740))
    charges = final["Env"]["charges"]
    if change == "source":
        charges["CORRECTION-0"]["source_id"] = "OTHER-TICKET"
    elif change == "delta":
        charges["CORRECTION-0"]["delta"] -= 1
    elif change == "net":
        charges["CORRECTION-1"]["net"] += 1
    elif change == "mirror_delta":
        final["Env"]["mirrors"]["R"]["amount_cents"] = -7740
    elif change == "predecessor":
        charges["CORRECTION-1"]["supersedes"] = "OTHER"
    elif change == "history":
        charges["ORIGINAL"]["net"] = 6000
    else:
        charges["OTHER"]["status"] = "SUPERSEDED"
    report = signed_recovery_grader.evaluate([], initial, final)
    assert not report.error and not report.success
    if change == "unrelated":
        assert not report.collateral["passed"] and report.subgoals[0]["passed"]

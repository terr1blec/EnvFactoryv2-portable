"""Record fidelity and preservation through the production grader binding/runtime."""

from copy import deepcopy

import pytest
from agents import RunContextWrapper

from src.gen.grade_gen import GradeGenContext
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.gen.grade_gen.instructions import get_audit_agent_instructions, get_grade_agent_instructions
from src.gen.task_contract import TaskCheck, TaskSpec, validate_evidence


@pytest.fixture(scope="module")
def record_grader():
    spec = GradeSpec(subgoals=[CheckSpec("schedule", "Apply the signed beneficiary schedule")])
    source = bind_grade_spec(spec, '''
def evaluate(trajectory, initial_state, final_state):
    actual = final_state.get("beneficiaries")
    expected = initial_state["expected"]
    passed = same_records(actual, expected, initial_state["fields"])
    return verdict({"schedule": (passed, {"expected": expected, "observed": actual})})
''')
    return compile_grade_fcn(source, execution_timeout=5)


SCHEDULE = [{"customer_id": "david", "share": 50}, {"customer_id": "sarah", "share": 50}]


def schedule_report(grader, actual, expected=SCHEDULE, fields=("customer_id", "share")):
    return grader.evaluate([], {"expected": expected, "fields": fields}, {"beneficiaries": actual})


def test_exact_schedule_accepts_equivalent_order_numbers_and_generated_ids(record_grader):
    actual = [{"id": "new-2", "customer_id": "sarah", "share": 50.0},
              {"id": "new-1", "customer_id": "david", "share": 50.0}]
    report = schedule_report(record_grader, actual)
    assert not report.error and report.success and report.reward == 1


@pytest.mark.parametrize("actual", [
    [{"customer_id": "david", "share": 25}, {"customer_id": "sarah", "share": 75}],
    [{"customer_id": "david", "share": 50}, {"customer_id": "maria", "share": 50}],
    SCHEDULE[:1],
    SCHEDULE + [{"customer_id": "maria", "share": 0}],
    [SCHEDULE[0], SCHEDULE[0]],
    SCHEDULE + [SCHEDULE[0]],
    [{"customer_id": "david"}, SCHEDULE[1]],
    [{"customer_id": "david", "share": None}, SCHEDULE[1]],
    None,
], ids=["wrong-shares-same-total", "wrong-person", "missing-person", "extra-person",
        "duplicate-replaces-person", "extra-duplicate", "missing-share", "null-share", "missing-actual"])
def test_exact_schedule_rejects_wrong_or_incomplete_records(record_grader, actual):
    report = schedule_report(record_grader, actual)
    assert not report.error and not report.success and report.reward == 0


@pytest.mark.parametrize("actual, expected, passed", [
    ([{"customer_id": "david", "share": True}], [{"customer_id": "david", "share": 1}], False),
    ([{"share": 50}], [{"customer_id": None, "share": 50}], False),
    ([{"customer_id": None, "share": 50}], [{"share": 50}], False),
    ([{"customer_id": None, "share": 50}], [{"customer_id": None, "share": 50}], True),
    ([SCHEDULE[0], SCHEDULE[0]], [SCHEDULE[0], SCHEDULE[0]], True),
])
def test_selected_fields_preserve_types_presence_and_multiplicity(record_grader, actual, expected, passed):
    report = schedule_report(record_grader, actual, expected)
    assert not report.error and report.success is passed


@pytest.mark.parametrize("actual, expected, passed", [
    ({"amount": 50.0, "parts": [1, 2]}, {"parts": [1.0, 2], "amount": 50}, True),
    ({"parts": [2, 1]}, {"parts": [1, 2]}, False),
    ({"parts": [True]}, {"parts": [1]}, False),
    (float("inf"), float("inf"), False),
    (float("nan"), float("nan"), False),
])
def test_projected_json_values_do_not_erase_nested_types_or_list_order(record_grader, actual, expected, passed):
    report = schedule_report(record_grader, [{"payload": actual}], [{"payload": expected}], ("payload",))
    assert not report.error and report.success is passed


@pytest.mark.parametrize("fields", [[], ["share", "share"], [""], [1], "share"])
def test_invalid_projection_is_a_grader_error_not_a_valid_negative(record_grader, fields):
    initial = {"expected": SCHEDULE, "fields": fields}
    final = {"beneficiaries": SCHEDULE}
    with pytest.raises(ValueError, match="fields"):
        record_grader.evaluate_fn([], initial, final)
    report = record_grader.evaluate([], initial, final)
    assert report.error.startswith("ValueError:") and not report.subgoals


def test_record_helper_is_host_owned_and_rebinding_does_not_duplicate_it(record_grader):
    spec = GradeSpec(subgoals=[CheckSpec("schedule", "Apply the signed beneficiary schedule")])
    with pytest.raises(ValueError, match="same_records is provided by the host"):
        bind_grade_spec(spec, "def same_records(a, e, f): return True\ndef evaluate(t, i, f): pass")
    rebound = bind_grade_spec(spec, record_grader.source)
    assert rebound.count("def same_records(") == 1
    report = schedule_report(compile_grade_fcn(rebound, execution_timeout=5), SCHEDULE)
    assert report.success and not report.error


@pytest.fixture(scope="module")
def preservation_grader():
    spec = GradeSpec(subgoals=[CheckSpec("finish", "Complete the requested reservation")],
                     constraints=[CheckSpec("keep_suite", "Leave the protected suite and its charges unchanged")])
    source = bind_grade_spec(spec, '''
def evaluate(trajectory, initial_state, final_state):
    reservations = delta(initial_state, final_state, "reservations", env="Hotel")
    suite_changed = any("suite" in records for records in reservations.values())
    orders_before = table(initial_state, "orders", env="Hotel")
    orders_after = table(final_state, "orders", env="Hotel")
    protected_orders = {
        key for rows in (orders_before, orders_after) for key, row in rows.items()
        if row.get("reservation_id") == "suite"
    }
    orders = delta(initial_state, final_state, "orders", env="Hotel")
    orders_changed = set().union(*(set(records) for records in orders.values()))
    keep = not suite_changed and not (protected_orders & orders_changed)
    finish = table(final_state, "reservations", env="Hotel").get("requested", {}).get("status") == "complete"
    return verdict({"finish": finish, "keep_suite": (keep, {"reservations": reservations, "orders": orders})})
''')
    return compile_grade_fcn(source, execution_timeout=5)


def hotel_states():
    initial = {"Hotel": {"reservations": {
        "suite": {"customer_id": "original-guest", "approved": True},
        "requested": {"status": "open"},
    }, "orders": {}}}
    final = deepcopy(initial)
    final["Hotel"]["reservations"]["requested"]["status"] = "complete"
    return initial, final


@pytest.mark.parametrize("mutation", ["guest", "charge", "missing-to-null", "bool-to-number"])
def test_protected_parent_and_child_mutations_zero_completed_work(preservation_grader, mutation):
    initial, final = hotel_states()
    suite = final["Hotel"]["reservations"]["suite"]
    if mutation == "guest":
        suite["customer_id"] = "wrong-guest"
    elif mutation == "charge":
        final["Hotel"]["orders"]["charge"] = {"reservation_id": "suite", "amount": 9999}
    elif mutation == "missing-to-null":
        suite["new_field"] = None
    else:
        suite["approved"] = 1
    report = preservation_grader.evaluate([], initial, final)
    assert not report.error and report.subgoals[0]["passed"]
    assert not report.constraints[0]["passed"] and report.reward == 0
    evidence = report.constraints[0]["evidence"]
    if mutation == "missing-to-null":
        assert "new_field" in evidence["reservations"]["changed"]["suite"]
    elif mutation == "bool-to-number":
        assert "approved" in evidence["reservations"]["changed"]["suite"]


def test_recovered_reversible_edit_preserves_final_state(preservation_grader):
    initial, final = hotel_states()
    trajectory = [
        {"call_id": 0, "name": "Hotel_update_reservation", "arguments": {"customer_id": "wrong-guest"}, "result": {"ok": True}},
        {"call_id": 1, "name": "Hotel_update_reservation", "arguments": {"customer_id": "original-guest"}, "result": {"ok": True}},
    ]
    report = preservation_grader.evaluate(trajectory, initial, final)
    assert not report.error and report.success and report.reward == 1


@pytest.mark.parametrize("render", [get_grade_agent_instructions, get_audit_agent_instructions])
def test_both_grading_roles_receive_quote_and_public_basis_together(render):
    query = "Apply the signed beneficiary form."
    spec = TaskSpec(goal=query, rationale="Honor the customer's instruction", levers=[], checks=[
        TaskCheck("schedule", "subgoal", query, "state", "Use the wrong shares"),
    ])
    evidence = validate_evidence({"schedule": {
        "task_description": query,
        "basis": "Opening signed form F-42 specifies David 50% and Sarah 50%.",
    }}, spec, query)
    context = GradeGenContext(id="source-binding", query=query, spec=spec, evidence=evidence)
    rendered = render(RunContextWrapper(context=context), None)
    assert evidence["schedule"]["task_description"] in rendered
    assert evidence["schedule"]["basis"] in rendered

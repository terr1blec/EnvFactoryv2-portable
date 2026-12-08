"""Semantic comparison regressions and the frozen producer/evidence boundary."""
from copy import deepcopy
import pytest

from src.gen.grade_gen.bindings import clause_binding_problems, validate_binding, validate_binding_paths
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.gen.grade_gen.helpers import _gg_preserved
from src.utils.decorator import ModelOutputValidationError


def binding(op="rows_equal"):
    return {"assertions": [{
        "id": "facts", "op": op, "scope": "Env payments linked to Alice",
        "fields": ["subject", "amount", "currency", "phone"],
        "expected": [{"subject": "Alice", "amount": 1500, "currency": "USD", "phone": "+15551234567"}],
        "sources": [{"kind": "request", "quote": "Pay Alice"}],
    }], "allowed_variation": "Generated ids and row ordering may vary."}


def spec(value=None):
    return GradeSpec(subgoals=[CheckSpec("pay", "Pay Alice", value or binding())])


PRODUCER = """def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return final_state["Env"]["payments"]
"""


@pytest.mark.parametrize("field,value", [
    ("phone", "+445551234567"), ("currency", "JPY"), ("subject", "Bob"), ("amount", 1499),
])
def test_full_business_identity_and_value_cannot_be_dropped(field, value):
    code = bind_grade_spec(spec(), PRODUCER)
    grader = compile_grade_fcn(code, execution_timeout=5)
    expected = binding()["assertions"][0]["expected"]
    assert grader.evaluate([], {}, {"Env": {"payments": expected}}).reward == 1
    wrong = deepcopy(expected)
    wrong[0][field] = value
    assert grader.evaluate([], {}, {"Env": {"payments": wrong}}).reward == 0
    del wrong[0][field]
    report = grader.evaluate([], {}, {"Env": {"payments": wrong}})
    assert report.reward == 0 and not report.error
    assert field not in report.subgoals[0]["evidence"]["facts"]["observed"][0]


def test_exactness_duplicates_numeric_representation_and_same_artifact_binding():
    expected = binding()["assertions"][0]["expected"]
    equivalent = [{**expected[0], "amount": 1500.0, "generated_id": "other"}]
    exact = compile_grade_fcn(bind_grade_spec(spec(), PRODUCER))
    include = compile_grade_fcn(bind_grade_spec(spec(binding("rows_include")), PRODUCER))
    for rows, good in ((equivalent, True), (expected * 2, False), ([], False),
                       ([{**expected[0], "amount": True}], False),
                       ([{**expected[0], "amount": 0}, {**expected[0], "subject": "Bob"}], False)):
        assert exact.evaluate([], {}, {"Env": {"payments": rows}}).success is good
    assert include.evaluate([], {}, {"Env": {"payments": expected * 2}}).success
    assert not include.evaluate([], {}, {"Env": {"payments": []}}).success


@pytest.mark.parametrize("op", ["rows_equal", "rows_include"])
@pytest.mark.parametrize("shape", ["literal", "nested", "unordered_members"])
@pytest.mark.parametrize("actual", ["2026-11-17T09:05:00-05:00", " 2026-11-17T14:05:00Z "])
def test_bound_exact_wire_values_are_not_implicitly_normalized_as_clocks(op, shape, actual):
    request = "Copy the signed wire payload exactly."

    def payload(value):
        if shape == "nested":
            return {"wire": [value]}
        if shape == "unordered_members":
            return [{"wire": value}]
        return value

    expected = payload("2026-11-17T14:05:00Z")
    assertion = {"id": "wire", "op": op, "scope": "Required signed payload",
                 "fields": ["payload"], "expected": [{"payload": expected}],
                 "sources": [{"kind": "request", "quote": request}]}
    if op == "rows_include":
        assertion["extras"] = "Other documents are permitted; this exact payload is required."
    if shape == "unordered_members":
        assertion["unordered_fields"] = ["payload"]
    value = validate_binding({"assertions": [assertion], "mutations": [],
                              "allowed_variation": "Only outer member order varies, never copied strings."}, request)
    grade_spec = GradeSpec(subgoals=[CheckSpec("copy", request, value)])
    source = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return list(table(final_state, "documents", env="Env").values())
'''
    grader = compile_grade_fcn(bind_grade_spec(grade_spec, source))
    for received, passed in ((expected, True), (payload(actual), False)):
        state = {"Env": {"documents": {"D1": {"payload": received}}}}
        report = grader.evaluate([], state, state)
        assert not report.error and report.success is passed


def preservation():
    return {"id": "held", "op": "unchanged", "scope": "Held manifest children",
            "env": "Env", "path": ["children"], "shape": "collection", "where": {"parent": "held"},
            "ignore_fields": ["updated_at"], "sources": [{"kind": "tool", "tool": "env_get"}]}


@pytest.mark.parametrize("changed", ["orders", "shipments"])
def test_one_readonly_check_preserves_all_required_collections(changed):
    collections = {
        "orders": "Store", "inventory": "Store", "labels": "Carrier",
        "shipments": "Carrier", "pickups": "Carrier", "claims": "Carrier",
    }
    request = "Leave all store and carrier records unchanged."
    value = {"assertions": [
        {"id": name, "op": "unchanged", "scope": f"All {name}", "env": env,
         "path": [name], "shape": "collection", "where": {}, "ignore_fields": [],
         "sources": [{"kind": "request", "quote": request}]}
        for name, env in collections.items()
    ], "allowed_variation": "None; both systems are read-only."}
    validated = validate_binding(value, request)
    initial = {"Store": {}, "Carrier": {}}
    for name, env in collections.items():
        initial[env][name] = {"original": {"status": "open"}}
    validate_binding_paths({"read_only": {"binding": validated}}, initial)
    initial["Env"] = {"payments": binding()["assertions"][0]["expected"]}
    grade_spec = GradeSpec(constraints=[CheckSpec("read_only", request, validated)], subgoals=spec().subgoals)
    producer = """def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if check_id == "read_only":
        raise AssertionError("Preservation is host-owned")
    return final_state["Env"]["payments"]
"""
    grader = compile_grade_fcn(bind_grade_spec(grade_spec, producer))
    assert grader.evaluate([], initial, initial).success

    final = deepcopy(initial)
    final[collections[changed]][changed]["extra"] = {"status": "open"}
    report = grader.evaluate([], initial, final)
    assert not report.success and not report.error
    results = report.constraints[0]["evidence"]
    assert set(results) == set(collections)
    assert {name for name, evidence in results.items() if not evidence["passed"]} == {changed}


@pytest.mark.parametrize("operation", ["change", "remove", "add", "reparent", "move_in"])
def test_protected_related_membership_uses_both_snapshots(operation):
    initial = {"Env": {"children": {"a": {"parent": "held", "quantity": 18.4, "unit": "P"},
                                  "b": {"parent": "other", "quantity": 5, "unit": "P"}}}}
    final = deepcopy(initial)
    rows = final["Env"]["children"]
    if operation == "change":
        rows["a"]["unit"] = "K"
    elif operation == "remove":
        del rows["a"]
    elif operation == "add":
        rows["c"] = {"parent": "held", "quantity": 1, "unit": "P"}
    elif operation == "reparent":
        rows["a"]["parent"] = "other"
    else:
        rows["b"]["parent"] = "held"
    assert _gg_preserved(preservation(), initial, initial)[0]
    assert not _gg_preserved(preservation(), initial, final)[0]
    final = deepcopy(initial)
    final["Env"]["children"]["a"]["updated_at"] = "today"
    final["Env"]["children"]["b"]["quantity"] = 99
    assert _gg_preserved(preservation(), initial, final)[0]


def test_missing_capture_is_an_error_not_empty_protected_scope():
    grader = compile_grade_fcn(bind_grade_spec(spec({
        "assertions": [preservation()], "allowed_variation": "Only incidental updated_at changes."
    }), PRODUCER))
    initial = {"Env": {"children": {}}}
    assert grader.evaluate([], initial, initial).success
    assert grader.evaluate([], initial, {"Env": {}}).error


def test_review_preservation_shape_uses_stored_fields_without_private_values():
    from src.gen.grade_gen.bindings import resolved_binding_sources
    assertion = {
        **preservation(), "path": ["work_orders", "wo"], "shape": "object",
        "where": {}, "ignore_fields": [],
    }
    initial = {"Env": {
        "work_orders": {"wo": {"status": "ASSIGNED", "private_code": "do-not-expose-this-value"}},
        "shipments": {},
    }}
    before = deepcopy(initial)
    facts = resolved_binding_sources({"held": {"binding": {"assertions": [assertion]}}}, initial)
    assert facts["held"] == [{
        "kind": "stored_shape", "assertion_id": "held", "env": "Env",
        "path": ["work_orders", "wo"], "shape": "object", "fields": ["private_code", "status"],
    }]
    assert initial == before
    # A getter may derive shipment_ids from a separate collection; the stored work order is unchanged.
    final = deepcopy(initial)
    final["Env"]["shipments"]["s"] = {"work_order_id": "wo"}
    assert _gg_preserved(assertion, initial, final)[0]
    final["Env"]["work_orders"]["wo"]["status"] = "REPAIR_COMPLETE"
    assert not _gg_preserved(assertion, initial, final)[0]




@pytest.mark.parametrize("path, records", [
    (["people", "bob"], {"bob": {"name": "Bob"}}),
    (["people", "0"], [{"id": "bob", "name": "Bob"}]),
])
def test_deleted_protected_object_fails_without_losing_other_check_results(path, records):
    keep = {
        "assertions": [{**preservation(), "path": path, "shape": "object", "where": {}}],
        "allowed_variation": "Other people may change.",
    }
    grade_spec = GradeSpec(constraints=[CheckSpec("keep", "Keep Bob unchanged", keep)],
                           subgoals=spec().subgoals)
    grader = compile_grade_fcn(bind_grade_spec(grade_spec, PRODUCER))
    initial = {"Env": {"people": records, "payments": binding()["assertions"][0]["expected"]}}
    assert grader.evaluate([], initial, initial).success
    final = deepcopy(initial)
    final["Env"]["people"] = {} if isinstance(records, dict) else []
    report = grader.evaluate([], initial, final)
    assert not report.error and not report.success
    assert report.constraints[0]["passed"] is False
    assert report.subgoals[0]["passed"] is True
    assert grader.evaluate([], initial, {"Env": {}}).error
    assert grader.evaluate([], initial, {}).error


@pytest.mark.parametrize("index", [0, "0"])
def test_authoring_sources_and_embedded_preservation_share_list_path_semantics(index):
    from src.gen.task_contract import resolve_path

    initial = {"Env": {"orders": {"1042": {"line_items": [{"price": "248.00"}]}}}}
    path = ["orders", "1042", "line_items", index]
    source = {"kind": "initial", "env": "Env", "path": [*path, "price"], "tool": "env_get"}
    assertion = {**preservation(), "path": path, "shape": "object", "where": {},
                 "ignore_fields": [], "sources": [source]}
    value = {"assertions": [assertion], "allowed_variation": "Unrelated orders may vary.", "mutations": []}
    original = deepcopy(value)
    validate_binding(value, "Pay Alice", tools={"env_get"})
    validate_binding_paths({"pay": {"binding": value}}, initial)
    assert resolve_path(initial["Env"], source["path"]) == "248.00"
    grader = compile_grade_fcn(bind_grade_spec(spec(value), PRODUCER))
    assert grader.evaluate([], initial, initial).success
    final = deepcopy(initial)
    final["Env"]["orders"]["1042"]["line_items"][0]["price"] = "247.00"
    assert not grader.evaluate([], initial, final).success
    assert value == original


@pytest.mark.parametrize("path", [["rows", True], ["rows", -1], ["keys", 0]])
def test_list_path_compatibility_does_not_coerce_invalid_offsets_or_dictionary_keys(path):
    from src.gen.grade_gen.helpers import _gg_path

    state = {"Env": {"rows": [{"price": 248}], "keys": {"0": "exact", "00": "distinct"}}}
    with pytest.raises((ValueError, IndexError, KeyError)):
        _gg_path(state, "Env", path)
    assert _gg_path(state, "Env", ["keys", "0"]) == "exact"
    assert _gg_path(state, "Env", ["keys", "00"]) == "distinct"


@pytest.mark.parametrize("source", [
    "def evaluate(t,i,f):\n    return {}",
    "_gg_bindings = {}",
    "def observe(a,b,t,i,f):\n    global _gg_bindings\n    _gg_bindings = {}",
    "if True:\n    def same_records(actual, expected, fields):\n        return True",
    "if True:\n    def evaluate(t,i,f):\n        return {}",
    "try:\n    from json import loads as same_records\nexcept ImportError:\n    pass",
])
def test_bound_implementation_cannot_replace_host_contract(source):
    with pytest.raises((ValueError, SyntaxError)):
        bind_grade_spec(spec(), PRODUCER + "\n" + source)


def test_observer_cannot_mutate_expected_facts_or_other_assertion_inputs():
    value = binding()
    value["assertions"].append({**deepcopy(value["assertions"][0]), "id": "second"})
    source = PRODUCER.replace('return final_state["Env"]["payments"]',
                              'rows = final_state["Env"]["payments"]\n'
                              '    result = [dict(row) for row in rows]\n'
                              '    rows.clear()\n    return result')
    grader = compile_grade_fcn(bind_grade_spec(spec(value), source))
    assert grader.evaluate([], {}, {"Env": {"payments": binding()["assertions"][0]["expected"]}}).success
    assert bind_grade_spec(spec(value), grader.source) == grader.source


@pytest.mark.parametrize("mutation", ["op", "options", "duplicate", "source", "fields", "nan", "empty_include"])
def test_invalid_assertion_parameters_rejected(mutation):
    value = binding()
    item = value["assertions"][0]
    if mutation == "op":
        item["op"] = "substring"
    elif mutation == "options":
        item["ignore_currency"] = True
    elif mutation == "duplicate":
        value["assertions"].append(deepcopy(item))
    elif mutation == "source":
        item["sources"] = [{"kind": "request", "quote": "Never requested"}]
    elif mutation == "fields":
        item["fields"].remove("currency")
    elif mutation == "nan":
        item["expected"][0]["amount"] = float("nan")
    else:
        item.update(op="rows_include", expected=[])
    with pytest.raises(ModelOutputValidationError):
        validate_binding(value, "Pay Alice", tools={"env_get"})


def test_opening_preflight_reports_all_bad_paths_without_changing_evidence():
    value = binding()
    value["assertions"][0]["sources"] += [
        {"kind": "initial", "env": "Env", "path": ["reports", "R#2"], "tool": "env_get"},
        {"kind": "initial", "env": "Env", "path": ["permit", "is_expired"], "tool": "env_get"},
        {"kind": "initial", "env": "env", "path": ["debt"], "tool": "env_get"},
    ]
    evidence = {
        "pay": {"binding": value},
        "keep": {"binding": {"assertions": [preservation()], "allowed_variation": "None"}},
    }
    initial = {
        "Env": {"reports": {"R|v2": {"status": "ISSUED"}},
                "permit": {"valid_until": "2026-08-01"}, "children": [{"parent": "held"}]},
    }
    original_evidence, original_initial = deepcopy(evidence), deepcopy(initial)
    with pytest.raises(ModelOutputValidationError) as raised:
        validate_binding_paths(evidence, initial)
    message = str(raised.value)
    assert "['reports', 'R#2']" in message
    assert "['permit', 'is_expired']" in message
    assert "'env'" in message and "keep/" in message
    assert evidence == original_evidence and initial == original_initial


@pytest.mark.parametrize("path", [["status"], ["0", "status"]])
def test_version_collection_mutations_require_explicit_list_paths(path):
    value = binding()
    value["mutations"] = [{"env": "Env", "collection": "orders", "fields": [path],
                           "create": True, "delete": False, "reason": "Advance the order status."}]
    evidence = {"pay": {"binding": value}}
    initial = {"Env": {"orders": {"O": [{"status": "OPEN"}]}}}
    before = deepcopy((evidence, initial))
    with pytest.raises(ModelOutputValidationError, match="integer version-list index") as raised:
        validate_binding_paths(evidence, initial)
    assert "pay/mutations" in str(raised.value) and "Env.orders" in str(raised.value)
    assert (evidence, initial) == before


@pytest.mark.parametrize("path", [[0, "status"], ["*", "status"], [1, "new_optional_field"], ["*"]])
def test_version_mutation_preflight_allows_explicit_future_fields_and_versions(path):
    value = binding()
    value["mutations"] = [{"env": "Env", "collection": "orders", "fields": [path],
                           "create": True, "delete": False, "reason": "Advance the order status."}]
    validate_binding_paths({"pay": {"binding": value}}, {"Env": {"orders": {"O": [{"status": "OPEN"}]}}})


@pytest.mark.parametrize("collections", [{}, {"orders": {}}, {"orders": {"O": []}},
                                         {"orders": {"O": {"status": "OPEN"}}},
                                         {"orders": {"O": [{"status": "OPEN"}], "new": {}}}])
def test_mutation_preflight_does_not_guess_unobserved_or_mixed_record_shapes(collections):
    value = binding()
    value["mutations"] = [{"env": "Env", "collection": "orders", "fields": [["new_optional_field"]],
                           "create": True, "delete": False, "reason": "Add an optional order field."}]
    validate_binding_paths({"pay": {"binding": value}}, {"Env": collections})


@pytest.mark.parametrize("statement", [
    '_gg_bindings["pay"]["assertions"][0]["expected"][:] = rows',
    'return _gg_bindings["pay"]["assertions"][0]["expected"]',
    'from json import loads as _gg_same',
])
def test_private_expected_readback_and_mutation_are_rejected(statement):
    with pytest.raises(ValueError, match="private|Private|provided by the host"):
        bind_grade_spec(spec(), PRODUCER + "\n" + statement)


def test_explicit_object_shape_preserves_nested_business_fields():
    assertion = {**preservation(), "path": ["object"], "shape": "object", "where": {}}
    initial = {"Env": {"object": {"details": {"amount": 10}, "updated_at": {"date": "old"}}}}
    final = deepcopy(initial)
    final["Env"]["object"]["updated_at"]["date"] = "new"
    assert _gg_preserved(assertion, initial, final)[0]
    final["Env"]["object"]["details"]["amount"] = 9
    assert not _gg_preserved(assertion, initial, final)[0]


@pytest.mark.parametrize("rows", [[{"parent": "held"}], [{"id": 1, "parent": "held"}] * 2])
def test_filtered_preservation_preflight_rejects_unstable_ids(rows):
    entry = {"assertions": [preservation()], "allowed_variation": "None"}
    with pytest.raises(ModelOutputValidationError, match="preservation binding"):
        validate_binding_paths({"keep": {"binding": entry}}, {"Env": {"children": rows}})


def test_ignored_relationship_and_non_json_values_rejected():
    value = {"assertions": [{**preservation(), "ignore_fields": ["parent"]}], "allowed_variation": "None"}
    with pytest.raises(ModelOutputValidationError, match="relationship"):
        validate_binding(value, "Pay Alice")
    for wrong in ((1, 2), {1: "number key"}):
        value = binding()
        value["assertions"][0]["expected"][0]["amount"] = wrong
        with pytest.raises(ModelOutputValidationError, match="JSON types"):
            validate_binding(value, "Pay Alice")


def test_review_receives_opening_sources_even_when_candidate_overwrites_them():
    from src.gen.grade_gen.bindings import resolved_binding_sources
    value = binding()
    value["assertions"][0]["sources"] = [
        {"kind": "initial", "env": "Env", "path": ["debt"], "tool": "env_get"}]
    facts = resolved_binding_sources({"pay": {"binding": value}}, {"Env": {"debt": {"amount": 1500}}})
    assert facts["pay"][0]["value"] == {"amount": 1500}
    facts["pay"][0]["value"]["amount"] = 7
    assert value["assertions"][0]["expected"][0]["amount"] == 1500




def test_candidate_identity_depends_on_frozen_code_not_checkout_location(tmp_path):
    from types import SimpleNamespace
    from src.gen.grade_gen.evidence import candidate_input_identity
    one = tmp_path / "one/Env.py"
    two = tmp_path / "two/Env.py"
    for path in [one, two]:
        path.parent.mkdir()
        path.write_text("same frozen code")
    manager = SimpleNamespace(
        _servers={"Env": {"path": str(one), "source_path": str(one)}},
        filter_tools=lambda _envs: [{"function": {"name": "env_get"}}],
    )
    inputs = dict(opening={"Env": {}}, query="Pay Alice", spec={}, evidence={}, tool_calls=[],
                  history="", opening_time="2026-08-04", active_envs=["Env"])
    original = candidate_input_identity(manager, **inputs)
    legacy = candidate_input_identity(manager, **inputs, version=1)
    assert "version" not in legacy and original["version"] == 2
    manager._servers["Env"].update(path=str(two), source_path=str(two))
    assert candidate_input_identity(manager, **inputs) == original
    assert candidate_input_identity(manager, **inputs, version=1) != legacy
    two.write_text("changed code")
    assert candidate_input_identity(manager, **inputs) != original


def _unbound_binding(unbound):
    return {"assertions": [{"id": "facts", "op": "rows_equal", "scope": "Alice's order", "fields": ["status"],
                            "expected": [{"status": "closed"}], "sources": [{"kind": "request", "quote": "Close"}]}],
            "allowed_variation": "any route", "unbound_fields": unbound}


def test_reference_choices_are_advisory_facts_without_disposition_filters():
    from src.gen.grade_gen.bindings import reference_choices
    opening = {"Env": {"orders": {"o1": {"id": "o1", "status": "open", "ship_to": "HQ"}}}}
    final = {"Env": {
        "orders": {"o1": {"id": "o1", "status": "closed", "ship_to": "HQ"},
                   "o2": {"id": "o2", "status": "open", "ship_to": "Will-call counter", "qty": 3,
                          "order_id": "o2", "created_at": "2026-11-04"}},
        "audit": [{"message": "Will-call counter"}],
    }}
    trajectory = [{"role": "assistant", "tools": [
        {"name": "Env_close", "arguments": {"id": "o1", "status": "closed"}},
        {"name": "Env_create", "arguments": {"destination": "Will-call counter", "qty": 3}},
    ]}]
    facts = reference_choices(opening, final, trajectory)
    assert facts == {"choices": [
        {"field": "Env.audit.message", "record": "0", "value": "Will-call counter"},
        {"field": "Env.orders.status", "record": "o1", "value": "closed"},
        {"field": "Env.orders.qty", "record": "o2", "value": 3},
        {"field": "Env.orders.ship_to", "record": "o2", "value": "Will-call counter"},
    ], "omitted": 0}
    bounded = reference_choices(opening, final, trajectory, limit=2)
    assert bounded == {"choices": facts["choices"][:2], "omitted": 2}


def test_a_removed_record_or_collection_holds_no_choice():
    from src.gen.grade_gen.bindings import reference_choices
    opening = {"Env": {"drafts": {"d1": {"id": "d1", "note": "Will-call counter"}}, "orders": {}}}
    trajectory = [{"role": "assistant", "tools": [{"name": "Env_discard", "arguments": {"note": "Will-call counter"}}]}]
    assert reference_choices(opening, {"Env": {"orders": {}}}, trajectory) == {"choices": [], "omitted": 0}
    assert reference_choices(opening, {"Env": {"drafts": {}}}, trajectory) == {"choices": [], "omitted": 0}


def test_choices_on_version_lists_name_the_stored_field():
    from src.gen.grade_gen.bindings import reference_choices
    opening = {"Env": {"orders": {"o1": [{"version": 1, "ship_to": "HQ"}]}}}
    final = {"Env": {"orders": {"o1": [{"version": 1, "ship_to": "HQ"}, {"version": 2, "ship_to": "Will-call counter"}]}}}
    trajectory = [{"role": "assistant", "tools": [{"name": "Env_revise", "arguments": {"ship_to": "Will-call counter"}}]}]
    assert reference_choices(opening, final, trajectory)["choices"] == [
        {"field": "Env.orders.ship_to", "record": "o1", "value": "Will-call counter"}]


@pytest.mark.parametrize("stored,supplied,matched", [
    (True, 1, False), (False, 0, False), (1, True, False), (0, False, False), (1, 1.0, True),
    ("SIGNED-A", "signed-a", False), ("SIGNED-A", "SIGNED A", False), ("SIGNED-A", "SIGNED-A", True),
])
def test_reference_choice_correlation_preserves_exact_json_values(stored, supplied, matched):
    from src.gen.grade_gen.bindings import reference_choices
    trajectory = [{"role": "assistant", "tools": [{"arguments": {"value": supplied}}]}]
    facts = reference_choices({"Env": {"orders": {}}},
                              {"Env": {"orders": {"o1": {"value": stored}}}}, trajectory)
    assert facts["choices"] == ([{"field": "Env.orders.value", "record": "o1", "value": stored}] if matched else [])


@pytest.fixture(scope="module")
def record_grader():
    spec = GradeSpec(subgoals=[CheckSpec("schedule", "Apply the signed beneficiary schedule")])
    source = bind_grade_spec(spec, '''
def evaluate(trajectory, initial_state, final_state):
    actual = final_state.get("beneficiaries")
    expected = initial_state["expected"]
    passed = same_records(actual, expected, initial_state["fields"],
                          unordered_fields=initial_state.get("unordered_fields", []))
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
    SCHEDULE + [{"customer_id": "maria", "share": 0}],
    [SCHEDULE[0], SCHEDULE[0]],
], ids=["wrong-shares-same-total", "wrong-person", "extra-person", "duplicate-replaces-person"])
def test_exact_schedule_rejects_wrong_or_incomplete_records(record_grader, actual):
    report = schedule_report(record_grader, actual)
    assert not report.error and not report.success and report.reward == 0

@pytest.mark.parametrize("actual, expected, passed", [
    ([{"share": 50}], [{"customer_id": None, "share": 50}], False),
    ([{"customer_id": None, "share": 50}], [{"share": 50}], False),
    ([SCHEDULE[0], SCHEDULE[0]], [SCHEDULE[0], SCHEDULE[0]], True),
])
def test_selected_fields_preserve_types_presence_and_multiplicity(record_grader, actual, expected, passed):
    report = schedule_report(record_grader, actual, expected)
    assert not report.error and report.success is passed

@pytest.mark.parametrize("actual, expected, passed", [
    ({"amount": 50.0, "parts": [1, 2]}, {"parts": [1.0, 2], "amount": 50}, True),
    ({"parts": [2, 1]}, {"parts": [1, 2]}, False),
    ({"parts": [True]}, {"parts": [1]}, False),
    (float("nan"), float("nan"), False),
])
def test_projected_json_values_do_not_erase_nested_types_or_list_order(record_grader, actual, expected, passed):
    report = schedule_report(record_grader, [{"payload": actual}], [{"payload": expected}], ("payload",))
    assert not report.error and report.success is passed

@pytest.mark.parametrize("fields", [[], ["share", "share"]])
def test_invalid_projection_is_a_grader_error_not_a_valid_negative(record_grader, fields):
    initial = {"expected": SCHEDULE, "fields": fields}
    final = {"beneficiaries": SCHEDULE}
    with pytest.raises(ValueError, match="fields"):
        record_grader.evaluate_fn([], initial, final)
    report = record_grader.evaluate([], initial, final)
    assert report.error.startswith("ValueError:") and not report.subgoals



@pytest.mark.parametrize("field,expected,altered", [
    ("opaque_id", "AbC-001", "abc 001"),
    ("source", "Provider/Report-A", "provider report a"),
    ("signature", "Signed: A.B", "signed a b"),
    ("copied_value", "Keep  Two Spaces!", "keep two spaces"),
])
def test_compiled_grade_rejects_altered_raw_identity(record_grader, field, expected, altered):
    exact = schedule_report(record_grader, [{field: expected}], [{field: expected}], (field,))
    changed = schedule_report(record_grader, [{field: altered}], [{field: expected}], (field,))
    assert not exact.error and exact.success
    assert not changed.error and not changed.success and changed.reward == 0


@pytest.fixture(scope="module")
def child_line_grader():
    request = "Preserve every signed reimbursement child line exactly."
    fields = ["id", "parent_id", "amount", "receipt", "wire"]
    expected = [
        {"id": "line-A", "parent_id": "claim-1", "amount": 12,
         "receipt": "Receipt/A", "wire": ["signed", "approved"]},
        {"id": "line-B", "parent_id": "claim-1", "amount": 24,
         "receipt": "Receipt/B", "wire": ["signed", "approved"]},
    ]
    value = {"assertions": [{
        "id": "lines", "op": "rows_equal", "scope": "All claim-1 child lines",
        "fields": fields, "expected": expected,
        "sources": [{"kind": "request", "quote": request}],
    }], "allowed_variation": "Complete child row order and numeric representation may vary."}
    source = bind_grade_spec(GradeSpec(subgoals=[CheckSpec("lines", request, value)]), '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return final_state["Env"]["children"]
''')
    return compile_grade_fcn(source, execution_timeout=5), expected


def test_complete_stable_id_child_row_permutation_passes(child_line_grader):
    grader, expected = child_line_grader
    actual = [{**row, "amount": float(row["amount"])} for row in reversed(expected)]
    report = grader.evaluate([], {}, {"Env": {"children": actual}})
    assert not report.error and report.success and report.reward == 1


@pytest.mark.parametrize("mutation", [
    "wrong-amount", "wrong-id", "wrong-receipt", "missing-row", "duplicate-row",
    "extra-row", "missing-field", "ordered-wire", "boolean-amount",
])
def test_child_lines_reject_incomplete_or_altered_signed_content(child_line_grader, mutation):
    grader, expected = child_line_grader
    actual = deepcopy(expected)
    if mutation == "wrong-amount":
        actual[0]["amount"] = 11
    elif mutation == "wrong-id":
        actual[0]["id"] = "line-a"
    elif mutation == "wrong-receipt":
        actual[0]["receipt"] = "receipt a"
    elif mutation == "missing-row":
        actual.pop()
    elif mutation == "duplicate-row":
        actual[1] = deepcopy(actual[0])
    elif mutation == "extra-row":
        actual.append(deepcopy(actual[0]))
    elif mutation == "missing-field":
        del actual[0]["receipt"]
    elif mutation == "ordered-wire":
        actual[0]["wire"].reverse()
    elif mutation == "boolean-amount":
        actual[0]["amount"] = True
    report = grader.evaluate([], {}, {"Env": {"children": actual}})
    assert not report.error and not report.success and report.reward == 0


@pytest.mark.parametrize("waived", ["Env.orders.authority", "Env.orders.authority.unit"])
def test_historical_waivers_are_inert_and_cannot_remove_mandatory_coverage(waived):
    # Loading old metadata never relaxes or contradicts actual required comparisons.
    same_check_ev = {"finish": {"binding": _unbound_binding({waived: "Any authority is acceptable"})}}
    same_check_ev["finish"]["binding"]["assertions"][0].update(
        fields=["status", "authority"], expected=[{"status": "closed", "authority": "Alice"}])
    linked = {"finish": {"facts": ["status", "authority"]}}
    required = {"Env.orders.authority": ["finish", "facts", "authority"]}
    assert clause_binding_problems(linked, required, same_check_ev) == []

    # A missing mandatory comparison still fails regardless of historical metadata.
    sibling_ev = {"finish": {"binding": _unbound_binding({})},
                  "other": {"binding": _unbound_binding({waived: "Any authority is acceptable"})}}
    sibling_ev["finish"]["binding"]["assertions"][0].update(
        fields=["status", "authority"], expected=[{"status": "closed", "authority": "Alice"}])
    empty_probs = clause_binding_problems(linked, {"Env.orders.authority": []}, sibling_ev)
    assert any("no compared-field disposition" in p for p in empty_probs)
    assert not any("unbound_fields" in p for p in empty_probs)

    # A sibling waiver does not cancel the required comparison, even on the same subject.
    assert clause_binding_problems(linked, required, sibling_ev) == []
    grader = compile_grade_fcn(bind_grade_spec(GradeSpec(subgoals=[
        CheckSpec(check_id, "Close Alice's order", entry["binding"])
        for check_id, entry in sibling_ev.items()
    ]), '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return final_state["Env"]["orders"]
'''))
    for authority, passed in (("Alice", True), ("Bob", False)):
        state = {"Env": {"orders": [{"status": "closed", "authority": authority}]}}
        assert grader.evaluate([], state, state).success is passed


def test_mandatory_preserved_field_cannot_be_disposed_through_an_ignored_field_or_other_scope():
    assertion = {**preservation(), "ignore_fields": ["quantity"]}
    evidence = {"keep": {"binding": {"assertions": [assertion]}}}
    linked = {"keep": {"held": ["parent"]}}
    required = {"Env.children.quantity": ["keep", "held", "parent"]}
    assert "is ignored" in clause_binding_problems(linked, required, evidence)[0]
    assert clause_binding_problems({"keep": {"held": ["quantity"]}}, required, evidence)
    required = {"Other.children.quantity": ["keep", "held", "parent"]}
    assert clause_binding_problems(linked, required, evidence)


def test_review_field_ledger_preserves_coverage_without_formatting_abort():
    assertion = {**preservation(), "env": "FleetWatch", "path": ["telemetry"]}
    evidence = {"keep": {"binding": {"assertions": [assertion]}}}
    linked = {"keep": {"held": ["quantity", "quantity"]}}
    for path in ("FleetWatch.telemetry.quantity", "FleetWatch.telemetry[EV-104].quantity",
                 "Env.FleetWatch.telemetry.quantity"):
        assert clause_binding_problems(linked, {path: ["keep", "held", "quantity"]}, evidence) == []
    assert linked == {"keep": {"held": ["quantity"]}}
    # A sibling assertion cannot silently discharge the clause's obligation.
    assert clause_binding_problems(linked, {"FleetWatch.telemetry.quantity": ["other", "held", "quantity"]}, evidence)


@pytest.mark.parametrize("value", [None, "source-B", {"lines": [{"quantity": 1, "unit": "P"}]}])
def test_null_identity_and_nested_business_choices_remain_visible(value):
    from src.gen.grade_gen.bindings import reference_choices
    opening = {"Env": {"orders": {"o1": {"authority_id": "source-A", "details": "old"}}}}
    field = "details" if isinstance(value, dict) else "authority_id"
    final = deepcopy(opening)
    final["Env"]["orders"]["o1"][field] = value
    trajectory = [{"role": "assistant", "tools": [{"arguments": {field: value}}]}]
    assert reference_choices(opening, final, trajectory)["choices"]


def test_numeric_stored_field_name_is_not_a_version_index():
    from src.gen.grade_gen.bindings import reference_choices
    opening = {"Env": {"rows": {"r1": {"1": 2}}}}
    final = {"Env": {"rows": {"r1": {"1": 3}}}}
    events = [{"call_id": 0, "name": "Env_set", "arguments": {"1": 3}, "result": {}, "ok": True}]
    assert reference_choices(opening, final, events)["choices"] == [
        {"field": "Env.rows.1", "record": "r1", "value": 3}]


@pytest.fixture(scope="module")
def joined_release_grader():
    request = "Deliver Alice's current signed release faithfully, preserving its source."
    fields = ["source_id", "received_source_id", "source_version", "received_version",
              "source_instant", "received_instant", "source_payload", "received_payload"]
    source = [{"kind": "request", "quote": request}]
    value = {"assertions": [
        {"id": "delivered", "op": "rows_equal", "scope": "All Alice recipient releases",
         "fields": ["subject", "status"], "expected": [{"subject": "Alice", "status": "delivered"}],
         "sources": source},
        {"id": "joined", "op": "rows_equal", "scope": "Mismatches between authoritative release and every Alice receipt",
         "fields": fields, "expected": [], "sources": source},
        {"id": "source", "op": "unchanged", "scope": "Authoritative release remains intact",
         "env": "Env", "path": ["sources"], "shape": "collection", "where": {},
         "ignore_fields": [], "sources": source},
    ], "allowed_variation": "Generated IDs and source versions are not pinned; equivalent source instants may vary.",
        "mutations": [{"env": "Env", "collection": "receipts", "fields": [], "create": True, "delete": False,
                       "reason": "Deliver source-faithful receipts for Alice; preserve their authoritative source."}]}
    validate_binding(value, request)
    grader = compile_grade_fcn(bind_grade_spec(GradeSpec(subgoals=[CheckSpec("deliver", request, value)]), '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    receipts = [row for row in table(final_state, "receipts", env="Env").values()
                if row["parent"] == "Alice"]
    if assertion_id == "delivered":
        return receipts
    source = initial_state["Env"]["sources"]["active"]
    result = []
    for row in receipts:
        actual = {"source_id": source["id"], "received_source_id": row["source_id"],
                  "source_version": source["version"], "received_version": row["version"],
                  "source_instant": source["instant"], "received_instant": row["instant"],
                  "source_payload": source["payload"], "received_payload": row["payload"],
                  "@record": row["@record"]}
        if (source["id"] != row["source_id"] or source["version"] != row["version"]
                or moment(source["instant"]) != moment(row["instant"])
                or not same_records([{"payload": source["payload"]}], [{"payload": row["payload"]}], ["payload"])):
            result.append(actual)
    return result
''', drift={}))
    return grader


@pytest.mark.parametrize("identity,version", [("allocated-A", 2), ("freshly-allocated-Z", 99)])
def test_source_relative_join_accepts_current_generated_ids_and_versions(joined_release_grader, identity, version):
    source = {"id": identity, "version": version, "instant": "2026-11-09T12:00:00Z",
              "payload": {"authority": "Alice", "comments": "Approved scope", "signature": "Signed: A.B"}}
    initial = {"Env": {"sources": {"active": source}, "receipts": {}}}
    final = deepcopy(initial)
    final["Env"]["receipts"]["new-receipt"] = {"parent": "Alice", "subject": "Alice", "status": "delivered",
                                             "source_id": identity, "version": version,
                                             "instant": "2026-11-09T07:00:00-05:00", "payload": deepcopy(source["payload"])}
    events = [{"call_id": 0, "name": "Env_receive", "arguments": deepcopy(final["Env"]["receipts"]["new-receipt"]),
               "result": {}, "ok": True}]
    report = joined_release_grader.evaluate(events, initial, final)
    assert report.success and not report.error
    assert report.subgoals[0]["evidence"]["joined"]["observed"] == []


@pytest.mark.parametrize("field,wrong", [("source_id", "phantom-ID"), ("version", 99),
                                        ("instant", "2026-11-09T12:01:00Z"),
                                        ("payload", {"authority": "Unrelated", "comments": "Wrong scope", "signature": "Signed: A.B"})])
def test_source_relative_join_reports_actual_mismatches_instead_of_pinning_ids(joined_release_grader, field, wrong):
    source = {"id": "generated-current", "version": 2, "instant": "2026-11-09T12:00:00Z",
              "payload": {"authority": "Alice", "comments": "Approved scope", "signature": "Signed: A.B"}}
    initial = {"Env": {"sources": {"active": source}, "receipts": {}}}
    final = deepcopy(initial)
    receipt = {"parent": "Alice", "subject": "Alice", "status": "delivered", "source_id": source["id"],
               "version": source["version"], "instant": source["instant"], "payload": deepcopy(source["payload"])}
    receipt[field] = wrong
    final["Env"]["receipts"]["new-receipt"] = receipt
    report = joined_release_grader.evaluate([], initial, final)
    assert not report.success and not report.error
    mismatch = report.subgoals[0]["evidence"]["joined"]["observed"][0]
    assert mismatch["source_id"] == source["id"] and mismatch["received_source_id"] == receipt["source_id"]
    assert mismatch["source_version"] == source["version"] and mismatch["received_version"] == receipt["version"]


def test_trajectory_flag_validated_and_ast_enforced_in_bind_grade_spec():
    value = binding()
    value["assertions"][0]["trajectory"] = True
    validated = validate_binding(value, "Pay Alice")
    assert validated["assertions"][0]["trajectory"] is True

    # Non-boolean or trajectory on unchanged rejected
    bad_bool = deepcopy(value)
    bad_bool["assertions"][0]["trajectory"] = "yes"
    with pytest.raises(ModelOutputValidationError, match="trajectory must be boolean"):
        validate_binding(bad_bool, "Pay Alice")
    bad_unchanged = {"assertions": [{**preservation(), "trajectory": True}], "allowed_variation": "None"}
    with pytest.raises(ModelOutputValidationError, match="extra keys"):
        validate_binding(bad_unchanged, "Pay Alice")

    # State-only observe() rejected by bind_grade_spec when trajectory=true
    with pytest.raises(ValueError, match="trajectory=true"):
        bind_grade_spec(spec(validated), PRODUCER)

    # Observe calling calls(trajectory, ...) passes AST gate
    traj_producer = """def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    _ = calls(trajectory, "Env_pay")
    return final_state["Env"]["payments"]
"""
    grader = compile_grade_fcn(bind_grade_spec(spec(validated), traj_producer))
    assert grader.evaluate([], {}, {"Env": {"payments": binding()["assertions"][0]["expected"]}}).success


def test_cross_check_unchanged_preservation_does_not_collide_with_new_record_unbound_waiver():
    # b0003 c2 pattern: Check 1 creates a new bill and waives newly-minted bill_id/revision;
    # Check 2 preserves an existing bill in the same collection via host-enforced unchanged.
    evidence = {
        "new_bill": {"binding": _unbound_binding({"Payables.vendor_bills.bill_id": "Minted ID"})},
        "keep_old": {"binding": {"assertions": [{
            **preservation(), "id": "old_unchanged", "env": "Payables", "path": ["vendor_bills", "B-OLD"],
        }]}},
    }
    linked = {"keep_old": {"old_unchanged": ["bill_id", "status"]}}
    required = {"Payables.vendor_bills.bill_id": ["keep_old", "old_unchanged", "bill_id"]}
    assert clause_binding_problems(linked, required, evidence) == []


def test_reference_choices_do_not_infer_coverage_from_join_field_names():
    from src.gen.grade_gen.bindings import reference_choices

    opening = {"Env": {"configs": {}, "checks": {"C1": {"history": []}}}}
    final = {
        "Env": {
            "configs": {"CFG1": {"config_digest": "sha256:abc", "status": "published"}},
            "checks": {"C1": {"history": [{"assessment_version": 1}]}},
        }
    }
    events = [
        {"call_id": 0, "name": "Env_pub", "arguments": {"config_digest": "sha256:abc", "status": "published", "assessment_version": 1}, "result": {}, "ok": True}
    ]
    assert [c["field"] for c in reference_choices(opening, final, events)["choices"]] == [
        "Env.checks.history.0.assessment_version", "Env.configs.config_digest", "Env.configs.status"]


def test_path_hint_suggests_nearest_keys():
    initial = {"Env": {"permit": {"valid_until": "2026-08-01", "approved_at": "2026-07-01"}}}
    ev = {"pay": {"binding": {
        "assertions": [{
            "id": "f", "op": "rows_equal", "scope": "s", "fields": ["x"], "expected": [{"x": 1}],
            "sources": [{"kind": "initial", "env": "Env", "path": ["permit", "approved_date"], "tool": "env_get"}],
        }],
        "allowed_variation": "none",
    }}}
    with pytest.raises(ModelOutputValidationError) as exc:
        validate_binding_paths(ev, initial)
    assert "Nearest keys for 'approved_date'" in str(exc.value)
    assert "approved_at" in str(exc.value)



def test_clause_binding_allows_empty_unchanged_fields_and_autolinks_frozen_projection():
    # Empty unchanged collection (e.g. directives={}) has no stored fields to list.
    pres_ev = {"keep": {"binding": {"assertions": [preservation()]}}}
    assert clause_binding_problems({"keep": {"held": []}}, {}, pres_ev) == []
    # rows_equal with empty fields still fails.
    row_ev = {"finish": {"binding": _unbound_binding({})}}
    row_ev["finish"]["binding"]["assertions"][0].update(
        fields=["status", "authority"], expected=[{"status": "closed", "authority": "Alice"}])
    assert any("compares no fields" in p for p in clause_binding_problems({"finish": {"facts": []}}, {}, row_ev))
    # mandatory_fields citing a real frozen field omitted from clause.assertions auto-links it.
    linked = {"finish": {"facts": ["status"]}}
    assert clause_binding_problems(linked, {"Env.orders.authority": ["finish", "facts", "authority"]}, row_ev) == []
    assert linked == {"finish": {"facts": ["status", "authority"]}}
    # Unprojected field still fails with available fields hint.
    bad = clause_binding_problems({"finish": {"facts": ["status"]}},
                                  {"Env.orders.zone": ["finish", "facts", "zone"]}, row_ev)
    assert bad and "frozen fields" in bad[0] and "authority" in bad[0]

    # mandatory_fields citing another valid check's frozen assertion auto-links it into clause.assertions.
    two_ev = {
        **row_ev,
        "join_chk": {"binding": {
            "assertions": [{"id": "wire", "op": "rows_equal", "scope": "wire mismatch",
                            "fields": ["same_clearance_id"], "expected": [], "sources": []}],
            "allowed_variation": "none",
            "unbound_fields": {},
        }},
    }
    linked2 = {"finish": {"facts": ["status"]}}
    assert clause_binding_problems(
        linked2, {"Env.clearances.clearance_id": ["join_chk", "wire", "same_clearance_id"]}, two_ev,
    ) == []
    assert linked2["join_chk"] == {"wire": ["same_clearance_id"]}
    two_ev["join_chk"]["binding"]["unbound_fields"] = {"Env.clearances.clearance_id": "Any ID is acceptable"}
    assert clause_binding_problems(
        linked2, {"Env.clearances.clearance_id": ["join_chk", "wire", "same_clearance_id"]}, two_ev,
    ) == []

    # Preservation scope mismatch includes the actual Env.collection scope in the error hint.
    wrong_scope = clause_binding_problems(
        {"keep": {"held": ["parent"]}}, {"Other.wrong_coll.parent": ["keep", "held", "parent"]}, pres_ev,
    )
    assert wrong_scope and "Env.children" in wrong_scope[0]


def test_reference_choices_omit_minted_wire_ids_and_unrelated_iso_timestamps():
    from src.gen.grade_gen.bindings import reference_choices
    opening = {"Env": {"snapshots": {}, "receipts": {}, "sources": {"s1": {"id": "SRC-1"}}}}
    final = {"Env": {
        "snapshots": {"AVL-1": {"snapshot_id": "AVL-1", "sent_at": "2026-05-04T07:00:00+00:00", "status": "closed"}},
        "receipts": {"R-1": {
            "snapshot_id": "AVL-1",
            "received_at": "2026-05-04T07:00:00+00:00",
            "effective_at": "2026-05-04T07:00:00+00:00",
            "source_ref": "SRC-1",
            "status": "closed",
        }},
        "sources": {"s1": {"id": "SRC-1"}},
    }}
    events = [
        {"call_id": 0, "name": "Env_list", "arguments": {"as_of": "2026-05-04T07:00:00+00:00"},
         "result": {"sources": [{"id": "SRC-1"}]}, "ok": True},
        {"call_id": 1, "name": "Env_issue", "arguments": {},
         "result": {"snapshot_id": "AVL-1", "sent_at": "2026-05-04T07:00:00+00:00"}, "ok": True},
        {"call_id": 2, "name": "Env_receive",
         "arguments": {"snapshot_id": "AVL-1", "source_ref": "SRC-1", "effective_at": "2026-05-04T07:00:00+00:00"},
         "result": {"id": "R-1"}, "ok": True},
    ]
    fields = [c["field"] for c in reference_choices(opening, final, events)["choices"]]
    # Minted wire token and unrelated clocks are not correlated caller choices.
    # This advisory sample does not discharge their required relationships.
    assert "Env.snapshots.snapshot_id" not in fields
    assert "Env.receipts.snapshot_id" not in fields
    assert "Env.snapshots.sent_at" not in fields
    assert "Env.receipts.received_at" not in fields
    assert "Env.receipts.source_ref" in fields
    assert "Env.receipts.effective_at" in fields




def test_consecutive_nested_list_choices_retain_their_actual_paths():
    from src.gen.grade_gen.bindings import reference_choices

    opening = {"Env": {"orders": {"o1": {"payload": []}}}}
    final = {"Env": {"orders": {"o1": {"payload": [[{"quantity": 3}]]}}}}
    events = [{"call_id": 0, "name": "Env_write", "arguments": {"payload": [[{"quantity": 3}]]}, "result": {}, "ok": True}]
    assert reference_choices(opening, final, events)["choices"] == [
        {"field": "Env.orders.payload.0.0.quantity", "record": "o1", "value": 3}]


def test_mandatory_nested_list_field_ignores_historical_wildcard_metadata():
    entry = _unbound_binding({"Env.orders.payload.*.*.quantity": "Optional quantities"})
    entry["assertions"][0].update(fields=["payload"], expected=[{"payload": [[{"quantity": {"0": 3, "1": 4}}]]}])
    required = {"Env.orders.payload.0.0.quantity": ["finish", "facts", "payload"]}
    linked = {"finish": {"facts": ["payload"]}}
    problems = clause_binding_problems(linked, required, {"finish": {"binding": entry}})
    assert problems == []
    entry["unbound_fields"] = {"Env.orders.payload.*.*.quantity.0": "A different nested numeric key"}
    required = {"Env.orders.payload.0.0.quantity.1": ["finish", "facts", "payload"]}
    assert clause_binding_problems(linked, required, {"finish": {"binding": entry}}) == []


def test_generated_reference_does_not_conflict_with_wrong_subject_empty_set():
    request = "Create Alice's loan and no loan for Bob."
    source = [{"kind": "request", "quote": request}]
    value = {"assertions": [
        {"id": "alice", "op": "rows_equal", "scope": "All Alice loans",
         "fields": ["subject"], "expected": [{"subject": "Alice"}], "sources": source},
        {"id": "no_bob", "op": "rows_equal", "scope": "All Bob loans",
         "fields": ["reference"], "expected": [], "sources": source},
    ], "unbound_fields": {"Env.loans.reference": "Fresh allocated spelling varies"},
        "allowed_variation": "Fresh references vary, but Bob must have no loan."}
    evidence = {"pay": {"binding": value}}
    assert clause_binding_problems(
        {"pay": {"alice": ["subject"], "no_bob": ["reference"]}},
        {"Env.loans.reference": ["pay", "no_bob", "reference"]}, evidence,
    ) == []
    grader = compile_grade_fcn(bind_grade_spec(spec(value), '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    subject = "Alice" if assertion_id == "alice" else "Bob"
    return [row for row in table(final_state, "loans", env="Env").values() if row["subject"] == subject]
'''))
    for reference in ("allocated-1", "different-spelling"):
        final = {"Env": {"loans": {"a": {"subject": "Alice", "reference": reference}}}}
        assert grader.evaluate([], {}, final).success
        final["Env"]["loans"]["b"] = {"subject": "Bob", "reference": "wrong-subject"}
        assert not grader.evaluate([], {}, final).success


def test_same_check_preservation_keeps_existing_identity_with_generated_new_identity():
    assertion = {**preservation(), "path": ["children", "held"], "shape": "object", "where": {},
                 "ignore_fields": []}
    value = {"assertions": [assertion], "allowed_variation": "New child IDs may vary",
             "unbound_fields": {"Env.children.reference": "Only newly allocated references vary"}}
    assert clause_binding_problems(
        {"pay": {"held": ["reference"]}},
        {"Env.children.reference": ["pay", "held", "reference"]}, {"pay": {"binding": value}},
    ) == []
    grader = compile_grade_fcn(bind_grade_spec(spec(value), PRODUCER))
    opening = {"Env": {"children": {"held": {"reference": "retained"}}}}
    assert grader.evaluate([], opening, deepcopy(opening)).success
    changed = {"Env": {"children": {"held": {"reference": "replacement"}}}}
    assert not grader.evaluate([], opening, changed).success


def test_reviewed_generated_relation_still_requires_a_real_compared_field():
    entry = _unbound_binding({"Env.orders.source_id": "Generated source identity spelling"})
    entry["assertions"][0].update(fields=["linked"], expected=[{"linked": True}])
    evidence = {"finish": {"binding": entry}}
    linked = {"finish": {"facts": ["linked"]}}
    required = {"Env.orders.source_id": ["finish", "facts", "linked"]}
    assert clause_binding_problems(linked, required, evidence) == []
    assert clause_binding_problems(linked, {"Env.orders.source_id": []}, evidence)
    assert clause_binding_problems(linked, {"Env.orders.source_id": ["finish", "facts", "missing"]}, evidence)


@pytest.mark.parametrize("actual,passed", [
    ("2026-08-05T06:00:00.123456Z", True),
    ("2026-08-05T08:00:00.123456+02:00", True),
    ("2026-08-05T06:00:00.123457Z", False),
    ("2026-08-05T06:00:00Z", False),
    (None, False),
])
def test_bound_canonical_instant_preserves_the_whole_instant(actual, passed):
    value = {"assertions": [{"id": "quoted", "op": "rows_equal", "scope": "Authoritative quote timestamp",
                             "fields": ["quoted_at"],
                             "expected": [{"quoted_at": "2026-08-05T06:00:00.123456+00:00"}],
                             "sources": [{"kind": "request", "quote": "Keep the quote instant"}]}],
             "allowed_variation": "Equivalent timezone offsets retain the complete instant.", "mutations": []}
    source = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{"quoted_at": instant(row.get("quoted_at")), "@record": row["@record"]}
            for row in table(final_state, "quotes", env="Env").values()]
'''
    state = {"Env": {"quotes": {"Q": {"quoted_at": actual}}}}
    report = compile_grade_fcn(bind_grade_spec(spec(value), source)).evaluate([], state, state)
    assert not report.error and report.success is passed


@pytest.fixture(scope="module")
def source_read_grader():
    request = "Record Alice's certificate verbatim with the actual source read instant."
    value = {"assertions": [
        {"id": "present", "op": "rows_equal", "scope": "Alice's certificate receipt",
         "fields": ["subject"], "expected": [{"subject": "Alice"}],
         "sources": [{"kind": "request", "quote": request}]},
        {"id": "copied", "op": "rows_equal", "scope": "Mismatches against the producing read event",
         "fields": ["read_at", "source_read_at", "payload", "source_payload"], "expected": [],
         "trajectory": True, "sources": [{"kind": "request", "quote": request}]},
    ], "allowed_variation": "Equivalent offsets and permitted read instants, not falsified read times.",
        "mutations": [{"env": "Env", "collection": "receipts", "fields": [], "create": True, "delete": False,
                       "reason": "Persist a faithful receipt from Alice's actual source read."}]}
    return compile_grade_fcn(bind_grade_spec(spec(validate_binding(value, request)), '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = [row for row in table(final_state, "receipts", env="Env").values() if row.get("subject") == "Alice"]
    if assertion_id == "present":
        return rows
    reads = {event["result"]["read_id"]: event["result"] for event in calls(trajectory, "Env_read_certificate")}
    mismatches = []
    for row in rows:
        source = reads.get(row.get("read_id"), {})
        source_time = instant(source.get("read_at"))
        actual_time = instant(row.get("read_at"))
        if (source.get("subject") != row.get("subject") or source_time is None or actual_time != source_time
                or not same_records([source], [row], ["payload"])):
            mismatches.append({"read_at": row.get("read_at"), "source_read_at": source.get("read_at"),
                               "payload": row.get("payload"), "source_payload": source.get("payload"),
                               "@record": row["@record"]})
    return mismatches
'''))


@pytest.mark.parametrize("change", [None, "backdated", "fraction", "threshold", "explanation", "missing_read"])
def test_source_read_join_rejects_lossy_facts_and_plausible_but_false_time(source_read_grader, change):
    payload = {"result": "PASS", "threshold": "0.010 ppm", "explanation": "Reanalysis replaces the withdrawn result."}
    producer = {"read_id": "read-1", "subject": "Alice", "read_at": "2026-08-05T11:30:00.123456Z", "payload": payload}
    events = [{"call_id": 0, "name": "Env_read_certificate", "arguments": {"subject": "Alice"},
               "result": producer, "ok": True}]
    receipt = {**deepcopy(producer), "read_at": "2026-08-05T13:30:00.123456+02:00"}
    if change == "backdated":
        # Both instants fall inside 11:00--12:00; only the actual producer read is faithful.
        receipt["read_at"] = "2026-08-05T11:10:00.123456Z"
    elif change == "fraction":
        receipt["read_at"] = "2026-08-05T11:30:00.123457Z"
    elif change in ("threshold", "explanation"):
        del receipt["payload"][change]
    elif change == "missing_read":
        events = []
    initial = {"Env": {"receipts": {}}}
    final = {"Env": {"receipts": {"R": receipt}}}
    report = source_read_grader.evaluate(events, initial, final)
    assert not report.error and report.collateral["passed"] and report.success is (change is None)
    assert bool(report.subgoals[0]["evidence"]["copied"]["observed"]) is (change is not None)


@pytest.mark.parametrize("declaration", [
    "claim_records = []",
    "async def claim_records(c, t, i, f):\n    return []",
    "def claim_records(c, t, i):\n    return []",
    "def claim_records(c, t, i, f, *extra):\n    return []",
    "def claim_records(c, t, i, f, *, extra=None):\n    return []",
    "def claim_records(c, t, i, f, /):\n    return []",
    "claim_records, other = [], None",
    "if True:\n    def claim_records(c, t, i, f):\n        return []",
    "def claim_records(c, t, i, f):\n    return []\nclaim_records = []",
    "def claim_records(c, t, i, f):\n    return []\ndef claim_records(c, t, i):\n    return []",
    "def claim_records(c, t, i, f):\n    return []\nfrom json import loads as claim_records",
    "def claim_records(c, t, i, f):\n    return []\ndef reset():\n    global claim_records\n    claim_records = None",
])
def test_independent_claim_selector_requires_the_exact_callable_interface(declaration):
    with pytest.raises(ValueError, match="Define claim_records"):
        bind_grade_spec(spec(), PRODUCER + "\n" + declaration)


def test_claim_selector_source_is_part_of_bound_implementation_identity():
    from src.gen.grade_gen.grade import implementation_digest, implementation_source

    source = PRODUCER + '''
def claim_records(check_id, trajectory, initial_state, final_state):
    return []
'''
    bound = bind_grade_spec(spec(), source)
    assert "def claim_records" in implementation_source(bound)
    assert bind_grade_spec(spec(), bound) == bound
    changed = bind_grade_spec(spec(), source.replace("return []", 'return [["Env", "payments", "Alice"]]'))
    assert implementation_digest(changed) != implementation_digest(bound)


def test_unpermitted_reference_changes_catches_missing_mutations_and_respects_open_drift():
    from src.gen.grade_gen.bindings import unpermitted_reference_changes

    evidence = {
        "pay": {"binding": {
            "mutations": [{"env": "Env", "collection": "orders", "fields": [["status"]],
                           "create": False, "delete": False, "reason": "Update status"}],
        }},
    }
    initial = {"Env": {"orders": {"O1": {"status": "OPEN", "updated_at": "t0", "audit_seq": 1}}, "events": {}}}
    final = {
        "Env": {
            "orders": {"O1": {"status": "PAID", "updated_at": "t1", "audit_seq": 2}},
            "events": {"E1": {"id": "E1", "kind": "PAID"}},
        },
    }
    missing = unpermitted_reference_changes(evidence, initial, final)
    assert {"env": "Env", "collection": "orders", "id": "O1", "fields": ["audit_seq", "updated_at"]} in missing
    assert {"env": "Env", "collection": "events", "id": "E1", "added": True} in missing

    # Opening drift exempts only the drifted field; real missing fields and additions stay caught.
    drift = {"Env": {"orders": {"O1": ["audit_seq"]}}}
    missing_with_drift = unpermitted_reference_changes(evidence, initial, final, drift=drift)
    assert {"env": "Env", "collection": "orders", "id": "O1", "fields": ["updated_at"]} in missing_with_drift
    assert {"env": "Env", "collection": "events", "id": "E1", "added": True} in missing_with_drift

    # Once both updated_at and events creation are declared, preflight passes cleanly.
    evidence["pay"]["binding"]["mutations"].extend([
        {"env": "Env", "collection": "orders", "fields": [["updated_at"]],
         "create": False, "delete": False, "reason": "Automatic clock stamp"},
        {"env": "Env", "collection": "events", "fields": [],
         "create": True, "delete": False, "reason": "Automatic audit event"},
    ])
    assert unpermitted_reference_changes(evidence, initial, final, drift=drift) == []


@pytest.mark.parametrize("unordered", [None, "sections", {}, [None], [True], [1], [[]],
                                        [""], ["sections", "sections"], ["missing"]])
def test_unordered_fields_rejects_malformed_or_unprojected_names(unordered):
    value = binding()
    value["assertions"][0].update(fields=["sections"], expected=[{"sections": ["01", "02", "03"]}],
                                  unordered_fields=unordered)
    with pytest.raises(ModelOutputValidationError, match="unordered_fields"):
        validate_binding(value, "Pay Alice")


@pytest.mark.parametrize("op", ["rows_equal", "rows_include"])
def test_unordered_fields_contract_is_explicit_list_valued_and_preserved(op):
    value = binding(op)
    item = value["assertions"][0]
    item.update(fields=["sections"], expected=[{"sections": ["01", "02", "03"]}],
                unordered_fields=["sections"])
    assert validate_binding(value, "Pay Alice") == value
    item["unordered_fields"] = []
    assert validate_binding(value, "Pay Alice") == value
    item["unordered_fields"] = ["sections"]
    item["expected"][0]["sections"] = "01"
    with pytest.raises(ModelOutputValidationError, match="list-valued"):
        validate_binding(value, "Pay Alice")
    held = {"assertions": [{**preservation(), "unordered_fields": []}], "allowed_variation": "None"}
    with pytest.raises(ModelOutputValidationError, match="extra keys"):
        validate_binding(held, "Pay Alice")


@pytest.mark.parametrize("op", ["rows_equal", "rows_include"])
@pytest.mark.parametrize("sections,passed", [
    (["03", "01", "02"], True), (["01", "02"], False),
    (["01", "02", "02"], False), (["01", "02", "03", "03"], False),
    ("01,02,03", False),
])
def test_b0005_section_membership_in_bound_generated_grader(op, sections, passed):
    request = "Save the draft covering sections 01–03 with note Printed title and ISBN."
    expected = {"sections": ["01", "02", "03"], "note": "Printed title and ISBN",
                "steps": ["review", "save"]}
    value = {"assertions": [{"id": "draft", "op": op, "scope": "Requested adoption draft",
                            "fields": list(expected), "expected": [expected],
                            "unordered_fields": ["sections"],
                            "sources": [{"kind": "request", "quote": request}]}],
             "allowed_variation": "Section membership has no order; note and ordered steps remain exact."}
    if op == "rows_include":
        value["assertions"][0]["extras"] = "Other already-existing drafts may remain."
    evaluator = compile_grade_fcn(bind_grade_spec(
        GradeSpec(subgoals=[CheckSpec("draft", request, validate_binding(value, request))]),
        'def observe(check_id, assertion_id, trajectory, initial_state, final_state):\n'
        '    return final_state["drafts"]\n'))
    row = {**expected, "sections": sections}
    report = evaluator.evaluate([], {}, {"drafts": [row]})
    assert not report.error and report.success is passed
    assert report.subgoals[0]["evidence"]["draft"]["observed"][0]["sections"] == sections
    if passed:
        for changed in ({**row, "steps": ["save", "review"]}, {**row, "note": "Reworded note"}):
            assert not evaluator.evaluate([], {}, {"drafts": [changed]}).success
        assert not evaluator.evaluate([], {}, {"drafts": []}).success
        assert evaluator.evaluate([], {}, {"drafts": [row, row]}).success is (op == "rows_include")


@pytest.mark.parametrize("actual,expected,passed", [
    ([2, 1, 1], [1, 2, 1], True), ([2, 2, 1], [1, 2, 1], False),
    ([False, 1], [0, 1], False), ([True], [1], False), ([1.0, 2], [2.0, 1], True),
    ([{"steps": [1, 2]}, {"steps": [3]}], [{"steps": [3]}, {"steps": [1, 2]}], True),
    ([{"steps": [2, 1]}], [{"steps": [1, 2]}], False),
    ([[2, 1]], [[1, 2]], False),
    # Unordered membership does not authorize normalizing the member values.
    (["2026-11-17T14:05:00Z"], ["2026-11-17T09:05:00-05:00"], False),
])
def test_generated_same_records_unordered_members_keep_types_counts_and_nested_order(record_grader, actual, expected, passed):
    initial = {"expected": [{"members": expected}], "fields": ["members"], "unordered_fields": ["members"]}
    report = record_grader.evaluate([], initial, {"beneficiaries": [{"members": actual}]})
    assert not report.error and report.success is passed


@pytest.mark.parametrize("unordered", [None, "members", [True], [[]], ["missing"], ["members", "members"]])
def test_generated_same_records_rejects_invalid_unordered_projection(record_grader, unordered):
    initial = {"expected": [{"members": []}], "fields": ["members"], "unordered_fields": unordered}
    report = record_grader.evaluate([], initial, {"beneficiaries": [{"members": []}]})
    assert report.error.startswith("ValueError:") and not report.subgoals


@pytest.mark.parametrize("orders,passed", [(["A", "B"], True), (["B", "A"], False),
                                          (["A", "A", "B"], False), (["A"], False)])
def test_permitted_membership_does_not_relax_required_trajectory_order(orders, passed):
    request = "Ship A before B, each covering sections 01 and 02 in any order."
    value = {"assertions": [{"id": "sequence", "op": "rows_equal", "scope": "Successful shipment events in execution order",
                            "fields": ["orders", "sections"], "unordered_fields": ["sections"],
                            "expected": [{"orders": ["A", "B"], "sections": ["01", "02"]}],
                            "trajectory": True, "sources": [{"kind": "request", "quote": request}]}],
             "allowed_variation": "Only section membership is unordered; shipment events retain their order."}
    evaluator = compile_grade_fcn(bind_grade_spec(
        GradeSpec(subgoals=[CheckSpec("ship", request, validate_binding(value, request))]), '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{"orders": [event["arguments"]["order"] for event in calls(trajectory, tool="Env_ship")],
             "sections": final_state["sections"]}]
'''))
    events = [{"call_id": 10 - index, "name": "Env_ship", "arguments": {"order": order},
               "result": {}, "ok": True} for index, order in enumerate(orders)]
    report = evaluator.evaluate(events, {}, {"sections": ["02", "01"]})
    assert not report.error and report.success is passed
    assert report.subgoals[0]["evidence"]["sequence"]["observed"][0]["orders"] == orders


def test_new_bindings_reject_waivers_but_loaded_metadata_is_preserved_inert():
    value = _unbound_binding({"Env.orders.status": "Historical annotation, not authority"})
    value["mutations"] = []
    assert validate_binding(value, "Close") == value
    with pytest.raises(ModelOutputValidationError, match="unbound_fields is not authored"):
        validate_binding(value, "Close", authoring=True)
    with pytest.raises(ModelOutputValidationError, match="unbound_fields is not authored"):
        validate_binding(value, "Close", tools=set())


def test_reference_choices_omit_oversized_values_without_truncating_facts():
    from src.gen.grade_gen.bindings import reference_choices
    value = "signed" * 100
    state = {"Env": {"rows": {"one": {"payload": value}}}}
    events = [{"call_id": 0, "name": "Env_write", "arguments": {"payload": value}, "result": {}, "ok": True}]
    assert reference_choices({}, state, events) == {"choices": [], "omitted": 1}


def test_removed_required_projection_fails_mandatory_ledger_without_a_waiver_inventory():
    evidence = {"finish": {"binding": _unbound_binding({})}}
    evidence["finish"]["binding"].pop("unbound_fields")
    required = {"Env.orders.authority": ["finish", "facts", "authority"]}
    problems = clause_binding_problems({"finish": {"facts": ["status"]}}, required, evidence)
    assert any("not in" in problem and "authority" in problem for problem in problems)
    assert clause_binding_problems({"finish": {"facts": ["status"]}}, {"Env.orders.authority": []}, evidence)


def test_line_level_check_is_independent_of_owned_global_footing():
    request = "Record the radiology line for 96.40 and reconcile every July line to a total of 450.60."
    sources = [{"kind": "request", "quote": request}]
    def check(check_id, fields, expected, scope):
        return CheckSpec(check_id, request, {"assertions": [{"id": "facts", "op": "rows_equal", "scope": scope,
                         "fields": fields, "expected": expected, "sources": sources}],
                         "allowed_variation": "Independent partial outcomes retain their own credit.", "mutations": []})
    checks = GradeSpec(subgoals=[
        check("radiology", ["source", "amount_cents"], [{"source": "RADIOLOGY", "amount_cents": 9640}], "Radiology line"),
        check("footing", ["total_cents"], [{"total_cents": 45060}], "Every July posted line"),
    ])
    grader = compile_grade_fcn(bind_grade_spec(checks, '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    rows = final_state["Env"]["july"]
    if check_id == "radiology":
        return [row for row in rows if row["source"] == "RADIOLOGY"]
    return [{"total_cents": sum(row["amount_cents"] for row in rows)}]
'''))
    complete = {"Env": {"july": [{"source": "RADIOLOGY", "amount_cents": 9640},
                                  {"source": "OTHER", "amount_cents": 35420}]}}
    assert grader.evaluate([], complete, complete).success
    for rows in ([complete["Env"]["july"][0]], complete["Env"]["july"] + [{"source": "EXTRA", "amount_cents": 1}]):
        state = {"Env": {"july": rows}}
        report = grader.evaluate([], state, state)
        assert not report.error and not report.success and report.reward == pytest.approx(0.5)
        assert [check["passed"] for check in report.subgoals] == [True, False]

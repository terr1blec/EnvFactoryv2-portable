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
    value = {"assertions": [assertion], "allowed_variation": "Unrelated orders may vary."}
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


def test_reference_choices_must_be_compared_or_declared_unbound():
    from src.gen.grade_gen.bindings import undisposed_choices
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
    evidence = {"close": {"binding": _unbound_binding({})}}
    # The status is compared; generated ids, unchosen values, timestamps and logs are not choices
    assert undisposed_choices(evidence, opening, final, trajectory) == [
        {"field": "Env.orders.qty", "record": "o2", "value": 3},
        {"field": "Env.orders.ship_to", "record": "o2", "value": "Will-call counter"},
    ]
    evidence["close"]["binding"]["unbound_fields"] = {"Env.orders.ship_to": "any pickup point", "Env.orders.qty": "x"}
    assert undisposed_choices(evidence, opening, final, trajectory) == []


def test_a_removed_record_or_collection_holds_no_choice():
    from src.gen.grade_gen.bindings import undisposed_choices
    opening = {"Env": {"drafts": {"d1": {"id": "d1", "note": "Will-call counter"}}, "orders": {}}}
    trajectory = [{"role": "assistant", "tools": [{"name": "Env_discard", "arguments": {"note": "Will-call counter"}}]}]
    assert undisposed_choices({"c": {"binding": _unbound_binding({})}}, opening, {"Env": {"orders": {}}}, trajectory) == []
    assert undisposed_choices({"c": {"binding": _unbound_binding({})}}, opening, {"Env": {"drafts": {}}}, trajectory) == []


def test_choices_on_version_lists_name_the_stored_field():
    from src.gen.grade_gen.bindings import undisposed_choices
    opening = {"Env": {"orders": {"o1": [{"version": 1, "ship_to": "HQ"}]}}}
    final = {"Env": {"orders": {"o1": [{"version": 1, "ship_to": "HQ"}, {"version": 2, "ship_to": "Will-call counter"}]}}}
    trajectory = [{"role": "assistant", "tools": [{"name": "Env_revise", "arguments": {"ship_to": "Will-call counter"}}]}]
    assert undisposed_choices({"c": {"binding": _unbound_binding({})}}, opening, final, trajectory) == [
        {"field": "Env.orders.ship_to", "record": "o1", "value": "Will-call counter"}]


@pytest.mark.parametrize("chosen,expected,disposed", [
    (True, 1, False), (False, 0, False), (1, True, False), (0, False, False), (1, 1.0, True),
    ("SIGNED-A", "signed-a", False), ("SIGNED-A", "SIGNED A", False), ("SIGNED-A", "SIGNED-A", True),
])
def test_a_frozen_alias_value_does_not_dispose_a_different_json_type(chosen, expected, disposed):
    from src.gen.grade_gen.bindings import undisposed_choices
    binding = _unbound_binding({})
    binding["assertions"][0]["expected"] = [{"status": expected}]
    evidence = {"finish": {"binding": binding}}
    trajectory = [{"role": "assistant", "tools": [{"arguments": {"value": chosen}}]}]
    choices = undisposed_choices(evidence, {"Env": {"orders": {}}},
                                 {"Env": {"orders": {"o1": {"value": chosen}}}}, trajectory)
    assert choices == ([] if disposed else [{"field": "Env.orders.value", "record": "o1", "value": chosen}])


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
def test_mandatory_field_disposition_cannot_borrow_another_checks_waiver(waived):
    evidence = {"finish": {"binding": _unbound_binding({})},
                "other": {"binding": _unbound_binding({waived: "Any authority is acceptable"})}}
    evidence["finish"]["binding"]["assertions"][0].update(
        fields=["status", "authority"], expected=[{"status": "closed", "authority": "Alice"}])
    linked = {"finish": {"facts": ["status", "authority"]}}
    required = {"Env.orders.authority": ["finish", "facts", "authority"]}
    assert "unbound_fields" in clause_binding_problems(linked, required, evidence)[0]
    evidence["other"]["binding"]["unbound_fields"] = {"Env.orders.note": "Optional internal note"}
    assert clause_binding_problems(linked, required, evidence) == []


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
def test_null_identity_and_nested_business_choices_need_disposition(value):
    from src.gen.grade_gen.bindings import undisposed_choices
    opening = {"Env": {"orders": {"o1": {"authority_id": "source-A", "details": "old"}}}}
    field = "details" if isinstance(value, dict) else "authority_id"
    final = deepcopy(opening)
    final["Env"]["orders"]["o1"][field] = value
    trajectory = [{"role": "assistant", "tools": [{"arguments": {field: value}}]}]
    evidence = {"finish": {"binding": _unbound_binding({})}}
    assert undisposed_choices(evidence, opening, final, trajectory)
    evidence["finish"]["binding"]["unbound_fields"] = {f"Env.orders.{field}": "Optional in this request"}
    assert undisposed_choices(evidence, opening, final, trajectory) == []


def test_numeric_stored_field_name_is_not_a_version_index():
    from src.gen.grade_gen.bindings import undisposed_choices
    evidence = {"finish": {"binding": _unbound_binding({})}}
    opening = {"Env": {"rows": {"r1": {"1": 2}}}}
    final = {"Env": {"rows": {"r1": {"1": 3}}}}
    events = [{"call_id": 0, "name": "Env_set", "arguments": {"1": 3}, "result": {}, "ok": True}]
    assert undisposed_choices(evidence, opening, final, events) == [
        {"field": "Env.rows.1", "record": "r1", "value": 3}]
    evidence["finish"]["binding"]["unbound_fields"] = {"Env.rows.1": "Optional numeric-key payload"}
    assert undisposed_choices(evidence, opening, final, events) == []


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
    ], "allowed_variation": "Generated IDs and source versions are not pinned; equivalent source instants may vary."}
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

"""Semantic comparison regressions and the frozen producer/evidence boundary."""
from copy import deepcopy
from dataclasses import asdict

import pytest

from src.gen.grade_gen.bindings import validate_binding, validate_binding_paths
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.gen.grade_gen.helpers import _gg_preserved
from src.gen.task_contract import validate_evidence, parse_task_spec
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


@pytest.mark.parametrize("changed", ["orders", "inventory", "labels", "shipments", "pickups", "claims"])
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


@pytest.mark.parametrize("path, records", [
    (["people", "bob"], {"bob": {"name": "Bob"}}),
    (["people", 0], [{"id": "bob", "name": "Bob"}]),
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


@pytest.mark.parametrize("path", [["rows", True], ["rows", -1], ["rows", "-1"],
                                  ["rows", "first"], ["rows", "2"], ["keys", 0]])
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
    "if True:\n    async def calls(*args):\n        return []",
    "if True:\n    class verdict:\n        pass",
    "try:\n    from json import loads as same_records\nexcept ImportError:\n    pass",
    "if True:\n    import json as evaluate",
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


def test_sources_resolve_and_bindings_survive_evidence_validation():
    contract = parse_task_spec({
        "goal": "Pay Alice", "rationale": "Outstanding debt", "levers": [
            {"lever": "implicit_reference", "realization": "Find Alice"},
            {"lever": "derivation", "realization": "Read debt"}],
        "checks": [{"id": "pay", "intent": "Pay Alice", "evidence_kind": "state", "mistake": "Wrong currency"}],
    })
    value = binding()
    value["assertions"][0]["sources"].append({
        "kind": "initial", "env": "Env", "path": ["debt"], "tool": "env_get",
    })
    evidence = {"pay": {"task_description": "Pay Alice", "binding": value}}
    assert validate_evidence(evidence, contract, "Pay Alice", require_bindings=True) == evidence
    validate_binding_paths(evidence, {"Env": {"debt": 1500}})
    with pytest.raises(ModelOutputValidationError, match="does not resolve"):
        validate_binding_paths(evidence, {"Env": {}})
    assert asdict(spec(value))["subgoals"][0]["binding"] == value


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


def test_duplicate_assertion_keys_rejected_at_proposal_boundary():
    from src.gen.query_gen.propose import _proposal_payload
    with pytest.raises(ModelOutputValidationError, match="Duplicate JSON key"):
        _proposal_payload('<proposal>{"binding":{"op":"rows_equal","op":"rows_include"}}</proposal>')


def test_review_receives_opening_sources_even_when_candidate_overwrites_them():
    from src.gen.grade_gen.bindings import resolved_binding_sources
    value = binding()
    value["assertions"][0]["sources"] = [
        {"kind": "initial", "env": "Env", "path": ["debt"], "tool": "env_get"}]
    facts = resolved_binding_sources({"pay": {"binding": value}}, {"Env": {"debt": {"amount": 1500}}})
    assert facts["pay"][0]["value"] == {"amount": 1500}
    facts["pay"][0]["value"]["amount"] = 7
    assert value["assertions"][0]["expected"][0]["amount"] == 1500


def test_review_and_runtime_resolve_numeric_array_paths_identically():
    from src.gen.grade_gen.bindings import resolved_binding_sources, validate_binding_paths
    value = binding()
    value["assertions"][0]["sources"] = [
        {"kind": "initial", "env": "Env", "path": ["rows", "0", "amount"], "tool": "env_get"}]
    evidence = {"pay": {"binding": value}}
    opening = {"Env": {"rows": [{"amount": 1500}]}}
    validate_binding_paths(evidence, opening)
    assert resolved_binding_sources(evidence, opening)["pay"][0]["value"] == 1500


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


def test_bound_qualification_checks_frozen_source_and_binding_identity():
    from src.gen.grade_gen.evidence import qualification_problem, qualification_evidence_digest
    from src.utils.hashing import sha256_json, sha256_text
    value = binding()
    grade_spec = spec(value)
    code = bind_grade_spec(grade_spec, PRODUCER)
    identity = {"digest": "checked-inputs"}
    task = {
        "query": "Pay Alice", "spec": {"checks": [{"id": "pay"}]},
        "grade_status": "successful", "grade_trustworthy": True,
        "grade_fcn": code, "grade_spec": asdict(grade_spec),
        "construction": {"input_identity": identity,
                         "evidence": {"pay": {"task_description": "Pay Alice", "binding": value}}},
    }
    task["construction"]["qualification"] = {
        "status": "qualified", "policy_version": 5, "input_sha256": identity["digest"],
        "grade_fcn_sha256": sha256_text(code), "contract_sha256": sha256_json(task["spec"]),
        "grade_spec_sha256": sha256_json(task["grade_spec"]),
        "evidence_sha256": qualification_evidence_digest(task),
    }
    assert qualification_problem(task, identity) == ""
    task["grade_fcn"] = code.replace("'amount': 1500", "'amount': 7")
    task["construction"]["qualification"]["grade_fcn_sha256"] = sha256_text(task["grade_fcn"])
    assert qualification_problem(task, identity) == "binding_mismatch"
    task["grade_fcn"] = code
    task["construction"]["evidence"]["pay"]["binding"]["assertions"][0]["fields"] = ["amount"]
    assert qualification_problem(task, identity) == "binding_mismatch"


@pytest.mark.parametrize("cases", [
    [None], [{"audit_probe": "selection", "trajectory": [None], "judge_decision": False,
              "judge_evidence": "Wrong record", "target_check_ids": ["pay"], "check_results": {"pay": False}}],
])
def test_malformed_selection_receipt_is_rejected_not_fatal(cases):
    from src.gen.grade_gen.evidence import qualification_problem
    from src.utils.hashing import sha256_text
    code = bind_grade_spec(spec(), PRODUCER)
    task = {
        "query": "Pay Alice", "grade_status": "successful", "grade_trustworthy": True,
        "grade_fcn": code, "grade_spec": asdict(spec()),
        "construction": {
            "qualification": {"status": "qualified", "policy_version": 6,
                              "grade_fcn_sha256": sha256_text(code)},
            "evidence": {"pay": {"binding": binding()}}, "audit_cases": cases,
        },
    }
    assert qualification_problem(task, {}, opening={"Env": {}}) == "selection_audit_missing"


@pytest.mark.parametrize("changed", [False, True])
def test_saved_selection_receipt_has_the_same_state_change_gate(changed):
    from src.gen.grade_gen.evidence import qualification_problem, qualification_evidence_digest
    from src.utils.hashing import sha256_json, sha256_text
    code = bind_grade_spec(spec(), PRODUCER)
    opening = {"Env": {"amount": 0}}
    final = {"Env": {"amount": 1 if changed else 0}}
    identity = {"digest": "receipt"}
    task = {
        "query": "Pay Alice", "spec": {"checks": [{"id": "pay"}]},
        "grade_status": "successful", "grade_trustworthy": True,
        "grade_fcn": code, "grade_spec": asdict(spec()),
        "construction": {
            "input_identity": identity, "evidence": {"pay": {"binding": binding()}},
            "audit_cases": [{
                "audit_probe": "selection", "audit_grade_fcn_sha256": sha256_text(code),
                "judge_decision": False, "judge_evidence": "Wrong subject was written",
                "target_check_ids": ["pay"], "check_results": {"pay": False},
                "trajectory": [{"ok": True}], "final_state": final,
            }],
        },
    }
    task["construction"]["qualification"] = {
        "status": "qualified", "policy_version": 6, "input_sha256": identity["digest"],
        "grade_fcn_sha256": sha256_text(code), "contract_sha256": sha256_json(task["spec"]),
        "grade_spec_sha256": sha256_json(task["grade_spec"]),
        "evidence_sha256": qualification_evidence_digest(task),
    }
    assert qualification_problem(task, identity, opening=opening) == ("" if changed else "selection_audit_missing")


@pytest.mark.parametrize("field, value", [
    ("grade_spec", "invalid"),
    ("grade_spec", [{"id": "pay"}]),
    ("grade_spec", 1),
    ("evidence", [{"binding": binding()}]),
    ("evidence", "invalid"),
    ("evidence", {"pay": 1}),
])
def test_malformed_saved_bound_qualification_is_rejected_not_fatal(field, value):
    from src.gen.grade_gen.evidence import qualification_problem

    task = {
        "query": "Pay Alice", "grade_status": "successful", "grade_trustworthy": True,
        "grade_spec": asdict(spec()),
        "construction": {
            "qualification": {"status": "qualified", "policy_version": 5},
            "evidence": {"pay": {"binding": binding()}},
        },
    }
    (task["construction"] if field == "evidence" else task)[field] = value
    assert qualification_problem(task, None) == "binding_mismatch"

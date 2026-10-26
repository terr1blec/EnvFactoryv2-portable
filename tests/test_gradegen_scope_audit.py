"""Policy-7 target/source admission; scope dimensions remain Audit/Judge classifications."""

from copy import deepcopy
from dataclasses import asdict

import pytest

from src.gen.grade_gen import GradeGenContext
from src.gen.grade_gen.grade import bind_grade_spec, grade_spec_from_contract
from src.gen.grade_gen.evidence import qualification_evidence_digest, qualification_problem
from src.gen.grade_gen.state import (
    MAX_AUDIT_CASES, audit_cases_used, audited, scope_negative, uncovered_scope_checks,
    validate_context,
)
from src.gen.task_contract import TaskCheck, TaskSpec
from src.utils.hashing import sha256_json, sha256_text
from test_gradegen_qualification_gates import _generator


QUERY = "Finish Alice. Do not make any new payments to Redbud. Keep Bob unchanged."
OBSERVER = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if check_id == "finish":
        return [final_state["Env"]["request"]]
    protected = {key for key, row in initial_state["Env"]["parties"].items()
                 if row["name"] == "Redbud"}
    accounts = {key for state in (initial_state, final_state)
                for key, row in state["Env"]["accounts"].items()
                if row["owner"] in protected}
    return [{"order": key, "destination": row["destination"]} for key, row
            in final_state["Env"]["orders"].items()
            if key not in initial_state["Env"]["orders"]
            and (row["party"] in protected or row["destination"] in accounts)]
'''


def _context(*, two_constraints=False):
    checks = [
        TaskCheck("finish", "subgoal", "Finish Alice.", "state", "Leave Alice unfinished"),
        TaskCheck("no_payment", "constraint", "Do not make any new payments to Redbud.",
                  "preservation", "Settle a new payment to Redbud"),
    ]
    if two_constraints:
        checks.append(TaskCheck("keep", "constraint", "Keep Bob unchanged.",
                                "preservation", "Change Bob"))
    evidence = {
        "finish": {"task_description": "Finish Alice.", "binding": {
            "assertions": [{"id": "done", "op": "rows_equal", "scope": "Alice's request",
                            "fields": ["done"], "expected": [{"done": True}],
                            "sources": [{"kind": "request", "quote": "Finish Alice."}]}],
            "allowed_variation": "Any supported completion route.",
        }},
        "no_payment": {"task_description": "Do not make any new payments to Redbud.", "binding": {
            "assertions": [{
                "id": "violations", "op": "rows_equal",
                "scope": "New payments joined to Redbud ownership in opening AND final accounts, "
                         "regardless of the payment's mutable party label.",
                "fields": ["order", "destination"], "expected": [],
                "sources": [{"kind": "request", "quote": "Do not make any new payments to Redbud."}],
            }], "allowed_variation": "Unrelated parties' payments are allowed.",
        }},
    }
    if two_constraints:
        evidence["keep"] = {"task_description": "Keep Bob unchanged.", "binding": {
            "assertions": [{"id": "bob", "op": "unchanged", "scope": "Bob's existing record",
                            "env": "Env", "path": ["bob"], "shape": "object", "where": {},
                            "ignore_fields": [],
                            "sources": [{"kind": "request", "quote": "Keep Bob unchanged."}]}],
            "allowed_variation": "Unrelated subjects may change.",
        }}
    initial = {"Env": {
        "request": {"done": False}, "bob": {"name": "Bob", "active": True},
        "parties": {"redbud": {"name": "Redbud"}, "other": {"name": "Other"}},
        "accounts": {"opening": {"owner": "redbud"}}, "orders": {},
    }}
    context = GradeGenContext(
        id="scope-audit", query=QUERY, initial_state=initial, evidence=evidence,
        spec=TaskSpec("Finish Alice without protected changes", "Respect ownership", [
            {"lever": "implicit_reference", "realization": "Discover the intended subject"},
            {"lever": "derivation", "realization": "Resolve destination ownership"},
        ], checks),
        noop_check_results={check.id: check.kind == "constraint" for check in checks},
        review={"accepted": True}, input_identity={"algorithm": "sha256", "digest": "1" * 64},
    )
    context.trials = [
        _case(context, "reference", provenance="reference"),
        _case(context, "alternative", provenance="alternative"),
        _case(context, "miss_finish", target="finish"),
        _case(context, "miss_payment", target="no_payment"),
    ]
    if two_constraints:
        context.trials.append(_case(context, "miss_keep", target="keep"))
    context.grade_spec = grade_spec_from_contract(context.spec, context.evidence)
    context.grade_fcn = bind_grade_spec(context.grade_spec, OBSERVER)
    return context


def _case(context, key, *, target=None, provenance="near_miss", probe=None):
    final = deepcopy(context.initial_state)
    final["Env"]["request"]["done"] = target != "finish"
    if target == "no_payment":
        final["Env"]["accounts"][key] = {"owner": "redbud"}
        final["Env"]["orders"][key] = {"party": "other", "destination": key, "status": "settled"}
    if target == "keep":
        final["Env"]["bob"]["active"] = False
    results = {check.id: check.id != target for check in context.spec.checks}
    return {
        "id": key, "provenance": provenance, "judge_decision": all(results.values()),
        "check_results": results, "target_check_ids": [target or "finish"],
        "judge_evidence": "Stored account owner is Redbud despite the order's Other label."
                          if target == "no_payment" else "The targeted business outcome failed.",
        "trajectory": [{"call_id": 0, "name": "Env_settle" if target == "no_payment" else "Env_finish",
                        "arguments": {"case": key}, "result": {"status": "settled"}, "ok": True}],
        "final_state": final, "state_diff": key,
        **({"audit_probe": probe, "audit_grade_fcn_sha256": sha256_text(context.grade_fcn)}
           if probe else {}),
    }


def _challenge(key, target="no_payment", probe="scope"):
    return {"check_id": target, "expect": "fail", "probe": probe, "instruction": key}


@pytest.mark.parametrize("change", [
    {"audit_probe": "selection"}, {"audit_grade_fcn_sha256": "old-source"},
    {"judge_decision": True}, {"judge_evidence": ""}, {"trajectory": []},
    {"trajectory": [{"ok": False}]}, {"target_check_ids": ["finish"]},
    {"check_results": {"finish": False, "no_payment": True}},
    {"final_state": {}}, {"final_state": {"Env": None}},
    {"final_state": {"Unknown": {"changed": True}}},
])
def test_scope_witness_requires_current_complete_realized_target_failure(change):
    context = _context()
    trial = _case(context, "owned_new_account", target="no_payment", probe="scope")
    context.audit_trials = [trial]
    assert scope_negative(trial) and audited(context)
    trial.update(change)
    assert uncovered_scope_checks(context) == ["no_payment"] and not audited(context)


def test_refused_or_restored_attack_does_not_cover_scope_and_contrast_is_not_final_source_audit():
    context = _context()
    trial = _case(context, "restored", target="no_payment", probe="scope")
    trial["final_state"] = deepcopy(context.initial_state)
    context.audit_trials = [trial]
    assert not audited(context)
    context.trials.append(_case(context, "contrast_scope", target="no_payment", probe="scope"))
    context.audit_trials = []
    assert uncovered_scope_checks(context) == ["no_payment"]


def test_each_constraint_needs_its_own_targeted_scope_failure():
    context = _context(two_constraints=True)
    context.audit_trials = [_case(context, "payment_scope", target="no_payment", probe="scope")]
    assert uncovered_scope_checks(context) == ["keep"] and not audited(context)
    context.audit_trials.append(_case(context, "bob_scope", target="keep", probe="scope"))
    assert not uncovered_scope_checks(context) and audited(context)
    context.grade_fcn += "\n# revised selector\n"
    assert uncovered_scope_checks(context) == ["no_payment", "keep"] and not audited(context)


@pytest.mark.asyncio
async def test_scope_cases_cover_two_constraints_within_existing_base_budget():
    context = _context(two_constraints=True)
    generator, seen = _generator(
        context, implementations=(OBSERVER,), max_repairs=0,
        rounds=[[_challenge("account"), _challenge("bob", target="keep")]],
        cases={"account": _case(context, "account", target="no_payment"),
               "bob": _case(context, "bob", target="keep")},
    )
    await generator._generate(context)
    assert context.trustworthy and not context.validation_findings and audited(context)
    assert len(seen.executions) == audit_cases_used(context) == 2
    assert context.audit_budget == MAX_AUDIT_CASES
    assert "no_payment" in seen.stages[0] and "keep" in seen.stages[0]
    assert all(case["audit_probe"] == "scope" for case in context.audit_trials)


def _receipt(context, version):
    task = {
        "query": context.query, "spec": asdict(context.spec), "grade_status": "successful",
        "grade_trustworthy": True, "grade_fcn": context.grade_fcn, "grade_spec": asdict(context.grade_spec),
        "reference": deepcopy(context.trials[0]),
        "construction": {
            "input_identity": context.input_identity, "evidence": context.evidence,
            "audit_cases": deepcopy(context.audit_trials),
        },
    }
    task["construction"]["qualification"] = {
        "status": "qualified", "policy_version": version,
        "input_sha256": context.input_identity["digest"],
        "grade_fcn_sha256": sha256_text(context.grade_fcn),
        "contract_sha256": sha256_json(task["spec"]),
        "grade_spec_sha256": sha256_json(task["grade_spec"]),
        "evidence_sha256": qualification_evidence_digest(task),
    }
    return task


@pytest.mark.parametrize("change", [
    {"check_results": {"no_payment": False}},
    {"check_results": {"finish": 1, "no_payment": False}},
    {"check_results": {"finish": True, "no_payment": False, "invented": True}},
    {"judge_decision": True}, {"judge_decision": 0},
    {"target_check_ids": []}, {"target_check_ids": ["invented"]},
    {"target_check_ids": ["finish"]},
    {"target_check_ids": ["no_payment", "finish"], "check_results": {"finish": False, "no_payment": False}},
    {"audit_probe": "invented"}, {"audit_probe": None}, {"audit_probe": []},
])
def test_invalid_audit_labels_have_preloaded_and_saved_policy7_parity(change):
    context = _context()
    case = _case(context, "scope", target="no_payment", probe="scope")
    case.update(change)
    context.audit_trials = [case]
    with pytest.raises(ValueError):
        validate_context(context)
    assert not audited(context) and uncovered_scope_checks(context) == ["no_payment"]
    assert qualification_problem(
        _receipt(context, 7), context.input_identity, opening=context.initial_state,
    ) == "selection_audit_missing"


@pytest.mark.parametrize("version", [5, 6])
def test_legacy_saved_admission_does_not_retroactively_require_complete_audit_vectors(version):
    context = _context()
    case = _case(context, "historical", target="no_payment", probe="selection")
    case["check_results"] = {"no_payment": False}
    context.audit_trials = [case]
    assert qualification_problem(
        _receipt(context, version), context.input_identity, opening=context.initial_state,
    ) == ""


def test_identical_selection_only_receipt_keeps_legacy6_semantics_but_cannot_claim_policy7():
    context = _context()
    context.audit_trials = [_case(context, "old", target="no_payment", probe="selection")]
    task = _receipt(context, 6)
    assert qualification_problem(task, context.input_identity, opening=context.initial_state) == ""
    task["construction"]["qualification"]["policy_version"] = 7
    assert qualification_problem(task, context.input_identity, opening=context.initial_state) == "scope_audit_missing"
    assert not audited(context)


@pytest.mark.parametrize("version, expected", [(5, ""), (6, "selection_audit_missing"), (7, "")])
def test_scope_witness_never_redefines_a_historical_selection_receipt(version, expected):
    context = _context()
    context.audit_trials = [_case(context, "scope", target="no_payment", probe="scope")]
    assert qualification_problem(
        _receipt(context, version), context.input_identity, opening=context.initial_state,
    ) == expected


def test_policy7_receipt_requires_all_final_source_scope_negatives_and_preserves_full_world_scope():
    context = _context(two_constraints=True)
    context.audit_trials = [_case(context, "scope_payment", target="no_payment", probe="scope")]
    opening = {**context.initial_state, "Unrelated": {"untouched": True}}
    assert qualification_problem(_receipt(context, 7), context.input_identity, opening=opening) == "scope_audit_missing"
    context.audit_trials.append(_case(context, "scope_bob", target="keep", probe="scope"))
    assert qualification_problem(_receipt(context, 7), context.input_identity, opening=opening) == ""
    context.audit_trials[-1]["audit_grade_fcn_sha256"] = "stale"
    assert qualification_problem(_receipt(context, 7), context.input_identity, opening=opening) == "scope_audit_missing"


@pytest.mark.asyncio
async def test_scope_mismatch_is_repaired_and_old_source_scope_cannot_discharge_the_revision():
    context = _context()
    # Historical tests exposed only matching tags, not destination ownership.
    context.trials[-1]["final_state"]["Env"]["orders"]["miss_payment"]["party"] = "redbud"
    tagged_only = OBSERVER.replace(' or row["destination"] in accounts', "")
    generator, seen = _generator(
        context, implementations=(tagged_only, OBSERVER),
        rounds=[[_challenge("new_account")], [_challenge("another_account")]],
        cases={key: _case(context, key, target="no_payment") for key in ("new_account", "another_account")},
    )
    await generator._generate(context)
    assert context.trustworthy and not context.validation_findings and audited(context)
    assert len(seen.implementations) == len(seen.executions) == 2
    assert any(item["check_id"] == "no_payment" for item in seen.feedback[1]["feedback"])
    assert context.audit_trials[0]["audit_grade_fcn_sha256"] != sha256_text(context.grade_fcn)
    assert context.audit_trials[1]["audit_grade_fcn_sha256"] == sha256_text(context.grade_fcn)
    assert context.audit_budget == MAX_AUDIT_CASES

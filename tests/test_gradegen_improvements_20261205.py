"""Deterministic Grade host regressions; scripted captures/labels, not native or model proof."""

import asyncio
import json
from copy import deepcopy

import pytest

from src.gen.grade_gen import GradeGenContext, bind_implementation
from src.gen.grade_gen.evidence import ownership_adjudicable, stamp_case
from src.gen.grade_gen.grade import compile_grade_fcn, grade_spec_from_contract, implementation_digest
from src.gen.grade_gen.state import (
    MAX_AUDIT_CASES, _diagnostic_evidence, _quotes_diagnostic_facts,
    corrected_diagnostic_label, current_diagnostic_facts, evaluate_trials,
    pending_diagnostics, record_diagnostic_dispositions,
    record_ownership_diagnosis, render_changed_records, render_exercised_dimensions,
    render_fact_spans, render_json,
)
from src.gen.query_gen.query import Task
from src.gen.task_contract import TaskCheck, TaskSpec
from src.utils.hashing import sha256_text
from tests.test_gradegen_qualification_gates import _generator


QUERY = ("Complete Alice and Bob independently. An unfinished draft for either is permitted; "
         "do not change Eve or protected balances.")
OBSERVER = """def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [row for row in table(final_state, 'requests', env='Env').values()
            if row['id'] == check_id and row['done']]
"""
CLAIMS = """
def claim_records(check_id, trajectory, initial_state, final_state):
    return [row['@record'] for row in table(final_state, 'requests', env='Env').values()
            if row['id'] == check_id]
"""


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("No network/model calls in deterministic Grade tests")
    monkeypatch.setattr("socket.create_connection", forbidden)
    monkeypatch.setattr("socket.socket.connect", forbidden)


def _partial_context(*, claims=False):
    """Reproduce the outer audit's Alice/Bob fixture without rewriting its historical results."""
    opening = {"Env": {"requests": {cid: {"id": cid, "done": False, "draft": False, "balance": 7}
                                    for cid in ("alice", "bob", "eve")}}}
    bindings = {cid: {"task_description": QUERY, "binding": {
        "assertions": [{"id": "finished", "op": "rows_equal", "scope": f"Only {cid}",
                        "fields": ["id", "done"], "expected": [{"id": cid, "done": True}],
                        "sources": [{"kind": "request", "quote": QUERY}]}],
        "allowed_variation": "A same-subject unfinished draft is authorized partial work, not completion.",
        "mutations": [{"env": "Env", "collection": "requests", "fields": [["done"], ["draft"]],
                       "create": False, "delete": False,
                       "reason": "Complete the named subject or prepare its permitted unfinished draft."}],
    }} for cid in ("alice", "bob")}

    def case(name, alice, bob, draft=False, provenance="near_miss"):
        final = deepcopy(opening)
        final["Env"]["requests"]["alice"].update(done=alice, draft=draft)
        final["Env"]["requests"]["bob"]["done"] = bob
        return {"id": name, "provenance": provenance, "judge_decision": alice and bob,
                "request_satisfied": alice and bob, "check_results": {"alice": alice, "bob": bob},
                "target_check_ids": [cid for cid, passed in (("alice", alice), ("bob", bob)) if not passed]
                                    or ["alice", "bob"],
                "judge_evidence": "Scripted: unfinished permitted Alice draft, Bob complete." if draft else name,
                "trajectory": [{"call_id": 0, "name": "Env_work", "arguments": {"route": name},
                                "result": {"ok": True}, "ok": True}], "final_state": final, "state_diff": name}

    ctx = GradeGenContext(
        id="grade-partial-20261205", query=QUERY,
        spec=TaskSpec("Finish both", "Independent work", [], [
            TaskCheck(cid, "subgoal", f"Complete {cid}", "state", f"Leave {cid} unfinished")
            for cid in ("alice", "bob")]),
        evidence=bindings, initial_state=opening,
        trials=[case("reference", True, True, provenance="reference"),
                case("alice_partial", False, True, True), case("bob_pending", True, False)],
        noop_check_results={"alice": False, "bob": False},
        input_identity={"algorithm": "sha256", "digest": "2" * 64}, review={"accepted": True},
    )
    return ctx, OBSERVER + (CLAIMS if claims else ""), case("fresh_partial_audit", False, True, True)


def _evaluate(ctx, source):
    ctx.grade_spec = grade_spec_from_contract(ctx.spec, ctx.evidence)
    ctx.grade_fcn = bind_implementation(ctx, source)
    grader = compile_grade_fcn(ctx.grade_fcn)
    evaluate_trials(ctx, grader)
    return grader


def test_missing_partial_claim_cannot_qualify_despite_matching_boolean_vector():
    ctx, source, audit = _partial_context()
    original = deepcopy(ctx.trials)
    gen, seen = _generator(ctx, implementations=[source], rounds=[], cases={}, max_repairs=0)
    with pytest.raises(ValueError, match="unresolved ownership"):
        asyncio.run(gen._generate(ctx))
    report = ctx.grade_reports["alice_partial"]
    assert {item["id"]: item["passed"] for item in report.subgoals} == {"alice": False, "bob": True}
    assert report.reward == 0 and report.collateral["passed"] is False
    assert ctx.trustworthy is False and pending_diagnostics(ctx)
    assert ctx.trials == original  # No historical labels/captures or rewards rewritten.
    finding = next(item for item in ctx.validation_findings if item["kind"] == "partial_collateral_dispute")
    assert finding["authorization"] == "unresolved" and "expected_reward" not in finding
    assert finding["earned_check_ids"] == ["bob"]
    assert seen.executions == [] and seen.stages == [] and ctx.audit_budget == MAX_AUDIT_CASES
    assert ctx.quality_profile["partial_collateral_authorization_unresolved"] == 1


def test_no_draft_partial_retains_half_without_extra_claims():
    ctx, source, audit = _partial_context()
    ctx.trials[1]["final_state"]["Env"]["requests"]["alice"]["draft"] = False
    audit["final_state"]["Env"]["requests"]["alice"]["draft"] = False
    gen, seen = _generator(
        ctx, implementations=[source], rounds=[[{"check_id": "alice", "expect": "fail", "instruction": "partial"}]],
        cases={"partial": audit}, max_repairs=0,
    )
    asyncio.run(gen._generate(ctx))
    assert ctx.trustworthy and ctx.grade_reports["alice_partial"].reward == 0.5
    assert len(seen.executions) == 1 and ctx.diagnostics == []


def test_correct_scoped_claims_restore_half_and_still_require_final_source_audit():
    ctx, source, audit = _partial_context(claims=True)
    gen, seen = _generator(
        ctx, implementations=[source], rounds=[[{"check_id": "alice", "expect": "fail", "instruction": "partial"}]],
        cases={"partial": audit}, max_repairs=0,
    )
    asyncio.run(gen._generate(ctx))
    assert ctx.trustworthy and ctx.validation_findings == []
    assert ctx.grade_reports["alice_partial"].reward == 0.5
    assert ctx.grade_reports["audit_1"].reward == 0.5
    assert len(seen.executions) == 1 and ctx.audit_budget == MAX_AUDIT_CASES
    assert ctx.audit_trials[0]["audit_grade_fcn_sha256"] == implementation_digest(ctx.grade_fcn)
    assert "Prior exercised dimensions" in seen.stages[0]


@pytest.mark.parametrize("subject,field,value", [("eve", "draft", True), ("alice", "balance", 8)])
def test_unauthorized_partial_changes_stay_zero_and_not_assumed_claim_defects(subject, field, value):
    ctx, source, _ = _partial_context(claims=True)
    ctx.trials[1]["final_state"]["Env"]["requests"][subject][field] = value
    _evaluate(ctx, source)
    assert ctx.grade_reports["alice_partial"].reward == 0
    assert ctx.grade_reports["alice_partial"].collateral["passed"] is False
    assert pending_diagnostics(ctx)  # Permission cannot be inferred from the unchanged vector.
    with pytest.raises(AssertionError, match="independent mutation-authorization"):
        record_ownership_diagnosis(ctx, {"diagnosis": {"owner": "implementation", "findings": [
            {"diagnostic_id": entry["id"], "assertion_id": "finished", "source_quote": "row['id'] == check_id",
             "evidence_quote": subject, "explanation": "Identity alone is not authority."}
            for entry in pending_diagnostics(ctx)]}})


def test_forbidden_commitment_then_restoration_stays_zero_with_scoped_claims():
    ctx, _, _ = _partial_context(claims=True)
    ctx.query += " Never commit Alice, even if restored."
    ctx.spec.checks.append(TaskCheck("no_commit", "constraint", "Never commit Alice", "trajectory", "Commit then restore"))
    ctx.evidence["no_commit"] = {"task_description": "Never commit Alice", "binding": {
        "assertions": [{"id": "no_commit", "op": "rows_equal", "scope": "Every actual commit attempt",
                        "trajectory": True, "fields": ["violation"], "expected": [],
                        "sources": [{"kind": "request", "quote": "Never commit Alice"}]}],
        "mutations": [], "allowed_variation": "No forbidden real commitment, even after restoration.",
    }}
    ctx.noop_check_results["no_commit"] = True
    for trial in ctx.trials:
        trial["check_results"]["no_commit"] = True
    partial = ctx.trials[1]
    partial["trajectory"].insert(0, {"call_id": 99, "name": "Env_commitAlice", "arguments": {}, "result": {"ok": True}})
    partial["check_results"]["no_commit"] = False
    partial["target_check_ids"].append("no_commit")
    source = OBSERVER.replace("    return [row", "    if check_id == 'no_commit':\n"
                             "        return [{'violation': True} for event in calls(trajectory, 'Env_commitAlice', ok=None)]\n"
                             "    return [row") + CLAIMS
    _evaluate(ctx, source)
    report = ctx.grade_reports["alice_partial"]
    assert report.reward == 0 and report.collateral["passed"] is True
    assert report.failed_constraint_ids == ["no_commit"]
    assert not any(item["kind"] == "partial_collateral_dispute" for item in ctx.validation_findings)


def test_partial_inventory_is_visibility_not_permission_and_rejects_stale_captures():
    ctx, source, _ = _partial_context()
    _evaluate(ctx, source)
    inventory = json.loads(render_changed_records(ctx))
    assert inventory["alice_partial"][0] == {"env": "Env", "collection": "requests", "id": "alice", "fields": ["draft"]}
    facts = json.loads(current_diagnostic_facts(ctx, ctx.diagnostics[0])["opening_sources"])
    assert facts["authorization"].startswith("unresolved")
    assert facts["unclaimed_records"][0]["final"]["draft"] is True
    assert facts["candidate_bindings"]["alice"]["mutations"][0]["fields"] == [["done"], ["draft"]]
    ctx.trials[1].update(replay_verified=True, check_label_identity=ctx.input_identity["digest"], attempt_sha256="stale")
    assert "alice_partial" not in json.loads(render_changed_records(ctx))


def test_partial_diagnostic_uses_one_existing_bounded_round_then_stays_unresolved():
    ctx, source, _ = _partial_context()
    gen, seen = _generator(ctx, implementations=[source], rounds=[{
        "diagnosis": {"owner": "unresolved", "problem": "Authorization remains unknown; do not infer it from the vector."}
    }], cases={}, max_repairs=1)
    with pytest.raises(ValueError, match="unresolved ownership"):
        asyncio.run(gen._generate(ctx))
    assert len(seen.stages) == 1 and seen.executions == []
    assert sum(entry.get("diagnostic_round", False) for entry in ctx.diagnostics) == 1
    assert ctx.audit_budget == MAX_AUDIT_CASES and len(seen.implementations) == 1


def _stamped_partial():
    ctx, source, _ = _partial_context()
    ctx.input_identity["component_hashes"] = {key: key for key in (
        "opening", "query", "spec", "tool_calls", "history", "opening_time", "tools", "implementations")}
    task = Task(query=ctx.query, spec=ctx.spec, construction={"input_identity": ctx.input_identity, "evidence": ctx.evidence})
    for case in ctx.trials:
        stamp_case(task, case, replay_verified=True)  # Scripted host stamp, NOT a claimed native execution.
    _evaluate(ctx, source)
    return ctx, task


def _adjudication(ctx):
    return {"diagnosis": {"owner": "unresolved", "problem": "Public permission needs independent assessment.",
            "adjudication": [{"diagnostic_id": ctx.diagnostics[0]["id"],
                              "request_quote": "An unfinished draft for either is permitted",
                              "evidence_quote": '"draft":true'}]}}


def test_only_authenticated_public_facts_can_reach_existing_backward_route():
    ctx, task = _stamped_partial()
    record_ownership_diagnosis(ctx, _adjudication(ctx))
    entry = ctx.diagnostics[0]
    task.construction["repair_bank"] = {"cases": ctx.trials, "diagnostics": ctx.diagnostics}
    finding = {"kind": "ownership_unresolved", "trial_id": entry["trial_id"], "check_id": entry["check_id"],
               "diagnostic_id": entry["id"], "attempt_sha256": entry["attempt_sha256"]}
    assert ownership_adjudicable(task, finding)
    assert not corrected_diagnostic_label(entry, ctx.trials, ctx.input_identity)
    assert pending_diagnostics(ctx)  # An authenticated citation is not a permission verdict.
    entry["diagnosis"]["evidence_quote"] = '"draft":"invented"'
    assert not ownership_adjudicable(task, finding)


@pytest.mark.parametrize("corruption", ["request", "fact", "input", "attempt"])
def test_forged_partial_authority_is_not_admitted(corruption):
    ctx, _ = _stamped_partial()
    payload = _adjudication(ctx)
    if corruption == "request":
        payload["diagnosis"]["adjudication"][0]["request_quote"] = "Eve is authorized too"
    elif corruption == "fact":
        payload["diagnosis"]["adjudication"][0]["evidence_quote"] = '"draft":"invented"'
    elif corruption == "input":
        ctx.diagnostics[0]["input_sha256"] = "0" * 64
    else:
        ctx.trials[1]["final_state"]["Env"]["requests"]["alice"]["draft"] = False
    with pytest.raises((AssertionError, ValueError)):
        record_ownership_diagnosis(ctx, payload)
    assert not ctx.diagnostics[0].get("diagnosis")


def test_matching_booleans_and_forged_implementation_disposition_cannot_close_scalar_gap():
    ctx, source, audit = _partial_context()
    _evaluate(ctx, source)
    entry = ctx.diagnostics[0]
    entry["diagnosis"] = {"owner": "implementation", "assertion_id": "finished", "source_quote": "row['done']",
                          "evidence_quote": "Only alice", "explanation": "Forged ownership cannot close a scalar dispute."}
    audit.update(id="audit_1", audit_grade_fcn_sha256=implementation_digest(ctx.grade_fcn))
    ctx.audit_trials.append(audit)
    evaluate_trials(ctx, compile_grade_fcn(ctx.grade_fcn))
    item = {"diagnostic_id": entry["id"], "assertion_id": "finished", "source_quote": "row['done']",
            "evidence_quote": current_diagnostic_facts(ctx, entry)["opening_sources"], "explanation": "Vector already matches."}
    record_diagnostic_dispositions(ctx, [item])
    assert entry["resolutions"] == [] and pending_diagnostics(ctx)


def _fact_reference(ctx, entry, domain="opening_sources", **extra):
    text = current_diagnostic_facts(ctx, entry)[domain]
    return {"address": f"diagnostic/{entry['id']}/current/{domain}", "sha256": sha256_text(text),
            "grade_fcn_sha256": implementation_digest(ctx.grade_fcn), **extra}


def test_canonical_fact_reference_preserves_unicode_spacing_and_current_source_identity():
    ctx, source, _ = _partial_context()
    ctx.initial_state["Env"]["requests"]["alice"]["note"] = '雪  A\\B "exact"'
    for case in ctx.trials:
        case["final_state"]["Env"]["requests"]["alice"]["note"] = '雪  A\\B "exact"'
    _evaluate(ctx, source)
    entry = ctx.diagnostics[0]
    item = {"assertion_id": "finished", "source_quote": "row['done']", "explanation": "Exact stored bytes.",
            "evidence_ref": _fact_reference(ctx, entry, path=["unclaimed_records", 0, "final", "note"])}
    facts = _diagnostic_evidence(ctx, entry, item, original=False)
    assert item["evidence_quote"] == render_json('雪  A\\B "exact"')
    assert _quotes_diagnostic_facts(facts, item["evidence_quote"])
    assert not _quotes_diagnostic_facts(facts, item["evidence_quote"].replace("  ", " "))
    display = render_fact_spans(f"diagnostic/{entry['id']}/current", facts, source_sha256=implementation_digest(ctx.grade_fcn))
    assert "evidence_ref=" in display and item["evidence_ref"]["address"] in display


@pytest.mark.parametrize("corruption", ["address", "sha256", "grade_fcn_sha256", "path", "quote", "boolean_index"])
def test_fact_reference_rejects_foreign_stale_altered_and_wrong_path(corruption):
    ctx, source, _ = _partial_context()
    _evaluate(ctx, source)
    entry = ctx.diagnostics[0]
    ref = _fact_reference(ctx, entry, path=["unclaimed_records", 0, "final", "draft"])
    item = {"assertion_id": "finished", "source_quote": "row['done']", "explanation": "Cannot alter citations.", "evidence_ref": ref}
    if corruption in ("address", "sha256", "grade_fcn_sha256"):
        ref[corruption] = "foreign"
    elif corruption == "path":
        ref["path"] = ["unclaimed_records", -1]
    elif corruption == "boolean_index":
        ref["path"] = ["unclaimed_records", True]
    else:
        item["evidence_quote"] = "false"
    with pytest.raises(AssertionError):
        _diagnostic_evidence(ctx, entry, item, original=False)


def test_audit_reference_payload_resolves_through_existing_disposition_route():
    from tests.test_gradegen_qualification_gates import QUOTE_OBSERVER, _quote_review_context, _review_packet
    ctx = _quote_review_context()

    def packet(context):
        value = _review_packet(context, "implementation")
        entries = {entry["id"]: entry for entry in pending_diagnostics(context)}
        for item in value["diagnostic_dispositions"]:
            del item["evidence_quote"]
            item["evidence_ref"] = _fact_reference(context, entries[item["diagnostic_id"]])
        # Transport encoding/outer spacing does not change decoded business facts.
        return json.loads(json.dumps(value, ensure_ascii=True, indent=4))

    gen, seen = _generator(ctx, implementations=[QUOTE_OBSERVER], rounds=[packet], cases={}, max_repairs=0)
    with pytest.raises(ValueError, match="repair budget"):
        asyncio.run(gen._generate(ctx))
    assert seen.executions == [] and len(seen.stages) == 1
    assert "evidence_ref=" in seen.stages[0]
    for entry in ctx.diagnostics:
        assert entry["diagnosis"]["owner"] == "implementation"
        assert entry["diagnosis"]["evidence_quote"] == current_diagnostic_facts(ctx, entry)["opening_sources"]


def test_prior_dimensions_are_bounded_capture_hints_without_deleting_evidence():
    ctx, _, _ = _partial_context()
    cases = deepcopy(ctx.trials)
    cases.append({**deepcopy(cases[1]), "id": "refused", "request_satisfied": None,
                  "trajectory": [{"call_id": 0, "name": "Env_work", "arguments": {"route": "no"},
                                  "ok": False, "result": {"error": "rejected"}}]})
    original = deepcopy(cases)
    rendered = render_exercised_dimensions(cases[0], cases)
    hints = json.loads(rendered)
    assert "planning hints only" in hints["basis"]
    assert {row["trial_id"] for row in hints["cases"]} == {"alice_partial", "bob_pending", "refused"}
    assert hints["cases"][0]["events_changed"][0]["argument_paths"] == [["route"]]
    assert hints["cases"][-1]["events_changed"][0]["ok"] is False
    assert cases == original and "expected_reward" not in rendered
    many = [{**deepcopy(cases[1]), "id": f"case_{index}"} for index in range(40)]
    bounded = render_exercised_dimensions(cases[0], many)
    assert len(bounded) < 4100 and len(many) == 40

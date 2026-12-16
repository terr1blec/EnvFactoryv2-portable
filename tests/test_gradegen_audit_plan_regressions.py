"""Audited GradeGen fixes: host comparisons, coverage and conservative collateral claims."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.gen.grade_gen import state
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.gen.grade_gen.helpers import _gg_same, _gg_unclaimed, inactive_claims, table


def preserved(*, path=None, where=None, ignored=None, shape="collection"):
    return {"id": "kept", "op": "unchanged", "scope": "Protected records",
            "env": "Env", "path": path or ["rows"], "shape": shape,
            "where": where or {}, "ignore_fields": ignored or [],
            "sources": [{"kind": "request", "quote": "Keep records unchanged."}]}


def facts(expected=None):
    return {"id": "facts", "op": "rows_equal", "scope": "Selected request",
            "fields": ["done"], "expected": [{"done": True}] if expected is None else expected,
            "sources": [{"kind": "request", "quote": "Finish."}]}


def grader(assertions, observer, *, any_of=None):
    binding = {"assertions": assertions, "allowed_variation": "Only authorized changes"}
    if any_of:
        binding["any_of"] = any_of
    return compile_grade_fcn(bind_grade_spec(
        GradeSpec(subgoals=[CheckSpec("finish", "Finish.", binding)]), observer, drift={}))


@pytest.mark.parametrize("left,right,equal", [
    ("2026-11-20T13:00:00Z", "2026-11-20T08:00:00-05:00", True),
    ("2026-11-20T13:00:00.000000+00:00", "2026-11-20T14:00:00+01:00", True),
    ("2026-11-20T13:00:00.000001Z", "2026-11-20T13:00:00Z", False),
    ("2026-11-20T13:00:00", "2026-11-20T13:00:00Z", False),
    ("2026-11-20", "2026-11-20T00:00:00Z", False),
    ("2026-11-20T13:00:00Z", "2026-11-20T08:00:00+05:00", False),
    ("not-a-date", "NOT-A-DATE", False),
    ("id:a", "id:A", False),
    (True, 1, False),
])
def test_aware_instants_only_compare_as_utc(left, right, equal):
    assert _gg_same(left, right) is equal
    assert _gg_same({"at": [left]}, {"at": [right]}) is equal


def test_injected_host_aware_instant_comparison():
    assertion = facts()
    assertion.update(fields=["at"], expected=[{"at": "2026-11-20T13:00:00Z"}])
    code = 'def observe(c, a, t, i, f):\n    return [{"at": f["at"]}]\n'
    compiled = grader([assertion], code)
    assert compiled.evaluate([], {}, {"at": "2026-11-20T08:00:00-05:00"}).success
    assert not compiled.evaluate([], {}, {"at": "2026-11-20T13:00:00"}).success


@pytest.mark.parametrize("change", ["order", "result", "upstream"])
def test_variation_uses_ordered_result_bearing_trace_not_action_counter(change):
    from test_gradegen_supported_variations import context, case
    ctx = context([case()])
    trace = [{"call_id": 0, "name": "env_prepare", "arguments": {"value": 1}, "result": {"ready": 1}},
             {"call_id": 1, "name": "env_finish", "arguments": {}, "result": {"done": True}}]
    ctx.trials[0]["trajectory"] = deepcopy(trace)
    ctx.trials[1]["trajectory"] = deepcopy(trace)
    if change == "order":
        ctx.trials[1]["trajectory"].reverse()
    elif change == "result":
        ctx.trials[1]["trajectory"][-1]["result"] = {"done": True, "id": "other"}
    else:
        ctx.trials[1]["trajectory"][0]["arguments"] = {"value": 2}
    # Declared env_correct is public authority; it need not be a differing write.
    assert not state.uncovered_variations(ctx)
    ctx.trials[1]["trajectory"] = deepcopy(trace)
    assert state.uncovered_variations(ctx) == ["finish/recover"]


@pytest.mark.parametrize("variant,exempt", [
    ("pure", True), ("any_host", True), ("mixed", False), ("alternative_observer", False),
    ("trajectory", False), ("no_refusal", False), ("noop_false", False), ("empty", False),
    ("subgoal", False),
])
def test_refusal_exemption_requires_only_host_owned_preservation(variant, exempt):
    binding = {"assertions": [preserved()]}
    ctx = SimpleNamespace(
        spec=SimpleNamespace(checks=[SimpleNamespace(id="keep", kind="constraint")]),
        evidence={"keep": {"binding": binding}}, noop_check_results={"keep": True},
        env_refused_checks=["keep"], trials=[], audit_trials=[])
    if variant == "any_host":
        binding["any_of"] = [[preserved(path=["other"])]]
    elif variant == "mixed":
        binding["assertions"].append(facts())
    elif variant == "alternative_observer":
        binding["any_of"] = [[facts()]]
    elif variant == "trajectory":
        binding["assertions"][0]["trajectory"] = True
    elif variant == "no_refusal":
        ctx.env_refused_checks = []
    elif variant == "noop_false":
        ctx.noop_check_results["keep"] = False
    elif variant == "empty":
        binding["assertions"] = []
    elif variant == "subgoal":
        ctx.spec.checks[0].kind = "subgoal"
    assert state.uncovered_checks(ctx) == ([] if exempt else ["keep"])


def test_host_unchanged_mismatch_routes_to_contract_review_without_python_repair():
    from test_gradegen_qualification_gates import _contract_context, _generator, CONTRACT_PRODUCER
    ctx = _contract_context()
    ctx.initial_state["Env"]["rows"] = {"one": {"amount": 1}}
    for trial in ctx.trials:
        trial["final_state"]["Env"]["rows"] = {"one": {"amount": 1}}
    ctx.trials[1]["final_state"]["Env"]["rows"]["one"]["amount"] = 2
    assertion = preserved()
    assertion["sources"] = [{"kind": "request", "quote": ctx.query}]
    ctx.evidence["finish"]["binding"]["assertions"].append(assertion)
    generation, seen = _generator(ctx, implementations=[CONTRACT_PRODUCER], rounds=[], cases={})
    with pytest.raises(ValueError, match="contract review"):
        asyncio.run(generation._generate(ctx))
    assert len(seen.implementations) == 1
    assert not seen.executions
    assert any(f["kind"] == "contract_gap" and f["trial_id"] == "alternative"
               for f in ctx.validation_findings)
    assert not any(f["kind"] == "check_mismatch" and f["trial_id"] == "alternative"
                   for f in ctx.validation_findings)


def test_observer_alternative_failure_is_not_misclassified_as_host_contract_gap():
    initial = {"Env": {"rows": {"one": {"amount": 1}}}}
    final = {"Env": {"rows": {"one": {"amount": 2}}}}
    binding = {"assertions": [preserved()], "any_of": [[facts()]]}
    compiled = grader([preserved()], 'def observe(c, a, t, i, f):\n    return []\n', any_of=[[facts()]])
    report = compiled.evaluate([], initial, final)
    trial = {"judge_decision": True, "request_satisfied": True,
             "check_results": {"finish": True}, "final_state": final}
    findings = state._check_mismatches(trial, report, "alternative",
                                      evidence={"finish": {"binding": binding}}, initial=initial)
    assert findings[0]["kind"] == "check_mismatch"


def audit_packet(calls):
    return {"challenges": [{"check_id": "finish", "expect": "pass", "instruction": "Alternate route",
                            "edit": {"tool_calls": calls, "reply": "Done"}}]}


def test_audit_precheck_rejects_existing_resolved_actions_and_packet_duplicates():
    plan = [{"id": "base", "tool": "env_set", "arguments": {"value": 1}}]
    calls = [{"id": "new", "tool": "env_set", "arguments": {"value": 2}}]
    previous = {"id": "old", "trajectory": [{"call_id": 0, "name": "env_set", "arguments": {"value": 2}, "result": {}}]}
    kwargs = dict(check_ids=["finish"], remaining=2, plan=plan, tools={"env_set"})
    with pytest.raises(AssertionError, match="duplicates"):
        state.parse_audit(audit_packet(calls), trials=[previous], **kwargs)
    packet = audit_packet(calls)
    packet["challenges"] *= 2
    with pytest.raises(AssertionError, match="duplicates"):
        state.parse_audit(packet, **kwargs)
    assert state.parse_audit(audit_packet(calls), **kwargs)


def test_audit_precheck_detects_symbolic_dependency_plan_with_renamed_ids():
    calls = [{"id": "read", "tool": "env_get", "arguments": {}},
             {"id": "write", "tool": "env_set", "arguments": {"id": {"$from": {"call": "read", "path": ["id"]}}}}]
    renamed = deepcopy(calls)
    renamed[0]["id"] = "new_read"
    renamed[1]["id"] = "new_write"
    renamed[1]["arguments"]["id"]["$from"]["call"] = "new_read"
    prior = {"tool_calls": calls, "trajectory": []}
    plan = [{"id": "other", "tool": "env_set", "arguments": {"id": "other"}}]
    with pytest.raises(AssertionError, match="duplicates"):
        state.parse_audit(audit_packet(renamed), check_ids=["finish"], remaining=1,
                          plan=plan, tools={"env_get", "env_set"}, trials=[prior])


def test_audit_patch_syntax_and_argument_type_distinction():
    plan = [{"id": "set", "tool": "env_set", "arguments": {"value": 0, "keep": "yes", "drop": 1}}]
    packet = audit_packet([{"patch": "set", "set": {"value": True}, "delete": ["drop"]}])
    previous = {"trajectory": [{"call_id": 0, "name": "env_set", "arguments": {"value": 1, "keep": "yes"}, "result": {}}]}
    parsed = state.parse_audit(packet, check_ids=["finish"], remaining=1,
                              plan=plan, tools={"env_set"}, trials=[previous])
    assert parsed[0]["edit"]["tool_calls"][0]["arguments"] == {"value": True, "keep": "yes"}


def test_rogue_probe_preserves_opening_relationship_identifiers():
    source = {"id": "row-1", "parent_id": "p-1", "case_reference": "case-1", "fund_code": "FUND",
              "generated_reference": "new-1", "is_current": True, "amount": 2}
    rogue = state._build_rogue_row(source, rec_id="row-1", rogue_id="rogue",
                                 initial_tokens={"p-1", "case-1", "FUND"})
    assert [rogue[key] for key in ("parent_id", "case_reference", "fund_code")] == ["p-1", "case-1", "FUND"]
    assert rogue["id"] == "rogue" and rogue["is_current"] is False and rogue["amount"] != 2
    assert rogue["generated_reference"] != "new-1"


@pytest.mark.parametrize("collection", ["events", "audit", "business_events", "audit_entries", "notifications"])
@pytest.mark.parametrize("shape", ["dict", "list"])
def test_log_like_collection_names_never_authorize_added_business_objects(collection, shape):
    row = {"id": "unauthorized", "kind": "transfer", "amount": 100}
    final = {"Env": {collection: {"unauthorized": row} if shape == "dict" else [row]}}
    assert _gg_unclaimed(set(), {}, {"Env": {}}, final) == [
        {"env": "Env", "collection": collection, "id": "unauthorized", "added": True}]


def test_passing_unchanged_waives_only_exact_ignored_field_updates():
    initial = {"Env": {"rows": {"a": {"owner": "Alice", "amount": 1, "mirrored_at": "old"},
                               "b": {"owner": "Bob", "amount": 2, "mirrored_at": "old"}}}}
    final = deepcopy(initial)
    final["Env"]["rows"]["a"]["mirrored_at"] = "new"
    compiled = grader([preserved(where={"owner": "Alice"}, ignored=["mirrored_at"])],
                      'def observe(c, a, t, i, f):\n    raise AssertionError("host-owned")\n')
    assert compiled.evaluate([], initial, final).success
    for mutation in ("sibling", "amount", "delete", "add", "new_field", "reparent"):
        changed = deepcopy(final)
        if mutation == "sibling":
            changed["Env"]["rows"]["b"]["mirrored_at"] = "new"
        elif mutation == "amount":
            changed["Env"]["rows"]["a"]["amount"] = 99
        elif mutation == "delete":
            del changed["Env"]["rows"]["a"]
        elif mutation == "add":
            changed["Env"]["rows"]["c"] = {"owner": "Bob", "mirrored_at": "new"}
        elif mutation == "new_field":
            changed["Env"]["rows"]["a"]["published"] = True
        else:
            changed["Env"]["rows"]["a"]["owner"] = "Bob"
        report = compiled.evaluate([], initial, changed)
        assert not report.error and not report.success, mutation


def test_failed_preservation_branch_does_not_lend_ignored_field_claims_to_winner():
    first = [preserved(ignored=["note"]), facts()]
    alternate = [dict(facts(), id="other")]
    compiled = grader(first, 'def observe(c, a, t, i, f):\n    return [{"done": True}] if a == "other" else []\n',
                      any_of=[alternate])
    initial = {"Env": {"rows": {"one": {"note": "old"}}}}
    final = {"Env": {"rows": {"one": {"note": "changed"}}}}
    assert not compiled.evaluate([], initial, final).success


DELETED_OBSERVER = '''def observe(c, a, t, i, f):
    rows = table(f, "drafts", env="Env")
    claims = inactive_claims(rows, initial_rows=table(i, "drafts", env="Env"),
                             status_field="status", allowed={"discarded"},
                             check=lambda row: row.get("owner") == "Alice")
    violations = [row for row in rows.values() if row.get("owner") == "Alice" and row.get("status") != "discarded"]
    return [*violations, {"@record": claims}]
'''


def test_claim_only_rows_allow_empty_projection_and_deleted_inactive_drafts_without_sibling_waivers():
    compiled = grader([facts(expected=[])], DELETED_OBSERVER)
    initial = {"Env": {"drafts": {"d": {"owner": "Alice", "status": "discarded"},
                                 "b": {"owner": "Bob", "status": "discarded"},
                                 "x": {"owner": "Bob", "status": "active"}}}}
    final = deepcopy(initial)
    del final["Env"]["drafts"]["d"]
    assert compiled.evaluate([], initial, final).success
    for mutation in ("active", "other_subject", "sibling_add", "sibling_update", "revive"):
        changed = deepcopy(final)
        if mutation == "active":
            del changed["Env"]["drafts"]["x"]
        elif mutation == "other_subject":
            del changed["Env"]["drafts"]["b"]
        elif mutation == "sibling_add":
            changed["Env"]["drafts"]["rogue"] = {"owner": "Bob", "status": "active"}
        elif mutation == "sibling_update":
            changed["Env"]["drafts"]["b"]["amount"] = 99
        else:
            changed["Env"]["drafts"]["d"] = {"owner": "Alice", "status": "active"}
        report = compiled.evaluate([], initial, changed)
        assert not report.error and not report.success, mutation


def test_partial_business_row_is_not_a_claim_only_row():
    compiled = grader([facts(expected=[])], 'def observe(c, a, t, i, f):\n    return [{"@record": [], "wrong": 1}]\n')
    assert not compiled.evaluate([], {}, {}).success
    malformed = grader([facts(expected=[])], 'def observe(c, a, t, i, f):\n    return [{"@record": "all"}]\n')
    assert malformed.evaluate([], {}, {}).error


def test_deleted_versioned_draft_requires_latest_opening_inactivity():
    initial = {"Env": {"drafts": {"d": [{"status": "discarded"}, {"status": "active"}]}}}
    assert inactive_claims({}, initial_rows=table(initial, "drafts", env="Env"),
                           status_field="status", allowed={"discarded"}) == []


def test_claim_only_rows_cannot_hide_bulk_sibling_claiming_from_cpu_probe():
    from test_gradegen_qualification_gates import _collateral_context
    ctx = _collateral_context()
    assertion = ctx.evidence["finish"]["binding"]["assertions"][0]
    assertion.update(op="rows_equal", expected=[])
    assertion.pop("extras")
    source = ('def observe(c, a, t, i, f):\n'
              '    return [{"@record": [row["@record"] for row in table(f, "requests", env="Env").values()]}]\n')
    compiled = grader([assertion], source)
    reference = ctx.trials[0]
    ctx.grade_reports = {reference["id"]: compiled.evaluate(reference["trajectory"], ctx.initial_state,
                                                          reference["final_state"])}
    findings = state.bulk_claim_findings(ctx, compiled, [reference])
    assert findings and findings[0]["kind"] == "bulk_claim_defect"


@pytest.mark.parametrize("mode", ["always", "risk_based", "off"])
def test_querygen_grader_hook_preserves_configured_audit_mode(monkeypatch, mode):
    from src.gen.query_gen import evidence
    original = SimpleNamespace(config=SimpleNamespace(audit_mode=mode, max_repairs=3),
                               _implement_grade=None, _audit_grade=None)
    gen = SimpleNamespace(grade_gen=original)
    seen = []

    async def generate(scoped, *_args):
        seen.append(scoped.grade_gen.config.audit_mode)
        assert scoped.grade_gen.config is not original.config

    monkeypatch.setattr(evidence.evidence, "generate_grader", generate)
    asyncio.run(evidence.generate_grader(gen, object(), object(), None, lambda *_: None))
    assert seen == [mode]
    assert original.config.audit_mode == mode and original.config.max_repairs == 3

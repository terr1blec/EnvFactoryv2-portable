"""Regression tests covering all P0 and P1 defects from the independent 6-way audit."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from src.data.process_data import _family_metadata, split_raw_data
from src.gen import Gen, GenConfig
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext
from src.gen.grade_gen.bindings import (
    clause_binding_problems,
    validate_binding,
    validate_binding_paths,
)
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec
from src.gen.grade_gen.helpers import (
    _gg_claims,
    _gg_match_predicate,
    _gg_unclaimed,
    faithful_mirror_claims,
)
from src.gen.grade_gen.state import parse_json_object, validate_context
from src.gen.query_gen.blind_collision import (
    BlindAttempt,
    detect_observability_stall,
    run_blind_collision,
)
from src.gen.query_gen.compaction import compact_tool_payload
from src.gen.query_gen.propose import (
    _auto_sync_uncovered_choices,
    _auto_unpin_generated_ids,
    _pinned_generated_id_problems,
)
from src.gen.task_contract import TaskCheck, TaskSpec
from src.gen.query_gen.value_grounding import frozen_value_targets, value_source_catalog
from src.rewards.answer_delivery import contract_from_bindings, contract_problems, evaluate_delivery
from src.rewards.grade_runtime import compile_grade_fcn


# ---------------------------------------------------------------------------
# P0 #2: any_of path validation, value grounding, clause ledger & observer AST
# ---------------------------------------------------------------------------

def test_any_of_branch_is_validated_for_paths_grounding_clauses_and_observer():
    request = "Approve PO-100 or escalate."
    bad_branch_binding = validate_binding(
        {
            "allowed_variation": "Approve or escalate.",
            "assertions": [
                {
                    "id": "approve_po",
                    "op": "rows_equal",
                    "scope": "Procurement.orders PO-100",
                    "sources": [{"kind": "request", "quote": "Approve PO-100"}],
                    "fields": ["id", "status"],
                    "expected": [{"id": "PO-100", "status": "APPROVED"}],
                }
            ],
            "any_of": [
                [
                    {
                        "id": "bogus_noop",
                        "op": "unchanged",
                        "scope": "Nonexistent table",
                        "sources": [{"kind": "request", "quote": "escalate"}],
                        "env": "Procurement",
                        "path": ["unrelated_table"],
                        "shape": "collection",
                        "where": {},
                        "ignore_fields": [],
                    }
                ]
            ],
        },
        request,
    )
    initial = {"Procurement": {"orders": {"PO-100": {"id": "PO-100", "status": "PENDING"}}}}
    # 1) validate_binding_paths MUST reject nonexistent path inside any_of!
    with pytest.raises(Exception, match="unrelated_table"):
        validate_binding_paths({"approve": {"binding": bad_branch_binding}}, initial)

    # 2) value_grounding MUST include cells inside any_of branches!
    alt_binding = validate_binding(
        {
            "allowed_variation": "Approve or escalate.",
            "assertions": [
                {
                    "id": "approve_po",
                    "op": "rows_equal",
                    "scope": "Procurement.orders PO-100",
                    "sources": [{"kind": "request", "quote": "Approve PO-100"}],
                    "fields": ["id", "status"],
                    "expected": [{"id": "PO-100", "status": "APPROVED"}],
                }
            ],
            "any_of": [
                [
                    {
                        "id": "esc_row",
                        "op": "rows_equal",
                        "scope": "Procurement.escalations",
                        "sources": [{"kind": "request", "quote": "escalate"}],
                        "fields": ["id", "approver"],
                        "expected": [{"id": "ESC-1", "approver": "MADE_UP_PERSON"}],
                    }
                ]
            ],
        },
        request,
    )
    targets = frozen_value_targets({"approve": {"binding": alt_binding}})
    assert any(t["assertion_id"] == "esc_row" and t["field"] == "approver" for t in targets)
    catalog = value_source_catalog({"approve": {"binding": alt_binding}})
    assert any(c["assertion_id"] == "esc_row" for c in catalog)

    # 3) clause_binding_problems MUST reject a mandatory field enforced in only ONE branch of any_of!
    problems = clause_binding_problems(
        {"approve": {"approve_po": ["status"], "esc_row": ["approver"]}},
        {"Procurement.orders.status": ["approve", "approve_po", "status"]},
        {"approve": {"binding": alt_binding}},
    )
    assert any("not enforced across all branches" in p for p in problems)

    # 4) bind_grade_spec MUST reject an observer dispatching on assertion_id that forgets an any_of branch!
    gs = GradeSpec(constraints=[], subgoals=[CheckSpec(id="approve", description="Approve", binding=alt_binding)])
    incomplete_observer = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if assertion_id == "approve_po":
        return [{"id": "PO-100", "status": "APPROVED"}]
    raise KeyError(assertion_id)
"""
    with pytest.raises(ValueError, match="esc_row"):
        bind_grade_spec(gs, incomplete_observer, drift={})


# ---------------------------------------------------------------------------
# P0 #3: predicates on identity fields + risk_based audit trigger
# ---------------------------------------------------------------------------

def test_predicates_cannot_unpin_primary_or_sole_identity_fields():
    request = "Approve purchase order PO-100."
    # Bare "id" predicate MUST be rejected.
    with pytest.raises(Exception, match="primary identity field"):
        validate_binding(
            {
                "allowed_variation": "Approve PO-100.",
                "assertions": [
                    {
                        "id": "po_ok",
                        "op": "rows_include",
                        "scope": "Procurement.orders",
                        "sources": [{"kind": "request", "quote": "PO-100"}],
                        "fields": ["id", "status"],
                        "expected": [{"id": "PO-100", "status": "APPROVED"}],
                        "predicates": {"id": {"op": "non_empty"}},
                        "extras": "Other POs may exist.",
                    }
                ],
            },
            request,
        )

    # Sole *_id field predicate MUST be rejected.
    with pytest.raises(Exception, match="another non-predicated identity field"):
        validate_binding(
            {
                "allowed_variation": "Approve PO-100.",
                "assertions": [
                    {
                        "id": "po_ok",
                        "op": "rows_equal",
                        "scope": "Procurement.orders",
                        "sources": [{"kind": "request", "quote": "PO-100"}],
                        "fields": ["po_id", "status"],
                        "expected": [{"po_id": "PO-100", "status": "APPROVED"}],
                        "predicates": {"po_id": {"op": "non_empty"}},
                    }
                ],
            },
            request,
        )


def test_risk_based_audit_requires_audit_when_predicates_present(tmp_path):
    request = "Approve ATM-0142."
    binding = validate_binding(
        {
            "allowed_variation": "Any non-empty allocation_id for ATM-0142.",
            "assertions": [
                {
                    "id": "alloc",
                    "op": "rows_equal",
                    "scope": "Env.allocations",
                    "sources": [{"kind": "request", "quote": "ATM-0142"}],
                    "fields": ["allocation_id", "site_id", "status"],
                    "expected": [{"allocation_id": "A-1", "site_id": "ATM-0142", "status": "APPROVED"}],
                    "predicates": {"allocation_id": {"op": "non_empty"}},
                }
            ],
        },
        request,
    )
    spec = TaskSpec(
        goal="Approve ATM-0142",
        rationale="Approve allocation",
        checks=[TaskCheck(id="alloc_ok", kind="subgoal", intent="Approve", evidence_kind="state", mistake="Skip")],
        levers=[
            {"lever": "implicit_reference", "realization": "By site_id"},
            {"lever": "prerequisite", "realization": "Read state"},
        ],
    )
    gs = GradeSpec(constraints=[], subgoals=[CheckSpec(id="alloc_ok", description="Approve", binding=binding)])
    observer = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [
        {"allocation_id": r["allocation_id"], "site_id": r["site_id"], "status": r["status"], "@record": r["@record"]}
        for r in table(final_state, "allocations", env="Env").values()
    ]
"""
    code = bind_grade_spec(gs, observer, drift={})
    initial = {"Env": {"allocations": {}}}
    final_ok = {"Env": {"allocations": {"A-1": {"allocation_id": "A-1", "site_id": "ATM-0142", "status": "APPROVED"}}}}

    gg = GradeGen(GradeGenConfig(log_folder=tmp_path / "gg", audit_mode="risk_based"))
    audit_called = False

    async def _impl(*a, **kw):
        return code

    async def _audit(context, grade_fcn, sub_id):
        nonlocal audit_called
        audit_called = True
        # Stop after recording that AuditAgent was invoked (without admitting a fake audit trial).
        context.audit_budget = 0

    gg._implement_grade = _impl  # type: ignore[method-assign]
    gg._audit_grade = _audit  # type: ignore[method-assign]
    ctx = GradeGenContext(
        id="pred-audit", run_id="0:0", query=request, spec=spec,
        evidence={"alloc_ok": {"task_description": request, "binding": binding}},
        initial_state=initial,
        trials=[
            {"id": "reference", "provenance": "reference", "trajectory": [], "final_state": final_ok,
             "judge_decision": True, "check_results": {"alloc_ok": True}, "request_satisfied": True,
             "target_check_ids": ["alloc_ok"]},
            {"id": "nm", "provenance": "near_miss", "trajectory": [], "final_state": initial,
             "judge_decision": False, "check_results": {"alloc_ok": False}, "request_satisfied": False,
             "target_check_ids": ["alloc_ok"]},
        ],
        noop_check_results={"alloc_ok": False},
        input_identity={"algorithm": "sha256", "digest": "b" * 64},
        review={"accepted": True},
    )
    with pytest.raises(ValueError, match="admitted Audit case"):
        asyncio.run(gg._generate(ctx))
    assert audit_called is True


# ---------------------------------------------------------------------------
# P0 #4: shaped_reward never overrides authoritative passed or inverts XOR
# ---------------------------------------------------------------------------

def test_shaped_reward_never_overrides_failed_subgoal_or_inverts_xor():
    code = """
CONSTRAINTS = []
SUBGOALS = [{"id": "xor_goal", "description": "Exactly one of A or B"}]

def evaluate(trajectory, initial_state, final_state):
    a = bool(final_state.get("a"))
    b = bool(final_state.get("b"))
    passed = (a != b)
    return {
        "constraints": [],
        "subgoals": [{
            "id": "xor_goal",
            "passed": passed,
            "evidence": {"a": {"passed": a}, "b": {"passed": b}},
        }],
    }
"""
    gf = compile_grade_fcn(code)
    # Valid XOR (a=True, b=False) -> passed=True MUST score 1.0 (not 0.5!).
    ok_rep = gf.evaluate([], {}, {"a": True, "b": False})
    assert ok_rep.success is True and ok_rep.reward == 1.0 and ok_rep.shaped_reward == 1.0

    # Invalid XOR (a=True, b=True) -> passed=False MUST score 0.0 (not 1.0!).
    bad_rep = gf.evaluate([], {}, {"a": True, "b": True})
    assert bad_rep.success is False and bad_rep.reward == 0.0 and bad_rep.shaped_reward == 0.0


# ---------------------------------------------------------------------------
# P0 #5: no-op + answer_facts fuse blocks mutating write tasks, allows readonly
# ---------------------------------------------------------------------------

def test_noop_answer_facts_fuse_blocks_mutating_write_task_and_allows_readonly():
    request = "Report status for PO-100."
    binding = validate_binding(
        {
            "allowed_variation": "Report PO-100 status.",
            "assertions": [
                {
                    "id": "po_row",
                    "op": "rows_equal",
                    "scope": "Env.orders PO-100",
                    "sources": [{"kind": "request", "quote": "PO-100"}],
                    "fields": ["order_id", "status"],
                    "expected": [{"order_id": "PO-100", "status": "OPEN"}],
                }
            ],
            "answer_facts": [
                {
                    "assertion": "po_row",
                    "quote": "Report status for PO-100",
                    "key": "order_id",
                    "fields": {"order_id": "id", "status": "status"},
                }
            ],
        },
        request,
    )
    spec = TaskSpec(
        goal="Report PO-100",
        rationale="Readonly report",
        checks=[TaskCheck(id="report_po", kind="subgoal", intent="Report PO-100", evidence_kind="state", mistake="Omit")],
        levers=[
            {"lever": "implicit_reference", "realization": "By id"},
            {"lever": "prerequisite", "realization": "Read"},
        ],
    )
    initial = {"Env": {"orders": {"PO-100": {"order_id": "PO-100", "status": "OPEN"}}}}
    mutated = {"Env": {"orders": {"PO-100": {"order_id": "PO-100", "status": "APPROVED"}}}}

    # Mutating reference (final_state != initial_state) with noop_check_results=True MUST BE REJECTED!
    ctx_mut = GradeGenContext(
        id="mut", run_id="0:0", query=request, spec=spec,
        evidence={"report_po": {"task_description": request, "binding": binding}},
        initial_state=initial,
        trials=[{
            "id": "reference", "provenance": "reference", "trajectory": [], "final_state": mutated,
            "judge_decision": True, "check_results": {"report_po": True}, "request_satisfied": True,
        }],
        noop_check_results={"report_po": True},
        input_identity={"algorithm": "sha256", "digest": "c" * 64},
        review={"accepted": True},
    )
    with pytest.raises(ValueError, match="no-op satisfies a subgoal"):
        validate_context(ctx_mut)

    # Genuine readonly reference (final_state == initial_state) with complete answer_facts MUST PASS!
    ctx_ro = GradeGenContext(
        id="ro", run_id="0:0", query=request, spec=spec,
        evidence={"report_po": {"task_description": request, "binding": binding}},
        initial_state=initial,
        trials=[{
            "id": "reference", "provenance": "reference",
            "trajectory": [{"role": "assistant", "content": "PO-100 status is OPEN."}],
            "final_state": initial,
            "judge_decision": True, "check_results": {"report_po": True}, "request_satisfied": True,
            "target_check_ids": ["report_po"],
        }],
        noop_check_results={"report_po": True},
        input_identity={"algorithm": "sha256", "digest": "c" * 64},
        review={"accepted": True},
    )
    validate_context(ctx_ro)


# ---------------------------------------------------------------------------
# P0 #6: modality rejects forbidden / optional / unresolved
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad_modality", ["forbidden", "optional", "unresolved"])
def test_modality_rejects_unsupported_values(bad_modality):
    with pytest.raises(Exception, match=bad_modality):
        validate_binding(
            {
                "allowed_variation": "Exact.",
                "assertions": [
                    {
                        "id": "a1",
                        "op": "rows_equal",
                        "scope": "Env.orders",
                        "sources": [{"kind": "request", "quote": "Save"}],
                        "fields": ["status"],
                        "expected": [{"status": "DONE"}],
                        "modality": bad_modality,
                    }
                ],
            },
            "Save",
        )


# ---------------------------------------------------------------------------
# P1 #7 + #31 + #32: auto-diff & auto-sync record-level safety
# ---------------------------------------------------------------------------

def test_pinned_generated_id_catches_bare_id_update_and_nested_and_auto_sync_protects_rows():
    mutations = [
        SimpleNamespace(
            env="OPS", collection="tickets", record_id="TKT-77", field="id", op="add",
            value_origin="tool_generated", after="TKT-77", source_handle={"path": "OPS.tickets.id"},
        ),
        SimpleNamespace(
            env="WH", collection="orders", record_id="O-1", field="shipment_id", op="update",
            value_origin="tool_generated", after="SHP-5001", source_handle={"path": "WH.orders.shipment_id"},
        ),
        SimpleNamespace(
            env="FIN", collection="offers", record_id="OFF-1", field="terms.allocation_id", op="add",
            value_origin="tool_generated", after="ALLOC-9f3a", source_handle={"path": "FIN.offers.terms.allocation_id"},
        ),
    ]
    draft = SimpleNamespace(mutations=mutations, generated_id_fields=["OPS.tickets.id"], added_records=[])
    evidence = {
        "c1": {"binding": {"assertions": [
            {"id": "a1", "op": "rows_equal", "fields": ["id", "status"], "expected": [{"id": "TKT-77", "status": "OPEN"}]},
            {"id": "a2", "op": "rows_equal", "fields": ["order_id", "shipment_id"], "expected": [{"order_id": "O-1", "shipment_id": "SHP-5001"}]},
            {"id": "a3", "op": "rows_equal", "fields": ["id", "terms"], "expected": [{"id": "OFF-1", "terms": {"rate": 0.07, "allocation_id": "ALLOC-9f3a"}}]},
        ]}}
    }
    problems = _pinned_generated_id_problems(evidence, draft)
    assert len(problems) == 3
    assert any("OPS.tickets.id" in p for p in problems)
    assert any("WH.orders.shipment_id" in p for p in problems)
    assert any("FIN.offers.terms.allocation_id" in p for p in problems)

    # Single-row auto-sync MUST NOT overwrite OFF-1 with unrelated OFF-2!
    final_state = {
        "FIN": {
            "offers": {
                "OFF-1": {"id": "OFF-1", "status": "accepted"},
                "OFF-2": {"id": "OFF-2", "status": "draft", "discount_pct": 25},
            }
        }
    }
    sync_ev = {
        "c1": {"binding": {"assertions": [
            {"id": "a1", "op": "rows_equal", "scope": "FIN offers OFF-1", "sources": [],
             "fields": ["id", "status"], "expected": [{"id": "OFF-1", "status": "accepted"}]},
        ]}}
    }
    choices = [
        {"field": "FIN.offers.discount_pct", "record": "OFF-2"},
        {"field": "FIN.offers.terms.rate", "record": "OFF-1"},  # nested leaf must be skipped
    ]
    synced = _auto_sync_uncovered_choices(sync_ev, choices, final_state, SimpleNamespace(mutations=[], generated_id_fields=[], added_records=[]))
    assert synced == []
    assert sync_ev["c1"]["binding"]["assertions"][0]["expected"] == [{"id": "OFF-1", "status": "accepted"}]


# ---------------------------------------------------------------------------
# P1 #9, #10, #11, #12, #13, #15, #25, #26, #28
# ---------------------------------------------------------------------------

def test_compaction_hard_truncation_always_emits_valid_json():
    huge = json.dumps({"rows": [{"id": f"ID-{i}", "name": "X" * 200} for i in range(40)]})
    compacted = compact_tool_payload(huge, max_chars=300)
    parsed = json.loads(compacted)
    assert parsed["_compacted"] is True
    assert "_hint" in parsed


def test_g1_reason_denials_accounting_parens_scientific_notation_and_synonym_overlap():
    contract = contract_from_bindings({
        "check": {
            "assertions": [{
                "id": "r1", "op": "rows_equal", "fields": ["id", "why", "delta"],
                "expected": [{"id": "ORD-1", "why": "fraud", "delta": 1200}],
            }],
            "answer_facts": [{
                "assertion": "r1", "quote": "report", "key": "id",
                "fields": {"id": "id", "why": "reason", "delta": "number"},
            }],
        }
    })
    for denial in (
        "ORD-1 was not flagged for fraud; delta 1200.",
        "ORD-1 was not because of fraud; delta 1200.",
        "ORD-1 has nothing to do with fraud; delta 1200.",
        "ORD-1: we ruled out fraud entirely; delta 1200.",
        "ORD-1: we could not confirm fraud; delta 1200.",
    ):
        assert evaluate_delivery(contract, denial)["passed"] is False, f"Denial wrongly passed: {denial}"

    # Accounting parens (1200) represents -1200, NOT +1200.
    assert evaluate_delivery(contract, "ORD-1: fraud, delta (1200).")["passed"] is False
    assert evaluate_delivery(contract, "ORD-1: fraud, delta 1200.")["passed"] is True

    # Scientific notation 1.5e6 must NOT match 1.5.
    sci_contract = contract_from_bindings({
        "c": {
            "assertions": [{"id": "a", "op": "rows_equal", "fields": ["qty"], "expected": [{"qty": 1.5}]}],
            "answer_facts": [{"assertion": "a", "quote": "q", "key": None, "fields": {"qty": "number"}}],
        }
    })
    assert evaluate_delivery(sci_contract, "qty 1.5e6")["passed"] is False
    assert evaluate_delivery(sci_contract, "qty 1.5")["passed"] is True

    # Partially overlapping reason synonyms across rows must fail contract_problems.
    overlap_contract = contract_from_bindings({
        "c": {
            "assertions": [{
                "id": "a", "op": "rows_equal", "fields": ["id", "why"],
                "expected": [
                    {"id": "ORD-1", "why": ["fraud", "duplicate"]},
                    {"id": "ORD-2", "why": ["duplicate"]},
                ],
            }],
            "answer_facts": [{"assertion": "a", "quote": "q", "key": "id", "fields": {"id": "id", "why": "reason"}}],
        }
    })
    assert any("overlapping" in p for p in contract_problems(overlap_contract))


def test_non_empty_predicate_on_numbers_and_scoped_record_delete_and_mirror_shadow_tables():
    # #11: non_empty accepts finite int/float, rejects bool/None/NaN/blank str.
    assert _gg_match_predicate(42, {"op": "non_empty"}) is True
    assert _gg_match_predicate(0, {"op": "non_empty"}) is True
    assert _gg_match_predicate(2.5, {"op": "non_empty"}) is True
    assert _gg_match_predicate(True, {"op": "non_empty"}) is False
    assert _gg_match_predicate(None, {"op": "non_empty"}) is False
    assert _gg_match_predicate(float("nan"), {"op": "non_empty"}) is False

    # #12: field-scoped @record without explicit ops MUST NOT authorize full record delete!
    init = {"P": {"orders": {"A": {"status": "OPEN", "amount": 100}}}}
    deleted = {"P": {"orders": {}}}
    claims = _gg_claims([{"@record": {"env": "P", "collection": "orders", "id": "A", "fields": ["status"]}}])
    unclaimed = _gg_unclaimed(claims, {}, init, deleted)
    assert unclaimed and unclaimed[0]["id"] == "A"

    # #13: faithful_mirror_claims refuses to authorize fan-out across shadow tables.
    wire = {"id": "x", "weight": 5}
    traj = [
        {"name": "sender_export_offer", "arguments": {}, "result": wire, "ok": True},
        {"name": "Receiver_import_offer", "arguments": wire, "result": wire, "ok": True},
    ]
    init_m = {"Receiver": {"offers": {}, "pending_review": {}, "shadow_copies": {}}}
    final_m = {
        "Receiver": {
            "offers": {"x": dict(wire)},
            "pending_review": {"x": dict(wire)},
            "shadow_copies": {"x": dict(wire)},
        }
    }
    mirror_claims = faithful_mirror_claims(traj, init_m, final_m)
    assert mirror_claims == []
    assert len(_gg_unclaimed(_gg_claims(mirror_claims), {}, init_m, final_m)) == 3


def test_parse_json_object_preserves_commas_inside_reply_string():
    raw = '{"reply": "totals: 1, ] done", "arguments": {},}'
    parsed = parse_json_object(raw, "<edits>")
    assert parsed["reply"] == "totals: 1, ] done"


def test_supported_efforts_respects_effort_cap():
    class _DummyGen(Gen):
        def load_models(self):
            return None
        def load_agents(self):
            return None
        async def gen(self, *args, **kwargs):
            return None

    gen = _DummyGen.__new__(_DummyGen)
    gen.config = GenConfig(model="deepseek-hpc4", reasoning_effort="max", effort_cap="low")
    settings = gen._load_model_setting(effort="max", provider="deepseek-hpc4")
    # With effort_cap="low" on deepseek-hpc4 (none, high), MUST cap DOWN to non-thinking, NEVER escalate to high!
    assert settings.extra_body["enable_thinking"] is False
    assert "reasoning_effort" not in settings.extra_body


def test_blind_collision_solver_error_not_stall_and_max_step_singular_detected():
    init = {"Env": {"x": 1}}
    ref_final = {"Env": {"x": 2}}

    async def failing_solver(index, request, state):
        raise RuntimeError("HTTP 502 Bad Gateway")

    async def unused_adj(*a, **kw):
        raise AssertionError("Adjudicator should not run on solver_error")

    rep = asyncio.run(run_blind_collision(
        "Update x", init, ref_final, [], solver_fn=failing_solver, adjudicator_fn=unused_adj, num_samples=2,
    ))
    assert rep.observability_warning is False
    assert rep.stall_count == 0

    # Singular 'max_step' from run_public_tool_loop MUST trigger stall detection.
    stalled = [BlindAttempt(0, [], init, "", "max_step", 0), BlindAttempt(1, [], init, "", "max_step", 0)]
    assert detect_observability_stall(stalled, init) is True


def test_family_split_union_find_prevents_leakage_across_nested_family_and_seed_receipt():
    # Verify _family_metadata reads nested construction.family AND scenarios[].seed_receipt.
    sample_a = {
        "id": "p1",
        "turns": [{"tasks": [{"construction": {"family": {"family_id": "FAM-X", "split_group": "SG-X"}}}]}],
    }
    sample_b = {
        "id": "p2",
        "scenarios": [{"seed_receipt": {"family_id": "FAM-X", "split_group": "SG-X"}}],
    }
    assert _family_metadata(sample_a)["split_group"] == "SG-X"
    assert _family_metadata(sample_b)["family_id"] == "FAM-X"

    # Non-degenerate union-find test across 20 families + distinct primary tokens merged via shared split_group!
    samples = []
    for idx in range(20):
        samples.append((f"fam{idx}_a", {
            "id": f"fam{idx}_a",
            "turns": [{"tasks": [{"construction": {"family": {"family_id": f"F-{idx}-A", "split_group": f"SG-{idx}"}}}]}],
        }))
        samples.append((f"fam{idx}_b", {
            "id": f"fam{idx}_b",
            "turns": [{"tasks": [{"construction": {"family": {"family_id": f"F-{idx}-B", "split_group": f"SG-{idx}"}}}]}],
        }))
    train, val = split_raw_data(samples, train_val_split_ratio=0.5)
    assert len(train) > 0 and len(val) > 0
    train_ids = {p for p, _ in train}
    val_ids = {p for p, _ in val}
    for idx in range(20):
        a, b = f"fam{idx}_a", f"fam{idx}_b"
        assert (a in train_ids and b in train_ids) or (a in val_ids and b in val_ids), f"Leakage on family {idx}"


def test_real_compile_and_evaluate_for_valid_predicate_and_any_of_fail_closed():
    """End-to-end validate_binding -> bind_grade_spec -> compile_grade_fcn -> evaluate."""
    request = "Approve ATM-0142 or escalate ESC-1."
    binding = validate_binding(
        {
            "allowed_variation": "Approve ATM-0142 with any allocation_id, or open escalation ESC-1.",
            "assertions": [
                {
                    "id": "alloc_row",
                    "op": "rows_equal",
                    "scope": "Env.allocations for ATM-0142",
                    "sources": [{"kind": "request", "quote": "Approve ATM-0142"}],
                    "fields": ["allocation_id", "site_id", "status"],
                    "expected": [{"allocation_id": "A-1", "site_id": "ATM-0142", "status": "APPROVED"}],
                    "predicates": {"allocation_id": {"op": "non_empty"}},
                }
            ],
            "any_of": [
                [
                    {
                        "id": "esc_row",
                        "op": "rows_equal",
                        "scope": "Env.escalations for ESC-1",
                        "sources": [{"kind": "request", "quote": "escalate ESC-1"}],
                        "fields": ["esc_id", "site_id", "status"],
                        "expected": [{"esc_id": "ESC-1", "site_id": "ATM-0142", "status": "OPEN"}],
                    }
                ]
            ],
        },
        request,
    )
    gs = GradeSpec(constraints=[], subgoals=[CheckSpec(id="resolve", description="Approve or escalate", binding=binding)])
    observer = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if assertion_id == "alloc_row":
        return [
            {"allocation_id": r["allocation_id"], "site_id": r["site_id"], "status": r["status"], "@record": r["@record"]}
            for r in table(final_state, "allocations", env="Env").values()
        ]
    if assertion_id == "esc_row":
        return [
            {"esc_id": r["esc_id"], "site_id": r["site_id"], "status": r["status"], "@record": r["@record"]}
            for r in table(final_state, "escalations", env="Env").values()
        ]
    raise KeyError(assertion_id)
"""
    code = bind_grade_spec(gs, observer, drift={})
    gf = compile_grade_fcn(code)
    init = {"Env": {"allocations": {}, "escalations": {}}}
    # Wrong site_id must FAIL even with non_empty predicate on allocation_id.
    wrong_site = {"Env": {"allocations": {"A-99": {"allocation_id": "A-99", "site_id": "ATM-9999", "status": "APPROVED"}}, "escalations": {}}}
    assert gf.evaluate([], init, wrong_site).success is False
    # Right site_id with fresh allocation_id PASSES primary branch.
    right_site = {"Env": {"allocations": {"A-99": {"allocation_id": "A-99", "site_id": "ATM-0142", "status": "APPROVED"}}, "escalations": {}}}
    assert gf.evaluate([], init, right_site).success is True
    # Valid escalation PASSES any_of branch.
    esc_state = {"Env": {"allocations": {}, "escalations": {"ESC-1": {"esc_id": "ESC-1", "site_id": "ATM-0142", "status": "OPEN"}}}}
    assert gf.evaluate([], init, esc_state).success is True
    # No-op FAILS both branches.
    assert gf.evaluate([], init, init).success is False


def test_run_gen_resume_cli_passes_v3_flags_consistently(tmp_path):
    """Verify scripts/gen/run_gen.py parser + run_querygen propagate compaction, tiered routing, and audit_mode."""
    import inspect
    from scripts.gen import run_gen

    args = run_gen.parser().parse_args([
        "--resume", str(tmp_path),
        "--p1-propose-compaction",
        "--p1-tiered-routing",
        "--p1-audit-mode", "risk_based",
    ])
    assert args.p1_propose_compaction is True
    assert args.p1_tiered_routing is True
    assert args.p1_audit_mode == "risk_based"
    src = inspect.getsource(run_gen.run_querygen)
    assert "enable_propose_compaction=" in src
    assert "enable_tiered_routing=" in src
    assert "audit_mode=" in src


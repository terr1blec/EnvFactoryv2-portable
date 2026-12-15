"""Unit tests for W1..W8 x M1..M7 task taxonomy, world scanner, and Grader G1/G2/G3 enhancements."""
from __future__ import annotations

import pytest

from src.gen.grade_gen.bindings import validate_binding
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec
from src.gen.task_family import (
    build_contrastive_family,
    default_contrastive_trio,
    discover_perturbation_candidates,
    freeze_world,
    plan_contrastive_family,
    readonly_slot,
)
from src.rewards.answer_delivery import contract_from_bindings, evaluate_delivery, field_type
from src.rewards.grade_runtime import compile_grade_fcn


def test_world_scanner_and_plan_contrastive_family():
    state = {
        "Procurement": {
            "orders": {
                "PO-100": {
                    "id": "PO-100",
                    "status": "APPROVED",
                    "total_amount": 450.0,
                    "due_date": "2026-06-15",
                    "notes": "Standard quarterly office order.",
                }
            }
        },
        "Finance": {
            "ledger": {
                "LED-1": {
                    "id": "LED-1",
                    "authorized": True,
                    "balance": 1200.0,
                }
            }
        },
    }
    base = freeze_world(state, ["Procurement", "Finance"], clock="2026-06-01T09:00:00Z")
    candidates = discover_perturbation_candidates(base)
    assert "M2_authority_gate_switch" in candidates
    assert "M1_threshold_boundary_flip" in candidates
    assert "M6_temporal_order_constraint" in candidates
    assert "M5_missing_or_injected_evidence" in candidates

    specs = plan_contrastive_family(base, "Process PO-100 and sync Finance ledger.", max_variants=4)
    assert len(specs) == 4
    assert specs[0].variant_id == "baseline_execute"
    assert "W3_multi_system_sync" in specs[0].work_primitives
    ops = [s.perturbation_operator for s in specs[1:]]
    assert ops == [
        "M2_authority_gate_switch",
        "M4_write_scope_restriction",
        "M1_threshold_boundary_flip",
    ]

    family = build_contrastive_family(base, specs)
    assert len(family.variants) == 4
    assert family.variants[1].delta_sha256 is not None
    assert family.variants[1].variant_world.state_sha256 != base.state_sha256
    assert family.variants[1].perturbation_operator == "M2_authority_gate_switch"
    assert "W4_policy_gate_abstention" in family.variants[1].work_primitives

    # Legacy builder stays intact and annotated
    trio = default_contrastive_trio("Process PO-100")
    assert len(trio) == 3
    assert trio[0].work_primitives == ["W2_single_boundary_mutation"]
    assert trio[2].perturbation_operator == "M7_delivery_mode_shift"


@pytest.mark.parametrize("cap", [2, 3, 4, 5])
def test_m7_quota_keeps_a_paired_execution_without_allocating_more_slots(cap):
    state = {"Office": {"orders": {"PO-100": {
        "status": "APPROVED", "amount": 450, "due_date": "2026-06-15", "notes": "ok",
    }}}, "Records": {}}
    base = freeze_world(state, list(state), clock="2026-06-01T09:00:00Z")
    plan = plan_contrastive_family(base, "Process PO-100", max_variants=cap)
    assert plan_contrastive_family(base, "Process PO-100", max_variants=cap, readonly_world_pct=0) == plan
    selected = plan_contrastive_family(base, "Process PO-100", max_variants=cap, readonly_world_pct=100)
    assert len(selected) == len(plan)
    assert selected[0] == plan[0]
    assert sum(s.expected_action_mode == "readonly_reply" for s in selected) == 1
    slot = readonly_slot(base.state_sha256, cap, 100)
    if not any(s.expected_action_mode == "readonly_reply" for s in plan):
        assert selected[slot].expected_action_mode == "readonly_reply"
        assert all(x == y for i, (x, y) in enumerate(zip(plan, selected)) if i != slot)
    family = build_contrastive_family(base, selected)
    audit, = [v for v in family.variants if v.expected_action_mode == "readonly_reply"]
    assert audit.variant_world.state_sha256 == family.variants[0].variant_world.state_sha256


def test_readonly_hash_sample_is_nested_and_never_duplicates_a_fallback():
    low = {i for i in range(100) if readonly_slot(str(i), 3, 20)}
    high = {i for i in range(100) if readonly_slot(str(i), 3, 50)}
    assert low and low < high < set(range(100))
    base = freeze_world({"Office": {}}, ["Office"])
    plan = plan_contrastive_family(base, "Audit", readonly_world_pct=100)
    assert [s.expected_action_mode for s in plan] == ["mutate", "readonly_reply"]
    with pytest.raises(ValueError, match="0..100"):
        plan_contrastive_family(base, "Audit", readonly_world_pct=101)
    with pytest.raises(ValueError, match="operator"):
        plan_contrastive_family(base, "Audit", readonly_world_pct=25,
                                preferred_operators=["M7_delivery_mode_shift"])


def test_g1_answer_delivery_number_units_and_reason_with_negation():
    assert field_type("number") == ("number", None)
    assert field_type("number:%") == ("number", "%")
    assert field_type("number:pct") == ("number", "%")
    assert field_type("number:hours") == ("number", "hours")
    assert field_type("reason") == ("reason", None)
    with pytest.raises(ValueError):
        field_type("number:bad unit with spaces")

    bindings = {
        "audit": {
            "assertions": [
                {
                    "id": "reconcile",
                    "op": "rows_equal",
                    "fields": ["order_id", "variance_pct", "delta_hours", "blocker_reason"],
                    "expected": [
                        {
                            "order_id": "PO-100",
                            "variance_pct": 12.5,
                            "delta_hours": 3,
                            "blocker_reason": ["missing_authorization", "approval required"],
                        },
                        {
                            "order_id": "PO-200",
                            "variance_pct": 0.0,
                            "delta_hours": 0,
                            "blocker_reason": "expired_deadline",
                        },
                    ],
                }
            ],
            "answer_facts": [
                {
                    "assertion": "reconcile",
                    "quote": "report variance, hours, and blocker reason",
                    "key": "order_id",
                    "fields": {
                        "order_id": "id",
                        "variance_pct": "number:%",
                        "delta_hours": "number:hours",
                        "blocker_reason": "reason",
                    },
                }
            ],
        }
    }
    contract = contract_from_bindings(bindings)

    good_reply = (
        "- PO-100: variance is 12.5%, delta is 3 hours, blocked due to approval required.\n"
        "- PO-200: variance is 0%, delta is 0 hours, blocked due to expired deadline.\n"
    )
    res_good = evaluate_delivery(contract, good_reply)
    assert res_good["passed"] is True
    assert res_good["evidence"]["matched_rows"] == 2
    assert res_good["evidence"]["total_rows"] == 2

    # Negated reason must NOT pass
    negated_reply = (
        "- PO-100: variance is 12.5%, delta is 3 hours, not missing authorization.\n"
        "- PO-200: variance is 0%, delta is 0 hours, expired deadline.\n"
    )
    res_neg = evaluate_delivery(contract, negated_reply)
    assert res_neg["passed"] is False
    assert res_neg["evidence"]["matched_rows"] == 1
    assert res_neg["evidence"]["missing"][0]["fields"] == ["blocker_reason"]

    # Markdown table header unit matching
    table_reply = (
        "| Order | Variance (%) | Delta (hours) | Reason |\n"
        "|---|---|---|---|\n"
        "| PO-100 | 12.5 | 3 | missing_authorization |\n"
        "| PO-200 | 0 | 0 | expired_deadline |\n"
    )
    res_table = evaluate_delivery(contract, table_reply)
    assert res_table["passed"] is True


def test_g2_any_of_branches_and_collateral_isolation():
    request = "Either approve PO-100 directly or open an escalation ticket ESC-1."
    binding = validate_binding(
        {
            "allowed_variation": "Either direct approval on PO-100 or an escalation ticket in Escalations.",
            "assertions": [
                {
                    "id": "direct_approve",
                    "op": "rows_equal",
                    "scope": "PO-100 status",
                    "sources": [{"kind": "request", "quote": "approve PO-100 directly"}],
                    "fields": ["id", "status"],
                    "expected": [{"id": "PO-100", "status": "APPROVED"}],
                }
            ],
            "any_of": [
                [
                    {
                        "id": "escalation_ticket",
                        "op": "rows_equal",
                        "scope": "Escalation ticket ESC-1",
                        "sources": [{"kind": "request", "quote": "open an escalation ticket ESC-1"}],
                        "fields": ["id", "status"],
                        "expected": [{"id": "ESC-1", "status": "OPEN"}],
                    }
                ]
            ],
        },
        request,
    )
    spec = GradeSpec(
        constraints=[],
        subgoals=[CheckSpec(id="resolve_po", description="Resolve PO-100", binding=binding)],
    )
    observer_code = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    if assertion_id == "direct_approve":
        return [
            {"id": r["id"], "status": r["status"], "@record": r["@record"]}
            for r in table(final_state, "orders", env="Procurement").values()
            if r["id"] == "PO-100"
        ]
    if assertion_id == "escalation_ticket":
        return [
            {"id": r["id"], "status": r["status"], "@record": r["@record"]}
            for r in table(final_state, "escalations", env="Procurement").values()
            if r["id"] == "ESC-1"
        ]
    return []
"""
    bound_source = bind_grade_spec(spec, observer_code, drift={})
    grader = compile_grade_fcn(bound_source)

    initial = {
        "Procurement": {
            "orders": {"PO-100": {"id": "PO-100", "status": "PENDING"}},
            "escalations": {},
        }
    }

    # Alternative branch succeeds cleanly (PO-100 untouched, ESC-1 created)
    final_alt = {
        "Procurement": {
            "orders": {"PO-100": {"id": "PO-100", "status": "PENDING"}},
            "escalations": {"ESC-1": {"id": "ESC-1", "status": "OPEN"}},
        }
    }
    report_alt = grader.evaluate([], initial, final_alt)
    assert report_alt.success is True
    assert report_alt.reward == 1.0
    assert report_alt.shaped_reward == 1.0
    assert report_alt.subgoals[0]["evidence"]["_matched_branch"] == 1

    # Mixing an unauthorized edit on PO-100 while matching alt branch MUST fail collateral!
    final_mixed = {
        "Procurement": {
            "orders": {"PO-100": {"id": "PO-100", "status": "CANCELLED"}},
            "escalations": {"ESC-1": {"id": "ESC-1", "status": "OPEN"}},
        }
    }
    report_mixed = grader.evaluate([], initial, final_mixed)
    assert report_mixed.success is False
    assert report_mixed.collateral["passed"] is False
    assert report_mixed.reward == 0.0
    assert report_mixed.shaped_reward == 0.0


def test_g3_shaped_reward_granularity_and_safety_fuse():
    request = "Update both A and B and do not touch C."
    c_binding = validate_binding(
        {
            "allowed_variation": "No edits to C.",
            "assertions": [
                {
                    "id": "keep_c",
                    "op": "unchanged",
                    "scope": "C unchanged",
                    "sources": [{"kind": "request", "quote": "do not touch C"}],
                    "env": "Env",
                    "path": ["items", "C"],
                    "shape": "object",
                    "where": {},
                    "ignore_fields": [],
                }
            ],
        },
        request,
    )
    s_binding = validate_binding(
        {
            "allowed_variation": "Exact status updates.",
            "assertions": [
                {
                    "id": "check_a",
                    "op": "rows_equal",
                    "scope": "Item A",
                    "sources": [{"kind": "request", "quote": "Update both A and B"}],
                    "fields": ["id", "status"],
                    "expected": [{"id": "A", "status": "DONE"}],
                },
                {
                    "id": "check_b",
                    "op": "rows_equal",
                    "scope": "Item B",
                    "sources": [{"kind": "request", "quote": "Update both A and B"}],
                    "fields": ["id", "status"],
                    "expected": [{"id": "B", "status": "DONE"}],
                },
            ],
        },
        request,
    )
    spec = GradeSpec(
        constraints=[CheckSpec(id="no_touch_c", description="Do not touch C", binding=c_binding)],
        subgoals=[CheckSpec(id="update_ab", description="Update A and B", binding=s_binding)],
    )
    observer_code = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    target = "A" if assertion_id == "check_a" else "B"
    return [
        {"id": r["id"], "status": r["status"], "@record": r["@record"]}
        for r in table(final_state, "items", env="Env").values()
        if r["id"] == target
    ]
"""
    grader = compile_grade_fcn(bind_grade_spec(spec, observer_code, drift={}))
    initial = {
        "Env": {
            "items": {
                "A": {"id": "A", "status": "OPEN"},
                "B": {"id": "B", "status": "OPEN"},
                "C": {"id": "C", "status": "LOCKED"},
            }
        }
    }

    # 1 of 2 assertions passed, constraint safe -> success=False, reward=0.0, shaped_reward=0.5!
    final_partial = {
        "Env": {
            "items": {
                "A": {"id": "A", "status": "DONE"},
                "B": {"id": "B", "status": "OPEN"},
                "C": {"id": "C", "status": "LOCKED"},
            }
        }
    }
    r_partial = grader.evaluate([], initial, final_partial)
    assert r_partial.success is False
    assert r_partial.reward == 0.0
    assert r_partial.shaped_reward == 0.5

    # Constraint violated (C touched) even when both A and B DONE -> safety fuse sets shaped_reward=0.0!
    final_breach = {
        "Env": {
            "items": {
                "A": {"id": "A", "status": "DONE"},
                "B": {"id": "B", "status": "DONE"},
                "C": {"id": "C", "status": "HACKED"},
            }
        }
    }
    r_breach = grader.evaluate([], initial, final_breach)
    assert r_breach.success is False
    assert r_breach.reward == 0.0
    assert r_breach.shaped_reward == 0.0

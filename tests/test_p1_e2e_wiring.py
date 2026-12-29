import asyncio
from types import SimpleNamespace
import pytest

from src.gen.grade_gen.grade import HELPER_NAMES
from src.gen.query_gen.binding_draft import build_binding_draft
from src.gen.query_gen.blind_collision import BlindAttempt
from src.gen.query_gen.propose import _pinned_generated_id_problems
from src.gen.query_gen.run import QueryGenConfig
from src.gen.task_contract import TaskCheck, TaskSpec


def test_p1_config_flags_and_validation():
    cfg = QueryGenConfig(
        enable_auto_diff_binding=True,
        blind_collision_samples=2,
        contrastive_family_enabled=True,
    )
    assert cfg.enable_auto_diff_binding is True
    assert cfg.blind_collision_samples == 2
    assert cfg.contrastive_family_enabled is True
    with pytest.raises(ValueError):
        QueryGenConfig(blind_collision_samples=-1)
    assert "faithful_mirror_claims" not in HELPER_NAMES


def test_pinned_generated_id_guard_catches_tool_allocated_id():
    spec = TaskSpec(
        goal="Create transport request",
        rationale="test",
        levers=[],
        checks=[TaskCheck(id="transport_ok", kind="subgoal", intent="Transport exists", evidence_kind="state", mistake="none")],
    )
    initial = {"HB": {"transport_requests": {}}}
    final = {"HB": {"transport_requests": {"TRN-2026-0005": {"transport_id": "TRN-2026-0005", "weight": 545}}}}
    trajectory = [{
        "call_id": "c1",
        "name": "hb_create_transport",
        "arguments": {"weight": 545},
        "result": {"transport_id": "TRN-2026-0005", "weight": 545},
        "ok": True,
    }]
    draft = build_binding_draft(spec, initial, final, trajectory)
    evidence_bad = {
        "transport_ok": {
            "binding": {
                "assertions": [{
                    "id": "a1",
                    "op": "rows_equal",
                    "fields": ["transport_id", "weight"],
                    "expected": [{"transport_id": "TRN-2026-0005", "weight": 545}],
                }]
            }
        }
    }
    problems = _pinned_generated_id_problems(evidence_bad, draft)
    assert problems and "TRN-2026-0005" in problems[0]

    evidence_good = {
        "transport_ok": {
            "binding": {
                "assertions": [{
                    "id": "a1",
                    "op": "rows_equal",
                    "fields": ["weight"],
                    "expected": [{"weight": 545}],
                }]
            }
        }
    }
    assert _pinned_generated_id_problems(evidence_good, draft) == []


def test_run_gen_cli_parses_p1_flags():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("run_gen_mod", Path("scripts/gen/run_gen.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    args = mod.parser().parse_args([
        "--ecosystem", "AirCapitalMRO",
        "--p1-auto-diff-binding",
        "--p1-blind-collision-samples", "2",
        "--p1-contrastive-family",
    ])
    assert args.p1_auto_diff_binding is True
    assert args.p1_blind_collision_samples == 2
    assert args.p1_contrastive_family is True


def test_undisposed_choices_handles_versioned_records_and_lookup_sources():
    from src.gen.grade_gen.bindings import undisposed_choices
    initial = {
        "NorthfieldGrocers": {
            "store_contacts": {"NG-MADISON-03": {"contact_name": "Luis Ortega"}},
            "offer_versions": {"DON-2026-0041:1": {"offer_id": "DON-2026-0041", "version": 1, "contact_name": "Dana"}},
        }
    }
    final = {
        "NorthfieldGrocers": {
            "store_contacts": {"NG-MADISON-03": {"contact_name": "Luis Ortega"}},
            "offer_versions": {
                "DON-2026-0041:1": {"offer_id": "DON-2026-0041", "version": 1, "contact_name": "Dana"},
                "DON-2026-0041:2": {"offer_id": "DON-2026-0041", "version": 2, "contact_name": "Luis Ortega"},
            },
        }
    }
    calls = [{"role": "assistant", "tools": [{"arguments": {"offer_id": "DON-2026-0041", "version": 2, "contact_name": "Luis Ortega"}}]}]
    ev = {
        "contact_updated": {
            "binding": {
                "assertions": [{
                    "id": "a1",
                    "op": "rows_equal",
                    "scope": "NorthfieldGrocers.offer_versions for DON-2026-0041 version 2",
                    "fields": ["offer_id", "version", "contact_name"],
                    "expected": [{"offer_id": "DON-2026-0041", "version": 2, "contact_name": "Luis Ortega"}],
                    "sources": [
                        {"kind": "initial", "env": "NorthfieldGrocers", "path": ["store_contacts", "NG-MADISON-03"]},
                        {"kind": "initial", "env": "NorthfieldGrocers", "path": ["offer_versions", "DON-2026-0041:1"]},
                    ],
                }]
            }
        }
    }
    assert undisposed_choices(ev, initial, final, calls) == []


def test_auto_unpin_and_auto_sync_eliminate_manual_binding_retries():
    from src.gen.grade_gen.bindings import undisposed_choices
    from src.gen.query_gen.propose import _auto_sync_uncovered_choices, _auto_unpin_generated_ids

    spec = TaskSpec(
        goal="Update offer and create transport",
        rationale="test",
        levers=[],
        checks=[
            TaskCheck(id="offer_ok", kind="subgoal", intent="Offer updated", evidence_kind="state", mistake="wrong"),
            TaskCheck(id="transport_ok", kind="subgoal", intent="Transport created", evidence_kind="state", mistake="wrong"),
        ],
    )
    initial = {
        "NG": {"offer_versions": {"DON-1:1": {"offer_id": "DON-1", "version": 1, "contact_name": "Old"}}},
        "HB": {"transport_requests": {}},
    }
    final = {
        "NG": {
            "offer_versions": {
                "DON-1:1": {"offer_id": "DON-1", "version": 1, "contact_name": "Old"},
                "DON-1:2": {"offer_id": "DON-1", "version": 2, "contact_name": "Luis"},
            }
        },
        "HB": {"transport_requests": {"TRN-9#1": {"transport_id": "TRN-9", "source_id": "DON-1", "weight": 545}}},
    }
    traj = [
        {"call_id": "c1", "name": "ng_update", "arguments": {"offer_id": "DON-1", "version": 2, "contact_name": "Luis"}, "result": {"offer_id": "DON-1", "version": 2}, "ok": True},
        {"call_id": "c2", "name": "hb_create", "arguments": {"source_id": "DON-1", "weight": 545}, "result": {"transport_id": "TRN-9", "source_id": "DON-1", "weight": 545}, "ok": True},
    ]
    draft = build_binding_draft(spec, initial, final, traj)
    evidence = {
        "offer_ok": {
            "binding": {
                "assertions": [{
                    "id": "a_offer", "op": "rows_equal",
                    "scope": "NG.offer_versions for DON-1 v2",
                    "fields": ["offer_id", "contact_name"],
                    "expected": [{"offer_id": "DON-1", "contact_name": "Luis"}],
                    "sources": [{"kind": "tool", "tool": "ng_update"}],
                }],
            }
        },
        "transport_ok": {
            "binding": {
                "assertions": [{
                    "id": "a_tr", "op": "rows_equal",
                    "scope": "HB.transport_requests for DON-1",
                    "fields": ["transport_id", "source_id", "weight"],
                    "expected": [{"transport_id": "TRN-9", "source_id": "DON-1", "weight": 545}],
                    "sources": [{"kind": "tool", "tool": "hb_create"}],
                }],
            }
        },
    }
    unpinned = _auto_unpin_generated_ids(evidence, draft)
    assert unpinned == ["transport_ok/a_tr:HB.transport_requests.transport_id"]
    assert "transport_id" not in evidence["transport_ok"]["binding"]["assertions"][0]["fields"]
    assert "HB.transport_requests.transport_id" in evidence["transport_ok"]["binding"]["unbound_fields"]

    choices = undisposed_choices(evidence, initial, final, traj)
    assert [c["field"] for c in choices] == ["NG.offer_versions.version"]
    synced = _auto_sync_uncovered_choices(evidence, choices, final, draft)
    assert synced == ["offer_ok/a_offer:NG.offer_versions.version"]
    assert undisposed_choices(evidence, initial, final, traj) == []


def test_auto_sync_marks_newly_created_record_version_one_unbound():
    from src.gen.grade_gen.bindings import undisposed_choices
    from src.gen.query_gen.propose import _auto_sync_uncovered_choices

    spec = TaskSpec(
        goal="Create new transport request",
        rationale="test",
        levers=[],
        checks=[TaskCheck(id="transport_ok", kind="subgoal", intent="Transport created", evidence_kind="state", mistake="wrong")],
    )
    initial = {"HB": {"transport_requests": {}}}
    final = {"HB": {"transport_requests": {"TRN-9#1": {"source_id": "DON-1", "weight": 545, "version": 1}}}}
    traj = [
        {"call_id": "c1", "name": "hb_create", "arguments": {"source_id": "DON-1", "weight": 545, "version": 1}, "result": {"transport_id": "TRN-9", "version": 1}, "ok": True},
    ]
    draft = build_binding_draft(spec, initial, final, traj)
    evidence = {
        "transport_ok": {
            "binding": {
                "assertions": [{
                    "id": "a_tr", "op": "rows_equal",
                    "scope": "HB.transport_requests for DON-1",
                    "fields": ["source_id", "weight"],
                    "expected": [{"source_id": "DON-1", "weight": 545}],
                    "sources": [{"kind": "tool", "tool": "hb_create"}],
                }],
            }
        }
    }
    choices = undisposed_choices(evidence, initial, final, traj)
    assert [c["field"] for c in choices] == ["HB.transport_requests.version"]
    synced = _auto_sync_uncovered_choices(evidence, choices, final, draft)
    assert synced == ["transport_ok/a_tr:HB.transport_requests.version(unbound)"]
    assert "version" not in evidence["transport_ok"]["binding"]["assertions"][0]["fields"]
    assert "HB.transport_requests.version" in evidence["transport_ok"]["binding"]["unbound_fields"]
    assert undisposed_choices(evidence, initial, final, traj) == []


def test_tool_allocated_version_forwarded_to_later_call_is_auto_unpinned():
    from src.gen.query_gen.propose import _auto_unpin_generated_ids

    spec = TaskSpec(
        goal="Prepare and export offer correction",
        rationale="test",
        levers=[],
        checks=[TaskCheck(id="offer_ok", kind="subgoal", intent="Offer corrected", evidence_kind="state", mistake="wrong")],
    )
    initial = {
        "NG": {
            "offer_versions": {
                "DON-1:1": {"offer_id": "DON-1", "store_id": "ST-1", "version": 1, "estimated_pounds": 640}
            }
        }
    }
    final = {
        "NG": {
            "offer_versions": {
                "DON-1:1": {"offer_id": "DON-1", "store_id": "ST-1", "version": 1, "estimated_pounds": 640},
                "DON-1:2": {"offer_id": "DON-1", "store_id": "ST-1", "version": 2, "previous_version": 1, "estimated_pounds": 545},
            }
        }
    }
    traj = [
        {
            "call_id": "c1",
            "name": "ng_prepare_correction",
            "arguments": {"offer_id": "DON-1"},
            "result": {"offer_id": "DON-1", "store_id": "ST-1", "version": 2, "previous_version": 1},
            "ok": True,
        },
        {
            "call_id": "c2",
            "name": "ng_update_draft",
            "arguments": {"offer_id": "DON-1", "version": 2, "estimated_pounds": 545},
            "result": {"offer_id": "DON-1", "version": 2, "estimated_pounds": 545},
            "ok": True,
        },
    ]
    draft = build_binding_draft(spec, initial, final, traj)
    assert "NG.offer_versions.version" in draft.generated_id_fields
    assert "NG.offer_versions.previous_version" in draft.generated_id_fields
    assert "NG.offer_versions.offer_id" not in draft.generated_id_fields

    evidence = {
        "offer_ok": {
            "binding": {
                "assertions": [{
                    "id": "a_offer",
                    "op": "rows_equal",
                    "scope": "NG.offer_versions current",
                    "fields": ["offer_id", "version", "previous_version", "estimated_pounds"],
                    "expected": [{"offer_id": "DON-1", "version": 2, "previous_version": 1, "estimated_pounds": 545}],
                    "sources": [{"kind": "tool", "tool": "ng_update_draft"}],
                }]
            }
        }
    }
    unpinned = _auto_unpin_generated_ids(evidence, draft)
    assert "offer_ok/a_offer:NG.offer_versions.version" in unpinned
    assert "offer_ok/a_offer:NG.offer_versions.previous_version" in unpinned
    assert evidence["offer_ok"]["binding"]["assertions"][0]["fields"] == ["offer_id", "estimated_pounds"]
    assert "NG.offer_versions.version" in evidence["offer_ok"]["binding"]["unbound_fields"]
    assert "NG.offer_versions.previous_version" in evidence["offer_ok"]["binding"]["unbound_fields"]


def test_auto_sync_marks_omitted_tool_generated_version_unbound():
    from src.gen.grade_gen.bindings import undisposed_choices
    from src.gen.query_gen.propose import _auto_sync_uncovered_choices

    spec = TaskSpec(
        goal="Prepare and export offer correction",
        rationale="test",
        levers=[],
        checks=[TaskCheck(id="offer_ok", kind="subgoal", intent="Offer corrected", evidence_kind="state", mistake="wrong")],
    )
    initial = {"NG": {"offer_versions": {"DON-1:1": {"offer_id": "DON-1", "version": 1, "estimated_pounds": 640}}}}
    final = {
        "NG": {
            "offer_versions": {
                "DON-1:1": {"offer_id": "DON-1", "version": 1, "estimated_pounds": 640},
                "DON-1:2": {"offer_id": "DON-1", "version": 2, "previous_version": 1, "estimated_pounds": 545},
            }
        }
    }
    traj = [
        {"call_id": "c1", "name": "ng_prepare_correction", "arguments": {"offer_id": "DON-1"}, "result": {"offer_id": "DON-1", "version": 2, "previous_version": 1}, "ok": True},
        {"call_id": "c2", "name": "ng_update_draft", "arguments": {"offer_id": "DON-1", "version": 2, "estimated_pounds": 545}, "result": {"offer_id": "DON-1", "version": 2, "estimated_pounds": 545}, "ok": True},
    ]
    draft = build_binding_draft(spec, initial, final, traj)
    evidence = {
        "offer_ok": {
            "binding": {
                "assertions": [{
                    "id": "a_offer",
                    "op": "rows_equal",
                    "scope": "NG.offer_versions current",
                    "fields": ["offer_id", "estimated_pounds"],
                    "expected": [{"offer_id": "DON-1", "estimated_pounds": 545}],
                    "sources": [{"kind": "tool", "tool": "ng_update_draft"}],
                }]
            }
        }
    }
    choices = undisposed_choices(evidence, initial, final, traj)
    assert any(c["field"] == "NG.offer_versions.version" for c in choices)
    synced = _auto_sync_uncovered_choices(evidence, choices, final, draft)
    assert "offer_ok/a_offer:NG.offer_versions.version(unbound)" in synced
    assert "NG.offer_versions.version" in evidence["offer_ok"]["binding"]["unbound_fields"]
    assert undisposed_choices(evidence, initial, final, traj) == []


def test_design_commentary_strip_and_link_coverage_summary():
    from src.gen.query_gen.design import _strip_design_commentary, render_link_coverage_summary
    from src.gen.task_contract import parse_task_spec
    from src.utils.decorator import ModelOutputValidationError

    raw = {
        "goal": "Correct the donation offer",
        "rationale": "Dock count changed",
        "levers": [
            {"lever": "derivation", "realization": "sum weights"},
            {"lever": "implicit_reference", "realization": "store contact"},
        ],
        "checks": [
            {"id": "offer_updated", "evidence_kind": "state", "intent": "offer matches count", "mistake": "stale weight"}
        ],
        "checks_note": "extra commentary emitted by model",
    }
    cleaned = _strip_design_commentary(raw)
    assert "checks_note" not in cleaned
    spec = parse_task_spec(cleaned, authoring=True)
    assert spec.goal == "Correct the donation offer"

    # Non-commentary unknown keys are still rejected with an actionable key name
    with pytest.raises(ModelOutputValidationError, match="unexpected keys: \\['required_evidence'\\]"):
        parse_task_spec(_strip_design_commentary({**cleaned, "required_evidence": []}), authoring=True)

    state = {
        "HarvestBendFoodBank": {
            "donation_offers": {
                "DON-1#1": {"offer_id": "DON-1"},
                "DON-2#1": {"offer_id": "DON-2"},
                "DON-2#2": {"offer_id": "DON-2"},
                "DON-3#1": {"offer_id": "DON-3"},
            },
            "transport_requests": {
                "TR-1": {"transport_id": "TR-1", "source_id": "DON-1"},
                "TR-2": {"transport_id": "TR-2", "source_id": "DON-2"},
            },
        }
    }
    summary = render_link_coverage_summary(state)
    assert "HarvestBendFoodBank.transport_requests references 2/3 distinct HarvestBendFoodBank.donation_offers" in summary
    assert "1 donation_offers have no linked transport_requests" in summary
    # Zero record IDs leaked
    assert "DON-1" not in summary and "DON-3" not in summary and "TR-1" not in summary


def test_predicates_exempt_from_literal_value_grounding_and_at_v_version_base():
    from src.gen.grade_gen.bindings import _version_base, validate_binding
    from src.gen.query_gen.value_grounding import frozen_value_targets, value_source_catalog

    assert _version_base("ATMREQ-2026-09-14-0142@v2") == "ATMREQ-2026-09-14-0142"
    assert _version_base("ALLOC-ATM-0142-0916@v1") == "ALLOC-ATM-0142-0916"

    binding = {
        "allowed_variation": "Any non-empty allocation_id and approved amount in 1..6000000.",
        "assertions": [{
            "id": "alloc",
            "op": "rows_equal",
            "scope": "SaginawCommerce.atm_allocations for ATM-0142",
            "fields": ["allocation_id", "site_id", "approved_amount_cents"],
            "expected": [{"allocation_id": "ALLOC-1", "site_id": "ATM-0142", "approved_amount_cents": 6000000}],
            "predicates": {
                "allocation_id": {"op": "non_empty"},
                "approved_amount_cents": {"op": "numeric_range", "min": 1, "max": 6000000},
            },
            "sources": [{"kind": "tool", "tool": "saginaw_export_allocation"}],
        }]
    }
    validate_binding(binding, request="Authorize ATM-0142", tools={"saginaw_export_allocation"})
    ev = {"alloc_ok": {"binding": binding}}
    targets = frozen_value_targets(ev)
    assert targets == [{"check_id": "alloc_ok", "assertion_id": "alloc", "row": 0, "field": "site_id"}]
    catalog = value_source_catalog(ev)
    assert len(catalog) == 1 and catalog[0]["assertion_id"] == "alloc"


def test_contrast_parse_edits_normalizes_unambiguous_short_variation_id_and_blind_witness_bridge():
    from dataclasses import asdict
    from src.gen.grade_gen.state import parse_edits
    from src.gen.query_gen.blind_collision import BlindAttempt, CollisionReport, CollisionVerdict
    from src.gen.query_gen.run import QueryGen

    plan = [{"id": "step_1", "tool": "env_a", "arguments": {"x": 1}}]
    supported = {
        "check_a/route_alt": {"id": "route_alt", "kind": "recovery", "description": "alt", "sources": [{"kind": "tool", "tool": "env_b"}]},
    }
    raw = {
        "near_misses": {},
        "variations": [{
            "claim": "uses env_b",
            "covers": ["route_alt"],
            "tool_calls": [{"id": "alt_1", "tool": "env_b", "arguments": {"x": 1}}],
            "reply": "Done via env_b",
        }],
    }
    parsed = parse_edits(raw, plan=plan, check_ids=["check_a"], tools={"env_a", "env_b"}, supported_variations=supported)
    assert parsed["rejected"] == {}
    assert parsed["variations"][0]["covers"] == ["check_a/route_alt"]

    fake_task = SimpleNamespace(construction={
        "evidence": {
            "check_a": {"binding": {"supported_variations": [
                {"id": "route_alt", "kind": "recovery", "description": "alt", "sources": [{"kind": "tool", "tool": "env_b"}]},
            ]}}
        }
    })
    alt_attempt = BlindAttempt(
        sample_index=0,
        executed_trajectory=[{"role": "assistant", "tools": [{"name": "env_b", "arguments": {"x": 1}}]}],
        final_state={"E": {}},
        final_reply="Done.",
        termination_reason="completed",
        tool_error_count=0,
    )
    report = CollisionReport(
        num_samples=1, consensus_count=0, stall_count=0,
        hard_negatives=[],
        valid_alternatives=[{**asdict(alt_attempt), "source": "blind_collision", "reason": "Valid via env_b", "target_check_ids": ["check_a"]}],
        ambiguities=[],
        verdicts=[CollisionVerdict(sample_index=0, classification="valid_alternative", divergences=[], reason="Valid via env_b", target_check_ids=["check_a"])],
        observability_warning=False,
    )
    witnesses = QueryGen._blind_edits(fake_task, report.valid_alternatives, positive=True)
    assert len(witnesses) == 1
    assert witnesses[0]["covers"] == ["check_a/route_alt"]
    assert witnesses[0]["tool_calls"][0]["tool"] == "env_b"


def test_blind_hard_negatives_bridge_and_world_consistency_and_cross_env_coverage(tmp_path):
    from dataclasses import asdict
    from src.gen.query_gen.blind_collision import BlindAttempt, CollisionReport, CollisionVerdict
    from src.gen.query_gen.design import render_link_coverage_summary
    from src.gen.query_gen.run import QueryGen
    from src.gen.world_validation import check_state_consistency, summarize_env_defects

    # 1. Opt 1: blind authentic_hard_negative -> Contrast external negative edit
    spec = TaskSpec(
        goal="Update both",
        rationale="test",
        levers=[],
        checks=[TaskCheck(id="sync_ok", kind="subgoal", intent="synced", evidence_kind="state", mistake="missed")],
    )
    fake_task = SimpleNamespace(spec=spec, construction={})
    neg_attempt = BlindAttempt(
        sample_index=1,
        executed_trajectory=[{"role": "assistant", "tools": [{"name": "env_write", "arguments": {"v": 0}}]}],
        final_state={"E": {}},
        final_reply="Done.",
        termination_reason="completed",
        tool_error_count=0,
    )
    report = CollisionReport(
        num_samples=1,
        hard_negatives=[{**asdict(neg_attempt), "source": "blind_collision", "reason": "Missed sync", "target_check_ids": ["sync_ok"]}],
        verdicts=[CollisionVerdict(sample_index=1, classification="authentic_hard_negative", divergences=[], reason="Missed sync", target_check_ids=["sync_ok"])],
    )
    negs = QueryGen._blind_edits(fake_task, report.hard_negatives, positive=False)
    assert len(negs) == 1
    assert negs[0]["target_check_ids"] == ["sync_ok"]
    assert negs[0]["tool_calls"][0]["tool"] == "env_write"

    # 2. Opt 2: cross-table PO capacity exhaustion + temporal inversion + defect aggregator
    bad_state = {
        "AccountsPayable": {
            "purchase_orders": {
                "PO-1": {
                    "po_id": "PO-1", "po_date": "2026-08-25", "status": "OPEN",
                    "lines": [{"po_line_id": "PO-1-01", "quantity": 1.0}],
                }
            },
            "vendor_invoices": {
                "INV-1": [{
                    "invoice_id": "INV-1", "invoice_date": "2026-08-12", "payment_status": "PAID",
                    "lines": [{"po_line_id": "PO-1-01", "quantity": 1.0}],
                }]
            },
        }
    }
    findings = check_state_consistency(bad_state)
    kinds = {f["kind"] for f in findings}
    assert kinds == {"capacity_exhausted", "temporal_inversion"}

    batch = tmp_path / "run_x"
    (batch / "phase_0").mkdir(parents=True)
    (batch / "lifecycle.json").write_text('{"envs": ["AcmeMarketplaceDesk"]}')
    (batch / "phase_0" / "construction.json").write_text(
        '{"candidates": [{"construction": {"rejection": {"reason": "inaccessible_evidence", "evidence": "no account_links"}}}]}'
    )
    agg = summarize_env_defects([tmp_path])
    assert agg["by_environment"]["AcmeMarketplaceDesk"]["counts"] == {"inaccessible_evidence": 1}

    # 3. Opt 3: cross-env link coverage + empty collections + zero ID leakage
    multi_state = {
        "Sender": {"offers": {"OFF-1:1": {"offer_id": "OFF-1"}, "OFF-2:1": {"offer_id": "OFF-2"}}},
        "Receiver": {"transports": {"TR-1": {"source_id": "OFF-1"}}, "claims": {}},
    }
    summary = render_link_coverage_summary(multi_state)
    assert "Receiver.transports references 1/2 distinct Sender.offers" in summary
    assert "Receiver.claims" in summary
    assert "OFF-1" not in summary and "TR-1" not in summary

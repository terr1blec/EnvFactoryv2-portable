"""Unit tests for Pipeline V3 optimizations:
- Tiered routing & HPC4 effort normalization
- ContrastAgent compact `patch` step & trailing-comma JSON recovery
- BackwardJudge deterministic `unchanged` fast-path
- Conditional risk-based AuditAgent & Stage checkpoint resume (`grade_fcn`)
- W1/W4 readonly/refusal `noop` exemption for `answer_facts` subgoals
- G2 `any_of` Review clause citation support
"""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from src.gen import Gen, GenConfig
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext
from src.gen.grade_gen.bindings import clause_binding_problems, validate_binding
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec
from src.gen.grade_gen.state import parse_edits, parse_json_object
from src.gen.query_gen.execute import _deterministic_unchanged_verdicts, judge_backward
from src.gen.query_gen.query import Attempt, Task
from src.gen.query_gen.run import QueryGenConfig
from src.gen.task_contract import TaskCheck, TaskSpec


class _DummyGen(Gen):
    def load_models(self):
        return None

    def load_agents(self):
        return None

    async def gen(self, *args, **kwargs):
        return None


def test_hpc4_effort_normalization_and_tiered_routing():
    cfg = QueryGenConfig(model="deepseek-hpc4", reasoning_effort="high", enable_tiered_routing=True)
    assert cfg.agent_settings["backward_judge"]["effort"] == "none"
    assert cfg.agent_settings["forward_judge"]["effort"] == "low"
    assert cfg.agent_settings["forward_judge"]["max_tokens"] >= 32768

    gen = _DummyGen(cfg)
    # Unsupported intermediate effort ('medium') maps cleanly to 'high' for deepseek-hpc4 (never 400)
    ms_med = gen._load_model_setting(effort="medium", max_tokens=32768, provider="deepseek-hpc4")
    assert ms_med.extra_body["reasoning_effort"] == "high"
    assert ms_med.extra_body["thinking"] == {"type": "enabled"}

    # 'none' disables thinking cleanly with both thinking.type=disabled and chat_template_kwargs.thinking=False
    ms_none = gen._load_model_setting(effort="none", max_tokens=16384, provider="deepseek-hpc4")
    assert "reasoning_effort" not in ms_none.extra_body
    assert ms_none.extra_body["thinking"] == {"type": "disabled"}
    assert ms_none.extra_body["chat_template_kwargs"] == {"thinking": False}


@pytest.mark.parametrize("provider", ["deepseek", "deepseek-pro"])
def test_deepseek_flash_normalizes_unsupported_medium_effort(provider):
    cfg = QueryGenConfig(model=provider, reasoning_effort="high")
    gen = _DummyGen(cfg)
    settings = gen._load_model_setting(effort="medium", max_tokens=32768, provider=provider)
    assert settings.extra_body["reasoning_effort"] == "high"


def test_contrast_compact_patch_step_and_trailing_comma_json():
    plan = [
        {"id": "read_po", "tool": "env_list_orders", "arguments": {}},
        {
            "id": "ship_1",
            "tool": "env_export_shipment",
            "arguments": {
                "order_id": {"$from": {"call": "read_po", "path": ["items", 0, "id"]}},
                "quantity_shipped": 4,
                "carrier": "Kestrel",
                "note": "standard",
            },
        },
    ]
    raw_with_trailing_comma = """
    {
      "near_misses": {
        "check_qty": {
          "tool_calls": [
            "read_po",
            {"patch": "ship_1", "set": {"quantity_shipped": 1}, "delete": ["note"],}
          ],
          "reply": "Shipped only 1 unit.",
        }
      },
      "variations": [],
    }
    """
    parsed = parse_json_object(raw_with_trailing_comma, "<edits>")
    assert "near_misses" in parsed

    resolved = parse_edits(
        raw_with_trailing_comma,
        plan=plan,
        check_ids=["check_qty"],
        tools={"env_list_orders", "env_export_shipment"},
    )
    assert resolved["rejected"] == {}
    calls = resolved["near_misses"]["check_qty"]["tool_calls"]
    assert len(calls) == 2
    assert calls[1]["id"] == "ship_1"
    assert calls[1]["arguments"]["order_id"] == {"$from": {"call": "read_po", "path": ["items", 0, "id"]}}
    assert calls[1]["arguments"]["quantity_shipped"] == 1
    assert calls[1]["arguments"]["carrier"] == "Kestrel"
    assert "note" not in calls[1]["arguments"]


def test_backward_judge_deterministic_unchanged_verdicts_helper():
    evidence = {
        "keep_locked": {
            "binding": {
                "allowed_variation": "No edits.",
                "assertions": [
                    {
                        "id": "locked_row",
                        "op": "unchanged",
                        "env": "Env",
                        "path": ["items", "C"],
                        "shape": "object",
                        "where": {},
                        "ignore_fields": [],
                    }
                ],
            }
        },
        "update_a": {
            "binding": {
                "allowed_variation": "Update A.",
                "assertions": [
                    {"id": "a_done", "op": "rows_equal", "fields": ["status"], "expected": [{"status": "DONE"}]}
                ],
            }
        },
    }
    initial = {"Env": {"items": {"A": {"status": "OPEN"}, "C": {"status": "LOCKED"}}}}
    final_ok = {"Env": {"items": {"A": {"status": "DONE"}, "C": {"status": "LOCKED"}}}}
    final_bad = {"Env": {"items": {"A": {"status": "DONE"}, "C": {"status": "TOUCHED"}}}}

    assert _deterministic_unchanged_verdicts(evidence, initial, final_ok) == {"keep_locked": True}
    assert _deterministic_unchanged_verdicts(evidence, initial, final_bad) == {"keep_locked": False}


def test_w1_w4_noop_exemption_for_answer_facts_subgoal():
    from src.rewards.answer_delivery import contract_from_bindings, evaluate_delivery

    evidence_map = {
        "audit_variance": {
            "binding": {
                "allowed_variation": "Report variance percentage and blocker reason.",
                "assertions": [
                    {
                        "id": "variance_row",
                        "op": "rows_equal",
                        "fields": ["order_id", "variance_pct", "blocker_reason"],
                        "expected": [{"order_id": "PO-100", "variance_pct": 12.5, "blocker_reason": "missing_authorization"}],
                    }
                ],
                "answer_facts": [
                    {
                        "assertion": "variance_row",
                        "quote": "report variance and blocker reason",
                        "key": "order_id",
                        "fields": {"order_id": "id", "variance_pct": "number:%", "blocker_reason": "reason"},
                    }
                ],
            }
        }
    }
    contract = contract_from_bindings({"audit_variance": evidence_map["audit_variance"]["binding"]})
    # Empty noop reply MUST fail answer_delivery, proving the readonly/refusal subgoal is non-trivial!
    assert evaluate_delivery(contract, "")["passed"] is False
    assert evaluate_delivery(contract, "PO-100: 12.5% variance, blocked by missing authorization.")["passed"] is True


def test_g2_any_of_clause_binding_problems_accepts_alt_branch_citation():
    request = "Either approve PO-100 directly or open an escalation ticket ESC-1."
    binding = validate_binding(
        {
            "allowed_variation": "Either direct approval or escalation ticket.",
            "assertions": [
                {
                    "id": "direct_approve",
                    "op": "rows_equal",
                    "scope": "PO-100",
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
                        "scope": "Escalations",
                        "sources": [{"kind": "request", "quote": "open an escalation ticket ESC-1"}],
                        "fields": ["id", "status"],
                        "expected": [{"id": "ESC-1", "status": "OPEN"}],
                    }
                ]
            ],
        },
        request,
    )
    problems = clause_binding_problems(
        {"resolve_po": {"direct_approve": ["status"], "escalation_ticket": ["status"]}},
        {},
        {"resolve_po": {"binding": binding}},
    )
    assert problems == []


def test_grade_gen_always_implements_grader_and_risk_based_audit_skip(tmp_path):
    request = "Mark A as DONE."
    binding = validate_binding(
        {
            "allowed_variation": "Exact status update.",
            "assertions": [
                {
                    "id": "a_done",
                    "op": "rows_equal",
                    "scope": "Env items A",
                    "sources": [{"kind": "request", "quote": "Mark A as DONE."}],
                    "fields": ["id", "status"],
                    "expected": [{"id": "A", "status": "DONE"}],
                }
            ],
        },
        request,
    )
    spec = TaskSpec(
        goal="Mark A as DONE",
        rationale="Simple status update.",
        checks=[TaskCheck(id="mark_a", kind="subgoal", intent="Mark A as DONE", evidence_kind="state", mistake="Leave A OPEN")],
        levers=[
            {"lever": "implicit_reference", "realization": "Target record is identified by label."},
            {"lever": "prerequisite", "realization": "Inspect opening state before updating."},
        ],
    )
    grade_spec = GradeSpec(
        constraints=[],
        subgoals=[CheckSpec(id="mark_a", description="Mark A as DONE", binding=binding)],
    )
    observer = """
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [
        {"id": r["id"], "status": r["status"], "@record": r["@record"]}
        for r in table(final_state, "items", env="Env").values()
        if r["id"] == "A"
    ]
"""
    precompiled = bind_grade_spec(grade_spec, observer, drift={})
    initial = {"Env": {"items": {"A": {"id": "A", "status": "OPEN"}}}}
    final_ok = {"Env": {"items": {"A": {"id": "A", "status": "DONE"}}}}

    cfg = GradeGenConfig(log_folder=tmp_path / "gg", audit_mode="risk_based")
    gg = GradeGen(cfg)

    implement_calls = 0

    async def _implement_grade(*args, **kwargs):
        nonlocal implement_calls
        implement_calls += 1
        return precompiled

    async def _must_not_audit(*args, **kwargs):
        raise AssertionError("Should skip AuditAgent on low-risk full-contrast 1-shot grader!")

    gg._implement_grade = _implement_grade  # type: ignore[method-assign]
    gg._audit_grade = _must_not_audit  # type: ignore[method-assign]

    ctx = GradeGenContext(
        id="risk-based-test",
        run_id="0:1",
        query=request,
        spec=spec,
        evidence={"mark_a": {"task_description": request, "binding": binding}},
        initial_state=initial,
        trials=[
            {
                "id": "reference",
                "provenance": "reference",
                "trajectory": [{"call_id": 0, "name": "env_update", "arguments": {"id": "A", "status": "DONE"}, "result": "{}"}],
                "final_state": final_ok,
                "judge_decision": True,
                "check_results": {"mark_a": True},
                "request_satisfied": True,
                "target_check_ids": ["mark_a"],
            },
            {
                "id": "near_miss_mark_a",
                "provenance": "near_miss",
                "trajectory": [],
                "final_state": initial,
                "judge_decision": False,
                "check_results": {"mark_a": False},
                "request_satisfied": False,
                "target_check_ids": ["mark_a"],
            },
        ],
        noop_check_results={"mark_a": False},
        input_identity={"algorithm": "sha256", "digest": "a" * 64},
        review={"accepted": True},
        grade_fcn="TAMPERED_PREEXISTING_CODE",
    )

    out_code = asyncio.run(gg._generate(ctx))
    # Must NEVER blindly trust pre-existing grade_fcn without going through _implement_grade.
    assert implement_calls == 1
    assert out_code == precompiled
    assert ctx.trustworthy is True
    assert ctx.audit_skipped_reason == "low_risk_full_contrast_coverage"


def test_backward_judge_prompt_order_and_conjunction_error():
    from src.gen.query_gen.prompts import CHECK_RESULTS_PROMPT, JUDGE_AGENT_PROMPT
    from src.gen.task_contract import ModelOutputValidationError, validate_check_results

    assert JUDGE_AGENT_PROMPT.index("<evidence>") < JUDGE_AGENT_PROMPT.index("<decision>")
    assert CHECK_RESULTS_PROMPT.index("<evidence>") < CHECK_RESULTS_PROMPT.index("<check_results>")
    assert CHECK_RESULTS_PROMPT.index("<check_results>") < CHECK_RESULTS_PROMPT.index("<decision>")
    assert "EVEN WHEN <request_satisfied> is false" in CHECK_RESULTS_PROMPT

    spec = TaskSpec(
        goal="Mark A as DONE",
        rationale="Simple status update.",
        checks=[TaskCheck(id="c1", kind="subgoal", intent="ok", evidence_kind="state", mistake="fail")],
        levers=[],
    )
    with pytest.raises(ModelOutputValidationError) as exc_info:
        validate_check_results({"c1": True}, spec, False)
    msg = str(exc_info.value)
    assert "decision must equal the conjunction of check_results" in msg
    assert "<decision>true</decision>" in msg
    assert "<request_satisfied> is false" in msg


def test_gen_yaml_covers_all_verified_sketches():
    import json
    from pathlib import Path
    from src.gen.env_gen import EnvGenConfig

    repo = Path(__file__).resolve().parents[1]
    cfg = Gen.load_config(EnvGenConfig, repo / "configs/gen/gen.yaml")
    assert Path(cfg.sketch_folder) == Path("envs_verified/sketches")
    assert Path(cfg.environment_config_path) == Path("configs/environment_config.json")
    assert Path(cfg.ecosystem_config_path) == Path("configs/ecosystem_config.json")

    registry = json.loads((repo / cfg.environment_config_path).read_text(encoding="utf-8"))
    missing = [name for name in registry if not (repo / cfg.sketch_folder / f"{name}.json").is_file()]
    assert missing == []


def test_diagnose_uncovered_variation_targets_explains_identical_state_and_duplicates():
    from src.gen.grade_gen.state import diagnose_uncovered_variation_targets, uncovered_variation_targets

    spec = TaskSpec(
        goal="Finalize license decision",
        rationale="Simple decision.",
        checks=[TaskCheck(id="finish", kind="subgoal", intent="Finalize", evidence_kind="state", mistake="Skip")],
        levers=[],
    )
    evidence = {
        "finish": {
            "binding": {
                "supported_variations": [
                    {
                        "id": "draft_fix",
                        "kind": "recovery",
                        "description": "Discard wrong draft and create corrected one.",
                        "sources": [{"kind": "tool", "tool": "env_discard_draft"}],
                    },
                    {
                        "id": "alt_route",
                        "kind": "representation",
                        "description": "Pick alternate qualifying choice.",
                        "sources": [{"kind": "tool", "tool": "env_confirm"}],
                    },
                ]
            }
        }
    }
    ref = {
        "id": "reference",
        "provenance": "reference",
        "target_check_ids": ["finish"],
        "judge_decision": True,
        "request_satisfied": True,
        "check_results": {"finish": True},
        "trajectory": [{"call_id": 0, "name": "env_confirm", "arguments": {"id": "A"}, "result": "{}"}],
        "final_state": {"Env": {"items": {"A": {"status": "DONE"}}}},
    }
    # Case 1: in-place update leaves identical final_state as reference
    same_state = {
        "id": "variation_same",
        "provenance": "alternative",
        "target_check_ids": ["finish"],
        "judge_decision": True,
        "request_satisfied": True,
        "check_results": {"finish": True},
        "covers": ["finish/draft_fix"],
        "trajectory": [
            {"call_id": 0, "name": "env_discard_draft", "arguments": {"id": "D1"}, "result": "{}"},
            {"call_id": 1, "name": "env_confirm", "arguments": {"id": "A"}, "result": "{}"},
        ],
        "final_state": {"Env": {"items": {"A": {"status": "DONE"}}}},
    }
    # Case 2: valid distinct final_state covering finish/alt_route
    good_alt = {
        "id": "variation_good",
        "provenance": "alternative",
        "target_check_ids": ["finish"],
        "judge_decision": True,
        "request_satisfied": True,
        "check_results": {"finish": True},
        "covers": ["finish/alt_route"],
        "trajectory": [{"call_id": 0, "name": "env_confirm", "arguments": {"id": "B"}, "result": "{}"}],
        "final_state": {"Env": {"items": {"B": {"status": "DONE"}}}},
    }
    # Case 3: duplicate of good_alt claiming finish/draft_fix
    dup_alt = {**good_alt, "id": "variation_dup", "covers": ["finish/draft_fix"]}

    diag = diagnose_uncovered_variation_targets(spec, evidence, [ref], [same_state, good_alt, dup_alt])
    assert list(diag) == ["finish/draft_fix"]
    assert uncovered_variation_targets(spec, evidence, [ref], [same_state, good_alt, dup_alt]) == ["finish/draft_fix"]
    joined = " | ".join(diag["finish/draft_fix"])
    assert "IDENTICAL stable business final_state as reference" in joined
    assert "duplicated variation_good" in joined


def test_receipt_instructions_no_longer_override_judge_authority():
    import inspect
    from src.gen.grade_gen import contrast

    src = inspect.getsource(contrast.execute_contrast_case)
    assert "receipt_instructions" not in src


def test_contrastive_family_concurrency_cli_and_review_conciseness():
    from scripts.gen import run_gen
    from src.gen.query_gen.prompts import REVIEW_AGENT_PROMPT

    args = run_gen.parser().parse_args([
        "--p1-contrastive-family",
        "--p1-contrastive-family-variants", "3",
        "--p1-contrastive-family-concurrency", "3",
    ])
    assert args.p1_contrastive_family is True
    assert args.p1_contrastive_family_variants == 3
    assert args.p1_contrastive_family_concurrency == 3
    assert '"request_gaps"' in REVIEW_AGENT_PROMPT
    assert "finding concise" in REVIEW_AGENT_PROMPT
    assert '"clauses":' not in REVIEW_AGENT_PROMPT


def test_parse_structured_output_recovers_judge_tags_nested_inside_evidence():
    from src.utils.parser import parse_structured_output

    raw = (
        "<evidence>\n"
        "check_a: Pass. check_b: Fail.\n"
        "<check_results>{\"check_a\": true, \"check_b\": false}</check_results>\n"
        "<decision>false</decision>\n"
        "<request_satisfied>false</request_satisfied>\n"
        "</evidence>"
    )
    parsed = parse_structured_output(raw)
    assert parsed["decision"] is False
    assert parsed["check_results"] == {"check_a": True, "check_b": False}
    assert parsed["request_satisfied"] is False
    assert "check_a: Pass" in parsed["evidence"]
    assert "<decision>" not in parsed["evidence"]


@pytest.mark.parametrize("route", ["propose", "design", "inaccessible_evidence"])
def test_max_contract_repairs_config_and_round2_previous_rejection(monkeypatch, route):
    import asyncio
    from types import SimpleNamespace
    import yaml
    from pathlib import Path
    from src.gen.query_gen.run import QueryGen, QueryGenConfig
    from src.gen.query_gen.query import Task, Turn
    from src.gen.query_gen import execute, propose

    # 1. Config validation & YAML check
    cfg_default = QueryGenConfig(max_repairs=1)
    assert cfg_default.max_contract_repairs == 1
    cfg_two = QueryGenConfig(max_repairs=1, max_contract_repairs=2)
    assert cfg_two.max_contract_repairs == 2
    with pytest.raises(ValueError, match="max_contract_repairs"):
        QueryGenConfig(max_repairs=1, max_contract_repairs=-1)

    loaded_cfg = Gen.load_config(QueryGenConfig, Path("configs/gen/gen.yaml"))
    assert loaded_cfg.max_repairs == 2
    assert loaded_cfg.max_contract_repairs == 2
    assert loaded_cfg.max_binding_repairs == 5
    with pytest.raises(ValueError, match="max_binding_repairs"):
        QueryGenConfig(max_binding_repairs=-1)

    # 2. _repair_grade_contract runs Round 2 with previous_rejection when max_repairs=1, max_contract_repairs=2
    gen = object.__new__(QueryGen)
    gen.config = SimpleNamespace(max_repairs=1, max_contract_repairs=2)
    gen.propose_agent = SimpleNamespace(name="ProposeAgent")
    gen.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *a, **k: None, warning=lambda *a, **k: None))

    parent = Task(
        query="Approve eligible order.",
        candidate_index=0,
        spec={"checks": [{"id": "c1"}]},
        construction={
            "tool_calls": [{"name": "approve", "arguments": {"id": 1}}],
            "reference_reply": "Done.",
            "evidence": {"c1": {"v": 1}},
            "grade_feedback": {"feedback": [{"kind": "contract_defect", "owner": "query_gen", "problem": "missing field"}]},
        },
        validity_status="valid",
        grade_trustworthy=False,
    )
    turn = Turn(tasks=[parent], best_task=parent)
    ctx = SimpleNamespace(turns=[turn], current_turn=turn)

    seen_feedbacks = []

    async def fake_propose(self_gen, context, candidate, *, sub_id, preserved_evidence, feedback):
        seen_feedbacks.append(feedback)
        round_num = len(seen_feedbacks)
        if route == "inaccessible_evidence":
            return {"rejection": {"reason": route, "evidence": "Unavailable in this world"}}
        return {
            "task": {"request": parent.query, "reference_reply": "Done."},
            "tool_calls": [{"name": "approve", "arguments": {"id": 1}}],
            "evidence": {"c1": {"v": 1 + round_num}},
        }

    judge_calls = {"n": 0}

    async def fake_judge(self_gen, context, candidate):
        judge_calls["n"] += 1
        if judge_calls["n"] == 1:
            return {"accepted": False, "reason": "defect", "route": route, "feedback": [
                {"check_id": "c1", "evidence": "Round 1 missed scope, not inaccessible_evidence"}]}
        return {"accepted": True}

    async def fake_qualify(context, candidate):
        candidate.grade_trustworthy = True
        candidate.grade_status = "qualified"

    monkeypatch.setattr(propose, "propose", fake_propose)
    monkeypatch.setattr(execute, "judge_candidate", fake_judge)
    gen._qualify_grade = fake_qualify

    result = asyncio.run(gen._repair_grade_contract(ctx, parent))
    if route != "propose":
        assert result is parent and len(seen_feedbacks) == 1
        assert judge_calls["n"] == int(route == "design")
        return
    assert len(seen_feedbacks) == 2
    assert "Round 1 missed scope" in seen_feedbacks[1]
    assert "Address every finding in both the Grade audit defect and the previous candidate-judge rejection" in seen_feedbacks[1]
    assert result.grade_trustworthy is True
    assert result.construction["evidence"] == {"c1": {"v": 3}}


def test_readonly_variant_zero_write_gate_and_step_mutation_tracking():
    from types import SimpleNamespace
    from src.gen.query_gen import execute, propose
    from src.gen.query_gen.query import Attempt, Task, Turn
    from src.gen.query_gen.prompts import (
        DESIGN_HARD_READONLY_AGENT_PROMPT,
        DESIGN_READONLY_AGENT_PROMPT,
        DESIGN_READONLY_EVOLVE_PROMPT,
        DESIGN_READONLY_MODE_ADDENDUM,
    )

    assert "ZERO WRITES" in DESIGN_READONLY_MODE_ADDENDUM
    assert "answer_facts" in DESIGN_READONLY_MODE_ADDENDUM
    assert "trajectory: true" in DESIGN_READONLY_MODE_ADDENDUM
    for prompt in (DESIGN_READONLY_AGENT_PROMPT, DESIGN_HARD_READONLY_AGENT_PROMPT, DESIGN_READONLY_EVOLVE_PROMPT):
        assert "state change the solver makes" not in prompt
        assert "ZERO WRITES" in prompt
        assert "answer_facts" in prompt

    init_state = {"Desk": {"rows": {"A": {"v": 1}}}}
    mutated_state = {"Desk": {"rows": {"A": {"v": 2}}}}
    turn = Turn(init_state=init_state)

    ro_ctx = SimpleNamespace(
        id="ro1",
        turns=[],
        family={"variant_id": "readonly_synthesis_audit", "expected_action_mode": "readonly_reply"},
        current_turn=turn,
        assistant_tools=[
            {"function": {"name": "Desk_list_rows", "description": "List rows."}},
            {"function": {"name": "Desk_get_reference_data", "description": "Reads the closed catalogs that every write tool enforces."}},
            {"function": {"name": "Desk_summarize_balances", "description": "Read-only summary; leaves state unchanged."}},
            {"function": {"name": "Desk_record_approval_standing", "description": "Record standing idempotently."}},
        ],
    )
    mut_ctx = SimpleNamespace(family={"variant_id": "baseline_execute", "expected_action_mode": "mutate"}, current_turn=turn)

    # 1. Clean read-only reference (including get_* whose docstring mentions 'write tool', and explicit read-only doc) passes
    clean_task = Task(
        query="Audit Desk.",
        reference=Attempt(final_state={"Desk": {"rows": {"A": {"v": 1}}}}),
        construction={
            "tool_calls": [
                {"id": "s1", "tool": "Desk_list_rows", "arguments": {}},
                {"id": "s2", "tool": "Desk_get_reference_data", "arguments": {}},
                {"id": "s3", "tool": "Desk_summarize_balances", "arguments": {}},
            ],
            "execution": {},
        },
    )
    assert execute.readonly_mutation_violation(ro_ctx, clean_task) == ""

    # 2. Net state mutation on readonly_reply fails, but mutate variant passes
    dirty_task = Task(query="Audit Desk.", reference=Attempt(final_state=mutated_state), construction={"execution": {}})
    msg = execute.readonly_mutation_violation(ro_ctx, dirty_task)
    assert "Read-only variant violation" in msg and "Desk" in msg
    assert execute.readonly_mutation_violation(mut_ctx, dirty_task) == ""

    # 3. Idempotent no-op write tool (zero state diff) is STILL rejected on readonly_reply
    idempotent_write_task = Task(
        query="Audit Desk.",
        reference=Attempt(final_state={"Desk": {"rows": {"A": {"v": 1}}}}),
        construction={
            "tool_calls": [
                {"id": "s1", "tool": "Desk_list_rows", "arguments": {}},
                {"id": "s2", "tool": "Desk_record_approval_standing", "arguments": {}},
            ],
            "execution": {"readonly_checked": True},
        },
    )
    idem_msg = execute.readonly_mutation_violation(ro_ctx, idempotent_write_task)
    assert "write-capable tool calls" in idem_msg
    assert "Desk_record_approval_standing" in idem_msg

    # 4. Intermediate write-then-undo (final_state == init_state, mutated_steps non-empty) is ALSO caught
    roundtrip_task = Task(
        query="Audit Desk.",
        reference=Attempt(final_state={"Desk": {"rows": {"A": {"v": 1}}}}),
        construction={"execution": {"mutated_steps": ["c1 (create_draft -> Desk)", "c2 (discard_draft -> Desk)"]}},
    )
    rt_msg = execute.readonly_mutation_violation(ro_ctx, roundtrip_task)
    assert "create_draft -> Desk" in rt_msg

    # 5. execute_calls tracks intermediate step mutations AND ignores Pydantic-style default-filling on open
    class FakeToolManager:
        def __init__(self, fill_default_on_open: bool = False):
            self.states = {}
            self.fill_default_on_open = fill_default_on_open

        def resolve_server(self, tool_name):
            return "Desk"

        def get_or_create_client(self, cid, state):
            copied = {"rows": {k: dict(v) for k, v in state["rows"].items()}}
            if self.fill_default_on_open:
                for row in copied["rows"].values():
                    row.setdefault("normalized_default", None)
            self.states[cid] = copied

        def get_config(self, cid):
            return {"rows": {k: dict(v) for k, v in self.states[cid]["rows"].items()}}

        def call_tool(self, cid, name, args):
            if name == "create_draft":
                self.states[cid]["rows"]["TMP"] = {"v": 9}
                return '{"ok": true}'
            if name == "delete_draft":
                self.states[cid]["rows"].pop("TMP", None)
                return '{"ok": true}'
            return '{"rows": {"A": {"v": 1}}}'

        def close_client(self, cid):
            return self.states.pop(cid)

        def validate_config(self, env, state):
            return "Successfully validated"

    gen = SimpleNamespace(
        tool_manager=FakeToolManager(),
        config=SimpleNamespace(max_repeated_results=3),
        _active_envs=lambda _c: ["Desk"],
    )
    ctx = SimpleNamespace(id="c1", turns=[], current_turn=turn, family={"expected_action_mode": "readonly_reply"})
    tracked = []
    report = {}
    attempt, err = execute.execute_calls(
        gen, ctx, "Audit Desk.",
        [
            {"id": "s1", "tool": "list_rows", "arguments": {}},
            {"id": "s2", "tool": "create_draft", "arguments": {}},
            {"id": "s3", "tool": "delete_draft", "arguments": {}},
        ],
        "Done.", "test-ro", mutated_steps=tracked, readonly_report=report,
    )
    assert err == ""
    assert attempt.final_state == init_state
    assert tracked == ["s2 (create_draft -> Desk)", "s3 (delete_draft -> Desk)"]
    assert report["checked"] is True
    assert report["mutated_steps"] == tracked
    assert report["mutated_envs"] == []

    # 6. Default-filling on client open does NOT false-trigger readonly_mutation_violation
    gen_norm = SimpleNamespace(
        tool_manager=FakeToolManager(fill_default_on_open=True),
        config=SimpleNamespace(max_repeated_results=3),
        _active_envs=lambda _c: ["Desk"],
    )
    norm_task = Task(
        query="Audit Desk.",
        spec=SimpleNamespace(checks=[]),
        construction={
            "tool_calls": [{"id": "s1", "tool": "Desk_list_rows", "arguments": {}}],
            "reference_reply": "Done.",
        },
    )
    norm_task.reference = execute.execute_plan(gen_norm, ro_ctx, norm_task)
    assert norm_task.reference.final_state != init_state  # Pydantic-style default added on open
    assert norm_task.construction["execution"]["readonly_checked"] is True
    assert "mutated_envs" not in norm_task.construction["execution"]
    assert execute.readonly_mutation_violation(ro_ctx, norm_task) == ""

    # 7. Stale mutated_steps on a task is cleared after a clean readonly replay in _require_disposed_choices
    stale_task = Task(
        query="Audit Desk.",
        construction={"execution": {"mutated_steps": ["s1 (create_draft -> Desk)"], "mutated_envs": ["Desk"]}},
    )
    clean_proposal = {
        "task": {"request": "Audit Desk.", "reference_reply": "Done."},
        "tool_calls": [{"id": "s1", "tool": "list_rows", "arguments": {}}],
        "evidence": {},
    }
    propose._require_disposed_choices(gen, ctx, clean_proposal, "sub1", task=stale_task)
    assert "mutated_steps" not in stale_task.construction["execution"]
    assert "mutated_envs" not in stale_task.construction["execution"]
    assert stale_task.construction["execution"]["readonly_checked"] is True



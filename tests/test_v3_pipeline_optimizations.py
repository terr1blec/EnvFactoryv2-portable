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
    assert cfg.agent_settings["forward_judge"]["effort"] == "none"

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


def test_backward_judge_deterministic_unchanged_fast_path():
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

    # When ALL checks are unchanged-only, judge_backward short-circuits without calling any LLM!
    spec = TaskSpec(
        goal="Preserve C",
        rationale="Keep C untouched.",
        checks=[TaskCheck(id="keep_locked", kind="constraint", intent="Do not touch C", evidence_kind="preservation", mistake="Modify C")],
        levers=[],
    )
    task = Task(candidate_index=0, query="Do not touch C.", spec=spec, construction={"evidence": {"keep_locked": evidence["keep_locked"]}})
    attempt = Attempt(trajectory=[], final_state=final_bad, state_diff="", termination_reason="assistant_final")
    context = SimpleNamespace(id="ctx-1", current_turn=SimpleNamespace(init_state=initial))
    fake_gen = SimpleNamespace(
        config=SimpleNamespace(output_max_retries=1),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        context_manager=SimpleNamespace(
            reset_session=lambda *a, **kw: None,
            set_prompt=lambda *a, **kw: None,
            clear_prompt_contract=lambda *a, **kw: None,
        ),
        logger=SimpleNamespace(logger=SimpleNamespace(warning=lambda *a, **kw: None, info=lambda *a, **kw: None)),
        _run_agent=lambda *a, **kw: (_ for _ in ()).throw(AssertionError("LLM must not be called")),
    )
    asyncio.run(judge_backward(fake_gen, context, sub_id="bj-1", task=task, attempt=attempt))
    assert attempt.judge.decision is False
    assert attempt.judge.check_results == {"keep_locked": False}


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


def test_grade_gen_resume_and_risk_based_audit_skip(tmp_path):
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

    async def _must_not_call(*args, **kwargs):
        raise AssertionError("Should skip GradeAgent and AuditAgent on pre-validated low-risk checkpoint!")

    gg._implement_grade = _must_not_call  # type: ignore[method-assign]
    gg._audit_grade = _must_not_call  # type: ignore[method-assign]

    ctx = GradeGenContext(
        id="resume-test",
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
        grade_fcn=precompiled,
    )

    out_code = asyncio.run(gg._generate(ctx))
    assert out_code == precompiled
    assert ctx.trustworthy is True
    assert ctx.audit_skipped_reason == "low_risk_full_contrast_coverage"

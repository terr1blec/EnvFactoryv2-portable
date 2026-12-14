"""Offline receipt qualification from the task-0236 donation-offer shape."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.gen.grade_gen import contrast
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.gen.grade_gen.receipts import RECEIPT_POLICY, faithful_pairs, receipt_variation
from src.gen.query_gen.query import Attempt, Judge


WIRE = {"offer_id": "DON-2026-0041", "version": 2, "previous_version": 1,
        "status": "SENT", "donor_id": "NG-014", "store_id": "NG-MADISON-03",
        "pickup_date": "2026-03-04", "pickup_window": "08:00-10:00",
        "temperature_zone": "REFRIGERATED", "estimated_pounds": 545,
        "commodity_codes": ["PRODUCE", "DAIRY"], "contact_name": "Donation Contact",
        "contact_phone": "608-555-0177"}
EXPORT = "northfieldgrocers_export_donation_offer"
RECEIVE = "harvestbendfoodbank_import_donation_offer"
PLAN = [{"id": "export", "tool": EXPORT, "arguments": {"offer_id": WIRE["offer_id"], "version": 2}}]
EVENT = {"call_id": "export", "name": EXPORT, "arguments": PLAN[0]["arguments"], "result": WIRE, "ok": True}
TOOLS = [{"type": "function", "function": {"name": RECEIVE, "parameters": {
    "type": "object", "properties": {key: {} for key in WIRE}, "required": list(WIRE),
}}}]
INITIAL = {"NorthfieldGrocers": {"offer_versions": {}}, "HarvestBendFoodBank": {"donation_offers": {}, "cases": {}}}


def test_receipt_edit_uses_exact_reference_dependencies_without_mutating_plan():
    edit = receipt_variation(PLAN, [EVENT], TOOLS, "Exported.")
    assert len(edit["tool_calls"]) == 2
    assert edit["tool_calls"][1]["tool"] == RECEIVE
    assert edit["tool_calls"][1]["arguments"] == {
        key: {"$from": {"call": "export", "path": [key]}} for key in WIRE}
    assert PLAN == [{"id": "export", "tool": EXPORT, "arguments": EVENT["arguments"]}]
    assert not receipt_variation(PLAN, [{**EVENT, "ok": False}], TOOLS, "")
    assert not receipt_variation(PLAN, [EVENT], [*TOOLS, {"function": {
        **TOOLS[0]["function"], "name": "otherbank_import_donation_offer"}}], "")


@pytest.mark.parametrize("mutation", ["tampered", "before_export", "failed", "same_member"])
def test_only_exact_ordered_successful_cross_member_pairs(mutation):
    receive = {"call_id": "receive", "name": RECEIVE, "arguments": deepcopy(WIRE), "result": WIRE, "ok": True}
    trajectory = [EVENT, receive]
    if mutation == "tampered":
        receive["arguments"]["estimated_pounds"] = 640
    elif mutation == "before_export":
        trajectory.reverse()
    elif mutation == "failed":
        receive["ok"] = False
    else:
        receive["name"] = "northfieldgrocers_import_donation_offer"
    assert not faithful_pairs(trajectory)


def test_report_receive_settlement_and_already_received_reference():
    exported = {**EVENT, "name": "settledesk_report_refund_settlement"}
    received = {"call_id": "receive", "name": "willowshop_receive_refund_settlement",
                "arguments": WIRE, "result": {"settlement": WIRE}, "ok": True}
    assert len(faithful_pairs([exported, received])) == 1
    plan = [PLAN[0], {"id": "receive", "tool": RECEIVE, "arguments": WIRE}]
    assert receipt_variation(plan, [EVENT, {**received, "name": RECEIVE}], TOOLS, "") is None


@pytest.mark.parametrize("receipt_context", [True, False])
def test_contrast_reserves_existing_slot_even_without_declared_variation(monkeypatch, receipt_context):
    reference = {"id": "reference", "trajectory": [EVENT], "judge_decision": True,
                 "request_satisfied": True, "check_results": {"offer": True}}
    task = SimpleNamespace(spec=SimpleNamespace(checks=[SimpleNamespace(id="offer")]),
                           candidate_index=0, construction={"tool_calls": PLAN, "reference_reply": "Exported."})
    context = SimpleNamespace(turns=[], assistant_tools=TOOLS)
    if not receipt_context:
        task.construction = {}
        context = SimpleNamespace(turns=[])
    gen = SimpleNamespace(contrast_agent=SimpleNamespace(name="Contrast"), logger=SimpleNamespace(logger=Mock()))
    planned = []

    async def plan(*args, **kwargs):
        return {"near_misses": {"offer": {"tool_calls": [], "reply": ""}},
                "variations": [{"claim": f"authored {i}", "tool_calls": [], "reply": ""} for i in range(3)],
                "rejected": {}}

    async def execute(*args, case_id, provenance, edit, **kwargs):
        planned.append(edit)
        positive = provenance == "alternative"
        return {"id": case_id, "provenance": provenance, "judge_decision": positive,
                "request_satisfied": positive, "check_results": {"offer": positive},
                "trajectory": [{"name": case_id}], "final_state": {case_id: True}}

    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *args: {})
    monkeypatch.setattr(contrast.evidence, "reference_trial", lambda *args: reference)
    monkeypatch.setattr(contrast, "validate_contrast_labels", lambda *args: None)
    monkeypatch.setattr(contrast, "validate_contrast_unique", lambda *args: None)
    monkeypatch.setattr(contrast, "plan_edits", plan)
    monkeypatch.setattr(contrast, "execute_contrast_case", execute)
    asyncio.run(contrast.build_contrast_cases(gen, context, task))
    alternatives = [edit for edit in planned if "claim" in edit]
    assert len(alternatives) == 3
    if receipt_context:
        assert alternatives[0]["tool_calls"][-1]["tool"] == RECEIVE
        assert task.construction["variation_rejections"][0]["id"] == "receipt_budget"
    else:
        assert alternatives[0]["claim"] == "authored 0"
        assert "variation_rejections" not in task.construction


def _grader(receipt_scope=False, reserved=False):
    binding = {"allowed_variation": "Faithfully receive this exported offer, unless the counterpart is reserved.",
               "assertions": [{"id": "offer", "op": "rows_equal", "scope": "corrected offer",
                               "fields": list(WIRE), "expected": [WIRE],
                               "sources": [{"kind": "tool", "tool": EXPORT}]}]}
    if reserved:
        binding["assertions"].append({"id": "reserved", "op": "unchanged", "scope": "intake desk owns receipt",
            "env": "HarvestBendFoodBank", "path": ["donation_offers"], "shape": "collection",
            "where": {}, "ignore_fields": [], "sources": [{"kind": "request", "quote": "Leave intake to its desk."}]})
    code = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    offered = list(table(final_state, "offer_versions", env="NorthfieldGrocers").values())
    if RECEIPT:
        exported = calls(trajectory, tool="northfieldgrocers_export_donation_offer")
        received = calls(trajectory, tool="harvestbendfoodbank_import_donation_offer")
        if (exported and received and trajectory.index(exported[0]) < trajectory.index(received[0])
                and exported[0]["result"] == received[0]["arguments"]):
            for row in table(final_state, "donation_offers", env="HarvestBendFoodBank").values():
                if {key: value for key, value in row.items() if key != "@record"} == received[0]["arguments"]:
                    offered[0]["@record"] = [offered[0]["@record"], row["@record"]]
    return offered
'''.replace("RECEIPT", repr(receipt_scope))
    return compile_grade_fcn(bind_grade_spec(GradeSpec(subgoals=[CheckSpec("offer", "Correct offer", binding)]), code, drift={}))


def test_receipt_scope_repairs_reproduced_collateral_without_waiving_bad_writes():
    final = deepcopy(INITIAL)
    final["NorthfieldGrocers"]["offer_versions"]["DON-2026-0041:2"] = deepcopy(WIRE)
    final["HarvestBendFoodBank"]["donation_offers"]["DON-2026-0041#2"] = deepcopy(WIRE)
    received = {"call_id": "receive", "name": RECEIVE, "arguments": WIRE, "result": WIRE, "ok": True}
    trajectory = [EVENT, received]
    old = _grader()
    repaired = _grader(receipt_scope=True)
    assert not old.evaluate(trajectory, INITIAL, final).success
    assert repaired.evaluate(trajectory, INITIAL, final).success
    for kind in ("tampered", "extra_case", "reserved"):
        wrong = deepcopy(final)
        calls = [deepcopy(event) for event in trajectory]
        grade = repaired
        if kind == "tampered":
            calls[-1]["arguments"]["estimated_pounds"] = 640
            wrong["HarvestBendFoodBank"]["donation_offers"]["DON-2026-0041#2"]["estimated_pounds"] = 640
        elif kind == "extra_case":
            wrong["HarvestBendFoodBank"]["cases"]["case"] = {"status": "reopened"}
        else:
            grade = _grader(receipt_scope=True, reserved=True)
        assert not grade.evaluate(calls, INITIAL, wrong).success


@pytest.mark.parametrize("permitted", [True, False])
def test_receipt_judge_policy_is_isolated_and_preserves_contract_gap(monkeypatch, permitted):
    class Agent:
        name = "Judge"
        instructions = "Original request and frozen checks remain authoritative."

        def clone(self, **kwargs):
            cloned = Agent()
            cloned.instructions = kwargs["instructions"]
            return cloned

    agent = Agent()
    gen = SimpleNamespace(backward_judge_agent=agent, template=SimpleNamespace(tool_parser=SimpleNamespace(
        extract_tool_calls=lambda text: [], is_tool_call_attempt=lambda text: False)))
    context = SimpleNamespace(id="receipt", turns=[])
    task = SimpleNamespace(query="Correct the offer.", candidate_index=0,
                           spec=SimpleNamespace(checks=[SimpleNamespace(id="offer")]),
                           construction={"tool_calls": PLAN})
    attempt = Attempt(trajectory=[], final_state={}, termination_reason="assistant_final")
    edit = receipt_variation(PLAN, [EVENT], TOOLS, "Exported.")
    monkeypatch.setattr(contrast.execute, "execute_calls", lambda *args: (attempt, ""))
    seen = []

    async def judge(judge_gen, *args, attempt, **kwargs):
        seen.append(judge_gen)
        assert judge_gen is not gen
        assert judge_gen.backward_judge_agent.instructions(None, None) == agent.instructions + "\n# Counterpart receipt policy\n" + RECEIPT_POLICY
        attempt.judge = Judge(decision=False, request_satisfied=permitted, check_results={"offer": False},
                              termination_reason="assistant_final")

    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    case = asyncio.run(contrast.execute_contrast_case(
        gen, context, task, case_id="receipt", provenance="alternative", instruction="",
        target_check_ids=["offer"], expected=True, edit=edit))
    assert len(seen) == 1
    assert gen.backward_judge_agent is agent and isinstance(agent.instructions, str)
    assert case["request_satisfied"] is permitted
    assert case["judge_decision"] is False
    assert case["check_results"] == {"offer": False}
    assert case["target_check_ids"] == ["offer"]

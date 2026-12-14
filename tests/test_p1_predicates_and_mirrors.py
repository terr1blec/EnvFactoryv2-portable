from src.gen.grade_gen.helpers import _gg_match_predicate, same_records
from src.gen.grade_gen.helpers import faithful_mirror_claims, _gg_claims, _gg_unclaimed
from src.gen.grade_gen.bindings import validate_binding
import pytest
import asyncio
from types import SimpleNamespace
from unittest.mock import Mock
from src.gen.grade_gen import contrast
from src.gen.grade_gen.receipts import receipt_variation


def test_reference_boundary():
    spec = {"op": "contains_tokens", "tokens": ["C-4417"]}
    assert _gg_match_predicate("Consent form C-4417, signed by spouse", spec)
    assert not _gg_match_predicate("C-44170", spec)
    assert not _gg_match_predicate("Consent signed", spec)


def test_predicates_and_legacy():
    assert _gg_match_predicate("a", {"op": "one_of", "values": ["a", "b"]})
    assert not _gg_match_predicate("c", {"op": "one_of", "values": ["a", "b"]})
    assert not _gg_match_predicate(True, {"op": "numeric_range", "min": 0, "max": 2})
    assert not _gg_match_predicate("  ", {"op": "non_empty"})
    assert same_records([{"x": 1}], [{"x": 1}], ["x"])
    assert not same_records([{"x": True}], [{"x": 1}], ["x"])


def test_unresolved_blocks_freeze():
    binding = {"assertions": [{"id": "facts", "op": "rows_equal", "scope": "record",
        "fields": ["x"], "expected": [{"x": 1}], "modality": "unresolved",
        "sources": [{"kind": "request", "quote": "Save"}]}], "allowed_variation": "Any id"}
    with pytest.raises(Exception, match="unresolved"):
        validate_binding(binding, "Save")
    del binding["assertions"][0]["modality"]
    validate_binding(binding, "Save")


@pytest.mark.parametrize("mutation", [None, "wire", "forbidden", "extra"])
def test_mirror_claims(mutation):
    wire = {"id": "x", "weight": 5}
    incoming = {**wire, "weight": 6} if mutation == "wire" else dict(wire)
    trajectory = [{"name": "sender_export_offer", "arguments": {}, "result": wire, "ok": True},
                  {"name": "Receiver_import_offer", "arguments": incoming, "result": incoming, "ok": True}]
    initial = {"Receiver": {"offers": {}}}
    final = {"Receiver": {"offers": {"x": dict(incoming)}}}
    if mutation == "extra":
        final["Receiver"]["offers"]["x"]["published"] = True
    claims = faithful_mirror_claims(trajectory, initial, final,
                                    forbidden_envs=["Receiver"] if mutation == "forbidden" else [])
    assert bool(claims) == (mutation is None)
    assert bool(_gg_unclaimed(_gg_claims(claims), {}, initial, final)) == (mutation is not None)


@pytest.mark.parametrize("mode", ["declared", "explicit", "external"])
def test_independent_receipt_slots(monkeypatch, mode):
    wire = {"id": "x"}
    event = {"name": "a_export_offer", "arguments": {}, "result": wire, "ok": True}
    reference = {"id": "reference", "provenance": "reference", "trajectory": [event], "judge_decision": True,
                 "request_satisfied": True, "check_results": {"offer": True}, "target_check_ids": ["offer"]}
    plan = [{"id": "export", "tool": event["name"], "arguments": {}}]
    tools = [{"function": {"name": "b_import_offer", "parameters": {"properties": {"id": {}}}}}]
    task = SimpleNamespace(spec=SimpleNamespace(checks=[SimpleNamespace(id="offer")]), candidate_index=0,
                           construction={"tool_calls": plan, "reference_reply": "Done"})
    if mode == "declared":
        task.construction["evidence"] = {"offer": {"binding": {"supported_variations": [
            {"id": f"route_{i}", "kind": "representation", "description": f"Store representation {i}",
             "sources": [{"kind": "tool", "tool": "b_import_offer"}]} for i in range(3)]}}}
    context = SimpleNamespace(turns=[], assistant_tools=tools)
    gen = SimpleNamespace(contrast_agent=SimpleNamespace(name="Contrast"), logger=SimpleNamespace(logger=Mock()))
    planned = []
    async def edits(*args, **kwargs):
        return {"near_misses": {"offer": {"tool_calls": [], "reply": ""}}, "rejected": {},
                "variations": [{"claim": str(i), "tool_calls": [], "reply": "", "covers": [f"offer/route_{i}"]} for i in range(3)]}
    async def execute(*args, case_id, edit, provenance, expected, **kwargs):
        planned.append(edit)
        return {"id": case_id, "provenance": provenance, "judge_decision": expected, "request_satisfied": expected,
                "check_results": {"offer": expected}, "target_check_ids": ["offer"],
                "trajectory": [{"call_id": 0, "name": "b_import_offer", "arguments": {"id": case_id}, "result": {"ok": True}}],
                "final_state": {"b": {"offers": {case_id: {"id": case_id}}}}}
    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *args: {})
    monkeypatch.setattr(contrast.evidence, "reference_trial", lambda *args: reference)
    monkeypatch.setattr(contrast, "plan_edits", edits)
    monkeypatch.setattr(contrast, "execute_contrast_case", execute)
    kwargs = {"dedicated_receipt_slot": True} if mode == "explicit" else {"external_witnesses": []} if mode == "external" else {}
    asyncio.run(contrast.build_contrast_cases(gen, context, task, **kwargs))
    assert len([edit for edit in planned if "claim" in edit]) == 4
    assert not task.construction.get("variation_rejections")


def test_declared_mirror_nomination():
    plan = [{"id": "s", "tool": "a_ship", "arguments": {}}]
    event = {"name": "a_ship", "arguments": {}, "result": {"id": "x"}, "ok": True}
    tools = [{"function": {"name": "b_accept", "parameters": {"properties": {"id": {}}}}}]
    edit = receipt_variation(plan, [event], tools, "Done", mirror_pairs=[("a_ship", "b_accept")])
    assert edit["tool_calls"][-1]["tool"] == "b_accept"

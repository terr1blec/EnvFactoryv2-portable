from src.gen.grade_gen.helpers import _gg_match_predicate, same_records
from src.gen.grade_gen.bindings import validate_binding
import pytest
import asyncio
from types import SimpleNamespace
from unittest.mock import Mock
from src.gen.grade_gen import contrast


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


def test_validate_binding_rejects_expected_row_violating_own_predicate():
    binding = {
        "allowed_variation": "Amount within 10..20.",
        "assertions": [{
            "id": "facts", "op": "rows_equal", "scope": "Env.orders",
            "fields": ["amount"], "expected": [{"amount": 5}],
            "predicates": {"amount": {"op": "numeric_range", "min": 10, "max": 20}},
            "sources": [{"kind": "request", "quote": "Save"}],
        }],
    }
    with pytest.raises(Exception, match="does not satisfy its own predicate"):
        validate_binding(binding, "Save")
    binding["assertions"][0]["expected"] = [{"amount": 15}]
    validate_binding(binding, "Save")


def test_propose_prompt_documents_predicates_without_auto_diff():
    from src.gen.query_gen.instructions import get_propose_agent_instructions
    from src.gen.query_gen.prompts import PROPOSE_AGENT_PROMPT

    ctx = SimpleNamespace(
        config=SimpleNamespace(enable_auto_diff_binding=False),
        propose_prompt=PROPOSE_AGENT_PROMPT,
        _propose_writing_style=None,
    )
    rendered = get_propose_agent_instructions(SimpleNamespace(context=ctx), None)
    for token in ('"predicates"', "numeric_range", "one_of", "contains_tokens", "non_empty"):
        assert token in rendered


@pytest.mark.parametrize("mode", ["declared", "external"])
def test_authored_variation_slots_are_not_expanded_by_receipts(monkeypatch, mode):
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
    kwargs = {"external_witnesses": []} if mode == "external" else {}
    asyncio.run(contrast.build_contrast_cases(gen, context, task, **kwargs))
    assert len([edit for edit in planned if "claim" in edit]) == 3
    assert not task.construction.get("variation_rejections")

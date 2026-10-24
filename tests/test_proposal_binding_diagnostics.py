"""Reject malformed evidence with feedback that identifies the actual schema defect."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.gen.query_gen.prompts import PROPOSE_AGENT_PROMPT
from src.gen.query_gen.query import Event, Phase, Scenario
from src.gen.query_gen.run import QueryGen, QueryGenContext
from src.gen.grade_gen.bindings import validate_binding_paths
from src.tools.tool_manager import ToolManager
from src.gen.task_contract import TaskCheck, TaskSpec, parse_proposal, validate_evidence
from src.utils.decorator import ModelOutputValidationError


REQUEST = "Finish Alice's request."
SPEC = TaskSpec("Finish Alice", "Complete the requested work", [
    {"lever": "implicit_reference", "realization": "Identify Alice"},
    {"lever": "derivation", "realization": "Determine the required outcome"},
], [TaskCheck("finish", "subgoal", REQUEST, "state", "Leave Alice pending")])
BINDING = {"assertions": [{
    "id": "completion", "op": "rows_equal", "scope": "Alice's request",
    "fields": ["subject", "done"], "expected": [{"subject": "Alice", "done": True}],
    "sources": [{"kind": "request", "quote": REQUEST}],
}], "allowed_variation": "Generated ids and unrelated fields may vary."}


def _packet():
    return {"task": {"request": REQUEST, "reference_reply": "Completed."},
            "tool_calls": [{"id": "finish_alice", "tool": "env_finish", "arguments": {"name": "Alice"}}],
            "evidence": {"finish": {"task_description": REQUEST, "binding": deepcopy(BINDING)}}}


def test_observed_flat_binding_is_rejected_with_actionable_feedback_and_not_repaired_silently():
    packet = _packet()
    entry = packet["evidence"]["finish"]
    entry["basis"] = "Public finish tool documents the requested state transition."
    entry.update(entry.pop("binding"))
    original = deepcopy(packet)
    with pytest.raises(ModelOutputValidationError) as error:
        parse_proposal(packet, design=SPEC, tool_names={"env_finish"}, max_steps=3, require_bindings=True)
    message = str(error.value)
    assert "evidence.finish has unsupported fields" in message
    assert "assertions" in message and "allowed_variation" in message
    assert "inside binding" in message
    assert "needs task_description" not in message
    assert packet == original

    entry["binding"] = {key: entry.pop(key) for key in ("assertions", "allowed_variation")}
    parsed = parse_proposal(packet, design=SPEC, tool_names={"env_finish"}, max_steps=3, require_bindings=True)
    assert parsed == packet


def test_observed_row_assertion_env_is_named_in_retry_feedback_without_coercion():
    packet = _packet()
    assertion = packet["evidence"]["finish"]["binding"]["assertions"][0]
    assertion["env"] = "Env"
    original = deepcopy(packet)
    with pytest.raises(ModelOutputValidationError) as error:
        parse_proposal(packet, design=SPEC, tool_names={"env_finish"}, max_steps=3, require_bindings=True)
    assert "rows_equal assertion has extra keys ['env'] and missing keys []" in str(error.value)
    assert packet == original

    # Missing fields are also named, so a retry can repair the shape rather than guess.
    scope = assertion.pop("scope")
    with pytest.raises(ModelOutputValidationError) as error:
        parse_proposal(packet, design=SPEC, tool_names={"env_finish"}, max_steps=3, require_bindings=True)
    assert "extra keys ['env'] and missing keys ['scope']" in str(error.value)
    assertion["scope"] = scope
    del assertion["env"]
    assert parse_proposal(packet, design=SPEC, tool_names={"env_finish"}, max_steps=3,
                          require_bindings=True) == packet


@pytest.mark.parametrize("entry,expected", [
    ([], "must be an object"),
    ({"binding": BINDING}, "needs task_description, basis, or both"),
    ({"task_description": REQUEST, "notes": "extra"}, "unsupported fields ['notes']"),
])
def test_other_evidence_defects_keep_distinct_diagnostics(entry, expected):
    with pytest.raises(ModelOutputValidationError) as error:
        validate_evidence({"finish": entry}, SPEC, REQUEST)
    assert expected in str(error.value)


def test_complete_output_example_shows_the_required_binding_at_the_right_depth():
    example = PROPOSE_AGENT_PROMPT.split("1. Complete proposal:\n", 1)[1]
    decoder = json.JSONDecoder()
    packet, _ = decoder.raw_decode(example)
    entry = packet["evidence"]["design_check_id"]
    assert set(entry) == {"task_description", "basis", "binding"}
    assert set(entry["binding"]) == {"assertions", "allowed_variation"}
    assert isinstance(entry["binding"]["assertions"][0], dict)


def test_propose_storage_contract_has_canonical_keys_and_raw_references_without_hidden_state():
    context = QueryGenContext(config=None, id="namespace-context", envs=["FutureDesk"], scenarios=[Scenario(
        narrative="Complete the current request.", start_time="2026-01-01T00:00:00",
        phases=[Phase(id="opening", envs=["ReceivablesCollectionDesk"],
                      event=Event(description="Begin")),
                Phase(id="later", envs=["FutureDesk"], event=Event(description="Continue"))],
        state={"ReceivablesCollectionDesk": {"private_id": "secret-record-123", "amount": 84933}},
    )])
    context.start_turn()
    generator = object.__new__(QueryGen)
    generator.tool_manager = ToolManager(check_determinism=False, builtin_config_path="")
    source = Path(__file__).resolve().parents[1] / "envs/tools/ReceivablesCollectionDesk.py"
    assert generator.tool_manager.register_server("ReceivablesCollectionDesk", str(source))
    generator.template = SimpleNamespace(build_system=lambda instructions, tools: instructions)
    try:
        generator._prepare_context(context)
        rendered = context.propose_prompt
        assert rendered.count("# Binding Storage Contract") == 1
        assert "## ReceivablesCollectionDesk" in rendered and "## FutureDesk" not in rendered
        assert "class Invoice(BaseModel)" in rendered and "lines: List[str]" in rendered
        assert "invoice_line_items: Dict[str, InvoiceLineItem]" in rendered
        assert "secret-record-123" not in rendered and "private_id" not in rendered and "84933" not in rendered
        assert "# Binding Storage Contract" not in context.backward_judge_prompt
    finally:
        generator.tool_manager.shutdown()


@pytest.mark.parametrize("where", ["initial_source", "preservation"])
def test_lowercase_tool_prefix_is_rejected_without_aliasing_and_names_exact_keys(where):
    assertion = deepcopy(BINDING["assertions"][0])
    source = {"kind": "initial", "env": "receivablescollectiondesk", "path": ["invoices"],
              "tool": "receivablescollectiondesk_list_invoices"}
    if where == "initial_source":
        assertion["sources"] = [source]
    else:
        assertion = {"id": "protected", "op": "unchanged", "scope": "Protected invoices",
                     "env": source["env"], "path": ["invoices"], "shape": "collection",
                     "where": {}, "ignore_fields": [], "sources": [{"kind": "request", "quote": REQUEST}]}
    evidence = {"finish": {"binding": {"assertions": [assertion], "allowed_variation": "None"}}}
    initial = {"ReceivablesCollectionDesk": {"invoices": {}}}
    with pytest.raises(ModelOutputValidationError) as error:
        validate_binding_paths(evidence, initial)
    assert "Available exact keys: ['ReceivablesCollectionDesk']" in str(error.value)
    assert "lowercase tool prefix" in str(error.value)
    assert (assertion["sources"][0] if where == "initial_source" else assertion)["env"] == source["env"]
    (assertion["sources"][0] if where == "initial_source" else assertion)["env"] = "ReceivablesCollectionDesk"
    validate_binding_paths(evidence, initial)

import json
from copy import deepcopy

import pytest

from src.gen.query_gen.propose import _proposal_payload, apply_proposal_patch
from src.utils.decorator import ModelOutputValidationError
from src.utils.hashing import sha256_json


BASE = {"task": {"request": "Do it", "reference_reply": "Done"},
        "tool_calls": [{"id": "first"}, {"id": "last"}], "evidence": {"x": {"old": 1}, "y": {"keep": 2}}}


def test_parse_patch_preserves_unaddressed_fields_and_base():
    original = deepcopy(BASE)
    patch = {"base_sha256": sha256_json(BASE), "set_evidence": {"x": {"new": 3}}}
    merged = _proposal_payload(f"<proposal_patch>{json.dumps(patch)}</proposal_patch>", BASE, freeze_plan=True)
    assert merged == {**BASE, "evidence": {"x": {"new": 3}, "y": {"keep": 2}}}
    merged["evidence"]["y"].clear()
    assert BASE == original
    assert _proposal_payload(f"<proposal>{json.dumps(BASE)}</proposal>", BASE) == BASE


@pytest.mark.parametrize("patch", [
    {"base_sha256": "stale"}, {"delete_evidence_checks": ["unknown"]}, {"delete_evidence_checks": "x"},
    {"unknown_op": {}}, {"set_evidence": {"x": []}}, {"set_task": {"calls": []}},
    {"patch_tool_calls": {"3": {}}}, {"patch_tool_calls": {"0": {}, "first": {}}},
    {"set_tool_calls": [], "patch_tool_calls": {}},
])
def test_invalid_patch_is_rejected(patch):
    with pytest.raises(ModelOutputValidationError):
        apply_proposal_patch(BASE, patch)


@pytest.mark.parametrize("key", ["set_task", "set_tool_calls", "patch_tool_calls"])
def test_frozen_plan_rejects_even_empty_edits(key):
    with pytest.raises(ModelOutputValidationError, match="frozen"):
        apply_proposal_patch(BASE, {key: {}}, freeze_plan=True)


def test_task_call_and_deletion_edits():
    result = apply_proposal_patch(BASE, {"patch_tool_calls": {"first": {"a": 1}, "1": {"b": 2}},
                                        "delete_evidence_checks": ["x"], "set_task": {"request": "Updated"}})
    assert result == {"tool_calls": [{"a": 1}, {"b": 2}], "evidence": {"y": {"keep": 2}},
                      "task": {"request": "Updated", "reference_reply": "Done"}}
    assert apply_proposal_patch(BASE, {"set_tool_calls": []})["tool_calls"] == []
    with pytest.raises(ModelOutputValidationError, match="full <proposal>"):
        _proposal_payload("<proposal_patch>{}</proposal_patch>")

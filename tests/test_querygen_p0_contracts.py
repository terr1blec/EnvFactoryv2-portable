from types import SimpleNamespace

import pytest

from src.gen.grade_gen.bindings import undisposed_choices
from src.gen.query_gen.propose import build_evidence_scaffold
from src.gen.query_gen.review import request_sentences
from src.gen.query_gen.value_grounding import value_grounding_feedback, value_source_catalog
from src.utils.decorator import ModelOutputValidationError


def evidence():
    return {"c": {"binding": {"assertions": [{
        "id": "a", "op": "rows_equal", "fields": ["status"],
        "expected": [{"status": "done"}],
        "sources": [{"kind": "initial", "env": "Env", "path": ["orders", "one"]}],
    }]}}}


def test_scoped_choices():
    final = {"Env": {"orders": {"one": {"status": "done"}, "two": {"status": "done"}},
                     "other": {"one": {"status": "done"}}}}
    calls = [{"role": "assistant", "tools": [{"arguments": {"status": "done"}}]}]
    choices = undisposed_choices(evidence(), {}, final, calls)
    assert {(c["field"], c["record"]) for c in choices} == {
        ("Env.orders.status", "two"), ("Env.other.status", "one")}


def test_expected_identity_and_alias_are_local():
    ev = evidence()
    assertion = ev["c"]["binding"]["assertions"][0]
    assertion["sources"][0]["path"] = ["orders"]
    assertion["expected"] = [{"id": "one", "status": "done"}]
    final = {"Env": {"orders": {"one": {"alias": "done"}, "two": {"alias": "done"}},
                     "other": {"one": {"alias": "done"}}}}
    calls = [{"role": "assistant", "tools": [{"arguments": {"alias": "done"}}]}]
    assert {(c["field"], c["record"]) for c in undisposed_choices(ev, {}, final, calls)} == {
        ("Env.orders.alias", "two"), ("Env.other.alias", "one")}


def test_sentence_contract():
    assert request_sentences("保存。停止！确认？提交；完成") == ["保存。", "停止！", "确认？", "提交；", "完成"]
    assert request_sentences("- Save it. Stop!\n1. Go") == ["Save it.", "Stop!", "Go"]


@pytest.mark.parametrize("citation", [0, "c:a:s0"])
def test_source_compatibility(citation):
    item = dict(check_id="c", assertion_id="a", row=0, field="status",
                classification="unique_derivation", sources=[citation], alternatives=[], reason="public")
    assert value_source_catalog(evidence())[0]["sources"][0]["handle"] == "c:a:s0"
    assert value_grounding_feedback([item], evidence()) == []
    item.update(classification="missing_rule")
    assert value_grounding_feedback([item], evidence())[0]["error_kind"] == "semantic_finding"
    for bad in (1, -1, "unknown", True):
        item["sources"] = [bad]
        with pytest.raises(ModelOutputValidationError) as exc:
            value_grounding_feedback([item], evidence())
        assert exc.value.error_kind == "protocol_error"
        assert exc.value.diagnostics["error_kind"] == "protocol_error"


def test_scaffold_has_no_answers():
    spec = SimpleNamespace(checks=[SimpleNamespace(id="one"), SimpleNamespace(id="two")])
    assert build_evidence_scaffold(spec) == {"one": {}, "two": {}}


def test_mixed_status(monkeypatch):
    import asyncio
    import importlib
    from unittest.mock import AsyncMock
    from src.gen.query_gen.execute import judge_candidate
    from src.gen.query_gen.query import Task, Attempt
    from src.utils.decorator import ModelOutputError
    review = importlib.import_module("src.gen.query_gen.review")
    execute = importlib.import_module("src.gen.query_gen.execute")
    monkeypatch.setattr(review, "review", AsyncMock(side_effect=ModelOutputError("exhausted")))
    monkeypatch.setattr(execute, "judge_forward", AsyncMock(return_value={"decision": False, "evidence": "defect"}))
    gen = SimpleNamespace(review_agent=SimpleNamespace(name="r"), forward_judge_agent=SimpleNamespace(name="f"))
    task = Task(query="Go", spec=SimpleNamespace(checks=[]), reference=Attempt(), construction={})
    result = asyncio.run(judge_candidate(gen, SimpleNamespace(turns=[]), task))
    assert result["content_status"] == "unknown"
    assert result["verification_status"] == "unverified"
    assert result["route"] == "infrastructure" and not result["accepted"]
    execute.judge_forward.assert_not_awaited()

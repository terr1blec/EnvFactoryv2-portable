import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen import GenContextManager
from src.gen.query_gen.query import Attempt, Task
from src.gen.query_gen.review import ReviewContext, get_review_agent_instructions, parse_review, review
from src.gen.query_gen.run import QueryGen
from src.gen.query_gen.value_grounding import value_grounding_feedback, value_source_catalog
from src.utils.decorator import ModelOutputError, ModelOutputValidationError
from src.utils.parser import parse_structured_output
from test_query_value_grounding import ground, packet


def two_assertions():
    _, evidence, _ = packet("Apply the public selection rule.", "amount", 545)
    first = evidence["outcome"]["binding"]["assertions"][0]
    first["sources"].append({"kind": "tool", "tool": "get_policy"})
    second = deepcopy(first)
    second.update(id="other", op="rows_include", sources=first["sources"][:1])
    evidence["outcome"]["binding"]["assertions"].append(second)
    return evidence


def test_catalog_restarts_numbering_and_preserves_original_definitions_without_mutation():
    evidence = two_assertions()
    evidence["other_check"] = deepcopy(evidence["outcome"])
    before = deepcopy(evidence)
    catalog = value_source_catalog(evidence)
    assert [(entry["check_id"], entry["assertion_id"], [s["index"] for s in entry["sources"]])
            for entry in catalog] == [
        ("outcome", "facts", [0, 1]), ("outcome", "other", [0]),
        ("other_check", "facts", [0, 1]), ("other_check", "other", [0]),
    ]
    assert catalog[0]["sources"][0]["source"] == before["outcome"]["binding"]["assertions"][0]["sources"][0]
    assert catalog[0]["sources"][1]["source"] == {"kind": "tool", "tool": "get_policy"}
    assert [entry["check_id"] for entry in value_source_catalog(evidence, ["outcome"])] == ["other_check"] * 2
    evidence["outcome"]["binding"]["assertions"][0]["expected"] = []
    evidence["outcome"]["binding"]["assertions"][1]["op"] = "unchanged"
    assert value_source_catalog(evidence, ["other_check"]) == []
    evidence["outcome"] = before["outcome"]
    assert evidence == before


def test_actual_review_prompt_lists_local_sources_and_original_quotes():
    query = "Apply the public selection rule."
    spec, evidence, _ = packet(query, "amount", 545)
    ctx = ReviewContext(id="test", query=query, spec=spec, evidence=evidence, executed_calls=[], history="", tools="")
    prompt = get_review_agent_instructions(SimpleNamespace(context=ctx), None)
    catalog = prompt.split("# Assertion-Local Source Catalog", 1)[1].split("# Frozen Value Cells", 1)[0]
    assert json.dumps(value_source_catalog(evidence), ensure_ascii=False) in catalog
    assert query in catalog
    assert "Never count across checks" in prompt
    assert "unverified citation" in prompt


@pytest.mark.parametrize("sources", [[-1], [2], [False], ["0"], [0, 2], [0, 0], None, "0", [{}]])
def test_bad_citations_name_cell_supplied_indexes_and_local_choices(sources):
    evidence = two_assertions()
    items = ground(evidence)
    items[0]["sources"] = sources
    before = deepcopy((items, evidence))
    with pytest.raises(ModelOutputValidationError) as caught:
        value_grounding_feedback(items, evidence)
    message = str(caught.value)
    assert "cell ('outcome', 'facts', 0, 'amount')" in message
    assert f"supplied sources={sources!r}" in message
    assert "allowed local indexes=[0, 1]" in message
    assert '"index": 1, "source": {"kind": "tool", "tool": "get_policy"}' in message
    assert "no candidate verdict or content finding established" in message
    assert (items, evidence) == before


def test_all_inspectable_errors_are_in_one_retry_without_partial_business_findings():
    evidence = two_assertions()
    items = ground(evidence)
    items[0]["sources"] = [0, 2]
    items[1].update(classification="multiple_supported", sources=[], alternatives=["outcome A", "outcome B"])
    with pytest.raises(ModelOutputValidationError) as caught:
        value_grounding_feedback(items, evidence)
    message = str(caught.value)
    assert "cell ('outcome', 'facts', 0, 'amount')" in message
    assert "cell ('outcome', 'other', 0, 'amount')" in message
    assert "invalid [2]" in message
    assert "multiple_supported needs public source citations" in message
    assert "authority claim is unverified" in message
    assert "allowed local indexes=[0]" in message
    assert "Do not guess, clamp, drop or fabricate indexes" in message


@pytest.mark.parametrize("alternatives", [["only one"], None, [False]])
def test_inspectable_alternative_errors_do_not_erase_other_cells_citation_diagnostics(alternatives):
    evidence = two_assertions()
    items = ground(evidence)
    items[0]["sources"] = [99]
    items[1].update(classification="multiple_supported", sources=[4], alternatives=alternatives)
    with pytest.raises(ModelOutputValidationError) as caught:
        value_grounding_feedback(items, evidence)
    message = str(caught.value)
    assert "cell ('outcome', 'facts', 0, 'amount')" in message
    assert "cell ('outcome', 'other', 0, 'amount')" in message
    assert "invalid [99]" in message and "invalid [4]" in message
    assert f"alternatives={alternatives!r}" in message
    assert "allowed local indexes=[0, 1]" in message and "allowed local indexes=[0]" in message
    assert "Allowed assertion-local sources with original definitions" in message


def test_unsupported_alternative_is_not_converted_to_content_defect_or_unique():
    query = "Use signature or receipt time; either is acceptable."
    spec, evidence, payload = packet(query, "time", "08:40")
    payload["value_grounding"] = ground(evidence, "multiple_supported", "Both choices have explicit user authority.",
                                          ["signature 08:40", "receipt 09:12"])
    assert not parse_review(payload, spec, query, evidence, require_value_grounding=True)["accepted"]
    payload["value_grounding"][0]["sources"] = []
    with pytest.raises(ModelOutputValidationError, match="authority claim is unverified"):
        parse_review(payload, spec, query, evidence, require_value_grounding=True)
    assert payload["value_grounding"][0]["classification"] == "multiple_supported"


def test_readonly_replay_distinguishes_valid_unique_content_finding_and_invalid_claim():
    def replay(data):
        results = []
        for index, review in enumerate(data["reviews"], 1):
            parsed = json.loads(review["output"].split("<review>", 1)[1].split("</review>", 1)[0])
            invalid = []
            for item in parsed["value_grounding"]:
                assertion = next(a for a in data["evidence"][item["check_id"]]["binding"]["assertions"]
                                 if a["id"] == item["assertion_id"])
                sources = item["sources"]
                if (any(type(i) is not int or not 0 <= i < len(assertion["sources"]) for i in sources)
                        or item["classification"] in {"unique_derivation", "multiple_supported", "reasoning_disagreement"}
                        and not sources):
                    invalid.append((item["check_id"], item["assertion_id"], item["row"], item["field"]))
            try:
                feedback = value_grounding_feedback(parsed["value_grounding"], data["evidence"])
            except ModelOutputValidationError as exc:
                error = str(exc)
                results.append({"attempt": index, "invalid_citation_cells": len(invalid),
                                "format_valid": False, "error": error,
                                "all_invalid_cells_diagnosed": all(repr(cell) in error for cell in invalid)})
            else:
                results.append({"attempt": index, "invalid_citation_cells": len(invalid),
                                "format_valid": True, "feedback": feedback})
        return results

    _, evidence, _ = packet("Either publicly documented time is acceptable.", "time", "08:40")
    unique = ground(evidence)
    supported = ground(evidence, "multiple_supported", "The request explicitly permits both times.",
                       ["08:40 signature", "09:12 receipt"])
    uncited = deepcopy(supported)
    uncited[0]["sources"] = []
    data = {"evidence": evidence, "reviews": [
        {"output": f"<review>{json.dumps({'value_grounding': items})}</review>"}
        for items in (unique, supported, uncited)
    ]}
    before = deepcopy(data)
    results = replay(data)
    assert results[0]["format_valid"] and results[0]["feedback"] == []
    assert results[1]["format_valid"] and results[1]["feedback"][0]["category"] == "multiple_supported"
    assert not results[2]["format_valid"] and results[2]["all_invalid_cells_diagnosed"]
    assert data == before


def review_runtime(payloads, retries):
    query = "Apply the certified protection for as long as public policy allows."
    spec, evidence, payload = packet(query, "days", 90)
    payload.update(query_writing={"decisions": [], "omissions": []}, value_grounding=ground(evidence))
    task = Task(query=query, spec=spec, reference=Attempt(), construction={"evidence": evidence, "tool_calls": []})
    context = SimpleNamespace(id="citation-retry", turns=[], current_turn=SimpleNamespace(init_state={}))
    gen = SimpleNamespace(
        config=SimpleNamespace(output_max_retries=retries, max_sdk_turns=3, max_evidence_item_chars=1000),
        context_manager=GenContextManager(), review_agent=SimpleNamespace(name="ReviewAgent"),
        _active_envs=lambda _context: [], tool_manager=SimpleNamespace(filter_tools=lambda *_args, **_kwargs: []),
        _run_agent=AsyncMock(side_effect=[SimpleNamespace(final_output=f"<review>{json.dumps(p)}</review>")
                                         for p in payloads(payload)]),
        log=AsyncMock(side_effect=lambda **kwargs: parse_structured_output(kwargs["output"].final_output)),
    )
    gen._run_stage = QueryGen._run_stage.__get__(gen)
    return gen, context, task


def test_existing_fresh_session_retry_receives_contextual_error_then_consumes_legal_correction():
    def outputs(payload):
        bad = deepcopy(payload)
        bad["value_grounding"][0]["sources"] = [4]
        return [bad, payload]

    gen, context, task = review_runtime(outputs, retries=1)
    try:
        result = asyncio.run(review(gen, context, task, sub_id="review"))
        assert result["accepted"]
        assert gen._run_agent.await_count == 2
        first, second = gen._run_agent.await_args_list
        assert first.kwargs["session"] is not second.kwargs["session"]
        retry_prompt = second.kwargs["input"]
        assert "('outcome', 'facts', 0, 'days')" in retry_prompt
        assert "supplied sources=[4]" in retry_prompt
        assert "allowed local indexes=[0]" in retry_prompt
        assert "Allowed assertion-local sources with original definitions" in retry_prompt
    finally:
        gen.context_manager.close_session(context.id)


def test_exhaustion_remains_unverified_not_a_business_label_or_accepted_task():
    def outputs(payload):
        payload["value_grounding"][0].update(classification="multiple_supported", sources=[],
                                               alternatives=["unproven A", "unproven B"])
        return [payload, deepcopy(payload)]

    gen, context, task = review_runtime(outputs, retries=1)
    try:
        with pytest.raises(ModelOutputError, match="authority claim is unverified"):
            asyncio.run(review(gen, context, task, sub_id="review"))
        assert gen._run_agent.await_count == 2
        assert task.reference.judge.check_results == {}
        assert "judges" not in task.construction
    finally:
        gen.context_manager.close_session(context.id)

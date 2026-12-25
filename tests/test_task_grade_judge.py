"""Strict verdict parsing and bounded completion repair without an SDK/provider."""

import asyncio
import copy
import json
from types import SimpleNamespace

import pytest

from src.grade.judge import RUBRICS, judge_task, parse_task_grade
from src.grade.report import _apply_history, _decision

_MISSING = object()


def verdict(key, status="passed", *, tier="medium"):
    row = {"id": key, "status": status,
           "reason": "The request target is recoverable from initial_state.orders[0].id.",
           "findings": []}
    if status == "failed":
        row["reason"] = "A wrong customer order still satisfies the acceptance predicate."
        row["findings"] = [{"code": "wrong_entity", "scope": "reward.py:evaluate/order_id",
                            "evidence": "Change orders[1].status instead of requested orders[0]; evaluate only checks any completed order."}]
    elif status == "unassessed":
        row["reason"] = "The packet omits the referenced acceptance helper."
    if key == "rl_challenge":
        row["tier"] = None if status == "unassessed" else "low" if status == "failed" else tier
    return row


def document(rows):
    return json.dumps({"rubrics": rows})


def completion(rows=None, *, content=None, prompt=7, tokens=11, finish="stop", refusal=None):
    if content is None and rows is not None:
        content = document(rows)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content, refusal=refusal), finish_reason=finish)],
        usage=SimpleNamespace(prompt_tokens=prompt, completion_tokens=tokens),
    )


class FakeCompletions:
    """Finite isolated transport; an unexpected additional call fails the test."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def create(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        if not self.responses:
            raise AssertionError("Unexpected completion retry")
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def transport(*responses):
    endpoint = FakeCompletions(responses)
    return SimpleNamespace(chat=SimpleNamespace(completions=endpoint)), endpoint


def run(client, packet=None, **options):
    return asyncio.run(judge_task(client, packet or {"request": "Complete order 42"}, model="test-model", **options))


@pytest.mark.parametrize("value", [
    "not JSON", "[]", "null", '{} {}', '{"rubrics": {}}',
    'Here is the result: {"rubrics": []}',
    '{"rubrics": [], "rubrics": []}',
    '{"rubrics": [{"id": "solvability", "id": "grader_precision"}]}',
])
def test_malformed_envelopes_never_produce_verdicts(value):
    result = parse_task_grade(value)
    assert result["rubrics"] == []
    assert set(result["errors"]) == set(RUBRICS)


def test_whole_json_fence_is_allowed_but_embedded_or_multiple_objects_are_not():
    rows = [verdict(key) for key in RUBRICS]
    parsed = parse_task_grade("```json\n" + document(rows) + "\n```")
    assert parsed == {"rubrics": rows, "errors": {}}
    assert not parse_task_grade(document(rows) + document(rows))["rubrics"]


def test_duplicate_id_invalidates_both_rows_and_retains_other_evidence():
    failure = verdict("grader_precision", "failed")
    result = parse_task_grade({"rubrics": [verdict("solvability"), failure,
                                           verdict("solvability", "failed"), verdict("solvability")]})
    assert result["rubrics"] == [failure]
    assert "Duplicate" in result["errors"]["solvability"]
    assert set(result["errors"]) == set(RUBRICS) - {"grader_precision"}


def test_unknown_unrequested_and_non_object_rows_are_rejected():
    good = verdict("solvability")
    for bad in ({"id": "environment_quality"}, verdict("grader_recall"), 3, {"id": None}):
        result = parse_task_grade({"rubrics": [good, bad]}, requested=["solvability"])
        assert result["rubrics"] == [good]
        assert "__format__" in result["errors"]


@pytest.mark.parametrize("change", [
    {"status": "PASS"}, {"status": None}, {"reason": "  "}, {"reason": 4},
    {"findings": None}, {"status": "failed", "findings": []},
    {"findings": [{"code": "defect", "scope": "reward.py", "evidence": "bad"}]},
    {"status": "failed", "findings": [{"code": "defect", "scope": "reward.py", "evidence": " "}]},
    {"status": "failed", "findings": [{"code": "defect", "evidence": "counterexample"}]},
    {"status": "failed", "findings": ["unsupported claim"]},
])
def test_invalid_verdict_fields_are_errors_not_passes(change):
    row = verdict("solvability")
    row.update(change)
    result = parse_task_grade({"rubrics": [row]}, requested=["solvability"])
    assert result["rubrics"] == []
    assert set(result["errors"]) == {"solvability"}


@pytest.mark.parametrize("status,tier,valid", [
    ("passed", "high", True), ("passed", "medium", True), ("passed", "low", False),
    ("passed", None, False), ("failed", "low", True), ("failed", "high", False),
    ("failed", "medium", False), ("unassessed", None, True), ("unassessed", "low", False),
])
def test_challenge_status_and_tier_are_consistent(status, tier, valid):
    row = verdict("rl_challenge", status)
    row["tier"] = tier
    parsed = parse_task_grade({"rubrics": [row]}, requested=["rl_challenge"])
    assert bool(parsed["rubrics"]) is valid
    assert bool(parsed["errors"]) is not valid


def test_challenge_requires_explicit_null_tier_when_unassessed():
    row = verdict("rl_challenge", "unassessed")
    del row["tier"]
    assert not parse_task_grade({"rubrics": [row]}, requested=["rl_challenge"])["rubrics"]


def test_partial_format_retry_preserves_failed_evidence_and_original_packet():
    failure = verdict("grader_precision", "failed")
    good = [verdict("solvability"), failure]
    malformed = verdict("grader_recall")
    malformed["reason"] = ""
    remaining = [verdict(key) for key in RUBRICS if key not in {row["id"] for row in good}]
    client, endpoint = transport(completion(good + [malformed], prompt=13, tokens=17),
                                 completion(remaining, prompt=19, tokens=23),
                                 completion([failure], prompt=29, tokens=31))
    packet = {"request": "Resolve customer by join, then complete only their order",
              "reward_code": "return any(order['status'] == 'done' for order in orders)",
              "state_changes": [{"path": "orders[1].status", "before": "pending", "after": "done"}]}
    result = run(client, packet)
    assert result["errors"] == {}
    assert result["rubrics"] == [next(row for row in good + remaining if row["id"] == key) for key in RUBRICS]
    assert result["usage"] == {"prompt_tokens": 61, "completion_tokens": 71}
    assert result["raw_responses"] == [document(good + [malformed]), document(remaining)]
    assert result["confirmation"]["rubrics"] == [failure]
    assert result["confirmation"]["errors"] == {}


def test_duplicate_on_retry_does_not_erase_first_response_evidence():
    failure = verdict("grader_precision", "failed")
    client, endpoint = transport(completion([failure]),
                                 completion([verdict("solvability"), verdict("solvability", "failed")]))
    result = run(client)
    assert len(endpoint.calls) == 2
    assert next(row for row in result["rubrics"] if row["id"] == "grader_precision") == failure
    assert next(row for row in result["rubrics"] if row["id"] == "solvability")["status"] == "unassessed"
    assert set(result["errors"]) == set(RUBRICS) - {"grader_precision"}
    assert result["rubrics"][-1]["tier"] is None


def test_repair_may_echo_accepted_rows_but_not_contradict_them():
    rows = [verdict(key) for key in RUBRICS]
    client, endpoint = transport(completion(rows[:1]), completion(rows))
    result = run(client)
    assert result["errors"] == {}
    assert len(endpoint.calls) == 2
    client, _ = transport(completion(rows[:1]), completion([verdict('solvability','failed'), *rows[1:]]))
    assert '__format__' in run(client)['errors']


def test_failed_retry_keeps_accepted_findings_usage_raw_and_unresolved_errors():
    failure = verdict("grader_precision", "failed")
    client, endpoint = transport(completion([failure], prompt=31, tokens=37), RuntimeError("transport disconnected"))
    result = run(client)
    assert len(endpoint.calls) == 2
    assert next(row for row in result["rubrics"] if row["id"] == "grader_precision") == failure
    assert len(result["rubrics"]) == 5
    assert all(row["status"] == "unassessed" for row in result["rubrics"] if row["id"] != "grader_precision")
    assert set(result["errors"]) == set(RUBRICS) - {"grader_precision"}
    assert all("transport disconnected" in error for error in result["errors"].values())
    assert result["usage"] == {"prompt_tokens": 31, "completion_tokens": 37}
    assert result["raw_responses"] == [document([failure])]


def test_first_transport_error_propagates_without_retry():
    client, endpoint = transport(ConnectionError("offline"))
    with pytest.raises(ConnectionError, match="offline"):
        run(client)
    assert len(endpoint.calls) == 1


@pytest.mark.parametrize("finish,refusal", [("length", None), ("content_filter", None), ("stop", "Cannot assess")])
def test_provider_incomplete_is_not_silently_successful_even_with_valid_rows(finish, refusal):
    client, endpoint = transport(completion([verdict(key) for key in RUBRICS], finish=finish, refusal=refusal))
    result = run(client)
    assert "__provider_1__" in result["errors"]
    assert len(endpoint.calls) == 1
    assert result["usage"] == {"prompt_tokens": 7, "completion_tokens": 11}


def test_high_effort_length_completion_gets_one_concise_retry():
    rows = [verdict(key) for key in RUBRICS]
    group1 = [row for row in rows if row["id"] in {"solvability", "task_authenticity", "rl_challenge"}]
    group2 = [row for row in rows if row["id"] in {"grader_precision", "grader_recall"}]
    client, endpoint = transport(
        completion(content="partial", prompt=7, tokens=131072, finish="length"),
        completion(group1, prompt=11, tokens=20),
        completion(group2, prompt=13, tokens=17),
    )
    result = run(client, reasoning_effort="high")
    assert result["errors"] == {}
    assert result["rubrics"] == rows
    assert len(endpoint.calls) == 3
    assert "concise reasoning" in endpoint.calls[1]["messages"][0]["content"]
    assert "concise reasoning" in endpoint.calls[2]["messages"][0]["content"]
    assert '"solvability"' in endpoint.calls[1]["messages"][1]["content"]
    assert '"grader_precision"' in endpoint.calls[2]["messages"][1]["content"]
    assert result["raw_responses"] == ["partial", document(group1), document(group2)]
    assert result["usage"] == {"prompt_tokens": 31, "completion_tokens": 131109}


@pytest.mark.parametrize("retry", [completion(content="", finish="length"), ConnectionError("offline")])
def test_high_effort_length_retry_is_bounded_and_never_uses_interrupted_rows(retry):
    client, endpoint = transport(completion([verdict(k) for k in RUBRICS], finish="length"), retry)
    result = run(client, reasoning_effort="high", transport_retries=5)
    assert len(endpoint.calls) == 2
    assert set(result["errors"]) == {"__provider_1__", "__provider_2__"}
    assert all(row["status"] == "unassessed" for row in result["rubrics"])


def test_high_effort_does_not_retry_a_refusal_even_if_length_limited():
    client, endpoint = transport(completion(content="", finish="length", refusal="Cannot assess"))
    result = run(client, reasoning_effort="high")
    assert len(endpoint.calls) == 1 and "refusal" in result["errors"]["__provider_1__"]


def test_empty_completion_is_recorded_and_only_one_format_repair_is_allowed():
    client, endpoint = transport(completion(content="", prompt=3, tokens=0), completion(content="not JSON", prompt=5, tokens=2))
    result = run(client)
    assert len(endpoint.calls) == 2
    assert result["raw_responses"] == ["", "not JSON"]
    assert result["usage"] == {"prompt_tokens": 8, "completion_tokens": 2}
    assert "__provider_1__" in result["errors"]
    assert all(row["status"] == "unassessed" for row in result["rubrics"])
    assert result["rubrics"][-1]["tier"] is None


def test_unassessed_is_valid_format_and_is_not_retried_or_promoted():
    rows = [verdict(key, "unassessed") for key in RUBRICS]
    client, endpoint = transport(completion(rows))
    result = run(client, reasoning_effort="high")
    assert result["rubrics"] == rows
    assert result["errors"] == {}
    assert len(endpoint.calls) == 1


@pytest.mark.parametrize("finish,refusal", [("length", None), ("content_filter", None), ("stop", "Cannot assess")])
def test_interrupted_output_is_not_retried_as_a_format_error(finish, refusal):
    client, endpoint = transport(completion(content="", prompt=23, tokens=31, finish=finish, refusal=refusal),
                                 completion([verdict(key) for key in RUBRICS], prompt=41, tokens=43))
    result = run(client)
    assert all(row["status"] == "unassessed" for row in result["rubrics"])
    assert len(endpoint.calls) == 1
    assert result["usage"] == {"prompt_tokens": 23, "completion_tokens": 31}


def test_different_fixture_pin_claim_is_dismissed_and_task_is_retained():
    from src.grade.report import _decision

    alleged = verdict("grader_recall", "failed")
    alleged["findings"][0]["evidence"] = "If the initial shipment ID differed, the fixed ID predicate would reject it."
    rows = [alleged if key == "grader_recall" else verdict(key) for key in RUBRICS]
    dismissed = verdict("grader_recall")
    dismissed["reason"] = "There is only one requested shipment in the fixed initial state; no legal counterexample was supplied."
    client, endpoint = transport(completion(rows), completion([dismissed]))
    result = run(client, {"request": "Confirm this shipment", "initial_state": {"shipment_id": "SH-1"},
                          "validation_evidence": {"initial_state": {"shipment_id": "SH-1"}, "environment_sources": {}}})
    decision = _decision(result["rubrics"], result["errors"], 1, result["confirmation"])
    assert decision["verdict"] == "retain"
    assert len(endpoint.calls) == 2


def test_confirmation_failure_keeps_task_for_review_not_quality_exclusion():
    from src.grade.report import _decision

    failure = verdict("grader_precision", "failed")
    rows = [failure if key == "grader_precision" else verdict(key) for key in RUBRICS]
    client, endpoint = transport(completion(rows), ConnectionError("confirmation unavailable"))
    result = run(client)
    decision = _decision(result["rubrics"], result["errors"], 2, result["confirmation"])
    assert decision["verdict"] == "retain_for_review"
    assert decision["failed_rubrics"] == []


def test_confirmed_material_wrong_entity_acceptance_is_excluded():
    from src.grade.report import _decision

    failure = verdict("grader_precision", "failed")
    rows = [failure if key == "grader_precision" else verdict(key) for key in RUBRICS]
    client, endpoint = transport(completion(rows), completion([failure]))
    result = run(client)
    decision = _decision(result["rubrics"], result["errors"], 2, result["confirmation"])
    assert decision["verdict"] == "exclude_low_quality"
    assert decision["failed_rubrics"] == ["grader_precision"]


def test_semantic_profile_parsed_when_valid_and_ignored_when_malformed():
    rows = [verdict(key) for key in RUBRICS]
    valid_profile = {
        "task_family": "reconciliation_settlement",
        "reasoning_pattern": "state_diff_reconciliation",
        "interaction_style": "goal_brief",
        "decision_summary": "Match unbilled October ledger entries against approved client retainers.",
    }
    parsed = parse_task_grade({"rubrics": rows, "semantic_profile": valid_profile})
    assert parsed["semantic_profile"] == valid_profile
    assert parsed["errors"] == {}

    malformed = parse_task_grade({"rubrics": rows, "semantic_profile": {"task_family": "unknown_family"}})
    assert "semantic_profile" not in malformed
    assert malformed["rubrics"] == rows
    assert malformed["errors"] == {}


def test_unassessed_rubrics_escalate_to_full_validation_evidence_when_available():
    initial_rows = [
        verdict("grader_recall", "unassessed") if key == "grader_recall" else verdict(key)
        for key in RUBRICS
    ]
    resolved_recall = verdict("grader_recall", "passed")
    client, endpoint = transport(completion(initial_rows), completion([resolved_recall]))
    packet = {
        "request": "Complete order 42",
        "initial_state": {"orders": {"items": [], "omitted_count": 15, "summary_kind": "list_sample_not_exhaustive"}},
        "validation_evidence": {
            "initial_state": {"orders": [{"id": "42", "status": "open"}]},
            "environment_sources": {"Orders": "class Orders: pass"},
            "reference_trajectory": [],
        },
    }
    result = run(client, packet)
    assert len(endpoint.calls) == 2
    assert next(row for row in result["rubrics"] if row["id"] == "grader_recall")["status"] == "passed"



@pytest.mark.parametrize("finish,refusal", [("length", None), ("content_filter", None), ("stop", "Cannot assess")])
def test_provider_incomplete_or_interrupted_output_is_not_retried_or_accepted(finish, refusal):
    client, endpoint = transport(completion([verdict(key) for key in RUBRICS], finish=finish, refusal=refusal))
    result = run(client)
    assert "__provider_1__" in result["errors"] and len(endpoint.calls) == 1
    assert all(row["status"] == "unassessed" for row in result["rubrics"])
    record = {**result, "lifecycle_id": "life", "phase": "phase_0", "prior_phases": [],
              "self_decision": _decision(result["rubrics"], result["errors"], 2)}
    _apply_history([record])
    assert record["decision"]["sft_reference_safe"] is False

    client2, endpoint2 = transport(completion(content="", prompt=23, tokens=31, finish=finish, refusal=refusal),
                                   completion([verdict(key) for key in RUBRICS], prompt=41, tokens=43))
    result2 = run(client2)
    assert all(row["status"] == "unassessed" for row in result2["rubrics"]) and len(endpoint2.calls) == 1



def test_semantic_profile_and_evidence_escalation_with_format_repair():
    rows = [verdict(key) for key in RUBRICS]
    valid_profile = {
        "task_family": "reconciliation_settlement", "reasoning_pattern": "state_diff_reconciliation",
        "interaction_style": "goal_brief", "decision_summary": "Match unbilled October ledger entries.",
    }
    assert parse_task_grade({"rubrics": rows, "semantic_profile": valid_profile})["semantic_profile"] == valid_profile
    assert "semantic_profile" not in parse_task_grade({"rubrics": rows, "semantic_profile": {"task_family": "bad"}})

    cand_precision = verdict("grader_precision", "failed")
    initial_rows = [cand_precision if k == "grader_precision" else
                    verdict("grader_recall", "unassessed") if k == "grader_recall" else verdict(k) for k in RUBRICS]
    bad_passed_recall = {"id": "grader_recall", "status": "passed", "reason": "Only one target record.",
                         "findings": [{"code": "note", "scope": "reward.py", "evidence": "No over-pinning."}]}
    client, endpoint = transport(
        completion(initial_rows),
        completion([bad_passed_recall]),
        completion([verdict("grader_recall", "passed")]),
        completion([verdict("grader_precision", "passed")]),
    )
    result = run(client, {"request": "Complete order 42", "validation_evidence": {
        "initial_state": {"orders": [{"id": "42"}]}, "environment_sources": {"Orders": "class Orders: pass"},
        "reference_trajectory": [],
    }})
    assert len(endpoint.calls) == 4 and result["errors"] == {}
    assert next(r for r in result["rubrics"] if r["id"] == "grader_recall")["status"] == "passed"
    assert _decision(result["rubrics"], result["errors"], 2, result["confirmation"])["verdict"] == "retain"



@pytest.mark.parametrize("key", ["solvability", "rl_challenge"])
def test_unassessed_findings_are_format_errors_not_usable_evidence(key):
    row = verdict(key, "unassessed")
    row["findings"] = [{"code": "unsupported", "scope": "request", "evidence": "Missing artifact"}]
    parsed = parse_task_grade({"rubrics": [row]}, requested=[key])
    assert parsed["rubrics"] == []
    assert "empty findings" in parsed["errors"][key]


def test_secondary_partial_format_repair_retains_valid_rows_and_confirms_defects():
    candidates = [verdict("solvability", "failed"), verdict("grader_precision", "failed")]
    initial = [verdict(key, "unassessed") if key in {"solvability", "grader_precision"} else verdict(key)
               for key in RUBRICS]
    malformed = {**verdict("solvability"), "reason": ""}
    client, endpoint = transport(
        completion(initial), completion([candidates[1], malformed]), completion([candidates[0]]),
        completion([verdict("solvability"), candidates[1]]),
    )
    result = run(client, {"validation_evidence": {
        "initial_state": {}, "environment_sources": {}, "reference_trajectory": [],
    }})
    assert len(endpoint.calls) == 4
    repair = json.loads(endpoint.calls[2]["messages"][-1]["content"])
    assert repair["requested"] == ["solvability"]
    assert repair["accepted_rubrics"] == [candidates[1]]
    assert result["errors"] == {}
    decision = _decision(result["rubrics"], result["errors"], 2, result["confirmation"])
    assert decision["failed_rubrics"] == ["grader_precision"]


def test_followup_rubric_pass_strips_exact_echoes_and_rejects_contradictions():
    candidates = [verdict("solvability", "failed"), verdict("grader_precision", "failed")]
    initial = [verdict(key, "unassessed") if key in {"solvability", "grader_precision"} else verdict(key)
               for key in RUBRICS]
    malformed = {**verdict("solvability"), "reason": ""}
    echoed_precision = {**candidates[1], "reason": candidates[1]["reason"] + "  "}
    client, endpoint = transport(
        completion(initial),
        completion([candidates[1], malformed]),
        completion([echoed_precision, candidates[0]]),
        completion([verdict("solvability"), candidates[1]]),
    )
    result = run(client, {"validation_evidence": {
        "initial_state": {}, "environment_sources": {}, "reference_trajectory": [],
    }})
    assert len(endpoint.calls) == 4 and result["errors"] == {}

    # Contradicting an already-accepted row on followup repair must still fail format admission.
    contradict = verdict("grader_precision", "passed")
    client2, _ = transport(
        completion(initial),
        completion([candidates[1], malformed]),
        completion([contradict, candidates[0]]),
        completion([verdict("solvability"), candidates[1]]),
    )
    result2 = run(client2, {"validation_evidence": {
        "initial_state": {}, "environment_sources": {}, "reference_trajectory": [],
    }})
    assert "__evidence_format__" in result2["errors"]


def test_followup_length_retry_and_partial_expansion_retention():
    from src.grade.judge import CONFIRM_PROMPT, PROMPT
    from src.grade.scanner import _HOST_HELPER_SUMMARY

    assert "_gg_drift = {}" in PROMPT and "_gg_drift = {}" in CONFIRM_PROMPT
    assert "_gg_drift = {}" in _HOST_HELPER_SUMMARY

    initial = [verdict(key, "unassessed") if key in {"solvability", "grader_precision"} else verdict(key)
               for key in RUBRICS]
    client, endpoint = transport(
        completion(initial),
        completion(content="", tokens=131072, finish="length"),
        completion([verdict("solvability", "passed")], prompt=10, tokens=25),
        completion(content="", tokens=131072, finish="length"),
    )
    result = run(
        client,
        {"validation_evidence": {"initial_state": {}, "environment_sources": {}, "reference_trajectory": []}},
        reasoning_effort="high",
    )
    assert len(endpoint.calls) == 4
    assert "__evidence_provider__" in result["errors"]
    by_id = {row["id"]: row for row in result["rubrics"]}
    # Accepted split row is retained even when the second split row hits length.
    assert by_id["solvability"]["status"] == "passed"
    assert by_id["grader_precision"]["status"] == "unassessed"

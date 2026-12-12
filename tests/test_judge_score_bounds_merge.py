"""Only bounded real scalar scores can supply the Judge-SFT agreement fallback."""
import pytest

from src.data.process_judge_sft import GRADE_FULL_CREDIT_EPSILON, judge_attempt_status


def attempt(score, decision, **extra):
    return {"grade_score": score, "judge": {
        "decision": decision, "evidence": "Observed final state and request outcome.",
        "termination_reason": "assistant_final",
        "trajectory": [{"role": "assistant", "content": "Final verdict."}]}, **extra}


@pytest.mark.parametrize("score", [float("nan"), float("inf"), float("-inf"), -0.1, 1.1,
                                    False, True, None, "0.0", 10 ** 1000])
@pytest.mark.parametrize("decision", [False, True])
def test_malformed_scalar_does_not_verify_judge_agreement(score, decision):
    result = judge_attempt_status(attempt(score, decision))
    assert result["complete"] is True
    assert result["grade_agreement"] is None
    assert result["verified"] is False
    assert "missing_grade" in result["rejection_reasons"]


@pytest.mark.parametrize("score,decision", [(0, False), (0.0, True), (1, True), (1.0, False),
                                           (0.5, False), (0.5, True), (1.0 - 1e-7, True)])
def test_valid_scalar_fallback_keeps_existing_full_credit_threshold(score, decision):
    result = judge_attempt_status(attempt(score, decision))
    expected = decision == (score >= 1.0 - GRADE_FULL_CREDIT_EPSILON)
    assert result["grade_agreement"] is expected
    assert result["verified"] is expected


@pytest.mark.parametrize("grade_success", [False, True])
@pytest.mark.parametrize("decision", [False, True])
@pytest.mark.parametrize("score", [float("nan"), False])
def test_explicit_boolean_grade_success_remains_authoritative(score, decision, grade_success):
    result = judge_attempt_status(attempt(score, decision, grade_success=grade_success))
    assert result["grade_agreement"] is (decision == grade_success)
    assert result["verified"] is (decision == grade_success)

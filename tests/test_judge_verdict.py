"""The ordinary Judge verdict must agree with its complete per-check map."""

import pytest

from src.gen.query_gen.execute import _parse_judge_verdict
from src.gen.task_contract import TaskCheck, TaskSpec, validate_check_results
from src.utils.decorator import ModelOutputValidationError


def _spec():
    return TaskSpec(
        goal="Finish Alice and preserve Bob", rationale="Separate requested outcomes", levers=[],
        checks=[
            TaskCheck("finish", "subgoal", "Alice is done", "state", "Leave Alice pending"),
            TaskCheck("preserve", "constraint", "Bob stays open", "preservation", "Close Bob"),
        ],
        required_evidence=[],
    )


def test_ordinary_judge_rejects_global_decision_that_contradicts_check_map():
    payload = {
        "decision": "true", "evidence": "The disputed check passes.",
        "check_results": {"finish": True, "preserve": False},
    }
    decision, _ = _parse_judge_verdict(payload)
    with pytest.raises(ModelOutputValidationError, match="conjunction"):
        validate_check_results(payload["check_results"], _spec(), decision)


def test_ordinary_judge_requires_boolean_summary():
    with pytest.raises(AssertionError, match="decision"):
        _parse_judge_verdict({"evidence": "Recorded facts.", "check_results": {"finish": True, "preserve": False}})

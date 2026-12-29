"""Review regressions for fail-closed task qualification boundaries."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.gen.grade_gen import GradeGenConfig
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.gen.grade_gen.helpers import _gg_same, _gg_touched
from src.gen.query_gen import run


@pytest.mark.parametrize("mode", ["off", "risk_based"])
def test_querygen_rejects_audit_skipping_before_loading_environments(monkeypatch, mode):
    # Even an off/risk-based grader with full Contrast coverage cannot produce
    # the admitted final-source Audit evidence that qualified_receipt requires.
    # Do not spend public executions or import environment code before finding it.
    manager = Mock(side_effect=AssertionError("must not load environments"))
    initialize = Mock(side_effect=AssertionError("must not initialize generators"))
    monkeypatch.setattr(run, "ToolManager", manager)
    monkeypatch.setattr(run.Gen, "__init__", initialize)
    config = SimpleNamespace(environment_config_path="unused-registry.json")
    grader = GradeGenConfig(audit_mode=mode)
    with pytest.raises(ValueError, match="QueryGen requires.*audit_mode='always'"):
        run.QueryGen(config, grader)
    manager.assert_not_called()
    initialize.assert_not_called()
    assert grader.audit_mode == mode  # Reject explicitly; never quietly override.


def test_querygen_always_audit_reaches_environment_loading(monkeypatch):
    class ReachedEnvironmentLoading(Exception):
        pass

    manager = Mock(side_effect=ReachedEnvironmentLoading)
    monkeypatch.setattr(run, "ToolManager", manager)
    config = SimpleNamespace(environment_config_path="unused-registry.json")
    with pytest.raises(ReachedEnvironmentLoading):
        run.QueryGen(config, GradeGenConfig(audit_mode="always"))
    manager.assert_called_once()


@pytest.mark.parametrize("left,right", [
    ("2026-11-20T13:00:00.0000001Z", "2026-11-20T13:00:00.0000009Z"),
    ("2026-11-20T13:00:00,0000001Z", "2026-11-20T13:00:00,0000009Z"),
    ("2026-11-20T13:00:00.0000001Z", "2026-11-20T13:00:00Z"),
    ("2026-11-20T13:00:00+00:00:00.0000001", "2026-11-20T13:00:00Z"),
])
def test_aware_comparison_does_not_truncate_unrepresentable_precision(left, right):
    assert _gg_same(left, right) is False
    assert _gg_same({"at": [left]}, {"at": [right]}) is False
    assert _gg_same(left, left) is True


def test_aware_comparison_retains_supported_microsecond_equivalence():
    assert _gg_same("2026-11-20T13:00:00.000001Z", "2026-11-20T08:00:00.000001-05:00")


def test_submicrosecond_update_is_not_hidden_from_collateral():
    left = "2026-11-20T13:00:00.0000001Z"
    right = "2026-11-20T13:00:00.0000009Z"
    initial = {"Env": {"docs": {"d": {"text": left}}}}
    final = {"Env": {"docs": {"d": {"text": right}}}}
    assert _gg_touched(initial, final) == {"Env": {"docs": {"d": ["text"]}}}
    assertion = {"id": "done", "op": "rows_equal", "scope": "completion",
                 "fields": ["done"], "expected": [{"done": True}],
                 "sources": [{"kind": "request", "quote": "Finish."}]}
    spec = GradeSpec(subgoals=[CheckSpec("finish", "Finish.", {
        "assertions": [assertion], "allowed_variation": "Keep other documents unchanged."})])
    source = bind_grade_spec(spec, 'def observe(c, a, t, i, f):\n    return [{"done": True}]\n', drift={})
    report = compile_grade_fcn(source).evaluate([], initial, final)
    assert not report.error
    assert report.collateral["passed"] is False
    assert not report.success


@pytest.mark.parametrize("encoded", [False, True])
def test_sft_error_code_envelopes_match_canonical_exporter(encoded):
    import json
    from scripts.sft import build_teacher_sft as sft
    from src.data.process_data import _failed_tool_result

    response = {"error_code": "denied", "message": "Action not permitted"}
    if encoded:
        response = json.dumps(response)
    assert _failed_tool_result(response) is True
    assert sft.is_error_tool_response(response) is True
    # A business record in a failed state is still a successful lookup.
    business = {"id": "job-1", "status": "failed", "ok": False, "error_code": None}
    assert sft.is_error_tool_response(business) is False


@pytest.mark.parametrize("policy", ["drop", "mask"])
def test_sft_cleaner_enforces_error_code_drop_or_mask(tmp_path, policy):
    import json
    from test_clean_shared_sft import row, run as clean_run

    value = row()
    value["messages"][4]["content"] = json.dumps({"error_code": "denied", "message": "Action not permitted"})
    value["messages"][-1]["content"] = "<think>Report the failure</think> Action was refused."
    kept, stats = clean_run(tmp_path, [value], "--error-policy", policy)
    assert stats["error_calls_before"] == 1
    if policy == "drop":
        assert kept == []
        assert stats["dropped"] == {"tool_errors": 1}
    else:
        assert len(kept) == 1
        assert kept[0]["messages"][3]["loss"] is False
        assert kept[0]["messages"][2]["loss"] is False
        assert stats["after"]["supervised_error_calls"] == 0

"""CPU contracts for benchmark dispatch and comparable evaluation scores."""

import asyncio
from enum import Enum
from types import ModuleType, SimpleNamespace
import sys

import pytest

from src.eval import backend


class Status(Enum):
    COMPLETED = "completed"
    TRUNCATED = "truncated"
    FAILED = "failed"
    ABORTED = "aborted"


def sample(*, status=Status.COMPLETED, metadata=None):
    return SimpleNamespace(index=0, status=status, metadata=metadata or {})


@pytest.fixture
def custom_backend(monkeypatch):
    module = ModuleType("test_custom_benchmark")
    module.build_eval_rows = lambda args: [
        ([{"role": "user", "content": "Change the record"}], {}, {"domain": "sales"})
    ]
    module.create_eval_manager = lambda args, metadata: (args, metadata)
    module.grade_sample = lambda args, sample, **kwargs: {
        "score": 1.0, "success": 1.0, "graded": 1.0, "partial_credit": 0.8,
    }
    monkeypatch.setitem(sys.modules, module.__name__, module)
    return module


def settings(module, **kwargs):
    return SimpleNamespace(eval_dataset="custom_benchmark", eval_backend=module.__name__, **kwargs)


def test_custom_module_requires_no_registry_modification(custom_backend):
    assert backend.get_eval_backend("custom_benchmark", custom_backend.__name__) is custom_backend
    args = settings(custom_backend)
    name, rows = backend.build_eval_rows(args)
    assert name == "custom_benchmark"
    assert rows[0][2]["eval_name"] == name
    assert rows[0][2]["eval_backend"] == custom_backend.__name__
    assert rows[0][2]["domain"] == "sales"


def test_built_rows_capture_dispatch_without_mutating_source_metadata(custom_backend):
    source_metadata = {"eval_name": "stale", "eval_backend": "stale.module", "domain": "sales"}
    custom_backend.build_eval_rows = lambda args: [([{"role": "user", "content": "Go"}], {}, source_metadata)]
    _, rows = backend.build_eval_rows(settings(custom_backend))
    assert rows[0][2] == {"eval_name": "custom_benchmark", "eval_backend": custom_backend.__name__, "domain": "sales"}
    assert source_metadata["eval_name"] == "stale"
    assert source_metadata["eval_backend"] == "stale.module"


def test_sample_keeps_its_backend_when_global_configuration_changes(custom_backend):
    metadata = {"eval_name": "custom_benchmark", "eval_backend": custom_backend.__name__}
    args = SimpleNamespace(eval_dataset="unrelated_benchmark", eval_backend="does.not.exist")
    assert backend.create_eval_manager(args, metadata) == (args, metadata)
    assert backend.grade_eval_sample(args, sample(metadata=metadata))["score"] == 1.0


def test_bfcl_stays_explicitly_registered_without_loading_its_data(monkeypatch):
    module = ModuleType("src.eval.bfcl_v3.backend")
    module.build_eval_rows = lambda args: []
    module.create_eval_manager = lambda args, metadata: None
    module.grade_sample = lambda args, sample: {"score": 0.0, "success": 0.0, "graded": 1.0}
    monkeypatch.setitem(sys.modules, module.__name__, module)
    assert backend.get_eval_backend("bfcl_v3") is module


@pytest.mark.parametrize("name", [None, "", 1])
def test_invalid_dataset_name_fails_early(name):
    with pytest.raises((TypeError, ValueError)):
        backend.get_eval_backend(name)


def test_unknown_dataset_names_do_not_silently_use_another_benchmark():
    with pytest.raises((NotImplementedError, ValueError)):
        backend.get_eval_backend("typo_benchmark")


@pytest.mark.parametrize("missing", ["build_eval_rows", "create_eval_manager", "grade_sample"])
def test_custom_backend_contract_checked_at_load(custom_backend, missing):
    delattr(custom_backend, missing)
    with pytest.raises((TypeError, ValueError, AttributeError), match=missing):
        backend.get_eval_backend("custom_benchmark", custom_backend.__name__)


@pytest.mark.parametrize("score", [float("nan"), float("inf"), -0.1, 1.1])
def test_invalid_primary_scores_are_evaluation_errors(custom_backend, score):
    custom_backend.grade_sample = lambda args, sample: {"score": score, "success": 0.0, "graded": 1.0}
    with pytest.raises(ValueError):
        backend.grade_eval_sample(settings(custom_backend), sample())


@pytest.mark.parametrize("status", [Status.FAILED, Status.ABORTED])
def test_failed_rollouts_cannot_receive_a_success(custom_backend, status):
    result = backend.grade_eval_sample(settings(custom_backend), sample(status=status))
    assert result["score"] == result["success"] == 0.0
    assert result["graded"] == 0.0


def test_budget_stops_use_the_benchmark_score_for_the_executed_terminal_state(custom_backend):
    result = backend.grade_eval_sample(settings(custom_backend), sample(status=Status.TRUNCATED))
    # AutomationBench grades the terminal world after its turn limit. The shared
    # wrapper must not require an extra assistant reply after the solving write.
    assert result["score"] == result["success"] == result["graded"] == 1.0


def test_async_custom_grader_preserves_native_terminal_world_scoring(custom_backend):
    async def grade(args, value):
        return {"score": 1.0, "success": 1.0, "graded": 1.0, "partial_credit": 0.75}

    custom_backend.grade_sample = grade
    result = asyncio.run(backend.grade_eval_sample(settings(custom_backend), sample(status=Status.TRUNCATED)))
    assert result["score"] == result["success"] == 1.0
    assert result["partial_credit"] == 0.75


def test_missing_grading_evidence_is_not_a_model_failure(custom_backend):
    custom_backend.grade_sample = lambda args, sample: {"score": 0.0, "success": 0.0, "graded": 0.0}
    result = backend.grade_eval_sample(settings(custom_backend), sample())
    assert result["graded"] == 0.0


def test_ungraded_result_cannot_leak_a_success_into_optional_error_tolerant_metrics(custom_backend):
    custom_backend.grade_sample = lambda args, sample: {"score": 1.0, "success": 1.0, "graded": 0.0}
    result = backend.grade_eval_sample(settings(custom_backend), sample())
    assert result["score"] == result["success"] == 0.0


def test_saved_execution_error_overrides_a_backend_success(custom_backend):
    result = backend.grade_eval_sample(settings(custom_backend), sample(metadata={"eval_error": "worker lost"}))
    assert result["graded"] == result["score"] == result["success"] == 0.0

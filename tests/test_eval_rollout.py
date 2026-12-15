"""Evaluation metrics retain the attempted denominator and surface engine errors."""

import asyncio
from enum import Enum
import sys
import threading
from types import ModuleType, SimpleNamespace

import pytest

from src.eval.eval_rollout import aggregate_eval_results
from src.eval import eval_rollout


class Status(Enum):
    COMPLETED = "completed"
    TRUNCATED = "truncated"
    FAILED = "failed"


def result(index, *, score, partial_credit=None, graded=1.0, domain="sales", status=Status.COMPLETED):
    reward = {"score": score, "success": score, "graded": graded}
    if partial_credit is not None:
        reward["partial_credit"] = partial_credit
    return SimpleNamespace(index=index, status=status, reward=reward, metadata={"eval_domain": domain})


def test_aggregation_keeps_every_attempt_and_reports_partial_credit_separately():
    samples = [result(0, score=1.0, partial_credit=1.0), result(1, score=0.0, partial_credit=0.5)]
    data, metrics = aggregate_eval_results(SimpleNamespace(), "benchmark", samples)
    assert data["benchmark"]["rewards"] == [1.0, 0.0]
    assert data["benchmark"]["samples"] == samples
    assert metrics["eval/benchmark/partial_credit"] == 0.75
    assert metrics["eval/benchmark/graded_rate"] == 1.0
    assert metrics["eval/benchmark/error_rate"] == 0.0


def test_domain_scores_are_distinct_from_overall_scores():
    samples = [result(0, score=1.0, domain="sales"), result(1, score=0.0, domain="hr")]
    data, _ = aggregate_eval_results(SimpleNamespace(), "benchmark", samples)
    assert data["benchmark/sales"]["rewards"] == [1.0]
    assert data["benchmark/hr"]["rewards"] == [0.0]
    assert data["benchmark"]["rewards"] == [1.0, 0.0]


def test_missing_grader_results_abort_the_checkpoint_evaluation_by_default():
    samples = [result(0, score=1.0), result(1, score=0.0, graded=0.0)]
    with pytest.raises(RuntimeError):
        aggregate_eval_results(SimpleNamespace(), "benchmark", samples)


def test_error_tolerant_reporting_does_not_shrink_the_primary_denominator():
    samples = [result(0, score=1.0, partial_credit=1.0), result(1, score=0.0, graded=0.0)]
    data, metrics = aggregate_eval_results(SimpleNamespace(eval_fail_on_error=False), "benchmark", samples)
    assert data["benchmark"]["rewards"] == [1.0, 0.0]
    assert len(data["benchmark"]["samples"]) == 2
    assert metrics["eval/benchmark/graded_rate"] == 0.5
    assert metrics["eval/benchmark/error_rate"] == 0.5
    assert metrics["eval/benchmark/partial_credit"] == 0.5
    assert metrics["eval/benchmark/num_partial_graded"] == 1


def test_truncated_samples_stay_in_the_denominator_and_are_marked():
    data, _ = aggregate_eval_results(
        SimpleNamespace(), "benchmark", [result(0, score=0.0, status=Status.TRUNCATED)]
    )
    assert data["benchmark"]["rewards"] == [0.0]
    assert data["benchmark"]["truncated"] == [True]


def test_unsupported_multiple_samples_per_prompt_fails_before_inference(monkeypatch):
    install_runtime(monkeypatch, lambda *args, **kwargs: pytest.fail("Repeated evaluation reached inference"))
    monkeypatch.setattr("src.eval.backend.build_eval_rows", lambda args: ("benchmark", [([], {}, {})]))
    args = SimpleNamespace(group_rm=False, eval_dataset="benchmark", n_samples_per_eval_prompt=2)
    with pytest.raises(ValueError, match="n_samples_per_eval_prompt"):
        asyncio.run(eval_rollout._eval_rollout(args, 0, None, True))


def install_runtime(monkeypatch, generate):
    base = ModuleType("slime.rollout.base_types")
    base.RolloutFnEvalOutput = SimpleNamespace
    generation = ModuleType("slime.rollout.sglang_rollout")
    generation.generate_and_rm = generate
    types = ModuleType("slime.utils.types")
    types.Sample = SimpleNamespace
    for module in (base, generation, types):
        monkeypatch.setitem(sys.modules, module.__name__, module)


def test_eval_inference_is_bounded_and_does_not_mutate_dataset_rows(monkeypatch):
    active = maximum = 0
    dataset = [([{"role": "user", "content": "Original"}], {}, {"eval_domain": "sales"})] * 7
    build_threads = []
    main_thread = threading.get_ident()

    def build(args):
        build_threads.append(threading.get_ident())
        return "benchmark", dataset

    async def generate(args, sample, params, evaluation):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        assert evaluation
        assert (params["temperature"], params["top_p"], params["top_k"]) == (0.4, 0.8, 10)
        assert sample.metadata["eval_protocol"]["temperature"] == 0.4
        assert sample.metadata["eval_protocol"]["samples_per_task"] == 1
        assert sample.metadata["eval_protocol"]["response_budget"] == "per_call"
        params["temperature"] = 9.0  # Each request owns its sampling settings.
        sample.prompt[0]["content"] = f"Sample {sample.index}"
        sample.metadata["private_session"] = sample.index
        await asyncio.sleep(0)
        active -= 1
        sample.status = Status.COMPLETED
        sample.response = "done"
        sample.reward = {"score": 1.0, "graded": 1.0, "partial_credit": 1.0}
        return sample

    install_runtime(monkeypatch, generate)
    monkeypatch.setattr("src.eval.backend.build_eval_rows", build)
    args = SimpleNamespace(group_rm=False, eval_dataset="benchmark", eval_max_concurrent=2,
                           eval_temperature=0.4, eval_top_p=0.8, eval_top_k=10)
    output = asyncio.run(eval_rollout._eval_rollout(args, 0, None, True))
    assert maximum == 2
    assert active == 0
    assert build_threads and build_threads[0] != main_thread
    assert output.data["benchmark"]["rewards"] == [1.0] * 7
    assert [sample.index for sample in output.data["benchmark"]["samples"]] == list(range(7))
    assert dataset[0][0][0]["content"] == "Original"
    assert dataset[0][2] == {"eval_domain": "sales"}


def test_inference_failure_cancels_other_samples_before_returning(monkeypatch):
    cancelled = []

    async def generate(args, sample, params, evaluation):
        if sample.index == 0:
            await asyncio.sleep(0)
            raise RuntimeError("inference unavailable")
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(sample.index)

    install_runtime(monkeypatch, generate)
    monkeypatch.setattr("src.eval.backend.build_eval_rows", lambda args: (
        "benchmark", [([{"role": "user", "content": "Go"}], {}, {}) for _ in range(3)]
    ))
    args = SimpleNamespace(group_rm=False, eval_dataset="benchmark", eval_max_concurrent=3)
    with pytest.raises(RuntimeError, match="inference unavailable"):
        asyncio.run(eval_rollout._eval_rollout(args, 0, None, True))
    assert sorted(cancelled) == [1, 2]


def test_group_training_keeps_eval_single_sample_and_does_not_modify_state(monkeypatch):
    args = SimpleNamespace(group_rm=True, eval_dataset="benchmark", eval_max_concurrent=2)
    seen = []

    async def generate(received, sample, params, evaluation):
        assert received is args and received.group_rm and evaluation
        sample.status, sample.response, sample.reward = Status.COMPLETED, "done", None
        return sample

    async def grade(received, sample):
        assert received is args and sample.metadata["eval_protocol"]["samples_per_task"] == 1
        seen.append(sample.index)
        return {"score": 1., "graded": 1.}

    install_runtime(monkeypatch, generate)
    types = sys.modules["slime.utils.types"]
    types.Sample = type("Sample", (SimpleNamespace,), {"Status": SimpleNamespace(ABORTED="aborted")})
    rm = ModuleType("slime.rollout.rm_hub")
    rm.async_rm = grade
    monkeypatch.setitem(sys.modules, rm.__name__, rm)
    monkeypatch.setattr("src.eval.backend.build_eval_rows", lambda _: (
        "benchmark", [([], {}, {"eval_domain": "sales", "eval_name": "benchmark"})] * 3))
    with pytest.raises(ValueError, match="single-sample"):
        asyncio.run(eval_rollout._eval_rollout(args, 0, None, True))
    args.custom_rm_path = "src.rollout.slime.reward.reward"
    result = asyncio.run(eval_rollout._eval_rollout(args, 0, None, True))
    assert args.group_rm and sorted(seen) == [0, 1, 2]
    assert result.data["benchmark"]["rewards"] == [1.] * 3


def test_simple_diagnostic_domain_does_not_change_official_public_score():
    samples = [result(0, score=1.0), result(1, score=0.0, domain="simple")]
    samples[1].metadata["eval_scored"] = False
    data, metrics = aggregate_eval_results(SimpleNamespace(), "benchmark", samples)
    assert data["benchmark"]["rewards"] == [1.0]
    assert data["benchmark/simple"]["rewards"] == [0.0]
    assert metrics["eval/benchmark/total_samples"] == 2
    assert metrics["eval/benchmark/num_samples"] == 1


@pytest.mark.parametrize("missing", ["reward", "graded", "score"])
def test_automationbench_requires_explicit_grading(missing):
    sample = result(0, score=1.0)
    if missing == "reward":
        sample.reward = None
    else:
        sample.reward.pop(missing)
    with pytest.raises(RuntimeError, match="no score published"):
        aggregate_eval_results(SimpleNamespace(), "automationbench", [sample])


@pytest.mark.parametrize("failure", ["failed", "aborted", "eval_error"])
def test_tolerated_failure_zeros_raw_rewards_and_keeps_partial_denominator(failure):
    samples = [result(0, score=1.0, partial_credit=1.0), result(1, score=1.0, partial_credit=1.0)]
    if failure == "eval_error":
        samples[1].metadata["eval_error"] = "worker died"
    else:
        samples[1].status = SimpleNamespace(value=failure)
    data, metrics = aggregate_eval_results(SimpleNamespace(eval_fail_on_error=False), "automationbench", samples)
    assert data["automationbench"]["rewards"] == [1.0, 0.0]
    assert samples[1].reward["score"] == samples[1].reward["success"] == samples[1].reward["graded"] == 0.0
    assert metrics["eval/automationbench/total_errors"] == 1
    assert metrics["eval/automationbench/partial_credit"] == 0.5


def test_simple_only_run_has_no_public_main_score():
    data, metrics = aggregate_eval_results(
        SimpleNamespace(), "automationbench", [result(0, score=1.0, domain="simple")]
    )
    assert "automationbench" not in data
    assert data["automationbench/simple"]["rewards"] == [1.0]
    assert metrics["eval/automationbench/total_samples"] == 1


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -0.1, 1.1])
def test_invalid_partial_credit_is_not_published(value):
    with pytest.raises(ValueError, match="Invalid partial credit"):
        aggregate_eval_results(SimpleNamespace(), "automationbench", [result(0, score=1.0, partial_credit=value)])

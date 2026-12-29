"""Evaluation metrics retain the attempted denominator and surface engine errors."""

import asyncio
from enum import Enum
import importlib.util
from pathlib import Path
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
    data, metrics = aggregate_eval_results(SimpleNamespace(), "benchmark", samples)
    assert list(data) == ["benchmark"]
    assert metrics["eval/benchmark/sales/pass_at_1"] == 1.0
    assert metrics["eval/benchmark/hr/pass_at_1"] == 0.0
    assert data["benchmark"]["rewards"] == [1.0, 0.0]


@pytest.mark.parametrize("scores", [[.5], [.5, 1.]])
@pytest.mark.parametrize("success", ["missing", "fractional", "binary"])
def test_fractional_scores_only_report_pass_metrics_with_binary_success(scores, success):
    samples = [result(i, score=score) for i, score in enumerate(scores)]
    for i, sample in enumerate(samples):
        sample.metadata.update(eval_id="task", eval_repeat=i)
        if success == "missing":
            del sample.reward["success"]
        elif success == "binary":
            sample.reward["success"] = int(scores[i] == 1)
    args = SimpleNamespace(n_samples_per_eval_prompt=len(scores))
    data, metrics = aggregate_eval_results(args, "benchmark", samples)
    assert data["benchmark"]["rewards"] == scores
    for prefix in ("eval/benchmark/", "eval/benchmark/sales/"):
        assert metrics[prefix + "avg_score"] == sum(scores) / len(scores)
        if success == "binary":
            assert metrics[prefix + "pass_at_1"] == scores.count(1) / len(scores)
            assert metrics[prefix + "pass_at_k"] == int(1 in scores)
            assert metrics[prefix + "pass_pow_k"] == 0
        else:
            assert not any(key.startswith(prefix + "pass_") for key in metrics)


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


@pytest.mark.parametrize("count", [0, -1, 1.5, True])
def test_invalid_samples_per_prompt_fails_before_inference(monkeypatch, count):
    install_runtime(monkeypatch, lambda *args, **kwargs: pytest.fail("Repeated evaluation reached inference"))
    monkeypatch.setattr("src.eval.backend.build_eval_rows", lambda args: ("benchmark", [([], {}, {})]))
    args = SimpleNamespace(group_rm=False, eval_dataset="benchmark", n_samples_per_eval_prompt=count)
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
    data, metrics = aggregate_eval_results(SimpleNamespace(), "benchmark", samples)
    assert data["benchmark"]["rewards"] == [1.0]
    assert data["benchmark/simple"]["samples"] == [samples[1]]
    assert metrics["eval/benchmark/simple/pass_at_1"] == 0.0
    assert metrics["eval/benchmark/total_samples"] == 2
    assert metrics["eval/benchmark/num_samples"] == 1


def test_debug_blocks_keep_diagnostics_once_even_with_a_shared_or_missing_domain():
    samples = [result(0, score=1), result(1, score=0, status=Status.TRUNCATED), result(2, score=1, domain=None)]
    for sample in samples[1:]:
        sample.metadata["eval_scored"] = False
    data, _ = aggregate_eval_results(SimpleNamespace(), "benchmark", samples)
    assert data["benchmark"]["samples"] == samples[:1]
    assert data["benchmark/sales"] == {"samples": samples[1:2], "rewards": [0.], "truncated": [True]}
    assert data["benchmark/diagnostic"]["samples"] == samples[2:]
    assert sorted(s.index for block in data.values() for s in block["samples"]) == [0, 1, 2]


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
def test_tolerated_failure_zeros_raw_rewards_and_keeps_partial_denominator(failure, monkeypatch):
    monkeypatch.delenv("AB_VERSION", raising=False)
    samples = [result(0, score=1.0, partial_credit=1.0), result(1, score=1.0, partial_credit=1.0)]
    if failure == "eval_error":
        samples[1].metadata["eval_error"] = "worker died"
    else:
        samples[1].status = SimpleNamespace(value=failure)
    data, metrics = aggregate_eval_results(SimpleNamespace(eval_fail_on_error=False, eval_automationbench_version="1.0"),
                                           "automationbench", samples)
    assert data["automationbench"]["rewards"] == [1.0, 0.0]
    assert samples[1].reward["score"] == samples[1].reward["success"] == samples[1].reward["graded"] == 0.0
    assert metrics["eval/automationbench/total_errors"] == 1
    assert metrics["eval/automationbench/partial_credit"] == 0.5


def test_simple_only_run_has_no_public_main_score(monkeypatch):
    monkeypatch.delenv("AB_VERSION", raising=False)
    sample = result(0, score=1.0, domain="simple")
    data, metrics = aggregate_eval_results(
        SimpleNamespace(), "automationbench", [sample]
    )
    assert data == {"automationbench_v1_5/simple": {"samples": [sample], "rewards": [1.], "truncated": [False]}}
    assert "eval/automationbench_v1_5/pass_at_1" not in metrics
    assert metrics["eval/automationbench_v1_5/simple/pass_at_1"] == 1.0
    assert metrics["eval/automationbench_v1_5/total_samples"] == 1


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -0.1, 1.1])
def test_invalid_partial_credit_is_not_published(value):
    with pytest.raises(ValueError, match="Invalid partial credit"):
        aggregate_eval_results(SimpleNamespace(), "automationbench", [result(0, score=1.0, partial_credit=value)])


def test_bench_eval_repeats_and_real_slime_output(monkeypatch):
    monkeypatch.delenv("AB_VERSION", raising=False)
    rows = [([{"role": "user", "content": "start"}], {"calls": []},
             {"eval_id": str(i), "eval_domain": domain, "state": []})
            for i, domain in enumerate(("sales", "sales", "hr"))]
    completed = []

    async def generate(args, sample, params, evaluation):
        i, j = divmod(sample.index, 5)
        assert evaluation and sample.group_index == i and sample.metadata["eval_repeat"] == j
        protocol = sample.metadata["eval_protocol"]
        assert protocol["samples_per_task"] == 5 and protocol["enable_thinking"] is True
        assert protocol["version"] == "1.5"
        assert protocol["revision"] == "e1d85becb7390225abee492e154712c9a2566098"
        for key, value in dict(temperature=1., top_p=.95, top_k=20, min_p=0., presence_penalty=1.5,
                               repetition_penalty=1., sampling_seed=99 + sample.index, max_new_tokens=65536).items():
            assert params[key] == protocol[key] == value
        assert sample.prompt[0]["content"] == "start"
        assert sample.metadata["state"] == sample.label["calls"] == []
        sample.prompt[0]["content"] = "mutated"
        sample.metadata["state"].append(j)
        sample.label["calls"].append(j)
        if j == 0:
            await asyncio.sleep(.01)
        completed.append(sample.index)
        passed = int(j < (0, 2, 5)[i])
        sample.status, sample.response = Status.COMPLETED, "done"
        sample.reward = dict(score=passed, graded=1, partial_credit=1 if passed else .5)
        return sample

    install_runtime(monkeypatch, generate)
    # Load the actual dataclass and dispatch check, without Ray or torch.
    path = Path(__file__).resolve().parents[1] / "slime/slime/rollout/base_types.py"
    spec = importlib.util.spec_from_file_location("slime.rollout.base_types", path)
    base = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, base)
    spec.loader.exec_module(base)
    monkeypatch.setitem(sys.modules, "slime.data.transport", SimpleNamespace(DiskPayloadRef=bytes, RawRolloutRef=bytes))
    monkeypatch.setattr("src.eval.backend.build_eval_rows", lambda args: ("automationbench", rows))
    args = SimpleNamespace(eval_dataset="automationbench", n_samples_per_eval_prompt=5, group_rm=False,
                           eval_max_response_len=65536, sglang_enable_deterministic_inference=True, rollout_seed=99)
    output = base.call_rollout_fn(lambda evaluation: asyncio.run(eval_rollout._eval_rollout(args, 0, None, evaluation)),
                                  evaluation=True)
    assert isinstance(output, base.RolloutFnEvalOutput)
    assert list(output.data) == ["automationbench_v1_5"]
    data = output.data["automationbench_v1_5"]
    assert completed != sorted(completed)
    assert [s.index for s in data["samples"]] == list(range(15))
    assert data["rewards"] == [0] * 5 + [1, 1, 0, 0, 0] + [1] * 5
    assert data["truncated"] == [False] * 15
    assert all(not label["calls"] and not meta["state"] for _, label, meta in rows)
    assert all(type(x) in (int, float) for x in output.metrics.values())
    for domain, partial, avg, any_pass, all_pass in (
        ("", 11/15, 7/15, 2/3, 1/3), ("sales/", .6, .2, .5, 0), ("hr/", 1., 1., 1., 1.),
    ):
        prefix = "eval/automationbench_v1_5/" + domain
        metrics = {key.removeprefix(prefix): v for key, v in output.metrics.items() if key.startswith(prefix)}
        assert metrics["partial_credit"] == partial
        assert metrics["pass_at_1"] == metrics["avg_at_k"] == avg
        assert metrics["pass_at_5"] == metrics["pass_at_k"] == any_pass
        assert metrics["pass_pow_5"] == metrics["pass_pow_k"] == all_pass
    prefix = "eval/automationbench_v1_5/sales/"
    assert [output.metrics[prefix + f"pass_at_{k}"] for k in range(1, 6)] == [.2, .35, .45, .5, .5]
    assert [output.metrics[prefix + f"pass_pow_{k}"] for k in range(1, 6)] == [.2, .05, 0, 0, 0]


@pytest.mark.parametrize("failure", ["missing", "duplicate", "whole_task", "revision", "domain"])
def test_repeated_coverage_rejects_invalid_groups(failure):
    samples = [result(i, score=1., partial_credit=1.) for i in range(5)]
    for i, sample in enumerate(samples):
        sample.metadata.update(eval_id="a", eval_repeat=i)
    if failure == "missing":
        samples.pop()
    elif failure == "duplicate":
        samples[0].metadata["eval_repeat"] = 1
    elif failure == "revision":
        samples[0].metadata["automationbench"] = {"protocol": {"revision": "wrong"}}
    elif failure == "domain":
        samples[0].metadata["eval_domain"] = "hr"
    args = SimpleNamespace(n_samples_per_eval_prompt=5, eval_fail_on_error=True)
    with pytest.raises(RuntimeError, match="repeat|coverage|revision"):
        aggregate_eval_results(args, "automationbench", samples, expected_ids={"a", "b"} if failure == "whole_task" else {"a"})

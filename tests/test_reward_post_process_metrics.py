import sys
import types
from importlib import import_module, util
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


class Sample(SimpleNamespace):
    def get_reward_value(self, args):
        return self.reward[args.reward_key]


@pytest.fixture
def reward_hooks(monkeypatch):
    logged = {}
    logging_utils = types.ModuleType("slime.observability.logging_utils")
    logging_utils.log = lambda args, metrics, step_key: logged.update(metrics)
    metric_utils = types.ModuleType("slime.observability.metric_utils")
    metric_utils.compute_rollout_step = lambda args, rollout_id: rollout_id
    package = types.ModuleType("slime.observability")
    package.logging_utils, package.metric_utils = logging_utils, metric_utils
    types_module = types.ModuleType("slime.utils.types")
    types_module.Sample = object
    for name, module in {"slime": types.ModuleType("slime"), "slime.utils": types.ModuleType("slime.utils"),
                         "slime.utils.types": types_module,"slime.observability": package, "slime.observability.logging_utils": logging_utils,
                         "slime.observability.metric_utils": metric_utils}.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.delitem(sys.modules, "src.rollout.slime.reward_post_process", raising=False)
    # Exercise Slime's actual fallback decision without importing the GPU runtime.
    spec = util.spec_from_file_location(
        "slime.rollout.filter_hub.base_types", ROOT / "slime/slime/rollout/filter_hub/base_types.py"
    )
    hub = util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, hub.__name__, hub)
    spec.loader.exec_module(hub)
    return import_module("src.rollout.slime.reward_post_process"), hub, logged


def test_equal_candidate_count_keeps_flat_groups_without_refill(reward_hooks):
    post, hub, _ = reward_hooks
    config = yaml.safe_load((ROOT / "configs/slime/slime_config.yaml").read_text())
    args = SimpleNamespace(reward_key="score", **config)
    flat = [Sample(reward={"score": 0.}, train_metadata={}, remove_sample=False) for _ in range(8)]
    decision = hub.call_dynamic_filter(post.check_reward_nonzero_std, args, flat)
    assert not decision.keep and decision.keep_when_insufficient
    assert not hub.should_drop_dynamic_filter_output(decision, remaining_batch_size=64, target_data_size=64)
    assert hub.should_drop_dynamic_filter_output(decision, remaining_batch_size=80, target_data_size=64)
    for key in ("malformed_tool_call_spans", "repetition_tool_call_spans"):
        flat[0].train_metadata = {key: [(1, 2)]}
        assert post.check_reward_nonzero_std(args, flat).keep
    flat[0].train_metadata = {}
    flat[0].reward["score"] = .5
    assert post.check_reward_nonzero_std(args, flat).keep


def test_rollout_behaviour_counters_are_logged_as_means(reward_hooks):
    reward_post_process, _, logged = reward_hooks

    def sample(stats):
        return Sample(reward={"score": 1.0}, train_metadata={}, remove_sample=False, group_index=None,
                      metadata={"rollout_stats": stats} if stats is not None else {})

    reward_post_process.log_reward_components(
        3, SimpleNamespace(reward_key="score"), [sample({"num_turns": 4, "num_tool_calls": 6}), sample({"num_turns": 2, "num_tool_calls": 2}),
                  sample(None)], {}, 0.0)
    assert logged["rollout/turns"] == 3.0 and logged["rollout/tool_calls"] == 4.0
    assert logged["rollout/parse_failures"] == 0.0

    logged.clear()
    reward_post_process.log_reward_components(4, SimpleNamespace(reward_key="score"), [sample(None)], {}, 0.0)
    assert "rollout/turns" not in logged

    def grouped(group, score, success, length, spans=(), removed=False, reason="completed"):
        return Sample(
            group_index=group, remove_sample=removed, response_length=length, effective_response_length=length,
            reward={"score": score, "success": success}, train_metadata={"malformed_tool_call_spans": spans},
            metadata={"termination_reason": reason},
        )

    logged.clear()
    settings = SimpleNamespace(n_samples_per_prompt=2, reward_key="score")
    reward_post_process.log_reward_components(5, settings, [
        grouped(0, 0, 0, 10), grouped(0, .6, 1, 100),
        grouped(1, 0, 0, 32768, [(1, 2)], reason="response_budget"), grouped(1, 0, 0, 5),
        grouped(2, 99, 1, 0, removed=True),
    ], {}, 0.0)
    assert logged["rollout/valid_groups"] == 2
    assert logged["rollout/task_active_groups"] == 1
    assert logged["rollout/task_active_group_fraction"] == .5
    assert logged["rollout/uniform_zero_groups"] == 1
    assert logged["rollout/mixed_success_groups"] == 1
    assert logged["rollout/format_only_groups"] == 1

    assert logged["rollout/removed_fraction"] == .2
    assert logged["rollout/generated_tokens_p99"] == 32768
    assert logged["rollout/format_token_weight_max"] == 1.0
    assert logged["rollout/format_capped_spans"] == 1
    assert logged["rollout/termination_response_budget"] == .2
    assert logged["rollout/score"] == pytest.approx(.15)  # Failed outcome 99 never enters task means.

    # Selected reward keys, disabled feedback, and failed-token bookkeeping
    # must agree with the group filter rather than advertise nonexistent loss.
    settings.reward_key = "task_score"
    settings.reward_format_token_weight_max = 0
    failures = grouped(7, 99, 1, 0, [(1, 2)], removed=True)
    failures.metadata["rollout_stats"] = {"num_generated_tokens": 40000}
    same_task = [grouped(0, 0, 0, 10, [(1, 2)]), grouped(0, .6, 1, 100)]
    for outcome in same_task:
        outcome.reward["task_score"] = .5
    logged.clear()
    reward_post_process.log_reward_components(6, settings, [*same_task, failures], {}, 0.0)
    assert not reward_post_process.check_reward_nonzero_std(settings, same_task).keep
    assert logged["rollout/task_active_groups"] == 0
    assert logged["rollout/format_only_groups"] == 0
    assert logged["rollout/format_token_weight_max"] == 0
    assert logged["rollout/generated_tokens_p99"] == 40000

    # With a usable local signal, the filter and metrics both identify a
    # format-only group despite equal selected task outcomes.
    settings.reward_format_token_weight_max = 1
    logged.clear()
    reward_post_process.log_reward_components(7, settings, same_task, {}, 0.0)
    assert reward_post_process.check_reward_nonzero_std(settings, same_task).keep
    assert logged["rollout/task_active_groups"] == 0
    assert logged["rollout/format_only_groups"] == 1

    # Equal zero task rewards remain trainable when only repetition feedback
    # exists. It must not change their centered scalar rewards.
    settings.reward_format_token_weight_max = 0
    settings.reward_repetition_penalty_per_call = .02
    settings.reward_key = "score"
    zero_group = [grouped(0, 0, 0, 100), grouped(0, 0, 0, 100)]
    zero_group[0].train_metadata["repetition_tool_call_spans"] = [(10, 20)]
    logged.clear()
    reward_post_process.log_reward_components(8, settings, zero_group, {}, 0.)
    assert reward_post_process.check_reward_nonzero_std(settings, zero_group).keep
    assert logged["rollout/repetition_only_groups"] == 1
    assert logged["rollout/repetition_call_count"] == .5
    assert logged["rollout/repetition_token_weight_max"] == pytest.approx(.2)
    settings.advantage_estimator = "grpo"
    settings.rewards_normalization = True
    settings.grpo_std_normalization = False
    settings.n_samples_per_prompt = 2
    assert reward_post_process.post_process_rewards(settings, zero_group) == ([0, 0], [0., 0.])
    settings.reward_repetition_token_weight_max = 0
    assert not reward_post_process.check_reward_nonzero_std(settings, zero_group).keep

    # Response offsets include observations; normalization counts only actions.
    # A valid call can therefore lie beyond effective_response_length.
    settings.reward_repetition_token_weight_max = 1
    outcome = grouped(0, 0, 0, 100)
    outcome.response_length = 200
    outcome.train_metadata["repetition_tool_call_spans"] = [(150, 160)]
    logged.clear()
    reward_post_process.log_reward_components(9, settings, [outcome], {}, 0.)
    assert logged["rollout/repetition_token_weight_max"] == pytest.approx(.2)

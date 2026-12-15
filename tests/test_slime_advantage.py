"""CPU tensor checks for the pinned Slime PPO GAE and CP token layout."""

import ast
from collections.abc import Callable
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

torch = pytest.importorskip("torch")
ROOT = Path(__file__).resolve().parents[1]


def _functions(path, names, namespace):
    tree = ast.parse(path.read_text())
    tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    exec(compile(tree, str(path), "exec"), namespace)


@pytest.fixture
def gae(monkeypatch):
    rank = SimpleNamespace(index=0, size=1)
    mpu = SimpleNamespace(get_context_parallel_rank=lambda: rank.index,
                          get_context_parallel_world_size=lambda: rank.size,
                          get_data_parallel_group=lambda **kwargs: None)
    core = ModuleType("megatron.core")
    core.mpu = mpu
    monkeypatch.setitem(sys.modules, "megatron.core", core)
    ppo = ModuleType("slime.utils.ppo_utils")
    ppo.__dict__.update(torch=torch, F=torch.nn.functional)
    _functions(ROOT / "slime/slime/utils/ppo_utils.py", {"compute_policy_loss", "get_grpo_returns", "get_advantages_and_returns_batch", "vanilla_gae", "chunked_gae", "chunked_discounted_returns"}, ppo.__dict__)
    monkeypatch.setitem(sys.modules, "slime.utils.ppo_utils", ppo)
    cp = ModuleType("slime.backends.megatron_utils.cp_utils")
    cp.__dict__.update(mpu=mpu, torch=torch, Callable=Callable)
    _functions(ROOT / "slime/slime/backends/megatron_utils/cp_utils.py", {"get_logits_and_tokens_offset_with_cp", "get_sum_of_sample_mean"}, cp.__dict__)
    monkeypatch.setitem(sys.modules, "slime.backends.megatron_utils.cp_utils", cp)
    spec = importlib.util.spec_from_file_location("toolagent_gae_under_test", ROOT / "src/rollout/slime/advantage.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    reductions = []
    monkeypatch.setattr(torch.distributed, "all_reduce", lambda stats, **kwargs: reductions.append(stats.clone()))
    return module, ppo, rank, reductions


@pytest.mark.parametrize("lambd", [1.0, 0.95])
def test_gae_matches_pinned_targets_and_centers_only_actions(gae, lambd):
    module, ppo, _, reductions = gae
    masks = [torch.tensor([1, 1, 0, 1, 1]), torch.tensor([1, 0, 1])]
    values = [torch.tensor([0.2, 0.1, 0.3, 0.4, 0.2]), torch.tensor([0.3, 0.4, 0.2])]
    kl = [torch.tensor([0.1, 0.2, 0.1, 0.3, 0.2]), torch.tensor([0.1, 0.2, 0.1])]
    original_kl = [item.clone() for item in kl]
    token_rewards = [-0.1 * item for item in kl]
    token_rewards[0][-1] += 1.0
    expected_adv, _ = ppo.get_advantages_and_returns_batch([10, 7], [5, 3], values, token_rewards, 1.0, lambd)
    _, expected_returns = ppo.get_advantages_and_returns_batch([10, 7], [5, 3], values, token_rewards, 1.0, 1.0)
    mean = sum((a * m).sum() for a, m in zip(expected_adv, masks)) / sum(m.sum() for m in masks)
    data = {"rewards": [1.0, 0.0], "values": values, "kl": kl, "response_lengths": [5, 3], "total_lengths": [10, 7], "loss_masks": masks}
    module.compute_decoupled_gae(SimpleNamespace(kl_coef=0.1, gamma=1.0, lambd=lambd), data)
    assert len(reductions) == 1
    for got, expected in zip(data["advantages"], expected_adv):
        torch.testing.assert_close(got, expected - mean)
    for got, expected in zip(data["returns"], expected_returns):
        torch.testing.assert_close(got, expected)
    for got, expected in zip(kl, original_kl):
        torch.testing.assert_close(got, expected)


def test_cp_padding_places_terminal_reward_on_its_actual_rank_and_reduces_empty_ranks(gae, monkeypatch):
    module, ppo, rank, reductions = gae
    rank.size = 8
    captured = []

    def local_gae(total, response, values, rewards, gamma, lambd):
        captured.append((rank.index, rewards[0].clone()))
        return [torch.zeros_like(values[0])], [torch.zeros_like(values[0])]

    monkeypatch.setattr(ppo, "get_advantages_and_returns_batch", local_gae)
    for rank.index in range(rank.size):
        mask = torch.tensor([1.0])
        local_mask = module._cp_local_mask_chunks([mask], [17], [1], rank.size, torch.device("cpu"))[0]
        data = {"rewards": [1.0], "values": [torch.zeros_like(local_mask)], "kl": [torch.zeros_like(local_mask)],
                "response_lengths": [1], "total_lengths": [17], "loss_masks": [mask]}
        module.compute_decoupled_gae(SimpleNamespace(kl_coef=0.0, gamma=1.0, lambd=1.0), data)
    assert len(reductions) == rank.size  # Empty ranks must participate in the same collective.
    assert [(index, rewards.tolist()) for index, rewards in captured if rewards.numel()] == [(7, [1.0])]
    assert sum(rewards.sum().item() for _, rewards in captured) == 1.0


def _format_args(**overrides):
    return SimpleNamespace(**{
        "advantage_estimator": "grpo", "reward_format_penalty_per_call": .05,
        "reward_format_penalty_max": .1, "normalize_advantages": False,
        "kl_coef": 0.0, "gamma": 1.0, "lambd": 1.0,
        **overrides,
    })


@pytest.mark.parametrize("advantage", [-.4, .8])
def test_local_format_feedback_is_negative_without_changing_task_returns_or_masks(gae, advantage):
    module, _, _, _ = gae
    mask = torch.tensor([1, 1, 0, 0, 1, 1])
    data = {"rewards": [advantage], "kl": [torch.zeros(6)], "total_lengths": [8],
            "response_lengths": [6], "loss_masks": [mask],
            "metadata": [{"malformed_tool_call_spans": [(4, 6)]}]}
    module.compute_advantages(_format_args(), data)
    torch.testing.assert_close(data["advantages"][0], torch.tensor([advantage] * 4 + [min(advantage, -.1)] * 2))
    torch.testing.assert_close(data["returns"][0], torch.full((6,), advantage))
    assert data["loss_masks"][0] is mask
    torch.testing.assert_close(mask, torch.tensor([1, 1, 0, 0, 1, 1]))


@pytest.mark.parametrize("spans", [[(2, 3)], [(2, 5)], [(0, 1), (2, 3), (4, 5)]])
def test_format_signal_normalizes_per_call_and_caps_total_weight(gae, spans):
    module, _, _, _ = gae
    data = {"rewards": [0.0], "kl": [torch.zeros(8)], "total_lengths": [10],
            "response_lengths": [8], "loss_masks": [torch.ones(8)],
            "metadata": [{"malformed_tool_call_spans": spans}]}
    module.compute_advantages(_format_args(), data)
    expected = min(.05 * len(spans), .1)
    assert -data["advantages"][0].mean().item() == pytest.approx(expected)


@pytest.mark.parametrize("response, action_ranges, spans, expected_bad_ranks", [
    (16384, [(0, 16384)], [(3, 11), (16379, 16384)], 1),
    (98304, [(16370, 16398), (81948, 98304)], [(16380, 16390)], 2),
])
def test_cp4_local_feedback_matches_full_response_with_observations_and_shard_boundaries(
    gae, response, action_ranges, spans, expected_bad_ranks,
):
    module, _, rank, _ = gae
    rank.size = 4
    total = 131072
    mask = torch.zeros(response)
    for start, end in action_ranges:
        mask[start:end] = 1
    expected = torch.full((response,), .6)
    for start, end in spans:
        expected[start:end] = max(-1.0, -.05 * mask.sum() / (end-start))
    negative_sum = bad_ranks = 0
    for rank.index in range(rank.size):
        local = module._cp_local_mask_chunks([expected], [total], [response], rank.size, torch.device("cpu"))[0]
        data = {"rewards": [.6], "kl": [torch.zeros_like(local)], "total_lengths": [total],
                "response_lengths": [response], "loss_masks": [mask],
                "metadata": [{"malformed_tool_call_spans": spans}]}
        module.compute_advantages(_format_args(), data)
        torch.testing.assert_close(data["advantages"][0], local)
        negative = data["advantages"][0].clamp_max(0)
        negative_sum -= negative.sum().item()
        bad_ranks += bool(torch.any(negative < 0))
    assert bad_ranks == expected_bad_ranks
    assert negative_sum == pytest.approx(-expected.clamp_max(0).sum().item())


def test_short_bad_span_cannot_amplify_format_weight_without_bound(gae):
    module, _, _, _ = gae
    data = {"rewards": [.6], "kl": [torch.zeros(32768)], "total_lengths": [40000],
            "response_lengths": [32768], "loss_masks": [torch.ones(32768)],
            "metadata": [{"malformed_tool_call_spans": [(15, 16)]}]}
    module.compute_advantages(_format_args(), data)
    assert data["advantages"][0][15].item() == -1.0
    assert data["advantages"][0][14].item() == pytest.approx(.6)


@pytest.mark.parametrize("spans", [[(1, 4), (3, 5)], [(-1, 2)], [(3, 9)]])
def test_invalid_format_spans_fail_instead_of_penalizing_other_tokens(gae, spans):
    module, _, _, _ = gae
    data = {"rewards": [0.0], "kl": [torch.zeros(8)], "total_lengths": [10],
            "response_lengths": [8], "loss_masks": [torch.ones(8)],
            "metadata": [{"malformed_tool_call_spans": spans}]}
    with pytest.raises(ValueError, match="span"):
        module.compute_advantages(_format_args(), data)


def test_local_format_feedback_rejects_observation_tokens_and_missing_metadata(gae):
    module, _, _, _ = gae
    data = {"rewards": [0.0], "kl": [torch.zeros(3)], "total_lengths": [5],
            "response_lengths": [3], "loss_masks": [torch.tensor([1, 0, 1])],
            "metadata": [{"malformed_tool_call_spans": [(1, 2)]}]}
    with pytest.raises(ValueError, match="assistant tokens"):
        module.compute_advantages(_format_args(), data)
    del data["metadata"]
    with pytest.raises(ValueError, match="metadata"):
        module.compute_advantages(_format_args(), data)
    with pytest.raises(ValueError, match="whitening"):
        module.compute_advantages(_format_args(normalize_advantages=True), data)
    with pytest.raises(ValueError, match="OPD"):
        module.compute_advantages(_format_args(use_opd=True), data)


def test_ppo_local_format_feedback_preserves_critic_targets(gae):
    module, _, _, _ = gae
    data = {"rewards": [1.0], "values": [torch.tensor([.2, .3, .4])], "kl": [torch.zeros(3)],
            "total_lengths": [5], "response_lengths": [3], "loss_masks": [torch.ones(3)],
            "metadata": [{"malformed_tool_call_spans": [(1, 3)]}]}
    module.compute_advantages(_format_args(advantage_estimator="ppo"), data)
    torch.testing.assert_close(data["returns"][0], torch.ones(3))
    assert torch.all(data["advantages"][0][1:] < 0)


def test_excluded_failure_with_bad_span_does_not_abort_other_samples(gae):
    module, _, _, _ = gae
    data = {"rewards": [0.0], "kl": [torch.zeros(3)], "total_lengths": [5],
            "response_lengths": [3], "loss_masks": [torch.zeros(3)],
            "metadata": [{"malformed_tool_call_spans": [(1, 2)]}]}
    module.compute_advantages(_format_args(), data)
    torch.testing.assert_close(data["advantages"][0], torch.zeros(3))


def test_sequence_level_importance_ratios_are_rejected_for_local_feedback(gae):
    module, _, _, _ = gae
    with pytest.raises(ValueError, match="gspo"):
        module.compute_advantages(_format_args(advantage_estimator="gspo"), {})


@pytest.mark.parametrize("per_token", [False, True])
def test_local_format_policy_gradient_discourages_only_selected_call(gae, per_token):
    from slime.backends.megatron_utils.cp_utils import get_sum_of_sample_mean

    module, ppo, _, _ = gae
    mask = torch.tensor([1, 1, 0, 0, 1, 1, 1])
    data = {"rewards": [.7], "kl": [torch.zeros(7)], "total_lengths": [10],
            "response_lengths": [7], "loss_masks": [mask],
            "metadata": [{"malformed_tool_call_spans": [(4, 6)]}]}
    module.compute_advantages(_format_args(), data)
    logits = torch.randn(7, 8, requires_grad=True)
    logp = logits.log_softmax(-1)[:, 0]
    loss, _ = ppo.compute_policy_loss(logp.detach()-logp, data["advantages"][0], .2, .2)
    reduce = get_sum_of_sample_mean(data["total_lengths"], data["response_lengths"], [mask], calculate_per_token_loss=per_token)
    normalizer = mask.sum() if per_token else 1
    (reduce(loss) / normalizer).backward()
    assert torch.all(logits.grad[[4, 5], 0] > 0)  # Gradient descent lowers malformed sampled-token logits.
    assert torch.all(logits.grad[[0, 1, 6], 0] < 0)
    assert torch.all(logits.grad[[2, 3]] == 0)


def test_cp4_odd_length_feedback_uses_causal_token_ownership_not_padded_chunks(gae):
    module, _, rank, _ = gae
    rank.size = 4
    # Total=17, prompt=6, chunk=3. Response tokens are owned by the
    # preceding logit's rank; rank zero owns no response despite padding.
    owned = [[], [0], [1, 2, 3, 10], [4, 5, 6, 7, 8, 9]]
    mask = torch.tensor([1, 1, 1, 0, 0, 1, 1, 1, 0, 1, 1])
    expected = torch.tensor([.6, -.2, -.2, .6, .6, .6, .6, .6, .6, -.2, -.2])
    for rank.index, positions in enumerate(owned):
        data = {"rewards": [.6], "kl": [torch.zeros(len(positions))], "total_lengths": [17],
                "response_lengths": [11], "loss_masks": [mask],
                "metadata": [{"malformed_tool_call_spans": [(1, 3), (9, 11)]}]}
        module.compute_advantages(_format_args(), data)
        torch.testing.assert_close(data["advantages"][0], expected[positions])
        torch.testing.assert_close(data["returns"][0], torch.full((len(positions),), .6))
        assert data["loss_masks"][0] is mask


def _repetition_args(**overrides):
    return _format_args(reward_repetition_penalty_per_call=.02,
                        reward_repetition_penalty_max=.1, reward_repetition_token_weight_max=1,
                        **overrides)


@pytest.mark.parametrize("task_advantage", [0, .8, -.8])
def test_repetition_feedback_is_local_even_for_zero_or_positive_task_advantage(gae, task_advantage):
    module, _, _, _ = gae
    mask = torch.tensor([1, 1, 0, 0, 1, 1])
    data = {"rewards": [task_advantage], "kl": [torch.zeros(6)], "total_lengths": [8],
            "response_lengths": [6], "loss_masks": [mask],
            "metadata": [{"malformed_tool_call_spans": [], "repetition_tool_call_spans": [(4, 6)]}]}
    module.compute_advantages(_repetition_args(), data)
    torch.testing.assert_close(
        data["advantages"][0], torch.tensor([task_advantage] * 4 + [min(task_advantage, -.04)] * 2),
    )
    torch.testing.assert_close(data["returns"][0], torch.full((6,), float(task_advantage)))
    assert data["loss_masks"][0] is mask


def test_overlapping_format_and_repetition_use_maximum_not_sum(gae):
    module, _, _, _ = gae
    data = {"rewards": [0.], "kl": [torch.zeros(10)], "total_lengths": [12],
            "response_lengths": [10], "loss_masks": [torch.ones(10)],
            "metadata": [{"malformed_tool_call_spans": [(2, 4)], "repetition_tool_call_spans": [(2, 4), (6, 8)]}]}
    module.compute_advantages(_repetition_args(), data)
    torch.testing.assert_close(data["advantages"][0][2:4], torch.full((2,), -.25))
    torch.testing.assert_close(data["advantages"][0][6:8], torch.full((2,), -.1))


def test_repetition_budget_caps_many_calls_and_handles_empty_cp_ranks(gae):
    module, _, rank, _ = gae
    rank.size = 4
    mask = torch.ones(11)
    spans = [(0, 1), (1, 2), (2, 3), (5, 6), (6, 7), (10, 11)]
    expected = torch.zeros(11)
    for start, end in spans:
        expected[start:end] = -.1 / len(spans) * 11
    for rank.index in range(4):
        local = module._cp_local_mask_chunks([expected], [17], [11], 4, torch.device("cpu"))[0]
        data = {"rewards": [0.], "kl": [torch.zeros_like(local)], "total_lengths": [17],
                "response_lengths": [11], "loss_masks": [mask],
                "metadata": [{"malformed_tool_call_spans": [], "repetition_tool_call_spans": spans}]}
        module.compute_advantages(_repetition_args(), data)
        torch.testing.assert_close(data["advantages"][0], local)
    assert -expected.mean().item() == pytest.approx(.1)


def test_repetition_rejects_missing_spans_bad_config_and_observation_tokens(gae):
    module, _, _, _ = gae
    data = {"rewards": [0.], "kl": [torch.zeros(3)], "total_lengths": [5],
            "response_lengths": [3], "loss_masks": [torch.tensor([1, 0, 1])],
            "metadata": [{"malformed_tool_call_spans": []}]}
    with pytest.raises(ValueError, match="repetition_tool_call_spans"):
        module.compute_advantages(_repetition_args(), data)
    data["metadata"][0]["repetition_tool_call_spans"] = [(1, 2)]
    with pytest.raises(ValueError, match="assistant tokens"):
        module.compute_advantages(_repetition_args(), data)
    with pytest.raises(ValueError, match="finite"):
        module.compute_advantages(_format_args(reward_repetition_penalty_per_call=float("nan")), data)


def test_repetition_policy_gradient_lowers_only_repeated_call_probability(gae):
    module, ppo, _, _ = gae
    mask = torch.tensor([1, 1, 0, 0, 1, 1])
    data = {"rewards": [0.], "kl": [torch.zeros(6)], "total_lengths": [8], "response_lengths": [6],
            "loss_masks": [mask], "metadata": [{"malformed_tool_call_spans": [],
                                              "repetition_tool_call_spans": [(4, 6)]}]}
    module.compute_advantages(_repetition_args(), data)
    logits = torch.randn(6, 8, requires_grad=True)
    logp = logits.log_softmax(-1)[:, 0]
    loss, _ = ppo.compute_policy_loss(logp.detach()-logp, data["advantages"][0], .2, .2)
    ((loss * mask).sum() / mask.sum()).backward()
    assert torch.all(logits.grad[4:, 0] > 0)
    assert torch.all(logits.grad[:4] == 0)


@pytest.mark.parametrize("task", [-.8, 0., .8])
@pytest.mark.parametrize("cp", [1, 4])
def test_step_tilt_is_bounded_positive_only_and_cp_local(gae, task, cp):
    module, _, rank, _ = gae
    rank.size = cp
    mask = torch.tensor([1, 1, 1, 0, 0, 1, 1, 1, 1, 1, 1])
    expected = torch.full((11,), task)
    expected[1:3] += .02 * 9 / 2 * abs(task)
    assert (expected * mask).sum() == pytest.approx(float((task + .02 * abs(task)) * mask.sum()))
    for rank.index in range(cp):
        local = module._cp_local_mask_chunks([expected], [19], [11], cp, torch.device("cpu"))[0]
        data = {"rewards": [task], "kl": [torch.zeros_like(local)], "total_lengths": [19],
                "response_lengths": [11], "loss_masks": [mask],
                "metadata": [{"step_credit_spans": [(1, 3, 1.)]}]}
        module.compute_advantages(_format_args(reward_format_penalty_per_call=0, reward_step_mode="apply",
                                               rewards_normalization=True), data)
        torch.testing.assert_close(data["advantages"][0], local)
        torch.testing.assert_close(data["returns"][0], torch.full_like(local, task))


@pytest.mark.parametrize("mode", ["off", "shadow", "apply"])
def test_step_signal_preserves_penalties_and_masked_context_in_policy_loss(gae, mode):
    module, ppo, _, _ = gae
    mask = torch.tensor([1, 1, 0, 0, 1, 1, 1])
    meta = {"malformed_tool_call_spans": [], "repetition_tool_call_spans": [(6, 7)],
            "step_credit_spans": [(4, 6, .5)]}
    data = {"rewards": [.8], "kl": [torch.zeros(7)], "total_lengths": [10],
            "response_lengths": [7], "loss_masks": [mask], "metadata": [meta]}
    module.compute_advantages(_repetition_args(reward_step_mode=mode, rewards_normalization=True), data)
    logits = torch.zeros(7, 8, requires_grad=True)
    logp = logits.log_softmax(-1)[:, 0]
    loss, _ = ppo.compute_policy_loss(logp.detach()-logp, data["advantages"][0], .2, .2)
    ((loss * mask).sum() / mask.sum()).backward()
    assert all(logits.grad[2:4, 0] == 0)
    assert logits.grad[6, 0] > 0
    if mode == "apply":
        assert logits.grad[4, 0] < logits.grad[0, 0] < 0
    else:
        assert logits.grad[4, 0] == logits.grad[0, 0]
    torch.testing.assert_close(data["returns"][0], torch.full((7,), .8))


def test_step_tilt_counts_long_bf16_masks_exactly_and_preserves_small_adjustment(gae):
    module, _, _, _ = gae
    n = 16385
    data = {"rewards": [1.], "kl": [torch.zeros(n, dtype=torch.bfloat16)], "total_lengths": [n + 5],
            "response_lengths": [n], "loss_masks": [torch.ones(n, dtype=torch.int8)],
            "metadata": [{"step_credit_spans": [(0, n, .05)]}]}
    module.compute_advantages(_format_args(reward_format_penalty_per_call=0, reward_step_mode="apply",
                                           rewards_normalization=True), data)
    torch.testing.assert_close(data["advantages"][0], torch.full((n,), 1.001))
    torch.testing.assert_close(data["returns"][0], torch.ones(n, dtype=torch.bfloat16))


def test_step_metadata_rejects_observation_or_rejected_call_overlap(gae):
    module, _, _, _ = gae
    for start in (1, 2):
        meta = {"malformed_tool_call_spans": [(2, 3)], "step_credit_spans": [(0, 1, .25), (start, start+1, .25)]}
        data = {"rewards": [.4], "kl": [torch.zeros(4)], "total_lengths": [6],
                "response_lengths": [4], "loss_masks": [torch.tensor([1, 0, 1, 1])], "metadata": [meta]}
        with pytest.raises(ValueError, match="Step spans"):
            module.compute_advantages(_format_args(reward_step_mode="apply", rewards_normalization=True), data)

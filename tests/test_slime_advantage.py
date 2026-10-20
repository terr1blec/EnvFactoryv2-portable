"""CPU tensor checks for the pinned Slime PPO GAE and CP token layout."""

import ast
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
    _functions(ROOT / "slime/slime/utils/ppo_utils.py", {"get_advantages_and_returns_batch", "vanilla_gae", "chunked_gae", "chunked_discounted_returns"}, ppo.__dict__)
    monkeypatch.setitem(sys.modules, "slime.utils.ppo_utils", ppo)
    cp = ModuleType("slime.backends.megatron_utils.cp_utils")
    cp.__dict__.update(mpu=mpu)
    _functions(ROOT / "slime/slime/backends/megatron_utils/cp_utils.py", {"get_logits_and_tokens_offset_with_cp"}, cp.__dict__)
    monkeypatch.setitem(sys.modules, "slime.backends.megatron_utils.cp_utils", cp)
    spec = importlib.util.spec_from_file_location("toolagent_gae_under_test", ROOT / "src/rollout/slime/advantage.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    reductions = []
    monkeypatch.setattr(torch.distributed, "all_reduce", lambda stats, **kwargs: reductions.append(stats.clone()))
    return module, ppo, rank, reductions


@pytest.mark.parametrize("lambd, expected_calls", [(1.0, 1), (0.95, 2)])
def test_gae_matches_pinned_targets_and_centers_only_actions(gae, monkeypatch, lambd, expected_calls):
    module, ppo, rank, reductions = gae
    masks = [torch.tensor([1, 1, 0, 1, 1]), torch.tensor([1, 0, 1])]
    values = [torch.tensor([0.2, 0.1, 0.3, 0.4, 0.2]), torch.tensor([0.3, 0.4, 0.2])]
    kl = [torch.tensor([0.1, 0.2, 0.1, 0.3, 0.2]), torch.tensor([0.1, 0.2, 0.1])]
    original_kl = [item.clone() for item in kl]
    token_rewards = [-0.1 * item for item in kl]
    token_rewards[0][-1] += 1.0
    expected_adv, _ = ppo.get_advantages_and_returns_batch([10, 7], [5, 3], values, token_rewards, 1.0, lambd)
    _, expected_returns = ppo.get_advantages_and_returns_batch([10, 7], [5, 3], values, token_rewards, 1.0, 1.0)
    mean = sum((a * m).sum() for a, m in zip(expected_adv, masks)) / sum(m.sum() for m in masks)
    calls = []
    original = ppo.get_advantages_and_returns_batch

    def counted(*args):
        calls.append(True)
        return original(*args)

    monkeypatch.setattr(ppo, "get_advantages_and_returns_batch", counted)
    data = {"rewards": [1.0, 0.0], "values": values, "kl": kl, "response_lengths": [5, 3], "total_lengths": [10, 7], "loss_masks": masks}
    module.compute_decoupled_gae(SimpleNamespace(kl_coef=0.1, gamma=1.0, lambd=lambd), data)
    assert len(calls) == expected_calls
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

import sys
import types
from importlib import import_module
from types import SimpleNamespace


def test_rollout_behaviour_counters_are_logged_as_means(monkeypatch):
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
    reward_post_process = import_module("src.rollout.slime.reward_post_process")

    def sample(stats):
        return SimpleNamespace(reward={"score": 1.0}, train_metadata={},
                               metadata={"rollout_stats": stats} if stats is not None else {})

    reward_post_process.log_reward_components(
        3, None, [sample({"num_turns": 4, "num_tool_calls": 6}), sample({"num_turns": 2, "num_tool_calls": 2}),
                  sample(None)], {}, 0.0)
    assert logged["rollout/turns"] == 3.0 and logged["rollout/tool_calls"] == 4.0
    assert logged["rollout/parse_failures"] == 0.0

    logged.clear()
    reward_post_process.log_reward_components(4, None, [sample(None)], {}, 0.0)
    assert "rollout/turns" not in logged

"""CPU-only checks of the full-population rollout hook and turn-level actor signal."""
import asyncio
import copy
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import math
import os
import signal
import subprocess
import sys
import time
from types import ModuleType, SimpleNamespace

import numpy as np
import pytest
import yaml

from src.rewards.grade_runtime import compile_grade_fcn
from src.rewards.prefix_features import PrefixWorkerPool, extract_turn_prefix_features
from src.rewards.rgcc_credit import RGCCWorkerPool, compute_rgcc_shapley
from src.rollout.slime import calibrated_gae as cg
from src.tools.tool_manager import get_snapshot_tool_manager
from test_reward_worker import GRADE as PRINT_GRADE
from test_slime_advantage import gae as gae
from test_slime_evaluation_adapter import Manager, Sample, adapter as adapter, args as rollout_args, row
from test_slime_launch_config import ROOT, launch_env as launch_env
from test_snapshot_tool_manager import binding
from test_step_credit import GRADE, desk, prepare


def settings(**kwargs):
    return SimpleNamespace(**dict({
        "calibrated_gae_mode": "apply", "advantage_estimator": "grpo",
        "rewards_normalization": True, "grpo_std_normalization": False,
        "n_samples_per_prompt": 2, "reward_key": "score",
    }, **kwargs))


@pytest.mark.parametrize("key,value", [
    ("calibrated_gae_mode", "unknown"), ("calibrated_gae_lambda", -.1),
    ("calibrated_gae_lambda", 1.01), ("calibrated_gae_model", "ols"),
    ("calibrated_gae_reg", 0.), ("calibrated_gae_reg", math.inf),
    ("calibrated_gae_worker_count", 1.5), ("calibrated_gae_worker_count", 0),
    ("calibrated_gae_worker_count", True), ("calibrated_gae_turn_balance", "linear"),
    ("calibrated_gae_eta", -.1), ("calibrated_gae_eta", math.nan),
    ("calibrated_gae_rgcc_perms", True), ("calibrated_gae_rgcc_perms", 0),
    ("calibrated_gae_rgcc_perms", 2.5), ("calibrated_gae_rgcc_timeout", 0),
    ("calibrated_gae_rgcc_timeout", math.inf),
    ("calibrated_gae_turn_balance_max", .99), ("calibrated_gae_turn_balance_max", math.nan),
    ("reward_step_mode", "apply"), ("reward_step_mode", "shadow"),
    ("advantage_estimator", "ppo"), ("rewards_normalization", False),
    ("normalize_advantages", True), ("use_opd", True), ("grpo_std_normalization", True),
])
def test_invalid_settings(key, value):
    with pytest.raises(ValueError, match=key):
        cg.calibrated_gae_settings(settings(**{key: value}))


def test_late_failure_clean_win_and_repair():
    scale = 7 / 8
    late = cg.compute_turn_gae([.5, .85, .95, 0], .7, scale)
    assert late[-1] == pytest.approx(-.95 * scale)
    assert abs(late[0]) < .25 * abs(-.5 * scale)
    win = cg.compute_turn_gae([.5, .8, .98, 1], .7, scale)
    assert win[-1] > 0
    repair = cg.compute_turn_gae([.5, .9, .1, .95, 1], .7, scale)
    assert repair[2] > 0 > repair[1]
    assert cg.compute_turn_gae([.5, .8, .1, 1], 1, scale)[0] == pytest.approx(.5 * scale)


def feature(p):
    return dict(p_t=p, c_t=1., d_t=1., t_frac=.25, err_rate=0., state_changed=bool(p))


def fit_rows():
    return [dict(feature(.8 if y else .1), prompt_id=i, target=y, b_loo=.45, n_non_term_turns=1)
            for i in range(8) for y in (0., 1.)]


@pytest.mark.parametrize("model", ["logit", "ridge"])
def test_oof_is_prompt_grouped_and_trajectory_balanced(model):
    rows = fit_rows()
    fit = cg.fit_prefix_value_4fold(rows, model=model)
    assert fit["status"] == "ok" and np.shape(fit["coefs"]) == (4, 8)
    assert fit["brier_rel_gain_pct"] > 0 and fit["brier_model"] < fit["brier_loo"]
    assert all(.02 <= v <= .98 for v in fit["oof_preds"])
    changed = copy.deepcopy(rows)
    changed[0]["target"] = 1.
    other = cg.fit_prefix_value_4fold(changed, model=model)
    # Changing a sibling can change other folds, never the held-out prompt.
    assert other["oof_preds"][:2] == fit["oof_preds"][:2]
    assert other["oof_preds"][2:] != fit["oof_preds"][2:]
    duplicated = [dict(rows[0], n_non_term_turns=17)] * 17 + rows[1:]
    balanced = cg.fit_prefix_value_4fold(duplicated, model=model)
    np.testing.assert_allclose(balanced["coefs"], fit["coefs"], atol=1e-10)
    for key in ("brier_loo", "brier_model", "brier_rel_gain_pct"):
        assert balanced[key] == pytest.approx(fit[key])
    # The constant columns should never stand in for a penalized intercept.
    intercept = cg.fit_prefix_value_4fold([dict(r, p_t=.3) for r in rows], model=model, reg=1000)
    assert intercept["oof_preds"] == pytest.approx([.5] * len(rows))


@pytest.mark.parametrize("model", ["logit", "ridge"])
def test_fit_fallback_and_zero_brier_are_finite(model):
    rows = fit_rows()
    assert cg.fit_prefix_value_4fold(rows[:6], model=model)["status"] == "insufficient_prompts"
    for y in (0., 1.):
        fit = cg.fit_prefix_value_4fold([dict(r, target=y) for r in rows], model=model)
        assert fit["status"] == "constant_target"
        json.dumps(fit, allow_nan=False)
    perfect = cg.fit_prefix_value_4fold([dict(r, b_loo=r["target"]) for r in rows], model=model)
    assert perfect["brier_loo"] == 0
    json.dumps(perfect, allow_nan=False)


def sample(group, y, p=.5):
    s = Sample({"_prefix_features": dict(status="ok", features=[feature(p)], has_prefix_signal=True)})
    s.prompt = f"prompt-{group}"
    s.group_index = group
    s.status = Sample.Status.COMPLETED
    s.reward = dict(score=y)
    s.train_metadata = dict(turn_token_spans=[(0, 2), (4, 6)])
    s.response_length = 6
    s.loss_mask = [1, 1, 0, 0, 1, 1]
    return s


@pytest.mark.parametrize("flat", [False, True])
@pytest.mark.parametrize("mode", ["shadow", "apply"])
def test_all_groups_before_filtering_and_removed_siblings(flat, mode):
    # Mixed pairs alone force Y=1-b_loo. Restore all-zero and all-one groups
    # and the correct slope is positive in each held-out fold.
    groups = [[sample(i, y) for y in pair] for i, pair in enumerate(
        [(0, 1)] * 4 + [(1, 1)] * 8 + [(0, 0)] * 8)]
    removed = sample(0, 50)
    removed.remove_sample = True
    groups[0].append(removed)
    groups[0][0].status = Sample.Status.TRUNCATED
    samples = [s for group in groups for s in group]
    cg.process_all_samples(settings(calibrated_gae_mode=mode), samples if flat else groups, object())
    assert all("_prefix_features" not in s.metadata for s in samples)
    assert removed.metadata["calibrated_gae"]["fallback_reason"] == "removed"
    valid = [s for s in samples if not s.remove_sample]
    assert all(s.metadata["calibrated_gae"]["active"] for s in valid)
    assert all(not s.metadata["calibrated_gae"]["final_turn_neg"] for s in valid)
    assert groups[0][0].metadata["calibrated_gae"]["brier_loo"] == pytest.approx(.2)
    if mode == "shadow":
        assert not any("calibrated_gae_spans" in s.train_metadata for s in samples)
    else:
        loss, win = [s.train_metadata["calibrated_gae_spans"] for s in groups[0][:2]]
        high, low = -2 * loss[-1][2], 1 - 2 * win[-1][2]
        assert .98 >= high > low >= .02
        assert win[0][2] == pytest.approx(.5 * low + .7 * win[1][2])
        assert win[-1][2] > 0


def test_repeated_prompts_errors_and_stale_spans_fall_back():
    groups = [[sample(i, 0), sample(i, 1)] for i in range(4)]
    for s in groups[-1]:
        s.prompt = groups[0][0].prompt
    groups[0][1].metadata["_prefix_features"] = {"status": "timeout"}
    groups[1][0].train_metadata["turn_token_spans"] = [(0, 2)]
    groups[1][1].train_metadata["turn_token_spans"].append((6, 7))
    groups[2][0].train_metadata["calibrated_gae_spans"] = [(0, 1, 5.)]
    cg.process_all_samples(settings(), groups)
    reasons = [s.metadata["calibrated_gae"]["fallback_reason"] for group in groups for s in group]
    assert reasons[:4] == ["insufficient_prompts", "timeout", "single_turn", "unaligned"]
    assert all("calibrated_gae_spans" not in s.train_metadata for group in groups for s in group)


@pytest.mark.parametrize("model", ["logit", "ridge"])
def test_k8_held_out_repair_and_late_failure(model):
    groups = [[sample(i, j % 2, j % 2) for j in range(8)] for i in range(12)]
    late, repair, corrupt = groups[0][:3]
    for s, progress in [(late, [1, 1, 1]), (repair, [1, 0, 1])]:
        s.metadata["_prefix_features"]["features"] = [feature(p) for p in progress]
        s.train_metadata["turn_token_spans"] = [(0, 1), (1, 2), (4, 5), (5, 6)]
    corrupt.metadata["_prefix_features"]["features"][0]["p_t"] = math.nan
    cg.process_all_samples(settings(calibrated_gae_model=model, n_samples_per_prompt=8), groups)
    assert corrupt.metadata["calibrated_gae"]["fallback_reason"] == "invalid_prefix"
    assert "calibrated_gae_spans" not in corrupt.train_metadata
    loss = [a for _, _, a in late.train_metadata["calibrated_gae_spans"]]
    win = [a for _, _, a in repair.train_metadata["calibrated_gae_spans"]]
    assert loss[-1] < -.5 and abs(loss[0]) < .15
    assert win[2] > 0 > win[1] and win[-1] > 0
    assert not any(s.metadata["calibrated_gae"]["final_turn_neg"] for g in groups for s in g if s.reward["score"])


def test_no_signal_is_bit_exact_grpo(gae):
    module, _, _, _ = gae
    groups = [[sample(i, 0), sample(i, 1)] for i in range(6)]
    s = groups[0][0]
    s.metadata["_prefix_features"] = dict(status="ok", has_prefix_signal=False, features=[feature(0)])
    groups[0][1].metadata["expected_action_mode"] = "readonly_reply"
    cg.process_all_samples(settings(), groups)
    assert groups[1][0].metadata["calibrated_gae"]["active"]
    for item in groups[0]:
        assert item.metadata["calibrated_gae"]["fallback_reason"] == "no_prefix_signal"
        assert "calibrated_gae_spans" not in item.train_metadata
    data = dict(rewards=[-.5], kl=[torch.zeros(6)], total_lengths=[8], response_lengths=[6],
                loss_masks=[torch.tensor(s.loss_mask)], metadata=[s.train_metadata])
    module.compute_advantages(settings(reward_format_penalty_per_call=0), data)
    assert torch.equal(data["advantages"][0], data["returns"][0])


torch = pytest.importorskip("torch")


@pytest.mark.parametrize("cp_size", [1, 4])
@pytest.mark.parametrize("use_gae", [True, False])
def test_turn_overwrite_balance_then_local_clamps(gae, cp_size, use_gae):
    module, _, rank, _ = gae
    rank.size = cp_size
    mask = torch.ones(28)
    mask[1:3] = 0
    spans = [(0, 1), (3, 28)]
    weights = cg.compute_turn_balance_weights(spans, 2.)
    assert weights[0] == (0, 1, 2.) and weights[1][2] == pytest.approx(26 / 30)
    uncapped = cg.compute_turn_balance_weights(spans, 10.)
    assert sum((e - s) * w for s, e, w in uncapped) == pytest.approx(26.)
    args = settings(calibrated_gae_mode="apply" if use_gae else "off", calibrated_gae_turn_balance="sqrt",
                    reward_format_penalty_per_call=.05, reward_repetition_penalty_per_call=.02)
    meta = dict(turn_token_spans=spans, malformed_tool_call_spans=[(7, 9)], repetition_tool_call_spans=[(25, 27)],
                calibrated_gae_spans=[(0, 1, -.6), (3, 28, .4)])
    expected = torch.full((28,), .25)
    expected[0] = (-.6 if use_gae else .25) * 2
    expected[3:] = (.4 if use_gae else .25) * 26 / 30
    expected[7:9] = -.65
    expected[25:27] = -.26
    for rank.index in range(cp_size):
        local = module._cp_local_mask_chunks([expected], [32], [28], cp_size, mask.device)[0]
        data = dict(rewards=[.25], kl=[torch.zeros_like(local)], response_lengths=[28],
                    total_lengths=[32], loss_masks=[mask], metadata=[meta])
        module.compute_advantages(args, data)
        torch.testing.assert_close(data["advantages"][0], local)
        assert torch.equal(data["returns"][0], torch.full_like(local, .25))
        assert data["advantages"][0] is not data["returns"][0]


def test_masked_turn_rejected(gae):
    module, _, _, _ = gae
    data = dict(rewards=[.5], kl=[torch.zeros(3)], response_lengths=[3], total_lengths=[4],
                loss_masks=[torch.tensor([1, 0, 1])], metadata=[dict(calibrated_gae_spans=[(0, 2, .8)])])
    with pytest.raises(ValueError, match="generated assistant"):
        module.compute_advantages(settings(reward_format_penalty_per_call=0), data)


def prefix_payload():
    _, inputs = prepare([("write", desk(True), "{}"), ("bad", None, "Error: refused"),
                         ("read", desk(True, True, damage=True, forbidden=True), "{}")])
    inputs.pop("expected")
    return dict(inputs, turn_call_counts=[2, 0, 1, 0], max_turns=3)


def test_turn_boundary_features_include_failures_and_malformed_turns():
    payload = prefix_payload()
    evaluated = []
    grade = compile_grade_fcn(GRADE)

    def observe(events, initial, world):
        evaluated.append(len(events))
        return grade.evaluate(events, initial, world)

    got = extract_turn_prefix_features(SimpleNamespace(evaluate=observe), **payload)
    assert evaluated == [0, 2, 2, 3]
    assert got["completed"] is True and got["initial_potential"] == 0.
    assert got["status"] == "ok" and got["has_prefix_signal"]
    a, b, c = got["features"]
    assert a == dict(p_t=.25, c_t=1., d_t=1., t_frac=1/3, err_rate=.5, state_changed=True)
    assert b == dict(a, t_frac=2/3)
    assert c == dict(p_t=1., c_t=0., d_t=0., t_frac=1., err_rate=1/3, state_changed=True)
    payload["final"] = {}
    assert extract_turn_prefix_features(grade, **payload)["status"] == "state_mismatch"
    payload["trajectory"].pop()
    assert extract_turn_prefix_features(grade, **payload) == dict(got, completed=False)
    payload["updates"][0] = ("unknown", {})
    assert extract_turn_prefix_features(grade, **payload)["status"] == "invalid_update"
    payload["turn_call_counts"] = [1, 0]
    assert extract_turn_prefix_features(grade, **payload)["status"] == "unaligned"


def test_worker_reuse_timeout_crash_bad_protocol_and_cleanup():
    pool = PrefixWorkerPool(1)
    request = dict(prefix_payload(), code="print('noise')\n" + GRADE)
    expected = extract_turn_prefix_features(compile_grade_fcn(GRADE), **prefix_payload())
    workers = []
    try:
        assert pool.run(request) == expected
        workers.append(pool._workers[0])
        assert pool.run(request) == expected and pool._workers[0] is workers[-1]
        for code, status in [("while True: pass", "timeout"), ("import os; os._exit(7)", "worker_error"),
                             ("import os; os.write(1, b'bad json\\n')", "worker_error")]:
            start = time.monotonic()
            limit = .15 if status == "timeout" else 5
            assert pool.run(dict(request, code=code), deadline=start + limit) == {"status": status}
            assert time.monotonic() - start < limit + 1
            assert workers[-1].poll() is not None
            assert pool.run(request) == expected
            workers.append(pool._workers[0])
        assert pool.run(request, deadline=0) == {"status": "timeout"}
        assert pool._workers[0] is workers[-1]
        workers[-1].kill()
        workers[-1].wait()
        assert pool.run(request) == expected
        workers.append(pool._workers[0])
    finally:
        pool.close()
    assert all(p.poll() is not None and p.stdin.closed and p.stdout.closed for p in workers)


def test_concurrent_worker_pool():
    pool = PrefixWorkerPool(2)
    requests = [dict(prefix_payload(), code=GRADE, max_turns=i) for i in range(1, 13)]
    try:
        with ThreadPoolExecutor(6) as executor:
            results = list(executor.map(pool.run, requests))
        assert [r["features"][0]["t_frac"] for r in results] == [1/i for i in range(1, 13)]
    finally:
        pool.close()


def load_hook(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"src/rollout/slime/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("truncated,fail_prefix", [(False, False), (True, False), (False, True)])
async def test_real_generation_reward_trace_and_independent_prefix_failure(adapter, monkeypatch, truncated, fail_prefix):
    manager = Manager()
    manager.get_config = lambda cid: copy.deepcopy(manager.clients[cid])
    monkeypatch.setattr(adapter, "get_snapshot_tool_manager", lambda envs: manager)
    fn = "<function=test_add><parameter=amount>1</parameter></function>"
    turns = [f"<tool_call>{fn}{fn}</tool_call>", "<tool_call>broken</tool_call>", "done"]
    outputs = iter(turns)

    async def post(*unused, **kwargs):
        text = next(outputs)
        finish = "length" if truncated and text == "done" else "stop"
        return dict(text=text, meta_info=dict(finish_reason={"type": finish},
                    output_token_logprobs=[(-.1, ord(c), None) for c in text]))

    monkeypatch.setattr(adapter, "post", post)
    args = rollout_args(False)
    args.calibrated_gae_mode = "shadow"
    args.calibrated_gae_worker_count = 1
    args.stop_on_malformed_tool_calls = False
    args.rollout_max_response_len = 512
    sample = Sample(dict(row(), grade_fcn=PRINT_GRADE.replace("== 1", "== 2")))
    await adapter.generate(args, sample, {})
    assert sample.status is (Sample.Status.TRUNCATED if truncated else Sample.Status.COMPLETED)
    spans = sample.train_metadata["turn_token_spans"]
    assert [sample.response[s:e] for s, e in spans] == turns
    assert sum(e - s for s, e in spans) == sum(sample.loss_mask)
    assert all(all(sample.loss_mask[s:e]) for s, e in spans)
    assert sample._step_trace.turn_call_counts == [2, 0, 0]
    module = load_hook("reward")
    executor, pool = module._prefix_workers(1)
    if fail_prefix:
        def timeout(*args, **kwargs):
            raise asyncio.TimeoutError
        monkeypatch.setattr(pool, "run", timeout)
    try:
        result = await module.reward(args, sample)
    finally:
        executor.shutdown()
        pool.close()
    assert not sample.remove_sample and not hasattr(sample, "_step_trace")
    assert result["score"] == pytest.approx(0 if truncated else 1.3)
    assert result["success"] == (0 if truncated else 1)
    assert sample.metadata["calibrated_gae_prefix_seconds"] >= 0
    prefix = sample.metadata["_prefix_features"]
    if fail_prefix:
        assert prefix == {"status": "timeout"}
    else:
        assert prefix["status"] == "ok" and prefix["has_prefix_signal"]
        assert [f["p_t"] for f in prefix["features"]] == [1., 1.]


def test_metrics_exclude_removed_and_missing_fit(monkeypatch):
    logged = {}
    observability = ModuleType("slime.observability")
    observability.logging_utils = SimpleNamespace(log=lambda args, metrics, step_key: logged.update(metrics))
    monkeypatch.setitem(sys.modules, "slime.observability", observability)
    monkeypatch.setitem(sys.modules, "slime.observability.metric_utils",
                        SimpleNamespace(compute_rollout_step=lambda args, i: i))
    monkeypatch.setitem(sys.modules, "slime.utils.types", SimpleNamespace(Sample=Sample))
    module = load_hook("reward_post_process")
    samples = [sample(0, 1), sample(0, 0), sample(0, 0)]
    samples[-1].remove_sample = True
    for s, elapsed in zip(samples, [.1, .2, 5.], strict=True):
        s.metadata = dict(calibrated_gae_prefix_seconds=elapsed,
                          calibrated_gae=dict(active=False, fallback_reason="timeout"))
    samples[0].metadata["calibrated_gae"] = dict(status="ok", active=True, final_turn_neg=True,
                                                brier_loo=.25, brier_model=.2, brier_rel_gain_pct=20.)
    module.log_reward_components(1, settings(), samples, {}, 0.)
    assert {k.removeprefix("rollout/gae_"): v for k, v in logged.items() if k.startswith("rollout/gae_")} == {
        "active_fraction": .5, "fallback_fraction": .5, "brier_loo": .25, "brier_model": .2,
        "brier_rel_gain_pct": 20., "prefix_seconds_p95": .2, "final_turn_neg_count": 1,
    }
    for s, evals in zip(samples, (4, 8, 100), strict=True):
        s.metadata["calibrated_gae"] = dict(status="ok", active=True, rgcc_evals=evals)
    module.log_reward_components(1, settings(), samples, {}, 0.)
    assert logged["rollout/gae_rgcc_evals_mean"] == 6


@pytest.mark.parametrize("mode,step", [("off", "off"), ("shadow", "off"), ("apply", "off"), ("apply", "apply")])
def test_common_preflight_and_hook_registration(launch_env, mode, step):
    env, project = launch_env
    cfg = yaml.safe_load((ROOT / "configs/slime/slime_config.yaml").read_text())
    cfg.update(calibrated_gae_mode=mode, reward_step_mode=step, eval_dataset="bfcl_v3")
    (project / "configs/slime.yaml").write_text(yaml.safe_dump(cfg))
    # Exercise the real bash launcher and validation; replace only Slime's
    # GPU-dependent parser and recovery import in this temporary checkout.
    for package in ("slime", "slime/utils", "slime/ray"):
        (project / package).mkdir(exist_ok=True)
        (project / package / "__init__.py").touch()
    (project / "slime/ray/training_recovery.py").write_text("def training_recovery_enabled(args): return False\n")
    (project / "slime/utils/arguments.py").write_text("""
import argparse, yaml
def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument('--custom-config-path')
    parser.add_argument('--rollout-all-samples-process-path')
    parser.add_argument('--advantage-estimator')
    parser.add_argument('--disable-grpo-std-normalization', dest='grpo_std_normalization', action='store_false')
    args, _ = parser.parse_known_args()
    args.rewards_normalization = True
    with open(args.custom_config_path) as f:
        vars(args).update(yaml.safe_load(f))
    return args
""")
    env.update(TOOLAGENT_PREFLIGHT_ONLY="1", PYTHONPATH=str(ROOT), EXPERIMENT_NAME="gae-test")
    result = subprocess.run(["bash", str(ROOT / "scripts/slime/run_grpo.sh")], env=env,
                            capture_output=True, text=True)
    if step == "apply":
        assert result.returncode != 0 and "ValueError: calibrated_gae_mode=apply requires reward_step_mode=off" in result.stderr
        return
    assert result.returncode == 0, result.stderr
    line = next(line for line in result.stdout.splitlines() if line.startswith("SLIME_PREFLIGHT "))
    parsed = json.loads(line.split(" ", 1)[1])
    for key, value in cfg.items():
        if key.startswith("calibrated_gae_"):
            assert parsed[key] == value
    assert parsed["grpo_std_normalization"] is False
    assert parsed["rollout_all_samples_process_path"] == (
        None if mode == "off" else "src.rollout.slime.calibrated_gae.process_all_samples"
    )


def test_logit_normalizes_non_binary_reward_scale():
    """Review P1: success bonus (target=1.3) must not cause logit intercept divergence."""
    rows = []
    for p in range(8):
        for j in range(8):
            y = 0.0 if j == 0 else 1.3
            b_loo = (7 * 1.3 - y) / 7.0
            rows.append(dict(
                prompt_id=f"p{p}", target=y, b_loo=b_loo, n_non_term_turns=2,
                p_t=0.2 if j == 0 else 0.9, c_t=0.0 if j == 0 else 1.0,
                d_t=1.0, t_frac=0.2, err_rate=0.0,
            ))
            rows.append(dict(
                prompt_id=f"p{p}", target=y, b_loo=b_loo, n_non_term_turns=2,
                p_t=0.1 if j == 0 else 0.95, c_t=0.0 if j == 0 else 1.0,
                d_t=1.0, t_frac=0.4, err_rate=0.0,
            ))
    fit = cg.fit_prefix_value_4fold(rows, model="logit", reg=1.0)
    assert fit["status"] == "ok"
    assert all(abs(beta[0]) < 20.0 for beta in fit["coefs"])
    fail_preds = [pred for row, pred in zip(rows, fit["oof_preds"]) if row["target"] == 0.0]
    win_preds = [pred for row, pred in zip(rows, fit["oof_preds"]) if row["target"] == 1.3]
    assert max(win_preds) > 1.05
    assert min(win_preds) > max(fail_preds) + 0.3


def test_turn_balance_rejects_reward_step_mode_apply():
    """Review P2: sqrt turn balancing must reject stacking with evidence_tilt."""
    args = SimpleNamespace(
        calibrated_gae_turn_balance="sqrt",
        calibrated_gae_turn_balance_max=2.0,
        reward_step_mode="apply",
    )
    with pytest.raises(ValueError, match="reward_step_mode=off"):
        cg.turn_balance_settings(args)


def test_prefix_worker_pool_isolates_interpreter_state():
    """Review P2: process-wide mutations (decimal precision) must not leak across requests."""
    mutator_code = '''
import decimal
CONSTRAINTS = []
SUBGOALS = [{"id": "s1", "description": "s1"}]
def evaluate(trajectory, initial_state, final_state):
    decimal.getcontext().prec = 2
    return {"constraints": [], "subgoals": [{"id": "s1", "passed": True, "evidence": {}}]}
'''
    observer_code = '''
import decimal
CONSTRAINTS = []
SUBGOALS = [{"id": "s1", "description": "s1"}]
def evaluate(trajectory, initial_state, final_state):
    ok = decimal.getcontext().prec == 28
    return {"constraints": [], "subgoals": [{"id": "s1", "passed": ok, "evidence": {}}]}
'''
    pool = PrefixWorkerPool(worker_count=1)
    try:
        base = dict(
            initial={"e": {"v": 0}}, final={"e": {"v": 1}},
            trajectory=[
                {"role": "assistant", "tools": [{"name": "e_set", "arguments": "{}"}]},
                {"role": "tool", "tools": [{"name": "e_set", "result": "ok"}]},
                {"role": "assistant", "content": "done"},
            ],
            updates=[("e", {"v": 1})], turn_call_counts=[1, 0], max_turns=10,
        )
        r1 = pool.run(dict(base, code=mutator_code))
        r2 = pool.run(dict(base, code=observer_code))
        assert r1["status"] == "ok"
        assert r2["status"] == "ok"
        assert r2["features"][0]["p_t"] == pytest.approx(1.0)
    finally:
        pool.close()


@pytest.mark.parametrize("arm", ["calibrated_gae", "vppo_anchor", "rgcc"])
def test_common_preflight_respects_custom_config_env(launch_env, arm):
    """Each standalone arm via CUSTOM_CONFIG registers the hook and correct RM mode."""
    env, project = launch_env
    override = project / "configs/arm_c.yaml"
    cfg = yaml.safe_load((ROOT / f"configs/slime/slime_config_{arm}.yaml").read_text())
    cfg["eval_dataset"] = "bfcl_v3"
    override.write_text(yaml.safe_dump(cfg))
    for package in ("slime", "slime/utils", "slime/ray"):
        (project / package).mkdir(exist_ok=True)
        (project / package / "__init__.py").touch()
    (project / "slime/ray/training_recovery.py").write_text("def training_recovery_enabled(args): return False\n")
    (project / "slime/utils/arguments.py").write_text("""
import argparse, yaml
def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument('--custom-config-path', action='append', default=[])
    parser.add_argument('--group-rm', action='store_true')
    parser.add_argument('--rollout-all-samples-process-path')
    parser.add_argument('--advantage-estimator')
    parser.add_argument('--disable-grpo-std-normalization', dest='grpo_std_normalization', action='store_false')
    args, _ = parser.parse_known_args()
    args.rewards_normalization = True
    with open(args.custom_config_path[-1]) as f:
        vars(args).update(yaml.safe_load(f))
    return args
""")
    env.update(
        TOOLAGENT_PREFLIGHT_ONLY="1", PYTHONPATH=str(ROOT),
        EXPERIMENT_NAME="gae-override", CUSTOM_CONFIG=str(override),
    )
    result = subprocess.run(
        ["bash", str(ROOT / "scripts/slime/run_grpo.sh")],
        env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    line = next(line for line in result.stdout.splitlines() if line.startswith("SLIME_PREFLIGHT "))
    parsed = json.loads(line.split(" ", 1)[1])
    assert parsed["calibrated_gae_mode"] == "apply"
    assert parsed["rollout_all_samples_process_path"] == "src.rollout.slime.calibrated_gae.process_all_samples"
    assert parsed["group_rm"] is False
    if arm != "calibrated_gae":
        assert parsed["calibrated_gae_model"] == arm
        assert parsed["calibrated_gae_worker_count"] == (8 if arm == "rgcc" else 4)
        assert parsed["calibrated_gae_eta"] == (1. if arm == "rgcc" else .5)
        assert parsed["calibrated_gae_rgcc_perms"] == 16
        assert parsed["calibrated_gae_rgcc_timeout"] == 45.
        assert parsed["calibrated_gae_turn_balance"] == "off"
        assert cfg["reward_key"] == "success"


def test_first_batch_replay_validates_calibrated_gae_config(tmp_path):
    """Review P2: replay_first_batch must reject pre-GAE archives when Calibrated GAE is enabled."""
    from src.rollout.slime.replay_first_batch import _sha256, _validate_configuration

    data = tmp_path / "train.jsonl"
    data.write_text("{}\n")
    launch = {"dataset_sha256": _sha256(data)}
    journal = {
        "configuration": {"reward_key": "success"},
        "resume_configuration": {"load": "/ckpt", "ckpt_step": None},
        "checkpoint_step": None,
    }
    args = SimpleNamespace(
        prompt_data=str(data), load="/ckpt", start_rollout_id=0, reward_key="success",
        advantage_estimator="grpo", rewards_normalization=True, grpo_std_normalization=False,
        normalize_advantages=False, use_opd=False, reward_step_mode="off",
        calibrated_gae_mode="apply", calibrated_gae_lambda=0.7, calibrated_gae_model="logit",
        calibrated_gae_reg=1.0, calibrated_gae_turn_balance="off", calibrated_gae_turn_balance_max=2.0,
        calibrated_gae_worker_count=4,
    )
    with pytest.raises(ValueError, match="calibrated_gae_mode"):
        _validate_configuration(args, launch, journal)
    for model in ("vppo_anchor", "rgcc"):
        args.calibrated_gae_model = model
        args.calibrated_gae_eta = .5
        args.calibrated_gae_rgcc_perms = 16
        args.rollout_all_samples_process_path = "src.rollout.slime.calibrated_gae.process_all_samples"
        config = journal["configuration"] = vars(args).copy()
        _validate_configuration(args, launch, journal)
        for key in ("calibrated_gae_eta", "calibrated_gae_rgcc_perms"):
            saved = config.pop(key)
            with pytest.raises(ValueError, match=key):
                _validate_configuration(args, launch, journal)
            config[key] = saved


def test_nonzero_initial_potential_and_opening_error():
    grade, inputs = prepare([("read", None, "{}")], initial=desk(True))
    inputs.pop("expected")
    inputs.update(turn_call_counts=[1, 0], max_turns=2)
    result = extract_turn_prefix_features(grade, **inputs)
    assert result["initial_potential"] == .25
    assert result["features"][0]["p_t"] == .75
    opening_error = SimpleNamespace(evaluate=lambda events, *_: SimpleNamespace(error=not events))
    assert extract_turn_prefix_features(opening_error, **inputs) == {"status": "prefix_error"}


@pytest.mark.parametrize("lam", [0., .3])
def test_vppo_tool_mass_and_final_anchor(lam):
    features = [feature(.75), dict(feature(.9), c_t=0.), feature(1.)]
    spans = [(0, 2), (3, 8), (9, 10), (12, 32)]
    base = .125
    advantages = cg.compute_vppo_anchor_advantages(features, .25, spans, base, lam=lam)
    credits = [.5 + lam * (-.75 + lam), -.75 + lam, 1.]
    mean = (2 * credits[0] + 5 * credits[1] + credits[2]) / 8
    assert advantages[:-1] == pytest.approx([base + .5 * (c - mean) for c in credits])
    assert sum((e - s) * a for (s, e), a in zip(spans[:-1], advantages[:-1], strict=True)) == pytest.approx(8 * base)
    assert advantages[-1] == base
    assert cg.compute_vppo_anchor_advantages(features[:1], .25, spans[:2], base) == [base, base]


def test_rgcc_centers_delivery_together_with_tools():
    spans = [(0, 2), (4, 5), (6, 13)]
    phi = [.5, -.25, .75]
    advantages = cg.compute_rgcc_residual_advantages(phi, spans, -.5, eta=.5)
    assert advantages == pytest.approx([-.55, -.925, -.425])
    assert sum((e - s) * a for (s, e), a in zip(spans, advantages, strict=True)) == pytest.approx(-5.)


def residual_sample(y, model):
    s = sample(0, y)
    s.train_metadata["turn_token_spans"] = [(0, 1), (1, 2), (4, 6)]
    if model == "rgcc":
        s.metadata = {"_rgcc_credit": dict(status="ok", shapley_shaped=[.5, 0., .25], evals=7)}
    else:
        s.metadata["_prefix_features"].update(initial_potential=.25, features=[feature(1.), feature(1.)])
    return s


@pytest.mark.parametrize("model", ["vppo_anchor", "rgcc"])
@pytest.mark.parametrize("cp_size", [1, 4])
def test_residual_turn_credit_to_actor(gae, model, cp_size):
    module, _, rank, _ = gae
    rank.size = cp_size
    args = settings(calibrated_gae_model=model, reward_format_penalty_per_call=0)
    assert cg.credit_extra_settings(args) == ((.5 if model == "vppo_anchor" else 1.), 16, 45.)
    assert cg.credit_extra_settings(settings(calibrated_gae_model=model, calibrated_gae_eta=0))[0] == 0.
    win, loss, removed = [residual_sample(y, model) for y in (1., 0., 9.)]
    removed.remove_sample = True
    cg.process_all_samples(args, [win, loss, removed])
    assert removed.metadata["calibrated_gae"]["fallback_reason"] == "removed"
    for s, base in ((win, .5), (loss, -.5)):
        assert "_rgcc_credit" not in s.metadata and "_prefix_features" not in s.metadata
        summary = s.metadata["calibrated_gae"]
        assert summary["active"] and summary["model"] == model and not summary["final_turn_neg"]
        if model == "rgcc":
            assert summary["rgcc_evals"] == 7
        mask = torch.tensor(s.loss_mask)
        delta = .25 if model == "rgcc" else .1875
        expected = torch.tensor([base + delta, base - delta, base, base, base, base])
        for rank.index in range(cp_size):
            local = module._cp_local_mask_chunks([expected], [8], [6], cp_size, mask.device)[0]
            data = dict(rewards=[base], kl=[torch.zeros_like(local)], response_lengths=[6],
                        total_lengths=[8], loss_masks=[mask], metadata=[s.train_metadata])
            module.compute_advantages(args, data)
            torch.testing.assert_close(data["advantages"][0], local)
            assert torch.equal(data["returns"][0], torch.full_like(local, base))


@pytest.mark.parametrize("model", ["vppo_anchor", "rgcc"])
def test_residual_flat_groups_shadow_and_invalid_credit(gae, model):
    module, _, _, _ = gae
    args = settings(calibrated_gae_model=model, reward_format_penalty_per_call=0)
    flat = [residual_sample(1., model) for _ in range(2)]
    for s in flat:
        s.train_metadata["calibrated_gae_spans"] = [(0, 1, 9.)]
    cg.process_all_samples(args, flat)
    for s in flat:
        assert s.metadata["calibrated_gae"]["fallback_reason"] == "flat_group"
        assert "calibrated_gae_spans" not in s.train_metadata
        data = dict(rewards=[0.], kl=[torch.zeros(6)], response_lengths=[6], total_lengths=[8],
                    loss_masks=[torch.tensor(s.loss_mask)], metadata=[s.train_metadata])
        module.compute_advantages(args, data)
        assert not data["advantages"][0].count_nonzero()
    pair = [residual_sample(y, model) for y in (0., 1.)]
    cg.process_all_samples(settings(calibrated_gae_mode="shadow", calibrated_gae_model=model), pair)
    assert all(s.metadata["calibrated_gae"]["active"] and "calibrated_gae_spans" not in s.train_metadata for s in pair)
    a, b, c = [residual_sample(y, model) for y in (1., 0., 1.)]
    if model == "vppo_anchor":
        a.metadata["expected_action_mode"] = "readonly_reply"
        b.metadata["_prefix_features"]["has_prefix_signal"] = False
        c = sample(0, 1.)
        reasons = ["no_prefix_signal", "no_prefix_signal", "too_few_tool_turns"]
    else:
        a.metadata["_rgcc_credit"] = {"status": "parity_mismatch"}
        b.metadata["_rgcc_credit"]["shapley_shaped"] = [0.] * 3
        c.metadata["_rgcc_credit"]["shapley_shaped"] = [1.]
        reasons = ["parity_mismatch", "no_rgcc_signal", "unaligned"]
    cg.process_all_samples(args, [[a, b, c]])
    assert [s.metadata["calibrated_gae"]["fallback_reason"] for s in (a, b, c)] == reasons
    assert all("calibrated_gae_spans" not in s.train_metadata for s in (a, b, c))


RGCC_GRADE = '''
_gg_delivery = [{"check": "facts", "assertion": "ids", "key": "id",
                 "fields": {"id": "id"}, "expected": [{"id": "ORD-11"}]}]
# --- End of host-provided definitions ---
CONSTRAINTS = []
SUBGOALS = [{"id": "open", "description": "opened"}, {"id": "goal", "description": "counter"}]
def evaluate(trajectory, initial_state, final_state):
    count = final_state["Desk"]["count"]
    return {"constraints": [], "subgoals": [
        {"id": "open", "passed": count >= 1, "evidence": {}},
        {"id": "goal", "passed": count == 4, "evidence": {}},
    ]}
'''


@pytest.fixture
def rgcc_request(tmp_path):
    env = binding(tmp_path / "Desk.py")
    call = dict(name="desk_increment", arguments='{"amount": 1}')
    result = dict(name="desk_increment", result="replay, not recorded state")
    return dict(code=RGCC_GRADE, envs={"Desk": env}, initial={"Desk": {"count": 1}},
                trajectory=[dict(role="assistant", tools=[call, call]), dict(role="tool", tools=[result, result]),
                            dict(role="assistant", tools=[call]), dict(role="tool", tools=[result]),
                            dict(role="assistant", content="ORD-11")],
                turn_call_counts=[2, 0, 1, 0], perms=16, seed=17, expected_success=1., expected_shaped=1.)


def test_rgcc_snapshot_shapley_and_alignment(rgcc_request):
    inputs = rgcc_request.copy()
    grade = compile_grade_fcn(inputs.pop("code"))
    manager = get_snapshot_tool_manager(inputs.pop("envs"))

    def run(**overrides):
        return compute_rgcc_shapley(grade, manager, **dict(inputs, **overrides))

    result = run()
    assert result["completed"] and result["status"] == "ok" and result == run()
    phi = result["shapley_shaped"]
    assert len(phi) == 4 and phi[0] > 0 and phi[1] == 0 and phi[2] > 0 and phi[3] > 0
    assert result["v_empty"] == .333333 and result["v_full"] == 1.
    assert sum(phi) == pytest.approx(result["v_full"] - result["v_empty"], abs=1e-14)
    assert run(perms=1)["evals"] == 5  # Empty and four prefixes, no LOO.
    assert run(expected_success=0.) == {"status": "parity_mismatch"}
    assert run(expected_shaped=.8) == {"status": "parity_mismatch"}
    assert run(turn_call_counts=[3]) == {"status": "single_turn"}
    for counts in ([2, 0], [2, 1], [4, -1, 0]):
        assert run(turn_call_counts=counts) == {"status": "unaligned"}
    truncated = run(trajectory=inputs["trajectory"][:-1], turn_call_counts=[2, 0, 1],
                    expected_success=0., expected_shaped=.666667)
    assert truncated["status"] == "ok" and not truncated["completed"]
    assert truncated["shapley_shaped"][-1] > 0
    for bad_count in (4, 2):
        grade = compile_grade_fcn(RGCC_GRADE.replace('    return {', f'    assert count != {bad_count}\n    return {{'))
        assert run() == {"status": "grader_error"}
    assert not manager._clients and inputs["initial"] == {"Desk": {"count": 1}}


def test_rgcc_pool_isolation_timeout_crash_recovery(rgcc_request, tmp_path, monkeypatch):
    killed = []
    killpg = os.killpg

    def observe_kill(pid, sig):
        killed.append((pid, sig))
        killpg(pid, sig)

    monkeypatch.setattr(os, "killpg", observe_kill)
    request = dict(rgcc_request, toolagent_root=str(tmp_path))
    request["envs"]["Desk"]["path"] = "Desk.py"
    pool = RGCCWorkerPool(1)
    try:
        def run(prefix, deadline=None):
            return pool.run(dict(request, code=prefix + "\n" + RGCC_GRADE), deadline=deadline)

        expected = run("import decimal; decimal.getcontext().prec = 2")
        assert expected["status"] == "ok"
        worker = pool._workers[0]
        assert run("import decimal; assert decimal.getcontext().prec == 28") == expected
        assert pool._workers[0] is worker
        assert pool.run(dict(request, expected_success=0.)) == {"status": "parity_mismatch"}
        for code, status, budget in [("while True: pass", "timeout", .25),
                                     ("import os; os._exit(7)", "worker_error", 5.)]:
            start = time.monotonic()
            assert run(code, start + budget) == {"status": status}
            assert time.monotonic() - start < budget + 1
            assert (worker.pid, signal.SIGKILL) in killed
            assert worker.poll() is not None and worker.stdin.closed and worker.stdout.closed
            assert pool.run(request) == expected
            assert pool._workers[0] is not worker
            worker = pool._workers[0]
    finally:
        pool.close()
    assert worker.poll() is not None
    assert (worker.pid, signal.SIGKILL) in killed


async def test_rgcc_live_group_gating_and_independent_failure(monkeypatch, rgcc_request):
    """RGCC defers replay to process_all_samples (zero rollout-selection bias), skips flat groups, and falls back on parity/timeout."""
    monkeypatch.setitem(sys.modules, "slime.utils.types", SimpleNamespace(Sample=Sample))
    module = load_hook("reward")
    args = settings(group_rm=False, reward_key="success", calibrated_gae_model="rgcc",
                    calibrated_gae_worker_count=1, calibrated_gae_rgcc_perms=3)

    def attempt(index, reply, group_index=0):
        trajectory = copy.deepcopy(rgcc_request["trajectory"])
        trajectory[-1]["content"] = reply
        s = Sample(dict(grade_fcn=RGCC_GRADE, initial_state=rgcc_request["initial"],
                        rollout_state={"Desk": {"count": 4}}, envs=rgcc_request["envs"],
                        executed_trajectory=trajectory, task_id="counter"))
        s.index, s.group_index, s.response = index, group_index, reply
        s.status = Sample.Status.COMPLETED
        s._step_trace = SimpleNamespace(error=None, turn_call_counts=[2, 0, 1, 0])
        s.train_metadata = dict(turn_token_spans=[(0, 1), (1, 2), (2, 3), (3, 4)])
        return s

    pool = cg._rgcc_pool(1)
    try:
        # Flat group: reward stashes payload without launching worker; process_all_samples skips replay.
        flat = [attempt(i, "ORD-11", group_index=0) for i in range(2)]
        for s in flat:
            s.reward = await module.reward(args, s)
            assert s.reward["success"] == 1. and hasattr(s, "_rgcc_payload")
        assert pool._workers == [None]
        cg.process_all_samples(args, [flat])
        assert all(s.metadata["calibrated_gae"]["fallback_reason"] == "flat_group" for s in flat)
        assert all(not hasattr(s, "_rgcc_payload") for s in flat)
        assert pool._workers == [None]

        # Mixed group: reward stays fast; process_all_samples runs RGCC after group selection.
        pair = [attempt(0, "ORD-11", group_index=1), attempt(1, "not delivered", group_index=1)]
        for s in pair:
            s.reward = await module.reward(args, s)
            assert not s.remove_sample and not hasattr(s, "_step_trace")
            assert hasattr(s, "_rgcc_payload")
            assert "_prefix_features" not in s.metadata
        cg.process_all_samples(args, [pair])
        assert all(s.metadata["calibrated_gae"]["active"] for s in pair)
        assert all(s.metadata["calibrated_gae"]["rgcc_evals"] <= 2 + 3 * 3 for s in pair)
        assert pair[0].train_metadata["calibrated_gae_spans"][-1][-1] > .5

        # Parity mismatch: sample stays valid for terminal reward, falls back cleanly on RGCC.
        mismatch_win = attempt(0, "ORD-11", group_index=2)
        mismatch_fail = attempt(1, "ORD-11", group_index=2)
        mismatch_fail.metadata["rollout_state"]["Desk"]["count"] = 3
        mismatch_win.reward = await module.reward(args, mismatch_win)
        mismatch_fail.reward = await module.reward(args, mismatch_fail)
        assert not mismatch_fail.remove_sample and mismatch_fail.reward["graded"] and not mismatch_fail.reward["success"]
        cg.process_all_samples(args, [[mismatch_win, mismatch_fail]])
        assert mismatch_fail.metadata["calibrated_gae"]["fallback_reason"] == "parity_mismatch"

        # Worker timeout / error inside deferred batch falls back cleanly without breaking terminal reward.
        def timeout(payload, *, deadline):
            assert 10 < deadline - time.monotonic() <= 45
            return {"status": "timeout"}

        monkeypatch.setattr(pool, "run", timeout)
        t_pair = [attempt(0, "ORD-11", group_index=3), attempt(1, "not delivered", group_index=3)]
        for s in t_pair:
            s.reward = await module.reward(args, s)
        cg.process_all_samples(args, [t_pair])
        assert all(s.metadata["calibrated_gae"]["fallback_reason"] == "timeout" for s in t_pair)
    finally:
        pool.close()
        cg._rgcc_pool.cache_clear()


def test_rgcc_matches_terminal_reply_semantics_and_host_rejection(rgcc_request):
    """Review P1/P2: non-delivery graders must not award credit to FINAL_REPLY; unknown tools keep host rejection."""
    from src.rewards.rgcc_credit import compute_rgcc_shapley
    from src.tools.tool_manager import get_snapshot_tool_manager

    no_delivery_code = '''
CONSTRAINTS = []
SUBGOALS = [{"id": "s1", "description": "at least one ok tool call"}]
def evaluate(trajectory, initial_state, final_state):
    ok = any(e["ok"] for e in trajectory)
    return {"constraints": [], "subgoals": [{"id": "s1", "passed": ok, "evidence": {}}]}
'''
    grade = compile_grade_fcn(no_delivery_code)
    manager = get_snapshot_tool_manager(rgcc_request["envs"])
    try:
        traj = [
            {"role": "assistant", "tools": [{"name": "desk_increment", "arguments": '{"amount": 1}'}]},
            {"role": "tool", "tools": [{"name": "desk_increment", "result": '{"count": 2}'}]},
            {"role": "assistant", "content": "all done"},
        ]
        res = compute_rgcc_shapley(grade, manager, rgcc_request["initial"], traj, [1, 0], perms=4, seed=7)
        assert res["status"] == "ok"
        assert res["shapley_shaped"][0] == pytest.approx(1.0)
        assert res["shapley_shaped"][1] == pytest.approx(0.0)

        # Unknown tool preserves host 'Unknown function ...' message -> exact parity with terminal grade.evaluate.
        unknown_traj = [
            {"role": "assistant", "tools": [{"name": "desk_nonexistent", "arguments": {}}]},
            {"role": "tool", "tools": [{"name": "desk_nonexistent", "result": "Unknown function 'desk_nonexistent'"}]},
            {"role": "assistant", "content": "done"},
        ]
        term_u = grade.evaluate(unknown_traj, rgcc_request["initial"], rgcc_request["initial"])
        res_u = compute_rgcc_shapley(
            grade, manager, rgcc_request["initial"], unknown_traj, [1, 0],
            perms=4, seed=7, expected_shaped=term_u.shaped_reward, expected_success=float(term_u.success),
        )
        assert res_u["status"] == "ok" and res_u["v_full"] == pytest.approx(term_u.shaped_reward)

        # Real infra failure (missing env key in initial_state) propagates as replay_error, not fabricated observation.
        res_err = compute_rgcc_shapley(grade, manager, {}, traj, [1, 0], perms=2, seed=7)
        assert res_err["status"] == "replay_error"
    finally:
        manager.shutdown()


def test_prefix_features_isolates_opening_grade_error_for_logit_and_ridge():
    """Review P2: grader requiring >=1 tool event must still yield valid prefixes for logit/ridge."""
    needs_call_code = '''
CONSTRAINTS = []
SUBGOALS = [{"id": "s1", "description": "requires call"}]
def evaluate(trajectory, initial_state, final_state):
    if not trajectory:
        raise ValueError("empty trajectory unsupported")
    return {"constraints": [], "subgoals": [{"id": "s1", "passed": True, "evidence": {}}]}
'''
    grade = compile_grade_fcn(needs_call_code)
    traj = [
        {"role": "assistant", "tools": [{"name": "e_set", "arguments": "{}"}]},
        {"role": "tool", "tools": [{"name": "e_set", "result": "ok"}]},
        {"role": "assistant", "content": "done"},
    ]
    res = extract_turn_prefix_features(
        grade, {"e": {"v": 0}}, {"e": {"v": 1}}, traj, [("e", {"v": 1})], [1, 0], max_turns=10,
    )
    assert res["status"] == "ok"
    assert res["initial_potential"] is None
    assert len(res["features"]) == 1 and res["features"][0]["p_t"] == pytest.approx(1.0)



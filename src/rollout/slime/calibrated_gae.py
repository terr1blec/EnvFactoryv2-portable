"""Turn credit from cross-fitted prefix values or centered residuals over GRPO."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import math
import time

import numpy as np

from src.utils.hashing import sha256_json


def _number(args, key, default):
    value = getattr(args, key, default)
    if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
        raise ValueError(f"{key} must be a finite number")
    return float(value)


def turn_balance_settings(args):
    mode = getattr(args, "calibrated_gae_turn_balance", "off")
    cap = _number(args, "calibrated_gae_turn_balance_max", 2.)
    if mode not in ("off", "sqrt"):
        raise ValueError("calibrated_gae_turn_balance must be off or sqrt")
    if cap < 1:
        raise ValueError("calibrated_gae_turn_balance_max must be >= 1")
    if mode == "sqrt" and getattr(args, "reward_step_mode", "off") != "off":
        raise ValueError("calibrated_gae_turn_balance=sqrt requires reward_step_mode=off")
    return mode, cap


def credit_extra_settings(args):
    anchor = getattr(args, "calibrated_gae_model", None) == "vppo_anchor"
    eta = _number(args, "calibrated_gae_eta", .5 if anchor else 1.)
    perms = getattr(args, "calibrated_gae_rgcc_perms", 16)
    timeout = _number(args, "calibrated_gae_rgcc_timeout", 45.)
    if eta < 0:
        raise ValueError("calibrated_gae_eta must be nonnegative")
    if type(perms) is not int or perms < 1:
        raise ValueError("calibrated_gae_rgcc_perms must be a positive integer")
    if timeout <= 0:
        raise ValueError("calibrated_gae_rgcc_timeout must be positive")
    return eta, perms, timeout


def calibrated_gae_settings(args):
    mode = getattr(args, "calibrated_gae_mode", "off")
    model = getattr(args, "calibrated_gae_model", "logit")
    lam = _number(args, "calibrated_gae_lambda", 0. if model == "vppo_anchor" else .7)
    reg = _number(args, "calibrated_gae_reg", 1.)
    workers = getattr(args, "calibrated_gae_worker_count", 4)
    if mode not in ("off", "shadow", "apply"):
        raise ValueError("calibrated_gae_mode must be off, shadow or apply")
    if not 0 <= lam <= 1:
        raise ValueError("calibrated_gae_lambda must be in [0, 1]")
    if model not in ("logit", "ridge", "vppo_anchor", "rgcc"):
        raise ValueError("calibrated_gae_model must be logit, ridge, vppo_anchor or rgcc")
    if reg <= 0:
        raise ValueError("calibrated_gae_reg must be positive")
    if type(workers) is not int or workers < 1:
        raise ValueError("calibrated_gae_worker_count must be a positive integer")
    turn_balance_settings(args)
    credit_extra_settings(args)
    if mode == "apply":
        if getattr(args, "reward_step_mode", "off") != "off":
            raise ValueError("calibrated_gae_mode=apply requires reward_step_mode=off")
        if getattr(args, "grpo_std_normalization", False):
            raise ValueError("Calibrated GAE requires --disable-grpo-std-normalization (grpo_std_normalization=False)")
        if (getattr(args, "advantage_estimator", None) != "grpo"
                or getattr(args, "rewards_normalization", False) is not True
                or getattr(args, "normalize_advantages", False) or getattr(args, "use_opd", False)):
            raise ValueError("Calibrated GAE requires advantage_estimator=grpo, rewards_normalization=True, "
                             "normalize_advantages=False and use_opd=False")
    return mode, lam, model, reg, workers


def _sigmoid(z):
    return 1 / (1 + np.exp(-np.clip(z, -35, 35)))


def _fit(x, y, weights, model, reg):
    penalty = reg * np.eye(x.shape[1])
    penalty[0, 0] = 0.
    xtw = x.T * weights
    if model == "ridge":
        return np.linalg.solve(xtw @ x + penalty, xtw @ y)

    beta = np.zeros(x.shape[1])
    for _ in range(50):
        p = _sigmoid(x @ beta)
        hessian = (xtw * (p * (1 - p))) @ x + penalty
        step = np.linalg.solve(hessian, xtw @ (y - p) - penalty @ beta)
        # Bound Newton steps on nearly constant folds (or scores with success bonuses).
        norm = np.max(np.abs(step))
        beta += step / max(1., norm / 4.)
        if norm < 1e-9:
            break
    return beta


def _features(row):
    p, t = row["p_t"], row["t_frac"]
    return [1., row["b_loo"], p, row["c_t"], row["d_t"], t, row["err_rate"], p * t]


def fit_prefix_value_4fold(rows, *, model="logit", reg=1.0) -> dict:
    """One row per prefix: prompt_id, target, n_non_term_turns, b_loo and turn features.

    Predictions are in input row order; each coefficient vector excludes its
    corresponding fold. Metrics give every trajectory the same total weight.
    """
    if model not in ("logit", "ridge") or not math.isfinite(reg) or reg <= 0:
        raise ValueError("Expected logit or ridge and positive finite regularization")
    prompts = {}
    folds = np.array([prompts.setdefault(r["prompt_id"], len(prompts)) % 4 for r in rows])
    if len(prompts) < 4:
        return {"status": "insufficient_prompts"}
    y = np.array([r["target"] for r in rows], dtype=float)
    weights = np.array([1. / r["n_non_term_turns"] for r in rows])
    if np.average((y - np.average(y, weights=weights)) ** 2, weights=weights) < 1e-9:
        return {"status": "constant_target"}

    x = np.array([_features(r) for r in rows], dtype=float)
    preds = np.empty_like(y)
    coefs = []
    for fold in range(4):
        train = folds != fold
        x_tr = x[train].copy()
        x_va = x[~train].copy()
        y_tr = y[train]
        y_min, span = 0.0, 1.0
        if model == "logit":
            # Normalize reward targets/LOO baselines into [0, 1] per fold so
            # non-binary scores (e.g. success bonus up to 1.3) never diverge.
            y_min = min(0.0, float(np.min(y_tr)))
            y_max = max(1.0, float(np.max(y_tr)))
            span = y_max - y_min
            if span != 1.0 or y_min != 0.0:
                y_tr = (y_tr - y_min) / span
                x_tr[:, 1] = (x_tr[:, 1] - y_min) / span
                x_va[:, 1] = (x_va[:, 1] - y_min) / span
        try:
            beta = _fit(x_tr, y_tr, weights[train], model, reg)
        except np.linalg.LinAlgError:
            return {"status": "fit_error"}
        if not np.isfinite(beta).all():
            return {"status": "fit_error"}
        coefs.append(beta.tolist())
        z = x_va @ beta
        if model == "logit":
            preds[~train] = y_min + span * np.clip(_sigmoid(z), .02, .98)
        else:
            r_min = min(0.0, float(np.min(y_tr)))
            r_max = max(1.0, float(np.max(y_tr)))
            r_span = r_max - r_min
            preds[~train] = np.clip(z, r_min + .02 * r_span, r_max - .02 * r_span)
    loo = float(np.average((x[:, 1] - y) ** 2, weights=weights))
    brier = float(np.average((preds - y) ** 2, weights=weights))
    return dict(status="ok", brier_loo=loo, brier_model=brier,
                brier_rel_gain_pct=100 * (loo - brier) / loo if loo else 0.,
                coefs=coefs, oof_preds=preds.tolist())


def compute_turn_gae(values_0_to_T, lam, k_scale) -> list[float]:
    advantages = [0.] * (len(values_0_to_T) - 1)
    carry = 0.
    for t in reversed(range(len(advantages))):
        delta = k_scale * (values_0_to_T[t + 1] - values_0_to_T[t])
        carry = advantages[t] = delta + lam * carry
    return advantages


def _centered_advantages(credits, spans, base_adv, eta):
    lengths = [end - start for start, end in spans]
    if not lengths or min(lengths) <= 0 or len(credits) != len(lengths):
        raise ValueError("Expected one credit per positive-length turn")
    mean = math.fsum(n * c for n, c in zip(lengths, credits, strict=True)) / sum(lengths)
    return [base_adv + eta * (c - mean) for c in credits]


def compute_vppo_anchor_advantages(features, initial_potential, turn_spans, base_adv, *,
                                   lam=0., eta=.5, completed=True) -> list[float]:
    """Anchor the last sampled turn even on truncation; only tool turns share residuals."""
    if len(features) < 2:
        return [base_adv] * len(turn_spans)
    potentials = [initial_potential] + [f["p_t"] * f["c_t"] * f["d_t"] for f in features]
    credits = compute_turn_gae(potentials, lam, 1.)
    return _centered_advantages(credits, turn_spans[:-1], base_adv, eta) + [base_adv]


def compute_rgcc_residual_advantages(shapley_values, turn_spans, base_adv, *, eta=1.) -> list[float]:
    return _centered_advantages(shapley_values, turn_spans, base_adv, eta)


def compute_turn_balance_weights(turn_spans, max_weight=2.0) -> list[tuple[int, int, float]]:
    lengths = [end - start for start, end in turn_spans]
    if not lengths:
        return []
    if min(lengths) <= 0 or not math.isfinite(max_weight) or max_weight < 1:
        raise ValueError("Expected positive turn lengths and a finite cap >= 1")
    scale = sum(lengths) / sum(map(math.sqrt, lengths))
    return [(s, e, min(max_weight, scale / math.sqrt(e - s))) for s, e in turn_spans]


def _groups(args, all_data):
    if not all_data or isinstance(all_data[0], list):
        return all_data
    grouped = {}
    for i, sample in enumerate(all_data):
        key = getattr(sample, "group_index", None)
        if key is None:
            key = i // args.n_samples_per_prompt
        grouped.setdefault(key, []).append(sample)
    return grouped.values()


def _prompt_key(sample, index):
    # Repeated draws of the same prompt must not straddle folds, even when
    # they have separate GRPO group indices (and separate LOO baselines).
    prompt = getattr(sample, "prompt", None)
    if prompt:
        return sha256_json(prompt)
    return sample.metadata.get("prompt_id", index)


def _fallback(sample, reason):
    sample.metadata["calibrated_gae"] = dict(status="fallback", active=False, fallback_reason=reason)


def _valid_features(features, keys=("p_t", "c_t", "d_t", "t_frac", "err_rate")):
    # A corrupt worker reply must not poison the fit for every other prompt.
    return isinstance(features, list) and all(
        isinstance(f, dict) and all(
            isinstance(f.get(key), (int, float)) and 0 <= f[key] <= 1
            for key in keys
        ) for f in features
    )


def is_mixed_group(values):
    return len(values) >= 2 and max(values) - min(values) > 1e-9


def valid_credit_sample(sample):
    status = getattr(sample, "status", None)
    return not sample.remove_sample and getattr(status, "value", status) not in ("failed", "aborted", "pending")


def _residual_credit(sample, credit, y, baseline, *, mode, model, lam, eta):
    spans = (getattr(sample, "train_metadata", None) or {}).get("turn_token_spans") or ()
    source = "rgcc" if model == "rgcc" else "prefix"
    if not isinstance(credit, dict):
        return _fallback(sample, f"invalid_{source}")
    if credit.get("status") != "ok":
        return _fallback(sample, credit.get("status", f"missing_{source}"))
    if any(e <= s for s, e in spans):
        return _fallback(sample, "unaligned")
    base_adv = y - baseline
    summary = dict(status="ok", active=True, model=model)
    if model == "rgcc":
        phi = credit.get("shapley_shaped")
        if (not isinstance(phi, list) or not all(isinstance(v, (float, int)) and math.isfinite(v) for v in phi)
                or type(credit.get("evals")) is not int or credit["evals"] < 1):
            return _fallback(sample, "invalid_rgcc")
        if len(spans) < 2 or len(phi) != len(spans):
            return _fallback(sample, "single_turn" if len(spans) < 2 else "unaligned")
        if not any(abs(v) > 1e-12 for v in phi):
            return _fallback(sample, "no_rgcc_signal")
        advantages = compute_rgcc_residual_advantages(phi, spans, base_adv, eta=eta)
        summary["rgcc_evals"] = credit["evals"]
    else:
        if not credit.get("has_prefix_signal") or sample.metadata.get("expected_action_mode") == "readonly_reply":
            return _fallback(sample, "no_prefix_signal")
        features = credit.get("features")
        if not _valid_features(features, ("p_t", "c_t", "d_t")):
            return _fallback(sample, "invalid_prefix")
        if len(features) < 2:
            return _fallback(sample, "too_few_tool_turns")
        if len(spans) != len(features) + 1:
            return _fallback(sample, "unaligned")
        initial = credit.get("initial_potential")
        if not isinstance(initial, (int, float)) or not 0 <= initial <= 1:
            return _fallback(sample, "invalid_prefix")
        advantages = compute_vppo_anchor_advantages(
            features, initial, spans, base_adv, lam=lam, eta=eta, completed=credit.get("completed", True),
        )
    if mode == "apply":
        sample.train_metadata["calibrated_gae_spans"] = [
            (s, e, float(a)) for (s, e), a in zip(spans, advantages, strict=True)
        ]
    summary["final_turn_neg"] = y > baseline and advantages[-1] <= 0
    sample.metadata["calibrated_gae"] = summary


@lru_cache(maxsize=None)
def _rgcc_pool(count):
    from src.rewards.rgcc_credit import RGCCWorkerPool

    return RGCCWorkerPool(count)


def _run_deferred_rgcc(pending_items, workers, timeout):
    """Run RGCC replay after rollout group selection is frozen (zero selection bias)."""
    if not pending_items:
        return {}
    pool = _rgcc_pool(workers)

    def _one(item):
        idx, payload = item
        started = time.monotonic()
        try:
            res = pool.run(payload, deadline=started + timeout)
        except Exception:
            res = {"status": "worker_error"}
        return idx, res, time.monotonic() - started

    results = {}
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="rgcc-batch") as ex:
        for idx, res, elapsed in ex.map(_one, pending_items):
            results[idx] = (res, elapsed)
    return results


def process_all_samples(args, all_data, data_source=None):
    """Slime all-samples hook. Mutate shared Sample objects before publication."""
    mode, lam, model, reg, workers = calibrated_gae_settings(args)
    if mode == "off":
        return
    residual = model in ("vppo_anchor", "rgcc")
    eta, _, rgcc_timeout = credit_extra_settings(args)
    rows, candidates = [], []
    rgcc_pending = []
    rgcc_mixed_records = []
    for index, group in enumerate(_groups(args, all_data)):
        valid = []
        for sample in group:
            if sample.metadata is None:
                sample.metadata = {}
            credit = sample.metadata.pop("_prefix_features", None)
            rgcc_payload = vars(sample).pop("_rgcc_payload", None)
            if model == "rgcc":
                credit = sample.metadata.pop("_rgcc_credit", None)
            if getattr(sample, "train_metadata", None) is not None:
                sample.train_metadata.pop("calibrated_gae_spans", None)
            if not valid_credit_sample(sample):
                _fallback(sample, "removed")
                continue
            valid.append((sample, credit, rgcc_payload, float(sample.get_reward_value(args))))
        k = len(valid)
        if k < 2:
            for sample, _, _, _ in valid:
                _fallback(sample, "insufficient_group")
            continue

        total = math.fsum(y for _, _, _, y in valid)
        if residual:
            mixed = is_mixed_group([y for _, _, _, y in valid])
            for sample, credit, rgcc_payload, y in valid:
                if not mixed:
                    _fallback(sample, "flat_group")
                elif model == "rgcc":
                    rec_idx = len(rgcc_mixed_records)
                    rgcc_mixed_records.append((sample, credit, y, total / k))
                    if credit is None and rgcc_payload is not None:
                        rgcc_pending.append((rec_idx, rgcc_payload))
                else:
                    _residual_credit(sample, credit or {}, y, total / k, mode=mode, model=model, lam=lam, eta=eta)
            continue

        prompt_id = _prompt_key(valid[0][0], index)
        for sample, prefix, _, y in valid:
            prefix = prefix or {}
            spans = (getattr(sample, "train_metadata", None) or {}).get("turn_token_spans") or ()
            if not isinstance(prefix, dict):
                _fallback(sample, "invalid_prefix")
                continue
            if prefix.get("status") != "ok":
                _fallback(sample, prefix.get("status", "missing_prefix"))
                continue
            features = prefix.get("features")
            if not _valid_features(features):
                _fallback(sample, "invalid_prefix")
                continue
            if len(spans) < 2 or len(spans) != len(features) + 1 or any(e <= s for s, e in spans):
                _fallback(sample, "single_turn" if len(spans) < 2 else "unaligned")
                continue
            baseline = (total - y) / (k - 1)
            start = len(rows)
            # Abstention is an application decision, not a training filter.
            rows.extend(dict(f, prompt_id=prompt_id, target=y, b_loo=baseline,
                             n_non_term_turns=len(features)) for f in features)
            if not prefix.get("has_prefix_signal") or sample.metadata.get("expected_action_mode") == "readonly_reply":
                _fallback(sample, "no_prefix_signal")
                continue
            candidates.append((sample, spans, baseline, y, (k - 1) / k, start, len(rows)))

    if residual:
        if model == "rgcc" and rgcc_mixed_records:
            computed = _run_deferred_rgcc(rgcc_pending, workers, rgcc_timeout)
            for rec_idx, (sample, credit, y, group_mean) in enumerate(rgcc_mixed_records):
                if rec_idx in computed:
                    credit, elapsed = computed[rec_idx]
                    sample.metadata["calibrated_gae_prefix_seconds"] = elapsed
                _residual_credit(sample, credit or {}, y, group_mean, mode=mode, model=model, lam=lam, eta=eta)
        return
    fit = fit_prefix_value_4fold(rows, model=model, reg=reg)
    for sample, spans, baseline, y, scale, start, end in candidates:
        if fit["status"] != "ok":
            _fallback(sample, fit["status"])
            continue
        values = [baseline, *fit["oof_preds"][start:end], y]
        advantages = compute_turn_gae(values, lam, scale)
        if mode == "apply":
            sample.train_metadata["calibrated_gae_spans"] = [
                (s, e, float(a)) for (s, e), a in zip(spans, advantages, strict=True)
            ]
        sample.metadata["calibrated_gae"] = dict(
            status="ok", active=True, final_turn_neg=y > baseline and advantages[-1] <= 0,
            brier_loo=fit["brier_loo"], brier_model=fit["brier_model"],
            brier_rel_gain_pct=fit["brier_rel_gain_pct"],
        )

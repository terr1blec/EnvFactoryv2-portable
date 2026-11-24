"""The log viewer must keep each cost in its configured currency and never add currencies."""

import pytest

from src.app.log_viewer import build_usage_summary, parse_log_data
from src.utils import telemetry
from src.utils.pricing import estimate_cost

MODEL = "deepseek/deepseek-v4-flash"


def _usage(cost, currency="absent", model=MODEL, prompt=1000, hit=800, completion=200):
    usage = {
        "model": model, "requests": 1, "prompt_tokens": prompt, "cache_hit_tokens": hit,
        "cache_miss_tokens": prompt - hit, "completion_tokens": completion, "reasoning_tokens": 0,
        "total_tokens": prompt + completion, "telemetry_schema": telemetry.SCHEMA,
    }
    if cost != "absent":
        usage["cost"] = cost
    if currency != "absent":
        usage["currency"] = currency
    return usage


def _entry(agent, usage):
    return {"agent": agent, "system": "", "input": "", "messages": [], "output": "", "usage": usage}


def _summary(log, sub_id="All", agent="All"):
    return build_usage_summary(parse_log_data(log, "20260101_000000_run.json"), sub_id, agent)


def test_currency_is_carried_into_normalized_usage():
    parsed = parse_log_data({"s": [_entry("A", _usage(1.5, "CNY"))]})
    usage = parsed["sub_ids"]["s"][0]["usage"]
    assert usage["cost"] == 1.5
    assert usage["currency"] == "CNY"


def test_single_non_usd_currency_is_labelled_not_dollar():
    groups, overall = _summary({
        "a:0": [_entry("Propose", _usage(1.25, "CNY"))],
        "a:1": [_entry("Propose", _usage(0.5, "CNY"))],
    })
    assert overall["cost"] == pytest.approx(1.75)
    assert overall["currency"] == "CNY"
    assert overall["cost_str"] == "1.7500 CNY"
    assert "$" not in overall["cost_str"]
    assert groups["Propose"]["subs"]["a:0"]["cost_str"] == "1.2500 CNY"


def test_usd_display_is_unchanged():
    _, overall = _summary({"s": [_entry("A", _usage(0.012345, "USD"))]})
    assert overall["cost_str"] == "$0.0123"
    assert overall["currency"] == "USD"


def test_mixed_currencies_are_never_added():
    groups, overall = _summary({
        "p": [_entry("Propose", _usage(2.0, "CNY"))],
        "j": [_entry("Judge", _usage(0.25, "USD"))],
    })
    # Each agent keeps its own currency ...
    assert groups["Propose"]["total"]["cost_str"] == "2.0000 CNY"
    assert groups["Judge"]["total"]["cost_str"] == "$0.2500"
    # ... but the overall row has no single amount.
    assert overall["cost"] is None
    assert overall["currency"] is None
    assert overall["costs"] == {"CNY": pytest.approx(2.0), "USD": pytest.approx(0.25)}
    assert overall["cost_str"] == "N/A (mixed CNY/USD)"
    assert "$" not in overall["cost_str"] and "2.25" not in overall["cost_str"]


def test_mixed_currencies_within_one_sub_id():
    groups, overall = _summary({"s": [_entry("A", _usage(1.0, "CNY")), _entry("A", _usage(1.0, "EUR"))]})
    assert groups["A"]["subs"]["s"]["cost"] is None
    assert groups["A"]["subs"]["s"]["cost_str"] == "N/A (mixed CNY/EUR)"
    assert overall["cost_str"] == "N/A (mixed CNY/EUR)"


def test_unpriced_entries_still_flag_a_floor_in_one_currency():
    _, overall = _summary({"s": [
        _entry("A", _usage(1.0, "CNY")),
        _entry("A", _usage(None, None, model="unknown-model")),
    ]})
    assert overall["cost_str"] == "1.0000 CNY (+1 unpriced)"


def test_cost_with_missing_currency_value_is_unpriced_not_dollar():
    _, overall = _summary({"s": [_entry("A", _usage(1.0, None))]})
    assert overall["cost"] is None
    assert overall["cost_str"] == "N/A"


def test_legacy_logs_remain_usd():
    # Pre-telemetry logs: a cost from the built-in USD table, or no cost at all.
    with_cost = _usage(0.5)
    without_cost = _usage("absent")
    _, overall = _summary({"s": [_entry("A", with_cost), _entry("A", without_cost)]})
    expected = 0.5 + estimate_cost(MODEL, 1000, 800, 200)
    assert overall["currency"] == "USD"
    assert overall["cost"] == pytest.approx(expected)
    assert overall["cost_str"] == f"${expected:.4f}"


async def test_genlogger_cny_prices_reach_the_viewer_as_cny(tmp_path):
    """Writer -> viewer: a CNY-configured price is shown in CNY, kept and discarded alike."""
    from src.gen import GenLogger
    from test_discarded_usage import _FakeModel, _keep, _usage as _run_usage

    prices = {MODEL: {"currency": "CNY", "input": 1.0, "cached_input": 0.2, "output": 2.0}}
    logger = GenLogger(tmp_path, prices=prices)
    model = _FakeModel()
    logger.track_model(model)
    await _keep(logger, model, _run_usage(1000, 800, 200, 150))
    model.bill(_run_usage(2000, 1500, 300, 200))
    await logger.dump_log("run1", "run1.json")

    import json
    log = json.loads((tmp_path / "run1.json").read_text())
    price = telemetry.parse_prices(prices)[MODEL]
    expected = telemetry.cost(price, 1000, 800, 200) + telemetry.cost(price, 2000, 1500, 300)
    groups, overall = _summary(log)
    assert set(groups) == {"SolveAgent", "Discarded"}
    assert overall["currency"] == "CNY"
    assert overall["cost"] == pytest.approx(expected)
    assert overall["cost_str"] == f"{expected:.4f} CNY"


def test_telemetry_bucket_is_still_skipped():
    log = {
        "s": [_entry("A", _usage(1.0, "CNY"))],
        telemetry.BUCKET: [{"kind": "agent_run", "requests": [{"cost": 99.0, "currency": "CNY"}]}],
    }
    parsed = parse_log_data(log)
    assert telemetry.BUCKET not in parsed["sub_ids"]
    _, overall = build_usage_summary(parsed, "All", "All")
    assert overall["cost_str"] == "1.0000 CNY"

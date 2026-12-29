"""DRAW v2 reasoning weights: pure math, exporter integration, validation."""
from copy import deepcopy
import json

import pytest

from src.data import process_data as split
from src.data import reasoning_weights as rw
from src.data.validate_data import Report, validate_sft
from src.data.sft_messages import THINK_OPEN, is_empty_thinking_wrapper
from test_sft_call_masking import exporter, attempt, batch, call, response, TOOLS


class FakeCounter:
    def __init__(self):
        self.calls = []

    def count(self, text):
        self.calls.append(text)
        return max(1, len(text) // 4)


def build(exporter, monkeypatch, value, **options):
    class SchemaView:
        builtin_servers = ()

        def filter_tools(self, envs, *, exporter_version=2):
            assert exporter_version in {1, 2, 3}
            return deepcopy(TOOLS)

    task = {"construction": {}, "reference": None}
    turn = {"best_task": task, "init_state": {}, "start_time": ""}
    turns = [(turn, [], [(task, [value])])]
    monkeypatch.setattr(exporter, "_training_turns", lambda *a, **k: turns)
    fake = FakeCounter()
    monkeypatch.setattr(exporter, "get_reasoning_token_counter",
                        lambda path, basis="auto": fake)
    opts = {
        "sft_schema": "reasoning-action",
        "reasoning_weight_policy": "dynamic_cap_v2",
        "reasoning_loss_weight": 1.0,
        "reasoning_t0": 100.0,
        "reasoning_alpha": 1.0,
        "reasoning_final_scale": 0.4,
        "reasoning_poison_scale": 0.1,
        "reasoning_tokenizer": "fake-tokenizer",
        "reasoning_token_basis": "hf-content",
    }
    opts.update(options)
    rows = exporter.convert_to_swift_format(
        {"id": "draw-fixture", "envs": ["Demo"]}, SchemaView(), sft_options=opts,
    )
    assert len(rows) == 1
    return rows[0], fake


def reasoning_message_index(row):
    return next(
        i for i, message in enumerate(row["messages"])
        if message["role"] == "assistant" and message["content"].startswith(THINK_OPEN)
    )


@pytest.mark.parametrize("tokens,expected", [(50, 1.0), (100, 1.0), (200, 0.5), (1600, 0.0625)])
def test_dynamic_scale_strict_budget_cap_at_alpha_one(tokens, expected):
    scale = rw.compute_reasoning_loss_scale_v2(tokens=tokens, text="short analysis", t0=100.0)
    assert scale == pytest.approx(expected)
    if tokens > 100:
        assert scale * tokens == pytest.approx(100.0)


def test_dynamic_alpha_gt_one_decays_weighted_budget():
    scale = rw.compute_reasoning_loss_scale_v2(tokens=1600, text="short", t0=100.0, alpha=1.25)
    assert scale == pytest.approx((100.0 / 1600.0) ** 1.25)
    assert scale * 1600 < 100.0


def test_dynamic_role_poison_cluster_multipliers():
    long_text = "A" * 400
    base = rw.compute_reasoning_loss_scale_v2(tokens=1000, text=long_text, t0=100.0)
    final = rw.compute_reasoning_loss_scale_v2(
        tokens=1000, text=long_text, t0=100.0, is_final_think=True)
    recovery = rw.compute_reasoning_loss_scale_v2(
        tokens=1000, text=long_text, t0=100.0, is_final_think=True, is_post_error=True)
    short_final = rw.compute_reasoning_loss_scale_v2(
        tokens=50, text=long_text, t0=100.0, is_final_think=True)
    poison_text = "The grader likely checks this. The grader probably expects that." + long_text
    poison = rw.compute_reasoning_loss_scale_v2(tokens=1000, text=poison_text, t0=100.0)
    half = rw.compute_reasoning_loss_scale_v2(tokens=1000, text=long_text, t0=100.0, cluster_factor=0.5)
    assert base == pytest.approx(0.1)
    assert final == pytest.approx(0.04)
    assert recovery == pytest.approx(base)
    assert short_final == pytest.approx(1.0)
    assert poison == pytest.approx(0.01)
    assert half == pytest.approx(0.05)
    assert rw.compute_reasoning_loss_scale_v2(tokens=0, text=long_text) == 0.0


def test_grader_aware_is_conservative():
    assert rw.is_grader_aware("The grader checks this and the rubric agrees.")
    assert not rw.is_grader_aware("This looks like a normal rubric reference.")
    assert rw.is_grader_aware(
        "The grader might be involved here. Wait actually hmm reconsider this.")


@pytest.mark.parametrize("kwargs", [
    {"tokens": -1}, {"tokens": True}, {"tokens": 1.5},
    {"tokens": 10, "t0": 0}, {"tokens": 10, "alpha": 0.9},
    {"tokens": 10, "w0": 0}, {"tokens": 10, "final_scale": 1.5},
    {"tokens": 10, "poison_scale": -0.1}, {"tokens": 10, "cluster_factor": 1.1},
    {"tokens": 10, "is_post_error": 1},
])
def test_dynamic_scale_rejects_invalid_arguments(kwargs):
    with pytest.raises(ValueError):
        rw.compute_reasoning_loss_scale_v2(text="short", **kwargs)


def test_parse_config_defaults_and_dynamic_requirements():
    config = rw.parse_reasoning_weight_config(None)
    assert config.policy == "constant" and config.weight == 1.0
    with pytest.raises(ValueError, match="reasoning_tokenizer"):
        rw.parse_reasoning_weight_config({
            "reasoning_weight_policy": "dynamic_cap_v2",
            "reasoning_loss_weight": 1.0,
        })
    with pytest.raises(ValueError, match="reasoning_loss_weight"):
        rw.parse_reasoning_weight_config({
            "reasoning_weight_policy": "dynamic_cap_v2",
            "reasoning_loss_weight": 0.0,
            "reasoning_tokenizer": "fake",
        })
    with pytest.raises(ValueError, match="reasoning_alpha"):
        rw.parse_reasoning_weight_config({"reasoning_alpha": 0.5})
    with pytest.raises(ValueError, match="reasoning_t0"):
        rw.parse_reasoning_weight_config({"reasoning_t0": 0})
    with pytest.raises(ValueError, match="reasoning_loss_weight"):
        rw.parse_reasoning_weight_config({"reasoning_loss_weight": True})


def test_token_counter_rejects_missing_local_tokenizer(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="existing local directory"):
        rw.ReasoningTokenCounter(str(tmp_path / "missing"))

def test_dynamic_metadata_uses_formula_w0_alias():
    metadata = rw.parse_reasoning_weight_config({
        "reasoning_weight_policy": "dynamic_cap_v2",
        "reasoning_loss_weight": 0.75,
        "reasoning_tokenizer": "/local/tokenizer",
    }).policy_metadata()
    assert metadata["config"]["w0"] == pytest.approx(0.75)
    assert metadata["config"]["weight"] == pytest.approx(0.75)

def test_generic_swift_export_fails_closed_on_draw_tokenizer(monkeypatch, tmp_path):
    output = tmp_path / "swift.jsonl"
    def fail_counter(*args, **kwargs):
        raise ValueError("reasoning_tokenizer must be an existing local directory")
    monkeypatch.setattr(split, "get_reasoning_token_counter", fail_counter)
    with pytest.raises(ValueError, match="reasoning_tokenizer"):
        split.convert_to_swift_data([], output, sft_options={
            "reasoning_weight_policy": "dynamic_cap_v2",
            "reasoning_loss_weight": 1.0,
            "reasoning_tokenizer": str(tmp_path / "missing"),
        })
    assert not output.exists()


def test_cli_flags_validate_dynamic_config(monkeypatch):
    monkeypatch.setattr("sys.argv", [
        "process", "--reasoning-weight-policy", "dynamic_cap_v2",
        "--reasoning-loss-weight", "0.8", "--reasoning-t0", "500",
        "--reasoning-alpha", "1.25", "--reasoning-final-scale", "0.5",
        "--reasoning-poison-scale", "0.2", "--reasoning-tokenizer", "/tmp/tok",
        "--reasoning-cluster-factor", "0.6",
        "--reasoning-token-basis", "hf-content",
    ])
    args = split.parse_args()
    assert args.reasoning_weight_policy == "dynamic_cap_v2"
    assert args.reasoning_t0 == 500 and args.reasoning_alpha == 1.25
    assert args.reasoning_tokenizer == "/tmp/tok"
    assert args.reasoning_cluster_factor == pytest.approx(0.6)
    monkeypatch.setattr("sys.argv", ["process", "--reasoning-weight-policy", "dynamic_cap_v2"])
    with pytest.raises(SystemExit) as error:
        split.parse_args()
    assert error.value.code == 2


def test_exporter_weights_post_error_recovery_and_short_final(exporter, monkeypatch):
    long_text = "R" * 4000
    value = attempt(
        batch([call("bad")], [response({"error": "invalid type"})]),
        batch([call(2)], [response({"value": 2})], reasoning_content=long_text),
    )
    row, fake = build(exporter, monkeypatch, value)
    meta = row["metadata"]["reasoning_loss_policy"]
    assert meta["policy"] == "dynamic_cap_v2"
    assert meta["config"]["t0"] == 100.0
    assert meta["tokenizer"] == "fake-tokenizer"
    supervised = [block for block in meta["blocks"] if block["supervised"]]
    recovery = [block for block in supervised if not block["is_final_think"]][0]
    final = [block for block in supervised if block["is_final_think"]][0]
    assert recovery["is_post_error"] is True
    assert recovery["tokens"] == 1000 and recovery["scale"] == pytest.approx(0.1)
    assert final["tokens"] < 100 and final["scale"] == pytest.approx(1.0)
    assert meta["summary"]["supervised_blocks"] == 2
    assert meta["summary"]["supervised_tokens"] >= 1000
    messages = [m for m in row["messages"] if m["role"] == "assistant" and m["content"].startswith(THINK_OPEN)]
    assert all("loss_scale" in m for m in messages)
    assert any(m["loss"] is False and m["loss_scale"] == 0.0 for m in messages)
    assert fake.calls
    split.validate_swift_row(row, sft_schema="reasoning-action",
                             reasoning_loss_weight=1.0,
                             reasoning_weight_policy="dynamic_cap_v2")


def test_exporter_penalizes_long_final_reasoning(exporter, monkeypatch):
    value = attempt(batch([call()], [response()]))
    value["trajectory"][-1]["reasoning_content"] = "F" * 4000
    row, _ = build(exporter, monkeypatch, value)
    final = [block for block in row["metadata"]["reasoning_loss_policy"]["blocks"]
             if block["is_final_think"]][0]
    assert final["tokens"] == 1000
    assert final["scale"] == pytest.approx(0.04)


def test_exporter_penalizes_grader_aware_block(exporter, monkeypatch):
    text = ("The grader likely checks this. The grader probably expects that. " + "A" * 1000)
    value = attempt(batch([call()], [response()], reasoning_content=text))
    row, _ = build(exporter, monkeypatch, value)
    blocks = row["metadata"]["reasoning_loss_policy"]["blocks"]
    block = [b for b in blocks if b["supervised"]][0]
    tokens = max(1, len(text) // 4)
    expected = min(1.0, 100.0 / tokens) * 0.1
    assert block["grader_aware"] is True
    assert block["scale"] == pytest.approx(expected)


def test_dynamic_validator_rejects_tampering(exporter, monkeypatch):
    value = attempt(batch([call()], [response()]))
    row, _ = build(exporter, monkeypatch, value)
    index = reasoning_message_index(row)
    kwargs = dict(sft_schema="reasoning-action", reasoning_loss_weight=1.0,
                  reasoning_weight_policy="dynamic_cap_v2")
    split.validate_swift_row(row, **kwargs)
    loose = deepcopy(row)
    loose["messages"][index]["loss_scale"] = 1.5
    with pytest.raises(ValueError, match="loss_scale"):
        split.validate_swift_row(loose, **kwargs)
    missing = deepcopy(row)
    missing["messages"][index].pop("loss_scale")
    with pytest.raises(ValueError, match="loss_scale"):
        split.validate_swift_row(missing, **kwargs)
    masked = deepcopy(row)
    masked["messages"][index]["loss"] = False
    masked["messages"][index]["loss_scale"] = 0.5
    with pytest.raises(ValueError, match="loss_scale"):
        split.validate_swift_row(masked, **kwargs)


def test_validate_data_accepts_dynamic_export_row(exporter, monkeypatch, tmp_path):
    value = attempt(batch([call()], [response()]))
    row, _ = build(exporter, monkeypatch, value)
    path = tmp_path / "train.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    report = Report(10)
    validate_sft(path, report, sft_format="export")
    assert report.summary()["errors"] == 0, report.summary()
    bad = deepcopy(row)
    bad["messages"][reasoning_message_index(bad)]["loss_scale"] = 2.0
    path.write_text(json.dumps(bad) + "\n", encoding="utf-8")
    report = Report(10)
    validate_sft(path, report, sft_format="export")
    assert report.summary()["errors"] > 0


def test_validate_data_accepts_zero_weight_current_reasoning(tmp_path):
    tools = [{"type": "function", "function": {
        "name": "lookup", "parameters": {"type": "object", "properties": {}},
    }}]
    messages = [
        {"role": "system", "content": "System"},
        {"role": "user", "content": "Request"},
        {"role": "assistant", "content": "<think>\nReasoning\n</think>\n",
         "loss": False, "loss_scale": 0.0},
        {"role": "tool_call", "content": json.dumps({"name": "lookup", "arguments": {}}),
         "loss": True},
        {"role": "tool_response", "content": '{"ok":true}'},
        {"role": "assistant", "content": "<think>\n\n</think>\n", "loss": True},
        {"role": "assistant", "content": "Done.", "loss": True},
    ]
    row = {"tools": json.dumps(tools), "messages": messages,
           "metadata": {"sft_validation": {"current_message_start": 1}}}
    path = tmp_path / "zero-weight.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    report = Report(10)
    validate_sft(path, report, sft_format="export", sft_schema="reasoning-action",
                 reasoning_loss_weight=0.0)
    assert report.summary()["errors"] == 0


def test_dynamic_empty_thinking_wrapper_exports_and_validates(exporter, monkeypatch, tmp_path):
    value = attempt(batch([call()], [response()]))
    value["trajectory"][-1].pop("reasoning_content", None)
    row, _ = build(exporter, monkeypatch, value)
    empty_wrappers = [m for m in row["messages"] if is_empty_thinking_wrapper(m)]
    assert empty_wrappers
    assert all(m["loss"] is False and m["loss_scale"] == 0.0 for m in empty_wrappers)
    split.validate_swift_row(row, sft_schema="reasoning-action",
                             reasoning_loss_weight=1.0,
                             reasoning_weight_policy="dynamic_cap_v2")
    path = tmp_path / "dynamic-empty.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    report = Report(10)
    validate_sft(path, report, sft_format="export", sft_schema="reasoning-action",
                 reasoning_loss_weight=1.0, reasoning_weight_policy="dynamic_cap_v2")
    assert report.summary()["errors"] == 0, report.summary()

    # Standalone validate_sft (policy inferred from row metadata) accepts zero-scaled dynamic reasoning.
    zero_scaled = deepcopy(row)
    for message in zero_scaled["messages"]:
        if message["role"] == "assistant" and message["content"].startswith(THINK_OPEN):
            message["loss"] = False
            message["loss_scale"] = 0.0
    path.write_text(json.dumps(zero_scaled) + "\n", encoding="utf-8")
    report = Report(10)
    validate_sft(path, report, sft_format="export", sft_schema="reasoning-action")
    assert report.summary()["errors"] == 0, report.summary()

    missing_meta = deepcopy(row)
    missing_meta["metadata"].pop("reasoning_loss_policy", None)
    path.write_text(json.dumps(missing_meta) + "\n", encoding="utf-8")
    report = Report(10)
    validate_sft(path, report, sft_format="export", sft_schema="reasoning-action",
                 reasoning_loss_weight=1.0, reasoning_weight_policy="dynamic_cap_v2")
    assert report.summary()["errors"] == 1

    # Mixed think+visible content must never carry a non-unit loss_scale under either policy.
    mixed = deepcopy(row)
    idx = reasoning_message_index(mixed)
    mixed["messages"][idx]["content"] = "<think>\nPlan.\n</think>\nVisible."
    with pytest.raises(ValueError, match="loss_scale"):
        split.validate_swift_row(mixed, sft_schema="reasoning-action",
                                 reasoning_loss_weight=1.0, reasoning_weight_policy="dynamic_cap_v2")
    mixed_const = deepcopy(mixed)
    mixed_const["metadata"].pop("reasoning_loss_policy", None)
    mixed_const["messages"][idx]["loss_scale"] = 0.5
    with pytest.raises(ValueError, match="loss_scale"):
        split.validate_swift_row(mixed_const, sft_schema="reasoning-action",
                                 reasoning_loss_weight=0.5, reasoning_weight_policy="constant")

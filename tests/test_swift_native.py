"""Optional real MS-Swift 4.6.2 CPU tests: local tokenizer metadata, no weights/plugins.

Set TOOLAGENT_TEST_TOKENIZER to Qwen3.5 metadata. Processor persistence exercises
real Transformers ProcessorMixin, not Qwen3VLProcessor/image/video integration.
"""
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

MODEL = os.environ.get("TOOLAGENT_TEST_TOKENIZER")
if not MODEL or not Path(MODEL).is_dir():
    pytest.skip("Set TOOLAGENT_TEST_TOKENIZER to local Qwen3.5 metadata", allow_module_level=True)
swift = pytest.importorskip("swift")
if getattr(swift, "__version__", None) != "4.6.2":
    pytest.skip("Native contract is pinned to MS-Swift 4.6.2", allow_module_level=True)
torch = pytest.importorskip("torch")
from transformers import AutoConfig, AutoTokenizer, ProcessorMixin
from swift.model import MODEL_MAPPING, get_model_info_meta, save_checkpoint
from swift.template import Template, get_template
from src.data.process_data import validate_swift_row
from src.data.sft_messages import THINK_CLOSE, THINK_OPEN


@pytest.fixture(scope="module")
def tokenizer():
    result = AutoTokenizer.from_pretrained(MODEL, local_files_only=True, trust_remote_code=False)
    info, _ = get_model_info_meta(MODEL, model_type="qwen3_5", download_model=False,
                                 use_hf=True, torch_dtype=torch.bfloat16)
    info.config = AutoConfig.from_pretrained(MODEL, local_files_only=True, trust_remote_code=False)
    result.model_info, result.model_meta = info, deepcopy(MODEL_MAPPING["qwen3_5"])
    return result


def make_template(tokenizer, binary=False):
    result = get_template(tokenizer, template_type="qwen3_5", agent_template="qwen3_5",
                          template_backend="swift", max_length=8192, loss_scale="default",
                          preserve_thinking=True, add_non_thinking_prefix=False,
                          is_binary_loss_scale=binary, padding_free=False, sequence_parallel_size=1)
    result.set_mode("train")
    return result


@pytest.fixture(scope="module", params=[True, False], ids=["binary", "numeric"])
def template(request, tokenizer):
    return make_template(tokenizer, request.param)


def call(marker, loss, weight=2.):
    arguments = {"marker": marker, "empty": None, "enabled": True, "disabled": False,
                 "literal_none": "None", "literal_true": "True", "nested": {"x": None},
                 "items": [None, True, False]}
    return {"role": "tool_call", "content": json.dumps({"name": "probe", "arguments": arguments}),
            "loss": loss, "loss_scale": weight}


def row(flags, *, batch_and=True):
    flags = [all(flags)] * 2 if batch_and else flags
    return {"messages": [
        {"role": "system", "content": "SYSTEM_MARKER"}, {"role": "user", "content": "HISTORY_USER"},
        {"role": "assistant", "content": "<think>HISTORY_REASONING</think>", "loss": False},
        call("HISTORY_CALL", False), {"role": "tool_response", "content": "HISTORY_OBSERVATION"},
        {"role": "assistant", "content": "HISTORY_FINAL", "loss": False},
        {"role": "user", "content": "CURRENT_USER"},
        {"role": "assistant", "content": "<think>BATCH_PLAN</think>",
         "loss": all(flags) if batch_and else True, "loss_scale": .5},
        {"role": "assistant", "content": "KEEP_CONTENT", "loss": True, "loss_scale": .75},
        call("ACTION_ONE", flags[0]), call("ACTION_TWO", flags[1]),
        {"role": "tool_response", "content": "FIRST_OBSERVATION"},
        {"role": "tool_response", "content": "SECOND_OBSERVATION"},
        {"role": "assistant", "content": "<think>KEEP_RECOVERY</think>", "loss": True, "loss_scale": .5},
        call("RECOVERED_CALL", True), {"role": "tool_response", "content": "RECOVERY_OBSERVATION"},
        {"role": "assistant", "content": f"{THINK_OPEN}\n\n{THINK_CLOSE}\n", "loss": True},
        {"role": "assistant", "content": "FINAL_ANSWER", "loss": True, "loss_scale": 1.}], "tools": []}


def span_indices(tokenizer, encoded, marker):
    text = tokenizer.decode(encoded["input_ids"], skip_special_tokens=False)
    mapped = tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)
    assert mapped["input_ids"] == encoded["input_ids"]
    start = text.index(marker)
    indices = [i for i, (a, b) in enumerate(mapped["offset_mapping"]) if a < start + len(marker) and b > start]
    assert indices
    return indices


def assert_span(template, encoded, marker, enabled, weight):
    for i in span_indices(template.tokenizer, encoded, marker):
        assert encoded["labels"][i] == (encoded["input_ids"][i] if enabled else -100), (marker, i)
        if encoded.get("loss_scale") is not None:
            assert encoded["loss_scale"][i] == (weight if enabled else 0.), (marker, i)


@pytest.mark.parametrize("flags", [(True, True), (True, False), (False, True), (False, False)])
def test_native_batch_and_masks_related_reasoning_preserves_recovery_and_inputs(template, flags):
    sample = row(flags)
    original = deepcopy(sample)
    encoded = template.encode(sample)
    assert sample == original
    assert encoded["input_ids"] == template.encode(row((True, True)))["input_ids"]
    assert_span(template, encoded, "BATCH_PLAN", all(flags), .5)
    for marker, weight in [("KEEP_CONTENT", .75), ("KEEP_RECOVERY", .5),
                           ("RECOVERED_CALL", 2.), ("FINAL_ANSWER", 1.)]:
        assert_span(template, encoded, marker, True, weight)
    for marker in ["ACTION_ONE", "ACTION_TWO"]:
        assert_span(template, encoded, marker, all(flags), 2.)
    for marker in ["SYSTEM_MARKER", "HISTORY_USER", "CURRENT_USER", "HISTORY_REASONING", "HISTORY_CALL",
                   "HISTORY_OBSERVATION", "HISTORY_FINAL", "FIRST_OBSERVATION", "SECOND_OBSERVATION",
                   "RECOVERY_OBSERVATION"]:
        assert_span(template, encoded, marker, False, 0.)
    assert encoded["labels"][-2:] == encoded["input_ids"][-2:]
    assert (encoded.get("loss_scale") is None) == template.is_binary_loss_scale


@pytest.mark.parametrize("flags", [(True, False), (False, True)])
def test_native_raw_mixed_batch_uses_first_flag_not_and(template, flags):
    encoded = template.encode(row(flags, batch_and=False))
    for marker in ["ACTION_ONE", "ACTION_TWO"]:
        assert_span(template, encoded, marker, flags[0], 2.)
    assert_span(template, encoded, "BATCH_PLAN", True, .5)


@pytest.mark.parametrize("weight", [1, .5, 0])
@pytest.mark.parametrize("failed_batch", [False, True])
@pytest.mark.parametrize("exporter_layout", [False, True])
def test_native_reasoning_weight_ablations(tokenizer, weight, failed_batch, exporter_layout):
    template = make_template(tokenizer, binary=False)
    baseline = row((False, True) if failed_batch else (True, True))
    baseline["messages"].insert(-1, {"role": "assistant", "content": "<think>FINAL_PLAN</think>", "loss": True})
    for message in baseline["messages"]:
        if message["role"] == "assistant" and message["content"].startswith("<think>"):
            message.pop("loss_scale", None)
            if exporter_layout:
                text = message["content"][len("<think>"):-len("</think>")]
                message["content"] = f"<think>\n{text}\n</think>\n"
        elif exporter_layout and message["content"] == "KEEP_CONTENT":
            message["content"] = " \nKEEP_CONTENT"
    weighted = deepcopy(baseline)
    for message in weighted["messages"]:
        if message["role"] == "assistant" and message["content"].startswith("<think>"):
            enabled = message["loss"]
            message["loss"] = enabled and weight > 0
            message["loss_scale"] = weight if enabled else 0
    encoded, original = template.encode(weighted), template.encode(baseline)
    assert encoded["input_ids"] == original["input_ids"]
    for marker, enabled in [("HISTORY_REASONING", False), ("BATCH_PLAN", not failed_batch),
                            ("KEEP_RECOVERY", True), ("FINAL_PLAN", True)]:
        assert_span(template, encoded, marker, enabled and weight > 0, weight)
    for marker, scale in [("KEEP_CONTENT", .75), ("RECOVERED_CALL", 2.), ("FINAL_ANSWER", 1.)]:
        assert_span(template, encoded, marker, True, scale)
    for marker in ["ACTION_ONE", "ACTION_TWO"]:
        assert_span(template, encoded, marker, not failed_batch, 2.)
    assert encoded["labels"][-2:] == encoded["input_ids"][-2:]
    assert encoded["loss_scale"][-2:] == [1., 1.]
    if weight == 1:
        assert encoded == original
    if weight == 0:
        loss_false = deepcopy(weighted)
        for message in loss_false["messages"]:
            if message["role"] == "assistant" and message["content"].startswith("<think>"):
                message.pop("loss_scale")
        assert encoded == template.encode(loss_false)


def test_native_formatter_json_literals_and_strings(tokenizer):
    template = make_template(tokenizer)
    rendered = template.agent_template._format_tool_calls([call("VALUE", True)])
    for name, value in [("empty", "null"), ("enabled", "true"), ("disabled", "false"),
                        ("literal_none", "None"), ("literal_true", "True"),
                        ("nested", '{"x": null}'), ("items", "[null, true, false]")]:
        assert f"<parameter={name}>\n{value}\n</parameter>" in rendered


def test_numeric_scale_requires_explicit_nonbinary(tokenizer):
    template = make_template(tokenizer, binary=None)
    assert template.encode(row((True, True))).get("loss_scale") is None
    template = make_template(tokenizer, binary=False)
    assert_span(template, template.encode(row((True, True))), "BATCH_PLAN", True, .5)


def test_loss_false_masks_content_not_native_final_suffix(tokenizer):
    template = make_template(tokenizer)
    encoded = template.encode({"messages": [{"role": "user", "content": "QUESTION"},
                                           {"role": "assistant", "content": "MASKED_FINAL", "loss": False}]})
    assert_span(template, encoded, "MASKED_FINAL", False, 0.)
    assert encoded["labels"][-2:] == encoded["input_ids"][-2:]
    assert encoded["loss_scale"][-2:] == [1., 1.]


def test_native_collator_numeric_ce_and_gradients(tokenizer):
    from types import SimpleNamespace
    from swift.trainers.utils import per_token_loss_func
    template = make_template(tokenizer)
    encoded = template.encode(row((False, False)))
    # Shared native loss/padding collator; Qwen mrope decoration needs a model.
    batch = Template._data_collator(template, [encoded, template.encode(row((True, True)))])
    assert batch["loss_scale"][0].tolist() == encoded["loss_scale"]
    labels = batch["labels"].clone()
    labels[labels != -100] %= 13  # Compact synthetic vocabulary; real encoded masks/scales remain unchanged.
    logits = torch.randn(*labels.shape, 13, generator=torch.Generator().manual_seed(7), requires_grad=True)
    native = per_token_loss_func(SimpleNamespace(logits=logits), labels)
    reference = torch.nn.functional.cross_entropy(logits.reshape(-1, 13), labels.roll(-1, -1).flatten(), reduction="none")
    weights = batch["loss_scale"].roll(-1, -1).flatten()
    denominator = (labels != -100).sum()  # Native trainer normalizes by label count, not sum(weights).
    native_loss, reference_loss = (native * weights).sum() / denominator, (reference * weights).sum() / denominator
    torch.testing.assert_close(native_loss, reference_loss)
    torch.testing.assert_close(torch.autograd.grad(native_loss, logits, retain_graph=True)[0],
                               torch.autograd.grad(reference_loss, logits)[0])


class TokenizerProcessor(ProcessorMixin):
    """Real save implementation without optional Qwen image/video dependencies."""
    @classmethod
    def get_attributes(cls):
        return ["tokenizer"]

    def __init__(self, tokenizer, chat_template):
        super().__init__(tokenizer, chat_template=chat_template)


def test_tokenizer_and_processor_save_readback(tokenizer, tmp_path):
    before = (Path(MODEL) / "chat_template.jinja").read_bytes()
    local = deepcopy(tokenizer)
    original = local.chat_template
    original_out = tmp_path / "original"
    save_checkpoint(None, local, str(original_out), model_dirs=[MODEL])
    assert AutoTokenizer.from_pretrained(original_out, local_files_only=True).chat_template == original
    processor_out = tmp_path / "processor"
    processor = TokenizerProcessor(local, original)
    save_checkpoint(None, processor, str(processor_out), model_dirs=[MODEL])
    for out in [original_out, processor_out]:
        restored = AutoTokenizer.from_pretrained(out, local_files_only=True, trust_remote_code=False)
        assert restored.chat_template == original == (out / "chat_template.jinja").read_text()
    # Saving and native training do not require repairing the old external Jinja.
    native = make_template(local)
    assert_span(native, native.encode(row((False, True))), "BATCH_PLAN", False, 0.)
    assert (Path(MODEL) / "chat_template.jinja").read_bytes() == before


@pytest.mark.parametrize("flags", [(True, True), (False, True), (True, False), (False, False)])
def test_native_encoding_consumes_validated_project_batch_contract(tokenizer, flags):
    sample = row(flags)
    sample["tools"] = json.dumps([{"type": "function", "function": {
        "name": "probe", "parameters": {"type": "object"}}}])
    sample["metadata"] = {"sft_validation": {"current_message_start": 6}}
    for message in sample["messages"]:
        if message["role"] in {"assistant", "tool_call"} and not message["content"].startswith("<think>"):
            message["loss_scale"] = 1.
    validate_swift_row(sample, sft_schema="reasoning-action", reasoning_loss_weight=.5)
    native = make_template(tokenizer)
    encoded = native.encode(sample)
    for marker in ("BATCH_PLAN", "ACTION_ONE", "ACTION_TWO"):
        assert_span(native, encoded, marker, all(flags), .5 if marker == "BATCH_PLAN" else 1.)
    assert_span(native, encoded, "RECOVERED_CALL", True, 1.)
    assert_span(native, encoded, "FINAL_ANSWER", True, 1.)

"""Optional native CPU label test; requires local tokenizer metadata, never weights.

TOOLAGENT_TEST_TOKENIZER=/local/Qwen3.5-metadata pytest -q this_file
Run in the MS-Swift training environment (validated with Swift 4.3.1).
"""
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

MODEL = os.environ.get("TOOLAGENT_TEST_TOKENIZER")
if not MODEL or not Path(MODEL).is_dir():
    pytest.skip("Set TOOLAGENT_TEST_TOKENIZER to local Qwen3.5 tokenizer metadata", allow_module_level=True)

from src.train import ms_swift

install = ms_swift.tool_call_loss.install


def make_template(*plugins):
    """Build a real CPU Swift template after installing the requested plugins."""
    # Shared explicitly with the serialization sibling; no global conftest imports.
    os.environ.update(HF_HUB_OFFLINE="1", HF_DATASETS_OFFLINE="1", USE_HF="1", CUDA_VISIBLE_DEVICES="")
    torch = pytest.importorskip("torch")
    pytest.importorskip("swift")
    from transformers import AutoConfig, AutoTokenizer
    from swift import get_template
    from swift.model import get_model_info_meta, MODEL_MAPPING
    from swift.arguments.base_args.template_args import TemplateArguments
    for plugin in plugins:
        plugin()
    tokenizer = AutoTokenizer.from_pretrained(MODEL, local_files_only=True, trust_remote_code=False)
    info, _ = get_model_info_meta(MODEL, model_type="qwen3_5", download_model=False,
                                  use_hf=True, torch_dtype=torch.bfloat16)
    info.config = AutoConfig.from_pretrained(MODEL, local_files_only=True, trust_remote_code=False)
    tokenizer.model_info = info
    tokenizer.model_meta = deepcopy(MODEL_MAPPING["qwen3_5"])
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token_id = tokenizer.eos_token_id
    args = TemplateArguments(template="qwen3_5", agent_template="qwen3_5", template_backend="swift",
                             max_length=8192, truncation_strategy="delete", loss_scale="default",
                             preserve_thinking=True, add_non_thinking_prefix=False,
                             disable_ignore_empty_think=True, is_binary_loss_scale=True,
                             sequence_parallel_size=1, padding_free=False)
    args.remove_unused_columns = True
    result = get_template(tokenizer, **args.get_template_kwargs())
    result.set_mode("train")
    return result


@pytest.fixture(scope="module")
def template():
    return make_template(install)


def tool(marker, loss):
    return {"role": "tool_call", "content": json.dumps({"name": "probe", "arguments": {"value": marker}}),
            "loss": loss}


def sample(flags):
    return {"messages": [
        {"role": "system", "content": "SYSTEM"}, {"role": "user", "content": "OLD_USER"},
        {"role": "assistant", "content": "<think>HISTORY_REASONING</think>", "loss": False},
        tool("HISTORY_CALL", False), {"role": "tool_response", "content": "HISTORY_OBSERVATION"},
        {"role": "assistant", "content": "HISTORY_FINAL", "loss": False},
        {"role": "user", "content": "CURRENT_USER"},
        {"role": "assistant", "content": "<think>KEEP_PLAN</think>", "loss": True},
        tool("ACTION_ONE", flags[0]), tool("ACTION_TWO", flags[1]),
        {"role": "tool_response", "content": "FIRST_OBSERVATION"},
        {"role": "tool_response", "content": '{"error":"SECOND_OBSERVATION"}'},
        {"role": "assistant", "content": "<think>KEEP_RECOVERY</think>", "loss": True},
        tool("RECOVERED_CALL", True), {"role": "tool_response", "content": "RECOVERY_OBSERVATION"},
        {"role": "assistant", "content": "FINAL_ANSWER", "loss": True},
    ], "tools": []}


@pytest.mark.parametrize("flags", [(True, False), (False, True), (True, True), (False, False)])
def test_native_per_call_labels_and_input_identity(template, flags):
    row = sample(flags)
    original = deepcopy(row)
    enc = template.encode(row)
    baseline = template.encode(sample((True, True)))
    assert row == original
    assert enc["input_ids"] == baseline["input_ids"], "Masking must not change input tokens or turn layout"
    text = template.tokenizer.decode(enc["input_ids"], skip_special_tokens=False)
    mapped = template.tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)
    assert mapped["input_ids"] == enc["input_ids"]
    offsets = mapped["offset_mapping"]

    def span_labels(chunk, enabled):
        start = text.index(chunk)
        end = start + len(chunk)
        indices = [i for i, (a, b) in enumerate(offsets) if a < end and b > start]
        assert indices
        for i in indices:
            assert enc["labels"][i] == (enc["input_ids"][i] if enabled else -100), (chunk, i)

    for marker, enabled in zip(("ACTION_ONE", "ACTION_TWO"), flags):
        rendered = template.agent_template._format_tool_calls([tool(marker, enabled)])
        span_labels(rendered, enabled)
    for marker in ("KEEP_PLAN", "KEEP_RECOVERY", "RECOVERED_CALL", "FINAL_ANSWER"):
        span_labels(marker, True)
    for marker in ("HISTORY_REASONING", "HISTORY_CALL", "HISTORY_OBSERVATION", "HISTORY_FINAL",
                   "FIRST_OBSERVATION", "SECOND_OBSERVATION", "RECOVERY_OBSERVATION"):
        span_labels(marker, False)
    assert enc["labels"][-2:] == enc["input_ids"][-2:], "Final EOS supervision must survive"


def test_native_fractional_call_weights_require_nonbinary_mode():
    native = make_template(ms_swift.install)
    native.is_binary_loss_scale = False
    row = sample((True, True))
    calls = [message for message in row["messages"]
             if message["role"] == "tool_call" and "ACTION_" in message["content"]]
    for call, scale in zip(calls, (.5, 1.)):
        call["loss_scale"] = scale
    encoded = native.encode(row)
    assert encoded["input_ids"] == native.encode(sample((True, True)))["input_ids"]
    text = native.tokenizer.decode(encoded["input_ids"], skip_special_tokens=False)
    mapped = native.tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)
    assert mapped["input_ids"] == encoded["input_ids"]
    for call, scale in zip(calls, (.5, 1.)):
        chunk = native.agent_template._format_tool_calls([call])
        start = text.index(chunk)
        end = start + len(chunk)
        indices = [i for i, (a, b) in enumerate(mapped["offset_mapping"]) if a < end and b > start]
        assert indices
        assert all(encoded["loss_scale"][i] == scale for i in indices)


@pytest.mark.parametrize("flags", [(True, False), (False, True)])
@pytest.mark.parametrize("marker,reason", [
    ("Action: example\nAction Input: {}", "tool-response layout"),
    ("<think>literal document text</think>", "cannot safely segment </think>"),
    ("literal </think> suffix", "cannot safely segment </think>"),
    ("<img>literal-document-fragment</img>", "cannot safely segment legacy <img>"),
])
def test_native_scalar_only_rewrites_fail_closed(template, flags, marker, reason):
    # No preceding assistant reasoning: Swift's homogeneous baseline stays scalar,
    # exposing its scalar-only ReAct and Qwen thinking-normalization branches.
    row = {"messages": [
        {"role": "user", "content": "Run both calls"},
        tool(marker, flags[0]), tool("NORMAL_CALL", flags[1]),
        {"role": "tool_response", "content": "FIRST_OBSERVATION"},
        {"role": "tool_response", "content": "SECOND_OBSERVATION"},
        {"role": "assistant", "content": "FINAL_ANSWER", "loss": True},
    ], "tools": []}
    original = deepcopy(row)
    with pytest.raises(ValueError, match=reason):
        template.encode(row)
    assert row == original

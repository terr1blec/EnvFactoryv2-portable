"""Native Swift CPU encoding for canonical literals + individual loss masks.

TOOLAGENT_TEST_TOKENIZER must point at local metadata; no weights or network.
"""
from copy import deepcopy
from pathlib import Path
import sys

import pytest

from test_swift_tool_call_loss_native import MODEL, make_template

from src.utils.qwen_tool_serialization import serialize_tool_call
from src.train import ms_swift

install = ms_swift.tool_serialization.install
install_loss = ms_swift.tool_call_loss.install


@pytest.fixture(scope="module")
def template():
    return make_template(install, install_loss)


ARGS = {"empty": None, "enabled": True, "disabled": False, "text": "None", "id": "REL-2026-0093",
        "payload": {"empty": None, "enabled": True}, "items": [None, False]}
TOOLS = [{"type": "function", "function": {"name": "probe", "parameters": {
    "type": "object", "properties": {
        "empty": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        "enabled": {"type": "boolean"}, "disabled": {"type": "boolean"},
        "text": {"type": "string"}, "id": {"type": "string"},
        "payload": {"type": "object"}, "items": {"type": "array"},
    }, "required": list(ARGS),
}}}]


def call(flag):
    return {"role": "tool_call", "content": serialize_tool_call("probe", ARGS), "loss": flag}


def row(flags):
    return {"messages": [{"role": "user", "content": "Run the probe"}, call(flags[0]), call(flags[1]),
                         {"role": "tool_response", "content": "FIRST_OBSERVATION"},
                         {"role": "tool_response", "content": "SECOND_OBSERVATION"},
                         {"role": "assistant", "content": "FINAL_ANSWER", "loss": True}], "tools": TOOLS}


@pytest.mark.parametrize("flags", [(True, False), (False, True), (True, True), (False, False)])
def test_native_canonical_literals_and_mask_token_identity(template, flags):
    sample = row(flags)
    original = deepcopy(sample)
    encoded = template.encode(sample)
    baseline = template.encode(row((True, True)))
    assert sample == original
    assert encoded["input_ids"] == baseline["input_ids"]
    text = template.tokenizer.decode(encoded["input_ids"], skip_special_tokens=False)
    chunk = template.agent_template._format_tool_calls([call(True)])
    assert text.count(chunk) == 2
    assert "<parameter=empty>\nnull\n</parameter>" in text
    assert "<parameter=enabled>\ntrue\n</parameter>" in text
    assert "<parameter=disabled>\nfalse\n</parameter>" in text
    assert "<parameter=text>\nNone\n</parameter>" in text
    assert "<parameter=id>\nREL-2026-0093\n</parameter>" in text
    mapped = template.tokenizer(text, add_special_tokens=False, return_offsets_mapping=True)
    assert mapped["input_ids"] == encoded["input_ids"]
    cursor = 0
    for enabled in flags:
        start = text.index(chunk, cursor)
        end = start + len(chunk)
        cursor = end
        indices = [i for i, (left, right) in enumerate(mapped["offset_mapping"]) if left < end and right > start]
        assert indices
        assert all(encoded["labels"][i] == (encoded["input_ids"][i] if enabled else -100) for i in indices)
    assert encoded["labels"][-2:] == encoded["input_ids"][-2:]


def test_native_jinja_history_and_saved_tokenizer_are_canonical(template, tmp_path):
    from transformers import AutoTokenizer
    history = [{"role": "user", "content": "Run probe"}, {"role": "assistant", "content": "",
               "tool_calls": [{"type": "function", "function": {"name": "probe", "arguments": ARGS}}]}]
    rendered = template.tokenizer.apply_chat_template(history, tools=TOOLS, tokenize=False)
    chunk = template.agent_template._format_tool_calls([call(True)])
    assert chunk in rendered
    template.tokenizer.save_pretrained(tmp_path)
    restored = AutoTokenizer.from_pretrained(tmp_path, local_files_only=True, trust_remote_code=False)
    assert restored.chat_template == template.tokenizer.chat_template
    assert restored.apply_chat_template(history, tools=TOOLS, tokenize=False) == rendered


def test_native_unified_external_plugin_loader_is_idempotent(monkeypatch):
    pytest.importorskip("torch")
    pytest.importorskip("swift")
    from swift.agent_template.qwen3_coder import Qwen3_5AgentTemplate
    from swift.template import Template
    from swift.utils import import_external_file

    # Swift's actual loader prepends the physical hyphenated directory to sys.path.
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.delitem(sys.modules, "toolagent_plugin", raising=False)
    installs = []
    install_all = ms_swift.install

    def tracked_install():
        installs.append("install")
        install_all()

    monkeypatch.setattr(ms_swift, "install", tracked_install)
    path = Path(__file__).resolve().parents[1] / "src/train/ms-swift/toolagent_plugin.py"
    plugin = import_external_file(str(path))
    assert installs == ["install"]
    assert Path(plugin.__file__).resolve() == path
    assert plugin.ms_swift is ms_swift
    assert getattr(Template.init_processor, "_toolagent_json_literals", False)
    assert getattr(Template._preprocess_tool_call, "_toolagent_per_call_loss", False)
    assert getattr(Qwen3_5AgentTemplate._format_tool_calls, "_toolagent_json_literals", False)
    patched = Template.init_processor, Template._preprocess_tool_call, Qwen3_5AgentTemplate._format_tool_calls
    ms_swift.install()
    assert import_external_file(str(path)) is plugin
    assert installs == ["install", "install"]
    assert (Template.init_processor, Template._preprocess_tool_call, Qwen3_5AgentTemplate._format_tool_calls) == patched
    native_template = make_template()
    encoded = native_template.encode(row((True, False)))
    text = native_template.tokenizer.decode(encoded["input_ids"], skip_special_tokens=False)
    assert text.count("<parameter=empty>\nnull\n</parameter>") == 2
    assert "<parameter=enabled>\ntrue\n</parameter>" in text
    assert "<parameter=disabled>\nfalse\n</parameter>" in text


def test_native_processor_save_does_not_restore_legacy_template(template, tmp_path):
    from transformers import AutoTokenizer, ProcessorMixin

    class TokenizerProcessor(ProcessorMixin):
        @classmethod
        def get_attributes(cls):
            return ["tokenizer"]

        def __init__(self, tokenizer, chat_template):
            super().__init__(tokenizer, chat_template=chat_template)

    class Template:
        def init_processor(self, processor):
            self.processor = processor
            self.tokenizer = processor.tokenizer

    legacy = (Path(MODEL) / "chat_template.jinja").read_text(encoding="utf-8")
    processor = TokenizerProcessor(template.tokenizer, legacy)
    install(agent_classes=(), template_class=Template)
    Template().init_processor(processor)
    assert processor.chat_template == processor.tokenizer.chat_template
    processor.save_pretrained(tmp_path)
    restored = AutoTokenizer.from_pretrained(tmp_path, local_files_only=True, trust_remote_code=False)
    assert restored.chat_template == template.tokenizer.chat_template

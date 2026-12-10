"""Pure-Python contract tests; actual Swift label checks run separately on CPU."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.train import ms_swift

install = ms_swift.tool_call_loss.install
_segmented_batch = ms_swift.tool_call_loss._segmented_batch


def call(text, loss=True, **extra):
    return {"role": "tool_call", "content": text, "loss": loss, **extra}


class AdditiveAgent:
    def _format_tool_calls(self, messages):
        return "\n".join(f"<call>{m['content']}</call>" for m in messages)

    def _format_tool_responses(self, assistant_content, messages):
        return assistant_content, [m["content"] for m in messages]


def template_class():
    class Template:
        template_backend = "swift"
        add_non_thinking_prefix = False
        template_meta = SimpleNamespace(non_thinking_prefix="<think></think>")
        agent_template = AdditiveAgent()

        def _preprocess_tool_call(self, inputs):
            # Model the installed Swift homogeneous-batch behavior.
            self.original_called = True
            i = 0
            while i < len(inputs.messages):
                if inputs.messages[i]["role"] != "tool_call":
                    i += 1
                    continue
                end = i + 1
                while end < len(inputs.messages) and inputs.messages[end]["role"] == "tool_call":
                    end += 1
                calls = inputs.messages[i:end]
                message = {"role": "assistant", "content": self.agent_template._format_tool_calls(calls)}
                for c in calls:
                    for key in ("loss", "loss_scale"):
                        if key in c and key not in message:
                            message[key] = c[key]
                inputs.messages[i:end] = [message]
                i += 1
    return Template


@pytest.fixture
def template():
    cls = template_class()
    install(cls)
    return cls()


@pytest.mark.parametrize("flags", [(True, False), (False, True), (True, False, True)])
def test_mixed_calls_preserve_exact_text_and_individual_flags(template, flags):
    calls = [call(str(i), flag) for i, flag in enumerate(flags)]
    observations = [{"role": "tool_response", "content": f"result{i}"} for i in range(len(flags))]
    original = template.agent_template._format_tool_calls(calls)
    inputs = SimpleNamespace(messages=deepcopy(calls + observations))
    template._preprocess_tool_call(inputs)
    assert template.original_called
    assert inputs.messages[0]["role"] == "assistant"
    assert "".join(inputs.messages[0]["content"]) == original
    assert inputs.messages[0]["loss"] == list(flags)
    assert inputs.messages[0]["loss_scale"] == [None] * len(flags)
    assert inputs.messages[1:] == observations


@pytest.mark.parametrize("flag", [True, False])
def test_uniform_batches_stay_native(template, flag):
    inputs = SimpleNamespace(messages=[call("a", flag), call("b", flag)])
    template._preprocess_tool_call(inputs)
    assert inputs.messages == [{"role": "assistant", "content": "<call>a</call>\n<call>b</call>", "loss": flag}]


def test_separate_batches_and_reasoning_are_not_reordered(template):
    reasoning = {"role": "assistant", "content": "THINK", "loss": True}
    observation = {"role": "tool_response", "content": "ERROR"}
    final = {"role": "assistant", "content": "FINAL", "loss": True}
    inputs = SimpleNamespace(messages=[reasoning, call("a"), call("b", False), observation,
                                      call("recovery"), final])
    template._preprocess_tool_call(inputs)
    assert inputs.messages[0] == reasoning
    assert inputs.messages[2] == observation
    assert inputs.messages[3]["content"] == "<call>recovery</call>"
    assert inputs.messages[-1] == final


@pytest.mark.parametrize("role", ["tool", "tool_response"])
def test_scalar_list_response_layout_difference_fails_before_replacement(template, role):
    class ReactCompatAgent(AdditiveAgent):
        def _format_tool_responses(self, assistant_content, messages):
            if "Action:" in assistant_content and "Action Input:" in assistant_content:
                return assistant_content + "\nObservation:", [m["content"] for m in messages]
            return assistant_content, [f"<response>{m['content']}</response>" for m in messages]

    template.agent_template = ReactCompatAgent()
    messages = [call("Action: example\nAction Input: {}"), call("normal", False),
                {"role": role, "content": "observation"}]
    inputs = SimpleNamespace(messages=deepcopy(messages))
    with pytest.raises(ValueError, match="tool-response layout"):
        template._preprocess_tool_call(inputs)
    assert inputs.messages == messages


def test_response_probe_does_not_mutate_original_observations(template):
    class MutatingAgent(AdditiveAgent):
        def _format_tool_responses(self, assistant_content, messages):
            messages[0]["content"] = "mutated probe"
            return assistant_content, ["same response"]

    template.agent_template = MutatingAgent()
    observation = {"role": "tool_response", "content": "original"}
    inputs = SimpleNamespace(messages=[call("a"), call("b", False), observation])
    template._preprocess_tool_call(inputs)
    assert observation["content"] == "original"


@pytest.mark.parametrize("marker", ["<think>literal</think>", "literal </think> suffix"])
def test_thinking_markup_inside_call_fails_closed(marker):
    with pytest.raises(ValueError, match="cannot safely segment </think>"):
        _segmented_batch(AdditiveAgent(), [call(marker), call("normal", False)])


def test_legacy_image_markup_inside_call_fails_closed():
    with pytest.raises(ValueError, match="cannot safely segment legacy <img>"):
        _segmented_batch(AdditiveAgent(), [call("<img>literal document</img>"), call("normal", False)])


def test_install_is_idempotent():
    cls = template_class()
    install(cls)
    patched = cls._preprocess_tool_call
    install(cls)
    assert cls._preprocess_tool_call is patched


def test_loss_scale_differences_are_also_preserved(template):
    inputs = SimpleNamespace(messages=[call("a", loss_scale=.5), call("b", loss_scale=1.)])
    template._preprocess_tool_call(inputs)
    assert inputs.messages[0]["loss_scale"] == [.5, 1.]
    assert inputs.messages[0]["loss"] == [True, True]


def test_nonadditive_format_fails_closed():
    class Nonadditive:
        def _format_tool_calls(self, messages):
            return "[" + ",".join(m["content"] for m in messages) + "]"
    with pytest.raises(ValueError, match="cannot preserve"):
        _segmented_batch(Nonadditive(), [call("a"), call("b", False)])


def test_jinja_fails_closed_for_mixed_batch(template):
    template.template_backend = "jinja"
    with pytest.raises(ValueError, match="template_backend swift"):
        template._preprocess_tool_call(SimpleNamespace(messages=[call("a"), call("b", False)]))


def test_non_thinking_prefix_mode_fails_closed(template):
    template.add_non_thinking_prefix = True
    with pytest.raises(ValueError, match="add_non_thinking_prefix false"):
        template._preprocess_tool_call(SimpleNamespace(messages=[call("a"), call("b", False)]))


def test_each_call_flag_is_validated_once(template, monkeypatch):
    original = ms_swift.tool_call_loss._flags
    checked = []

    def tracked(message):
        checked.append(message)
        return original(message)

    monkeypatch.setattr(ms_swift.tool_call_loss, "_flags", tracked)
    calls = [call("a"), call("b", False), call("c")]
    template._preprocess_tool_call(SimpleNamespace(messages=list(calls)))
    assert checked == calls


@pytest.mark.parametrize("homogeneous", [False, True])
@pytest.mark.parametrize("field,value", [("loss", [True]), ("loss", 1),
                                         ("loss_scale", float("nan")), ("loss_scale", -1)])
def test_invalid_flags_fail_closed(template, field, value, homogeneous):
    bad = call("a")
    bad[field] = value
    messages = [bad, deepcopy(bad) if homogeneous else call("b", False)]
    with pytest.raises(ValueError, match="Tool-call"):
        template._preprocess_tool_call(SimpleNamespace(messages=messages))

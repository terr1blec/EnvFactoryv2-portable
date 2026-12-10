"""Preserve per-call supervision when MS-Swift merges parallel tool calls.

Swift 4.3.1 keeps only the first call's loss flag in a parallel batch. This
adapter uses Swift's native segmented assistant-response representation instead.
It never splits a parallel batch into separate assistant/tool turns and verifies
that its rendered text is identical to the agent template's original output.
Load src/train/ms-swift/toolagent_plugin.py with --external_plugins when training
an export whose tool calls can have mixed loss flags.
"""
from copy import deepcopy
from functools import wraps
from math import isfinite


def _flags(message):
    loss = message.get("loss")
    scale = message.get("loss_scale")
    if loss is not None and type(loss) is not bool:
        raise ValueError("Tool-call loss must be a scalar boolean or absent")
    if scale is not None and (isinstance(scale, bool) or not isinstance(scale, (int, float))
                              or not isfinite(scale) or scale < 0):
        raise ValueError("Tool-call loss_scale must be a finite nonnegative scalar or absent")
    return loss, scale


def _segmented_batch(agent_template, messages):
    """Use exact native call renderings; fail closed for non-additive formats."""
    whole = agent_template._format_tool_calls(messages)
    pieces = [agent_template._format_tool_calls([message]) for message in messages]
    if not isinstance(whole, str) or any(not isinstance(piece, str) or not piece for piece in pieces):
        raise ValueError("Per-call masking requires nonempty text tool-call renderings")
    # Swift's Qwen normalization/history-thinking removal rewrites scalar
    # assistant text containing this marker but skips segmented content. Even
    # markup inside a string argument can trigger it; never silently change IDs.
    if "</think>" in whole:
        raise ValueError("Individual tool-call masks cannot safely segment </think> content")
    # Multimodal Qwen metadata also enables legacy image-tag rewriting for
    # text-only rows, before encoding. That scalar-only path skips lists too.
    if "<img>" in whole:
        raise ValueError("Individual tool-call masks cannot safely segment legacy <img> content")
    # Qwen3.5 / Qwen3-Coder and Hermes separate complete calls with a newline.
    for separator in ("\n", ""):
        if separator.join(pieces) == whole:
            return [pieces[0]] + [separator + piece for piece in pieces[1:]]
    raise ValueError(
        "This agent template cannot preserve individual tool-call loss flags without changing text; "
        "use a supported additive template (qwen3_5 or hermes)"
    )


def _validate_response_layout(agent_template, segments, responses):
    """Scalar and segmented calls must keep the same downstream response layout."""
    if not responses:
        return
    whole = "".join(segments)
    try:
        scalar_content, scalar_response = agent_template._format_tool_responses(whole, deepcopy(responses))
        list_content, list_response = agent_template._format_tool_responses(deepcopy(segments), deepcopy(responses))
    except Exception as exc:
        raise ValueError("Individual tool-call masks cannot preserve tool-response layout") from exc
    # Hermes/Qwen's ReAct compatibility branch tests substring membership on a
    # scalar but element membership on a list. Parameter text such as Action:
    # and Action Input: can thus change response wrappers merely by masking.
    # Reject rewrites too: their newly inserted text has no per-call loss owner.
    if scalar_content != whole or list_content != segments or scalar_response != list_response:
        raise ValueError("Individual tool-call masks cannot preserve tool-response layout")


def install(template_class=None):
    """Install an idempotent preprocessing adapter; import Swift only when used."""
    if template_class is None:
        from swift.template import Template
        template_class = Template
    original = template_class._preprocess_tool_call
    if getattr(original, "_toolagent_per_call_loss", False):
        return

    @wraps(original)
    def preprocess(self, inputs):
        messages = inputs.messages
        i = 0
        while i < len(messages):
            if messages[i]["role"] != "tool_call":
                i += 1
                continue
            end = i + 1
            while end < len(messages) and messages[end]["role"] == "tool_call":
                end += 1
            calls = messages[i:end]
            flags = [_flags(message) for message in calls]
            if any(flag != flags[0] for flag in flags[1:]):
                if self.template_backend != "swift":
                    raise ValueError("Individual tool-call masks require --template_backend swift")
                if getattr(self, "add_non_thinking_prefix", False) and getattr(
                        self.template_meta, "non_thinking_prefix", None):
                    raise ValueError(
                        "Individual tool-call masks require --add_non_thinking_prefix false; "
                        "otherwise Swift can treat segmented and scalar responses differently"
                    )
                agent_template = self.agent_template
                agent_template.template_meta = self.template_meta
                segmented = {"role": "assistant", "content": _segmented_batch(agent_template, calls),
                             "loss": [flag[0] for flag in flags],
                             "loss_scale": [flag[1] for flag in flags]}
                response_end = end
                while response_end < len(messages) and messages[response_end]["role"] in {"tool", "tool_response"}:
                    response_end += 1
                _validate_response_layout(agent_template, segmented["content"], messages[end:response_end])
                messages[i:end] = [segmented]
                i += 1
            else:
                i = end
        # Leave all homogeneous batches and non-tool-call handling native.
        return original(self, inputs)

    preprocess._toolagent_per_call_loss = True
    template_class._preprocess_tool_call = preprocess

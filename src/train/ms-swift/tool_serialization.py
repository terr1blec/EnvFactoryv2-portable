"""MS-Swift plugin: JSON null/bool spelling for Qwen3.5 / Qwen3-Coder.

The unified plugin installs this before the per-call loss adapter, keeping
whole-batch and single-call rendering identical. No third-party files are edited.
"""
from functools import wraps

from src.utils.qwen_tool_serialization import parameter_text, patch_tokenizer_chat_template


def _format_tool_calls(self, messages):
    parts = []
    for index, message in enumerate(messages):
        call = self._parse_tool_call(message["content"])
        parts.append(f"<tool_call>\n<function={call['name']}>\n")
        arguments = call.get("arguments", {})
        if not isinstance(arguments, dict):
            raise ValueError("Qwen tool-call arguments must be a JSON object")
        for key, value in arguments.items():
            parts.append(f"<parameter={key}>\n{parameter_text(value)}\n</parameter>\n")
        parts.append("</function>\n</tool_call>")
        if index != len(messages) - 1:
            # Swift 4.3.1 hardcodes a newline; newer versions expose the separator.
            parts.append(getattr(self, "tool_call_separator", "\n"))
    return "".join(parts)


_format_tool_calls._toolagent_json_literals = True


def install(agent_classes=None, template_class=None):
    """Install idempotently; lazy imports keep data export free of Swift/torch."""
    if agent_classes is None:
        from swift.agent_template.qwen3_coder import Qwen3CoderAgentTemplate, Qwen3_5AgentTemplate
        agent_classes = (Qwen3CoderAgentTemplate, Qwen3_5AgentTemplate)
    if template_class is None:
        from swift.template import Template
        template_class = Template
    for cls in agent_classes:
        if not getattr(cls._format_tool_calls, "_toolagent_json_literals", False):
            cls._format_tool_calls = _format_tool_calls

    original = template_class.init_processor
    if getattr(original, "_toolagent_json_literals", False):
        return

    @wraps(original)
    def init_processor(self, processor, *args, **kwargs):
        result = original(self, processor, *args, **kwargs)
        # ProcessorMixin saves its own template after the tokenizer, so both
        # must be patched; missing objects/templates are already safe no-ops.
        for attribute in ("tokenizer", "processor"):
            patch_tokenizer_chat_template(getattr(self, attribute, None))
        return result

    init_processor._toolagent_json_literals = True
    template_class.init_processor = init_processor

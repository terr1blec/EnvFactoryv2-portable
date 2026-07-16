import json
from typing import Any, Dict, List, Optional

from .tool_parser import DeepSeek_V4ToolParser, Qwen3ToolParser, Qwen35ToolParser


# Role mapping
QWEN3_ROLE_MAPPING = {
    "user": "user",
    "assistant": "assistant",
    "tool_call": "assistant",
    "tool_response": "user",
}


QWEN35_ROLE_MAPPING = {
    "user": "user",
    "assistant": "assistant",
    "tool_call": "assistant",
    "tool_response": "user",
}


DEEPSEEK_V4_ROLE_MAPPING = {
    "user": "user",
    "assistant": "assistant",
    "tool_call": "assistant",
    "tool_response": "user",
}


# System prompt template
# Adapted from https://huggingface.co/Qwen/Qwen3-8B/blob/main/tokenizer_config.json
QWEN3_TOOL_TEMPLATE = """{instruction}

# Tools

You may call one or more functions to assist with the user query.

You are provided with function signatures within <tools></tools> XML tags:
<tools>
{tools}
</tools>

For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:
<tool_call>
{{"name": <function-name>, "arguments": <args-json-object>}}
</tool_call>"""


# Adapted from https://huggingface.co/Qwen/Qwen3.5-9B/blob/main/chat_template.jinja
QWEN35_TOOL_TEMPLATE = """# Tools

You have access to the following functions:

<tools>
{tools}
</tools>

If you choose to call a function ONLY reply in the following format with NO suffix:

<tool_call>
<function=example_function_name>
<parameter=example_parameter_1>
value_1
</parameter>
<parameter=example_parameter_2>
This is the value for the second parameter
that can span
multiple lines
</parameter>
</function>
</tool_call>

<IMPORTANT>
Reminder:
- Function calls MUST follow the specified format: an inner <function=...></function> block must be nested within <tool_call></tool_call> XML tags
- Required parameters MUST be specified
- You may provide optional reasoning for your function call in natural language BEFORE the function call, but NOT after
- If there is no function call available, answer the question like normal with your current knowledge and do not tell the user about function calls
</IMPORTANT>

{instruction}"""


# Adapted from https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash/blob/main/encoding/README.md
DEEPSEEK_V4_TOOL_TEMPLATE = """{instruction}

## Tools

You have access to a set of tools to help answer the user's question. You can invoke tools by writing a "<tool_calls>" block like the following:

<tool_calls>
<invoke name="$TOOL_NAME">
<parameter name="$PARAMETER_NAME" string="true|false">$PARAMETER_VALUE</parameter>
...
</invoke>
<invoke name="$TOOL_NAME2">
...
</invoke>
</tool_calls>

String parameters should be specified as is and set `string="true"`. For all other types (numbers, booleans, arrays, objects), pass the value in JSON format and set `string="false"`.

If thinking_mode is enabled (triggered by <think>), you MUST output your complete reasoning inside <think>...</think> BEFORE any tool calls or final response.

Otherwise, output directly after </think> with tool calls or final response.

### Available Tool Schemas

{tools}

You MUST strictly follow the above defined tool name and parameter schemas to invoke tool calls."""


def render_tools(tools: List[Dict[str, Any]], mode: str = "json") -> str:
    if mode == "json":
        return "\n".join(json.dumps(tool, ensure_ascii=False) for tool in tools)
    if mode == "md" or mode == "markdown":
        blocks = []
        for tool in tools:
            fn = tool.get("function", tool)
            schema = fn.get("parameters") or {}
            properties = schema.get("properties") or {}
            required = set(schema.get("required") or [])
            lines = [f"## {fn.get('name', '')}", (fn.get("description") or "").strip()]
            for key, spec in properties.items():
                spec = spec or {}
                ptype = spec.get("type", "any")
                ptype = "|".join(map(str, ptype)) if isinstance(ptype, list) else str(ptype)
                head = f"- {key} ({ptype}{', required' if key in required else ''})"
                desc = " ".join((spec.get("description") or "").split())
                if desc:
                    head += f": {desc}"
                if spec.get("enum"):
                    head += f" [one of: {', '.join(map(str, spec['enum']))}]"
                lines.append(head)
            if not properties:
                lines.append("- (no parameters)")
            blocks.append("\n".join(line for line in lines if line))
        return "\n\n".join(blocks)
    raise NotImplementedError(f"Unsupported mode '{mode}' for render_tools. Use 'json' or 'md'.")


class ToolTemplate:
    """Base tool template for rendering system prompt."""
    role_mapping: Dict[str, str] = {}
    tool_template: str = ""
    tool_parser: Any = None

    @classmethod
    def build_system(
        cls,
        instruction: str = "",
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """Render the system prompt."""
        instruction = instruction.strip()
        if not tools:
            return instruction
        system = cls.tool_template.format(instruction=instruction, tools=render_tools(tools))
        return system.strip()


class Qwen3_Template(ToolTemplate):
    role_mapping = QWEN3_ROLE_MAPPING
    tool_template = QWEN3_TOOL_TEMPLATE
    tool_parser = Qwen3ToolParser()


class Qwen35_Template(ToolTemplate):
    role_mapping = QWEN35_ROLE_MAPPING
    tool_template = QWEN35_TOOL_TEMPLATE
    tool_parser = Qwen35ToolParser()


class DeepSeek_V4_Template(ToolTemplate):
    role_mapping = DEEPSEEK_V4_ROLE_MAPPING
    tool_template = DEEPSEEK_V4_TOOL_TEMPLATE
    tool_parser = DeepSeek_V4ToolParser()


def get_template(model_family: str = "Qwen3"):
    if model_family == "Qwen3":
        return Qwen3_Template
    elif model_family == "Qwen3.5":
        return Qwen35_Template
    elif model_family == "DeepSeek-V4":
        return DeepSeek_V4_Template
    else:
        raise NotImplementedError(f"Unknown model family: {model_family}")

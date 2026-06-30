import json
from typing import Any, Dict, List, Optional

from .tool_parser import HermesToolParser, XMLToolParser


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


# System prompt template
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


def render_tools(tools: List[Dict[str, Any]], mode: str = "json") -> str:
    if mode == "json":
        return "\n".join(json.dumps(tool, ensure_ascii=False) for tool in tools)
    elif mode == "md" or mode == "markdown":
        pass
    else:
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
    tool_parser = HermesToolParser()


class Qwen35_Template(ToolTemplate):
    role_mapping = QWEN35_ROLE_MAPPING
    tool_template = QWEN35_TOOL_TEMPLATE
    tool_parser = XMLToolParser()


def get_template(model_family: str = "Qwen3"):
    if model_family == "Qwen3":
        return Qwen3_Template
    elif model_family == "Qwen3.5":
        return Qwen35_Template
    else:
        raise NotImplementedError(f"Unknown model family: {model_family}")

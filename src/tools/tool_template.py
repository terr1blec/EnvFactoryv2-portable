import json
from inspect import isawaitable
from typing import Any, Dict, List, Optional

from .tool_parser import (
    DeepSeek_V4ToolParser,
    GLM53ToolParser,
    NativeToolCall,
    RESPONSES_TOOL_FORMATS,
    ResponsesToolParser,
    Qwen3ToolParser,
    Qwen35ToolParser,
)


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

String parameters use `string="true"` and literal text. Numbers, booleans, arrays and objects
use `string="false"` and valid JSON. Write opening <invoke> and <parameter> tags before their
closing tags; close every parameter, invoke and tool_calls block. Omit unused optional arguments.
Use this one format for public calls; do not put calls inside the final output packet.

### Available Tool Schemas

{tools}

You MUST strictly follow the above defined tool name and parameter schemas to invoke tool calls."""


# Adapted from https://huggingface.co/zai-org/GLM-5.3-Flash/blob/main/chat_template.jinja
GLM53_TOOL_TEMPLATE = """{instruction}

# Tools

You may call one or more functions to assist with the user query.

You are provided with function signatures within <tools></tools> XML tags:
<tools>
{tools}
</tools>

For each function call, output the function name and arguments within the following XML format:
<tool_call>{{function-name}}<arg_key>{{arg-key-1}}</arg_key><arg_value>{{arg-value-1}}</arg_value><arg_key>{{arg-key-2}}</arg_key><arg_value>{{arg-value-2}}</arg_value>...</tool_call>"""


def render_tools(tools: List[Dict[str, Any]], mode: str = "json", *, exporter_version: int = 2) -> str:
    from .tool_schema import validate_schema_exporter_version
    validate_schema_exporter_version(exporter_version)
    if mode == "json":
        return "\n".join(json.dumps(tool, ensure_ascii=False) for tool in tools)
    if mode == "compact":
        lines = []
        for tool in tools:
            fn = tool.get("function", tool)
            schema = fn.get("parameters") or {}
            properties = schema.get("properties") or {}
            required = set(schema.get("required") or [])
            parameters = []
            for key, spec in properties.items():
                spec = spec or {}
                ptype = spec.get("type", "any")
                ptype = "|".join(map(str, ptype)) if isinstance(ptype, list) else str(ptype)
                suffix = "" if key in required else "?"
                enum = spec.get("enum")
                if enum:
                    ptype = "|".join(map(str, enum))
                parameters.append(f"{key}{suffix}: {ptype}")
            signature = ", ".join(parameters)
            description = " ".join((fn.get("description") or "").split())
            line = f"- {fn.get('name', '')}({signature})"
            lines.append(f"{line}: {description}" if description else line)
        return "\n".join(lines)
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
            if exporter_version != 1 and properties:
                lines.append("Parameters JSON Schema:\n```json\n" + json.dumps(schema, ensure_ascii=False) + "\n```")
            blocks.append("\n".join(line for line in lines if line))
        return "\n\n".join(blocks)
    raise NotImplementedError(
        f"Unsupported mode '{mode}' for render_tools. Use 'json', 'compact', or 'md'."
    )


class ToolTemplate:
    """Base tool template for rendering system prompt."""
    tool_template: str = ""
    tool_parser: Any = None
    native_tool_calls: bool = False
    responses_api: bool = False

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
    tool_template = QWEN3_TOOL_TEMPLATE
    tool_parser = Qwen3ToolParser()


class NativeToolTemplate(ToolTemplate):
    """Adapt environment schemas to SDK function tools, independently of transport."""

    native_tool_calls = True
    tool_parser = ResponsesToolParser()

    @classmethod
    def build_system(cls, instruction="", tools=None) -> str:
        return instruction.strip()

    @staticmethod
    def build_tools(tools: list, call_tool) -> list:
        from agents import FunctionTool

        def handler(name):
            async def invoke(context, arguments):
                try:
                    if not isinstance(json.loads(arguments), dict):
                        raise ValueError("Tool arguments must be a JSON object")
                except (TypeError, ValueError) as exc:
                    return json.dumps({"error": str(exc)})
                result = call_tool(NativeToolCall(
                    name=name, arguments=arguments, call_id=context.tool_call_id,
                ))
                return await result if isawaitable(result) else result
            return invoke

        functions = []
        for tool in tools:
            if tool.get("type", "function") != "function":
                raise ValueError("Native tool adapter requires function schemas")
            fn = tool.get("function", tool)
            functions.append(FunctionTool(
                name=fn["name"], description=fn.get("description", ""),
                params_json_schema=fn.get("parameters", {"type": "object", "properties": {}}),
                on_invoke_tool=handler(fn["name"]), strict_json_schema=fn.get("strict", False),
            ))
        return functions

    @staticmethod
    def pause_after_tools(context, results):
        from agents.agent import ToolsToFinalOutputResult

        # Return control to the host after each tool batch.
        return ToolsToFinalOutputResult(is_final_output=True, final_output="")


class ResponsesToolTemplate(NativeToolTemplate):
    responses_api = True


class Qwen35_Template(ToolTemplate):
    tool_template = QWEN35_TOOL_TEMPLATE
    tool_parser = Qwen35ToolParser()


class DeepSeek_V4_Template(ToolTemplate):
    tool_template = DEEPSEEK_V4_TOOL_TEMPLATE
    tool_parser = DeepSeek_V4ToolParser()


class GLM53Flash_Template(ToolTemplate):
    tool_template = GLM53_TOOL_TEMPLATE
    tool_parser = GLM53ToolParser()

    @classmethod
    def build_system(
        cls,
        instruction: str = "",
        tools: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        # The official GLM template renders the inner function schema rather
        # than the outer OpenAI {"type": "function", "function": ...} wrapper.
        function_tools = [tool.get("function", tool) for tool in tools or []]
        return super().build_system(instruction, function_tools)


def get_template(model_family: str = "Qwen3"):
    if model_family == "Qwen3":
        return Qwen3_Template
    elif model_family == "Qwen3.5":
        return Qwen35_Template
    elif model_family == "DeepSeek-V4":
        return DeepSeek_V4_Template
    elif model_family == "Native":
        return NativeToolTemplate
    elif model_family in ("GLM-5.3-Flash", "GLM5.3-Flash"):
        return GLM53Flash_Template
    elif model_family in ("MiMo", "MiMo-v2.6", "mimo", "mimo-v2.6"):
        return Qwen35_Template
    elif model_family.lower() in RESPONSES_TOOL_FORMATS:
        return ResponsesToolTemplate
    else:
        raise NotImplementedError(f"Unknown model family: {model_family}")

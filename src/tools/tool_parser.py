import json
import logging
import os

import re

from abc import ABC, abstractmethod

from dotenv import load_dotenv
from pydantic import BaseModel

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))
load_dotenv()


class ToolCall(BaseModel):
    name: str
    arguments: str


class ToolParser(ABC):
    tool_call_start_token: str = ""
    tool_call_end_token: str = ""

    @abstractmethod
    def extract_tool_calls(self, text: str, tools: list = None) -> list:
        """Extract tool calls from text."""
        raise NotImplementedError

    @abstractmethod
    def format_tool_responses(self, responses: list) -> str:
        """"Format tool responses."""
        raise NotImplementedError


class Qwen3ToolParser(ToolParser):
    """JSON tool call structure support for Qwen3.
    Adapted from https://github.com/verl-project/verl/blob/main/verl/experimental/agent_loop/tool_parser.py

    Example:
        Input text::
            <tool_call>{"name": "get_weather", "arguments": {"location": "Beijing", "unit": "celsius"}}</tool_call>

        Extracted::
            ToolCall(name="get_weather", arguments='{"location": "Beijing", "unit": "celsius"}')
    """

    def __init__(self):
        self.tool_call_start_token: str = "<tool_call>"
        self.tool_call_end_token: str = "</tool_call>"
        self.tool_call_regex = re.compile(r"<tool_call>(.*?)</tool_call>", re.DOTALL)

    def extract_tool_calls(self, text, tools=None) -> list:
        matches = self.tool_call_regex.findall(text)
        tool_calls = []
        for match in matches:
            try:
                tool_call = json.loads(match)
                name, arguments = tool_call["name"], tool_call["arguments"]
                tool_calls.append(ToolCall(name=name, arguments=json.dumps(arguments, ensure_ascii=False)))
            except Exception as e:
                logger.error(f"⚠️ Failed to parse JSON tool calls: {e}")

        return tool_calls

    def format_tool_responses(self, responses: list) -> str:
        return "\n".join(f"<tool_response>\n{r}\n</tool_response>" for r in responses)


class DeepSeek_V4ToolParser(ToolParser):
    """Tool call support for DeepSeek-V4.
    Adapted from https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash/blob/main/encoding/README.md

    Example:
        Input text::
            <｜DSML｜tool_calls>
            <｜DSML｜invoke name="get_weather">
            <｜DSML｜parameter name="location" string="true">Beijing</｜DSML｜parameter>
            <｜DSML｜parameter name="days" string="false">5</｜DSML｜parameter>
            </｜DSML｜invoke>
            </｜DSML｜tool_calls>

        Extracted::
            ToolCall(name="get_weather", arguments='{"location": "Beijing", "days": 5}')
    """

    def __init__(self):
        self.tool_call_start_token: str = "<｜DSML｜tool_calls>"
        self.tool_call_end_token: str = "</｜DSML｜tool_calls>"
        self.invoke_regex = re.compile(
            r"<｜DSML｜invoke\s+name=\"(?P<name>[^\"]+)\"\s*>(?P<body>.*?)</｜DSML｜invoke>",
            re.DOTALL,
        )
        self.parameter_regex = re.compile(
            r"<｜DSML｜parameter\s+name=\"(?P<key>[^\"]+)\"\s+string=\"(?P<is_str>true|false)\"\s*>"
            r"(?P<value>.*?)</｜DSML｜parameter>",
            re.DOTALL,
        )

    def extract_tool_calls(self, text, tools=None) -> list:
        tool_calls = []
        for invoke in self.invoke_regex.finditer(text):
            name = invoke.group("name")
            body = invoke.group("body")
            arguments = {}
            params = list(self.parameter_regex.finditer(body))
            if params:
                for param in params:
                    key = param.group("key")
                    raw = param.group("value")
                    if param.group("is_str") == "true":
                        # string="true" -> value is a raw string, kept verbatim.
                        arguments[key] = raw
                    else:
                        # string="false" -> value is JSON. Fall back to the raw
                        # string on invalid JSON so one bad parameter does not
                        # discard the whole tool call.
                        try:
                            arguments[key] = json.loads(raw)
                        except Exception:
                            logger.error(f"⚠️ Parameter '{key}' is not valid JSON, keeping raw string")
                            arguments[key] = raw
            else:
                # Direct-JSON body variant: <｜DSML｜invoke ...>{...}</｜DSML｜invoke>
                try:
                    parsed = json.loads(body.strip())
                    if not isinstance(parsed, dict):
                        raise ValueError("tool call body is not a JSON object")
                    arguments = parsed
                except Exception as e:
                    logger.error(f"⚠️ Failed to parse DeepSeek tool call body: {e}")
                    continue
            tool_calls.append(ToolCall(name=name, arguments=json.dumps(arguments, ensure_ascii=False)))

        return tool_calls

    def format_tool_responses(self, responses: list) -> str:
        # V4 merges tool results into the user turn wrapped in <tool_result> tags.
        return "\n".join(f"<tool_result>{r}</tool_result>" for r in responses)


class Qwen35ToolParser(ToolParser):
    """XML tool call structure support for Qwen3.5.
    Adapted from https://github.com/verl-project/verl/blob/main/verl/experimental/agent_loop/tool_parser.py

    Example:
        Input text::
            <tool_call>
              <function=get_weather>
                <parameter=location>Beijing</parameter>
                <parameter=unit>celsius</parameter>
              </function>
            </tool_call>

        Extracted::
            ToolCall(name="get_weather", arguments='{"location": "Beijing", "unit": "celsius"}')
    """
    def __init__(self):
        self.tool_call_start_token: str = "<tool_call>"
        self.tool_call_end_token: str = "</tool_call>"
        self.tool_call_regex = re.compile(r"<tool_call>(.*?)</tool_call>", re.DOTALL)
        self.function_regex = re.compile(r"<function=([^>\n]+)>(.*?)</function>", re.DOTALL)
        self.parameter_regex = re.compile(r"<parameter=([^>\n]+)>(.*?)</parameter>", re.DOTALL)

    @staticmethod
    def _param_types(tools) -> dict:
        """Map {function_name: {param_name: json_schema_type}} from tool schemas."""
        types = {}
        for tool in tools or []:
            fn = tool.get("function", tool)
            name = fn.get("name")
            props = (fn.get("parameters") or {}).get("properties") or {}
            if name:
                types[name] = {k: v.get("type") for k, v in props.items()}
        return types

    @staticmethod
    def _strip_newlines(value: str) -> str:
        # Remove a single leading/trailing newline (mirrors the reference parser)
        # rather than .strip(), so intentional whitespace in multi-line values
        # (which the template explicitly allows) is preserved.
        if value.startswith("\n"):
            value = value[1:]
        if value.endswith("\n"):
            value = value[:-1]
        return value

    @staticmethod
    def _coerce(value: str, schema_type):
        """Convert a raw string value to its schema type.

        The XML format is untyped on the wire (int 5 and str "5" look identical),
        so the tool schema is needed to decode correctly. Without a schema, fall
        back to best-effort JSON parsing (keeps genuine strings as strings).
        """
        t = (schema_type or "").strip().lower()
        if t in ("string", "str", "text", "enum"):
            return value
        if t.startswith("int"):
            try:
                return int(value)
            except Exception:
                return value
        if t.startswith("num") or t.startswith("float"):
            try:
                f = float(value)
                return int(f) if f.is_integer() else f
            except Exception:
                return value
        if t in ("boolean", "bool"):
            return value.strip().lower() == "true"
        # object / array / unknown (no schema): try JSON, else keep raw string.
        try:
            return json.loads(value)
        except Exception:
            return value

    def extract_tool_calls(self, text, tools=None) -> list:
        param_types = self._param_types(tools)
        matches = self.tool_call_regex.findall(text)
        tool_calls = []
        for match in matches:
            content = match.strip()
            try:
                for func_match in self.function_regex.finditer(content):
                    name = func_match.group(1).strip()
                    params_body = func_match.group(2)
                    schema = param_types.get(name, {})
                    arguments = {}
                    for key, value in self.parameter_regex.findall(params_body):
                        key = key.strip()
                        arguments[key] = self._coerce(self._strip_newlines(value), schema.get(key))
                    tool_calls.append(ToolCall(name=name, arguments=json.dumps(arguments, ensure_ascii=False)))
            except Exception as e:
                logger.error(f"⚠️ Failed to parse XML tool calls: {e}")

        return tool_calls

    def format_tool_responses(self, responses: list) -> str:
        return "\n".join(f"<tool_response>\n{r}\n</tool_response>" for r in responses)



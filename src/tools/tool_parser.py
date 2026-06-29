import json
import logging
import os

import re

from dotenv import load_dotenv
from pydantic import BaseModel

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))
load_dotenv()


def get_tool_parser(tool_parser_name: str = "hermes"):
    if tool_parser_name == "hermes":
        return HermesToolParser()
    elif tool_parser_name == "xml":
        return XMLToolParser()
    else:
        raise NotImplementedError


class ToolCall(BaseModel):
    name: str
    arguments: str


class HermesToolParser:
    """JSON tool call structure support for Qwen3.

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

    def extract_tool_calls(self, text) -> list:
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


class XMLToolParser:
    """XML tool call structure support for Qwen3.5.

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
        self.function_regex = re.compile(r"<function=(\w+)>(.*?)</function>", re.DOTALL)
        self.parameter_regex = re.compile(r"<parameter=(\w+)>(.*?)</parameter>", re.DOTALL)

    def extract_tool_calls(self, text) -> list:
        matches = self.tool_call_regex.findall(text)
        tool_calls = []
        for match in matches:
            content = match.strip()
            try:
                func_match = self.function_regex.search(content)
                if func_match:
                    name = func_match.group(1)
                    params_body = func_match.group(2)
                    param_matches = self.parameter_regex.findall(params_body)
                    arguments = {k: v.strip() for k, v in param_matches}
                    tool_calls.append(ToolCall(name=name, arguments=json.dumps(arguments, ensure_ascii=False)))
                    continue
            except Exception as e:
                logger.error(f"⚠️ Failed to parse XML tool calls: {e}")

        return tool_calls

    def format_tool_responses(self, responses: list) -> str:
        return "\n".join(f"<tool_response>\n{r}\n</tool_response>" for r in responses)



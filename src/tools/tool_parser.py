import ast
import json
import logging
import math
import os

import re

from abc import ABC, abstractmethod
from functools import lru_cache

from pydantic import BaseModel

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

_JSON_SCALARS = (str, int, float, bool)
_STRING_SCHEMA_TYPES = frozenset(("string", "str", "text", "varchar", "char", "enum"))

_CHATML_MARKUP_RE = re.compile(r"<\|endoftext\|>|<\|im_end\|>|<\|im_start\|>(?:system|user|assistant)\n?")
_DEEPSEEK_MARKUP_RE = re.compile(r"<｜begin▁of▁sentence｜>|<｜end▁of▁sentence｜>|<｜User｜>|<｜Assistant｜>")

_GLM_MARKUP_RE = re.compile(
    r"\[gMASK\]|<sop>|<\|(?:system|user|assistant|observation)\|>"
    r"|<\|(?:begin|end)_of_(?:image|video|audio)\|>|<\|image\|>"
)

_DSML_TOKEN = r"[｜|]{1,2}DSML[｜|]{1,2}"


def _assistant_action_bounds(text: str, start_token: str, end_token: str) -> tuple[int, int]:
    """Exclude reasoning while preserving literal think tags in call arguments."""
    wrappers = [
        (start, end)
        for start, end, _, _ in _tool_call_blocks(text, start_token, end_token)
        if text.endswith(end_token, start, end)
    ]
    reasoning = [
        match for match in re.finditer(r"</?think>", text)
        if not any(start <= match.start() < end for start, end in wrappers)
    ]
    start = max((match.end() for match in reasoning if match.group() == "</think>"), default=0)
    end = next((match.start() for match in reasoning if match.group() == "<think>" and match.start() >= start), len(text))
    return start, end


def _tool_call_blocks(text: str, start_token: str, end_token: str):
    """Yield non-overlapping wrapper spans, including unfinished wrappers."""
    if not start_token or not end_token:
        return
    start, end = 0, len(text)
    while start < end:
        begin = text.find(start_token, start, end)
        if begin < 0:
            return
        content_start = begin + len(start_token)
        close = text.find(end_token, content_start, end)
        content_end = close if close >= 0 else end
        block_end = close + len(end_token) if close >= 0 else end
        yield begin, block_end, content_start, content_end
        start = block_end


def _to_jsonable(value):
    """Narrow an ``ast.literal_eval`` result to something ``json.dumps`` accepts."""
    if value is None or isinstance(value, _JSON_SCALARS):
        return value
    if isinstance(value, (set, frozenset)):
        return sorted((_to_jsonable(v) for v in value), key=repr)
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _to_jsonable(v) for k, v in value.items()}
    raise TypeError(f"{type(value).__name__} is not JSON representable")


class ToolCall(BaseModel):
    name: str
    arguments: str


class ToolParser(ABC):
    tool_call_start_token: str = "<tool_call>"
    tool_call_end_token: str = "</tool_call>"
    tool_response_start_token: str = "<tool_response>"
    tool_response_end_token: str = "</tool_response>"
    chat_markup_regex: re.Pattern = _CHATML_MARKUP_RE

    @abstractmethod
    def extract_tool_calls(self, text: str, tools: list = None) -> list:
        """Extract tool calls from text."""
        raise NotImplementedError

    @abstractmethod
    def format_tool_responses(self, responses: list) -> str:
        """"Format tool responses."""
        raise NotImplementedError

    @staticmethod
    def _normalize_responses(responses: list) -> list:
        """Normalize tool responses to result strings."""
        return [r.get("result", "") if isinstance(r, dict) else r for r in responses]

    def strip_tool_calls(self, text: str) -> str:
        """Remove tool-call markup from text, keeping only the natural-language content."""
        start, end = self.tool_call_start_token, self.tool_call_end_token
        if not text or not start or not end:
            return (text or "").strip()
        # Manual scan instead of a `start.*?end` regex: degenerate output with thousands
        # of unmatched start tokens makes the regex re-scan to end-of-string from every
        # one of them (quadratic); here an unmatched start ends the sweep in one pass.
        parts, pos = [], 0
        while True:
            s = text.find(start, pos)
            if s == -1:
                parts.append(text[pos:])
                break
            e = text.find(end, s + len(start))
            if e == -1:
                parts.append(text[pos:])
                break
            parts.append(text[pos:s])
            pos = e + len(end)
        return "".join(parts).strip()

    def count_tool_call_attempts(self, text: str) -> int:
        """Count tool-call attempts in text, parseable or not."""
        return text.count(self.tool_call_start_token)

    def malformed_call_spans(self, text: str, tools: list = None) -> list[tuple[int, int]]:
        """Character spans rejected by this parser, on assistant output only."""
        action_start, action_end = _assistant_action_bounds(text, self.tool_call_start_token, self.tool_call_end_token)
        return [
            (start, end)
            for start, end, _, _ in _tool_call_blocks(text, self.tool_call_start_token, self.tool_call_end_token)
            if action_start <= start < end <= action_end and not self.extract_tool_calls(text[start:end], tools)
        ]

    def reconstruct_trajectory(self, text: str, tools: list = None) -> list:
        """Reconstruct the tool-calling trajectory from text."""
        start, end = self.tool_response_start_token, self.tool_response_end_token
        response_regex = None
        if start and end:
            opener = re.escape(start[:-1]) + r"([^>]*)>" if start.endswith(">") else re.escape(start) + r"()"
            response_regex = re.compile(opener + r"(.*?)" + re.escape(end), re.DOTALL)

        trajectory = []

        def append_assistant(segment: str) -> None:
            segment = self.chat_markup_regex.sub("", segment).strip()
            if not segment:
                return
            calls = self.extract_tool_calls(segment, tools)
            trajectory.append({
                "role": "assistant",
                "content": self.strip_tool_calls(segment) if calls else segment,
                "reasoning_content": "",
                "tools": [{"name": c.name, "arguments": c.arguments} for c in calls] or None,
            })

        pos = 0
        for m in (response_regex.finditer(text) if response_regex else []):
            append_assistant(text[pos:m.start()])
            name = re.search(r'name="([^"]*)"', m.group(1) or "")
            response = {"name": name.group(1) if name else "", "result": m.group(2).strip()}
            if trajectory and trajectory[-1]["role"] == "tool":
                trajectory[-1]["tools"].append(response)
            else:
                trajectory.append({"role": "tool", "content": "", "tools": [response]})

            if not response["name"] and len(trajectory) >= 2 and trajectory[-2]["role"] == "assistant":
                calls = trajectory[-2].get("tools") or []
                idx = len(trajectory[-1]["tools"]) - 1
                if idx < len(calls):
                    response["name"] = calls[idx].get("name", "")
            pos = m.end()
        append_assistant(text[pos:])
        return trajectory

    def is_tool_call_attempt(self, text: str) -> bool:
        """Check whether text includes tool calls"""
        return bool(self.tool_call_start_token) and self.tool_call_start_token in text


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
        self.tool_response_start_token: str = "<tool_response>"
        self.tool_response_end_token: str = "</tool_response>"
        self.chat_markup_regex = _CHATML_MARKUP_RE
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
        return "\n".join(
            f"<tool_response>\n{result}\n</tool_response>"
            for result in self._normalize_responses(responses)
        )


class NativeToolCall(ToolCall):
    call_id: str


RESPONSES_TOOL_FORMATS = (
    "responses", "gpt6", "gpt-6", "gpt6_luna", "gpt-6-luna", "gpt6_sol", "gpt-6-sol", "gpt-6.1-sol",
)


class ResponsesToolParser(ToolParser):
    """Read native function calls; SDK sessions retain the original Responses items."""

    tool_call_start_token = ""
    tool_call_end_token = ""
    tool_response_start_token = ""
    tool_response_end_token = ""

    @staticmethod
    def items(output) -> list:
        if isinstance(output, str) or output is None:
            return []
        items = getattr(output, "new_items", getattr(output, "output", output))
        if not isinstance(items, list):
            raise TypeError("Expected structured Responses output items")
        return [
            raw if isinstance(raw, dict) else raw.model_dump()
            for item in items
            for raw in [getattr(item, "raw_item", item)]
        ]

    def extract_tool_calls(self, output, tools=None) -> list:
        return [
            NativeToolCall.model_validate(item)
            for item in self.items(output)
            if item.get("type") == "function_call"
        ]

    def format_tool_responses(self, responses: list) -> list:
        return [
            {
                "type": "function_call_output",
                "call_id": response["call_id"],
                "output": response["result"] if isinstance(response["result"], str)
                else json.dumps(response["result"], ensure_ascii=False, allow_nan=False),
            }
            for response in responses
        ]

    def count_tool_call_attempts(self, output) -> int:
        return sum(item.get("type") == "function_call" for item in self.items(output))

    def is_tool_call_attempt(self, output) -> bool:
        return bool(self.count_tool_call_attempts(output))

    def reconstruct_trajectory(self, output, tools=None) -> list:
        if isinstance(output, str):
            raise TypeError("Expected structured Responses output items, not a text transcript")
        trajectory = []
        pending = {}
        seen = set()

        def assistant_step():
            if not trajectory or trajectory[-1]["role"] != "assistant":
                trajectory.append({"role": "assistant", "content": "", "reasoning_content": "", "tools": []})
            return trajectory[-1]

        for item in self.items(output):
            kind = item.get("type")
            if kind == "function_call":
                call = NativeToolCall.model_validate(item).model_dump()
                if call["call_id"] in seen:
                    raise ValueError(f"Duplicate native tool call id: {call['call_id']}")
                seen.add(call["call_id"])
                pending[call["call_id"]] = call["name"]
                assistant_step()["tools"].append(call)
            elif kind == "function_call_output":
                if item["call_id"] not in pending:
                    raise ValueError(f"Unmatched native tool result: {item['call_id']}")
                if not trajectory or trajectory[-1]["role"] != "tool":
                    trajectory.append({"role": "tool", "content": "", "tools": []})
                trajectory[-1]["tools"].append({
                    "name": pending.pop(item["call_id"]),
                    "call_id": item["call_id"], "result": item["output"],
                })
            elif kind == "message" and item.get("role") == "assistant":
                content = "\n".join(
                    part["text"] for part in item.get("content", [])
                    if part.get("type") == "output_text"
                )
                step = assistant_step()
                step["content"] = "\n".join(text for text in (step["content"], content) if text)
            elif kind == "reasoning":
                summary = "\n".join(part["text"] for part in item.get("summary", []) if part.get("type") == "summary_text")
                if summary:
                    step = assistant_step()
                    step["reasoning_content"] = "\n".join(text for text in (step["reasoning_content"], summary) if text)
        if pending:
            raise ValueError("Native trajectory has tool calls without results")
        # Host replay pairs results positionally, so restore call order.
        for index, step in enumerate(trajectory):
            if step["role"] != "tool":
                continue
            calls = trajectory[index - 1]["tools"]
            results = {result["call_id"]: result for result in step["tools"]}
            if set(results) != {call["call_id"] for call in calls}:
                raise ValueError("Native trajectory has an incomplete tool batch")
            step["tools"] = [results[call["call_id"]] for call in calls]
        return trajectory


class DeepSeek_V4ToolParser(ToolParser):
    """Tool call support for DeepSeek-V4.
    Adapted from https://huggingface.co/deepseek-ai/DeepSeek-V4-Flash/blob/main/encoding/README.md

    Example:
        Input text::
            <tool_calls>
            <invoke name="get_weather">
            <parameter name="location" string="true">Beijing</parameter>
            <parameter name="days" string="false">5</parameter>
            </invoke>
            </tool_calls>

        Extracted::
            ToolCall(name="get_weather", arguments='{"location": "Beijing", "days": 5}')
    """

    def __init__(self):
        self.tool_call_start_token: str = "<tool_calls>"
        self.tool_call_end_token: str = "</tool_calls>"
        self.tool_response_start_token: str = "<tool_result>"
        self.tool_response_end_token: str = "</tool_result>"
        self.chat_markup_regex = _DEEPSEEK_MARKUP_RE
        # Second alternative accepts the self-closing parameter-less form
        # <invoke name="f" /> (body group is then None).
        self.invoke_regex = re.compile(
            r"<invoke\s+name=\"(?P<name>[^\"]+)\"\s*(?:/>|>(?P<body>.*?)</invoke>)",
            re.DOTALL,
        )
        # string="..." is optional: updated checkpoints sometimes omit it
        # (values then decode best-effort: JSON if valid, else raw string).
        self.parameter_regex = re.compile(
            r"<parameter\s+name=\"(?P<key>[^\"]*)\"(?:\s+string=\"(?P<is_str>true|false)\")?\s*>"
            r"(?P<value>.*?)</parameter>",
            re.DOTALL,
        )
        # DSML normalization (see class docstring), applied in this order so the
        # more specific shapes win before the generic ones.
        # A parameter garbled into a name/value pair (`<｜DSML｜name>key</｜DSML｜name>
        # <string>value</string>`) must be rewritten before `_dsml_header_re`, which
        # would misread the name tag as an invoke header and truncate the invoke body.
        # The optional middle pair absorbs a `string="..."` attribute garbled into its
        # own name pair (`<｜DSML｜name>string</｜DSML｜name>`) between the key and value.
        self._dsml_param_pair_re = re.compile(
            rf"<{_DSML_TOKEN}name>\s*(?P<key>[^<>\n]+?)\s*</{_DSML_TOKEN}name>"
            rf"(?:\s*<{_DSML_TOKEN}name>\s*string\s*</{_DSML_TOKEN}name>)?"
            rf"\s*<(?:{_DSML_TOKEN})?string>(?P<value>.*?)</(?:{_DSML_TOKEN})?string>",
            re.DOTALL,
        )
        self._dsml_header_re = re.compile(
            rf"<{_DSML_TOKEN}name>\s*([^<>\n]+?)\s*</{_DSML_TOKEN}name>"
        )
        # The optional word absorbs corrupted keyword residue between the DSML token
        # and `name=` (observed: `<｜｜DSML｜｜alue name="...">`, `<｜｜DSML｜｜lve name="...">`).
        # Canonical names are excluded: `<｜DSML｜parameter name=...>` must reach
        # `_dsml_prefix_re`, not be reclassified here by the `string=` heuristic.
        self._dsml_keyword_re = re.compile(
            rf"<{_DSML_TOKEN}\s*(?:(?!(?:tool_calls|invoke|parameter)\b)[A-Za-z_]+\s+)?(name=\"[^\"]*\"[^<>]*)>"
        )
        self._dsml_tag_prefix_re = re.compile(
            rf"(?P<open></?){_DSML_TOKEN}\s*"
            rf"(?P<tag>tool_calls|calls|invoke|parameter)\b"
        )
        self._dsml_splice_re = re.compile(rf"(?<=[A-Za-z_]){_DSML_TOKEN}(?=[A-Za-z_])")
        # Bare `</｜DSML｜>` and corrupted-word closers (`</｜｜DSML｜｜alue>`, matching the
        # corrupted openers above) both close the innermost open tag; canonical-name
        # closers were already rewritten by `_dsml_prefix_re` when this runs.
        self._dsml_bare_close_re = re.compile(rf"</{_DSML_TOKEN}[A-Za-z_]*>")
        self._dsml_tag_scan_re = re.compile(
            rf"</{_DSML_TOKEN}[A-Za-z_]*>|</?(?:tool_calls|invoke|parameter)\b[^<>]*>"
        )
        self._dsml_any_re = re.compile(rf"<{_DSML_TOKEN}")
        self._dsml_residue_re = re.compile(rf"</?{_DSML_TOKEN}[^<>\n]*>?")

    def _normalize_dsml(self, text: str) -> str:
        """Rewrite DSML-token tag variants into canonical <tool_calls>/<invoke>/<parameter> tags."""
        if "DSML" not in text:
            return text
        text = self._dsml_param_pair_re.sub(
            r'<parameter name="\g<key>" string="true">\g<value></parameter>', text
        )
        text = self._dsml_header_re.sub(r'<invoke name="\1">', text)

        def _keyword(m):
            attrs = m.group(1).strip()
            return f"<{'parameter' if 'string=' in attrs else 'invoke'} {attrs}>"

        text = self._dsml_keyword_re.sub(_keyword, text)
        text = self._dsml_tag_prefix_re.sub(
            lambda m: m.group("open") + (
                "tool_calls" if m.group("tag") == "calls" else m.group("tag")
            ),
            text,
        )
        text = self._dsml_splice_re.sub("", text)
        if self._dsml_bare_close_re.search(text):
            # A bare </｜DSML｜> closes the innermost open tag.
            parts, stack, last = [], [], 0
            for m in self._dsml_tag_scan_re.finditer(text):
                tag = m.group(0)
                if self._dsml_bare_close_re.fullmatch(tag):
                    parts.append(text[last:m.start()])
                    parts.append(f"</{stack.pop() if stack else 'tool_calls'}>")
                    last = m.end()
                elif tag.startswith("</"):
                    if stack:
                        stack.pop()
                else:
                    for name in ("tool_calls", "invoke", "parameter"):
                        if tag.startswith(f"<{name}"):
                            stack.append(name)
                            break
            parts.append(text[last:])
            text = "".join(parts)
        return text

    @staticmethod
    def _load_strict_json(text: str):
        def unique_object(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError(f"Duplicate JSON key: {key!r}")
                result[key] = value
            return result

        def reject_constant(value):
            raise ValueError(f"Invalid JSON constant: {value}")

        def finite_float(value):
            number = float(value)
            if not math.isfinite(number):
                reject_constant(value)
            return number

        return json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_constant,
                          parse_float=finite_float)

    def extract_tool_calls(self, text, tools=None) -> list:
        text = self._normalize_dsml(text)
        # Complete invoke spans include literal markup in their argument values.
        residue = self.invoke_regex.sub("", text)
        if re.search(r"</?(?:invoke|parameter)\b", residue) or self._dsml_residue_re.search(residue):
            logger.warning("Malformed invoke/parameter markup, rejecting tool call batch")
            return []
        tool_calls = []
        for invoke in self.invoke_regex.finditer(text):
            name = invoke.group("name")
            body = invoke.group("body") or ""
            arguments = {}
            params = list(self.parameter_regex.finditer(body))
            if params:
                if self.parameter_regex.sub("", body).strip():
                    logger.warning("⚠️ Malformed parameter markup, rejecting tool call batch")
                    return []
                for param in params:
                    key = param.group("key")
                    if not key or key in arguments:
                        logger.warning("Empty or duplicate parameter name, rejecting tool call batch")
                        return []
                    raw = param.group("value")
                    is_str = param.group("is_str")
                    if is_str == "true":
                        # string="true" -> value is a raw string, kept verbatim.
                        arguments[key] = raw
                    else:
                        # Explicit non-string values must be valid JSON. Reject
                        # the whole batch before any calls can execute; an
                        # omitted attribute retains best-effort decoding.
                        try:
                            arguments[key] = self._load_strict_json(raw) if is_str == "false" else json.loads(raw)
                        except Exception:
                            if is_str == "false":
                                logger.warning("⚠️ Parameter '%s' is not valid JSON, rejecting tool call batch", key)
                                return []
                            arguments[key] = raw
            else:
                # No <parameter> tags: either a parameter-less call (empty body
                # -> {}) or the direct-JSON body variant <invoke ...>{...}</...>.
                # Other content must be a complete JSON object; never discard
                # malformed parameter fragments and dispatch an altered call.
                stripped = body.strip()
                if not stripped:
                    arguments = {}
                else:
                    try:
                        parsed = self._load_strict_json(stripped)
                        if not isinstance(parsed, dict):
                            raise ValueError("Tool call body is not a JSON object")
                        arguments = parsed
                    except Exception as e:
                        logger.error(f"⚠️ Failed to parse tool call: {e}")
                        return []
            tool_calls.append(ToolCall(name=name, arguments=json.dumps(arguments, ensure_ascii=False)))

        return tool_calls

    def format_tool_responses(self, responses: list) -> str:
        return "\n".join(
            f"<tool_result>{result}</tool_result>"
            for result in self._normalize_responses(responses)
        )

    def strip_tool_calls(self, text: str) -> str:
        # Also clean up bare <invoke> blocks and stray <tool_calls> tags outside a closed block
        text = self._normalize_dsml(text)
        text = super().strip_tool_calls(text)
        text = self.invoke_regex.sub("", text)
        # Drop unnormalizable DSML residue (truncated tags like <｜｜DSML｜｜t).
        text = self._dsml_residue_re.sub("", text)
        return re.sub(r"</?tool_calls>", "", text).strip()

    def count_tool_call_attempts(self, text: str) -> int:
        return len(re.findall(r"<invoke[\s>]", self._normalize_dsml(text)))

    def is_tool_call_attempt(self, text: str) -> bool:
        # Any DSML residue, or a stray canonical tag left after normalization, signals an (unparseable) attempt.
        if self._dsml_any_re.search(text):
            return True
        text = self._normalize_dsml(text)
        return self.tool_call_start_token in text or bool(self._dsml_tag_scan_re.search(text))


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
        self.tool_response_start_token: str = "<tool_response>"
        self.tool_response_end_token: str = "</tool_response>"
        self.chat_markup_regex = _CHATML_MARKUP_RE
        # Alternations recover a call whose closing tag is missing (second branch runs
        # to end-of-content), for the wrapper and the function alike. The parameter regex
        # terminates a value at </parameter>, the next <parameter=, </function>, or end —
        # so a missing </parameter> neither drops the value nor swallows the following tag.
        self.tool_call_regex = re.compile(r"<tool_call>(.*?)</tool_call>|<tool_call>(.*?)$", re.DOTALL)
        self.function_regex = re.compile(r"<function=(.*?)</function>|<function=(.*)$", re.DOTALL)
        self.parameter_regex = re.compile(
            r"<parameter=(.*?)(?:</parameter>|(?=<parameter=)|(?=</function>)|$)", re.DOTALL
        )

    @staticmethod
    def _param_types(tools) -> dict:
        """Map {function_name: {param_name: json_schema_type}} from tool schemas."""
        types = {}
        for tool in tools or []:
            fn = tool.get("function", tool)
            name = fn.get("name")
            props = (fn.get("parameters") or {}).get("properties") or {}
            if name:
                types[name] = {k: Qwen35ToolParser._schema_type(v) for k, v in props.items()}
        return types

    @staticmethod
    def _schema_type(schema: dict):
        """A property's ``type``, or its ``anyOf``/``oneOf`` member types as a union.

        Pydantic renders ``Optional[str]`` as ``anyOf: [{type: string}, {type: null}]``
        with no top-level ``type``; without this the value would be JSON-decoded.
        """
        if schema.get("type") is not None:
            return schema["type"]
        members = schema.get("anyOf") or schema.get("oneOf") or []
        types = []
        for member in members:
            member_type = member.get("type") if isinstance(member, dict) else None
            types.extend(member_type if isinstance(member_type, list) else [member_type] if member_type else [])
        return types or None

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
    def _coerce(value: str, schema_type, *, strict_json_tokens: bool = True):
        """Convert a raw string value to its schema type.

        The XML format is untyped on the wire (int 5 and str "5" look identical),
        so the tool schema is needed to decode correctly. Without a schema, fall
        back to best-effort JSON parsing (keeps genuine strings as strings).

        Qwen scalar tokens are case-sensitive: only ``null`` can denote ``None``.
        A non-nullable string schema preserves that token as raw text; an explicit
        null union member takes priority. Only ``true``/``false`` denote booleans.
        Invalid bare Python tokens stay raw even when a nullable schema or the
        literal fallback would otherwise rescue them. JSON whitespace may surround
        these tokens.
        GLM opts out to retain its existing case-insensitive scalar coercion.

        A JSON-Schema union coerces as the first non-null member whose coercion
        sticks. Compound Python literals remain a compatibility fallback, not
        a guarantee that all parameter values follow strict JSON syntax.
        """
        token = value.strip(" \t\r\n")
        if strict_json_tokens:
            if token == "null":
                members = schema_type if isinstance(schema_type, (list, tuple)) else (schema_type,)
                types = {str(member or "").strip().lower() for member in members}
                if "null" not in types and types.intersection(_STRING_SCHEMA_TYPES):
                    return value
                return None
            if token == "None" or (token.lower() in ("null", "true", "false") and token != token.lower()):
                return value
        elif value.lower() == "null":
            return None
        if isinstance(schema_type, (list, tuple)):
            members = [s for s in schema_type if str(s).lower() != "null"]
            for member in members:
                coerced = Qwen35ToolParser._coerce(value, member, strict_json_tokens=strict_json_tokens)
                is_string_member = str(member or "").strip().lower() in _STRING_SCHEMA_TYPES
                if is_string_member or not isinstance(coerced, str):
                    return coerced
            return value
        t = str(schema_type or "").strip().lower()
        if t in _STRING_SCHEMA_TYPES:
            return value
        if t.startswith(("int", "uint", "long", "short", "unsigned")):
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
        if t in ("boolean", "bool", "binary"):
            if strict_json_tokens:
                return {"true": True, "false": False}.get(token, value)
            return value.strip().lower() == "true"
        # object / array / unknown (no schema): try JSON, then a safe Python
        # literal (ast.literal_eval, never eval) for single-quoted / tuple-style
        # values, else keep the raw string.
        try:
            return json.loads(value)
        except Exception:
            pass
        try:
            literal = ast.parse(value.lstrip(" \t"), mode="eval")
            # Retain single-quoted containers/tuples, but never turn Python
            # None/True/False (including nested ones) into Qwen JSON null/bools.
            if strict_json_tokens and any(
                    isinstance(node, ast.Constant) and (node.value is None or isinstance(node.value, bool))
                    for node in ast.walk(literal)):
                return value
            return _to_jsonable(ast.literal_eval(literal))
        except Exception:
            return value

    def _parse_function(self, func_str: str, param_types: dict) -> tuple:
        """Parse one ``name>...<parameter=...>`` chunk into (name, arguments dict).

        ``func_str`` is everything after ``<function=``. The function name runs up
        to the first ``>``; likewise each parameter name up to its first ``>``.
        """
        name_end = func_str.index(">")
        name = func_str[:name_end].strip()
        params_body = func_str[name_end + 1:]
        schema = param_types.get(name, {})
        arguments = {}
        for match_text in self.parameter_regex.findall(params_body):
            if ">" not in match_text:
                continue
            idx = match_text.index(">")
            key = match_text[:idx].strip()
            value = self._strip_newlines(match_text[idx + 1 :])
            arguments[key] = self._coerce(value, schema.get(key))
        return name, arguments

    def extract_tool_calls(self, text, tools=None) -> list:
        param_types = self._param_types(tools)
        contents = [g1 or g2 for g1, g2 in self.tool_call_regex.findall(text)]
        tool_calls = []
        for content in contents:
            for g1, g2 in self.function_regex.findall(content.strip()):
                func_str = g1 or g2
                if ">" not in func_str:  # no name terminator -> unparseable
                    continue
                try:
                    name, arguments = self._parse_function(func_str, param_types)
                except Exception as e:
                    logger.error(f"⚠️ Failed to parse XML tool calls: {e}")
                    continue
                if name:
                    tool_calls.append(ToolCall(name=name, arguments=json.dumps(arguments, ensure_ascii=False)))

        return tool_calls

    def format_tool_responses(self, responses: list) -> str:
        return "\n".join(
            f"<tool_response>\n{result}\n</tool_response>"
            for result in self._normalize_responses(responses)
        )

    def count_tool_call_attempts(self, text: str) -> int:
        return text.count("<function=")

    def malformed_call_spans(self, text: str, tools: list = None) -> list[tuple[int, int]]:
        """Find bad individual calls without blaming valid parallel calls.

        Keep the execution parser's recovery of missing closing tags. A bare
        function outside a tool_call wrapper remains an unparseable attempt.
        """
        spans = []
        bounds = _assistant_action_bounds(text, self.tool_call_start_token, self.tool_call_end_token)
        blocks = list(_tool_call_blocks(text, self.tool_call_start_token, self.tool_call_end_token))
        covered = [(start, end) for start, end, _, _ in blocks]
        for start, end, content_start, content_end in blocks:
            if start < bounds[0] or end > bounds[1]:
                continue
            # Match exactly what execution parses. A literal <function= inside
            # an argument is part of its enclosing call, not another attempt.
            functions = list(self.function_regex.finditer(text, content_start, content_end))
            if not functions:
                spans.append((start, end))
                continue
            for function in functions:
                begin, finish = function.span()
                fragment = function.group()
                wrapped = self.tool_call_start_token + fragment + self.tool_call_end_token
                if not self.extract_tool_calls(wrapped, tools):
                    spans.append((begin, finish))

        start, end = bounds
        for function in re.finditer(r"<function=", text[start:end]):
            begin = start + function.start()
            if any(left <= begin < right for left, right in covered):
                continue
            close = text.find("</function>", begin, end)
            next_function = text.find("<function=", begin + len("<function="), end)
            next_wrapper = text.find(self.tool_call_start_token, begin, end)
            limits = [value for value in (next_function, next_wrapper) if value >= 0]
            limit = min(limits, default=end)
            finish = close + len("</function>") if 0 <= close < limit else limit
            spans.append((begin, finish))
        return sorted(spans)

    def is_tool_call_attempt(self, text: str) -> bool:
        # A bare <function= block with a broken <tool_call> wrapper is still an attempt.
        return self.tool_call_start_token in text or "<function=" in text


class GLM53ToolParser(ToolParser):
    """Tool-call support for GLM-5.3-Flash's native GLM XML dialect.

    GLM-5.3-Flash uses the same compact tool-call wire format as GLM-4.7::

        <tool_call>get_weather<arg_key>city</arg_key><arg_value>Beijing</arg_value></tool_call>

    The function name may be adjacent to the first ``<arg_key>`` tag, calls with
    no arguments contain only the function name, and parallel calls may be
    adjacent. Argument values are untyped on the wire, so a supplied tool schema
    is used to recover JSON types; without one, values are decoded best-effort.

    Adapted from the official GLM-5.3-Flash chat template and the vLLM/SGLang
    ``glm47`` parser family.
    """

    def __init__(self):
        self.tool_call_start_token: str = "<tool_call>"
        self.tool_call_end_token: str = "</tool_call>"
        self.tool_response_start_token: str = "<tool_response>"
        self.tool_response_end_token: str = "</tool_response>"
        self.chat_markup_regex = _GLM_MARKUP_RE
        self.tool_call_regex = re.compile(r"<tool_call>(.*?)</tool_call>", re.DOTALL)
        self.argument_regex = re.compile(
            r"<arg_key>(?P<key>.*?)</arg_key>\s*"
            # A skipped opening <arg_value> token has been observed in real GLM
            # generations; the unambiguous closing tag still lets us recover it.
            r"(?:<arg_value>)?(?P<value>.*?)</arg_value>",
            re.DOTALL,
        )

    def extract_tool_calls(self, text, tools=None) -> list:
        param_types = Qwen35ToolParser._param_types(tools)
        tool_calls = []
        for match in self.tool_call_regex.finditer(text):
            body = match.group(1)
            first_arg = body.find("<arg_key>")
            name = (body if first_arg == -1 else body[:first_arg]).strip()
            if not name:
                logger.error("⚠️ Failed to parse GLM tool call: missing function name")
                continue

            arguments = {}
            schema = param_types.get(name, {})
            args_body = "" if first_arg == -1 else body[first_arg:]
            for argument in self.argument_regex.finditer(args_body):
                key = argument.group("key").strip()
                if not key:
                    continue
                value = argument.group("value")
                arguments[key] = Qwen35ToolParser._coerce(value, schema.get(key), strict_json_tokens=False)

            # A call with no argument tags is a valid zero-argument call. If an
            # argument tag was attempted, however, require every remaining byte
            # to belong to a complete key/value pair rather than silently
            # executing a call with missing required arguments.
            residue = self.argument_regex.sub("", args_body).strip()
            if residue:
                logger.error("⚠️ Failed to parse GLM tool call '%s': malformed argument markup", name)
                continue

            tool_calls.append(ToolCall(name=name, arguments=json.dumps(arguments, ensure_ascii=False)))
        return tool_calls

    def format_tool_responses(self, responses: list) -> str:
        return "\n".join(
            f"<tool_response>{result}</tool_response>"
            for result in self._normalize_responses(responses)
        )
TOOL_PARSERS_MAPPING: dict[str, type[ToolParser]] = {
    "qwen3": Qwen3ToolParser,
    "hermes": Qwen3ToolParser,
    "qwen35": Qwen35ToolParser,
    "qwen3_coder": Qwen35ToolParser,
    "mimo": Qwen35ToolParser,
    "mimo_v26": Qwen35ToolParser,
    "deepseek_v4": DeepSeek_V4ToolParser,
    "glm53": GLM53ToolParser,
    **dict.fromkeys(RESPONSES_TOOL_FORMATS, ResponsesToolParser),
}


@lru_cache(maxsize=None)
def get_tool_parser(name: str) -> ToolParser:
    """Return a cached parser instance by format name."""
    key = name.lower()
    if key not in TOOL_PARSERS_MAPPING:
        raise ValueError(f"❌ Unknown tool parser '{name}'. Available: {sorted(TOOL_PARSERS_MAPPING)}.")
    return TOOL_PARSERS_MAPPING[key]()

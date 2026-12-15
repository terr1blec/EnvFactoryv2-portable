"""Run the pinned SGLang HTTP server with process-local Qwen XML argument decoding."""

from functools import wraps
import hashlib
import json
import logging
import os
import runpy
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.utils.qwen_tool_serialization import canonicalize_chat_template, decode_argument


def decode_counts(ret_item, text):
    """One non-streaming choice before reasoning/XML parsing. Never persist tokens or text."""
    meta = ret_item["meta_info"]
    ids = ret_item.get("output_ids")
    raw = text.encode("utf-8")
    close = b"</tool_call>"
    last = raw.rfind(close)
    tail = raw[last + len(close):] if last >= 0 else b""
    # Counts of literal markers are diagnostics, not an XML parser. In
    # particular quoted examples and an incomplete final call can appear here.
    return dict(decode_sha256=hashlib.sha256(meta["id"].encode()).hexdigest(),
                completion_tokens=meta["completion_tokens"],
                output_ids_count=len(ids) if ids is not None else None,
                distinct_last_512=len(set(ids[-512:])) if ids is not None else None,
                raw_bytes=len(raw), opens=raw.count(b"<tool_call>"), closes=raw.count(close),
                thought_closes=raw.count(b"</think>"), suffix_bytes=len(tail),
                suffix_trimmed_bytes=len(tail.strip()), suffix_opens=tail.count(b"<tool_call>"))


def install_decode_audit(server, path):
    """Opt-in diagnostics only. Preserve the original response even on a logging failure."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    original = server._decode_response

    @wraps(original)
    def audited(self, ret_item):
        text = original(self, ret_item)
        if isinstance(text, str):
            try:
                data = (json.dumps(decode_counts(ret_item, text), allow_nan=False) + "\n").encode()
                with os.fdopen(os.open(path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW), "ab") as stream:
                    stream.write(data)
            except Exception as exc:
                logging.warning("Skipped Qwen decode counters: %s", type(exc).__name__)
        return text

    server._decode_response = audited


def install_history():
    """Fix the template selected by the server, including its processor-first fallback."""
    from sglang.srt.managers.template_manager import TemplateManager

    resolve = TemplateManager._resolve_hf_chat_template

    @wraps(resolve)
    def canonical(self, tokenizer_manager):
        return canonicalize_chat_template(resolve(self, tokenizer_manager))

    TemplateManager._resolve_hf_chat_template = canonical


def install(version="schema-v1"):
    if version not in ("schema-v1", "schema-v2"):
        raise ValueError(f"Unknown Qwen argument protocol: {version}")
    from sglang.srt.function_call.qwen3_coder_detector import Qwen3CoderDetector

    original = Qwen3CoderDetector._convert_param_value

    def convert(self, param_value, param_name, param_config, func_name):
        schema = param_config.get(param_name, {})
        if isinstance(schema, dict) and (
            "anyOf" in schema or "oneOf" in schema or isinstance(schema.get("type"), list)
            or schema.get("type") in ("boolean", "string", "null")
            or (version == "schema-v2" and (schema.get("nullable") is True
                                            or schema.get("type") in ("integer", "number", "array", "object")))
        ):
            return decode_argument(param_value, schema, version=version)
        return original(self, param_value, param_name, param_config, func_name)

    # Both the streaming and one-shot XML paths call this method. Scope it to
    # this single-tokenizer-worker launch, not the shared Slime installation.
    Qwen3CoderDetector._convert_param_value = convert
    return Qwen3CoderDetector


def self_test(detector, version="schema-v1"):
    from sglang.srt.entrypoints.openai.protocol import Tool

    props = {"limit": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
             "flag": {"type": ["boolean", "null"]}, "id": {"type": "string"}}
    tool = Tool(type="function", function={"name": "lookup", "parameters": {
        "type": "object", "properties": props}})
    xml = ("<tool_call><function=lookup><parameter=limit>20</parameter>"
           "<parameter=flag>false</parameter><parameter=id>0001</parameter></function></tool_call>")
    call, = detector().detect_and_parse(xml, [tool]).calls
    args = json.loads(call.parameters)
    if (args != {"limit": 20, "flag": False, "id": "0001"} or args["flag"] is not False
            or type(args["limit"]) is not int):
        raise RuntimeError(f"Unexpected Qwen {version} conversion: {args}")
    if version == "schema-v2":
        tool = Tool(type="function", function={"name": "price", "parameters": {
            "type": "object", "properties": {
                "amount": {"anyOf": [{"type": "integer"}, {"type": "number"}, {"type": "null"}]},
                "unit": {"type": ["number", "string", "null"]},
                "tax": {"type": "number", "nullable": True},
            }}})
        xml = ("<tool_call><function=price><parameter=amount>12.50</parameter>"
               "<parameter=unit>12</parameter><parameter=tax>null</parameter></function></tool_call>")
        call, = detector().detect_and_parse(xml, [tool]).calls
        if json.loads(call.parameters) != {"amount": 12.5, "unit": "12", "tax": None}:
            raise RuntimeError("Mixed numeric schema or nullable conversion drift")
    print(f"Qwen {version} parser self-test passed", flush=True)


if __name__ == "__main__":
    version = os.environ.get("QWEN_ARGUMENT_PARSER", "schema-v1")
    self_test(install(version), version)
    if sys.argv[1:] != ["--self-test"]:
        if version == "schema-v2":
            install_history()
        if path := os.environ.get("QWEN_DECODE_COUNTS_PATH"):
            from sglang.srt.entrypoints.openai.serving_chat import OpenAIServingChat
            install_decode_audit(OpenAIServingChat, path)
        runpy.run_module("sglang.launch_server", run_name="__main__")

"""Message and tool-result checks shared by SFT export and validation."""

import functools
import json
import re
import unicodedata


THINK_OPEN = "<think>"
THINK_CLOSE = "</think>"
CURRENT_ASSISTANT_ROLES = frozenset({"assistant", "tool_call"})


# Latin-1 Supplement plus the characters that only CP1252 maps to bytes below 0x80.
_LATIN1_RUN = re.compile("[\u0080-\u00ff\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc"
                        "\u2013\u2014\u2018\u2019\u201a\u201c\u201d\u201e\u2020\u2021\u2022\u2026\u2030\u2039\u203a\u20ac\u2122]{2,}")


@functools.lru_cache(maxsize=None)
def _script(character: str) -> str:
    """Classify one non-ASCII character as garbled, a language, a look-alike or plain text."""
    point = ord(character)
    category = unicodedata.category(character)
    if character == "\ufffd" or category in ("Co", "Cn", "Cs"):
        return "garbled"
    # Latin-1 Supplement holds accented Latin letters and unit signs such as µ.
    if point <= 0xFF:
        return ""
    # CJK punctuation and fullwidth ASCII variants are look-alikes, never English text.
    if 0x3000 <= point <= 0x303F or 0xFF01 <= point <= 0xFF60 or 0xFFE0 <= point <= 0xFFE6:
        return "look_alike"
    # Mathematical alphanumerics and letterlike symbols are notation, not language.
    if 0x1D400 <= point <= 0x1D7FF or 0x2100 <= point <= 0x214F or not category.startswith("L"):
        return ""
    name = unicodedata.name(character, "")
    if "GREEK" in name:
        return "greek"
    return "" if "LATIN" in name else "foreign"


def _mojibake(run: str) -> bool:
    """Detect UTF-8 text that was decoded as Latin-1 or CP1252."""
    for encoding in ("cp1252", "latin-1"):
        try:
            decoded = run.encode(encoding).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        if not decoded.isascii():
            return True
    return False


def text_defects(text: str, context: str = "") -> list[str]:
    """Describe garbled or non-English runs in generated text.

    Detection reads Unicode characters rather than tokens, so it does not depend
    on a tokenizer. A language or look-alike run copied verbatim from ``context``
    (prompts and tool responses) is quoted data rather than language mixing. Single
    Greek letters are symbols such as Δ or β; only Greek words count as a language.
    """
    if text.isascii():
        return []
    defects, run, kind = [], "", ""

    def flush():
        nonlocal run, kind
        if run and kind and not (kind == "greek" and len(run) < 2) and not (
                kind in {"foreign", "look_alike"} and run in context):
            defects.append(f"{kind}:{run[:20]}")
        run, kind = "", ""

    for character in text:
        current = _script(character)
        if current != kind:
            flush()
            kind = current
        run += character
    flush()
    defects.extend(f"mojibake:{match.group()[:20]}" for match in _LATIN1_RUN.finditer(text)
                   if _mojibake(match.group()))
    return defects


def reasoning_and_content(step: dict) -> tuple[str, str]:
    """Only use saved reasoning or a genuine nonempty leading think block."""
    content = step.get("content") if isinstance(step.get("content"), str) else ""
    reasoning = step.get("reasoning_content")
    if starts_with_thinking(content):
        think, _, rest = content.lstrip()[len(THINK_OPEN):].partition(THINK_CLOSE)
        if not isinstance(reasoning, str) or not reasoning.strip():
            reasoning = think
        content = rest.lstrip()
    return reasoning.strip() if isinstance(reasoning, str) else "", content


def starts_with_thinking(content: str) -> bool:
    """Whether content starts with a closed thinking block (Swift canonicalizes spacing)."""
    if not isinstance(content, str):
        return False
    text = content.lstrip()
    if not text.startswith(THINK_OPEN):
        return False
    return THINK_CLOSE in text[len(THINK_OPEN):]


def empty_thinking_message(loss: bool) -> dict:
    """Canonical empty wrapper for a current assistant turn with no reasoning."""
    return {"role": "assistant", "content": f"{THINK_OPEN}\n\n{THINK_CLOSE}\n",
            "loss": bool(loss)}


def is_empty_thinking_wrapper(message: dict) -> bool:
    """Whether ``message`` is a pure empty ``<think>...</think>`` assistant wrapper."""
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return False
    if not starts_with_thinking(message.get("content")):
        return False
    thought, rest = reasoning_and_content(message)
    return not thought and not rest.strip()


def ensure_current_thinking(messages: list, start: int) -> tuple[list, dict[int, int]]:
    """Wrap every unwrapped assistant/tool-call block at or after ``start``.

    Historical blocks stay unchanged. ``positions`` maps every old index to the
    message's new index, preserving call-mask metadata after insertions.
    """
    output, positions = [], {}
    index = 0
    while index < len(messages):
        message = messages[index]
        role = message.get("role")
        if index >= start and role in CURRENT_ASSISTANT_ROLES:
            end = index + 1
            while end < len(messages) and messages[end].get("role") in CURRENT_ASSISTANT_ROLES:
                end += 1
            block = messages[index:end]
            first = block[0]
            if not (first.get("role") == "assistant"
                    and starts_with_thinking(first.get("content", ""))):
                output.append(empty_thinking_message(
                    any(item.get("loss") is True for item in block)))
            for offset in range(index, end):
                positions[offset] = len(output)
                output.append(messages[offset])
            index = end
        else:
            positions[index] = len(output)
            output.append(message)
            index += 1
    return output, positions


def current_thinking_issue(messages: list, start: int) -> str | None:
    """Describe the first current-phase assistant block lacking a thinking wrapper."""
    in_block = False
    for index in range(start, len(messages)):
        message = messages[index]
        if message.get("role") in CURRENT_ASSISTANT_ROLES:
            content = message.get("content", "")
            if (message.get("role") == "assistant" and isinstance(content, str)
                    and content.lstrip().startswith(THINK_OPEN)
                    and not starts_with_thinking(content)):
                return f"message {index + 1}: current thinking wrapper is unclosed"
            if not in_block:
                in_block = True
                if (message.get("role") != "assistant"
                        or not starts_with_thinking(message.get("content", ""))):
                    return (f"message {index + 1}: current assistant turn is missing "
                            "a thinking wrapper")
        else:
            in_block = False
    return None


def has_supervised_final_reply(trajectory: list) -> bool:
    if not trajectory:
        return False
    final = trajectory[-1]
    raw_content = final.get("content")
    # A truncated leading think block is not visible final-answer content.
    if (isinstance(raw_content, str) and raw_content.lstrip().startswith("<think>")
            and "</think>" not in raw_content):
        return False
    _, content = reasoning_and_content(final)
    return (final.get("role") == "assistant" and final.get("loss") is not False
            and bool(content.strip()))


def failed_tool_result(result) -> bool:
    """Inspect execution envelopes, never nested business records or keywords."""
    prefixes = ("Error calling ", "Unknown function", "Invalid JSON", "Error:", "ERROR:")
    if isinstance(result, str):
        if result.lstrip().startswith(prefixes):
            return True
        try:
            result = json.loads(result)
        except ValueError:
            return False
    if isinstance(result, str):
        return result.lstrip().startswith(prefixes)
    if not isinstance(result, dict):
        return False
    if result.get("success") is False or result.get("error") or result.get("error_code"):
        return True
    envelope = result.keys() <= {"status", "ok", "success", "message", "detail", "error", "error_code"}
    # Bare ok/status flags are ambiguous. An execution envelope also explains the failure.
    if envelope and (result.get("message") or result.get("detail")) and (
        result.get("ok") is False or str(result.get("status", "")).strip().lower() in {"error", "failed", "failure"}
    ):
        return True
    # Swift wraps non-JSON execution text in a single result field.
    return result.keys() == {"result"} and failed_tool_result(result["result"])

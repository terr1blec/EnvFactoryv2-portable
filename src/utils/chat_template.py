"""Official-tokenizer rendering helpers shared by local inference and rollout."""

import logging
from weakref import WeakKeyDictionary

from src.utils.qwen_tool_serialization import patch_tokenizer_chat_template

logger = logging.getLogger(__name__)
_REASONING_POLICY = WeakKeyDictionary()
_REASON_PROBE = "\x00reasoning\x00"
_TURN_PROBE = "\x00turn\x00"
_TEMPLATE_PARTS = WeakKeyDictionary()


def _truncate(text: str | None, max_length: int, side: str) -> str | None:
    """Truncate text based on max length and side."""
    if not text or max_length <= 0 or len(text) <= max_length:
        return text
    if side == "left":
        return "(truncated)..." + text[-max_length:]
    if side == "right":
        return text[:max_length] + "...(truncated)"
    left = (max_length + 1) // 2
    right = max_length // 2
    return text[:left] + "...(truncated)..." + (text[-right:] if right else "")


def _strip_reasoning_in_history(tokenizer, content: str) -> str:
    """Apply the tokenizer's history reasoning policy without changing raw tokens."""
    if "</think>" not in content:
        return content

    if tokenizer not in _REASONING_POLICY:
        probe_messages = [
            {"role": "user", "content": "_"},
            {"role": "assistant", "content": f"{_REASON_PROBE}\n</think>\n\n_"},
            {"role": "tool", "content": "_"},
        ]
        try:
            _REASONING_POLICY[tokenizer] = _REASON_PROBE not in _render_messages(tokenizer, probe_messages, [], False)
        except Exception:
            _REASONING_POLICY[tokenizer] = True

    if _REASONING_POLICY[tokenizer]:
        return content.split("</think>")[-1].lstrip("\n")
    return content


def _map_tokens_to_ids(tokenizer, tokens: list[str] | str | None) -> list[int]:
    """Map special tokens to ids, dropping tokens absent from the vocabulary."""
    if not tokens:
        return []
    if isinstance(tokens, str):
        tokens = [tokens]
    unk_id = getattr(tokenizer, "unk_token_id", None)
    ids = []
    for token in tokens:
        token_id = tokenizer.convert_tokens_to_ids(token)
        if token_id is None or (unk_id is not None and token_id == unk_id):
            logger.warning("Token %r is not in the tokenizer vocabulary; skip it.", token)
            continue
        ids.append(token_id)
    return sorted(set(ids))


def _render_messages(tokenizer, messages: list[dict], tools: list[dict], add_generation_prompt: bool,
                     template_kwargs=None) -> str:
    """Render with official markup and canonical Qwen null/bool spelling."""
    patch_tokenizer_chat_template(tokenizer)
    return tokenizer.apply_chat_template(
        messages, tools=tools or None, tokenize=False, add_generation_prompt=add_generation_prompt,
        **(template_kwargs or {}),
    )


def _template_parts(tokenizer, eos: str) -> tuple[str, str]:
    """Cache a user anchor and the separator after its terminal EOS, if any."""
    parts = _TEMPLATE_PARTS.get(tokenizer)
    if parts is None or parts[0] != eos:
        probe = [{"role": "user", "content": _TURN_PROBE}]
        one = _render_messages(tokenizer, probe, [], False)
        content_end = one.rfind(_TURN_PROBE)
        end = one.rfind(eos)
        separator = one[end + len(eos) :] if content_end >= 0 and end >= content_end + len(_TURN_PROBE) else ""
        parts = (eos, one, separator)
        _TEMPLATE_PARTS[tokenizer] = parts
    return parts[1], parts[2]


def _render_delta(
    tokenizer, messages: list[dict], new_messages: list[dict], tools: list[dict], eos: str,
    template_kwargs=None,
) -> str | None:
    """Render only the suffix after the last completed history message."""
    if not messages:
        return None
    before = _render_messages(tokenizer, messages, tools, False, template_kwargs)
    _, separator = _template_parts(tokenizer, eos)
    # Some official templates delimit turns by roles and never render EOS.
    # Only restore a separator following an actual terminal EOS; a literal
    # EOS inside assistant/tool content is not a history boundary.
    cut = len(before)
    if separator and before.endswith(eos + separator):
        cut -= len(separator)
    after = _render_messages(tokenizer, messages + new_messages, tools, True, template_kwargs)
    if not after.startswith(before[:cut]):
        return None
    return after[cut:]


def _render_new(tokenizer, new_messages: list[dict], eos: str, template_kwargs=None) -> str:
    """Render new messages after a user anchor, omitting the anchor itself."""
    before, separator = _template_parts(tokenizer, eos)
    probe = [{"role": "user", "content": _TURN_PROBE}]
    text = _render_messages(tokenizer, probe + new_messages, [], True, template_kwargs)
    cut = len(before) - len(separator)
    if not text.startswith(before[:cut]):
        raise ValueError("Chat template cannot append messages after a user turn")
    return text[cut:]


def _render_new_messages(
    tokenizer, messages: list[dict], new_messages: list[dict], tools: list[dict], eos: str,
    template_kwargs=None,
) -> str:
    """Prefer a full-history suffix, retaining the tokenizer-only fallback."""
    delta = _render_delta(tokenizer, messages, new_messages, tools, eos, template_kwargs)
    return delta if delta is not None else _render_new(tokenizer, new_messages, eos, template_kwargs)

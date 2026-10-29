"""Interaction primitives owned by standalone ToolAgent evaluation."""

import copy
import json
import logging
from weakref import WeakKeyDictionary

from src.utils.parser import to_JSON

logger = logging.getLogger(__name__)
_REASONING_POLICY = WeakKeyDictionary()
_REASON_PROBE = "\x00reasoning\x00"
_TEMPLATE_PARTS = WeakKeyDictionary()
TOOL_PARSE_ERROR = "Your previous messages look like a tool call but failed to parse. Please use the exact tool-calling format from your system prompt."

def _truncate(text: str | None, max_length: int, side: str) -> str | None:
    """Truncate text based on max length and side."""
    if not text or len(text) <= max_length:
        return text
    if side == "left":
        return "(truncated)..." + text[-max_length:]
    if side == "right":
        return text[:max_length] + "...(truncated)"
    half = max_length // 2
    return text[:half] + "...(truncated)..." + text[-half:]


def _strip_reasoning_in_history(tokenizer, content: str) -> str:
    """Strip the reasoning content based on the chat template. Qwen3 drops the reasoning block, Qwen3.5 keeps it."""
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
    """Map special tokens to ids, dropping any the tokenizer does not know as a real token."""
    if not tokens:
        return []
    if isinstance(tokens, str):
        tokens = [tokens]
    unk_id = getattr(tokenizer, "unk_token_id", None)
    ids = []
    for token in tokens:
        token_id = tokenizer.convert_tokens_to_ids(token)
        if token_id is None or (unk_id is not None and token_id == unk_id):
            logger.warning(f"⚠️ Token {token!r} is not in the tokenizer vocabulary; skip it.")
            continue
        ids.append(token_id)
    return sorted(set(ids))


def _render_messages(tokenizer, messages: list[dict], tools: list[dict], add_generation_prompt: bool) -> str:
    """Render a conversation with the tokenizer's chat template."""
    return tokenizer.apply_chat_template(
        messages, tools=tools or None, tokenize=False, add_generation_prompt=add_generation_prompt
    )


def _render_delta(
    tokenizer, messages: list[dict], new_messages: list[dict], tools: list[dict], eos: str,
) -> str | None:
    """Render the new messages by comparing the delta between full and history."""
    before = _render_messages(tokenizer, messages, tools, False)
    cut = before.rfind(eos)
    if cut < 0:
        return None
    cut += len(eos)
    after = _render_messages(tokenizer, messages + new_messages, tools, True)
    if after[:cut] != before[:cut]:
        return None
    return after[cut:]


def _render_new(tokenizer, new_messages: list[dict], eos: str) -> str:
    """Directly render the new messages."""
    if tokenizer not in _TEMPLATE_PARTS:
        probe = [{"role": "user", "content": ""}]
        one = _render_messages(tokenizer, probe, [], False)
        two = _render_messages(tokenizer, probe * 2, [], False)
        _TEMPLATE_PARTS[tokenizer] = (one[: len(one) - (len(two) - len(one))],
                                      one[one.rfind(eos) + len(eos) :])

    text = _render_messages(tokenizer, new_messages, [], True)
    prefix, separator = _TEMPLATE_PARTS[tokenizer]
    return separator + text.removeprefix(prefix)


def _render_new_messages(
    tokenizer, messages: list[dict], new_messages: list[dict], tools: list[dict], eos: str,
) -> str:
    """Render only the newly added messages, preferring the delta against the full history."""
    return _render_delta(tokenizer, messages, new_messages, tools, eos) or _render_new(tokenizer, new_messages, eos)


def call_tools(
    tool_manager,
    tool_calls: list,
    tools: set[str],
    client_ids: dict[str, str],
    initial_state: dict,
    session_id: str,
    execution_events: list | None = None,
) -> list[str]:
    """Execute tool calls sequentially."""
    results = []
    for tool_call in tool_calls:
        name = tool_call.name
        if name not in tools:
            results.append(f"Unknown function '{name}'. Available tools: {sorted(tools)}")
            continue
        try:
            arguments = json.loads(tool_call.arguments)
        except (json.JSONDecodeError, TypeError) as e:
            results.append(f"Invalid JSON in arguments for '{name}': {e}")
            continue
        try:
            env = tool_manager.resolve_server(name)
            client_id = client_ids.get(env)
            if client_id is None:
                client_id = f"{env}-{session_id}"
                tool_manager.get_or_create_client(client_id, initial_state.get(env, {}))
                client_ids[env] = client_id
            # Match SolverAgent: tool errors are observations, including the manager's
            # timeout response. Client setup failures still enter the exception path.
            result = tool_manager.call_tool(client_id, name, arguments)
            results.append(result)
            if execution_events is not None:
                execution_events.append({"name": name, "arguments": arguments, "raw_result": result})
        except Exception as e:
            logger.warning(f"⚠️ Error when executing tool {name}: {e}")
            results.append(f"Error when executing tool: {e}")
            if execution_events is not None:
                execution_events.append({"name": name, "arguments": arguments, "error": f"{type(e).__name__}: {e}"})
                break
    return results


def _trajectory_to_messages(trajectory: list) -> list:
    """Render a QueryGen trajectory as OpenAI chat messages for use as frozen history."""
    messages = []
    for step in trajectory:
        role, content = step.get("role"), step.get("content")
        if role == "user":
            messages.append({"role": "user", "content": content})
        elif role == "assistant":
            text = content if isinstance(content, str) else json.dumps(content, ensure_ascii=False)
            message = {"role": "assistant", "content": text}
            calls = step.get("tools")
            if calls:
                tool_calls = []
                for call in calls:
                    # Arguments must be an object, not the OpenAI API's JSON
                    # string: these messages are rendered by the chat template,
                    # which serializes `arguments` itself, so a string here comes
                    # out escaped inside quotes and teaches the policy a shape
                    # the tool parser cannot execute.
                    args = to_JSON(call.get("arguments", {}))
                    tool_calls.append({
                        "type": "function",
                        "function": {"name": call.get("name", ""),
                                     "arguments": args if isinstance(args, dict) else {}},
                    })
                message["tool_calls"] = tool_calls
            messages.append(message)
        elif role == "tool":
            # New shape: content is a free-text note, tools holds the results; old shape: content is the list
            responses = list((step.get("tools") if isinstance(content, str) else content) or [])
            if isinstance(content, str) and content:
                responses.append({"name": "", "result": content})
            for resp in responses:
                message = {"role": "tool", "content": resp.get("result", "")}
                if resp.get("name"):
                    message["name"] = resp["name"]
                messages.append(message)
    return messages


def public_messages(instruction, history, query):
    """Training currently supplies no extra time injection; time lives in public tools/history."""
    return copy.deepcopy([{"role": "system", "content": instruction}] + history
                         + [{"role": "user", "content": query}])


def parse_turn(parser, content, schemas):
    calls = parser.extract_tool_calls(content, schemas)
    return calls, not calls and parser.is_tool_call_attempt(content)


def turn_action(calls, malformed, turn, max_turns, stop_on_malformed):
    if not calls and (not malformed or stop_on_malformed):
        return "malformed_tool_calls" if malformed else "assistant_final"
    return "max_turns" if turn == max_turns - 1 else "continue"

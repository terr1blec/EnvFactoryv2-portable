"""Multi-turn tool-agent rollout for slime using ToolManager."""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from slime.rollout.sglang_rollout import GenerateState
from slime.utils.http_utils import post
from slime.utils.trace_utils import build_sglang_meta_trace_attrs, trace_span
from slime.utils.types import Sample

from src.tools.tool_manager import get_tool_manager
from src.tools.tool_parser import get_tool_parser
from src.utils.parser import to_JSON

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

DEFAULT_TOOL_FORMAT = "qwen3_coder"
DEFAULT_MAX_INTERACTION_TURNS = 16
DEFAULT_MAX_TOOL_RESPONSE_LENGTH = 2048
DEFAULT_TRUNCATE_SIDE = "middle"
DEFAULT_TOOL_MANAGER_IN_THREAD = True
DEFAULT_TOOL_MAX_WORKERS = 64
DEFAULT_STOP_ON_TOOL_CALL_END = True

DEFAULT_REWARD = {"score": 0.0, "success": 0.0, "penalty": 0.0, "graded": 0.0}
DEFAULT_STRIP_REASONING = None

# Sentinels no chat template can emit itself, so finding one in a render proves provenance.
_PROBE_RE = re.compile("\x00(\\d+)\x00")
_REASON_PROBE = "\x00reasoning\x00"

# Tool bodies are blocking: keep them off the event loop and off the shared default executor.
_TOOL_EXECUTOR: ThreadPoolExecutor | None = None


def _cfg(args, name: str, default: Any = None) -> Any:
    """Read an optional argument from `args`."""
    value = getattr(args, name, None)
    return default if value is None else value


def _tool_executor(max_workers: int) -> ThreadPoolExecutor:
    """Process-wide thread pool dedicated to blocking ToolManager calls."""
    global _TOOL_EXECUTOR
    if _TOOL_EXECUTOR is None:
        _TOOL_EXECUTOR = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="toolagent")
    return _TOOL_EXECUTOR


async def _offload(in_thread: bool, max_workers: int, fn, *fn_args):
    """Run `fn` on the tool pool when offloading is enabled, inline otherwise."""
    if not in_thread:
        return fn(*fn_args)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_tool_executor(max_workers), functools.partial(fn, *fn_args))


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


def _split_eos(text: str, eos: str | None) -> tuple[str, bool]:
    """Split a generated turn into (content, whether it carried the eos marker)."""
    if eos and text.endswith(eos):
        return text[: -len(eos)], True
    return text, False


def _strip_reasoning(tokenizer, content: str) -> str:
    """Canonicalise an assistant turn as history: Qwen3 drops the reasoning block, Qwen3.5 keeps it."""
    if "</think>" not in content:
        return content

    global DEFAULT_STRIP_REASONING
    if DEFAULT_STRIP_REASONING is None:
        probe_messages = [
            {"role": "user", "content": "_"},
            {"role": "assistant", "content": f"{_REASON_PROBE}\n</think>\n\n_"},
            {"role": "tool", "content": "_"},
        ]
        try:
            DEFAULT_STRIP_REASONING = _REASON_PROBE not in _render_messages(tokenizer, probe_messages, [], False)
        except Exception:
            DEFAULT_STRIP_REASONING = True
        logger.info(f"Chat template strips reasoning from history: {DEFAULT_STRIP_REASONING}")

    if DEFAULT_STRIP_REASONING:
        return content.split("</think>")[-1].lstrip("\n")
    return content


def _render_messages(tokenizer, messages: list[dict], tools: list[dict], add_generation_prompt: bool) -> str:
    """Render a conversation with the tokenizer's chat template."""
    return tokenizer.apply_chat_template(
        messages, tools=tools or None, tokenize=False, add_generation_prompt=add_generation_prompt
    )


def _render_delta(
    tokenizer,
    messages: list[dict],
    tool_messages: list[dict],
    tools: list[dict],
    eos: str,
) -> str | None:
    """Text the template appends after `messages`, cut at their last eos so the turn separator survives."""
    before = _render_messages(tokenizer, messages, tools, False)
    cut = before.rfind(eos)
    if cut < 0:
        return None
    cut += len(eos)
    after = _render_messages(tokenizer, messages + tool_messages, tools, True)
    if after[:cut] != before[:cut]:
        return None
    return after[cut:]


def _render_tool_messages(tokenizer, tool_messages: list[dict], tools: list[dict], eos: str) -> str | None:
    """Fallback: take the delta against a probe conversation, then substitute the real contents back in."""
    probe_messages = [{"role": "user", "content": "_"}, {"role": "assistant", "content": "_"}]
    probes = [{"role": "tool", "content": f"\x00{i}\x00"} for i in range(len(tool_messages))]
    delta = _render_delta(tokenizer, probe_messages, probes, tools, eos)
    if delta is None:
        return None
    contents = [m["content"] for m in tool_messages]
    return _PROBE_RE.sub(lambda m: contents[int(m.group(1))], delta)


def _render_tool_responses(
    tokenizer,
    messages: list[dict],
    tool_messages: list[dict],
    tools: list[dict],
    eos: str,
    had_eos: bool,
) -> str | None:
    """Text to append after the assistant turn: eos (if the turn stopped before emitting it) + the delta."""
    observation = _render_delta(tokenizer, messages, tool_messages, tools, eos)
    if observation is None:
        logger.warning("⚠️ Chat-template history slice failed; falling back to a standalone tool-turn render.")
        observation = _render_tool_messages(tokenizer, tool_messages, tools, eos)
    if observation is None:
        return None
    return observation if had_eos else eos + observation


def _mark_failed(sample: Sample, reason: str) -> Sample:
    """Drop a sample out of training without taking the rollout (or the run) down."""
    logger.warning(f"⚠️ Sample {sample.index} failed: {reason}")
    sample.status = Sample.Status.FAILED
    sample.remove_sample = True
    sample.reward = dict(DEFAULT_REWARD)
    if sample.response_length == 0:
        # A zero-length response breaks the length bookkeeping; emit a masked placeholder.
        sample.tokens = [0, 0]
        sample.response = ""
        sample.response_length = 1
        sample.loss_mask = [0]
        sample.rollout_log_probs = [0.0]
    if isinstance(sample.metadata, dict):
        sample.metadata["failure_reason"] = reason
    return sample


def call_tools(
    tool_manager,
    tool_calls: list,
    tools: set[str],
    client_ids: dict[str, str],
    initial_state: dict,
    session_id: str,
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
            results.append(tool_manager.call_tool(client_id, name, arguments))
        except Exception as e:
            logger.warning(f"⚠️ Error when executing tool {name}: {e}")
            results.append(f"Error when executing tool: {e}")
    return results


async def generate(args, sample: Sample, sampling_params: dict, evaluation: bool = False) -> Sample:
    """Run one multi-turn tool-agent rollout and return the trainable sample."""
    try:
        return await _generate(args, sample, sampling_params, evaluation)
    except AssertionError:
        # Misconfiguration hits every sample: fail loudly instead of dropping the dataset.
        raise
    except Exception as e:
        # Per-sample: a raise here reaches the gather driving the batch and kills the run.
        logger.exception(f"⚠️ Unhandled error in tool-agent rollout for sample {sample.index}: {e}")
        return _mark_failed(sample, f"{type(e).__name__}: {e}")


async def _generate(args, sample: Sample, sampling_params: dict, evaluation: bool) -> Sample:
    assert not args.partial_rollout, "Partial rollout cannot resume a stateful tool environment."
    assert not _cfg(args, "use_rollout_routing_replay", False), (
        "Rollout routing replay is not supported by the tool-agent rollout: routed experts are "
        "reported per request and cannot be stitched across turns."
    )

    # Validate the sample and normalise every field the rollout reads.
    metadata = to_JSON(sample.metadata, force_return_dict=True)
    sample.metadata = metadata

    environment_config_path = _cfg(args, "environment_config_path") or metadata.get("environment_config_path")
    assert environment_config_path, "❌ The `environment_config_path` must be set for tool agentic training."

    initial_state = to_JSON(metadata.get("initial_state"), force_return_dict=True)
    envs = to_JSON(metadata.get("envs"))
    if not isinstance(envs, list):
        envs = []

    # to_JSON returns a list unchanged, so copy it: the loop must not grow `sample.prompt`.
    messages = to_JSON(sample.prompt)
    messages = list(messages) if isinstance(messages, list) else [{"role": "user", "content": sample.prompt}]

    sample.session_id = sample.session_id or str(uuid.uuid4())
    session_id = sample.session_id

    # Set up the tokenizer, the tool manager, the parser, and the rollout knobs.
    state = GenerateState(args)
    tokenizer = state.tokenizer
    eos = tokenizer.eos_token
    assert eos, "❌ The tokenizer must define an eos token; the observation delta is cut on it."
    tool_manager = get_tool_manager(environment_config_path)
    parser = get_tool_parser(_cfg(args, "tool_format", DEFAULT_TOOL_FORMAT))

    max_turns = int(_cfg(args, "max_interaction_turns", DEFAULT_MAX_INTERACTION_TURNS))
    max_tool_response_length = int(_cfg(args, "max_tool_response_length", DEFAULT_MAX_TOOL_RESPONSE_LENGTH))
    truncate_side = _cfg(args, "truncate_side", DEFAULT_TRUNCATE_SIDE)
    tool_manager_in_thread = bool(_cfg(args, "tool_manager_in_thread", DEFAULT_TOOL_MANAGER_IN_THREAD))
    tool_max_workers = int(_cfg(args, "tool_max_workers", DEFAULT_TOOL_MAX_WORKERS))

    # Eval runs through this same function with its own budgets.
    context_key = "eval_max_context_len" if evaluation else "rollout_max_context_len"
    response_key = "eval_max_response_len" if evaluation else "rollout_max_response_len"
    max_context_len = int(_cfg(args, context_key) or args.context_parallel_size * args.max_tokens_per_gpu)
    max_response_len = int(_cfg(args, response_key) or max_context_len)

    # Filter the tool set based on the envs.
    tool_schemas = tool_manager.filter_tools(envs) if envs else []
    tools = {s["function"]["name"] for s in tool_schemas}
    if not tool_schemas:
        logger.warning(f"⚠️ No tools resolved for sample {sample.index} with envs={envs}.")

    # Address the router, pinning the sample to one engine so its prefix stays cached.
    url = f"http://{args.sglang_router_ip}:{args.sglang_router_port}/generate"
    headers = None
    if getattr(args, "router_policy", None) == "consistent_hashing":
        headers = {"X-SMG-Routing-Key": session_id}

    client_ids: dict[str, str] = {}
    rollout_state: dict[str, Any] = {env: initial_state.get(env, {}) for env in envs}

    # Seed the token buffer with the prompt rendered against those schemas.
    prompt_text = _render_messages(tokenizer, messages, tool_schemas, True)
    prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
    if len(prompt_ids) >= max_context_len:
        return _mark_failed(sample, f"prompt is {len(prompt_ids)} tokens, context budget is {max_context_len}")
    sample.tokens = list(prompt_ids)

    stop_token_ids = list(sampling_params.get("stop_token_ids") or [])
    if _cfg(args, "stop_on_tool_call_end", DEFAULT_STOP_ON_TOOL_CALL_END) and tool_schemas:
        extra_stop_ids = [
            tokenizer.convert_tokens_to_ids("<|im_end|>"),
            tokenizer.convert_tokens_to_ids("</tool_call>"),
        ]
        extra_stop_ids = [i for i in extra_stop_ids if i is not None]
        assert not extra_stop_ids or sampling_params.get("no_stop_trim"), (
            "❌ `no_stop_trim` must be set when stopping on the tool-call close token, "
            "otherwise sglang trims it and no tool call is ever parsed."
        )
        stop_token_ids = sorted(set(stop_token_ids + extra_stop_ids))

    try:
        for turn in range(max_turns):
            # Requesting past an abort stalls the weight sync and mixes policy versions.
            if state.aborted:
                sample.status = Sample.Status.ABORTED
                return sample

            # Clamp to whichever budget binds first -- context or response.
            remaining_context = max_context_len - len(sample.tokens)
            remaining_response = max_response_len - sample.response_length
            if remaining_context <= 0 or remaining_response <= 0:
                sample.status = Sample.Status.TRUNCATED
                break

            turn_sampling_params = dict(sampling_params)
            turn_sampling_params["max_new_tokens"] = min(
                sampling_params.get("max_new_tokens") or max_response_len,
                remaining_response,
                remaining_context,
            )
            if stop_token_ids:
                turn_sampling_params["stop_token_ids"] = stop_token_ids

            # Sample the rollout for one turn.
            payload = {
                "input_ids": sample.tokens,
                "sampling_params": turn_sampling_params,
                "return_logprob": True,
            }
            with trace_span(sample, "sglang_generate", attrs={"turn": turn}) as span:
                output = await post(url, payload, headers=headers)
                span.update(build_sglang_meta_trace_attrs(output["meta_info"]))
            meta_info = output["meta_info"]

            if meta_info["finish_reason"]["type"] == "abort":
                sample.status = Sample.Status.ABORTED
                return sample

            # The rollout and training tensors desync without logprobs.
            if "output_token_logprobs" not in meta_info:
                logger.warning(f"⚠️ Missing `output_token_logprobs` for sample {sample.index}; aborting.")
                sample.status = Sample.Status.ABORTED
                return sample

            # Append the engine's own token ids as trainable, never re-tokenized text.
            gen_ids = [item[1] for item in meta_info["output_token_logprobs"]]
            gen_log_probs = [item[0] for item in meta_info["output_token_logprobs"]]
            gen_text = output["text"]

            sample.append_response_tokens(
                args,
                tokens=gen_ids,
                log_probs=gen_log_probs,
                trainable=True,
                meta_info=meta_info,
                text=gen_text,
            )

            if meta_info["finish_reason"]["type"] == "length":
                sample.status = Sample.Status.TRUNCATED
                break

            content, had_eos = _split_eos(gen_text, eos)
            tool_calls = parser.extract_tool_calls(content, tool_schemas)
            messages.append({"role": "assistant", "content": _strip_reasoning(tokenizer, content)})

            if not tool_calls:
                sample.status = Sample.Status.COMPLETED
                break

            if turn == max_turns - 1:
                sample.status = Sample.Status.TRUNCATED
                break

            # Execute tool calls, off the event loop's thread by default.
            tool_call_start = time.perf_counter()
            results = await _offload(
                tool_manager_in_thread, tool_max_workers,
                call_tools,
                tool_manager, tool_calls, tools,
                client_ids, initial_state, session_id,
            )
            sample.non_generation_time += time.perf_counter() - tool_call_start
            results = [_truncate(r, max_tool_response_length, truncate_side) or "" for r in results]

            # Render against the history as it stands, then commit the tool turn to it.
            tool_messages = [{"role": "tool", "content": result} for result in results]
            tool_response_text = _render_tool_responses(
                tokenizer, messages, tool_messages, tool_schemas, eos, had_eos
            )
            messages.extend(tool_messages)
            if not tool_response_text:
                # Truncating here would hand the reward a trajectory that only looks short.
                return _mark_failed(sample, f"could not render the tool observation at turn {turn}")

            tool_response_ids = tokenizer(tool_response_text, add_special_tokens=False)["input_ids"]

            # Trim the observation's tail; it is unconstrained and can overflow the same budget.
            overflow = len(sample.tokens) + len(tool_response_ids) - max_context_len
            truncated_by_observation = overflow > 0
            if truncated_by_observation:
                tool_response_ids = tool_response_ids[: max(0, len(tool_response_ids) - overflow)]
                tool_response_text = tokenizer.decode(tool_response_ids)

            # Append the observation as non-trainable: the model did not write it.
            if tool_response_ids:
                sample.append_response_tokens(
                    args,
                    tokens=tool_response_ids,
                    trainable=False,
                    text=tool_response_text,
                )

            if truncated_by_observation:
                sample.status = Sample.Status.TRUNCATED
                break

    finally:
        # Close every env client, keeping the final state the reward grades.
        for env, client_id in client_ids.items():
            try:
                rollout_state[env] = await _offload(
                    tool_manager_in_thread, tool_max_workers, tool_manager.close_client, client_id
                )
            except Exception as e:
                logger.warning(f"⚠️ Error closing client {client_id}: {e}.")
        # Update in place: replacing the dict would drop keys slime itself owns.
        metadata["rollout_state"] = rollout_state
        if _cfg(args, "tool_log_messages", False):
            metadata["messages"] = messages

    if sample.status is Sample.Status.PENDING:
        sample.status = Sample.Status.COMPLETED
    if sample.response_length == 0:
        return _mark_failed(sample, "rollout produced no response tokens")
    return sample

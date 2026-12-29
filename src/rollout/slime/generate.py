"""Multi-turn tool-agent rollout for slime using ToolManager."""

from __future__ import annotations

import asyncio
import copy
import functools
import json
import logging
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from slime.utils.http_utils import post
from slime.observability.trace_utils import build_sglang_meta_trace_attrs, trace_span
from slime.utils.types import Sample

from src.tools.tool_manager import get_snapshot_tool_manager
from src.tools.frozen_menu import pinned_menu
from src.tools.discovery import PROTOCOL, TOOLS
from src.tools.tool_parser import get_tool_parser
from src.utils.chat_template import (
    _map_tokens_to_ids, _render_messages,
    _render_new_messages, _strip_reasoning_in_history, _truncate,
)
from src.utils.parser import to_JSON
from src.utils.qwen_tool_serialization import visible_final
from src.rollout.slime.format_mask import align_token_spans, locate_malformed_token_spans, locate_tool_call_token_spans
from src.rollout.slime.hierarchical import build_hierarchical_discovery, execute_hierarchical_tools
from src.rollout.slime.local_feedback import feedback_enabled
from src.rollout.slime.repetition import RepetitionTracker, state_digest
from src.rollout.slime.step_feedback import step_settings
from src.rollout.slime.calibrated_gae import calibrated_gae_settings, turn_balance_settings

logger = logging.getLogger(__name__)
logger.setLevel(os.getenv("LOGGING_LEVEL", "INFO"))

DEFAULT_TOOL_FORMAT = "qwen3_coder"
DEFAULT_MAX_INTERACTION_TURNS = 16
DEFAULT_MAX_TOOL_RESPONSE_LENGTH = 0
DEFAULT_TRUNCATE_SIDE = "middle"
DEFAULT_TOOL_MANAGER_IN_THREAD = True
DEFAULT_TOOL_MAX_WORKERS = 64
DEFAULT_STOP_ON_MALFORMED_TOOL_CALLS = True
DEFAULT_REWARD = {"score": 0.0, "task_score": 0.0, "success": 0.0, "penalty": 0.0,
                  "penalty_length": 0.0, "penalty_format": 0.0, "penalty_repetition": 0.0,
                  "graded": 0.0, "grader_error": 0.0}
TOOL_PARSE_ERROR = "Your previous messages look like a tool call but failed to parse. Please use the exact tool-calling format from your system prompt."

_BLOCKING_EXECUTOR: ThreadPoolExecutor | None = None


def GenerateState(args):
    # The loopback calibration runner has its own tokenizer and transport.
    from slime.rollout.sglang_rollout import GenerateState as State
    return State(args)


def _cfg(args, name: str, default: Any = None) -> Any:
    """Read an optional argument from `args`."""
    value = getattr(args, name, None)
    return default if value is None else value


def _blocking_executor(max_workers: int) -> ThreadPoolExecutor:
    """Process-wide thread pool for blocking calls, kept apart from the shared default executor."""
    global _BLOCKING_EXECUTOR
    if _BLOCKING_EXECUTOR is None:
        _BLOCKING_EXECUTOR = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="toolagent")
    return _BLOCKING_EXECUTOR


async def _offload(in_thread: bool, max_workers: int, fn, *fn_args):
    """Run a blocking `fn` on the worker pool so it cannot stall the event loop, inline otherwise."""
    if not in_thread:
        return fn(*fn_args)
    loop = asyncio.get_running_loop()
    operation = loop.run_in_executor(_blocking_executor(max_workers), functools.partial(fn, *fn_args))
    cancelled = None
    # Executor work keeps running after task cancellation. Wait for it before
    # cleanup can close a manager whose tool call is still mutating its world.
    while not operation.done():
        try:
            await asyncio.shield(operation)
        except asyncio.CancelledError as exc:
            cancelled = exc
        except Exception:
            break
    if cancelled is not None:
        if not operation.cancelled():
            operation.exception()  # Retrieve a failure from the finished thread.
        raise cancelled
    return operation.result()


def _final_reply(content: str) -> str:
    visible = content.rsplit("</think>", 1)[-1]
    return visible.split("<think>", 1)[0].strip()


async def _append_messages(
    args, sample, tokenizer, messages: list[dict], new_messages: list[dict], tool_schemas: list[dict],
    eos: str, tool_manager_in_thread: bool, tool_max_workers: int, max_context_len: int,
    *, evaluation: bool = False,
) -> bool:
    """Render, commit, and append a block of non-trainable messages."""
    text = await _offload(
        tool_manager_in_thread, tool_max_workers,
        _render_new_messages, tokenizer, messages, new_messages, tool_schemas, eos,
        {"enable_thinking": True} if evaluation else None,
    )
    messages.extend(new_messages)
    ids = tokenizer(text, add_special_tokens=False)["input_ids"]
    overflow = len(sample.tokens) + len(ids) - max_context_len
    truncated = overflow > 0
    if truncated:
        ids = ids[: max(0, len(ids) - overflow)]
        text = tokenizer.decode(ids)
    if ids:
        sample.append_response_tokens(args, tokens=ids, trainable=False, text=text)
    return truncated


async def _inject_user_turn(
    args, sample, metadata: dict, messages: list[dict], eval_manager, tool_schemas: list[dict],
    tokenizer, eos: str, tool_manager_in_thread: bool, tool_max_workers: int, max_context_len: int,
) -> bool:
    """Inject the next user message."""
    if eval_manager is not None:
        new_user_message = eval_manager.take_user_turn(metadata)
    else:
        user_turns = metadata.get("user_turns")
        if not isinstance(user_turns, list) or not user_turns:
            return False
        new_user_message = user_turns.pop(0)
    if not new_user_message:
        return False
    await _append_messages(
        args, sample, tokenizer, messages, new_user_message, tool_schemas,
        eos, tool_manager_in_thread, tool_max_workers, max_context_len,
        evaluation=eval_manager is not None,
    )
    return True


def _mark_failed(sample: Sample, reason: str) -> Sample:
    """Exclude infrastructure failures while keeping Slime's tensor fields aligned."""
    logger.warning(f"⚠️ Sample {sample.index} failed: {reason}")
    sample.status = Sample.Status.FAILED
    sample.remove_sample = True
    sample.reward = dict(DEFAULT_REWARD)
    if sample.response_length == 0:
        # A zero-length response breaks the length bookkeeping; emit a masked placeholder.
        sample.tokens = [0, 0]
        sample.response = ""
        sample.response_length = 1
    sample.loss_mask = [0] * sample.response_length
    sample.rollout_log_probs = [0.0] * sample.response_length
    # Slime validates top-p replay on every row, including masked placeholders.
    sample.rollout_top_p_token_ids = []
    sample.rollout_top_p_token_offsets = [0] * (sample.response_length + 1)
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
    repetition_tracker=None,
    step_trace=None,
) -> list[str]:
    """Execute tool calls sequentially."""
    results = []
    if repetition_tracker is not None:
        repetition_tracker.start_batch()
    for index, tool_call in enumerate(tool_calls):
        name = tool_call.name
        if name not in tools:
            if repetition_tracker is not None:
                repetition_tracker.reset()
            if step_trace is not None:
                step_trace.append()
            results.append(f"Unknown function '{name}'. Available tools: {sorted(tools)}")
            continue
        try:
            arguments = json.loads(tool_call.arguments)
        except (json.JSONDecodeError, TypeError) as e:
            if repetition_tracker is not None:
                repetition_tracker.reset()
            if step_trace is not None:
                step_trace.append()
            results.append(f"Invalid JSON in arguments for '{name}': {e}")
            continue
        # ToolManager returns policy-caused invocation errors as observations.
        # Host/configuration failures must reach generate's masked-failure path.
        env = tool_manager.resolve_server(name)
        client_id = client_ids.get(env)
        if client_id is None:
            client_id = f"{env}-{session_id}"
            tool_manager.get_or_create_client(client_id, initial_state.get(env, {}))
            client_ids[env] = client_id
            if step_trace is not None and not step_trace.error:
                try:
                    step_trace.check_opening(env, tool_manager.get_config(client_id))
                except Exception:
                    step_trace.error = "snapshot_error"
        before = state_digest(tool_manager.get_config(client_id)) if repetition_tracker is not None else None
        result = tool_manager.call_tool(client_id, name, arguments)
        results.append(result)
        if repetition_tracker is not None:
            snapshot = tool_manager.get_config(client_id)
            after = state_digest(snapshot)
            repetition_tracker.observe(index, name, arguments, result, before, after)
        if step_trace is not None and not step_trace.error:
            try:
                if repetition_tracker is None:
                    snapshot = tool_manager.get_config(client_id)
                step_trace.append(env, snapshot)
            except Exception:
                # Optional diagnostics cannot turn a valid outcome into an infrastructure failure.
                step_trace.error = "snapshot_error"
    return results


async def generate(args, sample: Sample, sampling_params: dict, evaluation: bool = False, *, runtime=None) -> Sample:
    """Run one multi-turn tool-agent rollout and return the trainable sample."""
    vars(sample).pop("_step_trace", None)
    sample.train_metadata = {"malformed_tool_call_spans": [], "repetition_tool_call_spans": []}
    eval_manager = None
    try:
        if evaluation:
            from src.eval.backend import create_eval_manager
            sample.metadata = to_JSON(sample.metadata, force_return_dict=True)

            def initialize_eval_manager():
                # Capture ownership inside the factory: cancellation can arrive
                # before the executor result is delivered back to this task.
                nonlocal eval_manager
                eval_manager = create_eval_manager(args, sample.metadata)

            await _offload(
                bool(_cfg(args, "tool_manager_in_thread", DEFAULT_TOOL_MANAGER_IN_THREAD)),
                int(_cfg(args, "tool_max_workers", DEFAULT_TOOL_MAX_WORKERS)),
                initialize_eval_manager,
            )
        return await _generate(args, sample, sampling_params, evaluation, eval_manager, runtime=runtime)
    except (AssertionError, NotImplementedError):
        raise
    except Exception as e:
        logger.exception(f"⚠️ Unexpected error in tool-agent rollout for sample {sample.index}: {e}.")
        if evaluation and isinstance(sample.metadata, dict):
            sample.metadata["eval_error"] = f"{type(e).__name__}: {e}"
        return _mark_failed(sample, f"{type(e).__name__}: {e}")
    finally:
        if eval_manager is not None:
            try:
                sample.metadata["rollout_state"] = await _offload(
                    bool(_cfg(args, "tool_manager_in_thread", DEFAULT_TOOL_MANAGER_IN_THREAD)),
                    int(_cfg(args, "tool_max_workers", DEFAULT_TOOL_MAX_WORKERS)),
                    eval_manager.close_all,
                )
            except Exception as e:
                sample.metadata["eval_error"] = f"Environment close failed: {type(e).__name__}: {e}"
                _mark_failed(sample, sample.metadata["eval_error"])


async def _generate(args, sample: Sample, sampling_params: dict, evaluation: bool, eval_manager=None, *, runtime=None) -> Sample:
    assert not args.partial_rollout, "Partial rollout cannot resume a stateful tool environment."
    assert not _cfg(args, "use_rollout_routing_replay", False), (
        "Rollout routing replay is not supported by the tool-agent rollout since routed experts cannot be stitched across turns."
    )

    # Clean up the rollout fields so they do not accumulate across retries
    sample.rollout_log_probs = None
    sample.rollout_top_p_token_ids = None
    sample.rollout_top_p_token_offsets = None
    sample.response = ""
    sample.response_length = 0
    sample.loss_mask = []
    sample.status = Sample.Status.PENDING
    sample.remove_sample = False
    sample.reward = None

    # Validate the sample and normalise every field the rollout reads
    metadata = to_JSON(sample.metadata, force_return_dict=True)
    sample.metadata = metadata
    tool_protocol = metadata.get("tool_protocol", "direct")
    if tool_protocol not in ("direct", PROTOCOL):
        raise ValueError(f"Invalid metadata.tool_protocol: {tool_protocol!r}")
    hierarchical = tool_protocol == PROTOCOL
    training_hierarchical = hierarchical and eval_manager is None
    # Only the host appends executed calls and their real, untruncated results.
    # Never reconstruct reward evidence from assistant-written tool markup.
    metadata["executed_trajectory"] = []
    for name in ("failure_reason", "reward_error", "eval_error", "format_alignment_error",
                 "repetition_alignment_error", "termination_reason", "_step_trace", "step_credit",
                 "_prefix_features", "calibrated_gae", "calibrated_gae_prefix_seconds"):
        metadata.pop(name, None)
    tool_manager_in_thread = bool(_cfg(args, "tool_manager_in_thread", DEFAULT_TOOL_MANAGER_IN_THREAD))
    tool_max_workers = int(_cfg(args, "tool_max_workers", DEFAULT_TOOL_MAX_WORKERS))

    from src.tools.tool_schema import validate_schema_exporter_version
    exporter_version = validate_schema_exporter_version(metadata.get("schema_exporter_version", 1))

    # Training rows declare exactly the frozen environments exposed to this task.
    initial_state = copy.deepcopy(to_JSON(metadata.get("initial_state"), force_return_dict=True))
    step_trace = None
    # Discovery calls do not map one-to-one to graded business actions.
    direct_training = not evaluation and not hierarchical
    use_gae = direct_training and calibrated_gae_settings(args)[0] != "off"
    record_turns = use_gae or (not evaluation and turn_balance_settings(args)[0] != "off")
    if record_turns:
        sample.train_metadata["turn_token_spans"] = []
    use_step = direct_training and metadata.get("grade_fcn") and step_settings(args)[0] != "off"
    if use_step or (use_gae and metadata.get("grade_fcn")):
        from src.rewards.step_credit import StepTrace

        step_trace = StepTrace(initial_state)
        if use_gae:
            step_trace.turn_call_counts = []
    envs = (metadata.get("envs") or []) if evaluation else metadata.get("envs")
    if not evaluation:
        assert isinstance(envs, dict) and envs, (
            f"Sample {sample.index} requires metadata.envs mapping environment names to frozen path/sha256 snapshots; re-export the dataset."
        )
        missing_state = [env for env in envs if env not in initial_state]
        assert not missing_state, f"The initial_state is missing states for envs: {missing_state}."

    # Get eval manager or tool manager
    tool_manager = None
    if evaluation:
        assert eval_manager is not None, "Evaluation requires an environment manager."
    else:
        tool_manager = await _offload(
            tool_manager_in_thread, tool_max_workers, get_snapshot_tool_manager, envs,
        )
        envs = list(envs)

    # Validate the messages; copy so the rollout's turn appends never mutate the sample's prompt.
    parsed_prompt = to_JSON(sample.prompt)
    if isinstance(parsed_prompt, list):
        messages = copy.deepcopy(parsed_prompt)
    else:
        assert isinstance(sample.prompt, str), "❌ The input messages must be a list or string."
        messages = [{"role": "user", "content": sample.prompt}]

    # Validate the user turns
    # Keep scripted turns replayable when Slime restarts an aborted rollout.
    turn_metadata = {**metadata, "user_turns": copy.deepcopy(to_JSON(metadata.get("user_turns", [])))}
    assert isinstance(turn_metadata["user_turns"], list), "❌ The user turns must be a list."

    # Inject the first user turn
    if messages[-1]["role"] == "user":
        first_turn = turn_metadata["user_turns"][0] if turn_metadata["user_turns"] else None
        if isinstance(first_turn, list) and first_turn and first_turn[-1] == messages[-1]:
            turn_metadata["user_turns"].pop(0)
    else:
        assert turn_metadata["user_turns"], "❌ The user_turns must not be empty when messages do not end with a user message."
        messages.extend(turn_metadata["user_turns"].pop(0))

    # Set session id
    sample.session_id = sample.session_id or str(uuid.uuid4())
    session_id = sample.session_id

    # Set up the tokenizer, the tool parser, and the rollout knobs
    state = GenerateState(args) if runtime is None else runtime
    tokenizer = state.tokenizer
    eos = tokenizer.eos_token
    assert eos, "❌ The tokenizer must define an EOS token."
    tool_parser = get_tool_parser(_cfg(args, "tool_format", DEFAULT_TOOL_FORMAT))
    repetition_tracker = (
        RepetitionTracker(_cfg(args, "reward_repetition_min_repeats", 3))
        if not evaluation and feedback_enabled(args, "repetition") else None
    )

    max_turns = int(_cfg(args, "max_interaction_turns", DEFAULT_MAX_INTERACTION_TURNS))
    max_tool_response_length = int(_cfg(args, "max_tool_response_length", DEFAULT_MAX_TOOL_RESPONSE_LENGTH))
    if evaluation:
        max_turns = int(_cfg(args, "eval_max_interaction_turns", max_turns))
        max_tool_response_length = int(_cfg(args, "eval_max_tool_response_length", max_tool_response_length))
    if max_turns < 1 or max_tool_response_length < 0:
        raise ValueError("Interaction turns must be positive and tool response limit nonnegative (0 means unlimited).")
    truncate_side = _cfg(args, "truncate_side", DEFAULT_TRUNCATE_SIDE)
    stop_on_malformed_tool_calls = bool(_cfg(args, "stop_on_malformed_tool_calls", DEFAULT_STOP_ON_MALFORMED_TOOL_CALLS))

    # Set up context and response length based on rollout or eval
    context_key = "eval_max_context_len" if evaluation else "rollout_max_context_len"
    response_key = "eval_max_response_len" if evaluation else "rollout_max_response_len"
    max_context_len = int(_cfg(args, context_key) or args.context_parallel_size * args.max_tokens_per_gpu)
    max_response_len = int(_cfg(args, response_key) or max_context_len)

    # Filter the tools using eval manager or tool manager.
    # Training hierarchical rows expose only the discovery menu; the frozen
    # direct tool catalog is used to build the runtime resolver.
    discovery = None
    if eval_manager is not None:
        tool_schemas = eval_manager.tool_schemas
        tools = eval_manager.tools
    elif training_hierarchical:
        tool_schemas = TOOLS
        tools = {schema["function"]["name"] for schema in tool_schemas}
        discovery = await _offload(
            tool_manager_in_thread, tool_max_workers,
            build_hierarchical_discovery, tool_manager, envs, exporter_version,
        )
    else:
        tool_schemas = tool_manager.filter_tools(envs, exporter_version=exporter_version) if envs else []
        if not evaluation and envs:
            tool_schemas = pinned_menu(tool_schemas, metadata)
        tools = {s["function"]["name"] for s in tool_schemas}
        if envs:
            assert tool_schemas, f"❌ Envs {envs} are registered but expose no tools."

    # Address the router, pinning the sample to one engine so its prefix stays cached
    url = f"http://{args.sglang_router_ip}:{args.sglang_router_port}/generate" if runtime is None else ""
    runtime_post = post if runtime is None else runtime.post
    headers = None
    if getattr(args, "router_policy", None) == "consistent_hashing":
        headers = {"X-SMG-Routing-Key": session_id}

    client_ids: dict[str, str] = {}
    rollout_state: dict[str, Any] = {env: initial_state.get(env, {}) for env in envs}
    # Parsed calls per assistant message (== per round); saved on every sample so the reward can grade them.
    all_tool_calls: list[list[dict]] = []
    attempted_tool_calls: list[list[dict]] = []

    # Apply the chat template and tokenize the prompt
    prompt_text = await _offload(
        tool_manager_in_thread, tool_max_workers, _render_messages, tokenizer, messages, tool_schemas, True,
        {"enable_thinking": True} if evaluation else None,
    )
    prompt_ids = tokenizer(prompt_text, add_special_tokens=False)["input_ids"]
    read_share = _cfg(args, "reward_step_link_share", 0)
    prerequisite_share = _cfg(args, "reward_step_prerequisite_share", 0)
    if use_step and (read_share or prerequisite_share) and not max_tool_response_length:
        from src.rewards.step_credit import mentioned_ids

        step_trace.link_context = dict(share=read_share, prerequisite_share=prerequisite_share,
                                      known=mentioned_ids(prompt_text) if read_share else [], actions=[], turns=[])
    if len(prompt_ids) >= max_context_len:
        return _mark_failed(sample, f"Length of prompt ({len(prompt_ids)} tokens) exceeds context budget ({max_context_len}).")
    sample.tokens = list(prompt_ids)

    # Set up stop tokens.
    stop_token_ids = list(sampling_params.get("stop_token_ids") or [])
    extra_stop_token_ids = _map_tokens_to_ids(tokenizer, _cfg(args, "stop_tokens", []))
    if extra_stop_token_ids:
        assert sampling_params.get("no_stop_trim"), (
            "❌ Please set `no_stop_trim=True` so the stop tokens will not be trimed."
        )
        stop_token_ids = sorted(set(stop_token_ids + extra_stop_token_ids))

    # Per-trajectory statistics for the reward function and wandb.
    stats = {
        "num_turns": 0,
        "num_generated_tokens": 0,
        "num_tool_calls": 0,
        "num_parse_failures": 0,
        "num_content_after_tool_call": 0,
        "num_hallucinated_tool_responses": 0,
        "num_repetition_single_calls": 0,
        "num_repetition_cycle_calls": 0,
    }
    # A benchmark may cap executed steps per user turn; exceeding it ends the rollout (BFCL's force_quit).
    step_limit = getattr(eval_manager, "max_steps_per_user_turn", None)
    user_turn_steps = 0

    # Start the multi-turn tool-agent rollout
    try:
        for turn in range(max_turns):
            # Abort
            if state.aborted:
                logger.warning(f"⚠️ Abort sample {sample.index} turn {turn}: rollout aborted by slime (state.aborted).")
                sample.status = Sample.Status.ABORTED
                return sample

            # Check the remaining context and response budgets.
            remaining_context = max_context_len - len(sample.tokens)
            # Benchmarks bound each model call; training shares a generated-token budget across the trajectory.
            remaining_response = max_response_len if evaluation else max_response_len - sample.effective_response_length
            if remaining_context <= 0 or remaining_response <= 0:
                metadata["termination_reason"] = "response_budget" if remaining_response <= 0 else "context_budget"
                sample.status = Sample.Status.TRUNCATED
                break

            #  Set up sampling parameters for this turn.
            turn_sampling_params = dict(sampling_params)
            turn_sampling_params["max_new_tokens"] = min(
                sampling_params.get("max_new_tokens") or max_response_len,
                remaining_response,
                remaining_context,
            )
            if stop_token_ids:
                turn_sampling_params["stop_token_ids"] = stop_token_ids

            # Sample the rollout for this turn.
            payload = {
                "input_ids": sample.tokens,
                "sampling_params": turn_sampling_params,
                "return_logprob": True,
            }
            with trace_span(sample, "sglang_generate", attrs={"turn": turn}) as span:
                output = await runtime_post(url, payload, headers=headers)
                span.update(build_sglang_meta_trace_attrs(output["meta_info"]))
            meta_info = output["meta_info"]

            # Abort before appending the rollout to the sample due to SGLang
            if meta_info["finish_reason"]["type"] == "abort":
                logger.warning(f"⚠️ Abort sample {sample.index} turn {turn}: SGLang request aborted, finish_reason={meta_info.get('finish_reason')}.")
                if not state.aborted:
                    return _mark_failed(sample, "SGLang aborted the request before producing a valid response.")
                sample.status = Sample.Status.ABORTED
                return sample

            # Abort if the rollout and training tensors desync without logprobs
            if "output_token_logprobs" not in meta_info:
                logger.warning(f"⚠️ Abort sample {sample.index} turn {turn}: missing `output_token_logprobs`, finish_reason={meta_info.get('finish_reason')}.")
                if state.aborted:
                    sample.status = Sample.Status.ABORTED
                    return sample
                return _mark_failed(sample, "SGLang omitted output_token_logprobs; the response cannot be trained.")

            # Append the engine's own token ids as trainable, never re-tokenized text
            gen_ids = [item[1] for item in meta_info["output_token_logprobs"]]
            gen_log_probs = [item[0] for item in meta_info["output_token_logprobs"]]
            gen_text = output["text"]
            response_start = sample.response_length

            sample.append_response_tokens(
                args,
                tokens=gen_ids,
                log_probs=gen_log_probs,
                trainable=True,
                meta_info=meta_info,
                text=gen_text,
            )
            stats["num_turns"] += 1
            stats["num_generated_tokens"] += len(gen_ids)
            if record_turns:
                sample.train_metadata["turn_token_spans"].append((response_start, response_start + len(gen_ids)))
            if use_gae and step_trace is not None:
                # Leave zero for malformed, unexecuted, and final replies.
                step_trace.turn_call_counts.append(0)
                before_calls = len(step_trace.updates)

            # Local policy supervision never changes benchmark parsing/grading.
            # Completed bad calls retain feedback even when later text hits a
            # budget; an unfinished call at the cut is not a format violation.
            if not evaluation and feedback_enabled(args, "format"):
                try:
                    bad_spans = locate_malformed_token_spans(
                        tool_parser, tokenizer, gen_ids, gen_text, tool_schemas,
                        validate_schema=bool(_cfg(args, "reward_validate_tool_schema", False)),
                        truncated=meta_info["finish_reason"]["type"] == "length",
                    )
                except ValueError as error:
                    metadata["format_alignment_error"] = str(error)
                    raise
                sample.train_metadata["malformed_tool_call_spans"].extend(
                    (response_start + start, response_start + end) for start, end in bad_spans
                )

            if meta_info["finish_reason"]["type"] == "length":
                metadata["termination_reason"] = (
                    "response_budget" if turn_sampling_params["max_new_tokens"] == remaining_response
                    else "context_budget" if turn_sampling_params["max_new_tokens"] == remaining_context
                    else "generation_limit"
                )
                sample.status = Sample.Status.TRUNCATED
                break

            # Parse the tool calls
            content = gen_text.removesuffix(eos)
            tool_calls = tool_parser.extract_tool_calls(content, tool_schemas)
            messages.append({"role": "assistant", "content": _strip_reasoning_in_history(tokenizer, content)})
            # One bucket per assistant message (== one per round), so the reward can align calls to turns.
            attempted_tool_calls.append([{"name": tc.name, "arguments": tc.arguments} for tc in tool_calls])
            all_tool_calls.append([])

            if not training_hierarchical:
                stats["num_tool_calls"] += len(tool_calls)
            if tool_calls and content.split(tool_parser.tool_call_end_token)[-1].strip():
                stats["num_content_after_tool_call"] += 1
            if tool_parser.tool_response_start_token in content:
                stats["num_hallucinated_tool_responses"] += 1


            # Stop the agentic turn or inject new user message
            malformed = not tool_calls and tool_parser.is_tool_call_attempt(content)
            if malformed:
                stats["num_parse_failures"] += 1
            if not tool_calls and (not malformed or stop_on_malformed_tool_calls):
                if await _inject_user_turn(
                    args, sample, turn_metadata, messages, eval_manager, tool_schemas,
                    tokenizer, eos, tool_manager_in_thread, tool_max_workers, max_context_len,
                ):
                    if discovery is not None:
                        discovery.loaded.clear()
                        discovery.browsed.clear()
                    if repetition_tracker is not None:
                        repetition_tracker.reset()
                    if step_trace is not None:
                        step_trace.link_context = None  # Further user input can independently disclose IDs.
                    user_turn_steps = 0
                    if len(sample.tokens) >= max_context_len or turn == max_turns - 1:
                        metadata["termination_reason"] = (
                            "context_budget" if len(sample.tokens) >= max_context_len else "turn_budget"
                        )
                        sample.status = Sample.Status.TRUNCATED
                        break
                    continue
                sample.status = Sample.Status.COMPLETED
                metadata["termination_reason"] = "completed"
                if eval_manager is None and not malformed and (reply := _final_reply(content)):
                    metadata["executed_trajectory"].append({"role": "assistant", "content": reply})
                    if use_step and not step_trace.error:
                        # Qwen may prefill the opening think tag in the prompt.
                        full = "<think>" + content if "</think>" in content and "<think>" not in content else content
                        try:
                            if visible_final(full) != (reply, True):
                                raise ValueError("Ambiguous terminal reasoning")
                            left = content.rfind(reply)
                            [(start, end)] = align_token_spans(tokenizer, gen_ids, gen_text,
                                                               [(left, left + len(reply))])
                            step_trace.spans.append((response_start + start, response_start + end))
                        except Exception:
                            if use_gae:
                                step_trace.alignment_error = "final_alignment"
                            else:
                                step_trace.error = "final_alignment"
                elif use_step:
                    if use_gae:
                        step_trace.alignment_error = "no_final"
                    else:
                        step_trace.error = "no_final"
                break

            # Match StatefulToolEnv's model-round budget: the final assistant
            # response is recorded, but its tool batch is not executed.
            if turn == max_turns - 1:
                metadata["termination_reason"] = "turn_budget"
                sample.status = Sample.Status.TRUNCATED
                break

            # Execute tool calls
            execution_events = []
            if malformed:
                if repetition_tracker is not None:
                    repetition_tracker.reset()
                if step_trace is not None:
                    step_trace.link_context = None
                results = [TOOL_PARSE_ERROR]
            else:
                tool_call_start = time.perf_counter()
                if eval_manager is not None:
                    results = await _offload(
                        tool_manager_in_thread, tool_max_workers,
                        eval_manager.call_tools, tool_calls, tools, session_id,
                    )
                elif training_hierarchical:
                    results, execution_events = await _offload(
                        tool_manager_in_thread, tool_max_workers,
                        execute_hierarchical_tools,
                        tool_manager, tool_calls, tools, discovery,
                        client_ids, initial_state, session_id, repetition_tracker,
                    )
                else:
                    results = await _offload(
                        tool_manager_in_thread, tool_max_workers,
                        call_tools,
                        tool_manager, tool_calls, tools,
                        client_ids, initial_state, session_id,
                        repetition_tracker, step_trace,
                    )
                sample.non_generation_time += time.perf_counter() - tool_call_start
                all_tool_calls[-1] = attempted_tool_calls[-1]
                if training_hierarchical:
                    stats["num_tool_calls"] += len(execution_events)
                    if execution_events:
                        metadata["executed_trajectory"].extend([
                            {"role": "assistant", "tools": [
                                {"name": event["name"], "arguments": event["arguments"]}
                                for event in execution_events
                            ]},
                            {"role": "tool", "tools": [
                                {"name": event["name"], "result": event["raw_result"]}
                                for event in execution_events
                            ]},
                        ])
                elif eval_manager is None:
                    if use_gae and step_trace is not None:
                        step_trace.turn_call_counts[-1] = len(step_trace.updates) - before_calls
                    if use_step and not step_trace.error:
                        try:
                            spans = locate_tool_call_token_spans(
                                tool_parser, tokenizer, gen_ids, gen_text, tool_schemas,
                                tool_calls, range(len(tool_calls)),
                            )
                            if len(spans) != len(tool_calls):
                                raise ValueError("Ambiguous action boundaries")
                            from src.tools.argument_schema import validate_tool_args_against_schema

                            schemas = {t["function"]["name"]: t for t in tool_schemas}
                            for call, (start, end) in zip(tool_calls, spans, strict=True):
                                if validate_tool_args_against_schema(call.name, json.loads(call.arguments), schemas):
                                    step_trace.blocked.append(len(step_trace.spans))
                                step_trace.spans.append((response_start + start, response_start + end))
                            if (context := step_trace.link_context) is not None:
                                context["turns"].extend([len(context["actions"])] * len(spans))
                                context["actions"].append(mentioned_ids(content) if read_share else [])
                        except Exception:
                            if use_gae:
                                # A call-token alignment failure must not stop turn-level snapshots.
                                step_trace.alignment_error = "call_alignment"
                            else:
                                step_trace.error = "call_alignment"
                    metadata["executed_trajectory"].extend([
                        {"role": "assistant", "tools": copy.deepcopy(attempted_tool_calls[-1])},
                        {"role": "tool", "tools": [
                            {"name": call.name, "result": result}
                            for call, result in zip(tool_calls, results, strict=True)
                        ]},
                    ])
                if repetition_tracker is not None:
                    selected = repetition_tracker.finish_batch()
                    try:
                        repeat_spans = locate_tool_call_token_spans(
                            tool_parser, tokenizer, gen_ids, gen_text, tool_schemas, tool_calls, selected,
                        )
                    except ValueError as error:
                        metadata["repetition_alignment_error"] = str(error)
                        raise
                    sample.train_metadata["repetition_tool_call_spans"].extend(
                        (response_start + start, response_start + end) for start, end in repeat_spans
                    )
                    for kind in selected.values():
                        stats[f"num_repetition_{kind}_calls"] += 1
                user_turn_steps += 1
            results = [_truncate(r, max_tool_response_length, truncate_side) or "" for r in results]

            # Render, commit, and append the observation as non-trainable: the model did not write it.
            tool_messages = [{"role": "tool", "content": result} for result in results]
            truncated_by_observation = await _append_messages(
                args, sample, tokenizer, messages, tool_messages, tool_schemas,
                eos, tool_manager_in_thread, tool_max_workers, max_context_len,
                evaluation=evaluation,
            )
            if truncated_by_observation:
                metadata["termination_reason"] = "context_budget"
                sample.status = Sample.Status.TRUNCATED
                break
            if step_limit is not None and user_turn_steps > step_limit:
                metadata["termination_reason"] = "step_budget"
                sample.status = Sample.Status.TRUNCATED
                break
    finally:
        # Close every env client, keeping the final state the reward grades.
        close_errors = []
        if eval_manager is None:
            for env, client_id in client_ids.items():
                try:
                    rollout_state[env] = await _offload(
                        tool_manager_in_thread, tool_max_workers, tool_manager.close_client, client_id
                    )
                except Exception as e:
                    logger.warning(f"⚠️ Error closing client {client_id}: {e}.")
                    close_errors.append(f"{env}: {type(e).__name__}: {e}")

        metadata["rollout_state"] = rollout_state
        metadata["rollout_stats"] = stats
        metadata["messages"] = messages
        metadata["tool_calls"] = all_tool_calls
        metadata["attempted_tool_calls"] = attempted_tool_calls
        if close_errors:
            _mark_failed(sample, "Environment close failed: " + "; ".join(close_errors))
        elif step_trace is not None and (sample.status is Sample.Status.COMPLETED
                                         or (use_gae and sample.status is Sample.Status.TRUNCATED)):
            # Host-only scratch space. The reward worker consumes it before BatchBuilder.
            sample._step_trace = step_trace

    if sample.status is Sample.Status.PENDING:
        sample.status = Sample.Status.COMPLETED
    if sample.response_length == 0:
        return _mark_failed(sample, "The rollout produced no response tokens")
    return sample

import asyncio
import json
import logging
import re
from dataclasses import replace
from types import SimpleNamespace
from typing import Optional, Tuple

import litellm
from agents.extensions.models.litellm_model import LitellmModel
from agents.models.openai_responses import OpenAIResponsesModel
from litellm.llms.openai.chat.gpt_transformation import OpenAIChatCompletionStreamingHandler
from openai import AsyncStream

from src.utils import telemetry
from src.utils.decorator import ContextOverflowError

# Server-reported model names carry no provider prefix, so litellm's usage lookup prints a banner on every stream
litellm.suppress_debug_info = True

_DEGEN_MIN_SCAN_LEN = 5000
_DEGEN_MIN_RUN_LEN = 2000
_DEGEN_MAX_RETRIES = 2
_DEGEN_PATTERN = re.compile(r'(.{1,32}?)(?:\1){199,}', re.DOTALL)
_CONTEXT_OVERFLOW = re.compile(r"maximum context length of (\d+) tokens.*?(\d+) tokens from the input", re.DOTALL)
# sglang, when the input alone exceeds the context
_INPUT_OVERFLOW = re.compile(r"input \((\d+) tokens\) is longer than the model's context length \((\d+) tokens\)")
_MIN_COMPLETION = 4096
_SLOWEST_DECODE_TPS = 15  # a healthy but slow server must still finish a full max_tokens generation
_INVALID_ARGUMENTS_KEY = "_invalid_arguments"
_INVALID_ARGUMENTS_KEPT = 500


def _context_usage(message: str) -> Optional[Tuple[int, int]]:
    """(context length, prompt tokens) from a server's context-overflow rejection, or None for other rejections."""
    if match := _CONTEXT_OVERFLOW.search(message):
        return int(match.group(1)), int(match.group(2))
    if match := _INPUT_OVERFLOW.search(message):
        return int(match.group(2)), int(match.group(1))
    return None


def _truncate_degenerate(text: str) -> Optional[str]:
    """Return `text` truncated at the first degenerate repetition run, or None if clean."""
    if len(text) < _DEGEN_MIN_SCAN_LEN:
        return None
    for match in _DEGEN_PATTERN.finditer(text):
        if len(match.group(0)) < _DEGEN_MIN_RUN_LEN:
            continue
        unit = match.group(1)
        keep = match.start() + len(unit) * 3
        return text[:keep] + f"\n[Degenerate repetition of {unit!r} truncated here.]"
    return None


def _fix_degenerate_items(items: list, apply: bool) -> bool:
    """Scan response items' text fields for degenerate runs; mutate them in place when `apply`."""
    found = False
    for item in items:
        arguments = getattr(item, "arguments", None)
        if isinstance(arguments, str):
            truncated = _truncate_degenerate(arguments)
            if truncated is not None:
                found = True
                if apply:
                    item.arguments = truncated
        for collection in ("content", "summary"):
            parts = getattr(item, collection, None)
            if not isinstance(parts, list):
                continue
            for part in parts:
                text = getattr(part, "text", None)
                if isinstance(text, str):
                    truncated = _truncate_degenerate(text)
                    if truncated is not None:
                        found = True
                        if apply:
                            part.text = truncated
    return found


def _valid_arguments(arguments: str) -> str:
    """`arguments` if it is valid JSON, else a JSON object the tool refuses; replaying invalid JSON 400s the server."""
    if not arguments.strip():
        return "{}"
    try:
        json.loads(arguments)
    except ValueError:
        return json.dumps({_INVALID_ARGUMENTS_KEY: arguments[:_INVALID_ARGUMENTS_KEPT]}, ensure_ascii=False)
    return arguments


def _sanitize_tool_arguments(items: list) -> int:
    """Make every function call's arguments valid JSON in place; return how many were replaced."""
    replaced = 0
    for item in items:
        arguments = getattr(item, "arguments", None)
        if getattr(item, "type", None) == "function_call" and isinstance(arguments, str):
            valid = _valid_arguments(arguments)
            if valid != arguments:
                item.arguments = valid
                replaced += 1
    return replaced


class _DegenGuard:
    """Resample degenerate responses and track billed usage, including retries."""

    idle_timeout: Optional[float] = 300.0  # longest silence between streamed chunks

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.billed = {
            "requests": 0, "prompt_tokens": 0, "cache_hit_tokens": 0,
            "completion_tokens": 0, "reasoning_tokens": 0,
        }
        # Requests killed by the wall-clock guard: billed by the provider, but no
        # usage ever comes back, so they can only be counted, not priced
        self.aborted_requests = 0

    def _record_billed(self, usage) -> None:
        """Tally one billed response, kept or discarded."""
        if usage is None:
            return
        self.billed["requests"] += usage.requests
        self.billed["prompt_tokens"] += usage.input_tokens
        self.billed["completion_tokens"] += usage.output_tokens
        self.billed["cache_hit_tokens"] += getattr(usage.input_tokens_details, "cached_tokens", 0) or 0
        self.billed["reasoning_tokens"] += getattr(usage.output_tokens_details, "reasoning_tokens", 0) or 0

    async def _next_chunk(self, iterator):
        """The iterator's next item; a stream silent for `idle_timeout` is a stall, not a slow generation."""
        try:
            return await asyncio.wait_for(iterator.__anext__(), self.idle_timeout)
        except asyncio.TimeoutError as exc:
            self.aborted_requests += 1
            raise litellm.Timeout(
                f"No chunk within {self.idle_timeout:.0f}s", model=self.model, llm_provider="litellm",
            ) from exc

    async def get_response(self, *args, **kwargs):
        # Total cap: the configured timeout, raised so a full max_tokens generation fits at slow decode
        settings = kwargs.get("model_settings") if "model_settings" in kwargs else (args[2] if len(args) > 2 else None)
        timeout = (getattr(settings, "extra_args", None) or {}).get("timeout")
        if timeout is not None:
            timeout = max(timeout, (getattr(settings, "max_tokens", None) or 0) / _SLOWEST_DECODE_TPS)
            # The SDK's own request deadline must not expire before this outer guard.
            settings = replace(settings, extra_args={**settings.extra_args, "timeout": timeout})
            if "model_settings" in kwargs:
                kwargs = {**kwargs, "model_settings": settings}
            else:
                args = (*args[:2], settings, *args[3:])
        response = None
        for attempt in range(_DEGEN_MAX_RETRIES + 1):
            try:
                response = await asyncio.wait_for(super().get_response(*args, **kwargs), timeout)
            except asyncio.TimeoutError as exc:
                self.aborted_requests += 1
                raise litellm.Timeout(f"No response within {timeout:.0f}s", model=self.model, llm_provider="litellm") from exc
            self._record_billed(response.usage)
            if not _fix_degenerate_items(response.output, apply=False):
                break
            if attempt < _DEGEN_MAX_RETRIES:
                telemetry.count_retry("degenerate")
                logging.getLogger(__name__).warning(
                    "🌀 Degenerate repetition detected on %s; resampling (%d/%d)", self.model, attempt + 1, _DEGEN_MAX_RETRIES,
                )
        else:
            _fix_degenerate_items(response.output, apply=True)
            logging.getLogger(__name__).warning(
                "🌀 Degenerate repetition persisted after %d retries; truncated in place", _DEGEN_MAX_RETRIES,
            )
        if replaced := _sanitize_tool_arguments(response.output):
            logging.getLogger(__name__).warning(
                "Replaced %d tool call(s) with invalid JSON arguments from %s", replaced, self.model,
            )
        return response


def _hpc4_sse_text(value):
    # The HPC4 relay puts UTF-8 bytes in Latin-1 code points inside SSE JSON.
    if not isinstance(value, str) or value.isascii():
        return value
    try:
        return value.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return value


def _decode_hpc4_message(message):
    for field in ("content", "reasoning_content", "refusal"):
        if isinstance(value := getattr(message, field, None), str):
            setattr(message, field, _hpc4_sse_text(value))
    extra = getattr(message, "provider_specific_fields", None)
    if isinstance(extra, dict) and isinstance(extra.get("reasoning_content"), str):
        extra["reasoning_content"] = _hpc4_sse_text(extra["reasoning_content"])
    for call in getattr(message, "tool_calls", None) or ():
        fn = getattr(call, "function", None)
        if fn and isinstance(fn.arguments, str):
            fn.arguments = _hpc4_sse_text(fn.arguments)


async def _hpc4_deltas(stream):
    try:
        async for item in stream:
            for choice in item.choices:
                _decode_hpc4_message(choice.delta)
            yield item
    finally:
        if close := getattr(stream, "aclose", None):
            await close()


def _strip_reasoning_items(items):
    """Copy `items` without replayed reasoning items; returns `(items, removed)`."""
    if not isinstance(items, list):
        return items, False
    stripped = [
        item for item in items
        if not ((isinstance(item, dict) and item.get("type") == "reasoning")
                or getattr(item, "type", None) == "reasoning")
    ]
    return stripped, len(stripped) < len(items)


def _is_reasoning_content_rejection(exc: BaseException) -> bool:
    """Whether a gateway compliance policy rejected replayed `reasoning_content`."""
    message = str(exc)
    return "unauthorized_access_rejected" in message and "reasoning_content" in message


class _UsageTap:
    """An openai AsyncStream passed through unchanged, noting each chunk's usage as the SDK parsed it."""

    def __init__(self, stream, seen: SimpleNamespace):
        self._stream, self._seen = stream, seen

    def __getattr__(self, name):
        return getattr(self._stream, name)

    def __aiter__(self):
        return self

    async def __anext__(self):
        chunk = await self._stream.__anext__()
        if (usage := getattr(chunk, "usage", None)) is not None:
            self._seen.usage = usage
        return chunk


async def _sse_usage(lines, seen: SimpleNamespace):
    """SSE lines passed through unchanged, noting each usage block as raw JSON."""
    async for line in lines:
        text = line.decode("utf-8", "replace") if isinstance(line, bytes) else line
        if isinstance(text, str) and '"usage"' in text:
            payload = OpenAIChatCompletionStreamingHandler.string_to_dict_parser(text)
            if isinstance(payload, dict) and payload.get("usage") is not None:
                seen.usage = payload["usage"]
        yield line


def _tap_raw_usage(stream) -> SimpleNamespace:
    """Note the provider's last usage block before LiteLLM's `Usage` turns an omitted count into 0.

    Only OpenAI chat-completions boundaries are readable: the openai SDK stream, or LiteLLM's
    SSE handler (deepseek, hosted_vllm, ...). Any other provider's usage stays None (unknown).
    """
    seen = SimpleNamespace(usage=None, supported=False)
    raw = getattr(stream, "completion_stream", None)
    if isinstance(raw, AsyncStream):
        seen.supported = True
        stream.completion_stream = _UsageTap(raw, seen)
    elif isinstance(raw, OpenAIChatCompletionStreamingHandler):
        seen.supported = True
        raw.streaming_response = _sse_usage(raw.streaming_response, seen)
    return seen


def _field(raw, name):
    """One field of a provider usage block, parsed by the openai SDK or straight from JSON."""
    return raw.get(name) if isinstance(raw, dict) else getattr(raw, name, None)


def _reported_usage(raw) -> Optional[dict]:
    """Chat-completions usage exactly as the provider sent it, or None when it sent none."""
    cached = _field(_field(raw, "prompt_tokens_details"), "cached_tokens")
    if cached is None:
        cached = _field(raw, "prompt_cache_hit_tokens")
    return telemetry.usage(_field(raw, "prompt_tokens"), _field(raw, "completion_tokens"), cached,
                           _field(_field(raw, "completion_tokens_details"), "reasoning_tokens"))


class DegenGuardLitellmModel(_DegenGuard, LitellmModel):
    hpc4_sse = False
    # Queue/connect time precedes a stream; do not charge it to the chunk-idle budget.
    request_timeout: Optional[float] = 900.0

    async def _open(self, system_instructions, input, settings, args, kwargs, *, traced: bool):
        """Open one streamed request; a traced one is a telemetry request row until its stream ends."""
        request = telemetry.Request(self.model) if traced else None
        try:
            try:
                response, chunks = await asyncio.wait_for(
                    super()._fetch_response(
                        system_instructions, input, settings, *args, stream=True, **kwargs,
                    ),
                    self.request_timeout,
                )
            except asyncio.TimeoutError as exc:
                if self.request_timeout is None:
                    raise  # No local deadline: preserve an upstream timeout without formatting None.
                self.aborted_requests += 1
                raise litellm.Timeout(
                    f"No response headers within {self.request_timeout:.0f}s",
                    model=self.model, llm_provider="litellm",
                ) from exc
        except BaseException as exc:
            if request is not None:
                request.finish(error=exc)
            raise
        return request, response, chunks

    async def _fetch_response(self, system_instructions, input, model_settings, *args, stream=False, **kwargs):
        # Stream internally: gateways drop long non-streamed generations (malformed body after ~6 min)
        settings = model_settings if stream else replace(model_settings, include_usage=True)
        try:
            request, response, chunks = await self._open(
                system_instructions, input, settings, args, kwargs, traced=not stream,
            )
        except litellm.BadRequestError as exc:
            # A bounded-context server rejects prompt plus max_tokens; shrink the completion to the room left
            usage = _context_usage(str(exc))
            if usage is None:
                if isinstance(exc, litellm.ContextWindowExceededError):
                    raise ContextOverflowError(f"Context limit reached: {exc}") from exc
                if _is_reasoning_content_rejection(exc):
                    stripped, removed = _strip_reasoning_items(input)
                    if removed:
                        logging.getLogger(__name__).warning(
                            "Gateway rejected replayed reasoning_content on %s; retrying once without prior reasoning",
                            self.model,
                        )
                        telemetry.count_retry("reasoning_replay")
                        request, response, chunks = await self._open(
                            system_instructions, stripped, settings, args, kwargs, traced=not stream,
                        )
                    else:
                        raise
                else:
                    raise
            else:
                limit, prompt_tokens = usage
                room = limit - prompt_tokens - 512
                if settings.max_tokens and room >= settings.max_tokens:
                    if isinstance(exc, litellm.ContextWindowExceededError):
                        raise ContextOverflowError(f"Context limit reached: {exc}") from exc
                    raise
                if room < _MIN_COMPLETION:
                    # Resending the same history fails identically; the caller must shorten it
                    raise ContextOverflowError(
                        f"Context limit reached: the conversation is {prompt_tokens} tokens of a "
                        f"{limit}-token context, leaving no room to answer."
                    ) from exc
                logging.getLogger(__name__).warning("Context nearly full; completion limited to %d tokens", room)
                telemetry.count_retry("context_shrink")
                try:
                    request, response, chunks = await self._open(
                        system_instructions, input, replace(settings, max_tokens=room), args, kwargs, traced=not stream,
                    )
                except litellm.BadRequestError as retry_exc:
                    if isinstance(retry_exc, litellm.ContextWindowExceededError) or _context_usage(str(retry_exc)):
                        raise ContextOverflowError(
                            f"Context limit reached: a {room}-token completion still overflows the {limit}-token context."
                        ) from retry_exc
                    raise
        except (litellm.APIError, getattr(litellm, "PermissionDeniedError", litellm.exceptions.PermissionDeniedError)) as exc:
            if not _is_reasoning_content_rejection(exc):
                raise
            stripped, removed = _strip_reasoning_items(input)
            if not removed:
                raise
            logging.getLogger(__name__).warning(
                "Gateway rejected replayed reasoning_content on %s; retrying once without prior reasoning",
                self.model,
            )
            telemetry.count_retry("reasoning_replay")
            request, response, chunks = await self._open(
                system_instructions, stripped, settings, args, kwargs, traced=not stream,
            )
        if stream:
            return response, _hpc4_deltas(chunks) if self.hpc4_sse else chunks
        raw_usage = _tap_raw_usage(chunks)
        collected = []
        try:
            iterator = chunks.__aiter__()
            try:
                while True:
                    try:
                        collected.append(await self._next_chunk(iterator))
                    except StopAsyncIteration:
                        break
            finally:
                # A cancelled or stalled request must release its HTTP connection
                if close := getattr(chunks, "aclose", None):
                    try:
                        await close()
                    except Exception:
                        pass
            response = litellm.stream_chunk_builder(collected)
            if response is None:
                raise litellm.InternalServerError("Stream ended without chunks", "litellm", self.model)
        except BaseException as exc:
            request.finish(error=exc)
            raise
        usage = _reported_usage(raw_usage.usage)
        request.finish(usage=usage, usage_status=None if raw_usage.supported else "unsupported_transport")
        if self.hpc4_sse:
            for choice in response.choices:
                _decode_hpc4_message(choice.message)
        if usage is None or usage["prompt_tokens"] is None or usage["completion_tokens"] is None:
            logging.getLogger(__name__).warning(
                "Stream from %s reported no complete usage; spend is undercounted", self.model)
        return response


class DegenGuardResponsesModel(_DegenGuard, OpenAIResponsesModel):
    async def _fetch_response(self, *args, stream=False, **kwargs):
        if stream:
            return await super()._fetch_response(*args, stream=True, **kwargs)
        request = telemetry.Request(self.model)
        try:
            events = await super()._fetch_response(*args, stream=True, **kwargs)
        except BaseException as exc:
            request.finish(error=exc)
            raise
        # A streamed request survives proxy read timeouts (e.g. Cloudflare's 120 s) on long generations
        try:
            iterator = events.__aiter__()
            while True:
                try:
                    event = await self._next_chunk(iterator)
                except StopAsyncIteration:
                    break
                if event.type in {"response.completed", "response.incomplete"}:
                    raw = getattr(event.response, "usage", None)
                    request.finish(usage=telemetry.usage(
                        _field(raw, "input_tokens"), _field(raw, "output_tokens"),
                        _field(_field(raw, "input_tokens_details"), "cached_tokens"),
                        _field(_field(raw, "output_tokens_details"), "reasoning_tokens"),
                    ))
                    if raw is not None:
                        for attr in ("input_tokens", "output_tokens", "total_tokens"):
                            if getattr(raw, attr, None) is None:
                                setattr(raw, attr, 0)
                    return event.response
                if event.type in {"response.failed", "error"}:
                    raise litellm.InternalServerError(f"Streamed response failed: {event}", "openai", self.model)
            raise litellm.InternalServerError("Stream ended without a completed response", "openai", self.model)
        except BaseException as exc:
            request.finish(error=exc)
            raise
        finally:
            # Terminal events do not exhaust the SDK iterator or close its HTTP context.
            close = getattr(events, "aclose", None) or getattr(events, "close", None)
            if close is not None:
                await close()

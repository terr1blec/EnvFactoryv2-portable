import asyncio
import logging
import re
from typing import Optional

import litellm
from agents.extensions.models.litellm_model import LitellmModel


_DEGEN_MIN_SCAN_LEN = 5000
_DEGEN_MIN_RUN_LEN = 2000
_DEGEN_MAX_RETRIES = 2
_DEGEN_PATTERN = re.compile(r'(.{1,32}?)(?:\1){199,}', re.DOTALL)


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


class DegenGuardLitellmModel(LitellmModel):
    """LitellmModel that resamples on degenerate repetition and truncates as a last resort.

    Tracks every response the provider bills us for, including the resampled ones the
    caller never sees, so discarded spend can be reconciled against what runs logged.
    """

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

    async def get_response(self, *args, **kwargs):
        # A stalled stream can outlive litellm's own timeout by an hour; enforce it on the wall clock
        settings = kwargs.get("model_settings") if "model_settings" in kwargs else (args[2] if len(args) > 2 else None)
        timeout = (getattr(settings, "extra_args", None) or {}).get("timeout")
        response = None
        for attempt in range(_DEGEN_MAX_RETRIES + 1):
            try:
                response = await asyncio.wait_for(super().get_response(*args, **kwargs), timeout)
            except asyncio.TimeoutError as exc:
                self.aborted_requests += 1
                raise litellm.Timeout(f"No response within {timeout:.0f}s", model=self.model, llm_provider="litellm") from exc
            self._record_billed(response.usage)
            if not _fix_degenerate_items(response.output, apply=False):
                return response
            if attempt < _DEGEN_MAX_RETRIES:
                logging.getLogger(__name__).warning(
                    "🌀 Degenerate repetition detected on %s; resampling (%d/%d)", self.model, attempt + 1, _DEGEN_MAX_RETRIES,
                )
        _fix_degenerate_items(response.output, apply=True)
        logging.getLogger(__name__).warning(
            "🌀 Degenerate repetition persisted after %d retries; truncated in place", _DEGEN_MAX_RETRIES,
        )
        return response

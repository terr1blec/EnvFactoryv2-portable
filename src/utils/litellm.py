import logging
import re
from typing import Optional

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
    """LitellmModel that resamples on degenerate repetition and truncates as a last resort."""

    async def get_response(self, *args, **kwargs):
        response = None
        for attempt in range(_DEGEN_MAX_RETRIES + 1):
            response = await super().get_response(*args, **kwargs)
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

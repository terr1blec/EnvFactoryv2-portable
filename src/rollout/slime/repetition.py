"""Detect unchanged failed retries from host execution, never transcript claims."""

from collections import deque
import hashlib
import json


# These deterministic input/version rejections require changed arguments or state.
# Empty lookups, conflicts, pending work, timeouts and unclassified exceptions are
# deliberately excluded. Matching an error word in arbitrary tool text is unsafe.
NONRETRYABLE_ERRORS = frozenset({
    "INVALID_ARGUMENT", "INVALID_INPUT", "VALIDATION_ERROR",
    "INVALID_PREVIOUS_VERSION", "INVALID_PREDECESSOR", "INVALID_VERSION_CHAIN",
    "INVALID_SUPERSEDES", "INVALID_SUPERSEDES_VERSION", "WRONG_SUPERSEDES_VERSION",
    "PREDECESSOR_MISMATCH", "PREDECESSOR_INVALID", "VERSION_SEQUENCE_ERROR",
})
MAX_CYCLE_CALLS = 4


def canonical_json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def state_digest(config):
    return hashlib.sha256(canonical_json(config).encode()).hexdigest()


def nonretryable_error(result):
    try:
        payload = json.loads(result) if isinstance(result, str) else result
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("retryable") is True:
        return None
    error = payload.get("error")
    if isinstance(error, dict):
        if error.get("retryable") is True:
            return None
        code = error.get("code")
    else:
        code = error
    if not isinstance(code, str):
        return None
    code = code.upper()
    return code if code in NONRETRYABLE_ERRORS else None


class RepetitionTracker:
    """Bounded history for single-call streaks, short cycles and repeated batches.

    State-changing operations invalidate the whole current stall segment. Each
    event also carries its own environment-state hash, so a changed prerequisite
    cannot match a prior cycle. Only current-batch failed calls receive feedback.
    """

    def __init__(self, min_repeats=3):
        if isinstance(min_repeats, bool) or not isinstance(min_repeats, int) or min_repeats < 2:
            raise ValueError("Repetition minimum must be an integer of at least two.")
        self.min_repeats = min_repeats
        self.calls = deque(maxlen=MAX_CYCLE_CALLS * min_repeats)
        self.batches = deque(maxlen=min_repeats)
        self.batch_id = 0
        self.selected = {}
        self.current = []

    def reset(self):
        self.calls.clear()
        self.batches.clear()
        self.current.clear()

    def start_batch(self):
        self.batch_id += 1
        self.selected = {}
        self.current = []

    def observe(self, index, name, arguments, result, before, after):
        unchanged = before == after
        if not unchanged:
            self.reset()
        # The full result is part of the evidence: identical error codes alone
        # must not hide changed feedback. Arguments retain values and JSON types.
        try:
            normalized_result = json.loads(result) if isinstance(result, str) else result
        except (TypeError, ValueError):
            normalized_result = result
        error = nonretryable_error(normalized_result) if unchanged else None
        key = (name, canonical_json(arguments), state_digest(normalized_result), before, after, error)
        event = (key, self.batch_id, index)
        self.calls.append(event)
        self.current.append(event)
        history = list(self.calls)
        for period in range(1, MAX_CYCLE_CALLS + 1):
            length = period * self.min_repeats
            if len(history) < length:
                continue
            tail = history[-length:]
            unit = [entry[0] for entry in tail[-period:]]
            if [entry[0] for entry in tail] != unit * self.min_repeats:
                continue
            kind = "single" if period == 1 else "cycle"
            for entry in tail[-period:]:
                if entry[1] == self.batch_id and entry[0][-1] is not None:
                    self.selected.setdefault(entry[2], kind)

    def finish_batch(self):
        # Do not treat a partially state-changing batch as a repeated batch.
        # reset() drops earlier events from current; their original indices
        # expose that truncation below.
        if self.current and [entry[2] for entry in self.current] == list(range(len(self.current))):
            batch = tuple(entry[0] for entry in self.current)
            self.batches.append(batch)
            if len(self.batches) == self.min_repeats and all(item == batch for item in self.batches):
                for entry in self.current:
                    if entry[0][-1] is not None:
                        self.selected.setdefault(entry[2], "cycle" if len(batch) > 1 else "single")
        else:
            self.batches.clear()
        return dict(sorted(self.selected.items()))

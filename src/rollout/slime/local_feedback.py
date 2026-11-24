"""Shared budgets for auxiliary policy feedback; these are not scalar rewards."""

import math


FEEDBACK_SPANS = {
    "format": "malformed_tool_call_spans",
    "repetition": "repetition_tool_call_spans",
}


def feedback_settings(args, kind):
    prefix = f"reward_{kind}"
    default = 0.05 if kind == "format" else 0.0
    values = tuple(float(getattr(args, prefix + suffix, fallback)) for suffix, fallback in (
        ("_penalty_per_call", default), ("_penalty_max", 0.1), ("_token_weight_max", 1.0),
    ))
    if not all(math.isfinite(value) and value >= 0 for value in values):
        raise ValueError(f"{kind.title()} penalty scale and ceiling must be finite and nonnegative.")
    return values


def feedback_enabled(args, kind):
    return all(feedback_settings(args, kind))


def feedback_budget(args, kind, count):
    per_call, ceiling, token_ceiling = feedback_settings(args, kind)
    return min(per_call * count, ceiling) if token_ceiling else 0.0


def call_feedback_weights(settings, spans, response_length, action_count):
    """Yield bounded token weights and cap flags for training and metrics."""
    per_call, ceiling, token_cap = settings
    if not spans or not all(settings) or not action_count:
        return
    call_weight = min(per_call, ceiling / len(spans))
    previous_end = 0
    for start, end in spans:
        if not (type(start) is int and type(end) is int and previous_end <= start < end <= response_length):
            raise ValueError(f"Invalid or overlapping call span: {(start, end)}.")
        weight = call_weight * action_count / (end - start)
        yield start, end, min(weight, token_cap), weight > token_cap
        previous_end = end

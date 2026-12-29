"""Decode finite JSON with unique object keys."""
import json
import math


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError(f"non-JSON number {value}")


def finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"number out of range {value}")
    return number


def parse_json(value):
    return json.loads(value, object_pairs_hook=unique_object,
                      parse_constant=reject_constant, parse_float=finite_float)

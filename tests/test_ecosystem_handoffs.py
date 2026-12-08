"""JSON-schema type conflicts remain part of Draft output validation."""


import pytest

from src.gen.evidence import wire_type_conflict


@pytest.mark.parametrize("value,schema,conflict", [
    (None, {"type": "string"}, True),
    (None, {"type": "string", "nullable": True}, False),
    (None, {"type": "null"}, False),
    ("null", {"type": "null"}, True),
    (True, {"type": "integer"}, True),
    (False, {"type": "number"}, True),
    (1, {"type": "integer"}, False),
    (1.0, {"type": "integer"}, False),
    (1.5, {"type": "integer"}, True),
    (1, {"type": "number"}, False),
    (1.5, {"type": "number"}, False),
    ("1", {"type": "number"}, True),
    (1, {"type": "boolean"}, True),
    (False, {"type": "boolean"}, False),
    ({}, {"type": "array"}, True),
    ([], {"type": "array"}, False),
    ([], {"type": "object"}, True),
    ({"nested": None}, {"type": "object"}, False),
    (None, {"type": ["string", "null"]}, False),
    (True, {"type": ["string", "number"]}, True),
    (None, {"anyOf": [{"type": "string"}, {"type": "null"}]}, False),
    (None, {"anyOf": [{"type": "string"}, {"type": "number"}]}, True),
    (1, {"anyOf": [{"type": "string"}, {"type": "integer"}]}, False),
    (None, {"type": "string", "anyOf": [{"type": "null"}]}, True),
    (None, {}, False),
    (None, {"$ref": "#/$defs/Unknown"}, False),
    (None, {"type": []}, False),
    (None, {"type": "unsupported"}, False),
    (None, {"anyOf": [{"type": "string"}, {}]}, False),
    (None, {"type": ["string", "unsupported"]}, False),
    ("FAIL", {"type": "string", "enum": ["PASS"]}, False),
    ("not a date", {"type": "string", "format": "date-time"}, False),
])
def test_wire_type_check_only_reports_provable_primitive_conflicts(value, schema, conflict):
    assert wire_type_conflict(value, schema) is conflict



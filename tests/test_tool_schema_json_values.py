"""Unconstrained Python object values are not JSON object-only values."""

import copy
import inspect
from typing import Annotated, Any, Dict, List, Literal, Optional, TypedDict, Union

from jsonschema import Draft202012Validator
from pydantic import BaseModel, Field
import pytest
from transformers.utils import get_json_schema

from src.tools import tool_schema
from src.tools.tool_schema import build_schema_from_fn


class TypedRecord(TypedDict):
    count: int
    label: str


class ModelRecord(BaseModel):
    count: int = Field(ge=1)
    label: str


def receive(value: dict[str, object]) -> dict:
    """Receive a JSON value mapping.

    Args:
        value: Values keyed by identifier.

    Returns:
        The accepted mapping.
    """
    raise AssertionError("Schema inference must not execute the tool")


def parameters(annotation):
    # A separate function per case also verifies that inference is repeatable.
    def accept(value):
        """Accept values.

        Args:
            value: Values to accept.
        """
        raise AssertionError("Schema inference must not execute the tool")

    accept.__annotations__ = {"value": annotation}
    return build_schema_from_fn(accept).function.parameters.model_dump(exclude_none=True)


@pytest.mark.parametrize("value_type", [object, Any])
def test_arbitrary_mapping_values_accept_all_json_shapes(value_type):
    schema = parameters(dict[str, value_type])
    assert schema["properties"]["value"]["type"] == "object"
    assert schema["properties"]["value"]["additionalProperties"] == {}
    validator = Draft202012Validator(schema)
    assert validator.is_valid({"value": {
        "name": "certificate", "amount": 23.5, "quantity": 2, "active": True,
        "expires": None, "references": ["E1"], "metadata": {"source": "public"},
    }})
    assert not validator.is_valid({"value": ["not a mapping"]})
    assert not validator.is_valid({})


def test_object_fix_does_not_depend_on_transformers_any_being_broken():
    original = get_json_schema(receive)["function"]["parameters"]["properties"]["value"]
    assert original["additionalProperties"] == {"type": "object"}
    assert parameters(dict[str, object]) == parameters(dict[str, Any])


@pytest.mark.parametrize("annotation, valid, invalid", [
    (Optional[List[Dict[str, object]]], [{"name": "Card", "expires": None}], ["not a mapping"]),
    (dict[str, list[dict[str, object | None]]], {"rows": [{"name": "Card"}]}, {"rows": [3]}),
    (Union[dict[str, object], list[int], None], {"amount": 23}, ["not an integer"]),
    (dict[str, Union[object, int]], {"name": "Card"}, [3]),
    (Annotated[Optional[list[dict[str, object]]], Field(description="Nested JSON")],
     [{"name": "Card"}], [3]),
    (tuple[dict[str, object], int], [{"name": "Card"}, 2], [{"name": "Card"}, "bad"]),
])
def test_nested_optional_list_dict_union_and_tuple(annotation, valid, invalid):
    schema = parameters(annotation)
    validator = Draft202012Validator(schema)
    assert validator.is_valid({"value": valid})
    assert not validator.is_valid({"value": invalid})
    if type(None) in getattr(annotation, "__args__", ()):
        assert validator.is_valid({"value": None})
    assert not validator.is_valid({})  # Optional does not mean optional argument.


@pytest.mark.parametrize("annotation", [list, Optional[list], dict[str, list], list[list]])
def test_bare_lists_are_arrays_including_nested_and_optional(annotation):
    schema = parameters(annotation)
    validator = Draft202012Validator(schema)
    if annotation == dict[str, list]:
        valid, invalid = {"rows": ["x", 2, None]}, {"rows": {"not": "array"}}
    elif annotation == list[list]:
        valid, invalid = [["x", 2, None]], [{"not": "array"}]
    else:
        valid, invalid = ["x", 2, None], {"not": "array"}
    assert validator.is_valid({"value": valid})
    assert not validator.is_valid({"value": invalid})


def test_constrained_mapping_values_and_union_branches_remain_typed():
    validator = Draft202012Validator(parameters(dict[str, int]))
    assert validator.is_valid({"value": {"quantity": 2}})
    for bad in ("2", 2.5, None, True, {}, []):
        assert not validator.is_valid({"value": {"quantity": bad}})
    schema = parameters(Union[dict[str, object], dict[str, int], Literal["skip"]])
    branches = schema["properties"]["value"]["anyOf"]
    assert branches == [
        {"type": "object", "additionalProperties": {}},
        {"type": "object", "additionalProperties": {"type": "integer"}},
        {"type": "string", "enum": ["skip"]},
    ]


@pytest.mark.parametrize("record_type", [TypedRecord, ModelRecord])
def test_real_object_shaped_classes_are_not_replaced_by_any(record_type):
    schema = parameters(list[dict[str, record_type]])
    value_schema = schema["properties"]["value"]["items"]["additionalProperties"]
    # Transformers currently advertises classes as objects, without field detail.
    # This repair must not turn those class contracts into unconstrained values.
    assert value_schema["type"] == "object"
    assert not Draft202012Validator(schema).is_valid({"value": [{"record": 3}]})


@pytest.mark.parametrize("record_type", [TypedRecord, ModelRecord])
def test_existing_structured_model_fields_and_constraints_are_preserved(monkeypatch, record_type):
    upstream = {
        "type": "function", "function": {
            "name": "accept", "description": "Accept a structured record.",
            "parameters": {
                "type": "object", "required": ["value"], "properties": {
                    "value": {"type": "object", "properties": {
                        "record": {"type": "object", "required": ["count", "label"],
                                   "properties": {"count": {"type": "integer", "minimum": 1},
                                                  "label": {"type": "string"}},
                                   "additionalProperties": False},
                        "extra": {"type": "object", "additionalProperties": {}},
                    }},
                },
            },
        },
    }

    def get_structured_schema(fn):
        hints = fn.__annotations__["value"]
        assert hints == Union[record_type, dict[str, Any]]
        return copy.deepcopy(upstream)

    monkeypatch.setattr(tool_schema, "get_json_schema", get_structured_schema)
    schema = parameters(Union[record_type, dict[str, object]])
    assert schema == upstream["function"]["parameters"]
    validator = Draft202012Validator(schema)
    assert validator.is_valid({"value": {"record": {"count": 1, "label": "Card"}}})
    for record in ({"count": 0, "label": "Card"}, {"count": "1", "label": "Card"},
                   {"count": 1}, {"count": 1, "label": 3}):
        assert not validator.is_valid({"value": {"record": record}})


def test_facade_preserves_signature_docs_defaults_and_original_annotations():
    def public(value: Optional[dict[str, object]] = None, **hidden: Optional[str]) -> dict:
        """Read values without changing the tool.

        Args:
            value: Optional JSON mapping.
            hidden: Private arguments not advertised by the public signature.

        Returns:
            The original value.
        """
        return {"value": value}

    signature = inspect.signature(public)
    public.__signature__ = signature.replace(parameters=[signature.parameters["value"]])
    annotations = public.__annotations__
    before = annotations.copy()
    schema = build_schema_from_fn(public, "env_public")
    assert list(schema.function.parameters.properties) == ["value"]
    assert schema.function.parameters.required == []
    assert schema.function.name == "env_public"
    assert schema.function.parameters.properties["value"].description == "Optional JSON mapping."
    assert "Returns:\nThe original value." in schema.function.description
    assert public.__annotations__ is annotations and annotations == before
    assert inspect.signature(public) == public.__signature__
    assert public() == {"value": None}
    assert build_schema_from_fn(public, "env_public") == schema


def test_runtime_style_payloads_do_not_relax_real_sibling_types():
    def save(certificates: Optional[list[dict[str, object]]] = None,
             min_hourly_rate: Optional[dict[str, object]] = None,
             max_commute_minutes: Optional[int] = None,
             work_history: Optional[list[dict[str, Optional[str]]]] = None) -> dict:
        """Save resume and preference data.

        Args:
            certificates: Certificate field mappings.
            min_hourly_rate: Rate with amount, currency and unit.
            max_commute_minutes: Maximum commute duration.
            work_history: String and null fields only.
        """
        return {}

    schema = build_schema_from_fn(save).function.parameters.model_dump(exclude_none=True)
    validator = Draft202012Validator(schema)
    wire = {"certificates": [{"name": "Food Handler Card", "issuer": "Health Department",
                              "date": "2026-07-17", "expires": None}],
            "min_hourly_rate": {"amount": 23, "currency": "USD", "unit": "HOUR"},
            "max_commute_minutes": 30, "work_history": [{"employer": "Cafe", "end_date": None}]}
    assert validator.is_valid(wire)
    assert not validator.is_valid({**wire, "max_commute_minutes": "30"})
    assert not validator.is_valid({**wire, "work_history": [{"employer": 3}]})

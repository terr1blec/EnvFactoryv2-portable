import inspect
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Literal, NotRequired, Optional, Required, TypedDict, Union

import jsonschema
import pytest
from pydantic import BaseModel

from src.tools.tool_schema import (
    LEGACY_SCHEMA_EXPORTER_VERSION, STRUCTURED_SCHEMA_EXPORTER_VERSION, SCHEMA_EXPORTER_VERSION,
    build_schema_from_fn, validate_schema_exporter_version,
)
from src.tools.tool_validation import (
    ToolValidationError, _is_allowed_param_type, release_module, validate_env_file,
)


class Row(TypedDict):
    id: str
    note: NotRequired[Optional[str]]


def _function(annotation):
    def call(payload):
        """Accept JSON records.

        Args:
            payload: The incoming records.
        """
    call.__annotations__ = {"payload": annotation}
    return call


def _parameter(annotation, *, version=SCHEMA_EXPORTER_VERSION):
    schema = build_schema_from_fn(_function(annotation), exporter_version=version)
    return schema.function.parameters.properties["payload"].model_dump(exclude_none=True)


def _source(annotation, definitions="", *, future=False):
    return ("from __future__ import annotations\n" if future else "") + f'''
from typing import Any, Annotated, TypedDict, Required, NotRequired, List, Dict, Optional, Union, Literal
from datetime import date
from pydantic import BaseModel
from src.utils.decorator import tool
{definitions}
class State(BaseModel):
    pass
class Tools:
    def __init__(self, config):
        self.config = State(**config)
    @tool
    def accept(self, payload: {annotation}):
        """Accept records.

        Args:
            payload: Incoming records.
        """
        return "ok"
TOOL_CLASS = Tools
DATABASE_SCHEMA = [State]
'''


def _load(tmp_path, source, **kwargs):
    path = tmp_path / "fixture.py"
    path.write_text(source)
    return validate_env_file("fixture", str(path), check_determinism=False, **kwargs)


@pytest.mark.parametrize("value", [True, False, None, "2", 2.0, 0, 4])
def test_exporter_version_is_exact_integer(value):
    with pytest.raises(ValueError, match="exporter version"):
        validate_schema_exporter_version(value)


def test_exporter_versions():
    assert validate_schema_exporter_version(1) == LEGACY_SCHEMA_EXPORTER_VERSION
    assert validate_schema_exporter_version(2) == STRUCTURED_SCHEMA_EXPORTER_VERSION
    assert validate_schema_exporter_version(3) == SCHEMA_EXPORTER_VERSION
    assert inspect.signature(build_schema_from_fn).parameters["exporter_version"].default == 3


@pytest.mark.parametrize("annotation", [Row, List[Row], Dict[str, Row], Optional[Row], Union[Row, str], List[Dict[str, Optional[Row]]]])
def test_nested_typed_dict(annotation):
    parameter = _parameter(annotation)
    jsonschema.Draft202012Validator.check_schema(parameter)
    row = {"id": "r1"}
    value = (row if annotation in (Row, Optional[Row], Union[Row, str]) else
             [row] if annotation == List[Row] else
             {"r": row} if annotation == Dict[str, Row] else [{"r": row}])
    jsonschema.validate(value, parameter)
    if annotation == Row:
        assert parameter["required"] == ["id"]
        assert parameter["properties"]["note"]["type"] == ["string", "null"]
        jsonschema.validate({"id": "r1", "note": None}, parameter)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({}, parameter)
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({"id": 12}, parameter)


@pytest.mark.parametrize("annotation,expected", [
    (List[Row], {"type": "array", "items": {"type": "object"}}),
    (Dict[str, Row], {"type": "object", "additionalProperties": {"type": "object"}}),
    # This loss of constraints is historical, and must NOT be corrected in v1.
    (Union[List[Row], str], {"type": ["array", "string"]}),
])
def test_legacy_typed_dict_shells_are_frozen(annotation, expected):
    assert _parameter(annotation, version=1) == {**expected, "description": "The incoming records."}


@pytest.mark.parametrize("kind", [List[BaseModel], List[date], Dict[str, List[date]], Optional[List[BaseModel]], List[Any]])
def test_non_json_leaves_rejected(kind):
    assert not _is_allowed_param_type(kind)
    with pytest.raises(ValueError, match="unsupported JSON parameter annotation"):
        _parameter(kind)


@pytest.mark.parametrize("key", [int, bool, Any, Union[str, int], Literal["x"]])
def test_unsupported_dict_keys(key):
    assert not _is_allowed_param_type(Dict[key, Row])
    with pytest.raises(ValueError, match=r"payload\.<key>: dict keys must be str"):
        _parameter(Dict[key, Row])


@pytest.mark.parametrize("kind,expected", [(list, "array"), (dict, "object"), (object, "object"), (List[object], "array")])
@pytest.mark.parametrize("version", [1, 2])
def test_historical_bare_shapes(kind, expected, version):
    assert _is_allowed_param_type(kind)
    assert _parameter(kind, version=version)["type"] == expected


@pytest.mark.parametrize("future", [False, True])
def test_required_notrequired_and_inherited_totality(tmp_path, future):
    definitions = '''
class Parent(TypedDict):
    inherited: int
    maybe: NotRequired[str]
class Child(Parent, total=False):
    forced: Required[str]
    optional: int
    nullable: Required[Optional[str]]
'''
    result = _load(tmp_path, _source("List[Child]", definitions, future=future))
    try:
        shape = result.tools["accept"].function.parameters.properties["payload"].model_dump(exclude_none=True)["items"]
        assert shape["required"] == ["inherited", "forced", "nullable"]
        jsonschema.validate([{"inherited": 1, "forced": "yes", "nullable": None}], {"type": "array", "items": shape})
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate({"inherited": 1, "nullable": None}, shape)
    finally:
        release_module(result.module)


@pytest.mark.parametrize("definitions", [
    "class Recursive(TypedDict):\n    children: List[Recursive]",
    "class Recursive(TypedDict):\n    other: Optional[Other]\nclass Other(TypedDict):\n    back: Dict[str, Recursive]",
])
def test_recursive_typed_dict_rejected_without_recursion_error(tmp_path, definitions):
    with pytest.raises(ToolValidationError, match="recursive TypedDict Recursive"):
        _load(tmp_path, _source("Recursive", definitions, future=True))


def test_repeated_record_references_are_not_cycles():
    class Pair(TypedDict):
        first: Row
        second: Row
    assert _parameter(Pair)["properties"]["first"] == _parameter(Pair)["properties"]["second"]


@pytest.mark.parametrize("annotation", ["List[BaseModel]", "List[date]", "Dict[int, str]", "List[Bad]"])
def test_invalid_descendants_fail_production_and_envgen_validation(tmp_path, annotation):
    definitions = "class Bad(TypedDict):\n    created: date"
    source = _source(annotation, definitions)
    with pytest.raises(ToolValidationError, match="unallowed"):
        _load(tmp_path, source)
    from src.gen.env_gen.validation import try_member_case
    path = tmp_path / "fixture.py"
    with pytest.raises(ValueError, match="could not load"):
        try_member_case("fixture", path, source.encode(), [{"tool": "fixture_accept", "arguments": {"payload": []}}],
                        [{"target": "result", "call": 0, "path": "", "equals": "ok"}])


def test_docs_choices_returns_and_defaults_are_retained():
    def call(payload: List[Row], mode: str = "fast") -> object:
        """Accept records.

        Args:
            payload: Incoming rows,
                with all required fields.
            mode: Processing mode (choices: [" fast ", "safe"])
        Returns:
            A documented result.
        """
    for version in (1, 2):
        schema = build_schema_from_fn(call, "renamed", exporter_version=version).model_dump(exclude_none=True)
        function = schema["function"]
        assert function["name"] == "renamed"
        assert function["description"] == "Accept records.\n\nReturns:\nA documented result."
        params = function["parameters"]
        assert params["required"] == ["payload"]
        assert "default" not in params["properties"]["mode"]
        assert params["properties"]["mode"]["enum"] == ["fast", "safe"]
        assert params["properties"]["mode"]["description"] == "Processing mode"
        assert params["properties"]["payload"]["description"] == "Incoming rows, with all required fields."


def test_legacy_doc_continuation_quirk_is_frozen():
    def call(payload: str):
        """Accept a deadline.

        Args:
            payload: Deadline inclusive through
                23:59:59 local.
        """
    old = build_schema_from_fn(call, exporter_version=1)
    assert old.function.parameters.properties["payload"].description == "Deadline inclusive through"
    new = build_schema_from_fn(call, exporter_version=2)
    assert new.function.parameters.properties["payload"].description == "Deadline inclusive through 23:59:59 local."


def test_v2_typed_argument_docs_and_indented_colons_are_sdk_independent():
    def call(payload: List[Row], mode: str = "fast") -> dict:
        """Accept records.

        Args:
            payload (list): Records with fields:
                id: A stable record identifier.
                note: Optional explanatory text.
            mode (str): Processing mode
                (choices: [" fast ", "safe"])
        Returns:
            A documented result.
                With preserved return indentation.
        """
    function = build_schema_from_fn(call, exporter_version=2).model_dump(exclude_none=True)["function"]
    assert function["parameters"]["properties"]["payload"]["description"] == (
        "Records with fields: id: A stable record identifier. note: Optional explanatory text.")
    assert function["parameters"]["properties"]["mode"]["description"] == "Processing mode"
    assert function["parameters"]["properties"]["mode"]["enum"] == ["fast", "safe"]
    assert function["description"] == (
        "Accept records.\n\nReturns:\nA documented result.\n        With preserved return indentation.")


@pytest.mark.parametrize("future", [False, True])
def test_annotated_required_and_typing_extensions(tmp_path, future):
    definitions = '''
from typing_extensions import TypedDict, Required, NotRequired
from pydantic import Field
class Mixed(TypedDict, total=False):
    id: Annotated[Required[str], "record id"]
    date: Required[Annotated[str, Field(json_schema_extra={"format": "date"})]]
    note: Annotated[NotRequired[str], "comment"]
'''
    result = _load(tmp_path, _source("Mixed", definitions, future=future))
    try:
        shape = result.tools["accept"].function.parameters.properties["payload"].model_dump(exclude_none=True)
        assert shape["required"] == ["id", "date"]
        assert shape["properties"]["date"]["format"] == "date"
    finally:
        release_module(result.module)


def test_unresolved_typed_dict_reference_is_not_silently_weakened(tmp_path):
    with pytest.raises(ToolValidationError, match="cannot resolve TypedDict"):
        _load(tmp_path, _source("Row", "class Row(TypedDict):\n    child: Missing", future=True))


def test_optional_parameter_is_not_an_optional_key():
    def call(payload: Optional[Row], extra: Optional[Row] = None):
        """Accept nullable records.

        Args:
            payload: A required nullable record.
            extra: An optional nullable record.
        """
    schema = build_schema_from_fn(call).function.parameters.model_dump(exclude_none=True)
    assert schema["required"] == ["payload"]
    jsonschema.validate({"payload": None}, schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({}, schema)


def test_typeddict_env_record_shapes_and_legacy_shells(tmp_path):
    path = tmp_path / "WillowBendFarm.py"
    path.write_text(
        "from typing import TypedDict\n"
        "from pydantic import BaseModel, Field\n"
        "from src.utils.decorator import tool\n\n"
        "class HouseCount(TypedDict):\n"
        "    house_id: str\n"
        "    bird_count: int\n\n"
        "class HouseSplit(TypedDict):\n"
        "    house_id: str\n"
        "    tons: float\n\n"
        "class FarmState(BaseModel):\n"
        "    current_time: str = Field(default='2026-07-01T00:00:00Z', description='Clock')\n\n"
        "DATABASE_SCHEMA = [FarmState]\n\n"
        "class WillowBendFarm:\n"
        "    def __init__(self, config: dict):\n"
        "        self.config = FarmState(**config)\n\n"
        "    @tool\n"
        "    def record_chick_placement(self, house_counts: list[HouseCount]) -> dict:\n"
        "        '''Record chick placements.\n\n"
        "        Args:\n"
        "            house_counts: Per-house bird counts.\n"
        "        '''\n"
        "        return {'recorded': len(house_counts)}\n\n"
        "    @tool\n"
        "    def record_feed_receipt(self, house_splits: list[HouseSplit]) -> dict:\n"
        "        '''Record feed receipts.\n\n"
        "        Args:\n"
        "            house_splits: Per-house feed tonnage.\n"
        "        '''\n"
        "        return {'recorded': len(house_splits)}\n\n"
        "TOOL_CLASS = WillowBendFarm\n",
        encoding="utf-8",
    )
    for version in (1, 2):
        result = validate_env_file("WillowBendFarm", str(path), check_determinism=False, exporter_version=version)
        try:
            for tool, parameter, field, kind, value in [
                ("record_chick_placement", "house_counts", "bird_count", "integer", 20),
                ("record_feed_receipt", "house_splits", "tons", "number", 2.5),
            ]:
                shape = result.tools[tool].function.parameters.properties[parameter].model_dump(exclude_none=True)
                if version == 1:
                    assert shape["items"] == {"type": "object"}
                    continue
                assert shape["items"]["properties"] == {"house_id": {"type": "string"}, field: {"type": kind}}
                assert shape["items"]["required"] == ["house_id", field]
                jsonschema.validate([{"house_id": "HOUSE-1", field: value}], shape)
                for bad in [{"house_id": "HOUSE-1"}, {"house_id": "HOUSE-1", field: "wrong"}]:
                    with pytest.raises(jsonschema.ValidationError):
                        jsonschema.validate([bad], shape)
        finally:
            release_module(result.module)

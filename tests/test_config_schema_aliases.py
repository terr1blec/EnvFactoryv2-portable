"""The state schema an author reads names each Literal alias's values, not only the alias."""
from src.tools.tool_manager import ToolManager
from src.tools.tool_validation import load_module_from_path

SOURCE = '''from typing import Literal, Optional
from pydantic import BaseModel

Unit = Literal["mg/L", "NTU"]
Code = Literal["TC", "EC"]
Pair = tuple[Code, Unit]
Unused = Literal["never"]


class Sample(BaseModel):
    code: Code
    reading: Optional[Pair] = None


class Desk(BaseModel):
    samples: dict[str, Sample] = {}
'''


def test_literal_aliases_the_models_name_are_rendered_before_the_models(tmp_path):
    path = tmp_path / "AliasDesk.py"
    path.write_text(SOURCE)
    module = load_module_from_path("AliasDesk", str(path))
    manager = ToolManager.__new__(ToolManager)
    manager._servers = {"AliasDesk": {"module": module, "source_code": SOURCE.encode(),
                                      "database_schema": [module.Sample, module.Desk]}}
    schema = manager.get_config_schema("AliasDesk")
    assert 'Code = Literal["TC", "EC"]' in schema and "Pair = tuple[Code, Unit]" in schema
    # Only aliases the models reach, directly or through another alias
    assert 'Unit = Literal["mg/L", "NTU"]' in schema and "Unused" not in schema
    assert schema.index("Unit = Literal") < schema.index("class Sample")


def test_root_schema_renders_omitted_nested_models_and_their_aliases(tmp_path):
    path = tmp_path / "RootOnlyDesk.py"
    path.write_text(SOURCE)
    module = load_module_from_path("RootOnlyDesk", str(path))
    manager = ToolManager.__new__(ToolManager)
    manager._servers = {"RootOnlyDesk": {"module": module, "source_code": SOURCE.encode(),
                                        "database_schema": [module.Desk]}}
    schema = manager.get_config_schema("RootOnlyDesk")
    assert schema.count("class Sample") == 1
    assert schema.index("class Sample") < schema.index("class Desk")
    assert 'Code = Literal["TC", "EC"]' in schema
    assert 'Unit = Literal["mg/L", "NTU"]' in schema


def test_generic_origin_is_rendered_and_specialized_nested_records_are_followed(tmp_path):
    source = '''from typing import Generic, TypeVar
from pydantic import BaseModel

T = TypeVar("T")

class Record(BaseModel):
    name: str

class Box(BaseModel, Generic[T]):
    item: T

class Root(BaseModel):
    number: Box[int]
    record: Box[Record]
'''
    path = tmp_path / "GenericDesk.py"
    path.write_text(source)
    module = load_module_from_path("GenericDesk", str(path))
    manager = ToolManager.__new__(ToolManager)
    manager._servers = {"GenericDesk": {"module": module, "source_code": source.encode(),
                                       "database_schema": [module.Root]}}
    schema = manager.get_config_schema("GenericDesk")
    assert 'T = TypeVar("T")' in schema
    assert schema.count("class Box(") == 1
    assert schema.count("class Record(") == 1
    assert "number: Box[int]" in schema and "record: Box[Record]" in schema


def test_annotated_reference_dependencies_survive_a_long_validation_hook():
    source = (
        "SUFFIX: str = 'required suffix'\n"
        "TABLE: dict[int, str] = {1: SUFFIX, 999: 'last required row'}\n"
        "UNUSED: str = 'unused constant'\n"
        "def validate_state(state):\n"
        "    # " + "long validation detail " * 100 + "\n"
        "    assert state['status'] == TABLE[999]\n"
    )
    manager = ToolManager(None, builtin_config_path=None)
    manager._servers["Desk"] = {"source_code": source.encode()}
    manager.default_world = lambda name: {}
    context = manager.seed_context(["Desk"], max_chars=100)
    assert "last required row" in context and "required suffix" in context
    assert "unused constant" not in context
    assert context.index("SUFFIX:") < context.index("TABLE:")
    assert "(truncated)" in context


def test_reference_value_dependencies_include_lowercase_and_builder_functions():
    source = (
        "suffix = 'exact expected value'\n"
        "def build():\n    return {1: suffix}\n"
        "TABLE: dict = build()\n"
        "def validate_state(state):\n"
        "    # " + "long validation detail " * 100 + "\n"
        "    assert state['status'] == TABLE[1]\n"
    )
    manager = ToolManager(None, builtin_config_path=None)
    manager._servers["Desk"] = {"source_code": source.encode()}
    context = manager._hook_source("Desk", max_chars=80)
    assert "suffix = 'exact expected value'" in context
    assert "def build():\n    return {1: suffix}" in context
    assert "TABLE: dict = build()" in context


def test_reference_builder_definition_time_dependencies_survive_clipping():
    source = (
        "suffix = 'exact default value'\n"
        "def decorate(fn):\n    return fn\n"
        "@decorate\n"
        "def build(value=suffix):\n    return {1: value}\n"
        "TABLE = build()\n"
        "def validate_state(state):\n    assert state['status'] == TABLE[1]\n"
    )
    manager = ToolManager(None, builtin_config_path=None)
    manager._servers["Desk"] = {"source_code": source.encode()}
    context = manager._hook_source("Desk", max_chars=40)
    assert "suffix = 'exact default value'" in context
    assert "def decorate(fn):\n    return fn" in context
    assert "@decorate\ndef build(value=suffix):" in context


def test_hook_reference_lookup_ignores_shadowed_locals_and_deduplicates_assignments():
    source = (
        "PAYLOAD = 'unrelated large payload'\n"
        "A = B = {'value': 'exact'}\n"
        "def validate_state(state):\n"
        "    PAYLOAD = state['value']\n"
        "    assert PAYLOAD == A['value'] == B['value']\n"
    )
    manager = ToolManager(None, builtin_config_path=None)
    manager._servers["Desk"] = {"source_code": source.encode()}
    context = manager._hook_source("Desk", max_chars=1000)
    assert "unrelated large payload" not in context
    assert context.count("A = B =") == 1


def test_get_config_schema_handles_pydantic_create_model_and_fallback(tmp_path):
    source = '''from typing import List
from pydantic import BaseModel, Field, create_model

DueDateChange = create_model(
    "DueDateChange",
    **{
        "from": (str, Field(..., alias="from", description="Previous due date")),
        "to": (str, Field(..., description="Updated due date")),
    },
)

class Session(BaseModel):
    history: List[DueDateChange] = Field(default_factory=list)
'''
    path = tmp_path / "DynamicDesk.py"
    path.write_text(source)
    module = load_module_from_path("DynamicDesk", str(path))
    manager = ToolManager.__new__(ToolManager)
    manager._servers = {"DynamicDesk": {"module": module, "source_code": source.encode(),
                                        "database_schema": [module.Session]}}
    schema = manager.get_config_schema("DynamicDesk")
    assert "DueDateChange = create_model(" in schema
    assert '"from"' in schema
    assert "class Session(BaseModel):" in schema

    # Synthetic class fallback when source_code is absent
    manager._servers["DynamicDesk"]["source_code"] = b""
    fallback = manager.get_config_schema("DynamicDesk")
    assert "class DueDateChange(BaseModel):" in fallback
    assert "from: str" in fallback


def test_dynamic_model_source_fallback_preserves_defaults_and_constraints():
    from pydantic import Field, create_model

    dynamic = create_model(
        "DynamicFallback",
        count=(int, Field(default=5, ge=1)),
        labels=(list[str], Field(default_factory=list)),
        note=(str, Field(default="x", description="d")),
        required_name=(str, ...),
    )
    manager = ToolManager.__new__(ToolManager)
    manager._servers = {"DynamicFallback": {"source_code": b""}}
    rendered = manager._model_source("DynamicFallback", dynamic)
    assert "class DynamicFallback(BaseModel):" in rendered
    assert "count: int = Field(default=5, ge=1)" in rendered
    assert "default_factory=list" in rendered
    assert "default='x'" in rendered and "description='d'" in rendered
    assert rendered.endswith("required_name: str")

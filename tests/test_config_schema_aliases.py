"""The state schema an author reads names each Literal alias's values, not only the alias."""
from src.tools.tool_manager import ToolManager
from src.tools.tool_validation import load_module_from_path

SOURCE = '''from typing import Literal, Optional
from pydantic import BaseModel

Unit = Literal["mg/L", "NTU"]
Code = Literal["TC", "EC"]
Pair = tuple[Code, Unit]
Unused = Literal["never"]
LIMITS = ["low", "high"]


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
    assert "LIMITS = ['low', 'high']" in schema

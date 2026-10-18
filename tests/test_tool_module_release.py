"""A shut-down ToolManager leaves no env module behind in sys.modules."""
import gc
import sys

import pytest

from src.tools.tool_manager import ToolManager
from src.tools.tool_validation import ToolValidationError, load_module_from_path, release_module, validate_env_file


def test_released_and_failed_env_modules_leave_sys_modules(tmp_path):
    source = tmp_path / "Example.py"
    source.write_text("VALUE = 1\n")
    module = load_module_from_path("Example", str(source))
    assert sys.modules[module.__name__] is module
    manager = ToolManager.__new__(ToolManager)
    manager._clients, manager._servers = {}, {"Example": {"module": module}}
    manager.shutdown()
    assert module.__name__ not in sys.modules
    release_module(None)

    # A manager nobody shuts down releases its modules when it is collected
    module = load_module_from_path("Example", str(source))
    manager = ToolManager.__new__(ToolManager)
    manager._clients, manager._servers = {}, {"Example": {"module": module}}
    del manager
    gc.collect()
    assert module.__name__ not in sys.modules

    broken = tmp_path / "Broken.py"
    broken.write_text("raise RuntimeError('broken env')\n")
    before = set(sys.modules)
    with pytest.raises(ToolValidationError):
        validate_env_file("Broken", str(broken))
    # A module that imports but fails validation is released too
    with pytest.raises(ToolValidationError):
        validate_env_file("Example", str(source))
    assert set(sys.modules) == before

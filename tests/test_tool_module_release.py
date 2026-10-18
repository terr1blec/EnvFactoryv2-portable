"""A shut-down ToolManager leaves no env module behind in sys.modules."""
import sys

from src.tools.tool_manager import ToolManager, _release_module
from src.tools.tool_validation import load_module_from_path


def test_released_and_failed_env_modules_leave_sys_modules(tmp_path):
    source = tmp_path / "Example.py"
    source.write_text("VALUE = 1\n")
    module = load_module_from_path("Example", str(source))
    assert sys.modules[module.__name__] is module
    manager = ToolManager.__new__(ToolManager)
    manager._clients, manager._servers = {}, {"Example": {"module": module}}
    manager.shutdown()
    assert module.__name__ not in sys.modules
    _release_module(None)

    broken = tmp_path / "Broken.py"
    broken.write_text("raise RuntimeError('broken env')\n")
    before = set(sys.modules)
    try:
        load_module_from_path("Broken", str(broken))
    except RuntimeError:
        pass
    assert set(sys.modules) == before

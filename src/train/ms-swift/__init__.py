"""MS-Swift adapters; runtime imports remain deferred until installation."""
from . import tool_call_loss, tool_serialization


def install():
    """Install canonical rendering before preserving per-call supervision."""
    tool_serialization.install()
    tool_call_loss.install()

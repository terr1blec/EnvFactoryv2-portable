"""Framework-specific training integrations, without importing training runtimes."""
from importlib import import_module

# Keep the requested on-disk name; use `from src.train import ms_swift` in Python.
ms_swift = import_module(".ms-swift", __name__)

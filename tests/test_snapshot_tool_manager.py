"""Frozen training tools keep their qualified source and isolate rollout state."""
import gc
import hashlib
import json
import os
import py_compile
import sys
from pathlib import Path

import pytest

from src.tools import tool_manager as managers
from src.tools import tool_validation
from src.tools.tool_manager import ToolManager
from src.tools.tool_validation import ToolValidationError, load_module_from_path, validate_env_file


SOURCE = b'''from pydantic import BaseModel
from src.utils.decorator import tool

class State(BaseModel):
    count: int = 0

class Desk:
    def __init__(self, config: dict):
        self.config = State(**config)

    @tool
    def increment(self, amount: int = 1) -> dict:
        """Increment the counter.

        Args:
            amount: Amount to add.
        """
        self.config.count += amount * 1
        return {"count": self.config.count}

DATABASE_SCHEMA = [State]
TOOL_CLASS = Desk
'''


@pytest.fixture(autouse=True)
def clear_snapshot_cache():
    for manager in managers._SNAPSHOT_MANAGERS.values():
        manager.shutdown()
    managers._SNAPSHOT_MANAGERS.clear()
    yield
    for manager in managers._SNAPSHOT_MANAGERS.values():
        manager.shutdown()
    managers._SNAPSHOT_MANAGERS.clear()


def binding(path: Path, source: bytes = SOURCE) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(source)
    return {"path": str(path), "sha256": hashlib.sha256(source).hexdigest()}


def increment(manager, session: str, initial=None):
    client = f"Desk-{session}"
    manager.get_or_create_client(client, initial or {})
    return json.loads(manager.call_tool(client, "desk_increment", {}))["count"]


def test_default_tools_exclude_builtins_but_generation_can_request_them(tmp_path):
    manager = ToolManager(check_determinism=False)
    try:
        entry = binding(tmp_path / "Desk.py")
        assert manager.register_server("Desk", entry["path"])
        assert set(manager.builtin_servers) == {"Author", "Clock"}
        assert manager.servers == ["Desk"]
        assert set(manager.tools) == {"desk_increment"}
        assert [s["function"]["name"] for s in manager.tool_schemas] == ["desk_increment"]
        assert manager.filter_tools() == manager.filter_tools(["Desk"])
        assert manager.filter_tools([], return_dict=False) == []
        assert {s["function"]["name"] for s in manager.filter_tools(["Author"])} == {
            "author_inspect_state", "author_apply_changes",
        }
        assert [s.function.name for s in manager.filter_tools(["Clock"], return_dict=False)] == ["clock_set_time"]
    finally:
        manager.shutdown()


def test_list_results_are_json_and_can_prove_handoff_readback(tmp_path):
    from src.gen.evidence import scan_handoff_receipts

    wire = {"id": "C1", "revision": 1, "supersedes": None, "enabled": True}
    source = SOURCE.replace(b'return {"count": self.config.count}', b'return ' + repr([wire]).encode())
    manager = ToolManager(check_determinism=False, builtin_config_path="")
    try:
        entry = binding(tmp_path / "Desk.py", source)
        assert manager.register_server("Desk", entry["path"])
        manager.get_or_create_client("Desk-list", {})
        result = manager.call_tool("Desk-list", "desk_increment", {})
        assert json.loads(result) == [wire]
        ledger = [
            {"tool_name": "desk_receive", "arguments": json.dumps(wire), "result": '{"ok":true}',
             "outcome": "success", "before_state_hash": "before", "after_state_hash": "held"},
            {"tool_name": "desk_receive", "arguments": json.dumps(wire), "result": '{"error":"duplicate"}',
             "outcome": "rejected", "before_state_hash": "held", "after_state_hash": "held"},
            {"tool_name": "desk_read", "arguments": "{}", "result": result,
             "outcome": "success", "before_state_hash": "held", "after_state_hash": "held"},
        ]
        witnesses, violations = scan_handoff_receipts(ledger, "desk_receive", set(wire), {})
        assert len(witnesses) == 1 and not violations
    finally:
        manager.shutdown()


@pytest.mark.parametrize("name", ["Author", "Clock", "author", "clock"])
def test_training_rejects_builtin_bindings_before_reading_or_importing(tmp_path, monkeypatch, name):
    def unexpected_read(*args, **kwargs):
        pytest.fail("Training must reject builtin bindings before reading source files")

    monkeypatch.setattr(managers, "_snapshot_sources", unexpected_read)
    with pytest.raises(ValueError, match=f"Builtin environment {name}"):
        managers.get_snapshot_tool_manager({"Desk": {}, name: {}})
    assert not managers._SNAPSHOT_MANAGERS


def test_rows_load_their_own_versions_and_keep_clients_separate(tmp_path, monkeypatch):
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path))
    old = binding(tmp_path / "tasks/old/envs/Desk.py")
    new = binding(tmp_path / "tasks/new/envs/Desk.py", SOURCE.replace(b"amount * 1", b"amount * 9"))
    old["path"] = "tasks/old/envs/Desk.py"
    new["path"] = "tasks/new/envs/Desk.py"
    first = managers.get_snapshot_tool_manager({"Desk": old})
    second = managers.get_snapshot_tool_manager({"Desk": new})
    assert first is managers.get_snapshot_tool_manager({"Desk": old})
    assert first is not second
    assert first.servers == second.servers == ["Desk"]
    assert first.builtin_servers == second.builtin_servers == []
    assert first._servers["Desk"]["module"].__name__ != second._servers["Desk"]["module"].__name__
    opening = {"count": 7}
    assert increment(first, "a", opening) == 8
    assert increment(first, "b") == 1
    assert increment(second, "a") == 9
    assert opening == {"count": 7}
    assert first.close_client("Desk-a") == {"count": 8}
    assert increment(first, "b") == 2
    assert second.get_config("Desk-a") == {"count": 9}


def test_changed_snapshot_is_rejected_even_when_manager_is_cached(tmp_path):
    env = binding(tmp_path / "Desk.py")
    managers.get_snapshot_tool_manager({"Desk": env})
    (tmp_path / "Desk.py").write_bytes(SOURCE.replace(b"amount * 1", b"amount * 9"))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        managers.get_snapshot_tool_manager({"Desk": env})


def test_all_files_are_verified_before_importing_any(tmp_path):
    marker = tmp_path / "imported"
    first = binding(tmp_path / "Desk.py", f"from pathlib import Path\nPath({str(marker)!r}).touch()\n".encode() + SOURCE)
    second = binding(tmp_path / "Other.py")
    second["sha256"] = "0" * 64
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        managers.get_snapshot_tool_manager({"Desk": first, "Other": second})
    assert not marker.exists()
    assert not managers._SNAPSHOT_MANAGERS
    second["path"] = str(tmp_path / "missing.py")
    with pytest.raises(FileNotFoundError):
        managers.get_snapshot_tool_manager({"Desk": first, "Other": second})
    assert not marker.exists()


def test_bundle_verifies_all_sources_before_registration(tmp_path):
    marker = tmp_path / "imported"
    first = binding(tmp_path / "envs/Desk.py", f"from pathlib import Path\nPath({str(marker)!r}).touch()\n".encode() + SOURCE)
    second = binding(tmp_path / "envs/Other.py")
    registry = tmp_path / "lifecycle.json"
    registry.write_text(json.dumps({"environment_bindings": {
        "Desk": {**first, "path": "envs/Desk.py", "source_path": "Desk.py"},
        "Other": {**second, "path": "envs/Other.py", "source_path": "Other.py", "sha256": "0" * 64},
    }}))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        managers.ToolManager(str(registry), builtin_config_path="")
    assert not marker.exists()


def test_bundle_import_uses_verified_bytes_even_if_disk_changes(tmp_path, monkeypatch):
    path = tmp_path / "envs/Desk.py"
    entry = binding(path)
    registry = tmp_path / "lifecycle.json"
    registry.write_text(json.dumps({"environment_bindings": {
        "Desk": {**entry, "path": "envs/Desk.py", "source_path": "Desk.py"},
    }}))
    register = managers.ToolManager.register_server

    def change_before_register(self, name=None, path=None, **kwargs):
        Path(kwargs["server_path"]).write_bytes(SOURCE.replace(b"amount * 1", b"amount * 9"))
        return register(self, **kwargs)

    monkeypatch.setattr(managers.ToolManager, "register_server", change_before_register)
    manager = managers.ToolManager(str(registry), builtin_config_path="")
    try:
        assert increment(manager, "verified") == 1
        assert manager._servers["Desk"]["source_code"] == SOURCE
    finally:
        manager.shutdown()


def test_hashless_staging_bundle_is_readable_but_not_a_verified_resume(tmp_path):
    path = tmp_path / "envs/Desk.py"
    binding(path)
    registry = tmp_path / "staging.json"
    registry.write_text(json.dumps({"environment_bindings": {
        "Desk": {"path": "envs/Desk.py", "source_path": "Desk.py"},
    }}))
    manager = managers.ToolManager(str(registry), builtin_config_path="")
    try:
        assert increment(manager, "staging") == 1
    finally:
        manager.shutdown()
    with pytest.raises(ValueError, match="SHA-256 hash"):
        managers.ToolManager(str(registry), builtin_config_path="", require_snapshot_hashes=True)


@pytest.mark.parametrize("envs", [{}, [], {"Desk": {}}, {"bad_name": {}}, {"Desk": {"path": "x", "sha256": "bad"}}])
def test_incomplete_bindings_are_rejected(envs):
    with pytest.raises(ValueError):
        managers.get_snapshot_tool_manager(envs)


def test_invalid_environment_fails_the_entire_load_and_releases_modules(tmp_path):
    import sys
    first = binding(tmp_path / "Desk.py")
    second = binding(tmp_path / "Invalid.py", b"NOT_AN_ENVIRONMENT = True\n")
    before = {name for name in sys.modules if name.startswith("agent_tools.")}
    with pytest.raises(ValueError, match="Cannot load frozen environment Invalid"):
        managers.get_snapshot_tool_manager({"Desk": first, "Invalid": second})
    assert {name for name in sys.modules if name.startswith("agent_tools.")} == before
    assert not managers._SNAPSHOT_MANAGERS


def test_environment_without_public_tools_is_rejected(tmp_path):
    source = SOURCE.replace(b"    @tool\n", b"")
    with pytest.raises(ValueError, match="Cannot load frozen environment Desk"):
        managers.get_snapshot_tool_manager({"Desk": binding(tmp_path / "Desk.py", source)})


def test_loader_ignores_stale_timestamp_bytecode(tmp_path):
    path = tmp_path / "Desk.py"
    env = binding(path)
    stamp = path.stat().st_mtime
    py_compile.compile(str(path), doraise=True)
    changed = SOURCE.replace(b"amount * 1", b"amount * 9")
    path.write_bytes(changed)
    os.utime(path, (stamp, stamp))
    env["sha256"] = hashlib.sha256(changed).hexdigest()
    manager = managers.get_snapshot_tool_manager({"Desk": env})
    assert increment(manager, "fresh") == 9
    assert manager._servers["Desk"]["source_code"] == changed


def test_registration_keeps_the_bytes_it_executed_when_disk_changes(tmp_path, monkeypatch):
    path = tmp_path / "Desk.py"
    binding(path)
    load = tool_validation.load_module_from_path

    def change_after_import(*args, **kwargs):
        module = load(*args, **kwargs)
        path.write_bytes(SOURCE.replace(b"amount * 1", b"amount * 9"))
        return module

    monkeypatch.setattr(tool_validation, "load_module_from_path", change_after_import)
    manager = managers.ToolManager(builtin_config_path="")
    try:
        assert manager.register_server("Desk", str(path))
        assert increment(manager, "captured") == 1
        assert manager._servers["Desk"]["source_code"] == SOURCE
        assert path.read_bytes() != SOURCE
    finally:
        manager.shutdown()


def test_eviction_keeps_a_live_rollouts_manager_usable(tmp_path, monkeypatch):
    monkeypatch.setattr(managers, "_SNAPSHOT_CACHE_SIZE", 1)
    first = managers.get_snapshot_tool_manager({"Desk": binding(tmp_path / "first.py")})
    assert increment(first, "live") == 1
    second = managers.get_snapshot_tool_manager({"Desk": binding(tmp_path / "second.py")})
    try:
        assert len(managers._SNAPSHOT_MANAGERS) == 1
        assert first is not second
        assert increment(first, "live") == 2
    finally:
        first.shutdown()


def test_close_releases_session_even_when_final_state_cannot_serialize(tmp_path, monkeypatch):
    manager = managers.get_snapshot_tool_manager({'Desk': binding(tmp_path / 'Desk.py')})
    increment(manager, 'broken')

    def broken_state(_client_id):
        raise ValueError('state cannot serialize')

    monkeypatch.setattr(manager, 'get_config', broken_state)
    with pytest.raises(ValueError, match='state cannot serialize'):
        manager.close_client('Desk-broken')
    assert manager._clients == {}


def test_shutdown_discards_unserializable_worlds_and_releases_modules(tmp_path, monkeypatch):
    import sys

    manager = managers.get_snapshot_tool_manager({'Desk': binding(tmp_path / 'Desk.py')})
    increment(manager, 'broken')
    module_name = manager._servers['Desk']['module'].__name__
    monkeypatch.setattr(manager, 'get_config', lambda _: pytest.fail('shutdown serialized a discarded world'))
    manager.shutdown()
    assert manager._clients == {}
    assert module_name not in sys.modules


def test_stray_tool_names_return_error_strings_not_exceptions(tmp_path):
    manager = managers.get_snapshot_tool_manager({'Desk': binding(tmp_path / 'Desk.py')})
    client = "Desk-guard"
    manager.get_or_create_client(client, manager.default_world("Desk"))
    try:
        # A judge or solver that emits prose like "tool name ..." must get an error result, never a KeyError
        assert manager.call_tool(client, "desk_tool name", {}).startswith("Error calling")
        assert manager.call_tool(client, "tool name", {}).startswith("Error calling")
    finally:
        manager.close_client(client)


def test_released_and_failed_env_modules_leave_sys_modules(tmp_path):
    source = tmp_path / "Example.py"
    source.write_text("VALUE = 1\n")
    module = load_module_from_path("Example", str(source))
    assert sys.modules[module.__name__] is module
    manager = ToolManager.__new__(ToolManager)
    manager._clients, manager._servers = {}, {"Example": {"module": module}}
    manager.shutdown()
    assert module.__name__ not in sys.modules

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


def test_constructor_owned_config_cannot_change_frozen_opening_or_other_clients(tmp_path):
    source = SOURCE.replace(
        b"        self.config = State(**config)",
        b"        config['count'] = config.get('count', 0) + 10\n"
        b"        self.raw = config\n"
        b"        self.config = State(**config)",
    ).replace(
        b"        self.config.count += amount * 1",
        b"        self.raw['count'] += amount\n"
        b"        self.config.count = self.raw['count']",
    )
    entry = binding(tmp_path / "Desk.py", source)
    manager = ToolManager(check_determinism=False, builtin_config_path="")
    try:
        assert manager.register_server("Desk", entry["path"])
        opening = {"count": 7}
        assert increment(manager, "first", opening) == 18
        assert opening == {"count": 7}
        assert increment(manager, "second", opening) == 18
        assert increment(manager, "first") == 19
        assert manager.get_config("Desk-second") == {"count": 18}
        assert opening == {"count": 7}
    finally:
        manager.shutdown()

"""Ordinary selected registry pins are checked before import, without new locks or recovery."""
import hashlib
import json
from pathlib import Path

import pytest

from src.tools.tool_manager import ToolManager
from tests.test_named_import_scope_merge import library, _write_json, _fail_import, MEMBERS


@pytest.mark.parametrize("digest", ["0" * 64, "", None, 123, "invalid", "f" * 65])
def test_declared_selected_source_pin_rejects_before_validation_or_import(library, digest):
    library.registry["SourceNode"]["code_sha256"] = digest
    _write_json(library.env, library.registry)
    manager = ToolManager(str(library.env), builtin_config_path="", server_names={"SourceNode"})
    try:
        assert manager.servers == []
        assert library.events == [] and library.calls == []
    finally:
        manager.shutdown()


@pytest.mark.parametrize("uppercase", [False, True])
def test_matching_selected_pin_loads_real_registered_source_and_tool(library, uppercase):
    if uppercase:
        library.registry["SourceNode"]["code_sha256"] = library.registry["SourceNode"]["code_sha256"].upper()
        _write_json(library.env, library.registry)
    manager = ToolManager(str(library.env), builtin_config_path="", server_names={"SourceNode"})
    try:
        assert manager.servers == ["SourceNode"]
        assert library.events == library.calls == ["SourceNode"]
        loaded = manager._servers["SourceNode"]
        assert loaded["source_code"] == library.sources["SourceNode"]
        assert hashlib.sha256(loaded["source_code"]).hexdigest() == library.registry["SourceNode"]["code_sha256"].lower()
        manager.get_or_create_client("SourceNode-live", {})
        assert manager.call_tool("SourceNode-live", "sourcenode_read", {}) == "ready"
    finally:
        manager.shutdown()


@pytest.mark.parametrize("require_snapshot_hashes", [False, True])
def test_unhashed_ordinary_legacy_registry_retains_existing_loading(library, require_snapshot_hashes):
    library.registry["SourceNode"].pop("code_sha256")
    _write_json(library.env, library.registry)
    manager = ToolManager(str(library.env), builtin_config_path="", server_names={"SourceNode"},
                          require_snapshot_hashes=require_snapshot_hashes)
    try:
        assert manager.servers == ["SourceNode"]
        assert library.events == library.calls == ["SourceNode"]
    finally:
        manager.shutdown()


def test_one_bad_pin_does_not_block_other_selected_normal_members(library):
    library.registry["SourceNode"]["code_sha256"] = "0" * 64
    _write_json(library.env, library.registry)
    manager = ToolManager(str(library.env), builtin_config_path="")
    try:
        assert manager.servers == MEMBERS[1:]
        assert library.events == library.calls == MEMBERS[1:]
    finally:
        manager.shutdown()


def test_empty_scope_does_not_read_bad_normal_bindings(library):
    library.registry["SourceNode"] = {"path": str(library.root / "absent.py"), "code_sha256": "bad"}
    _write_json(library.env, library.registry)
    manager = ToolManager(str(library.env), builtin_config_path="", server_names=[])
    try:
        assert manager.servers == [] and library.events == library.calls == []
    finally:
        manager.shutdown()


def test_valid_declared_pin_with_missing_source_skips_before_validation(library):
    library.registry["SourceNode"]["path"] = str(library.root / "absent.py")
    _write_json(library.env, library.registry)
    manager = ToolManager(str(library.env), builtin_config_path="", server_names={"SourceNode"})
    try:
        assert manager.servers == [] and library.events == library.calls == []
    finally:
        manager.shutdown()


@pytest.mark.parametrize("relative", [False, True])
def test_pin_check_and_registration_share_exact_captured_bytes(library, monkeypatch, relative):
    source_path = Path(library.registry["SourceNode"]["path"])
    if relative:
        monkeypatch.setenv("TOOLAGENT_ROOT", str(library.root))
        library.registry["SourceNode"]["path"] = source_path.name
        _write_json(library.env, library.registry)
    original = ToolManager.register_server
    supplied = []

    def replace_disk_before_registration(self, server_name, server_path, *, source_code=None):
        supplied.append(source_code)
        source_path.write_bytes(library.sources["SourceNode"].replace(b'"ready"', b'"replaced"'))
        return original(self, server_name, server_path, source_code=source_code)

    monkeypatch.setattr(ToolManager, "register_server", replace_disk_before_registration)
    manager = ToolManager(str(library.env), builtin_config_path="", server_names={"SourceNode"})
    try:
        assert supplied == [library.sources["SourceNode"]]
        assert manager._servers["SourceNode"]["source_code"] == library.sources["SourceNode"]
        assert source_path.read_bytes() != library.sources["SourceNode"]
        manager.get_or_create_client("SourceNode-pinned", {})
        assert manager.call_tool("SourceNode-pinned", "sourcenode_read", {}) == "ready"
    finally:
        manager.shutdown()


def test_matching_pin_does_not_certify_invalid_generated_code(library):
    _fail_import(library, "SourceNode")
    manager = ToolManager(str(library.env), builtin_config_path="", server_names={"SourceNode"})
    try:
        assert manager.servers == []
        assert library.calls == library.events == ["SourceNode"]
    finally:
        manager.shutdown()


def test_source_pin_check_does_not_acquire_a_file_lock(library, monkeypatch):
    from filelock import FileLock
    monkeypatch.setattr(FileLock, "acquire", lambda *_args, **_kwargs: pytest.fail("Source pin check must not acquire a library lock"))
    receipt = library.root / "unrelated-note.json"
    receipt.write_text('{"unrelated": true}', encoding="utf-8")
    before = receipt.read_bytes()
    manager = ToolManager(str(library.env), builtin_config_path="", server_names={"SourceNode"})
    try:
        assert manager.servers == ["SourceNode"]
        assert receipt.read_bytes() == before
    finally:
        manager.shutdown()

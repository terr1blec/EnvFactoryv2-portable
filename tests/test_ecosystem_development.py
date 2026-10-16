import asyncio
import json
import importlib.util
from types import SimpleNamespace

import pytest

from src.gen.scen_gen.ecosystem import load_ecosystems, render_ecosystem


@pytest.fixture(autouse=True)
def forbid_real_generation(monkeypatch):
    from src.gen.env_gen import EnvGen

    def forbidden(*args, **kwargs):
        pytest.fail("Offline CLI tests must replace EnvGen; real model setup is forbidden")

    monkeypatch.setattr(EnvGen, "__init__", forbidden)


def test_load_and_render_overlapping_ecosystems(tmp_path):
    path = tmp_path / "ecosystem.json"
    path.write_text(json.dumps({
        "Access": {"description": "Approval handoff uses request id.", "keywords": ["access"],
                   "environments": {"Requests": "Owns requests.", "IAM": "Owns grants."}},
        "Notifications": {"description": "Related notices.", "keywords": ["notices"],
                          "environments": {"Requests": "Owns requests.", "Mail": "Owns notices."}},
    }))
    registry = load_ecosystems(path)
    rendered = render_ecosystem(registry["Access"])
    assert "Requests: Owns requests." in rendered
    assert "IAM: Owns grants." in rendered
    assert "Approval handoff" in rendered
    assert "Mail:" not in rendered


def _cli_module():
    spec = importlib.util.spec_from_file_location("run_envgen_test", "scripts/gen/run_envgen.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.asyncio
async def test_cli_builds_only_missing_systems_with_shared_brief(tmp_path, monkeypatch):
    module = _cli_module()
    ecosystem = tmp_path / "ecosystem.json"
    ecosystem.write_text(json.dumps({
        "Example": {
            "description": "Share request identifiers.", "keywords": ["requests"],
            "environments": {"Existing": "Owns old records.", "New": "Owns new records."},
        },
    }))
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"Existing": {"path": "old.py"}}))
    calls = []

    class FakeEnvGen:
        def __init__(self, config):
            assert config.expected_name == "New"
            calls.append(config.user_guidance)

        async def gen(self):
            return "New"

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    monkeypatch.setattr(module, "ToolManager", lambda path: SimpleNamespace(servers=["Existing"]))
    monkeypatch.setattr(module, "validate_authoring_compatibility", lambda manager, name: {"status": "compatible"})
    monkeypatch.setattr(module, "build_config", lambda mode, guidance: SimpleNamespace(
        environment_config_path=registry, user_guidance=guidance,
    ))
    await module.run_ecosystem(str(ecosystem), "Example", "real", 1)
    assert len(calls) == 1
    assert "New: Owns new records." in calls[0]
    assert "Share request identifiers." in calls[0]
    assert "exact responsibility" in calls[0]


@pytest.mark.asyncio
async def test_cli_rejects_unexpected_generated_name(tmp_path, monkeypatch):
    module = _cli_module()
    ecosystem = tmp_path / "ecosystem.json"
    ecosystem.write_text(json.dumps({"Example": {"description": "b", "keywords": ["k"], "environments": {"New": "n"}}}))
    registry = tmp_path / "registry.json"
    registry.write_text("{}")

    class FakeEnvGen:
        def __init__(self, config):
            pass

        async def gen(self):
            return "Wrong"

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    monkeypatch.setattr(module, "build_config", lambda mode, guidance: SimpleNamespace(
        environment_config_path=registry, user_guidance=guidance,
    ))
    with pytest.raises(RuntimeError, match="failed or returned"):
        await module.run_ecosystem(str(ecosystem), "Example", "real", 1)


@pytest.mark.asyncio
async def test_cli_rejects_incompatible_registered_system(tmp_path, monkeypatch):
    module = _cli_module()
    ecosystem = tmp_path / "ecosystem.json"
    ecosystem.write_text(json.dumps({"Example": {"description": "b", "keywords": ["k"], "environments": {"Existing": "e"}}}))
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"Existing": {"path": "old.py"}}))
    monkeypatch.setattr(module, "build_config", lambda mode, guidance: SimpleNamespace(
        environment_config_path=registry, user_guidance=guidance,
    ))
    class NoBuild:
        def __init__(self, config):
            pytest.fail("incompatible registered systems must not be rebuilt")
    monkeypatch.setattr(module, "EnvGen", NoBuild)
    monkeypatch.setattr(module, "ToolManager", lambda path: SimpleNamespace(servers=["Existing"]))
    monkeypatch.setattr(module, "validate_authoring_compatibility", lambda manager, name: (_ for _ in ()).throw(ValueError("missing counter")))
    with pytest.raises(RuntimeError, match="incompatible"):
        await module.run_ecosystem(str(ecosystem), "Example", "real", 1)


@pytest.mark.asyncio
async def test_cli_rejects_none_from_missing_system_build(tmp_path, monkeypatch):
    module = _cli_module()
    ecosystem = tmp_path / "ecosystem.json"
    ecosystem.write_text(json.dumps({"Example": {"description": "b", "keywords": ["k"], "environments": {"New": "n"}}}))
    registry = tmp_path / "registry.json"
    registry.write_text("{}")

    class FakeEnvGen:
        def __init__(self, config):
            pass

        async def gen(self):
            return None

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    monkeypatch.setattr(module, "build_config", lambda mode, guidance: SimpleNamespace(
        environment_config_path=registry, user_guidance=guidance,
    ))
    with pytest.raises(RuntimeError, match="failed or returned"):
        await module.run_ecosystem(str(ecosystem), "Example", "real", 1)


@pytest.mark.asyncio
async def test_cli_propagates_cancelled_system_build(tmp_path, monkeypatch):
    module = _cli_module()
    ecosystem = tmp_path / "ecosystem.json"
    ecosystem.write_text(json.dumps({
        "Example": {"description": "b", "keywords": ["k"], "environments": {"New": "n"}},
    }))
    registry = tmp_path / "registry.json"
    registry.write_text("{}")

    class FakeEnvGen:
        def __init__(self, config):
            pass

        async def gen(self):
            raise asyncio.CancelledError("stop")

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    monkeypatch.setattr(module, "build_config", lambda mode, guidance: SimpleNamespace(
        environment_config_path=registry, user_guidance=guidance,
    ))
    with pytest.raises(asyncio.CancelledError):
        await module.run_ecosystem(str(ecosystem), "Example", "real", 1)

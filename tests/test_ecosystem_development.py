"""Offline ecosystem development: guidance, retries, admission, and resumable builds."""

import asyncio
import base64
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import src.gen.eco_gen as module
from src.gen.eco_gen import EcoGen, EcoGenConfig
from src.gen.eco_gen.registry import load_ecosystems, save_ecosystems
from src.gen.env_gen import EnvGenConfig
from src.gen.env_gen.library import json_bytes, pending_receipt, sha256_bytes


def spec():
    return {"name": "Campus", "description": "An academic community with independent offices.",
            "keywords": ["campus"], "environments": {"Existing": "Owns enrollment.", "New": "Owns payroll."}}


@pytest.fixture
def gen(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    generator = EcoGen.__new__(EcoGen)
    generator.config = EcoGenConfig(
        environment_config_path=tmp_path / "environments.json",
        ecosystem_config_path=tmp_path / "ecosystems.json",
        sketch_folder=tmp_path / "envs/sketches", log_folder=tmp_path / "logs",
        ecosystem_guidance="A university and its partners.",
    )
    base = EnvGenConfig(
        environment_config_path=generator.config.environment_config_path,
        environment_guidance="Keep department ownership explicit.",
    )
    base.environment_config_path.write_text('{"Existing": {"path": "old.py"}}')
    generator.config.sketch_folder.mkdir(parents=True, exist_ok=True)
    (generator.config.sketch_folder / "Existing.json").write_text(json.dumps({"description": "Owns enrollment."}))
    generator._env_config = lambda: base
    generator.logger = SimpleNamespace(logger=logging.getLogger("test-ecogen-build"))
    generator._admit = lambda: (["Existing"], {})
    generator._operation = AsyncMock(side_effect=AssertionError("Unexpected model call"))
    monkeypatch.setattr(module, "ToolManager", lambda _: SimpleNamespace(servers=["Existing"], shutdown=lambda: None))
    monkeypatch.setattr(module, "validate_authoring_compatibility", lambda *_: None)
    monkeypatch.setattr(module.EnvGen, "__init__", lambda *_: pytest.fail("Real models forbidden"))
    return generator


def builds(gen, monkeypatch, outcomes):
    calls = []
    values = iter(outcomes)

    class FakeEnvGen:
        def __init__(self, config):
            calls.append(config)
            self.config = config

        async def gen(self):
            result = next(values)
            if isinstance(result, BaseException):
                raise result
            if result == self.config.expected_name:
                path = self.config.environment_config_path
                registry = json.loads(path.read_text())
                registry[result] = {"path": "new.py"}
                path.write_text(json.dumps(registry))
            return result

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    return calls


@pytest.mark.asyncio
async def test_only_missing_member_receives_both_guidances_and_exact_name(gen, monkeypatch):
    calls = builds(gen, monkeypatch, ["New"])
    report = await gen.build_environments(spec())
    assert len(calls) == 1 and calls[0].expected_name == "New"
    for text in ("university and its partners", "department ownership", "academic community",
                 "New: Owns payroll", "Build ONLY the environment named New"):
        assert text in calls[0].environment_guidance
    assert report["existing"] == ["Existing"] and report["environments"][0]["admitted"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, "Wrong", RuntimeError("provider unavailable")])
async def test_failed_build_retries_once_with_same_name_and_fresh_config(gen, monkeypatch, failure):
    calls = builds(gen, monkeypatch, [failure, "New"])
    report = await gen.build_environments(spec())
    assert len(calls) == 2 and calls[0] is not calls[1]
    assert [c.expected_name for c in calls] == ["New", "New"]
    assert calls[0].environment_guidance == calls[1].environment_guidance
    assert len(report["environments"][0]["attempts"]) == 2
    assert report["environments"][0]["attempts"][0]["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("retries", [0, 1, 2])
async def test_retry_budget_is_additional_attempts_and_failure_is_reported(gen, monkeypatch, retries):
    gen.config.max_env_retries = retries
    calls = builds(gen, monkeypatch, [None] * (retries + 1))
    with pytest.raises(RuntimeError, match="after retries"):
        await gen.build_environments(spec())
    assert len(calls) == retries + 1
    report = json.loads(next(gen.config.log_folder.glob("build_*.json")).read_text())
    assert report["environments"][0]["admitted"] is False


@pytest.mark.asyncio
async def test_cancellation_is_not_retried(gen, monkeypatch):
    calls = builds(gen, monkeypatch, [asyncio.CancelledError("stop")])
    with pytest.raises(asyncio.CancelledError):
        await gen.build_environments(spec())
    assert len(calls) == 1
    report = json.loads(next(gen.config.log_folder.glob("build_*.json")).read_text())
    assert "CancelledError" in report["error"]


@pytest.mark.asyncio
async def test_incompatible_existing_member_fails_before_generation(gen, monkeypatch):
    calls = builds(gen, monkeypatch, [])
    monkeypatch.setattr(module, "validate_authoring_compatibility",
                        lambda *_: (_ for _ in ()).throw(ValueError("missing counter")))
    with pytest.raises(RuntimeError, match="incompatible"):
        await gen.build_environments(spec())
    assert calls == []


@pytest.mark.asyncio
async def test_save_brief_before_build_failure_and_resume_without_redesign(gen, monkeypatch):
    gen._operation = AsyncMock(return_value=spec())
    calls = builds(gen, monkeypatch, [None, None])
    with pytest.raises(RuntimeError):
        await gen.gen()
    assert load_ecosystems(gen.config.ecosystem_config_path)["Campus"] == spec()
    assert gen._operation.await_count == 1 and len(calls) == 2
    calls = builds(gen, monkeypatch, ["New"])
    await gen.gen(name="Campus")
    assert gen._operation.await_count == 1 and len(calls) == 1


@pytest.mark.asyncio
async def test_completed_ecosystem_resume_does_not_build_any_member(gen, monkeypatch):
    one = {**spec(), "environments": {"Existing": "Owns enrollment."}}
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": one})
    calls = builds(gen, monkeypatch, [])
    assert await gen.gen(name="Campus") == one
    assert calls == []
    gen._operation.assert_not_awaited()


@pytest.mark.asyncio
async def test_concurrency_caps_envgen_calls(gen, monkeypatch):
    current = peak = 0
    gen.config.concurrency = 2
    gen._env_config().environment_config_path.write_text("{}")

    class FakeEnvGen:
        def __init__(self, config):
            self.config = config

        async def gen(self):
            nonlocal current, peak
            current += 1
            peak = max(peak, current)
            await asyncio.sleep(0)
            current -= 1
            return self.config.expected_name

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    many = {**spec(), "environments": {f"Env{i}": "An independent department." for i in range(5)}}
    await gen.build_environments(many)
    assert peak == 2


@pytest.mark.parametrize("field,value", [("max_env_retries", -1), ("max_env_retries", True),
    ("concurrency", 0), ("max_ecosystem_envs", 0), ("ecosystem_guidance", 1), ("environment_guidance", [])])
def test_ecogen_configuration_validation(field, value, tmp_path):
    with pytest.raises(ValueError, match=field):
        EcoGenConfig(log_folder=tmp_path, **{field: value})


def test_cli_guidance_overrides_and_removed_queue_options(tmp_path, monkeypatch):
    from scripts.gen.run_ecogen import load_settings, parser
    from scripts.gen.run_envgen import build_config, parser as env_parser
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "eco.yaml"
    config.write_text("ecosystem_guidance: Config setting\nmax_env_retries: 2\n")
    args = parser().parse_args(["--config", str(config), "--ecosystem-guidance", "CLI setting"])
    assert load_settings(args).ecosystem_guidance == "CLI setting"
    assert load_settings(args).max_env_retries == 2
    for option in ("--threshold", "--flush", "--pending-file"):
        with pytest.raises(SystemExit):
            parser(binding=True).parse_args([option])
    env_yaml = tmp_path / "env.yaml"
    env_yaml.write_text("environment_guidance: Config environment\nmode: complex\n")
    assert build_config(None, None, env_yaml).environment_guidance == "Config environment"
    assert build_config(None, "", env_yaml).environment_guidance == ""
    assert env_parser().parse_args(["--environment-guidance", "Payroll"]).environment_guidance == "Payroll"
    with pytest.raises(SystemExit):
        env_parser().parse_args(["--evolve", "tasks/a", "--requests", "tasks"])


@pytest.mark.asyncio
async def test_publication_followed_by_logging_error_is_reused_without_regeneration(gen, monkeypatch):
    calls = []
    class FakeEnvGen:
        def __init__(self, config):
            calls.append(config)
            self.config = config

        async def gen(self):
            path = self.config.environment_config_path
            registry = json.loads(path.read_text())
            registry["New"] = {"path": "new.py"}
            path.write_text(json.dumps(registry))
            (self.config.sketch_folder / "New.json").write_text(json.dumps({"description": "Owns payroll."}))
            raise OSError("logging failed after commit")

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    monkeypatch.setattr(module, "ToolManager", lambda _: SimpleNamespace(servers=["Existing", "New"], shutdown=lambda: None))
    report = await gen.build_environments(spec())
    assert len(calls) == 1
    assert report["environments"][0]["admitted"]
    assert report["environments"][0]["recovered_publication"]


def interrupted_registry(config):
    """A dead committer published the registry but left the rollback receipt."""
    path = config.environment_config_path
    before = path.read_bytes()
    pending = pending_receipt(config.tool_folder)
    pending.parent.mkdir(parents=True, exist_ok=True)
    pending.write_bytes(json_bytes({
        "version": 2, "edit_id": "interrupted", "batch_folder": None,
        "files": [{"path": str(path), "before": base64.b64encode(before).decode(),
                   "before_sha256": sha256_bytes(before)}],
    }))
    registry = json.loads(before)
    registry["New"] = {"path": "new.py"}
    path.write_text(json.dumps(registry))
    return pending


@pytest.mark.asyncio
@pytest.mark.parametrize("entry", ["admission", "resume"])
async def test_interrupted_publication_is_recovered_before_reusing_registry(gen, monkeypatch, entry):
    pending = interrupted_registry(gen._env_config())
    calls = builds(gen, monkeypatch, ["New"])
    if entry == "admission":
        admitted, errors = EcoGen._admit(gen)
        assert admitted == ["Existing"] and errors == {}
        assert "New" not in json.loads(gen.config.environment_config_path.read_text())
    else:
        report = await gen.build_environments(spec())
        assert len(calls) == 1 and report["environments"][0]["admitted"]
    assert not pending.exists()


@pytest.mark.asyncio
async def test_interrupted_attempt_is_rolled_back_before_publication_reuse(gen, monkeypatch):
    calls = []

    class FakeEnvGen:
        def __init__(self, config):
            self.config = config
            calls.append(config)

        async def gen(self):
            if len(calls) == 1:
                interrupted_registry(self.config)
                raise OSError("interrupted commit")
            path = self.config.environment_config_path
            registry = json.loads(path.read_text())
            assert "New" not in registry
            registry["New"] = {"path": "new.py"}
            path.write_text(json.dumps(registry))
            return "New"

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    report = await gen.build_environments(spec())
    assert len(calls) == 2 and report["environments"][0]["admitted"]
    assert "recovered_publication" not in report["environments"][0]
    assert not pending_receipt(gen._env_config().tool_folder).exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("sketch", [None, "invalid JSON", '{"description": 4}', '{"description": " "}'])
async def test_resume_rejects_existing_member_without_a_readable_sketch(gen, monkeypatch, sketch):
    path = gen.config.sketch_folder / "Existing.json"
    if sketch is None:
        path.unlink()
    else:
        path.write_text(sketch)
    calls = builds(gen, monkeypatch, [])
    with pytest.raises(RuntimeError, match="incompatible"):
        await gen.build_environments(spec())
    assert calls == []


@pytest.mark.asyncio
async def test_logging_failure_does_not_admit_a_member_without_a_sketch(gen, monkeypatch):
    class FakeEnvGen:
        def __init__(self, config):
            self.config = config

        async def gen(self):
            path = self.config.environment_config_path
            registry = json.loads(path.read_text())
            registry["New"] = {"path": "new.py"}
            path.write_text(json.dumps(registry))
            raise OSError("logging failed after incomplete publication")

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    monkeypatch.setattr(module, "ToolManager", lambda _: SimpleNamespace(servers=["Existing", "New"], shutdown=lambda: None))
    with pytest.raises(FileNotFoundError, match="New.json"):
        await gen.build_environments(spec())
    report = json.loads(next(gen.config.log_folder.glob("build_*.json")).read_text())
    assert report["environments"][0]["admitted"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["generate", "requests"])
async def test_envgen_cli_cancellation_waits_for_other_runs_to_stop(gen, monkeypatch, operation):
    from scripts.gen import run_envgen

    running = asyncio.Event()
    closed = []

    class FakeEnvGen:
        def __init__(self, config):
            self.config = config

        async def gen(self):
            if not running.is_set():
                running.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    closed.append("stopped")
            else:
                raise asyncio.CancelledError()

    monkeypatch.setattr(run_envgen, "EnvGen", FakeEnvGen)
    if operation == "generate":
        call = run_envgen.main(gen._env_config(), num_envs=2, concurrency=2)
    else:
        monkeypatch.setattr(run_envgen, "requested_envs", lambda *_: {"First": "Needed", "Second": "Needed"})
        call = run_envgen.run_requests("unused", gen._env_config(), concurrency=2)
    with pytest.raises(asyncio.CancelledError):
        await call
    assert closed == ["stopped"]


@pytest.mark.asyncio
async def test_cancellation_waits_for_sibling_builds_to_stop(gen, monkeypatch):
    running = asyncio.Event()
    closed = []
    class FakeEnvGen:
        def __init__(self, config):
            self.config = config

        async def gen(self):
            if self.config.expected_name == "Cancel":
                await running.wait()
                raise asyncio.CancelledError()
            running.set()
            try:
                await asyncio.Event().wait()
            finally:
                closed.append(self.config.expected_name)

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    many = {**spec(), "environments": {"Cancel": "Cancel test.", "Sibling": "Sibling test."}}
    with pytest.raises(asyncio.CancelledError):
        await gen.build_environments(many)
    assert closed == ["Sibling"]


def test_custom_env_config_supplies_one_consistent_library(tmp_path):
    custom = tmp_path / "env.yaml"
    library = tmp_path / "library"
    custom.write_text("\n".join([
        f"environment_config_path: {tmp_path / 'registry.json'}",
        *(f"{key}_folder: {library / directory}" for key, directory in (
            ("tool", "tools"), ("sketch", "sketches"), ("research", "research"), ("judge", "judges"),
            ("temp", "temp"), ("rejected", "rejected"))),
    ]))
    config = EcoGenConfig(env_gen_config_path=custom, log_folder=tmp_path / "logs")
    gen = EcoGen.__new__(EcoGen)
    gen.config = config
    base = gen._env_config()
    assert config.environment_config_path == base.environment_config_path == tmp_path / "registry.json"
    assert config.sketch_folder == base.sketch_folder == library / "sketches"
    assert base.tool_folder == library / "tools"
    explicit = EcoGenConfig(env_gen_config_path=custom, environment_config_path="configs/environment_config.json")
    assert explicit.environment_config_path.as_posix() == "configs/environment_config.json"


@pytest.mark.asyncio
async def test_evolution_keeps_explicit_registry_above_environment_override(tmp_path, monkeypatch):
    from scripts.gen import run_envgen
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ENVIRONMENT_CONFIG_PATH", str(tmp_path / "other.json"))
    yaml = tmp_path / "env.yaml"
    yaml.write_text("{}")
    config = run_envgen.build_config(None, None, yaml, environment_config_path=tmp_path / "explicit.json")
    observed = []
    def evolution(settings):
        observed.append(settings.environment_config_path)
        return SimpleNamespace(evolve=AsyncMock(return_value=SimpleNamespace(
            outcome="unchanged", to_dict=lambda: {"outcome": "unchanged"})))
    monkeypatch.setattr(run_envgen, "EnvGen", SimpleNamespace(for_evolution=evolution))
    assert await run_envgen.run_evolve([str(tmp_path / "task")], "dry_run", config) == 0
    assert observed == [tmp_path / "explicit.json"]

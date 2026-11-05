"""Offline ecosystem development: guidance, retries, admission, and resumable builds."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
import asyncio
import base64
import json
import logging

import pytest

from src.gen.artifacts import report_root
from src.gen.eco_gen import EcoGen, EcoGenConfig, EcoGenContext
from src.gen.eco_gen.registry import load_ecosystems, save_ecosystems
from src.gen.env_gen import EnvGenConfig
from src.gen.env_gen.library import json_bytes, pending_receipt, sha256_bytes
import src.gen.eco_gen as module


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
    generator._request_gate = asyncio.Semaphore(generator.config.max_concurrent_agent_runs)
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

        async def gen(self, research_report=""):
            result = next(values)
            if isinstance(result, BaseException):
                raise result
            if result == self.config.expected_name:
                path = self.config.environment_config_path
                registry = json.loads(path.read_text()) if path.exists() else {}
                registry[result] = {"path": "new.py"}
                path.write_text(json.dumps(registry))
            return result

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    return calls


@pytest.mark.asyncio
async def test_builds_only_the_missing_member(gen, monkeypatch):
    calls = builds(gen, monkeypatch, ["New"])
    report = await gen.build_environments(spec())
    assert len(calls) == 1 and calls[0].expected_name == "New"
    assert report["existing"] == ["Existing"] and report["environments"][0]["admitted"]


@pytest.mark.asyncio
async def test_handoff_failure_blocks_ecosystem_ready_after_member_admission(gen, monkeypatch):
    calls = builds(gen, monkeypatch, ["New"])
    shared = spec()
    shared["handoffs"] = [{"producer": "New", "recipient": "Existing", "produce_tool": "export_record",
                           "receive_tool": "import_record", "payload_path": [], "payload": {"id": "R1"}}]
    observed = []

    async def check(method, spec, config, **kwargs):
        assert method == gen.audit_handoffs
        observed.append(spec["handoffs"])
        return {"checks": [{"passed": False, "error": "Actual producer emitted an undeclared field"}],
                "source_hashes": {}, "ledger": []}

    gen._operation = check
    with pytest.raises(RuntimeError, match="actual producer-to-recipient"):
        await gen.build_environments(shared)
    assert observed == [shared["handoffs"]]
    assert json.loads(gen._env_config().environment_config_path.read_text()).get("New")
    report = json.loads(next(report_root(gen.config).rglob("build.json")).read_text())
    assert report["environments"][0]["admitted"] and not report["handoff_checks"][0]["passed"]
    assert report["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure,empty_library", [
    (None, False), ("Wrong", False), (RuntimeError("provider unavailable"), False),
    (None, True), (RuntimeError("provider unavailable"), True),
])
async def test_failed_build_retries_once_with_same_name_and_fresh_config(gen, monkeypatch, failure, empty_library):
    if empty_library:
        gen.config.environment_config_path.unlink()
    calls = builds(gen, monkeypatch, [failure, "New"])
    report = await gen.build_environments(spec() if not empty_library else {**spec(), "environments": {"New": "Owns payroll."}})
    assert len(calls) == 2 and calls[0] is not calls[1]
    assert [c.expected_name for c in calls] == ["New", "New"]
    assert calls[0].environment_guidance == calls[1].environment_guidance
    assert report["environments"][0]["admitted"]
    assert len(report["environments"][0]["attempts"]) == 2
    assert report["environments"][0]["attempts"][0]["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("retries", [0, 2])
async def test_retry_budget_is_additional_attempts_and_failure_is_reported(gen, monkeypatch, retries):
    gen.config.max_env_retries = retries
    calls = builds(gen, monkeypatch, [None] * (retries + 1))
    with pytest.raises(RuntimeError, match="after retries"):
        await gen.build_environments(spec())
    assert len(calls) == retries + 1
    report = json.loads(next(report_root(gen.config).rglob("build.json")).read_text())
    assert report["environments"][0]["admitted"] is False


@pytest.mark.asyncio
async def test_shared_contract_conflict_stops_local_retries(gen, monkeypatch):
    calls = []

    class FakeEnvGen:
        def __init__(self, config):
            self.config = config

        async def gen(self, research_report=""):
            calls.append(research_report)
            self.contract_conflict = True
            self.failure_reason = "A fixed approval predates its required sample."
            return None

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    with pytest.raises(RuntimeError, match="failed"):
        await gen.build_environments(spec())
    assert calls == [""]
    report = json.loads(next(report_root(gen.config).rglob("build.json")).read_text())
    row = report["environments"][0]
    assert len(row["attempts"]) == 1 and "required sample" in row["contract_conflict"]
    assert json.loads(gen._env_config().environment_config_path.read_text()) == {"Existing": {"path": "old.py"}}


@pytest.mark.asyncio
async def test_ecosystem_retry_preserves_offline_research_provenance(gen, monkeypatch):
    calls = []

    class FakeEnvGen:
        def __init__(self, config):
            self.config = config

        async def gen(self, research_report="", *, offline_research=False):
            calls.append((research_report, offline_research))
            self.research_report, self.offline_research = "saved offline evidence", True
            self.failure_reason = "First Code attempt failed"
            return None if len(calls) == 1 else self.config.expected_name

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    await gen.build_environments(spec())
    assert calls == [("", False), ("saved offline evidence", True)]


@pytest.mark.asyncio
async def test_cancellation_is_not_retried(gen, monkeypatch):
    calls = builds(gen, monkeypatch, [asyncio.CancelledError("stop")])
    with pytest.raises(asyncio.CancelledError):
        await gen.build_environments(spec())
    assert len(calls) == 1
    report = json.loads(next(report_root(gen.config).rglob("build.json")).read_text())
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
    gen.config.enable_envs_extension = False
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
async def test_concurrency_caps_envgen_calls(gen, monkeypatch):
    current = peak = 0
    gen.config.concurrency = 2
    gen._env_config().environment_config_path.write_text("{}")

    class FakeEnvGen:
        def __init__(self, config):
            self.config = config

        async def gen(self, research_report=""):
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
    ("concurrency", 0), ("max_ecosystem_envs", 0), ("ecosystem_guidance", 1), ("environment_guidance", []),
    ("enable_envs_extension", "false")])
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
    config.write_text("enable_envs_extension: true\n")
    assert load_settings(parser().parse_args(["--config", str(config)])).enable_envs_extension is True
    assert load_settings(parser().parse_args([
        "--config", str(config), "--no-enable-envs-extension"])).enable_envs_extension is False
    config.write_text("enable_envs_extension: false\n")
    assert load_settings(parser().parse_args(["--config", str(config)])).enable_envs_extension is False
    assert load_settings(parser().parse_args([
        "--config", str(config), "--enable-envs-extension"])).enable_envs_extension is True
    with pytest.raises(SystemExit):
        parser(binding=True).parse_args(["--enable-envs-extension"])
    for option in ("--threshold", "--flush", "--pending-file"):
        with pytest.raises(SystemExit):
            parser(binding=True).parse_args([option])
    env_yaml = tmp_path / "env.yaml"
    env_yaml.write_text(f"environment_guidance: Config environment\nmode: complex\nenvironment_config_path: {tmp_path / 'yaml_registry.json'}\n")
    assert build_config(None, None, env_yaml).environment_config_path == tmp_path / "yaml_registry.json"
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

        async def gen(self, research_report=""):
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

        async def gen(self, research_report=""):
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

        async def gen(self, research_report=""):
            path = self.config.environment_config_path
            registry = json.loads(path.read_text())
            registry["New"] = {"path": "new.py"}
            path.write_text(json.dumps(registry))
            raise OSError("logging failed after incomplete publication")

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    monkeypatch.setattr(module, "ToolManager", lambda _: SimpleNamespace(servers=["Existing", "New"], shutdown=lambda: None))
    # An unusable registered member fails its own build; it no longer escapes and cancels sibling builds
    with pytest.raises(RuntimeError, match="New"):
        await gen.build_environments(spec())
    report = json.loads(next(report_root(gen.config).rglob("build.json")).read_text())
    assert report["environments"][0]["admitted"] is False
    assert "registered member is unusable" in report["environments"][0]["attempts"][-1]["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["generate", "requests"])
async def test_envgen_cli_cancellation_waits_for_other_runs_to_stop(gen, monkeypatch, operation):
    from scripts.gen import run_envgen

    running = asyncio.Event()
    closed = []

    class FakeEnvGen:
        def __init__(self, config):
            self.config = config

        async def gen(self, research_report=""):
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

        async def gen(self, research_report=""):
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
        f"ecosystem_config_path: {tmp_path / 'paired_ecosystems.json'}",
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
    assert config.ecosystem_config_path == base.ecosystem_config_path == tmp_path / "paired_ecosystems.json"
    explicit = EcoGenConfig(env_gen_config_path=custom,
                           environment_config_path="configs/environment_config.json",
                           ecosystem_config_path="configs/ecosystem_config.json")
    assert explicit.environment_config_path.as_posix() == "configs/environment_config.json"
    assert explicit.ecosystem_config_path.as_posix() == "configs/ecosystem_config.json"
    environment_and_sketch = EcoGenConfig(env_gen_config_path=custom,
        environment_config_path=tmp_path / "explicit.json", sketch_folder=library / "sketches")
    assert environment_and_sketch.ecosystem_config_path == tmp_path / "paired_ecosystems.json"
    from scripts.gen.run_ecogen import load_settings, parser
    eco_yaml = tmp_path / "eco.yaml"
    eco_yaml.write_text("{}")
    for binding in (False, True):
        settings = load_settings(parser(binding=binding).parse_args([
            "--config", str(eco_yaml), "--env-config", str(custom)]))
        assert settings.environment_config_path == config.environment_config_path
        assert settings.ecosystem_config_path == config.ecosystem_config_path




def _spec(*members, facts=None):
    return {
        "name": "Campus", "description": "A campus with independent offices.",
        "keywords": ["campus"], "environments": {name: f"Owns {name}." for name in members},
        **({"facts": facts, "initial_time": "2026-07-20T09:00:00-05:00"} if facts is not None else {}),
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("field, changed", [
    ("facts", "Wrong city; UTC; 2027; EUR"), ("initial_time", "2027-01-01T00:00:00Z"),
])
@pytest.mark.parametrize("omit", [False, True])
async def test_binding_keeps_shared_setting_when_model_omits_or_changes_it(tmp_path, field, changed, omit, monkeypatch):
    generator = EcoGen.__new__(EcoGen)
    generator.config = EcoGenConfig(
        ecosystem_config_path=tmp_path / "ecosystems.json", log_folder=tmp_path / "logs")
    generator._catalog = lambda names: str(names)
    monkeypatch.setattr("src.gen.eco_gen.ToolManager", lambda *_: SimpleNamespace(
        default_world=lambda _: {"current_time": "2026-07-20T14:00:00Z"}, shutdown=lambda: None))
    generator.match_agent = SimpleNamespace(name="Match")
    old = _spec("Enrollment", facts="Iowa City; America/Chicago; autumn 2026; USD")
    save_ecosystems(generator.config.ecosystem_config_path, {"Campus": old})
    proposed = {**old, "environments": {**old["environments"], "Payroll": "Owns Payroll."}}
    if omit:
        proposed.pop(field)
    else:
        proposed[field] = changed
    generator._run_stage = AsyncMock(return_value={
        "match": {"matches": [proposed], "reason": "Fits"}})

    async def operation(_method, *args):
        return await EcoGen.match.__wrapped__(generator, EcoGenContext("test"), *args)

    generator._operation = operation
    matched, _ = await generator._match_environment("Payroll", ["Enrollment", "Payroll"])
    saved = load_ecosystems(generator.config.ecosystem_config_path)["Campus"]
    assert matched == ["Campus"] and set(saved["environments"]) == {"Enrollment", "Payroll"}
    assert all(saved[key] == old[key] for key in ("facts", "initial_time"))


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", [None, "facts", "initial_time"])
async def test_fresh_design_requires_shared_setting_without_rejecting_legacy_registries(tmp_path, missing):
    generator = EcoGen.__new__(EcoGen)
    generator.config = EcoGenConfig(log_folder=tmp_path / "logs")
    generator._catalog = lambda names: str(names)
    generator.design_agent = SimpleNamespace(name="Design")
    candidate = _spec("Enrollment", "Payroll", facts="Iowa City; America/Chicago; autumn 2026; USD")
    candidate["handoffs"] = [{"producer": "Enrollment", "recipient": "Payroll", "produce_tool": "export_record",
                             "receive_tool": "import_record", "payload_path": [], "payload": {"id": "E1"}}]
    if missing:
        candidate.pop(missing)
    generator._run_stage = AsyncMock(return_value={"ecosystem": candidate})
    registry = {"Legacy": {**_spec("Records"), "name": "Legacy"}}
    call = EcoGen.design.__wrapped__(generator, EcoGenContext("test"), registry, [])
    if missing:
        with pytest.raises(AssertionError, match="include.*" + missing):
            await call
    else:
        assert await call == candidate


@pytest.mark.asyncio
async def test_retry_can_discard_a_previously_reused_research_report(tmp_path, monkeypatch):
    import src.gen.eco_gen as module

    generator = EcoGen.__new__(EcoGen)
    registry_path = tmp_path / "environments.json"
    registry_path.write_text("{}")
    generator.config = EcoGenConfig(
        environment_config_path=registry_path, sketch_folder=tmp_path / "sketches",
        ecosystem_config_path=tmp_path / "ecosystems.json", log_folder=tmp_path / "logs", max_env_retries=2)
    generator._request_gate = asyncio.Semaphore(generator.config.max_concurrent_agent_runs)
    base = EnvGenConfig(environment_config_path=registry_path, tool_folder=tmp_path / "tools",
                        sketch_folder=tmp_path / "sketches", research_folder=tmp_path / "research",
                        judge_folder=tmp_path / "judges", rejected_folder=tmp_path / "rejected")
    generator._env_config = lambda: base
    generator.logger = SimpleNamespace(logger=logging.getLogger("test-research-retry"))
    reports = []

    class FakeEnvGen:
        def __init__(self, config):
            self.config = config

        async def gen(self, research_report=""):
            reports.append(research_report)
            self.research_report = "previous research" if len(reports) == 1 else ""
            if len(reports) < 3:
                self.failure_reason = "No usable sketch"
                return None
            registry_path.write_text(json.dumps({"Payroll": {"path": "payroll.py"}}))
            return "Payroll"

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    await generator.build_environments(_spec("Payroll"))
    assert reports == ["", "previous research", ""]




def _domain_spec(name, members, facts=None):
    return {"name": name, "description": "A setting.", "keywords": ["k"],
            **({"facts": facts, "initial_time": "2026-07-20T09:00:00-05:00",
                "handoffs": [{"producer": producer, "recipient": recipient,
                             "produce_tool": "export_record", "receive_tool": "import_record",
                             "payload_path": [], "payload": {"id": "R1"}}
                             for producer, recipient in zip(members, members[1:])]} if facts else {}),
            "environments": {m: f"{m} work" for m in members}}


def _ecogen(tmp_path):
    gen = object.__new__(module.EcoGen)
    gen.config = SimpleNamespace(ecosystem_config_path=tmp_path / "ecosystems.json", max_ecosystem_envs=16,
                                 log_folder=tmp_path, ecosystem_guidance=None, max_concurrent_agent_runs=4)
    gen._request_gate = asyncio.Semaphore(gen.config.max_concurrent_agent_runs)
    return gen


def test_a_design_that_adopts_an_existing_ecosystem_is_rejected(tmp_path, monkeypatch):
    gen = _ecogen(tmp_path)
    registry = {"Fair": _domain_spec("Fair", ["Gate", "Stalls", "Vendors", "FirstAid", "Camp", "Shows", "Entries"])}
    facts = "Iowa; America/Chicago; summer 2026; USD"
    designs = iter([_domain_spec("Fairgrounds", [*registry["Fair"]["environments"], "Parking", "Staff"], facts=facts),
                    _domain_spec("Harbor", ["Moorings", "FuelDock", "Gate"], facts=facts)])

    async def run_stage(*_args, **_kwargs):
        return {"ecosystem": next(designs)}

    gen._run_stage, gen.design_agent = run_stage, SimpleNamespace(name="EcosystemDesignAgent")
    gen.config.environment_config_path = tmp_path / "environments.json"
    monkeypatch.setattr(module, "ToolManager", lambda *_: SimpleNamespace(
        default_world=lambda _: {"current_time": "2026-07-20T14:00:00Z"}, shutdown=lambda: None))
    with pytest.raises(AssertionError, match="adopts 7 members of the existing ecosystem Fair"):
        asyncio.run(module.EcoGen.design.__wrapped__(gen, SimpleNamespace(id="d"), registry, ["Gate"]))
    spec = asyncio.run(module.EcoGen.design.__wrapped__(gen, SimpleNamespace(id="d"), registry, ["Gate"]))
    assert spec["name"] == "Harbor"


def test_failed_member_preserves_complete_brief_and_resume_only_builds_missing_member(tmp_path, monkeypatch):
    gen = _ecogen(tmp_path)
    spec = _domain_spec("Harbor", ["Moorings", "FuelDock", "Parking"])
    save_ecosystems(gen.config.ecosystem_config_path, {"Harbor": spec})
    registry_path = tmp_path / "environments.json"
    registry_path.write_text("{}")
    base = SimpleNamespace(environment_config_path=registry_path, tool_folder=tmp_path, environment_guidance=None)
    gen._env_config = lambda: base
    gen._guidance = lambda: ""
    gen._spec = lambda raw: raw
    gen.config.concurrency, gen.config.max_env_retries = 3, 0
    gen.logger = SimpleNamespace(logger=SimpleNamespace(warning=lambda *_a: None))
    attempts = []
    fail_parking = True

    class FakeEnvGen:
        def __init__(self, config):
            self.config = config

        async def gen(self, research_report=""):
            attempts.append(self.config.expected_name)
            if self.config.expected_name == "Parking" and fail_parking:
                self.failure_reason = "RuntimeError: gateway refused research"
                return None
            registry = json.loads(registry_path.read_text())
            registry[self.config.expected_name] = {"path": "x.py"}
            registry_path.write_text(json.dumps(registry))
            return self.config.expected_name

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    monkeypatch.setattr(module, "replace", lambda base, **kw: SimpleNamespace(**{**vars(base), **kw}))
    monkeypatch.setattr(module, "recover_pending_publication", lambda *_a: None)
    with pytest.raises(RuntimeError, match="Parking"):
        asyncio.run(gen.build_environments(spec))
    report = json.loads(next(tmp_path.rglob("build.json")).read_text())
    assert "Parking" in report["error"]
    assert "gateway refused research" in report["environments"][2]["attempts"][0]["error"]
    assert load_ecosystems(gen.config.ecosystem_config_path)["Harbor"] == spec
    assert set(json.loads(registry_path.read_text())) == {"Moorings", "FuelDock"}

    fail_parking = False
    attempts.clear()
    monkeypatch.setattr(module, "ToolManager", lambda *_: SimpleNamespace(shutdown=lambda: None))
    gen._check_member = lambda *_: None
    resumed = asyncio.run(gen.build_environments(spec))
    assert attempts == ["Parking"]
    assert resumed["existing"] == ["FuelDock", "Moorings"]
    assert resumed["environments"][0]["admitted"]
    assert set(json.loads(registry_path.read_text())) == set(spec["environments"])


def test_the_overlap_guard_scales_with_the_existing_ecosystem_and_yields_to_guidance(tmp_path, monkeypatch):
    gen = _ecogen(tmp_path)
    gen.config.ecosystem_guidance = None
    registry = {"Clinic": _domain_spec("Clinic", ["Intake", "Billing", "Pharmacy", "Labs"])}
    design = _domain_spec("Hospital", ["Intake", "Billing", "Pharmacy", "Labs", *[f"Ward{i}" for i in range(8)]],
                   facts="Iowa; America/Chicago; summer 2026; USD")

    async def run_stage(*_args, **_kwargs):
        return {"ecosystem": design}

    gen._run_stage, gen.design_agent = run_stage, SimpleNamespace(name="EcosystemDesignAgent")
    with pytest.raises(AssertionError, match="adopts 4 members"):
        asyncio.run(module.EcoGen.design.__wrapped__(gen, SimpleNamespace(id="d"), registry, ["Intake"]))
    with pytest.raises(AssertionError, match="unavailable or reserved"):
        asyncio.run(module.EcoGen.design.__wrapped__(gen, SimpleNamespace(id="d"), {}, [], None, ["Labs"]))
    gen.config.ecosystem_guidance = "Grow the clinic into a hospital"
    gen.config.environment_config_path = tmp_path / "environments.json"
    monkeypatch.setattr(module, "ToolManager", lambda *_: SimpleNamespace(
        default_world=lambda _: {"current_time": "2026-07-20T14:00:00Z"}, shutdown=lambda: None))
    assert asyncio.run(module.EcoGen.design.__wrapped__(gen, SimpleNamespace(id="d"), registry, ["Intake"])) == design


@pytest.mark.asyncio
async def test_saved_pending_members_are_reserved_before_next_design(gen):
    pending = {**spec(), "name": "Pending", "environments": {"ReservedDesk": "Other setting"}}
    save_ecosystems(gen.config.ecosystem_config_path, {"Pending": pending})
    observed = []

    async def design(_method, registry, admitted, name, unavailable):
        observed.append((admitted, unavailable))
        return spec()

    gen._operation = design
    gen.build_environments = AsyncMock()
    await gen.gen()
    assert observed == [(["Existing"], ["ReservedDesk"])]


@pytest.mark.asyncio
async def test_admission_scan_leaves_event_loop_responsive(gen):
    import threading

    caller_thread = threading.get_ident()
    scanned_on = []

    def admit():
        scanned_on.append(threading.get_ident())
        return ["Existing"], {}

    gen._admit = admit
    gen._operation = AsyncMock(return_value=spec())
    gen.build_environments = AsyncMock()
    await gen.gen()
    assert scanned_on and scanned_on[0] != caller_thread




@pytest.mark.parametrize("members,edges,accepted", [
    (["A"], [], True),
    (["A", "B", "C", "D"], [("A", "B"), ("B", "C"), ("C", "D")], True),
    (["A", "B", "C", "D"], [("A", "B"), ("C", "B"), ("D", "C")], True),
    (["A", "B", "C", "D"], [("A", "B"), ("C", "D")], False),
    (["A", "B", "C"], [("A", "B")], False),
])
def test_new_design_handoffs_connect_every_member(tmp_path, members, edges, accepted):
    generator = _ecogen(tmp_path)
    proposed = _domain_spec("NewCore", members, facts="Iowa; America/Chicago; summer 2026; USD")
    proposed["handoffs"] = [{"producer": a, "recipient": b, "produce_tool": "export_record",
                            "receive_tool": "import_record", "payload_path": [], "payload": {"id": "R1"}}
                           for a, b in edges]
    generator.design_agent = SimpleNamespace(name="EcosystemDesignAgent")
    generator._run_stage = AsyncMock(return_value={"ecosystem": proposed})
    call = EcoGen.design.__wrapped__(generator, SimpleNamespace(id="design"), {}, [])
    if accepted:
        assert asyncio.run(call)["environments"] == proposed["environments"]
    else:
        with pytest.raises(AssertionError, match="one connected workflow"):
            asyncio.run(call)


def _joint_batches():
    """Later calls consume the actual producer response, not a fixture wire echo."""
    wire = lambda results: results["producer_emit"]
    identity = lambda results: {"record_id": results["producer_emit"]["record_id"]}
    lookup = lambda results: {"business_id": results["producer_emit"]["record_id"]}
    return [[("producer_emit", {"quantity": 3}), ("recipient_prepare", identity)],
            [("recipient_receive", wire)],
            [("recipient_lookup", lookup), ("recipient_receive", wire)]]


def _joint_generator(tmp_path, monkeypatch, batches, *, steps=40, final="Completed the native transfer audit.",
                     failure=None, mutate=None, source=None):
    from contextlib import nullcontext
    from copy import deepcopy
    from agents import ModelSettings
    from agents.result import RunResult
    from src.tools.tool_manager import ToolManager
    from src.tools.tool_template import NativeToolTemplate
    from src.utils.parser import parse_structured_output
    from tests.test_ecosystem_handoffs import NATIVE_SOURCE, native_library

    base, registry = native_library(tmp_path, source=source or NATIVE_SOURCE)
    base.max_interaction_steps = steps
    gen = object.__new__(EcoGen)
    gen.config = EcoGenConfig(environment_config_path=base.environment_config_path,
        ecosystem_config_path=tmp_path / "ecosystems.json", sketch_folder=tmp_path / "sketches",
        log_folder=tmp_path / "logs", connection_max_retries=0, max_sdk_turns=3)
    gen.template = NativeToolTemplate
    gen.model = "offline-ecosystem-model"
    gen.agent_model_settings = lambda _: ModelSettings(max_tokens=321)
    gen.load_agents()
    session = SimpleNamespace(get_items=AsyncMock(return_value=[]))
    closed, seen, results = [], [], {}
    gen.context_manager = SimpleNamespace(get_session=lambda **_: session, close_session=closed.append)
    gen.logger = SimpleNamespace(logger=logging.getLogger("joint-audit-test"), run_in_flight=lambda: nullcontext(),
                                reset_run=lambda *_: None, flush_run=lambda *_: None)
    gen.dump_log = AsyncMock(return_value="audit-model-log.json")
    gen._catalog = lambda _: "Native source and recipient public capabilities"
    gen._request_gate = asyncio.Semaphore(1)
    async def log(*_, output, **kwargs):
        return {**parse_structured_output(output.final_output), "reasoning_content": ""}
    gen.log = log
    manager = ToolManager(builtin_config_path="")
    monkeypatch.setattr(module, "ToolManager", lambda **_: manager)
    async def run(agent, **kwargs):
        assert gen._request_gate.locked()
        step = len(seen)
        seen.append(kwargs)
        if failure is not None:
            raise failure
        batch = batches[step] if step < len(batches) else []
        tools, items = {tool.name: tool for tool in agent.tools}, []
        for index, (name, arguments) in enumerate(batch):
            args = deepcopy(arguments(results) if callable(arguments) else arguments)
            call_id = f"call-{step}-{index}"
            result = await tools[name].on_invoke_tool(SimpleNamespace(tool_call_id=call_id), json.dumps(args))
            try:
                results[name] = json.loads(result)
            except ValueError:
                results[name] = result
            items.extend([{"type": "function_call", "name": name, "arguments": json.dumps(args), "call_id": call_id},
                          {"type": "function_call_output", "call_id": call_id, "output": result}])
        if mutate and step == len(batches) - 1:
            mutate(registry)
        return RunResult(input=kwargs["input"], new_items=items, raw_responses=[], final_output=final if not batch else "",
                         input_guardrail_results=[], output_guardrail_results=[], tool_input_guardrail_results=[],
                         tool_output_guardrail_results=[], context_wrapper=None, _last_agent=agent)
    monkeypatch.setattr("src.gen.Runner.run", run)
    shared = {"name": "Linked", "description": "A source and recipient exchange a calculated result.",
              "keywords": ["linked"], "facts": "UTC; July 2026; separate operator worlds.",
              "initial_time": "2026-07-20T14:00:00Z", "environments": {"Producer": "Issues results", "Recipient": "Receives results"},
              "handoffs": [{"producer": "Producer", "recipient": "Recipient", "produce_tool": "emit", "receive_tool": "receive",
                            "payload_path": [], "payload": {"record_id": "example", "value": 0}}]}
    return gen, shared, base, manager, seen, closed, registry


@pytest.mark.asyncio
async def test_joint_audit_consumes_real_source_results_and_persists_the_native_proof(tmp_path, monkeypatch):
    gen, shared, base, manager, seen, closed, registry = _joint_generator(tmp_path, monkeypatch, _joint_batches())
    report = await gen._operation(gen.audit_handoffs, shared, base)
    row = report["checks"][0]
    assert row["passed"] and row["fresh_receipts"] == row["completed_receipts"] == 1
    assert row["witnesses"][0]["payload"] == {"record_id": "R1", "value": 6}
    assert len(report["ledger"]) == 6 and len(seen) == 4
    assert report["ledger"][3]["duplicate_probe"]
    assert not manager._clients and closed and not report["error"]
    assert report["source_hashes"] == {name: entry["code_sha256"] for name, entry in registry.items()}
    artifact = json.loads(next(report_root(gen.config).rglob("handoff.json")).read_text())
    assert artifact["ledger"] == report["ledger"] and artifact["source_hashes"] == report["source_hashes"]


@pytest.mark.asyncio
async def test_joint_audit_blocks_fabricated_receipts_without_native_duplicate_credit(tmp_path, monkeypatch):
    batches = _joint_batches()
    batches[0].insert(0, ("recipient_receive", {"record_id": "R1", "value": 6}))
    batches[1].insert(0, ("recipient_receive", lambda result: {**result["producer_emit"], "value": True}))
    gen, shared, base, *_ = _joint_generator(tmp_path, monkeypatch, batches)
    report = await gen._operation(gen.audit_handoffs, shared, base)
    assert report["checks"][0]["passed"] and len(report["blocked_attempts"]) == 2
    assert len(report["ledger"]) == 6
    assert all(event["arguments"].get("value") is not True for event in report["ledger"])



@pytest.mark.asyncio
async def test_a_new_native_noop_receipt_cannot_hide_behind_an_earlier_complete_transfer(tmp_path, monkeypatch):
    from tests.test_ecosystem_handoffs import NATIVE_SOURCE
    source = NATIVE_SOURCE.replace('        if record_id in self.config.rows:\n',
        '        if value == 8:\n            return {"acknowledged": True}\n        if record_id in self.config.rows:\n')
    batches = _joint_batches() + [[("producer_emit", {"quantity": 4}),
        ("recipient_prepare", lambda result: {"record_id": result["producer_emit"]["record_id"]})],
        [("recipient_receive", lambda result: result["producer_emit"])]]
    gen, shared, base, *_ = _joint_generator(tmp_path, monkeypatch, batches, steps=6, source=source)
    report = await gen._operation(gen.audit_handoffs, shared, base)
    row = report["checks"][0]
    assert not row["passed"] and row["fresh_receipts"] == row["completed_receipts"] == 1
    assert any("acknowledged" in error for error in row["errors"])
    last = report["ledger"][-1]
    assert last["tool_name"] == "recipient_receive" and last["arguments"] == {"record_id": "R2", "value": 8}
    assert last["outcome"] == "success" and last["before_state_hash"] == last["after_state_hash"]

@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["no_calls", "no_final", "blocked", "source_changed"])
async def test_joint_audit_cannot_certify_missing_evidence_or_an_unassessed_final_result(tmp_path, monkeypatch, mode):
    from pathlib import Path
    batches = [] if mode == "no_calls" else _joint_batches()
    final = "" if mode == "no_final" else "<blocked>Native business incompatibility.</blocked>" if mode == "blocked" else "PASS"
    def change(registry):
        Path(registry["Producer"]["path"]).write_text("changed implementation")
    gen, shared, base, manager, *_ = _joint_generator(tmp_path, monkeypatch, batches, steps=4, final=final,
                                                    mutate=change if mode == "source_changed" else None)
    report = await gen._operation(gen.audit_handoffs, shared, base)
    assert report["error"] and any(not row["passed"] for row in report["checks"])
    assert not manager._clients
    if mode == "source_changed":
        assert "source changed during" in report["error"]
    elif mode == "blocked":
        assert "blocked workflow" in report["error"]
    else:
        assert "exhausted" in report["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["provider", "cancel", "context", "sdk"])
async def test_joint_audit_failure_closes_native_worlds_and_records_unassessed_checks(tmp_path, monkeypatch, kind):
    from agents.exceptions import MaxTurnsExceeded
    from src.utils.decorator import ContextOverflowError
    failures = {"provider": ConnectionError("provider failed"), "cancel": asyncio.CancelledError(),
                "context": ContextOverflowError("context full"), "sdk": MaxTurnsExceeded("SDK turn cap")}
    gen, shared, base, manager, _, closed, _ = _joint_generator(tmp_path, monkeypatch, [], failure=failures[kind])
    if kind in {"provider", "cancel"}:
        with pytest.raises(type(failures[kind])):
            await gen._operation(gen.audit_handoffs, shared, base)
    else:
        report = await gen._operation(gen.audit_handoffs, shared, base)
        assert report["error"] and any(not row["passed"] for row in report["checks"])
    assert not manager._clients and closed
    artifact = json.loads(next(report_root(gen.config).rglob("handoff.json")).read_text())
    assert artifact["error"] and any(not row["passed"] for row in artifact["checks"])


@pytest.mark.asyncio
@pytest.mark.parametrize("after_receipt", [False, True])
async def test_joint_clock_preserves_immediate_duplicate_proof_and_later_readback(tmp_path, monkeypatch, after_receipt):
    batches = _joint_batches()
    batches.insert(2 if after_receipt else 1, [(module.ECOSYSTEM_TIME_TOOL, {"new_time": "2026-07-20T15:00:00Z"})])
    gen, shared, base, *_ = _joint_generator(tmp_path, monkeypatch, batches, steps=6)
    report = await gen._operation(gen.audit_handoffs, shared, base)
    row = report["checks"][0]
    assert row["passed"]
    assert row["fresh_receipts"] == row["completed_receipts"] == 1
    clock = report["clock_controls"][0]
    assert all(clock["before_state_hashes"][name] != clock["after_state_hashes"][name] for name in shared["environments"])
    assert len([event for event in report["ledger"] if event["tool_name"] == module.ECOSYSTEM_TIME_TOOL]) == 2


@pytest.mark.asyncio
async def test_interleaved_native_receipts_get_immediate_probes_without_model_duplicate_calls(tmp_path, monkeypatch):
    batches = [
        [("producer_emit", {"quantity": 3}),
         ("recipient_prepare", lambda r: {"record_id": r["producer_emit"]["record_id"]})],
        [("recipient_receive", lambda r: r["producer_emit"]),
         ("producer_emit", {"quantity": 4}),
         ("recipient_prepare", lambda r: {"record_id": r["producer_emit"]["record_id"]})],
        [("recipient_receive", lambda r: r["producer_emit"]),
         ("recipient_lookup", {"business_id": "R1"}), ("recipient_lookup", {"business_id": "R2"})],
    ]
    gen, shared, base, *_ = _joint_generator(tmp_path, monkeypatch, batches)
    report = await gen._operation(gen.audit_handoffs, shared, base)
    row = report["checks"][0]
    assert row["passed"] and row["fresh_receipts"] == row["completed_receipts"] == 2
    probes = [e for e in report["ledger"] if e.get("duplicate_probe")]
    assert len(probes) == 2 and all(e["outcome"] == "rejected" for e in probes)


@pytest.mark.asyncio
@pytest.mark.parametrize("final,passes", [("Completed the audit.", True),
    ("<blocked>Correction path is impossible after payment.</blocked>", False)])
async def test_last_tool_round_gets_a_bounded_final_assessment(tmp_path, monkeypatch, final, passes):
    batches = _joint_batches()
    gen, shared, base, _, seen, *_ = _joint_generator(tmp_path, monkeypatch, batches,
        steps=len(batches), final=final)
    report = await gen._operation(gen.audit_handoffs, shared, base)
    assert report["rounds"] == len(batches) and len(seen) == len(batches) + 1
    assert report["finalized_after_budget"]
    assert (report["status"] == "passed") is passes
    assert not seen[-1].get("tool_schemas")
    if not passes:
        assert report["status"] == "blocked" and report["error"]


@pytest.mark.asyncio
async def test_joint_clock_rejects_an_invalid_target_without_writing_member_worlds(tmp_path, monkeypatch):
    batches = _joint_batches()[:2] + [[(module.ECOSYSTEM_TIME_TOOL, {"new_time": "2026-07-20T14:00:00Z"})]]
    gen, shared, base, *_ = _joint_generator(tmp_path, monkeypatch, batches, final="<blocked>Invalid clock target.</blocked>")
    report = await gen._operation(gen.audit_handoffs, shared, base)
    clock = report["clock_controls"][0]
    assert clock["before_state_hashes"] == clock["after_state_hashes"] and not clock["member_results"]
    assert not report["checks"][0]["passed"] and report["checks"][0]["completed_receipts"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["hook", "wrong_target", "invalid_argument"])
async def test_green_handoffs_cannot_hide_a_failed_native_clock(tmp_path, monkeypatch, failure):
    from tests.test_ecosystem_handoffs import NATIVE_SOURCE
    source = NATIVE_SOURCE + '''\n\ndef advance(state, new_time):
    state["current_time"] = new_time
    if TOOL_CLASS.__name__ == "Recipient":
        FAILURE
    return state
'''.replace("FAILURE", 'raise ValueError("native clock hook rejected")' if failure == "hook"
            else 'state["current_time"] = "2026-07-20T17:00:00Z"')
    target = "2026-07-20T14:00:00Z" if failure == "invalid_argument" else "2026-07-20T15:00:00Z"
    batches = _joint_batches() + [[(module.ECOSYSTEM_TIME_TOOL, {"new_time": target})]]
    gen, shared, base, *_ = _joint_generator(tmp_path, monkeypatch, batches, source=source)
    report = await gen._operation(gen.audit_handoffs, shared, base)
    assert report["clock_controls"][0]["before_state_hashes"] == report["clock_controls"][0]["after_state_hashes"]
    assert report["status"] == ("passed" if failure == "invalid_argument" else "defect"), report
    if failure != "invalid_argument":
        clock = report["clock_controls"][0]
        assert set(clock["member_results"]) == {"Producer", "Recipient"}
        assert json.loads(clock["member_results"]["Producer"])["success"] is True
        assert "could not advance" in report["error"]


def test_extension_context_preserves_source_bound_native_text_results(tmp_path):
    from tests.test_ecosystem_handoffs import native_library
    base, registry = native_library(tmp_path)
    gen = object.__new__(EcoGen)
    gen.config = SimpleNamespace(environment_config_path=base.environment_config_path)
    gen._env_config = lambda: base
    context = gen._extension_context({"environments": {name: "Owns records" for name in registry}}, list(registry))
    evidence = json.loads(context.split("\n", 1)[1])
    assert evidence["Producer"]["public_examples"]["producer_note"]["result"] == "Source operator ready"
    assert evidence["Producer"]["source_hash"] == registry["Producer"]["code_sha256"]
    assert evidence["Producer"]["default_world"]["rows"] == {}


def test_a_failed_clock_assessment_is_unassessed_instead_of_a_mismatch():
    def broken(_):
        raise RuntimeError("could not instantiate the candidate")
    with pytest.raises(RuntimeError, match="compatibility is unassessed"):
        EcoGen._initial_time_problem(SimpleNamespace(default_world=broken), "Existing", "2026-07-20T09:00:00-05:00")




@pytest.mark.asyncio
async def test_resume_does_not_admit_an_incompatible_existing_clock(gen, monkeypatch):
    monkeypatch.setattr(module, "ToolManager", lambda *_: SimpleNamespace(
        servers=["Existing"], default_world=lambda _: {"current_time": "2025-01-01T00:00:00Z"}, shutdown=lambda: None))
    shared = {**spec(), "initial_time": "2026-07-20T09:00:00-05:00"}
    with pytest.raises(RuntimeError, match="incompatible.*initial_time"):
        await gen.build_environments(shared)


@pytest.mark.asyncio
async def test_recovered_publication_cannot_bypass_initial_time_contract(gen, monkeypatch):
    gen.config.environment_config_path.write_text("{}")

    class InterruptedPublisher:
        def __init__(self, config):
            self.config = config

        async def gen(self, research_report=""):
            self.config.environment_config_path.write_text('{"Existing":{"path":"old.py"}}')
            raise RuntimeError("Log dump failed after publication")

    monkeypatch.setattr(module, "EnvGen", InterruptedPublisher)
    monkeypatch.setattr(module, "ToolManager", lambda *_: SimpleNamespace(
        servers=["Existing"], default_world=lambda _: {"current_time": "2025-01-01T00:00:00Z"}, shutdown=lambda: None))
    shared = {**spec(), "environments": {"Existing": "Owns enrollment."}, "initial_time": "2026-07-20T09:00:00-05:00"}
    with pytest.raises(RuntimeError, match="failed.*after retries"):
        await gen.build_environments(shared)
    report = json.loads(next(report_root(gen.config).rglob("build.json")).read_text())
    assert not report["environments"][0]["admitted"]
    assert "initial_time" in report["environments"][0]["attempts"][0]["error"]


@pytest.mark.asyncio
async def test_parallel_member_builds_share_the_parent_request_cap(gen, monkeypatch):
    from src.gen import Gen

    gen.config.max_concurrent_agent_runs = 2
    gen._request_gate = asyncio.Semaphore(2)
    gen.config.concurrency = 5
    gen._env_config().environment_config_path.write_text("{}")
    running = peak = 0

    async def run(*_args, **_kwargs):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.01)
        running -= 1
        return "done"

    class FakeEnvGen:
        def __init__(self, config):
            self.config = config
            self._request_gate = asyncio.Semaphore(100)

        async def gen(self, research_report=""):
            await Gen._run_agent_attempts(self, None, None)
            return self.config.expected_name

    monkeypatch.setattr("src.gen.Runner.run", run)
    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    await asyncio.gather(*(gen.build_environments({**spec(), "name": f"Eco{i}",
        "environments": {f"Member{i}{j}": "Work" for j in range(3)}}) for i in range(2)))
    assert peak == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["new", "extension"])
async def test_atomic_ecosystem_save_rejects_another_pending_member(gen, operation):
    name = "reserveddesk"
    old = {**spec(), "environments": {"Existing": "Owns enrollment."}}
    pending = {**spec(), "name": "Pending", "environments": {"ReservedDesk": "Other institution."}}
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": old, "Pending": pending})
    before = gen.config.ecosystem_config_path.read_bytes()
    if operation == "extension":
        proposed = {**old, "environments": {**old["environments"], name: "Conflicting institution."}}
        call = gen._save_extension(old, proposed)
    else:
        call = gen._save_new([{**spec(), "name": "Fresh", "environments": {name: "Conflicting institution."}}])
    with pytest.raises(ValueError, match="reserved by another ecosystem"):
        await call
    assert gen.config.ecosystem_config_path.read_bytes() == before


@pytest.mark.asyncio
async def test_reservations_keep_own_pending_members_and_allow_admitted_reuse(gen):
    old = spec()  # New is this ecosystem's unfinished member; Existing is admitted.
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": old})
    extended = {**old, "environments": {**old["environments"], "Another": "Additional work."}}
    await gen._save_extension(old, extended)
    assert load_ecosystems(gen.config.ecosystem_config_path)["Campus"] == extended
    await gen._save_new([{**spec(), "name": "Other", "environments": {"Existing": "Shared admitted capability."}}])
    assert set(load_ecosystems(gen.config.ecosystem_config_path)) == {"Campus", "Other"}


@pytest.mark.asyncio
async def test_evolution_uses_the_registry_selected_by_cli(tmp_path, monkeypatch):
    from scripts.gen import run_envgen
    monkeypatch.chdir(tmp_path)
    yaml = tmp_path / "env.yaml"
    yaml.write_text("{}")
    args = run_envgen.parser().parse_args([
        "--config", str(yaml), "--environment-config", str(tmp_path / "explicit.json")])
    config = run_envgen.build_config(args.mode, args.environment_guidance, args.config,
                                    environment_config_path=args.environment_config_path)
    observed = []
    def evolution(settings):
        observed.append(settings.environment_config_path)
        return SimpleNamespace(evolve=AsyncMock(return_value=SimpleNamespace(
            outcome="unchanged", to_dict=lambda: {"outcome": "unchanged"})))
    monkeypatch.setattr(run_envgen, "EnvGen", SimpleNamespace(for_evolution=evolution))
    assert await run_envgen.run_evolve([str(tmp_path / "task")], "dry_run", config) == 0
    assert observed == [tmp_path / "explicit.json"]

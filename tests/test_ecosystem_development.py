"""Offline ecosystem development: directed research, resumable admission, and private extensions."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock
import asyncio
import base64
import json
import logging

import pytest

from src.gen.artifacts import report_root
from src.gen.eco_gen import EcoGen, EcoGenConfig, EcoGenContext
from src.gen.eco_gen.registry import ecosystem_fingerprint, load_ecosystems, save_ecosystems, summarize_ecosystems, validate_ecosystem
from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenContext, EnvGenMode, EnvGenState, REPORT_SECTIONS
import src.gen.env_gen as env_module
from src.tools.environment_library import json_bytes, pending_receipt, sha256_bytes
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
                source = self.config.tool_folder / f"{result}.py"
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_text(f"# admitted {result}\n")
                registry[result] = {"path": str(source), "code_sha256": sha256_bytes(source.read_bytes())}
                sketch = self.config.sketch_folder / f"{result}.json"
                sketch.parent.mkdir(parents=True, exist_ok=True)
                sketch.write_text(json.dumps({"description": f"Owns {result} operations."}))
                admission = self.config.judge_folder / f"{result}.json"
                admission.parent.mkdir(parents=True, exist_ok=True)
                admission.write_text(json.dumps({"registered": True, "code_sha256": registry[result]["code_sha256"]}))
                path.write_text(json.dumps(registry))
            return result

    monkeypatch.setattr(module, "EnvGen", FakeEnvGen)
    return calls


@pytest.mark.asyncio
@pytest.mark.parametrize("prior_failure", [False, True])
async def test_builds_only_the_missing_member(gen, monkeypatch, prior_failure):
    shared = spec()
    existing = ["Existing"]
    if prior_failure:
        shared["environments"] = {"Existing": "Owns enrollment.", "First": "Owns decisions.", "New": "Owns payroll."}
        save_ecosystems(gen.config.ecosystem_config_path, {shared["name"]: shared})
        failed_calls = builds(gen, monkeypatch, ["First", None, None])
        with pytest.raises(RuntimeError, match="New"):
            await gen.build_environments(shared)
        assert len(failed_calls) == 3
        assert load_ecosystems(gen.config.ecosystem_config_path)[shared["name"]] == shared
        assert set(json.loads(gen.config.environment_config_path.read_text())) == {"Existing", "First"}
        existing.append("First")
        monkeypatch.setattr(module, "ToolManager", lambda _: SimpleNamespace(servers=existing, shutdown=lambda: None))
    calls = builds(gen, monkeypatch, ["New"])
    report = await gen.build_environments(shared)
    assert len(calls) == 1 and calls[0].expected_name == "New"
    assert report["existing"] == existing and report["environments"][0]["admitted"]
    assert set(json.loads(gen.config.environment_config_path.read_text())) == set(shared["environments"])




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
    from src.gen import GenContextManager
    proposed = {**spec(), "environments": {"New": "Owns payroll."},
        "workflow": "New records the payroll decision for an employee.",
        "facts": "Iowa; summer 2026; USD", "initial_time": "2026-07-20T14:00:00+00:00"}
    gen.context_manager = GenContextManager()
    gen.design_agent = SimpleNamespace(name="EcosystemDesignAgent")
    async def run_stage(agent, *, id, sub_id, build_prompt, **kwargs):
        gen.context_manager.remember_prompt_contract(id, sub_id, build_prompt())
        return {"ecosystem": proposed}
    gen._run_stage = AsyncMock(side_effect=run_stage)
    async def operation(method, *args, **kwargs):
        return await method(EcoGenContext("resume-design"), *args, **kwargs)
    gen._operation = operation
    calls = builds(gen, monkeypatch, [None, None])
    with pytest.raises(RuntimeError):
        await gen.gen()
    assert load_ecosystems(gen.config.ecosystem_config_path)["Campus"] == proposed
    assert len(calls) == 2
    calls = builds(gen, monkeypatch, ["New"])
    await gen.gen(name="Campus")
    assert gen._run_stage.await_count == 1 and len(calls) == 1
    assert "New" in json.loads(gen.config.environment_config_path.read_text())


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


def test_yaml_configuration_and_cli_mode_conflicts(tmp_path, monkeypatch):
    from scripts.gen.run_ecogen import load_settings, parser
    from scripts.gen.run_envgen import build_config, parser as env_parser
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "run.yaml"
    config.write_text(
        "eco_gen:\n  ecosystem_guidance: Config setting\n  max_env_retries: 2\n  enable_envs_extension: true\n"
        f"library:\n  environment_config_path: {tmp_path / 'yaml_registry.json'}\n"
        "env_gen:\n  environment_guidance: Config environment\n  mode: complex\n"
    )
    args = parser().parse_args(["--config", str(config)])
    loaded_eco = load_settings(args)
    assert loaded_eco.ecosystem_guidance == "Config setting"
    assert loaded_eco.max_env_retries == 2
    assert loaded_eco.enable_envs_extension is True
    config.write_text("eco_gen:\n  enable_envs_extension: false\n")
    assert load_settings(parser().parse_args(["--config", str(config)])).enable_envs_extension is False
    env_yaml = tmp_path / "env.yaml"
    env_yaml.write_text(f"environment_guidance: Config environment\nmode: complex\nenvironment_config_path: {tmp_path / 'yaml_registry.json'}\n")
    assert build_config(env_yaml).environment_config_path == tmp_path / "yaml_registry.json"
    assert build_config(env_yaml).environment_guidance == "Config environment"
    assert build_config(env_yaml, environment_guidance="").environment_guidance == ""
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
    eco_yaml = tmp_path / "run.yaml"
    eco_yaml.write_text(f"eco_gen:\n  env_gen_config_path: {custom}\n")
    settings = load_settings(parser().parse_args(["--config", str(eco_yaml)]))
    assert settings.environment_config_path == config.environment_config_path
    assert settings.ecosystem_config_path == config.ecosystem_config_path




@pytest.mark.parametrize("guidance", [None, [], "Read a repo", {"Unknown": "Read tools"},
    {"New": " "}, {"New": 1}])
def test_research_targets_reject_malformed_or_unknown_members(guidance):
    with pytest.raises(ValueError, match="research_guidance"):
        validate_ecosystem({**spec(), "research_guidance": guidance})




@pytest.mark.asyncio
async def test_build_keeps_member_targets_isolated_and_stable_across_retries(gen, monkeypatch):
    gen._env_config().research_guidance = "Use primary implementation sources."
    shared = {**spec(), "research_guidance": {
        "Existing": "Existing-only target", "New": "New-only AutomationBench target"}}
    calls = builds(gen, monkeypatch, [None, "New"])
    await gen.build_environments(shared)
    assert len(calls) == 2
    for config in calls:
        assert config.research_guidance == "Use primary implementation sources.\n\nNew-only AutomationBench target"
        assert "AutomationBench target" not in config.environment_guidance
    assert gen._env_config().research_guidance == "Use primary implementation sources."


@pytest.mark.asyncio
async def test_member_build_retries_share_the_self_test_allowance(gen, monkeypatch):
    budgets = []
    guidance = []

    class Attempt:
        def __init__(self, config):
            budgets.append(config.member_case_limit)
            guidance.append(config.environment_guidance)

        async def gen(self, research_report=""):
            self.member_cases_used = 1
            if len(budgets) == 1:
                self.failure_reason = "ended in state=code; last verdict: receipt lost requested_at"
                return None
            return "New"

    monkeypatch.setattr(module, "EnvGen", Attempt)
    row = await gen._build_member(spec(), {"name": "New", "attempts": []})
    assert row["admitted"] and budgets == [2, 1]
    assert "receipt lost requested_at" not in guidance[0] and "receipt lost requested_at" in guidance[1]


@pytest.mark.asyncio
async def test_match_preserves_saved_targets_instead_of_accepting_model_rewrites(gen):
    old = {**spec(), "environments": {"Existing": "Owns enrollment."},
           "research_guidance": {"Existing": "Keep this saved source."}}
    proposed = {**spec(), "research_guidance": {"New": "Model-invented target"}}
    gen.match_agent = SimpleNamespace(name="Match")
    gen._run_stage = AsyncMock(return_value={"match": {"matches": [proposed], "reason": "Same campus"}})
    result = await EcoGen.match.__wrapped__(gen, EcoGenContext("match"), "New", {"Campus": old})
    assert result["matches"][0]["research_guidance"] == old["research_guidance"]




@pytest.mark.parametrize("value", [[], 1, {}])
def test_envgen_validates_research_guidance(value, tmp_path):
    with pytest.raises(ValueError, match="research_guidance"):
        EnvGenConfig(log_folder=tmp_path, research_guidance=value)


@pytest.mark.asyncio
@pytest.mark.parametrize("offline", [False, True])
async def test_research_receives_targets_and_keeps_offline_provenance(tmp_path, monkeypatch, offline):
    config = EnvGenConfig(log_folder=tmp_path, environment_guidance="Build a sales operator workspace.",
                          research_guidance="Inspect AutomationBench Salesforce models and implementations.")
    env = EnvGen.__new__(EnvGen)
    env.config = config
    agent = SimpleNamespace(name="Research", clone=lambda **_: agent)
    env.research_agent = agent
    context = EnvGenContext(id="research", config=config)
    monkeypatch.setattr(env_module, "load_sketches_from_config", lambda *_: "No library")
    monkeypatch.setattr(env_module, "web_enabled", lambda: not offline)
    monkeypatch.setattr("src.gen.env_gen.instructions.web_enabled", lambda: not offline)
    report = "\n".join(f"## {heading}\nSource findings for this workflow." for heading in REPORT_SECTIONS[EnvGenMode.Real])

    async def run(_agent, **kwargs):
        prompt = kwargs["build_prompt"]()
        assert config.environment_guidance in prompt and config.research_guidance in prompt
        return {"research_report": report}

    env._run_stage = run
    assert await EnvGen.research.__wrapped__(env, context) == EnvGenState.Drafting
    assert context.offline_research is offline
    assert context.research_report == report


@pytest.fixture
def _saved_extension(gen, monkeypatch):
    gen.config.enable_envs_extension = True
    old = {
        "name": "Campus", "description": "A campus exchanges enrollment decisions.",
        "keywords": ["campus"], "facts": "Iowa; America/Chicago; summer 2026; USD",
        "initial_time": "2026-07-20T14:00:00+00:00",
        "environments": {"Existing": "Owns enrollment.", "Peer": "Owns decisions."},
        "workflow": "Existing confirms enrollment. Peer reviews the case under the same reference.",
        "research_guidance": {"Existing": "Keep this saved enrollment source."},
    }
    registry = gen.config.environment_config_path
    entries = {}
    for member in old["environments"]:
        path = registry.parent / f"{member}.py"
        path.write_text(f"# admitted {member}\n")
        entries[member] = {"path": str(path), "code_sha256": module.hashlib.sha256(path.read_bytes()).hexdigest()}
    hashes = {name: entry["code_sha256"] for name, entry in entries.items()}
    old["workflow_grade"] = {"passed": True, "contract_hash": ecosystem_fingerprint(old), "source_hashes": hashes}
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": old})
    registry.write_text(json.dumps(entries))
    gen._env_base = EnvGenConfig(environment_config_path=gen.config.environment_config_path,
        ecosystem_config_path=gen.config.ecosystem_config_path, tool_folder=gen.config.sketch_folder.parent / "tools",
        sketch_folder=gen.config.sketch_folder, judge_folder=gen.config.sketch_folder.parent / "judges",
        research_folder=gen.config.sketch_folder.parent / "research", log_folder=gen.config.log_folder / "environments")
    del gen._env_config
    (gen.config.sketch_folder / "Peer.json").write_text(json.dumps({"description": "Owns decisions."}))
    gen._admit = lambda: (["Existing", "Peer"], {})
    gen.design_agent = SimpleNamespace(name="Design")
    gen._run_stage = AsyncMock(return_value={"ecosystem": {"environments": {}}})
    monkeypatch.setattr(module, "ToolManager", lambda *_: SimpleNamespace(
        servers=["Existing", "Peer"], shutdown=lambda: None,
        default_world=lambda _: {"current_time": old["initial_time"]},
        filter_tools=lambda names: [{"function": {"name": tool}} for tool in (
            "existing_export_record", "peer_import_record", "existing_receive_result")],
    ))

    async def operation(method, *args, **kwargs):
        assert method == gen.design
        return await EcoGen.design.__wrapped__(gen, EcoGenContext("extension", gen.config), *args, **kwargs)

    gen._operation = operation
    return old




@pytest.mark.asyncio
async def test_enabled_flag_keeps_new_ecosystem_design_when_name_is_unsaved(gen):
    gen.config.enable_envs_extension = True
    proposed = {
        "name": "Fresh", "description": "A new campus service.", "keywords": ["campus"],
        "facts": "Iowa; America/Chicago; summer 2026; USD", "initial_time": "2026-07-20T14:00:00+00:00",
        "environments": {"New": "Owns new requests."}, "workflow": "New registers the incoming request.",
    }
    gen.design_agent = SimpleNamespace(name="Design")
    gen._run_stage = AsyncMock(return_value={"ecosystem": proposed})

    async def operation(method, *args, **kwargs):
        return await EcoGen.design.__wrapped__(gen, EcoGenContext("fresh"), *args, **kwargs)

    gen._operation = operation
    gen.build_environments = AsyncMock()
    assert await gen.gen(name="Fresh") == proposed
    assert load_ecosystems(gen.config.ecosystem_config_path)["Fresh"] == proposed






@pytest.mark.asyncio
async def test_workflow_extension_publishes_guide_and_requires_new_grade(gen, _saved_extension, monkeypatch):
    old = deepcopy(_saved_extension)
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": old})
    document = gen.config.interface_folder / "Campus.md"
    document.parent.mkdir(parents=True, exist_ok=True)
    document.write_text(old["workflow"] + "\n")
    hashes = old["workflow_grade"]["source_hashes"]
    assert "Campus" in gen._usable({"Campus": old}, list(hashes))

    expanded = deepcopy(old)
    expanded.pop("workflow_grade")
    expanded["workflow"] += "\n\nNew uses the decision from Peer to issue an enrollment letter."
    expanded["environments"]["New"] = "Issues letters for approved enrollments."
    expanded["facts"] += "\n\nLetters are issued by the registrar."
    expanded["research_guidance"]["New"] = "Use the public registrar letter policy."
    gen._run_stage.return_value = {"ecosystem": {
        "environments": {"New": expanded["environments"]["New"]},
        "workflow": "New uses the decision from Peer to issue an enrollment letter.",
        "facts": "Letters are issued by the registrar.",
        "research_guidance": {"New": expanded["research_guidance"]["New"]},
    }}
    calls = builds(gen, monkeypatch, ["New"])
    assert await gen.gen(name="Campus") == expanded
    registry = load_ecosystems(gen.config.ecosystem_config_path)
    assert registry["Campus"] == expanded
    assert document.read_text().strip() == expanded["workflow"]
    assert [c.expected_name for c in calls] == ["New"] and expanded["workflow"] in calls[0].environment_guidance
    assert "Campus" not in gen._usable(registry, list(expanded["environments"]))
    assert _saved_extension == old


@pytest.mark.asyncio
async def test_empty_extension_preserves_saved_core_and_grade(gen, _saved_extension):
    old = deepcopy(_saved_extension)
    before = gen.config.ecosystem_config_path.read_bytes()
    result = await gen.gen(name="Campus")
    assert result == old
    assert gen.config.ecosystem_config_path.read_bytes() == before
    assert "Campus" in gen._usable({"Campus": result}, list(old["environments"]))


@pytest.mark.asyncio
@pytest.mark.parametrize("packet", [
    {"name": "Changed", "environments": {}},
    {"environments": {"Existing": "Changed responsibility"}, "workflow": "Existing changes."},
    {"environments": {}, "facts": "New time zone"},
    {"environments": {"New": "Issues letters"}},
    {"environments": {"New": "Issues letters"}, "workflow": "New issues letters.",
     "research_guidance": {"Existing": "Changed source"}},
    {"environments": {}, "workflow_grade": {"passed": True}},
])
async def test_extension_rejects_core_rewrites_without_publication(gen, _saved_extension, packet):
    before = gen.config.ecosystem_config_path.read_bytes()
    gen._run_stage.return_value = {"ecosystem": packet}
    with pytest.raises(AssertionError):
        await gen.gen(name="Campus")
    assert gen.config.ecosystem_config_path.read_bytes() == before


@pytest.mark.asyncio
async def test_extension_member_cap_counts_saved_and_new_members(gen, _saved_extension):
    gen.config.max_ecosystem_envs = len(_saved_extension["environments"])
    before = gen.config.ecosystem_config_path.read_bytes()
    gen._run_stage.return_value = {"ecosystem": {
        "environments": {"New": "Issues letters"}, "workflow": "New issues letters from Peer decisions.",
    }}
    with pytest.raises(AssertionError, match="member cap"):
        await gen.gen(name="Campus")
    assert gen.config.ecosystem_config_path.read_bytes() == before










@pytest.mark.asyncio
async def test_broken_existing_members_block_extension_before_model_work(gen, _saved_extension):
    gen._admit = lambda: (["Existing"], {"Peer": "Missing capability sketch"})
    with pytest.raises(RuntimeError, match="incompatible registered members"):
        await gen.gen(name="Campus")
    gen._run_stage.assert_not_awaited()
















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
@pytest.mark.parametrize("missing", [None, "facts", "initial_time", "workflow"])
async def test_fresh_design_requires_shared_setting_without_rejecting_legacy_registries(tmp_path, missing):
    generator = EcoGen.__new__(EcoGen)
    generator.config = EcoGenConfig(log_folder=tmp_path / "logs")
    generator._catalog = lambda names: str(names)
    generator.design_agent = SimpleNamespace(name="Design")
    candidate = _spec("Enrollment", "Payroll", facts="Iowa City; America/Chicago; autumn 2026; USD")
    candidate["workflow"] = "Enrollment issues an employee record. Payroll uses its business reference to open payroll."
    if missing:
        candidate.pop(missing)
    generator._run_stage = AsyncMock(return_value={"ecosystem": candidate})
    registry = {"Legacy": {**_spec("Records"), "name": "Legacy"}}
    call = EcoGen.design.__wrapped__(generator, EcoGenContext("test"), registry, [])
    if missing:
        with pytest.raises((AssertionError, ValueError), match=missing):
            await call
    else:
        assert await call == candidate


@pytest.mark.asyncio
async def test_hpc4_named_design_accepts_inline_workflow_without_section_tool(gen):
    from agents import Agent

    gen.config.model, gen.config.api_mode = "deepseek-hpc4", "chat_completions"
    gen.design_agent = Agent(name="EcosystemDesignAgent", instructions="Design a workflow.")
    candidate = _spec("Enrollment", "Payroll", facts="Iowa City, USD, fall 2026")
    candidate["workflow"] = "Enrollment confirms the employee identity. Payroll uses it to open a payroll record."
    gen._save_new = AsyncMock()

    async def stage(agent, **kwargs):
        assert "save_ecosystem_section" not in {tool.name for tool in agent.tools}
        return {"ecosystem": candidate}

    gen._run_stage = stage
    context = EcoGenContext("named-workflow", gen.config)
    assert await EcoGen.design.__wrapped__(gen, context, {}, [], candidate["name"], save_new=True) == candidate
    gen._save_new.assert_awaited_once_with([candidate])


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
                "workflow": "An operator follows an application through " + ", then ".join(members) + "."}
               if facts else {}),
            "environments": {m: f"{m} work" for m in members}}


def test_large_catalog_is_bounded_and_summarizes_older_domains_without_mutation():
    registry = {
        f"Setting{i}": {
            **_domain_spec(f"Setting{i}", ["A", "B"]), "description": f"District {i}. " + "details " * 100,
            "keywords": ["earlier shared domain" if i < 500 else "later shared domain", f"topic{i}"],
        }
        for i in range(1_000)
    }
    original = json.dumps(registry)
    summary = summarize_ecosystems(registry)
    assert len(summary) <= 12_000
    assert json.dumps(registry) == original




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




@pytest.mark.parametrize("workflow,accepted", [
    ("Intake issues an applicant reference; Payroll opens a pay record against that reference.", True),
    ("Payroll processes an application independently.", False),
])
def test_new_workflow_design_accounts_for_each_member(tmp_path, workflow, accepted):
    generator = _ecogen(tmp_path)
    proposed = _domain_spec("NewCore", ["Intake", "Payroll"], facts="Iowa; America/Chicago; summer 2026; USD")
    proposed["workflow"] = workflow
    generator.design_agent = SimpleNamespace(name="EcosystemDesignAgent")
    generator._run_stage = AsyncMock(return_value={"ecosystem": proposed})
    call = EcoGen.design.__wrapped__(generator, SimpleNamespace(id="design"), {}, [])
    if accepted:
        assert asyncio.run(call) == proposed
    else:
        with pytest.raises((ValueError, AssertionError), match="Intake"):
            asyncio.run(call)




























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
async def test_atomic_new_ecosystem_save_rejects_another_pending_member(gen):
    name = "reserveddesk"
    old = {**spec(), "environments": {"Existing": "Owns enrollment."}}
    pending = {**spec(), "name": "Pending", "environments": {"ReservedDesk": "Other institution."}}
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": old, "Pending": pending})
    before = gen.config.ecosystem_config_path.read_bytes()
    call = gen._save_new([{**spec(), "name": "Fresh", "environments": {name: "Conflicting institution."}}])
    with pytest.raises(ValueError, match="reserved by another ecosystem"):
        await call
    assert gen.config.ecosystem_config_path.read_bytes() == before


@pytest.mark.asyncio
async def test_new_design_reservations_allow_admitted_member_reuse(gen):
    old = spec()  # New is this ecosystem's unfinished member; Existing is admitted.
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": old})
    await gen._save_new([{**spec(), "name": "Other", "environments": {"Existing": "Shared admitted capability."}}])
    assert set(load_ecosystems(gen.config.ecosystem_config_path)) == {"Campus", "Other"}


@pytest.mark.asyncio
@pytest.mark.parametrize("extension", [False, True])
async def test_workflow_document_failure_rolls_back_the_shared_brief(gen, monkeypatch, extension):
    import src.tools.environment_library as library

    original = {**spec(), "workflow": "# Campus\nExisting works with New on payroll."}
    document = gen.config.interface_folder / "Campus.md"
    registry_path = gen.config.ecosystem_config_path
    if extension:
        save_ecosystems(registry_path, {"Campus": original})
        document.parent.mkdir(parents=True, exist_ok=True)
        document.write_text(original["workflow"] + "\n")
    before = registry_path.read_bytes() if registry_path.is_file() else None
    before_document = document.read_bytes() if document.is_file() else None
    environment_before = gen.config.environment_config_path.read_bytes()
    real_atomic = library.atomic_bytes

    def fail_document(path, value):
        if path == document.resolve() and not getattr(fail_document, "failed", False):
            fail_document.failed = True
            raise OSError("injected workflow write failure")
        return real_atomic(path, value)

    monkeypatch.setattr(library, "atomic_bytes", fail_document)
    changed = {**original, "workflow": original["workflow"] + "\nNew publishes the payroll outcome."}
    with pytest.raises(OSError, match="injected workflow write failure"):
        if extension:
            await gen._save_extension(changed, original)
        else:
            await gen._save_new([changed])
    assert (registry_path.read_bytes() if registry_path.is_file() else None) == before
    assert (document.read_bytes() if document.is_file() else None) == before_document
    assert gen.config.environment_config_path.read_bytes() == environment_before
    assert not pending_receipt(gen._env_config().tool_folder).exists()









@pytest.mark.asyncio
@pytest.mark.parametrize("collision", ["member", "ecosystem"])
async def test_new_design_corrects_late_reservations_within_existing_budget(gen, collision):
    from src.gen import GenContextManager
    gen.context_manager = GenContextManager()
    gen.config.output_max_retries = 1
    gen.design_agent = SimpleNamespace(name="EcosystemDesignAgent")
    attempts = []
    proposed = {"name": "Fresh", "description": "A new care setting.", "keywords": ["care"],
        "facts": "Iowa; summer 2026; USD", "initial_time": "2026-07-20T14:00:00+00:00",
        "environments": {"CareDesk": "Owns new care requests."}, "workflow": "CareDesk records a care request."}

    async def run_stage(agent, *, id, sub_id, build_prompt, **kwargs):
        gen.context_manager.remember_prompt_contract(id, sub_id, build_prompt())
        attempts.append(id)
        if len(attempts) == 1:
            competing = {"name": "Fresh" if collision == "ecosystem" else "WillowCo",
                "description": "Concurrent owner.", "keywords": ["willow"],
                "environments": {"caredesk": "Reserved care operations."}}
            save_ecosystems(gen.config.ecosystem_config_path, {competing["name"]: competing})
            return {"ecosystem": proposed}
        return {"ecosystem": {**proposed, "name": "Corrected", "environments": {"NewCareDesk": "Owns new requests."},
                              "workflow": "NewCareDesk records the request."}}

    gen._run_stage = run_stage
    async def operation(method, *args, **kwargs):
        return await method(EcoGenContext("reservation-race"), *args, **kwargs)
    gen._operation = operation
    gen.build_environments = AsyncMock()
    result = await gen.gen()
    current = load_ecosystems(gen.config.ecosystem_config_path)
    assert len(attempts) == 2 and len(set(attempts)) == 1
    assert current[result["name"]]["environments"] == {"NewCareDesk": "Owns new requests."}
    assert current["Fresh" if collision == "ecosystem" else "WillowCo"]["environments"] == {"caredesk": "Reserved care operations."}





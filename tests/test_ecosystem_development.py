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
from src.gen.eco_gen.registry import handoff_fingerprint, load_ecosystems, save_ecosystems, summarize_ecosystems, validate_ecosystem
from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenContext, EnvGenMode, EnvGenState, REPORT_SECTIONS
from src.gen.env_gen.instructions import get_draft_agent_instructions
import src.gen.env_gen as env_module
from src.gen.env_gen.library import json_bytes, pending_receipt, sha256_bytes
import src.gen.eco_gen as module
from tests.test_ecosystem_handoffs import with_design_cases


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




@pytest.mark.parametrize("guidance", [None, [], "Read a repo", {"Unknown": "Read tools"},
    {"New": " "}, {"New": 1}])
def test_research_targets_reject_malformed_or_unknown_members(guidance):
    with pytest.raises(ValueError, match="research_guidance"):
        validate_ecosystem({**spec(), "research_guidance": guidance})


def test_research_targets_roundtrip_without_changing_business_receipt(tmp_path):
    original = spec()
    directed = validate_ecosystem({**original, "research_guidance": {"New": "  Read source and tests.  "}})
    assert directed["research_guidance"] == {"New": "Read source and tests."}
    assert handoff_fingerprint(original) == handoff_fingerprint(directed)
    path = tmp_path / "ecosystems.json"
    save_ecosystems(path, {directed["name"]: directed})
    assert load_ecosystems(path)[directed["name"]] == directed
    assert "research_guidance" not in validate_ecosystem(original)
    assert "research_guidance" not in validate_ecosystem({**original, "research_guidance": {}})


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
        assert "Existing-only" not in config.research_guidance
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


def test_extension_restores_omitted_saved_targets_and_rejects_rewrites():
    old = {**spec(), "environments": {"Existing": "Owns enrollment."},
           "research_guidance": {"Existing": "Saved target"}}
    proposed = {**spec(), "handoffs": [{"producer": "New", "recipient": "Existing"}],
                "research_guidance": {"New": "New target"}}
    result = EcoGen._extension_spec(old, deepcopy(proposed))
    assert result["research_guidance"] == {"Existing": "Saved target", "New": "New target"}
    proposed["research_guidance"]["Existing"] = "Rewrite"
    with pytest.raises(AssertionError, match="research_guidance"):
        EcoGen._extension_spec(old, proposed)


@pytest.mark.parametrize("value", [[], 1, {}])
def test_envgen_validates_research_guidance(value, tmp_path):
    with pytest.raises(ValueError, match="research_guidance"):
        EnvGenConfig(log_folder=tmp_path, research_guidance=value)


@pytest.mark.asyncio
@pytest.mark.parametrize("offline", [False, True])
async def test_research_receives_targets_without_promoting_them_to_draft_contract(tmp_path, monkeypatch, offline):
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
    draft = get_draft_agent_instructions(SimpleNamespace(context=context), agent)
    assert config.research_guidance not in draft


@pytest.fixture
def _saved_extension(gen, monkeypatch):
    old = {
        "name": "Campus", "description": "A campus exchanges enrollment decisions.",
        "keywords": ["campus"], "facts": "Iowa; America/Chicago; summer 2026; USD",
        "initial_time": "2026-07-20T14:00:00+00:00",
        "environments": {"Existing": "Owns enrollment.", "Peer": "Owns decisions."},
        "handoffs": [{"producer": "Existing", "recipient": "Peer", "produce_tool": "export_record",
                      "receive_tool": "import_record", "payload_path": [], "payload": {"id": "E1", "version": 1}}],
    }
    registry = gen.config.environment_config_path
    entries = {}
    for member in old["environments"]:
        path = registry.parent / f"{member}.py"
        path.write_text(f"# admitted {member}\n")
        entries[member] = {"path": str(path), "code_sha256": module.hashlib.sha256(path.read_bytes()).hexdigest()}
    hashes = {name: entry["code_sha256"] for name, entry in entries.items()}
    old["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(old), "source_hashes": hashes}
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
    gen._run_stage = AsyncMock(return_value={"ecosystem": old})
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


def _extension_candidate(old):
    proposed = deepcopy(old)
    proposed.pop("handoff_validation", None)
    proposed["environments"]["New"] = "Owns the downstream review and sends its result."
    proposed["facts"] += "\n\nReview results use the enrollment business ID."
    proposed["handoffs"].append({
        "producer": "New", "recipient": "Existing", "produce_tool": "export_result",
        "receive_tool": "receive_result", "payload_path": ["result"],
        "payload": {"id": "E1", "decision": "APPROVED"},
    })
    return with_design_cases(proposed, proposed["handoffs"][-1:])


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
async def test_declined_extension_keeps_saved_contract_and_receipt(gen, _saved_extension):
    before = gen.config.ecosystem_config_path.read_bytes()
    # Models cannot replace a controller receipt, even when declining the extension.
    output = deepcopy(_saved_extension)
    output["handoff_validation"]["source_hashes"] = {}
    gen._run_stage.return_value = {"ecosystem": output}
    gen.build_environments = AsyncMock()
    assert await gen.gen(name="Campus") == _saved_extension
    assert gen.config.ecosystem_config_path.read_bytes() == before
    gen.build_environments.assert_awaited_once_with(_saved_extension)


@pytest.mark.asyncio
async def test_extension_publishes_expanded_scope_only_after_complete_native_proof(gen, _saved_extension, monkeypatch):
    proposed = _extension_candidate(_saved_extension)
    gen._run_stage.return_value = {"ecosystem": proposed}
    calls = builds(gen, monkeypatch, ["New"])
    design = gen._operation
    audits = []

    async def operation(method, *args, **kwargs):
        if method == gen.design:
            return await design(method, *args, **kwargs)
        assert method == gen.audit_handoffs
        brief, frozen = args
        assert load_ecosystems(gen.config.ecosystem_config_path)["Campus"] == _saved_extension
        assert set(json.loads(gen.config.environment_config_path.read_text())) == set(_saved_extension["environments"])
        if "regression_cases" not in kwargs:
            audits.append(brief["handoffs"])
        entries = json.loads(frozen.environment_config_path.read_text())
        return _extension_audit(brief, {name: entry["code_sha256"] for name, entry in entries.items()}, kwargs["report_path"])

    gen._operation = operation
    assert await gen.gen(name="Campus") == proposed
    assert len(calls) == 1 and calls[0].expected_name == "New"
    assert calls[0].expected_initial_time == _saved_extension["initial_time"]
    assert calls[0].handoff_contracts == (proposed["handoffs"][-1],)
    assert _saved_extension["facts"] in calls[0].environment_guidance
    assert audits == [proposed["handoffs"]]
    persisted = load_ecosystems(gen.config.ecosystem_config_path)["Campus"]
    assert persisted["handoff_validation"]["passed"] is True
    assert persisted["handoff_validation"]["contract_hash"] == handoff_fingerprint(proposed)
    assert persisted["handoff_validation"]["contract_hash"] != _saved_extension["handoff_validation"]["contract_hash"]
    assert set(json.loads(gen.config.environment_config_path.read_text())) == {"Existing", "Peer", "New"}
    new_entry = json.loads(gen.config.environment_config_path.read_text())["New"]
    assert "repair_operation" not in new_entry
    assert not (gen._env_base.tool_folder.parent / "evolution/New.json").exists()


@pytest.mark.asyncio
async def test_workflow_extension_publishes_guide_and_requires_new_grade(gen, _saved_extension, monkeypatch):
    old = deepcopy(_saved_extension)
    old.pop("handoffs")
    old["workflow"] = "Existing confirms enrollment. Peer reviews the case under the same reference."
    hashes = old.pop("handoff_validation")["source_hashes"]
    old["workflow_grade"] = {"passed": True, "contract_hash": handoff_fingerprint(old), "source_hashes": hashes}
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": old})
    document = gen.config.interface_folder / "Campus.md"
    document.parent.mkdir(parents=True, exist_ok=True)
    document.write_text(old["workflow"] + "\n")
    assert "Campus" in gen._usable({"Campus": old}, list(hashes))

    expanded = deepcopy(old)
    expanded.pop("workflow_grade")
    expanded["workflow"] += "\n\nNew uses the decision from Peer to issue an enrollment letter."
    expanded["environments"]["New"] = "Issues letters for approved enrollments."
    gen._run_stage.return_value = {"ecosystem": {**expanded, "workflow_grade": old["workflow_grade"]}}
    calls = builds(gen, monkeypatch, ["New"])
    assert await gen.gen(name="Campus") == expanded
    registry = load_ecosystems(gen.config.ecosystem_config_path)
    assert registry["Campus"] == expanded
    assert document.read_text().strip() == expanded["workflow"]
    assert [c.expected_name for c in calls] == ["New"] and expanded["workflow"] in calls[0].environment_guidance
    assert "Campus" not in gen._usable(registry, list(expanded["environments"]))


@pytest.mark.asyncio
async def test_failed_extension_preserves_verified_original_and_candidate_artifacts(gen, _saved_extension, monkeypatch):
    proposed = _extension_candidate(_saved_extension)
    gen._run_stage.return_value = {"ecosystem": proposed}
    before = gen.config.ecosystem_config_path.read_bytes()
    calls = builds(gen, monkeypatch, [None, None])
    with pytest.raises(RuntimeError, match="after retries"):
        await gen.gen(name="Campus")
    assert len(calls) == 2
    assert gen.config.ecosystem_config_path.read_bytes() == before
    from src.gen.artifacts import report_root
    candidate = json.loads(next(report_root(gen.config).rglob("spec.json")).read_text())
    assert candidate["environments"] == proposed["environments"]
    assert "New" not in load_ecosystems(gen.config.ecosystem_config_path)["Campus"]["environments"]
    gen.config.enable_envs_extension = False
    gen.build_environments = AsyncMock()
    assert await gen.gen(name="Campus") == _saved_extension
    assert gen._run_stage.await_count == 1
    gen.build_environments.assert_awaited_once_with(_saved_extension)


@pytest.mark.asyncio
@pytest.mark.parametrize("change, message", [
    ("name", "saved ecosystem name"), ("role", "member and responsibility"),
    ("facts", "facts verbatim"), ("clock", "initial_time unchanged"),
    ("wire", "handoff unchanged"), ("wire_type", "handoff unchanged"),
    ("disconnected", "one connected workflow"), ("invented_tool", "does not expose"),
    ("member_cap", "exceeds member cap"),
])
async def test_invalid_extensions_never_change_the_saved_registry(gen, _saved_extension, change, message):
    proposed = _extension_candidate(_saved_extension)
    if change == "name":
        proposed["name"] = "Other"
    elif change == "role":
        proposed["environments"]["Existing"] = "Changed ownership."
    elif change == "facts":
        proposed["facts"] = "New city; Europe/Paris; 2027; EUR"
    elif change == "clock":
        proposed["initial_time"] = "2027-01-01T00:00:00+00:00"
    elif change == "wire":
        proposed["handoffs"][0]["payload_path"] = ["rewritten"]
    elif change == "wire_type":
        proposed["handoffs"][0]["payload"]["version"] = True
    elif change == "disconnected":
        proposed["handoffs"].pop()
        proposed.pop("acceptance_cases")
    elif change == "invented_tool":
        proposed["handoffs"][-1]["receive_tool"] = "invented_receiver"
        with_design_cases(proposed, proposed["handoffs"][-1:])
    else:
        gen.config.max_ecosystem_envs = 2
    before = gen.config.ecosystem_config_path.read_bytes()
    gen._run_stage.return_value = {"ecosystem": proposed}
    with pytest.raises(AssertionError, match=message):
        await gen.gen(name="Campus")
    assert gen.config.ecosystem_config_path.read_bytes() == before


@pytest.mark.asyncio
async def test_extension_keeps_its_own_pending_members_but_refuses_other_reservations(gen, _saved_extension):
    pending = {**_saved_extension, "environments": {**_saved_extension["environments"], "Pending": "Owns pending work."}}
    pending.pop("handoff_validation")
    proposed = _extension_candidate(pending)
    gen._run_stage.return_value = {"ecosystem": proposed}
    result = await EcoGen.design.__wrapped__(
        gen, EcoGenContext("design"), {"Campus": pending}, ["Existing", "Peer"],
        "Campus", ["Pending"], existing=pending)
    assert "Pending" in result["environments"]
    with pytest.raises(AssertionError, match="unavailable or reserved"):
        await EcoGen.design.__wrapped__(
            gen, EcoGenContext("design"), {"Campus": pending}, ["Existing", "Peer"],
            "Campus", ["Pending", "New"], existing=pending)




@pytest.mark.asyncio
async def test_broken_existing_members_block_extension_before_model_work(gen, _saved_extension):
    gen._admit = lambda: (["Existing"], {"Peer": "Missing capability sketch"})
    with pytest.raises(RuntimeError, match="incompatible registered members"):
        await gen.gen(name="Campus")
    gen._run_stage.assert_not_awaited()




@pytest.mark.asyncio
@pytest.mark.parametrize("keys,path,accepted", [
    (["id", "version", "status"], [], True),
    (["id", "version"], [], False),
    (["id", "version", "status"], ["invented_envelope"], False),
])
async def test_reused_producer_wire_is_checked_before_construction(gen, _saved_extension, monkeypatch, keys, path, accepted):
    actual = {"id": "E1", "version": 1, "status": "SUBMITTED"}
    monkeypatch.setattr(module, "_admitted_ledger", lambda *_: ([{
        "tool_name": "existing_export_record", "outcome": "success", "arguments": {"id": "E1"},
        "result": json.dumps(actual),
    }], "a" * 64))
    proposed = _extension_candidate(_saved_extension)
    proposed["handoffs"][-1] = {
        "producer": "Existing", "recipient": "New", "produce_tool": "export_record",
        "receive_tool": "import_record", "payload_path": path,
        "payload": {key: actual[key] for key in keys},
    }
    with_design_cases(proposed, proposed["handoffs"][-1:])
    gen._run_stage.return_value = {"ecosystem": proposed}
    gen.build_environments = AsyncMock()
    before = gen.config.ecosystem_config_path.read_bytes()
    if accepted:
        assert await gen.gen(name="Campus") == proposed
        gen.build_environments.assert_awaited_once_with(proposed, original=_saved_extension, reserved_members=["New"])
    else:
        from src.utils.decorator import ModelOutputValidationError
        with pytest.raises(ModelOutputValidationError, match="admitted producer evidence"):
            await gen.gen(name="Campus")
        assert gen.config.ecosystem_config_path.read_bytes() == before
        gen.build_environments.assert_not_awaited()


def _extension_audit(spec, hashes, artifact):
    return {"ecosystem": spec["name"], "status": "passed", "error": None,
            **({"regressions": [{"id": c["id"], "passed": True} for c in spec["acceptance_cases"]]}
               if artifact.name == "regressions.json" else {}),
            "contract_hash": handoff_fingerprint(spec), "source_hashes": hashes, "ledger": [], "artifact": str(artifact),
            "checks": [{"producer": edge["producer"], "recipient": edge["recipient"],
                        "produce_tool": f"{edge['producer'].lower()}_{edge['produce_tool']}",
                        "receive_tool": f"{edge['recipient'].lower()}_{edge['receive_tool']}",
                        "passed": True, "required_receipts": 1, "fresh_receipts": 1, "completed_receipts": 1,
                        "pending_receipts": [], "errors": []} for edge in spec["handoffs"]]}


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["incomplete", "partial", "defect"])
async def test_native_extension_failure_never_overwrites_original_receipt(gen, _saved_extension, monkeypatch, failure):
    proposed = _extension_candidate(_saved_extension)
    gen._run_stage.return_value = {"ecosystem": proposed}
    builds(gen, monkeypatch, ["New"])
    design = gen._operation
    before = gen.config.ecosystem_config_path.read_bytes()
    async def operation(method, *args, **kwargs):
        if method == gen.design:
            return await design(method, *args, **kwargs)
        brief, frozen = args
        entries = json.loads(frozen.environment_config_path.read_text())
        audit = _extension_audit(brief, {name: entry["code_sha256"] for name, entry in entries.items()}, kwargs["report_path"])
        if failure == "partial":
            audit["checks"].pop()
        else:
            audit.update(status=failure, error="Retained candidate audit failure")
        return audit
    gen._operation = operation
    with pytest.raises(module.HandoffValidationError):
        await gen.gen(name="Campus")
    assert gen.config.ecosystem_config_path.read_bytes() == before
    from src.gen.artifacts import report_root
    artifact = json.loads(next(report_root(gen.config).rglob("handoff.json")).read_text())
    assert artifact["status"] == ("passed" if failure == "partial" else failure)
    assert set(json.loads(gen.config.environment_config_path.read_text())) == {"Existing", "Peer"}


@pytest.mark.asyncio
@pytest.mark.parametrize("concurrent", ["brief", "reservation"])
async def test_stale_extension_cannot_overwrite_concurrent_brief_or_reservations(gen, _saved_extension, monkeypatch, concurrent):
    proposed = _extension_candidate(_saved_extension)
    gen._run_stage.return_value = {"ecosystem": proposed}
    builds(gen, monkeypatch, ["New"])
    design = gen._operation
    retained = {}
    async def operation(method, *args, **kwargs):
        if method == gen.design:
            result = await design(method, *args, **kwargs)
            if concurrent == "brief":
                changed = deepcopy(_saved_extension); changed["description"] = "Concurrent new description."
                save_ecosystems(gen.config.ecosystem_config_path, {"Campus": changed})
                retained.update(load_ecosystems(gen.config.ecosystem_config_path))
            return result
        brief, frozen = args
        latest = load_ecosystems(gen.config.ecosystem_config_path)
        latest["Other"] = {"name": "Other", "description": "Another setting.", "keywords": ["other"],
                           "environments": {"new": "Concurrent reserved member."}}
        save_ecosystems(gen.config.ecosystem_config_path, latest)
        retained.update(load_ecosystems(gen.config.ecosystem_config_path))
        entries = json.loads(frozen.environment_config_path.read_text())
        return _extension_audit(brief, {name: entry["code_sha256"] for name, entry in entries.items()}, kwargs["report_path"])
    gen._operation = operation
    with pytest.raises(RuntimeError, match="stale_snapshot"):
        await gen.gen(name="Campus")
    assert load_ecosystems(gen.config.ecosystem_config_path) == retained
    assert set(json.loads(gen.config.environment_config_path.read_text())) == {"Existing", "Peer"}


@pytest.mark.asyncio
async def test_expansion_cannot_mask_an_unresolved_original_workflow_blocker(gen, _saved_extension, monkeypatch):
    from src.gen.artifacts import operation_folder
    old_artifact = operation_folder(gen.config, "ecosystem", "Campus", "historical") / "handoff.json"
    module.write_ecosystem_json(old_artifact, {"ecosystem": "Campus", "status": "blocked",
        "contract_hash": handoff_fingerprint(_saved_extension), "source_hashes": _saved_extension["handoff_validation"]["source_hashes"],
        "error": "Auditor reported a blocked workflow: Existing correction path needs proof."})
    gen._run_stage.return_value = {"ecosystem": _extension_candidate(_saved_extension)}
    builds(gen, monkeypatch, ["New"])
    design = gen._operation
    async def operation(method, *args, **kwargs):
        if method == gen.design:
            return await design(method, *args, **kwargs)
        brief, frozen = args
        entries = json.loads(frozen.environment_config_path.read_text())
        return _extension_audit(brief, {name: entry["code_sha256"] for name, entry in entries.items()}, kwargs["report_path"])
    gen._operation = operation
    before = gen.config.ecosystem_config_path.read_bytes()
    with pytest.raises(module.HandoffValidationError):
        await gen.gen(name="Campus")
    assert gen.config.ecosystem_config_path.read_bytes() == before
    reports = [json.loads(path.read_text()) for path in old_artifact.parent.parent.rglob("handoff.json")]
    candidate = next(report for report in reports if report.get("known_blockers"))
    assert candidate["status"] == "incomplete"
    assert candidate["known_blockers"][0]["artifact"] == str(old_artifact)


@pytest.mark.asyncio
@pytest.mark.parametrize("scope, violation", [
    ("new", "atomic"), ("original", "atomic"), ("original", "readback"), ("original", "state")])
async def test_extension_failure_invalidates_only_confirmed_original_scope_defects(gen, _saved_extension, monkeypatch, scope, violation):
    from src.gen.artifacts import report_root
    proposed = _extension_candidate(_saved_extension)
    gen._run_stage.return_value = {"ecosystem": proposed}
    builds(gen, monkeypatch, ["New"])
    design = gen._operation
    async def operation(method, *args, **kwargs):
        if method == gen.design:
            return await design(method, *args, **kwargs)
        brief, frozen = args
        entries = json.loads(frozen.environment_config_path.read_text())
        audit = _extension_audit(brief, {name: entry["code_sha256"] for name, entry in entries.items()}, kwargs["report_path"])
        audit.update(status="defect", error="Observed native candidate violation")
        row = audit["checks"][0 if scope == "original" else 1]
        row["passed"] = False
        if violation == "state":
            audit.update(status="incomplete", error="peer_import_record left an unreadable or non-JSON member world")
            audit["ledger"] = [{"environment": "Peer", "tool_name": "peer_import_record", "outcome": "success",
                                "result": '{"received": true}', "before_state_hash": "a" * 64, "after_state_hash": ""}]
        else:
            row["errors"] = ["Native held-state duplicate mutated the receipt" if violation == "atomic" else
                             "Native readback contradicted the accepted wire"]
        return audit
    gen._operation = operation
    before = gen.config.ecosystem_config_path.read_bytes()
    with pytest.raises(module.HandoffValidationError):
        await gen.gen(name="Campus")
    persisted = load_ecosystems(gen.config.ecosystem_config_path)["Campus"]
    assert persisted["environments"] == _saved_extension["environments"]
    artifact = json.loads(next(report_root(gen.config).rglob("handoff.json")).read_text())
    assert artifact["contract_hash"] == handoff_fingerprint(proposed)
    if scope == "new":
        assert gen.config.ecosystem_config_path.read_bytes() == before
        assert persisted["handoff_validation"]["passed"]
        assert "original_scope_invalidated" not in artifact
    else:
        receipt = persisted["handoff_validation"]
        assert receipt["passed"] is False and receipt["source_hashes"] == {}
        assert receipt["contract_hash"] == handoff_fingerprint(_saved_extension)
        assert artifact["original_scope_invalidated"]["contract_hash"] == handoff_fingerprint(_saved_extension)
        assert set(artifact["source_hashes"]) == set(proposed["environments"])
        assert artifact["status"] != "passed"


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

    gen.config.model, gen.config.model_family = "deepseek-hpc4", "Native"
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


def test_prior_catalogs_join_the_live_registry(tmp_path):
    old = {"name": "SugarwoodsCoop", "description": "Maple.", "keywords": ["maple"], "environments": {"SapIntake": "Sap"}}
    save_ecosystems(tmp_path / "ecosystem_config_v7.json", {"SugarwoodsCoop": old})
    generator = object.__new__(EcoGen)
    generator.config = SimpleNamespace(catalog_paths=(str(tmp_path / "ecosystem_config_v*.json"),))
    live = {"Live": {**old, "name": "Live"}}
    assert list(generator._prior(live)) == ["SugarwoodsCoop", "Live"]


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
    if TOOL_CLASS.__name__ == "Recipient" and new_time != "2026-07-20T14:00:00Z":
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
@pytest.mark.parametrize("missing", ["Producer", "Recipient", "both"])
async def test_missing_standalone_judge_evidence_enters_real_joint_execution(tmp_path, monkeypatch, missing):
    gen, shared, base, _, seen, *_ = _joint_generator(tmp_path, monkeypatch, _joint_batches())
    for member in ("Producer", "Recipient") if missing == "both" else (missing,):
        (base.judge_folder / f"{member}.json").unlink()
    report = await gen._operation(gen.audit_handoffs, shared, base)
    assert report["status"] == "passed" and report["checks"][0]["passed"]
    assert seen and report["ledger"]
    assert report["source_checks"][0]["status"] == ("compatible" if missing == "Recipient" else "needs_evidence")


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid", ["producer_hash", "recipient_hash", "recipient_load", "wire"])
async def test_invalid_hashes_and_observed_incompatible_wires_block_before_model_execution(tmp_path, monkeypatch, invalid):
    from pathlib import Path
    from tests.test_ecosystem_handoffs import NATIVE_SOURCE
    source = NATIVE_SOURCE.replace('"value": quantity * 2', '"value": None if quantity == 2 else quantity * 2')
    gen, shared, base, _, seen, _, registry = _joint_generator(tmp_path, monkeypatch, _joint_batches(),
        source=source if invalid == "wire" else NATIVE_SOURCE)
    if invalid == "wire":
        report = await gen._operation(gen.audit_handoffs, shared, base)
        assert report["status"] == "invalid_sources"
        assert report["source_checks"][0]["status"] == "incompatible"
    else:
        member = "Producer" if invalid == "producer_hash" else "Recipient"
        path = Path(registry[member]["path"])
        path.write_text("raise RuntimeError('unloadable native member')" if invalid == "recipient_load" else "# source drift before load")
        if invalid == "recipient_load":
            registry[member]["code_sha256"] = sha256_bytes(path.read_bytes())
            base.environment_config_path.write_text(json.dumps(registry))
        with pytest.raises(ValueError, match="registered source"):
            await gen._operation(gen.audit_handoffs, shared, base)
    assert seen == []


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


@pytest.mark.asyncio
async def test_complete_recovery_case_is_not_a_full_native_certificate(tmp_path, monkeypatch):
    from src.gen.eco_gen.registry import native_handoff_passed
    from src.gen.eco_gen.repair_evidence import regressions_passed
    from tests.test_ecosystem_repair import witness
    gen, shared, base, *_ = _joint_generator(tmp_path, monkeypatch, _joint_batches())
    cases = [witness()]
    report = await gen._operation(gen.audit_handoffs, shared, base, regression_cases=cases)
    assert regressions_passed(cases, report)
    assert report["checks"] and all(check["passed"] for check in report["checks"])
    assert not native_handoff_passed(shared, report)


@pytest.mark.asyncio
async def test_zero_handoff_native_preflight_uses_no_auditor_turns(tmp_path, monkeypatch):
    from src.gen.eco_gen.registry import native_handoff_passed
    gen, shared, base, _, seen, *_ = _joint_generator(tmp_path, monkeypatch, _joint_batches())
    shared.pop("handoffs")
    report = await gen._operation(gen.audit_handoffs, shared, base)
    assert native_handoff_passed(shared, report)
    assert report["checks"] == [] and report["ledger"] == [] and seen == []

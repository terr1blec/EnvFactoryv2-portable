"""EnvGen publishes only admitted envs, records each run's outcome, and restarts a stuck Code revision."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from src.gen import GenContextManager
from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenContext, EnvGenState
from src.utils.decorator import ModelOutputError, ModelOutputValidationError

CODE = "# valid code\n"


@pytest.fixture(autouse=True)
def _fixed_run_id(monkeypatch):
    monkeypatch.setattr("src.gen.env_gen.run_id", lambda: "run1")


def _generator(tmp_path):
    generator = object.__new__(EnvGen)
    generator.config = EnvGenConfig(
        log_folder=tmp_path / "logs", temp_folder=tmp_path / "temp",
        research_folder=tmp_path / "research", sketch_folder=tmp_path / "sketches",
        tool_folder=tmp_path / "tools", judge_folder=tmp_path / "judges",
        rejected_folder=tmp_path / "rejected", environment_config_path=tmp_path / "envs.json",
    )
    generator.logger = SimpleNamespace(
        logger=SimpleNamespace(info=lambda *_a, **_k: None, warning=lambda *_a, **_k: None, exception=lambda *_a, **_k: None),
        logs={},
    )
    generator.tool_manager = SimpleNamespace(unregister_server=lambda _name: None, filter_tools=lambda _names: [])
    generator.context_manager = GenContextManager()
    generator.code_agent = SimpleNamespace(name="CodeAgent")

    async def dump_log(*_args):
        return ""

    generator.dump_log = dump_log
    return generator


def _context(generator, **fields):
    values = dict(id="ctx", env_name="Portal", research_report="report",
                  sketch={"name": "Portal"}, code=CODE, default_state={"rows": 1})
    return EnvGenContext(config=generator.config, **(values | fields))


@pytest.mark.asyncio
async def test_an_admitted_env_publishes_with_provenance(tmp_path):
    generator = _generator(tmp_path)
    cfg = generator.config
    context = _context(generator, judge_round=2, iterations=5)
    await generator.terminate(context, success=True, outcome="admitted")

    per_run = json.loads((cfg.judge_folder / "Portal.json").read_text())
    assert [path.name for path in cfg.judge_folder.iterdir()] == ["Portal.json"]
    sha = hashlib.sha256(CODE.encode()).hexdigest()
    assert per_run["outcome"] == "admitted" and per_run["run_id"] == "run1" and per_run["code_sha256"] == sha
    assert per_run["iterations"] == 5 and per_run["judge_rounds"] == 2 and per_run["incomplete"] is False
    entry = json.loads(cfg.environment_config_path.read_text())["Portal"]
    assert entry["mode"] == "real" and entry["version"] == "v3" and entry["path"].endswith("tools/Portal.py")
    assert entry["code_sha256"] == sha and entry["run_id"] == "run1"
    assert entry["admitted_at"] == per_run["finished_at"]
    assert not cfg.rejected_folder.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("collision", ["registry_case", "implementation", "admission"])
async def test_expected_member_never_overwrites_case_collisions_or_unregistered_files(tmp_path, collision):
    generator = _generator(tmp_path)
    cfg = generator.config
    if collision == "registry_case":
        cfg.environment_config_path.write_text('{"portal": {"path": "old.py"}}')
    elif collision == "implementation":
        (cfg.tool_folder / "Portal.py").write_text("# existing user code\n")
    else:
        await generator.terminate(_context(generator), success=True, outcome="admitted")
    cfg.expected_name = "Portal"
    registry_before = cfg.environment_config_path.read_bytes()
    published_before = {path: path.read_bytes() for folder in (
        cfg.tool_folder, cfg.sketch_folder, cfg.research_folder, cfg.judge_folder,
    ) for path in folder.iterdir()}
    with pytest.raises(ValueError, match="already registered or its implementation exists"):
        await generator.terminate(_context(generator), success=True, outcome="admitted")
    assert cfg.environment_config_path.read_bytes() == registry_before
    assert all(path.read_bytes() == content for path, content in published_before.items())


@pytest.mark.asyncio
async def test_a_rejected_run_records_why_beside_its_artifacts(tmp_path):
    generator = _generator(tmp_path)
    cfg = generator.config
    context = _context(generator, judge_incomplete=True)
    await generator.terminate(context, success=False, outcome="aborted", reason="ModelOutputError: boom")

    payload = json.loads((cfg.rejected_folder / "Portal.run1.ctx.judge.json").read_text())
    assert payload["registered"] is False and payload["outcome"] == "aborted"
    assert payload["reason"] == "ModelOutputError: boom" and payload["incomplete"] is True
    assert (cfg.rejected_folder / "Portal.run1.ctx.py").read_text() == CODE
    assert sorted(path.name.removeprefix("Portal.run1.ctx.") for path in cfg.rejected_folder.iterdir()) == [
        "json", "judge.json", "md", "py"]
    assert json.loads(cfg.environment_config_path.read_text()) == {}
    assert not any(any(folder.iterdir()) for folder in (
        cfg.tool_folder, cfg.sketch_folder, cfg.research_folder, cfg.judge_folder,
    ))


@pytest.mark.asyncio
async def test_a_rejected_rerun_keeps_every_artifact_of_the_accepted_run(tmp_path):
    generator = _generator(tmp_path)
    cfg = generator.config
    await generator.terminate(_context(generator), success=True, outcome="admitted")
    published = {path: path.read_bytes() for folder in (
        cfg.tool_folder, cfg.sketch_folder, cfg.research_folder, cfg.judge_folder,
    ) for path in folder.iterdir()}
    registry = cfg.environment_config_path.read_bytes()
    await generator.terminate(_context(generator, code="# rejected candidate\n",
                                      research_report="rejected report",
                                      sketch={"name": "Rejected"}), success=False)
    assert all(path.read_bytes() == content for path, content in published.items())
    assert cfg.environment_config_path.read_bytes() == registry


@pytest.mark.asyncio
async def test_a_failed_commit_still_dumps_the_log_and_keeps_the_scratch_code(tmp_path, monkeypatch):
    generator = _generator(tmp_path)
    dumped = []

    async def dump_log(*args):
        dumped.append(args)

    generator.dump_log = dump_log
    context = _context(generator)
    context.code_path.write_text(context.code)
    monkeypatch.setattr("src.gen.env_gen.commit", lambda *_a, **_k: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        await generator.terminate(context, success=True)
    assert dumped and context.code_path.exists()


def test_library_folders_must_share_the_library_root(tmp_path):
    with pytest.raises(ValueError, match="inside the shared environment library"):
        EnvGenConfig(log_folder=tmp_path / "logs", temp_folder=tmp_path / "temp", tool_folder=tmp_path / "envs" / "tools",
                     sketch_folder=tmp_path / "elsewhere" / "sketches", research_folder=tmp_path / "envs" / "research",
                     judge_folder=tmp_path / "envs" / "judges", environment_config_path=tmp_path / "envs.json")


@pytest.mark.asyncio
async def test_gen_reports_the_exception_as_an_aborted_outcome(tmp_path):
    generator = _generator(tmp_path)

    async def failing(_context):
        raise RuntimeError("no model")

    generator.research = failing
    generator.research_agent = SimpleNamespace(name="ResearchAgent")
    generator._enter = lambda stage, context, sub_id: stage(context)
    recorded = {}

    async def terminate(context, success=False, outcome="", reason=""):
        recorded.update(success=success, outcome=outcome, reason=reason)

    generator.terminate = terminate
    assert await generator.gen() is None
    assert recorded == {"success": False, "outcome": "aborted", "reason": "RuntimeError: no model"}


def _stuck_setup(tmp_path, *, code=CODE):
    generator = _generator(tmp_path)
    context = _context(generator)
    context.code = code
    path = context.code_path
    path.write_text(code, encoding="utf-8")
    manager = generator.context_manager
    manager.set_prompt("ctx", "CodeAgent", "REVISE")
    return generator, context, path, manager


@pytest.mark.asyncio
async def test_a_stuck_code_revision_restarts_from_the_last_valid_code(tmp_path):
    generator, context, path, manager = _stuck_setup(tmp_path)
    stale_session = manager.get_session("ctx", "CodeAgent")
    seen = {}

    async def code(ctx):
        if "calls" not in seen:
            seen["calls"] = 1
            ctx.code = "# rejected candidate\n"
            path.write_text(ctx.code, encoding="utf-8")
            raise ModelOutputError("Max output retries reached for CodeAgent: unchanged")
        seen["file"], seen["code"] = path.read_text(encoding="utf-8"), ctx.code
        seen["prompt"] = manager.get_prompt("ctx", "CodeAgent")
        seen["session_is_new"] = manager.get_session("ctx", "CodeAgent") is not stale_session
        return EnvGenState.Judging

    assert await generator._enter(code, context, "CodeAgent") == EnvGenState.Judging
    assert seen == {"calls": 1, "file": CODE, "code": CODE, "prompt": "REVISE", "session_is_new": True}
    assert context.code_restarts == 1


@pytest.mark.asyncio
async def test_a_failed_restart_or_an_exhausted_budget_still_raises(tmp_path):
    generator, context, _path, _manager = _stuck_setup(tmp_path)
    attempts = []

    async def always_stuck(_ctx):
        attempts.append(1)
        raise ModelOutputError("Max output retries reached for CodeAgent")

    with pytest.raises(ModelOutputError):
        await generator._enter(always_stuck, context, "CodeAgent")
    assert len(attempts) == 2 and context.code_restarts == 1

    attempts.clear()
    context.code_restarts = 2
    with pytest.raises(ModelOutputError):
        await generator._enter(always_stuck, context, "CodeAgent")
    assert len(attempts) == 1


@pytest.mark.asyncio
async def test_a_stuck_first_implementation_restarts_by_revising_its_last_candidate(tmp_path):
    generator, context, path, manager = _stuck_setup(tmp_path, code="")
    routed = {}
    generator._route_code_revision = lambda ctx, feedback, **kw: routed.update(code=ctx.code, feedback=feedback, **kw)
    attempts = []

    async def code(ctx):
        attempts.append(1)
        if len(attempts) == 1:
            ctx.code = "# rejected candidate\n"
            try:
                raise ModelOutputValidationError("docstring lists two params on one line")
            except ModelOutputValidationError as cause:
                raise ModelOutputError("Max output retries reached for CodeAgent") from cause
        return EnvGenState.Judging

    assert await generator._enter(code, context, "CodeAgent") == EnvGenState.Judging
    assert routed == {"code": "# rejected candidate\n", "feedback": "docstring lists two params on one line", "judged": False}
    assert len(attempts) == 2 and context.code_restarts == 1


@pytest.mark.asyncio
async def test_a_first_code_stage_without_any_candidate_and_other_stages_do_not_restart(tmp_path):
    generator, context, _path, _manager = _stuck_setup(tmp_path, code="")
    attempts = []

    async def stuck(_ctx):
        attempts.append(1)
        raise ModelOutputError("Max output retries reached")

    with pytest.raises(ModelOutputError):
        await generator._enter(stuck, context, "CodeAgent")
    context.code = CODE
    with pytest.raises(ModelOutputError):
        await generator._enter(stuck, context, "DraftAgent")
    assert len(attempts) == 2

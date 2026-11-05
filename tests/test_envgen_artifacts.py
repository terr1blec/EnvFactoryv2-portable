"""EnvGen publishes only admitted envs, records each run's outcome, and restarts a stuck Code revision."""

from copy import deepcopy
from types import SimpleNamespace
import errno
import hashlib
import json
from pathlib import Path

import pytest

from src.gen import GenContextManager
from src.gen.artifacts import operation_folder
from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenContext, EnvGenState, library
from src.utils.decorator import ModelOutputError, ModelOutputValidationError
from src.utils.sketch import load_sketches_from_config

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
    artifact = Path(generator.last_report)
    report = json.loads(artifact.read_text())
    assert artifact == operation_folder(cfg, "environments", "Portal", context.id) / "judge.json"
    assert Path(report["artifacts"]["sketch"]).is_file()
    (cfg.tool_folder / "Portal.py").write_text("# later evolution\n")
    assert Path(report["artifacts"]["source"]).read_text() == CODE


@pytest.mark.asyncio
@pytest.mark.parametrize("collision", ["registry_case", "implementation", "admission"])
@pytest.mark.parametrize("expected_name", [None, "Portal"])
async def test_fresh_generation_never_overwrites_case_collisions_or_unregistered_files(tmp_path, collision, expected_name):
    generator = _generator(tmp_path)
    cfg = generator.config
    if collision == "registry_case":
        cfg.environment_config_path.write_text('{"portal": {"path": "old.py"}}')
    elif collision == "implementation":
        (cfg.tool_folder / "Portal.py").write_text("# existing user code\n")
    else:
        await generator.terminate(_context(generator), success=True, outcome="admitted")
    cfg.expected_name = expected_name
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
async def test_unnamed_research_survives_a_failure_before_draft(tmp_path):
    generator = _generator(tmp_path)
    context = _context(generator, env_name="", sketch={}, code="", research_report="Research before Draft failed")
    await generator.terminate(context, success=False, reason="Draft unavailable")
    report = json.loads(Path(generator.last_report).read_text())
    assert Path(report["artifacts"]["research"]).read_text() == context.research_report
    assert report["registered"] is False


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


@pytest.mark.asyncio
@pytest.mark.parametrize("offline", [False, True])
async def test_reused_research_keeps_provenance_and_conflict_is_not_admitted(tmp_path, offline):
    from src.gen.env_gen import ContractConflictError, _judge_contract
    generator = _generator(tmp_path)
    generator.revision_only = False
    recorded = {}

    async def drive(context):
        assert context.state == EnvGenState.Drafting
        assert context.research_report == "saved evidence"
        assert context.offline_research is offline
        context.sketch = {"name": "Portal"}
        context.env_name = "Portal"
        if offline:
            assert "Offline/model-knowledge research" in _judge_contract(context)
        raise ContractConflictError("The fixed source identity contradicts the required handoff.")

    async def terminate(context, **kwargs):
        recorded.update(kwargs)

    generator._drive, generator.terminate = drive, terminate
    assert await generator.gen("saved evidence", offline_research=offline) is None
    assert generator.research_report == "saved evidence" and generator.offline_research is offline
    assert generator.contract_conflict
    assert recorded["success"] is False and recorded["outcome"] == "contract_conflict"
    assert "source identity" in recorded["reason"]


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


@pytest.mark.asyncio
async def test_publication_reconciles_tools_but_preserves_original_draft_and_business_rule(tmp_path):
    generator = _generator(tmp_path)
    original = {'name': 'Portal', 'entities': [], 'tools': [
        {'name': 'get_case', 'goal': 'Inspect', 'behavior': 'Refuse another owner; Contrast: own case succeeds, another owner refuses.',
         'parameters': [{'name': 'old_id', 'type': 'string'}]},
        {'name': 'cancel_drill', 'behavior': 'Expected cancellation'},
    ]}
    expected = deepcopy(original)
    generator.tool_manager.filter_tools = lambda _: [
        {'function': {'name': 'portal_get_case', 'parameters': {'type': 'object', 'properties': {
            'csid': {'type': 'string', 'description': 'Case identifier'}}, 'required': ['csid']}}},
        {'function': {'name': 'portal_list_cases', 'description': 'Discover cases.\nOnly your cases.',
                      'parameters': {'type': 'object', 'properties': {}}}},
    ]
    context = _context(generator, sketch=original)
    await generator.terminate(context, success=True)
    catalog = json.loads((generator.config.sketch_folder / 'Portal.json').read_text())
    assert [t['name'] for t in catalog['tools']] == ['get_case', 'list_cases']
    assert catalog['tools'][0]['behavior'] == original['tools'][0]['behavior']
    assert catalog['tools'][0]['parameters'][0]['name'] == 'csid'
    audit = json.loads((generator.config.judge_folder / 'Portal.json').read_text())
    assert audit['draft_sketch'] == context.sketch == expected
    assert audit['tool_catalog_changes'] == {'added': ['list_cases'], 'removed': ['cancel_drill']}
    rendered = load_sketches_from_config(generator.config.environment_config_path, generator.config.sketch_folder)
    assert 'get_case, list_cases' in rendered and 'cancel_drill' not in rendered


@pytest.mark.parametrize("recover", [False, True])
def test_a_failed_library_lock_never_commits_or_recovers_files(tmp_path, monkeypatch, recover):
    tools = tmp_path / "envs" / "tools"
    tools.mkdir(parents=True)
    source = tools / "Office.py"
    source.write_bytes(b"previous source\n")
    registry = tmp_path / "registry.json"
    registry.write_bytes(b'{"Office": {"version": 1}}')
    receipt = library.pending_receipt(tools)
    if recover:
        receipt.write_text(json.dumps({"version": 2, "edit_id": "pending", "files": []}))
    before = {path: path.read_bytes() for path in (source, registry, receipt) if path.exists()}

    def no_lock(*_args):
        raise OSError(errno.ENOTSUP, "file locking unavailable")

    monkeypatch.setattr(library.fcntl, "flock", no_lock)
    with pytest.raises(RuntimeError, match="refusing an unlocked transaction"):
        if recover:
            library.recover_pending_publication(registry, tools)
        else:
            library.commit(tools, registry, {source: b"replacement\n"},
                           lambda current: {**current, "Office": {"version": 2}})
    assert {path: path.read_bytes() for path in before} == before
    assert receipt.exists() is recover


def test_a_commit_never_overwrites_an_unreadable_registry(tmp_path):
    from src.gen.env_gen.library import commit
    registry = tmp_path / "environments.json"
    registry.write_text('{"Existing": {"path": "a.py"}')
    (tmp_path / "tools").mkdir()
    with pytest.raises(ValueError, match="not valid JSON"):
        commit(tmp_path / "tools", registry, {}, lambda current: {**current, "New": {}})
    assert registry.read_text() == '{"Existing": {"path": "a.py"}'

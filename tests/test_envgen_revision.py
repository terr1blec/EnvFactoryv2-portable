"""EnvGen's revision entry returns candidates without changing the shared library."""

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.gen.env_gen as module
from src.gen import GenContextManager, GenLogger
from src.gen.env_gen import CandidateRevision, EnvGen, EnvGenConfig, EnvGenContext, EnvGenState
from src.gen.env_gen.state import Verdict
from src.utils.decorator import ModelOutputError


class RevisionManager:
    instances = []

    def __init__(self, **_kwargs):
        self.registered, self.unregistered, self.clients = [], [], {}
        self._servers = {"Example": {"database_schema": []}}
        self.instances.append(self)

    def register_server(self, env, path):
        self.registered.append((env, path))
        return True

    def unregister_server(self, env):
        self.unregistered.append(env)

    def filter_tools(self, _envs):
        return [{"function": {"name": "example_read", "parameters": {}}}]

    def get_or_create_client(self, client, state):
        self.clients[client] = state or {"Example": {"items": []}}

    def close_client(self, client):
        return self.clients.pop(client, {})


@pytest.fixture
def generator(monkeypatch, tmp_path):
    shared = tmp_path / "envs"
    generator = object.__new__(EnvGen)
    generator.config = EnvGenConfig(
        max_iterations=2, output_max_retries=0,
        log_folder=tmp_path / "task" / "batch" / "logs" / "EnvEvo",
        temp_folder=shared / "temp", research_folder=shared / "research",
        sketch_folder=shared / "sketches", tool_folder=shared / "tools",
        judge_folder=shared / "judges", rejected_folder=shared / "rejected",
        environment_config_path=shared / "registry.json",
    )
    config = generator.config
    (config.tool_folder / "Example.py").write_bytes(b"value = 'old'\n")
    (config.sketch_folder / "Example.json").write_text('{"name":"Example"}')
    (config.judge_folder / "Example.json").write_text('{"outcome":"admitted"}')
    config.environment_config_path.write_text('{"Example":{"path":"old.py"}}')
    generator.logger = GenLogger(config.log_folder, stage="EnvGen")
    generator.context_manager = GenContextManager()
    generator.tool_manager = object()
    generator.code_agent = SimpleNamespace(name="CodeAgent")
    generator.judge_agent = SimpleNamespace(name="JudgeAgent")
    generator.template = SimpleNamespace(build_system=lambda *_: "Judge contract")
    RevisionManager.instances = []
    monkeypatch.setattr(module, "ToolManager", RevisionManager)
    monkeypatch.setattr(module, "validate_env_file", lambda *_a, **_k: None)
    monkeypatch.setattr(module, "validate_authoring_compatibility", lambda *_: None)
    monkeypatch.setattr(module, "run_checks", lambda *_: [])

    async def stage(_agent, *, id, context, **_kwargs):
        context.code_path.write_text("value = 'new'\n", encoding="utf-8")
        generator.logger.add_log(id, "CodeAgent", {"revision": True})

    async def judge(_context, **_kwargs):
        pytest.fail("A revision is admitted by its caller's validation, never a Judge")

    generator._run_stage = stage
    generator._judge_one = judge
    generator.terminate = lambda *_a, **_k: pytest.fail("revise must never publish")
    return generator


def revise(generator, tmp_path, **overrides):
    arguments = dict(
        env_name="Example", source=b"value = 'old'\n",
        sketch={"name": "Example", "tools": []}, feedback="Fix the observable value.",
        staging_folder=tmp_path / "staging", guidelines=["Return the corrected value."],
    )
    arguments.update(overrides)
    return asyncio.run(generator.revise(**arguments))


def shared_files(generator):
    return {path: path.read_bytes() for path in generator.config.tool_folder.parent.rglob("*") if path.is_file()}


def test_admitted_revision_is_returned_without_publishing_and_cleans_private_runtime(generator, tmp_path):
    originals = shared_files(generator)
    config, manager, contexts = generator.config, generator.tool_manager, generator.context_manager
    result = revise(generator, tmp_path)

    assert isinstance(result, CandidateRevision)
    assert result.env_name == "Example" and result.source == b"value = 'new'\n"
    assert result.admission["admitted"] is True and result.admission["registered"] is False
    assert result.admission["outcome"] == "admitted"
    assert result.admission["code_sha256"] == hashlib.sha256(result.source).hexdigest()
    assert shared_files(generator) == originals
    assert generator.config is config and generator.tool_manager is manager and generator.context_manager is contexts
    private = RevisionManager.instances[0]
    # Once after reading the frozen interface, once at cleanup
    assert private.unregistered == ["Example", "Example"] and private.clients == {}
    assert Path(private.registered[0][1]).is_relative_to(tmp_path / "staging")
    assert not list((tmp_path / "staging").rglob("*.py"))
    assert not config.rejected_folder.exists()
    logs = list(config.log_folder.glob("*.json"))
    assert len(logs) == 1 and "revision" in logs[0].name
    assert json.loads(logs[0].read_text())["CodeAgent"] == [{"revision": True}]


def test_exact_repair_preflight_rejects_a_same_named_class_binding(generator, tmp_path):
    baseline = b'AIRPORTS = ["JFK"]\nclass Other:\n    AIRPORTS = ["LHR"]\n'
    candidate = baseline.replace(b'"JFK"', b'"JFK", "MAD"').replace(b'"LHR"', b'"LHR", "BOG"')

    edits = iter(range(3))

    async def stage(_agent, *, context, **_kwargs):
        context.code_path.write_bytes(candidate + f"# candidate {next(edits)}\n".encode())

    generator._run_stage = stage
    result = revise(generator, tmp_path, source=baseline, scope={"AIRPORTS"}, scope_exact=True)
    assert result.admission["admitted"] is False
    assert "Other.AIRPORTS" in result.admission["reason"]


def test_scope_bounce_keeps_original_witness_and_restoration_source_before_loading(generator, monkeypatch, tmp_path):
    baseline = b"value = 'old'\nKEEP = 'untouched'\n"
    wrong = b"value = 'new'\nKEEP = 'changed'\n"
    fixed = b"value = 'new'\nKEEP = 'untouched'\n"
    instruction = 'Correct value; witness: example_read returns {"value": "new"}.'
    report = "The documented example_read response uses the corrected value and preserves KEEP."
    prompts, loaded, checked = [], [], []
    set_prompt = GenContextManager.set_prompt

    def remember_prompt(manager, id, sub_id, new_prompt):
        prompts.append(new_prompt)
        set_prompt(manager, id, sub_id, new_prompt)

    def load(_env, path, **_kwargs):
        loaded.append(Path(path).read_bytes())

    async def stage(_agent, *, context, **_kwargs):
        assert context.revision_instruction == instruction
        assert context.baseline_code.encode() == baseline
        context.code_path.write_bytes(wrong if len(prompts) == 1 else fixed)

    monkeypatch.setattr(GenContextManager, "set_prompt", remember_prompt)
    monkeypatch.setattr(module, "validate_env_file", load)
    monkeypatch.setattr(module, "run_checks", lambda *_: checked.append(True) or [])
    generator._run_stage = stage
    result = revise(generator, tmp_path, source=baseline, feedback=instruction, research_report=report,
                    scope={"value"}, scope_exact=True)

    assert result.admission["admitted"] and result.source == fixed
    assert len(prompts) == 2 and all(instruction in prompt for prompt in prompts)
    assert all(report in prompt and "supporting API and domain evidence" in prompt for prompt in prompts)
    assert all("change or add these exact bindings: value" in prompt for prompt in prompts)
    assert all("example_read" in prompt and "state schema stay fixed" in prompt for prompt in prompts)
    assert "[Check]" in prompts[1] and "restore the original behavior of: KEEP" in prompts[1]
    assert "-KEEP = 'untouched'" in prompts[1] and "+KEEP = 'changed'" in prompts[1]
    # Only the corrected candidate reaches import, registration and runtime probes.
    assert loaded == [fixed] and checked == [True]
    assert len(RevisionManager.instances[0].registered) == 2


def test_runtime_bounce_retains_original_revision_contract(generator, monkeypatch, tmp_path):
    prompts = []
    set_prompt = GenContextManager.set_prompt
    findings = iter([["A rejected call changes state"], []])

    def remember_prompt(manager, id, sub_id, new_prompt):
        prompts.append(new_prompt)
        set_prompt(manager, id, sub_id, new_prompt)

    async def stage(_agent, *, context, build_prompt, **_kwargs):
        assert "Original Revision Contract" in build_prompt()
        context.code_path.write_text(f"value = 'revision{len(prompts)}'\n")

    monkeypatch.setattr(GenContextManager, "set_prompt", remember_prompt)
    monkeypatch.setattr(module, "run_checks", lambda *_: next(findings))
    generator._run_stage = stage
    result = revise(generator, tmp_path, scope={"value"}, scope_exact=True)

    assert result.admission["admitted"]
    assert len(prompts) == 2 and all("Fix the observable value." in prompt for prompt in prompts)
    assert "[Check] A rejected call changes state" in prompts[1]
    assert "-value = 'old'" in prompts[1]


def test_fresh_session_restart_retains_the_full_revision_prompt_and_original_baseline(generator, tmp_path):
    baseline = "value = 'old'\n"
    context = EnvGenContext(
        config=generator.config, id="restart", env_name="Example", state=EnvGenState.Coding,
        code=baseline, baseline_code=baseline, scope={"value"}, scope_exact=True,
        frozen_contract={"tools": {}, "state": []}, revision_instruction="Correct value using the original witness.",
    )
    generator._route_code_revision(context, "Correct this implementation defect.", judged=False)
    prompts = []

    async def stage(ctx):
        prompts.append(generator.context_manager.get_prompt(ctx.id, "CodeAgent"))
        assert ctx.baseline_code == baseline and ctx.code == baseline
        if len(prompts) == 1:
            ctx.code = "value = 'rejected draft'\n"
            raise ModelOutputError("Rejected output")
        return EnvGenState.Terminated

    result = asyncio.run(generator._enter(stage, context, "CodeAgent"))
    assert result == EnvGenState.Terminated
    assert len(prompts) == 2 and all(context.revision_instruction in prompt for prompt in prompts)
    assert "Correct this implementation defect." in prompts[0]
    assert "Rejected output" in prompts[1]
    assert context.baseline_code == baseline
    context.code_path.unlink(missing_ok=True)


def test_revision_factory_loads_only_critique_code_and_review_agents_without_a_tool_manager(generator, monkeypatch):
    loaded = []
    generator.config.agent_settings = {
        role: {"model": role} for role in ("research", "draft", "code", "judge", "critique", "review")
    }

    def model(_self, name, **_kwargs):
        loaded.append(name)
        return name

    monkeypatch.setattr(EnvGen, "_load_model", model)
    monkeypatch.setattr(module, "Agent", lambda **kwargs: SimpleNamespace(**kwargs))
    monkeypatch.setattr(module, "ToolManager", lambda **_kwargs: pytest.fail("The factory must not load a runtime"))
    editor = EnvGen.for_evolution(generator.config)

    assert loaded == ["critique", "review", "code"]
    assert editor.code_agent.name == "CodeAgent" and editor.critique_agent.name == "EnvCritiqueAgent"
    assert editor.review_agent.name == "EditReviewAgent"
    assert not any(hasattr(editor, name) for name in ("research_agent", "draft_agent", "judge_agent"))
    assert editor.tool_manager is None
    with pytest.raises(RuntimeError, match="revision-only"):
        asyncio.run(editor.gen())


def test_checker_exception_blocks_admission(generator, monkeypatch, tmp_path, checker="run_checks"):
    originals = shared_files(generator)

    def unavailable(*_args):
        raise RuntimeError("Required validation could not execute")

    monkeypatch.setattr(module, checker, unavailable)
    result = revise(generator, tmp_path)
    assert result.admission["admitted"] is False
    assert result.admission["outcome"] == "aborted"
    assert "Required validation could not execute" in result.admission["reason"]
    assert shared_files(generator) == originals
    assert RevisionManager.instances[0].unregistered == ["Example", "Example"]
    assert not list((tmp_path / "staging").rglob("*.py"))


def test_uncleared_prejudge_findings_cannot_be_overridden_by_judge_pass(generator, monkeypatch, tmp_path):
    monkeypatch.setattr(module, "run_checks", lambda *_: ["A rejected call changes state"])
    result = revise(generator, tmp_path)
    assert result.admission["admitted"] is False
    assert result.admission["check_findings"] == ["A rejected call changes state"]


def test_unchanged_source_is_not_an_admitted_evolution(generator, tmp_path):
    async def no_change(_agent, *, context, **_kwargs):
        context.code_path.write_text(context.code)

    async def nudge(*_args, **_kwargs):
        return None

    async def log(**_kwargs):
        return {}

    generator._run_stage, generator._run_agent, generator.log = no_change, nudge, log
    result = revise(generator, tmp_path)
    assert result.source == b"value = 'old'\n"
    assert not result.admission["admitted"] and result.admission["outcome"] == "unchanged"


@pytest.mark.parametrize("overrides, error", [
    ({"env_name": "../Example"}, ValueError),
    ({"source": "source string"}, TypeError),
    ({"sketch": {"name": "Other"}}, ValueError),
    ({"feedback": ""}, ValueError),
    ({"guidelines": [""]}, ValueError),
])
def test_invalid_revision_inputs_do_not_create_runtime(generator, tmp_path, overrides, error):
    with pytest.raises(error):
        revise(generator, tmp_path, **overrides)
    assert not (tmp_path / "staging").exists()
    assert RevisionManager.instances == []


def test_interface_drift_that_survives_a_bounce_ends_the_revision_without_a_judge(generator, monkeypatch, tmp_path):
    contracts = iter([{"tools": {"example_read": {}}, "state": []}])
    monkeypatch.setattr(module, "public_contract",
                        lambda *_: next(contracts, {"tools": {"example_read": {}, "example_add": {}}, "state": []}))

    async def no_judge(*_args, **_kwargs):
        pytest.fail("A deterministic interface change reached the Judge")

    edits = iter(range(10))

    async def stage(_agent, *, id, context, **_kwargs):
        context.code_path.write_text(f"value = 'new{next(edits)}'\n", encoding="utf-8")

    generator._run_stage, generator._judge_one = stage, no_judge
    result = revise(generator, tmp_path)
    assert not result.admission["admitted"]
    assert result.admission["outcome"] == "aborted" and "added example_add" in result.admission["reason"]


@pytest.mark.parametrize("baseline,old,new,binding", [
    (b"from math import sqrt\nvalue = 'old'\n", b"import sqrt", b"import floor as sqrt", "sqrt"),
    (b"class Example:\n    RATE = LIMIT = 2\n", b"LIMIT = 2", b"LIMIT = 2\n    LIMIT = 3", "Example.LIMIT"),
])
def test_binding_revisions_block_the_real_revision_path(generator, tmp_path, baseline, old, new, binding):
    edits = iter(range(3))

    async def stage(_agent, *, context, **_kwargs):
        context.code_path.write_bytes(baseline.replace(old, new)
                                      + f"# candidate {next(edits)}\n".encode())

    generator._run_stage = stage
    originals = shared_files(generator)
    result = revise(generator, tmp_path, source=baseline, scope=set(), additive=True)
    assert not result.admission["admitted"] and binding in result.admission["reason"]
    assert shared_files(generator) == originals


@pytest.mark.parametrize("additive", [False, True])
def test_only_an_additive_revision_may_add_tools(generator, monkeypatch, tmp_path, additive):
    contracts = iter([{"tools": {"example_read": {}}, "state": []}])
    monkeypatch.setattr(module, "public_contract",
                        lambda *_: next(contracts, {"tools": {"example_read": {}, "example_list": {}}, "state": []}))
    edits = iter(range(10))

    async def stage(_agent, *, id, context, **_kwargs):
        context.code_path.write_text(f"value = 'new{next(edits)}'\n", encoding="utf-8")

    generator._run_stage = stage
    result = revise(generator, tmp_path, additive=additive)
    assert result.admission["admitted"] is additive

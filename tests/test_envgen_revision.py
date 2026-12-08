"""Private revisions, witnessed validation, and transactional publication stay isolated."""

import json
import asyncio
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import hashlib

from src.gen import GenContextManager, GenLogger
from src.gen.env_gen import CandidateRevision, EnvGen, EnvGenConfig, EnvGenState
from src.gen.env_gen.evolve import EvolutionDecision, _witness_problem
from src.gen.env_gen.validation import validate_candidate
import src.gen.env_gen as module
import src.tools.environment_library as library
import pytest

from src.utils.decorator import ModelOutputValidationError
from tests.test_envgen_evolve import fixture, _generator, SOURCE, FIXED




def test_new_member_witness_fills_only_omitted_opening_fields(fixture):
    source = SOURCE.replace("    value: int = 0", "    value: int = 0\n    venues: List[str] = []")
    source = source.replace("self.config = CounterState(**(config or {}))",
                            'self.config = CounterState(**(config or {"venues": ["V-BIRCH"]}))')
    for fresh, fields, expected in (
        (True, {"value": 0}, {"value": 0, "venues": ["V-BIRCH"]}),
        (True, {"venues": []}, {"value": 0, "venues": []}),
        (False, {"value": 0}, {"value": 0}),
    ):
        witness = {**deepcopy(fixture.decision.regression), "initial_state": {"Counter": fields}}
        problem = _witness_problem(fixture.folder, "Counter", source.encode(), witness, "repair",
                                   member_overrides=fresh)
        assert not problem, problem
        assert witness["initial_state"]["Counter"] == expected




@pytest.mark.parametrize("path", [["missing"], "/missing"])
@pytest.mark.parametrize("expected", [None, "boom"])
def test_absent_result_path_never_satisfies_a_witness(fixture, tmp_path, path, expected):
    from src.gen.env_gen.validation import _manager, _witness, regression_opening
    manager = _manager(fixture.folder, "Counter", fixture.source_path, tmp_path, "absence")
    try:
        regression = {"calls": [{"tool": "counter_get", "arguments": {}}],
                      "assertions": [{"target": "result", "call": 0, "path": path, "equals": expected}]}
        assert not _witness(manager, regression, regression_opening(manager, regression))["passed"]
    finally:
        manager.shutdown()




class _RevisionManager:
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
def private_revision_generator(monkeypatch, tmp_path):
    shared = tmp_path / "envs"
    private_revision_generator = object.__new__(EnvGen)
    private_revision_generator.config = EnvGenConfig(
        max_iterations=2, output_max_retries=0,
        log_folder=tmp_path / "task" / "batch" / "logs" / "EnvEvo",
        temp_folder=shared / "temp", research_folder=shared / "research",
        sketch_folder=shared / "sketches", tool_folder=shared / "tools",
        judge_folder=shared / "judges", rejected_folder=shared / "rejected",
        environment_config_path=shared / "registry.json",
    )
    config = private_revision_generator.config
    (config.tool_folder / "Example.py").write_bytes(b"value = 'old'\n")
    (config.sketch_folder / "Example.json").write_text('{"name":"Example"}')
    (config.judge_folder / "Example.json").write_text('{"outcome":"admitted"}')
    config.environment_config_path.write_text('{"Example":{"path":"old.py"}}')
    private_revision_generator.logger = GenLogger(config.log_folder, stage="EnvGen")
    private_revision_generator.context_manager = GenContextManager()
    private_revision_generator.tool_manager = object()
    private_revision_generator.code_agent = SimpleNamespace(name="CodeAgent")
    private_revision_generator.judge_agent = SimpleNamespace(name="JudgeAgent")
    private_revision_generator.template = SimpleNamespace(build_system=lambda *_: "Judge contract")
    _RevisionManager.instances = []
    monkeypatch.setattr(module, "ToolManager", _RevisionManager)
    monkeypatch.setattr(module, "validate_env_file", lambda *_a, **_k: None)
    monkeypatch.setattr(module, "validate_authoring_compatibility", lambda *_: None)
    monkeypatch.setattr(module, "run_checks", lambda *_: [])

    async def stage(_agent, *, id, context, **_kwargs):
        context.code_path.write_text("value = 'new'\n", encoding="utf-8")
        private_revision_generator.logger.add_log(id, "CodeAgent", {"revision": True})

    async def judge(_context, **_kwargs):
        pytest.fail("A revision is admitted by its caller's validation, never a Judge")

    private_revision_generator._run_stage = stage
    private_revision_generator._judge_one = judge
    private_revision_generator.terminate = lambda *_a, **_k: pytest.fail("revise must never publish")
    return private_revision_generator

def _revise_private(private_revision_generator, tmp_path, **overrides):
    arguments = dict(
        env_name="Example", source=b"value = 'old'\n",
        sketch={"name": "Example", "tools": []}, feedback="Fix the observable value.",
        staging_folder=tmp_path / "staging", guidelines=["Return the corrected value."],
    )
    arguments.update(overrides)
    return asyncio.run(private_revision_generator.revise(**arguments))

def _private_revision_files(private_revision_generator):
    return {path: path.read_bytes() for path in private_revision_generator.config.tool_folder.parent.rglob("*") if path.is_file()}

CATALOG_SOURCE = '''from pydantic import BaseModel
from src.utils.decorator import tool

class State(BaseModel):
    value: int = 0

DATABASE_SCHEMA = [State]

class Counter:
    def __init__(self, config):
        self.config = State(**config)

    @tool
    def add(self, amount: int) -> dict:
        """Increment the counter.

        Args:
            amount: Increment to apply.
        """
        self.config.value += amount + 1
        return {"value": self.config.value}

TOOL_CLASS = Counter
'''

CATALOG_REVISED = CATALOG_SOURCE.replace("amount + 1", "amount").replace("TOOL_CLASS = Counter", '''
    @tool
    def inspect(self) -> dict:
        """Read the counter."""
        return {"value": self.config.value}

TOOL_CLASS = Counter''')

def _catalog_setup(tmp_path):
    shared = tmp_path / "library"
    private_revision_generator = EnvGen.__new__(EnvGen)
    private_revision_generator.config = EnvGenConfig(
        temp_folder=tmp_path / "temp", log_folder=tmp_path / "logs",
        tool_folder=shared / "tools", sketch_folder=shared / "sketches",
        research_folder=shared / "research", judge_folder=shared / "judges",
        environment_config_path=tmp_path / "registry.json",
        ecosystem_config_path=tmp_path / "ecosystems.json",
    )
    private_revision_generator.logger = GenLogger(private_revision_generator.config.log_folder, "EnvEvo")
    private_revision_generator.context_manager = GenContextManager()
    private_revision_generator.code_agent = SimpleNamespace(name="CodeAgent")
    private_revision_generator.revision_only = True
    private_revision_generator.tool_manager = None

    async def dump_log(*_args):
        pass

    private_revision_generator.dump_log = dump_log
    source = shared / "tools" / "Counter.py"
    source.write_text(CATALOG_SOURCE)
    # A saved sketch can already contain stale tools/parameter names.
    sketch = {"name": "Counter", "tools": [
        {"name": "add", "behavior": "Increment by amount; reject negatives.",
         "parameters": [{"name": "old_amount", "type": "integer"}]},
        {"name": "obsolete", "behavior": "An obsolete catalog entry."},
    ]}
    (shared / "sketches" / "Counter.json").write_text(json.dumps(sketch))
    private_revision_generator.config.environment_config_path.write_text(json.dumps({"Counter": {
        "path": str(source), "code_sha256": hashlib.sha256(CATALOG_SOURCE.encode()).hexdigest()}}))
    folder = tmp_path / "batch"
    (folder / "envs").mkdir(parents=True)
    (folder / "envs" / "Counter.py").write_text(CATALOG_SOURCE)
    (folder / "run.json").write_text("{}")
    return private_revision_generator, folder, sketch

class TestPrivateRevision:
    def test_code_edits_last_candidate_while_original_stays_the_baseline(self, private_revision_generator, tmp_path):
        baseline, candidate, corrected = b"value = 'old'\n", b"value = 'partial'\n", b"value = 'corrected'\n"
        async def stage(_agent, *, context, **_kwargs):
            assert context.code.encode() == context.code_path.read_bytes() == candidate
            assert context.baseline_code.encode() == baseline
            context.code_path.write_bytes(corrected)
        private_revision_generator._run_stage = stage
        result = _revise_private(private_revision_generator, tmp_path, source=baseline, starting_source=candidate)
        assert result.admission["admitted"] and result.source == corrected

    def test_admitted_revision_is_returned_without_publishing_and_cleans_private_runtime(self, private_revision_generator, tmp_path):
        originals = _private_revision_files(private_revision_generator)
        config, manager, contexts = private_revision_generator.config, private_revision_generator.tool_manager, private_revision_generator.context_manager
        result = _revise_private(private_revision_generator, tmp_path)

        assert isinstance(result, CandidateRevision)
        assert result.env_name == "Example" and result.source == b"value = 'new'\n"
        assert result.admission["admitted"] is True and result.admission["registered"] is False
        assert result.admission["outcome"] == "admitted"
        assert result.admission["code_sha256"] == hashlib.sha256(result.source).hexdigest()
        assert _private_revision_files(private_revision_generator) == originals
        assert private_revision_generator.config is config and private_revision_generator.tool_manager is manager and private_revision_generator.context_manager is contexts
        private = _RevisionManager.instances[0]
        # Once after reading the frozen interface, once at cleanup
        assert private.unregistered == ["Example", "Example"] and private.clients == {}
        assert Path(private.registered[0][1]).is_relative_to(tmp_path / "staging")
        assert not list((tmp_path / "staging").rglob("*.py"))
        assert not config.rejected_folder.exists()
        logs = list(config.log_folder.glob("*.json"))
        assert len(logs) == 1 and "revision" in logs[0].name
        assert json.loads(logs[0].read_text())["CodeAgent"] == [{"revision": True}]

    def test_scope_bounce_keeps_original_witness_and_restoration_source_before_loading(self, private_revision_generator, monkeypatch, tmp_path):
        baseline = b"value = 'old'\nKEEP = 'untouched'\n"
        wrong = b"value = 'new'\nKEEP = 'changed'\n"
        fixed = b"value = 'new'\nKEEP = 'untouched'\n"
        instruction = 'Correct value; witness: example_read returns {"value": "new"}.'
        report = "The documented example_read response uses the corrected value and preserves KEEP."
        sketch = {"name": "Example", "tools": [], "entities": [
            {"name": "Record", "lifecycle": "Retire the old contribution before replacement."}]}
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
        private_revision_generator._run_stage = stage
        result = _revise_private(private_revision_generator, tmp_path, source=baseline, feedback=instruction, research_report=report, sketch=sketch,
                        scope={"value"}, scope_exact=True)

        assert result.admission["admitted"] and result.source == fixed
        assert len(prompts) == 2
        # Only the corrected candidate reaches import, registration and runtime probes.
        assert loaded == [fixed] and checked == [True]
        assert len(_RevisionManager.instances[0].registered) == 2

    def test_revision_factory_cannot_generate_or_construct_runtime(self, private_revision_generator, monkeypatch):
        private_revision_generator.config.agent_settings = {
            role: {"model": role} for role in ("research", "draft", "code", "judge", "critique", "review")
        }

        def model(_self, name, **_kwargs):
            return name

        monkeypatch.setattr(EnvGen, "_load_model", model)
        monkeypatch.setattr(module, "Agent", lambda **kwargs: SimpleNamespace(**kwargs))
        monkeypatch.setattr(module, "ToolManager", lambda **_kwargs: pytest.fail("The factory must not load a runtime"))
        editor = EnvGen.for_evolution(private_revision_generator.config)

        assert editor.tool_manager is None
        with pytest.raises(RuntimeError, match="revision-only"):
            asyncio.run(editor.gen())

    def test_checker_exception_blocks_admission(self, private_revision_generator, monkeypatch, tmp_path, checker="run_checks"):
        originals = _private_revision_files(private_revision_generator)

        def unavailable(*_args):
            raise RuntimeError("Required validation could not execute")

        monkeypatch.setattr(module, checker, unavailable)
        result = _revise_private(private_revision_generator, tmp_path)
        assert result.admission["admitted"] is False
        assert result.admission["outcome"] == "aborted"
        assert "Required validation could not execute" in result.admission["reason"]
        assert _private_revision_files(private_revision_generator) == originals
        assert _RevisionManager.instances[0].unregistered == ["Example", "Example"]
        assert not list((tmp_path / "staging").rglob("*.py"))

    def test_uncleared_prejudge_findings_cannot_be_overridden_by_judge_pass(self, private_revision_generator, monkeypatch, tmp_path):
        monkeypatch.setattr(module, "run_checks", lambda *_: ["A rejected call changes state"])
        result = _revise_private(private_revision_generator, tmp_path)
        assert result.admission["admitted"] is False
        assert result.admission["check_findings"] == ["A rejected call changes state"]

    def test_unchanged_source_is_not_an_admitted_evolution(self, private_revision_generator, tmp_path):
        async def no_change(_agent, *, context, **_kwargs):
            context.code_path.write_text(context.code)

        async def nudge(*_args, **_kwargs):
            return None

        async def log(**_kwargs):
            return {}

        private_revision_generator._run_stage, private_revision_generator._run_agent, private_revision_generator.log = no_change, nudge, log
        result = _revise_private(private_revision_generator, tmp_path)
        assert result.source == b"value = 'old'\n"
        assert not result.admission["admitted"] and result.admission["outcome"] == "unchanged"

    @pytest.mark.parametrize("overrides, error", [
        ({"env_name": "../Example"}, ValueError),
        ({"source": "source string"}, TypeError),
        ({"sketch": {"name": "Other"}}, ValueError),
        ({"feedback": ""}, ValueError),
        ({"guidelines": [""]}, ValueError),
    ])
    def test_invalid_revision_inputs_do_not_create_runtime(self, private_revision_generator, tmp_path, overrides, error):
        with pytest.raises(error):
            _revise_private(private_revision_generator, tmp_path, **overrides)
        assert not (tmp_path / "staging").exists()
        assert _RevisionManager.instances == []

    @pytest.mark.parametrize("baseline,old,new,binding", [
        (b"from math import sqrt\nvalue = 'old'\n", b"import sqrt", b"import floor as sqrt", "sqrt"),
        (b"class Example:\n    RATE = LIMIT = 2\n", b"LIMIT = 2", b"LIMIT = 2\n    LIMIT = 3", "Example.LIMIT"),
    ])
    def test_binding_revisions_block_the_real_revision_path(self, private_revision_generator, tmp_path, baseline, old, new, binding):
        edits = iter(range(3))

        async def stage(_agent, *, context, **_kwargs):
            context.code_path.write_bytes(baseline.replace(old, new)
                                          + f"# candidate {next(edits)}\n".encode())

        private_revision_generator._run_stage = stage
        originals = _private_revision_files(private_revision_generator)
        result = _revise_private(private_revision_generator, tmp_path, source=baseline, scope=set(), additive=True)
        assert not result.admission["admitted"] and binding in result.admission["reason"]
        assert _private_revision_files(private_revision_generator) == originals

    @pytest.mark.parametrize("additive", [False, True])
    def test_only_an_additive_revision_may_add_tools(self, private_revision_generator, monkeypatch, tmp_path, additive):
        contracts = iter([{"tools": {"example_read": {}}, "state": []}])
        monkeypatch.setattr(module, "public_contract",
                            lambda *_: next(contracts, {"tools": {"example_read": {}, "example_list": {}}, "state": []}))
        edits = iter(range(10))

        async def stage(_agent, *, id, context, **_kwargs):
            context.code_path.write_text(f"value = 'new{next(edits)}'\n", encoding="utf-8")

        private_revision_generator._run_stage = stage
        result = _revise_private(private_revision_generator, tmp_path, additive=additive)
        assert result.admission["admitted"] is additive

    def test_revision_reconciles_runtime_tools_and_parameters_without_rewriting_draft(self, tmp_path, monkeypatch):
        private_revision_generator, _folder, sketch = _catalog_setup(tmp_path)
        original = deepcopy(sketch)

        async def drive(worker, context):
            context.code = CATALOG_REVISED
            context.code_path.write_text(CATALOG_REVISED)
            assert worker.tool_manager.register_server("Counter", str(context.code_path))
            context.state = EnvGenState.Terminated

        monkeypatch.setattr(EnvGen, "_drive", drive)
        candidate = asyncio.run(private_revision_generator.revise(
            env_name="Counter", source=CATALOG_SOURCE.encode(), sketch=sketch,
            feedback="Correct the increment and expose a read.", staging_folder=tmp_path / "staging",
            additive=True,
        ))

        assert candidate.admission["admitted"], candidate.admission
        tools = {tool["name"]: tool for tool in candidate.sketch["tools"]}
        assert set(tools) == {"add", "inspect"}
        assert tools["add"]["parameters"][0]["name"] == "amount"
        assert tools["add"]["parameters"][0]["required"] is True
        assert tools["add"]["behavior"] == original["tools"][0]["behavior"]
        assert sketch == original
        # revise() still publishes nothing.
        assert (private_revision_generator.config.sketch_folder / "Counter.json").read_text() == json.dumps(original)

    @pytest.mark.parametrize("failure", [False, True])
    def test_evolution_commits_or_rolls_back_the_reconciled_catalog_with_source(self, tmp_path, monkeypatch, failure):
        private_revision_generator, folder, sketch = _catalog_setup(tmp_path)
        _, entries, baselines = private_revision_generator._shared_environments(folder)
        published = {**sketch, "tools": [
            {"name": "add", "behavior": sketch["tools"][0]["behavior"],
             "parameters": [{"name": "amount", "type": "integer", "required": True}]},
            {"name": "inspect", "parameters": []},
        ]}
        candidate = CandidateRevision("Counter", CATALOG_REVISED.encode(), published, {"admitted": True})
        source_path = private_revision_generator.config.tool_folder / "Counter.py"
        sketch_path = private_revision_generator.config.sketch_folder / "Counter.json"
        original_sketch = sketch_path.read_bytes()
        original_registry = private_revision_generator.config.environment_config_path.read_bytes()
        judge_path = private_revision_generator.config.judge_folder / "Counter.json"
        if failure:
            real_atomic = library.atomic_bytes

            def fail_judge(path, value):
                if path == judge_path and not getattr(fail_judge, "failed", False):
                    fail_judge.failed = True
                    raise OSError("injected judge write failure")
                return real_atomic(path, value)

            monkeypatch.setattr(library, "atomic_bytes", fail_judge)

        def publish():
            return private_revision_generator._publish_revision(
                folder, "Counter", CATALOG_SOURCE.encode(), entries["Counter"], baselines["Counter"], candidate,
                {"passed": True}, EvolutionDecision("extend", "Counter", "Expose the read"),
            )

        if failure:
            with pytest.raises(OSError, match="injected judge write failure"):
                publish()
            assert source_path.read_bytes() == CATALOG_SOURCE.encode()
            assert sketch_path.read_bytes() == original_sketch
            assert private_revision_generator.config.environment_config_path.read_bytes() == original_registry
            assert not judge_path.exists()
            assert not library.pending_receipt(private_revision_generator.config.tool_folder).exists()
        else:
            result = publish()
            assert result.outcome == "published", result
            assert source_path.read_bytes() == CATALOG_REVISED.encode()
            assert json.loads(sketch_path.read_bytes()) == published
            assert (folder / "envs" / "Counter.py").read_text() == CATALOG_SOURCE

    def test_exact_schema_delta_matches_native_requiredness_change(self, tmp_path):
        from src.gen.env_gen.checks import contract_drift, public_contract
        from src.tools.tool_manager import ToolManager
        from src.utils.tool_result import is_tool_error

        sources = [CATALOG_SOURCE, CATALOG_SOURCE.replace("amount: int", "amount: int = 0").replace("amount + 1", "amount")]
        contracts, results = [], []
        for index, source in enumerate(sources):
            path = tmp_path / f"counter_{index}.py"
            path.write_text(source)
            manager = ToolManager(builtin_config_path="")
            try:
                assert manager.register_server("Counter", str(path))
                contracts.append(public_contract(manager, "Counter"))
                manager.get_or_create_client("Counter-contract", {})
                results.append(manager.call_tool("Counter-contract", "counter_add", {}))
                manager.close_client("Counter-contract")
            finally:
                manager.shutdown()

        assert is_tool_error(results[0]) and not is_tool_error(results[1])
        before, after = contracts
        delta = [{"path": ["tools", "counter_add", "required"], "before_present": True,
                  "before": before["tools"]["counter_add"]["required"],
                  "after_present": "required" in after["tools"]["counter_add"],
                  "after": after["tools"]["counter_add"].get("required")}]
        wrong = deepcopy(delta)
        wrong[0].update(after_present=True, after=["amount"])
        assert contract_drift(before, after)
        assert contract_drift(before, after, schema_delta=wrong)
        assert not contract_drift(before, after, schema_delta=delta)




@pytest.mark.parametrize("mode", ["seed", "advance"])
def test_scoped_authoring_witness_replays_approved_and_refused_edits(tmp_path, mode):
    from src.gen.env_gen.evolve import local_regression
    from src.gen.env_gen.validation import _witness
    from src.tools.tool_manager import ToolManager

    def edit(value):
        return {"tool": "author_apply_changes", "mode": mode, "arguments": {"edits": [
            {"env": "Counter", "op": "replace", "path": "/value", "value": value}]}}
    regression = {"authoring_member": "Counter", "calls": [edit(2), edit(-1), {"tool": "counter_get", "arguments": {}}],
                  "assertions": [{"target": "result", "call": 0, "path": ["applied"], "equals": True, "preserve": True},
                                 {"target": "result", "call": 1, "path": ["applied"], "equals": False},
                                 {"target": "result", "call": 2, "path": ["value"], "equals": 2}]}
    assert local_regression("Counter", regression) == regression
    for fixed in (False, True):
        manager = ToolManager(builtin_config_path="")
        try:
            path = tmp_path / "Counter.py"
            source = SOURCE + '\nAUTHORING_POLICY = {"seed":["/value"],"advance":["/value"]}\n'
            if fixed:
                source += 'def validate_authoring(before, after, mode):\n    if after["value"] < 0: raise ValueError("negative")\n'
            path.write_text(source)
            assert manager.register_server("Counter", str(path))
            result = _witness(manager, regression, {"Counter": manager.default_world("Counter")})
            assert result["passed"] is fixed and result["assertions"][0]
        finally:
            manager.shutdown()


def test_authoring_upsert_witness_requires_separate_key():
    from src.gen.env_gen.validation import witness_spec

    edit = {"env": "Counter", "op": "upsert", "path": "/records/R1", "value": {"id": "R1"}}
    call = {"tool": "author_apply_changes", "mode": "seed", "arguments": {"edits": [edit]}}
    case = {"authoring_member": "Counter", "calls": [call], "assertions": [
        {"target": "result", "call": 0, "path": ["applied"], "equals": False}]}
    with pytest.raises(ValueError, match="separate row key"):
        witness_spec(case, members=["Counter"], new_plan=True)
    witness_spec(case, members=["Counter"])  # 已保存的回放沿用当时的请求形状。
    edit.update(path="/records", key="R1")
    witness_spec(case, members=["Counter"], new_plan=True)


@pytest.mark.parametrize("counter_assertion,widen,expected", [(True, False, True), (False, False, False),
                                                            (True, True, False)])
def test_counter_offset_repair_requires_its_own_witness_and_fixed_permissions(fixture, counter_assertion, widen, expected):
    baseline = FIXED.replace("value: int = 0", 'value: int = 0\n    seq: int = 0\n    rows: dict = {}')
    baseline = baseline.replace("self.config.value += amount", 'self.config.rows["R1"] = {"id": "R1"}\n'
                                '        self.config.seq = 1\n        self.config.value += amount + 1')
    baseline += ('\nAUTHORING_POLICY = {"seed":["/value"], "advance":[], "collections":'
                 '{"/rows":{"key":"id", "counter":"/seq", "counter_prefix":"R"}}}\n')
    candidate = baseline.replace('"counter_prefix":"R"', '"counter_prefix":"R", "counter_offset":0')
    candidate = candidate.replace("self.config.value += amount + 1", "self.config.value += amount")
    if widen:
        candidate = candidate.replace('"advance":[]', '"advance":["/value"]')
    decision = deepcopy(fixture.decision)
    regression = decision.regression
    regression.update(scope=["Counter.add", "AUTHORING_POLICY"], authoring_member="Counter")
    regression["calls"].append({"tool": "author_apply_changes", "mode": "seed", "arguments": {"edits": [
        {"env": "Counter", "op": "replace", "path": "/value", "value": 2}]}})
    if counter_assertion:
        regression["assertions"].append({"target": "state", "path": ["Counter", "seq"], "equals": 1})
    staging = fixture.tmp / "offset"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", baseline.encode(),
                                replace(fixture.candidate, source=candidate.encode()), decision, staging, [])
    assert report["passed"] is expected, report
    if not expected:
        assert ("permissions" if widen else "state assertion on each counter") in report["reason"]


def test_counter_proof_can_extend_only_the_unchanged_authoring_witness(fixture):
    from dataclasses import asdict
    from src.gen.env_gen.evolve import parse_decision

    previous = deepcopy(fixture.decision)
    previous.regression["authoring_member"] = "Counter"
    previous.regression["calls"].append({"tool": "author_apply_changes", "mode": "seed", "arguments": {"edits": [
        {"env": "Counter", "op": "replace", "path": "/value", "value": 2}]}})
    amended = asdict(previous)
    amended["regression"]["scope"].append("AUTHORING_POLICY")
    amended["regression"]["assertions"].append({"target": "state", "path": ["Counter", "seq"], "equals": 1})
    existing = (SOURCE + '\nAUTHORING_POLICY = {"seed": ["/value"], "advance": []}\n').encode()
    def parse():
        return parse_decision(amended, fixture.folder, {"Counter": existing}, ("repair",),
                              previous=previous, allow_authoring=True)
    assert parse().regression == amended["regression"]
    amended["regression"]["assertions"][0]["equals"] = 3
    with pytest.raises(ModelOutputValidationError, match="validation correction"):
        parse()



@pytest.mark.asyncio
async def test_published_local_witness_blocks_later_collateral_regression(fixture, monkeypatch):
    gen = _generator(fixture, monkeypatch)
    regression = fixture.decision.regression
    regression["calls"].insert(0, {"tool": "counter_get", "arguments": {}})
    for assertion in regression["assertions"]:
        if assertion["target"] == "result":
            assertion["call"] += 1
    regression["assertions"].append({"target": "result", "call": 0, "path": ["value"],
                                    "equals": 0, "preserve": True})
    assert (await gen.evolve(fixture.folder)).outcome == "published"
    saved = json.loads(gen._evolution_path("Counter").read_text())["revisions"][-1]["regression"]
    source = FIXED.replace(
        '"""Read the current counter without mutation."""\n        return {"value": self.config.value}',
        '"""Read the current counter without mutation."""\n        return {"value": self.config.value + 1}')
    decision = deepcopy(fixture.decision)
    decision.regression["scope"].append("Counter.get")
    # The repair's own witness concerns the increment; the previously published opening read
    # is protected independently by retained history.
    decision.regression["calls"].pop(0)
    decision.regression["assertions"].pop()
    for assertion in decision.regression["assertions"]:
        if assertion["target"] == "result":
            assertion["call"] -= 1
    staging = fixture.tmp / "preservation"
    staging.mkdir()
    candidate = CandidateRevision("Counter", source.encode(), fixture.sketch, {"admitted": True})
    report = validate_candidate(fixture.folder, "Counter", SOURCE.encode(), candidate, decision, staging, [],
                                regressions=[saved, saved])
    assert report["checks"]["regression"] == "passed"
    assert report["passed"] is False and report["failure_stage"] == "preservation"


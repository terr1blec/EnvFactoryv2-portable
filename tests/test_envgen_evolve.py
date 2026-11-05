"""Offline integration checks with real tool loading/execution and stubbed LLM stages."""
import asyncio
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.gen import GenContextManager, GenLogger
from src.gen.env_gen import CandidateRevision, EnvGen, EnvGenConfig
import src.gen.env_gen.evolve as evo_module
import src.gen.env_gen.library as library
from src.gen.env_gen.evolve import (DEFECT_ACTIONS, EvolutionDecision, EvolutionResult, EvolveContext, parse_decision,
                                    saved_world)
from src.gen.env_gen.library import pending_receipt, recover_pending_publication
from src.utils.decorator import ModelOutputError, ModelOutputValidationError
from src.gen.env_gen.validation import validate_candidate
from src.tools.tool_manager import ToolManager


SOURCE = '''from typing import List
from pydantic import BaseModel
from src.utils.decorator import tool

class CounterState(BaseModel):
    value: int = 0

DATABASE_SCHEMA: List[type[BaseModel]] = [CounterState]

class Counter:
    def __init__(self, config: dict):
        self.config = CounterState(**(config or {}))

    @tool
    def add(self, amount: int) -> dict:
        """Increment by a nonnegative amount.

        Args:
            amount: Nonnegative integer to add.
        """
        if amount < 0:
            return {"error": "negative amount"}
        self.config.value += amount + 1
        return {"value": self.config.value}

    @tool
    def get(self) -> dict:
        """Read the current counter without mutation."""
        return {"value": self.config.value}

TOOL_CLASS = Counter
'''
FIXED = SOURCE.replace("amount + 1", "amount")


@pytest.fixture
def fixture(tmp_path):
    folder = tmp_path / "task" / "batch_0000"
    (folder / "envs").mkdir(parents=True)
    (folder / "envs" / "Counter.py").write_text(SOURCE)
    shared = tmp_path / "envs"
    for name in ("tools", "sketches", "judges", "research"):
        (shared / name).mkdir(parents=True)
    source_path = shared / "tools" / "Counter.py"
    source_path.write_text(SOURCE)
    sketch = {"name": "Counter", "tools": [
        {"name": "add", "behavior": "increments counter, rejects negatives"},
        {"name": "get", "behavior": "read-only, state unchanged"}], "guidelines": []}
    (shared / "sketches" / "Counter.json").write_text(json.dumps(sketch))
    registry = tmp_path / "configs" / "environments.json"
    registry.parent.mkdir()
    registry.write_text(json.dumps({"Counter": {"path": str(source_path), "mode": "complex",
                                               "code_sha256": hashlib.sha256(SOURCE.encode()).hexdigest()},
                                    "Unrelated": {"path": "unrelated.py", "preserve": True}}))
    (folder / "run.json").write_text(json.dumps({"batch_id": folder.name, "valid_tasks": 1,
        "environment_bindings": {"Counter": {"path": "envs/Counter.py", "source_path": str(source_path)}}}))
    (folder / "status.json").write_text(json.dumps({"outcome": "failed"}))
    evidence = folder / "logs" / "QueryGen" / "tool.json"
    evidence.parent.mkdir(parents=True)
    evidence.write_text('{"tool": "counter_add", "amount": 2, "actual": 3, "intended": 2}')
    config = EnvGenConfig(evolve=True, environment_config_path=registry, log_folder=folder / "logs" / "EnvEvo",
        tool_folder=shared / "tools", sketch_folder=shared / "sketches", research_folder=shared / "research",
        judge_folder=shared / "judges", temp_folder=tmp_path / "temp", rejected_folder=tmp_path / "rejected",
        max_evolve_actions=1, max_evolve_repairs=0, evolve_review=False)
    decision = EvolutionDecision("repair", "Counter", "add increments by one too much",
        [{"path": "logs/QueryGen/tool.json", "detail": "2 became 3 against the documented increment"}],
        ["Adding 2 increases value by exactly 2"], ["Reject negative increments and preserve get"],
        {"scope": ["Counter.add"], "initial_state": {}, "calls": [{"tool": "counter_add", "arguments": {"amount": 2}}],
         "assertions": [{"target": "result", "call": 0, "path": "/value", "equals": 2},
                        {"target": "state", "path": "/Counter/value", "equals": 2}]})
    candidate = CandidateRevision("Counter", FIXED.encode(), sketch, {"admitted": True})
    return SimpleNamespace(folder=folder, config=config, decision=decision, candidate=candidate,
                           source_path=source_path, sketch=sketch, registry=registry, tmp=tmp_path,
                           receipt=pending_receipt(shared / "tools"), shared=shared)


LIBRARY = {"tools", "sketches", "judges", "research", "evolution"}


def _reports(fixture):
    return max((fixture.folder / "reports/environments").iterdir(), key=lambda p: p.stat().st_mtime_ns)


def _bare(config):
    """An offline EnvGen for evolution: no models, no runtime; stages are stubbed by the caller."""
    gen = EnvGen.__new__(EnvGen)
    gen.config, gen.revision_only, gen.tool_manager = config, True, None
    gen.logger = GenLogger(config.log_folder, "EnvEvo")
    gen.context_manager = GenContextManager()

    async def flush(*_tags):
        return None

    gen.dump_pending_logs = flush
    return gen


def _generator(f, monkeypatch, candidate=None):
    gen = _bare(f.config)

    async def critique(*_args, **_kwargs):
        return [parse_decision(json.loads(json.dumps(f.decision.__dict__)), f.folder, {"Counter"}, DEFECT_ACTIONS)]

    async def revise(**kwargs):
        assert kwargs["source"] == SOURCE.encode()
        assert f.source_path.read_text() == SOURCE
        return candidate or f.candidate

    gen._critique, gen.revise = critique, revise
    return gen


def test_critique_uses_context_and_retries_invalid_output(fixture):
    gen = _bare(fixture.config)
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    context = EvolveContext(id=fixture.folder.name)
    calls = []
    async def stage(*args, **kwargs):
        assert kwargs["context"] is context
        gen.context_manager.remember_prompt_contract(context.id, "CritiqueAgent", "contract")
        calls.append(kwargs["build_prompt"]())
        if len(calls) == 1:
            return {"decision": "invalid JSON"}
        return {"decision": {"action": "unchanged", "reason": "No environment defect"}}
    gen._run_stage = stage
    [result] = asyncio.run(gen._critique(context, fixture.folder, {}, {
        "Counter": {"source": SOURCE, "sketch": fixture.sketch}}, DEFECT_ACTIONS, "defects"))
    assert result.action == "unchanged" and len(calls) == 2
    gen.context_manager.close_session(context.id)


def test_real_regression_fails_before_and_passes_after(fixture):
    staging = fixture.tmp / "staging"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", SOURCE.encode(), fixture.candidate,
                                fixture.decision, staging, [])
    assert report["passed"], report
    assert report["regression"]["baseline"]["passed"] is False
    assert report["regression"]["candidate"]["passed"] is True


def test_whole_result_assertion_and_preserved_permissions(fixture):
    staging = fixture.tmp / "staging"
    staging.mkdir()
    regression = {**fixture.decision.regression, "assertions": [
        {"target": "result", "call": 0, "path": "", "equals": {"value": 2}}]}
    decision = replace(fixture.decision, regression=regression)
    report = validate_candidate(fixture.folder, "Counter", SOURCE.encode(), fixture.candidate, decision, staging, [])
    assert report["passed"], report
    candidate = replace(fixture.candidate, source=(FIXED + '\nAUTHORING_POLICY = {"seed": ["/value"], "advance": ["/value"]}\n').encode())
    report = validate_candidate(fixture.folder, "Counter", SOURCE.encode(), candidate, decision, staging, [])
    assert not report["passed"] and "permissions" in report["reason"]


def test_publication_updates_latest_source_and_preserves_frozen_tasks(fixture, monkeypatch):
    result = asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    assert result.outcome == "published", result
    assert fixture.source_path.read_text() == FIXED
    assert (fixture.folder / "envs" / "Counter.py").read_text() == SOURCE
    registry = json.loads(fixture.registry.read_text())
    assert registry["Counter"]["code_sha256"] == hashlib.sha256(FIXED.encode()).hexdigest()
    assert registry["Unrelated"] == {"path": "unrelated.py", "preserve": True}
    assert {path.name for path in fixture.shared.iterdir()} == LIBRARY | {"reports"}
    saved = json.loads((fixture.folder / "run.json").read_text())
    assert saved["valid_tasks"] == 1 and saved["evolution"]["outcome"] == "published"
    history = json.loads((fixture.shared / "evolution" / "Counter.json").read_text())
    assert history["env_name"] == "Counter"
    revision, = history["revisions"]
    assert revision["action"] == "repair" and revision["reason"] == fixture.decision.reason
    assert revision["published_at"].endswith("Z")
    assert revision["trigger_batch"] == fixture.folder.name
    assert revision["trigger_batch_path"] == str(fixture.folder)
    assert revision["before_sha256"] == hashlib.sha256(SOURCE.encode()).hexdigest()
    assert revision["after_sha256"] == hashlib.sha256(FIXED.encode()).hexdigest()
    assert revision["edit_id"] == result.edit_id and revision["run_id"] == evo_module.run_id()
    assert revision["validation"] == result.validation
    # Load real old/new tool modules and exercise them after publication.
    old, new = ToolManager(builtin_config_path=""), ToolManager(builtin_config_path="")
    assert old.register_server("Counter", str(fixture.folder / "envs" / "Counter.py"))
    assert new.register_server("Counter", str(fixture.source_path))
    for manager, expected in ((old, 3), (new, 2)):
        manager.get_or_create_client("Counter-test", {})
        assert json.loads(manager.call_tool("Counter-test", "counter_add", {"amount": 2}))["value"] == expected
        manager.close_client("Counter-test")


def test_wrong_witness_or_unadmitted_candidate_never_publishes(fixture, monkeypatch):
    candidate = replace(fixture.candidate, admission={"admitted": False})
    result = asyncio.run(_generator(fixture, monkeypatch, candidate).evolve(fixture.folder))
    assert result.outcome == "rejected"
    assert fixture.source_path.read_text() == SOURCE
    assert {path.name for path in fixture.shared.iterdir()} == LIBRARY
    assert not (fixture.shared / "evolution" / "Counter.json").exists()


@pytest.mark.parametrize("retries", [0, 1])
def test_publication_keeps_detailed_evidence_in_task_logs_and_candidate_sketch(fixture, monkeypatch, retries):
    fixture.config = replace(fixture.config, max_evolve_repairs=retries)
    sketch_path = fixture.config.sketch_folder / "Counter.json"
    result = asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    assert result.outcome == "published", result
    assert not fixture.receipt.exists()
    assert json.loads(sketch_path.read_bytes()) == fixture.candidate.sketch
    detailed = json.loads((fixture.folder / result.validation["path"]).read_text())
    assert "regression" in detailed and "regression" not in result.validation
    admission = json.loads((fixture.config.judge_folder / "Counter.json").read_text())
    assert admission["validation"] == result.validation
    assert "revisions" not in admission
    report, = fixture.config.report_folder.glob("environments/Counter/*/evolve.json")
    index = json.loads(report.read_text())
    assert index["edit_id"] == result.edit_id
    detail = fixture.folder / index["artifact_path"]
    if retries:
        assert detail.name == "000" and detail.parent.name == "attempts"
    assert (detail / "candidate.py").read_text() == fixture.source_path.read_text()
    assert json.loads((detail / "result.json").read_text())["edit_id"] == result.edit_id


def test_publication_appends_twice_and_migrates_existing_judge_history(fixture, monkeypatch):
    judge_path = fixture.config.judge_folder / "Counter.json"
    legacy = {"action": "extend", "run_id": "earlier", "code_sha256": "old-hash"}
    judge_path.write_text(json.dumps({"env_name": "Counter", "guidelines": ["keep negatives rejected"],
                                      "judge": {"decision": True}, "revisions": [legacy]}))
    gen = _generator(fixture, monkeypatch)
    first = asyncio.run(gen.evolve(fixture.folder))
    assert first.outcome == "published", first
    history_path = fixture.shared / "evolution" / "Counter.json"
    first_history = json.loads(history_path.read_text())
    assert first_history["revisions"][0] == legacy
    admission = json.loads(judge_path.read_text())
    assert admission["judge"] == {"decision": True} and "revisions" not in admission

    # A later batch uses the newly admitted source; the first task's frozen code stays untouched.
    next_batch = fixture.folder.with_name("batch_0001")
    (next_batch / "envs").mkdir(parents=True)
    (next_batch / "envs" / "Counter.py").write_text(FIXED)
    (next_batch / "run.json").write_text('{"valid_tasks": 2}')
    _, entries, baseline = gen._shared_environments(next_batch)
    candidate = replace(fixture.candidate, source=(FIXED + "\n# Updated documentation\n").encode())
    second = gen._publish_revision(next_batch, "Counter", FIXED.encode(), entries["Counter"],
                                   baseline["Counter"], candidate, {"passed": True},
                                   replace(fixture.decision, action="clarify", reason="Explain the counter"))
    assert second.outcome == "published", second
    history = json.loads(history_path.read_text())
    assert history["revisions"][:2] == first_history["revisions"]
    assert len(history["revisions"]) == 3
    last = history["revisions"][-1]
    assert last["before_sha256"] == history["revisions"][-2]["after_sha256"]
    assert last["after_sha256"] == hashlib.sha256(candidate.source).hexdigest()
    assert last["edit_id"] != first.edit_id and last["edit_id"] == second.edit_id
    assert (fixture.folder / "envs" / "Counter.py").read_text() == SOURCE
    assert json.loads((next_batch / "run.json").read_text())["valid_tasks"] == 2


@pytest.mark.parametrize("field,value", [
    ("action", []), ("environment", ["Counter"]), ("evidence", 1),
    ("preserve", {}), ("required_behavior", [""]), ("regression", []),
    ("evidence", [{"path": "logs/QueryGen/tool.json", "detail": ["bad type"]}]),
])
def test_malformed_decision_fields_use_output_retries(fixture, field, value):
    gen = _bare(fixture.config)
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    context = EvolveContext(id=fixture.folder.name)
    calls = []

    async def stage(*args, **kwargs):
        gen.context_manager.remember_prompt_contract(context.id, "CritiqueAgent", "contract")
        calls.append(1)
        if len(calls) == 1:
            return {"decision": {**fixture.decision.__dict__, field: value}}
        return {"decision": {"action": "unchanged", "reason": "Corrected response"}}

    gen._run_stage = stage
    [result] = asyncio.run(gen._critique(context, fixture.folder, {}, {
        "Counter": {"source": SOURCE, "sketch": fixture.sketch}}, DEFECT_ACTIONS, "defects"))
    assert result.action == "unchanged" and len(calls) == 2
    gen.context_manager.close_session(context.id)


@pytest.mark.parametrize("failure", ["flush", "result"])
def test_trace_failure_does_not_hide_successful_publication(fixture, monkeypatch, failure):
    gen = _generator(fixture, monkeypatch)

    async def fail_trace(*args):
        saved = json.loads((fixture.folder / "run.json").read_text())
        assert saved["evolution"]["outcome"] == "published"
        raise OSError("trace disk error")

    if failure == "flush":
        gen.dump_pending_logs = fail_trace
    else:
        real_write = evo_module.atomic_bytes

        def fail_result(path, value):
            if path == _reports(fixture) / "result.json":
                raise OSError("result log disk error")
            real_write(path, value)

        monkeypatch.setattr(evo_module, "atomic_bytes", fail_result)
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "published"
    assert fixture.source_path.read_text() == FIXED
    saved = json.loads((fixture.folder / "run.json").read_text())
    assert saved["evolution"] == result.to_dict()
    assert saved["evolution"]["edit_id"] and saved["evolution"]["source_hashes"]


def test_publication_metadata_failure_rolls_back_source(fixture, monkeypatch):
    real_write = library.atomic_bytes
    registry_before = fixture.registry.read_bytes()
    original_run = json.loads((fixture.folder / "run.json").read_text())

    def fail_published(path, value):
        real_write(path, value)
        if path == fixture.folder / "run.json" and json.loads(value).get("evolution", {}).get("outcome") == "published":
            raise OSError("outcome disk error")

    monkeypatch.setattr(library, "atomic_bytes", fail_published)
    result = asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    assert result.outcome == "failed"
    assert fixture.source_path.read_text() == SOURCE
    assert fixture.registry.read_bytes() == registry_before
    assert not (fixture.shared / "evolution" / "Counter.json").exists()
    assert not (fixture.config.judge_folder / "Counter.json").exists()
    saved = json.loads((fixture.folder / "run.json").read_text())
    assert {key: value for key, value in saved.items() if key != "evolution"} == original_run
    assert saved["evolution"]["outcome"] == "failed"
    assert not fixture.receipt.exists()


def test_interrupted_run_metadata_blocks_critique_and_revision(fixture, monkeypatch):
    metadata = json.loads((fixture.folder / "run.json").read_text())
    (fixture.folder / "run.json").write_text(json.dumps({**metadata, "generation_outcome": "interrupted"}))
    gen = _bare(fixture.config)
    gen._critique = lambda *_: pytest.fail("interrupted attempt was critiqued")
    gen.revise = lambda **_: pytest.fail("interrupted attempt was revised")
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "failed" and "interrupted" in result.reason
    assert fixture.source_path.read_text() == SOURCE


def test_required_checker_exception_blocks_publication(fixture, monkeypatch):
    import src.gen.env_gen.validation as validation
    monkeypatch.setattr(validation, "run_checks", lambda *_: (_ for _ in ()).throw(RuntimeError("checker broke")))
    result = asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    # The baseline check runs before revision, so a broken checker stops the edit there.
    assert result.outcome == "failed" and "checker broke" in result.reason
    assert fixture.source_path.read_text() == SOURCE


def test_decision_wrapper_is_unwrapped(fixture):
    raw = {"decision": json.loads(json.dumps(fixture.decision.__dict__))}
    assert parse_decision(raw, fixture.folder, {"Counter"}, DEFECT_ACTIONS).action == "repair"
    assert parse_decision(json.dumps(raw), fixture.folder, {"Counter"}, DEFECT_ACTIONS).environment == "Counter"


def test_missing_evidence_or_extension_decision_is_rejected(fixture):
    bad = {**fixture.decision.__dict__, "evidence": [{"path": "../missing", "detail": "guess"}]}
    with pytest.raises(ValueError):
        parse_decision(bad, fixture.folder, {"Counter"}, DEFECT_ACTIONS)
    with pytest.raises(ValueError):
        parse_decision({**fixture.decision.__dict__, "action": "extension"}, fixture.folder, {"Counter"}, DEFECT_ACTIONS)


def test_replacement_failure_rolls_back_all_files(fixture, monkeypatch):
    real = library.atomic_bytes
    registry_before = fixture.registry.read_bytes()
    def fail_history_once(path, value):
        if path.parent.name == "evolution" and not getattr(fail_history_once, "failed", False):
            fail_history_once.failed = True
            raise OSError("injected publication failure")
        real(path, value)
    monkeypatch.setattr(library, "atomic_bytes", fail_history_once)
    result = asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    assert result.outcome == "failed" and "injected" in result.reason
    assert fixture.source_path.read_text() == SOURCE
    assert fixture.registry.read_bytes() == registry_before
    assert not (fixture.config.judge_folder / "Counter.json").exists()
    assert not (fixture.shared / "evolution" / "Counter.json").exists()
    assert not fixture.receipt.exists()


def test_crash_receipt_recovers_before_the_next_batch(fixture, monkeypatch):
    real = library.atomic_bytes
    run_path = fixture.folder / "run.json"
    original_run = json.loads(run_path.read_text())
    def crash_after_source(path, value):
        if path == fixture.registry.resolve():
            raise SystemExit("simulated process death")
        real(path, value)
    # Simulate an uncatchable kill: leave receipt and partially replaced source.
    monkeypatch.setattr(library, "atomic_bytes", crash_after_source)
    monkeypatch.setattr(library, "_restore", lambda *_: (_ for _ in ()).throw(SystemExit("killed")))
    with pytest.raises(SystemExit):
        asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    assert fixture.source_path.read_text() == FIXED
    assert (fixture.shared / "evolution" / "Counter.json").is_file()
    assert fixture.receipt.exists()
    receipt = json.loads(fixture.receipt.read_text())
    assert str(run_path.resolve()) in {entry["path"] for entry in receipt["files"]}
    monkeypatch.undo()
    assert recover_pending_publication(fixture.registry, fixture.config.tool_folder)
    assert fixture.source_path.read_text() == SOURCE
    assert not (fixture.shared / "evolution" / "Counter.json").exists()
    saved = json.loads(run_path.read_text())
    assert {key: value for key, value in saved.items() if key != "evolution"} == original_run
    assert saved["evolution"]["outcome"] == "failed"
    assert saved["evolution"]["edit_id"] == receipt["edit_id"]
    assert not fixture.receipt.exists()


def test_a_commit_heals_a_receipt_left_by_a_dead_committer(fixture, monkeypatch):
    real = library.atomic_bytes
    def crash_after_source(path, value):
        if path == fixture.registry.resolve():
            raise SystemExit("simulated process death")
        real(path, value)
    monkeypatch.setattr(library, "atomic_bytes", crash_after_source)
    monkeypatch.setattr(library, "_restore", lambda *_: (_ for _ in ()).throw(SystemExit("killed")))
    with pytest.raises(SystemExit):
        asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    monkeypatch.undo()
    # An admission in another process never called recover first; its commit restores the dead receipt itself
    other = fixture.config.tool_folder / "Other.py"
    assert library.commit(fixture.config.tool_folder, fixture.registry, {other: b"x = 1\n"},
                          lambda registry: {**registry, "Other": {"path": str(other)}}) == ""
    assert fixture.source_path.read_text() == SOURCE and other.read_bytes() == b"x = 1\n"
    assert not fixture.receipt.exists() and "Other" in json.loads(fixture.registry.read_text())


def test_active_attempt_cannot_evolve(fixture, monkeypatch):
    (fixture.folder / "status.json").write_text('{"outcome":"running"}')
    result = asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    assert result.outcome == "failed" and "active" in result.reason
    assert fixture.source_path.read_text() == SOURCE


def test_stale_shared_edit_is_not_overwritten(fixture, monkeypatch):
    gen = _generator(fixture, monkeypatch)
    revise = gen.revise

    async def change_during_revision(**kwargs):
        candidate = await revise(**kwargs)
        fixture.source_path.write_text(SOURCE + "\n# other change\n")
        return candidate

    gen.revise = change_during_revision
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "rejected" and "Stale edit" in result.reason
    assert fixture.source_path.read_text().endswith("# other change\n")
    assert json.loads((fixture.folder / "run.json").read_text())["evolution"]["outcome"] == "rejected"


@pytest.mark.parametrize("existing", [False, True])
def test_stale_history_is_not_overwritten(fixture, monkeypatch, existing):
    history_path = fixture.shared / "evolution" / "Counter.json"
    if existing:
        history_path.write_text('{"env_name": "Counter", "revisions": []}')
    gen = _generator(fixture, monkeypatch)
    revise = gen.revise
    concurrent = {"env_name": "Counter", "revisions": [{"action": "repair", "edit_id": "another-writer"}]}

    async def change_history_during_revision(**kwargs):
        candidate = await revise(**kwargs)
        history_path.write_text(json.dumps(concurrent))
        return candidate

    gen.revise = change_history_during_revision
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "rejected" and "Stale edit" in result.reason
    assert json.loads(history_path.read_text()) == concurrent
    assert fixture.source_path.read_text() == SOURCE


@pytest.mark.parametrize("location", ["evolution", "judges"])
def test_decompose_guard_reads_publication_history_and_legacy_judges(fixture, location):
    path = fixture.shared / location / "Counter.json"
    path.write_text(json.dumps({"revisions": [{"action": "decompose", "run_id": evo_module.run_id()}]}))
    gen = _bare(fixture.config)
    assert gen._decomposed_this_run("Counter")
    path.write_text(json.dumps({"revisions": [{"action": "decompose", "run_id": "old-run"}]}))
    assert not gen._decomposed_this_run("Counter")


def _library_bytes(fixture):
    return {path: path.read_bytes() for path in sorted(fixture.shared.rglob("*")) if path.is_file()} | {
        fixture.registry: fixture.registry.read_bytes()}


@pytest.mark.parametrize("retries", [0, 1])
def test_dry_run_validates_but_changes_nothing_outside_its_logs(fixture, monkeypatch, retries):
    fixture.config = replace(fixture.config, evolve_mode="dry_run", max_evolve_repairs=retries)
    before, run_json = _library_bytes(fixture), (fixture.folder / "run.json").read_bytes()
    gen = _generator(fixture, monkeypatch)
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "would_publish" and result.changed_environments == ["Counter"], result
    assert _library_bytes(fixture) == before
    assert (fixture.folder / "run.json").read_bytes() == run_json
    logs = _reports(fixture)
    saved = {p: p.read_bytes() for p in logs.rglob("*") if p.is_file()}
    second = asyncio.run(gen.evolve(fixture.folder))
    assert second.outcome == "would_publish" and second.artifact_path != result.artifact_path
    assert all(p.read_bytes() == value for p, value in saved.items())
    assert _library_bytes(fixture) == before and (fixture.folder / "run.json").read_bytes() == run_json
    attempt = logs / "attempts/000" if retries else logs
    assert {"decision.json", "validation.json", "revision.diff", "result.json",
            "candidate_sketch.json", "admission.json"} <= {p.name for p in attempt.iterdir()}
    assert (attempt / "baseline.py").read_text() == SOURCE
    assert (attempt / "candidate.py").read_text() == FIXED
    assert result.validation["path"] == str((attempt / "validation.json").relative_to(fixture.folder))
    if retries:
        assert not (logs / "validation.json").exists() and not (logs / "revision.diff").exists()


def test_critique_only_stops_at_the_decision(fixture, monkeypatch):
    fixture.config = replace(fixture.config, evolve_mode="critique_only")
    gen = _generator(fixture, monkeypatch)
    gen.revise = lambda **_: pytest.fail("critique-only run started a revision")
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "proposed" and result.action == "repair" and result.reason.startswith("Counter:")
    assert {p.name for p in (_reports(fixture)).iterdir()} == {"operation.json", "decision.json", "result.json"}


def test_folder_without_run_json_is_critiqued(fixture, monkeypatch):
    (fixture.folder / "run.json").unlink()
    fixture.config = replace(fixture.config, evolve_mode="critique_only")
    result = asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    assert result.outcome == "proposed", result
    assert not (fixture.folder / "run.json").exists()


def test_clean_batch_without_decompose_skips_the_critique(fixture, monkeypatch):
    (fixture.folder / "status.json").write_text(json.dumps({"outcome": "completed"}))
    fixture.config = replace(fixture.config, evolve_actions=list(DEFECT_ACTIONS))
    gen = _bare(fixture.config)
    gen._critique = lambda *_: pytest.fail("clean batch was critiqued without a complexity action")
    gen.revise = lambda **_: pytest.fail("clean batch was revised")
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "unchanged" and "no failure evidence" in result.reason


def test_read_only_mode_refuses_a_pending_publication(fixture, monkeypatch):
    fixture.receipt.write_text("{}")
    fixture.config = replace(fixture.config, evolve_mode="dry_run")
    result = asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    assert result.outcome == "failed" and "pending" in result.reason
    assert fixture.receipt.read_text() == "{}"


HELPER_SOURCE = SOURCE.replace('''        self.config.value += amount + 1
        return {"value": self.config.value}''', '''        return self._bump(amount)

    def _bump(self, amount: int) -> dict:
        self.config.value += _scaled(amount)
        return {"value": self.config.value}

    def _unrelated(self) -> None:
        return None''').replace("TOOL_CLASS = Counter", '''def _scaled(amount: int) -> int:
    return amount + 1

TOOL_CLASS = Counter''')


def test_environment_context_follows_cited_tools_to_their_helpers():
    from src.gen.env_gen.evidence import environment_context
    context = environment_context("Counter", HELPER_SOURCE, {"description": "counter", "tools": [
        {"name": "add", "behavior": "adds"}, {"name": "get", "behavior": "reads"}]},
        '{"call": "counter_add {\\"amount\\": 2}"}', 20000)
    assert set(context["tools"]) == {"counter_add", "counter_get"}
    assert context["tools"]["counter_add"].startswith("(amount: int) Increment")
    assert context["cited_tools"] == ["counter_add"]
    for name in ("def add", "def _bump", "def _scaled", "def __init__", "@tool"):
        assert name in context["code"]
    assert "def get" not in context["code"] and "def _unrelated" not in context["code"]
    assert "class CounterState" in context["state_schema"]
    assert '"adds"' in context["sketch"] and '"reads"' not in context["sketch"]
    uncited = environment_context("Counter", HELPER_SOURCE, {}, "no tools here", 20000)
    assert set(uncited) == {"description", "tools"}


def test_standalone_runner_processes_folders_in_order_with_one_mode(fixture, monkeypatch):
    from scripts.gen import run_envgen
    monkeypatch.chdir(fixture.tmp)
    seen = []

    class FakeEvolution:
        def __init__(self, config):
            self.config = config

        async def evolve(self, folder):
            seen.append((folder.name, self.config.evolve_mode, self.config.evolve, self.config.log_folder,
                         self.config.environment_config_path))
            return EvolutionResult("failed" if len(seen) == 2 else "proposed", "stub")

    monkeypatch.setattr(run_envgen, "EnvGen", SimpleNamespace(for_evolution=FakeEvolution))
    second = fixture.folder.parent / "batch_0001"
    second.mkdir()
    assert asyncio.run(run_envgen.run_evolve([str(fixture.folder), str(second)], "critique_only", fixture.config)) == 1
    assert [item[:3] for item in seen] == [("batch_0000", "critique_only", True), ("batch_0001", "critique_only", True)]
    # A read-only audit logs beside the batch's own evolution record; the registry is the one run_gen evolved
    assert seen[1][3] == second.resolve() / "logs" / "environments" / "critique_only"
    assert seen[1][4] == fixture.registry


def test_requested_envs_lists_unregistered_requests_once(fixture, monkeypatch):
    from scripts.gen import run_envgen
    monkeypatch.setattr(run_envgen, "build_config", lambda *_: SimpleNamespace(environment_config_path=fixture.registry))
    root = fixture.folder.parent
    for name, outcome, env, reason in (("a", "requested", "CounterAuditDesk", "needs audits"),
                                       ("b", "requested", "CounterAuditDesk", "needs audits"),
                                       ("c", "requested", "Counter", "already registered"),
                                       ("d", "published", "Other", "not a request")):
        folder = root / name
        folder.mkdir()
        (folder / "run.json").write_text(json.dumps({"evolution": {
            "outcome": outcome, "changed_environments": [env], "reason": f"{env}: {reason}"}}))
    requests = run_envgen.requested_envs(str(root))
    assert list(requests) == ["CounterAuditDesk"] and requests["CounterAuditDesk"].count("needs audits") == 1


@pytest.mark.parametrize("candidate_extra,outcome", [([], "published"), (["new defect"], "rejected")])
def test_only_findings_the_baseline_lacks_block_a_repair(fixture, monkeypatch, candidate_extra, outcome):
    import src.gen.env_gen.validation as validation

    def checks(manager, env, _writers):
        extra = candidate_extra if manager._servers[env]["path"].endswith("candidate.py") else []
        return ["old finding", *extra]

    monkeypatch.setattr(validation, "run_checks", checks)
    gen = _generator(fixture, monkeypatch)
    inner = gen.revise
    revised = {}

    async def revise(**kwargs):
        revised.update(kwargs)
        return await inner(**kwargs)

    gen.revise = revise
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == outcome, result
    assert revised["accepted_findings"] == ["old finding"]
    assert outcome == "published" or "new defect" in result.reason
    detail = json.loads((_reports(fixture) / "validation.json").read_text())
    assert detail["baseline_findings"] == ["old finding"]


def test_cited_tools_survive_escaped_line_breaks():
    from src.gen.env_gen.evidence import cited_tools
    text = json.dumps({"trace": json.dumps({"error": "Traceback\ncounter_add failed"})})
    assert cited_tools("Counter", SOURCE, text) == ["counter_add"]


def test_unrelated_registry_change_during_revision_still_publishes(fixture, monkeypatch):
    gen = _generator(fixture, monkeypatch)
    revise = gen.revise

    async def register_other(**kwargs):
        candidate = await revise(**kwargs)
        registry = json.loads(fixture.registry.read_text())
        fixture.registry.write_text(json.dumps({**registry, "Other": {"path": "elsewhere.py"}}))
        return candidate

    gen.revise = register_other
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "published", result.reason
    assert set(json.loads(fixture.registry.read_text())) >= {"Counter", "Other"}


def test_critique_retries_an_invalid_witness_opening_before_code(fixture):
    gen = _bare(fixture.config)
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    context = EvolveContext(id=fixture.folder.name)
    prompts = []

    async def stage(*args, **kwargs):
        gen.context_manager.remember_prompt_contract(context.id, "CritiqueAgent", "contract")
        prompts.append(gen.context_manager.get_prompt(context.id, "CritiqueAgent") or kwargs["build_prompt"]())
        regression = {**fixture.decision.regression, "initial_state": {"Counter": {"value": "not a number"}}}
        if len(prompts) == 1:
            return {"decision": {**fixture.decision.__dict__, "regression": regression}}
        return {"decision": fixture.decision.__dict__}

    gen._run_stage = stage
    [result] = asyncio.run(gen._critique(context, fixture.folder, {}, {
        "Counter": {"source": SOURCE, "sketch": fixture.sketch}}, DEFECT_ACTIONS, "defects"))
    assert result.action == "repair" and len(prompts) == 2
    assert result.regression["initial_state"] == {}
    assert "int_parsing" in prompts[1] and "Correct the declarative witness" in prompts[1]
    assert fixture.source_path.read_text() == SOURCE
    gen.context_manager.close_session(context.id)


EXTENDED = SOURCE.replace("TOOL_CLASS = Counter", '''    @tool
    def get_parity(self) -> dict:
        """Read whether the counter is even, without mutation."""
        return {"even": self.config.value % 2 == 0}

TOOL_CLASS = Counter''')
PARITY = {"initial_state": {"Counter": {"value": 4}}, "calls": [{"tool": "counter_get_parity", "arguments": {}}],
          "assertions": [{"target": "result", "call": 0, "path": "/even", "equals": True}]}
RESETTABLE = SOURCE.replace("TOOL_CLASS = Counter", '''    @tool
    def reset(self) -> dict:
        """Set the counter back to zero."""
        self.config.value = 0
        return {"value": 0}

TOOL_CLASS = Counter''')
RESET = {"initial_state": {"Counter": {"value": 4}}, "calls": [{"tool": "counter_reset", "arguments": {}}],
         "assertions": [{"target": "state", "path": "/Counter/value", "equals": 0}]}


SQRT = ("from math import sqrt\n" + SOURCE).replace('return {"value": self.config.value}',
                                                 'return {"value": sqrt(self.config.value)}')


@pytest.mark.parametrize("baseline,source,problem", [
    (SOURCE, FIXED, "docstrings only"),
    (SOURCE, SOURCE.replace("Read the current counter without mutation.",
                            "Return the current value; state is unchanged."), None),
    (SOURCE, SOURCE.replace("def add(self, amount: int)", "def add(self, amount: Annotated[int, Field(ge=0)])").replace(
        "from typing import List", "from typing import Annotated, List\nfrom pydantic import Field"), "docstrings only"),
    (SQRT, SQRT.replace("from math import sqrt", "from math import floor as sqrt"), "imports"),
    (SOURCE, SOURCE.replace("def get(self) -> dict:", "def get(self) -> object:"), "annotations"),
], ids=["behavior", "docstring", "narrowed_input", "import_binding", "return_annotation"])
def test_clarify_changes_docstrings_only(fixture, baseline, source, problem):
    staging = fixture.tmp / "staging"
    staging.mkdir()
    decision = replace(fixture.decision, action="clarify", regression=None)
    candidate = replace(fixture.candidate, source=source.encode())
    report = validate_candidate(fixture.folder, "Counter", baseline.encode(), candidate, decision, staging, [])
    assert report["passed"] if problem is None else not report["passed"] and problem in report["reason"], report


@pytest.mark.parametrize("action,source,witness,passed", [
    ("extend", EXTENDED, PARITY, True),
    ("repair", EXTENDED, PARITY, False),
    # A step the real system supports but the environment lacks is a new write tool
    ("extend", RESETTABLE, RESET, True),
    ("repair", RESETTABLE, RESET, False),
])
def test_only_extend_adds_tools_read_or_write(fixture, action, source, witness, passed):
    staging = fixture.tmp / "staging"
    staging.mkdir()
    decision = replace(fixture.decision, action=action, regression=witness)
    candidate = replace(fixture.candidate, source=source.encode())
    report = validate_candidate(fixture.folder, "Counter", SOURCE.encode(), candidate, decision, staging, [])
    assert report["passed"] is passed, report
    if passed:
        assert report["regression"]["baseline"]["passed"] is False



@pytest.mark.parametrize("admit", [True, False])
def test_request_runs_envgen_admission_without_editing_the_parent(fixture, monkeypatch, admit):
    fixture.config = replace(fixture.config, evolve_actions=["request"],
                             environment_guidance="Keep audit records separate from operational records.")
    fixture.decision = replace(fixture.decision, action="request", environment="CounterAuditDesk", regression=None)
    gen = _generator(fixture, monkeypatch)
    gen.revise = lambda **_: pytest.fail("request never edits")

    class Builder:
        def __init__(self, config):
            assert config.expected_name == "CounterAuditDesk" and not config.evolve
            assert fixture.decision.reason in config.environment_guidance
            assert fixture.config.environment_guidance in config.environment_guidance
            self.tool_manager = SimpleNamespace(shutdown=lambda: None)

        async def gen(self):
            if not admit:
                return None
            path = fixture.config.tool_folder / "CounterAuditDesk.py"
            path.write_text(FIXED)
            registry = json.loads(fixture.registry.read_text())
            registry["CounterAuditDesk"] = {"path": str(path), "code_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            fixture.registry.write_text(json.dumps(registry))
            return "CounterAuditDesk"

    monkeypatch.setattr("src.gen.env_gen.EnvGen", Builder)
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == ("published" if admit else "rejected") and result.action == "request"
    assert ("CounterAuditDesk" in json.loads(fixture.registry.read_text())) is admit
    assert json.loads((fixture.folder / "run.json").read_text())["evolution"]["outcome"] == result.outcome
    assert fixture.source_path.read_text() == SOURCE
    with pytest.raises(ValueError):
        parse_decision({**fixture.decision.__dict__, "environment": "Counter"}, fixture.folder, {"Counter"}, DEFECT_ACTIONS)


@pytest.mark.parametrize("mode", ["dry_run", "critique_only"])
def test_read_only_request_does_not_build(fixture, monkeypatch, mode):
    fixture.config = replace(fixture.config, evolve_mode=mode, evolve_actions=["request"])
    fixture.decision = replace(fixture.decision, action="request", environment="CounterAuditDesk", regression=None)
    gen = _generator(fixture, monkeypatch)
    monkeypatch.setattr("src.gen.env_gen.EnvGen", lambda *_: pytest.fail("Read-only request started EnvGen"))
    assert asyncio.run(gen.evolve(fixture.folder)).outcome == "proposed"
    assert "CounterAuditDesk" not in json.loads(fixture.registry.read_text())


def test_request_reuses_a_previously_admitted_name(fixture, monkeypatch):
    fixture.decision = replace(fixture.decision, action="request", environment="ExistingDesk", regression=None)
    registry = json.loads(fixture.registry.read_text())
    registry["ExistingDesk"] = {"path": str(fixture.source_path)}
    fixture.registry.write_text(json.dumps(registry))
    gen = _generator(fixture, monkeypatch)
    monkeypatch.setattr("src.gen.env_gen.EnvGen", lambda *_: pytest.fail("Already registered system rebuilt"))
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "unchanged" and result.changed_environments == ["ExistingDesk"]


def test_request_does_not_reuse_a_missing_registered_source(fixture, monkeypatch):
    fixture.decision = replace(fixture.decision, action="request", environment="ExistingDesk", regression=None)
    registry = json.loads(fixture.registry.read_text())
    registry["ExistingDesk"] = {"path": str(fixture.tmp / "missing.py")}
    fixture.registry.write_text(json.dumps(registry))
    result = asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    assert result.outcome == "failed" and result.action == "request"
    assert "no matching source" in result.reason


def test_an_offline_audit_preserves_batch_inputs_and_writes_separate_reports(fixture, monkeypatch):
    audit = fixture.tmp / "audit" / "EnvEvo"
    fixture.config = replace(fixture.config, evolve_mode="critique_only", log_folder=audit)
    before = {path: path.read_bytes() for path in fixture.folder.rglob("*") if path.is_file()}
    result = asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    assert result.outcome == "proposed"
    assert all(path.read_bytes() == value for path, value in before.items())
    reports = _reports(fixture)
    assert {p.name for p in reports.iterdir()} == {"operation.json", "decision.json", "result.json"}
    manifest = json.loads((reports / "operation.json").read_text())
    assert Path(manifest["log_folder"]).parent == audit


def test_a_single_string_behavior_is_a_one_item_list(fixture, monkeypatch):
    raw = {**json.loads(json.dumps(fixture.decision.__dict__)), "required_behavior": "Adding 2 adds exactly 2"}
    decision = parse_decision(raw, fixture.folder, {"Counter"}, DEFECT_ACTIONS)
    assert decision.required_behavior == ["Adding 2 adds exactly 2"]


@pytest.mark.parametrize("scope", [None, [], [[]], ["Counter.add", "Counter.add"], ["missing"]])
def test_repair_scope_requires_named_existing_defects(fixture, scope):
    raw = {**fixture.decision.__dict__, "regression": {**fixture.decision.regression, "scope": scope}}
    with pytest.raises(ValueError, match="scope"):
        parse_decision(raw, fixture.folder, {"Counter"}, DEFECT_ACTIONS)


def test_exact_repair_scope_distinguishes_global_and_class_bindings():
    from src.gen.env_gen.validation import out_of_scope
    baseline = b'AIRPORTS = ["JFK"]\nclass Other:\n    AIRPORTS = ["LHR"]\n'
    candidate = baseline.replace(b'"JFK"', b'"JFK", "MAD"').replace(b'"LHR"', b'"LHR", "BOG"')
    assert out_of_scope(baseline, candidate, {"AIRPORTS"}, exact=True) == ["Other.AIRPORTS"]


def test_repair_witness_can_read_unchanged_definitions(fixture):
    regression = {**fixture.decision.regression, "calls": [
        *fixture.decision.regression["calls"], {"tool": "counter_get", "arguments": {}}]}
    staging = fixture.tmp / "staging"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", SOURCE.encode(), fixture.candidate,
                                replace(fixture.decision, regression=regression), staging, [])
    assert report["passed"], report
    assert report["repair_scope"] == report["changed_definitions"] == ["Counter.add"]


@pytest.mark.parametrize("declared", [True, False])
def test_repair_can_add_a_declared_private_helper(fixture, declared):
    fixed = FIXED.replace("self.config.value += amount", "self.config.value += self._increment(amount)").replace(
        "TOOL_CLASS = Counter", "    def _increment(self, amount):\n        return amount\n\nTOOL_CLASS = Counter")
    regression = {**fixture.decision.regression, "scope": ["Counter.add", *(["Counter._increment"] if declared else [])]}
    staging = fixture.tmp / "staging"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", SOURCE.encode(),
                                replace(fixture.candidate, source=fixed.encode()),
                                replace(fixture.decision, regression=regression), staging, [])
    assert report["passed"] is declared, report
    if not declared:
        assert "outside regression.scope" in report["reason"]


@pytest.mark.parametrize("extra_table", [None, "AIRLINES", "ULD_CODES", "UN_NUMBERS"])
def test_airport_witness_cannot_publish_unrelated_catalog_changes(fixture, extra_table):
    baseline = SOURCE.replace("class Counter:", '''AIRPORTS = ["JFK"]
AIRLINES = ["LH"]
ULD_CODES = ["AKE"]
UN_NUMBERS = ["UN 1203"]
REFERENCE_TABLES = {"airports": [{"code": code} for code in AIRPORTS]}

class Counter:''').replace("TOOL_CLASS = Counter", '''    @tool
    def get_airport(self, code: str) -> dict:
        """Look up a supported airport.

        Args:
            code: Airport code.
        """
        return {"airport": code} if any(row["code"] == code for row in REFERENCE_TABLES["airports"]) else {"error": "unknown airport"}

TOOL_CLASS = Counter''')
    fixed = baseline.replace('AIRPORTS = ["JFK"]', 'AIRPORTS = ["JFK", "MAD"]')
    if extra_table:
        fixed = fixed.replace(f"{extra_table} = [", f'{extra_table} = ["unwitnessed", ')
    regression = {"scope": ["AIRPORTS"], "initial_state": {},
                  "calls": [{"tool": "counter_get_airport", "arguments": {"code": "MAD"}}],
                  "assertions": [{"target": "result", "call": 0, "path": "/airport", "equals": "MAD"}]}
    staging = fixture.tmp / "staging"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", baseline.encode(),
                                replace(fixture.candidate, source=fixed.encode()),
                                replace(fixture.decision, regression=regression), staging, [])
    assert report["passed"] is (extra_table is None), report
    if extra_table:
        assert extra_table in report["reason"]


def test_class_catalog_repair_works_with_its_paired_public_witness(fixture):
    baseline = SOURCE.replace("class Counter:\n", 'class Counter:\n    AIRPORTS = ["JFK"]\n').replace(
        'return {"value": self.config.value}', 'return {"value": self.config.value, "airports": self.AIRPORTS}')
    fixed = baseline.replace('AIRPORTS = ["JFK"]', 'AIRPORTS = ["JFK", "MAD"]')
    regression = {"scope": ["Counter.AIRPORTS"], "initial_state": {},
                  "calls": [{"tool": "counter_get", "arguments": {}}],
                  "assertions": [{"target": "result", "call": 0, "path": "/airports", "equals": ["JFK", "MAD"]}]}
    staging = fixture.tmp / "staging"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", baseline.encode(),
                                replace(fixture.candidate, source=fixed.encode()),
                                replace(fixture.decision, regression=regression), staging, [])
    assert report["passed"], report


def test_passing_global_witness_cannot_admit_a_same_named_class_change(fixture):
    baseline = SOURCE.replace("class Counter:", "OFFSET = 1\nclass Other:\n    OFFSET = 1\n\nclass Counter:").replace(
        "amount + 1", "amount + OFFSET")
    fixed = baseline.replace("OFFSET = 1", "OFFSET = 0", 1).replace("    OFFSET = 1", "    OFFSET = 9")
    regression = {**fixture.decision.regression, "scope": ["OFFSET"]}
    staging = fixture.tmp / "staging"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", baseline.encode(),
                                replace(fixture.candidate, source=fixed.encode()),
                                replace(fixture.decision, regression=regression), staging, [])
    assert not report["passed"] and "Other.OFFSET" in report["reason"]


def _prior_decompose_failures(fixture, count=2, *, prior_run="current", source=SOURCE):
    metadata = json.loads((fixture.folder / "run.json").read_text())
    (fixture.folder / "run.json").write_text(json.dumps({**metadata, "run_id": "current"}))
    for index in range(count):
        batch = fixture.folder.parent / f"earlier_{index}"
        (batch / "logs/EnvEvo").mkdir(parents=True)
        (batch / "envs").mkdir()
        (batch / "envs/Counter.py").write_text(source)
        (batch / "logs/EnvEvo/decision.json").write_text(json.dumps({"action": "decompose", "environment": "Counter"}))
        (batch / "run.json").write_text(json.dumps({"run_id": prior_run, "evolution": {
            "outcome": "rejected", "action": "decompose", "reason": "Reconstruction differs"}}))


def test_two_rejected_decompositions_skip_further_revision_for_this_source(fixture):
    _prior_decompose_failures(fixture)
    fixture.config = replace(fixture.config, evolve_actions=["decompose"])
    (fixture.folder / "status.json").write_text('{"outcome": "completed"}')
    gen = _bare(fixture.config)
    gen._critique = lambda *_args: pytest.fail("exhausted decomposition was critiqued")
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "unchanged" and "rejected twice" in result.reason


@pytest.mark.parametrize("prior_run,source", [("older", SOURCE), ("current", FIXED)])
def test_decompose_budget_resets_for_a_new_run_or_source(fixture, prior_run, source):
    _prior_decompose_failures(fixture, prior_run=prior_run, source=source)
    assert evo_module.decompose_failures(fixture.folder, "Counter", SOURCE.encode()) == 0


def test_rejection_feedback_uses_the_frozen_source_and_prefers_the_selected_defect(fixture):
    def rejected(name, action, scope, reason, source=SOURCE):
        batch = fixture.folder.parent / name
        (batch / "envs").mkdir(parents=True)
        (batch / "envs/Counter.py").write_text(source)
        (batch / "logs/EnvEvo").mkdir(parents=True)
        (batch / "logs/EnvEvo/decision.json").write_text(json.dumps({
            "action": action, "environment": "Counter", "regression": {"scope": scope}}))
        (batch / "run.json").write_text(json.dumps({"evolution": {
            "outcome": "rejected", "action": action, "reason": reason}}))

    rejected("a_selected", "repair", ["Counter.add"], "same defect")
    rejected("b_other_binding", "repair", ["Counter.get"], "different defect")
    rejected("c_other_action", "extend", [], "different action")
    rejected("d_old_source", "repair", ["Counter.add"], "outdated failure", source=FIXED)
    feedback = evo_module.earlier_rejections(fixture.folder, {"Counter"}, decision=fixture.decision)
    assert feedback == {"Counter": ["repair: same defect", "repair: different defect", "extend: different action"]}


def test_rejection_feedback_ignores_incomplete_or_malformed_history(fixture):
    batch = fixture.folder.parent / "incomplete"
    (batch / "logs/EnvEvo").mkdir(parents=True)
    (batch / "logs/EnvEvo/decision.json").write_text('{"environment": "Counter", "action": "repair"}')
    (batch / "run.json").write_text('{"evolution": {"outcome": "rejected"}}')
    corrupt = fixture.folder.parent / "corrupt"
    corrupt.mkdir()
    (corrupt / "run.json").write_text('{"evolution":')
    assert evo_module.earlier_rejections(fixture.folder, {"Counter"}) == {}


def test_validation_summary_keeps_failure_stage_without_execution_evidence():
    summary = evo_module._validation_summary({"passed": False, "checks": {"references": "skipped"},
        "reference_replays": 1, "failure_stage": "references", "reason": "candidate differs",
        "results": ["large execution evidence"]}, "reports/environments/operation/validation.json")
    assert summary["reference_replays"] == 1 and summary["failure_stage"] == "references"
    assert "results" not in summary


def test_exhausted_decomposition_does_not_block_a_repair(fixture, monkeypatch):
    _prior_decompose_failures(fixture)
    (fixture.folder / "status.json").write_text('{"outcome": "completed"}')
    monkeypatch.setattr(evo_module, "tool_refusals", lambda _folder: {"logs/QueryGen/tool.json": "counter_add -> bad_value x1"})
    gen = _generator(fixture, monkeypatch)
    original = gen._critique

    async def critique(context, folder, packet, environments, actions, mode, **kwargs):
        assert actions == ("repair", "extend")
        assert environments["Counter"]["actions"] == actions
        return await original(context, folder, packet, environments, actions, mode, **kwargs)

    gen._critique = critique
    assert asyncio.run(gen.evolve(fixture.folder)).outcome == "published"


def test_a_published_decomposition_does_not_block_a_later_repair(fixture, monkeypatch):
    (fixture.folder / "status.json").write_text('{"outcome": "completed"}')
    monkeypatch.setattr(evo_module, "tool_refusals", lambda _folder: {"logs/QueryGen/tool.json": "counter_add -> bad_value x1"})
    gen = _generator(fixture, monkeypatch)
    monkeypatch.setattr(gen, "_decomposed_this_run", lambda env: env == "Counter")
    original = gen._critique

    async def critique(context, folder, packet, environments, actions, mode, **kwargs):
        assert actions == ("repair", "extend")
        assert environments["Counter"]["actions"] == actions
        return await original(context, folder, packet, environments, actions, mode, **kwargs)

    gen._critique = critique
    assert asyncio.run(gen.evolve(fixture.folder)).outcome == "published"


def test_critique_retries_a_decomposition_unavailable_for_this_environment(fixture, monkeypatch):
    gen = _bare(fixture.config)
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    context = EvolveContext(id=fixture.folder.name)
    prompts = []
    raw = {**fixture.decision.__dict__, "action": "decompose", "regression": None,
           "decompose": {"tools": {"counter_get": {"records": "", "id": "record_id", "fields": {"value": "/value"}}},
                         "resolver": "counter_get_record", "resolver_id": "/id"}}

    async def stage(*_args, **kwargs):
        gen.context_manager.remember_prompt_contract(context.id, "CritiqueAgent", "contract")
        prompts.append(json.loads(kwargs["build_prompt"]()))
        return {"decision": raw if len(prompts) == 1 else {"action": "unchanged", "reason": "No supported repair"}}

    gen._run_stage = stage
    [result] = asyncio.run(gen._critique(context, fixture.folder, {}, {
        "Counter": {"source": SOURCE, "sketch": fixture.sketch, "actions": ("repair",)}},
        ("decompose", "repair"), "complexity"))
    assert result.action == "unchanged" and len(prompts) == 2
    assert prompts[0]["environments"]["Counter"]["actions"] == ["repair"]
    gen.context_manager.close_session(context.id)


def test_a_saved_initial_state_is_the_batch_latest_world(fixture):
    world = {"Counter": {"value": 5}}
    opening = {"Counter": {"value": 0}}
    (fixture.folder / "lifecycle.json").write_text(json.dumps({"scenarios": [{"state": opening, "turns": []}]}))
    assert saved_world(fixture.folder) == opening
    (fixture.folder / "phase_0").mkdir(exist_ok=True)
    (fixture.folder / "phase_0" / "state.json").write_text(json.dumps(
        {"init_state": opening, "final_state": {"Counter": {"value": 3}}, "next_state": world}))
    (fixture.folder / "lifecycle.json").write_text(json.dumps({"scenarios": [{"state": opening, "turns": ["phase_0"]}]}))
    assert saved_world(fixture.folder) == world
    with pytest.raises(ValueError):
        saved_world(fixture.tmp)


def test_saved_record_witness_uses_batch_records_not_clock_only_defaults(fixture):
    # gen462_0009 named seeded returns/loans but supplied only a clock; default fixtures
    # did not contain those ids. The supported "saved" opening must retain those records.
    source = SOURCE.replace("    value: int = 0", "    value: int = 0\n    records: dict = {}").replace(
        "TOOL_CLASS = Counter", '''    @tool
    def get_record(self, record_id: str) -> dict:
        """Read one existing record.

        Args:
            record_id: Existing record identifier.
        """
        return self.config.records.get(record_id, {"error": "not found"})

TOOL_CLASS = Counter''')
    (fixture.folder / "envs" / "Counter.py").write_text(source)
    world = {"Counter": {"value": 0, "records": {"seed_only": {"value": 5}}}}
    bindings = json.loads((fixture.folder / "run.json").read_text())["environment_bindings"]
    (fixture.folder / "lifecycle.json").write_text(json.dumps({
        "environment_bindings": bindings, "scenarios": [{"state": world, "turns": []}]}))
    regression = {**fixture.decision.regression, "initial_state": "saved", "calls": [
        {"tool": "counter_get_record", "arguments": {"record_id": "seed_only"}},
        {"tool": "counter_add", "arguments": {"amount": 2}},
    ], "assertions": [
        {"target": "result", "call": 0, "path": "/value", "equals": 5, "preserve": True},
        {"target": "result", "call": 1, "path": "/value", "equals": 2},
    ]}
    gen = _bare(fixture.config)
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    context = EvolveContext(id=fixture.folder.name)
    prompts = []

    async def stage(*_args, **kwargs):
        gen.context_manager.remember_prompt_contract(context.id, "CritiqueAgent", "contract")
        prompts.append(gen.context_manager.get_prompt(context.id, "CritiqueAgent") or kwargs["build_prompt"]())
        opening = {} if len(prompts) == 1 else "saved"
        return {"decision": {**fixture.decision.__dict__, "regression": {**regression, "initial_state": opening}}}

    gen._run_stage = stage
    [decision] = asyncio.run(gen._critique(context, fixture.folder, {}, {
        "Counter": {"source": source, "sketch": fixture.sketch}}, DEFECT_ACTIONS, "defects"))
    assert decision.regression["initial_state"] == world
    assert len(prompts) == 2
    assert "preserved assertion already fails" in prompts[1] and "<absent>" in prompts[1]
    assert 'initial_state: "saved"' in prompts[1]
    assert decision.regression["scope"] == ["Counter.add"]
    assert (fixture.folder / "envs/Counter.py").read_text() == source
    assert json.loads((fixture.folder / "lifecycle.json").read_text())["scenarios"][0]["state"] == world
    candidate = replace(fixture.candidate, source=source.replace("amount + 1", "amount").encode())
    staging = fixture.tmp / "saved_witness"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", source.encode(), candidate, decision, staging, [])
    assert report["passed"], report.get("reason")
    default_staging = fixture.tmp / "default_witness"
    default_staging.mkdir()
    default_decision = replace(decision, regression={**decision.regression, "initial_state": {}})
    report = validate_candidate(fixture.folder, "Counter", source.encode(), candidate, default_decision, default_staging, [])
    assert not report["passed"] and "preserv" in report["reason"].lower(), report
    gen.context_manager.close_session(context.id)


def test_invalid_witness_exhaustion_never_reaches_code_or_publication(fixture):
    gen = _bare(replace(fixture.config, output_max_retries=1))
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    calls = []

    async def stage(*_args, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], "CritiqueAgent", "contract")
        calls.append(True)
        # This is the observed buggy result, not a correction.
        regression = {**fixture.decision.regression, "assertions": [
            {"target": "result", "call": 0, "path": "/value", "equals": 3}]}
        return {"decision": {**fixture.decision.__dict__, "regression": regression}}

    gen._run_stage = stage
    gen.revise = lambda **_kwargs: pytest.fail("Invalid witness reached Code")
    before = _library_bytes(fixture)
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "rejected" and "no valid decision" in result.reason
    assert "must fail" in result.reason and len(calls) == 2
    assert _library_bytes(fixture) == before
    assert not (_reports(fixture) / "decision.json").exists()


@pytest.mark.parametrize("restore_all", [True, False])
def test_scope_bounce_carries_complete_frozen_source_and_never_loads_protected_edits(fixture, monkeypatch, restore_all):
    import src.gen.env_gen as envgen

    baseline = SOURCE.replace("    value: int = 0", "    value: int = 0\n    records: dict = {}").replace(
        "self.config = CounterState(**(config or {}))", '''self.config = CounterState(**(config or {}))
        self._seed_state()

    def _seed_state(self) -> None:
        if not self.config.records:
            self.config.records = {"default": {"location": "Home"}}''')
    fixed = baseline.replace("amount + 1", "amount")
    wrong = fixed.replace('{"default": {"location": "Home"}}',
                          '{"default": {"location": "Task"}, "task_only": {"location": "Task"}}')
    partial = wrong.replace('"default": {"location": "Task"}', '"default": {"location": "Home"}')
    fixture.source_path.write_text(baseline)
    (fixture.folder / "envs/Counter.py").write_text(baseline)
    fixture.config = replace(fixture.config, evolve_mode="dry_run")
    gen = _generator(fixture, monkeypatch)
    gen.revise = EnvGen.revise.__get__(gen)
    gen.code_agent = SimpleNamespace(name="CodeAgent")
    prompts, loaded = [], []
    validate_file = envgen.validate_env_file

    def load(env, path, **kwargs):
        loaded.append(Path(path).read_text())
        return validate_file(env, path, **kwargs)

    async def stage(_agent, *, context, build_prompt, **_kwargs):
        prompt = build_prompt()
        prompts.append(prompt)
        assert "# Frozen Repair Source" in prompt and baseline in prompt
        assert context.baseline_code == baseline and context.scope == {"Counter.add"}
        assert context.scope_exact is True
        if len(prompts) == 2:
            assert "[Check]" in prompt and "Counter._seed_state" in prompt
            assert "restore every protected definition in full" in prompt
        context.code_path.write_text(wrong if len(prompts) == 1 else fixed if restore_all else partial)

    gen._run_stage = stage
    monkeypatch.setattr(envgen, "validate_env_file", load)
    before = _library_bytes(fixture)
    result = asyncio.run(gen.evolve(fixture.folder))
    assert len(prompts) == 2
    assert _library_bytes(fixture) == before
    if restore_all:
        assert result.outcome == "would_publish", result
        assert loaded == [fixed]
        report = json.loads((_reports(fixture) / "validation.json").read_text())
        assert report["changed_definitions"] == report["repair_scope"] == ["Counter.add"]
    else:
        assert result.outcome == "rejected" and "scope changes after a bounce" in result.reason
        assert loaded == []


def test_a_critique_without_a_valid_decision_is_rejected_not_failed(fixture):
    from src.utils.decorator import ModelOutputError
    gen = _bare(fixture.config)

    async def critique(*_args):
        raise ModelOutputError("Max output retries reached for CritiqueAgent: invalid initial_state")

    gen._critique = critique
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "rejected" and "no valid decision" in result.reason
    assert json.loads((fixture.folder / "run.json").read_text())["evolution"]["outcome"] == "rejected"


def test_an_env_published_since_the_batch_ran_is_critiqued_on_its_current_source(fixture):
    # Another batch already published Counter: the frozen copy no longer matches the shared source
    fixture.source_path.write_text(FIXED)
    gen = _bare(fixture.config)
    seen = {}

    async def critique(_context, _folder, _packet, environments, *_args):
        seen.update(environments)
        return [EvolutionDecision("unchanged", reason="Already fixed by the prior publication")]

    gen._critique = critique
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "unchanged" and result.reason == "Already fixed by the prior publication"
    assert seen["Counter"]["source"] == FIXED and seen["Counter"]["baseline"] == FIXED.encode()
    assert seen["Counter"]["changed_since_batch"] is True


def _multiple_generator(fixture, decisions, candidates, *, mode="publish", repairs=0, parallel=False):
    """One critique returns ``decisions``; ``candidates`` lists each environment's revisions."""
    config = replace(fixture.config, max_evolve_actions=len(decisions), max_evolve_repairs=repairs, evolve_mode=mode)
    gen = _bare(config)
    revisions, contexts, started = {env: iter(items) for env, items in candidates.items()}, [], []

    async def critique(context, folder, packet, environments, actions, mode, **_kwargs):
        contexts.append(context)
        return [parse_decision(asdict(raw), folder, set(environments), actions) for raw in decisions]

    async def revise(**kwargs):
        started.append(kwargs["env_name"])
        if parallel: # Each revision waits for the other, so a sequential run would time out
            await asyncio.wait_for(_until(lambda: len(started) >= len(decisions)), 5)
        candidate = next(revisions[kwargs["env_name"]])
        if isinstance(candidate, Exception):
            raise candidate
        return candidate

    gen._critique, gen.revise = critique, revise
    return gen, contexts


async def _until(condition):
    while not condition():
        await asyncio.sleep(0.01)


def _gauge(fixture):
    """A second frozen, shared environment and a validated repair of it."""
    source, fixed = SOURCE.replace("Counter", "Gauge"), FIXED.replace("Counter", "Gauge")
    (fixture.folder / "envs/Gauge.py").write_text(source)
    gauge = fixture.config.tool_folder / "Gauge.py"
    gauge.write_text(source)
    sketch = {**fixture.sketch, "name": "Gauge"}
    (fixture.config.sketch_folder / "Gauge.json").write_text(json.dumps(sketch))
    registry = json.loads(fixture.registry.read_text())
    registry["Gauge"] = {"path": str(gauge), "code_sha256": hashlib.sha256(source.encode()).hexdigest()}
    fixture.registry.write_text(json.dumps(registry))
    metadata = json.loads((fixture.folder / "run.json").read_text())
    metadata["environment_bindings"]["Gauge"] = {"path": "envs/Gauge.py", "source_path": str(gauge)}
    (fixture.folder / "run.json").write_text(json.dumps(metadata))
    regression = {"scope": ["Gauge.add"], "initial_state": {},
                  "calls": [{"tool": "gauge_add", "arguments": {"amount": 2}}],
                  "assertions": [{"target": "result", "call": 0, "path": "/value", "equals": 2}]}
    decision = replace(fixture.decision, environment="Gauge", regression=regression)
    return decision, CandidateRevision("Gauge", fixed.encode(), sketch, {"admitted": True}), gauge, fixed


@pytest.mark.parametrize("mode", ["publish", "dry_run"])
def test_one_critique_validates_and_publishes_independent_environments_in_parallel(fixture, mode):
    decision, candidate, gauge, fixed = _gauge(fixture)
    gen, contexts = _multiple_generator(fixture, [fixture.decision, decision],
                                        {"Counter": [fixture.candidate], "Gauge": [candidate]}, mode=mode, parallel=True)
    before, metadata = _library_bytes(fixture), (fixture.folder / "run.json").read_bytes()
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == ("published" if mode == "publish" else "would_publish"), result
    assert len(contexts) == 1 and result.action is None
    assert result.changed_environments == ["Counter", "Gauge"]
    assert [item["environment"] for item in result.actions] == ["Counter", "Gauge"]
    assert "initial_state" not in json.dumps(result.actions)
    for item in result.actions:
        artifact = fixture.folder / item["artifact_path"]
        assert json.loads((artifact / "validation.json").read_text())["passed"]
        assert (artifact / "decision.json").is_file() and (artifact / "revision.diff").is_file()
    if mode == "publish":
        assert fixture.source_path.read_text() == FIXED and gauge.read_text() == fixed
        histories = [json.loads((fixture.shared / f"evolution/{env}.json").read_text())["revisions"]
                     for env in ("Counter", "Gauge")]
        assert [history[0]["artifact_path"] for history in histories] == [item["artifact_path"] for item in result.actions]
        assert json.loads((fixture.folder / "run.json").read_text())["evolution"]["actions"] == result.actions
    else:
        assert _library_bytes(fixture) == before
        assert (fixture.folder / "run.json").read_bytes() == metadata


@pytest.mark.parametrize("output", ["duplicate", "too_many"])
def test_critique_returns_at_most_one_bounded_edit_per_environment(fixture, output):
    gen = _bare(replace(fixture.config, max_evolve_actions=2, output_max_retries=0))
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    clarify = {**asdict(fixture.decision), "action": "clarify", "regression": None}
    decisions = [clarify, clarify] if output == "duplicate" else [clarify, clarify, clarify]

    async def stage(_agent, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "contract")
        assert json.loads(kwargs["build_prompt"]())["max_actions"] == 2
        return {"decision": {"decisions": decisions}}

    gen._run_stage = stage
    with pytest.raises(ModelOutputError, match="one decision per environment" if output == "duplicate" else "at most 2"):
        asyncio.run(gen._critique(EvolveContext(fixture.folder.name), fixture.folder, {}, {
            "Counter": {"source": SOURCE, "sketch": fixture.sketch}}, DEFECT_ACTIONS, "defects"))


def test_a_rejected_parallel_action_keeps_the_other_publication(fixture):
    decision, _candidate, gauge, _fixed = _gauge(fixture)
    failed = replace(fixture.candidate, admission={"admitted": False})
    gen, _ = _multiple_generator(fixture, [fixture.decision, decision], {"Counter": [fixture.candidate], "Gauge": [failed]})
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "published", result
    assert [item["outcome"] for item in result.actions] == ["published", "rejected"]
    assert result.changed_environments == ["Counter"] and fixture.source_path.read_text() == FIXED
    assert gauge.read_text() == SOURCE.replace("Counter", "Gauge")
    assert json.loads((fixture.folder / "run.json").read_text())["evolution"]["actions"] == result.actions


def test_an_exception_in_one_parallel_action_preserves_the_published_one(fixture, monkeypatch):
    decision, candidate, _gauge_path, _fixed = _gauge(fixture)
    gen, _ = _multiple_generator(fixture, [fixture.decision, decision],
                                 {"Counter": [fixture.candidate], "Gauge": [candidate]})
    record = evo_module._action_record

    def broken(result, decision, artifact):
        if decision.environment == "Gauge":
            raise OSError("action record failed")
        return record(result, decision, artifact)

    monkeypatch.setattr(evo_module, "_action_record", broken)
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "failed" and "action record failed" in result.reason
    assert result.changed_environments == ["Counter"] and fixture.source_path.read_text() == FIXED
    assert [item["environment"] for item in result.actions] == ["Counter"]
    assert json.loads((fixture.folder / "run.json").read_text())["evolution"]["actions"] == result.actions


def test_final_validation_feedback_corrects_code_with_the_same_witness(fixture):
    gen = _bare(replace(fixture.config, max_evolve_repairs=1))
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    prompts, feedbacks = [], []

    async def stage(_agent, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "contract")
        prompts.append(json.loads(kwargs["build_prompt"]()))
        raw = asdict(fixture.decision)
        if len(prompts) == 2:
            raw["regression"].pop("initial_state")
        return {"decision": raw}

    async def revise(**kwargs):
        feedbacks.append(kwargs["feedback"])
        return (replace(fixture.candidate, source=FIXED.replace("self.config.value += amount", "self.config.value += amount + 2").encode())
                if len(feedbacks) == 1 else fixture.candidate)

    gen._run_stage, gen.revise = stage, revise
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "published", result
    assert len(result.actions) == 1 and len(result.actions[0]["attempts"]) == 2
    assert "validation_feedback" in prompts[1] and "Previous validation failed" in feedbacks[1]
    assert prompts[1]["max_actions"] == 1
    assert prompts[1]["validation_feedback"]["validation"]["failure_stage"] == "regression"
    artifact = _reports(fixture) / "attempts"
    assert not json.loads((artifact / "000/validation.json").read_text())["passed"]
    assert json.loads((artifact / "001/validation.json").read_text())["passed"]
    assert fixture.source_path.read_text() == FIXED


WRONG = FIXED.replace("self.config.value += amount", "self.config.value += amount + 2")


@pytest.mark.parametrize("correction", ["empty", "empty_then_valid", "withdrawn"])
def test_a_failed_correction_is_retried_or_keeps_the_validation_rejection(fixture, correction):
    retry_succeeds = correction == "empty_then_valid"
    gen = _bare(replace(fixture.config, max_evolve_repairs=1, output_max_retries=int(retry_succeeds)))
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    calls, revisions = [], []

    async def stage(_agent, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "contract")
        calls.append(kwargs["sub_id"])
        if len(calls) == 2:
            return {"decision": {"decisions": []} if correction != "withdrawn" else
                    {"action": "unchanged", "reason": "The witness cannot be fixed"}}
        return {"decision": asdict(fixture.decision)}

    async def revise(**kwargs):
        revisions.append(kwargs)
        return replace(fixture.candidate, source=WRONG.encode()) if len(revisions) == 1 else fixture.candidate

    gen._run_stage, gen.revise = stage, revise
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == ("published" if retry_succeeds else "rejected"), result
    assert len(result.actions) == 1 and len(result.actions[0]["attempts"]) == 2
    if retry_succeeds:
        assert calls == ["CritiqueAgent", "CritiqueAgent-0", "CritiqueAgent-0"]
        assert fixture.source_path.read_text() == FIXED
    else:
        first, second = result.actions[0]["attempts"]
        assert result.reason == first["reason"] and result.validation["passed"] is False
        assert ("Correction withdrawn" if correction == "withdrawn" else "exactly one decision") in second["reason"]
        assert len(revisions) == 1 and fixture.source_path.read_text() == SOURCE


def test_the_initial_critique_attributes_every_block_and_a_correction_does_not(fixture, monkeypatch):
    (fixture.folder / "phase_0").mkdir()
    (fixture.folder / "phase_0" / "construction.json").write_text(json.dumps({"tasks": [{"construction": {
        "rejection": {"reason": "unsupported_transition", "evidence": "counter_add overshoots every amount"}}}]}))
    gen = _bare(replace(fixture.config, max_evolve_repairs=1, output_max_retries=1))
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    verdicts = {"B1": "environment: add increments by one too much"}
    prompts, revisions = [], []
    commit, run_action = evo_module.commit, gen._run_action

    def publish(*args, **kwargs):
        assert json.loads((fixture.folder / "run.json").read_text())["evolution"]["blocks"] == verdicts
        result = commit(*args, **kwargs)
        assert json.loads((fixture.folder / "run.json").read_text())["evolution"]["blocks"] == verdicts
        return result

    async def checkpoint(*args, **kwargs):
        await run_action(*args, **kwargs)
        assert json.loads((fixture.folder / "run.json").read_text())["evolution"]["blocks"] == verdicts

    async def stage(_agent, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "contract")
        prompts.append(json.loads(kwargs["build_prompt"]()))
        if len(prompts) == 2: # The first answer left the block unattributed
            return {"decision": {"decisions": [asdict(fixture.decision)], "blocks": verdicts}}
        return {"decision": asdict(fixture.decision)}

    async def revise(**kwargs):
        revisions.append(kwargs)
        return replace(fixture.candidate, source=WRONG.encode()) if len(revisions) == 1 else fixture.candidate

    gen._run_stage, gen.revise = stage, revise
    gen._run_action = checkpoint
    monkeypatch.setattr(evo_module, "commit", publish)
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "published" and result.blocks == verdicts
    assert [list(prompt.get("blocks", {})) for prompt in prompts] == [["B1"], ["B1"], []]
    assert prompts[0]["blocks"]["B1"]["sources"] == ["phase_0/construction.json:tasks[0]"]
    assert json.loads((fixture.folder / "run.json").read_text())["evolution"]["blocks"] == verdicts


@pytest.mark.parametrize("interrupted", [False, True], ids=["action_error", "cancelled"])
def test_an_action_failure_keeps_the_accepted_block_verdicts(fixture, interrupted):
    gen = _bare(fixture.config)
    verdicts = {"B1": "environment: add increments by one too much"}

    async def critique(context, *_args, **_kwargs):
        context.block_verdicts = verdicts
        return [fixture.decision]

    async def action(*_args, **_kwargs):
        assert json.loads((fixture.folder / "run.json").read_text())["evolution"]["blocks"] == verdicts
        if interrupted:
            raise asyncio.CancelledError
        raise OSError("action record failed")

    gen._critique, gen._run_action = critique, action
    if interrupted:
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(gen.evolve(fixture.folder))
    else:
        result = asyncio.run(gen.evolve(fixture.folder))
        assert result.outcome == "failed" and result.blocks == verdicts
    saved = json.loads((fixture.folder / "run.json").read_text())["evolution"]
    assert saved["outcome"] == "failed" and saved["blocks"] == verdicts


@pytest.mark.parametrize("verdicts", [None, {}, {"B1": "it was the Design"}, {"B1": "design: "},
                                      {"B1": "design: wrong route", "B2": "seed: extra"}],
                         ids=["missing", "empty", "no_attribution", "no_reason", "unknown_block"])
def test_a_block_verdict_must_name_an_attribution_and_a_reason(fixture, verdicts):
    (fixture.folder / "phase_0").mkdir()
    (fixture.folder / "phase_0" / "construction.json").write_text(json.dumps({"tasks": [{"construction": {
        "rejection": {"reason": "no_eligible_option", "evidence": "no counter qualifies"}}}]}))
    gen = _bare(replace(fixture.config, output_max_retries=0))
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")

    async def stage(_agent, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "contract")
        return {"decision": {"decisions": [], **({"blocks": verdicts} if verdicts is not None else {})}}

    gen._run_stage = stage
    with pytest.raises(ModelOutputError, match="Wrap the decisions|Block verdicts"):
        asyncio.run(gen._critique(EvolveContext(fixture.folder.name), fixture.folder, {}, {
            "Counter": {"source": SOURCE, "sketch": fixture.sketch}}, DEFECT_ACTIONS, "defects"))


def _blocked(fixture):
    (fixture.folder / "phase_0").mkdir()
    (fixture.folder / "phase_0" / "construction.json").write_text(json.dumps({"tasks": [{"construction": {
        "rejection": {"reason": "no_eligible_option", "evidence": "no counter qualifies"}}}]}))


def test_block_verdicts_misplaced_inside_a_decision_are_lifted(fixture):
    _blocked(fixture)
    gen = _bare(replace(fixture.config, output_max_retries=0))
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    context = EvolveContext(fixture.folder.name)

    async def stage(_agent, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "contract")
        return {"decision": {"decisions": [{"action": "unchanged", "reason": "Task-side",
                                            "blocks": {"B1": "design: the plan picked a closed counter"}}]}}

    gen._run_stage = stage
    [decision] = asyncio.run(gen._critique(context, fixture.folder, {}, {
        "Counter": {"source": SOURCE, "sketch": fixture.sketch}}, DEFECT_ACTIONS, "defects"))
    assert decision.action == "unchanged" and context.block_verdicts == {"B1": "design: the plan picked a closed counter"}


def test_an_empty_decision_list_keeps_the_block_verdicts_as_its_reason(fixture):
    gen = _bare(fixture.config)

    async def critique(context, *_args):
        context.block_verdicts = {"B1": "design: the plan picked a closed counter"}
        return []

    gen._critique = critique
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "unchanged" and result.reason == "B1 design: the plan picked a closed counter"


def test_evidence_citing_prompt_sections_is_dropped_but_one_batch_file_is_required(fixture):
    raw = asdict(fixture.decision)
    sections = [{"path": "environments.Counter.code", "detail": "add adds one too many"},
                {"path": "blocks.B1", "detail": "the block"}]
    decision = parse_decision({**raw, "evidence": [*raw["evidence"], *sections]}, fixture.folder, {"Counter"}, DEFECT_ACTIONS)
    assert decision.evidence == raw["evidence"]
    with pytest.raises(ModelOutputValidationError, match="at least one existing batch file"):
        parse_decision({**raw, "evidence": sections}, fixture.folder, {"Counter"}, DEFECT_ACTIONS)


@pytest.mark.parametrize("change", ["calls", "inherit_opening", "saved_opening", "path", "add_preserve", "assertion",
                                    "add_correction", "scope", "opening", "behavior", "call_index", "call_retarget"])
def test_a_correction_may_fix_its_witness_but_not_its_target(fixture, change):
    raw = asdict(fixture.decision)
    raw["reason"] = "This is a code-owned review rejection; the witness now reads the stored value."
    regression = raw["regression"]
    added = {"target": "result", "call": 0, "path": "/value", "equals": 2}
    if change == "path":
        regression["assertions"][1]["path"] = "/Counter"
    elif change in ("add_preserve", "add_correction"):
        regression["assertions"].append({**added, **({"preserve": True} if change == "add_preserve" else {})})
    elif change == "calls":
        regression["calls"][0]["arguments"]["amount"] = 3
    elif change == "inherit_opening":
        del regression["initial_state"]
    elif change == "saved_opening":
        regression["initial_state"] = "saved"
    elif change == "assertion":
        regression["assertions"][0]["equals"] = 4
    elif change == "scope":
        regression["scope"].append("Counter.get")
    elif change == "opening":
        regression["initial_state"] = {"Counter": {"value": -2}}
    elif change == "call_index": # A prerequisite call inserted first shifts the asserted call
        regression["calls"].insert(0, {"tool": "counter_get", "arguments": {}})
        for item in regression["assertions"]:
            if item["target"] == "result":
                item["call"] += 1
    elif change == "call_retarget": # Pointing an assertion at another call is a new witness, not a prerequisite
        regression["calls"].append({"tool": "counter_get", "arguments": {}})
        for item in regression["assertions"]:
            if item["target"] == "result":
                item["call"] = len(regression["calls"]) - 1
    else:
        raw["required_behavior"] = ["Something else"]
    parse = lambda: parse_decision(raw, fixture.folder, {"Counter"}, DEFECT_ACTIONS, previous=fixture.decision)
    if change in ("calls", "inherit_opening", "saved_opening", "path", "add_preserve", "call_index"):
        expected = "saved" if change == "saved_opening" else fixture.decision.regression["initial_state"]
        corrected = parse()
        assert corrected.regression["initial_state"] == expected
        assert corrected.reason == fixture.decision.reason # The diagnosis, not the correction's rationale, publishes
    else:
        with pytest.raises(ModelOutputValidationError, match="validation correction"):
            parse()


def test_a_correction_of_a_review_may_add_the_sibling_definitions_it_names(fixture):
    raw = asdict(fixture.decision)
    raw["regression"]["scope"] = [*raw["regression"]["scope"], "Counter.get"]
    with pytest.raises(ModelOutputValidationError, match="expand repair scope"):
        parse_decision(raw, fixture.folder, {"Counter"}, DEFECT_ACTIONS, previous=fixture.decision)
    corrected = parse_decision(raw, fixture.folder, {"Counter"}, DEFECT_ACTIONS, previous=fixture.decision,
                               scope_may_grow=True)
    assert corrected.regression["scope"] == raw["regression"]["scope"]


def test_a_refused_publication_is_not_sent_back_for_correction(fixture):
    gen, contexts = _multiple_generator(fixture, [fixture.decision], {"Counter": [fixture.candidate]}, repairs=1)
    gen._publish_revision = lambda *_args, **_kwargs: EvolutionResult(
        "rejected", "Stale edit: Counter changed in the shared library during revision", "repair",
        validation={"passed": True})
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "rejected" and "Stale edit" in result.reason
    assert len(contexts) == len(result.actions[0]["attempts"]) == 1


def test_rejected_actions_remain_discoverable_in_multi_action_records(fixture):
    batch = fixture.folder.with_name("batch_0001")
    (batch / "envs").mkdir(parents=True)
    (batch / "envs/Counter.py").write_text(FIXED)
    decision = {"action": "repair", "environment": "Counter", "regression": {"scope": ["Counter.get"]}}
    record = {"outcome": "rejected", "action": "repair", "reason": "getter regression", "decision": decision,
              "source_hashes": {"Counter": {"before": hashlib.sha256(SOURCE.encode()).hexdigest()}}}
    (batch / "run.json").write_text(json.dumps({"evolution": {"outcome": "published", "actions": [record]}}))
    assert evo_module.earlier_rejections(fixture.folder, {"Counter"}) == {"Counter": ["repair: getter regression"]}
    record["source_hashes"]["Counter"]["before"] = hashlib.sha256(FIXED.encode()).hexdigest()
    (batch / "run.json").write_text(json.dumps({"evolution": {"outcome": "published", "actions": [record]}}))
    assert evo_module.earlier_rejections(fixture.folder, {"Counter"}) == {}


def test_recovery_never_inherits_an_earlier_pass_record(fixture, monkeypatch):
    run_path = fixture.folder / "run.json"
    earlier = {"outcome": "published", "edit_id": "earlier-pass", "changed_environments": ["Other"],
               "actions": [{"outcome": "published", "action": "repair", "changed_environments": ["Other"]}],
               "blocks": {"B1": "environment: an earlier pass's unrelated block"}}
    run_path.write_text(json.dumps({**json.loads(run_path.read_text()), "evolution": earlier}))
    real = library.atomic_bytes

    def crash_after_source(path, value):
        if path == fixture.registry.resolve():
            raise SystemExit("simulated process death")
        real(path, value)

    monkeypatch.setattr(library, "atomic_bytes", crash_after_source)
    monkeypatch.setattr(library, "_restore", lambda *_: (_ for _ in ()).throw(SystemExit("killed")))
    with pytest.raises(SystemExit):
        asyncio.run(_generator(fixture, monkeypatch).evolve(fixture.folder))
    receipt = json.loads(fixture.receipt.read_text())
    monkeypatch.undo()
    assert recover_pending_publication(fixture.registry, fixture.config.tool_folder)
    saved = json.loads(run_path.read_text())["evolution"]
    assert saved["outcome"] == "failed" and saved["actions"] == [] and saved["changed_environments"] == []
    assert saved["blocks"] == {}
    assert saved["edit_id"] == saved["recovered_edit_id"] == receipt["edit_id"]


def test_recovery_preserves_the_previous_successful_action(tmp_path, monkeypatch):
    tools = tmp_path / "envs/tools"
    tools.mkdir(parents=True)
    first, second = tools / "First.py", tools / "Second.py"
    first.write_bytes(b"first already published\n")
    second.write_bytes(b"second original\n")
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"First": {"version": 2}, "Second": {"version": 1}}))
    batch = tmp_path / "tasks/batch"
    batch.mkdir(parents=True)
    action = {"outcome": "published", "action": "repair", "environment": "First",
              "changed_environments": ["First"], "edit_id": "first-edit"}
    verdicts = {"B1": "environment: the second action was needed"}
    previous = {"outcome": "published", "changed_environments": ["First"], "edit_id": "first-edit", "actions": [action],
                "blocks": verdicts}
    (batch / "run.json").write_text(json.dumps({"batch_id": "batch", "evolution": previous}))
    real_atomic = library.atomic_bytes

    def die_before_registry(path, value):
        if path == registry.resolve():
            raise SystemExit("process died")
        real_atomic(path, value)

    def cannot_restore(*_):
        raise SystemExit("process killed during rollback")

    monkeypatch.setattr(library, "atomic_bytes", die_before_registry)
    monkeypatch.setattr(library, "_restore", cannot_restore)
    with pytest.raises(SystemExit):
        library.commit(tools, registry,
                       {second: b"second uncommitted\n", batch / "run.json": b'{"evolution": {"outcome": "published"}}'},
                       lambda current: {**current, "Second": {"version": 2}},
                       batch_folder=batch, edit_id="second-edit")
    assert second.read_bytes() == b"second uncommitted\n"
    assert library.pending_receipt(tools).is_file()
    monkeypatch.undo()

    assert library.recover_pending_publication(registry, tools)
    assert first.read_bytes() == b"first already published\n"
    assert second.read_bytes() == b"second original\n"
    assert json.loads(registry.read_text())["Second"]["version"] == 1
    saved = json.loads((batch / "run.json").read_text())
    assert saved["batch_id"] == "batch"
    assert saved["evolution"]["outcome"] == "failed"
    assert saved["evolution"]["changed_environments"] == ["First"]
    assert saved["evolution"]["actions"] == [action]
    assert saved["evolution"]["blocks"] == verdicts
    assert saved["evolution"]["edit_id"] == "first-edit"
    assert saved["evolution"]["recovered_edit_id"] == "second-edit"
    assert not library.pending_receipt(tools).exists()


def test_a_witness_that_never_runs_its_repair_scope_returns_before_code(fixture):
    baseline = SOURCE.encode()
    assert evo_module._witness_problem(fixture.folder, "Counter", baseline, fixture.decision.regression, "repair") == ""
    # It fails on the baseline, but only because get never runs the scoped add
    detour = {**fixture.decision.regression, "calls": [{"tool": "counter_get", "arguments": {}}],
              "assertions": [{"target": "result", "call": 0, "path": "/value", "equals": 2}]}
    problem = evo_module._witness_problem(fixture.folder, "Counter", baseline, detour, "repair")
    assert "never runs the repair scope ['Counter.add']" in problem


def test_validation_reports_changed_recorded_calls_and_unexecuted_lines(fixture):
    (fixture.folder / "logs" / "QueryGen" / "propose.json").write_text(json.dumps({"ProposeAgent:0:0": [{"messages": [
        {"tool_call": {"name": "counter_add", "arguments": '{"amount": 5}', "call_id": "c0"}},
        {"tool_call": {"name": "counter_add", "arguments": '{"amount": 2}', "call_id": "c1"}}]}]}))
    candidate = replace(fixture.candidate, source=FIXED.replace('"negative amount"', '"amount must be nonnegative"').encode())
    staging = fixture.tmp / "staging"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", SOURCE.encode(), candidate, fixture.decision, staging, [])
    behavior = report["behavior"]
    assert report["passed"] and behavior["recorded_calls"] == 2
    change = behavior["changed"]["examples"][0]
    assert change["call"] == 'counter_add({"amount": 5})' and (change["before"], change["after"]) == (
        '{"value": 6}', '{"value": 5}') and change["state_changed"]
    assert behavior["newly_accepted"]["count"] == behavior["newly_refused"]["count"] == 0
    # No check ran the refusal branch whose message changed
    assert behavior["unexecuted"] == ['22: return {"error": "amount must be nonnegative"}']


def _reviewed_generator(fixture, verdicts, candidates):
    gen = _bare(replace(fixture.config, max_evolve_repairs=1, evolve_review=True))
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    gen.review_agent = SimpleNamespace(name="ReviewAgent")
    prompts = {"critique": [], "review": []}

    async def stage(agent, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "contract")
        if agent is gen.review_agent:
            prompts["review"].append(json.loads(kwargs["build_prompt"]()))
            return {"review": verdicts[len(prompts["review"]) - 1]}
        prompts["critique"].append(json.loads(kwargs["build_prompt"]()))
        return {"decision": asdict(fixture.decision)}

    async def revise(**_kwargs):
        return candidates.pop(0)

    gen._run_stage, gen.revise = stage, revise
    return gen, prompts


REJECT = {"owner": "code", "reason": "The refusal no longer names the rule",
          "findings": [{"claim": "Keep the negative-amount message", "cite": "diff: amount must be nonnegative",
                        "blocking": True}]}
APPROVE = {"reason": "Fixes the increment",
           "findings": [{"claim": "get could name its unit", "cite": "baseline_source: get", "blocking": False}]}


def test_a_review_rejection_goes_back_for_correction_and_an_approval_publishes(fixture):
    reworded = replace(fixture.candidate, source=FIXED.replace('"negative amount"', '"amount must be nonnegative"').encode())
    gen, prompts = _reviewed_generator(fixture, [REJECT, APPROVE],
                                       [reworded, fixture.candidate])
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "published" and fixture.source_path.read_text() == FIXED, result
    first = json.loads((_reports(fixture) / "attempts/000/validation.json").read_text())
    assert not first["passed"] and first["failure_stage"] == "review" and first["review"]["owner"] == "code"
    # The correcting critique sees the findings; the reviewer saw the diff and the decision it judges
    assert prompts["critique"][1]["validation_feedback"]["validation"]["review"]["findings"] == REJECT["findings"]
    assert "amount must be nonnegative" in prompts["review"][0]["diff"]
    assert prompts["review"][0]["decision"]["reason"] == fixture.decision.reason
    assert json.loads((_reports(fixture) / "attempts/001/validation.json").read_text())["review"]["verdict"] == "approve"
    # A non-blocking note publishes with the revision, and later critiques see it with the publication
    [revision] = json.loads((fixture.shared / "evolution/Counter.json").read_text())["revisions"]
    assert revision["review_notes"] == ["get could name its unit"]
    assert evo_module.prior_publications((fixture.shared / "evolution/Counter.json").read_bytes())[0].endswith(
        "Open review notes: get could name its unit")


def test_a_review_rejection_that_survives_correction_never_publishes(fixture):
    gen, _prompts = _reviewed_generator(fixture, [REJECT, REJECT], [fixture.candidate, fixture.candidate])
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "rejected" and "Review rejected the edit (code)" in result.reason
    assert fixture.source_path.read_text() == SOURCE


def test_review_keeps_unchanged_contracts_full_diff_and_original_citations(fixture):
    # The cited construction record can be missing from the critique's size-limited packet.
    path = fixture.folder / "phase_0000/construction.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"rejection": "counter_add incremented by one too much"}))
    decision = replace(fixture.decision, evidence=[{"path": "phase_0000/construction.json", "detail": "wrong increment"}])
    diff = "head\n" + "x" * 3000 + "\nchanged_guard_in_the_middle\n" + "y" * 3000 + "\ntail"
    research = "# Counter\n" + "A negative amount must be refused.\n" * 100
    review = evo_module._review_input(decision, {"source": SOURCE, "sketch": fixture.sketch, "research": research},
                                     {"status.json": "failed"}, {}, diff, 2000, fixture.folder)
    assert "counter_add incremented by one too much" in review["evidence"]["phase_0000/construction.json"]
    assert review["baseline_source"] == SOURCE and review["sketch"] == fixture.sketch
    assert review["research"] == research and review["diff"] == diff


@pytest.mark.parametrize("error", [RuntimeError("provider unavailable"), ModelOutputError("malformed review output")])
def test_review_failure_keeps_candidate_evidence_and_blocks_publication(fixture, monkeypatch, error):
    gen = _generator(fixture, monkeypatch)
    gen.config = replace(gen.config, evolve_review=True)

    async def review(*_args, **_kwargs):
        logs = _reports(fixture)
        # Evidence exists even while the reviewer is still running.
        assert (logs / "revision.diff").is_file()
        pending = json.loads((logs / "validation.json").read_text())
        assert pending["passed"] is False and pending["failure_stage"] == "review"
        raise error

    gen._review = review
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == "failed" and fixture.source_path.read_text() == SOURCE
    logs = _reports(fixture)
    report = json.loads((logs / "validation.json").read_text())
    assert report["passed"] is False and report["failure_stage"] == "review"
    assert str(error) in report["reason"]
    assert '-        self.config.value += amount + 1' in (logs / "revision.diff").read_text()


@pytest.mark.parametrize("review", [
    ["not an object"],
    {"findings": []},
    {"reason": "wrong", "findings": REJECT["findings"]},
    {"owner": "code", "reason": "wrong", "findings": [{"claim": "wrong", "cite": "diff"}]},
    {"owner": "code", "reason": "wrong", "findings": [{"claim": "wrong", "blocking": True}]},
], ids=["object", "reason", "owner", "blocking", "cite"])
def test_a_review_needs_a_reason_cited_findings_and_an_owner_for_a_blocking_one(review):
    with pytest.raises(ModelOutputValidationError):
        evo_module.parse_review(review)


def test_the_findings_decide_the_review_verdict():
    # A defect named as blocking rejects even when the reviewer would have approved with it as a note
    assert evo_module.parse_review(REJECT)["verdict"] == "reject"
    approved = evo_module.parse_review({**APPROVE, "owner": "code"})
    assert approved["verdict"] == "approve" and approved["owner"] is None
    assert evo_module.parse_review({"reason": "Correct", "findings": []})["verdict"] == "approve"
    # A note needs no citation; only a blocking finding must cite what it rests on
    note = {"reason": "Correct", "findings": [{"claim": "The sibling message could also list values", "blocking": False}]}
    assert evo_module.parse_review(note)["verdict"] == "approve"



def test_the_critique_sees_the_research_and_prior_publications_of_a_cited_environment(fixture, monkeypatch):
    monkeypatch.setattr(evo_module, "build_evidence", lambda *_args: {"logs/QueryGen/tool.json": "counter_add returned 3"})
    (fixture.shared / "research" / "Counter.md").write_text(
        "1. **`add`** — increment by the amount.\n   Negative amounts are refused.\nUnrelated history.\n")
    (fixture.shared / "evolution").mkdir(exist_ok=True)
    (fixture.shared / "evolution" / "Counter.json").write_text(json.dumps({"env_name": "Counter", "revisions": [
        {"action": "repair", "reason": "get returned a stale value", "published_at": "2026-10-27T00:00:00Z"}]}))
    gen = _bare(fixture.config)
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    prompts = []

    async def stage(_agent, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "contract")
        prompts.append(json.loads(kwargs["build_prompt"]()))
        return {"decision": {"action": "unchanged", "reason": "No defect"}}

    gen._run_stage = stage
    assert asyncio.run(gen.evolve(fixture.folder)).outcome == "unchanged"
    counter = prompts[0]["environments"]["Counter"]
    assert counter["research"] == "1. **`add`** — increment by the amount.\n   Negative amounts are refused."
    assert counter["prior_publications"] == ["2026-10-27T00:00:00Z repair: get returned a stale value"]


def test_a_failed_batch_critique_sees_the_refusal_digest_and_unchanged_keeps_only_batch_evidence(fixture, monkeypatch):
    # Excerpt rows keep failures of any agent; the digest lists every refusal Propose met, which they often miss
    monkeypatch.setattr(evo_module, "build_evidence", lambda *_args: {"logs/QueryGen/tool.json": "counter_add returned 3"})
    monkeypatch.setattr(evo_module, "tool_refusals",
                        lambda _folder: {"logs/QueryGen/tool.json": "counter_get -> error x7: Unknown table 'x'."})
    gen = _bare(fixture.config)
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    prompts = []

    async def stage(_agent, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], kwargs["sub_id"], "contract")
        prompts.append(json.loads(kwargs["build_prompt"]()))
        return {"decision": {"action": "unchanged", "reason": "No defect",
                             "evidence": [{"path": "environments.Counter.code", "detail": "a prompt section"}]}}

    gen._run_stage = stage
    assert asyncio.run(gen.evolve(fixture.folder)).outcome == "unchanged"
    assert prompts[0]["mode"] == "defects"
    shown = prompts[0]["evidence"]["logs/QueryGen/tool.json"]
    assert shown.startswith("counter_add returned 3") and "counter_get -> error x7: Unknown table 'x'." in shown
    assert json.loads((_reports(fixture) / "decision.json").read_text())["evidence"] == []


def test_witness_arguments_are_still_probed_on_other_saved_worlds(fixture):
    # The candidate fits its zero-opening witness but removes a guard on another legitimate world.
    baseline = SOURCE.replace('        if amount < 0:',
        '        if self.config.value >= 10:\n'
        '            return {"error": "counter is closed"}\n'
        '        if amount < 0:')
    (fixture.folder / "logs/QueryGen/propose.json").write_text(json.dumps({"tool_call": {
        "name": "counter_add", "arguments": {"amount": 2}}}))
    bindings = json.loads((fixture.folder / "run.json").read_text())["environment_bindings"]
    (fixture.folder / "lifecycle.json").write_text(json.dumps({"environment_bindings": bindings,
        "scenarios": [{"state": {"Counter": {"value": 10}}, "turns": []}]}))
    staging = fixture.tmp / "staging"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", baseline.encode(), fixture.candidate,
                                fixture.decision, staging, [])
    assert report["passed"], json.dumps(report, indent=2)
    behavior = report["behavior"]
    assert behavior["probes"] == 2 and behavior["recorded_calls"] == 1
    assert behavior["newly_accepted"]["count"] == 1
    assert behavior["newly_accepted"]["examples"][0]["world"] == "scenario_0:opening"

"""Offline orchestration: real world isolation, planning, and honest batch accounting."""

import asyncio
import json
import logging
import random
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen import GenContextManager
from src.gen.query_gen import QueryGenConfig, QueryGenContext
from src.gen.query_gen.query import Event, Phase, Scenario, Task, Turn
from src.gen.scen_gen import ScenGen, ScenGenConfig, ScenGenContext
from src.gen.lifecycle.runtime import LifecycleRuntime, replay_author_calls
from src.tools.tool_manager import ToolManager
from src.tools.world_author import WorldAuthor
from src.utils.decorator import ModelOutputError


def manager(*names):
    return SimpleNamespace(servers=list(names), builtin_servers=[], _servers={
        name: {"path": f"envs/tools/{name}.py", "source_code": f"# {name}\n".encode()} for name in names
    })


def generator(tmp_path, **config):
    gen = object.__new__(ScenGen)
    gen.config = ScenGenConfig(log_folder=tmp_path / "scen",
                               ecosystem_config_path=tmp_path / "ecosystems.json", **config)
    gen._rng = random.Random(4)
    gen.logger = SimpleNamespace(logger=logging.getLogger("test-ecosystem"), task_logs={})
    gen.context_manager = GenContextManager()
    gen.dump_pending_logs = AsyncMock()
    gen.query_gen = SimpleNamespace(
        config=QueryGenConfig(log_folder=tmp_path / "query-log", save_folder=tmp_path / "data"),
        gen=AsyncMock(), dump_pending_logs=AsyncMock(), _task_folders={},
        grade_gen=SimpleNamespace(
            config=SimpleNamespace(log_folder=tmp_path / "grade-log"),
            dump_pending_logs=AsyncMock(),
        ),
    )
    gen._stage = "planning"
    gen._target_env = None
    gen._target_counts = {}
    gen._first_target = "A"
    gen.batch_folder = tmp_path / "task" / "batch_0000"
    gen.tool_manager = manager("A", "B")

    def use_task_folder(context_id, folder):
        gen.query_gen._task_folders[context_id] = folder
        gen.logger.task_logs[context_id] = folder / "logs"

    gen.query_gen.use_task_folder = use_task_folder
    return gen


def ecosystem():
    return {
        "name": "Requests", "description": "Inspect explicit references; never assume synchronization.",
        "keywords": ["requests"], "environments": {"A": "Requests", "B": "Decisions"},
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("requested", [None, "Requests"])
async def test_reuse_makes_no_model_calls(tmp_path, requested):
    gen = generator(tmp_path, ecosystem_name=requested)
    gen._admitted_envs = ["A", "B"]
    gen._run_agent = AsyncMock(side_effect=AssertionError("Reuse must not call a model"))
    await gen._prepare_ecosystem(ScenGenContext(gen.config, "batch"), {"Requests": ecosystem()})
    assert gen.ecosystem == ecosystem()
    gen._run_agent.assert_not_awaited()


@pytest.mark.asyncio
async def test_interrupted_batch_is_not_recorded_as_failed(tmp_path):
    import asyncio, json
    gen = generator(tmp_path)

    def cancel():
        raise asyncio.CancelledError()

    gen._validate_setup = cancel
    with pytest.raises(asyncio.CancelledError):
        await gen.gen()
    status = json.loads((gen.batch_folder / "status.json").read_text())
    assert (status["outcome"], status["reason_code"]) == ("interrupted", "batch_interrupted")


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["persona", "scenario"])
async def test_invalid_plan_scalar_retries_before_committing_any_scenario(tmp_path, field):
    gen = generator(tmp_path, output_max_retries=1)
    gen.plan_agent = SimpleNamespace(name="PlanAgent")
    gen.tool_manager = SimpleNamespace(filter_tools=lambda _: [])
    gen._planning_catalog = lambda _: "Available system A."
    from src.gen.query_gen import QueryGenContext

    chain = QueryGenContext(config=gen.query_gen.config, id="chain", persona="Previous", planning_envs=["A"])
    gen._run_agent = AsyncMock(return_value={
        "plan": {**{"persona": "A careful operator.", "scenario": "Opening", "phases": []}, field: None},
    })
    gen.log = AsyncMock(side_effect=lambda **kwargs: kwargs["output"])
    with pytest.raises(ModelOutputError):
        await gen._plan_scenario(chain, context=ScenGenContext(gen.config, "batch"))
    assert chain.persona == "Previous" and not chain.scenarios and not chain.envs
    assert gen._run_agent.await_count == 2


_WORLD_SOURCE = '''
from pydantic import BaseModel, Field
from src.utils.decorator import tool
class State(BaseModel):
    current_time: str = "2026-01-01T00:00:00Z"
    counters: dict[str, int] = Field(default_factory=lambda: {"records": 1})
    records: dict[str, dict] = Field(default_factory=lambda: {"1": {"id": "1", "owner": "owner-a", "source": ""}})
class Tiny:
    def __init__(self, config): self.config = State(**config)
    @tool
    def get_record(self, record_id: str):
        """Read one public record by id.

        Args:
            record_id: Public record identifier.
        """
        row = self.config.records.get(record_id)
        return {"record": row} if row else {"error": "not_found"}
TOOL_CLASS = Tiny
DATABASE_SCHEMA = [State]
AUTHORING_POLICY = {"seed": ["/records"], "advance": ["/records"], "protected": ["/current_time", "/counters"], "collections": {"/records": {"key": "id", "counter": "/counters/records"}}}
def validate_authoring(before, after, mode):
    for key, row in after.get("records", {}).items():
        if row.get("id") != key: raise ValueError("record key mismatch")
    if mode == "advance":
        for key, row in before["records"].items():
            if after["records"].get(key) != row: raise ValueError("committed history changed")
'''


def test_overlapping_ecosystem_scopes_are_isolated_and_replayable(tmp_path):
    path = tmp_path / "tiny_ecosystem.py"
    path.write_text(_WORLD_SOURCE)
    manager = ToolManager(builtin_config_path="")
    for name in ("A", "B", "C"):
        assert manager.register_server(name, str(path))

    left = {name: manager.default_world(name) for name in ("A", "B")}
    right = {name: manager.default_world(name) for name in ("B", "C")}
    assert left["B"] == right["B"]
    left["B"]["records"]["1"]["source"] = "A:1"
    author = WorldAuthor(manager, left, ["A", "B"], "seed")
    edits = [{"env": "B", "op": "upsert", "path": "/records", "key": "2", "value": {"id": "2", "owner": "owner-a", "source": "A:1"}}]
    author.apply(edits)
    calls = [{"name": "author_apply_changes", "mode": "seed", "envs": ["A", "B"], "arguments": {"edits": edits}}]
    assert replay_author_calls(manager, {"A": left["A"], "B": left["B"]}, calls, mode="seed", envs=["A", "B"]) == author.state

    # The public read exposes the handoff reference without sharing mutable worlds.
    manager.get_or_create_client("B-left", author.state["B"])
    public = json.loads(manager.call_tool("B-left", "b_get_record", '{"record_id": "2"}'))
    manager.close_client("B-left")
    assert public["record"]["source"] == "A:1"
    assert "2" not in right["B"]["records"]

    runtime = LifecycleRuntime(manager)
    advanced = runtime.advance_clocks(right, "2026-01-02T00:00:00Z")
    assert advanced["B"]["current_time"] == advanced["C"]["current_time"]
    assert right["B"]["current_time"] == "2026-01-01T00:00:00Z"

    # A second overlapping scope is independently authorable and cannot mutate B1.
    author2 = WorldAuthor(manager, advanced, ["B"], "advance")
    edit2 = {"env": "B", "op": "upsert", "path": "/records", "key": "3", "value": {"id": "3", "owner": "owner-a", "source": "B:1"}}
    author2.apply([edit2])
    assert "3" not in author.state["B"]["records"]
    assert author2.state["B"]["records"]["3"]["owner"] == "owner-a"

    record = {"name": "author_apply_changes", "mode": "advance", "envs": ["B"],
              "arguments": {"edits": [edit2]}}
    assert replay_author_calls(manager, advanced, [record], mode="advance", envs=["B"]) == author2.state
    assert author2.state["B"]["records"]["1"] == advanced["B"]["records"]["1"]
    with pytest.raises(ValueError, match="not writable"):
        author2.apply([{**edit2, "env": "C"}])
    with pytest.raises(ValueError, match="committed history"):
        author2.apply([{"env": "B", "op": "replace", "path": "/records/1/owner", "value": "changed"}])


def test_advance_changes_producer_then_imports_without_rewriting_receiver_history(tmp_path):
    from copy import deepcopy

    # The receiver's business import may append a snapshot; world authoring may not.
    receiver_source = _WORLD_SOURCE.replace('TOOL_CLASS = Tiny', '''    @tool
    def import_record(self, record: dict) -> dict:
        """Import one complete producer version without changing earlier receipts.

        Args:
            record: Public producer record including its version identity.
        """
        key = record["id"]
        if key in self.config.records:
            return {"error": "Existing receipt is immutable"}
        self.config.records[key] = dict(record)
        return {"received": key}
TOOL_CLASS = Tiny''').replace('"protected": ["/current_time", "/counters"]',
                             '"protected": ["/current_time", "/counters", "/records"]')
    manager = ToolManager(builtin_config_path="", check_determinism=False)
    try:
        for name, source in (("Producer", _WORLD_SOURCE), ("Receiver", receiver_source)):
            path = tmp_path / f"{name}.py"
            path.write_text(source)
            assert manager.register_server(name, str(path))
        baseline = {name: manager.default_world(name) for name in ("Producer", "Receiver")}
        original = deepcopy(baseline)
        author = WorldAuthor(manager, baseline, ["Producer", "Receiver"], "advance")
        corrected = {"id": "2", "owner": "owner-a", "source": "corrected producer version"}
        edit = {"env": "Producer", "op": "upsert", "path": "/records", "key": "2", "value": corrected}
        author.apply([edit])
        assert author.state["Producer"]["counters"]["records"] >= 2
        # Host counter reconciliation is allowed; failed edits must preserve the entire committed state.
        after_producer = deepcopy(author.state)
        assert author.state["Receiver"]["records"] == original["Receiver"]["records"]
        with pytest.raises(ValueError, match="Protected change"):
            author.apply([{**edit, "env": "Receiver"}])
        with pytest.raises(ValueError, match="Protected change"):
            author.apply([{"env": "Receiver", "op": "replace", "path": "/records/1/source", "value": "rewritten"}])
        assert baseline == original and author.state == after_producer
        manager.get_or_create_client("Producer-route", author.state["Producer"])
        manager.get_or_create_client("Receiver-route", author.state["Receiver"])
        wire = json.loads(manager.call_tool("Producer-route", "producer_get_record", {"record_id": "2"}))["record"]
        imported = json.loads(manager.call_tool("Receiver-route", "receiver_import_record", {"record": wire}))
        assert imported == {"received": "2"}
        current = json.loads(manager.call_tool("Receiver-route", "receiver_get_record", {"record_id": "2"}))
        earlier = json.loads(manager.call_tool("Receiver-route", "receiver_get_record", {"record_id": "1"}))
        assert current["record"] == corrected
        assert earlier["record"] == original["Receiver"]["records"]["1"]
    finally:
        manager.shutdown()


@pytest.mark.asyncio
async def test_incompatible_member_does_not_silently_form_a_partial_ecosystem(tmp_path, monkeypatch):
    path = tmp_path / "environments.json"
    path.write_text(json.dumps({"A": {}, "B": {}, "C": {}}))
    gen = generator(tmp_path, ecosystem_name="Requests", environment_config_path=path)
    gen.tool_manager = SimpleNamespace(servers=["A", "B", "C"])

    def preflight(manager, env):
        if env == "B":
            raise ValueError("missing counter")

    monkeypatch.setattr("src.gen.scen_gen.validate_authoring_compatibility", preflight)
    gen._validate_setup()
    assert gen._admission_errors == {"B": "missing counter"}
    with pytest.raises(ValueError, match="unavailable members"):
        await gen._prepare_ecosystem(ScenGenContext(gen.config, "batch"), {"Requests": ecosystem()})


@pytest.mark.asyncio
async def test_cancelled_stage_propagates_without_recording_a_failure(tmp_path):
    gen = generator(tmp_path)
    chain = QueryGenContext(config=gen.query_gen.config, id="cancelled")

    async def plan(*_args, **_kwargs):
        raise asyncio.CancelledError("stop")

    gen._plan_scenario = plan
    with pytest.raises(asyncio.CancelledError):
        await gen._run_batch(ScenGenContext(config=gen.config, id="batch"), chain)
    assert chain.error is None


@pytest.mark.asyncio
@pytest.mark.parametrize("fail_at", ["planning", "seeding", None])
async def test_stage_failure_is_recorded_in_summary(tmp_path, fail_at):
    gen = generator(tmp_path)
    gen.tool_manager = SimpleNamespace(servers=["A"])
    chain = QueryGenContext(config=gen.query_gen.config, id="chain0", planning_envs=["A"])

    async def plan(chain, **kwargs):
        if fail_at == "planning":
            raise ValueError("unavailable capability")
        chain.envs = ["A"]
        chain.scenarios.append(Scenario(start_time="2026-09-12T09:00:00Z", phases=[
            Phase(id="p", envs=["A"],
                  event=Event("A request arrived", "2026-09-12T09:00:00Z")),
        ]))

    async def seed(chain):
        if fail_at == "seeding":
            raise KeyError("missing_counter")
        chain.current_scenario.state = {"A": {"ready": True}}

    async def query(*, context):
        context.current_scenario.turns.append(Turn(best_task=Task(
            validity_status="valid", grade_trustworthy=True,
        )))
        context.phases[0].status = "done"
        context.status, context.outcome = "finalized", "succeeded"

    gen._plan_scenario, gen.seed, gen.query_gen.gen = plan, seed, query
    ctx = ScenGenContext(config=gen.config, id="batch")
    await gen._run_batch(ctx, chain)
    gen._write_batch_summary(ctx, chain)
    summary = json.loads((gen.batch_folder / "run.json").read_text())
    row = summary["chains"][0]
    if fail_at is None:
        assert row["stage"] == "QueryGen" and summary["lifecycles_completed"] == 1
        assert summary["valid_tasks"] == summary["qualified_graders"] == 1
    else:
        assert row["stage"] == fail_at and summary["lifecycles_completed"] == 0
        assert {"planning": "unavailable capability", "seeding": "missing_counter"}[fail_at] in row["error"]


def test_batch_summary_includes_gradegen_artifacts(tmp_path):
    gen = generator(tmp_path)
    chain = QueryGenContext(config=gen.query_gen.config, id="chain123-rest")
    grade_log = gen.query_gen.grade_gen.config.log_folder
    grade_log.mkdir(parents=True)
    artifact = grade_log / "20260912_run_0_idchain123.json"
    artifact.write_text("{}")

    gen._write_batch_summary(
        ScenGenContext(config=gen.config, id="batch"),
        chain,
    )

    assert gen.last_batch_summary["chains"][0]["artifacts"] == [str(artifact)]


@pytest.mark.asyncio
async def test_summary_failure_preserves_root_error_and_closes_sessions(tmp_path):
    gen = generator(tmp_path)
    closed = []
    gen.context_manager = SimpleNamespace(
        close_session=lambda session_id: closed.append(session_id)
    )
    gen._validate_setup = lambda: (_ for _ in ()).throw(ValueError("bad registry"))
    gen._write_batch_summary = lambda *_args, **_kwargs: (
        _ for _ in ()
    ).throw(OSError("summary disk failure"))

    with pytest.raises(ValueError, match="bad registry"):
        await gen.gen()

    assert len(closed) == 1


@pytest.mark.asyncio
async def test_gen_returns_failed_chains_and_preserves_committed_prefix_on_interruption(tmp_path):
    gen = generator(tmp_path)
    gen._validate_setup = lambda: None
    async def prepare(*_args):
        gen.ecosystem = ecosystem()
    gen._prepare_ecosystem = prepare

    async def batch(context, chain):
        chain.scenarios.append(Scenario(turns=[Turn(best_task=Task(validity_status="valid"))]))
        chain.error = "Later phase failed"
        return []

    gen._run_batch = batch
    chains = await gen.gen()
    assert len(chains) == 1
    gen.query_gen.gen.assert_awaited_once_with(context=chains[0], finalize=True)
    assert len(chains[0].turns) == 1
    assert gen.last_batch_summary["valid_tasks"] == 1
    assert gen.last_batch_summary["qualified_graders"] == 0


@pytest.mark.asyncio
async def test_finalization_failure_is_appended_to_existing_chain_error(tmp_path):
    gen = generator(tmp_path)
    gen._validate_setup = lambda: None
    async def prepare(*_args):
        gen.ecosystem = ecosystem()
    gen._prepare_ecosystem = prepare

    async def batch(_context, chain):
        chain.scenarios.append(
            Scenario(turns=[Turn(best_task=Task(validity_status="valid"))])
        )
        chain.error = "Later phase failed"

    gen._run_batch = batch
    gen.query_gen.gen.side_effect = OSError("disk full")

    chains = await gen.gen()

    assert "Later phase failed" in chains[0].error
    assert "finalization: OSError: disk full" in chains[0].error
    assert "finalization: OSError: disk full" in gen.last_batch_summary["chains"][0]["error"]


@pytest.mark.asyncio
async def test_flat_batch_freezes_scope_and_logs_failed_plan_locally(tmp_path):
    from src.gen.eco_gen.registry import read_target_counts
    gen = generator(tmp_path)
    gen.tool_manager = SimpleNamespace(builtin_servers=["Clock"], _servers={
        name: {"path": f"envs/tools/{name}.py", "source_code": f"# {name}\n".encode()}
        for name in ("A", "B", "Clock")
    })
    gen._validate_setup = lambda: None

    async def prepare(*_args):
        gen.ecosystem = ecosystem()

    async def plan(chain, **_kwargs):
        assert gen.query_gen._task_folders[chain.id] == gen.batch_folder
        assert gen.logger.task_logs[chain.id] == gen.batch_folder / "logs"
        for name in ("A", "B", "Clock"):
            assert (gen.batch_folder / "envs" / f"{name}.py").read_bytes() == f"# {name}\n".encode()
        # Publishing to shared envs after this point cannot affect these bytes.
        gen.tool_manager._servers["A"]["source_code"] = b"# updated\n"
        raise ValueError("unsupported plan")

    gen._prepare_ecosystem, gen._plan_scenario = prepare, plan
    chains = await gen.gen()
    record = json.loads((gen.batch_folder / "run.json").read_text())
    status = json.loads((gen.batch_folder / "status.json").read_text())
    assert len(chains) == len(record["chains"]) == 1
    assert record["chains"][0]["target_env"] == "A" and "unsupported plan" in record["chains"][0]["error"]
    assert status["stage"] == "plan" and status["outcome"] == "failed"
    assert (gen.batch_folder / "envs" / "A.py").read_bytes() == b"# A\n"
    assert read_target_counts(gen.batch_folder.parent) == {"A": 1}


@pytest.mark.asyncio
async def test_flat_batch_records_setup_failure_before_model_work(tmp_path):
    gen = generator(tmp_path)
    gen.batch_folder = tmp_path / "task" / "batch_0001"
    gen._validate_setup = lambda: (_ for _ in ()).throw(ValueError("bad registry"))
    with pytest.raises(ValueError, match="bad registry"):
        await gen.gen()
    record = json.loads((gen.batch_folder / "run.json").read_text())
    assert record["chains"] == [] and "bad registry" in record["error"]
    assert record["valid_tasks"] == record["qualified_graders"] == 0
    assert json.loads((gen.batch_folder / "status.json").read_text())["outcome"] == "failed"


def test_prior_storylines_list_newest_other_plans_on_the_target(tmp_path):
    import os
    from src.gen.eco_gen.registry import read_prior_storylines
    for index, (env, event) in enumerate([("A", "first"), ("B", "other env"), ("A", "second"), ("A", "self")]):
        folder = tmp_path / f"batch_{index}"
        folder.mkdir()
        plan = {"persona": f"Persona {index}  is\nan operator", "scenario": "s",
                "phases": [{"event": event, "envs": [env]}]}
        (folder / "plan.json").write_text(json.dumps(plan))
        os.utime(folder / "plan.json", (index, index))
    (tmp_path / "batch_broken").mkdir()
    (tmp_path / "batch_broken" / "plan.json").write_text("{")
    lines = read_prior_storylines(tmp_path, "A", tmp_path / "batch_3")
    assert lines == ["Persona 2 is an operator | second", "Persona 0 is an operator | first"]
    assert read_prior_storylines(tmp_path, "A", tmp_path / "batch_3", limit=1) == lines[:1]


@pytest.mark.asyncio
async def test_scenario_selection_rejects_loaded_source_with_stale_registered_hash(tmp_path):
    import hashlib

    source = tmp_path / "Tiny.py"
    source.write_text(_WORLD_SOURCE)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    registry = tmp_path / "environments.json"
    entries = {name: {"path": str(source), "code_sha256": digest} for name in ("A", "B")}
    entries["B"]["code_sha256"] = "0" * 64
    registry.write_text(json.dumps(entries))
    gen = generator(tmp_path, ecosystem_name="Requests", environment_config_path=registry)
    tools = ToolManager(check_determinism=False, builtin_config_path="")
    gen.tool_manager = tools
    try:
        assert tools.register_server("A", str(source)) and tools.register_server("B", str(source))
        gen._validate_setup()
        assert gen._admitted_envs == ["A"]
        assert "source hash" in gen._admission_errors["B"]
        with pytest.raises(ValueError, match="unavailable members"):
            await gen._prepare_ecosystem(ScenGenContext(gen.config, "batch"), {"Requests": ecosystem()})

        entries["B"]["code_sha256"] = digest
        registry.write_text(json.dumps(entries))
        gen._validate_setup()
        await gen._prepare_ecosystem(ScenGenContext(gen.config, "batch"), {"Requests": ecosystem()})
        assert set(gen.ecosystem["environments"]) == {"A", "B"}
    finally:
        tools.shutdown()

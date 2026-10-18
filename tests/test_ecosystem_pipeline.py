"""Offline production orchestration: scopes, isolation, and honest batch accounting."""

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
async def test_setup_failure_still_writes_zero_yield_summary(tmp_path):
    gen = generator(tmp_path)

    def fail():
        raise ValueError("No compatible ecosystem environments")

    gen._validate_setup = fail
    with pytest.raises(ValueError, match="No compatible"):
        await gen.gen()
    assert gen.last_batch_summary["chains"] == []
    assert gen.last_batch_summary["valid_tasks"] == 0
    assert "No compatible" in gen.last_batch_summary["error"]
    assert json.loads((gen.batch_folder / "run.json").read_text())["chains"] == []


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
    from src.gen.scen_gen.ecosystem import read_target_counts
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
    assert json.loads((gen.batch_folder / "status.json").read_text())["outcome"] == "failed"


def test_prior_storylines_list_newest_other_plans_on_the_target(tmp_path):
    import os
    from src.gen.scen_gen.ecosystem import read_prior_storylines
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

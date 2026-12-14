"""Offline production paths: real family planning, checkpoints, and batch accounting."""
import asyncio
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from scripts.gen import run_gen
from src.gen import BATCH_SOFT_DEADLINE
from src.gen.env_gen import EnvGenConfig
from src.gen.grade_gen import GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig, QueryGenContext
from src.gen.query_gen.query import Event, Phase, Scenario, Task, Turn
from src.gen.scen_gen import ScenGen, ScenGenConfig, ScenGenContext
from src.utils.hashing import sha256_json


def read(path):
    return json.loads(path.read_text())


@pytest.mark.parametrize("hard,soft,tier,n,expected", [
    (None, None, "standard", 0, (None, None)), (0, None, "hard", 0, (None, None)),
    ("auto", None, "standard", 0, (2400, 1920)), ("auto", None, "hard", 0, (4800, 3900)),
    ("auto", None, "standard", 3, (6000, 5100)), ("auto", None, "hard", 2, (5400, 4500)),
    ("auto", None, "hard", 3, (7800, 6900)), (3600, None, "hard", 0, (3600, 2880)),
    (3600, 0, "hard", 0, (3600, None)), (.05, None, "hard", 0, (.05, None)),
    (None, 500, "hard", 0, (None, 500)),
])
def test_timeout_profiles(hard, soft, tier, n, expected):
    args = SimpleNamespace(batch_timeout=hard, batch_soft_timeout=soft, difficulty_tier=tier,
                           p1_contrastive_family=bool(n), p1_contrastive_family_variants=n)
    assert run_gen._resolve_batch_timeouts(args) == expected


@pytest.mark.parametrize("soft", [400, 401])
def test_invalid_timeout_order(soft):
    with pytest.raises(ValueError, match="must be less than"):
        run_gen._resolve_batch_timeouts(SimpleNamespace(batch_timeout=400, batch_soft_timeout=soft))


@pytest.mark.parametrize("value", [1, 6, 2.0, True])
def test_variant_config_validation(value):
    with pytest.raises(ValueError, match="integer between 2 and 5"):
        QueryGenConfig(contrastive_family_max_variants=value)


def test_authenticate_snapshot_before_constructing_generator(tmp_path):
    path = tmp_path / "lifecycle.json"
    path.write_text(json.dumps({"environment_bindings": {"HR": {"path": "envs/HR.py"}}}))
    with pytest.raises(ValueError, match="SHA-256 hash"):
        QueryGen(QueryGenConfig(save_folder=tmp_path, environment_config_path=path), GradeGenConfig())


def seed_context(config):
    at = "2026-10-10T08:00:00Z"
    state = {"HR": {"approved": True}}
    phase = Phase(id="opening", event=Event("Request received", at, "Reconcile the request"),
                  envs=["HR"], goal_kind="create_build", goal_dependencies={"HR": "request"})
    scenario = Scenario(narrative="Investigate the request.", start_time=at, state=state, phases=[phase],
                        seed_receipt=dict(status="seeded", envs=["HR"], automatic_counter_adjustments={},
                                          state_sha256=sha256_json(state)))
    return QueryGenContext(config=config, id="chain", persona="Clerk", envs=["HR", "Later"],
                           planning_envs=["HR", "Later"], scenarios=[scenario], plan={"persona": "Clerk"})


@pytest.fixture
def query(tmp_path):
    gen = object.__new__(QueryGen)
    gen.config = QueryGenConfig(save_folder=tmp_path, log_folder=tmp_path / "query")
    gen._task_folders, gen.batch_folder = {}, None
    gen.logger = SimpleNamespace(logger=logging.getLogger(__name__), task_logs={})
    gen.tool_manager = SimpleNamespace(
        builtin_servers=[], _servers={n: {"source_code": b"# fixture", "path": n} for n in ("HR", "Later")},
        canonicalize_config=lambda env, state: state, validate_state=lambda env, state: None,
    )
    gen.context_manager = Mock()
    gen.dump_log = AsyncMock()
    gen.grade_gen = SimpleNamespace(config=SimpleNamespace(log_folder=tmp_path / "grade"))
    gen._variant_generator = lambda *_: gen

    async def construct(context):
        phase = context.phases[0]
        task = Task(covered=[phase.id], validity_status="valid", grade_trustworthy=True)
        context.current_scenario.turns.append(Turn(tasks=[task], best_task=task))
        phase.status = "done"

    gen.construct = construct
    return gen


@pytest.mark.parametrize("mode", ["normal", "soft", "error", "cancel"])
async def test_family_durability(tmp_path, monkeypatch, query, mode):
    query.config.contrastive_family_concurrency = 1
    chain = seed_context(query.config)
    query.use_task_folder(chain.id, tmp_path)
    original = query.gen
    manifest = tmp_path / "family.json"
    calls = []

    async def run(*, context):
        if calls:
            assert len(read(manifest)["variants"]) == len(calls)
        calls.append(context)
        if len(calls) == 2 and mode == "error":
            raise RuntimeError("variant fault")
        if len(calls) == 2 and mode == "cancel":
            raise asyncio.CancelledError()
        await original(context=context)
        if mode == "soft":
            monkeypatch.setattr("src.gen.query_gen.run.past_soft_deadline", lambda: True)

    query.gen = run
    operation = query.gen_contrastive_family(chain, forbidden_env="HR")
    if mode == "cancel":
        with pytest.raises(asyncio.CancelledError):
            await operation
        assert len(calls) == 2 and read(manifest)["valid_tasks"] == 1
    else:
        result = await operation
        rows = read(manifest)["variants"]
        assert len(rows) == 3 and len(calls) == (1 if mode == "soft" else 3)
        assert result["family"].base_world.envs == ["HR"]
        assert result["valid_tasks"] == result["qualified_graders"] == {"soft": 1, "error": 2, "normal": 3}[mode]
        if mode == "error":
            assert rows[1]["outcome"] == "failed" and rows[1]["error"] == "RuntimeError: variant fault"
            assert rows[2]["valid_tasks"] == 1
        if mode == "soft":
            assert all(v["status"] == "skipped_soft_deadline" and v["folder"] is None for v in rows[1:])
        for ctx, row in zip(calls, rows):
            assert ctx.envs == ["HR"] and ctx.plan == chain.plan and ctx.plan is not chain.plan
            assert ctx.phases[0].goal_kind == ("create_build" if row["expected_action_mode"] == "mutate" else None)
            if row["valid_tasks"]:
                meta = read(Path(row["folder"]) / "phase_0/construction.json")["construction"]["family"]
                assert meta["split_group"] == read(manifest)["family_id"] == meta["family_id"]
                assert meta["variant_id"] == row["variant_id"]
                assert "work_primitives" in meta and "perturbation_operator" in meta
    assert query.batch_folder is None


async def test_qualify_but_skip_expired_repairs(query, monkeypatch):
    ctx = seed_context(query.config)
    task = Task(construction={"grade_feedback": {"feedback": [{"kind": "contract_defect", "owner": "query_gen"}]}})
    ctx.current_turn = Turn(tasks=[task])
    query._qualify_grade = AsyncMock()
    monkeypatch.setattr("src.gen.query_gen.run.past_soft_deadline", lambda: True)
    assert await query._grade_for_commit(ctx, task) is task
    query._qualify_grade.assert_awaited_once_with(ctx, task)
    assert ctx.current_turn.tasks == [task]


async def test_parallel_family_admission_and_isolation(query, tmp_path, monkeypatch):
    from src.gen.query_gen import run
    from src.gen.grade_gen import GradeGen

    chain = seed_context(query.config)
    parent = tmp_path / "family"
    query.batch_folder = tmp_path / "batch"
    query.use_task_folder(chain.id, parent)
    arrived, release = asyncio.Event(), asyncio.Event()
    entered, active, writes = [], set(), []
    for cls in (QueryGen, GradeGen):
        monkeypatch.setattr(cls, "load_models", lambda self: None)
        monkeypatch.setattr(cls, "load_agents", lambda self: None)
    query.grade_gen_config = GradeGenConfig(log_folder=tmp_path / "grade")
    query._request_gate = asyncio.Semaphore(4)
    workers = []

    def worker(ctx, folder):
        instance = QueryGen._variant_generator(query, ctx, folder)
        workers.append(instance)
        instance.construct = lambda c: run_variant(instance, c)
        return instance
    write = run.atomic_write

    def record(path, value, **kwargs):
        if path == parent / "family.json":
            writes.append([row["variant_id"] for row in value["variants"]])
        write(path, value, **kwargs)

    async def run_variant(instance, context):
        index = len(entered)
        entered.append(context)
        active.add(context.id)
        assert len(active) <= 2 and query.batch_folder == tmp_path / "batch"
        folder = query.task_folder(context)
        assert folder.parent == parent and query.logger.task_logs[context.id] == folder / "logs"
        if index == 0:
            await release.wait()
        elif index == 1:
            arrived.set()
        else:
            release.set()
        await query.construct(context)
        active.remove(context.id)

    monkeypatch.setattr(run, "atomic_write", record)
    query._variant_generator = worker
    job = asyncio.create_task(query.gen_contrastive_family(chain, forbidden_env="HR"))
    await asyncio.wait_for(arrived.wait(), 5)
    result = await asyncio.wait_for(job, 5)
    ids = [v.variant_id for v in result["family"].variants]
    assert writes == [[ids[1]], ids[1:], ids]
    assert [item["variant"].variant_id for item in result["variants"]] == ids
    assert all(Path(row["folder"]).joinpath("lifecycle.json").is_file() for row in result["variants"])
    assert len({id(ctx.init_state["HR"]) for ctx in entered}) == 3
    assert len({id(w.context_manager) for w in workers}) == len({id(w.logger) for w in workers}) == 3
    assert all(w._request_gate is query._request_gate is w.grade_gen._request_gate for w in workers)
    assert all(w.grade_gen.logger.task_logs is w.logger.task_logs for w in workers)
    assert not (query.batch_folder / "lifecycle.json").exists()


def test_nonpositive_concurrency_clamps_to_serial(tmp_path):
    assert QueryGenConfig(save_folder=tmp_path, contrastive_family_concurrency=0).contrastive_family_concurrency == 1


@pytest.mark.parametrize("family", [False, True])
async def test_scengen_dispatch_and_summary(tmp_path, query, family):
    query.config.contrastive_family_enabled = family
    query.config.contrastive_family_max_variants = 2
    scen = object.__new__(ScenGen)
    scen.query_gen, scen.batch_folder, scen.logger = query, tmp_path, query.logger
    scen._target_env = scen._family_result = None
    scen.config = ScenGenConfig(log_folder=tmp_path / "scen")
    chain = seed_context(query.config)
    query.use_task_folder(chain.id, tmp_path)
    scen._plan_scenario = AsyncMock()
    scen.seed = AsyncMock()
    query.gen_contrastive_family = AsyncMock(wraps=query.gen_contrastive_family)
    ctx = ScenGenContext(scen.config, "batch")
    await scen._run_batch(ctx, chain)
    scen._write_batch_summary(ctx, chain)
    result = read(tmp_path / "run.json")
    expected = 2 if family else 1
    assert chain.outcome == "succeeded"
    assert result["valid_tasks"] == result["qualified_graders"] == result["chains"][0]["phases_done"] == expected
    if family:
        query.gen_contrastive_family.assert_awaited_once_with(chain, family_folder=tmp_path)
        assert not chain.turns
        assert result["contrastive_family"] == read(tmp_path / "family.json")
        assert all(Path(v["folder"]).is_dir() for v in result["contrastive_family"]["variants"])
    else:
        query.gen_contrastive_family.assert_not_awaited()
        assert "contrastive_family" not in result


async def test_resume_branches_from_authenticated_seed(tmp_path, query, monkeypatch):
    src = tmp_path / "source"
    chain = seed_context(query.config)
    query.use_task_folder(chain.id, src)
    query._save_sample(chain, status="generating", outcome="incomplete")
    before = {p: p.read_bytes() for p in src.rglob("*") if p.is_file()}
    config_path = src / "lifecycle.json"
    manager = Mock(return_value=query.tool_manager)
    monkeypatch.setattr("src.gen.query_gen.run.ToolManager", manager)
    def factory(config, _, *, batch_folder):
        query.config, query.batch_folder = config, batch_folder
        return query
    monkeypatch.setattr(run_gen, "QueryGen", factory)
    dst = tmp_path / "runs"
    args = run_gen.parser().parse_args(["--resume", str(config_path), "--save-folder", str(dst),
        "--batch-timeout", "AUTO", "--p1-contrastive-family", "--p1-contrastive-family-variants", "2"])
    await run_gen.run_querygen(args)
    manager.assert_called_once_with(str(config_path), require_snapshot_hashes=True)
    assert before == {p: p.read_bytes() for p in src.rglob("*") if p.is_file()}
    folder, = dst.iterdir()
    record = read(folder / "run.json")
    assert record["timeouts"] == {"batch_timeout": 4200, "batch_soft_timeout": 3360}
    assert record["valid_tasks"] == record["qualified_graders"] == 2
    assert record["contrastive_family"] == read(folder / "status.json")["contrastive_family"]
    assert record["generation_outcome"] == "succeeded"


async def test_deadline_scoped_to_fresh_run(tmp_path, monkeypatch):
    args = run_gen.parser().parse_args(["--save-folder", str(tmp_path), "--batch-timeout", "auto"])
    async def generate():
        assert BATCH_SOFT_DEADLINE.get() not in (None, 123)
    monkeypatch.setattr(run_gen, "ScenGen", lambda *a, **kw: SimpleNamespace(
        gen=generate, last_batch_summary={"valid_tasks": 1}))
    token = BATCH_SOFT_DEADLINE.set(123)
    try:
        folder, err = await run_gen._generate(0, EnvGenConfig(), args)
        assert err is None and BATCH_SOFT_DEADLINE.get() == 123
        assert read(folder / "run.json")["timeouts"]["batch_soft_timeout"] == 1920
    finally:
        BATCH_SOFT_DEADLINE.reset(token)


@pytest.mark.parametrize("committed", [False, True])
async def test_resume_timeout_preserves_yield(tmp_path, monkeypatch, committed):
    src = tmp_path / "source"
    src.mkdir()
    (src / "lifecycle.json").write_text("{}")
    task = {"validity_status": "valid", "grade_trustworthy": True}
    monkeypatch.setattr(run_gen, "load_query_sample", lambda _: dict(environment_config_path="registry",
        scenarios=[{"turns": [{"best_task": task}] if committed else []}]))
    async def generate(**kwargs):
        assert BATCH_SOFT_DEADLINE.get() not in (None, 123)
        await asyncio.Event().wait()
    monkeypatch.setattr(run_gen, "QueryGen", lambda *a, **kw: SimpleNamespace(gen=generate))
    cleanup = []
    monkeypatch.setattr(run_gen, "_shutdown", lambda _: cleanup.append(BATCH_SOFT_DEADLINE.get()))
    args = run_gen.parser().parse_args(["--resume", str(src), "--batch-timeout", ".04", "--batch-soft-timeout", ".02"])
    token = BATCH_SOFT_DEADLINE.set(123)
    try:
        if committed:
            await run_gen.run_querygen(args)
        else:
            with pytest.raises(RuntimeError, match="1/1 QueryGen run"):
                await run_gen.run_querygen(args)
        assert cleanup == [123] and BATCH_SOFT_DEADLINE.get() == 123
    finally:
        BATCH_SOFT_DEADLINE.reset(token)
    record = read(src / "run.json")
    assert record["timeouts"] == {"batch_timeout": .04, "batch_soft_timeout": .02}
    assert record["generation_outcome"] == "timeout"
    assert record["valid_tasks"] == record["qualified_graders"] == int(committed)
    status = read(src / "status.json")
    assert status["outcome"] == ("partial" if committed else "failed") and status["reason_code"] == "batch_timeout"


@pytest.mark.parametrize("mode,valid,outcome,reason", [
    ("soft", 1, "partial", "soft_deadline"),
    ("fault", 1, "partial", "partial_family"),
    ("all_failed", 0, "failed", "no_valid_tasks"),
    ("timeout", 1, "partial", "batch_timeout"),
])
async def test_fresh_family_batch_accounting(tmp_path, query, monkeypatch, mode, valid, outcome, reason):
    args = run_gen.parser().parse_args(["--save-folder", str(tmp_path / "runs"), "--p1-contrastive-family",
        "--p1-contrastive-family-variants", "2", "--batch-timeout", ".2" if mode == "timeout" else "auto"])
    construct = query.construct
    calls = []

    async def work(ctx):
        calls.append(ctx)
        if mode == "all_failed" or (mode == "fault" and len(calls) > 1):
            raise RuntimeError("unavailable")
        if mode == "timeout" and len(calls) > 1:
            await asyncio.Event().wait()
        await construct(ctx)
        if mode == "soft":
            monkeypatch.setattr("src.gen.query_gen.run.past_soft_deadline", lambda: True)

    def build(config, *, query_gen_config, grade_gen_config, batch_folder):
        scen = object.__new__(ScenGen)
        scen.config, scen.batch_folder = config, batch_folder
        scen.query_gen, scen.logger, scen.tool_manager = query, query.logger, query.tool_manager
        scen.context_manager = Mock()
        query.config, query.construct = query_gen_config, work
        scen.dump_pending_logs = query.dump_pending_logs = query.grade_gen.dump_pending_logs = AsyncMock()
        scen._validate_setup = Mock()
        async def prepare(*args):
            scen.ecosystem, scen._first_target = {"environments": ["HR", "Later"]}, "HR"
        async def plan(chain, **kwargs):
            seed = seed_context(chain.config)
            chain.scenarios, chain.envs, chain.plan = seed.scenarios, seed.envs, seed.plan
        scen._prepare_ecosystem, scen._plan_scenario, scen.seed = prepare, plan, AsyncMock()
        return scen

    monkeypatch.setattr(run_gen, "ScenGen", build)
    monkeypatch.setattr("src.gen.scen_gen.load_ecosystems", lambda _: {})
    folder, error = await run_gen._generate(0, EnvGenConfig(), args)
    record = read(folder / "run.json")
    assert (error is not None) == (not valid)
    assert record["valid_tasks"] == record["qualified_graders"] == valid
    assert record["outcome"] == outcome
    expected = "timeout" if mode == "timeout" else ("incomplete" if valid else "failed")
    assert record["generation_outcome"] == expected
    assert record["contrastive_family"] == read(folder / "family.json")
    assert read(folder / "status.json")["reason_code"] == reason


@pytest.mark.parametrize("problem", ["missing_receipt", "tampered_state"])
async def test_reject_invalid_family_checkpoint(tmp_path, query, monkeypatch, problem):
    chain = seed_context(query.config)
    query.use_task_folder(chain.id, tmp_path)
    query._save_sample(chain, status="generating", outcome="incomplete")
    path = tmp_path / "lifecycle.json"
    checkpoint = read(path)
    if problem == "missing_receipt":
        checkpoint["scenarios"][0]["seed_receipt"] = {}
    else:
        checkpoint["scenarios"][0]["state"]["HR"]["approved"] = False
    path.write_text(json.dumps(checkpoint))
    monkeypatch.setattr("src.gen.query_gen.run.ToolManager", lambda *args, **kwargs: query.tool_manager)
    with pytest.raises(ValueError, match="Seed receipt|snapshot hash"):
        await query.gen_contrastive_family(ckpt_path=tmp_path, family_folder=tmp_path / "branch")
    assert not (tmp_path / "branch").exists()

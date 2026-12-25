"""Production entry-point lifecycle boundaries, with all model calls replaced offline."""
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import asyncio
import json

import pytest

from scripts.gen import run_ecogen, run_gen
from src.data.task_bundle import save_status
from src.gen import Gen, GenConfig
from src.gen.env_gen import EnvGenConfig
from src.gen.env_gen.evolve import EvolutionResult
from src.utils import provenance
from src.utils.run_metadata import merge_run_metadata


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [False, True])
async def test_only_automatic_new_ecosystem_failure_falls_back(runner, monkeypatch, explicit):
    from src.gen.eco_gen import HandoffValidationError
    runner.args.ecosystem_name = "Requested" if explicit else None
    monkeypatch.setattr(runner.fake_scengen, "ecosystem", {"name": "ExampleSystems"}, raising=False)
    audit = {"status": "incomplete", "artifact": "audit.json", "error": "round budget"}
    create = AsyncMock(side_effect=HandoffValidationError("PendingNew", audit))
    folder, failure = await run_gen._generate(0, EnvGenConfig(evolve=False), runner.args, create_ecosystem=create)
    record = read(folder / "run.json")
    if explicit:
        assert isinstance(failure, HandoffValidationError) and not runner.created
        assert "ecosystem_fallback" not in record
    else:
        assert failure is None and record["valid_tasks"] == 2
        assert record["ecosystem_fallback"]["failed_ecosystem"] == "PendingNew"
        assert record["ecosystem_fallback"]["selected_ecosystem"] == "ExampleSystems"
        assert record["ecosystem_fallback"]["handoff_audit"] == audit
        assert "created_ecosystem" not in record


@pytest.mark.asyncio
async def test_arbitrary_ecosystem_failure_does_not_trigger_fallback(runner):
    create = AsyncMock(side_effect=ValueError("invalid configuration"))
    folder, failure = await run_gen._generate(0, EnvGenConfig(evolve=False), runner.args, create_ecosystem=create)
    assert isinstance(failure, ValueError) and not runner.created
    assert "ecosystem_fallback" not in read(folder / "run.json")


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_gen, "run_id", lambda: "offline_process")
    monkeypatch.setattr(run_gen, "_run_prefix", lambda: "20261015_offline_process")
    options = run_gen.parser().parse_args([
        "--environment-config", str(tmp_path / "registry.json"),
        "--save-folder", str(tmp_path / "task"), "--no-evolve",
        "--ecosystem-probability", "0", "--no-enable-envs-extension",
    ])
    library = tmp_path / "envs_verified" / "tools"
    library.mkdir(parents=True)
    source = library / "Example.py"
    source.write_text("revision = 0\n")
    (tmp_path / "registry.json").write_text('{}')
    created = []
    recovered = []
    monkeypatch.setattr(run_gen, "recover_pending_publication", lambda *args, **kwargs: recovered.append((args, kwargs)))

    class FakeScenGen:
        def __init__(self, config, *, query_gen_config, grade_gen_config, batch_folder):
            self.config, self.query_config, self.grade_config = config, query_gen_config, grade_gen_config
            self.folder = Path(batch_folder)
            assert self.folder.is_dir() and (self.folder / "run.json").is_file()
            self.source = source.read_text()
            self.last_batch_summary = {"lifecycles_attempted": 1, "lifecycles_completed": 1,
                                       "valid_tasks": 2, "qualified_graders": 2}
            self.tool_manager = SimpleNamespace(shutdown=lambda: None)
            created.append(self)

        async def gen(self):
            merge_run_metadata(self.folder, target_env="Example", ecosystem="ExampleSystems")
            (self.folder / "envs").mkdir()
            (self.folder / "envs" / "Example.py").write_text(self.source)
            for name in ("ScenGen", "QueryGen", "GradeGen"):
                logs = self.folder / "logs" / name
                logs.mkdir(parents=True)
                (logs / "offline.json").write_text('{}')
            for index in range(2):
                (self.folder / f"phase_{index}").mkdir()
            (self.folder / "lifecycle.json").write_text('{}')
            save_status(self.folder, stage="done", outcome="completed")

    monkeypatch.setattr(run_gen, "ScenGen", FakeScenGen)
    return SimpleNamespace(root=tmp_path, source=source, created=created, recovered=recovered,
                           fake_scengen=FakeScenGen, args=options)


@pytest.mark.asyncio
async def test_batches_are_flat_fresh_and_local_even_when_evolution_disabled(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "EcoGen", lambda _: pytest.fail("Default sampling must reuse ecosystems"))
    runner.args.num_batches = 3
    runner.args.evolve = False
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda *_args, **_kwargs: pytest.fail("Disabled evolution constructed a generator")))
    await run_gen.run_scengen(runner.args)
    folders = sorted((runner.root / "task").iterdir())
    assert len(folders) == len(runner.created) == 3
    # Recovery runs once, before the pool loads the library.
    assert len(runner.recovered) == 1
    assert len({id(gen) for gen in runner.created}) == 3
    assert [gen.config.seed for gen in runner.created] == [run_gen._batch_seed(30, i) for i in range(3)]
    for folder, gen in zip(folders, runner.created):
        assert folder.name.startswith("20261015_offline_process_")
        assert gen.config.log_folder == folder / "logs" / "ScenGen"
        assert gen.query_config.log_folder == folder / "logs" / "QueryGen"
        assert gen.grade_config.log_folder == folder / "logs" / "GradeGen"
        assert read(folder / "run.json")["evolution"]["outcome"] == "disabled"
        assert read(folder / "run.json")["valid_tasks"] == 2
        assert (folder / "phase_0").is_dir() and (folder / "phase_1").is_dir()
    assert {path.name for path in runner.root.iterdir()} == {"envs_verified", "task", "registry.json"}
    assert not list((runner.root / "task").rglob("batches"))


def test_batch_seeds_are_repeatable_and_disjoint_between_adjacent_run_seeds():
    first = [run_gen._batch_seed(1301, i) for i in range(60)]
    second = [run_gen._batch_seed(1302, i) for i in range(60)]
    assert len(set(first)) == len(set(second)) == 60
    assert set(first).isdisjoint(second)
    assert first == [run_gen._batch_seed(1301, i) for i in range(60)]


def test_ecosystem_worker_seed_salt_is_stable_and_disjoint():
    args = SimpleNamespace(ecosystem_name="Alpha")
    a = run_gen._worker_seed(1301, args, "seed")
    b = run_gen._worker_seed(1301, SimpleNamespace(ecosystem_name="Beta"), "seed")
    assert a == run_gen._worker_seed(1301, args, "seed")
    assert a != b
    args.seed = 1301
    assert run_gen._worker_seed(1301, args, "seed") == 1301
    assert run_gen._worker_seed(1301, args, "writing_seed") != 1301
    args.writing_seed = 0
    assert run_gen._worker_seed(0, args, "writing_seed") == 0
    assert run_gen._worker_seed(1301, SimpleNamespace(ecosystem_name=None), "seed", "Pinned") != 1301


@pytest.mark.asyncio
async def test_runner_preserves_configured_compaction_and_final_pipeline_stage(runner):
    folder, failure = await run_gen._generate(0, EnvGenConfig(evolve=False), runner.args)
    assert failure is None
    assert runner.created[0].query_config.enable_propose_compaction is True
    assert read(folder / "run.json")["pipeline_stage"] == "done"


@pytest.mark.asyncio
async def test_no_yield_is_blocked_in_both_status_and_run_record(runner, monkeypatch):
    async def blocked(gen):
        gen.last_batch_summary = {"valid_tasks": 0, "qualified_graders": 0,
                                  "chains": [{"outcome": "blocked"}]}
        save_status(gen.folder, stage="query", outcome="blocked", reason_code="budget")

    monkeypatch.setattr(runner.fake_scengen, "gen", blocked)
    folder, failure = await run_gen._generate(0, EnvGenConfig(evolve=False), runner.args)
    assert isinstance(failure, run_gen.NoYield)
    assert read(folder / "run.json")["outcome"] == "blocked"
    assert read(folder / "status.json")["outcome"] == "blocked"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [None, RuntimeError("failed")])
async def test_main_closes_litellm_clients_even_on_failure(monkeypatch, failure):
    monkeypatch.setattr(run_gen, "generation_startup", lambda *_a: None)
    monkeypatch.setattr(run_gen.signal, "signal", lambda *_a: None)
    monkeypatch.setattr(run_gen, "run_scengen", AsyncMock(side_effect=failure))
    close = AsyncMock()
    monkeypatch.setattr(run_gen.litellm, "close_litellm_async_clients", close)
    args = run_gen.parser().parse_args([])
    if failure:
        with pytest.raises(RuntimeError, match="failed"):
            await run_gen.main(args)
    else:
        await run_gen.main(args)
    close.assert_awaited_once()


@dataclass
class Result:
    outcome: str
    changed_environments: list
    reason: str = ""
    action: str | None = None


@pytest.mark.asyncio
async def test_enabled_evolution_publishes_per_lifecycle_without_changing_old_snapshots(runner, monkeypatch):
    runner.args.num_batches = 4
    runner.args.concurrency = 2
    runner.args.evolve = True
    evidence = []

    class FakeEvo:
        def __init__(self, config):
            assert config.evolve

        async def evolve(self, folder):
            evidence.append(read(folder / "run.json"))
            runner.source.write_text(f"revision = {len(evidence)}\n")
            return Result("published", ["Example"])

    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=FakeEvo))
    await run_gen.run_scengen(runner.args)
    # Each lifecycle publishes as it finishes; every later batch loads the latest library
    assert [gen.source for gen in runner.created] == [f"revision = {index}\n" for index in range(4)]
    assert runner.source.read_text() == "revision = 4\n"
    assert [read(gen.folder / "run.json")["evolution"]["outcome"] for gen in runner.created] == ["published"] * 4
    assert all(item["valid_tasks"] == 2 and item["generation_outcome"] == "completed" for item in evidence)
    assert [(gen.folder / "envs" / "Example.py").read_text() for gen in runner.created] == [gen.source for gen in runner.created]


@pytest.mark.asyncio
async def test_requested_admission_keeps_publication_if_matching_fails(runner, monkeypatch):
    from src.gen.env_gen import EnvGenConfig
    from src.gen.env_gen.evolve import EvolutionResult

    folder = run_gen._new_batch_folder(0, runner.args.save_folder)
    result = EvolutionResult("published", "Missing capability", "request", ["NewDesk"],
                             {"admitted": True}, {"NewDesk": {"after": "published-hash"}})
    evolve = AsyncMock(return_value=result)
    match = AsyncMock(side_effect=OSError("Registry unavailable"))
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda _config: SimpleNamespace(evolve=evolve)))
    monkeypatch.setattr(run_gen, "EcoGen", lambda _config: SimpleNamespace(bind=match))
    config = EnvGenConfig(evolve=True, environment_config_path=runner.root / "registry.json")
    assert isinstance(await run_gen._evolve(0, folder, config, runner.args), OSError)
    saved = read(folder / "run.json")["evolution"]
    assert saved["outcome"] == "published" and saved["validation"]["admitted"]
    assert saved["source_hashes"] == {"NewDesk": {"after": "published-hash"}}
    assert saved["validation"]["ecosystem_bound"] is False
    assert saved["validation"]["ecosystem_error"] == "Registry unavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize("first_match_fails", [False, True])
async def test_each_requested_action_is_matched_without_losing_other_publications(runner, monkeypatch, first_match_fails):
    from src.gen.env_gen import EnvGenConfig
    from src.gen.env_gen.evolve import EvolutionResult

    folder = run_gen._new_batch_folder(0, runner.args.save_folder)
    actions = [
        {"action": "repair", "outcome": "published", "changed_environments": ["ExistingDesk"]},
        {"action": "request", "outcome": "published", "changed_environments": ["FirstDesk"],
         "validation": {"admitted": True}},
        {"action": "request", "outcome": "published", "changed_environments": ["SecondDesk"],
         "validation": {"admitted": True}},
    ]
    result = EvolutionResult("published", "Three independent actions", changed_environments=[
        "ExistingDesk", "FirstDesk", "SecondDesk"], actions=actions)
    evolve = AsyncMock(return_value=result)
    match = AsyncMock(side_effect=[OSError("First match unavailable") if first_match_fails else
                                  {"bindings": {"FirstDesk": ["WorldOne"]}},
                                  {"bindings": {"SecondDesk": ["WorldTwo"]}}])
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda _config: SimpleNamespace(evolve=evolve)))
    monkeypatch.setattr(run_gen, "EcoGen", lambda _config: SimpleNamespace(bind=match))
    config = EnvGenConfig(evolve=True, environment_config_path=runner.root / "registry.json")
    error = await run_gen._evolve(0, folder, config, runner.args)
    assert isinstance(error, OSError) if first_match_fails else error is None
    assert [call.args[0] for call in match.await_args_list] == [["FirstDesk"], ["SecondDesk"]]
    saved = read(folder / "run.json")["evolution"]
    assert saved["outcome"] == "published"
    assert saved["changed_environments"] == ["ExistingDesk", "FirstDesk", "SecondDesk"]
    assert all(action["outcome"] == "published" for action in saved["actions"])
    first, second = saved["actions"][1:]
    assert first["validation"]["admitted"] and second["validation"]["admitted"]
    assert second["validation"]["ecosystems"] == ["WorldTwo"]
    if first_match_fails:
        assert first["validation"]["ecosystem_bound"] is False
        assert first["validation"]["ecosystem_error"] == "First match unavailable"
    else:
        assert first["validation"]["ecosystems"] == ["WorldOne"]


@pytest.mark.asyncio
async def test_evolution_exception_keeps_transactionally_saved_actions(runner, monkeypatch):
    from src.gen.env_gen import EnvGenConfig

    folder = run_gen._new_batch_folder(0, runner.args.save_folder)
    published = {"outcome": "published", "action": "repair", "environment": "ExistingDesk",
                 "changed_environments": ["ExistingDesk"], "edit_id": "committed-edit"}

    async def evolve(path):
        merge_run_metadata(path, evolution={"outcome": "published", "actions": [published],
                                            "changed_environments": ["ExistingDesk"]})
        raise OSError("Later action could not finish")

    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda _config: SimpleNamespace(evolve=evolve)))
    config = EnvGenConfig(evolve=True, environment_config_path=runner.root / "registry.json")
    assert isinstance(await run_gen._evolve(0, folder, config, runner.args), OSError)
    saved = read(folder / "run.json")["evolution"]
    assert saved["outcome"] == "failed"
    assert saved["actions"] == [published]
    assert saved["changed_environments"] == ["ExistingDesk"]


@pytest.mark.asyncio
async def test_failed_generation_stays_local_is_eligible_for_critique_and_next_batch_continues(runner, monkeypatch):
    runner.args.num_batches = 3
    runner.args.evolve = True
    original = runner.fake_scengen.gen
    seen = []

    async def gen(self):
        if len(runner.created) == 1:
            save_status(self.folder, stage="seed", outcome="failed", reason_code="seeding_failed", error="ValueError: unsupported")
            raise ValueError("unsupported")
        await original(self)

    class FakeEvo:
        def __init__(self, _config):
            pass

        async def evolve(self, folder):
            seen.append(folder)
            return Result("unchanged", [], "No implementation defect.")

    monkeypatch.setattr(runner.fake_scengen, "gen", gen)
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=FakeEvo))
    with pytest.raises(RuntimeError, match="1/3"):
        await run_gen.run_scengen(runner.args)
    assert len(runner.created) == len(seen) == 3
    first = runner.created[0].folder
    assert read(first / "status.json")["stage"] == "seed"
    assert read(first / "status.json")["reason_code"] == "seeding_failed"
    assert read(first / "run.json")["generation_outcome"] == "failed"
    assert read(first / "run.json")["evolution"]["outcome"] == "unchanged"
    assert not (runner.root / "log_v5").exists()




@pytest.mark.asyncio
async def test_evolution_exception_is_reported_separately_and_later_batches_continue(runner, monkeypatch):
    runner.args.num_batches = 2
    runner.args.evolve = True

    class FakeEvo:
        def __init__(self, _config):
            pass

        async def evolve(self, _folder):
            raise RuntimeError("publication failed")

    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=FakeEvo))
    with pytest.raises(RuntimeError, match="2/2"):
        await run_gen.run_scengen(runner.args)
    for gen in runner.created:
        record = read(gen.folder / "run.json")
        assert record["generation_outcome"] == "completed"
        assert record["evolution"]["outcome"] == "failed"
        assert record["outcome"] == "completed"


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["failed", "incomplete"])
async def test_returned_failed_evolution_is_a_failure_even_without_an_exception(runner, monkeypatch, outcome):
    runner.args.num_batches = 1
    runner.args.evolve = True

    class FakeEvo:
        def __init__(self, _config):
            pass

        async def evolve(self, _folder):
            return Result(outcome, [], "Required validation could not finish")

    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=FakeEvo))
    with pytest.raises(RuntimeError, match="1/1"):
        await run_gen.run_scengen(runner.args)
    record = read(runner.created[0].folder / "run.json")
    assert record["generation_outcome"] == "completed"
    assert record["evolution"]["outcome"] == outcome
    assert record["outcome"] == "completed"


@pytest.mark.asyncio
async def test_failed_recovery_blocks_generation_and_critique(runner, monkeypatch):
    runner.args.num_batches = 1
    runner.args.evolve = True

    def recover(*_args, **_kwargs):
        raise OSError("Cannot restore prior environment source")

    monkeypatch.setattr(run_gen, "recover_pending_publication", recover)
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda *_args: pytest.fail("Critique started after failed recovery")))
    with pytest.raises(OSError, match="restore"):
        await run_gen.run_scengen(runner.args)
    assert not runner.created
    assert not (runner.root / "task").exists()


@pytest.mark.asyncio
async def test_cancellation_lets_running_batches_finish_and_starts_no_other(runner, monkeypatch):
    runner.args.num_batches = 4
    runner.args.concurrency = 2
    original = runner.fake_scengen.gen

    async def cancel_first(self):
        if self is runner.created[0]:
            await asyncio.sleep(0.01) # The pool's second batch is still running
            raise asyncio.CancelledError()
        await asyncio.sleep(0.05)
        await original(self)

    monkeypatch.setattr(runner.fake_scengen, "gen", cancel_first)
    with pytest.raises(asyncio.CancelledError):
        await run_gen.run_scengen(runner.args)
    assert len(runner.created) == len(list((runner.root / "task").iterdir())) == 2
    first, second = (gen.folder for gen in runner.created)
    assert read(first / "run.json")["outcome"] == "interrupted"
    assert (read(first / "status.json")["outcome"], read(first / "status.json")["reason_code"]) == (
        "interrupted", "batch_interrupted")
    assert read(second / "run.json")["outcome"] == "completed"
    # A finished lifecycle is evolved even when another in its round was interrupted
    assert read(second / "run.json")["evolution"]["outcome"] == "disabled"


@pytest.mark.asyncio
async def test_batch_pool_refills_as_batches_finish(runner, monkeypatch):
    runner.args.num_batches = 5
    runner.args.concurrency = 3
    original = runner.fake_scengen.gen
    active, peaks = [], []

    async def slow(self):
        active.append(self)
        peaks.append(len(active))
        await asyncio.sleep(0.01)
        await original(self)
        active.remove(self)

    monkeypatch.setattr(runner.fake_scengen, "gen", slow)
    await run_gen.run_scengen(runner.args)
    # A finished batch's slot is refilled at once instead of waiting for a round
    assert peaks[:3] == [1, 2, 3] and peaks[3] >= 2 and max(peaks) == 3 and len(peaks) == 5
    assert len(list((runner.root / "task").iterdir())) == 5


@pytest.mark.asyncio
@pytest.mark.parametrize("override", [None, "standard"])
async def test_resume_constructs_against_frozen_registry_and_phase_branch_is_flat(runner, monkeypatch, override):
    previous = runner.root / "task" / "previous"
    (previous / "envs").mkdir(parents=True)
    (previous / "envs" / "Example.py").write_text("revision = frozen\n")
    (previous / "lifecycle.json").write_text('{}')
    merge_run_metadata(previous, configs={"QueryGenConfig": {"difficulty_tier": "hard"}})
    runner.args.difficulty_tier = override
    runner.args.p1_contrastive_family_concurrency = 3
    phase = previous / "phase_0"
    phase.mkdir()
    constructed = []
    registry = str((previous / "lifecycle.json").resolve())

    def checkpoint(path):
        return {"id": "previous-id", "environment_config_path": registry,
                "task_selection": {"scenario": 0, "turn": 0} if Path(path) == phase else None}

    class FakeQueryGen:
        def __init__(self, config, grade_config, *, batch_folder):
            assert str(config.environment_config_path) == registry
            assert config.difficulty_tier == (override or "hard")
            assert config.contrastive_family_concurrency == 3
            assert (Path(batch_folder) / "run.json").is_file()
            assert config.log_folder == Path(batch_folder) / "logs" / "QueryGen"
            constructed.append(Path(batch_folder))

        async def gen(self, *, ckpt_path):
            return SimpleNamespace(turns=[], outcome="succeeded", error=None)

    monkeypatch.setattr(run_gen, "QueryGen", FakeQueryGen)
    monkeypatch.setattr(run_gen, "load_query_sample", checkpoint)
    runner.args.resume = [previous, phase]
    await run_gen.run_querygen(runner.args)
    assert constructed[0] == previous
    assert constructed[1].parent == previous.parent and constructed[1] != previous
    assert len(list(previous.parent.iterdir())) == 2
    assert (previous / "envs" / "Example.py").read_text() == "revision = frozen\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome,error,valid_tasks,fails", [
    ("failed", "bad checkpoint", 0, True),
    ("blocked", None, 0, True),
    ("blocked", None, 1, False),
])
async def test_checkpoint_outcomes_distinguish_failure_from_partial_yield(runner, monkeypatch, outcome, error, valid_tasks, fails):
    turns = [SimpleNamespace(best_task=SimpleNamespace(validity_status="valid"))] if valid_tasks else []
    generation = AsyncMock(return_value=SimpleNamespace(outcome=outcome, error=error, turns=turns))
    monkeypatch.setattr(run_gen, "QueryGen", lambda *_args, **_kwargs: SimpleNamespace(gen=generation))
    monkeypatch.setattr(run_gen, "load_query_sample", lambda _path: {
        "environment_config_path": str(runner.root / "registry.json"),
    })
    runner.args.resume = [Path("checkpoint.json")]
    if fails:
        with pytest.raises(RuntimeError, match="1/1 QueryGen run"):
            await run_gen.run_querygen(runner.args)
    else:
        await run_gen.run_querygen(runner.args)
    generation.assert_awaited_once()




def test_reused_run_id_gets_a_fresh_batch_folder(runner):
    first, second = run_gen._new_batch_folder(0, runner.args.save_folder), run_gen._new_batch_folder(0, runner.args.save_folder)
    assert first != second and second.name.startswith("20261015_offline_process_0000_")
    assert read(second / "run.json")["batch_id"] == second.name


@pytest.mark.asyncio
async def test_unwritable_batch_folder_is_a_batch_failure_not_an_interrupt(runner, monkeypatch):
    def fail(index, save_folder):
        raise OSError("disk full")

    monkeypatch.setattr(run_gen, "_new_batch_folder", fail)
    with pytest.raises(RuntimeError, match="1/1"):
        await run_gen.run_scengen(runner.args)


@pytest.mark.asyncio
async def test_each_lifecycle_is_evolved_as_soon_as_it_finishes(runner, monkeypatch):
    runner.args.num_batches = 2
    runner.args.concurrency = 2
    runner.args.evolve = True
    original = runner.fake_scengen.gen
    order = []

    async def slow_first(self):
        if self is runner.created[0]:
            await asyncio.sleep(0.05)
        await original(self)
        order.append(("generated", self.folder.name))

    class FakeEvo:
        def __init__(self, _config):
            pass

        async def evolve(self, folder):
            order.append(("evolved", folder.name))
            return Result("unchanged", [], "No defect.")

    monkeypatch.setattr(runner.fake_scengen, "gen", slow_first)
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=FakeEvo))
    await run_gen.run_scengen(runner.args)
    first, second = (gen.folder.name for gen in runner.created)
    assert order == [("generated", second), ("evolved", second), ("generated", first), ("evolved", first)]


@pytest.mark.asyncio
async def test_a_timed_out_batch_keeps_its_committed_phases_and_the_run_continues(runner, monkeypatch):
    runner.args.num_batches = 2
    runner.args.batch_timeout = 0.05
    original = runner.fake_scengen.gen

    async def slow_first(self):
        await original(self)
        if self is runner.created[0]:
            await asyncio.sleep(5)

    monkeypatch.setattr(runner.fake_scengen, "gen", slow_first)
    await run_gen.run_scengen(runner.args)
    first, second = (gen.folder for gen in runner.created)
    assert read(first / "run.json")["generation_outcome"] == "timeout"
    assert (read(first / "status.json")["outcome"], read(first / "status.json")["reason_code"]) == (
        "partial", "batch_timeout")
    assert read(second / "run.json")["generation_outcome"] == "completed"


@pytest.mark.asyncio
async def test_a_batch_without_valid_tasks_fails_the_run_only_when_no_batch_yields(runner, monkeypatch):
    runner.args.num_batches = 2
    original_init = runner.fake_scengen.__init__

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        if len(runner.created) == 1:
            self.last_batch_summary = {**self.last_batch_summary, "valid_tasks": 0, "qualified_graders": 0}

    monkeypatch.setattr(runner.fake_scengen, "__init__", init)
    await run_gen.run_scengen(runner.args)
    assert read(runner.created[0].folder / "status.json")["reason_code"] == "no_valid_tasks"


@pytest.mark.asyncio
async def test_an_unreachable_provider_starts_no_batch(runner, monkeypatch):
    runner.args.num_batches = 2
    runner.args.health_url = "http://offline.example/health"
    monkeypatch.setattr(run_gen, "_provider_ready", AsyncMock(return_value=False))
    with pytest.raises(RuntimeError, match="Provider unreachable"):
        await run_gen.run_scengen(runner.args)
    assert not runner.created


@pytest.mark.asyncio
async def test_a_run_where_no_batch_yields_fails(runner, monkeypatch):
    runner.args.num_batches = 2
    original_init = runner.fake_scengen.__init__

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self.last_batch_summary = {**self.last_batch_summary, "valid_tasks": 0, "qualified_graders": 0}

    monkeypatch.setattr(runner.fake_scengen, "__init__", init)
    with pytest.raises(RuntimeError, match="2/2 batch"):
        await run_gen.run_scengen(runner.args)


@pytest.mark.asyncio
async def test_a_timeout_error_inside_a_batch_is_a_failure_not_the_batch_limit(runner, monkeypatch):
    runner.args.num_batches = 1

    async def raise_timeout(self):
        raise TimeoutError("a request timed out")

    monkeypatch.setattr(runner.fake_scengen, "gen", raise_timeout)
    with pytest.raises(RuntimeError, match="failed generation"):
        await run_gen.run_scengen(runner.args)
    assert read(runner.created[0].folder / "run.json")["generation_outcome"] == "failed"


@pytest.mark.asyncio
async def test_lifecycles_on_one_env_evolve_one_at_a_time_and_others_meanwhile(runner, monkeypatch):
    runner.args.num_batches = 3
    runner.args.concurrency = 3
    runner.args.evolve = True
    (runner.root / "registry.json").write_text(json.dumps({"Example": {}, "Other": {}}))
    original = runner.fake_scengen.gen

    async def third_on_other(self):
        await original(self)
        if self.folder.name.endswith("_0002"):
            (self.folder / "envs" / "Example.py").rename(self.folder / "envs" / "Other.py")
    active, seen = set(), []

    class FakeEvo:
        def __init__(self, _config):
            pass

        async def evolve(self, folder):
            active.add(folder.name)
            seen.append(set(active))
            await asyncio.sleep(0.05)
            active.discard(folder.name)
            return Result("unchanged", [], "No defect.")

    monkeypatch.setattr(runner.fake_scengen, "gen", third_on_other)
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=FakeEvo))
    await run_gen.run_scengen(runner.args)
    first, second, third = sorted(gen.folder.name for gen in runner.created)
    assert not any({first, second} <= running for running in seen)
    assert any(third in running and len(running) == 2 for running in seen)


@pytest.mark.asyncio
@pytest.mark.parametrize("valid_tasks,error,outcome", [
    (1, "TimeoutError: provider request failed", "failed"),
    (0, "TimeoutError: provider request failed", "failed"),
    (1, None, "failed"),
    (1, "ValueError: finalization failed", "succeeded"),
])
async def test_returned_chain_failure_is_not_completion_or_noyield(runner, monkeypatch, valid_tasks, error, outcome):
    from src.gen.env_gen import EnvGenConfig

    original = runner.fake_scengen.gen

    async def failed_chain(self):
        await original(self)
        self.last_batch_summary = {
            "chains": [{"id": "failed-chain", "outcome": outcome, "error": error}],
            "lifecycles_completed": 0, "valid_tasks": valid_tasks, "qualified_graders": valid_tasks,
        }
        save_status(self.folder, stage="done", outcome="failed", reason_code="pipeline_error", error=error)

    monkeypatch.setattr(runner.fake_scengen, "gen", failed_chain)
    folder, failure = await run_gen._generate(0, EnvGenConfig(evolve=False), runner.args)
    assert isinstance(failure, RuntimeError) and not isinstance(failure, run_gen.NoYield)
    record = read(folder / "run.json")
    assert record["generation_outcome"] == record["outcome"] == "failed"
    assert record["valid_tasks"] == record["qualified_graders"] == valid_tasks
    assert "failed chain" in record["error_message"]
    assert read(folder / "status.json")["reason_code"] == "pipeline_error"
    assert (folder / "phase_0").is_dir() and (folder / "lifecycle.json").is_file()


@pytest.mark.asyncio
async def test_failed_chain_with_valid_prefix_is_critiqued_and_later_batches_continue(runner, monkeypatch):
    runner.args.num_batches = 3
    runner.args.evolve = True
    original = runner.fake_scengen.gen
    seen = []

    async def failed_first(self):
        await original(self)
        if self is runner.created[0]:
            self.last_batch_summary = {
                "chains": [{"id": "partial-chain", "outcome": "failed", "error": "RuntimeError: late failure"}],
                "valid_tasks": 1, "qualified_graders": 0, "lifecycles_completed": 0,
            }

    class FakeEvo:
        def __init__(self, _config):
            pass

        async def evolve(self, folder):
            seen.append(read(folder / "run.json"))
            return Result("unchanged", [], "No implementation defect")

    monkeypatch.setattr(runner.fake_scengen, "gen", failed_first)
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=FakeEvo))
    with pytest.raises(RuntimeError, match="1/3"):
        await run_gen.run_scengen(runner.args)
    assert len(runner.created) == len(seen) == 3
    failed = next(record for record in seen if record["generation_outcome"] == "failed")
    assert failed["valid_tasks"] == 1 and failed["qualified_graders"] == 0
    assert read(runner.created[0].folder / "run.json")["evolution"]["outcome"] == "unchanged"


@pytest.mark.asyncio
@pytest.mark.parametrize("valid_tasks", [0, 1])
async def test_ordinary_blocked_chain_remains_yield_or_partial_not_infrastructure(runner, monkeypatch, valid_tasks):
    runner.args.num_batches = 2
    original = runner.fake_scengen.gen

    async def blocked_first(self):
        await original(self)
        if self is runner.created[0]:
            self.last_batch_summary = {
                "chains": [{"id": "blocked-chain", "outcome": "blocked", "error": None}],
                "valid_tasks": valid_tasks, "qualified_graders": 0, "lifecycles_completed": 0,
            }
            save_status(self.folder, stage="done", outcome="partial" if valid_tasks else "blocked",
                        reason_code="construction_budget_exhausted")

    monkeypatch.setattr(runner.fake_scengen, "gen", blocked_first)
    await run_gen.run_scengen(runner.args)
    first = runner.created[0].folder
    record = read(first / "run.json")
    assert record["generation_outcome"] == "blocked"
    assert record["valid_tasks"] == valid_tasks and "error_type" not in record
    assert record["outcome"] == ("partial" if valid_tasks else "blocked")
    assert read(first / "status.json")["reason_code"] == "construction_budget_exhausted"


@pytest.mark.parametrize("argv", [
    ["--num-batches", "0"], ["--max-phases", "0"],
    ["--ecosystem-probability", "-0.1"], ["--ecosystem-probability", "1.1"],
    ["--ecosystem-probability", "nan"],
    ["--ecosystem", "Existing", "--ecosystem-probability", "0.2"],
])
def test_run_cli_rejects_invalid_options(argv):
    with pytest.raises(SystemExit):
        run_gen.parser().parse_args(argv)


@pytest.mark.asyncio
async def test_fixed_ecosystem_overrides_default_creation_probability(runner, monkeypatch):
    runner.args.ecosystem_probability = 0.15
    runner.args.ecosystem_name = "Existing"
    monkeypatch.setattr(run_gen, "EcoGen", lambda _: pytest.fail("A fixed ecosystem must be reused"))
    await run_gen.run_scengen(runner.args)
    assert runner.created[0].config.ecosystem_name == "Existing"


@pytest.mark.asyncio
@pytest.mark.parametrize("add_member", [False, True])
async def test_reused_ecosystem_design_can_decline_or_extend_before_loading_tasks(runner, monkeypatch, add_member):
    runner.args.enable_envs_extension = True
    runner.args.ecosystem_config_path = runner.root / "ecosystems.json"
    original = {"name": "Existing", "description": "An existing workplace.", "keywords": ["work"],
                "environments": {"Example": "Owns operations."}}
    runner.args.ecosystem_config_path.write_text(json.dumps({"Existing": original}))
    configs = []
    select_method = run_gen.EcoGen.select
    sampling_rng = []

    def select_reused(*args, **kwargs):
        sampling_rng.append(kwargs["rng"].getstate())
        return select_method(*args, **kwargs)

    class FakeEcoGen:
        select = staticmethod(select_reused)

        def __init__(self, config):
            configs.append(config)

        def _admit(self):
            return ["Example"], {}

        def _library_hashes(self, names):
            assert names == ["Example"]
            return {}

        async def gen(self, *, name):
            assert name == "Existing" and not runner.created
            updated = read(runner.args.ecosystem_config_path)[name]
            if add_member:
                updated["environments"]["NewDesk"] = "Owns downstream work."
                (runner.root / "registry.json").write_text(json.dumps({"Example": {}, "NewDesk": {}}))
                runner.args.ecosystem_config_path.write_text(json.dumps({name: updated}))
            return updated

    monkeypatch.setattr(run_gen, "EcoGen", FakeEcoGen)
    await run_gen.run_scengen(runner.args)
    assert configs[0].enable_envs_extension is True
    assert configs[0].environment_config_path == runner.args.environment_config_path
    assert configs[0].ecosystem_config_path == runner.args.ecosystem_config_path
    generated = runner.created[0]
    assert generated.config.ecosystem_name == "Existing"
    import random
    assert sampling_rng[0] != random.Random(generated.config.seed).getstate()
    assert ("NewDesk" in read(runner.root / "registry.json")) is add_member
    record = read(generated.folder / "run.json")
    assert record["reused_ecosystem"] == "Existing" and "created_ecosystem" not in record
    assert record["ecosystem_extension"] == {
        "outcome": "extended" if add_member else "unchanged",
        "added_environments": ["NewDesk"] if add_member else [],
    }


@pytest.mark.asyncio
async def test_extension_failure_does_not_generate_tasks_from_an_unvalidated_scope(runner, monkeypatch):
    runner.args.enable_envs_extension = True
    runner.args.ecosystem_config_path = runner.root / "ecosystems.json"
    runner.args.ecosystem_config_path.write_text('{}')
    selected = {"name": "Existing", "environments": {"Example": "Owns operations."}}
    build = AsyncMock(side_effect=RuntimeError("extension handoff failed"))

    class FakeEcoGen:
        select = staticmethod(lambda *args, **kwargs: (selected, "Example"))

        def __init__(self, config):
            pass

        def _admit(self):
            return ["Example"], {}

        def _library_hashes(self, names):
            return {}

        gen = build

    monkeypatch.setattr(run_gen, "EcoGen", FakeEcoGen)
    with pytest.raises(RuntimeError, match="1/1"):
        await run_gen.run_scengen(runner.args)
    assert not runner.created and build.await_count == 1
    record = read(next((runner.root / "task").iterdir()) / "run.json")
    assert record["error_message"] == "extension handoff failed"


@pytest.mark.asyncio
async def test_new_ecosystem_probability_rejects_a_yaml_name(runner, monkeypatch):
    runner.args.ecosystem_probability = 0.2
    config = runner.root / "named_scenario.yaml"
    config.write_text("ecosystem_name: Existing\n")
    load_config = run_gen.Gen.load_config

    def named_config(config_type, path, **kwargs):
        return load_config(config_type, config if config_type is run_gen.ScenGenConfig else path, **kwargs)

    monkeypatch.setattr(run_gen.Gen, "load_config", staticmethod(named_config))
    monkeypatch.setattr(run_gen, "EcoGen", lambda _: pytest.fail("Named selection must fail before creation"))
    with pytest.raises(ValueError, match="(?i)ecosystem"):
        await run_gen.run_scengen(runner.args)
    assert not runner.created and not (runner.root / "task").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("outcomes, expected", [
    ([RuntimeError("member failed"), {"name": "Second", "environments": {"Member": "work"}}], "partial"),
    ([RuntimeError("first failed"), RuntimeError("second failed")], "failed"),
])
async def test_ecogen_count_retains_failures_in_exit_and_provenance(tmp_path, monkeypatch, outcomes, expected):
    records = []
    monkeypatch.setattr(run_ecogen, "load_settings", lambda _: GenConfig(log_folder=tmp_path))
    generate = AsyncMock(side_effect=outcomes)
    monkeypatch.setattr(run_ecogen, "EcoGen", lambda _: SimpleNamespace(gen=generate))
    monkeypatch.setattr(provenance, "save_run_record", lambda _stage, **fields: records.append(dict(fields)))
    args = run_ecogen.parser().parse_args(["--count", "2"])

    with pytest.raises(RuntimeError, match="ecosystem"):
        await run_ecogen.main(args)

    assert generate.await_count == 2
    assert records[-1]["outcome"] == expected
    assert len(records[-1]["failures"]) == (1 if expected == "partial" else 2)


@pytest.mark.parametrize("count", ["0", "-1"])
def test_ecogen_count_must_be_positive(count):
    with pytest.raises(SystemExit):
        run_ecogen.parser().parse_args(["--count", count])


@pytest.mark.asyncio
async def test_interrupted_ecosystem_batch_retains_completed_results(tmp_path, monkeypatch):

    records = []
    monkeypatch.setattr(run_ecogen, "load_settings", lambda _: GenConfig(log_folder=tmp_path))
    generate = AsyncMock(side_effect=[{"name": "Campus", "environments": {"Enrollment": "Owns enrollment."}}, asyncio.CancelledError()])
    monkeypatch.setattr(run_ecogen, "EcoGen", lambda _: SimpleNamespace(gen=generate))
    monkeypatch.setattr(provenance, "save_run_record", lambda _stage, **fields: records.append(dict(fields)))

    with pytest.raises(asyncio.CancelledError):
        await run_ecogen.main(run_ecogen.parser().parse_args(["--count", "2"]))

    assert records[-1]["outcome"] == "interrupted"
    assert records[-1]["ecosystems"] == [{"ecosystem": "Campus", "environments": ["Enrollment"]}]


@pytest.mark.asyncio
@pytest.mark.parametrize("selector_cap,creator_cap,expected_cap", [(2, 16, 2), (16, 2, 2)])
async def test_new_ecosystem_is_created_serially_in_the_selected_library(
        runner, monkeypatch, selector_cap, creator_cap, expected_cap):
    runner.args.ecosystem_probability = 1
    runner.args.num_batches = 2
    runner.args.concurrency = 2
    runner.args.ecosystem_config_path = runner.root / 'ecosystems.json'
    created, active = [], []
    load_config = run_gen.Gen.load_config

    def capped_config(config_type, *args, **kwargs):
        config = load_config(config_type, *args, **kwargs)
        if config_type is run_gen.ScenGenConfig:
            return replace(config, max_ecosystem_envs=selector_cap)
        if config_type is run_gen.EcoGenConfig:
            return replace(config, max_ecosystem_envs=creator_cap)
        return config

    monkeypatch.setattr(run_gen.Gen, "load_config", staticmethod(capped_config))

    class FakeEcoGen:
        def __init__(self, config):
            self.config = config

        async def gen(self):
            assert not active, "ecosystem creation must be serialized"
            active.append(self)
            await asyncio.sleep(0)
            created.append(self.config)
            active.clear()
            return {"name": f"NewEco{len(created)}"}

    monkeypatch.setattr(run_gen, "EcoGen", FakeEcoGen)
    await run_gen.run_scengen(runner.args)
    assert len(created) == 2
    assert {item.config.ecosystem_name for item in runner.created} == {"NewEco1", "NewEco2"}
    assert all(eco.max_ecosystem_envs == expected_cap for eco in created)
    assert {read(path / "run.json")["created_ecosystem"] for path in (runner.root / "task").iterdir()} == {"NewEco1", "NewEco2"}


@pytest.mark.asyncio
async def test_new_ecosystem_failure_fails_the_batch_before_scenario_generation(runner, monkeypatch):
    runner.args.ecosystem_probability = 1
    build = AsyncMock(side_effect=RuntimeError("ecosystem build failed"))
    monkeypatch.setattr(run_gen, "EcoGen", lambda _: SimpleNamespace(gen=build))
    with pytest.raises(RuntimeError, match="1/1"):
        await run_gen.run_scengen(runner.args)
    assert not runner.created and build.await_count == 1
    record = read(next((runner.root / "task").iterdir()) / "run.json")
    assert record["generation_outcome"] == "failed"
    assert record["error_message"] == "ecosystem build failed"


@pytest.mark.asyncio
async def test_batch_timeout_covers_ecosystem_creation_and_lock_wait(runner, monkeypatch):
    batches = 2
    runner.args.ecosystem_probability = 1
    runner.args.num_batches = batches
    runner.args.concurrency = batches
    runner.args.batch_timeout = 0.01

    async def slow_build():
        await asyncio.sleep(0.06)
        return {"name": "SlowEco"}

    build = AsyncMock(side_effect=slow_build)
    monkeypatch.setattr(run_gen, "EcoGen", lambda _: SimpleNamespace(gen=build))
    with pytest.raises(RuntimeError, match=f"{batches}/{batches}"):
        await run_gen.run_scengen(runner.args)
    assert not runner.created and build.await_count >= 1
    records = [read(path / "run.json") for path in (runner.root / "task").iterdir()]
    assert len(records) == batches
    assert all(record["generation_outcome"] == "timeout" for record in records)


@pytest.mark.asyncio
async def test_creation_and_scenario_share_one_batch_timeout(runner, monkeypatch):
    runner.args.ecosystem_probability = 1
    runner.args.batch_timeout = 0.08
    original = runner.fake_scengen.gen

    async def slow_build():
        await asyncio.sleep(0.06)
        return {"name": "SlowEco"}

    async def slow_scenario(self):
        completed = self.last_batch_summary
        self.last_batch_summary = {"valid_tasks": 0}
        await asyncio.sleep(0.06)
        self.last_batch_summary = completed
        await original(self)

    monkeypatch.setattr(run_gen, "EcoGen", lambda _: SimpleNamespace(gen=AsyncMock(side_effect=slow_build)))
    monkeypatch.setattr(runner.fake_scengen, "gen", slow_scenario)
    with pytest.raises(RuntimeError, match="1/1"):
        await run_gen.run_scengen(runner.args)
    record = read(next((runner.root / "task").iterdir()) / "run.json")
    assert record["generation_outcome"] == "timeout"


@pytest.mark.asyncio
@pytest.mark.parametrize("probability,explicit_overrides", [(0, False), (1, True)])
async def test_selected_library_is_shared_by_generation_creation_and_evolution(
        runner, monkeypatch, probability, explicit_overrides):
    settings = runner.root / "selected_env.yaml"
    library = runner.root / "selected_library"
    environment = runner.root / "selected_environments.json"
    ecosystem = runner.root / "selected_ecosystems.json"
    settings.write_text("\n".join([
        f"environment_config_path: {environment}", f"ecosystem_config_path: {ecosystem}",
        *(f"{name}_folder: {library / name}" for name in
          ("tool", "sketch", "research", "judge", "temp", "rejected")),
    ]))
    eco_settings = runner.root / "selected_eco.yaml"
    eco_settings.write_text("ecosystem_guidance: Selected ecosystem configuration.\n")
    runner.args.env_config = settings
    runner.args.eco_config = eco_settings
    runner.args.ecosystem_probability = probability
    runner.args.evolve = True
    if explicit_overrides:
        environment, ecosystem = runner.root / "explicit_environments.json", runner.root / "explicit_ecosystems.json"
        runner.args.environment_config_path = environment
        runner.args.ecosystem_config_path = ecosystem
    else:
        runner.args.environment_config_path = None
    configs, evolved = [], []

    def matching_ecogen(config):
        configs.append(config)
        return SimpleNamespace(gen=AsyncMock(return_value={"name": "Created"}),
            bind=AsyncMock(return_value={"bindings": {"NewSystem": ["Bound"]}}))

    class Evolution:
        def __init__(self, config):
            evolved.append(config)

        async def evolve(self, folder):
            return Result("published", ["NewSystem"], action="request")

    monkeypatch.setattr(run_gen, "EcoGen", matching_ecogen)
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=Evolution))
    await run_gen.run_scengen(runner.args)
    assert len(configs) == 1 + int(probability)
    for config in configs:  # Both creation and post-evolution binding keep the selected library.
        assert config.ecosystem_guidance == "Selected ecosystem configuration."
        assert config.env_gen_config_path == settings
        assert config.environment_config_path == environment and config.ecosystem_config_path == ecosystem
        assert config.sketch_folder == library / "sketch"
    assert len(evolved) == 1 and evolved[0].environment_config_path == environment
    assert evolved[0].ecosystem_config_path == ecosystem and evolved[0].tool_folder == library / "tool"
    generated = runner.created[0]
    assert generated.config.environment_config_path == generated.query_config.environment_config_path == environment
    assert generated.config.ecosystem_config_path == ecosystem and generated.config.sketch_folder == library / "sketch"
    assert generated.config.ecosystem_name == ("Created" if probability == 1 else None)
    assert runner.recovered[0] == ((environment,), {"tool_folder": library / "tool"})
    assert read(generated.folder / "run.json")["evolution"]["validation"]["ecosystem_bound"]




@pytest.mark.asyncio
@pytest.mark.parametrize("operation,before,outcome,expected_calls", [
    ("create", None, "passed", ["build", "grade", "select"]),
    ("extend", "passed", "passed", ["build", "grade", "select"]),
    ("reuse", "passed", "passed", ["select"]),
    ("reuse", "stale", "passed", ["grade", "select"]),
    ("reuse", None, "failed", ["grade"]),
    ("reuse", "failed", "failed", []),
])
async def test_scenario_batches_use_the_current_workflow_grade(runner, monkeypatch, operation, before, outcome, expected_calls):
    import hashlib
    import random
    from src.gen.eco_gen import EcoGen
    from src.gen.eco_gen.registry import handoff_fingerprint, load_ecosystems, save_ecosystems

    path = runner.root / "ecosystems.json"
    runner.args.ecosystem_config_path = path
    runner.args.ecosystem_probability = int(operation == "create")
    runner.args.ecosystem_name = None if operation == "create" else "Office"
    runner.args.enable_envs_extension = operation == "extend"
    spec = {"name": "Office", "description": "A shared office.", "keywords": ["office"],
            "environments": {"Example": "Issues decisions."}, "workflow": "Example issues a public decision."}
    digest = hashlib.sha256(runner.source.read_bytes()).hexdigest()
    hashes = {"Example": digest, "Desk": digest}
    calls = []

    def reviewed(spec, passed):
        return {**spec, "workflow_grade": {"passed": passed, "artifact": "grade.json",
                "contract_hash": handoff_fingerprint(spec), "source_hashes": {n: hashes[n] for n in spec["environments"]}}}

    if before:
        spec = reviewed(spec, before != "failed")
        if before == "stale":
            spec["workflow_grade"]["source_hashes"]["Example"] = "0" * 64
    save_ecosystems(path, {} if operation == "create" else {"Office": spec})

    class Generator:
        def __init__(self, config):
            self.config = config

        def _library_hashes(self, names):
            return {n: hashes[n] for n in names}

        async def gen(self, *, name=None):
            calls.append("build")
            built = {**spec}
            if operation == "extend":
                assert name == "Office"
                built.pop("workflow_grade")
                built.update(workflow=built["workflow"] + "\nDesk records the decision.",
                             environments={**spec["environments"], "Desk": "Records decisions."})
            save_ecosystems(path, {"Office": built})
            return built

        async def grade(self, *, name):
            calls.append("grade")
            current = load_ecosystems(path)[name]
            save_ecosystems(path, {name: reviewed(current, outcome == "passed")})
            return {"status": outcome, "artifact": "grade.json"}

    monkeypatch.setattr(run_gen, "EcoGen", Generator)
    original = runner.fake_scengen.gen

    async def generate(self):
        calls.append("select")
        EcoGen.select(load_ecosystems(path), list(hashes), max_envs=4,
                      name=self.config.ecosystem_name, rng=random.Random(0), source_hashes=hashes)
        await original(self)

    monkeypatch.setattr(runner.fake_scengen, "gen", generate)
    if outcome == "failed":
        with pytest.raises(RuntimeError, match="1/1"):
            await run_gen.run_scengen(runner.args)
        assert not runner.created
    else:
        await run_gen.run_scengen(runner.args)
    assert calls == expected_calls


@pytest.mark.asyncio
@pytest.mark.parametrize("concurrency", [1, 3])
@pytest.mark.parametrize("enabled", [False, True])
async def test_goal_schedule_frozen_before_fanout_without_extra_dispatch(runner, monkeypatch, concurrency, enabled):
    from src.gen.scen_gen.goals import DEFAULT_GOAL_WEIGHTS, allocate_goals
    runner.args.num_batches = 7
    runner.args.concurrency = concurrency
    runner.args.goal_diversity_enabled = enabled
    runner.args.seed = 72
    original = runner.fake_scengen.gen
    completed = []
    second_done = asyncio.Event()

    async def generate(gen):
        schedule = gen.config.goal_schedule
        assert len(runner.args._goal_schedules) == 7
        if concurrency > 1 and schedule["index"] == 0:
            await second_done.wait()
        await original(gen)
        completed.append(schedule["index"])
        if schedule["index"] == 1:
            second_done.set()

    monkeypatch.setattr(runner.fake_scengen, "gen", generate)
    await run_gen.run_scengen(runner.args)
    configs = sorted((gen.config for gen in runner.created), key=lambda config: config.goal_schedule["index"])
    assert len(configs) == len(completed) == 7
    assert [config.goal_schedule["goal_kind"] for config in configs] == allocate_goals(
        7, DEFAULT_GOAL_WEIGHTS, 72, enabled=enabled)
    assert all(config.goal_schedule["count"] == 7 and config.goal_schedule["seed"] == 72 for config in configs)
    if concurrency > 1:
        assert completed.index(1) < completed.index(0)
    for gen in runner.created:
        assert read(gen.folder / "run.json")["configs"]["ScenGenConfig"]["goal_schedule"] == gen.config.goal_schedule
        baseline = Gen.load_config(run_gen.QueryGenConfig, run_gen.CONFIG_PATH)
        assert (gen.query_config.max_plan_calls, gen.query_config.max_repairs, gen.query_config.max_designs) == (
            baseline.max_plan_calls, baseline.max_repairs, baseline.max_designs)

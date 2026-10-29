"""Production entry-point lifecycle boundaries, with all model calls replaced offline."""
import asyncio
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from scripts.gen import run_gen
from src.data.task_bundle import save_status
from src.utils.run_metadata import merge_run_metadata
from src.gen.query_gen import QueryGenConfig


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("identifier,model,expected", [
    ("gen455", "DeepSeek-V4.1-Flash-1013", "20261020_DeepSeek-V4.1-Flash-1013_gen455"),
    ("20261020_235500_a1b2c3d4", "DeepSeek-V4.1-Flash-1013",
     "20261020_DeepSeek-V4.1-Flash-1013_235500_a1b2c3d4"),
    ("gen455", "openai/DeepSeek V4.1 Flash 1013", "20261020_DeepSeek-V4.1-Flash-1013_gen455"),
])
def test_run_prefix_includes_resolved_model(monkeypatch, identifier, model, expected):
    monkeypatch.setattr(run_gen, "run_id", lambda: identifier)
    monkeypatch.setattr(run_gen, "run_record", lambda: {
        "started_at": datetime(2026, 10, 20, 12).astimezone().isoformat(),
    })
    monkeypatch.setenv("DEEPSEEK_MODEL", model)
    monkeypatch.setattr(run_gen.Gen, "load_config", lambda *_args: QueryGenConfig(model="deepseek"))
    assert run_gen._run_prefix() == expected


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_gen, "run_id", lambda: "offline_process")
    monkeypatch.setattr(run_gen, "_run_prefix", lambda: "20261015_offline_process")
    monkeypatch.setenv("ENVIRONMENT_CONFIG_PATH", str(tmp_path / "registry.json"))
    monkeypatch.setenv("ENV_EVO_ENABLED", "false")
    for name in ("GEN_NUM_BATCHES", "GEN_BATCHES_PER_ROUND"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("QUERYGEN_SAVE_FOLDER", str(tmp_path / "task"))
    for name in ("SCENGEN_SEED", "SCENGEN_MAX_PHASES", "ECOSYSTEM_NAME", "ECOSYSTEM_CONFIG_PATH"):
        monkeypatch.delenv(name, raising=False)
    library = tmp_path / "envs" / "tools"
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
                           fake_scengen=FakeScenGen)


@pytest.mark.asyncio
async def test_ten_batches_are_flat_fresh_and_local_even_when_evolution_disabled(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 10)
    monkeypatch.setenv("ENV_EVO_ENABLED", "false")
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda *_args, **_kwargs: pytest.fail("Disabled evolution constructed a generator")))
    await run_gen.run_scengen()
    folders = sorted((runner.root / "task").iterdir())
    assert len(folders) == len(runner.created) == 10
    # Recovery runs once, before the pool loads the library.
    assert len(runner.recovered) == 1
    assert len({id(gen) for gen in runner.created}) == 10
    assert [gen.config.seed for gen in runner.created] == list(range(30, 40))
    for folder, gen in zip(folders, runner.created):
        assert folder.name.startswith("20261015_offline_process_")
        assert gen.config.log_folder == folder / "logs" / "ScenGen"
        assert gen.query_config.log_folder == folder / "logs" / "QueryGen"
        assert gen.grade_config.log_folder == folder / "logs" / "GradeGen"
        assert read(folder / "run.json")["evolution"]["outcome"] == "disabled"
        assert read(folder / "run.json")["valid_tasks"] == 2
        assert (folder / "phase_0").is_dir() and (folder / "phase_1").is_dir()
    assert {path.name for path in runner.root.iterdir()} == {"envs", "task", "registry.json"}
    assert not list((runner.root / "task").rglob("batches"))


@dataclass
class Result:
    outcome: str
    changed_environments: list
    reason: str = ""
    action: str | None = None


@pytest.mark.asyncio
async def test_enabled_evolution_publishes_per_lifecycle_without_changing_old_snapshots(runner, monkeypatch):
    monkeypatch.setenv("GEN_NUM_BATCHES", "4")
    monkeypatch.setenv("GEN_BATCHES_PER_ROUND", "2")
    monkeypatch.setenv("ENV_EVO_ENABLED", "true")
    evidence = []

    class FakeEvo:
        def __init__(self, config):
            assert config.evolve

        async def evolve(self, folder):
            evidence.append(read(folder / "run.json"))
            runner.source.write_text(f"revision = {len(evidence)}\n")
            return Result("published", ["Example"])

    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=FakeEvo))
    await run_gen.run_scengen()
    # Each lifecycle publishes as it finishes; every later batch loads the latest library
    assert [gen.source for gen in runner.created] == [f"revision = {index}\n" for index in range(4)]
    assert runner.source.read_text() == "revision = 4\n"
    assert [read(gen.folder / "run.json")["evolution"]["outcome"] for gen in runner.created] == ["published"] * 4
    assert all(item["valid_tasks"] == 2 and item["generation_outcome"] == "completed" for item in evidence)
    assert [(gen.folder / "envs" / "Example.py").read_text() for gen in runner.created] == [gen.source for gen in runner.created]


@pytest.mark.asyncio
@pytest.mark.parametrize("matches", [["NewWorld"], ["ExistingWorld"]])
async def test_requested_admission_delegates_binding_to_ecogen(runner, monkeypatch, matches):
    from src.gen.env_gen import EnvGenConfig
    from src.gen.env_gen.evolve import EvolutionResult

    folder = run_gen._new_batch_folder(0)
    result = EvolutionResult("published", "Missing capability", "request", ["NewDesk"])
    evolve = AsyncMock(return_value=result)
    match = AsyncMock(return_value={"bindings": {"NewDesk": matches}})
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda _config: SimpleNamespace(evolve=evolve)))
    monkeypatch.setattr(run_gen, "EcoGen", lambda _config: SimpleNamespace(bind=match))
    config = EnvGenConfig(evolve=True, environment_config_path=runner.root / "registry.json")
    assert await run_gen._evolve(0, folder, config) is None
    match.assert_awaited_once_with(["NewDesk"])
    saved = read(folder / "run.json")["evolution"]
    assert saved["outcome"] == "published" and saved["validation"]["ecosystems"] == matches
    assert saved["validation"]["ecosystem_bound"] is True


@pytest.mark.asyncio
async def test_requested_admission_keeps_publication_if_matching_fails(runner, monkeypatch):
    from src.gen.env_gen import EnvGenConfig
    from src.gen.env_gen.evolve import EvolutionResult

    folder = run_gen._new_batch_folder(0)
    result = EvolutionResult("published", "Missing capability", "request", ["NewDesk"],
                             {"admitted": True}, {"NewDesk": {"after": "published-hash"}})
    evolve = AsyncMock(return_value=result)
    match = AsyncMock(side_effect=OSError("Registry unavailable"))
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda _config: SimpleNamespace(evolve=evolve)))
    monkeypatch.setattr(run_gen, "EcoGen", lambda _config: SimpleNamespace(bind=match))
    config = EnvGenConfig(evolve=True, environment_config_path=runner.root / "registry.json")
    assert isinstance(await run_gen._evolve(0, folder, config), OSError)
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

    folder = run_gen._new_batch_folder(0)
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
    error = await run_gen._evolve(0, folder, config)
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

    folder = run_gen._new_batch_folder(0)
    published = {"outcome": "published", "action": "repair", "environment": "ExistingDesk",
                 "changed_environments": ["ExistingDesk"], "edit_id": "committed-edit"}

    async def evolve(path):
        merge_run_metadata(path, evolution={"outcome": "published", "actions": [published],
                                            "changed_environments": ["ExistingDesk"]})
        raise OSError("Later action could not finish")

    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda _config: SimpleNamespace(evolve=evolve)))
    config = EnvGenConfig(evolve=True, environment_config_path=runner.root / "registry.json")
    assert isinstance(await run_gen._evolve(0, folder, config), OSError)
    saved = read(folder / "run.json")["evolution"]
    assert saved["outcome"] == "failed"
    assert saved["actions"] == [published]
    assert saved["changed_environments"] == ["ExistingDesk"]


@pytest.mark.asyncio
async def test_failed_generation_stays_local_is_eligible_for_critique_and_next_batch_continues(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 3)
    monkeypatch.setenv("ENV_EVO_ENABLED", "true")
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
        await run_gen.run_scengen()
    assert len(runner.created) == len(seen) == 3
    first = runner.created[0].folder
    assert read(first / "status.json")["stage"] == "seed"
    assert read(first / "status.json")["reason_code"] == "seeding_failed"
    assert read(first / "run.json")["generation_outcome"] == "failed"
    assert read(first / "run.json")["evolution"]["outcome"] == "unchanged"
    assert not (runner.root / "log_v5").exists()


@pytest.mark.asyncio
async def test_bad_config_has_one_folder_per_attempt_with_terminal_status(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 3)
    monkeypatch.setenv("SCENGEN_MAX_PHASES", "0")
    with pytest.raises(RuntimeError, match="3/3"):
        await run_gen.run_scengen()
    assert not runner.created
    folders = list((runner.root / "task").iterdir())
    assert len(folders) == 3
    assert all(read(folder / "status.json")["outcome"] == "failed" for folder in folders)
    assert all(read(folder / "run.json")["evolution"]["outcome"] == "disabled" for folder in folders)


@pytest.mark.asyncio
async def test_evolution_exception_is_reported_separately_and_later_batches_continue(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 2)
    monkeypatch.setenv("ENV_EVO_ENABLED", "true")

    class FakeEvo:
        def __init__(self, _config):
            pass

        async def evolve(self, _folder):
            raise RuntimeError("publication failed")

    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=FakeEvo))
    with pytest.raises(RuntimeError, match="2/2"):
        await run_gen.run_scengen()
    for gen in runner.created:
        record = read(gen.folder / "run.json")
        assert record["generation_outcome"] == "completed"
        assert record["evolution"]["outcome"] == "failed"
        assert record["outcome"] == "completed"


@pytest.mark.asyncio
async def test_returned_failed_evolution_is_a_failure_even_without_an_exception(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 1)
    monkeypatch.setenv("ENV_EVO_ENABLED", "true")

    class FakeEvo:
        def __init__(self, _config):
            pass

        async def evolve(self, _folder):
            return Result("failed", [], "Required validation could not finish")

    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=FakeEvo))
    with pytest.raises(RuntimeError, match="1/1"):
        await run_gen.run_scengen()
    record = read(runner.created[0].folder / "run.json")
    assert record["generation_outcome"] == "completed"
    assert record["evolution"]["outcome"] == "failed"
    assert record["outcome"] == "completed"


@pytest.mark.asyncio
async def test_failed_recovery_blocks_generation_and_critique(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 1)
    monkeypatch.setenv("ENV_EVO_ENABLED", "true")

    def recover(*_args, **_kwargs):
        raise OSError("Cannot restore prior environment source")

    monkeypatch.setattr(run_gen, "recover_pending_publication", recover)
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda *_args: pytest.fail("Critique started after failed recovery")))
    with pytest.raises(OSError, match="restore"):
        await run_gen.run_scengen()
    assert not runner.created
    assert not (runner.root / "task").exists()


@pytest.mark.asyncio
async def test_cancellation_lets_running_batches_finish_and_starts_no_other(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 4)
    monkeypatch.setattr(run_gen, "BATCHES_PER_ROUND", 2)
    original = runner.fake_scengen.gen

    async def cancel_first(self):
        if self is runner.created[0]:
            await asyncio.sleep(0.01) # The pool's second batch is still running
            raise asyncio.CancelledError()
        await asyncio.sleep(0.05)
        await original(self)

    monkeypatch.setattr(runner.fake_scengen, "gen", cancel_first)
    with pytest.raises(asyncio.CancelledError):
        await run_gen.run_scengen()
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
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 5)
    monkeypatch.setattr(run_gen, "BATCHES_PER_ROUND", 3)
    original = runner.fake_scengen.gen
    active, peaks = [], []

    async def slow(self):
        active.append(self)
        peaks.append(len(active))
        await asyncio.sleep(0.01)
        await original(self)
        active.remove(self)

    monkeypatch.setattr(runner.fake_scengen, "gen", slow)
    await run_gen.run_scengen()
    # A finished batch's slot is refilled at once instead of waiting for a round
    assert peaks[:3] == [1, 2, 3] and peaks[3] >= 2 and max(peaks) == 3 and len(peaks) == 5
    assert len(list((runner.root / "task").iterdir())) == 5


@pytest.mark.asyncio
async def test_resume_constructs_against_frozen_registry_and_phase_branch_is_flat(runner, monkeypatch):
    previous = runner.root / "task" / "previous"
    (previous / "envs").mkdir(parents=True)
    (previous / "envs" / "Example.py").write_text("revision = frozen\n")
    (previous / "lifecycle.json").write_text('{}')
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
            assert (Path(batch_folder) / "run.json").is_file()
            assert config.log_folder == Path(batch_folder) / "logs" / "QueryGen"
            constructed.append(Path(batch_folder))

        async def gen(self, *, ckpt_path):
            return SimpleNamespace(turns=[], outcome="succeeded", error=None)

    monkeypatch.setattr(run_gen, "QueryGen", FakeQueryGen)
    monkeypatch.setattr(run_gen, "load_query_sample", checkpoint)
    monkeypatch.setattr(run_gen, "CKPT_PATHS", [str(previous), str(phase)])
    await run_gen.run_querygen()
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
    monkeypatch.setattr(run_gen, "CKPT_PATHS", ["checkpoint.json"])
    if fails:
        with pytest.raises(RuntimeError, match="1/1 QueryGen run"):
            await run_gen.run_querygen()
    else:
        await run_gen.run_querygen()
    generation.assert_awaited_once()


def test_querygen_configuration_does_not_create_legacy_training_outputs(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    QueryGenConfig(save_folder=tmp_path / "task")
    assert not (tmp_path / "data_v5").exists()


def test_reused_run_id_gets_a_fresh_batch_folder(runner):
    first, second = run_gen._new_batch_folder(0), run_gen._new_batch_folder(0)
    assert first != second and second.name.startswith("20261015_offline_process_0000_")
    assert read(second / "run.json")["batch_id"] == second.name


@pytest.mark.asyncio
async def test_unwritable_batch_folder_is_a_batch_failure_not_an_interrupt(runner, monkeypatch):
    def fail(index):
        raise OSError("disk full")

    monkeypatch.setattr(run_gen, "_new_batch_folder", fail)
    with pytest.raises(RuntimeError, match="1/1"):
        await run_gen.run_scengen()



@pytest.mark.asyncio
async def test_each_lifecycle_is_evolved_as_soon_as_it_finishes(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 2)
    monkeypatch.setattr(run_gen, "BATCHES_PER_ROUND", 2)
    monkeypatch.setenv("ENV_EVO_ENABLED", "true")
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
    await run_gen.run_scengen()
    first, second = (gen.folder.name for gen in runner.created)
    assert order == [("generated", second), ("evolved", second), ("generated", first), ("evolved", first)]


@pytest.mark.asyncio
async def test_a_timed_out_batch_keeps_its_committed_phases_and_the_run_continues(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 2)
    monkeypatch.setenv("GEN_BATCH_TIMEOUT", "0.05")
    original = runner.fake_scengen.gen

    async def slow_first(self):
        await original(self)
        if self is runner.created[0]:
            await asyncio.sleep(5)

    monkeypatch.setattr(runner.fake_scengen, "gen", slow_first)
    await run_gen.run_scengen()
    first, second = (gen.folder for gen in runner.created)
    assert read(first / "run.json")["generation_outcome"] == "timeout"
    assert (read(first / "status.json")["outcome"], read(first / "status.json")["reason_code"]) == (
        "partial", "batch_timeout")
    assert read(second / "run.json")["generation_outcome"] == "completed"


@pytest.mark.asyncio
async def test_a_batch_without_valid_tasks_fails_the_run_only_when_no_batch_yields(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 2)
    original_init = runner.fake_scengen.__init__

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        if len(runner.created) == 1:
            self.last_batch_summary = {**self.last_batch_summary, "valid_tasks": 0, "qualified_graders": 0}

    monkeypatch.setattr(runner.fake_scengen, "__init__", init)
    await run_gen.run_scengen()
    assert read(runner.created[0].folder / "status.json")["reason_code"] == "no_valid_tasks"


@pytest.mark.asyncio
async def test_an_unreachable_provider_starts_no_batch(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 2)
    monkeypatch.setattr(run_gen, "_provider_ready", AsyncMock(return_value=False))
    with pytest.raises(RuntimeError, match="Provider unreachable"):
        await run_gen.run_scengen()
    assert not runner.created


@pytest.mark.asyncio
async def test_a_run_where_no_batch_yields_fails(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 2)
    original_init = runner.fake_scengen.__init__

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self.last_batch_summary = {**self.last_batch_summary, "valid_tasks": 0, "qualified_graders": 0}

    monkeypatch.setattr(runner.fake_scengen, "__init__", init)
    with pytest.raises(RuntimeError, match="2/2 batch"):
        await run_gen.run_scengen()


@pytest.mark.asyncio
async def test_a_timeout_error_inside_a_batch_is_a_failure_not_the_batch_limit(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 1)

    async def raise_timeout(self):
        raise TimeoutError("a request timed out")

    monkeypatch.setattr(runner.fake_scengen, "gen", raise_timeout)
    with pytest.raises(RuntimeError, match="failed generation"):
        await run_gen.run_scengen()
    assert read(runner.created[0].folder / "run.json")["generation_outcome"] == "failed"


@pytest.mark.asyncio
async def test_lifecycles_on_one_env_evolve_one_at_a_time_and_others_meanwhile(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 3)
    monkeypatch.setattr(run_gen, "BATCHES_PER_ROUND", 3)
    monkeypatch.setenv("ENV_EVO_ENABLED", "true")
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
    await run_gen.run_scengen()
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
    folder, failure = await run_gen._generate(0, EnvGenConfig(evolve=False))
    assert isinstance(failure, RuntimeError) and not isinstance(failure, run_gen.NoYield)
    record = read(folder / "run.json")
    assert record["generation_outcome"] == record["outcome"] == "failed"
    assert record["valid_tasks"] == record["qualified_graders"] == valid_tasks
    assert "failed chain" in record["error_message"]
    assert read(folder / "status.json")["reason_code"] == "pipeline_error"
    assert (folder / "phase_0").is_dir() and (folder / "lifecycle.json").is_file()


@pytest.mark.asyncio
async def test_failed_chain_with_valid_prefix_is_critiqued_and_later_batches_continue(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 3)
    monkeypatch.setenv("ENV_EVO_ENABLED", "true")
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
        await run_gen.run_scengen()
    assert len(runner.created) == len(seen) == 3
    failed = next(record for record in seen if record["generation_outcome"] == "failed")
    assert failed["valid_tasks"] == 1 and failed["qualified_graders"] == 0
    assert read(runner.created[0].folder / "run.json")["evolution"]["outcome"] == "unchanged"


@pytest.mark.asyncio
@pytest.mark.parametrize("valid_tasks", [0, 1])
async def test_ordinary_blocked_chain_remains_yield_or_partial_not_infrastructure(runner, monkeypatch, valid_tasks):
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 2)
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
    await run_gen.run_scengen()
    first = runner.created[0].folder
    record = read(first / "run.json")
    assert record["generation_outcome"] == "blocked"
    assert record["valid_tasks"] == valid_tasks and "error_type" not in record
    assert record["outcome"] == ("partial" if valid_tasks else "failed")
    assert read(first / "status.json")["reason_code"] == "construction_budget_exhausted"

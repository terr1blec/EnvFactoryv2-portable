"""Production entry-point lifecycle boundaries, with all model calls replaced offline."""
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import asyncio
import json
import hashlib

import pytest

import yaml
from scripts.gen import run_ecogen, run_gen
from src.data.task_bundle import save_status
from src.gen import Gen, GenConfig
from src.gen.env_gen import EnvGenConfig
from src.gen.env_gen.evolve import EvolutionResult
from src.gen.eco_gen.registry import ecosystem_fingerprint
from src.utils import provenance
from src.utils.run_metadata import merge_run_metadata

BASE_RUN_YAML = Path(__file__).resolve().parents[1] / "configs/gen/run.yaml"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.asyncio
async def test_arbitrary_ecosystem_failure_does_not_trigger_fallback(runner):
    create = AsyncMock(side_effect=ValueError("invalid configuration"))
    runner_config = Gen.load_runner_config(runner.args.config)
    folder, failure = await run_gen._generate(
        0, runner.args.config, EnvGenConfig(evolve=False), runner_config, extend_ecosystem=create)
    assert isinstance(failure, ValueError) and not runner.created
    assert "ecosystem_fallback" not in read(folder / "run.json")


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(run_gen, "run_id", lambda *_args, **_kwargs: "offline_process")
    monkeypatch.setattr(run_gen, "_run_prefix", lambda *_args, **_kwargs: "20261015_offline_process")
    run_yaml = tmp_path / "run.yaml"
    data = yaml.safe_load(BASE_RUN_YAML.read_text(encoding="utf-8"))
    data["library"]["environment_config_path"] = str(tmp_path / "registry.json")
    data["runner"]["save_folder"] = str(tmp_path / "task")
    data["env_gen"]["evolve"] = False
    run_yaml.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")

    def configure(**updates):
        current = yaml.safe_load(run_yaml.read_text(encoding="utf-8"))
        for section, values in updates.items():
            current.setdefault(section, {}).update(values)
        run_yaml.write_text(yaml.safe_dump(current, sort_keys=False), encoding="utf-8")
        return run_yaml

    options = run_gen.parser().parse_args(["--config", str(run_yaml)])
    library = tmp_path / "envs_new" / "tools"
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
                           fake_scengen=FakeScenGen, args=options, run_yaml=run_yaml, configure=configure)


@pytest.fixture
def extension_generator(runner, monkeypatch):
    ecosystems_path = runner.root / "ecosystems.json"
    runner.configure(
        eco_gen={"enable_envs_extension": True},
        library={"ecosystem_config_path": str(ecosystems_path)},
    )
    selected = {"name": "Existing", "description": "An existing workplace.", "keywords": ["work"],
                "environments": {"Example": "Owns operations."}, "workflow": "Example performs its operations."}
    ecosystems_path.write_text(json.dumps({"Existing": selected}))

    class FakeEcoGen:
        select = staticmethod(lambda *args, **kwargs: (selected, "Example"))
        grade = AsyncMock(return_value={"status": "passed", "artifact": "grade.json"})

        def __init__(self, config):
            self.config = config

        def _admit(self):
            return ["Example"], {}

        def _library_hashes(self, names):
            return {}

        async def gen(self, *, name):
            return selected

    FakeEcoGen.selected = selected
    monkeypatch.setattr(run_gen, "EcoGen", FakeEcoGen)
    return FakeEcoGen


@pytest.mark.asyncio
async def test_batches_are_flat_fresh_and_local_even_when_evolution_disabled(runner, monkeypatch):
    monkeypatch.setattr(run_gen, "EcoGen", lambda _: pytest.fail("Default sampling must reuse ecosystems"))
    runner.configure(runner={"num_batches": 3}, env_gen={"evolve": False})
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda *_args, **_kwargs: pytest.fail("Disabled evolution constructed a generator")))
    await run_gen.run_scengen(runner.args)
    folders = sorted((runner.root / "task").iterdir())
    assert len(folders) == len(runner.created) == 3
    # Recovery runs once, before the pool loads the library.
    assert len(runner.recovered) == 1
    assert len({id(gen) for gen in runner.created}) == 3
    assert [gen.config.seed for gen in runner.created] == list(range(30, 33))
    for folder, gen in zip(folders, runner.created):
        assert folder.name.startswith("20261015_offline_process_")
        assert gen.config.log_folder == folder / "logs" / "ScenGen"
        assert gen.query_config.log_folder == folder / "logs" / "QueryGen"
        assert gen.grade_config.log_folder == folder / "logs" / "GradeGen"
        assert read(folder / "run.json")["evolution"]["outcome"] == "disabled"
        assert read(folder / "run.json")["valid_tasks"] == 2
        assert (folder / "phase_0").is_dir() and (folder / "phase_1").is_dir()
    assert {path.name for path in runner.root.iterdir()} == {"envs_new", "task", "registry.json", "run.yaml"}
    assert not list((runner.root / "task").rglob("batches"))


@dataclass
class Result:
    outcome: str
    changed_environments: list
    reason: str = ""
    action: str | None = None


@pytest.mark.asyncio
async def test_enabled_evolution_publishes_per_lifecycle_without_changing_old_snapshots(runner, monkeypatch):
    runner.configure(runner={"num_batches": 4, "concurrency": 2}, env_gen={"evolve": True})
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

    folder = run_gen._new_batch_folder(0, runner.root / "task", runner.args.config)
    result = EvolutionResult("published", "Missing capability", "request", ["NewDesk"],
                             {"admitted": True}, {"NewDesk": {"after": "published-hash"}})
    evolve = AsyncMock(return_value=result)
    match = AsyncMock(side_effect=OSError("Registry unavailable"))
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda _config: SimpleNamespace(evolve=evolve)))
    monkeypatch.setattr(run_gen, "EcoGen", lambda _config: SimpleNamespace(bind=match))
    config = EnvGenConfig(evolve=True, environment_config_path=runner.root / "registry.json")
    assert isinstance(await run_gen._evolve(0, folder, runner.args.config, config), OSError)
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

    folder = run_gen._new_batch_folder(0, runner.root / "task", runner.args.config)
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
    error = await run_gen._evolve(0, folder, runner.args.config, config)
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

    folder = run_gen._new_batch_folder(0, runner.root / "task", runner.args.config)
    published = {"outcome": "published", "action": "repair", "environment": "ExistingDesk",
                 "changed_environments": ["ExistingDesk"], "edit_id": "committed-edit"}

    async def evolve(path):
        merge_run_metadata(path, evolution={"outcome": "published", "actions": [published],
                                            "changed_environments": ["ExistingDesk"]})
        raise OSError("Later action could not finish")

    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda _config: SimpleNamespace(evolve=evolve)))
    config = EnvGenConfig(evolve=True, environment_config_path=runner.root / "registry.json")
    assert isinstance(await run_gen._evolve(0, folder, runner.args.config, config), OSError)
    saved = read(folder / "run.json")["evolution"]
    assert saved["outcome"] == "failed"
    assert saved["actions"] == [published]
    assert saved["changed_environments"] == ["ExistingDesk"]


@pytest.mark.asyncio
async def test_failed_generation_stays_local_is_eligible_for_critique_and_next_batch_continues(runner, monkeypatch):
    runner.configure(runner={"num_batches": 3}, env_gen={"evolve": True})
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
    runner.configure(runner={"num_batches": 2}, env_gen={"evolve": True})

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
    runner.configure(runner={"num_batches": 1}, env_gen={"evolve": True})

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
    runner.configure(runner={"num_batches": 1}, env_gen={"evolve": True})

    def recover(*_args, **_kwargs):
        raise OSError("Cannot restore prior environment source")

    monkeypatch.setattr(run_gen, "recover_pending_publication", recover)
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda *_args: pytest.fail("Critique started after failed recovery")))
    with pytest.raises(OSError, match="restore"):
        await run_gen.run_scengen(runner.args)
    assert not runner.created
    assert not (runner.root / "task").exists()


@pytest.mark.asyncio
async def test_cancellation_cancels_pending_stage_calls_and_starts_no_other(runner, monkeypatch):
    runner.configure(runner={"num_batches": 4, "concurrency": 2})
    sibling_started = asyncio.Event()
    closed = []
    primary = asyncio.CancelledError("operator stopped")

    async def cancel_first(self):
        if self is runner.created[0]:
            await sibling_started.wait()
            raise primary
        sibling_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            closed.append(self.folder)

    monkeypatch.setattr(runner.fake_scengen, "gen", cancel_first)
    with pytest.raises(asyncio.CancelledError) as caught:
        async with asyncio.timeout(1):
            await run_gen.run_scengen(runner.args)
    assert caught.value is primary
    assert len(runner.created) == len(list((runner.root / "task").iterdir())) == 2
    first, second = (gen.folder for gen in runner.created)
    assert closed == [second]
    for folder in (first, second):
        record, status = read(folder / "run.json"), read(folder / "status.json")
        assert record["outcome"] == record["generation_outcome"] == status["outcome"] == "interrupted"
        assert record["reason_code"] == status["reason_code"] == "batch_interrupted"
        assert record["finished_at"] == status["finished_at"]
        assert "evolution" not in record


@pytest.mark.asyncio
async def test_batch_pool_refills_as_batches_finish(runner, monkeypatch):
    runner.configure(runner={"num_batches": 5, "concurrency": 3})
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
    save_folder = runner.root / "task"
    first = run_gen._new_batch_folder(0, save_folder, runner.args.config)
    second = run_gen._new_batch_folder(0, save_folder, runner.args.config)
    assert first != second and second.name.startswith("20261015_offline_process_0000_")
    assert read(second / "run.json")["batch_id"] == second.name


@pytest.mark.asyncio
async def test_unwritable_batch_folder_is_a_batch_failure_not_an_interrupt(runner, monkeypatch):
    def fail(index, save_folder, config_path, run_identifier=None):
        raise OSError("disk full")

    monkeypatch.setattr(run_gen, "_new_batch_folder", fail)
    with pytest.raises(RuntimeError, match="1/1"):
        await run_gen.run_scengen(runner.args)


@pytest.mark.asyncio
async def test_resume_folder_failure_does_not_abandon_later_checkpoints(runner, monkeypatch):
    allocate = run_gen._new_batch_folder

    def first_unwritable(index, *args):
        if index == 0:
            raise OSError("disk full")
        return allocate(index, *args)

    generation = AsyncMock(return_value=SimpleNamespace(
        outcome="succeeded", error=None,
        turns=[SimpleNamespace(best_task=SimpleNamespace(validity_status="valid"))],
    ))
    monkeypatch.setattr(run_gen, "_new_batch_folder", first_unwritable)
    monkeypatch.setattr(run_gen, "QueryGen", lambda *_args, **_kwargs: SimpleNamespace(gen=generation))
    monkeypatch.setattr(run_gen, "load_query_sample", lambda _path: {
        "environment_config_path": str(runner.root / "registry.json"),
    })
    runner.args.resume = [runner.root / "first.json", runner.root / "second.json"]
    with pytest.raises(RuntimeError, match="1/2 QueryGen run"):
        await run_gen.run_querygen(runner.args)
    generation.assert_awaited_once_with(ckpt_path=runner.args.resume[1])
    records = list((runner.root / "task").glob("*/run.json"))
    assert len(records) == 1
    assert read(records[0])["valid_tasks"] == 1
    assert read(records[0])["outcome"] == "completed"


@pytest.mark.asyncio
async def test_each_lifecycle_is_evolved_as_soon_as_it_finishes(runner, monkeypatch):
    runner.configure(runner={"num_batches": 2, "concurrency": 2}, env_gen={"evolve": True})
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
    runner.configure(runner={"num_batches": 2, "batch_timeout": 0.05})
    original = runner.fake_scengen.gen

    async def slow_first(self):
        await original(self)
        if self is runner.created[0]:
            await asyncio.sleep(5)

    monkeypatch.setattr(runner.fake_scengen, "gen", slow_first)
    await run_gen.run_scengen(runner.args)
    first, second = (gen.folder for gen in runner.created)
    assert read(first / "run.json")["generation_outcome"] == "timeout"
    assert read(first / "run.json")["outcome"] == "partial"
    assert (read(first / "status.json")["outcome"], read(first / "status.json")["reason_code"]) == (
        "partial", "batch_timeout")
    assert read(second / "run.json")["generation_outcome"] == "completed"


@pytest.mark.asyncio
async def test_a_batch_without_valid_tasks_fails_the_run_only_when_no_batch_yields(runner, monkeypatch):
    runner.configure(runner={"num_batches": 2})
    original_init = runner.fake_scengen.__init__

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        if len(runner.created) == 1:
            self.last_batch_summary = {**self.last_batch_summary, "valid_tasks": 0, "qualified_graders": 0}

    monkeypatch.setattr(runner.fake_scengen, "__init__", init)
    await run_gen.run_scengen(runner.args)
    assert read(runner.created[0].folder / "status.json")["reason_code"] == "no_valid_tasks"


@pytest.mark.asyncio
async def test_disabled_evolution_does_not_reload_the_mutable_registry(runner, monkeypatch):
    original = runner.fake_scengen.gen

    async def generate_then_move_registry(self):
        await original(self)
        (runner.root / "registry.json").unlink()

    monkeypatch.setattr(runner.fake_scengen, "gen", generate_then_move_registry)
    await run_gen.run_scengen(runner.args)
    folder = runner.created[0].folder
    assert read(folder / "run.json")["outcome"] == "completed"
    assert read(folder / "run.json")["evolution"]["outcome"] == "disabled"
    assert (folder / "envs" / "Example.py").read_text() == runner.created[0].source


@pytest.mark.asyncio
async def test_evolution_failure_does_not_hide_zero_task_yield(runner, monkeypatch, caplog):
    runner.configure(runner={"num_batches": 2}, env_gen={"evolve": True})
    original = runner.fake_scengen.gen

    async def no_tasks(self):
        await original(self)
        self.last_batch_summary = {"valid_tasks": 0, "qualified_graders": 0}

    monkeypatch.setattr(runner.fake_scengen, "gen", no_tasks)
    evolve = AsyncMock(return_value=Result("failed", [], "Evolution failed"))
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=lambda _: SimpleNamespace(evolve=evolve)))
    with caplog.at_level("INFO"), pytest.raises(RuntimeError, match="2/2"):
        await run_gen.run_scengen(runner.args)
    assert "Run ended | 2 batches | 2 without a valid task | 2 failed" in caplog.text
    assert all(read(gen.folder / "run.json")["valid_tasks"] == 0 for gen in runner.created)


@pytest.mark.asyncio
async def test_an_unreachable_provider_starts_no_batch(runner, monkeypatch):
    runner.configure(runner={"num_batches": 2, "health_url": "http://offline.example/health"})
    monkeypatch.setattr(run_gen, "_provider_ready", AsyncMock(return_value=False))
    with pytest.raises(RuntimeError, match="Provider unreachable"):
        await run_gen.run_scengen(runner.args)
    assert not runner.created


@pytest.mark.asyncio
async def test_a_run_where_no_batch_yields_fails(runner, monkeypatch):
    runner.configure(runner={"num_batches": 2})
    original_init = runner.fake_scengen.__init__

    def init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        self.last_batch_summary = {**self.last_batch_summary, "valid_tasks": 0, "qualified_graders": 0}

    monkeypatch.setattr(runner.fake_scengen, "__init__", init)
    with pytest.raises(RuntimeError, match="2/2 batch"):
        await run_gen.run_scengen(runner.args)


@pytest.mark.asyncio
async def test_a_timeout_error_inside_a_batch_is_a_failure_not_the_batch_limit(runner, monkeypatch):
    runner.configure(runner={"num_batches": 1})

    async def raise_timeout(self):
        raise TimeoutError("a request timed out")

    monkeypatch.setattr(runner.fake_scengen, "gen", raise_timeout)
    with pytest.raises(RuntimeError, match="failed generation"):
        await run_gen.run_scengen(runner.args)
    assert read(runner.created[0].folder / "run.json")["generation_outcome"] == "failed"


@pytest.mark.asyncio
async def test_lifecycles_on_one_env_evolve_one_at_a_time_and_others_meanwhile(runner, monkeypatch):
    runner.configure(runner={"num_batches": 3, "concurrency": 3}, env_gen={"evolve": True})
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
    folder, failure = await run_gen._generate(
        0, runner.args.config, EnvGenConfig(evolve=False), Gen.load_runner_config(runner.args.config),
    )
    assert isinstance(failure, RuntimeError) and not isinstance(failure, run_gen.NoYield)
    record = read(folder / "run.json")
    assert record["generation_outcome"] == record["outcome"] == "failed"
    assert record["valid_tasks"] == record["qualified_graders"] == valid_tasks
    assert "failed chain" in record["error_message"]
    assert read(folder / "status.json")["reason_code"] == "pipeline_error"
    assert (folder / "phase_0").is_dir() and (folder / "lifecycle.json").is_file()


@pytest.mark.asyncio
async def test_failed_chain_with_valid_prefix_is_critiqued_and_later_batches_continue(runner, monkeypatch):
    runner.configure(runner={"num_batches": 3}, env_gen={"evolve": True})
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
    runner.configure(runner={"num_batches": 2})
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
    assert record["outcome"] == ("partial" if valid_tasks else "failed")
    assert read(first / "status.json")["reason_code"] == "construction_budget_exhausted"


@pytest.mark.parametrize("bad_yaml", [
    "runner:\n  num_batches: 0\n",
    "scen_gen:\n  max_phases: 0\n",
])
def test_run_yaml_rejects_invalid_options(tmp_path, bad_yaml):
    path = tmp_path / "bad_run.yaml"
    path.write_text(bad_yaml)
    with pytest.raises(ValueError):
        Gen.load_runner_config(path)
        Gen.load_config(run_gen.ScenGenConfig, path)


@pytest.mark.asyncio
@pytest.mark.parametrize("add_member", [False, True])
async def test_reused_ecosystem_design_can_decline_or_extend_before_loading_tasks(runner, monkeypatch, add_member):
    ecosystems_path = runner.root / "ecosystems.json"
    runner.configure(
        eco_gen={"enable_envs_extension": True},
        library={"ecosystem_config_path": str(ecosystems_path)},
    )
    original = {"name": "Existing", "description": "An existing workplace.", "keywords": ["work"],
                "environments": {"Example": "Owns operations."}, "workflow": "Example performs its operations."}
    digest = hashlib.sha256(runner.source.read_bytes()).hexdigest()
    original["workflow_grade"] = {"passed": True, "contract_hash": ecosystem_fingerprint(original),
                                  "source_hashes": {"Example": digest}}
    ecosystems_path.write_text(json.dumps({"Existing": original}))
    configs = []
    select_method = run_gen.EcoGen.select
    sampling_rng = []

    def select_reused(*args, **kwargs):
        sampling_rng.append(kwargs["rng"].getstate())
        return select_method(*args, **kwargs)

    class FakeEcoGen:
        select = staticmethod(select_reused)
        grade = AsyncMock(return_value={"status": "passed", "artifact": "grade.json"})

        def __init__(self, config):
            configs.append(config)

        def _admit(self):
            return ["Example"], {}

        def _library_hashes(self, names):
            assert set(names) == {"Example"}
            return {"Example": digest}

        async def gen(self, *, name):
            assert name == "Existing" and not runner.created
            updated = read(ecosystems_path)[name]
            if add_member:
                updated["environments"]["NewDesk"] = "Owns downstream work."
                updated.pop("workflow_grade")
                updated["workflow"] += "\nNewDesk records the operation result."
                (runner.root / "registry.json").write_text(json.dumps({"Example": {}, "NewDesk": {}}))
                ecosystems_path.write_text(json.dumps({name: updated}))
            return updated

    monkeypatch.setattr(run_gen, "EcoGen", FakeEcoGen)
    await run_gen.run_scengen(runner.args)
    assert configs[0].enable_envs_extension is True
    assert configs[0].environment_config_path == runner.root / "registry.json"
    assert configs[0].ecosystem_config_path == ecosystems_path
    generated = runner.created[0]
    assert generated.config.ecosystem_name == "Existing"
    import random
    assert sampling_rng[0] != random.Random(generated.config.seed).getstate()
    assert ("NewDesk" in read(runner.root / "registry.json")) is add_member
    record = read(generated.folder / "run.json")
    assert record["reused_ecosystem"] == "Existing"
    assert record["ecosystem_extension"] == {
        "outcome": "extended" if add_member else "unchanged",
        "added_environments": ["NewDesk"] if add_member else [],
    }


@pytest.mark.asyncio
async def test_extension_failure_does_not_generate_tasks_from_an_unvalidated_scope(runner, monkeypatch):
    ecosystems_path = runner.root / "ecosystems.json"
    runner.configure(
        eco_gen={"enable_envs_extension": True},
        library={"ecosystem_config_path": str(ecosystems_path)},
    )
    ecosystems_path.write_text('{}')
    selected = {"name": "Existing", "environments": {"Example": "Owns operations."},
                "workflow": "Example performs its operations."}
    build = AsyncMock(side_effect=RuntimeError("extension workflow failed"))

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
    assert record["error_message"] == "extension workflow failed"


@pytest.mark.asyncio
async def test_fixed_yaml_ecosystem_is_reused(runner, monkeypatch):
    runner.configure(scen_gen={"ecosystem_name": "Existing"}, eco_gen={"enable_envs_extension": False})
    monkeypatch.setattr(run_gen, "EcoGen", lambda _: pytest.fail("Reuse without extension needs no generator"))
    await run_gen.run_scengen(runner.args)
    assert runner.created[0].config.ecosystem_name == "Existing"


@pytest.mark.asyncio
@pytest.mark.parametrize("outcomes, expected", [
    ([RuntimeError("member failed"), {"name": "Second", "environments": {"Member": "work"}}], "partial"),
    ([RuntimeError("first failed"), RuntimeError("second failed")], "failed"),
])
async def test_ecogen_count_retains_failures_in_exit_and_provenance(tmp_path, monkeypatch, outcomes, expected):
    records = []
    run_yaml = tmp_path / "run.yaml"
    run_yaml.write_text("eco_gen:\n  count: 2\n")
    monkeypatch.setattr(run_ecogen, "load_settings", lambda _: GenConfig(log_folder=tmp_path))
    generate = AsyncMock(side_effect=outcomes)
    monkeypatch.setattr(run_ecogen, "EcoGen", lambda _: SimpleNamespace(gen=generate))
    monkeypatch.setattr(provenance, "save_run_record", lambda _stage, **fields: records.append(dict(fields)))
    args = run_ecogen.parser().parse_args(["--config", str(run_yaml)])

    with pytest.raises(RuntimeError, match="ecosystem"):
        await run_ecogen.main(args)

    assert generate.await_count == 2
    assert records[-1]["outcome"] == expected
    assert len(records[-1]["failures"]) == (1 if expected == "partial" else 2)


@pytest.mark.parametrize("count", [0, -1])
def test_ecogen_count_must_be_positive(tmp_path, count):
    run_yaml = tmp_path / "run.yaml"
    run_yaml.write_text(f"eco_gen:\n  count: {count}\n")
    with pytest.raises(ValueError, match="positive integer"):
        Gen.load_section_runner_options(run_yaml, "eco_gen")


@pytest.mark.asyncio
async def test_interrupted_ecosystem_batch_retains_completed_results(tmp_path, monkeypatch):
    records = []
    run_yaml = tmp_path / "run.yaml"
    run_yaml.write_text("eco_gen:\n  count: 2\n")
    monkeypatch.setattr(run_ecogen, "load_settings", lambda _: GenConfig(log_folder=tmp_path))
    generate = AsyncMock(side_effect=[{"name": "Campus", "environments": {"Enrollment": "Owns enrollment."}}, asyncio.CancelledError()])
    monkeypatch.setattr(run_ecogen, "EcoGen", lambda _: SimpleNamespace(gen=generate))
    monkeypatch.setattr(provenance, "save_run_record", lambda _stage, **fields: records.append(dict(fields)))

    with pytest.raises(asyncio.CancelledError):
        await run_ecogen.main(run_ecogen.parser().parse_args(["--config", str(run_yaml)]))

    assert records[-1]["outcome"] == "interrupted"
    assert records[-1]["ecosystems"] == [{"ecosystem": "Campus", "environments": ["Enrollment"]}]


@pytest.mark.asyncio
@pytest.mark.parametrize("selector_cap,extender_cap,expected_cap", [(2, 16, 2), (16, 2, 2)])
async def test_reused_ecosystem_is_extended_serially_in_the_selected_library(
        runner, monkeypatch, selector_cap, extender_cap, expected_cap):
    ecosystems_path = runner.root / "ecosystems.json"
    runner.configure(
        runner={"num_batches": 2, "concurrency": 2},
        eco_gen={"enable_envs_extension": True},
        library={"ecosystem_config_path": str(ecosystems_path)},
    )
    selected = {"name": "Existing", "description": "An existing workplace.", "keywords": ["work"],
                "environments": {"Example": "Owns operations."}, "workflow": "Example performs its operations."}
    ecosystems_path.write_text(json.dumps({"Existing": selected}))
    extended, active = [], []
    load_config = run_gen.Gen.load_config

    def capped_config(config_type, *args, **kwargs):
        config = load_config(config_type, *args, **kwargs)
        if config_type is run_gen.ScenGenConfig:
            return replace(config, max_ecosystem_envs=selector_cap)
        if config_type is run_gen.EcoGenConfig:
            return replace(config, max_ecosystem_envs=extender_cap)
        return config

    monkeypatch.setattr(run_gen.Gen, "load_config", staticmethod(capped_config))

    class FakeEcoGen:
        select = staticmethod(lambda *args, **kwargs: (selected, "Example"))
        grade = AsyncMock(return_value={"status": "passed", "artifact": "grade.json"})

        def _admit(self):
            return ["Example"], {}

        def _library_hashes(self, names):
            return {}

        def __init__(self, config):
            self.config = config

        async def gen(self, *, name):
            assert name == "Existing"
            assert not active, "ecosystem extension must be serialized"
            active.append(self)
            await asyncio.sleep(0)
            extended.append(self.config)
            active.clear()
            return selected

    monkeypatch.setattr(run_gen, "EcoGen", FakeEcoGen)
    await run_gen.run_scengen(runner.args)
    assert len(extended) == 2
    assert {item.config.ecosystem_name for item in runner.created} == {"Existing"}
    assert all(eco.max_ecosystem_envs == expected_cap for eco in extended)
    assert all(eco.environment_config_path == runner.root / "registry.json" for eco in extended)
    assert {read(path / "run.json")["reused_ecosystem"] for path in (runner.root / "task").iterdir()} == {"Existing"}


@pytest.mark.asyncio
async def test_batch_timeout_covers_ecosystem_extension_and_lock_wait(runner, monkeypatch, extension_generator):
    batches = 2
    runner.configure(runner={"num_batches": batches, "concurrency": batches, "batch_timeout": 0.1})

    async def slow_build(*, name):
        await asyncio.Event().wait()

    build = AsyncMock(side_effect=slow_build)
    monkeypatch.setattr(extension_generator, "gen", build)
    with pytest.raises(RuntimeError, match=f"{batches}/{batches}"):
        await run_gen.run_scengen(runner.args)
    assert not runner.created and build.await_count >= 1
    records = [read(path / "run.json") for path in (runner.root / "task").iterdir()]
    assert len(records) == batches
    assert all(record["generation_outcome"] == "timeout" for record in records)


@pytest.mark.asyncio
async def test_extension_and_scenario_share_one_batch_timeout(runner, monkeypatch, extension_generator):
    runner.configure(runner={"batch_timeout": 0.08})
    original = runner.fake_scengen.gen

    async def slow_build(*, name):
        await asyncio.sleep(0.06)
        return extension_generator.selected

    async def slow_scenario(self):
        completed = self.last_batch_summary
        self.last_batch_summary = {"valid_tasks": 0}
        await asyncio.sleep(0.06)
        self.last_batch_summary = completed
        await original(self)

    monkeypatch.setattr(extension_generator, "gen", AsyncMock(side_effect=slow_build))
    monkeypatch.setattr(runner.fake_scengen, "gen", slow_scenario)
    with pytest.raises(RuntimeError, match="1/1"):
        await run_gen.run_scengen(runner.args)
    assert len(runner.created) == 1
    record = read(next((runner.root / "task").iterdir()) / "run.json")
    assert record["generation_outcome"] == "timeout"


@pytest.mark.asyncio
@pytest.mark.parametrize("separate_member_config", [False, True])
async def test_selected_library_is_shared_by_generation_extension_evolution_and_binding(
        runner, monkeypatch, separate_member_config):
    library = runner.root / "selected_library"
    environment = runner.root / "selected_environments.json"
    ecosystem = runner.root / "selected_ecosystems.json"
    selected_yaml = runner.root / "selected_run.yaml"
    runner.configure(
        library={
            "environment_config_path": str(environment),
            "ecosystem_config_path": str(ecosystem),
            **{f"{name}_folder": str(library / name)
               for name in ("tool", "sketch", "research", "judge", "temp", "rejected")},
        },
        eco_gen={"ecosystem_guidance": "Selected ecosystem configuration.", "enable_envs_extension": True},
        env_gen={"evolve": True},
    )
    member_yaml = runner.root / "members.yaml" if separate_member_config else selected_yaml
    if separate_member_config:
        member_yaml.write_text("shared:\n  model: openai\nenv_gen:\n  research_guidance: Read member documentation.\n")
        runner.configure(eco_gen={"env_gen_config_path": str(member_yaml)})
    selected_yaml.write_text(runner.run_yaml.read_text(encoding="utf-8"), encoding="utf-8")
    runner.args = run_gen.parser().parse_args(["--config", str(selected_yaml)])
    configs, evolved = [], []

    selected = {"name": "Existing", "description": "An existing workplace.", "keywords": ["work"],
                "environments": {"Example": "Owns operations."}, "workflow": "Example performs its operations."}
    ecosystem.write_text(json.dumps({"Existing": selected}))

    class MatchingEcoGen:
        select = staticmethod(lambda *args, **kwargs: (selected, "Example"))

        def __init__(self, config):
            configs.append(config)

        def _admit(self):
            return ["Example"], {}

        def _library_hashes(self, names):
            return {}

        gen = AsyncMock(return_value=selected)
        grade = AsyncMock(return_value={"status": "passed", "artifact": "grade.json"})
        bind = AsyncMock(return_value={"bindings": {"NewSystem": ["Bound"]}})

    class Evolution:
        def __init__(self, config):
            evolved.append(config)

        async def evolve(self, folder):
            return Result("published", ["NewSystem"], action="request")

    monkeypatch.setattr(run_gen, "EcoGen", MatchingEcoGen)
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=Evolution))
    await run_gen.run_scengen(runner.args)
    MatchingEcoGen.gen.assert_awaited_once_with(name="Existing")
    MatchingEcoGen.bind.assert_awaited_once_with(["NewSystem"])
    assert len(configs) == 2
    for config in configs:
        assert config.ecosystem_guidance == "Selected ecosystem configuration."
        assert config.env_gen_config_path == member_yaml
        assert config.environment_config_path == environment and config.ecosystem_config_path == ecosystem
        assert config.sketch_folder == library / "sketch"
    assert len(evolved) == 1 and evolved[0].environment_config_path == environment
    assert evolved[0].ecosystem_config_path == ecosystem and evolved[0].tool_folder == library / "tool"
    generated = runner.created[0]
    assert generated.config.environment_config_path == generated.query_config.environment_config_path == environment
    assert generated.config.ecosystem_config_path == ecosystem and generated.config.sketch_folder == library / "sketch"
    assert generated.config.ecosystem_name == "Existing"
    assert runner.recovered[0] == ((environment,), {"tool_folder": library / "tool"})
    assert read(generated.folder / "run.json")["evolution"]["validation"]["ecosystem_bound"]


@pytest.mark.asyncio
@pytest.mark.parametrize("operation,before,outcome,expected_calls", [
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
    from src.gen.eco_gen.registry import ecosystem_fingerprint, load_ecosystems, save_ecosystems

    path = runner.root / "ecosystems.json"
    runner.configure(
        library={"ecosystem_config_path": str(path)},
        scen_gen={"ecosystem_name": "Office"},
        eco_gen={"enable_envs_extension": operation == "extend"},
    )
    spec = {"name": "Office", "description": "A shared office.", "keywords": ["office"],
            "environments": {"Example": "Issues decisions."}, "workflow": "Example issues a public decision."}
    digest = hashlib.sha256(runner.source.read_bytes()).hexdigest()
    hashes = {"Example": digest, "Desk": digest}
    calls = []

    def reviewed(spec, passed):
        return {**spec, "workflow_grade": {"passed": passed, "artifact": "grade.json",
                "contract_hash": ecosystem_fingerprint(spec), "source_hashes": {n: hashes[n] for n in spec["environments"]}}}

    if before:
        spec = reviewed(spec, before != "failed")
        if before == "stale":
            spec["workflow_grade"]["source_hashes"]["Example"] = "0" * 64
    save_ecosystems(path, {"Office": spec})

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


def test_verified_index_isolates_missing_relative_source(runner, monkeypatch):
    from src.gen.eco_gen.registry import save_ecosystems

    monkeypatch.setenv("TOOLAGENT_ROOT", str(runner.root))
    path = runner.root / "ecosystems.json"
    save_ecosystems(path, {"Office": {
        "name": "Office", "description": "A shared office.", "keywords": ["office"],
        "environments": {"Example": "Issues decisions."}, "workflow": "Example issues decisions.",
    }})
    (runner.root / "registry.json").write_text(json.dumps({
        "Missing": {"path": "envs_new/tools/Missing.py"},
        "Example": {"path": "envs_new/tools/Example.py"},
    }))
    _, admitted, hashes = run_gen._load_verified_ecosystem_index(SimpleNamespace(
        ecosystem_config_path=path, environment_config_path=runner.root / "registry.json"))
    assert admitted == ["Example"]
    assert hashes == {"Example": hashlib.sha256(runner.source.read_bytes()).hexdigest()}


@pytest.mark.asyncio
async def test_read_only_sampling_reloads_registry_between_batches(runner, monkeypatch):
    from src.gen.eco_gen.registry import save_ecosystems

    monkeypatch.setattr(run_gen, "CONFIG_PATH", runner.root / "configs/gen/run.yaml")
    path = runner.root / "ecosystems.json"
    digest = hashlib.sha256(runner.source.read_bytes()).hexdigest()
    (runner.root / "registry.json").write_text(json.dumps({
        "Example": {"path": str(runner.source), "code_sha256": digest},
    }))
    runner.configure(
        library={"ecosystem_config_path": str(path)},
        runner={"num_batches": 2, "concurrency": 1},
        eco_gen={"enable_envs_extension": False},
    )

    def publish(name):
        spec = {"name": name, "description": "A shared office.", "keywords": ["office"],
                "environments": {"Example": "Issues decisions."}, "workflow": "Example issues decisions."}
        spec["workflow_grade"] = {"passed": True, "contract_hash": ecosystem_fingerprint(spec),
                                  "source_hashes": {"Example": digest}}
        save_ecosystems(path, {name: spec})

    publish("OfficeA")
    original = runner.fake_scengen.gen

    async def generate(self):
        await original(self)
        if len(runner.created) == 1:
            publish("OfficeB")  # A publication replaces the available setting before the next batch.

    monkeypatch.setattr(runner.fake_scengen, "gen", generate)
    await run_gen.run_scengen(runner.args)
    assert [gen.config.ecosystem_name for gen in runner.created] == ["OfficeA", "OfficeB"]


@pytest.mark.asyncio
async def test_legacy_handoff_ecosystem_reuses_without_extension_when_extension_enabled(runner, monkeypatch):
    import hashlib
    from src.gen.eco_gen import EcoGen
    from src.gen.eco_gen.registry import ecosystem_fingerprint, save_ecosystems

    path = runner.root / "ecosystems.json"
    runner.configure(
        library={"ecosystem_config_path": str(path)},
        scen_gen={"ecosystem_name": "LegacyOffice"},
        eco_gen={"enable_envs_extension": True},
    )
    digest = hashlib.sha256(runner.source.read_bytes()).hexdigest()
    spec = {
        "name": "LegacyOffice",
        "description": "A published legacy handoff ecosystem.",
        "keywords": ["office"],
        "environments": {"Example": "Owns operations."},
        "handoffs": [{"producer": "Example", "recipient": "Example", "produce_tool": "a", "receive_tool": "b",
                      "payload_path": [], "payload": {"id": "1"}}],
    }
    spec["handoff_validation"] = {
        "passed": True,
        "contract_hash": ecosystem_fingerprint(spec),
        "source_hashes": {"Example": digest},
    }
    save_ecosystems(path, {"LegacyOffice": spec})

    class LegacyGuardEcoGen:
        select = staticmethod(EcoGen.select)

        def __init__(self, config):
            self.config = config

        def _admit(self):
            return ["Example"], {}

        def _library_hashes(self, names):
            return {"Example": digest}

        async def gen(self, *, name=None):
            pytest.fail("Legacy read-only handoff ecosystems must not enter workflow extension")

    monkeypatch.setattr(run_gen, "EcoGen", LegacyGuardEcoGen)
    await run_gen.run_scengen(runner.args)
    assert runner.created[0].config.ecosystem_name == "LegacyOffice"
    record = read(runner.created[0].folder / "run.json")
    assert record["reused_ecosystem"] == "LegacyOffice"
    assert record["ecosystem_extension"] == {"outcome": "unchanged", "added_environments": []}


@pytest.mark.asyncio
async def test_shared_yaml_caps_reach_all_batch_agent_budgets(runner):
    runner.configure(shared={"max_tokens_cap": 8192, "effort_cap": "low"})
    await run_gen.main(runner.args)
    generated = runner.created[0]
    for config, agent in ((generated.config, "plan"),
                          (generated.query_config, "design"),
                          (generated.grade_config, "grade")):
        consumer = object.__new__(run_gen.QueryGen)
        consumer.config = config
        settings = consumer.agent_model_settings(agent)
        assert settings.max_tokens == 8192
        assert settings.extra_body["reasoning_effort"] == "low"
    assert read(generated.folder / "run.json")["valid_tasks"] == 2


@pytest.mark.asyncio
async def test_ecosystem_maintenance_cancellation_drains_sibling_workers(tmp_path, monkeypatch):
    from src.gen.eco_gen import EcoGenConfig

    records, closed = [], []
    sibling_started = asyncio.Event()
    config = EcoGenConfig(
        concurrency=2, environment_config_path=tmp_path / "environments.json",
        ecosystem_config_path=tmp_path / "ecosystems.json", sketch_folder=tmp_path / "sketches",
    )
    monkeypatch.setattr(run_ecogen, "load_ecosystems", lambda _path: {
        "Cancelled": {"workflow": "Cancelled performs its work."},
        "Sibling": {"workflow": "Sibling performs its work."},
    })
    monkeypatch.setattr(provenance, "save_run_record", lambda _stage, **fields: records.append(dict(fields)))

    async def grade(*, name):
        if name == "Cancelled":
            await sibling_started.wait()
            raise asyncio.CancelledError()
        sibling_started.set()
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            closed.append(name)

    monkeypatch.setattr(run_ecogen, "EcoGen", lambda _config: SimpleNamespace(grade=grade))
    with pytest.raises(asyncio.CancelledError):
        await run_ecogen.run_maintenance(config)
    assert closed == ["Sibling"]
    assert records[-1]["outcome"] == "interrupted"


def test_configured_id_reaches_setup_plan_and_failure_status(runner, monkeypatch):
    from src.data.task_bundle import save_plan

    runner.configure(shared={"run_id": "yaml-batch"})
    monkeypatch.setattr(run_gen, "run_id", provenance.run_id)
    folder = run_gen._new_batch_folder(0, runner.root / "task", runner.args.config, "yaml-batch")
    assert read(folder / "run.json")["run_id"] == "yaml-batch"
    assert read(folder / "status.json")["run_id"] == "yaml-batch"
    save_plan(folder, {"phases": [{}]})
    run_gen._save_failure_status(folder, "setup_failed", ValueError("initialization failed"))
    assert read(folder / "plan.json")["run_id"] == "yaml-batch"
    status = read(folder / "status.json")
    assert status["run_id"] == "yaml-batch" and status["outcome"] == "failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("boundary", ["plan", "committed", "grading"])
async def test_interruption_preserves_commits_and_releases_quality_reservation(runner, monkeypatch, boundary):
    from src.data.task_bundle import save_plan
    from src.gen.eco_gen.registry import read_quality_coverage

    runner.configure(runner={"num_batches": 1})
    primary = asyncio.CancelledError(f"stopped at {boundary}")
    # Use a real supported quality cell, not a private reservation implementation.
    from src.gen.task_contract import TASK_FAMILIES, REQUEST_STYLES
    target = {"family": next(iter(TASK_FAMILIES)), "presentation": next(iter(REQUEST_STYLES))}
    committed_bytes = b'{"selected": "retained reference"}'
    closed = []

    async def interrupt(self):
        save_plan(self.folder, {"quality_target": target, "phases": [{}, {}]})
        self.last_batch_summary = {"lifecycles_completed": 0, "valid_tasks": 0, "qualified_graders": 0}
        assert sum(read_quality_coverage(self.folder.parent)["pending"].values()) == 1
        if boundary != "plan":
            phase = self.folder / "phase_0"
            phase.mkdir()
            (phase / "task.json").write_bytes(committed_bytes)
            self.last_batch_summary.update(valid_tasks=1, qualified_graders=1)
            # QueryGen's finalizer can have saved failed/partial status during cancellation.
            save_status(self.folder, stage="query", outcome="failed" if boundary == "grading" else "partial",
                        reason_code="pipeline_error", phases=[{"phase": "first", "status": "done", "qualified": True}])
        self.tool_manager.shutdown = lambda: closed.append(self.folder)
        raise primary

    monkeypatch.setattr(runner.fake_scengen, "gen", interrupt)
    with pytest.raises(asyncio.CancelledError) as caught:
        await run_gen.run_scengen(runner.args)
    assert caught.value is primary
    [gen] = runner.created
    record, status = read(gen.folder / "run.json"), read(gen.folder / "status.json")
    assert record["outcome"] == record["generation_outcome"] == status["outcome"] == "interrupted"
    assert record["reason_code"] == status["reason_code"] == "batch_interrupted"
    assert record["error_type"] == status["error_type"] == "CancelledError"
    assert record["finished_at"] == status["finished_at"]
    assert record["valid_tasks"] == record["qualified_graders"] == int(boundary != "plan")
    assert closed == [gen.folder]
    assert not read_quality_coverage(gen.folder.parent)["pending"]
    assert record["stage_elapsed_seconds"]["generation"] >= 0
    if boundary != "plan":
        assert (gen.folder / "phase_0" / "task.json").read_bytes() == committed_bytes
        assert status["phases"] == [{"phase": "first", "status": "done", "qualified": True}]


@pytest.mark.asyncio
async def test_failure_status_io_does_not_replace_primary_cancellation(runner, monkeypatch):
    primary = asyncio.CancelledError("operator stopped")

    async def interrupt(self):
        def broken_status(*_args, **_kwargs):
            raise OSError("status volume unavailable")
        monkeypatch.setattr(run_gen, "save_status", broken_status)
        raise primary

    monkeypatch.setattr(runner.fake_scengen, "gen", interrupt)
    with pytest.raises(asyncio.CancelledError) as caught:
        await run_gen.run_scengen(runner.args)
    assert caught.value is primary
    record = read(runner.created[0].folder / "run.json")
    assert record["error_type"] == "CancelledError" and record["finished_at"]


@pytest.mark.asyncio
async def test_boundary_elapsed_fields_survive_generation_and_evolution(runner):
    await run_gen.run_scengen(runner.args)
    record = read(runner.created[0].folder / "run.json")
    timings = record["stage_elapsed_seconds"]
    assert set(timings) == {"provider_wait", "ecosystem_preparation", "generation", "environment_evolution"}
    assert all(value >= 0 for value in timings.values())


@pytest.mark.asyncio
async def test_inspection_never_starts_generation_or_rewrites_history(runner, monkeypatch, capsys):
    folder = runner.root / "stopped"
    folder.mkdir()
    merge_run_metadata(folder, run_id="old", started_at="old-start")
    save_status(folder, stage="query", outcome="running")
    before = {path.name: path.read_bytes() for path in folder.iterdir()}
    monkeypatch.setattr(run_gen.Gen, "load_config", lambda *_a, **_k: pytest.fail("inspection loaded generation config"))
    args = run_gen.parser().parse_args(["--inspect", str(folder)])
    await run_gen.main(args)
    result = json.loads(capsys.readouterr().out)
    assert result["outcome"] == "unreconciled" and result["finished_at"] is None
    assert not runner.created
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == before


@pytest.mark.asyncio
async def test_resume_interruption_keeps_committed_counts_and_old_unfinished_attempt(runner, monkeypatch):
    folder = runner.root / "task" / "previous"
    folder.mkdir(parents=True)
    (folder / "lifecycle.json").write_text('{}')
    merge_run_metadata(folder, run_id="old", started_at="old-start", valid_tasks=0)
    primary = asyncio.CancelledError("during resumed grading")

    async def interrupt(*, ckpt_path):
        save_status(folder, stage="query", outcome="failed", reason_code="pipeline_error",
                    phases=[{"phase": "first", "status": "done", "qualified": True}])
        raise primary

    monkeypatch.setattr(run_gen, "QueryGen", lambda *_a, **_k: SimpleNamespace(gen=interrupt))
    monkeypatch.setattr(run_gen, "load_query_sample", lambda _path: {
        "environment_config_path": str(folder / "lifecycle.json"),
    })
    runner.args.resume = [folder]
    with pytest.raises(asyncio.CancelledError) as caught:
        await run_gen.run_querygen(runner.args)
    assert caught.value is primary
    record, status = read(folder / "run.json"), read(folder / "status.json")
    assert record["outcome"] == status["outcome"] == "interrupted"
    assert record["reason_code"] == status["reason_code"] == "resume_interrupted"
    assert record["finished_at"] == status["finished_at"]
    assert record["valid_tasks"] == record["qualified_graders"] == 1
    [previous] = record["attempts"]
    assert previous["run_id"] == "old" and "finished_at" not in previous


@pytest.mark.asyncio
async def test_evolution_cancellation_preserves_completed_generation_and_publication(runner, monkeypatch):
    runner.configure(runner={"num_batches": 1}, env_gen={"evolve": True})
    primary = asyncio.CancelledError("evolution stopped")
    published = {"action": "repair", "outcome": "published", "changed_environments": ["Example"]}

    async def evolve(folder):
        merge_run_metadata(folder, evolution={"actions": [published], "changed_environments": ["Example"]})
        raise primary

    monkeypatch.setattr(run_gen.EnvGen, "for_evolution", lambda _config: SimpleNamespace(evolve=evolve))
    with pytest.raises(asyncio.CancelledError) as caught:
        await run_gen.run_scengen(runner.args)
    assert caught.value is primary
    folder = runner.created[0].folder
    record, status = read(folder / "run.json"), read(folder / "status.json")
    assert record["outcome"] == status["outcome"] == "completed"
    assert record["evolution"]["outcome"] == "interrupted"
    assert record["evolution"]["actions"] == [published]
    assert record["stage_elapsed_seconds"]["environment_evolution"] >= 0


@pytest.mark.asyncio
@pytest.mark.parametrize("error_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit])
async def test_worker_interrupt_before_siblings_start_preserves_primary(error_type):
    primary = error_type("stopped immediately")
    started = []

    async def worker(index):
        started.append(index)
        if index == 0:
            raise primary
        pytest.fail("an unscheduled sibling started after cancellation")

    with pytest.raises(error_type) as caught:
        await run_gen._run_workers(worker, range(3))
    assert caught.value is primary
    assert started == [0]


@pytest.mark.asyncio
async def test_external_worker_cancellation_does_not_cancel_cleanup_twice():
    ready = asyncio.Event()
    entered = []
    closed = []

    async def worker(index):
        entered.append(index)
        if len(entered) == 2:
            ready.set()
        try:
            await asyncio.Event().wait()
        finally:
            if index == 1:
                await asyncio.sleep(0)
                await asyncio.sleep(0)
            closed.append(index)

    running = asyncio.create_task(run_gen._run_workers(worker, range(2)))
    await ready.wait()
    running.cancel("operator stopped")
    with pytest.raises(asyncio.CancelledError):
        await running
    assert closed == [0, 1]


@pytest.mark.parametrize("qualified", [0, 2])
def test_generation_cost_counts_shared_loggers_once_and_keeps_failed_spend(qualified):
    def usage(prompt, completion, requests, no_usage):
        return {"prompt_tokens": prompt, "completion_tokens": completion, "reasoning_tokens": completion // 2,
                "requests": requests, "no_usage_requests": no_usage}

    query_log = SimpleNamespace(usage_totals=lambda: usage(1200, 120, 12, 2))
    grade_log = SimpleNamespace(usage_totals=lambda: usage(800, 80, 8, 1))
    gen = SimpleNamespace(logger=query_log, grade_gen=SimpleNamespace(logger=grade_log))
    record = {"qualified_graders": qualified}
    run_gen._record_generation_usage(record, gen)
    assert record["usage"]["prompt_tokens"] == 2000
    assert record["usage"]["completion_tokens"] == 200
    assert record["usage"]["reasoning_tokens"] == 100
    assert record["usage"]["metered_sdk_requests"] == 20
    assert record["usage"]["no_usage_requests"] == 3
    assert record["usage"]["prompt_tokens_per_qualified_phase"] == (1000 if qualified else None)
    assert record["usage"]["completion_tokens_per_qualified_phase"] == (100 if qualified else None)


@pytest.mark.asyncio
@pytest.mark.parametrize("phase_branch", [False, True])
async def test_resume_seeds_a_later_environment_from_the_frozen_checkpoint(runner, monkeypatch, phase_branch):
    from src.gen.query_gen.query import Attempt, Task, Turn
    from src.gen.query_gen.run import QueryGenContext
    from tests.test_lifecycle_events import _edits, _generator, _scenario, _state

    previous = runner.root / "task" / "growing"
    previous.mkdir(parents=True)
    registry = previous / "lifecycle.json"
    registry.write_text(json.dumps({"seed_message": "Frozen document request"}))
    (runner.root / "registry.json").write_text(json.dumps({"seed_message": "Unrelated live message"}))
    saved = {"id": "saved-growing", "environment_config_path": str(registry),
             "scenarios": [{"state": {"Apps": _state()["Apps"]},
                            "phases": [{"envs": ["Apps"]}, {"envs": ["Apps", "Mail"]}]}]}
    path = previous
    if phase_branch:
        path = previous / "phase_0"
        path.mkdir()
        saved["task_selection"] = {"scenario": 0, "turn": 0}

    class SeededResume:
        def __init__(self, config, *, query_gen_config, grade_gen_config, batch_folder):
            self.config = config
            self.query_gen = _generator([[('author_apply_changes', {"edits": _edits()[:2]})], None])
            self.query_gen.seed_environments = self.seed
            self.query_gen.gen = self.resume
            self.tool_manager = self.query_gen.tool_manager
            self.context_manager = SimpleNamespace(close_session=lambda _id: None)

        async def seed(self, _context, envs, phase, effective_at, existing_state, sub_id):
            subject = read(self.config.environment_config_path)["seed_message"]
            return {"Mail": {"current_time": effective_at, "messages": {
                "MSG-1": {"id": "MSG-1", "subject": subject, "sent_at": effective_at},
            }}}, {"status": "seeded"}

        async def resume(self, *, ckpt_path):
            scenario = _scenario({"Apps": _state()["Apps"]})
            context = QueryGenContext(config=None, id=saved["id"], envs=["Apps", "Mail"],
                scenarios=[scenario], current_turn=Turn(best_task=Task(query="Submit it.", reference=Attempt(
                    final_state=scenario.state, trajectory=[{"role": "assistant", "content": "Submitted."}]))))
            state, record = await self.query_gen._advance_after(context, scenario.phases[1], scenario.state, 0)
            (self.query_gen.batch_folder / "continued.json").write_text(json.dumps({
                "state": state, "seeded_envs": record.seeded_envs, "seeded_hashes": record.seeded_state_sha256,
            }))
            return SimpleNamespace(turns=[], outcome="succeeded", error=None)

        async def dump_pending_logs(self):
            pass

    monkeypatch.setattr(run_gen, "ScenGen", SeededResume)
    monkeypatch.setattr(run_gen, "load_query_sample", lambda _path: saved)
    runner.args.resume = [path]
    await run_gen.run_querygen(runner.args)
    destination = (next(folder for folder in previous.parent.iterdir() if folder != previous)
                   if phase_branch else previous)
    continued = read(destination / "continued.json")
    assert continued["state"]["Apps"]["applications"]["APP-1"]["status"] == "documents_requested"
    assert continued["state"]["Mail"]["messages"]["MSG-1"]["subject"] == "Frozen document request"
    assert continued["seeded_envs"] == ["Mail"]
    assert continued["seeded_hashes"]["Mail"]
    assert read(destination / "run.json")["outcome"] == "completed"
    assert read(registry) == {"seed_message": "Frozen document request"}

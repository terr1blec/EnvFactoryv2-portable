"""Registry and real stage wiring, with model/search boundaries strictly offline."""

import json
import logging
import random
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen import Gen, GenContextManager
from src.gen.env_gen import EnvGenConfig
from src.gen.query_gen import QueryGenConfig
from src.gen.scen_gen import ScenGen, ScenGenConfig, ScenGenContext
from src.gen.scen_gen.ecosystem import (
    load_ecosystems, load_pending, save_ecosystems, validate_ecosystem,
)
from src.utils.decorator import ModelOutputError


def spec(name="Requests", envs=("A", "B")):
    return {"name": name, "description": "Related requests and decisions; no implicit synchronization.",
            "keywords": ["requests"], "environments": {e: f"Owns {e} records." for e in envs}}


def test_shipped_configs_share_one_accounted_environment_library():
    root = Path(__file__).resolve().parents[1]
    registry = json.loads((root / "configs/environment_config.json").read_text())
    ecosystems = load_ecosystems(root / "configs/ecosystem_config.json")
    covered = set()
    for spec in ecosystems.values():
        assert set(spec["environments"]) <= registry.keys()
        assert len(spec["environments"]) <= 16
        covered.update(spec["environments"])
    pending = set(load_pending(root / "configs/ecosystem_pending.json")["pending"])
    assert not covered & pending
    assert covered | pending == registry.keys()
    for name, config_cls in (("env_gen", EnvGenConfig), ("scen_gen", ScenGenConfig), ("query_gen", QueryGenConfig)):
        config = Gen.load_config(config_cls, root / f"configs/gen/{name}.yaml")
        assert config.environment_config_path == Path("configs/environment_config.json")
    assert not list((root / "configs").glob("environment_config_*.json"))


def generator(tmp_path, **overrides):
    gen = object.__new__(ScenGen)
    gen.config = ScenGenConfig(
        log_folder=tmp_path / "logs", ecosystem_config_path=tmp_path / "ecosystems.json",
        environment_config_path=tmp_path / "environments.json", output_max_retries=1,
        **overrides,
    )
    gen.config.environment_config_path.write_text('{"A": {}, "B": {}, "C": {}}')
    gen._rng = random.Random(1)
    gen.batch_folder = tmp_path / "task" / "batch"
    gen.context_manager = GenContextManager()
    gen.logger = SimpleNamespace(logger=logging.getLogger("test-registry"), task_logs={})
    gen.ecosystem_agent = SimpleNamespace(name="EcosystemAgent")
    gen.plan_agent = SimpleNamespace(name="PlanAgent")
    gen.tool_manager = SimpleNamespace(
        servers=["A", "B", "C"],
        authoring_policy=lambda _: {},
        default_world=lambda _: {},
        filter_tools=lambda _: [],
    )
    gen._admitted_envs = ["A", "B", "C"]
    gen._seeded_rows = lambda _: {}
    gen._target_env = None
    gen.dump_pending_logs = AsyncMock()
    gen.query_gen = SimpleNamespace(
        config=QueryGenConfig(log_folder=tmp_path / "query", save_folder=tmp_path / "data"),
        dump_pending_logs=AsyncMock(), gen=AsyncMock(),
        grade_gen=SimpleNamespace(config=SimpleNamespace(log_folder=tmp_path / "grade"),
                                  dump_pending_logs=AsyncMock()),
    )
    gen.ecosystem = {}
    gen._stage = "planning"
    # Tests must opt into fake responses; no accidental real model fallback.
    gen._run_agent = AsyncMock(side_effect=AssertionError("Unexpected model call"))
    return gen


@pytest.mark.parametrize("field,value", [
    ("name", "../escape"), ("name", ""), ("description", None),
    ("keywords", "requests"), ("keywords", []), ("keywords", [None]),
    ("environments", []), ("environments", {}), ("environments", {"A": None}),
    ("environments", {"../escape": "role"}), ("environments", {"Bad Name": "role"}),
    ("environments", {"A_B": "role"}), ("environments", {"A-B": "role"}),
    ("environments", {"System": "one", "system": "two"}),
])
def test_contract_rejects_bad_shapes(field, value):
    with pytest.raises(ValueError):
        validate_ecosystem({**spec(), field: value})


def test_missing_registry_save_and_load_with_overlap(tmp_path):
    path = tmp_path / "nested" / "ecosystems.json"
    assert load_ecosystems(path) == {}
    save_ecosystems(path, {"Requests": spec(), "Notices": spec("Notices", ("B", "C"))})
    assert set(load_ecosystems(path)) == {"Requests", "Notices"}
    assert not list(path.parent.glob(".ecosystems.json.*"))


@pytest.mark.parametrize("payload", [
    "[]", "{broken", '{"Requests": {"name": "Different"}}',
    '{"Requests": {}, "Requests": {}}',
])
def test_invalid_registry_is_not_replaced(tmp_path, payload):
    path = tmp_path / "ecosystems.json"
    path.write_text(payload)
    with pytest.raises(ValueError):
        load_ecosystems(path)
    assert path.read_text() == payload


def test_atomic_write_failure_preserves_registry(tmp_path, monkeypatch):
    path = tmp_path / "ecosystems.json"
    save_ecosystems(path, {"Requests": spec()})
    original = path.read_bytes()

    def fail(*_):
        raise OSError("disk failure")

    monkeypatch.setattr("src.gen.scen_gen.ecosystem.os.replace", fail)
    with pytest.raises(OSError):
        save_ecosystems(path, {"Requests": spec(), "Notices": spec("Notices", ("B", "C"))})
    assert path.read_bytes() == original
    assert not list(tmp_path.glob(".ecosystems.json.*"))


@pytest.mark.asyncio
@pytest.mark.parametrize("requested", [None, "Requests"])
async def test_reuse_makes_no_model_calls(tmp_path, requested):
    gen = generator(tmp_path, ecosystem_name=requested)
    await gen._prepare_ecosystem(ScenGenContext(gen.config, "batch"), {"Requests": spec()})
    assert gen.ecosystem == spec()
    gen._run_agent.assert_not_awaited()


def responses(gen, outputs):
    """Retain _run_stage and retry behavior; replace only model execution and logging."""
    prompts = []
    iterator = iter(outputs)

    async def run(agent, **kwargs):
        prompts.append((agent.name, kwargs["input"]))
        return next(iterator)

    async def log(**kwargs):
        return kwargs["output"]

    gen._run_agent, gen.log = run, log
    return prompts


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
async def test_bad_plan_persona_retries_before_committing_any_scenario(tmp_path):
    gen = generator(tmp_path)
    gen._planning_catalog = lambda _: "Available system A."
    from src.gen.query_gen import QueryGenContext

    chain = QueryGenContext(config=gen.query_gen.config, id="chain", persona="Previous", planning_envs=["A"])
    responses(gen, [{"plan": {"persona": None, "scenario": "Opening", "phases": []}}] * 2)
    with pytest.raises(ModelOutputError):
        await gen._plan_scenario(chain, context=ScenGenContext(gen.config, "batch"))
    assert chain.persona == "Previous" and not chain.scenarios and not chain.envs


@pytest.fixture
def offline_cli(tmp_path, monkeypatch):
    """Runner tests must never create production task folders or models."""
    import scripts.gen.run_gen as run_gen
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ENV_EVO_ENABLED", "false")
    monkeypatch.delenv("SCENGEN_NUM_LIFECYCLES", raising=False)
    monkeypatch.delenv("QUERYGEN_SAVE_FOLDER", raising=False)
    monkeypatch.setattr(run_gen, "recover_pending_publication", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(run_gen, "load_query_sample", lambda _path: {
        "environment_config_path": str(tmp_path / "saved_registry.json"),
    })
    return run_gen


@pytest.mark.asyncio
async def test_production_cli_rejects_zero_yield_batches(offline_cli, monkeypatch):
    import scripts.gen.run_gen as run_gen

    class EmptyScenGen:
        def __init__(self, *_args, **_kwargs):
            self.last_batch_summary = {
                "lifecycles_completed": 0,
                "valid_tasks": 0,
                "qualified_graders": 0,
            }

        async def gen(self):
            return []

    monkeypatch.setattr(run_gen, "ScenGen", EmptyScenGen)
    monkeypatch.setattr(run_gen, "NUM_BATCHES", 1)

    with pytest.raises(RuntimeError, match="1/1 batch"):
        await run_gen.run_scengen()


@pytest.mark.asyncio
async def test_checkpoint_cli_propagates_failed_querygen_outcomes(offline_cli, monkeypatch):
    import scripts.gen.run_gen as run_gen

    class FailingQueryGen:
        def __init__(self, *_args, **_kwargs):
            pass

        async def gen(self, **_kwargs):
            return SimpleNamespace(outcome="failed", error="bad checkpoint")

    monkeypatch.setattr(run_gen, "QueryGen", FailingQueryGen)
    monkeypatch.setattr(run_gen, "CKPT_PATHS", ["broken.json"])

    with pytest.raises(RuntimeError, match="1/1 QueryGen run"):
        await run_gen.run_querygen()


@pytest.mark.asyncio
async def test_checkpoint_cli_rejects_zero_yield_blocked_querygen(offline_cli, monkeypatch):
    import scripts.gen.run_gen as run_gen

    class BlockedQueryGen:
        def __init__(self, *_args, **_kwargs):
            pass

        async def gen(self, **_kwargs):
            return SimpleNamespace(outcome="blocked", error=None, turns=[])

    monkeypatch.setattr(run_gen, "QueryGen", BlockedQueryGen)
    monkeypatch.setattr(run_gen, "CKPT_PATHS", ["blocked.json"])

    with pytest.raises(RuntimeError, match="1/1 QueryGen run"):
        await run_gen.run_querygen()


@pytest.mark.asyncio
async def test_checkpoint_cli_preserves_partially_productive_blocked_querygen(offline_cli, monkeypatch):
    import scripts.gen.run_gen as run_gen

    class PartialQueryGen:
        def __init__(self, *_args, **_kwargs):
            pass

        async def gen(self, **_kwargs):
            task = SimpleNamespace(validity_status="valid")
            turn = SimpleNamespace(best_task=task)
            return SimpleNamespace(outcome="blocked", error=None, turns=[turn])

    monkeypatch.setattr(run_gen, "QueryGen", PartialQueryGen)
    monkeypatch.setattr(run_gen, "CKPT_PATHS", ["partial.json"])

    await run_gen.run_querygen()

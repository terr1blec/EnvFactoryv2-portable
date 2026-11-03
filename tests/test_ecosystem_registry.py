"""Registry and real stage wiring, with model/search boundaries strictly offline."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
import json
import logging
import random

import pytest

from src.gen import GenContextManager
from src.gen.eco_gen.registry import (
    handoff_fingerprint, load_ecosystems, save_ecosystems, summarize_ecosystems,
    usable_ecosystems, validate_ecosystem,
)
from src.gen.query_gen import QueryGenConfig
from src.gen.scen_gen import ScenGen, ScenGenConfig, ScenGenContext
from src.utils.decorator import ModelOutputError
from src.utils.hashing import sha256_json


from src.gen.eco_gen import EcoGen


def spec(name="Requests", envs=("A", "B")):
    return {"name": name, "description": "Related requests and decisions; no implicit synchronization.",
            "keywords": ["requests"], "environments": {e: f"Owns {e} records." for e in envs}}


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
    gen.plan_agent = SimpleNamespace(name="PlanAgent")
    gen.tool_manager = SimpleNamespace(
        servers=["A", "B", "C"],
        authoring_policy=lambda _: {},
        default_world=lambda _: {},
        filter_tools=lambda _: [],
    )
    gen._admitted_envs = ["A", "B", "C"]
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
    ("environments", {"Clock": "role"}), ("environments", {"cLoCk": "role"}),
    ("environments", {"Author": "role"}), ("environments", {"aUtHoR": "role"}),
    ("environments", {"System": "one", "system": "two"}),
    *(("initial_time", value) for value in (None, 123, "", "not-a-date", "2026-07-20", "2026-07-20T09:00:00")),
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

    monkeypatch.setattr("src.gen.eco_gen.registry.os.replace", fail)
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
    gen = generator(tmp_path)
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


def _domain_spec(name, members, facts=None):
    return {"name": name, "description": "A setting.", "keywords": ["k"],
            **({"facts": facts, "initial_time": "2026-07-20T09:00:00-05:00"} if facts else {}), "environments": {m: f"{m} work" for m in members}}


@pytest.mark.parametrize("initial_time", [None, "2026-07-20T09:00:00-05:00"])
def test_ecosystem_facts_and_initial_time_round_trip(tmp_path, initial_time):
    path = tmp_path / "ecosystems.json"
    original = _domain_spec("Fair", ["Gate", "Stalls"], facts="Clearwater, Iowa; America/Chicago; July 20-26, 2026; USD")
    if initial_time is None:
        original.pop("initial_time")
    save_ecosystems(path, {"Fair": original})
    saved = load_ecosystems(path)["Fair"]
    assert saved == original
    assert "facts" not in validate_ecosystem(_domain_spec("Plain", ["Gate"]))


def test_large_catalog_is_bounded_and_summarizes_older_domains_without_mutation():
    registry = {
        f"Setting{i}": {
            **spec(f"Setting{i}"), "description": f"District {i}. " + "details " * 100,
            "keywords": ["earlier shared domain" if i < 500 else "later shared domain", f"topic{i}"],
        }
        for i in range(1_000)
    }
    original = json.dumps(registry)
    summary = summarize_ecosystems(registry)
    assert len(summary) <= 12_000
    assert json.dumps(registry) == original




@pytest.mark.parametrize("version", [None, 2, 3])
def test_old_handoff_receipt_requires_revalidation_under_current_protocol(version):
    entry = spec()
    entry["handoffs"] = [{"producer": "A", "recipient": "B", "produce_tool": "send",
                          "receive_tool": "receive", "payload_path": [], "payload": {"id": "R1"}}]
    hashes = {"A": "a" * 64, "B": "b" * 64}
    old_contract = {key: entry.get(key) for key in ("facts", "initial_time", "environments", "handoffs")}
    if version is not None:
        old_contract["validation_version"] = version
    old_hash = sha256_json(old_contract, strict=True)
    entry["handoff_validation"] = {"passed": True, "contract_hash": old_hash, "source_hashes": hashes}
    assert usable_ecosystems({"Requests": entry}, ["A", "B"], 16, hashes) == {}
    entry["handoff_validation"]["contract_hash"] = handoff_fingerprint(entry)
    assert usable_ecosystems({"Requests": entry}, ["A", "B"], 16, hashes) == {"Requests": entry}







def test_prior_catalogs_join_the_live_registry(tmp_path):
    old = {"name": "SugarwoodsCoop", "description": "Maple.", "keywords": ["maple"], "environments": {"SapIntake": "Sap"}}
    save_ecosystems(tmp_path / "ecosystem_config_v7.json", {"SugarwoodsCoop": old})
    generator = object.__new__(EcoGen)
    generator.config = SimpleNamespace(catalog_paths=(str(tmp_path / "ecosystem_config_v*.json"),))
    live = {"Live": {**old, "name": "Live"}}
    assert list(generator._prior(live)) == ["SugarwoodsCoop", "Live"]

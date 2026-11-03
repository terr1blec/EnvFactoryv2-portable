"""EcoGen binding: direct creation, registry-derived resume, and safe merges."""

import json
import logging
import random
import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen.eco_gen import EcoGen, EcoGenConfig, EcoGenContext
from src.gen.eco_gen.registry import load_ecosystems, save_ecosystems
from src.gen.env_gen.library import settle_commit


def spec(name, *members):
    return dict(name=name, description="A concrete workplace.", keywords=["workplace"],
                environments={env: f"Owns {env} operations" for env in members})


@pytest.fixture
def gen(tmp_path):
    g = EcoGen.__new__(EcoGen)
    g.config = EcoGenConfig(
        ecosystem_config_path=tmp_path / "ecosystems.json",
        environment_config_path=tmp_path / "environments.json",
        sketch_folder=tmp_path / "envs/sketches", log_folder=tmp_path / "logs",
    )
    g.logger = SimpleNamespace(logger=logging.getLogger("test-binding"))
    g.config.environment_config_path.write_text(json.dumps({name: {} for name in ("EnvA", "NewDesk", "OtherDesk")}))
    g._admit = lambda: (["EnvA", "NewDesk", "OtherDesk"], {})
    g.match = AsyncMock(return_value={"matches": [], "reason": "No shared setting"})
    g.plan_bindings = AsyncMock(return_value=[spec("NewWorld", "NewDesk")])
    async def operation(method, *args):
        return await method(EcoGenContext("test"), *args)
    g._operation = operation
    g._catalog = lambda names: json.dumps(names)
    return g


@pytest.mark.asyncio
async def test_unmatched_environment_immediately_creates_a_setting(gen):
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})
    report = await gen.bind(["NewDesk"])
    assert report["bindings"]["NewDesk"] == ["NewWorld"]
    assert report["created"] == ["NewWorld"] and report["unbound"] == []
    assert not (gen.config.ecosystem_config_path.parent / "pending.json").exists()


@pytest.mark.asyncio
async def test_matching_can_bind_multiple_ecosystems_without_creating(gen):
    save_ecosystems(gen.config.ecosystem_config_path, {
        "Campus": spec("Campus", "EnvA"), "Media": spec("Media", "OtherDesk"),
    })
    gen.match.return_value = {"matches": [spec("Campus", "EnvA", "NewDesk"),
                                         spec("Media", "OtherDesk", "NewDesk")], "reason": "Fits both"}
    report = await gen.bind(["NewDesk"])
    assert report["bindings"]["NewDesk"] == ["Campus", "Media"]
    gen.plan_bindings.assert_not_awaited()


@pytest.mark.asyncio
async def test_restart_skips_existing_bindings_without_a_queue(gen):
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA", "NewDesk", "OtherDesk")})
    report = await gen.bind()
    assert all(report["bindings"].values())
    gen.match.assert_not_awaited()
    gen.plan_bindings.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("description_changed", [False, True])
async def test_matching_preserves_concurrent_members(gen, description_changed):
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})
    concurrent = spec("Campus", "EnvA", "OtherDesk")
    if description_changed:
        concurrent.update(description="Campus including the newly bound department.", keywords=["campus", "department"])
    async def match(*_):
        save_ecosystems(gen.config.ecosystem_config_path, {"Campus": concurrent})
        return {"matches": [spec("Campus", "EnvA", "NewDesk")], "reason": "Fits"}
    gen.match.side_effect = match
    await gen.bind(["NewDesk"])
    latest = load_ecosystems(gen.config.ecosystem_config_path)["Campus"]
    assert set(latest["environments"]) == {
        "EnvA", "NewDesk", "OtherDesk"}
    assert latest["description"] == concurrent["description"] and latest["keywords"] == concurrent["keywords"]
    gen.plan_bindings.assert_not_awaited()


@pytest.mark.asyncio
async def test_concurrent_capacity_change_creates_a_new_setting(gen):
    gen.config.max_ecosystem_envs = 2
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})
    async def match(*_):
        save_ecosystems(gen.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA", "OtherDesk")})
        return {"matches": [spec("Campus", "EnvA", "NewDesk")], "reason": "Fits"}
    gen.match.side_effect = match
    report = await gen.bind(["NewDesk"])
    assert report["bindings"]["NewDesk"] == ["NewWorld"]
    assert set(load_ecosystems(gen.config.ecosystem_config_path)["Campus"]["environments"]) == {"EnvA", "OtherDesk"}


@pytest.mark.asyncio
async def test_batch_creation_covers_all_unbound_and_may_reuse_old_members(gen):
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})
    gen.plan_bindings.return_value = [spec("Partner", "EnvA", "NewDesk", "OtherDesk")]
    report = await gen.bind()
    assert report["unbound"] == []
    assert report["bindings"]["EnvA"] == ["Campus", "Partner"]
    gen.match.assert_awaited()


@pytest.mark.asyncio
async def test_failed_matching_is_reported_and_retried_on_the_next_binding_run(gen):
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})
    gen.match.side_effect = RuntimeError("provider down")
    with pytest.raises(RuntimeError, match="provider down"):
        await gen.bind(["NewDesk"])
    report = json.loads(next(gen.config.log_folder.glob("bindings_*.json")).read_text())
    assert "provider down" in report["error"]
    gen.match.side_effect = None
    report = await gen.bind(["NewDesk"])
    assert report["bindings"]["NewDesk"] == ["NewWorld"]


@pytest.mark.asyncio
async def test_admission_errors_are_returned_and_explicit_unavailable_names_fail(gen):
    gen._admit = lambda: (["EnvA"], {"Broken": "missing schema"})
    gen.plan_bindings.return_value = [spec("Campus", "EnvA")]
    assert (await gen.bind())["admission_errors"] == {"Broken": "missing schema"}
    with pytest.raises(ValueError, match="unavailable"):
        await gen.bind(["Broken"])


@pytest.mark.asyncio
async def test_real_binding_validation_rejects_dropped_names_or_new_capabilities(gen):
    gen.bind_agent = SimpleNamespace(name="Bind")
    gen._run_stage = AsyncMock(return_value={"ecosystem_batch": {"ecosystems": [spec("New", "NewDesk")]}})
    with pytest.raises(AssertionError, match="Account for every"):
        await EcoGen.plan_bindings.__wrapped__(gen, EcoGenContext("test"),
            {"NewDesk": "missing", "OtherDesk": "missing"}, {}, ["NewDesk", "OtherDesk"])
    gen._run_stage.return_value = {"ecosystem_batch": {"ecosystems": [spec("New", "NewDesk", "Unknown")]}}
    with pytest.raises(AssertionError, match="Only available"):
        await EcoGen.plan_bindings.__wrapped__(gen, EcoGenContext("test"), {"NewDesk": "missing"}, {}, ["NewDesk"])


@pytest.mark.asyncio
async def test_real_match_validation_keeps_old_roles_and_rejects_duplicates(gen):
    gen.match_agent = SimpleNamespace(name="Match")
    gen._run_stage = AsyncMock()
    registry = {"Campus": spec("Campus", "EnvA")}
    for matches, message in [([spec("Campus", "NewDesk")], "Keep old members"),
        ([spec("Unknown", "NewDesk")], "supplied ecosystem"),
        ([spec("Campus", "EnvA", "NewDesk")] * 2, "only once")]:
        gen._run_stage.return_value = {"match": {"matches": matches, "reason": "Fits"}}
        with pytest.raises(AssertionError, match=message):
            await EcoGen.match.__wrapped__(gen, EcoGenContext("test"), "NewDesk", registry)


@pytest.mark.asyncio
async def test_design_receives_guidance_and_enforces_requested_name(gen):
    gen.config.ecosystem_guidance = "A regional hospital."
    gen.design_agent = SimpleNamespace(name="Design")
    async def stage(*args, build_prompt, **kwargs):
        assert "regional hospital" in build_prompt()
        return {"ecosystem": spec("WrongName", "NewDesk")}
    gen._run_stage = stage
    with pytest.raises(AssertionError, match="requested ecosystem name"):
        await EcoGen.design.__wrapped__(gen, EcoGenContext("test"), {}, [], "Hospital")


def test_selection_respects_schedule_explicit_name_and_isolation():
    registry = {"One": spec("One", "EnvA"), "Two": spec("Two", "EnvB")}
    chosen, target = EcoGen.select(registry, ["EnvA", "EnvB"], max_envs=16,
                                  name=None, counts={"EnvA": 2}, rng=random.Random(30))
    assert chosen["name"] == "Two" and target == "EnvB"
    chosen["environments"]["Another"] = "local edit"
    assert "Another" not in registry["Two"]["environments"]
    chosen, _ = EcoGen.select(registry, ["EnvA", "EnvB"], max_envs=16,
                              name="One", counts={"EnvA": 2}, rng=random.Random(30))
    assert chosen["name"] == "One"


@pytest.mark.asyncio
async def test_uncontended_match_persists_description_and_keywords(gen):
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})
    updated = spec("Campus", "EnvA", "NewDesk")
    updated.update(description="Campus including its payroll office.", keywords=["campus", "payroll"])
    gen.match.return_value = {"matches": [updated], "reason": "Fits"}
    await gen.bind(["NewDesk"])
    assert load_ecosystems(gen.config.ecosystem_config_path)["Campus"] == updated


@pytest.mark.asyncio
@pytest.mark.parametrize("cancellations", [1, 3])
async def test_cancellation_does_not_return_before_started_commit_finishes(cancellations):
    started, release = threading.Event(), threading.Event()
    commits = []
    def persist():
        started.set()
        assert release.wait(5)
        commits.append("finished")
    task = asyncio.create_task(settle_commit(persist))
    assert await asyncio.to_thread(started.wait, 5)
    try:
        for _ in range(cancellations):
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert commits == ["finished"]


@pytest.mark.asyncio
async def test_read_sketch_uses_operation_config_directory(tmp_path):
    from agents.tool_context import ToolContext
    from src.utils.agent_tools import read_sketch
    folder = tmp_path / "sketches"
    folder.mkdir()
    (folder / "Desk.json").write_text(json.dumps({"name": "Desk", "description": "Custom library ownership."}))
    config = EcoGenConfig(sketch_folder=folder)
    arguments = json.dumps({"sketch_names": ["Desk"]})
    context = ToolContext(context=EcoGenContext("test", config), tool_name="read_sketch",
                          tool_call_id="1", tool_arguments=arguments)
    result = await read_sketch.on_invoke_tool(context, arguments)
    assert "Custom library ownership" in result

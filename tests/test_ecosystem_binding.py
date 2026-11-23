"""Ecosystem registries, selection, binding, and concurrency-safe merges."""

import hashlib
import json
import logging
import random
import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen.artifacts import report_root
from src.gen.eco_gen import EcoGen, EcoGenConfig, EcoGenContext
from src.gen.eco_gen.registry import load_ecosystems, save_ecosystems, usable_ecosystems, validate_ecosystem
from src.gen.env_gen.library import settle_commit
from src.utils.decorator import ModelOutputValidationError
from src.utils.hashing import sha256_json


from src.gen.eco_gen.registry import handoff_fingerprint


def spec(name, *members):
    return dict(name=name, description="A concrete workplace.", keywords=["workplace"],
                environments={env: f"Owns {env} operations" for env in members})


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
        validate_ecosystem({**spec("Requests", "A", "B"), field: value})


def test_missing_registry_save_and_load_with_overlap(tmp_path):
    path = tmp_path / "nested" / "ecosystems.json"
    assert load_ecosystems(path) == {}
    save_ecosystems(path, {"Requests": spec("Requests", "A", "B"), "Notices": spec("Notices", "B", "C")})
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
    save_ecosystems(path, {"Requests": spec("Requests", "A", "B")})
    original = path.read_bytes()

    def fail(*_):
        raise OSError("disk failure")

    monkeypatch.setattr("src.gen.eco_gen.registry.os.replace", fail)
    with pytest.raises(OSError):
        save_ecosystems(path, {"Requests": spec("Requests", "A", "B"), "Notices": spec("Notices", "B", "C")})
    assert path.read_bytes() == original
    assert not list(tmp_path.glob(".ecosystems.json.*"))


@pytest.mark.parametrize("initial_time", [None, "2026-07-20T09:00:00-05:00"])
def test_ecosystem_facts_and_initial_time_round_trip(tmp_path, initial_time):
    path = tmp_path / "ecosystems.json"
    original = {**spec("Fair", "Gate", "Stalls"),
                "facts": "Clearwater, Iowa; America/Chicago; July 20-26, 2026; USD",
                "initial_time": "2026-07-20T09:00:00-05:00"}
    if initial_time is None:
        original.pop("initial_time")
    save_ecosystems(path, {"Fair": original})
    saved = load_ecosystems(path)["Fair"]
    assert saved == original
    assert "facts" not in validate_ecosystem(spec("Plain", "Gate"))


@pytest.mark.parametrize("version", [None, 2, 3])
def test_old_handoff_receipt_requires_revalidation_under_current_protocol(version):
    entry = spec("Requests", "A", "B")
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


@pytest.mark.asyncio
async def test_failed_matching_is_reported_and_retried_on_the_next_binding_run(gen):
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})
    gen.match.side_effect = RuntimeError("provider down")
    with pytest.raises(RuntimeError, match="provider down"):
        await gen.bind(["NewDesk"])
    report = json.loads(next(report_root(gen.config).rglob("bindings.json")).read_text())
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
async def test_binding_rejects_unvalidated_wire_contract_before_publishing(gen):
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": spec("Campus", "EnvA")})
    before = gen.config.ecosystem_config_path.read_bytes()
    proposed = {**spec("NewWorld", "EnvA", "NewDesk"), "handoffs": [{
        "producer": "EnvA", "recipient": "NewDesk", "produce_tool": "emit", "receive_tool": "receive",
        "payload_path": [], "payload": {"id": "R1"}}]}
    gen.bind_agent = SimpleNamespace(name="Bind")
    gen._run_stage = AsyncMock(return_value={"ecosystem_batch": {"ecosystems": [proposed]}})
    gen.plan_bindings = EcoGen.plan_bindings.__wrapped__.__get__(gen)
    with pytest.raises(AssertionError, match="Binding cannot create unvalidated handoff contracts"):
        await gen.bind(["NewDesk"])
    assert gen.config.ecosystem_config_path.read_bytes() == before


@pytest.mark.asyncio
@pytest.mark.parametrize("member_time", ["2026-07-20T14:00:00Z", "2025-01-01T00:00:00Z"])
async def test_new_binding_cannot_invent_a_shared_opening_time(gen, monkeypatch, member_time):
    gen.bind_agent = SimpleNamespace(name="Bind")
    proposed = {**spec("NewWorld", "EnvA", "NewDesk"), "initial_time": "2026-07-20T09:00:00-05:00"}
    gen._run_stage = AsyncMock(return_value={"ecosystem_batch": {"ecosystems": [proposed]}})
    closed = []
    monkeypatch.setattr("src.gen.eco_gen.ToolManager", lambda *_: SimpleNamespace(
        default_world=lambda name: {"current_time": member_time if name == "EnvA" else proposed["initial_time"]},
        shutdown=lambda: closed.append(True)))
    call = EcoGen.plan_bindings.__wrapped__(gen, EcoGenContext("test"),
        {"NewDesk": "missing"}, {}, ["EnvA", "NewDesk"])
    if member_time.startswith("2025"):
        with pytest.raises(ModelOutputValidationError, match="EnvA default current_time.*does not match"):
            await call
    else:
        assert (await call)[0]["initial_time"] == proposed["initial_time"]
    assert closed == [True]
    assert not gen.config.ecosystem_config_path.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("changed_setting", [{"facts": "Another institution"}, {"initial_time": "2027-01-01T00:00:00Z"}])
async def test_matching_rechecks_shared_setting_before_merging(gen, changed_setting):
    original = {**spec("Campus", "EnvA"), "facts": "Original institution"}
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": original})

    async def match(*_):
        save_ecosystems(gen.config.ecosystem_config_path, {"Campus": {**original, **changed_setting}})
        return {"matches": [{**original, "environments": spec("Campus", "EnvA", "NewDesk")["environments"]}],
                "reason": "Fits the original setting"}

    gen.match.side_effect = match
    report = await gen.bind(["NewDesk"])
    latest = load_ecosystems(gen.config.ecosystem_config_path)
    assert report["bindings"]["NewDesk"] == ["NewWorld"]
    assert latest["Campus"] == validate_ecosystem({**original, **changed_setting})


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
async def test_design_enforces_requested_name(gen):
    gen.design_agent = SimpleNamespace(name="Design")
    async def stage(*args, **kwargs):
        return {"ecosystem": {**spec("WrongName", "NewDesk"), "workflow": "NewDesk files the request."}}
    gen._run_stage = stage
    with pytest.raises(AssertionError, match="requested ecosystem name"):
        await EcoGen.design.__wrapped__(gen, EcoGenContext("test"), {}, [], "Hospital")


def test_selection_respects_explicit_name_and_isolation():
    registry = {"One": spec("One", "EnvA"), "Two": spec("Two", "EnvB")}
    chosen, target = EcoGen.select(registry, ["EnvA", "EnvB"], max_envs=16,
                                  name=None, rng=random.Random(30))
    assert target in chosen["environments"]
    chosen["environments"]["Another"] = "local edit"
    assert "Another" not in registry[chosen["name"]]["environments"]
    chosen, _ = EcoGen.select(registry, ["EnvA", "EnvB"], max_envs=16,
                              name="One", rng=random.Random(30))
    assert chosen["name"] == "One"


def test_selection_weights_ecosystems_by_current_size_even_with_shared_members():
    registry = {"Large": spec("Large", "EnvA", "EnvB"), "Small": spec("Small", "EnvA")}
    rng = random.Random(60030)

    def large_share():
        return sum(EcoGen.select(registry, ["EnvA", "EnvB"], max_envs=16,
                                 name=None, rng=rng)[0]["name"] == "Large"
                   for _ in range(6000)) / 6000

    assert 0.64 < large_share() < 0.69  # Two members versus one: probability 2/3.
    registry["Small"]["environments"]["EnvB"] = "Owns EnvB operations"
    assert 0.47 < large_share() < 0.53  # Updated membership takes effect on the next sample.


def test_fixed_ecosystem_samples_roles_uniformly():
    registry = {"One": spec("One", "EnvA", "EnvB")}
    rng = random.Random(60030)
    share = sum(EcoGen.select(registry, ["EnvA", "EnvB"], max_envs=16,
                               name="One", rng=rng)[1] == "EnvA"
                for _ in range(4000)) / 4000
    assert 0.47 < share < 0.53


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


ORIGINAL = {"id": "S-1-R1", "subject": "S-1", "revision": 1, "supersedes": None, "received_at": "2026-03-10T13:30:00Z"}


@pytest.mark.asyncio
@pytest.mark.parametrize("incoming, expected", [("Added", []), ("Intake", ["Maple"])])
async def test_binding_keeps_a_validated_handoff_ecosystem_usable(tmp_path, incoming, expected):
    paths = {name: tmp_path / f"{name}.py" for name in ("Intake", "Lab", "Added")}
    for name, path in paths.items():
        path.write_text(f"# {name}\n")
    registry = tmp_path / "environments.json"
    registry.write_text(json.dumps({name: {"path": str(path), "code_sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                                    for name, path in paths.items()}))
    generator = object.__new__(EcoGen)
    generator.config = SimpleNamespace(environment_config_path=registry, max_ecosystem_envs=16,
                                       ecosystem_config_path=tmp_path / "ecosystems.json")
    spec = {"name": "Maple", "description": "A co-op.", "keywords": ["maple"],
            "environments": {"Intake": "Exports", "Lab": "Imports"},
            "handoffs": [{"producer": "Intake", "recipient": "Lab", "produce_tool": "export",
                          "receive_tool": "import", "payload_path": [], "payload": ORIGINAL}]}
    spec["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(spec),
                                  "source_hashes": generator._library_hashes(spec["environments"])}
    # bind() used to drop this spec because it compared receipts against no source hashes
    assert list(generator._usable({"Maple": spec}, list(paths))) == ["Maple"]
    save_ecosystems(generator.config.ecosystem_config_path, {"Maple": spec})
    before = generator.config.ecosystem_config_path.read_bytes()
    proposed = {**spec, "environments": {**spec["environments"], "Added": "Owns added capabilities"}}
    generator.match = AsyncMock(return_value={"matches": [proposed], "reason": "Fits"})

    async def operation(method, *args):
        return await method(EcoGenContext("test"), *args)

    generator._operation = operation
    matched, _ = await generator._match_environment(incoming, list(paths))

    assert matched == expected
    assert generator.config.ecosystem_config_path.read_bytes() == before
    saved = load_ecosystems(generator.config.ecosystem_config_path)
    assert saved["Maple"] == spec
    assert list(generator._usable(saved, list(paths))) == ["Maple"]
    generator.match.assert_not_awaited()



@pytest.mark.asyncio
@pytest.mark.parametrize("actual", ["2026-07-20T14:00:00Z", "2025-01-01T09:00:00Z"])
async def test_reused_member_clock_is_checked_during_design_before_persistence(gen, monkeypatch, actual):
    gen.design_agent = SimpleNamespace(name="Design")
    proposed = {**spec("Campus", "EnvA", "NewDesk"),
                "facts": "Iowa; America/Chicago; summer 2026; USD", "initial_time": "2026-07-20T09:00:00-05:00",
                "workflow": "## Workflow\nAn operator reads the record in EnvA and brings its reference to NewDesk.\n"
                            "## Member cooperation\nEnvA identifies the record. NewDesk files its decision against it.\n"
                            "## Observable outcomes\nThe operator can read the filed decision in NewDesk."}
    gen._run_stage = AsyncMock(return_value={"ecosystem": proposed})
    monkeypatch.setattr("src.gen.eco_gen.ToolManager", lambda *_: SimpleNamespace(
        default_world=lambda _: {"current_time": actual}, shutdown=lambda: None))
    call = EcoGen.design.__wrapped__(gen, EcoGenContext("test"), {}, ["EnvA"])
    if actual.startswith("2025"):
        with pytest.raises(ModelOutputValidationError, match="EnvA default current_time.*2025.*2026"):
            await call
    else:
        assert (await call)["initial_time"] == proposed["initial_time"]
    assert not gen.config.ecosystem_config_path.exists()


@pytest.mark.asyncio
async def test_incoming_member_with_wrong_clock_is_not_matched_into_timed_ecosystem(gen, monkeypatch):
    old = {**spec("Campus", "EnvA"), "initial_time": "2026-07-20T09:00:00-05:00"}
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": old})
    monkeypatch.setattr("src.gen.eco_gen.ToolManager", lambda *_: SimpleNamespace(
        default_world=lambda _: {"current_time": "2025-01-01T00:00:00Z"}, shutdown=lambda: None))
    assert (await gen._match_environment("NewDesk", ["EnvA", "NewDesk"]))[0] == []
    gen.match.assert_not_awaited()
    assert load_ecosystems(gen.config.ecosystem_config_path)["Campus"] == old


@pytest.mark.parametrize("registered_hash", [None, "0" * 64])
def test_current_review_requires_disk_and_registry_source_identity(tmp_path, registered_hash):
    source = tmp_path / "Desk.py"
    source.write_bytes(b"# fixed reviewed source\n")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    entry = {"path": str(source), "code_sha256": digest}
    registry = tmp_path / "environments.json"
    registry.write_text(json.dumps({"Desk": entry}))
    generator = object.__new__(EcoGen)
    generator.config = SimpleNamespace(environment_config_path=registry, max_ecosystem_envs=16)
    current = {**spec("Office", "Desk"), "workflow": "Desk records a request."}
    current["workflow_grade"] = {"passed": True, "contract_hash": handoff_fingerprint(current),
                                 "source_hashes": {"Desk": digest}}
    assert generator._usable({"Office": current}, ["Desk"])
    entry["code_sha256"] = registered_hash
    registry.write_text(json.dumps({"Desk": entry}))
    assert generator._library_hashes(["Desk"]) == {}
    assert generator._usable({"Office": current}, ["Desk"]) == {}

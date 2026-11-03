"""Offline optional extensions preserve the saved core and resume through normal builds."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock
import json

import pytest

import src.gen.eco_gen as module
from src.gen.eco_gen import EcoGen, EcoGenContext
from src.gen.eco_gen.registry import handoff_fingerprint, load_ecosystems, save_ecosystems
from tests.test_ecosystem_development import builds, gen


@pytest.fixture
def saved(gen, monkeypatch):
    old = {
        "name": "Campus", "description": "A campus exchanges enrollment decisions.",
        "keywords": ["campus"], "facts": "Iowa; America/Chicago; summer 2026; USD",
        "initial_time": "2026-07-20T14:00:00+00:00",
        "environments": {"Existing": "Owns enrollment.", "Peer": "Owns decisions."},
        "handoffs": [{"producer": "Existing", "recipient": "Peer", "produce_tool": "export_record",
                      "receive_tool": "import_record", "payload_path": [], "payload": {"id": "E1", "version": 1}}],
    }
    hashes = {"Existing": "a" * 64, "Peer": "b" * 64}
    old["handoff_validation"] = {"passed": True, "contract_hash": handoff_fingerprint(old), "source_hashes": hashes}
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": old})
    registry = gen.config.environment_config_path
    registry.write_text(json.dumps({"Existing": {"path": "old.py"}, "Peer": {"path": "peer.py"}}))
    (gen.config.sketch_folder / "Peer.json").write_text(json.dumps({"description": "Owns decisions."}))
    gen._admit = lambda: (["Existing", "Peer"], {})
    gen.design_agent = SimpleNamespace(name="Design")
    gen._run_stage = AsyncMock(return_value={"ecosystem": old})
    monkeypatch.setattr(module, "ToolManager", lambda *_: SimpleNamespace(
        servers=["Existing", "Peer"], shutdown=lambda: None,
        default_world=lambda _: {"current_time": old["initial_time"]},
        filter_tools=lambda names: [{"function": {"name": tool}} for tool in (
            "existing_export_record", "peer_import_record", "existing_receive_result")],
    ))

    async def operation(method, *args, **kwargs):
        assert method == gen.design
        return await EcoGen.design.__wrapped__(gen, EcoGenContext("extension", gen.config), *args, **kwargs)

    gen._operation = operation
    return old


def extension(old):
    proposed = deepcopy(old)
    proposed.pop("handoff_validation", None)
    proposed["environments"]["New"] = "Owns the downstream review and sends its result."
    proposed["facts"] += "\n\nReview results use the enrollment business ID."
    proposed["handoffs"].append({
        "producer": "New", "recipient": "Existing", "produce_tool": "export_result",
        "receive_tool": "receive_result", "payload_path": ["result"],
        "payload": {"id": "E1", "decision": "APPROVED"},
    })
    return proposed


@pytest.mark.asyncio
async def test_enabled_flag_keeps_new_ecosystem_design_when_name_is_unsaved(gen):
    gen.config.enable_envs_extension = True
    proposed = {
        "name": "Fresh", "description": "A new campus service.", "keywords": ["campus"],
        "facts": "Iowa; America/Chicago; summer 2026; USD", "initial_time": "2026-07-20T14:00:00+00:00",
        "environments": {"New": "Owns new requests."},
    }
    gen.design_agent = SimpleNamespace(name="Design")
    gen._run_stage = AsyncMock(return_value={"ecosystem": proposed})

    async def operation(method, *args):
        return await EcoGen.design.__wrapped__(gen, EcoGenContext("fresh"), *args)

    gen._operation = operation
    gen.build_environments = AsyncMock()
    assert await gen.gen(name="Fresh") == proposed
    assert load_ecosystems(gen.config.ecosystem_config_path)["Fresh"] == proposed


@pytest.mark.asyncio
async def test_operation_forwards_saved_brief_and_closes_design_session(gen, saved):
    closed = []
    gen.context_manager = SimpleNamespace(close_session=closed.append)
    gen.dump_log = AsyncMock()
    design = EcoGen.design.__wrapped__.__get__(gen)
    assert await EcoGen._operation(
        gen, design, {"Campus": saved}, ["Existing", "Peer"], "Campus", [], existing=saved) == saved
    assert len(closed) == 1
    gen.dump_log.assert_awaited_once_with(closed[0], "design")


@pytest.mark.asyncio
async def test_declined_extension_keeps_saved_contract_and_receipt(gen, saved):
    before = gen.config.ecosystem_config_path.read_bytes()
    # Models cannot replace a controller receipt, even when declining the extension.
    output = deepcopy(saved)
    output["handoff_validation"]["source_hashes"] = {}
    gen._run_stage.return_value = {"ecosystem": output}
    gen.build_environments = AsyncMock()
    assert await gen.gen(name="Campus") == saved
    assert gen.config.ecosystem_config_path.read_bytes() == before
    gen.build_environments.assert_awaited_once_with(saved)


@pytest.mark.asyncio
async def test_extension_saves_before_build_and_revalidates_all_handoffs(gen, saved, monkeypatch):
    proposed = extension(saved)
    gen._run_stage.return_value = {"ecosystem": proposed}
    calls = builds(gen, monkeypatch, ["New"])
    design = gen._operation
    audits = []

    async def operation(method, *args, **kwargs):
        if method == gen.design:
            return await design(method, *args, **kwargs)
        assert method == gen.audit_handoffs
        brief, _ = args
        persisted = load_ecosystems(gen.config.ecosystem_config_path)["Campus"]
        assert persisted["environments"] == proposed["environments"]
        assert persisted["handoff_validation"]["passed"] is False
        audits.append(brief["handoffs"])
        return {"checks": [{"passed": True}], "ledger": [],
                "source_hashes": {**saved["handoff_validation"]["source_hashes"], "New": "c" * 64}}

    gen._operation = operation
    assert await gen.gen(name="Campus") == proposed
    assert len(calls) == 1 and calls[0].expected_name == "New"
    assert calls[0].expected_initial_time == saved["initial_time"]
    assert calls[0].handoff_contracts == (proposed["handoffs"][-1],)
    assert saved["facts"] in calls[0].environment_guidance
    assert audits == [proposed["handoffs"]]
    persisted = load_ecosystems(gen.config.ecosystem_config_path)["Campus"]
    assert persisted["handoff_validation"]["passed"] is True
    assert persisted["handoff_validation"]["contract_hash"] == handoff_fingerprint(proposed)
    assert persisted["handoff_validation"]["contract_hash"] != saved["handoff_validation"]["contract_hash"]


@pytest.mark.asyncio
async def test_failed_extension_remains_resumable_without_design(gen, saved, monkeypatch):
    gen._run_stage.return_value = {"ecosystem": extension(saved)}
    calls = builds(gen, monkeypatch, [None, None])
    with pytest.raises(RuntimeError, match="after retries"):
        await gen.gen(name="Campus")
    assert len(calls) == 2
    pending = load_ecosystems(gen.config.ecosystem_config_path)["Campus"]
    assert "New" in pending["environments"] and pending["handoff_validation"]["passed"] is False
    gen.config.enable_envs_extension = False
    gen.build_environments = AsyncMock()
    assert await gen.gen(name="Campus") == pending
    assert gen._run_stage.await_count == 1
    gen.build_environments.assert_awaited_once_with(pending)


@pytest.mark.asyncio
@pytest.mark.parametrize("change, message", [
    ("name", "saved ecosystem name"), ("role", "member and responsibility"),
    ("facts", "facts verbatim"), ("clock", "initial_time unchanged"),
    ("wire", "handoff unchanged"), ("wire_type", "handoff unchanged"),
    ("disconnected", "one connected workflow"), ("invented_tool", "does not expose"),
    ("member_cap", "exceeds member cap"),
])
async def test_invalid_extensions_never_change_the_saved_registry(gen, saved, change, message):
    proposed = extension(saved)
    if change == "name":
        proposed["name"] = "Other"
    elif change == "role":
        proposed["environments"]["Existing"] = "Changed ownership."
    elif change == "facts":
        proposed["facts"] = "New city; Europe/Paris; 2027; EUR"
    elif change == "clock":
        proposed["initial_time"] = "2027-01-01T00:00:00+00:00"
    elif change == "wire":
        proposed["handoffs"][0]["payload_path"] = ["rewritten"]
    elif change == "wire_type":
        proposed["handoffs"][0]["payload"]["version"] = True
    elif change == "disconnected":
        proposed["handoffs"].pop()
    elif change == "invented_tool":
        proposed["handoffs"][-1]["receive_tool"] = "invented_receiver"
    else:
        gen.config.max_ecosystem_envs = 2
    before = gen.config.ecosystem_config_path.read_bytes()
    gen._run_stage.return_value = {"ecosystem": proposed}
    with pytest.raises(AssertionError, match=message):
        await gen.gen(name="Campus")
    assert gen.config.ecosystem_config_path.read_bytes() == before


@pytest.mark.asyncio
async def test_extension_keeps_its_own_pending_members_but_refuses_other_reservations(gen, saved):
    pending = {**saved, "environments": {**saved["environments"], "Pending": "Owns pending work."}}
    pending.pop("handoff_validation")
    proposed = extension(pending)
    gen._run_stage.return_value = {"ecosystem": proposed}
    result = await EcoGen.design.__wrapped__(
        gen, EcoGenContext("design"), {"Campus": pending}, ["Existing", "Peer"],
        "Campus", ["Pending"], existing=pending)
    assert "Pending" in result["environments"]
    with pytest.raises(AssertionError, match="unavailable or reserved"):
        await EcoGen.design.__wrapped__(
            gen, EcoGenContext("design"), {"Campus": pending}, ["Existing", "Peer"],
            "Campus", ["Pending", "New"], existing=pending)


@pytest.mark.asyncio
async def test_stale_extension_and_concurrent_member_reservation_are_rejected(gen, saved):
    changed = deepcopy(saved)
    changed["description"] = "Updated by another designer."
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": changed})
    with pytest.raises(RuntimeError, match="changed during extension"):
        await gen._save_extension(saved, extension(saved))
    assert load_ecosystems(gen.config.ecosystem_config_path)["Campus"] == changed
    other = {"name": "Other", "description": "Another setting.", "keywords": ["other"],
             "environments": {"new": "Reserved by another setting."}}
    save_ecosystems(gen.config.ecosystem_config_path, {"Campus": saved, "Other": other})
    with pytest.raises(ValueError, match="reserved by another ecosystem"):
        await gen._save_extension(saved, extension(saved))
    assert load_ecosystems(gen.config.ecosystem_config_path)["Campus"] == saved


@pytest.mark.asyncio
async def test_broken_existing_members_block_extension_before_model_work(gen, saved):
    gen._admit = lambda: (["Existing"], {"Peer": "Missing capability sketch"})
    with pytest.raises(RuntimeError, match="incompatible registered members"):
        await gen.gen(name="Campus")
    gen._run_stage.assert_not_awaited()




@pytest.mark.asyncio
@pytest.mark.parametrize("keys,path,accepted", [
    (["id", "version", "status"], [], True),
    (["id", "version"], [], False),
    (["id", "version", "status"], ["invented_envelope"], False),
])
async def test_reused_producer_wire_is_checked_before_construction(gen, saved, monkeypatch, keys, path, accepted):
    actual = {"id": "E1", "version": 1, "status": "SUBMITTED"}
    monkeypatch.setattr(module, "_admitted_ledger", lambda *_: ([{
        "tool_name": "existing_export_record", "outcome": "success", "arguments": {"id": "E1"},
        "result": json.dumps(actual),
    }], "a" * 64))
    proposed = extension(saved)
    proposed["handoffs"][-1] = {
        "producer": "Existing", "recipient": "New", "produce_tool": "export_record",
        "receive_tool": "import_record", "payload_path": path,
        "payload": {key: actual[key] for key in keys},
    }
    gen._run_stage.return_value = {"ecosystem": proposed}
    gen.build_environments = AsyncMock()
    before = gen.config.ecosystem_config_path.read_bytes()
    if accepted:
        assert await gen.gen(name="Campus") == proposed
        gen.build_environments.assert_awaited_once_with(proposed)
    else:
        from src.utils.decorator import ModelOutputValidationError
        with pytest.raises(ModelOutputValidationError, match="admitted producer evidence"):
            await gen.gen(name="Campus")
        assert gen.config.ecosystem_config_path.read_bytes() == before
        gen.build_environments.assert_not_awaited()

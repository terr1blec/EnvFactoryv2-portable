import asyncio
import json
from types import SimpleNamespace

import pytest

from src.gen.query_gen.compaction import (
    ReadOnlyWorldDossier,
    compact_session_tool_outputs,
    compact_tool_payload,
    get_turn_readonly_dossier,
)
from src.gen.query_gen.run import QueryGenConfig


class _FakeSession:
    def __init__(self, items):
        self._items = list(items)

    async def get_items(self):
        return list(self._items)

    async def clear_session(self):
        self._items.clear()

    async def add_items(self, items):
        self._items.extend(items)


def test_compact_tool_payload_preserves_keys_and_shrinks_verbose_records():
    big_records = [
        {
            "offer_id": f"DON-2026-00{i:02d}",
            "store_id": "NG-MADISON-03",
            "version": 1,
            "status": "SENT",
            "estimated_pounds": 545 + i,
            "contact_name": "Luis Ortega",
            "verbose_notes": "A" * 400,
            "audit_prose": "B" * 400,
        }
        for i in range(12)
    ]
    raw = json.dumps({"records": big_records, "ok": True})
    assert len(raw) > 9000

    compacted = compact_tool_payload(raw, max_chars=1200, max_rows=20)
    assert len(compacted) <= 1250
    assert '"_compacted":true' in compacted
    assert "DON-2026-0000" in compacted
    assert "NG-MADISON-03" in compacted
    assert "Luis Ortega" in compacted
    assert "545" in compacted
    assert "AAAA" not in compacted
    # Idempotent
    assert compact_tool_payload(compacted, max_chars=1200) == compacted


def test_readonly_dossier_records_only_pure_reads_and_invalidates_on_state_change():
    turn = SimpleNamespace()
    state_a = {"Env": {"items": {"1": {"status": "OPEN"}}}}
    state_b = {"Env": {"items": {"1": {"status": "CLOSED"}}}}

    dossier = get_turn_readonly_dossier(turn, state_a)
    assert dossier.record_if_readonly("env_list", {}, json.dumps({"items": [{"id": "1", "status": "OPEN"}]}), state_changed=False) is True
    assert dossier.record_if_readonly("env_write", {"id": "1"}, json.dumps({"ok": True}), state_changed=True) is False
    assert dossier.record_if_readonly("env_get", {"id": "999"}, json.dumps({"error": {"code": "NOT_FOUND"}}), state_changed=False) is False

    rendered = dossier.render_for_prompt()
    assert "env_list({})" in rendered
    assert "env_write" not in rendered
    assert "NOT_FOUND" not in rendered

    # Same opening state reuses same dossier
    assert get_turn_readonly_dossier(turn, state_a) is dossier
    # Changed opening state invalidates dossier
    dossier_b = get_turn_readonly_dossier(turn, state_b)
    assert dossier_b is not dossier
    assert dossier_b.render_for_prompt() == ""


def test_compact_session_tool_outputs_keeps_recent_verbatim_and_compacts_older():
    big_old = json.dumps({
        "records": [
            {"offer_id": f"OFF-{i}", "status": "SENT", "estimated_pounds": 100 + i, "notes": "X" * 300}
            for i in range(10)
        ]
    })
    big_recent = json.dumps({
        "records": [
            {"offer_id": "RECENT-1", "status": "DRAFT", "notes": "Y" * 1500}
        ]
    })
    session = _FakeSession([
        {"role": "user", "content": "Solve this task"},
        {"type": "function_call_output", "call_id": "c1", "output": big_old},
        {"type": "function_call_output", "call_id": "c2", "output": big_old},
        {"type": "function_call_output", "call_id": "c3", "output": big_recent},
        {"type": "function_call_output", "call_id": "c4", "output": big_recent},
    ])

    count = asyncio.run(compact_session_tool_outputs(session, keep_recent_outputs=2, min_chars=1200))
    assert count == 2
    items = asyncio.run(session.get_items())
    # Older outputs compacted while preserving IDs
    assert len(items[1]["output"]) < len(big_old)
    assert "OFF-0" in items[1]["output"]
    assert '"_compacted":true' in items[1]["output"]
    # Recent outputs untouched verbatim
    assert items[3]["output"] == big_recent
    assert items[4]["output"] == big_recent
    # Idempotent second pass
    assert asyncio.run(compact_session_tool_outputs(session, keep_recent_outputs=2, min_chars=1200)) == 0


def test_propose_compaction_config_and_cli_flag():
    cfg = QueryGenConfig(enable_propose_compaction=True)
    assert cfg.enable_propose_compaction is True
    with pytest.raises(ValueError):
        QueryGenConfig(enable_propose_compaction="yes")  # type: ignore[arg-type]

    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("run_gen_mod2", Path("scripts/gen/run_gen.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    args = mod.parser().parse_args(["--ecosystem", "AirCapitalMRO", "--p1-propose-compaction"])
    assert args.p1_propose_compaction is True


def test_run_public_tool_loop_dossier_skips_post_mutation_reads():
    from src.gen.query_gen.execute import run_public_tool_loop

    class _FakeToolManager:
        def __init__(self):
            self.states = {}

        def resolve_server(self, tool_name):
            return "EnvA"

        def get_or_create_client(self, client_id, state):
            self.states[client_id] = json.loads(json.dumps(state))
            return client_id

        def get_config(self, client_id):
            return json.loads(json.dumps(self.states[client_id]))

        def close_client(self, client_id):
            return self.states.pop(client_id)

        def call_tool(self, client_id, name, arguments):
            if name == "read_before":
                return json.dumps({"status": self.states[client_id]["status"]})
            if name == "write_status":
                self.states[client_id]["status"] = "MUTATED"
                return json.dumps({"ok": True})
            if name == "read_after":
                return json.dumps({"status": self.states[client_id]["status"]})
            raise AssertionError(name)

    class _FakeGen:
        def __init__(self):
            self.tool_manager = _FakeToolManager()
            self.config = QueryGenConfig(max_plan_calls=5, max_interaction_steps=5, max_sdk_turns=5)
            self.template = SimpleNamespace(native_tool_calls=False, tool_parser=SimpleNamespace())
            self.logger = SimpleNamespace(
                reset_run=lambda *a, **kw: None,
                flush_run=lambda *a, **kw: None,
                logger=SimpleNamespace(info=lambda *a, **kw: None, warning=lambda *a, **kw: None),
            )
            self._session = _FakeSession([])
            self.context_manager = SimpleNamespace(get_session=lambda **kw: self._session)

        def _active_envs(self, context):
            return ["EnvA"]

        async def _run_agent(self, agent, *, call_tool, **kwargs):
            call_tool(SimpleNamespace(name="read_before", arguments={}))
            call_tool(SimpleNamespace(name="write_status", arguments={}))
            call_tool(SimpleNamespace(name="read_after", arguments={}))
            return SimpleNamespace(final_output="done")

        async def log(self, **kwargs):
            return {"reasoning_content": ""}

        def _handle_agent_output(self, trajectory, output, reasoning_content, call_tool, shown_result):
            trajectory.append({"role": "assistant", "content": output})
            return None, "assistant_final"

    init_state = {"EnvA": {"status": "OPEN"}}
    turn = SimpleNamespace(init_state=init_state)
    context = SimpleNamespace(id="ctx-1", current_turn=turn, assistant_tools=[])
    dossier = get_turn_readonly_dossier(turn, init_state)
    gen = _FakeGen()

    _, final_state, reason, _ = asyncio.run(
        run_public_tool_loop(gen, context, agent=SimpleNamespace(), prompt="hi", sub_id="p-1", readonly_dossier=dossier)
    )
    assert reason == "assistant_final"
    assert final_state["EnvA"]["status"] == "MUTATED"
    rendered = dossier.render_for_prompt()
    assert "read_before({})" in rendered
    assert "write_status" not in rendered
    assert "read_after" not in rendered


def test_compact_tool_payload_preserves_nested_envelope_keys():
    raw = json.dumps({
        "records": [
            {
                "is_current": True,
                "envelope": {
                    "record_id": f"TR-2026-000{i}",
                    "status": "SENT",
                    "pickup_date": f"2026-02-1{i}",
                    "estimated_pounds": 500 + i * 10,
                    "long_description": "Z" * 400,
                },
            }
            for i in range(4)
        ]
    })
    compacted = compact_tool_payload(raw, max_chars=900, max_rows=20)
    assert '"_compacted":true' in compacted
    assert "TR-2026-0000" in compacted
    assert "2026-02-10" in compacted
    assert "500" in compacted
    assert "ZZZZ" not in compacted


def test_auto_sync_uncovered_choices_handles_versioned_and_multirow_assertions():
    from src.gen.query_gen.propose import _auto_sync_uncovered_choices

    final_state = {
        "GearworksSupply": {
            "shipments": {
                "SH-2026-0311": [
                    {
                        "shipment_id": "SH-2026-0311",
                        "order_id": "PO-2026-0044",
                        "version": 1,
                        "supersedes_version": None,
                        "carrier": "Summit Haulage",
                        "unit": "each",
                    }
                ],
                "SH-2026-0312": [
                    {
                        "shipment_id": "SH-2026-0312",
                        "order_id": "PO-2026-0051",
                        "version": 1,
                        "supersedes_version": None,
                        "carrier": "Kestrel Freight",
                        "unit": "each",
                    }
                ],
            }
        }
    }
    evidence = {
        "shipments_check": {
            "binding": {
                "allowed_variation": "Exact shipments.",
                "assertions": [
                    {
                        "id": "gw_shipments",
                        "op": "rows_equal",
                        "scope": "GearworksSupply shipments for both orders",
                        "sources": [],
                        "fields": ["order_id"],
                        "expected": [
                            {"order_id": "PO-2026-0044"},
                            {"order_id": "PO-2026-0051"},
                        ],
                    }
                ],
            }
        }
    }
    choices = [
        {"field": "GearworksSupply.shipments.carrier", "record": "SH-2026-0311#v1"},
        {"field": "GearworksSupply.shipments.carrier", "record": "SH-2026-0312#v1"},
        {"field": "GearworksSupply.shipments.supersedes_version", "record": "SH-2026-0311#v1"},
    ]
    draft = SimpleNamespace(
        generated_id_fields=[],
        added_records=[
            {"env": "GearworksSupply", "collection": "shipments", "record_id": "SH-2026-0311#v1"},
            {"env": "GearworksSupply", "collection": "shipments", "record_id": "SH-2026-0312#v1"},
        ],
    )
    synced = _auto_sync_uncovered_choices(evidence, choices, final_state, draft)
    assert any("carrier(multi:2)" in s for s in synced)
    assert any("supersedes_version(unbound)" in s for s in synced)
    assertion = evidence["shipments_check"]["binding"]["assertions"][0]
    assert "carrier" in assertion["fields"]
    assert assertion["expected"] == [
        {"order_id": "PO-2026-0044", "carrier": "Summit Haulage"},
        {"order_id": "PO-2026-0051", "carrier": "Kestrel Freight"},
    ]
    assert "GearworksSupply.shipments.supersedes_version" in evidence["shipments_check"]["binding"]["unbound_fields"]


def test_auto_sync_does_not_widen_cross_env_mirror_scope_or_overwrite_wrong_record():
    from src.gen.grade_gen.bindings import undisposed_choices
    from src.gen.query_gen.propose import _auto_sync_uncovered_choices

    initial = {"GearworksSupply": {"shipments": {}}, "ApexLiftService": {"shipments": {}}}
    ship_1 = {
        "shipment_id": "SH-2026-0311",
        "order_id": "PO-2026-0044",
        "version": 1,
        "carrier": "Kestrel Freight",
        "quantity_shipped": 4,
    }
    ship_2 = {
        "shipment_id": "SH-2026-0312",
        "order_id": "PO-2026-0051",
        "version": 1,
        "carrier": "Kestrel Freight",
        "quantity_shipped": 2,
    }
    final = {
        "GearworksSupply": {"shipments": {"SH-2026-0311": [dict(ship_1)], "SH-2026-0312": [dict(ship_2)]}},
        "ApexLiftService": {"shipments": {"SH-2026-0311": [dict(ship_1)], "SH-2026-0312": [dict(ship_2)]}},
    }
    trajectory = [
        {"call_id": 0, "name": "gearworkssupply_export_shipment", "arguments": ship_1, "result": json.dumps(ship_1)},
        {"call_id": 1, "name": "gearworkssupply_export_shipment", "arguments": ship_2, "result": json.dumps(ship_2)},
        {"call_id": 2, "name": "apexliftservice_import_shipment", "arguments": ship_1, "result": json.dumps(ship_1)},
        {"call_id": 3, "name": "apexliftservice_import_shipment", "arguments": ship_2, "result": json.dumps(ship_2)},
    ]
    evidence = {
        "shipments_check": {
            "binding": {
                "allowed_variation": "Exact shipments.",
                "assertions": [
                    {
                        "id": "gw_shipments",
                        "op": "rows_equal",
                        "scope": "GearworksSupply shipments for PO-2026-0044 and PO-2026-0051",
                        "sources": [],
                        "fields": ["order_id", "carrier", "quantity_shipped", "shipment_id"],
                        "expected": [
                            {"order_id": "PO-2026-0044", "carrier": "Kestrel Freight", "quantity_shipped": 4, "shipment_id": "SH-2026-0311"},
                            {"order_id": "PO-2026-0051", "carrier": "Kestrel Freight", "quantity_shipped": 2, "shipment_id": "SH-2026-0312"},
                        ],
                    }
                ],
                "unbound_fields": {
                    "GearworksSupply.shipments.version": "Initial version.",
                    "ApexLiftService.shipments.version": "Initial version.",
                },
            }
        }
    }
    before = undisposed_choices(evidence, initial, final, trajectory)
    assert any(c["field"].startswith("ApexLiftService.shipments.") for c in before)

    draft = SimpleNamespace(generated_id_fields=[], added_records=[], mutations=[])
    synced = _auto_sync_uncovered_choices(evidence, before, final, draft)
    # Must NOT silently widen scope prose to silence cross-env undisposed choices.
    assert not any("mirror_scope" in s for s in synced)
    assert "ApexLiftService" not in evidence["shipments_check"]["binding"]["assertions"][0]["scope"]
    after = undisposed_choices(evidence, initial, final, trajectory)
    assert any(c["field"].startswith("ApexLiftService.shipments.") for c in after)



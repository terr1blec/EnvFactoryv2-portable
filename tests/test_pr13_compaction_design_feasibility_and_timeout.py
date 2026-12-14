import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from scripts.gen.run_gen import _resolve_batch_timeouts, recommended_batch_timeout
from src.gen.grade_gen.prompts import TRAJECTORY_CONTRACT
from src.gen.query_gen.compaction import (
    ReadOnlyWorldDossier, compact_session_tool_outputs, compact_tool_payload,
)
from src.gen.query_gen.design import render_opening_inventory, render_opening_schema_summary
from src.gen.query_gen.prompts import DESIGN_HARD_AGENT_PROMPT, PROPOSE_HARD_MODE_ADDENDUM


def test_session_compacts_only_after_threshold_and_preserves_recent_reads():
    raw = json.dumps({"orders": [{"id": "a", "notes": "a" * 2000}]})
    items = [{"role": "tool", "content": v} for v in ("small", raw, raw, raw)]
    session = AsyncMock()
    session.get_items.return_value = items
    threshold = sum(len(json.dumps(item)) for item in items) + 1

    def compact():
        return asyncio.run(compact_session_tool_outputs(
            session, keep_recent_outputs=2, min_chars=1200, trigger_total_chars=threshold,
        ))

    assert compact() == 0
    session.clear_session.assert_not_awaited()
    assert items[1]["content"] == raw
    items.append({"role": "user", "content": "continue"})
    assert compact() == 1
    session.add_items.assert_awaited_once_with(items)
    assert json.loads(items[1]["content"])["_compacted"] is True
    assert [item["content"] for item in items[2:4]] == [raw, raw]
    assert items[0]["content"] == "small"


def test_preview_is_bounded_json_and_names_omitted_sections():
    rows = [{"id": '"\\' * 200} for _ in range(30)]
    raw = json.dumps({"orders": rows, "work_package": rows})
    text = compact_tool_payload(raw, max_chars=300)
    summary = json.loads(text)
    assert len(text) <= 300
    assert summary["_compacted"] is True and "truncated_preview" in summary
    assert summary["_top_level_keys"] == ["orders", "work_package"]
    assert "Host history summary (not a tool limit)" in summary["_hint"]


def test_dossier_keeps_medium_reads_and_requires_live_verification():
    dossier = ReadOnlyWorldDossier("opening")
    raw = json.dumps({"notes": "q" * 2000})
    assert dossier.record_if_readonly("get_package", {}, raw, state_changed=False)
    prompt = dossier.render_for_prompt()
    assert raw in prompt
    assert "HOST PROMPT ABBREVIATIONS" in prompt
    assert "inaccessible_evidence solely from a compacted dossier summary without making a live read" in prompt


def test_inventory_renders_latest_version_as_flat_row():
    flat = {"Env": {"jobs": {"secret": {"status": "OPEN"}}}}
    versioned = {"Env": {"jobs": {"secret": [{"status": "CLOSED"}, {"status": "OPEN"}]}}}
    expected = json.dumps({"Env": {"collections": {"jobs": {
        "rows": 1, "facets": {"status": {"OPEN": 1}},
    }}, "omitted_collections": 0}}, indent=2)
    assert render_opening_inventory(flat) == render_opening_inventory(versioned) == expected


def test_schema_limits_and_aggregates_use_only_latest_numeric_values():
    rows = {
        "record-secret-a": [{"gallons": 100}, {"gallons": 12, "name": "value-secret", "unit_cost": True}],
        "record-secret-b": [{"gallons": 8, "serial": 6789, "budget_id": 4567}],
    }
    state = {"A": {"empty": [], "requests": rows, "extra": [{"cost": 2}]},
             "B": {"stock": {"secret": {"qty": 7}}}, "C": {"list": [{"balance": 0.1}, {"balance": 0.2}]}}
    lines = render_opening_schema_summary(state, max_collections_per_env=1, max_fields=3).splitlines()
    assert lines == [
        "- A.requests (2 rows): fields=[budget_id, gallons, name, +2 more]; gallons: sum=20 [8..12]",
        "- B.stock (1 rows): fields=[qty]; qty: sum=7 [7..7]",
        "- C.list (2 rows): fields=[balance]; balance: sum=0.3 [0.1..0.2]",
    ]


def test_hard_timeout_profile():
    assert recommended_batch_timeout("hard") == 4800.0
    args = SimpleNamespace(batch_timeout="auto", batch_soft_timeout=None, difficulty_tier="hard")
    assert _resolve_batch_timeouts(args) == (4800.0, 3900.0)


def test_generation_prompt_reminders():
    assert "crew logs" in DESIGN_HARD_AGENT_PROMPT and "aggregate totals" in DESIGN_HARD_AGENT_PROMPT
    assert "CORRECTION drafts" in PROPOSE_HARD_MODE_ADDENDUM
    assert "historical consumed initial ISSUE draft" in PROPOSE_HARD_MODE_ADDENDUM
    assert '"trajectory": true, observe MUST accept and inspect the ordered events' in TRAJECTORY_CONTRACT

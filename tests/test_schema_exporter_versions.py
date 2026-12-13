"""Schema exporter version isolation (v1, v2, v3) across save, qualification, and export."""
import asyncio
import logging
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.data import process_data
from src.data.task_bundle import save_task
from src.gen.grade_gen.evidence import (
    EVIDENCE_PROTOCOLS,
    LEGACY_EVIDENCE_PROTOCOL_VERSION,
    candidate_input_identity,
    qualification_problem,
)
from src.tools.schema_version import task_schema_exporter_version
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import render_tools
from src.utils.hashing import sha256_json, sha256_text

ENV = "WillowBendFarm"

WILLOW_SOURCE = '''from typing import TypedDict
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class HouseCount(TypedDict):
    house_id: str
    bird_count: int

class HouseSplit(TypedDict):
    house_id: str
    tons: float

class FarmState(BaseModel):
    current_time: str = Field(default="2026-07-01T09:00:00Z", description="Clock")
    placed: int = Field(default=0, ge=0, description="Placed birds")

DATABASE_SCHEMA = [FarmState]

class WillowBendFarm:
    def __init__(self, config: dict):
        self.config = FarmState(**config)

    @tool
    def record_chick_placement(self, house_counts: list[HouseCount], metadata: dict[str, object] | None = None) -> dict:
        """Record chick placements across poultry houses.

        Args:
            house_counts: Per-house bird placement counts.
            metadata: Optional free-form audit attributes.
        """
        total = sum(int(item["bird_count"]) for item in house_counts)
        self.config.placed += total
        return {"placed": self.config.placed}

    @tool
    def record_feed_receipt(self, house_splits: list[HouseSplit]) -> dict:
        """Record feed delivery tonnage across houses.

        Args:
            house_splits: Per-house feed tonnage splits.
        """
        return {"tons": round(sum(float(item["tons"]) for item in house_splits), 3)}

TOOL_CLASS = WillowBendFarm
'''


@pytest.fixture
def willow_manager(tmp_path):
    env_path = tmp_path / f"{ENV}.py"
    env_path.write_text(WILLOW_SOURCE, encoding="utf-8")
    manager = ToolManager(builtin_config_path="", check_determinism=False)
    assert manager.register_server(ENV, str(env_path))
    try:
        yield manager
    finally:
        manager.shutdown()


def _identity(manager, sample, exporter_version=1):
    turn = sample["scenarios"][0]["turns"][0]
    task = turn["best_task"]
    return candidate_input_identity(
        manager, opening=turn["init_state"], query=task["query"], spec=task["spec"],
        evidence=task["construction"].get("evidence") or {},
        tool_calls=task["construction"].get("tool_calls") or [],
        history="No previous conversation.", opening_time=turn["start_time"],
        active_envs=[ENV], exporter_version=exporter_version,
    )


def _legacy_sample(manager):
    opening = {ENV: manager.default_world(ENV)}
    spec = {
        "goal": "Record 20 chicks in HOUSE-1 and 2.5 tons of feed.",
        "rationale": "Apply both farm updates.",
        "levers": [],
        "checks": [{"id": "placed", "kind": "subgoal", "evidence_kind": "state",
                    "intent": "Record placement and feed", "mistake": "Skip placement"}],
    }
    tool_calls = [
        {"name": "willowbendfarm_record_chick_placement",
         "arguments": {"house_counts": [{"house_id": "HOUSE-1", "bird_count": 20}]}},
        {"name": "willowbendfarm_record_feed_receipt",
         "arguments": {"house_splits": [{"house_id": "HOUSE-1", "tons": 2.5}]}},
    ]
    grade_fcn = "def grade_fcn(trajectory, final_state, initial_state):\n    return 1.0, True, {}\n"
    identity = candidate_input_identity(
        manager, opening=opening, query="Record 20 chicks in HOUSE-1 and 2.5 tons of feed.",
        spec=spec, evidence={"placed": {}}, tool_calls=tool_calls,
        history="No previous conversation.", opening_time="2026-07-01T09:00:00Z",
        active_envs=[ENV], exporter_version=1,
    )
    grade_spec = {"checks": [{"id": "placed", "kind": "subgoal"}]}
    task = {
        "candidate_index": 0,
        "query": "Record 20 chicks in HOUSE-1 and 2.5 tons of feed.",
        "covered": ["phase_0"],
        "validity_status": "valid",
        "grade_trustworthy": True,
        "spec": spec,
        "grade_spec": grade_spec,
        "grade_fcn": grade_fcn,
        "reference": {
            "termination_reason": "assistant_final",
            "judge": {"decision": True},
            "grade_score": 1.0,
            "final_state": {ENV: {"current_time": "2026-07-01T09:00:00Z", "placed": 20}},
            "trajectory": [
                {"role": "user", "content": "Record 20 chicks in HOUSE-1 and 2.5 tons of feed."},
                {"role": "assistant", "content": "", "reasoning_content": "Recording.", "tools": tool_calls},
                {"role": "tool", "content": "", "tools": [
                    {"name": "willowbendfarm_record_chick_placement", "result": '{"placed": 20}'},
                    {"name": "willowbendfarm_record_feed_receipt", "result": '{"tons": 2.5}'},
                ]},
                {"role": "assistant", "content": "Recorded 20 chicks and 2.5 tons.", "reasoning_content": "Done.", "tools": []},
            ],
        },
        "construction": {
            "tool_calls": tool_calls,
            "evidence": {"placed": {}},
            "input_identity": identity,
        },
    }
    task["construction"]["qualification"] = {
        "status": "qualified",
        "grade_fcn_sha256": sha256_text(grade_fcn),
        "contract_sha256": sha256_json(spec),
        "grade_spec_sha256": sha256_json(grade_spec),
        "evidence_sha256": EVIDENCE_PROTOCOLS[LEGACY_EVIDENCE_PROTOCOL_VERSION](task),
        "input_sha256": identity["digest"],
    }
    return {
        "id": "legacy-willow",
        "status": "finalized",
        "outcome": "succeeded",
        "error": "",
        "envs": [ENV],
        "persona": "Farm clerk.",
        "scenarios": [{
            "narrative": "Morning farm intake.",
            "start_time": "2026-07-01T09:00:00Z",
            "end_time": "2026-07-01T09:00:00Z",
            "state": opening,
            "final_state": task["reference"]["final_state"],
            "phases": [{"id": "phase_0", "envs": [ENV], "status": "done", "skip_reason": "",
                        "event": {"description": "Chicks arrived.", "scheduled_at": "2026-07-01T09:00:00Z", "situation": ""}}],
            "turns": [{
                "phase": "phase_0",
                "start_time": "2026-07-01T09:00:00Z",
                "end_time": "2026-07-01T09:00:00Z",
                "init_state": opening,
                "final_state": task["reference"]["final_state"],
                "next_state": task["reference"]["final_state"],
                "tasks": [task],
                "best_task": task,
            }],
        }],
    }


def test_real_legacy_frozen_export_preserves_baseline_identity_and_receipt(tmp_path, monkeypatch, willow_manager):
    monkeypatch.setenv("TOOLAGENT_ROOT", str(tmp_path))
    sample = _legacy_sample(willow_manager)
    task = sample["scenarios"][0]["turns"][0]["best_task"]
    assert task_schema_exporter_version(task) == 1
    assert qualification_problem(task) is None
    assert _identity(willow_manager, sample) == task["construction"]["input_identity"]
    folder = tmp_path / "legacy-willow"
    save_task(sample, folder, willow_manager)
    saved = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    loaded = process_data.load_query_sample(folder)
    before = deepcopy(loaded)
    rows = process_data.convert_to_slime_format(loaded)
    assert len(rows) == 1
    assert rows[0]["metadata"]["schema_exporter_version"] == 1
    assert {call["name"] for call in rows[0]["label"]["ground_truth"]} == {
        "willowbendfarm_record_chick_placement", "willowbendfarm_record_feed_receipt",
    }
    assert loaded == before
    assert all(p.read_bytes() == content for p, content in saved.items())


def test_shared_manager_versions_are_isolated_across_v1_v2_v3(willow_manager):
    v3 = willow_manager.filter_tools([ENV])
    v2 = willow_manager.filter_tools([ENV], exporter_version=2)
    v1 = willow_manager.filter_tools([ENV], exporter_version=1)
    assert sha256_json(v1) != sha256_json(v2) != sha256_json(v3)
    assert willow_manager.filter_tools([ENV], exporter_version=3) == v3
    assert willow_manager.filter_tools([ENV], exporter_version=1) == v1

    v1_by_name = {t["function"]["name"]: t["function"]["parameters"] for t in v1}
    assert v1_by_name["willowbendfarm_record_chick_placement"]["properties"]["house_counts"]["items"] == {"type": "object"}

    v2_by_name = {t["function"]["name"]: t["function"]["parameters"] for t in v2}
    v3_by_name = {t["function"]["name"]: t["function"]["parameters"] for t in v3}
    for name, argument, field, kind in [
        ("record_chick_placement", "house_counts", "bird_count", "integer"),
        ("record_feed_receipt", "house_splits", "tons", "number"),
    ]:
        item = v2_by_name["willowbendfarm_" + name]["properties"][argument]["items"]
        assert item["properties"][field]["type"] == kind
        assert set(item["required"]) == {"house_id", field}
    assert v2_by_name["willowbendfarm_record_chick_placement"]["properties"]["metadata"]["additionalProperties"] == {"type": "object"}
    assert v3_by_name["willowbendfarm_record_chick_placement"]["properties"]["metadata"]["additionalProperties"] == {}
    assert '"bird_count"' in render_tools(v2, mode="md", exporter_version=2)
    assert "Parameters JSON Schema:" not in render_tools(v1, mode="md", exporter_version=1)


def test_new_identity_binds_exporter_independent_of_identity_path_version(willow_manager):
    sample = _legacy_sample(willow_manager)
    old = _identity(willow_manager, sample)
    current = _identity(willow_manager, sample, exporter_version=2)
    assert old["version"] == current["version"] == 2
    assert "schema_exporter_version" not in old["component_hashes"]
    assert current["component_hashes"]["schema_exporter_version"] == sha256_json(2)
    assert old["digest"] != current["digest"]


@pytest.mark.parametrize("version", [None, True, False, "2", 2.0, 0, 4, -1])
def test_invalid_versions_fail_closed(version, willow_manager):
    task = {"construction": {"schema_exporter_version": version}}
    with pytest.raises(ValueError):
        task_schema_exporter_version(task)
    with pytest.raises(ValueError):
        willow_manager.filter_tools([ENV], exporter_version=version)
    with pytest.raises(ValueError):
        _identity(willow_manager, _legacy_sample(willow_manager), exporter_version=version)
    assert qualification_problem(task) == "invalid_schema_exporter_version"
    sample = _legacy_sample(willow_manager)
    sample["scenarios"][0]["turns"][0]["best_task"]["construction"]["schema_exporter_version"] = version
    log = process_data.ExportLog()
    assert process_data.convert_to_slime_format(sample, tool_manager=willow_manager, log=log) == []
    assert log.excluded[0]["reason"] == "invalid_schema_exporter_version"


@pytest.mark.parametrize("fixed", [False, True])
def test_new_generated_candidates_stamp_current_before_proposal(monkeypatch, willow_manager, fixed):
    from src.gen.query_gen import design, execute, propose
    from src.gen.query_gen.query import Event, Phase, Scenario
    from src.gen.query_gen.run import QueryGen, QueryGenContext
    from tests.test_query_gen_construction import _design, _proposal

    context = QueryGenContext(config=None, id="version-test", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", state={ENV: {}},
        phases=[Phase(id="phase", envs=[ENV], event=Event(description="Start"))],
    )])
    gen = SimpleNamespace(
        config=SimpleNamespace(max_designs=1, max_repairs=0), tool_manager=willow_manager,
        logger=SimpleNamespace(logger=logging.getLogger("versions")),
        design_agent=SimpleNamespace(name="Design"), propose_agent=SimpleNamespace(name="Propose"),
    )

    async def proposal(_gen, _context, task, **kwargs):
        assert task.construction["schema_exporter_version"] == 3
        return _proposal()

    monkeypatch.setattr(design, "design", AsyncMock(return_value=_design()))
    monkeypatch.setattr(propose, "propose", proposal)
    monkeypatch.setattr(execute, "execute_plan", lambda *a: SimpleNamespace(termination_reason="assistant_final"))
    monkeypatch.setattr(execute, "crashed_call", lambda task: "")
    monkeypatch.setattr(execute, "underived_identifiers", lambda *a: [])
    monkeypatch.setattr(execute, "judge_candidate", AsyncMock(return_value={"accepted": True}))
    task = asyncio.run(QueryGen.construct_task(gen, context, spec=_design() if fixed else None))
    assert task_schema_exporter_version(task) == 3
    v1 = willow_manager.filter_tools([ENV], exporter_version=1)
    assert sha256_json(willow_manager.filter_tools([ENV], exporter_version=task_schema_exporter_version(task))) != sha256_json(v1)

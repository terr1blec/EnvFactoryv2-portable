import json

import pytest

from src.gen.lifecycle.runtime import LifecycleRuntime, replay_author_calls
from src.tools.tool_manager import ToolManager
from src.tools.world_author import WorldAuthor


FIXTURE = '''
from pydantic import BaseModel, Field
from src.utils.decorator import tool
class State(BaseModel):
    current_time: str = "2026-01-01T00:00:00Z"
    counters: dict[str, int] = Field(default_factory=lambda: {"records": 1})
    records: dict[str, dict] = Field(default_factory=lambda: {"1": {"id": "1", "owner": "owner-a", "source": ""}})
class Tiny:
    def __init__(self, config): self.config = State(**config)
    @tool
    def get_record(self, record_id: str):
        """Read one public record by id.

        Args:
            record_id: Public record identifier.
        """
        row = self.config.records.get(record_id)
        return {"record": row} if row else {"error": "not_found"}
TOOL_CLASS = Tiny
DATABASE_SCHEMA = [State]
AUTHORING_POLICY = {"seed": ["/records"], "advance": ["/records"], "protected": ["/current_time", "/counters"], "collections": {"/records": {"key": "id", "counter": "/counters/records"}}}
def validate_authoring(before, after, mode):
    for key, row in after.get("records", {}).items():
        if row.get("id") != key: raise ValueError("record key mismatch")
    if mode == "advance":
        for key, row in before["records"].items():
            if after["records"].get(key) != row: raise ValueError("committed history changed")
'''


def test_overlapping_ecosystem_scopes_are_isolated_and_replayable(tmp_path):
    path = tmp_path / "tiny_ecosystem.py"
    path.write_text(FIXTURE)
    manager = ToolManager(builtin_config_path="")
    for name in ("A", "B", "C"):
        assert manager.register_server(name, str(path))

    left = {name: manager.default_world(name) for name in ("A", "B")}
    right = {name: manager.default_world(name) for name in ("B", "C")}
    assert left["B"] == right["B"]
    left["B"]["records"]["1"]["source"] = "A:1"
    author = WorldAuthor(manager, left, ["A", "B"], "seed")
    edits = [{"env": "B", "op": "upsert", "path": "/records", "key": "2", "value": {"id": "2", "owner": "owner-a", "source": "A:1"}}]
    author.apply(edits)
    calls = [{"name": "author_apply_changes", "mode": "seed", "envs": ["A", "B"], "arguments": {"edits": edits}}]
    assert replay_author_calls(manager, {"A": left["A"], "B": left["B"]}, calls, mode="seed", envs=["A", "B"]) == author.state

    # The public read exposes the handoff reference without sharing mutable worlds.
    manager.get_or_create_client("B-left", author.state["B"])
    public = json.loads(manager.call_tool("B-left", "b_get_record", '{"record_id": "2"}'))
    manager.close_client("B-left")
    assert public["record"]["source"] == "A:1"
    assert "2" not in right["B"]["records"]

    runtime = LifecycleRuntime(manager)
    advanced = runtime.advance_clocks(right, "2026-01-02T00:00:00Z")
    assert advanced["B"]["current_time"] == advanced["C"]["current_time"]
    assert right["B"]["current_time"] == "2026-01-01T00:00:00Z"

    # A second overlapping scope is independently authorable and cannot mutate B1.
    author2 = WorldAuthor(manager, advanced, ["B"], "advance")
    edit2 = {"env": "B", "op": "upsert", "path": "/records", "key": "3", "value": {"id": "3", "owner": "owner-a", "source": "B:1"}}
    author2.apply([edit2])
    assert "3" not in author.state["B"]["records"]
    assert author2.state["B"]["records"]["3"]["owner"] == "owner-a"

    record = {"name": "author_apply_changes", "mode": "advance", "envs": ["B"],
              "arguments": {"edits": [edit2]}}
    assert replay_author_calls(manager, advanced, [record], mode="advance", envs=["B"]) == author2.state
    assert author2.state["B"]["records"]["1"] == advanced["B"]["records"]["1"]
    with pytest.raises(ValueError, match="not writable"):
        author2.apply([{**edit2, "env": "C"}])
    with pytest.raises(ValueError, match="committed history"):
        author2.apply([{"env": "B", "op": "replace", "path": "/records/1/owner", "value": "changed"}])

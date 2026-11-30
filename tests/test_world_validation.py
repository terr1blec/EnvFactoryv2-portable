from copy import deepcopy
import json
import pytest

from src.gen.world_validation import DiscoveryProbe, RelationContract, validate_world, WorldValidationError
from src.gen.lifecycle.runtime import LifecycleRuntime
from src.gen.scen_gen import ScenGenConfig


class Manager:
    tools = {"a_list": {}, "a_get": {}, "a_bad": {}}

    def __init__(self):
        self.clients = {}

    def resolve_server(self, name):
        return "A"

    def get_or_create_client(self, client, config):
        self.clients[client] = deepcopy(config)

    def get_config(self, client):
        return deepcopy(self.clients[client])

    def close_client(self, client):
        self.clients.pop(client)

    def call_tool(self, client, name, args):
        if name == "a_bad":
            self.clients[client]["version"] += 1
        if name == "a_list":
            return '{"id": "x"}'
        assert args.get("id", "x") == "x"
        return '{"contact": "Receiving Desk"}'

    def advance_state(self, env, state, time):
        return deepcopy(state)


def test_unknown_strict_and_shadow():
    probe = DiscoveryProbe("private")
    assert validate_world(Manager(), {"A": {"secret": 1}}, probes=[probe]).witnesses[0].status == "unknown"
    with pytest.raises(WorldValidationError):
        validate_world(Manager(), {"A": {}}, probes=[probe], mode="strict")


def test_chain_contributions_and_identity():
    manager = Manager()
    probe = DiscoveryProbe("contact", [
        {"name": "a_list"}, {"name": "a_get", "arguments": {"id": {"$result": "/0/id"}}}],
        ["/1/contact"], "public lookup", "directory")
    receipt = validate_world(manager, {"A": {}, "B": {}, "C": {}}, probes=[probe],
                             read_only_tools=manager.tools, background_envs=["B"])
    assert receipt.passed and receipt.read_purity_ok
    assert [c.role for c in receipt.contributions] == ["supporting", "background", "unused"]
    assert not manager.clients
    json.dumps(receipt.to_dict())
    probe.expected_values = {"/1/contact": "Personal signer"}
    assert validate_world(manager, {"A": {}}, probes=[probe], read_only_tools=manager.tools).witnesses[0].status == "contradicted"


def test_mutating_read():
    manager = Manager()
    state = {"A": {"version": 1}}
    probe = DiscoveryProbe("bad", [{"name": "a_bad"}], ["/0/contact"])
    with pytest.raises(WorldValidationError) as error:
        validate_world(manager, state, probes=[probe], read_only_tools=manager.tools, mode="strict")
    assert not error.value.receipt.read_purity_ok
    assert state["A"]["version"] == 1 and not manager.clients


def test_relations():
    state = {"A": {"id": "x", "v": 2}, "B": {"id": "x", "v": 1}}
    relation = RelationContract("/A/id", "/B/id", "allow_lag", "/A/v", "/B/v")
    receipt = validate_world(Manager(), state, relations=[relation], mode="strict")
    assert receipt.passed and receipt.relation_findings[0]["detail"] == "version difference"
    relation.mode = "exact"
    assert not validate_world(Manager(), state, relations=[relation]).passed
    del state["B"]["id"]
    assert not validate_world(Manager(), state, relations=[relation]).passed


def test_shadow_interfaces():
    assert ScenGenConfig.__dataclass_fields__["world_validation_mode"].default == "shadow"
    runtime = LifecycleRuntime(Manager(), world_validation_hook=validate_world)
    assert runtime.advance_clocks({"A": {}}, "2026-01-01") == {"A": {}}
    assert runtime.world_validation_receipt.passed
    assert LifecycleRuntime(Manager()).advance_clocks({}, "2026-01-01") == {}

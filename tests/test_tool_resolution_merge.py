"""T1: exact public resolution and a private, baseline-only extension exception."""
from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace

import pytest

from src.gen.env_gen import CandidateRevision
from src.gen.env_gen.evolve import _witness_problem
from src.gen.env_gen.validation import (
    _witness, baseline_findings, replay_retained_regressions, try_member_case,
    validate_candidate,
)
from src.gen.query_gen.execute import _call_public_tool
from src.tools.tool_manager import ToolManager
from src.tools.tool_template import NativeToolTemplate


SOURCE = '''from typing import List
from pydantic import BaseModel
from src.utils.decorator import tool

class CounterState(BaseModel):
    value: int = 0

DATABASE_SCHEMA: List[type[BaseModel]] = [CounterState]
AUTHORING_POLICY = {"seed": ["/value"], "advance": ["/value"]}

class Counter:
    def __init__(self, config: dict):
        self.config = CounterState(**(config or {}))

    @tool
    def get_value(self) -> dict:
        """Read the current value without modifying state."""
        return {"value": self.config.value}

    @tool
    def add(self, amount: int) -> dict:
        """Increment by a nonnegative amount.

        Args:
            amount: Nonnegative integer to add.
        """
        if amount < 0:
            return {"error": "negative amount"}
        self.config.value += amount
        return {"value": self.config.value}

TOOL_CLASS = Counter
'''
EXTENDED = SOURCE.replace("TOOL_CLASS = Counter", '''    @tool
    def get_double(self) -> dict:
        """Read twice the current value without modifying state."""
        return {"value": self.config.value * 2}

TOOL_CLASS = Counter''')


def _regression(tool="counter_get_double"):
    return {
        "initial_state": {"Counter": {"value": 4}},
        "calls": [
            {"tool": "counter_get_value", "arguments": {}},
            {"tool": tool, "arguments": {}},
        ],
        "assertions": [
            {"target": "result", "call": 0, "path": ["value"], "equals": 4, "preserve": True},
            {"target": "result", "call": 1, "path": ["value"], "equals": 8},
        ],
    }


@pytest.fixture
def runtime(tmp_path):
    path = tmp_path / "counter.py"
    path.write_text(SOURCE)
    manager = ToolManager(builtin_config_path="", check_determinism=False)
    try:
        for env in ("Counter", "Other"):
            assert manager.register_server(env, str(path))
        yield manager
    finally:
        manager.shutdown()


@pytest.fixture
def batch(tmp_path):
    folder = tmp_path / "batch"
    (folder / "envs").mkdir(parents=True)
    path = folder / "envs/Counter.py"
    path.write_text(SOURCE)
    (folder / "run.json").write_text(json.dumps({"environment_bindings": {"Counter": {
        "path": "envs/Counter.py", "source_path": str(path),
        "sha256": hashlib.sha256(SOURCE.encode()).hexdigest(),
    }}}))
    return folder


def _validate_extension(batch, tmp_path, source=EXTENDED):
    staging = tmp_path / "staging"
    staging.mkdir()
    candidate = CandidateRevision("Counter", source.encode(), {
        "name": "Counter", "tools": [
            {"name": "get_value", "behavior": "read-only"},
            {"name": "add", "behavior": "updates value"},
            {"name": "get_double", "behavior": "read-only"},
        ],
    }, {"admitted": True})
    decision = SimpleNamespace(action="extend", regression=_regression())
    accepted = baseline_findings(batch, "Counter", SOURCE.encode(), candidate.sketch, staging)
    return validate_candidate(batch, "Counter", SOURCE.encode(), candidate, decision, staging, accepted)


@pytest.mark.parametrize("name", [
    "counter_get_double", "counter", "counter_", "Counter_get_value",
    "counter_GET_VALUE", "absent_get_value",
])
def test_resolver_requires_exact_registered_method(runtime, name):
    with pytest.raises(KeyError):
        runtime.resolve_server(name)
    assert not runtime._clients


@pytest.mark.parametrize("constructor_raises", [False, True])
def test_public_unknown_rejects_before_constructor(runtime, monkeypatch, constructor_raises):
    owner = runtime._servers["Counter"]["tool_class"]
    original = owner.__init__
    opened = []

    def construct(self, config):
        opened.append(deepcopy(config))
        if constructor_raises:
            raise ValueError("the constructor must not run for an unknown tool")
        original(self, config)

    monkeypatch.setattr(owner, "__init__", construct)
    clients = {}
    initial = {"Counter": {"value": 4}}
    result = _call_public_tool(runtime, clients, initial, {"Counter"}, "unknown", "counter_get_double", {})

    assert opened == [], result
    assert result == "Error calling counter_get_double: unknown tool."
    assert clients == runtime._clients == {}
    assert initial == {"Counter": {"value": 4}}


def test_actual_methods_keep_results_state_and_member_routing(runtime):
    clients = {}
    initial = {"Counter": {"value": 4}, "Other": {"value": 9}}
    assert runtime.resolve_server("counter_get_value") == "Counter"
    assert runtime.resolve_server("other_get_value") == "Other"
    assert _call_public_tool(runtime, clients, initial, {"Counter"}, "valid", "counter_get_value", {}) == '{"value": 4}'
    assert _call_public_tool(runtime, clients, initial, {"Counter"}, "valid", "counter_add", {"amount": 2}) == '{"value": 6}'
    assert _call_public_tool(runtime, clients, initial, {"Counter"}, "valid", "other_get_value", {}) == "Error calling other_get_value: unknown tool."
    assert set(clients) == {"Counter"}
    assert runtime.close_client(clients["Counter"]) == {"value": 6}
    assert initial == {"Counter": {"value": 4}, "Other": {"value": 9}}


def test_extension_preflight_accepts_valid_future_tool(batch):
    regression = _regression()
    original = deepcopy(regression)
    assert _witness_problem(batch, "Counter", SOURCE.encode(), regression, "extend") == ""
    assert regression == original


def test_extension_candidate_preserves_real_fail_before_pass_after(batch, tmp_path):
    report = _validate_extension(batch, tmp_path)
    assert report["passed"], report
    before, after = report["regression"]["baseline"], report["regression"]["candidate"]
    assert before["assertions"] == [True, False]
    assert before["results"][1].startswith("Error calling counter_get_double: unknown tool")
    assert after["assertions"] == [True, True]
    assert after["results"] == [{"value": 4}, {"value": 8}]


def test_extension_exception_records_missing_baseline_not_success(runtime):
    initial = {"Counter": {"value": 4}, "Other": {"value": 9}}
    original = deepcopy(initial)
    result = _witness(runtime, _regression(), initial, extension_env="Counter")
    assert result["passed"] is False
    assert result["assertions"] == [True, False]
    assert result["results"][1].startswith("Error calling counter_get_double: unknown tool")
    assert initial == original
    assert not runtime._clients


def test_model_witness_field_cannot_enable_extension_exception(runtime):
    regression = _regression()
    regression["extension_env"] = "Counter"
    with pytest.raises(KeyError, match="counter_get_double"):
        _witness(runtime, regression, {"Counter": {"value": 4}})
    assert not runtime._clients


@pytest.mark.parametrize("tool,error", [
    ("other_get_double", KeyError), ("absent_get_double", ValueError),
    ("Counter_get_double", ValueError),
])
def test_extension_exception_is_bound_to_exact_member(runtime, tool, error):
    with pytest.raises(error):
        _witness(runtime, _regression(tool), {"Counter": {"value": 4}, "Other": {"value": 9}},
                 extension_env="Counter")
    assert not runtime._clients


def test_extension_cannot_enable_reserved_author_environment(runtime):
    regression = _regression("author_get_value")
    with pytest.raises(ValueError, match="may not use Author tools"):
        _witness(runtime, regression, {"Counter": {"value": 4}, "Author": {}}, extension_env="Author")
    assert not runtime._clients


@pytest.mark.parametrize("action,change,expected", [
    ("repair", None, "No registered tool"),
    ("extend", "opening", "valid integer"),
    ("extend", "preserve", "preserved assertion"),
])
def test_extension_exception_does_not_relax_other_preflight_guards(batch, action, change, expected):
    regression = _regression()
    if change == "opening":
        regression["initial_state"]["Counter"]["value"] = "bad"
    elif change == "preserve":
        regression["assertions"][0]["equals"] = 99
    problem = _witness_problem(batch, "Counter", SOURCE.encode(), regression, action)
    assert expected in problem, problem


@pytest.mark.parametrize("revision,expected", [
    (EXTENDED.replace("def get_double(", "def get_triple("), "No registered tool 'counter_get_double'"),
    (EXTENDED.replace('return {"value": self.config.value}\n', 'return {"value": self.config.value + 1}\n', 1),
     "changed existing behavior"),
    (EXTENDED.replace('"advance": ["/value"]', '"advance": []'), "authoring permissions"),
])
def test_candidate_side_and_existing_scope_remain_strict(batch, tmp_path, revision, expected):
    report = _validate_extension(batch, tmp_path, revision)
    assert not report["passed"]
    assert expected in report["reason"], report


def test_retained_regressions_do_not_inherit_baseline_extension_permission(runtime):
    with pytest.raises(KeyError, match="counter_get_double"):
        replay_retained_regressions(runtime, runtime, [_regression()])
    assert not runtime._clients


def test_local_trial_still_requires_actual_public_tool(tmp_path):
    path = tmp_path / "counter.py"
    path.write_text(SOURCE)
    regression = _regression()
    result = try_member_case("Counter", path, SOURCE.encode(), regression["calls"], regression["assertions"])
    assert not result["passed"]
    assert result["error"] == "Use the exact public tool name."


def test_authoring_sentinel_keeps_world_author_permissions(runtime):
    initial = {"Counter": {"value": 4}}
    regression = {
        "authoring_member": "Counter",
        "calls": [{"tool": "author_apply_changes", "mode": "advance", "arguments": {
            "edits": [{"env": "Counter", "op": "replace", "path": "/value", "value": 6}],
        }}],
        "assertions": [{"target": "state", "path": ["Counter", "value"], "equals": 6}],
    }
    result = _witness(runtime, regression, initial)
    assert result["passed"]
    assert result["results"] == [{"applied": True}]
    assert initial == {"Counter": {"value": 4}}
    assert not runtime._clients


@pytest.mark.asyncio
async def test_native_callback_does_not_turn_stale_future_schema_into_authority(runtime, monkeypatch):
    opened = []
    owner = runtime._servers["Counter"]["tool_class"]
    original = owner.__init__

    def construct(self, config):
        opened.append(deepcopy(config))
        original(self, config)

    monkeypatch.setattr(owner, "__init__", construct)
    clients = {}
    initial = {"Counter": {"value": 4}}
    active = {"Counter"}

    def callback(call):
        return _call_public_tool(runtime, clients, initial, active, "native", call.name, call.arguments)

    catalog = NativeToolTemplate.build_tools(runtime.filter_tools(["Counter"]), callback)
    assert "counter_get_double" not in {tool.name for tool in catalog}
    stale = NativeToolTemplate.build_tools([{"type": "function", "function": {
        "name": "counter_get_double", "parameters": {"type": "object", "properties": {}},
    }}], callback)[0]
    context = SimpleNamespace(tool_call_id="native-resolution")
    assert await stale.on_invoke_tool(context, "{}") == "Error calling counter_get_double: unknown tool."
    assert not opened and not clients

    read = next(tool for tool in catalog if tool.name == "counter_get_value")
    assert await read.on_invoke_tool(context, "{}") == '{"value": 4}'
    assert len(opened) == 1
    assert "error" in json.loads(await read.on_invoke_tool(context, "[]"))
    active.clear()
    assert await read.on_invoke_tool(context, "{}") == "Error calling counter_get_value: unknown tool."
    assert runtime.close_client(clients["Counter"]) == {"value": 4}

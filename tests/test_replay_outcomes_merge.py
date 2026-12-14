"""V1-D: real replay completeness and validator drift equivalence, without live models."""
from copy import deepcopy
import hashlib
import inspect
import json
from types import SimpleNamespace

import pytest

from src.gen.env_gen import CandidateRevision
from src.gen.env_gen.validation import baseline_findings, validate_candidate
from src.gen.patch import same_json
from src.gen.query_gen.execute import _difference, _fused_result, replay_public_calls
from src.tools.tool_manager import ToolManager


PROBE = '''from typing import Any, List
from pydantic import BaseModel
from src.utils.decorator import tool

class ProbeState(BaseModel):
    value: Any = 0

DATABASE_SCHEMA: List[type[BaseModel]] = [ProbeState]

class Probe:
    def __init__(self, config: dict):
        self.config = ProbeState(**(config or {}))

    @tool
    def get_value(self) -> dict:
        """Read the current value."""
        return {"value": self.config.value}

    @tool
    def add(self, amount: int) -> dict:
        """Add an integer to the current value.

        Args:
            amount: Integer to add.
        """
        self.config.value += amount
        return {"value": self.config.value}

    @tool
    def fail(self) -> dict:
        """Exercise a tool body that raises."""
        raise RuntimeError("tool body failed")

TOOL_CLASS = Probe
'''
OPENING = {"Probe": {"value": 0}}
READ = ("probe_get_value", {})
ADD_ONE = ("probe_add", {"amount": 1})
ADD_TWO = ("probe_add", {"amount": 2})


@pytest.fixture
def manager_factory(tmp_path):
    managers = []

    def create(source=PROBE):
        path = tmp_path / f"probe_{len(managers)}.py"
        path.write_text(source)
        manager = ToolManager(builtin_config_path="")
        managers.append(manager)
        assert manager.register_server("Probe", str(path))
        return manager

    yield create
    for manager in managers:
        manager.shutdown()


def _record(manager, calls, *, initial=OPENING, fuse_limit=3):
    """Use the ordinary tool manager and fuse to obtain a real saved trajectory."""
    manager.get_or_create_client("Probe-record", initial["Probe"])
    trajectory, counts = [], {}
    try:
        for name, arguments in calls:
            raw = manager.call_tool("Probe-record", name, arguments)
            shown = _fused_result(counts, fuse_limit, name, arguments, raw)
            trajectory.extend([
                {"role": "assistant", "tools": [{"name": name, "arguments": arguments}]},
                {"role": "tool", "tools": [{"result": shown}]},
            ])
    finally:
        final = {"Probe": manager.close_client("Probe-record")}
    return trajectory, final


def _replay(manager, trajectory, final, **kwargs):
    return replay_public_calls(manager, OPENING, list(OPENING), "check", trajectory, final, 3, **kwargs)


def _stale_first(trajectory):
    stale = deepcopy(trajectory)
    stale[1]["tools"][0]["result"] = '{"value": "historical"}'
    return stale


def test_outcomes_is_optional_keyword_only():
    parameter = inspect.signature(replay_public_calls).parameters["outcomes"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is None


@pytest.mark.parametrize("mode", ["omitted", "none", "capture"])
def test_real_replay_default_is_fail_fast_capture_continues_and_retains_first_error(manager_factory, monkeypatch, mode):
    manager = manager_factory()
    trajectory, final = _record(manager, [ADD_ONE, ADD_TWO])
    trajectory = _stale_first(trajectory)
    outcomes, called, closed = {"stale": "must clear"}, [], []
    call, close = manager.call_tool, manager.close_client

    def observe_call(client_id, name, arguments):
        if mode == "capture":
            assert outcomes == {}, "No partial results may escape while replay is executing"
        called.append(name)
        return call(client_id, name, arguments)

    def observe_close(client_id):
        if mode == "capture":
            assert outcomes == {}, "Evidence must remain empty through cleanup"
        state = close(client_id)
        closed.append(state)
        return state

    monkeypatch.setattr(manager, "call_tool", observe_call)
    monkeypatch.setattr(manager, "close_client", observe_close)
    kwargs = {} if mode == "omitted" else {"outcomes": outcomes if mode == "capture" else None}
    error = _replay(manager, trajectory, final, **kwargs)
    assert error == 'call 0 (probe_add) returned a different result on replay (value: "historical" -> 1).'
    assert called == ["probe_add"] * (2 if mode == "capture" else 1)
    assert closed == [{"value": 3 if mode == "capture" else 1}]
    assert not manager._clients
    if mode == "capture":
        assert outcomes == {"results": ['{"value": 1}', '{"value": 3}'], "final_state": final}


@pytest.mark.parametrize("difference", ["first", "later", "final", "equal"])
def test_same_first_error_is_not_complete_equivalence(manager_factory, difference):
    baseline = manager_factory()
    source = PROBE
    if difference == "first":
        source = source.replace('return {"value": self.config.value}', 'return {"value": "changed"}')
    elif difference == "later":
        source = source.replace('return {"value": self.config.value}',
                                'return {"value": 99 if self.config.value == 3 else self.config.value}')
    elif difference == "final":
        source = source.replace('        return {"value": self.config.value}\n\n    @tool\n    def fail',
                                '        result = {"value": self.config.value}\n'
                                '        self.config.value += 10 if amount == 2 else 0\n'
                                '        return result\n\n    @tool\n    def fail')
    candidate = manager_factory(source)
    trajectory, final = _record(baseline, [ADD_ONE, ADD_TWO])
    trajectory = _stale_first(trajectory)
    before, after = {}, {}
    baseline_error = _replay(baseline, trajectory, final, outcomes=before)
    candidate_error = _replay(candidate, trajectory, final, outcomes=after)
    assert baseline_error.partition(" on replay")[0] == candidate_error.partition(" on replay")[0]
    if difference != "first":
        assert baseline_error == candidate_error
    assert len(before["results"]) == len(after["results"]) == 2
    assert same_json(before, after) is (difference == "equal")
    if difference == "final":
        assert before["results"] == after["results"]
        assert before["final_state"] != after["final_state"]


@pytest.mark.parametrize("capture", [False, True])
@pytest.mark.parametrize("recorded,actual", [(True, 1), (1, True), (1, 1.0), (1.0, 1), (False, 0)])
def test_final_state_comparison_and_diagnostics_are_json_type_strict(manager_factory, capture, recorded, actual):
    manager = manager_factory()
    initial = {"Probe": {"value": actual}}
    outcomes = {}
    error = replay_public_calls(manager, initial, ["Probe"], "typed", [], {"Probe": {"value": recorded}}, 3,
                                **({"outcomes": outcomes} if capture else {}))
    assert error == f"final state differs on replay (Probe: value: {json.dumps(recorded)} -> {json.dumps(actual)})."
    if capture:
        assert same_json(outcomes, {"results": [], "final_state": initial})


def test_successful_replay_captures_all_results_and_does_not_alias_opening(manager_factory):
    manager = manager_factory()
    trajectory, final = _record(manager, [READ, ADD_ONE, ADD_TWO])
    outcomes = {"old": True}
    assert _replay(manager, trajectory, final, outcomes=outcomes) == ""
    assert outcomes == {"results": ['{"value": 0}', '{"value": 1}', '{"value": 3}'], "final_state": final}
    outcomes["final_state"]["Probe"]["value"] = 900
    assert OPENING == {"Probe": {"value": 0}}
    assert not manager._clients


@pytest.mark.parametrize("malformation", ["missing-turn", "wrong-count", "missing-name"])
def test_incomplete_or_invalid_record_never_exposes_outcomes_or_opens_clients(manager_factory, monkeypatch, malformation):
    manager = manager_factory()
    trajectory, final = _record(manager, [ADD_ONE, ADD_TWO])
    if malformation == "missing-turn":
        trajectory.pop()
    elif malformation == "wrong-count":
        trajectory[-1]["tools"].append({"result": "extra"})
    else:
        del trajectory[-2]["tools"][0]["name"]
    outcomes = {"stale": "evidence"}

    def unexpected_open(*args, **kwargs):
        pytest.fail("The full call record must be checked before any client opens")

    monkeypatch.setattr(manager, "get_or_create_client", unexpected_open)
    if malformation == "missing-name":
        with pytest.raises(KeyError, match="name"):
            _replay(manager, trajectory, final, outcomes=outcomes)
    else:
        assert _replay(manager, trajectory, final, outcomes=outcomes).startswith("incomplete call record:")
    assert outcomes == {}
    assert not manager._clients


@pytest.mark.parametrize("failure", ["call", "close", "diagnostic", "state-comparison"])
def test_execution_cleanup_or_comparison_exception_cannot_publish_partial_outcomes(manager_factory, monkeypatch, failure):
    manager = manager_factory()
    trajectory, final = _record(manager, [ADD_ONE, ADD_TWO])
    outcomes = {"stale": "evidence"}
    call, close = manager.call_tool, manager.close_client
    called, closed = [], []
    if failure in {"call", "close"}:
        trajectory = _stale_first(trajectory)
    elif failure == "diagnostic":
        trajectory[1]["tools"][0]["result"] = '{"value": NaN}'
    else:
        final["Probe"]["value"] = float("nan")

    def failing_call(client_id, name, arguments):
        assert outcomes == {}
        called.append(name)
        if failure == "call" and len(called) == 2:
            raise RuntimeError("manager execution failed")
        return call(client_id, name, arguments)

    def failing_close(client_id):
        assert outcomes == {}
        state = close(client_id)
        closed.append(client_id)
        if failure == "close":
            raise RuntimeError("cleanup failed")
        return state

    monkeypatch.setattr(manager, "call_tool", failing_call)
    monkeypatch.setattr(manager, "close_client", failing_close)
    exception = RuntimeError if failure in {"call", "close"} else ValueError
    with pytest.raises(exception):
        _replay(manager, trajectory, final, outcomes=outcomes)
    assert outcomes == {}
    assert closed == ["Probe-check"]
    assert not manager._clients


def test_tool_body_exception_is_a_completed_error_result_not_a_propagated_replay_exception(manager_factory):
    manager = manager_factory()
    trajectory, final = _record(manager, [("probe_fail", {}), ADD_ONE])
    outcomes = {}
    assert _replay(manager, trajectory, final, outcomes=outcomes) == ""
    assert outcomes["results"] == ["Error calling probe_fail: tool body failed", '{"value": 1}']
    assert outcomes["final_state"] == final
    assert not manager._clients


@pytest.mark.parametrize("ignore", [False, True])
def test_fuse_is_applied_before_comparison_and_capture(manager_factory, ignore):
    manager = manager_factory()
    trajectory, final = _record(manager, [READ] * 4)
    outcomes = {}
    assert _replay(manager, trajectory, final, outcomes=outcomes,
                   ignore_results={"probe_get_value"} if ignore else frozenset()) == ""
    expected = [False, False, True, True] if ignore else [step["tools"][0]["result"] for step in trajectory[1::2]]
    assert outcomes["results"] == expected
    assert "same result 3 times" in trajectory[5]["tools"][0]["result"]
    assert "same result 4 times" in trajectory[7]["tools"][0]["result"]


@pytest.mark.parametrize("recorded_payload,actual_payload,diverges", [
    ({"value": 0}, {"renamed": [0]}, False),
    ({"error": "old"}, {"error": "new"}, False),
    ({"value": 0}, {"error": "unavailable"}, True),
    ({"error": "old"}, {"value": 0}, True),
])
def test_decomposed_reads_capture_only_the_original_success_error_boundary(
        manager_factory, recorded_payload, actual_payload, diverges):
    before = manager_factory(PROBE.replace('return {"value": self.config.value}', f"return {recorded_payload!r}", 1))
    after = manager_factory(PROBE.replace('return {"value": self.config.value}', f"return {actual_payload!r}", 1))
    trajectory, final = _record(before, [READ, ADD_ONE])
    baseline_outcomes, candidate_outcomes = {}, {}
    assert _replay(before, trajectory, final, outcomes=baseline_outcomes, ignore_results={"probe_get_value"}) == ""
    error = _replay(after, trajectory, final, outcomes=candidate_outcomes, ignore_results={"probe_get_value"})
    assert bool(error) is diverges
    assert same_json(baseline_outcomes, candidate_outcomes) is (not diverges)
    assert candidate_outcomes["results"][1] == '{"value": 1}'
    strict = _replay(after, trajectory, final)
    assert "call 0 (probe_get_value)" in strict


def test_typed_difference_retains_absent_keys_and_limit():
    assert _difference({"a": True, "b": 1, "c": None}, {"a": 1, "b": 1.0, "d": None}, 3) == (
        'a: true -> 1, b: 1 -> 1.0, c: null -> "<absent>" and 1 more')


COUNTER = '''from typing import List
from pydantic import BaseModel
from src.utils.decorator import tool

class CounterState(BaseModel):
    value: int = 0

DATABASE_SCHEMA: List[type[BaseModel]] = [CounterState]

class Counter:
    def __init__(self, config: dict):
        self.config = CounterState(**(config or {}))

    @tool
    def get_value(self) -> dict:
        """Read the counter value."""
        return {"value": self.config.value}

    @tool
    def add(self, amount: int) -> dict:
        """Increment by a nonnegative amount.

        Args:
            amount: Nonnegative integer to add.
        """
        if amount < 0:
            return {"error": "negative amount"}
        self.config.value += amount + (1 if amount == 2 else 0)
        return {"value": self.config.value}

TOOL_CLASS = Counter
'''


def _validator_case(tmp_path, kind):
    """A real scoped repair/witness plus a saved reference; no validation gates are mocked."""
    baseline = COUNTER
    if kind == "final":
        baseline = baseline.replace('        return {"value": self.config.value}\n\nTOOL_CLASS',
                                    '        return {"written": True}\n\nTOOL_CLASS')
    if kind in {"typed-bool", "typed-float"}:
        baseline = baseline.replace("from typing import List", "from typing import Any, List")
        baseline = baseline.replace("    value: int = 0", "    value: int = 0\n    marker: Any = 0")
        marker = "True" if kind == "typed-bool" else "1.0"
        baseline = baseline.replace("        self.config.value += amount",
                                    f"        self.config.marker = {marker} if amount == 1 else 0\n"
                                    "        self.config.value += amount")
    candidate_source = baseline.replace("amount + (1 if amount == 2 else 0)", "amount")
    if kind in {"typed-bool", "typed-float"}:
        candidate_source = candidate_source.replace(f"self.config.marker = {marker}", "self.config.marker = 1")
    folder, staging = tmp_path / "batch", tmp_path / "staging"
    (folder / "envs").mkdir(parents=True)
    staging.mkdir()
    source = folder / "envs" / "Counter.py"
    source.write_text(baseline)
    bindings = {"Counter": {"path": "envs/Counter.py", "source_path": str(source),
                            "sha256": hashlib.sha256(baseline.encode()).hexdigest()}}
    (folder / "run.json").write_text(json.dumps({"environment_bindings": bindings}))
    phase = folder / "phase_0"
    phase.mkdir()
    calls = [("counter_get_value", {})]
    if kind == "first":
        calls = [("counter_add", {"amount": 2})]
    elif kind in {"later", "final"}:
        calls.append(("counter_add", {"amount": 2}))
    else:
        calls.append(("counter_add", {"amount": 1}))
    initial = {"Counter": {"value": 0}}
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server("Counter", str(source))
    trajectory = []
    try:
        manager.get_or_create_client("Counter-record", initial["Counter"])
        for name, arguments in calls:
            result = manager.call_tool("Counter-record", name, arguments)
            trajectory += [{"role": "assistant", "tools": [{"name": name, "arguments": arguments}]},
                           {"role": "tool", "tools": [{"result": result}]}]
        final = {"Counter": manager.close_client("Counter-record")}
    finally:
        manager.shutdown()
    trajectory = _stale_first(trajectory)
    if kind == "incomplete":
        trajectory.pop()
    reference = {"trajectory": trajectory, "final_state": final}
    (folder / "lifecycle.json").write_text(json.dumps({
        "environment_bindings": bindings,
        "scenarios": [{"state": initial, "turns": ["phase_0"], "phases": [{"status": "done"}]}],
    }))
    (phase / "state.json").write_text(json.dumps({"init_state": initial, "final_state": final, "next_state": final}))
    (phase / "construction.json").write_text(json.dumps({"construction": {}, "candidates": []}))
    (phase / "task.md").write_text("Read and increment the counter.")
    (phase / "reward.py").write_text("def grade(*args, **kwargs):\n    return 1.0\n")
    (phase / "task.json").write_text(json.dumps({
        "task_id": "saved", "phase": "phase_0", "previous_phase": None,
        "best_task": {"candidate_index": 0, "validity_status": "valid", "reference": reference},
    }))
    candidate = CandidateRevision("Counter", candidate_source.encode(), {
        "name": "Counter", "tools": [{"name": "get_value", "behavior": "read-only"},
                                        {"name": "add", "behavior": "writes the counter value"}],
    }, {"admitted": True})
    decision = SimpleNamespace(action="repair", regression={
        "scope": ["Counter.add"], "initial_state": initial,
        "calls": [{"tool": "counter_add", "arguments": {"amount": 2}}],
        "assertions": [{"target": "state", "path": ["Counter", "value"], "equals": 2}],
    })
    accepted = baseline_findings(folder, "Counter", baseline.encode(), candidate.sketch, staging)
    return folder, baseline.encode(), candidate, decision, staging, accepted


@pytest.mark.parametrize("kind", ["first", "later", "final", "typed-bool", "typed-float", "equal", "incomplete"])
def test_real_validator_waives_only_complete_equal_baseline_execution(tmp_path, monkeypatch, kind):
    from src.gen.env_gen import validation

    folder, baseline, candidate, decision, staging, accepted = _validator_case(tmp_path, kind)
    observed = []

    def observe_replay(*args, **kwargs):
        error = replay_public_calls(*args, **kwargs)
        observed.append((error, deepcopy(kwargs.get("outcomes", {}))))
        return error

    # Observe real replay outputs; do not manufacture captures or bypass any validator gate.
    monkeypatch.setattr(validation, "replay_public_calls", observe_replay)
    report = validate_candidate(folder, "Counter", baseline, candidate, decision, staging, accepted)
    assert len(observed) == 2, report
    candidate_error, candidate_outcomes = observed[0]
    baseline_error, baseline_outcomes = observed[1]
    assert candidate_error.partition(" on replay")[0] == baseline_error.partition(" on replay")[0]
    if kind == "incomplete":
        assert candidate_outcomes == baseline_outcomes == {}
    else:
        assert candidate_outcomes and baseline_outcomes
        assert same_json(candidate_outcomes, baseline_outcomes) is (kind == "equal")
    if kind in {"later", "final", "typed-bool", "typed-float"}:
        assert candidate_error == baseline_error
    if kind in {"final", "typed-bool", "typed-float"}:
        assert candidate_outcomes["results"] == baseline_outcomes["results"]
    if kind in {"typed-bool", "typed-float"}:
        assert candidate_outcomes == baseline_outcomes, "Python equality hides this JSON type difference"
    assert report["checks"]["regression"] == "passed", report
    assert report["regression"]["baseline"]["passed"] is False
    assert report["regression"]["candidate"]["passed"] is True
    assert report["passed"] is (kind == "equal"), report
    assert report.get("baseline_drift", 0) == int(kind == "equal"), report
    assert report["reference_replays"] == 0, report
    if kind != "equal":
        assert report["failure_stage"] == "references", report
        assert "Saved reference changed:" in report["reason"], report
        assert ("incomplete call record:" if kind == "incomplete" else "call 0 (") in report["reason"]


@pytest.mark.parametrize("stage", ["candidate", "baseline"])
def test_validator_does_not_waive_propagated_replay_failures(tmp_path, monkeypatch, stage):
    """Fault injection only: real validation and replay run until the manager fails."""
    folder, baseline, candidate, decision, staging, accepted = _validator_case(tmp_path, "equal")
    original = ToolManager.call_tool
    failed = []

    def fail_reference(self, client_id, name, arguments):
        is_baseline = "evo-baseline-" in client_id
        # The regression witness also uses evo clients, but adds 2; only the saved replay adds 1.
        if ("evo-" in client_id and is_baseline == (stage == "baseline")
                and name == "counter_add" and arguments == {"amount": 1}):
            failed.append(client_id)
            raise RuntimeError(f"{stage} replay interrupted")
        return original(self, client_id, name, arguments)

    monkeypatch.setattr(ToolManager, "call_tool", fail_reference)
    report = validate_candidate(folder, "Counter", baseline, candidate, decision, staging, accepted)
    assert failed
    assert not report["passed"] and report.get("baseline_drift", 0) == 0, report
    assert report["failure_stage"] == "references", report
    assert report["reason"] == f"RuntimeError: {stage} replay interrupted", report

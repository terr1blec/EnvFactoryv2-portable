"""Regression admission uses paired worlds and requires a valid resulting state."""
import json
from types import SimpleNamespace

import pytest

from src.gen.env_gen.validation import baseline_findings, changed_definitions, validate_candidate
from src.gen.env_gen import CandidateRevision


SOURCE = '''from typing import List
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class CounterState(BaseModel):
    value: int = 0

DATABASE_SCHEMA: List[type[BaseModel]] = [CounterState]

class Counter:
    def __init__(self, config: dict):
        self.config = CounterState(**(config or {}))

    @tool
    def add(self, amount: int) -> dict:
        """Increment by a nonnegative amount.

        Args:
            amount: Nonnegative integer to add.
        """
        if amount < 0:
            return {"error": "negative amount"}
        self.config.value += amount + 1
        return {"value": self.config.value}

TOOL_CLASS = Counter
'''
FIXED = SOURCE.replace("amount + 1", "amount")
INVALID_WRITE = '''        result = self.config.value
        if amount == 2:
            self.config.value = -1
        return {"value": result}'''
DOMAIN_HOOK = '''
def validate_state(state):
    if state["value"] < 0:
        raise ValueError("Counter value cannot be negative")
'''


def _validate(tmp_path, baseline, revised, *, initial=None, expected=2, arguments=None):
    folder = tmp_path / "task"
    (folder / "envs").mkdir(parents=True)
    (folder / "envs" / "Counter.py").write_text(baseline)
    (folder / "run.json").write_text(json.dumps({
        "environment_bindings": {"Counter": {
            "path": "envs/Counter.py", "source_path": str(folder / "envs" / "Counter.py"),
        }},
    }))
    staging = tmp_path / "staging"
    staging.mkdir()
    candidate = CandidateRevision("Counter", revised.encode(), {
        "name": "Counter", "tools": [{"name": "add", "behavior": "increments value"}],
    }, {"admitted": True})
    decision = SimpleNamespace(action="repair", regression={
        "scope": sorted(set(changed_definitions(baseline.encode(), revised.encode())) | {"Counter.add"}),
        "initial_state": initial or {},
        "calls": [{"tool": "counter_add", "arguments": arguments if arguments is not None else {"amount": 2}}],
        "assertions": [{"target": "result", "call": 0, "path": "/value", "equals": expected}],
    })
    accepted = baseline_findings(folder, "Counter", baseline.encode(), candidate.sketch, staging)
    return validate_candidate(folder, "Counter", baseline.encode(), candidate, decision, staging, accepted)


@pytest.mark.parametrize("initial", [{}, {"Counter": {}}])
def test_changing_default_opening_does_not_fix_the_witness(tmp_path, initial):
    baseline = SOURCE.replace("value: int = 0", "value: int = 10")
    # The increment still adds one too much. A different default would make the
    # expected 12 appear correct if each side constructed its own opening.
    candidate = baseline.replace("config or {}", 'config or {"value": 9}')
    report = _validate(tmp_path, baseline, candidate, initial=initial, expected=12)
    assert not report["passed"], report
    assert report["regression"]["baseline"]["results"] == [{"value": 13}]
    assert report["regression"]["candidate"]["results"] == [{"value": 13}]


def test_candidate_constructor_cannot_overwrite_the_paired_opening(tmp_path):
    baseline = SOURCE.replace("value: int = 0", "value: int = 10")
    candidate = baseline.replace("CounterState(**(config or {}))", "CounterState(value=9)")
    report = _validate(tmp_path, baseline, candidate, expected=12)
    assert not report["passed"], report
    assert "constructor changes the regression opening" in report["reason"]


def test_a_baseline_constructor_that_fills_empty_collections_still_admits_a_fix(tmp_path):
    # fix428_0000/0010: reference tables and demo rows filled in by both constructors are not a candidate change
    fill = SOURCE.replace("    value: int = 0", "    value: int = 0\n    tags: List[str] = Field(default_factory=list)").replace(
        "self.config = CounterState(**(config or {}))",
        "self.config = CounterState(**(config or {}))\n        self.config.tags = self.config.tags or [\"default\"]",
    )
    report = _validate(tmp_path, fill, fill.replace("amount + 1", "amount"))
    assert report["passed"], report


def test_mutating_tool_arguments_cannot_change_the_candidate_witness(tmp_path):
    baseline = SOURCE.replace("amount: int", "amount: dict").replace(
        "if amount < 0", "if amount.get('value', 0) < 0"
    ).replace("self.config.value += amount + 1", """self.config.value += amount.get('value', 0) + amount.get('extra', 0)
        amount['extra'] = 0""")
    candidate = baseline + "\n# Clarify the increment documentation.\n"
    arguments = {"amount": {"value": 2, "extra": 1}}
    report = _validate(tmp_path, baseline, candidate, arguments=arguments)
    assert not report["passed"], report
    assert report["regression"]["baseline"]["results"] == [{"value": 3}]
    assert report["regression"]["candidate"]["results"] == [{"value": 3}]
    assert arguments == {"amount": {"value": 2, "extra": 1}}


def test_invalid_opening_cannot_justify_a_repair_even_if_final_worlds_are_valid(tmp_path):
    baseline = SOURCE + DOMAIN_HOOK
    # The candidate only changes behavior in an illegal negative opening; the
    # same incorrect increment remains in every valid nonnegative world.
    candidate = baseline.replace("self.config.value += amount + 1", """if self.config.value < 0:
            self.config.value += amount
        else:
            self.config.value += amount + 1""")
    report = _validate(tmp_path, baseline, candidate, initial={"Counter": {"value": -1}}, expected=1)
    assert not report["passed"], report
    assert "regression opening is invalid" in report["reason"]
    assert "Counter value cannot be negative" in report["reason"]
    assert "regression" not in report


@pytest.mark.parametrize("invariant", ["schema", "domain"])
def test_matching_result_cannot_hide_an_invalid_final_world(tmp_path, invariant):
    baseline = SOURCE
    candidate = FIXED.replace('        return {"value": self.config.value}', INVALID_WRITE)
    if invariant == "schema":
        baseline = baseline.replace("value: int = 0", "value: int = Field(default=0, ge=0)")
        candidate = candidate.replace("value: int = 0", "value: int = Field(default=0, ge=0)")
    else:
        baseline += DOMAIN_HOOK
        candidate += DOMAIN_HOOK
    report = _validate(tmp_path, baseline, candidate)
    assert not report["passed"], report
    witness = report["regression"]["candidate"]
    assert witness["assertions"] == [True]
    assert witness["passed"] is False
    assert "world_error" in witness


@pytest.mark.parametrize("invariant", ["schema", "domain"])
def test_invalid_baseline_world_is_evidence_for_a_real_repair(tmp_path, invariant):
    baseline = FIXED.replace('        return {"value": self.config.value}', INVALID_WRITE)
    candidate = FIXED
    if invariant == "schema":
        baseline = baseline.replace("value: int = 0", "value: int = Field(default=0, ge=0)")
        candidate = candidate.replace("value: int = 0", "value: int = Field(default=0, ge=0)")
    else:
        baseline += DOMAIN_HOOK
        candidate += DOMAIN_HOOK
    report = _validate(tmp_path, baseline, candidate)
    assert report["passed"], report
    witness = report["regression"]
    assert witness["baseline"]["assertions"] == [True]
    assert witness["baseline"]["passed"] is False
    assert "world_error" in witness["baseline"]
    assert witness["candidate"]["passed"] is True


def test_absent_key_satisfies_a_null_assertion():
    from src.gen.env_gen.validation import _witness
    from types import SimpleNamespace
    calls = []
    manager = SimpleNamespace(
        resolve_server=lambda name: "Env", get_or_create_client=lambda client, state: None,
        get_config=lambda client: {}, call_tool=lambda client, name, args: '{"data": {"ok": true}}',
        close_client=lambda client: {}, validate_state=lambda env, state: None)
    import src.gen.env_gen.validation as validation
    validation_unopenable = validation.unopenable_world
    validation.unopenable_world = lambda *args: ""
    try:
        regression = {"calls": [{"tool": "env_get", "arguments": {}}],
                      "assertions": [{"target": "result", "call": 0, "path": "/error", "equals": None},
                                     {"target": "result", "call": 0, "path": "/data/ok", "equals": True}]}
        assert _witness(manager, regression, {"Env": {}})["assertions"] == [True, True]
        regression["assertions"][0]["equals"] = "boom"
        assert _witness(manager, regression, {"Env": {}})["assertions"] == [False, True]
    finally:
        validation.unopenable_world = validation_unopenable

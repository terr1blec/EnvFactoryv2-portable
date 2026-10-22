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


def _validate(tmp_path, baseline, revised, *, initial=None, expected=2, arguments=None, assertions=None):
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
        "assertions": assertions or [{"target": "result", "call": 0, "path": "/value", "equals": expected}],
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


SERIAL_SOURCE = FIXED.replace("    value: int = 0", '    value: int = 0\n    serial: str = "451"').replace(
    "self.config = CounterState(**(config or {}))",
    "self.config = CounterState(**(config or {}))\n        self.serial = int(self.config.serial)",
)
SERIAL_FIXED = SERIAL_SOURCE.replace("int(self.config.serial)", 'int(self.config.serial.rsplit("-", 1)[-1])')


def test_constructor_crash_is_baseline_evidence_for_a_repair(tmp_path):
    # gen459_0010: the schema accepts an office-prefixed permit serial, but int(serial) crashes.
    report = _validate(tmp_path, SERIAL_SOURCE, SERIAL_FIXED,
                       initial={"Counter": {"serial": "CO-020-0451"}})
    assert report["passed"], report
    before = report["regression"]["baseline"]
    assert before["constructor_error"] == {
        "environment": "Counter", "type": "ValueError",
        "message": "invalid literal for int() with base 10: 'CO-020-0451'",
    }
    assert report["regression"]["candidate"]["passed"] is True


@pytest.mark.parametrize("change,reason", [
    ('\n        self.config.value = 9', "constructor changes the regression opening"),
    ('\n        if "-" in self.config.serial:\n            raise RuntimeError("still broken")', "still broken"),
])
def test_constructor_repair_must_preserve_the_opening_and_initialize(tmp_path, change, reason):
    candidate = SERIAL_FIXED.replace('int(self.config.serial.rsplit("-", 1)[-1])',
                                     'int(self.config.serial.rsplit("-", 1)[-1])' + change)
    report = _validate(tmp_path, SERIAL_SOURCE, candidate, initial={"Counter": {"serial": "CO-020-0451"}})
    assert not report["passed"] and reason in report["reason"], report


def test_constructor_repair_may_fill_a_counter_the_baseline_constructor_assigns(tmp_path):
    # gen460_0057: _init_id_sequences set permit_seq from int("CO-0448"); the fix derives it from the digits
    counter = SERIAL_SOURCE.replace('serial: str = "451"', 'serial: str = "451"\n    seq: int = 7').replace(
        "self.serial = int(self.config.serial)", "self._sequences()\n\n    def _sequences(self):\n"
        "        self.config.seq = int(self.config.serial)")
    fixed = counter.replace("int(self.config.serial)", 'int(self.config.serial.rsplit("-", 1)[-1])')
    report = _validate(tmp_path, counter, fixed, initial={"Counter": {"serial": "CO-020-0451"}})
    assert report["passed"], report


def test_constructor_repair_still_needs_passing_tool_assertions(tmp_path):
    report = _validate(tmp_path, SERIAL_SOURCE, SERIAL_FIXED,
                       initial={"Counter": {"serial": "CO-020-0451"}}, expected=99)
    assert not report["passed"] and "must fail before and pass after" in report["reason"], report


def test_constructor_crash_does_not_make_a_schema_invalid_opening_valid(tmp_path):
    report = _validate(tmp_path, SERIAL_SOURCE, SERIAL_FIXED,
                       initial={"Counter": {"value": "invalid", "serial": "CO-020-0451"}})
    assert not report["passed"] and "int_parsing" in report["reason"], report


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


def test_a_mistaken_preserved_error_code_cannot_manufacture_a_repair(tmp_path):
    baseline = SOURCE.replace('return {"error": "negative amount"}',
                              'return {"error": {"code": "NEGATIVEAMOUNT", "message": "negative amount"}}')
    candidate = baseline.replace('"negative amount"', '"amount must be nonnegative"')
    assertions = [
        {"target": "result", "call": 0, "path": "/error/code", "equals": "NEGATIVE_AMOUNT", "preserve": True},
        {"target": "result", "call": 0, "path": "/error/message", "equals": "amount must be nonnegative"},
    ]
    report = _validate(tmp_path, baseline, candidate, arguments={"amount": -1}, assertions=assertions)
    assert not report["passed"] and "preserved assertion already fails" in report["reason"], report
    assert "NEGATIVEAMOUNT" in report["reason"]
    assert report["failure_stage"] == "regression"


def test_a_message_repair_preserves_the_observed_error_code(tmp_path):
    baseline = SOURCE.replace('return {"error": "negative amount"}',
                              'return {"error": {"code": "NEGATIVEAMOUNT", "message": "negative amount"}}')
    candidate = baseline.replace('"negative amount"', '"amount must be nonnegative"')
    assertions = [
        {"target": "result", "call": 0, "path": "/error/code", "equals": "NEGATIVEAMOUNT", "preserve": True},
        {"target": "result", "call": 0, "path": "/error/message", "equals": "amount must be nonnegative"},
    ]
    report = _validate(tmp_path, baseline, candidate, arguments={"amount": -1}, assertions=assertions)
    assert report["passed"], report


def test_preservation_alone_does_not_demonstrate_a_corrected_behavior(tmp_path):
    report = _validate(tmp_path, SOURCE, FIXED, assertions=[
        {"target": "result", "call": 0, "path": "/error", "equals": None, "preserve": True},
    ])
    assert not report["passed"] and "corrected behavior" in report["reason"], report


def test_world_invariant_repair_does_not_need_a_false_value_assertion(tmp_path):
    baseline = FIXED.replace('        return {"value": self.config.value}', INVALID_WRITE) + DOMAIN_HOOK
    candidate = FIXED + DOMAIN_HOOK
    report = _validate(tmp_path, baseline, candidate, assertions=[
        {"target": "result", "call": 0, "path": "/value", "equals": 2, "preserve": True},
    ])
    assert report["passed"], report


@pytest.mark.parametrize("assertion", [
    {"target": "result", "call": 0, "path": "/value", "equals": 2, "preserve": "true"},
    {"target": "result", "call": True, "path": "/value", "equals": 2},
    {"target": "result", "call": 0, "path": "value", "equals": 2},
])
def test_extension_witness_shape_is_checked_without_a_runtime(assertion):
    from src.gen.env_gen.validation import witness_spec
    with pytest.raises(ValueError, match="Regression assertion"):
        witness_spec({
            "calls": [{"tool": "counter_get_parity", "arguments": {}}], "assertions": [assertion],
        })


def test_incomplete_frozen_runtime_is_closed_before_rejection(tmp_path, monkeypatch):
    from src.gen.env_gen import validation
    source = tmp_path / "Counter.py"
    source.write_text(SOURCE)
    (tmp_path / "run.json").write_text(json.dumps({"environment_bindings": {"Counter": {"path": "Counter.py"}}}))
    closed = []
    monkeypatch.setattr(validation, "ToolManager", lambda *_args, **_kwargs: SimpleNamespace(
        _servers={}, shutdown=lambda: closed.append(True)))
    with pytest.raises(ValueError, match="Not all frozen environments loaded"):
        validation._manager(tmp_path, "Counter", source, tmp_path, "incomplete")
    assert closed == [True]

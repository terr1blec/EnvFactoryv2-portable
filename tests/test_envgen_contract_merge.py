"""Bounded slime correction/review fixes on hard; runtime numeric equality is separate."""
from copy import deepcopy
from dataclasses import asdict
import json

import pytest

from src.gen.env_gen.evolve import EvolutionDecision, _kept_assertions, parse_decision, parse_review
from src.gen.env_gen.validation import _manager, _witness, regression_opening
from src.utils.decorator import ModelOutputValidationError


SOURCE = '''from pydantic import BaseModel
from src.utils.decorator import tool

class CounterState(BaseModel):
    value: dict = {}
    seq: int = 0

DATABASE_SCHEMA = [CounterState]
AUTHORING_POLICY = {"seed": ["/value"], "advance": []}

class Counter:
    def __init__(self, config: dict):
        self.config = CounterState(**(config or {}))

    @tool
    def inspect(self, payload: dict) -> dict:
        """Return the supplied payload without changing state.

        Args:
            payload: JSON object to return.
        """
        return payload

    @tool
    def get(self) -> dict:
        """Read the stored value without changing state."""
        return self.config.value

TOOL_CLASS = Counter
'''

TYPE_DRIFT = [
    pytest.param(True, 1, id="bool-int"),
    pytest.param(1, True, id="int-bool"),
    pytest.param(True, 1.0, id="bool-float"),
    pytest.param(1.0, True, id="float-bool"),
    pytest.param(1, 1.0, id="int-float"),
    pytest.param(1.0, 1, id="float-int"),
    pytest.param(False, 0, id="false-zero"),
    pytest.param(0, False, id="zero-false"),
]


def nested(value):
    return {"rows": [{"value": value, "empty": None}], "stable": ["x", False, 2.5]}


def reorder(value):
    if isinstance(value, dict):
        return {key: reorder(item) for key, item in reversed(list(value.items()))}
    if isinstance(value, list):
        return [reorder(item) for item in value]
    return value


@pytest.fixture
def batch(tmp_path):
    (tmp_path / "Counter.py").write_text(SOURCE)
    (tmp_path / "run.json").write_text(json.dumps({
        "environment_bindings": {"Counter": {"path": "Counter.py", "source_path": str(tmp_path / "Counter.py")}},
    }))
    (tmp_path / "evidence.json").write_text('{"actual": false, "intended": true}')
    return tmp_path


def parse(raw, batch, **kwargs):
    return parse_decision(raw, batch, {"Counter": SOURCE.encode()}, ("repair",), **kwargs)


def previous(batch, value=True, *, authoring=False):
    regression = {
        "scope": ["Counter.inspect"],
        "initial_state": {"Counter": {"value": nested(value), "seq": 0}},
        "calls": [{"tool": "counter_inspect", "arguments": {"payload": nested(value)}}],
        "assertions": [{"target": "result", "call": 0, "path": [], "equals": nested(value)}],
    }
    if authoring:
        regression["authoring_member"] = "Counter"
        regression["calls"].append({"tool": "author_apply_changes", "mode": "seed", "arguments": {
            "edits": [{"env": "Counter", "op": "replace", "path": "/value", "value": nested(value)}],
        }})
    raw = asdict(EvolutionDecision(
        "repair", "Counter", "Return the documented payload without changing state",
        [{"path": "evidence.json", "detail": "The result differs from the required payload"}],
        ["Return the supplied payload"], ["Keep the stored value and get tool"], regression,
    ))
    # Every correction starts from a real accepted decision, not a partial guard-only fixture.
    return parse(raw, batch, allow_authoring=authoring)


def counter_correction(prior):
    raw = asdict(prior)
    raw["regression"]["scope"].append("AUTHORING_POLICY")
    raw["regression"]["assertions"].append({"target": "state", "path": ["Counter", "seq"], "equals": 1})
    return raw


@pytest.mark.parametrize("old,new", TYPE_DRIFT)
@pytest.mark.parametrize("wrap", [lambda value: value, nested], ids=["scalar", "nested"])
def test_assertion_literal_type_cannot_change(batch, old, new, wrap):
    prior = previous(batch)
    prior.regression["assertions"][0]["equals"] = wrap(old)
    prior = parse(asdict(prior), batch)
    raw = asdict(prior)
    raw["regression"]["assertions"][0]["equals"] = wrap(new)
    assert not _kept_assertions(prior.regression, raw["regression"])
    with pytest.raises(ModelOutputValidationError, match="validation correction"):
        parse(raw, batch, previous=prior)


@pytest.mark.parametrize("old,new", TYPE_DRIFT)
def test_shifted_assertion_requires_exact_nested_call_identity(batch, old, new):
    prior = previous(batch, old)
    raw = asdict(prior)
    raw["regression"]["calls"].insert(0, {"tool": "counter_get", "arguments": {}})
    raw["regression"]["calls"][1]["arguments"]["payload"] = nested(new)
    raw["regression"]["assertions"][0]["call"] = 1
    assert not _kept_assertions(prior.regression, raw["regression"])
    with pytest.raises(ModelOutputValidationError, match="validation correction"):
        parse(raw, batch, previous=prior)


@pytest.mark.parametrize("old,new", TYPE_DRIFT)
def test_same_index_call_parameters_remain_correctable(batch, old, new):
    prior = previous(batch, old)
    raw = asdict(prior)
    raw["regression"]["calls"][0]["arguments"]["payload"] = nested(new)
    assert _kept_assertions(prior.regression, raw["regression"])
    result = parse(raw, batch, previous=prior)
    assert result.regression == raw["regression"]


@pytest.mark.parametrize("change", ["path-pointer", "path-array", "shift", "preserve", "combined",
                                    "inherit-opening", "saved-opening", "review-scope", "key-order"])
def test_legitimate_corrections_keep_working(batch, change):
    prior = previous(batch)
    raw = asdict(prior)
    raw["reason"] = "Correct only the witness prerequisites"
    regression = raw["regression"]
    if change in ("path-pointer", "path-array", "combined"):
        regression["assertions"][0]["path"] = ["rows", 0] if change == "path-array" else "/rows/0"
    if change in ("shift", "combined", "key-order"):
        regression["calls"].insert(0, {"tool": "counter_get", "arguments": {}})
        regression["assertions"][0]["call"] = 1
    if change in ("preserve", "combined"):
        regression["assertions"].append({"target": "state", "path": ["Counter", "seq"],
                                         "equals": 0, "preserve": True})
    if change == "inherit-opening":
        del regression["initial_state"]
    elif change == "saved-opening":
        regression["initial_state"] = "saved"
    elif change == "review-scope":
        regression["scope"].append("Counter.get")
    elif change == "key-order":
        raw = reorder(raw)
    result = parse(raw, batch, previous=prior, scope_may_grow=change == "review-scope")
    assert result.reason == prior.reason
    expected = "saved" if change == "saved-opening" else prior.regression["initial_state"]
    assert result.regression["initial_state"] == expected


@pytest.mark.parametrize("change", ["target", "preserve", "drop", "append-correction", "append-numeric-preserve"])
def test_assertion_kind_removal_and_nonpreserve_append_are_rejected(batch, change):
    prior = previous(batch)
    raw = asdict(prior)
    assertions = raw["regression"]["assertions"]
    if change == "target":
        assertions[0]["target"] = "state"
        assertions[0]["path"] = ["Counter", "value"]
    elif change == "preserve":
        assertions[0]["preserve"] = True
    elif change == "drop":
        assertions.clear()
    else:
        assertions.append({"target": "state", "path": ["Counter", "seq"], "equals": 0,
                           **({"preserve": 1} if change == "append-numeric-preserve" else {})})
    assert not _kept_assertions(prior.regression, raw["regression"])
    with pytest.raises(ModelOutputValidationError, match="validation correction"):
        parse(raw, batch, previous=prior)


@pytest.mark.parametrize("old,new", TYPE_DRIFT)
def test_opening_keeps_exact_nested_json_types(batch, old, new):
    prior = previous(batch, old)
    raw = asdict(prior)
    raw["regression"]["initial_state"]["Counter"]["value"] = nested(new)
    with pytest.raises(ModelOutputValidationError, match="replace the opening"):
        parse(raw, batch, previous=prior)


@pytest.mark.parametrize("old,new", TYPE_DRIFT)
@pytest.mark.parametrize("changed", ["public-call", "authoring-call", "assertion-prefix", "opening"])
def test_counter_proof_cannot_bypass_exact_json_guards(batch, old, new, changed):
    prior = previous(batch, old, authoring=True)
    raw = counter_correction(prior)
    regression = raw["regression"]
    if changed == "public-call":
        regression["calls"][0]["arguments"]["payload"] = nested(new)
    elif changed == "authoring-call":
        regression["calls"][1]["arguments"]["edits"][0]["value"] = nested(new)
    elif changed == "assertion-prefix":
        regression["assertions"][0]["equals"] = nested(new)
    else:
        regression["initial_state"]["Counter"]["value"] = nested(new)
    with pytest.raises(ModelOutputValidationError, match="validation correction"):
        parse(raw, batch, previous=prior, allow_authoring=True)


@pytest.mark.parametrize("change", ["exact", "key-order", "inherit-opening", "saved-opening"])
def test_counter_proof_can_append_an_integer_state_assertion(batch, change):
    prior = previous(batch, authoring=True)
    raw = counter_correction(prior)
    if change == "key-order":
        raw = reorder(raw)
    elif change == "inherit-opening":
        del raw["regression"]["initial_state"]
    elif change == "saved-opening":
        raw["regression"]["initial_state"] = "saved"
    result = parse(raw, batch, previous=prior, allow_authoring=True)
    assert result.regression["assertions"][-1]["equals"] == 1
    assert result.regression["scope"] == ["Counter.inspect", "AUTHORING_POLICY"]
    assert result.reason == prior.reason


@pytest.mark.parametrize("expected", [True, 1.0, "1", None])
def test_counter_proof_append_requires_integer_not_just_equal_value(batch, expected):
    prior = previous(batch, authoring=True)
    raw = counter_correction(prior)
    raw["regression"]["assertions"][-1]["equals"] = expected
    with pytest.raises(ModelOutputValidationError, match="validation correction"):
        parse(raw, batch, previous=prior, allow_authoring=True)


@pytest.mark.parametrize("encoded", [False, True], ids=["object", "json"])
@pytest.mark.parametrize("findings", ["missing", None])
def test_review_requires_explicit_nonnull_findings(encoded, findings):
    raw = {"reason": "No defects identified"}
    if findings != "missing":
        raw["findings"] = findings
    with pytest.raises(ModelOutputValidationError, match="findings"):
        parse_review(json.dumps(raw) if encoded else raw)


@pytest.mark.parametrize("encoded", [False, True], ids=["object", "json"])
def test_review_explicit_empty_findings_approves(encoded):
    raw = {"reason": "No defects identified", "findings": [], "owner": "code"}
    result = parse_review(json.dumps(raw) if encoded else raw)
    assert result == {"verdict": "approve", "owner": None, "findings": [], "reason": raw["reason"]}


@pytest.mark.parametrize("owner", ["critique", "code", None, "solver", ""])
def test_blocking_review_requires_valid_owner(owner):
    raw = {"reason": "The repair changes unrelated behavior", "owner": owner, "findings": [
        {"claim": "The get tool now mutates state", "cite": "Counter.get in revision.diff", "blocking": True},
    ]}
    if owner in ("critique", "code"):
        result = parse_review(raw)
        assert result["verdict"] == "reject" and result["owner"] == owner
    else:
        with pytest.raises(ModelOutputValidationError, match="owner"):
            parse_review(raw)


def test_nonblocking_note_still_needs_no_citation_or_owner():
    raw = {"reason": "The repair is sufficient", "findings": [
        {"claim": "The documentation could include another example", "blocking": False},
    ]}
    result = parse_review(raw)
    assert result["verdict"] == "approve" and result["owner"] is None


@pytest.mark.parametrize("expected,passed", [(1, True), (1.0, True), (True, False), (1.5, False)])
def test_runtime_numeric_equality_is_not_assertion_literal_editability(batch, expected, passed):
    prior = previous(batch, 1)
    regression = deepcopy(prior.regression)
    regression["assertions"][0]["equals"] = nested(expected)
    manager = _manager(batch, "Counter", batch / "Counter.py", batch, "numeric")
    try:
        result = _witness(manager, regression, regression_opening(manager, regression))
    finally:
        manager.shutdown()
    assert result["passed"] is passed, result
    # Runtime accepts integral floats by value, but a correction cannot rewrite that literal's type.
    assert _kept_assertions(prior.regression, regression) is (type(expected) is int)

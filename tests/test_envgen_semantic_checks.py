"""Admission probes cover successful writes and legal boundaries, without authoring permissions."""
import copy
import json
import pytest

from src.gen.env_gen.checks import (
    _boundary_values, _probe, _state_round_trip_problem, _utc_alias_values, probe_judge_calls, run_checks,
)
from src.tools.tool_manager import ToolManager


SOURCE = '''
from typing import Optional
import math
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class Hours(BaseModel):
    value: Optional[float] = Field(default=None, gt=0, description="Positive recorded hours")
    phase: int = Field(default=0, ge=0, description="Workflow phase")
    notes: str = Field(default="", description="Retained text")

DATABASE_SCHEMA = [Hours]

def validate_authoring(before, after, mode):
    if before != after:
        raise ValueError("Authoring cannot edit public workflow data")

class HoursDesk:
    def __init__(self, config: dict):
        self.config = Hours(**config)

    @tool
    def record_hours(self, hours: float) -> dict:
        """Record positive work hours.

        Args:
            hours: Positive work hours.

        Returns:
            The recorded value and phase.
        """
        if not math.isfinite(hours):
            return {"error": "hours must be finite"}
        if hours <= 0:
            return {"error": "hours must be positive"}
        self.config.value = VALUE
        return {"value": self.config.value, "phase": self.config.phase}

    @tool
    def advance_phase(self) -> dict:
        """Move to the next workflow phase.

        Returns:
            The new phase.
        """
        self.config.phase += 1
        return {"phase": self.config.phase}

TOOL_CLASS = HoursDesk
'''


def manager(tmp_path, value="float(hours)"):
    path = tmp_path / "HoursDesk.py"
    path.write_text(SOURCE.replace("VALUE", value))
    result = ToolManager(check_determinism=False, builtin_config_path="")
    assert result.register_server("HoursDesk", str(path))
    return result


def test_small_positive_boundary_detects_rounding_into_invalid_state(tmp_path):
    tools = manager(tmp_path, "round(float(hours), 1)")
    try:
        findings = run_checks(tools, "HoursDesk")
        assert any("record_hours(hours=0.01)" in finding and "cannot round-trip" in finding
                   and "greater than 0" in finding for finding in findings)
    finally:
        tools.shutdown()


def test_valid_precision_and_controlled_domain_refusals_remain_legal(tmp_path):
    tools = manager(tmp_path, "float(hours)")
    try:
        assert run_checks(tools, "HoursDesk") == []
        # Refusing values below the supported precision is a valid API contract.
        path = tmp_path / "HoursDesk.py"
        path.write_text(path.read_text().replace("if hours <= 0:", "if hours < 0.1:"))
        tools.unregister_server("HoursDesk")
        assert tools.register_server("HoursDesk", str(path))
        assert run_checks(tools, "HoursDesk") == []
    finally:
        tools.shutdown()


def test_every_replayed_write_is_checked_not_just_the_first_per_tool(tmp_path):
    tools = manager(tmp_path, "0.0 if self.config.phase >= 3 else float(hours)")
    ledger = []
    for _ in range(4):
        ledger.extend([{"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 1.0}},
                       {"tool_name": "hoursdesk_advance_phase", "arguments": {}}])
    try:
        findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), ledger)
        assert any("record_hours" in finding and "cannot round-trip" in finding for finding in findings)
    finally:
        tools.shutdown()


def test_a_successful_finite_input_that_overflows_storage_is_a_strict_json_finding(tmp_path):
    tools = manager(tmp_path, "float(hours) * 1e308")
    try:
        findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
            {"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 2.0}},
        ])
        assert any("record_hours" in finding and "saved state is not strict JSON" in finding
                   for finding in findings)
    finally:
        tools.shutdown()


def test_argument_boundaries_reach_more_than_the_first_success_state(tmp_path):
    tools = manager(tmp_path, "0.0 if self.config.phase == 1 and hours < 0.1 else float(hours)")
    ledger = [{"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 1.0}},
              {"tool_name": "hoursdesk_advance_phase", "arguments": {}},
              {"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 1.0}}]
    try:
        assert run_checks(tools, "HoursDesk") == []
        findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), ledger)
        assert any("record_hours(hours=0.01)" in finding and "cannot round-trip" in finding
                   for finding in findings)
    finally:
        tools.shutdown()


def test_schema_round_trip_preserves_the_snapshot_and_never_applies_authoring_permissions(tmp_path):
    tools = manager(tmp_path)
    try:
        initial = tools.default_world("HoursDesk")
        changed = {**initial, "value": 1.0}
        assert _state_round_trip_problem(tools, "HoursDesk", changed) is None
        assert changed == {**initial, "value": 1.0}
        # The authoring hook forbids this transition; public writes are still valid.
        with pytest.raises(ValueError, match="Authoring cannot"):
            tools.validate_authoring("HoursDesk", initial, changed, "advance")
        assert run_checks(tools, "HoursDesk") == []
    finally:
        tools.shutdown()


def test_noncanonical_saved_values_are_findings_and_checker_errors_are_unassessed(tmp_path, monkeypatch):
    tools = manager(tmp_path, "int(hours)")
    try:
        assert "reload changes the saved representation" in _state_round_trip_problem(
            tools, "HoursDesk", {"value": 1, "phase": 0, "notes": ""})
        def broken(_env, state):
            state["phase"] = 999
            raise RuntimeError("validator unavailable")
        monkeypatch.setattr(tools, "canonicalize_config", broken)
        snapshot = tools.default_world("HoursDesk")
        original = copy.deepcopy(snapshot)
        with pytest.raises(RuntimeError, match="validator unavailable"):
            _state_round_trip_problem(tools, "HoursDesk", snapshot)
        with pytest.raises(RuntimeError, match="validator unavailable"):
            run_checks(tools, "HoursDesk")
        assert snapshot == original
    finally:
        tools.shutdown()


@pytest.mark.parametrize("refused", [False, True])
def test_type_only_writes_are_not_hidden_by_python_numeric_equality(tmp_path, refused):
    source = SOURCE.replace('    phase: int =', '    flag: bool = Field(default=False, description="Workflow flag")\n    phase: int =')
    source = source.replace("self.config.value = VALUE", "self.config.flag = 0")
    if refused:
        source = source.replace('return {"value": self.config.value, "phase": self.config.phase}',
                                'return {"error": "failed after write"}')
    path = tmp_path / "HoursDesk.py"
    path.write_text(source)
    tools = ToolManager(check_determinism=False, builtin_config_path="")
    assert tools.register_server("HoursDesk", str(path))
    try:
        with pytest.warns(UserWarning, match="Pydantic serializer warnings"):
            findings = run_checks(tools, "HoursDesk")
            replay = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
                {"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 1.0}},
            ])
        expected = "refused" if refused else "cannot round-trip"
        assert any(expected in finding and "record_hours" in finding for finding in findings)
        assert any(expected in finding and "record_hours" in finding for finding in replay)
    finally:
        tools.shutdown()


def test_replay_does_not_blame_later_tools_for_a_refused_call_that_corrupted_state(tmp_path):
    source = SOURCE.replace("VALUE", "0.0").replace(
        'return {"value": self.config.value, "phase": self.config.phase}',
        'return {"error": "failed after write"}',
    )
    path = tmp_path / "HoursDesk.py"
    path.write_text(source)
    tools = ToolManager(check_determinism=False, builtin_config_path="")
    assert tools.register_server("HoursDesk", str(path))
    try:
        findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
            {"tool_name": "hoursdesk_record_hours", "arguments": {"hours": 1.0}},
            {"tool_name": "hoursdesk_advance_phase", "arguments": {}},
        ])
        assert any("refused" in finding and "record_hours" in finding for finding in findings)
        assert not any("advance_phase" in finding for finding in findings)
    finally:
        tools.shutdown()


def test_numeric_boundaries_follow_declared_type_enum_range_and_precision():
    assert _boundary_values({"type": "number"}) == [0.01, 0.1]
    assert _boundary_values({"type": "integer"}) == []
    assert _boundary_values({"type": "number", "enum": [0.01, 1.0]}) == []
    assert _boundary_values({"type": "number", "minimum": 0.1}) == [0.1]
    assert _boundary_values({"type": "number", "exclusiveMinimum": 0.01, "maximum": 0.1}) == [0.1]
    assert _boundary_values({"type": "number", "multipleOf": 0.1}) == [0.1]


@pytest.mark.parametrize("value,expected", [
    ("2026-07-20T13:20:00Z", ["2026-07-20T13:20:00+00:00"]),
    ("2026-07-20T13:20:00+00:00", ["2026-07-20T13:20:00Z"]),
    ("2026-07-20T13:20:00.123456789Z", ["2026-07-20T13:20:00.123456789+00:00"]),
    ("2026-07-20T13:20:00.123456789+00:00", ["2026-07-20T13:20:00.123456789Z"]),
    ("2026-07-20", []), ("2026-07-20T13:20:00", []), ("not a date", []),
    ("2026-02-30T13:20:00Z", []), (None, []), (123, []),
    ("2026-07-20T13:20:00+02:00", []),
    ("2026-07-20T13:20:00+0000", []), ("2026-07-20T13:20:00-00:00", []),
])
def test_utc_alias_is_one_suffix_only_variant_without_precision_loss(value, expected):
    assert _utc_alias_values("tested_at", {"type": "string"}, value) == expected


@pytest.mark.parametrize("name,spec,eligible", [
    ("tested_at", {"type": "string"}, True),
    ("receivedAt", {"type": "string"}, True),
    ("value", {"type": "string", "format": "date-time"}, True),
    ("value", {"anyOf": [{"type": "string", "format": "date-time"}, {"type": "null"}]}, True),
    ("notes", {"type": "string", "description": "ISO 8601 date-time observation."}, False),
    ("reference_id", {"type": "string"}, False),
    ("time_zone", {"type": "string"}, False),
    ("tested_at", {"type": "number"}, False),
    ("tested_at", {"type": "string", "enum": ["2026-07-20T13:20:00Z"]}, False),
])
def test_utc_alias_uses_existing_name_or_schema_detection_only(name, spec, eligible):
    assert bool(_utc_alias_values(name, spec, "2026-07-20T13:20:00Z")) is eligible


TEMPORAL_SOURCE = '''
from datetime import datetime
from typing import List
from pydantic import BaseModel, Field
from src.utils.decorator import tool

STAMP = "2026-07-20T13:20:00Z"

class Events(BaseModel):
    times: List[str] = Field(default_factory=lambda: [STAMP], description="Retained same-event versions")

DATABASE_SCHEMA = [Events]

def validate_state(state):
    values = state["times"]
    if any(IDENTITY for value in values):
        raise ValueError("retained event identity changed")

class EventDesk:
    def __init__(self, config):
        self.config = Events(**config)

    @tool
    def record_event(self, value: int, event_at: str) -> dict:
        """Record another version of the same physical event.

        Args:
            value: Positive measurement.
            event_at: ISO 8601 timestamp of the observed event.

        Returns:
            The recorded timestamp or a native refusal.
        """
        if value < 0:
            return {"error": "negative measurement"}
        try:
            moment = datetime.fromisoformat(event_at.replace("Z", "+00:00"))
        except ValueError:
            return {"error": "invalid timestamp"}
        if moment.tzinfo is None or moment != datetime.fromisoformat(STAMP.replace("Z", "+00:00")):
            return {"error": "different event"}
        VARIANT_REFUSAL
        self.config.times.append(event_at)
        return {"event_at": event_at}

TOOL_CLASS = EventDesk
'''


def temporal_manager(tmp_path, mode="invalid", parameter="event_at", tool="record_event"):
    identity = 'value != values[0]' if mode != "valid" else (
        'datetime.fromisoformat(value.replace("Z", "+00:00")) '
        '!= datetime.fromisoformat(values[0].replace("Z", "+00:00"))')
    refusal = "pass"
    if mode == "refuse":
        refusal = 'if not event_at.endswith("Z"):\n            return {"error": "Z required"}'
    elif mode == "partial":
        refusal = ('if not event_at.endswith("Z"):\n            self.config.times.append(event_at)'
                   '\n            return {"error": "failed after write"}')
    source = TEMPORAL_SOURCE.replace("IDENTITY", identity).replace("VARIANT_REFUSAL", refusal)
    if mode in {"noop", "rejected"}:
        source = source.replace('self.config.times.append(event_at)', 'pass')
    if mode == "rejected":
        source = source.replace('return {"event_at": event_at}', 'return {"error": "not permitted"}')
    source = source.replace("event_at", parameter).replace("record_event", tool)
    path = tmp_path / "EventDesk.py"
    path.write_text(source)
    tools = ToolManager(check_determinism=False, builtin_config_path="")
    assert tools.register_server("EventDesk", str(path))
    return tools


def test_utc_alias_accepted_write_exposes_own_hook_failure_after_valid_baseline(tmp_path):
    tools = temporal_manager(tmp_path)
    try:
        findings = probe_judge_calls(tools, "EventDesk", tools.default_world("EventDesk"), [
            {"tool_name": "eventdesk_record_event", "arguments": {"value": 1, "event_at": "2026-07-20T13:20:00Z"}},
        ])
        assert any('record_event(event_at="2026-07-20T13:20:00+00:00"' in finding
                   and "state invariant check raised ValueError: retained event identity changed" in finding
                   for finding in findings)
        # The earlier value=-1 candidate refuses without writes; it must not disable the later UTC probe.
    finally:
        tools.shutdown()


@pytest.mark.parametrize("mode", ["valid", "refuse"])
def test_utc_alias_valid_state_and_atomic_native_refusal_are_both_legal(tmp_path, mode):
    tools = temporal_manager(tmp_path, mode)
    observed = []
    original = tools.call_tool

    def capture(client, name, arguments):
        before = tools.get_config(client)
        result = original(client, name, arguments)
        observed.append((arguments, result, before == tools.get_config(client)))
        return result

    tools.call_tool = capture
    try:
        assert probe_judge_calls(tools, "EventDesk", tools.default_world("EventDesk"), [
            {"tool_name": "eventdesk_record_event", "arguments": {"value": 1, "event_at": "2026-07-20T13:20:00Z"}},
        ]) == []
        aliases = [(json.loads(args) if isinstance(args, str) else args, result, atomic)
                   for args, result, atomic in observed if "+00:00" in str(args)]
        assert len(aliases) == 1
        assert ("error" in json.loads(aliases[0][1])) is (mode == "refuse")
        assert aliases[0][2] is (mode == "refuse")
    finally:
        tools.shutdown()


def test_utc_alias_refusal_that_writes_uses_existing_atomicity_finding(tmp_path):
    tools = temporal_manager(tmp_path, "partial")
    try:
        findings = probe_judge_calls(tools, "EventDesk", tools.default_world("EventDesk"), [
            {"tool_name": "eventdesk_record_event", "arguments": {"value": 1, "event_at": "2026-07-20T13:20:00Z"}},
        ])
        assert any('record_event(event_at="2026-07-20T13:20:00+00:00"' in finding
                   and "refused but changed" in finding for finding in findings)
    finally:
        tools.shutdown()


@pytest.mark.parametrize("mode,tool,parameter", [
    ("noop", "record_event", "event_at"),
    ("rejected", "record_event", "event_at"),
    ("noop", "lookup_event", "event_at"),
    ("valid", "record_event", "notes"),
    ("valid", "record_event", "reference_id"),
])
def test_utc_alias_skips_nonwriting_refused_read_and_nondate_contexts(tmp_path, mode, tool, parameter):
    tools = temporal_manager(tmp_path, mode, parameter, tool)
    arguments = []
    original = tools.call_tool

    def capture(client, name, args):
        arguments.append(args)
        return original(client, name, args)

    tools.call_tool = capture
    try:
        assert _probe(tools, "EventDesk", [(tools.default_world("EventDesk"), f"eventdesk_{tool}",
                                          {"value": 1, parameter: "2026-07-20T13:20:00Z"})]) == []
        assert not any("+00:00" in str(args) for args in arguments)
    finally:
        tools.shutdown()


def test_large_world_is_not_a_post_code_admission_limit(tmp_path):
    tools = manager(tmp_path)
    try:
        original = tools.default_world
        tools.default_world = lambda env: {**original(env), "notes": "x" * 40000}
        assert run_checks(tools, "HoursDesk") == []
    finally:
        tools.shutdown()


@pytest.mark.parametrize("optional", [False, True])
@pytest.mark.parametrize("numeric_type", ["float", "int"])
def test_nonfinite_probes_follow_floating_point_type_and_optional_args(tmp_path, optional, numeric_type):
    source = SOURCE.replace("VALUE", "float(hours)").replace(
        '        if not math.isfinite(hours):\n            return {"error": "hours must be finite"}\n', "",
    )
    source = source.replace("hours: float", f"hours: {numeric_type}")
    if optional:
        source = source.replace(f"hours: {numeric_type}", f"hours: Optional[{numeric_type}] = None").replace(
            "        if hours <= 0:", "        if hours is None:\n            hours = 1.0\n        if hours <= 0:",
        )
    path = tmp_path / "HoursDesk.py"
    path.write_text(source)
    tools = ToolManager(check_determinism=False, builtin_config_path="")
    assert tools.register_server("HoursDesk", str(path))
    try:
        findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
            {"tool_name": "hoursdesk_record_hours", "arguments": {} if optional else {"hours": 1.0}},
        ])
        if numeric_type == "float":
            assert any("non-finite" in finding and "record_hours(hours=NaN)" in finding for finding in findings)
            assert any("saved state is not strict JSON" in finding for finding in findings)
        else:
            assert findings == []
    finally:
        tools.shutdown()


@pytest.mark.parametrize("description,baseline,expected", [
    ("Measured value as a number such as 11.2, encoded as text.", "1.25", True),
    ("Numeric work hours encoded as text.", "2", True),
    ("External reference, preserved as supplied.", "123", False),
    ("Serial number.", "123", False),
    ("Measured value as a number such as 11.2, encoded as text.", "Absent", False),
])
def test_numeric_text_probes_require_both_numeric_meaning_and_a_finite_success(tmp_path, description, baseline, expected):
    source = SOURCE.replace("hours: float", "hours: str").replace("Positive work hours.", description)
    start = source.index("        if not math.isfinite(hours):")
    end = source.index("\n    @tool\n    def advance_phase", start)
    source = source[:start] + '''        if not hours:
            return {"error": "hours cannot be empty"}
        self.config.notes = hours
        return {"notes": self.config.notes}
''' + source[end:]
    path = tmp_path / "HoursDesk.py"
    path.write_text(source)
    tools = ToolManager(check_determinism=False, builtin_config_path="")
    assert tools.register_server("HoursDesk", str(path))
    try:
        findings = probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
            {"tool_name": "hoursdesk_record_hours", "arguments": {"hours": baseline}},
        ])
        assert any("non-finite" in finding for finding in findings) is expected
        if expected:
            assert any('record_hours(hours="nan")' in finding and 'record_hours(hours="1e309")' in finding
                       for finding in findings)
        else:
            assert findings == []
    finally:
        tools.shutdown()


def test_numeric_looking_ids_are_not_nonfinite_probes(tmp_path):
    source = SOURCE.replace("hours: float", "reference_id: str").replace(
        "Positive work hours.", "Numeric identifier supplied by the source.",
    ).replace("            hours: ", "            reference_id: ")
    start = source.index("        if not math.isfinite(hours):")
    end = source.index("\n    @tool\n    def advance_phase", start)
    source = source[:start] + '''        if reference_id == "zz_unknown_404":
            return {"error": "unknown reference"}
        self.config.notes = reference_id
        return {"notes": self.config.notes}
''' + source[end:]
    path = tmp_path / "HoursDesk.py"
    path.write_text(source)
    tools = ToolManager(check_determinism=False, builtin_config_path="")
    assert tools.register_server("HoursDesk", str(path))
    try:
        assert probe_judge_calls(tools, "HoursDesk", tools.default_world("HoursDesk"), [
            {"tool_name": "hoursdesk_record_hours", "arguments": {"reference_id": "123"}},
        ]) == []
    finally:
        tools.shutdown()

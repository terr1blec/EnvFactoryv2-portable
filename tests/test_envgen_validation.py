import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace

import hashlib

from src.gen.env_gen import CandidateRevision
from src.gen.env_gen.evolve import _witness_problem
from src.gen.env_gen.validation import (_manager as _frozen_manager, _recorded_calls, baseline_findings,
    changed_definitions, repair_scope, validate_candidate)
from src.gen.query_gen.execute import replay_public_calls
from src.tools.tool_manager import ToolManager
import pytest

import src.gen.env_gen as module
from src.gen.env_gen import EnvGen, EnvGenMode, EnvGenState, REPORT_SECTIONS, _missing_research_sections

from src.gen.env_gen.state import validate_judge_output
from src.gen.env_gen.validation import reusable_tool_names
from src.tools.tool_validation import ToolValidationError, validate_env_file


def _checks(ids, *, decisions=None, evidence=None, feedback=None):
    decisions = decisions or {}
    evidence = evidence or {}
    feedback = feedback or {}
    checks = []
    for check_id in ids:
        decision = decisions.get(check_id, True)
        item = {
            "id": check_id,
            "decision": decision,
            "evidence": evidence.get(check_id, f"evidence for {check_id}"),
        }
        if decision is False:
            item["feedback"] = feedback.get(
                check_id,
                f"fix {check_id}",
            )
        checks.append(item)
    return checks


def _ledger():
    return [
        {
            "tool_name": "example_read",
            "arguments": "{}",
            "result": '{"ok": true}',
            "outcome": "success",
            "before_state_hash": "before",
            "after_state_hash": "after",
        },
        {
            "tool_name": "example_reject",
            "arguments": '{"invalid": true}',
            "result": '{"error": "invalid input"}',
            "outcome": "rejected",
            "before_state_hash": "unchanged",
            "after_state_hash": "unchanged",
        },
    ]


def _validate(output, expected):
    return validate_judge_output(
        output,
        expected,
        tool_ledger=_ledger(),
        expected_tool_names=[],
    )


@pytest.mark.parametrize("order", [["S1", "S2", "G1"], ["G1", "S2", "S1"]])
def test_complete_structured_results_pass(order):
    expected = ["S1", "S2", "G1"]
    items, decision, feedback = _validate(
        {"results": _checks(order)},
        expected,
    )

    assert decision
    assert feedback == ""
    assert set(items) == set(expected)




def test_legacy_checklist_cannot_gate_production_acceptance():
    with pytest.raises(ValueError, match="JSON array"):
        _validate(
            {
                "results": "[S1] PASS - claimed evidence",
            },
            ["S1"],
        )


def test_complete_fail_is_routeable_but_cannot_pass():
    items, decision, feedback = _validate(
        {"results": _checks(["S1", "S2"], decisions={"S2": False})},
        ["S1", "S2"],
    )

    assert not decision
    assert items["S2"]["decision"] is False
    assert feedback == "[S2] fix S2"


@pytest.mark.parametrize("decision", ["pass", "fail", None])
def test_non_boolean_decisions_are_rejected(decision):
    with pytest.raises(ValueError, match="true or false"):
        _validate(
            {"results": _checks(["S1"], decisions={"S1": decision})},
            ["S1"],
        )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (_checks(["S1"]), ["S1", "S2"]),
        (_checks(["S1", "S1"]), ["S1"]),
        (_checks(["S1", "Z9"]), ["S1"]),
        (_checks(["S1"], evidence={"S1": ""}), ["S1"]),
        ([{**_checks(["S1"])[0], "score": 1}], ["S1"]),
        ([{"check_id": "S1", "decision": True, "reason": "verified"}], ["S1"]),
        (
            [{"id": "S1", "decision": True, "evidence": ["verified"]}],
            ["S1"],
        ),
    ],
)
def test_structural_defects_fail_closed(raw, expected):
    with pytest.raises(ValueError, match="invalid"):
        _validate({"results": raw}, expected)






@pytest.mark.parametrize("feedback", ["", "  ", None])
def test_false_decision_requires_nonempty_feedback(feedback):
    checks = _checks(["S1"], decisions={"S1": False})
    checks[0]["feedback"] = feedback
    with pytest.raises(ValueError, match="requires feedback"):
        _validate({"results": checks}, ["S1"])




def test_true_decision_rejects_substantive_feedback():
    checks = _checks(["S1"])
    checks[0]["feedback"] = "This passed but needs repair."
    with pytest.raises(ValueError, match="omit feedback"):
        _validate({"results": checks}, ["S1"])




def test_production_evidence_rejects_extra_fields():
    # Extra fields (like the retired call_ids receipts) fail closed.
    forged = _checks(["L1"])
    forged[0]["call_ids"] = ["old-attempt:call_9999"]
    with pytest.raises(ValueError, match="unexpected fields"):
        _validate({"results": forged}, ["L1"])


def test_l1_requires_successful_coverage_of_every_tool():
    with pytest.raises(ValueError, match="every tool"):
        validate_judge_output(
            {"results": _checks(["L1"])},
            ["L1"],
            tool_ledger=_ledger(),
            expected_tool_names=["example_read", "example_write"],
        )


def test_rejudge_can_reuse_previous_live_passes_without_new_calls():
    expected = ["L1", "L3", "L5"]
    _items, decision, feedback = validate_judge_output(
        {"results": _checks(expected)},
        expected,
        tool_ledger=[],
        expected_tool_names=["example_read", "example_write"],
        prior_passed_ids=set(expected),
        prior_successful_tool_names={"example_read", "example_write"},
    )

    assert decision
    assert feedback == ""


_REUSE_SOURCE = '''VALUE = 1
class State:
    count = 0
class Example:
    def __init__(self, config):
        self.config = config
    def _shared(self):
        return VALUE
    @tool
    def read(self):
        return self._shared()
    @tool
    def export(self):
        return self._shared() + 1
    @tool
    def unrelated(self):
        return 7
'''


@pytest.mark.parametrize("old,new,expected", [
    ("+ 1", "+ 2", {"example_read", "example_unrelated"}),
    ("return VALUE", "return VALUE + 1", {"example_unrelated"}),
    ("VALUE = 1", "VALUE = 2", set()),
    ("count = 0", "count = 1", set()),
    ("self.config = config", "self.config = dict(config)", set()),
    ("return 7", 'return getattr(self, "_shared")()', set()),
])
def test_l1_reuse_invalidates_changed_tools_shared_helpers_and_world_definitions(old, new, expected):
    assert reusable_tool_names("Example", _REUSE_SOURCE, _REUSE_SOURCE.replace(old, new)) == expected


def test_l1_reuse_fails_closed_for_unparseable_sources():
    assert reusable_tool_names("Example", "unparseable source", _REUSE_SOURCE) == set()


@pytest.mark.parametrize("reference", [
    "alias = self\n        return alias._shared()",
    "method = Example._shared\n        return method(self)",
    "return type(self)._shared(self)",
    'return vars(type(self))["_shared"](self)',
])
def test_l1_reuse_does_not_hide_helper_changes_behind_indirect_dispatch(reference):
    baseline = _REUSE_SOURCE.replace("return self._shared()", reference)
    candidate = baseline.replace("return VALUE", "return VALUE + 1")
    assert reusable_tool_names("Example", baseline, candidate) == set()


def test_l1_reuse_does_not_discard_an_overwritten_property_getter():
    baseline = '''class Example:
    @property
    def value(self):
        return 1
    @value.setter
    def value(self, value):
        self._value = value
    @tool
    def read(self):
        return self.value
'''
    assert reusable_tool_names("Example", baseline, baseline.replace("return 1", "return 2")) == set()


def test_l3_requires_unchanged_state_probe():
    assert _validate({"results": _checks(["L3"])}, ["L3"])[1]

    mutating_only = [
        entry for entry in _ledger()
        if entry["outcome"] == "success"
    ]
    with pytest.raises(ValueError, match="state hash remained unchanged"):
        validate_judge_output(
            {"results": _checks(["L3"])},
            ["L3"],
            tool_ledger=mutating_only,
            expected_tool_names=[],
        )


def test_reused_l3_pass_still_rejects_new_partial_write_evidence():
    with pytest.raises(ValueError, match="rejected call changed state"):
        validate_judge_output(
            {"results": _checks(["L3"])},
            ["L3"],
            tool_ledger=[
                {
                    "tool_name": "example_commit",
                    "arguments": '{"id": 1}',
                    "outcome": "rejected",
                    "before_state_hash": "before",
                    "after_state_hash": "partial",
                }
            ],
            prior_passed_ids={"L3"},
        )


def test_l3_rejects_partial_write_even_with_another_safe_rejection():
    ledger = [
        {
            "tool_name": "example_commit",
            "arguments": '{"id": 1}',
            "result": '{"error": "rejected after write"}',
            "outcome": "rejected",
            "before_state_hash": "before",
            "after_state_hash": "partially-written",
        },
        _ledger()[1],
    ]

    with pytest.raises(ValueError, match="rejected call changed state"):
        validate_judge_output(
            {"results": _checks(["L3"])},
            ["L3"],
            tool_ledger=ledger,
            expected_tool_names=[],
        )


def test_l3_duplicate_probe_requires_an_initial_mutation():
    duplicate_reads = [
        {
            "tool_name": "example_read",
            "arguments": '{"id": 1}',
            "result": '{"id": 1}',
            "outcome": "success",
            "before_state_hash": "same",
            "after_state_hash": "same",
        },
        {
            "tool_name": "example_read",
            "arguments": '{"id": 1}',
            "result": '{"id": 1}',
            "outcome": "success",
            "before_state_hash": "same",
            "after_state_hash": "same",
        },
    ]

    with pytest.raises(ValueError, match="state hash remained unchanged"):
        validate_judge_output(
            {"results": _checks(["L3"])},
            ["L3"],
            tool_ledger=duplicate_reads,
            expected_tool_names=[],
        )


def test_l3_accepts_a_repeated_mutation_that_becomes_a_noop():
    repeated_commit = [
        {
            "tool_name": "example_commit",
            "arguments": '{"id": 1}',
            "result": '{"status": "committed"}',
            "outcome": "success",
            "before_state_hash": "before",
            "after_state_hash": "committed",
        },
        {
            "tool_name": "example_commit",
            "arguments": '{"id": 1}',
            "result": '{"status": "already committed"}',
            "outcome": "success",
            "before_state_hash": "committed",
            "after_state_hash": "committed",
        },
    ]

    assert validate_judge_output(
        {"results": _checks(["L3"])},
        ["L3"],
        tool_ledger=repeated_commit,
        expected_tool_names=[],
    )[1]


def test_l5_requires_rejected_invalid_input():
    assert _validate({"results": _checks(["L5"])}, ["L5"])[1]

    accepted_only = [
        entry for entry in _ledger()
        if entry["outcome"] == "success"
    ]
    with pytest.raises(ValueError, match="rejected"):
        validate_judge_output(
            {"results": _checks(["L5"])},
            ["L5"],
            tool_ledger=accepted_only,
            expected_tool_names=[],
        )


def test_live_pass_requires_calls_in_this_attempt():
    with pytest.raises(ValueError, match="made no tool calls"):
        validate_judge_output(
            {"results": _checks(["S1", "L2"])},
            ["S1", "L2"],
            tool_ledger=[],
            expected_tool_names=[],
        )

    # A static-only audit and a live FAIL settled from source both stand without calls.
    _items, static_ok, _feedback = validate_judge_output(
        {"results": _checks(["S1"])},
        ["S1"],
        tool_ledger=[],
        expected_tool_names=[],
    )
    assert static_ok
    _items, live_fail, _feedback = validate_judge_output(
        {
            "results": _checks(
                ["L2"],
                decisions={"L2": False},
                feedback={"L2": "confirmed source defect"},
            ),
        },
        ["L2"],
        tool_ledger=[],
        expected_tool_names=[],
    )
    assert not live_fail


_CONTRACT_ENV = '''
from pydantic import BaseModel, Field

from src.utils.decorator import tool


class State(BaseModel):
    count: int = Field(default=0, description="Counter.")


class ContractEnv:
    def __init__(self, config: dict):
        self.config = State(**config)

    @tool
    def listed_tool(self, amount: int = 1) -> dict:
        """Increment the counter.

        Args:
            amount: Amount to add.

        Returns:
            The updated counter.
        """
        self.config.count += amount
        return {"count": self.config.count}

    @tool
    def extra_tool(self) -> dict:
        """Read the counter.

        Returns:
            The current counter.
        """
        return {"count": self.config.count}


DATABASE_SCHEMA = [State]
TOOL_CLASS = ContractEnv
'''


def test_code_tool_count_is_bounded(tmp_path):
    path = tmp_path / "ContractEnv.py"
    path.write_text(_CONTRACT_ENV, encoding="utf-8")

    result = validate_env_file(
        "ContractEnv",
        str(path),
        check_determinism=False,
        max_tools=2,
    )
    assert set(result.tools) == {"listed_tool", "extra_tool"}

    with pytest.raises(ToolValidationError, match="Too many public tools"):
        validate_env_file(
            "ContractEnv",
            str(path),
            check_determinism=False,
            max_tools=1,
        )


def test_final_audit_with_feedback_on_a_pass_is_a_failure():
    checks = _checks(["G1"])
    checks[0]["feedback"] = "Expired records cannot be voided"
    with pytest.raises(ValueError, match="omit feedback"):
        _validate({"results": checks}, ["G1"])
    # The step budget is spent, so the named defect stands instead of aborting the run
    items, decision, feedback = validate_judge_output(
        {"results": checks}, ["G1"], tool_ledger=_ledger(), expected_tool_names=[], final=True,
    )
    assert not decision and items["G1"]["decision"] is False
    assert "cannot be voided" in feedback


def test_authoring_policy_dict_of_lists_is_named():
    from src.tools.world_author import WorldAuthor

    class Manager:
        def authoring_policy(self, _env):
            return {"seed": {"orders": ["/orders"]}}

    with pytest.raises(ValueError, match="flat list of JSON-pointer strings"):
        WorldAuthor(Manager(), {"Env": {"orders": {}}}, ["Env"], "seed")


_TIME_ENV = '''
from datetime import datetime
from typing import Dict
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class Row(BaseModel):
    row_id: str = Field(..., description="Row ID")
    {row_extra}

class State(BaseModel):
    current_time: str = Field(default="2025-01-01T00:00:00Z", description="Clock")
    rows: Dict[str, Row] = Field(default_factory=dict, description="Rows")

DATABASE_SCHEMA = [Row, State]

class TimeEnv:
    def __init__(self, config: dict):
        self.config = State(**config)
        {seed}

    @tool
    def clock_minutes(self, value: str = "09:30") -> dict:
        """Minutes since midnight of a time of day.

        Args:
            value: Time of day.

        Returns:
            The minutes.
        """
        t = datetime.strptime(value, "%H:%M").time()
        return {"minutes": t.hour * 60 + t.minute, "iso": datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00")).time().isoformat()}

TOOL_CLASS = TimeEnv
'''


def _time_env(tmp_path, *, seed="pass", row_extra="pass"):
    path = tmp_path / "TimeEnv.py"
    path.write_text(_TIME_ENV.replace("{seed}", seed).replace("{row_extra}", row_extra), encoding="utf-8")
    return path


def test_a_method_on_a_parsed_datetime_is_not_a_wall_clock_call(tmp_path):
    result = validate_env_file("TimeEnv", str(_time_env(tmp_path)))
    assert "clock_minutes" in result.tools


def test_a_real_wall_clock_call_is_still_reported(tmp_path):
    path = _time_env(tmp_path)
    path.write_text(path.read_text(encoding="utf-8").replace("from datetime import datetime", "import time\nfrom datetime import datetime").replace(
        'return {"minutes"', 'time.time()\n        return {"minutes"'), encoding="utf-8")
    with pytest.raises(ToolValidationError, match="`time.time\\(\\)` \\(wall-clock\\)"):
        validate_env_file("TimeEnv", str(path))


def test_an_empty_config_failure_names_the_line_that_built_the_record(tmp_path):
    path = _time_env(tmp_path, seed='self.config.rows["r1"] = Row(row_id="r1")', row_extra='status: str = Field(..., description="Status")')
    with pytest.raises(ToolValidationError) as raised:
        validate_env_file("TimeEnv", str(path))
    message = str(raised.value)
    assert "Cannot instantiate TOOL_CLASS with empty config {} at line" in message
    assert 'Row(row_id="r1")' in message and "give a required field a default" in message


def report(mode, style="numbered", inline=False):
    bodies = [
        "Book shared lab resources for one station operator.",
        "Find resources, create a reservation, then inspect or cancel it.",
        "Resource has id:string and units:integer >= 1; Reservation refers to Resource.id.",
        "create_reservation takes resource_id, start and units; rejects unavailable capacity.",
        "At every instant, effective reservations cannot exceed resource units; cancellation frees them.",
        "Resource R1 has 4 units. No external lookup is needed for this small workflow.",
        'A created record is {"id":"B1","resource_id":"R1","status":"confirmed"}; refusals carry error.',
    ]
    rows = []
    for index, (title, body) in enumerate(zip(REPORT_SECTIONS[mode], bodies), 1):
        if style == "numbered":
            heading = f"{index}. **{title}**"
        elif style == "bold_numbered":
            heading = f"**{index}. {title}**"
        else:
            heading = f"## {index}. {title}"
        rows.append(f"{heading} — {body}" if inline else f"{heading}\n{body}")
    return "\n\n".join(rows)




@pytest.mark.parametrize("mode", list(EnvGenMode))
def test_section_keywords_in_prose_do_not_pass_as_a_report(mode):
    titles = REPORT_SECTIONS[mode]
    assert _missing_research_sections("This report discusses " + ", ".join(titles), titles) == list(titles)


@pytest.mark.parametrize("mode", list(EnvGenMode))
@pytest.mark.parametrize("section_index", range(7))
@pytest.mark.parametrize("style", ["numbered", "bold_numbered"])
def test_an_empty_required_section_is_named_even_with_all_keywords_present(mode, section_index, style):
    title = REPORT_SECTIONS[mode][section_index]
    text = report(mode, style)
    lines = text.splitlines()
    index = section_index * 3
    lines[index + 1] = ""
    assert _missing_research_sections("\n".join(lines) + "\n</research_report>",
                                      REPORT_SECTIONS[mode]) == [title]


def test_other_mode_section_does_not_fill_the_required_section():
    assert _missing_research_sections(report(EnvGenMode.Complex), REPORT_SECTIONS[EnvGenMode.Real]) == ["State & Rules"]
    assert _missing_research_sections(report(EnvGenMode.Real), REPORT_SECTIONS[EnvGenMode.Complex]) == ["Hidden Mechanics"]














def test_research_rejects_incomplete_output_before_forwarding(monkeypatch):
    generator = object.__new__(EnvGen)
    generator.config = SimpleNamespace(environment_config_path="unused", sketch_folder="unused")
    generator.research_agent = SimpleNamespace(name="ResearchAgent")
    context = SimpleNamespace(id="r1", offline_research=False,
        config=SimpleNamespace(mode=EnvGenMode.Real, environment_guidance=None), research_report="")
    monkeypatch.setattr(module, "load_sketches_from_config", lambda *_: "")
    monkeypatch.setattr(module, "web_enabled", lambda: True)

    async def stage(*_args, **_kwargs):
        return {"research_report": {"unexpected": "JSON instead of the report"}}

    generator._run_stage = stage
    with pytest.raises(AssertionError, match="Missing or empty: Direction"):
        asyncio.run(EnvGen.research.__wrapped__(generator, context))
    assert context.research_report == ""


@pytest.mark.parametrize("stage_name", ["research", "draft"])
def test_contract_conflict_does_not_enter_the_next_stage(monkeypatch, stage_name):
    generator = object.__new__(EnvGen)
    generator.config = SimpleNamespace(environment_config_path="unused", sketch_folder="unused")
    generator.research_agent = SimpleNamespace(name="ResearchAgent")
    generator.draft_agent = SimpleNamespace(name="DraftAgent")
    context = module.EnvGenContext(
        config=module.EnvGenConfig(mode=EnvGenMode.Real), id="r1", research_report="local research",
    )
    monkeypatch.setattr(module, "load_sketches_from_config", lambda *_: "")
    monkeypatch.setattr(module, "web_enabled", lambda: True)

    async def stage(*_args, **kwargs):
        return {"contract_conflict": "The fixed opening approval predates the required sample."}

    generator._run_stage = stage
    with pytest.raises(module.ContractConflictError, match="predates"):
        asyncio.run(getattr(EnvGen, stage_name).__wrapped__(generator, context))
    assert context.sketch == {} and context.research_report == "local research"


def test_research_without_web_tools_records_offline_provenance(monkeypatch):
    generator = object.__new__(EnvGen)
    generator.config = SimpleNamespace(environment_config_path="unused", sketch_folder="unused")
    offline_agent = SimpleNamespace(name="ResearchAgent")
    generator.research_agent = SimpleNamespace(clone=lambda **_: offline_agent)
    context = SimpleNamespace(
        id="r1", offline_research=False,
        config=SimpleNamespace(mode=EnvGenMode.Real, environment_guidance=None),
    )
    monkeypatch.setattr(module, "web_enabled", lambda: False)
    monkeypatch.setattr(module, "load_sketches_from_config", lambda *_: "")

    async def stage(agent, **kwargs):
        assert agent is offline_agent
        return {"research_report": report(EnvGenMode.Real)}

    generator._run_stage = stage
    assert asyncio.run(EnvGen.research.__wrapped__(generator, context)) == EnvGenState.Drafting
    assert context.offline_research and context.research_report == report(EnvGenMode.Real)


_WITNESS_SOURCE = '''from typing import List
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

_WITNESS_FIXED = _WITNESS_SOURCE.replace("amount + 1", "amount")

_INVALID_WITNESS_WRITE = '''        result = self.config.value
        if amount == 2:
            self.config.value = -1
        return {"value": result}'''

_WITNESS_DOMAIN_HOOK = '''
def validate_state(state):
    if state["value"] < 0:
        raise ValueError("Counter value cannot be negative")
'''

def _validate_paired_witness(tmp_path, baseline, revised, *, initial=None, expected=2, arguments=None,
                             assertions=None, calls=None, action="repair"):
    folder = tmp_path / "task"
    (folder / "envs").mkdir(parents=True)
    (folder / "envs" / "Counter.py").write_text(baseline)
    (folder / "run.json").write_text(json.dumps({
        "environment_bindings": {"Counter": {
            "path": "envs/Counter.py", "source_path": str(folder / "envs" / "Counter.py"),
            "sha256": hashlib.sha256(baseline.encode()).hexdigest(),
        }},
    }))
    staging = tmp_path / "staging"
    staging.mkdir()
    candidate = CandidateRevision("Counter", revised.encode(), {
        "name": "Counter", "tools": [{"name": "add", "behavior": "increments value"}],
    }, {"admitted": True})
    decision = SimpleNamespace(action=action, regression={
        "scope": sorted(set(changed_definitions(baseline.encode(), revised.encode())) | {"Counter.add"}),
        "initial_state": initial or {},
        "calls": calls or [{"tool": "counter_add", "arguments": arguments if arguments is not None else {"amount": 2}}],
        "assertions": assertions or [{"target": "result", "call": 0, "path": "/value", "equals": expected}],
    })
    accepted = baseline_findings(folder, "Counter", baseline.encode(), candidate.sketch, staging)
    return validate_candidate(folder, "Counter", baseline.encode(), candidate, decision, staging, accepted)

_SERIAL_SOURCE = _WITNESS_FIXED.replace("    value: int = 0", '    value: int = 0\n    serial: str = "451"').replace(
    "self.config = CounterState(**(config or {}))",
    "self.config = CounterState(**(config or {}))\n        self.serial = int(self.config.serial)",
)

_SERIAL_FIXED = _SERIAL_SOURCE.replace("int(self.config.serial)", 'int(self.config.serial.rsplit("-", 1)[-1])')

def _witness_preflight(tmp_path, baseline=_WITNESS_SOURCE, *, initial=None, assertions=None, calls=None, action="repair"):
    folder = tmp_path / "batch"
    (folder / "envs").mkdir(parents=True)
    (folder / "envs/Counter.py").write_text(baseline)
    (folder / "run.json").write_text(json.dumps({
        "environment_bindings": {"Counter": {
            "path": "envs/Counter.py", "source_path": str(folder / "envs/Counter.py"),
        }},
    }))
    regression = {"initial_state": initial if initial is not None else {},
                  "calls": calls or [{"tool": "counter_add", "arguments": {"amount": 2}}],
                  "assertions": assertions or [
                      {"target": "result", "call": 0, "path": "/value", "equals": 2}]}
    original = json.dumps(regression, sort_keys=True)
    frozen = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
    problem = _witness_problem(folder, "Counter", baseline.encode(), regression, action)
    assert json.dumps(regression, sort_keys=True) == original
    assert {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()} == frozen
    return problem

class TestPairedWitnessValidation:
    def test_repair_scope_rejects_class_alias_for_existing_module_helper(self):
        source = _WITNESS_SOURCE.encode() + b'\ndef _parse_instant(value):\n    return value\n'
        with pytest.raises(ValueError, match="module-level binding"):
            repair_scope("Counter", source, {"scope": ["Counter.add", "Counter._parse_instant"]})

    @pytest.mark.parametrize("scope", [
        ["Counter.add", "_parse_instant"],
        ["Counter.add", "Counter._new_helper"],
        ["Counter.add", "_new_helper"],
    ])
    def test_repair_scope_preserves_exact_bindings_and_new_private_helpers(self, scope):
        source = _WITNESS_SOURCE.encode() + b'\ndef _parse_instant(value):\n    return value\n'
        assert repair_scope("Counter", source, {"scope": scope}) == set(scope)

    def test_repair_scope_allows_existing_class_and_module_bindings_with_same_name(self):
        source = _WITNESS_SOURCE.encode() + b'\ndef _parse_instant(value):\n    return value\n'
        source = source.replace(b'class Counter:\n', b'class Counter:\n    def _parse_instant(self, value):\n        return value\n')
        scope = ["Counter.add", "_parse_instant", "Counter._parse_instant"]
        assert repair_scope("Counter", source, {"scope": scope}) == set(scope)

    def test_recorded_calls_include_text_tool_sessions_and_deduplicate_native_calls(self, tmp_path):
        logs = tmp_path / "logs/QueryGen"
        logs.mkdir(parents=True)
        (logs / "propose.json").write_text(json.dumps({"ProposeAgent": [{"messages": [
            {"assistant": '<tool_calls><invoke name="counter_add"><parameter name="amount" '
                          'string="false">2</parameter></invoke></tool_calls>'},
            {"assistant": '<invoke name="counter_add">{"amount": 5}</invoke>'},
            {"tool_call": {"name": "counter_add", "arguments": '{"amount": 2}'}},
            {"assistant": '<invoke name="other_add">{"amount": 1}</invoke>'},
            {"user": '<invoke name="counter_add">{"amount": 99}</invoke>'},
        ]}]}))
        assert _recorded_calls(tmp_path, "Counter") == [
            ("counter_add", {"amount": 2}), ("counter_add", {"amount": 5})]

    def test_changed_candidate_with_hashed_frozen_binding_passes_validation(self, tmp_path):
        report = _validate_paired_witness(tmp_path, _WITNESS_SOURCE, _WITNESS_FIXED)
        assert report["passed"], report
        assert report["checks"]["interface"] == "passed"
        assert report["regression"]["baseline"]["results"] == [{"value": 3}]
        assert report["regression"]["candidate"]["results"] == [{"value": 2}]
        folder = tmp_path / "task"
        metadata = json.loads((folder / "run.json").read_text())
        original = metadata["environment_bindings"]["Counter"]
        staged = json.loads((tmp_path / "staging/candidate_registry.json").read_text())
        assert original["sha256"] == hashlib.sha256(_WITNESS_SOURCE.encode()).hexdigest()
        assert staged["environment_bindings"]["Counter"]["sha256"] == hashlib.sha256(_WITNESS_FIXED.encode()).hexdigest()
        assert staged["environment_bindings"]["Counter"]["source_path"] == original["source_path"]
        assert (folder / "envs/Counter.py").read_bytes() == _WITNESS_SOURCE.encode()
        manager = ToolManager(str(folder / "run.json"), builtin_config_path="", require_snapshot_hashes=True)
        try:
            trajectory = [{"role": "assistant", "tools": [{"name": "counter_add", "arguments": {"amount": 2}}]},
                          {"role": "tool", "tools": [{"result": '{"value": 3}'}]}]
            assert replay_public_calls(manager, {"Counter": {"value": 0}}, ["Counter"], "frozen",
                                       trajectory, {"Counter": {"value": 3}}, 3) == ""
        finally:
            manager.shutdown()

    @pytest.mark.parametrize("corrupt", ["Counter", "Other"])
    def test_candidate_staging_cannot_hide_a_corrupted_original_snapshot(self, tmp_path, corrupt):
        folder = tmp_path / "task"
        (folder / "envs").mkdir(parents=True)
        bindings = {}
        for name in ("Counter", "Other"):
            path = folder / "envs" / f"{name}.py"
            path.write_text(_WITNESS_SOURCE)
            bindings[name] = {"path": f"envs/{name}.py", "source_path": str(path),
                              "sha256": hashlib.sha256(_WITNESS_SOURCE.encode()).hexdigest()}
        (folder / "run.json").write_text(json.dumps({"environment_bindings": bindings}))
        (folder / "envs" / f"{corrupt}.py").write_text(_WITNESS_FIXED)
        staging = tmp_path / "staging"
        staging.mkdir()
        candidate = staging / "candidate.py"
        candidate.write_text(_WITNESS_FIXED)
        original = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
        with pytest.raises(ValueError, match=f"{corrupt} snapshot SHA-256 mismatch"):
            _frozen_manager(folder, "Counter", candidate, staging, "candidate")
        assert {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()} == original

    @pytest.mark.parametrize("initial", [{}, {"Counter": {}}])
    def test_changing_default_opening_does_not_fix_the_witness(self, tmp_path, initial):
        baseline = _WITNESS_SOURCE.replace("value: int = 0", "value: int = 10")
        # The increment still adds one too much. A different default would make the
        # expected 12 appear correct if each side constructed its own opening.
        candidate = baseline.replace("config or {}", 'config or {"value": 9}')
        report = _validate_paired_witness(tmp_path, baseline, candidate, initial=initial, expected=12)
        assert not report["passed"], report
        assert report["regression"]["baseline"]["results"] == [{"value": 13}]
        assert report["regression"]["candidate"]["results"] == [{"value": 13}]

    def test_candidate_constructor_cannot_overwrite_the_paired_opening(self, tmp_path):
        baseline = _WITNESS_SOURCE.replace("value: int = 0", "value: int = 10")
        candidate = baseline.replace("CounterState(**(config or {}))", "CounterState(value=9)")
        report = _validate_paired_witness(tmp_path, baseline, candidate, expected=12)
        assert not report["passed"], report
        assert "constructor changes the regression opening" in report["reason"]

    def test_a_baseline_constructor_that_fills_empty_collections_still_admits_a_fix(self, tmp_path):
        # fix428_0000/0010: reference tables and demo rows filled in by both constructors are not a candidate change
        fill = _WITNESS_SOURCE.replace("    value: int = 0", "    value: int = 0\n    tags: List[str] = Field(default_factory=list)").replace(
            "self.config = CounterState(**(config or {}))",
            "self.config = CounterState(**(config or {}))\n        self.config.tags = self.config.tags or [\"default\"]",
        )
        report = _validate_paired_witness(tmp_path, fill, fill.replace("amount + 1", "amount"))
        assert report["passed"], report

    def test_constructor_crash_is_baseline_evidence_for_a_repair(self, tmp_path):
        # gen459_0010: the schema accepts an office-prefixed permit serial, but int(serial) crashes.
        report = _validate_paired_witness(tmp_path, _SERIAL_SOURCE, _SERIAL_FIXED,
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
    def test_constructor_repair_must_preserve_the_opening_and_initialize(self, tmp_path, change, reason):
        candidate = _SERIAL_FIXED.replace('int(self.config.serial.rsplit("-", 1)[-1])',
                                         'int(self.config.serial.rsplit("-", 1)[-1])' + change)
        report = _validate_paired_witness(tmp_path, _SERIAL_SOURCE, candidate, initial={"Counter": {"serial": "CO-020-0451"}})
        assert not report["passed"] and reason in report["reason"], report

    def test_constructor_repair_may_fill_a_counter_the_baseline_constructor_assigns(self, tmp_path):
        # gen460_0057: _init_id_sequences set permit_seq from int("CO-0448"); the fix derives it from the digits
        counter = _SERIAL_SOURCE.replace('serial: str = "451"', 'serial: str = "451"\n    seq: int = 7').replace(
            "self.serial = int(self.config.serial)", "self._sequences()\n\n    def _sequences(self):\n"
            "        self.config.seq = int(self.config.serial)")
        fixed = counter.replace("int(self.config.serial)", 'int(self.config.serial.rsplit("-", 1)[-1])')
        report = _validate_paired_witness(tmp_path, counter, fixed, initial={"Counter": {"serial": "CO-020-0451"}})
        assert report["passed"], report

    def test_constructor_repair_still_needs_passing_tool_assertions(self, tmp_path):
        report = _validate_paired_witness(tmp_path, _SERIAL_SOURCE, _SERIAL_FIXED,
                           initial={"Counter": {"serial": "CO-020-0451"}}, expected=99)
        assert not report["passed"] and "must fail before and pass after" in report["reason"], report

    def test_constructor_crash_does_not_make_a_schema_invalid_opening_valid(self, tmp_path):
        report = _validate_paired_witness(tmp_path, _SERIAL_SOURCE, _SERIAL_FIXED,
                           initial={"Counter": {"value": "invalid", "serial": "CO-020-0451"}})
        assert not report["passed"] and "int_parsing" in report["reason"], report

    def test_mutating_tool_arguments_cannot_change_the_candidate_witness(self, tmp_path):
        baseline = _WITNESS_SOURCE.replace("amount: int", "amount: dict").replace(
            "if amount < 0", "if amount.get('value', 0) < 0"
        ).replace("self.config.value += amount + 1", """self.config.value += amount.get('value', 0) + amount.get('extra', 0)
        amount['extra'] = 0""")
        candidate = baseline + "\n# Clarify the increment documentation.\n"
        arguments = {"amount": {"value": 2, "extra": 1}}
        report = _validate_paired_witness(tmp_path, baseline, candidate, arguments=arguments)
        assert not report["passed"], report
        assert report["regression"]["baseline"]["results"] == [{"value": 3}]
        assert report["regression"]["candidate"]["results"] == [{"value": 3}]
        assert arguments == {"amount": {"value": 2, "extra": 1}}

    def test_invalid_opening_cannot_justify_a_repair_even_if_final_worlds_are_valid(self, tmp_path):
        baseline = _WITNESS_SOURCE + _WITNESS_DOMAIN_HOOK
        # The candidate only changes behavior in an illegal negative opening; the
        # same incorrect increment remains in every valid nonnegative world.
        candidate = baseline.replace("self.config.value += amount + 1", """if self.config.value < 0:
            self.config.value += amount
        else:
            self.config.value += amount + 1""")
        report = _validate_paired_witness(tmp_path, baseline, candidate, initial={"Counter": {"value": -1}}, expected=1)
        assert not report["passed"], report
        assert "regression opening is invalid" in report["reason"]
        assert "Counter value cannot be negative" in report["reason"]
        assert "regression" not in report

    @pytest.mark.parametrize("invariant", ["schema", "domain"])
    def test_matching_result_cannot_hide_an_invalid_final_world(self, tmp_path, invariant):
        baseline = _WITNESS_SOURCE
        candidate = _WITNESS_FIXED.replace('        return {"value": self.config.value}', _INVALID_WITNESS_WRITE)
        if invariant == "schema":
            baseline = baseline.replace("value: int = 0", "value: int = Field(default=0, ge=0)")
            candidate = candidate.replace("value: int = 0", "value: int = Field(default=0, ge=0)")
        else:
            baseline += _WITNESS_DOMAIN_HOOK
            candidate += _WITNESS_DOMAIN_HOOK
        report = _validate_paired_witness(tmp_path, baseline, candidate)
        assert not report["passed"], report
        witness = report["regression"]["candidate"]
        assert witness["assertions"] == [True]
        assert witness["passed"] is False
        assert "world_error" in witness

    @pytest.mark.parametrize("invariant", ["schema", "domain"])
    def test_invalid_baseline_world_is_evidence_for_a_real_repair(self, tmp_path, invariant):
        baseline = _WITNESS_FIXED.replace('        return {"value": self.config.value}', _INVALID_WITNESS_WRITE)
        candidate = _WITNESS_FIXED
        if invariant == "schema":
            baseline = baseline.replace("value: int = 0", "value: int = Field(default=0, ge=0)")
            candidate = candidate.replace("value: int = 0", "value: int = Field(default=0, ge=0)")
        else:
            baseline += _WITNESS_DOMAIN_HOOK
            candidate += _WITNESS_DOMAIN_HOOK
        report = _validate_paired_witness(tmp_path, baseline, candidate)
        assert report["passed"], report
        witness = report["regression"]
        assert witness["baseline"]["assertions"] == [True]
        assert witness["baseline"]["passed"] is False
        assert "world_error" in witness["baseline"]
        assert witness["candidate"]["passed"] is True


    def test_a_mistaken_preserved_error_code_cannot_manufacture_a_repair(self, tmp_path):
        baseline = _WITNESS_SOURCE.replace('return {"error": "negative amount"}',
                                  'return {"error": {"code": "NEGATIVEAMOUNT", "message": "negative amount"}}')
        candidate = baseline.replace('"negative amount"', '"amount must be nonnegative"')
        assertions = [
            {"target": "result", "call": 0, "path": "/error/code", "equals": "NEGATIVE_AMOUNT", "preserve": True},
            {"target": "result", "call": 0, "path": "/error/message", "equals": "amount must be nonnegative"},
        ]
        report = _validate_paired_witness(tmp_path, baseline, candidate, arguments={"amount": -1}, assertions=assertions)
        assert not report["passed"] and "preserved assertion already fails" in report["reason"], report
        assert "NEGATIVEAMOUNT" in report["reason"]
        assert report["failure_stage"] == "regression"

    def test_a_message_repair_preserves_the_observed_error_code(self, tmp_path):
        baseline = _WITNESS_SOURCE.replace('return {"error": "negative amount"}',
                                  'return {"error": {"code": "NEGATIVEAMOUNT", "message": "negative amount"}}')
        candidate = baseline.replace('"negative amount"', '"amount must be nonnegative"')
        assertions = [
            {"target": "result", "call": 0, "path": "/error/code", "equals": "NEGATIVEAMOUNT", "preserve": True},
            {"target": "result", "call": 0, "path": "/error/message", "equals": "amount must be nonnegative"},
        ]
        report = _validate_paired_witness(tmp_path, baseline, candidate, arguments={"amount": -1}, assertions=assertions)
        assert report["passed"], report

    def test_preservation_alone_does_not_demonstrate_a_corrected_behavior(self, tmp_path):
        report = _validate_paired_witness(tmp_path, _WITNESS_SOURCE, _WITNESS_FIXED, assertions=[
            {"target": "result", "call": 0, "path": ["value"], "equals": 3, "preserve": True},
        ])
        assert not report["passed"] and "corrected behavior" in report["reason"], report

    def test_world_invariant_repair_does_not_need_a_false_value_assertion(self, tmp_path):
        baseline = _WITNESS_FIXED.replace('        return {"value": self.config.value}', _INVALID_WITNESS_WRITE) + _WITNESS_DOMAIN_HOOK
        candidate = _WITNESS_FIXED + _WITNESS_DOMAIN_HOOK
        report = _validate_paired_witness(tmp_path, baseline, candidate, assertions=[
            {"target": "result", "call": 0, "path": "/value", "equals": 2, "preserve": True},
        ])
        assert report["passed"], report

    @pytest.mark.parametrize("assertion", [
        {"target": "result", "call": 0, "path": "/value", "equals": 2, "preserve": "true"},
        {"target": "result", "call": True, "path": "/value", "equals": 2},
        {"target": "result", "call": 0, "path": "value", "equals": 2},
    ])
    def test_extension_witness_shape_is_checked_without_a_runtime(self, assertion):
        from src.gen.env_gen.validation import witness_spec
        with pytest.raises(ValueError, match="Regression assertion"):
            witness_spec({
                "calls": [{"tool": "counter_get_parity", "arguments": {}}], "assertions": [assertion],
            })

    @pytest.mark.parametrize("path", [["value"], ["Unknown", "value"], [], "/value", "/Unknown/value", ""])
    def test_witness_rejects_unknown_state_root_before_executing_calls(self, path):
        from src.gen.env_gen.validation import _witness
        manager = SimpleNamespace(resolve_server=lambda _: pytest.fail("Invalid state path must fail before calls"))
        regression = {"calls": [{"tool": "counter_add", "arguments": {"amount": 2}}],
                      "assertions": [{"target": "state", "path": path, "equals": 2}]}
        with pytest.raises(ValueError, match="state path must start with"):
            _witness(manager, regression, {"Counter": {"value": 0}})

    @pytest.mark.parametrize("path", [["Counter", "value"], "/Counter/value"])
    def test_witness_accepts_member_paths_and_legacy_pointers(self, path, tmp_path):
        assert _witness_preflight(tmp_path, assertions=[{"target": "state", "path": path, "equals": 2}]) == ""

    def test_incomplete_frozen_runtime_is_closed_before_rejection(self, tmp_path, monkeypatch):
        from src.gen.env_gen import validation
        source = tmp_path / "Counter.py"
        source.write_text(_WITNESS_SOURCE)
        (tmp_path / "run.json").write_text(json.dumps({"environment_bindings": {"Counter": {"path": "Counter.py"}}}))
        closed = []
        monkeypatch.setattr(validation, "ToolManager", lambda *_args, **_kwargs: SimpleNamespace(
            _servers={}, shutdown=lambda: closed.append(True)))
        with pytest.raises(ValueError, match="Not all frozen environments loaded"):
            validation._manager(tmp_path, "Counter", source, tmp_path, "incomplete")
        assert closed == [True]

    @pytest.mark.parametrize("assertions,problem", [
        ([{"target": "result", "call": 0, "path": "/value", "equals": 2}], ""),
        ([{"target": "result", "call": 0, "path": "/value", "equals": 3}], "must fail"),
        ([{"target": "result", "call": 0, "path": "/value", "equals": 2, "preserve": True}],
         "preserved assertion already fails"),
        ([{"target": "result", "call": 0, "path": "/value", "equals": 3, "preserve": True}],
         "corrected behavior"),
    ])
    def test_witness_preflight_uses_the_same_baseline_correction_and_preservation_rules(self, tmp_path, assertions, problem):
        actual = _witness_preflight(tmp_path, assertions=assertions)
        assert (problem in actual if problem else actual == ""), actual
        if "preserved" in problem:
            assert '"observed": 3' in actual

    @pytest.mark.parametrize("initial,baseline,problem", [
        ({"Counter": {"value": "invalid"}}, _WITNESS_SOURCE, "int_parsing"),
        ({"Counter": {"value": -1}}, _WITNESS_SOURCE + _WITNESS_DOMAIN_HOOK, "Counter value cannot be negative"),
        ({"Unknown": {}}, _WITNESS_SOURCE, "unknown environments"),
        ({"Counter": {"serial": "CO-020-0451"}}, _SERIAL_SOURCE, ""),
    ], ids=["schema_invalid", "domain_invalid", "unknown_environment", "valid_constructor_crash"])
    def test_witness_preflight_rejects_bad_openings_but_keeps_valid_constructor_repairs(self, tmp_path, initial, baseline, problem):
        actual = _witness_preflight(tmp_path, baseline, initial=initial)
        assert (problem in actual if problem else actual == ""), actual

    def test_witness_preflight_accepts_a_real_world_invariant_failure(self, tmp_path):
        baseline = _WITNESS_FIXED.replace('        return {"value": self.config.value}', _INVALID_WITNESS_WRITE) + _WITNESS_DOMAIN_HOOK
        assert _witness_preflight(tmp_path, baseline, assertions=[
            {"target": "result", "call": 0, "path": "/value", "equals": 2, "preserve": True}]) == ""

    def test_extension_preflight_allows_its_missing_tool_on_a_valid_opening(self, tmp_path):
        assert _witness_preflight(tmp_path, initial={"Counter": {"value": 4}}, action="extend",
                          calls=[{"tool": "counter_get_parity", "arguments": {}}],
                          assertions=[{"target": "result", "call": 0, "path": "/even", "equals": True}]) == ""

    @pytest.mark.parametrize("action, tool, value, problem", [
        ("repair", "counter_get_parity", 4, "No registered tool"),
        ("extend", "other_get_parity", 4, "No registered tool"),
        ("extend", "counter_get_parity", "invalid", "int_parsing"),
    ])
    def test_missing_extension_tool_does_not_bypass_other_preflight_checks(self, tmp_path, action, tool, value, problem):
        actual = _witness_preflight(tmp_path, initial={"Counter": {"value": value}}, action=action,
                                   calls=[{"tool": tool, "arguments": {}}],
                                   assertions=[{"target": "result", "call": 0, "path": "/even", "equals": True}])
        assert problem in actual

    @pytest.mark.parametrize("correct", [True, False])
    def test_extension_candidate_must_fix_the_missing_tool_witness(self, tmp_path, correct):
        revised = _WITNESS_SOURCE.replace("\nTOOL_CLASS = Counter", '''
    @tool
    def get_parity(self) -> dict:
        """Read whether the current value is even."""
        return {"even": self.config.value % 2 == 0}

TOOL_CLASS = Counter''')
        if not correct:
            revised = revised.replace("self.config.value % 2 == 0", "False")
        report = _validate_paired_witness(tmp_path, _WITNESS_SOURCE, revised, action="extend",
            initial={"Counter": {"value": 4}}, calls=[{"tool": "counter_get_parity", "arguments": {}}],
            assertions=[
                {"target": "result", "call": 0, "path": "/even", "equals": True},
                {"target": "state", "path": ["Counter", "value"], "equals": 4, "preserve": True},
            ])
        assert report["passed"] is correct, report
        before, after = report["regression"]["baseline"], report["regression"]["candidate"]
        assert before["assertions"] == [False, True]
        assert "unknown tool" in before["results"][0]
        assert after["assertions"] == [correct, True]
        if not correct:
            assert "must fail before and pass after" in report["reason"]

    @pytest.mark.parametrize("fail_opening", [False, True])
    def test_witness_preflight_closes_its_runtime_on_success_and_failure(self, tmp_path, monkeypatch, fail_opening):
        import sys
        import src.gen.env_gen.evolve as evolve

        managers = []
        make_manager = evolve._manager

        def track_manager(*args):
            manager = make_manager(*args)
            shutdown = manager.shutdown
            manager.closed = False

            def close():
                shutdown()
                manager.closed = True

            manager.shutdown = close
            managers.append(manager)
            return manager

        monkeypatch.setattr(evolve, "_manager", track_manager)
        _witness_preflight(tmp_path, initial={"Counter": {"value": "invalid"}} if fail_opening else {})
        assert len(managers) == 1 and managers[0].closed
        assert managers[0]._clients == {}
        assert all(info["module"].__name__ not in sys.modules for info in managers[0]._servers.values())


@pytest.mark.parametrize("expected, passed", [(2.0, True), (True, False), (2.5, False)])
def test_paired_witness_compares_numbers_by_value_but_keeps_bools_apart(tmp_path, expected, passed):
    report = _validate_paired_witness(tmp_path, _WITNESS_SOURCE, _WITNESS_FIXED, expected=expected)
    assert report["passed"] is passed, report


@pytest.mark.parametrize("incomplete", [False, True])
def test_complete_replay_outcomes_keep_fuse_final_state_and_cleanup(tmp_path, incomplete):
    path = tmp_path / "Counter.py"
    path.write_text(_WITNESS_FIXED)
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server("Counter", str(path))
    trajectory = []
    for amount in (0, 0, 0, 2):
        trajectory.extend([
            {"role": "assistant", "tools": [{"name": "counter_add", "arguments": {"amount": amount}}]},
            {"role": "tool", "tools": [{"result": '{"value": 999}'}]},
        ])
    if incomplete:
        trajectory.pop()
    outcomes = {"stale": "must not survive an incomplete replay"}
    try:
        error = replay_public_calls(manager, {"Counter": {"value": 0}}, ["Counter"], "complete",
                                    trajectory, {"Counter": {"value": 2}}, 3, outcomes=outcomes)
        assert not manager._clients
        if incomplete:
            assert error.startswith("incomplete call record:") and outcomes == {}
        else:
            assert error.startswith("call 0 (counter_add) returned a different result on replay")
            assert len(outcomes["results"]) == 4
            first, second, third, last = outcomes["results"]
            assert json.loads(first) == {"value": 0} and second == first
            assert third.startswith("[Repeated result]") and third.endswith(first)
            assert json.loads(last) == {"value": 2}
            assert outcomes["final_state"] == {"Counter": {"value": 2}}
    finally:
        manager.shutdown()


def test_reference_replay_does_not_equate_boolean_and_numeric_final_state(tmp_path):
    path = tmp_path / "Counter.py"
    path.write_text(_WITNESS_FIXED)
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server("Counter", str(path))
    trajectory = [
        {"role": "assistant", "tools": [{"name": "counter_add", "arguments": {"amount": 1}}]},
        {"role": "tool", "tools": [{"result": '{"value": 1}'}]},
    ]
    try:
        error = replay_public_calls(manager, {"Counter": {"value": 0}}, ["Counter"], "typed-state",
                                    trajectory, {"Counter": {"value": True}}, 3)
        assert error.startswith("final state differs on replay")
        assert "value" in error and "true" in error
    finally:
        manager.shutdown()


@pytest.mark.parametrize("case,before_call,after_call,passed", [
    ("different-errors", 'return {"error": "baseline refusal"}', 'return {"error": "candidate refusal"}', False),
    ("different-results", 'return {"note": "baseline result"}', 'return {"note": "candidate result"}', False),
    ("different-final-states", 'order.note = "baseline"\nreturn {"id": order.id, "note": note}',
     'order.note = "candidate"\nreturn {"id": order.id, "note": note}', False),
    ("later-regression", "pass", 'return {"error": "later candidate refusal"}', False),
    ("same-error-drift", 'return {"error": "old refusal"}', 'return {"error": "old refusal"}', True),
    ("same-final-state-drift", 'order.note = "old"\nreturn {"id": order.id, "note": note}',
     'order.note = "old"\nreturn {"id": order.id, "note": note}', True),
    ("restored-reference", 'return {"error": "old refusal"}', "pass", True),
    ("incomplete-record", "pass", "pass", False),
])
def test_reference_drift_compares_complete_execution(tmp_path, case, before_call, after_call, passed):
    from tests.test_envgen_decompose import _build, BEFORE, ADD_NOTE, WORLD

    w = _build(tmp_path, reference=True)

    def source(branch, *, broken_witness=False):
        body = "\n".join("            " + line for line in branch.splitlines())
        mutation = 'note.upper() if note == "repair witness" else note' if broken_witness else "note"
        return BEFORE.replace("        order.note = note", '        if note == "call customer":\n'
                              + body + "\n        order.note = " + mutation).encode()

    baseline = source(before_call, broken_witness=True)
    candidate = replace(w.candidate, source=source(after_call))
    regression = {"scope": ["Orders.add_note"], "initial_state": WORLD,
                  "calls": [{**ADD_NOTE, "arguments": {"order_id": "o1", "note": "repair witness"}}],
                  "assertions": [{"target": "result", "call": 0, "path": "/note", "equals": "repair witness"},
                                 {"target": "state", "path": "/Orders/orders/0/note", "equals": "repair witness"}]}
    decision = replace(w.decision, action="repair", decompose=None, regression=regression)
    if case in ("later-regression", "incomplete-record"):
        task_path = w.folder / "phase_0/task.json"
        task = json.loads(task_path.read_text())
        trajectory = task["best_task"]["reference"]["trajectory"]
        if case == "later-regression":
            # Both executions first drift at get_order, but only the candidate breaks add_note.
            trajectory[2]["tools"][0]["result"] = '{"stale": "order result"}'
        else:
            trajectory.pop()
        task_path.write_text(json.dumps(task))
    accepted = baseline_findings(w.folder, "Orders", baseline, candidate.sketch, w.staging)
    report = validate_candidate(w.folder, "Orders", baseline, candidate, decision, w.staging, accepted)
    assert report["checks"]["regression"] == "passed", report
    assert report["passed"] is passed, report
    if not passed:
        assert report["failure_stage"] == "references" and "Saved reference changed" in report["reason"], report
        assert report.get("baseline_drift", 0) == 0
    elif case == "restored-reference":
        assert report["reference_replays"] == 1 and report.get("baseline_drift", 0) == 0, report
    else:
        assert report["reference_replays"] == 0 and report["baseline_drift"] == 1, report

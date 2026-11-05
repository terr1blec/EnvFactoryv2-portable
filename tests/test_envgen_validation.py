import asyncio
import json
from types import SimpleNamespace

import pytest

import src.gen.env_gen as module
from src.gen.env_gen import EnvGen, EnvGenMode, EnvGenState, REPORT_SECTIONS, _missing_research_sections

from src.data.process_judge_sft import convert_envgen_judge_file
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


def test_complete_structured_results_pass():
    expected = ["S1", "S2", "G1"]
    items, decision, feedback = _validate(
        {"results": _checks(expected)},
        expected,
    )

    assert decision
    assert feedback == ""
    assert list(items) == expected


def test_result_order_does_not_matter():
    expected = ["S1", "S2", "L1"]
    items, decision, _feedback = _validate(
        {"results": _checks(["L1", "S2", "S1"])},
        expected,
    )

    assert decision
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


@pytest.mark.parametrize("decision", ["pass", "fail"])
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




def test_incomplete_audit_is_retried_instead_of_routed():
    with pytest.raises(ValueError, match="Missing required results"):
        _validate({"results": []}, ["S1"])


@pytest.mark.parametrize("feedback", ["", "  ", None])
def test_false_decision_requires_nonempty_feedback(feedback):
    checks = _checks(["S1"], decisions={"S1": False})
    checks[0]["feedback"] = feedback
    with pytest.raises(ValueError, match="requires feedback"):
        _validate({"results": checks}, ["S1"])


@pytest.mark.parametrize("feedback", ["", "  "])
def test_true_decision_normalizes_empty_feedback(feedback):
    checks = _checks(["S1"])
    checks[0]["feedback"] = feedback
    items, decision, normalized = _validate({"results": checks}, ["S1"])
    assert decision is True
    assert normalized == ""
    assert "feedback" not in items["S1"]


def test_true_decision_rejects_substantive_feedback():
    checks = _checks(["S1"])
    checks[0]["feedback"] = "This passed but needs repair."
    with pytest.raises(ValueError, match="omit feedback"):
        _validate({"results": checks}, ["S1"])


def test_null_decision_is_rejected():
    checks = _checks(["S1"], decisions={"S1": None})
    with pytest.raises(ValueError, match="true or false"):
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


def test_envgen_sft_export_requires_registered_pass(tmp_path):
    env_name = "ExampleEnv"
    judge_path = tmp_path / f"{env_name}.json"
    scenario = {
        "decision": True,
        "checklist_items": _checks(["S1"]),
        "tool_ledger": _ledger(),
        "trajectory": [
            {"role": "user", "content": "audit"},
            {
                "role": "assistant",
                "content": "<results>[]</results>",
                "tools": [],
            },
        ],
    }
    manager = type(
        "Manager",
        (),
        {"filter_tools": lambda self, _servers: []},
    )()

    judge_path.write_text(
        json.dumps({
            "registered": False,
            "scenarios": [scenario],
        }),
        encoding="utf-8",
    )
    assert convert_envgen_judge_file(
        env_name, {"mode": "real"}, tmp_path, manager
    ) == []

    judge_path.write_text(
        json.dumps({
            "registered": True,
            "scenarios": [scenario],
        }),
        encoding="utf-8",
    )
    rows = convert_envgen_judge_file(
        env_name, {"mode": "real"}, tmp_path, manager
    )
    assert len(rows) == 1
    assert rows[0]["meta_info"]["decision"] is True

    scenario["decision"] = False
    judge_path.write_text(
        json.dumps({
            "registered": True,
            "scenarios": [scenario],
        }),
        encoding="utf-8",
    )
    assert convert_envgen_judge_file(
        env_name, {"mode": "real"}, tmp_path, manager
    ) == []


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
@pytest.mark.parametrize("style", ["numbered", "markdown", "bold_numbered"])
@pytest.mark.parametrize("inline", [False, True])
def test_compact_report_accepts_existing_heading_formats(mode, style, inline):
    text = report(mode, style, inline)
    assert _missing_research_sections(text, REPORT_SECTIONS[mode]) == []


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


def test_heading_prefix_is_not_a_required_section():
    text = report(EnvGenMode.Real).replace("**Tools**", "**Toolshed**")
    assert _missing_research_sections(text, REPORT_SECTIONS[EnvGenMode.Real]) == ["Tools"]


def test_explicitly_unneeded_reference_data_is_allowed():
    text = report(EnvGenMode.Real).replace(
        "Resource R1 has 4 units. No external lookup is needed for this small workflow.",
        "None: this workflow uses only records created by its public tools.",
    )
    assert _missing_research_sections(text, REPORT_SECTIONS[EnvGenMode.Real]) == []


def test_existing_html_escaped_section_title_is_supported():
    text = report(EnvGenMode.Real).replace("State & Rules", "State &amp; Rules")
    assert _missing_research_sections(text, REPORT_SECTIONS[EnvGenMode.Real]) == []


def test_existing_state_and_rules_heading_is_supported():
    text = report(EnvGenMode.Real, "markdown").replace("State & Rules", "State and Rules")
    assert _missing_research_sections(text, REPORT_SECTIONS[EnvGenMode.Real]) == []


def test_existing_standalone_bold_heading_with_inline_body_is_supported():
    text = report(EnvGenMode.Real, "markdown").replace(
        "## 1. Direction\n", "**Direction.** ",
    )
    assert _missing_research_sections(text, REPORT_SECTIONS[EnvGenMode.Real]) == []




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
    context = SimpleNamespace(
        id="r1", offline_research=False, research_report="local research",
        config=SimpleNamespace(mode=EnvGenMode.Real, environment_guidance=None), sketch={},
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

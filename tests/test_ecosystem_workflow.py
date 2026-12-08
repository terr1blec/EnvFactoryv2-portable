"""The same author-written workflow guides member builds and the independent EcoGrade."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from agents import ModelSettings
from agents.tool_context import ToolContext

from src.gen.eco_gen import EcoGen, EcoGenConfig, EcoGenContext
from src.gen.eco_gen.registry import load_ecosystems, save_ecosystems
from src.gen.eco_gen.workflow_runner import WorkflowRunner
from src.gen.env_gen import EnvGenConfig
from tests.test_ecosystem_development import builds, gen


WORKFLOW = """# Linked office workflow

## Workflow
Producer issues a calculated result with a business reference. The operator uses
that reference to prepare a local order in Recipient and records the result there.

## Coordination guidelines
Recipient owns the local order. The operator can look up the recorded amount
under the same business reference to confirm completion."""


NATIVE_SOURCE = r'''from copy import deepcopy
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class State(BaseModel):
    current_time: str = "2026-07-20T14:00:00Z"
    next_id: int = 1
    prepared: list[str] = Field(default_factory=list)
    rows: dict = Field(default_factory=dict)

class Producer:
    def __init__(self, config: dict):
        self.config = State(**config)
    @tool
    def emit(self, quantity: int) -> dict:
        """Issue a calculated result with a new business ID.

        Args:
            quantity: Source quantity.
        """
        record_id = f"R{self.config.next_id}"
        self.config.next_id += 1
        wire = {"record_id": record_id, "value": quantity * 2}
        self.config.rows[record_id] = wire
        return deepcopy(wire)
    @tool
    def note(self) -> str:
        """Read the source operator's status."""
        return "Source operator ready"

class Recipient:
    def __init__(self, config: dict):
        self.config = State(**config)
    @tool
    def prepare(self, record_id: str) -> dict:
        """Create the recipient's local order before receipt.

        Args:
            record_id: Source business ID.
        """
        if record_id not in self.config.prepared:
            self.config.prepared.append(record_id)
        return {"prepared": record_id}
    @tool
    def receive(self, record_id: str, value: int) -> dict:
        """Receive a result against a prepared local order.

        Args:
            record_id: Source business ID.
            value: Calculated source value.
        """
        if record_id not in self.config.prepared:
            return {"error": {"code": "PREREQUISITE_REQUIRED"}}
        if record_id in self.config.rows:
            return {"error": {"code": "DUPLICATE"}}
        self.config.rows[record_id] = {"record_id": record_id, "value": value}
        return {"received": record_id}
    @tool
    def lookup(self, business_id: str) -> dict:
        """Read the stored incoming result by its business ID.

        Args:
            business_id: Source business ID.
        """
        return {"record": deepcopy(self.config.rows.get(business_id))}
    @tool
    def remove(self, business_id: str) -> dict:
        """Remove a stored result so its order may receive it again.

        Args:
            business_id: Source business ID.
        """
        self.config.rows.pop(business_id, None)
        return {"removed": business_id}

TOOL_CLASS = Producer
DATABASE_SCHEMA = [State]
'''


def _workflow_library(tmp_path, *, source=NATIVE_SOURCE):
    tools = tmp_path / "tools"
    sketches = tmp_path / "sketches"
    judges = tmp_path / "judges"
    research = tmp_path / "research"
    interfaces = tmp_path / "interfaces"
    for folder in (tools, sketches, judges, research, interfaces):
        folder.mkdir(parents=True, exist_ok=True)
    entries = {}
    for member in ("Producer", "Recipient"):
        code = source.replace("TOOL_CLASS = Producer", f"TOOL_CLASS = {member}").encode()
        path = tools / f"{member}.py"
        path.write_bytes(code)
        digest = hashlib.sha256(code).hexdigest()
        entries[member] = {"path": str(path), "code_sha256": digest}
        (sketches / f"{member}.json").write_text(json.dumps({"name": member, "description": f"{member} capabilities"}))
        (judges / f"{member}.json").write_text(json.dumps({"registered": True, "code_sha256": digest}))
    env_cfg = tmp_path / "environments.json"
    env_cfg.write_text(json.dumps(entries))
    eco_cfg = tmp_path / "ecosystems.json"
    spec = {
        "name": "Linked",
        "description": "Two offices process calculated results.",
        "keywords": ["offices"],
        "facts": "London, GBP, summer 2026.",
        "initial_time": "2026-07-20T14:00:00Z",
        "environments": {"Producer": "Issues a result.", "Recipient": "Records the result."},
        "workflow": WORKFLOW,
    }
    save_ecosystems(eco_cfg, {"Linked": spec})
    base = EnvGenConfig(
        environment_config_path=str(env_cfg),
        ecosystem_config_path=str(eco_cfg),
        tool_folder=str(tools),
        sketch_folder=str(sketches),
        judge_folder=str(judges),
        research_folder=str(research),
        temp_folder=str(tmp_path / "temp"),
        rejected_folder=str(tmp_path / "rejected"),
        report_folder=str(tmp_path / "reports"),
        log_folder=str(tmp_path / "logs" / "environments"),
    )
    generator = EcoGen.__new__(EcoGen)
    generator.config = EcoGenConfig(
        environment_config_path=str(env_cfg),
        ecosystem_config_path=str(eco_cfg),
        sketch_folder=str(sketches),
        interface_folder=str(interfaces),
        report_folder=str(tmp_path / "reports"),
        log_folder=str(tmp_path / "logs" / "ecosystem"),
    )
    generator._env_base = base
    generator.context_manager = SimpleNamespace(close_session=lambda *args, **kwargs: None)
    generator.dump_log = AsyncMock(return_value=None)
    generator.agent_model_settings = lambda *args, **kwargs: ModelSettings()
    generator.gen = AsyncMock(side_effect=AssertionError("grade must not generate"))
    generator.build_environments = AsyncMock(side_effect=AssertionError("grade must not build"))
    return generator, load_ecosystems(eco_cfg)["Linked"], entries


@pytest.mark.asyncio
async def test_design_shares_authored_document_with_each_member(gen, monkeypatch, tmp_path):
    gen.config.interface_folder = tmp_path / "published-interfaces"
    gen.config.concurrency = 1
    gen.design_agent = SimpleNamespace(name="Design")
    gen._admit = lambda: ([], {})
    gen.config.environment_config_path.write_text("{}")
    proposal = {"name": "Linked", "description": "Two offices process calculated results.",
                "environments": {"Producer": "Issues a result.", "Recipient": "Records the result."},
                "keywords": ["offices"], "facts": "London, GBP, winter 2026.",
                "initial_time": "2026-11-22T09:00:00+00:00", "workflow": WORKFLOW}

    async def design_reply(_agent, **_kwargs):
        return {"ecosystem": proposal}

    async def operation(method, *args, **kwargs):
        assert method == gen.design
        return await EcoGen.design.__wrapped__(gen, EcoGenContext("workflow-design", gen.config), *args, **kwargs)

    gen._run_stage, gen._operation = design_reply, operation
    calls = builds(gen, monkeypatch, list(proposal["environments"]))
    assert await gen.gen() == proposal
    assert (gen.config.interface_folder / "Linked.md").read_text().strip() == WORKFLOW
    assert load_ecosystems(gen.config.ecosystem_config_path)["Linked"] == proposal
    assert {call.expected_name for call in calls} == set(proposal["environments"])
    for call in calls:
        assert WORKFLOW in call.environment_guidance


def _inspection_source(wrong_result):
    # Producer reports a failed inspection as "fail"; Recipient stores approval as "yes" or "no".
    producer, recipient = NATIVE_SOURCE.split("class Recipient:")
    producer = producer.replace('"value": quantity * 2', '"inspection": "fail"')
    recipient = (recipient.replace("record_id", "reference").replace("value: int", "approval: str")
                 .replace("value: Calculated source value.", "approval: Approval decision as yes or no.")
                 .replace('"value": value', '"approved": "yes"' if wrong_result else '"approved": approval'))
    return producer + "class Recipient:" + recipient


async def _exercise_workflow(agent, context, case, objectives):
    tools = {tool.name: tool for tool in agent.tools}

    async def call(name, **arguments):
        data = json.dumps(arguments)
        ctx = ToolContext(context=context, tool_call_id="offline-call", tool_name=name, tool_arguments=data)
        return json.loads(await tools[name].on_invoke_tool(ctx, data))

    def result(text, passage, status, reason, calls):
        return {"requirement": text, "passages": [passage], "status": status,
                "reason": reason, "evidence": [event["id"] for event in calls]}

    assert "call_tool" not in tools
    descriptions = json.dumps(tools["recipient_receive"].params_json_schema)
    assert "reference" in descriptions and "yes or no" in descriptions
    issued = await call("producer_emit", quantity=3)
    reference = issued["result"]["record_id"]
    approval = {"pass": "yes", "fail": "no"}[issued["result"]["inspection"]]
    assert approval == "no"

    if case == "single_member":
        rows = [result(text, f"P{i}", "passed", "The issue step ran.", [issued])
                for i, text in enumerate(objectives, 1)]
    elif case == "readonly_only":
        refused = await call("recipient_receive", reference="MISSING", approval="no")
        readback = await call("recipient_lookup", business_id="MISSING")
        assert not refused["state_changed"] and not readback["state_changed"]
        await call("start_scenario", label="readonly check")
        bad_emit = await call("producer_emit", quantity=0)
        readback2 = await call("recipient_lookup", business_id="MISSING")
        assert not bad_emit["state_changed"] and not readback2["state_changed"]
        rows = [result(objectives[0], "P1", "passed", "Checked both without writes.", [bad_emit, readback2]),
                result(objectives[1], "P2", "passed", "Confirmed absent.", [readback2])]
    else:
        if case == "separate_worlds":
            await call("start_scenario", label="different opening world")
        prepared = await call("recipient_prepare", reference=reference)
        received = await call("recipient_receive", reference=reference, approval=approval)
        readback = await call("recipient_lookup", business_id=reference)
        stored = readback["result"]["record"]["approved"]
        rows = [result(objectives[0], "P1", "passed" if stored == approval else "failed",
                       f"Inspection was fail. Recipient recorded approval={stored}.",
                       [issued, prepared, received, readback])]
        if case == "unassessed":
            rows.append(result(objectives[1], "P2", "unassessed", "Withdrawal was not attempted.", []))
        elif case == "optional_unassessed":
            rows.append({**result(objectives[1], "P2", "unassessed", "Optional withdrawal branch had no sample.", []),
                         "optional": True})
        elif case == "optional_failed":
            rows.append({**result(objectives[1], "P2", "failed", "Optional branch hit a secondary refusal.", [readback]),
                         "optional": True})
        elif case == "all_optional":
            rows[0]["optional"] = True
            rows.append({**result(objectives[1], "P2", "unassessed", "Optional branch skipped.", []), "optional": True})
        else:
            removed = await call("recipient_remove", business_id=reference)
            after = await call("recipient_lookup", business_id=reference)
            assert after["result"]["record"] is None
            rows.append(result(objectives[1], "P2", "passed", "Withdrawn case is absent.", [removed, after]))
    if case == "invented_id":
        rows[-1]["evidence"] = ["E999"]
    return {"grade": {"requirements": rows}}


@pytest.mark.asyncio
@pytest.mark.parametrize("case,expected", [
    ("complete", "passed"), ("wrong_result", "failed"), ("malformed_verdict", "failed"),
    ("missing_tag_recovered", "passed"), ("missing_tag_failed", "failed"), ("unrelated_assertion", "incomplete"),
    ("missing_reason_recovered", "passed"), ("optional_unassessed", "passed"), ("optional_failed", "failed"),
    ("all_optional", "incomplete"), ("unassessed", "incomplete"), ("invented_id", "incomplete"),
    ("single_member", "incomplete"), ("separate_worlds", "incomplete"), ("readonly_only", "incomplete"),
    ("missing_source", "incomplete"), ("edited_interface", "incomplete"), ("wrong_clock", "incomplete"),
])
async def test_workflow_grade_runs_the_document_once(tmp_path, case, expected):
    gen, spec, entries = _workflow_library(
        tmp_path, source=_inspection_source(case in {"wrong_result", "malformed_verdict", "missing_tag_failed"}))
    objectives = [
        "Use Producer's inspection decision to record the correct approval in Recipient, then look it up.",
        "Withdraw that case and confirm it is absent from Recipient.",
    ]
    workflow = "# Inspection workflow\n\n" + "\n".join(f"- {text}" for text in [*objectives, "The office is in London."])
    spec["workflow"] = workflow
    if case == "wrong_clock":
        spec["initial_time"] = "2026-07-21T14:00:00Z"
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec})
    if case == "edited_interface":
        (gen.config.interface_folder / "Linked.md").write_text(workflow + "\nEmail the final invoice.")
    else:
        (gen.config.interface_folder / "Linked.md").write_text(workflow + "\n")
    path = Path(entries["Producer"]["path"])
    if case == "missing_source":
        path.unlink()
    stages = []
    completed = {}

    async def grade_reply(agent, *, build_prompt, context, tags, **kwargs):
        stages.append(agent.name)
        if completed:
            assert case in {"malformed_verdict", "missing_reason_recovered", "missing_tag_recovered", "missing_tag_failed"} and not agent.tools
            assert kwargs["id"] == completed["session"]
            return completed["reply"]
        packet = json.loads(build_prompt())
        assert agent.name == "WorkflowExecutionAgent" and tags == ("grade",)
        assert packet["workflow"] == workflow and list(packet["passages"]) == ["P1", "P2", "P3"]
        assert packet["members"] == spec["environments"] and "recipient_receive" in packet["catalog"]["Recipient"]
        reply = await _exercise_workflow(agent, context, case, objectives)
        if case == "malformed_verdict":
            completed.update(session=kwargs["id"], reply=reply)
            raise AssertionError("Malformed grade") from json.JSONDecodeError("Extra data", "{}", 2)
        if case in {"missing_tag_recovered", "missing_tag_failed"}:
            completed.update(session=kwargs["id"], reply=reply)
            raise AssertionError("Your final output must include the XML tag <grade></grade>.")
        if case == "unrelated_assertion":
            raise AssertionError("Business execution invariant was violated.")
        if case == "missing_reason_recovered":
            completed.update(session=kwargs["id"], reply=reply)
            return {"grade": {"requirements": [{k: v for k, v in row.items() if k != "reason"}
                                               for row in reply["grade"]["requirements"]]}}
        return reply

    gen._load_model = lambda *args, **kwargs: "offline-grade-model"
    gen._run_stage = grade_reply

    def selectable(candidate=None):
        registry = load_ecosystems(gen.config.ecosystem_config_path) if candidate is None else {"Linked": candidate}
        return "Linked" in gen._usable(registry, list(entries))

    assert not selectable()
    report = await gen.grade(name="Linked")
    assert report["status"] == expected, report
    assert report["assessment"] == "workflow_execution"
    assert "grade_version" not in report and "handoff_validation_version" not in report
    stage_count = (0 if case in {"missing_source", "edited_interface", "wrong_clock"}
                   else 2 if case in {"malformed_verdict", "missing_reason_recovered", "missing_tag_recovered", "missing_tag_failed"} else 1)
    assert stages == ["WorkflowExecutionAgent"] * stage_count
    if stages:
        assert (Path(report["artifact"]).parent / "interface.md").read_text().strip() == workflow
    saved = load_ecosystems(gen.config.ecosystem_config_path)["Linked"]
    assert "handoff_validation" not in saved and selectable() == (expected == "passed")
    if case in {"edited_interface", "wrong_clock"}:
        assert any(f["code"] == "grade_error" for f in report["findings"])
    if case == "unassessed":
        assert [r["status"] for r in report["requirements"]] == ["passed", "unassessed"]
    if case == "optional_unassessed":
        assert [r["status"] for r in report["requirements"]] == ["passed", "unassessed"]
        assert len(report["warnings"]) == 1 and report["warnings"][0]["status"] == "unassessed"
        assert not report["findings"]
    if case == "optional_failed":
        assert [r["status"] for r in report["requirements"]] == ["passed", "failed"]
        assert report["findings"][0]["requirement"] == "R2" and not report["warnings"]
    if expected in {"passed", "failed"} and case not in {"optional_unassessed", "optional_failed"}:
        assert [r["status"] for r in report["requirements"]] == [expected, "passed"]
        assert report["tool_ledger"][2]["arguments"]["approval"] == "no"
        assert saved["workflow_grade"]["passed"] == (expected == "passed")
    if case == "complete":
        from scripts.analysis.ecosystem_quality_report import quality_rows
        def current_quality():
            return quality_rows({"Linked": saved}, entries, tmp_path,
                                interface_folder=gen.config.interface_folder)[0][-1]
        assert current_quality() == "passed"
        document = gen.config.interface_folder / "Linked.md"
        document.write_text(workflow + "\nNew required interaction.")
        assert current_quality() == "unassessed"
        document.write_text(workflow + "\n")
        assert not selectable({**saved, "workflow": workflow + "\nAlso publish the receipt."})
        path.write_text(path.read_text() + "\n# revised member\n")
        assert not selectable()


def test_runner_resets_every_member_and_records_only_real_calls():
    sources = {member: NATIVE_SOURCE.replace("TOOL_CLASS = Producer", f"TOOL_CLASS = {member}").encode()
               for member in ["Producer", "Recipient"]}
    with WorkflowRunner(sources) as runtime:
        assert "error" in runtime.call("unlisted", {})
        assert "error" in runtime.call("producer_emit", [])
        assert runtime.ledger == []
        issued = runtime.call("producer_emit", {"quantity": 4})["result"]
        received = {"record_id": issued["record_id"], "value": issued["value"]}
        runtime.call("recipient_prepare", {"record_id": issued["record_id"]})
        assert runtime.call("recipient_receive", received)["outcome"] == "ok"
        assert runtime.ledger[-1]["state_changed"] is True
        assert runtime.call("recipient_receive", received)["outcome"] == "refused"
        assert runtime.ledger[-1]["state_changed"] is False

        assert runtime.start_scenario("withdrawn alternative")["scenario"] == "S2"
        assert runtime.call("producer_emit", {"quantity": 4})["result"] == issued
        record = runtime.call("recipient_lookup", {"business_id": issued["record_id"]})
        assert record["result"] == {"record": None}
        assert record["state_changed"] is False
        assert [row["scenario"] for row in runtime.ledger] == ["S1"] * 4 + ["S2"] * 2
        assert [row["id"] for row in runtime.ledger] == [f"E{i}" for i in range(1, 7)]


def test_runner_advances_all_member_clocks_together_and_resets_on_new_scenario():
    clocked_source = '''
from pydantic import BaseModel
from src.utils.decorator import tool

class ClockState(BaseModel):
    current_time: str = "2026-07-20T08:00:00Z"
    expired: bool = False

DATABASE_SCHEMA = [ClockState]

def advance(state: dict, new_time: str) -> dict:
    updated = dict(state)
    updated["current_time"] = new_time
    if new_time >= "2026-07-23T14:00:00Z":
        updated["expired"] = True
    return updated

class OfficeA:
    def __init__(self, config=None):
        self.config = ClockState(**(config or {}))

    @tool
    def check_clock(self) -> dict:
        """Read current clock and expiry status."""
        return {"current_time": self.config.current_time, "expired": self.config.expired}

class OfficeB:
    def __init__(self, config=None):
        self.config = ClockState(**(config or {}))

    @tool
    def check_clock(self) -> dict:
        """Read current clock."""
        return {"current_time": self.config.current_time}

TOOL_CLASS = OfficeA
'''
    sources = {
        "OfficeA": clocked_source.encode(),
        "OfficeB": clocked_source.replace("TOOL_CLASS = OfficeA", "TOOL_CLASS = OfficeB").encode(),
    }
    with WorkflowRunner(sources) as runtime:
        assert "advance_time" in {t.name for t in runtime.tools}
        assert "error" in runtime.advance_time("2026-07-20T08:00:00Z")
        assert "error" in runtime.advance_time("2026-07-19T00:00:00Z")
        assert runtime.ledger == []

        res = runtime.advance_time("2026-07-23T15:00:00Z")
        assert res["scenario"] == "S1"
        assert res["clocks"] == {"OfficeA": "2026-07-23T15:00:00Z", "OfficeB": "2026-07-23T15:00:00Z"}
        assert runtime.ledger == []

        a_now = runtime.call("officea_check_clock", {})["result"]
        b_now = runtime.call("officeb_check_clock", {})["result"]
        assert a_now == {"current_time": "2026-07-23T15:00:00Z", "expired": True}
        assert b_now == {"current_time": "2026-07-23T15:00:00Z"}

        runtime.start_scenario("fresh clock")
        a_reset = runtime.call("officea_check_clock", {})["result"]
        assert a_reset == {"current_time": "2026-07-20T08:00:00Z", "expired": False}


@pytest.mark.parametrize("optional", ["false", "true", 1, [], None])
def test_workflow_verdict_rejects_nonboolean_optional_requirement(optional):
    from src.gen.eco_gen.workflow_grade import _finish
    report = {"passages": {}, "tool_ledger": []}
    verdict = {"requirements": [{"requirement": "Required readback", "status": "unassessed",
                                 "reason": "No readback ran.", "optional": optional}]}
    with pytest.raises(ValueError, match="optional must be a boolean"):
        _finish(report, verdict, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("has_input", [True, False])
async def test_required_handoff_needs_source_input_and_receiving_readback(tmp_path, has_input):
    source = (NATIVE_SOURCE
        .replace('wire = {"record_id": record_id, "value": quantity * 2}',
                 'wire = {"record_id": record_id, "value": quantity * 2, "source_version": 2, "units": "lb"}')
        .replace('def receive(self, record_id: str, value: int)',
                 'def receive(self, record_id: str, value: int, source_version: int, units: str)')
        .replace('value: Calculated source value.',
                 'value: Calculated source value.\n            source_version: Released source version.\n            units: Public source units.')
        .replace('{"record_id": record_id, "value": value}',
                 '{"record_id": record_id, "value": value, "source_version": source_version, "units": units}'))
    if not has_input:
        source = source.replace('record_id = f"R{self.config.next_id}"',
                                'return {"error": "No authorized opening release input"}')
    gen, spec, _ = _workflow_library(tmp_path, source=source)
    spec["workflow"] = "Producer releases pounds with a source ID/version; Recipient must store and read back that release."
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec})

    async def assess(agent, *, context, **_kwargs):
        tools = {tool.name: tool for tool in agent.tools}

        async def call(name, **arguments):
            data = json.dumps(arguments)
            ctx = ToolContext(context=context, tool_call_id="handoff", tool_name=name, tool_arguments=data)
            return json.loads(await tools[name].on_invoke_tool(ctx, data))

        issued = await call("producer_emit", quantity=210)
        calls = [issued]
        if has_input:
            wire = issued["result"]
            calls.append(await call("recipient_prepare", record_id=wire["record_id"]))
            calls.append(await call("recipient_receive", **wire))
            readback = await call("recipient_lookup", business_id=wire["record_id"])
            calls.append(readback)
            assert readback["result"]["record"] == {
                "record_id": "R1", "value": 420, "source_version": 2, "units": "lb",
            }
        else:
            assert issued["outcome"] == "refused"
        return {"grade": {"requirements": [{
            "requirement": spec["workflow"], "status": "passed" if has_input else "unassessed",
            "reason": ("Recipient readback retains the actual released ID, version, pounds and units."
                       if has_input else "Producer lacks the authorized opening release input; its owner must supply it before assessment."),
            "evidence": [call["id"] for call in calls],
        }]}}

    gen._load_model = lambda *_args, **_kwargs: "offline-grade-model"
    gen._run_stage = assess
    report = await gen.grade(name="Linked")
    assert report["status"] == ("passed" if has_input else "incomplete")
    assert not report["findings"] and not report["warnings"] and not report.get("errors")
    assert len(report["tool_ledger"]) == (4 if has_input else 1)
    saved = load_ecosystems(gen.config.ecosystem_config_path)["Linked"]
    assert ("workflow_grade" in saved) == has_input


@pytest.mark.asyncio
async def test_empty_workflow_output_retains_native_ledger_and_last_response(tmp_path):
    from src.gen import GenContextManager, GenLogger

    gen, _, _ = _workflow_library(tmp_path)
    gen.context_manager = GenContextManager()
    gen.logger = GenLogger(gen.config.log_folder)
    gen.logger.log_token_usage = AsyncMock(return_value={"requests": 1})
    gen._parse_run_result = lambda _output: [{"role": "assistant", "reasoning_content": "Unfinished assessment"}]
    gen._load_model = lambda *_args, **_kwargs: "offline-grade-model"
    del gen.dump_log  # Exercise the normal stage log, not a synthesized final verdict.

    async def execute(agent, *, context, input, **_kwargs):
        tool = next(tool for tool in agent.tools if tool.name == "producer_emit")
        data = json.dumps({"quantity": 3})
        ctx = ToolContext(context=context, tool_call_id="empty-output", tool_name=tool.name, tool_arguments=data)
        assert json.loads(await tool.on_invoke_tool(ctx, data))["outcome"] == "ok"
        return SimpleNamespace(final_output="", input=input)

    gen._run_agent = AsyncMock(side_effect=execute)
    report = await gen.grade(name="Linked")
    assert report["status"] == "incomplete"
    assert report["requirements"] == report["findings"] == []
    assert "AssertionError" in report["errors"]["collaboration"]
    assert len(report["tool_ledger"]) == 1 and report["tool_ledger"][0]["state_changed"]
    assert json.loads(Path(report["artifact"]).read_text())["tool_ledger"] == report["tool_ledger"]
    gen._run_agent.assert_awaited_once()
    logs = list(gen.config.log_folder.glob("*.json"))
    assert len(logs) == 1
    response = json.loads(logs[0].read_text())["WorkflowExecutionAgent"][-1]
    assert response["output"] == "" and response["messages"][-1]["reasoning_content"] == "Unfinished assessment"
    assert "finish_reason" not in response
    assert "workflow_grade" not in load_ecosystems(gen.config.ecosystem_config_path)["Linked"]


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", ["member", "workflow", "source"])
async def test_old_receipt_cannot_certify_changed_workflow_or_member(tmp_path, changed):
    from src.gen.eco_gen import _require_workflow_grade
    from src.gen.eco_gen.registry import ecosystem_fingerprint

    gen, spec, entries = _workflow_library(tmp_path)
    hashes = {name: entry["code_sha256"] for name, entry in entries.items()}
    spec["workflow_grade"] = {"passed": True, "contract_hash": ecosystem_fingerprint(spec), "source_hashes": hashes}
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec})
    gen.grade = AsyncMock(return_value={"status": "incomplete"})
    await _require_workflow_grade(gen, spec, gen.config.ecosystem_config_path)
    gen.grade.assert_not_awaited()

    if changed == "member":
        spec["environments"]["BankDesk"] = "Reconciles legitimate bank statements."
        spec["workflow"] += "\nBankDesk must reconcile the payment against its statement."
        # A passing old registry contract cannot stand in for the requested extension.
        with pytest.raises(RuntimeError, match="changed before workflow admission"):
            await _require_workflow_grade(gen, spec, gen.config.ecosystem_config_path)
        gen.grade.assert_not_awaited()
    elif changed == "workflow":
        spec["workflow"] += "\nRecipient must publish a versioned receipt."
    else:
        path = Path(entries["Producer"]["path"])
        path.write_text(path.read_text() + "\n# Changed implementation identity\n")
    save_ecosystems(gen.config.ecosystem_config_path, {"Linked": spec})
    with pytest.raises(RuntimeError, match="Workflow Grade incomplete"):
        await _require_workflow_grade(gen, spec, gen.config.ecosystem_config_path)
    gen.grade.assert_awaited_once_with(name="Linked")

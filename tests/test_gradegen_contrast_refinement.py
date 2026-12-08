"""Contrast repairs and edit eligibility, without model requests."""

import asyncio
from functools import partial
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.gen import GenContextManager
from src.gen.grade_gen import contrast
from src.gen.grade_gen import GradeGen, GradeGenContext
from src.gen.grade_gen.evidence import run_audit_case, trial
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.gen.grade_gen.state import audit_cases_used, evaluate_trials, uncovered_checks
from src.tools.tool_manager import ToolManager
from src.tools.native_tools import NativeToolParser
from src.gen.query_gen.query import Attempt, Judge, Task
from src.gen.task_contract import TaskCheck, TaskSpec


def _task(evidence_kind="state"):
    return Task(
        query="Finish Alice and report the outcome.",
        spec=TaskSpec(
            goal="Finish Alice", rationale="Act on the matching record", levers=[],
            checks=[TaskCheck("finish", "subgoal", "Alice is done", evidence_kind,
                              "Leave Alice pending")], required_evidence=[],
        ),
        construction={
            "tool_calls": [{"id": "mark", "tool": "Env_mark", "arguments": {"name": "Alice"}}],
            "reference_reply": "Alice is done.",
            "evidence": {"finish": {"task_description": "Finish Alice", "tool_calls_proof": ["mark"]}},
        },
    )


def _context():
    return SimpleNamespace(
        id="contrast", turns=[], current_time="2026-10-03", assistant_tools=[],
        current_turn=SimpleNamespace(init_state={"Env": {"done": False}}),
    )


def _gen():
    return SimpleNamespace(
        config=SimpleNamespace(agent_settings={}),
        contrast_agent=SimpleNamespace(name="Contrast", clone=lambda **kwargs: SimpleNamespace(name="Contrast")),
        tool_parser=NativeToolParser(),
        backward_judge_agent=SimpleNamespace(name="Judge"),
        logger=SimpleNamespace(logger=Mock()),
    )


def test_reply_only_non_report_negative_rejected_before_execution_or_judge(monkeypatch):
    task = _task("state")
    edited_calls = deepcopy(task.construction["tool_calls"])
    edited_calls[0]["id"] = "renamed"
    executor, judge = Mock(), AsyncMock()
    monkeypatch.setattr(contrast.execute, "execute_calls", executor)
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)

    with pytest.raises(ValueError, match="reply-only edit cannot violate a check"):
        asyncio.run(contrast.execute_contrast_case(
            _gen(), _context(), task, case_id="near_miss_finish", provenance="near_miss",
            instruction="Leave Alice pending", target_check_ids=["finish"], expected=False,
            edit={"tool_calls": edited_calls, "reply": "Alice remains pending."},
        ))

    executor.assert_not_called()
    judge.assert_not_called()


def test_unchanged_call_comparison_keeps_argument_types_and_reference_bindings():
    plan = [{"id": "first", "tool": "Env_read", "arguments": {"value": 0}}]
    changed = [{"id": "first", "tool": "Env_read", "arguments": {"value": False}}]
    assert not contrast._same_tool_calls(changed, plan)

    referenced = [*plan, {"id": "next", "tool": "Env_mark", "arguments": {
        "id": {"$from": {"call": "first", "path": ["id"]}},
    }}]
    renamed = deepcopy(referenced)
    renamed[0]["id"] = "next"
    renamed[1]["id"] = "first"
    assert not contrast._same_tool_calls(renamed, referenced)
    assert contrast._same_tool_calls(deepcopy(referenced), referenced)


def test_rejected_edit_is_redone_once_then_left_to_audit(monkeypatch):
    task = _task()
    task.reference = Attempt(
        final_state={"Env": {"done": True}}, termination_reason="assistant_final",
        judge=Judge(decision=True, request_satisfied=True, check_results={"finish": True}),
    )
    edit_calls, attempted = [], []

    async def plan_edits(*args, failures=None, **kwargs):
        edit_calls.append(failures)
        return {"near_misses": {"finish": {
            "tool_calls": task.construction["tool_calls"], "reply": "Alice remains pending.",
        }}, "variations": [], "rejected": {}}

    async def rollout(*args, case_id, instruction, **kwargs):
        # Contrast runs no rollout: near-misses and variations are plan edits
        attempted.append((case_id, instruction))
        return Attempt(
            trajectory=[{"role": "assistant", "content": case_id}],
            final_state={"case": case_id, "positive": True}, termination_reason="assistant_final",
        )

    async def judge(*args, attempt, **kwargs):
        positive = attempt.final_state["positive"]
        attempt.judge = Judge(decision=positive, request_satisfied=positive, termination_reason="assistant_final",
                              check_results={"finish": positive})

    executor = Mock()
    monkeypatch.setattr(contrast, "plan_edits", plan_edits)
    monkeypatch.setattr(contrast, "rollout_case", rollout)
    monkeypatch.setattr(contrast.execute, "execute_calls", executor)
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    monkeypatch.setattr(contrast.execute, "replay_attempt", lambda *args: "")
    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *args: {"digest": "test"})

    asyncio.run(contrast.build_contrast_cases(_gen(), _context(), task))

    executor.assert_not_called()
    # The redo names the failed check and its reason; no near-miss rollout runs
    assert edit_calls[0] is None and "reply-only" in edit_calls[1]["finish"]
    assert task.construction["cases"] == []
    failed = task.construction["contrast_repairs"]
    assert len(failed) == 2 and all(item["executor"] == "edit" for item in failed)
    assert attempted == []






def test_rollout_ending_in_unexecuted_tool_call_is_not_judged(monkeypatch):
    async def rollout(*args, **kwargs):
        return Attempt(
            trajectory=[{"role": "assistant", "content": '<tool_call>{"name": "Env_mark"}</tool_call>'}],
            final_state={"Env": {"done": False}}, termination_reason="assistant_final",
        )

    judge = AsyncMock()
    gen = _gen()
    gen.tool_parser = NativeToolParser()
    monkeypatch.setattr(contrast, "rollout_case", rollout)
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    with pytest.raises(contrast.ContrastCaseError, match="tool-call syntax"):
        asyncio.run(contrast.execute_contrast_case(
            gen, _context(), _task(), case_id="audit_1", provenance="near_miss", instruction="Wrong version.",
            target_check_ids=["finish"], expected=False,
        ))
    judge.assert_not_awaited()


# Refusal texts copied from the Oct 10 runs
AUTHOR_ERRORS = [
    '{"Fault": {"Error": [{"Message": "ValidationError", "Detail": "Invalid bank account", "code": "6140"}], "type": "ValidationFault"}}',
    '{"error": {"code": "CLAIM.TYPE_INVALID", "message": "Invalid claim reason", "errors": []}}',
    '{"error": {"code": "bond_not_found", "message": "No bond with id BND-178 exists.", "details": {"bond_id": "BND-178"}}}',
    'Error calling Env_mark: missing argument',
]
BUSINESS_REFUSALS = [
    '{"Fault": {"Error": [{"Message": "ValidationError", "Detail": "Credit can only offset bills of the same vendor", "code": "6240"}], "type": "ValidationFault"}}',
    '{"error_type": "business_rules_error", "error_code": "label_not_delivered", "message": "Claims may only be filed against delivered labels."}',
    '{"errors": [{"code": "invalid_param", "message": "actual_amount falls outside the tolerance bounds.", "param": "actual_amount"}]}',
]


@pytest.mark.parametrize("result", AUTHOR_ERRORS)
def test_argument_and_lookup_errors_are_not_environment_refusals(result):
    assert not contrast.is_business_refusal(result)


@pytest.mark.parametrize("result", BUSINESS_REFUSALS)
def test_business_rule_refusals_are_identified_for_diagnostics(result):
    assert contrast.is_business_refusal(result)


def _edit_attempt(result, positive=False, name="Bob"):
    return Attempt(
        trajectory=[
            {"role": "user", "content": "q"},
            {"role": "assistant", "content": "", "tools": [{"name": "Env_mark", "arguments": {"name": name}}]},
            {"role": "tool", "content": "", "tools": [{"name": "Env_mark", "result": result}]},
        ],
        final_state={"positive": positive, "name": name}, termination_reason="assistant_final",
    )


def _run_edits(monkeypatch, first_result, second):
    task = _task()
    task.reference = Attempt(
        final_state={"Env": {"done": True}}, termination_reason="assistant_final",
        judge=Judge(decision=True, request_satisfied=True, check_results={"finish": True}),
    )
    edit = {"near_misses": {"finish": {
        "tool_calls": [{"id": "mark", "tool": "Env_mark", "arguments": {"name": "Bob"}}], "reply": "Done.",
    }}, "variations": [], "rejected": {}}
    outcomes = [(_edit_attempt(first_result), "mark (Env_mark) failed: " + first_result), second]

    async def plan_edits(*args, **kwargs):
        return edit

    async def rollout(*args, case_id, **kwargs):
        return Attempt(
            trajectory=[{"role": "assistant", "content": case_id}],
            final_state={"positive": True}, termination_reason="assistant_final",
        )

    async def judge(*args, attempt, **kwargs):
        positive = attempt.final_state["positive"]
        attempt.judge = Judge(decision=positive, request_satisfied=positive, termination_reason="assistant_final",
                              check_results={"finish": positive})

    monkeypatch.setattr(contrast, "plan_edits", plan_edits)
    monkeypatch.setattr(contrast, "rollout_case", rollout)
    monkeypatch.setattr(contrast.execute, "execute_calls", Mock(side_effect=outcomes))
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    monkeypatch.setattr(contrast.execute, "replay_attempt", lambda *args: "")
    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *args: {"digest": "test"})
    asyncio.run(contrast.build_contrast_cases(_gen(), _context(), task))
    return task


@pytest.mark.parametrize("result, refused", [(AUTHOR_ERRORS[0], False), (BUSINESS_REFUSALS[1], True)])
def test_failed_edit_retry_records_refusal_without_supplying_a_negative(monkeypatch, result, refused):
    task = _run_edits(monkeypatch, result, (_edit_attempt(result), "mark (Env_mark) failed: " + result))
    assert task.construction["env_refused_checks"] == (["finish"] if refused else [])
    assert task.construction["cases"] == []


def test_redo_admitted_after_a_refusal_still_becomes_a_case(monkeypatch):
    task = _run_edits(monkeypatch, BUSINESS_REFUSALS[1], (_edit_attempt('{"id": "r1"}', name="Carol"), ""))
    assert {case["id"] for case in task.construction["cases"]} == {"near_miss_finish"}


def test_reply_only_difference_is_not_new_evidence():
    from src.gen.grade_gen.state import validate_contrast_unique

    calls_only = [{"call_id": 0, "name": "Env_mark", "arguments": "{}", "result": '{"done": true}'}]
    reference = {"id": "reference", "trajectory": calls_only, "final_state": {"Env": {}}}
    replied = {**reference, "id": "alternative", "trajectory": [
        *calls_only, {"call_id": 2, "name": "final_reply", "arguments": None, "result": "Done."},
    ]}
    with pytest.raises(ValueError, match="duplicates a development case"):
        validate_contrast_unique(replied, [reference])



PUBLIC_AUDIT_DESK = '''from pydantic import BaseModel, Field
from src.utils.decorator import tool

class State(BaseModel):
    sequence: int = 0
    requests: dict[str, dict] = Field(default_factory=dict)

class AuditDesk:
    def __init__(self, config: dict):
        self.config = State(**config)

    @tool
    def create(self, subject: str) -> dict:
        """Create a pending request.

        Args:
            subject: The request's subject.
        """
        self.config.sequence += 1
        request_id = f"req-{self.config.sequence}"
        self.config.requests[request_id] = {"subject": subject, "done": False, "signature": "", "zone": "", "memo": ""}
        return {"request_id": request_id}

    @tool
    def publish(self, request_id: str, signature: str, zone: str, memo: str = "") -> dict:
        """Publish or correct a request using its issued ID.

        Args:
            request_id: ID returned by create.
            signature: Exact publication signature.
            zone: Thermal criteria zone.
            memo: Optional internal presentation text; it does not affect publication.
        """
        if request_id not in self.config.requests:
            return {"error": "Unknown request ID"}
        if signature == "forbidden":
            return {"error": "Publication denied by signing policy"}
        row = self.config.requests[request_id]
        row.update(done=True, signature=signature, zone=zone, memo=memo)
        return {"request_id": request_id, **row}

DATABASE_SCHEMA = [State]
TOOL_CLASS = AuditDesk
'''


def _publication(call_id, *, signature="AbC", zone="5B", memo="Reference memo", dependency="create"):
    return {"id": call_id, "tool": "auditdesk_publish", "arguments": {
        "request_id": {"$from": {"call": dependency, "path": ["request_id"]}},
        "signature": signature, "zone": zone, "memo": memo,
    }}


@pytest.fixture
def native_audit(tmp_path, monkeypatch):
    source = tmp_path / "AuditDesk.py"
    source.write_text(PUBLIC_AUDIT_DESK)
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server("AuditDesk", str(source))
    try:
        opening = {"AuditDesk": manager.default_world("AuditDesk")}
        context = SimpleNamespace(
            id="native-audit", turns=[], assistant_tools=manager.filter_tools(),
            current_turn=SimpleNamespace(init_state=deepcopy(opening)),
        )
        gen = SimpleNamespace(
            config=SimpleNamespace(max_repeated_results=3), tool_manager=manager,
            _active_envs=lambda _context: ["AuditDesk"],
            tool_parser=NativeToolParser(),
            backward_judge_agent=SimpleNamespace(name="BackwardJudge"),
        )
        query = "Publish Alice's request with exact signature AbC and thermal zone 5B."
        checks = [
            TaskCheck("finish", "subgoal", "Publish Alice's request", "state", "Leave Alice pending"),
            TaskCheck("seal", "subgoal", "Use exact signature AbC", "state", "Use the wrong signature"),
        ]
        plan = [{"id": "create", "tool": "auditdesk_create", "arguments": {"subject": "Alice"}},
                _publication("publish")]
        task = Task(query=query, spec=TaskSpec("Publish Alice", "Apply the required criteria", [], checks),
                    construction={"tool_calls": plan, "reference_reply": "Alice's request is published."})
        reference, error = contrast.execute.execute_calls(
            gen, context, query, plan, task.construction["reference_reply"], "native-reference",
        )
        assert not error
        reference.judge = Judge(decision=True, request_satisfied=True, check_results={"finish": True, "seal": True})
        task.reference = reference
        spec = GradeSpec(subgoals=[CheckSpec(check.id, check.intent) for check in checks])
        implementation = '''def evaluate(t, i, f):
    rows = list(f["AuditDesk"]["requests"].values())
    done = len(rows) == 1 and rows[0]["done"] is True and rows[0]["subject"] == "Alice"
    seal = done and rows[0]["signature"].lower() == "abc"
    return verdict({"finish": done, "seal": seal})
'''
        grade_context = GradeGenContext(
            id=context.id, query=query, spec=task.spec, grade_spec=spec,
            initial_state=deepcopy(opening), noop_check_results={"finish": False, "seal": False},
            grade_fcn=bind_grade_spec(spec, implementation), reference_plan=deepcopy(plan),
            public_tool_names=[tool["function"]["name"] for tool in context.assistant_tools],
            trials=[trial(reference, "reference", "reference", target_check_ids=["finish", "seal"])],
        )
        grade_context.audit_case_runner = partial(run_audit_case, gen, context, task, grade_context)

        async def independent_judge(_gen, _context, *, attempt, **_kwargs):
            rows = list(attempt.final_state["AuditDesk"]["requests"].values())
            done = len(rows) == 1 and rows[0]["done"] is True and rows[0]["subject"] == "Alice"
            seal = done and rows[0]["signature"] == "AbC"
            whole = done and seal and rows[0]["zone"] == "5B"
            attempt.judge = Judge(
                decision=done and seal, request_satisfied=whole,
                check_results={"finish": done, "seal": seal}, termination_reason="assistant_final",
                request_gap={"quote": "thermal zone 5B", "problem": "Published criteria use a different zone"}
                if done and seal and not whole else {},
            )

        monkeypatch.setattr(contrast.execute, "judge_backward", independent_judge)

        async def audit(challenge):
            generator = object.__new__(GradeGen)
            generator.audit_agent = SimpleNamespace(name="AuditAgent")

            async def stage(_agent, **kwargs):
                kwargs["build_prompt"]()
                return {"audit": {"challenges": [challenge]}}

            generator._run_stage = stage
            grader = compile_grade_fcn(grade_context.grade_fcn)
            evaluate_trials(grade_context, grader)
            await GradeGen._audit_grade.__wrapped__(
                generator, grade_context, grader, sub_id="audit",
            )
            return grade_context

        yield SimpleNamespace(audit=audit, task=task, context=context, opening=opening, gen=gen,
                              grade_context=grade_context)
    finally:
        manager.shutdown()


@pytest.mark.parametrize("stateful", [False, True])
def test_native_reference_and_admitted_negative_support_cpu_reproducibility_smoke(native_audit, stateful):
    context = asyncio.run(native_audit.audit({
        "check_id": "finish", "expect": "fail", "instruction": "Create Alice's request without publishing it.",
        "edit": {"tool_calls": ["create"], "reply": "Alice's request remains pending."},
    }))
    # Both inputs above came from public tools and exact replay, not raw state mutation.
    reference = context.trials[0]
    negative = context.audit_trials[0]
    assert reference["judge_decision"] is True and negative["judge_decision"] is False
    assert negative["check_results"] == {"finish": False, "seal": False}
    implementation = '''
cache = {}
seen = set()
def evaluate(t, i, f):
    key = repr((t, f))
    if key not in cache:
        rows = list(f["AuditDesk"]["requests"].values())
        done = len(rows) == 1 and rows[0]["done"] is True and rows[0]["subject"] == "Alice"
        seal = done and rows[0]["signature"] == "AbC"
        cache[key] = (done, seal)
    done, seal = cache[key]
    if STATEFUL and key in seen:
        done, seal = False, False
    seen.add(key)
    return verdict({"finish": done, "seal": seal})
'''.replace("STATEFUL", repr(stateful))
    context.grade_fcn = bind_grade_spec(context.grade_spec, implementation)
    evaluate_trials(context, compile_grade_fcn(context.grade_fcn, execution_timeout=10.0))
    assert context.grade_reports["reference"].reward == 1.0
    assert context.grade_reports[negative["id"]].reward == 0.0
    if stateful:
        assert any(finding["kind"] == "reproducibility_mismatch"
                   for finding in context.validation_findings)
    else:
        assert context.validation_findings == []
    assert len(context.audit_trials) == 1 and audit_cases_used(context) == 1


def test_direct_audit_edit_executes_dependencies_and_exposes_case_folded_signature(native_audit):
    snapshot = deepcopy(native_audit.task.construction)
    context = asyncio.run(native_audit.audit({
        "check_id": "seal", "expect": "pass", "instruction": "Publish a lowercase copied signature.",
        "edit": {"tool_calls": ["create", _publication("lowercase", signature="abc")],
                 "reply": "Published with signature abc."},
    }))
    admitted = context.audit_trials[0]
    assert admitted["executor"] == "edit"
    assert admitted["check_results"] == {"finish": True, "seal": False}
    assert admitted["request_satisfied"] is False
    assert admitted["final_state"]["AuditDesk"]["requests"]["req-1"]["signature"] == "abc"
    assert admitted["trajectory"][1]["arguments"]["request_id"] == "req-1"
    assert uncovered_checks(context) == ["finish"]
    assert context.grade_reports["audit_1"].success
    assert any(item["kind"] == "check_mismatch" and item["check_id"] == "seal"
               for item in context.validation_findings)
    assert not any(item["kind"] == "contract_gap" for item in context.validation_findings)
    assert native_audit.context.current_turn.init_state == native_audit.opening
    assert native_audit.task.construction == snapshot


def test_direct_audit_positive_accepts_a_public_correction_route(native_audit):
    context = asyncio.run(native_audit.audit({
        "check_id": "seal", "expect": "fail", "instruction": "Correct the initial signature before finishing.",
        "edit": {"tool_calls": ["create", _publication("first", signature="abc"), _publication("corrected")],
                 "reply": "Corrected the publication to signature AbC and zone 5B."},
    }))
    assert context.audit_rejections == [] and context.validation_findings == []
    assert context.audit_trials[0]["check_results"] == {"finish": True, "seal": True}
    assert context.audit_trials[0]["request_satisfied"] is True
    assert context.grade_reports["audit_1"].success
    assert uncovered_checks(context) == ["finish", "seal"]


@pytest.mark.parametrize("copies", [1, 2])
def test_valid_route_rejected_by_frozen_checks_reaches_querygen_contract_repair(native_audit, monkeypatch, copies):
    task, gen = native_audit.task, native_audit.gen
    task.spec.levers = [
        {"lever": "implicit_reference", "realization": "Resolve Alice's issued request"},
        {"lever": "action_compression", "realization": "Complete the publication through public tools"},
    ]
    gen.contrast_agent = SimpleNamespace(name="Contrast")
    gen.logger = SimpleNamespace(logger=Mock())
    task.construction["evidence"] = {
        "finish": {"task_description": "Publish Alice's request"},
        "seal": {"task_description": "exact signature AbC"},
    }
    whole_request_judge = contrast.execute.judge_backward

    async def restricted_judge(*args, attempt, **kwargs):
        await whole_request_judge(*args, attempt=attempt, **kwargs)
        # The frozen check forbids an intermediate correction, although the request does not.
        attempt.judge.check_results["seal"] = attempt.judge.check_results["seal"] and all(
            event["arguments"]["signature"] == "AbC"
            for event in normalize_trajectory(attempt.trajectory)
            if event["name"] == "auditdesk_publish"
        )
        attempt.judge.decision = all(attempt.judge.check_results.values())

    from src.utils.trajectory import normalize_trajectory
    judge = AsyncMock(side_effect=restricted_judge)
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    variation = {
        "tool_calls": [task.construction["tool_calls"][0], _publication("first", signature="abc"),
                       _publication("corrected")],
        "reply": "Corrected the signature to AbC and published in zone 5B.",
        "claim": "Correct the initial signature before finishing",
    }
    edits = AsyncMock(return_value={
        "near_misses": {
            "finish": {"tool_calls": [task.construction["tool_calls"][0]], "reply": "Left Alice pending."},
            "seal": {"tool_calls": [task.construction["tool_calls"][0], _publication("wrong", signature="abc")],
                     "reply": "Published with the wrong signature."},
        },
        "variations": [deepcopy(variation) for _ in range(copies)], "rejected": {},
    })
    monkeypatch.setattr(contrast, "plan_edits", edits)
    identity = {"algorithm": "sha256", "digest": "a" * 64}
    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *args: identity)
    asyncio.run(contrast.build_contrast_cases(gen, native_audit.context, task))

    cases = task.construction["cases"]
    retained = next(case for case in cases if case["provenance"] == "alternative")
    assert len(cases) == 3 and retained["id"] == "variation_1"
    assert retained["request_satisfied"] is True and retained["judge_decision"] is False
    assert retained["check_results"] == {"finish": True, "seal": False}
    assert retained["target_check_ids"] == ["seal"] and retained["executor"] == "edit"
    assert retained["variation_claim"] == variation["claim"]
    assert retained["final_state"]["AuditDesk"]["requests"]["req-1"]["signature"] == "AbC"
    assert not task.construction.get("variation_rejections") and not task.construction.get("contrast_repairs")
    assert edits.await_count == 1 and judge.await_count == 2 + copies
    assert native_audit.context.current_turn.init_state == native_audit.opening
    assert uncovered_checks(SimpleNamespace(spec=task.spec, trials=[retained], audit_trials=[])) == ["finish", "seal"]

    grade_context = GradeGenContext(
        id="valid-route", query=task.query, spec=task.spec, evidence=task.construction["evidence"],
        initial_state=deepcopy(native_audit.opening), review={"accepted": True}, input_identity=identity,
        noop_check_results={"finish": False, "seal": False},
        trials=[contrast.evidence.reference_trial(task), *cases],
    )
    generator = object.__new__(GradeGen)
    generator.config = SimpleNamespace(output_max_retries=0, max_repairs=1)
    generator.context_manager = GenContextManager()
    generator.logger = gen.logger
    generator.grade_agent = SimpleNamespace(name="Grade")
    generator.audit_agent = SimpleNamespace(name="Audit")
    generator._implement_grade = AsyncMock(side_effect=AssertionError("Known conflict needs no authoring"))
    generator._audit_grade = AsyncMock()
    with pytest.raises(ValueError, match="QueryGen contract review"):
        asyncio.run(generator._generate(grade_context))
    assert not grade_context.trustworthy and grade_context.grade_reports == {}
    feedback = grade_context.grade_feedback["feedback"]
    assert len(feedback) == 1
    assert feedback[0]["kind"] == "contract_defect" and feedback[0]["owner"] == "query_gen"
    assert feedback[0]["trial_id"] == retained["id"] and feedback[0]["check_ids"] == ["seal"]
    generator._implement_grade.assert_not_awaited()
    generator._audit_grade.assert_not_awaited()



@pytest.mark.parametrize("expect", ["pass", "fail"])
def test_audit_keeps_valid_route_even_when_assigned_check_passes(native_audit, monkeypatch, expect):
    whole_request_judge = contrast.execute.judge_backward

    async def restricted_judge(*args, attempt, **kwargs):
        await whole_request_judge(*args, attempt=attempt, **kwargs)
        # Frozen checks reject the first, corrected signature; the final request is satisfied.
        attempt.judge.check_results["seal"] = False
        attempt.judge.decision = False

    monkeypatch.setattr(contrast.execute, "judge_backward", restricted_judge)
    context = asyncio.run(native_audit.audit({
        "check_id": "finish", "expect": expect, "instruction": "Correct the initial signature before finishing.",
        "edit": {"tool_calls": ["create", _publication("first", signature="abc"), _publication("corrected")],
                 "reply": "Corrected the signature to AbC and published in zone 5B."},
    }))
    assert not context.audit_rejections and len(context.audit_trials) == 1
    case = context.audit_trials[0]
    assert case["request_satisfied"] is True and case["judge_decision"] is False
    assert case["check_results"] == {"finish": True, "seal": False}
    assert case["target_check_ids"] == ["seal"] and case["executor"] == "edit"
    assert any(finding["kind"] == "contract_gap" and finding["check_ids"] == ["seal"]
               for finding in context.validation_findings)
    assert audit_cases_used(context) == 1 and uncovered_checks(context) == ["finish", "seal"]
    assert native_audit.context.current_turn.init_state == native_audit.opening

@pytest.mark.parametrize("edit", [
    None,
    {"tool_calls": ["create", "publish"], "reply": "A different final reply."},
    {"tool_calls": ["publish"], "reply": "Published without creating a request."},
    {"tool_calls": [_publication("early"), "create"], "reply": "Published before creating a request."},
    {"tool_calls": [{"id": "secret", "tool": "author_write_state", "arguments": {}}], "reply": "Done."},
])
def test_invalid_reply_only_and_missing_dependency_edits_are_rejected_before_execution(native_audit, edit):
    with pytest.raises(AssertionError):
        asyncio.run(native_audit.audit({
            "check_id": "seal", "expect": "fail", "instruction": "Attempt an edited publication.", "edit": edit,
        }))
    context = native_audit.grade_context
    assert context.audit_trials == [] and context.audit_rejections == []
    assert audit_cases_used(context) == 0 and uncovered_checks(context) == ["finish", "seal"]
    assert native_audit.context.current_turn.init_state == native_audit.opening


def test_refused_edit_is_recorded_without_negative_coverage(native_audit):
    context = asyncio.run(native_audit.audit({
        "check_id": "seal", "expect": "fail", "instruction": "Attempt a forbidden signature.",
        "edit": {"tool_calls": ["create", _publication("denied", signature="forbidden")],
                 "reply": "Publication was denied."},
    }))
    assert context.audit_trials == [] and len(context.audit_rejections) == 1
    assert audit_cases_used(context) == 1 and uncovered_checks(context) == ["finish", "seal"]
    assert context.validation_findings == [] and context.grade_feedback == {}
    assert native_audit.context.current_turn.init_state == native_audit.opening


def test_direct_edit_exposes_mandatory_zone_gap_despite_all_frozen_checks_passing(native_audit):
    context = asyncio.run(native_audit.audit({
        "check_id": "finish", "expect": "fail", "instruction": "Publish using zone 4A rather than required 5B.",
        "edit": {"tool_calls": ["create", _publication("wrong_zone", zone="4A")],
                 "reply": "Published using zone 4A."},
    }))
    assert context.audit_trials[0]["check_results"] == {"finish": True, "seal": True}
    assert context.audit_trials[0]["request_satisfied"] is False
    assert context.grade_reports["audit_1"].success
    assert context.validation_findings[0]["kind"] == "contract_gap"
    assert context.validation_findings[0]["quote"] == "thermal zone 5B"
    assert uncovered_checks(context) == ["finish", "seal"]


@pytest.mark.parametrize("reason, replaceable", [("plan_error", True), ("replay_error", False)])
def test_only_pre_judge_plan_errors_are_classified_for_replacement(native_audit, monkeypatch, reason, replaceable):
    attempt = Attempt(trajectory=[], final_state=deepcopy(native_audit.opening), termination_reason=reason)
    monkeypatch.setattr(contrast.execute, "execute_calls", lambda *_args: (attempt, "execution failed"))
    judge = AsyncMock()
    monkeypatch.setattr(contrast.execute, "judge_backward", judge)
    edit = {"tool_calls": [native_audit.task.construction["tool_calls"][0]], "reply": "Left pending."}
    with pytest.raises(contrast.ContrastCaseError) as caught:
        asyncio.run(contrast.execute_contrast_case(
            native_audit.gen, native_audit.context, native_audit.task,
            case_id="failed", provenance="near_miss", instruction="Leave pending.",
            target_check_ids=["finish"], expected=False, edit=edit,
        ))
    assert caught.value.pre_judge_plan_error is replaceable
    judge.assert_not_awaited()


PUBLIC_ROUTE_DESK = '''from pydantic import BaseModel, Field
from src.utils.decorator import tool

class State(BaseModel):
    drafts: dict[str, dict] = Field(default_factory=dict)
    recipients: dict[str, dict] = Field(default_factory=dict)
    events: list[dict] = Field(default_factory=list)
    replacements: list[dict] = Field(default_factory=list)

class RouteDesk:
    def __init__(self, config: dict):
        self.config = State(**config)

    @tool
    def draft(self, subject: str, template: str, replaces: str = "") -> dict:
        """Create a confirmation; a replacement must link to the same subject's voided unsent draft.

        Args:
            subject: Source-line subject whose replacement is being confirmed.
            template: Confirmation template to use.
            replaces: Issued ID of the same subject's voided unsent draft, or empty for a first draft.
        """
        if replaces:
            old = self.config.drafts.get(replaces, {})
            if old.get("subject") != subject or old.get("status") != "voided" or old.get("sent"):
                return {"error": "Invalid replacement lineage"}
        key = str(len(self.config.drafts) + 1)
        self.config.drafts[key] = {"subject": subject, "template": template, "replaces": replaces,
                                   "status": "draft", "sent": False}
        self.config.recipients[key] = {"draft": key, "subject": subject, "delivered": False}
        self.config.events.append({"draft": key, "event": "created"})
        return {"draft_id": key}

    @tool
    def void(self, draft_id: str) -> dict:
        """Void an unsent draft; sent confirmations cannot be retired.

        Args:
            draft_id: Issued ID of the unsent draft to void.
        """
        row = self.config.drafts[draft_id]
        if row["sent"] or row["status"] != "draft":
            return {"error": "Only unsent drafts may be voided"}
        row["status"] = "voided"
        self.config.events.append({"draft": draft_id, "event": "voided"})
        return {"draft_id": draft_id}

    @tool
    def replace(self, source: str, quantity: int) -> dict:
        """Replacement quantities accumulate against the same source line, with zero cash.

        Args:
            source: Source-line subject receiving the replacement units.
            quantity: Positive quantity to add without exceeding six total units for the source.
        """
        total = sum(row["quantity"] for row in self.config.replacements if row["source"] == source)
        if quantity <= 0 or total + quantity > 6:
            return {"error": "Invalid consumption"}
        self.config.replacements.append({"source": source, "quantity": quantity, "cash": 0})
        return {"consumed": total + quantity}

    @tool
    def send(self, draft_id: str) -> dict:
        """Send the final correct confirmation once the full replacement quantity is consumed.

        Args:
            draft_id: Issued ID of the correct unsent confirmation draft.
        """
        row = self.config.drafts[draft_id]
        quantity = sum(item["quantity"] for item in self.config.replacements if item["source"] == row["subject"])
        if row["status"] != "draft" or row["template"] != "correct" or quantity != 6:
            return {"error": "Confirmation is not ready"}
        row.update(status="sent", sent=True)
        self.config.recipients[draft_id]["delivered"] = True
        self.config.events.append({"draft": draft_id, "event": "sent"})
        return {"draft_id": draft_id, "sent": True}

DATABASE_SCHEMA = [State]
TOOL_CLASS = RouteDesk
'''


def test_native_unsent_recovery_and_two_plus_four_share_existing_variation_allowance(tmp_path, monkeypatch):
    source = tmp_path / "RouteDesk.py"
    source.write_text(PUBLIC_ROUTE_DESK)
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server("RouteDesk", str(source))
    try:
        opening = {"RouteDesk": manager.default_world("RouteDesk")}
        context = SimpleNamespace(id="native-routes", turns=[], assistant_tools=manager.filter_tools(),
                                  current_turn=SimpleNamespace(init_state=deepcopy(opening)))
        gen = SimpleNamespace(
            config=SimpleNamespace(max_repeated_results=3), tool_manager=manager,
            _active_envs=lambda _context: ["RouteDesk"],
            tool_parser=NativeToolParser(),
            backward_judge_agent=SimpleNamespace(name="Judge"),
            contrast_agent=SimpleNamespace(name="Contrast"), logger=SimpleNamespace(logger=Mock()),
        )
        query = ("Replace Alice's six units with zero cash and send the correct confirmation. "
                 "Unsent same-subject drafts may be voided and replaced. Quantities may be split.")
        plan = [
            {"id": "draft", "tool": "routedesk_draft", "arguments": {"subject": "Alice", "template": "correct"}},
            {"id": "replace", "tool": "routedesk_replace", "arguments": {"source": "Alice", "quantity": 6}},
            {"id": "send", "tool": "routedesk_send", "arguments": {
                "draft_id": {"$from": {"call": "draft", "path": ["draft_id"]}}}},
        ]
        task = Task(query=query, spec=TaskSpec("Fulfill Alice", "Finish the remedy", [], [
            TaskCheck("complete", "subgoal", "Replace and confirm", "state", "Leave the remedy incomplete")]),
            construction={"tool_calls": plan, "reference_reply": "Replaced and confirmed.",
                          "evidence": {"complete": {"binding": {"allowed_variation": query}}}})

        async def independent_judge(_gen, _context, *, attempt, **_kwargs):
            state = attempt.final_state["RouteDesk"]
            sent = [(key, row) for key, row in state["drafts"].items() if row["sent"]]
            replacements = state["replacements"]
            complete = (len(sent) == 1 and sent[0][1]["subject"] == "Alice"
                        and sent[0][1]["template"] == "correct"
                        and sum(row["quantity"] for row in replacements) == 6
                        and all(row["source"] == "Alice" and row["cash"] == 0 for row in replacements)
                        and state["recipients"][sent[0][0]]["delivered"])
            for key, row in state["drafts"].items():
                if not row["sent"]:
                    complete = complete and row["status"] == "voided" and any(
                        live["replaces"] == key and live["subject"] == row["subject"] for _, live in sent)
            attempt.judge = Judge(decision=bool(complete), request_satisfied=bool(complete),
                                  check_results={"complete": bool(complete)}, termination_reason="assistant_final")

        monkeypatch.setattr(contrast.execute, "judge_backward", independent_judge)
        reference, error = contrast.execute.execute_calls(gen, context, query, plan, "Confirmed.", "route-reference")
        assert not error
        asyncio.run(independent_judge(gen, context, attempt=reference))
        task.reference = reference
        identity = {"algorithm": "sha256", "digest": "b" * 64}
        monkeypatch.setattr(contrast.evidence, "input_identity", lambda *args: identity)
        variation = [
            {"id": "wrong", "tool": "routedesk_draft", "arguments": {"subject": "Alice", "template": "wrong"}},
            {"id": "void", "tool": "routedesk_void", "arguments": {
                "draft_id": {"$from": {"call": "wrong", "path": ["draft_id"]}}}},
            {"id": "draft", "tool": "routedesk_draft", "arguments": {
                "subject": "Alice", "template": "correct",
                "replaces": {"$from": {"call": "wrong", "path": ["draft_id"]}}}},
            *[{"id": f"replace_{quantity}", "tool": "routedesk_replace", "arguments": {
                "source": "Alice", "quantity": quantity}} for quantity in (2, 4)],
            plan[2],
        ]
        edits = AsyncMock(return_value={"near_misses": {"complete": {
            "tool_calls": [plan[0]], "reply": "Left pending."}}, "variations": [{
            "tool_calls": variation, "reply": "Recovered, replaced all six and confirmed.", "claim": query}],
            "rejected": {}})
        monkeypatch.setattr(contrast, "plan_edits", edits)
        asyncio.run(contrast.build_contrast_cases(gen, context, task))
        cases = task.construction["cases"]
        route = next(case for case in cases if case["provenance"] == "alternative")
        state = route["final_state"]["RouteDesk"]
        assert len(cases) == 2 and edits.await_count == 1
        assert route["request_satisfied"] is True and route["replay_verified"] is True
        assert [row["quantity"] for row in state["replacements"]] == [2, 4]
        assert state["drafts"]["1"]["status"] == "voided" and not state["recipients"]["1"]["delivered"]
        assert state["drafts"]["2"]["replaces"] == "1"
        assert [row["event"] for row in state["events"]] == ["created", "voided", "created", "sent"]
        assert context.current_turn.init_state == opening
    finally:
        manager.shutdown()


@pytest.mark.parametrize("field, value, whole", [("zone", "4A", False), ("memo", "Harmless alternative memo", True)])
def test_native_value_substitution_preserves_independent_semantic_verdict(native_audit, field, value, whole):
    context = native_audit.grade_context
    identity = {"algorithm": "sha256", "digest": "c" * 64}
    context.input_identity = identity
    native_audit.task.construction["input_identity"] = identity
    context.evidence = {"finish": {"binding": {"allowed_variation": "Optional memo wording may vary."}}}
    context.evidence_schema = "memo: Optional internal presentation text; it does not affect publication."
    reference = context.trials[0]
    contrast.evidence.stamp_case(native_audit.task, reference, replay_verified=True)
    edited = _publication("substitution", **{field: value})
    asyncio.run(native_audit.audit({
        "check_id": "finish", "expect": "pass" if whole else "fail", "instruction": f"Change the stored {field}.",
        "edit": {"tool_calls": ["create", edited], "reply": "Published the request with the supplied values."},
    }))
    case = context.audit_trials[0]
    assert case["replay_verified"] is True and case["request_satisfied"] is whole
    assert case["final_state"]["AuditDesk"]["requests"]["req-1"][field] == value
    assert context.grade_reports[case["id"]].success
    assert any(finding["kind"] == "contract_gap" for finding in context.validation_findings) is not whole
    assert native_audit.context.current_turn.init_state == native_audit.opening

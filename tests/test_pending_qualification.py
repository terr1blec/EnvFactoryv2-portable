"""Exercise the production checkpoint, GradeGen loop and folder resume without a provider."""
import asyncio
from copy import deepcopy
from dataclasses import asdict
import json
from unittest.mock import AsyncMock

import pytest

from src.gen.grade_gen import contrast, evidence
from src.gen.query_gen.query import Attempt, Judge, Task
from src.tools.tool_schema import SCHEMA_EXPORTER_VERSION
from src.utils.hashing import sha256_json
from src.utils.query_sample import load_query_sample
from test_pr6_timeout_and_contrastive_family import query, seed_context
from test_query_gen_construction import _audit_test_context, _test_grade_gen, _test_grader


@pytest.fixture
def contract(query, tmp_path, monkeypatch):
    fixture = _audit_test_context()
    ctx = seed_context(query.config)
    ctx.envs = ctx.phases[0].envs = ["Env"]
    scenario = ctx.current_scenario
    scenario.state = deepcopy(fixture.initial_state)
    scenario.seed_receipt.update(envs=ctx.envs, state_sha256=sha256_json(scenario.state))
    query.use_task_folder(ctx.id, tmp_path)
    manager = query.tool_manager
    manager._servers["Env"] = manager._servers["HR"]
    manager.filter_tools = lambda *_, **kw: []
    manager.get_config_schema = lambda *_: ""
    monkeypatch.setattr(query, "_checkpoint_manager", lambda *_: None)
    monkeypatch.setattr(query, "_prepare_context", lambda *_: None)
    grader = query.grade_gen = _test_grade_gen(fixture)
    grader.dump_log = AsyncMock()
    grader._implement_grade = AsyncMock(return_value=_test_grader(
        fixture, 'final_state["Env"]["done"] and final_state["Env"]["version"] == initial_state["Env"]["version"]',
    ))
    query.construct = AsyncMock(side_effect=AssertionError("unexpected new candidate"))
    ref = fixture.trials[0]
    task = Task(query=fixture.query, spec=fixture.spec, covered=["opening"], validity_status="valid",
                reference=Attempt(trajectory=ref["trajectory"], final_state=ref["final_state"],
                                  termination_reason="assistant_final",
                                  judge=Judge(decision=True, check_results={"finish": True}, request_satisfied=True)),
                construction={"schema_exporter_version": SCHEMA_EXPORTER_VERSION,
                              "evidence": fixture.evidence, "tool_calls": [],
                              "judges": {"review": {"accepted": True}, "forward": {"decision": True},
                                         "backward": {"decision": True}},
                              "noop_check_results": fixture.noop_check_results})
    turn = ctx.start_turn()
    turn.tasks.append(task)
    turn.best_task = task
    return ctx, task, fixture


@pytest.mark.parametrize("interrupt,expected", [
    ("contrast", "contract_accepted"), ("implement", "contrast_ready"), ("audit", "grade_ready"),
])
async def test_resume_only_unfinished_gates(contract, query, tmp_path, monkeypatch, interrupt, expected):
    ctx, task, fixture = contract
    grader = query.grade_gen
    query.config.blind_collision_samples = 1
    witnesses, negatives = [{"claim": "equivalent route"}], [{"claim": "wrong item"}]
    task.construction.update(blind_collision={"num_samples": 1, "observability_warning": False, "ambiguities": []},
                             _blind_external_witnesses=witnesses, _blind_external_negatives=negatives)

    async def build(g, c, t, **kwargs):
        assert kwargs == {"external_witnesses": witnesses, "external_negatives": negatives}
        t.construction["input_identity"] = evidence.input_identity(g, c, t)
        t.construction["cases"] = deepcopy(fixture.trials[1:])

    build_cases = AsyncMock(side_effect=asyncio.CancelledError if interrupt == "contrast" else build)
    monkeypatch.setattr(contrast, "build_contrast_cases", build_cases)
    if interrupt == "implement":
        grader._implement_grade.side_effect = asyncio.CancelledError
    grader._run_stage.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await query._grade_for_commit(ctx, task)

    # The normal cancellation finalizer also saves; it must not replace the
    # frozen turn with the partial output copied back by GradeGen's finally.
    await query.terminate(ctx, error="cancelled")
    sample = load_query_sample(tmp_path)
    assert sample["qualification_checkpoint"]["metadata"]["stage"] == expected
    assert not sample["current_turn"]["best_task"]["grade_trustworthy"]
    assert not sample["scenarios"][0]["turns"]

    grader._run_stage.reset_mock(side_effect=True)
    grader._run_stage.return_value = {"audit": {"challenges": [
        {"check_id": "finish", "expect": "fail", "instruction": "Publish another wrong version."},
    ]}}
    grader._implement_grade.reset_mock(side_effect=True)
    build_cases.reset_mock()
    build_cases.side_effect = build
    monkeypatch.setattr(evidence, "run_audit_case", AsyncMock(return_value=fixture.audit_case_runner.return_value))
    monkeypatch.setattr("src.gen.query_gen.run.past_soft_deadline", lambda: True)
    restored = await query.gen(ckpt_path=tmp_path)
    assert not restored.error, restored.error
    query.construct.assert_not_awaited()
    assert build_cases.await_count == int(interrupt == "contrast")
    assert grader._implement_grade.await_count == int(interrupt != "audit")
    assert grader._run_stage.await_args.args[0].name == "AuditAgent"
    selected = restored.turns[0].best_task
    assert selected.grade_trustworthy is True, selected.grade_error
    assert selected.construction["audit_cases"] and evidence.qualification_problem(asdict(selected)) is None
    assert selected.construction["qualification"]["final_audit_polarity"] == {"pass": 0, "fail": 1}
    assert "distinct_positive_cases" in selected.construction["qualification"]
    assert "qualification_checkpoint" not in load_query_sample(tmp_path)


@pytest.mark.parametrize("field", ["world", "query", "evidence", "schema_exporter_version",
                                    "tool_calls_sha256", "input_identity", "missing_stage", "cases", "source"])
async def test_stale_checkpoint_restarts_construction(contract, query, tmp_path, field, caplog):
    ctx, task, fixture = contract
    if field in {"cases", "source"}:
        task.construction.update(input_identity=evidence.input_identity(query, ctx, task), cases=fixture.trials[1:])
        draft = dict(source="original", repairs=0, audit_budget=3, trials=fixture.trials, audit_trials=[],
                     audit_rejections=[], adjudicated=[], confirmed=[])
        query._save_qualification(ctx, task, "grade_ready", draft)
    else:
        query._save_qualification(ctx, task, "contract_accepted")
    path = tmp_path / "lifecycle.json"
    header = json.loads(path.read_text())
    receipt = header["qualification_checkpoint"]
    if field == "world":
        scenario = header["scenarios"][0]
        scenario["state"]["Env"]["done"] = True
        scenario["seed_receipt"]["state_sha256"] = sha256_json(scenario["state"])
    elif field in {"query", "evidence", "cases"}:
        for entry in [header["current_turn"]["best_task"], *header["current_turn"]["tasks"]]:
            if field == "query":
                entry["query"] += " Changed"
            else:
                entry["construction"][field].clear()
        receipt["metadata"]["turn_sha256"] = sha256_json(header["current_turn"])
    elif field == "missing_stage":
        del receipt["metadata"]["stage"]
    elif field == "source":
        receipt["metadata"]["draft"]["source"] = "changed"
    else:
        receipt["metadata"][field] = "stale"
    receipt["sha256"] = sha256_json(receipt["metadata"])
    path.write_text(json.dumps(header))

    async def fresh(context):
        assert context.current_turn is None and context.qualification_checkpoint is None
        context.current_scenario.block_pending("fresh candidate rejected")

    query.construct.side_effect = fresh
    restored = await query.gen(ckpt_path=tmp_path)
    assert not restored.error and not restored.turns
    query.construct.assert_awaited_once()
    assert "Ignoring stale qualification checkpoint" in caplog.text


async def test_resume_repaired_source_keeps_audit_regressions(contract, query, tmp_path, monkeypatch):
    ctx, task, fixture = contract
    grade = query.grade_gen
    grade._implement_grade.side_effect = [
        _test_grader(fixture, 'final_state["Env"]["done"]'), grade._implement_grade.return_value,
    ]
    packet = {"audit": {"challenges": [
        {"check_id": "finish", "expect": "fail", "instruction": "Publish a wrong version."},
    ]}}
    grade._run_stage.side_effect = [packet, asyncio.CancelledError, packet]
    first = fixture.audit_case_runner.return_value
    second = deepcopy(first)
    second["final_state"]["Env"]["version"] = "1.0"
    monkeypatch.setattr(evidence, "run_audit_case", AsyncMock(side_effect=[first, second]))

    async def build(g, c, t):
        t.construction.update(input_identity=evidence.input_identity(g, c, t), cases=fixture.trials[1:])

    monkeypatch.setattr(contrast, "build_contrast_cases", build)
    with pytest.raises(asyncio.CancelledError):
        await query._grade_for_commit(ctx, task)
    assert grade._implement_grade.await_count == 2
    frozen = load_query_sample(tmp_path)["qualification_checkpoint"]["metadata"]["draft"]
    assert frozen["repairs"] == 1 and len(frozen["audit_trials"]) == 1
    restored = await query.gen(ckpt_path=tmp_path)
    selected = restored.turns[0].best_task
    assert selected.grade_trustworthy, selected.grade_error
    assert grade._implement_grade.await_count == 2 and grade._run_stage.await_count == 3
    assert len(selected.construction["audit_cases"]) == 2 and evidence.qualification_problem(asdict(selected)) is None


@pytest.mark.parametrize("failed_gate", ["audit", "receipt"])
async def test_trust_flag_alone_never_qualifies(contract, query, monkeypatch, failed_gate):
    ctx, task, fixture = contract
    from src.utils.hashing import sha256_text

    async def build(g, c, t):
        t.construction.update(input_identity=evidence.input_identity(g, c, t), cases=fixture.trials[1:])

    async def untrusted_output(g, c, t, *args):
        t.grade_trustworthy = True
        t.grade_fcn = "candidate grader"
        if failed_gate == "receipt":
            # Even a source-matching audit cannot admit a missing GradeSpec.
            t.construction["audit_cases"] = [{"audit_grade_fcn_sha256": sha256_text(t.grade_fcn)}]

    monkeypatch.setattr(contrast, "build_contrast_cases", build)
    monkeypatch.setattr("src.gen.query_gen.evidence.generate_grader", untrusted_output)
    await query._grade_for_commit(ctx, task)
    assert task.grade_trustworthy is False and task.construction["qualification"]["status"] == "failed"
    assert ("No admitted independent Audit" if failed_gate == "audit" else "missing_grade_spec") in task.grade_error


@pytest.mark.asyncio
async def test_pending_grade_resume_preserves_min_final_audit_cases_budget(contract, query, monkeypatch):
    from types import SimpleNamespace
    from src.gen.query_gen import evidence as pending

    ctx, task, fixture = contract
    query.grade_gen.config.min_final_audit_cases = 2
    seen_budgets = []

    async def fake_generate_grader(scoped, _ctx, _task):
        grade_ctx = SimpleNamespace(
            grade_spec=None,
            grade_fcn="def evaluate(t, i, f): return verdict({})",
            trials=[{"id": "reference"}],
            audit_trials=[{"id": "audit_1", "audit_grade_fcn_sha256": "old"}],
            audit_rejections=[{"trial_id": "audit_2"}],
            audit_budget=3,
            adjudicated_trial_ids=set(),
            confirmed_label_disputes=set(),
        )
        draft_budget_before = grade_ctx.audit_budget
        await scoped.grade_gen._implement_grade(grade_ctx)
        seen_budgets.append((draft_budget_before, grade_ctx.audit_budget))

    monkeypatch.setattr(evidence, "generate_grader", fake_generate_grader)
    monkeypatch.setattr("src.gen.query_gen.evidence.compile_grade_fcn", lambda *_a, **_kw: None)
    monkeypatch.setattr("src.gen.query_gen.evidence.validate_grade_implementation", lambda *_a, **_kw: None)

    draft = {
        "source": "def evaluate(t, i, f): return verdict({})",
        "repairs": 0,
        "audit_budget": 3,
        "trials": [{"id": "reference"}],
        "audit_trials": [{"id": "audit_1", "audit_grade_fcn_sha256": "old"}],
        "audit_rejections": [{"trial_id": "audit_2"}],
        "adjudicated": [],
        "confirmed": [],
    }
    await pending.generate_grader(query, ctx, task, draft, lambda _d: None)
    # 2 prior audit slots used + min_final_audit_cases=2 => budget must be >= 4, not 3!
    assert seen_budgets == [(3, 4)]

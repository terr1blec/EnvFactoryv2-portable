"""Private generation targets are not solver-calibrated difficulty labels."""
from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace

import pytest

from src.gen.query_gen.difficulty import build_difficulty_profile, public_witness_summary, quality_acceptance, record_difficulty_profile
from src.gen.query_gen.query import Attempt, Event, Phase, Scenario, Task, Turn
from src.gen.query_gen.run import QueryGenConfig, QueryGenContext
from src.gen.query_gen import design
from src.gen.task_contract import TaskCheck, TaskSpec
from src.utils.hashing import sha256_json


def _task():
    return Task(
        query="Allocate the available resource under the published capacity limit.",
        spec=TaskSpec("Allocate resources", "One coherent business goal", [], [
            TaskCheck("allocation", "subgoal", "Jointly feasible allocation", "state", "Exceed capacity")]),
        reference=Attempt(trajectory=[{"role": "assistant", "tools": [
            {"name": "Desk_allocate", "arguments": {"allocation": "feasible"}, "state_changed": True}]}]),
        construction={"judges": {"review": {"items": {
            "checks": [{"check_id": "allocation", "verdict": "ok", "problem": ""}],
            "levers": [{"lever": "derivation", "choice_id": "choice1", "leak": ""}],
            "quality": {"family": "planning_allocation", "choices": [
                {"id": "choice1", "kind": "consumer_selected", "decision": "Choose a feasible joint assignment",
                 "evidence": "The public availability and capacity facts constrain the submitted assignment."}],
                "check_semantics": [{"check_id": "allocation", "dimensions": ["joint_feasibility"],
                                     "evidence": "The owning outcome constrains the whole allocation."}]},
        }}}},
    )


def test_three_fact_domains_do_not_turn_target_or_workload_into_hardness():
    task = _task()
    original = deepcopy(asdict(task))
    profile = build_difficulty_profile(task, opening_state={"Desk": {"capacity": 1}}, target_pool="hard_teacher")
    assert profile["target_pool"] == "hard_teacher" and profile["measured_pool"] is None
    assert profile["structural"]["reference_calls"] == 1
    assert profile["structural"]["observed_writes"] == 1
    assert profile["decision"]["consumer_choices_reported"] == 1
    assert profile["decision"]["verified_consumer_choices"] is None
    assert profile["decision"]["verified_coupling_edges"] is None
    assert profile["decision"]["attribution_status"] == "review_reported"
    assert profile["decision"]["review"]["check_dimensions"] == ["joint_feasibility"]
    assert profile["empirical"] == {"status": "unmeasured", "calibration_id": None, "solver_results": None}
    assert profile["budgets"]["solver"] is None
    assert profile["profile_sha256"] == sha256_json({k: v for k, v in profile.items() if k != "profile_sha256"})
    assert asdict(task) == original


def test_missing_choices_are_not_an_observed_zero_or_easy_task():
    profile = build_difficulty_profile(Task())
    assert profile["decision"]["consumer_choices_reported"] is None
    assert profile["decision"]["review"]["realized_levers"] is None
    assert profile["structural"]["reference_calls"] is None
    assert profile["structural"]["opening_state_bytes"] is None
    assert profile["structural"]["workload_level"] == "unassessed"
    assert profile["identity"]["opening_sha256"] is None
    assert profile["identity"]["grader_sha256"] is None


def test_known_routine_and_unknown_tool_effects_stay_separate():
    task = _task()
    task.construction["judges"]["review"]["items"]["quality"]["choices"] = []
    task.construction["judges"]["review"]["items"]["levers"] = []
    del task.reference.trajectory[0]["tools"][0]["state_changed"]
    profile = build_difficulty_profile(task)
    assert profile["decision"]["consumer_choices_reported"] == 0
    assert profile["structural"]["unknown_effects"] == 1
    assert profile["structural"]["workload_level"] == "unassessed"
    assert profile["empirical"]["status"] == "unmeasured"


def test_current_artifact_identity_changes_on_contract_binding_or_grader_repair():
    task = _task()
    before = build_difficulty_profile(task)
    task.construction["evidence"] = {"allocation": {"binding": "repaired"}}
    task.grade_fcn = "def grade(): return True"
    after = build_difficulty_profile(task)
    assert before["profile_sha256"] != after["profile_sha256"]
    assert before["identity"]["evidence_sha256"] is None
    assert after["identity"]["evidence_sha256"] == sha256_json(task.construction["evidence"])
    assert before["empirical"] == after["empirical"]


def test_recording_can_be_disabled_and_target_never_modifies_query():
    task = _task()
    config = SimpleNamespace(target_pool="hard_teacher", record_difficulty_profile=False, max_plan_calls=28)
    context = SimpleNamespace(plan={}, turns=[], current_turn=Turn(init_state={"Desk": {}}))
    gen = SimpleNamespace(config=config)
    record_difficulty_profile(gen, context, task)
    assert "difficulty_profile" not in task.construction
    config.record_difficulty_profile = True
    query = task.query
    record_difficulty_profile(gen, context, task)
    profile = task.construction["difficulty_profile"]
    assert profile["target_pool"] == "hard_teacher"
    assert profile["budgets"] == {"generation": {"max_plan_calls": 28}, "solver": None}
    assert task.query == query


@pytest.mark.parametrize("pool", [None, "hard", "", True, 3, [], {}])
def test_target_pool_rejects_unsupported_values(tmp_path, pool):
    with pytest.raises(ValueError, match="target_pool"):
        QueryGenConfig(target_pool=pool, save_folder=str(tmp_path))


def test_pool_does_not_implicitly_expand_generation_or_evolve_budgets(tmp_path):
    standard = QueryGenConfig(save_folder=str(tmp_path / "standard"))
    hard = QueryGenConfig(target_pool="hard_teacher", save_folder=str(tmp_path / "hard"))
    assert standard.target_pool == "standard_rl"
    for key in ("max_plan_calls", "max_propose_steps", "max_interaction_steps", "max_designs", "max_task_evolve"):
        assert getattr(standard, key) == getattr(hard, key)
    with pytest.raises(ValueError, match="record_difficulty_profile"):
        QueryGenConfig(record_difficulty_profile="false", save_folder=str(tmp_path))


def test_acceptance_records_waiver_without_erasing_feedback():
    result = {"accepted": True, "quality_only": True, "feedback": [
        {"reason": "naturalness", "problem": "Unnecessary procedure"}]}
    original = deepcopy(result)
    assert quality_acceptance(result, 1) == {
        "status": "waived", "source": "review", "reasons": ["naturalness"], "repair_count": 1}
    assert result == original
    assert quality_acceptance({"accepted": True}, 0)["status"] == "passed"


def test_witness_summary_never_exposes_private_record_keys_or_values():
    receipt = {"problem_witness": {
        "status": "host_verified", "claims": [{"private_key": "SECRET-KEY", "answer": 42}],
        "summary": {"status": "host_verified", "claims": 1, "facts_checked": 1,
                    "facts_publicly_verified": 1, "private_key": "SECRET-KEY", "reason_codes": ["SECRET-KEY"]}}}
    summary = public_witness_summary(receipt)
    assert summary["status"] == "host_verified"
    assert summary["semantic_topology_verified"] is False
    assert "SECRET-KEY" not in str(summary) and "42" not in str(summary)
    task = _task()
    gen = SimpleNamespace(config=SimpleNamespace(target_pool="hard_teacher", record_difficulty_profile=True))
    context = SimpleNamespace(plan={}, turns=[Turn()], current_turn=Turn(init_state={}),
                              current_scenario=SimpleNamespace(seed_receipt=receipt))
    record_difficulty_profile(gen, context, task)
    assert task.construction["difficulty_profile"]["decision"]["opening_witness"]["status"] == "unknown"


@pytest.mark.parametrize("status", ["failed", "unresolved", "host_verified"])
def test_new_environment_witness_is_consumed_before_boundary_merge(monkeypatch, status):
    import asyncio
    from unittest.mock import AsyncMock
    from src.gen import WorldBlocked
    from src.gen.query_gen.run import QueryGen
    import src.gen.lifecycle.runtime as runtime

    state = {"Old": {"records": {"kept": "existing commitment"}}}
    before = deepcopy(state)
    witness = {"status": status, "validation_scope": "cited_values_and_public_readback_only",
               "claims": [{"private_key": "NEW-1"}]}
    context = SimpleNamespace(current_turn=Turn(best_task=Task(query="Completed old work")))
    seed = AsyncMock(return_value=({"Desk": {"records": {"NEW-1": "pending"}}}, {"problem_witness": witness}))
    gen = SimpleNamespace(seed_environments=seed, tool_manager=SimpleNamespace(),
        lifecycle_runtime=SimpleNamespace(effective_time=lambda when, world: when,
                                          advance_clocks=lambda world, when: deepcopy(world)))
    phase = Phase(id="p1", envs=["Old", "Desk"], event=Event(
        scheduled_at="2026-12-06T10:00:00Z", description="New case", public_input="A new incoming request."))
    monkeypatch.setattr(runtime, "replay_author_calls", lambda manager, world, calls, **kwargs: deepcopy(world))
    if status == "failed":
        with pytest.raises(WorldBlocked, match="problem witness failed"):
            asyncio.run(QueryGen._advance_after(gen, context, phase, state, turn_idx=1))
    else:
        opening, advance = asyncio.run(QueryGen._advance_after(gen, context, phase, state, turn_idx=1))
        assert "Desk" in opening and advance.calls == []
    assert state == before and seed.await_count == 1
    audit = context.current_turn.best_task.construction["boundary_quality"]["p1"]
    assert audit["seed_problem_witness"] == witness
    assert audit["validation_stage"] == "before_existing_environment_advance"


def test_failed_later_witness_preserves_parent_without_boundary_retry(monkeypatch):
    import asyncio
    from types import MethodType
    from unittest.mock import AsyncMock
    from src.gen.query_gen.run import QueryGen

    state = {"Old": {"kept": "commitment"}}
    context = QueryGenContext(config=None, id="boundary-quality", scenarios=[Scenario(
        start_time="2026-12-05T10:00:00Z", state=deepcopy(state), phases=[
            Phase(id="p0", envs=["Old"], event=Event(description="Opening")),
            Phase(id="p1", envs=["Old", "Desk"], event=Event(scheduled_at="2026-12-06T10:00:00Z",
                  description="New case", public_input="A new incoming request.")),
        ])])
    context.start_turn()
    parent = Task(query="Finish old work", covered=["p0"], validity_status="valid",
                  reference=Attempt(final_state=deepcopy(state)))
    context.current_turn.best_task = parent
    persisted = {}
    seed = AsyncMock(return_value=({"Desk": {}}, {"problem_witness": {"status": "failed"}}))
    gen = SimpleNamespace(config=SimpleNamespace(max_evidence_item_chars=2048), seed_environments=seed,
        tool_manager=SimpleNamespace(), read_reference_state=lambda context, final: deepcopy(final),
        _grade_for_commit=AsyncMock(return_value=parent),
        _persist_selected_turn=lambda context, **kwargs: persisted.update(kwargs),
        lifecycle_runtime=SimpleNamespace(effective_time=lambda when, world: when,
                                          advance_clocks=lambda world, when: deepcopy(world)),
        logger=SimpleNamespace(logger=SimpleNamespace(warning=lambda *args: None)))
    gen._advance_after = MethodType(QueryGen._advance_after, gen)
    asyncio.run(QueryGen._commit_turn(gen, context, turn_idx=0))
    assert seed.await_count == 1
    assert persisted["final_state"] == persisted["next_state"] == state
    assert persisted["advance"] is None and "advance_blocked" in persisted["block_reason"]
    assert context.current_turn.best_task is parent and parent.validity_status == "valid"
    assert parent.construction["boundary_quality"]["p1"]["seed_problem_witness"]["status"] == "failed"


def test_first_followup_uses_followup_target_not_opening_target():
    context = QueryGenContext(config=None, id="phase-target", plan={"quality_target": {
        "family": "adjudication", "presentation": "brief", "followup_presentation": "follow_up",
        "target_pool": "hard_teacher"}}, scenarios=[Scenario(
            phases=[Phase(id="p0", status="done", event=Event(description="Opening")),
                    Phase(id="p1", event=Event(description="New evidence"))],
            turns=[Turn(best_task=Task(query="Old task", reference=Attempt()), final_state={"Desk": {}})],
        )])
    context.start_turn()
    gen = SimpleNamespace(config=SimpleNamespace(max_plan_calls=28, target_pool="standard_rl"),
                          _active_envs=lambda ctx: ["Desk"])
    fields = design._context_fields(gen, context, "No private answers")
    assert '"presentation": "follow_up"' in fields["quality_target"]
    from src.gen.query_gen.propose import render_context
    assert '"presentation": "follow_up"' in render_context(gen, context)
    assert "competing feasible assignments" in fields["manifest"]
    assert context.plan["quality_target"]["presentation"] == "brief"

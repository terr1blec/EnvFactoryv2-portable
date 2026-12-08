
import hashlib
from pathlib import Path
from src.tools.tool_manager import ToolManager
from src.utils.hashing import sha256_json
from src.utils.query_sample import load_query_sample
import json
import logging
from copy import deepcopy
from dataclasses import asdict
from types import MethodType, SimpleNamespace

import pytest

from src.gen import GenContextManager
from src.gen.query_gen import QueryGen, QueryGenConfig, QueryGenContext
from src.gen.query_gen.query import (
    Attempt,
    Event,
    Phase,
    Scenario,
    Task,
    Turn,
    load_scenario,
    load_turn,
    validate_scenario_progress,
)
from src.gen.scen_gen import ScenGen, ScenGenConfig, ScenGenContext


class FakeToolManager:
    servers = ["EnvA", "EnvB", "EnvC"]
    builtin_servers = []
    _servers = {env: {"path": f"{env}.py", "source_code": f"class {env}: ...\n".encode()} for env in servers}

    @staticmethod
    def default_world(env):
        return {}

    @staticmethod
    def authoring_policy(env):
        return {"seed": [], "advance": ["/events"]}

    @staticmethod
    def filter_tools(envs):
        return [{"name": f"{env}_tool"} for env in envs]

    @staticmethod
    def get_config_schema(envs):
        return "\n".join(f"## {env}\nclass {env}Row: ..." for env in envs)


def _phase(id_, envs=None, status="pending", scheduled_at="2026-08-30T09:00:00"):
    return Phase(
        id=id_,
        event=Event(
            description=f"The world is ready for {id_}.",
            scheduled_at=scheduled_at,
        ),
        envs=envs or [],
        status=status,
    )


def _ladder(statuses=("pending", "pending", "pending", "pending")):
    ids = ["research", "order", "receive", "review"]
    event_times = [
        "2026-08-30T09:00:00",
        "2026-08-31T09:00:00",
        "2026-09-01T09:00:00",
        "2026-09-02T09:00:00",
    ]
    phases = [
        _phase(ids[0], ["EnvA"], statuses[0], event_times[0]),
        _phase(ids[1], ["EnvA"], statuses[1], event_times[1]),
        _phase(ids[2], ["EnvA", "EnvB"], statuses[2], event_times[2]),
        _phase(ids[3], ["EnvA", "EnvB", "EnvC"], statuses[3], event_times[3]),
    ]
    return Scenario(
        narrative="The opening moment.",
        start_time="2026-08-30T09:00:00",
        phases=phases,
        state={"EnvA": {}},
    )


def _scen_gen(tmp_path, **config):
    generator = object.__new__(ScenGen)
    generator.config = ScenGenConfig(log_folder=tmp_path / "scenario", **config)
    generator.batch_folder = tmp_path
    generator.tool_manager = FakeToolManager()
    generator._target_env = None
    generator.logger = SimpleNamespace(logger=logging.getLogger("test_lifecycle"), logs={})
    return generator


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

def test_scenario_round_trips_phase_events():
    scenario = _ladder()
    loaded = load_scenario(asdict(scenario))

    assert [phase.event.scheduled_at for phase in loaded.phases] == [
        "2026-08-30T09:00:00",
        "2026-08-31T09:00:00",
        "2026-09-01T09:00:00",
        "2026-09-02T09:00:00",
    ]




# ---------------------------------------------------------------------------
# ScenGen admission gate
# ---------------------------------------------------------------------------

def test_ladder_validation_accepts_a_single_phase(tmp_path):
    scenario = _ladder()
    scenario.phases = scenario.phases[:1]

    _scen_gen(tmp_path, max_phases=1)._validate_ladder(
        scenario.phases,
        start_time=scenario.start_time,
    )
    validate_scenario_progress(scenario)


@pytest.mark.parametrize("max_phases", [0, 5])
def test_max_phases_remains_bounded(tmp_path, max_phases):
    with pytest.raises(ValueError, match="1 <= max_phases <= 4"):
        ScenGenConfig(
            log_folder=tmp_path / "scenario",
            max_phases=max_phases,
        )


def test_ladder_validation_rejects_bad_ladders(tmp_path):
    with pytest.raises(AssertionError, match="1-4 phases"):
        _scen_gen(tmp_path)._validate_ladder([])


def test_ladder_validation_rejects_missing_event_description(tmp_path):
    scenario = _ladder()
    scenario.phases[1].event.description = ""
    with pytest.raises(AssertionError, match="Event description"):
        _scen_gen(tmp_path)._validate_ladder(
            scenario.phases,
            start_time=scenario.start_time,
        )


def test_ladder_validation_orders_event_time_by_phase(tmp_path):
    scenario = _ladder()
    scenario.phases[1].event.scheduled_at = "2026-09-02T09:00:00"
    scenario.phases[2].event.scheduled_at = "2026-09-01T09:00:00"

    with pytest.raises(AssertionError, match="later than"):
        _scen_gen(tmp_path)._validate_ladder(
            scenario.phases,
            start_time=scenario.start_time,
        )
    with pytest.raises(ValueError, match="later than"):
        load_scenario(asdict(scenario))


def test_ladder_validation_enforces_env_union_cap(tmp_path):
    generator = _scen_gen(tmp_path, max_lifecycle_envs=2)
    with pytest.raises(AssertionError, match="distinct environments"):
        generator._validate_ladder(_ladder().phases)


@pytest.mark.asyncio
async def test_plan_sets_cumulative_boundary_events(tmp_path, monkeypatch):
    generator = _scen_gen(
        tmp_path,
        environment_config_path=tmp_path / "envs.json",
        sketch_folder=tmp_path,
    )
    generator.context_manager = GenContextManager()
    generator.plan_agent = SimpleNamespace(name="PlanAgent")
    generator.tool_manager = FakeToolManager()
    generator.tool_manager.servers = ["EnvA", "EnvB", "EnvC"]
    generator.query_gen = SimpleNamespace(task_folder=lambda chain: tmp_path)

    async def fake_run_agent(self, agent, *, input, session, **kwargs):
        return object()

    async def fake_log(self, **kwargs):
        return {
            "plan": {
                "persona": "An operator ordering a sample.",
                "scenario": "The opening moment.",
                "phases": [
                    {
                        "at": "2026-08-30T09:00:00",
                        "envs": ["EnvA", "EnvB"],
                        "event": "Research can begin.",
                        "situation": "Nothing is processed yet.",
                    },
                    {
                        "at": "2026-08-31T09:00:00",
                        "envs": ["EnvA", "EnvB"],
                        "event": "The shortlist is ready.",
                        "situation": "Nothing is processed yet.",
                    },
                    {
                        "at": "2026-09-01T09:00:00",
                        "envs": ["EnvA", "EnvB", "EnvC"],
                        "event": "The ordered sample arrives.",
                        "situation": "Nothing is processed yet.",
                    },
                    {
                        "at": "2026-09-02T09:00:00",
                        "envs": ["EnvA", "EnvB", "EnvC"],
                        "event": "The received sample is ready for review.",
                        "situation": "Nothing is processed yet.",
                    },
                ],
            },
        }

    generator._run_agent = MethodType(fake_run_agent, generator)
    generator.log = MethodType(fake_log, generator)
    monkeypatch.setattr(
        "src.gen.scen_gen.load_sketches_from_config",
        lambda *_args, **_kwargs: "EnvA, EnvB, EnvC",
    )

    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"),
        id="chain",
        persona="A careful operator.",
        planning_envs=["EnvA", "EnvB", "EnvC"],
    )
    await generator._plan_scenario(chain, context=ScenGenContext(config=generator.config, id="batch"))

    scenario = chain.current_scenario
    assert scenario.phases[2].event.description == "The ordered sample arrives."
    assert [phase.id for phase in scenario.phases] == [
        "phase_1", "phase_2", "phase_3", "phase_4",
    ]
    assert chain.envs == ["EnvA", "EnvB", "EnvC"]
    assert chain.persona == "An operator ordering a sample."




# ---------------------------------------------------------------------------
# QueryGen adapter
# ---------------------------------------------------------------------------

def _query_gen(tmp_path):
    generator = object.__new__(QueryGen)
    generator.config = QueryGenConfig(save_folder=tmp_path / "query")
    generator.batch_folder = None
    generator._task_folders = {}
    generator.tool_manager = FakeToolManager()
    generator.logger = SimpleNamespace(logger=logging.getLogger("test_lifecycle"), logs={}, task_logs={})
    generator.context_manager = SimpleNamespace(close_session=lambda id: None)
    generator.lifecycle_runtime = SimpleNamespace(
        validate_event=lambda _event: None,
    )

    async def _no_pending_logs(*_args, **_kwargs):
        return None

    generator.grade_gen = SimpleNamespace(
        dump_log=_no_pending_logs,
        dump_pending_logs=_no_pending_logs,
    )
    return generator


def _lifecycle_context(tmp_path, scenario=None):
    return QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "query"),
        id="chain",
        envs=["EnvA", "EnvB", "EnvC"],
        scenarios=[scenario or _ladder()],
    )


def test_active_envs_unlock_progressively(tmp_path):
    generator = _query_gen(tmp_path)
    context = _lifecycle_context(tmp_path, _ladder(statuses=("done", "done", "pending", "pending")))

    # Unlocked = union of phases[0..current]; the future phase's EnvC stays locked
    assert generator._active_envs(context) == ["EnvA", "EnvB"]

    for item in context.current_scenario.phases:
        item.status = "done"
    assert generator._active_envs(context) == ["EnvA", "EnvB", "EnvC"]

    # Without a planned ladder there is nothing to lock
    bare_context = _lifecycle_context(tmp_path, Scenario())
    assert generator._active_envs(bare_context) == bare_context.envs


@pytest.mark.asyncio
async def test_querygen_enters_only_the_decision_first_controller(tmp_path):
    generator = _query_gen(tmp_path)
    context = _lifecycle_context(tmp_path)
    calls = []

    async def construct(current):
        calls.append("construct")
        current.current_scenario.block_pending("test complete")

    async def terminate(*_args, **_kwargs):
        calls.append("terminate")

    generator.construct = construct
    generator.terminate = terminate

    await generator.gen(context=context)

    assert calls == ["construct", "terminate"]


def test_discard_blocks_the_whole_ladder(tmp_path):
    generator = _query_gen(tmp_path)
    context = _lifecycle_context(tmp_path, _ladder(statuses=("done", "pending", "pending", "pending")))
    context.start_turn()
    task = Task(query="Stuck request.", covered=["order"])
    context.current_turn.tasks.append(task)

    state = generator._discard_turn(context, task, "repair_exhausted")

    scenario = context.current_scenario
    assert state is None
    assert [item.status for item in scenario.phases] == ["done", "skipped", "skipped", "skipped"]
    assert all(
        item.skip_reason.startswith("ladder_blocked:repair_exhausted")
        for item in scenario.phases if item.status == "skipped"
    )
    assert context.current_turn is None
    diagnostic = json.loads((generator.task_folder(context) / "phase_1" / "construction.json").read_text())
    assert diagnostic["id"] == context.id and diagnostic["phase"] == "order"
    assert diagnostic["tasks"][0] == asdict(task)
    assert diagnostic["candidates"][0]["candidate_index"] == task.candidate_index
    assert not (generator.task_folder(context) / "phase_1" / "task.json").exists()


@pytest.mark.parametrize("committed_prefix", [False, True])
def test_rejected_turn_keeps_all_candidates_for_audit_and_envevo_without_committing(tmp_path, committed_prefix):
    from src.gen.env_gen.evidence import build_evidence
    from src.utils.query_sample import load_query_sample

    generator = _query_gen(tmp_path)
    context = _lifecycle_context(tmp_path)
    if committed_prefix:
        turn = context.start_turn()
        accepted = Task(candidate_index=0, covered=["research"], validity_status="valid",
                        reference=Attempt(final_state=deepcopy(turn.init_state)))
        turn.tasks.append(accepted)
        turn.best_task = accepted
        context.commit_turn()
    turn = context.start_turn()
    phase = context.current_scenario.pending_phases[0]
    for index in range(23):
        turn.tasks.append(Task(
            candidate_index=index, query=f"Attempt {index}", covered=[phase.id], validity_status="defect",
            construction={"exploration": [{"call": "EnvA_tool", "result": f"failed {index}"}],
                          "rejection": {"reason": "unsupported_transition", "evidence": f"EnvA_tool refused candidate {index}"}},
            reference=Attempt(trajectory=[{"role": "user", "content": f"Attempt {index}"}],
                              termination_reason="plan_error"),
        ))
    expected = [asdict(task) for task in turn.tasks]
    generator._discard_turn(context, turn.current_task, "construction_budget_exhausted")
    generator._save_sample(context, status="finalized", outcome="blocked")
    folder = generator.task_folder(context)
    phase_folder = folder / f"phase_{int(committed_prefix)}"
    diagnostic = json.loads((phase_folder / "construction.json").read_text())
    assert diagnostic["tasks"] == expected
    assert [candidate["candidate_index"] for candidate in diagnostic["candidates"]] == list(range(23))
    assert diagnostic["init_state"] == turn.init_state
    assert diagnostic["best_task"] is None and diagnostic["phase"] == phase.id
    assert asdict(load_turn(diagnostic)) == asdict(turn)
    saved = load_query_sample(folder)
    assert saved["current_turn"] is None
    assert saved["metrics"]["turns"] == saved["metrics"]["phases_done"] == int(committed_prefix)
    assert len(load_scenario(saved["scenarios"][0]).turns) == int(committed_prefix)
    assert not (phase_folder / "task.json").exists() and not (phase_folder / "task.md").exists()
    packet = build_evidence(folder, 100000)
    rows = json.loads(packet[f"{phase_folder.name}/construction.json"])
    locations = {row["location"] for row in rows}
    assert "candidates[0].construction.rejection" in locations
    assert "candidates[22].construction.rejection" in locations
    assert saved["metrics"]["diagnostic_only"] == int(committed_prefix)
    coverage = json.loads((folder / "run.json").read_text())["quality"]
    assert coverage["actual"] == [] and coverage["unassessed"] == int(committed_prefix)


@pytest.mark.parametrize("with_semantics", [False, True])
def test_saved_coverage_counts_selected_reviews_not_targets_or_rejected_candidates(tmp_path, with_semantics):
    generator = _query_gen(tmp_path)
    context = _lifecycle_context(tmp_path)
    context.plan["quality_target"] = {"family": "routine_execution", "presentation": "short_request"}
    for index, qualified in enumerate([True, False, None]):
        turn = context.start_turn()
        task = Task(candidate_index=1, covered=[context.current_scenario.pending_phases[0].id],
                    validity_status="valid", grade_trustworthy=qualified,
                    reference=Attempt(final_state=deepcopy(turn.init_state)))
        if index < 2:
            task.construction["judges"] = {"review": {"items": {"quality": {
                "family": "diagnosis_recovery", "presentation": "problem_report",
                "choices": [
                    {"id": "current", "kind": "consumer_selected", "decision": "Choose the current source.",
                     "evidence": "The public revision history supersedes the stale receipt."},
                    {"id": "blank", "kind": "consumer_selected", "decision": " ", "evidence": " "},
                    {"id": "given", "kind": "public_given", "decision": "Copy the given verdict.",
                     "evidence": "Supplied."},
                ],
            }}}}
            task.construction["judges"]["review"]["items"]["levers"] = [
                {"lever": "reconciliation", "choice_id": "current", "leak": ""},
                {"lever": "derivation", "choice_id": "blank", "leak": ""},
                {"lever": "history", "choice_id": "given", "leak": "Given."},
            ]
            if with_semantics:
                items = task.construction["judges"]["review"]["items"]
                items["checks"] = [{"check_id": "one"}, {"check_id": "two"}]
                items["quality"]["check_semantics"] = [
                    {"check_id": "one", "dimensions": ["joint_feasibility", "set_completeness"], "evidence": "Whole set"},
                    {"check_id": "two", "dimensions": ["joint_feasibility"], "evidence": "Shared constraint"},
                ]
        rejected = deepcopy(task)
        rejected.candidate_index = 0
        rejected.validity_status = "defect"
        turn.tasks.extend([rejected, task])
        turn.best_task = task
        context.commit_turn()
    folder = generator.task_folder(context)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run.json").write_text(json.dumps({"seed": 17}))
    generator._save_sample(context, status="generating", outcome="incomplete")
    record = json.loads((folder / "run.json").read_text())
    assert record["seed"] == 17
    assert record["quality"] == {
        "target": {"family": "routine_execution", "presentation": "short_request"},
        "actual": [{"family": "diagnosis_recovery", "presentation": "problem_report", "count": 2, "qualified": 1}],
        "unassessed": 1,
        "examples": [{"family": "diagnosis_recovery", "presentation": "problem_report", "goal": "",
                      "decisions": [{"decision": "Choose the current source.",
                                     "evidence": "The public revision history supersedes the stale receipt."}],
                      # The blank choice and contradictory leaked choice_id are both excluded.
                      "choice_counts": {"consumer_selected": 1, "tool_computed": 0, "public_given": 0},
                      "choice_attribution_status": "partial",
                      "goal_narrowing": None,
                      "check_semantics_dimensions": ["joint_feasibility", "set_completeness"] if with_semantics else None,
                      "qualified": qualified} for qualified in (True, False)],
        "check_semantics": {
            "source": "review_reported",
            "dimensions": {"joint_feasibility": 2, "set_completeness": 2} if with_semantics else {},
            "assessed_tasks": 2 if with_semantics else 0,
            "unassessed_tasks": 1 if with_semantics else 3,
            "partial_tasks": 0,
        },
    }


def test_rejected_turn_stays_live_if_diagnostic_persistence_fails(tmp_path, monkeypatch):
    generator = _query_gen(tmp_path)
    context = _lifecycle_context(tmp_path)
    turn = context.start_turn()
    turn.tasks.append(Task(candidate_index=7, query="Authentic attempt", covered=["research"]))
    phases = deepcopy(context.current_scenario.phases)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("src.gen.query_gen.run.atomic_write", fail)
    with pytest.raises(OSError, match="disk full"):
        generator._discard_turn(context, turn.current_task, "construction_budget_exhausted")
    assert context.current_turn is turn and turn.current_task.candidate_index == 7
    assert not context.turns
    assert context.current_scenario.phases == phases


def test_load_turn_restores_selected_candidate_identity_and_evolution_evidence():
    parent = Task(candidate_index=4, query="Parent")
    child = Task(candidate_index=9, query="Child", construction={"evolution": {
        "parent": 4, "witness": {"parent_attempt": asdict(Attempt())},
    }})
    raw = asdict(Turn(tasks=[parent, child], best_task=child))
    loaded = load_turn(raw)
    assert loaded.best_task is loaded.tasks[1]
    assert loaded.best_task.construction == child.construction
    assert loaded.tasks[0].candidate_index == loaded.best_task.construction["evolution"]["parent"]


@pytest.mark.parametrize("defect", ["duplicate", "conflict", "boolean_index", "float_best", "negative_best"])
def test_load_turn_rejects_ambiguous_candidate_identity(defect):
    raw = asdict(Turn(tasks=[Task(candidate_index=0)], best_task=Task(candidate_index=0)))
    if defect == "duplicate":
        raw["tasks"].append(deepcopy(raw["tasks"][0]))
    elif defect == "boolean_index":
        raw["tasks"][0]["candidate_index"] = False
    elif defect in {"float_best", "negative_best"}:
        raw["best_task"]["candidate_index"] = 0.0 if defect == "float_best" else -1
    else:
        raw["best_task"]["query"] = "Conflicting selected task"
    with pytest.raises(ValueError, match="candidate"):
        load_turn(raw)


def test_checkpoint_validation_requires_every_phase_entry_event(tmp_path):
    generator = _query_gen(tmp_path)
    context = _lifecycle_context(tmp_path)
    context.current_scenario.phases[1].event.description = ""

    with pytest.raises(ValueError, match="Event description"):
        generator._validate_checkpoint_replay(context.current_scenario)

    context.scenarios[-1] = _ladder()
    generator._validate_checkpoint_replay(context.current_scenario)


def test_committed_turn_advances_ladder_regardless_of_grade_trust(tmp_path):
    scenario = _ladder()
    context = _lifecycle_context(tmp_path, scenario)
    turn = context.start_turn()
    attempt = Attempt(final_state={"EnvA": {"ordered": True}})
    turn.best_task = Task(
        covered=["research"], reference=attempt,
        grade_trustworthy=False,
    )

    committed = context.commit_turn()

    assert committed.best_task.grade_trustworthy is False
    assert scenario.phases[0].status == "done"
    assert scenario.pending_phases[0].id == "order"


# ---------------------------------------------------------------------------
# Resolved lifecycle persistence
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_resolved_context_persists_without_reproposing(tmp_path):
    generator = _query_gen(tmp_path)

    async def fake_dump_log(_id, *_tags):
        return "resolved.json"

    async def fail_construct(_context):
        raise AssertionError("A resolved ladder must never start construction.")

    generator.dump_log = fake_dump_log
    generator.construct = fail_construct

    context = _lifecycle_context(
        tmp_path,
        _ladder(statuses=("skipped", "skipped", "skipped", "skipped")),
    )

    result = await generator.gen(context=context)

    assert result.status == "finalized"
    assert result.outcome == "blocked"
    assert result.error is None
    folder = generator.task_folder(context)
    assert not (tmp_path / "query" / "resolved.json").exists()
    saved = json.loads((folder / "lifecycle.json").read_text(encoding="utf-8"))
    assert saved["status"] == "finalized"
    assert saved["outcome"] == "blocked"
    assert saved["metrics"]["phases_done"] == 0
    assert saved["metrics"]["phases_skipped"] == 4


def seeded_chain(tmp_path):
    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "tasks"),
        id="seeded-chain", envs=["Workspace"], persona="The workspace operator.",
        scenarios=[Scenario(
            narrative="Work arrived.", start_time="2026-08-04T13:00:00Z",
            phases=[Phase(id="phase_1", envs=["Workspace"], event=Event(
                description="A record arrived.", scheduled_at="2026-08-04T13:00:00Z",
            ))],
        )],
    )
    source = b"class Workspace: pass\n"
    manager = SimpleNamespace(
        builtin_servers=[],
        _servers={"Workspace": {"path": "Workspace.py", "source_code": source}},
    )
    folder = tmp_path / "tasks" / "original-attempt"
    query = SimpleNamespace(
        _task_folders={chain.id: folder}, tool_manager=manager,
        config=chain.config, task_folder=lambda context: folder,
        logger=SimpleNamespace(logger=logging.getLogger("seed-checkpoint")),
    )
    query._save_sample = MethodType(QueryGen._save_sample, query)
    generator = object.__new__(ScenGen)
    generator.query_gen = query

    async def seed(context):
        context.current_scenario.state = {"Workspace": {"record": {"id": "r1", "status": "pending"}}}
        context.current_scenario.seed_receipt = {
            "status": "seeded", "envs": ["Workspace"], "manifest": [],
            "automatic_counter_adjustments": {}, "state_sha256": sha256_json(context.init_state),
        }

    generator.seed = seed
    return generator, chain, folder, source


@pytest.mark.asyncio
async def test_validated_seed_is_resumable_before_any_task_or_model_call(tmp_path):
    generator, chain, folder, source = seeded_chain(tmp_path)
    await generator._seed_chain(chain)
    saved = load_query_sample(folder)
    restored = load_scenario(saved["scenarios"][0])
    assert restored.state == chain.init_state
    assert restored.seed_receipt == chain.current_scenario.seed_receipt
    assert restored.turns == [] and restored.phases[0].status == "pending"
    assert saved["current_turn"] is None
    assert saved["metrics"]["turns"] == saved["metrics"]["grader_qualified"] == 0
    assert not list(folder.glob("phase_*"))
    header = json.loads((folder / "lifecycle.json").read_text())
    assert header["environment_bindings"]["Workspace"]["sha256"] == hashlib.sha256(source).hexdigest()
    assert (folder / "envs/Workspace.py").read_bytes() == source
    status = json.loads((folder / "status.json").read_text())
    assert status["stage"] == "query" and status["outcome"] == "running"


@pytest.mark.asyncio
async def test_failed_seed_never_creates_a_resumable_opening(tmp_path):
    generator, chain, folder, _ = seeded_chain(tmp_path)

    async def rejected(context):
        raise ValueError("Invalid seed")

    generator.seed = rejected
    with pytest.raises(ValueError, match="Invalid seed"):
        await generator._seed_chain(chain)
    assert not (folder / "lifecycle.json").exists()
    assert json.loads((folder / "status.json").read_text())["stage"] == "seed"


@pytest.mark.asyncio
async def test_checkpoint_write_failure_does_not_report_query_progress(tmp_path):
    generator, chain, folder, _ = seeded_chain(tmp_path)

    def failed_write(*args, **kwargs):
        raise OSError("Checkpoint unavailable")

    generator.query_gen._save_sample = failed_write
    with pytest.raises(OSError, match="Checkpoint unavailable"):
        await generator._seed_chain(chain)
    assert chain.init_state["Workspace"]["record"]["id"] == "r1"
    assert not (folder / "lifecycle.json").exists()
    assert json.loads((folder / "status.json").read_text())["stage"] == "seed"


def real_seed_resume(tmp_path):
    manager = ToolManager(None, builtin_config_path=None)
    root = Path(__file__).resolve().parents[1]
    for name in ("Clock", "Author"):
        assert manager.register_server(name, str(root / f"envs/tools/{name}.py"))
    manager._builtin_servers = ["Clock", "Author"]
    opening = {"Clock": manager.canonicalize_config("Clock", {"current_time": "2026-08-04T13:00:00Z"})}
    chain = QueryGenContext(
        config=QueryGenConfig(save_folder=tmp_path / "tasks"), id="real-seed",
        envs=["Clock", "Author"], persona="The operator.",
        scenarios=[Scenario(
            narrative="A dated workflow.", start_time="2026-08-04T13:00:00Z", state=opening,
            phases=[
                Phase(id="phase_1", envs=["Clock"], event=Event(
                    description="An update arrived.", scheduled_at="2026-08-04T13:00:00Z",
                )),
                Phase(id="phase_2", envs=["Clock", "Author"], event=Event(
                    description="Another update arrived.", scheduled_at="2026-08-05T13:00:00Z",
                )),
            ],
            seed_receipt={
                "status": "seeded", "envs": ["Clock"], "automatic_counter_adjustments": {},
                "state_sha256": sha256_json(opening), "manifest": [],
            },
        )],
    )
    folder = tmp_path / "tasks" / "original"
    query = object.__new__(QueryGen)
    query.config = chain.config
    query.tool_manager = manager
    query.batch_folder = folder
    query._task_folders = {chain.id: folder}
    query.logger = SimpleNamespace(logger=logging.getLogger("real-seed"), task_logs={})
    query.context_manager = SimpleNamespace(close_session=lambda _: None)
    query._save_sample(chain, status="generating", outcome="incomplete", error=None)
    reached = []

    async def construct(context):
        reached.append(context)
        context.current_scenario.block_pending("ladder_blocked:test: stop after real resume")

    async def dump(*args):
        pass

    query.construct = construct
    query.dump_log = dump
    return query, chain, folder, reached, manager


@pytest.mark.asyncio
async def test_real_resume_validates_seed_and_preserves_both_builtin_sources(tmp_path):
    query, chain, folder, reached, original_manager = real_seed_resume(tmp_path)
    try:
        resumed = await query.gen(ckpt_path=folder)
        assert reached == [resumed]
        assert resumed.init_state == chain.init_state
        assert resumed.turns == []
        assert resumed.error is None
        assert query.tool_manager.builtin_servers == ["Author", "Clock"]
        header = json.loads((folder / "lifecycle.json").read_text())
        assert set(header["environment_bindings"]) == {"Clock", "Author"}
        assert header["metrics"]["turns"] == header["metrics"]["grader_qualified"] == 0
        assert not list(folder.glob("phase_*"))
    finally:
        query.tool_manager.shutdown()
        original_manager.shutdown()


@pytest.mark.asyncio
async def test_real_resume_rejects_changed_frozen_bytes_without_overwriting_header(tmp_path):
    query, _, folder, reached, original_manager = real_seed_resume(tmp_path)
    original_header = (folder / "lifecycle.json").read_bytes()
    source = folder / "envs/Clock.py"
    source.write_bytes(source.read_bytes() + b"\n# Changed after the opening was saved.\n")
    try:
        with pytest.raises(ValueError, match="SHA-256 mismatch"):
            await query.gen(ckpt_path=folder)
        assert reached == []
        assert (folder / "lifecycle.json").read_bytes() == original_header
        assert not list(folder.glob("phase_*"))
    finally:
        original_manager.shutdown()

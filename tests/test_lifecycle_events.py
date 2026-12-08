import asyncio
from copy import deepcopy
from types import MethodType, SimpleNamespace

import pytest

from src.gen import WorldBlocked, WorldAuthoringExhausted
from src.gen.lifecycle import LifecycleRuntime
from src.gen.lifecycle.runtime import replay_author_calls
from src.gen.query_gen import QueryGen, QueryGenContext, execute
from src.gen.task_contract import TaskCheck, TaskSpec
from src.utils.hashing import sha256_json as _sha256_json
from src.gen.query_gen.query import (
    AdvanceRecord,
    Attempt,
    Event,
    Judge,
    Phase,
    Scenario,
    Task,
    Turn,
    validate_scenario_progress,
)
from src.tools.tool_manager import CLOCK_ENV, ToolManager


class FakeToolManager:
    """Deterministic in-memory Apps/Mail environments plus the Clock built-in."""

    def __init__(self):
        self.clients = {}
        self._servers = {name: {"module": SimpleNamespace()} for name in ("Apps", "Mail")}

    @staticmethod
    def resolve_server(name):
        try:
            return {"apps": "Apps", "mail": "Mail", "clock": CLOCK_ENV}[name.split("_", 1)[0]]
        except KeyError:
            raise KeyError(name) from None

    @staticmethod
    def filter_tools(envs):
        return [{"type": "function", "function": {"name": f"{env.lower()}_tool"}} for env in envs]

    @staticmethod
    def is_author_tool(name):
        return name.startswith("author_")

    @staticmethod
    def authoring_policy(env):
        if env == "Apps":
            return {"seed": ["/applications", "/timeline"], "advance": ["/applications", "/timeline"]}
        return {"seed": ["/messages"], "advance": ["/messages"],
                "collections": {"/messages": {"key": "id"}}}

    @staticmethod
    def canonicalize_config(env, config):
        return deepcopy(config)

    @staticmethod
    def validate_authoring(env, before, after, mode):
        pass

    @staticmethod
    def validate_state(env, state):
        pass

    @staticmethod
    def record_tables(env_state):
        return [k for k, v in env_state.items() if isinstance(v, dict) and k != "current_time"]

    @staticmethod
    def get_config_schema(_envs):
        return "# schema"

    @staticmethod
    def advance_state(_env, state, new_time):
        result = deepcopy(state)
        if isinstance(result.get("current_time"), str):
            result["current_time"] = new_time
        return result

    def get_or_create_client(self, client_id, state):
        self.clients[client_id] = deepcopy(state)

    def get_config(self, client_id):
        return deepcopy(self.clients[client_id])

    def call_tool(self, client_id, name, args):
        state = self.clients[client_id]
        if name == "apps_request_documents":
            state["applications"][args["application_id"]]["status"] = "documents_requested"
            state["timeline"].append({"kind": "review_started", "at": state["current_time"]})
            return "ok"
        if name == "mail_send":
            message_id = f"MSG-{len(state['messages']) + 1}"
            state["messages"][message_id] = {"subject": args["subject"], "sent_at": state["current_time"]}
            return message_id
        if name == "clock_set_time":
            if state["current_time"] and args["time"] < state["current_time"]:
                return '{"error": "time never goes backwards"}'
            state["current_time"] = args["time"]
            return '{"time": "%s"}' % args["time"]
        return f"Error calling {name}: unknown tool."

    def close_client(self, client_id):
        return self.clients.pop(client_id)


def _state(time="2027-03-10T09:00:00-04:00"):
    return {
        "Apps": {
            "current_time": time,
            "applications": {"APP-1": {"id": "APP-1", "status": "submitted"}},
            "timeline": [],
        },
        "Mail": {"current_time": time, "messages": {}},
    }


def _scenario(state=None):
    phases = [
        Phase(
            id="submit",
            event=Event(description="Applications are open.", scheduled_at="2027-03-10T09:00:00-04:00"),
            envs=["Apps"],
        ),
        Phase(
            id="respond",
            event=Event(
                description="Review starts and a document request arrives.",
                scheduled_at="2027-03-12T09:00:00-04:00",
            ),
            envs=["Apps", "Mail"],
        ),
    ]
    return Scenario(
        narrative="Maya is applying.",
        start_time=phases[0].event.scheduled_at,
        phases=phases,
        state=deepcopy(state or _state()),
    )


def _generator(script):
    """A QueryGen whose agent replays `script`: lists of (name, args) tool calls, or None for a final reply."""
    generator = QueryGen.__new__(QueryGen)
    generator.config = SimpleNamespace(
        max_sdk_turns=15, max_interaction_steps=10,
        max_evidence_item_chars=1024, max_repeated_results=3, environment_config_path="lifecycle.json",
    )
    generator.tool_manager = FakeToolManager()
    generator.lifecycle_runtime = LifecycleRuntime(generator.tool_manager)
    generator.advance_agent = SimpleNamespace(name="AdvanceAgent")
    generator._bind_tools = lambda agent, schemas, callback: SimpleNamespace(name=agent.name, call_tool=callback)

    async def get_items():
        return []

    generator.context_manager = SimpleNamespace(
        get_session=lambda **_kwargs: SimpleNamespace(get_items=get_items),
        close_session=lambda _id: None,
    )
    generator.logger = SimpleNamespace(
        reset_run=lambda *_args: None,
        flush_run=lambda *_args, **_kwargs: None,
        logger=SimpleNamespace(warning=lambda *_a, **_k: None, info=lambda *_a, **_k: None),
    )
    generator.prompts = []
    generator.responses = []

    async def fake_run_agent(self, agent, **kwargs):
        self.prompts.append(kwargs["input"])
        step = script.pop(0)
        if step is not None:
            self.responses.extend(agent.call_tool(SimpleNamespace(name=name, arguments=args)) for name, args in step)
        return SimpleNamespace(final_output="", batch=step)

    async def fake_log(self, **_kwargs):
        return {"reasoning_content": ""}

    def fake_handle(self, trajectory, output, _reasoning):
        step = output.batch
        if step is None:
            trajectory.append({"role": "assistant", "content": "Recorded.", "tools": []})
            return None, "assistant_final"
        return [], None

    generator._save_sample = lambda *_args, **_kwargs: {} # Persistence is covered by the task-folder tests
    generator._run_agent = MethodType(fake_run_agent, generator)
    generator.log = MethodType(fake_log, generator)
    generator._handle_agent_output = MethodType(fake_handle, generator)
    return generator


def _edits():
    return [
        {"env": "Apps", "op": "replace", "path": "/applications/APP-1/status", "value": "documents_requested"},
        {"env": "Apps", "op": "replace", "path": "/timeline",
         "value": [{"kind": "review_started", "at": "2027-03-12T09:00:00-04:00"}]},
        {"env": "Mail", "op": "upsert", "path": "/messages", "key": "MSG-1",
         "value": {"id": "MSG-1", "subject": "Documents requested", "sent_at": "2027-03-12T09:00:00-04:00"}},
    ]


def _valid_attempt(state=None):
    return Attempt(
        trajectory=[{"role": "assistant", "content": "Verified.", "tools": []}],
        final_state=deepcopy(state or _state()),
        termination_reason="assistant_final",
        judge=Judge(decision=True, termination_reason="assistant_final"),
    )


@pytest.mark.asyncio
async def test_advance_rejects_domain_and_clock_tools_without_side_effects():
    generator = _generator([[("clock_set_time", {"time": "2099-01-01"}), ("mail_send", {"subject": "Hi"})], None])
    _, state, calls = await generator._advance_world(
        generator.advance_agent, id="chain", sub_id="advance", context=SimpleNamespace(),
        system_prompt="World.", prompt="Build.",
        state=_state(), envs=["Apps", "Mail"], max_steps=3,
    )
    assert state == _state() and not calls and not generator.tool_manager.clients
    assert all('"error"' in result for result in generator.responses)


@pytest.mark.asyncio
async def test_advance_world_owns_the_system_prompt_and_blocked_exit():
    generator = _generator([None])
    context = SimpleNamespace()

    async def blocked(**kwargs):
        return {"blocked": "unsupported external fact", "reasoning_content": ""}

    generator.log = blocked
    with pytest.raises(WorldBlocked, match="unsupported"):
        await generator._advance_world(
            generator.advance_agent, id="chain", sub_id="advance", context=context,
            system_prompt="World.", prompt="Build.",
            state=_state(), envs=["Mail"], max_steps=3,
        )
    assert context.world_prompt == "World."


@pytest.mark.asyncio
async def test_advance_exhaustion_does_not_commit_successful_partial_edits():
    generator = _generator([[("author_apply_changes", {"edits": _edits()})]])
    baseline = _state()
    with pytest.raises(WorldAuthoringExhausted):
        await generator._advance_world(
            generator.advance_agent, id="chain", sub_id="advance", context=SimpleNamespace(),
            system_prompt="World.", prompt="Build.",
            state=baseline, envs=["Apps", "Mail"], max_steps=1,
        )
    assert baseline == _state()
    assert '"applied"' in generator.responses[0]


@pytest.mark.asyncio
async def test_advance_after_records_scoped_edits_at_effective_time():
    generator = _generator([[("author_apply_changes", {"edits": _edits()})], None])
    scenario = _scenario()
    attempt = Attempt(final_state=_state(), trajectory=[{"role": "assistant", "content": "Submitted."}])
    context = QueryGenContext(
        config=SimpleNamespace(), id="chain", scenarios=[scenario],
        current_turn=Turn(best_task=Task(query="Submit it.", reference=attempt)),
    )
    next_state, record = await generator._advance_after(context, scenario.phases[1], _state(), 0)
    assert next_state["Apps"]["applications"]["APP-1"]["status"] == "documents_requested"
    assert next_state["Mail"]["current_time"] == record.effective_at == "2027-03-12T09:00:00-04:00"
    assert record.envs == ["Apps", "Mail"]
    assert record.calls[0]["arguments"] == {"edits": _edits()}
    runtime = generator.lifecycle_runtime
    assert replay_author_calls(
        runtime.tool_manager, runtime.advance_clocks(_state(), record.effective_at),
        record.calls, mode="advance", envs=record.envs,
    ) == next_state


@pytest.mark.asyncio
async def test_boundary_seeds_new_envs_and_advances_existing_envs():
    generator = _generator([[("author_apply_changes", {"edits": _edits()[:2]})], None])
    scenario = _scenario({"Apps": deepcopy(_state()["Apps"])})
    context = QueryGenContext(
        config=SimpleNamespace(),
        id="chain",
        envs=["Apps", "Mail"],
        scenarios=[scenario],
        current_turn=Turn(
            best_task=Task(
                query="Submit it.",
                reference=Attempt(
                    final_state=deepcopy(scenario.state),
                    trajectory=[{"role": "assistant", "content": "Submitted."}],
                ),
            ),
        ),
    )
    seeded_calls = []

    async def seed_environments(_context, envs, phase, effective_at, existing_state, sub_id):
        seeded_calls.append((envs, phase.id, effective_at, set(existing_state)))
        return {
            "Mail": {
                "current_time": effective_at,
                "messages": {
                    "MSG-1": {
                        "id": "MSG-1",
                        "subject": "Documents requested",
                        "sent_at": effective_at,
                    },
                },
            },
        }, {"status": "seeded"}

    generator.seed_environments = seed_environments
    next_state, record = await generator._advance_after(
        context,
        scenario.phases[1],
        scenario.state,
        0,
    )

    assert seeded_calls == [(
        ["Mail"],
        "respond",
        "2027-03-12T09:00:00-04:00",
        {"Apps"},
    )]
    assert set(next_state) == {"Apps", "Mail"}
    assert record.envs == ["Apps"]
    assert record.seeded_envs == ["Mail"]
    assert record.seeded_state_sha256["Mail"] == _sha256_json(next_state["Mail"])




@pytest.mark.asyncio
async def test_commit_preserves_current_turn_when_advance_fails():
    generator = _generator([[]] * 6)  # two exhausted attempts, three tool rounds each
    generator.config.max_interaction_steps = 3
    scenario = _scenario()
    attempt = _valid_attempt()
    task = Task(covered=["submit"], reference=attempt, validity_status="valid")
    context = QueryGenContext(
        config=SimpleNamespace(), id="chain", scenarios=[scenario],
        current_turn=Turn(
            start_time=scenario.start_time,
            init_state=deepcopy(scenario.state),
            best_task=task,
        ),
    )

    result = await generator._commit_turn(context, 0)

    assert result is None
    assert len(scenario.turns) == 1
    assert scenario.turns[0].best_task is task
    assert scenario.turns[0].advance is None
    assert scenario.turns[0].next_state == attempt.final_state
    assert [phase.status for phase in scenario.phases] == ["done", "skipped"]
    assert "advance_failed" in scenario.phases[1].skip_reason
    assert "exhausted" in scenario.phases[1].skip_reason
    generator._validate_checkpoint_replay(scenario)


@pytest.mark.asyncio
async def test_commit_preserves_current_turn_when_advance_is_blocked():
    generator = _generator([None, None])
    scenario = _scenario()
    attempt = _valid_attempt()
    task = Task(covered=["submit"], reference=attempt, validity_status="valid")
    context = QueryGenContext(
        config=SimpleNamespace(), id="chain", scenarios=[scenario],
        current_turn=Turn(
            start_time=scenario.start_time,
            init_state=deepcopy(scenario.state),
            best_task=task,
        ),
    )

    async def fake_log(self, **_kwargs):
        return {"blocked": "The Event names a fax the tools cannot store.", "reasoning_content": ""}

    generator.log = MethodType(fake_log, generator)
    saved = []
    generator._save_sample = lambda *_args, **_kwargs: saved.append([phase.status for phase in scenario.phases])

    result = await generator._commit_turn(context, 0)

    assert saved == [["done", "skipped"]] # The ladder is blocked before the snapshot is written
    assert result is None
    assert len(scenario.turns) == 1
    assert scenario.turns[0].best_task is task
    assert [phase.status for phase in scenario.phases] == ["done", "skipped"]
    assert scenario.phases[1].skip_reason.startswith("ladder_blocked:advance_blocked: The Event names a fax")
    assert len(generator.prompts) == 1
    generator._validate_checkpoint_replay(scenario)


@pytest.mark.asyncio
async def test_advance_timeout_preserves_the_qualified_task_before_propagating():
    generator = _generator([])
    scenario = _scenario()
    attempt = _valid_attempt()
    task = Task(covered=["submit"], reference=attempt, validity_status="valid",
                grade_trustworthy=True, grade_status="successful")
    context = QueryGenContext(
        config=SimpleNamespace(), id="chain", scenarios=[scenario],
        current_turn=Turn(start_time=scenario.start_time, init_state=deepcopy(scenario.state), best_task=task),
    )
    saved = []
    generator._save_sample = lambda *_args, **_kwargs: saved.append(
        ([phase.status for phase in scenario.phases], context.current_turn))

    async def interrupted_advance(*_args, **_kwargs):
        await asyncio.Event().wait()

    generator._advance_after = interrupted_advance
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.01):
            await generator._commit_turn(context, 0)

    assert saved == [(["done", "skipped"], None)]
    assert len(scenario.turns) == 1 and scenario.turns[0].best_task is task
    assert task.grade_trustworthy is True
    assert scenario.turns[0].advance is None
    assert scenario.turns[0].final_state == scenario.turns[0].next_state == attempt.final_state
    assert scenario.phases[1].skip_reason == "ladder_blocked:advance_interrupted: CancelledError"
    generator._validate_checkpoint_replay(scenario)


@pytest.mark.asyncio
@pytest.mark.parametrize("interrupt", [KeyboardInterrupt, SystemExit])
async def test_advance_interrupt_keeps_completed_work_and_is_not_retried(interrupt):
    generator = _generator([])
    scenario = _scenario()
    task = Task(covered=["submit"], reference=_valid_attempt(), validity_status="valid")
    context = QueryGenContext(
        config=SimpleNamespace(), id="chain", scenarios=[scenario],
        current_turn=Turn(start_time=scenario.start_time, init_state=deepcopy(scenario.state), best_task=task),
    )
    calls = []

    async def interrupted_advance(*_args, **_kwargs):
        calls.append(True)
        raise interrupt("stopped")

    generator._advance_after = interrupted_advance
    with pytest.raises(interrupt, match="stopped"):
        await generator._commit_turn(context, 0)

    assert calls == [True]
    assert context.current_turn is None and scenario.turns[0].best_task is task
    assert [phase.status for phase in scenario.phases] == ["done", "skipped"]
    generator._validate_checkpoint_replay(scenario)


def _committed_scenario(runtime):
    opening = {"Apps": deepcopy(_state()["Apps"])}
    scenario = _scenario(opening)
    final_state = deepcopy(opening)
    effective_at = "2027-03-12T09:00:00-04:00"
    calls = [{
        "name": "author_apply_changes",
        "mode": "advance",
        "envs": ["Apps"],
        "arguments": {"edits": _edits()[:2]},
    }]
    next_state = replay_author_calls(
        runtime.tool_manager, runtime.advance_clocks(final_state, effective_at),
        calls, mode="advance", envs=["Apps"],
    )
    next_state["Mail"] = deepcopy(_state(effective_at)["Mail"])
    next_state["Mail"]["messages"] = {
        "MSG-1": {
            "id": "MSG-1",
            "subject": "Documents requested",
            "sent_at": effective_at,
        },
    }
    attempt = _valid_attempt(final_state)
    task = Task(covered=["submit"], reference=attempt, validity_status="valid")
    scenario.phases[0].status = "done"
    scenario.turns.append(Turn(
        start_time=scenario.start_time,
        end_time=effective_at,
        init_state=deepcopy(scenario.state),
        final_state=deepcopy(final_state),
        next_state=next_state,
        advance=AdvanceRecord(
            target_phase_id="respond",
            effective_at=effective_at,
            calls=calls,
            envs=["Apps"],
            seeded_envs=["Mail"],
            seeded_state_sha256={"Mail": _sha256_json(next_state["Mail"])},
        ),
        best_task=task,
    ))
    return scenario


def test_checkpoint_replay_reexecutes_persisted_calls_without_agent():
    runtime = LifecycleRuntime(FakeToolManager())
    generator = QueryGen.__new__(QueryGen)
    generator.lifecycle_runtime = runtime
    generator.tool_manager = runtime.tool_manager
    generator.config = SimpleNamespace(max_repeated_results=3)
    scenario = _committed_scenario(runtime)

    generator._validate_checkpoint_replay(scenario)

    scenario.turns[0].next_state["Apps"]["timeline"] = []
    with pytest.raises(ValueError, match="next_state"):
        generator._validate_checkpoint_replay(scenario)


def test_checkpoint_replay_with_mutating_clock_hook_preserves_committed_history():
    manager = FakeToolManager()

    def advance(state, new_time):
        state["current_time"] = new_time
        return state

    manager._servers["Apps"]["module"].advance = advance
    manager.advance_state = MethodType(ToolManager.advance_state, manager)
    runtime = LifecycleRuntime(manager)
    generator = QueryGen.__new__(QueryGen)
    generator.lifecycle_runtime = runtime
    generator.tool_manager = manager
    generator.config = SimpleNamespace(max_repeated_results=3)
    scenario = _committed_scenario(runtime)
    before = deepcopy(scenario)

    generator._validate_checkpoint_replay(scenario)
    generator._validate_checkpoint_replay(scenario)

    assert scenario == before
    assert scenario.turns[0].final_state == scenario.turns[0].best_task.reference.final_state


def test_checkpoint_rejects_tampered_seed_snapshot_hash():
    runtime = LifecycleRuntime(FakeToolManager())
    generator = QueryGen.__new__(QueryGen)
    generator.lifecycle_runtime = runtime
    generator.tool_manager = runtime.tool_manager
    generator.config = SimpleNamespace(max_repeated_results=3)
    scenario = _scenario()
    scenario.state = {"Apps": deepcopy(scenario.state["Apps"])}
    scenario.seed_receipt = {
        "status": "seeded",
        "envs": ["Apps"],
        "automatic_counter_adjustments": {},
        "state_sha256": "not-the-snapshot-hash",
    }

    with pytest.raises(ValueError, match="Seed snapshot hash"):
        generator._validate_checkpoint_replay(scenario)


def test_checkpoint_replay_rejects_invalid_persisted_call_structure():
    runtime = LifecycleRuntime(FakeToolManager())
    generator = QueryGen.__new__(QueryGen)
    generator.lifecycle_runtime = runtime
    generator.tool_manager = runtime.tool_manager
    generator.config = SimpleNamespace(max_repeated_results=3)
    scenario = _committed_scenario(runtime)
    scenario.turns[0].advance.calls[0] = {"arguments": {}}

    with pytest.raises(ValueError, match="Invalid authoring record"):
        generator._validate_checkpoint_replay(scenario)


def test_final_turn_has_no_advance_record():
    runtime = LifecycleRuntime(FakeToolManager())
    scenario = _committed_scenario(runtime)
    scenario.phases[1].status = "done"
    next_state = scenario.turns[0].next_state
    scenario.turns.append(Turn(
        start_time=scenario.turns[0].end_time,
        end_time=scenario.turns[0].end_time,
        init_state=deepcopy(next_state),
        final_state=deepcopy(next_state),
        next_state=deepcopy(next_state),
        best_task=Task(covered=["respond"], reference=Attempt(final_state=deepcopy(next_state))),
    ))

    validate_scenario_progress(scenario)
    scenario.turns[1].advance = AdvanceRecord(target_phase_id="none")
    with pytest.raises(ValueError, match="final Turn"):
        validate_scenario_progress(scenario)


@pytest.mark.parametrize("field", ["start_time", "end_time"])
def test_checkpoint_progress_rejects_tampered_turn_time(field):
    runtime = LifecycleRuntime(FakeToolManager())
    scenario = _committed_scenario(runtime)
    setattr(scenario.turns[0], field, "2027-03-11T09:00:00-04:00")

    with pytest.raises(ValueError, match=field):
        validate_scenario_progress(scenario)


def test_scenario_rejects_date_only_event_timestamps():
    scenario = _scenario()
    scenario.start_time = "2027-03-10"
    scenario.phases[0].event.scheduled_at = "2027-03-10"

    with pytest.raises(ValueError, match="full ISO 8601 timestamp"):
        validate_scenario_progress(scenario)


def test_scenario_rejects_unknown_phase_status():
    scenario = _scenario()
    scenario.phases[0].status = "corrupt"

    with pytest.raises(ValueError, match="Invalid phase status"):
        validate_scenario_progress(scenario)


@pytest.mark.asyncio
async def test_judge_that_writes_to_the_state_must_verify_again():
    # Apps is the only environment unlocked in phase one; the judge shares the solver's tool boundary
    generator = _generator([[("apps_request_documents", {"application_id": "APP-1"})], None, None])
    generator.context_manager.get_prompt = lambda **_kwargs: None
    generator.context_manager.remember_prompt_contract = lambda *_args: None
    generator.backward_judge_agent = SimpleNamespace(name="BackwardJudgeAgent")
    generator.config.max_tool_result_chars = 1000
    scenario = _scenario()
    attempt = Attempt(final_state=_state(), trajectory=[{"role": "user", "content": "Submit it."}])
    spec = TaskSpec("goal", "why", [], [TaskCheck("done", "subgoal", "Submitted", "state", "Skip it")])
    task = Task(query="Submit it.", covered=["submit"], spec=spec)
    context = QueryGenContext(
        config=SimpleNamespace(), id="chain", envs=["Apps", "Mail"], scenarios=[scenario],
        current_turn=Turn(tasks=[task], init_state=deepcopy(attempt.final_state)),
    )

    async def fake_log(self, **_kwargs):
        return {"decision": "true", "evidence": "The application is submitted.",
                "check_results": {"done": True}, "request_satisfied": True, "reasoning_content": ""}

    generator.log = MethodType(fake_log, generator)
    generator.config.max_sdk_turns = 15

    with pytest.raises(AssertionError, match="changed the state of Apps"):
        await execute.judge_backward.__wrapped__(generator, context, sub_id="Judge:0:0:0", task=task, attempt=attempt)

    assert attempt.judge.decision is False
    assert attempt.judge.check_results == {} and attempt.judge.request_satisfied is None
    assert attempt.judge.termination_reason == "missing_verdict"
    assert attempt.final_state["Apps"]["applications"]["APP-1"]["status"] == "submitted" # It wrote to a disposable copy
    assert generator.tool_manager.clients == {}
    await execute.judge_backward.__wrapped__(generator, context, sub_id="Judge:0:0:0", task=task, attempt=attempt)
    assert attempt.judge.decision is True and attempt.judge.check_results == {"done": True}
    assert attempt.judge.request_satisfied is True and attempt.judge.termination_reason == "assistant_final"
    assert attempt.final_state["Apps"]["applications"]["APP-1"]["status"] == "submitted"
    assert generator.tool_manager.clients == {}


class _ReplayToolManager:
    """Minimal current authoring manager."""

    @staticmethod
    def advance_state(_env, state, new_time):
        result = deepcopy(state)
        if isinstance(result.get("current_time"), str):
            result["current_time"] = new_time
        if isinstance(result.get("current_date"), str):
            result["current_date"] = new_time.split("T", 1)[0]
        return result

    @staticmethod
    def authoring_policy(_env):
        return {
            "seed": [],
            "advance": ["/status"],
            "protected": [],
            "collections": {},
        }

    @staticmethod
    def canonicalize_config(_env, state):
        return state

    @staticmethod
    def validate_authoring(*_args):
        return None


def _clock_world():
    return {
        "Apps": {"current_time": "2027-03-10T09:00:00-04:00", "notes": {}},
        "Dates": {"current_date": "2027-03-10", "status": "pending"},
        "Plain": {"records": []},
    }




def test_replay_after_moving_the_clocks():
    runtime = LifecycleRuntime(_ReplayToolManager())
    before = _clock_world()

    result = replay_author_calls(
        runtime.tool_manager, runtime.advance_clocks(before, "2027-03-12T09:00:00-04:00"),
        [{
            "name": "author_apply_changes",
            "mode": "advance",
            "envs": ["Dates"],
            "arguments": {"edits": [{
                "env": "Dates",
                "op": "replace",
                "path": "/status",
                "value": "documents_requested",
            }]},
        }],
        mode="advance",
        envs=["Dates"],
    )

    assert before == _clock_world()
    assert result["Dates"] == {
        "current_date": "2027-03-12",
        "status": "documents_requested",
    }


def test_replay_rejects_malformed_or_foreign_calls():
    runtime = LifecycleRuntime(_ReplayToolManager())

    with pytest.raises(ValueError, match="Invalid authoring record"):
        replay_author_calls(
            runtime.tool_manager, _clock_world(), [{"arguments": {}}], mode="advance", envs=["Dates"],
        )
    with pytest.raises(ValueError, match="Invalid authoring record"):
        replay_author_calls(
            runtime.tool_manager, _clock_world(),
            [{"name": "author_apply_changes", "mode": "advance", "envs": ["Mail"]}],
            mode="advance", envs=["Dates"],
        )


def test_effective_time_follows_the_latest_solver_clock():
    runtime = LifecycleRuntime(_ReplayToolManager())
    state = _clock_world()
    state["Apps"]["current_time"] = "2027-03-14T10:30:00-04:00"

    assert runtime.effective_time("2027-03-12T09:00:00-04:00", state) == "2027-03-14T10:30:00-04:00"
    assert runtime.effective_time("2027-03-12T09:00:00-04:00", _clock_world()) == "2027-03-12T09:00:00-04:00"
    with pytest.raises(ValueError, match="scheduled_at"):
        runtime.effective_time("soon", _clock_world())


@pytest.mark.asyncio
async def test_boundary_truth_reaches_design_propose_and_backward_without_solver_authority():
    from src.gen.query_gen import design, propose
    from src.gen.lifecycle.runtime import render_materialized_boundary

    generator = _generator([None])
    generator.context_manager.get_prompt = lambda **_kwargs: None
    generator.context_manager.remember_prompt_contract = lambda *_args: None
    generator.backward_judge_agent = SimpleNamespace(name="BackwardJudgeAgent")
    generator.config.max_tool_result_chars = 1000
    generator.config.max_plan_calls = 20
    scenario = _committed_scenario(generator.lifecycle_runtime)
    scenario.turns[0].best_task.spec = TaskSpec("Prior work", "History", [], [])
    scenario.phases[1].event.description = "Nadia's correction arrives."
    scenario.turns[0].advance.summary = "No name-correction edits: the materialized correction is Sofia's, not Nadia's."
    # The author summary is private provenance; only the actual public world supplies name truth to Backward.
    scenario.turns[0].next_state["Apps"]["applications"]["APP-1"]["applicant_name"] = "Sofia"
    context = QueryGenContext(config=SimpleNamespace(), id="boundary", envs=["Apps", "Mail"], scenarios=[scenario])
    context.start_turn()
    boundary = render_materialized_boundary(context, "respond")
    assert boundary in propose.render_context(generator, context)
    assert boundary in design._context_fields(generator, context, "None")["situation"]
    spec = TaskSpec("goal", "why", [], [TaskCheck("done", "subgoal", "Submitted", "state", "Skip it")])
    task = Task(query="Check the submitted application.", covered=["respond"], spec=spec)
    attempt = Attempt(final_state=deepcopy(context.current_turn.init_state), trajectory=[
        {"role": "user", "content": task.query}, {"role": "assistant", "content": "Checked.", "tools": []},
    ])

    async def verdict(self, **_kwargs):
        return {"decision": True, "evidence": "The current application is submitted.",
                "check_results": {"done": True}, "request_satisfied": True, "reasoning_content": ""}

    generator.log = MethodType(verdict, generator)
    await execute.judge_backward.__wrapped__(generator, context, sub_id="backward", task=task, attempt=attempt)
    backward_prompt = generator.prompts[0]
    assert scenario.turns[0].advance.summary not in backward_prompt
    assert scenario.phases[1].event.description not in backward_prompt
    assert "Sofia" in backward_prompt and "Nadia" not in backward_prompt
    assert task.query in backward_prompt
    assert attempt.judge.decision is True and attempt.judge.check_results == {"done": True}
    assert "Sofia" not in render_materialized_boundary(context, "submit")
    other = QueryGenContext(config=None, id="other", scenarios=[Scenario(phases=[Phase(id="respond")])])
    assert "Sofia" not in render_materialized_boundary(other, "respond")


@pytest.mark.asyncio
async def test_materialized_event_allows_an_empty_advance_record():
    from unittest.mock import AsyncMock

    generator = _generator([])
    scenario = _scenario()
    context = QueryGenContext(config=None, id="noop-boundary", scenarios=[scenario])
    context.start_turn()
    next_phase = scenario.phases[1]
    next_phase.event.description = "The existing application remains submitted at review time."
    base = generator.lifecycle_runtime.advance_clocks(scenario.state, next_phase.event.scheduled_at)
    generator._advance_world = AsyncMock(return_value=("The event is already materialized; no edits.", base, []))
    next_state, record = await generator._advance_after(context, next_phase, scenario.state, 0)
    assert next_state == base and record.calls == []
    assert record.summary == "The event is already materialized; no edits."
    generator._advance_world.assert_awaited_once()


@pytest.mark.asyncio
async def test_advance_world_checks_manifest_and_exposes_it_to_later_phase_design():
    from src.gen.query_gen.design import _phase_manifest
    from src.gen.query_gen.query import Turn, _load_advance
    from dataclasses import asdict
    import json

    scenario = _scenario()
    generator = _generator([None])

    async def fake_log(**_kwargs):
        return {
            "reasoning_content": "",
            "summary": "Updated application status",
            "manifest": json.dumps([
                {"claim": "application is submitted", "paths": ["/Apps/applications/APP-1/status"]},
                {"claim": "missing record", "paths": ["/Apps/applications/NOPE/status"]},
            ]),
        }

    generator.log = fake_log
    context = QueryGenContext(config=None, id="adv-manifest", scenarios=[scenario])
    manifest_out = []
    summary, next_state, _calls = await generator._advance_world(
        SimpleNamespace(name="AdvanceAgent"),
        id=context.id, sub_id="adv:0", context=context,
        system_prompt="Advance", prompt="Advance now",
        state=deepcopy(scenario.state), envs=["Apps"], max_steps=2,
        manifest_out=manifest_out,
    )
    assert summary == "Updated application status"
    assert len(manifest_out) == 1
    assert manifest_out[0]["claim"] == "application is submitted"
    assert manifest_out[0]["resolved"] == ['/Apps/applications/APP-1/status = "submitted"']

    # Checkpoint round-trip (both with advance_manifest and legacy checkpoint without it)
    rec = AdvanceRecord(target_phase_id="p1", seed_manifest=[{"claim": "seeded", "resolved": []}],
                        advance_manifest=manifest_out)
    loaded = _load_advance(asdict(rec))
    assert loaded.advance_manifest == manifest_out and loaded.seed_manifest == rec.seed_manifest
    legacy_data = {k: v for k, v in asdict(rec).items() if k not in {"seed_manifest", "advance_manifest"}}
    legacy = _load_advance(legacy_data)
    assert legacy.advance_manifest == [] and legacy.seed_manifest == []

    # _phase_manifest combines seed_manifest + advance_manifest for phase_1+
    context.scenarios[0].turns = [Turn(advance=loaded)]
    assert [m["claim"] for m in _phase_manifest(context)] == ["seeded", "application is submitted"]



@pytest.mark.asyncio
@pytest.mark.parametrize("error_type", [asyncio.CancelledError, KeyboardInterrupt, SystemExit, ValueError])
async def test_query_finalization_failure_preserves_primary_error_and_committed_turn(error_type):
    import logging
    from unittest.mock import AsyncMock

    generator = _generator([])
    generator.batch_folder = None
    generator.config.model_alias = lambda _name: "offline"
    generator.logger.logger = logging.getLogger(__name__)
    generator.dump_log = AsyncMock()
    scenario = _committed_scenario(generator.lifecycle_runtime)
    task = scenario.turns[0].best_task
    context = QueryGenContext(config=generator.config, id="interrupted", scenarios=[scenario])
    primary = error_type("construction stopped")
    generator.construct = AsyncMock(side_effect=primary)
    saved = []
    closed = []
    generator.context_manager.close_session = closed.append

    def fail_save(ctx, **fields):
        saved.append((list(ctx.turns), fields))
        raise OSError("checkpoint unavailable")

    generator._save_sample = fail_save
    with pytest.raises(error_type) as caught:
        await generator.gen(context=context)
    assert caught.value is primary
    generator.construct.assert_awaited_once()
    assert saved[0][0][0].best_task is task and context.turns[0].best_task is task
    assert type(primary).__name__ in saved[0][1]["error"]
    assert closed == [context.id]


@pytest.mark.asyncio
@pytest.mark.parametrize("cleanup", ["status", "logs", "summary", "session"])
async def test_scenario_cleanup_failure_never_replaces_primary_cancellation(tmp_path, monkeypatch, cleanup):
    import logging
    from unittest.mock import AsyncMock
    from src.gen import scen_gen

    generator = scen_gen.ScenGen.__new__(scen_gen.ScenGen)
    generator.batch_folder = tmp_path
    generator.config = SimpleNamespace(ecosystem_config_path=tmp_path / "ecosystems.json")
    generator.logger = SimpleNamespace(task_logs={}, logger=logging.getLogger(__name__))
    generator.query_gen = SimpleNamespace(
        dump_pending_logs=AsyncMock(), grade_gen=SimpleNamespace(dump_pending_logs=AsyncMock()))
    closed = []

    def close(identifier):
        closed.append(identifier)
        if cleanup == "session":
            raise OSError("close failed")

    generator.context_manager = SimpleNamespace(close_session=close)
    generator._validate_setup = lambda: None
    monkeypatch.setattr(scen_gen, "load_ecosystems", lambda _path: {})
    primary = asyncio.CancelledError("before Plan")
    generator._prepare_ecosystem = AsyncMock(side_effect=primary)
    generator.dump_pending_logs = AsyncMock(side_effect=OSError("dump failed") if cleanup == "logs" else None)
    if cleanup == "status":
        save = scen_gen.save_status

        def fail_terminal(*args, **fields):
            if fields["outcome"] == "interrupted":
                raise OSError("status failed")
            save(*args, **fields)

        monkeypatch.setattr(scen_gen, "save_status", fail_terminal)
    if cleanup == "summary":
        def fail_summary(*_args, **_kwargs):
            raise OSError("summary failed")
        generator._write_batch_summary = fail_summary
    with pytest.raises(asyncio.CancelledError) as caught:
        await generator.gen()
    assert caught.value is primary
    assert closed == [tmp_path.name]


@pytest.mark.asyncio
async def test_public_input_boundary_leaves_solver_work_and_business_state_untouched():
    from unittest.mock import AsyncMock
    from dataclasses import asdict
    from src.gen.query_gen.query import load_event

    generator = _generator([])
    scenario = _scenario()
    next_phase = scenario.phases[1]
    message = "The organizer now requests nine places, not six. Contact DeeAnne Avery; keep 20:45."
    next_phase.event.public_input = message
    next_phase.event.situation = "The new contact/headcount must be handled against actual current records."
    context = QueryGenContext(config=None, id="public-input", scenarios=[scenario])
    context.start_turn()
    untouched = deepcopy(scenario.state)
    generator._advance_world = AsyncMock(side_effect=AssertionError("A public request is not completed business work"))
    state, record = await generator._advance_after(context, next_phase, scenario.state, 0)
    assert state == generator.lifecycle_runtime.advance_clocks(untouched, record.effective_at)
    assert state["Apps"]["applications"] == untouched["Apps"]["applications"]
    assert state["Mail"]["messages"] == {}
    assert scenario.state == untouched and record.calls == []
    generator._advance_world.assert_not_called()
    assert load_event(asdict(next_phase.event)).public_input == message
    legacy = asdict(next_phase.event)
    legacy.pop("public_input")
    assert load_event(legacy).public_input == ""


@pytest.mark.asyncio
async def test_public_input_boundary_still_initializes_a_new_readable_environment():
    from unittest.mock import AsyncMock

    generator = _generator([])
    scenario = _scenario({"Apps": deepcopy(_state()["Apps"])})
    phase = scenario.phases[1]
    phase.event.public_input = "Please review the delivered source; no decision has been taken."
    context = QueryGenContext(config=None, id="public-input-seed", scenarios=[scenario])
    context.start_turn()
    async def seed(_context, envs, _phase, effective_at, **kwargs):
        assert envs == ["Mail"] and set(kwargs["existing_state"]) == {"Apps"}
        return {"Mail": {"current_time": effective_at, "messages": {}}}, {"manifest": []}
    generator.seed_environments = seed
    generator._advance_world = AsyncMock(side_effect=AssertionError("No author writes for public input"))
    state, record = await generator._advance_after(context, phase, scenario.state, 0)
    assert state["Apps"]["applications"]["APP-1"]["status"] == "submitted"
    assert state["Mail"]["messages"] == {} and record.seeded_envs == ["Mail"]
    assert record.seeded_state_sha256["Mail"] == _sha256_json(state["Mail"])
    generator._advance_world.assert_not_called()

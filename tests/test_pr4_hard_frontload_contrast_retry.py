"""Hard-mode defaults and authoring prompts; bounded retries use qualification's own evidence gate."""
import json
from importlib import import_module
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from scripts.gen import run_gen
from src.gen import Gen, GenContextManager
from src.gen.grade_gen import contrast, state
from src.gen.query_gen import QueryGenConfig
from src.gen.query_gen.query import Event, Phase, Scenario, Task
from src.gen.query_gen.run import QueryGenContext
from src.gen.query_gen.prompts import DESIGN_HARD_MODE_ADDENDUM, PROPOSE_HARD_MODE_ADDENDUM
from src.gen.scen_gen.prompts import PLAN_HARD_MODE_ADDENDUM, SEED_HARD_MODE_ADDENDUM
from test_gradegen_contrast_refinement import _context, _gen, _task
from test_gradegen_supported_variations import case, context as grade_context
from test_query_gen_construction import _bound_proposal, _design
from test_run_gen_artifacts import runner


def test_evolution_defaults_and_overrides():
    assert QueryGenConfig().max_task_evolve == 2
    assert QueryGenConfig(difficulty_tier="hard").max_task_evolve == 0
    assert QueryGenConfig(difficulty_tier="hard", max_task_evolve=1).max_task_evolve == 1
    for invalid in (-1, True):
        with pytest.raises(ValueError, match="non-negative integer"):
            QueryGenConfig(max_task_evolve=invalid)
    parser = run_gen.parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--max-task-evolve", "-1"])
    assert run_gen._query_evolve_override(parser.parse_args(["--max-task-evolve", "1"]), "hard") == {"max_task_evolve": 1}
    for tier, override, expected in [("hard", {"max_task_evolve": 0}, 0), ("standard", {}, 2)]:
        kwargs = run_gen._query_evolve_override(parser.parse_args([]), tier)
        assert kwargs == override
        config = Gen.load_config(QueryGenConfig, run_gen.CONFIG_FOLDER / "query_gen.yaml", difficulty_tier=tier, **kwargs)
        assert config.max_task_evolve == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("override,expected", [(None, 0), (1, 1)])
async def test_evolution_on_generation_and_resume(runner, monkeypatch, override, expected):
    runner.args.difficulty_tier, runner.args.max_task_evolve = "hard", override
    await run_gen.run_scengen(runner.args)
    scene, = runner.created
    assert scene.query_config.max_task_evolve == expected
    query = Mock(return_value=NS(gen=AsyncMock(return_value=NS(turns=[], outcome="succeeded", error=None))))
    monkeypatch.setattr(run_gen, "QueryGen", query)
    monkeypatch.setattr(run_gen, "load_query_sample", lambda _: {"environment_config_path": "registry.json"})
    runner.args.resume = [scene.folder]
    await run_gen.run_querygen(runner.args)
    assert query.call_args.args[0].max_task_evolve == expected


def test_qualification_considers_all_references_and_audit_trials():
    ctx = grade_context()
    ctx.audit_trials.append(case())
    assert state.uncovered_variations(ctx) == []
    ctx.trials.append(case("second_reference", provenance="reference"))
    assert state.uncovered_variations(ctx) == ["finish/recover"]


def test_hard_prompt_contracts():
    for prompt, fragments in [
        (PLAN_HARD_MODE_ADDENDUM, ("two environments", "five substantive writes", "single list-tool filter")),
        (SEED_HARD_MODE_ADDENDUM, ("filter-resistant look-alikes", "mixed", "cumulative totals",
                                   "8-14", "3-6", "compact JSON", "complete <seed>")),
        (DESIGN_HARD_MODE_ADDENDUM, ("cross-system write handoff", "two distinct write tools", "list filter")),
        (PROPOSE_HARD_MODE_ADDENDUM, ("raw internal keys", "without telegraphing", "cannot otherwise discover",
                                      "user-owned scope boundaries, tie-breakers, and selection criteria",
                                      "every required write target is uniquely derivable")),
    ]:
        assert all(fragment in prompt for fragment in fragments)


@pytest.mark.asyncio
@pytest.mark.parametrize("tier", [None, "standard", "hard"])
async def test_actual_propose_prompt(monkeypatch, tier):
    module = import_module("src.gen.query_gen.propose")
    context, task = NS(current_scenario=None), _task()
    config = NS(max_plan_calls=3)
    if tier:
        config.difficulty_tier = tier
    gen = NS(propose_agent=Mock(), config=config)
    monkeypatch.setattr(module, "render_context", lambda *_: "context")
    loop = AsyncMock(side_effect=RuntimeError("captured"))
    monkeypatch.setattr(module, "run_public_tool_loop", loop)
    with pytest.raises(RuntimeError, match="captured"):
        await module.propose.__wrapped__(gen, context, task, sub_id="test")
    original = module.PROPOSE_USER_PROMPT.format(context="context", design=module.render_design_brief(task.spec),
                                                  start_plan="", feedback="", max_plan_calls=3)
    original += '\n# Required Evidence Check IDs (fill every slot from public evidence)\n{"finish": {}}'
    assert loop.await_args.args[3] == original + (PROPOSE_HARD_MODE_ADDENDUM if tier == "hard" else "")


@pytest.mark.asyncio
async def test_fourth_binding_repair_reuses_exploration(monkeypatch):
    module = import_module("src.gen.query_gen.propose")
    context = QueryGenContext(config=None, id="repair", scenarios=[Scenario(
        start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))],
    )], assistant_tools=[{"function": {"name": "Env_mark"}}])
    context.start_turn()
    manager = GenContextManager()
    gen = NS(propose_agent=NS(name="Propose"), config=NS(max_plan_calls=3), context_manager=manager)
    task, attempts = Task(spec=_design()), []

    async def loop(gen, context, agent, prompt, *, sub_id, allow_tools=True, **kwargs):
        manager.remember_prompt_contract(context.id, sub_id, prompt)
        if attempts:
            assert "key must be one of its fields typed id" in manager.get_prompt(context.id, sub_id)
        attempts.append(allow_tools)
        packet = _bound_proposal()
        packet["evidence"]["finish"]["binding"]["answer_facts"] = [{
            "assertion": "done", "quote": "Mark Alice done", "fields": {"name": "id"},
            "key": "name" if len(attempts) == 5 else "unknown",
        }]
        trajectory = [{"role": "assistant", "tools": [{"name": "Env_mark"}]}] if allow_tools else []
        trajectory.append({"role": "assistant", "content": json.dumps(packet)})
        return trajectory, {}, "assistant_final", {}

    monkeypatch.setattr(module, "run_public_tool_loop", loop)
    monkeypatch.setattr(module, "_require_disposed_choices", lambda *_: None)
    proposal = await module.propose(gen, context, task, sub_id="proposal")
    assert proposal["evidence"]["finish"]["binding"]["answer_facts"][0]["key"] == "name"
    assert attempts == [True, False, False, False, False]
    assert task.construction["exploration"]["tool_calls"] == 1
    assert task.construction["_binding_retries_used"] == 4


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_negative,route_status", [
    (False, "rejected"), (True, "omitted"), (False, "covered"), (True, "undeclared"),
    (False, "still_missing"),
])
async def test_contrast_rounds(monkeypatch, missing_negative, route_status):
    gen, context, task = _gen(), _context(), _task()
    grade = grade_context(routes=[] if route_status == "undeclared" else None)
    task.construction["evidence"] = grade.evidence
    context.assistant_tools = [{"function": {"name": "env_correct"}}]
    gen.context_manager = GenContextManager()
    gen.agent_model_settings = Mock()
    reference = grade.trials[0]
    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *_: {"digest": "test"})
    monkeypatch.setattr(contrast.evidence, "reference_trial", lambda *_: reference)
    receipt = Mock(return_value=None)
    monkeypatch.setattr(contrast, "receipt_variation", receipt)
    parse = Mock(wraps=state.parse_edits)
    monkeypatch.setattr(contrast, "parse_edits", parse)
    ids, prompts = [], []
    negative = {"tool_calls": [], "reply": "Not finished"}
    route = {"claim": "Recover", "covers": ["finish/recover"], "reply": "Done",
             "tool_calls": [{"id": "correct", "tool": "env_correct", "arguments": {}}]}

    async def stage(agent, *, sub_id, build_prompt, **kwargs):
        ids.append(sub_id)
        prompts.append(build_prompt())
        retry = sub_id.endswith(":retry")
        near_misses = {"finish": negative} if retry == missing_negative else {}
        send_route = (route_status not in {"undeclared", "still_missing"} if retry
                      else route_status in {"covered", "rejected"})
        return {contrast.EDIT_TAG: {"near_misses": near_misses, "variations": [route] if send_route else []}}

    async def execute(*args, case_id, provenance, **kwargs):
        if provenance == "near_miss":
            return case(case_id, provenance=provenance, request_satisfied=False, judge_decision=False,
                        check_results={"finish": False}, final_state={"Env": {"done": False}}, trajectory=[])
        if route_status == "rejected" and case_id == "variation_1":
            raise ValueError("invalid draft id")
        return case(case_id)

    gen._run_stage = stage
    monkeypatch.setattr(contrast, "execute_contrast_case", execute)
    await contrast.build_contrast_cases(gen, context, task)
    receipt.assert_called_once()
    cases = task.construction["cases"]
    enum = prompts[0].split("# Frozen supported_variations IDs for covers\n")[1].split("\n\n")[0]
    if route_status == "undeclared":
        assert 'EMPTY' in enum and '"covers": []' in enum and "positive variations" in enum
    else:
        assert json.loads(enum) == ["finish/recover"]
    assert sum(c["provenance"] == "near_miss" for c in cases) == 1
    grade.trials.extend(cases)
    assert state.uncovered_variations(grade) == (["finish/recover"] if route_status == "still_missing" else [])
    if route_status == "covered":
        assert len(ids) == 1
        return
    assert ids == [ids[0], ids[0] + ":retry"]
    assert parse.call_args.kwargs["check_ids"] == (["finish"] if missing_negative else [])
    assert parse.call_args.kwargs["variations"] is (route_status != "undeclared")
    assert ("# Edits to redo" in prompts[-1]) == missing_negative
    assert ("and no variations" in prompts[-1]) == (route_status == "undeclared")
    if route_status != "undeclared":
        section = prompts[-1].split("# Missing declared supported variations")[1]
        target = json.JSONDecoder().raw_decode(section.lstrip())[0]["finish/recover"]
        assert target["sources"] == [{"kind": "tool", "tool": "env_correct"}]
        assert ("invalid draft id" if route_status == "rejected" else "No admitted alternative") in target["error"]
        if route_status != "still_missing":
            assert any(c["id"] == "variation_retry_1" for c in cases)


@pytest.mark.asyncio
async def test_contrast_recovers_complete_edits_before_broken_bare_json_tail(monkeypatch):
    gen, context, task = _gen(), _context(), _task()
    grade = grade_context(routes=[])
    task.construction["evidence"] = grade.evidence
    context.assistant_tools = [{"function": {"name": "env_correct"}}]
    gen.context_manager = GenContextManager()
    gen.agent_model_settings = Mock()
    monkeypatch.setattr(contrast.evidence, "input_identity", lambda *_: {"digest": "test"})
    monkeypatch.setattr(contrast.evidence, "reference_trial", lambda *_: grade.trials[0])
    monkeypatch.setattr(contrast, "receipt_variation", lambda *_args, **_kwargs: None)
    positive = {"claim": "First route", "reply": "Done", "tool_calls": [
        {"id": "correct", "tool": "env_correct", "arguments": {}}]}
    negative = {"reply": "Not finished", "tool_calls": []}
    prompts, executed = [], []

    async def stage(agent, *, build_prompt, **kwargs):
        prompts.append(build_prompt())
        if len(prompts) == 1:
            raw = json.dumps({"near_misses": {"finish": negative}, "variations": [positive]})[:-2] + ', {"bad": }'
            try:
                json.loads(raw)
            except json.JSONDecodeError as exc:
                raise AssertionError("Your edits packet must contain valid JSON") from exc
        return {contrast.EDIT_TAG: {"near_misses": {"finish": negative},
                                    "variations": [{**positive, "claim": "Second route"}]}}

    async def execute(*args, case_id, provenance, edit, **kwargs):
        executed.append(case_id)
        if provenance == "near_miss":
            return case(case_id, provenance=provenance, request_satisfied=False, judge_decision=False,
                        check_results={"finish": False}, trajectory=[])
        return case(case_id, final_state={"Env": {"drafts": {"alice": {"display": edit["claim"]}}}},
                    trajectory=[{"name": "env_correct", "arguments": {"display": edit["claim"]}}])

    gen._run_stage = stage
    monkeypatch.setattr(contrast, "execute_contrast_case", execute)
    await contrast.build_contrast_cases(gen, context, task)
    assert len(prompts) == 2 and "# Edits to redo" not in prompts[1]
    assert "First route" in prompts[1] and "# Failed positive edits" in prompts[1]
    assert executed == ["near_miss_finish", "variation_1", "variation_retry_1"]
    assert [c["id"] for c in task.construction["cases"]] == executed

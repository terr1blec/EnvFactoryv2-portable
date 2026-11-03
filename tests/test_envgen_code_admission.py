from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import asyncio

import litellm
import pytest

from src.gen.env_gen import EnvGen, EnvGenContext, EnvGenState
from src.tools.tool_validation import ToolValidationError
from src.utils.decorator import ModelOutputError, provider_failure_kind
import src.gen.env_gen as envgen_module


class _Manager:
    def __init__(self):
        self.registered = []
        self.unregistered = []

    def register_server(self, env, path):
        self.registered.append((env, path))
        return True

    def unregister_server(self, env):
        self.unregistered.append(env)


class _ContextManager:
    def __init__(self):
        self.prompts = {}
        self.retries = []

    def get_prompt_contract(self, *_args):
        return "original contract"

    def set_prompt(self, *_args):
        self.retries.append(_args)

    def get_prompt(self, *_args):
        return "original contract"

    def clear_prompt_contract(self, *_args):
        return None

    def close_session(self, *_args, **_kwargs):
        return None


@pytest.fixture(autouse=True)
def _no_checks(monkeypatch):
    monkeypatch.setattr(envgen_module, "run_checks", lambda *_args: [])


def _env(tmp_path):
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(
        temp_folder=Path(tmp_path), max_tools=20, output_max_retries=1,
    )
    env.tool_manager = _Manager()
    env.code_agent = SimpleNamespace(name="CodeAgent")
    env.context_manager = _ContextManager()
    env._route_code_revision = lambda *_args, **_kwargs: EnvGenState.Coding
    return env


def _context(folder="."):
    return SimpleNamespace(
        id="run", env_name="Example", code_path=Path(folder) / "Example_code.py", code="old", code_prev="", check_findings=[], check_bounces=0,
        sketch={}, guidelines=[], draft_guidelines="None", tool_calls={},
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
    )


@pytest.mark.parametrize("validation_error", [
    ToolValidationError(["default state is invalid"]), SyntaxError("default state is invalid"),
])
def test_code_validation_failure_enters_bounded_retry_and_preserves_candidate(monkeypatch, tmp_path, validation_error):
    env = _env(tmp_path)
    context = _context(tmp_path)
    context.code_prev = "last judged revision"
    calls = {"stage": 0, "validation": 0}

    async def stage(*_args, **_kwargs):
        calls["stage"] += 1
        (tmp_path / "Example_code.py").write_text(
            "bad candidate" if calls["stage"] == 1 else "fixed candidate",
            encoding="utf-8",
        )

    def validate(*_args, **_kwargs):
        calls["validation"] += 1
        if calls["validation"] == 1:
            raise validation_error

    env._run_stage = stage
    monkeypatch.setattr(envgen_module, "validate_env_file", validate)
    monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_: None)
    assert asyncio.run(env.code(context)) == EnvGenState.Judging
    assert calls == {"stage": 2, "validation": 2}
    assert context.code == "fixed candidate"
    assert context.code_prev == "last judged revision"
    assert len(env.tool_manager.registered) == 1
    assert env.context_manager.retries
    assert "default state is invalid" in env.context_manager.retries[0][-1]


def test_code_exhaustion_never_registers_or_judges_and_keeps_rejected_source(monkeypatch, tmp_path):
    env = _env(tmp_path)
    env.config.output_max_retries = 0
    context = _context(tmp_path)

    async def stage(*_args, **_kwargs):
        (tmp_path / "Example_code.py").write_text("rejected source", encoding="utf-8")

    env._run_stage = stage
    monkeypatch.setattr(
        envgen_module, "validate_env_file",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ToolValidationError(["bad schema"])),
    )
    with pytest.raises(ModelOutputError, match="Max output retries reached"):
        asyncio.run(env.code(context))
    assert context.code == "rejected source"
    assert env.tool_manager.registered == []


@pytest.mark.parametrize("writes_candidate", [False, True])
def test_code_conflict_stops_before_nudge_validation_or_retry(tmp_path, writes_candidate):
    env = _env(tmp_path)
    context = _context(tmp_path)
    env._run_agent = AsyncMock(side_effect=AssertionError("Conflict must not be nudged"))
    calls = []

    async def stage(*_args, **_kwargs):
        calls.append(1)
        if writes_candidate:
            context.code_path.write_text("unadmitted candidate")
        return {"contract_conflict": "Required analysis precedes the sample it must analyze."}

    env._run_stage = stage
    with pytest.raises(envgen_module.ContractConflictError, match="precedes the sample"):
        asyncio.run(env.code(context))
    assert calls == [1] and env.context_manager.retries == []
    assert env.tool_manager.registered == [] and context.code == "old"
    env._run_agent.assert_not_awaited()


@pytest.mark.parametrize("error", [
    ValueError("/counters/x is missing"),
    KeyError("generated hook assumed missing state"),
    TypeError("generated hook used the wrong shape"),
    AssertionError("generated hook assertion failed"),
])
def test_authoring_failure_unregisters_candidate_and_is_retryable(monkeypatch, tmp_path, error):
    env = _env(tmp_path)
    context = _context(tmp_path)
    calls = {"stage": 0}
    async def stage(*_args, **_kwargs):
        calls["stage"] += 1
        (tmp_path / "Example_code.py").write_text(f"candidate {calls['stage']}", encoding="utf-8")
    env._run_stage = stage
    monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        envgen_module, "validate_authoring_compatibility",
        lambda *_args: (_ for _ in ()).throw(error),
    )
    with pytest.raises(ModelOutputError, match="Authoring compatibility"):
        asyncio.run(env.code(context))
    assert len(env.tool_manager.registered) == 2
    assert env.tool_manager.unregistered == ["Example", "Example"]
    assert context.code == "candidate 2"


def test_infrastructure_validation_error_is_not_model_retryable(monkeypatch, tmp_path):
    env = _env(tmp_path)
    context = _context(tmp_path)
    calls = {"stage": 0}
    async def stage(*_args, **_kwargs):
        calls["stage"] += 1
        (tmp_path / "Example_code.py").write_text("candidate", encoding="utf-8")
    env._run_stage = stage
    monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("disk failure")))
    with pytest.raises(RuntimeError, match="disk failure"):
        asyncio.run(EnvGen.code(env, context))
    assert calls["stage"] == 1
    assert env.tool_manager.registered == []


def test_compatibility_preflight_allows_list_collections(monkeypatch):
    from src.tools.world_author import validate_authoring_compatibility
    state = {"Example": {"items": [{"id": "one"}], "counters": {"item": 0}}}
    policy = {"seed": ["/items"], "advance": [], "protected": [],
              "collections": {"/items": {"key": "id", "counter": "/counters/item"}}}
    class Manager:
        def default_world(self, _): return state["Example"]
        def canonicalize_config(self, _, value): return value
        def authoring_policy(self, _): return policy
        def validate_authoring(self, *_): return None
        def advance_state(self, _env, value, _time): return value
        def validate_state(self, *_): return None
    assert validate_authoring_compatibility(Manager(), "Example")["status"] == "compatible"


def test_ecosystem_build_cannot_publish_a_different_name(tmp_path):
    env = _env(tmp_path)
    env.config.expected_name = "Requested"
    env.draft_agent = SimpleNamespace(name="DraftAgent")
    context = _context(tmp_path)
    context.research_report = "Report"

    async def stage(*args, **kwargs):
        return {"sketch": {"name": "AlreadyAccepted"}}

    env._run_stage = stage
    with pytest.raises(AssertionError, match="exactly Requested"):
        asyncio.run(EnvGen.draft.__wrapped__(env, context))
    assert context.env_name == "Example"
    assert context.sketch == {}


def _nudging_env(tmp_path, nudge_writes):
    env = _env(tmp_path)
    env.code_agent = SimpleNamespace(name="CodeAgent")
    env.context_manager.get_session = lambda **_k: "session"
    env.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_a: None, warning=lambda *_a: None))
    env.config.max_sdk_turns = 3
    nudges = []

    async def run_agent(agent, *, input, session, context, max_turns):
        nudges.append(input)
        if nudge_writes:
            (tmp_path / "Example_code.py").write_text("edited", encoding="utf-8")

    async def log(**_kwargs):
        return {}

    async def stage(*_args, **_kwargs):
        pass # Prose only: the file from the last round is still there

    env._run_agent, env.log, env._run_stage = run_agent, log, stage
    return env, nudges


def test_code_conflict_reported_on_the_nudge_also_stops(tmp_path):
    env, nudges = _nudging_env(tmp_path, nudge_writes=False)
    context = _context(tmp_path)
    context.code_path.write_text(context.code)
    env._run_agent = AsyncMock(return_value=SimpleNamespace(
        final_output="<contract_conflict>The frozen handoff contradicts its prerequisite.</contract_conflict>",
    ))
    env.log = AsyncMock(return_value={"contract_conflict": "The frozen handoff contradicts its prerequisite."})
    with pytest.raises(envgen_module.ContractConflictError, match="frozen handoff"):
        asyncio.run(env.code(context))
    assert env._run_agent.await_count == 1 and env.context_manager.retries == []
    assert env.tool_manager.registered == []


@pytest.mark.parametrize("payload", ["", "...", {"reason": "Wrong output shape"}])
def test_malformed_conflict_remains_a_bounded_output_retry(tmp_path, payload):
    env = _env(tmp_path)
    context = _context(tmp_path)
    env._run_stage = AsyncMock(return_value={"contract_conflict": payload})
    with pytest.raises(ModelOutputError, match="must explain"):
        asyncio.run(env.code(context))
    assert env._run_stage.await_count == 2 and len(env.context_manager.retries) == 1
    assert env.tool_manager.registered == []


def test_a_reply_without_an_edit_gets_a_free_nudge_in_the_same_session(monkeypatch, tmp_path):
    env, nudges = _nudging_env(tmp_path, nudge_writes=True)
    context = _context(tmp_path)
    (tmp_path / "Example_code.py").write_text("old", encoding="utf-8")
    validated = []
    monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: validated.append(1))
    monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_a: None)
    assert asyncio.run(env.code(context)) == EnvGenState.Judging
    assert len(nudges) == 1 and validated == [1]
    assert context.code == "edited" and not env.context_manager.retries # No retry slot was spent


def test_an_unchanged_revision_after_the_nudge_goes_on_and_a_missing_file_is_retried(monkeypatch, tmp_path):
    env, nudges = _nudging_env(tmp_path, nudge_writes=False)
    context = _context(tmp_path)
    (tmp_path / "Example_code.py").write_text("old", encoding="utf-8")
    monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
    monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_a: None)
    assert asyncio.run(env.code(context)) == EnvGenState.Judging and len(nudges) == 1
    (tmp_path / "Example_code.py").unlink()
    with pytest.raises(ModelOutputError, match="write_code"):
        asyncio.run(env.code(context))
    assert len(nudges) == 3 # The retry is nudged again


def test_check_findings_route_to_revision_without_a_judge_round(monkeypatch, tmp_path):
    env = _env(tmp_path)
    context = _context(tmp_path)
    routed = []
    env._route_code_revision = lambda ctx, feedback, **kwargs: routed.append((feedback, kwargs)) or EnvGenState.Coding

    async def stage(*_args, **_kwargs):
        (tmp_path / "Example_code.py").write_text("new", encoding="utf-8")

    env._run_stage = stage
    env.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_a: None))
    monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
    monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_a: None)
    monkeypatch.setattr(envgen_module, "run_checks", lambda *_a: ["refused call changed /counter"])
    assert asyncio.run(env.code(context)) == EnvGenState.Coding
    assert routed == [("[Check] refused call changed /counter", {"judged": False})]


def test_repeated_check_findings_go_to_the_judge(monkeypatch, tmp_path):
    env = _env(tmp_path)
    context = _context(tmp_path)
    context.check_findings = ["refused call changed /counter"]
    env._route_code_revision = lambda *_a, **_k: pytest.fail("a repeated finding must not bounce again")

    async def stage(*_args, **_kwargs):
        (tmp_path / "Example_code.py").write_text("newer", encoding="utf-8")

    env._run_stage = stage
    env.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_a: None, warning=lambda *_a: None))
    monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
    monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_a: None)
    monkeypatch.setattr(envgen_module, "run_checks", lambda *_a: ["refused call changed /counter"])
    assert asyncio.run(env.code(context)) == EnvGenState.Judging



class _Mailbox:
    def __init__(self):
        self.prompts, self.closed, self.set = {}, [], []

    @staticmethod
    def _key(id, sub_id):
        return f"{id}:{sub_id}"

    def close_session(self, id, sub_id=None):
        self.closed.append(sub_id)
        self.prompts.pop(f"{id}:{sub_id}", None)

    def set_prompt(self, id, sub_id, prompt):
        self.set.append((sub_id, prompt))
        self.prompts[f"{id}:{sub_id}"] = [prompt]


def _loop_env(max_iterations):
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(max_iterations=max_iterations, mode=SimpleNamespace(name="Real"))
    env._replace_config = lambda **_k: env.config
    noop = lambda *_a, **_k: None
    env.logger = SimpleNamespace(logger=SimpleNamespace(info=noop, error=noop, warning=noop, exception=noop))
    env.context_manager = _Mailbox()
    env.research_agent = SimpleNamespace(name="ResearchAgent")
    env.draft_agent = SimpleNamespace(name="DraftAgent")
    env.code_agent = SimpleNamespace(name="CodeAgent")
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    return env


def test_the_last_written_revision_is_judged_when_the_budget_ends(tmp_path):
    env = _loop_env(2)
    stages = []

    async def research(ctx):
        stages.append("research"); return EnvGenState.Coding

    async def code(ctx):
        stages.append("code"); return EnvGenState.Judging

    async def judge(ctx):
        stages.append("judge"); return EnvGenState.Terminated

    async def terminate(ctx, success=False, **_kw):
        stages.append(("terminate", success))

    env.research, env.code, env.judge, env.terminate = research, code, judge, terminate
    assert asyncio.run(EnvGen.gen(env)) is not None
    assert stages == ["research", "code", "judge", ("terminate", True)]


def test_a_provider_failure_restarts_the_stage_once_with_its_pending_prompt(tmp_path):
    import litellm

    env = _loop_env(3)
    calls = []

    async def code(ctx):
        env.context_manager.prompts.pop(f"{ctx.id}:CodeAgent", None) # The first run consumes the mailbox
        calls.append(1)
        if len(calls) == 1:
            raise litellm.Timeout("slow", model="m", llm_provider="p")
        return EnvGenState.Terminated

    context = SimpleNamespace(id="x", code="")
    env.context_manager.prompts["x:CodeAgent"] = ["revise"]
    assert asyncio.run(env._enter(code, context, "CodeAgent")) == EnvGenState.Terminated
    assert len(calls) == 2 and env.context_manager.closed == ["CodeAgent"]
    assert env.context_manager.set == [("CodeAgent", "revise")]


def test_contract_errors_and_a_second_provider_failure_still_abort():
    import litellm

    env = _loop_env(3)
    context = SimpleNamespace(id="y", code="")

    async def contract(ctx):
        raise ModelOutputError("bad output")

    async def timeouts(ctx):
        raise litellm.Timeout("slow", model="m", llm_provider="p")

    with pytest.raises(ModelOutputError):
        asyncio.run(env._enter(contract, context, "CodeAgent"))
    assert env.context_manager.closed == []
    with pytest.raises(litellm.Timeout):
        asyncio.run(env._enter(timeouts, context, "CodeAgent"))
    assert env.context_manager.closed == ["CodeAgent"]


def test_check_bounces_do_not_spend_judge_iterations(tmp_path):
    env = _loop_env(4)
    stages = []

    async def research(ctx):
        stages.append("research"); return EnvGenState.Drafting

    async def draft(ctx):
        stages.append("draft"); return EnvGenState.Coding

    async def code(ctx):
        stages.append("code")
        if ctx.check_bounces < 2: # Two probe bounces, then a clean revision
            ctx.check_bounces += 1
            return EnvGenState.Coding
        return EnvGenState.Judging

    async def judge(ctx):
        stages.append("judge"); return EnvGenState.Terminated

    async def terminate(ctx, success=False, **_kw):
        stages.append(("terminate", success))

    env.research, env.draft, env.code, env.judge, env.terminate = research, draft, code, judge, terminate
    assert asyncio.run(EnvGen.gen(env)) is not None
    # research, draft, code and judge are 4 iterations; the two bounces are free
    assert stages == ["research", "draft", "code", "code", "code", "judge", ("terminate", True)]


def test_code_tools_write_where_envgen_reads(tmp_path):
    import json
    from agents.tool_context import ToolContext
    from src.gen.env_gen import EnvGenContext
    from src.utils.agent_tools import write_code
    context = EnvGenContext.__new__(EnvGenContext)
    context.config = SimpleNamespace(temp_folder=tmp_path)
    context.env_name, context.id, context.tool_calls = "Example", "abcdef1234", {}
    args = json.dumps({"code": "x = 1\n"})
    tool_context = ToolContext(context=context, tool_name="write_code", tool_call_id="1", tool_arguments=args)
    assert "saved" in asyncio.run(write_code.on_invoke_tool(tool_context, args))
    assert context.code_path.read_text(encoding="utf-8") == "x = 1\n"


def _draft(tmp_path, sketch, max_tools=20):
    env = _env(tmp_path)
    env.config.max_tools, env.config.max_guidelines, env.config.environment_guidance = max_tools, 3, None
    env.config.max_entities = 10
    env.draft_agent = SimpleNamespace(name="DraftAgent")
    context = _context(tmp_path)
    context.research_report = "Design a request system."

    async def stage(*_args, **_kwargs):
        return {"sketch": sketch, "guidelines": ["Request ownership remains intact across approval and cancellation."]}

    env._run_stage = stage
    asyncio.run(EnvGen.draft.__wrapped__(env, context))
    return context


def test_draft_rejects_a_refusal_body_the_host_would_read_as_a_success(tmp_path):
    def sketch(refusal):
        return {"name": "Example", "tools": [{"name": "get_item", "writes": False, "behavior": "Contrast: known item reads; unknown item refuses.", "outputs": [
            {"label": "success", "return": {"item_id": "i1"}}, {"label": "refusal", "return": refusal}]}]}

    with pytest.raises(AssertionError, match=r"get_item \['responseCode', 'responseMessage'\].*\"success\": false"):
        _draft(tmp_path, sketch({"responseCode": "99", "responseMessage": "x"}))
    assert _draft(tmp_path, sketch({"errorCode": "NOT_FOUND", "errorMessage": "x", "parameter": "id"})).env_name == "Example"
    assert _draft(tmp_path, sketch({"errorCode": "NOT_FOUND", "message": "x", "success": False})).env_name == "Example"
    assert _draft(tmp_path, sketch({"error": {"code": "not_found"}})).env_name == "Example"




@pytest.mark.parametrize("limit", [1, 4])
def test_judge_round_limit_stops_without_an_unjudgeable_extra_repair(limit):
    env = _loop_env(50)
    env.config.max_judge_rounds = limit
    context = EnvGenContext(config=env.config, id="budget", state=EnvGenState.Coding)
    calls = []

    async def code(ctx):
        calls.append("code")
        return EnvGenState.Judging

    async def judge(ctx):
        calls.append("judge")
        ctx.judge_round += 1
        return EnvGenState.Coding

    env.code, env.judge = code, judge
    asyncio.run(env._drive(context))
    assert calls == ["code", "judge"] * limit
    assert context.state != EnvGenState.Terminated


def test_last_judge_can_still_admit_at_the_round_limit():
    env = _loop_env(2)
    env.config.max_judge_rounds = 1
    context = EnvGenContext(config=env.config, id="budget", state=EnvGenState.Coding)

    async def code(ctx):
        return EnvGenState.Judging

    async def judge(ctx):
        ctx.judge_round += 1
        return EnvGenState.Terminated

    env.code, env.judge = code, judge
    asyncio.run(env._drive(context))
    assert context.state == EnvGenState.Terminated and context.judge_round == 1


def test_round_limit_never_runs_the_final_budget_fallback():
    env = _loop_env(0)
    env.config.max_judge_rounds = 4
    context = EnvGenContext(config=env.config, id="budget", state=EnvGenState.Judging, judge_round=4)
    env.judge = AsyncMock(side_effect=AssertionError("must not call a fifth judge"))
    asyncio.run(env._drive(context))
    env.judge.assert_not_called()


def test_round_limit_never_starts_a_draft_revision_that_cannot_be_audited():
    env = _loop_env(20)
    env.config.max_judge_rounds = 4
    context = EnvGenContext(config=env.config, id="budget", state=EnvGenState.Drafting,
                            judge_round=4, draft_feedback="Correct a stranded workflow.")
    env.draft = AsyncMock(side_effect=AssertionError("must not redraft after the final audit"))
    asyncio.run(env._drive(context))
    env.draft.assert_not_called()


def test_provider_retry_cannot_start_another_audit_past_the_limit():
    import litellm

    env = _loop_env(20)
    env.config.max_judge_rounds = 1
    context = EnvGenContext(config=env.config, id="retry", state=EnvGenState.Judging)
    attempts = []

    async def judge(ctx):
        if ctx.judge_round == env.config.max_judge_rounds:
            # _enter retries the same stage after a provider failure; exercise the real cap guard.
            return await EnvGen.judge(env, ctx)
        ctx.judge_round += 1
        attempts.append(ctx.judge_round)
        raise litellm.Timeout("transient", model="m", llm_provider="p")

    env.judge = judge
    asyncio.run(env._drive(context))
    assert attempts == [1] and context.state == EnvGenState.Judging


def test_round_limit_rejection_is_reported_separately_from_iteration_budget():
    env = _loop_env(50)
    env.config.max_judge_rounds = 1
    outcomes = []

    async def research(ctx):
        return EnvGenState.Judging

    async def judge(ctx):
        ctx.judge_round += 1
        return EnvGenState.Coding

    async def terminate(ctx, **kwargs):
        outcomes.append(kwargs)

    env.research, env.judge, env.terminate = research, judge, terminate
    assert asyncio.run(env.gen()) is None
    assert outcomes[0]["success"] is False and outcomes[0]["outcome"] == "judge_round_limit"


def test_research_and_draft_do_not_spend_the_code_and_judge_budget():
    env = _loop_env(1)
    stages = []

    def stage(name, after):
        async def run(ctx):
            stages.append(name)
            return after
        return run

    env.research, env.draft = stage("research", EnvGenState.Drafting), stage("draft", EnvGenState.Coding)
    env.code, env.judge = stage("code", EnvGenState.Judging), stage("judge", EnvGenState.Terminated)
    context = EnvGenContext(config=env.config, id="budget")
    asyncio.run(env._drive(context))
    assert stages == ["research", "draft", "code", "judge"] and context.state == EnvGenState.Terminated


def _rejection():
    return litellm.APIError(status_code=400, message='{"code":"4001","result":"unauthorized_access_rejected: "}',
                            llm_provider="deepseek", model="m")


def test_a_gateway_content_rejection_moves_research_offline_once_and_is_never_resent_elsewhere():
    assert provider_failure_kind(_rejection()) == "content"
    env = _loop_env(3)
    offline = []

    async def research(ctx):
        offline.append(ctx.offline_research)
        if not ctx.offline_research:
            raise _rejection()
        return EnvGenState.Drafting

    context = EnvGenContext(config=env.config, id="gateway")
    assert asyncio.run(env._enter(research, context, "ResearchAgent")) == EnvGenState.Drafting
    assert offline == [False, True]

    attempts = []

    async def code(ctx):
        attempts.append(1)
        raise _rejection()

    with pytest.raises(litellm.APIError):
        asyncio.run(env._enter(code, context, "CodeAgent"))
    assert len(attempts) == 1


def test_a_retry_drafts_from_the_earlier_report_and_reports_why_it_failed():
    env = _loop_env(1)
    stages = []

    async def draft(ctx):
        stages.append(("draft", ctx.research_report))
        ctx.sketch = {"name": "Permits"}
        return EnvGenState.Coding

    async def code(ctx):
        return EnvGenState.Coding # Never judged: the budget runs out

    async def terminate(ctx, success=False, **_kw):
        stages.append(("terminate", success))

    env.draft, env.code, env.terminate = draft, code, terminate
    assert asyncio.run(EnvGen.gen(env, research_report="saved report")) is None
    assert stages == [("draft", "saved report"), ("terminate", False)]
    assert env.research_report == "saved report" and "ended in state=code" in env.failure_reason


def test_a_report_that_never_yields_a_sketch_is_not_reused():
    env = _loop_env(1)

    async def draft(_context):
        raise ValueError("No valid sketch was produced")

    async def terminate(_context, **_kwargs):
        pass

    env.draft, env.terminate = draft, terminate
    assert asyncio.run(EnvGen.gen(env, research_report="prior research")) is None
    assert env.research_report == ""
    assert "No valid sketch" in env.failure_reason


def test_revision_only_content_rejection_preserves_the_provider_error():
    env = _loop_env(1)
    env.revision_only = True
    del env.research_agent
    rejection = litellm.APIError(
        status_code=400, message="unauthorized_access_rejected", llm_provider="deepseek", model="m",
    )
    calls = []

    async def code(_context):
        calls.append(1)
        raise rejection

    context = SimpleNamespace(id="revision", code="existing source")
    with pytest.raises(litellm.APIError) as caught:
        asyncio.run(env._enter(code, context, env.code_agent.name))
    assert caught.value is rejection
    assert len(calls) == 1


@pytest.mark.parametrize("actual", ["2026-07-20T14:00:00Z", "2026-07-20T16:00:00+02:00"])
def test_code_accepts_equivalent_default_instants(tmp_path, monkeypatch, actual):
    env, context = _env(tmp_path), _context(tmp_path)
    env.config.expected_initial_time = "2026-07-20T09:00:00-05:00"
    env.tool_manager.default_world = lambda _: {"current_time": actual}

    async def stage(*_args, **_kwargs):
        context.code_path.write_text("candidate")

    env._run_stage = stage
    monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
    monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_: None)
    monkeypatch.setattr(envgen_module, "run_checks", lambda *_: [])
    assert asyncio.run(env.code(context)) == EnvGenState.Judging
    assert env.tool_manager.unregistered == []



def test_code_repairs_a_mismatched_default_before_judge(tmp_path, monkeypatch):
    env, context = _env(tmp_path), _context(tmp_path)
    env.config.expected_initial_time = "2026-07-20T09:00:00-05:00"
    calls = []

    async def stage(*_args, **_kwargs):
        calls.append(1)
        context.code_path.write_text(f"candidate-{len(calls)}")

    env._run_stage = stage
    env.tool_manager.default_world = lambda _: {"current_time": "2025-01-01T00:00:00Z" if len(calls) == 1 else "2026-07-20T09:00:00-05:00"}
    monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
    monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_: None)
    monkeypatch.setattr(envgen_module, "run_checks", lambda *_: [])
    assert asyncio.run(env.code(context)) == EnvGenState.Judging
    assert len(calls) == 2 and env.tool_manager.unregistered == ["Example"]
    assert "align opening fixtures" in env.context_manager.retries[0][-1]



@pytest.mark.parametrize("actual", ["2025-01-01T00:00:00Z", "2026-07-20T14:00:00", None])
def test_an_unrepaired_or_naive_default_never_reaches_judge(tmp_path, monkeypatch, actual):
    env, context = _env(tmp_path), _context(tmp_path)
    env.config.expected_initial_time = "2026-07-20T09:00:00-05:00"
    env.config.output_max_retries = 0
    env.tool_manager.default_world = lambda _: {"current_time": actual}

    async def stage(*_args, **_kwargs):
        context.code_path.write_text("candidate")

    env._run_stage = stage
    monkeypatch.setattr(envgen_module, "validate_env_file", lambda *_a, **_k: None)
    monkeypatch.setattr(envgen_module, "validate_authoring_compatibility", lambda *_: None)
    with pytest.raises(ModelOutputError, match="Default current_time.*does not match"):
        asyncio.run(env.code(context))
    assert env.tool_manager.unregistered == ["Example"]

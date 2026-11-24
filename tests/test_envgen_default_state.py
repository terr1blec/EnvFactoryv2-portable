from types import SimpleNamespace
import asyncio
import hashlib
import json

from unittest.mock import AsyncMock

import litellm

from src.gen.env_gen import EnvGenContext
from src.utils.decorator import ModelOutputError, provider_failure_kind
from src.utils.parser import parse_structured_output
import pytest

from src.gen.env_gen import EnvGen, EnvGenState
from src.gen.env_gen.state import JudgeEvidenceError, Verdict, validate_judge_output
from src.tools.tool_manager import ToolManager
import src.gen.env_gen as envgen_module


from src.gen.env_gen import CRASH_GRACE_ROUNDS


@pytest.fixture(autouse=True)
def _no_replay_checks(monkeypatch):
    monkeypatch.setattr(envgen_module, "probe_judge_calls", lambda *_args: [])


class _FakeToolManager:
    def __init__(self, default_state):
        self.default_state = default_state
        self.clients = {}

    def close_client(self, client_id):
        return self.clients.pop(client_id, {})

    def get_or_create_client(self, client_id, config):
        state = config or self.default_state
        self.clients[client_id] = json.loads(json.dumps(state))
        return {}

    def filter_tools(self, _servers):
        return []


class _FakeContextManager:
    def __init__(self):
        self.prompts = {}
        self.closed = []

    def close_session(self, id, sub_id=None):
        self.closed.append((id, sub_id))

    def set_prompt(self, id, sub_id, new_prompt):
        self.prompts[(id, sub_id)] = new_prompt

    def get_prompt(self, id, sub_id):
        return self.prompts.pop((id, sub_id), None)

    def get_session(self, id, sub_id):
        return object()


def _env_with(manager):
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(environment_guidance=None)
    env.tool_manager = manager
    return env






def test_judge_routes_default_state_failure_to_code_agent():
    manager = _FakeToolManager({"bad": float("nan")})
    manager.filter_tools = lambda _servers: []
    env = _env_with(manager)
    env.template = SimpleNamespace(build_system=lambda _prompt, _tools: "judge prompt")
    env.code_agent = SimpleNamespace(name="CodeAgent")
    env.context_manager = _FakeContextManager()
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
        id="run-3",
        env_name="ExampleEnv",
        code="class ExampleEnv: pass",
        judge_round=0,
        code_prev="",
        sketch={},
        default_state={},
        judge_attempts=[],
        verdict=None,
        judge_prompt="",
        draft_guidelines="None",
    )

    state = asyncio.run(env.judge(context))

    assert state == EnvGenState.Coding
    assert context.code_prev == "" # An unjudged default-state failure keeps the last judged revision


def test_new_judge_round_preserves_prior_verdict_until_replacement_is_valid():
    env = _env_with(_FakeToolManager({"version": 2}))
    env.template = SimpleNamespace(build_system=lambda _prompt, _tools: "judge prompt")
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.context_manager = _FakeContextManager()

    async def judge_one(*_args, **_kwargs):
        raise RuntimeError("judge crashed")

    env._judge_one = judge_one
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
        id="run-stale",
        env_name="ExampleEnv",
        code="class ExampleEnv: pass",
        code_prev="old code",
        sketch={},
        guidelines=[],
        default_state={"version": 1},
        judge_attempts=[],
        verdict=Verdict(
            decision=True,
            trajectory=[{"role": "assistant", "content": "old verdict"}],
        ),
        judge_round=0,
        judge_prompt="",
        draft_guidelines="None",
    )

    with pytest.raises(RuntimeError, match="judge crashed"):
        asyncio.run(env.judge(context))

    assert context.judge_incomplete is True
    assert context.default_state == {"version": 1}
    assert context.verdict.decision
    assert context.verdict.trajectory == [
        {"role": "assistant", "content": "old verdict"}
    ]






def test_judge_validation_continues_in_the_same_session_and_world():
    class RetryToolManager:
        def __init__(self):
            self._clients = {}
            self.starts = []
            self.closed = []
            self.config_reads = 0

        def get_or_create_client(self, client_id, config):
            if client_id not in self._clients:
                state = json.loads(json.dumps(config))
                self.starts.append(json.loads(json.dumps(state)))
                self._clients[client_id] = {"state": state}
            return self._clients[client_id]

        def call_tool(self, client_id, name, _arguments):
            if name == "example_reject":
                return '{"error": "invalid input"}'
            self._clients[client_id]["state"]["count"] += 1
            return '{"ok": true}'

        def get_config(self, client_id):
            self.config_reads += 1
            client = self._clients.get(client_id)
            return json.loads(json.dumps(client["state"])) if client else {}

        def filter_tools(self, _servers):
            return [{"function": {"name": "example_mutate"}}]

        def close_client(self, client_id):
            client = self._clients.pop(client_id, None)
            if client is None:
                return {}
            state = client["state"]
            self.closed.append(json.loads(json.dumps(state)))
            return state

    class RetryContextManager:
        def __init__(self):
            self.prompts = {}
            self.sessions = []

        def get_prompt(self, id, sub_id):
            return self.prompts.pop((id, sub_id), None)

        def set_prompt(self, id, sub_id, new_prompt):
            self.prompts[(id, sub_id)] = new_prompt

        def get_session(self, **_kwargs):
            session = object()
            self.sessions.append(session)
            return session

    checks = [
        {
            "id": check_id,
            "decision": True,
            "evidence": f"evidence {check_id}",
        }
        for check_id in ("S1", "L1", "L2", "L3", "L4", "L5", "L6")
    ]
    outputs = [
        {
            "reasoning_content": "",
            "results": "[S1] PASS - legacy output cannot gate",
        },
        {
            "reasoning_content": "",
            "results": checks,
        },
    ]

    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(
        output_max_retries=1,
        max_interaction_steps=2,
        max_sdk_turns=1,
    )
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.tool_manager = RetryToolManager()
    env.context_manager = RetryContextManager()
    env.logger = SimpleNamespace(
        reset_run=lambda *_args, **_kwargs: None,
        flush_run=lambda *_args, **_kwargs: None,
    )
    inputs = []

    async def run_agent(*_args, **_kwargs):
        inputs.append(_kwargs["input"])
        return SimpleNamespace(final_output="")

    async def log(**_kwargs):
        return outputs.pop(0)

    tool_results = []

    def handle_output(_trajectory, _output, _reasoning, call_tool, shown_result=None):
        tool_results.append(call_tool(SimpleNamespace(name="example_mutate", arguments="{}")))
        tool_results.append(call_tool(SimpleNamespace(name="example_reject", arguments="{}")))
        return None, "assistant_final"

    env._run_agent = run_agent
    env.log = log
    env._handle_agent_output = handle_output
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
        id="retry-run",
        env_name="Example",
        code="class Example: pass",
        sketch={},
        draft_guidelines="None",
        guidelines=[],
        judge_attempts=[],
        verdict=None,
        code_prev="",
    )

    verdict = asyncio.run(
        env._judge_one(
            context,
            state={"count": 0},
            sub_id="JudgeAgent:r1",
            expected_tools=["example_mutate"],
        )
    )

    assert verdict.decision
    assert env.tool_manager.starts == [{"count": 0}]
    assert env.tool_manager.closed == [{"count": 2}]
    assert env.tool_manager.config_reads == 5
    assert len(env.context_manager.sessions) == 1
    assert len(context.judge_attempts) == 1
    assert context.judge_attempts[0]["accepted"]
    assert context.judge_attempts[0]["code_hash"]
    assert context.judge_attempts[0]["default_state_hash"]
    assert "# Environment" in inputs[0]
    assert "# Environment" not in inputs[1]
    assert "Continue this audit in the current world" in inputs[1]
    assert "return a complete correct <results> block" in inputs[1]
    assert any(
        step.get("role") == "user"
        and "Continue this audit in the current world" in step.get("content", "")
        for step in verdict.trajectory
    )
    # The agent sees raw tool results only; audit bookkeeping stays controller-side.
    assert tool_results == ['{"ok": true}', '{"error": "invalid input"}'] * 2


def test_controller_evidence_failure_becomes_a_routeable_verdict():
    class UnsafeToolManager:
        def __init__(self):
            self.state = {"count": 0}

        def get_or_create_client(self, _client_id, _config):
            return {}

        def get_config(self, _client_id):
            return dict(self.state)

        def call_tool(self, _client_id, _name, _arguments):
            self.state["count"] += 1
            return '{"error": "rejected after write"}'

        def close_client(self, _client_id):
            return dict(self.state)

    checks = [
        {
            "id": check_id,
            "decision": True,
            "evidence": f"claimed evidence for {check_id}",
        }
        for check_id in ("S1", "L1", "L2", "L3", "L4", "L5", "L6")
    ]
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(max_interaction_steps=1, max_sdk_turns=1)
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.tool_manager = UnsafeToolManager()
    env.context_manager = _FakeContextManager()
    env.logger = SimpleNamespace(
        reset_run=lambda *_args, **_kwargs: None,
        flush_run=lambda *_args, **_kwargs: None,
    )

    async def run_agent(*_args, **_kwargs):
        return SimpleNamespace(final_output="")

    async def log(**_kwargs):
        return {"reasoning_content": "", "results": checks}

    def handle_output(_trajectory, _output, _reasoning, call_tool, shown_result=None):
        call_tool(SimpleNamespace(name="example_mutate", arguments="{}"))
        return None, "assistant_final"

    env._run_agent = run_agent
    env.log = log
    env._handle_agent_output = handle_output
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
        id="controller-verdict",
        env_name="Example",
        code="class Example: pass",
        sketch={},
        draft_guidelines="None",
        guidelines=[],
        judge_attempts=[],
        verdict=None,
        code_prev="",
    )

    verdict = asyncio.run(
        env._judge_one(
            context,
            state={"count": 0},
            sub_id="JudgeAgent:r1",
            expected_tools=["example_mutate"],
        )
    )

    assert not verdict.decision
    assert verdict.incomplete and "L1" not in verdict.items
    assert verdict.items["L3"]["decision"] is False
    assert "Controller tool-ledger check" in verdict.items["L3"]["evidence"]
    assert "example_mutate" in verdict.feedback
    assert context.judge_attempts[0]["accepted"]


@pytest.mark.parametrize("model_failure", [False, True])
@pytest.mark.parametrize("interaction_steps", [0, 10])
def test_judge_omissions_are_reprompted_before_reaching_the_code(model_failure, interaction_steps):
    class NoCallToolManager:
        def get_or_create_client(self, _client_id, _config):
            return {}

        def close_client(self, _client_id):
            return {}

    checks = [
        {"id": check_id, "decision": True, "evidence": f"Fresh: claimed {check_id}"}
        for check_id in ("S1", "L1", "L2", "L3", "L4", "L5", "L6")
    ]
    if model_failure:
        checks[2] = {"id": "L2", "decision": False, "evidence": "dead end", "feedback": "fix the dead end"}
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(max_interaction_steps=interaction_steps, max_sdk_turns=1)
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.tool_manager = NoCallToolManager()
    env.context_manager = _FakeContextManager()
    env.logger = SimpleNamespace(
        reset_run=lambda *_args, **_kwargs: None,
        flush_run=lambda *_args, **_kwargs: None,
    )
    prompts, final_prompts = [], []

    async def run_agent(*_args, input, **_kwargs):
        prompts.append(input)
        return SimpleNamespace(final_output="")

    async def log(**_kwargs):
        return {"reasoning_content": "", "results": checks}

    async def finalize(_trajectory, _agent, prompt, **_kwargs):
        final_prompts.append(prompt)
        return {"results": checks}

    env._run_agent = run_agent
    env.log = log
    env._finalize = finalize
    env._handle_agent_output = lambda *_args, **_kwargs: (None, "assistant_final")
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
        id="omission", env_name="Example", code="class Example: pass", sketch={},
        draft_guidelines="None", guidelines=[], judge_attempts=[], verdict=None, code_prev="",
    )

    verdict = asyncio.run(
        env._judge_one(context, state={}, sub_id="JudgeAgent:r1", expected_tools=["example_read"])
    )

    assert len(prompts) == ((1 if model_failure else 3) if interaction_steps else 0)
    assert all("made no tool calls" in prompt for prompt in prompts[1:])
    assert not verdict.decision
    if model_failure:
        # The concrete failure is actionable; unassessed live claims are not Code defects.
        assert verdict.incomplete and set(verdict.items) == {"S1", "L2"}
        assert "[L2] fix the dead end" in verdict.feedback
        assert "Controller rejected" not in verdict.feedback
        assert len(final_prompts) == (0 if interaction_steps else 1)
        assert context.judge_attempts[-1]["accepted"] is True
    else:
        assert verdict.incomplete and not verdict.items and not verdict.check_findings
        assert "made no tool calls" in verdict.feedback and "No item is charged" in verdict.feedback
        assert "Revise the implementation" not in verdict.feedback
        assert len(final_prompts) == 2 and "do not call tools" in final_prompts[-1]
        assert context.judge_attempts[-1]["accepted"] is False


def test_exhausted_judge_without_results_is_an_incomplete_audit_not_an_abort():
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(output_max_retries=0, max_interaction_steps=0, max_sdk_turns=1)
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.tool_manager = _FakeToolManager({})
    env.context_manager = _FakeContextManager()
    env.logger = SimpleNamespace(
        reset_run=lambda *_a, **_k: None, flush_run=lambda *_a, **_k: None,
        logger=SimpleNamespace(warning=lambda *_a, **_k: None),
    )

    async def finalize(*_args, **_kwargs):
        return {"reasoning_content": ""} # No <results> block at all

    env._finalize = finalize
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
        id="incomplete", env_name="Example", code="class Example: pass", sketch={}, draft_guidelines="None",
        guidelines=[], judge_attempts=[], verdict=None, code_prev="",
    )
    verdict = asyncio.run(env._judge_one(context, state={}, sub_id="JudgeAgent:r1", expected_tools=[]))
    assert verdict.incomplete and not verdict.decision and not verdict.items
    assert "audit was incomplete" in verdict.feedback and "No item is charged" in verdict.feedback
    assert context.judge_attempts[-1]["accepted"] is False


def test_incomplete_judge_round_is_judged_again_and_keeps_the_last_real_verdict():
    env = _env_with(_FakeToolManager({"current_time": "2026-01-01T00:00:00Z"}))
    env.template = SimpleNamespace(build_system=lambda _prompt, _tools: "judge prompt")
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.context_manager = _FakeContextManager()
    env.logger = SimpleNamespace(logger=SimpleNamespace(warning=lambda *_a, **_k: None))
    env._route_code_revision = lambda *_a, **_k: pytest.fail("an incomplete audit must not bounce the coder")

    async def judge_one(*_args, **_kwargs):
        return Verdict(feedback="incomplete", incomplete=True)

    env._judge_one = judge_one
    previous = Verdict(decision=False, feedback="[L2] earlier")
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
        id="run-2", env_name="ExampleEnv", code="class ExampleEnv: pass", code_prev="", sketch={}, guidelines=[],
        default_state={}, judge_attempts=[], verdict=previous, judge_round=0, judge_prompt="", draft_guidelines="None",
    )
    assert asyncio.run(env.judge(context)) == EnvGenState.Judging
    assert context.verdict is previous


def _overflowing_judge(finalize):
    """A Judge that makes a read and refusal probe, then overflows on the next step."""
    class OneCallToolManager:
        def get_or_create_client(self, _client_id, _config):
            return {}

        def get_config(self, _client_id):
            return {"count": 0}

        def call_tool(self, _client_id, _name, _arguments):
            if json.loads(_arguments).get("limit", 0) < 0:
                return '{"error": "invalid limit"}'
            return '{"items": []}'

        def close_client(self, _client_id):
            return {}

    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(max_interaction_steps=10, max_sdk_turns=1)
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.tool_manager = OneCallToolManager()
    env.context_manager = _FakeContextManager()
    env.logger = SimpleNamespace(
        reset_run=lambda *_args, **_kwargs: None, flush_run=lambda *_args, **_kwargs: None,
        logger=SimpleNamespace(warning=lambda *_args, **_kwargs: None),
    )
    calls = []

    async def run_agent(*_args, **_kwargs):
        calls.append(1)
        if len(calls) > 1:
            raise envgen_module.ContextOverflowError("Context limit reached")
        return SimpleNamespace(final_output="")

    async def log(**_kwargs):
        return {"reasoning_content": ""}

    def handle_output(_trajectory, _output, _reasoning, call_tool, shown_result=None):
        call_tool(SimpleNamespace(name="example_list", arguments="{}"))
        call_tool(SimpleNamespace(name="example_list", arguments='{"limit":-1}'))
        return "continue", None

    env._run_agent, env.log, env._handle_agent_output, env._finalize = run_agent, log, handle_output, finalize
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
        id="overflow", env_name="Example", code="class Example: pass", sketch={}, draft_guidelines="None",
        guidelines=[], judge_attempts=[], verdict=None, code_prev="",
    )
    return env, context


def test_a_judge_that_overflows_finishes_from_its_ledger_on_a_fresh_session():
    seen = {}
    checks = [{"id": check_id, "decision": True, "evidence": f"Fresh: example_list showed {check_id}"}
              for check_id in ("S1", "L1", "L2", "L3", "L4", "L5", "L6")]

    async def finalize(_trajectory, _agent, prompt, *, session, sub_id, **_kwargs):
        seen.update(prompt=prompt, sub_id=sub_id)
        return {"reasoning_content": "", "results": checks}

    env, context = _overflowing_judge(finalize)
    verdict = asyncio.run(env._judge_one(context, state={"count": 0}, sub_id="JudgeAgent:r1", expected_tools=["example_list"]))

    assert not verdict.incomplete and verdict.items
    assert '"tool": "example_list"' in seen["prompt"]
    assert ("overflow", "JudgeAgent:r1:final") in env.context_manager.closed


@pytest.mark.parametrize("waivers", [
    {"probe finding": "The observed call and source show this precondition is invalid."},
    {},
    {"probe finding": " "},
    {"unknown finding": "A reason cannot waive an unshown finding."},
    {"probe finding": True},
    [],
    {envgen_module.STATE_ROUND_TRIP_PREFIX + " invalid state": "Cannot waive a schema failure."},
])
def test_judge_validates_per_finding_waivers_with_existing_format_budget(waivers):
    checks = [{"id": check_id, "decision": True, "evidence": "Fresh: observed read and refusal"}
              for check_id in ("S1", "L1", "L2", "L3", "L4", "L5", "L6")]
    calls = []

    async def finalize(*_args, **_kwargs):
        calls.append(1)
        return parse_structured_output(
            "<results>" + json.dumps(checks) + "</results>"
            "<check_waivers>" + json.dumps(waivers) + "</check_waivers>"
        )

    env, context = _overflowing_judge(finalize)
    context.check_findings = ["probe finding", envgen_module.STATE_ROUND_TRIP_PREFIX + " invalid state"]
    verdict = asyncio.run(env._judge_one(context, state={"count": 0}, sub_id="JudgeAgent:r1",
                                         expected_tools=["example_list"]))
    valid = isinstance(waivers, dict) and (not waivers or waivers == {
        "probe finding": "The observed call and source show this precondition is invalid."})
    if valid:
        assert verdict.check_waivers == waivers and not verdict.incomplete
        assert len(calls) == 1
    else:
        assert verdict.incomplete and verdict.check_waivers == {}
        assert len(calls) == envgen_module.EVIDENCE_RETRIES + 1
        assert "check_waivers" in context.judge_attempts[-1]["error"]
    prompt = verdict.trajectory[0]["content"]
    assert "Unresolved Deterministic Findings" in prompt and "probe finding" in prompt
    assert "<check_waivers>" in prompt and "EXACT finding string" in prompt


def test_invalid_judge_evidence_cannot_commit_an_otherwise_valid_waiver():
    checks = [{"id": check_id, "decision": True, "evidence": "Fresh: observed read and refusal"}
              for check_id in ("S1", "L1", "L2", "L3", "L4", "L5", "L6")]

    async def finalize(*_args, **_kwargs):
        return {"results": checks, "check_waivers": {"probe finding": "Source disproves the probe."}}

    env, context = _overflowing_judge(finalize)
    context.check_findings = ["probe finding"]
    verdict = asyncio.run(env._judge_one(context, state={"count": 0}, sub_id="JudgeAgent:r1",
                                         expected_tools=["example_list", "example_uncalled"]))
    assert verdict.incomplete and not verdict.check_waivers


def test_a_judge_whose_final_answer_also_overflows_is_incomplete_not_an_abort():
    async def finalize(*_args, **_kwargs):
        raise envgen_module.ContextOverflowError("Context limit reached")

    env, context = _overflowing_judge(finalize)
    verdict = asyncio.run(env._judge_one(context, state={"count": 0}, sub_id="JudgeAgent:r1", expected_tools=["example_list"]))

    assert verdict.incomplete and "out of steps or context" in verdict.feedback
    assert context.judge_attempts[-1]["accepted"] is False


def test_the_ledger_digest_preserves_full_results_and_refuses_omissions():
    ledger = [{"tool_name": f"t{i}", "arguments": "{}", "outcome": "success", "result": "x" * 1000,
               "before_state_hash": "before", "after_state_hash": "after"} for i in range(20)]
    digest = envgen_module._ledger_digest(ledger, 30000)
    rows = [json.loads(line) for line in digest.splitlines()]
    assert [row["tool"] for row in rows] == [f"t{i}" for i in range(20)]
    assert all(row["result"] == "x" * 1000 and row["before_state_hash"] == "before" for row in rows)
    with pytest.raises(ValueError, match="omitted calls or truncated results"):
        envgen_module._ledger_digest(ledger, 300)


def test_overflow_without_room_for_complete_evidence_cannot_publish(monkeypatch):
    async def finalize(*_args, **_kwargs):
        pytest.fail("An excerpt-only audit cannot be finalized as complete")

    env, context = _overflowing_judge(finalize)
    monkeypatch.setattr(envgen_module, "LEDGER_DIGEST_CHARS", 10)
    verdict = asyncio.run(env._judge_one(context, state={"count": 0}, sub_id="JudgeAgent:r1",
                                        expected_tools=["example_list"]))
    assert verdict.incomplete and not verdict.decision and not verdict.items
    assert "complete Judge tool ledger" in verdict.feedback
    assert len(verdict.tool_ledger) == 2
    assert context.judge_attempts[-1]["accepted"] is False
    assert (context.id, "JudgeAgent:r1:final") in env.context_manager.closed


def _l1():
    return {"results": [{"id": "L1", "decision": True, "evidence": "Reused: old_tool works"}]}


def test_a_previous_l1_pass_cannot_cover_an_untested_added_tool():
    with pytest.raises(JudgeEvidenceError, match="added_tool"):
        validate_judge_output(
            _l1(), ["L1"], expected_tool_names=["old_tool", "added_tool"],
            prior_passed_ids={"L1"}, prior_successful_tool_names={"old_tool"},
        )


def test_new_tool_success_completes_reused_l1_coverage():
    _, passed, _ = validate_judge_output(
        _l1(), ["L1"], expected_tool_names=["old_tool", "added_tool"],
        prior_passed_ids={"L1"}, prior_successful_tool_names={"old_tool"},
        tool_ledger=[{"tool_name": "added_tool", "outcome": "success"}],
    )
    assert passed


def test_failed_previous_l1_cannot_lend_successful_tools_to_the_next_audit():
    with pytest.raises(JudgeEvidenceError, match="old_tool"):
        validate_judge_output(
            _l1(), ["L1"], expected_tool_names=["old_tool", "added_tool"],
            prior_successful_tool_names={"old_tool"},
            tool_ledger=[{"tool_name": "added_tool", "outcome": "success"}],
        )


def test_a_control_call_is_never_evidence_for_an_item():
    results = [{"id": "L5", "decision": True, "evidence": "refused"}]
    ledger = [{"tool_name": "advance_time", "arguments": {}, "outcome": "rejected",
               "before_state_hash": "a", "after_state_hash": "a"}]
    with pytest.raises(JudgeEvidenceError, match="L5"):
        validate_judge_output({"results": results}, ["L5"], tool_ledger=ledger)


def _rejudge_evidence(outputs, calls, *, contracts=(), failed=(), duplicate_noop=False, duplicate_result=None,
                      baseline=None, candidate=None, same_world=True):
    """Rejudge a repaired source using explicit old evidence and scripted live calls."""
    class Manager:
        def __init__(self):
            self.state = None

        def get_or_create_client(self, _client, state):
            if self.state is None:
                self.state = json.loads(json.dumps(state))

        def get_config(self, *_):
            return json.loads(json.dumps(self.state or {"count": 0}))

        def call_tool(self, _client, name, _arguments):
            if name == "example_import":
                payload = json.loads(_arguments)
                rows = self.state.setdefault("rows", {})
                if payload["id"] in rows:
                    if duplicate_result is not None:
                        return duplicate_result
                    return '{"duplicate":true}' if duplicate_noop else '{"error":{"code":"DUPLICATE"}}'
                rows[payload["id"]] = payload
            if name == "example_read":
                return json.dumps({"id": json.loads(_arguments).get("id", "fresh")})
            return '{"error":"invalid input"}' if name == "example_reject" else '{"id":"fresh"}'

        def filter_tools(self, _names):
            return [{"function": {"name": "example_import", "parameters": {
                "properties": {"id": {"type": "string"}}, "required": ["id"]}}}]

        def close_client(self, *_):
            pass

    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(max_interaction_steps=len(outputs), max_sdk_turns=1,
                                 handoff_contracts=contracts)
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.tool_manager, env.context_manager = Manager(), _FakeContextManager()
    env.logger = SimpleNamespace(reset_run=lambda *_a, **_k: None, flush_run=lambda *_a, **_k: None,
                                 logger=SimpleNamespace(warning=lambda *_a, **_k: None))
    seen, step = [], 0

    async def run_agent(*_args, input, **_kwargs):
        seen.append(input)
        return SimpleNamespace(final_output="")

    async def log(**_kwargs):
        return {"reasoning_content": "", "results": outputs[min(step, len(outputs) - 1)]}

    def handle(_trajectory, _output, _reasoning, call_tool, **_kwargs):
        nonlocal step
        for call in calls[step]:
            name, arguments = (call, "{}") if isinstance(call, str) else call
            call_tool(SimpleNamespace(name=name, arguments=arguments))
        step += 1
        return None, "final"

    async def finalize(*_a, **_k):
        return {"results": outputs[-1]}

    env._run_agent, env.log, env._handle_agent_output, env._finalize = run_agent, log, handle, finalize
    prior = {i: {"id": i, "decision": True, "evidence": f"Observed: prior {i}"}
             for i in ("S1", "L1", "L2", "L3", "L4", "L5", "L6")}
    for item_id in failed:
        prior[item_id].update(decision=False, feedback="Repair the earlier defect")
    context = SimpleNamespace(id="rejudge", env_name="Example", code=candidate or "repaired source", code_prev=baseline or "old source",
        sketch={}, guidelines=[], draft_guidelines="None", judge_attempts=[],
        verdict=Verdict(decision=not failed, items=prior, successful_tool_names={"example_read", "example_export"},
                        code_hash=envgen_module.sha256_text(baseline or "old source"),
                        default_state_hash=envgen_module.sha256_json({"count": 0}, strict=True) if same_world else "old-world"))
    verdict = asyncio.run(env._judge_one(context, state={"count": 0}, sub_id="JudgeAgent:r2",
                                        expected_tools=["example_read", "example_export"]))
    return verdict, seen, context


def _reused_results():
    return [{"id": i, "decision": True, "evidence": f"Reused: previous {i}; source/diff leaves it unchanged"}
            for i in ("S1", "L1", "L2", "L3", "L4", "L5", "L6")]


def test_omitted_rejudge_items_do_not_inherit_a_pass():
    verdict, _, context = _rejudge_evidence([[_reused_results()[0]]], [[]])
    assert verdict.incomplete and not verdict.decision and not verdict.items
    assert "Missing required results" in verdict.feedback
    assert context.judge_attempts[-1]["accepted"] is False


@pytest.mark.parametrize(("item", "error"), [("L3", "rejected or no-op probe"), ("L5", "rejected invalid-input")])
def test_retested_pass_does_not_inherit_an_old_evidence_exemption(item, error):
    results = _reused_results()
    next(row for row in results if row["id"] == item)["evidence"] = f"Fresh: retested {item}"
    verdict, seen, _ = _rejudge_evidence([results, results], [["example_read"], ["example_reject"]])
    assert verdict.decision and not verdict.incomplete
    assert len(seen) == 2 and error in seen[1]


def test_rejudge_explicitly_reused_items_need_no_duplicate_calls():
    verdict, seen, _ = _rejudge_evidence([_reused_results()], [[]])
    assert verdict.decision and len(seen) == 1 and verdict.tool_ledger == []


def test_a_previous_failure_cannot_be_relabelled_as_reused_pass():
    verdict, _, _ = _rejudge_evidence([_reused_results()], [[]], failed=("L2",))
    assert verdict.incomplete and "Only a previous PASS" in verdict.feedback


def test_rejudge_requires_fresh_producing_call_despite_reused_tool_coverage():
    contract = {"producer": "Example", "recipient": "Peer", "produce_tool": "export",
                "receive_tool": "import", "payload_path": [], "payload": {"id": "fresh"}}
    verdict, seen, _ = _rejudge_evidence([_reused_results(), _reused_results()],
        [["example_read"], ["example_export"]], contracts=(contract,))
    assert verdict.decision and len(seen) == 2
    assert "exercise these operations" in seen[0] and "export" in seen[0]
    assert "fresh successful producing call" in seen[1] and "example_export" in seen[1]
    assert verdict.tool_ledger[-1]["tool_name"] == "example_export"


def test_missing_current_producing_evidence_is_incomplete_not_an_implementation_failure():
    contract = {"producer": "Example", "recipient": "Peer", "produce_tool": "export",
                "receive_tool": "import", "payload_path": [], "payload": {"id": "fresh"}}
    verdict, _, context = _rejudge_evidence([_reused_results()], [["example_read"]], contracts=(contract,))
    assert verdict.incomplete and not verdict.items
    assert "fresh successful producing call" in verdict.feedback
    assert context.judge_attempts[-1]["accepted"] is False


def test_repeated_pass_without_handoff_evidence_has_a_bounded_correction_budget():
    contract = {"producer": "Example", "recipient": "Peer", "produce_tool": "export",
                "receive_tool": "import", "payload_path": [], "payload": {"id": "fresh"}}
    verdict, seen, _ = _rejudge_evidence([_reused_results() for _ in range(20)],
        [["example_read"] for _ in range(20)], contracts=(contract,))
    assert verdict.incomplete and not verdict.decision and not verdict.items
    assert len(seen) == envgen_module.EVIDENCE_RETRIES + 1
    assert "fresh successful producing call" in verdict.feedback


def test_rejudge_requires_fresh_receipt_and_public_readback_before_pass():
    contract = {"producer": "Peer", "recipient": "Example", "produce_tool": "export",
                "receive_tool": "import", "payload": {"id": "fresh"}}
    verdict, seen, _ = _rejudge_evidence([_reused_results(), _reused_results()],
        [[("example_import", '{"id":"fresh"}')],
         [("example_read", '{"id":"fresh"}'), ("example_import", '{"id":"fresh"}')]],
        contracts=(contract,))
    assert verdict.decision and len(seen) == 2
    assert "receipt tool_ledger[0]" in seen[1] and "public lookup" in seen[1]
    assert "THIS audit remains valid" in seen[1]
    assert "duplicate refusal" not in seen[1] # The controller already supplied it.
    assert verdict.tool_ledger[-1]["tool_name"] == "example_import"
    assert verdict.tool_ledger[-1]["outcome"] == "rejected"


def test_receipt_and_a_mismatching_public_lookup_do_not_supply_handoff_evidence():
    contract = {"producer": "Peer", "recipient": "Example", "produce_tool": "export",
                "receive_tool": "import", "payload": {"id": "fresh"}}
    verdict, _, _ = _rejudge_evidence([_reused_results()],
        [[("example_import", '{"id":"fresh"}'), ("example_read", '{"id":"other"}'),
          ("example_import", '{"id":"fresh"}')]],
        contracts=(contract,))
    assert verdict.incomplete and "public lookup" in verdict.feedback


def test_generic_public_read_arguments_do_not_prevent_a_complete_receipt_witness():
    contract = {"producer": "Peer", "recipient": "Example", "produce_tool": "export",
                "receive_tool": "import", "payload": {"id": "fresh"}}
    verdict, _, _ = _rejudge_evidence([_reused_results()],
        [[("example_import", '{"id":"fresh"}'),
          ("example_read", '{"record_type":"example","business_id":"fresh"}'),
          ("example_import", '{"id":"fresh"}')]], contracts=(contract,))
    assert verdict.decision and not verdict.incomplete


@pytest.mark.parametrize("missing_invalid_input_probe", [False, True])
def test_successful_noop_duplicate_is_an_observed_code_defect_without_evidence_retries(missing_invalid_input_probe):
    contract = {"producer": "Peer", "recipient": "Example", "produce_tool": "export",
                "receive_tool": "import", "payload": {"id": "fresh"}}
    results = _reused_results()
    if missing_invalid_input_probe:
        next(row for row in results if row["id"] == "L5")["evidence"] = "Fresh: checked invalid inputs"
    verdict, seen, _ = _rejudge_evidence([results],
        [[("example_import", '{"id":"fresh"}'), ("example_read", '{"id":"fresh"}'),
          ("example_import", '{"id":"fresh"}')]], contracts=(contract,), duplicate_noop=True)
    assert verdict.incomplete is missing_invalid_input_probe and not verdict.decision and len(seen) == 1
    assert verdict.items["S1"].get("target") is None
    assert "tool_ledger[0]" in verdict.feedback and "tool_ledger[1]" in verdict.feedback
    assert '{"duplicate":true}' in verdict.feedback and "native duplicate refusal" in verdict.feedback


def test_handoff_violation_preserves_another_failure_and_existing_negative_s1_evidence():
    contract = {"producer": "Peer", "recipient": "Example", "produce_tool": "export",
                "receive_tool": "import", "payload": {"id": "fresh"}}
    results = _reused_results()
    for row in results:
        if row["id"] in {"S1", "L2"}:
            row.update(decision=False, evidence=f"Observed existing {row['id']} defect", feedback=f"Repair {row['id']}")
    verdict, seen, _ = _rejudge_evidence([results],
        [[("example_import", '{"id":"fresh"}'), ("example_read", '{"id":"fresh"}'),
          ("example_import", '{"id":"fresh"}')]], contracts=(contract,), duplicate_noop=True)
    assert not verdict.incomplete and not verdict.decision and len(seen) == 1
    assert verdict.items["L2"] == results[2]
    assert verdict.items["S1"].get("target") is None
    assert "Observed existing S1 defect" in verdict.items["S1"]["evidence"]
    assert "Repair S1" in verdict.feedback and "Repair L2" in verdict.feedback


def test_many_large_duplicate_results_keep_feedback_bounded_and_the_full_ledger():
    contract = {"producer": "Peer", "recipient": "Example", "produce_tool": "export",
                "receive_tool": "import", "payload": {"id": "fresh"}}
    large = json.dumps({"duplicate": True, "retained_wire": "x" * (20 * envgen_module.REASON_CHARS)})
    duplicate = ("example_import", '{"id":"fresh"}')
    verdict, seen, _ = _rejudge_evidence([_reused_results()],
        [[duplicate, ("example_read", '{"id":"fresh"}'), *([duplicate] * 30)]],
        contracts=(contract,), duplicate_result=large)
    assert not verdict.incomplete and not verdict.decision and len(seen) == 1
    assert verdict.items["S1"].get("target") is None
    assert "31 exact-repeat violation(s)" in verdict.feedback
    assert len(verdict.feedback) < envgen_module.REASON_CHARS + 700
    assert len(verdict.items["S1"]["evidence"]) < envgen_module.REASON_CHARS + 700
    assert len(verdict.tool_ledger) == 33 and verdict.tool_ledger[-1]["result"] == large
    _, violations = envgen_module.scan_handoff_receipts(verdict.tool_ledger, "example_import", {"id"}, {})
    assert len(violations) == 31 and all(row["result"] == large for row in violations)


def test_ordinary_idempotent_calls_without_a_receiver_contract_are_unaffected():
    verdict, seen, _ = _rejudge_evidence([_reused_results()],
        [[("example_import", '{"id":"fresh"}'), ("example_read", '{"id":"fresh"}'),
          ("example_import", '{"id":"fresh"}')]], duplicate_noop=True)
    assert verdict.decision and not verdict.incomplete and len(seen) == 1


def test_controller_supplies_duplicate_evidence_without_an_extra_model_call():
    contract = {"producer": "Peer", "recipient": "Example", "produce_tool": "export",
                "receive_tool": "import", "payload": {"id": "fresh"}}
    verdict, _, _ = _rejudge_evidence([_reused_results()],
        [[("example_import", '{"id":"fresh"}'), ("example_read", '{"id":"fresh"}')]], contracts=(contract,))
    assert verdict.decision and not verdict.incomplete
    assert [row["outcome"] for row in verdict.tool_ledger] == ["success", "rejected", "success"]
    assert verdict.tool_ledger[1]["duplicate_probe"] is True
    assert verdict.tool_ledger[0]["arguments"] == verdict.tool_ledger[1]["arguments"]


def test_batched_receipts_each_get_a_duplicate_probe_before_the_next_write():
    contract = {"producer": "Peer", "recipient": "Example", "produce_tool": "export",
                "receive_tool": "import", "payload": {"id": "fresh"}}
    verdict, seen, _ = _rejudge_evidence([_reused_results()], [[
        ("example_import", '{"id":"A"}'), ("example_import", '{"id":"B"}'),
        ("example_read", '{"id":"A"}'), ("example_read", '{"id":"B"}'),
    ]], contracts=(contract, contract))
    assert verdict.decision and len(seen) == 1
    witnesses, violations = envgen_module.scan_handoff_receipts(verdict.tool_ledger, "example_import", {"id"}, {})
    assert not violations and [(w["receipt"], w["duplicate"]) for w in witnesses] == [(0, 1), (2, 3)]
    assert sum(bool(row.get("duplicate_probe")) for row in verdict.tool_ledger) == 2


_MIXED_SOURCE = '''class Example:
    def __init__(self, config):
        self.config = config
    @tool
    def read(self):
        return {"id": "read"}
    @tool
    def export(self):
        return {"id": "before"}
'''


def test_mixed_l1_reuses_unchanged_tools_but_freshly_exercises_the_changed_tool():
    results = _reused_results()
    results[1]["evidence"] = "Fresh+Reused: export succeeded now; unchanged read coverage reviewed from the prior audit."
    verdict, seen, _ = _rejudge_evidence([results], [["example_export"]], baseline=_MIXED_SOURCE,
                                        candidate=_MIXED_SOURCE.replace('"before"', '"after"'))
    assert verdict.decision and not verdict.incomplete and len(seen) == 1
    assert "example_read" in seen[0] and "L1 Mixed Reuse" in seen[0]
    assert [row["tool_name"] for row in verdict.tool_ledger] == ["example_export"]


@pytest.mark.parametrize("calls,same_world,failed", [([], True, ()), (["example_read"], True, ()),
                                                    (["example_export"], False, ()), (["example_export"], True, ("L1",))])
def test_mixed_l1_cannot_reuse_a_changed_tool_world_or_failed_baseline(calls, same_world, failed):
    results = _reused_results()
    results[1]["evidence"] = "Fresh+Reused: changed export checked; old read reviewed."
    verdict, _, _ = _rejudge_evidence([results], [calls], baseline=_MIXED_SOURCE,
                                    candidate=_MIXED_SOURCE.replace('"before"', '"after"'),
                                    same_world=same_world, failed=failed)
    assert verdict.incomplete and not verdict.decision


@pytest.mark.parametrize("item", ["L3", "L5"])
def test_mixed_other_items_still_need_their_current_audit_probe(item):
    results = _reused_results()
    next(row for row in results if row["id"] == item)["evidence"] = f"Fresh+Reused: claimed {item}"
    verdict, _, _ = _rejudge_evidence([results], [["example_read"]])
    assert verdict.incomplete and not verdict.decision


def _producer_batch_judge(result, *, native, contracts):
    """A producer batch returns control, then a second request supplies the full verdict."""
    class Manager(_FakeToolManager):
        def __init__(self):
            super().__init__({"count": 0})
            self.calls = []
            self.result = result

        def get_or_create_client(self, client_id, config):
            if client_id not in self.clients:
                super().get_or_create_client(client_id, config)

        def get_config(self, client_id):
            return json.loads(json.dumps(self.clients[client_id]))

        def call_tool(self, client_id, name, arguments):
            self.calls.append(name)
            if name == "example_export":
                if envgen_module._tool_outcome(self.result) == "success":
                    self.clients[client_id]["count"] += 1
                return self.result
            return '{"local_readback_flag":true}'

    env = _env_with(Manager())
    env.config.max_interaction_steps, env.config.max_sdk_turns = 5, 1
    env.config.max_judge_rounds, env.config.handoff_contracts = 4, contracts
    env.template = SimpleNamespace(native_tool_calls=native, build_system=lambda *_: "judge prompt")
    env.judge_agent, env.code_agent = SimpleNamespace(name="JudgeAgent"), SimpleNamespace(name="CodeAgent")
    env.context_manager = _FakeContextManager()
    flushed, requests, captured, round_requests = [], [], {}, {}
    env.logger = SimpleNamespace(reset_run=lambda *_: None, flush_run=lambda *args: flushed.append(args),
                                 logger=SimpleNamespace(warning=lambda *_: None))
    prior = Verdict(decision=True, items={row["id"]: row for row in _reused_results()},
                    successful_tool_names={"example_export", "example_read"})
    context = SimpleNamespace(
        strict_checks=False, id="wire-audit", env_name="Example", code="candidate source", code_prev="last judged source",
        sketch={}, guidelines=[], draft_guidelines="None", judge_attempts=[], verdict=prior,
        judge_round=0, judge_prompt="", default_state={},
    )

    def batch(call_tool):
        # A second call in the same batch must finish and remain in the partial proof.
        for name in ("example_export", "example_read"):
            call_tool(SimpleNamespace(name=name, arguments="{}"))

    async def run_agent(*_args, call_tool, **_kwargs):
        requests.append(context.judge_round)
        round_requests[context.judge_round] = round_requests.get(context.judge_round, 0) + 1
        assert round_requests[context.judge_round] <= 2, "the controller requested more than the scripted full review"
        if native and round_requests[context.judge_round] == 1:
            batch(call_tool)
        return SimpleNamespace(final_output="")

    async def log(**_kwargs):
        return {"reasoning_content": "", "results": _reused_results()}

    def handle(trajectory, _output, _reasoning, call_tool, **_kwargs):
        if round_requests[context.judge_round] == 1:
            if not native:
                batch(call_tool)
            trajectory.append({"role": "assistant", "content": "partial producer batch"})
            return [] if native else "tool results", None
        return None, "final"

    async def finalize(*_args, **_kwargs):
        pytest.fail("a decisive wire defect must not spend a finalization request")

    judge_one = env._judge_one

    async def capture(*args, **kwargs):
        captured["verdict"] = await judge_one(*args, **kwargs)
        return captured["verdict"]

    env._run_agent, env.log, env._handle_agent_output, env._finalize = run_agent, log, handle, finalize
    env._judge_one = capture
    return SimpleNamespace(env=env, context=context, prior=prior, captured=captured, requests=requests, flushed=flushed)


def _producer_contract(path=()):
    return {"producer": "Example", "recipient": "Peer", "produce_tool": "export",
            "receive_tool": "import", "payload_path": list(path), "payload": {"id": "example"}}


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("result,path", [
    ('{"id":"new","authorization_current":true}', ()),
    ('{}', ()),
    ('{"id":NaN}', ()),
    ('{"id":Infinity}', ()),
    ('{"wire":{"id":"new","extra":1}}', ("wire",)),
    ('{"wire":[]}', ("wire",)),
    ('{"id":"new"}', ("wire",)),
    ('not JSON', ()),
])
def test_bad_producer_wire_stops_before_next_request_and_routes_partial_proof_to_code(native, result, path):
    case = _producer_batch_judge(result, native=native, contracts=(_producer_contract(path),))

    assert asyncio.run(case.env.judge(case.context)) == EnvGenState.Coding
    verdict = case.captured["verdict"]
    assert len(case.requests) == 1
    assert verdict.incomplete and not verdict.decision and not verdict.items
    assert "remaining checklist is unassessed" in verdict.feedback
    assert len(verdict.check_findings) == 1 and "tool_ledger[0]" in verdict.check_findings[0]
    assert "payload_path" in verdict.check_findings[0]
    assert case.context.verdict is case.prior and case.context.code_prev == "last judged source"
    assert case.context.judge_incomplete and case.context.judge_round == 1
    assert case.env.config.max_judge_rounds == 4 and case.env.config.max_interaction_steps == 5
    assert case.env.tool_manager.calls == ["example_export", "example_read"]
    assert [entry["tool_name"] for entry in verdict.tool_ledger] == ["example_export", "example_read"]
    assert verdict.tool_ledger[0]["result"] == result and verdict.tool_ledger[0]["outcome"] == "success"
    assert verdict.tool_ledger[0]["before_state_hash"] != verdict.tool_ledger[0]["after_state_hash"]
    assert verdict.trajectory[-1]["content"] == "partial producer batch"
    attempt = case.context.judge_attempts[-1]
    assert not attempt["accepted"] and attempt["tool_ledger"] == verdict.tool_ledger
    assert attempt["trajectory"] == verdict.trajectory
    assert verdict.check_findings[0] in attempt["error"]
    assert attempt["code_hash"] == verdict.code_hash == hashlib.sha256(case.context.code.encode()).hexdigest()
    assert attempt["default_state_hash"] == verdict.default_state_hash
    assert not case.env.tool_manager.clients and len(case.flushed) == 1
    assert (case.context.id, "JudgeAgent:r1") in case.env.context_manager.closed
    prompt = case.env.context_manager.prompts[(case.context.id, "CodeAgent")]
    assert verdict.check_findings[0] in prompt


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("result,path", [
    ('{"id":"a new business ID"}', ()),
    ('{"wire":{"id":"new"},"local_flag":true}', ("wire",)),
    ('{"envelope":{"wire":{"id":"another new record"}}}', ("envelope", "wire")),
])
def test_valid_producer_wire_still_requires_the_next_full_judge_result(native, result, path):
    # Feasible new business values are allowed; the existing structural check is unchanged.
    case = _producer_batch_judge(result, native=native, contracts=(_producer_contract(path),))
    assert asyncio.run(case.env.judge(case.context)) == EnvGenState.Terminated
    assert len(case.requests) == 2
    assert case.context.verdict is case.captured["verdict"] and case.context.verdict is not case.prior
    assert case.context.verdict.decision and not case.context.verdict.incomplete
    assert case.context.verdict.items and not case.context.verdict.check_findings
    assert not case.env.tool_manager.clients and len(case.flushed) == 1


@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize("result", ['{"error":{"code":"PREREQUISITE"}}',
                                    'Error calling example_export: native failure'])
def test_producer_refusal_and_native_error_do_not_become_wire_shape_findings(native, result):
    case = _producer_batch_judge(result, native=native, contracts=(_producer_contract(),))
    results = _reused_results()
    results[1] = _item("L1", False)

    async def log(**_kwargs):
        return {"reasoning_content": "", "results": results}

    case.env.log = log
    verdict = asyncio.run(case.env._judge_one(case.context, state={"count": 0},
                                             sub_id="JudgeAgent:r1", expected_tools=[]))
    assert len(case.requests) == 2 and not verdict.check_findings
    assert verdict.tool_ledger[0]["outcome"] in {"rejected", "error"}


@pytest.mark.parametrize("native", [False, True])
def test_standalone_producer_like_tool_without_handoff_keeps_its_output_contract(native):
    case = _producer_batch_judge('{"local":"different shape"}', native=native, contracts=())
    assert asyncio.run(case.env.judge(case.context)) == EnvGenState.Terminated
    assert len(case.requests) == 2 and not case.context.verdict.check_findings


def test_early_producer_finding_merges_replay_and_required_state_findings(monkeypatch):
    case = _producer_batch_judge('{"id":"new","extra":true}', native=True,
                                 contracts=(_producer_contract(),))
    required = envgen_module.STATE_ROUND_TRIP_PREFIX + " retained invariant"
    case.context.check_findings = [required, "unrelated old finding"]
    monkeypatch.setattr(envgen_module, "probe_judge_calls", lambda *_: ["replay finding", required])
    assert asyncio.run(case.env.judge(case.context)) == EnvGenState.Coding
    findings = case.captured["verdict"].check_findings
    assert len(findings) == 4 and findings[:2] == [required, "unrelated old finding"]
    assert findings[-1] == "replay finding"
    assert "Shared producer example_export" in findings[2]
    assert all(finding in case.env.context_manager.prompts[(case.context.id, "CodeAgent")] for finding in findings)


@pytest.mark.parametrize("native", [False, True])
def test_repaired_producer_starts_a_fresh_full_audit_with_existing_round_limits(native):
    case = _producer_batch_judge('{"id":"new","extra":true}', native=native,
                                 contracts=(_producer_contract(),))
    assert asyncio.run(case.env.judge(case.context)) == EnvGenState.Coding
    partial = case.captured["verdict"]
    assert case.context.verdict is case.prior and case.requests == [1]

    case.env.tool_manager.result = '{"id":"repaired new record"}'
    case.context.code = "repaired candidate source"
    # This Judge-only fixture skips the Code-stage rerun.
    case.context.check_resolutions = {finding: {"status": "fixed"}
                                      for finding in partial.check_findings}
    assert asyncio.run(case.env.judge(case.context)) == EnvGenState.Terminated
    assert case.requests == [1, 2, 2]  # Fresh producing batch and separate complete verdict.
    final = case.context.verdict
    assert final is not partial and final is not case.prior
    assert final.items and final.decision and not final.incomplete and not final.check_findings
    assert final.code_hash != partial.code_hash
    assert final.tool_ledger[0]["result"] == '{"id":"repaired new record"}'
    assert len(final.tool_ledger) == 2 and len(partial.tool_ledger) == 2
    assert [attempt["accepted"] for attempt in case.context.judge_attempts] == [False, True]
    assert case.context.judge_round == 2 and case.env.config.max_judge_rounds == 4
    assert not case.env.tool_manager.clients and len(case.flushed) == 2




class _Tools:
    def __init__(self):
        self.state = {"count": 0}

    def get_or_create_client(self, *_args):
        return {}

    def get_config(self, _cid):
        return dict(self.state)

    def call_tool(self, _cid, name, _arguments):
        if name == "example_crash":
            return "Error calling example_crash: cannot unpack non-iterable NoneType object"
        self.state["count"] += 1
        return '{"ok": true}'

    def close_client(self, _cid):
        return dict(self.state)



class _Contexts:
    def get_prompt(self, **_kwargs):
        return None

    def get_session(self, **_kwargs):
        return object()

    def close_session(self, **_kwargs):
        pass



def _judge(results, *, steps=20, tool="example_crash", verdict=None):
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(max_interaction_steps=steps, max_sdk_turns=1)
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.tool_manager, env.context_manager = _Tools(), _Contexts()
    env.logger = SimpleNamespace(reset_run=lambda *_a, **_k: None, flush_run=lambda *_a, **_k: None,
                                 logger=SimpleNamespace(warning=lambda *_a, **_k: None))
    inputs = []

    async def run_agent(*_args, input, **_kwargs):
        inputs.append(input)
        return SimpleNamespace(final_output="")

    async def log(**_kwargs):
        return {"reasoning_content": "", "results": results}

    def handle_output(_trajectory, _output, _reasoning, call_tool, shown_result=None):
        call_tool(SimpleNamespace(name=tool, arguments="{}"))
        return "next tool results", None # The Judge keeps probing until the controller stops it

    async def finalize(*_args, **_kwargs):
        return {"reasoning_content": "", "results": results}

    env._run_agent, env.log, env._handle_agent_output, env._finalize = run_agent, log, handle_output, finalize
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None, id="audit",
        env_name="Example", code="class Example: pass", sketch={}, draft_guidelines="None", guidelines=[],
        judge_attempts=[], verdict=verdict, code_prev="")
    result = asyncio.run(env._judge_one(context, state={"count": 0}, sub_id="JudgeAgent:r1",
                                        expected_tools=["example_crash", "example_mutate"]))
    return result, inputs



def _item(item_id, decision=True):
    item = {"id": item_id, "decision": decision, "evidence": f"Observed: {item_id}"}
    return item if decision else {**item, "feedback": f"fix {item_id}"}



def test_a_crash_leaves_only_a_few_rounds_to_report_the_blocker():
    results = [_item(i) for i in ("S1", "L2", "L4", "L6")] + [_item(i, False) for i in ("L1", "L3", "L5")]
    verdict, inputs = _judge(results)
    assert len(inputs) == 1 + CRASH_GRACE_ROUNDS
    assert "crashed inside the implementation" in inputs[1]
    assert not verdict.decision



def test_a_rejudge_explicitly_reviews_unchanged_passes():
    previous = Verdict(decision=False, items={i: _item(i) for i in ("S1", "L1", "L3", "L4", "L5", "L6")}
                       | {"L2": _item("L2", False)}, successful_tool_names={"example_mutate", "example_crash"})
    results = [{**item, "evidence": f"Reused: prior {item_id} evidence; diff leaves its behavior unchanged"}
               for item_id, item in previous.items.items() if item["decision"]]
    verdict, inputs = _judge([*results, _item("L2")], steps=1, tool="example_mutate", verdict=previous)
    assert verdict.decision and len(inputs) == 1
    assert verdict.items["L2"]["evidence"] == "Observed: L2"
    assert verdict.items["L4"]["evidence"].startswith("Reused: prior L4 evidence")


def _runtime_receiver_audit(tmp_path, *, duplicate=False, mixed=False, no_calls=False):
    """Script Judge replies, but execute the public calls in a real isolated world."""
    from src.gen import GenContextManager
    from src.gen.env_gen import EnvGenContext
    from src.tools.tool_template import get_template

    source = '''from pydantic import BaseModel, Field
from src.utils.decorator import tool
class State(BaseModel):
    rows: dict[str, str] = Field(default_factory=dict)
DATABASE_SCHEMA = [State]
class Example:
    def __init__(self, config):
        self.config = State(**config)
    @tool
    def receive(self, id: str) -> dict:
        """Receive a record.

        Args:
            id: Record identity.
        """
        if id in self.config.rows:
            return {"duplicate": True}
        self.config.rows[id] = id
        return {"id": id}
    @tool
    def read(self) -> dict:
        """Read received records."""
        return {"rows": self.config.rows}
TOOL_CLASS = Example
'''
    path = tmp_path / "Example.py"
    path.write_text(source)
    env = object.__new__(EnvGen)
    env.tool_manager = ToolManager(check_determinism=False, builtin_config_path="")
    assert env.tool_manager.register_server("Example", str(path))
    env.config = SimpleNamespace(max_interaction_steps=3, max_sdk_turns=1, max_judge_rounds=4,
        environment_guidance=None, handoff_contracts=({"producer": "Peer", "recipient": "Example",
            "produce_tool": "export", "receive_tool": "receive", "payload": {"id": "fresh"}},) if duplicate else ())
    env.context_manager, env.template = GenContextManager(), get_template("Qwen3")
    env.judge_agent, env.code_agent, env.draft_agent = [SimpleNamespace(name=name)
        for name in ("JudgeAgent", "CodeAgent", "DraftAgent")]
    env.logger = SimpleNamespace(reset_run=lambda *_: None, flush_run=lambda *_: None,
        logger=SimpleNamespace(warning=lambda *_: None))
    results = _reused_results()
    if mixed:
        results[2].update(decision=False, evidence="Fresh: read omits the retained reason", feedback="Return the retained reason.")
        results[3]["evidence"] = "Fresh: rejected mutation is atomic"
        results[5]["evidence"] = "Fresh: invalid input is refused"
    if no_calls:
        for row in results:
            if row["decision"]:
                row["evidence"] = "Fresh: current audit observation"
    context = EnvGenContext(config=env.config, id="runtime", env_name="Example", code=source,
        code_prev=source, sketch={"name": "Example", "tools": [{"name": "receive",
            "behavior": "Refuse exact duplicates natively without writes."}]},
        verdict=Verdict(items={row["id"]: row for row in _reused_results()},
            successful_tool_names={"example_receive", "example_read"}))
    operations = [] if no_calls else [("example_receive", {"id": "fresh"}), ("example_read", {})]
    if duplicate:
        operations.append(("example_receive", {"id": "fresh"}))
    replies = iter(["".join('<tool_call>' + json.dumps({"name": name, "arguments": args}) + '</tool_call>'
        for name, args in operations)] + ["<results>" + json.dumps(results) + "</results>"] * 2)

    async def run(*_args, **_kwargs):
        return SimpleNamespace(final_output=next(replies))

    async def log(**_kwargs):
        return {"reasoning_content": "", "results": results}

    async def finalize(*_args, **_kwargs):
        return {"results": results}

    env._run_agent, env.log, env._finalize = run, log, finalize
    try:
        route = asyncio.run(env.judge(context))
        return route, context, env.context_manager.get_prompt(context.id, "CodeAgent")
    finally:
        env.tool_manager.shutdown()


def test_runtime_duplicate_violation_repairs_code_without_redrafting_a_sound_contract(tmp_path):
    route, context, prompt = _runtime_receiver_audit(tmp_path, duplicate=True)
    assert route == EnvGenState.Coding and not context.draft_feedback
    assert context.verdict.items["S1"].get("target") is None
    assert "native duplicate refusal" in prompt
    assert [row["outcome"] for row in context.verdict.tool_ledger] == ["success"] * 4


def test_runtime_partial_failure_does_not_charge_missing_calls_to_code_or_reuse_unproven_passes(tmp_path):
    route, context, prompt = _runtime_receiver_audit(tmp_path, mixed=True)
    assert route == EnvGenState.Coding and context.judge_incomplete
    assert context.verdict.incomplete and context.verdict.items["L2"]["decision"] is False
    assert "L3" not in context.verdict.items and "L5" not in context.verdict.items
    assert "Return the retained reason." in prompt and "Controller rejected" not in prompt
    assert context.code_prev == context.code


def test_runtime_no_call_partial_audit_keeps_only_static_pass_and_concrete_failure(tmp_path):
    route, context, prompt = _runtime_receiver_audit(tmp_path, mixed=True, no_calls=True)
    assert route == EnvGenState.Coding and context.verdict.incomplete
    assert set(context.verdict.items) == {"S1", "L2"}
    assert "Return the retained reason." in prompt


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

def _rejection():
    return litellm.APIError(status_code=400, message='{"code":"4001","result":"unauthorized_access_rejected: "}',
                            llm_provider="deepseek", model="m")

class TestPipelineBudgets:

    def test_a_provider_failure_restarts_the_stage_once_with_its_pending_prompt(self, tmp_path):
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

    def test_contract_errors_and_a_second_provider_failure_still_abort(self):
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

    @pytest.mark.parametrize("limit", [1, 4])
    def test_judge_round_limit_stops_without_an_unjudgeable_extra_repair(self, limit):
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

    def test_last_judge_can_still_admit_at_the_round_limit(self):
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

    def test_round_limit_never_runs_the_final_budget_fallback(self):
        env = _loop_env(0)
        env.config.max_judge_rounds = 4
        context = EnvGenContext(config=env.config, id="budget", state=EnvGenState.Judging, judge_round=4)
        env.judge = AsyncMock(side_effect=AssertionError("must not call a fifth judge"))
        asyncio.run(env._drive(context))
        env.judge.assert_not_called()

    def test_round_limit_never_starts_a_draft_revision_that_cannot_be_audited(self):
        env = _loop_env(20)
        env.config.max_judge_rounds = 4
        context = EnvGenContext(config=env.config, id="budget", state=EnvGenState.Drafting,
                                judge_round=4, draft_feedback="Correct a stranded workflow.")
        env.draft = AsyncMock(side_effect=AssertionError("must not redraft after the final audit"))
        asyncio.run(env._drive(context))
        env.draft.assert_not_called()

    def test_provider_retry_cannot_start_another_audit_past_the_limit(self):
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

    def test_round_limit_rejection_is_reported_separately_from_iteration_budget(self):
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

    def test_a_gateway_content_rejection_moves_research_offline_once_and_is_never_resent_elsewhere(self):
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

    def test_a_retry_drafts_from_the_earlier_report_and_reports_why_it_failed(self):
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

    def test_a_report_that_never_yields_a_sketch_is_not_reused(self):
        env = _loop_env(1)

        async def draft(_context):
            raise ValueError("No valid sketch was produced")

        async def terminate(_context, **_kwargs):
            pass

        env.draft, env.terminate = draft, terminate
        assert asyncio.run(EnvGen.gen(env, research_report="prior research")) is None
        assert env.research_report == ""
        assert "No valid sketch" in env.failure_reason

    @pytest.mark.parametrize("complete", [True, False])
    def test_draft_gateway_failure_preserves_only_complete_research(self, complete):
        env = _loop_env(1)
        env.config.mode = envgen_module.EnvGenMode.Real
        sections = envgen_module.REPORT_SECTIONS[env.config.mode]
        report = "\n".join(f"## {title}\nSupplier settlement records." for title in (sections if complete else sections[:-1]))
        env.draft = AsyncMock(side_effect=litellm.BadGatewayError(message="Upstream unavailable", model="m", llm_provider="openai"))
        env.terminate = AsyncMock()
        assert asyncio.run(env.gen(research_report=report, offline_research=True)) is None
        assert env.research_report == (report if complete else "")
        assert env.offline_research is complete
        assert env.terminate.await_args.kwargs["success"] is False

    def test_revision_only_content_rejection_preserves_the_provider_error(self):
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


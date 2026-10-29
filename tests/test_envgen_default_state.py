import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.gen.env_gen import EnvGen, EnvGenState, _tool_outcome
from src.gen.env_gen.state import Verdict
from src.tools.tool_manager import ToolManager
import src.gen.env_gen as envgen_module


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


def test_judge_materializes_default_state_inline():
    state = {"current_time": "2026-01-01T00:00:00Z", "items": {"item-1": {"count": 2}}}
    env = _env_with(_FakeToolManager(state))
    env.template = SimpleNamespace(build_system=lambda _prompt, _tools: "judge prompt")
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.context_manager = _FakeContextManager()

    async def judge_one(_context, *, state, sub_id, expected_tools):
        assert state == {"current_time": "2026-01-01T00:00:00Z", "items": {"item-1": {"count": 2}}}
        assert sub_id == "JudgeAgent:r1"
        assert _context.verdict is None  # first audit uses AGENT_JUDGE_USER_PROMPT
        return Verdict(decision=True)

    env._judge_one = judge_one
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
        id="run-1",
        env_name="ExampleEnv",
        code="class ExampleEnv: pass",
        code_prev="",
        sketch={},
        guidelines=[],
        default_state={},
        judge_attempts=[],
        verdict=None,
        judge_round=0,
        judge_prompt="",
        draft_guidelines="None",
    )

    result = asyncio.run(env.judge(context))

    assert result == EnvGenState.Terminated
    assert context.default_state == state


def test_tool_outcome_separates_transport_and_business_status():
    assert _tool_outcome('{"ok": true}') == "success"
    assert _tool_outcome(
        '{"id":"pi_1","status":"requires_payment_method",'
        '"last_payment_error":{"decline_code":"generic_decline"}}'
    ) == "success"
    assert _tool_outcome('{"error": {"code": "invalid"}}') == "rejected"
    assert _tool_outcome(
        '{"resourceType":"OperationOutcome","issue":[{"severity":"error"}]}'
    ) == "rejected"
    assert _tool_outcome('{"status":"error","message":"invalid input"}') == "rejected"
    assert _tool_outcome('{"success":false}') == "rejected"
    assert _tool_outcome("Error calling example: crashed") == "error"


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
    revision_prompt = env.context_manager.prompts[("run-3", "CodeAgent")]
    assert "default state TOOL_CLASS({}) is not strict JSON" in revision_prompt
    assert "not strict JSON" in revision_prompt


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

    assert context.default_state == {"version": 1}
    assert context.verdict.decision
    assert context.verdict.trajectory == [
        {"role": "assistant", "content": "old verdict"}
    ]


def test_rejudge_receives_previous_results_and_revision_diff():
    env = _env_with(_FakeToolManager({"version": 2}))
    env.template = SimpleNamespace(build_system=lambda _prompt, _tools: "judge prompt")
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.context_manager = _FakeContextManager()
    captured = {}

    async def judge_one(_context, *, state, sub_id, expected_tools):
        # _judge_one formats AGENT_REJUDGE_USER_PROMPT itself; capture its fields at the same point.
        captured["fields"] = env._rejudge_fields(_context)
        assert state == {"version": 2}
        assert sub_id == "JudgeAgent:r2"
        return Verdict(
            decision=True,
            trajectory=[{"role": "assistant", "content": "new verdict"}],
        )

    env._judge_one = judge_one
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
        id="run-rejudge",
        env_name="ExampleEnv",
        code="class ExampleEnv:\n    fixed = True",
        code_prev="class ExampleEnv:\n    fixed = False",
        sketch={},
        guidelines=[],
        default_state={"version": 1},
        judge_attempts=[],
        verdict=Verdict(
            decision=False,
            items={
                "S1": {
                    "id": "S1",
                    "decision": True,
                    "evidence": "The system is coherent.",
                },
                "L3": {
                    "id": "L3",
                    "decision": False,
                    "evidence": "A rejected call mutated state.",
                    "feedback": "Move the guard before the write.",
                }
            },
            trajectory=[{"role": "assistant", "content": "old verdict"}],
        ),
        judge_round=1,
        judge_prompt="",
        draft_guidelines="None",
    )

    assert asyncio.run(env.judge(context)) == EnvGenState.Terminated
    assert '"id": "S1"' in captured["fields"]["previous_results"]
    assert '"decision": true' in captured["fields"]["previous_results"]
    assert '"id": "L3"' in captured["fields"]["previous_results"]
    assert '"decision": false' in captured["fields"]["previous_results"]
    assert "-    fixed = False" in captured["fields"]["revision_diff"]
    assert "+    fixed = True" in captured["fields"]["revision_diff"]
    assert context.default_state == {"version": 2}
    assert context.verdict.trajectory == [
        {"role": "assistant", "content": "new verdict"}
    ]


def test_all_library_defaults_materialize_as_json_state():
    config_path = Path("configs/environment_config.json")
    configured = list(json.loads(config_path.read_text(encoding="utf-8")))
    manager = ToolManager(
        str(config_path),
        check_determinism=False,
        builtin_config_path=None,
    )
    assert manager.servers == configured
    env = _env_with(manager)
    env.template = SimpleNamespace(build_system=lambda _prompt, _tools: "judge prompt")
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.context_manager = _FakeContextManager()

    async def judge_one(_context, *, state, sub_id, expected_tools):
        assert isinstance(state, dict)
        assert sub_id.startswith("JudgeAgent:r")
        return Verdict(decision=True)

    env._judge_one = judge_one

    validated = []
    for env_name in manager.servers:
        context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
            id=f"v2-contract-{env_name}",
            env_name=env_name,
            code=f"class {env_name}: pass",
            code_prev="",
            sketch={},
            guidelines=[],
            default_state={},
            judge_attempts=[],
            verdict=None,
            judge_round=0,
            judge_prompt="",
            draft_guidelines="None",
        )
        assert asyncio.run(env.judge(context)) == EnvGenState.Terminated
        validated.append(env_name)

    assert validated == configured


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

    def handle_output(_trajectory, _output, _reasoning, call_tool):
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

    def handle_output(_trajectory, _output, _reasoning, call_tool):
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
    assert verdict.items["L3"]["decision"] is False
    assert "Controller tool-ledger check" in verdict.items["L3"]["evidence"]
    assert "example_mutate" in verdict.feedback
    assert context.judge_attempts[0]["accepted"]


def test_judge_omissions_are_reprompted_before_reaching_the_code():
    class NoCallToolManager:
        def get_or_create_client(self, _client_id, _config):
            return {}

        def close_client(self, _client_id):
            return {}

    checks = [
        {"id": check_id, "decision": True, "evidence": f"Fresh: claimed {check_id}"}
        for check_id in ("S1", "L1", "L2", "L3", "L4", "L5", "L6")
    ]
    checks[2] = {"id": "L2", "decision": False, "evidence": "dead end", "feedback": "fix the dead end"}
    env = object.__new__(EnvGen)
    env.config = SimpleNamespace(max_interaction_steps=10, max_sdk_turns=1)
    env.judge_agent = SimpleNamespace(name="JudgeAgent")
    env.tool_manager = NoCallToolManager()
    env.context_manager = _FakeContextManager()
    env.logger = SimpleNamespace(
        reset_run=lambda *_args, **_kwargs: None,
        flush_run=lambda *_args, **_kwargs: None,
    )
    prompts = []

    async def run_agent(*_args, input, **_kwargs):
        prompts.append(input)
        return SimpleNamespace(final_output="")

    async def log(**_kwargs):
        return {"reasoning_content": "", "results": checks}

    env._run_agent = run_agent
    env.log = log
    env._handle_agent_output = lambda *_args: (None, "assistant_final")
    context = SimpleNamespace(
        strict_checks=False, accepted_findings=[], frozen_contract=None, scope=None,
        id="omission", env_name="Example", code="class Example: pass", sketch={},
        draft_guidelines="None", guidelines=[], judge_attempts=[], verdict=None, code_prev="",
    )

    verdict = asyncio.run(
        env._judge_one(context, state={}, sub_id="JudgeAgent:r1", expected_tools=["example_read"])
    )

    # Two re-prompts to the Judge, then the gap and the Judge's own failure both reach the code
    assert len(prompts) == 3
    assert all("made no tool calls" in prompt for prompt in prompts[1:])
    assert not verdict.decision
    assert "[L2] fix the dead end" in verdict.feedback
    assert "[L1] Controller rejected L1" in verdict.feedback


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
    """A Judge that makes one tool call, then overflows its context on the next step."""
    class OneCallToolManager:
        def get_or_create_client(self, _client_id, _config):
            return {}

        def get_config(self, _client_id):
            return {"count": 0}

        def call_tool(self, _client_id, _name, _arguments):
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

    def handle_output(_trajectory, _output, _reasoning, call_tool):
        call_tool(SimpleNamespace(name="example_list", arguments="{}"))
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
    assert "# Evidence you gathered" in seen["prompt"] and '"tool": "example_list"' in seen["prompt"]
    assert ("overflow", "JudgeAgent:r1:final") in env.context_manager.closed


def test_a_judge_whose_final_answer_also_overflows_is_incomplete_not_an_abort():
    async def finalize(*_args, **_kwargs):
        raise envgen_module.ContextOverflowError("Context limit reached")

    env, context = _overflowing_judge(finalize)
    verdict = asyncio.run(env._judge_one(context, state={"count": 0}, sub_id="JudgeAgent:r1", expected_tools=["example_list"]))

    assert verdict.incomplete and "out of steps or context" in verdict.feedback
    assert context.judge_attempts[-1]["accepted"] is False


def test_the_ledger_digest_keeps_the_newest_calls_within_its_budget(monkeypatch):
    ledger = [{"tool_name": f"t{i}", "arguments": "{}", "outcome": "success", "result": "x" * 50} for i in range(20)]
    digest = envgen_module._ledger_digest(ledger, 300)

    assert digest.startswith("... ") and "earlier calls omitted" in digest and '"tool": "t19"' in digest
    assert len(digest) < 500

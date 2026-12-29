"""Idle/total request timeouts, valid tool-call JSON in history, Advance block parsing, bare grade code, grader errors."""

import asyncio
import json
from types import SimpleNamespace

import litellm
import openai
import pytest
from agents import ModelSettings
from agents.extensions.models.litellm_model import LitellmModel
from agents.models.openai_responses import OpenAIResponsesModel

from src.gen import Gen, GenContextManager, _final_blocked_reason, runtime_overrides
from src.utils.litellm import DegenGuardLitellmModel, DegenGuardResponsesModel, _sanitize_tool_arguments
from src.utils.parser import parse_bare_json


class _BareGen(Gen):
    def load_models(self): ...
    def load_agents(self): ...
    def gen(self, **_overrides): ...


def _call(arguments, type="function_call"):
    return SimpleNamespace(type=type, arguments=arguments)


class _Chunks:
    def __init__(self, delays):
        self.delays, self.closed = delays, False

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for index, delay in enumerate(self.delays):
            await asyncio.sleep(delay)
            yield index

    async def aclose(self):
        self.closed = True


def _model(monkeypatch, chunks, idle):
    async def fetch(self, *args, stream=False, **kwargs):
        return None, chunks

    monkeypatch.setattr(LitellmModel, "_fetch_response", fetch)
    monkeypatch.setattr(litellm, "stream_chunk_builder", lambda collected: SimpleNamespace(usage=SimpleNamespace(prompt_tokens=1), n=len(collected)))
    model = DegenGuardLitellmModel(model="m")
    model.idle_timeout = idle
    return model


@pytest.mark.asyncio
async def test_a_slow_but_steady_stream_outlives_the_idle_timeout(monkeypatch):
    chunks = _Chunks([0.03] * 6)
    response = await _model(monkeypatch, chunks, idle=0.1)._fetch_response(None, [], ModelSettings())
    assert response.n == 6 and chunks.closed


@pytest.mark.asyncio
async def test_a_silent_stream_times_out_and_is_closed(monkeypatch):
    chunks = _Chunks([0.0, 0.0, 1.0])
    model = _model(monkeypatch, chunks, idle=0.05)
    with pytest.raises(litellm.Timeout, match="No chunk within"):
        await model._fetch_response(None, [], ModelSettings())
    assert chunks.closed and model.aborted_requests == 1


@pytest.mark.asyncio
async def test_response_headers_use_request_deadline_before_stream_exists(monkeypatch):
    cancelled = asyncio.Event()

    async def stalled_fetch(self, *args, **kwargs):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(LitellmModel, "_fetch_response", stalled_fetch)
    model = DegenGuardLitellmModel(model="m")
    model.request_timeout = 0.02
    model.idle_timeout = 1.0
    # A huge completion budget must not expand the separate pre-header deadline.
    with pytest.raises(litellm.Timeout, match="No response headers within"):
        await model._fetch_response(None, [], ModelSettings(max_tokens=131072))
    assert cancelled.is_set()
    assert model.aborted_requests == 1


@pytest.mark.asyncio
async def test_slow_headers_do_not_spend_the_chunk_idle_budget(monkeypatch):
    chunks = _Chunks([0.0])

    async def queued_fetch(self, *args, **kwargs):
        await asyncio.sleep(0.05)
        return None, chunks

    monkeypatch.setattr(LitellmModel, "_fetch_response", queued_fetch)
    monkeypatch.setattr(litellm, "stream_chunk_builder", lambda collected: SimpleNamespace(n=len(collected)))
    model = DegenGuardLitellmModel(model="m")
    model.request_timeout = 1.0
    model.idle_timeout = 0.01
    response = await model._fetch_response(None, [], ModelSettings(max_tokens=131072))
    assert response.n == 1 and chunks.closed
    assert model.aborted_requests == 0


@pytest.mark.asyncio
async def test_disabled_header_deadline_preserves_upstream_timeout(monkeypatch):
    async def failed_fetch(self, *args, **kwargs):
        raise asyncio.TimeoutError("upstream deadline")

    monkeypatch.setattr(LitellmModel, "_fetch_response", failed_fetch)
    model = DegenGuardLitellmModel(model="m")
    model.request_timeout = None
    with pytest.raises(asyncio.TimeoutError, match="upstream deadline"):
        await model._fetch_response(None, [], ModelSettings())
    assert model.aborted_requests == 0


@pytest.mark.asyncio
async def test_disabled_header_and_idle_deadlines_allow_a_direct_model_stream(monkeypatch):
    chunks = _Chunks([0.01])
    model = _model(monkeypatch, chunks, idle=None)
    assert model.request_timeout == 900.0
    model.request_timeout = None
    response = await model._fetch_response(None, [], ModelSettings())
    assert response.n == 1 and chunks.closed
    assert model.aborted_requests == 0


def test_model_loader_keeps_configured_header_and_idle_deadlines_separate(monkeypatch):
    loaded = SimpleNamespace()
    monkeypatch.setattr("src.gen.DegenGuardLitellmModel", lambda **_kwargs: loaded)
    generator = object.__new__(_BareGen)
    generator.config = SimpleNamespace(request_timeout=900.0, idle_timeout=300.0)
    generator.template = SimpleNamespace(native_tool_calls=True)
    generator.logger = SimpleNamespace(track_model=lambda _model: None)
    assert generator._load_model("deepseek") is loaded
    assert loaded.request_timeout == 900.0 and loaded.idle_timeout == 300.0


@pytest.mark.asyncio
async def test_the_total_cap_is_raised_to_fit_max_tokens(monkeypatch):
    async def parent(self, *args, **kwargs):
        await asyncio.sleep(0.1)
        return SimpleNamespace(usage=None, output=[])

    monkeypatch.setattr(LitellmModel, "get_response", parent)
    model = DegenGuardLitellmModel(model="m")
    # max_tokens 3 at 15 tok/s allows 0.2 s although the configured timeout is 0.01 s
    await model.get_response(None, [], ModelSettings(max_tokens=3, extra_args={"timeout": 0.01}), [], None, [], None)
    with pytest.raises(litellm.Timeout):
        await model.get_response(None, [], ModelSettings(max_tokens=0, extra_args={"timeout": 0.01}), [], None, [], None)


@pytest.mark.asyncio
@pytest.mark.parametrize("model_class,parent_class", [
    (DegenGuardLitellmModel, LitellmModel),
    (DegenGuardResponsesModel, OpenAIResponsesModel),
])
@pytest.mark.parametrize("keyword_settings", [False, True])
async def test_token_budget_timeout_reaches_the_sdk_without_changing_shared_settings(
        monkeypatch, model_class, parent_class, keyword_settings):
    observed = []

    async def parent(self, *args, **kwargs):
        observed.append(kwargs["model_settings"] if keyword_settings else args[2])
        return SimpleNamespace(usage=None, output=[])

    monkeypatch.setattr(parent_class, "get_response", parent)
    model = object.__new__(model_class)
    settings = ModelSettings(max_tokens=3, extra_args={"timeout": 0.01, "num_retries": 0})
    if keyword_settings:
        await model.get_response(model_settings=settings)
    else:
        await model.get_response(None, [], settings, [], None, [], None)
    assert observed[0].extra_args == {"timeout": pytest.approx(0.2), "num_retries": 0}
    assert settings.extra_args == {"timeout": 0.01, "num_retries": 0}
    assert observed[0].max_tokens == settings.max_tokens == 3


def test_tool_call_arguments_are_valid_json_before_they_enter_history():
    items = [
        _call('{"path": "a.py", "code": "x"}'), _call('{"code": "unterminated'), _call(""),
        _call("not json", type="message"),
    ]
    assert _sanitize_tool_arguments(items) == 2
    assert items[0].arguments == '{"path": "a.py", "code": "x"}'
    assert items[1].arguments.startswith('{"_invalid_arguments": "{\\"code\\"')
    assert items[2].arguments == "{}"
    assert items[3].arguments == "not json"


@pytest.mark.asyncio
async def test_degenerate_truncation_cannot_leave_invalid_json_arguments(monkeypatch):
    call = _call('{"code": "' + "ab" * 4000 + '"}')

    async def parent(self, *args, **kwargs):
        return SimpleNamespace(usage=None, output=[call])

    monkeypatch.setattr(LitellmModel, "get_response", parent)
    await DegenGuardLitellmModel(model="m").get_response(None, [], ModelSettings(), [], None, [], None)
    import json
    assert "_invalid_arguments" in json.loads(call.arguments)


def _gen_for_attempts(max_retries=5):
    gen = object.__new__(_BareGen)
    gen.config = SimpleNamespace(connection_max_retries=max_retries, connection_retry_delay=0.0)
    gen.logger = SimpleNamespace(logger=SimpleNamespace(warning=lambda *a, **k: None))
    gen._request_gate = asyncio.Semaphore(1)
    return gen


@pytest.mark.asyncio
async def test_a_timed_out_request_is_retried_once(monkeypatch):
    calls = []

    async def run(agent, **kwargs):
        calls.append(1)
        raise litellm.Timeout("slow", model="m", llm_provider="litellm")

    monkeypatch.setattr("src.gen.Runner.run", run)
    with pytest.raises(openai.APITimeoutError):
        await _gen_for_attempts()._run_agent_attempts(SimpleNamespace(name="A"), None)
    assert len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("error_cls", [litellm.APIError, ConnectionError])
async def test_a_gateway_content_rejection_is_not_resent(monkeypatch, error_cls):
    calls = []

    async def run(agent, **kwargs):
        calls.append(1)
        message = 'DeepseekException - {"result":"unauthorized_access_rejected: ","code":"4001"}'
        if error_cls is ConnectionError:
            raise error_cls(message)
        raise error_cls(400, message, model="m", llm_provider="litellm")

    monkeypatch.setattr("src.gen.Runner.run", run)
    with pytest.raises(error_cls):
        await _gen_for_attempts()._run_agent_attempts(SimpleNamespace(name="A"), None)
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("error_cls", [litellm.ServiceUnavailableError])
async def test_other_connection_errors_still_use_every_attempt(monkeypatch, error_cls):
    calls = []

    async def run(agent, **kwargs):
        calls.append(1)
        raise error_cls("down", model="m", llm_provider="litellm")

    monkeypatch.setattr("src.gen.Runner.run", run)
    with pytest.raises(error_cls):
        await _gen_for_attempts(max_retries=2)._run_agent_attempts(SimpleNamespace(name="A"), None)
    assert len(calls) == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("progress", [0, 1, 2])
@pytest.mark.parametrize("error", [litellm.Timeout, litellm.BadGatewayError])
async def test_stalled_request_guard_tracks_persisted_progress(monkeypatch, progress, error):
    manager = GenContextManager()
    session = manager.get_session("run", "A")
    received = []

    async def run(_agent, **kwargs):
        received.append(kwargs["input"])
        if len(received) <= 2:
            if len(received) <= progress:
                await session.add_items([{"role": "assistant", "content": f"Completed turn {len(received)}"}])
            raise error("stalled", model="m", llm_provider="litellm")
        return "finished"

    monkeypatch.setattr("src.gen.Runner.run", run)
    try:
        call = _gen_for_attempts()._run_agent_attempts(
            SimpleNamespace(name="A"), 0, session=session, input="Original task",
        )
        if progress == 2:
            assert await call == "finished"
            assert received == ["Original task", [], []]
        else:
            with pytest.raises(error):
                await call
            assert received == ["Original task", [] if progress else "Original task"]
    finally:
        manager.close_session("run")


def test_timeouts_are_overridable_from_the_environment(monkeypatch):
    monkeypatch.setenv("GEN_REQUEST_TIMEOUT", "3600")
    monkeypatch.setenv("GEN_IDLE_TIMEOUT", "120")
    assert runtime_overrides() == {"request_timeout": 3600.0, "idle_timeout": 120.0}


def test_litellm_transport_retries_are_off():
    gen = object.__new__(_BareGen)
    gen.config = SimpleNamespace(
        reasoning_effort="high", max_tokens=100, max_tokens_cap=None, effort_cap=None, temperature=1.0, top_p=1.0,
        presence_penalty=0.0, frequency_penalty=0.0, request_timeout=900.0,
    )
    extra = gen._load_model_setting().extra_args
    assert extra["timeout"] == 900.0 and extra["num_retries"] == 0 and extra["max_retries"] == 0
    # drop_params would otherwise strip the effort sglang needs to enable thinking
    assert extra["allowed_openai_params"] == ["reasoning_effort"]


@pytest.mark.parametrize("final, parsed, expected", [
    ("<blocked>Lease 3 is missing</blocked>", {"blocked": "Lease 3 is missing"}, "Lease 3 is missing"),
    ("Rule 7: <blocked>specific unsupported requirement</blocked>", {"blocked": "specific unsupported requirement"}, ""),
    ("quote <blocked>Lease 3</blocked> then <summary>done</summary>", {"blocked": "Lease 3", "summary": "done"}, ""),
    ("<summary>done</summary> but <blocked>No path</blocked>", {"blocked": "No path", "summary": "done"}, "No path"),
    ("<blocked>specific unsupported requirement</blocked> <blocked>No path</blocked>",
     {"blocked": ["specific unsupported requirement", "No path"]}, "No path"),
    ("<summary>done</summary>", {"summary": "done"}, ""),
])
def test_only_a_final_real_blocked_tag_blocks_advance(final, parsed, expected):
    assert _final_blocked_reason(final, parsed) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", [
    "```python\n<grade>\nSUBGOALS = []\n```",
    "```python\n<grade>\nSUBGOALS = []\n</grade>\n```",
    "```python\nSUBGOALS = []\n</grade>\n```",
])
async def test_stage_tags_inside_a_bare_code_fence_are_stripped(reply):
    generator = object.__new__(_BareGen)
    generator.config = SimpleNamespace(max_sdk_turns=3)
    generator.context_manager = GenContextManager()

    async def log(**_kwargs):
        return {}

    async def run_agent(_agent, **_kwargs):
        return SimpleNamespace(final_output=reply)

    generator.log, generator._run_agent = log, run_agent
    result = await Gen._run_stage(
        generator, SimpleNamespace(name="GradeAgent"), id="run", sub_id="g", context=None,
        build_prompt=lambda: "contract", tags=("grade",), bare_code_tag="grade",
    )
    assert result["grade"].strip() == "SUBGOALS = []" and "<" not in result["grade"]


def test_grade_wrapper_recovery_preserves_verdicts_and_missing_rubrics():
    from src.gen.rubrics import parse_grade

    row = {"id": "workflow", "status": "failed", "reason": "Queued revision refused", "findings": [
        {"message": "Cannot complete delivery", "members": ["DiningDesk"], "scope": ["Desk.receive"],
         "evidence": ["A queued correction blocks the next delivered revision."]}]}
    raw = json.dumps({"rubrics": [row]})[:-2]
    recovered = parse_bare_json(raw, "grade")
    assert recovered == {"rubrics": [row]}
    report = parse_grade(recovered, "ecosystem", ["DiningDesk"], partial=True)
    assert report["status"] == "failed"
    assert {r["id"] for r in report["rubrics"] if r["status"] == "unassessed"} == {"handoffs", "consistency"}
    for tag, broken in (("repair", raw), ("grade", raw[:-1]), ("grade", '{"rubrics":[{"reason":"unfinished')):
        with pytest.raises(json.JSONDecodeError):
            parse_bare_json(broken, tag)


@pytest.mark.parametrize("report, crashed", [
    ({"error": "NameError: x"}, 1.0),
    ({"error": "TimeoutError: evaluate exceeded 10.0s", "timed_out": True}, 0.0),
])
def test_a_crashing_grader_is_not_reported_as_graded(monkeypatch, report, crashed):
    import src.rewards.tool_reward_fcn as module
    from src.gen.grade_gen.grade import GradeReport
    evaluated = []

    class Crashing:
        def evaluate(self, *args):
            evaluated.append(args)
            return GradeReport(**report)

    class Parser:
        def reconstruct_trajectory(self, text):
            return []

    monkeypatch.setattr(module, "compile_grade_fcn_cache", lambda code, timeout=None: Crashing())
    monkeypatch.setattr(module, "get_tool_parser", lambda fmt: Parser())
    result = module.compute_tool_reward_fcn(
        "src", "", "[]",
        {"grade_fcn": "code", "executed_trajectory": [], "rollout_state": {}},
    )
    # The grader ran and reported its own crash; a stub that raised would only exercise the generic except
    assert evaluated and result["graded"] == 0.0 and result["score"] == 0.0
    # Only a crash is scored 0 in training; a timeout stays ungraded so the sample is dropped
    assert result["grader_error"] == crashed


class _Slow(DegenGuardLitellmModel):
    def __init__(self):
        super().__init__(model="slow")

    async def _parent(self, *args, **kwargs):
        await asyncio.sleep(0.2)


@pytest.mark.asyncio
async def test_stalled_request_raises_litellm_timeout(monkeypatch):
    model = _Slow()
    monkeypatch.setattr(LitellmModel, "get_response", _Slow._parent)
    settings = ModelSettings(extra_args={"timeout": 0.01})
    with pytest.raises(litellm.Timeout):
        await model.get_response(None, [], settings, [], None, [], None)
    # The provider still bills a request it never answered; it can only be counted
    assert model.aborted_requests == 1
    assert model.billed["requests"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("terminal", ["response.completed", "response.failed", "cancel"])
async def test_owned_response_stream_closes_on_terminal_or_cancellation(monkeypatch, terminal):
    class Events:
        closed = False

        def __aiter__(self):
            return self

        async def __anext__(self):
            if terminal == "cancel":
                raise asyncio.CancelledError()
            return SimpleNamespace(type=terminal, response="completed")

        async def aclose(self):
            self.closed = True

    events = Events()

    async def fetch(*_args, **kwargs):
        assert kwargs["stream"] is True
        return events

    monkeypatch.setattr(OpenAIResponsesModel, "_fetch_response", fetch)
    model = object.__new__(DegenGuardResponsesModel)
    model.model = "gpt-6.1-sol"
    if terminal == "response.completed":
        assert await model._fetch_response(stream=False) == "completed"
    else:
        with pytest.raises(asyncio.CancelledError if terminal == "cancel" else litellm.InternalServerError):
            await model._fetch_response(stream=False)
    assert events.closed


@pytest.mark.asyncio
async def test_request_gate_bounds_case_fanout(monkeypatch):
    active = maximum = 0

    async def run(*_args, **_kwargs):
        nonlocal active, maximum
        active += 1
        maximum = max(active, maximum)
        await asyncio.sleep(0.01)
        active -= 1
        return "done"

    monkeypatch.setattr("src.gen.Runner.run", run)
    gen = SimpleNamespace(config=SimpleNamespace(connection_max_retries=0), _request_gate=asyncio.Semaphore(2))
    assert await asyncio.gather(*(Gen._run_agent_attempts(gen, None, None) for _ in range(7))) == ["done"] * 7
    assert maximum == 2


@pytest.mark.asyncio
async def test_gateway_reasoning_content_policy_rejection_retries_once_without_prior_reasoning(monkeypatch):
    seen_inputs = []

    async def fetch(self, system_instructions, inp, settings, *args, stream=False, **kwargs):
        seen_inputs.append(inp)
        if any(isinstance(item, dict) and item.get("type") == "reasoning" for item in inp):
            raise litellm.APIError(
                403,
                '{"code":"4003","result":"unauthorized_access_rejected: ","rejected_fields":["ReqBody.messages.<#>7.reasoning_content"]}',
                model="m", llm_provider="deepseek",
            )
        return None, _Chunks([0.0])

    monkeypatch.setattr(LitellmModel, "_fetch_response", fetch)
    monkeypatch.setattr(litellm, "stream_chunk_builder", lambda collected: SimpleNamespace(usage=SimpleNamespace(prompt_tokens=1), n=len(collected)))
    model = DegenGuardLitellmModel(model="m")
    original = [
        {"role": "user", "content": "hi"},
        {"type": "reasoning", "summary": [{"type": "summary_text", "text": "a@example.com"}]},
        {"type": "function_call", "name": "f", "arguments": "{}"},
    ]
    response = await model._fetch_response(None, original, ModelSettings())
    assert response.n == 1 and len(seen_inputs) == 2
    assert len(original) == 3  # caller's list is never mutated in place
    assert all(item.get("type") != "reasoning" for item in seen_inputs[1])

    # Without reasoning items in input, the 4003 rejection propagates immediately (no blind resend).
    seen_inputs.clear()
    async def always_reject(self, system_instructions, inp, settings, *args, stream=False, **kwargs):
        seen_inputs.append(inp)
        raise litellm.APIError(
            403,
            '{"code":"4003","result":"unauthorized_access_rejected: ","rejected_fields":["ReqBody.messages.<#>1.content"]}',
            model="m", llm_provider="deepseek",
        )

    monkeypatch.setattr(LitellmModel, "_fetch_response", always_reject)
    with pytest.raises(litellm.APIError):
        await model._fetch_response(None, original, ModelSettings())
    assert len(seen_inputs) == 1

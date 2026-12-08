"""Native tools work across Chat Completions and Responses with host execution and budgets intact."""

from contextlib import nullcontext
from types import SimpleNamespace
from typing import Literal, Optional
import asyncio
import inspect
import json

from agents import Agent, ModelSettings, RunConfig, SQLiteSession
from agents.exceptions import MaxTurnsExceeded
from agents.extensions.models.litellm_model import LitellmModel
from agents.items import ModelResponse
from agents.models.interface import Model, ModelTracing
from agents.usage import Usage
from openai import AsyncOpenAI
from openai.types.responses import ResponseFunctionToolCall, ResponseOutputMessage, ResponseOutputText
import httpx
import litellm
import pytest

from src.gen import GenConfig
from src.gen.query_gen import QueryGen
from src.gen.query_gen.execute import bound_history
from src.tools.tool_manager import ToolManager
from src.tools.tool_schema import build_schema_from_fn
from src.tools.native_tools import build_tools
from src.tools.tool_validation import _is_allowed_param_type
from src.utils.mapping import PROVIDER_MAPPING
from src.utils.litellm import DegenGuardLitellmModel, DegenGuardResponsesModel
from src.utils.tool_result import is_tool_error


SCHEMA = {"type": "function", "function": {
    "name": "env_read", "description": "Read the current record.",
    "parameters": {"type": "object", "properties": {}},
}}


def _gen(api_mode="chat_completions"):
    gen = object.__new__(QueryGen)
    gen.config = GenConfig(api_mode=api_mode, max_tokens=65536, connection_max_retries=0)
    gen.logger = SimpleNamespace(track_model=lambda model: None, run_in_flight=nullcontext)
    gen._request_gate = asyncio.Semaphore(1)
    return gen


@pytest.fixture
def replay_manager(tmp_path):
    source = b'''from pydantic import BaseModel
from src.utils.decorator import tool

class Config(BaseModel):
    reads: int = 0

class Env:
    def __init__(self, config: dict = {}):
        self.config = Config(**config)

    @tool
    def read(self) -> dict:
        """Read the record and count the observation."""
        self.config.reads += 1
        return self.config.model_dump()

TOOL_CLASS = Env
DATABASE_SCHEMA = [Config]
'''
    path = tmp_path / "Env.py"
    path.write_bytes(source)
    manager = ToolManager(builtin_config_path="")
    try:
        assert manager.register_server("Env", str(path), source_code=source)
        yield manager
    finally:
        manager.shutdown()


@pytest.mark.parametrize("api_mode,expected", [
    ("chat_completions", DegenGuardLitellmModel),
    ("responses", DegenGuardResponsesModel),
])
@pytest.mark.parametrize("provider", ["deepseek", "openai"])
def test_api_mode_selects_transport_independently_of_model(monkeypatch, api_mode, provider, expected):
    monkeypatch.setenv(f"{provider.upper()}_MODEL", "deepseek/fake" if provider == "deepseek" else "fake")
    monkeypatch.setenv(f"{provider.upper()}_API_KEY", "test")
    monkeypatch.setenv(f"{provider.upper()}_BASE_URL", "http://unused/v1")
    gen = _gen(api_mode)
    model = gen._load_model(provider)
    assert isinstance(model, expected)
    settings = gen.agent_model_settings("propose")
    assert settings.max_tokens == 65536
    if api_mode == "chat_completions":
        assert settings.extra_body["reasoning_effort"] == "high"
        assert model.should_replay_reasoning_content is None
        if provider == "openai":
            assert model.model == "openai/fake"
    else:
        assert settings.reasoning.effort == "high"
        assert settings.parallel_tool_calls is False


def test_decorated_tool_only_advertises_public_signature():
    def list_notices(learner_id: str, **kwargs: Optional[str]) -> dict:
        """List notices by learner.

        Args:
            learner_id: Learner identifier.
            kwargs: Unrecognized filters, refused by the tool.
        """
        return {}

    sig = inspect.signature(list_notices)
    list_notices.__signature__ = sig.replace(parameters=[sig.parameters["learner_id"]])
    schema = build_schema_from_fn(list_notices).function.parameters
    assert list(schema.properties) == ["learner_id"]
    assert schema.required == ["learner_id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["deepseek", "openai"])
async def test_sdk_serializes_dynamic_function_schemas_to_litellm_tools(monkeypatch, provider):
    sent = {}

    def read_records(ids: list[str], weights: dict[str, float], rows: list[list[int]],
                     extra: list | None = None) -> dict:
        """Read matching records.

        Args:
            ids: Record identifiers.
            weights: Numeric weight by identifier.
            rows: Integer rows.
            extra: Optional additional values.

        Returns:
            Object with data (record array) and next_cursor (string or null).
        """
        return {}

    schema = build_schema_from_fn(read_records, "env_read").model_dump(exclude_none=True)
    async def complete(**kwargs):
        sent.update(kwargs)
        return litellm.ModelResponse(choices=[{"index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": "done"}}])

    monkeypatch.setattr(litellm, "acompletion", complete)
    gen = _gen()
    tools = build_tools([schema], lambda call: "unused")
    await LitellmModel._fetch_response(
        DegenGuardLitellmModel(model=f"{provider}/fake"), "instruction", "read", gen.agent_model_settings("propose"),
        tools, None, [], None, ModelTracing.DISABLED,
    )
    function = sent["tools"][0]["function"]
    assert function["name"] == "env_read"
    parameters = function["parameters"]
    assert parameters["properties"]["ids"]["items"] == {"type": "string"}
    assert parameters["properties"]["weights"]["additionalProperties"] == {"type": "number"}
    assert parameters["properties"]["rows"]["items"] == {"type": "array", "items": {"type": "integer"}}
    assert parameters["properties"]["extra"]["type"] == ["array", "null"]
    assert parameters["properties"]["extra"]["nullable"] is True
    assert parameters["required"] == ["ids", "weights", "rows"]
    assert "return" not in function
    assert sent["max_tokens"] == 65536


@pytest.mark.asyncio
@pytest.mark.parametrize("api_mode", ["chat_completions", "responses"])
async def test_gpt_transports_send_native_tools_and_replay_their_results(monkeypatch, api_mode):
    requests, calls = [], []
    responses_api = api_mode == "responses"

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        assert request.url.path == ("/v1/responses" if responses_api else "/v1/chat/completions")
        assert payload["tools"][0]["type"] == "function"
        function = payload["tools"][0] if responses_api else payload["tools"][0]["function"]
        assert function["name"] == "env_read"
        assert function["parameters"] == SCHEMA["function"]["parameters"]
        instructions = payload.get("instructions", "") if responses_api else "\n".join(
            str(item["content"]) for item in payload["messages"] if item["role"] == "system")
        assert "Inspect the business record." in instructions
        assert "env_read" not in instructions and "Read the current record." not in instructions
        if responses_api:
            assert payload["reasoning"]["effort"] == "high"
            assert "frequency_penalty" not in payload and "presence_penalty" not in payload
        else:
            # LiteLLM omits these unsupported GPT parameters when they are zero.
            assert payload.get("frequency_penalty", 0) == payload.get("presence_penalty", 0) == 0
        if len(requests) == 1:
            output = [{"type": "function_call", "name": "env_read", "arguments": "{}", "call_id": "call_1"}]
        else:
            if responses_api:
                assert any(item.get("type") == "function_call_output" and item["call_id"] == "call_1"
                           and item["output"] == "record" for item in payload["input"])
            else:
                assert any(item.get("role") == "tool" and item["tool_call_id"] == "call_1"
                           and item["content"] == "record" for item in payload["messages"])
            output = [{"type": "message", "id": "answer", "role": "assistant", "status": "completed",
                       "content": [{"type": "output_text", "text": "<done>true</done>", "annotations": []}]}]
        if not responses_api:
            delta = ({"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                                      "function": {"name": "env_read", "arguments": "{}"}}]}
                     if len(requests) == 1 else {"content": "<done>true</done>"})
            chunk = {"id": f"chat_{len(requests)}", "object": "chat.completion.chunk", "created": 0,
                     "model": "gpt-6.1-sol-algorithm", "choices": [{"index": 0, "delta": {"role": "assistant", **delta},
                     "finish_reason": "tool_calls" if len(requests) == 1 else "stop"}],
                     "usage": {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11}}
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")
        response = {"id": f"response_{len(requests)}", "object": "response", "created_at": 0,
                    "model": "gpt-6.1-sol", "status": "completed", "output": output,
                    "usage": {"input_tokens": 10, "output_tokens": 1, "total_tokens": 11}}
        event = {"type": "response.completed", "sequence_number": 0, "response": response}
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text=f"event: response.completed\ndata: {json.dumps(event)}\n\n")

    gen = _gen(api_mode)
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        async with AsyncOpenAI(api_key="test", base_url="http://unused/v1", http_client=http) as client:
            settings = gen.agent_model_settings("propose")
            if responses_api:
                model = DegenGuardResponsesModel(model="gpt-6.1-sol", openai_client=client)
            else:
                async def send(_client, request, **kwargs):
                    response = respond(request)
                    response.request = request
                    return response

                monkeypatch.setattr(httpx.AsyncClient, "send", send)
                model = DegenGuardLitellmModel(model="openai/gpt-6.1-sol-algorithm",
                                             api_key="test", base_url="http://unused/v1")
            agent = Agent(name="GPTProbe", instructions="Inspect the business record.", model=model, model_settings=settings)
            session = SQLiteSession("gpt-native-tools")
            try:
                def execute(call):
                    calls.append(call)
                    return "record"

                agent = gen._bind_tools(agent, [SCHEMA], execute)
                first = await gen._run_agent(agent, input="inspect", session=session)
                pending, reason = gen._handle_agent_output([], first, "")
                assert pending == [] and reason is None and len(calls) == 1
                second = await gen._run_agent(agent, input=pending, session=session)
                assert second.final_output == "<done>true</done>"
                assert len(calls) == 1 and len(requests) == 2
            finally:
                session.close()


class ToolThenAnswer(Model):
    def __init__(self):
        self.inputs = []

    async def get_response(self, system_instructions, input, model_settings, tools, *args, **kwargs):
        self.inputs.append(input)
        assert [tool.name for tool in tools] == ["env_read"]
        if len(self.inputs) == 1:
            items = [ResponseFunctionToolCall(type="function_call", name="env_read", arguments="{}", call_id="call_1")]
        else:
            items = [ResponseOutputMessage(type="message", id="answer", role="assistant", status="completed",
                content=[ResponseOutputText(type="output_text", text="<done>true</done>", annotations=[])])]
        return ModelResponse(output=items, usage=Usage(requests=1), response_id=None)

    async def stream_response(self, *args, **kwargs):
        raise AssertionError("Runner should use get_response")
        yield


class UnknownToolThenAnswer(ToolThenAnswer):
    def __init__(self, bad_name, *, repeat=False):
        super().__init__()
        self.bad_name, self.repeat = bad_name, repeat

    async def get_response(self, *args, **kwargs):
        response = await super().get_response(*args, **kwargs)
        turn = len(self.inputs)
        if self.repeat or turn <= 2:
            response.output = [ResponseFunctionToolCall(
                type="function_call", name=self.bad_name if self.repeat or turn == 1 else "env_read",
                arguments="{}", call_id=f"call_{turn}",
            )]
        return response


@pytest.mark.asyncio
@pytest.mark.parametrize("api_mode", ["chat_completions", "responses"])
@pytest.mark.parametrize("bad_name", ["env_get", "proposal", 'env_read" string="true'])
async def test_unknown_native_tool_returns_error_and_allows_correction(api_mode, bad_name):
    gen = _gen(api_mode)
    model, calls = UnknownToolThenAnswer(bad_name), []
    agent = Agent(name="Propose", model=model)
    session = SQLiteSession("native-unknown-tool")
    run_config = RunConfig(model_settings=gen.agent_model_settings("propose"))

    def execute(call):
        calls.append(call.name)
        return "record"

    agent = gen._bind_tools(agent, [SCHEMA], execute)
    try:
        first = await gen._run_agent(agent, input="inspect", session=session,
            run_config=run_config, max_turns=3)
        pending, reason = gen._handle_agent_output(
            [], first, "",
        )
        assert pending == [] and reason is None and calls == ["env_read"]
        assert any(item.get("type") == "function_call_output" and item.get("call_id") == "call_1"
                   and is_tool_error(item.get("output", "")) for item in model.inputs[1])
        second = await gen._run_agent(agent, input=pending, session=session, max_turns=3)
        assert second.final_output == "<done>true</done>"
        assert len(model.inputs) == 3 and calls == ["env_read"]
        assert run_config.tool_not_found_behavior == "raise_error"
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("api_mode", ["chat_completions", "responses"])
async def test_unknown_native_tool_can_correct_directly_to_a_final_answer(api_mode):
    class UnknownThenFinal(ToolThenAnswer):
        async def get_response(self, *args, **kwargs):
            response = await super().get_response(*args, **kwargs)
            if len(self.inputs) == 1:
                response.output[0].name = "proposal"
            return response

    gen, model = _gen(api_mode), UnknownThenFinal()
    session = SQLiteSession("native-unknown-tool-final")
    try:
        agent = gen._bind_tools(Agent(name="Propose", model=model), [SCHEMA],
            lambda call: pytest.fail("Unknown tool executed"))
        output = await gen._run_agent(agent, input="inspect", session=session, max_turns=3)
        trajectory = []
        pending, reason = gen._handle_agent_output(
            trajectory, output, "",
        )
        assert output.final_output == "<done>true</done>" and len(model.inputs) == 2
        assert pending is None and reason == "assistant_final"
        assert sum(step.get("content") == output.final_output for step in trajectory) == 1
        assert is_tool_error(trajectory[1]["tools"][0]["result"])
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("api_mode", ["chat_completions", "responses"])
async def test_repeated_unknown_native_tools_still_hit_the_sdk_turn_limit(api_mode):
    gen = _gen(api_mode)
    model = UnknownToolThenAnswer("env_get", repeat=True)
    session = SQLiteSession("native-unknown-tool-limit")
    try:
        with pytest.raises(MaxTurnsExceeded):
            await gen._run_agent(gen._bind_tools(Agent(name="Propose", model=model), [SCHEMA],
                lambda call: pytest.fail("Unknown tool executed")), input="inspect", session=session, max_turns=3)
        assert len(model.inputs) == 3
        assert any(is_tool_error(item.get("output", "")) for item in await session.get_items()
                   if item.get("type") == "function_call_output")
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("api_mode", ["chat_completions", "responses"])
async def test_bad_gateway_resumes_persisted_native_tools_without_executing_twice(api_mode):
    class BadGatewayOnce(ToolThenAnswer):
        async def get_response(self, *args, **kwargs):
            if len(self.inputs) == 1:
                self.inputs.append(args[1] if len(args) > 1 else kwargs["input"])
                raise litellm.BadGatewayError("502 Bad Gateway", model="m", llm_provider="deepseek")
            return await super().get_response(*args, **kwargs)

    gen = _gen(api_mode)
    gen.config.connection_max_retries = 1
    gen.config.connection_retry_delay = 0
    gen.logger.logger = SimpleNamespace(warning=lambda *args: None)
    model, calls = BadGatewayOnce(), []

    def execute(call):
        calls.append(call)
        return "record"

    agent = Agent(name="Propose", model=model, tools=build_tools([SCHEMA], execute))
    session = SQLiteSession("native-502-resume")
    try:
        result = await gen._run_agent(agent, input="inspect", session=session)
        assert result.final_output == "<done>true</done>"
        assert len(calls) == 1 and len(model.inputs) == 3
        assert model.inputs[1] == model.inputs[2]
        assert sum(item.get("role") == "user" for item in model.inputs[2]) == 1
        assert sum(item.get("type") == "function_call_output" for item in model.inputs[2]) == 1
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("api_mode", ["chat_completions", "responses"])
async def test_native_batch_executes_once_and_preserves_full_evidence_but_caps_session_result(api_mode):
    gen = _gen(api_mode)
    model = ToolThenAnswer()
    agent = Agent(name="Propose", model=model)
    session = SQLiteSession("native-exactly-once")
    calls = []

    def execute(call):
        calls.append(call)
        return "r" * 100

    agent = gen._bind_tools(agent, [SCHEMA], execute)
    try:
        first = await gen._run_agent(agent, input="inspect", session=session,
            shown_result=lambda value: value[:10])
        assert len(calls) == 1 and calls[0].call_id == "call_1"
        trajectory = []
        resume, reason = gen._handle_agent_output(
            trajectory, first, "",
        )
        assert resume == [] and reason is None
        assert trajectory[-1]["tools"][0]["result"] == "r" * 100
        items = await session.get_items()
        assert [item["output"] for item in items if item.get("type") == "function_call_output"] == ["r" * 10]
        second = await gen._run_agent(agent, input=resume, session=session)
        assert second.final_output == "<done>true</done>" and len(calls) == 1
        assert any(item.get("output") == "r" * 10 for item in model.inputs[1])
    finally:
        session.close()


@pytest.mark.asyncio
async def test_native_history_bounds_results_without_losing_call_ids_or_arguments():
    session = SQLiteSession("native-bounds")
    items = [{"role": "user", "content": "keep this contract"},
             {"type": "function_call", "name": "env_read", "arguments": "{}", "call_id": "call_1"},
             {"type": "function_call_output", "call_id": "call_1", "output": "r" * 5000},
             {"type": "function_call", "name": "env_read", "arguments": "{}", "call_id": "call_2"},
             {"type": "function_call_output", "call_id": "call_2", "output": "fresh record"}]
    try:
        await session.add_items(items)
        assert await bound_history(session, [], 1000) == 1
        kept = await session.get_items()
        assert kept[:2] == items[:2]
        assert kept[2]["call_id"] == "call_1" and "Earlier result omitted" in kept[2]["output"]
        assert kept[-2:] == items[-2:]
    finally:
        session.close()


@pytest.mark.asyncio
async def test_native_history_does_not_replace_a_short_result_with_a_longer_notice():
    session = SQLiteSession("native-short-result")
    items = [{"role": "user", "content": "contract" * 200},
             {"type": "function_call", "name": "env_read", "arguments": "{}", "call_id": "call_1"},
             {"type": "function_call_output", "call_id": "call_1", "output": "ok"}]
    try:
        await session.add_items(items)
        assert await bound_history(session, [], 1000) == 0
        assert await session.get_items() == items
    finally:
        session.close()


@pytest.mark.asyncio
async def test_native_history_keeps_an_oversized_latest_round_and_warns(caplog):
    session = SQLiteSession("native-reasoning")
    thought = {"type": "reasoning", "id": "reason_1",
               "summary": [{"type": "summary_text", "text": "r" * 6000}]}
    items = [{"role": "user", "content": "contract"}, thought,
             {"type": "function_call", "name": "env_read", "arguments": "{}", "call_id": "call_1"},
             {"type": "function_call_output", "call_id": "call_1", "output": "r" * 5000}]
    try:
        await session.add_items(items)
        # An undersized budget must not delete or truncate required protocol items.
        assert await bound_history(session, [], 5000) == 0
        kept = await session.get_items()
        assert kept[1] == thought
        assert kept[2] == items[2]
        assert kept[3] == items[3]
        assert "budget 5000" in caplog.text
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments", ['[]', '"text"', '{broken'])
async def test_non_object_arguments_never_open_a_public_world(arguments, replay_manager):
    from src.gen.query_gen.execute import _call_public_tool

    clients = {}
    tools = build_tools([SCHEMA], lambda call: _call_public_tool(
        replay_manager, clients, {"Env": {"reads": 0}}, {"Env"}, "invalid", call.name, call.arguments,
    ))
    result = await tools[0].on_invoke_tool(SimpleNamespace(tool_call_id="call_1"), arguments)
    assert is_tool_error(result) and not clients and not replay_manager._clients


@pytest.mark.parametrize("optional", [False, True])
def test_allowed_complex_unions_preserve_their_schema_branches(optional):
    def choose(value: Literal["food", "craft"] | list[str]) -> dict:
        """Choose a kind or specific records.

        Args:
            value: One kind or a list of record identifiers.
        """
        return {}

    if optional:
        choose.__annotations__["value"] |= None
    assert _is_allowed_param_type(choose.__annotations__["value"])
    function = build_schema_from_fn(choose).model_dump(exclude_none=True)["function"]
    value = function["parameters"]["properties"]["value"]
    assert "type" not in value
    assert value["anyOf"] == [
        {"type": "string", "enum": ["food", "craft"]},
        {"type": "array", "items": {"type": "string"}},
    ] + ([{"type": "null"}] if optional else [])
    assert value.get("nullable", False) is optional
    assert function["parameters"]["required"] == ["value"]


def test_nested_optional_wire_values_pass_standard_json_schema():
    from jsonschema import Draft202012Validator

    def receive_quote(terms: dict[str, int | list[str] | None], service: Optional[Literal["table"]]) -> dict:
        """Receive the restaurant's terms.

        Args:
            terms: Prices, applicable diets and optional table data.
            service: Selected service, or null for a delivery.
        """
        return {}

    schema = build_schema_from_fn(receive_quote).function.parameters.model_dump(exclude_none=True)
    validator = Draft202012Validator(schema)
    wire = {"terms": {"diet_codes": ["vegan"], "table_id": None, "food_minor": 8400}, "service": None}
    assert validator.is_valid(wire)
    assert not validator.is_valid({"terms": wire["terms"]})  # 可传 null 的必填参数仍不能省略。
    assert not validator.is_valid({**wire, "service": "delivery"})
    assert not validator.is_valid({**wire, "terms": {"diet_codes": [7]}})




def test_text_null_for_a_nullable_parameter_arrives_as_json_null():
    def import_record(record_id: str, supersedes_id: Optional[str] = None) -> dict:
        """Import a record.

        Args:
            record_id: The record.
            supersedes_id: The replaced record, or null on the original.
        """
        return {"record_id": record_id, "supersedes_id": supersedes_id}

    manager = object.__new__(ToolManager)
    manager._tool_schemas = {"lab_import_record": build_schema_from_fn(import_record, "lab_import_record")}
    manager._clients = {"Lab-1": {"tools": {"import_record": import_record}}}
    result = json.loads(manager.call_tool("Lab-1", "lab_import_record", {"record_id": "null", "supersedes_id": "null"}))
    assert result == {"record_id": "null", "supersedes_id": None} # Only nullable parameters change




@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("provider", ["deepseek", "deepseek-hpc4"])
async def test_hpc4_relay_sse_text_and_tool_arguments(monkeypatch, stream, provider):
    text = "é—中"
    on_wire = text.encode("utf-8").decode("latin-1")
    expected = text if provider == "deepseek-hpc4" else on_wire
    args = json.dumps({"label": on_wire}, ensure_ascii=False)
    value = SimpleNamespace(content=on_wire, reasoning_content=on_wire,
                            tool_calls=[SimpleNamespace(function=SimpleNamespace(arguments=args))])
    async def chunks():
        yield SimpleNamespace(choices=[SimpleNamespace(delta=value)])
    async def fetch(*args, **kwargs):
        return None, chunks()
    monkeypatch.setattr(LitellmModel, "_fetch_response", fetch)
    monkeypatch.setattr(litellm, "stream_chunk_builder", lambda items: SimpleNamespace(
        choices=[SimpleNamespace(message=items[0].choices[0].delta)], usage=SimpleNamespace(prompt_tokens=1)))
    model_key, api_key, url_key = PROVIDER_MAPPING[provider]
    for k, v in ((model_key, "openai/example"), (api_key, "test"), (url_key, "http://localhost")):
        monkeypatch.setenv(k, v)
    model = _gen()._load_model(provider)
    result = await model._fetch_response(None, [], ModelSettings(), stream=stream)
    if stream:
        _, events = result
        tested = [item.choices[0].delta async for item in events][0]
    else:
        tested = result.choices[0].message
    assert tested.content == tested.reasoning_content == expected
    assert json.loads(tested.tool_calls[0].function.arguments)["label"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("api_mode", ["chat_completions", "responses"])
async def test_async_batches_execute_in_source_order_and_pause_once_each(monkeypatch, api_mode):
    import src.gen as gen_module

    class BatchModel(ToolThenAnswer):
        async def get_response(self, system_instructions, input, model_settings, tools, *args, **kwargs):
            self.inputs.append(input)
            turn = len(self.inputs)
            if turn <= 2:
                items = [ResponseFunctionToolCall(
                    type="function_call", name="env_read", arguments="{}", call_id=f"batch-{turn}-{index}",
                ) for index in range(3)]
            else:
                items = [ResponseOutputMessage(type="message", id="answer", role="assistant", status="completed",
                    content=[ResponseOutputText(type="output_text", text="done", annotations=[])])]
            return ModelResponse(output=items, usage=Usage(requests=1), response_id=None)

    pauses, order = [], []
    original_pause = gen_module.pause_after_tools

    def pause(context, results):
        pauses.append(len(results))
        return original_pause(context, results)

    monkeypatch.setattr(gen_module, "pause_after_tools", pause)
    active = False

    async def execute(call):
        nonlocal active
        assert not active, "another call started before the previous call completed"
        active = True
        order.append(("start", call.call_id))
        await asyncio.sleep(0)
        order.append(("end", call.call_id))
        active = False
        return call.call_id

    gen, model = _gen(api_mode), BatchModel()
    original = Agent(name="BatchProbe", instructions="Read the business record.", model=model)
    agent = gen._bind_tools(original, [SCHEMA], execute)
    assert original.tools == [] and len(agent.tools) == 1
    session = SQLiteSession("native-async-batches")
    try:
        pending = "inspect"
        trajectory = []
        for turn in (1, 2):
            output = await gen._run_agent(agent, input=pending, session=session)
            pending, reason = gen._handle_agent_output(trajectory, output, "")
            assert pending == [] and reason is None
            assert len(model.inputs) == turn and pauses == [3] * turn
        output = await gen._run_agent(agent, input=pending, session=session)
        assert gen._handle_agent_output(trajectory, output, "") == (None, "assistant_final")
        assert pauses == [3, 3] and len(model.inputs) == 3
        expected = [f"batch-{turn}-{index}" for turn in (1, 2) for index in range(3)]
        assert order == [(phase, call_id) for call_id in expected for phase in ("start", "end")]
        assert [tool["call_id"] for step in trajectory if step["role"] == "tool" for tool in step["tools"]] == expected
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("api_mode", ["chat_completions", "responses"])
@pytest.mark.parametrize("pseudo_call", [
    '<tool_call>{"name":"env_read","arguments":{}}</tool_call>',
    '<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="env_read"></｜｜DSML｜｜ invoke></｜｜DSML｜｜ calls>',
])
async def test_native_textual_pseudo_call_gets_feedback_without_execution(api_mode, pseudo_call):
    from src.gen.prompts import TOOL_PARSE_ERROR

    class TextModel(ToolThenAnswer):
        async def get_response(self, system_instructions, input, model_settings, tools, *args, **kwargs):
            self.inputs.append(input)
            text = pseudo_call if len(self.inputs) == 1 else "done"
            return ModelResponse(output=[ResponseOutputMessage(type="message", id=str(len(self.inputs)),
                role="assistant", status="completed", content=[ResponseOutputText(
                    type="output_text", text=text, annotations=[])])], usage=Usage(requests=1), response_id=None)

    gen, model = _gen(api_mode), TextModel()
    agent = gen._bind_tools(Agent(name="TextProbe", model=model), [SCHEMA],
                            lambda call: pytest.fail("Textual pseudo-call executed"))
    session = SQLiteSession("native-text-pseudo-call")
    trajectory = []
    try:
        first = await gen._run_agent(agent, input="inspect", session=session)
        pending, reason = gen._handle_agent_output(trajectory, first, "")
        assert pending == TOOL_PARSE_ERROR and reason is None
        assert trajectory[-1] == {"role": "user", "content": TOOL_PARSE_ERROR}
        second = await gen._run_agent(agent, input=pending, session=session)
        assert gen._handle_agent_output(trajectory, second, "") == (None, "assistant_final")
        assert any(item.get("role") == "user" and item.get("content") == TOOL_PARSE_ERROR for item in model.inputs[1])
        assert not any(item.get("type") == "function_call_output" for item in await session.get_items())
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("api_mode", ["chat_completions", "responses"])
@pytest.mark.parametrize("name,arguments", [
    ("env_get", "{}"), ("env_read", "[]"), ("env_read", "{broken"),
])
async def test_corrected_native_rejections_replay_without_state_divergence(api_mode, name, arguments, replay_manager):
    from src.gen.query_gen.execute import _call_public_tool, replay_public_calls

    class CorrectedCall(UnknownToolThenAnswer):
        async def get_response(self, *args, **kwargs):
            response = await super().get_response(*args, **kwargs)
            if len(self.inputs) == 1:
                response.output[0].arguments = arguments
            return response

    gen, manager = _gen(api_mode), replay_manager
    opening, clients = {"Env": {"reads": 0}}, {}
    model = CorrectedCall(name)
    agent = gen._bind_tools(Agent(name="ReplayProbe", model=model), [SCHEMA],
        lambda call: _call_public_tool(manager, clients, opening, {"Env"}, "live", call.name, call.arguments))
    session = SQLiteSession("native-corrected-replay")
    trajectory, pending = [], "inspect"
    try:
        for _ in range(3):
            output = await gen._run_agent(agent, input=pending, session=session)
            pending, reason = gen._handle_agent_output(trajectory, output, "")
            if pending is None:
                break
        assert reason == "assistant_final"
        final = {"Env": manager.close_client(clients["Env"])}
        assert final == {"Env": {"reads": 1}}
        rejected = next(step["tools"][0]["result"] for step in trajectory if step["role"] == "tool")
        assert is_tool_error(rejected)
        assert replay_public_calls(manager, opening, ["Env"], "replay", trajectory, final, 3) == ""
        assert not manager._clients
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("api_mode", ["chat_completions", "responses"])
@pytest.mark.parametrize("arguments", ["[]", "{broken"])
async def test_repeated_invalid_arguments_preserve_live_replay_warnings(api_mode, arguments, replay_manager):
    from src.gen.query_gen.execute import _call_public_tool, _fused_result, replay_public_calls

    class RepeatedThenCorrected(ToolThenAnswer):
        async def get_response(self, *args, **kwargs):
            response = await super().get_response(*args, **kwargs)
            turn = len(self.inputs)
            if turn <= 4:
                response.output = [ResponseFunctionToolCall(
                    type="function_call", name="env_read", arguments=arguments if turn <= 3 else "{}",
                    call_id=f"call_{turn}",
                )]
            return response

    gen, model = _gen(api_mode), RepeatedThenCorrected()
    opening, clients, repetitions = {"Env": {"reads": 0}}, {}, {}

    def call_tool(call):
        result = _call_public_tool(replay_manager, clients, opening, {"Env"}, "live", call.name, call.arguments)
        return _fused_result(repetitions, 3, call.name, call.arguments, result)

    agent = gen._bind_tools(Agent(name="RepeatProbe", model=model), [SCHEMA], call_tool)
    session = SQLiteSession("native-repeat-replay")
    trajectory, pending = [], "inspect"
    try:
        for turn in range(5):
            output = await gen._run_agent(agent, input=pending, session=session)
            pending, reason = gen._handle_agent_output(trajectory, output, "")
            if turn < 3:
                assert not clients and not replay_manager._clients
        assert pending is None and reason == "assistant_final"
        results = [tool["result"] for step in trajectory if step["role"] == "tool" for tool in step["tools"]]
        assert results[0] == results[1] and is_tool_error(results[0])
        assert results[2].startswith("[Repeated result]") and results[2].endswith(results[0])
        assert max(repetitions.values()) == 3
        final = {"Env": replay_manager.close_client(clients["Env"])}
        assert final == {"Env": {"reads": 1}}
        assert replay_public_calls(replay_manager, opening, ["Env"], "replay", trajectory, final, 3) == ""
        assert not replay_manager._clients
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("general_limit,expected_rounds", [(40, 24), (7, 7)])
async def test_propose_cloned_native_agent_enforces_round_limit_and_finalizes_without_tools(
        replay_manager, tmp_path, general_limit, expected_rounds):
    from src.gen import GenContextManager, GenLogger
    from src.gen.query_gen.propose import propose
    from src.gen.query_gen.query import Event, Phase, Scenario, Task
    from src.gen.query_gen.run import QueryGenConfig, QueryGenContext
    from src.gen.task_contract import TaskCheck, TaskSpec

    class UntilToolFree(ToolThenAnswer):
        model = "deepseek/offline-round-limit"

        async def get_response(self, system_instructions, input, model_settings, tools, *args, **kwargs):
            self.inputs.append(input)
            if tools:
                assert [tool.name for tool in tools] == ["env_read"]
                items = [ResponseFunctionToolCall(type="function_call", name="env_read", arguments="{}",
                                                 call_id=f"read_{len(self.inputs)}")]
            else:
                text = '<proposal>{"rejection":{"reason":"inaccessible_evidence","evidence":"The public API cannot complete the requested write."}}</proposal>'
                items = [ResponseOutputMessage(type="message", id="answer", role="assistant", status="completed",
                    content=[ResponseOutputText(type="output_text", text=text, annotations=[])])]
            return ModelResponse(output=items, usage=Usage(requests=1, input_tokens=1, output_tokens=1,
                                                          total_tokens=2), response_id=None)

    gen = _gen()
    gen.config = QueryGenConfig(max_propose_steps=24, max_interaction_steps=general_limit,
                               max_plan_calls=min(28, general_limit), max_history_chars=0, max_tool_result_chars=0)
    gen.context_manager = GenContextManager()
    gen.logger = GenLogger(tmp_path)
    gen.tool_manager = replay_manager
    gen._active_envs = lambda _context: ["Env"]
    model = UntilToolFree()
    gen.propose_agent = Agent(name="ProposeAgent", model=model)
    context = QueryGenContext(config=gen.config, id=f"cloned-cap-{general_limit}", scenarios=[Scenario(
        start_time="2026-07-20T22:00:00Z", state={"Env": {"reads": 0}},
        phases=[Phase(id="phase_1", event=Event(description="Inspect the available record"))],
    )], assistant_tools=[{"type": "function", "function": {
        "name": "env_read", "description": "Inspect the record.",
        "parameters": {"type": "object", "properties": {}},
    }}])
    context.start_turn()
    task = Task(spec=TaskSpec("Complete a public write", "Inspect available capability", [], [
        TaskCheck("write", "subgoal", "Complete the write", "state", "Write is absent"),
    ]))
    try:
        result = await propose(gen, context, task, sub_id="proposal")
        assert result["rejection"]["reason"] == "inaccessible_evidence"
        assert task.construction["exploration"]["tool_calls"] == expected_rounds
        assert len(model.inputs) == expected_rounds + 1
        assert gen.propose_agent.tools == []
        assert context.current_turn.init_state == {"Env": {"reads": 0}}
        execution = gen.logger.logs[context.id]["proposal"][0]["execution"]
        assert execution["tool_rounds"] == expected_rounds
        assert execution["step_limit"] == expected_rounds
        assert execution["sdk_requests"] == expected_rounds + 1
        assert execution["termination_reason"] == "assistant_final"
        assert task.construction["exploration"]["runs"] == [execution]
    finally:
        gen.context_manager.close_session(context.id)

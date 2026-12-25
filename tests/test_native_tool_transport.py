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
from src.tools.tool_template import NativeToolTemplate, get_template
from src.tools.tool_validation import _is_allowed_param_type
from src.utils.decorator import ContextOverflowError
from src.utils.mapping import PROVIDER_MAPPING
from src.utils.litellm import DegenGuardLitellmModel, DegenGuardResponsesModel


SCHEMA = {"type": "function", "function": {
    "name": "env_read", "description": "Read the current record.",
    "parameters": {"type": "object", "properties": {}},
}}


def _gen(family="Native"):
    gen = object.__new__(QueryGen)
    gen.config = GenConfig(model_family=family, max_tokens=65536, connection_max_retries=0)
    gen.template = get_template(family)
    gen.logger = SimpleNamespace(track_model=lambda model: None, run_in_flight=nullcontext)
    gen._request_gate = asyncio.Semaphore(1)
    return gen


@pytest.mark.parametrize("family,provider,expected", [
    ("Native", "deepseek", DegenGuardLitellmModel),
    ("Native", "openai", DegenGuardLitellmModel),
    ("DeepSeek-V4", "deepseek", DegenGuardLitellmModel),
    ("gpt-6.1-sol", "openai", DegenGuardResponsesModel),
])
def test_native_tools_do_not_select_the_responses_transport(monkeypatch, family, provider, expected):
    monkeypatch.setenv(f"{provider.upper()}_MODEL", "deepseek/fake" if provider == "deepseek" else "fake")
    monkeypatch.setenv(f"{provider.upper()}_API_KEY", "test")
    monkeypatch.setenv(f"{provider.upper()}_BASE_URL", "http://unused/v1")
    gen = _gen(family)
    model = gen._load_model(provider, replay_reasoning=False)
    assert isinstance(model, expected)
    settings = gen.agent_model_settings("propose")
    assert settings.max_tokens == 65536
    if expected is DegenGuardLitellmModel:
        assert settings.extra_body["reasoning_effort"] == "high"
        if provider == "openai":
            assert model.model == "openai/fake"
        if family == "Native":
            assert model.should_replay_reasoning_content is None
            assert gen.template.build_system("instruction", [SCHEMA]) == "instruction"
        else:
            assert not model.should_replay_reasoning_content(None)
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
    tools = gen.template.build_tools([schema], lambda call: "unused")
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
@pytest.mark.parametrize("family", ["Native", "gpt-6.1-sol"])
async def test_gpt_transports_send_native_tools_and_replay_their_results(monkeypatch, family):
    requests, calls = [], []
    responses_api = family == "gpt-6.1-sol"

    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        assert request.url.path == ("/v1/responses" if responses_api else "/v1/chat/completions")
        assert payload["tools"][0]["type"] == "function"
        function = payload["tools"][0] if responses_api else payload["tools"][0]["function"]
        assert function["name"] == "env_read"
        assert function["parameters"] == SCHEMA["function"]["parameters"]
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

    gen = _gen(family)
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
            agent = Agent(name="GPTProbe", model=model, model_settings=settings)
            session = SQLiteSession("gpt-native-tools")
            try:
                def execute(call):
                    calls.append(call)
                    return "record"

                first = await gen._run_agent(agent, input="inspect", session=session,
                                             tool_schemas=[SCHEMA], call_tool=execute)
                pending, reason = gen._handle_agent_output([], first, "", execute)
                assert pending == [] and reason is None and len(calls) == 1
                second = await gen._run_agent(agent, input=pending, session=session,
                                              tool_schemas=[SCHEMA], call_tool=execute)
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
@pytest.mark.parametrize("family", ["Native", "gpt-6.1-sol"])
@pytest.mark.parametrize("bad_name", ["env_get", "proposal", 'env_read" string="true'])
async def test_unknown_native_tool_returns_error_and_allows_correction(family, bad_name):
    gen = _gen(family)
    model, calls = UnknownToolThenAnswer(bad_name), []
    agent = Agent(name="Propose", model=model)
    session = SQLiteSession("native-unknown-tool")
    run_config = RunConfig(model_settings=gen.agent_model_settings("propose"))

    def execute(call):
        calls.append(call.name)
        return "record"

    try:
        first = await gen._run_agent(agent, input="inspect", session=session,
            tool_schemas=[SCHEMA], call_tool=execute, run_config=run_config, max_turns=3)
        pending, reason = gen._handle_agent_output(
            [], first, "", lambda call: pytest.fail("Native call executed twice"),
        )
        assert pending == [] and reason is None and calls == ["env_read"]
        assert any(item.get("type") == "function_call_output" and item.get("call_id") == "call_1"
                   and "not found" in item.get("output", "") for item in model.inputs[1])
        second = await gen._run_agent(agent, input=pending, session=session,
            tool_schemas=[SCHEMA], call_tool=execute, max_turns=3)
        assert second.final_output == "<done>true</done>"
        assert len(model.inputs) == 3 and calls == ["env_read"]
        assert run_config.tool_not_found_behavior == "raise_error"
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("family", ["Native", "gpt-6.1-sol"])
async def test_unknown_native_tool_can_correct_directly_to_a_final_answer(family):
    class UnknownThenFinal(ToolThenAnswer):
        async def get_response(self, *args, **kwargs):
            response = await super().get_response(*args, **kwargs)
            if len(self.inputs) == 1:
                response.output[0].name = "proposal"
            return response

    gen, model = _gen(family), UnknownThenFinal()
    session = SQLiteSession("native-unknown-tool-final")
    try:
        output = await gen._run_agent(Agent(name="Propose", model=model), input="inspect", session=session,
            tool_schemas=[SCHEMA], call_tool=lambda call: pytest.fail("Unknown tool executed"), max_turns=3)
        trajectory = []
        pending, reason = gen._handle_agent_output(
            trajectory, output, "", lambda call: pytest.fail("Native call executed twice"),
        )
        assert output.final_output == "<done>true</done>" and len(model.inputs) == 2
        assert pending is None and reason == "assistant_final"
        assert sum(step.get("content") == output.final_output for step in trajectory) == 1
        assert "not found" in trajectory[1]["tools"][0]["result"]
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("family", ["Native", "gpt-6.1-sol"])
async def test_repeated_unknown_native_tools_still_hit_the_sdk_turn_limit(family):
    gen = _gen(family)
    model = UnknownToolThenAnswer("env_get", repeat=True)
    session = SQLiteSession("native-unknown-tool-limit")
    try:
        with pytest.raises(MaxTurnsExceeded):
            await gen._run_agent(Agent(name="Propose", model=model), input="inspect", session=session,
                tool_schemas=[SCHEMA], call_tool=lambda call: pytest.fail("Unknown tool executed"),
                max_turns=3)
        assert len(model.inputs) == 3
        assert any("not found" in item.get("output", "") for item in await session.get_items()
                   if item.get("type") == "function_call_output")
    finally:
        session.close()


@pytest.mark.asyncio
async def test_bad_gateway_resumes_persisted_native_tools_without_executing_twice():
    class BadGatewayOnce(ToolThenAnswer):
        async def get_response(self, *args, **kwargs):
            if len(self.inputs) == 1:
                self.inputs.append(args[1] if len(args) > 1 else kwargs["input"])
                raise litellm.BadGatewayError("502 Bad Gateway", model="m", llm_provider="deepseek")
            return await super().get_response(*args, **kwargs)

    gen = _gen()
    gen.config.connection_max_retries = 1
    gen.config.connection_retry_delay = 0
    gen.logger.logger = SimpleNamespace(warning=lambda *args: None)
    model, calls = BadGatewayOnce(), []

    def execute(call):
        calls.append(call)
        return "record"

    agent = Agent(name="Propose", model=model, tools=gen.template.build_tools([SCHEMA], execute))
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
@pytest.mark.parametrize("family", ["Native", "gpt-6.1-sol"])
async def test_native_batch_executes_once_and_preserves_full_evidence_but_caps_session_result(family):
    gen = _gen(family)
    model = ToolThenAnswer()
    agent = Agent(name="Propose", model=model)
    session = SQLiteSession("native-exactly-once")
    calls = []

    def execute(call):
        calls.append(call)
        return "r" * 100

    try:
        first = await gen._run_agent(agent, input="inspect", session=session,
            tool_schemas=[SCHEMA], call_tool=execute, shown_result=lambda value: value[:10])
        assert len(calls) == 1 and calls[0].call_id == "call_1"
        trajectory = []
        resume, reason = gen._handle_agent_output(
            trajectory, first, "", lambda call: pytest.fail("Host executed a native call twice"),
        )
        assert resume == [] and reason is None
        assert trajectory[-1]["tools"][0]["result"] == "r" * 100
        items = await session.get_items()
        assert [item["output"] for item in items if item.get("type") == "function_call_output"] == ["r" * 10]
        second = await gen._run_agent(agent, input=resume, session=session,
            tool_schemas=[SCHEMA], call_tool=execute)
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
        assert await bound_history(session, NativeToolTemplate.tool_parser, [], 1000) == 1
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
        with pytest.raises(ContextOverflowError, match="budget 1000"):
            await bound_history(session, NativeToolTemplate.tool_parser, [], 1000)
        assert await session.get_items() == items
    finally:
        session.close()


@pytest.mark.asyncio
async def test_native_history_blocks_oversized_request_without_corrupting_latest_round():
    session = SQLiteSession("native-reasoning")
    thought = {"type": "reasoning", "id": "reason_1",
               "summary": [{"type": "summary_text", "text": "r" * 6000}]}
    items = [{"role": "user", "content": "contract"}, thought,
             {"type": "function_call", "name": "env_read", "arguments": "{}", "call_id": "call_1"},
             {"type": "function_call_output", "call_id": "call_1", "output": "r" * 5000}]
    try:
        await session.add_items(items)
        # An undersized budget must not delete or truncate required protocol items.
        with pytest.raises(ContextOverflowError, match="budget 5000"):
            await bound_history(session, NativeToolTemplate.tool_parser, [], 5000)
        kept = await session.get_items()
        assert kept[1] == thought
        assert kept[2] == items[2]
        assert kept[3] == items[3]
    finally:
        session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments", ['[]', '"text"', '{broken'])
async def test_non_object_arguments_never_reach_the_toolmanager_callback(arguments):
    tools = NativeToolTemplate.build_tools([SCHEMA], lambda call: pytest.fail("Invalid input executed"))
    result = await tools[0].on_invoke_tool(SimpleNamespace(tool_call_id="call_1"), arguments)
    assert "error" in result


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




@pytest.mark.parametrize("annotation,valid,invalid", [
    (Literal["food", "craft"] | list[str], ["food", "craft", [], ["record"]], ["other", [7], {}]),
    (Literal[1, 2] | str, [1, 2, "record"], [3, False, []]),
    (list[str] | list[int], [["record"], [7], []], [[True], ["record", 7], {}]),
    (dict[str, list[str]] | int, [{"ids": ["record"]}, {}, 7], [{"ids": [7]}, {"ids": "record"}, "7"]),
    (list[list[Literal["food"] | int]], [[["food", 7]], []], [[["craft"]], [[False]], [7]]),
    (dict[str, list[str] | None], [{"ids": ["record"]}, {"ids": None}], [{"ids": [7]}, {"ids": 7}]),
    (Optional[Literal["food", "craft"] | list[str]], [None, "food", ["record"]], ["other", [7], {}]),
    (str | int | bool, ["record", 7, True], [None, [], {}]),
    (Optional[list], [None, [], [7, "record"]], [7, {}]),
])
def test_published_union_schemas_validate_parameter_contracts(annotation, valid, invalid):
    from jsonschema import Draft202012Validator

    def choose(value) -> dict:
        """Choose a value.

        Args:
            value: The selection.
        """
        return {}

    choose.__annotations__["value"] = annotation
    schema = build_schema_from_fn(choose).function.parameters.model_dump(exclude_none=True)
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)
    for value in valid:
        assert validator.is_valid({"value": value}), (annotation, value, schema)
    for value in invalid:
        assert not validator.is_valid({"value": value}), (annotation, value, schema)
    assert not validator.is_valid({})


def test_union_schema_repair_preserves_documentation_formats_and_defaults():
    from typing import Annotated

    from jsonschema import Draft202012Validator
    from pydantic import Field

    def choose(value: Literal["food", "craft"] | list[str], service: str = "table",
               extra: Optional[list] = None,
               date: Annotated[Optional[str], Field(json_schema_extra={"format": "date"})] = None) -> dict:
        """Choose a documented selection.

        Args:
            value: A kind or record identifiers.
            service: The service. (choices: ["table", "delivery"])
            extra: Optional extra values.
            date: Optional selection date.

        Returns:
            The selected record.
        """
        return {}

    function = build_schema_from_fn(choose).model_dump(exclude_none=True)["function"]
    schema = function["parameters"]
    assert function["description"] == "Choose a documented selection.\n\nReturns:\nThe selected record."
    assert "return" not in function
    assert schema["required"] == ["value"]
    assert schema["properties"]["value"]["description"] == "A kind or record identifiers."
    assert schema["properties"]["service"]["description"] == "The service."
    assert schema["properties"]["service"]["enum"] == ["table", "delivery"]
    assert schema["properties"]["date"]["format"] == "date"
    assert schema["properties"]["date"]["nullable"] is True
    validator = Draft202012Validator(schema)
    assert validator.is_valid({"value": "food"})
    assert validator.is_valid({"value": ["record"], "extra": [7], "date": None})
    assert not validator.is_valid({"value": "food", "service": "other"})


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

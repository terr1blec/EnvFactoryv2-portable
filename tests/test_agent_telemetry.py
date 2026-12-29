"""Agent-run telemetry through real SDK runs, LiteLLM streaming and HTTP-level provider mocks."""

import asyncio
import json
import re
import shutil
from types import SimpleNamespace

import httpx
import pytest
from agents import Agent, function_tool

from src.analysis.task_quality_report import build_report, render_markdown
from src.gen import Gen, GenConfig
from src.utils import provenance, telemetry
from src.utils.decorator import retry
from src.utils.litellm import DegenGuardLitellmModel, DegenGuardResponsesModel

MODEL = "openai/telemetry-probe"
PRICES = {MODEL: {"currency": "CNY", "input": 2.0, "cached_input": 0.5, "output": 8.0}}
API_KEY = "sk-telemetry-secret-key-0001"
BASE_URL = "http://gateway.invalid/v1/tenant-path"
PROMPT = "PRIVATE-PROMPT-TEXT"
UUID_HEX = re.compile(r"^[0-9a-f]{32}$")


def _chunk(content=None, *, usage=None, finish=None, tool_call=None):
    delta = {"role": "assistant"}
    if content is not None:
        delta["content"] = content
    if tool_call is not None:
        delta["tool_calls"] = [{"index": 0, "id": "call_1", "type": "function",
                                "function": {"name": tool_call, "arguments": "{}"}}]
    chunk = {"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "telemetry-probe",
             "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    if usage is not None:
        chunk["usage"] = usage
    return chunk


def _usage(prompt, completion, cached=None, reasoning=None):
    usage = {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}
    if cached is not None:
        usage["prompt_tokens_details"] = {"cached_tokens": cached}
    if reasoning is not None:
        usage["completion_tokens_details"] = {"reasoning_tokens": reasoning}
    return usage


def reply(content, usage=None, *, tool_call=None):
    """A complete SSE completion; `usage=None` is a provider that omits usage."""
    chunks = [_chunk(content, tool_call=tool_call),
              _chunk(finish="tool_calls" if tool_call else "stop")]
    if usage is not None:
        chunks.append({**_chunk(), "choices": [], "usage": usage})
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
    return lambda request: httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)


def status(code, message="provider failure"):
    return lambda request: httpx.Response(code, json={"error": {"message": message, "type": "error", "code": code}})


def connect_error(request):
    raise httpx.ConnectError("connection refused", request=request)


class _BrokenStream(httpx.AsyncByteStream):
    """Sends one chunk, then the connection drops mid-generation."""

    async def __aiter__(self):
        yield f"data: {json.dumps(_chunk('partial'))}\n\n".encode()
        raise httpx.ReadError("connection reset mid-stream")


def broken_stream(request):
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=_BrokenStream())


class Wire:
    """Replaces the HTTP client: each provider request takes the next scripted response."""

    def __init__(self, monkeypatch, *handlers):
        self.handlers = list(handlers)
        self.bodies = []

        async def send(_client, request, **_kwargs):
            self.bodies.append(json.loads(request.content))
            response = self.handlers.pop(0)(request)
            if asyncio.iscoroutine(response):
                response = await response
            response.request = request
            return response

        monkeypatch.setattr(httpx.AsyncClient, "send", send)


def _turn_tool() -> str:
    """Return a record."""
    return "record"


class Probe(Gen):
    """A minimal Gen whose stages use the shared runtime: _run_agent, _run_stage and @retry."""

    def load_models(self):
        self.model = DegenGuardLitellmModel(model=MODEL, api_key=API_KEY, base_url=BASE_URL)
        self.logger.track_model(self.model)

    def load_agents(self):
        settings = self.agent_model_settings("Probe")
        self.probe_agent = Agent(name="Probe", model=self.model, model_settings=settings)
        self.tool_agent = Agent(name="ToolProbe", model=self.model, model_settings=settings,
                                tools=[function_tool(_turn_tool)])

    def gen(self):
        raise NotImplementedError

    @retry("probe_agent")
    async def probe(self, context, *, sub_id="Probe"):
        return await self._run_stage(self.probe_agent, id=context.id, sub_id=sub_id, context=context,
                                     build_prompt=lambda: PROMPT, tags=("answer",))

    @retry("tool_agent")
    async def tool_probe(self, context, *, sub_id="ToolProbe"):
        return await self._run_stage(self.tool_agent, id=context.id, sub_id=sub_id, context=context,
                                     build_prompt=lambda: PROMPT, tags=("answer",), max_turns=1)


def _probe(tmp_path, *, prices=PRICES, retries=2, **overrides):
    config = GenConfig(model_family="Native", max_tokens=16384, connection_max_retries=retries,
                       connection_retry_delay=0, prices=prices, log_folder=str(tmp_path / "log"), **overrides)
    return Probe(config)


def _rows(gen, log_id, kind="agent_run"):
    return [row for row in gen.logger.logs.get(log_id, {}).get(telemetry.BUCKET, []) if row["kind"] == kind]


def _assert_sanitized(payload):
    text = json.dumps(payload)
    for secret in (API_KEY, "gateway.invalid", "tenant-path", PROMPT):
        assert secret not in text


async def _run(gen, log_id="life-1", input=PROMPT, agent=None):
    return await gen._run_agent(agent or gen.probe_agent, input=input, context=SimpleNamespace(id=log_id))


async def test_rate_limit_retry_records_each_attempt_with_configured_cost(monkeypatch, tmp_path):
    wire = Wire(monkeypatch, status(429, "slow down"), reply("<answer>ok</answer>", _usage(1000, 50, 400, 20)))
    gen = _probe(tmp_path)

    await _run(gen)

    [run] = _rows(gen, "life-1")
    assert len(wire.bodies) == 2
    assert run["outcome"] == "ok" and run["stage"] == "Probe" and run["agent"] == "Probe"
    assert run["retries"] == {"rate_limit": 1}
    assert UUID_HEX.match(run["run_id"]) and run["started_at"].endswith("Z") and run["duration_seconds"] >= 0
    failed, kept = run["requests"]
    assert (failed["outcome"], failed["error"], failed["usage"], failed["cost"]) == ("error", "rate_limit", None, None)
    assert kept["usage"] == {"prompt_tokens": 1000, "completion_tokens": 50, "cache_hit_tokens": 400, "reasoning_tokens": 20}
    assert kept["price"] == {"currency": "CNY", "input": 2.0, "cached_input": 0.5, "output": 8.0}
    assert kept["cost"] == pytest.approx((600 * 2.0 + 400 * 0.5 + 50 * 8.0) / 1e6)
    assert kept["currency"] == "CNY" and kept["model"] == MODEL
    assert len({failed["request_id"], kept["request_id"], run["run_id"]}) == 3
    _assert_sanitized(run)


async def test_network_and_server_errors_are_separate_retry_categories(monkeypatch, tmp_path):
    Wire(monkeypatch, connect_error, status(500), reply("done", _usage(10, 2)))
    gen = _probe(tmp_path)

    await _run(gen)

    [run] = _rows(gen, "life-1")
    assert run["retries"] == {"network": 1, "server_error": 1}
    assert [r["error"] for r in run["requests"]] == ["network", "server_error", None]


async def test_exhausted_run_persists_a_failure_only_scope(monkeypatch, tmp_path):
    Wire(monkeypatch, status(503), status(503))
    gen = _probe(tmp_path, retries=1)

    with pytest.raises(Exception):
        await _run(gen)

    snapshot = json.loads((tmp_path / "log" / "in_progress" / "life-1.json").read_text())
    assert set(snapshot) == {telemetry.BUCKET}, "no Gen.log ran, yet the failed run is on disk"
    [run] = snapshot[telemetry.BUCKET]
    assert run["outcome"] == "error" and run["error_type"] == "ServiceUnavailableError"
    assert run["retries"] == {"server_error": 1}
    assert [r["outcome"] for r in run["requests"]] == ["error", "error"]


async def test_cancelled_run_persists_its_scope_and_in_flight_request(monkeypatch, tmp_path):
    started = asyncio.Event()

    async def hang(request):
        started.set()
        await asyncio.Event().wait()

    Wire(monkeypatch, hang)
    gen = _probe(tmp_path)
    task = asyncio.create_task(_run(gen))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    snapshot = json.loads((tmp_path / "log" / "in_progress" / "life-1.json").read_text())
    [run] = snapshot[telemetry.BUCKET]
    assert (run["outcome"], run["error_type"]) == ("cancelled", "CancelledError")
    [request] = run["requests"]
    assert (request["outcome"], request["usage"], request["cost"]) == ("cancelled", None, None)


async def test_missing_provider_usage_stays_unknown_although_litellm_estimates_it(monkeypatch, tmp_path):
    Wire(monkeypatch, reply("a reply long enough for LiteLLM to estimate tokens", usage=None))
    gen = _probe(tmp_path)

    output = await _run(gen)

    assert output.context_wrapper.usage.output_tokens > 0, "the SDK sees LiteLLM's tokenizer estimate"
    [request] = _rows(gen, "life-1")[0]["requests"]
    assert request["outcome"] == "ok"
    assert (request["usage"], request["cost"]) == (None, None)


def _counts(prompt, completion, cached=None):
    return {"prompt_tokens": prompt, "completion_tokens": completion, "cache_hit_tokens": cached, "reasoning_tokens": None}


ZERO_CACHE = {"prompt_tokens_details": {"cached_tokens": 0}}


@pytest.mark.parametrize("model", [MODEL, "hosted_vllm/telemetry-probe"])  # openai.AsyncStream / LiteLLM's SSE handler
@pytest.mark.parametrize("sent,usage,cost", [
    ({"prompt_tokens": 100}, _counts(100, None), None),
    ({"prompt_tokens": 100, "completion_tokens": None}, _counts(100, None), None),
    ({"completion_tokens": 7}, _counts(None, 7), None),
    ({"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, **ZERO_CACHE}, _counts(0, 0, 0), 0.0),
    ({"prompt_tokens": 12, "completion_tokens": 0, "total_tokens": 12, **ZERO_CACHE}, _counts(12, 0, 0), 24 / 1e6),
    # Malformed counts LiteLLM itself tolerates: the reply still succeeds and the count stays unknown
    ({"prompt_tokens": -5, "completion_tokens": 3}, _counts(None, 3), None),
    ({"prompt_tokens": True, "completion_tokens": 3}, _counts(None, 3), None),
    ({"prompt_tokens": "12", "completion_tokens": 3}, _counts(None, 3), None),
    ({"prompt_tokens": 10, "completion_tokens": 3, "prompt_tokens_details": "x"}, _counts(10, 3), None),
    ("garbage", None, None),
    ([1, 2], None, None),
])
async def test_chat_usage_keeps_omitted_counts_unknown_and_reported_zeros(monkeypatch, tmp_path, model, sent, usage, cost):
    Wire(monkeypatch, reply("done", sent))
    gen = _probe(tmp_path, prices={model: PRICES[MODEL]})
    agent = Agent(name="Probe", model=DegenGuardLitellmModel(model=model, api_key=API_KEY, base_url=BASE_URL))

    output = await _run(gen, agent=agent)

    assert output.final_output == "done"
    [run] = _rows(gen, "life-1")
    assert run["outcome"] == "ok"
    [request] = run["requests"]
    assert (request["outcome"], request["usage"]) == ("ok", usage)
    assert request["cost"] == (cost if cost is None else pytest.approx(cost))


async def test_partial_stream_failure_is_an_unmeasured_attempt(monkeypatch, tmp_path):
    Wire(monkeypatch, broken_stream, reply("done", _usage(30, 3)))
    gen = _probe(tmp_path)

    await _run(gen)

    [run] = _rows(gen, "life-1")
    partial, kept = run["requests"]
    assert (partial["outcome"], partial["error"], partial["usage"]) == ("error", "network", None)
    assert kept["usage"]["prompt_tokens"] == 30
    assert run["retries"] == {"network": 1}


async def test_degenerate_resample_is_a_separate_measured_request(monkeypatch, tmp_path):
    Wire(monkeypatch, reply("abc" * 2000, _usage(100, 3000)), reply("clean", _usage(100, 5)))
    gen = _probe(tmp_path)

    output = await _run(gen)

    assert output.final_output == "clean"
    [run] = _rows(gen, "life-1")
    assert run["retries"] == {"degenerate": 1}
    assert [r["usage"]["completion_tokens"] for r in run["requests"]] == [3000, 5]


async def test_context_shrink_resend_is_its_own_request(monkeypatch, tmp_path):
    overflow = ("This model's maximum context length of 20000 tokens. However, you requested 26384 tokens "
                "(10000 tokens from the input, 16384 in the completion).")
    wire = Wire(monkeypatch, status(400, overflow), reply("done", _usage(10000, 9)))
    gen = _probe(tmp_path)

    await _run(gen)

    [run] = _rows(gen, "life-1")
    assert run["retries"] == {"context_shrink": 1}
    assert [r["outcome"] for r in run["requests"]] == ["error", "ok"]
    assert wire.bodies[1]["max_tokens"] < wire.bodies[0]["max_tokens"]


async def test_stage_retries_are_categorized_between_agent_runs(monkeypatch, tmp_path):
    overflow = ("This model's maximum context length of 20000 tokens. However, you requested 35000 tokens "
                "(18000 tokens from the input, 16384 in the completion).")
    Wire(monkeypatch,
         reply("I reasoned but wrote no block", _usage(10, 1)),  # missing tag: one nudge
         reply("still no block", _usage(10, 1)),  # nudge fails: output_format retry
         status(400, overflow),  # context overflow: fresh-session retry
         reply("<answer>ok</answer>", _usage(10, 1)))
    gen = _probe(tmp_path)

    result = await gen.probe(SimpleNamespace(id="life-1"))

    assert result["answer"] == "ok"
    events = [row["category"] for row in _rows(gen, "life-1", "retry")]
    assert events == ["missing_tag", "output_format", "context_overflow"]
    runs = _rows(gen, "life-1")
    assert [run["outcome"] for run in runs] == ["ok", "ok", "error", "ok"]
    assert runs[2]["error_type"] == "ContextOverflowError"
    _assert_sanitized(gen.logger.logs["life-1"][telemetry.BUCKET])


async def test_turn_limit_retry_is_categorized(monkeypatch, tmp_path):
    Wire(monkeypatch, reply(None, _usage(10, 1), tool_call="_turn_tool"),
         reply("<answer>ok</answer>", _usage(10, 1)))
    gen = _probe(tmp_path)

    await gen.tool_probe(SimpleNamespace(id="life-1"))

    assert [row["category"] for row in _rows(gen, "life-1", "retry")] == ["max_turns"]
    assert [run["error_type"] for run in _rows(gen, "life-1")] == ["MaxTurnsExceeded", ""]


async def test_concurrent_runs_on_one_model_keep_their_own_requests(monkeypatch, tmp_path):
    arrived = {"alpha": asyncio.Event(), "beta": asyncio.Event()}

    async def respond(request):
        name = "alpha" if "alpha" in request.content.decode() else "beta"
        arrived[name].set()
        await arrived["beta" if name == "alpha" else "alpha"].wait()  # Both requests are in flight together
        return reply(name, _usage(111 if name == "alpha" else 222, 1))(request)

    Wire(monkeypatch, respond, respond)
    gen = _probe(tmp_path)

    await asyncio.gather(_run(gen, "life-a", "alpha task"), _run(gen, "life-b", "beta task"))

    [alpha] = _rows(gen, "life-a")
    [beta] = _rows(gen, "life-b")
    assert [r["usage"]["prompt_tokens"] for r in alpha["requests"]] == [111]
    assert [r["usage"]["prompt_tokens"] for r in beta["requests"]] == [222]


FULL_RESPONSES_USAGE = {"input_tokens": 40, "output_tokens": 4, "total_tokens": 44,
                        "input_tokens_details": {"cached_tokens": 8}, "output_tokens_details": {"reasoning_tokens": 2}}


@pytest.mark.parametrize("sent,usage,cost", [
    (FULL_RESPONSES_USAGE, {"prompt_tokens": 40, "completion_tokens": 4, "cache_hit_tokens": 8, "reasoning_tokens": 2},
     (32 * 2.0 + 8 * 0.5 + 4 * 8.0) / 1e6),
    (None, None, None),
    ({"input_tokens": 40}, {"prompt_tokens": 40, "completion_tokens": None, "cache_hit_tokens": None,
                            "reasoning_tokens": None}, None),
    ({"input_tokens": None, "output_tokens": 4}, {"prompt_tokens": None, "completion_tokens": 4,
                                                  "cache_hit_tokens": None, "reasoning_tokens": None}, None),
    ({"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "input_tokens_details": {"cached_tokens": 0}},
     {"prompt_tokens": 0, "completion_tokens": 0, "cache_hit_tokens": 0, "reasoning_tokens": None}, 0.0),
    ({"input_tokens": -3, "output_tokens": True}, None, None),  # Malformed counts the SDK itself tolerates
])
async def test_responses_transport_records_usage_as_reported(tmp_path, sent, usage, cost):
    from openai import AsyncOpenAI

    def respond(request):
        response = {"id": "r", "object": "response", "created_at": 0, "model": "probe", "status": "completed",
                    "output": [{"type": "message", "id": "m", "role": "assistant", "status": "completed",
                                "content": [{"type": "output_text", "text": "done", "annotations": []}]}]}
        if sent is not None:
            response["usage"] = sent
        event = {"type": "response.completed", "sequence_number": 0, "response": response}
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text=f"event: response.completed\ndata: {json.dumps(event)}\n\n")

    gen = _probe(tmp_path, prices={"probe-responses": PRICES[MODEL]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        async with AsyncOpenAI(api_key=API_KEY, base_url=BASE_URL, http_client=http, max_retries=0) as client:
            agent = Agent(name="Responder", model=DegenGuardResponsesModel(model="probe-responses", openai_client=client))
            output = await _run(gen, agent=agent)

    assert output.final_output == "done"
    [request] = _rows(gen, "life-1")[0]["requests"]
    assert (request["outcome"], request["usage"]) == ("ok", usage)
    assert request["cost"] == (cost if cost is None else pytest.approx(cost))


async def test_unconfigured_prices_leave_new_generation_unpriced(monkeypatch, tmp_path):
    Wire(monkeypatch, reply("<answer>ok</answer>", _usage(1000, 10)))
    gen = _probe(tmp_path, prices={})

    await gen.probe(SimpleNamespace(id="life-1"))

    [request] = _rows(gen, "life-1")[0]["requests"]
    assert request["usage"]["prompt_tokens"] == 1000
    assert (request["price"], request["cost"], request["currency"]) == (None, None, None)
    [entry] = gen.logger.logs["life-1"]["Probe"]
    assert entry["usage"]["cost"] is None, "the built-in estimate table must not price new runs"


def test_unknown_cache_tokens_price_only_when_cache_rate_equals_input():
    flat = telemetry.parse_prices({"m": {"currency": "USD", "input": 1, "output": 2}})["m"]
    tiered = telemetry.parse_prices(PRICES)[MODEL]
    assert telemetry.cost(flat, 1000, None, 10) == pytest.approx((1000 + 20) / 1e6)
    assert telemetry.cost(tiered, 1000, None, 10) is None
    assert telemetry.cost(None, 1000, 0, 10) is None
    assert telemetry.cost(tiered, 1000, 1001, 10) is None


@pytest.mark.parametrize("prices", [
    {"m": {"input": 1, "output": 1}},
    {"m": {"currency": "USD", "input": -1, "output": 1}},
    {"m": {"currency": "USD", "input": 1, "output": 1, "cache": 1}},
    {"m": {"currency": "", "input": 1, "output": 1}},
    ["m"],
])
def test_invalid_price_tables_are_rejected(prices):
    with pytest.raises(ValueError):
        GenConfig(prices=prices)


def test_shared_gen_yaml_configures_no_prices():
    config = Gen.load_config(GenConfig, "configs/gen/gen.yaml")
    assert config.prices == {}


def _batch(tmp_path):
    batch = tmp_path / "tasks" / "batch_1"
    batch.mkdir(parents=True)
    (batch / "run.json").write_text("{}")
    return batch


async def test_report_unions_snapshots_finals_and_copies_without_double_counting(monkeypatch, tmp_path):
    batch = _batch(tmp_path)
    Wire(monkeypatch,
         status(429), reply("<answer>a</answer>", _usage(100, 10, 40)),  # run 1: retried, priced
         reply("step one", _usage(200, 20, 0)), reply("step two", _usage(300, 30, 0)),  # runs 2-3: one merged summary
         reply("<answer>b</answer>", usage=None),  # run 4: provider omitted usage
         status(503), status(503))  # run 5: failure-only scope
    gen = _probe(tmp_path, retries=1)
    gen.logger.task_logs["life-1"] = batch / "logs"
    context = SimpleNamespace(id="life-1")

    await gen.probe(context)
    first_dump = await gen.dump_log("life-1", "first")
    gen.logger.reset_run("life-1", "Merged", gen.probe_agent)
    for text in ("one", "two"):
        output = await _run(gen, input=text)
        await gen.log(id="life-1", sub_id="Merged", agent=gen.probe_agent, output=output, aggregate=True)
    gen.logger.flush_run("life-1", "Merged")
    output = await _run(gen)
    await gen.log(id="life-1", sub_id="Late", agent=gen.probe_agent, output=output)
    with pytest.raises(Exception):
        await _run(gen)
    stage = batch / "logs" / "Probe"
    snapshot = stage / "in_progress" / "life-1.json"
    stale_copy = json.loads(snapshot.read_text())
    await gen.dump_log("life-1", "second")
    assert not snapshot.exists()
    # A stale snapshot left beside the finals, and a copy of the first final in another root
    snapshot.parent.mkdir(exist_ok=True)
    snapshot.write_text(json.dumps(stale_copy))
    copies = tmp_path / "copied_logs" / "Probe"
    copies.mkdir(parents=True)
    shutil.copy(stage / first_dump, copies / first_dump)
    finals = sorted(stage.glob("*.json"))
    assert len(finals) == 2 and any(telemetry.BUCKET in json.loads(p.read_text()) for p in finals)

    report = build_report([batch], log_roots=[tmp_path / "copied_logs"])
    usage = report["cost_and_speed"]
    ledger = usage["telemetry"]["totals"]
    assert ledger["agent_runs"] == 5 and ledger["outcomes"] == {"error": 1, "ok": 4}
    assert ledger["requests"] == 7 and ledger["requests_failed"] == 3
    assert ledger["requests_missing_usage"] == 4 and ledger["requests_missing_usage_ok"] == 1
    assert ledger["tokens"]["prompt_tokens"]["observed_sum"] == 600
    assert ledger["tokens"]["total_tokens"]["total"]["status"] == "unknown"
    assert ledger["retries"] == {"rate_limit": 1, "server_error": 1}
    assert ledger["cost"]["observed_by_currency"]["CNY"] == pytest.approx(
        (60 * 2 + 40 * 0.5 + 10 * 8 + 200 * 2 + 20 * 8 + 300 * 2 + 30 * 8) / 1e6)
    assert ledger["cost"]["total"]["status"] == "unknown"
    assert usage["totals"]["usage_records"] == 0, "ledger-backed summaries never reach legacy totals"
    assert usage["telemetry"]["ledger_backed_summaries_excluded"] >= 3
    assert usage["agent_wall_seconds"]["status"] == "known"
    assert usage["retries"] == {"status": "known", "value": {"rate_limit": 1, "server_error": 1}, "reason": ""}
    [row] = usage["telemetry"]["by_stage_agent"]
    assert (row["stage"], row["agent"], row["agent_runs"]) == ("Probe", "Probe", 5)
    assert "Agent-run telemetry" in render_markdown(report)
    _assert_sanitized([json.loads(p.read_text()).get(telemetry.BUCKET) for p in finals])  # Prompt logs are unchanged


async def test_rapid_log_dumps_do_not_overwrite_a_previous_bucket(tmp_path):
    gen = _probe(tmp_path)
    gen.logger.task_logs["life-1"] = tmp_path / "logs"
    gen.logger.add_log("life-1", "PlanAgent", {"step": "plan"})
    first = await gen.dump_log("life-1")
    gen.logger.add_log("life-1", "SeedAgent", {"step": "seed"})
    second = await gen.dump_log("life-1")
    assert first != second
    folder = gen.logger.folder("life-1")
    assert json.loads((folder / first).read_text())["PlanAgent"] == [{"step": "plan"}]
    assert json.loads((folder / second).read_text())["SeedAgent"] == [{"step": "seed"}]


async def test_report_prices_a_fully_measured_ledger(monkeypatch, tmp_path):
    batch = _batch(tmp_path)
    Wire(monkeypatch, reply("<answer>a</answer>", _usage(1000, 100, 500)))
    gen = _probe(tmp_path)
    gen.logger.task_logs["life-1"] = batch / "logs"

    await gen.probe(SimpleNamespace(id="life-1"))
    await gen.dump_log("life-1")

    totals = build_report([batch])["cost_and_speed"]["telemetry"]["totals"]
    assert totals["tokens"]["total_tokens"]["total"] == {"status": "known", "value": 1100, "reason": ""}
    assert totals["cost"]["total"]["value"] == {"CNY": pytest.approx((500 * 2 + 500 * 0.5 + 100 * 8) / 1e6)}


def test_legacy_logs_keep_unknown_timing_and_retries_alongside_new_ledger(tmp_path):
    batch = _batch(tmp_path)
    stage = batch / "logs" / "QueryGen"
    stage.mkdir(parents=True)
    legacy = {"model": "deepseek/deepseek-v4-flash", "requests": 2, "prompt_tokens": 100, "completion_tokens": 10,
              "reasoning_tokens": 0, "total_tokens": 110, "cache_hit_tokens": 0, "cache_miss_tokens": 100, "cost": 0.5}
    (stage / "old.json").write_text(json.dumps({"Agent": [{"agent": "Old", "usage": legacy}]}))

    only_legacy = build_report([batch])["cost_and_speed"]
    assert only_legacy["totals"]["total_tokens"]["total"]["value"] == 110
    assert only_legacy["agent_wall_seconds"]["status"] == "unknown"
    assert only_legacy["retries"]["status"] == "unknown"
    assert only_legacy["telemetry"]["totals"]["agent_runs"] == 0
    assert only_legacy["telemetry"]["totals"]["tokens"]["total_tokens"]["total"]["status"] == "unknown"
    assert only_legacy["telemetry"]["totals"]["cost"]["total"]["status"] == "unknown"
    assert only_legacy["per_exported_valid_task"]["cost"]["status"] == "unknown"

    run = {"kind": "agent_run", "schema": 1, "run_id": "a" * 32, "stage": "QueryGen", "agent": "New",
           "started_at": "2026-01-01T00:00:00.000Z", "ended_at": "2026-01-01T00:00:02.000Z", "duration_seconds": 2.0,
           "outcome": "ok", "error_type": "", "retries": {},
           "requests": [{"request_id": "b" * 32, "model": MODEL, "outcome": "ok", "error": None,
                         "usage": telemetry.usage(5, 1), "price": None, "cost": None, "currency": None}]}
    (stage / "new.json").write_text(json.dumps({telemetry.BUCKET: [run]}))
    mixed = build_report([batch])["cost_and_speed"]
    assert mixed["totals"]["total_tokens"]["total"]["value"] == 110, "legacy totals are unchanged"
    assert mixed["agent_wall_seconds"]["status"] == "unknown", "legacy records still have no wall time"
    assert mixed["telemetry"]["totals"]["wall_seconds"]["value"] == 2.0
    assert mixed["telemetry"]["totals"]["cost"]["total"]["status"] == "unknown"


def test_conflicting_duplicate_rows_are_reported_and_counted_once(tmp_path):
    batch = _batch(tmp_path)
    stage = batch / "logs" / "QueryGen"
    stage.mkdir(parents=True)
    event = telemetry.retry_row("QueryGen", "Judge", "output_format")
    (stage / "a.json").write_text(json.dumps({telemetry.BUCKET: [event]}))
    (stage / "b.json").write_text(json.dumps({telemetry.BUCKET: [{**event, "category": "max_turns"}]}))

    report = build_report([batch])
    assert report["cost_and_speed"]["telemetry"]["totals"]["retries"] == {"output_format": 1}
    assert any("conflicting telemetry row" in issue["reason"] for issue in report["input_issues"])


def test_provenance_omits_full_urls_and_secret_values(monkeypatch, tmp_path):
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://user:pw@api.example.com/v1/tenant?key=abc")
    monkeypatch.setattr("sys.argv", ["run_gen.py", "--api-key", "sk-live-0123456789abcdef", "--max_tokens", "5",
                                     "--endpoint=https://api.example.com/private/path", "--auth_token=xyz"])
    provenance.run_record.cache_clear()
    try:
        record = provenance.run_record()
    finally:
        provenance.run_record.cache_clear()
    assert record["env"]["DEEPSEEK_BASE_URL"] == "https://api.example.com"
    assert record["argv"] == ["run_gen.py", "--api-key", "[redacted]", "--max_tokens", "5",
                              "--endpoint=https://api.example.com", "--auth_token=[redacted]"]

    path = tmp_path / "run.json"
    with pytest.raises(RuntimeError):
        with provenance.recorded("probe", GenConfig(prices=PRICES), record_path=path):
            raise RuntimeError(f"POST {BASE_URL}?token=1 failed with Bearer {API_KEY}")
    saved = json.loads(path.read_text())
    assert saved["error_message"] == "POST http://gateway.invalid failed with [redacted]"
    assert saved["configs"]["GenConfig"]["prices"] == telemetry.parse_prices(PRICES)
    assert saved["telemetry"] == {"schema": telemetry.SCHEMA, "log_bucket": telemetry.BUCKET}


async def test_reasoning_replay_resend_is_its_own_request(monkeypatch, tmp_path):
    from agents.models.interface import ModelTracing

    wire = Wire(monkeypatch, status(418, "unauthorized_access_rejected: reasoning_content is not allowed"),
                reply("done", _usage(20, 2)))
    gen = _probe(tmp_path)
    items = [{"type": "reasoning", "id": "rs_1", "summary": [{"type": "summary_text", "text": "earlier thought"}]},
             {"role": "user", "content": "continue"}]
    rows = []
    with telemetry.agent_run("Probe", "Probe", rows.append):
        await gen.model._fetch_response(None, items, gen.agent_model_settings("Probe"), [], None, [], None,
                                        ModelTracing.DISABLED)

    [run] = rows
    assert run["retries"] == {"reasoning_replay": 1}
    assert [r["outcome"] for r in run["requests"]] == ["error", "ok"]
    assert len(wire.bodies) == 2


async def test_native_provider_without_raw_usage_adapter_is_not_reported_as_omitting_usage(monkeypatch, tmp_path):
    def respond(request):
        events = [
            {"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant",
              "content": [], "model": "claude-probe", "usage": {"input_tokens": 10, "output_tokens": 0}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "done"}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 2}},
            {"type": "message_stop"},
        ]
        body = "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events)
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    Wire(monkeypatch, respond)
    gen = _probe(tmp_path)
    agent = Agent(name="Probe", model=DegenGuardLitellmModel(model="anthropic/claude-probe", api_key=API_KEY, base_url=BASE_URL))
    output = await _run(gen, agent=agent)

    assert output.final_output == "done"
    [request] = _rows(gen, "life-1")[0]["requests"]
    assert request["usage"] is None and request["usage_status"] == "unsupported_transport"
    assert request["cost"] is None
    gen.logger.save_progress("life-1")
    totals = build_report(log_roots=[gen.logger.log_folder])["cost_and_speed"]["telemetry"]["totals"]
    assert totals["requests_usage_unsupported"] == 1
    assert totals["requests_missing_usage_ok"] == 0

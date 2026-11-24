"""Tokens the provider bills but no run keeps must still reach the cost statistic."""

import asyncio
import json
import types
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from src.app.log_viewer import build_usage_summary, parse_log_data
from src.gen import GenLogger
from src.utils import telemetry

MODEL = "deepseek/deepseek-v4-flash"
PRICES = {MODEL: {"currency": "USD", "input": 0.15, "cached_input": 0.003, "output": 0.6}}


def _cost(prompt, cached, completion):
    return telemetry.cost(telemetry.parse_prices(PRICES)[MODEL], prompt, cached, completion)


async def _noop_sleep(_seconds):
    """Retry backoff without the wait."""
    return None


class _RunLogger:
    """Minimal GenLogger stand-in: only the in-flight guard and warnings are exercised."""

    def __init__(self):
        self.logger = SimpleNamespace(warning=lambda *a, **k: None)
        self.depth = 0

    @contextmanager
    def run_in_flight(self):
        self.depth += 1
        try:
            yield
        finally:
            self.depth -= 1


def _usage(prompt, cached, completion, reasoning=0):
    return types.SimpleNamespace(
        requests=1, input_tokens=prompt, output_tokens=completion,
        total_tokens=prompt + completion,
        input_tokens_details=types.SimpleNamespace(cached_tokens=cached),
        output_tokens_details=types.SimpleNamespace(reasoning_tokens=reasoning),
    )


class _FakeModel:
    """Stands in for DegenGuardLitellmModel's billed tally."""

    def __init__(self, name=MODEL):
        self.model = name
        self.billed = {"requests": 0, "prompt_tokens": 0, "cache_hit_tokens": 0,
                       "completion_tokens": 0, "reasoning_tokens": 0}
        self.aborted_requests = 0

    def bill(self, usage):
        self.billed["requests"] += usage.requests
        self.billed["prompt_tokens"] += usage.input_tokens
        self.billed["completion_tokens"] += usage.output_tokens
        self.billed["cache_hit_tokens"] += usage.input_tokens_details.cached_tokens
        self.billed["reasoning_tokens"] += usage.output_tokens_details.reasoning_tokens


def _run_result(usage):
    return types.SimpleNamespace(
        context_wrapper=types.SimpleNamespace(usage=usage),
        last_agent=types.SimpleNamespace(model=types.SimpleNamespace(model=MODEL)),
    )


async def _keep(logger, model, usage, id="run1"):
    """Bill a run and log it, the way a successful `_run_agent` + `log` pair does."""
    model.bill(usage)
    agent = types.SimpleNamespace(name="SolveAgent")
    summary = await logger.log_token_usage(_run_result(usage), agent)
    logger.add_log(id, "sub", {"agent": "SolveAgent", "messages": [], "usage": summary})


@pytest.mark.asyncio
async def test_discarded_responses_are_logged_and_priced(tmp_path):
    logger = GenLogger(tmp_path, prices=PRICES)
    model = _FakeModel()
    logger.track_model(model)

    await _keep(logger, model, _usage(1000, 800, 200, 150))
    # A degenerate resample, then a run aborted by its turn limit: billed, never logged
    model.bill(_usage(1000, 800, 5000, 100))
    for _ in range(3):
        model.bill(_usage(2000, 1500, 300, 200))
    model.aborted_requests += 1

    await logger.dump_log("run1", "run1.json")
    usage = json.loads((tmp_path / "run1.json").read_text())["_discarded"][0]["usage"]

    assert usage["requests"] == 4
    assert usage["prompt_tokens"] == 1000 + 3 * 2000
    assert usage["cache_hit_tokens"] == 800 + 3 * 1500
    assert usage["completion_tokens"] == 5000 + 3 * 300
    assert usage["cache_miss_tokens"] == usage["prompt_tokens"] - usage["cache_hit_tokens"]
    assert usage["cost"] == _cost(usage["prompt_tokens"], usage["cache_hit_tokens"], usage["completion_tokens"])
    assert usage["currency"] == "USD"
    assert logger.aborted_requests() == 1


@pytest.mark.asyncio
async def test_generation_without_configured_prices_leaves_cost_unknown(tmp_path):
    """The built-in estimate table never prices new generation implicitly."""
    logger = GenLogger(tmp_path)
    model = _FakeModel()
    logger.track_model(model)
    await _keep(logger, model, _usage(1000, 800, 200, 150))
    model.bill(_usage(2000, 1500, 300, 200))
    await logger.dump_log("run1", "run1.json")
    saved = json.loads((tmp_path / "run1.json").read_text())
    assert saved["sub"][0]["usage"]["cost"] is None
    assert saved["_discarded"][0]["usage"]["cost"] is None
    assert saved["_discarded"][0]["usage"]["currency"] is None


@pytest.mark.asyncio
async def test_discarded_spend_is_reported_once(tmp_path):
    logger = GenLogger(tmp_path)
    model = _FakeModel()
    logger.track_model(model)

    model.bill(_usage(1000, 0, 100))
    logger.add_log("run1", "sub", {"agent": "A", "messages": [], "usage": {}})
    await logger.dump_log("run1", "run1.json")
    assert "_discarded" in json.loads((tmp_path / "run1.json").read_text())

    # Nothing new was billed, so the next dump must not repeat it
    logger.add_log("run2", "sub", {"agent": "A", "messages": [], "usage": {}})
    await logger.dump_log("run2", "run2.json")
    assert "_discarded" not in json.loads((tmp_path / "run2.json").read_text())

    # Fresh discards land on whichever run dumps next
    model.bill(_usage(500, 0, 100))
    logger.add_log("run3", "sub", {"agent": "A", "messages": [], "usage": {}})
    await logger.dump_log("run3", "run3.json")
    third = json.loads((tmp_path / "run3.json").read_text())["_discarded"][0]["usage"]
    assert (third["prompt_tokens"], third["requests"]) == (500, 1)


@pytest.mark.asyncio
async def test_in_flight_run_is_not_counted_as_discarded(tmp_path):
    """A concurrent run bills its turns before it logs them; that gap is not a discard."""
    logger = GenLogger(tmp_path)
    model = _FakeModel()
    logger.track_model(model)

    in_flight = _usage(1000, 800, 200)
    with logger.run_in_flight():
        model.bill(in_flight)
        # Another chain finishes and dumps while this run is still going
        logger.add_log("run1", "sub", {"agent": "A", "messages": [], "usage": {}})
        await logger.dump_log("run1", "run1.json")
        assert "_discarded" not in json.loads((tmp_path / "run1.json").read_text())

    # The run lands: its spend is logged, so it is never counted as discarded
    agent = types.SimpleNamespace(name="SolveAgent")
    await logger.log_token_usage(_run_result(in_flight), agent)
    logger.add_log("run2", "sub", {"agent": "A", "messages": [], "usage": {}})
    await logger.dump_log("run2", "run2.json")
    assert "_discarded" not in json.loads((tmp_path / "run2.json").read_text())


@pytest.mark.asyncio
async def test_run_that_never_logs_is_discarded_once_it_finishes(tmp_path):
    """A run aborted by its turn limit reports exactly once, after it stops running."""
    logger = GenLogger(tmp_path)
    model = _FakeModel()
    logger.track_model(model)

    with logger.run_in_flight():
        for _ in range(3):  # turns billed, then MaxTurnsExceeded: no RunResult to log
            model.bill(_usage(2000, 1500, 300))

    logger.add_log("run1", "sub", {"agent": "A", "messages": [], "usage": {}})
    await logger.dump_log("run1", "run1.json")
    usage = json.loads((tmp_path / "run1.json").read_text())["_discarded"][0]["usage"]
    assert (usage["requests"], usage["prompt_tokens"]) == (3, 6000)


@pytest.mark.asyncio
async def test_dump_detaches_payload_before_async_write(monkeypatch, tmp_path):
    """Logs arriving during a dump remain pending for the next lifecycle-local file."""
    logger = GenLogger(tmp_path)
    logger.add_log("run1", "early", {"agent": "A", "messages": [], "usage": {}})

    class DelayedFile:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def write(self, _payload):
            logger.add_log(
                "run1",
                "late",
                {"agent": "B", "messages": [], "usage": {}},
            )

    monkeypatch.setattr("src.gen.aiofiles.open", lambda *_args, **_kwargs: DelayedFile())

    await logger.dump_log("run1", "run1.json")

    assert set(logger.logs["run1"]) == {"late"}


@pytest.mark.asyncio
async def test_viewer_total_includes_discarded_and_flags_unpriced(tmp_path):
    logger = GenLogger(tmp_path, prices=PRICES)
    model = _FakeModel()
    logger.track_model(model)

    await _keep(logger, model, _usage(1000, 800, 200, 150))
    model.bill(_usage(2000, 1500, 300, 200))
    await logger.dump_log("run1", "run1.json")

    parsed = parse_log_data(json.loads((tmp_path / "run1.json").read_text()), str(tmp_path / "run1.json"))
    _, overall = build_usage_summary(parsed, "All", "All")
    assert overall["prompt_tokens"] == 3000
    assert overall["cost"] == pytest.approx(
        _cost(1000, 800, 200) + _cost(2000, 1500, 300)
    )
    assert "unpriced" not in overall["cost_str"]

    # An entry on an unpriced model contributes nothing, so the total is a floor
    zeros = {field: 0 for field in (
        "requests", "prompt_tokens", "cache_hit_tokens", "cache_miss_tokens",
        "completion_tokens", "reasoning_tokens", "total_tokens")}
    parsed["sub_ids"]["sub"].append(
        {"agent": "Other", "messages": [], "usage": {**zeros, "model": "unknown-model", "cost": None}}
    )
    _, overall = build_usage_summary(parsed, "All", "All")
    assert overall["cost_str"].endswith("(+1 unpriced)")


@pytest.mark.asyncio
async def test_run_agent_forwards_session_once_and_resumes_from_it(monkeypatch, tmp_path):
    """A session run must reach Runner.run exactly once, and resume from persisted turns on retry."""
    from src.gen import Gen

    class _Session:
        def __init__(self):
            self.items = ["turn"]

        async def get_items(self):
            return self.items

    session = _Session()
    seen = []
    calls = {"n": 0}

    async def fake_run(agent, **kwargs):
        seen.append(dict(kwargs))
        calls["n"] += 1
        if calls["n"] == 1:
            session.items.append("partial turn")
            raise ConnectionError("dropped")
        return "result"

    monkeypatch.setattr("src.gen.Runner.run", fake_run)
    monkeypatch.setattr("src.gen.asyncio.sleep", _noop_sleep)

    class _Gen(Gen):
        def load_models(self):
            raise NotImplementedError

        def load_agents(self):
            raise NotImplementedError

        def gen(self, **overrides):
            raise NotImplementedError

    generator = object.__new__(_Gen)
    generator.config = SimpleNamespace(connection_max_retries=2, connection_retry_delay=0)
    generator._request_gate = asyncio.Semaphore(1)
    generator.logger = _RunLogger()

    result = await Gen._run_agent(
        generator, SimpleNamespace(name="PlanAgent"), input="prompt", session=session, context=None,
    )

    assert result == "result"
    # The session travels in kwargs only; a second positional copy raised TypeError before every run
    assert [kwargs["session"] for kwargs in seen] == [session, session]
    assert seen[0]["input"] == "prompt"
    assert seen[1]["input"] == [], "a run that persisted new turns must resume rather than resend"


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [OSError, asyncio.CancelledError])
async def test_failed_log_dump_retains_old_and_concurrent_records(tmp_path, monkeypatch, failure):
    logger = GenLogger(tmp_path)
    model = _FakeModel()
    logger.track_model(model)
    model.bill(_usage(1000, 0, 100))
    early = {"agent": "A", "messages": [], "usage": {}}
    late = {"agent": "B", "messages": [], "usage": {}}
    logger.add_log("run1", "sub", early)

    class FailedFile:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def write(self, _payload):
            logger.add_log("run1", "sub", late)
            raise failure("log write interrupted")

    with monkeypatch.context() as patch:
        patch.setattr("src.gen.aiofiles.open", lambda *_args, **_kwargs: FailedFile())
        with pytest.raises(failure):
            await logger.dump_log("run1", "run1.json")
    await logger.dump_log("run1", "run1.json")
    saved = json.loads((tmp_path / "run1.json").read_text())
    assert saved["sub"] == [early, late]
    assert len(saved["_discarded"]) == 1
    assert saved["_discarded"][0]["usage"]["requests"] == 1
    assert "run1" not in logger.logs

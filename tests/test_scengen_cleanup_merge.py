"""Scen cleanup attempts every collaborator and preserves the primary batch exception."""
import asyncio
from types import SimpleNamespace

import pytest

from src.gen.scen_gen import ScenGen
import src.gen.scen_gen as module
from src.gen.query_gen import QueryGenConfig
from src.gen.query_gen.query import Scenario, Turn


@pytest.fixture
def cleanup_case(tmp_path, monkeypatch):
    folder = tmp_path / "batch"
    folder.mkdir()
    trace = []
    state = SimpleNamespace(primary=None, failures={}, status_failure=None, before_chain=False,
                            pending=False, family=False, chain=None, summary_count=0)
    gen = object.__new__(ScenGen)
    gen.batch_folder = folder
    gen.config = SimpleNamespace(goal_schedule=None, writing_schedule=None, ecosystem_config_path=folder / "eco.json")
    logger = SimpleNamespace(info=lambda *_a, **_k: None, warning=lambda *_a, **_k: None,
                             exception=lambda *_a, **_k: None)
    gen.logger = SimpleNamespace(logger=logger, task_logs={})
    gen.tool_manager = SimpleNamespace(builtin_servers=[])
    gen._first_target = "A"
    gen._validate_setup = lambda: None

    def failure(name):
        trace.append(name)
        if name in state.failures:
            raise state.failures[name]

    async def dump(name):
        failure(name)

    def close(identifier):
        trace.append(("close", identifier))
        if "session" in state.failures and identifier == folder.name:
            raise state.failures["session"]

    gen.context_manager = SimpleNamespace(close_session=close)
    gen.dump_pending_logs = lambda: dump("scen_log")

    async def finalize(context, *, finalize=False):
        assert finalize is True
        failure("finalize")

    query = SimpleNamespace(config=QueryGenConfig(save_folder=folder),
                            use_task_folder=lambda *_a: None,
                            gen=finalize, dump_pending_logs=lambda: dump("query_log"),
                            grade_gen=SimpleNamespace(dump_pending_logs=lambda: dump("grade_log")))
    gen.query_gen = query

    async def prepare(_context, _registry):
        gen.ecosystem = {"environments": {"A": "Supported scope."}}

    async def run(_context, chain):
        assert _context.id == chain.id  # Plan telemetry and Seed history share one log bucket.
        state.chain = chain
        if state.pending:
            scenario = Scenario(narrative="Committed prefix.", start_time="2026-01-01T00:00:00Z")
            scenario.turns.append(Turn(start_time=scenario.start_time, init_state={}))
            chain.scenarios.append(scenario)
        if state.family:
            gen._family_result = {"variants": [{"context": SimpleNamespace(id="variant-1")},
                                                {"context": None}, {"context": SimpleNamespace(id="variant-2")}]}
        if state.primary is not None:
            raise state.primary

    gen._prepare_ecosystem = prepare
    gen._run_batch = run

    def summary(_context, chain, batch_error=None):
        state.summary_count += 1
        trace.append(("summary", batch_error))
        if "summary" in state.failures and (state.summary_count > 1 or chain is None):
            raise state.failures["summary"]

    gen._write_batch_summary = summary

    def status(_folder, **values):
        trace.append(("status", values["outcome"]))
        if values["outcome"] != "running" and state.status_failure is not None:
            raise state.status_failure

    def load(_path):
        if state.before_chain:
            raise state.primary
        return {}

    monkeypatch.setattr(module, "load_ecosystems", load)
    monkeypatch.setattr(module, "save_status", status)
    monkeypatch.setattr(module, "merge_run_metadata", lambda *_a, **_k: None)
    monkeypatch.setattr(module, "save_environment_snapshots", lambda *_a, **_k: {})
    return SimpleNamespace(gen=gen, state=state, trace=trace, folder=folder)


def assert_all_cleanup(case, *, family=False):
    assert [entry for entry in case.trace if isinstance(entry, str) and entry.endswith("_log")] == [
        "scen_log", "query_log", "grade_log"]
    closed = [entry[1] for entry in case.trace if isinstance(entry, tuple) and entry[0] == "close"]
    expected = [case.folder.name]
    if case.state.chain is not None:
        expected.append(case.state.chain.id)
    if family:
        expected.extend(["variant-1", "variant-2"])
    assert closed == list(dict.fromkeys(expected))
    assert any(isinstance(entry, tuple) and entry[0] == "summary" for entry in case.trace)


@pytest.mark.parametrize("kind", [ValueError, asyncio.CancelledError, SystemExit, KeyboardInterrupt])
@pytest.mark.parametrize("where", ["scen_log", "query_log", "grade_log", "summary", "session"])
async def test_cleanup_keeps_the_exact_primary_exception(cleanup_case, kind, where):
    case = cleanup_case
    primary = kind("primary")
    case.state.primary = primary
    case.state.failures[where] = RuntimeError("secondary")
    case.state.family = True
    with pytest.raises(kind) as caught:
        await case.gen.gen()
    assert caught.value is primary
    assert_all_cleanup(case, family=True)


@pytest.mark.parametrize("kind", [ValueError, asyncio.CancelledError])
@pytest.mark.parametrize("status_kind", [OSError, asyncio.CancelledError, KeyboardInterrupt])
async def test_status_write_cannot_replace_primary_batch_failure(cleanup_case, kind, status_kind):
    case = cleanup_case
    primary = kind("primary")
    case.state.primary = primary
    case.state.status_failure = status_kind("status unavailable")
    with pytest.raises(BaseException) as caught:
        await case.gen.gen()
    assert caught.value is primary
    assert_all_cleanup(case)


@pytest.mark.parametrize("where", ["scen_log", "finalize"])
async def test_secondary_cleanup_cancellation_keeps_original_failure(cleanup_case, where):
    case = cleanup_case
    case.state.primary = ValueError("primary")
    case.state.pending = True
    case.state.failures[where] = asyncio.CancelledError("secondary cancellation")
    with pytest.raises(ValueError) as caught:
        await case.gen.gen()
    assert caught.value is case.state.primary
    assert "finalize" in case.trace
    assert_all_cleanup(case)


@pytest.mark.parametrize("where", ["scen_log", "query_log", "grade_log", "summary", "session"])
async def test_without_primary_cleanup_error_still_propagates(cleanup_case, where):
    case = cleanup_case
    error = RuntimeError("cleanup")
    case.state.failures[where] = error
    with pytest.raises(RuntimeError) as caught:
        await case.gen.gen()
    assert caught.value is error
    assert_all_cleanup(case)


async def test_new_finalization_cancellation_propagates_after_cleanup(cleanup_case):
    case = cleanup_case
    case.state.pending = True
    error = asyncio.CancelledError("new cancellation")
    case.state.failures["finalize"] = error
    with pytest.raises(asyncio.CancelledError) as caught:
        await case.gen.gen()
    assert caught.value is error
    assert_all_cleanup(case)


async def test_failure_before_chain_still_attempts_all_cleanup(cleanup_case):
    case = cleanup_case
    primary = ValueError("early setup")
    case.state.primary = primary
    case.state.before_chain = True
    case.state.failures["scen_log"] = RuntimeError("cleanup")
    with pytest.raises(ValueError) as caught:
        await case.gen.gen()
    assert caught.value is primary and case.state.chain is None
    assert_all_cleanup(case)


async def test_success_preserves_family_session_cleanup(cleanup_case):
    case = cleanup_case
    case.state.family = True
    result = await case.gen.gen()
    assert result == [case.state.chain]
    assert_all_cleanup(case, family=True)


async def test_ordinary_finalization_error_retains_hard_recording_policy(cleanup_case):
    case = cleanup_case
    case.state.pending = True
    case.state.failures["finalize"] = ValueError("finalization")
    result = await case.gen.gen()
    assert result == [case.state.chain]
    assert "finalization: ValueError: finalization" in case.state.chain.error
    assert_all_cleanup(case)

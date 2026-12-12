import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts.gen import run_gen
from src.gen.env_gen import EnvGenConfig
from src.gen.env_gen import evidence
from src.utils.run_metadata import read_run_metadata
from test_run_gen_artifacts import runner


ARG_SECRET = "private-call-argument-3491"
ERROR_SECRET = "private-error-credential-8127"


def trace(style, *, success=False, repetitions=2):
    result = json.dumps({"success": True} if success else {
        "error": {"code": ERROR_SECRET, "message": f"Denied token={ERROR_SECRET}",
                  "details": {"request": ARG_SECRET}},
    })
    if style == "native":
        messages = [{"tool_call": {"name": "desk_submit", "call_id": "call-1",
                                    "arguments": {"token": ARG_SECRET}}},
                    {"tool_response": result, "call_id": "call-1"}]
    else:
        messages = [{"assistant": f'<invoke name="desk_submit"><parameter name="token">{ARG_SECRET}</parameter></invoke>'},
                    {"user": f"<tool_result>{result}</tool_result>"}]
    return {"ProposeAgent": [{"messages": messages * repetitions}]}


@pytest.fixture(autouse=True)
def no_evolution(monkeypatch):
    factory = Mock(side_effect=AssertionError("Disabled evolution constructed EnvGen"))
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=factory))
    yield
    factory.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("style", ["native", "xml"])
async def test_disabled_batches_save_redacted_refusals(runner, monkeypatch, style):
    original = runner.fake_scengen.gen

    async def generate(self):
        await original(self)
        (self.folder / "logs" / "QueryGen" / "offline.json").write_text(json.dumps(trace(style)))

    monkeypatch.setattr(runner.fake_scengen, "gen", generate)
    runner.args.num_batches = 2
    await run_gen.run_scengen(runner.args)

    assert len(runner.created) == 2
    for gen in runner.created:
        saved = read_run_metadata(gen.folder)
        assert saved["tool_refusals"] == {"logs/QueryGen/offline.json": "desk_submit -> refusal x2"}
        assert saved["tool_refusals_status"] == "scanned"
        assert saved["evolution"] == {"outcome": "disabled", "changed_environments": []}
        assert saved["valid_tasks"] == 2
        persisted = (gen.folder / "run.json").read_text()
        assert ARG_SECRET not in persisted and ERROR_SECRET not in persisted


@pytest.mark.asyncio
@pytest.mark.parametrize("logs", [None, {}, trace("native", success=True)])
async def test_disabled_evolution_records_empty_refusals(tmp_path, logs):
    if logs is not None:
        folder = tmp_path / "logs" / "QueryGen"
        folder.mkdir(parents=True)
        (folder / "empty.json").write_text(json.dumps(logs))
    assert await run_gen._evolve(0, tmp_path, EnvGenConfig(evolve=False), None) is None
    saved = read_run_metadata(tmp_path)
    assert saved["tool_refusals"] == {}
    assert saved["tool_refusals_status"] == "scanned"
    assert saved["evolution"]["outcome"] == "disabled"


@pytest.mark.asyncio
async def test_large_logs_keep_counts_but_bound_persisted_summary(tmp_path):
    folder = tmp_path / "logs" / "QueryGen"
    folder.mkdir(parents=True)
    large = trace("native", repetitions=2000)
    for index in range(100):
        (folder / f"{index:03d}_{'long_name_' * 15}.json").write_text(json.dumps(large))
    assert await run_gen._evolve(0, tmp_path, EnvGenConfig(evolve=False), None) is None
    saved = read_run_metadata(tmp_path)
    summary = saved["tool_refusals"]
    assert summary and len(summary) < 100
    assert saved["tool_refusals_status"] == "truncated"
    assert all(value == "desk_submit -> refusal x2000" for value in summary.values())
    assert len(json.dumps(summary, ensure_ascii=False)) <= 16000
    assert len((tmp_path / "run.json").read_text()) < 18000


@pytest.mark.asyncio
async def test_long_log_names_remain_distinct_exact_source_paths(tmp_path):
    folder = tmp_path / "logs" / "QueryGen"
    folder.mkdir(parents=True)
    names = [f"{'shared_prefix_' * 17}{suffix}.json" for suffix in ("one", "two")]
    for name in names:
        (folder / name).write_text(json.dumps(trace("native")))
    assert await run_gen._evolve(0, tmp_path, EnvGenConfig(evolve=False), None) is None
    saved = read_run_metadata(tmp_path)
    assert saved["tool_refusals"] == {
        f"logs/QueryGen/{name}": "desk_submit -> refusal x2" for name in names
    }
    assert saved["tool_refusals_status"] == "scanned"


@pytest.mark.asyncio
async def test_existing_read_limit_skips_oversized_log(tmp_path, monkeypatch):
    folder = tmp_path / "logs" / "QueryGen"
    folder.mkdir(parents=True)
    (folder / "oversized.json").write_text(json.dumps(trace("native", repetitions=200)))
    (folder / "small.json").write_text(json.dumps(trace("native", repetitions=1)))
    monkeypatch.setattr(evidence, "_MAX_FILE_BYTES", 1000)
    assert await run_gen._evolve(0, tmp_path, EnvGenConfig(evolve=False), None) is None
    saved = read_run_metadata(tmp_path)
    assert saved["tool_refusals"] == {
        "logs/QueryGen/small.json": "desk_submit -> refusal x1",
    }
    assert saved["tool_refusals_status"] == "failed"
    assert saved["tool_refusals_error"] == "Refusal scan failed."


@pytest.mark.asyncio
async def test_scan_failure_is_nonfatal_and_does_not_persist_exception_text(tmp_path, monkeypatch):
    def fail(_folder):
        raise OSError(f"Unable to read token={ERROR_SECRET} args={ARG_SECRET}")

    monkeypatch.setattr(run_gen, "tool_refusal_report", fail)
    assert await run_gen._evolve(0, tmp_path, EnvGenConfig(evolve=False), None) is None
    saved = read_run_metadata(tmp_path)
    assert saved["tool_refusals"] == {}
    assert saved["tool_refusals_status"] == "failed"
    assert saved["tool_refusals_error"] == "Refusal scan failed."
    assert saved["evolution"]["outcome"] == "disabled"
    persisted = (tmp_path / "run.json").read_text()
    assert ARG_SECRET not in persisted and ERROR_SECRET not in persisted


@pytest.mark.asyncio
async def test_crashes_are_retained_but_malformed_calls_and_host_notices_are_not(tmp_path):
    folder = tmp_path / "logs" / "QueryGen"
    folder.mkdir(parents=True)
    messages = []
    for index, result in enumerate([
        f"Error calling desk_submit: RuntimeError: token={ERROR_SECRET}",
        "Error calling desk_submit: unknown tool",
        "[Tool call limit reached]",
    ]):
        messages.extend([
            {"tool_call": {"name": "desk_submit", "call_id": str(index), "arguments": ARG_SECRET}},
            {"tool_response": result, "call_id": str(index)},
        ])
    (folder / "crashes.json").write_text(json.dumps({"ProposeAgent": [{"messages": messages}]}))
    assert await run_gen._evolve(0, tmp_path, EnvGenConfig(evolve=False), None) is None
    assert read_run_metadata(tmp_path)["tool_refusals"] == {
        "logs/QueryGen/crashes.json": "desk_submit -> exception x1",
    }
    assert ERROR_SECRET not in (tmp_path / "run.json").read_text()

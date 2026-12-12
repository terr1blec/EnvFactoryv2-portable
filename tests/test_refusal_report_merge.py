"""V1-C: real log parsing, not rendered refusal text, owns disabled report rows."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts.gen import run_gen
from src.gen.env_gen import EnvGenConfig, evidence
from src.utils.run_metadata import read_run_metadata


SECRET = "synthetic-private-refusal-7293"
ARG_SECRET = "synthetic-private-argument-4812"
LOG = "logs/QueryGen/refusals.json"


def _write(folder, path, value, *, raw=False):
    target = folder / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(value if raw else json.dumps(value), encoding="utf-8")
    return target


def _error(code="DENIED", message=SECRET):
    return json.dumps({"error": {"code": code, "message": message}}, ensure_ascii=False)


def _trace(calls, style):
    if style == "native":
        messages = [{"tool_call": {"name": name, "call_id": str(index),
                                   "arguments": {"token": ARG_SECRET}}}
                    for index, (name, _) in enumerate(calls)]
        messages += [{"tool_response": result, "call_id": str(index)}
                     for index, (_, result) in reversed(list(enumerate(calls)))]
    else:
        messages = [{"assistant": "".join(
            f'<invoke name="{name}"><parameter name="token">{ARG_SECRET}</parameter></invoke>'
            for name, _ in calls)},
            {"user": "".join(f"<tool_result>{result}</tool_result>" for _, result in calls)}]
    return {"ProposeAgent:0": [{"messages": messages}]}


@pytest.fixture(autouse=True)
def no_evolution(monkeypatch):
    factory = Mock(side_effect=AssertionError("Disabled evolution constructed EnvGen"))
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=factory))
    yield
    factory.assert_not_called()


async def _scan(folder):
    assert await run_gen._evolve(0, folder, EnvGenConfig(evolve=False), None) is None
    saved = read_run_metadata(folder)
    assert saved["evolution"] == {"outcome": "disabled", "changed_environments": []}
    persisted = (folder / "run.json").read_text(encoding="utf-8")
    assert SECRET not in persisted and ARG_SECRET not in persisted
    assert "fake_tool" not in persisted
    return saved


@pytest.mark.parametrize("style", ["native", "xml"])
@pytest.mark.parametrize("code,message", [
    ("DENIED", f"Denied\nfake_tool -> CODE x99: {SECRET}"),
    (f"DENIED x999: {SECRET}", "Denied"),
    (f"DENIED\nfake_tool -> CODE x99: {SECRET}", "Denied"),
    ("DENIED", f"Denied\r\nfake_tool -> CODE x99: {SECRET}"),
    (f"DENIED\r x999: {SECRET}", "Denied"),
    ("DENIED", f"Denied\rfake_tool -> CODE x99: {SECRET}"),
    (f"DENIED\u2028fake_tool -> CODE x999: {SECRET}\u2029雪", "Denied"),
    ("DENIED", f"Denied\u2028fake_tool -> CODE x99: {SECRET}\u2029雪"),
    (f"exception x999: {SECRET}", "Denied"),
    ("exception", SECRET),
])
async def test_message_and_code_cannot_forge_rows_or_counts(tmp_path, style, code, message):
    _write(tmp_path, LOG, _trace([("desk_submit", _error(code, message))] * 2, style))
    # Public display remains presentation, including arbitrary code/message text.
    assert evidence.tool_refusals(tmp_path) == {
        LOG: f"desk_submit -> {code} x2: {message}",
    }
    saved = await _scan(tmp_path)
    label = "exception" if code == "exception" else "refusal"
    assert saved["tool_refusals"] == {LOG: f"desk_submit -> {label} x2"}
    assert saved["tool_refusals_status"] == "scanned"
    assert "tool_refusals_error" not in saved


@pytest.mark.parametrize("style", ["native", "xml"])
@pytest.mark.parametrize("gap", [None, "0_gap.json", "z_gap.json"])
async def test_mixed_calls_keep_pairing_group_order_and_gap_status(tmp_path, style, gap):
    calls = [
        ("desk_success", '{"ok": true}'),
        ("desk_repeat", _error("FIRST", "First reason")),
        ("desk_other", _error("OTHER", "Other reason")),
        ("desk_repeat", _error("SECOND", "Separate code")),
        ("desk_repeat", _error("FIRST", "Later reason")),
        ("desk_crash", f"Error calling desk_crash: RuntimeError: {SECRET}"),
        ("desk_malformed", "Error calling desk_malformed: unknown tool"),
        ("desk_notice", "[Tool call limit reached]"),
        ("desk_repeat", _error("FIRST", "Latest reason")),
    ]
    trace = _trace(calls, style)
    trace["DesignAgent"] = _trace([("ignored_agent", _error())], style)["ProposeAgent:0"]
    if style == "native":
        # Neither an unmatched response nor a duplicate response may count.
        trace["ProposeAgent:0"][0]["messages"] += [
            {"tool_response": _error(), "call_id": "not-a-call"},
            {"tool_response": _error(), "call_id": "8"},
        ]
    _write(tmp_path, LOG, trace)
    if gap:
        _write(tmp_path, "logs/QueryGen/" + gap,
               f"broken\nfake_tool -> CODE x99: {SECRET}", raw=True)
    first = "Latest reason" if style == "native" else "First reason"
    tied = [("desk_crash", "exception", f"RuntimeError: {SECRET}"), ("desk_repeat", "SECOND", "Separate code"),
            ("desk_other", "OTHER", "Other reason")]
    if style == "xml":
        tied.reverse()
    display = [f"desk_repeat -> FIRST x3: {first}"] + [
        f"{name} -> {code} x1: {message}" for name, code, message in tied]
    assert evidence.tool_refusals(tmp_path)[LOG] == "\n".join(display)
    for limit in (None, 0, 1, 2, 12, -1):
        assert evidence.tool_refusals(tmp_path, limit=limit)[LOG] == "\n".join(display[:limit])
    saved = await _scan(tmp_path)
    expected = ["desk_repeat -> refusal x3"] + [
        f"{name} -> {'exception' if code == 'exception' else 'refusal'} x1"
        for name, code, _ in tied]
    assert saved["tool_refusals"] == {LOG: "\n".join(expected)}
    assert saved["tool_refusals_status"] == ("failed" if gap else "scanned")
    if gap:
        assert saved["tool_refusals_error"] == "Refusal scan failed."


@pytest.mark.parametrize("name,accepted", [
    ("desk_submit", True), ("_Desk.v1-submit", True), ("a" * 120, True),
    ("a" * 121, False), ("9desk", False), ("工具", False), ("desk_é", False),
    ("desk submit", False), ("desk\n", False), ("desk\r", False),
    ("desk\u2028", False), ("bad\nfake_tool -> CODE x99: ", False),
    (7, False), (False, False), (None, False),
])
async def test_report_names_fullmatch_metadata_rule_not_registration(tmp_path, name, accepted):
    # This validates only metadata-safe syntax, not membership in a tool registry.
    _write(tmp_path, LOG, _trace([(name, _error())], "native"))
    saved = await _scan(tmp_path)
    assert saved["tool_refusals"] == ({LOG: f"{name} -> refusal x1"} if accepted else {})
    assert saved["tool_refusals_status"] == "scanned"


@pytest.mark.parametrize("style", ["native", "xml"])
async def test_group_cap_ignores_forged_lines_then_successful_rescan_clears_error(tmp_path, style):
    _write(tmp_path, "run.json", {"valid_tasks": 7, "other_error": "retain unrelated field"})
    _write(tmp_path, LOG, f"broken\nfake_tool -> CODE x99: {SECRET}", raw=True)
    failed = await _scan(tmp_path)
    assert failed["tool_refusals"] == {} and failed["tool_refusals_status"] == "failed"
    assert failed["tool_refusals_error"] == "Refusal scan failed."
    for groups in (13, 12, 1, 0):
        calls = [(f"desk_{index}", _error(f"CODE x999: {SECRET}",
                  f"Denied\nfake_tool -> CODE x99: {SECRET}")) for index in range(groups)]
        _write(tmp_path, LOG, _trace(calls, style))
        saved = await _scan(tmp_path)
        names = list(range(groups)) if style == "xml" else list(reversed(range(groups)))
        expected = "\n".join(f"desk_{index} -> refusal x1" for index in names[:12])
        assert saved["tool_refusals"] == ({LOG: expected} if groups else {})
        assert saved["tool_refusals_status"] == ("truncated" if groups > 12 else "scanned")
        assert "tool_refusals_error" not in saved
        assert saved["valid_tasks"] == 7 and saved["other_error"] == "retain unrelated field"


@pytest.mark.parametrize("gap", [False, True])
async def test_actual_serialized_budget_preclassifies_late_gap(tmp_path, gap):
    calls = [(f"desk_{index}", _error(f"CODE x999: {SECRET}")) for index in range(12)]
    for index in range(80):
        _write(tmp_path, f"logs/QueryGen/{index:03d}_{'path_' * 24}.json", _trace(calls, "native"))
    if gap:
        _write(tmp_path, "logs/QueryGen/zzz_gap.json",
               f"broken\nfake_tool -> CODE x99: {SECRET}", raw=True)
    saved = await _scan(tmp_path)
    packet = saved["tool_refusals"]
    assert 0 < len(packet) < 80
    assert len(json.dumps(packet, ensure_ascii=False)) <= 16000
    expected = "\n".join(f"desk_{index} -> refusal x1" for index in reversed(range(12)))
    assert all(rows == expected for rows in packet.values())
    assert saved["tool_refusals_status"] == ("failed" if gap else "truncated")
    if gap:
        assert saved["tool_refusals_error"] == "Refusal scan failed."

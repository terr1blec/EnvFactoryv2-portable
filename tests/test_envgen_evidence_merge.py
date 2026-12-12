"""Bounded V1-B evidence contracts; synthetic logs only, no models or live calls."""
from dataclasses import replace
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts.gen import run_gen
from src.gen.env_gen import EnvGenConfig
from src.gen.env_gen import evidence
import src.gen.env_gen.evolve as evolution
from src.gen.env_gen.prompts import CRITIQUE_PROMPT
from src.utils.run_metadata import read_run_metadata
from tests.test_envgen_evolve import _bare, fixture


UNAVAILABLE = "Refusal evidence unavailable:"
SECRET = "private-diagnostic-credential-7293"


def _write(folder, name, value, *, raw=False):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value if raw else json.dumps(value))
    return path


def _trace(style="native", groups=14):
    calls = [(f"desk_tool_{index}", json.dumps({"error": {"code": f"E{index}", "message": SECRET}}))
             for index in range(groups)]
    calls += calls[:1] * 2  # Frequency sorting, with late low-frequency groups still retained.
    if style == "native":
        messages = [{"tool_call": {"name": name, "call_id": str(index), "arguments": {"token": SECRET}}}
                    for index, (name, _) in enumerate(calls)]
        messages += [{"tool_response": result, "call_id": str(index)}
                     for index, (_, result) in reversed(list(enumerate(calls)))]
    else:
        messages = [{"assistant": "".join(f'<invoke name="{name}">' for name, _ in calls)},
                    {"user": "".join(f"<tool_result>{result}</tool_result>" for _, result in calls)}]
    return {"ProposeAgent:0": [{"messages": messages}]}


@pytest.mark.parametrize("status, expected", [
    (None, False), ({}, False), ({"outcome": "completed"}, False),
    ({"outcome": "completed", "phases": []}, False),
    ({"outcome": "completed", "phases": [{"skip_code": "batch_deadline"}]}, False),
    ({"outcome": "partial", "reason_code": "batch_deadline", "phases": []}, False),
    ({"outcome": "completed", "phases": [{"qualified": True}]}, True),
    ({"outcome": "completed", "phases": [{"qualified": False}]}, False),
    ({"outcome": "completed", "phases": [{"qualified": 1}]}, False),
    ({"outcome": "completed", "phases": [{"qualified": True}, {"skip_code": "batch_deadline"}]}, True),
    ({"outcome": "completed", "phases": [{"qualified": True}, {"skip_code": "other"}]}, False),
    ({"outcome": "partial", "reason_code": "batch_deadline", "phases": [{"qualified": True}]}, True),
    ({"outcome": "partial", "reason_code": "batch_deadline", "phases": [{"qualified": False}]}, False),
    ({"outcome": "failed", "phases": [{"qualified": True}]}, False),
])
def test_clean_requires_at_least_one_evaluated_qualified_phase(tmp_path, status, expected):
    if status is not None:
        _write(tmp_path, "status.json", status)
    assert evolution.clean_batch(tmp_path) is expected


@pytest.mark.parametrize("style", ["native", "xml"])
def test_extraction_retains_all_groups_and_optional_explicit_caps(tmp_path, style):
    key = "logs/QueryGen/all.json"
    _write(tmp_path, key, _trace(style))
    rows = evidence.tool_refusals(tmp_path)[key].splitlines()
    assert len(rows) == 14
    assert rows[0] == f"desk_tool_0 -> E0 x3: {SECRET}"
    assert any(row == f"desk_tool_13 -> E13 x1: {SECRET}" for row in rows)
    assert evidence.tool_refusals(tmp_path, limit=None)[key].splitlines() == rows
    for limit in (0, 2, 12, -1):  # Preserve the existing explicit slicing API, including zero.
        assert evidence.tool_refusals(tmp_path, limit=limit)[key] == "\n".join(rows[:limit])


@pytest.mark.parametrize("problem", ["invalid_json", "empty", "invalid_utf8", "read_limit", "oserror"])
def test_unreadable_is_an_explicit_path_gap_and_other_logs_still_count(tmp_path, monkeypatch, problem):
    bad = _write(tmp_path, "logs/QueryGen/0_bad.json", "{interrupted " + SECRET, raw=True)
    good = "logs/QueryGen/1_good.json"
    _write(tmp_path, good, _trace(groups=1))
    if problem == "empty":
        bad.write_text("")
    elif problem == "invalid_utf8":
        bad.write_bytes(b"\xff\xfe interrupted")
    elif problem == "read_limit":
        bad.write_text(" " * 3000)
        monkeypatch.setattr(evidence, "_MAX_FILE_BYTES", 2000)
    elif problem == "oserror":
        read = evidence._read

        def unreadable(path):
            if path == bad:
                raise PermissionError(SECRET)
            return read(path)

        monkeypatch.setattr(evidence, "_read", unreadable)
    packet = evidence.tool_refusals(tmp_path)
    assert packet["logs/QueryGen/0_bad.json"].startswith(UNAVAILABLE)
    assert len(packet["logs/QueryGen/0_bad.json"]) <= len(UNAVAILABLE) + 201
    assert packet[good] == f"desk_tool_0 -> E0 x3: {SECRET}"


@pytest.mark.parametrize("value", [{}, {"ProposeAgent": []}, _trace(groups=0),
    {"ProposeAgent": [{"messages": [{"tool_call": {"name": "desk_get", "call_id": "1"}},
                                    {"tool_response": {"ok": True}, "call_id": "1"}]}]}])
def test_readable_no_refusal_is_still_empty(tmp_path, value):
    _write(tmp_path, "logs/QueryGen/clean.json", value)
    assert evidence.tool_refusals(tmp_path) == {}


@pytest.mark.asyncio
async def test_digest_uses_marked_per_share_excerpts_not_a_json_envelope_guarantee(fixture, monkeypatch):
    gen = _bare(replace(fixture.config, evolve_mode="critique_only", max_evidence_chars=2400))
    refusals = {f"logs/QueryGen/{index}.json": 'first_refusal ' + '\\"\n' * 200 + f" last_refusal_{index}"
                for index in range(2)}
    monkeypatch.setattr(evolution, "tool_refusals", lambda _: refusals)
    budgets, captured = [], {}
    base = {"logs/QueryGen/0.json": "existing evidence"}

    def build(_folder, budget):
        budgets.append(budget)
        return dict(base)

    async def actions(_folder, _logs, packet, *_args, **_kwargs):
        captured.update(packet)
        return evolution.EvolutionResult("unchanged", "No proof of a defect")

    monkeypatch.setattr(evolution, "build_evidence", build)
    gen._run_actions = actions
    assert (await gen.evolve(fixture.folder)).outcome == "unchanged"
    assert budgets == [2000]
    for path, lines in refusals.items():
        prefix = base[path] + "\n\n" if path in base else ""
        text = captured[path].removeprefix(prefix)
        assert text == evidence._excerpt("Env tool refusal evidence from this batch:\n" + lines, 200)
        assert len(text) <= 200 and "...[omitted]..." in text
        assert text.endswith(lines[-15:])
    # Existing allocation caps excerpt characters; keys, separators and JSON escaping add overhead.
    assert len(json.dumps(captured, ensure_ascii=False)) > 400


@pytest.mark.asyncio
async def test_unknown_reaches_diagnosis_without_claiming_an_observed_defect(fixture):
    _write(fixture.folder, "status.json", {"outcome": "completed", "phases": [{"qualified": True}]})
    _write(fixture.folder, "logs/QueryGen/tool.json", "{interrupted", raw=True)
    gen = _bare(replace(fixture.config, evolve_mode="critique_only"))
    gen.revise = Mock(side_effect=AssertionError("Unknown evidence is not a proved defect"))
    seen = {}

    async def critique(_context, _folder, packet, _environments, actions, mode):
        seen.update(packet=packet, actions=actions, mode=mode)
        return [evolution.EvolutionDecision("unchanged", reason="Unavailable evidence is unknown")]

    gen._critique = critique
    before = fixture.source_path.read_bytes()
    assert (await gen.evolve(fixture.folder)).outcome == "unchanged"
    assert "repair" in seen["actions"] and seen["mode"] == "complexity"
    assert UNAVAILABLE in seen["packet"]["logs/QueryGen/tool.json"]
    assert "Env tool refusals and exceptions Propose met" not in seen["packet"]["logs/QueryGen/tool.json"]
    assert fixture.source_path.read_bytes() == before
    gen.revise.assert_not_called()
    assert 'Mode "defects" (the batch is not fully qualified)' in CRITIQUE_PROMPT
    assert "some phase failed" not in CRITIQUE_PROMPT
    assert "bounded summaries" in CRITIQUE_PROMPT
    assert "unknown" in CRITIQUE_PROMPT
    assert "not proof of an environment defect" in " ".join(CRITIQUE_PROMPT.split())
    assert "lists every env tool refusal" not in CRITIQUE_PROMPT


@pytest.fixture
def disabled_factory(monkeypatch):
    factory = Mock(side_effect=AssertionError("Disabled evolution constructed EnvGen"))
    monkeypatch.setattr(run_gen, "EnvGen", SimpleNamespace(for_evolution=factory))
    yield factory
    factory.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("style", ["native", "xml"])
@pytest.mark.parametrize("gap", [None, "0_bad", "z_bad"])
async def test_disabled_scan_redacts_and_marks_per_path_truncation_with_failed_precedence(
        tmp_path, disabled_factory, style, gap):
    _write(tmp_path, "logs/QueryGen/m_good.json", _trace(style))
    if gap:
        _write(tmp_path, f"logs/QueryGen/{gap}.json", f"broken\nfake_tool -> code x1:{SECRET}", raw=True)
    assert await run_gen._evolve(0, tmp_path, EnvGenConfig(evolve=False), None) is None
    saved = read_run_metadata(tmp_path)
    assert saved["tool_refusals_status"] == ("failed" if gap else "truncated")
    rows = saved["tool_refusals"]["logs/QueryGen/m_good.json"].splitlines()
    assert len(rows) == 12 and rows[0] == "desk_tool_0 -> refusal x3"
    assert len(saved["tool_refusals"]) == 1
    assert len(json.dumps(saved["tool_refusals"], ensure_ascii=False)) <= 16000
    assert saved["evolution"] == {"outcome": "disabled", "changed_environments": []}
    persisted = (tmp_path / "run.json").read_text()
    assert SECRET not in persisted and "fake_tool" not in persisted and UNAVAILABLE not in persisted
    if gap:
        assert saved["tool_refusals_error"] == "Refusal scan failed."


@pytest.mark.asyncio
@pytest.mark.parametrize("groups", [0, 1, 12, 13])
async def test_disabled_unavailable_only_then_rescan_clears_its_stale_error(
        tmp_path, disabled_factory, groups):
    _write(tmp_path, "run.json", {"valid_tasks": 7, "other_error": "Unrelated field stays"})
    path = "logs/QueryGen/scan.json"
    _write(tmp_path, path, f"broken\nfake_tool -> code x1:{SECRET}", raw=True)
    assert await run_gen._evolve(0, tmp_path, EnvGenConfig(evolve=False), None) is None
    failed = read_run_metadata(tmp_path)
    assert failed["tool_refusals"] == {} and failed["tool_refusals_status"] == "failed"
    assert failed["tool_refusals_error"] == "Refusal scan failed."
    assert SECRET not in json.dumps(failed) and "fake_tool" not in json.dumps(failed)
    _write(tmp_path, path, _trace(groups=groups))
    assert await run_gen._evolve(0, tmp_path, EnvGenConfig(evolve=False), None) is None
    saved = read_run_metadata(tmp_path)
    assert saved["tool_refusals_status"] == ("truncated" if groups > 12 else "scanned")
    assert "tool_refusals_error" not in saved
    assert len(saved["tool_refusals"].get(path, "").splitlines()) == min(groups, 12)
    assert saved["valid_tasks"] == 7 and saved["other_error"] == "Unrelated field stays"
    assert SECRET not in json.dumps(saved) and "fake_tool" not in json.dumps(saved)


@pytest.mark.asyncio
@pytest.mark.parametrize("gap_first", [False, True])
async def test_disabled_failed_precedence_even_when_json_budget_breaks_before_gap(
        tmp_path, monkeypatch, disabled_factory, gap_first):
    gap = ("logs/QueryGen/unread.json", None)
    good = ("logs/QueryGen/good.json", ["desk_submit -> refusal x7"])
    huge = ("logs/QueryGen/" + "long" * 4100, ["desk_submit -> refusal x1"])
    packet = dict([gap, good, huge] if gap_first else [good, huge, gap])
    monkeypatch.setattr(run_gen, "tool_refusal_report", lambda _: packet)
    assert await run_gen._evolve(0, tmp_path, EnvGenConfig(evolve=False), None) is None
    saved = read_run_metadata(tmp_path)
    assert saved["tool_refusals_status"] == "failed"
    assert saved["tool_refusals_error"] == "Refusal scan failed."
    assert saved["tool_refusals"] == {good[0]: "desk_submit -> refusal x7"}
    persisted = (tmp_path / "run.json").read_text()
    assert SECRET not in persisted and "fake_tool" not in persisted and UNAVAILABLE not in persisted

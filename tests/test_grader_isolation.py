"""Grader helpers survive grader code, errors say where they arose, and drafts are not rewards."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import src.gen.query_gen.execute as execute_stage
import src.gen.query_gen.review as review_stage
from src.gen import _FENCED_CODE
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.gen.grade_gen.helpers import table
from src.gen.query_gen.execute import _call_public_tool, judge_candidate
from src.gen.query_gen.query import Attempt, Judge, Task
from src.gen.task_contract import parse_task_spec


def _bind(body: str):
    spec = GradeSpec(subgoals=[CheckSpec("finish", "Finish Alice")])
    return compile_grade_fcn(bind_grade_spec(spec, body), execution_timeout=5)


def test_a_grader_importing_datetime_leaves_day_working():
    grade_fcn = _bind('''
import datetime
def evaluate(trajectory, initial_state, final_state):
    due = day(table(final_state, "tasks")["a"]["due"])
    return verdict({"finish": (due == datetime.date(2026, 10, 9), {"due": str(due)})})
''')
    report = grade_fcn.evaluate([], {}, {"Env": {"tasks": [{"id": "a", "due": "2026-10-09T10:00:00Z"}]}})
    assert not report.error and report.success


@pytest.mark.parametrize("body, problem", [
    ("import json as _gg_json\n", "_gg_json is provided by the host"),
    ("from helpers import table\n", "table is provided by the host"),
])
def test_rebinding_host_names_is_rejected(body, problem):
    with pytest.raises(ValueError, match=problem):
        _bind(body + "def evaluate(trajectory, initial_state, final_state):\n    return verdict({})\n")


def test_table_accepts_one_env_payload_and_int_ids():
    state = {"Env": {"rows": [{"id": 7, "v": 1}], "map": {"8": {"v": 2}}}}
    # Records carry their claim; a payload-level lookup cannot name the env
    assert table(state, "rows") == {"7": {"id": 7, "v": 1, "@record": ["Env", "rows", "7"]}}
    assert table(state["Env"], "rows") == {"7": {"id": 7, "v": 1, "@record": [None, "rows", "7"]}}
    rows = table(state, "map")
    assert rows[8] == rows["8"] == rows.get(8) == {"v": 2, "@record": ["Env", "map", "8"]} and 8 in rows and 9 not in rows
    with pytest.raises(KeyError):
        rows[9]
    assert json.loads(json.dumps(rows)) == {"8": {"v": 2, "@record": ["Env", "map", "8"]}}


def test_an_error_names_the_grader_line_that_raised():
    grade_fcn = _bind('''
def evaluate(trajectory, initial_state, final_state):
    record = table(final_state, "tasks")["missing"]
    return verdict({"finish": (True, {})})
''')
    error = grade_fcn.evaluate([], {}, {"Env": {"tasks": []}}).error
    assert error == "KeyError: 'missing' (in evaluate: record = table(final_state, 'tasks')['missing'])"


def test_each_fenced_block_pairs_with_its_own_closing_fence():
    text = "```json\n{}\n```\nThe code:\n```python\ndef evaluate(a, b, c):\n    pass\n```\nDone."
    assert _FENCED_CODE.findall(text) == [("json", "{}\n"), ("python", "def evaluate(a, b, c):\n    pass\n")]


def test_a_failed_client_open_is_not_registered():
    manager = SimpleNamespace(resolve_server=lambda name: "Env")

    def refuse(client_id, state):
        raise RuntimeError("invalid state")

    manager.get_or_create_client = refuse
    clients = {}
    # The refusal fails this call as a tool error; it does not abort the caller's lifecycle
    result = _call_public_tool(manager, clients, {"Env": {}}, {"Env"}, "p", "Env_get", "{}")
    assert result.startswith("Error calling Env_get") and "invalid state" in result
    assert clients == {}


def _two_subgoals():
    return parse_task_spec({
        "goal": "Finish Alice's request", "rationale": "Act on the right record",
        "levers": [
            {"lever": "implicit_reference", "realization": "The user names Alice"},
            {"lever": "affected_set", "realization": "Find Alice's record"},
        ],
        "checks": [
            {"id": "finish", "intent": "Alice is finished", "evidence_kind": "state", "mistake": "Wrong record"},
            {"id": "kept", "intent": "Bob stays open", "evidence_kind": "state", "mistake": "Close Bob"},
        ],
    })


def test_a_subgoal_the_noop_meets_becomes_a_constraint_while_another_subgoal_remains(monkeypatch):
    task = Task(spec=_two_subgoals(), reference=Attempt(judge=Judge(
        decision=True, evidence="ok", check_results={"finish": True, "kept": True},
    )))
    gen = SimpleNamespace(
        review_agent=SimpleNamespace(name="ReviewAgent"),
        backward_judge_agent=SimpleNamespace(name="BackwardJudgeAgent"),
        forward_judge_agent=SimpleNamespace(name="ForwardJudgeAgent"),
        logger=SimpleNamespace(logger=SimpleNamespace(info=lambda *args: None)),
    )
    monkeypatch.setattr(review_stage, "review", AsyncMock(return_value={"accepted": True, "feedback": []}))
    monkeypatch.setattr(execute_stage, "judge_backward", AsyncMock(return_value=None))
    monkeypatch.setattr(execute_stage, "judge_forward", AsyncMock(return_value={"decision": True, "evidence": "ok"}))
    noop = AsyncMock(return_value={"finish": False, "kept": True})
    monkeypatch.setattr(execute_stage, "judge_noop", noop)

    result = asyncio.run(judge_candidate(gen, SimpleNamespace(turns=[]), task))
    assert result["accepted"] and task.construction["relabeled_preservation"] == ["kept"]
    kept = next(check for check in task.spec.checks if check.id == "kept")
    assert (kept.kind, kept.evidence_kind) == ("constraint", "preservation")

    # With no subgoal left the design still goes back
    task.spec = _two_subgoals()
    noop.return_value = {"finish": True, "kept": True}
    result = asyncio.run(judge_candidate(gen, SimpleNamespace(turns=[]), task))
    assert result["route"] == "design" and [item["judge"] for item in result["feedback"]] == ["noop"]


@pytest.mark.parametrize("trusted, kept, gone", [(True, "reward.py", "reward_draft.py"), (False, "reward_draft.py", "reward.py")])
def test_only_a_qualified_grader_is_saved_as_the_reward(tmp_path, trusted, kept, gone):
    from src.data.task_bundle import _save_phase
    from src.utils.query_sample import _load_phase

    (tmp_path / gone).write_text("stale")
    turn = {
        "init_state": {}, "final_state": {}, "next_state": {},
        "best_task": {"candidate_index": 0, "query": "Do it", "grade_fcn": "def evaluate(a, b, c): ...",
                      "grade_trustworthy": trusted, "construction": {}},
        "tasks": [],
    }
    _save_phase(tmp_path, turn, task_id="t", previous=None)
    assert (tmp_path / kept).is_file() and not (tmp_path / gone).exists()
    assert _load_phase(tmp_path)["best_task"]["grade_fcn"] == "def evaluate(a, b, c): ..."

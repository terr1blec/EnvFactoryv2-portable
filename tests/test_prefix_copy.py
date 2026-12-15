from copy import deepcopy
import datetime
import subprocess

import pytest

from scripts.analysis import replay_teacher_credit as replay
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec
from src.rewards.grade_runtime import compile_grade_fcn
from src.rewards.prefix_copy import _snapshot, prefix_grader
from src.rewards.step_credit import compute_credit, in_worker


def test_delivery_drift_is_detected_under_a_failed_hard_gate():
    from src.rewards.grade_runtime import GradeReport
    report = GradeReport(collateral={"passed": False}, delivery={"passed": True})
    attempt = {"delivery": report.delivery, "grade_report": deepcopy(report.to_dict())}
    assert replay.grade_drift(report, attempt) == []
    assert replay.grade_drift(report, {"delivery": report.delivery}) == ["missing_grade_report"]
    attempt["grade_report"]["delivery"]["passed"] = False
    assert replay.grade_drift(report, attempt) == ["delivery"]
    attempt["grade_report"]["collateral"]["passed"] = 0
    assert replay.grade_drift(report, attempt) == ["collateral", "delivery"]


OBSERVER = '''def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    assert type(trajectory) is list and type(initial_state) is type(final_state) is dict
    assert initial_state["d"]["items"] == [None, False, 12]
    values = final_state["d"]["items"]
    assert len(values) == 3
    if trajectory:
        assert trajectory[0]["arguments"]["amount"] == 7
        trajectory[0]["arguments"].clear()
    initial_state["d"]["items"].clear()
    current = values.pop()
    return [{"value": current if assertion_id == "written" else bool(trajectory)}]
'''


def bound_code():
    facts = [dict(id=name, op="rows_equal", scope=name, fields=["value"], expected=[{"value": value}],
                  sources=[{"kind": "tool", "tool": "book"}])
             for name, value in (("written", 19), ("checked", True))]
    binding = dict(assertions=facts, allowed_variation="Only report the requested value.")
    return bind_grade_spec(GradeSpec(subgoals=[CheckSpec("book", "Book a value.", binding)]), OBSERVER)


def payload():
    opening = {"d": {"items": [None, False, 12]}}
    final = {"d": {"items": [None, False, 19]}}
    events = [dict(name="read", call_id=0, arguments=dict(amount=7), result="{}"),
              dict(name="book", call_id=1, arguments={}, result="{}"),
              dict(name="final_reply", call_id=2, arguments={}, result="done")]
    report = compile_grade_fcn(bound_code()).evaluate(events, opening, final)
    return dict(initial=opening, final=final, trajectory=events, updates=[None, ("d", final["d"])],
                expected=dict(coarse_reward=1, shaped_reward=1, success=True,
                              grade_report_sha256=report.evidence_digest()), shaped=True)


def test_bound_observers_receive_separate_ordinary_inputs_even_after_mutating_them():
    source, inputs = bound_code(), payload()
    grade = compile_grade_fcn(source)
    original = grade.evaluate_fn
    optimized = prefix_grader(grade)
    assert optimized is not grade
    for end in range(4):
        args = inputs["trajectory"][:end], inputs["initial"], inputs["final"]
        control = grade.evaluate(*args)
        assert not control.error
        assert optimized.evaluate(*args) == control
    assert inputs == payload()
    assert grade.evaluate_fn is original
    baseline = compute_credit(grade, fast_prefix=False, **inputs)
    assert baseline["status"] == "ok"
    assert compute_credit(grade, **inputs) == baseline
    assert in_worker(dict(inputs, code=source)) == baseline


def test_uncertified_grader_or_replaced_entry_point_is_not_optimized():
    source = bound_code()
    for unknown in (source.replace("def _gg_decode", "# new host\ndef _gg_decode"),
                    source + "\ndef evaluate(trajectory, initial_state, final_state):\n    return {}\n"):
        grader = compile_grade_fcn(unknown)
        assert prefix_grader(grader) is grader


def test_snapshots_preserve_json_types_and_fall_back_on_unsupported_objects():
    x = [0, -0.0, True, None, 2 ** 128, "\u4efb\u52a1", {"a": []}]
    image = _snapshot(x)
    a, b = deepcopy(image), deepcopy(image)
    assert type(a) is list and a == x
    assert list(map(type, a)) == list(map(type, x))
    a[-1]["a"].append("mutation")
    assert b == x == deepcopy(image)
    other = {"today": datetime.date(2026, 1, 1)}
    assert _snapshot(other) is other


def test_fast_terminal_disagreement_discards_optional_signal(monkeypatch):
    from src.rewards import step_credit
    normal = compile_grade_fcn(bound_code())
    broken = compile_grade_fcn(bound_code().replace("else bool(trajectory)", "else False"))
    monkeypatch.setattr(step_credit, "prefix_grader", lambda _: broken)
    assert compute_credit(normal, **payload()) == {"status": "prefix_mismatch"}


def test_queued_worker_cannot_get_a_fresh_budget_or_start_after_expiry(monkeypatch):
    from types import SimpleNamespace
    from src.rewards import step_credit
    starts = []

    def submit(command, **kwargs):
        starts.append(kwargs["timeout"])
        return SimpleNamespace(stdout='{"status":"ok"}')

    clock = iter([8., 9., 10., 9., 10.1])
    monkeypatch.setattr(step_credit, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(step_credit.subprocess, "run", submit)
    assert in_worker({}, deadline=10.)["status"] == "ok"
    with pytest.raises(subprocess.TimeoutExpired):
        in_worker({"unserializable": object()}, deadline=10.)
    with pytest.raises(subprocess.TimeoutExpired):
        in_worker({}, deadline=10.)
    assert starts == [1.]


@pytest.mark.parametrize("fast", (True, False))
def test_isolated_benchmark_records_timeouts_instead_of_imputing_an_answer(monkeypatch, fast):
    def timeout(task):
        assert task["fast_prefix"] is fast
        raise subprocess.TimeoutExpired("credit", 10)

    monkeypatch.setattr(replay, "in_worker", timeout)
    result, seconds = replay._time_worker("grade", {}, fast)
    assert result == {"status": "timeout"} and seconds >= 0

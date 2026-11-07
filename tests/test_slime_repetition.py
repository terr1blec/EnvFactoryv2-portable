"""Host-only stalled retries: preserve legitimate reuse, recovery and polling."""

import json

import pytest

from src.rollout.slime.repetition import RepetitionTracker, nonretryable_error, state_digest


def failure(code="PREDECESSOR_MISMATCH", **extra):
    return json.dumps({"error": {"code": code, "message": "v1 requires null", **extra}})


def observe_batch(tracker, calls):
    tracker.start_batch()
    for index, (name, arguments, result, before, after) in enumerate(calls):
        tracker.observe(index, name, arguments, result, before, after)
    return tracker.finish_batch()


def failed(name="import", arguments=None, before="state", after="state", result=None):
    return name, arguments or {"version": 1}, result or failure(), before, after


def test_single_retry_penalizes_only_third_and_later_calls():
    tracker = RepetitionTracker()
    assert observe_batch(tracker, [failed()]) == {}
    assert observe_batch(tracker, [failed()]) == {}
    assert observe_batch(tracker, [failed()]) == {0: "single"}
    assert observe_batch(tracker, [failed()]) == {0: "single"}


def test_repeated_batch_with_different_entities_selects_each_failed_call():
    tracker = RepetitionTracker()
    batch = [failed(arguments={"id": "A"}), failed(arguments={"id": "B"})]
    assert observe_batch(tracker, batch) == {}
    assert observe_batch(tracker, batch) == {}
    assert observe_batch(tracker, batch) == {0: "cycle", 1: "cycle"}


def test_short_cycle_spanning_assistant_turns_does_not_reset_on_tool_switch():
    tracker = RepetitionTracker()
    lookup = ("lookup", {"id": "x"}, '{"value": 1}', "state", "state")
    for _ in range(2):
        assert observe_batch(tracker, [failed()]) == {}
        assert observe_batch(tracker, [lookup]) == {}
    assert observe_batch(tracker, [failed()]) == {}
    # The completed third cycle contains a prior-turn failed call. The current
    # successful lookup is exempt; the next failed call gets the local signal.
    assert observe_batch(tracker, [lookup]) == {}
    assert observe_batch(tracker, [failed()]) == {0: "cycle"}


def test_batch_cycle_penalizes_failure_not_its_successful_lookup():
    tracker = RepetitionTracker()
    batch = [("lookup", {}, '{"value": 1}', "state", "state"), failed()]
    assert observe_batch(tracker, batch) == {}
    assert observe_batch(tracker, batch) == {}
    assert observe_batch(tracker, batch) == {1: "cycle"}


def test_wide_repeated_batch_is_detected_beyond_short_cycle_window():
    tracker = RepetitionTracker()
    batch = [failed(arguments={"id": index}) for index in range(7)]
    for _ in range(2):
        assert observe_batch(tracker, batch) == {}
    assert observe_batch(tracker, batch) == {index: "cycle" for index in range(7)}


def test_different_arguments_and_json_types_are_not_single_retries():
    tracker = RepetitionTracker()
    for value in (1, "1", None, False, 2):
        assert observe_batch(tracker, [failed(arguments={"id": value})]) == {}


def test_json_key_order_and_result_whitespace_do_not_hide_identical_retries():
    tracker = RepetitionTracker()
    assert observe_batch(tracker, [failed(arguments={"a": 1, "b": 2})]) == {}
    assert observe_batch(tracker, [failed(arguments={"b": 2, "a": 1})]) == {}
    compact = json.dumps(json.loads(failure()), separators=(",", ":"))
    assert observe_batch(tracker, [failed(arguments={"a": 1, "b": 2}, result=compact)]) == {0: "single"}


def test_state_changing_success_breaks_prior_failure_history():
    tracker = RepetitionTracker()
    observe_batch(tracker, [failed()])
    observe_batch(tracker, [failed()])
    assert observe_batch(tracker, [("prerequisite", {}, '{"ok": true}', "old", "new")]) == {}
    for _ in range(2):
        assert observe_batch(tracker, [failed(before="new", after="new")]) == {}
    assert observe_batch(tracker, [failed(before="new", after="new")]) == {0: "single"}


def test_failed_call_with_partial_state_mutation_is_not_a_stalled_retry():
    tracker = RepetitionTracker()
    for i in range(6):
        assert observe_batch(tracker, [failed(before=str(i), after=str(i + 1))]) == {}


def test_changed_state_or_changed_error_details_require_new_evidence():
    tracker = RepetitionTracker()
    observe_batch(tracker, [failed()])
    observe_batch(tracker, [failed()])
    assert observe_batch(tracker, [failed(before="new", after="new")]) == {}
    assert observe_batch(tracker, [failed(result=failure(field="different"))]) == {}


@pytest.mark.parametrize("result", [
    "null", "None", "[]", '{"ok": true}', '{"status": "pending"}',
    failure("NOT_FOUND"), failure("CONFLICT"), failure("TIMEOUT"),
    failure(retryable=True), '{"retryable": true, "error": {"code": "INVALID_ARGUMENT"}}',
    "Error calling import: timed out", '{"error": "unknown_error"}',
])
def test_nullable_success_polling_transient_and_unknown_outcomes_are_exempt(result):
    tracker = RepetitionTracker()
    for _ in range(6):
        assert observe_batch(tracker, [failed(result=result)]) == {}


def test_new_user_turn_clears_history():
    tracker = RepetitionTracker()
    observe_batch(tracker, [failed()])
    observe_batch(tracker, [failed()])
    tracker.reset()
    assert observe_batch(tracker, [failed()]) == {}


def test_prior_penalty_survives_later_state_progress_in_same_batch():
    tracker = RepetitionTracker()
    observe_batch(tracker, [failed()])
    observe_batch(tracker, [failed()])
    batch = [failed(), ("write", {}, '{"ok": true}', "old", "new")]
    assert observe_batch(tracker, batch) == {0: "single"}
    assert observe_batch(tracker, [failed()]) == {}


@pytest.mark.parametrize("minimum", [0, 1, -1, 2.5, True, "3"])
def test_invalid_threshold_is_rejected(minimum):
    with pytest.raises(ValueError, match="integer"):
        RepetitionTracker(minimum)


def test_state_hash_is_stable_and_errors_are_structured():
    assert state_digest({"a": 1, "b": 2}) == state_digest({"b": 2, "a": 1})
    assert nonretryable_error(failure("invalid_supersedes_version")) == "INVALID_SUPERSEDES_VERSION"
    assert nonretryable_error("the text contains INVALID_ARGUMENT") is None

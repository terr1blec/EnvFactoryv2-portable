import hashlib
import json

import pytest

from scripts.analysis.audit_reference_paths import family_contract, visibility
from scripts.analysis.audit_gate_credit import predict, score
from scripts.analysis.triage_unsolved import gate_case, route
from scripts.sft.freeze_teacher_shards import committed, freeze
from scripts.sft.preflight_teacher import copy_snapshots, task_identity
from scripts.sft.prepare_curriculum import action_mode, saturated_tasks
from scripts.sft.review_reference import review


def test_only_recover_mode_from_the_same_family_and_signed_reference(tmp_path):
    folder = tmp_path / "variant_v" / "phase_0"
    folder.mkdir(parents=True)
    task = dict(task_id="t", input_sha256="in", grade_fcn_sha256="gr", difficulty="hard",
                family_id="f", split_group="g", base_world_sha256="sha", status="ready")
    md = dict(task, variant_id="v", archetype="audit")
    family = dict(md, expected_action_mode="readonly_reply")
    manifest = dict(family_id="f", split_group="g", variants=[dict(family, folder=str(folder.parent))])
    path = tmp_path / "family.json"
    path.write_text(json.dumps(manifest))
    mode = family_contract(md, {"family": family}, folder)
    assert mode["mode_recovered"] and mode["expected_action_mode"] == "readonly_reply"
    with pytest.raises(ValueError, match="contract mismatch"):
        family_contract(dict(md, expected_action_mode="mutate"), {"family": family}, folder)
    with pytest.raises(ValueError, match="contract mismatch"):
        family_contract(dict(md, base_world_sha256="different"), {"family": family}, folder)
    manifest["variants"] *= 2
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="duplicate family"):
        family_contract(md, {"family": family}, folder)

    ref = {**task, **mode, "status": "verified", "success": True, "state": True, "constraints": 0,
           "missing": 0, "collateral": True, "invalid": 0, "trace_error": None, "changed_calls": 0,
           "final_changed": False, "changed_records": 0}

    def check(**fields):
        result, = review({"t": task}, {"t": dict(ref, **fields)})
        assert "expected_action_mode" not in result
        return result

    assert action_mode(check()) == "readonly_reply"
    assert check()["status"] == "ready"
    assert check(changed_calls=2)["status"] == "readonly_effect"  # reversed write
    assert check(changed_calls=2, expected_action_mode="noop_hold")["status"] == "hold_review"
    assert check(trace_error="snapshot_budget")["status"] == "unverified_effect"
    assert check(success=False)["status"] == "reference_grade_review"
    with pytest.raises(ValueError, match="does not belong"):
        check(grade_fcn_sha256="not the same")
    assert task["status"] == "ready"


def test_first_use_in_one_assistant_round_cannot_use_sibling_results():
    want = {"ID-123", "ID-456", "ID-789"}
    trace = [
        {"role": "assistant", "tools": [{"arguments": {}}, {"arguments": {"key": "ID-123"}}]},
        {"role": "tool", "tools": [{"result": "ID-123 ID-456"}, {"result": "ID-7890"}]},
        {"role": "assistant", "tools": [{"arguments": '{"one": "ID-456", "two": "ID-789"}'}]},
    ]
    assert visibility(trace, want) == ({"ID-123", "ID-789"}, {"ID-456"})
    assert visibility(trace, want, "ID-123 ID-789") == (set(), {"ID-456"})


def test_saturation_does_not_include_cutoffs_or_misnumbered_attempts():
    clean = dict(success=True, status="verified", term="completed")
    attempts = {("t", i): clean for i in range(8)}
    assert saturated_tasks(attempts) == {"t"}
    for change in (dict(term="length"), dict(success=False), dict(status="grade_mismatch")):
        assert not saturated_tasks({**attempts, ("t", 3): dict(clean, **change)})
    attempts["t", 8] = attempts.pop(("t", 2))
    assert not saturated_tasks(attempts)


def test_inflight_snapshot_only_tolerates_an_unfinished_last_line(tmp_path):
    log = tmp_path / "messages.jsonl"
    log.write_bytes(b'{"n":1}\n{"n"')
    receipt = {}
    assert list(committed(log, True, receipt)) == [{"n": 1}]
    assert receipt == {"bytes": 8, "sha256": hashlib.sha256(b'{"n":1}\n').hexdigest()}
    with pytest.raises(ValueError, match="Incomplete final"):
        list(committed(log, False, {}))
    log.write_bytes(b'bad\n{"n":1}\n')
    with pytest.raises(ValueError):
        list(committed(log, True, {}))


def test_snapshot_is_closed_disjoint_and_does_not_train_infrastructure_errors(tmp_path):
    (tmp_path / "envs").mkdir()
    path = tmp_path / "envs" / "office.py"
    path.write_bytes(b"# frozen")
    binding = dict(path="envs/office.py", sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    task = dict(id="t", prompt=[dict(role="user", content="check")], metadata=dict(
        grade_fcn_sha256="g", difficulty=dict(level="hard"), envs=dict(office=binding),
        input_identity=dict(digest="in", component_hashes=dict(query="q", opening="s", tools="a"))))
    catalog = {"t": dict(task_identity(task), status="ready")}
    plan = {"t": dict(input_sha256="in", route="wave_2", reps=[0, 1])}
    held = {"other": dict(task_id="dev", input_sha256="out", query_sha256="r", ecosystem=["elsewhere"])}
    source, log = tmp_path / "raw.jsonl", tmp_path / "attempts.jsonl"
    source.write_text(json.dumps(task) + "\n")
    attempts = [dict(row_idx=1, task_id="t", model="m", replicate=i, messages=task["prompt"],
                     termination_reason="api_error" if i == 3 else "completed") for i in range(8)]

    def snapshot(data, dest="out", reserved=held):
        log.write_text("".join(json.dumps(a) + "\n" for a in data))
        return freeze(source, [(source, log)], catalog, plan, reserved, tmp_path / dest)

    with pytest.raises(ValueError, match="Ineligible task"):
        snapshot(attempts, reserved=catalog)
    with pytest.raises(ValueError, match="Incomplete teacher slots"):
        snapshot(attempts[:-1])
    with pytest.raises(ValueError, match="duplicate teacher"):
        snapshot(attempts + [attempts[2]])
    assert snapshot(attempts)["valid_slots"] == {7: 1}
    assert (tmp_path / "out" / "envs" / "office.py").read_bytes() == path.read_bytes()
    assert len((tmp_path / "out" / "attempts_k8.jsonl").read_text().splitlines()) == 7
    assert snapshot(attempts + [dict(attempts[2], replicate=3)], "retry")["valid_slots"] == {8: 1}
    with pytest.raises(ValueError, match="snapshot path"):
        copy_snapshots({"office": dict(binding, path="../office.py")}, tmp_path, tmp_path / "out")
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Snapshot changed"):
        snapshot(attempts, "stale")


def test_triage_does_not_turn_timeouts_or_unsafe_completion_into_delivery_errors():
    done = dict(status="verified", term="completed", success=False, changes=[1], missed=0, invalid=[],
                step_status="hard_gate", constraints=0, collateral=False, delivery=True, shaped=0)
    assert gate_case(done)
    assert not gate_case(dict(done, missed=1))
    assert not gate_case(dict(done, invalid=[1]))
    assert route([], "ready", False) == "infrastructure"
    assert route([done], "ready", True) == "grade_review"
    assert route([done], "hold_review", False) == "reference_review"
    assert route([done], "ready", False) == "constraint_or_collateral"
    assert route([done, dict(done, collateral=True)], "ready", False) == "delivery"
    assert route([dict(done, term="length")], "ready", False) == "budget"
    assert route([dict(done, missed=2)], "ready", False) == "only_gate_failures"
    assert route([dict(done, missed=2, collateral=True, shaped=.3)], "ready", False) == "partial"


def test_gate_prediction_abstains_on_multiple_writers_and_mixed_records():
    def state(a, b=0):
        return {"orders": {"a": {"amount": a}, "b": {"amount": b}}}

    initial = {"office": state(0)}
    changes = [dict(env="office", collection="orders", id="a", fields=["amount"])]
    steps = [None, ("office", state(1))]
    assert predict(initial, steps, changes) == dict(status="sole_writer", call=1, isolated=True)
    assert not predict(initial, [("office", state(1, 2))], changes)["isolated"]
    assert predict(initial, steps + [("office", state(2))], changes)["status"] == "unknown_or_rewritten"
    assert predict(initial, steps, changes * 20)["status"] == "no_inventory"
    extras = changes + [dict(changes[0], id="b")]
    assert predict(initial, steps + [("office", state(1, 2))], extras)["status"] == "multiple_writers"


def test_gate_sweep_cannot_count_changed_evidence_as_observation_preserving():
    key = "example", 2
    hashes = dict(actions_sha256="a", state_sha256="s", trajectory_sha256="t")
    factual = dict(**hashes, task_id=key[0], rep=key[1], constraints=0, collateral=False)
    receipts = {key: dict(factual, changes=[1, 2])}
    candidates = {key: dict(**hashes, status="sole_writer", call=1, isolated=True, last_in_env=True)}
    item = dict(factual, kind="gate", call=1, failed_action=False, delivery_passed=True,
                changed_observations=1, same_state=False, outcome="passed", single_call=True)
    other = dict(item, call=2, outcome="missed")
    result = score(receipts, candidates, [item, other])
    assert result["all"]["tested"] == 2 and result["single"]["passed"] == 1
    assert result["single"]["unchanged"] == 0
    with pytest.raises(ValueError, match="Incomplete"):
        score(receipts, candidates, [item])
    with pytest.raises(ValueError, match="Mismatched"):
        score(receipts, candidates, [item, dict(other, state_sha256="different")])

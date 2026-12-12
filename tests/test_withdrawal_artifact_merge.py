"""V1-J: real action orchestration, deterministic offline correction/revision stages."""
import asyncio
from dataclasses import asdict, replace
import json

import pytest

import src.gen.env_gen.evolve as evo
from src.gen.env_gen.evolve import DEFECT_ACTIONS, EvolutionDecision, EvolutionResult
from src.gen.env_gen.library import atomic_bytes, json_bytes
from src.utils.decorator import ModelOutputError, ModelOutputValidationError
from tests.test_envgen_evolve import SOURCE, WRONG, _bare, _gauge, _library_bytes, fixture


def _json(path):
    return json.loads(path.read_bytes())


def _snapshot(folder):
    return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def _offline(fixture, monkeypatch, *, mode="dry_run", actions=1, repairs=3):
    gen = _bare(replace(fixture.config, evolve_mode=mode, max_evolve_actions=actions,
                        max_evolve_repairs=repairs))

    def forbidden(*args, **kwargs):
        pytest.fail("Withdrawal tests must never publish")

    monkeypatch.setattr(gen, "_publish_revision", forbidden)
    monkeypatch.setattr(evo, "commit", forbidden)
    return gen


def _rejection(decision, attempt=0):
    return EvolutionResult("rejected", f"Witness rejected on revision {attempt}", decision.action,
                           validation={"passed": False, "failure_stage": "regression"},
                           source_hashes={decision.environment: {"before": "baseline", "after": f"candidate-{attempt}"}})


def _run(gen, fixture, records, correct, *, index=0):
    logs = fixture.folder / "reports/environments/offline"
    asyncio.run(gen._run_action(index, fixture.decision, fixture.folder, logs, {}, {}, {}, {},
                                DEFECT_ACTIONS, "defects", records, correct=correct))
    return logs if gen.config.max_evolve_actions == 1 else logs / "actions" / f"{index:03d}"


@pytest.mark.parametrize("mode", ["publish", "dry_run"])
@pytest.mark.parametrize("actions,index", [(1, 0), (2, 1)])
@pytest.mark.parametrize("repairs", [1, 3])
def test_real_run_action_saves_actual_withdrawal_and_preserves_requested_identity(
        fixture, monkeypatch, mode, actions, index, repairs):
    gen = _offline(fixture, monkeypatch, mode=mode, actions=actions, repairs=repairs)
    requested = asdict(fixture.decision)
    corrected = EvolutionDecision("unchanged", reason="撤回: the witness cannot justify this repair")
    rejected = _rejection(fixture.decision)
    revisions, corrections, snapshots = [], [], []
    library_before = _library_bytes(fixture)
    metadata_before = (fixture.folder / "run.json").read_bytes()

    async def revise(folder, logs, decision, *args, **kwargs):
        revisions.append(decision)
        assert kwargs["validation_feedback"] is None
        atomic_bytes(logs / "baseline.py", SOURCE.encode())
        atomic_bytes(logs / "candidate.py", WRONG.encode())
        atomic_bytes(logs / "validation.json", json_bytes(rejected.validation))
        atomic_bytes(logs / "revision.diff", b"deterministic rejected candidate\n")
        return rejected

    async def correct(feedback, decision):
        corrections.append(decision)
        assert decision is fixture.decision
        assert feedback["reason"] == rejected.reason
        assert "initial_state" not in feedback["previous_decision"]["regression"]
        logs = fixture.folder / "reports/environments/offline"
        action_logs = logs if actions == 1 else logs / "actions" / f"{index:03d}"
        prior = action_logs / "attempts/000"
        assert _json(prior / "decision.json") == requested
        assert _json(prior / "result.json") == rejected.to_dict()
        assert (prior / "baseline.py").read_bytes() == SOURCE.encode()
        assert (prior / "candidate.py").read_bytes() == WRONG.encode()
        snapshots.append((prior, _snapshot(prior)))
        return [corrected]

    gen._revise_and_validate = revise
    records = []
    logs = _run(gen, fixture, records, correct, index=index)
    attempt = logs / "attempts/001"
    # This assertion order records the precise pre-port defect: result exists, decision does not.
    assert _json(attempt / "result.json") == EvolutionResult(
        "rejected", f"Correction withdrawn: {corrected.reason}", fixture.decision.action).to_dict()
    assert (attempt / "decision.json").is_file(), "withdrawal result exists but actual corrected decision is missing"
    assert (attempt / "decision.json").read_bytes() == json_bytes(asdict(corrected))
    assert _json(attempt / "decision.json") != requested
    assert _json(logs / "decision.json") == requested
    assert revisions == corrections == [fixture.decision]
    assert asdict(fixture.decision) == requested
    assert all(_snapshot(path) == saved for path, saved in snapshots)
    assert sorted(path.name for path in (logs / "attempts").iterdir()) == ["000", "001"]
    [record] = records
    assert record["reason"] == rejected.reason and record["outcome"] == "rejected"
    assert record["decision"]["action"] == "repair" and record["environment"] == "Counter"
    assert record["validation"] == rejected.validation and record["source_hashes"] == rejected.source_hashes
    assert record["attempts"][-1]["reason"] == f"Correction withdrawn: {corrected.reason}"
    assert _json(logs / "result.json") == record
    assert _library_bytes(fixture) == library_before
    if mode == "publish":
        saved = _json(fixture.folder / "run.json")["evolution"]
        assert saved == evo._aggregate_actions(records).to_dict()
    else:
        assert (fixture.folder / "run.json").read_bytes() == metadata_before


@pytest.mark.parametrize("mode", ["publish", "dry_run", "critique_only"])
@pytest.mark.parametrize("actions", [1, 2])
def test_evolve_preserves_single_and_parallel_aggregates_without_publication(fixture, monkeypatch, mode, actions):
    decisions = [fixture.decision]
    candidates = {"Counter": replace(fixture.candidate, source=WRONG.encode())}
    if actions == 2:
        decision, candidate, _, _ = _gauge(fixture)
        decisions.append(decision)
        candidates["Gauge"] = replace(candidate, source=WRONG.replace("Counter", "Gauge").encode())
    gen = _offline(fixture, monkeypatch, mode=mode, actions=actions)
    revised, corrected, snapshots = [], {}, []
    library_before = _library_bytes(fixture)
    metadata_before = (fixture.folder / "run.json").read_bytes()

    async def critique(context, folder, *args, **kwargs):
        if context.previous_decision is None:
            context.block_verdicts = {"B1": "environment: observed increment mismatch"}
            return decisions
        env = context.previous_decision.environment
        corrected[env] = EvolutionDecision("unchanged", reason=f"Withdraw {env}, not its sibling")
        root, = (folder / "reports/environments").iterdir()
        index = next(i for i, item in enumerate(decisions) if item.environment == env)
        logs = root if actions == 1 else root / "actions" / f"{index:03d}"
        prior = logs / "attempts/000"
        assert (prior / "baseline.py").is_file() and (prior / "candidate.py").is_file()
        snapshots.append((prior, _snapshot(prior)))
        return [corrected[env]]

    async def revise(**kwargs):
        revised.append(kwargs["env_name"])
        return candidates[kwargs["env_name"]]

    gen._critique, gen.revise = critique, revise
    result = asyncio.run(gen.evolve(fixture.folder))
    assert result.outcome == ("proposed" if mode == "critique_only" else "rejected"), result
    assert len(result.actions) == actions
    assert result.changed_environments == []
    assert result.blocks == {"B1": "environment: observed increment mismatch"}
    assert sorted(revised) == ([] if mode == "critique_only" else sorted(candidates))
    root = fixture.folder / result.artifact_path
    assert _json(root / "decision.json") == (asdict(decisions[0]) if actions == 1 else list(map(asdict, decisions)))
    assert _json(root / "result.json") == result.to_dict()
    for index, record in enumerate(result.actions):
        logs = fixture.folder / record["artifact_path"]
        assert logs == (root if actions == 1 else root / "actions" / f"{index:03d}")
        assert _json(logs / "decision.json") == asdict(decisions[index])
        if mode == "critique_only":
            assert len(record["attempts"]) == 1 and not (logs / "attempts/001").exists()
        else:
            assert len(record["attempts"]) == 2
            assert (logs / "attempts/001/decision.json").read_bytes() == json_bytes(asdict(corrected[record["environment"]]))
            assert record["reason"] == _json(logs / "attempts/000/result.json")["reason"]
            assert record["validation"]["passed"] is False
            assert record["attempts"][-1]["reason"].startswith("Correction withdrawn:")
    assert all(_snapshot(path) == saved for path, saved in snapshots)
    assert _library_bytes(fixture) == library_before
    if mode == "publish":
        assert _json(fixture.folder / "run.json")["evolution"] == result.to_dict()
    else:
        assert (fixture.folder / "run.json").read_bytes() == metadata_before


def test_withdrawal_after_a_valid_correction_saves_neither_initial_nor_stale_decision(fixture, monkeypatch):
    gen = _offline(fixture, monkeypatch)
    corrected = replace(fixture.decision, regression={**fixture.decision.regression,
                        "initial_state": {"Counter": {"value": 0}}})
    withdrawn = EvolutionDecision("unchanged", reason="Correction still cannot establish the witness")
    revisions, corrections, snapshots = [], [], []

    async def revise(folder, logs, decision, *args, **kwargs):
        revisions.append(decision)
        return _rejection(decision, len(revisions) - 1)

    async def correct(feedback, decision):
        corrections.append(decision)
        prior = fixture.folder / "reports/environments/offline/attempts" / f"{len(corrections) - 1:03d}"
        snapshots.append((prior, _snapshot(prior)))
        return [corrected if len(corrections) == 1 else withdrawn]

    gen._revise_and_validate = revise
    records = []
    logs = _run(gen, fixture, records, correct)
    assert revisions == corrections == [fixture.decision, corrected]
    assert _json(logs / "attempts/000/decision.json") == asdict(fixture.decision)
    assert _json(logs / "attempts/001/decision.json") == asdict(corrected)
    assert (logs / "attempts/002/decision.json").read_bytes() == json_bytes(asdict(withdrawn))
    assert _json(logs / "decision.json") == asdict(corrected)
    assert all(_snapshot(path) == saved for path, saved in snapshots)
    assert records[0]["reason"] == "Witness rejected on revision 1"
    assert len(records[0]["attempts"]) == 3 and not (logs / "attempts/003").exists()


@pytest.mark.parametrize("mode", ["publish", "dry_run", "critique_only"])
@pytest.mark.parametrize("actions", [1, 2])
def test_zero_repairs_has_no_correction_or_invented_attempt(fixture, monkeypatch, mode, actions):
    gen = _offline(fixture, monkeypatch, mode=mode, actions=actions, repairs=0)
    revisions = []

    async def revise(*args, **kwargs):
        revisions.append(True)
        return _rejection(fixture.decision)

    async def correct(*args):
        pytest.fail("No correction is permitted when the repair budget is zero")

    gen._revise_and_validate = revise
    records = []
    logs = _run(gen, fixture, records, correct)
    assert len(revisions) == (0 if mode == "critique_only" else 1)
    assert _json(logs / "decision.json") == asdict(fixture.decision)
    assert not (logs / "attempts").exists()
    assert len(records[0]["attempts"]) == 1
    assert records[0]["outcome"] == ("proposed" if mode == "critique_only" else "rejected")


@pytest.mark.parametrize("repairs", [1, 3])
@pytest.mark.parametrize("final_outcome", ["rejected", "would_publish"])
def test_valid_corrections_keep_existing_retry_budget_and_success_path(fixture, monkeypatch, repairs, final_outcome):
    gen = _offline(fixture, monkeypatch, repairs=repairs)
    revisions, corrections = [], []

    async def revise(folder, logs, decision, *args, **kwargs):
        revisions.append(decision)
        if len(revisions) == repairs + 1 and final_outcome == "would_publish":
            return EvolutionResult("would_publish", "Corrected candidate validated", decision.action,
                                   [decision.environment], {"passed": True})
        return _rejection(decision, len(revisions) - 1)

    async def correct(feedback, decision):
        corrections.append(decision)
        return [replace(decision)]

    gen._revise_and_validate = revise
    records = []
    logs = _run(gen, fixture, records, correct)
    assert len(revisions) == repairs + 1 and len(corrections) == repairs
    assert records[0]["outcome"] == final_outcome
    assert len(records[0]["attempts"]) == repairs + 1
    assert not (logs / "attempts" / f"{repairs + 1:03d}").exists()
    for attempt in range(repairs + 1):
        assert _json(logs / "attempts" / f"{attempt:03d}" / "decision.json") == asdict(fixture.decision)


@pytest.mark.parametrize("error", [ModelOutputError, ModelOutputValidationError])
def test_invalid_correction_keeps_incomplete_semantics_without_inventing_a_decision(fixture, monkeypatch, error):
    gen = _offline(fixture, monkeypatch)
    rejected = _rejection(fixture.decision)
    revisions = []

    async def revise(*args, **kwargs):
        revisions.append(True)
        return rejected

    async def correct(*args):
        raise error("invalid correction fixture")

    gen._revise_and_validate = revise
    records = []
    logs = _run(gen, fixture, records, correct)
    assert revisions == [True]
    assert records[0]["outcome"] == "incomplete" and records[0]["validation"] == rejected.validation
    assert "invalid correction fixture" in records[0]["reason"]
    assert len(records[0]["attempts"]) == 2
    assert (logs / "attempts/001/result.json").is_file()
    assert not (logs / "attempts/001/decision.json").exists()
    assert _json(logs / "decision.json") == asdict(fixture.decision)
    assert _json(logs / "attempts/000/result.json") == rejected.to_dict()


@pytest.mark.parametrize("outcome,validation", [
    ("rejected", {"passed": False, "failure_stage": "stale"}),
    ("rejected", {}), ("failed", {"passed": False}), ("incomplete", {"passed": False}),
])
def test_only_retryable_validation_rejection_can_reach_correction(fixture, monkeypatch, outcome, validation):
    gen = _offline(fixture, monkeypatch)

    async def revise(*args, **kwargs):
        return EvolutionResult(outcome, "Not eligible for a correction", "repair", validation=validation)

    async def correct(*args):
        pytest.fail("A stale, non-validation or failed attempt cannot request a correction")

    gen._revise_and_validate = revise
    records = []
    logs = _run(gen, fixture, records, correct)
    assert records[0]["outcome"] == outcome and len(records[0]["attempts"]) == 1
    assert not (logs / "attempts/001").exists()


def test_withdrawal_decision_write_error_propagates_before_write_without_expanding_policy(fixture, monkeypatch):
    gen = _offline(fixture, monkeypatch)
    snapshots = []

    async def revise(*args, **kwargs):
        return _rejection(fixture.decision)

    async def correct(*args):
        prior = fixture.folder / "reports/environments/offline/attempts/000"
        snapshots.append((prior, _snapshot(prior)))
        return [EvolutionDecision("unchanged", reason="Withdraw before injected I/O failure")]

    real_atomic = evo.atomic_bytes

    def fail_before_write(path, content):
        if path.parts[-3:] == ("attempts", "001", "decision.json"):
            raise OSError("injected before withdrawal decision write")
        return real_atomic(path, content)

    gen._revise_and_validate = revise
    monkeypatch.setattr(evo, "atomic_bytes", fail_before_write)
    records = []
    with pytest.raises(OSError, match="injected before withdrawal decision write"):
        _run(gen, fixture, records, correct)
    logs = fixture.folder / "reports/environments/offline"
    assert records == []
    assert all(_snapshot(path) == saved for path, saved in snapshots)
    assert _json(logs / "decision.json") == asdict(fixture.decision)
    assert not (logs / "attempts/001/decision.json").exists()
    assert not (logs / "attempts/001/result.json").exists()

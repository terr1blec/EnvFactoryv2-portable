"""V1-E shared baseline integrity: real files and locks, no models or publication."""
import asyncio
from contextlib import contextmanager
from dataclasses import replace
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

import src.gen.env_gen.evolve as evolution
from src.gen.env_gen.library import sha256_bytes
from tests.test_envgen_evolve import FIXED, SOURCE, _bare, _gauge, fixture


ERROR = "Registered environment Counter differs from its published source hash"


def _registry(fixture, **changes):
    registry = json.loads(fixture.registry.read_bytes())
    registry["Counter"].update(changes)
    fixture.registry.write_text(json.dumps(registry))
    return registry


def _protected_bytes(fixture):
    paths = [fixture.registry, *fixture.shared.rglob("*")]
    return {path: path.read_bytes() for path in paths if path.is_file()}


def test_matching_hash_keeps_metadata_contracts_and_entry_fields(fixture):
    registry = _registry(fixture, provenance={"owner": ["native"]}, admitted_at="prior-publication")
    judge = fixture.config.judge_folder / "Counter.json"
    history = fixture.shared / "evolution" / "Counter.json"
    research = fixture.config.research_folder / "Counter.md"
    judge.write_text(json.dumps({"guidelines": ["Preserve negative rejection"], "admitted": True}))
    history.parent.mkdir(exist_ok=True)
    history.write_text(json.dumps({"revisions": [{"published_at": "prior", "action": "repair",
        "reason": "Keep the counter", "review_notes": ["Retain get"]}]}))
    research.write_text("Counter research, including non-ASCII: 计数器")
    contract = {"name": "CounterFlow", "description": "Shared counter workflow", "keywords": ["counter"],
                "facts": "Do not change the unit", "environments": {"Counter": "Maintain the count"}}
    fixture.config.ecosystem_config_path.write_text(json.dumps({"CounterFlow": contract}))
    before = _protected_bytes(fixture)

    environments, entries, baselines = _bare(fixture.config)._shared_environments(fixture.folder)

    assert entries == {"Counter": registry["Counter"]}
    assert environments == {"Counter": {
        "source": SOURCE, "baseline": SOURCE.encode(), "sketch": fixture.sketch,
        "research": research.read_text(), "shared_contracts": {"CounterFlow": contract},
        "guidelines": ["Preserve negative rejection"],
        "publications": ["prior repair: Keep the counter Open review notes: Retain get"],
    }}
    assert baselines == {"Counter": {path.resolve(): path.read_bytes() for path in (
        fixture.config.sketch_folder / "Counter.json", judge, history, research)}}
    entries["Counter"]["provenance"]["owner"].append("local-only")
    assert _protected_bytes(fixture) == before


@pytest.mark.parametrize("declared", ["0" * 64, "not-a-digest", True], ids=["digest", "opaque", "truthy"])
def test_truthy_mismatched_hash_rejects_without_repair(fixture, declared):
    _registry(fixture, code_sha256=declared)
    before = _protected_bytes(fixture)

    with pytest.raises(ValueError, match=f"^{ERROR}$"):
        _bare(fixture.config)._shared_environments(fixture.folder)

    assert _protected_bytes(fixture) == before


@pytest.mark.parametrize("declared", ["missing", None, "", False])
def test_legacy_missing_or_falsy_hash_is_not_backfilled(fixture, declared):
    registry = json.loads(fixture.registry.read_bytes())
    if declared == "missing":
        del registry["Counter"]["code_sha256"]
    else:
        registry["Counter"]["code_sha256"] = declared
    fixture.registry.write_text(json.dumps(registry))
    # Legacy compatibility does not silently require equality with the batch copy.
    fixture.source_path.write_text(FIXED)
    before = _protected_bytes(fixture)

    environments, entries, baselines = _bare(fixture.config)._shared_environments(fixture.folder)

    assert environments["Counter"]["baseline"] == FIXED.encode()
    assert environments["Counter"]["changed_since_batch"] is True
    assert entries["Counter"] == registry["Counter"]
    assert environments["Counter"]["shared_contracts"] == {}
    assert environments["Counter"]["guidelines"] == environments["Counter"]["publications"] == []
    assert environments["Counter"]["research"] == ""
    assert baselines["Counter"][(fixture.config.judge_folder / "Counter.json").resolve()] is None
    assert baselines["Counter"][(fixture.shared / "evolution" / "Counter.json").resolve()] is None
    assert baselines["Counter"][(fixture.config.research_folder / "Counter.md").resolve()] is None
    assert _protected_bytes(fixture) == before


@pytest.mark.parametrize("current,snapshot", [(FIXED, SOURCE), (SOURCE, FIXED)], ids=["new-current", "old-current"])
def test_registered_current_not_batch_hash_defines_the_baseline(fixture, current, snapshot):
    fixture.source_path.write_text(current)
    frozen = fixture.folder / "envs" / "Counter.py"
    frozen.write_text(snapshot)
    _registry(fixture, code_sha256=sha256_bytes(current.encode()))
    before = _protected_bytes(fixture)

    environments, entries, _ = _bare(fixture.config)._shared_environments(fixture.folder)

    assert environments["Counter"]["source"] == current
    assert environments["Counter"]["baseline"] == current.encode()
    assert environments["Counter"]["changed_since_batch"] is True
    assert entries["Counter"]["code_sha256"] == sha256_bytes(current.encode())
    assert frozen.read_text() == snapshot
    assert _protected_bytes(fixture) == before


def test_matching_frozen_batch_hash_cannot_authorize_changed_current(fixture):
    fixture.source_path.write_text(FIXED)
    before = _protected_bytes(fixture)
    assert json.loads(fixture.registry.read_bytes())["Counter"]["code_sha256"] == sha256_bytes(SOURCE.encode())

    with pytest.raises(ValueError, match=f"^{ERROR}$"):
        _bare(fixture.config)._shared_environments(fixture.folder)

    assert _protected_bytes(fixture) == before


@pytest.mark.parametrize("mismatch", [None, "Counter", "Gauge"], ids=["all-match", "first-mismatch", "last-mismatch"])
def test_each_eligible_environment_requires_its_own_matching_hash(fixture, mismatch):
    _gauge(fixture)
    if mismatch:
        path = fixture.config.tool_folder / f"{mismatch}.py"
        path.write_bytes(path.read_bytes() + b"\n# unregistered edit\n")
    before = _protected_bytes(fixture)
    gen = _bare(fixture.config)

    if mismatch:
        with pytest.raises(ValueError, match=f"Registered environment {mismatch} differs from its published source hash"):
            gen._shared_environments(fixture.folder)
    else:
        environments, entries, baselines = gen._shared_environments(fixture.folder)
        assert list(environments) == list(entries) == list(baselines) == ["Counter", "Gauge"]
        for env in environments:
            assert entries[env]["code_sha256"] == sha256_bytes(environments[env]["baseline"])
            assert "changed_since_batch" not in environments[env]
    assert _protected_bytes(fixture) == before


@pytest.mark.parametrize("case", ["unregistered", "invalid-name", "outside", "missing-source", "missing-sketch",
                                  "symlink-escape", "non-python-snapshot"])
def test_existing_name_path_and_sketch_filters_still_skip_ineligible_entries(fixture, case):
    name = "Bad_Name" if case == "invalid-name" else "Skipped"
    suffix = ".txt" if case == "non-python-snapshot" else ".py"
    (fixture.folder / "envs" / f"{name}{suffix}").write_text(SOURCE)
    source = fixture.config.tool_folder / f"{name}.py"
    if case == "outside":
        source = fixture.tmp / f"{name}.py"
    if case == "symlink-escape":
        outside = fixture.tmp / "outside.py"
        outside.write_text(SOURCE)
        source.symlink_to(outside)
    elif case != "missing-source":
        source.write_text(SOURCE)
    if case != "missing-sketch":
        (fixture.config.sketch_folder / f"{name}.json").write_text(json.dumps(fixture.sketch))
    registry = json.loads(fixture.registry.read_bytes())
    if case != "unregistered":
        registry[name] = {"path": str(source), "code_sha256": "deliberately-mismatched"}
    fixture.registry.write_text(json.dumps(registry))
    before = _protected_bytes(fixture)

    environments, entries, baselines = _bare(fixture.config)._shared_environments(fixture.folder)

    assert list(environments) == list(entries) == list(baselines) == ["Counter"]
    assert _protected_bytes(fixture) == before


@pytest.mark.parametrize("mismatch", [False, True], ids=["matching", "mismatching"])
def test_guard_uses_single_source_read_inside_existing_lock_context(fixture, monkeypatch, mismatch):
    if mismatch:
        fixture.source_path.write_bytes(b"\xff unpublished bytes must be rejected before UTF-8 decoding")
    actual_locks, actual_read, actual_hash = evolution._locks, Path.read_bytes, evolution.sha256_bytes
    state = {"locked": False, "reads": [], "hashes": [], "current": None, "contexts": 0}

    @contextmanager
    def observed_locks(config):
        assert config is fixture.config
        with actual_locks(config):
            state["locked"] = True
            state["contexts"] += 1
            try:
                yield
            finally:
                state["locked"] = False

    def read(path):
        assert state["locked"], f"Read outside existing locks: {path}"
        state["reads"].append(path.resolve())
        if path.resolve() == fixture.source_path.resolve():
            assert state["reads"].count(path.resolve()) == 1, "Source must not be reopened for hashing"
            state["current"] = actual_read(path)
            return state["current"]
        return actual_read(path)

    def digest(value):
        assert state["locked"], "Hash validation must remain under existing locks"
        assert value is state["current"], "Validate the exact bytes used for the baseline"
        state["hashes"].append(value)
        return actual_hash(value)

    monkeypatch.setattr(evolution, "_locks", observed_locks)
    monkeypatch.setattr(Path, "read_bytes", read)
    monkeypatch.setattr(evolution, "sha256_bytes", digest)
    gen = _bare(fixture.config)
    if mismatch:
        with pytest.raises(ValueError, match=f"^{ERROR}$"):
            gen._shared_environments(fixture.folder)
        assert state["reads"] == [fixture.registry.resolve(), fixture.source_path.resolve()]
    else:
        environments, _, _ = gen._shared_environments(fixture.folder)
        assert environments["Counter"]["baseline"] is state["current"]
    assert state["hashes"] == [state["current"]]
    assert state["reads"].count(fixture.source_path.resolve()) == 1
    assert state["contexts"] == 1 and state["locked"] is False


@pytest.mark.parametrize("mode", ["publish", "dry_run", "critique_only"])
def test_evolve_hash_failure_precedes_critique_models_code_and_publication(fixture, monkeypatch, mode):
    fixture.source_path.write_text(FIXED)
    config = replace(fixture.config, evolve_mode=mode)
    gen = _bare(config)
    blocked = {}
    for name in ("_critique", "_run_stage", "revise", "_review", "_build_requested"):
        blocked[name] = AsyncMock(side_effect=AssertionError(f"{name} must not run"))
        monkeypatch.setattr(gen, name, blocked[name])
    for name in ("_load_model", "_publish_revision"):
        blocked[name] = Mock(side_effect=AssertionError(f"{name} must not run"))
        monkeypatch.setattr(gen, name, blocked[name])
    blocked["commit"] = Mock(side_effect=AssertionError("No publication may be attempted"))
    monkeypatch.setattr(evolution, "commit", blocked["commit"])
    before = _protected_bytes(fixture)
    frozen = (fixture.folder / "envs" / "Counter.py").read_bytes()
    run_before = (fixture.folder / "run.json").read_bytes()

    result = asyncio.run(gen.evolve(fixture.folder))

    assert result.outcome == "failed"
    assert result.reason == f"ValueError: {ERROR}"
    assert result.changed_environments == [] and result.actions == [] and result.source_hashes == {}
    for stage in blocked.values():
        stage.assert_not_called()
    assert not hasattr(gen, "critique_agent") and not hasattr(gen, "code_agent") and gen.tool_manager is None
    assert _protected_bytes(fixture) == before
    assert (fixture.folder / "envs" / "Counter.py").read_bytes() == frozen
    assert not fixture.receipt.exists()
    reports = fixture.folder / result.artifact_path
    assert not (reports / "decision.json").exists() and not (reports / "candidate.py").exists()
    assert json.loads((reports / "result.json").read_bytes())["reason"] == result.reason
    if mode == "publish":
        assert json.loads((fixture.folder / "run.json").read_bytes())["evolution"]["outcome"] == "failed"
    else:
        assert (fixture.folder / "run.json").read_bytes() == run_before

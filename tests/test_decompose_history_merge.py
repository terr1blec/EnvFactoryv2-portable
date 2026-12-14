"""Published witnesses remain promises during a scoped, dry-run decomposition."""
import asyncio
from copy import deepcopy
from dataclasses import replace
import hashlib
import json

import pytest

from src.gen.env_gen.consumers import capture_consumers
from src.gen.env_gen.evolve import parse_decision
from src.gen.env_gen.validation import _manager, replay_retained_regressions, validate_candidate
from tests.test_envgen_decompose import AFTER, BEFORE, _bare, _build


HISTORICAL_WORLD = {"Orders": {
    "orders": [{"id": "o-old", "shipment_id": "s-old", "note": "retain historical note"}],
    "shipments": [{"id": "s-old", "status": "delivered", "tracking": "OLD-123"}],
}}
HISTORICAL_CALL = {"tool": "orders_get_order", "arguments": {"order_id": "o-old"}}
COMPATIBLE = {
    "initial_state": HISTORICAL_WORLD,
    "calls": [HISTORICAL_CALL],
    "assertions": [
        {"target": "result", "call": 0, "path": ["note"], "equals": "retain historical note"},
        {"target": "state", "path": ["Orders", "orders", 0, "note"], "equals": "retain historical note"},
    ],
    "scope": ["get_order"],
}
SHAPE_PROMISE = {
    "initial_state": HISTORICAL_WORLD,
    "calls": [HISTORICAL_CALL],
    "assertions": [{"target": "result", "call": 0, "path": ["shipment_status"], "equals": "delivered"}],
    "scope": ["get_order"],
}
# Only the scoped read changes. Current o1 references cannot observe this older-opening defect.
BROKEN = AFTER.replace(
    'return {"id": order.id, "note": order.note, "shipment_id": order.shipment_id}',
    'return {"id": order.id, "note": "" if order.id == "o-old" else order.note, '
    '"shipment_id": order.shipment_id}',
)


def build_case(tmp_path):
    world = _build(tmp_path, reference=True)
    # Never load the checkout's real ecosystem registry or run a publication/model.
    world.config.ecosystem_config_path = tmp_path / "configs" / "ecosystems.json"
    world.config.ecosystem_config_path.write_text("{}")
    return world


def install_history(world, regressions, *, location="history", member="Orders"):
    path = ((world.config.tool_folder.parent / "evolution") if location == "history"
            else world.config.judge_folder) / f"{member}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"action": "repair", "reason": "Published public behavior", "regression": deepcopy(item)}
            for item in regressions]
    path.write_text(json.dumps({"env_name": member, "revisions": rows}))
    return path


def validate(world, source=AFTER, regressions=()):
    return validate_candidate(world.folder, "Orders", BEFORE.encode(),
                              replace(world.candidate, source=source.encode()), world.decision,
                              world.staging, [], regressions=regressions)


def baseline_replay(world, regressions):
    manager = _manager(world.folder, "Orders", world.source_path, world.staging, "published")
    try:
        return replay_retained_regressions(manager, manager, regressions)
    finally:
        manager.shutdown()


def dry_run(world, source=AFTER, *, on_revise=None):
    gen = _bare(world.config)

    async def critique(context, folder, packet, environments, actions, mode, **_kwargs):
        assert actions == ("decompose",) and mode == "complexity"
        return [parse_decision(deepcopy(world.decision.__dict__), folder, set(environments), actions)]

    async def revise(**kwargs):
        assert kwargs["scope"] == {"get_order"}
        assert kwargs["additive"] is True
        if on_revise:
            on_revise()
        return replace(world.candidate, source=source.encode())

    def forbidden(*_args, **_kwargs):
        pytest.fail("Dry-run history fixture attempted a live model or publication")

    gen._critique, gen.revise = critique, revise
    gen._load_model = gen._publish_revision = forbidden
    return asyncio.run(gen.evolve(world.folder))


def protected_files(world):
    files = {path: path.read_bytes() for path in world.config.tool_folder.parent.rglob("*") if path.is_file()}
    files.update({path: path.read_bytes() for path in world.config.environment_config_path.parent.glob("*.json")})
    files.update({path: path.read_bytes() for path in world.folder.rglob("*") if path.is_file()})
    return files


def assert_unchanged(protected):
    assert all(path.read_bytes() == value for path, value in protected.items())


def add_archive(world):
    source = BEFORE.replace("Orders", "Archive")
    source_path = world.config.tool_folder / "Archive.py"
    source_path.write_text(source)
    snapshot = world.folder / "envs" / "Archive.py"
    snapshot.write_text(source)
    digest = hashlib.sha256(source.encode()).hexdigest()
    sketch = {"name": "Archive", "tools": [{"name": "get_order", "behavior": "read-only"},
              {"name": "add_note", "behavior": "writes the note on an order"}], "guidelines": []}
    (world.config.sketch_folder / "Archive.json").write_text(json.dumps(sketch))
    registry = json.loads(world.config.environment_config_path.read_text())
    registry["Archive"] = {"path": str(source_path), "mode": "complex", "code_sha256": digest}
    world.config.environment_config_path.write_text(json.dumps(registry))
    for filename in ("run.json", "lifecycle.json"):
        path = world.folder / filename
        data = json.loads(path.read_text())
        data["environment_bindings"]["Archive"] = {
            "path": "envs/Archive.py", "source_path": str(source_path), "sha256": digest}
        path.write_text(json.dumps(data))


def test_reference_reconstruction_passes_but_real_historical_opening_regresses(tmp_path):
    world = build_case(tmp_path)
    promise = deepcopy(COMPATIBLE)
    assert baseline_replay(world, [promise]) == 1
    sampled = validate(world, BROKEN)
    assert sampled["passed"] and sampled["checks"]["regression"] == "passed", sampled
    assert sampled["reference_replays"] == 1 and sampled["decomposition"], sampled
    retained = validate(world, BROKEN, [promise])
    assert retained["checks"]["references"] == "passed", retained
    assert not retained["passed"] and retained["failure_stage"] == "preservation", retained
    assert "previously published public witness regressed" in retained["reason"]
    assert promise == COMPATIBLE


def test_compatible_decomposition_passes_real_retained_replay(tmp_path):
    world = build_case(tmp_path)
    assert baseline_replay(world, [COMPATIBLE]) == 1
    report = validate(world, regressions=[deepcopy(COMPATIBLE)])
    assert report["passed"] and report["reference_replays"] == 1, report
    assert report["preservation_replays"] == 1 and report["checks"]["preservation"] == "passed"


def test_historical_read_shape_blocks_an_intentional_shape_change_without_rewriting(tmp_path):
    world = build_case(tmp_path)
    promise = deepcopy(SHAPE_PROMISE)
    assert baseline_replay(world, [promise]) == 1
    assert validate(world)["passed"]
    report = validate(world, regressions=[promise])
    assert report["checks"]["regression"] == report["checks"]["references"] == "passed", report
    assert not report["passed"] and report["failure_stage"] == "preservation", report
    assert '<absent>' in report["reason"]
    assert promise == SHAPE_PROMISE


@pytest.mark.parametrize("location", ["history", "legacy"])
@pytest.mark.parametrize("case", ["regressed", "compatible", "shape_conflict"])
def test_orchestration_retains_native_and_legacy_published_promises(tmp_path, location, case):
    world = build_case(tmp_path)
    promise = SHAPE_PROMISE if case == "shape_conflict" else COMPATIBLE
    history = install_history(world, [promise], location=location)
    saved = history.read_bytes()
    protected = protected_files(world)
    snapshot = capture_consumers(world.config, ["Orders"])
    # Hard captures the history bytes for staleness, not as local consumer regression cases.
    assert snapshot.files[history.resolve()] == saved
    assert snapshot.regressions == {} and snapshot.consumers == {}
    result = dry_run(world, BROKEN if case == "regressed" else AFTER)
    if case == "compatible":
        assert result.outcome == "would_publish", result
        assert result.validation["preservation_replays"] == 1, result.validation
        assert result.validation["checks"]["preservation"] == "passed"
        assert result.validation["consumers"]["passed"] is True
    else:
        assert result.outcome == "rejected", result
        assert result.validation["failure_stage"] == "preservation", result.validation
        assert "previously published public witness regressed" in result.reason
    assert result.validation["reference_replays"] == 1
    assert history.read_bytes() == saved
    assert_unchanged(protected)


@pytest.mark.parametrize("mode", ["missing", "empty", "object_fallback", "history_over_legacy"])
def test_empty_history_and_existing_legacy_precedence_are_unchanged(tmp_path, mode):
    world = build_case(tmp_path)
    if mode != "missing":
        path = install_history(world, [])
        if mode in ("object_fallback", "history_over_legacy"):
            install_history(world, [COMPATIBLE if mode == "object_fallback" else SHAPE_PROMISE], location="legacy")
        if mode == "object_fallback":
            path.write_text("{}")
    result = dry_run(world)
    assert result.outcome == "would_publish", result
    assert result.validation["preservation_replays"] == (1 if mode == "object_fallback" else 0)
    assert result.validation["checks"]["preservation"] == ("passed" if mode == "object_fallback" else "skipped")


def test_retained_duplicates_replay_once_ignoring_only_scope(tmp_path):
    world = build_case(tmp_path)
    duplicate = {**deepcopy(COMPATIBLE), "scope": ["_order", "get_order"]}
    distinct = deepcopy(COMPATIBLE)
    distinct["assertions"] = [distinct["assertions"][0]]
    install_history(world, [COMPATIBLE, duplicate, distinct])
    result = dry_run(world)
    assert result.outcome == "would_publish", result
    assert result.validation["preservation_replays"] == 2


def test_history_selection_stays_local_but_retained_witness_can_span_bound_members(tmp_path):
    world = build_case(tmp_path)
    add_archive(world)
    cross_member = deepcopy(COMPATIBLE)
    cross_member["initial_state"]["Archive"] = deepcopy(HISTORICAL_WORLD["Orders"])
    cross_member["calls"].append({"tool": "archive_add_note", "arguments": {"order_id": "o-old", "note": "archived"}})
    cross_member["assertions"].append({"target": "state", "path": ["Archive", "orders", 0, "note"], "equals": "archived"})
    # Legacy/manual history can contain a bound multi-member witness; current local_regression
    # publication deliberately filters these out, so this is not a native publication claim.
    install_history(world, [cross_member], location="legacy")
    # Another member's unrelated historical promise is deliberately not valid in Orders' replay.
    poison = {"calls": [{"tool": "archive_missing", "arguments": {}}],
              "assertions": [{"target": "result", "call": 0, "path": "", "equals": "not callable"}]}
    install_history(world, [poison], member="Archive")
    assert baseline_replay(world, [cross_member]) == 1
    protected = protected_files(world)
    result = dry_run(world)
    assert result.outcome == "would_publish", result
    assert result.validation["preservation_replays"] == 1
    assert result.changed_environments == ["Orders"]
    assert_unchanged(protected)


def test_history_change_during_revision_remains_stale_not_a_rewrite_escape(tmp_path):
    world = build_case(tmp_path)
    path = install_history(world, [COMPATIBLE])
    original = json.loads(path.read_text())

    def concurrent_history():
        updated = deepcopy(original)
        updated["revisions"].append({"action": "repair", "reason": "concurrent publication"})
        path.write_text(json.dumps(updated))

    result = dry_run(world, on_revise=concurrent_history)
    assert result.outcome == "rejected" and result.validation["failure_stage"] == "stale", result
    assert "stale" in result.reason.lower()
    assert json.loads(path.read_text())["revisions"][0] == original["revisions"][0]


@pytest.mark.parametrize("name", ["CRITIQUE_PROMPT", "EDIT_REVIEW_PROMPT"])
def test_prompts_preserve_historical_assertions_without_shape_exemption(name):
    from src.gen.env_gen import prompts

    text = " ".join(getattr(prompts, name).lower().split())
    assert "historical published witnesses" in text and "decompose" in text
    assert "delete, rewrite or ignore historical assertions" in text
    assert "read-shape promise" in text

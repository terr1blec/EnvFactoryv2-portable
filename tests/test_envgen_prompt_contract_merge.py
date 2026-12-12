"""V1-G selected prompt/host alignment, using real offline fixtures, not model sampling."""
from dataclasses import asdict, replace
import json

import pytest

from src.gen.env_gen.evolve import DEFECT_ACTIONS, EvolveContext, parse_decision, parse_review
from src.gen.env_gen.prompts import CRITIQUE_PROMPT, EDIT_REVIEW_PROMPT
from src.gen.env_gen.validation import regression_opening, validate_candidate
from src.tools.tool_manager import ToolManager
from src.utils.decorator import ModelOutputValidationError
from tests.test_critique_bindings_merge import _blocks, _critique, _environment
from tests.test_envgen_contract_merge import SOURCE as PAYLOAD_SOURCE, batch, previous
from tests import test_envgen_decompose as orders
from tests.test_envgen_decompose import _build, _validate, GET_ORDER
from tests.test_envgen_evolve import SOURCE, _bare, fixture
from tests.test_envgen_validation import _WITNESS_DOMAIN_HOOK
from tests.test_replay_outcomes_merge import _validator_case


def _compact(text):
    return " ".join(text.split())


@pytest.mark.parametrize("prompt,clauses", [
    pytest.param(EDIT_REVIEW_PROMPT, [
        "reference_replays counts usable saved references matched by the candidate",
        "checks.references says skipped when none matched",
        "baseline_drift counts stale references whose complete candidate and current-baseline replay outcomes agree",
        "not merely the first mismatch", "existing decomposed-result masking",
        "preservation against the baseline, not correctness of its behavior",
    ], id="reference-counts"),
    pytest.param(EDIT_REVIEW_PROMPT, [
        "calls counts target-read probes that succeed before and after on saved opening and final worlds",
        "lost counts probes whose complete old results are reconstructed through at least one resolved record",
        "lost is NOT a count of unrecoverable data", "lost == calls can mean every probed read was successfully decomposed",
    ], id="decomposition-counts"),
    pytest.param(EDIT_REVIEW_PROMPT, ["Always include findings, using [] when there are none"], id="explicit-findings"),
    pytest.param(CRITIQUE_PROMPT, [
        'For no edit, return {"action": "unchanged", "reason": "concrete explanation"}',
        "omit edit-only fields (environment, evidence, required_behavior, preserve, regression, decompose)",
        "When blocks are present, put that minimal decision in decisions and retain the top-level blocks verdicts",
    ], id="minimal-unchanged-envelope"),
    pytest.param(CRITIQUE_PROMPT, [
        "neither owner permits changing the frozen behavioral target",
        "If resolving a blocking finding requires changing required_behavior, preserve or an assertion's target/expected value, return unchanged",
        "A fresh behavioral decision is not part of this correction",
        "an inserted call may shift an assertion's call index", "or an assertion's path, append preserve assertions",
    ], id="frozen-correction"),
    pytest.param(CRITIQUE_PROMPT, [
        "For the same declared rule, add exactly the sibling definitions named by review when needed",
        "An unrelated unchanged gap is a review note, not a reason to expand the target",
    ], id="same-rule-scope-guidance"),
    pytest.param(CRITIQUE_PROMPT, [
        "An explicit member state is not merged with the saved world: omitted fields take schema defaults",
        "Omitted environments still use their frozen default worlds",
        "Both openings still must pass the existing schema and domain rules before the witness runs",
    ], id="explicit-opening"),
    pytest.param(CRITIQUE_PROMPT, [
        'module functions and constants are unqualified (e.g. "validate_authoring", "AIRPORTS")',
        "methods include their actual class name, which may differ from the environment name",
    ], id="actual-bindings"),
    pytest.param(EDIT_REVIEW_PROMPT, [
        "the same declared rule left incomplete in sibling definitions",
        "sharing a tool, field or broad domain does not by itself make another defect the same rule",
        "name the additional definition so correction can widen edit scope without widening behavior",
        "reject with owner=critique and explicitly require withdrawal, not a changed required_behavior or expected value",
    ], id="review-boundary"),
])
def test_selected_prompt_clauses_match_existing_host_contract(prompt, clauses):
    for clause in clauses:
        assert clause in _compact(prompt)


def test_v1b_diagnosis_boundaries_and_allowed_corrections_remain():
    assert 'Mode "defects" (the batch is not fully qualified)' in CRITIQUE_PROMPT
    assert ("Unreadable or omitted evidence is unknown, not a clean run and not proof of an\n"
            "environment defect.") in CRITIQUE_PROMPT
    assert "Omit regression.initial_state to reuse the previous opening" in _compact(CRITIQUE_PROMPT)
    # V1-H binds historical replay; V1-I now selects the governing authority policy.
    assert "Historical published witnesses remain binding for decompose" in CRITIQUE_PROMPT
    assert "Authority: frozen shared business contracts and the sketch/guidelines define intended behavior" in _compact(CRITIQUE_PROMPT)


@pytest.mark.parametrize("explicit_null", [False, True])
def test_minimal_unchanged_parses_without_requiring_null_or_edit_fields(batch, explicit_null):
    raw = {"action": "unchanged", "reason": "Insufficient grounded evidence"}
    if explicit_null:
        raw["environment"] = None  # Omission is guidance, not a new null prohibition.
    decision = parse_decision(raw, batch, {"Counter": PAYLOAD_SOURCE.encode()}, DEFECT_ACTIONS)
    assert decision.action == "unchanged" and decision.environment is None
    assert decision.evidence == decision.required_behavior == decision.preserve == []
    assert decision.regression is decision.decompose is None


@pytest.mark.asyncio
async def test_minimal_unchanged_keeps_real_block_envelope(tmp_path):
    folder = tmp_path / "batch"
    _blocks(folder, "Saved seed evidence is incomplete")
    raw = {"decisions": [{"action": "unchanged", "reason": "Cannot attribute an environment defect"}],
           "blocks": {"B1": "unknown: Saved seed evidence is incomplete"}}
    _, context, decisions = await _critique(folder, {"Counter": _environment(SOURCE)}, output=raw)
    assert context.block_verdicts == raw["blocks"]
    assert [decision.action for decision in decisions] == ["unchanged"]


@pytest.mark.parametrize("raw", [
    {"reason": "No defects found"}, {"reason": "No defects found", "findings": None},
])
def test_review_does_not_infer_missing_findings(raw):
    with pytest.raises(ModelOutputValidationError, match="findings"):
        parse_review(raw)


@pytest.mark.parametrize("blocking", [False, True])
def test_actual_review_findings_decide_verdict(blocking):
    findings = [{"claim": "Declared behavior conflicts with the contract", "cite": "Counter.add rule",
                 "blocking": True}] if blocking else []
    raw = {"findings": findings, "reason": "Review complete", "owner": "critique",
           "verdict": "approve" if blocking else "reject"}
    result = parse_review(json.dumps(raw))
    assert result["verdict"] == ("reject" if blocking else "approve")
    assert result["owner"] == ("critique" if blocking else None)


@pytest.mark.parametrize("changed", ["action", "environment", "required_behavior", "preserve", "decompose",
                                     "assertion-target", "assertion-expected"])
def test_correction_frozen_fields_reject_and_allow_withdrawal(batch, changed):
    prior = previous(batch)
    raw = asdict(prior)
    if changed == "assertion-target":
        raw["regression"]["assertions"][0]["target"] = "state"
    elif changed == "assertion-expected":
        raw["regression"]["assertions"][0]["equals"] = {"weakened": True}
    else:
        raw[changed] = {"action": "extend", "environment": "Other", "required_behavior": ["Different target"],
                        "preserve": ["Different preservation"], "decompose": {"different": True}}[changed]
    with pytest.raises(ModelOutputValidationError, match="validation correction"):
        parse_decision(raw, batch, {"Counter": PAYLOAD_SOURCE.encode()}, DEFECT_ACTIONS,
                       previous=prior, scope_may_grow=True)
    withdrawn = parse_decision({"action": "unchanged", "reason": "Frozen target conflicts; withdraw"},
                              batch, {"Counter"}, DEFECT_ACTIONS, previous=prior)
    assert withdrawn.action == "unchanged"


def test_correction_keeps_path_reindex_prerequisite_and_preserve_flexibility(batch):
    prior = previous(batch)
    raw = asdict(prior)
    regression = raw["regression"]
    regression["calls"].insert(0, {"tool": "counter_get", "arguments": {}})
    regression["assertions"][0].update(call=1, path="/rows/0")
    regression["assertions"].append({"target": "state", "path": ["Counter", "seq"], "equals": 0,
                                     "preserve": True})
    del regression["initial_state"]
    corrected = parse_decision(raw, batch, {"Counter": PAYLOAD_SOURCE.encode()}, DEFECT_ACTIONS, previous=prior)
    assert corrected.regression["initial_state"] == prior.regression["initial_state"]
    assert corrected.regression["assertions"][0]["equals"] == prior.regression["assertions"][0]["equals"]
    raw = asdict(prior)
    raw["regression"]["calls"][0]["arguments"]["payload"] = {"corrected": "parameters"}
    assert parse_decision(raw, batch, {"Counter": PAYLOAD_SOURCE.encode()}, DEFECT_ACTIONS,
                          previous=prior).regression["calls"] == raw["regression"]["calls"]


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["review", "regression"])
@pytest.mark.parametrize("owner", ["critique", "code"])
async def test_scope_growth_uses_actual_review_stage_gate_not_owner(fixture, stage, owner):
    raw = asdict(fixture.decision)
    raw["regression"]["scope"].append("Counter.get")
    context = EvolveContext("correction", previous_decision=fixture.decision,
                            validation_feedback={"validation": {"failure_stage": stage, "owner": owner}})
    gen = _bare(fixture.config)
    environments = {"Counter": {"source": SOURCE, "baseline": SOURCE.encode(), "sketch": fixture.sketch}}
    # The host gate authorizes added scope; SAME declared rule/named siblings is reviewer guidance,
    # not a semantic property that parse_decision can prove from these binding names.
    if stage == "review":
        result = await gen._checked_decision(context, fixture.folder, environments, DEFECT_ACTIONS, raw)
        assert result.regression["scope"] == ["Counter.add", "Counter.get"]
        assert result.required_behavior == fixture.decision.required_behavior
    else:
        with pytest.raises(ModelOutputValidationError, match="expand repair scope"):
            await gen._checked_decision(context, fixture.folder, environments, DEFECT_ACTIONS, raw)


@pytest.mark.asyncio
async def test_saved_opening_is_resolved_by_checked_decision_not_regression_opening(fixture):
    saved = {"Counter": {"value": 5}}
    bindings = json.loads((fixture.folder / "run.json").read_text())["environment_bindings"]
    (fixture.folder / "lifecycle.json").write_text(json.dumps({
        "environment_bindings": bindings, "scenarios": [{"state": saved, "turns": []}]}))
    raw = asdict(fixture.decision)
    raw["regression"]["initial_state"] = "saved"
    for assertion in raw["regression"]["assertions"]:
        assertion["equals"] = 7
    result = await _bare(fixture.config)._checked_decision(
        EvolveContext("saved-opening"), fixture.folder,
        {"Counter": {"source": SOURCE, "baseline": SOURCE.encode(), "sketch": fixture.sketch}}, DEFECT_ACTIONS, raw)
    assert result.regression["initial_state"] == saved


def test_explicit_member_uses_schema_defaults_not_saved_records(batch):
    saved = {"Counter": {"value": {"saved_only": True}, "seq": 19}, "Peer": {"value": {"saved_peer": True}, "seq": 8}}
    (batch / "lifecycle.json").write_text(json.dumps({"scenarios": [{"state": saved, "turns": []}]}))
    manager = ToolManager(builtin_config_path="")
    try:
        assert manager.register_server("Counter", str(batch / "Counter.py"))
        assert manager.register_server("Peer", str(batch / "Counter.py"))
        explicit = regression_opening(manager, {"initial_state": {"Counter": {"seq": 2}}})
        assert explicit == {"Counter": {"value": {}, "seq": 2}, "Peer": {"value": {}, "seq": 0}}
        assert regression_opening(manager, {"initial_state": {}}) == {
            name: manager.default_world(name) for name in ("Counter", "Peer")}
        assert regression_opening(manager, {"initial_state": saved}) == saved
        with pytest.raises(ValueError, match="unknown environments"):
            regression_opening(manager, {"initial_state": "saved"})
    finally:
        manager.shutdown()


@pytest.mark.parametrize("value", ["not an integer", -1])
def test_opening_still_requires_schema_and_domain_validity(fixture, value):
    path = fixture.tmp / "domain-counter.py"
    path.write_text(SOURCE + _WITNESS_DOMAIN_HOOK)
    manager = ToolManager(builtin_config_path="")
    try:
        assert manager.register_server("Counter", str(path))
        with pytest.raises(ValueError):
            regression_opening(manager, {"initial_state": {"Counter": {"value": value}}})
    finally:
        manager.shutdown()


def test_exact_scope_uses_registered_class_and_bare_global_helper(fixture):
    source = SOURCE.replace("class Counter:", "class ActualCounter:").replace("TOOL_CLASS = Counter", "TOOL_CLASS = ActualCounter")
    source += "\ndef _parse_instant(value):\n    return value\n"
    path = fixture.tmp / "alias-counter.py"
    path.write_text(source)
    manager = ToolManager(builtin_config_path="")
    try:
        assert manager.register_server("Counter", str(path))
        assert manager._servers["Counter"]["tool_class"].__name__ == "ActualCounter"
        assert "counter_add" in manager.tools
        raw = asdict(fixture.decision)
        raw["regression"]["scope"] = ["ActualCounter.add", "_parse_instant"]
        result = parse_decision(raw, fixture.folder, {"Counter": source.encode()}, DEFECT_ACTIONS)
        assert result.regression["scope"] == raw["regression"]["scope"]
        for scope in (["Counter.add"], ["ActualCounter.add", "ActualCounter._parse_instant"]):
            raw["regression"]["scope"] = scope
            with pytest.raises(ModelOutputValidationError, match="existing definition|module-level binding"):
                parse_decision(raw, fixture.folder, {"Counter": source.encode()}, DEFECT_ACTIONS)
    finally:
        manager.shutdown()


@pytest.mark.parametrize("kind", ["equal", "later", "final"])
def test_real_reference_counter_schema_requires_complete_baseline_equality(tmp_path, kind):
    folder, baseline, candidate, decision, staging, accepted = _validator_case(tmp_path, kind)
    report = validate_candidate(folder, "Counter", baseline, candidate, decision, staging, accepted)
    assert report["reference_replays"] == 0
    assert report.get("baseline_drift", 0) == int(kind == "equal")
    assert report["passed"] is (kind == "equal"), report
    if kind == "equal":
        assert report["checks"]["references"] == "skipped"
    else:
        assert report["failure_stage"] == "references"
    for key in ("reference_replays", "baseline_drift"):
        if key in report:
            assert type(report[key]) is int


def test_real_decomposition_counts_reconstructed_probes_not_data_loss(tmp_path):
    # Duplicate recorded reads deduplicate as probes, but both opening/final worlds count.
    world = _build(tmp_path, reference=True, calls=[GET_ORDER, GET_ORDER])
    report = _validate(world)
    assert report["passed"], report
    assert report["decomposition"] == {"calls": 2, "lost": 2}
    assert all(type(value) is int for value in report["decomposition"].values())
    assert report["reference_replays"] == 1
    assert report["checks"]["references"] == "passed"
    assert report.get("baseline_drift", 0) == 0


def test_empty_projection_counts_a_probe_but_not_a_recovered_record(tmp_path, monkeypatch):
    before_reads = orders.BEFORE_READS[:orders.BEFORE_READS.index("        shipment =")] + (
        '        return {"id": order.id, "note": order.note,\n'
        '                "shipments": [item.model_dump() for item in self.config.shipments]}\n')
    after_reads = orders.AFTER_READS.replace(
        'return {"id": order.id, "note": order.note, "shipment_id": order.shipment_id}',
        'return {"id": order.id, "note": order.note, "shipment_ids": [item.id for item in self.config.shipments]}')
    # The existing fixture's public writer now materializes its shipment, so the recorded
    # opening is empty and final world is nonempty; no replay/recovery output is mocked.
    header = orders.HEADER.replace('        order.note = %s',
        '        self.config.shipments.append(Shipment(id="s1", status="ready", tracking="TRACK-1"))\n'
        '        order.note = %s')
    before = header % ("", before_reads, "note")
    after = header % ("", after_reads, "note")
    monkeypatch.setattr(orders, "BEFORE", before)
    monkeypatch.setattr(orders, "WORLD", {"Orders": {
        "orders": [{"id": "o1", "shipment_id": "s1"}], "shipments": []}})
    world = _build(tmp_path, reference=True)
    spec = {**orders.SPLIT, "tools": {"orders_get_order": {
        "records": "", "id": "shipment_ids", "fields": {"shipments": ""}}}}
    report = _validate(world, candidate=replace(world.candidate, source=after.encode()),
                       decision=replace(world.decision, decompose=spec))
    assert report["passed"], report
    assert report["decomposition"] == {"calls": 2, "lost": 1}
    assert report["reference_replays"] == 1


def test_zero_reference_counter_reports_skipped_not_coverage(fixture):
    staging = fixture.tmp / "staging"
    staging.mkdir()
    report = validate_candidate(fixture.folder, "Counter", SOURCE.encode(), fixture.candidate,
                                fixture.decision, staging, [])
    assert report["passed"], report
    assert report["reference_replays"] == 0 and report["checks"]["references"] == "skipped"
    assert "baseline_drift" not in report

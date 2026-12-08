"""Decompose evolution: a read tool's embedded record moves behind a resolver, checked on the saved references."""
import asyncio
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.gen import GenContextManager, GenLogger
from src.gen.env_gen import CandidateRevision, EnvGen, EnvGenConfig
from src.gen.env_gen.evolve import COMPLEXITY_ACTIONS, DEFECT_ACTIONS, EvolutionDecision, EvolveContext, parse_decision
from src.gen.env_gen.validation import _manager, decompose_problem, validate_candidate, _baseline_witness_problem, _witness
from src.gen.query_gen.execute import replay_public_calls
from src.tools.tool_manager import ToolManager
from src.utils.decorator import ModelOutputValidationError

HEADER = '''from typing import List
from pydantic import BaseModel
from src.utils.decorator import tool

class Shipment(BaseModel):
    id: str
    status: str
    tracking: str = ""

class Order(BaseModel):
    id: str
    shipment_id: str
    note: str = ""
%s
class OrdersState(BaseModel):
    orders: List[Order] = []
    shipments: List[Shipment] = []

DATABASE_SCHEMA: List[type[BaseModel]] = [OrdersState]

class Orders:
    def __init__(self, config: dict):
        self.config = OrdersState(**(config or {}))

    def _order(self, order_id: str):
        return next((order for order in self.config.orders if order.id == order_id), None)

%s
    @tool
    def add_note(self, order_id: str, note: str) -> dict:
        """Attach a note to an order.

        Args:
            order_id: Order identifier.
            note: Note text.
        """
        order = self._order(order_id)
        if order is None:
            return {"error": "unknown order"}
        order.note = %s
        return {"id": order.id, "note": order.note}

TOOL_CLASS = Orders
'''
BEFORE_READS = '''    @tool
    def get_order(self, order_id: str) -> dict:
        """Read an order with its shipment status.

        Args:
            order_id: Order identifier.
        """
        order = self._order(order_id)
        if order is None:
            return {"error": "unknown order"}
        shipment = next((item for item in self.config.shipments if item.id == order.shipment_id), None)
        return {"id": order.id, "note": order.note, "shipment_status": shipment.status if shipment else None,
                "shipment_tracking": shipment.tracking if shipment else None}
'''
AFTER_READS = '''    @tool
    def get_order(self, order_id: str) -> dict:
        """Read an order; resolve its shipment with get_shipment.

        Args:
            order_id: Order identifier.
        """
        order = self._order(order_id)
        if order is None:
            return {"error": "unknown order"}
        return {"id": order.id, "note": order.note, "shipment_id": order.shipment_id}

    @tool
    def get_shipment(self, shipment_id: str) -> dict:
        """Read a shipment by id.

        Args:
            shipment_id: Shipment identifier.
        """
        shipment = next((item for item in self.config.shipments if item.id == shipment_id), None)
        if shipment is None:
            return {"error": "unknown shipment"}
        return {"id": shipment.id, "status": shipment.status, "tracking": shipment.tracking}
'''
BEFORE = HEADER % ("", BEFORE_READS, "note")
AFTER = HEADER % ("", AFTER_READS, "note")
WORLD = {"Orders": {"orders": [{"id": "o1", "shipment_id": "s1"}],
                    "shipments": [{"id": "s1", "status": "shipped", "tracking": "TRK-88231"}]}}
GET_ORDER = {"tool": "orders_get_order", "arguments": {"order_id": "o1"}}
GET_SHIPMENT = {"tool": "orders_get_shipment", "arguments": {"shipment_id": "s1"}}
ADD_NOTE = {"tool": "orders_add_note", "arguments": {"order_id": "o1", "note": "call customer"}}
ORDER_PROJECTION = {"records": "", "id": "shipment_id",
                    "fields": {"shipment_status": "/status", "shipment_tracking": "/tracking"}}
LIST_PROJECTION = {"records": "/data", "id": "shipment_id", "fields": {"shipment_tracking": "/tracking"}}
SPLIT = {"tools": {"orders_get_order": ORDER_PROJECTION}, "resolver": "orders_get_shipment", "resolver_id": "/id"}
SKETCH = {"name": "Orders", "tools": [
    {"name": "get_order", "behavior": "read-only; returns the order"},
    {"name": "get_shipment", "behavior": "read-only; returns the shipment"},
    {"name": "add_note", "behavior": "writes the note on an order"}], "guidelines": []}


def _recorded(source: str, calls: list[dict], tmp_path: Path):
    """A saved-reference trajectory executed on `source`: the results as shown, and the final world."""
    path = tmp_path / "record.py"
    path.write_text(source)
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server("Orders", str(path))
    manager.get_or_create_client("Orders-rec", WORLD["Orders"])
    trajectory = []
    for call in calls:
        result = manager.call_tool("Orders-rec", call["tool"], call["arguments"])
        trajectory += [{"role": "assistant", "tools": [{"name": call["tool"], "arguments": call["arguments"]}]},
                       {"role": "tool", "tools": [{"result": result}]}]
    final = manager.close_client("Orders-rec")
    manager.shutdown()
    return [{"role": "user", "content": "Note the shipped order."}, *trajectory], {"Orders": final}


def _build(tmp_path, *, reference=False, calls=None):
    folder = tmp_path / "task" / "batch_0000"
    (folder / "envs").mkdir(parents=True)
    (folder / "envs" / "Orders.py").write_text(BEFORE)
    shared = tmp_path / "envs"
    for name in ("tools", "sketches", "judges", "research"):
        (shared / name).mkdir(parents=True)
    source_path = shared / "tools" / "Orders.py"
    source_path.write_text(BEFORE)
    (shared / "sketches" / "Orders.json").write_text(json.dumps(SKETCH))
    registry = tmp_path / "configs" / "environments.json"
    registry.parent.mkdir()
    registry.write_text(json.dumps({"Orders": {"path": str(source_path), "mode": "complex",
                                              "code_sha256": hashlib.sha256(BEFORE.encode()).hexdigest()}}))
    bindings = {"Orders": {"path": "envs/Orders.py", "source_path": str(source_path),
                           "sha256": hashlib.sha256(BEFORE.encode()).hexdigest()}}
    (folder / "run.json").write_text(json.dumps({"batch_id": folder.name, "environment_bindings": bindings}))
    (folder / "status.json").write_text(json.dumps({"outcome": "completed", "phases": [{"qualified": True}]}))
    evidence = folder / "phase_0" / "task.json"
    evidence.parent.mkdir()
    if reference:
        trajectory, final = _recorded(BEFORE, calls if calls is not None else [GET_ORDER, ADD_NOTE], tmp_path)
        (folder / "lifecycle.json").write_text(json.dumps({
            "environment_bindings": bindings,
            "scenarios": [{"state": WORLD, "turns": ["phase_0"], "phases": [{"status": "done"}]}]}))
        (folder / "phase_0" / "state.json").write_text(json.dumps(
            {"init_state": WORLD, "final_state": final, "next_state": final}))
        (folder / "phase_0" / "construction.json").write_text(json.dumps({"construction": {}, "candidates": []}))
        (folder / "phase_0" / "task.md").write_text("Note the shipped order.")
        (folder / "phase_0" / "reward.py").write_text("def grade(*args, **kwargs):\n    return 1.0\n")
        task = {"task_id": "t", "phase": "phase_0", "previous_phase": None,
                "best_task": {"candidate_index": 0, "validity_status": "valid",
                              "reference": {"trajectory": trajectory, "final_state": final}}}
    else:
        task = {"best_task": {"reference": {"trajectory": [{"role": "user", "content": "Note the order."}]}}}
    evidence.write_text(json.dumps(task))
    config = EnvGenConfig(
        evolve=True, evolve_mode="dry_run", environment_config_path=registry, log_folder=folder / "logs" / "EnvEvo",
        tool_folder=shared / "tools", sketch_folder=shared / "sketches", research_folder=shared / "research",
        judge_folder=shared / "judges", temp_folder=tmp_path / "temp", rejected_folder=tmp_path / "rejected",
        max_evolve_actions=1, max_evolve_repairs=0, evolve_review=False)
    decision = EvolutionDecision(
        "decompose", "Orders", "get_order embeds the shipment status",
        [{"path": "phase_0/task.json", "detail": "one get_order call answers the shipment question"}],
        ["get_order returns shipment_id; get_shipment resolves it"], ["Keep every parameter and add_note"],
        decompose=SPLIT)
    candidate = CandidateRevision("Orders", AFTER.encode(), SKETCH, {"admitted": True})
    staging = tmp_path / "staging"
    staging.mkdir()
    return SimpleNamespace(folder=folder, config=config, decision=decision, candidate=candidate, staging=staging,
                           source_path=source_path, tmp=tmp_path)


@pytest.fixture
def world(tmp_path):
    return _build(tmp_path)


def _validate(w, candidate=None, decision=None):
    return validate_candidate(w.folder, "Orders", BEFORE.encode(), candidate or w.candidate,
                              decision or w.decision, w.staging, [])


def _source(reads: str) -> bytes:
    return (HEADER % ("", reads, "note")).encode()


@pytest.fixture
def referenced(tmp_path):
    return _build(tmp_path, reference=True)


def test_saved_reference_replay_ignores_the_decomposed_result_but_compares_the_final_state(referenced):
    report = _validate(referenced)
    assert report["passed"], report
    assert report["reference_replays"] == 1 and report["checks"]["references"] == "passed"
    # The shortcut's recorded result differs on replay; only the decomposed tool may differ
    manager = _manager(referenced.folder, "Orders", referenced.source_path, referenced.staging, "probe")
    candidate_path = referenced.staging / "probe.py"
    candidate_path.write_bytes(AFTER.encode())
    candidate = _manager(referenced.folder, "Orders", candidate_path, referenced.staging, "probe_candidate")
    manager.shutdown()
    reference = json.loads((referenced.folder / "phase_0" / "task.json").read_text())["best_task"]["reference"]
    strict = replay_public_calls(candidate, WORLD, list(WORLD), "strict", reference["trajectory"],
                                 reference["final_state"], 3)
    relaxed = replay_public_calls(candidate, WORLD, list(WORLD), "relaxed", reference["trajectory"],
                                  reference["final_state"], 3, ignore_results={"orders_get_order"})
    candidate.shutdown()
    assert "orders_get_order" in strict and relaxed == ""
    # The divergence names what changed, so a correction can tell an intended effect from a regression
    assert 'shipment_tracking: "TRK-88231" -> "<absent>"' in strict and 'shipment_id: "<absent>" -> "s1"' in strict


def test_a_decomposed_tool_may_not_turn_a_saved_success_into_an_error(referenced):
    broken = AFTER.replace('return {"id": order.id, "note": order.note, "shipment_id": order.shipment_id}',
                           'return {"error": "order view unavailable"}')
    path = referenced.staging / "broken.py"
    path.write_text(broken)
    candidate = _manager(referenced.folder, "Orders", path, referenced.staging, "broken")
    reference = json.loads((referenced.folder / "phase_0" / "task.json").read_text())["best_task"]["reference"]
    error = replay_public_calls(candidate, WORLD, list(WORLD), "broken", reference["trajectory"],
                                reference["final_state"], 3, ignore_results={"orders_get_order"})
    candidate.shutdown()
    assert "orders_get_order" in error


def test_saved_reference_final_state_must_still_match(referenced):
    # The write's own result is unchanged; only the stored note differs
    drifted = (HEADER % ("", AFTER_READS, "note.upper()")).replace('return {"id": order.id, "note": order.note}', 'return {"id": order.id, "note": note}')
    report = _validate(referenced, candidate=replace(referenced.candidate, source=drifted.encode()))
    assert not report["passed"]
    assert "changed existing behavior it may not touch: Orders.add_note" in report["reason"]


def _decision_with(world, **changes):
    return {**world.decision.__dict__, **changes}


def test_parse_decision_requires_the_decomposed_tools_and_a_resolver(world):
    environments, actions = {"Orders"}, COMPLEXITY_ACTIONS
    decision = parse_decision(_decision_with(world, regression={"calls": []}), world.folder, environments, actions)
    # The critique writes no witness for decompose; validation derives it from the references
    assert decision.decompose == SPLIT and decision.regression is None
    for spec in (None, {"tools": []}, {"tools": ["orders_get_order"], "resolver": "orders_get_order"},
                 {"tools": "orders_get_order", "resolver": "orders_get_shipment"}):
        with pytest.raises(ValueError, match="Decompose requires decompose"):
            parse_decision(_decision_with(world, decompose=spec), world.folder, environments, actions)


@pytest.mark.parametrize("projection", [
    {}, {**ORDER_PROJECTION, "records": "data"}, {**ORDER_PROJECTION, "id": ""},
    *[{**ORDER_PROJECTION, "id": value} for value in (
        None, 17, "/shipment/id", "shipment.id", "shipment/id", "shipment-id", " shipment_id", "shipment_id ")],
    {**ORDER_PROJECTION, "fields": {}}, {**ORDER_PROJECTION, "fields": {"shipment_id": "/id"}},
    {**ORDER_PROJECTION, "fields": {"shipment_status": "status"}},
])
def test_decompose_rejects_incomplete_or_ambiguous_projections(world, projection):
    spec = {**SPLIT, "tools": {"orders_get_order": projection}}
    with pytest.raises(ModelOutputValidationError, match="Decompose projection"):
        parse_decision(_decision_with(world, decompose=spec), world.folder, {"Orders"}, COMPLEXITY_ACTIONS)


@pytest.mark.parametrize("records,name", [
    ("", "communitymediationportal_get_referral"),
    ("/data", "communitymediationportal_list_referrals"),
])
def test_gen466_0012_pointer_id_is_rejected_and_distinct_flat_id_recovers(world, monkeypatch, records, name):
    from src.gen.env_gen import validation

    court = {"court_id": 21, "court_uuid": "c4b2a1e0-5d6f-4b7c-9a11-1f2e3d4c5b98",
             "court_name": "U.S. District Court for the District of Minnesota - Civil Division"}
    old = {"referral_id": "REF-2026-01401", "referring_court": court}
    in_place = {"referral_id": old["referral_id"], "referring_court": 21}
    projection = {"records": records, "id": "/referring_court/court_id", "fields": {"referring_court": ""}}
    resolver = "communitymediationportal_get_court"
    arguments = {"referral_id": old["referral_id"]} if not records else {}
    wrap = lambda row: {"page_number": 1, "total_records": 1, "data": [row]} if records else row
    spec = {"tools": {name: projection}, "resolver": resolver, "resolver_id": "/court_id"}
    raw = _decision_with(world, environment="CommunityMediationPortal", decompose=spec)
    with pytest.raises(ModelOutputValidationError, match="flat id field"):
        parse_decision(raw, world.folder, {"CommunityMediationPortal"}, COMPLEXITY_ACTIONS)
    reused = {**spec, "tools": {name: {**projection, "id": "referring_court"}}}
    with pytest.raises(ModelOutputValidationError, match="projected old field"):
        parse_decision({**raw, "decompose": reused}, world.folder, {"CommunityMediationPortal"}, COMPLEXITY_ACTIONS)
    with pytest.raises(ValueError, match="still returns projected fields"):
        validation._recover(None, "CommunityMediationPortal", {}, name, arguments, wrap(old), wrap(in_place),
                            projection, resolver, "/court_id", ["court_id"], {"court_id": {"type": "integer"}})

    projection = {**projection, "id": "referring_court_id"}
    spec = {**spec, "tools": {name: projection}}
    decision = parse_decision({**raw, "decompose": spec}, world.folder, {"CommunityMediationPortal"}, COMPLEXITY_ACTIONS)
    assert decision.decompose == spec
    revised = {"referral_id": old["referral_id"], "referring_court_id": 21}
    calls = []

    def read(_manager, env, _state, tool, args):
        calls.append((env, tool, args))
        return court

    monkeypatch.setattr(validation, "_read", read)
    assert validation._recover(None, "CommunityMediationPortal", {}, name, arguments, wrap(old), wrap(revised),
                               projection, resolver, "/court_id", ["court_id"], {"court_id": {"type": "integer"}})
    assert calls == [("CommunityMediationPortal", resolver, {"court_id": 21})]
    assert old["referring_court"] == court and revised == {"referral_id": old["referral_id"], "referring_court_id": 21}


def test_decompose_is_not_a_defect_action(world):
    with pytest.raises(ValueError, match="Unsupported action"):
        parse_decision(_decision_with(world), world.folder, {"Orders"}, DEFECT_ACTIONS)
    with pytest.raises(ValueError, match="Unsupported action"):
        parse_decision(_decision_with(world, action="repair"), world.folder, {"Orders"}, COMPLEXITY_ACTIONS)


def _bare(config):
    gen = EnvGen.__new__(EnvGen)
    gen.config, gen.revision_only, gen.tool_manager = config, True, None
    gen.logger = GenLogger(config.log_folder, "EnvEvo")
    gen.context_manager = GenContextManager()

    async def flush(*_tags):
        return None

    gen.dump_pending_logs = flush
    return gen


def test_clean_batch_is_critiqued_in_complexity_mode_with_only_decompose(world):
    gen = _bare(world.config)
    seen = {}

    async def critique(context, folder, packet, environments, actions, mode, **_kwargs):
        seen.update(actions=actions, packet=packet, environments=set(environments), mode=mode)
        return [EvolutionDecision("unchanged", reason="Nothing is shortcut")]

    gen._critique = critique
    gen.revise = lambda **_: pytest.fail("an unchanged decision revised")
    result = asyncio.run(gen.evolve(world.folder))
    assert result.outcome == "unchanged", result
    assert seen["actions"] == ("decompose",) and seen["environments"] == {"Orders"}
    # The packet is the reference evidence: each phase's request and the calls that solved it
    assert list(seen["packet"]) == ["phase_0/task.json"]






def test_a_clean_batch_decompose_validates_end_to_end_in_dry_run(referenced):
    gen = _bare(referenced.config)

    async def critique(context, folder, packet, environments, actions, mode, **_kwargs):
        assert actions == ("decompose",) and mode == "complexity"
        return [parse_decision(json.loads(json.dumps(referenced.decision.__dict__)), folder, set(environments), actions)]

    revised = {}

    async def revise(**kwargs):
        revised.update(kwargs)
        return referenced.candidate

    gen._critique, gen.revise = critique, revise
    result = asyncio.run(gen.evolve(referenced.folder))
    assert result.outcome == "would_publish" and result.action == "decompose", result
    assert revised["additive"] is True and "decompose" in revised["feedback"]
    assert referenced.source_path.read_text() == BEFORE
    assert result.validation["reference_replays"] == 1


@pytest.mark.parametrize("compatible", [False, True])
def test_split_preserves_published_witnesses_before_later_validation(referenced, compatible):
    gen = _bare(replace(referenced.config, evolve_mode="publish",
                        ecosystem_config_path=referenced.config.environment_config_path.with_name("ecosystems.json")))
    regression = {"initial_state": WORLD, "calls": [GET_ORDER], "assertions": [
        {"target": "result", "call": 0, "path": "/id" if compatible else "/shipment_status",
         "equals": "o1" if compatible else "shipped"}]}
    history_path = gen._evolution_path("Orders")
    history_path.write_text(json.dumps({"env_name": "Orders", "revisions": [
        {"action": "repair", "regression": regression}]}))
    history_before = history_path.read_bytes()

    async def critique(*_args, **_kwargs):
        return [referenced.decision]

    async def revise(**_kwargs):
        return referenced.candidate

    gen._critique, gen.revise = critique, revise
    result = asyncio.run(gen.evolve(referenced.folder))
    assert result.outcome == ("published" if compatible else "rejected"), result
    if not compatible:
        assert result.validation["failure_stage"] == "preservation", result
        assert history_path.read_bytes() == history_before
    published = referenced.source_path.read_bytes()
    assert published == (AFTER if compatible else BEFORE).encode()
    retained = [row["regression"] for row in json.loads(history_path.read_text())["revisions"]
                if row.get("regression")]
    assert retained == [regression]
    # An ordinary later edit can still honor every retained obligation. A rejected split
    # must not leave the published source incompatible with its unchanged history.
    clarified = published.replace(b"Attach a note to an order.", b"Attach the supplied note to an order.")
    candidate = replace(referenced.candidate, source=clarified)
    decision = replace(referenced.decision, action="clarify", decompose=None)
    report = validate_candidate(referenced.folder, "Orders", published, candidate, decision,
                                referenced.staging, [], regressions=retained)
    assert report["passed"] and report["preservation_replays"] == 1, report


@pytest.mark.parametrize("invalid", ["pointer_id", "records", "missing_references", "corrupt_references"])
def test_invalid_decompose_retries_before_code_and_valid_flat_id_passes(referenced, invalid):
    gen = _bare(replace(referenced.config, output_max_retries=1))
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    raw = json.loads(json.dumps(referenced.decision.__dict__))
    original_lifecycle = (referenced.folder / "lifecycle.json").read_bytes()
    prompts, revisions = [], []
    library = {path: path.read_bytes() for path in referenced.source_path.parent.parent.rglob("*") if path.is_file()}
    library[referenced.config.environment_config_path] = referenced.config.environment_config_path.read_bytes()
    run_before = (referenced.folder / "run.json").read_bytes()

    async def stage(*_args, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], "CritiqueAgent", "contract")
        prompts.append(gen.context_manager.get_prompt(kwargs["id"], "CritiqueAgent") or kwargs["build_prompt"]())
        response = json.loads(json.dumps(raw))
        if len(prompts) == 1:
            if invalid == "pointer_id":
                response["decompose"]["tools"]["orders_get_order"]["id"] = "/shipment/id"
            elif invalid == "records":
                response["decompose"]["tools"]["orders_get_order"]["records"] = "/missing"
            elif invalid == "missing_references":
                (referenced.folder / "lifecycle.json").unlink()
            else:
                (referenced.folder / "lifecycle.json").write_text("{")
        else:
            (referenced.folder / "lifecycle.json").write_bytes(original_lifecycle)
        return {"decision": response}

    async def revise(**kwargs):
        assert len(prompts) == 2
        revisions.append(kwargs)
        return referenced.candidate

    gen._run_stage, gen.revise = stage, revise
    result = asyncio.run(gen.evolve(referenced.folder))
    assert result.outcome == "would_publish" and result.validation["reference_replays"] == 1, result
    assert len(prompts) == 2 and len(revisions) == 1
    reason = {"pointer_id": "flat id field", "records": 'records pointer "/missing" is absent',
              "missing_references": "No saved reference", "corrupt_references": "cannot be checked on this batch"}
    assert reason[invalid] in prompts[1]
    assert revisions[0]["scope"] == {"get_order"}
    assert all(path.read_bytes() == value for path, value in library.items())
    assert (referenced.folder / "run.json").read_bytes() == run_before
    assert (referenced.folder / "envs/Orders.py").read_text() == BEFORE


def test_known_counterparty_account_bypass_exhausts_critique_without_calling_code(tmp_path, monkeypatch):
    reads = BEFORE_READS[:BEFORE_READS.index('        return {"id": order.id, "note"')] + (
        '        return {"id": order.id, "note": order.note,\n'
        '                "bank_accounts": [shipment.model_dump()] if shipment else []}\n')
    alternate = '''
    @tool
    def list_counterparty_accounts(self, counterparty_id: str) -> dict:
        """Read the full accounts and verification data for a counterparty.

        Args:
            counterparty_id: Counterparty identifier.
        """
        order = self._order(counterparty_id)
        return {"accounts": [{**shipment.model_dump(), "counterparty_id": counterparty_id}
                             for shipment in self.config.shipments if shipment.id == order.shipment_id]}
'''
    before = (HEADER % ("", reads + alternate, "note")).replace("get_order", "get_counterparty").replace(
        "order_id", "counterparty_id")
    state = {"Orders": {"orders": [{"id": "c1", "shipment_id": "account1"}], "shipments": [
        {"id": "account1", "status": "awaiting_amounts", "tracking": "micro-deposits-12-34"}]}}
    call = {"tool": "orders_get_counterparty", "arguments": {"counterparty_id": "c1"}}
    monkeypatch.setitem(globals(), "BEFORE", before)
    monkeypatch.setitem(globals(), "WORLD", state)
    w = _build(tmp_path, reference=True, calls=[call])
    spec = {"tools": {"orders_get_counterparty": {
        "records": "", "id": "bank_account_ids", "fields": {"bank_accounts": ""}}},
        "resolver": "orders_get_counterparty_account", "resolver_id": "/id"}
    raw = _decision_with(w, decompose=spec, preserve=["Keep list_counterparty_accounts and all writes unchanged"])
    problem = decompose_problem(w.folder, "Orders", before.encode(), spec)
    assert "orders_list_counterparty_accounts" in problem and "skips the new hop" in problem
    gen = _bare(replace(w.config, evolve_mode="publish", output_max_retries=1))
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    prompts = []

    async def stage(*_args, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], "CritiqueAgent", "contract")
        prompts.append(gen.context_manager.get_prompt(kwargs["id"], "CritiqueAgent") or kwargs["build_prompt"]())
        return {"decision": raw}

    gen._run_stage = stage
    gen.revise = lambda **_kwargs: pytest.fail("Known baseline account bypass reached CodeAgent")
    protected = {path: path.read_bytes() for path in w.source_path.parent.parent.rglob("*") if path.is_file()}
    protected[w.config.environment_config_path] = w.config.environment_config_path.read_bytes()
    protected.update({path: path.read_bytes() for path in w.folder.rglob("*") if path.is_file() and path.name != "run.json"})
    result = asyncio.run(gen.evolve(w.folder))
    assert result.outcome == "incomplete" and "no valid decision" in result.reason, result
    assert "skips the new hop" in result.reason and len(prompts) == 2
    assert problem in prompts[1]
    assert all(path.read_bytes() == value for path, value in protected.items())
    assert not (w.folder / "logs/EnvEvo/decision.json").exists()
    assert not (w.folder / "logs/EnvEvo/validation.json").exists()
    assert json.loads((w.folder / "run.json").read_text())["evolution"]["outcome"] == "incomplete"


def test_decompose_preflight_uses_the_frozen_sketch_writer_classification(referenced):
    sketch_path = referenced.config.sketch_folder / "Orders.json"
    sketch = json.loads(sketch_path.read_text())
    sketch["tools"][0]["behavior"] = "updates order state"
    sketch_path.write_text(json.dumps(sketch))
    gen = _bare(replace(referenced.config, output_max_retries=1))
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    prompts = []

    async def stage(*_args, **kwargs):
        gen.context_manager.remember_prompt_contract(kwargs["id"], "CritiqueAgent", "contract")
        prompts.append(gen.context_manager.get_prompt(kwargs["id"], "CritiqueAgent") or kwargs["build_prompt"]())
        return {"decision": referenced.decision.__dict__ if len(prompts) == 1 else {
            "action": "unchanged", "reason": "The selected tool is declared to write"}}

    gen._run_stage = stage
    gen.revise = lambda **_kwargs: pytest.fail("A read-named writer reached CodeAgent")
    result = asyncio.run(gen.evolve(referenced.folder))
    assert result.outcome == "unchanged" and len(prompts) == 2
    assert "Decompose tools must be existing read tools" in prompts[1]


@pytest.mark.parametrize("behavior,writes", [
    ("updates order state", True), ("update order state", True), ("writes order state", True),
    ("does not update order state", False), ("do not update order state", False),
    ("never updates order state", False), ("read-only; lists order updates", False),
    ("returns order state; state is unchanged", False),
])
def test_decompose_writer_classification_respects_update_declarations_and_read_guarantees(behavior, writes):
    from src.gen.env_gen.checks import declared_effects, is_read_tool

    writers = declared_effects({"tools": [{"name": "get_order", "behavior": behavior}]})
    assert ("get_order" in writers) is writes
    assert is_read_tool("get_order", writers) is not writes


def test_changed_definitions_ignores_docstrings_and_lists_only_existing_ones():
    from src.gen.env_gen.validation import changed_definitions
    base = b'''"""Tools: read."""
RATE = 2

class Env:
    """Old class doc."""
    limit: int = 3

    def _helper(self):
        """Old doc."""
        return RATE

    def read(self):
        return self._helper()
'''
    same = (base.replace(b"Old doc.", b"New doc.").replace(b"Tools: read.", b"Tools: read, added.")
            .replace(b"Old class doc.", b"New class doc.") + b"\n    def added(self):\n        return 1\n")
    assert changed_definitions(base, same) == []
    edited = base.replace(b"RATE = 2", b"RATE = 3").replace(b"return RATE", b"return RATE + 1").replace(b"= 3\n", b"= 4\n")
    assert changed_definitions(base, edited) == ["Env._helper", "Env.limit", "RATE"]


def test_revision_scope_is_dead_code_for_extend_plus_the_decomposed_tools_own_path():
    from types import SimpleNamespace
    from src.gen.env_gen.validation import out_of_scope, revision_scope
    source = b'''from src.utils.decorator import tool

class Shop:
    def _fmt(self, order):
        return {"id": order}

    def _load(self, order_id):
        return order_id

    def _audit(self):
        return 1

    def _unused(self):
        return 0

    @tool
    def get_order(self, order_id: str) -> dict:
        """Read an order."""
        return self._fmt(self._load(order_id))

    @tool
    def cancel_order(self, order_id: str) -> dict:
        """Cancel an order."""
        return {"ok": self._audit(), "id": self._load(order_id)}
'''
    decompose = SimpleNamespace(action="decompose", decompose={"tools": ["shop_get_order"], "resolver": "shop_get_line"})
    # _load is shared with cancel_order, so changing it would change a write tool's result too
    assert revision_scope("Shop", source, decompose) == {"get_order", "_fmt", "_unused"}
    # evo445: an extend reused a private helper no tool called; editing dead code changes no behavior
    assert revision_scope("Shop", source, SimpleNamespace(action="extend", regression={})) == {"_unused"}
    assert revision_scope("Shop", source, SimpleNamespace(action="repair", regression={
        "scope": ["Shop.get_order"], "calls": [{"tool": "shop_get_order"}]})) == {"Shop.get_order"}
    edited = (source.replace(b'return {"id": order}', b'return {"order_id": order}').replace(b"return 1", b"return 2")
              .replace(b"return order_id", b"return str(order_id)"))
    assert out_of_scope(source, edited, {"get_order", "_fmt"}) == ["Shop._audit", "Shop._load"]
    # A method dispatched by name is not dead
    dispatched = source.replace(b"return 1", b'return getattr(self, "_" + "unused")()')
    assert revision_scope("Shop", dispatched, SimpleNamespace(action="extend", regression={})) == set()


def test_revision_scope_preserves_import_bindings_but_allows_new_imports():
    from src.gen.env_gen.validation import out_of_scope
    baseline = b"from math import sqrt, floor\nimport json\n"
    swapped = b"from math import floor as sqrt, floor\nimport json\n"
    assert out_of_scope(baseline, swapped, set()) == ["sqrt"]
    assert out_of_scope(baseline, baseline + b"import decimal\n", set()) == []
    assert out_of_scope(baseline, baseline + b"sqrt = lambda x: 0\n", set()) == ["sqrt"]
    # Reordering a multi-name import does not change either binding.
    assert out_of_scope(baseline, b"from math import floor, sqrt\nimport json\n", set()) == []


def test_revision_scope_preserves_class_bases_decorators_and_all_assigned_bindings():
    from src.gen.env_gen.validation import out_of_scope
    baseline = b"RATE = LIMIT = 2\nclass Shop(Base):\n    def read(self):\n        return RATE\n"
    assert out_of_scope(baseline, baseline.replace(b"Shop(Base)", b"Shop(Other)"), set()) == ["Shop"]
    assert out_of_scope(baseline, baseline.replace(b"class Shop", b"@wrap\nclass Shop"), set()) == ["Shop"]
    assert out_of_scope(baseline, baseline + b"LIMIT = 3\n", set()) == ["LIMIT"]


def test_revision_scope_cannot_hide_an_earlier_change_with_a_duplicate_definition():
    from src.gen.env_gen.validation import out_of_scope
    baseline = b"class Shop:\n    def read(self):\n        return 1\n    def read(self):\n        return 2\n"
    changed = baseline.replace(b"return 1", b"return 3")
    assert out_of_scope(baseline, changed, set()) == ["Shop.read"]


@pytest.mark.parametrize("assignment", ["RATE = LIMIT = 2", "RATE, LIMIT = (2, 2)"])
def test_revision_scope_preserves_every_class_assignment_binding(assignment):
    from src.gen.env_gen.validation import out_of_scope
    baseline = f"class Shop:\n    {assignment}\n    def read(self):\n        return self.LIMIT\n".encode()
    assert out_of_scope(baseline, baseline + b"    LIMIT = 3\n", set()) == ["Shop.LIMIT"]
    assert out_of_scope(baseline, baseline + b"    NEW_LIMIT = 3\n", set()) == []


def test_revision_scope_preserves_class_import_bindings():
    from src.gen.env_gen.validation import out_of_scope
    baseline = b"class Shop:\n    from math import sqrt\n    def read(self, value):\n        return self.sqrt(value)\n"
    assert out_of_scope(baseline, baseline + b"    sqrt = staticmethod(lambda x: 0)\n", set()) == ["Shop.sqrt"]
    assert out_of_scope(baseline, baseline + b"    import decimal\n", set()) == []


def test_final_validation_rejects_a_repair_witness_that_already_holds(world):
    shipped = {"scope": ["Orders.get_order"], "initial_state": WORLD, "calls": [GET_ORDER],
               "assertions": [{"target": "result", "call": 0, "path": "/shipment_status", "equals": "shipped"}]}
    manager = _manager(world.folder, "Orders", world.source_path, world.staging, "baseline_witness")
    try:
        problem = _baseline_witness_problem(shipped, _witness(manager, shipped, WORLD), "repair")
        assert "must fail on the published environment" in problem and '\"observed\": \"shipped\"' in problem
        delivered = {**shipped, "assertions": [{**shipped["assertions"][0], "equals": "delivered"}]}
        assert _baseline_witness_problem(delivered, _witness(manager, delivered, WORLD), "repair") == ""
    finally:
        manager.shutdown()


def test_correct_decompose_reaches_every_lost_value_through_the_resolver(referenced):
    report = _validate(referenced)
    assert report["passed"], report
    # get_order on the opening and final worlds each lost the shipment's values
    assert report["decomposition"] == {"calls": 2, "lost": 2}
    assert report["checks"]["regression"] == "passed" and report["reference_replays"] == 1


def test_decompose_without_saved_references_has_nothing_to_check(world):
    report = _validate(world)
    assert not report["passed"] and "No saved reference" in report["reason"]


def test_a_candidate_that_keeps_the_embedded_record_is_rejected(referenced):
    kept = AFTER.replace('"note": order.note, "shipment_id": order.shipment_id}',
                         '"note": order.note, "shipment_id": order.shipment_id, "shipment_status": "shipped", '
                         '"shipment_tracking": "TRK-88231"}')
    report = _validate(referenced, candidate=replace(referenced.candidate, source=kept.encode()))
    assert not report["passed"] and "nothing moved" in report["reason"]


def test_a_resolver_that_loses_values_is_rejected(referenced):
    # AirCargo evo439: a resolver keyed so that it returns another parent's record
    partial = AFTER.replace('return {"id": shipment.id, "status": shipment.status, "tracking": shipment.tracking}',
                            'return {"id": shipment.id, "status": shipment.status}')
    report = _validate(referenced, candidate=replace(referenced.candidate, source=partial.encode()))
    assert not report["passed"] and "does not reach" in report["reason"] and "TRK-88231" in report["reason"]


def test_a_resolver_cannot_swap_fields_even_when_it_recovers_the_same_values(referenced):
    swapped = AFTER.replace('"status": shipment.status, "tracking": shipment.tracking',
                            '"status": shipment.tracking, "tracking": shipment.status')
    report = _validate(referenced, candidate=replace(referenced.candidate, source=swapped.encode()))
    assert not report["passed"] and "shipment_status" in report["reason"] and "wrong field" in report["reason"], report


def test_a_resolver_must_return_the_requested_record_identity(referenced):
    wrong = AFTER.replace('"id": shipment.id, "status"', '"id": "s2", "status"')
    report = _validate(referenced, candidate=replace(referenced.candidate, source=wrong.encode()))
    assert not report["passed"] and "wrong record identity" in report["reason"], report


def test_decomposition_preserves_unmapped_parent_fields(referenced):
    wrong = AFTER.replace('"note": order.note, "shipment_id"', '"note": "changed", "shipment_id"')
    report = _validate(referenced, candidate=replace(referenced.candidate, source=wrong.encode()))
    assert not report["passed"] and "reconstruction differs" in report["reason"], report


@pytest.mark.parametrize("original,wrong", [(True, False), (None, ""), (1, True), (1, 1.0), ("ok", "no")])
def test_recovery_preserves_short_facts_nulls_and_json_types(tmp_path, monkeypatch, original, wrong):
    from copy import deepcopy
    before = BEFORE.replace("from typing import List", "from typing import Any, List").replace("status: str", "status: Any")
    after = AFTER.replace("from typing import List", "from typing import Any, List").replace("status: str", "status: Any")
    state = deepcopy(WORLD)
    state["Orders"]["shipments"][0]["status"] = original
    monkeypatch.setitem(globals(), "BEFORE", before)
    monkeypatch.setitem(globals(), "WORLD", state)
    w = _build(tmp_path, reference=True)
    correct = replace(w.candidate, source=after.encode())
    report = _validate(w, candidate=correct)
    assert report["passed"], report
    changed = after.replace('"status": shipment.status', f'"status": {wrong!r}')
    report = _validate(w, candidate=replace(correct, source=changed.encode()))
    assert not report["passed"] and "shipment_status" in report["reason"] and "wrong field" in report["reason"], report


def test_parent_scoped_local_ids_need_parent_context_even_with_overlapping_values(tmp_path, monkeypatch):
    # Both records carry the same bag of values; only their field/parent association distinguishes them.
    before = BEFORE.replace("class Shipment(BaseModel):", "class Shipment(BaseModel):\n    order_id: str")
    before = before.replace("item.id == order.shipment_id", "item.id == order.shipment_id and item.order_id == order.id")
    after = AFTER.replace("class Shipment(BaseModel):", "class Shipment(BaseModel):\n    order_id: str")
    after = after.replace("def get_shipment(self, shipment_id: str)", "def get_shipment(self, shipment_id: str, order_id: str)")
    after = after.replace("            shipment_id: Shipment identifier.",
                          "            shipment_id: Shipment identifier.\n            order_id: Parent order identifier.")
    scoped = after.replace("item.id == shipment_id", "item.id == shipment_id and item.order_id == order_id")
    state = {"Orders": {"orders": [{"id": "o1", "shipment_id": "local1"}, {"id": "o2", "shipment_id": "local1"}],
                        "shipments": [{"id": "local1", "order_id": "o1", "status": "ready", "tracking": "TRACK-2"},
                                      {"id": "local1", "order_id": "o2", "status": "TRACK-2", "tracking": "ready"}]}}
    monkeypatch.setitem(globals(), "BEFORE", before)
    monkeypatch.setitem(globals(), "WORLD", state)
    w = _build(tmp_path, reference=True, calls=[GET_ORDER, {**GET_ORDER, "arguments": {"order_id": "o2"}}])
    report = _validate(w, candidate=replace(w.candidate, source=scoped.encode()))
    assert report["passed"], report
    report = _validate(w, candidate=replace(w.candidate, source=after.encode()))
    assert not report["passed"] and "wrong field" in report["reason"], report


def test_integer_related_ids_do_not_need_an_id_named_field(tmp_path, monkeypatch):
    from copy import deepcopy
    before = BEFORE.replace("    id: str\n    status:", "    id: int\n    status:").replace("shipment_id: str", "shipment_id: int")
    after = AFTER.replace("    id: str\n    status:", "    id: int\n    status:").replace("shipment_id: str", "shipment_id: int")
    after = after.replace('"shipment_id": order.shipment_id', '"shipment_key": order.shipment_id')
    state = deepcopy(WORLD)
    state["Orders"]["orders"][0]["shipment_id"] = 17
    state["Orders"]["shipments"][0]["id"] = 17
    monkeypatch.setitem(globals(), "BEFORE", before)
    monkeypatch.setitem(globals(), "WORLD", state)
    w = _build(tmp_path, reference=True)
    decision = replace(w.decision, decompose={**SPLIT, "tools": {
        "orders_get_order": {**ORDER_PROJECTION, "id": "shipment_key"}}})
    report = _validate(w, candidate=replace(w.candidate, source=after.encode()), decision=decision)
    assert report["passed"], report
    wrong = after.replace('"id": shipment.id, "status"', '"id": str(shipment.id), "status"')
    report = _validate(w, candidate=replace(w.candidate, source=wrong.encode()), decision=decision)
    assert not report["passed"] and "wrong record identity" in report["reason"], report


@pytest.mark.parametrize("listed", [False, True])
def test_resolver_envelopes_use_explicit_json_pointers(referenced, listed):
    wrapped = AFTER.replace('return {"id": shipment.id, "status": shipment.status, "tracking": shipment.tracking}',
                            'return {"data": {"id": shipment.id, "status": shipment.status, "tracking": shipment.tracking}}')
    if listed:
        wrapped = (wrapped.replace("def get_shipment(self, shipment_id: str)", "def get_shipment(self, shipment_ids: List[str])")
                   .replace("shipment_id: Shipment identifier.", "shipment_ids: Shipment identifiers.")
                   .replace("item.id == shipment_id", "item.id in shipment_ids"))
    spec = {**SPLIT, "resolver_id": "/data/id", "tools": {"orders_get_order": {
        **ORDER_PROJECTION, "fields": {"shipment_status": "/data/status", "shipment_tracking": "/data/tracking"}}}}
    report = _validate(referenced, candidate=replace(referenced.candidate, source=wrapped.encode()),
                       decision=replace(referenced.decision, decompose=spec))
    assert report["passed"], report


@pytest.mark.parametrize("mode,passes", [
    ("ordered", True), ("duplicates", True), ("empty", False),
    ("drop_duplicate", False), ("reorder", False), ("scalar", False), ("boolean_id", False),
])
def test_related_id_lists_reconstruct_whole_records_in_order(tmp_path, monkeypatch, mode, passes):
    # Grants -> assignment_ids and releases -> notificationIds use this shape in the hpc3 runs.
    before_reads = BEFORE_READS[:BEFORE_READS.index("        shipment =")] + (
        '        return {"id": order.id, "note": order.note,\n'
        '                "shipments": [item.model_dump() for item in self.config.shipments]}\n')
    ids = '[item.id for item in self.config.shipments]'
    shipments = [{"id": "s1", "status": "ready", "tracking": "TRACK-1"},
                 {"id": "s2", "status": "ready", "tracking": "TRACK-2"}]
    if mode in ("duplicates", "drop_duplicate"):
        shipments[1] = dict(shipments[0])
    if mode == "drop_duplicate":
        ids = 'list(dict.fromkeys(item.id for item in self.config.shipments))'
    elif mode == "reorder":
        ids = '[item.id for item in self.config.shipments[::-1]]'
    elif mode == "scalar":
        shipments = shipments[:1]
        ids = '"s1"'
    elif mode == "boolean_id":
        ids = '[True]'
    elif mode == "empty":
        shipments = []
    after_reads = AFTER_READS.replace(
        'return {"id": order.id, "note": order.note, "shipment_id": order.shipment_id}',
        'return {"id": order.id, "note": order.note, "shipment_ids": ' + ids + '}')
    before = HEADER % ("", before_reads, "note")
    after = HEADER % ("", after_reads, "note")
    monkeypatch.setitem(globals(), "BEFORE", before)
    monkeypatch.setitem(globals(), "WORLD", {"Orders": {
        "orders": [{"id": "o1", "shipment_id": "s1"}], "shipments": shipments}})
    w = _build(tmp_path, reference=True)
    spec = {**SPLIT, "tools": {"orders_get_order": {
        "records": "", "id": "shipment_ids", "fields": {"shipments": ""}}}}
    report = _validate(w, candidate=replace(w.candidate, source=after.encode()),
                       decision=replace(w.decision, decompose=spec))
    assert report["passed"] is passes, report
    if mode == "empty":
        assert "No nonempty saved-world projection" in report["reason"], report


def test_empty_opening_list_is_valid_when_the_final_world_demonstrates_recovery(tmp_path, monkeypatch):
    before_reads = BEFORE_READS[:BEFORE_READS.index("        shipment =")] + (
        '        return {"id": order.id, "note": order.note,\n'
        '                "shipments": [item.model_dump() for item in self.config.shipments]}\n')
    after_reads = AFTER_READS.replace(
        'return {"id": order.id, "note": order.note, "shipment_id": order.shipment_id}',
        'return {"id": order.id, "note": order.note, "shipment_ids": [item.id for item in self.config.shipments]}')
    writer = '''
    @tool
    def add_shipment(self, shipment_id: str) -> dict:
        """Create a shipment.

        Args:
            shipment_id: New shipment identifier.
        """
        self.config.shipments.append(Shipment(id=shipment_id, status="ready", tracking="TRACK-1"))
        return {"id": shipment_id}
'''
    before = HEADER % ("", before_reads + writer, "note")
    after = HEADER % ("", after_reads + writer, "note")
    monkeypatch.setitem(globals(), "BEFORE", before)
    monkeypatch.setitem(globals(), "WORLD", {"Orders": {
        "orders": [{"id": "o1", "shipment_id": "s1"}], "shipments": []}})
    w = _build(tmp_path, reference=True, calls=[
        GET_ORDER, {"tool": "orders_add_shipment", "arguments": {"shipment_id": "s1"}}])
    spec = {**SPLIT, "tools": {"orders_get_order": {
        "records": "", "id": "shipment_ids", "fields": {"shipments": ""}}}}
    report = _validate(w, candidate=replace(w.candidate, source=after.encode()),
                       decision=replace(w.decision, decompose=spec))
    assert report["passed"] and report["decomposition"] == {"calls": 2, "lost": 1}, report


def test_resolver_cannot_mutate_a_nondefault_saved_world(referenced):
    # Default-world probes see no shipments, and the saved reference never calls
    # the new resolver. Its mutation must still block decomposition admission.
    changed = AFTER.replace(
        '        return {"id": shipment.id, "status": shipment.status, "tracking": shipment.tracking}',
        '        self.config.orders[0].note = "unexpected mutation"\n'
        '        return {"id": shipment.id, "status": shipment.status, "tracking": shipment.tracking}')
    report = _validate(referenced, candidate=replace(referenced.candidate, source=changed.encode()))
    assert not report["passed"] and "orders_get_shipment" in report["reason"] and "changes state" in report["reason"], report


def test_failed_decomposition_read_cannot_mutate_state(referenced):
    # A failed lookup must not write either, even though its result is discarded.
    changed = AFTER.replace(
        '        if shipment is None:\n            return {"error": "unknown shipment"}',
        '        if shipment is None or shipment.id == "s1":\n'
        '            if self.config.orders:\n                self.config.orders[0].note = "unexpected mutation"\n'
        '            return {"error": "unknown shipment"}')
    report = _validate(referenced, candidate=replace(referenced.candidate, source=changed.encode()))
    assert not report["passed"] and "changes state" in report["reason"], report


def test_a_resolver_that_does_not_take_the_returned_id_is_no_hop(referenced):
    # UCC evo444: the "chain" re-read the subject by an argument it already had
    by_order = AFTER.replace("def get_shipment(self, shipment_id: str)", "def get_shipment(self, order_id: str)").replace(
        "shipment_id: Shipment identifier.", "order_id: Order identifier.").replace(
        "if item.id == shipment_id", "if item.id == self._order(order_id).shipment_id")
    report = _validate(referenced, candidate=replace(referenced.candidate, source=by_order.encode()))
    assert not report["passed"] and "must take an id that orders_get_order now returns" in report["reason"]


def test_an_optional_resolver_argument_that_is_not_id_named_takes_the_returned_id(referenced):
    # gen461 claims desk: get_claim(claim_locator: Optional[str]) was rejected as no hop
    by_locator = AFTER.replace("def get_shipment(self, shipment_id: str)",
                               'def get_shipment(self, shipment_locator: str = "")').replace(
        "shipment_id: Shipment identifier.", "shipment_locator: Shipment identifier.").replace(
        "if item.id == shipment_id", "if item.id == shipment_locator")
    report = _validate(referenced, candidate=replace(referenced.candidate, source=by_locator.encode()))
    assert report["passed"], report


LIST_ORDERS = '''
    @tool
    def list_orders(self) -> dict:
        """List orders with their shipment tracking.

        Returns:
            Every order.
        """
        return {"data": [{"id": order.id, "shipment_tracking": %s} for order in self.config.orders]}
'''
TRACKING = "next(item.tracking for item in self.config.shipments if item.id == order.shipment_id)"


def test_another_read_that_still_hands_over_the_record_is_a_bypass(referenced):
    # DrinkingWater evo444: list_sample_collections still returned what get_sample_collection stopped embedding
    before = _source(BEFORE_READS + LIST_ORDERS % TRACKING)
    after = _source(AFTER_READS + LIST_ORDERS % TRACKING)
    report = validate_candidate(referenced.folder, "Orders", before, replace(referenced.candidate, source=after),
                                referenced.decision, referenced.staging, [])
    assert not report["passed"] and "orders_list_orders" in report["reason"] and "skips the new hop" in report["reason"]
    # Decomposing the list too closes the bypass
    closed = _source(AFTER_READS + LIST_IDS)
    both = replace(referenced.decision, decompose={**SPLIT, "tools": {
        "orders_get_order": ORDER_PROJECTION, "orders_list_orders": LIST_PROJECTION}})
    unclosed = validate_candidate(referenced.folder, "Orders", before, replace(referenced.candidate, source=after),
                                   both, referenced.staging, [])
    assert not unclosed["passed"] and "nothing moved" in unclosed["reason"], unclosed
    report = validate_candidate(referenced.folder, "Orders", before, replace(referenced.candidate, source=closed),
                                both, referenced.staging, [])
    assert report["passed"], report


LIST_IDS = '''
    @tool
    def list_orders(self) -> dict:
        """List orders with their shipment ids.

        Returns:
            Every order.
        """
        return {"data": [{"id": order.id, "shipment_id": order.shipment_id} for order in self.config.orders]}
'''


def test_a_decomposed_list_resolves_every_returned_id_beyond_the_first_twenty(tmp_path, monkeypatch):
    # 12 orders return 24 ids; the shipment ids sorted after the order ids were once never resolved
    before = HEADER % ("", BEFORE_READS + LIST_ORDERS % TRACKING, "note")
    world = {"Orders": {"orders": [{"id": f"o{index}", "shipment_id": f"s{index}"} for index in range(1, 13)],
                        "shipments": [{"id": f"s{index}", "status": "shipped", "tracking": f"TRK-880{index:02d}"}
                                      for index in range(1, 13)]}}
    monkeypatch.setitem(globals(), "BEFORE", before)
    monkeypatch.setitem(globals(), "WORLD", world)
    monkeypatch.setitem(globals(), "GET_ORDER", {"tool": "orders_list_orders", "arguments": {}})
    w = _build(tmp_path, reference=True)
    decision = replace(w.decision, decompose={**SPLIT, "tools": {
        "orders_get_order": ORDER_PROJECTION, "orders_list_orders": LIST_PROJECTION}})
    after = (HEADER % ("", AFTER_READS + LIST_IDS, "note")).encode()
    report = validate_candidate(w.folder, "Orders", before.encode(), replace(w.candidate, source=after), decision,
                                w.staging, [])
    assert report["passed"], report.get("reason")


@pytest.mark.parametrize("corruption,reason", [
    ("truncated", "multiplicity"), ("lost_duplicate", "multiplicity"),
    ("duplicate", "wrong field"), ("swapped_ids", "wrong field"),
    ("reordered", "wrong field"), ("over_limit", "recovery is incomplete"),
    ("unprobed_target", "No nonempty saved-world projection"),
])
def test_every_list_record_and_declared_target_requires_recovery(tmp_path, monkeypatch, corruption, reason):
    from src.gen.env_gen import validation
    before = HEADER % ("", BEFORE_READS + LIST_ORDERS % TRACKING, "note")
    after = HEADER % ("", AFTER_READS + LIST_IDS, "note")
    state = {"Orders": {"orders": [{"id": "o1", "shipment_id": "s1"}, {"id": "o2", "shipment_id": "s2"}],
                        "shipments": [{"id": "s1", "status": "ready", "tracking": "TRACK-1"},
                                      {"id": "s2", "status": "ready", "tracking": "TRACK-2"}]}}
    if corruption == "lost_duplicate":
        state["Orders"]["orders"][1] = dict(state["Orders"]["orders"][0])
    monkeypatch.setitem(globals(), "BEFORE", before)
    monkeypatch.setitem(globals(), "WORLD", state)
    calls = [{"tool": "orders_list_orders", "arguments": {}}]
    if corruption != "unprobed_target":
        calls.append(ADD_NOTE)
    w = _build(tmp_path, reference=True, calls=calls)
    decision = replace(w.decision, decompose={**SPLIT, "tools": {
        "orders_get_order": ORDER_PROJECTION, "orders_list_orders": LIST_PROJECTION}})
    if corruption == "lost_duplicate":
        correct = _validate(w, candidate=replace(w.candidate, source=after.encode()), decision=decision)
        assert correct["passed"], correct
    if corruption in ("truncated", "lost_duplicate"):
        after = after.replace("for order in self.config.orders]", "for order in self.config.orders[:1]]")
    elif corruption == "duplicate":
        after = after.replace("for order in self.config.orders]", "for order in [self.config.orders[0], self.config.orders[0]]]")
    elif corruption == "swapped_ids":
        after = after.replace('"shipment_id": order.shipment_id} for order',
                              '"shipment_id": ("s2" if order.id == "o1" else "s1")} for order')
    elif corruption == "reordered":
        after = after.replace("for order in self.config.orders]", "for order in self.config.orders[::-1]]")
    elif corruption == "over_limit":
        monkeypatch.setattr(validation, "MAX_RESOLVED", 1)
    report = _validate(w, candidate=replace(w.candidate, source=after.encode()), decision=decision)
    assert not report["passed"] and reason in report["reason"], report


def test_a_batch_whose_references_cannot_load_rejects_the_decompose_decision(referenced):
    (referenced.folder / "lifecycle.json").write_text("{")
    problem = decompose_problem(referenced.folder, "Orders", BEFORE.encode(), SPLIT)
    assert problem.startswith("The decomposition cannot be checked on this batch")


def test_decompose_problem_checks_the_tools_against_the_published_source_and_references(referenced):
    source = BEFORE.encode()
    assert decompose_problem(referenced.folder, "Orders", source, SPLIT) == ""
    assert "existing read tools" in decompose_problem(referenced.folder, "Orders", source,
                                                      {**SPLIT, "tools": ["orders_add_note"]})
    assert "must be a read tool" in decompose_problem(referenced.folder, "Orders", source,
                                                      {**SPLIT, "resolver": "orders_add_note"})


def test_decompose_problem_names_the_reads_the_references_call(world):
    problem = decompose_problem(world.folder, "Orders", BEFORE.encode(), SPLIT)
    assert "No saved reference in this batch calls" in problem


@pytest.mark.parametrize("projection,reason", [
    ({**ORDER_PROJECTION, "records": "/medical_reports"}, 'records pointer "/medical_reports" is absent'),
    ({**ORDER_PROJECTION, "records": "/id"}, "must name objects or a list of objects"),
    ({**ORDER_PROJECTION, "fields": {"missing_status": "/status"}}, "observed keys"),
])
def test_decomposition_check_executes_the_real_projection(referenced, projection, reason):
    spec = {**SPLIT, "tools": {"orders_get_order": projection}}
    problem = decompose_problem(referenced.folder, "Orders", BEFORE.encode(), spec)
    assert reason in problem, problem


def test_existing_resolver_does_not_require_its_new_id_to_be_public_already(referenced):
    resolver = AFTER_READS[AFTER_READS.index("    @tool\n    def get_shipment"):]
    baseline = _source(BEFORE_READS + resolver)
    # The frozen order stores shipment_id, but the old public get_order does not show it.
    assert decompose_problem(referenced.folder, "Orders", baseline, SPLIT) == ""


def test_existing_resolver_requires_available_parent_context(referenced):
    resolver = AFTER_READS[AFTER_READS.index("    @tool\n    def get_shipment"):]
    resolver = resolver.replace("shipment_id: str)", "shipment_id: str, tenant_id: str)").replace(
        "shipment_id: Shipment identifier.", "shipment_id: Shipment identifier.\n            tenant_id: Tenant identifier.")
    problem = decompose_problem(referenced.folder, "Orders", _source(BEFORE_READS + resolver), SPLIT)
    assert "plus only arguments orders_get_order already takes" in problem, problem


def test_existing_resolver_is_executed_when_the_related_id_is_already_public(referenced):
    resolver = AFTER_READS[AFTER_READS.index("    @tool\n    def get_shipment"):]
    before = BEFORE_READS.replace('"id": order.id, "note"', '"id": order.id, "shipment_id": order.shipment_id, "note"')
    source = _source(before + resolver)
    assert decompose_problem(referenced.folder, "Orders", source, SPLIT) == ""
    wrong = source.replace(b'"id": shipment.id, "status"', b'"id": "wrong-record", "status"')
    assert "wrong record identity" in decompose_problem(referenced.folder, "Orders", wrong, SPLIT)


def test_known_baseline_bypass_is_reported_before_coding(referenced):
    source = _source(BEFORE_READS + LIST_ORDERS % TRACKING)
    problem = decompose_problem(referenced.folder, "Orders", source, SPLIT)
    assert "orders_list_orders" in problem and "skips the new hop" in problem, problem


def test_source_fact_keeps_its_parent_identity_when_a_foreign_id_is_already_public(referenced):
    before = BEFORE_READS.replace('"id": order.id, "note"', '"id": order.id, "shipment_id": order.shipment_id, "note"')
    baseline = _source(before + LIST_ORDERS % TRACKING)
    candidate = _source(AFTER_READS + LIST_ORDERS % TRACKING)
    problem = decompose_problem(referenced.folder, "Orders", baseline, SPLIT)
    assert "orders_list_orders" in problem and "skips the new hop" in problem, problem
    report = validate_candidate(referenced.folder, "Orders", baseline,
                                replace(referenced.candidate, source=candidate), referenced.decision,
                                referenced.staging, [])
    assert not report["passed"] and "skips the new hop" in report["reason"], report


def test_parent_only_renamed_alias_without_related_identity_is_unproven(referenced):
    # A renamed alias (tracking for shipment_tracking) is a known coverage limit: equal text proves no meaning
    alternate = (LIST_ORDERS % TRACKING).replace('"shipment_tracking":', '"tracking":')
    baseline, candidate = _source(BEFORE_READS + alternate), _source(AFTER_READS + alternate)
    assert decompose_problem(referenced.folder, "Orders", baseline, SPLIT) == ""
    report = validate_candidate(referenced.folder, "Orders", baseline,
                                replace(referenced.candidate, source=candidate), referenced.decision,
                                referenced.staging, [])
    assert report["passed"], report


def test_empty_related_collections_do_not_demonstrate_a_baseline_split(referenced):
    reads = BEFORE_READS.replace('"shipment_status": shipment.status if shipment else None', '"shipment_status": []')
    reads = reads.replace('"shipment_tracking": shipment.tracking if shipment else None', '"shipment_tracking": []')
    problem = decompose_problem(referenced.folder, "Orders", _source(reads), SPLIT)
    assert "No nonempty saved-world projection" in problem, problem




@pytest.mark.parametrize("fact", ["open", "pending-review", "READY-2026", True, False, None, 1, 0, 1.5])
@pytest.mark.parametrize("entity,field,bypasses", [
    ("o1", "shipment_status", True), ("o2", "shipment_status", False), ("o1", "status", False),
])
def test_bypass_requires_the_selected_subject_and_fact(tmp_path, monkeypatch, fact, entity, field, bypasses):
    from copy import deepcopy
    alternate = '''
    @tool
    def list_order_summary(self) -> dict:
        """Read an independent order summary."""
        return {"data": [{"id": %r, %r: %r}]}
''' % (entity, field, fact)
    before = BEFORE.replace("from typing import List", "from typing import Any, List").replace("status: str", "status: Any")
    after = AFTER.replace("from typing import List", "from typing import Any, List").replace("status: str", "status: Any")
    before = before.replace("TOOL_CLASS = Orders", alternate + "\nTOOL_CLASS = Orders")
    after = after.replace("TOOL_CLASS = Orders", alternate + "\nTOOL_CLASS = Orders")
    state = deepcopy(WORLD)
    state["Orders"]["shipments"][0]["status"] = fact
    monkeypatch.setitem(globals(), "BEFORE", before)
    monkeypatch.setitem(globals(), "WORLD", state)
    w = _build(tmp_path, reference=True)
    report = _validate(w, candidate=replace(w.candidate, source=after.encode()))
    assert report["passed"] is not bypasses, report
    if bypasses:
        assert "skips the new hop" in report["reason"], report


@pytest.mark.parametrize("step,drifts", [(4, True), (2, False)])
def test_baseline_reference_drift_is_not_attributed_to_the_candidate(referenced, step, drifts):
    # Step 4 is add_note's compared result; step 2 is the decomposed get_order result, ignored on replay
    task_path = referenced.folder / "phase_0" / "task.json"
    task = json.loads(task_path.read_text())
    task["best_task"]["reference"]["trajectory"][step]["tools"][0]["result"] = '{"id": "invented"}'
    task_path.write_text(json.dumps(task))
    report = _validate(referenced)
    assert report["passed"], report
    # A reference the baseline cannot reproduce is skipped and counted, never a verdict on the candidate
    assert (report["reference_replays"], report.get("baseline_drift", 0)) == ((0, 1) if drifts else (1, 0)), report




@pytest.mark.parametrize("entity,passed", [("o1", True), ("s1", True)])
def test_nested_related_status_uses_its_own_entity_identity(tmp_path, monkeypatch, entity, passed):
    from copy import deepcopy
    parent_summary = '''
    @tool
    def list_parent_summary(self) -> dict:
        """Read the parent's independent status."""
        return {"data": [{"id": %r, "shipment_id": "s1", "status": False}]}
''' % entity
    nested = BEFORE_READS[:BEFORE_READS.index('        return {"id": order.id, "note"')] + (
        '        return {"id": order.id, "note": order.note, "shipment": shipment.model_dump() if shipment else None}\n')
    before = (HEADER % ("", nested + parent_summary, "note")).replace("status: str", "status: bool")
    after = (HEADER % ("", AFTER_READS + parent_summary, "note")).replace("status: str", "status: bool")
    state = deepcopy(WORLD)
    state["Orders"]["shipments"][0]["status"] = False
    monkeypatch.setitem(globals(), "BEFORE", before)
    monkeypatch.setitem(globals(), "WORLD", state)
    w = _build(tmp_path, reference=True)
    decision = replace(w.decision, decompose={**SPLIT, "tools": {"orders_get_order": {
        **ORDER_PROJECTION, "fields": {"shipment": ""}}}})
    report = _validate(w, candidate=replace(w.candidate, source=after.encode()), decision=decision)
    assert report["passed"] is passed, report
    if not passed:
        assert "skips the new hop" in report["reason"]


def test_whole_embedded_records_also_have_known_bypasses_before_coding(referenced):
    # gen454_0007: get_claim.medical_reports[] and list_medical_reports.reports[] wrap the same records
    reads = BEFORE_READS[:BEFORE_READS.index('        return {"id": order.id, "note"')] + (
        '        return {"id": order.id, "shipments": [shipment.model_dump()] if shipment else []}\n')
    alternate = '''
    @tool
    def list_shipments(self) -> dict:
        """Read the same shipment records under an independent collection wrapper."""
        return {"reports": [{**shipment.model_dump(), "order_id": "o1"} for shipment in self.config.shipments]}
'''
    spec = {**SPLIT, "tools": {"orders_get_order": {
        "records": "", "id": "shipment_ids", "fields": {"shipments": ""}}}}
    problem = decompose_problem(referenced.folder, "Orders", _source(reads + alternate), spec)
    assert "orders_list_shipments" in problem and "skips the new hop" in problem, problem


@pytest.mark.parametrize("fact", ["open", True, None, 1])
@pytest.mark.parametrize("parent_link,bypasses", [("unlinked", False), ("result", True), ("argument", True)])
def test_related_roster_is_an_alternative_hop_unless_it_links_the_parent(tmp_path, monkeypatch, fact, parent_link, bypasses):
    from copy import deepcopy
    alternate = '''
    @tool
    def list_shipment_summary(self) -> dict:
        """Read shipment statuses without parent embedding."""
        return {"data": [{"id": "s1", "status": %r%s}]}
''' % (fact, ', "order_id": "o1"' if parent_link == "result" else "")
    if parent_link == "argument":
        alternate = alternate.replace("list_shipment_summary(self)", "list_shipment_summary(self, order_id: str)").replace(
            '"""Read shipment statuses without parent embedding."""',
            '"""Read statuses for an order.\n\n        Args:\n            order_id: Parent order identifier.\n        """')
    before = BEFORE.replace("from typing import List", "from typing import Any, List").replace("status: str", "status: Any")
    after = AFTER.replace("from typing import List", "from typing import Any, List").replace("status: str", "status: Any")
    before = before.replace("TOOL_CLASS = Orders", alternate + "\nTOOL_CLASS = Orders")
    after = after.replace("TOOL_CLASS = Orders", alternate + "\nTOOL_CLASS = Orders")
    state = deepcopy(WORLD)
    state["Orders"]["shipments"][0]["status"] = fact
    monkeypatch.setitem(globals(), "BEFORE", before)
    monkeypatch.setitem(globals(), "WORLD", state)
    w = _build(tmp_path, reference=True)
    report = _validate(w, candidate=replace(w.candidate, source=after.encode()))
    assert report["passed"] is not bypasses, report
    if bypasses:
        assert "list_shipment_summary" in report["reason"] and "skips the new hop" in report["reason"]


@pytest.mark.parametrize("pointer,resolver_id,good,bad", [
    ("/destination/city", "/id", {"destination": {"city": "Boston"}}, {"origin": {"city": "Boston"}}),
    ("/data/destination/city", "/data/id", {"destination": {"city": "Boston"}}, {"origin": {"city": "Boston"}}),
    ("/destination~1city", "/id", {"destination/city": "Boston"}, {"origin/city": "Boston"}),
    ("/a~0b/c~1d", "/id", {"a~b": {"c/d": "Boston"}}, {"other": {"c/d": "Boston"}}),
])
@pytest.mark.parametrize("bypasses", [True, False])
def test_related_fact_keeps_its_full_path_and_resolver_envelope(monkeypatch, pointer, resolver_id, good, bad, bypasses):
    from src.gen.env_gen import validation
    result = {"id": "s1", "order_id": "o1", **(good if bypasses else bad)}
    if resolver_id.startswith("/data/"):
        result = {"data": result}
    monkeypatch.setattr(validation, "_read", lambda *_args: json.dumps(result))
    spec = {"tools": {"orders_get_order": {"records": "", "id": "shipment_id",
                                          "fields": {"shipment_destination_city": pointer}}},
            "resolver": "orders_get_shipment", "resolver_id": resolver_id}
    tools = {"orders_get_order": {"required": ["order_id"]}, "orders_list_summary": {"required": []}}
    args = (None, "Orders", {}, "orders_get_order", {"order_id": "o1"},
            {"id": "o1", "shipment_destination_city": "Boston"}, spec, tools, [])
    if bypasses:
        with pytest.raises(ValueError, match="skips the new hop"):
            validation._bypass(*args, current={"id": "o1", "shipment_id": "s1"})
    else:
        validation._bypass(*args, current={"id": "o1", "shipment_id": "s1"})


@pytest.mark.parametrize("parent_link", [False, True])
def test_required_non_id_selector_preserves_the_parent_lookup(monkeypatch, parent_link):
    from src.gen.env_gen import validation
    debtor = {"debtor_id": "D-1", "name": "Acme"}
    shown = {**debtor, **({"file_number": "F-1"} if parent_link else {})}
    monkeypatch.setattr(validation, "_read", lambda *_args: json.dumps({"data": [shown]}))
    spec = {"tools": {"desk_get_filing": {"records": "/debtors", "id": "debtor_id", "fields": {"name": "/name"}}},
            "resolver": "desk_get_debtor", "resolver_id": "/debtor_id"}
    tools = {"desk_get_filing": {"required": ["file_number"]}, "desk_list_debtors": {"required": []}}
    args = (None, "Desk", {}, "desk_get_filing", {"file_number": "F-1"},
            {"file_number": "F-1", "debtors": [debtor]}, spec, tools, [])
    if parent_link:
        with pytest.raises(ValueError, match="skips the new hop"):
            validation._bypass(*args)
    else:
        validation._bypass(*args)


def test_an_environment_is_decomposed_once_per_run(referenced):
    from src.utils.provenance import run_id
    judge = referenced.config.judge_folder / "Orders.json"
    judge.write_text(json.dumps({"revisions": [{"action": "decompose", "run_id": run_id()}]}))
    gen = _bare(referenced.config)
    gen._critique = lambda *_: pytest.fail("an environment already decomposed in this run was critiqued")
    result = asyncio.run(gen.evolve(referenced.folder))
    assert result.outcome == "unchanged" and "Already decomposed in this run: Orders" in result.reason


def test_changing_an_existing_tool_parameter_is_rejected(world):
    changed = AFTER.replace("def get_order(self, order_id: str)", "def get_order(self, order_id: str, verbose: bool = False)").replace(
        "            order_id: Order identifier.\n        \"\"\"\n        order = self._order(order_id)\n        if order is None:\n            return {\"error\": \"unknown order\"}\n        return",
        "            order_id: Order identifier.\n            verbose: Unused flag.\n        \"\"\"\n        order = self._order(order_id)\n        if order is None:\n            return {\"error\": \"unknown order\"}\n        return")
    assert "verbose: Unused" in changed
    report = _validate(world, candidate=replace(world.candidate, source=changed.encode()))
    assert not report["passed"] and "changed parameters of orders_get_order" in report["reason"]


def test_changing_the_state_schema_is_rejected(world):
    changed = HEADER % ("    priority: int = 0\n", AFTER_READS, "note")
    report = _validate(world, candidate=replace(world.candidate, source=changed.encode()))
    assert not report["passed"] and "changed the state schema" in report["reason"]


def test_decompose_may_not_add_a_write_tool(world):
    changed = AFTER.replace("def get_shipment", "def set_shipment")
    report = _validate(world, candidate=replace(world.candidate, source=changed.encode()))
    assert not report["passed"] and "may add read tools only" in report["reason"]


def test_a_clean_batch_with_a_tool_refusal_may_also_be_repaired(world):
    logs = world.folder / "logs" / "QueryGen"
    logs.mkdir(parents=True)
    refusal = '<tool_result>{"error": {"code": "order_locked", "message": "Order is locked."}}</tool_result>'
    envelope = '<tool_result>{"success": false, "errors": [{"code": "NOT_CANCELLABLE", "message": "Shipped."}]}</tool_result>'
    crash = "<tool_result>Error calling orders_list_orders: string indices must be integers</tool_result>"
    malformed = "<tool_result>Error calling orders_list_orders: orders_list_orders() got an unexpected keyword argument 'x'</tool_result>"
    (logs / "trace.json").write_text(json.dumps({"ProposeAgent:0:0": [{"messages": [
        {"assistant": '<invoke name="orders_add_note">'}, {"user": refusal},
        {"assistant": '<invoke name="orders_add_note">'}, {"user": refusal},
        {"assistant": '<invoke name="orders_cancel">'}, {"user": envelope},
        {"assistant": '<invoke name="orders_list_orders">'}, {"user": crash},
        {"assistant": '<invoke name="orders_list_orders">'}, {"user": malformed}]}],
        "ContrastAgent:0:0": [{"messages": [{"assistant": '<invoke name="orders_get_order">'}, {"user": refusal}]}]}))
    gen = _bare(world.config)
    seen = {}

    async def critique(context, folder, packet, environments, actions, mode, **_kwargs):
        seen.update(actions=actions, packet=packet, mode=mode)
        return [EvolutionDecision("unchanged", reason="The refusal is intended")]

    gen._critique = critique
    assert asyncio.run(gen.evolve(world.folder)).outcome == "unchanged"
    assert seen["actions"] == ("decompose", "repair", "extend") and seen["mode"] == "complexity"
    # Only Propose's refusals count; a Contrast near-miss provokes them on purpose
    listed = seen["packet"]["logs/QueryGen/trace.json"]
    assert "orders_add_note -> order_locked x2: Order is locked." in listed
    # Every refusal envelope counts, and a crash inside env code is listed as an exception; a malformed call is not
    assert "orders_cancel -> NOT_CANCELLABLE x1: Shipped." in listed
    assert "orders_list_orders -> exception x1: string indices must be integers" in listed
    assert "orders_get_order" not in listed and "unexpected keyword" not in listed


def test_phases_the_soft_deadline_skipped_do_not_make_a_batch_unclean(tmp_path):
    from src.gen.env_gen.evolve import clean_batch
    qualified = {"phase": "phase_1", "status": "done", "skip_code": "", "qualified": True}
    skipped = {"phase": "phase_2", "status": "skipped", "skip_code": "batch_deadline", "qualified": None}
    for first, clean in ((qualified, True), ({**qualified, "qualified": False}, False)):
        (tmp_path / "status.json").write_text(json.dumps(
            {"outcome": "partial", "reason_code": "batch_deadline", "phases": [first, skipped]}))
        assert clean_batch(tmp_path) is clean
    (tmp_path / "status.json").write_text(json.dumps({"outcome": "blocked", "reason_code": "batch_deadline", "phases": [skipped]}))
    assert not clean_batch(tmp_path)


@pytest.mark.parametrize("phases", [[], [{"skip_code": "batch_deadline", "qualified": None}]])
def test_completed_batches_without_assessed_phases_are_not_clean(tmp_path, phases):
    from src.gen.env_gen.evolve import clean_batch
    (tmp_path / "status.json").write_text(json.dumps({"outcome": "completed", "phases": phases}))
    assert not clean_batch(tmp_path)


def test_a_timed_out_batch_is_not_critiqued(world):
    from src.utils.run_metadata import merge_run_metadata
    merge_run_metadata(world.folder, generation_outcome="timeout")
    gen = _bare(world.config)
    gen._critique = lambda *_args: pytest.fail("a timed-out batch was critiqued")
    result = asyncio.run(gen.evolve(world.folder))
    assert result.outcome == "unchanged" and "time limit" in result.reason


def test_the_critique_sees_earlier_rejections_on_its_environments(world):
    other = world.folder.parent / "earlier_batch"
    (other / "logs" / "EnvEvo").mkdir(parents=True)
    (other / "envs").mkdir()
    (other / "envs" / "Orders.py").write_text(BEFORE)
    (other / "logs" / "EnvEvo" / "decision.json").write_text(json.dumps({"action": "decompose", "environment": "Orders"}))
    (other / "run.json").write_text(json.dumps({"evolution": {"outcome": "rejected", "reason": "KeyError: 'shipment'"}}))
    gen = _bare(world.config)
    gen.critique_agent = SimpleNamespace(name="CritiqueAgent")
    context = EvolveContext(id=world.folder.name)
    prompts = []

    async def stage(*_args, **kwargs):
        prompts.append(json.loads(kwargs["build_prompt"]()))
        return {"decision": {"action": "unchanged", "reason": "Fine"}}

    gen._run_stage = stage
    asyncio.run(gen._critique(context, world.folder, {}, {"Orders": {"source": BEFORE, "sketch": SKETCH}},
                              COMPLEXITY_ACTIONS, "complexity"))
    assert prompts[-1]["earlier_rejections"] == {"Orders": ["decompose: KeyError: 'shipment'"]}
    gen.context_manager.close_session(context.id)


def test_a_records_pointer_the_edit_removed_is_named_in_the_rejection():
    from src.gen.env_gen.validation import _recover
    projection = {"records": "/monitoring", "id": "monitoring_id", "fields": {"plan_id": "/plan_id"}}
    with pytest.raises(ValueError, match='records pointer "/monitoring" must name a container'):
        _recover(None, "Orders", {}, "orders_get_grant", {}, {"monitoring": {"plan_id": "p1"}},
                 {"monitoring_id": "m1"}, projection, "orders_get_monitoring", "/monitoring_id", [], {})

"""Decompose evolution: a read tool's embedded value moves behind a resolving read tool, checked with real tools."""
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
from src.gen.env_gen.validation import _manager, validate_candidate, witness_problem
from src.gen.query_gen.execute import replay_public_calls
from src.tools.tool_manager import ToolManager

HEADER = '''from typing import List
from pydantic import BaseModel
from src.utils.decorator import tool

class Shipment(BaseModel):
    id: str
    status: str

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
        return {"id": order.id, "note": order.note, "shipment_status": shipment.status if shipment else None}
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
        return {"id": shipment.id, "status": shipment.status}
'''
BEFORE = HEADER % ("", BEFORE_READS, "note")
AFTER = HEADER % ("", AFTER_READS, "note")
WORLD = {"Orders": {"orders": [{"id": "o1", "shipment_id": "s1"}], "shipments": [{"id": "s1", "status": "shipped"}]}}
GET_ORDER = {"tool": "orders_get_order", "arguments": {"order_id": "o1"}}
GET_SHIPMENT = {"tool": "orders_get_shipment", "arguments": {"shipment_id": "s1"}}
ADD_NOTE = {"tool": "orders_add_note", "arguments": {"order_id": "o1", "note": "call customer"}}
SHOWS_STATUS = {"target": "result", "call": 0, "path": "/shipment_status", "equals": "shipped"}
REGRESSION = {"initial_state": WORLD, "calls": [GET_ORDER], "assertions": [SHOWS_STATUS],
              "chain": {"calls": [GET_ORDER, GET_SHIPMENT],
                        "assertions": [{"target": "result", "call": 1, "path": "/status", "equals": "shipped"}]}}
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


def _build(tmp_path, *, reference=False):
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
    bindings = {"Orders": {"path": "envs/Orders.py", "source_path": str(source_path)}}
    (folder / "run.json").write_text(json.dumps({"batch_id": folder.name, "environment_bindings": bindings}))
    (folder / "status.json").write_text(json.dumps({"outcome": "completed", "phases": [{"qualified": True}]}))
    evidence = folder / "phase_0" / "task.json"
    evidence.parent.mkdir()
    if reference:
        trajectory, final = _recorded(BEFORE, [GET_ORDER, ADD_NOTE], tmp_path)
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
        judge_folder=shared / "judges", temp_folder=tmp_path / "temp", rejected_folder=tmp_path / "rejected")
    decision = EvolutionDecision(
        "decompose", "Orders", "get_order embeds the shipment status",
        [{"path": "phase_0/task.json", "detail": "one get_order call answers the shipment question"}],
        ["get_order returns shipment_id; get_shipment resolves it"], ["Keep every parameter and add_note"], REGRESSION)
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


def _with_regression(w, **changes):
    return replace(w.decision, regression={**REGRESSION, **changes})


def test_correct_decompose_passes_fail_before_pass_after_and_chain(world):
    report = _validate(world)
    assert report["passed"], report
    assert report["regression"]["baseline"]["passed"] is True
    assert report["regression"]["candidate"]["passed"] is False
    assert report["regression"]["chain"]["passed"] is True
    assert report["checks"]["regression"] == "passed"


def test_a_witness_that_names_a_write_tool_is_rejected(world):
    regression = {**REGRESSION, "calls": [ADD_NOTE],
                  "assertions": [{"target": "result", "call": 0, "path": "/note", "equals": "call customer"}]}
    report = _validate(world, decision=replace(world.decision, regression=regression))
    assert not report["passed"] and "existing read tools only" in report["reason"]


def test_a_witness_naming_only_the_new_tool_is_rejected(world):
    regression = {**REGRESSION, "calls": [GET_SHIPMENT],
                  "assertions": [{"target": "result", "call": 0, "path": "/status", "equals": "shipped"}]}
    report = _validate(world, decision=replace(world.decision, regression=regression))
    assert not report["passed"] and "existing read tools only" in report["reason"]


def test_a_chain_that_does_not_reach_the_value_is_rejected(world):
    chain = {**REGRESSION["chain"],
             "assertions": [{"target": "result", "call": 1, "path": "/status", "equals": "delivered"}]}
    report = _validate(world, decision=_with_regression(world, chain=chain))
    assert not report["passed"] and "chain must reach the same value" in report["reason"]


def test_parse_decision_requires_one_decomposed_tool_that_the_chain_calls(world):
    environments, actions = {"Orders"}, COMPLEXITY_ACTIONS
    status = REGRESSION["chain"]["assertions"]
    for regression in ({**REGRESSION, "chain": {"calls": [GET_SHIPMENT], "assertions": status}},
                       {**REGRESSION, "chain": {"calls": [GET_ORDER], "assertions": [SHOWS_STATUS]}},
                       {**REGRESSION, "calls": [GET_ORDER, GET_SHIPMENT]}):
        with pytest.raises(ValueError, match="only the decomposed tool"):
            parse_decision(_decision_with(world, regression=regression), world.folder, environments, actions)


def test_a_chain_must_reach_the_values_the_shortcut_lost(world):
    # Its own assertion holds, but it never reads the shipment status the shortcut gave up
    chain = {**REGRESSION["chain"], "assertions": [{"target": "result", "call": 1, "path": "/id", "equals": "s1"}]}
    report = _validate(world, decision=_with_regression(world, chain=chain))
    assert not report["passed"] and "chain must reach the same value" in report["reason"]


def test_a_witness_that_still_passes_after_is_rejected(world):
    # The candidate keeps the embedded status, so nothing was decomposed
    kept = AFTER.replace('"note": order.note, "shipment_id": order.shipment_id}',
                         '"note": order.note, "shipment_id": order.shipment_id, "shipment_status": "shipped"}')
    report = _validate(world, candidate=replace(world.candidate, source=kept.encode()))
    assert not report["passed"] and "pass on the baseline and fail on the candidate" in report["reason"]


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


def test_adding_a_write_tool_is_rejected(world):
    changed = AFTER.replace("def get_shipment", "def set_shipment")
    report = _validate(world, candidate=replace(world.candidate, source=changed.encode()))
    assert not report["passed"] and "read tools only" in report["reason"]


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


def test_parse_decision_requires_a_regression_chain(world):
    environments, actions = {"Orders"}, COMPLEXITY_ACTIONS
    assert parse_decision(_decision_with(world), world.folder, environments, actions).action == "decompose"
    no_chain = {key: value for key, value in REGRESSION.items() if key != "chain"}
    with pytest.raises(ValueError, match="regression.chain"):
        parse_decision(_decision_with(world, regression=no_chain), world.folder, environments, actions)
    with pytest.raises(ValueError, match="regression witness"):
        parse_decision(_decision_with(world, regression=None), world.folder, environments, actions)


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

    async def critique(context, folder, packet, environments, actions):
        seen.update(actions=actions, packet=packet, environments=set(environments))
        return EvolutionDecision("unchanged", reason="Nothing is shortcut")

    gen._critique = critique
    gen.revise = lambda **_: pytest.fail("an unchanged decision revised")
    result = asyncio.run(gen.evolve(world.folder))
    assert result.outcome == "unchanged", result
    assert seen["actions"] == ("decompose",) and seen["environments"] == {"Orders"}
    # The packet is the reference evidence: each phase's request and the calls that solved it
    assert list(seen["packet"]) == ["phase_0/task.json"]




def test_the_critique_prompt_carries_the_mode_and_actions(world):
    gen = _bare(world.config)
    gen.critique_agent = SimpleNamespace(name="EnvCritiqueAgent")
    context = EvolveContext(id=world.folder.name)
    prompts = []

    async def stage(*_args, **kwargs):
        gen.context_manager.remember_prompt_contract(context.id, "EnvCritiqueAgent", "contract")
        prompts.append(json.loads(kwargs["build_prompt"]()))
        return {"decision": {"action": "unchanged", "reason": "Fine"}}

    gen._run_stage = stage
    environments = {"Orders": {"source": BEFORE, "sketch": SKETCH}}
    for actions, mode in ((COMPLEXITY_ACTIONS, "complexity"), (DEFECT_ACTIONS, "defects")):
        asyncio.run(gen._critique(context, world.folder, {}, environments, actions))
        assert prompts[-1]["mode"] == mode and prompts[-1]["actions"] == [*actions, "unchanged"]
    gen.context_manager.close_session(context.id)


def test_a_clean_batch_decompose_validates_end_to_end_in_dry_run(referenced):
    gen = _bare(referenced.config)

    async def critique(context, folder, packet, environments, actions):
        assert actions == ("decompose",)
        return parse_decision(json.loads(json.dumps(referenced.decision.__dict__)), folder, set(environments), actions)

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
    decompose = SimpleNamespace(action="decompose", regression={"calls": [{"tool": "shop_get_order", "arguments": {}}]})
    # _load is shared with cancel_order, so changing it would change a write tool's result too
    assert revision_scope("Shop", source, decompose) == {"get_order", "_fmt", "_unused"}
    # evo445: an extend reused a private helper no tool called; editing dead code changes no behavior
    assert revision_scope("Shop", source, SimpleNamespace(action="extend", regression={})) == {"_unused"}
    assert revision_scope("Shop", source, SimpleNamespace(action="repair", regression={})) is None
    edited = (source.replace(b'return {"id": order}', b'return {"order_id": order}').replace(b"return 1", b"return 2")
              .replace(b"return order_id", b"return str(order_id)"))
    assert out_of_scope(source, edited, {"get_order", "_fmt"}) == ["Shop._audit", "Shop._load"]
    # A method dispatched by name is not dead
    dispatched = source.replace(b"return 1", b'return getattr(self, "_" + "unused")()')
    assert revision_scope("Shop", dispatched, SimpleNamespace(action="extend", regression={})) == set()


def test_witness_problem_checks_the_shortcut_on_the_baseline_before_any_revision(world):
    source = BEFORE.encode()
    assert witness_problem(world.folder, "Orders", source, REGRESSION, "decompose") == ""
    wrong = {**REGRESSION, "assertions": [{**SHOWS_STATUS, "equals": "delivered"}]}
    problem = witness_problem(world.folder, "Orders", source, wrong, "decompose")
    assert "must pass on the published environment" in problem and '"observed": "shipped"' in problem
    # A repair witness that already holds witnesses no defect
    assert "must fail on the published environment" in witness_problem(world.folder, "Orders", source,
                                                                        REGRESSION, "repair")

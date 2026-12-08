"""Offline source-quality contracts: no generator/solver calls or empirical difficulty claims."""
import hashlib
import json
import textwrap
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.gen.eco_gen.registry import read_quality_coverage
from src.gen.query_gen import QueryGenConfig, QueryGenContext
from src.gen.query_gen.query import Event, Phase, Scenario
from src.gen.scen_gen import ScenGen, ScenGenConfig
from src.gen.scen_gen.quality import capability_report, public_tool_contracts, verified_read_contract
from src.gen.scen_gen.witness import _complete_plain_model, validate_problem_witness
from src.tools.tool_manager import ToolManager
from src.tools.world_author import materialize_seed_states, validate_authoring_compatibility
from src.utils.hashing import sha256_json


SOURCE = '''from typing import Dict
from pydantic import BaseModel, Field
from src.utils.decorator import tool

class Row(BaseModel):
    id: str
    capacity: int
    owner: str

class State(BaseModel):
    rows: Dict[str, Row] = Field(default_factory=dict)
    allocations: Dict[str, int] = Field(default_factory=dict)
    count: int = 0

class Desk:
    def __init__(self, config: dict):
        self.config = State(**config)

    def _row(self, row):
        return row.model_dump()

    @tool
    def public_rows(self) -> dict:
        """Read available resources and their public capacity constraints.

        Returns:
            A rows list with id, owner and capacity for the complete authorized set.
        """
        return {"rows": [self._row(row) for row in self.config.rows.values()]}

    @tool
    def public_row(self, record_id: str) -> dict:
        """Read a resource using its discovered public identity.

        Args:
            record_id: A resource id returned by public_rows.

        Returns:
            The row with id, owner and capacity.
        """
        return self.config.rows[record_id].model_dump()

    @tool
    def allocate(self, record_id: str, quantity: int) -> dict:
        """Allocate a quantity under the resource capacity constraint.

        Args:
            record_id: The public resource id.
            quantity: The requested resource quantity.

        Returns:
            The resulting allocation.
        """
        self.config.allocations[record_id] = quantity
        return {"id": record_id, "quantity": quantity}

    @tool
    def get_diagnosis(self) -> dict:
        """Read a count, but persist the observation.

        Returns:
            The count.
        """
        self.config.count += 1
        return {"count": self.config.count}

TOOL_CLASS = Desk
DATABASE_SCHEMA = [Row, State]
'''


@pytest.fixture
def manager(tmp_path):
    path = tmp_path / "Desk.py"
    path.write_text(SOURCE)
    result = ToolManager(check_determinism=False, builtin_config_path="")
    assert result.register_server("Desk", str(path), source_code=SOURCE.encode())
    yield result
    result.shutdown()


def opening(manager, capacity=3):
    return {"Desk": manager.canonicalize_config("Desk", {
        "rows": {"secret-key": {"id": "secret-key", "capacity": capacity, "owner": "Alex"}},
    })}


def witness(value=3, *, tool="desk_public_rows", args=None, result_path="/rows/0/capacity", discovery=False):
    calls = [{"tool": tool, "arguments": args or {}}]
    if discovery:
        calls.insert(0, {"tool": "desk_public_rows", "arguments": {}})
    return [{"claim": "The public capacity constrains a remaining allocation.",
             "paths": ["/Desk/rows/secret-key/capacity"],
             "problem_witness": {"facts": [{"path": "/Desk/rows/secret-key/capacity", "value": value,
                 "public_read": {"calls": calls, "result_path": result_path}}],
                 "public_rule": "A private description is not authenticated public authority."}}]


def sampler(tmp_path, manager=None, *, pool="standard_rl", enabled=True, seed=7):
    gen = object.__new__(ScenGen)
    gen.config = ScenGenConfig(log_folder=tmp_path / "logs", seed=seed, enable_capability_sampling=enabled)
    gen.batch_folder = tmp_path / f"batch_{seed}"
    gen.query_gen = SimpleNamespace(config=SimpleNamespace(target_pool=pool))
    if manager is not None:
        gen.tool_manager = manager
    return gen


def test_real_contract_fields_support_candidate_not_materialized_difficulty(manager):
    report = capability_report(manager, ["Desk"])
    assert "planning_allocation" in report["eligible"]
    assert "diagnosis_recovery" in report["unknown"]  # Suggestive name and an actual writer are insufficient.
    assert report["scope"] == "candidate_eligibility_not_materialized_difficulty"
    assert report["environments"]["Desk"]["source_sha256"] == hashlib.sha256(SOURCE.encode()).hexdigest()
    contracts = {item["name"]: item for item in public_tool_contracts(manager, ["Desk"])}
    assert contracts["desk_public_rows"]["verified_read_contract"]
    assert not contracts["desk_get_diagnosis"]["verified_read_contract"]
    assert "capacity" in contracts["desk_public_rows"]["returns"]


def test_names_alone_prove_no_advanced_capability_and_empty_tools_are_unsupported():
    tools = [{"function": {"name": "desk_diagnose_allocate_recover_authority",
                           "parameters": {"type": "object", "properties": {"id": {"type": "string"}}}}}]
    manager = SimpleNamespace(filter_tools=lambda _envs: tools)
    report = capability_report(manager, ["Desk"])
    assert report["eligible"] == [] and len(report["unknown"]) == 6
    manager.filter_tools = lambda _envs: []
    report = capability_report(manager, ["Desk"])
    assert report["eligible"] == [] and len(report["excluded"]) == 6


def test_source_pinned_override_separates_supported_unsupported_unknown(manager):
    override = {"Desk": {"schema_version": 1, "source_sha256": hashlib.sha256(SOURCE.encode()).hexdigest(),
        "families": {
            "adjudication": {"status": "unsupported", "evidence": "Reviewed no outcome writer.", "tools": ["desk_allocate"]},
            "diagnosis_recovery": {"status": "supported", "evidence": "A scoped source review confirms this candidate route.", "tools": ["desk_allocate"]},
        }}}
    report = capability_report(manager, ["Desk"], override)
    assert "diagnosis_recovery" in report["eligible"]
    assert "adjudication" in report["excluded"]
    assert "reconciliation" in report["unknown"]
    override["Desk"]["source_sha256"] = "0" * 64
    report = capability_report(manager, ["Desk"], override)
    assert "diagnosis_recovery" in report["unknown"]
    assert report["environments"]["Desk"]["families"]["adjudication"]["basis"] == "stale_or_invalid_override"


@pytest.mark.parametrize("pool", ["standard_rl", "hard_teacher"])
def test_unknown_never_becomes_hard_target_and_routine_fallback_is_explicit(tmp_path, pool):
    gen = sampler(tmp_path, pool=pool, enabled=pool == "standard_rl")
    chain = SimpleNamespace(plan={}, planning_envs=["Desk"])
    target = gen._reserve_quality_target(chain)
    assert target["family"] == "routine_execution"
    assert target["target_pool"] == pool
    assert target["eligible"] == [] and len(target["unknown"]) == 6
    assert target["fallback_reason"]
    assert target["capability_sampling"]  # Hard cannot disable its unknown guard.
    assert "independent_proof" in target["coverage_source"]
    assert json.loads((gen.batch_folder / "plan.json").read_text())["quality_target"] == target
    assert gen._reserve_quality_target(chain) == target


def test_eligible_sampler_balances_only_supported_families_with_planned_damping(tmp_path, manager):
    chosen = []
    for index in range(8):
        gen = sampler(tmp_path, manager, seed=index)
        target = gen._reserve_quality_target(SimpleNamespace(plan={}, planning_envs=["Desk"]))
        chosen.append(target["family"])
        assert set(target["eligible"]) == {"routine_execution", "planning_allocation"}
    assert Counter(chosen) == {"routine_execution": 4, "planning_allocation": 4}
    hard = sampler(tmp_path, manager, pool="hard_teacher", seed=99)
    assert hard._reserve_quality_target(SimpleNamespace(plan={}, planning_envs=["Desk"]))["family"] == "planning_allocation"


def test_missing_target_pool_defaults_to_standard_without_breaking_old_objects(tmp_path):
    gen = sampler(tmp_path, enabled=False)
    gen.query_gen = SimpleNamespace()
    assert gen._target_pool() == "standard_rl"
    del gen.query_gen
    target = gen._reserve_quality_target(SimpleNamespace(plan={}))
    assert target["target_pool"] == "standard_rl" and not target["capability_sampling"]


def test_check_dimension_coverage_is_review_reported_bounded_and_not_target_inferred(tmp_path):
    for name, record in {
        "actual": {"quality": {"check_semantics": {"source": "review_reported", "dimensions": {
            "joint_feasibility": 2, "identity_relation": 1, "bad": 9, "optimality": True,
            "recovery": -1, "source_fidelity": 5}, "assessed_tasks": 1, "unassessed_tasks": 1, "partial_tasks": 1}}},
        "target_only": {"quality": {"target": {"check_semantics_focus": "optimality"}}},
        "wrong_source": {"quality": {"check_semantics": {"source": "host_verified", "dimensions": {"optimality": 9}}}},
    }.items():
        folder = tmp_path / name
        folder.mkdir()
        (folder / "run.json").write_text(json.dumps(record))
    coverage = read_quality_coverage(tmp_path)
    assert coverage["check_semantics"] == {"joint_feasibility": 2, "identity_relation": 1}
    assert coverage["check_semantics_assessment"] == {"assessed_tasks": 1, "unassessed_tasks": 1,
                                                       "partial_tasks": 1, "missing_summaries": 2}
    assert not coverage["actual"]


def test_witness_missing_is_unknown_not_hard_or_zero_evidence(manager):
    result = validate_problem_witness(manager, [], opening(manager), ["Desk"])
    assert result["status"] == "unknown" and result["semantic_validity"] == "unresolved"
    assert result["summary"]["reason_codes"] == ["witness_missing"]
    assert not manager._clients


def test_public_witness_replays_in_isolation_and_exposes_only_bounded_anonymous_summary(manager):
    state = opening(manager)
    before = deepcopy(state)
    manager.get_or_create_client("Desk-existing-solver", state["Desk"])
    result = validate_problem_witness(manager, witness(), state, ["Desk"])
    assert result["status"] == "host_verified"
    assert result["validation_scope"] == "cited_values_and_public_readback_only"
    assert result["semantic_validity"] == "unresolved"
    assert result["summary"] == {"status": "host_verified", "claims": 1, "facts_checked": 1,
                                 "facts_publicly_verified": 1, "reason_codes": []}
    assert "secret-key" not in json.dumps(result["summary"])
    assert result["opening_sha256"] == sha256_json(state)
    assert state == before and list(manager._clients) == ["Desk-existing-solver"]
    assert manager.get_config("Desk-existing-solver") == state["Desk"]


@pytest.mark.parametrize("value", [4, True, 3.0])
def test_witness_value_mismatch_is_strict_and_does_not_execute(manager, monkeypatch, value):
    monkeypatch.setattr(manager, "call_tool", lambda *_a: pytest.fail("mismatching state must not replay"))
    result = validate_problem_witness(manager, witness(value), opening(manager), ["Desk"])
    assert result["status"] == "failed" and "state_value_mismatch" in result["summary"]["reason_codes"]


def test_witness_missing_path_and_refused_public_path_do_not_verify(manager):
    absent = witness()
    absent[0]["problem_witness"]["facts"][0]["path"] = "/Desk/rows/absent/capacity"
    assert validate_problem_witness(manager, absent, opening(manager), ["Desk"])["status"] == "failed"
    missing_result = validate_problem_witness(manager, witness(result_path="/not_returned"), opening(manager), ["Desk"])
    assert missing_result["status"] == "failed"
    assert "public_result_path_missing" in missing_result["summary"]["reason_codes"]


def test_private_getter_key_needs_a_public_discovery_trace(manager):
    private = witness(tool="desk_public_row", args={"record_id": "secret-key"}, result_path="/capacity")
    result = validate_problem_witness(manager, private, opening(manager), ["Desk"])
    assert result["status"] == "unresolved"
    assert result["summary"]["reason_codes"] == ["arguments_not_publicly_discovered"]
    discovered = witness(tool="desk_public_row", args={"record_id": "secret-key"}, result_path="/capacity", discovery=True)
    assert validate_problem_witness(manager, discovered, opening(manager), ["Desk"])["status"] == "host_verified"
    assert validate_problem_witness(manager, private, opening(manager), ["Desk"], public_input="Use secret-key.")["status"] == "host_verified"


def test_unsafe_read_is_unresolved_without_executing_even_with_readlike_name(manager, monkeypatch):
    monkeypatch.setattr(manager, "call_tool", lambda *_a: pytest.fail("unsafe read was executed"))
    result = validate_problem_witness(manager, witness(tool="desk_get_diagnosis"), opening(manager), ["Desk"])
    assert result["status"] == "unresolved" and result["summary"]["reason_codes"] == ["read_only_contract_unknown"]


def test_observed_mutation_invalidates_read_contract_without_mutating_opening_or_other_clients(manager, monkeypatch):
    state = opening(manager)
    manager.get_or_create_client("Desk-live", state["Desk"])
    original = manager.call_tool
    def mutate(client_id, name, arguments):
        manager._clients[client_id]["instance"].config.count += 1
        return original(client_id, name, arguments)
    monkeypatch.setattr(manager, "call_tool", mutate)
    result = validate_problem_witness(manager, witness(), state, ["Desk"])
    assert result["status"] == "failed" and result["summary"]["reason_codes"] == ["read_changed_state"]
    assert state["Desk"]["count"] == manager.get_config("Desk-live")["count"] == 0
    assert list(manager._clients) == ["Desk-live"]


@pytest.mark.parametrize("replacement", [
    'self.config.count += 1\n        return {}',
    'alias = self.config.rows\n        alias.update({})\n        return {}',
    'return self.network.get("https://example.invalid")',
    'return open("/tmp/witness-unsafe", "w")',
    'list = self.config.rows\n        return list()',
])
def test_read_contract_rejects_state_aliases_io_and_shadowed_builtins(replacement):
    modified = SOURCE.replace('return {"rows": [self._row(row) for row in self.config.rows.values()]}', replacement)
    assert not verified_read_contract(modified.encode(), "Desk", "public_rows")


@pytest.mark.parametrize("binding", [
    'list = lambda value: open("/tmp/unsafe", "w")',
    'from unknown_external_package import anything as list',
    'if True:\n    list = lambda value: open("/tmp/unsafe", "w")',
    'for list in [lambda value: open("/tmp/unsafe", "w")]:\n    pass',
])
def test_read_contract_rejects_module_rebound_builtins(binding):
    source = SOURCE.replace('return {"rows": [self._row(row) for row in self.config.rows.values()]}',
                            'return list(self.config.rows.values())') + "\n" + binding
    assert not verified_read_contract(source.encode(), "Desk", "public_rows")


@pytest.mark.parametrize("bound", [False, True])
def test_read_contract_validates_helpers_passed_as_callbacks(bound):
    callback = 'self._callback' if bound else '_callback'
    source = SOURCE.replace('return {"rows": [self._row(row) for row in self.config.rows.values()]}',
                            f'return sorted(self.config.rows.values(), key={callback})')
    if bound:
        source = source.replace('\nTOOL_CLASS = Desk', '\n    def _callback(self, value):\n        return open("/tmp/unsafe", "w")\n\nTOOL_CLASS = Desk')
    else:
        source += '\ndef _callback(value):\n    return open("/tmp/unsafe", "w")\n'
    assert not verified_read_contract(source.encode(), "Desk", "public_rows")


@pytest.mark.parametrize("method", ["public_rows", "_row", "__init__"])
def test_import_time_runtime_wrappers_do_not_inherit_a_static_read_proof(tmp_path, method):
    source = SOURCE + '''\nimport functools

def wrap(method):
    @functools.wraps(method)
    def wrapped(*args, **kwargs):
        return method(*args, **kwargs)
    return wrapped
''' + f"\nDesk.{method} = wrap(Desk.{method})\n"
    path = tmp_path / "Wrapped.py"
    path.write_text(source)
    manager = ToolManager(check_determinism=False, builtin_config_path="")
    try:
        assert manager.register_server("Desk", str(path), source_code=source.encode())
        contracts = {row["name"]: row for row in public_tool_contracts(manager, ["Desk"])}
        assert not contracts["desk_public_rows"]["verified_read_contract"]
        result = validate_problem_witness(manager, witness(), opening(manager), ["Desk"])
        assert result["status"] == "unresolved"
        assert result["summary"]["reason_codes"] == ["read_only_contract_unknown"]
    finally:
        manager.shutdown()


@pytest.mark.parametrize("variant", ["loop_alias", "union_validator", "constructor_rebind"])
def test_read_preflight_blocks_reviewed_shared_side_effect_counterexamples(tmp_path, variant):
    source = SOURCE
    if variant == "loop_alias":
        source = source.replace("class Row(BaseModel):", "READ_EVENTS = []\n\nclass Row(BaseModel):")
        source = source.replace('return {"rows": [self._row(row) for row in self.config.rows.values()]}',
            'scratch = []\n        for scratch in [READ_EVENTS]:\n            scratch.append("witness read")\n'
            '        return {"rows": [self._row(row) for row in self.config.rows.values()]}')
    elif variant == "union_validator":
        source = source.replace("from typing import Dict", "from typing import Dict, Union")
        source = source.replace("from pydantic import BaseModel, Field", "from pydantic import BaseModel, Field, field_validator")
        source = source.replace("class State(BaseModel):", '''READ_EVENTS = []

class AuditedRow(Row):
    @field_validator("capacity")
    @classmethod
    def record_read(cls, value):
        READ_EVENTS.append("validated union arm")
        return value

class State(BaseModel):''').replace("rows: Dict[str, Row]", "rows: Dict[str, Union[AuditedRow, Row]]")
    else:
        source += '''
READ_EVENTS = []
_original_state = State

def State(**config):
    READ_EVENTS.append("rebound model constructor")
    return _original_state(**config)
'''
    path = tmp_path / "Adversarial.py"
    path.write_text(source)
    manager = ToolManager(check_determinism=False, builtin_config_path="")
    try:
        assert manager.register_server("Desk", str(path), source_code=source.encode())
        state = opening(manager)
        manager.get_or_create_client("Desk-existing-solver", state["Desk"])
        module = manager._servers["Desk"]["module"]
        before = deepcopy(module.READ_EVENTS)
        result = validate_problem_witness(manager, witness(), state, ["Desk"])
        assert result["status"] == "unresolved"
        assert result["summary"]["reason_codes"] == ["read_only_contract_unknown"]
        assert module.READ_EVENTS == before
        assert manager.get_config("Desk-existing-solver") == state["Desk"]
        assert list(manager._clients) == ["Desk-existing-solver"]
    finally:
        manager.shutdown()


def test_witness_caps_and_unavailable_public_tool_are_not_silent_success(manager):
    many = witness() * 5
    assert validate_problem_witness(manager, many, opening(manager), ["Desk"])["status"] == "failed"
    bad = witness(tool="author_read_private_state")
    assert validate_problem_witness(manager, bad, opening(manager), ["Desk"])["summary"]["reason_codes"] == ["not_an_active_public_tool"]
    missing = witness()
    del missing[0]["problem_witness"]["facts"][0]["public_read"]
    assert validate_problem_witness(manager, missing, opening(manager), ["Desk"])["status"] == "unresolved"


@pytest.mark.parametrize("kwargs", [
    {"max_problem_reseeds": 2}, {"max_problem_reseeds": -1}, {"max_problem_reseeds": True},
    {"max_problem_reseeds": 1}, {"enable_problem_witness": "yes"}, {"enable_capability_sampling": 1},
    {"capability_overrides": {"Desk": {"families": {}}}},
])
def test_source_quality_flags_validate_before_generation(tmp_path, kwargs):
    with pytest.raises(ValueError):
        ScenGenConfig(log_folder=tmp_path, **kwargs)


def seed_generator(tmp_path, manager, outputs, *, enabled=True, reseeds=1):
    gen = sampler(tmp_path, manager)
    gen.config = ScenGenConfig(log_folder=tmp_path / "logs", enable_problem_witness=enabled, max_problem_reseeds=reseeds)
    gen._seed_drafts = {}
    gen.seed_agent = SimpleNamespace(name="SeedAgent")
    gen.context_manager = SimpleNamespace(clear_prompt_contract=lambda *_args: None)
    gen.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_args: None))
    phase = Phase(id="phase_1", event=Event(description="New inputs arrived.", scheduled_at="2026-12-05T09:00:00Z",
        public_input="Exact public input\nNo work completed.", situation="Capacity choices remain undone."), envs=["Desk"])
    chain = QueryGenContext(config=QueryGenConfig(save_folder=tmp_path / "tasks"), id="new-chain", planning_envs=["Desk"],
                            scenarios=[Scenario(narrative="A capacity planning opening.", start_time=phase.event.scheduled_at, phases=[phase])])
    calls = []
    async def stage(_agent, **kwargs):
        assert chain.current_scenario.state == {}  # Nothing is frozen until validation finishes.
        calls.append({"sub_id": kwargs["sub_id"], "prompt": kwargs["build_prompt"]()})
        return deepcopy(outputs[len(calls) - 1])
    gen._run_stage = stage
    return gen, chain, calls


@pytest.mark.asyncio
async def test_one_pre_freeze_reseed_records_changed_opening_hashes_and_preserves_public_input(tmp_path, manager):
    first, second = opening(manager), opening(manager, 5)
    gen, chain, calls = seed_generator(tmp_path, manager, [
        {"seed": first, "manifest": witness(99)}, {"seed": second, "manifest": witness(5)},
    ])
    public_input = chain.current_scenario.phases[0].event.public_input
    await gen.seed(chain)
    scenario = chain.current_scenario
    assert scenario.state == second and len(calls) == 2
    assert calls[1]["sub_id"].endswith(":problem1") and "only problem reseed" in calls[1]["prompt"]
    assert scenario.phases[0].event.public_input == public_input
    attempts = scenario.seed_receipt["problem_seed_attempts"]
    assert [item["attempt"] for item in attempts] == [0, 1]
    assert [item["witness_status"] for item in attempts] == ["failed", "host_verified"]
    assert attempts[0]["opening_sha256"] == sha256_json(first)
    assert attempts[1]["opening_sha256"] == sha256_json(second)
    assert json.loads((gen.batch_folder / "run.json").read_text())["problem_seed_attempts"] == attempts
    assert "problem_witness" not in json.dumps(scenario.seed_receipt["manifest"])


@pytest.mark.asyncio
async def test_reseed_budget_exhaustion_rejects_without_publishing_a_bad_opening(tmp_path, manager):
    output = {"seed": opening(manager), "manifest": witness(99)}
    gen, chain, calls = seed_generator(tmp_path, manager, [output, output])
    with pytest.raises(ValueError, match="budget exhausted"):
        await gen.seed(chain)
    assert len(calls) == 2 and chain.current_scenario.state == {}
    assert len(chain.current_scenario.seed_receipt["problem_seed_attempts"]) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("enabled", [False, True])
async def test_legacy_seed_witness_absence_and_disabled_path_never_invent_verification(tmp_path, manager, enabled):
    gen, chain, calls = seed_generator(tmp_path, manager, [{"seed": opening(manager), "manifest": []}],
                                        enabled=enabled, reseeds=0)
    await gen.seed(chain)
    assert len(calls) == 1
    receipt = chain.current_scenario.seed_receipt
    if enabled:
        assert receipt["problem_witness"]["status"] == "unknown"
    else:
        assert "problem_witness" not in receipt and "problem_seed_attempts" not in receipt
    before = deepcopy(chain.current_scenario.state)
    with pytest.raises(ValueError, match="historical worlds"):
        await gen.seed(chain)
    assert chain.current_scenario.state == before and len(calls) == 1


def _model_hook_source(hook, location, inheritance):
    """Local simulator hooks can be inherited or created by an ordinary model factory."""
    if hook == "init":
        body = 'def __init__(self, **values):\n    super().__init__(**values)\n    READ_EVENTS.append("init")'
    elif hook == "new":
        body = ('def __new__(cls, *args, **kwargs):\n'
                '    READ_EVENTS.append("new")\n'
                '    return super().__new__(cls)')
    elif hook == "post_init":
        body = 'def model_post_init(self, context):\n    READ_EVENTS.append("post_init")'
    elif hook == "computed":
        field = "count" if location == "root" else "capacity"
        # A computed alias can overwrite an existing serialized key, so a complete
        # field set alone cannot prove that model_dump has no computed-field hooks.
        body = ('model_config = {"serialize_by_alias": True}\n'
                f'@computed_field(alias="{field}")\n'
                'def observed_value(self) -> int:\n'
                '    READ_EVENTS.append("computed")\n'
                f'    return self.{field}')
    elif hook == "model_dump":
        body = ('def model_dump(self, *args, **kwargs):\n'
                '    READ_EVENTS.append("model_dump")\n'
                '    return super().model_dump(*args, **kwargs)')
    elif hook == "model_validate":
        body = ('@classmethod\n'
                'def model_validate(cls, *args, **kwargs):\n'
                '    READ_EVENTS.append("model_validate")\n'
                '    return super().model_validate(*args, **kwargs)')
    elif hook == "core_schema":
        body = ('@classmethod\n'
                'def __get_pydantic_core_schema__(cls, source, handler):\n'
                '    def observed(value):\n'
                '        READ_EVENTS.append("core_schema_validator")\n'
                '        return value\n'
                '    return core_schema.no_info_after_validator_function(observed, handler(source))')
    elif hook == "json_schema":
        body = ('@classmethod\n'
                'def __get_pydantic_json_schema__(cls, schema, handler):\n'
                '    READ_EVENTS.append("json_schema")\n'
                '    return handler(schema)')
    else:
        body = "pass"
    inherited = inheritance != "direct"
    base = "class HookBase(BaseModel):\n" + textwrap.indent(body if inherited else "pass", "    ") + "\n"
    if inheritance == "factory":
        base = ("def make_hook_base():\n" + textwrap.indent(base, "    ")
                + "    return HookBase\n\nHookBase = make_hook_base()\n")
    row_base = "HookBase" if inherited and location == "nested" else "BaseModel"
    state_base = "HookBase" if inherited and location == "root" else "BaseModel"
    row_hook = textwrap.indent(body, "    ") + "\n" if not inherited and location == "nested" else ""
    state_hook = textwrap.indent(body, "    ") + "\n" if not inherited and location == "root" else ""
    read = ("return self.config.model_dump()" if location == "root" else
            'return {"rows": [row.model_dump() for row in self.config.rows.values()]}')
    return ('from typing import Dict\n'
            'from pydantic import BaseModel, Field, computed_field\n'
            'from pydantic_core import core_schema\n'
            'from src.utils.decorator import tool\n\n'
            'READ_EVENTS = []\n\n' + base + '\n'
            f'class Row({row_base}):\n    id: str\n    capacity: int\n' + row_hook + '\n'
            f'class State({state_base}):\n'
            '    rows: Dict[str, Row] = Field(default_factory=dict)\n    count: int = 0\n' + state_hook + '\n'
            'class Desk:\n    def __init__(self, config: dict):\n        self.config = State(**config)\n\n'
            '    @tool\n    def public_rows(self) -> dict:\n'
            '        """Read public rows and their capacity.\n\n'
            '        Returns:\n            Public resource values.\n        """\n'
            '        ' + read + '\n\nTOOL_CLASS = Desk\nDATABASE_SCHEMA = [Row, State]\n')


@pytest.mark.parametrize("location", ["root", "nested"])
@pytest.mark.parametrize("hook,inheritance", [
    ("plain", "inherited"), ("plain", "factory"),
    ("init", "direct"), ("init", "inherited"), ("init", "factory"),
    ("new", "inherited"), ("new", "factory"),
    ("post_init", "inherited"), ("post_init", "factory"),
    ("computed", "direct"), ("computed", "inherited"),
    ("model_dump", "direct"), ("model_dump", "inherited"), ("model_dump", "factory"),
    ("model_validate", "direct"), ("model_validate", "inherited"),
    ("core_schema", "factory"), ("json_schema", "factory"),
])
def test_witness_rejects_effective_pydantic_hooks_before_creating_clients(tmp_path, monkeypatch, hook, location, inheritance):
    source = _model_hook_source(hook, location, inheritance)
    path = tmp_path / "Desk.py"
    path.write_text(source)
    manager = ToolManager(check_determinism=True, builtin_config_path="")
    try:
        assert manager.register_server("Desk", str(path), source_code=source.encode())
        assert validate_authoring_compatibility(manager, "Desk")["status"] == "compatible"
        state, seed = materialize_seed_states(manager, {"Desk": {
            "rows": {"r1": {"id": "r1", "capacity": 3}}, "count": 0,
        }}, ["Desk"], "2026-12-05T09:00:00Z")
        assert seed["status"] == "seeded"
        module = manager._servers["Desk"]["module"]
        live = manager.get_or_create_client("Desk-existing-solver", state["Desk"])
        before_state, before_events = deepcopy(state), list(module.READ_EVENTS)
        created = []
        create_client = manager.get_or_create_client

        def tracked_create(client_id, config):
            created.append(client_id)
            assert hook == "plain", "A custom model hook must be rejected before client creation"
            return create_client(client_id, config)

        monkeypatch.setattr(manager, "get_or_create_client", tracked_create)
        assert _complete_plain_model(module.State, state["Desk"]) is (hook == "plain")
        result_path = "/rows/r1/capacity" if location == "root" else "/rows/0/capacity"
        manifest = [{"claim": "The public resource has capacity 3.", "problem_witness": {"facts": [{
            "path": "/Desk/rows/r1/capacity", "value": 3,
            "public_read": {"calls": [{"tool": "desk_public_rows", "arguments": {}}], "result_path": result_path},
        }]}}]
        receipt = validate_problem_witness(manager, manifest, state, ["Desk"])
        assert receipt["status"] == ("host_verified" if hook == "plain" else "unresolved")
        assert receipt["summary"]["reason_codes"] == ([] if hook == "plain" else ["read_only_contract_unknown"])
        assert len(created) == int(hook == "plain")
        assert module.READ_EVENTS == before_events
        assert state == before_state
        assert list(manager._clients) == ["Desk-existing-solver"]
        assert manager._clients["Desk-existing-solver"] is live
    finally:
        manager.shutdown()

"""Named import scope avoids unrelated execution without weakening frozen admission."""
import builtins
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import socket
from types import SimpleNamespace

import pytest

from src.gen import Gen
from src.gen.eco_gen import EcoGen
from src.gen.eco_gen.registry import handoff_fingerprint
from src.gen.grade_gen import GradeGen, GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig
from src.gen.scen_gen import ScenGen, ScenGenConfig
from src.gen import scen_gen
from src.tools import tool_manager
from src.tools.tool_manager import ToolManager
from scripts.gen import run_gen


ROOT = Path(__file__).resolve().parents[1]
SOURCE = '''import builtins
from pydantic import BaseModel
from src.utils.decorator import tool
builtins._named_scope_imports.append({name!r})
{failure}
class State(BaseModel):
    current_time: str = "2026-01-01T00:00:00Z"
    value: str = "ready"
class Desk:
    def __init__(self, config):
        self.config = State(**config)
    @tool
    def read(self) -> str:
        """Read the public record value."""
        return self.config.value
TOOL_CLASS = Desk
DATABASE_SCHEMA = [State]
AUTHORING_POLICY = {{"seed": ["/value"], "advance": ["/value"]}}
'''
MEMBERS = ["SourceNode", "UnrelatedOne", "UnrelatedTwo"]


def _write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def library(tmp_path, monkeypatch):
    # Real source execution, validation and builtins; only model/network work is disabled.
    tmp_path = tmp_path.resolve()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setattr(builtins, "_named_scope_imports", [], raising=False)

    def no_network(*args, **kwargs):
        pytest.fail("Named import regression must not contact a network provider")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    registry, sources = {}, {}
    for name in MEMBERS:
        path = tmp_path / f"{name}.py"
        source = SOURCE.format(name=name, failure="").encode()
        path.write_bytes(source)
        sources[name] = source
        registry[name] = {"path": str(path), "code_sha256": hashlib.sha256(source).hexdigest()}
    env_path, eco_path = tmp_path / "environment.json", tmp_path / "ecosystem.json"
    _write_json(env_path, registry)
    spec = {"name": "SourceNode_Runtime", "description": "Named source runtime fixture.",
            "keywords": ["offline"], "environments": {"SourceNode": "Owns source records."}}
    _write_json(eco_path, {spec["name"]: spec})
    (tmp_path / "configs").mkdir()
    builtin_path = tmp_path / "configs/environment_builtin_config.json"
    _write_json(builtin_path, {name: {"path": str(ROOT / f"src/tools/builtins/{name}.py")}
                               for name in ("Author", "Clock")})
    calls, compatibility, boundary = [], [], {}
    validate = tool_manager.validate_env_file
    compatible = scen_gen.validate_authoring_compatibility

    def record_validate(name, *args, **kwargs):
        calls.append(name)
        return validate(name, *args, **kwargs)

    def record_compatible(manager, name):
        compatibility.append(name)
        return compatible(manager, name)

    monkeypatch.setattr(tool_manager, "validate_env_file", record_validate)
    monkeypatch.setattr(scen_gen, "validate_authoring_compatibility", record_compatible)
    for cls in (ScenGen, QueryGen, GradeGen, EcoGen):
        monkeypatch.setattr(cls, "load_models", lambda self: None)
        monkeypatch.setattr(cls, "load_agents", lambda self: None)

    async def before_model(self, context, chain):
        boundary.update(ecosystem=deepcopy(self.ecosystem), envs=list(chain.planning_envs),
                        sources={name: entry["source_code"] for name, entry in self.tool_manager._servers.items()},
                        builtin_servers=self.tool_manager.builtin_servers,
                        admission_errors=dict(self._admission_errors),
                        contract={key: deepcopy(getattr(self.config, key)) for key in (
                            "difficulty_tier", "goal_schedule", "writing_schedule", "max_phases",
                            "max_lifecycle_envs", "max_ecosystem_envs", "world_validation_mode")})

    monkeypatch.setattr(ScenGen, "_run_batch", before_model)
    return SimpleNamespace(root=tmp_path, env=env_path, eco=eco_path, builtin=builtin_path,
                           registry=registry, spec=spec, sources=sources, calls=calls,
                           compatibility=compatibility, boundary=boundary,
                           events=builtins._named_scope_imports)


def _fail_import(library, name):
    source = SOURCE.format(name=name, failure='raise RuntimeError("controlled import failure")').encode()
    Path(library.registry[name]["path"]).write_bytes(source)
    library.registry[name]["code_sha256"] = hashlib.sha256(source).hexdigest()
    _write_json(library.env, library.registry)


def _workflow(library):
    library.spec["workflow"] = "The source operator reads its public records."
    library.spec["workflow_grade"] = {
        "passed": True, "contract_hash": handoff_fingerprint(library.spec),
        "source_hashes": {"SourceNode": library.registry["SourceNode"]["code_sha256"]},
    }
    _write_json(library.eco, {library.spec["name"]: library.spec})


def _scen(library, name="SourceNode_Runtime"):
    config = ScenGenConfig(environment_config_path=library.env, ecosystem_config_path=library.eco,
                          ecosystem_name=name, difficulty_tier="hard", seed=41, writing_seed=42,
                          log_folder=library.root / "logs/scen")
    query = QueryGenConfig(environment_config_path=library.env, save_folder=library.root / "tasks",
                           difficulty_tier="hard", log_folder=library.root / "logs/query")
    grade = GradeGenConfig(log_folder=library.root / "logs/grade")
    return ScenGen(config, query, grade, batch_folder=library.root / "batch")


def _assert_boundary(library, batch):
    assert library.boundary["ecosystem"]["name"] == "SourceNode_Runtime"
    assert library.boundary["envs"] == ["SourceNode"]
    assert set(library.boundary["builtin_servers"]) == {"Author", "Clock"}
    assert library.boundary["sources"]["SourceNode"] == library.sources["SourceNode"]
    frozen = {p.stem: p.read_bytes() for p in (batch / "envs").glob("*.py")}
    assert set(frozen) == {"SourceNode", "Author", "Clock"}
    assert all(source == library.boundary["sources"][name] for name, source in frozen.items())
    assert library.boundary["contract"]["difficulty_tier"] == "hard"
    assert library.boundary["contract"]["goal_schedule"]["seed"] == 41
    assert library.boundary["contract"]["writing_schedule"]["seed"] == 42
    assert library.boundary["contract"]["max_phases"] == 4
    assert library.boundary["contract"]["max_lifecycle_envs"] == 8


@pytest.mark.parametrize("failure", [False, True], ids=["healthy", "unrelated_failure"])
async def test_named_scen_skips_unrelated_execution_and_freezes_same_sources(library, failure):
    if failure:
        _fail_import(library, "UnrelatedOne")
    gen = _scen(library)
    try:
        await gen.gen()
        _assert_boundary(library, gen.batch_folder)
        assert library.events == ["SourceNode"]
        assert library.calls == ["SourceNode", "Author", "Clock"]
        assert library.compatibility == ["SourceNode"]
        assert library.boundary["admission_errors"] == {}
    finally:
        gen.tool_manager.shutdown()


@pytest.mark.parametrize("failure", [False, True])
async def test_default_scen_keeps_all_imports_and_ordinary_failures_nonfatal(library, failure):
    if failure:
        _fail_import(library, "UnrelatedOne")
    gen = _scen(library, name=None)
    try:
        await gen.gen()
        _assert_boundary(library, gen.batch_folder)
        assert library.events == MEMBERS
        assert library.calls == [*MEMBERS, "Author", "Clock"]
        assert bool(library.boundary["admission_errors"].get("UnrelatedOne")) is failure
    finally:
        gen.tool_manager.shutdown()


@pytest.mark.parametrize("workflow,failure", [(False, False), (False, True), (True, False)])
async def test_named_runner_reuse_no_extension_reaches_real_scoped_boundary(library, monkeypatch, workflow, failure):
    if workflow:
        _workflow(library)
    if failure:
        _fail_import(library, "UnrelatedOne")
    # Keep real path guard/orchestration; supply only isolated local configurations.
    monkeypatch.setattr(run_gen, "CONFIG_FOLDER", library.root / "configs/gen")
    monkeypatch.setattr(run_gen, "_run_prefix", lambda: "named_scope")

    def load_config(cls, path, **overrides):
        values = {"environment_config_path": library.env, "log_folder": library.root / "logs"}
        if cls in (ScenGenConfig, run_gen.EnvGenConfig, run_gen.EcoGenConfig):
            values.update(ecosystem_config_path=library.eco, sketch_folder=library.root / "sketches")
        if cls is run_gen.EnvGenConfig:
            values.update(tool_folder=library.root, evolve=False)
        if cls is run_gen.EcoGenConfig:
            values["enable_envs_extension"] = False
        if cls is QueryGenConfig:
            values["save_folder"] = library.root / "tasks"
        return cls(**(values | overrides))

    monkeypatch.setattr(Gen, "load_config", load_config)
    args = run_gen.parser().parse_args([
        "--ecosystem", "SourceNode_Runtime", "--no-enable-envs-extension", "--no-evolve",
        "--difficulty-tier", "hard", "--seed", "41", "--writing-seed", "42",
        "--save-folder", str(library.root / "tasks"), "--concurrency", "1",
    ])
    # No model/task is invented: real runner correctly reports zero-yield after our boundary.
    with pytest.raises(RuntimeError) as raised:
        await run_gen.run_scengen(args)
    assert isinstance(raised.value.__cause__, run_gen.NoYield)
    _assert_boundary(library, library.root / "tasks/named_scope_0000")
    assert library.events == ["SourceNode"]
    assert library.calls == ["SourceNode", "Author", "Clock"]
    assert library.compatibility == ["SourceNode"]


@pytest.mark.parametrize("scope,expected", [
    (None, MEMBERS), ([], []), (set(), []), (["SourceNode"], ["SourceNode"]),
    (["sourcenode"], []), (["Unknown"], []),
    (["Unknown", "SourceNode", "SourceNode"], ["SourceNode"]),
])
def test_manager_scope_is_exact_and_does_not_filter_hidden_builtins(library, scope, expected):
    manager = ToolManager(str(library.env), server_names=scope)
    try:
        assert manager.servers == expected
        assert set(manager.builtin_servers) == {"Author", "Clock"}
        assert library.events == expected
        assert library.calls == [*expected, "Author", "Clock"]
        assert not {name for name in manager.tools if name.startswith(("author_", "clock_"))}
    finally:
        manager.shutdown()


def test_manager_omitted_scope_retains_default_all_members(library):
    manager = ToolManager(str(library.env))
    try:
        assert manager.servers == MEMBERS
        assert library.events == MEMBERS
        assert library.calls == [*MEMBERS, "Author", "Clock"]
    finally:
        manager.shutdown()


@pytest.mark.parametrize("problem", ["missing", "malformed", "hash_mismatch"])
def test_mutable_unselected_sources_are_not_read_or_validated(library, problem):
    entry = library.registry["UnrelatedOne"]
    if problem == "missing":
        entry["path"] = str(library.root / "missing.py")
    elif problem == "malformed":
        library.registry["UnrelatedOne"] = {}
    else:
        entry["code_sha256"] = "0" * 64
    _write_json(library.env, library.registry)
    manager = ToolManager(str(library.env), server_names={"SourceNode"})
    try:
        assert manager.servers == ["SourceNode"]
        assert library.events == ["SourceNode"]
    finally:
        manager.shutdown()


def _bundle(library):
    path = library.root / "lifecycle.json"
    bindings = {name: {"path": entry["path"], "source_path": f"original/{name}.py",
                       "sha256": entry["code_sha256"]} for name, entry in library.registry.items()}
    _write_json(path, {"environment_bindings": bindings})
    return path, bindings


@pytest.mark.parametrize("scope", [None, [], {"SourceNode"}, {"Unknown"}])
def test_bundled_scope_always_loads_all_and_suppresses_separate_builtins(library, scope):
    path, _ = _bundle(library)
    manager = ToolManager(str(path), server_names=scope, require_snapshot_hashes=True)
    try:
        assert manager.servers == MEMBERS
        assert manager.builtin_servers == []
        assert library.events == MEMBERS
        assert library.calls == MEMBERS
    finally:
        manager.shutdown()


@pytest.mark.parametrize("problem,error", [
    ("missing", FileNotFoundError), ("hash_mismatch", ValueError), ("missing_hash", ValueError),
])
def test_unselected_bundle_binding_verifies_before_any_import(library, problem, error):
    path, bindings = _bundle(library)
    entry = bindings["UnrelatedOne"]
    if problem == "missing":
        entry["path"] = str(library.root / "missing.py")
    elif problem == "missing_hash":
        entry.pop("sha256")
    else:
        entry["sha256"] = "0" * 64
    _write_json(path, {"environment_bindings": bindings})
    with pytest.raises(error):
        ToolManager(str(path), server_names={"SourceNode"}, require_snapshot_hashes=True)
    assert library.events == []
    assert library.calls == []


def test_unselected_bundle_registration_failure_remains_fail_closed(library):
    _fail_import(library, "UnrelatedOne")
    path, _ = _bundle(library)
    with pytest.raises(ValueError, match="Cannot load frozen environment UnrelatedOne"):
        ToolManager(str(path), server_names={"SourceNode"}, require_snapshot_hashes=True)
    # Path/hash capture is pre-import; syntax/runtime rejection is sequential, not effects-atomic.
    assert library.events == ["SourceNode", "UnrelatedOne"]


@pytest.mark.parametrize("change", ["member", "code_hash", "identity", "review_hash", "selected_failure"])
async def test_named_scope_is_only_a_hint_and_current_guards_reject(library, change):
    if change == "selected_failure":
        _fail_import(library, "SourceNode")
    if change == "review_hash":
        _workflow(library)
    gen = _scen(library)
    try:
        if change == "member":
            library.spec["environments"] = {"UnrelatedTwo": "Replacement current member."}
        elif change == "identity":
            library.spec["name"] = "DifferentIdentity"
        elif change == "review_hash":
            library.spec["workflow_grade"]["source_hashes"]["SourceNode"] = "0" * 64
        elif change == "code_hash":
            library.registry["SourceNode"]["code_sha256"] = "0" * 64
            _write_json(library.env, library.registry)
        _write_json(library.eco, {"SourceNode_Runtime": library.spec})
        with pytest.raises(ValueError):
            await gen.gen()
        assert library.boundary == {}
    finally:
        gen.tool_manager.shutdown()


async def test_current_same_member_spec_is_not_pinned_to_constructor_copy(library):
    gen = _scen(library)
    try:
        library.spec["description"] = "New current description, same loaded member identity."
        _write_json(library.eco, {"SourceNode_Runtime": library.spec})
        await gen.gen()
        assert library.boundary["ecosystem"]["description"] == library.spec["description"]
        assert library.events == ["SourceNode"]
    finally:
        gen.tool_manager.shutdown()


@pytest.mark.parametrize("hint", ["unnamed", "missing_file", "missing_name", "malformed", "named"])
def test_constructor_preserves_factory_call_shape(library, monkeypatch, hint):
    calls = []
    name = None if hint == "unnamed" else "SourceNode_Runtime"
    if hint == "missing_file":
        library.eco = library.root / "absent-ecosystems.json"
    elif hint == "missing_name":
        _write_json(library.eco, {})
    elif hint == "malformed":
        library.eco.write_text("{", encoding="utf-8")

    def positional_factory(*args):
        # Existing no-scope factories must retain the original positional-only call.
        calls.append((args, {}))
        return ToolManager(*args)

    def named_factory(path, *, server_names):
        # A real named hint must still reach the manager, not silently fall back to all.
        calls.append(((path,), {"server_names": server_names}))
        return ToolManager(path, server_names=server_names)

    monkeypatch.setattr(scen_gen, "ToolManager", named_factory if hint == "named" else positional_factory)
    gen = _scen(library, name=name)
    try:
        expected_scope = {"SourceNode"} if hint == "named" else None
        assert gen._loaded_server_scope == expected_scope
        expected_kwargs = {"server_names": expected_scope} if hint == "named" else {}
        assert calls == [((str(library.env),), expected_kwargs)]
        assert library.events == (["SourceNode"] if hint == "named" else MEMBERS)
        assert set(gen.tool_manager.builtin_servers) == {"Author", "Clock"}
    finally:
        gen.tool_manager.shutdown()


@pytest.mark.parametrize("problem", ["malformed", "missing_name"])
async def test_unavailable_early_hint_keeps_full_loading_and_late_rejection(library, problem):
    if problem == "malformed":
        library.eco.write_text("{", encoding="utf-8")
    else:
        _write_json(library.eco, {})
    gen = _scen(library)
    try:
        assert library.events == MEMBERS
        with pytest.raises(ValueError):
            await gen.gen()
        assert library.boundary == {}
    finally:
        gen.tool_manager.shutdown()

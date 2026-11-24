"""Shared Gen defaults, unified run.yaml loading, and child overrides preserve actual agent settings."""
from pathlib import Path

import pytest

from src.gen import Gen, GenConfig, RunnerConfig
from src.gen.env_gen import EnvGen, EnvGenConfig
from src.gen.eco_gen import EcoGen, EcoGenConfig
from src.gen.grade_gen import GradeGenConfig
from src.gen.query_gen import QueryGen, QueryGenConfig
from src.gen.scen_gen import ScenGenConfig
from src.utils.provenance import config_models


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "configs"
    folder.mkdir()
    return folder


@pytest.mark.parametrize("config_cls", [ScenGenConfig, QueryGenConfig, GradeGenConfig, EnvGenConfig])
def test_children_inherit_the_parent_model_and_endpoint_limits(config_dir, config_cls):
    (config_dir / "gen.yaml").write_text("model: internal\nmax_tokens_cap: 32768\neffort_cap: high\n")
    path = config_dir / "child.yaml"
    path.write_text("request_timeout: 42\n")
    config = Gen.load_config(config_cls, path)
    assert config.model == "internal" and config.model_alias(config.agent_names[0]) == "internal"
    assert config.max_tokens_cap == 32768 and config.effort_cap == "high"
    assert config.request_timeout == 42


def test_agent_settings_merge_each_field_across_all_layers(config_dir, monkeypatch):
    (config_dir / "gen.yaml").write_text("model: internal\nrequest_timeout: 10\n")
    path = config_dir / "query.yaml"
    path.write_text(
        "request_timeout: 20\nagent_settings:\n"
        "  design: {model: deepseek, effort: low, max_tokens: 16384}\n"
    )
    assert Gen.load_config(QueryGenConfig, path).request_timeout == 20
    config = Gen.load_config(
        QueryGenConfig, path, request_timeout=40,
        agent_settings={"design": {"max_tokens": 8192}},
    )
    assert config.request_timeout == 40
    assert config.agent_settings["design"] == {"model": "deepseek", "effort": "low", "max_tokens": 8192}
    assert config.model_alias("design") == "deepseek" and config.model_alias("propose") == "internal"
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek/test")
    assert config_models(config)["deepseek"] == "deepseek/test"


def test_custom_yaml_without_a_parent_remains_self_contained(config_dir):
    path = config_dir / "grade.yaml"
    path.write_text("model: openai\n")
    config = Gen.load_config(GradeGenConfig, path)
    assert config.model == "openai" and config.max_tokens_cap is None


def test_hpc4_deepseek_requires_its_own_api_key(monkeypatch):
    monkeypatch.setenv("HPC4_DEEPSEEK_MODEL", "deepseek-test")
    monkeypatch.setenv("HPC4_DEEPSEEK_BASE_URL", "http://localhost:8787/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated-test-key")
    monkeypatch.delenv("DS_API_KEY", raising=False)
    gen = object.__new__(QueryGen)
    gen.config = GenConfig()
    with pytest.raises(ValueError, match="DS_API_KEY"):
        gen._load_model("deepseek-hpc4")


def test_hpc4_deepseek_cap_applies_to_the_selected_agent_provider():
    gen = object.__new__(QueryGen)
    gen.config = GenConfig(
        model="openai", max_tokens=262144, agent_settings={"design": {"model": "deepseek-hpc4"}},
    )
    assert gen.agent_model_settings("design").max_tokens == 131072
    assert gen.agent_model_settings("propose").max_tokens == 262144


def test_env_explicit_agent_budgets_survive_partial_effort_override(config_dir):
    path = config_dir / "env.yaml"
    path.write_text("agent_settings:\n  code: {max_tokens: 32768, effort: low}\n  judge: {max_tokens: 8192}\n")
    config = Gen.load_config(EnvGenConfig, path, agent_settings={"code": {"effort": "none"}})
    gen = object.__new__(EnvGen)
    gen.config = config
    code, judge = gen.agent_model_settings("code"), gen.agent_model_settings("judge")
    assert code.max_tokens == 32768 and code.extra_body["enable_thinking"] is False
    assert judge.max_tokens == 8192


def test_endpoint_caps_apply_to_per_agent_settings(config_dir):
    (config_dir / "gen.yaml").write_text("max_tokens_cap: 32768\neffort_cap: high\n")
    path = config_dir / "query.yaml"
    path.write_text("agent_settings:\n  design: {effort: max, max_tokens: 98304}\n")
    gen = object.__new__(QueryGen)
    gen.config = Gen.load_config(QueryGenConfig, path)
    settings = gen.agent_model_settings("design")
    assert settings.max_tokens == 32768 and settings.extra_body["reasoning_effort"] == "high"


@pytest.mark.parametrize("setting", [
    {"desgin": {"effort": "low"}},
    {"design": {"max_tokens": True}},
    {"design": {"max_tokens": 0}},
    {"design": {"effort": "unknown"}},
    {"design": {"model": ""}},
    {"design": {"max_token": 10}},
])
def test_invalid_agent_overrides_fail_before_generating(config_dir, setting):
    with pytest.raises(ValueError):
        QueryGenConfig(agent_settings=setting)


@pytest.mark.parametrize("payload", [
    "[]", "false", "0", "agent_settings: []", "max_retries: 3",
    "expected_name: Portal", "handoff_contracts: []",
])
def test_invalid_or_internal_child_config_is_rejected(config_dir, payload):
    path = config_dir / "child.yaml"
    path.write_text(payload)
    with pytest.raises(ValueError):
        Gen.load_config(EnvGenConfig, path)


def test_parent_yaml_cannot_hide_child_fields(config_dir):
    (config_dir / "gen.yaml").write_text("max_phases: 2")
    path = config_dir / "scen.yaml"
    path.write_text("")
    with pytest.raises(ValueError, match="unknown GenConfig fields"):
        Gen.load_config(ScenGenConfig, path)


@pytest.mark.parametrize("config_cls", [ScenGenConfig, QueryGenConfig, GradeGenConfig, EnvGenConfig])
def test_agent_overrides_belong_in_stage_configs(config_dir, config_cls):
    (config_dir / "gen.yaml").write_text("agent_settings:\n  design: {effort: low}\n")
    path = config_dir / "child.yaml"
    path.write_text("")
    with pytest.raises(ValueError, match="agent_settings belongs in the stage config"):
        Gen.load_config(config_cls, path)


def test_ecosystem_agents_apply_their_own_effort_and_token_overrides():
    from src.gen.eco_gen import EcoGen

    gen = object.__new__(EcoGen)
    gen.config = EcoGenConfig(
        agent_settings={"ecosystem": {"effort": "low", "max_tokens": 8192}},
    )
    gen.model = "test-model"
    gen.load_agents()
    for agent in (gen.match_agent, gen.design_agent, gen.bind_agent):
        assert agent.model_settings.max_tokens == 8192
        assert agent.model_settings.extra_body["reasoning_effort"] == "low"


@pytest.mark.parametrize("value", ["2026-07-20T09:00:00", "2026-07-20", "bad", 123])
def test_expected_initial_time_config_rejects_naive_or_invalid_values(value):
    with pytest.raises(ValueError, match="expected_initial_time.*timezone-aware"):
        EnvGenConfig(expected_initial_time=value)


@pytest.mark.parametrize("config_cls,domain", [
    (EnvGenConfig, "environments"),
    (EcoGenConfig, "ecosystem"),
])
@pytest.mark.parametrize("named_library", [False, True])
def test_base_configs_derive_artifact_paths_from_the_selected_library(
        tmp_path, monkeypatch, config_cls, domain, named_library):
    run_yaml = Path(__file__).resolve().parents[1] / "configs/gen/run.yaml"
    monkeypatch.chdir(tmp_path)
    root = tmp_path / ("named_library" if named_library else "envs_new")
    overrides = {"environment_config_path": tmp_path / "registry.json",
                 "ecosystem_config_path": tmp_path / "ecosystems.json"}
    if named_library:
        overrides["sketch_folder"] = root / "sketches"
        if config_cls is EnvGenConfig:
            overrides.update({f"{name}_folder": root / folder for name, folder in (
                ("tool", "tools"), ("research", "research"), ("judge", "judges"), ("temp", "temp"))})
    config = Gen.load_config(config_cls, run_yaml, **overrides)
    assert config.log_folder.resolve() == root / "logs" / domain
    assert config.report_folder.resolve() == root / "reports"


@pytest.mark.parametrize("config_cls", [ScenGenConfig, QueryGenConfig, GradeGenConfig, EnvGenConfig, EcoGenConfig])
def test_unified_run_yaml_shared_and_library_sections_reach_every_component(config_dir, config_cls):
    run_yaml = config_dir / "run.yaml"
    section = {
        ScenGenConfig: "scen_gen", EcoGenConfig: "eco_gen", EnvGenConfig: "env_gen",
        QueryGenConfig: "query_gen", GradeGenConfig: "grade_gen",
    }[config_cls]
    run_yaml.write_text(
        "shared:\n"
        "  model: openai\n"
        "  api_mode: chat_completions\n"
        "  temperature: 0.3\n"
        "  top_p: 0.8\n"
        "  presence_penalty: 0.4\n"
        "  frequency_penalty: 0.5\n"
        "  max_tokens: 9000\n"
        "  reasoning_effort: max\n"
        "  max_tokens_cap: 7000\n"
        "  effort_cap: medium\n"
        "  request_timeout: 60\n"
        "  idle_timeout: 15\n"
        "  connection_retry_delay: 0.2\n"
        "  connection_max_retries: 2\n"
        "  max_concurrent_agent_runs: 3\n"
        "  max_sdk_turns: 9\n"
        "  output_max_retries: 4\n"
        "  disable_web_tools: true\n"
        "  run_id: yaml-run-id\n"
        "library:\n"
        "  environment_config_path: custom/envs.json\n"
        "  ecosystem_config_path: custom/ecosystems.json\n"
        "  tool_folder: custom/tools\n"
        "  sketch_folder: custom/sketches\n"
        "  research_folder: custom/research\n"
        "  judge_folder: custom/judges\n"
        "  temp_folder: custom/temp\n"
        "  rejected_folder: custom/rejected\n"
        "  interface_folder: custom/interface\n"
        f"{section}:\n"
        "  output_max_retries: 4\n"
    )
    config = Gen.load_config(config_cls, run_yaml)
    assert config.model_alias(config.agent_names[0]) == "openai"
    assert config.api_mode == "chat_completions"
    assert config.idle_timeout == 15 and config.connection_retry_delay == 0.2
    assert config.connection_max_retries == 2 and config.max_concurrent_agent_runs == 3
    assert config.max_sdk_turns == 9 and config.output_max_retries == 4
    assert config.disable_web_tools is True and config.run_id == "yaml-run-id"
    if config_cls is not GradeGenConfig:
        assert config.environment_config_path == Path("custom/envs.json")
    gen = object.__new__(QueryGen)
    gen.config = config
    settings = gen.agent_model_settings(config.agent_names[0])
    assert settings.max_tokens == 7000
    assert settings.extra_body["reasoning_effort"] == "medium"
    assert settings.extra_args["timeout"] == 60
    assert settings.temperature == 0.3 and settings.top_p == 0.8
    assert settings.presence_penalty == 0.4 and settings.frequency_penalty == 0.5


def test_unified_run_yaml_preserves_agent_overrides_and_caps_bound_them(config_dir):
    run_yaml = config_dir / "run.yaml"
    run_yaml.write_text(
        "shared:\n"
        "  model: openai\n"
        "  max_tokens: 6000\n"
        "  reasoning_effort: low\n"
        "query_gen:\n"
        "  agent_settings:\n"
        "    design: {model: deepseek, effort: max, max_tokens: 16000}\n"
    )
    gen = object.__new__(QueryGen)
    gen.config = Gen.load_config(QueryGenConfig, run_yaml)
    assert gen.config.model_alias("design") == "deepseek"
    assert gen.config.model_alias("propose") == "openai"
    design, propose = gen.agent_model_settings("design"), gen.agent_model_settings("propose")
    assert design.max_tokens == 16000 and design.extra_body["reasoning_effort"] == "max"
    assert propose.max_tokens == 6000 and propose.extra_body["reasoning_effort"] == "low"

    capped = Gen.load_config(QueryGenConfig, run_yaml, max_tokens_cap=8000, effort_cap="medium")
    gen.config = capped
    design = gen.agent_model_settings("design")
    assert design.max_tokens == 8000 and design.extra_body["reasoning_effort"] == "medium"


def test_nested_ecosystem_environment_loader_inherits_unified_run_yaml(config_dir):
    run_yaml = config_dir / "run.yaml"
    run_yaml.write_text(
        "shared:\n"
        "  model: openai\n"
        "  max_tokens_cap: 8000\n"
        "  effort_cap: medium\n"
        "  request_timeout: 70\n"
        "library:\n"
        "  sketch_folder: library/sketches\n"
        "  tool_folder: library/tools\n"
        "  research_folder: library/research\n"
        "  judge_folder: library/judges\n"
        "env_gen:\n"
        "  agent_settings:\n"
        "    code: {max_tokens: 16000, effort: max}\n"
        "eco_gen:\n"
        "  enable_envs_extension: true\n"
    )
    eco = object.__new__(EcoGen)
    eco.config = Gen.load_config(EcoGenConfig, run_yaml)
    env_config = eco._env_config()
    assert eco.config.env_gen_config_path == run_yaml
    assert eco.config.model == env_config.model == "openai"
    assert eco.config.request_timeout == env_config.request_timeout == 70
    assert env_config.sketch_folder == eco.config.sketch_folder == Path("library/sketches")
    assert env_config.evolve is False
    env = object.__new__(EnvGen)
    env.config = env_config
    settings = env.agent_model_settings("code")
    assert settings.max_tokens == 8000 and settings.extra_body["reasoning_effort"] == "medium"


def test_unified_run_yaml_ignores_obsolete_generation_environment_variables(config_dir, monkeypatch):
    run_yaml = config_dir / "run.yaml"
    run_yaml.write_text(
        "shared:\n  model: deepseek\n  request_timeout: 10\n"
        "query_gen:\n  model: internal\n  api_mode: chat_completions\n  request_timeout: 20\n"
    )
    for name, value in {
        "GEN_MODEL": "openai", "GEN_MODEL_FAMILY": "responses",
        "GEN_FREQUENCY_PENALTY": "0.7", "GEN_PRESENCE_PENALTY": "0.8",
        "GEN_MAX_TOKENS_CAP": "4096", "GEN_EFFORT_CAP": "low",
        "GEN_MAX_CONCURRENT_REQUESTS": "1", "GEN_CONNECTION_MAX_RETRIES": "0",
        "GEN_REQUEST_TIMEOUT": "30", "GEN_IDLE_TIMEOUT": "40",
    }.items():
        monkeypatch.setenv(name, value)
    config = Gen.load_config(QueryGenConfig, run_yaml)
    assert config.model_alias("design") == "internal" and config.api_mode == "chat_completions"
    assert config.request_timeout == 20 and config.idle_timeout == 300
    assert config.max_tokens_cap is None and config.effort_cap is None
    assert config.max_concurrent_agent_runs == 4 and config.connection_max_retries == 5
    settings_gen = object.__new__(QueryGen)
    settings_gen.config = config
    settings = settings_gen.agent_model_settings("design")
    assert settings.presence_penalty == settings.frequency_penalty == 0


def test_unified_run_yaml_runner_and_section_options_and_validation(config_dir):
    run_yaml = config_dir / "run.yaml"
    run_yaml.write_text(
        "runner:\n"
        "  num_batches: 4\n"
        "  concurrency: 2\n"
        "  save_folder: exp_tasks\n"
        "  batch_timeout: 120\n"
        "  batch_soft_timeout: 90\n"
        "  health_url: http://localhost:8000/health\n"
        "env_gen:\n"
        "  num_envs: 3\n"
        "  concurrency: 5\n"
        "eco_gen:\n"
        "  count: 2\n"
    )
    runner = Gen.load_runner_config(run_yaml)
    assert runner == RunnerConfig(
        num_batches=4, concurrency=2, save_folder=Path("exp_tasks"),
        batch_timeout=120.0, batch_soft_timeout=90.0,
        health_url="http://localhost:8000/health",
    )
    assert Gen.load_section_runner_options(run_yaml, "env_gen") == {"num_envs": 3, "concurrency": 5}
    assert Gen.load_section_runner_options(run_yaml, "eco_gen") == {"count": 2}
    # Section-runner keys must not leak or fail EnvGenConfig/EcoGenConfig validation
    assert isinstance(Gen.load_config(EnvGenConfig, run_yaml), EnvGenConfig)
    assert isinstance(Gen.load_config(EcoGenConfig, run_yaml), EcoGenConfig)

    run_yaml.write_text("shared:\n  model: deepseek\nunknown_section:\n  foo: 1\n")
    with pytest.raises(ValueError, match="unknown run.yaml sections"):
        Gen.load_config(GenConfig, run_yaml)

    run_yaml.write_text("env_gen:\n  expected_name: Portal\n")
    with pytest.raises(ValueError, match="internal-only fields"):
        Gen.load_config(EnvGenConfig, run_yaml)


def test_web_config_flag_controls_actual_tool_selection(monkeypatch):
    from src.utils import agent_tools

    monkeypatch.setattr(agent_tools, "ANYSEARCH_API_KEY", "test-search-key")
    monkeypatch.setenv("GEN_DISABLE_WEB_TOOLS", "1")
    tool = agent_tools.search
    assert agent_tools.web_enabled() and agent_tools.web_tools(tool) == [tool]
    assert agent_tools.web_tools(tool, disabled=True) == []
    monkeypatch.setattr(agent_tools, "ANYSEARCH_API_KEY", None)
    assert not agent_tools.web_enabled() and agent_tools.web_tools(tool) == []


def test_run_id_from_yaml_reaches_provenance_without_cache_leaks(config_dir, monkeypatch):
    from src.utils import provenance

    monkeypatch.setenv("GEN_RUN_ID", "obsolete-environment-run")
    monkeypatch.setattr(provenance, "_git", lambda *_args: None)
    clear_cache = provenance._run_record.cache_clear
    clear_cache()
    try:
        for name in ("yaml-first", "yaml-second"):
            run_yaml = config_dir / f"{name}.yaml"
            run_yaml.write_text(f"shared:\n  run_id: {name}\n")
            cfg = Gen.load_config(GenConfig, run_yaml)
            record = provenance.run_record(cfg.run_id)
            assert record["run_id"] == provenance.run_id(cfg.run_id) == name
            assert provenance.run_record(cfg.run_id) == record
        assert provenance.run_id() not in {"yaml-first", "yaml-second", "obsolete-environment-run"}
    finally:
        clear_cache()




@pytest.mark.parametrize("payload", ["api_mode: Native", "api_mode: unknown", "model_family: Native"])
def test_removed_or_unknown_transport_settings_are_rejected(config_dir, payload):
    path = config_dir / "invalid.yaml"
    path.write_text(payload)
    with pytest.raises(ValueError):
        Gen.load_config(GenConfig, path)


def test_api_mode_is_not_a_per_agent_override():
    with pytest.raises(ValueError):
        QueryGenConfig(agent_settings={"design": {"api_mode": "responses"}})


@pytest.mark.parametrize("api_mode", ["chat_completions", "responses"])
def test_component_api_mode_overrides_shared_transport(config_dir, api_mode):
    shared = "responses" if api_mode == "chat_completions" else "chat_completions"
    path = config_dir / "run.yaml"
    path.write_text(
        f"shared:\n  model: openai\n  api_mode: {shared}\n"
        f"query_gen:\n  api_mode: {api_mode}\n"
        "  agent_settings:\n    design: {model: deepseek, effort: low, max_tokens: 8192}\n"
    )
    query = Gen.load_config(QueryGenConfig, path)
    assert query.api_mode == api_mode and query.model_alias("design") == "deepseek"
    assert query.agent_settings["design"] == {"model": "deepseek", "effort": "low", "max_tokens": 8192}
    assert Gen.load_config(GradeGenConfig, path).api_mode == shared


@pytest.mark.parametrize("payload", ["false", "0", "[]"])
def test_runner_loader_rejects_nonmapping_section(config_dir, payload):
    path = config_dir / "run.yaml"
    path.write_text(f"runner: {payload}\n")
    with pytest.raises(ValueError, match="YAML mapping"):
        Gen.load_runner_config(path)


@pytest.mark.parametrize("section", ["env_gen", "eco_gen"])
@pytest.mark.parametrize("payload", ["false", "0", "[]"])
def test_section_runner_loader_rejects_nonmapping_section(config_dir, section, payload):
    path = config_dir / "run.yaml"
    path.write_text(f"{section}: {payload}\n")
    with pytest.raises(ValueError, match="YAML mapping"):
        Gen.load_section_runner_options(path, section)


@pytest.mark.parametrize("identifier", ["experiment/one", "../outside", "/absolute", "experiment\\one", "run\x00id"])
def test_configured_run_id_must_be_one_filename_component(identifier):
    with pytest.raises(ValueError, match="run_id"):
        GenConfig(run_id=identifier)


def test_process_provenance_stays_stable_across_many_configured_runs(monkeypatch):
    from src.utils import provenance

    monkeypatch.setattr(provenance, "_git", lambda *_args: None)
    timestamps = iter(f"T{index}" for index in range(30))
    monkeypatch.setattr(provenance, "utc_now", lambda: next(timestamps))
    provenance._run_record.cache_clear()
    try:
        implicit = provenance.run_record()
        first = provenance.run_record("first")
        for index in range(20):
            provenance.run_record(f"experiment-{index}")
        assert provenance.run_record() == implicit
        assert provenance.run_record("first") == first
    finally:
        provenance._run_record.cache_clear()


def test_resuming_same_folder_with_new_configured_id_keeps_previous_attempt(tmp_path, monkeypatch):
    import json
    from src.utils import provenance

    monkeypatch.setattr(provenance, "_git", lambda *_args: None)
    path = tmp_path / "run.json"
    with provenance.recorded("querygen", GenConfig(run_id="first"), record_path=path) as record:
        record.update(outcome="failed", error_type="ValueError", error_message="old error")
    with provenance.recorded("querygen", GenConfig(run_id="second"), record_path=path):
        current = json.loads(path.read_text())
        assert current["run_id"] == "second"
        assert "outcome" not in current and "error_type" not in current
        assert current["attempts"][-1]["run_id"] == "first"
        assert current["attempts"][-1]["error_message"] == "old error"
    finished = json.loads(path.read_text())
    assert finished["run_id"] == "second" and finished["outcome"] == "completed"


@pytest.mark.asyncio
async def test_configured_run_id_reaches_environment_termination_artifacts(tmp_path):
    import json
    import logging
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from src.gen.env_gen import EnvGenContext

    library = tmp_path / "library"
    config = EnvGenConfig(run_id="yaml-environment", **{
        f"{name}_folder": library / name
        for name in ("tool", "sketch", "research", "judge", "temp", "rejected")
    })
    gen = object.__new__(EnvGen)
    gen.config = config
    gen.tool_manager = SimpleNamespace(unregister_server=lambda _name: None)
    gen.context_manager = SimpleNamespace(close_session=lambda _identifier: None)
    gen.logger = SimpleNamespace(logger=logging.getLogger(__name__))
    gen.dump_log = AsyncMock(return_value=None)
    context = EnvGenContext(config=config, id="environment-operation", env_name="Portal")
    await gen.terminate(context)
    report = json.loads(Path(gen.last_report).read_text())
    assert report["run_id"] == "yaml-environment"
    judgments = list(config.rejected_folder.glob("*.judge.json"))
    assert len(judgments) == 1 and "yaml-environment" in judgments[0].name
    assert json.loads(judgments[0].read_text())["run_id"] == "yaml-environment"


def test_decomposition_guard_uses_configured_run_id(tmp_path):
    import json

    gen = object.__new__(EnvGen)
    gen.config = EnvGenConfig(run_id="yaml-decompose", tool_folder=tmp_path / "tools", **{
        f"{name}_folder": tmp_path / name for name in ("sketch", "research", "judge", "temp", "rejected")
    })
    history = gen._evolution_path("Portal")
    history.parent.mkdir(parents=True, exist_ok=True)
    history.write_text(json.dumps({"revisions": [{"action": "decompose", "run_id": "yaml-decompose"}]}))
    assert gen._decomposed_this_run("Portal")
    gen.config.run_id = "another-run"
    assert not gen._decomposed_this_run("Portal")

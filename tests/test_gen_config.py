"""Shared Gen defaults and child overrides preserve actual agent settings."""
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
    for name in (
        "GEN_MODEL", "GEN_MODEL_FAMILY", "GEN_FREQUENCY_PENALTY", "GEN_PRESENCE_PENALTY",
        "GEN_MAX_TOKENS_CAP", "GEN_EFFORT_CAP", "GEN_MAX_CONCURRENT_REQUESTS",
        "GEN_CONNECTION_MAX_RETRIES", "GEN_REQUEST_TIMEOUT", "GEN_IDLE_TIMEOUT",
    ):
        monkeypatch.delenv(name, raising=False)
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
    monkeypatch.setenv("GEN_REQUEST_TIMEOUT", "30")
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


@pytest.mark.parametrize("config_cls", [ScenGenConfig, QueryGenConfig, GradeGenConfig, EnvGenConfig])
def test_process_model_override_keeps_shared_yaml_unchanged(config_dir, monkeypatch, config_cls):
    parent = config_dir / "gen.yaml"
    parent.write_text("model: deepseek\nmodel_family: Native\n")
    path = config_dir / "child.yaml"
    path.write_text("")
    monkeypatch.setenv("GEN_MODEL", "openai")
    monkeypatch.setenv("GEN_MODEL_FAMILY", "responses")
    config = Gen.load_config(config_cls, path)
    assert config.model == "openai" and config.model_family == "responses"
    assert Gen.load_config(config_cls, path, model="deepseek").model == "deepseek"
    assert parent.read_text() == "model: deepseek\nmodel_family: Native\n"


def test_hpc4_deepseek_requires_its_own_api_key(monkeypatch):
    monkeypatch.setenv("HPC4_DEEPSEEK_MODEL", "deepseek-test")
    monkeypatch.setenv("HPC4_DEEPSEEK_BASE_URL", "http://localhost:8787/v1")
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated-test-key")
    monkeypatch.delenv("DS_API_KEY", raising=False)
    gen = object.__new__(QueryGen)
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
    from src.tools.tool_template import get_template
    gen.template = get_template("Native")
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


@pytest.mark.parametrize("payload", ["[]", "false", "0", "agent_settings: []", "max_retries: 3"])
def test_invalid_or_obsolete_child_config_is_rejected(config_dir, payload):
    path = config_dir / "child.yaml"
    path.write_text(payload)
    with pytest.raises(ValueError):
        Gen.load_config(QueryGenConfig, path)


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
    from src.tools.tool_template import get_template

    gen = object.__new__(EcoGen)
    gen.config = EcoGenConfig(
        agent_settings={"ecosystem": {"effort": "low", "max_tokens": 8192}},
    )
    gen.template = get_template("Native")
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
    config_path = Path(__file__).resolve().parents[1] / "configs/gen/gen.yaml"
    monkeypatch.chdir(tmp_path)
    root = tmp_path / ("named_library" if named_library else "envs_verified")
    overrides = {"environment_config_path": tmp_path / "registry.json",
                 "ecosystem_config_path": tmp_path / "ecosystems.json"}
    if config_cls is EcoGenConfig:
        overrides["env_gen_config_path"] = config_path
    if named_library:
        overrides["sketch_folder"] = root / "sketches"
        if config_cls is EnvGenConfig:
            overrides.update({f"{name}_folder": root / folder for name, folder in (
                ("tool", "tools"), ("research", "research"), ("judge", "judges"), ("temp", "temp"))})
    config = Gen.load_config(config_cls, config_path, **overrides)
    assert config.log_folder.resolve() == root / "logs" / domain
    assert config.report_folder.resolve() == root / "reports"


@pytest.mark.parametrize("config_cls", [
    ScenGenConfig, QueryGenConfig, GradeGenConfig, EcoGenConfig, EnvGenConfig,
])
@pytest.mark.parametrize("model", ["deepseek", "deepseek-pro"])
def test_canonical_generation_uses_high_effort_for_every_agent(monkeypatch, config_cls, model):
    monkeypatch.delenv("GEN_REASONING_EFFORT", raising=False)
    monkeypatch.delenv("GEN_EFFORT_CAP", raising=False)
    gen_yaml = Path(__file__).resolve().parents[1] / "configs/gen/gen.yaml"
    config = Gen.load_config(config_cls, gen_yaml, model=model)
    assert config.reasoning_effort == "high"
    assert config.max_concurrent_agent_runs == 4
    gen = object.__new__(QueryGen)
    gen.config = config
    if config_cls is QueryGenConfig:
        assert gen.agent_model_settings("review").max_tokens == 98304
        assert gen.agent_model_settings("forward_judge").max_tokens == 65536
    for name in config.agent_names:
        settings = gen.agent_model_settings(name)
        assert settings.extra_body["reasoning_effort"] == "high", (config_cls.__name__, name)
        assert settings.extra_body["enable_thinking"] is True


def test_canonical_gen_yaml_points_all_stages_at_envs_verified_and_toolagent_data_tasks(monkeypatch):
    for name in (
        "GEN_MODEL", "GEN_MODEL_FAMILY", "GEN_FREQUENCY_PENALTY", "GEN_PRESENCE_PENALTY",
        "GEN_MAX_TOKENS_CAP", "GEN_EFFORT_CAP", "GEN_MAX_CONCURRENT_REQUESTS",
        "GEN_CONNECTION_MAX_RETRIES", "GEN_REQUEST_TIMEOUT", "GEN_IDLE_TIMEOUT",
    ):
        monkeypatch.delenv(name, raising=False)
    repo = Path(__file__).resolve().parents[1]
    gen_yaml = repo / "configs/gen/gen.yaml"
    assert sorted(p.name for p in (repo / "configs/gen").iterdir()) == ["gen.yaml"]
    assert {"eval_ds41.yaml", "eval_qwen9b.yaml"} == {p.name for p in (repo / "configs/eval").glob("*.yaml")}
    assert not (repo / "configs/environment_builtin_config.json").exists()

    env_cfg = Gen.load_config(EnvGenConfig, gen_yaml)
    eco_cfg = Gen.load_config(EcoGenConfig, gen_yaml)
    scen_cfg = Gen.load_config(ScenGenConfig, gen_yaml)
    query_cfg = Gen.load_config(QueryGenConfig, gen_yaml)
    grade_cfg = Gen.load_config(GradeGenConfig, gen_yaml)
    runner_cfg = Gen.load_runner_config(gen_yaml)

    for cfg in (env_cfg, eco_cfg, scen_cfg, query_cfg, grade_cfg):
        assert Path(cfg.environment_config_path) == Path("configs/environment_config.json")
        assert cfg.model == "deepseek" and cfg.model_family == "Native"
    for cfg in (env_cfg, eco_cfg, scen_cfg):
        assert Path(cfg.ecosystem_config_path) == Path("configs/ecosystem_config.json")
        assert Path(cfg.sketch_folder) == Path("envs_verified/sketches")
    assert Path(env_cfg.tool_folder) == Path("envs_verified/tools")
    assert Path(env_cfg.research_folder) == Path("envs_verified/research")
    assert Path(env_cfg.judge_folder) == Path("envs_verified/judges")
    assert Path(env_cfg.temp_folder) == Path("envs_verified/temp")
    assert Path(env_cfg.rejected_folder) == Path("envs_verified/rejected")
    assert Path(eco_cfg.interface_folder) == Path("envs_verified/interface")
    assert Path(eco_cfg.env_gen_config_path) == gen_yaml
    assert env_cfg.evolve is False and eco_cfg.enable_envs_extension is False
    assert query_cfg.max_designs == 5
    assert runner_cfg == RunnerConfig(
        num_batches=1, concurrency=3,
        save_folder=Path("../ToolAgent-data/tasks/tasks_20261213_verified"),
        ecosystem_probability=0.0, batch_timeout=None, batch_soft_timeout=None, health_url=None,
    )
    assert Gen.load_section_runner_options(gen_yaml, "env_gen") == {"num_envs": 1, "concurrency": 2}
    assert Gen.load_section_runner_options(gen_yaml, "eco_gen") == {"count": 1}


def test_nested_ecosystem_environment_loader_inherits_unified_gen_yaml(config_dir):
    gen_yaml = config_dir / "gen.yaml"
    gen_yaml.write_text(
        "shared:\n"
        "  model: openai\n"
        "  model_family: Native\n"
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
    eco.config = Gen.load_config(EcoGenConfig, gen_yaml)
    env_config = eco._env_config()
    assert Path(eco.config.env_gen_config_path) == gen_yaml
    assert eco.config.model == env_config.model == "openai"
    assert eco.config.request_timeout == env_config.request_timeout == 70
    assert env_config.sketch_folder == eco.config.sketch_folder == Path("library/sketches")
    assert env_config.evolve is False
    env = object.__new__(EnvGen)
    env.config = env_config
    from src.tools.tool_template import get_template
    env.template = get_template("Native")
    settings = env.agent_model_settings("code")
    assert settings.max_tokens == 8000 and settings.extra_body["reasoning_effort"] == "medium"

    # A standalone stage YAML next to a unified gen.yaml inherits shared and library defaults.
    stage_yaml = config_dir / "custom_scen.yaml"
    stage_yaml.write_text("max_phases: 2\n")
    scen = Gen.load_config(ScenGenConfig, stage_yaml)
    assert scen.model == "openai" and scen.max_phases == 2
    assert scen.sketch_folder == Path("library/sketches")


def test_unified_gen_yaml_runner_and_section_options_and_validation(config_dir):
    gen_yaml = config_dir / "gen.yaml"
    gen_yaml.write_text(
        "runner:\n"
        "  num_batches: 4\n"
        "  concurrency: 2\n"
        "  save_folder: exp_tasks\n"
        "  ecosystem_probability: 0.25\n"
        "  batch_timeout: auto\n"
        "  batch_soft_timeout: 90\n"
        "  health_url: http://localhost:8000/health\n"
        "env_gen:\n"
        "  num_envs: 3\n"
        "  concurrency: 5\n"
        "eco_gen:\n"
        "  count: 2\n"
    )
    runner = Gen.load_runner_config(gen_yaml)
    assert runner == RunnerConfig(
        num_batches=4, concurrency=2, save_folder=Path("exp_tasks"),
        ecosystem_probability=0.25, batch_timeout="auto", batch_soft_timeout=90.0,
        health_url="http://localhost:8000/health",
    )
    assert Gen.load_section_runner_options(gen_yaml, "env_gen") == {"num_envs": 3, "concurrency": 5}
    assert Gen.load_section_runner_options(gen_yaml, "eco_gen") == {"count": 2}
    assert isinstance(Gen.load_config(EnvGenConfig, gen_yaml), EnvGenConfig)
    assert isinstance(Gen.load_config(EcoGenConfig, gen_yaml), EcoGenConfig)

    gen_yaml.write_text("shared:\n  model: deepseek\nunknown_section:\n  foo: 1\n")
    with pytest.raises(ValueError, match="unknown gen.yaml sections"):
        Gen.load_config(GenConfig, gen_yaml)

    gen_yaml.write_text("env_gen:\n  expected_name: Portal\n")
    with pytest.raises(ValueError, match="internal-only fields"):
        Gen.load_config(EnvGenConfig, gen_yaml)


def test_tool_manager_registers_builtins_from_code_without_config_file(tmp_path, monkeypatch):
    from src.tools.tool_manager import ToolManager

    monkeypatch.chdir(tmp_path)
    manager = ToolManager(check_determinism=False)
    try:
        assert manager.builtin_servers == ["Author", "Clock"]
        assert manager.servers == []
    finally:
        manager.shutdown()

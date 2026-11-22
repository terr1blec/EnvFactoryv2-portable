"""Shared Gen defaults and child overrides preserve actual agent settings."""
from pathlib import Path

import pytest

from src.gen import Gen, GenConfig
from src.gen.env_gen import EnvGenConfig
from src.gen.eco_gen import EcoGenConfig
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


def test_env_agent_overrides_retain_distinct_default_token_budgets(config_dir):
    path = config_dir / "env.yaml"
    path.write_text("agent_settings:\n  code: {effort: low}\n")
    config = Gen.load_config(EnvGenConfig, path)
    assert config.agent_settings["code"] == {"effort": "low", "max_tokens": 262144}
    assert config.agent_settings["judge"]["max_tokens"] == 65536
    direct = EnvGenConfig(agent_settings={"code": {"effort": "none"}})
    assert direct.agent_settings["code"]["max_tokens"] == 262144
    assert direct.agent_settings["judge"]["max_tokens"] == 65536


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


def test_contrast_model_is_owned_by_querygen(config_dir):
    gen = object.__new__(QueryGen)
    gen.config = QueryGenConfig(model="deepseek", agent_settings={"contrast": {"model": "openai"}})
    loaded = []
    gen._load_model = lambda alias, **kwargs: loaded.append(alias) or alias
    gen.load_models()
    assert loaded == ["deepseek"] * 6 + ["openai"]
    assert gen.contrast_model == "openai"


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


@pytest.mark.parametrize("config_cls,filename,domain", [
    (EnvGenConfig, "env_gen.yaml", "environments"),
    (EcoGenConfig, "eco_gen.yaml", "ecosystem"),
])
@pytest.mark.parametrize("named_library", [False, True])
def test_base_configs_derive_artifact_paths_from_the_selected_library(
        tmp_path, monkeypatch, config_cls, filename, domain, named_library):
    config_folder = Path(__file__).resolve().parents[1] / "configs/gen"
    config_path = config_folder / filename
    monkeypatch.chdir(tmp_path)
    root = tmp_path / ("named_library" if named_library else "envs_new")
    overrides = {"environment_config_path": tmp_path / "registry.json",
                 "ecosystem_config_path": tmp_path / "ecosystems.json"}
    if config_cls is EcoGenConfig:
        overrides["env_gen_config_path"] = config_folder / "env_gen.yaml"
    if named_library:
        overrides["sketch_folder"] = root / "sketches"
        if config_cls is EnvGenConfig:
            overrides.update({f"{name}_folder": root / folder for name, folder in (
                ("tool", "tools"), ("research", "research"), ("judge", "judges"), ("temp", "temp"))})
    config = Gen.load_config(config_cls, config_path, **overrides)
    assert config.log_folder.resolve() == root / "logs" / domain
    assert config.report_folder.resolve() == root / "reports"


def test_generic_generation_entrypoints_share_the_current_library(config_dir, monkeypatch):
    from scripts.gen import run_ecogen, run_envgen, run_gen

    root = Path(__file__).resolve().parents[1]
    monkeypatch.chdir(root)
    args = run_gen.parser().parse_args([])
    environment = run_envgen.build_config(None, None)
    pipeline = Gen.load_config(EnvGenConfig, args.env_config)
    ecosystem = run_ecogen.load_settings(run_ecogen.parser().parse_args([]))
    scenario = Gen.load_config(ScenGenConfig, root / "configs/gen/scen_gen.yaml")
    common = Gen.load_config(GenConfig, root / "configs/gen/gen.yaml")

    assert args.env_config == root / "configs/gen/env_gen.yaml"
    assert args.eco_config == root / "configs/gen/eco_gen.yaml"
    for config in (environment, pipeline, ecosystem, scenario):
        assert config.environment_config_path == Path("configs/environment_config.json")
        assert config.ecosystem_config_path == Path("configs/ecosystem_config.json")
        assert config.sketch_folder == Path("envs_new/sketches")
        assert config.model == common.model and config.model_family == common.model_family
        assert config.max_sdk_turns == common.max_sdk_turns
        assert config.max_concurrent_agent_runs == common.max_concurrent_agent_runs
    assert environment.tool_folder == pipeline.tool_folder == Path("envs_new/tools")
    assert not environment.evolve and not pipeline.evolve
    assert environment.max_tools == pipeline.max_tools == 30
    assert environment.max_guidelines == pipeline.max_guidelines == 8
    assert ecosystem.concurrency == 2 and ecosystem.max_env_retries == 1
    assert scenario.seed == 30 and scenario.max_phases == 3
    assert list(ecosystem.catalog_paths) == ["docs/2026-11-11/config_archive/ecosystem_config.json"]
    assert all(Path(path).is_file() for path in ecosystem.catalog_paths)
    assert not list((root / "configs").rglob("*_new.*"))
    assert not list((root / "configs").rglob("*_v[0-9]*.*"))

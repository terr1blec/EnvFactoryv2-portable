"""Shared Gen defaults and child overrides preserve actual agent settings."""

from dataclasses import fields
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
    names = {f.name for f in fields(config)}
    assert "environment_config_path" in names
    assert not any(name.endswith("_model") for name in names)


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
    assert "contrast_model" not in {f.name for f in fields(GradeGenConfig)}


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


def test_shipped_configs_share_one_model_and_preserve_stage_controls(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    for name in ("GEN_MODEL_FAMILY", "GEN_MAX_TOKENS_CAP", "GEN_EFFORT_CAP", "GEN_IDLE_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)
    configs = {
        cls.__name__: Gen.load_config(cls, root / "configs/gen" / name)
        for cls, name in (
            (ScenGenConfig, "scen_gen.yaml"), (QueryGenConfig, "query_gen.yaml"),
            (GradeGenConfig, "grade_gen.yaml"), (EnvGenConfig, "env_gen.yaml"),
            (EcoGenConfig, "eco_gen.yaml"),
        )
    }
    assert all(config.model == "deepseek" and config.max_tokens_cap is None
               and config.effort_cap is None for config in configs.values())
    assert all(config.environment_config_path == Path("configs/environment_config.json")
               for config in configs.values())
    assert configs["ScenGenConfig"].max_phases == 3
    assert configs["ScenGenConfig"].idle_timeout == 1200
    assert configs["QueryGenConfig"].max_repairs == 1
    assert configs["QueryGenConfig"].max_task_evolve == 1
    assert configs["GradeGenConfig"].output_max_retries == 4
    assert configs["EnvGenConfig"].max_iterations == 10 and configs["EnvGenConfig"].evolve
    assert configs["EnvGenConfig"].evolve_mode == "publish"
    assert configs["EnvGenConfig"].idle_timeout == 1200

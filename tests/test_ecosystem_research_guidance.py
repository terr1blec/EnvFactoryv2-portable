"""Optional Design research targets survive persistence and reach only their member's Research."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen.eco_gen import EcoGen, EcoGenContext
from src.gen.eco_gen.registry import handoff_fingerprint, load_ecosystems, save_ecosystems, validate_ecosystem
from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenContext, EnvGenMode, EnvGenState, REPORT_SECTIONS
from src.gen.env_gen.instructions import get_draft_agent_instructions, get_research_agent_instructions
from tests.test_ecosystem_development import builds, gen, spec
import src.gen.env_gen as env_module


@pytest.mark.parametrize("guidance", [None, [], "Read a repo", {"Unknown": "Read tools"},
    {"New": " "}, {"New": 1}])
def test_research_targets_reject_malformed_or_unknown_members(guidance):
    with pytest.raises(ValueError, match="research_guidance"):
        validate_ecosystem({**spec(), "research_guidance": guidance})


def test_research_targets_roundtrip_without_changing_business_receipt(tmp_path):
    original = spec()
    directed = validate_ecosystem({**original, "research_guidance": {"New": "  Read source and tests.  "}})
    assert directed["research_guidance"] == {"New": "Read source and tests."}
    assert handoff_fingerprint(original) == handoff_fingerprint(directed)
    path = tmp_path / "ecosystems.json"
    save_ecosystems(path, {directed["name"]: directed})
    assert load_ecosystems(path)[directed["name"]] == directed
    assert "research_guidance" not in validate_ecosystem(original)
    assert "research_guidance" not in validate_ecosystem({**original, "research_guidance": {}})


@pytest.mark.asyncio
async def test_design_keeps_optional_member_research_targets(gen):
    proposed = {**spec(), "environments": {"New": "Owns payroll."},
        "facts": "Iowa; America/Chicago; summer 2026; USD", "initial_time": "2026-07-20T14:00:00Z",
        "research_guidance": {"New": "Inspect AutomationBench HR state, tools and tests."}}
    gen.design_agent = SimpleNamespace(name="Design")
    gen._run_stage = AsyncMock(return_value={"ecosystem": proposed})
    assert await EcoGen.design.__wrapped__(gen, EcoGenContext("design"), {}, []) == validate_ecosystem(proposed)


@pytest.mark.asyncio
async def test_build_keeps_member_targets_isolated_and_stable_across_retries(gen, monkeypatch):
    gen._env_config().research_guidance = "Use primary implementation sources."
    shared = {**spec(), "research_guidance": {
        "Existing": "Existing-only target", "New": "New-only AutomationBench target"}}
    calls = builds(gen, monkeypatch, [None, "New"])
    await gen.build_environments(shared)
    assert len(calls) == 2
    for config in calls:
        assert config.research_guidance == "Use primary implementation sources.\n\nNew-only AutomationBench target"
        assert "Existing-only" not in config.research_guidance
        assert "AutomationBench target" not in config.environment_guidance
    assert gen._env_config().research_guidance == "Use primary implementation sources."


@pytest.mark.asyncio
async def test_match_preserves_saved_targets_instead_of_accepting_model_rewrites(gen):
    old = {**spec(), "environments": {"Existing": "Owns enrollment."},
           "research_guidance": {"Existing": "Keep this saved source."}}
    proposed = {**spec(), "research_guidance": {"New": "Model-invented target"}}
    gen.match_agent = SimpleNamespace(name="Match")
    gen._run_stage = AsyncMock(return_value={"match": {"matches": [proposed], "reason": "Same campus"}})
    result = await EcoGen.match.__wrapped__(gen, EcoGenContext("match"), "New", {"Campus": old})
    assert result["matches"][0]["research_guidance"] == old["research_guidance"]


def test_extension_restores_omitted_saved_targets_and_rejects_rewrites():
    old = {**spec(), "environments": {"Existing": "Owns enrollment."},
           "research_guidance": {"Existing": "Saved target"}}
    proposed = {**spec(), "handoffs": [{"producer": "New", "recipient": "Existing"}],
                "research_guidance": {"New": "New target"}}
    result = EcoGen._extension_spec(old, deepcopy(proposed))
    assert result["research_guidance"] == {"Existing": "Saved target", "New": "New target"}
    proposed["research_guidance"]["Existing"] = "Rewrite"
    with pytest.raises(AssertionError, match="research_guidance"):
        EcoGen._extension_spec(old, proposed)


@pytest.mark.parametrize("value", [[], 1, {}])
def test_envgen_validates_research_guidance(value, tmp_path):
    with pytest.raises(ValueError, match="research_guidance"):
        EnvGenConfig(log_folder=tmp_path, research_guidance=value)


@pytest.mark.asyncio
@pytest.mark.parametrize("offline", [False, True])
async def test_research_receives_targets_without_promoting_them_to_draft_contract(tmp_path, monkeypatch, offline):
    config = EnvGenConfig(log_folder=tmp_path, environment_guidance="Build a sales operator workspace.",
                          research_guidance="Inspect AutomationBench Salesforce models and implementations.")
    env = EnvGen.__new__(EnvGen)
    env.config = config
    agent = SimpleNamespace(name="Research", clone=lambda **_: agent)
    env.research_agent = agent
    context = EnvGenContext(id="research", config=config)
    monkeypatch.setattr(env_module, "load_sketches_from_config", lambda *_: "No library")
    monkeypatch.setattr(env_module, "web_enabled", lambda: not offline)
    monkeypatch.setattr("src.gen.env_gen.instructions.web_enabled", lambda: not offline)
    report = "\n".join(f"## {heading}\nSource findings for this workflow." for heading in REPORT_SECTIONS[EnvGenMode.Real])

    async def run(_agent, **kwargs):
        prompt = kwargs["build_prompt"]()
        assert config.environment_guidance in prompt and config.research_guidance in prompt
        instructions = get_research_agent_instructions(SimpleNamespace(context=context), agent)
        assert "simulator may itself be the reproduction target" in instructions
        return {"research_report": report}

    env._run_stage = run
    assert await EnvGen.research.__wrapped__(env, context) == EnvGenState.Drafting
    assert context.offline_research is offline
    assert context.research_report == report
    draft = get_draft_agent_instructions(SimpleNamespace(context=context), agent)
    assert config.research_guidance not in draft and "# Directed Research" not in draft


def test_standalone_cli_supports_research_guidance():
    from scripts.gen.run_envgen import parser
    args = parser().parse_args(["--research-guidance", "Inspect reference state and tests"])
    assert args.research_guidance == "Inspect reference state and tests"


def test_existing_ecogen_cli_accepts_named_open_ended_direction(tmp_path):
    from scripts.gen.run_ecogen import load_settings, parser
    path = tmp_path / "eco.yaml"
    path.write_text("ecosystem_guidance: null\n")
    guidance = "Explore sales workflows; AutomationBench is an optional reference. Search and decide independently."
    args = parser().parse_args(["--config", str(path), "--ecosystem", "CedarSales",
                               "--ecosystem-guidance", guidance])
    assert args.ecosystem == "CedarSales"
    assert load_settings(args).ecosystem_guidance == guidance


@pytest.mark.parametrize("online", [False, True])
def test_design_can_search_independently_when_web_tools_are_available(gen, monkeypatch, online):
    import src.gen.eco_gen as eco_module
    monkeypatch.setattr(eco_module, "Agent", lambda **kwargs: SimpleNamespace(**kwargs))
    monkeypatch.setattr(eco_module, "web_tools", lambda *tools: list(tools) if online else [])
    gen.model = object()
    gen.agent_model_settings = lambda _: None
    gen.load_agents()
    assert eco_module.read_sketch in gen.design_agent.tools
    assert (eco_module.search in gen.design_agent.tools) is online
    assert (eco_module.extract in gen.design_agent.tools) is online

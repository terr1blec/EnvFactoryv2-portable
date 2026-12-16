"""Opt-in auth prompt/config regression coverage. No model or network calls."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen import Gen
import src.gen.env_gen as module
from src.gen.env_gen import EnvGen, EnvGenConfig, EnvGenContext, EnvGenMode, EnvGenState
from src.gen.env_gen import instructions, prompts
from src.gen.env_gen.grade import contract_hash, grade_source
from src.gen.env_gen.profiles import profile_metadata, render_profile_prompt, simulated_auth
from src.gen.env_gen.state import Verdict
from src.tools.tool_template import get_template
from tests.test_envgen_default_state import _FakeContextManager, _FakeToolManager


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return EnvGenConfig()


def _agent_config(config, *, revision_only=False):
    gen = object.__new__(EnvGen)
    gen.config = config
    gen.revision_only = revision_only
    gen.template = get_template("Native")
    for name in ("research", "draft", "code", "judge", "critique", "review"):
        setattr(gen, name + "_model", "offline-test-model")
    gen.load_agents()
    return gen


def test_config_opt_in_round_trips_through_yaml_replace_and_provenance(config, tmp_path):
    assert config.generation_profile is None
    path = tmp_path / "profile.yaml"
    path.write_text("env_gen:\n  generation_profile: simulated_auth\n")
    loaded = Gen.load_config(EnvGenConfig, path)
    member = replace(loaded, expected_name="MemberAccount")
    assert simulated_auth(member)
    assert asdict(member)["generation_profile"] == "simulated_auth"
    assert profile_metadata(member) == {"generation_profile": "simulated_auth"}
    assert profile_metadata(config) == {}


@pytest.mark.parametrize("value", ["", "default", "oauth", "SIMULATED_AUTH", True, [], {}])
def test_unknown_profile_fails_before_filesystem_side_effects(tmp_path, monkeypatch, value):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="generation_profile"):
        EnvGenConfig(generation_profile=value)
    assert list(tmp_path.iterdir()) == []


_TEMPLATES = [
    ("RESEARCH_AGENT_PROMPT_REAL", "research", EnvGenMode.Real),
    ("RESEARCH_AGENT_PROMPT_COMPLEX", "research", EnvGenMode.Complex),
    ("DRAFT_AGENT_PROMPT_REAL", "draft", EnvGenMode.Real),
    ("DRAFT_AGENT_PROMPT_COMPLEX", "draft", EnvGenMode.Complex),
    ("CODE_AGENT_PROMPT", "code", EnvGenMode.Real),
    ("AGENT_JUDGE_PROMPT", "judge", EnvGenMode.Real),
    ("AGENT_JUDGE_USER_PROMPT", "judge_rubric", EnvGenMode.Real),
    ("AGENT_REJUDGE_USER_PROMPT", "judge_rubric", EnvGenMode.Real),
    ("CRITIQUE_PROMPT", "maintenance", EnvGenMode.Real),
    ("EDIT_REVIEW_PROMPT", "maintenance", EnvGenMode.Real),
]


@pytest.mark.parametrize("name,stage,mode", _TEMPLATES)
def test_profile_rendering_is_local_and_default_is_byte_identical(config, name, stage, mode):
    original = getattr(prompts, name)
    default = replace(config, mode=mode)
    opted_in = replace(default, generation_profile="simulated_auth")
    assert render_profile_prompt(original, default, stage) is original
    rendered = render_profile_prompt(original, opted_in, stage)
    assert "simulated_auth" in rendered and rendered != original
    assert "ship no login, session, token, or password tools or state" not in rendered
    assert "Serve one signed-in operator:" not in rendered
    assert "One signed-in operator: caller-selected roles" not in rendered
    assert "acting_as" in rendered
    assert getattr(prompts, name) == original
    assert render_profile_prompt(original, default, stage) is original


@pytest.mark.parametrize("stage,name", [("research", "RESEARCH_AGENT_PROMPT_REAL"),
                                       ("draft", "DRAFT_AGENT_PROMPT_REAL"),
                                       ("code", "CODE_AGENT_PROMPT"),
                                       ("judge", "AGENT_JUDGE_PROMPT")])
def test_all_stages_retain_synthetic_authority_guards(config, stage, name):
    cfg = replace(config, generation_profile="simulated_auth")
    text = render_profile_prompt(getattr(prompts, name), cfg, stage)
    for clause in ("permits, but does not require", "user guidance", "synthetic fixture credentials",
                   "No live OAuth", "network requests", "host secret/keychain", "self.config",
                   "deterministically from state", "SAME authoritative environment", "No caller acting_as bypass",
                   "Requested scopes may narrow grants, never widen them", "current stored grants",
                   "refuse\n  atomically", "Revocation has immediate effect", "AUTHORING_POLICY"):
        assert clause in text


@pytest.mark.parametrize("mode", list(EnvGenMode))
def test_dynamic_research_and_draft_honor_profile_even_with_web_enabled(config, monkeypatch, mode):
    monkeypatch.setattr(instructions, "web_enabled", lambda: True)
    cfg = replace(config, mode=mode, generation_profile="simulated_auth")
    context = EnvGenContext(config=cfg, id="auth-profile", env_name="MemberAccount")
    wrapper = SimpleNamespace(context=context)
    research = instructions.get_research_agent_instructions(wrapper, None)
    draft = instructions.get_draft_agent_instructions(wrapper, None)
    assert "# No Web Access" in research
    assert "# Research profile handoff" in research
    assert "# Draft profile contract" in draft
    assert "AT MOST 30 tools and 10 entities" in draft
    assert "ship no login" not in draft


def test_profile_cannot_silently_render_a_drifted_access_clause(config):
    cfg = replace(config, generation_profile="simulated_auth")
    with pytest.raises(ValueError, match="exact access rule"):
        render_profile_prompt("changed draft template", cfg, "draft")
    with pytest.raises(ValueError, match="Unknown generation profile stage"):
        render_profile_prompt("template", cfg, "unknown")


@pytest.mark.parametrize("revision_only", [False, True])
def test_agent_loading_keeps_default_code_and_scopes_maintenance(config, monkeypatch, revision_only):
    monkeypatch.setattr(module, "web_tools", lambda *tools: list(tools))
    before = _agent_config(config, revision_only=revision_only)
    opted_in = _agent_config(replace(config, generation_profile="simulated_auth"), revision_only=revision_only)
    after = _agent_config(config, revision_only=revision_only)
    assert before.code_agent.instructions == after.code_agent.instructions == prompts.CODE_AGENT_PROMPT
    assert "# Code profile implementation" in opted_in.code_agent.instructions
    if revision_only:
        assert before.critique_agent.instructions == prompts.CRITIQUE_PROMPT
        assert before.review_agent.instructions == prompts.EDIT_REVIEW_PROMPT
        assert "# Profile-aware maintenance" in opted_in.critique_agent.instructions
        assert "# Profile-aware maintenance" in opted_in.review_agent.instructions
    else:
        assert len(before.research_agent.tools) == 5
        assert [tool.name for tool in opted_in.research_agent.tools] == ["read_sketch"]
        assert len(after.research_agent.tools) == 5


@pytest.mark.asyncio
async def test_research_controller_forces_offline_without_model_or_web_calls(config, monkeypatch):
    cfg = replace(config, generation_profile="simulated_auth", expected_name="MemberAccount")
    gen = _agent_config(cfg)
    monkeypatch.setattr(module, "web_enabled", lambda: True)
    sections = module.REPORT_SECTIONS[cfg.mode]
    report = "\n".join(f"## {section}\nSynthetic local fixture contract." for section in sections)

    async def stage(agent, **kwargs):
        assert [tool.name for tool in agent.tools] == ["read_sketch"]
        assert "MemberAccount" in kwargs["build_prompt"]()
        return {"research_report": report}

    gen._run_stage = stage
    context = EnvGenContext(config=cfg, id="research")
    assert await EnvGen.research.__wrapped__(gen, context) == EnvGenState.Drafting
    assert context.offline_research is True


@pytest.mark.asyncio
@pytest.mark.parametrize("rejudge", [False, True])
@pytest.mark.parametrize("profile", [None, "simulated_auth"])
async def test_real_judge_prompt_builders_use_profile_without_rewriting_evidence(config, profile, rejudge):
    gen = _agent_config(replace(config, generation_profile=profile))
    gen.tool_manager = _FakeToolManager({})
    gen.context_manager = _FakeContextManager()
    gen.logger = SimpleNamespace(reset_run=lambda *_: None, flush_run=lambda *_: None)
    gen._checks = AsyncMock(return_value=set())
    evidence = "One signed-in operator: caller-selected roles or `acting_as` permissions FAIL."
    context = EnvGenContext(config=gen.config, id="judge", env_name="MemberAccount",
                            code=f"# Quoted evidence: {evidence}")
    context.verdict = Verdict() if rejudge else None
    captured = []

    class Captured(Exception):
        pass

    async def run(*args, input, **kwargs):
        captured.append(input)
        raise Captured

    gen._run_agent = run
    with pytest.raises(Captured):
        await gen.judge(context)
    assert len(captured) == 1
    user_prompt = captured[0]
    assert f"# Quoted evidence: {evidence}" in user_prompt
    assert ("# Judge profile audit" in context.judge_prompt) is bool(profile)
    assert ("selected synthetic auth under simulated_auth is valid" in user_prompt) is bool(profile)
    assert ("# Re-verification Instruction" in user_prompt) is rejudge


@pytest.mark.asyncio
@pytest.mark.parametrize("profile", [None, "simulated_auth"])
async def test_static_grade_records_profile_contract_and_separates_cache(config, monkeypatch, profile):
    import src.gen.env_gen.grade as grade_module

    cfg = replace(config, generation_profile=profile)
    gen = SimpleNamespace(config=cfg)
    packet = {}

    async def fake_judge(generator, level, evidence, **kwargs):
        packet.update(evidence)
        return {"status": "passed", "rubrics": [], "findings": []}

    monkeypatch.setattr(grade_module, "judge", fake_judge)
    sketch = {"name": "MemberAccount", "tools": []}
    report = await grade_source(gen, "MemberAccount", b"# synthetic fixture", sketch, research="")
    saved = json.loads(Path(report["artifact"]).read_text())
    assert report == saved
    assert report.get("generation_profile") == profile
    assert ("generation_contract" in packet) is bool(profile)
    assert (report["contract_hash"] != contract_hash(sketch, [])) is bool(profile)
    if profile:
        assert "# Profile-aware maintenance" in packet["generation_contract"]
        assert report["contract_hash"] == contract_hash(sketch, [], generation_contract=packet["generation_contract"])


@pytest.mark.parametrize("interface", ["", "Shared wire contract"])
def test_default_grade_contract_hash_preserves_legacy_identity(config, interface):
    from src.utils.hashing import sha256_json

    sketch, guidelines, research = {"name": "Example"}, ["Retain ownership"], "Grounded evidence"
    legacy_payload = {"sketch": sketch, "guidelines": guidelines, "research": research,
                      **({"shared_interface": interface} if interface else {})}
    assert contract_hash(sketch, guidelines, research, interface=interface,
                         generation_contract=render_profile_prompt("", config, "maintenance")) == sha256_json(
                             legacy_payload, strict=True)


@pytest.mark.asyncio
async def test_ecosystem_grade_uses_member_profile_and_reuses_only_matching_cache(tmp_path, monkeypatch):
    from tests.test_ecosystem_grade import library

    gen, _, base, seen, _ = library(tmp_path, monkeypatch)
    default = await gen.grade(name="Linked")
    assert default["status"] == "passed", default
    assert "generation_profile" not in default
    base.generation_profile = "simulated_auth"
    gen.rubric_calls.clear()
    enabled = await gen.grade(name="Linked", member_grades=default["member_grades"])
    assert enabled["status"] == "passed", enabled
    assert enabled["generation_profile"] == "simulated_auth"
    assert [level for level, _ in gen.rubric_calls] == ["environment", "environment", "ecosystem"]
    assert all(packet["generation_profile"] == "simulated_auth" and
               "# Profile-aware maintenance" in packet["generation_contract"]
               for _, packet in gen.rubric_calls)
    gen.rubric_calls.clear()
    reused = await gen.grade(name="Linked", member_grades=enabled["member_grades"])
    assert reused["status"] == "passed", reused
    assert [level for level, _ in gen.rubric_calls] == ["ecosystem"]
    base.generation_profile = None
    gen.rubric_calls.clear()
    restored = await gen.grade(name="Linked", member_grades=default["member_grades"])
    assert restored["status"] == "passed", restored
    assert [level for level, _ in gen.rubric_calls] == ["ecosystem"]
    assert "generation_contract" not in gen.rubric_calls[0][1]
    assert seen == []

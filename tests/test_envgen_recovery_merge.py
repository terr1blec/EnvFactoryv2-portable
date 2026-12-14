"""Current named Research logs remain eligible for normal pre-Code Draft revalidation."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from agents import Agent, RunContextWrapper
import pytest

from src.gen.env_gen import EnvGen, EnvGenContext, EnvGenState, REPORT_SECTIONS
from src.gen.env_gen.instructions import get_research_agent_instructions
from src.gen.env_gen.prompts import DRAFT_AGENT_USER_PROMPT, RESEARCH_AGENT_USER_PROMPT
from src.utils.mapping import AVAILABLE_DOMAINS
from tests.test_envgen_pipeline_contract import _draft_env, _draft_packet


async def _captured_attempt(tmp_path, *, legacy=False):
    packet = _draft_packet()
    env, context = _draft_env(tmp_path, packet, {"guidelines": ["retain receipts"]})
    env.config.expected_name = "Portal"
    env.config.environment_guidance = "Manage lots."
    env.config.research_guidance = "Review the receipt schema."
    env.config.model = "deepseek-hpc4"
    env.config.model_family = "Native"
    env.research_agent = Agent(name="ResearchAgent")
    context.offline_research = True
    context.research_report = ""
    captured = {}
    report = "\n".join(f"## {title}\nConcrete supporting facts." for title in REPORT_SECTIONS[env.config.mode])

    async def stage(agent, **kwargs):
        captured["input"] = kwargs["build_prompt"]()
        captured["system"] = get_research_agent_instructions(RunContextWrapper(context=context), agent)
        return {"research_report": report}

    env._run_stage = stage
    assert await EnvGen.research.__wrapped__(env, context) == EnvGenState.Drafting
    assert context.research_report == report
    assert captured["input"].startswith("# Assigned Ecosystem Member\nPortal\n")
    assert "skip catalog/gap discovery" in captured["input"]
    if legacy:
        captured["input"] = RESEARCH_AGENT_USER_PROMPT.format(
            current_sketches="Earlier catalog", available_domains=", ".join(AVAILABLE_DOMAINS),
            environment_guidance=env.config.environment_guidance,
        ) + "\n\nResearch guidance (source targets and questions):\n" + env.config.research_guidance
    folder = env.config.report_folder / "environments" / "Portal" / "interrupted"
    folder.mkdir(parents=True)
    study = folder / "research.md"
    study.write_text(report, encoding="utf-8")
    trace = folder / "agent.json"
    trace.write_text(json.dumps({"ResearchAgent": [captured], "DraftAgent": [{
        "input": env._with_guidance(DRAFT_AGENT_USER_PROMPT.format(research_report=report)),
    }]}), encoding="utf-8")
    receipt = {"outcome": "aborted", "registered": False, "env_name": "Portal", "requested_name": "Portal",
               "judge_rounds": 0, "code_sha256": "", "reason": "BadGatewayError: upstream",
               "draft_sketch": packet, "guidelines": ["retain receipts"],
               "artifacts": {"research": str(study)}, "agent_log": str(trace)}
    saved = folder / "judge.json"
    saved.write_text(json.dumps(receipt), encoding="utf-8")
    env._run_stage = AsyncMock(return_value={})
    return SimpleNamespace(env=env, packet=packet, trace=trace, saved=saved, study=study)


@pytest.mark.parametrize("legacy", [False, True])
async def test_actual_named_research_prompt_recovers_only_into_ordinary_draft(tmp_path, legacy):
    case = await _captured_attempt(tmp_path, legacy=legacy)
    retry = EnvGenContext(config=case.env.config, id="retry")
    case.env._recover_precode_draft(retry)
    assert retry.state == EnvGenState.Drafting
    assert retry.saved_draft == {"sketch": case.packet, "guidelines": ["retain receipts"]}
    assert retry.offline_research is True
    assert retry.verdict is None and retry.prepared_source is None
    assert retry.resumed_draft_from == str(case.saved)
    assert await EnvGen.draft.__wrapped__(case.env, retry) == EnvGenState.Coding
    case.env._run_stage.assert_not_awaited()
    assert retry.sketch == case.packet and retry.saved_draft is None


@pytest.mark.parametrize("change", ["scope", "research_target", "system", "input_name", "input_prefix", "input_suffix",
                                     "draft_input", "registered", "judged", "source", "reason", "requested_name",
                                     "report_name", "model_family", "different_study"])
async def test_current_named_recovery_keeps_all_identity_and_outage_guards(tmp_path, change):
    case = await _captured_attempt(tmp_path)
    env = case.env
    trace = json.loads(case.trace.read_text())
    receipt = json.loads(case.saved.read_text())
    if change == "scope":
        env.config.environment_guidance += " Changed."
    elif change == "research_target":
        env.config.research_guidance += " Changed."
    elif change == "model_family":
        env.config.model_family = "Qwen"
    elif change == "system":
        trace["ResearchAgent"][0]["system"] += " Changed."
    elif change == "input_name":
        trace["ResearchAgent"][0]["input"] = trace["ResearchAgent"][0]["input"].replace("Portal", "Other", 1)
    elif change == "input_prefix":
        trace["ResearchAgent"][0]["input"] = "Unrelated prefix\n" + trace["ResearchAgent"][0]["input"]
    elif change == "input_suffix":
        trace["ResearchAgent"][0]["input"] += "\nUnrelated suffix"
    elif change == "draft_input":
        trace["DraftAgent"][0]["input"] += " Changed."
    elif change == "registered":
        receipt["registered"] = True
    elif change == "judged":
        receipt["judge_rounds"] = 1
    elif change == "source":
        receipt["code_sha256"] = "already-written"
    elif change == "reason":
        receipt["reason"] = "OtherError: not a pre-Code gateway outage"
    elif change == "requested_name":
        receipt["requested_name"] = "Other"
    elif change == "report_name":
        receipt["env_name"] = "Other"
    case.trace.write_text(json.dumps(trace), encoding="utf-8")
    case.saved.write_text(json.dumps(receipt), encoding="utf-8")
    retry = EnvGenContext(config=env.config, id="retry", research_report="Other report" if change == "different_study" else "")
    env._recover_precode_draft(retry)
    assert retry.state == EnvGenState.Researching
    assert retry.saved_draft is None and retry.resumed_draft_from == ""
    assert retry.prepared_source is None and retry.verdict is None


async def test_recovered_named_packet_cannot_skip_draft_validation(tmp_path):
    case = await _captured_attempt(tmp_path)
    receipt = json.loads(case.saved.read_text())
    receipt["draft_sketch"]["tools"][0]["writes"] = "yes"
    case.saved.write_text(json.dumps(receipt), encoding="utf-8")
    retry = EnvGenContext(config=case.env.config, id="retry")
    case.env._recover_precode_draft(retry)
    assert retry.state == EnvGenState.Drafting
    with pytest.raises(AssertionError, match="writes"):
        await EnvGen.draft.__wrapped__(case.env, retry)
    assert retry.verdict is None and retry.prepared_source is None
    case.env._run_stage.assert_not_awaited()

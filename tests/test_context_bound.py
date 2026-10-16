"""A history that outgrows the serving context costs one candidate, never the lifecycle."""

import asyncio
import json
import logging
from types import SimpleNamespace

import litellm
import pytest
from agents import ModelSettings, SQLiteSession
from agents.extensions.models.litellm_model import LitellmModel

import src.gen.query_gen.design as design_stage
import src.gen.query_gen.propose as propose_stage
from src.gen import Gen
from src.gen.query_gen.execute import bound_history, shown_tool_result
from src.gen.query_gen.query import Event, Phase, Scenario
from src.gen.query_gen.run import QueryGen, QueryGenContext
from src.gen.task_contract import parse_task_spec
from src.tools.tool_parser import DeepSeek_V4ToolParser
from src.utils.decorator import ContextOverflowError, provider_failure_kind
from src.utils.litellm import DegenGuardLitellmModel


def _overflow(prompt_tokens: int) -> litellm.BadRequestError:
    return litellm.BadRequestError(
        "Requested token count exceeds the model's maximum context length of 131072 tokens. "
        f"You requested a total of {prompt_tokens + 65536} tokens: {prompt_tokens} tokens from the "
        "input messages and 65536 tokens for the completion.",
        model="m", llm_provider="openai",
    )


def test_a_prompt_with_no_room_left_is_a_context_overflow_not_a_provider_failure(monkeypatch):
    async def reject(*args, **kwargs):
        raise _overflow(130618)

    monkeypatch.setattr(LitellmModel, "_fetch_response", reject)
    with pytest.raises(ContextOverflowError, match="130618 tokens of a 131072-token context") as caught:
        asyncio.run(DegenGuardLitellmModel(model="m")._fetch_response(None, [], ModelSettings(max_tokens=65536)))
    assert provider_failure_kind(caught.value) == ""


def test_an_input_longer_than_the_context_is_a_context_overflow(monkeypatch):
    async def reject(*args, **kwargs):
        raise litellm.BadRequestError("The input (226491 tokens) is longer than the model's context length "
                                      "(131072 tokens).", model="m", llm_provider="openai")

    monkeypatch.setattr(LitellmModel, "_fetch_response", reject)
    with pytest.raises(ContextOverflowError, match="226491 tokens of a 131072-token context"):
        asyncio.run(DegenGuardLitellmModel(model="m")._fetch_response(None, [], ModelSettings(max_tokens=65536)))


def test_a_prompt_with_room_left_still_shrinks_the_completion(monkeypatch):
    budgets = []

    async def fetch(self, system, input, settings, *args, stream=False, **kwargs):
        budgets.append(settings.max_tokens)
        if len(budgets) == 1:
            raise _overflow(100000)

        async def chunks():
            return
            yield

        return None, chunks()

    monkeypatch.setattr(LitellmModel, "_fetch_response", fetch)
    monkeypatch.setattr(litellm, "stream_chunk_builder", lambda chunks: SimpleNamespace(usage=SimpleNamespace(prompt_tokens=1)))
    asyncio.run(DegenGuardLitellmModel(model="m")._fetch_response(None, [], ModelSettings(max_tokens=65536)))
    assert budgets == [65536, 131072 - 100000 - 512]


def test_a_shown_result_keeps_its_head_and_says_how_much_was_cut():
    assert shown_tool_result("x" * 10, 0) == "x" * 10
    shown = shown_tool_result("ab" * 50, 40)
    assert shown.startswith("ab" * 20) and "40 of 100 characters shown" in shown


def test_the_model_sees_the_capped_result_while_the_trajectory_keeps_it_whole():
    parser = DeepSeek_V4ToolParser()
    gen = SimpleNamespace(template=SimpleNamespace(tool_parser=parser, native_tool_calls=False))
    output = '<tool_calls>\n<invoke name="Env_list">\n</invoke>\n</tool_calls>'
    trajectory = []
    prompt, reason = Gen._handle_agent_output(
        gen, trajectory, output, "", lambda tc: "r" * 100, shown_result=lambda result: result[:10],
    )
    assert reason is None
    assert prompt == "<tool_result>rrrrrrrrrr</tool_result>"
    assert trajectory[-1]["tools"][0]["result"] == "r" * 100


def _assistant(text: str) -> dict:
    return {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}


def _session(items: list) -> SQLiteSession:
    session = SQLiteSession(session_id="bound")
    asyncio.run(session.add_items(items))
    return session


def test_history_drops_the_oldest_results_first_and_keeps_the_contract():
    parser = DeepSeek_V4ToolParser()
    contract = {"role": "user", "content": "contract " * 50}
    old = {"role": "user", "content": parser.format_tool_responses(["o" * 3000, "p" * 3000])}
    new = {"role": "user", "content": parser.format_tool_responses(["n" * 3000])}
    session = _session([contract, _assistant("look"), old, _assistant("more"), new, _assistant("next")])

    # Under budget nothing changes
    assert asyncio.run(bound_history(session, parser, "pending", 100000)) == 0
    assert asyncio.run(bound_history(session, parser, "pending", 0)) == 0

    assert asyncio.run(bound_history(session, parser, "pending", 7000)) == 1
    items = asyncio.run(session.get_items())
    assert items[0] == contract
    assert items[2]["content"].count("<tool_result>[Earlier result omitted") == 2
    assert items[4] == new


def test_history_shortens_long_messages_once_no_result_is_left_to_drop():
    parser = DeepSeek_V4ToolParser()
    rambling = "think " * 20000 + '<tool_calls>\n<invoke name="Env_get">\n</invoke>\n</tool_calls>'
    result = {"role": "user", "content": parser.format_tool_responses(["r" * 1000])}
    session = _session([{"role": "user", "content": "contract"}, _assistant(rambling), result])

    assert asyncio.run(bound_history(session, parser, "pending", 20000)) == 2
    items = asyncio.run(session.get_items())
    kept = items[1]["content"][0]["text"]
    assert len(kept) <= 4000 and kept.endswith("</tool_calls>")
    assert "[Earlier result omitted" in items[2]["content"]


def test_a_propose_overflow_rejects_the_candidate_without_aborting_the_lifecycle(monkeypatch):
    spec = parse_task_spec({
        "goal": "Finish Alice's request", "rationale": "Act on the right record",
        "levers": [
            {"lever": "implicit_reference", "realization": "The user names Alice"},
            {"lever": "affected_set", "realization": "Find Alice's record"},
        ],
        "checks": [{
            "id": "finish", "kind": "subgoal", "intent": "Alice is finished",
            "depends_on": [], "evidence_kind": "state", "mistake": "Act on the wrong record",
        }],
    })

    async def design(*args, **kwargs):
        return spec

    async def propose(*args, **kwargs):
        raise ContextOverflowError("Context limit reached.")

    monkeypatch.setattr(design_stage, "design", design)
    monkeypatch.setattr(propose_stage, "propose", propose)
    discarded = []
    generator = object.__new__(QueryGen)
    generator.config = SimpleNamespace(max_designs=1, max_repairs=1)
    generator.design_agent = SimpleNamespace(name="DesignAgent")
    generator.propose_agent = SimpleNamespace(name="ProposeAgent")
    generator.logger = SimpleNamespace(logger=logging.getLogger("context-bound-test"))
    generator._discard_turn = lambda context, task, reason, evidence="": discarded.append(reason)
    context = QueryGenContext(
        config=None, id="test",
        scenarios=[Scenario(start_time="2026-01-01T00:00:00", phases=[Phase(id="phase", event=Event(description="Start"))])],
    )

    assert asyncio.run(generator.construct(context)) is None
    tasks = context.current_turn.tasks
    # The overflow costs its candidate and the repair, then the Design budget ends the phase
    assert len(tasks) == 2
    assert all("Context limit reached" in task.validity_evidence for task in tasks)
    assert "filtered or paged calls" in json.dumps(tasks[0].construction)
    assert discarded == ["construction_budget_exhausted"]


def test_history_drops_old_reasoning_before_any_result():
    # fix429: thinking items filled the budget, so results were elided and Propose re-read records until the fuse
    parser = DeepSeek_V4ToolParser()
    thought = {"type": "reasoning", "id": "r1", "summary": [{"type": "summary_text", "text": "t" * 6000}]}
    result = {"role": "user", "content": parser.format_tool_responses(["r" * 3000])}
    session = _session([{"role": "user", "content": "contract"}, thought, _assistant("look"), result,
                        {**thought, "id": "r2"}, _assistant("next")])

    assert asyncio.run(bound_history(session, parser, "pending", 8000)) == 2
    items = asyncio.run(session.get_items())
    assert not any(item.get("type") == "reasoning" for item in items)
    assert items[2] == result

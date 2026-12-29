"""A history that outgrows the serving context costs one candidate, never the lifecycle."""

import asyncio
import json
import logging
from copy import deepcopy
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
from src.tools.tool_parser import DeepSeek_V4ToolParser, ResponsesToolParser
from src.utils.decorator import ContextOverflowError, provider_failure_kind
from src.utils.litellm import DegenGuardLitellmModel


_OVERFLOW_TEXT = (
    "Requested token count exceeds the model's maximum context length of 131072 tokens. "
    "You requested a total of {total} tokens: {prompt} tokens from the input messages and 65536 tokens for the completion."
)


def _overflow(prompt_tokens: int, kind=litellm.BadRequestError):
    return kind(_OVERFLOW_TEXT.format(total=prompt_tokens + 65536, prompt=prompt_tokens), model="m", llm_provider="openai")


def _reject_first(monkeypatch, error, rejections):
    budgets = []

    async def fetch(self, system, input, settings, *args, stream=False, **kwargs):
        budgets.append(settings.max_tokens)
        if len(budgets) <= rejections:
            raise error

        async def chunks():
            return
            yield

        return None, chunks()

    monkeypatch.setattr(LitellmModel, "_fetch_response", fetch)
    monkeypatch.setattr(litellm, "stream_chunk_builder", lambda chunks: SimpleNamespace(usage=SimpleNamespace(prompt_tokens=1)))
    return budgets


def _request(settings, stream):
    return asyncio.run(DegenGuardLitellmModel(model="m")._fetch_response(None, [], settings, stream=stream))


both_stream_modes = pytest.mark.parametrize("stream", [False, True])


@both_stream_modes
@pytest.mark.parametrize("error, tokens", [
    (_overflow(130618), 130618),
    (litellm.BadRequestError("The input (226491 tokens) is longer than the model's context length "
                             "(131072 tokens).", model="m", llm_provider="openai"), 226491),
    (_overflow(130618, litellm.ContextWindowExceededError), 130618),
])
def test_context_overflow_formats_are_not_provider_failures(monkeypatch, error, tokens, stream):
    budgets = _reject_first(monkeypatch, error, 99)
    with pytest.raises(ContextOverflowError, match=f"{tokens} tokens of a 131072-token context") as caught:
        _request(ModelSettings(max_tokens=65536), stream)
    assert provider_failure_kind(caught.value) == ""
    assert budgets == [65536]


@both_stream_modes
def test_a_dedicated_overflow_without_token_counts_is_still_a_context_overflow(monkeypatch, stream):
    error = litellm.ContextWindowExceededError("Prompt is too long for this model", model="m", llm_provider="openai")
    budgets = _reject_first(monkeypatch, error, 99)
    with pytest.raises(ContextOverflowError, match="Context limit reached") as caught:
        _request(ModelSettings(max_tokens=65536), stream)
    assert provider_failure_kind(caught.value) == ""
    assert caught.value.__cause__ is error
    assert budgets == [65536]


@both_stream_modes
@pytest.mark.parametrize("kind", [litellm.BadRequestError, litellm.ContextWindowExceededError])
def test_a_prompt_with_room_left_still_shrinks_the_completion(monkeypatch, kind, stream):
    budgets = _reject_first(monkeypatch, _overflow(100000, kind), 1)
    settings = ModelSettings(max_tokens=65536)
    _request(settings, stream)
    assert budgets == [65536, 131072 - 100000 - 512]
    assert settings.max_tokens == 65536


@both_stream_modes
def test_a_dedicated_overflow_cannot_retry_with_a_larger_budget(monkeypatch, stream):
    error = _overflow(100000, litellm.ContextWindowExceededError)
    budgets = _reject_first(monkeypatch, error, 99)
    with pytest.raises(ContextOverflowError) as caught:
        _request(ModelSettings(max_tokens=4096), stream)
    assert caught.value.__cause__ is error
    assert provider_failure_kind(caught.value) == ""
    assert budgets == [4096]


@both_stream_modes
def test_the_shrunk_completion_is_retried_only_once(monkeypatch, stream):
    budgets = _reject_first(monkeypatch, _overflow(100000), 99)
    with pytest.raises(ContextOverflowError) as caught:
        _request(ModelSettings(max_tokens=65536), stream)
    assert provider_failure_kind(caught.value) == ""
    assert budgets == [65536, 131072 - 100000 - 512]


@both_stream_modes
@pytest.mark.parametrize("error, kind", [
    (litellm.AuthenticationError(_OVERFLOW_TEXT.format(total=165536, prompt=100000), llm_provider="openai", model="m"),
     "provider"),
    (litellm.RateLimitError(_OVERFLOW_TEXT.format(total=165536, prompt=100000), llm_provider="openai", model="m"),
     "rate_limit"),
    (litellm.BadRequestError("Invalid 'tools[0].function.name': string does not match pattern",
                             model="m", llm_provider="openai"), "provider"),
])
def test_other_rejections_are_never_context_overflows(monkeypatch, error, kind, stream):
    budgets = _reject_first(monkeypatch, error, 99)
    with pytest.raises(type(error)) as caught:
        _request(ModelSettings(max_tokens=65536), stream)
    assert caught.value is error
    assert provider_failure_kind(caught.value) == kind
    assert budgets == [65536]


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

    assert asyncio.run(bound_history(session, parser, "pending", 20000)) == 1
    items = asyncio.run(session.get_items())
    kept = items[1]["content"][0]["text"]
    assert len(kept) <= 4000 and kept.endswith("</tool_calls>")
    assert items[2] == result


def test_native_history_evicts_whole_old_rounds_and_keeps_fresh_parallel_results():
    contract = {"role": "user", "content": "complete proposal contract"}
    repair = {"role": "user", "content": "Keep the latest repair instruction too."}
    old = [
        {"type": "reasoning", "id": "old", "summary": [{"type": "summary_text", "text": "t" * 20000}]},
        {"type": "function_call", "name": "env_read", "arguments": "{}", "call_id": "old_call"},
        {"type": "function_call_output", "call_id": "old_call", "output": "old record" * 500},
    ]
    fresh = [
        {"type": "reasoning", "id": "new", "encrypted_content": "opaque", "summary": []},
        {"type": "function_call", "name": "env_read", "arguments": '{"id": 1}', "call_id": "new_1"},
        {"type": "function_call", "name": "env_read", "arguments": '{"id": 2}', "call_id": "new_2"},
        {"type": "function_call_output", "call_id": "new_1", "output": "fresh record 1"},
        {"type": "function_call_output", "call_id": "new_2", "output": "fresh record 2"},
    ]
    session = _session([contract, *old, repair, *fresh])
    pending = [{"role": "user", "content": "4 rounds left"}]
    try:
        assert asyncio.run(bound_history(session, ResponsesToolParser(), pending, 2000)) == len(old)
        kept = asyncio.run(session.get_items())
        assert kept[0] == contract and kept[2:] == [repair, *fresh]
        assert kept[1]["role"] == "user" and "env_read({})" in kept[1]["content"] and "do not repeat writes" in kept[1]["content"]
        assert len(json.dumps(pending)) + sum(len(json.dumps(item, ensure_ascii=False)) for item in kept) <= 2000
    finally:
        session.close()


def test_compaction_does_not_mutate_the_original_history_or_pending_items():
    parser = ResponsesToolParser()
    original = [
        {"role": "user", "content": "contract"},
        {"type": "function_call", "call_id": "old", "name": "env_read", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "old", "output": "o" * 3000},
        {"type": "function_call", "call_id": "new", "name": "env_read", "arguments": "{}"},
        {"type": "function_call_output", "call_id": "new", "output": "fresh"},
    ]
    snapshot = deepcopy(original)
    pending = [{"role": "user", "content": "wrap up"}]
    stored = []

    async def get_items():
        return original

    async def clear_session():
        stored.clear()

    async def add_items(items):
        stored.extend(items)

    session = SimpleNamespace(get_items=get_items, clear_session=clear_session, add_items=add_items)
    assert asyncio.run(bound_history(session, parser, pending, 1000)) == 1
    assert original == snapshot
    assert pending == [{"role": "user", "content": "wrap up"}]
    assert stored[-1] == original[-1]


def test_native_eviction_counts_its_call_ledger_before_stopping():
    def round_items(index, *, calls=1, reasoning=2000, arguments=200):
        return [
            {"type": "reasoning", "id": str(index),
             "summary": [{"type": "summary_text", "text": "x" * reasoning}]},
            *[{"type": "function_call", "name": "Env_write", "call_id": f"{index}-{call}",
               "arguments": json.dumps({"record": f"{index}-{call}", "value": "v" * arguments})}
              for call in range(calls)],
            *[{"type": "function_call_output", "call_id": f"{index}-{call}", "output": "ok"}
              for call in range(calls)],
        ]

    fresh = round_items(2, reasoning=10, arguments=10)
    session = _session([
        {"role": "user", "content": "contract"},
        *round_items(0, calls=10), *round_items(1), *fresh,
    ])
    try:
        asyncio.run(bound_history(session, ResponsesToolParser(), "", 3000))
        kept = asyncio.run(session.get_items())
        assert sum(len(json.dumps(item, ensure_ascii=False)) for item in kept) <= 3000
        assert kept[-len(fresh):] == fresh
        assert [item["id"] for item in kept if item.get("type") == "reasoning"] == ["2"]
        ledger = kept[1]["content"]
        assert all(f'"record": "0-{call}"' in ledger for call in range(10))
        assert '"record": "1-0"' in ledger

        newer = round_items(3, reasoning=10, arguments=10)
        asyncio.run(session.add_items([*round_items(4), *newer]))
        asyncio.run(bound_history(session, ResponsesToolParser(), "", 3500))
        compacted_again = asyncio.run(session.get_items())
        assert sum(len(json.dumps(item, ensure_ascii=False)) for item in compacted_again) <= 3500
        assert compacted_again[-len(newer):] == newer
        assert ledger in [item.get("content") for item in compacted_again]
        assert any('"record": "2-0"' in item.get("content", "") for item in compacted_again)
        assert any('"record": "4-0"' in item.get("content", "") for item in compacted_again)
    finally:
        session.close()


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


def test_native_post_exploration_validation_retries_compact_and_evict_before_overflow():
    contract = {"role": "user", "content": "contract"}
    fresh = [
        {"type": "reasoning", "id": "r1", "summary": [{"type": "summary_text", "text": "brief"}]},
        {"type": "function_call", "name": "env_read", "arguments": "{}", "call_id": "call_1"},
        {"type": "function_call_output", "call_id": "call_1", "output": "fresh record"},
    ]
    retries = [
        {"role": "assistant", "content": "x" * 12000},
        {"role": "user", "content": "validation error 1 " + ("e" * 3000)},
        {"role": "assistant", "content": "y" * 12000},
    ]
    session = _session([contract, *fresh, *retries])
    pending = "validation error 2"
    try:
        assert asyncio.run(bound_history(session, ResponsesToolParser(), pending, 6000)) > 0
        kept = asyncio.run(session.get_items())
        assert kept[0] == contract
        assert kept[1:4] == fresh
        assert len(pending) + sum(len(json.dumps(item, ensure_ascii=False)) for item in kept) <= 6000
    finally:
        session.close()


def test_native_retry_eviction_keeps_reasoning_paired_with_pending_function_call():
    contract = {"role": "user", "content": "contract"}
    paired_reasoning = {"type": "reasoning", "id": "r_call", "summary": [{"type": "summary_text", "text": "t" * 500}]}
    pending_call = {"type": "function_call", "name": "env_read", "arguments": "{}", "call_id": "call_1"}
    stale_reply = {"role": "assistant", "content": "z" * 4000}
    session = _session([contract, stale_reply, paired_reasoning, pending_call])
    try:
        assert asyncio.run(bound_history(session, ResponsesToolParser(), "next", 1500)) >= 1
        kept = asyncio.run(session.get_items())
        assert paired_reasoning in kept and pending_call in kept
        assert stale_reply not in kept
    finally:
        session.close()

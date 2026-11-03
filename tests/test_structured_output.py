from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen import Gen, GenContextManager
from src.gen.env_gen import EnvGen
from src.utils.parser import parse_structured_output


def test_a_misspelled_closing_tag_still_names_its_opening_tag():
    # AdvanceAgent blocked with </blocktext>; the two repair passes nested it into the wrong key
    parsed = parse_structured_output("<blocked>The HOLD cannot be represented truthfully.</blocktext>")

    assert parsed == {"blocked": "The HOLD cannot be represented truthfully."}


def test_an_ambiguous_close_tag_mismatch_is_left_alone():
    # Two orphan closes give no single repair; guessing one would invent a key the model never wrote
    parsed = parse_structured_output("<blocked>x</foo>y</bar>")

    assert "blocked" not in parsed


def test_a_prose_mention_of_the_tag_does_not_open_the_block():
    text = "I need exactly one `<plan>` block.\n\n<plan>\n{\"a\": 1}\n</plan>"
    assert parse_structured_output(text)["plan"] == {"a": 1}


def test_repeated_tag_prefers_the_last_parsed_json_block():
    from src.gen.evidence import last_payload
    text = ('Return <ecosystem_batch>...</ecosystem_batch> as asked.\n'
            '<ecosystem_batch>{"ecosystems": [], "remaining": {}}</ecosystem_batch>\n'
            'Emit <ecosystem_batch>...</ecosystem_batch>.')
    assert last_payload(parse_structured_output(text)["ecosystem_batch"]) == {"ecosystems": [], "remaining": {}}
    assert last_payload(["draft", "final"]) == "final"


def test_an_unclosed_json_block_closes_before_the_next_tag():
    # DeepSeek-V4.1 Seed wrote <seed>{...} straight into <manifest> (evo444_0008, 4 attempts)
    parsed = parse_structured_output('<seed> {"Env": {"x": 1}}\n<manifest>[{"claim": "c"}]</manifest>')
    assert parsed["seed"] == {"Env": {"x": 1}} and parsed["manifest"] == [{"claim": "c"}]
    assert parse_structured_output('<seed>{"a": 1}</seed> <manifest>[2]')["manifest"] == [2]
    assert parse_structured_output('<seed>{"a": 1}\n<manifest>[2]') == {"seed": {"a": 1}, "manifest": [2]}
    # A tag-like string inside the open block is content, not the next block
    parsed = parse_structured_output('<seed>{"fmt": "INV-<year>"}\n<manifest>[]</manifest>')
    assert parsed == {"seed": {"fmt": "INV-<year>"}, "manifest": []}


def test_text_inside_a_complete_block_is_never_repaired():
    grader = '<grade>\nA = "<pending>"\nB = "  <status>"\n</grade>'
    assert parse_structured_output(grader) == {"grade": 'A = "<pending>"\nB = "  <status>"'}
    sketch = '<sketch>{"behavior": "returns <record_id> and <status>"}</sketch>'
    assert parse_structured_output(sketch) == {"sketch": {"behavior": "returns <record_id> and <status>"}}


def test_a_mention_or_a_quoted_placeholder_never_becomes_a_block():
    # Prose naming another tag must not outrank the real block (Seed reads seed before fix)
    text = 'I will fix the <seed> instead of resending it.\n<fix>[{"op": "replace"}]</fix>'
    assert parse_structured_output(text) == {"fix": [{"op": "replace"}]}
    # amounts=["<amt1>", "<amt2>"] in a reply: the JSON string between them is not a body (fix423_0007)
    assert "amt1" not in parse_structured_output('call verify(amounts=["<amt1>", "<amt2>"]) next.')
    assert "blocked" not in parse_structured_output("I should not emit <blocked> here.\n<summary>done</summary>")


@pytest.mark.asyncio
@pytest.mark.parametrize('closing,fenced', [('', False), ('</research_report>', False), ('', True)])
async def test_xml_report_with_missing_outer_close_is_recovered_without_model_resend(closing, fenced):
    generator = object.__new__(EnvGen)
    generator.config = SimpleNamespace(max_sdk_turns=20)
    generator.context_manager = GenContextManager()
    body = '## Direction\nA museum lab.\n```xml\n<document><message>Ready</message></document>\n```'
    text = '<research_report>\n' + body + closing
    output = SimpleNamespace(final_output=f'```markdown\n{text}\n```' if fenced else text)
    generator._run_agent = AsyncMock(return_value=output)
    generator.log = AsyncMock(side_effect=lambda **kwargs: parse_structured_output(kwargs['output'].final_output))
    result = await Gen._run_stage(generator, SimpleNamespace(name='ResearchAgent'), id='r', sub_id='ResearchAgent',
                                  context=None, tags=('research_report',), build_prompt=lambda: 'research')
    assert result['research_report'] == body
    assert generator._run_agent.await_count == 1
    generator.context_manager.close_session('r')


@pytest.mark.asyncio
async def test_absent_report_still_gets_a_nudge_instead_of_treating_vendor_xml_as_submission():
    generator = object.__new__(EnvGen)
    generator.config = SimpleNamespace(max_sdk_turns=20)
    generator.context_manager = GenContextManager()
    generator._run_agent = AsyncMock(side_effect=[
        SimpleNamespace(final_output='<document><message>No report</message></document>'),
        SimpleNamespace(final_output='<research_report>Actual report</research_report>'),
    ])
    generator.log = AsyncMock(side_effect=lambda **kwargs: parse_structured_output(kwargs['output'].final_output))
    result = await Gen._run_stage(generator, SimpleNamespace(name='ResearchAgent'), id='r', sub_id='ResearchAgent',
                                  context=None, tags=('research_report',), build_prompt=lambda: 'research')
    assert result['research_report'] == 'Actual report'
    assert generator._run_agent.await_count == 2
    generator.context_manager.close_session('r')


@pytest.mark.asyncio
@pytest.mark.parametrize("after_nudge", [False, True])
async def test_alternative_outcome_is_returned_without_demanding_normal_tags(after_nudge):
    generator = object.__new__(EnvGen)
    generator.config = SimpleNamespace(max_sdk_turns=20)
    generator.context_manager = GenContextManager()
    conflict = SimpleNamespace(final_output=(
        "<contract_conflict>Required approval predates its source sample.</contract_conflict>"
    ))
    outputs = [SimpleNamespace(final_output="Still preparing the report.")] if after_nudge else []
    generator._run_agent = AsyncMock(side_effect=outputs + [conflict])
    generator.log = AsyncMock(side_effect=lambda **kw: parse_structured_output(kw["output"].final_output))
    result = await Gen._run_stage(
        generator, SimpleNamespace(name="DraftAgent"), id="r", sub_id="DraftAgent", context=None,
        tags=("sketch", "guidelines"), alternative_tag="contract_conflict", build_prompt=lambda: "draft",
    )
    assert result == {"contract_conflict": "Required approval predates its source sample."}
    assert generator._run_agent.await_count == 1 + int(after_nudge)
    generator.context_manager.close_session("r")


@pytest.mark.asyncio
@pytest.mark.parametrize("mention", [
    "No <contract_conflict> is necessary.",
    "No conflict is necessary. <contract_conflict>...</contract_conflict>",
    "<contract_conflict>incomplete conflict block",
])
async def test_mentioned_or_unclosed_alternative_tag_cannot_override_a_valid_report(mention):
    generator = object.__new__(EnvGen)
    generator.config = SimpleNamespace(max_sdk_turns=20)
    generator.context_manager = GenContextManager()
    generator._run_agent = AsyncMock(return_value=SimpleNamespace(
        final_output=f"<research_report>Actual report</research_report>\n{mention}",
    ))
    generator.log = AsyncMock(side_effect=lambda **kw: parse_structured_output(kw["output"].final_output))
    result = await Gen._run_stage(
        generator, SimpleNamespace(name="ResearchAgent"), id="r", sub_id="ResearchAgent", context=None,
        tags=("research_report",), alternative_tag="contract_conflict", build_prompt=lambda: "research",
    )
    assert result == {"research_report": "Actual report"}
    assert generator._run_agent.await_count == 1
    generator.context_manager.close_session("r")

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen import Gen, GenContextManager
from src.utils.decorator import ModelOutputValidationError, retry
from src.utils.parser import parse_structured_output


@pytest.mark.asyncio
async def test_run_stage_retains_initial_contract_after_consuming_mailbox(generator):
    generator._run_agent = AsyncMock(return_value=SimpleNamespace(final_output=""))
    agent = SimpleNamespace(name="PlanAgent")
    await Gen._run_stage(
        generator, agent, id="r", sub_id=agent.name, context=None,
        build_prompt=lambda: "full contract",
    )
    assert generator._run_agent.await_args.kwargs["input"] == "full contract"
    assert generator.context_manager.get_prompt("r", agent.name) is None
    assert generator.context_manager.get_prompt_contract("r", agent.name) == "full contract"


@pytest.mark.asyncio
@pytest.mark.parametrize("raw", ['{"query": "Do it."}', '```json\n{"query": "Do it."}\n```'])
async def test_run_stage_recovers_only_an_entire_bare_json_object(generator, raw):
    generator._run_agent = AsyncMock(return_value=SimpleNamespace(final_output=raw))
    result = await Gen._run_stage(
        generator, SimpleNamespace(name="BindAgent"), id="r", sub_id="BindAgent", context=None,
        build_prompt=lambda: "contract", tags=("proposal",), bare_json_tag="proposal",
    )
    assert result == {"proposal": {"query": "Do it."}}


@pytest.mark.asyncio
@pytest.mark.parametrize("raw,error", [
    ('Result: {"query": "Do it."}', "XML tag"),
    ('{"reply": "first line",}', "valid JSON"),
])
async def test_run_stage_rejects_wrappers_and_reports_malformed_bare_json(generator, raw, error):
    generator._run_agent = AsyncMock(return_value=SimpleNamespace(final_output=raw))
    with pytest.raises(AssertionError, match=error):
        await Gen._run_stage(
            generator, SimpleNamespace(name="BindAgent"), id="r", sub_id="BindAgent", context=None,
            build_prompt=lambda: "contract", tags=("proposal",), bare_json_tag="proposal",
        )


class _Generator:
    """A stage that fails with the queued errors, recording each prompt it receives."""

    def __init__(self, errors, *, max_retries=2):
        self.config = SimpleNamespace(output_max_retries=max_retries)
        self.plan_agent = SimpleNamespace(name="PlanAgent")
        self.context_manager = GenContextManager()
        self.errors = list(errors)
        self.prompts = []
        self.sessions = []

    async def _stage(self, context):
        manager = self.context_manager
        self.sessions.append(manager.get_session(context.id, "PlanAgent"))
        self.prompts.append(manager.get_prompt(context.id, "PlanAgent") or "full contract")
        manager.remember_prompt_contract(context.id, "PlanAgent", "full contract")
        if self.errors:
            raise self.errors.pop(0)
        return "planned"

    @retry("plan_agent")
    async def keep(self, context):
        return await self._stage(context)

    @retry("plan_agent", fresh_session=True)
    async def fresh(self, context):
        return await self._stage(context)


@pytest.mark.asyncio
async def test_kept_session_retry_sends_only_the_correction():
    generator = _Generator([AssertionError("missing tag 1"), ModelOutputValidationError("bad path 2")])
    context = SimpleNamespace(id="run")

    assert await generator.keep(context) == "planned"
    assert generator.prompts[0] == "full contract"
    assert "missing tag 1" in generator.prompts[1] and "full contract" not in generator.prompts[1]
    assert "bad path 2" in generator.prompts[2] and "full contract" not in generator.prompts[2]
    assert generator.sessions[0] is generator.sessions[1] is generator.sessions[2]
    assert generator.context_manager.get_prompt_contract(context.id, "PlanAgent") is None


@pytest.mark.asyncio
async def test_fresh_session_retry_resends_the_contract_once_with_the_failure():
    generator = _Generator([AssertionError("missing tag 1"), AssertionError("missing tag 2")])
    context = SimpleNamespace(id="run")

    assert await generator.fresh(context) == "planned"
    assert "missing tag 1" in generator.prompts[1]
    assert "missing tag 2" in generator.prompts[2] and "missing tag 1" not in generator.prompts[2]
    assert all(prompt.count("full contract") == 1 for prompt in generator.prompts)
    assert all(prompt.startswith("full contract") for prompt in generator.prompts)
    assert len({id(session) for session in generator.sessions}) == 3


@pytest.mark.asyncio
async def test_turn_exhaustion_retry_matches_the_session_policy():
    from agents.exceptions import MaxTurnsExceeded

    kept = _Generator([MaxTurnsExceeded("turns")])
    await kept.keep(SimpleNamespace(id="run"))
    assert kept.sessions[0] is kept.sessions[1]
    assert "full contract" not in kept.prompts[1]

    fresh = _Generator([MaxTurnsExceeded("turns")])
    await fresh.fresh(SimpleNamespace(id="run"))
    assert fresh.sessions[0] is not fresh.sessions[1]
    assert fresh.prompts[1].count("full contract") == 1


@pytest.mark.asyncio
async def test_retry_can_use_a_stage_specific_limit():
    class Generator:
        config = SimpleNamespace(output_max_retries=5)
        mutate_agent = SimpleNamespace(name="MutateAgent")

        def __init__(self):
            self.context_manager = GenContextManager()
            self.context_manager.remember_prompt_contract(
                "run", "MutateAgent", "full task"
            )
            self.calls = 0

        @retry("mutate_agent", max_retries=1)
        async def mutate(self, _context):
            self.calls += 1
            raise ModelOutputValidationError("missing structured output")

    generator = Generator()
    with pytest.raises(RuntimeError, match="Max output retries"):
        await generator.mutate(SimpleNamespace(id="run"))
    assert generator.calls == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("exception", [TypeError("broken prompt"), AssertionError("missing local fixture")])
async def test_prompt_construction_failure_never_creates_an_error_only_retry(exception):
    class Generator:
        config = SimpleNamespace(output_max_retries=3)
        plan_agent = SimpleNamespace(name="PlanAgent")

        def __init__(self):
            self.context_manager = GenContextManager()
            self.calls = 0

        @retry("plan_agent")
        async def plan(self, context):
            self.calls += 1
            raise exception

    generator = Generator()
    with pytest.raises(type(exception), match=str(exception)):
        await generator.plan(SimpleNamespace(id="run"))
    assert generator.calls == 1 and not generator.context_manager.prompts


@pytest.mark.asyncio
@pytest.mark.parametrize("exception", [TypeError("bug after prompt"), ConnectionError("offline")])
async def test_operational_failures_do_not_enter_output_correction_even_with_contract(exception):
    class Generator:
        config = SimpleNamespace(output_max_retries=3)
        plan_agent = SimpleNamespace(name="PlanAgent")

        def __init__(self):
            self.context_manager = GenContextManager()
            self.context_manager.remember_prompt_contract("run", "PlanAgent", "full task")
            self.calls = 0

        @retry("plan_agent")
        async def plan(self, context):
            self.calls += 1
            raise exception

    generator = Generator()
    with pytest.raises(type(exception)):
        await generator.plan(SimpleNamespace(id="run"))
    assert generator.calls == 1 and not generator.context_manager.prompts


@pytest.mark.asyncio
async def test_model_output_exhaustion_keeps_its_cause_and_classification():
    from src.utils.decorator import ModelOutputError

    class Generator:
        config = SimpleNamespace(output_max_retries=0)
        plan_agent = SimpleNamespace(name="PlanAgent")
        context_manager = GenContextManager()

        @retry("plan_agent")
        async def plan(self, context):
            self.context_manager.remember_prompt_contract(context.id, "PlanAgent", "full task")
            raise AssertionError("missing scenario")

    with pytest.raises(ModelOutputError, match="missing scenario") as exc:
        await Generator().plan(SimpleNamespace(id="run"))
    assert isinstance(exc.value.__cause__, AssertionError)


@pytest.mark.asyncio
async def test_context_overflow_restarts_a_kept_session_with_the_contract():
    from src.utils.decorator import ContextOverflowError

    generator = _Generator([ContextOverflowError("Context limit reached.")])
    assert await generator.keep(SimpleNamespace(id="run")) == "planned"
    assert generator.prompts[1].count("full contract") == 1
    assert generator.sessions[0] is not generator.sessions[1]

    exhausted = _Generator([ContextOverflowError("Context limit reached.")] * 3)
    with pytest.raises(ContextOverflowError):
        await exhausted.keep(SimpleNamespace(id="run"))


@pytest.fixture
def generator():
    generator = SimpleNamespace(config=SimpleNamespace(max_sdk_turns=20), context_manager=GenContextManager())
    generator.log = AsyncMock(side_effect=lambda **kw: parse_structured_output(kw["output"].final_output))
    yield generator
    generator.context_manager.close_session("r")


@pytest.mark.asyncio
@pytest.mark.parametrize('closing,fenced', [('', False), ('</research_report>', False), ('', True)])
async def test_xml_report_with_missing_outer_close_is_recovered_without_model_resend(generator, closing, fenced):
    body = '## Direction\nA museum lab.\n```xml\n<document><message>Ready</message></document>\n```'
    text = '<research_report>\n' + body + closing
    output = SimpleNamespace(final_output=f'```markdown\n{text}\n```' if fenced else text)
    generator._run_agent = AsyncMock(return_value=output)
    result = await Gen._run_stage(generator, SimpleNamespace(name='ResearchAgent'), id='r', sub_id='ResearchAgent',
                                  context=None, tags=('research_report',), build_prompt=lambda: 'research')
    assert result['research_report'] == body
    assert generator._run_agent.await_count == 1


@pytest.mark.asyncio
async def test_absent_report_still_gets_a_nudge_instead_of_treating_vendor_xml_as_submission(generator):
    generator._run_agent = AsyncMock(side_effect=[
        SimpleNamespace(final_output='<document><message>No report</message></document>'),
        SimpleNamespace(final_output='<research_report>Actual report</research_report>'),
    ])
    result = await Gen._run_stage(generator, SimpleNamespace(name='ResearchAgent'), id='r', sub_id='ResearchAgent',
                                  context=None, tags=('research_report',), build_prompt=lambda: 'research')
    assert result['research_report'] == 'Actual report'
    assert generator._run_agent.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("after_nudge", [False, True])
async def test_alternative_outcome_is_returned_without_demanding_normal_tags(generator, after_nudge):
    conflict = SimpleNamespace(final_output=(
        "<contract_conflict>Required approval predates its source sample.</contract_conflict>"
    ))
    outputs = [SimpleNamespace(final_output="Still preparing the report.")] if after_nudge else []
    generator._run_agent = AsyncMock(side_effect=outputs + [conflict])
    result = await Gen._run_stage(
        generator, SimpleNamespace(name="DraftAgent"), id="r", sub_id="DraftAgent", context=None,
        tags=("sketch", "guidelines"), alternative_tag="contract_conflict", build_prompt=lambda: "draft",
    )
    assert result == {"contract_conflict": "Required approval predates its source sample."}
    assert generator._run_agent.await_count == 1 + int(after_nudge)


@pytest.mark.asyncio
@pytest.mark.parametrize("mention", [
    "No <contract_conflict> is necessary.",
    "No conflict is necessary. <contract_conflict>...</contract_conflict>",
    "<contract_conflict>incomplete conflict block",
])
async def test_mentioned_or_unclosed_alternative_tag_cannot_override_a_valid_report(generator, mention):
    generator._run_agent = AsyncMock(return_value=SimpleNamespace(
        final_output=f"<research_report>Actual report</research_report>\n{mention}",
    ))
    result = await Gen._run_stage(
        generator, SimpleNamespace(name="ResearchAgent"), id="r", sub_id="ResearchAgent", context=None,
        tags=("research_report",), alternative_tag="contract_conflict", build_prompt=lambda: "research",
    )
    assert result == {"research_report": "Actual report"}
    assert generator._run_agent.await_count == 1

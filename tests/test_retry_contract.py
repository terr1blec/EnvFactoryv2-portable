from types import SimpleNamespace

import pytest

from src.gen import Gen, GenContextManager
from src.utils.decorator import ModelOutputValidationError, retry


@pytest.mark.asyncio
async def test_run_stage_retains_initial_contract_after_consuming_mailbox():
    class BareGen(Gen):
        def load_models(self):
            raise NotImplementedError

        def load_agents(self):
            raise NotImplementedError

        def gen(self, **_overrides):
            raise NotImplementedError

    generator = object.__new__(BareGen)
    generator.config = SimpleNamespace(max_sdk_turns=3)
    generator.context_manager = GenContextManager()
    received = []

    async def run_agent(_agent, **kwargs):
        received.append(kwargs["input"])
        return object()

    async def log(**_kwargs):
        return {"result": "ok"}

    generator._run_agent = run_agent
    generator.log = log
    agent = SimpleNamespace(name="PlanAgent")

    result = await Gen._run_stage(
        generator,
        agent,
        id="run",
        sub_id=agent.name,
        context=None,
        build_prompt=lambda: "full contract",
    )

    assert result == {"result": "ok"}
    assert received == ["full contract"]
    assert generator.context_manager.get_prompt("run", agent.name) is None
    assert generator.context_manager.get_prompt_contract("run", agent.name) == "full contract"


@pytest.mark.asyncio
async def test_run_stage_recovers_only_an_entire_bare_json_object():
    class BareGen(Gen):
        def load_models(self):
            raise NotImplementedError

        def load_agents(self):
            raise NotImplementedError

        def gen(self, **_overrides):
            raise NotImplementedError

    generator = object.__new__(BareGen)
    generator.config = SimpleNamespace(max_sdk_turns=3)
    generator.context_manager = GenContextManager()

    async def log(**_kwargs):
        return {}

    generator.log = log
    # A ```json fence around the bare object is still the bare object
    for raw in ('{"query": "Do it."}', '```json\n{"query": "Do it."}\n```'):
        async def run_agent(_agent, **_kwargs):
            return SimpleNamespace(final_output=raw)

        generator._run_agent = run_agent
        result = await Gen._run_stage(
            generator,
            SimpleNamespace(name="BindAgent"),
            id="run",
            sub_id="BindAgent",
            context=None,
            build_prompt=lambda: "contract",
            tags=("proposal",),
            bare_json_tag="proposal",
        )
        assert result == {"proposal": {"query": "Do it."}}


@pytest.mark.asyncio
async def test_run_stage_rejects_wrappers_and_reports_malformed_bare_json():
    class BareGen(Gen):
        def load_models(self):
            raise NotImplementedError

        def load_agents(self):
            raise NotImplementedError

        def gen(self, **_overrides):
            raise NotImplementedError

    for raw, error in (
        ('Result: {"query": "Do it."}', "XML tag"),
        ('{"reply": "first line",}', "valid JSON"),
    ):
        generator = object.__new__(BareGen)
        generator.config = SimpleNamespace(max_sdk_turns=3)
        generator.context_manager = GenContextManager()

        async def run_agent(_agent, **_kwargs):
            return SimpleNamespace(final_output=raw)

        async def log(**_kwargs):
            return {}

        generator._run_agent = run_agent
        generator.log = log
        with pytest.raises(AssertionError, match=error):
            await Gen._run_stage(
                generator,
                SimpleNamespace(name="BindAgent"),
                id="run",
                sub_id="BindAgent",
                context=None,
                build_prompt=lambda: "contract",
                tags=("proposal",),
                bare_json_tag="proposal",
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
    assert "finalize your output now" in kept.prompts[1]

    fresh = _Generator([MaxTurnsExceeded("turns")])
    await fresh.fresh(SimpleNamespace(id="run"))
    assert "ran out of turns" in fresh.prompts[1] and "full contract" in fresh.prompts[1]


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
    assert "filled the context window" in generator.prompts[1] and "full contract" in generator.prompts[1]
    assert generator.sessions[0] is not generator.sessions[1]

    exhausted = _Generator([ContextOverflowError("Context limit reached.")] * 3)
    with pytest.raises(ContextOverflowError):
        await exhausted.keep(SimpleNamespace(id="run"))


@pytest.mark.asyncio
async def test_run_stage_nudges_once_in_session_when_the_block_is_missing():
    class BareGen(Gen):
        def load_models(self):
            raise NotImplementedError

        def load_agents(self):
            raise NotImplementedError

        def gen(self, **_overrides):
            raise NotImplementedError

    generator = object.__new__(BareGen)
    generator.config = SimpleNamespace(max_sdk_turns=3)
    generator.context_manager = GenContextManager()
    replies = iter(["I am confident. Final output.", '<plan>{"a": 1}</plan>'])
    inputs = []

    async def run_agent(_agent, **kwargs):
        inputs.append(kwargs["input"])
        return SimpleNamespace(final_output=next(replies))

    async def log(*, output, **_kwargs):
        return {"plan": {"a": 1}} if "<plan>" in output.final_output else {}

    generator._run_agent = run_agent
    generator.log = log
    result = await Gen._run_stage(
        generator, SimpleNamespace(name="PlanAgent"), id="run", sub_id="PlanAgent", context=None,
        build_prompt=lambda: "contract", tags=("plan",),
    )
    assert result == {"plan": {"a": 1}}
    assert len(inputs) == 2 and "<plan>...</plan>" in inputs[1]

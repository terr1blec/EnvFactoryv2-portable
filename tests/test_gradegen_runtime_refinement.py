"""Regression checks for the transport and accounting used by bounded GradeGen resumes."""

from src.utils.decorator import ContextOverflowError
import asyncio
import json
from types import SimpleNamespace

import litellm
import pytest
from agents.models.openai_responses import OpenAIResponsesModel

from scripts.gen.resume_gradegen import _usage
from src.gen import Gen, GenContextManager
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext
from src.gen.grade_gen.grade import GradeSpec
from src.tools.tool_template import get_template
from src.utils.litellm import DegenGuardResponsesModel
from src.utils.pricing import estimate_cost


@pytest.mark.asyncio
@pytest.mark.parametrize('terminal', ['response.completed', 'response.failed', 'cancel'])
async def test_owned_response_stream_closes_on_terminal_or_cancellation(monkeypatch, terminal):
    class Events:
        closed = False

        def __aiter__(self):
            return self

        async def __anext__(self):
            if terminal == 'cancel':
                raise asyncio.CancelledError()
            return SimpleNamespace(type=terminal, response='completed')

        async def aclose(self):
            self.closed = True

    events = Events()

    async def fetch(*_args, **kwargs):
        assert kwargs['stream'] is True
        return events

    monkeypatch.setattr(OpenAIResponsesModel, '_fetch_response', fetch)
    model = object.__new__(DegenGuardResponsesModel)
    model.model = 'gpt-6.1-sol'
    if terminal == 'response.completed':
        assert await model._fetch_response(stream=False) == 'completed'
    else:
        with pytest.raises(asyncio.CancelledError if terminal == 'cancel' else litellm.InternalServerError):
            await model._fetch_response(stream=False)
    assert events.closed


@pytest.mark.asyncio
async def test_request_gate_bounds_case_fanout(monkeypatch):
    active = maximum = 0

    async def run(*_args, **_kwargs):
        nonlocal active, maximum
        active += 1
        maximum = max(active, maximum)
        await asyncio.sleep(0.01)
        active -= 1
        return 'done'

    monkeypatch.setattr('src.gen.Runner.run', run)
    gen = SimpleNamespace(config=SimpleNamespace(connection_max_retries=0), _request_gate=asyncio.Semaphore(2))
    assert await asyncio.gather(*(Gen._run_agent_attempts(gen, None, None) for _ in range(7))) == ['done'] * 7
    assert maximum == 2


def test_sol_alias_and_additive_short_context_pricing():
    assert get_template('gpt-6.1-sol').native_tool_calls
    assert estimate_cost('openai/gpt-6.1-sol', 1000, 100, 100) == pytest.approx(0.00281)
    # Flattened logs cannot determine whether one request exceeded the context tier.
    assert estimate_cost('gpt-6.1-sol', 300000, 0, 3000) == pytest.approx(
        3 * estimate_cost('gpt-6.1-sol', 100000, 0, 1000)
    )


def test_resume_retains_unknown_pricing_instead_of_reporting_free_requests(tmp_path):
    (tmp_path / 'resume_id12345678.json').write_text(json.dumps({'GradeAgent:run': [{
        'usage': {'model': 'unknown-provider', 'prompt_tokens': 1000, 'cache_hit_tokens': 0,
                  'completion_tokens': 100, 'requests': 2},
    }]}))
    usage = _usage(tmp_path, '12345678-context')
    assert usage['cost'] == {}
    assert usage['unpriced_requests'] == {'unknown-provider': 2}
    assert usage['requests'] == {'GradeAgent': 2}


@pytest.mark.asyncio
async def test_new_implementation_audit_drops_stale_session_and_retry_contract(monkeypatch):
    generator = object.__new__(GradeGen)
    generator.config = GradeGenConfig(max_repairs=1, output_max_retries=1)
    generator.context_manager = GenContextManager()
    generator.grade_agent = SimpleNamespace(name='GradeAgent')
    generator.audit_agent = SimpleNamespace(name='AuditAgent')
    generator.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_args: None))
    context = GradeGenContext(
        id='snapshot', run_id='current',
        spec=SimpleNamespace(checks=[SimpleNamespace(
            id='done', kind='subgoal', evidence_kind='state', mistake='Skip it',
        )]),
        trials=[{
            'id': 'current_trial', 'judge_decision': True, 'check_results': {'done': True},
            'trajectory': [{'call_id': 0, 'name': 'Env_act', 'arguments': None,
                            'result': 'Current recorded action'}],
            'state_diff': 'Current accepted effect',
        }],
    )
    sub_id = generator._agent_sub_id(context, generator.audit_agent)
    stale = generator.context_manager.get_session(context.id, sub_id)
    await stale.add_items([{'role': 'user', 'content': 'Stale implementation and attempts'}])
    generator.context_manager.remember_prompt_contract(context.id, sub_id, 'Stale retry contract')

    # Isolate session lifetime from grader compilation; use the real Audit/stage/retry path.
    monkeypatch.setattr('src.gen.grade_gen.validate_context', lambda *_args: None)
    monkeypatch.setattr('src.gen.grade_gen.grade_spec_from_contract',
                            lambda *_args: GradeSpec())
    monkeypatch.setattr('src.gen.grade_gen.compile_grade_fcn', lambda *_args, **_kwargs: object())
    monkeypatch.setattr('src.gen.grade_gen.validate_grade_implementation', lambda *_args: None)
    rounds = iter([[], [{'kind': 'check_mismatch', 'trial_id': 'audit_1', 'check_id': 'done',
                         'expected': False, 'actual': True, 'problem': 'mismatch'}]] * 2)

    def evaluate(context, _grade_fcn):
        context.validation_findings = next(rounds)

    monkeypatch.setattr('src.gen.grade_gen.evaluate_trials', evaluate)
    monkeypatch.setattr('src.gen.grade_gen.validate_audit_labels', lambda *_args: None)
    monkeypatch.setattr('src.gen.grade_gen.validate_contrast_unique', lambda *_args: None)
    monkeypatch.setattr('src.gen.grade_gen.render_outcomes', lambda *_args: 'Current check outcomes')
    versions = iter(['implementation_1', 'implementation_2'])
    seen = []

    async def implement(_context, **_kwargs):
        return next(versions)

    async def run(_agent, *, input, session, **_kwargs):
        assert session is not stale
        assert await session.get_items() == []
        assert generator.context_manager.get_prompt_contract(context.id, sub_id) == input
        assert 'Stale' not in input
        assert 'Current recorded action' in input and 'Current check outcomes' in input
        assert context.grade_fcn in input
        seen.append((session, input))
        await session.add_items([{'role': 'user', 'content': input},
                                 {'role': 'assistant', 'content': 'Prior Audit challenge'}])
        return object()

    async def log(**_kwargs):
        return {'audit': {'challenges': [{
            'check_id': 'done', 'expect': 'fail', 'instruction': 'Leave the record unchanged.',
        }]}}

    async def run_case(_challenge, case_id):
        return {'id': case_id, 'judge_decision': False, 'check_results': {'done': False},
                'target_check_ids': ['done']}

    context.audit_case_runner = run_case
    generator._implement_grade = implement
    generator._run_agent = run
    generator.log = log
    try:
        with pytest.raises(ValueError, match='repair budget'):
            await generator._generate(context)
        assert len(seen) == 2 and seen[0][0] is not seen[1][0]
        assert 'implementation_1' in seen[0][1]
        assert 'implementation_2' in seen[1][1] and 'implementation_1' not in seen[1][1]
    finally:
        generator.context_manager.close_session(context.id)


@pytest.mark.asyncio
async def test_repair_that_leaves_the_same_findings_stops_early(monkeypatch):
    generator = object.__new__(GradeGen)
    generator.config = GradeGenConfig(max_repairs=3, output_max_retries=1)
    generator.grade_agent = SimpleNamespace(name='GradeAgent')
    generator.logger = SimpleNamespace(logger=SimpleNamespace(info=lambda *_args: None))
    context = GradeGenContext(id='stuck',
                              spec=SimpleNamespace(checks=[SimpleNamespace(id='done', mistake='Skip it')]))
    finding = {'kind': 'check_mismatch', 'trial_id': 'noop', 'check_id': 'done', 'expected': False, 'actual': True}

    def evaluate(context, _grade_fcn):
        context.validation_findings = [dict(finding)]

    monkeypatch.setattr('src.gen.grade_gen.validate_context', lambda *_args: None)
    monkeypatch.setattr('src.gen.grade_gen.grade_spec_from_contract', lambda *_args: GradeSpec())
    monkeypatch.setattr('src.gen.grade_gen.compile_grade_fcn', lambda *_args, **_kwargs: object())
    monkeypatch.setattr('src.gen.grade_gen.evaluate_trials', evaluate)
    monkeypatch.setattr('src.gen.grade_gen.implementation_feedback', lambda findings: {'feedback': findings})
    implementations = []

    async def implement(_context, **_kwargs):
        implementations.append(1)
        return 'code'

    generator._implement_grade = implement
    with pytest.raises(ValueError, match='same findings'):
        await generator._generate(context)
    # The first implementation and one repair; the second identical round stops
    assert len(implementations) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["continuation", "overflow", "fresh"])
async def test_grade_repair_attaches_new_cases_and_restarts_with_source_and_all_cases(monkeypatch, mode):
    generator = object.__new__(GradeGen)
    generator.config = SimpleNamespace(output_max_retries=1, max_sdk_turns=3)
    generator.context_manager = GenContextManager()
    generator.grade_agent = SimpleNamespace(name="GradeAgent")
    source = "def evaluate(trajectory, initial_state, final_state):\n    return verdict({})"
    context = GradeGenContext(
        id="repair", grade_fcn=source,
        trials=[{"id": "reference", "trajectory": [], "state_diff": "base evidence"}],
        audit_trials=[
            {"id": "audit_1", "trajectory": [], "state_diff": "previous evidence"},
            {"id": "audit_2", "trajectory": [], "state_diff": "new evidence"},
        ],
    )
    sub_id = "grade"
    prior = generator.context_manager.get_session(context.id, sub_id)
    if mode != "fresh":
        await prior.add_items([{"role": "user", "content": "Base and previous evidence"},
                               {"role": "assistant", "content": source}])
    received, sessions, contracts = [], [], []

    async def run(_agent, *, input, session, **_kwargs):
        received.append(input)
        sessions.append(session)
        contracts.append(generator.context_manager.get_prompt_contract(context.id, sub_id))
        if mode == "overflow" and len(sessions) == 1:
            raise ContextOverflowError("No room for a completion")
        await session.add_items([{"role": "user", "content": input}])
        return SimpleNamespace(final_output=f"<grade>{source}</grade>")

    async def log(**_kwargs):
        return {"grade": source}

    generator._run_agent, generator.log = run, log
    monkeypatch.setattr("src.gen.grade_gen.bind_grade_spec", lambda _spec, implementation, **_kwargs: implementation)
    monkeypatch.setattr("src.gen.grade_gen.compile_grade_fcn", lambda *_args, **_kwargs: SimpleNamespace(
        evaluate=lambda *_args: SimpleNamespace(error=None)))
    monkeypatch.setattr("src.gen.grade_gen.validate_grade_implementation", lambda *_args: None)
    feedback = {"feedback": [{"problem": "Repair the selector"}]}
    try:
        assert await generator._implement_grade(
            context, sub_id=sub_id, feedback=feedback, audit_start=1,
        ) == source
        assert all(source in contract and "base evidence" in contract
                   and "previous evidence" in contract and "new evidence" in contract for contract in contracts)
        if mode != "fresh":
            assert "# New Audit Attempts" in received[0] and "new evidence" in received[0]
            assert "base evidence" not in received[0] and "previous evidence" not in received[0]
            assert source not in received[0]
        if mode == "overflow":
            assert sessions[0] is not sessions[1]
            assert received[1].startswith("# Attempts\n")
            assert source in received[1] and "base evidence" in received[1]
        if mode == "fresh":
            assert source in received[0] and "previous evidence" in received[0]
        previous_source = source
        source = "def evaluate(trajectory, initial_state, final_state):\n    return verdict({'done': (True, {})})"
        context.grade_fcn = source
        feedback = {"feedback": [{"problem": "Repair the currency"}]}
        received.clear()
        contracts.clear()
        await generator._implement_grade(
            context, sub_id=sub_id, feedback=feedback, audit_start=2,
        )
        assert len(received) == 1 and "# New Audit Attempts" not in received[0]
        assert "new evidence" not in received[0]
        assert source in contracts[0] and previous_source not in contracts[0]
        assert "Repair the currency" in contracts[0] and "Repair the selector" not in contracts[0]
    finally:
        generator.context_manager.close_session(context.id)


@pytest.mark.asyncio
@pytest.mark.parametrize("repair", [False, True])
@pytest.mark.parametrize("defect", ["syntax", "runtime"])
async def test_overflow_after_invalid_module_preserves_the_latest_source_and_feedback(monkeypatch, repair, defect):
    generator = object.__new__(GradeGen)
    generator.config = SimpleNamespace(output_max_retries=2, max_sdk_turns=3)
    generator.context_manager = GenContextManager()
    generator.grade_agent = SimpleNamespace(name="GradeAgent")
    previous = "def evaluate(t, i, f):\n    return verdict({})"
    rejected = (
        "def evaluate(trajectory, initial_state, final_state):\n    return verdict({'done':"
        if defect == "syntax" else
        "def evaluate(trajectory, initial_state, final_state):\n    return unknown_value"
    )
    corrected = "def evaluate(trajectory, initial_state, final_state):\n    return verdict({})"
    context = GradeGenContext(
        id="output-overflow", grade_fcn=previous if repair else "",
        trials=[{"id": "reference", "trajectory": [], "state_diff": "Complete regression evidence"}],
    )
    session = generator.context_manager.get_session(context.id, "grade")
    if repair:
        await session.add_items([{"role": "assistant", "content": previous}])
    received = []

    async def run(_agent, *, input, session, **_kwargs):
        received.append(input)
        if len(received) == 2:
            raise ContextOverflowError("Conversation full")
        if len(received) == 3:
            assert await session.get_items() == []
            assert rejected in input and previous not in input
            assert "Complete regression evidence" in input
            assert ("SyntaxError" if defect == "syntax" else "NameError") in input
            if repair:
                assert "Preserve the unaffected check" in input
        source = rejected if len(received) == 1 else corrected
        await session.add_items([{"role": "user", "content": input},
                                 {"role": "assistant", "content": source}])
        return SimpleNamespace(final_output=source)

    async def log(*, output, **_kwargs):
        return {"grade": output.final_output}

    def compile_module(source, **_kwargs):
        compile(source, "<grader>", "exec")
        return SimpleNamespace(evaluate=lambda *_args: SimpleNamespace(
            error="NameError: unknown_value" if source == rejected else None))

    generator._run_agent, generator.log = run, log
    monkeypatch.setattr("src.gen.grade_gen.bind_grade_spec", lambda _spec, source, **_kwargs: source)
    monkeypatch.setattr("src.gen.grade_gen.compile_grade_fcn", compile_module)
    monkeypatch.setattr("src.gen.grade_gen.validate_grade_implementation", lambda *_args: None)
    try:
        assert await generator._implement_grade(
            context, sub_id="grade",
            feedback={"feedback": [{"problem": "Preserve the unaffected check"}]} if repair else None,
        ) == corrected
        assert len(received) == 3 and context.grade_fcn == (previous if repair else "")
    finally:
        generator.context_manager.close_session(context.id)

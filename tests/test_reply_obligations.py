"""Reply asks are semantic Review findings, not per-sentence inventories."""
import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.gen import GenContextManager
from src.gen.query_gen.query import Attempt, Task
from src.gen.query_gen.run import QueryGen
from src.gen.query_gen.review import parse_review, review
from src.utils.parser import parse_structured_output
from test_answer_delivery import FINAL, INITIAL, TABLE, bound_grader, events
from test_query_writing_review import CITY_REQUEST, _contract


def test_existing_frozen_delivery_still_punishes_omitted_reply():
    grader = bound_grader()[1]
    assert grader.evaluate(events(TABLE), INITIAL, FINAL).success
    missing = grader.evaluate(events(None), INITIAL, FINAL)
    assert not missing.success and missing.reward < 1 and not missing.delivery['passed']


def test_action_only_courtesy_needs_no_reply_inventory():
    request = 'Finish the review. Let me know once it is done.'
    spec, evidence, payload = _contract(request)
    assert parse_review(payload, spec, request, evidence)['accepted']
    assert bound_grader(None)[1].evaluate(events(None), INITIAL, FINAL).success


@pytest.mark.parametrize('outcome', ['propose_gap', 'design_gap', 'design_check'])
def test_unsupported_explanation_routes_to_owner_without_erasing_user_intent(outcome):
    request = 'Retain the store records and explain why they must be retained.'
    spec, evidence, payload = _contract(request)
    owner = 'propose' if outcome == 'propose_gap' else 'design'
    problem = 'Explanation outside typed delivery.'
    if outcome == 'design_check':
        payload['checks'][0].update(verdict=owner, problem=problem)
    else:
        payload['request_gaps'] = [{'quote': 'explain why they must be retained', 'kind': 'unsupported_reply',
                                    'owner': owner, 'problem': problem}]
    result = parse_review(payload, spec, request, evidence)
    assert not result['accepted']
    assert result['feedback'][0]['owner'] == owner


def test_mixed_supported_facts_and_extra_prose_duty_block_only_extra_ask():
    request = 'Tell me the amount and explain why the policy is fair.'
    spec, evidence, payload = _contract(request)
    payload['request_gaps'] = [{'quote': 'explain why the policy is fair', 'kind': 'unsupported_reply',
                               'owner': 'propose', 'problem': 'Extra prose duty outside Design.'}]
    result = parse_review(payload, spec, request, evidence)
    assert not result['accepted'] and len(result['feedback']) == 1
    assert result['feedback'][0]['owner'] == 'propose'
    assert 'never replace explanation' in result['feedback'][0]['suggestion']


@pytest.mark.parametrize('defect', ['missing', 'malformed', 'bad_quote'])
def test_runtime_retries_bad_gap_schema_in_fresh_session(defect):
    spec, evidence, payload = _contract()
    bad = deepcopy(payload)
    if defect == 'missing':
        del bad['request_gaps']
    else:
        bad['request_gaps'] = ({} if defect == 'malformed' else [
            {'quote': 'absent words', 'kind': 'ungraded_ask', 'owner': 'propose', 'problem': 'A gap'}])
    task = Task(query=CITY_REQUEST, spec=spec, reference=Attempt(),
                construction={'evidence': evidence, 'tool_calls': []})
    context = SimpleNamespace(id='reply-review-retry', turns=[], current_turn=SimpleNamespace(init_state={}))
    gen = SimpleNamespace(
        config=SimpleNamespace(output_max_retries=1, max_sdk_turns=3, max_evidence_item_chars=1000),
        context_manager=GenContextManager(), review_agent=SimpleNamespace(name='ReviewAgent'),
        _active_envs=lambda _context: [],
        tool_manager=SimpleNamespace(filter_tools=lambda _active, **kwargs: []),
        _run_agent=AsyncMock(side_effect=[
            SimpleNamespace(final_output=f'<review>{json.dumps(item)}</review>') for item in (bad, payload)]),
        log=AsyncMock(side_effect=lambda **kwargs: parse_structured_output(kwargs['output'].final_output)),
    )
    gen._run_stage = QueryGen._run_stage.__get__(gen)
    try:
        assert asyncio.run(review(gen, context, task, sub_id='review'))['accepted']
        first, second = gen._run_agent.await_args_list
        assert first.kwargs['session'] is not second.kwargs['session']
    finally:
        gen.context_manager.close_session(context.id)

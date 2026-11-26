"""Offline reply-boundary regressions; inventories remain model semantic judgments."""
import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

from src.gen import GenContextManager
from src.gen.query_gen.query import Attempt, Task
from src.gen.query_gen.run import QueryGen
from src.gen.query_gen.review import review
from src.utils.parser import parse_structured_output

import pytest

from src.gen.query_gen.review import parse_review
from src.gen.task_contract import TaskCheck, TaskSpec, validate_evidence
from src.utils.decorator import ModelOutputValidationError
from test_answer_delivery import (FINAL, INITIAL, REQUEST, REQUESTED, SPEC, TABLE, TOOLS,
                                  _review, bound_grader, events, raw_evidence)


def strict(value, spec=SPEC, request=REQUEST, evidence=None):
    return parse_review(value, spec, request, raw_evidence() if evidence is None else evidence,
                        require_reply_obligations=True)


def inventory(fields=REQUESTED):
    value = _review(deepcopy(fields))
    value['clauses'][0]['reply_obligations'] = []
    value['clauses'][1]['reply_obligations'] = [
        {'quote': 'give me each attributed order reference with its gross USD and its current order state',
         'coverage': 'facts'},
        {'quote': 'read the worksheet off the desk at one stated instant', 'coverage': 'facts'},
    ]
    return value


def test_legacy_simultaneous_omission_and_business_only_reward_boundary():
    evidence = validate_evidence(raw_evidence(None), SPEC, REQUEST, require_bindings=True, tools=TOOLS)
    assert parse_review(_review({}), SPEC, REQUEST, evidence)['accepted'] is True
    report = bound_grader(None)[1].evaluate(events(None), INITIAL, FINAL)
    assert report.success is True and report.reward == 1 and report.delivery == {}
    with pytest.raises(ModelOutputValidationError, match='reply_obligations'):
        strict(_review({}), evidence=evidence)


def retention(coverage='unsupported'):
    request = 'Retain the store records and explain why they must be retained.'
    spec = TaskSpec(goal='Retain records', rationale='Synthetic store retention', levers=[], checks=[
        TaskCheck('retain', 'subgoal', 'Retain store records', 'state', 'Delete records')])
    evidence = {'retain': {'task_description': 'Retain the store records', 'binding': {
        'assertions': [{'id': 'rows', 'op': 'rows_equal', 'scope': 'all store retention records',
        'fields': ['status'], 'expected': [{'status': 'retained'}],
        'sources': [{'kind': 'request', 'quote': 'Retain the store records'}]}],
        'allowed_variation': 'Any supported retention route.'}}}
    evidence = validate_evidence(evidence, spec, request, require_bindings=True)
    value = {'checks': [{'check_id': 'retain', 'verdict': 'ok', 'problem': ''}], 'levers': [],
             'clauses': [{'sentence': 1, 'kind': 'obligation',
                          'assertions': {'retain': {'rows': ['status']}}, 'mandatory_fields': {},
                          'answer_fields': {}, 'reply_obligations': [
                              {'quote': 'explain why they must be retained', 'coverage': coverage}],
                          'why': 'The rows establish retention.', 'problem': '', 'violation': ''}]}
    return value, spec, request, evidence


def test_store_retention_explanation_blocks_even_when_state_and_checks_are_ok():
    from src.gen.grade_gen.grade import bind_grade_spec, compile_grade_fcn, grade_spec_from_contract

    value, spec, request, evidence = retention()
    observer = '''
def observe(check_id, assertion_id, trajectory, initial_state, final_state):
    return [{"status": row["status"], "@record": row["@record"]}
            for row in table(final_state, "records", env="Store").values()]
'''
    grader = compile_grade_fcn(bind_grade_spec(grade_spec_from_contract(spec, evidence), observer, drift={}))
    initial = {'Store': {'records': {'R-1': {'status': 'pending'}}}}
    final = {'Store': {'records': {'R-1': {'status': 'retained'}}}}
    for reply in (None, 'Records retained because policy requires preserving the audit trail.'):
        trajectory = [] if reply is None else [
            {'name': 'final_reply', 'arguments': None, 'result': reply}]
        report = grader.evaluate(trajectory, initial, final)
        assert report.success and report.reward == 1 and report.delivery == {}
    legacy = deepcopy(value)
    del legacy['clauses'][0]['reply_obligations']
    assert parse_review(legacy, spec, request, evidence)['accepted']
    result = strict(value, spec, request, evidence)
    assert not result['accepted']
    finding = result['feedback'][0]
    assert finding['owner'] == 'design'
    assert 'Unsupported reply delivery boundary' in finding['problem']
    assert 'without losing the requested deliverable' in finding['suggestion']


def test_facts_inventory_accepted_and_existing_host_punishes_omitted_reply():
    assert strict(inventory())['accepted']
    grader = bound_grader()[1]
    assert grader.evaluate(events(TABLE), INITIAL, FINAL).success
    missing = grader.evaluate(events(None), INITIAL, FINAL)
    assert not missing.success and missing.reward < 1 and not missing.delivery['passed']


def test_facts_need_nonempty_fields_and_existing_delivery_coverage():
    for fields in ({}, {'worksheet': {}}):
        assert not strict(inventory(fields), evidence=raw_evidence(None))['accepted']
    with pytest.raises(ModelOutputValidationError, match='answer_fields'):
        strict(inventory({'worksheet': {'worksheet_rows': []}}), evidence=raw_evidence(None))
    result = strict(inventory(), evidence=raw_evidence(None))
    assert not result['accepted']
    assert 'no binding.answer_facts item freezes them' in result['feedback'][0]['problem']


def test_action_only_empty_inventory_valid():
    value, spec, _, evidence = retention()
    value['clauses'][0]['reply_obligations'] = []
    assert strict(value, spec, 'Retain the store records.', evidence)['accepted']


def test_mixed_facts_and_unsupported_in_one_sentence_rejects():
    value = inventory()
    value['clauses'][1]['reply_obligations'].append(
        {'quote': 'explain the attribution reasons', 'coverage': 'unsupported'})
    request = REQUEST[:-1] + ' and explain the attribution reasons.'
    result = strict(value, request=request)
    assert not result['accepted'] and any(f['owner'] == 'design' for f in result['feedback'])


@pytest.mark.parametrize('bad', [None, {}, 'facts', [{}], [{'quote': '', 'coverage': 'facts'}],
    [{'quote': 'give me each attributed order reference', 'coverage': 'prose'}],
    [{'quote': 'give me each attributed order reference', 'coverage': []}],
    [{'quote': 'give me each attributed order reference', 'coverage': 'facts', 'extra': True}],
    [{'quote': 'Move order ORD-7103', 'coverage': 'facts'}],
    [{'quote': 'invented quotation', 'coverage': 'unsupported'}]])
def test_malformed_inventory_or_quote_retries_review(bad):
    value = inventory()
    value['clauses'][1]['reply_obligations'] = bad
    with pytest.raises(ModelOutputValidationError, match='reply_obligations'):
        strict(value)


@pytest.mark.parametrize('defect', ['missing', 'malformed', 'bad_quote'])
def test_runtime_retries_inventory_defects_in_fresh_session(defect):
    from test_query_writing_review import CITY_REQUEST, _contract

    spec, evidence, payload = _contract()
    for clause in payload['clauses']:
        clause['reply_obligations'] = []
    bad = deepcopy(payload)
    if defect == 'missing':
        del bad['clauses'][0]['reply_obligations']
    else:
        bad['clauses'][0]['reply_obligations'] = (
            {} if defect == 'malformed' else [{'quote': 'absent words', 'coverage': 'facts'}])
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


def test_quotes_use_existing_case_whitespace_and_ellipsis_convention():
    value = inventory()
    value['clauses'][1]['reply_obligations'] = [
        {'quote': 'GIVE me ... current   order state', 'coverage': 'facts'}]
    assert strict(value)['accepted']

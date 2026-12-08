"""Documented owner references and per-version questionnaires stay authoritative."""
from copy import deepcopy

import pytest

from envs_verified.tools.ApplicationDesk import ApplicationDesk
from envs_verified.tools.OpeningBoard import OpeningBoard
from envs_verified.tools.FieldDesk import FieldDesk
from envs_verified.tools.TabDesk import TabDesk, validate_authoring


def test_existing_conversation_note_belongs_to_actual_board_candidate():
    board = OpeningBoard({}).get_candidate_profile()
    desk = ApplicationDesk({})
    assert board['candidate_reference'] == 'CND-1042'
    assert desk.config.candidates[board['candidate_reference']].full_name == board['full_name']
    assert desk.config.candidates[board['candidate_reference']].phone == board['phone']
    notes = list(desk.config.conversation_notes.values())
    assert len(notes) == 1
    assert notes[0].candidate_reference == board['candidate_reference']
    assert notes[0].occurred_on == '2026-07-15'
    assert 'evening shifts' in notes[0].body
    assert not any(r.candidate_reference == board['candidate_reference'] for r in desk.config.resumes.values())
    assert not any(p.candidate_reference == board['candidate_reference'] for p in desk.config.preferences.values())
    loaded = ApplicationDesk(desk.config.model_dump())
    assert loaded.config.model_dump() == desk.config.model_dump()


def payload(text='原文 \"quoted\"\nsecond line'):
    declared = []
    for q in FieldDesk({}).get_form_version(4)['questions']:
        target = {'question_code': q['code']}
        if q['type'] == 'SINGLE_ANSWER':
            target.update(question_type='categorical', answer_options=[{'code': c, 'label': c} for c in q['options']])
        elif q['type'] == 'SCALE':
            target.update(question_type='rating_1_5', scale_min=q['scale_min'], scale_max=q['scale_max'])
        else:
            target.update(question_type='text', max_length=q['max_length'])
        declared.append(target)
    return dict(study_case='CVT-2026-07', set_version=3, brief_version=2, form_version=4,
                window_start='2026-07-06', window_end='2026-07-17', issued_at='2026-07-18T10:00:00-07:00',
                counts={'usable': 1, 'withdrawn': 0, 'excluded': 0, 'total': 1}, questions=declared,
                usable_responses=[{'response_id': 'UNIT-TEXT-1', 'site_code': 'S01',
                    'captured_at': '2026-07-10T15:00:00+00:00',
                    'answers': {'Q1': 'COMMUTE', 'Q2': 'DAILY', 'Q3': 'CASH', 'Q4': 'NONE',
                                'Q5': 3, 'Q6': 4, 'Q7': 'YES', 'Q8': text}}],
                withdrawn_response_ids=[], excluded_response_ids=[], content_digest='a' * 64)


@pytest.mark.parametrize('text', ['原文 \"quoted\"\nsecond line', '', None])
def test_producer_question_catalog_and_text_are_preserved_in_new_snapshot(text):
    desk = TabDesk({})
    before = deepcopy(desk.config.model_dump())
    result = desk.record_response_set_version(**payload(text))
    assert 'error' not in result, result
    assert result['set_version'] == 3
    current = desk._response_set(3)
    assert current.usable_responses[0].answers['Q8'] == text
    assert current.questions[-1].question_type == 'text'
    assert current.questions[-1].max_length == 500
    assert desk._response_set(2).usable_responses[0].answers == next(
        r for s in before['response_sets'].values() if s['set_version'] == 2 for r in s['usable_responses'])['answers']
    assert TabDesk(desk.config.model_dump()).config.model_dump() == desk.config.model_dump()


@pytest.mark.parametrize('text', [17, True, 'x' * 501])
def test_invalid_text_is_refused_before_any_state_change(text):
    desk = TabDesk({});before = deepcopy(desk.config.model_dump())
    result = desk.record_response_set_version(**payload(text))
    assert result.get('success') is False, result
    assert result['error']['code'] == 'invalid_text_answer'
    assert desk.config.model_dump() == before


@pytest.mark.parametrize('limit', [-1, 0, True, '500'])
def test_text_limit_requires_positive_integer_without_mutation(limit):
    desk = TabDesk({});before = deepcopy(desk.config.model_dump());data = payload()
    data['questions'][-1]['max_length'] = limit
    result = desk.record_response_set_version(**data)
    assert result.get('success') is False, result
    assert result['error']['code'] == 'invalid_text_length'
    assert desk.config.model_dump() == before

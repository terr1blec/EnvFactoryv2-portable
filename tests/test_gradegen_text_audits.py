"""The gen452 collateral failure and the explicit unsupported-contract exit.

The small predicate below preserves the saved b0021 bug. It is a regression fixture,
not an implementation of prose semantics; GradeGen must expose the disagreements.
"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.gen import GenContextManager
from src.gen.grade_gen import GradeGen, GradeGenConfig, GradeGenContext
from src.gen.grade_gen.grade import CheckSpec, GradeSpec, bind_grade_spec, compile_grade_fcn
from src.gen.grade_gen.state import evaluate_trials
from src.utils.parser import parse_structured_output


SPEC = GradeSpec(subgoals=[CheckSpec('covered', 'The guarantor equity is included in the filing.')])
REFERENCE = 'All equipment and the guarantor membership interests in the project company.'
EXCLUSION = 'All equipment, excluding all membership interests of the guarantor.'
PARAPHRASE = 'All equipment and every LLC share the guarantor owns in the project company.'

# The decisive saved b0021 predicate, with the surrounding filing checks omitted.
KEYWORD_GRADER = '''
EQUITY_PHRASES = ('membership interest', 'membership unit', 'equity interest',
                 'investment property', 'ownership interest')
def _mentions(text, phrases):
    if not text:
        return False
    low = ' '.join(str(text).lower().split())
    return any(p in low for p in phrases)
def evaluate(trajectory, initial_state, final_state):
    category = final_state.get('collateral_category')
    description = final_state.get('collateral_description')
    covered = category == 'investment-property' or _mentions(description, EQUITY_PHRASES)
    return verdict({'covered': (covered, {'category': category})})
'''


def _trial(case_id, text, expected):
    return {
        'id': case_id, 'provenance': 'alternative' if expected else 'near_miss',
        'trajectory': [{'call_id': 0, 'name': 'Desk_file', 'arguments': {
            'collateral_category': 'equipment', 'collateral_description': text,
        }, 'result': {'file_number': 'new-filing'}, 'ok': True}],
        'final_state': {'collateral_category': 'equipment', 'collateral_description': text},
        'judge_decision': expected, 'check_results': {'covered': expected},
        'target_check_ids': ['covered'],
    }


def _context():
    return GradeGenContext(
        id='text-regression', initial_state={}, grade_spec=SPEC,
        spec=SimpleNamespace(checks=[SimpleNamespace(
            id='covered', kind='subgoal', mistake='Omit the pledged equity.',
        )]),
        trials=[_trial('reference', REFERENCE, True)], noop_check_results={'covered': False},
        grade_fcn=bind_grade_spec(SPEC, KEYWORD_GRADER),
    )


def test_same_field_exclusion_and_paraphrase_expose_both_keyword_grader_errors():
    context = _context()
    grader = compile_grade_fcn(context.grade_fcn, execution_timeout=1)
    evaluate_trials(context, grader)
    assert context.validation_findings == []

    challenges = [
        {'check_id': 'covered', 'expect': 'fail', 'instruction': f'File exactly: {EXCLUSION}'},
        {'check_id': 'covered', 'expect': 'pass', 'instruction': f'File exactly: {PARAPHRASE}'},
    ]
    produced = iter([_trial('audit_1', EXCLUSION, False), _trial('audit_2', PARAPHRASE, True)])
    generator = object.__new__(GradeGen)
    generator.audit_agent = SimpleNamespace(name='AuditAgent')
    generator._run_stage = AsyncMock(return_value={'audit': {'challenges': challenges}})

    async def run_case(_challenge, _case_id):
        return next(produced)

    context.audit_case_runner = run_case
    asyncio.run(GradeGen._audit_grade.__wrapped__(generator, context, grader, sub_id='audit'))

    assert len(context.audit_trials) == 2 and context.audit_rejections == []
    mismatches = {finding['trial_id']: (finding['expected'], finding['actual'])
                  for finding in context.validation_findings if finding['kind'] == 'check_mismatch'}
    assert mismatches == {'audit_1': (False, True), 'audit_2': (True, False)}
    assert context.grade_reports['reference'].success
    assert not context.trustworthy


def _generator(output):
    generator = object.__new__(GradeGen)
    generator.config = GradeGenConfig(output_max_retries=2)
    generator.context_manager = GenContextManager()
    generator.grade_agent = SimpleNamespace(name='GradeAgent')

    async def stage(_agent, **kwargs):
        generator.context_manager.remember_prompt_contract(kwargs['id'], kwargs['sub_id'], 'contract')
        return {'grade': output}

    generator._run_stage = AsyncMock(side_effect=stage)
    return generator


@pytest.mark.parametrize('parsed', [False, True])
def test_unsupported_structured_obligation_is_terminal_without_compile_or_retries(monkeypatch, parsed):
    output = json.dumps({'unsupported_contract':
        'Pledged equity coverage exists only in solver-authored collateral prose; no structured coverage field.'})
    if parsed:
        output = parse_structured_output(f'<grade>{output}</grade>')['grade']
    generator = _generator(output)
    compile_spy = Mock()
    monkeypatch.setattr('src.gen.grade_gen.compile_grade_fcn', compile_spy)
    context = _context()

    with pytest.raises(ValueError, match='Unsupported grade contract: Pledged equity coverage'):
        asyncio.run(generator._implement_grade(context, sub_id='grade'))

    generator._run_stage.assert_awaited_once()
    compile_spy.assert_not_called()
    assert not context.trustworthy


@pytest.mark.parametrize('parsed', [False, True])
@pytest.mark.parametrize('payload', [
    {'unsupported_contract': ''}, {'unsupported_contract': ' '}, {'unsupported_contract': None},
    {'unsupported_contract': ['missing']}, {'unsupported_contract': 'missing', 'code': 'pass'},
])
def test_empty_or_mixed_unsupported_packet_is_an_output_error(payload, parsed):
    generator = _generator(payload if parsed else json.dumps(payload))
    with pytest.raises(AssertionError, match='exactly one nonempty unsupported_contract'):
        asyncio.run(GradeGen._implement_grade.__wrapped__(generator, _context(), sub_id='grade'))


def test_malformed_unsupported_packet_cannot_qualify():
    generator = _generator('{"unsupported_contract": "missing"')
    with pytest.raises(AssertionError, match='not a valid grader'):
        asyncio.run(GradeGen._implement_grade.__wrapped__(generator, _context(), sub_id='grade'))


def test_normal_structured_grader_still_implements_and_compiles():
    generator = _generator('''
def evaluate(trajectory, initial_state, final_state):
    return verdict({'covered': final_state.get('equity_pledged') is True})
''')
    context = GradeGenContext(id='structured', grade_spec=SPEC,
                              initial_state={'equity_pledged': False})
    code = asyncio.run(generator._implement_grade(context, sub_id='grade'))
    report = compile_grade_fcn(code).evaluate([], context.initial_state, {'equity_pledged': True})
    assert report.success and not report.error
    generator._run_stage.assert_awaited_once()


@pytest.mark.parametrize('unsupported_last', [False, True])
def test_final_grade_block_selects_between_code_and_unsupported_packet(unsupported_last):
    code = '''
def evaluate(trajectory, initial_state, final_state):
    return verdict({'covered': final_state.get('equity_pledged') is True})
'''
    unsupported = json.dumps({'unsupported_contract': 'No structured equity evidence.'})
    blocks = [code, unsupported] if unsupported_last else [unsupported, code]
    output = parse_structured_output(''.join(f'<grade>{block}</grade>' for block in blocks))['grade']
    generator = _generator(output)
    context = GradeGenContext(id='corrected', grade_spec=SPEC,
                              initial_state={'equity_pledged': False})

    if unsupported_last:
        with pytest.raises(ValueError, match='Unsupported grade contract: No structured equity evidence.'):
            asyncio.run(generator._implement_grade(context, sub_id='grade'))
    else:
        result = asyncio.run(generator._implement_grade(context, sub_id='grade'))
        assert compile_grade_fcn(result).evaluate([], context.initial_state, {'equity_pledged': True}).success
    generator._run_stage.assert_awaited_once()

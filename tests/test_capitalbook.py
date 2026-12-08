"""Final-cent allocation preserves displayed precision and immutable evidence."""
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP

import pytest

from envs_verified.tools.CapitalBook import CapitalBook


def cents(value):
    return Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def prepared():
    book = CapitalBook({})
    mirror = book.mirror_portfolio_statement(
        portfolio_statement_ref='PB-STMT-2026-07-20-001', statement_date='2026-07-20',
        closing_cash_usd=23044, positions=[{'symbol': 'BTC', 'quote_currency': 'USD',
            'asset_class': 'digital_asset', 'settled_quantity': 0.18}],
        settlement_ref='STL-2026-000001', instruction_ref='instr_0001',
        approval_ref='apr_0001', order_ref='ORD-20260720-0001', execution_ref='EXE-20260720-0001',
    )
    assert 'error' not in mirror
    mark = book.record_valuation_mark(
        mirror_ref=mirror['mirror_ref'], symbol='BTC', mark_kind='MARKET_CLOSE',
        source_ref='SER-0004', price_date='2026-07-17', price=65120.4, quote_currency='USD',
    )
    assert 'error' not in mark
    return book, mirror['mirror_ref']


def test_saved_marketdesk_case_issues_with_final_cent_rounding_and_frozen_history():
    book, mirror = prepared()
    opening = deepcopy(book.config.model_dump())
    preview = book.preview_valuation(mirror)
    assert book.config.model_dump() == opening
    assert preview['gross_asset_value_usd'] == 34765.67
    assert preview['unit_value_usd'] == 6.9531
    assert preview['rounding_residual_usd'] == 0.02
    assert preview['rounding_tolerance_usd'] == 0.07
    valuation = book.build_valuation(mirror)
    assert valuation['rounding_residual_usd'] == preview['rounding_residual_usd']
    issued = book.issue_member_statements(valuation['valuation_ref'])
    assert 'error' not in issued
    statements = issued['statements']
    assert len(statements) == 7
    total = sum((Decimal(str(s['member_value_usd'])) for s in statements), Decimal('0'))
    assert total == Decimal('34765.65')
    assert cents(Decimal('34765.67') - total) == Decimal('0.02')
    assert all(s['unit_value_usd'] == 6.9531 for s in statements)
    historical = opening['statements']
    after = book.config.model_dump()['statements']
    mutable = {'status', 'status_reason', 'superseded_by_statement_no', 'superseded_at'}
    for number, old in historical.items():
        assert {k: v for k, v in after[number].items() if k not in mutable} == {
            k: v for k, v in old.items() if k not in mutable}
    reloaded = CapitalBook(book.config.model_dump())
    assert reloaded.config.model_dump() == book.config.model_dump()


@pytest.mark.parametrize('gross', ['0', '0.01', '1', '123.45', '34765.67', '50000', '1000000.03'])
def test_amounts_keep_rounding_residual_within_unchanged_tolerance(gross):
    book = CapitalBook({})
    register, members, member_total = book._register_snapshot()
    units = Decimal(str(register.total_units_outstanding))
    rows = book._member_amounts(Decimal(gross), units, members)
    assert units == member_total
    assert [m.member_ref for m, _ in rows] == [m.member_ref for m in members]
    assert abs(Decimal(gross) - sum((amount for _, amount in rows), Decimal('0'))) <= Decimal('0.07')
    for member, amount in rows:
        assert amount == cents(Decimal(gross) * Decimal(str(member.units_held)) / units)


def test_legacy_built_valuation_is_refused_without_rewriting_then_discarded_and_rebuilt():
    book, mirror = prepared()
    valuation = book.build_valuation(mirror)
    state = book.config.model_dump()
    state['valuations'][valuation['valuation_ref']]['rounding_residual_usd'] = 0.15
    legacy = CapitalBook(state)
    before = deepcopy(legacy.config.model_dump())
    refused = legacy.issue_member_statements(valuation['valuation_ref'])
    assert refused['error']['code'] == 'valuation_math_changed'
    assert legacy.config.model_dump() == before
    old = legacy.discard_capital_valuation(valuation['valuation_ref'])
    assert old['rounding_residual_usd'] == 0.15
    assert old['status'] == 'discarded'
    rebuilt = legacy.build_valuation(mirror)
    assert rebuilt['valuation_ref'] != valuation['valuation_ref']
    assert rebuilt['rounding_residual_usd'] == 0.02
    assert 'error' not in legacy.issue_member_statements(rebuilt['valuation_ref'])
    assert legacy.config.valuations[valuation['valuation_ref']].rounding_residual_usd == 0.15


@pytest.mark.parametrize('change', ['zero_units', 'register_mismatch', 'wrong_display'])
def test_invalid_frozen_valuation_or_register_cannot_issue_or_mutate(change):
    book, mirror = prepared()
    valuation = book.build_valuation(mirror)
    state = book.config.model_dump()
    if change == 'zero_units':
        state['valuations'][valuation['valuation_ref']]['club_units_outstanding'] = 0.0
    elif change == 'register_mismatch':
        state['register']['total_units_outstanding'] += 1.0
    else:
        state['valuations'][valuation['valuation_ref']]['unit_value_usd'] += 0.0001
    changed = CapitalBook(state)
    before = deepcopy(changed.config.model_dump())
    refused = changed.issue_member_statements(valuation['valuation_ref'])
    assert 'error' in refused
    assert changed.config.model_dump() == before

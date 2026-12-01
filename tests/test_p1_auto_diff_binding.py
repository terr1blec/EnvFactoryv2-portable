from types import SimpleNamespace

import pytest

from src.gen.query_gen.binding_draft import build_binding_draft, apply_field_annotations, AnnotationError
from src.gen.grade_gen.bindings import validate_binding, undisposed_choices


def fixture():
    spec = SimpleNamespace(checks=[SimpleNamespace(id='transport')])
    initial = {'Env': {'offer_versions': {'o1': {'contact_name': 'Old', 'contact_phone': '0', 'estimated_pounds': 1}}, 'transports': {}}}
    values = {'contact_name': 'Alice', 'contact_phone': '123', 'estimated_pounds': 20}
    final = {'Env': {'offer_versions': {'o1': values}, 'transports': {'t1': {'transport_id': 'TRN-2026-0005', 'weight': 20}}}}
    trajectory = [{'name': 'update_offer', 'arguments': values, 'result': {'ok': True}, 'ok': True}, {'name': 'create_transport', 'arguments': {'weight': 20}, 'result': {'transport_id': 'TRN-2026-0005'}, 'ok': True}]
    for i, event in enumerate(trajectory):
        event['call_id'] = i
    return spec, initial, final, trajectory


def test_real_shape_and_compilation():
    spec, initial, final, trajectory = fixture()
    draft = build_binding_draft(spec, initial, final, trajectory)
    assert len(draft.mutations) == 5
    generated = next(m for m in draft.mutations if m.field == 'transport_id')
    assert (generated.value_origin, generated.suggested_disposition) == ('tool_generated', 'join_key')
    assert all(m.value_origin == 'call_arg' for m in draft.mutations if m.field.startswith('contact_'))
    annotations = {m.mutation_id: {'check_id': 'transport', 'disposition': 'exact'} for m in draft.mutations if m.value_origin == 'call_arg'}
    evidence = apply_field_annotations(draft, annotations, spec)
    validate_binding(evidence['transport']['binding'], '')
    assert undisposed_choices(evidence, initial, final, trajectory) == []
    assert 'TRN-2026-0005' not in str(evidence)


def test_errors():
    spec, initial, final, trajectory = fixture()
    draft = build_binding_draft(spec, initial, final, trajectory)
    with pytest.raises(AnnotationError) as err:
        apply_field_annotations(draft, {}, spec)
    assert err.value.problems[0]['error'] == 'missing_annotation'
    with pytest.raises(AnnotationError) as err:
        apply_field_annotations(draft, {'m0': {'check_id': 'bad'}}, spec)
    assert any(p['error'] == 'invalid_check_id' for p in err.value.problems)


def test_nested_delete_bookkeeping():
    spec = SimpleNamespace(checks=[])
    initial = {'E': {'rows': {'a': {'nested': {'x': 1}, 'updated_at': 'old'}, 'b': {'x': 1}}}}
    final = {'E': {'rows': {'a': {'nested': {'x': 2}, 'updated_at': 'new'}, 'c': {'x': 3}}}}
    draft = build_binding_draft(spec, initial, final, [])
    assert [(m.record_id, m.field, m.op) for m in draft.mutations] == [('a', 'nested.x', 'update'), ('b', 'x', 'delete'), ('c', 'x', 'add')]
    assert draft.added_records[0]['record_id'] == 'c'
    assert draft.deleted_records[0]['record_id'] == 'b'

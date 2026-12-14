"""Deterministic state inventory; annotations, not inferred intent, freeze values."""
from copy import deepcopy
from dataclasses import asdict, dataclass
import json
import re

from src.gen.grade_gen.helpers import _gg_records, _gg_stable, _gg_same, calls
from src.gen.grade_gen.bindings import _gg_leaves
from src.gen.evidence import normalize_trajectory


@dataclass
class FieldMutation:
    mutation_id: str
    env: str
    collection: str
    record_id: str
    field: str
    op: str
    before: object
    after: object
    value_origin: str
    suggested_disposition: str
    source_handle: dict

    def to_dict(self):
        return asdict(self)


@dataclass
class BindingDraft:
    mutations: list[FieldMutation]
    added_records: list[dict]
    deleted_records: list[dict]
    generated_id_fields: list[str]
    check_scaffold: dict[str, dict]

    def to_dict(self):
        return asdict(self)


class AnnotationError(ValueError):
    def __init__(self, problems):
        self.problems = problems
        super().__init__(json.dumps(problems, sort_keys=True))


def build_binding_draft(spec, initial_state, final_state, executed_trajectory):
    raw = executed_trajectory or []
    events = calls(raw if all(isinstance(e, dict) and 'arguments' in e and 'result' in e for e in raw)
                   else normalize_trajectory(raw))
    args = [(idx, p.rsplit('.', 1)[-1], v, e) for idx, e in enumerate(events)
            for p, v in _gg_leaves(e['arguments'])]
    results = [(idx, v, e) for idx, e in enumerate(events) for _, v in _gg_leaves(e['result'])]
    initial_leaves = [v for _, v in _gg_leaves(initial_state)]
    draft = BindingDraft([], [], [], [], {c.id: {} for c in spec.checks})
    for env in sorted(set(initial_state) | set(final_state)):
        old, new = _gg_records(initial_state.get(env)), _gg_records(final_state.get(env))
        for collection in sorted(set(old) | set(new)):
            a, b = old.get(collection, {}), new.get(collection, {})
            for rid in sorted(set(a) | set(b)):
                ref = {'env': env, 'collection': collection, 'record_id': rid}
                if rid not in a:
                    draft.added_records.append(deepcopy(ref))
                if rid not in b:
                    draft.deleted_records.append(deepcopy(ref))
                before = dict(_gg_leaves(_gg_stable(a[rid]))) if rid in a else {}
                after = dict(_gg_leaves(_gg_stable(b[rid]))) if rid in b else {}
                for field in sorted(set(before) | set(after)):
                    if field in before and field in after and _gg_same(before[field], after[field]):
                        continue
                    value = after.get(field)
                    leaf = field.rsplit('.', 1)[-1]
                    sup_hit = next(((idx, e) for idx, p, v, e in args if field in after and _gg_same(v, value)
                                    and (p == leaf or isinstance(value, str))), None)
                    ret_hit = next(((idx, e) for idx, v, e in results if field in after and _gg_same(v, value)), None)
                    supplied = sup_hit[1] if sup_hit else None
                    returned = ret_hit[1] if ret_hit else None
                    identity = bool(re.search(r'(^|_)(id|number|code|version|revision|timestamp)$', leaf))
                    is_revision = leaf in {'version', 'previous_version', 'revision'}
                    existed_in_initial = any(_gg_same(value, iv) for iv in initial_leaves)
                    allocated_first = (
                        returned is not None and identity
                        and (is_revision or not existed_in_initial)
                        and (sup_hit is None or ret_hit[0] < sup_hit[0])
                    )
                    if allocated_first:
                        origin = 'tool_generated'
                    elif supplied:
                        origin = 'call_arg'
                    elif returned and identity and (is_revision or not existed_in_initial):
                        origin = 'tool_generated'
                    else:
                        origin = 'derived_or_unknown'
                    path = f'{env}.{collection}.{field}'
                    if origin == 'tool_generated':
                        draft.generated_id_fields.append(path)
                    event = (returned if origin == 'tool_generated' else supplied or returned) or (events[-1] if events else {})
                    handle = {**ref, 'path': path, 'tool': event.get('name'), 'call_id': event.get('call_id')}
                    draft.mutations.append(FieldMutation(
                        f'm{len(draft.mutations)}', env, collection, rid, field,
                        'add' if field not in before else 'delete' if field not in after else 'update',
                        deepcopy(before.get(field)), deepcopy(value), origin,
                        'join_key' if origin == 'tool_generated' else 'exact' if origin == 'call_arg' else 'unbound', handle))
    draft.generated_id_fields = sorted(set(draft.generated_id_fields))
    return draft


def apply_field_annotations(draft, annotations, spec):
    checks = {c.id for c in spec.checks}
    known = {m.mutation_id for m in draft.mutations}
    problems = [{'mutation_id': key, 'error': 'unknown_mutation'} for key in annotations.keys() - known]
    for m in draft.mutations:
        ann = annotations.get(m.mutation_id)
        if ann is None:
            if m.value_origin == 'call_arg':
                problems.append({'mutation_id': m.mutation_id, 'field': m.source_handle['path'], 'error': 'missing_annotation'})
            continue
        if not isinstance(ann, dict) or ann.get('check_id') not in checks:
            problems.append({'mutation_id': m.mutation_id, 'error': 'invalid_check_id'})
        elif ann.get('disposition') not in ('exact', 'predicate', 'unbound'):
            problems.append({'mutation_id': m.mutation_id, 'error': 'invalid_disposition'})
        elif ann['disposition'] == 'predicate' and not isinstance(ann.get('predicate'), dict):
            problems.append({'mutation_id': m.mutation_id, 'error': 'missing_predicate'})
    if problems:
        raise AnnotationError(problems)
    evidence = deepcopy(draft.check_scaffold)
    for m in draft.mutations:
        ann = annotations.get(m.mutation_id)
        if ann is None:
            continue
        entry = evidence[ann['check_id']]
        entry.setdefault('basis', 'State mutation inventory; verify public source authority.')
        binding = entry.setdefault('binding', {'assertions': [], 'allowed_variation': 'Unbound fields may vary.', 'unbound_fields': {}})
        if ann['disposition'] == 'unbound':
            binding['unbound_fields'][m.source_handle['path']] = ann.get('reason') or 'Explicitly unbound by annotation.'
        elif ann['disposition'] == 'predicate':
            entry.setdefault('predicates', []).append({'mutation_id': m.mutation_id, 'source_handle': deepcopy(m.source_handle), 'predicate': deepcopy(ann['predicate'])})
        else:
            tool = m.source_handle.get('tool')
            if not tool:
                raise AnnotationError([{'mutation_id': m.mutation_id, 'error': 'missing_public_source'}])
            binding['assertions'].append({'id': m.mutation_id, 'op': 'rows_equal',
                'scope': json.dumps(m.source_handle, sort_keys=True),
                'sources': [{'kind': 'tool', 'tool': tool}], 'fields': [m.field],
                'expected': [] if m.op == 'delete' else [{m.field: deepcopy(m.after)}]})
    return evidence


def render_binding_draft_for_prompt(draft, *, only_paths: set[str] | None = None):
    """Render a compact prompt summary (~200-400 tokens) instead of dumping full handles."""
    grouped = {}
    for m in draft.mutations:
        path = m.source_handle["path"]
        if only_paths is not None and path not in only_paths:
            continue
        bucket = grouped.setdefault(f"{m.env}.{m.collection}[{m.record_id}]", {})
        bucket[m.field] = {"val": m.after, "origin": m.value_origin, "hint": m.suggested_disposition}
    summary = {
        "generated_id_fields_do_not_pin": draft.generated_id_fields,
        "mutated_fields": grouped,
    }
    return (
        "Tool-generated IDs are join keys: do not freeze them as literal expected values.\n"
        + json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
    )

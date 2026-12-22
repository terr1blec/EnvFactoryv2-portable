"""Read authoritative RL rows, or QueryGen openings for construction diagnostics."""
import copy
import glob
import hashlib
import json
from pathlib import Path

from ..runtime.common import _trajectory_to_messages, public_messages
from ..runtime.manager import EvaluationToolManager
from ..runtime.prompts import SOLVER_INSTRUCTION
from .storage import read, write
from .config import ROOT
from .task_eval_store import index_task_bundles, phase_grade_allows_eval, resolve_task_binding
from src.data.task_bundle import LIFECYCLE
from src.gen.evidence import current_time_note
from src.grade.scanner import scan_task_phases
from src.tools.schema_version import task_schema_exporter_version
from src.tools.tool_schema import validate_schema_exporter_version
from src.tools.tool_manager import ENVIRONMENT_NAME
from src.utils.data_root import resolve_data_path
from src.utils.hashing import sha256_json
from src.utils.query_sample import load_query_sample, load_environment_registry, query_sample_paths


def _json_value(value):
    return json.loads(value) if isinstance(value, str) else value


def _load_rl_tasks(selection):
    paths = sorted(glob.glob(selection['rl_jsonl']))
    if not paths:
        raise ValueError(f'No RL dataset matched {selection["rl_jsonl"]}')
    selected_row = selection.get('row')
    if selected_row is not None and (type(selected_row) is not int or selected_row < 0):
        raise ValueError('row must be a nonnegative record index')
    tasks = []
    for path in paths:
        matched = False
        with Path(path).open() as stream:
            row_index = -1
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                row_index += 1
                if selected_row is not None and row_index != selected_row:
                    continue
                row = json.loads(line)
                if 'metadata' in row:
                    meta = _json_value(row['metadata'])
                    envs = _json_value(meta.get('envs'))
                    format_name = 'slime_rl'
                elif 'extra_info' in row and 'envs' in row:
                    meta = _json_value(row['extra_info'])
                    envs = _json_value(row['envs'])
                    format_name = 'verl_rl'
                else:
                    raise ValueError(f'{path}:{line_number}: expected a Slime or verl RL row')
                messages = _json_value(row.get('prompt'))
                state = _json_value(meta.get('initial_state'))
                if not isinstance(messages, list) or not messages or messages[-1].get('role') != 'user':
                    raise ValueError(f'{path}:{line_number}: prompt must end with the current user query')
                query = messages[-1].get('content')
                if not isinstance(query, str) or not query.strip():
                    raise ValueError(f'{path}:{line_number}: current user query is empty')
                if not isinstance(envs, (list, dict)) or not envs or not isinstance(state, dict) or not set(envs).issubset(state):
                    raise ValueError(f'{path}:{line_number}: missing envs or initial_state')
                if meta.get('refine_reference') or _json_value(meta.get('user_turns', [])):
                    raise ValueError('Independent stage evaluation does not accept refine_reference or future user_turns')
                registry = (copy.deepcopy(envs) if isinstance(envs, dict) else
                            selection.get('environment_config') or meta.get('environment_config_path'))
                if not registry:
                    raise ValueError(f'{path}:{line_number}: missing environment paths or environment_config_path')
                difficulty = meta.get('difficulty')
                if not isinstance(difficulty, dict) or not difficulty.get('level'):
                    legacy_level = (meta.get('metrics') or {}).get('difficulty')
                    difficulty = {'level': legacy_level, 'source': 'QueryGen Forward Judge'} if legacy_level else None
                tasks.append({'source': {'format': format_name, 'rl_jsonl': str(Path(path).resolve()),
                                         'row': row_index, 'line': line_number, 'dataset_id': row.get('id')},
                              'query': query, 'messages': copy.deepcopy(messages),
                               'schema_exporter_version': validate_schema_exporter_version(meta.get('schema_exporter_version', 1)),
                              'envs': list(envs), 'initial_state': copy.deepcopy(state),
                              'opening_time': meta.get('start_time'), 'registry_source': registry,
                              'private': {'label': row.get('label'), 'reward_model': row.get('reward_model'),
                                          'construction_difficulty': copy.deepcopy(difficulty),
                                          'training_metadata': {k: v for k, v in meta.items() if k not in
                                              ('initial_state', 'envs', 'environment_config_path')}}})
                matched = True
        if not matched:
            raise ValueError(f'No RL rows selected in {path} (row={selected_row})')
    return tasks


def load_tasks(selections, *, task_roots=None, require_grade=False, ignore_grade=False):
    if require_grade and ignore_grade:
        raise ValueError('require_grade and ignore_grade cannot both be true')
    tasks, seen = [], {}
    task_index = index_task_bundles(task_roots) if task_roots else {}
    for selection in selections:
        selector_keys = [k for k in ('rl_jsonl', 'checkpoint', 'task_dir') if k in selection]
        if len(selector_keys) != 1:
            raise ValueError('Each task selector needs exactly one of rl_jsonl, checkpoint, or task_dir')
        if 'rl_jsonl' in selection:
            if any(k in selection for k in ('scenario', 'turn', 'task')):
                raise ValueError('RL selectors use row, not scenario/turn/task')
            loaded = _load_rl_tasks(selection)
        elif 'task_dir' in selection:
            loaded = _load_task_dir_tasks(
                selection,
                require_grade=bool(selection.get('require_grade', require_grade)),
                ignore_grade=bool(selection.get('ignore_grade', ignore_grade)),
            )
        else:
            loaded = _load_query_tasks([{'require_grade': require_grade, 'ignore_grade': ignore_grade, **selection}])
        for task in loaded:
            source = task['source']
            identity = (
                (source['rl_jsonl'], source['row']) if 'rl_jsonl' in source else
                (source['lifecycle_id'], source['phase']) if ('task_dir' in source and source.get('lifecycle_id')) else
                (source['task_dir'], source['phase']) if 'task_dir' in source else
                (source['checkpoint'], source['scenario'], source['turn'], str(source['task']))
            )
            if identity in seen:
                if 'task_dir' in source and source.get('lifecycle_id'):
                    previous = seen[identity]
                    if previous['task_dir'] != source['task_dir']:
                        scan_task_phases([Path(previous['task_dir']) / previous['phase'],
                                          Path(source['task_dir']) / source['phase']])
                    continue
                raise ValueError(f'Duplicate selection: {source}')
            seen[identity] = source
            task['id'] = f'task-{len(tasks):04d}'
            binding = resolve_task_binding(task, task.get('private'), task_index=task_index)
            if binding is not None:
                task['task_binding'] = binding
            tasks.append(task)
    if not tasks:
        raise ValueError('No executable tasks selected')
    return tasks


def _query_quality_metadata(task, *, history_eligible=True, identity_history='', expected_messages=None,
                            export_turns=None):
    """Keep receipt checks provisional until freeze verifies the actual candidate inputs."""
    from src.data.process_data import _task_and_attempts
    from src.gen.task_quality import quality_acceptance

    construction = task.get('construction') or {}
    reasons = []
    try:
        admitted = _task_and_attempts({'best_task': task}, require_trust=True, reject=lambda reason, diagnostic=None: reasons.append(reason))
    except (KeyError, TypeError, ValueError) as exc:
        admitted = None
        reasons.append(f'unverifiable_export_gate:{type(exc).__name__}')
    acceptance = quality_acceptance(construction)
    if acceptance['status'] == 'waived':
        reasons.append('task_quality_waiver')
    if not history_eligible:
        reasons.append('unsafe_reference_history')
    return {
        'difficulty_profile': copy.deepcopy(construction.get('difficulty_profile')),
        'quality_acceptance': acceptance,
        'calibration_admission': {
            'eligible': False, 'source': 'qualification_receipt_only',
            'reasons': reasons or ['input_not_verified'],
            'note': 'Qualification receipts alone do not authenticate the current opening/query/history/tools.',
        },
        # Private only. The source registry is not trusted until freeze_tasks loads and hashes its code.
        'calibration_candidate': {
            'receipt_eligible': admitted is not None and not reasons,
            'stored_identity': copy.deepcopy(construction.get('input_identity')),
            'spec': copy.deepcopy(task.get('spec')),
            'evidence': copy.deepcopy(construction.get('evidence') or {}),
            'tool_calls': copy.deepcopy(construction.get('tool_calls') or []),
            'history': identity_history,
            # The exporter rechecks every ancestor's opening/time/schema, not just
            # receipts or the query/final-reply projection in render_turns.
            'export_turns': copy.deepcopy(export_turns),
            # This only detects changes between load and freeze. Persisted qualification
            # evidence for every preceding reference authenticates the supplied tool history.
            'loaded_messages_sha256': sha256_json(expected_messages) if expected_messages is not None else None,
        },
    }


def _expand_task_dir_targets(raw_target):
    """Expand a task root, cohort tree, task folder, or committed phase folder into canonical target paths."""
    matches = sorted(glob.glob(str(raw_target))) or ([str(raw_target)] if Path(str(raw_target)).exists() else [])
    if not matches:
        raise ValueError(f'No task bundle matched {raw_target}')
    scanned = scan_task_phases(matches)
    targets, seen = [], set()
    for tp in scanned:
        if not tp.selected:
            continue
        p = tp.folder.resolve()
        if p not in seen:
            seen.add(p)
            targets.append(p)
    return targets


def _bundle_grade_qualified(bundle_dir, phase_folder, best, *, history_safe=True):
    """Keep legacy graders usable; independent Grade needs current, safe standalone evidence."""
    from src.grade.admission import load_fresh_phase_grade, QUARANTINED_SOURCES, quarantined_reference
    from src.gen.task_quality import quality_acceptance
    from src.utils.hashing import sha256_text

    source = best.get('grade_fcn')
    if (not isinstance(source, str) or not source.strip()
            or sha256_text(source) in QUARANTINED_SOURCES
            or not (bundle_dir / phase_folder / 'reward.py').is_file()):
        return False
    from src.data.process_data import _task_contract_problem

    if (best.get('grade_fcn_is_draft') is True or not history_safe
            or quarantined_reference(best.get('reference')) or _task_contract_problem(best)
            or quality_acceptance(best.get('construction'))['status'] == 'waived'):
        return False
    grade = load_fresh_phase_grade(bundle_dir, phase_folder)
    decision = (grade or {}).get('decision') or {}
    safe_grade = (isinstance(decision, dict) and decision.get('status') == 'passed'
                  and decision.get('eval_grade_safe') is True
                  and (grade or {}).get('grade_fcn_sha256') == sha256_text(source))
    if (bundle_dir / phase_folder / 'grade.json').exists():
        return safe_grade  # A stale, unsafe, or malformed standalone audit cannot be bypassed.
    return best.get('grade_trustworthy') is True


def _standalone_grade_identity(task, environment_hashes):
    """Bind a standalone Grade audit to the actual independent evaluation inputs."""
    from src.utils.hashing import sha256_text

    return sha256_json({
        'query': task['query'], 'messages': task['messages'], 'envs': task['envs'],
        'initial_state': task['initial_state'], 'opening_time': task.get('opening_time'),
        'env_sha256': environment_hashes,
        'grade_fcn_sha256': sha256_text(task['private']['grade_fcn']),
        **({'schema_exporter_version': task['schema_exporter_version']}
           if task.get('schema_exporter_version', 1) != 1 else {}),
    })


def _make_bundle_task(bundle_dir, header, sample, scenario, turn, phase_folder, si, ti, selection, history,
                      *, history_eligible=True, identity_history='', grade_history_safe=True, prior_turns=()):
    best = turn['best_task']
    phases = [p for p in scenario['phases'] if p['id'] in best.get('covered', [])]
    if len(phases) != 1:
        raise ValueError(f'Stage must cover exactly one phase: {bundle_dir}/{phase_folder}')
    envs = list(phases[0]['envs'])
    state = turn.get('init_state')
    if not state or not set(envs).issubset(state):
        raise ValueError(f'Missing stage opening: {bundle_dir}/{phase_folder}')
    instruction = SOLVER_INSTRUCTION.strip() + current_time_note(turn.get('start_time', ''))
    messages = public_messages(instruction, history, best['query'])
    difficulty = (best.get('construction') or {}).get('difficulty') or None
    lid = header.get('id')
    result = {
        'source': {'format': 'task_bundle', 'task_dir': str(bundle_dir), 'lifecycle_id': lid,
                   'phase': phase_folder, 'scenario': si, 'turn': ti},
        'task_binding': {'task_dir': str(bundle_dir), 'lifecycle_id': str(lid), 'phase': phase_folder},
        'schema_exporter_version': task_schema_exporter_version(best),
        'query': best['query'],
        'messages': messages,
        'envs': envs,
        'initial_state': copy.deepcopy(state),
        'opening_time': turn.get('start_time'),
        'registry_source': selection.get('environment_config') or sample.get('environment_config_path'),
        'private': {
            **_query_quality_metadata(best, history_eligible=history_eligible,
                                      identity_history=identity_history, expected_messages=messages,
                                       export_turns=[*prior_turns, (turn, scenario['phases'], [best])]),
            **{k: best[k] for k in ('spec', 'design_note', 'reference', 'witness',
                                    'grade_status', 'grade_trustworthy', 'grade_fcn', 'validity_status') if k in best},
            'grade_qualified': _bundle_grade_qualified(bundle_dir, phase_folder, best,
                                                       history_safe=grade_history_safe),
            'construction_difficulty': (
                {**copy.deepcopy(difficulty), 'source': 'QueryGen Forward Judge'}
                if isinstance(difficulty, dict) and difficulty.get('level') else None
            ),
        },
    }
    if result['private']['grade_qualified'] and (bundle_dir / phase_folder / 'grade.json').exists():
        expected_hashes = {env: str(header['environment_bindings'][env]['sha256']).lower() for env in envs}
        result['private']['standalone_grade_candidate'] = _standalone_grade_identity(result, expected_hashes)
    return result


def _verify_calibration_inputs(task, manager):
    """Recompute the same candidate identity as RL export, using frozen actual inputs."""
    from src.gen.grade_gen.evidence import candidate_input_identity

    private = task.get('private') or {}
    candidate = private.pop('calibration_candidate', None)
    if not isinstance(candidate, dict) or candidate.get('receipt_eligible') is not True:
        return
    stored = candidate.get('stored_identity') or {}
    try:
        actual = candidate_input_identity(
            manager, opening=task['initial_state'], query=task['query'], spec=candidate['spec'],
            evidence=candidate['evidence'], tool_calls=candidate['tool_calls'], history=candidate['history'],
            opening_time=task.get('opening_time') or '', active_envs=task['envs'], version=stored.get('version', 1),
            exporter_version=task.get('schema_exporter_version', 1),
        )
        matches = actual == stored
        reason = 'stale_input_identity'
        if matches and sha256_json(task.get('messages')) != candidate.get('loaded_messages_sha256'):
            matches, reason = False, 'stale_public_messages'
        if matches and candidate.get('export_turns') is not None:
            from src.data.process_data import _verified_export_turns

            verified = _verified_export_turns({}, candidate['export_turns'], manager, None)
            if not verified or not verified[-1][2]:
                matches, reason = False, 'unsafe_reference_history'
    except (KeyError, TypeError, ValueError) as exc:
        matches, actual = False, None
        reason = f'unverifiable_input_identity:{type(exc).__name__}'
    private['calibration_admission'] = {
        'eligible': matches, 'source': 'current_export_gates',
        'input_status': 'verified' if matches else 'rejected',
        'input_sha256': actual['digest'] if actual is not None else None,
        'reasons': [] if matches else [reason],
        'note': 'Internal qualification plus frozen-input verification, not independent semantic certification.',
    }


def _load_task_dir_tasks(selection, *, require_grade=False, ignore_grade=False):
    from src.data.process_data import _task_and_attempts, _task_contract_problem
    from src.grade.admission import quarantined_reference
    from src.gen.task_quality import quality_acceptance
    from src.gen.query_gen.query import Attempt, Task, Turn, render_turns

    targets = _expand_task_dir_targets(selection['task_dir'])
    if not targets:
        raise ValueError(f'No committed task bundles matched {selection["task_dir"]}')
    tasks, seen = [], set()
    for target in targets:
        bundle_dir = target.parent.resolve() if (target.parent / LIFECYCLE).is_file() and target.name.startswith('phase_') else target.resolve()
        header = json.loads((bundle_dir / LIFECYCLE).read_text(encoding='utf-8'))
        sample = load_query_sample(target, require_diagnostics=False)
        scope = {**sample.get('task_selection', {}), **selection}
        history = []
        identity_history = []
        prior_turns = []
        history_eligible = True
        grade_history_safe = True
        for si, scenario in enumerate(sample['scenarios']):
            turn_names = header['scenarios'][si].get('turns', [])
            for ti, turn in enumerate(scenario.get('turns', [])):
                phase_folder = turn_names[ti] if ti < len(turn_names) else f'phase_{ti}'
                chosen = (
                    ('scenario' not in scope or scope['scenario'] == si)
                    and ('turn' not in scope or scope['turn'] == ti)
                    and ('phase' not in selection or selection['phase'] == phase_folder)
                )
                best = turn.get('best_task') or {}
                identity = (str(bundle_dir), phase_folder)
                if chosen and best.get('query', '').strip() and identity not in seen:
                    seen.add(identity)
                    allowed, _ = phase_grade_allows_eval(
                        bundle_dir / phase_folder, require_grade=require_grade, ignore_grade=ignore_grade,
                    )
                    if allowed:
                        tasks.append(_make_bundle_task(
                            bundle_dir, header, sample, scenario, turn, phase_folder, si, ti, selection, history,
                            history_eligible=history_eligible, identity_history=render_turns(identity_history),
                            grade_history_safe=grade_history_safe, prior_turns=prior_turns,
                        ))
                try:
                    history_eligible = (history_eligible and _task_and_attempts(
                        {'best_task': best}, require_trust=False) is not None
                        and _task_and_attempts({'best_task': best}, require_trust=True) is not None)
                except (KeyError, TypeError, ValueError):
                    history_eligible = False
                trajectory = (best.get('reference') or {}).get('trajectory') or []
                grade_history_safe = (grade_history_safe and not quarantined_reference(best.get('reference'))
                                      and not (trajectory and (_task_contract_problem(best)
                                          or quality_acceptance(best.get('construction'))['status'] == 'waived')))
                if trajectory and (bundle_dir / phase_folder / 'grade.json').exists():
                    grade_history_safe = grade_history_safe and _bundle_grade_qualified(
                        bundle_dir, phase_folder, best, history_safe=grade_history_safe)
                history.extend(_trajectory_to_messages(trajectory))
                prior_turns.append((turn, scenario['phases'], []))
                identity_history.append(Turn(best_task=Task(
                    query=best.get('query', ''),
                    reference=Attempt(trajectory=trajectory) if isinstance(best.get('reference'), dict) else None,
                )))
    return tasks


def _load_query_tasks(selections):
    from src.data.process_data import _task_and_attempts
    from src.gen.query_gen.query import Attempt, Task, Turn, render_turns
    tasks = []
    seen = set()
    for selection in selections:
        paths = [path for match in sorted(glob.glob(selection['checkpoint']))
                 for path in query_sample_paths(match)]
        if not paths:
            raise ValueError(f'No checkpoint matched {selection["checkpoint"]}')
        for path in paths:
            sample = load_query_sample(path)
            scope = {**sample.get('task_selection', {}), **selection}
            registry_path = Path(sample.get('environment_config_path') or '')
            if registry_path.name == LIFECYCLE:
                registry_path = Path(resolve_data_path(str(registry_path)))
            bundle_dir = registry_path.parent if registry_path.name == LIFECYCLE else None
            header = read(registry_path) if bundle_dir is not None else None
            history = []
            identity_history = []
            prior_turns = []
            history_eligible = True
            grade_history_safe = True
            for si, scenario in enumerate(sample['scenarios']):
                turns = list(scenario.get('turns', []))
                if not selection.get('committed_only') and si == len(sample['scenarios']) - 1 and sample.get('current_turn'):
                    turns.append(sample['current_turn'])
                for ti, turn in enumerate(turns):
                    chosen = ('scenario' not in scope or scope['scenario'] == si) and (
                        'turn' not in scope or scope['turn'] == ti)
                    if chosen:
                        index = selection.get('task', 'best')
                        candidates = turn.get('tasks') or []
                        task = (turn.get('best_task') or (candidates[-1] if candidates and not selection.get('committed_only') else None)) if index == 'best' else candidates[index]
                        if task and task.get('query', '').strip():
                            source = {'checkpoint': str(Path(path).resolve()), 'scenario': si, 'turn': ti, 'task': index}
                            identity = (source['checkpoint'], si, ti, str(index))
                            if identity in seen:
                                raise ValueError(f'Duplicate selection: {source}')
                            seen.add(identity)
                            phases = [p for p in scenario['phases'] if p['id'] in task.get('covered', [])]
                            if len(phases) != 1:
                                raise ValueError(f'Stage must cover exactly one phase: {source}')
                            source['lifecycle_id'] = sample.get('id') or str(Path(path).resolve())
                            source['phase_id'] = phases[0]['id']
                            envs = list(phases[0]['envs'])
                            state = turn.get('init_state')
                            if not state or not set(envs).issubset(state):
                                raise ValueError(f'Missing stage opening: {source}')
                            registry = selection.get('environment_config') or sample.get('environment_config_path')
                            if not registry:
                                raise ValueError(f'Missing environment registry: {source}')
                            difficulty = (task.get('construction') or {}).get('difficulty') or None
                            instruction = SOLVER_INSTRUCTION.strip() + current_time_note(turn.get('start_time', ''))
                            messages = public_messages(instruction, history, task['query'])
                            tasks.append({'id': f'task-{len(tasks):04d}', 'source': source,
                                'schema_exporter_version': task_schema_exporter_version(task),
                                'query': task['query'], 'messages': messages,
                                'envs': envs, 'initial_state': copy.deepcopy(state),
                                'opening_time': turn.get('start_time'), 'registry_source': registry,
                                'private': {**_query_quality_metadata(task, history_eligible=history_eligible,
                                                                      identity_history=render_turns(identity_history),
                                                                      expected_messages=messages,
                                                                      export_turns=[*prior_turns, (turn, scenario['phases'], [task])]),
                                            **{k: task[k] for k in ('spec', 'design_note', 'reference', 'witness',
                                                                    'grade_status', 'grade_trustworthy',
                                                                    'grade_fcn', 'validity_status') if k in task},
                                            'grade_qualified': (task.get('grade_status') == 'successful'
                                                                and task.get('grade_trustworthy') is True
                                                                and task.get('grade_fcn_is_draft') is not True
                                                                and _task_and_attempts({'best_task': task}, require_trust=False) is not None
                                                                and ((task.get('construction') or {}).get('qualification') or {}).get('status') == 'qualified'),
                                            'construction_difficulty': {
                                                **copy.deepcopy(difficulty), 'source': 'QueryGen Forward Judge'
                                            } if isinstance(difficulty, dict) and difficulty.get('level') else None}})
                            if bundle_dir is not None and turn.get('phase'):
                                phase_folder = turn['phase']
                                current = tasks[-1]
                                current['private']['grade_qualified'] = (
                                    task is turn.get('best_task') and _bundle_grade_qualified(
                                        bundle_dir, phase_folder, task, history_safe=grade_history_safe))
                                if current['private']['grade_qualified'] and (bundle_dir / phase_folder / 'grade.json').exists():
                                    hashes = {env: str(header['environment_bindings'][env]['sha256']).lower() for env in envs}
                                    current['private']['standalone_grade_candidate'] = _standalone_grade_identity(current, hashes)
                                allowed, _ = phase_grade_allows_eval(
                                    bundle_dir / phase_folder, require_grade=selection.get('require_grade', False),
                                    ignore_grade=selection.get('ignore_grade', False))
                                if not allowed:
                                    tasks.pop()
                            elif not grade_history_safe:
                                tasks[-1]['private']['grade_qualified'] = False
                    best = turn.get('best_task') or {}
                    # Full reference trajectories become solver input, but render_turns only
                    # hashes query/final reply. Require their persisted qualification evidence
                    # as well as the SFT waiver gate; stale or unauthenticated legacy history
                    # remains diagnostic, including unselected turns and earlier scenarios.
                    from src.data.process_data import _task_and_attempts
                    try:
                        history_eligible = (history_eligible and _task_and_attempts(
                            {'best_task': best}, require_trust=False) is not None
                            and _task_and_attempts({'best_task': best}, require_trust=True) is not None)
                    except (KeyError, TypeError, ValueError):
                        history_eligible = False
                    # Identical to the current RL exporter: reference public trajectory only.
                    trajectory = (best.get('reference') or {}).get('trajectory') or []
                    if trajectory:
                        grade_history_safe = grade_history_safe and _task_and_attempts(
                            {'best_task': best}, require_trust=False) is not None
                        if bundle_dir is not None and turn.get('phase') and (bundle_dir / turn['phase'] / 'grade.json').exists():
                            grade_history_safe = grade_history_safe and _bundle_grade_qualified(
                                bundle_dir, turn['phase'], best, history_safe=grade_history_safe)
                    history.extend(_trajectory_to_messages(trajectory))
                    prior_turns.append((turn, scenario['phases'], []))
                    identity_history.append(Turn(best_task=Task(
                        query=best.get('query', ''),
                        reference=Attempt(trajectory=trajectory) if isinstance(best.get('reference'), dict) else None,
                    )))
    if not tasks:
        raise ValueError('No executable tasks selected')
    for selection in selections:
        if not any(t['source']['checkpoint'] in [str(p.resolve()) for match in glob.glob(selection['checkpoint'])
                                                 for p in query_sample_paths(match)]
                   and ('scenario' not in selection or t['source']['scenario'] == selection['scenario'])
                   and ('turn' not in selection or t['source']['turn'] == selection['turn']) for t in tasks):
            raise ValueError(f'Selection did not produce a task: {selection}')
    return tasks


def _freeze_discovery(task, run_dir, manager, registry, ecosystems, verified, ecosystem_name):
    from ..runtime.discovery import render_history
    from src.tools.discovery import PROTOCOL, TOOLS, select_ecosystem, instructions

    active = set(task['envs'])
    name, members = select_ecosystem(ecosystems, active, ecosystem_name)
    if any(not ENVIRONMENT_NAME.fullmatch(env) for env in members):
        raise ValueError(f"Invalid environment name in {name}")
    for env in sorted(set(members) - active):
        # Prefer the lifecycle snapshot, including for previously inactive members.
        info = registry.get(env) or verified.get(env)
        if not info:
            raise ValueError(f"Missing environment source: {env}")
        source = ROOT / info['path']
        data = source.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != str(info.get('sha256') or info.get('code_sha256', '')).lower():
            raise ValueError(f"Environment hash mismatch: {env}")
        target = Path('environments') / task['id'] / f'{env}.py'
        (run_dir / target).write_bytes(data)
        if not manager.register_server(env, str(run_dir / target), source_code=data):
            raise ValueError(f"Cannot load environment: {env}")
        task['registry'][env] = {'path': str(target), 'source_path': str(source), 'sha256': digest}
        if env not in task['initial_state']:
            task['initial_state'][env] = manager.default_world(env)
        result = manager.validate_config(env, task['initial_state'][env])
        if not result.startswith('Successfully'):
            raise ValueError(result)
    task['envs'] = sorted(members)
    task['business_tools'] = manager.filter_tools(task['envs'], exporter_version=task['schema_exporter_version'])
    task['tools'] = TOOLS
    task['tool_protocol'] = PROTOCOL
    if task.get('task_binding'):
        task['task_binding']['tool_protocol'] = PROTOCOL
    task['ecosystem'] = name
    prompt = instructions(name, members)
    task['messages'] = messages = render_history(task['messages'], manager, task)
    if messages and messages[0]['role'] == 'system':
        messages[0] = {**messages[0], 'content': messages[0]['content'] + '\n\n' + prompt}
    else:
        messages.insert(0, {'role': 'system', 'content': prompt})


def freeze_tasks(tasks, run_dir, *, discovery=False, ecosystem=None):
    if discovery:
        ecosystems = read(ROOT / 'configs/ecosystem_config.json')
        verified = read(ROOT / 'configs/environment_config.json')
    for task in tasks:
        source = task['registry_source']
        direct_paths = isinstance(source, dict)
        task_source = task.get('source') or {}
        bundle_registry = (str(Path(task_source['task_dir']) / LIFECYCLE)
                           if 'task_dir' in task_source else
                           source if not direct_paths and Path(source).name == LIFECYCLE else None)
        if bundle_registry is not None:
            from src.data.process_data import _frozen_bindings

            # Apply the exporter's task-local containment boundary before reading
            # or importing any environment, including direct task-directory input.
            _frozen_bindings({'environment_config_path': bundle_registry})
        registry = source if direct_paths else load_environment_registry(resolve_data_path(source))
        frozen = {}
        if any(not isinstance(env, str) or not ENVIRONMENT_NAME.fullmatch(env)
               for env in task['envs']):
            raise ValueError('Environment names must contain only ASCII letters and digits and start with a letter')
        if len({env.lower() for env in task['envs']}) != len(task['envs']):
            raise ValueError('Environment names must be unique ignoring case')
        missing = set(task['envs']) - set(registry)
        if missing:
            raise ValueError(f'Environment registry is missing {sorted(missing)}')
        # Snapshot training exposes environments in sorted binding order.
        for env in sorted(registry) if direct_paths else registry:
            if env not in task['envs']:
                continue
            info = registry[env]
            original = Path(resolve_data_path(info['path'])) if direct_paths else ROOT / info['path']
            code = original.read_bytes()
            digest = hashlib.sha256(code).hexdigest()
            if (direct_paths or bundle_registry is not None or 'sha256' in info) and str(info.get('sha256', '')).lower() != digest:
                raise ValueError(f'Frozen environment hash mismatch: {env}')
            # Different task snapshots can both be named e.g. tools.py. The
            # logical environment name keeps their frozen paths distinct.
            target = Path('environments') / task['id'] / f'{env}.py'
            (run_dir / target).parent.mkdir(parents=True, exist_ok=True)
            (run_dir / target).write_bytes(code)
            frozen[env] = {'path': str(target), 'source_path': info.get('source_path', str(original)), 'sha256': digest}
        task['registry'] = frozen
        manager = make_manager(task, run_dir)
        try:
            task['schema_exporter_version'] = validate_schema_exporter_version(task.get('schema_exporter_version', 1))
            task['tools'] = manager.filter_tools(task['envs'], exporter_version=task['schema_exporter_version'])
            for env in task['envs']:
                result = manager.validate_config(env, task['initial_state'][env])
                if not result.startswith('Successfully'):
                    raise ValueError(result)
            _verify_calibration_inputs(task, manager)
            standalone = task['private'].pop('standalone_grade_candidate', None)
            if standalone is not None:
                actual_hashes = {env: info['sha256'] for env, info in frozen.items()}
                matches = standalone == _standalone_grade_identity(task, actual_hashes)
                task['private']['grade_qualified'] = matches
                task['private']['standalone_grade_admission'] = {
                    'eligible': matches, 'input_status': 'verified' if matches else 'rejected',
                    'reasons': [] if matches else ['stale_standalone_grade_inputs'],
                }
            if discovery:
                _freeze_discovery(task, run_dir, manager, registry, ecosystems, verified, ecosystem)
        finally:
            manager.shutdown()
        task.pop('registry_source')
    write(run_dir / 'tasks.json', [{k: v for k, v in t.items() if k != 'private'} for t in tasks])
    write(run_dir / 'private.json', {t['id']: t['private'] for t in tasks})
    return [{k: v for k, v in t.items() if k != 'private'} for t in tasks]


def make_manager(task, run_dir):
    sources = []
    for env, info in task['registry'].items():
        path = Path(run_dir) / info['path']
        source = path.read_bytes()
        if info.get('sha256') and hashlib.sha256(source).hexdigest() != info['sha256'].lower():
            raise ValueError(f'Frozen environment hash mismatch: {env}')
        sources.append((env, path, source, info.get('source_path')))
    manager = EvaluationToolManager(builtin_config_path='', check_determinism=False)
    try:
        for env, path, source, source_path in sources:
            if not manager.register_server(env, str(path), source_code=source):
                raise ValueError(f'Cannot load environment: {env}')
            if source_path:
                manager._servers[env]['source_path'] = source_path
    except BaseException:
        manager.shutdown()
        raise
    return manager

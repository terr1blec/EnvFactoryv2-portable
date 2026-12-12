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
from src.tools.tool_manager import ENVIRONMENT_NAME
from src.tools.schema_version import task_schema_exporter_version
from src.tools.tool_schema import validate_schema_exporter_version
from src.utils.data_root import resolve_data_path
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


def load_tasks(selections):
    tasks, seen = [], set()
    for selection in selections:
        if ('rl_jsonl' in selection) == ('checkpoint' in selection):
            raise ValueError('Each task selector needs exactly one of rl_jsonl or checkpoint')
        if 'rl_jsonl' in selection:
            if any(k in selection for k in ('scenario', 'turn', 'task')):
                raise ValueError('RL selectors use row, not scenario/turn/task')
            loaded = _load_rl_tasks(selection)
        else:
            loaded = _load_query_tasks([selection])
        for task in loaded:
            source = task['source']
            identity = ((source['rl_jsonl'], source['row']) if 'rl_jsonl' in source else
                        (source['checkpoint'], source['scenario'], source['turn'], str(source['task'])))
            if identity in seen:
                raise ValueError(f'Duplicate selection: {source}')
            seen.add(identity)
            task['id'] = f'task-{len(tasks):04d}'
            tasks.append(task)
    if not tasks:
        raise ValueError('No executable tasks selected')
    return tasks


def _load_query_tasks(selections):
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
            history = []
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
                            envs = list(phases[0]['envs'])
                            state = turn.get('init_state')
                            if not state or not set(envs).issubset(state):
                                raise ValueError(f'Missing stage opening: {source}')
                            registry = selection.get('environment_config') or sample.get('environment_config_path')
                            if not registry:
                                raise ValueError(f'Missing environment registry: {source}')
                            difficulty = (task.get('construction') or {}).get('difficulty') or None
                            tasks.append({'id': f'task-{len(tasks):04d}', 'source': source,
                                'schema_exporter_version': task_schema_exporter_version(task),
                                 'query': task['query'], 'messages': public_messages(SOLVER_INSTRUCTION, history, task['query']),
                                'envs': envs, 'initial_state': copy.deepcopy(state),
                                'opening_time': turn.get('start_time'), 'registry_source': registry,
                                'private': {**{k: task[k] for k in ('spec', 'design_note', 'reference', 'witness',
                                                                    'grade_status', 'grade_trustworthy',
                                                                    'grade_fcn', 'validity_status') if k in task},
                                            'grade_qualified': (task.get('grade_status') == 'successful'
                                                                and task.get('grade_trustworthy') is True
                                                                and ((task.get('construction') or {}).get('qualification') or {}).get('status') == 'qualified'),
                                            'construction_difficulty': {
                                                **copy.deepcopy(difficulty), 'source': 'QueryGen Forward Judge'
                                            } if isinstance(difficulty, dict) and difficulty.get('level') else None}})
                    best = turn.get('best_task') or {}
                    # Identical to the current RL exporter: reference public trajectory only.
                    trajectory = (best.get('reference') or {}).get('trajectory') or []
                    history.extend(_trajectory_to_messages(trajectory))
    if not tasks:
        raise ValueError('No executable tasks selected')
    for selection in selections:
        if not any(t['source']['checkpoint'] in [str(p.resolve()) for match in glob.glob(selection['checkpoint'])
                                                 for p in query_sample_paths(match)]
                   and ('scenario' not in selection or t['source']['scenario'] == selection['scenario'])
                   and ('turn' not in selection or t['source']['turn'] == selection['turn']) for t in tasks):
            raise ValueError(f'Selection did not produce a task: {selection}')
    return tasks


def freeze_tasks(tasks, run_dir):
    for task in tasks:
        source = task['registry_source']
        direct_paths = isinstance(source, dict)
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
            if (direct_paths or 'sha256' in info) and str(info.get('sha256', '')).lower() != digest:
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

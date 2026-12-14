"""Read-only score reconciliation. This module needs only the Python standard library."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

INPUT_FIELDS = ('query', 'messages', 'envs', 'initial_state', 'tools')
FORMAT = 'toolagent-score-reconciliation-v1'


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate JSON key: {key}')
        result[key] = value
    return result


def load(path):
    return json.loads(Path(path).read_text(), object_pairs_hook=unique_object)


def unknown(reason):
    return {'status': 'unknown', 'reason': reason}


class Evidence:
    def __init__(self, root):
        self.root = root
        self.inventory = {}
        self.stats = {}

    def read(self, path):
        path = Path(path)
        before = path.stat()
        content = path.read_bytes()
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError(f'Source changed while reading: {path.name}')
        self.inventory[str(path.relative_to(self.root))] = hashlib.sha256(content).hexdigest()
        self.stats[path] = (after.st_size, after.st_mtime_ns, after.st_ino)
        return content

    def json(self, path):
        return json.loads(self.read(path), object_pairs_hook=unique_object)

    def tree(self, path):
        return {str(p.relative_to(path)): hashlib.sha256(self.read(p)).hexdigest()
                for p in sorted(path.rglob('*')) if p.is_file()}


def same(record, expected, fields, label):
    for key in fields:
        if type(record.get(key)) is not type(expected.get(key)) or record.get(key) != expected.get(key):
            raise ValueError(f'{label}: {key} identity mismatch')


def number(value, label):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f'{label}: expected finite numeric reward')


def source_paths(root, judge_root):
    paths = {root / name for name in ('manifest.json', 'tasks.json', 'private.json')}
    paths.update((root / 'attempts').glob('*.json'))
    paths.update(judge_root.glob('*.json'))
    for directory in (root / 'implementation', root / 'environments', judge_root / 'implementation'):
        paths.update(p for p in directory.rglob('*') if p.is_file())
    return paths


def reconcile(source, judge_id='grade'):
    root = Path(source).resolve()
    if (root / 'details' / 'manifest.json').exists():
        root = root / 'details'
    if not judge_id or Path(judge_id).name != judge_id or judge_id in ('.', '..'):
        raise ValueError('judge_id must be a directory name')
    judge_root = root / 'judgments' / judge_id
    observed_paths = source_paths(root, judge_root)
    evidence = Evidence(root)
    manifest = evidence.json(root / 'manifest.json')
    tasks = evidence.json(root / 'tasks.json')
    private = evidence.json(root / 'private.json')
    models = manifest['config']['solvers']
    task_ids = [t['id'] for t in tasks]
    model_ids = [m['name'] for m in models]
    if any(not isinstance(name, str) or not name or Path(name).name != name or name in ('.', '..')
           for name in task_ids + model_ids):
        raise ValueError('Task and solver identities must be safe filename components')
    if len(set(task_ids)) != len(task_ids) or len(set(model_ids)) != len(model_ids):
        raise ValueError('Duplicate task or solver identity')
    if len({digest(t['source']) for t in tasks}) != len(tasks):
        raise ValueError('Duplicate task source identity')
    for model in models:
        if type(model['n_samples']) is not int or model['n_samples'] < 0:
            raise ValueError('Invalid planned sample count')
    settings_path = judge_root / 'settings.json'
    settings = evidence.json(settings_path) if settings_path.exists() else {}
    implementation = evidence.tree(judge_root / 'implementation')
    execution_implementation = evidence.tree(root / 'implementation')
    environment = evidence.tree(root / 'environments')
    provenance = {
        'execution_revision': manifest.get('git_revision') or 'unknown',
        'execution_implementation': implementation_identity(execution_implementation),
        'judge_revision': settings.get('git_revision') or 'unknown',
        'judge_implementation': implementation_identity(implementation),
        'judge_settings_sha256': digest(settings) if settings else 'unknown',
        'judge_backend': settings.get('backend') or 'unknown',
        'trajectory_contract': settings.get('trajectory_contract') or 'unknown',
        'historical_training_consumption': unknown('No update-linked training consumption evidence supplied'),
    }
    rows, identities, counts = [], {}, Counter()
    expected_names = set()
    sessions = set()
    for task in tasks:
        tid = task['id']
        hidden = private.get(tid, {})
        grader = hidden.get('training_metadata', {}).get('grade_fcn') or hidden.get('grade_fcn')
        identities[tid] = {
            'source': task['source'],
            'input_sha256': digest({k: task.get(k) for k in INPUT_FIELDS}),
            'grader_sha256': hashlib.sha256(grader.encode()).hexdigest() if grader else 'unknown',
            'environment_sha256': digest({k: v for k, v in environment.items() if k.startswith(tid + '/')}),
            'historical_input_binding': unknown('Legacy records do not attest a judge-time input hash'),
            'historical_grader_binding': unknown('Legacy records do not attest a judge-time grader hash'),
        }
        for model in models:
            for sample in range(model['n_samples']):
                slot = {'task_id': tid, 'solver': model['name'], 'sample_index': sample}
                name = f'{tid}__{model["name"]}__{sample:03d}.json'
                if name in expected_names:
                    raise ValueError('Duplicate filename for planned slot')
                expected_names.add(name)
                attempt_path, judgment_path = root / 'attempts' / name, judge_root / name
                attempt = evidence.json(attempt_path) if attempt_path.exists() else None
                judgment = evidence.json(judgment_path) if judgment_path.exists() else None
                row = {**slot, 'session_id': None, 'attempt_status': 'missing',
                       'resolution': 'missing', 'raw_reward': None, 'raw_success': None,
                       'strict_success': None, 'training_reward': None,
                       'model_version': unknown('Serving weight revision not attested'),
                       'training_reward_source': unknown('Not recorded; evaluation scores are not training rewards')}
                if attempt is not None:
                    same(attempt, slot, slot, name)
                    session = attempt.get('session_id')
                    if not isinstance(session, str) or not session:
                        raise ValueError(f'{name}: missing attempt session')
                    if session in sessions:
                        raise ValueError('Duplicate attempt session identity')
                    sessions.add(session)
                    row.update(session_id=session, attempt_status=attempt['status'],
                               termination_reason=attempt.get('termination_reason'), resolution=attempt['status'])
                    requested = attempt.get('requested_model')
                    expected_model = model.get('model')
                    if requested and expected_model and requested != expected_model:
                        raise ValueError(f'{name}: requested model mismatch')
                    row['requested_model'] = requested or 'unknown'
                    row['server_model_info_sha256'] = digest(attempt['server_model_info']) if attempt.get('server_model_info') else 'unknown'
                    for key in ('input_sha256', 'grader_sha256'):
                        if key in attempt and attempt[key] != identities[tid][key]:
                            raise ValueError(f'{name}: stale attempt {key}')
                if judgment is not None:
                    same(judgment, slot, slot, name)
                    if attempt is None or not judgment.get('attempt_session_id') or judgment['attempt_session_id'] != row['session_id']:
                        raise ValueError(f'{name}: stale judgment session')
                    for key in ('input_sha256', 'grader_sha256'):
                        if key in judgment and judgment[key] != identities[tid][key]:
                            raise ValueError(f'{name}: stale judgment {key}')
                    for key, expected in (
                        ('judge_implementation_sha256', provenance['judge_implementation'].get('sha256')),
                        ('judge_settings_sha256', provenance['judge_settings_sha256']),
                    ):
                        if key in judgment and judgment[key] != expected:
                            raise ValueError(f'{name}: stale judgment {key}')
                    for key in ('trajectory_contract', 'backend'):
                        recorded, configured = judgment.get(key), settings.get(key)
                        if recorded is not None and configured is not None and recorded != configured:
                            raise ValueError(f'{name}: grader {key} mismatch')
                        row[key + '_binding'] = (
                            {'status': 'known', 'value': recorded}
                            if recorded is not None and configured is not None
                            else unknown(f'Legacy {key} attestation missing')
                        )
                    row['judgment_status'] = judgment['status']
                    if judgment['status'] == 'complete':
                        if attempt['status'] != 'complete':
                            raise ValueError(f'{name}: completed judgment for unfinished attempt')
                        grade, verdict = judgment.get('grade_report') or {}, judgment.get('verdict') or {}
                        if grade.get('error'):
                            row['resolution'] = 'grader_error'
                        else:
                            number(grade.get('reward'), name)
                            if type(grade.get('success')) is not bool or type(verdict.get('success')) is not bool:
                                raise ValueError(f'{name}: malformed success flag')
                            row.update(resolution='valid', raw_reward=grade['reward'],
                                       raw_success=grade['success'], strict_success=verdict['success'])
                    else:
                        row['resolution'] = 'judgment_' + judgment['status']
                elif attempt is not None and attempt['status'] == 'complete':
                    row['resolution'] = 'unjudged'
                counts[row['resolution']] += 1
                if row['resolution'] == 'valid':
                    counts['strict_success'] += row['strict_success']
                    counts['raw_full'] += row['raw_reward'] == 1
                    counts['raw_full_strict_false'] += row['raw_reward'] == 1 and not row['strict_success']
                    counts['partial'] += 0 < row['raw_reward'] < 1
                rows.append(row)
    for directory in (root / 'attempts', judge_root):
        extras = {p.name for p in directory.glob('*.json') if p.name != 'settings.json'} - expected_names
        if extras:
            raise ValueError(f'Unplanned artifact keys in {directory.name}: {sorted(extras)}')
    if manifest.get('planned_attempts') != len(rows) or manifest.get('task_count') != len(tasks):
        raise ValueError('Manifest plan count mismatch')
    if source_paths(root, judge_root) != observed_paths:
        raise ValueError('Source artifact membership changed during reconciliation')
    for path, signature in evidence.stats.items():
        stat = path.stat()
        if (stat.st_size, stat.st_mtime_ns, stat.st_ino) != signature:
            raise ValueError(f'Source changed during reconciliation: {path.name}')
    counts['planned'] = len(rows)
    counts['unresolved'] = len(rows) - counts['valid']
    payload = {'format': FORMAT, 'judge_id': judge_id, 'provenance': provenance,
               'identities': identities, 'rows': rows, 'summary': dict(counts),
               'source_inventory': evidence.inventory,
               'use': 'audit-only; validate against source before reading; not a training input',
               'reconciler_version': 1}
    return {**payload, 'payload_sha256': digest(payload)}


def implementation_identity(files):
    return {'status': 'known', 'sha256': digest(files), 'files': files} if files else unknown('Implementation snapshot missing')


def validate(bundle, source):
    payload = dict(bundle)
    saved = payload.pop('payload_sha256', None)
    if saved != digest(payload):
        raise ValueError('Reconciliation payload changed')
    current = reconcile(source, bundle['judge_id'])
    if current != bundle:
        raise ValueError('Stale reconciliation snapshot; rerun reconciliation into a new copy')
    return bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('--judge-id', default='grade')
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--output', type=Path)
    target.add_argument('--check', type=Path)
    target.add_argument('--stdout', action='store_true', help='Stream an independent copy to the caller; never writes source')
    args = parser.parse_args()
    if args.check:
        validate(load(args.check), args.source)
        print('PASS: snapshot matches current source evidence')
        return
    if args.output:
        output = args.output.resolve()
        source = Path(args.source).resolve()
        if source.name == 'details' and (source / 'manifest.json').exists():
            source = source.parent
        if output == source or source in output.parents:
            raise ValueError('Output must be outside the source run')
        if output.exists():
            raise ValueError('Output already exists; use --check or choose an independent copy')
    bundle = reconcile(args.source, args.judge_id)
    text = encode(bundle) + '\n'
    if args.stdout:
        print(text, end='')
    else:
        with args.output.open('x') as stream:
            stream.write(text)
        print(encode(bundle['summary']))


if __name__ == '__main__':
    main()

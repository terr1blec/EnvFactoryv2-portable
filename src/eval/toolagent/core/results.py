"""One readable JSON export; per-attempt files remain the resumable evidence."""
import json
import hashlib
from pathlib import Path

from .storage import now, read, write


def _value(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


def _attempt(record):
    result = {key: record[key] for key in (
        'session_id', 'status', 'termination_reason', 'final_reply', 'final_state', 'usage',
        'num_tool_calls', 'num_rejected_calls', 'elapsed_seconds', 'error', 'request_retries',
        'requested_model', 'server_model_info',
    ) if key in record}
    result['trajectory'] = []
    for step in record.get('steps', []):
        message = step.get('assistant_message') or {}
        turn = {'turn': step['turn'] + 1, 'assistant': message.get('content', ''),
                'tool_calls': [{'name': call['name'], 'arguments': _value(call['arguments'])}
                               for call in step.get('tool_calls', [])],
                'tool_results': [{'name': item.get('name'), 'result': _value(item['raw']),
                                  **({'visible_result': _value(item['visible'])}
                                     if item.get('visible') != item['raw'] else {})}
                                 for item in step.get('tool_results', [])],
                'usage': step.get('usage', {}), 'actual_model': step.get('actual_model')}
        for key in ('reasoning_content', 'reasoning_summary'):
            if message.get(key):
                turn[key] = message[key]
        if step.get('execution_skipped'):
            turn['execution_skipped'] = step['execution_skipped']
        result['trajectory'].append(turn)
    return result


def report_from_results(bundle):
    """Project saved results into a small, read-only input for the evaluation viewer."""
    settings = bundle['settings']
    report = {'format': 'evalsystem-report', 'version': 1,
              'updated_at': bundle['updated_at'], 'task_count': bundle['task_count'],
              'planned_rollouts': bundle['planned_rollouts'],
              'settings': {key: settings[key] for key in ('solvers', 'runtime', 'judge_modes')
                           if key in settings}, 'tasks': []}
    for task in bundle['tasks']:
        item = {key: task[key] for key in ('id', 'source', 'query', 'envs', 'difficulty') if key in task}
        item['samples'] = []
        for sample in task['samples']:
            entry = {key: sample[key] for key in (
                'solver', 'sample_index', 'status', 'termination_reason', 'usage',
                'num_tool_calls', 'num_rejected_calls', 'elapsed_seconds', 'error', 'judgments',
            ) if key in sample}
            item['samples'].append(entry)
        report['tasks'].append(item)
    return report


def export_results(run_dir, manifest, tasks, *, output_dir=None, judge_ids=None, reports=None, projection_status=None):
    """Export a current snapshot, including missing samples and stale judgment markers."""
    run_dir = Path(run_dir)
    output_dir = Path(output_dir or run_dir)
    evidence = []
    def read_evidence(path):
        record = read(path)
        evidence.append((str(path.relative_to(run_dir)), record))
        return record
    private = read(run_dir / 'private.json') if (run_dir / 'private.json').exists() else {}
    judge_ids = judge_ids or {mode: 'grade' if mode == 'grade' else 'primary'
                             for mode in manifest['config'].get('judge_modes', ['llm'])}
    bundle = {'updated_at': now(), 'settings': manifest['config'],
              'task_count': len(tasks), 'planned_rollouts': manifest['planned_attempts'],
              'summary': {mode: report['models'] for mode, report in (reports or {}).items()},
              'tasks': []}
    for task in tasks:
        hidden = private.get(task['id'], {})
        item = {key: task[key] for key in ('id', 'source', 'query', 'envs', 'initial_state', 'messages', 'tools')}
        item['difficulty'] = hidden.get('construction_difficulty')
        item['grade_fcn'] = hidden.get('training_metadata', {}).get('grade_fcn') or hidden.get('grade_fcn')
        item['metrics'] = {mode: {group['solver']: group for group in report['groups'] if group['task_id'] == task['id']}
                           for mode, report in (reports or {}).items()}
        item['samples'] = []
        for model in manifest['config']['solvers']:
            for sample in range(model['n_samples']):
                key = f'{task["id"]}__{model["name"]}__{sample:03d}'
                path = run_dir / 'attempts' / f'{key}.json'
                entry = {'solver': model['name'], 'sample_index': sample, 'status': 'pending', 'judgments': {}}
                if path.exists():
                    entry.update(_attempt(read_evidence(path)))
                history = sorted((path.parent / 'history' / path.stem).glob('*.json'))
                if history:
                    entry['previous_attempts'] = [_attempt(read_evidence(p)) for p in history]
                for mode, judge_id in judge_ids.items():
                    judgment_path = run_dir / 'judgments' / judge_id / f'{key}.json'
                    if judgment_path.exists():
                        judgment = read_evidence(judgment_path)
                        entry['judgments'][mode] = {
                            'status': judgment['status'], 'verdict': judgment.get('verdict'),
                            'grade_report': judgment.get('grade_report'), 'error': judgment.get('error'),
                            'applies_to_current_attempt': judgment.get('attempt_session_id') == entry.get('session_id')}
                    else:
                        entry['judgments'][mode] = {'status': 'pending'}
                item['samples'].append(entry)
        bundle['tasks'].append(item)
    samples = [sample for task in bundle['tasks'] for sample in task['samples']]
    complete = all(sample['status'] == 'complete' and all(
        judgment['status'] == 'complete' and judgment.get('applies_to_current_attempt')
        for judgment in sample['judgments'].values()) for sample in samples)
    bundle['projection_status'] = projection_status or ('complete' if complete else 'partial_recovered' if any(s['status'] != 'pending' for s in samples) else 'pending_initial')
    bundle['projection_dirty'] = False
    bundle['evidence_digest'] = hashlib.sha256(json.dumps(sorted(evidence), sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    write(output_dir / 'results.json', bundle)
    write(output_dir / 'report.json', report_from_results(bundle))
    return bundle

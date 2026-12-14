"""Paired judgments of the same saved solver attempts."""
from ..core.storage import read, write


def compare_judges(records_dir, report_dir, llm_id='primary', grade_id='grade'):
    manifest = read(records_dir / 'manifest.json')
    tasks = read(records_dir / 'tasks.json')
    rows = []
    def decision(path, attempt):
        if not path.exists():
            return 'missing'
        record = read(path)
        if record.get('attempt_session_id') != attempt.get('session_id'):
            return 'stale'
        if record['status'] != 'complete':
            return 'error'
        if record['verdict']['task_issues']:
            return 'task_issue'
        return 'pass' if record['verdict']['success'] else 'fail'
    for task in tasks:
        for solver in manifest['config']['solvers']:
            for sample in range(solver['n_samples']):
                key = f'{task["id"]}__{solver["name"]}__{sample:03d}'
                attempt_path = records_dir / 'attempts' / f'{key}.json'
                attempt = read(attempt_path) if attempt_path.exists() else {}
                values = [decision(records_dir / 'judgments' / name / f'{key}.json', attempt)
                          for name in (llm_id, grade_id)]
                valid = all(v in ('pass', 'fail') for v in values)
                rows.append({'sample': key, 'llm': values[0], 'grade': values[1],
                             'agreement': values[0] == values[1] if valid else None})
    report = {'llm_id': llm_id, 'grade_id': grade_id, 'planned': len(rows),
              'paired_valid': sum(r['agreement'] is not None for r in rows),
              'disagreements': sum(r['agreement'] is False for r in rows), 'samples': rows}
    write(records_dir / f'comparison_{llm_id}_{grade_id}.json', report)
    lines = ['# 两种 Judge 对照', '', '同一条 rollout 分别判分；故障与题目问题不强行归为失败。', '',
             '| 采样 | LLM Judge | Grade function | 一致 |', '| --- | --- | --- | --- |']
    for row in rows:
        key = row['sample']
        lines.append(f'| {key} | [{row["llm"]}](details/judgments/{llm_id}/{key}.json) | '
                     f'[{row["grade"]}](details/judgments/{grade_id}/{key}.json) | '
                     f'{"—" if row["agreement"] is None else "是" if row["agreement"] else "否"} |')
    (report_dir / f'comparison_{llm_id}_{grade_id}.md').write_text('\n'.join(lines) + '\n')
    return report

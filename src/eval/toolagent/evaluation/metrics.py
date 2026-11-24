"""Planned-denominator statistics; incomplete groups never get pass@k."""
import math
from collections import Counter

from ..core.storage import read, write


def pass_at_k(n, c, k):
    if not 1 <= k <= n or not 0 <= c <= n:
        raise ValueError('Require 1 <= k <= n and 0 <= c <= n')
    return 1.0 if n - c < k else 1 - math.comb(n - c, k) / math.comb(n, k)


def summarize(run_dir, judge_id='primary', report_dir=None):
    report_dir = report_dir or run_dir
    manifest = read(run_dir / 'manifest.json')
    tasks = read(run_dir / 'tasks.json')
    private_path = run_dir / 'private.json'
    private = read(private_path) if private_path.exists() else {}
    cfg = manifest['config']
    groups = []
    for model in cfg['solvers']:
        for task in tasks:
            group = {'task_id': task['id'], 'solver': model['name'], 'planned': model['n_samples'],
                     'construction_difficulty': private.get(task['id'], {}).get('construction_difficulty'),
                     'valid_judgments': 0, 'successes': 0, 'task_issue_samples': 0,
                     'valid_grade_rewards': 0, 'grade_reward_sum': 0.0,
                     'rollouts_complete': 0, 'num_tool_calls': 0, 'elapsed_seconds': 0,
                     'prompt_tokens': 0, 'completion_tokens': 0,
                     'rollout_error_records': 0, 'judge_error_records': 0, 'request_failures': 0,
                     'judge_prompt_tokens_total': 0, 'judge_completion_tokens_total': 0,
                     'termination_reasons': Counter(), 'exceptions': Counter(), 'actual_models': Counter()}
            for sample in range(model['n_samples']):
                key = f'{task["id"]}__{model["name"]}__{sample:03d}'
                attempt_path = run_dir / 'attempts' / f'{key}.json'
                judgment_path = run_dir / 'judgments' / judge_id / f'{key}.json'
                for evidence_path, kind in ((attempt_path, 'rollout'), (judgment_path, 'judge')):
                    paths = list((evidence_path.parent / 'history' / evidence_path.stem).glob('*.json'))
                    if evidence_path.exists():
                        paths.append(evidence_path)
                    records = [(p, read(p)) for p in paths]
                    # An offline reparse archives a response but does not make another model call.
                    unique = {r.get('started_at', str(p)): r for p, r in records}
                    group[kind + '_error_records'] += len({r.get('started_at', str(p)) for p, r in records if r.get('status') == 'error'})
                    group['request_failures'] += sum(len(r.get('request_retries', [])) for r in unique.values())
                    if kind == 'judge':
                        for usage_key in ('prompt_tokens', 'completion_tokens'):
                            group['judge_' + usage_key + '_total'] += sum(r.get('usage', {}).get(usage_key, 0) for r in unique.values())
                if not attempt_path.exists():
                    group['exceptions']['missing_rollout'] += 1
                    continue
                attempt = read(attempt_path)
                reason = attempt.get('termination_reason') or attempt['status']
                group['termination_reasons'][reason] += 1
                group['num_tool_calls'] += attempt.get('num_tool_calls', 0)
                group['elapsed_seconds'] += attempt.get('elapsed_seconds', 0)
                for key_usage in ('prompt_tokens', 'completion_tokens'):
                    group[key_usage] += attempt.get('usage', {}).get(key_usage, 0)
                for actual in {s.get('actual_model') for s in attempt.get('steps', []) if s.get('actual_model')}:
                    group['actual_models'][actual] += 1
                if attempt['status'] != 'complete':
                    group['exceptions'][reason] += 1
                    continue
                group['rollouts_complete'] += 1
                judgment = read(judgment_path) if judgment_path.exists() else None
                grade_path = run_dir / 'judgments' / 'grade' / f'{key}.json'
                grade = judgment if judge_id == 'grade' else read(grade_path) if grade_path.exists() else None
                if (grade and grade.get('attempt_session_id') == attempt['session_id']
                        and grade.get('status') == 'complete'
                        and not grade.get('verdict', {}).get('task_issues')
                        and not grade.get('grade_report', {}).get('error')):
                    reward = grade.get('grade_report', {}).get('reward')
                    if isinstance(reward, (int, float)):
                        group['valid_grade_rewards'] += 1
                        group['grade_reward_sum'] += reward
                if judgment is None:
                    group['exceptions']['missing_judgment'] += 1
                    continue
                if judgment.get('attempt_session_id') != attempt['session_id']:
                    group['exceptions']['stale_judgment'] += 1
                elif judgment['status'] != 'complete':
                    group['exceptions']['judge_error'] += 1
                elif judgment['verdict']['task_issues']:
                    group['task_issue_samples'] += 1
                    group['exceptions']['task_issue'] += 1
                else:
                    group['valid_judgments'] += 1
                    group['successes'] += int(judgment['verdict']['success'])
            n, c = group['planned'], group['successes']
            group['complete'] = group['valid_judgments'] == n
            group['unresolved'] = n - group['valid_judgments']
            group['success_rate'] = c / n if group['complete'] else None
            group['mean_grade_reward'] = (group['grade_reward_sum'] / n
                                          if group['valid_grade_rewards'] == n else None)
            group['pass_at_k'] = {str(k): pass_at_k(n, c, k) for k in cfg.get('metrics', {}).get('pass_k', [1, 4, 8])
                                  if 1 <= k <= n} if group['complete'] else {}
            groups.append(group)
    common = [t['id'] for t in tasks if all(g['complete'] for g in groups if g['task_id'] == t['id'])]
    models = {}
    for model in cfg['solvers']:
        own = [g for g in groups if g['solver'] == model['name']]
        complete = [g for g in own if g['complete']]
        paired = [g for g in own if g['task_id'] in common]
        models[model['name']] = {'planned_tasks': len(own), 'complete_tasks': len(complete),
            'pass_at_k': {str(k): (sum(g['pass_at_k'][str(k)] for g in own) / len(own)
                                  if len(complete) == len(own) else None)
                          for k in cfg.get('metrics', {}).get('pass_k', [1, 4, 8]) if 1 <= k <= model['n_samples']},
            'planned_attempts': sum(g['planned'] for g in own),
            'successes': sum(g['successes'] for g in own),
            'success_rate': (sum(g['successes'] for g in own) / sum(g['planned'] for g in own)
                             if len(complete) == len(own) else None),
            'valid_judgments': sum(g['valid_judgments'] for g in own),
            'valid_grade_rewards': sum(g['valid_grade_rewards'] for g in own),
            'mean_grade_reward': (sum(g['grade_reward_sum'] for g in own) / sum(g['planned'] for g in own)
                                  if all(g['valid_grade_rewards'] == g['planned'] for g in own) else None),
            'unresolved': sum(g['unresolved'] for g in own),
            'coverage': len(complete) / len(own),
            'mean_success_rate_complete_tasks': sum(g['success_rate'] for g in complete) / len(complete) if complete else None,
            'mean_pass_at_k_complete_tasks': {str(k): sum(g['pass_at_k'][str(k)] for g in complete) / len(complete)
                for k in cfg.get('metrics', {}).get('pass_k', [1, 4, 8]) if complete and 1 <= k <= model['n_samples']},
            'mean_success_rate_common_tasks': sum(g['success_rate'] for g in paired) / len(paired) if paired else None,
            'exceptions': dict(sum((g['exceptions'] for g in own), Counter())),
            'rollout_error_records': sum(g['rollout_error_records'] for g in own),
            'judge_error_records': sum(g['judge_error_records'] for g in own),
            'request_failures': sum(g['request_failures'] for g in own)}
    report = {'judge_id': judge_id, 'complete': all(g['complete'] for g in groups),
              'common_complete_task_ids': common, 'models': models, 'groups': groups,
              'note': 'Incomplete groups retain planned denominators and have no success rate/pass@k. Mean Grade reward uses all planned attempts and is unavailable when Grade coverage is incomplete. Task issues require review. Model comparisons use common_complete_task_ids.'}
    write(run_dir / f'summary_{judge_id}.json', report)
    prefix = 'details/' if report_dir != run_dir else ''
    lines = ['# 评测结果', '', '通过率 = 通过次数 / 计划采样次数。例如8次通过3次，就是3/8 = 37.5%。判分不完整时暂不计算通过率。',
             f'通过率使用本表 Judge：{judge_id}；Grade 平均 reward 为所有计划采样的原始 grade_report.reward 均值（0–1），不含训练 penalty 或 success bonus。Grade 未完整判分时显示 —。',
             f'构题难度保留输入标签；来源与 probe 信息见 {prefix}private.json，可能来自 Solver probe、assessment 或旧 QueryGen Forward Judge，不等于本次实测通过率。', '',
             '| 任务 | 模型 | 构题难度 | 通过 / 总次数 | 通过率 | Grade 平均 reward | 状态 |',
             '| --- | --- | --- | ---: | ---: | ---: | --- |']
    for g in groups:
        rate = f'{g["success_rate"]:.1%}' if g['complete'] else '—'
        difficulty = (g['construction_difficulty'] or {}).get('level') or '未标注'
        reward = f'{g["mean_grade_reward"]:.3f}' if g['mean_grade_reward'] is not None else '—'
        lines.append(f'| {g["task_id"]} | {g["solver"]} | {difficulty} | {g["successes"]}/{g["planned"]} | {rate} | {reward} | {"完成" if g["complete"] else dict(g["exceptions"])} |')
    reasons = [(task['id'], (private.get(task['id'], {}).get('construction_difficulty') or {}).get('reason'))
               for task in tasks]
    if any(isinstance(reason, str) and reason.strip() for _, reason in reasons):
        lines.extend(['', '## 构题难度依据', ''])
        for task_id, reason in reasons:
            if isinstance(reason, str) and reason.strip():
                lines.append(f'- {task_id}：{" ".join(reason.split())}')
    lines.extend(['', '## 总体结果', '', '| 模型 | 通过 / 总次数 | 通过率 | Grade 平均 reward | 待解决 |',
                  '| --- | ---: | ---: | ---: | ---: |'])
    for name, model in models.items():
        rate = f'{model["success_rate"]:.1%}' if model['success_rate'] is not None else '—'
        reward = f'{model["mean_grade_reward"]:.3f}' if model['mean_grade_reward'] is not None else '—'
        lines.append(f'| {name} | {model["successes"]}/{model["planned_attempts"]} | {rate} | {reward} | {model["unresolved"]} |')
    if any('8' in model['pass_at_k'] for model in models.values()):
        lines.extend(['', '## pass@8', '',
                      '每题八次采样时，至少一次被原始 Judge 判为成功，该题 pass@8 为 1。整批题目判分齐全后才计算全量平均值。', '',
                      '| 模型 | 判分完成题目 / 计划题目 | 全量 pass@8 |', '| --- | ---: | ---: |'])
        for name, model in models.items():
            value = model['pass_at_k'].get('8')
            display = f'{value:.1%}' if value is not None else '—'
            lines.append(f'| {name} | {model["complete_tasks"]}/{model["planned_tasks"]} | {display} |')
    lines.extend(['', '## 详细记录', '',
                  f'- [机器可读统计]({prefix}summary_{judge_id}.json)',
                  f'- [求解轨迹]({prefix}attempts/) · [Judge 判分]({prefix}judgments/{judge_id}/)',
                  '- `complete` 表示流程完成；PASS / FAIL 才表示判分结果。',
                  '- 保留历史故障与重试；不因重试增加计划采样次数。', ''])
    (report_dir / f'summary_{judge_id}.md').write_text('\n'.join(lines) + '\n')
    return report

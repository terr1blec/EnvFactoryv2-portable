"""RL evaluation CLI: prepare, run, inspect, replay and summarize."""
import argparse
import asyncio
import copy
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from functools import partial
from rich.text import Text
from pathlib import Path

import yaml
from dotenv import load_dotenv

from .core.config import ROOT, PACKAGE_DIR, CONFIG_DIR, default_run_root, expand, load
from .evaluation.judge import judge, reparse_errors
from .evaluation.metrics import summarize
from .evaluation.compare import compare_judges
from .evaluation.prompts import JUDGE_PROMPT
from .runtime.rollout import rollout
from .core.storage import archive, now, read, write, evidence_dir, write_run_readme
from .core.task_eval_store import (
    load_bound_attempt,
    sync_attempt_to_task,
    sync_judgment_to_task,
    sync_run_to_task_dirs,
)
from .core.tasks import freeze_tasks, load_tasks, make_manager
from .core.results import export_results
from .ui.terminal import Terminal


def key(task, model, sample):
    return f'{task["id"]}__{model["name"]}__{sample:03d}'


def new_run_dir():
    root = default_run_root()
    root.mkdir(parents=True, exist_ok=True)
    prefix = datetime.now().strftime('%Y%m%d_%H%M%S_')
    return Path(tempfile.mkdtemp(prefix=prefix, dir=root))


def mark_projection_dirty(run_dir):
    from src.utils.run_metadata import atomic_write
    output = run_dir.parent if run_dir.name == 'details' else run_dir
    path = output / 'results.json'
    if path.exists():
        bundle = read(path)
        if bundle.get('projection_dirty') is True:
            return
        bundle['projection_dirty'] = True
        atomic_write(path, bundle)


def _validate_grade_tasks(tasks, cfg, private_by_task=None):
    if 'grade' in cfg.get('judge_modes', ['llm']):
        for task in tasks:
            private = private_by_task[task['id']] if private_by_task is not None else task['private']
            code = private.get('training_metadata', {}).get('grade_fcn') or private.get('grade_fcn')
            if not code or (('checkpoint' in task['source'] or 'task_dir' in task['source'])
                            and private.get('grade_qualified') is not True):
                raise ValueError(f'{task["id"]} has no qualified grade_fcn; use judge_modes: [llm]')


def prepare(config_path, run_dir, **overrides):
    cfg = load(config_path, **overrides)
    existing = evidence_dir(run_dir)
    if (existing / 'manifest.json').exists():
        if read(existing / 'manifest.json')['config'] != cfg:
            raise ValueError('Run settings are frozen; use a new run directory for changed settings')
        return
    if run_dir.exists() and any(run_dir.iterdir()):
        raise ValueError('New runs need an empty directory')
    load_kwargs = {k: cfg[k] for k in ('task_roots', 'require_grade', 'ignore_grade') if cfg.get(k)}
    selected = load_tasks(cfg['tasks'], **load_kwargs) if load_kwargs else load_tasks(cfg['tasks'])
    if 'grade' in cfg.get('judge_modes', ['llm']):
        eligible = []
        for task in selected:
            try:
                _validate_grade_tasks([task], cfg)
            except ValueError:
                print(f'Skipping unqualified grade task: {task["source"]}')
            else:
                eligible.append(task)
        selected = eligible
        if not selected:
            raise ValueError('No executable tasks selected with a qualified grade_fcn; use judge_modes: [llm]')
    output_dir = run_dir
    run_dir = output_dir / 'details'
    run_dir.mkdir(parents=True, exist_ok=True)
    runtime = cfg.get('runtime', {})
    discovery = runtime.get('tool_protocol') == 'hierarchical'
    options = {'discovery': True, 'ecosystem': runtime.get('ecosystem')} if discovery else {}
    tasks = freeze_tasks(selected, run_dir, **options)
    # Standalone Grade receipts must still match the actual frozen evaluation inputs.
    if 'grade' in cfg.get('judge_modes', ['llm']):
        _validate_grade_tasks(tasks, cfg, read(run_dir / 'private.json'))
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    # Freeze evaluation code and its external presets, including uncommitted files.
    for folder in (PACKAGE_DIR.relative_to(ROOT), CONFIG_DIR.relative_to(ROOT)):
        shutil.copytree(ROOT / folder, run_dir / 'implementation' / folder,
                        ignore=shutil.ignore_patterns('__pycache__'))
    for source in ('src/eval/__init__.py',
                   'src/tools/tool_manager.py', 'src/tools/tool_parser.py', 'src/data/process_data.py',
                   'src/data/task_bundle.py', 'src/gen/grade_gen/grade.py', 'src/gen/evidence.py',
                   'src/rewards/grade_runtime.py', 'src/rewards/answer_delivery.py', 'src/utils/hashing.py',
                   'src/utils/trajectory.py', 'src/utils/code.py', 'src/tools/discovery.py',
                   'src/data/discovery.py', 'src/utils/strict_json.py'):
        target = run_dir / 'implementation' / source
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / source, target)
    manifest = {'version': 2, 'created_at': now(), 'git_revision': revision,
                                    'config': cfg, 'task_count': len(tasks),
                                    'planned_attempts': len(tasks) * sum(m['n_samples'] for m in cfg['solvers'])}
    write(run_dir / 'manifest.json', manifest)
    write_run_readme(output_dir, manifest, tasks)
    export_results(run_dir, manifest, tasks, output_dir=output_dir)


def failed_runs(path, session_id=None):
    paths = list((path.parent / 'history' / path.stem).glob('*.json'))
    if path.exists():
        paths.append(path)
    records = [read(p) for p in paths]
    return sum(r.get('status') == 'error' and (session_id is None or r.get('attempt_session_id') == session_id) for r in records)


async def run_rollouts(run_dir, manifest, tasks, display=None):
    cfg = manifest['config']
    bind_enabled = cfg.get('bind_tasks', True)
    output_dir = cfg.get('output_dir')
    private = read(run_dir / 'private.json') if (run_dir / 'private.json').exists() else {}
    managers = {}

    def get_manager(task):
        if task['id'] not in managers:
            managers[task['id']] = make_manager(task, run_dir)
        return managers[task['id']]

    async def run_model(model):
        semaphore = asyncio.Semaphore(model['concurrency'])
        async def one(task, sample):
            path = run_dir / 'attempts' / (key(task, model, sample) + '.json')
            label = key(task, model, sample)
            async with semaphore:
                if path.exists():
                    saved = read(path)
                    if saved['status'] == 'complete':
                        if bind_enabled and task.get('task_binding'):
                            sync_attempt_to_task(task, saved, model=model, runtime=cfg['runtime'],
                                                 private=private.get(task['id'], {}), output_dir=output_dir)
                        if display:
                            display.emit('skip', label, reason='已有完整 rollout，跳过')
                        return
                elif bind_enabled and task.get('task_binding'):
                    reused = load_bound_attempt(task, model, sample, runtime=cfg['runtime'],
                                                private=private.get(task['id'], {}), output_dir=output_dir)
                    if reused is not None:
                        write(path, reused)
                        mark_projection_dirty(run_dir)
                        sync_attempt_to_task(task, reused, model=model, runtime=cfg['runtime'],
                                             private=private.get(task['id'], {}), output_dir=output_dir)
                        if display:
                            display.emit('skip', label, reason='复用任务目录已有匹配指纹的完整 rollout')
                        return
                allowance = cfg.get('retries', {}).get('attempts', 0)
                if failed_runs(path) > allowance and display:
                    display.emit('skip', label, reason='故障重试次数已用完；保留失败记录')
                while failed_runs(path) <= allowance:
                    archive(path)
                    kwargs = {'on_event': partial(display.emit, label=label)} if display else {}
                    result = await rollout(task, model, cfg['runtime'], get_manager(task), sample, path, **kwargs)
                    mark_projection_dirty(run_dir)
                    if result['status'] != 'complete' and failed_runs(path) <= allowance and display:
                        display.emit('retry', label)
                    if result['status'] == 'complete':
                        if bind_enabled and task.get('task_binding'):
                            sync_attempt_to_task(task, result, model=model, runtime=cfg['runtime'],
                                                 private=private.get(task['id'], {}), output_dir=output_dir)
                        break
        await asyncio.gather(*(one(task, sample) for task in tasks for sample in range(model['n_samples'])))
    try:
        await asyncio.gather(*(run_model(model) for model in cfg['solvers']))
    finally:
        for manager in managers.values():
            manager.shutdown()


async def run_judges(run_dir, manifest, tasks, judge_id, judge_config=None, display=None, mode='llm'):
    cfg = manifest['config']
    output_dir = cfg.get('output_dir')
    private = read(run_dir / 'private.json') if (run_dir / 'private.json').exists() else {}
    if mode == 'grade':
        from .evaluation.grade import grade_judge, TRAJECTORY_CONTRACT
        config = {'backend': 'grade', 'execution_timeout_seconds': 10, 'concurrency': 1,
                  'trajectory_contract': TRAJECTORY_CONTRACT}
    else:
        config = copy.deepcopy(judge_config or cfg['judge'])
        if config.get('backend', 'api') != 'api':
            raise ValueError('LLM Judge uses an OpenAI-compatible API endpoint')
        if 'api_key' in config:
            raise ValueError('Use api_key_env')
        if 'prompt' not in config:
            config['prompt'] = Path(config['prompt_path']).read_text() if config.get('prompt_path') else JUDGE_PROMPT
    settings_path = run_dir / 'judgments' / judge_id / 'settings.json'
    if settings_path.exists():
        previous = read(settings_path)
        # Worker count changes scheduling only; completed verdicts remain reusable.
        if ({k: v for k, v in previous.items() if k != 'concurrency'}
                != {k: v for k, v in config.items() if k != 'concurrency'}):
            raise ValueError('Judge settings changed; choose a different --judge-id')
    if not settings_path.exists():
        # Rejudging can use newer code than the rollout's original implementation snapshot.
        for source in ('src/eval/toolagent/evaluation/judge.py', 'src/eval/toolagent/evaluation/prompts.py',
                       'src/eval/toolagent/evaluation/grade.py', 'src/eval/toolagent/runtime/backends.py',
                       'src/eval/toolagent/run.py', 'src/eval/toolagent/core/results.py',
                       'src/eval/toolagent/evaluation/metrics.py', 'src/eval/toolagent/evaluation/compare.py',
                       'src/gen/grade_gen/grade.py', 'src/gen/evidence.py', 'src/rewards/grade_runtime.py',
                        'src/rewards/answer_delivery.py',
                       'src/utils/trajectory.py', 'src/utils/code.py'):
            target = settings_path.parent / 'implementation' / source
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / source, target)
    write(settings_path, config)
    semaphore = asyncio.Semaphore(config['concurrency'])
    async def one(task, model, sample):
        basename = key(task, model, sample) + '.json'
        attempt_path = run_dir / 'attempts' / basename
        path = settings_path.parent / basename
        label = f'{key(task, model, sample)} / {"Grade function" if mode == "grade" else "LLM Judge"}'
        async with semaphore:
            if not attempt_path.exists():
                if display:
                    display.emit('skip', label, reason='rollout 尚未运行')
                return
            attempt = read(attempt_path)
            if attempt['status'] != 'complete':
                if display:
                    display.emit('skip', label, reason='rollout 未完成；不进行判分')
                return
            if path.exists():
                existing = read(path)
                if existing.get('attempt_session_id') != attempt['session_id']:
                    archive(path)
                elif existing['status'] == 'complete':
                    if cfg.get('bind_tasks', True) and task.get('task_binding'):
                        sync_judgment_to_task(task, existing, judge_id, output_dir=output_dir)
                    if display:
                        display.emit('skip', label, reason='已有当前轨迹的完整判分')
                    return
            allowance = 0 if mode == 'grade' else cfg.get('retries', {}).get('judgments', 1)
            if failed_runs(path, attempt['session_id']) > allowance and display:
                display.emit('skip', label, reason='Judge 重试次数已用完；保留失败记录')
            while failed_runs(path, attempt['session_id']) <= allowance:
                archive(path)
                kwargs = {'on_event': partial(display.emit, label=label)} if display else {}
                evaluator = grade_judge if mode == 'grade' else judge
                result = await evaluator(task, attempt, config, path, private=private.get(task['id'], {}), **kwargs)
                mark_projection_dirty(run_dir)
                if result['status'] != 'complete' and failed_runs(path, attempt['session_id']) <= allowance and display:
                    display.emit('retry', label)
                if result['status'] == 'complete':
                    if cfg.get('bind_tasks', True) and task.get('task_binding'):
                        sync_judgment_to_task(task, result, judge_id, output_dir=output_dir)
                    break
    await asyncio.gather(*(one(task, model, sample) for task in tasks for model in cfg['solvers']
                           for sample in range(model['n_samples'])))


def replay(run_dir, manifest, tasks, display, task_id=None, solver=None, sample=0, judge_id='primary'):
    """Render one saved attempt and judgment without loading a backend or environment."""
    selected = next((t for t in tasks if t['id'] == (task_id or tasks[0]['id'])), None)
    if selected is None:
        raise ValueError(f'Unknown task: {task_id}')
    model = next((m for m in manifest['config']['solvers'] if m['name'] == (solver or manifest['config']['solvers'][0]['name'])), None)
    if model is None:
        raise ValueError(f'Unknown solver: {solver}')
    path = run_dir / 'attempts' / (key(selected, model, sample) + '.json')
    if not path.exists():
        raise ValueError(f'No saved attempt: {path}')
    display.task(selected)
    display.note('REPLAY · 历史轨迹回放，不发送模型请求、不执行环境动作', 'bold yellow')
    attempt = read(path)
    label = path.stem
    for step in attempt.get('steps', []):
        display.emit('response', label, step=step)
        display.emit('observation', label, step=step)
        if step.get('execution_skipped'):
            display.note(f'工具未执行：{step["execution_skipped"]}', 'yellow')
    display.emit('finish', label, record=attempt)
    judgment_path = run_dir / 'judgments' / judge_id / path.name
    if judgment_path.exists():
        judgment = read(judgment_path)
        if judgment.get('attempt_session_id') == attempt['session_id']:
            display.emit('finish', label + ' / Judge', record=judgment)
        else:
            display.note('现有 Judge 对应旧轨迹，未作为本次判分展示。', 'yellow')


async def execute(run_dir, **kwargs):
    """Recover the projection on cancellation without masking the original failure."""
    succeeded = False
    try:
        result = await _execute(run_dir, **kwargs)
        succeeded = True
        return result
    finally:
        if not succeeded:
            import logging
            records = evidence_dir(Path(run_dir))
            try:
                export_results(records, read(records / 'manifest.json'), read(records / 'tasks.json'),
                               output_dir=Path(run_dir), projection_status='partial_recovered')
            except Exception:
                logging.getLogger(__name__).exception('Could not recover evaluation projection')


async def _execute(run_dir, *, command='run', judge_mode=None, judge_id='primary',
                   judge_config_path=None, display=None, task_id=None, solver=None, sample=0,
                   task_roots=None, bind_tasks=None, student_solver=None, teacher_solver=None,
                   output_dir=None):
    """Execute a prepared run; return structured reports without exiting the caller."""
    run_dir = Path(run_dir).resolve()
    display = display or Terminal('quiet')
    records_dir = evidence_dir(run_dir)
    if not (records_dir / 'manifest.json').exists():
        raise ValueError('New runs need input or config')
    manifest, tasks = read(records_dir / 'manifest.json'), read(records_dir / 'tasks.json')
    if bind_tasks is not None:
        manifest['config']['bind_tasks'] = bool(bind_tasks)
    if output_dir is not None:
        manifest['config']['output_dir'] = str(Path(output_dir).resolve())
    modes = (['llm', 'grade'] if judge_mode == 'both' else [judge_mode]) if judge_mode else manifest['config'].get('judge_modes', ['llm'])
    judge_ids = {mode: (judge_id if mode == 'llm' else ('grade' if judge_id == 'primary' else judge_id + '_grade')) for mode in modes}
    with display.record_to(run_dir / 'console.log', command, enabled=command not in ('inspect', 'replay')):
        if command == 'replay':
            replay(records_dir, manifest, tasks, display, task_id, solver, sample, judge_id)
            return {'run_dir': str(run_dir), 'complete': True, 'exit_code': 0, 'reports': {}}
        if command not in ('summarize', 'reparse', 'bind'):
            display.overview(manifest, tasks, run_dir, command, records_dir)
        if command in ('prepare', 'inspect'):
            display.print(f'已冻结 {len(tasks)} 道任务 / {manifest["planned_attempts"]} 次计划采样；未调用模型。')
            display.print(f'运行目录  {run_dir}')
            return {'run_dir': str(run_dir), 'complete': True, 'exit_code': 0, 'reports': {}}
        if command == 'reparse':
            display.note(f'Reparsed {reparse_errors(records_dir, judge_id)} saved format failures; no API calls')
        if command in ('run', 'rollout'):
            with display.progress('ROLLOUT', manifest['planned_attempts']):
                await run_rollouts(records_dir, manifest, tasks, display)
        if command in ('run', 'judge'):
            judge_config = expand(yaml.safe_load(Path(judge_config_path).read_text())) if judge_config_path else None
            for mode in modes:
                with display.progress('GRADE FUNCTION' if mode == 'grade' else 'LLM JUDGE', manifest['planned_attempts']):
                    await run_judges(records_dir, manifest, tasks, judge_ids[mode], judge_config, display, mode)
        report_modes = list(modes)
        if ('llm' in modes and 'grade' not in modes
                and (records_dir / 'judgments/grade/settings.json').exists()):
            # Rejudge saved rollouts independently while retaining their original Grade.
            report_modes.append('grade')
            judge_ids['grade'] = 'grade'
        reports = {}
        comparison = None
        for mode in report_modes:
            report = summarize(records_dir, judge_ids[mode], report_dir=run_dir)
            reports[mode] = report
            if command != 'bind':
                display.note(f'判分方式：{mode} · {judge_ids[mode]}', 'bold cyan')
                display.summary(report, run_dir)
        export_results(records_dir, manifest, tasks, output_dir=run_dir, judge_ids=judge_ids, reports=reports)
        if set(report_modes) == {'llm', 'grade'}:
            comparison = compare_judges(records_dir, run_dir, judge_ids['llm'], judge_ids['grade'])
            if command != 'bind':
                display.print(f'两种 Judge：{comparison["paired_valid"]}/{comparison["planned"]} 条可对照，{comparison["disagreements"]} 条分歧。')
        should_bind = (command == 'bind') or (
            manifest['config'].get('bind_tasks', True) if bind_tasks is None else bool(bind_tasks)
        )
        task_binding_report = None
        if should_bind:
            task_binding_report = sync_run_to_task_dirs(
                records_dir, manifest, tasks,
                output_dir=run_dir, judge_ids=judge_ids,
                task_roots=task_roots, student_solver=student_solver, teacher_solver=teacher_solver,
            )
            if task_binding_report['bound_phases'] > 0:
                display.note(
                    f'已保存评测结果至 {task_binding_report["bound_task_dirs"]} 个任务目录 '
                    f'({task_binding_report["bound_phases"]} 个阶段)',
                    'green',
                )
        complete = (
            task_binding_report is not None and task_binding_report['unbound_tasks'] == 0
            if command == 'bind' else
            all(g['rollouts_complete'] == g['planned'] for g in next(iter(reports.values()))['groups'])
            if command == 'rollout' else all(reports[mode]['complete'] for mode in modes)
        )
        return {'run_dir': str(run_dir), 'complete': complete, 'exit_code': 0 if complete else 2,
                'reports': reports, 'comparison': comparison, 'task_binding': task_binding_report}


def preset(backend):
    if backend not in ('api', 'sglang'):
        raise ValueError('backend must be api or sglang')
    return CONFIG_DIR / ('eval_qwen9b.yaml' if backend == 'sglang' else 'eval_ds41.yaml')


async def evaluate(input_path=None, *, query_json=None, task_dir=None, task_roots=None, bind_tasks=None,
                    require_grade=None, ignore_grade=None,
                    student_solver=None, teacher_solver=None, backend='api', config=None, run_dir=None,
                    samples=None, row=None, judge_mode=None, display='quiet', tool_protocol=None,
                    output_dir=None):
    """Evaluate RL JSONL, task bundle folders, or a QueryGen JSON checkpoint, or resume run_dir.

    Existing async pipelines: result = await evaluate(export_path, samples=4).
    Synchronous callers: result = asyncio.run(evaluate(export_path, samples=4)).
    A False complete means unresolved infrastructure/judging/task issues, not failure on the tasks.
    """
    if samples is not None and (type(samples) is not int or samples < 1):
        raise ValueError('samples must be positive')
    supplied = sum(x is not None for x in (input_path, query_json, task_dir))
    if tool_protocol is not None and not (supplied or config):
        raise ValueError('tool_protocol requires a new input or config')
    if supplied > 1:
        raise ValueError('Choose one input: RL JSONL, QueryGen JSON, or task_dir')
    if query_json is not None and config is None and backend != 'api':
        raise ValueError('QueryGen JSON defaults to API; select another backend with a custom config')
    if row is not None and (input_path is None or type(row) is not int or row < 0):
        raise ValueError('row requires input_path and must be nonnegative')
    if judge_mode not in (None, 'llm', 'grade', 'both'):
        raise ValueError('judge_mode must be llm, grade or both')
    if supplied == 0 and config is None and (run_dir is None or samples is not None):
        raise ValueError('Provide input_path/query_json/task_dir/config for a new run, or run_dir to resume')
    load_dotenv(ROOT / '.env')
    run_dir = Path(run_dir).resolve() if run_dir else new_run_dir()
    output_dir = Path(output_dir).resolve() if output_dir is not None else None
    _resolve_list = lambda v: [Path(p).resolve() for p in ([v] if isinstance(v, (str, Path)) else v)] if v is not None else None
    resolved_task_dirs = _resolve_list(task_dir)
    resolved_roots = _resolve_list(task_roots)
    if supplied > 0 or config is not None:
        selected_config = Path(config).resolve() if config else preset(backend)
        prepare(selected_config, run_dir,
                input_path=Path(input_path).resolve() if input_path is not None else None,
                query_json_path=Path(query_json).resolve() if query_json is not None else None,
                task_dir_paths=resolved_task_dirs,
                task_roots=resolved_roots,
                bind_tasks=bind_tasks,
                output_dir=output_dir,
                require_grade=require_grade,
                ignore_grade=ignore_grade,
                solver_backend=backend if config is None else None,
                tool_protocol=tool_protocol, row=row, samples=samples,
                judge_modes=(['llm', 'grade'] if judge_mode == 'both' else [judge_mode]) if judge_mode else None)
    return await execute(
        run_dir,
        judge_mode=judge_mode,
        display=Terminal(display),
        task_roots=resolved_roots,
        bind_tasks=bind_tasks,
        output_dir=output_dir,
        student_solver=student_solver,
        teacher_solver=teacher_solver,
    )


async def main(argv=None):
    parser = argparse.ArgumentParser(description='ToolAgent Evaluation · Independent solver runs and judging')
    parser.add_argument('command', nargs='?', default='run',
                        choices=['prepare', 'run', 'rollout', 'judge', 'summarize', 'bind', 'reparse', 'inspect', 'replay'])
    parser.add_argument('--input', type=Path, help='RL JSONL；默认使用 DeepSeek API 配置')
    parser.add_argument('--task-dir', type=Path, nargs='+',
                        help='任务目录 tasks/<id> 或根目录 tasks/；按 <phase>/grade.json 跳过筛除任务')
    parser.add_argument('--task-root', type=Path, nargs='+',
                        help='任务根目录列表；用于为 --input RL JSONL 或已有 --run-dir 查找任务绑定')
    parser.add_argument('--no-bind-tasks', action='store_true', help='禁用 phase 级评测产物的复用和写入')
    parser.add_argument('--require-grade', action='store_true', help='仅评测已有 <phase>/grade.json 且判定 passed 的阶段')
    parser.add_argument('--ignore-grade', action='store_true', help='忽略 <phase>/grade.json，强制评测所有阶段')
    parser.add_argument('--student-solver', help='RL/SFT 难度路由使用的训练目标模型 solver 名称（如 qwen9b）')
    parser.add_argument('--teacher-solver', help='SFT 轨迹筛选使用的强模型 solver 名称（如 deepseek41）')
    parser.add_argument('--query-json', type=Path, help='QueryGen 原始 JSON；默认只取已提交的 best task，使用 LLM Judge')
    parser.add_argument('--row', type=int, help='仅选择指定的零基非空记录，须与 --input 一起使用')
    parser.add_argument('--samples', type=int, help='新运行的每模型独立采样次数；RL 默认 8，QueryGen JSON 默认 4')
    parser.add_argument('--tool-protocol', choices=['direct', 'hierarchical'], help='Tool protocol for a new run')
    parser.add_argument('--config', type=Path, help='自定义评测 YAML')
    parser.add_argument('--backend', choices=['api', 'sglang'], help='新运行预设；默认 api；sglang 使用已有本地模型服务')
    parser.add_argument('--run-dir', type=Path,
                        help='运行工作区；省略时在系统临时目录创建，评测证据仍写入各任务 phase')
    parser.add_argument('--output-dir', type=Path,
                        help='可选：把 phase 评测产物改存到 <output_dir>/tasks/<lifecycle_id>/<phase>/eval/')
    parser.add_argument('--display', choices=['normal', 'full', 'quiet', 'progress'], default='normal',
                        help='normal: 仪表盘与步骤摘要；progress: 整体进度条；full: 完整交互；quiet: 仅汇总')
    parser.add_argument('--judge-mode', choices=['llm', 'grade', 'both'], help='两种判分共用相同 rollout；新 RL 配置默认 both')
    parser.add_argument('--judge-id', default='primary')
    parser.add_argument('--judge-config', type=Path, help='独立重判使用的 Judge YAML')
    parser.add_argument('--task', help='回放的任务 ID；默认第一个')
    parser.add_argument('--solver', help='回放的模型名称；默认第一个')
    parser.add_argument('--sample', type=int, default=0, help='回放的零基采样编号；默认 0')
    args = parser.parse_args(argv)
    has_new_input = sum(bool(x) for x in (args.input, args.query_json, args.task_dir))
    if args.tool_protocol and not (has_new_input or args.config):
        parser.error('--tool-protocol requires a new input or config')
    if has_new_input > 1:
        parser.error('--input、--query-json 与 --task-dir 只能选择一个')
    if not re.fullmatch(r'[a-zA-Z0-9_-]+', args.judge_id):
        parser.error('judge-id must be a simple name')
    if args.backend and (args.config or not (args.input or args.task_dir)):
        parser.error('--backend 仅与 --input 或 --task-dir 使用；自定义 --config 已指定 backend')
    if args.row is not None and (args.input is None or args.row < 0):
        parser.error('--row 需要 --input，且必须非负')
    if args.require_grade and args.ignore_grade:
        parser.error('--require-grade 与 --ignore-grade 不能同时使用')
    if args.samples is not None and (args.samples < 1 or not (has_new_input or args.config)):
        parser.error('--samples 必须为正数，且需要 --input、--task-dir、--query-json 或 --config')
    if args.sample < 0:
        parser.error('--sample 必须非负')
    if args.command in ('inspect', 'replay', 'summarize', 'bind', 'reparse', 'judge') and (has_new_input or args.config or args.samples):
        parser.error('此命令读取已有运行，请只指定 --run-dir（新输入先用 prepare）')
    import os
    run_dir = args.run_dir.resolve() if args.run_dir else None
    output_dir = args.output_dir.resolve() if args.output_dir is not None else None
    if run_dir is None:
        if has_new_input or args.config:
            run_dir = new_run_dir()
        else:
            parser.error('请提供 --input、--task-dir、--query-json 新建评测，或 --run-dir 续跑 / 查看')
    config_path = args.config.resolve() if args.config else preset(args.backend or 'api') if has_new_input else None
    input_path = args.input.resolve() if args.input else None
    query_json_path = args.query_json.resolve() if args.query_json else None
    task_dir_paths = [p.resolve() for p in args.task_dir] if args.task_dir else None
    task_roots = [p.resolve() for p in args.task_root] if args.task_root else None
    bind_tasks = False if args.no_bind_tasks else None
    judge_path = args.judge_config.resolve() if args.judge_config else None
    os.chdir(ROOT)
    load_dotenv(ROOT / '.env')
    display = Terminal(args.display)
    if config_path:
        display.note('正在读取评测输入、冻结环境并检查初态…', 'cyan')
        prepare(config_path, run_dir, input_path=input_path, query_json_path=query_json_path,
                task_dir_paths=task_dir_paths, task_roots=task_roots, bind_tasks=bind_tasks,
                output_dir=output_dir,
                require_grade=True if args.require_grade else None,
                ignore_grade=True if args.ignore_grade else None,
                tool_protocol=args.tool_protocol, solver_backend=args.backend, row=args.row, samples=args.samples,
                judge_modes=([args.judge_mode] if args.judge_mode != 'both' else ['llm', 'grade']) if args.judge_mode else None)
    result = await execute(
        run_dir, command=args.command, judge_mode=args.judge_mode,
        judge_id=args.judge_id, judge_config_path=judge_path, display=display,
        task_id=args.task, solver=args.solver, sample=args.sample,
        task_roots=task_roots, bind_tasks=bind_tasks,
        output_dir=output_dir,
        student_solver=args.student_solver, teacher_solver=args.teacher_solver,
    )
    return result['exit_code']


def entrypoint():
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        Terminal().console.print('已中断；当前证据已保存。使用相同 --run-dir 续跑。', style='yellow')
        raise SystemExit(130)
    except Exception as exc:
        Terminal().console.print(Text(f'ToolAgent Evaluation error · {type(exc).__name__}: {exc}', style='red'))
        raise SystemExit(1)


if __name__ == '__main__':
    entrypoint()

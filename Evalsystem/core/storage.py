"""Atomic evidence files; retries keep their earlier records."""
import json
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(Path(path).read_text())


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + '.tmp')
    pending.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')
    pending.replace(path)


def archive(path):
    path = Path(path)
    if path.exists():
        record = read(path)
        if record.get('status') == 'running':
            record['status'] = 'interrupted'
            record['archived_reason'] = 'interrupted_before_completion'
            write(path, record)
        folder = path.parent / 'history' / path.stem
        folder.mkdir(parents=True, exist_ok=True)
        path.replace(folder / f'{len(list(folder.glob("*.json"))):04d}.json')


def evidence_dir(run_dir):
    """New runs group machine records in details; existing flat runs remain readable."""
    run_dir = Path(run_dir)
    return run_dir / 'details' if (run_dir / 'details' / 'manifest.json').exists() else run_dir


def write_run_readme(run_dir, manifest, tasks):
    """One human entry point; evidence files remain lossless and independently usable."""
    modes = manifest['config'].get('judge_modes', ['llm'])
    lines = ['# 本次评测', '',
             f'创建时间：{manifest["created_at"]}。{len(tasks)} 道任务，计划 {manifest["planned_attempts"]} 次独立采样。', '',
             '先看 **summary_primary.md** 了解结果，再看 **console.log** 了解运行过程。准备后尚未执行时没有结果汇总。', '',
             '| 入口 | 内容 |', '| --- | --- |',
             '| [结果汇总](summary_primary.md) | 通过数/总次数、通过率、Grade 平均 reward、异常；每次汇总更新 |',
             '| [终端记录](console.log) | 按运行顺序追加；包含命令与时间，不含动态刷新控制码 |',
             '| [原始记录](details/) | 输入、环境与代码快照、逐次执行和判分；排查问题时再打开 |']
    if 'grade' in modes:
        lines.append('| [规则评分](summary_grade.md) | 直接执行导出的评分函数 |')
    if set(modes) == {'llm', 'grade'}:
        lines.append('| [两种 Judge 对照](comparison_primary_grade.md) | 逐采样比较两种判分 |')
    lines.extend(['', '## 模型与任务', ''])
    for model in manifest['config']['solvers']:
        lines.append(f'- {model["name"]}：`{model["model"]}`，每题 {model["n_samples"]} 次。')
    lines.append(f'- LLM Judge：`{manifest["config"]["judge"]["model"]}`。判分模式：{manifest["config"].get("judge_modes", ["llm"])}。')
    lines.extend(['', '| 任务 | 环境 | 输入来源 |', '| --- | --- | --- |'])
    for task in tasks:
        source = task['source']
        path = source.get('rl_jsonl') or source.get('checkpoint', '')
        position = f'row={source["row"]}' if 'row' in source else f'scenario={source.get("scenario")}, turn={source.get("turn")}'
        lines.append(f'| {task["id"]} | {", ".join(task["envs"])} | `{Path(path).name}` · {position} |')
    lines.extend(['', '## 查看与续跑', '', '在 ToolAgent 仓库根目录执行：', '', '```bash',
                  f'python -m Evalsystem inspect --run-dir "{run_dir}"',
                  f'python -m Evalsystem replay --run-dir "{run_dir}" --sample 0',
                  f'python -m Evalsystem --run-dir "{run_dir}"', '```', '',
                  '## details 内部文件', '',
                  '- `tasks.json`：公开输入、环境初态和工具 schema。',
                  '- `manifest.json`：冻结的模型、预算、采样配置。',
                  '- `attempts/`：求解模型的逐次执行；`history/` 保存重试前的记录。',
                  '- `judgments/`：Judge 判分、核验依据与重试记录。',
                  '- `environments/`、`implementation/`：本次运行的环境代码与实现快照。',
                  '- `private.json`：参考／评分材料，不发给求解模型。',
                  '- `summary_*.json`：机器可读统计；人读上层 Markdown 汇总即可。', ''])
    (Path(run_dir) / 'README.md').write_text('\n'.join(lines))

"""Readable terminal events; display choices never change saved/model inputs."""
import json
import time
from collections import Counter
from contextlib import contextmanager

from rich import box
from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.progress_bar import ProgressBar

from ..core.storage import now, read, write
from .activity import Activity, line, tool_name, result_summary


def formatted(value):
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def preview(value, limit=None):
    text = formatted(value)
    if limit and len(text) > limit:
        text = text[:limit] + f'\n… [终端省略 {len(text) - limit:,} 字符；完整内容已保存在运行目录]'
    return Text(text)


class Terminal:
    def __init__(self, display='normal', console=None):
        self.console = console or Console(highlight=False, markup=False)
        self.display = display
        self.active = {}
        self.counts = Counter()
        self.phase = ''
        self.total = 0
        self.live = None
        self.log_console = None
        self.transcript = None
        self.activity = Activity()
        self.tasks = {}
        self.phase_started = time.monotonic()
        self.sample_states = {}
        self.progress_path = None
        self.phase_progress = {}
        self.task_totals = {}

    def print(self, value, **kwargs):
        self.console.print(value, **kwargs)
        if self.log_console:
            self.log_console.print(value, **kwargs)

    @contextmanager
    def record_to(self, path, command, enabled=True):
        if not enabled:
            yield
            return
        with path.open('a') as stream:
            self.progress_path = path.parent / 'progress.json'
            if self.progress_path.exists():
                self.phase_progress = read(self.progress_path).get('phases', {})
            self.log_console = Console(file=stream, width=120, force_terminal=False,
                                       color_system=None, highlight=False, markup=False)
            self.log_console.print(Text(f'\n=== {now()} · {command} ==='))
            self.transcript = Terminal('full', console=self.log_console)
            try:
                yield
            except BaseException as exc:
                self.log_console.print(Text(f'运行终止 · {type(exc).__name__}: {exc}'))
                raise
            finally:
                self.log_console = None
                self.transcript = None
                self.progress_path = None

    @property
    def full(self):
        return self.display == 'full'

    def panel(self, title, body, color='cyan'):
        if self.display not in ('quiet', 'progress'):
            self.print(Panel(body, title=Text(title), title_align='left',
                                     border_style=color, box=box.ROUNDED, padding=(0, 1)))

    def note(self, message, style='dim'):
        if self.display != 'quiet':
            self.print(Text(message, style=style))

    def overview(self, manifest, tasks, run_dir, command, records_dir=None):
        self.tasks = {t['id']: t for t in tasks}
        records_dir = records_dir or run_dir
        cfg = manifest['config']
        self.task_totals = {task['id']: sum(model['n_samples'] for model in cfg['solvers']) for task in tasks}
        self.panel('ToolAgent Evaluation', Text(
            f'{command.upper()}  ·  {len(tasks)} 道任务  ·  {manifest["planned_attempts"]} 次计划采样\n'
            f'运行目录  {run_dir}\n输入快照  {records_dir / "tasks.json"}', style='bold cyan'))
        table = Table(box=box.SIMPLE, expand=True)
        for column in ('角色', '名称 / checkpoint', '后端', '采样 / 并发'):
            table.add_column(column)
        for model in cfg['solvers']:
            table.add_row(model['name'], model['model'], model['backend'],
                          f'{model["n_samples"]} / {model["concurrency"]}')
        judge = cfg['judge']
        if 'llm' in cfg.get('judge_modes', ['llm']):
            table.add_row('LLM Judge', judge['model'], judge.get('backend', 'api'), f'— / {judge["concurrency"]}')
        if 'grade' in cfg.get('judge_modes', []):
            table.add_row('Grade function', 'RL metadata.grade_fcn', 'Python', '— / 1')
        self.panel('Models', table)
        runtime = cfg['runtime']
        observation = f'{runtime["max_tool_response_length"]:,} 字符' if runtime['max_tool_response_length'] else '完整（不截断）'
        self.note(f'预算  {runtime["max_interaction_turns"]} 轮 · context {runtime["rollout_max_context_len"]:,}'
                  f' · generation {runtime["rollout_max_response_len"]:,} tokens'
                  f' · observation {observation}')
        if runtime.get('profile_overrides'):
            self.note('本次覆盖评测默认预算：' + formatted(runtime['profile_overrides']), 'yellow')
        for task in tasks:
            self.task(task)

    def task(self, task):
        if self.display in ('normal', 'quiet'):
            if self.transcript:
                self.transcript.task(task)
            if self.display == 'quiet':
                return
            self.panel(f'{task["id"]} · {", ".join(task["envs"])}', Group(
                Text(line(task['query'], 210)),
                Text(f'{len(task["messages"])} 条公开消息 · {len(task["tools"])} 个工具 · 历史和完整 query 见日志', style='dim')))
            return
        counts = Counter(m['role'] for m in task['messages'])
        self.panel(f'{task["id"]} · Input', Group(
            preview(task.get('source', {})),
            Text('环境  ' + ', '.join(task['envs']), style='green'),
            Text(f'{len(task["messages"])} 条公开消息 · {dict(counts)} · {len(task["tools"])} 个工具'),
        ))
        self.panel(f'{task["id"]} · Query', preview(task['query']), 'bright_cyan')
        self.panel('System / 公开历史（不重放工具）', Group(*[
            Group(Text(f'{i:02d}  {m["role"]}', style='bold blue'),
                  preview(m, None if self.full else 450))
            for i, m in enumerate(task['messages'][:-1])
        ]) if len(task['messages']) > 1 else Text('无历史消息'))
        if self.full:
            self.panel('工具 schema', preview(task['tools']))
            self.panel('环境初态 · 运行器持有，不作为额外消息发送给模型', preview(task['initial_state']), 'green')
        else:
            table = Table('Tool', '说明', box=box.SIMPLE, expand=True)
            for schema in task['tools']:
                function = schema['function']
                description = function.get('description', '').split('\n')[0]
                table.add_row(Text(function['name']), Text(description[:150]))
            self.panel('可用工具', table)
            rows = []
            for env, state in task['initial_state'].items():
                fields = ', '.join(f'{k}: {len(v)} 项' if isinstance(v, (list, dict)) else f'{k}: {str(v)[:80]}'
                                   for k, v in state.items()) if isinstance(state, dict) else type(state).__name__
                rows.append(Text(f'{env}  {fields}'))
            self.panel('环境初态摘要 · 完整内容见 tasks.json / --display full', Group(*rows), 'green')

    def dashboard(self):
        if self.display == 'progress':
            return Panel(Group(Text(self.progress_text(), style='bold cyan'),
                               ProgressBar(total=self.total, completed=sum(self.counts.values()))),
                         title='ToolAgent Evaluation · 整体进度', border_style='cyan')
        if self.display == 'normal':
            return self.compact_dashboard()
        done = sum(self.counts.values())
        table = Table(box=box.SIMPLE, expand=True)
        table.add_column('任务 / 模型 / 采样')
        table.add_column('当前状态')
        table.add_column('耗时', justify='right')
        for label, item in list(self.active.items())[:8]:
            table.add_row(Text(label), Text(item['status']), f'{time.monotonic() - item["start"]:.0f}s')
        if len(self.active) > 8:
            table.add_row(f'另有 {len(self.active) - 8} 个进行中', '', '')
        return Panel(Group(Text(f'{self.phase}  {done}/{self.total} 已处理  ·  '
                                + '  '.join(f'{k} {v}' for k, v in self.counts.items()), style='bold cyan'), table),
                     title='Live · 等待模型时持续计时', border_style='cyan')

    @contextmanager
    def progress(self, phase, total):
        self.phase, self.total = phase, total
        self.phase_started = time.monotonic()
        self.active.clear()
        self.counts.clear()
        self.sample_states.clear()
        self.save_progress()
        if self.display == 'progress' and not self.console.is_terminal:
            self.print(Text(self.progress_text()))
        # Plain redirected logs keep every event without cursor control sequences.
        if self.console.is_terminal and self.display != 'quiet':
            with self.activity.keyboard(self.display == 'normal'), Live(
                      get_renderable=self.dashboard, console=self.console, refresh_per_second=2,
                      screen=self.display == 'normal', transient=True, vertical_overflow='crop') as live:
                self.live = live
                try:
                    yield
                finally:
                    self.live = None
        else:
            yield
        self.note(f'{phase} · ' + ' · '.join(f'{k} {v}' for k, v in self.counts.items()))

    def progress_text(self):
        done = sum(self.counts.values())
        percent = done / self.total if self.total else 0
        tasks_done = Counter(label.split('__')[0] for label, state in self.sample_states.items()
                             if state not in ('running', 'retrying'))
        complete_tasks = sum(tasks_done[task] >= total for task, total in self.task_totals.items())
        width = 24
        filled = int(width * percent)
        bar = '#' * filled + '-' * (width - filled)
        return (f'{self.phase} [{bar}] {done:,}/{self.total:,} ({percent:.1%})'
                f' · 任务 {complete_tasks}/{len(self.task_totals)}'
                f' · 正常结束 {self.counts["complete"]} · 故障 {self.counts["error"]}'
                f' · 跳过 {self.counts["skipped"]}')

    def save_progress(self):
        if self.progress_path is None:
            return
        done = sum(self.counts.values())
        tasks_done = Counter(label.split('__')[0] for label, state in self.sample_states.items()
                             if state not in ('running', 'retrying'))
        snapshot = {'updated_at': now(), 'phase': self.phase, 'total': self.total,
                    'processed': done, 'counts': {state: self.counts[state] for state in
                                                 ('complete', 'error', 'interrupted', 'skipped')},
                    'total_tasks': len(self.task_totals),
                    'completed_tasks': sum(tasks_done[task] >= total for task, total in self.task_totals.items()),
                    'running': sum(state in ('running', 'retrying') for state in self.sample_states.values()),
                    'progress_bar': self.progress_text()}
        self.phase_progress[self.phase] = snapshot
        write(self.progress_path, {**snapshot, 'phases': self.phase_progress})

    def track_progress(self, event, label, data):
        sample = label.split(' / ')[0]
        if event == 'start':
            state = 'running'
        elif event == 'finish':
            state = data['record']['status']
        elif event == 'skip':
            state = 'skipped'
        elif event == 'retry':
            state = 'retrying'
        else:
            return
        self.sample_states[sample] = state
        self.counts = Counter(state for state in self.sample_states.values() if state not in ('running', 'retrying'))
        self.save_progress()

    def emit(self, event, label, **data):
        self.track_progress(event, label, data)
        if self.display == 'progress':
            if event in ('finish', 'skip', 'retry') and not self.console.is_terminal:
                self.print(Text(self.progress_text()))
            return
        if self.display in ('normal', 'quiet'):
            if self.transcript:
                self.transcript.emit(event, label, **data)
            if self.display == 'normal':
                self.compact_event(event, label, **data)
            return
        if event == 'start':
            self.active[label] = {'start': time.monotonic(), 'status': '准备输入'}
            self.note(f'▶ {label} · 开始', 'bold cyan')
        elif event == 'waiting':
            if label in self.active:
                self.active[label]['status'] = f'第 {data["turn"] + 1} 轮 · 等待模型'
            self.note(f'… {label} · 第 {data["turn"] + 1} 轮请求 · 剩余生成 {data["remaining"]:,} tokens')
        elif event == 'response':
            step = data['step']
            turn = step.get('turn', 0) + 1
            message = step['assistant_message']
            body = [Text(f'返回模型  {step.get("actual_model") or "未报告"}  ·  usage {step.get("usage", {})}', style='dim')]
            if message.get('reasoning_content'):
                body += [Text('Reasoning', style='dim'), preview(message['reasoning_content'], None if self.full else 600)]
            if message.get('reasoning_summary'):
                body += [Text('Reasoning summary · API 返回的摘要', style='dim'),
                         preview(message['reasoning_summary'], None if self.full else 600)]
            if message.get('content'):
                body += [Text('Assistant', style='bold'), preview(message['content'])]
            if step.get('malformed'):
                body.append(Text('工具调用格式错误', style='red'))
            for call in step.get('tool_calls', []):
                body += [Text('→ ' + call['name'], style='bold yellow'), preview(call['arguments'])]
            self.panel(f'{label} · Turn {turn}', Group(*body), 'blue')
        elif event == 'not_executed':
            self.note(f'{label} · 本轮工具未执行：{data["reason"]}', 'yellow')
        elif event == 'request_retry':
            self.note(f'{label} · 请求失败 {data["error"]} / HTTP {data["status"]} · '
                      f'{data["delay"]}s 后第 {data["retry"]} 次重试', 'yellow')
        elif event == 'executing':
            if label in self.active:
                self.active[label]['status'] = '执行环境工具'
        elif event == 'observation':
            for item in data['step']['tool_results']:
                self.panel(f'{label} · Tool ← {item.get("name") or "格式反馈"}',
                           Group(Text(f'原始 {len(item["raw"]):,} / 模型可见 {len(item["visible"]):,} 字符', style='dim'),
                                 preview(item['visible']),
                                 *([Text('完整原始返回', style='dim'), preview(item['raw'])]
                                   if self.full and item['raw'] != item['visible'] else [])), 'green')
        elif event == 'inspection':
            self.panel(f'{label} · Judge 只读核验', preview(data['inspection'], None if self.full else 1600), 'magenta')
        elif event == 'finish':
            record = data['record']
            self.active.pop(label, None)
            status = record['status']
            body = [Text(f'{status} · {record.get("termination_reason", "judge")} · '
                         f'{record.get("elapsed_seconds", 0):.1f}s · usage {record.get("usage", {})}')]
            color = 'green' if status == 'complete' else 'red'
            if 'verdict' in record:
                verdict = record['verdict']
                color = 'yellow' if verdict['task_issues'] else ('green' if verdict['success'] else 'red')
                body += [Text('TASK ISSUE' if verdict['task_issues'] else ('PASS' if verdict['success'] else 'FAIL'), style='bold ' + color),
                         preview(verdict)]
            if record.get('error'):
                body.append(Text(record['error'], style='red'))
            if record.get('request_retries'):
                body += [Text('请求失败 / 重试记录', style='yellow'), preview(record['request_retries'])]
            self.panel(f'{label} · 结束', Group(*body), color)
        elif event == 'skip':
            self.active.pop(label, None)
            self.note(f'↷ {label} · {data["reason"]}')
        elif event == 'retry':
            # Progress counts samples, not extra executions of the same sample.
            self.note(f'↻ {label} · 按配置重试', 'yellow')

    @staticmethod
    def short_label(label):
        parts = label.split(' / ')[0].split('__')
        if len(parts) == 3 and parts[2].isdigit():
            suffix = ' · Judge' if 'LLM Judge' in label else ' · Grade' if 'Grade function' in label else ''
            return f'T{parts[0].removeprefix("task-")}/{parts[1]}#{int(parts[2]) + 1}{suffix}'
        return line(label, 30)

    def compact_dashboard(self):
        self.activity.poll()
        height = self.console.size.height
        done = sum(self.counts.values())
        title = Text(f'{self.phase}   {done}/{self.total} 已处理   ·   {time.monotonic() - self.phase_started:.0f}s', style='bold cyan')
        header = Panel(Group(title, ProgressBar(total=self.total, completed=done)), title='ToolAgent Evaluation · 实时评测', border_style='cyan')
        if self.activity.paused:
            events = self.activity.frozen
            selected = events[self.activity.index] if events else None
            detail = (f'{selected["time"]} · {selected["label"]}\n{selected["summary"]}\n\n{selected["detail"]}'
                      if selected else '尚无执行步骤。')
            lines = Text(detail).wrap(self.console, max(20, self.console.size.width - 6))
            available = max(3, height - 9)
            body = Group(*lines[:available], *([Text('… 完整步骤见 console.log 或 --display full', style='dim')] if len(lines) > available else []))
            return Group(header, Panel(body, title=f'画面已暂停 · 后台继续运行 · 步骤 {self.activity.index + 1}/{len(events)}', border_style='yellow'),
                         Text('←/→ 切换采样  ·  ↑/↓ 上下步骤  ·  g 首步 / G 末步  ·  P 恢复实时', style='bold yellow'))
        active = Table(box=box.SIMPLE, expand=True, padding=(0, 1))
        active.add_column('采样', width=18, no_wrap=True)
        active.add_column('进度 / 生成量', width=23, no_wrap=True)
        active.add_column('当前动作 / 最近结果', overflow='ellipsis', no_wrap=True)
        for label, item in list(self.active.items())[:3]:
            active.add_row(Text(self.short_label(label)),
                           Text(f'{item.get("status", "准备")}\n{item.get("tokens", 0):,} tokens · {time.monotonic()-item["start"]:.0f}s'),
                           Text(f'{item.get("action", "等待模型返回")}\n{item.get("result", "")}'))
        if not self.active:
            active.add_row('等待下一条', '', '')
        elif len(self.active) > 3:
            active.add_row(f'另 {len(self.active) - 3} 个运行中', '', '←/→ 可切换查看所有采样')
        recent = Table(box=box.SIMPLE, expand=True, padding=(0, 1))
        recent.add_column('时间', width=8, min_width=8, no_wrap=True)
        recent.add_column('步骤摘要', ratio=1, overflow='ellipsis', no_wrap=True)
        events = self.activity.selected_events()
        count = max(2, min(7, height - 20))
        for event in events[-count:]:
            recent.add_row(event['time'], Text(event['summary'], style=event['style']))
        group_title = (f'{self.activity.selected_label} · 采样 {self.activity.group_index + 1}/{len(self.activity.groups)}'
                       f' · 步骤 {max(1, len(events) - count + 1)}–{len(events)}') if events else '等待执行步骤'
        return Group(header, active, Panel(recent, title=group_title, subtitle='同一采样按轮次排列 · P 暂停后 g 从头阅读', border_style='blue'),
                     Text('←/→ 或 H/L 切换采样  ·  P 暂停  ·  ↑/↓ 回看（后台继续）  ·  完整输出：console.log', style='dim'))

    def activity_event(self, label, summary, detail='', style='white'):
        self.activity.add(self.short_label(label), summary, detail, style)
        if not self.live:
            self.print(Text(f'{label} · {summary}', style=style))

    def compact_event(self, event, label, **data):
        item = self.active.get(label, {})
        if event == 'start':
            tid = label.split('__')[0]
            query = self.tasks.get(tid, {}).get('query', '')
            self.active[label] = {'start': time.monotonic(), 'status': '准备输入', 'tokens': 0,
                                  'action': line(query, 130) if query else '加载冻结输入', 'result': ''}
            is_judge = any(name in label for name in ('LLM Judge', 'Grade function', '/ Judge'))
            self.activity_event(label, '开始核验已保存轨迹' if is_judge else '开始独立求解', query, 'cyan')
        elif event == 'waiting':
            item['status'] = f'第 {data["turn"] + 1} 轮 · 等待'
            item['remaining'] = data['remaining']
        elif event == 'response':
            step = data['step']
            calls = step.get('tool_calls', [])
            item['tokens'] = item.get('tokens', 0) + step.get('usage', {}).get('completion_tokens', 0)
            item['status'] = f'第 {step.get("turn", 0) + 1} 轮 · 返回'
            item['action'] = line(' / '.join(tool_name(c['name']) for c in calls), 130) if calls else '模型给出答复'
            content = step['assistant_message'].get('content')
            if not calls and content:
                self.activity_event(label, f'第 {step.get("turn", 0) + 1} 轮 · 模型答复：' + line(content, 160), content, 'blue')
            if step.get('malformed'):
                self.activity_event(label, '工具调用格式错误', line(step['assistant_message'], 1500), 'red')
        elif event == 'executing':
            item['status'] = '执行工具'
        elif event == 'observation':
            step = data['step']
            observations = step['tool_results']
            calls = step.get('tool_calls', [])
            details, summaries = [], []
            for i, observation in enumerate(observations):
                name = tool_name(observation.get('name'))
                arguments = calls[i]['arguments'] if i < len(calls) else ''
                result = result_summary(observation['raw'])
                summaries.append(f'{name}({line(arguments, 48)}) → {result}')
                details.append(f'{name}\n参数：{line(arguments, 360)}\n结果：{result}\n模型可见 {len(observation["visible"]):,} 字符\n{observation["visible"][:700]}')
            item['status'] = f'第 {step.get("turn", 0) + 1} 轮 · 已执行'
            item['result'] = line(' / '.join(result_summary(o['raw']) for o in observations), 140)
            summary = f'第 {step.get("turn", 0) + 1} 轮 · {len(observations)} 个工具 · ' + line(' / '.join(summaries), 230)
            self.activity_event(label, summary + ' · 模型可见结果已保存', '\n\n'.join(details),
                                'yellow' if any('错误：' in s for s in summaries) else 'green')
        elif event == 'inspection':
            inspection = data['inspection']
            args = inspection['call']['function']['arguments']
            result = inspection['result']
            summary = '只读核验 ' + line(args, 120)
            item['action'] = summary
            item['result'] = result_summary(result.get('json_text', json.dumps(result, ensure_ascii=False)))
            self.activity_event(label, summary, formatted(inspection), 'magenta')
        elif event == 'finish':
            record = data['record']
            self.active.pop(label, None)
            verdict = record.get('verdict')
            if verdict:
                status = 'TASK ISSUE' if verdict['task_issues'] else 'PASS' if verdict['success'] else 'FAIL'
                summary = f'{status} · ' + line(verdict['reason'], 180)
                detail = formatted(verdict)
                color = 'green' if status == 'PASS' else 'yellow' if status == 'TASK ISSUE' else 'red'
            else:
                reason = record.get('termination_reason', record['status'])
                summary = f'已结束 · {reason} · {record.get("num_tool_calls", 0)} 次工具调用 · {record.get("elapsed_seconds", 0):.1f}s'
                detail = record.get('error') or record.get('final_reply') or summary
                color = 'green' if reason == 'assistant_final' else 'yellow'
            self.activity_event(label, summary, detail, color)
        elif event == 'not_executed':
            self.activity_event(label, '工具未执行：' + data['reason'], style='yellow')
        elif event == 'request_retry':
            self.activity_event(label, f'请求失败 {data["error"]} / HTTP {data["status"]}，{data["delay"]}s 后重试', style='yellow')
        elif event == 'skip':
            self.active.pop(label, None)
            self.activity_event(label, data['reason'], style='dim')
        elif event == 'retry':
            self.activity_event(label, '按配置重试，旧记录已保留', style='yellow')

    def summary(self, report, run_dir):
        table = Table('任务 / 模型', '构题难度', '通过 / 总次数', '通过率', 'Grade 平均 reward', '待解决', box=box.SIMPLE, expand=True)
        for group in report['groups']:
            n = group['planned']
            difficulty = (group.get('construction_difficulty') or {}).get('level') or '未标注'
            table.add_row(Text(group['task_id'] + '\n' + group['solver']), difficulty, f'{group["successes"]}/{n}',
                          f'{group["success_rate"]:.1%}' if group['complete'] else '—',
                          f'{group["mean_grade_reward"]:.3f}' if group.get('mean_grade_reward') is not None else '—',
                          str(group['unresolved']))
        # Quiet suppresses the transcript but keeps the result and its location.
        rates = [Text(f'{name} 总计：{m["successes"]}/{m["planned_attempts"]} · 通过率 ' +
                      (f'{m["success_rate"]:.1%}' if m['success_rate'] is not None else '待判分完整')
                      + ' · Grade 平均 reward '
                      + (f'{m["mean_grade_reward"]:.3f}' if m.get('mean_grade_reward') is not None else '—')
                      + (' · pass@8 ' + (f'{m["pass_at_k"]["8"]:.1%}' if m['pass_at_k']['8'] is not None else '待判分完整')
                         if '8' in m.get('pass_at_k', {}) else ''))
                 for name, m in report['models'].items()]
        self.print(Panel(Group(table, *rates), title=f'ToolAgent Evaluation · 结果 · {report["judge_id"]}',
                                 border_style='green' if report['complete'] else 'yellow'))
        self.print(Text(f'结果  {run_dir / ("summary_" + report["judge_id"] + ".md")}'), soft_wrap=True)
        self.print(Text('Grade 平均 reward：所有计划采样的原始评分均值（0–1）；缺失时显示 —，不含训练 penalty / bonus。', style='dim'))
        for group in report['groups']:
            if group.get('exceptions'):
                self.print(Text(f'{group["task_id"]} / {group["solver"]} · {dict(group["exceptions"])}', style='yellow'))
        if not report['complete']:
            self.print(Text('存在未完成判分或题目问题；尚不计算这些任务的通过率。', style='yellow'))

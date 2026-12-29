"""Execute the dataset grader on this attempt only; no LLM or reference replay."""
import json
import time

from ..runtime.discovery import PROTOCOL

from src.gen.grade_gen.grade import compile_grade_fcn
from ..core.storage import now, write


TRAJECTORY_CONTRACT = 'executed_calls_raw_results_and_current_final_reply_v2'


def attempt_trajectory(attempt):
    """Normalize actual tool executions and the final reply to GradeFCN's event contract."""
    events = []
    for step in attempt.get('steps', []):
        if step.get('execution_skipped'):
            continue
        if attempt.get('tool_protocol') == PROTOCOL:
            for execution in step.get('execution_events', []):
                if 'raw_result' in execution:
                    events.append({'call_id': len(events) * 2, 'name': execution['name'],
                                   'arguments': json.dumps(execution['arguments'], ensure_ascii=False),
                                   'result': execution['raw_result']})
            continue
        for call, observation in zip(step.get('tool_calls', []), step.get('tool_results', [])):
            if observation.get('name') != call['name']:
                continue
            events.append({'call_id': len(events) * 2, 'name': call['name'],
                           'arguments': call['arguments'], 'result': observation['raw']})
    if attempt.get('final_reply'):
        events.append({'call_id': len(events) * 2, 'name': 'final_reply',
                       'arguments': None, 'result': attempt['final_reply']})
    return events


async def grade_judge(task, attempt, config, path, private, on_event=None):
    def emit(event, **data):
        if on_event:
            on_event(event, **data)
    started = time.monotonic()
    emit('start')
    record = {'task_id': task['id'], 'solver': attempt['solver'], 'sample_index': attempt['sample_index'],
              'attempt_session_id': attempt['session_id'], 'started_at': now(), 'status': 'running',
              'backend': 'grade', 'trajectory_contract': TRAJECTORY_CONTRACT,
              'steps': [], 'usage': {'prompt_tokens': 0, 'completion_tokens': 0}}
    write(path, record)
    try:
        code = private.get('training_metadata', {}).get('grade_fcn') or private.get('grade_fcn')
        if not code:
            raise ValueError('RL row has no grade_fcn; rule grading cannot be replaced with an LLM verdict')
        grader = compile_grade_fcn(code, execution_timeout=config.get('execution_timeout_seconds', 10))
        trajectory = attempt_trajectory(attempt)
        report = grader.evaluate(trajectory, task['initial_state'], attempt['final_state'],
                                 include_final_reply=True)
        record.update(trajectory=trajectory, grade_report=report.to_dict())
        if report.error:
            raise ValueError(report.error)
        requirements = [{'requirement': c['description'], 'check_id': c['id'], 'kind': kind,
                         'met': c['passed'], 'evidence': c['evidence']}
                        for kind, checks in (('constraint', report.constraints), ('subgoal', report.subgoals))
                        for c in checks]
        verdict = {'success': report.success, 'reason': 'Generated grade_fcn evaluated actual trajectory and states.',
                   'requirements': requirements, 'task_issues': []}
        if attempt['termination_reason'] != 'assistant_final':
            verdict.update(success=False, runtime_failure=attempt['termination_reason'],
                           judge_success_before_runtime_rule=report.success)
        record.update(status='complete', verdict=verdict)
    except Exception as exc:
        record.update(status='error', error=f'{type(exc).__name__}: {exc}')
    finally:
        record.update(finished_at=now(), elapsed_seconds=round(time.monotonic() - started, 3))
        write(path, record)
        emit('finish', record=record)
    return record

"""Model-independent interaction loop with durable partial evidence."""
import asyncio
import copy
import time

from .common import _truncate, turn_action, TOOL_PARSE_ERROR
from .backends import backend, BudgetExhausted
from .session import Session
from ..core.storage import now, write

INFRA_FAILURES = {'api_error', 'environment_error', 'runtime_error', 'interrupted'}


async def rollout(task, model, runtime, manager, sample_index, path, model_backend=None, on_event=None):
    def emit(event, **data):
        if on_event:
            on_event(event, **data)
    started = time.monotonic()
    emit('start')
    session = Session(manager, task)
    result = {'task_id': task['id'], 'solver': model['name'], 'sample_index': sample_index,
              'session_id': session.id, 'status': 'running', 'started_at': now(),
              'requested_model': model['model'], 'steps': [], 'final_reply': '',
              'final_state': copy.deepcopy(task['initial_state']), 'termination_reason': None,
              'usage': {}, 'num_tool_calls': 0, 'num_rejected_calls': 0}
    if task.get('tool_protocol'):
        result['tool_protocol'] = task['tool_protocol']
    write(path, result)
    client = model_backend
    phase = "runtime_error"
    try:
        client = client or backend(model)
        client.on_retry = lambda **data: emit('request_retry', **data)
        client.start(task['messages'], task['tools'], runtime)
        result['token_accounting'] = client.accounting
        result['initial_messages'] = copy.deepcopy(client.messages)
        for turn in range(runtime['max_interaction_turns']):
            remaining = runtime['rollout_max_response_len'] - client.usage['completion_tokens']
            if remaining <= 0:
                result['termination_reason'] = 'generation_budget'
                break
            phase = "api_error"
            emit('waiting', turn=turn, remaining=remaining)
            response = await client.generate(remaining)
            phase = "runtime_error"
            step = {'turn': turn, 'raw_model_output': response['raw'],
                    'assistant_message': response['message'],
                    'tool_calls': [c.model_dump() for c in response['calls']],
                    'usage': response['usage'], 'actual_model': response['actual_model'],
                    'malformed': response['malformed'], 'tool_results': [], 'execution_events': []}
            if response.get('server_model_info'):
                result['server_model_info'] = response['server_model_info']
            result['steps'].append(step)
            emit('response', step=step)
            result['usage'] = copy.deepcopy(client.usage)
            write(path, result)
            if response['reason']:
                if response['calls']:
                    step['execution_skipped'] = response['reason']
                    emit('not_executed', reason=response['reason'])
                result['termination_reason'] = response['reason']
                break
            calls = response['calls']
            action = turn_action(calls, response['malformed'], turn, runtime['max_interaction_turns'],
                                 runtime['stop_on_malformed_tool_calls'])
            if action != 'continue':
                result['termination_reason'] = action
                if action == 'assistant_final':
                    result['final_reply'] = response['content'].split('</think>')[-1].strip()
                if calls:
                    step['execution_skipped'] = action
                    emit('not_executed', reason=action)
                break
            if response['malformed']:
                raw_results, events = [TOOL_PARSE_ERROR], []
            else:
                phase = 'environment_error'
                emit('executing')
                execution = asyncio.create_task(asyncio.to_thread(session.execute, calls))
                try:
                    raw_results, events = await asyncio.shield(execution)
                except asyncio.CancelledError:
                    # Finish the current tool batch before closing its clients.
                    await execution
                    raise
            step['execution_events'] = events
            result['num_tool_calls'] += len(calls) if task.get('tool_protocol') == 'hierarchical' else len(events)
            limit = runtime['max_tool_response_length']
            observations = [(_truncate(r, limit, runtime['truncate_side']) if limit else r) or '' for r in raw_results]
            step['tool_results'] = [{'name': calls[i].name if i < len(calls) else None,
                                     'raw': raw, 'visible': observations[i]}
                                    for i, raw in enumerate(raw_results)]
            emit('observation', step=step)
            result['num_rejected_calls'] += sum(r.startswith(('Error ', 'Unknown function', 'Invalid JSON')) for r in raw_results)
            result['final_state'] = session.state()
            write(path, result)
            if any('error' in event for event in events):
                result['termination_reason'] = 'environment_error'
                break
            phase = 'runtime_error'
            if client.observe(observations):
                result['termination_reason'] = 'context_budget'
                break
        result['status'] = 'complete' if result['termination_reason'] not in INFRA_FAILURES else 'error'
    except BudgetExhausted as exc:
        result.update(status='complete', termination_reason=str(exc))
    except (KeyboardInterrupt, asyncio.CancelledError):
        result.update(status='interrupted', termination_reason='interrupted')
        raise
    except Exception as exc:
        if client and getattr(client, 'last_response', None) is not None:
            if not result['steps'] or client.last_response != result['steps'][-1]['raw_model_output']:
                result['incomplete_model_output'] = client.last_response
        result.update(status='error', termination_reason=phase,
                      error=f'{type(exc).__name__}: {exc}')
    finally:
        result['final_state'], cleanup_errors = session.close()
        if cleanup_errors:
            result.update(status='error', termination_reason='environment_error', cleanup_errors=cleanup_errors)
        if client:
            result['usage'] = copy.deepcopy(client.usage)
            if hasattr(client, 'reasoning_usage'):
                result['reasoning_usage'] = copy.deepcopy(client.reasoning_usage)
            result['request_retries'] = copy.deepcopy(client.retry_events)
            result['messages'] = copy.deepcopy(client.messages)
            try:
                await client.close()
            except Exception as exc:
                result['client_cleanup_error'] = f'{type(exc).__name__}: {exc}'
        result['elapsed_seconds'] = round(time.monotonic() - started, 3)
        result['finished_at'] = now()
        write(path, result)
        emit('finish', record=result)
    return result

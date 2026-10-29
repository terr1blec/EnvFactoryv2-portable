"""Judge saved rollouts independently; state inspection cannot mutate environments."""
import copy
import json
import time

from ..runtime.backends import APIBackend
from .prompts import JUDGE_PROMPT
from ..core.storage import now, write, read, archive

INSPECT = {'type': 'function', 'function': {'name': 'inspect_state',
    'description': 'Read a branch of the frozen initial, candidate final, or available reference state. No business actions.',
    'parameters': {'type': 'object', 'properties': {
        'state': {'type': 'string', 'enum': ['initial', 'final', 'reference']},
        'path': {'type': 'array', 'items': {'anyOf': [{'type': 'string'}, {'type': 'integer'}]}},
        'offset': {'type': 'integer'}, 'limit': {'type': 'integer'}}, 'required': ['state', 'path']}}}


def observation_evidence(observation):
    """Lossless transport deduplication; stored rollout evidence stays unchanged."""
    result = dict(observation)
    if 'raw' in result and result.get('visible') == result['raw']:
        result.pop('visible')
        result['visible_equals_raw'] = True
    return result


def inspect_state(task, attempt, args, reference_state=None):
    states = {'initial': task['initial_state'], 'final': attempt['final_state']}
    if reference_state is not None:
        states['reference'] = reference_state
    if args['state'] not in states:
        raise ValueError('Requested state is unavailable')
    value = states[args['state']]
    path = args['path']
    if not isinstance(path, list):
        raise ValueError('path must be a list')
    for part in path:
        try:
            value = value[part]
        except KeyError as exc:
            raise ValueError(f'Unknown key {part!r}; available keys: {list(value)}') from exc
    if not path:
        return {'environment_names': list(value)}
    offset = max(0, int(args.get('offset', 0)))
    limit = min(20000, max(1, int(args.get('limit', 12000))))
    text = json.dumps(value, ensure_ascii=False)
    return {'json_text': text[offset:offset + limit], 'total_characters': len(text),
            'offset': offset, 'has_more': offset + limit < len(text)}


def validate_verdict(value):
    if not isinstance(value, dict) or type(value.get('success')) is not bool:
        raise ValueError('Judge must return a boolean success')
    if not isinstance(value.get('reason'), str) or not value['reason'].strip():
        raise ValueError('Judge must give evidence')
    if not isinstance(value.get('requirements'), list) or not value['requirements']:
        raise ValueError('Judge must evaluate public requirements')
    for item in value['requirements']:
        if type(item.get('met')) is not bool or not item.get('requirement') or not item.get('evidence'):
            raise ValueError('Invalid requirement verdict')
    if not isinstance(value.get('task_issues'), list):
        raise ValueError('Judge must explicitly report task_issues')
    for item in value['task_issues']:
        if not isinstance(item, dict) or not item.get('issue') or not item.get('evidence'):
            raise ValueError('Task issues require concrete evidence')
    if value['success'] and (value['task_issues'] or any(not r['met'] for r in value['requirements'])):
        raise ValueError('Inconsistent success verdict')
    return value


def parse_verdict(content, termination_reason):
    # Parse complete top-level JSON objects, ignoring prose and unrelated objects such as receipts: {}.
    decoder, candidates, offset = json.JSONDecoder(), [], 0
    while offset < len(content):
        start = content.find('{', offset)
        if start < 0:
            break
        try:
            value, end = decoder.raw_decode(content, start)
        except ValueError:
            offset = start + 1
            continue
        if isinstance(value, dict) and 'success' in value:
            candidates.append(value)
        offset = end
    if len(candidates) != 1:
        raise ValueError('Judge must return one unambiguous complete verdict object')
    verdict = validate_verdict(candidates[0])
    if termination_reason != 'assistant_final':
        verdict['judge_success_before_runtime_rule'] = verdict['success']
        verdict['success'] = False
        verdict['runtime_failure'] = termination_reason
    return verdict


def reparse_errors(run_dir, judge_id):
    """Repair only output-format failures from saved responses; never call a model."""
    repaired = 0
    for path in sorted((run_dir / 'judgments' / judge_id).glob('task*.json')):
        record = read(path)
        if record.get('status') != 'error' or not record.get('steps'):
            continue
        attempt = read(run_dir / 'attempts' / path.name)
        if record.get('attempt_session_id') != attempt['session_id']:
            continue
        choice = record['steps'][-1]['raw_model_output']['choices'][0]
        if choice.get('finish_reason') != 'stop' or choice['message'].get('tool_calls'):
            continue
        # Do not reinterpret timeouts, exhausted budgets or context-limit failures.
        if not record.get('error', '').startswith(('JSONDecodeError:', 'ValueError: Judge must', 'ValueError: Invalid requirement')):
            continue
        try:
            verdict = parse_verdict(choice['message'].get('content', ''), attempt['termination_reason'])
        except ValueError:
            continue
        archive(path)
        record.update(status='complete', verdict=verdict, reparsed_at=now(),
                      original_error=record.pop('error'),
                      actual_model=record['steps'][-1]['raw_model_output'].get('model'))
        write(path, record)
        repaired += 1
    return repaired


async def judge(task, attempt, config, path, on_event=None, private=None):
    def emit(event, **data):
        if on_event:
            on_event(event, **data)
    emit('start')
    started = time.monotonic()
    record = {'task_id': task['id'], 'solver': attempt['solver'], 'sample_index': attempt['sample_index'],
              'attempt_session_id': attempt['session_id'], 'started_at': now(), 'status': 'running',
              'requested_model': config['model'], 'steps': [], 'usage': {'prompt_tokens': 0, 'completion_tokens': 0}}
    write(path, record)
    client = None
    try:
        client = APIBackend(config)
        client.on_retry = lambda **data: emit('request_retry', **data)
        private = private or {}
        reference_state = (private.get('training_metadata', {}).get('final_state')
                           or (private.get('reference') or {}).get('final_state'))
        if isinstance(reference_state, str):
            reference_state = json.loads(reference_state)
        states = {'initial': task['initial_state'], 'final': attempt['final_state']}
        if reference_state:
            states['reference'] = reference_state
        catalog = {name: {env: {k: {'type': type(v).__name__, **({'count': len(v)} if isinstance(v, (list, dict)) else {})}
                                    for k, v in state.items()} for env, state in mapping.items()}
                   for name, mapping in states.items()}
        evidence = {'current_query': task.get('query', task['messages'][-1]['content']),
                    'observation_encoding': 'visible_equals_raw=true means the solver saw the entire raw result. Otherwise visible and raw are both supplied. No evidence is omitted.',
                    'public_messages': task['messages'], 'state_catalog': catalog, 'tools': task['tools'],
                    'steps': [{'turn': s['turn'], 'tool_calls': s['tool_calls'],
                               'assistant_content': s['assistant_message'].get('content'),
                               'tool_results': [observation_evidence(o) for o in s['tool_results']],
                               'execution_errors': [e for e in s['execution_events'] if 'error' in e],
                               'execution_skipped': s.get('execution_skipped')}
                              for s in attempt['steps']],
                    'final_reply': attempt['final_reply'], 'termination_reason': attempt['termination_reason'],
                    'state_environments': list(task['initial_state'])}
        messages = [{'role': 'system', 'content': config.get('prompt', JUDGE_PROMPT)},
                    {'role': 'user', 'content': json.dumps(evidence, ensure_ascii=False, separators=(',', ':'))}]
        record['input_messages'] = copy.deepcopy(messages)
        for turn in range(config.get('max_turns', 8)):
            remaining = config.get('max_total_tokens', 16384) - record['usage']['completion_tokens']
            if remaining <= 0:
                raise ValueError('Judge cumulative generation budget exhausted')
            emit('waiting', turn=turn, remaining=remaining)
            last_turn = turn == config.get('max_turns', 8) - 1
            generation = copy.deepcopy(config.get('generation', {}))
            if last_turn:
                messages.append({'role': 'user', 'content': 'Verification budget ends now. Return the final verdict JSON using the evidence already available; do not request more tools.'})
                generation['tool_choice'] = 'none'
            raw = await client.request(messages, [INSPECT], min(config.get('max_tokens', 8192), remaining), generation=generation)
            choice = raw['choices'][0]
            message = choice['message']
            emit('response', step={'turn': turn, 'assistant_message': message,
                 'actual_model': raw.get('model'), 'usage': raw.get('usage', {}),
                 'tool_calls': [{'name': c['function']['name'], 'arguments': c['function']['arguments']}
                                for c in message.get('tool_calls', [])]})
            step = {'raw_model_output': raw, 'inspections': []}
            record['steps'].append(step)
            for key in record['usage']:
                record['usage'][key] += (raw.get('usage') or {}).get(key, 0)
            write(path, record)
            if choice['finish_reason'] == 'length':
                raise ValueError('Judge response truncated')
            if choice['finish_reason'] not in ('stop', 'tool_calls'):
                raise ValueError(f'Judge API did not complete: {choice["finish_reason"]}')
            if (raw.get('usage') or {}).get('prompt_tokens', 0) > config.get('max_context_tokens', 131072):
                raise ValueError('Judge context budget exceeded')
            messages.append({k: v for k, v in message.items()
                             if k in ('role', 'content', 'reasoning_content', 'reasoning_summary', 'response_id', 'tool_calls')})
            if not message.get('tool_calls'):
                verdict = parse_verdict(message.get('content') or '', attempt['termination_reason'])
                record.update(status='complete', verdict=verdict, actual_model=raw.get('model'))
                break
            for call in message['tool_calls']:
                try:
                    if call['function']['name'] != 'inspect_state':
                        raise ValueError('Only inspect_state is available')
                    result = inspect_state(task, attempt, json.loads(call['function']['arguments']), reference_state)
                except (KeyError, IndexError, TypeError, ValueError) as exc:
                    result = {'error': str(exc)}
                step['inspections'].append({'call': call, 'result': result})
                emit('inspection', inspection=step['inspections'][-1])
                messages.append({'role': 'tool', 'tool_call_id': call['id'], 'content': json.dumps(result, ensure_ascii=False)})
            write(path, record)
        if record['status'] != 'complete':
            raise ValueError('Judge turn budget exhausted without verdict')
    except Exception as exc:
        record.update(status='error', error=f'{type(exc).__name__}: {exc}')
    finally:
        if client:
            record['request_retries'] = client.retry_events
            if hasattr(client, 'reasoning_usage'):
                record['reasoning_usage'] = copy.deepcopy(client.reasoning_usage)
            await client.close()
        record['finished_at'] = now()
        record['elapsed_seconds'] = round(time.monotonic() - started, 3)
        write(path, record)
        emit('finish', record=record)
    return record

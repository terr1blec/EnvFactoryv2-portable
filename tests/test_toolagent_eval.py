"""ToolAgent evaluation regressions: isolation, public inputs, budgets, resume and denominators."""
import copy
import hashlib
import json
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.eval.toolagent.runtime.backends import api_messages, APIBackend, SGLangBackend
from src.eval.toolagent.core.config import ROOT, CONFIG_DIR, OUTPUT_DIR, load
from src.eval.toolagent.evaluation.judge import inspect_state, validate_verdict, parse_verdict, reparse_errors
from src.eval.toolagent.evaluation.metrics import pass_at_k, summarize
from src.eval.toolagent.runtime.rollout import rollout
from src.eval.toolagent.run import run_rollouts, replay, prepare, main
from src.eval.toolagent.runtime.session import Session
from src.eval.toolagent.runtime.manager import EvaluationToolManager
from src.eval.toolagent.core.storage import read, write, evidence_dir
from src.eval.toolagent.core.tasks import load_tasks
from rich.console import Console
from src.eval.toolagent.ui.terminal import Terminal
from src.eval.toolagent.runtime.common import _trajectory_to_messages, parse_turn, turn_action
from src.tools.tool_parser import ToolCall, get_tool_parser


class Manager:
    def __init__(self):
        self.clients = {}
    def resolve_server(self, name):
        return 'Test'
    def get_or_create_client(self, cid, state):
        self.clients[cid] = state
    def get_config(self, cid):
        return self.clients[cid]
    def call_tool(self, cid, name, arguments, **kwargs):
        if arguments.get('crash'):
            raise RuntimeError('broken environment')
        self.clients[cid]['value'] += arguments.get('amount', 1)
        return 'x' * 2048
    def close_client(self, cid):
        return self.clients.pop(cid)
    def shutdown(self):
        assert not self.clients


def task():
    return {'id': 'task-0000', 'envs': ['Test'], 'initial_state': {'Test': {'value': 0}, 'Unused': {'value': 3}},
            'messages': [{'role': 'user', 'content': 'Add one'}],
            'tools': [{'type': 'function', 'function': {'name': 'test_add'}}]}


class FakeBackend:
    accounting = 'test'
    def __init__(self, outputs):
        self.outputs = iter(outputs)
        self.usage = {'prompt_tokens': 0, 'completion_tokens': 0}
        self.retry_events = []
        self.closed = False
    def start(self, messages, tools, runtime):
        self.messages = copy.deepcopy(messages)
    async def generate(self, remaining):
        calls, content, malformed, reason = next(self.outputs)
        self.usage['completion_tokens'] += 1
        message = {'role': 'assistant', 'content': content}
        self.messages.append(message)
        return {'raw': message, 'message': message, 'usage': {'completion_tokens': 1},
                'actual_model': 'fake', 'calls': calls, 'content': content, 'malformed': malformed, 'reason': reason}
    def observe(self, observations):
        self.messages.extend({'role': 'tool', 'content': x} for x in observations)
        return False
    async def close(self):
        self.closed = True


class ToolAgentEvalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        (ROOT / 'tmp').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'tmp')
        self.directory = Path(self.temp.name)
        self.runtime = {'max_interaction_turns': 4, 'max_tool_response_length': 1024,
                        'truncate_side': 'middle', 'stop_on_malformed_tool_calls': True,
                        'rollout_max_context_len': 40960, 'rollout_max_response_len': 16}
        self.model = {'name': 'fake', 'model': 'fake', 'n_samples': 3, 'concurrency': 2}
    def tearDown(self):
        self.temp.cleanup()

    def test_environment_crashes_are_local_to_eval_execution(self):
        def broken():
            raise RuntimeError('broken')
        manager = EvaluationToolManager.__new__(EvaluationToolManager)
        manager._clients = {'client': {'tools': {'add': broken}}}
        self.assertEqual(manager.call_tool('client', 'test_add', {}), 'Error calling test_add: broken')
        with self.assertRaisesRegex(RuntimeError, 'broken'):
            manager.call_tool('client', 'test_add', {}, raise_execution_errors=True)
        manager._clients.clear()

    def test_eval_does_not_read_training_config(self):
        original_read = Path.read_text

        def read_without_training(path, *args, **kwargs):
            if path == ROOT / 'configs/slime/slime_config.yaml':
                raise AssertionError('ToolAgent Evaluation read the training config')
            return original_read(path, *args, **kwargs)

        with patch.dict('os.environ', {'DEEPSEEK_OFFICIAL_BASE_URL': 'https://example.invalid',
                                    'DEEPSEEK_OFFICIAL_API_KEY': 'test'}):
            with patch.object(Path, 'read_text', read_without_training):
                load(CONFIG_DIR / 'rl_api.yaml', input_path='/tmp/example.jsonl')

    def test_independence_replay_and_uncalled_states(self):
        source = task()
        original = copy.deepcopy(source)
        manager = Manager()
        a, b = Session(manager, source), Session(manager, source)
        call = ToolCall(name='test_add', arguments='{"amount":2}')
        observed_a = a.execute([call])
        self.assertEqual(b.state(), source['initial_state'])
        self.assertEqual(source, original)
        observed_b = b.execute([call])
        self.assertEqual(observed_a, observed_b)
        self.assertEqual(a.state(), b.state())
        state, errors = a.close()
        b.close()
        self.assertEqual(state['Unused'], {'value': 3})
        self.assertFalse(errors)
        self.assertFalse(manager.clients)

    async def test_raw_and_visible_evidence_and_cleanup(self):
        client = FakeBackend([([ToolCall(name='test_add', arguments='{}')], '', False, None),
                              ([], 'done', False, None)])
        manager = Manager()
        result = await rollout(task(), self.model, self.runtime, manager, 0, self.directory / 'r.json', client)
        self.assertEqual(result['termination_reason'], 'assistant_final')
        observation = result['steps'][0]['tool_results'][0]
        self.assertEqual(len(observation['raw']), 2048)
        self.assertEqual(observation['visible'], 'x' * 512 + '...(truncated)...' + 'x' * 512)
        self.assertEqual(result['final_state']['Test']['value'], 1)
        self.assertFalse(manager.clients)
        self.assertTrue(client.closed)

    async def test_full_observations_do_not_truncate(self):
        client = FakeBackend([([ToolCall(name='test_add', arguments='{}')], '', False, None),
                              ([], 'done', False, None)])
        result = await rollout(task(), self.model, dict(self.runtime, max_tool_response_length=0),
                               Manager(), 0, self.directory / 'full.json', client)
        observation = result['steps'][0]['tool_results'][0]
        self.assertEqual(len(observation['visible']), 2048)
        self.assertEqual(observation['visible'], observation['raw'])
        self.assertEqual(result['termination_reason'], 'assistant_final')

    async def test_api_response_cap_is_distinct_from_rollout_budget(self):
        from unittest.mock import AsyncMock
        with patch.dict('os.environ', {'TEST_ENVEVAL_KEY': 'fake'}):
            client = APIBackend({'endpoint': 'http://mock/v1', 'api_key_env': 'TEST_ENVEVAL_KEY',
                                 'generation': {'max_tokens': 100}})
        try:
            client.start(task()['messages'], task()['tools'], dict(self.runtime, rollout_max_response_len=1000))
            client.request = AsyncMock(return_value={'model': 'mock', 'choices': [
                {'message': {'role': 'assistant', 'content': 'unfinished'}, 'finish_reason': 'length'}],
                'usage': {'prompt_tokens': 10, 'completion_tokens': 100}})
            result = await client.generate(1000)
            self.assertEqual(result['reason'], 'response_truncated')
            self.assertEqual(client.request.call_args.args[2], 100)
            client.usage['completion_tokens'] = 900
            result = await client.generate(100)
            self.assertEqual(result['reason'], 'generation_budget')
        finally:
            await client.close()

    async def test_format_budget_and_environment_errors(self):
        for outputs, turns, reason, status in [
            ([( [], '<tool_call>', True, None)], 4, 'malformed_tool_calls', 'complete'),
            ([([ToolCall(name='test_add', arguments='{}')], '', False, None)], 1, 'max_turns', 'complete'),
            ([([], '', False, 'generation_budget')], 4, 'generation_budget', 'complete'),
            ([([ToolCall(name='test_add', arguments='{"crash":true}')], '', False, None)], 4, 'environment_error', 'error')]:
            manager = Manager()
            result = await rollout(task(), self.model, {**self.runtime, 'max_interaction_turns': turns},
                                   manager, 0, self.directory / 'r.json', FakeBackend(outputs))
            self.assertEqual(result['termination_reason'], reason)
            self.assertEqual(result['status'], status)
            self.assertFalse(manager.clients)
        self.assertEqual(result['final_state']['Test']['value'], 0)

    async def test_exception_keeps_partial_state(self):
        result = await rollout(task(), self.model, self.runtime, Manager(), 0, self.directory / 'r.json',
                               FakeBackend([([ToolCall(name='test_add', arguments='{}')], '', False, None)]))
        self.assertEqual(result['status'], 'error')
        self.assertEqual(read(self.directory / 'r.json')['final_state']['Test']['value'], 1)

    async def test_tool_error_returns_to_solver_without_infrastructure_retry(self):
        def broken(**arguments):
            raise KeyError('debtor_id')
        executor = EvaluationToolManager.__new__(EvaluationToolManager)
        executor._clients = {'client': {'tools': {'add': broken}}}
        manager = Manager()
        manager.call_tool = lambda cid, name, arguments, **kwargs: executor.call_tool(
            'client', name, arguments, **kwargs)
        client = FakeBackend([
            ([ToolCall(name='test_add', arguments='{}')], '', False, None),
            ([], 'Could not use the debtor filter.', False, None),
        ])
        try:
            result = await rollout(task(), self.model, self.runtime, manager, 0,
                                   self.directory / 'tool_error.json', client)
            self.assertEqual(result['status'], 'complete')
            self.assertEqual(result['termination_reason'], 'assistant_final')
            self.assertEqual(result['num_rejected_calls'], 1)
            self.assertIn("Error calling test_add: 'debtor_id'", client.messages[2]['content'])
            self.assertEqual(result['final_state']['Test']['value'], 0)
            from src.eval.toolagent.evaluation.grade import attempt_trajectory
            self.assertEqual(attempt_trajectory(result)[0]['result'], "Error calling test_add: 'debtor_id'")
        finally:
            executor._clients.clear()

    def test_no_grade_gate_or_private_leak_and_frozen_history(self):
        first = {'query': 'first', 'covered': ['p'], 'grade_status': 'failed',
                 'reference': {'trajectory': [{'role': 'user', 'content': 'first'}, {'role': 'assistant', 'content': 'prior answer'}]}}
        second = {'query': 'second', 'covered': ['p'], 'grade_status': 'failed',
                  'design_note': 'PRIVATE', 'reference': {'trajectory': [{'role': 'assistant', 'content': 'SECRET_ANSWER'}]}}
        turns = [{'init_state': {'Test': {'value': i}}, 'tasks': [t], 'best_task': t} for i, t in enumerate([first, second])]
        p = self.directory / 'input.json'
        write(p, {'environment_config_path': 'registry.json', 'scenarios': [{'phases': [{'id': 'p', 'envs': ['Test']}], 'turns': turns}]})
        result = load_tasks([{'checkpoint': str(p), 'turn': 1}])[0]
        public = json.dumps(result['messages'])
        self.assertNotIn('PRIVATE', public)
        self.assertNotIn('SECRET_ANSWER', public)
        self.assertIn('prior answer', public)
        self.assertEqual(result['initial_state']['Test']['value'], 1)

    def test_query_json_uses_committed_openings_without_grade_function(self):
        first = {'query': 'first', 'covered': ['p'], 'validity_status': 'valid',
                 'construction': {'difficulty': {'level': 'medium', 'reason': 'lookup'}},
                 'reference': {'trajectory': [{'role': 'assistant', 'content': 'prior answer'}]}}
        second = {'query': 'second', 'covered': ['p'], 'validity_status': 'valid',
                  'construction': {'difficulty': {'level': 'high', 'reason': 'several conditions'}},
                  'reference': {'trajectory': [{'role': 'assistant', 'content': 'current answer'}]}}
        turns = [{'init_state': {'Test': {'value': i}}, 'best_task': value}
                 for i, value in enumerate((first, second))]
        source = self.directory / 'query.json'
        write(source, {'environment_config_path': 'registry.json', 'scenarios': [
            {'phases': [{'id': 'p', 'envs': ['Test']}], 'turns': turns}],
            'current_turn': {'init_state': {'Test': {'value': 2}}, 'tasks': [
                {'query': 'unfinished', 'covered': ['p']}]}})
        selected = load_tasks([{'checkpoint': str(source), 'committed_only': True}])
        self.assertEqual([item['query'] for item in selected], ['first', 'second'])
        self.assertIn('prior answer', json.dumps(selected[1]['messages']))
        self.assertNotIn('current answer', json.dumps(selected[1]['messages']))
        self.assertEqual(selected[1]['private']['construction_difficulty']['level'], 'high')
        self.assertNotIn('grade_fcn', selected[1]['private'])
        config = CONFIG_DIR / 'query_json.yaml'
        with patch.dict('os.environ', {'EVAL_QUERY_JSON': '', 'DEEPSEEK_OFFICIAL_BASE_URL': 'https://example.invalid'}):
            cfg = load(config, query_json_path=source, samples=1)
            self.assertEqual(cfg['judge_modes'], ['llm'])
            self.assertEqual(cfg['tasks'], [{'checkpoint': str(source), 'committed_only': True}])
            with self.assertRaisesRegex(ValueError, 'qualified grade_fcn'):
                prepare(config, self.directory / 'invalid_grade', query_json_path=source, judge_modes=['grade'])

            def freeze(items, records):
                write(records / 'private.json', {item['id']: item.pop('private') for item in items})
                for item in items:
                    item['registry'], item['tools'] = {}, []
                write(records / 'tasks.json', items)
                return items

            with patch('src.eval.toolagent.run.freeze_tasks', side_effect=freeze):
                prepare(config, self.directory / 'query_run', query_json_path=source, samples=1)
        run = self.directory / 'query_run'
        self.assertEqual(read(run / 'details/manifest.json')['planned_attempts'], 2)
        self.assertEqual(read(run / 'details/private.json')['task-0001']['construction_difficulty']['reason'],
                         'several conditions')
        self.assertNotIn('construction_difficulty', read(run / 'details/tasks.json')[1])
        self.assertNotIn('summary_grade.md', (run / 'README.md').read_text())

    def test_native_history_ids_and_argument_shape(self):
        trajectory = [{'role': 'assistant', 'content': '', 'tools': [{'name': 'test_add', 'arguments': '{"amount":2}'}]},
                      {'role': 'tool', 'content': [{'name': 'test_add', 'result': 'ok'}]}]
        public = _trajectory_to_messages(trajectory)
        native = api_messages(public)
        self.assertIsInstance(public[0]['tool_calls'][0]['function']['arguments'], dict)
        self.assertEqual(native[0]['tool_calls'][0]['id'], native[1]['tool_call_id'])
        self.assertEqual(json.loads(native[0]['tool_calls'][0]['function']['arguments']), {'amount': 2})

    def test_judge_state_read_only_and_verdict_consistency(self):
        t = task(); attempt = {'final_state': copy.deepcopy(t['initial_state'])}
        previous = copy.deepcopy(attempt)
        value = inspect_state(t, attempt, {'state': 'final', 'path': ['Test']})
        self.assertEqual(json.loads(value['json_text']), {'value': 0})
        self.assertEqual(attempt, previous)
        with self.assertRaises(ValueError):
            validate_verdict({'success': True, 'reason': 'x', 'requirements': [{'requirement': 'x', 'met': False, 'evidence': 'y'}], 'task_issues': []})

    async def test_judge_receives_executed_evidence_once(self):
        from src.eval.toolagent.evaluation.judge import judge
        from unittest.mock import AsyncMock, MagicMock
        verdict = {'success': True, 'reason': 'value increased', 'requirements': [
            {'requirement': 'add one', 'met': True, 'evidence': 'test_add executed'}], 'task_issues': []}
        raw = {'model': 'fake', 'usage': {'prompt_tokens': 10, 'completion_tokens': 10},
               'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': json.dumps(verdict)}}]}
        client = MagicMock()
        client.request = AsyncMock(return_value=raw)
        client.close = AsyncMock()
        client.retry_events = []
        client.reasoning_usage = {'reported_tokens': 0, 'reported_turns': 0, 'missing_turns': 1}
        attempt = {'solver': 'fake', 'sample_index': 0, 'session_id': 's', 'final_reply': 'done',
                   'final_state': task()['initial_state'], 'termination_reason': 'assistant_final',
                   'steps': [{'turn': 0, 'tool_calls': [{'name': 'test_add', 'arguments': '{}'}],
                              'assistant_message': {'content': '', 'reasoning_content': 'private deliberation'},
                              'execution_events': [{'raw_result': 'large result'}],
                              'tool_results': [{'raw': 'large result', 'visible': 'truncated'}]}]}
        with patch('src.eval.toolagent.evaluation.judge.APIBackend', return_value=client):
            result = await judge(task(), attempt, {'model': 'fake'}, self.directory / 'judge.json')
        self.assertEqual(result['status'], 'complete')
        prompt = result['input_messages'][-1]['content']
        self.assertEqual(prompt.count('large result'), 1)
        self.assertNotIn('private deliberation', prompt)
        self.assertEqual(json.loads(prompt)['current_query'], 'Add one')
        self.assertIn('state_catalog', json.loads(prompt))

    async def test_query_json_judge_can_inspect_saved_reference_state(self):
        from src.eval.toolagent.evaluation.judge import judge
        from unittest.mock import AsyncMock, MagicMock
        verdict = {'success': False, 'reason': 'unchanged', 'requirements': [
            {'requirement': 'add one', 'met': False, 'evidence': 'value unchanged'}], 'task_issues': []}
        responses = [
            {'model': 'fake', 'choices': [{'finish_reason': 'tool_calls', 'message': {
                'role': 'assistant', 'content': '', 'tool_calls': [{'id': 'inspect-1', 'type': 'function',
                'function': {'name': 'inspect_state', 'arguments': json.dumps({
                    'state': 'reference', 'path': ['Test', 'value']})}}]}}]},
            {'model': 'fake', 'choices': [{'finish_reason': 'stop', 'message': {
                'role': 'assistant', 'content': json.dumps(verdict)}}]},
        ]
        client = MagicMock()
        client.request = AsyncMock(side_effect=responses)
        client.close = AsyncMock()
        client.retry_events = []
        client.reasoning_usage = {'reported_tokens': 0, 'reported_turns': 0, 'missing_turns': 2}
        attempt = {'solver': 'fake', 'sample_index': 0, 'session_id': 's', 'final_reply': 'done',
                   'final_state': task()['initial_state'], 'termination_reason': 'assistant_final', 'steps': []}
        with patch('src.eval.toolagent.evaluation.judge.APIBackend', return_value=client):
            result = await judge(task(), attempt, {'model': 'fake'}, self.directory / 'query_judge.json',
                                 private={'reference': {'final_state': {'Test': {'value': 99}}}})
        self.assertEqual(result['status'], 'complete')
        self.assertEqual(result['steps'][0]['inspections'][0]['result']['json_text'], '99')

    def test_judge_prose_wrapped_json_and_offline_reparse(self):
        verdict = {'success': False, 'reason': 'missing action', 'requirements': [
            {'requirement': 'add one', 'met': False, 'evidence': 'value is zero'}], 'task_issues': []}
        content = 'I checked the evidence.\n\n' + json.dumps(verdict)
        self.assertEqual(parse_verdict(content, 'assistant_final'), verdict)
        name = 'task-0000__fake__000.json'
        write(self.directory / 'attempts' / name, {'session_id': 's', 'termination_reason': 'assistant_final'})
        path = self.directory / 'judgments/primary' / name
        write(path, {'status': 'error', 'attempt_session_id': 's', 'error': 'JSONDecodeError: prefix',
                     'steps': [{'raw_model_output': {'model': 'fake', 'choices': [
                         {'finish_reason': 'stop', 'message': {'content': content}}]}}]})
        self.assertEqual(reparse_errors(self.directory, 'primary'), 1)
        self.assertFalse(read(path)['verdict']['success'])
        self.assertTrue(list((path.parent / 'history' / path.stem).glob('*.json')))
        self.assertEqual(reparse_errors(self.directory, 'primary'), 0)

    def test_incomplete_denominator_and_passk(self):
        self.assertAlmostEqual(pass_at_k(8, 3, 1), 0.375)
        self.assertEqual(pass_at_k(8, 3, 8), 1)
        write(self.directory / 'manifest.json', {'config': {'solvers': [self.model], 'metrics': {'pass_k': [1, 3, 8]}}})
        write(self.directory / 'tasks.json', [task()])
        for sample in range(2):
            name = f'task-0000__fake__{sample:03d}.json'
            write(self.directory / 'attempts' / name, {'session_id': str(sample), 'status': 'complete', 'termination_reason': 'assistant_final'})
            write(self.directory / 'judgments' / 'primary' / name, {'attempt_session_id': str(sample), 'status': 'complete', 'verdict': {'success': True, 'task_issues': []}})
        report = summarize(self.directory)
        self.assertFalse(report['complete'])
        self.assertIsNone(report['groups'][0]['success_rate'])
        self.assertEqual(report['groups'][0]['planned'], 3)
        self.assertEqual(report['groups'][0]['pass_at_k'], {})
        self.assertIsNone(report['models']['fake']['success_rate'])

    def test_eight_attempts_report_three_of_eight_success_rate(self):
        write(self.directory / 'manifest.json', {'config': {'solvers': [dict(self.model, n_samples=8)]}})
        write(self.directory / 'tasks.json', [task()])
        write(self.directory / 'private.json', {'task-0000': {'construction_difficulty': {
            'level': 'high', 'reason': 'multiple conditions', 'source': 'QueryGen Forward Judge'}}})
        for sample in range(8):
            name = f'task-0000__fake__{sample:03d}.json'
            write(self.directory / 'attempts' / name, {'session_id': str(sample), 'status': 'complete', 'termination_reason': 'assistant_final'})
            write(self.directory / 'judgments/primary' / name, {'attempt_session_id': str(sample), 'status': 'complete',
                  'verdict': {'success': sample < 3, 'task_issues': []}})
        report = summarize(self.directory)
        self.assertEqual(report['groups'][0]['success_rate'], 3 / 8)
        self.assertEqual(report['groups'][0]['construction_difficulty']['level'], 'high')
        self.assertEqual(report['models']['fake']['success_rate'], 3 / 8)
        self.assertEqual(report['models']['fake']['pass_at_k']['8'], 1.0)
        output = io.StringIO()
        Terminal(console=Console(file=output, width=120)).summary(report, self.directory)
        for rendered in [output.getvalue(), (self.directory / 'summary_primary.md').read_text()]:
            self.assertIn('3/8', rendered)
            self.assertIn('37.5%', rendered)
            self.assertIn('high', rendered)
            self.assertIn('pass@8', rendered)
        self.assertIn('multiple conditions', (self.directory / 'summary_primary.md').read_text())
        (self.directory / 'judgments/primary/task-0000__fake__007.json').unlink()
        incomplete = summarize(self.directory)
        self.assertIsNone(incomplete['models']['fake']['pass_at_k']['8'])
        self.assertEqual(incomplete['groups'][0]['planned'], 8)

    def test_results_json_preserves_pending_samples_history_and_stale_grade(self):
        from src.eval.toolagent.core.results import export_results
        source = {**task(), 'query': 'Add one', 'source': {'rl_jsonl': 'train.jsonl', 'row': 0}}
        manifest = {'config': {'solvers': [dict(self.model, n_samples=8)], 'judge_modes': ['grade']},
                    'planned_attempts': 8}
        name = 'task-0000__fake__000.json'
        record = {'session_id': 'current', 'status': 'complete', 'final_reply': 'done',
                  'steps': [{'turn': 0, 'assistant_message': {'content': 'using a tool'},
                             'tool_calls': [{'name': 'test_add', 'arguments': '{"amount":1}'}],
                             'tool_results': [{'name': 'test_add', 'raw': '{"value":1}', 'visible': 'short'}]}]}
        write(self.directory / 'attempts' / name, record)
        write(self.directory / 'attempts/history' / name.removesuffix('.json') / '0000.json',
              {'status': 'error', 'error': 'request failed', 'steps': []})
        write(self.directory / 'judgments/grade' / name,
              {'status': 'complete', 'attempt_session_id': 'old', 'verdict': {'success': True}})
        result = export_results(self.directory, manifest, [source])
        samples = result['tasks'][0]['samples']
        self.assertEqual(len(samples), 8)
        self.assertEqual(samples[7]['status'], 'pending')
        self.assertEqual(samples[0]['previous_attempts'][0]['error'], 'request failed')
        self.assertFalse(samples[0]['judgments']['grade']['applies_to_current_attempt'])
        self.assertEqual(samples[0]['trajectory'][0]['tool_calls'][0]['arguments'], {'amount': 1})
        self.assertEqual(samples[0]['trajectory'][0]['tool_results'][0]['result'], {'value': 1})
        self.assertEqual(read(self.directory / 'results.json'), result)
        report = read(self.directory / 'report.json')
        self.assertEqual(report['format'], 'evalsystem-report')
        self.assertEqual(len(report['tasks'][0]['samples']), 8)
        self.assertEqual(report['tasks'][0]['samples'][7]['status'], 'pending')
        self.assertFalse(report['tasks'][0]['samples'][0]['judgments']['grade']['applies_to_current_attempt'])
        self.assertNotIn('initial_state', report['tasks'][0])
        self.assertNotIn('trajectory', report['tasks'][0]['samples'][0])

    def test_progress_saves_total_and_does_not_double_count_retries(self):
        display = Terminal('progress', console=Console(file=io.StringIO(), force_terminal=False))
        display.task_totals = {'task-0000': 2}
        label = 'task-0000__fake__000'
        with display.record_to(self.directory / 'console.log', 'run'):
            with display.progress('ROLLOUT', 2):
                display.emit('start', label)
                display.emit('finish', label, record={'status': 'error'})
                display.emit('retry', label)
                display.emit('start', label)
                display.emit('finish', label, record={'status': 'complete'})
                display.emit('skip', 'task-0000__fake__001', reason='saved')
                display.emit('skip', 'task-0000__fake__001', reason='saved')
        saved = read(self.directory / 'progress.json')
        self.assertEqual(saved['total'], 2)
        self.assertEqual(saved['processed'], 2)
        self.assertEqual(saved['counts']['complete'], 1)
        self.assertEqual(saved['counts']['error'], 0)
        self.assertIn('任务 1/1', saved['progress_bar'])

    async def test_sglang_length_reports_the_limit_that_was_reached(self):
        class Response:
            def __init__(self, count):
                self.count = count
            def raise_for_status(self):
                pass
            def json(self):
                return {'text': 'done', 'meta_info': {'finish_reason': {'type': 'length'},
                        'output_token_logprobs': [[0.0, 100 + i, 'x'] for i in range(self.count)]}}
        class Http:
            async def post(self, url, json):
                return Response(json['sampling_params']['max_new_tokens'])
        for cap, remaining, context, expected in (
            (3, 100, 100, 'response_truncated'), (10, 100, 3, 'context_budget'),
            (10, 2, 100, 'generation_budget'), (10, 2, 3, 'generation_budget'),
        ):
            with self.subTest(reason=expected, context=context):
                client = object.__new__(SGLangBackend)
                client.config = {'endpoint': 'http://unused', 'generation': {'max_new_tokens': cap}}
                client.runtime = {'rollout_max_context_len': context, 'rollout_max_response_len': remaining,
                                  'stop_tokens': []}
                client.model_info = {'model_path': 'fake'}
                client.tokens, client.messages, client.tools = [1], [], []
                client.usage = {'prompt_tokens': 0, 'completion_tokens': 0}
                client.retry_events, client.client = [], Http()
                client.tokenizer, client.eos = object(), '</s>'
                client.parser = get_tool_parser('qwen3_coder')
                result = await client.generate(remaining)
                self.assertEqual(result['reason'], expected)

    def test_grade_reward_mean_is_separate_from_judge_success_rate(self):
        write(self.directory / 'manifest.json', {'config': {'solvers': [self.model]}})
        write(self.directory / 'tasks.json', [task()])
        for sample, reward in enumerate([1.0, 0.5, 0.0]):
            name = f'task-0000__fake__{sample:03d}.json'
            write(self.directory / 'attempts' / name, {'session_id': str(sample), 'status': 'complete',
                  'termination_reason': 'assistant_final'})
            write(self.directory / 'judgments/primary' / name, {'attempt_session_id': str(sample),
                  'status': 'complete', 'verdict': {'success': True, 'task_issues': []}})
            write(self.directory / 'judgments/grade' / name, {'attempt_session_id': str(sample),
                  'status': 'complete', 'verdict': {'success': reward == 1.0, 'task_issues': []},
                  'grade_report': {'reward': reward, 'error': ''}})
        report = summarize(self.directory)
        self.assertEqual(report['groups'][0]['success_rate'], 1.0)
        self.assertEqual(report['groups'][0]['mean_grade_reward'], 0.5)
        self.assertEqual(report['models']['fake']['mean_grade_reward'], 0.5)
        self.assertEqual(report['groups'][0]['valid_grade_rewards'], 3)
        grade = summarize(self.directory, 'grade')
        self.assertEqual(grade['groups'][0]['success_rate'], 1 / 3)
        self.assertEqual(grade['groups'][0]['mean_grade_reward'], 0.5)
        output = io.StringIO()
        Terminal(console=Console(file=output, width=150)).summary(report, self.directory)
        for rendered in [output.getvalue(), (self.directory / 'summary_primary.md').read_text()]:
            self.assertIn('Grade 平均 reward', rendered)
            self.assertIn('0.500', rendered)

    def test_incomplete_grade_rewards_do_not_shrink_denominator(self):
        write(self.directory / 'manifest.json', {'config': {'solvers': [self.model]}})
        write(self.directory / 'tasks.json', [task()])
        for sample in range(3):
            name = f'task-0000__fake__{sample:03d}.json'
            write(self.directory / 'attempts' / name, {'session_id': str(sample), 'status': 'complete',
                  'termination_reason': 'assistant_final'})
            write(self.directory / 'judgments/primary' / name, {'attempt_session_id': str(sample),
                  'status': 'complete', 'verdict': {'success': True, 'task_issues': []}})
        name = 'task-0000__fake__000.json'
        write(self.directory / 'judgments/grade' / name, {'attempt_session_id': '0', 'status': 'complete',
              'verdict': {'success': True, 'task_issues': []}, 'grade_report': {'reward': 1.0, 'error': ''}})
        name = 'task-0000__fake__001.json'
        for invalid in [{'attempt_session_id': 'old', 'status': 'complete'},
                        {'attempt_session_id': '1', 'status': 'error'}]:
            with self.subTest(invalid=invalid):
                write(self.directory / 'judgments/grade' / name, {**invalid,
                      'verdict': {'success': True, 'task_issues': []},
                      'grade_report': {'reward': 1.0, 'error': ''}})
                report = summarize(self.directory)
                self.assertEqual(report['groups'][0]['valid_grade_rewards'], 1)
                self.assertIsNone(report['groups'][0]['mean_grade_reward'])
                self.assertIsNone(report['models']['fake']['mean_grade_reward'])
                self.assertEqual(report['models']['fake']['success_rate'], 1.0)

    async def test_scheduler_counts_resume_and_retry_ceiling(self):
        manifest = {'config': {'solvers': [self.model], 'runtime': self.runtime, 'retries': {'attempts': 1}}}
        calls = []
        async def fake_rollout(t, m, runtime, manager, sample, path):
            calls.append(sample)
            result = {'status': 'error' if sample == 1 else 'complete', 'termination_reason': 'api_error' if sample == 1 else 'assistant_final'}
            write(path, result)
            return result
        with patch('src.eval.toolagent.run.make_manager', return_value=Manager()), patch('src.eval.toolagent.run.rollout', side_effect=fake_rollout):
            await run_rollouts(self.directory, manifest, [task()])
            await run_rollouts(self.directory, manifest, [task()])
        self.assertEqual(sorted(calls), [0, 1, 1, 2])
        self.assertTrue(list((self.directory / 'attempts/history/task-0000__fake__001').glob('*.json')))

    def test_reasoning_policy_is_per_tokenizer(self):
        from src.eval.toolagent.runtime.common import _strip_reasoning_in_history
        class Tokenizer:
            def __init__(self, keep):
                self.keep = keep
                self.probes = 0
            def apply_chat_template(self, messages, **kwargs):
                self.probes += 1
                return ''.join(m['content'] for m in messages) if self.keep else 'no reasoning'
        content = 'private reasoning</think>\nfinal reply'
        keep, strip = Tokenizer(True), Tokenizer(False)
        for _ in range(2):
            self.assertEqual(_strip_reasoning_in_history(keep, content), content)
            self.assertEqual(_strip_reasoning_in_history(strip, content), 'final reply')
        self.assertEqual((keep.probes, strip.probes), (1, 1))

    def test_tokenizer_suffix_fallback_is_per_tokenizer(self):
        from src.eval.toolagent.runtime.common import _render_new_messages
        class Tokenizer:
            def __init__(self, prefix, separator):
                self.prefix, self.separator = prefix, separator
            def apply_chat_template(self, messages, *, tools, tokenize, add_generation_prompt):
                return self.prefix + ''.join(
                    '<' + message['role'] + '>' + message['content'] + '~' + self.separator for message in messages
                ) + ('<assistant>' if add_generation_prompt else '')
        first, second = Tokenizer('FIRST', '\n'), Tokenizer('SECOND', '\n\n')
        observations = [{'role': 'tool', 'content': 'result'}]
        for _ in range(2):
            self.assertEqual(_render_new_messages(first, [], observations, [], '~'), '\n<tool>result~\n<assistant>')
            self.assertEqual(_render_new_messages(second, [], observations, [], '~'), '\n\n<tool>result~\n\n<assistant>')

    def test_role_delimited_suffix_without_eos(self):
        from src.eval.toolagent.runtime.common import _render_new_messages
        class Tokenizer:
            def apply_chat_template(self, messages, *, tools, tokenize, add_generation_prompt):
                return 'PREFIX literal <eos>' + ''.join(
                    '<' + message['role'] + '>' + message['content'] for message in messages
                ) + ('<assistant>' if add_generation_prompt else '')
        tokenizer = Tokenizer()
        observations = [{'role': 'tool', 'content': 'result'}]
        for content in ['reply', 'literal <eos> token']:
            messages = [{'role': 'user', 'content': 'question'}, {'role': 'assistant', 'content': content}]
            self.assertEqual(_render_new_messages(tokenizer, messages, observations, [], '<eos>'),
                             '<tool>result<assistant>')
        self.assertEqual(_render_new_messages(tokenizer, [], observations, [], '<eos>'),
                         '<tool>result<assistant>')

    def test_shared_parser_last_turn_policy(self):
        parser = get_tool_parser('qwen3_coder')
        calls, malformed = parse_turn(parser, '<tool_call><function=test_add><parameter=amount>2</parameter></function></tool_call>', [])
        self.assertFalse(malformed)
        self.assertEqual(json.loads(calls[0].arguments), {'amount': 2})
        self.assertEqual(turn_action(calls, False, 31, 32, True), 'max_turns')
        self.assertEqual(turn_action([], False, 31, 32, True), 'assistant_final')

    async def test_sglang_native_loop_without_model_download(self):
        import httpx
        encoded, generated_batches = [], []
        class Tokenizer:
            eos_token = '~'
            unk_token_id = -1
            def apply_chat_template(self, messages, tools=None, tokenize=False, add_generation_prompt=False):
                return ''.join('<' + m['role'] + '>' + (m.get('content') or '') + '~' for m in messages) + ('<assistant>' if add_generation_prompt else '')
            def __call__(self, text, **kwargs):
                encoded.append(text)
                return {'input_ids': list(text.encode())}
            def convert_tokens_to_ids(self, text):
                return 999
        requests = []
        def serve(request):
            if request.url.path == '/get_model_info':
                return httpx.Response(200, json={'model_path': '/existing/checkpoint'})
            payload = json.loads(request.content)
            requests.append(payload)
            text = '<think>raw reasoning</think>\n<tool_call><function=test_add><parameter=amount>2</parameter></function></tool_call>~' if len(requests) == 1 else 'done~'
            generated_batches.append([10000 + token for token in text.encode()])
            return httpx.Response(200, json={'text': text, 'meta_info': {'finish_reason': {'type': 'stop'},
                'output_token_logprobs': [[-0.1, 10000 + token, None] for token in text.encode()]}})
        model = {**self.model, 'backend': 'sglang', 'model': '/existing/checkpoint', 'endpoint': 'http://mock', 'generation': {}}
        client = SGLangBackend(model, tokenizer=Tokenizer())
        await client.client.aclose()
        client.client = httpx.AsyncClient(transport=httpx.MockTransport(serve))
        runtime = {**self.runtime, 'tool_format': 'qwen3_coder', 'stop_on_tool_call_end': True,
                   'rollout_max_response_len': 1000, 'max_tool_response_length': 0}
        result = await rollout(task(), model, runtime, Manager(), 0, self.directory / 'qwen.json', client)
        self.assertEqual(result['termination_reason'], 'assistant_final')
        self.assertEqual(result['final_state']['Test']['value'], 2)
        self.assertEqual(result['steps'][0]['actual_model'], '/existing/checkpoint')
        initial = list(encoded[0].encode())
        suffix = '<tool>' + 'x' * 2048 + '~<assistant>'
        self.assertEqual(encoded, [encoded[0], suffix])
        self.assertEqual(requests[1]['input_ids'], initial + generated_batches[0] + list(suffix.encode()))
        self.assertLess(requests[1]['sampling_params']['max_new_tokens'], requests[0]['sampling_params']['max_new_tokens'])
        self.assertTrue(requests[0]['sampling_params']['no_stop_trim'])
        self.assertFalse(requests[0]['sampling_params']['skip_special_tokens'])
        self.assertNotIn('stop_token_ids', requests[0]['sampling_params'])

    async def test_native_api_reasoning_roundtrip_and_usage(self):
        import httpx, os
        from openai import AsyncOpenAI
        requests = []
        def serve(request):
            payload = json.loads(request.content); requests.append(payload)
            message = {'role': 'assistant', 'content': '', 'reasoning_content': 'reasoning',
                       'tool_calls': [{'id': 'call_1', 'type': 'function', 'function': {'name': 'test_add', 'arguments': '{}'}}]} if len(requests) == 1 else {'role': 'assistant', 'content': 'done', 'reasoning_content': 'done thinking'}
            return httpx.Response(200, json={'id': 'mock', 'object': 'chat.completion', 'created': 1, 'model': 'actual-model',
                'choices': [{'index': 0, 'message': message, 'finish_reason': 'tool_calls' if len(requests) == 1 else 'stop'}],
                'usage': {'prompt_tokens': 10, 'completion_tokens': 2, 'total_tokens': 12}})
        model = {**self.model, 'model': 'openai/fake', 'backend': 'api', 'endpoint': 'http://mock/v1', 'api_key_env': 'TEST_ENVEVAL_KEY', 'tool_format': 'responses'}
        with patch.dict(os.environ, {'TEST_ENVEVAL_KEY': 'fake'}):
            client = APIBackend(model)
        await client.close()
        client.client = AsyncOpenAI(base_url='http://mock/v1', api_key='fake', http_client=httpx.AsyncClient(transport=httpx.MockTransport(serve)))
        result = await rollout(task(), model, self.runtime, Manager(), 0, self.directory / 'api.json', client)
        self.assertEqual(result['termination_reason'], 'assistant_final')
        self.assertEqual(result['usage']['completion_tokens'], 4)
        self.assertEqual([request['model'] for request in requests], ['fake', 'fake'])
        self.assertEqual(requests[1]['messages'][-2]['reasoning_content'], 'reasoning')
        self.assertEqual(requests[1]['messages'][-1]['tool_call_id'], 'call_1')
        self.assertEqual(requests[1]['max_tokens'], 14)

    async def responses_client(self, serve):
        import httpx, os
        from openai import AsyncOpenAI
        model = {**self.model, 'model': 'openai/fake', 'backend': 'api', 'api_mode': 'responses',
                 'endpoint': 'http://mock/v1', 'api_key_env': 'TEST_ENVEVAL_KEY',
                 'tool_format': 'responses',
                 'generation': {'max_tokens': 12, 'parallel_tool_calls': False,
                                'reasoning': {'effort': 'medium', 'summary': 'auto'}}}
        with patch.dict(os.environ, {'TEST_ENVEVAL_KEY': 'fake'}):
            client = APIBackend(model)
        await client.close()
        client.client = AsyncOpenAI(base_url='http://mock/v1', api_key='fake',
                                   max_retries=0,
                                   http_client=httpx.AsyncClient(transport=httpx.MockTransport(serve)))
        return model, client

    async def test_api_retry_delay_uses_gen_backoff_only_when_configured(self):
        import httpx
        from unittest.mock import AsyncMock
        for base_delay, expected in ((None, [1, 2]), (10, [10, 20])):
            with self.subTest(base_delay=base_delay):
                requests, events = [], []
                def serve(request):
                    requests.append(json.loads(request.content))
                    if len(requests) < 3:
                        return httpx.Response(503, json={'error': {'message': 'temporarily unavailable'}})
                    return httpx.Response(200, json={'id': 'retry_ok', 'object': 'response', 'created_at': 1,
                        'model': 'fake', 'status': 'completed', 'output': [],
                        'usage': {'input_tokens': 10, 'output_tokens': 2, 'total_tokens': 12}})
                model, client = await self.responses_client(serve)
                if base_delay is not None:
                    model['request_retry_delay_seconds'] = base_delay
                client.on_retry = lambda **event: events.append(event)
                try:
                    with patch('src.eval.toolagent.runtime.backends.asyncio.sleep', new_callable=AsyncMock) as sleep:
                        raw = await client.request(task()['messages'], [], 12)
                    self.assertEqual(raw['choices'][0]['finish_reason'], 'stop')
                    self.assertEqual([call.args[0] for call in sleep.await_args_list], expected)
                    self.assertEqual([event['delay'] for event in events], expected)
                    self.assertEqual([event['status'] for event in client.retry_events], [503, 503])
                    self.assertEqual(len(requests), 3)
                    self.assertTrue(all(request == requests[0] for request in requests))
                finally:
                    await client.close()

    async def test_responses_rollout_preserves_reasoning_phase_history_and_usage(self):
        import httpx
        requests, urls = [], []
        native = [
            {'type': 'reasoning', 'id': 'rs_1', 'summary': [{'type': 'summary_text', 'text': 'Inspect then act.'}],
             'encrypted_content': 'opaque-reasoning-state'},
            {'type': 'message', 'id': 'msg_1', 'role': 'assistant', 'phase': 'commentary', 'status': 'completed',
             'content': [{'type': 'output_text', 'text': 'Adding one.', 'annotations': []}]},
            {'type': 'function_call', 'id': 'fc_1', 'call_id': 'call_1', 'name': 'test_add',
             'arguments': '{}', 'status': 'completed'},
        ]
        def serve(request):
            urls.append(request.url.path)
            requests.append(json.loads(request.content))
            output = native if len(requests) == 1 else [
                {'type': 'message', 'id': 'msg_2', 'role': 'assistant', 'phase': 'final_answer',
                 'status': 'completed', 'content': [{'type': 'output_text', 'text': 'done', 'annotations': []}]}]
            return httpx.Response(200, json={'id': f'resp_{len(requests)}', 'object': 'response',
                'created_at': 1, 'model': 'actual-model', 'status': 'completed', 'output': output,
                'usage': {'input_tokens': 10, 'output_tokens': 2, 'total_tokens': 12,
                          'output_tokens_details': {'reasoning_tokens': 1}}})
        model, client = await self.responses_client(serve)
        public = task()
        public['messages'] = [
            {'role': 'system', 'content': 'Use tools.'}, {'role': 'user', 'content': 'Earlier task.'},
            {'role': 'assistant', 'content': 'Earlier call.', 'tool_calls': [
                {'type': 'function', 'function': {'name': 'test_add', 'arguments': {'amount': 2}}}]},
            {'role': 'tool', 'content': 'Earlier result.'}, {'role': 'user', 'content': 'Add one.'},
        ]
        result = await rollout(public, model, self.runtime, Manager(), 0, self.directory / 'responses.json', client)
        self.assertEqual(result['termination_reason'], 'assistant_final')
        self.assertEqual(result['final_state']['Test']['value'], 1)  # historical call is not executed
        self.assertEqual(result['usage']['completion_tokens'], 4)
        self.assertEqual(result['reasoning_usage'], {'reported_tokens': 2, 'reported_turns': 2, 'missing_turns': 0})
        self.assertEqual(urls, ['/v1/responses', '/v1/responses'])
        self.assertEqual(requests[0]['model'], 'fake')
        self.assertEqual(requests[0]['max_output_tokens'], 12)
        self.assertFalse(requests[0]['store'])
        self.assertFalse(requests[0]['parallel_tool_calls'])
        self.assertFalse(requests[0]['tools'][0]['strict'])
        self.assertEqual(requests[0]['reasoning'], {'effort': 'medium', 'summary': 'auto'})
        self.assertEqual(requests[0]['include'], ['reasoning.encrypted_content'])
        history = requests[0]['input']
        self.assertEqual(history[3]['type'], 'function_call')
        self.assertEqual(history[3]['arguments'], '{"amount": 2}')
        self.assertEqual(history[4]['call_id'], history[3]['call_id'])
        replayed = requests[1]['input'][len(history):-1]
        self.assertEqual(replayed, result['steps'][0]['raw_model_output']['responses_response']['output'])
        self.assertEqual(replayed[0]['encrypted_content'], 'opaque-reasoning-state')
        self.assertEqual(replayed[1]['phase'], 'commentary')
        self.assertEqual(requests[1]['input'][-1]['call_id'], 'call_1')
        self.assertEqual(result['steps'][0]['assistant_message']['reasoning_summary'], 'Inspect then act.')
        self.assertNotIn('reasoning_content', result['steps'][0]['assistant_message'])
        self.assertEqual(read(self.directory / 'responses.json')['reasoning_usage'], result['reasoning_usage'])

    async def test_responses_judge_replays_reasoning_and_tool_inspection(self):
        import httpx
        from src.eval.toolagent.evaluation.judge import judge
        requests = []
        verdict = {'success': True, 'reason': 'Value increased.', 'requirements': [
            {'requirement': 'Add one.', 'met': True, 'evidence': 'Final value is 1.'}], 'task_issues': []}
        def serve(request):
            requests.append(json.loads(request.content))
            output = [
                {'type': 'reasoning', 'id': 'rs_1', 'summary': [{'type': 'summary_text', 'text': 'Check final value.'}],
                 'encrypted_content': 'judge-opaque'},
                {'type': 'function_call', 'id': 'fc_1', 'call_id': 'inspect_1', 'name': 'inspect_state',
                 'arguments': '{"state":"final","path":["Test","value"]}', 'status': 'completed'},
            ] if len(requests) == 1 else [
                {'type': 'message', 'id': 'msg_2', 'role': 'assistant', 'status': 'completed',
                 'content': [{'type': 'output_text', 'text': json.dumps(verdict), 'annotations': []}]}]
            return httpx.Response(200, json={'id': f'judge_{len(requests)}', 'object': 'response',
                'created_at': 1, 'model': 'actual-model', 'status': 'completed', 'output': output,
                'usage': {'input_tokens': 10, 'output_tokens': 2, 'total_tokens': 12,
                          'output_tokens_details': {'reasoning_tokens': 1}}})
        model, client = await self.responses_client(serve)
        attempt = {'solver': 'fake', 'sample_index': 0, 'session_id': 's1', 'steps': [], 'final_reply': 'done',
                   'termination_reason': 'assistant_final', 'final_state': {'Test': {'value': 1}}}
        with patch('src.eval.toolagent.evaluation.judge.APIBackend', return_value=client):
            result = await judge(task(), attempt, {**model, 'max_turns': 2}, self.directory / 'judge-responses.json')
        self.assertEqual(result['status'], 'complete')
        self.assertTrue(result['verdict']['success'])
        self.assertEqual(result['reasoning_usage']['reported_tokens'], 2)
        self.assertEqual(requests[1]['input'][2]['encrypted_content'], 'judge-opaque')
        self.assertEqual(requests[1]['input'][4]['call_id'], 'inspect_1')
        self.assertEqual(requests[1]['tool_choice'], 'none')

    async def test_responses_truncated_calls_are_saved_but_not_executed(self):
        import httpx
        def serve(request):
            return httpx.Response(200, json={'id': 'incomplete_1', 'object': 'response', 'created_at': 1,
                'model': 'actual-model', 'status': 'incomplete', 'incomplete_details': {'reason': 'max_output_tokens'},
                'output': [{'type': 'function_call', 'id': 'fc_1', 'call_id': 'call_1', 'name': 'test_add',
                            'arguments': '{}', 'status': 'incomplete'}],
                'usage': {'input_tokens': 10, 'output_tokens': 2, 'total_tokens': 12}})
        model, client = await self.responses_client(serve)
        result = await rollout(task(), model, self.runtime, Manager(), 0, self.directory / 'incomplete.json', client)
        self.assertEqual(result['termination_reason'], 'response_truncated')
        self.assertEqual(result['num_tool_calls'], 0)
        self.assertEqual(result['final_state'], task()['initial_state'])
        self.assertEqual(result['reasoning_usage']['missing_turns'], 1)
        self.assertEqual(result['steps'][0]['raw_model_output']['responses_response']['status'], 'incomplete')

    async def test_failed_responses_judge_cannot_accept_partial_verdict(self):
        import httpx
        from src.eval.toolagent.evaluation.judge import judge
        verdict = {'success': True, 'reason': 'Done.', 'requirements': [
            {'requirement': 'Add one.', 'met': True, 'evidence': 'Value is 1.'}], 'task_issues': []}
        def serve(request):
            return httpx.Response(200, json={'id': 'failed_judge', 'object': 'response', 'created_at': 1,
                'model': 'actual-model', 'status': 'failed', 'output': [
                    {'type': 'message', 'id': 'msg_1', 'role': 'assistant', 'status': 'incomplete',
                     'content': [{'type': 'output_text', 'text': json.dumps(verdict), 'annotations': []}]}],
                'usage': {'input_tokens': 10, 'output_tokens': 2, 'total_tokens': 12}})
        model, client = await self.responses_client(serve)
        attempt = {'solver': 'fake', 'sample_index': 0, 'session_id': 's1', 'steps': [], 'final_reply': 'done',
                   'termination_reason': 'assistant_final', 'final_state': {'Test': {'value': 1}}}
        with patch('src.eval.toolagent.evaluation.judge.APIBackend', return_value=client):
            result = await judge(task(), attempt, model, self.directory / 'failed-judge.json')
        self.assertEqual(result['status'], 'error')
        self.assertNotIn('verdict', result)
        self.assertIn('Judge API did not complete', result['error'])

    def test_responses_summary_is_visible_in_log_without_encrypted_state(self):
        step = {'turn': 0, 'assistant_message': {'content': 'Reading state.', 'reasoning_summary': 'Check scope before acting.'},
                'tool_calls': [], 'raw_model_output': {'responses_response': {'encrypted_content': 'OPAQUE_SECRET_STATE'}}}
        for mode in ('normal', 'quiet'):
            with self.subTest(display=mode):
                output = io.StringIO()
                terminal = Terminal(mode, console=Console(file=output, width=100, force_terminal=False))
                log = self.directory / f'summary-{mode}.log'
                with terminal.record_to(log, 'run'):
                    terminal.task({**task(), 'query': 'Add one'})
                    terminal.emit('response', 'task-0000__fake__000', step=step)
                self.assertIn('Add one', log.read_text())
                self.assertIn('Reasoning summary', log.read_text())
                self.assertIn('Check scope before acting.', log.read_text())
                self.assertNotIn('OPAQUE_SECRET_STATE', log.read_text())
                if mode == 'quiet':
                    self.assertEqual(output.getvalue(), '')


    def test_rl_row_preserves_exact_public_input_and_private_separation(self):
        prompt = [{'role': 'system', 'content': 'saved training instruction'},
                  {'role': 'user', 'content': 'prior task'},
                  {'role': 'assistant', 'content': 'saved history', 'tool_calls': [
                      {'type': 'function', 'function': {'name': 'test_add', 'arguments': {'amount': 1}}}]},
                  {'role': 'tool', 'content': 'observation' * 300},
                  {'role': 'user', 'content': 'current task'}]
        row = {'id': 42, 'prompt': prompt, 'label': {'ground_truth': 'PRIVATE ANSWER'},
               'metadata': {'envs': ['Test'], 'initial_state': {'Test': {'value': 1}},
                            'environment_config_path': 'registry.json', 'grade_fcn': 'PRIVATE GRADER',
                            'final_state': {'Test': {'value': 99}}}}
        path = self.directory / 'train.jsonl'
        path.write_text(json.dumps(row) + '\n')
        selected = load_tasks([{'rl_jsonl': str(path)}])[0]
        self.assertEqual(selected['messages'], prompt)
        self.assertEqual(selected['initial_state'], row['metadata']['initial_state'])
        self.assertEqual(selected['source']['dataset_id'], 42)
        self.assertNotIn('PRIVATE', json.dumps({k: v for k, v in selected.items() if k != 'private'}))
        self.assertEqual(selected['private']['label'], row['label'])

    def test_rl_direct_snapshot_paths_freeze_without_registry(self):
        from src.eval.toolagent.core.tasks import freeze_tasks, make_manager

        source = ROOT / 'envs/tools/Clock.py'
        binding = {'path': str(source), 'sha256': hashlib.sha256(source.read_bytes()).hexdigest()}
        row = {'prompt': [{'role': 'user', 'content': 'What is the current time?'}],
               'metadata': {'envs': {'Clock': binding}, 'initial_state': {'Clock': {}}}}
        path = self.directory / 'snapshots.jsonl'
        path.write_text(json.dumps(row) + '\n')
        selected = load_tasks([{'rl_jsonl': str(path), 'environment_config': 'must-not-be-used.json'}])
        self.assertEqual(selected[0]['envs'], ['Clock'])
        run_dir = self.directory / 'frozen'
        frozen = freeze_tasks(selected, run_dir)
        self.assertEqual(frozen[0]['registry']['Clock']['sha256'], binding['sha256'])
        manager = make_manager(frozen[0], run_dir)
        try:
            self.assertEqual(manager.servers, ['Clock'])
            self.assertTrue(manager.tool_schemas)
        finally:
            manager.shutdown()

        row['metadata']['envs']['Clock']['sha256'] = '0' * 64
        path.write_text(json.dumps(row) + '\n')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            freeze_tasks(load_tasks([{'rl_jsonl': str(path)}]), self.directory / 'bad')

    def test_verl_json_strings_and_row_selection(self):
        row = {'prompt': json.dumps(task()['messages']), 'envs': '["Test"]',
               'extra_info': {'initial_state': json.dumps(task()['initial_state']),
                              'environment_config_path': 'registry.json'},
               'reward_model': {'ground_truth': 'PRIVATE'}}
        path = self.directory / 'train.jsonl'
        path.write_text(json.dumps(row) + '\n\n' + json.dumps(row) + '\n')
        selected = load_tasks([{'rl_jsonl': str(path), 'row': 1}])[0]
        self.assertEqual(selected['source']['row'], 1)
        self.assertEqual(selected['source']['line'], 3)
        self.assertEqual(selected['source']['format'], 'verl_rl')
        self.assertEqual(selected['messages'], task()['messages'])
        self.assertEqual(selected['initial_state'], task()['initial_state'])
        with self.assertRaises(ValueError):
            load_tasks([{'rl_jsonl': str(path), 'row': 2}])
        with self.assertRaises(ValueError):
            load_tasks([{'rl_jsonl': str(path)}, {'rl_jsonl': str(path), 'row': 0}])

    def test_snapshot_freezing_keeps_environments_with_the_same_filename_distinct(self):
        from src.eval.toolagent.core.tasks import freeze_tasks, make_manager

        bindings = {}
        for env in ('Clock', 'Author'):
            source = (ROOT / f'envs/tools/{env}.py').read_bytes()
            path = self.directory / env / 'tools.py'
            path.parent.mkdir()
            path.write_bytes(source)
            bindings[env] = {'path': str(path), 'sha256': hashlib.sha256(source).hexdigest().upper()}
        row = {'prompt': [{'role': 'user', 'content': 'Inspect the world.'}],
               'metadata': {'envs': bindings, 'initial_state': {'Clock': {}, 'Author': {}}}}
        path = self.directory / 'snapshots.jsonl'
        path.write_text(json.dumps(row) + '\n')
        run_dir = self.directory / 'frozen'
        frozen = freeze_tasks(load_tasks([{'rl_jsonl': str(path)}]), run_dir)[0]
        self.assertEqual(list(frozen['registry']), ['Author', 'Clock'])
        paths = [info['path'] for info in frozen['registry'].values()]
        self.assertEqual(len(set(paths)), 2)
        manager = make_manager(frozen, run_dir)
        try:
            self.assertEqual(set(manager.default_world('Clock')), {'current_time'})
            self.assertEqual(set(manager.default_world('Author')), {'unused'})
        finally:
            manager.shutdown()

    def test_failed_snapshot_manager_releases_previously_loaded_modules(self):
        import sys
        from src.eval.toolagent.core.tasks import make_manager

        valid = self.directory / 'Clock.py'
        valid.write_bytes((ROOT / 'envs/tools/Clock.py').read_bytes())
        invalid = self.directory / 'Invalid.py'
        invalid.write_text('NOT_AN_ENVIRONMENT = True\n')
        registry = {env: {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
                    for env, path in [('Clock', valid), ('Invalid', invalid)]}
        before = {name for name in sys.modules if name.startswith('agent_tools.')}
        with self.assertRaisesRegex(ValueError, 'Cannot load environment: Invalid'):
            make_manager({'registry': registry}, self.directory)
        self.assertEqual({name for name in sys.modules if name.startswith('agent_tools.')}, before)

    def test_rl_difficulty_preserves_probe_metadata_and_legacy_labels(self):
        row = {'prompt': task()['messages'], 'metadata': {
            'envs': ['Test'], 'initial_state': task()['initial_state'],
            'environment_config_path': 'registry.json', 'metrics': {'difficulty': 'high'},
            'difficulty': {'level': 'easy', 'source': 'solver_probe', 'probe_calls': 23,
                           'probe_failed_checks': 0, 'levers': ['history']}}}
        path = self.directory / 'difficulty.jsonl'
        path.write_text(json.dumps(row) + '\n')
        selected = load_tasks([{'rl_jsonl': str(path)}])[0]
        self.assertEqual(selected['private']['construction_difficulty'], row['metadata']['difficulty'])
        self.assertEqual(selected['messages'], row['prompt'])
        selected['private']['construction_difficulty']['levers'].append('changed')
        self.assertEqual(selected['private']['training_metadata']['difficulty']['levers'], ['history'])
        del row['metadata']['difficulty']
        path.write_text(json.dumps(row) + '\n')
        legacy = load_tasks([{'rl_jsonl': str(path)}])[0]
        self.assertEqual(legacy['private']['construction_difficulty'],
                         {'level': 'high', 'source': 'QueryGen Forward Judge'})

    def test_generation_grade_still_excludes_closing_reply(self):
        from src.gen.grade_gen.grade import compile_grade_fcn
        code = """CONSTRAINTS = []
SUBGOALS = [{'id': 'reply', 'description': 'Report done'}]
def evaluate(trajectory, initial_state, final_state):
    passed = any(event['name'] == 'final_reply' and event['result'] == 'done' for event in trajectory)
    return {'constraints': [], 'subgoals': [{'id': 'reply', 'passed': passed, 'evidence': {'saw_reply': passed}}]}
"""
        events = [{'call_id': 0, 'name': 'final_reply', 'arguments': None, 'result': 'done'}]
        before = copy.deepcopy(events)
        grader = compile_grade_fcn(code)
        generation = grader.evaluate(events, {}, {})
        independent = grader.evaluate(events, {}, {}, include_final_reply=True)
        self.assertEqual(generation.error, '')
        self.assertEqual(independent.error, '')
        self.assertFalse(generation.success)
        self.assertTrue(independent.success)
        self.assertEqual(events, before)

    def test_rl_missing_state_and_refinement_are_not_silently_changed(self):
        row = {'prompt': task()['messages'], 'metadata': {'envs': ['Test'],
            'environment_config_path': 'registry.json', 'initial_state': {}}}
        path = self.directory / 'train.jsonl'
        path.write_text(json.dumps(row) + '\n')
        with self.assertRaisesRegex(ValueError, 'initial_state'):
            load_tasks([{'rl_jsonl': str(path)}])
        row['metadata']['initial_state'] = task()['initial_state']
        row['metadata']['refine_reference'] = [{'role': 'assistant', 'content': 'a prior attempt'}]
        path.write_text(json.dumps(row) + '\n')
        with self.assertRaisesRegex(ValueError, 'refine_reference'):
            load_tasks([{'rl_jsonl': str(path)}])

    def test_rl_and_query_selectors_cannot_be_confused(self):
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            load_tasks([{'rl_jsonl': 'x', 'checkpoint': 'y'}])
        with self.assertRaisesRegex(ValueError, 'RL selectors use row'):
            load_tasks([{'rl_jsonl': 'x', 'turn': 0}])


    async def test_terminal_transcript_preserves_rollout_and_plain_logs(self):
        output = io.StringIO()
        display = Terminal(console=Console(file=output, width=100, force_terminal=False))
        source = task()
        source['query'] = '[bold]literal query[/bold]'
        source['messages'][0]['content'] = source['query']
        before = copy.deepcopy(source)
        display.task(source)
        events = []
        def notify(event, **data):
            events.append(event)
            display.emit(event, 'task-0000 / fake / 000', **data)
        client = FakeBackend([([ToolCall(name='test_add', arguments='{"amount": 2}')], '', False, None),
                              ([], '完成 [red]literal[/red]', False, None)])
        with display.progress('ROLLOUT', 1):
            result = await rollout(source, self.model, self.runtime, Manager(), 0,
                                   self.directory / 'visible.json', client, on_event=notify)
        self.assertEqual(source, before)
        self.assertEqual(result['final_state']['Test']['value'], 2)
        self.assertEqual(events, ['start', 'waiting', 'response', 'executing', 'observation',
                                  'waiting', 'response', 'finish'])
        self.assertEqual(display.counts['complete'], 1)
        self.assertFalse(display.active)
        transcript = output.getvalue()
        for expected in ('[bold]literal query[/bold]', 'add(', 'amount', '完成 [red]literal[/red]', '模型可见'):
            self.assertIn(expected, transcript)
        self.assertNotIn('\x1b', transcript)
        display.emit('not_executed', 'sample', reason='generation_budget')
        self.assertIn('工具未执行', output.getvalue())

    async def test_terminal_concurrent_progress_and_resume(self):
        output = io.StringIO()
        display = Terminal(console=Console(file=output, width=110, force_terminal=False))
        manifest = {'config': {'solvers': [self.model], 'runtime': self.runtime, 'retries': {'attempts': 0}}}
        def client(model):
            return FakeBackend([([], 'done', False, None)])
        with patch('src.eval.toolagent.run.make_manager', return_value=Manager()), patch('src.eval.toolagent.runtime.rollout.backend', side_effect=client):
            with display.progress('ROLLOUT', 3):
                await run_rollouts(self.directory, manifest, [task()], display)
            self.assertEqual(display.counts['complete'], 3)
            self.assertFalse(display.active)
            with display.progress('ROLLOUT', 3):
                await run_rollouts(self.directory, manifest, [task()], display)
            self.assertEqual(display.counts['skipped'], 3)
        for i in range(3):
            self.assertIn(f'task-0000__fake__{i:03d}', output.getvalue())

    def test_short_cli_input_overrides_placeholder_before_expansion(self):
        config = CONFIG_DIR / 'rl_api.yaml'
        with patch.dict('os.environ', {'EVAL_RL_DATA': '', 'DEEPSEEK_OFFICIAL_BASE_URL': 'https://example.invalid'}):
            cfg = load(config, input_path='/tmp/example.jsonl', row=2, samples=4)
        self.assertEqual(cfg['tasks'], [{'rl_jsonl': '/tmp/example.jsonl', 'row': 2}])
        self.assertEqual(cfg['solvers'][0]['n_samples'], 4)

    async def test_public_pipeline_api_both_backends_and_resume(self):
        from src.eval.toolagent import evaluate
        grader = """CONSTRAINTS = []
SUBGOALS = [{'id': 'add', 'description': 'Add one'}]
def evaluate(trajectory, initial_state, final_state):
    passed = final_state['Test']['value'] == 1
    return {'constraints': [], 'subgoals': [{'id': 'add', 'passed': passed, 'evidence': {'value': final_state['Test']['value']}}]}
"""
        data = self.directory / 'export.jsonl'
        data.write_text(json.dumps({'prompt': task()['messages'], 'metadata': {
            'envs': ['Test'], 'initial_state': task()['initial_state'],
            'environment_config_path': 'unused.json', 'grade_fcn': grader}}) + '\n')
        def freeze(tasks, directory):
            write(directory / 'private.json', {t['id']: t.pop('private') for t in tasks})
            for t in tasks:
                t['tools'] = task()['tools']
                t['registry'] = {}
            write(directory / 'tasks.json', tasks)
            return tasks
        def client(model):
            selected.append(model['backend'])
            return FakeBackend([([ToolCall(name='test_add', arguments='{}')], '', False, None),
                                ([], 'done', False, None)])
        for backend_name in ('api', 'sglang'):
            selected = []
            with self.subTest(backend=backend_name), patch.dict('os.environ', {
                'DEEPSEEK_OFFICIAL_BASE_URL': 'https://example.invalid',
                'QWEN_CHECKPOINT': '/existing/model', 'QWEN_ENDPOINT': 'http://localhost:30000'
            }), patch('src.eval.toolagent.run.freeze_tasks', side_effect=freeze), \
                 patch('src.eval.toolagent.run.make_manager', return_value=Manager()), \
                 patch('src.eval.toolagent.runtime.rollout.backend', side_effect=client), \
                 patch('os.chdir', side_effect=AssertionError('library must not change cwd')):
                result = await evaluate(data, backend=backend_name, samples=1, judge_mode='grade',
                                        run_dir=self.directory / backend_name)
                self.assertTrue(result['complete'], [read(p) for p in (Path(result['run_dir']) / 'details/judgments/grade').glob('task*.json')])
                self.assertEqual(result['reports']['grade']['groups'][0]['successes'], 1)
                self.assertEqual(selected, [backend_name])
                result2 = await evaluate(run_dir=result['run_dir'])
                self.assertTrue(result2['complete'])
                self.assertEqual(selected, [backend_name])
                # A moved flat run can still resume with its historical provenance.
                legacy_dir = self.directory / ('legacy_' + backend_name)
                (Path(result['run_dir']) / 'details').rename(legacy_dir)
                (legacy_dir / 'implementation/src/eval/toolagent').rename(legacy_dir / 'implementation/Evalsystem')
                manifest_path = legacy_dir / 'manifest.json'
                manifest = read(manifest_path)
                manifest['config']['tasks'][0]['rl_jsonl'] = 'Evalsystem/evaldata/retired.jsonl'
                write(manifest_path, manifest)
                before = {p: p.read_bytes() for folder in ('attempts', 'judgments')
                          for p in (legacy_dir / folder).glob('**/task*.json')}
                with patch('src.eval.toolagent.run.load', side_effect=AssertionError('resume must use frozen settings')):
                    legacy_result = await evaluate(run_dir=legacy_dir)
                self.assertTrue(legacy_result['complete'])
                self.assertEqual(selected, [backend_name])
                self.assertEqual(before, {p: p.read_bytes() for p in before})
                self.assertEqual(read(manifest_path), manifest)

    def test_replay_is_read_only_and_rejects_stale_judgment(self):
        source = task()
        source['query'] = 'Add one'
        manifest = {'config': {'solvers': [self.model]}}
        attempt_path = self.directory / 'attempts/task-0000__fake__000.json'
        judgment_path = self.directory / 'judgments/primary/task-0000__fake__000.json'
        record = {'session_id': 'new', 'status': 'complete', 'steps': [], 'termination_reason': 'assistant_final'}
        write(attempt_path, record)
        write(judgment_path, {'attempt_session_id': 'old', 'verdict': {'success': True}})
        before = {p: p.read_bytes() for p in (attempt_path, judgment_path)}
        output = io.StringIO()
        display = Terminal(console=Console(file=output, width=100, force_terminal=False))
        with patch('src.eval.toolagent.run.make_manager', side_effect=AssertionError('must not load env')), patch('src.eval.toolagent.runtime.backends.APIBackend', side_effect=AssertionError('must not call API')):
            replay(self.directory, manifest, [source], display)
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertIn('REPLAY', output.getvalue())
        self.assertIn('旧轨迹', output.getvalue())

    async def test_output_layout_snapshot_exclusion_and_cli_consumers(self):
        output = OUTPUT_DIR
        output.mkdir(parents=True, exist_ok=True)
        source = task()
        source.update(query='Add one', source={'rl_jsonl': 'train.jsonl', 'row': 0})
        cfg = {'tasks': [], 'solvers': [dict(self.model, backend='api')], 'runtime': self.runtime,
               'judge': {'model': 'fake-judge', 'concurrency': 1}}
        def freeze(tasks, directory):
            write(directory / 'tasks.json', tasks)
            write(directory / 'private.json', {})
            return tasks
        with tempfile.TemporaryDirectory(dir=output) as parent:
            run_dir = Path(parent) / 'test-run'
            with patch('src.eval.toolagent.run.load', return_value=cfg), patch('src.eval.toolagent.run.load_tasks', return_value=[source]), patch('src.eval.toolagent.run.freeze_tasks', side_effect=freeze):
                prepare('unused.yaml', run_dir)
                prepare('unused.yaml', run_dir)  # same frozen configuration is reusable
            records = evidence_dir(run_dir)
            self.assertEqual(records, run_dir / 'details')
            snapshot = records / 'implementation/src/eval/toolagent'
            self.assertTrue((snapshot / 'run.py').exists())
            self.assertFalse((snapshot / 'output').exists())
            self.assertFalse((snapshot / 'view').exists())
            self.assertFalse((records / 'implementation/src/app').exists())
            config_snapshot = records / 'implementation/configs/eval'
            for config in CONFIG_DIR.glob('*.yaml'):
                self.assertEqual((config_snapshot / config.name).read_bytes(), config.read_bytes())
            self.assertTrue((run_dir / 'README.md').exists())
            self.assertIn('python -m src.eval.toolagent', (run_dir / 'README.md').read_text())
            self.assertFalse((run_dir / 'manifest.json').exists())
            before = read(records / 'tasks.json')
            with patch('src.eval.toolagent.ui.terminal.Console'):
                result = await main(['summarize', '--run-dir', str(run_dir), '--display', 'quiet'])
            self.assertEqual(result, 2)
            self.assertTrue((run_dir / 'summary_primary.md').exists())
            self.assertTrue((records / 'summary_primary.json').exists())
            self.assertEqual(read(records / 'tasks.json'), before)
            transcript_before = (run_dir / 'console.log').read_bytes()
            with patch('src.eval.toolagent.ui.terminal.Console'):
                self.assertEqual(await main(['inspect', '--run-dir', str(run_dir), '--display', 'quiet']), 0)
            self.assertEqual((run_dir / 'console.log').read_bytes(), transcript_before)
        self.assertEqual(evidence_dir(self.directory), self.directory)

    def test_console_record_appends_plain_text_and_records_interruption(self):
        display = Terminal(console=Console(file=io.StringIO(), force_terminal=False))
        path = self.directory / 'console.log'
        with display.record_to(path, 'run'):
            display.note('first [literal]')
        with self.assertRaisesRegex(RuntimeError, 'offline interruption'):
            with display.record_to(path, 'run'):
                display.note('resumed')
                raise RuntimeError('offline interruption')
        text = path.read_text()
        self.assertEqual(text.count('first [literal]'), 1)
        self.assertIn('resumed', text)
        self.assertIn('offline interruption', text)
        self.assertNotIn('\x1b', text)

    def test_compact_view_keeps_full_log_and_pause_does_not_drop_events(self):
        from src.eval.toolagent.ui.activity import Activity
        output = io.StringIO()
        display = Terminal(console=Console(file=output, width=100, force_terminal=False))
        step = {'turn': 0, 'assistant_message': {'content': '', 'reasoning_content': 'hidden-reasoning-' * 200},
                'tool_calls': [{'name': 'test_add', 'arguments': '{"amount":2}'}],
                'tool_results': [{'name': 'test_add', 'raw': 'LONG-RESULT-' * 1000, 'visible': 'LONG-RESULT-' * 1000}]}
        log = self.directory / 'compact.log'
        with display.record_to(log, 'run'):
            display.emit('start', 'task-0000__fake__000')
            display.emit('response', 'task-0000__fake__000', step=step)
            display.emit('observation', 'task-0000__fake__000', step=step)
        self.assertLess(len(output.getvalue()), 700)
        self.assertNotIn('hidden-reasoning', output.getvalue())
        self.assertIn('hidden-reasoning', log.read_text())
        self.assertGreater(log.read_text().count('LONG-RESULT-'), 900)
        history = Activity()
        history.add('one', 'first')
        history.key('p')
        history.add('one', 'second')
        self.assertEqual(len(history.frozen), 1)
        self.assertEqual(len(history.events), 2)
        history.key('p')
        history.key('\x1b[A')
        self.assertEqual(history.frozen[history.index]['summary'], 'first')
        history.key('j')
        self.assertEqual(history.frozen[history.index]['summary'], 'second')

    def test_parallel_activity_keeps_each_sample_together(self):
        from src.eval.toolagent.ui.activity import Activity
        history = Activity()
        history.add('A', 'round 1')
        history.add('B', 'round 1')
        history.add('A', 'round 2')
        for i in range(205):
            history.add('B', f'round {i + 2}')
        self.assertEqual([e['summary'] for e in history.selected_events()], ['round 1', 'round 2'])
        history.key('p')
        history.key('g')
        history.add('A', 'round 3')
        self.assertEqual(history.frozen[history.index]['summary'], 'round 1')
        history.key('j')
        self.assertEqual(history.frozen[history.index]['summary'], 'round 2')
        history.key('\x1b[C')
        self.assertEqual(history.selected_label, 'B')
        self.assertTrue(all(e['label'] == 'B' for e in history.frozen))
        history.key('\x1b[D')
        self.assertEqual(history.frozen[0]['summary'], 'round 1')
        history.key('p')
        self.assertEqual(history.selected_events()[-1]['summary'], 'round 3')

    def test_judge_ignores_incidental_json_but_rejects_ambiguous_verdicts(self):
        verdict = {'success': True, 'reason': 'done', 'requirements': [
            {'requirement': 'current task', 'met': True, 'evidence': 'state'}], 'task_issues': []}
        content = 'Receipt was {}.\n' + json.dumps(verdict)
        self.assertTrue(parse_verdict(content, 'assistant_final')['success'])
        with self.assertRaisesRegex(ValueError, 'unambiguous'):
            parse_verdict(json.dumps(verdict) + json.dumps(dict(verdict, success=False)), 'assistant_final')
        with self.assertRaises(ValueError):
            parse_verdict('{"success": true, "reason":', 'assistant_final')

    def test_judge_observation_encoding_is_lossless(self):
        from src.eval.toolagent.evaluation.judge import observation_evidence
        original = {'name': 'test_read', 'raw': 'full evidence', 'visible': 'full evidence'}
        encoded = observation_evidence(original)
        self.assertTrue(encoded['visible_equals_raw'])
        self.assertEqual(encoded['raw'], original['visible'])
        self.assertNotIn('visible', encoded)
        self.assertEqual(original['visible'], 'full evidence')
        truncated = dict(original, visible='full…')
        self.assertEqual(observation_evidence(truncated), truncated)

    async def test_grade_function_actual_calls_reply_and_exception_status(self):
        from src.eval.toolagent.evaluation.grade import grade_judge
        code = """CONSTRAINTS = []
SUBGOALS = [{'id':'add','description':'Add one and report done'}]
def evaluate(trajectory, initial_state, final_state):
    passed = (len(trajectory)==2 and trajectory[0]['name']=='test_add' and trajectory[0]['result']=='ok'
              and trajectory[-1]['name']=='final_reply' and trajectory[-1]['result']=='done'
              and final_state['Test']['value']==initial_state['Test']['value']+1)
    return {'constraints':[], 'subgoals':[{'id':'add','passed':passed,'evidence':{'actual':final_state['Test']['value']}}]}
"""
        attempt = {'solver':'fake','sample_index':0,'session_id':'s','termination_reason':'assistant_final',
                   'final_state':{'Test':{'value':1}},'final_reply':'done',
                   'steps':[{'tool_calls':[{'name':'test_add','arguments':'{}'}],
                             'tool_results':[{'name':'test_add','raw':'ok','visible':'o'}]},
                            {'tool_calls':[{'name':'test_add','arguments':'{}'}],
                             'tool_results':[], 'execution_skipped':'last_round_tool_calls'}]}
        private = {'training_metadata':{'grade_fcn':code}}
        before = copy.deepcopy(attempt)
        result = await grade_judge(task(), attempt, {}, self.directory/'g.json', private)
        self.assertEqual(result['status'],'complete')
        self.assertTrue(result['verdict']['success'])
        self.assertEqual(len(result['trajectory']),2)
        self.assertEqual(attempt,before)
        failed = dict(attempt,final_reply='not done')
        result = await grade_judge(task(), failed, {}, self.directory/'bad.json', private)
        self.assertFalse(result['verdict']['success'])
        broken = {'training_metadata':{'grade_fcn':code.replace('passed = (len(trajectory)', 'raise RuntimeError("broken grader")\n    passed = (len(trajectory)')}}
        result = await grade_judge(task(), attempt, {}, self.directory/'error.json', broken)
        self.assertEqual(result['status'],'error')
        self.assertNotIn('verdict',result)

    def test_reference_state_is_explicit_read_only_and_missing_branch_is_explained(self):
        t = task(); a={'final_state':{'Test':{'value':2}}}; ref={'Test':{'value':1}}
        result=inspect_state(t,a,{'state':'reference','path':['Test','value']},ref)
        self.assertEqual(json.loads(result['json_text']),1)
        self.assertEqual(ref,{'Test':{'value':1}})
        with self.assertRaisesRegex(ValueError,'available keys'):
            inspect_state(t,a,{'state':'final','path':['Test','unknown']})
        with self.assertRaisesRegex(ValueError,'unavailable'):
            inspect_state(t,a,{'state':'reference','path':[]})

    async def test_grade_runner_snapshots_and_resumes_without_api(self):
        from src.eval.toolagent.run import run_judges
        code = """CONSTRAINTS = []
SUBGOALS = [{'id': 'changed', 'description': 'Add one'}]
def evaluate(trajectory, initial_state, final_state):
    return {'constraints': [], 'subgoals': [{'id': 'changed',
            'passed': final_state['Test']['value'] == 1, 'evidence': {'value': final_state['Test']['value']}}]}
"""
        manifest = {'config': {'solvers': [dict(self.model, n_samples=1)]}}
        attempt = {'task_id': 'task-0000', 'solver': 'fake', 'sample_index': 0,
                   'session_id': 'current', 'status': 'complete', 'steps': [],
                   'final_reply': 'done', 'termination_reason': 'assistant_final',
                   'final_state': {'Test': {'value': 1}}}
        name = 'task-0000__fake__000.json'
        write(self.directory / 'attempts' / name, attempt)
        write(self.directory / 'private.json', {'task-0000': {'training_metadata': {'grade_fcn': code}}})
        with patch('src.eval.toolagent.evaluation.judge.APIBackend', side_effect=AssertionError('no API')):
            await run_judges(self.directory, manifest, [task()], 'grade', mode='grade')
            output = self.directory / 'judgments/grade' / name
            result = read(output)
            self.assertEqual(result['status'], 'complete', result.get('error'))
            self.assertTrue(result['verdict']['success'])
            before = output.read_bytes()
            await run_judges(self.directory, manifest, [task()], 'grade', mode='grade')
            self.assertEqual(output.read_bytes(), before)
        self.assertTrue((output.parent / 'implementation/src/eval/toolagent/evaluation/grade.py').exists())

    async def test_llm_resume_allows_only_concurrency_change(self):
        from src.eval.toolagent.run import run_judges
        config = {'backend': 'api', 'model': 'fake-judge', 'concurrency': 2,
                  'generation': {'temperature': 0.0}}
        manifest = {'config': {'solvers': [dict(self.model, n_samples=1)], 'judge': config}}
        name = 'task-0000__fake__000.json'
        write(self.directory / 'attempts' / name,
              {'session_id': 'current', 'status': 'complete'})
        path = self.directory / 'judgments/primary' / name
        write(path, {'attempt_session_id': 'current', 'status': 'complete',
                     'verdict': {'success': True, 'task_issues': []}})
        before = path.read_bytes()
        with patch('src.eval.toolagent.evaluation.judge.APIBackend',
                   side_effect=AssertionError('Completed judgments must not call the API')):
            await run_judges(self.directory, manifest, [task()], 'primary')
            increased = dict(config, concurrency=5)
            await run_judges(self.directory, manifest, [task()], 'primary', increased)
            self.assertEqual(path.read_bytes(), before)
            settings = path.parent / 'settings.json'
            self.assertEqual(read(settings)['concurrency'], 5)
            for changed in (dict(increased, model='different'),
                            dict(increased, generation={'temperature': 1.0})):
                with self.subTest(changed=changed):
                    with self.assertRaisesRegex(ValueError, 'Judge settings changed'):
                        await run_judges(self.directory, manifest, [task()], 'primary', changed)
                    self.assertEqual(read(settings)['concurrency'], 5)
                    self.assertEqual(path.read_bytes(), before)

    async def test_llm_rejudge_keeps_original_grade_and_uses_requested_completion(self):
        from src.eval.toolagent.run import execute
        source = dict(task(), query='Add one', source={'format': 'test'})
        manifest = {'planned_attempts': 1, 'config': {
            'solvers': [dict(self.model, n_samples=1, backend='api')],
            'judge': {'backend': 'api', 'model': 'unused', 'concurrency': 1},
            'judge_modes': ['grade'], 'runtime': self.runtime,
            'metrics': {'pass_k': [1, 8]}}}
        write(self.directory / 'manifest.json', manifest)
        write(self.directory / 'tasks.json', [source])
        name = 'task-0000__fake__000.json'
        write(self.directory / 'attempts' / name, {
            'session_id': 'current', 'status': 'complete', 'steps': [],
            'termination_reason': 'assistant_final'})
        write(self.directory / 'judgments/grade/settings.json', {'backend': 'grade'})
        grade_path = self.directory / 'judgments/grade' / name
        write(grade_path, {'attempt_session_id': 'current', 'status': 'error',
                          'error': 'original grader failed'})
        before = grade_path.read_bytes()
        for judge_id in ('primary', 'review2'):
            with self.subTest(judge_id=judge_id):
                write(self.directory / 'judgments' / judge_id / name, {
                    'attempt_session_id': 'current', 'status': 'complete',
                    'verdict': {'success': True, 'task_issues': []}})
                with patch('src.eval.toolagent.evaluation.judge.APIBackend',
                           side_effect=AssertionError('No new API or Grade execution')):
                    result = await execute(self.directory, command='judge',
                                           judge_mode='llm', judge_id=judge_id)
                self.assertTrue(result['complete'])
                self.assertEqual(result['exit_code'], 0)
                self.assertEqual(grade_path.read_bytes(), before)
                self.assertFalse((self.directory / 'judgments' / (judge_id + '_grade')).exists())
                bundle = read(self.directory / 'results.json')
                self.assertEqual(set(bundle['summary']), {'llm', 'grade'})
                judgments = bundle['tasks'][0]['samples'][0]['judgments']
                self.assertEqual(judgments['grade']['status'], 'error')
                self.assertTrue(judgments['llm']['verdict']['success'])
                self.assertEqual(result['comparison']['grade_id'], 'grade')
                self.assertEqual(result['comparison']['samples'][0]['grade'], 'error')

    def test_two_judges_compare_same_session_and_preserve_missing(self):
        from src.eval.toolagent.evaluation.compare import compare_judges
        write(self.directory/'manifest.json', {'config':{'solvers':[self.model]}})
        write(self.directory/'tasks.json',[task()])
        name='task-0000__fake__000.json'
        write(self.directory/'attempts'/name, {'session_id':'current'})
        for judge_id,success in [('primary',True),('grade',False)]:
            write(self.directory/'judgments'/judge_id/name,{'attempt_session_id':'current', 'status':'complete',
                'verdict':{'success':success,'task_issues':[]}})
        r=compare_judges(self.directory,self.directory)
        self.assertEqual((r['planned'],r['paired_valid'],r['disagreements']),(3,1,1))
        self.assertIsNone(r['samples'][1]['agreement'])

    async def test_task_dir_evaluation_and_offline_bind_write_per_task_eval_artifacts(self):
        from src.eval.toolagent import evaluate
        import shutil
        from src.eval.toolagent.run import execute

        env_code = (
            'from pydantic import BaseModel\nfrom src.utils.decorator import tool\n'
            'class State(BaseModel):\n    done: bool = False\n'
            'class Counter:\n'
            '    def __init__(self, config: dict):\n        self.config = State(**config)\n'
            '    @tool\n    def complete(self) -> dict:\n        """Complete the task."""\n'
            '        self.config.done = True\n        return {"done": True}\n'
            'DATABASE_SCHEMA = [State]\nTOOL_CLASS = Counter\n'
        )
        reward_code = (
            'CONSTRAINTS = []\nSUBGOALS = [{"id": "done", "description": "Complete work"}]\n'
            'def evaluate(trajectory, initial_state, final_state):\n'
            '    ok = final_state.get("Counter", {}).get("done") is True\n'
            '    return {"constraints": [], "subgoals": [{"id": "done", "passed": ok, "evidence": {"done": ok}}]}\n'
        )
        task_root = self.directory / 'tasks'
        bundle = task_root / 'sample_0001'
        (bundle / 'envs').mkdir(parents=True)
        (bundle / 'envs/Counter.py').write_text(env_code)
        env_sha = hashlib.sha256(env_code.encode()).hexdigest()
        write(bundle / 'lifecycle.json', {
            'id': 'lc-bind-001', 'envs': ['Counter'],
            'environment_bindings': {'Counter': {'path': 'envs/Counter.py', 'sha256': env_sha}},
            'scenarios': [{'start_time': '2026-11-30T08:00:00Z', 'turns': ['phase_0'],
                           'phases': [{'id': 'p1', 'envs': ['Counter'], 'status': 'done'}]}],
        })
        (bundle / 'phase_0').mkdir()
        (bundle / 'phase_0/task.md').write_text('Complete the counter.')
        (bundle / 'phase_0/reward.py').write_text(reward_code)
        write(bundle / 'phase_0/state.json', {'init_state': {'Counter': {'done': False}},
                                              'final_state': {'Counter': {'done': True}},
                                              'next_state': {'Counter': {'done': True}}})
        write(bundle / 'phase_0/construction.json', {'construction': {}, 'candidates': []})
        write(bundle / 'phase_0/task.json', {
            'task_id': 'lc-bind-001', 'phase': 'phase_0', 'previous_phase': None,
            'start_time': '2026-11-30T08:00:00Z',
            'best_task': {
                'candidate_index': 0, 'covered': ['p1'], 'validity_status': 'valid', 'grade_trustworthy': True,
                'reference': {'trajectory': [{'role': 'user', 'content': 'Complete the counter.'},
                                             {'role': 'assistant', 'content': 'Done.'}],
                              'final_state': {'Counter': {'done': True}}},
            },
        })

        cfg_path = self.directory / 'two_solvers.yaml'
        solver_base = {'backend': 'api', 'endpoint': 'https://example.invalid/v1', 'api_key_env': 'TEST_BIND_KEY', 'n_samples': 2}
        write(cfg_path, {
            'tasks': [],
            'solvers': [{**solver_base, 'name': 'qwen9b', 'model': 'qwen-test'},
                        {**solver_base, 'name': 'deepseek41', 'model': 'deepseek-test'}],
            'judge': {**solver_base, 'model': 'deepseek-test'},
            'judge_modes': ['grade'], 'metrics': {'pass_k': [1, 2]},
        })

        bad_bundle = task_root / 'sample_excluded'
        shutil.copytree(bundle, bad_bundle)
        write(bad_bundle / 'lifecycle.json', {**read(bad_bundle / 'lifecycle.json'), 'id': 'lc-excluded-002'})
        write(bad_bundle / 'phase_0/task.json', {**read(bad_bundle / 'phase_0/task.json'), 'task_id': 'lc-excluded-002'})
        write(bad_bundle / 'phase_0/grade.json', {
            'lifecycle_id': 'lc-excluded-002', 'phase': 'phase_0',
            'decision': {'status': 'failed', 'verdict': 'exclude_low_quality', 'eval_grade_safe': False},
        })
        write(bundle / 'phase_0/grade.json', {
            'lifecycle_id': 'lc-bind-001', 'phase': 'phase_0',
            'decision': {'status': 'passed', 'verdict': 'retain', 'rl_tier': 'A', 'eval_grade_safe': True},
        })
        selected = load_tasks([{'task_dir': str(bad_bundle)}, {'task_dir': str(bundle)}])
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]['source']['lifecycle_id'], 'lc-bind-001')
        conflicting_bundle = self.directory / 'conflicting_bundle'
        shutil.copytree(bundle, conflicting_bundle)
        (conflicting_bundle / 'phase_0/task.md').write_text('A different request with the same lifecycle ID.')
        with self.assertRaisesRegex(ValueError, 'Conflicting core artifacts'):
            load_tasks([{'task_dir': str(bundle)}, {'task_dir': str(conflicting_bundle)}])

        def make_client(model):
            if model['name'] == 'qwen9b':
                return FakeBackend([([], 'cannot solve', False, None)])
            return FakeBackend([([ToolCall(name='counter_complete', arguments='{}')], '', False, None),
                                ([], 'Completed counter.', False, None)])

        with patch.dict('os.environ', {'TEST_BIND_KEY': 'secret'}), \
             patch('src.eval.toolagent.runtime.rollout.backend', side_effect=make_client):
            res = await evaluate(task_dir=task_root, config=cfg_path, run_dir=self.directory / 'bound_run',
                                 student_solver='qwen9b', teacher_solver='deepseek41')
        self.assertTrue(res['complete'])
        self.assertFalse((bad_bundle / 'phase_0/eval').exists())
        eval_summary = read(bundle / 'phase_0/eval/summary.json')
        self.assertEqual(eval_summary['solvers']['qwen9b']['mean_grade_reward'], 0.0)
        self.assertEqual(eval_summary['solvers']['deepseek41']['mean_grade_reward'], 1.0)
        self.assertEqual(eval_summary['solvers']['deepseek41']['clean_passing_samples'], [0, 1])
        self.assertEqual(eval_summary['routing']['bucket'], 'hard_teacher_solved')
        self.assertFalse(eval_summary['routing']['rl_eligible'])
        self.assertTrue(eval_summary['routing']['sft_eligible'])
        self.assertTrue((bundle / 'phase_0/eval/attempts/deepseek41__000.json').is_file())
        self.assertTrue((bundle / 'phase_0/eval/judgments/grade/deepseek41__000.json').is_file())

        shutil.rmtree(bundle / 'phase_0/eval')
        resumed = await execute(res['run_dir'], bind_tasks=False)
        self.assertTrue(resumed['complete'])
        self.assertFalse((bundle / 'phase_0/eval').exists())
        self.assertTrue(read(Path(res['run_dir']) / 'details/manifest.json')['config']['bind_tasks'])
        rl_jsonl = self.directory / 'exported.jsonl'
        rl_jsonl.write_text(json.dumps({
            'id': 'lc-bind-001:p1', 'prompt': [{'role': 'user', 'content': 'Complete the counter.'}],
            'metadata': {'phase_id': 'p1', 'envs': {'Counter': {'path': str(bundle / 'envs/Counter.py'), 'sha256': env_sha}},
                         'initial_state': {'Counter': {'done': False}}, 'grade_fcn': reward_code},
        }) + '\n')
        with patch.dict('os.environ', {'TEST_BIND_KEY': 'secret'}), \
             patch('src.eval.toolagent.runtime.rollout.backend', side_effect=make_client):
            res_unlinked = await evaluate(rl_jsonl, config=cfg_path, run_dir=self.directory / 'jsonl_run', bind_tasks=False)
        self.assertFalse((bundle / 'phase_0/eval').exists())
        bound = await execute(res_unlinked['run_dir'], command='bind', task_roots=[task_root],
                              student_solver='qwen9b', teacher_solver='deepseek41')
        self.assertTrue(bound['complete'])
        self.assertEqual(bound['task_binding']['bound_phases'], 1)
        self.assertEqual(read(bundle / 'phase_0/eval/summary.json')['routing']['bucket'], 'hard_teacher_solved')

    def bound_task(self):
        selected = task()
        bundle = self.directory / 'bundle'
        write(bundle / 'lifecycle.json', {'id': 'bound', 'scenarios': [{'turns': ['phase_0']}]})
        selected['task_binding'] = {'task_dir': str(bundle), 'lifecycle_id': 'bound', 'phase': 'phase_0'}
        selected['registry'] = {'Test': {'sha256': 'a' * 64}}
        return selected, bundle / 'phase_0/eval'

    def bound_attempt(self, selected, session='one', sample=0):
        return {'task_id': selected['id'], 'solver': 'fake', 'requested_model': 'fake',
                'sample_index': sample, 'session_id': session, 'status': 'complete',
                'termination_reason': 'assistant_final', 'final_reply': 'Done', 'steps': [{}]}

    def test_bound_cache_matches_attempt_inputs_and_rollout_settings(self):
        from src.eval.toolagent.core.task_eval_store import load_bound_attempt, sync_attempt_to_task, task_fingerprints
        selected, eval_dir = self.bound_task()
        attempt = self.bound_attempt(selected)
        sync_attempt_to_task(selected, attempt, model=self.model, runtime=self.runtime)
        reused = load_bound_attempt({**selected, 'id': 'task-9999'}, self.model, 0, runtime=self.runtime)
        self.assertEqual(reused['task_id'], 'task-9999')
        self.assertEqual(reused['session_id'], 'one')
        for model, runtime in [({**self.model, 'model': 'new-checkpoint'}, self.runtime),
                               ({**self.model, 'generation': {'temperature': 0}}, self.runtime),
                               (self.model, {**self.runtime, 'max_interaction_turns': 20})]:
            with self.subTest(model=model, runtime=runtime):
                self.assertIsNone(load_bound_attempt(selected, model, 0, runtime=runtime))
        self.assertIsNotNone(load_bound_attempt(selected, {**self.model, 'n_samples': 8, 'concurrency': 4},
                                               0, runtime=self.runtime, private={'grade_fcn': 'changed grader'}))
        for field, value in [('messages', [{'role': 'user', 'content': 'Changed prompt'}]),
                             ('initial_state', {'Test': {'value': 99}}),
                             ('registry', {'Test': {'sha256': 'b' * 64}})]:
            changed = {**selected, field: value}
            # A newer solver sidecar must never certify an older attempt's inputs.
            write(eval_dir / 'solvers/fake.json', task_fingerprints(changed))
            self.assertIsNone(load_bound_attempt(changed, self.model, 0, runtime=self.runtime))
        write(eval_dir / 'attempts/fake__000.json', attempt)
        write(eval_dir / 'solvers/fake.json', task_fingerprints(selected))
        self.assertIsNone(load_bound_attempt(selected, self.model, 0, runtime=self.runtime))

    def test_bound_rejudgments_replace_verdicts_and_reject_stale_sessions(self):
        from src.eval.toolagent.core.task_eval_store import sync_attempt_to_task, sync_judgment_to_task
        selected, eval_dir = self.bound_task()
        attempt = self.bound_attempt(selected)
        sync_attempt_to_task(selected, attempt, model=self.model, runtime=self.runtime)
        judgment = {'task_id': selected['id'], 'solver': 'fake', 'sample_index': 0,
                    'attempt_session_id': 'one', 'status': 'complete',
                    'verdict': {'success': True, 'task_issues': []}}
        sync_judgment_to_task(selected, judgment, 'grade')
        updated = {**judgment, 'verdict': {'success': False, 'task_issues': []}}
        sync_judgment_to_task(selected, updated, 'grade')
        self.assertEqual(read(eval_dir / 'judgments/grade/fake__000.json'), updated)
        self.assertTrue(list((eval_dir / 'judgments/grade/history/fake__000').glob('*.json')))
        write(eval_dir / 'solvers/fake.json', {'complete': True})
        write(eval_dir / 'summary.json', {'solvers': {'fake': {'complete': True}}})
        sync_attempt_to_task(selected, {**attempt, 'session_id': 'two'}, model=self.model, runtime=self.runtime)
        self.assertFalse((eval_dir / 'solvers/fake.json').exists())
        self.assertFalse((eval_dir / 'summary.json').exists())
        current = {**judgment, 'attempt_session_id': 'two'}
        sync_judgment_to_task(selected, current, 'grade')
        self.assertIsNone(sync_judgment_to_task(selected, updated, 'grade'))
        self.assertEqual(read(eval_dir / 'judgments/grade/fake__000.json'), current)

    def test_bound_metrics_use_selected_grade_judge_and_planned_denominator(self):
        from src.eval.toolagent.core.task_eval_store import sync_run_to_task_dirs
        selected, eval_dir = self.bound_task()
        manifest = {'config': {'solvers': [self.model], 'runtime': self.runtime, 'judge_modes': ['grade']}}
        for index, reward in enumerate([0.0, 0.5, 1.0]):
            stem = f"{selected['id']}__fake__{index:03d}.json"
            attempt = self.bound_attempt(selected, session=str(index), sample=index)
            write(self.directory / 'attempts' / stem, attempt)
            judgment = {'task_id': selected['id'], 'solver': 'fake', 'sample_index': index,
                        'attempt_session_id': str(index), 'status': 'complete',
                        'verdict': {'success': reward == 1.0, 'task_issues': []},
                        'grade_report': {'reward': reward, 'error': ''}}
            write(self.directory / 'judgments/review_grade' / stem, judgment)
            write(self.directory / 'judgments/grade' / stem,
                  {**judgment, 'grade_report': {'reward': 1.0, 'error': ''}})
        sync_run_to_task_dirs(self.directory, manifest, [selected], judge_ids={'grade': 'review_grade'})
        info = read(eval_dir / 'solvers/fake.json')
        self.assertEqual(info['mean_grade_reward'], 0.5)
        self.assertEqual(info['success_rate'], 1 / 3)
        self.assertEqual(info['clean_passing_samples'], [2])
        self.assertEqual([row['session_id'] for row in info['samples']], ['0', '1', '2'])
        last = self.directory / 'judgments/review_grade' / f"{selected['id']}__fake__002.json"
        for invalid in [{'attempt_session_id': 'old'}, {'status': 'error'},
                        {'verdict': {'success': True, 'task_issues': ['ambiguous task']}}]:
            write(last, {**judgment, **invalid})
            sync_run_to_task_dirs(self.directory, manifest, [selected], judge_ids={'grade': 'review_grade'})
            info = read(eval_dir / 'solvers/fake.json')
            self.assertFalse(info['complete'])
            self.assertIsNone(info['mean_grade_reward'])
            self.assertEqual(info['pass_at_k'], {})

    def test_summary_excludes_incompatible_solver_inputs_and_missing_roles(self):
        from src.eval.toolagent.core.task_eval_store import rebuild_phase_eval_summary, task_fingerprints
        selected, eval_dir = self.bound_task()
        fps = task_fingerprints(selected)
        info = {'complete': True, 'mean_grade_reward': 1.0, 'success_rate': 1.0, 'clean_passing_samples': [0]}
        write(eval_dir / 'solvers/student.json', {**fps, **info, 'prompt_sha256': 'old'})
        write(eval_dir / 'solvers/teacher.json', {**fps, **info})
        summary = rebuild_phase_eval_summary(eval_dir.parent, fingerprints=fps,
                                             student_solver='student', teacher_solver='teacher')
        self.assertEqual(set(summary['solvers']), {'teacher'})
        self.assertEqual(summary['routing']['status'], 'incomplete')
        self.assertFalse(summary['routing']['rl_eligible'])
        self.assertFalse(summary['routing']['sft_eligible'])

    def test_parallel_phase_binding_preserves_matching_attempts_and_metrics(self):
        from concurrent.futures import ThreadPoolExecutor
        from src.eval.toolagent.core.task_eval_store import sync_run_to_task_dirs
        selected, eval_dir = self.bound_task()
        manifest = {'config': {'solvers': [self.model], 'runtime': self.runtime, 'judge_modes': ['grade']}}
        runs = []
        for run in range(4):
            records = self.directory / f'run-{run}'
            for sample in range(self.model['n_samples']):
                stem = f"{selected['id']}__fake__{sample:03d}.json"
                session = f'{run}-{sample}'
                write(records / 'attempts' / stem, self.bound_attempt(selected, session, sample))
                write(records / 'judgments/grade' / stem, {
                    'task_id': selected['id'], 'solver': 'fake', 'sample_index': sample,
                    'attempt_session_id': session, 'status': 'complete',
                    'verdict': {'success': True, 'task_issues': []},
                    'grade_report': {'reward': 1.0, 'error': ''},
                })
            runs.append(records)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda records: sync_run_to_task_dirs(records, manifest, [selected]), runs))
        self.assertTrue(all(result['bound_phases'] == 1 for result in results))
        info = read(eval_dir / 'solvers/fake.json')
        self.assertTrue(info['complete'])
        for row in info['samples']:
            stem = f"fake__{row['sample_index']:03d}.json"
            attempt = read(eval_dir / 'attempts' / stem)
            judgment = read(eval_dir / 'judgments/grade' / stem)
            self.assertEqual(row['session_id'], attempt['session_id'])
            self.assertEqual(judgment['attempt_session_id'], attempt['session_id'])
            self.assertEqual(attempt, read(Path(info['run_dir']) / 'attempts' / f"{selected['id']}__{stem}")
                             | {'task_fingerprints': attempt['task_fingerprints'],
                                'rollout_config_sha256': attempt['rollout_config_sha256']})

    def test_passed_grade_rejects_unhashable_phase_inputs(self):
        from src.eval.toolagent.core.task_eval_store import phase_grade_allows_eval
        selected, eval_dir = self.bound_task()
        write(eval_dir.parent / 'grade.json', {
            'input_sha256': 'previous', 'decision': {'status': 'passed', 'eval_grade_safe': True},
        })
        for require_grade in (False, True):
            self.assertEqual(phase_grade_allows_eval(eval_dir.parent, require_grade=require_grade),
                             (False, 'invalid_grade_inputs'))

    def test_concurrent_atomic_writes_use_distinct_temporary_files(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        barrier = Barrier(2)
        original_replace = Path.replace
        target = self.directory / 'concurrent.json'

        def simultaneous_replace(pending, destination):
            barrier.wait(timeout=5)
            return original_replace(pending, destination)

        with patch.object(Path, 'replace', simultaneous_replace), ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda value: write(target, {'value': value}), range(2)))
        self.assertIn(read(target), [{'value': 0}, {'value': 1}])
        self.assertEqual(list(self.directory.glob('*.tmp')), [])


if __name__ == '__main__':
    unittest.main()

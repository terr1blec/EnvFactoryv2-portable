import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import src.eval.toolagent.reconcile as reconciliation

from src.eval.toolagent.reconcile import encode, reconcile, validate


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.put('manifest.json', {'git_revision': 'execution-revision', 'task_count': 1,
                                 'planned_attempts': 4, 'config': {'solvers': [{'name': 'solver', 'n_samples': 4}]}})
        self.task = {'id': 'task-0000', 'source': {'dataset_id': 'synthetic', 'row': 0},
                     'query': 'PUBLIC INPUT', 'messages': [], 'envs': ['env'], 'initial_state': {}, 'tools': []}
        self.put('tasks.json', [self.task])
        self.put('private.json', {'task-0000': {'grade_fcn': 'PRIVATE GRADER SOURCE'}})
        self.put('judgments/grade/settings.json', {'backend': 'synthetic', 'trajectory_contract': 'raw-v1'})
        for i, status in enumerate(['complete', 'running', 'error']):
            self.put(f'attempts/task-0000__solver__{i:03d}.json', {
                'task_id': 'task-0000', 'solver': 'solver', 'sample_index': i, 'session_id': f'session-{i}',
                'status': status, 'termination_reason': 'max_turns', 'final_reply': 'PRIVATE REPLY'})
        self.judgment = {'task_id': 'task-0000', 'solver': 'solver', 'sample_index': 0,
                         'attempt_session_id': 'session-0', 'status': 'complete', 'backend': 'synthetic',
                         'trajectory_contract': 'raw-v1', 'grade_report': {'reward': 1, 'success': True},
                         'verdict': {'success': False}}
        self.jp = 'judgments/grade/task-0000__solver__000.json'
        self.put(self.jp, self.judgment)

    def put(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def test_scores_missing_and_privacy(self):
        result = reconcile(self.root)
        self.assertEqual(result['summary'], {'valid': 1, 'strict_success': 0, 'raw_full': 1,
                         'raw_full_strict_false': 1, 'partial': 0, 'running': 1, 'error': 1,
                         'missing': 1, 'planned': 4, 'unresolved': 3})
        self.assertEqual([r['raw_reward'] for r in result['rows']], [1, None, None, None])
        self.assertFalse(result['rows'][0]['strict_success'])
        self.assertTrue(all(r['training_reward'] is None for r in result['rows']))
        self.assertEqual(result['provenance']['judge_revision'], 'unknown')
        self.assertEqual(result['provenance']['judge_implementation']['status'], 'unknown')
        self.assertEqual(result['identities']['task-0000']['historical_input_binding']['status'], 'unknown')
        for private in ('PRIVATE GRADER SOURCE', 'PRIVATE REPLY', 'PUBLIC INPUT'):
            self.assertNotIn(private, encode(result))

    def test_idempotence_and_validate(self):
        first = reconcile(self.root)
        self.assertEqual(encode(first), encode(reconcile(self.root)))
        self.assertEqual(first, validate(first, self.root))
        self.task['query'] = 'changed input'
        self.put('tasks.json', [self.task])
        with self.assertRaisesRegex(ValueError, 'Stale reconciliation'):
            validate(first, self.root)

    def test_wrong_session_rejected(self):
        for session in ('old-session', None, ''):
            with self.subTest(session=session):
                self.put(self.jp, {**self.judgment, 'attempt_session_id': session})
                with self.assertRaisesRegex(ValueError, 'stale judgment session'):
                    reconcile(self.root)

    def test_stale_grader_and_input_rejected(self):
        for key in ('grader_sha256', 'input_sha256'):
            with self.subTest(key=key):
                self.put(self.jp, {**self.judgment, key: 'old'})
                with self.assertRaisesRegex(ValueError, 'stale judgment'):
                    reconcile(self.root)

    def test_duplicate_keys_rejected(self):
        (self.root / self.jp).write_text('{"task_id": "first", "task_id": "second"}')
        with self.assertRaisesRegex(ValueError, 'Duplicate JSON key'):
            reconcile(self.root)

    def test_duplicate_planned_identity_rejected(self):
        self.put('tasks.json', [self.task, self.task])
        with self.assertRaisesRegex(ValueError, 'Duplicate task'):
            reconcile(self.root)

    def test_unplanned_and_identity_mismatch_rejected(self):
        self.put(self.jp, {**self.judgment, 'sample_index': 1})
        with self.assertRaisesRegex(ValueError, 'sample_index identity mismatch'):
            reconcile(self.root)
        self.put(self.jp, self.judgment)
        self.put('judgments/grade/unplanned.json', self.judgment)
        with self.assertRaisesRegex(ValueError, 'Unplanned artifact'):
            reconcile(self.root)

    def test_legacy_contract_is_unknown_not_a_mismatch(self):
        legacy = {k: v for k, v in self.judgment.items() if k not in ('trajectory_contract', 'backend')}
        self.put(self.jp, legacy)
        row = reconcile(self.root)['rows'][0]
        self.assertEqual(row['resolution'], 'valid')
        self.assertEqual(row['trajectory_contract_binding']['status'], 'unknown')
        self.assertEqual(row['backend_binding']['status'], 'unknown')

    def test_stale_contract_and_invalid_score_rejected(self):
        self.put(self.jp, {**self.judgment, 'trajectory_contract': 'old'})
        with self.assertRaisesRegex(ValueError, 'contract mismatch'):
            reconcile(self.root)
        for reward in (True, float('nan'), '1'):
            self.put(self.jp, {**self.judgment, 'grade_report': {'reward': reward, 'success': True}})
            with self.assertRaisesRegex(ValueError, 'finite numeric reward'):
                reconcile(self.root)

    def test_old_implementation_and_settings_attestations_rejected(self):
        for key in ('judge_implementation_sha256', 'judge_settings_sha256'):
            with self.subTest(key=key):
                self.put(self.jp, {**self.judgment, key: 'old'})
                with self.assertRaisesRegex(ValueError, 'stale judgment'):
                    reconcile(self.root)

    def test_implementation_change_invalidates_snapshot(self):
        self.put('judgments/grade/implementation/synthetic.json', {'version': 1})
        first = reconcile(self.root)
        self.put('judgments/grade/implementation/synthetic.json', {'version': 2})
        with self.assertRaisesRegex(ValueError, 'Stale reconciliation'):
            validate(first, self.root)

    def test_planned_artifact_created_during_check_is_rejected(self):
        bundle = reconcile(self.root)
        original = reconciliation.source_paths
        calls = 0

        def paths(root, judge_root):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.put('attempts/task-0000__solver__003.json', {
                    'task_id': 'task-0000', 'solver': 'solver', 'sample_index': 3,
                    'session_id': 'new-session', 'status': 'running'})
            return original(root, judge_root)

        with patch.object(reconciliation, 'source_paths', paths):
            with self.assertRaisesRegex(ValueError, 'membership changed'):
                validate(bundle, self.root)

    def test_cli_never_overwrites_source_or_existing_output(self):
        with patch('sys.argv', ['reconcile', str(self.root), '--output', str(self.root / 'new.json')]):
            with self.assertRaisesRegex(ValueError, 'outside the source'):
                reconciliation.main()
        with tempfile.TemporaryDirectory() as destination:
            target = Path(destination) / 'scores.json'
            argv = ['reconcile', str(self.root), '--output', str(target)]
            with patch('sys.argv', argv), contextlib.redirect_stdout(io.StringIO()):
                reconciliation.main()
            original = target.read_bytes()
            with patch('sys.argv', argv):
                with self.assertRaisesRegex(ValueError, 'already exists'):
                    reconciliation.main()
            self.assertEqual(target.read_bytes(), original)
            with patch('sys.argv', ['reconcile', str(self.root), '--check', str(target)]):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    reconciliation.main()
                self.assertIn('PASS', output.getvalue())

    def test_payload_tampering_rejected(self):
        result = reconcile(self.root)
        result['rows'][0]['raw_reward'] = 0
        with self.assertRaisesRegex(ValueError, 'payload changed'):
            validate(result, self.root)


if __name__ == '__main__':
    unittest.main()

import json
import asyncio
from types import SimpleNamespace
import pytest
from concurrent.futures import ThreadPoolExecutor

from src.utils.mapping import deep_merge_extra_body, redacted_effective_request_config
from src.utils.run_metadata import merge_run_metadata, read_run_metadata
from src.utils.telemetry import DurableLedgerWriter
from src.rollout.slime.consumption_ledger import ConsumptionRecord, UpdateReceipt, append_record, validate_ledger


def test_merge_and_redaction():
    base = {'chat_template_kwargs': {'thinking': True, 'other': 1}}
    assert deep_merge_extra_body(base, {'chat_template_kwargs': {'thinking': False}}) == {
        'chat_template_kwargs': {'thinking': False, 'other': 1}}
    assert base['chat_template_kwargs']['thinking'] is True
    assert redacted_effective_request_config({'api_key': 'secret', 'nested': {'password': 'x'}}) == {'nested': {}}


def test_thinking_override():
    from src.gen import Gen, GenConfig
    gen = SimpleNamespace(config=GenConfig(model='deepseek-hpc4', reasoning_effort='none'))
    assert Gen._load_model_setting(gen).extra_body['chat_template_kwargs']['thinking'] is False
    gen.config.extra_body = {'enable_thinking': True}
    with pytest.raises(ValueError, match='conflicts'):
        Gen._load_model_setting(gen)


def test_recovery_finally(tmp_path, monkeypatch):
    from src.eval.toolagent import run
    from src.eval.toolagent.core.storage import write
    write(tmp_path / 'manifest.json', {'config': {'solvers': [], 'judge_modes': []}, 'planned_attempts': 0})
    write(tmp_path / 'tasks.json', [])
    async def interrupted(*args, **kwargs):
        raise asyncio.CancelledError()
    monkeypatch.setattr(run, '_execute', interrupted)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(run.execute(tmp_path))
    bundle = json.loads((tmp_path / 'results.json').read_text())
    assert bundle['projection_status'] == 'partial_recovered'
    assert len(bundle['evidence_digest']) == 64


def test_concurrent_metadata(tmp_path):
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i: merge_run_metadata(tmp_path, **{str(i): i}), range(40)))
    assert len(read_run_metadata(tmp_path)) == 40
    assert not list(tmp_path.glob('*.tmp.*'))


def test_request_journal(tmp_path):
    path = tmp_path / 'requests.jsonl'
    writer = DurableLedgerWriter(path)
    writer.request_started('a', retry_parent_id=None)
    writer.request_finished('a', status='cancelled')
    writer.event(run_id='r', transition='done')
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert rows[1]['usage_status'] == 'unknown'
    assert rows[1]['usage'] is None


def test_consumption_receipts(tmp_path):
    path = tmp_path / 'consumption.jsonl'
    append_record(path, ConsumptionRecord(ordered_group_members=['b', 'a']))
    append_record(path, UpdateReceipt('update', 'dispatched'))
    before = path.read_bytes()
    assert validate_ledger(path)[0]['ordered_group_members'] == ['b', 'a']
    assert path.read_bytes() == before

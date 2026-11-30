"""Opt-in training consumption receipts; never infer optimizer completion."""
import hashlib
import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from src.utils.mapping import redacted_effective_request_config
from src.utils.telemetry import DurableLedgerWriter


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


@dataclass
class ConsumptionRecord:
    consumption_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    sample_id: str = ''
    ordered_group_members: list = field(default_factory=list)
    remove_sample: bool = False
    termination_reason: str | None = None
    effective_args_sha256: str = ''
    score_breakdown: dict = field(default_factory=dict)
    export_row_sha256: str | None = None


@dataclass
class UpdateReceipt:
    update_id: str
    status: str
    ordered_consumption_ids: list = field(default_factory=list)
    batch_sha256: str | None = None
    checkpoint_sha256: str | None = None

    def __post_init__(self):
        if self.status not in {'dispatched', 'optimizer_completed', 'failed'}:
            raise ValueError('Invalid update receipt status')


def append_record(path, record):
    payload = redacted_effective_request_config(asdict(record))
    payload['record_type'] = type(record).__name__
    payload['record_sha256'] = digest(payload)
    DurableLedgerWriter(path).append(payload)


def validate_ledger(path):
    records = []
    for line in Path(path).read_text().splitlines():
        record = json.loads(line)
        expected = record.pop('record_sha256')
        if digest(record) != expected:
            raise ValueError('Receipt hash mismatch')
        if record['record_type'] == 'UpdateReceipt':
            UpdateReceipt(**{k: v for k, v in record.items() if k != 'record_type'})
        records.append(dict(record, record_sha256=expected))
    return records


def record_group(args, samples, rewards):
    path = getattr(args, 'consumption_ledger_path', None) or os.getenv('SLIME_CONSUMPTION_LEDGER_PATH')
    members = [str(getattr(s, 'index', i)) for i, s in enumerate(samples)]
    groups = [getattr(s, 'group_index', None) for s in samples]
    groups = [group if group is not None else i // getattr(args, 'n_samples_per_prompt', 1)
              for i, group in enumerate(groups)]
    for i, (sample, value) in enumerate(zip(samples, rewards)):
        reward = sample.reward if isinstance(sample.reward, dict) else {}
        breakdown = reward.setdefault('score_breakdown', {})
        breakdown.update(group_reward=value, advantage=None)
        if path:
            append_record(path, ConsumptionRecord(
                sample_id=members[i], ordered_group_members=[member for j, member in enumerate(members) if groups[j] == groups[i]],
                remove_sample=sample.remove_sample,
                termination_reason=(sample.metadata or {}).get('termination_reason'),
                effective_args_sha256=digest(redacted_effective_request_config(vars(args))),
                score_breakdown=breakdown))

"""Work accounting distinguishes the cached account lookup from stateful bank operations."""
import json

import pytest

from src.gen.env_gen.checks import is_read_tool
from src.gen.query_gen.complexity import reference_profile


@pytest.mark.parametrize("serialized", [False, True])
def test_plaid_profile_excludes_cached_reads_but_counts_sync_refresh_and_verification(serialized):
    calls = [
        ("accounts_get", {"item_id": "item-123"}),
        ("get_balance", {"item_id": "item-123", "live": False}),
        ("transactions_sync", {"item_id": "item-123", "count": 100}),
        ("refresh_balance", {"item_id": "item-123", "account_ids": ["acct-123"]}),
        ("verify_micro_deposits", {"verification_id": "verification-123", "amounts": ["0.07", "0.15"]}),
    ]
    trajectory = [{"role": "assistant", "tools": [
        {"name": f"plaidopenbankingdesk_{name}", "arguments": json.dumps(arguments) if serialized else arguments}
        for name, arguments in calls
    ]}]

    assert reference_profile(trajectory) == {"calls": 5, "writes": 3, "write_values": 7}


def test_cached_endpoint_exception_keeps_declared_writer_override_and_other_operations():
    assert is_read_tool("accounts_get")
    assert not is_read_tool("accounts_get", frozenset({"accounts_get"}))
    for name in ("transactions_sync", "refresh_balance", "accounts_update", "check_in"):
        assert not is_read_tool(name)


from envs.tools.RangelandGrazingDesk import RangelandGrazingDesk
import json
from copy import deepcopy
from datetime import datetime

import pytest

from src.gen.lifecycle.runtime import replay_author_calls
from src.tools.tool_manager import ToolManager
from src.tools.world_author import WorldAuthor, materialize_seed_states


ENVIRONMENTS = (
    "HistoricalTheologyManuscriptDesk",
    "JournalProductionRightsTracker",
    "CommunityMediationPortal",
)


@pytest.fixture(scope="module")
def manager():
    manager = ToolManager(builtin_config_path="")
    for name in ENVIRONMENTS:
        assert manager.register_server(name, f"envs/tools/{name}.py")
    return manager


def test_defaults_are_isolated_and_authorable(manager):
    for name in ENVIRONMENTS:
        first = manager.default_world(name)
        second = manager.default_world(name)
        assert first == second
        if isinstance(first.get("counters"), dict):
            first["counters"][next(iter(first["counters"]), "probe")] = 999999
        assert second == manager.default_world(name)
        WorldAuthor(manager, {name: second}, [name], "seed")


def test_generated_insert_counter_replays(manager):
    name = "HistoricalTheologyManuscriptDesk"
    baseline = manager.default_world(name)
    author = WorldAuthor(manager, {name: baseline}, [name], "seed")
    row = deepcopy(baseline["correspondence_messages"]["4180"])
    row["message_id"] = 4200
    row["message_uuid"] = "198db4cf-6660-492e-b6b8-1270de4bd078"
    edits = [{"env": name, "op": "upsert", "path": "/correspondence_messages", "key": "4200", "value": row}]
    author.apply(edits)
    calls = [{"name": "author_apply_changes", "mode": "seed", "envs": [name], "arguments": {"edits": edits}}]
    assert replay_author_calls(manager, {name: baseline}, calls, mode="seed", envs=[name]) == author.state
    assert author.state[name]["counters"]["message_id"] == 4201


def test_identity_console_default_history_is_temporally_coherent():
    name = "IdentityGovernanceProvisioningConsole"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    state = manager.default_world(name)
    now = datetime.fromisoformat(state["current_time"].replace("Z", "+00:00"))

    for session in state["provisioning_sessions"].values():
        start = datetime.fromisoformat(session["scheduled_start"].replace("Z", "+00:00"))
        if session["status"] == "inProgress":
            end = datetime.fromisoformat(session["scheduled_end"].replace("Z", "+00:00"))
            assert start <= now <= end
        if session["status"] in {"completed", "completedWithErrors"}:
            completed = datetime.fromisoformat(session["completed_at"].replace("Z", "+00:00"))
            assert start <= completed <= now

    for assignment in state["role_assignments"].values():
        if assignment["status"] != "granted":
            continue
        start = datetime.fromisoformat(assignment["start_date_time"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(assignment["end_date_time"].replace("Z", "+00:00"))
        assert start <= now <= end

    verification = state["access_verifications"]["av-0001"]
    assert datetime.fromisoformat(
        verification["created_at"].replace("Z", "+00:00")
    ) <= now
    assert verification["findings_count"] == len(state["verification_findings"])
    counted = {
        key: sum(
            finding["variance_type"] == key
            for finding in state["verification_findings"].values()
        )
        for key in verification["variance_counts"]
    }
    assert verification["variance_counts"] == counted


def test_identity_console_change_window_has_read_only_lookup():
    name = "IdentityGovernanceProvisioningConsole"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    baseline = manager.default_world(name)
    window_id = next(iter(baseline["change_windows"]))
    client_id = f"{name}-change-window-read"
    manager.get_or_create_client(client_id, baseline)

    result = json.loads(manager.call_tool(
        client_id,
        "identitygovernanceprovisioningconsole_get_change_window",
        json.dumps({"number": baseline["change_windows"][window_id]["number"]}),
    ))

    assert result["id"] == window_id
    assert manager.close_client(client_id) == baseline


def test_identity_console_access_verifications_are_publicly_discoverable():
    name = "IdentityGovernanceProvisioningConsole"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    baseline = manager.default_world(name)
    verification = baseline["access_verifications"]["av-0001"]
    session = baseline["provisioning_sessions"][verification["session_id"]]
    client_id = f"{name}-verification-list"
    manager.get_or_create_client(client_id, baseline)

    result = json.loads(manager.call_tool(
        client_id,
        "identitygovernanceprovisioningconsole_list_access_verifications",
        json.dumps({
            "session_id": verification["session_id"],
            "status": ["completed"],
        }),
    ))

    assert [row["id"] for row in result["value"]] == ["av-0001"]
    assert result["value"][0]["session_display_name"] == session["display_name"]
    assert result["value"][0]["variance_counts"] == verification["variance_counts"]
    assert manager.close_client(client_id) == baseline


def test_identity_console_rejects_expired_window_approval_and_scheduling():
    name = "IdentityGovernanceProvisioningConsole"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    cls = manager._servers[name]["tool_class"]
    world = cls(manager.default_world(name))
    approver = next(iter(world.config.accounts))

    expired = world.create_change_window(
        short_description="Expired approval",
        change_type="normal",
        planned_start="2026-08-25T12:10:00Z",
        planned_end="2026-08-25T13:00:00Z",
    )
    assert "error" not in expired
    assert "error" not in world.update_change_window(
        change_window_id=expired["id"],
        target_state="assess",
    )
    before = deepcopy(world.config.change_windows[expired["id"]].model_dump())
    world.config.current_time = "2026-08-25T14:00:00Z"

    approval = world.update_change_window(
        change_window_id=expired["id"],
        target_state="authorize",
        approval="approved",
        approved_by=approver,
    )

    assert approval["error"]["details"][0]["code"] == "WindowExpired"
    assert world.config.change_windows[expired["id"]].model_dump() == before

    world.config.current_time = "2026-08-25T12:00:00Z"
    scheduled = world.create_change_window(
        short_description="Expired scheduling",
        change_type="normal",
        planned_start="2026-08-25T12:10:00Z",
        planned_end="2026-08-25T13:00:00Z",
    )
    assert "error" not in scheduled
    assert "error" not in world.update_change_window(
        change_window_id=scheduled["id"],
        target_state="assess",
    )
    assert "error" not in world.update_change_window(
        change_window_id=scheduled["id"],
        target_state="authorize",
        approval="approved",
        approved_by=approver,
    )
    before = deepcopy(world.config.change_windows[scheduled["id"]].model_dump())
    world.config.current_time = "2026-08-25T14:00:00Z"

    result = world.update_change_window(
        change_window_id=scheduled["id"],
        target_state="scheduled",
    )

    assert result["error"]["details"][0]["code"] == "WindowExpired"
    assert world.config.change_windows[scheduled["id"]].model_dump() == before


def test_identity_console_verification_readiness_exposes_clock_blocker():
    name = "IdentityGovernanceProvisioningConsole"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    cls = manager._servers[name]["tool_class"]
    world = cls(manager.default_world(name))
    session = next(
        row for row in world.config.provisioning_sessions.values()
        if row.status == "scheduled"
    )

    result = world.get_verification_readiness(session.id)

    assert result["ok"] is False
    assert result["reason"] == "blocked_by_clock"
    assert result["earliest_reachable_at"] == session.scheduled_start


def test_identity_console_live_assignments_honor_validity_interval():
    name = "IdentityGovernanceProvisioningConsole"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    cls = manager._servers[name]["tool_class"]
    world = cls(manager.default_world(name))
    assignment = next(
        row for row in world.config.role_assignments.values()
        if row.status == "granted" and row.action == "adminAssign"
    )
    resource_id = (
        assignment.role_id
        if assignment.resource_kind == "role"
        else assignment.entitlement_id
    )
    assignment.start_date_time = "2026-08-26T00:00:00Z"
    assignment.end_date_time = "2026-09-01T00:00:00Z"

    assert world._live_assignments_for(
        assignment.account_id,
        assignment.resource_kind,
        resource_id,
    ) == []


def test_identity_console_removal_requires_an_executable_matching_session():
    name = "IdentityGovernanceProvisioningConsole"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    baseline = manager.default_world(name)
    cls = manager._servers[name]["tool_class"]
    world = cls(deepcopy(baseline))
    assignment = next(
        row for row in world.config.role_assignments.values()
        if row.status == "granted"
    )
    resource_id = (
        assignment.role_id
        if assignment.resource_kind == "role"
        else assignment.entitlement_id
    )

    too_long = world.create_change_window(
        short_description="Invalid grant-lifetime window",
        change_type="normal",
        planned_start="2026-08-25T12:10:00Z",
        planned_end="2026-09-17T12:10:00Z",
    )
    assert too_long["error"]["details"][0]["code"] == "DurationExceeded"

    window = world.create_change_window(
        short_description="Test planned removal",
        change_type="normal",
        planned_start="2026-08-25T12:10:00Z",
        planned_end="2026-08-25T13:00:00Z",
    )
    assert "error" not in window
    assert "error" not in world.update_change_window(
        change_window_id=window["id"], target_state="assess",
    )
    assert "error" not in world.update_change_window(
        change_window_id=window["id"],
        target_state="authorize",
        approval="approved",
        approved_by=next(iter(world.config.accounts)),
    )
    assert "error" not in world.update_change_window(
        change_window_id=window["id"], target_state="scheduled",
    )
    session = world.create_provisioning_session(
        display_name="Test removal session",
        session_type="offboarding",
        change_window_id=window["id"],
        scheduled_start="2026-08-25T12:10:00Z",
        scheduled_end="2026-08-25T13:00:00Z",
        scope_account_ids=[assignment.account_id],
        planned_assignments=[{
            "account_id": assignment.account_id,
            "resource_kind": assignment.resource_kind,
            "resource_id": resource_id,
            "action": "adminRemove",
            "planned_start": "2026-08-25T12:10:00Z",
            "planned_end": "2026-08-25T13:00:00Z",
        }],
    )
    assert "error" not in session

    early = world.revoke_role_assignment(
        assignment_id=assignment.id,
        session_id=session["id"],
    )
    assert early["error"]["code"] == "ProvisioningSessionNotOpen"
    assert world.config.role_assignments[assignment.id].status == "granted"

    world.config.current_time = "2026-08-25T12:10:00Z"
    removed = world.revoke_role_assignment(
        assignment_id=assignment.id,
        session_id=session["id"],
    )
    assert removed["status"] == "revoked"
    assert removed["session_id"] == session["id"]
    assert removed["change_window_id"] == window["id"]
    assert removed["is_planned"] is True


def test_identity_console_seeded_window_advances_counter_before_public_create():
    name = "IdentityGovernanceProvisioningConsole"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    baseline = manager.default_world(name)
    cls = manager._servers[name]["tool_class"]

    probe = cls(deepcopy(baseline))
    seeded = probe.create_change_window(
        short_description="Seeded opening window",
        change_type="normal",
        planned_start="2026-08-25T12:10:00Z",
        planned_end="2026-08-25T13:00:00Z",
    )
    assert seeded["id"] == "chg-0041209"

    proposal = deepcopy(baseline)
    proposal["change_windows"][seeded["id"]] = seeded
    states, receipt = materialize_seed_states(manager, {name: proposal}, [name], baseline["current_time"])
    assert states[name]["counters"]["change"] == 41210
    assert receipt["automatic_counter_adjustments"][
        f"{name}/counters/change"
    ] == {"before": 41209, "after": 41210}

    world = cls(states[name])
    created = world.create_change_window(
        short_description="Public follow-up window",
        change_type="normal",
        planned_start="2026-08-25T14:10:00Z",
        planned_end="2026-08-25T15:00:00Z",
    )
    assert created["id"] == "chg-0041210"
    assert seeded["id"] in world.config.change_windows
    assert len(world.config.change_windows) == len(baseline["change_windows"]) + 2


def test_identity_console_public_allocator_skips_stale_counter_collision():
    name = "IdentityGovernanceProvisioningConsole"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    baseline = manager.default_world(name)
    cls = manager._servers[name]["tool_class"]

    probe = cls(deepcopy(baseline))
    seeded = probe.create_change_window(
        short_description="Existing collision",
        change_type="normal",
        planned_start="2026-08-25T12:10:00Z",
        planned_end="2026-08-25T13:00:00Z",
    )
    stale = probe.config.model_dump(mode="json")
    stale["counters"]["change"] = 41209
    world = cls(stale)

    created = world.create_change_window(
        short_description="Collision-safe allocation",
        change_type="normal",
        planned_start="2026-08-25T14:10:00Z",
        planned_end="2026-08-25T15:00:00Z",
    )
    assert created["id"] == "chg-0041210"
    assert world.config.change_windows[seeded["id"]].short_description == (
        "Existing collision"
    )


def test_identity_console_pending_grant_requires_resource_owner_approval():
    name = "IdentityGovernanceProvisioningConsole"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    cls = manager._servers[name]["tool_class"]
    world = cls(manager.default_world(name))
    role = next(row for row in world.config.roles.values() if row.requires_approval)
    owner_id = world.config.catalogs[role.catalog_id].owner_ids[0]
    recipient_id = next(account_id for account_id in world.config.accounts if account_id != owner_id)
    grant_justification = "Temporary privileged support coverage"

    assignment = world.assign_role(
        account_id=recipient_id,
        resource_kind="role",
        resource_id=role.id,
        justification=grant_justification,
        start_date_time="2026-08-25T12:30:00Z",
        end_date_time="2026-08-26T12:30:00Z",
    )
    assert assignment["status"] == "pendingApproval"

    missing = world.decide_role_assignment(
        assignment_id=assignment["id"],
        decision="approve",
    )
    assert missing["error"]["details"][0]["code"] == "MissingField"

    unauthorized_id = next(
        account_id
        for account_id in world.config.accounts
        if account_id not in world.config.catalogs[role.catalog_id].owner_ids
    )
    unauthorized = world.decide_role_assignment(
        assignment_id=assignment["id"],
        decision="approve",
        approver_id=unauthorized_id,
    )
    assert unauthorized["error"]["code"] == "AuthorizationDenied"

    approved = world.decide_role_assignment(
        assignment_id=assignment["id"],
        decision="approve",
        justification="Owner approved for the requested period",
        approver_id=owner_id,
    )
    assert approved["status"] == "granted"
    assert approved["approved_by"] == owner_id
    assert approved["justification"] == grant_justification


def test_identity_console_assign_role_rejects_unknown_requester():
    name = "IdentityGovernanceProvisioningConsole"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    cls = manager._servers[name]["tool_class"]
    world = cls(manager.default_world(name))
    role = next(row for row in world.config.roles.values() if not row.requires_approval)
    recipient_id = next(
        account_id
        for account_id, account in world.config.accounts.items()
        if account.status == "active"
    )
    before = deepcopy(world.config.model_dump(mode="json"))

    result = world.assign_role(
        account_id=recipient_id,
        resource_kind="role",
        resource_id=role.id,
        start_date_time="2026-08-25T12:30:00Z",
        end_date_time="2026-08-26T12:30:00Z",
        requested_by="701986",
    )

    assert result["error"]["details"][0]["code"] == "InvalidReference"
    assert world.config.model_dump(mode="json") == before


def test_access_request_read_tools_do_not_apply_time_rules():
    name = "AccessRequests"
    manager = ToolManager(builtin_config_path="")
    assert manager.register_server(name, f"envs/tools/{name}.py")
    cls = manager._servers[name]["tool_class"]
    world = cls(manager.default_world(name))
    world.config.current_time = "2027-01-01T00:00:00Z"
    request_id = next(iter(world.config.requests))
    approval_id = next(iter(world.config.approval_tasks))
    before = deepcopy(world.config.model_dump(mode="json"))

    world.list_requests()
    world.get_request(request_id)
    world.list_approvals()
    world.get_approval(approval_id)
    world.get_request_audit_trail(request_id)

    assert world.config.model_dump(mode="json") == before


def test_host_owns_explicit_counter_permissions(manager):
    name = "HistoricalTheologyManuscriptDesk"
    baseline = manager.default_world(name)
    author = WorldAuthor(manager, {name: baseline}, [name], "seed")
    with pytest.raises(ValueError, match="Protected change"):
        author.apply([{"env": name, "op": "replace", "path": "/counters/message_id", "value": 9999}])
    assert author.state == {name: baseline}


def test_community_case_allocator_does_not_overwrite_seeded_case(manager):
    name = "CommunityMediationPortal"
    baseline = manager.default_world(name)
    cls = manager._servers[name]["tool_class"]
    referral_ids = list(baseline["referrals"])

    # Produce one schema-valid intake bundle, then materialize it through Seed
    # without copying the public tool's runtime-owned counter.
    probe = cls(deepcopy(baseline))
    assert "error" not in probe.accept_referral(
        referral_ids[0],
        county="Hennepin",
        program="community_mediation",
        assigned_coordinator="coordinator",
    )
    produced = probe.config.model_dump(mode="json")
    for collection in ("cases", "parties", "deadlines"):
        for row in produced[collection].values():
            row["external_id"] = None

    edits = []
    for path, spec in manager.authoring_policy(name)["collections"].items():
        collection = path.lstrip("/")
        for key, row in produced.get(collection, {}).items():
            if row != baseline.get(collection, {}).get(key):
                edits.append({
                    "env": name,
                    "op": "upsert",
                    "path": path,
                    "key": key,
                    "value": row,
                })
    author = WorldAuthor(manager, {name: baseline}, [name], "seed")
    author.apply(edits)
    assert "case_no_2026" not in author.state[name]["counters"]

    world = cls(author.state[name])
    result = world.accept_referral(
        referral_ids[1],
        county="Hennepin",
        program="community_mediation",
        assigned_coordinator="coordinator",
    )

    assert "error" not in result
    assert len(world.config.cases) == 2
    assert {case.case_number for case in world.config.cases.values()} == {
        "CMC-2026-0001",
        "CMC-2026-0002",
    }


def test_domain_hook_rejects_invalid_foreign_key(manager):
    name = "HistoricalTheologyManuscriptDesk"
    baseline = manager.default_world(name)
    author = WorldAuthor(manager, {name: baseline}, [name], "seed")
    row = deepcopy(baseline["correspondence_messages"]["4180"])
    row["message_id"] = 4200
    row["message_uuid"] = "198db4cf-6660-492e-b6b8-1270de4bd078"
    row["thread_ref"] = 999999
    with pytest.raises(ValueError, match=f"^{name} invariant check failed: ValueError: .*unknown submission") as caught:
        author.apply([{"env": name, "op": "upsert", "path": "/correspondence_messages", "key": "4200", "value": row}])
    assert isinstance(caught.value.__cause__, ValueError) # The hook's own traceback stays chained
    assert author.state == {name: baseline}


def _grazing_permit(number):
    return {
        "permit_id": "prm-1", "permit_number": number, "permittee_id": "pty-010",
        "base_property_id": "bp-001", "effective_date": "2026-06-01",
    }


def test_imported_office_number_keeps_identity_and_allows_public_creation():
    supplied = {"permits": {"prm-1": _grazing_permit("CO-05201")}, "permit_seq": 6000}
    original = deepcopy(supplied)
    desk = RangelandGrazingDesk(supplied)
    result = desk.create_permit("pty-010", "bp-001", effective_date="2026-06-01")
    assert "error" not in result
    assert desk.config.permits["prm-1"].permit_number == "CO-05201"
    assert desk.config.permits["prm-2"].permit_number == "0006001"
    assert supplied == original


def test_numeric_serial_floor_and_persisted_counter_survive_client_reopen():
    desk = RangelandGrazingDesk({"permits": {"prm-1": _grazing_permit("0009000")}, "permit_seq": 451})
    assert desk.config.permit_seq == 9000
    desk.create_permit("pty-010", "bp-001", effective_date="2026-06-01")
    desk.config.permit_seq = 9500
    reopened = RangelandGrazingDesk(desk.config.model_dump())
    result = reopened.create_permit("pty-010", "bp-001", effective_date="2026-06-01")
    assert "error" not in result
    assert reopened.config.permits["prm-3"].permit_number == "0009501"

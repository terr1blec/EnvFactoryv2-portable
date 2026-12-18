"""MigrationRunner: versioned SQL change requests and execution approvals.

Release-manager change registry for Kestrel Freight's isolated SQLite release lab.
This member never opens, executes against, or inspects a database.
"""

import hashlib
import re
from typing import Dict, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPENING_CLOCK = "2026-07-20T14:00:00+00:00"

CHANGE_STATUS_VALUES = ("submitted", "approved", "approval_withdrawn", "held", "released")
APPROVAL_STATUS_VALUES = ("active", "withdrawn", "superseded")
RELEASE_STATE_VALUES = ("pending", "not_released", "released")
SITE_CODE_VALUES = ("NTH", "SOU", "EAS")
DECISION_VALUES = ("hold", "release")
FORBIDDEN_KEYWORDS = ("ATTACH", "DETACH", "BEGIN", "COMMIT", "ROLLBACK", "SAVEPOINT")

ChangeStatus = Literal["submitted", "approved", "approval_withdrawn", "held", "released"]
ApprovalStatus = Literal["active", "withdrawn", "superseded"]
ReleaseState = Literal["pending", "not_released", "released"]
SiteCode = Literal["NTH", "SOU", "EAS"]
DecisionValue = Literal["hold", "release"]


def _sha256(text: str) -> str:
    """Lowercase hex SHA-256 over the UTF-8 bytes of the stored SQL text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def version_key(change_id: str, version: int) -> str:
    """Composite record key for one stored change-request version."""
    return f"{change_id}#{version}"


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


SQL_CR198_V1 = "CREATE INDEX idx_dispatch_orders_depot ON dispatch_orders (depot_id);"
SQL_CR203_V1 = "CREATE INDEX idx_dispatch_orders_status ON dispatch_orders (status);"
SQL_CR204_V1 = "\n".join(
    [
        "CREATE TABLE dispatch_orders_v2 (",
        "  order_id TEXT PRIMARY KEY,",
        "  depot_id TEXT NOT NULL REFERENCES depots(depot_id),",
        "  customer_ref TEXT NOT NULL,",
        "  dispatched_on TEXT,",
        "  total_pence INTEGER NOT NULL,",
        "  status TEXT NOT NULL CHECK (status IN ('paid','open','void','cancelled'))",
        ");",
        "INSERT INTO dispatch_orders_v2 (order_id, depot_id, customer_ref, dispatched_on, total_pence, status) SELECT order_id, depot_id, customer_ref, dispatched_on, total_pence, status FROM dispatch_orders WHERE status = 'paid';",
        "INSERT INTO dispatch_orders_v2 (order_id, depot_id, customer_ref, dispatched_on, total_pence, status) SELECT order_id, depot_id, customer_ref, dispatched_on, total_pence, status FROM dispatch_orders WHERE status = 'cancelled';",
    ]
)


class ChangeRequest(BaseModel):
    change_id: str = Field(description="Stable business key, e.g. CR-204; immutable.")
    title: str = Field(description="Short human label shown in list pages.")
    site_code: SiteCode = Field(description="Depot scope: NTH, SOU or EAS.")
    base_revision: int = Field(description="Revision the change expects the database to already be at.")
    target_revision: int = Field(description="Revision the change produces; lab convention base+1.")
    trial_window_start: str = Field(description="ISO 8601 instant with offset (Europe/London).")
    trial_window_end: str = Field(description="ISO 8601 instant with offset (Europe/London).")
    current_version: int = Field(ge=1, description="Highest stored version of this change.")
    status: ChangeStatus = Field(description="Lifecycle status of the change request.")
    current_approval_id: Optional[str] = Field(default=None, description="Approval that is current right now, or null.")
    release_state: ReleaseState = Field(default="pending", description="pending, not_released or released.")
    submitted_at: str = Field(description="ISO 8601 UTC timestamp of first submission.")
    updated_at: str = Field(description="ISO 8601 UTC timestamp of the last mutation.")


class ChangeRequestVersion(BaseModel):
    version_key: str = Field(description="Composite key '<change_id>#<version>'.")
    change_id: str = Field(description="Owning change request.")
    version: int = Field(ge=1, description="1-based sequence within the change.")
    sql_text: str = Field(description="Exact statements, stored verbatim and returned byte-identically.")
    sql_sha256: str = Field(description="Lowercase hex SHA-256 over the UTF-8 bytes of sql_text.")
    change_note: str = Field(description="Why this version was stored.")
    supersedes_version: Optional[int] = Field(default=None, description="Version this one replaces, or null.")
    created_at: str = Field(description="ISO 8601 UTC timestamp when the version was stored.")


class ExecutionApproval(BaseModel):
    approval_id: str = Field(description="APR-<change number>-<two digit sequence>, e.g. APR-204-01.")
    change_id: str = Field(description="The change this approval authorizes.")
    change_version: int = Field(description="Version number that was current when the approval was issued.")
    base_revision: int = Field(description="Copy of the change base revision at issue time.")
    target_revision: int = Field(description="Copy of the change target revision at issue time.")
    sql_sha256: str = Field(description="Digest of the approved version's SQL text.")
    status: ApprovalStatus = Field(description="active, withdrawn or superseded.")
    issued_at: str = Field(description="ISO 8601 UTC timestamp from the environment clock.")
    note: Optional[str] = Field(default=None, description="Optional justification supplied at approval.")
    ended_at: Optional[str] = Field(default=None, description="When the approval stopped being active.")
    end_reason: Optional[str] = Field(default=None, description="Withdrawal reason or supersede marker.")
    superseded_by_approval_id: Optional[str] = Field(default=None, description="Replacement approval after a revision.")


class ReleaseDecision(BaseModel):
    decision_id: str = Field(description="DEC-<change number>-<two digit sequence>, e.g. DEC-204-01.")
    change_id: str = Field(description="The change decided on.")
    decision: DecisionValue = Field(description="hold or release.")
    audit_ref: str = Field(description="Opaque downstream evidence reference, stored verbatim.")
    note: Optional[str] = Field(default=None, description="Optional manager note.")
    decided_at: str = Field(description="ISO 8601 UTC timestamp from the environment clock.")


def _seed_change_requests() -> Dict[str, ChangeRequest]:
    rows = [
        ChangeRequest(
            change_id="CR-198",
            title="Add dispatch depot index",
            site_code="NTH",
            base_revision=16,
            target_revision=17,
            trial_window_start="2026-07-13T15:00:00+01:00",
            trial_window_end="2026-07-13T16:00:00+01:00",
            current_version=1,
            status="released",
            current_approval_id=None,
            release_state="released",
            submitted_at="2026-07-13T14:30:00+00:00",
            updated_at="2026-07-13T15:40:00+01:00",
        ),
        ChangeRequest(
            change_id="CR-203",
            title="Eastfield dispatch order index",
            site_code="EAS",
            base_revision=17,
            target_revision=18,
            trial_window_start="2026-07-20T11:00:00+01:00",
            trial_window_end="2026-07-20T12:00:00+01:00",
            current_version=1,
            status="approval_withdrawn",
            current_approval_id=None,
            release_state="pending",
            submitted_at="2026-07-20T08:40:00+00:00",
            updated_at="2026-07-20T09:10:00+00:00",
        ),
        ChangeRequest(
            change_id="CR-204",
            title="Northgate dispatch order v2 schema and backfill",
            site_code="NTH",
            base_revision=17,
            target_revision=18,
            trial_window_start="2026-07-20T15:00:00+01:00",
            trial_window_end="2026-07-20T16:00:00+01:00",
            current_version=1,
            status="submitted",
            current_approval_id=None,
            release_state="pending",
            submitted_at="2026-07-20T13:05:00+00:00",
            updated_at="2026-07-20T13:05:00+00:00",
        ),
    ]
    return {row.change_id: row for row in rows}


def _seed_versions() -> Dict[str, ChangeRequestVersion]:
    specs = [
        ("CR-198", 1, SQL_CR198_V1, "initial candidate", "2026-07-13T14:30:00+00:00"),
        (
            "CR-203",
            1,
            SQL_CR203_V1,
            "initial candidate",
            "2026-07-20T08:40:00+00:00",
        ),
        (
            "CR-204",
            1,
            SQL_CR204_V1,
            "initial candidate",
            "2026-07-20T13:05:00+00:00",
        ),
    ]
    rows = [
        ChangeRequestVersion(
            version_key=version_key(change_id, version),
            change_id=change_id,
            version=version,
            sql_text=sql_text,
            sql_sha256=_sha256(sql_text),
            change_note=change_note,
            supersedes_version=None,
            created_at=created_at,
        )
        for change_id, version, sql_text, change_note, created_at in specs
    ]
    return {row.version_key: row for row in rows}


def _seed_approvals() -> Dict[str, ExecutionApproval]:
    rows = [
        ExecutionApproval(
            approval_id="APR-198-01",
            change_id="CR-198",
            change_version=1,
            base_revision=16,
            target_revision=17,
            sql_sha256=_sha256(SQL_CR198_V1),
            status="active",
            issued_at="2026-07-13T15:20:00+01:00",
            note="approved for Northgate depot index rollout",
        ),
        ExecutionApproval(
            approval_id="APR-203-01",
            change_id="CR-203",
            change_version=1,
            base_revision=17,
            target_revision=18,
            sql_sha256=_sha256(SQL_CR203_V1),
            status="withdrawn",
            issued_at="2026-07-20T09:00:00+00:00",
            note="trial for Eastfield index",
            ended_at="2026-07-20T09:10:00+00:00",
            end_reason="superseded by a narrower depot scope",
        ),
    ]
    return {row.approval_id: row for row in rows}


def _seed_decisions() -> Dict[str, ReleaseDecision]:
    rows = [
        ReleaseDecision(
            decision_id="DEC-198-01",
            change_id="CR-198",
            decision="release",
            audit_ref="AUD-198-01",
            note="deployed to Northgate at revision 17",
            decided_at="2026-07-13T15:40:00+01:00",
        )
    ]
    return {row.decision_id: row for row in rows}


AUTHORING_POLICY = {
    "seed": ["/change_requests", "/versions", "/approvals", "/release_decisions"],
    "advance": [],
    "protected": [
        "/change_requests/*/change_id",
        "/versions/*/version_key",
        "/approvals/*/approval_id",
        "/release_decisions/*/decision_id",
    ],
    "collections": {
        "/change_requests": {"key": "change_id"},
        "/versions": {"key": "version_key"},
        "/approvals": {"key": "approval_id"},
        "/release_decisions": {"key": "decision_id"},
    },
}


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_CLOCK, description="Environment clock, ISO 8601 with offset.")
    change_requests: Dict[str, ChangeRequest] = Field(default_factory=_seed_change_requests)
    versions: Dict[str, ChangeRequestVersion] = Field(default_factory=_seed_versions)
    approvals: Dict[str, ExecutionApproval] = Field(default_factory=_seed_approvals)
    release_decisions: Dict[str, ReleaseDecision] = Field(default_factory=_seed_decisions)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authored states (path policy is host-owned)."""
    try:
        state = MainModel(**after)
    except Exception as exc:  # noqa: BLE001 - surface a readable authoring error
        raise ValueError(f"authored state does not validate: {exc}")

    for key, ver in state.versions.items():
        expected = version_key(ver.change_id, ver.version)
        if key != expected:
            raise ValueError(
                f"version record {key}: field version_key must be '{expected}' for change {ver.change_id} version {ver.version}"
            )
        if _sha256(ver.sql_text) != ver.sql_sha256:
            raise ValueError(
                f"version record {key}: field sql_sha256 does not match the SHA-256 of the stored sql_text"
            )
        if ver.supersedes_version is not None and version_key(ver.change_id, ver.supersedes_version) not in state.versions:
            raise ValueError(
                f"version record {key}: field supersedes_version {ver.supersedes_version} has no version record for change {ver.change_id}"
            )

    for cid, chg in state.change_requests.items():
        if chg.change_id != cid:
            raise ValueError(f"change request record {cid}: field change_id must be '{cid}'")
        if version_key(cid, chg.current_version) not in state.versions:
            raise ValueError(
                f"change request {cid}: field current_version {chg.current_version} has no version record; store {version_key(cid, chg.current_version)}"
            )
        if chg.current_approval_id:
            appr = state.approvals.get(chg.current_approval_id)
            if appr is None or appr.change_id != cid or appr.status != "active":
                raise ValueError(
                    f"change request {cid}: field current_approval_id '{chg.current_approval_id}' must name an active approval of {cid}"
                )

    for aid, appr in state.approvals.items():
        if appr.approval_id != aid:
            raise ValueError(f"approval record {aid}: field approval_id must be '{aid}'")
        if appr.change_id not in state.change_requests:
            raise ValueError(
                f"approval record {aid}: field change_id '{appr.change_id}' has no change request"
            )
        if version_key(appr.change_id, appr.change_version) not in state.versions:
            raise ValueError(
                f"approval record {aid}: field change_version {appr.change_version} has no version record for change {appr.change_id}"
            )

    for did, dec in state.release_decisions.items():
        if dec.decision_id != did:
            raise ValueError(f"release decision record {did}: field decision_id must be '{did}'")
        if dec.change_id not in state.change_requests:
            raise ValueError(
                f"release decision record {did}: field change_id '{dec.change_id}' has no change request"
            )


class MigrationRunner:
    """Release-manager change registry; never opens a database."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _err(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _change(self, change_id: str) -> Optional[ChangeRequest]:
        return self.config.change_requests.get(change_id)

    def _current_version(self, change: ChangeRequest) -> Optional[ChangeRequestVersion]:
        return self.config.versions.get(version_key(change.change_id, change.current_version))

    def _seq_suffix(self, identifier: str) -> int:
        tail = identifier.rsplit("-", 1)[-1]
        return int(tail) if tail.isdigit() else 0

    def _approvals_for(self, change_id: str):
        rows = [a for a in self.config.approvals.values() if a.change_id == change_id]
        return sorted(rows, key=lambda a: (self._seq_suffix(a.approval_id), a.approval_id))

    def _decisions_for(self, change_id: str):
        rows = [d for d in self.config.release_decisions.values() if d.change_id == change_id]
        return sorted(rows, key=lambda d: (self._seq_suffix(d.decision_id), d.decision_id))

    def _approval_current(self, change: ChangeRequest) -> bool:
        if change.status != "approved" or not change.current_approval_id:
            return False
        approval = self.config.approvals.get(change.current_approval_id)
        if approval is None or approval.change_id != change.change_id or approval.status != "active":
            return False
        current = self._current_version(change)
        if current is None:
            return False
        return approval.sql_sha256 == current.sql_sha256

    def _guard_sql(self, text: str):
        stripped = text.strip()
        if not stripped:
            return ("empty_text", "sql_text must contain at least one terminated statement", "sql_text")
        if not stripped.endswith(";"):
            return (
                "sql_not_terminated",
                "sql_text must end with ';' so at least one complete statement is stored",
                "sql_text",
            )
        pattern = r"(?i)\b(" + "|".join(FORBIDDEN_KEYWORDS) + r")\b"
        match = re.search(pattern, text)
        if match:
            keyword = match.group(1).upper()
            return (
                "forbidden_statement",
                f"sql_text must not contain {keyword}; MigrationDB owns the transaction envelope",
                "sql_text",
            )
        if "_revision_ledger" in text:
            return (
                "forbidden_ledger_reference",
                "sql_text must not reference _revision_ledger; MigrationDB owns the revision ledger",
                "sql_text",
            )
        return None

    def _next_approval_id(self, change_id: str) -> str:
        number = change_id.rsplit("-", 1)[-1]
        used = [a for a in self.config.approvals.values() if a.change_id == change_id]
        seq = max([self._seq_suffix(a.approval_id) for a in used], default=0) + 1
        while True:
            candidate = f"APR-{number}-{seq:02d}"
            if candidate not in self.config.approvals:
                return candidate
            seq += 1

    def _next_decision_id(self, change_id: str) -> str:
        number = change_id.rsplit("-", 1)[-1]
        used = [d for d in self.config.release_decisions.values() if d.change_id == change_id]
        seq = max([self._seq_suffix(d.decision_id) for d in used], default=0) + 1
        while True:
            candidate = f"DEC-{number}-{seq:02d}"
            if candidate not in self.config.release_decisions:
                return candidate
            seq += 1

    def _version_public(self, version: ChangeRequestVersion) -> dict:
        return {
            "version": version.version,
            "sql_sha256": version.sql_sha256,
            "change_note": version.change_note,
            "supersedes_version": version.supersedes_version,
            "created_at": version.created_at,
        }

    def _approval_public(self, approval: ExecutionApproval) -> dict:
        return {
            "approval_id": approval.approval_id,
            "change_id": approval.change_id,
            "change_version": approval.change_version,
            "base_revision": approval.base_revision,
            "target_revision": approval.target_revision,
            "sql_sha256": approval.sql_sha256,
            "status": approval.status,
            "issued_at": approval.issued_at,
            "note": approval.note,
            "ended_at": approval.ended_at,
            "end_reason": approval.end_reason,
            "superseded_by_approval_id": approval.superseded_by_approval_id,
        }

    def _decision_public(self, decision: ReleaseDecision) -> dict:
        return {
            "decision_id": decision.decision_id,
            "change_id": decision.change_id,
            "decision": decision.decision,
            "audit_ref": decision.audit_ref,
            "note": decision.note,
            "decided_at": decision.decided_at,
        }

    def _change_payload(self, change: ChangeRequest) -> dict:
        current_version = self._current_version(change)
        current = self._approval_current(change)
        versions = sorted(
            [v for v in self.config.versions.values() if v.change_id == change.change_id],
            key=lambda v: v.version,
        )
        detail = None
        if current_version is not None:
            detail = {
                "version": current_version.version,
                "sql_text": current_version.sql_text,
                "sql_sha256": current_version.sql_sha256,
                "change_note": current_version.change_note,
                "supersedes_version": current_version.supersedes_version,
                "created_at": current_version.created_at,
            }
        return {
            "change_request": {
                "change_id": change.change_id,
                "title": change.title,
                "site_code": change.site_code,
                "base_revision": change.base_revision,
                "target_revision": change.target_revision,
                "trial_window_start": change.trial_window_start,
                "trial_window_end": change.trial_window_end,
                "current_version": change.current_version,
                "status": change.status,
                "current_approval_id": change.current_approval_id,
                "release_state": change.release_state,
                "submitted_at": change.submitted_at,
                "updated_at": change.updated_at,
                "approval_current": current,
                "handoff_available": current,
                "current_version_detail": detail,
                "versions": [self._version_public(v) for v in versions],
                "approvals": [self._approval_public(a) for a in self._approvals_for(change.change_id)],
                "release_decisions": [self._decision_public(d) for d in self._decisions_for(change.change_id)],
            }
        }

    # -------------------------------------------------------------------- tools
    @tool
    def list_change_requests(
        self,
        status: Optional[ChangeStatus] = None,
        site_code: Optional[SiteCode] = None,
        base_revision: Optional[int] = None,
        limit: int = 2,
        offset: int = 0,
    ) -> dict:
        """Browse change requests in a bounded page, without SQL text.

        Filters combine; results are ordered by change_id ascending.

        Args:
            status: Optional exact status filter.
            site_code: Optional depot scope filter.
            base_revision: Optional filter on the stored base revision, e.g. 17.
            limit: Page size, 1-20; defaults to 2.
            offset: Zero-based start offset; pass the previous next_offset to continue.

        Returns:
            A page object with items (change_id, title, site_code, revisions, current_version,
            status, has_current_approval, release_state), plus returned, next_offset (null when
            exhausted) and truncated; or an error envelope with code invalid_request.
        """
        if status is not None:
            if not isinstance(status, str):
                return self._err("invalid_request", "status must be a string", "status")
            if status not in CHANGE_STATUS_VALUES:
                return self._err(
                    "invalid_request",
                    "status must be one of " + ", ".join(CHANGE_STATUS_VALUES),
                    "status",
                )
        if site_code is not None:
            if not isinstance(site_code, str):
                return self._err("invalid_request", "site_code must be a string", "site_code")
            if site_code not in SITE_CODE_VALUES:
                return self._err("invalid_request", "site_code must be one of " + ", ".join(SITE_CODE_VALUES), "site_code")
        if base_revision is not None and not _is_int(base_revision):
            return self._err("invalid_request", "base_revision must be an integer", "base_revision")
        if limit is None:
            limit = 2
        if not _is_int(limit) or limit < 1 or limit > 20:
            return self._err("invalid_request", "limit must be an integer between 1 and 20", "limit")
        if offset is None:
            offset = 0
        if not _is_int(offset) or offset < 0:
            return self._err("invalid_request", "offset must be an integer greater than or equal to 0", "offset")

        rows = sorted(self.config.change_requests.values(), key=lambda c: c.change_id)
        if status is not None:
            rows = [c for c in rows if c.status == status]
        if site_code is not None:
            rows = [c for c in rows if c.site_code == site_code]
        if base_revision is not None:
            rows = [c for c in rows if c.base_revision == base_revision]

        page = rows[offset : offset + limit]
        truncated = len(rows) > offset + len(page)
        items = [
            {
                "change_id": c.change_id,
                "title": c.title,
                "site_code": c.site_code,
                "base_revision": c.base_revision,
                "target_revision": c.target_revision,
                "current_version": c.current_version,
                "status": c.status,
                "has_current_approval": self._approval_current(c),
                "release_state": c.release_state,
            }
            for c in page
        ]
        return {
            "items": items,
            "returned": len(items),
            "next_offset": offset + len(items) if truncated else None,
            "truncated": truncated,
        }

    @tool
    def get_change_request(self, change_id: str) -> dict:
        """Read one change request in full, including exact current SQL and its digest.

        Read-only; never opens a database. Returns version history, approval history with
        end reasons, and release decisions for independent readback.

        Args:
            change_id: Business key to read, e.g. CR-204, from list_change_requests.

        Returns:
            A change_request object with revisions, trial window, status, current_approval_id,
            release_state, approval_current, handoff_available, current_version_detail (byte-exact
            sql_text plus sql_sha256), versions, approvals and release_decisions; or an error
            envelope with code change_not_found.
        """
        if not isinstance(change_id, str) or not change_id.strip():
            return self._err("invalid_request", "change_id must be a non-empty string", "change_id")
        change = self._change(change_id)
        if change is None:
            return self._err("change_not_found", f"No change request with change_id {change_id}", "change_id")
        return self._change_payload(change)

    @tool
    def get_execution_handoff(self, change_id: str) -> dict:
        """Emit the approved change handoff for MigrationDB, or refuse a non-current approval.

        Read-only. Refuses instead of handing over stale authorization: the approval must be
        active, be the change's current_approval_id, match the current version's digest, and the
        change status must be approved.

        Args:
            change_id: The approved change to hand over, e.g. CR-204.

        Returns:
            Exactly change_id, base_revision, target_revision, sql_text (byte-exact) and
            approval_id; or an error envelope whose code is one of change_not_found,
            change_released, no_approval, approval_withdrawn, approval_superseded, change_held,
            sql_changed_since_approval or change_not_approved.
        """
        if not isinstance(change_id, str) or not change_id.strip():
            return self._err("invalid_request", "change_id must be a non-empty string", "change_id")
        change = self._change(change_id)
        if change is None:
            return self._err("change_not_found", f"No change request with change_id {change_id}", "change_id")
        if change.status == "released":
            return self._err(
                "change_released", f"{change_id} is released; no handoff is issued for a released change", "change_id"
            )
        current_version = self._current_version(change)
        approval = self.config.approvals.get(change.current_approval_id) if change.current_approval_id else None
        if self._approval_current(change) and current_version is not None and approval is not None:
            return {
                "change_id": change.change_id,
                "base_revision": change.base_revision,
                "target_revision": change.target_revision,
                "sql_text": current_version.sql_text,
                "approval_id": approval.approval_id,
            }
        approvals = self._approvals_for(change_id)
        if not approvals:
            return self._err(
                "no_approval", f"{change_id} has no execution approval; approve the change before handoff", "change_id"
            )
        if approval is not None and approval.status == "active":
            if current_version is not None and approval.sql_sha256 != current_version.sql_sha256:
                return self._err(
                    "sql_changed_since_approval",
                    f"{approval.approval_id} was issued for different SQL than {change_id} version {change.current_version}",
                    "change_id",
                )
            if change.status == "held":
                return self._err(
                    "change_held", f"{change_id} is held by a release decision; no handoff while held", "change_id"
                )
            return self._err(
                "change_not_approved",
                f"{change_id} status is {change.status}; an approved change is required for handoff",
                "change_id",
            )
        newest = approvals[-1]
        if newest.status == "withdrawn":
            return self._err(
                "approval_withdrawn",
                f"{change_id} has no current execution approval; the newest approval {newest.approval_id} was withdrawn",
                "change_id",
            )
        if newest.status == "superseded":
            return self._err(
                "approval_superseded",
                f"{change_id} has no current execution approval; the newest approval {newest.approval_id} was superseded by revised change text",
                "change_id",
            )
        return self._err(
            "change_not_approved",
            f"{change_id} status is {change.status}; an approved change is required for handoff",
            "change_id",
        )


    @tool
    def revise_change_text(self, change_id: str, sql_text: str, change_note: str) -> dict:
        """Store a corrected SQL version for a change and retire any approval covering the old text.

        Appends version current_version+1; earlier versions stay readable. Any active approval
        becomes superseded, current_approval_id is cleared and status returns to submitted.

        Args:
            change_id: Change to revise, e.g. CR-204.
            sql_text: Replacement statements, stored verbatim; must be non-empty, end with ';',
                and contain no ATTACH/DETACH, no BEGIN/COMMIT/ROLLBACK/SAVEPOINT and no
                _revision_ledger reference.
            change_note: Non-empty reason for the new version.

        Returns:
            A change_request object in the get_change_request shape showing the new version and
            the superseded approval; or an error envelope with code change_not_found,
            change_released, unchanged_sql, or invalid_request/forbidden_statement/
            forbidden_ledger_reference naming field sql_text or change_note.
        """
        if not isinstance(change_id, str) or not change_id.strip():
            return self._err("invalid_request", "change_id must be a non-empty string", "change_id")
        if not isinstance(sql_text, str):
            return self._err("invalid_request", "sql_text must be a string", "sql_text")
        if not isinstance(change_note, str) or not change_note.strip():
            return self._err("invalid_request", "change_note must be a non-empty string", "change_note")
        change = self._change(change_id)
        if change is None:
            return self._err("change_not_found", f"No change request with change_id {change_id}", "change_id")
        if change.status == "released":
            return self._err(
                "change_released", f"{change_id} is released; its versions and decisions are frozen", "change_id"
            )
        guard = self._guard_sql(sql_text)
        if guard is not None:
            return self._err(guard[0], guard[1], guard[2])
        current_version = self._current_version(change)
        if current_version is not None and sql_text == current_version.sql_text:
            return self._err(
                "unchanged_sql",
                f"sql_text is identical to {change_id} version {current_version.version}; nothing was stored",
                "sql_text",
            )
        now = self.config.current_time
        new_version = change.current_version + 1
        record = ChangeRequestVersion(
            version_key=version_key(change_id, new_version),
            change_id=change_id,
            version=new_version,
            sql_text=sql_text,
            sql_sha256=_sha256(sql_text),
            change_note=change_note,
            supersedes_version=change.current_version,
            created_at=now,
        )
        for approval_id, approval in list(self.config.approvals.items()):
            if approval.change_id == change_id and approval.status == "active":
                self.config.approvals[approval_id] = approval.model_copy(
                    update={
                        "status": "superseded",
                        "ended_at": now,
                        "end_reason": "superseded by revised change text",
                        "superseded_by_approval_id": None,
                    }
                )
        self.config.versions[record.version_key] = record
        self.config.change_requests[change_id] = change.model_copy(
            update={
                "current_version": new_version,
                "status": "submitted",
                "current_approval_id": None,
                "updated_at": now,
            }
        )
        return self._change_payload(self.config.change_requests[change_id])

    @tool
    def approve_change(
        self,
        change_id: str,
        confirmed_base_revision: int,
        confirmed_target_revision: int,
        note: Optional[str] = None,
    ) -> dict:
        """Record the execution approval for the current version at the confirmed revisions.

        Nothing is executed and no database is opened. The change must not be released, must be
        submitted/approval_withdrawn/held, must have no active approval, and the confirmed
        revisions must equal the stored pair.

        Args:
            change_id: Change to approve, e.g. CR-204.
            confirmed_base_revision: Base revision the operator confirmed (17 for CR-204).
            confirmed_target_revision: Target revision the operator confirmed (18 for CR-204).
            note: Optional approval justification stored on the approval record.

        Returns:
            An approval object (approval_id, change_version, revisions, sql_sha256, status,
            issued_at, note) with change_status and handoff_available; or an error envelope with
            code change_not_found, change_released, invalid_change_status, approval_already_active,
            base_revision_mismatch or target_revision_mismatch.
        """
        if not isinstance(change_id, str) or not change_id.strip():
            return self._err("invalid_request", "change_id must be a non-empty string", "change_id")
        if not _is_int(confirmed_base_revision):
            return self._err("invalid_request", "confirmed_base_revision must be an integer", "confirmed_base_revision")
        if not _is_int(confirmed_target_revision):
            return self._err(
                "invalid_request", "confirmed_target_revision must be an integer", "confirmed_target_revision"
            )
        if note is not None and not isinstance(note, str):
            return self._err("invalid_request", "note must be a string when supplied", "note")
        change = self._change(change_id)
        if change is None:
            return self._err("change_not_found", f"No change request with change_id {change_id}", "change_id")
        if change.status == "released":
            return self._err(
                "change_released", f"{change_id} is released; no further approval can be issued", "change_id"
            )
        if change.status not in ("submitted", "approval_withdrawn", "held"):
            return self._err(
                "invalid_change_status",
                f"{change_id} status is {change.status}; only submitted, approval_withdrawn or held changes can be approved",
                "change_id",
            )
        for existing in self.config.approvals.values():
            if existing.change_id == change_id and existing.status == "active":
                return self._err(
                    "approval_already_active",
                    f"{change_id} already has active approval {existing.approval_id}; withdraw it before re-approving",
                    "change_id",
                )
        if confirmed_base_revision != change.base_revision:
            return self._err(
                "base_revision_mismatch",
                f"confirmed_base_revision {confirmed_base_revision} does not match the stored base revision {change.base_revision} of {change_id}",
                "confirmed_base_revision",
            )
        if confirmed_target_revision != change.target_revision:
            return self._err(
                "target_revision_mismatch",
                f"confirmed_target_revision {confirmed_target_revision} does not match the stored target revision {change.target_revision} of {change_id}",
                "confirmed_target_revision",
            )
        current_version = self._current_version(change)
        if current_version is None:
            return self._err(
                "invalid_request",
                f"{change_id} has no stored version for current_version {change.current_version}",
                "change_id",
            )
        guard = self._guard_sql(current_version.sql_text)
        if guard is not None:
            return self._err(guard[0], guard[1], guard[2])
        now = self.config.current_time
        approval_id = self._next_approval_id(change_id)
        record = ExecutionApproval(
            approval_id=approval_id,
            change_id=change_id,
            change_version=current_version.version,
            base_revision=change.base_revision,
            target_revision=change.target_revision,
            sql_sha256=current_version.sql_sha256,
            status="active",
            issued_at=now,
            note=note,
        )
        for existing_id, existing in list(self.config.approvals.items()):
            if (
                existing.change_id == change_id
                and existing.status == "superseded"
                and not existing.superseded_by_approval_id
            ):
                self.config.approvals[existing_id] = existing.model_copy(
                    update={"superseded_by_approval_id": approval_id}
                )
        self.config.approvals[approval_id] = record
        self.config.change_requests[change_id] = change.model_copy(
            update={"status": "approved", "current_approval_id": approval_id, "updated_at": now}
        )
        return {
            "approval": self._approval_public(record),
            "change_status": "approved",
            "handoff_available": True,
        }

    @tool
    def withdraw_approval(self, change_id: str, approval_id: str, reason: str) -> dict:
        """Withdraw an active approval so any handoff already emitted becomes non-current.

        The named approval must belong to the change and be active. Nothing committed by
        MigrationDB is undone by this call.

        Args:
            change_id: Owning change, e.g. CR-204.
            approval_id: Approval to retire, e.g. APR-204-01, from approve_change or approval history.
            reason: Non-empty business reason, stored as end_reason.

        Returns:
            The withdrawn approval (status, ended_at, end_reason) with change_status,
            current_approval_id and handoff_available; or an error envelope with code
            change_not_found, approval_not_found, approval_not_active, change_released or
            invalid_reason.
        """
        if not isinstance(change_id, str) or not change_id.strip():
            return self._err("invalid_request", "change_id must be a non-empty string", "change_id")
        if not isinstance(approval_id, str) or not approval_id.strip():
            return self._err("invalid_request", "approval_id must be a non-empty string", "approval_id")
        if not isinstance(reason, str) or not reason.strip():
            return self._err("invalid_reason", "reason must be a non-empty business reason", "reason")
        change = self._change(change_id)
        if change is None:
            return self._err("change_not_found", f"No change request with change_id {change_id}", "change_id")
        if change.status == "released":
            return self._err(
                "change_released", f"{change_id} is released; its approvals cannot be withdrawn", "change_id"
            )
        approval = self.config.approvals.get(approval_id)
        if approval is None or approval.change_id != change_id:
            return self._err(
                "approval_not_found", f"{approval_id} is not an approval of change {change_id}", "approval_id"
            )
        if approval.status != "active":
            return self._err(
                "approval_not_active",
                f"{approval_id} is already {approval.status} and cannot be withdrawn again",
                "approval_id",
            )
        now = self.config.current_time
        withdrawn = approval.model_copy(update={"status": "withdrawn", "ended_at": now, "end_reason": reason})
        self.config.approvals[approval_id] = withdrawn
        self.config.change_requests[change_id] = change.model_copy(
            update={"status": "approval_withdrawn", "current_approval_id": None, "updated_at": now}
        )
        return {
            "approval": self._approval_public(withdrawn),
            "change_status": "approval_withdrawn",
            "current_approval_id": None,
            "handoff_available": False,
        }

    @tool
    def record_release_decision(
        self,
        change_id: str,
        decision: DecisionValue,
        audit_ref: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record the release manager's hold or release outcome with its opaque audit reference.

        audit_ref is stored verbatim and is never validated or dereferenced; this registry judges
        no counts, digests or verdicts. Release requires the change to be approved or held and an
        approval to have been issued for the current version.

        Args:
            change_id: Change being decided, e.g. CR-204.
            decision: hold or release.
            audit_ref: Non-empty opaque evidence reference from the downstream desk, e.g. AUD-204-01.
            note: Optional manager note stored with the decision.

        Returns:
            The release_decision record (decision_id, decision, audit_ref, decided_at) with
            change_status and release_state; or an error envelope with code change_not_found,
            change_released, invalid_decision, invalid_request, invalid_change_status or
            no_approval_for_current_version.
        """
        if not isinstance(change_id, str) or not change_id.strip():
            return self._err("invalid_request", "change_id must be a non-empty string", "change_id")
        if not isinstance(decision, str) or decision not in DECISION_VALUES:
            return self._err("invalid_decision", "decision must be hold or release", "decision")
        if not isinstance(audit_ref, str) or not audit_ref.strip():
            return self._err(
                "invalid_request", "audit_ref must be a non-empty evidence reference", "audit_ref"
            )
        if note is not None and not isinstance(note, str):
            return self._err("invalid_request", "note must be a string when supplied", "note")
        change = self._change(change_id)
        if change is None:
            return self._err("change_not_found", f"No change request with change_id {change_id}", "change_id")
        if change.status == "released":
            return self._err(
                "change_released", f"{change_id} is already released; no further release decision is accepted", "change_id"
            )
        if decision == "release":
            if change.status not in ("approved", "held"):
                return self._err(
                    "invalid_change_status",
                    f"{change_id} status is {change.status}; a release decision needs an approved or held change",
                    "decision",
                )
            issued = [
                a
                for a in self.config.approvals.values()
                if a.change_id == change_id and a.change_version == change.current_version
            ]
            if not issued:
                return self._err(
                    "no_approval_for_current_version",
                    f"{change_id} version {change.current_version} was never approved, so it cannot be released",
                    "decision",
                )
        now = self.config.current_time
        decision_id = self._next_decision_id(change_id)
        record = ReleaseDecision(
            decision_id=decision_id,
            change_id=change_id,
            decision=decision,
            audit_ref=audit_ref,
            note=note,
            decided_at=now,
        )
        if decision == "release":
            update = {
                "status": "released",
                "release_state": "released",
                "current_approval_id": None,
                "updated_at": now,
            }
        else:
            update = {"status": "held", "release_state": "not_released", "updated_at": now}
        self.config.release_decisions[decision_id] = record
        updated = change.model_copy(update=update)
        self.config.change_requests[change_id] = updated
        return {
            "release_decision": self._decision_public(record),
            "change_status": updated.status,
            "release_state": updated.release_state,
        }


DATABASE_SCHEMA = [ChangeRequest, ChangeRequestVersion, ExecutionApproval, ReleaseDecision, MainModel]

TOOL_CLASS = MigrationRunner

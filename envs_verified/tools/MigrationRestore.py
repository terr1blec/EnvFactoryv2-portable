"""MigrationRestore - recovery authorization and drill evidence desk for SQLiteMigrateLab.

Kestrel Freight's recovery lead imports a failed acceptance audit and the revision-17
backup reference, tests both against the current database readback, issues restore
authorization RST-204-01, and records drill evidence DRL-204-01 only after a matching
post-restore readback arrives from MigrationDB. This desk never opens SQLite.
"""

from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
OPENING_DT = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)

VERDICT_VALUES = ("pass", "fail", "inconclusive")
AUTHORIZATION_STATUS_VALUES = ("issued", "used", "superseded")
RECOVERABLE_VERDICTS = ("fail", "inconclusive")

BLOCKER_MESSAGES: Dict[str, str] = {
    "AUDIT_NOT_IMPORTED": "no imported audit evidence matches this audit_id for the change request",
    "AUDIT_NOT_CURRENT": "the imported audit is not the current audit evidence for this change request",
    "VERDICT_NOT_RECOVERABLE": "the audit verdict is pass, so no restore authorization may be issued",
    "BACKUP_UNKNOWN": "no registered backup reference matches the requested backup",
    "BACKUP_CHANGE_MISMATCH": "the backup reference belongs to a different change request",
    "BACKUP_NOT_PRIOR": "the registered backup revision must be strictly below the revision the audit observed",
    "READBACK_MISSING": "no current database readback is held for this change request",
    "DIGEST_MISMATCH": "audit digest does not equal the current database readback digest",
    "REVISION_MISMATCH": "audit observed revision does not equal the current database readback revision",
}

BLOCKER_FIELDS: Dict[str, str] = {
    "AUDIT_NOT_IMPORTED": "audit_id",
    "AUDIT_NOT_CURRENT": "audit_id",
    "VERDICT_NOT_RECOVERABLE": "audit_id",
    "BACKUP_UNKNOWN": "backup_id",
    "BACKUP_CHANGE_MISMATCH": "backup_id",
    "BACKUP_NOT_PRIOR": "backup_id",
    "READBACK_MISSING": "change_id",
    "DIGEST_MISMATCH": "audit_id",
    "REVISION_MISMATCH": "audit_id",
}


def _is_text(value) -> bool:
    return isinstance(value, str) and not isinstance(value, bool)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_bool(value) -> bool:
    return isinstance(value, bool)


def _instant(value: str) -> Optional[datetime]:
    """Parse an ISO 8601 instant; a naive value is read as UTC for ordering only."""
    if not isinstance(value, str):
        return None
    for candidate in (value, value.strip()):
        if not candidate:
            continue
        text = candidate[:-1] + "+00:00" if candidate.endswith(("Z", "z")) else candidate
        try:
            parsed = datetime.fromisoformat(text)
        except (TypeError, ValueError):
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    return None


def _stamp_key(value: str) -> datetime:
    parsed = _instant(value)
    return parsed if parsed is not None else OPENING_DT


def _as_dict(record) -> dict:
    if isinstance(record, BaseModel):
        return record.model_dump()
    return dict(record)


def _page(items: List, limit: int, offset: int):
    total = len(items)
    page = items[offset: offset + limit]
    next_offset = offset + len(page) if offset + len(page) < total else None
    return page, next_offset, next_offset is not None


def _change_digits(change_id: str) -> str:
    digits = "".join(char for char in change_id if char.isdigit())
    return digits if digits else "000"


class AuditEvidenceImport(BaseModel):
    import_local_id: str
    audit_id: str
    change_id: str
    verdict: Literal["pass", "fail", "inconclusive"]
    observed_revision: int = Field(ge=0)
    evidence_digest: str
    missing_keys: List[str]
    missing_next_offset: Optional[int]
    missing_truncated: bool
    failure_codes: List[str]
    audit_created_at: str
    imported_at: str
    is_current: bool


class BackupReference(BaseModel):
    backup_id: str
    change_id: str
    revision: int = Field(ge=1)
    source_count: int = Field(ge=0)
    digest: str
    taken_at: str
    recorded_at: str


class DatabaseReadback(BaseModel):
    readback_id: str
    change_id: str
    revision: int = Field(ge=0)
    target_present: bool
    source_count: int = Field(ge=0)
    fk_violations: int = Field(ge=0)
    digest: str
    observed_at: str
    imported_at: str
    is_current: bool


class RestoreMatchMatrix(BaseModel):
    backup_match: bool
    revision_match: bool
    source_count_match: bool
    target_absent: bool
    fk_clean: bool
    digest_match: bool
    all_matched: bool


class RecoveryAuthorization(BaseModel):
    authorization_id: str
    change_id: str
    backup_id: str
    expected_restore_revision: int = Field(ge=1)
    failure_audit_id: str
    reason: str
    audit_verdict: Literal["pass", "fail", "inconclusive"]
    audit_observed_revision: int = Field(ge=0)
    audit_digest: str
    backup_revision: int = Field(ge=1)
    backup_digest: str
    readback_revision: int = Field(ge=0)
    readback_digest: str
    status: Literal["issued", "used", "superseded"]
    issued_at: str
    superseded_by_authorization_id: Optional[str] = None
    superseded_reason: Optional[str] = None


class RestoreReadback(BaseModel):
    readback_local_id: str
    authorization_id: str
    backup_id: str
    restored_revision: int = Field(ge=0)
    source_count: int = Field(ge=0)
    target_present: bool
    fk_violations: int = Field(ge=0)
    digest: str
    received_at: str
    is_current: bool
    matches: RestoreMatchMatrix
    mismatch_codes: List[str]


class DrillEvidence(BaseModel):
    drill_id: str
    authorization_id: str
    change_id: str
    backup_id: str
    expected_restore_revision: int = Field(ge=1)
    restored_revision: int = Field(ge=0)
    source_count: int = Field(ge=0)
    target_present: bool
    fk_violations: int = Field(ge=0)
    digest: str
    backup_digest: str
    readback_local_id: str
    recorded_at: str


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/audit_imports",
        "/backup_references",
        "/database_readbacks",
        "/authorizations",
        "/restore_readbacks",
        "/drill_evidence",
        "/audit_import_seq",
        "/database_readback_seq",
        "/restore_readback_seq",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authoring edits: links between imported evidence, authorizations and drills."""
    state = after or {}
    audits = {key: _as_dict(value) for key, value in (state.get("audit_imports") or {}).items()}
    backups = {key: _as_dict(value) for key, value in (state.get("backup_references") or {}).items()}
    readbacks = {key: _as_dict(value) for key, value in (state.get("database_readbacks") or {}).items()}
    auths = {key: _as_dict(value) for key, value in (state.get("authorizations") or {}).items()}
    restores = {key: _as_dict(value) for key, value in (state.get("restore_readbacks") or {}).items()}
    drills = {key: _as_dict(value) for key, value in (state.get("drill_evidence") or {}).items()}

    audit_ids = {audit.get("audit_id") for audit in audits.values()}
    current_audit: Dict[str, str] = {}
    for key, audit in audits.items():
        if audit.get("is_current"):
            change = audit.get("change_id")
            if change in current_audit:
                raise ValueError(
                    f"audit_imports field is_current: imports {current_audit[change]} and {key} are both current "
                    f"for change_id {change}; exactly one import per change request may be current"
                )
            current_audit[change] = key

    live: Dict[str, str] = {}
    for key, auth in auths.items():
        if auth.get("authorization_id") != key:
            raise ValueError(
                f"authorizations field authorization_id: record {key} stores {auth.get('authorization_id')}; "
                "the dictionary key must equal authorization_id"
            )
        if auth.get("backup_id") not in backups:
            raise ValueError(
                f"authorization {key} field backup_id: {auth.get('backup_id')} is not a registered backup reference"
            )
        if auth.get("failure_audit_id") not in audit_ids:
            raise ValueError(
                f"authorization {key} field failure_audit_id: {auth.get('failure_audit_id')} is not an imported audit"
            )
        if auth.get("status") == "issued":
            change = auth.get("change_id")
            if change in live:
                raise ValueError(
                    f"authorizations field status: {live[change]} and {key} are both issued for change_id {change}; "
                    "only one authorization per change request may be live"
                )
            live[change] = key

    seen_current: Dict[str, str] = {}
    for key, readback in readbacks.items():
        if readback.get("readback_id") != key:
            raise ValueError(
                f"database_readbacks field readback_id: record {key} stores {readback.get('readback_id')}; "
                "the dictionary key must equal readback_id"
            )
    for key, restore in restores.items():
        if restore.get("readback_local_id") != key:
            raise ValueError(
                f"restore_readbacks field readback_local_id: record {key} stores {restore.get('readback_local_id')}"
            )
        if restore.get("authorization_id") not in auths:
            raise ValueError(
                f"restore_readback {key} field authorization_id: {restore.get('authorization_id')} is not a held authorization"
            )
        if restore.get("is_current"):
            auth_id = restore.get("authorization_id")
            if auth_id in seen_current:
                raise ValueError(
                    f"restore_readbacks field is_current: readbacks {seen_current[auth_id]} and {key} are both current "
                    f"for authorization_id {auth_id}; exactly one readback per authorization may be current"
                )
            seen_current[auth_id] = key
    for key, drill in drills.items():
        if drill.get("drill_id") != key:
            raise ValueError(f"drill_evidence field drill_id: record {key} stores {drill.get('drill_id')}")
        if drill.get("authorization_id") not in auths:
            raise ValueError(
                f"drill {key} field authorization_id: {drill.get('authorization_id')} is not a held authorization"
            )
        if drill.get("readback_local_id") not in restores:
            raise ValueError(
                f"drill {key} field readback_local_id: {drill.get('readback_local_id')} is not a held restore readback"
            )


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock step: only the desk clock moves, no record is rewritten."""
    updated = dict(state or {})
    updated["current_time"] = new_time
    return updated


class MigrationRestoreState(BaseModel):
    current_time: str = OPENING_INSTANT
    audit_imports: Dict[str, AuditEvidenceImport] = Field(default_factory=dict)
    backup_references: Dict[str, BackupReference] = Field(default_factory=dict)
    database_readbacks: Dict[str, DatabaseReadback] = Field(default_factory=dict)
    authorizations: Dict[str, RecoveryAuthorization] = Field(default_factory=dict)
    restore_readbacks: Dict[str, RestoreReadback] = Field(default_factory=dict)
    drill_evidence: Dict[str, DrillEvidence] = Field(default_factory=dict)
    audit_import_seq: int = 0
    database_readback_seq: int = 0
    restore_readback_seq: int = 0


DATABASE_SCHEMA = [
    AuditEvidenceImport,
    BackupReference,
    DatabaseReadback,
    RestoreMatchMatrix,
    RecoveryAuthorization,
    RestoreReadback,
    DrillEvidence,
    MigrationRestoreState,
]


class MigrationRestore:
    """Recovery-governance desk for the isolated SQLite release lab."""

    def __init__(self, config: dict):
        self.config = MigrationRestoreState(**config)

    # ------------------------------------------------------------------
    # internal helpers (not tools)
    # ------------------------------------------------------------------
    @staticmethod
    def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field:
            error["field"] = field
        return {"success": False, "error": error}

    def _time_refusal(self, value, field: str) -> Optional[dict]:
        parsed = _instant(value)
        if parsed is None:
            return self._refusal(
                "EVENT_TIME_OUT_OF_RANGE",
                f"{field} must be an ISO 8601 date-time at or after {OPENING_INSTANT}",
                field,
            )
        now = _instant(self.config.current_time) or parsed
        if parsed < OPENING_DT or parsed > now:
            return self._refusal(
                "EVENT_TIME_OUT_OF_RANGE",
                f"{field} must be at or after {OPENING_INSTANT} and not later than the current instant "
                f"{self.config.current_time}",
                field,
            )
        return None

    def _draft(self) -> dict:
        return self.config.model_dump()

    def _install(self, draft: dict) -> None:
        self.config = MigrationRestoreState(**draft)

    def _allocate_sequential(self, draft: dict, seq_field: str, collection_field: str, prefix: str) -> str:
        sequence = int(draft.get(seq_field) or 0)
        taken = set((draft.get(collection_field) or {}).keys())
        while True:
            sequence += 1
            candidate = f"{prefix}-{sequence:04d}"
            if candidate not in taken:
                break
        draft[seq_field] = sequence
        return candidate

    def _next_authorization_id(self, change_id: str, reserved: Optional[str] = None) -> str:
        digits = _change_digits(change_id)
        taken = set(self.config.authorizations.keys())
        if reserved:
            taken.add(reserved)
        index = 1
        while True:
            candidate = f"RST-{digits}-{index:02d}"
            if candidate not in taken:
                return candidate
            index += 1

    def _next_drill_id(self, change_id: str) -> str:
        digits = _change_digits(change_id)
        taken = set(self.config.drill_evidence.keys())
        index = 1
        while True:
            candidate = f"DRL-{digits}-{index:02d}"
            if candidate not in taken:
                return candidate
            index += 1

    def _audits_for(self, change_id: str) -> List[AuditEvidenceImport]:
        rows = [row for row in self.config.audit_imports.values() if row.change_id == change_id]
        rows.sort(key=lambda row: (_stamp_key(row.imported_at), row.import_local_id), reverse=True)
        return rows

    def _current_audit(self, change_id: str) -> Optional[AuditEvidenceImport]:
        for row in self._audits_for(change_id):
            if row.is_current:
                return row
        return None

    def _backups_for(self, change_id: str) -> List[BackupReference]:
        rows = [row for row in self.config.backup_references.values() if row.change_id == change_id]
        rows.sort(key=lambda row: (_stamp_key(row.recorded_at), row.backup_id), reverse=True)
        return rows

    def _latest_backup(self, change_id: str) -> Optional[BackupReference]:
        rows = self._backups_for(change_id)
        return rows[0] if rows else None

    def _readbacks_for(self, change_id: str) -> List[DatabaseReadback]:
        rows = [row for row in self.config.database_readbacks.values() if row.change_id == change_id]
        rows.sort(key=lambda row: (_stamp_key(row.imported_at), row.readback_id), reverse=True)
        return rows

    def _current_readback(self, change_id: str) -> Optional[DatabaseReadback]:
        for row in self._readbacks_for(change_id):
            if row.is_current:
                return row
        return None

    def _auths_for(self, change_id: str) -> List[RecoveryAuthorization]:
        rows = [row for row in self.config.authorizations.values() if row.change_id == change_id]
        rows.sort(key=lambda row: (_stamp_key(row.issued_at), row.authorization_id), reverse=True)
        return rows

    def _live_authorization(self, change_id: str) -> Optional[RecoveryAuthorization]:
        for row in self._auths_for(change_id):
            if row.status == "issued":
                return row
        return None

    def _restore_readbacks_for(self, authorization_id: str) -> List[RestoreReadback]:
        rows = [row for row in self.config.restore_readbacks.values() if row.authorization_id == authorization_id]
        rows.sort(key=lambda row: (_stamp_key(row.received_at), row.readback_local_id), reverse=True)
        return rows

    def _current_restore_readback(self, authorization_id: str) -> Optional[RestoreReadback]:
        for row in self._restore_readbacks_for(authorization_id):
            if row.is_current:
                return row
        return None

    def _drill_for_auth(self, authorization_id: str) -> Optional[DrillEvidence]:
        for row in self.config.drill_evidence.values():
            if row.authorization_id == authorization_id:
                return row
        return None

    def _drill_for_change(self, change_id: str) -> Optional[DrillEvidence]:
        rows = [row for row in self.config.drill_evidence.values() if row.change_id == change_id]
        rows.sort(key=lambda row: (_stamp_key(row.recorded_at), row.drill_id), reverse=True)
        return rows[0] if rows else None

    def _has_case_records(self, change_id: str) -> bool:
        if self._audits_for(change_id) or self._backups_for(change_id) or self._readbacks_for(change_id):
            return True
        if self._auths_for(change_id):
            return True
        return any(row.change_id == change_id for row in self.config.drill_evidence.values())

    def _assessment(
        self,
        change_id: str,
        audit_id: str,
        backup_id: Optional[str] = None,
        readback_id: Optional[str] = None,
    ) -> dict:
        audit = None
        for row in self.config.audit_imports.values():
            if row.audit_id == audit_id and row.change_id == change_id:
                audit = row
                break
        if backup_id:
            backup = self.config.backup_references.get(backup_id)
        else:
            backup = self._latest_backup(change_id)
        if readback_id:
            readback = self.config.database_readbacks.get(readback_id)
            if readback is not None and readback.change_id != change_id:
                readback = None
        else:
            readback = self._current_readback(change_id)

        blockers: List[str] = []
        if audit is None:
            blockers.append("AUDIT_NOT_IMPORTED")
        elif not audit.is_current:
            blockers.append("AUDIT_NOT_CURRENT")
        if audit is not None and audit.verdict == "pass":
            blockers.append("VERDICT_NOT_RECOVERABLE")
        if backup is None:
            blockers.append("BACKUP_UNKNOWN")
        elif backup.change_id != change_id:
            blockers.append("BACKUP_CHANGE_MISMATCH")
        if backup is not None and audit is not None and not backup.revision < audit.observed_revision:
            blockers.append("BACKUP_NOT_PRIOR")
        if readback is None:
            blockers.append("READBACK_MISSING")
        if audit is not None and readback is not None and audit.evidence_digest != readback.digest:
            blockers.append("DIGEST_MISMATCH")
        if audit is not None and readback is not None and audit.observed_revision != readback.revision:
            blockers.append("REVISION_MISMATCH")

        compared = {
            "audit_id": audit.audit_id if audit is not None else audit_id,
            "audit_verdict": audit.verdict if audit is not None else None,
            "audit_observed_revision": audit.observed_revision if audit is not None else None,
            "audit_digest": audit.evidence_digest if audit is not None else None,
            "audit_is_current": audit.is_current if audit is not None else None,
            "backup_id": backup.backup_id if backup is not None else (backup_id or None),
            "backup_revision": backup.revision if backup is not None else None,
            "backup_digest": backup.digest if backup is not None else None,
            "backup_change_id": backup.change_id if backup is not None else None,
            "readback_id": readback.readback_id if readback is not None else (readback_id or None),
            "readback_revision": readback.revision if readback is not None else None,
            "readback_digest": readback.digest if readback is not None else None,
        }
        return {
            "audit": audit,
            "backup": backup,
            "readback": readback,
            "blockers": blockers,
            "eligible": not blockers,
            "compared": compared,
            "expected_restore_revision": backup.revision if backup is not None else None,
        }

    def _case_state(self, change_id: str) -> str:
        if self._drill_for_change(change_id) is not None:
            return "drill_recorded"
        if any(row.status == "used" for row in self._auths_for(change_id)):
            return "drill_recorded"
        audit = self._current_audit(change_id)
        if audit is None:
            return "no_audit"
        if audit.verdict == "pass":
            return "recovery_refused_pass"
        backup = self._latest_backup(change_id)
        if backup is None:
            return "awaiting_backup"
        readback = self._current_readback(change_id)
        if readback is None:
            return "awaiting_readback"
        assessment = self._assessment(change_id, audit.audit_id, backup.backup_id, readback.readback_id)
        if assessment["blockers"]:
            return "blocked"
        live = self._live_authorization(change_id)
        if live is None:
            return "ready_to_authorize"
        restore = self._current_restore_readback(live.authorization_id)
        if restore is not None and not restore.matches.all_matched:
            return "awaiting_restore_readback"
        return "authorized"

    def _cross_checks(self, change_id: str) -> dict:
        audit = self._current_audit(change_id)
        backup = self._latest_backup(change_id)
        readback = self._current_readback(change_id)
        newest_restore = None
        for auth in self._auths_for(change_id):
            candidate = self._current_restore_readback(auth.authorization_id)
            if candidate is not None:
                newest_restore = candidate
                break
        return {
            "audit_digest_matches_readback": (
                None if audit is None or readback is None else audit.evidence_digest == readback.digest
            ),
            "audit_revision_matches_readback": (
                None if audit is None or readback is None else audit.observed_revision == readback.revision
            ),
            "backup_prior_to_audit": (
                None if backup is None or audit is None else backup.revision < audit.observed_revision
            ),
            "restored_revision_matches_expected": (
                None
                if newest_restore is None or backup is None
                else newest_restore.restored_revision == backup.revision
            ),
            "restored_digest_matches_backup": (
                None if newest_restore is None or backup is None else newest_restore.digest == backup.digest
            ),
            "source_count_matches_backup": (
                None if newest_restore is None or backup is None else newest_restore.source_count == backup.source_count
            ),
            "target_absent_after_restore": (None if newest_restore is None else not newest_restore.target_present),
            "foreign_keys_clean_after_restore": (
                None if newest_restore is None else newest_restore.fk_violations == 0
            ),
        }

    # ------------------------------------------------------------------
    # serializers
    # ------------------------------------------------------------------
    @staticmethod
    def _audit_view(record: AuditEvidenceImport) -> dict:
        return {
            "import_local_id": record.import_local_id,
            "audit_id": record.audit_id,
            "change_id": record.change_id,
            "verdict": record.verdict,
            "observed_revision": record.observed_revision,
            "evidence_digest": record.evidence_digest,
            "failure_codes": list(record.failure_codes),
            "audit_created_at": record.audit_created_at,
            "imported_at": record.imported_at,
            "is_current": record.is_current,
        }

    @staticmethod
    def _audit_import_view(record: AuditEvidenceImport) -> dict:
        view = MigrationRestore._audit_view(record)
        view["missing_keys"] = list(record.missing_keys)
        view["missing_next_offset"] = record.missing_next_offset
        view["missing_truncated"] = record.missing_truncated
        return view

    @staticmethod
    def _backup_view(record: BackupReference) -> dict:
        return {
            "backup_id": record.backup_id,
            "change_id": record.change_id,
            "revision": record.revision,
            "source_count": record.source_count,
            "digest": record.digest,
            "taken_at": record.taken_at,
            "recorded_at": record.recorded_at,
        }

    @staticmethod
    def _readback_view(record: DatabaseReadback) -> dict:
        return {
            "readback_id": record.readback_id,
            "change_id": record.change_id,
            "revision": record.revision,
            "target_present": record.target_present,
            "source_count": record.source_count,
            "fk_violations": record.fk_violations,
            "digest": record.digest,
            "observed_at": record.observed_at,
            "imported_at": record.imported_at,
            "is_current": record.is_current,
        }

    @staticmethod
    def _authorization_view(record: RecoveryAuthorization) -> dict:
        return {
            "authorization_id": record.authorization_id,
            "change_id": record.change_id,
            "backup_id": record.backup_id,
            "expected_restore_revision": record.expected_restore_revision,
            "failure_audit_id": record.failure_audit_id,
            "reason": record.reason,
            "status": record.status,
            "issued_at": record.issued_at,
            "superseded_by_authorization_id": record.superseded_by_authorization_id,
            "superseded_reason": record.superseded_reason,
        }

    @staticmethod
    def _authorization_detail(record: RecoveryAuthorization) -> dict:
        detail = MigrationRestore._authorization_view(record)
        detail.update(
            {
                "audit_verdict": record.audit_verdict,
                "audit_observed_revision": record.audit_observed_revision,
                "audit_digest": record.audit_digest,
                "backup_revision": record.backup_revision,
                "backup_digest": record.backup_digest,
                "readback_revision": record.readback_revision,
                "readback_digest": record.readback_digest,
            }
        )
        return detail

    @staticmethod
    def _restore_readback_view(record: RestoreReadback) -> dict:
        return {
            "readback_local_id": record.readback_local_id,
            "authorization_id": record.authorization_id,
            "backup_id": record.backup_id,
            "restored_revision": record.restored_revision,
            "source_count": record.source_count,
            "target_present": record.target_present,
            "fk_violations": record.fk_violations,
            "digest": record.digest,
            "received_at": record.received_at,
            "is_current": record.is_current,
            "matches": record.matches.model_dump(),
            "mismatch_codes": list(record.mismatch_codes),
        }

    @staticmethod
    def _drill_view(record: DrillEvidence) -> dict:
        return {
            "drill_id": record.drill_id,
            "authorization_id": record.authorization_id,
            "change_id": record.change_id,
            "backup_id": record.backup_id,
            "expected_restore_revision": record.expected_restore_revision,
            "restored_revision": record.restored_revision,
            "source_count": record.source_count,
            "target_present": record.target_present,
            "fk_violations": record.fk_violations,
            "digest": record.digest,
            "backup_digest": record.backup_digest,
            "readback_local_id": record.readback_local_id,
            "recorded_at": record.recorded_at,
        }

    @tool
    def import_audit_evidence(
        self,
        audit_id: str,
        change_id: str,
        verdict: Literal["pass", "fail", "inconclusive"],
        observed_revision: int,
        evidence_digest: str,
        missing_keys: List[str],
        missing_next_offset: Optional[int],
        missing_truncated: bool,
        failure_codes: List[str],
        audit_created_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Import one MigrationChecks audit verbatim as the acceptance evidence the desk reasons from.

        A newer import for the same change request becomes current, and any still-issued
        authorization resting on older evidence is retired to superseded.

        Args:
            audit_id: Audit identifier from MigrationChecks, e.g. "AUD-204-01".
            change_id: Change request the audit belongs to, e.g. "CR-204".
            verdict: Copied verdict: "pass", "fail" or "inconclusive"; a pass is stored but never authorizes.
            observed_revision: Revision the audit observed, e.g. 18.
            evidence_digest: Database digest exactly as MigrationDB reported it; stored opaquely, never recomputed.
            missing_keys: Missing order IDs from the audit's bounded page, e.g. ["D-1002"]; may be empty.
            missing_next_offset: Offset where that page continues, or null when the page was complete.
            missing_truncated: True when the imported missing-key list was itself a truncated page.
            failure_codes: MigrationChecks failure codes carried verbatim, e.g. ["SHORT_COPY"].
            audit_created_at: Audit timestamp, ISO 8601 date-time, e.g. "2026-07-20T15:05:00+01:00".

        Returns:
            The stored import (import_local_id, audit_id, change_id, verdict, observed_revision,
            evidence_digest, missing keys and page flags, failure_codes, imported_at, is_current) plus
            superseded_authorization_ids retired by this import.
        """
        for label, value in (("audit_id", audit_id), ("change_id", change_id)):
            if not _is_text(value) or value == "":
                return self._refusal("INVALID_IDENTIFIER", f"{label} must be a non-empty string", label)
        if not _is_text(verdict) or verdict not in VERDICT_VALUES:
            return self._refusal(
                "INVALID_ARGUMENT", "verdict must be one of pass, fail, inconclusive", "verdict"
            )
        if not _is_int(observed_revision) or observed_revision < 0:
            return self._refusal(
                "INVALID_ARGUMENT", "observed_revision must be an integer of 0 or greater", "observed_revision"
            )
        if not _is_text(evidence_digest):
            return self._refusal(
                "INVALID_ARGUMENT", "evidence_digest must be the digest string reported by MigrationDB", "evidence_digest"
            )
        if not isinstance(missing_keys, list) or any(not _is_text(key) for key in missing_keys):
            return self._refusal(
                "INVALID_ARGUMENT", "missing_keys must be a list of order id strings", "missing_keys"
            )
        if missing_next_offset is not None and (not _is_int(missing_next_offset) or missing_next_offset < 0):
            return self._refusal(
                "INVALID_ARGUMENT",
                "missing_next_offset must be null or an integer of 0 or greater",
                "missing_next_offset",
            )
        if not _is_bool(missing_truncated):
            return self._refusal("INVALID_ARGUMENT", "missing_truncated must be a boolean", "missing_truncated")
        if not isinstance(failure_codes, list) or any(not _is_text(code) for code in failure_codes):
            return self._refusal(
                "INVALID_ARGUMENT", "failure_codes must be a list of code strings", "failure_codes"
            )
        time_error = self._time_refusal(audit_created_at, "audit_created_at")
        if time_error is not None:
            return time_error

        payload = {
            "change_id": change_id,
            "verdict": verdict,
            "observed_revision": observed_revision,
            "evidence_digest": evidence_digest,
            "missing_keys": list(missing_keys),
            "missing_next_offset": missing_next_offset,
            "missing_truncated": missing_truncated,
            "failure_codes": list(failure_codes),
            "audit_created_at": audit_created_at,
        }
        for existing in self.config.audit_imports.values():
            if existing.audit_id != audit_id:
                continue
            stored = {
                "change_id": existing.change_id,
                "verdict": existing.verdict,
                "observed_revision": existing.observed_revision,
                "evidence_digest": existing.evidence_digest,
                "missing_keys": list(existing.missing_keys),
                "missing_next_offset": existing.missing_next_offset,
                "missing_truncated": existing.missing_truncated,
                "failure_codes": list(existing.failure_codes),
                "audit_created_at": existing.audit_created_at,
            }
            if stored != payload:
                return self._refusal(
                    "AUDIT_IMPORT_CONFLICT",
                    f"audit_id {audit_id} is already imported with different evidence",
                    "audit_id",
                )
            result = {"success": True}
            result.update(self._audit_import_view(existing))
            result["superseded_authorization_ids"] = []
            return result

        draft = self._draft()
        import_id = self._allocate_sequential(draft, "audit_import_seq", "audit_imports", "AEI")
        superseded: List[str] = []
        for row in draft["audit_imports"].values():
            if row["change_id"] == change_id and row["is_current"]:
                row["is_current"] = False
        for key, row in draft["authorizations"].items():
            if row["change_id"] != change_id or row["status"] != "issued":
                continue
            if row["failure_audit_id"] == audit_id:
                continue
            row["status"] = "superseded"
            row["superseded_by_authorization_id"] = None
            row["superseded_reason"] = "newer audit evidence imported"
            superseded.append(key)
        record = dict(payload)
        record["import_local_id"] = import_id
        record["audit_id"] = audit_id
        record["imported_at"] = self.config.current_time
        record["is_current"] = True
        draft["audit_imports"][import_id] = record
        self._install(draft)
        result = {"success": True}
        result.update(self._audit_import_view(self.config.audit_imports[import_id]))
        result["superseded_authorization_ids"] = sorted(superseded)
        return result

    @tool
    def import_backup_reference(
        self,
        backup_id: str,
        change_id: str,
        revision: int,
        source_count: int,
        digest: str,
        taken_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Register a MigrationDB snapshot reference that a restore must reproduce.

        The registered revision becomes the expected restored revision, and the digest is the
        exact value a post-restore readback must match. A reference is immutable per backup id.

        Args:
            backup_id: Backup identifier from MigrationDB, e.g. "BK-204-R17".
            change_id: Change request the snapshot was taken for, e.g. "CR-204".
            revision: Ledger revision captured by the snapshot, e.g. 17; must be 1 or greater.
            source_count: Source-table row count at capture, e.g. 7; 0 or greater.
            digest: Page-image digest MigrationDB registered for that revision; stored opaquely.
            taken_at: Capture timestamp, ISO 8601 date-time, e.g. "2026-07-20T15:02:00+01:00".

        Returns:
            The stored reference (backup_id, change_id, revision, source_count, digest, taken_at,
            recorded_at) plus success; re-registering identical values returns it unchanged.
        """
        for label, value in (("backup_id", backup_id), ("change_id", change_id)):
            if not _is_text(value) or value == "":
                return self._refusal("INVALID_IDENTIFIER", f"{label} must be a non-empty string", label)
        if not _is_int(revision) or revision < 1:
            return self._refusal("INVALID_ARGUMENT", "revision must be an integer of 1 or greater", "revision")
        if not _is_int(source_count) or source_count < 0:
            return self._refusal(
                "INVALID_ARGUMENT", "source_count must be an integer of 0 or greater", "source_count"
            )
        if not _is_text(digest):
            return self._refusal(
                "INVALID_ARGUMENT", "digest must be the snapshot digest string reported by MigrationDB", "digest"
            )
        time_error = self._time_refusal(taken_at, "taken_at")
        if time_error is not None:
            return time_error

        existing = self.config.backup_references.get(backup_id)
        if existing is not None:
            if (
                existing.change_id != change_id
                or existing.revision != revision
                or existing.source_count != source_count
                or existing.digest != digest
            ):
                return self._refusal(
                    "BACKUP_REFERENCE_CONFLICT",
                    f"backup_id {backup_id} is already registered with a different revision, digest or change",
                    "backup_id",
                )
            result = {"success": True}
            result.update(self._backup_view(existing))
            return result

        draft = self._draft()
        draft["backup_references"][backup_id] = {
            "backup_id": backup_id,
            "change_id": change_id,
            "revision": revision,
            "source_count": source_count,
            "digest": digest,
            "taken_at": taken_at,
            "recorded_at": self.config.current_time,
        }
        self._install(draft)
        result = {"success": True}
        result.update(self._backup_view(self.config.backup_references[backup_id]))
        return result

    @tool
    def import_database_readback(
        self,
        change_id: str,
        revision: int,
        target_present: bool,
        source_count: int,
        fk_violations: int,
        digest: str,
        observed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Import MigrationDB's fresh read-only state as the staleness gate for authorization.

        The newest readback for a change request becomes current and is the only one an
        assessment or authorization compares an audit against.

        Args:
            change_id: Change request the readback was taken for, e.g. "CR-204".
            revision: Ledger revision reported by MigrationDB, e.g. 18 before restore or 17 after.
            target_present: Whether the target table exists in that image, e.g. true at revision 18.
            source_count: Current source-table row count, e.g. 7.
            fk_violations: Rows returned by the foreign-key check, e.g. 0; clean state is zero.
            digest: Opaque page-image digest exactly as MigrationDB reported it.
            observed_at: Timestamp MigrationDB reported, ISO 8601 date-time.

        Returns:
            The stored readback (readback_id, change_id, revision, target_present, source_count,
            fk_violations, digest, observed_at, imported_at, is_current) plus success.
        """
        if not _is_text(change_id) or change_id == "":
            return self._refusal("INVALID_IDENTIFIER", "change_id must be a non-empty string", "change_id")
        if not _is_int(revision) or revision < 0:
            return self._refusal("INVALID_ARGUMENT", "revision must be an integer of 0 or greater", "revision")
        if not _is_bool(target_present):
            return self._refusal("INVALID_ARGUMENT", "target_present must be a boolean", "target_present")
        if not _is_int(source_count) or source_count < 0:
            return self._refusal(
                "INVALID_ARGUMENT", "source_count must be an integer of 0 or greater", "source_count"
            )
        if not _is_int(fk_violations) or fk_violations < 0:
            return self._refusal(
                "INVALID_ARGUMENT", "fk_violations must be an integer of 0 or greater", "fk_violations"
            )
        if not _is_text(digest):
            return self._refusal(
                "INVALID_ARGUMENT", "digest must be the digest string reported by MigrationDB", "digest"
            )
        time_error = self._time_refusal(observed_at, "observed_at")
        if time_error is not None:
            return time_error

        draft = self._draft()
        readback_id = self._allocate_sequential(draft, "database_readback_seq", "database_readbacks", "DBR")
        for row in draft["database_readbacks"].values():
            if row["change_id"] == change_id and row["is_current"]:
                row["is_current"] = False
        draft["database_readbacks"][readback_id] = {
            "readback_id": readback_id,
            "change_id": change_id,
            "revision": revision,
            "target_present": target_present,
            "source_count": source_count,
            "fk_violations": fk_violations,
            "digest": digest,
            "observed_at": observed_at,
            "imported_at": self.config.current_time,
            "is_current": True,
        }
        self._install(draft)
        result = {"success": True}
        result.update(self._readback_view(self.config.database_readbacks[readback_id]))
        return result

    @tool
    def assess_recovery(
        self,
        change_id: str,
        audit_id: str,
        backup_id: Optional[str] = None,
        readback_id: Optional[str] = None,
    ) -> dict:
        """Show, without writing anything, whether evidence would justify a restore authorization.

        Repeatable and read-only, so the decision can be reproduced independently of any
        earlier call. Blockers are reported in a fixed order and the expected restored
        revision is always read from the resolved backup reference.

        Args:
            change_id: Change request being assessed, e.g. "CR-204".
            audit_id: Imported audit identifier, e.g. "AUD-204-01".
            backup_id: Backup reference to test, e.g. "BK-204-R17"; omit for the newest reference.
            readback_id: Database readback to compare against, e.g. "DBR-0001"; omit for the current one.

        Returns:
            eligible, the ordered blockers (empty when eligible), expected_restore_revision, the
            compared evidence values, and a preview of the authorization wire that would be issued
            (null while ineligible).
        """
        if not _is_text(change_id) or change_id == "":
            return self._refusal("INVALID_IDENTIFIER", "change_id must be a non-empty string", "change_id")
        if not _is_text(audit_id) or audit_id == "":
            return self._refusal("INVALID_IDENTIFIER", "audit_id must be a non-empty string", "audit_id")
        if backup_id is not None and (not _is_text(backup_id) or backup_id == ""):
            return self._refusal("INVALID_IDENTIFIER", "backup_id must be a non-empty string", "backup_id")
        if readback_id is not None and (not _is_text(readback_id) or readback_id == ""):
            return self._refusal("INVALID_IDENTIFIER", "readback_id must be a non-empty string", "readback_id")
        if not self._has_case_records(change_id):
            return self._refusal(
                "UNKNOWN_CHANGE",
                f"no audit, backup or readback is held for change_id {change_id}",
                "change_id",
            )

        assessment = self._assessment(change_id, audit_id, backup_id, readback_id)
        preview = None
        if assessment["eligible"]:
            resolved_backup = assessment["backup"]
            preview = {
                "authorization_id": self._next_authorization_id(change_id),
                "change_id": change_id,
                "backup_id": resolved_backup.backup_id,
                "expected_restore_revision": resolved_backup.revision,
                "failure_audit_id": assessment["audit"].audit_id,
                "reason": None,
            }
        return {
            "success": True,
            "change_id": change_id,
            "eligible": assessment["eligible"],
            "blockers": list(assessment["blockers"]),
            "expected_restore_revision": assessment["expected_restore_revision"],
            "compared": assessment["compared"],
            "preview": preview,
        }

    @tool
    def issue_restore_authorization(
        self,
        change_id: str,
        audit_id: str,
        backup_id: str,
        reason: str,
        authorization_id: Optional[str] = None,
    ) -> dict:
        """Issue the single live restore authorization MigrationDB accepts, after re-assessing the evidence.

        Any other authorization still issued for the same change request is retired to
        superseded, so only one authorization is live at a time.

        Args:
            change_id: Change request being rolled back, e.g. "CR-204".
            audit_id: Imported failed or inconclusive audit, e.g. "AUD-204-01"; it must be current and
                match the current database readback on revision and digest.
            backup_id: Registered backup reference to restore, e.g. "BK-204-R17"; supplies the
                expected restored revision.
            reason: Operator rationale carried to MigrationDB, e.g. "short key coverage"; 1 to 200 characters.
            authorization_id: Explicit identifier, e.g. "RST-204-01"; omit to allocate the lowest free
                RST-<change digits>-<nn> for this change.

        Returns:
            The wire for MigrationDB's restore call (authorization_id, change_id, backup_id,
            expected_restore_revision, failure_audit_id, reason) plus status and issued_at; on
            refusal the first blocker is returned as the error code and nothing is written.
        """
        for label, value in (("change_id", change_id), ("audit_id", audit_id), ("backup_id", backup_id)):
            if not _is_text(value) or value == "":
                return self._refusal("INVALID_IDENTIFIER", f"{label} must be a non-empty string", label)
        if not _is_text(reason) or len(reason) < 1 or len(reason) > 200:
            return self._refusal("INVALID_REASON", "reason must be a string of 1 to 200 characters", "reason")
        if authorization_id is not None:
            if not _is_text(authorization_id) or authorization_id == "":
                return self._refusal(
                    "INVALID_IDENTIFIER", "authorization_id must be a non-empty string", "authorization_id"
                )
            if authorization_id in self.config.authorizations:
                return self._refusal(
                    "AUTHORIZATION_ID_CONFLICT",
                    f"authorization_id {authorization_id} is already held; superseded and used authorizations keep their ids",
                    "authorization_id",
                )

        assessment = self._assessment(change_id, audit_id, backup_id, None)
        if assessment["blockers"]:
            code = assessment["blockers"][0]
            return self._refusal(code, BLOCKER_MESSAGES[code], BLOCKER_FIELDS.get(code))

        audit = assessment["audit"]
        backup = assessment["backup"]
        readback = assessment["readback"]
        new_id = authorization_id or self._next_authorization_id(change_id)

        draft = self._draft()
        for key, row in draft["authorizations"].items():
            if row["change_id"] != change_id or row["status"] != "issued" or key == new_id:
                continue
            row["status"] = "superseded"
            row["superseded_by_authorization_id"] = new_id
            row["superseded_reason"] = f"replaced by {new_id}"
        draft["authorizations"][new_id] = {
            "authorization_id": new_id,
            "change_id": change_id,
            "backup_id": backup.backup_id,
            "expected_restore_revision": backup.revision,
            "failure_audit_id": audit.audit_id,
            "reason": reason,
            "audit_verdict": audit.verdict,
            "audit_observed_revision": audit.observed_revision,
            "audit_digest": audit.evidence_digest,
            "backup_revision": backup.revision,
            "backup_digest": backup.digest,
            "readback_revision": readback.revision,
            "readback_digest": readback.digest,
            "status": "issued",
            "issued_at": self.config.current_time,
            "superseded_by_authorization_id": None,
            "superseded_reason": None,
        }
        self._install(draft)
        stored = self.config.authorizations[new_id]
        result = {"success": True}
        result.update(self._authorization_detail(stored))
        return result

    @tool
    def record_restore_readback(
        self,
        authorization_id: str,
        backup_id: str,
        restored_revision: int,
        source_count: int,
        target_present: bool,
        fk_violations: int,
        digest: str,
    ) -> dict:
        """Attach MigrationDB's post-restore observation to a still-issued authorization.

        The readback becomes the current one for that authorization and is scored against the
        authorization's registered backup, so a rejected or short restore stays visible.

        Args:
            authorization_id: Issued authorization this observation belongs to, e.g. "RST-204-01".
            backup_id: Backup the restored database claims to be, e.g. "BK-204-R17".
            restored_revision: Revision observed after restore, e.g. 17.
            source_count: Source-table row count after restore, e.g. 7.
            target_present: Whether the target table still exists; false for a revision-17 image.
            fk_violations: Foreign-key violations after restore, e.g. 0.
            digest: Page-image digest after restore; compared byte-exactly with the backup digest.

        Returns:
            The stored readback (readback_local_id, restored values, received_at, is_current), the
            matches map (backup, revision, source count, target absence, foreign keys, digest,
            all_matched) and mismatch_codes; refusals write nothing.
        """
        for label, value in (("authorization_id", authorization_id), ("backup_id", backup_id)):
            if not _is_text(value) or value == "":
                return self._refusal("INVALID_IDENTIFIER", f"{label} must be a non-empty string", label)
        if not _is_int(restored_revision) or restored_revision < 0:
            return self._refusal(
                "INVALID_ARGUMENT", "restored_revision must be an integer of 0 or greater", "restored_revision"
            )
        if not _is_int(source_count) or source_count < 0:
            return self._refusal(
                "INVALID_ARGUMENT", "source_count must be an integer of 0 or greater", "source_count"
            )
        if not _is_bool(target_present):
            return self._refusal("INVALID_ARGUMENT", "target_present must be a boolean", "target_present")
        if not _is_int(fk_violations) or fk_violations < 0:
            return self._refusal(
                "INVALID_ARGUMENT", "fk_violations must be an integer of 0 or greater", "fk_violations"
            )
        if not _is_text(digest):
            return self._refusal(
                "INVALID_ARGUMENT", "digest must be the digest string reported by MigrationDB", "digest"
            )

        auth = self.config.authorizations.get(authorization_id)
        if auth is None:
            return self._refusal(
                "AUTHORIZATION_UNKNOWN",
                f"no authorization {authorization_id} is held by this desk",
                "authorization_id",
            )
        if auth.status == "superseded":
            replacement = auth.superseded_by_authorization_id
            hint = f" was superseded by {replacement}" if replacement else " was superseded by newer evidence"
            return self._refusal(
                "AUTHORIZATION_SUPERSEDED",
                f"authorization {authorization_id}{hint}; re-assess and use the live authorization",
                "authorization_id",
            )
        if auth.status == "used":
            return self._refusal(
                "AUTHORIZATION_ALREADY_USED",
                f"authorization {authorization_id} was already used by drill evidence",
                "authorization_id",
            )

        backup = self.config.backup_references.get(auth.backup_id)
        backup_match = backup_id == auth.backup_id
        revision_match = restored_revision == auth.expected_restore_revision and (
            backup is None or restored_revision == backup.revision
        )
        source_count_match = backup is not None and source_count == backup.source_count
        target_absent = not target_present
        fk_clean = fk_violations == 0
        digest_match = backup is not None and digest == backup.digest
        mismatch_codes: List[str] = []
        if not backup_match:
            mismatch_codes.append("READBACK_BACKUP_MISMATCH")
        if not revision_match:
            mismatch_codes.append("REVISION_MISMATCH")
        if not source_count_match:
            mismatch_codes.append("SOURCE_COUNT_MISMATCH")
        if not target_absent:
            mismatch_codes.append("TARGET_PRESENT_AFTER_RESTORE")
        if not fk_clean:
            mismatch_codes.append("FK_VIOLATIONS_PRESENT")
        if not digest_match:
            mismatch_codes.append("DIGEST_MISMATCH")
        all_matched = not mismatch_codes

        draft = self._draft()
        readback_local_id = self._allocate_sequential(
            draft, "restore_readback_seq", "restore_readbacks", "RRB"
        )
        for row in draft["restore_readbacks"].values():
            if row["authorization_id"] == authorization_id and row["is_current"]:
                row["is_current"] = False
        draft["restore_readbacks"][readback_local_id] = {
            "readback_local_id": readback_local_id,
            "authorization_id": authorization_id,
            "backup_id": backup_id,
            "restored_revision": restored_revision,
            "source_count": source_count,
            "target_present": target_present,
            "fk_violations": fk_violations,
            "digest": digest,
            "received_at": self.config.current_time,
            "is_current": True,
            "matches": {
                "backup_match": backup_match,
                "revision_match": revision_match,
                "source_count_match": source_count_match,
                "target_absent": target_absent,
                "fk_clean": fk_clean,
                "digest_match": digest_match,
                "all_matched": all_matched,
            },
            "mismatch_codes": mismatch_codes,
        }
        self._install(draft)
        result = {"success": True}
        result.update(self._restore_readback_view(self.config.restore_readbacks[readback_local_id]))
        return result

    @tool
    def record_drill_evidence(self, authorization_id: str, readback_local_id: str) -> dict:
        """Certify the recovery drill only from a current post-restore readback that matches every check.

        The readback must match the authorization's registered backup on revision, source count,
        absent target table, zero foreign-key violations and byte-exact digest. A refusal writes
        nothing and leaves the authorization issued; a repeat call on a used authorization returns
        the existing drill unchanged.

        Args:
            authorization_id: Issued authorization whose drill is being certified, e.g. "RST-204-01".
            readback_local_id: Stored post-restore readback to certify, e.g. "RRB-0001".

        Returns:
            The immutable drill record (drill_id, authorization_id, change_id, backup_id, expected and
            restored revision, source_count, target_present, fk_violations, digest, backup_digest,
            readback_local_id, recorded_at).
        """
        if not _is_text(authorization_id) or authorization_id == "":
            return self._refusal(
                "INVALID_IDENTIFIER", "authorization_id must be a non-empty string", "authorization_id"
            )
        auth = self.config.authorizations.get(authorization_id)
        if auth is None:
            return self._refusal(
                "AUTHORIZATION_UNKNOWN",
                f"no authorization {authorization_id} is held by this desk",
                "authorization_id",
            )
        if auth.status == "used":
            existing = self._drill_for_auth(authorization_id)
            if existing is not None:
                result = {"success": True}
                result.update(self._drill_view(existing))
                return result
            return self._refusal(
                "AUTHORIZATION_NOT_ISSUED",
                f"authorization {authorization_id} is used and its drill evidence is unavailable",
                "authorization_id",
            )
        if auth.status == "superseded":
            replacement = auth.superseded_by_authorization_id
            hint = f" was superseded by {replacement}" if replacement else " was superseded by newer evidence"
            return self._refusal(
                "AUTHORIZATION_SUPERSEDED",
                f"authorization {authorization_id}{hint}; re-assess and use the live authorization",
                "authorization_id",
            )
        if auth.status != "issued":
            return self._refusal(
                "AUTHORIZATION_NOT_ISSUED",
                f"authorization {authorization_id} is not in status issued",
                "authorization_id",
            )
        if not _is_text(readback_local_id) or readback_local_id == "":
            return self._refusal(
                "INVALID_IDENTIFIER", "readback_local_id must be a non-empty string", "readback_local_id"
            )

        readback = self.config.restore_readbacks.get(readback_local_id)
        if readback is None:
            return self._refusal(
                "READBACK_UNKNOWN",
                f"no restore readback {readback_local_id} is held by this desk",
                "readback_local_id",
            )
        if readback.authorization_id != authorization_id:
            return self._refusal(
                "READBACK_AUTHORIZATION_MISMATCH",
                f"readback {readback_local_id} belongs to authorization {readback.authorization_id}",
                "readback_local_id",
            )
        if not readback.is_current:
            return self._refusal(
                "READBACK_NOT_CURRENT",
                f"readback {readback_local_id} was replaced by a newer observation for authorization {authorization_id}",
                "readback_local_id",
            )
        backup = self.config.backup_references.get(auth.backup_id)
        if backup is None:
            return self._refusal(
                "BACKUP_UNKNOWN",
                f"backup {auth.backup_id} named by authorization {authorization_id} is not registered",
                "backup_id",
            )
        if readback.backup_id != auth.backup_id:
            return self._refusal(
                "READBACK_BACKUP_MISMATCH",
                f"readback {readback_local_id} names backup {readback.backup_id} but the authorization requires {auth.backup_id}",
                "readback_local_id",
            )
        if readback.restored_revision != auth.expected_restore_revision or readback.restored_revision != backup.revision:
            return self._refusal(
                "REVISION_MISMATCH",
                f"restored revision {readback.restored_revision} does not equal the expected revision {auth.expected_restore_revision}",
                "readback_local_id",
            )
        if readback.source_count != backup.source_count:
            return self._refusal(
                "SOURCE_COUNT_MISMATCH",
                f"restored source_count {readback.source_count} does not equal the backup source_count {backup.source_count}",
                "readback_local_id",
            )
        if readback.target_present:
            return self._refusal(
                "TARGET_PRESENT_AFTER_RESTORE",
                "the target table is still present after restore; the revision-17 image has no dispatch_orders_v2",
                "readback_local_id",
            )
        if readback.fk_violations != 0:
            return self._refusal(
                "FK_VIOLATIONS_PRESENT",
                f"restored state reports {readback.fk_violations} foreign-key violations; zero is required",
                "readback_local_id",
            )
        if readback.digest != backup.digest:
            return self._refusal(
                "DIGEST_MISMATCH",
                f"restored digest does not equal the backup digest for {backup.backup_id}",
                "readback_local_id",
            )

        draft = self._draft()
        drill_id = self._next_drill_id(auth.change_id)
        draft["drill_evidence"][drill_id] = {
            "drill_id": drill_id,
            "authorization_id": authorization_id,
            "change_id": auth.change_id,
            "backup_id": auth.backup_id,
            "expected_restore_revision": auth.expected_restore_revision,
            "restored_revision": readback.restored_revision,
            "source_count": readback.source_count,
            "target_present": readback.target_present,
            "fk_violations": readback.fk_violations,
            "digest": readback.digest,
            "backup_digest": backup.digest,
            "readback_local_id": readback_local_id,
            "recorded_at": self.config.current_time,
        }
        draft["authorizations"][authorization_id]["status"] = "used"
        self._install(draft)
        result = {"success": True}
        result.update(self._drill_view(self.config.drill_evidence[drill_id]))
        return result

    @tool
    def get_recovery_case(self, change_id: str, missing_limit: int = 50, missing_offset: int = 0) -> dict:
        """Read back the whole recovery case: evidence, authorizations, drill evidence and cross-checks.

        Every value is recomputed from the records the desk currently holds, so the outcome can be
        verified without trusting an earlier call's status.

        Args:
            change_id: Change request to read back, e.g. "CR-204".
            missing_limit: Maximum missing order IDs to return from the current audit page, 1 to 200; default 50.
            missing_offset: Offset into the current audit's stored missing keys, 0 or greater; default 0.

        Returns:
            case_state, audits newest-first, a bounded missing_page with next_offset and truncated, backup
            references, database readbacks, the authorization list with their restore readbacks, drill_evidence
            and cross_checks; an unknown change returns UNKNOWN_CHANGE.
        """
        if not _is_text(change_id) or change_id == "":
            return self._refusal("INVALID_IDENTIFIER", "change_id must be a non-empty string", "change_id")
        if not _is_int(missing_limit) or missing_limit < 1 or missing_limit > 200:
            return self._refusal("INVALID_ARGUMENT", "missing_limit must be between 1 and 200", "missing_limit")
        if not _is_int(missing_offset) or missing_offset < 0:
            return self._refusal("INVALID_ARGUMENT", "missing_offset must be 0 or greater", "missing_offset")
        if not self._has_case_records(change_id):
            return self._refusal(
                "UNKNOWN_CHANGE",
                f"no audit, backup, readback or authorization is held for change_id {change_id}",
                "change_id",
            )

        audits = self._audits_for(change_id)
        missing_page = None
        if audits:
            audit = audits[0]
            page, next_offset, truncated = _page(list(audit.missing_keys), missing_limit, missing_offset)
            missing_page = {
                "audit_id": audit.audit_id,
                "missing_keys": page,
                "next_offset": next_offset,
                "truncated": truncated,
                "recorded_total": len(audit.missing_keys),
                "import_truncated": audit.missing_truncated,
            }

        authorizations = []
        for auth in self._auths_for(change_id):
            detail = self._authorization_detail(auth)
            detail["restore_readbacks"] = [
                self._restore_readback_view(row) for row in self._restore_readbacks_for(auth.authorization_id)
            ]
            authorizations.append(detail)

        drill = self._drill_for_change(change_id)
        return {
            "success": True,
            "change_id": change_id,
            "case_state": self._case_state(change_id),
            "audits": [self._audit_view(row) for row in audits],
            "missing_page": missing_page,
            "backups": [self._backup_view(row) for row in self._backups_for(change_id)],
            "readbacks": [self._readback_view(row) for row in self._readbacks_for(change_id)],
            "authorizations": authorizations,
            "drill_evidence": self._drill_view(drill) if drill is not None else None,
            "cross_checks": self._cross_checks(change_id),
        }

    @tool
    def list_authorizations(
        self,
        change_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List restore authorizations newest-first, including superseded and used ones.

        Args:
            change_id: Restrict to one change request, e.g. "CR-204"; omit to list every change held.
            status: Restrict to one authorization status: "issued", "used" or "superseded"; omit for all.
            limit: Maximum items to return, 1 to 200; default 50.
            offset: Number of matching items to skip, 0 or greater; default 0.

        Returns:
            items (authorization_id, change_id, backup_id, expected_restore_revision, failure_audit_id,
            reason, status, issued_at, supersession fields), next_offset (null on the last page) and
            truncated; an empty page is a valid result.
        """
        if change_id is not None and (not _is_text(change_id) or change_id == ""):
            return self._refusal("INVALID_IDENTIFIER", "change_id must be a non-empty string", "change_id")
        if status is not None and (not _is_text(status) or status not in AUTHORIZATION_STATUS_VALUES):
            return self._refusal(
                "INVALID_ARGUMENT", "status must be one of issued, used, superseded", "status"
            )
        if not _is_int(limit) or limit < 1 or limit > 200:
            return self._refusal("INVALID_ARGUMENT", "limit must be between 1 and 200", "limit")
        if not _is_int(offset) or offset < 0:
            return self._refusal("INVALID_ARGUMENT", "offset must be 0 or greater", "offset")

        rows = list(self.config.authorizations.values())
        if change_id is not None:
            rows = [row for row in rows if row.change_id == change_id]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        rows.sort(key=lambda row: (_stamp_key(row.issued_at), row.authorization_id), reverse=True)
        page, next_offset, truncated = _page(rows, limit, offset)
        return {
            "success": True,
            "items": [self._authorization_view(row) for row in page],
            "next_offset": next_offset,
            "truncated": truncated,
        }

    # -- end of public tools --


TOOL_CLASS = MigrationRestore

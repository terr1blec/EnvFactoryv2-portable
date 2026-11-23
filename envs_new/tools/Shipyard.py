"""Shipyard — HarborCloud platform engineering triage console (2026 Q3 support cycle).

The engineering triage lead imports HarborDesk support escalations, records reproduction
evidence against exact escalation versions, maintains the HARB defect ledger and release
reference, and exports versioned engineering findings to HarborDesk and Watchtower.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Shared closed vocabularies
# ---------------------------------------------------------------------------
SEVERITIES = ("SEV-1", "SEV-2", "SEV-3", "SEV-4")
COMPONENTS = ("object-storage", "compute", "api-gateway", "identity", "reporting")
ESCALATION_STATUSES = ("OPEN", "WITHDRAWN")
REPRO_OUTCOMES = ("REPRODUCED", "NOT_REPRODUCED", "INCONCLUSIVE")
TRACKER_STATUSES = ("Open", "In Progress", "Resolved", "Closed")
RESOLUTIONS = ("Fixed", "Won't Fix", "Duplicate", "Incomplete", "Cannot Reproduce")
FINDING_STATUSES = (
    "TRIAGED",
    "WORKAROUND_AVAILABLE",
    "FIX_SCHEDULED",
    "RESOLVED",
    "NOT_A_DEFECT",
    "WITHDRAWN",
)
RECIPIENTS = ("HarborDesk", "Watchtower")
FORWARD_CHAIN = ("TRIAGED", "WORKAROUND_AVAILABLE", "FIX_SCHEDULED", "RESOLVED")
OPEN_FINDING_STATUSES = ("TRIAGED", "WORKAROUND_AVAILABLE", "FIX_SCHEDULED")
EVIDENCE_REQUIRED_STATUSES = ("WORKAROUND_AVAILABLE", "FIX_SCHEDULED", "RESOLVED")

# ---------------------------------------------------------------------------
# Time helpers (no wall clock: every instant comes from state.current_time)
# ---------------------------------------------------------------------------
_NY_ZONE = None


def _ny_zone():
    global _NY_ZONE
    if _NY_ZONE is None:
        try:
            from zoneinfo import ZoneInfo

            _NY_ZONE = ZoneInfo("America/New_York")
        except Exception:  # pragma: no cover - tzdata fallback
            _NY_ZONE = timezone(timedelta(hours=-4), "EDT")
    return _NY_ZONE


class ToolError(Exception):
    """Refusal raised inside a tool; becomes the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be a timezone-aware ISO 8601 instant, e.g. 2026-09-14T12:18:00Z.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be a timezone-aware ISO 8601 instant, e.g. 2026-09-14T12:18:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise ToolError("INVALID_TIMESTAMP", f"{field} must include a UTC offset or Z.", field)
    return parsed


def _parse_calendar_date(value: str, field: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise ToolError("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ToolError("INVALID_DATE", f"{field} must be a valid calendar date in YYYY-MM-DD form.", field)


def _tail_number(text: str) -> int:
    match = re.search(r"(\d+)$", text)
    return int(match.group(1)) if match else 0


def _defect_sort_key(ref: str):
    match = re.fullmatch(r"([A-Za-z]+)-(\d+)", ref)
    if match:
        return (match.group(1), int(match.group(2)))
    return (ref, -1)


def _esc_key(escalation_id: str, escalation_version: int) -> str:
    return f"{escalation_id}#v{escalation_version}"


def _finding_key(finding_id: str, finding_version: int) -> str:
    return f"{finding_id}#v{finding_version}"


def _dispatch_key(finding_id: str, finding_version: int, recipient: str) -> str:
    return f"{finding_id}#v{finding_version}#{recipient}"


def _transition_allowed(current: str, new: str) -> bool:
    if current == "WITHDRAWN":
        return False
    if current == new:
        return True
    if new == "WITHDRAWN":
        return True
    if new == "NOT_A_DEFECT":
        return current in OPEN_FINDING_STATUSES
    if current not in FORWARD_CHAIN or new not in FORWARD_CHAIN:
        return False
    return FORWARD_CHAIN.index(new) == FORWARD_CHAIN.index(current) + 1


# ---------------------------------------------------------------------------
# Argument checks (annotations alone do not validate runtime arguments)
# ---------------------------------------------------------------------------
def _check_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise ToolError("INVALID_ARGUMENT", f"{field} must be a string.", field)
    return value


def _check_nonempty(value, field: str) -> str:
    _check_str(value, field)
    if not value.strip():
        raise ToolError("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _check_optional_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _check_str(value, field)


def _check_optional_nonempty(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _check_nonempty(value, field)


def _check_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    return value


def _check_optional_int(value, field: str) -> Optional[int]:
    if value is None:
        return None
    return _check_int(value, field)


def _check_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise ToolError("INVALID_ARGUMENT", f"{field} must be a boolean.", field)
    return value


def _check_enum(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ToolError("INVALID_ARGUMENT", f"{field} must be one of: {', '.join(allowed)}.", field)
    return value


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class ReceivedEscalation(BaseModel):
    escalation_id: str = Field(description="Stable HarborDesk escalation business identifier, e.g. ESC-2026-0007.")
    escalation_version: int = Field(ge=1, description="Version starting at 1; the highest received version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1; otherwise the immediately prior escalation_version."
    )
    status: Literal["OPEN", "WITHDRAWN"] = Field(description="OPEN or WITHDRAWN; a WITHDRAWN version is terminal.")
    case_id: str = Field(description="HarborDesk case identifier, e.g. CASE-2026-0412; immutable across versions.")
    account_id: str = Field(description="Authoritative customer account ID, e.g. ACCT-1004.")
    account_name: str = Field(description="Snapshot display label, e.g. Pine State Utilities; account_id is authoritative.")
    severity: Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"] = Field(description="Shared severity scale as received.")
    component: Literal["object-storage", "compute", "api-gateway", "identity", "reporting"] = Field(
        description="Shared component code; immutable across versions of the same escalation."
    )
    summary: str = Field(description="Free-text problem statement supplied by HarborDesk.")
    observed_at: str = Field(description="Timezone-aware instant when the customer observed the problem.")
    created_at: str = Field(description="Timezone-aware instant when HarborDesk created the escalation version.")


class ReproductionEvidence(BaseModel):
    evidence_id: str = Field(description="Shipyard-local identifier, e.g. EVID-2026-0001.")
    escalation_id: str = Field(description="Received escalation business identifier the attempt was run against.")
    escalation_version: int = Field(ge=1, description="Exact received escalation version the attempt was run against.")
    environment: str = Field(description="Build or environment under test.")
    request_pattern: str = Field(description="Request pattern exercised during triage.")
    outcome: Literal["REPRODUCED", "NOT_REPRODUCED", "INCONCLUSIVE"] = Field(
        description="Result of the attempt: REPRODUCED, NOT_REPRODUCED or INCONCLUSIVE."
    )
    note: str = Field(description="Observed behavior or other triage note.")
    attempted_at: str = Field(description="Timezone-aware instant when the attempt was run.")
    voided: bool = Field(default=False, description="True after a valid void; observation fields stay readable.")
    void_reason: Optional[str] = Field(default=None, description="Reason supplied when voided; null before voiding.")
    voided_at: Optional[str] = Field(default=None, description="Timezone-aware instant of voiding; null before voiding.")


class DefectReference(BaseModel):
    defect_ref: str = Field(description="Stable HARB project key such as HARB-4821.")
    title: str = Field(description="Short defect title.")
    component: Literal["object-storage", "compute", "api-gateway", "identity", "reporting"] = Field(
        description="Owning component; fixed at registration."
    )
    tracker_status: Literal["Open", "In Progress", "Resolved", "Closed"] = Field(description="Tracker status.")
    resolution: Optional[Literal["Fixed", "Won't Fix", "Duplicate", "Incomplete", "Cannot Reproduce"]] = Field(
        default=None, description="Null for Open or In Progress; resolution value for Resolved or Closed."
    )
    fix_version: Optional[str] = Field(default=None, description="Known release label or null.")
    duplicate_of_ref: Optional[str] = Field(
        default=None, description="Another existing defect_ref when resolution is Duplicate; otherwise null."
    )
    created_at: str = Field(description="Timezone-aware instant when the defect row was registered.")
    updated_at: str = Field(description="Timezone-aware instant of the latest defect update.")


class ReleaseVersion(BaseModel):
    fix_version: str = Field(description="Release label such as 2026.09.3.")
    component: Literal["object-storage", "compute", "api-gateway", "identity", "reporting"] = Field(
        description="Owning component code."
    )
    release_date: str = Field(description="Date-only calendar date in America/New_York (YYYY-MM-DD).")
    released: bool = Field(description="True when the release has shipped.")


class EngineeringFinding(BaseModel):
    finding_id: str = Field(description="Stable business identifier such as FIND-2026-0031.")
    finding_version: int = Field(ge=1, description="Starts at 1 and increases by one on each successful export.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1; otherwise the immediately prior finding_version."
    )
    status: Literal[
        "TRIAGED", "WORKAROUND_AVAILABLE", "FIX_SCHEDULED", "RESOLVED", "NOT_A_DEFECT", "WITHDRAWN"
    ] = Field(description="Finding lifecycle status; highest version is current.")
    escalation_id: str = Field(description="Received escalation business identifier cited by the finding.")
    escalation_version: int = Field(ge=1, description="Exact received escalation version triaged.")
    case_id: str = Field(description="Case identifier derived from the cited escalation version.")
    defect_ref: Optional[str] = Field(default=None, description="HARB defect key, or null for TRIAGED and NOT_A_DEFECT.")
    finding_summary: str = Field(description="Engineering conclusion text.")
    workaround: Optional[str] = Field(default=None, description="Customer-executable workaround, or null.")
    fix_version: Optional[str] = Field(default=None, description="Release label, null before FIX_SCHEDULED.")
    target_release_date: Optional[str] = Field(
        default=None, description="Date-only America/New_York release target, null before FIX_SCHEDULED."
    )
    updated_at: str = Field(description="Timezone-aware instant of this finding version.")
    withdrawal_reason: Optional[str] = Field(
        default=None, description="Local audit reason for a WITHDRAWN version; never part of the wire."
    )


class FindingDispatch(BaseModel):
    finding_id: str = Field(description="Finding business identifier dispatched.")
    finding_version: int = Field(ge=1, description="Specific finding version dispatched.")
    recipient: Literal["HarborDesk", "Watchtower"] = Field(description="Recipient that received the version.")
    dispatched_at: str = Field(description="Timezone-aware instant of the export.")


def _seed_escalations() -> Dict[str, ReceivedEscalation]:
    row = ReceivedEscalation(
        escalation_id="ESC-2026-0007",
        escalation_version=1,
        supersedes_version=None,
        status="OPEN",
        case_id="CASE-2026-0412",
        account_id="ACCT-1004",
        account_name="Pine State Utilities",
        severity="SEV-2",
        component="object-storage",
        summary=(
            "Multipart uploads to us-east object storage fail with HTTP 503 for roughly 18% of "
            "requests, and single-part uploads succeed."
        ),
        observed_at="2026-09-14T12:18:00Z",
        created_at="2026-09-14T12:55:00Z",
    )
    return {_esc_key(row.escalation_id, row.escalation_version): row}


def _seed_defects() -> Dict[str, DefectReference]:
    rows = [
        DefectReference(
            defect_ref="HARB-4755",
            title="Rate-limit reset race on api-gateway",
            component="api-gateway",
            tracker_status="In Progress",
            resolution=None,
            fix_version=None,
            duplicate_of_ref=None,
            created_at="2026-09-10T14:00:00Z",
            updated_at="2026-09-13T16:00:00Z",
        ),
        DefectReference(
            defect_ref="HARB-4690",
            title="SAML assertion clock skew rejects valid sign-ins",
            component="identity",
            tracker_status="Resolved",
            resolution="Fixed",
            fix_version="2026.09.2",
            duplicate_of_ref=None,
            created_at="2026-08-28T15:30:00Z",
            updated_at="2026-09-11T18:00:00Z",
        ),
    ]
    return {row.defect_ref: row for row in rows}


def _seed_releases() -> Dict[str, ReleaseVersion]:
    rows = [
        ReleaseVersion(fix_version="2026.09.2", component="identity", release_date="2026-09-11", released=True),
        ReleaseVersion(fix_version="2026.09.3", component="object-storage", release_date="2026-09-18", released=False),
        ReleaseVersion(fix_version="2026.10.1", component="object-storage", release_date="2026-10-09", released=False),
    ]
    return {row.fix_version: row for row in rows}


class ShipyardState(BaseModel):
    """Complete Shipyard state; an empty dict yields the 2026-09-14T13:00:00Z opening."""

    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="Console clock: timezone-aware instant every tool stamps and validates against.",
    )
    evidence_seq: int = Field(default=0, ge=0, description="Last issued EVID-2026-#### sequence number.")
    finding_seq: int = Field(default=30, ge=0, description="Last issued FIND-2026-#### sequence number.")
    defect_seq: int = Field(default=4820, ge=0, description="Last issued HARB-#### sequence number.")
    escalations: Dict[str, ReceivedEscalation] = Field(
        default_factory=_seed_escalations,
        description="Received HarborDesk escalation versions keyed '<escalation_id>#v<version>'.",
    )
    evidence: Dict[str, ReproductionEvidence] = Field(
        default_factory=dict, description="Reproduction attempts keyed by evidence_id."
    )
    defects: Dict[str, DefectReference] = Field(
        default_factory=_seed_defects, description="HARB defect ledger keyed by defect_ref."
    )
    releases: Dict[str, ReleaseVersion] = Field(
        default_factory=_seed_releases, description="Fix-version reference keyed by fix_version."
    )
    findings: Dict[str, EngineeringFinding] = Field(
        default_factory=dict, description="Engineering finding versions keyed '<finding_id>#v<version>'."
    )
    dispatches: Dict[str, FindingDispatch] = Field(
        default_factory=dict, description="Per-recipient dispatches keyed '<finding_id>#v<version>#<recipient>'."
    )


AUTHORING_POLICY = {
    "seed": ["/escalations", "/defects", "/releases", "/evidence", "/findings", "/dispatches"],
    "advance": ["/escalations", "/dispatches"],
    "protected": [
        "/escalations/*/escalation_id",
        "/escalations/*/escalation_version",
        "/evidence/*/evidence_id",
        "/findings/*/finding_id",
        "/findings/*/finding_version",
        "/dispatches/*/finding_id",
    ],
    "collections": {
        "/evidence": {"key": "evidence_id", "counter": "/evidence_seq", "counter_prefix": "EVID-2026-"},
        "/defects": {"key": "defect_ref", "counter": "/defect_seq", "counter_prefix": "HARB-"},
        "/releases": {"key": "fix_version"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check Shipyard domain invariants for authored seed/advance state; never mutates."""

    if mode not in ("seed", "advance"):
        raise ValueError(f"mode {mode!r} is not supported; use 'seed' or 'advance'.")

    def rows(state: dict, name: str) -> dict:
        value = state.get(name) or {}
        if not isinstance(value, dict):
            raise ValueError(f"/{name} must be an object keyed by record id.")
        return value

    escalations = rows(after, "escalations")
    evidence = rows(after, "evidence")
    defects = rows(after, "defects")
    releases = rows(after, "releases")
    findings = rows(after, "findings")
    dispatches = rows(after, "dispatches")

    if mode == "advance":
        for name in ("escalations", "evidence", "defects", "releases", "findings", "dispatches"):
            prior_rows = before.get(name) or {}
            current_rows = after.get(name) or {}
            for key, row in prior_rows.items():
                if current_rows.get(key) != row:
                    raise ValueError(
                        f"/{name}/{key} is committed history and cannot be changed or removed in advance mode; "
                        "add a new record or a new version instead."
                    )

    groups: Dict[str, List[dict]] = {}
    for key, row in escalations.items():
        expected_key = _esc_key(row.get("escalation_id"), row.get("escalation_version"))
        if key != expected_key:
            raise ValueError(f"/escalations/{key} must be keyed '{expected_key}'.")
        groups.setdefault(row["escalation_id"], []).append(row)
    for escalation_id, versions in groups.items():
        versions.sort(key=lambda r: r["escalation_version"])
        if [r["escalation_version"] for r in versions] != list(range(1, len(versions) + 1)):
            raise ValueError(f"/escalations for {escalation_id} must carry contiguous versions starting at 1.")
        first = versions[0]
        for row in versions:
            version = row["escalation_version"]
            expected_supersedes = None if version == 1 else version - 1
            if row.get("supersedes_version") != expected_supersedes:
                raise ValueError(
                    f"escalation {escalation_id} v{version} field supersedes_version must be {expected_supersedes}."
                )
            for field in ("case_id", "account_id", "component"):
                if row[field] != first[field]:
                    raise ValueError(
                        f"escalation {escalation_id} v{version} changes {field} to {row[field]!r}; "
                        f"changing {field} requires a new escalation_id (received value {first[field]!r})."
                    )

    escalation_keys = {(r["escalation_id"], r["escalation_version"]) for r in escalations.values()}
    for key, row in evidence.items():
        pair = (row.get("escalation_id"), row.get("escalation_version"))
        if pair not in escalation_keys:
            raise ValueError(
                f"/evidence/{key} cites escalation {pair[0]} version {pair[1]}, which is not received; "
                "import that escalation version first."
            )
        if row.get("voided") and not row.get("void_reason"):
            raise ValueError(f"/evidence/{key} is voided but has no void_reason; record the void reason.")

    defect_keys = set(defects.keys())
    release_keys = set(releases.keys())
    for key, row in releases.items():
        if key != row.get("fix_version"):
            raise ValueError(f"/releases/{key} must be keyed by its fix_version.")
    for key, row in defects.items():
        if key != row.get("defect_ref"):
            raise ValueError(f"/defects/{key} must be keyed by its defect_ref {row.get('defect_ref')!r}.")
        tracker_status = row.get("tracker_status")
        resolution = row.get("resolution")
        if tracker_status in ("Open", "In Progress") and resolution is not None:
            raise ValueError(f"defect {key} field resolution must be null while tracker_status is {tracker_status}.")
        if tracker_status in ("Resolved", "Closed") and resolution not in RESOLUTIONS:
            raise ValueError(
                f"defect {key} field resolution must be one of {list(RESOLUTIONS)} when tracker_status is {tracker_status}."
            )
        if resolution == "Fixed" and not row.get("fix_version"):
            raise ValueError(f"defect {key} field fix_version is required when resolution is Fixed.")
        fix_version = row.get("fix_version")
        if fix_version is not None and fix_version not in release_keys:
            raise ValueError(
                f"defect {key} field fix_version {fix_version!r} is not a known release; use one of {sorted(release_keys)}."
            )
        duplicate_of = row.get("duplicate_of_ref")
        if resolution == "Duplicate":
            if duplicate_of in (None, key) or duplicate_of not in defect_keys:
                raise ValueError(
                    f"defect {key} field duplicate_of_ref must name another existing defect when resolution is Duplicate."
                )
        elif duplicate_of is not None:
            raise ValueError(f"defect {key} field duplicate_of_ref must be null unless resolution is Duplicate.")

    findings_by_id: Dict[str, List[dict]] = {}
    for key, row in findings.items():
        finding_id = row.get("finding_id")
        version = row.get("finding_version")
        expected_key = _finding_key(finding_id, version)
        if key != expected_key:
            raise ValueError(f"/findings/{key} must be keyed '{expected_key}'.")
        pair = (row.get("escalation_id"), row.get("escalation_version"))
        if pair not in escalation_keys:
            raise ValueError(
                f"finding {finding_id} v{version} cites escalation {pair[0]} version {pair[1]}, which is not received."
            )
        cited = next(
            r for r in escalations.values() if (r["escalation_id"], r["escalation_version"]) == pair
        )
        if row.get("case_id") != cited["case_id"]:
            raise ValueError(
                f"finding {finding_id} v{version} field case_id must be {cited['case_id']!r} "
                "from the cited escalation version."
            )
        defect_ref = row.get("defect_ref")
        if defect_ref is not None and defect_ref not in defect_keys:
            raise ValueError(
                f"finding {finding_id} v{version} field defect_ref {defect_ref!r} is not a registered defect; "
                f"use one of {sorted(defect_keys)} or null."
            )
        fix_version = row.get("fix_version")
        if fix_version is not None and fix_version not in release_keys:
            raise ValueError(
                f"finding {finding_id} v{version} field fix_version {fix_version!r} is not a known release; "
                f"use one of {sorted(release_keys)} or null."
            )
        findings_by_id.setdefault(finding_id, []).append(row)
    for finding_id, versions in findings_by_id.items():
        versions.sort(key=lambda r: r["finding_version"])
        if [r["finding_version"] for r in versions] != list(range(1, len(versions) + 1)):
            raise ValueError(f"/findings for {finding_id} must carry contiguous versions starting at 1.")
        for row in versions:
            version = row["finding_version"]
            expected_supersedes = None if version == 1 else version - 1
            if row.get("supersedes_version") != expected_supersedes:
                raise ValueError(
                    f"finding {finding_id} v{version} field supersedes_version must be {expected_supersedes}."
                )

    finding_keys = {(r["finding_id"], r["finding_version"]) for r in findings.values()}
    for key, row in dispatches.items():
        pair = (row.get("finding_id"), row.get("finding_version"))
        if pair not in finding_keys:
            raise ValueError(
                f"/dispatches/{key} references finding {pair[0]} version {pair[1]}, which does not exist."
            )
        if row.get("recipient") not in RECIPIENTS:
            raise ValueError(f"/dispatches/{key} field recipient must be HarborDesk or Watchtower.")


def _escalation_wire(row: ReceivedEscalation) -> dict:
    return {
        "escalation_id": row.escalation_id,
        "escalation_version": row.escalation_version,
        "supersedes_version": row.supersedes_version,
        "status": row.status,
        "case_id": row.case_id,
        "account_id": row.account_id,
        "account_name": row.account_name,
        "severity": row.severity,
        "component": row.component,
        "summary": row.summary,
        "observed_at": row.observed_at,
        "created_at": row.created_at,
    }


def _finding_wire(row: EngineeringFinding) -> dict:
    return {
        "finding_id": row.finding_id,
        "finding_version": row.finding_version,
        "supersedes_version": row.supersedes_version,
        "status": row.status,
        "escalation_id": row.escalation_id,
        "escalation_version": row.escalation_version,
        "case_id": row.case_id,
        "defect_ref": row.defect_ref,
        "finding_summary": row.finding_summary,
        "workaround": row.workaround,
        "fix_version": row.fix_version,
        "target_release_date": row.target_release_date,
        "updated_at": row.updated_at,
    }


DATABASE_SCHEMA = [
    ReceivedEscalation,
    ReproductionEvidence,
    DefectReference,
    ReleaseVersion,
    EngineeringFinding,
    FindingDispatch,
    ShipyardState,
]


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class Shipyard:
    """HarborCloud platform engineering triage console used by the engineering triage lead."""

    def __init__(self, config: dict) -> None:
        self.config = ShipyardState(**config)

    # -- internal helpers ---------------------------------------------------
    def _local_today(self) -> date:
        return _parse_instant(self.config.current_time, "current_time").astimezone(_ny_zone()).date()

    def _escalation_versions(self, escalation_id: str) -> List[ReceivedEscalation]:
        rows = [r for r in self.config.escalations.values() if r.escalation_id == escalation_id]
        return sorted(rows, key=lambda r: r.escalation_version)

    def _escalation_withdrawn(self, escalation_id: str) -> bool:
        return any(r.status == "WITHDRAWN" for r in self.config.escalations.values() if r.escalation_id == escalation_id)

    def _findings_for(self, finding_id: str) -> List[EngineeringFinding]:
        rows = [r for r in self.config.findings.values() if r.finding_id == finding_id]
        return sorted(rows, key=lambda r: r.finding_version)

    def _current_finding(self, finding_id: str) -> Optional[EngineeringFinding]:
        rows = self._findings_for(finding_id)
        return rows[-1] if rows else None

    def _open_finding_for(self, escalation_id: str) -> Optional[EngineeringFinding]:
        finding_ids = sorted(
            {r.finding_id for r in self.config.findings.values() if r.escalation_id == escalation_id}
        )
        for finding_id in finding_ids:
            current = self._current_finding(finding_id)
            if current is not None and current.status in OPEN_FINDING_STATUSES:
                return current
        return None

    def _recipients_for(self, finding_id: str) -> List[str]:
        seen = {d.recipient for d in self.config.dispatches.values() if d.finding_id == finding_id}
        return [r for r in RECIPIENTS if r in seen]

    def _evidence_supports(self, escalation_id: str, escalation_version: int, status: str) -> bool:
        outcomes = {
            row.outcome
            for row in self.config.evidence.values()
            if row.escalation_id == escalation_id and row.escalation_version == escalation_version and not row.voided
        }
        if status in EVIDENCE_REQUIRED_STATUSES:
            return "REPRODUCED" in outcomes
        if status == "NOT_A_DEFECT":
            return ("NOT_REPRODUCED" in outcomes or "INCONCLUSIVE" in outcomes) and "REPRODUCED" not in outcomes
        return True

    def _next_evidence_id(self) -> str:
        taken = set(self.config.evidence.keys())
        number = self.config.evidence_seq + 1
        while f"EVID-2026-{number:04d}" in taken:
            number += 1
        self.config.evidence_seq = number
        return f"EVID-2026-{number:04d}"

    def _next_finding_id(self) -> str:
        taken = {row.finding_id for row in self.config.findings.values()}
        number = self.config.finding_seq + 1
        while f"FIND-2026-{number:04d}" in taken:
            number += 1
        self.config.finding_seq = number
        return f"FIND-2026-{number:04d}"

    def _next_defect_ref(self) -> str:
        taken = set(self.config.defects.keys())
        number = self.config.defect_seq + 1
        while f"HARB-{number}" in taken:
            number += 1
        self.config.defect_seq = number
        return f"HARB-{number}"

    # -- HarborDesk -> Shipyard handoff ------------------------------------
    @tool
    def import_escalation(
        self,
        escalation_id: str,
        escalation_version: int,
        supersedes_version: Optional[int],
        status: Literal["OPEN", "WITHDRAWN"],
        case_id: str,
        account_id: str,
        account_name: str,
        severity: Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"],
        component: Literal["object-storage", "compute", "api-gateway", "identity", "reporting"],
        summary: str,
        observed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        created_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive one complete HarborDesk support-escalation snapshot into Shipyard's read-only copy.

        Every wire value is stored verbatim and keyed by escalation_id and escalation_version; received
        versions are never edited and the highest version becomes current. Version 1 requires
        supersedes_version null, later versions must be the next consecutive version and supersede the
        immediately prior one, and case_id, account_id and component may never change for the same
        escalation_id. A WITHDRAWN version makes the escalation terminal.

        Args:
            escalation_id: HarborDesk escalation business identifier, e.g. ESC-2026-0007.
            escalation_version: Version number starting at 1.
            supersedes_version: Null on version 1; otherwise the immediately prior escalation_version.
            status: OPEN or WITHDRAWN.
            case_id: HarborDesk case identifier, e.g. CASE-2026-0412.
            account_id: Authoritative customer account ID, e.g. ACCT-1004.
            account_name: Snapshot customer display label, e.g. Pine State Utilities.
            severity: SEV-1, SEV-2, SEV-3 or SEV-4.
            component: object-storage, compute, api-gateway, identity or reporting.
            summary: Free-text problem statement from HarborDesk.
            observed_at: Timezone-aware ISO 8601 instant when the customer observed the problem.
            created_at: Timezone-aware ISO 8601 instant when HarborDesk created this version.

        Returns:
            The stored escalation snapshot with every received wire field; on refusal returns
            {"success": false, "error": {...}} and writes nothing.
        """
        try:
            esc_id = _check_nonempty(escalation_id, "escalation_id")
            version = _check_int(escalation_version, "escalation_version")
            if version < 1:
                raise ToolError("INVALID_ARGUMENT", "escalation_version must be at least 1.", "escalation_version")
            supersedes = _check_optional_int(supersedes_version, "supersedes_version")
            _check_enum(status, ESCALATION_STATUSES, "status")
            case = _check_nonempty(case_id, "case_id")
            account = _check_nonempty(account_id, "account_id")
            account_label = _check_str(account_name, "account_name")
            _check_enum(severity, SEVERITIES, "severity")
            _check_enum(component, COMPONENTS, "component")
            problem = _check_str(summary, "summary")
            observed_dt = _parse_instant(observed_at, "observed_at")
            created_dt = _parse_instant(created_at, "created_at")
            now_dt = _parse_instant(self.config.current_time, "current_time")
            if created_dt > now_dt:
                raise ToolError(
                    "FUTURE_CREATED_AT",
                    f"created_at {created_at} is after the console clock {self.config.current_time}.",
                    "created_at",
                )
            if observed_dt > created_dt:
                raise ToolError(
                    "OBSERVED_AFTER_CREATED",
                    f"observed_at {observed_at} is after created_at {created_at}.",
                    "observed_at",
                )

            key = _esc_key(esc_id, version)
            if key in self.config.escalations:
                raise ToolError(
                    "DUPLICATE_ESCALATION_VERSION", "Escalation version already received.", "escalation_version"
                )

            received = self._escalation_versions(esc_id)
            if received:
                first = received[0]
                for field, value in (("case_id", case), ("account_id", account), ("component", component)):
                    existing_value = getattr(first, field)
                    if existing_value != value:
                        raise ToolError(
                            "ESCALATION_IDENTITY_MISMATCH",
                            f"{field} {value!r} differs from received {field} {existing_value!r}; changing "
                            f"{field} requires withdrawing this escalation and sending a new escalation_id.",
                            field,
                        )
                if any(row.status == "WITHDRAWN" for row in received):
                    raise ToolError(
                        "ESCALATION_WITHDRAWN",
                        f"Escalation {esc_id} already has a WITHDRAWN version and accepts no further versions.",
                        "escalation_id",
                    )
                latest = received[-1].escalation_version
                if version != latest + 1:
                    raise ToolError(
                        "ESCALATION_VERSION_OUT_OF_SEQUENCE",
                        f"Escalation {esc_id} is at version {latest}; the next accepted version is {latest + 1}.",
                        "escalation_version",
                    )
                if supersedes != latest:
                    raise ToolError(
                        "INVALID_SUPERSEDES_VERSION",
                        f"Escalation {esc_id} version {version} must have supersedes_version {latest}.",
                        "supersedes_version",
                    )
            else:
                if version != 1:
                    raise ToolError(
                        "ESCALATION_VERSION_OUT_OF_SEQUENCE",
                        f"The first received version of escalation {esc_id} must be 1.",
                        "escalation_version",
                    )
                if supersedes is not None:
                    raise ToolError(
                        "INVALID_SUPERSEDES_VERSION",
                        "Version 1 requires supersedes_version null.",
                        "supersedes_version",
                    )

            row = ReceivedEscalation(
                escalation_id=esc_id,
                escalation_version=version,
                supersedes_version=supersedes,
                status=status,
                case_id=case,
                account_id=account,
                account_name=account_label,
                severity=severity,
                component=component,
                summary=problem,
                observed_at=observed_at,
                created_at=created_at,
            )
            self.config.escalations[key] = row
            return _escalation_wire(row)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_escalations(self, escalation_id: Optional[str] = None) -> dict:
        """List every received escalation version Shipyard holds, marking which version is current.

        Rows repeat the complete received wire unchanged, so support can confirm what engineering holds
        and whether a correction arrived. No state is written.

        Args:
            escalation_id: Optional escalation business identifier; omit to list all received escalations.

        Returns:
            {"escalations": [...]} with every matching version carrying its wire fields plus current true
            on the highest escalation_version of that escalation; unknown ids yield an empty list.
        """
        try:
            filter_id = None if escalation_id is None else _check_nonempty(escalation_id, "escalation_id")
            rows = sorted(
                self.config.escalations.values(), key=lambda r: (r.escalation_id, r.escalation_version)
            )
            if filter_id is not None:
                rows = [r for r in rows if r.escalation_id == filter_id]
            highest: Dict[str, int] = {}
            for row in rows:
                highest[row.escalation_id] = max(highest.get(row.escalation_id, 0), row.escalation_version)
            escalations = []
            for row in rows:
                wire = _escalation_wire(row)
                wire["current"] = row.escalation_version == highest[row.escalation_id]
                escalations.append(wire)
            return {"escalations": escalations}
        except ToolError as exc:
            return exc.envelope()

    @tool
    def record_reproduction_evidence(
        self,
        escalation_id: str,
        escalation_version: int,
        environment: str,
        request_pattern: str,
        outcome: Literal["REPRODUCED", "NOT_REPRODUCED", "INCONCLUSIVE"],
        note: str,
        attempted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record one triage reproduction attempt against an exact received escalation version.

        The attempt is append-only and supplies the evidence gates later exports rely on. Refused when the
        escalation version has not been received, when any received version of that escalation is
        WITHDRAWN, or when attempted_at is before the cited escalation version's created_at or after the
        console clock.

        Args:
            escalation_id: Received escalation business identifier.
            escalation_version: Exact received escalation version the attempt was run against.
            environment: Build or environment under test, e.g. object-storage gateway build 2026.09.2.
            request_pattern: Request pattern exercised during triage.
            outcome: REPRODUCED, NOT_REPRODUCED or INCONCLUSIVE.
            note: Observed behavior or other triage note.
            attempted_at: Timezone-aware ISO 8601 instant when the attempt was run.

        Returns:
            The full evidence row including the minted evidence_id and voided false; refusals return the
            shared error envelope and write nothing.
        """
        try:
            esc_id = _check_nonempty(escalation_id, "escalation_id")
            version = _check_int(escalation_version, "escalation_version")
            env = _check_nonempty(environment, "environment")
            pattern = _check_nonempty(request_pattern, "request_pattern")
            _check_enum(outcome, REPRO_OUTCOMES, "outcome")
            observation = _check_nonempty(note, "note")
            attempted_dt = _parse_instant(attempted_at, "attempted_at")

            escalation = self.config.escalations.get(_esc_key(esc_id, version))
            if escalation is None:
                raise ToolError(
                    "ESCALATION_VERSION_NOT_FOUND",
                    f"Escalation {esc_id} version {version} has not been received; import it first.",
                    "escalation_version",
                )
            if self._escalation_withdrawn(esc_id):
                raise ToolError(
                    "ESCALATION_WITHDRAWN",
                    f"Escalation {esc_id} has a WITHDRAWN version; no further reproduction attempts are accepted.",
                    "escalation_id",
                )
            created_dt = _parse_instant(escalation.created_at, "created_at")
            now_dt = _parse_instant(self.config.current_time, "current_time")
            if attempted_dt < created_dt:
                raise ToolError(
                    "ATTEMPT_BEFORE_ESCALATION",
                    f"attempted_at {attempted_at} precedes the cited escalation created_at {escalation.created_at}.",
                    "attempted_at",
                )
            if attempted_dt > now_dt:
                raise ToolError(
                    "FUTURE_ATTEMPT",
                    f"attempted_at {attempted_at} is after the console clock {self.config.current_time}.",
                    "attempted_at",
                )

            row = ReproductionEvidence(
                evidence_id="pending",
                escalation_id=esc_id,
                escalation_version=version,
                environment=env,
                request_pattern=pattern,
                outcome=outcome,
                note=observation,
                attempted_at=attempted_at,
                voided=False,
                void_reason=None,
                voided_at=None,
            )
            row = row.model_copy(update={"evidence_id": self._next_evidence_id()})
            self.config.evidence[row.evidence_id] = row
            return row.model_dump()
        except ToolError as exc:
            return exc.envelope()

    @tool
    def void_reproduction_evidence(self, evidence_id: str, reason: str) -> dict:
        """Void a mis-keyed or invalid reproduction attempt without rewriting its observations.

        The attempt keeps every original field and gains voided true, the supplied reason and the console
        clock instant. Voiding the last supporting attempt makes existing finding versions read back as
        evidence_stale and blocks exports that depend on the missing evidence until replacement evidence
        is recorded.

        Args:
            evidence_id: Evidence row identifier, e.g. EVID-2026-0001.
            reason: Reason the attempt is being voided; retained for audit.

        Returns:
            The updated evidence row with voided, void_reason and voided_at; refusals return the shared
            error envelope and write nothing.
        """
        try:
            evidence = _check_nonempty(evidence_id, "evidence_id")
            why = _check_nonempty(reason, "reason")
            row = self.config.evidence.get(evidence)
            if row is None:
                raise ToolError("EVIDENCE_NOT_FOUND", f"Evidence {evidence} does not exist.", "evidence_id")
            if row.voided:
                raise ToolError(
                    "EVIDENCE_ALREADY_VOIDED", f"Evidence {evidence} is already voided.", "evidence_id"
                )
            updated = row.model_copy(
                update={"voided": True, "void_reason": why, "voided_at": self.config.current_time}
            )
            self.config.evidence[evidence] = updated
            return updated.model_dump()
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_reproduction_evidence(
        self,
        escalation_id: Optional[str] = None,
        escalation_version: Optional[int] = None,
        include_voided: bool = True,
    ) -> dict:
        """List recorded and voided reproduction attempts with every caller-supplied field.

        Args:
            escalation_id: Optional escalation business identifier filter.
            escalation_version: Optional exact escalation version filter.
            include_voided: Whether to include voided attempts; defaults to true.

        Returns:
            {"evidence": [...]} of matching rows ordered by evidence_id, each with evidence_id,
            escalation_id, escalation_version, environment, request_pattern, outcome, note, attempted_at,
            voided, void_reason and voided_at; unknown filters yield an empty list.
        """
        try:
            filter_id = None if escalation_id is None else _check_nonempty(escalation_id, "escalation_id")
            filter_version = _check_optional_int(escalation_version, "escalation_version")
            keep_voided = _check_bool(include_voided, "include_voided")
            rows = sorted(self.config.evidence.values(), key=lambda r: _tail_number(r.evidence_id))
            if filter_id is not None:
                rows = [r for r in rows if r.escalation_id == filter_id]
            if filter_version is not None:
                rows = [r for r in rows if r.escalation_version == filter_version]
            if not keep_voided:
                rows = [r for r in rows if not r.voided]
            return {"evidence": [r.model_dump() for r in rows]}
        except ToolError as exc:
            return exc.envelope()

    @tool
    def register_defect_reference(
        self,
        title: str,
        component: Literal["object-storage", "compute", "api-gateway", "identity", "reporting"],
    ) -> dict:
        """Mint a new HARB defect reference for a defect triage has just identified.

        Reuse an existing defect_ref from list_defect_references for a repeat report of a known defect
        instead of minting a duplicate. New rows start as tracker_status Open with resolution, fix_version
        and duplicate_of_ref null and both timestamps at the console clock.

        Args:
            title: Short defect title.
            component: object-storage, compute, api-gateway, identity or reporting.

        Returns:
            The full defect row with its minted defect_ref (next unused HARB-#### starting at HARB-4821);
            refusals return the shared error envelope and write nothing.
        """
        try:
            label = _check_nonempty(title, "title")
            _check_enum(component, COMPONENTS, "component")
            row = DefectReference(
                defect_ref="pending",
                title=label,
                component=component,
                tracker_status="Open",
                resolution=None,
                fix_version=None,
                duplicate_of_ref=None,
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            row = row.model_copy(update={"defect_ref": self._next_defect_ref()})
            self.config.defects[row.defect_ref] = row
            return row.model_dump()
        except ToolError as exc:
            return exc.envelope()

    @tool
    def update_defect_reference(
        self,
        defect_ref: str,
        tracker_status: Literal["Open", "In Progress", "Resolved", "Closed"],
        resolution: Optional[Literal["Fixed", "Won't Fix", "Duplicate", "Incomplete", "Cannot Reproduce"]],
        fix_version: Optional[str],
        duplicate_of_ref: Optional[str],
    ) -> dict:
        """Advance or correct a defect reference's tracker status, resolution, fix version or duplicate link.

        Open and In Progress require resolution null; Resolved and Closed require a resolution. Fixed
        requires a known fix_version, Duplicate requires duplicate_of_ref naming another existing defect,
        and any non-null fix_version must name a release from list_releases. updated_at becomes the
        console clock.

        Args:
            defect_ref: Existing HARB defect key, e.g. HARB-4821.
            tracker_status: Open, In Progress, Resolved or Closed.
            resolution: Fixed, Won't Fix, Duplicate, Incomplete or Cannot Reproduce; null for Open or
                In Progress.
            fix_version: Known release label or null.
            duplicate_of_ref: Another existing defect_ref when resolution is Duplicate; otherwise null.

        Returns:
            The updated defect row; refusals return the shared error envelope and write nothing.
        """
        try:
            ref = _check_nonempty(defect_ref, "defect_ref")
            row = self.config.defects.get(ref)
            if row is None:
                raise ToolError("DEFECT_NOT_FOUND", f"Defect {ref} is not registered in Shipyard.", "defect_ref")
            _check_enum(tracker_status, TRACKER_STATUSES, "tracker_status")
            resolution_value = None
            if resolution is not None:
                resolution_value = _check_enum(resolution, RESOLUTIONS, "resolution")
            fix = _check_optional_nonempty(fix_version, "fix_version")
            duplicate = _check_optional_nonempty(duplicate_of_ref, "duplicate_of_ref")

            if tracker_status in ("Open", "In Progress"):
                if resolution_value is not None:
                    raise ToolError(
                        "STATUS_RESOLUTION_MISMATCH",
                        f"tracker_status {tracker_status} requires resolution null.",
                        "resolution",
                    )
            elif resolution_value is None:
                raise ToolError(
                    "RESOLUTION_REQUIRED",
                    f"tracker_status {tracker_status} requires a resolution from: {', '.join(RESOLUTIONS)}.",
                    "resolution",
                )
            if resolution_value == "Fixed" and fix is None:
                raise ToolError(
                    "FIX_VERSION_REQUIRED",
                    "resolution Fixed requires fix_version naming a release from list_releases.",
                    "fix_version",
                )
            if fix is not None and fix not in self.config.releases:
                raise ToolError(
                    "UNKNOWN_FIX_VERSION", f"fix_version {fix} is not a known release.", "fix_version"
                )
            if resolution_value == "Duplicate":
                if duplicate is None:
                    raise ToolError(
                        "DUPLICATE_TARGET_REQUIRED",
                        "resolution Duplicate requires duplicate_of_ref naming another existing defect.",
                        "duplicate_of_ref",
                    )
                if duplicate == ref:
                    raise ToolError(
                        "SELF_DUPLICATE", "duplicate_of_ref cannot name the defect itself.", "duplicate_of_ref"
                    )
                if duplicate not in self.config.defects:
                    raise ToolError(
                        "UNKNOWN_DUPLICATE_TARGET",
                        f"duplicate_of_ref {duplicate} is not a registered defect.",
                        "duplicate_of_ref",
                    )
            elif duplicate is not None:
                raise ToolError(
                    "DUPLICATE_TARGET_NOT_ALLOWED",
                    "duplicate_of_ref must be null unless resolution is Duplicate.",
                    "duplicate_of_ref",
                )

            updated = row.model_copy(
                update={
                    "tracker_status": tracker_status,
                    "resolution": resolution_value,
                    "fix_version": fix,
                    "duplicate_of_ref": duplicate,
                    "updated_at": self.config.current_time,
                }
            )
            self.config.defects[ref] = updated
            return updated.model_dump()
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_defect_references(
        self,
        defect_ref: Optional[str] = None,
        component: Optional[
            Literal["object-storage", "compute", "api-gateway", "identity", "reporting"]
        ] = None,
        tracker_status: Optional[Literal["Open", "In Progress", "Resolved", "Closed"]] = None,
    ) -> dict:
        """Look up defect references by key, component or tracker status.

        Args:
            defect_ref: Optional exact HARB defect key filter.
            component: Optional component filter: object-storage, compute, api-gateway, identity or
                reporting.
            tracker_status: Optional tracker status filter: Open, In Progress, Resolved or Closed.

        Returns:
            {"defects": [...]} of matching rows ordered by defect key, each with defect_ref, title,
            component, tracker_status, resolution, fix_version, duplicate_of_ref, created_at and
            updated_at; unknown filters yield an empty list.
        """
        try:
            filter_ref = None if defect_ref is None else _check_nonempty(defect_ref, "defect_ref")
            filter_component = None if component is None else _check_enum(component, COMPONENTS, "component")
            filter_status = (
                None if tracker_status is None else _check_enum(tracker_status, TRACKER_STATUSES, "tracker_status")
            )
            rows = sorted(self.config.defects.values(), key=lambda r: _defect_sort_key(r.defect_ref))
            if filter_ref is not None:
                rows = [r for r in rows if r.defect_ref == filter_ref]
            if filter_component is not None:
                rows = [r for r in rows if r.component == filter_component]
            if filter_status is not None:
                rows = [r for r in rows if r.tracker_status == filter_status]
            return {"defects": [r.model_dump() for r in rows]}
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_releases(
        self,
        component: Optional[
            Literal["object-storage", "compute", "api-gateway", "identity", "reporting"]
        ] = None,
        released: Optional[bool] = None,
    ) -> dict:
        """Read the fix-version reference so an export can choose an existing unreleased release.

        Args:
            component: Optional component filter: object-storage, compute, api-gateway, identity or
                reporting.
            released: Optional true for shipped releases or false for unreleased releases; omit for all.

        Returns:
            {"releases": [...]} ordered by release date, each with fix_version, component, release_date
            (America/New_York calendar date) and released; unknown filters yield an empty list.
        """
        try:
            filter_component = None if component is None else _check_enum(component, COMPONENTS, "component")
            filter_released = None if released is None else _check_bool(released, "released")
            rows = sorted(self.config.releases.values(), key=lambda r: (r.release_date, r.fix_version))
            if filter_component is not None:
                rows = [r for r in rows if r.component == filter_component]
            if filter_released is not None:
                rows = [r for r in rows if r.released is filter_released]
            return {"releases": [r.model_dump() for r in rows]}
        except ToolError as exc:
            return exc.envelope()

    @tool
    def export_engineering_finding(
        self,
        escalation_id: str,
        escalation_version: int,
        status: Literal[
            "TRIAGED", "WORKAROUND_AVAILABLE", "FIX_SCHEDULED", "RESOLVED", "NOT_A_DEFECT", "WITHDRAWN"
        ],
        defect_ref: Optional[str],
        finding_summary: str,
        workaround: Optional[str],
        fix_version: Optional[str],
        target_release_date: Annotated[Optional[str], Field(json_schema_extra={"format": "date"})],
        recipients: List[Literal["HarborDesk", "Watchtower"]],
        finding_id: Optional[str] = None,
        withdrawal_reason: Optional[str] = None,
    ) -> dict:
        """Create the next version of an engineering finding and dispatch it to the named recipients.

        Omit finding_id to mint a new FIND-2026-#### at version 1; supply it to append the next version with
        supersedes_version equal to the highest existing version. Status must stay forward-only
        (TRIAGED, WORKAROUND_AVAILABLE, FIX_SCHEDULED, RESOLVED, or the terminal NOT_A_DEFECT and
        WITHDRAWN branches). WORKAROUND_AVAILABLE, FIX_SCHEDULED and RESOLVED need a non-voided
        REPRODUCED attempt on the cited escalation version; NOT_A_DEFECT needs a non-voided NOT_REPRODUCED
        or INCONCLUSIVE attempt and no non-voided REPRODUCED attempt. defect_ref is null for TRIAGED and
        NOT_A_DEFECT and must name a registered defect otherwise; fix_version must name an unreleased
        release; workaround is required for WORKAROUND_AVAILABLE and null for TRIAGED and NOT_A_DEFECT.
        Once the escalation has a WITHDRAWN version the finding may be exported once more only as
        WITHDRAWN, to every recipient that already holds a version.

        Args:
            escalation_id: Received escalation business identifier cited by the finding.
            escalation_version: Exact received escalation version this version triages.
            status: TRIAGED, WORKAROUND_AVAILABLE, FIX_SCHEDULED, RESOLVED, NOT_A_DEFECT or WITHDRAWN.
            defect_ref: HARB defect key or null; null is required for TRIAGED and NOT_A_DEFECT.
            finding_summary: Engineering conclusion text.
            workaround: Customer-executable workaround, or null when none is available.
            fix_version: Release label such as 2026.09.3; null before FIX_SCHEDULED.
            target_release_date: Date-only America/New_York target in YYYY-MM-DD form; null before
                FIX_SCHEDULED.
            recipients: Non-empty unique set of recipients: HarborDesk and/or Watchtower.
            finding_id: Existing finding business ID for a correction; omit to mint a new finding.
            withdrawal_reason: Required only when status is WITHDRAWN; local audit text outside the wire.

        Returns:
            The complete exported wire snapshot (finding_id, finding_version, supersedes_version, status,
            escalation_id, escalation_version, case_id, defect_ref, finding_summary, workaround,
            fix_version, target_release_date, updated_at); refusals return the shared error envelope and
            write nothing.
        """
        try:
            esc_id = _check_nonempty(escalation_id, "escalation_id")
            version = _check_int(escalation_version, "escalation_version")
            _check_enum(status, FINDING_STATUSES, "status")
            defect = _check_optional_nonempty(defect_ref, "defect_ref")
            summary = _check_nonempty(finding_summary, "finding_summary")
            remedy = _check_optional_nonempty(workaround, "workaround")
            fix = _check_optional_nonempty(fix_version, "fix_version")
            target_text = None if target_release_date is None else _check_str(
                target_release_date, "target_release_date"
            )
            target = None if target_text is None else _parse_calendar_date(target_text, "target_release_date")

            if not isinstance(recipients, list) or not recipients:
                raise ToolError(
                    "INVALID_RECIPIENTS",
                    "recipients must be a non-empty array of HarborDesk and/or Watchtower.",
                    "recipients",
                )
            chosen: List[str] = []
            for item in recipients:
                _check_enum(item, RECIPIENTS, "recipients")
                if item in chosen:
                    raise ToolError(
                        "DUPLICATE_RECIPIENT", f"recipients lists {item} more than once.", "recipients"
                    )
                chosen.append(item)

            escalation = self.config.escalations.get(_esc_key(esc_id, version))
            if escalation is None:
                raise ToolError(
                    "ESCALATION_VERSION_NOT_FOUND",
                    f"Escalation {esc_id} version {version} has not been received; import it first.",
                    "escalation_version",
                )
            escalation_withdrawn = self._escalation_withdrawn(esc_id)

            prior: Optional[EngineeringFinding] = None
            if finding_id is not None:
                requested_id = _check_nonempty(finding_id, "finding_id")
                prior = self._current_finding(requested_id)
                if prior is None:
                    raise ToolError(
                        "FINDING_NOT_FOUND",
                        f"Finding {requested_id} does not exist; omit finding_id to start a new finding.",
                        "finding_id",
                    )
                if prior.escalation_id != esc_id:
                    raise ToolError(
                        "FINDING_ESCALATION_MISMATCH",
                        f"Finding {prior.finding_id} cites escalation {prior.escalation_id}; it cannot move to "
                        f"escalation {esc_id}.",
                        "escalation_id",
                    )
                if prior.case_id != escalation.case_id:
                    raise ToolError(
                        "CASE_MISMATCH",
                        f"Finding {prior.finding_id} keeps case_id {prior.case_id} but the cited escalation "
                        f"version carries {escalation.case_id}.",
                        "escalation_version",
                    )
                if prior.status == "WITHDRAWN":
                    raise ToolError(
                        "FINDING_WITHDRAWN",
                        f"Finding {prior.finding_id} is WITHDRAWN and final; start a new finding if new triage "
                        "is needed.",
                        "finding_id",
                    )
                if not _transition_allowed(prior.status, status):
                    raise ToolError(
                        "STATUS_TRANSITION_INVALID",
                        f"Finding {prior.finding_id} is {prior.status}; status {status} is not an allowed "
                        "forward step.",
                        "status",
                    )
            else:
                open_existing = self._open_finding_for(esc_id)
                if open_existing is not None:
                    raise ToolError(
                        "EXISTING_OPEN_FINDING",
                        f"Escalation {esc_id} already has open finding {open_existing.finding_id} "
                        f"v{open_existing.finding_version}; supply finding_id to add a version.",
                        "finding_id",
                    )

            if escalation_withdrawn:
                if prior is None:
                    raise ToolError(
                        "ESCALATION_WITHDRAWN",
                        f"Escalation {esc_id} is WITHDRAWN; no finding may be created for it.",
                        "escalation_id",
                    )
                if status != "WITHDRAWN":
                    raise ToolError(
                        "RETIREMENT_REQUIRED",
                        f"Escalation {esc_id} is WITHDRAWN; finding {prior.finding_id} may only be exported "
                        "once more with status WITHDRAWN.",
                        "status",
                    )
                already = self._recipients_for(prior.finding_id)
                missing = [r for r in already if r not in chosen]
                if missing:
                    raise ToolError(
                        "RECIPIENTS_MISSING",
                        f"Withdrawal of {prior.finding_id} must also go to {', '.join(missing)}, which already "
                        "hold a version.",
                        "recipients",
                    )

            if status in EVIDENCE_REQUIRED_STATUSES:
                if not self._evidence_supports(esc_id, version, status):
                    raise ToolError(
                        "EVIDENCE_REQUIRED",
                        f"status {status} requires a non-voided REPRODUCED attempt on escalation {esc_id} "
                        f"version {version}.",
                        "status",
                    )
            elif status == "NOT_A_DEFECT":
                if not self._evidence_supports(esc_id, version, status):
                    raise ToolError(
                        "EVIDENCE_REQUIRED",
                        f"status NOT_A_DEFECT requires a non-voided NOT_REPRODUCED or INCONCLUSIVE attempt on "
                        f"escalation {esc_id} version {version} and no non-voided REPRODUCED attempt.",
                        "status",
                    )

            if status in ("TRIAGED", "NOT_A_DEFECT"):
                if defect is not None:
                    raise ToolError(
                        "DEFECT_REF_NOT_ALLOWED",
                        f"status {status} requires defect_ref null.",
                        "defect_ref",
                    )
            elif status in EVIDENCE_REQUIRED_STATUSES:
                if defect is None:
                    raise ToolError(
                        "DEFECT_REF_REQUIRED",
                        f"status {status} requires defect_ref naming a registered HARB defect.",
                        "defect_ref",
                    )
                if defect not in self.config.defects:
                    raise ToolError(
                        "UNKNOWN_DEFECT_REF",
                        f"defect_ref {defect} is not registered in Shipyard; register it first.",
                        "defect_ref",
                    )
            elif defect is not None and defect not in self.config.defects:
                raise ToolError(
                    "UNKNOWN_DEFECT_REF",
                    f"defect_ref {defect} is not registered in Shipyard; register it first or use null.",
                    "defect_ref",
                )

            if status in ("TRIAGED", "NOT_A_DEFECT"):
                if remedy is not None:
                    raise ToolError(
                        "WORKAROUND_NOT_ALLOWED", f"status {status} requires workaround null.", "workaround"
                    )
            elif status == "WORKAROUND_AVAILABLE" and remedy is None:
                raise ToolError(
                    "WORKAROUND_REQUIRED",
                    "status WORKAROUND_AVAILABLE requires a customer-executable workaround.",
                    "workaround",
                )

            if status in ("TRIAGED", "WORKAROUND_AVAILABLE", "NOT_A_DEFECT"):
                if fix is not None or target is not None:
                    raise ToolError(
                        "FIX_SCHEDULE_NOT_ALLOWED",
                        f"status {status} requires fix_version and target_release_date null.",
                        "fix_version",
                    )
            elif status == "FIX_SCHEDULED":
                if fix is None or target is None:
                    raise ToolError(
                        "FIX_SCHEDULE_REQUIRED",
                        "status FIX_SCHEDULED requires both fix_version and target_release_date.",
                        "fix_version",
                    )
            elif status == "RESOLVED" and fix is None:
                raise ToolError(
                    "FIX_VERSION_REQUIRED", "status RESOLVED requires fix_version.", "fix_version"
                )

            if fix is not None:
                release = self.config.releases.get(fix)
                if release is None:
                    raise ToolError(
                        "UNKNOWN_FIX_VERSION",
                        f"fix_version {fix} is not a known release; use one from list_releases.",
                        "fix_version",
                    )
                if status in EVIDENCE_REQUIRED_STATUSES and release.released:
                    raise ToolError(
                        "FIX_VERSION_RELEASED",
                        f"fix_version {fix} already shipped on {release.release_date}; schedule a later release.",
                        "fix_version",
                    )

            entering_schedule = status == "FIX_SCHEDULED" and (prior is None or prior.status != "FIX_SCHEDULED")
            if entering_schedule and target is not None:
                today = self._local_today()
                if target < today:
                    raise ToolError(
                        "TARGET_DATE_IN_PAST",
                        f"target_release_date {target.isoformat()} precedes the current America/New_York date "
                        f"{today.isoformat()}.",
                        "target_release_date",
                    )

            reason: Optional[str] = None
            if status == "WITHDRAWN":
                if withdrawal_reason is None or not isinstance(withdrawal_reason, str) or not withdrawal_reason.strip():
                    raise ToolError(
                        "WITHDRAWAL_REASON_REQUIRED",
                        "status WITHDRAWN requires withdrawal_reason.",
                        "withdrawal_reason",
                    )
                reason = withdrawal_reason
            elif withdrawal_reason is not None:
                raise ToolError(
                    "WITHDRAWAL_REASON_NOT_ALLOWED",
                    f"status {status} forbids withdrawal_reason.",
                    "withdrawal_reason",
                )

            now_text = self.config.current_time
            now_dt = _parse_instant(now_text, "current_time")
            if now_dt < _parse_instant(escalation.created_at, "created_at"):
                raise ToolError(
                    "TIME_VIOLATION",
                    f"updated_at {now_text} precedes the cited escalation created_at {escalation.created_at}.",
                    "updated_at",
                )
            if prior is not None and now_dt < _parse_instant(prior.updated_at, "updated_at"):
                raise ToolError(
                    "TIME_VIOLATION",
                    f"updated_at {now_text} precedes the prior version updated_at {prior.updated_at}.",
                    "updated_at",
                )

            if prior is None:
                new_id = self._next_finding_id()
                new_version = 1
                supersedes = None
            else:
                new_id = prior.finding_id
                new_version = prior.finding_version + 1
                supersedes = prior.finding_version

            row = EngineeringFinding(
                finding_id=new_id,
                finding_version=new_version,
                supersedes_version=supersedes,
                status=status,
                escalation_id=esc_id,
                escalation_version=version,
                case_id=escalation.case_id,
                defect_ref=defect,
                finding_summary=summary,
                workaround=remedy,
                fix_version=fix,
                target_release_date=None if target is None else target.isoformat(),
                updated_at=now_text,
                withdrawal_reason=reason,
            )
            self.config.findings[_finding_key(new_id, new_version)] = row
            for recipient in chosen:
                self.config.dispatches[_dispatch_key(new_id, new_version, recipient)] = FindingDispatch(
                    finding_id=new_id,
                    finding_version=new_version,
                    recipient=recipient,
                    dispatched_at=now_text,
                )
            return _finding_wire(row)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_engineering_findings(
        self, finding_id: Optional[str] = None, escalation_id: Optional[str] = None
    ) -> dict:
        """Read every finding version plus which version each recipient currently holds.

        Each returned version repeats its complete wire values and adds the computed current flag,
        evidence_stale (current non-voided evidence no longer supports that status), retirement_required
        (the escalation is WITHDRAWN and the version is not) and the local withdrawal_reason.

        Args:
            finding_id: Optional finding business identifier filter.
            escalation_id: Optional escalation business identifier filter.

        Returns:
            {"findings": [...], "recipient_status": [...]} where recipient_status carries finding_id,
            recipient, highest_version and last_dispatched_at per recipient that holds a version; unknown
            filters yield empty arrays.
        """
        try:
            filter_finding = None if finding_id is None else _check_nonempty(finding_id, "finding_id")
            filter_escalation = None if escalation_id is None else _check_nonempty(escalation_id, "escalation_id")
            rows = sorted(self.config.findings.values(), key=lambda r: (r.finding_id, r.finding_version))
            if filter_finding is not None:
                rows = [r for r in rows if r.finding_id == filter_finding]
            if filter_escalation is not None:
                rows = [r for r in rows if r.escalation_id == filter_escalation]

            highest: Dict[str, int] = {}
            for row in rows:
                highest[row.finding_id] = max(highest.get(row.finding_id, 0), row.finding_version)

            findings = []
            for row in rows:
                wire = _finding_wire(row)
                wire["current"] = row.finding_version == highest[row.finding_id]
                wire["evidence_stale"] = not self._evidence_supports(
                    row.escalation_id, row.escalation_version, row.status
                )
                wire["retirement_required"] = (
                    self._escalation_withdrawn(row.escalation_id) and row.status != "WITHDRAWN"
                )
                wire["withdrawal_reason"] = row.withdrawal_reason
                findings.append(wire)

            relevant = {row.finding_id for row in rows}
            aggregate: Dict[tuple, tuple] = {}
            for dispatch in self.config.dispatches.values():
                if dispatch.finding_id not in relevant:
                    continue
                key = (dispatch.finding_id, dispatch.recipient)
                stamp = _parse_instant(dispatch.dispatched_at, "dispatched_at")
                previous = aggregate.get(key)
                if previous is None or dispatch.finding_version > previous[0] or (
                    dispatch.finding_version == previous[0] and stamp > previous[1]
                ):
                    aggregate[key] = (dispatch.finding_version, stamp, dispatch.dispatched_at)

            recipient_status = [
                {
                    "finding_id": key[0],
                    "recipient": key[1],
                    "highest_version": aggregate[key][0],
                    "last_dispatched_at": aggregate[key][2],
                }
                for key in sorted(aggregate.keys())
            ]
            return {"findings": findings, "recipient_status": recipient_status}
        except ToolError as exc:
            return exc.envelope()


TOOL_CLASS = Shipyard

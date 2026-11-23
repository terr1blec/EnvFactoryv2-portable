"""Watchtower — HarborCloud major-incident commander console.

Imports HarborDesk incident referrals and Shipyard engineering findings, opens and
versions authoritative incidents, records impact and status, and exports versioned
status snapshots to HarborDesk.
"""

from datetime import date, datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


EASTERN = ZoneInfo("America/New_York")

COMPONENT_CODES: Tuple[str, ...] = (
    "object-storage",
    "compute",
    "api-gateway",
    "identity",
    "reporting",
)
SEVERITY_CODES: Tuple[str, ...] = ("SEV-1", "SEV-2", "SEV-3", "SEV-4")
INCIDENT_STATUSES: Tuple[str, ...] = ("INVESTIGATING", "IDENTIFIED", "MONITORING", "RESOLVED")
INCIDENT_STATUS_ORDER: Dict[str, int] = {code: idx for idx, code in enumerate(INCIDENT_STATUSES)}
REFERRAL_STATUSES: Tuple[str, ...] = ("OPEN", "WITHDRAWN")
FINDING_STATUSES: Tuple[str, ...] = (
    "TRIAGED",
    "WORKAROUND_AVAILABLE",
    "FIX_SCHEDULED",
    "RESOLVED",
    "NOT_A_DEFECT",
    "WITHDRAWN",
)

ComponentCode = Literal["object-storage", "compute", "api-gateway", "identity", "reporting"]
SeverityCode = Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]
IncidentStatus = Literal["INVESTIGATING", "IDENTIFIED", "MONITORING", "RESOLVED"]
ReferralStatus = Literal["OPEN", "WITHDRAWN"]
FindingStatus = Literal[
    "TRIAGED",
    "WORKAROUND_AVAILABLE",
    "FIX_SCHEDULED",
    "RESOLVED",
    "NOT_A_DEFECT",
    "WITHDRAWN",
]


# --------------------------------------------------------------------------- #
# Refusal envelope
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    """Internal carrier for a controlled, state-preserving refusal."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise _Refusal(code, message, field)


# --------------------------------------------------------------------------- #
# Primitive validation helpers (explicit runtime contract enforcement)
# --------------------------------------------------------------------------- #
def _as_str(value, field: str, *, non_empty: bool = True) -> str:
    if not isinstance(value, str):
        _refuse("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if non_empty and not value.strip():
        _refuse("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _as_optional_str(value, field: str, *, non_empty: bool = True) -> Optional[str]:
    if value is None:
        return None
    return _as_str(value, field, non_empty=non_empty)


def _as_int(value, field: str, *, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        _refuse("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    return value


def _as_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        _refuse("INVALID_ARGUMENT", f"{field} must be an array of strings.", field)
    items: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            _refuse("INVALID_ARGUMENT", f"{field} must contain only non-empty strings.", field)
        items.append(item)
    if len(set(items)) != len(items):
        _refuse("INVALID_ARGUMENT", f"{field} must not repeat the same ID.", field)
    return items


def _parse_instant(value, field: str) -> datetime:
    text = _as_str(value, field)
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        _refuse(
            "INVALID_TIMESTAMP",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-09-14T15:05:00Z.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        _refuse(
            "INVALID_TIMESTAMP",
            f"{field} must carry an explicit UTC offset (for example a trailing Z).",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _quiet_instant(text) -> Optional[datetime]:
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_calendar_date(value, field: str) -> date:
    text = _as_str(value, field)
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        _refuse("INVALID_DATE", f"{field} must be an America/New_York calendar date in YYYY-MM-DD form.", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        _refuse("INVALID_DATE", f"{field} must be a valid calendar date in America/New_York.", field)


def _as_components(value) -> List[str]:
    items = _as_str_list(value, "affected_components")
    if not items:
        _refuse("INVALID_COMPONENT", "affected_components must contain at least one component code.", "affected_components")
    for code in items:
        if code not in COMPONENT_CODES:
            _refuse(
                "INVALID_COMPONENT",
                f"affected_components contains unknown component {code!r}; valid codes are {', '.join(COMPONENT_CODES)}.",
                "affected_components",
            )
    return items


def _row_key(business_id: str, version: int) -> str:
    return f"{business_id}#{version}"


def _link_key(incident_id: str, status_version: int, finding_id: str, finding_version: int) -> str:
    return f"{incident_id}#{status_version}#{finding_id}@{finding_version}"


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #
class ComponentReference(BaseModel):
    """Closed shared component vocabulary row."""

    code: ComponentCode = Field(..., description="Shared component code.")
    description: str = Field(..., description="Human-readable meaning of the component code.")


class SeverityReference(BaseModel):
    """Closed shared severity vocabulary row."""

    code: SeverityCode = Field(..., description="Shared severity code.")
    description: str = Field(..., description="Human-readable meaning of the severity code.")


class AccountReference(BaseModel):
    """Read-only shared customer-account label owned by HarborDesk."""

    account_id: str = Field(..., description="Authoritative shared account ID such as ACCT-1004.")
    account_name: str = Field(..., description="HarborDesk-owned snapshot display label, not authoritative.")


class Incident(BaseModel):
    """Stable authoritative major-incident header owned by Watchtower."""

    incident_id: str = Field(..., description="Watchtower-assigned stable ID in INC-YYYY-NNNN format.")
    referral_id: str = Field(..., description="Business ID of the referral that opened the incident.")
    referral_version: int = Field(..., ge=1, description="Exact referral version cited at opening.")
    current_status_version: int = Field(..., ge=1, description="Highest status_version for the incident.")


class IncidentVersion(BaseModel):
    """Immutable complete incident snapshot for one status_version."""

    incident_id: str = Field(..., description="Stable incident business ID shared by all versions.")
    status_version: int = Field(..., ge=1, description="Version number within the incident, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null on version 1, otherwise the immediately prior status_version."
    )
    status: IncidentStatus = Field(..., description="INVESTIGATING, IDENTIFIED, MONITORING or RESOLVED.")
    severity: SeverityCode = Field(..., description="SEV-1, SEV-2, SEV-3 or SEV-4.")
    affected_components: List[ComponentCode] = Field(
        ..., description="Unordered set of shared component codes affected at this version."
    )
    impact_summary: str = Field(..., description="Commander's customer-impact assessment for this version.")
    started_at: str = Field(..., description="Timezone-aware instant when impact began.")
    resolved_at: Optional[str] = Field(
        default=None, description="Instant the incident resolved, or null outside the RESOLVED status."
    )
    referral_id: str = Field(..., description="Origin referral business ID, immutable across versions.")
    updated_at: str = Field(..., description="Timezone-aware instant of this version's event.")
    change_explanation: str = Field(..., description="Local non-empty rationale; not part of the export wire.")
    last_exported_at: Optional[str] = Field(
        default=None, description="Local instant this version was last exported to HarborDesk, or null."
    )


class ReceivedIncidentReferral(BaseModel):
    """Verbatim imported HarborDesk incident-referral snapshot."""

    referral_id: str = Field(..., description="Stable referral business ID assigned by HarborDesk.")
    referral_version: int = Field(..., ge=1, description="Version number within the referral, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null on version 1, otherwise the immediately prior referral_version."
    )
    status: ReferralStatus = Field(..., description="OPEN or WITHDRAWN.")
    referred_at: str = Field(..., description="Timezone-aware instant when HarborDesk referred the incident.")
    severity: SeverityCode = Field(..., description="SEV-1, SEV-2, SEV-3 or SEV-4 as sent by HarborDesk.")
    component: ComponentCode = Field(..., description="Single shared component code named by the referral.")
    summary: str = Field(..., description="HarborDesk's incident summary.")
    first_seen_at: str = Field(..., description="Timezone-aware instant when the condition was first observed.")
    affected_account_ids: List[str] = Field(
        default_factory=list, description="Unordered set of shared account IDs affected by the referral."
    )
    case_ids: List[str] = Field(
        default_factory=list, description="Unordered set of HarborDesk case IDs linked to the referral."
    )


class ReceivedEngineeringFinding(BaseModel):
    """Verbatim imported Shipyard engineering-finding snapshot."""

    finding_id: str = Field(..., description="Stable finding business ID assigned by Shipyard.")
    finding_version: int = Field(..., ge=1, description="Version number within the finding, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Null on version 1, otherwise the immediately prior finding_version."
    )
    status: FindingStatus = Field(
        ...,
        description="TRIAGED, WORKAROUND_AVAILABLE, FIX_SCHEDULED, RESOLVED, NOT_A_DEFECT or WITHDRAWN.",
    )
    escalation_id: str = Field(..., description="Business ID of the support escalation this finding triaged.")
    escalation_version: int = Field(..., ge=1, description="Exact escalation_version triaged by this finding version.")
    case_id: str = Field(..., description="HarborDesk case ID, immutable across finding versions.")
    defect_ref: Optional[str] = Field(default=None, description="Defect reference, or null when no defect is identified.")
    finding_summary: str = Field(..., description="Engineering summary of the finding.")
    workaround: Optional[str] = Field(default=None, description="Workaround text, or null when none is available.")
    fix_version: Optional[str] = Field(default=None, description="Fix version, non-null for FIX_SCHEDULED and RESOLVED.")
    target_release_date: Optional[str] = Field(
        default=None, description="Calendar date in America/New_York, non-null for FIX_SCHEDULED and RESOLVED."
    )
    updated_at: str = Field(..., description="Timezone-aware instant of this finding version's event.")


class EvidenceLink(BaseModel):
    """Watchtower-local link recording exactly which finding version an incident version cited."""

    incident_id: str = Field(..., description="Incident whose version cited the finding.")
    status_version: int = Field(..., ge=1, description="Exact incident status_version that cited the finding.")
    finding_id: str = Field(..., description="Cited finding business ID.")
    finding_version: int = Field(..., ge=1, description="Exact cited finding_version.")


def _default_components() -> Dict[str, ComponentReference]:
    return {
        "object-storage": ComponentReference(
            code="object-storage", description="Object storage service, including us-east multipart uploads."
        ),
        "compute": ComponentReference(code="compute", description="Compute instances and container runtime."),
        "api-gateway": ComponentReference(code="api-gateway", description="Public API gateway and request routing."),
        "identity": ComponentReference(code="identity", description="Authentication, SSO and access-token issuance."),
        "reporting": ComponentReference(code="reporting", description="Reporting and analytics pipeline."),
    }


def _default_severities() -> Dict[str, SeverityReference]:
    return {
        "SEV-1": SeverityReference(code="SEV-1", description="Platform-wide outage or critical business impact."),
        "SEV-2": SeverityReference(code="SEV-2", description="Major function impaired."),
        "SEV-3": SeverityReference(code="SEV-3", description="Degraded or limited impact."),
        "SEV-4": SeverityReference(code="SEV-4", description="Question or cosmetic issue."),
    }


def _default_accounts() -> Dict[str, AccountReference]:
    rows = [
        ("ACCT-1001", "Casco Bay Health"),
        ("ACCT-1002", "Kestrel Freight"),
        ("ACCT-1003", "North Atlantic Title"),
        ("ACCT-1004", "Pine State Utilities"),
        ("ACCT-1005", "Breakwater Analytics"),
    ]
    return {account_id: AccountReference(account_id=account_id, account_name=name) for account_id, name in rows}


class WatchtowerState(BaseModel):
    """Complete Watchtower console state."""

    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="Console clock: timezone-aware ISO 8601 instant used to stamp new records and judge 'now'.",
    )
    incident_seq: int = Field(
        default=28,
        ge=0,
        description="Last issued numeric suffix of the INC-<year>-<NNNN> incident identifier sequence.",
    )
    components: Dict[str, ComponentReference] = Field(
        default_factory=_default_components, description="Closed shared component vocabulary keyed by code."
    )
    severities: Dict[str, SeverityReference] = Field(
        default_factory=_default_severities, description="Closed shared severity vocabulary keyed by code."
    )
    accounts: Dict[str, AccountReference] = Field(
        default_factory=_default_accounts, description="Read-only shared account labels keyed by account_id."
    )
    incidents: Dict[str, Incident] = Field(
        default_factory=dict, description="Authoritative incident headers keyed by incident_id."
    )
    incident_versions: Dict[str, IncidentVersion] = Field(
        default_factory=dict,
        description="Immutable incident status snapshots keyed by '<incident_id>#<status_version>'.",
    )
    evidence_links: Dict[str, EvidenceLink] = Field(
        default_factory=dict,
        description="Local evidence links keyed by '<incident_id>#<status_version>#<finding_id>@<finding_version>'.",
    )
    received_referrals: Dict[str, ReceivedIncidentReferral] = Field(
        default_factory=dict,
        description="Verbatim imported HarborDesk referral snapshots keyed by '<referral_id>#<referral_version>'.",
    )
    received_findings: Dict[str, ReceivedEngineeringFinding] = Field(
        default_factory=dict,
        description="Verbatim imported Shipyard finding snapshots keyed by '<finding_id>#<finding_version>'.",
    )


AUTHORING_POLICY = {
    "seed": [
        "/received_referrals",
        "/received_findings",
        "/incidents",
        "/incident_versions",
        "/evidence_links",
    ],
    "advance": ["/incident_versions/*/last_exported_at"],
    "protected": [
        "/incidents/*/incident_id",
        "/incidents/*/referral_id",
        "/incidents/*/referral_version",
        "/incident_versions/*/incident_id",
        "/incident_versions/*/status_version",
        "/incident_versions/*/supersedes_version",
        "/received_referrals/*/referral_id",
        "/received_referrals/*/referral_version",
        "/received_findings/*/finding_id",
        "/received_findings/*/finding_version",
    ],
    "collections": {
        "/incidents": {
            "key": "incident_id",
            "counter": "/incident_seq",
            "counter_prefix": "INC-2026-",
            "counter_offset": 0,
        },
        "/components": {"key": "code"},
        "/severities": {"key": "code"},
        "/accounts": {"key": "account_id"},
    },
}

_VERSION_HISTORY_FIELDS = (
    "incident_id",
    "status_version",
    "supersedes_version",
    "status",
    "severity",
    "affected_components",
    "impact_summary",
    "started_at",
    "resolved_at",
    "referral_id",
    "updated_at",
    "change_explanation",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants for authoring edits. Raises ValueError; never mutates inputs."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}; expected 'seed' or 'advance'")

    before_versions = before.get("incident_versions") or {}
    after_versions = after.get("incident_versions") or {}

    for key, old in before_versions.items():
        new = after_versions.get(key)
        if new is None:
            raise ValueError(
                f"incident_versions[{key}] would be deleted; committed version history must remain readable"
            )
        for field in _VERSION_HISTORY_FIELDS:
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"incident_versions[{key}].{field} would change from {old.get(field)!r} to "
                    f"{new.get(field)!r}; create a new status_version instead of rewriting a committed version"
                )

    for collection in ("received_referrals", "received_findings"):
        before_rows = before.get(collection) or {}
        after_rows = after.get(collection) or {}
        for key, old in before_rows.items():
            new = after_rows.get(key)
            if new is None:
                raise ValueError(
                    f"{collection}[{key}] would be deleted; received peer snapshots must remain readable verbatim"
                )
            if new != old:
                changed = sorted(f for f in set(old) | set(new) if old.get(f) != new.get(f))
                raise ValueError(
                    f"{collection}[{key}] is an immutable received snapshot but {', '.join(changed)} would change"
                )

    for collection in ("components", "severities", "accounts"):
        before_rows = before.get(collection) or {}
        after_rows = after.get(collection) or {}
        for key, old in before_rows.items():
            if after_rows.get(key) != old:
                raise ValueError(
                    f"{collection}[{key}] is shared reference data and must stay exactly {old!r}"
                )

    incidents = after.get("incidents") or {}
    referrals = after.get("received_referrals") or {}
    findings = after.get("received_findings") or {}
    links = after.get("evidence_links") or {}

    for incident_id, incident in incidents.items():
        if incident.get("incident_id") != incident_id:
            raise ValueError(
                f"incidents[{incident_id}].incident_id is {incident.get('incident_id')!r}; "
                f"a row must be stored under its own incident_id"
            )
        referral_key = f"{incident.get('referral_id')}#{incident.get('referral_version')}"
        if referral_key not in referrals:
            raise ValueError(
                f"incidents[{incident_id}] cites referral {referral_key} which is not stored in received_referrals"
            )
        versions = [v for v in after_versions.values() if v.get("incident_id") == incident_id]
        numbers = sorted(v.get("status_version") for v in versions)
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"incidents[{incident_id}] must have contiguous status versions 1..{len(numbers)}; found {numbers}"
            )
        if incident.get("current_status_version") != (numbers[-1] if numbers else None):
            raise ValueError(
                f"incidents[{incident_id}].current_status_version must equal its highest version "
                f"{numbers[-1] if numbers else None}"
            )
        for version in versions:
            number = version.get("status_version")
            if number == 1:
                if version.get("supersedes_version") is not None:
                    raise ValueError(
                        f"incident versions[{incident_id}#1].supersedes_version must be null; got "
                        f"{version.get('supersedes_version')!r}"
                    )
            elif version.get("supersedes_version") != number - 1:
                raise ValueError(
                    f"incident versions[{incident_id}#{number}].supersedes_version must be {number - 1}; got "
                    f"{version.get('supersedes_version')!r}"
                )
            resolved = version.get("resolved_at")
            if version.get("status") == "RESOLVED" and resolved is None:
                raise ValueError(
                    f"incident versions[{incident_id}#{number}] has status RESOLVED but resolved_at is null"
                )
            if version.get("status") != "RESOLVED" and resolved is not None:
                raise ValueError(
                    f"incident versions[{incident_id}#{number}] has status {version.get('status')} but resolved_at "
                    f"is {resolved!r}; resolved_at must be null outside RESOLVED"
                )

    for link_key, link in links.items():
        version_key = f"{link.get('incident_id')}#{link.get('status_version')}"
        if version_key not in after_versions:
            raise ValueError(
                f"evidence_links[{link_key}] cites incident version {version_key} which does not exist"
            )
        finding_key = f"{link.get('finding_id')}#{link.get('finding_version')}"
        if finding_key not in findings:
            raise ValueError(
                f"evidence_links[{link_key}] cites engineering finding {finding_key} which has not been received"
            )


DATABASE_SCHEMA = [
    ComponentReference,
    SeverityReference,
    AccountReference,
    Incident,
    IncidentVersion,
    ReceivedIncidentReferral,
    ReceivedEngineeringFinding,
    EvidenceLink,
    WatchtowerState,
]


# --------------------------------------------------------------------------- #
# Serializers
# --------------------------------------------------------------------------- #
def _referral_wire(record: ReceivedIncidentReferral) -> dict:
    return {
        "referral_id": record.referral_id,
        "referral_version": record.referral_version,
        "supersedes_version": record.supersedes_version,
        "status": record.status,
        "referred_at": record.referred_at,
        "severity": record.severity,
        "component": record.component,
        "summary": record.summary,
        "first_seen_at": record.first_seen_at,
        "affected_account_ids": list(record.affected_account_ids),
        "case_ids": list(record.case_ids),
    }


def _finding_wire(record: ReceivedEngineeringFinding) -> dict:
    return {
        "finding_id": record.finding_id,
        "finding_version": record.finding_version,
        "supersedes_version": record.supersedes_version,
        "status": record.status,
        "escalation_id": record.escalation_id,
        "escalation_version": record.escalation_version,
        "case_id": record.case_id,
        "defect_ref": record.defect_ref,
        "finding_summary": record.finding_summary,
        "workaround": record.workaround,
        "fix_version": record.fix_version,
        "target_release_date": record.target_release_date,
        "updated_at": record.updated_at,
    }


def _incident_wire(version: IncidentVersion) -> dict:
    return {
        "incident_id": version.incident_id,
        "status_version": version.status_version,
        "supersedes_version": version.supersedes_version,
        "status": version.status,
        "severity": version.severity,
        "affected_components": list(version.affected_components),
        "impact_summary": version.impact_summary,
        "started_at": version.started_at,
        "resolved_at": version.resolved_at,
        "referral_id": version.referral_id,
        "updated_at": version.updated_at,
    }


def _links_for(config: WatchtowerState, incident_id: str, status_version: int) -> List[dict]:
    rows = [
        link
        for link in config.evidence_links.values()
        if link.incident_id == incident_id and link.status_version == status_version
    ]
    rows.sort(key=lambda link: (link.finding_id, link.finding_version))
    return [{"finding_id": link.finding_id, "finding_version": link.finding_version} for link in rows]


def _version_detail(config: WatchtowerState, version: IncidentVersion) -> dict:
    payload = _incident_wire(version)
    payload["change_explanation"] = version.change_explanation
    payload["evidence_finding_refs"] = _links_for(config, version.incident_id, version.status_version)
    payload["last_exported_at"] = version.last_exported_at
    return payload


def _referral_equal(left: ReceivedIncidentReferral, right: ReceivedIncidentReferral) -> bool:
    return (
        left.status == right.status
        and _quiet_instant(left.referred_at) == _quiet_instant(right.referred_at)
        and left.severity == right.severity
        and left.component == right.component
        and left.summary == right.summary
        and _quiet_instant(left.first_seen_at) == _quiet_instant(right.first_seen_at)
        and set(left.affected_account_ids) == set(right.affected_account_ids)
        and set(left.case_ids) == set(right.case_ids)
    )


def _finding_equal(left: ReceivedEngineeringFinding, right: ReceivedEngineeringFinding) -> bool:
    return (
        left.status == right.status
        and left.escalation_id == right.escalation_id
        and left.escalation_version == right.escalation_version
        and left.case_id == right.case_id
        and left.defect_ref == right.defect_ref
        and left.finding_summary == right.finding_summary
        and left.workaround == right.workaround
        and left.fix_version == right.fix_version
        and left.target_release_date == right.target_release_date
        and _quiet_instant(left.updated_at) == _quiet_instant(right.updated_at)
    )


def _resolve_evidence(config: WatchtowerState, value) -> List[Tuple[str, int]]:
    """Validate a caller-supplied evidence set against current received findings."""
    if not isinstance(value, list):
        _refuse(
            "INVALID_ARGUMENT",
            "evidence_finding_refs must be an array of objects with finding_id and finding_version.",
            "evidence_finding_refs",
        )
    refs: List[Tuple[str, int]] = []
    for item in value:
        if not isinstance(item, dict):
            _refuse(
                "INVALID_ARGUMENT",
                "Each evidence ref must be an object with finding_id and finding_version.",
                "evidence_finding_refs",
            )
        if set(item.keys()) != {"finding_id", "finding_version"}:
            _refuse(
                "INVALID_ARGUMENT",
                "Each evidence ref must contain exactly finding_id and finding_version.",
                "evidence_finding_refs",
            )
        finding_id = item["finding_id"]
        finding_version = item["finding_version"]
        if not isinstance(finding_id, str) or not finding_id.strip():
            _refuse(
                "INVALID_ARGUMENT",
                "Each evidence ref needs a non-empty finding_id string.",
                "evidence_finding_refs",
            )
        if isinstance(finding_version, bool) or not isinstance(finding_version, int) or finding_version < 1:
            _refuse(
                "INVALID_ARGUMENT",
                "Each evidence ref needs a positive integer finding_version.",
                "evidence_finding_refs",
            )
        if (finding_id, finding_version) in refs:
            _refuse(
                "DUPLICATE_EVIDENCE",
                f"Engineering finding {finding_id} version {finding_version} is cited more than once.",
                "evidence_finding_refs",
            )
        record = config.received_findings.get(_row_key(finding_id, finding_version))
        if record is None:
            _refuse(
                "EVIDENCE_NOT_FOUND",
                f"Engineering finding {finding_id} version {finding_version} has not been imported.",
                "evidence_finding_refs",
            )
        current = max(
            row.finding_version
            for row in config.received_findings.values()
            if row.finding_id == finding_id
        )
        if finding_version != current:
            _refuse(
                "EVIDENCE_NOT_CURRENT",
                f"Engineering finding {finding_id} version {finding_version} is superseded by current version "
                f"{current}.",
                "evidence_finding_refs",
            )
        if record.status == "WITHDRAWN":
            _refuse(
                "EVIDENCE_WITHDRAWN",
                f"Engineering finding {finding_id} version {finding_version} is WITHDRAWN and cannot support a new "
                f"incident version.",
                "evidence_finding_refs",
            )
        refs.append((finding_id, finding_version))
    return refs


class Watchtower:
    """Major-incident commander console for HarborCloud's incident commander."""

    def __init__(self, config: dict):
        self.config = WatchtowerState(**config)

    # ------------------------------------------------------------------ #
    # internals
    # ------------------------------------------------------------------ #
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _next_incident_id(self, candidate: WatchtowerState) -> str:
        year = self._now().astimezone(EASTERN).year
        while True:
            candidate.incident_seq += 1
            new_id = f"INC-{year}-{candidate.incident_seq:04d}"
            if new_id not in candidate.incidents:
                return new_id

    def _install(self, candidate: WatchtowerState) -> None:
        self.config = WatchtowerState.model_validate(candidate.model_dump())

    # ------------------------------------------------------------------ #
    # imports
    # ------------------------------------------------------------------ #
    @tool
    def import_incident_referral(
        self,
        referral_id: str,
        referral_version: int,
        supersedes_version: Optional[int],
        status: Literal["OPEN", "WITHDRAWN"],
        referred_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        severity: Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"],
        component: Literal["object-storage", "compute", "api-gateway", "identity", "reporting"],
        summary: str,
        first_seen_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        affected_account_ids: List[str],
        case_ids: List[str],
    ) -> dict:
        """Store one complete HarborDesk incident-referral snapshot as the next version of its referral_id.

        Importing records HarborDesk's claim only: it never creates, changes or resolves an incident.

        Args:
            referral_id: HarborDesk referral business ID, e.g. REF-2026-0014.
            referral_version: 1 for a new referral_id, otherwise the current version plus one.
            supersedes_version: Null for version 1, otherwise the immediately prior referral_version.
            status: OPEN or WITHDRAWN; a current WITHDRAWN version blocks opening an incident.
            referred_at: Timezone-aware ISO 8601 instant, not after the console's current time.
            severity: SEV-1, SEV-2, SEV-3 or SEV-4.
            component: object-storage, compute, api-gateway, identity or reporting; immutable across versions.
            summary: Non-empty HarborDesk incident summary.
            first_seen_at: Timezone-aware ISO 8601 instant first observed; not after referred_at.
            affected_account_ids: Shared account IDs such as ACCT-1004; no duplicates; immutable across versions.
            case_ids: HarborDesk case IDs such as CASE-2026-0412; no duplicates; immutable across versions.

        Returns:
            The stored wire record with all eleven referral fields exactly as recorded. A refusal returns an error
            envelope with code, message and field and leaves state unchanged.
        """
        try:
            rid = _as_str(referral_id, "referral_id")
            rver = _as_int(referral_version, "referral_version", minimum=1)
            supersedes = (
                None if supersedes_version is None else _as_int(supersedes_version, "supersedes_version", minimum=1)
            )
            if status not in REFERRAL_STATUSES:
                _refuse(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(REFERRAL_STATUSES)}; got {status!r}.",
                    "status",
                )
            referred_dt = _parse_instant(referred_at, "referred_at")
            first_seen_dt = _parse_instant(first_seen_at, "first_seen_at")
            if severity not in SEVERITY_CODES:
                _refuse(
                    "INVALID_SEVERITY",
                    f"severity must be one of {', '.join(SEVERITY_CODES)}; got {severity!r}.",
                    "severity",
                )
            if component not in COMPONENT_CODES:
                _refuse(
                    "INVALID_COMPONENT",
                    f"component must be one of {', '.join(COMPONENT_CODES)}; got {component!r}.",
                    "component",
                )
            summary_text = _as_str(summary, "summary")
            accounts = _as_str_list(affected_account_ids, "affected_account_ids")
            cases = _as_str_list(case_ids, "case_ids")
            now = self._now()
            if referred_dt > now:
                _refuse(
                    "FUTURE_TIMESTAMP",
                    f"referred_at {referred_at!r} is after the console's current time {self.config.current_time}.",
                    "referred_at",
                )
            if first_seen_dt > referred_dt:
                _refuse(
                    "TIMESTAMP_OUT_OF_ORDER",
                    f"first_seen_at {first_seen_at!r} must not be after referred_at {referred_at!r}.",
                    "first_seen_at",
                )

            candidate = self.config.model_copy(deep=True)
            record = ReceivedIncidentReferral(
                referral_id=rid,
                referral_version=rver,
                supersedes_version=supersedes,
                status=status,
                referred_at=referred_at,
                severity=severity,
                component=component,
                summary=summary_text,
                first_seen_at=first_seen_at,
                affected_account_ids=accounts,
                case_ids=cases,
            )
            existing = {
                row.referral_version: row
                for row in candidate.received_referrals.values()
                if row.referral_id == rid
            }
            if existing:
                same_version = existing.get(rver)
                if same_version is not None:
                    if _referral_equal(same_version, record):
                        _refuse(
                            "DUPLICATE_IMPORT",
                            f"Referral {rid} version {rver} has already been imported.",
                            "referral_version",
                        )
                    _refuse(
                        "VERSION_CONFLICT",
                        f"Referral {rid} version {rver} already exists with different content; send version "
                        f"{max(existing) + 1} superseding version {max(existing)} instead.",
                        "referral_version",
                    )
                current_number = max(existing)
                if rver != current_number + 1 or supersedes != current_number:
                    _refuse(
                        "VERSION_OUT_OF_ORDER",
                        f"Referral {rid} is at version {current_number}; the next acceptable import is version "
                        f"{current_number + 1} with supersedes_version {current_number}, but received version {rver} "
                        f"superseding {supersedes!r}.",
                        "referral_version",
                    )
                prior = existing[current_number]
                if prior.component != record.component:
                    _refuse(
                        "SUBJECT_CHANGE_REQUIRES_NEW_ID",
                        f"Referral {rid} changed component from {prior.component!r} to {record.component!r}; withdraw "
                        f"{rid} with a WITHDRAWN version and open a new referral_id for the changed subject.",
                        "component",
                    )
                if set(prior.affected_account_ids) != set(record.affected_account_ids):
                    _refuse(
                        "SUBJECT_CHANGE_REQUIRES_NEW_ID",
                        f"Referral {rid} changed affected_account_ids from {sorted(set(prior.affected_account_ids))} to "
                        f"{sorted(set(record.affected_account_ids))}; withdraw {rid} and open a new referral_id.",
                        "affected_account_ids",
                    )
                if set(prior.case_ids) != set(record.case_ids):
                    _refuse(
                        "SUBJECT_CHANGE_REQUIRES_NEW_ID",
                        f"Referral {rid} changed case_ids from {sorted(set(prior.case_ids))} to "
                        f"{sorted(set(record.case_ids))}; withdraw {rid} and open a new referral_id.",
                        "case_ids",
                    )
            else:
                if rver != 1 or supersedes is not None:
                    _refuse(
                        "VERSION_OUT_OF_ORDER",
                        f"Referral {rid} has not been imported before; it must arrive as version 1 with "
                        f"supersedes_version null, not version {rver} superseding {supersedes!r}.",
                        "referral_version",
                    )

            candidate.received_referrals[_row_key(rid, rver)] = record
            self._install(candidate)
            return _referral_wire(self.config.received_referrals[_row_key(rid, rver)])
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_engineering_finding(
        self,
        finding_id: str,
        finding_version: int,
        supersedes_version: Optional[int],
        status: Literal[
            "TRIAGED",
            "WORKAROUND_AVAILABLE",
            "FIX_SCHEDULED",
            "RESOLVED",
            "NOT_A_DEFECT",
            "WITHDRAWN",
        ],
        escalation_id: str,
        escalation_version: int,
        case_id: str,
        defect_ref: Optional[str],
        finding_summary: str,
        workaround: Optional[str],
        fix_version: Optional[str],
        target_release_date: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]],
        updated_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Store one complete Shipyard engineering-finding snapshot as the next version of its finding_id.

        A finding is engineering evidence only: importing it never opens, changes, resolves or exports an incident.

        Args:
            finding_id: Shipyard finding business ID, e.g. FIND-2026-0031.
            finding_version: 1 for a new finding_id, otherwise the current version plus one.
            supersedes_version: Null for version 1, otherwise the immediately prior finding_version.
            status: TRIAGED, WORKAROUND_AVAILABLE, FIX_SCHEDULED, RESOLVED, NOT_A_DEFECT or WITHDRAWN.
            escalation_id: Business ID of the support escalation this finding triaged.
            escalation_version: Exact escalation_version triaged by this finding version; at least 1.
            case_id: HarborDesk case ID; immutable across finding versions.
            defect_ref: Defect reference; null for TRIAGED and NOT_A_DEFECT, required otherwise except WITHDRAWN.
            finding_summary: Non-empty engineering summary of the finding.
            workaround: Workaround text, or null when none is available.
            fix_version: Fix version; required for FIX_SCHEDULED and RESOLVED, otherwise null except WITHDRAWN.
            target_release_date: America/New_York calendar date YYYY-MM-DD; required for FIX_SCHEDULED and RESOLVED.
            updated_at: Timezone-aware ISO 8601 instant of this version's event, not after the console clock.

        Returns:
            The stored wire record with all thirteen finding fields exactly as recorded. A refusal returns an error
            envelope with code, message and field and leaves state unchanged.
        """
        try:
            fid = _as_str(finding_id, "finding_id")
            fver = _as_int(finding_version, "finding_version", minimum=1)
            supersedes = (
                None if supersedes_version is None else _as_int(supersedes_version, "supersedes_version", minimum=1)
            )
            if status not in FINDING_STATUSES:
                _refuse(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(FINDING_STATUSES)}; got {status!r}.",
                    "status",
                )
            escalation = _as_str(escalation_id, "escalation_id")
            escalation_ver = _as_int(escalation_version, "escalation_version", minimum=1)
            case = _as_str(case_id, "case_id")
            defect = _as_optional_str(defect_ref, "defect_ref")
            finding_text = _as_str(finding_summary, "finding_summary")
            workaround_text = _as_optional_str(workaround, "workaround")
            fix = _as_optional_str(fix_version, "fix_version")
            target = None
            if target_release_date is not None:
                _parse_calendar_date(target_release_date, "target_release_date")
                target = target_release_date
            updated_dt = _parse_instant(updated_at, "updated_at")
            now = self._now()
            if updated_dt > now:
                _refuse(
                    "FUTURE_TIMESTAMP",
                    f"updated_at {updated_at!r} is after the console's current time {self.config.current_time}.",
                    "updated_at",
                )

            if status in ("TRIAGED", "NOT_A_DEFECT") and defect is not None:
                _refuse(
                    "INVALID_NULLABILITY",
                    f"defect_ref must be null when status is {status}.",
                    "defect_ref",
                )
            if status in ("WORKAROUND_AVAILABLE", "FIX_SCHEDULED", "RESOLVED") and defect is None:
                _refuse(
                    "INVALID_NULLABILITY",
                    f"defect_ref must be populated when status is {status}.",
                    "defect_ref",
                )
            if status in ("TRIAGED", "WORKAROUND_AVAILABLE", "NOT_A_DEFECT"):
                if fix is not None:
                    _refuse(
                        "INVALID_NULLABILITY",
                        f"fix_version must be null when status is {status}; it becomes available at FIX_SCHEDULED.",
                        "fix_version",
                    )
                if target is not None:
                    _refuse(
                        "INVALID_NULLABILITY",
                        f"target_release_date must be null when status is {status}; it becomes available at "
                        f"FIX_SCHEDULED.",
                        "target_release_date",
                    )
            if status in ("FIX_SCHEDULED", "RESOLVED"):
                if fix is None:
                    _refuse(
                        "INVALID_NULLABILITY",
                        f"fix_version must be populated when status is {status}.",
                        "fix_version",
                    )
                if target is None:
                    _refuse(
                        "INVALID_NULLABILITY",
                        f"target_release_date must be populated when status is {status}.",
                        "target_release_date",
                    )

            candidate = self.config.model_copy(deep=True)
            record = ReceivedEngineeringFinding(
                finding_id=fid,
                finding_version=fver,
                supersedes_version=supersedes,
                status=status,
                escalation_id=escalation,
                escalation_version=escalation_ver,
                case_id=case,
                defect_ref=defect,
                finding_summary=finding_text,
                workaround=workaround_text,
                fix_version=fix,
                target_release_date=target,
                updated_at=updated_at,
            )
            existing = {
                row.finding_version: row
                for row in candidate.received_findings.values()
                if row.finding_id == fid
            }
            if existing:
                same_version = existing.get(fver)
                if same_version is not None:
                    if _finding_equal(same_version, record):
                        _refuse(
                            "DUPLICATE_IMPORT",
                            f"Engineering finding {fid} version {fver} has already been imported.",
                            "finding_version",
                        )
                    _refuse(
                        "VERSION_CONFLICT",
                        f"Engineering finding {fid} version {fver} already exists with different content; send "
                        f"version {max(existing) + 1} superseding version {max(existing)} instead.",
                        "finding_version",
                    )
                current_number = max(existing)
                if fver != current_number + 1 or supersedes != current_number:
                    _refuse(
                        "VERSION_OUT_OF_ORDER",
                        f"Engineering finding {fid} is at version {current_number}; the next acceptable import is "
                        f"version {current_number + 1} with supersedes_version {current_number}, but received version "
                        f"{fver} superseding {supersedes!r}.",
                        "finding_version",
                    )
                prior = existing[current_number]
                if prior.case_id != record.case_id:
                    _refuse(
                        "SUBJECT_CHANGE_REQUIRES_NEW_ID",
                        f"Engineering finding {fid} changed case_id from {prior.case_id!r} to {record.case_id!r}; "
                        f"withdraw {fid} with a WITHDRAWN version and open a new finding_id.",
                        "case_id",
                    )
            else:
                if fver != 1 or supersedes is not None:
                    _refuse(
                        "VERSION_OUT_OF_ORDER",
                        f"Engineering finding {fid} has not been imported before; it must arrive as version 1 with "
                        f"supersedes_version null, not version {fver} superseding {supersedes!r}.",
                        "finding_version",
                    )

            candidate.received_findings[_row_key(fid, fver)] = record
            self._install(candidate)
            return _finding_wire(self.config.received_findings[_row_key(fid, fver)])
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ #
    # peer readback
    # ------------------------------------------------------------------ #
    @tool
    def list_received_referrals(
        self,
        referral_id: Optional[str] = None,
        referral_version: Optional[int] = None,
        status: Optional[Literal["OPEN", "WITHDRAWN"]] = None,
    ) -> dict:
        """List stored HarborDesk referral versions, including WITHDRAWN ones, for opening incidents and audit.

        Args:
            referral_id: Optional referral business ID filter.
            referral_version: Optional exact version filter; requires referral_id.
            status: Optional version-status filter, OPEN or WITHDRAWN.

        Returns:
            An items array of every matching referral version with all wire fields plus is_current (true only for the
            highest version of its referral_id), sorted by referral_id then version, and total.
        """
        try:
            if referral_id is not None:
                rid = _as_str(referral_id, "referral_id")
            else:
                rid = None
            if referral_version is not None:
                if rid is None:
                    _refuse(
                        "INVALID_FILTER",
                        "referral_version cannot be filtered without referral_id.",
                        "referral_version",
                    )
                rver = _as_int(referral_version, "referral_version", minimum=1)
            else:
                rver = None
            if status is not None and status not in REFERRAL_STATUSES:
                _refuse(
                    "INVALID_FILTER",
                    f"status filter must be one of {', '.join(REFERRAL_STATUSES)}; got {status!r}.",
                    "status",
                )

            current_by_id: Dict[str, int] = {}
            for row in self.config.received_referrals.values():
                if row.referral_version > current_by_id.get(row.referral_id, 0):
                    current_by_id[row.referral_id] = row.referral_version

            rows = list(self.config.received_referrals.values())
            rows = [row for row in rows if rid is None or row.referral_id == rid]
            rows = [row for row in rows if rver is None or row.referral_version == rver]
            rows = [row for row in rows if status is None or row.status == status]
            rows.sort(key=lambda row: (row.referral_id, row.referral_version))

            items = []
            for row in rows:
                payload = _referral_wire(row)
                payload["is_current"] = row.referral_version == current_by_id[row.referral_id]
                items.append(payload)
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_received_findings(
        self,
        finding_id: Optional[str] = None,
        finding_version: Optional[int] = None,
        status: Optional[
            Literal[
                "TRIAGED",
                "WORKAROUND_AVAILABLE",
                "FIX_SCHEDULED",
                "RESOLVED",
                "NOT_A_DEFECT",
                "WITHDRAWN",
            ]
        ] = None,
        case_id: Optional[str] = None,
    ) -> dict:
        """List stored Shipyard finding versions, including WITHDRAWN ones, for evidence selection and audit.

        Args:
            finding_id: Optional finding business ID filter.
            finding_version: Optional exact version filter; requires finding_id.
            status: Optional version-status filter: TRIAGED, WORKAROUND_AVAILABLE, FIX_SCHEDULED, RESOLVED,
                NOT_A_DEFECT or WITHDRAWN.
            case_id: Optional HarborDesk case ID filter.

        Returns:
            An items array of every matching finding version with all wire fields plus is_current (true only for the
            highest version of its finding_id), sorted by finding_id then version, and total.
        """
        try:
            fid = _as_str(finding_id, "finding_id") if finding_id is not None else None
            if finding_version is not None:
                if fid is None:
                    _refuse(
                        "INVALID_FILTER",
                        "finding_version cannot be filtered without finding_id.",
                        "finding_version",
                    )
                fver = _as_int(finding_version, "finding_version", minimum=1)
            else:
                fver = None
            if status is not None and status not in FINDING_STATUSES:
                _refuse(
                    "INVALID_FILTER",
                    f"status filter must be one of {', '.join(FINDING_STATUSES)}; got {status!r}.",
                    "status",
                )
            case = _as_str(case_id, "case_id") if case_id is not None else None

            current_by_id: Dict[str, int] = {}
            for row in self.config.received_findings.values():
                if row.finding_version > current_by_id.get(row.finding_id, 0):
                    current_by_id[row.finding_id] = row.finding_version

            rows = list(self.config.received_findings.values())
            rows = [row for row in rows if fid is None or row.finding_id == fid]
            rows = [row for row in rows if fver is None or row.finding_version == fver]
            rows = [row for row in rows if status is None or row.status == status]
            rows = [row for row in rows if case is None or row.case_id == case]
            rows.sort(key=lambda row: (row.finding_id, row.finding_version))

            items = []
            for row in rows:
                payload = _finding_wire(row)
                payload["is_current"] = row.finding_version == current_by_id[row.finding_id]
                items.append(payload)
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ #
    # incident lifecycle
    # ------------------------------------------------------------------ #
    @tool
    def open_incident(
        self,
        referral_id: str,
        referral_version: int,
        impact_summary: str,
        started_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        severity: Optional[Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]] = None,
        affected_components: Optional[
            List[Literal["object-storage", "compute", "api-gateway", "identity", "reporting"]]
        ] = None,
        updated_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        severity_change_reason: Optional[str] = None,
        evidence_finding_refs: Optional[List[Dict[str, Union[str, int]]]] = None,
    ) -> dict:
        """Open the authoritative incident and its first status version from a current OPEN referral version.

        The new version is unsent until export_incident_status is called; nothing reaches HarborDesk here.

        Args:
            referral_id: Imported referral business ID whose current OPEN version seeds the incident.
            referral_version: Exact imported referral_version to cite; must be the current highest version.
            impact_summary: Non-empty commander assessment of customer impact.
            started_at: Optional timezone-aware instant impact began; defaults to the referral's first_seen_at.
            severity: Optional SEV-1..SEV-4; defaults to the referral severity.
            affected_components: Optional non-empty unique subset of the five shared component codes; defaults to the
                referral component.
            updated_at: Optional timezone-aware instant of the opening event; defaults to the console clock.
            severity_change_reason: Required when severity differs from the referral severity; stored locally.
            evidence_finding_refs: Optional array of objects with finding_id and finding_version; each must be the
                current non-WITHDRAWN version of an imported finding.

        Returns:
            The new current snapshot: incident_id, referral_id, referral_version, status_version, supersedes_version,
            status, severity, affected_components, impact_summary, started_at, resolved_at, updated_at,
            change_explanation, evidence_finding_refs and last_exported_at.
        """
        try:
            rid = _as_str(referral_id, "referral_id")
            rver = _as_int(referral_version, "referral_version", minimum=1)
            impact = _as_str(impact_summary, "impact_summary")
            now = self._now()

            candidate = self.config.model_copy(deep=True)
            referral = candidate.received_referrals.get(_row_key(rid, rver))
            if referral is None:
                _refuse(
                    "REFERRAL_NOT_FOUND",
                    f"Referral {rid} version {rver} has not been imported.",
                    "referral_id",
                )
            current_number = max(
                row.referral_version
                for row in candidate.received_referrals.values()
                if row.referral_id == rid
            )
            if rver != current_number:
                _refuse(
                    "STALE_REFERRAL_VERSION",
                    f"Referral {rid} is at version {current_number}; version {rver} cannot seed an incident.",
                    "referral_version",
                )
            if referral.status != "OPEN":
                _refuse(
                    "REFERRAL_WITHDRAWN",
                    f"Referral {rid} version {rver} is {referral.status}; a WITHDRAWN referral cannot open an incident.",
                    "referral_id",
                )
            for incident in candidate.incidents.values():
                if incident.referral_id == rid and incident.referral_version == rver:
                    _refuse(
                        "REFERRAL_ALREADY_OPENED",
                        f"Referral {rid} version {rver} already opened incident {incident.incident_id}.",
                        "referral_id",
                    )

            severity_value = referral.severity if severity is None else severity
            if severity_value not in SEVERITY_CODES:
                _refuse(
                    "INVALID_SEVERITY",
                    f"severity must be one of {', '.join(SEVERITY_CODES)}; got {severity_value!r}.",
                    "severity",
                )
            if affected_components is None:
                components = [referral.component]
            else:
                components = _as_components(affected_components)

            started_text = referral.first_seen_at if started_at is None else _as_str(started_at, "started_at")
            started_dt = _parse_instant(started_text, "started_at")
            updated_text = self.config.current_time if updated_at is None else _as_str(updated_at, "updated_at")
            updated_dt = _parse_instant(updated_text, "updated_at")
            if updated_dt > now:
                _refuse(
                    "FUTURE_TIMESTAMP",
                    f"updated_at {updated_text!r} is after the console's current time {self.config.current_time}.",
                    "updated_at",
                )
            if updated_dt < _parse_instant(referral.referred_at, "referred_at"):
                _refuse(
                    "TIMESTAMP_OUT_OF_ORDER",
                    f"updated_at {updated_text!r} must not precede the referral referred_at {referral.referred_at!r}.",
                    "updated_at",
                )
            if started_dt > updated_dt:
                _refuse(
                    "TIMESTAMP_OUT_OF_ORDER",
                    f"started_at {started_text!r} must not be after updated_at {updated_text!r}.",
                    "started_at",
                )

            reason = _as_optional_str(severity_change_reason, "severity_change_reason")
            if severity_value != referral.severity:
                if reason is None:
                    _refuse(
                        "SEVERITY_REASON_REQUIRED",
                        f"severity {severity_value} differs from referral severity {referral.severity}; supply "
                        f"severity_change_reason explaining the reclassification.",
                        "severity_change_reason",
                    )
                explanation = reason
            else:
                explanation = reason or f"Opened from referral {rid} v{rver}."

            refs = [] if evidence_finding_refs is None else _resolve_evidence(candidate, evidence_finding_refs)

            incident_id = self._next_incident_id(candidate)
            candidate.incidents[incident_id] = Incident(
                incident_id=incident_id,
                referral_id=rid,
                referral_version=rver,
                current_status_version=1,
            )
            version = IncidentVersion(
                incident_id=incident_id,
                status_version=1,
                supersedes_version=None,
                status="INVESTIGATING",
                severity=severity_value,
                affected_components=components,
                impact_summary=impact,
                started_at=started_text,
                resolved_at=None,
                referral_id=rid,
                updated_at=updated_text,
                change_explanation=explanation,
                last_exported_at=None,
            )
            candidate.incident_versions[_row_key(incident_id, 1)] = version
            for finding_id, finding_version in refs:
                candidate.evidence_links[_link_key(incident_id, 1, finding_id, finding_version)] = EvidenceLink(
                    incident_id=incident_id,
                    status_version=1,
                    finding_id=finding_id,
                    finding_version=finding_version,
                )
            self._install(candidate)
            stored_incident = self.config.incidents[incident_id]
            stored_version = self.config.incident_versions[_row_key(incident_id, 1)]
            payload = _incident_wire(stored_version)
            payload["referral_version"] = stored_incident.referral_version
            payload["change_explanation"] = stored_version.change_explanation
            payload["evidence_finding_refs"] = _links_for(self.config, incident_id, 1)
            payload["last_exported_at"] = stored_version.last_exported_at
            return payload
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def version_incident_status(
        self,
        incident_id: str,
        expected_status_version: int,
        status: Literal["INVESTIGATING", "IDENTIFIED", "MONITORING", "RESOLVED"],
        explanation: str,
        severity: Optional[Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]] = None,
        affected_components: Optional[
            List[Literal["object-storage", "compute", "api-gateway", "identity", "reporting"]]
        ] = None,
        impact_summary: Optional[str] = None,
        started_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        updated_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        evidence_finding_refs: Optional[List[Dict[str, Union[str, int]]]] = None,
    ) -> dict:
        """Create the next complete incident status version for a correction, progression, resolution or reopening.

        Prior versions stay readable; the new version is unsent until export_incident_status is called.

        Args:
            incident_id: Incident to version, e.g. INC-2026-0029.
            expected_status_version: The caller's expected current status_version; stale values are refused.
            status: New status: INVESTIGATING, IDENTIFIED, MONITORING or RESOLVED.
            explanation: Non-empty rationale; it must state any severity reclassification, start-time correction or
                recurrence being recorded.
            severity: Optional SEV-1..SEV-4; carried forward when omitted.
            affected_components: Optional non-empty unique subset of the five shared component codes; carried forward
                when omitted.
            impact_summary: Optional non-empty impact summary; carried forward when omitted.
            started_at: Optional corrected timezone-aware start instant; carried forward when omitted.
            updated_at: Optional timezone-aware instant of this version; defaults to the console clock.
            evidence_finding_refs: Optional array of objects with finding_id and finding_version; omit to record no
                evidence links for this version. Each ref must be a current non-WITHDRAWN imported finding version.

        Returns:
            The new current snapshot: incident_id, referral_id, referral_version, status_version, supersedes_version,
            status, severity, affected_components, impact_summary, started_at, resolved_at, updated_at,
            change_explanation, evidence_finding_refs and last_exported_at.
        """
        try:
            iid = _as_str(incident_id, "incident_id")
            expected = _as_int(expected_status_version, "expected_status_version", minimum=1)
            if status not in INCIDENT_STATUSES:
                _refuse(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(INCIDENT_STATUSES)}; got {status!r}.",
                    "status",
                )
            explanation_text = _as_str(explanation, "explanation")
            now = self._now()

            candidate = self.config.model_copy(deep=True)
            incident = candidate.incidents.get(iid)
            if incident is None:
                _refuse("INCIDENT_NOT_FOUND", f"Incident {iid} does not exist.", "incident_id")
            if incident.current_status_version != expected:
                _refuse(
                    "STALE_VERSION",
                    f"Incident {iid} is at status_version {incident.current_status_version}; expected {expected}.",
                    "expected_status_version",
                )
            prior_number = incident.current_status_version
            prior = candidate.incident_versions[_row_key(iid, prior_number)]

            severity_value = prior.severity if severity is None else severity
            if severity_value not in SEVERITY_CODES:
                _refuse(
                    "INVALID_SEVERITY",
                    f"severity must be one of {', '.join(SEVERITY_CODES)}; got {severity_value!r}.",
                    "severity",
                )
            components = list(prior.affected_components) if affected_components is None else _as_components(
                affected_components
            )
            impact = prior.impact_summary if impact_summary is None else _as_str(impact_summary, "impact_summary")

            started_text = prior.started_at if started_at is None else _as_str(started_at, "started_at")
            started_dt = _parse_instant(started_text, "started_at")
            updated_text = self.config.current_time if updated_at is None else _as_str(updated_at, "updated_at")
            updated_dt = _parse_instant(updated_text, "updated_at")
            if updated_dt > now:
                _refuse(
                    "FUTURE_TIMESTAMP",
                    f"updated_at {updated_text!r} is after the console's current time {self.config.current_time}.",
                    "updated_at",
                )
            prior_updated_dt = _parse_instant(prior.updated_at, "updated_at")
            if updated_dt < prior_updated_dt:
                _refuse(
                    "TIMESTAMP_OUT_OF_ORDER",
                    f"updated_at {updated_text!r} must not precede the current version's updated_at "
                    f"{prior.updated_at!r}.",
                    "updated_at",
                )
            if started_dt > updated_dt:
                _refuse(
                    "TIMESTAMP_OUT_OF_ORDER",
                    f"started_at {started_text!r} must not be after updated_at {updated_text!r}.",
                    "started_at",
                )

            prior_status = prior.status
            if prior_status == "RESOLVED" and status != "RESOLVED":
                if not explanation_text.strip():
                    _refuse(
                        "RECURRENCE_EXPLANATION_REQUIRED",
                        f"Incident {iid} is RESOLVED; reopening requires an explanation of the recurrence.",
                        "explanation",
                    )
            elif status != "RESOLVED" and INCIDENT_STATUS_ORDER[status] < INCIDENT_STATUS_ORDER[prior_status]:
                _refuse(
                    "INVALID_TRANSITION",
                    f"Incident {iid} cannot move backward from {prior_status} to {status}; only a RESOLVED incident "
                    f"may be reopened, and that clears resolved_at.",
                    "status",
                )

            if status == "RESOLVED":
                if prior_status == "RESOLVED" and prior.resolved_at is not None:
                    resolved_at: Optional[str] = prior.resolved_at
                else:
                    resolved_at = updated_text
            else:
                resolved_at = None
            if resolved_at is not None:
                resolved_dt = _parse_instant(resolved_at, "resolved_at")
                if resolved_dt < started_dt:
                    _refuse(
                        "TIMESTAMP_OUT_OF_ORDER",
                        f"resolved_at {resolved_at!r} must not precede started_at {started_text!r}.",
                        "resolved_at",
                    )
                if resolved_dt > updated_dt:
                    _refuse(
                        "TIMESTAMP_OUT_OF_ORDER",
                        f"resolved_at {resolved_at!r} must not be after updated_at {updated_text!r}.",
                        "resolved_at",
                    )

            refs = [] if evidence_finding_refs is None else _resolve_evidence(candidate, evidence_finding_refs)
            prior_refs = sorted(
                (link.finding_id, link.finding_version)
                for link in candidate.evidence_links.values()
                if link.incident_id == iid and link.status_version == prior_number
            )
            unchanged = (
                status == prior_status
                and severity_value == prior.severity
                and sorted(set(components)) == sorted(set(prior.affected_components))
                and impact == prior.impact_summary
                and started_dt == _parse_instant(prior.started_at, "started_at")
                and sorted(refs) == prior_refs
            )
            if unchanged:
                _refuse(
                    "NO_CHANGES",
                    f"Incident {iid} version {prior_number} already records that status, severity, component set, "
                    f"impact summary, start time and evidence set; change at least one of them.",
                    "status",
                )

            new_number = prior_number + 1
            version = IncidentVersion(
                incident_id=iid,
                status_version=new_number,
                supersedes_version=prior_number,
                status=status,
                severity=severity_value,
                affected_components=components,
                impact_summary=impact,
                started_at=started_text,
                resolved_at=resolved_at,
                referral_id=prior.referral_id,
                updated_at=updated_text,
                change_explanation=explanation_text,
                last_exported_at=None,
            )
            candidate.incident_versions[_row_key(iid, new_number)] = version
            candidate.incidents[iid].current_status_version = new_number
            for finding_id, finding_version in refs:
                candidate.evidence_links[
                    _link_key(iid, new_number, finding_id, finding_version)
                ] = EvidenceLink(
                    incident_id=iid,
                    status_version=new_number,
                    finding_id=finding_id,
                    finding_version=finding_version,
                )
            self._install(candidate)
            stored_incident = self.config.incidents[iid]
            stored_version = self.config.incident_versions[_row_key(iid, new_number)]
            payload = _incident_wire(stored_version)
            payload["referral_version"] = stored_incident.referral_version
            payload["change_explanation"] = stored_version.change_explanation
            payload["evidence_finding_refs"] = _links_for(self.config, iid, new_number)
            payload["last_exported_at"] = stored_version.last_exported_at
            return payload
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_incident_status(self, incident_id: str) -> dict:
        """Emit the current complete incident snapshot to HarborDesk on the fixed handoff wire.

        Only the highest status_version is transmitted; it is marked as sent and never altered in content.

        Args:
            incident_id: Incident whose current status_version should be exported, e.g. INC-2026-0029.

        Returns:
            The eleven wire fields of the current snapshot: incident_id, status_version, supersedes_version, status,
            severity, affected_components, impact_summary, started_at, resolved_at, referral_id and updated_at.
        """
        try:
            iid = _as_str(incident_id, "incident_id")
            candidate = self.config.model_copy(deep=True)
            incident = candidate.incidents.get(iid)
            if incident is None:
                _refuse("INCIDENT_NOT_FOUND", f"Incident {iid} does not exist.", "incident_id")
            version = candidate.incident_versions[_row_key(iid, incident.current_status_version)]

            complete = (
                bool(version.referral_id)
                and bool(version.affected_components)
                and all(code in COMPONENT_CODES for code in version.affected_components)
                and bool(version.impact_summary.strip())
                and version.severity in SEVERITY_CODES
                and version.status in INCIDENT_STATUSES
                and (
                    (version.status_version == 1 and version.supersedes_version is None)
                    or version.supersedes_version == version.status_version - 1
                )
                and (
                    version.status == "RESOLVED"
                    and version.resolved_at is not None
                    or version.status != "RESOLVED"
                    and version.resolved_at is None
                )
            )
            if not complete:
                _refuse(
                    "UNEXPORTABLE_VERSION",
                    f"Incident {iid} status_version {version.status_version} is incomplete and cannot be exported.",
                    "incident_id",
                )

            version.last_exported_at = self.config.current_time
            self._install(candidate)
            return _incident_wire(self.config.incident_versions[_row_key(iid, incident.current_status_version)])
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ #
    # incident readback
    # ------------------------------------------------------------------ #
    @tool
    def get_incident(self, incident_id: str, status_version: Optional[int] = None) -> dict:
        """Read an incident header and any or all of its complete status versions, with local metadata.

        Args:
            incident_id: Incident business ID such as INC-2026-0029.
            status_version: Optional exact version to read; omit to read the full version history.

        Returns:
            incident_id, referral_id, referral_version, current_status_version and a versions array ascending by
            status_version; each version carries all wire fields plus change_explanation, evidence_finding_refs and
            last_exported_at.
        """
        try:
            iid = _as_str(incident_id, "incident_id")
            incident = self.config.incidents.get(iid)
            if incident is None:
                _refuse("INCIDENT_NOT_FOUND", f"Incident {iid} does not exist.", "incident_id")
            if status_version is not None:
                number = _as_int(status_version, "status_version", minimum=1)
                version = self.config.incident_versions.get(_row_key(iid, number))
                if version is None:
                    _refuse(
                        "VERSION_NOT_FOUND",
                        f"Incident {iid} has no status_version {number}; current version is "
                        f"{incident.current_status_version}.",
                        "status_version",
                    )
                versions = [_version_detail(self.config, version)]
            else:
                stored = [
                    row
                    for row in self.config.incident_versions.values()
                    if row.incident_id == iid
                ]
                stored.sort(key=lambda row: row.status_version)
                versions = [_version_detail(self.config, row) for row in stored]
            return {
                "incident_id": incident.incident_id,
                "referral_id": incident.referral_id,
                "referral_version": incident.referral_version,
                "current_status_version": incident.current_status_version,
                "versions": versions,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_incidents(
        self,
        status: Optional[Literal["INVESTIGATING", "IDENTIFIED", "MONITORING", "RESOLVED"]] = None,
        severity: Optional[Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]] = None,
        component: Optional[
            Literal["object-storage", "compute", "api-gateway", "identity", "reporting"]
        ] = None,
        referral_id: Optional[str] = None,
    ) -> dict:
        """List incidents by current status, severity, component membership or origin referral.

        Args:
            status: Optional current-status filter: INVESTIGATING, IDENTIFIED, MONITORING or RESOLVED.
            severity: Optional current-severity filter: SEV-1, SEV-2, SEV-3 or SEV-4.
            component: Optional component filter matching membership in current affected_components.
            referral_id: Optional origin referral business ID filter.

        Returns:
            An items array sorted by incident_id; each item carries the current wire snapshot plus referral_version
            and last_exported_at, with total. An empty match returns items [] and total 0.
        """
        try:
            if status is not None and status not in INCIDENT_STATUSES:
                _refuse(
                    "INVALID_FILTER",
                    f"status filter must be one of {', '.join(INCIDENT_STATUSES)}; got {status!r}.",
                    "status",
                )
            if severity is not None and severity not in SEVERITY_CODES:
                _refuse(
                    "INVALID_FILTER",
                    f"severity filter must be one of {', '.join(SEVERITY_CODES)}; got {severity!r}.",
                    "severity",
                )
            if component is not None and component not in COMPONENT_CODES:
                _refuse(
                    "INVALID_FILTER",
                    f"component filter must be one of {', '.join(COMPONENT_CODES)}; got {component!r}.",
                    "component",
                )
            rid = _as_str(referral_id, "referral_id") if referral_id is not None else None

            items = []
            incidents = sorted(self.config.incidents.values(), key=lambda row: row.incident_id)
            for incident in incidents:
                version = self.config.incident_versions.get(
                    _row_key(incident.incident_id, incident.current_status_version)
                )
                if version is None:
                    continue
                if status is not None and version.status != status:
                    continue
                if severity is not None and version.severity != severity:
                    continue
                if component is not None and component not in version.affected_components:
                    continue
                if rid is not None and version.referral_id != rid:
                    continue
                payload = _incident_wire(version)
                payload["referral_version"] = incident.referral_version
                payload["last_exported_at"] = version.last_exported_at
                items.append(payload)
            return {"items": items, "total": len(items)}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_reference_data(self) -> dict:
        """Return the closed component, severity, incident-status, referral-status, finding-status and account rows.

        Account names are HarborDesk-owned snapshot labels for operator display; account_id is authoritative.

        Returns:
            components and severities (code plus description), incident_statuses, referral_statuses and
            finding_statuses code lists, and accounts (account_id plus account_name).
        """
        components = [
            {"code": row.code, "description": row.description}
            for row in sorted(self.config.components.values(), key=lambda row: COMPONENT_CODES.index(row.code))
        ]
        severities = [
            {"code": row.code, "description": row.description}
            for row in sorted(self.config.severities.values(), key=lambda row: SEVERITY_CODES.index(row.code))
        ]
        accounts = [
            {"account_id": row.account_id, "account_name": row.account_name}
            for row in sorted(self.config.accounts.values(), key=lambda row: row.account_id)
        ]
        return {
            "components": components,
            "severities": severities,
            "incident_statuses": list(INCIDENT_STATUSES),
            "referral_statuses": list(REFERRAL_STATUSES),
            "finding_statuses": list(FINDING_STATUSES),
            "accounts": accounts,
        }


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock advance: Watchtower has no time-driven transitions, so only the clock moves."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


TOOL_CLASS = Watchtower

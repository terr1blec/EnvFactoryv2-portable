"""RosterGrid - versioned duty-roster workspace for Kestrel Ridge Outdoor School.

The program scheduler owns numbered roster versions, their per-line exact staff
references (cited from StaffAtlas), vacancy/exception flags, CrewMail notice
mirrors and ApprovalGate decision standings.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # zoneinfo ships with CPython 3.9+; fall back to the fixed PDT offset
    from zoneinfo import ZoneInfo

    _LA_TZ = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    _LA_TZ = None

ROSTER_ID = "AD-2026"
FINAL_DEADLINE = "2026-10-12T07:00:00-07:00"
CRITICAL_LINE_ID = "LN-20261016-NIGHT-HEALTH"
ROLE_CODES: Tuple[str, ...] = ("LEAD", "FIELD", "HEALTH", "KITCHEN", "MAINT")
SHIFT_CODES: Tuple[str, ...] = ("AM", "PM", "NIGHT")
STAFF_REF_RE = re.compile(r"^[A-Z]{2}-\d{3}$")
_OPEN_STATES = ("PUBLISHED", "SUBMITTED", "FINAL")


# --------------------------------------------------------------------------- #
# helpers: errors, instants, local dates, coverage
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    """Internal control-flow exception carrying a public refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, status: int = 400) -> None:
        super().__init__(message)
        self.payload = _error_payload(code, message, field, status)


def _error_payload(code: str, message: str, field: Optional[str] = None, status: int = 400) -> dict:
    err: Dict[str, object] = {"code": code, "message": message, "status": status}
    if field is not None:
        err["field"] = field
    return {"error": err}


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an RFC 3339 instant string.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an RFC 3339 instant such as 2026-10-05T16:00:00Z.", field)
    if parsed.tzinfo is None:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must carry a UTC offset or Z suffix.", field)
    return parsed


def _parse_local_date(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_DATE", f"{field} must be a local date string in YYYY-MM-DD form.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    if parsed.isoformat() != value:
        raise _Refusal("INVALID_DATE", f"{field} must be written exactly as YYYY-MM-DD (got {value!r}).", field)
    return value


def _offset_for(day: str) -> str:
    if _LA_TZ is None:
        return "-07:00"
    moment = datetime.fromisoformat(f"{day}T12:00:00").replace(tzinfo=_LA_TZ)
    total = int(moment.utcoffset().total_seconds())
    sign = "-" if total < 0 else "+"
    total = abs(total)
    return f"{sign}{total // 3600:02d}:{(total % 3600) // 60:02d}"


def _coverage(duty_date: str, shift_code: str) -> Tuple[str, str]:
    starts, ends = {"AM": ("07:00", "15:00"), "PM": ("15:00", "23:00"), "NIGHT": ("23:00", "07:00")}[shift_code]
    start = f"{duty_date}T{starts}:00{_offset_for(duty_date)}"
    end_date = duty_date
    if shift_code == "NIGHT":
        end_date = (date.fromisoformat(duty_date) + timedelta(days=1)).isoformat()
    end = f"{end_date}T{ends}:00{_offset_for(end_date)}"
    return start, end


def _require_text(value: object, field: str, code: str = "INVALID_ARGUMENT") -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(code, f"{field} must be a non-empty string.", field)
    return value


def _require_staff_ref(value: object, field: str = "staff_ref") -> str:
    if not isinstance(value, str) or not STAFF_REF_RE.match(value):
        raise _Refusal(
            "INVALID_STAFF_REFERENCE",
            f"{field} must use two uppercase letters, a hyphen, and three digits (for example JR-207).",
            field,
        )
    return value


def _require_line_ids(value: object, field: str = "line_ids") -> List[str]:
    if not isinstance(value, list) or not value:
        raise _Refusal("INVALID_LINE_IDS", f"{field} must be a non-empty list of line ids.", field)
    cleaned: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise _Refusal("INVALID_LINE_IDS", f"every {field} entry must be a non-empty string.", field)
        if item in cleaned:
            raise _Refusal("INVALID_LINE_IDS", f"line id {item!r} appears more than once.", field)
        cleaned.append(item)
    return cleaned


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class Site(BaseModel):
    code: Literal["MAIN"] = Field(default="MAIN", description="Site code for this roster.")
    name: str = Field(default="Main Campus", description="Site name.")
    locality: str = Field(default="Bend, Oregon, USA", description="Locality of the site.")


class Roster(BaseModel):
    roster_id: str = Field(default=ROSTER_ID, description="Roster identity; AD-2026 for this session.")
    title: str = Field(default="Autumn Discovery Session duty roster", description="Human title of the roster.")
    site: Site = Field(default_factory=Site, description="Site descriptor.")
    time_zone: Literal["America/Los_Angeles"] = Field(
        default="America/Los_Angeles", description="IANA zone for every duty date."
    )
    coverage_start: str = Field(default="2026-10-12", description="First local duty date, inclusive.")
    coverage_end: str = Field(default="2026-10-23", description="Last local duty date, inclusive.")
    final_publish_deadline: str = Field(
        default=FINAL_DEADLINE, description="Instant before which the final roster must be published."
    )
    current_draft_version_label: Optional[str] = Field(
        default="AD-2026-v3", description="Editable draft label, or null when none is open."
    )
    latest_published_version_label: Optional[str] = Field(
        default=None, description="Most recently published immutable version label, or null."
    )
    final_version_label: Optional[str] = Field(default=None, description="Final published version label, or null.")
    version_counter: int = Field(default=3, description="Highest version number allocated.")
    currency: Literal["USD"] = Field(default="USD", description="Money unit for exception cost estimates.")


class RosterVersion(BaseModel):
    roster_id: str = Field(default=ROSTER_ID, description="Parent roster identity.")
    version_label: str = Field(description="Label in the form AD-2026-vN.")
    version_no: int = Field(description="Integer suffix of version_label; monotonic within the roster.")
    state: Literal["DRAFT", "PUBLISHED", "SUBMITTED", "FINAL", "SUPERSEDED"] = Field(
        default="DRAFT", description="Lifecycle state of this snapshot."
    )
    parent_version_label: Optional[str] = Field(default=None, description="Version copied to create this one.")
    superseded_by_version_label: Optional[str] = Field(default=None, description="Later version that replaced this one.")
    created_at: str = Field(description="Instant the version label was allocated.")
    published_at: Optional[str] = Field(default=None, description="Instant the version was frozen as PUBLISHED.")
    submitted_at: Optional[str] = Field(default=None, description="Instant the version was submitted to ApprovalGate.")
    finalized_at: Optional[str] = Field(default=None, description="Instant the version became FINAL.")
    change_summary: str = Field(default="", description="Caller-supplied summary of what changed.")
    approval_submission_ref: Optional[str] = Field(default=None, description="Generated ApprovalGate submission reference.")
    submission_reason: Optional[Literal["OVERTIME", "CERT_EXPIRY", "NAMESAKE_CORRECTION"]] = Field(
        default=None, description="Approval reason supplied with the submission."
    )


class RosterLine(BaseModel):
    line_key: str = Field(default="", description="Internal composite key of version label and line id.")
    version_label: str = Field(description="Version this line snapshot belongs to.")
    line_id: str = Field(description="Stable line identity across versions.")
    line_no: int = Field(description="Display order within the version.")
    duty_date: str = Field(description="Local start date of the shift, YYYY-MM-DD.")
    role_code: Literal["LEAD", "FIELD", "HEALTH", "KITCHEN", "MAINT"] = Field(description="Shared role code.")
    shift_code: Literal["AM", "PM", "NIGHT"] = Field(description="Shared shift code.")
    site_code: Literal["MAIN"] = Field(default="MAIN", description="Site code.")
    staff_ref: Optional[str] = Field(default=None, description="Exact StaffAtlas staff reference, or null.")
    name_hint: Optional[str] = Field(default=None, description="Legacy display name; never authoritative.")
    assignment_state: Literal["ASSIGNED", "VACANT"] = Field(default="ASSIGNED", description="Line assignment state.")
    vacancy_reason: Optional[str] = Field(default=None, description="Business reason when the line is VACANT.")
    proposed_staff_ref: Optional[str] = Field(default=None, description="Exact reference proposed to fill a vacancy.")
    exception_id: Optional[str] = Field(default=None, description="Linked exception on this version, or null.")
    citation_id: Optional[str] = Field(default=None, description="Active StaffCitation authorising the binding.")
    previous_citation_id: Optional[str] = Field(default=None, description="Citation replaced by the latest re-binding.")
    coverage_start: Optional[str] = Field(default=None, description="Derived local start instant of the shift.")
    coverage_end: Optional[str] = Field(default=None, description="Derived local end instant of the shift.")


class RoleEligibility(BaseModel):
    LEAD: bool = Field(default=False, description="Eligible for LEAD duty.")
    FIELD: bool = Field(default=False, description="Eligible for FIELD duty.")
    HEALTH: bool = Field(default=False, description="Eligible for HEALTH duty.")
    KITCHEN: bool = Field(default=False, description="Eligible for KITCHEN duty.")
    MAINT: bool = Field(default=False, description="Eligible for MAINT duty.")


class StaffStatusClaim(BaseModel):
    status: Literal["ACTIVE", "LEAVE", "INACTIVE"] = Field(description="StaffAtlas status code.")
    effective_from: str = Field(description="Local date the claim begins, YYYY-MM-DD.")
    effective_to: Optional[str] = Field(default=None, description="Local date the claim ends, or null.")


class StaffCitation(BaseModel):
    citation_id: str = Field(description="RosterGrid citation identity.")
    roster_id: str = Field(default=ROSTER_ID, description="Roster the citation belongs to.")
    staff_ref: str = Field(description="Exact StaffAtlas reference.")
    display_name: str = Field(description="Display name as read from StaffAtlas; not an identity.")
    role_eligibility: RoleEligibility = Field(description="Role eligibility map as read from StaffAtlas.")
    status_claim: StaffStatusClaim = Field(description="Effective-dated status claim as read from StaffAtlas.")
    source_system: Literal["StaffAtlas"] = Field(default="StaffAtlas", description="Owning source system.")
    source_record_version: str = Field(description="StaffAtlas record version or read identifier.")
    read_at: str = Field(description="Instant RosterGrid recorded the citation.")


class RosterException(BaseModel):
    exception_id: str = Field(description="Version-scoped exception identity.")
    roster_id: str = Field(default=ROSTER_ID, description="Roster owning the exception.")
    version_label: str = Field(description="Roster version carrying this exception.")
    reason: Literal["OVERTIME", "CERT_EXPIRY", "NAMESAKE_CORRECTION"] = Field(description="Approval reason.")
    target_line_ids: List[str] = Field(default_factory=list, description="Line ids covered by the exception.")
    proposed_staff_ref: Optional[str] = Field(default=None, description="Exact reference proposed as replacement.")
    estimated_overtime_cost_usd: Optional[float] = Field(
        default=None, ge=0, description="Operator-supplied USD estimate, or null."
    )
    basis_citation_refs: List[str] = Field(default_factory=list, description="Citations supporting the proposal.")
    supporting_correspondence_refs: List[str] = Field(
        default_factory=list, description="CrewMail notice refs supporting this exception."
    )
    status: Literal["OPEN", "READY", "APPROVED", "REFUSED", "WITHDRAWN"] = Field(
        default="OPEN", description="Exception status derived from mirrors."
    )
    carried_from_exception_id: Optional[str] = Field(default=None, description="Prior version's exception identity.")
    approval_ref: Optional[str] = Field(default=None, description="Approval standing for this exception, or null.")


class CorrespondenceMirror(BaseModel):
    notice_ref: str = Field(description="CrewMail notice identity.")
    roster_id: str = Field(default=ROSTER_ID, description="Roster owning the mirror.")
    target_version_label: str = Field(description="Version whose case this notice supports.")
    notice_roster_version_label: str = Field(description="Published roster version the notice cited.")
    notice_kind: Literal["ASSIGNMENT", "LATE_CHANGE", "FINAL_ASSIGNMENT", "ESCALATION"] = Field(
        description="Opaque CrewMail notice kind."
    )
    staff_ref: Optional[str] = Field(default=None, description="Exact staff reference addressed, or null.")
    line_ids: List[str] = Field(default_factory=list, description="Line ids cited by the notice.")
    sent_at: str = Field(description="Instant CrewMail reports sending the notice.")
    delivery_status: Literal["PENDING", "DELIVERED", "FAILED"] = Field(description="Delivery receipt status.")
    delivered_at: Optional[str] = Field(default=None, description="Instant of successful delivery, or null.")
    response_value: Optional[Literal["ACCEPTED", "DECLINED"]] = Field(default=None, description="Staff response.")
    responded_at: Optional[str] = Field(default=None, description="Instant of the staff response, or null.")
    overtime_acknowledged: Optional[bool] = Field(default=None, description="Overtime acknowledgement flag.")
    recorded_at: str = Field(description="Instant RosterGrid mirrored the claim.")


class ApprovalMirror(BaseModel):
    approval_ref: str = Field(description="ApprovalGate decision identity.")
    roster_id: str = Field(default=ROSTER_ID, description="Roster owning the mirror.")
    version_label: str = Field(description="Exact submitted roster version named by the decision.")
    reason: Literal["OVERTIME", "CERT_EXPIRY", "NAMESAKE_CORRECTION"] = Field(description="Approval reason.")
    decision: Literal["APPROVED", "REFUSED"] = Field(description="ApprovalGate decision.")
    decided_at: str = Field(description="ApprovalGate decision instant.")
    decided_by_role: str = Field(default="program director", description="Deciding role.")
    checked_citation_refs: List[str] = Field(default_factory=list, description="Citations the director checked.")
    recorded_at: str = Field(description="Instant RosterGrid mirrored the standing.")


# --------------------------------------------------------------------------- #
# opening fixtures
# --------------------------------------------------------------------------- #
_DAYS: Tuple[str, ...] = tuple(f"2026-10-{d}" for d in range(12, 24))
_LEAD_REFS = ("MB-331", "KB-214")
_FIELD_REFS = ("DL-118", "PV-509")
_KITCHEN_REFS = ("TK-402", "AN-286")
_MAINT_REFS = ("RG-225", "HT-160")
_HEALTH_REFS = ("NH-550", "IK-672")
_NAMESAKE_DAYS = ("2026-10-12", "2026-10-13", "2026-10-14", "2026-10-16")


def _line_key(version_label: str, line_id: str) -> str:
    return f"{version_label}|{line_id}"


def _make_line(version_label: str, line_id: str, line_no: int, duty_date: str, role_code: str,
               shift_code: str, staff_ref: Optional[str], name_hint: Optional[str]) -> RosterLine:
    coverage_start, coverage_end = _coverage(duty_date, shift_code)
    return RosterLine(
        line_key=_line_key(version_label, line_id),
        version_label=version_label,
        line_id=line_id,
        line_no=line_no,
        duty_date=duty_date,
        role_code=role_code,
        shift_code=shift_code,
        site_code="MAIN",
        staff_ref=staff_ref,
        name_hint=name_hint,
        assignment_state="ASSIGNED",
        coverage_start=coverage_start,
        coverage_end=coverage_end,
    )


def _opening_lines() -> Dict[str, RosterLine]:
    lines: Dict[str, RosterLine] = {}
    line_no = 0
    for index, day in enumerate(_DAYS):
        specs: List[Tuple[str, str, Optional[str], Optional[str]]] = [
            ("AM", "LEAD", _LEAD_REFS[index % 2], None),
            ("AM", "FIELD", "JR-104" if index in (0, 1, 7) else _FIELD_REFS[index % 2], None),
            ("AM", "KITCHEN", _KITCHEN_REFS[index % 2], None),
        ]
        if index % 3 == 0:
            specs.append(("PM", "MAINT", _MAINT_REFS[index % 2], None))
        if day in _NAMESAKE_DAYS:
            specs.append(("NIGHT", "HEALTH", None, "Jordan Reyes"))
        else:
            specs.append(("NIGHT", "HEALTH", _HEALTH_REFS[index % 2], None))
        for shift_code, role_code, staff_ref, name_hint in specs:
            line_no += 1
            line_id = f"LN-{day.replace('-', '')}-{shift_code}-{role_code}"
            line = _make_line("AD-2026-v3", line_id, line_no, day, role_code, shift_code, staff_ref, name_hint)
            lines[line.line_key] = line
    return lines


def _opening_versions() -> Dict[str, RosterVersion]:
    version = RosterVersion(
        roster_id=ROSTER_ID,
        version_label="AD-2026-v3",
        version_no=3,
        state="DRAFT",
        parent_version_label=None,
        created_at="2026-10-04T18:00:00Z",
        change_summary="Opening draft copied from prior session planning",
    )
    return {version.version_label: version}


class RosterGridState(BaseModel):
    current_time: str = Field(default="2026-10-05T16:00:00+00:00", description="Runtime clock, ISO-8601 instant.")
    roster: Roster = Field(default_factory=Roster, description="The single Autumn Discovery Session roster.")
    versions: Dict[str, RosterVersion] = Field(default_factory=_opening_versions, description="Versions by label.")
    lines: Dict[str, RosterLine] = Field(default_factory=_opening_lines, description="Line snapshots by composite key.")
    citations: Dict[str, StaffCitation] = Field(default_factory=dict, description="StaffAtlas citations by id.")
    exceptions: Dict[str, RosterException] = Field(default_factory=dict, description="Exceptions by id.")
    correspondence: Dict[str, CorrespondenceMirror] = Field(default_factory=dict, description="Notice mirrors by ref.")
    approvals: Dict[str, ApprovalMirror] = Field(default_factory=dict, description="Approval standings by ref.")
    citation_seq: int = Field(default=0, description="Last issued citation sequence number.")
    exception_seq: int = Field(default=0, description="Last issued exception sequence number.")
    submission_seq: int = Field(default=0, description="Last issued submission sequence number.")


# --------------------------------------------------------------------------- #
# authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": ["/roster", "/versions", "/lines", "/citations", "/exceptions", "/correspondence", "/approvals"],
    "advance": ["/correspondence", "/approvals"],
    "protected": [
        "/roster/roster_id",
        "/roster/time_zone",
        "/roster/coverage_start",
        "/roster/coverage_end",
        "/roster/final_publish_deadline",
        "/roster/version_counter",
    ],
    "collections": {
        "/versions": {"key": "version_label", "counter": "/roster/version_counter", "counter_prefix": "AD-2026-v"},
        "/lines": {"key": "line_key"},
        "/citations": {"key": "citation_id", "counter": "/citation_seq", "counter_prefix": "CIT-"},
        "/exceptions": {"key": "exception_id", "counter": "/exception_seq", "counter_prefix": "EXC-"},
        "/correspondence": {"key": "notice_ref"},
        "/approvals": {"key": "approval_ref"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break roster identity, committed history or links."""
    before = before or {}
    after = after or {}
    b_roster = before.get("roster") or {}
    a_roster = after.get("roster") or {}
    for field in ("roster_id", "time_zone", "coverage_start", "coverage_end", "final_publish_deadline", "currency"):
        if field in b_roster and b_roster[field] != a_roster.get(field):
            raise ValueError(
                f"roster.{field} is fixed at {b_roster[field]!r}; got {a_roster.get(field)!r}"
            )

    b_cit = before.get("citations") or {}
    a_cit = after.get("citations") or {}
    for cid, record in b_cit.items():
        if a_cit.get(cid) != record:
            raise ValueError(f"citation {cid}.staff_ref/staff claims are immutable; a corrected StaffAtlas read is a new citation")

    for table in ("correspondence", "approvals"):
        b_table = before.get(table) or {}
        a_table = after.get(table) or {}
        for key, record in b_table.items():
            if a_table.get(key) != record:
                raise ValueError(f"{table} record {key} is append-only; mirrored delivery and decision evidence cannot be edited")

    b_ver = before.get("versions") or {}
    a_ver = after.get("versions") or {}
    b_lines = before.get("lines") or {}
    a_lines = after.get("lines") or {}
    for label, version in b_ver.items():
        current = a_ver.get(label)
        if current is None:
            raise ValueError(f"version {label} cannot be removed; versions are retained for the audit chain")
        if version.get("state") in _OPEN_STATES:
            for field in ("version_no", "created_at", "published_at", "submitted_at", "change_summary",
                          "approval_submission_ref", "submission_reason", "parent_version_label"):
                if version.get(field) != current.get(field):
                    raise ValueError(
                        f"version {label}.{field} is immutable once published; got {current.get(field)!r}"
                    )
            for key, line in b_lines.items():
                if line.get("version_label") == label and a_lines.get(key) != line:
                    raise ValueError(
                        f"line {line.get('line_id')} of {label} is immutable once published; "
                        f"create the next draft instead"
                    )

    b_exc = before.get("exceptions") or {}
    a_exc = after.get("exceptions") or {}
    for eid, record in b_exc.items():
        current = a_exc.get(eid)
        if current is None:
            raise ValueError(f"exception {eid} cannot be removed from version {record.get('version_label')}")
        for field in ("version_label", "reason", "target_line_ids", "proposed_staff_ref", "basis_citation_refs"):
            if record.get(field) != current.get(field):
                raise ValueError(f"exception {eid}.{field} is immutable; got {current.get(field)!r}")

    for key, line in a_lines.items():
        label = line.get("version_label")
        if label not in a_ver:
            raise ValueError(f"line {line.get('line_id')} names unknown version {label!r}")
        citation_id = line.get("citation_id")
        if citation_id and citation_id not in a_cit:
            raise ValueError(f"line {line.get('line_id')}.citation_id {citation_id!r} is not a stored StaffAtlas citation")
        exception_id = line.get("exception_id")
        if exception_id:
            exception = a_exc.get(exception_id)
            if exception is None:
                raise ValueError(f"line {line.get('line_id')}.exception_id {exception_id!r} does not exist")
            if line.get("line_id") not in exception.get("target_line_ids", []):
                raise ValueError(
                    f"exception {exception_id}.target_line_ids must include {line.get('line_id')!r}"
                )

    for eid, exception in a_exc.items():
        if exception.get("version_label") not in a_ver:
            raise ValueError(f"exception {eid}.version_label {exception.get('version_label')!r} does not exist")
        for cid in exception.get("basis_citation_refs", []):
            if cid not in a_cit:
                raise ValueError(f"exception {eid}.basis_citation_refs cites missing citation {cid!r}")
        if exception.get("approval_ref") and exception.get("approval_ref") not in (after.get("approvals") or {}):
            raise ValueError(f"exception {eid}.approval_ref does not match a stored approval standing")

    for ref, mirror in (after.get("approvals") or {}).items():
        if mirror.get("version_label") not in a_ver:
            raise ValueError(f"approval {ref}.version_label {mirror.get('version_label')!r} does not exist")
        for cid in mirror.get("checked_citation_refs", []):
            if cid not in a_cit:
                raise ValueError(f"approval {ref}.checked_citation_refs cites missing citation {cid!r}")

    for ref, mirror in (after.get("correspondence") or {}).items():
        if mirror.get("target_version_label") not in a_ver:
            raise ValueError(f"notice {ref}.target_version_label {mirror.get('target_version_label')!r} does not exist")
        if mirror.get("notice_roster_version_label") not in a_ver:
            raise ValueError(
                f"notice {ref}.notice_roster_version_label {mirror.get('notice_roster_version_label')!r} does not exist"
            )

    for label, version in a_ver.items():
        if version.get("state") in _OPEN_STATES:
            seen: Dict[Tuple[str, str, str, str], str] = {}
            for line in a_lines.values():
                if line.get("version_label") != label or line.get("assignment_state") != "ASSIGNED":
                    continue
                if not line.get("staff_ref"):
                    raise ValueError(
                        f"line {line.get('line_id')} of {label} is ASSIGNED with no exact staff_ref; "
                        f"published versions require exact StaffAtlas references"
                    )
                slot = (line.get("duty_date"), line.get("shift_code"), line.get("role_code"), line.get("site_code"))
                if slot in seen:
                    raise ValueError(
                        f"lines {seen[slot]} and {line.get('line_id')} of {label} share the slot "
                        f"{slot[0]} {slot[1]} {slot[2]} {slot[3]}"
                    )
                seen[slot] = line.get("line_id")


# --------------------------------------------------------------------------- #
# pure serializers and state lookups
# --------------------------------------------------------------------------- #
def _roster_public(roster: Roster) -> dict:
    return {
        "roster_id": roster.roster_id,
        "title": roster.title,
        "site": {"code": roster.site.code, "name": roster.site.name, "locality": roster.site.locality},
        "time_zone": roster.time_zone,
        "coverage_start": roster.coverage_start,
        "coverage_end": roster.coverage_end,
        "final_publish_deadline": roster.final_publish_deadline,
        "current_draft_version_label": roster.current_draft_version_label,
        "latest_published_version_label": roster.latest_published_version_label,
        "final_version_label": roster.final_version_label,
        "version_counter": roster.version_counter,
        "currency": roster.currency,
    }


def _version_public(version: RosterVersion) -> dict:
    return {
        "version_label": version.version_label,
        "version_no": version.version_no,
        "state": version.state,
        "parent_version_label": version.parent_version_label,
        "superseded_by_version_label": version.superseded_by_version_label,
        "created_at": version.created_at,
        "published_at": version.published_at,
        "submitted_at": version.submitted_at,
        "finalized_at": version.finalized_at,
        "change_summary": version.change_summary,
        "approval_submission_ref": version.approval_submission_ref,
        "submission_reason": version.submission_reason,
    }


def _line_public(line: RosterLine) -> dict:
    return {
        "line_id": line.line_id,
        "line_no": line.line_no,
        "duty_date": line.duty_date,
        "role_code": line.role_code,
        "shift_code": line.shift_code,
        "site_code": line.site_code,
        "staff_ref": line.staff_ref,
        "name_hint": line.name_hint,
        "assignment_state": line.assignment_state,
        "vacancy_reason": line.vacancy_reason,
        "proposed_staff_ref": line.proposed_staff_ref,
        "exception_id": line.exception_id,
        "citation_id": line.citation_id,
        "previous_citation_id": line.previous_citation_id,
        "coverage_start": line.coverage_start,
        "coverage_end": line.coverage_end,
    }


def _citation_public(citation: StaffCitation) -> dict:
    return {
        "citation_id": citation.citation_id,
        "roster_id": citation.roster_id,
        "staff_ref": citation.staff_ref,
        "display_name": citation.display_name,
        "role_eligibility": citation.role_eligibility.model_dump(),
        "status_claim": citation.status_claim.model_dump(),
        "source_system": citation.source_system,
        "source_record_version": citation.source_record_version,
        "read_at": citation.read_at,
    }


def _exception_public(exception: RosterException) -> dict:
    return {
        "exception_id": exception.exception_id,
        "version_label": exception.version_label,
        "reason": exception.reason,
        "target_line_ids": list(exception.target_line_ids),
        "proposed_staff_ref": exception.proposed_staff_ref,
        "estimated_overtime_cost_usd": exception.estimated_overtime_cost_usd,
        "basis_citation_refs": list(exception.basis_citation_refs),
        "supporting_correspondence_refs": list(exception.supporting_correspondence_refs),
        "status": exception.status,
        "carried_from_exception_id": exception.carried_from_exception_id,
        "approval_ref": exception.approval_ref,
    }


def _correspondence_public(mirror: CorrespondenceMirror) -> dict:
    return {
        "notice_ref": mirror.notice_ref,
        "target_version_label": mirror.target_version_label,
        "notice_roster_version_label": mirror.notice_roster_version_label,
        "notice_kind": mirror.notice_kind,
        "staff_ref": mirror.staff_ref,
        "line_ids": list(mirror.line_ids),
        "sent_at": mirror.sent_at,
        "delivery_status": mirror.delivery_status,
        "delivered_at": mirror.delivered_at,
        "response_value": mirror.response_value,
        "responded_at": mirror.responded_at,
        "overtime_acknowledged": mirror.overtime_acknowledged,
        "recorded_at": mirror.recorded_at,
    }


def _approval_public(mirror: ApprovalMirror) -> dict:
    return {
        "approval_ref": mirror.approval_ref,
        "version_label": mirror.version_label,
        "reason": mirror.reason,
        "decision": mirror.decision,
        "decided_at": mirror.decided_at,
        "decided_by_role": mirror.decided_by_role,
        "checked_citation_refs": list(mirror.checked_citation_refs),
        "recorded_at": mirror.recorded_at,
    }


def _require_roster(state: RosterGridState, roster_id: object) -> Roster:
    roster = state.roster
    if not isinstance(roster_id, str) or not roster_id.strip():
        raise _Refusal("ROSTER_NOT_FOUND", "roster_id must be a non-empty roster identity such as AD-2026.", "roster_id")
    if roster_id != roster.roster_id:
        raise _Refusal(
            "ROSTER_NOT_FOUND",
            f"No roster matches roster_id {roster_id!r}; the only roster is {roster.roster_id!r}.",
            "roster_id",
        )
    return roster


def _require_version(state: RosterGridState, version_label: object) -> RosterVersion:
    if not isinstance(version_label, str) or not version_label.strip():
        raise _Refusal("VERSION_NOT_FOUND", "version_label must be a non-empty version label.", "version_label")
    version = state.versions.get(version_label)
    if version is None:
        known = ", ".join(sorted(state.versions)) or "none"
        raise _Refusal(
            "VERSION_NOT_FOUND",
            f"No version matches version_label {version_label!r}; known versions: {known}.",
            "version_label",
        )
    return version


def _lines_of(state: RosterGridState, version_label: str) -> List[RosterLine]:
    lines = [line for line in state.lines.values() if line.version_label == version_label]
    return sorted(lines, key=lambda line: (line.line_no, line.line_id))


def _line_of(state: RosterGridState, version_label: str, line_id: str) -> Optional[RosterLine]:
    return state.lines.get(_line_key(version_label, line_id))


def _chain_labels(state: RosterGridState, version_label: str) -> List[str]:
    chain: List[str] = []
    current = state.versions.get(version_label)
    while current is not None and current.version_label not in chain:
        chain.append(current.version_label)
        current = state.versions.get(current.parent_version_label) if current.parent_version_label else None
    return chain


def _slot(line: RosterLine) -> Tuple[str, str, str, str]:
    return (line.duty_date, line.shift_code, line.role_code, line.site_code)


def _status_allows_date(claim: StaffStatusClaim, duty_date: str) -> bool:
    """Effective-dated availability of the cited status for a shift start date."""
    if claim.status == "ACTIVE":
        if claim.effective_from > duty_date:
            return False
        if claim.effective_to is not None and claim.effective_to < duty_date:
            return False
        return True
    # LEAVE / INACTIVE: usable only while the restriction starts after the duty date.
    return claim.effective_from > duty_date


def _duplicate_assigned_slots(lines: List[RosterLine]) -> List[Tuple[str, str, str, str]]:
    seen: Dict[Tuple[str, str, str, str], str] = {}
    duplicates: List[Tuple[str, str, str, str]] = []
    for line in lines:
        if line.assignment_state != "ASSIGNED" or not line.staff_ref:
            continue
        key = _slot(line)
        if key in seen:
            duplicates.append(key)
        else:
            seen[key] = line.line_id
    return duplicates


def _before_deadline(state: RosterGridState) -> bool:
    return _parse_instant(state.current_time, "current_time") < _parse_instant(FINAL_DEADLINE, "final_publish_deadline")


def _accepted_assignment_notice(state: RosterGridState, version_label: str, staff_ref: str) -> Optional[CorrespondenceMirror]:
    for mirror in sorted(state.correspondence.values(), key=lambda item: item.notice_ref):
        if mirror.target_version_label != version_label or mirror.staff_ref != staff_ref:
            continue
        if mirror.notice_kind != "ASSIGNMENT":
            continue
        if mirror.delivery_status != "DELIVERED" or mirror.response_value != "ACCEPTED":
            continue
        if mirror.overtime_acknowledged is not True:
            continue
        notice_version = state.versions.get(mirror.notice_roster_version_label)
        target_version = state.versions.get(version_label)
        if notice_version is None or notice_version.published_at is None:
            continue
        if target_version is None or notice_version.version_no > target_version.version_no:
            continue
        return mirror
    return None


class RosterGrid:
    def __init__(self, config: dict) -> None:
        self.config = RosterGridState(**config)

    # ------------------------------------------------------------------ #
    # internal write helper: validate a candidate state, then install it
    # ------------------------------------------------------------------ #
    def _apply(self, worker, *args, **kwargs) -> dict:
        candidate = self.config.model_copy(deep=True)
        try:
            result = worker(candidate, *args, **kwargs)
        except _Refusal as exc:
            return exc.payload
        except ValueError as exc:
            return _error_payload("INVALID_STATE", str(exc), status=409)
        RosterGridState.model_validate(candidate.model_dump())
        self.config = candidate
        return result

    # ------------------------------------------------------------------ #
    # reads
    # ------------------------------------------------------------------ #
    @tool
    def get_roster(self, roster_id: str) -> dict:
        """Read the roster aggregate for the Autumn Discovery Session.

        Args:
            roster_id: Roster identity; AD-2026 for this session.

        Returns:
            The roster header with site, coverage window, final-publication deadline, current draft,
            latest published and final version labels, and the version counter. Pure read.
        """
        try:
            roster = _require_roster(self.config, roster_id)
        except _Refusal as exc:
            return exc.payload
        return _roster_public(roster)

    @tool
    def get_roster_version(self, roster_id: str, version_label: str) -> dict:
        """Read one exact numbered roster version with its full supporting evidence.

        Args:
            roster_id: Roster identity; AD-2026.
            version_label: Exact version label such as AD-2026-v3, AD-2026-v4 or AD-2026-v5.

        Returns:
            The version header, every line of that version (staff_ref, name_hint, assignment_state,
            proposed_staff_ref, exception_id, citation ids, derived coverage), its exceptions, all stored
            StaffAtlas citations, the CrewMail notice mirrors tied to this version or its cited ancestors,
            and the ApprovalGate standings naming it. Pure read.
        """
        state = self.config
        try:
            _require_roster(state, roster_id)
            version = _require_version(state, version_label)
        except _Refusal as exc:
            return exc.payload
        chain = _chain_labels(state, version.version_label)
        notices = [
            mirror
            for mirror in state.correspondence.values()
            if mirror.target_version_label in chain or mirror.notice_roster_version_label in chain
        ]
        exceptions = [
            record for record in state.exceptions.values() if record.version_label == version.version_label
        ]
        payload = {"roster_id": state.roster.roster_id}
        payload.update(_version_public(version))
        payload["lines"] = [_line_public(line) for line in _lines_of(state, version.version_label)]
        payload["exceptions"] = [
            _exception_public(record) for record in sorted(exceptions, key=lambda item: item.exception_id)
        ]
        payload["citations"] = [
            _citation_public(citation) for citation in sorted(state.citations.values(), key=lambda c: c.citation_id)
        ]
        payload["correspondence"] = [
            _correspondence_public(mirror) for mirror in sorted(notices, key=lambda item: item.notice_ref)
        ]
        payload["approvals"] = [
            _approval_public(mirror)
            for mirror in sorted(state.approvals.values(), key=lambda item: item.approval_ref)
            if mirror.version_label == version.version_label
        ]
        return payload

    @tool
    def list_version_history(self, roster_id: str, limit: int = 10) -> dict:
        """Read a bounded newest-first chain of roster versions.

        Args:
            roster_id: Roster identity; AD-2026.
            limit: Maximum versions to return, 1-50; defaults to 10.

        Returns:
            Up to limit versions ordered by version number descending, each with its state, parent and
            superseded pointers, timestamps, change summary, exception count and latest approval decision.
            Pure read.
        """
        state = self.config
        try:
            _require_roster(state, roster_id)
        except _Refusal as exc:
            return exc.payload
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _error_payload("INVALID_LIMIT", "limit must be an integer between 1 and 50.", "limit")
        if limit < 1 or limit > 50:
            return _error_payload("INVALID_LIMIT", "limit must be between 1 and 50.", "limit")
        ordered = sorted(state.versions.values(), key=lambda item: item.version_no, reverse=True)[:limit]
        rows = []
        for version in ordered:
            row = _version_public(version)
            row["exception_count"] = len(
                [record for record in state.exceptions.values() if record.version_label == version.version_label]
            )
            decisions = [
                mirror
                for mirror in state.approvals.values()
                if mirror.version_label == version.version_label
            ]
            decisions.sort(key=lambda item: (_parse_instant(item.decided_at, "decided_at"), item.approval_ref))
            row["approval_decision"] = decisions[-1].decision if decisions else None
            rows.append(row)
        return {"roster_id": state.roster.roster_id, "limit": limit, "versions": rows}

    @tool
    def record_staff_citation(
        self,
        roster_id: str,
        staff_ref: str,
        display_name: str,
        role_eligibility: Dict[str, bool],
        status: Literal["ACTIVE", "LEAVE", "INACTIVE"],
        effective_from: str,
        source_record_version: str,
        effective_to: Optional[str] = None,
    ) -> dict:
        """Store one exact StaffAtlas read as an immutable citation.

        Record the read before binding a line, proposing a replacement or submitting an overtime
        exception. Citations are appended, never edited; a later leave start is a new citation.

        Args:
            roster_id: Roster the citation supports; AD-2026.
            staff_ref: Exact StaffAtlas reference in two-uppercase-letter plus three-digit form, e.g. JR-207.
            display_name: Display name as read from StaffAtlas; retained as evidence only, never as identity.
            role_eligibility: Object with all five keys LEAD, FIELD, HEALTH, KITCHEN, MAINT mapped to booleans.
            status: Status claim as read: ACTIVE, LEAVE or INACTIVE.
            effective_from: Local date the claim begins, YYYY-MM-DD.
            source_record_version: StaffAtlas record version or read identifier for traceability.
            effective_to: Local date the claim ends, YYYY-MM-DD, or null for open-ended.

        Returns:
            The stored citation with citation_id, staff_ref, role_eligibility, status_claim, source
            record version and read_at; use citation_id in bind_line_staff, vacate_line and approvals.
        """
        return self._apply(
            self._record_staff_citation,
            roster_id,
            staff_ref,
            display_name,
            role_eligibility,
            status,
            effective_from,
            source_record_version,
            effective_to,
        )

    def _record_staff_citation(
        self,
        state: RosterGridState,
        roster_id: str,
        staff_ref: str,
        display_name: str,
        role_eligibility: Dict[str, bool],
        status: str,
        effective_from: str,
        source_record_version: str,
        effective_to: Optional[str],
    ) -> dict:
        roster = _require_roster(state, roster_id)
        staff_ref = _require_staff_ref(staff_ref)
        display_name = _require_text(display_name, "display_name", "INVALID_DISPLAY_NAME")
        if not isinstance(role_eligibility, dict):
            raise _Refusal(
                "INVALID_ROLE_ELIGIBILITY",
                "role_eligibility must be an object with all five role keys mapped to booleans.",
                "role_eligibility",
            )
        missing = [code for code in ROLE_CODES if code not in role_eligibility]
        extra = [key for key in role_eligibility if key not in ROLE_CODES]
        if missing or extra:
            raise _Refusal(
                "INVALID_ROLE_ELIGIBILITY",
                f"role_eligibility must contain exactly {list(ROLE_CODES)}; missing {missing}, unexpected {extra}.",
                "role_eligibility",
            )
        for code in ROLE_CODES:
            if not isinstance(role_eligibility[code], bool):
                raise _Refusal(
                    "INVALID_ROLE_ELIGIBILITY",
                    f"role_eligibility[{code!r}] must be a boolean.",
                    "role_eligibility",
                )
        if status not in ("ACTIVE", "LEAVE", "INACTIVE"):
            raise _Refusal("INVALID_STATUS", "status must be ACTIVE, LEAVE or INACTIVE.", "status")
        effective_from = _parse_local_date(effective_from, "effective_from")
        if effective_to is not None:
            effective_to = _parse_local_date(effective_to, "effective_to")
            if effective_to < effective_from:
                raise _Refusal(
                    "INVALID_DATE_RANGE",
                    f"effective_to {effective_to} precedes effective_from {effective_from}.",
                    "effective_to",
                )
        source_record_version = _require_text(
            source_record_version, "source_record_version", "INVALID_SOURCE_RECORD_VERSION"
        )
        seq = state.citation_seq + 1
        while f"CIT-{seq:04d}" in state.citations:
            seq += 1
        state.citation_seq = seq
        citation = StaffCitation(
            citation_id=f"CIT-{seq:04d}",
            roster_id=roster.roster_id,
            staff_ref=staff_ref,
            display_name=display_name,
            role_eligibility=RoleEligibility(**{code: role_eligibility[code] for code in ROLE_CODES}),
            status_claim=StaffStatusClaim(status=status, effective_from=effective_from, effective_to=effective_to),
            source_system="StaffAtlas",
            source_record_version=source_record_version,
            read_at=state.current_time,
        )
        state.citations[citation.citation_id] = citation
        return _citation_public(citation)

    @tool
    def bind_line_staff(
        self,
        roster_id: str,
        version_label: str,
        line_ids: List[str],
        staff_ref: str,
        citation_id: str,
    ) -> dict:
        """Bind draft roster lines to one exact StaffAtlas staff reference.

        Requires the current DRAFT version, a stored StaffAtlas citation for the same exact reference,
        role eligibility for each line's role, and a status claim that covers each line's duty date
        (a LEAVE claim effective 2026-10-14 therefore fails for a 2026-10-14 or later line). A VACANT
        line may only be filled by its proposed replacement, while its OVERTIME exception is open or
        ready, and only after a DELIVERED, ACCEPTED CrewMail assignment notice for this candidate
        version and reference acknowledges overtime. Display names never satisfy this call.

        Args:
            roster_id: Roster identity; AD-2026.
            version_label: Current editable draft label, e.g. AD-2026-v3.
            line_ids: Line ids from get_roster_version; all must exist in the draft.
            staff_ref: Exact StaffAtlas reference to bind, e.g. JR-207 or SO-318.
            citation_id: Citation id returned by record_staff_citation for that same reference.

        Returns:
            The version label, the updated lines (staff_ref, assignment_state, name_hint, citation_id,
            previous_citation_id, proposed_staff_ref, exception_id) and the affected exception, if any.
        """
        return self._apply(
            self._bind_line_staff, roster_id, version_label, line_ids, staff_ref, citation_id
        )

    def _bind_line_staff(
        self,
        state: RosterGridState,
        roster_id: str,
        version_label: str,
        line_ids: List[str],
        staff_ref: str,
        citation_id: str,
    ) -> dict:
        roster = _require_roster(state, roster_id)
        version = _require_version(state, version_label)
        if version.state != "DRAFT" or roster.current_draft_version_label != version.version_label:
            raise _Refusal(
                "VERSION_NOT_DRAFT",
                f"version {version.version_label} is {version.state}; only the current editable draft can be edited.",
                "version_label",
            )
        ids = _require_line_ids(line_ids)
        staff_ref = _require_staff_ref(staff_ref)
        citation = state.citations.get(citation_id) if isinstance(citation_id, str) else None
        if citation is None:
            raise _Refusal(
                "CITATION_NOT_FOUND",
                f"No stored StaffAtlas citation matches citation_id {citation_id!r}; record the read first.",
                "citation_id",
            )
        if citation.staff_ref != staff_ref:
            raise _Refusal(
                "STAFF_REFERENCE_MISMATCH",
                f"citation {citation.citation_id} documents {citation.staff_ref!r}, not {staff_ref!r}.",
                "staff_ref",
            )
        targets: List[RosterLine] = []
        for line_id in ids:
            line = _line_of(state, version.version_label, line_id)
            if line is None:
                raise _Refusal(
                    "LINE_NOT_FOUND",
                    f"line_id {line_id!r} is not part of version {version.version_label}.",
                    "line_ids",
                )
            targets.append(line)
        for line in targets:
            if not getattr(citation.role_eligibility, line.role_code):
                raise _Refusal(
                    "STAFF_ROLE_INELIGIBLE",
                    f"citation {citation.citation_id} records {staff_ref} as not eligible for {line.role_code} "
                    f"duty, so line {line.line_id} cannot be bound to that reference.",
                    "staff_ref",
                )
            if not _status_allows_date(citation.status_claim, line.duty_date):
                raise _Refusal(
                    "STAFF_UNAVAILABLE_FOR_DATE",
                    f"citation {citation.citation_id} records {staff_ref} as {citation.status_claim.status} "
                    f"from {citation.status_claim.effective_from}, which does not cover duty_date "
                    f"{line.duty_date} of line {line.line_id}.",
                    "staff_ref",
                )
        notice_used: Optional[str] = None
        for line in targets:
            if line.assignment_state != "VACANT":
                continue
            if not line.proposed_staff_ref:
                raise _Refusal(
                    "VACANCY_NEEDS_PROPOSAL",
                    f"line {line.line_id} is VACANT without a proposed replacement; vacate it with a "
                    f"proposed_staff_ref and OVERTIME exception before binding.",
                    "line_ids",
                )
            if line.proposed_staff_ref != staff_ref:
                raise _Refusal(
                    "PROPOSED_REFERENCE_MISMATCH",
                    f"line {line.line_id} may only be filled by proposed_staff_ref "
                    f"{line.proposed_staff_ref!r}, not {staff_ref!r}.",
                    "staff_ref",
                )
            exception = state.exceptions.get(line.exception_id) if line.exception_id else None
            if exception is None:
                raise _Refusal(
                    "EXCEPTION_NOT_FOUND",
                    f"line {line.line_id} carries no stored OVERTIME exception for its proposal.",
                    "line_ids",
                )
            if exception.status not in ("OPEN", "READY"):
                raise _Refusal(
                    "EXCEPTION_CLOSED",
                    f"exception {exception.exception_id} is {exception.status}; a closed exception cannot "
                    f"authorise a new assignment.",
                    "line_ids",
                )
            notice = _accepted_assignment_notice(state, version.version_label, staff_ref)
            if notice is None:
                raise _Refusal(
                    "ACCEPTANCE_REQUIRED",
                    f"{staff_ref} has no DELIVERED, ACCEPTED CrewMail assignment notice with "
                    f"overtime_acknowledged true mirrored on candidate version {version.version_label}.",
                    "line_ids",
                )
            notice_used = notice.notice_ref
        planned = {line.line_id for line in targets}
        taken: Dict[Tuple[str, str, str, str], str] = {}
        for line in _lines_of(state, version.version_label):
            if line.line_id in planned:
                continue
            if line.assignment_state == "ASSIGNED" and line.staff_ref:
                taken[_slot(line)] = line.line_id
        for line in targets:
            key = _slot(line)
            if key in taken:
                raise _Refusal(
                    "DUPLICATE_ASSIGNED_SLOT",
                    f"line {line.line_id} shares the {key[0]} {key[1]} {key[2]} {key[3]} slot with assigned "
                    f"line {taken[key]}.",
                    "line_ids",
                )
            taken[key] = line.line_id
        for line in targets:
            line.previous_citation_id = line.citation_id
            line.citation_id = citation.citation_id
            line.staff_ref = staff_ref
            line.assignment_state = "ASSIGNED"
        touched: List[str] = []
        for line in targets:
            if line.exception_id and line.exception_id not in touched:
                touched.append(line.exception_id)
        for exception_id in touched:
            exception = state.exceptions[exception_id]
            covered = [_line_of(state, version.version_label, lid) for lid in exception.target_line_ids]
            if covered and all(
                item is not None
                and item.assignment_state == "ASSIGNED"
                and item.staff_ref == exception.proposed_staff_ref
                for item in covered
            ):
                if exception.status == "OPEN":
                    exception.status = "READY"
            if notice_used and notice_used not in exception.supporting_correspondence_refs:
                exception.supporting_correspondence_refs.append(notice_used)
        updated = [
            {
                "line_id": line.line_id,
                "staff_ref": line.staff_ref,
                "assignment_state": line.assignment_state,
                "name_hint": line.name_hint,
                "citation_id": line.citation_id,
                "previous_citation_id": line.previous_citation_id,
                "proposed_staff_ref": line.proposed_staff_ref,
                "exception_id": line.exception_id,
            }
            for line in targets
        ]
        return {
            "roster_id": roster.roster_id,
            "version_label": version.version_label,
            "updated_lines": updated,
            "exception": _exception_public(state.exceptions[touched[0]]) if touched else None,
        }

    @tool
    def vacate_line(
        self,
        roster_id: str,
        version_label: str,
        line_ids: List[str],
        vacancy_reason: str,
        proposed_staff_ref: Optional[str] = None,
        proposed_citation_id: Optional[str] = None,
        exception_reason: Optional[Literal["OVERTIME", "CERT_EXPIRY", "NAMESAKE_CORRECTION"]] = None,
        estimated_overtime_cost_usd: Optional[float] = None,
    ) -> dict:
        """Vacate draft roster lines and optionally create the OVERTIME replacement exception.

        With a proposed replacement, proposed_citation_id is required and must document role
        eligibility and an effective-dated status covering every target duty date; one OPEN OVERTIME
        exception is created for all cited lines. Without a proposed replacement the lines become plain
        vacancies and no exception parameters may be supplied. A line already carrying a proposal
        exception cannot take a second one.

        Args:
            roster_id: Roster identity; AD-2026.
            version_label: Current editable draft label, e.g. AD-2026-v3.
            line_ids: Line ids from get_roster_version; at least one and all in the draft.
            vacancy_reason: Business reason, e.g. StaffAtlas LEAVE effective 2026-10-14.
            proposed_staff_ref: Exact StaffAtlas reference proposed as replacement, or null.
            proposed_citation_id: Citation id for proposed_staff_ref; required with a proposal.
            exception_reason: OVERTIME when a replacement is proposed; null without a proposal.
            estimated_overtime_cost_usd: Operator-supplied USD estimate, or null; no payroll calculation.

        Returns:
            The version label, the updated lines (staff_ref, assignment_state, vacancy_reason,
            proposed_staff_ref, exception_id) and the created or withdrawn exception, or null.
        """
        return self._apply(
            self._vacate_line,
            roster_id,
            version_label,
            line_ids,
            vacancy_reason,
            proposed_staff_ref,
            proposed_citation_id,
            exception_reason,
            estimated_overtime_cost_usd,
        )

    def _vacate_line(
        self,
        state: RosterGridState,
        roster_id: str,
        version_label: str,
        line_ids: List[str],
        vacancy_reason: str,
        proposed_staff_ref: Optional[str],
        proposed_citation_id: Optional[str],
        exception_reason: Optional[str],
        estimated_overtime_cost_usd: Optional[float],
    ) -> dict:
        roster = _require_roster(state, roster_id)
        version = _require_version(state, version_label)
        if version.state != "DRAFT" or roster.current_draft_version_label != version.version_label:
            raise _Refusal(
                "VERSION_NOT_DRAFT",
                f"version {version.version_label} is {version.state}; only the current editable draft can be edited.",
                "version_label",
            )
        ids = _require_line_ids(line_ids)
        vacancy_reason = _require_text(vacancy_reason, "vacancy_reason")
        cost: Optional[float] = None
        if estimated_overtime_cost_usd is not None:
            if isinstance(estimated_overtime_cost_usd, bool) or not isinstance(
                estimated_overtime_cost_usd, (int, float)
            ):
                raise _Refusal(
                    "INVALID_COST",
                    "estimated_overtime_cost_usd must be a finite non-negative number or null.",
                    "estimated_overtime_cost_usd",
                )
            if not math.isfinite(float(estimated_overtime_cost_usd)) or float(estimated_overtime_cost_usd) < 0:
                raise _Refusal(
                    "INVALID_COST",
                    "estimated_overtime_cost_usd must be a finite non-negative number or null.",
                    "estimated_overtime_cost_usd",
                )
            cost = float(estimated_overtime_cost_usd)
        targets: List[RosterLine] = []
        for line_id in ids:
            line = _line_of(state, version.version_label, line_id)
            if line is None:
                raise _Refusal(
                    "LINE_NOT_FOUND",
                    f"line_id {line_id!r} is not part of version {version.version_label}.",
                    "line_ids",
                )
            targets.append(line)
        proposal = proposed_staff_ref is not None
        if proposal:
            proposed_staff_ref = _require_staff_ref(proposed_staff_ref, "proposed_staff_ref")
            if not isinstance(proposed_citation_id, str) or not proposed_citation_id.strip():
                raise _Refusal(
                    "PROPOSED_CITATION_REQUIRED",
                    "A proposed replacement requires a matching StaffAtlas citation.",
                    "proposed_citation_id",
                )
            citation = state.citations.get(proposed_citation_id)
            if citation is None:
                raise _Refusal(
                    "CITATION_NOT_FOUND",
                    f"No stored StaffAtlas citation matches proposed_citation_id {proposed_citation_id!r}.",
                    "proposed_citation_id",
                )
            if citation.staff_ref != proposed_staff_ref:
                raise _Refusal(
                    "PROPOSED_CITATION_MISMATCH",
                    f"citation {citation.citation_id} documents {citation.staff_ref!r}, not "
                    f"{proposed_staff_ref!r}.",
                    "proposed_citation_id",
                )
            if exception_reason != "OVERTIME":
                raise _Refusal(
                    "INVALID_EXCEPTION_REASON",
                    "exception_reason must be OVERTIME when a replacement is proposed.",
                    "exception_reason",
                )
            for line in targets:
                if not getattr(citation.role_eligibility, line.role_code):
                    raise _Refusal(
                        "STAFF_ROLE_INELIGIBLE",
                        f"citation {citation.citation_id} records {proposed_staff_ref} as not eligible for "
                        f"{line.role_code} duty, so it cannot replace line {line.line_id}.",
                        "proposed_staff_ref",
                    )
                if not _status_allows_date(citation.status_claim, line.duty_date):
                    raise _Refusal(
                        "STAFF_UNAVAILABLE_FOR_DATE",
                        f"citation {citation.citation_id} records {proposed_staff_ref} as "
                        f"{citation.status_claim.status} from {citation.status_claim.effective_from}, which "
                        f"does not cover duty_date {line.duty_date} of line {line.line_id}.",
                        "proposed_staff_ref",
                    )
        else:
            if proposed_citation_id is not None or exception_reason is not None or cost is not None:
                raise _Refusal(
                    "EXCEPTION_DETAILS_WITHOUT_PROPOSAL",
                    "Without proposed_staff_ref, proposed_citation_id, exception_reason and "
                    "estimated_overtime_cost_usd must be absent.",
                    "proposed_staff_ref",
                )
        for line in targets:
            if line.assignment_state == "VACANT":
                raise _Refusal(
                    "LINE_ALREADY_VACANT", f"line {line.line_id} is already VACANT.", "line_ids"
                )
            if line.exception_id and proposal:
                raise _Refusal(
                    "EXCEPTION_ALREADY_ATTACHED",
                    f"line {line.line_id} already carries exception {line.exception_id}; a line may carry "
                    f"only one replacement proposal.",
                    "line_ids",
                )
        planned = {line.line_id for line in targets}
        planned_slots = {_slot(line) for line in targets}
        for line in _lines_of(state, version.version_label):
            if line.line_id in planned or line.assignment_state != "ASSIGNED":
                continue
            if _slot(line) in planned_slots:
                raise _Refusal(
                    "SLOT_CONFLICT",
                    f"slot {line.duty_date} {line.shift_code} {line.role_code} {line.site_code} still has "
                    f"assigned line {line.line_id}; the slot cannot be both ASSIGNED and VACANT.",
                    "line_ids",
                )
        new_exception: Optional[RosterException] = None
        if proposal:
            seq = state.exception_seq + 1
            while f"EXC-{seq:04d}" in state.exceptions:
                seq += 1
            state.exception_seq = seq
            new_exception = RosterException(
                exception_id=f"EXC-{seq:04d}",
                roster_id=roster.roster_id,
                version_label=version.version_label,
                reason="OVERTIME",
                target_line_ids=list(ids),
                proposed_staff_ref=proposed_staff_ref,
                estimated_overtime_cost_usd=cost,
                basis_citation_refs=[proposed_citation_id],
                status="OPEN",
            )
            state.exceptions[new_exception.exception_id] = new_exception
        withdrawn: Optional[RosterException] = None
        for line in targets:
            line.previous_citation_id = line.citation_id
            line.citation_id = None
            line.staff_ref = None
            line.assignment_state = "VACANT"
            line.vacancy_reason = vacancy_reason
            if proposal:
                line.proposed_staff_ref = proposed_staff_ref
                line.exception_id = new_exception.exception_id
            elif line.exception_id:
                existing = state.exceptions.get(line.exception_id)
                if existing is not None:
                    existing.status = "WITHDRAWN"
                    withdrawn = existing
        updated = [
            {
                "line_id": line.line_id,
                "staff_ref": line.staff_ref,
                "assignment_state": line.assignment_state,
                "vacancy_reason": line.vacancy_reason,
                "proposed_staff_ref": line.proposed_staff_ref,
                "exception_id": line.exception_id,
            }
            for line in targets
        ]
        record = new_exception or withdrawn
        return {
            "roster_id": roster.roster_id,
            "version_label": version.version_label,
            "updated_lines": updated,
            "exception": _exception_public(record) if record is not None else None,
        }

    @tool
    def create_roster_version(
        self, roster_id: str, parent_version_label: str, change_summary: str
    ) -> dict:
        """Create the next numbered DRAFT from the current draft or the latest published version.

        The parent must be the open draft, or the latest published version when no draft is open; a
        stale parent is refused without any write. Lines are copied forward under the same line ids,
        exceptions are copied with new ids and status OPEN with no approval standing, and the parent
        draft is marked SUPERSEDED.

        Args:
            roster_id: Roster identity; AD-2026.
            parent_version_label: Current draft label, or the latest published label when no draft is open.
            change_summary: Short description of the correction or replacement carried into this version.

        Returns:
            The new draft header (version_label, version_no, state, parent, created_at), the roster's
            current_draft_version_label plus line_count and exception_count for the new draft.
        """
        return self._apply(self._create_roster_version, roster_id, parent_version_label, change_summary)

    def _create_roster_version(
        self, state: RosterGridState, roster_id: str, parent_version_label: str, change_summary: str
    ) -> dict:
        roster = _require_roster(state, roster_id)
        parent = _require_version(state, parent_version_label)
        current_draft = roster.current_draft_version_label
        if current_draft is not None:
            valid = parent.version_label == current_draft
        else:
            valid = (
                parent.version_label == roster.latest_published_version_label
                and parent.state in ("PUBLISHED", "SUBMITTED", "FINAL")
            )
        if not valid:
            expected = current_draft or roster.latest_published_version_label or "none"
            raise _Refusal(
                "STALE_PARENT_VERSION",
                f"parent_version_label {parent.version_label!r} is not the current editable parent "
                f"({expected!r}); re-read the roster for the current draft or latest published version.",
                "parent_version_label",
            )
        summary = _require_text(change_summary, "change_summary")
        next_no = roster.version_counter + 1
        while f"AD-2026-v{next_no}" in state.versions:
            next_no += 1
        roster.version_counter = next_no
        label = f"AD-2026-v{next_no}"
        version = RosterVersion(
            roster_id=roster.roster_id,
            version_label=label,
            version_no=next_no,
            state="DRAFT",
            parent_version_label=parent.version_label,
            created_at=state.current_time,
            change_summary=summary,
        )
        state.versions[label] = version
        for line in _lines_of(state, parent.version_label):
            copy = line.model_copy(deep=True)
            copy.version_label = label
            copy.line_key = _line_key(label, line.line_id)
            state.lines[copy.line_key] = copy
        remap: Dict[str, str] = {}
        parent_exceptions = sorted(
            [record for record in state.exceptions.values() if record.version_label == parent.version_label],
            key=lambda item: item.exception_id,
        )
        for record in parent_exceptions:
            seq = state.exception_seq + 1
            while f"EXC-{seq:04d}" in state.exceptions:
                seq += 1
            state.exception_seq = seq
            copy = record.model_copy(deep=True)
            copy.exception_id = f"EXC-{seq:04d}"
            copy.version_label = label
            copy.status = "OPEN"
            copy.approval_ref = None
            copy.carried_from_exception_id = record.exception_id
            copy.supporting_correspondence_refs = []
            state.exceptions[copy.exception_id] = copy
            remap[record.exception_id] = copy.exception_id
        for line in _lines_of(state, label):
            if line.exception_id and line.exception_id in remap:
                line.exception_id = remap[line.exception_id]
        if parent.state == "DRAFT":
            parent.state = "SUPERSEDED"
            parent.superseded_by_version_label = label
        roster.current_draft_version_label = label
        return {
            "roster_id": roster.roster_id,
            "version_label": label,
            "version_no": next_no,
            "state": "DRAFT",
            "parent_version_label": parent.version_label,
            "superseded_by_version_label": None,
            "created_at": version.created_at,
            "current_draft_version_label": label,
            "line_count": len(_lines_of(state, label)),
            "exception_count": len(
                [record for record in state.exceptions.values() if record.version_label == label]
            ),
        }

    @tool
    def publish_roster_version(self, roster_id: str, version_label: str) -> dict:
        """Freeze the current draft as the next immutable PUBLISHED roster version.

        Every ASSIGNED line must already carry an exact StaffAtlas staff reference (a line whose only
        binding is a display name blocks publication) and a slot may carry at most one ASSIGNED line.
        Vacant lines are allowed. Interim publication is not deadline-bound. The previous published or
        submitted version is marked SUPERSEDED.

        Args:
            roster_id: Roster identity; AD-2026.
            version_label: Current draft label from get_roster, e.g. AD-2026-v4.

        Returns:
            The published version header with state PUBLISHED, published_at, the roster's
            latest_published_version_label, the superseded label and the cleared draft pointer.
        """
        return self._apply(self._publish_roster_version, roster_id, version_label)

    def _publish_roster_version(self, state: RosterGridState, roster_id: str, version_label: str) -> dict:
        roster = _require_roster(state, roster_id)
        version = _require_version(state, version_label)
        if version.state != "DRAFT" or roster.current_draft_version_label != version.version_label:
            raise _Refusal(
                "VERSION_NOT_DRAFT",
                f"version {version.version_label} is {version.state}; only the current draft can be published.",
                "version_label",
            )
        lines = _lines_of(state, version.version_label)
        unresolved = [
            line.line_id for line in lines if line.assignment_state == "ASSIGNED" and not line.staff_ref
        ]
        if unresolved:
            raise _Refusal(
                "UNRESOLVED_NAME_ONLY_LINE",
                f"An ASSIGNED line has no exact staff_ref and cannot be published: {', '.join(unresolved)}. "
                f"Bind each to an exact StaffAtlas reference or vacate it.",
                "version_label",
            )
        duplicates = _duplicate_assigned_slots(lines)
        if duplicates:
            key = duplicates[0]
            raise _Refusal(
                "DUPLICATE_ASSIGNED_SLOT",
                f"Slot {key[0]} {key[1]} {key[2]} {key[3]} carries more than one ASSIGNED line.",
                "version_label",
            )
        previous_label = roster.latest_published_version_label
        superseded_label: Optional[str] = None
        version.state = "PUBLISHED"
        version.published_at = state.current_time
        roster.latest_published_version_label = version.version_label
        roster.current_draft_version_label = None
        if previous_label and previous_label != version.version_label:
            previous = state.versions.get(previous_label)
            if previous is not None and previous.state in ("PUBLISHED", "SUBMITTED"):
                previous.state = "SUPERSEDED"
                previous.superseded_by_version_label = version.version_label
                superseded_label = previous.version_label
        return {
            "roster_id": roster.roster_id,
            "version_label": version.version_label,
            "state": version.state,
            "published_at": version.published_at,
            "latest_published_version_label": roster.latest_published_version_label,
            "superseded_version_label": superseded_label,
            "current_draft_version_label": roster.current_draft_version_label,
        }

    @tool
    def record_correspondence(
        self,
        roster_id: str,
        target_version_label: str,
        notice_ref: str,
        notice_kind: Literal["ASSIGNMENT", "LATE_CHANGE", "FINAL_ASSIGNMENT", "ESCALATION"],
        notice_roster_version_label: str,
        staff_ref: Optional[str],
        line_ids: List[str],
        sent_at: str,
        delivery_status: Literal["PENDING", "DELIVERED", "FAILED"],
        delivered_at: Optional[str] = None,
        response_value: Optional[Literal["ACCEPTED", "DECLINED"]] = None,
        responded_at: Optional[str] = None,
        overtime_acknowledged: Optional[bool] = None,
    ) -> dict:
        """Mirror one CrewMail notice, its delivery receipt and the staff member's response.

        The target version is the RosterGrid case the notice supports (usually a candidate draft) and
        notice_roster_version_label is the published version CrewMail cited; the cited version may not
        be newer than the target. An ACCEPTED or DECLINED response requires a DELIVERED receipt, a
        DELIVERED receipt requires delivered_at at or after sent_at, and no timestamp may follow the
        roster's current time. Mirrors are append-only and are the only evidence RosterGrid accepts
        for acceptance, decline or outstanding communication.

        Args:
            roster_id: Roster identity; AD-2026.
            target_version_label: Version whose case this notice supports, e.g. AD-2026-v5.
            notice_ref: CrewMail notice identity, unique within the roster, e.g. CM-AD2026-0007.
            notice_kind: ASSIGNMENT, LATE_CHANGE, FINAL_ASSIGNMENT or ESCALATION.
            notice_roster_version_label: Published version the notice cited, e.g. AD-2026-v4.
            staff_ref: Exact staff reference addressed, or null only for an unaddressed escalation.
            line_ids: Line ids cited by the notice, as they appear in the cited version.
            sent_at: Instant CrewMail reports sending the notice, RFC 3339 with offset.
            delivery_status: PENDING, DELIVERED or FAILED.
            delivered_at: Delivery instant; required when delivery_status is DELIVERED.
            response_value: ACCEPTED or DECLINED once the staff member answers, else null.
            responded_at: Response instant; required whenever response_value is set.
            overtime_acknowledged: true/false for an ACCEPTED response, otherwise null.

        Returns:
            The stored mirror with notice_ref, both version labels, staff_ref, line_ids, sent_at,
            delivery status and instant, response value and instant, overtime acknowledgement,
            and recorded_at.
        """
        return self._apply(
            self._record_correspondence,
            roster_id,
            target_version_label,
            notice_ref,
            notice_kind,
            notice_roster_version_label,
            staff_ref,
            line_ids,
            sent_at,
            delivery_status,
            delivered_at,
            response_value,
            responded_at,
            overtime_acknowledged,
        )

    def _record_correspondence(
        self,
        state: RosterGridState,
        roster_id: str,
        target_version_label: str,
        notice_ref: str,
        notice_kind: str,
        notice_roster_version_label: str,
        staff_ref: Optional[str],
        line_ids: List[str],
        sent_at: str,
        delivery_status: str,
        delivered_at: Optional[str],
        response_value: Optional[str],
        responded_at: Optional[str],
        overtime_acknowledged: Optional[bool],
    ) -> dict:
        roster = _require_roster(state, roster_id)
        target = _require_version(state, target_version_label)
        cited = _require_version(state, notice_roster_version_label)
        notice_ref = _require_text(notice_ref, "notice_ref", "INVALID_NOTICE_REF")
        if notice_ref in state.correspondence:
            raise _Refusal(
                "NOTICE_ALREADY_RECORDED",
                f"notice_ref {notice_ref!r} is already mirrored; notice evidence is append-only.",
                "notice_ref",
            )
        if notice_kind not in ("ASSIGNMENT", "LATE_CHANGE", "FINAL_ASSIGNMENT", "ESCALATION"):
            raise _Refusal(
                "INVALID_NOTICE_KIND",
                "notice_kind must be ASSIGNMENT, LATE_CHANGE, FINAL_ASSIGNMENT or ESCALATION.",
                "notice_kind",
            )
        if cited.published_at is None:
            raise _Refusal(
                "NOTICE_VERSION_NOT_PUBLISHED",
                f"version {cited.version_label} was never published, so no notice can cite it.",
                "notice_roster_version_label",
            )
        if cited.version_no > target.version_no:
            raise _Refusal(
                "NOTICE_VERSION_MISMATCH",
                f"notice version {cited.version_label} is newer than target version {target.version_label}.",
                "notice_roster_version_label",
            )
        if staff_ref is not None:
            staff_ref = _require_staff_ref(staff_ref)
        elif notice_kind != "ESCALATION":
            raise _Refusal(
                "INVALID_STAFF_REFERENCE",
                f"A {notice_kind} notice must address one exact staff reference.",
                "staff_ref",
            )
        if not isinstance(line_ids, list):
            raise _Refusal("INVALID_LINE_IDS", "line_ids must be a list of line ids.", "line_ids")
        cited_lines = _lines_of(state, cited.version_label)
        cited_by_id = {line.line_id: line for line in cited_lines}
        cleaned_ids: List[str] = []
        for line_id in line_ids:
            if not isinstance(line_id, str) or not line_id.strip():
                raise _Refusal("INVALID_LINE_IDS", "every line_ids entry must be a non-empty string.", "line_ids")
            if line_id in cleaned_ids:
                raise _Refusal("INVALID_LINE_IDS", f"line id {line_id!r} appears more than once.", "line_ids")
            if line_id not in cited_by_id:
                raise _Refusal(
                    "NOTICE_VERSION_MISMATCH",
                    f"line {line_id!r} is not part of notice version {cited.version_label}.",
                    "notice_roster_version_label",
                )
            cleaned_ids.append(line_id)
        if notice_kind != "ESCALATION" and not cleaned_ids:
            raise _Refusal(
                "INVALID_LINE_IDS",
                f"A {notice_kind} notice must cite at least one line of {cited.version_label}.",
                "line_ids",
            )
        if notice_kind == "ASSIGNMENT":
            match = any(
                cited_by_id[line_id].staff_ref == staff_ref
                or cited_by_id[line_id].proposed_staff_ref == staff_ref
                for line_id in cleaned_ids
            )
            if not match:
                raise _Refusal(
                    "NOTICE_VERSION_MISMATCH",
                    f"The cited line or staff reference does not belong to the notice roster version "
                    f"{cited.version_label}: {staff_ref} is neither assigned to nor proposed for "
                    f"{', '.join(cleaned_ids)}.",
                    "notice_roster_version_label",
                )
        elif notice_kind == "FINAL_ASSIGNMENT":
            if target.state != "FINAL":
                raise _Refusal(
                    "NOTICE_VERSION_MISMATCH",
                    f"A FINAL_ASSIGNMENT notice requires the target version {target.version_label} to be "
                    f"FINAL; it is {target.state}.",
                    "target_version_label",
                )
            match = any(
                _line_of(state, target.version_label, line_id) is not None
                and _line_of(state, target.version_label, line_id).staff_ref == staff_ref
                for line_id in cleaned_ids
            )
            if not match:
                raise _Refusal(
                    "NOTICE_VERSION_MISMATCH",
                    f"The final assignment notice must cite a line assigned to {staff_ref} in "
                    f"{target.version_label}.",
                    "target_version_label",
                )
        elif notice_kind == "LATE_CHANGE":
            cited_refs = {line.staff_ref for line in cited_lines} | {
                line.proposed_staff_ref for line in cited_lines
            }
            documented = any(citation.staff_ref == staff_ref for citation in state.citations.values())
            if staff_ref not in cited_refs and not documented:
                raise _Refusal(
                    "NOTICE_VERSION_MISMATCH",
                    f"{staff_ref} is neither carried by nor cited in version {cited.version_label}; record "
                    f"the StaffAtlas citation before mirroring a late-change notice.",
                    "staff_ref",
                )
        sent_moment = _parse_instant(sent_at, "sent_at")
        now_moment = _parse_instant(state.current_time, "current_time")
        published_moment = _parse_instant(cited.published_at, "published_at")
        if sent_moment < published_moment:
            raise _Refusal(
                "INVALID_TIMESTAMP",
                f"sent_at {sent_at} precedes the publication of {cited.version_label} at {cited.published_at}.",
                "sent_at",
            )
        if sent_moment > now_moment:
            raise _Refusal(
                "FUTURE_TIMESTAMP",
                f"sent_at {sent_at} is later than the roster current time {state.current_time}.",
                "sent_at",
            )
        if notice_kind == "FINAL_ASSIGNMENT":
            finalized_moment = _parse_instant(target.finalized_at, "finalized_at")
            if sent_moment < finalized_moment:
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"sent_at {sent_at} precedes the finalization of {target.version_label} at "
                    f"{target.finalized_at}.",
                    "sent_at",
                )
        if delivery_status not in ("PENDING", "DELIVERED", "FAILED"):
            raise _Refusal(
                "INVALID_DELIVERY", "delivery_status must be PENDING, DELIVERED or FAILED.", "delivery_status"
            )
        delivered_moment: Optional[datetime] = None
        if delivery_status == "DELIVERED":
            if delivered_at is None:
                raise _Refusal(
                    "INVALID_DELIVERY",
                    "delivered_at is required when delivery_status is DELIVERED.",
                    "delivered_at",
                )
            delivered_moment = _parse_instant(delivered_at, "delivered_at")
            if delivered_moment < sent_moment:
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"delivered_at {delivered_at} precedes sent_at {sent_at}.",
                    "delivered_at",
                )
            if delivered_moment > now_moment:
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"delivered_at {delivered_at} is later than the roster current time {state.current_time}.",
                    "delivered_at",
                )
        else:
            if delivered_at is not None:
                raise _Refusal(
                    "INVALID_DELIVERY",
                    f"delivered_at must be null while delivery_status is {delivery_status}.",
                    "delivered_at",
                )
            if response_value is not None or responded_at is not None or overtime_acknowledged is not None:
                raise _Refusal(
                    "INVALID_DELIVERY",
                    f"A {delivery_status} notice cannot carry a response or overtime acknowledgement.",
                    "response_value",
                )
        if response_value is not None:
            if response_value not in ("ACCEPTED", "DECLINED"):
                raise _Refusal(
                    "INVALID_RESPONSE", "response_value must be ACCEPTED, DECLINED or null.", "response_value"
                )
            if delivery_status != "DELIVERED" or delivered_moment is None:
                raise _Refusal(
                    "INVALID_RESPONSE",
                    "An ACCEPTED or DECLINED response requires a DELIVERED receipt for the same notice.",
                    "response_value",
                )
            if responded_at is None:
                raise _Refusal(
                    "INVALID_RESPONSE", "responded_at is required when response_value is set.", "responded_at"
                )
            responded_moment = _parse_instant(responded_at, "responded_at")
            if responded_moment < delivered_moment:
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"responded_at {responded_at} precedes delivered_at {delivered_at}.",
                    "responded_at",
                )
            if responded_moment > now_moment:
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"responded_at {responded_at} is later than the roster current time {state.current_time}.",
                    "responded_at",
                )
            if response_value == "DECLINED" and overtime_acknowledged is not None:
                raise _Refusal(
                    "INVALID_RESPONSE",
                    "A DECLINED response must leave overtime_acknowledged null.",
                    "overtime_acknowledged",
                )
            if response_value == "ACCEPTED" and not isinstance(overtime_acknowledged, bool):
                raise _Refusal(
                    "INVALID_RESPONSE",
                    "An ACCEPTED response must state overtime_acknowledged as true or false.",
                    "overtime_acknowledged",
                )
        elif responded_at is not None or overtime_acknowledged is not None:
            raise _Refusal(
                "INVALID_RESPONSE",
                "responded_at and overtime_acknowledged must be null until response_value is set.",
                "response_value",
            )
        mirror = CorrespondenceMirror(
            notice_ref=notice_ref,
            roster_id=roster.roster_id,
            target_version_label=target.version_label,
            notice_roster_version_label=cited.version_label,
            notice_kind=notice_kind,
            staff_ref=staff_ref,
            line_ids=cleaned_ids,
            sent_at=sent_at,
            delivery_status=delivery_status,
            delivered_at=delivered_at,
            response_value=response_value,
            responded_at=responded_at,
            overtime_acknowledged=overtime_acknowledged,
            recorded_at=state.current_time,
        )
        state.correspondence[notice_ref] = mirror
        if staff_ref:
            for exception in state.exceptions.values():
                if exception.version_label != target.version_label:
                    continue
                if exception.proposed_staff_ref != staff_ref:
                    continue
                if notice_ref not in exception.supporting_correspondence_refs:
                    exception.supporting_correspondence_refs.append(notice_ref)
        return _correspondence_public(mirror)

    @tool
    def submit_roster_version(
        self,
        roster_id: str,
        version_label: str,
        reason: Literal["OVERTIME", "CERT_EXPIRY", "NAMESAKE_CORRECTION"],
        exception_ids: List[str],
    ) -> dict:
        """Submit the latest published roster version and its OVERTIME exceptions to ApprovalGate.

        The version must be the latest PUBLISHED version with no newer draft open and must not already
        be submitted. Every cited exception must be READY on that version, cover only lines assigned to
        its proposed reference, cite stored StaffAtlas citations, and be supported by a DELIVERED,
        ACCEPTED CrewMail assignment notice with overtime acknowledged for the same candidate version.
        ApprovalGate records the decision separately; this call only carries the candidate.

        Args:
            roster_id: Roster identity; AD-2026.
            version_label: Latest published version label from get_roster, e.g. AD-2026-v5.
            reason: Approval reason for this scope; must be OVERTIME.
            exception_ids: Exception ids from get_roster_version that carry the overtime case.

        Returns:
            The submitted version header with state SUBMITTED, submitted_at, the generated
            approval_submission_ref, the submission reason and the submitted exception summaries.
        """
        return self._apply(self._submit_roster_version, roster_id, version_label, reason, exception_ids)

    def _submit_roster_version(
        self, state: RosterGridState, roster_id: str, version_label: str, reason: str, exception_ids: List[str]
    ) -> dict:
        roster = _require_roster(state, roster_id)
        version = _require_version(state, version_label)
        if version.state == "SUBMITTED":
            raise _Refusal(
                "ALREADY_SUBMITTED",
                f"version {version.version_label} is already submitted as {version.approval_submission_ref}.",
                "version_label",
            )
        if version.state != "PUBLISHED":
            raise _Refusal(
                "VERSION_NOT_SUBMITTED",
                f"version {version.version_label} is {version.state}; only the latest PUBLISHED version can "
                f"be submitted.",
                "version_label",
            )
        if roster.latest_published_version_label != version.version_label:
            raise _Refusal(
                "STALE_VERSION",
                f"version {version.version_label} is not the latest published version "
                f"({roster.latest_published_version_label!r}).",
                "version_label",
            )
        if roster.current_draft_version_label is not None:
            raise _Refusal(
                "STALE_VERSION",
                f"draft {roster.current_draft_version_label} supersedes {version.version_label}; publish it "
                f"and submit that version instead.",
                "version_label",
            )
        if reason != "OVERTIME":
            raise _Refusal(
                "REASON_MISMATCH", "reason must be OVERTIME for this roster's exception submission.", "reason"
            )
        if not isinstance(exception_ids, list) or not exception_ids:
            raise _Refusal(
                "INVALID_EXCEPTION_IDS", "exception_ids must be a non-empty list of exception ids.", "exception_ids"
            )
        cleaned: List[str] = []
        for exception_id in exception_ids:
            if not isinstance(exception_id, str) or not exception_id.strip():
                raise _Refusal(
                    "INVALID_EXCEPTION_IDS", "every exception_ids entry must be a non-empty string.", "exception_ids"
                )
            if exception_id in cleaned:
                raise _Refusal(
                    "INVALID_EXCEPTION_IDS", f"exception id {exception_id!r} appears more than once.", "exception_ids"
                )
            cleaned.append(exception_id)
        submitted: List[RosterException] = []
        for exception_id in cleaned:
            exception = state.exceptions.get(exception_id)
            if exception is None or exception.version_label != version.version_label:
                raise _Refusal(
                    "EXCEPTION_NOT_FOUND",
                    f"exception {exception_id!r} is not part of version {version.version_label}.",
                    "exception_ids",
                )
            if exception.reason != reason:
                raise _Refusal(
                    "REASON_MISMATCH",
                    f"exception {exception.exception_id} has reason {exception.reason!r}, not {reason!r}.",
                    "reason",
                )
            if exception.status != "READY":
                raise _Refusal(
                    "EXCEPTION_NOT_READY",
                    f"exception {exception.exception_id} is {exception.status}; bind the accepted replacement "
                    f"so it becomes READY before submitting.",
                    "exception_ids",
                )
            if not exception.proposed_staff_ref:
                raise _Refusal(
                    "EXCEPTION_NOT_READY",
                    f"exception {exception.exception_id} names no proposed replacement.",
                    "exception_ids",
                )
            for citation_id in exception.basis_citation_refs:
                if citation_id not in state.citations:
                    raise _Refusal(
                        "CITATION_NOT_FOUND",
                        f"exception {exception.exception_id} cites missing StaffAtlas citation {citation_id!r}.",
                        "exception_ids",
                    )
            for line_id in exception.target_line_ids:
                line = _line_of(state, version.version_label, line_id)
                if line is None or line.assignment_state != "ASSIGNED" or line.staff_ref != exception.proposed_staff_ref:
                    raise _Refusal(
                        "EXCEPTION_NOT_READY",
                        f"exception {exception.exception_id} target line {line_id} is not assigned to "
                        f"{exception.proposed_staff_ref}.",
                        "exception_ids",
                    )
            if _accepted_assignment_notice(state, version.version_label, exception.proposed_staff_ref) is None:
                raise _Refusal(
                    "ACCEPTANCE_REQUIRED",
                    f"The proposed replacement lacks a DELIVERED, ACCEPTED assignment notice with overtime "
                    f"acknowledged on version {version.version_label}.",
                    "exception_ids",
                )
            submitted.append(exception)
        state.submission_seq += 1
        reference = f"SUB-{version.version_label}-{state.submission_seq:03d}"
        version.state = "SUBMITTED"
        version.submitted_at = state.current_time
        version.submission_reason = reason
        version.approval_submission_ref = reference
        return {
            "roster_id": roster.roster_id,
            "version_label": version.version_label,
            "state": version.state,
            "submitted_at": version.submitted_at,
            "approval_submission_ref": reference,
            "submission_reason": version.submission_reason,
            "exceptions": [
                {
                    "exception_id": item.exception_id,
                    "reason": item.reason,
                    "status": item.status,
                    "target_line_ids": list(item.target_line_ids),
                    "proposed_staff_ref": item.proposed_staff_ref,
                }
                for item in submitted
            ],
        }

    @tool
    def record_approval(
        self,
        roster_id: str,
        version_label: str,
        approval_ref: str,
        reason: Literal["OVERTIME", "CERT_EXPIRY", "NAMESAKE_CORRECTION"],
        decision: Literal["APPROVED", "REFUSED"],
        decided_at: str,
        checked_citation_refs: List[str],
    ) -> dict:
        """Mirror ApprovalGate's decision for one exact submitted roster version.

        The version must be the latest SUBMITTED version with no newer draft open, the reason must equal
        that version's submission reason, and the decision must be dated at or after the submission and
        no later than the roster current time. checked_citation_refs must name stored StaffAtlas
        citations and include every basis citation of the version's submitted exceptions. RosterGrid
        records the standing; it never edits the roster in response to a decision.

        Args:
            roster_id: Roster identity; AD-2026.
            version_label: Exact submitted version label named by the decision, e.g. AD-2026-v5.
            approval_ref: ApprovalGate decision identity, unique within the roster.
            reason: Approval reason; must match the submission, OVERTIME in this scope.
            decision: APPROVED or REFUSED.
            decided_at: Decision instant, RFC 3339 with offset, not in the future.
            checked_citation_refs: Citation ids the program director checked, including the exception basis.

        Returns:
            The stored standing with approval_ref, version_label, reason, decision, decided_at,
            checked_citation_refs, recorded_at and the resulting exception status.
        """
        return self._apply(
            self._record_approval,
            roster_id,
            version_label,
            approval_ref,
            reason,
            decision,
            decided_at,
            checked_citation_refs,
        )

    def _record_approval(
        self,
        state: RosterGridState,
        roster_id: str,
        version_label: str,
        approval_ref: str,
        reason: str,
        decision: str,
        decided_at: str,
        checked_citation_refs: List[str],
    ) -> dict:
        roster = _require_roster(state, roster_id)
        version = _require_version(state, version_label)
        approval_ref = _require_text(approval_ref, "approval_ref", "INVALID_APPROVAL_REF")
        if approval_ref in state.approvals:
            raise _Refusal(
                "DUPLICATE_APPROVAL_REF",
                f"approval_ref {approval_ref!r} is already mirrored; standings are append-only.",
                "approval_ref",
            )
        if version.state != "SUBMITTED" or roster.latest_published_version_label != version.version_label:
            raise _Refusal(
                "VERSION_NOT_SUBMITTED",
                f"version {version.version_label} is not the latest submitted version; standing cannot attach "
                f"to it.",
                "version_label",
            )
        if roster.current_draft_version_label is not None:
            raise _Refusal(
                "VERSION_NOT_SUBMITTED",
                f"draft {roster.current_draft_version_label} has superseded the submitted version, so its "
                f"standing is void; resubmit the newer candidate.",
                "version_label",
            )
        if reason != version.submission_reason:
            raise _Refusal(
                "REASON_MISMATCH",
                f"reason {reason!r} does not match the submission reason {version.submission_reason!r} of "
                f"{version.version_label}.",
                "reason",
            )
        if decision not in ("APPROVED", "REFUSED"):
            raise _Refusal("INVALID_DECISION", "decision must be APPROVED or REFUSED.", "decision")
        decided_moment = _parse_instant(decided_at, "decided_at")
        submitted_moment = _parse_instant(version.submitted_at, "submitted_at")
        now_moment = _parse_instant(state.current_time, "current_time")
        if decided_moment < submitted_moment:
            raise _Refusal(
                "INVALID_TIMESTAMP",
                f"decided_at {decided_at} precedes the submission of {version.version_label} at "
                f"{version.submitted_at}.",
                "decided_at",
            )
        if decided_moment > now_moment:
            raise _Refusal(
                "FUTURE_TIMESTAMP",
                f"decided_at {decided_at} is later than the roster current time {state.current_time}.",
                "decided_at",
            )
        if not isinstance(checked_citation_refs, list) or not checked_citation_refs:
            raise _Refusal(
                "APPROVAL_CITATIONS_REQUIRED",
                "checked_citation_refs must list the StaffAtlas citations the director checked.",
                "checked_citation_refs",
            )
        cleaned: List[str] = []
        for citation_id in checked_citation_refs:
            if not isinstance(citation_id, str) or not citation_id.strip():
                raise _Refusal(
                    "INVALID_CITATION_REFERENCE",
                    "every checked_citation_refs entry must be a non-empty citation id.",
                    "checked_citation_refs",
                )
            if citation_id in cleaned:
                raise _Refusal(
                    "INVALID_CITATION_REFERENCE",
                    f"citation id {citation_id!r} appears more than once.",
                    "checked_citation_refs",
                )
            if citation_id not in state.citations:
                raise _Refusal(
                    "CITATION_NOT_FOUND",
                    f"checked citation {citation_id!r} is not a stored StaffAtlas citation.",
                    "checked_citation_refs",
                )
            cleaned.append(citation_id)
        scoped = [
            record
            for record in sorted(state.exceptions.values(), key=lambda item: item.exception_id)
            if record.version_label == version.version_label and record.reason == version.submission_reason
        ]
        for record in scoped:
            for citation_id in record.basis_citation_refs:
                if citation_id not in cleaned:
                    raise _Refusal(
                        "APPROVAL_CITATIONS_REQUIRED",
                        f"checked_citation_refs must include {citation_id!r}, the basis citation of exception "
                        f"{record.exception_id}.",
                        "checked_citation_refs",
                    )
        mirror = ApprovalMirror(
            approval_ref=approval_ref,
            roster_id=roster.roster_id,
            version_label=version.version_label,
            reason=reason,
            decision=decision,
            decided_at=decided_at,
            decided_by_role="program director",
            checked_citation_refs=cleaned,
            recorded_at=state.current_time,
        )
        state.approvals[approval_ref] = mirror
        exception_status: Optional[str] = None
        for record in scoped:
            if record.status in ("OPEN", "READY"):
                record.status = "APPROVED" if decision == "APPROVED" else "REFUSED"
                record.approval_ref = approval_ref
                exception_status = record.status
        payload = _approval_public(mirror)
        payload["exception_status"] = exception_status
        return payload

    @tool
    def finalize_roster_version(self, roster_id: str, version_label: str) -> dict:
        """Publish the exact approved version as the final duty roster before the session deadline.

        The version must be the latest SUBMITTED version carrying an APPROVED standing that names it and
        its submission reason, every exception on it must be APPROVED, every ASSIGNED line must carry an
        exact StaffAtlas staff reference, no slot may carry two ASSIGNED lines, and the current time must
        be strictly before 2026-10-12T07:00:00-07:00. Sets the final version pointer on the roster.

        Args:
            roster_id: Roster identity; AD-2026.
            version_label: Approved submitted version label, e.g. AD-2026-v5.

        Returns:
            The final version header with state FINAL, finalized_at, the roster's final_version_label,
            the standing approval (approval_ref, decision, reason) and the 16 October NIGHT HEALTH line.
        """
        return self._apply(self._finalize_roster_version, roster_id, version_label)

    def _finalize_roster_version(self, state: RosterGridState, roster_id: str, version_label: str) -> dict:
        roster = _require_roster(state, roster_id)
        version = _require_version(state, version_label)
        if version.state != "SUBMITTED":
            raise _Refusal(
                "VERSION_NOT_SUBMITTED",
                f"version {version.version_label} is {version.state}; only a submitted version can be finalized.",
                "version_label",
            )
        if roster.latest_published_version_label != version.version_label:
            raise _Refusal(
                "STALE_VERSION",
                f"version {version.version_label} is not the latest submitted version.",
                "version_label",
            )
        standings = [
            mirror
            for mirror in state.approvals.values()
            if mirror.version_label == version.version_label
            and mirror.decision == "APPROVED"
            and mirror.reason == version.submission_reason
        ]
        if not standings:
            raise _Refusal(
                "APPROVAL_REQUIRED",
                f"No APPROVED standing names this exact version {version.version_label}; record the "
                f"ApprovalGate decision first.",
                "version_label",
            )
        scoped = [
            record for record in state.exceptions.values() if record.version_label == version.version_label
        ]
        refused = [record.exception_id for record in scoped if record.status == "REFUSED"]
        if refused:
            raise _Refusal(
                "APPROVAL_REFUSED",
                f"exception {', '.join(sorted(refused))} was refused; use the vacancy path instead.",
                "version_label",
            )
        not_approved = [record.exception_id for record in scoped if record.status != "APPROVED"]
        if not_approved:
            raise _Refusal(
                "EXCEPTION_NOT_READY",
                f"exception {', '.join(sorted(not_approved))} is not APPROVED on {version.version_label}.",
                "version_label",
            )
        lines = _lines_of(state, version.version_label)
        unresolved = [
            line.line_id for line in lines if line.assignment_state == "ASSIGNED" and not line.staff_ref
        ]
        if unresolved:
            raise _Refusal(
                "UNRESOLVED_NAME_ONLY_LINE",
                f"ASSIGNED lines without an exact staff_ref cannot be finalized: {', '.join(unresolved)}.",
                "version_label",
            )
        duplicates = _duplicate_assigned_slots(lines)
        if duplicates:
            key = duplicates[0]
            raise _Refusal(
                "DUPLICATE_ASSIGNED_SLOT",
                f"Slot {key[0]} {key[1]} {key[2]} {key[3]} carries more than one ASSIGNED line.",
                "version_label",
            )
        if not _before_deadline(state):
            raise _Refusal(
                "DEADLINE_PASSED",
                f"Final publication must complete strictly before {FINAL_DEADLINE}; the roster current time "
                f"is {state.current_time}.",
                "version_label",
            )
        version.state = "FINAL"
        version.finalized_at = state.current_time
        roster.final_version_label = version.version_label
        standing = sorted(
            standings, key=lambda item: (_parse_instant(item.decided_at, "decided_at"), item.approval_ref)
        )[-1]
        critical = _line_of(state, version.version_label, CRITICAL_LINE_ID)
        return {
            "roster_id": roster.roster_id,
            "version_label": version.version_label,
            "state": version.state,
            "finalized_at": version.finalized_at,
            "final_version_label": roster.final_version_label,
            "approval": {
                "approval_ref": standing.approval_ref,
                "decision": standing.decision,
                "reason": standing.reason,
            },
            "line_2026_10_16_night_health": {
                "line_id": CRITICAL_LINE_ID,
                "staff_ref": critical.staff_ref if critical else None,
                "assignment_state": critical.assignment_state if critical else None,
            },
        }

    @tool
    def finalize_vacancy_version(self, roster_id: str, version_label: str) -> dict:
        """Finalize the alternate outcome in which the 16 October NIGHT HEALTH line stays open.

        Use this when the proposed replacement declined or ApprovalGate refused the OVERTIME
        exception. The version must be the latest PUBLISHED or SUBMITTED version, the 16 October NIGHT
        HEALTH line must still be VACANT, other ASSIGNED lines must carry exact staff references, and
        the current time must be strictly before the 2026-10-12T07:00:00-07:00 deadline. A refusal on the
        critical line's exception (or on a carried ancestor exception) or a DECLINED CrewMail
        replacement response is required; the linked exception becomes WITHDRAWN.

        Args:
            roster_id: Roster identity; AD-2026.
            version_label: Latest published or submitted vacancy-path version label.

        Returns:
            The final version header with state FINAL, finalized_at, the roster's final_version_label,
            a null approval and the open 16 October NIGHT HEALTH line with its withdrawn exception.
        """
        return self._apply(self._finalize_vacancy_version, roster_id, version_label)

    def _finalize_vacancy_version(self, state: RosterGridState, roster_id: str, version_label: str) -> dict:
        roster = _require_roster(state, roster_id)
        version = _require_version(state, version_label)
        if version.state not in ("PUBLISHED", "SUBMITTED"):
            raise _Refusal(
                "VERSION_NOT_SUBMITTED",
                f"version {version.version_label} is {version.state}; the vacancy path finalizes the latest "
                f"published or submitted version.",
                "version_label",
            )
        if roster.latest_published_version_label != version.version_label:
            raise _Refusal(
                "STALE_VERSION",
                f"version {version.version_label} is not the latest version; a later version exists.",
                "version_label",
            )
        if roster.current_draft_version_label is not None:
            raise _Refusal(
                "STALE_VERSION",
                f"draft {roster.current_draft_version_label} is newer than {version.version_label}; publish "
                f"it and finalize that version instead.",
                "version_label",
            )
        critical = _line_of(state, version.version_label, CRITICAL_LINE_ID)
        if critical is None:
            raise _Refusal(
                "CRITICAL_LINE_NOT_FOUND",
                f"version {version.version_label} carries no line {CRITICAL_LINE_ID}.",
                "version_label",
            )
        if critical.assignment_state != "VACANT":
            raise _Refusal(
                "CRITICAL_LINE_ASSIGNED",
                f"line {CRITICAL_LINE_ID} is ASSIGNED to {critical.staff_ref}; the vacancy path requires it to "
                f"remain VACANT.",
                "version_label",
            )
        lines = _lines_of(state, version.version_label)
        unresolved = [
            line.line_id for line in lines if line.assignment_state == "ASSIGNED" and not line.staff_ref
        ]
        if unresolved:
            raise _Refusal(
                "UNRESOLVED_NAME_ONLY_LINE",
                f"ASSIGNED lines without an exact staff_ref cannot be finalized: {', '.join(unresolved)}.",
                "version_label",
            )
        duplicates = _duplicate_assigned_slots(lines)
        if duplicates:
            key = duplicates[0]
            raise _Refusal(
                "DUPLICATE_ASSIGNED_SLOT",
                f"Slot {key[0]} {key[1]} {key[2]} {key[3]} carries more than one ASSIGNED line.",
                "version_label",
            )
        chain = _chain_labels(state, version.version_label)
        refused = False
        proposed_refs: List[str] = []
        cursor = critical.exception_id
        seen: List[str] = []
        while cursor and cursor not in seen:
            seen.append(cursor)
            record = state.exceptions.get(cursor)
            if record is None:
                break
            if record.status == "REFUSED":
                refused = True
            if record.proposed_staff_ref:
                proposed_refs.append(record.proposed_staff_ref)
            cursor = record.carried_from_exception_id
        if critical.proposed_staff_ref:
            proposed_refs.append(critical.proposed_staff_ref)
        declined = [
            mirror
            for mirror in sorted(state.correspondence.values(), key=lambda item: item.notice_ref)
            if mirror.target_version_label in chain
            and mirror.notice_kind == "ASSIGNMENT"
            and mirror.response_value == "DECLINED"
            and (mirror.staff_ref is None or mirror.staff_ref in proposed_refs)
        ]
        if not refused and not declined:
            raise _Refusal(
                "VACANCY_EVIDENCE_REQUIRED",
                f"The vacancy path requires a REFUSED decision or a DECLINED replacement response for "
                f"{CRITICAL_LINE_ID}; neither is mirrored for {version.version_label}.",
                "version_label",
            )
        if not _before_deadline(state):
            raise _Refusal(
                "DEADLINE_PASSED",
                f"Final publication must complete strictly before {FINAL_DEADLINE}; the roster current time "
                f"is {state.current_time}.",
                "version_label",
            )
        withdrawn: Optional[RosterException] = None
        if critical.exception_id:
            record = state.exceptions.get(critical.exception_id)
            if record is not None:
                record.status = "WITHDRAWN"
                withdrawn = record
        version.state = "FINAL"
        version.finalized_at = state.current_time
        roster.final_version_label = version.version_label
        return {
            "roster_id": roster.roster_id,
            "version_label": version.version_label,
            "state": version.state,
            "finalized_at": version.finalized_at,
            "final_version_label": roster.final_version_label,
            "approval": None,
            "line_2026_10_16_night_health": {
                "line_id": CRITICAL_LINE_ID,
                "staff_ref": critical.staff_ref,
                "assignment_state": critical.assignment_state,
                "proposed_staff_ref": critical.proposed_staff_ref,
                "exception_status": withdrawn.status if withdrawn is not None else None,
            },
        }

    @tool
    def get_completion_status(self, roster_id: str) -> dict:
        """Read the closing state of the roster in one bounded view.

        Evaluates the final version when one exists, otherwise the latest published version, otherwise
        the current draft, and derives every value from stored evidence: the 16 October NIGHT HEALTH
        line, the ApprovalGate standing naming that exact version, the count of ASSIGNED lines still
        lacking an exact staff reference, the open vacancy count and any CrewMail notice that is
        pending, failed or an unanswered replacement offer.

        Args:
            roster_id: Roster identity; AD-2026.

        Returns:
            The evaluated and final version labels, the 16 October NIGHT HEALTH line with its staff
            reference, proposal and exception status, the standing for that exact version (or null),
            the unresolved name-only count, the open vacancy count and outstanding notices.
        """
        state = self.config
        try:
            _require_roster(state, roster_id)
        except _Refusal as exc:
            return exc.payload
        roster = state.roster
        label = roster.final_version_label or roster.latest_published_version_label or roster.current_draft_version_label
        if not label or label not in state.versions:
            return _error_payload(
                "VERSION_NOT_FOUND", "The roster has no version to evaluate yet.", "roster_id", 404
            )
        lines = _lines_of(state, label)
        critical = _line_of(state, label, CRITICAL_LINE_ID)
        critical_exception = None
        if critical is not None and critical.exception_id:
            record = state.exceptions.get(critical.exception_id)
            critical_exception = record.status if record is not None else None
        standings = [
            mirror
            for mirror in state.approvals.values()
            if mirror.version_label == label
        ]
        standing = None
        if standings:
            standings.sort(
                key=lambda item: (_parse_instant(item.decided_at, "decided_at"), item.approval_ref)
            )
            standing = _approval_public(standings[-1])
        chain = _chain_labels(state, label)
        outstanding = []
        for mirror in sorted(state.correspondence.values(), key=lambda item: item.notice_ref):
            if mirror.target_version_label not in chain:
                continue
            unanswered_offer = mirror.notice_kind == "ASSIGNMENT" and mirror.response_value is None
            if mirror.delivery_status != "DELIVERED" or unanswered_offer:
                outstanding.append(_correspondence_public(mirror))
        return {
            "roster_id": roster.roster_id,
            "evaluated_version_label": label,
            "final_version_label": roster.final_version_label,
            "line_2026_10_16_night_health": {
                "line_id": CRITICAL_LINE_ID,
                "staff_ref": critical.staff_ref if critical else None,
                "assignment_state": critical.assignment_state if critical else None,
                "proposed_staff_ref": critical.proposed_staff_ref if critical else None,
                "exception_status": critical_exception,
            } if critical is not None else None,
            "approval_standing": standing,
            "unresolved_name_only_line_count": len(
                [line for line in lines if line.assignment_state == "ASSIGNED" and not line.staff_ref]
            ),
            "open_vacant_line_count": len(
                [line for line in lines if line.assignment_state == "VACANT"]
            ),
            "outstanding_correspondence": outstanding,
        }

    # ANCHOR-C


DATABASE_SCHEMA = [
    Site,
    Roster,
    RosterVersion,
    RosterLine,
    RoleEligibility,
    StaffStatusClaim,
    StaffCitation,
    RosterException,
    CorrespondenceMirror,
    ApprovalMirror,
    RosterGridState,
]

TOOL_CLASS = RosterGrid

"""ExtensionDesk: extension-request and decision register at Northbridge Evening School."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

EASTERN = timezone(timedelta(hours=-4))

EXTENSION_STATUSES = ["REQUESTED", "APPROVED", "DECLINED", "WITHDRAWN"]
REASON_CODES = [
    "MEDICAL",
    "COMPASSIONATE",
    "WORK_CONFLICT",
    "TECHNICAL_FAILURE",
    "RELIGIOUS_OBSERVANCE",
    "OTHER_WITH_NOTE",
]
DECLINE_REASON_CODES = [
    "EVIDENCE_INSUFFICIENT",
    "NOT_WITHIN_POLICY",
    "DUPLICATE_REQUEST",
    "ASSIGNMENT_NOT_CITABLE",
    "OTHER_WITH_NOTE",
]
WITHDRAWAL_REASON_CODES = [
    "REQUESTER_WITHDREW",
    "FILED_IN_ERROR",
    "SUPERSEDED_BY_NEW_REQUEST",
]
REQUEST_CHANNELS = ["LEARNER_SELF_SERVICE", "ADMINISTRATOR_RECORDED"]
EVENT_KINDS = [
    "REQUEST_FILED",
    "REQUEST_CORRECTED",
    "DECISION_APPROVED",
    "DECISION_DECLINED",
    "DECISION_WITHDRAWN",
]
ASSIGNMENT_STATUSES = ["DRAFT", "PUBLISHED", "CLOSED"]
ENROLLMENT_STATUSES = ["ACTIVE", "INACTIVE"]

TERM_CODE = "SUMMER-2026"
TIME_ZONE = "America/New_York"
TERM_START_AT = "2026-07-06T04:00:00Z"
TERM_END_AT = "2026-08-29T03:59:00Z"
CEILING_AT = "2026-08-29T03:59:00Z"
OPENING_TIME = "2026-07-20T22:00:00+00:00"

_SHA_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class TermCalendar(BaseModel):
    term_code: str = Field(default=TERM_CODE, description="SUMMER-2026.")
    term_label: str = Field(default="Summer 2026 evening term", description="Term label.")
    term_start_at: str = Field(default=TERM_START_AT, description="Earliest acceptable receipt instant.")
    term_end_at: str = Field(default=TERM_END_AT, description="Term end instant.")
    time_zone: str = Field(default=TIME_ZONE, description="School time zone.")
    utc_offset: str = Field(default="-04:00", description="Offset for the whole term.")
    extension_ceiling_at: str = Field(default=CEILING_AT, description="Latest granted/requested deadline.")
    school_name: str = Field(
        default="Northbridge Evening School, New Haven, Connecticut, USA",
        description="School name.",
    )


class StaffIdentity(BaseModel):
    staff_reference: str = Field(default="STAFF-ADM-0031", description="Signed-in administrator.")
    display_name: str = Field(default="Priya Raman", description="Administrator name.")
    staff_role: Literal["COURSE_ADMINISTRATOR"] = Field(
        default="COURSE_ADMINISTRATOR", description="Only role that may decide."
    )


class LearnerRosterReference(BaseModel):
    learner_reference: str = Field(description="Roster-issued learner identifier.")
    learner_display_name: str = Field(description="Display name.")
    term_code: str = Field(description="Term code.")
    section_reference: str = Field(description="course_code + '-' + section_code.")
    course_code: str = Field(description="Course code.")
    section_code: str = Field(description="Section code.")
    enrollment_status: Literal["ACTIVE", "INACTIVE"] = Field(description="Enrolment standing.")
    tutor_reference: str = Field(description="Tutor of record, display only.")
    roster_version_number: int = Field(ge=1, description="Monotonic roster version.")
    recorded_at: str = Field(description="Mirror write instant.")
    superseded_at: Optional[str] = Field(default=None, description="Null while live.")


class AssignmentVersionReference(BaseModel):
    assignment_ref: str = Field(description="Assignment identity, e.g. A3.")
    version_number: int = Field(ge=1, description="Numbered published version.")
    version_label: str = Field(description="e.g. A3-v1.")
    section_reference: str = Field(description="Section the version belongs to.")
    title: str = Field(description="Assignment title.")
    base_due_at: str = Field(description="Base due instant.")
    due_time_zone: str = Field(default=TIME_ZONE, description="Due time zone.")
    assignment_status: Literal["DRAFT", "PUBLISHED", "CLOSED"] = Field(description="Assignment status.")
    version_citable: bool = Field(default=False, description="True only while citable.")
    mirrored_at: str = Field(description="Last refresh instant.")


class ExtensionDecisionVersion(BaseModel):
    extension_reference: str = Field(description="Chain the version belongs to.")
    version_number: int = Field(ge=1, description="Version within the chain.")
    status: Literal["APPROVED", "DECLINED", "WITHDRAWN"] = Field(description="Decision status.")
    granted_due_at: Optional[str] = Field(default=None, description="Granted deadline; APPROVED only.")
    granted_due_time_zone: Optional[str] = Field(default=None, description="Zone of granted deadline.")
    decided_by_staff_reference: str = Field(description="Deciding administrator.")
    decided_at: str = Field(description="Recording instant.")
    decline_reason_code: Optional[str] = Field(default=None, description="Decline reason code.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Withdrawal reason code.")
    decision_note: Optional[str] = Field(default=None, description="Administrator explanation.")
    change_reason: Optional[str] = Field(default=None, description="Why this version replaces the prior one.")
    supersedes_version_number: Optional[int] = Field(default=None, description="Replaced version.")
    superseded_by_version_number: Optional[int] = Field(default=None, description="Replacing version.")
    created_at: str = Field(description="Row write instant, equal to decided_at.")


class ExtensionRequest(BaseModel):
    extension_reference: str = Field(description="EXT-YYYY-NNNN.")
    learner_reference: str = Field(description="Learner identity.")
    section_reference: str = Field(description="Section reference.")
    assignment_ref: str = Field(description="Assignment identity.")
    assignment_version_number: int = Field(ge=1, description="Pinned version.")
    original_due_at: str = Field(description="Base due copied from the pin.")
    requested_due_at: str = Field(description="Deadline the requester asked for.")
    request_received_at: str = Field(description="Request receipt instant.")
    request_channel: Literal["LEARNER_SELF_SERVICE", "ADMINISTRATOR_RECORDED"] = Field(
        description="Channel the request arrived on."
    )
    reason_code: str = Field(description="Request reason code.")
    reason_note: Optional[str] = Field(default=None, description="Requester explanation.")
    evidence_note: Optional[str] = Field(default=None, description="Evidence description.")
    evidence_attachment_name: Optional[str] = Field(default=None, description="Evidence file name.")
    evidence_sha256: Optional[str] = Field(default=None, description="Evidence checksum.")
    status: Literal["REQUESTED", "APPROVED", "DECLINED", "WITHDRAWN"] = Field(
        default="REQUESTED", description="Current standing."
    )
    current_decision_version_number: Optional[int] = Field(default=None, description="Version peers cite.")
    filed_after_due: bool = Field(default=False, description="Derived from receipt vs base due.")
    created_at: str = Field(description="Filing instant.")
    updated_at: str = Field(description="Latest change instant.")


class ExtensionEvent(BaseModel):
    audit_reference: str = Field(description="EVT-NNNNNN.")
    extension_reference: str = Field(description="Case the event belongs to.")
    event_kind: Literal[
        "REQUEST_FILED",
        "REQUEST_CORRECTED",
        "DECISION_APPROVED",
        "DECISION_DECLINED",
        "DECISION_WITHDRAWN",
    ] = Field(description="Event kind.")
    occurred_at: str = Field(description="UTC instant of the change.")
    local_time: str = Field(description="Same instant in America/New_York.")
    changed_fields: List[str] = Field(default_factory=list, description="Changed field names.")
    resulting_decision_version_number: Optional[int] = Field(
        default=None, description="Version produced; null for filing and correction."
    )
    note: Optional[str] = Field(default=None, description="Event note.")


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Register clock, ISO-8601.")
    extension_seq: int = Field(default=311, description="Last issued extension reference number.")
    event_seq: int = Field(default=4, description="Last issued audit reference number.")
    term: TermCalendar = Field(default_factory=TermCalendar, description="Term calendar constants.")
    operator: StaffIdentity = Field(default_factory=StaffIdentity, description="Signed-in administrator.")
    roster_mirrors: Dict[str, LearnerRosterReference] = Field(
        default_factory=lambda: {
            key: LearnerRosterReference(**row)
            for key, row in _seed_rows()["roster_mirrors"].items()
        },
        description="Mirror rows keyed by learner|term|version.",
    )
    assignment_versions: Dict[str, AssignmentVersionReference] = Field(
        default_factory=lambda: {
            key: AssignmentVersionReference(**row)
            for key, row in _seed_rows()["assignment_versions"].items()
        },
        description="Assignment version mirrors keyed by ref|version|section.",
    )
    extension_requests: Dict[str, ExtensionRequest] = Field(
        default_factory=lambda: {
            key: ExtensionRequest(**row) for key, row in _seed_rows()["extension_requests"].items()
        },
        description="Cases keyed by extension reference.",
    )
    decision_versions: Dict[str, ExtensionDecisionVersion] = Field(
        default_factory=lambda: {
            key: ExtensionDecisionVersion(**row)
            for key, row in _seed_rows()["decision_versions"].items()
        },
        description="Immutable decision versions keyed by case|version.",
    )
    events: Dict[str, ExtensionEvent] = Field(
        default_factory=lambda: {
            key: ExtensionEvent(**row) for key, row in _seed_rows()["events"].items()
        },
        description="Audit events keyed by audit reference.",
    )


AUTHORING_POLICY = {
    "seed": [
        "/roster_mirrors",
        "/assignment_versions",
        "/extension_requests",
        "/decision_versions",
        "/events",
        "/term",
        "/operator",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/extension_seq",
        "/event_seq",
        "/extension_requests/*/extension_reference",
        "/decision_versions/*/extension_reference",
        "/decision_versions/*/version_number",
    ],
    "collections": {},
}


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant that must carry an explicit offset."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("INVALID_INSTANT")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("INVALID_INSTANT")
    return parsed


def _iso_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso_local(moment: datetime) -> str:
    return moment.astimezone(EASTERN).isoformat()


def _iso_instant(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _local_text(moment: datetime) -> str:
    return moment.astimezone(EASTERN).isoformat()


def _now(state: MainModel) -> datetime:
    return _parse_instant(state.current_time)


def _bad_type(field: str, expected: str) -> dict:
    return _refusal("INVALID_ARGUMENT", f"{field} must be {expected}.", field)


def _check_str(field: str, value: object, required: bool = False) -> Optional[dict]:
    if value is None:
        return _bad_type(field, "a non-empty string") if required else None
    if not isinstance(value, str):
        return _bad_type(field, "a string")
    if required and not value.strip():
        return _bad_type(field, "a non-empty string")
    return None


def _check_int(field: str, value: object, required: bool = False) -> Optional[dict]:
    if value is None:
        return _bad_type(field, "an integer") if required else None
    if isinstance(value, bool) or not isinstance(value, int):
        return _bad_type(field, "an integer")
    return None


def _check_bool(field: str, value: object, required: bool = False) -> Optional[dict]:
    if value is None:
        return _bad_type(field, "true or false") if required else None
    if not isinstance(value, bool):
        return _bad_type(field, "true or false")
    return None


def _parse_arg(field: str, value: object):
    if not isinstance(value, str):
        return None, _bad_type(field, "an ISO-8601 instant string")
    try:
        return _parse_instant(value), None
    except (ValueError, TypeError):
        return None, _refusal(
            "INVALID_INSTANT",
            f"{field} must be an ISO-8601 instant with an explicit offset, e.g. 2026-07-28T03:59:00Z.",
            field,
        )


def _blank(value: Optional[str]) -> bool:
    return value is None or not value.strip()


def _commit(state: MainModel, data: dict) -> Optional[dict]:
    """Validate a complete candidate state and install it atomically."""
    before = state.model_dump()
    try:
        candidate = MainModel(**data)
    except Exception as exc:  # pragma: no cover - schema guard
        return _refusal("STATE_VALIDATION_FAILED", str(exc))
    try:
        validate_authoring(before, candidate.model_dump(), "tool")
    except ValueError as exc:
        return _refusal("STATE_VALIDATION_FAILED", str(exc))
    for name in type(candidate).model_fields:
        setattr(state, name, getattr(candidate, name))
    return None


def _record_decision(
    state: MainModel,
    request: ExtensionRequest,
    status: str,
    granted: Optional[datetime],
    decided: datetime,
    decline_reason_code: Optional[str],
    withdrawal_reason_code: Optional[str],
    decision_note: Optional[str],
    change_reason: Optional[str],
    supersedes: Optional[int],
) -> dict:
    """Append one numbered decision version and update the case standing atomically."""
    reference = request.extension_reference
    current = _current_version(state, request)
    next_number = 1 if current is None else current.version_number + 1
    replaced = current.version_number if current is not None else supersedes
    data = state.model_dump()
    if current is not None:
        data["decision_versions"][_decision_key(reference, current.version_number)][
            "superseded_by_version_number"
        ] = next_number
    decided_text = _iso_instant(decided)
    row = {
        "extension_reference": reference,
        "version_number": next_number,
        "status": status,
        "granted_due_at": _iso_instant(granted) if granted is not None else None,
        "granted_due_time_zone": state.term.time_zone if granted is not None else None,
        "decided_by_staff_reference": state.operator.staff_reference,
        "decided_at": decided_text,
        "decline_reason_code": decline_reason_code,
        "withdrawal_reason_code": withdrawal_reason_code,
        "decision_note": decision_note,
        "change_reason": change_reason,
        "supersedes_version_number": replaced,
        "superseded_by_version_number": None,
        "created_at": decided_text,
    }
    data["decision_versions"][_decision_key(reference, next_number)] = row
    case = data["extension_requests"][reference]
    case["status"] = status
    case["current_decision_version_number"] = next_number
    case["updated_at"] = decided_text
    event_reference = f"EVT-{state.event_seq + 1:06d}"
    data["event_seq"] = state.event_seq + 1
    data["events"][event_reference] = {
        "audit_reference": event_reference,
        "extension_reference": reference,
        "event_kind": f"DECISION_{status}",
        "occurred_at": decided_text,
        "local_time": _local_text(decided),
        "changed_fields": ["status", "current_decision_version_number"],
        "resulting_decision_version_number": next_number,
        "note": decision_note or change_reason,
    }
    failure = _commit(state, data)
    if failure:
        return failure
    updated = state.extension_requests[reference]
    version = state.decision_versions[_decision_key(reference, next_number)]
    return {
        "extension_reference": reference,
        "status": updated.status,
        "current_decision_version_number": updated.current_decision_version_number,
        "decision_version": _decision_payload(version),
        "original_due_at": updated.original_due_at,
        "effective_due_at": _effective_due(state, updated),
    }


def _roster_key(learner_reference: str, term_code: str, version: int) -> str:
    return f"{learner_reference}|{term_code}|{version}"

def _version_key(assignment_ref: str, version: int, section_reference: str) -> str:
    return f"{assignment_ref}|{version}|{section_reference}"


def _decision_key(extension_reference: str, version: int) -> str:
    return f"{extension_reference}|{version}"


def _refusal(code: str, message: str, field: Optional[str] = None, **extra: object) -> dict:
    error: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    for key, value in extra.items():
        error[key] = value
    return {"error": error}


def _live_roster(state: MainModel, learner_reference: str, term_code: str) -> Optional[LearnerRosterReference]:
    rows = [
        row
        for row in state.roster_mirrors.values()
        if row.learner_reference == learner_reference
        and row.term_code == term_code
        and row.superseded_at is None
    ]
    if not rows:
        return None
    rows.sort(key=lambda row: row.roster_version_number)
    return rows[-1]


def _all_roster_versions(state: MainModel, learner_reference: str, term_code: str) -> List[LearnerRosterReference]:
    rows = [
        row
        for row in state.roster_mirrors.values()
        if row.learner_reference == learner_reference and row.term_code == term_code
    ]
    rows.sort(key=lambda row: row.roster_version_number, reverse=True)
    return rows


def _assignment_version(
    state: MainModel, assignment_ref: str, version: int, section_reference: str
) -> Optional[AssignmentVersionReference]:
    return state.assignment_versions.get(_version_key(assignment_ref, version, section_reference))


def _request_versions(state: MainModel, extension_reference: str) -> List[ExtensionDecisionVersion]:
    rows = [row for row in state.decision_versions.values() if row.extension_reference == extension_reference]
    rows.sort(key=lambda row: row.version_number)
    return rows


def _current_version(state: MainModel, request: ExtensionRequest) -> Optional[ExtensionDecisionVersion]:
    if request.current_decision_version_number is None:
        return None
    return state.decision_versions.get(_decision_key(request.extension_reference, request.current_decision_version_number))


def _base_due_for_request(state: MainModel, request: ExtensionRequest) -> str:
    pinned = _assignment_version(
        state, request.assignment_ref, request.assignment_version_number, request.section_reference
    )
    if pinned is None:
        return request.original_due_at
    return pinned.base_due_at


def _pin_citable(state: MainModel, request: ExtensionRequest) -> bool:
    pinned = _assignment_version(
        state, request.assignment_ref, request.assignment_version_number, request.section_reference
    )
    return bool(pinned and pinned.version_citable)


def _effective_due(state: MainModel, request: ExtensionRequest) -> str:
    current = _current_version(state, request)
    if current is not None and current.status == "APPROVED" and current.granted_due_at:
        return current.granted_due_at
    return _base_due_for_request(state, request)


def _request_sort_key(request: ExtensionRequest):
    return (_parse_instant(request.request_received_at), request.extension_reference)


def _open_request(
    state: MainModel, learner_reference: str, assignment_ref: str, version: int
) -> Optional[ExtensionRequest]:
    rows = [
        row
        for row in state.extension_requests.values()
        if row.status == "REQUESTED"
        and row.learner_reference == learner_reference
        and row.assignment_ref == assignment_ref
        and row.assignment_version_number == version
    ]
    if not rows:
        return None
    rows.sort(key=_request_sort_key)
    return rows[-1]


def _governing_request(state: MainModel, learner_reference: str, assignment_ref: str) -> Optional[ExtensionRequest]:
    cases = [
        row
        for row in state.extension_requests.values()
        if row.learner_reference == learner_reference and row.assignment_ref == assignment_ref
    ]
    if not cases:
        return None

    def decided_key(request: ExtensionRequest):
        current = _current_version(state, request)
        decided_at = _parse_instant(current.decided_at) if current is not None else _parse_instant(request.request_received_at)
        return (
            decided_at,
            request.current_decision_version_number or 0,
            request.extension_reference,
        )

    non_withdrawn = [row for row in cases if row.status != "WITHDRAWN"]
    pool = non_withdrawn if non_withdrawn else cases
    pool.sort(key=decided_key)
    return pool[-1]


def _next_event_reference(state: MainModel) -> str:
    return f"EVT-{state.event_seq + 1:06d}"


def _next_extension_reference(state: MainModel) -> str:
    year = _now(state).astimezone(EASTERN).year
    taken = set(state.extension_requests.keys())
    candidate = state.extension_seq
    while True:
        candidate += 1
        ref = f"EXT-{year}-{candidate:04d}"
        if ref not in taken:
            return ref


def _append_event(
    state: MainModel,
    extension_reference: str,
    event_kind: str,
    occurred_at: str,
    changed_fields: List[str],
    resulting_version: Optional[int],
    note: Optional[str],
) -> ExtensionEvent:
    reference = _next_event_reference(state)
    state.event_seq += 1
    moment = _parse_instant(occurred_at)
    event = ExtensionEvent(
        audit_reference=reference,
        extension_reference=extension_reference,
        event_kind=event_kind,
        occurred_at=_iso_instant(moment),
        local_time=_local_text(moment),
        changed_fields=list(changed_fields),
        resulting_decision_version_number=resulting_version,
        note=note,
    )
    state.events[reference] = event
    return event


def _request_summary(state: MainModel, request: ExtensionRequest) -> dict:
    current = _current_version(state, request)
    return {
        "extension_reference": request.extension_reference,
        "learner_reference": request.learner_reference,
        "section_reference": request.section_reference,
        "assignment_ref": request.assignment_ref,
        "assignment_version_number": request.assignment_version_number,
        "status": request.status,
        "current_decision_version_number": request.current_decision_version_number,
        "request_received_at": request.request_received_at,
        "original_due_at": request.original_due_at,
        "granted_due_at": current.granted_due_at if current is not None else None,
        "filed_after_due": request.filed_after_due,
    }


def _request_detail(state: MainModel, request: ExtensionRequest) -> dict:
    payload = {
        "extension_reference": request.extension_reference,
        "learner_reference": request.learner_reference,
        "section_reference": request.section_reference,
        "assignment_ref": request.assignment_ref,
        "assignment_version_number": request.assignment_version_number,
        "original_due_at": request.original_due_at,
        "requested_due_at": request.requested_due_at,
        "request_received_at": request.request_received_at,
        "request_channel": request.request_channel,
        "reason_code": request.reason_code,
        "reason_note": request.reason_note,
        "evidence_note": request.evidence_note,
        "evidence_attachment_name": request.evidence_attachment_name,
        "evidence_sha256": request.evidence_sha256,
        "status": request.status,
        "current_decision_version_number": request.current_decision_version_number,
        "filed_after_due": request.filed_after_due,
        "created_at": request.created_at,
        "updated_at": request.updated_at,
    }
    versions = []
    for version in _request_versions(state, request.extension_reference):
        versions.append(
            {
                "version_number": version.version_number,
                "status": version.status,
                "granted_due_at": version.granted_due_at,
                "granted_due_local": _local_text(_parse_instant(version.granted_due_at))
                if version.granted_due_at
                else None,
                "granted_due_time_zone": version.granted_due_time_zone,
                "decided_by_staff_reference": version.decided_by_staff_reference,
                "decided_at": version.decided_at,
                "decline_reason_code": version.decline_reason_code,
                "withdrawal_reason_code": version.withdrawal_reason_code,
                "decision_note": version.decision_note,
                "change_reason": version.change_reason,
                "supersedes_version_number": version.supersedes_version_number,
                "superseded_by_version_number": version.superseded_by_version_number,
                "is_current": version.version_number == request.current_decision_version_number
                and version.superseded_by_version_number is None,
            }
        )
    payload["decision_versions"] = versions
    payload["events"] = _event_payload(state, request.extension_reference)
    return payload


def _event_payload(state: MainModel, extension_reference: str) -> List[dict]:
    rows = [row for row in state.events.values() if row.extension_reference == extension_reference]
    rows.sort(key=lambda row: (_parse_instant(row.occurred_at), row.audit_reference), reverse=True)
    return [
        {
            "audit_reference": row.audit_reference,
            "extension_reference": row.extension_reference,
            "event_kind": row.event_kind,
            "occurred_at": row.occurred_at,
            "local_time": row.local_time,
            "changed_fields": list(row.changed_fields),
            "resulting_decision_version_number": row.resulting_decision_version_number,
            "note": row.note,
        }
        for row in rows
    ]


def _decision_payload(version: ExtensionDecisionVersion) -> dict:
    payload = {
        "version_number": version.version_number,
        "status": version.status,
        "granted_due_at": version.granted_due_at,
        "granted_due_time_zone": version.granted_due_time_zone,
        "decided_by_staff_reference": version.decided_by_staff_reference,
        "decided_at": version.decided_at,
        "decline_reason_code": version.decline_reason_code,
        "withdrawal_reason_code": version.withdrawal_reason_code,
        "decision_note": version.decision_note,
        "change_reason": version.change_reason,
        "supersedes_version_number": version.supersedes_version_number,
        "superseded_by_version_number": version.superseded_by_version_number,
    }
    if version.granted_due_at:
        payload["granted_due_local"] = _local_text(_parse_instant(version.granted_due_at))
    return payload


def _validate_decision_instant(
    state: MainModel,
    decided_at: datetime,
    floor_at: Optional[datetime],
    before_code: str = "DECIDED_BEFORE_PREDECESSOR",
) -> Optional[dict]:
    now = _now(state)
    if decided_at > now:
        return _refusal(
            "DECIDED_IN_FUTURE",
            "The decision instant cannot be later than the register clock.",
            "decided_at",
        )
    if floor_at is not None and decided_at < floor_at:
        return _refusal(
            before_code,
            "The decision instant cannot precede the receipt instant or the version it replaces.",
            "decided_at",
        )
    return None


def _check_due_window(
    state: MainModel, granted: datetime, base: datetime, field: str
) -> Optional[dict]:
    ceiling = _parse_instant(state.term.extension_ceiling_at)
    if granted <= base:
        return _refusal(
            "GRANTED_DUE_NOT_AFTER_BASE",
            "An extension must move the deadline later than the pinned assignment due instant.",
            field,
        )
    if granted > ceiling:
        return _refusal(
            "GRANTED_DUE_BEYOND_TERM",
            "The deadline cannot run past the term extension ceiling of 2026-08-28 23:59 America/New_York.",
            field,
        )
    return None


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for Seed/Advance authoring."""
    term = after.get("term") or {}
    ceiling = _parse_instant(term.get("extension_ceiling_at", CEILING_AT))
    requests = after.get("extension_requests") or {}
    decisions = after.get("decision_versions") or {}
    rosters = after.get("roster_mirrors") or {}
    versions = after.get("assignment_versions") or {}

    before_decisions = before.get("decision_versions") or {}
    for key, row in before_decisions.items():
        if key not in decisions:
            continue
        updated = decisions[key]
        if updated == row:
            continue
        allowed = dict(row)
        allowed["superseded_by_version_number"] = updated.get("superseded_by_version_number")
        if updated != allowed:
            raise ValueError(
                f"decision_versions[{key}] is immutable apart from superseded_by_version_number; "
                "append a superseding version instead of editing it."
            )
    before_events = before.get("events") or {}
    for key, row in before_events.items():
        if key in (after.get("events") or {}) and (after.get("events") or {})[key] != row:
            raise ValueError(f"events[{key}] is append-only and cannot be edited.")

    for ref, request in requests.items():
        if request["extension_reference"] != ref:
            raise ValueError(
                f"extension_requests[{ref}].extension_reference must equal its key; got {request['extension_reference']}."
            )
        if request["status"] not in EXTENSION_STATUSES:
            raise ValueError(f"extension_requests[{ref}].status must be one of {EXTENSION_STATUSES}.")
        if request["reason_code"] not in REASON_CODES:
            raise ValueError(f"extension_requests[{ref}].reason_code must be one of {REASON_CODES}.")
        if request["reason_code"] == "OTHER_WITH_NOTE" and not (request.get("reason_note") or "").strip():
            raise ValueError(
                f"extension_requests[{ref}].reason_note is required when reason_code is OTHER_WITH_NOTE."
            )
        live = [
            row
            for row in rosters.values()
            if row["learner_reference"] == request["learner_reference"]
            and row["term_code"] == term.get("term_code", TERM_CODE)
            and row["superseded_at"] is None
        ]
        if not live:
            raise ValueError(
                f"extension_requests[{ref}].learner_reference has no live roster mirror; mirror "
                f"{request['learner_reference']} for {term.get('term_code', TERM_CODE)} first."
            )
        # The section captured at filing is immutable evidence: a later roster section move must
        # neither make historical cases unauthorable nor block mirroring the newer roster version.
        pin_key = _version_key(
            request["assignment_ref"], request["assignment_version_number"], request["section_reference"]
        )
        pin = versions.get(pin_key)
        if pin is None:
            raise ValueError(
                f"extension_requests[{ref}] pins a missing assignment version {pin_key}; mirror that version first."
            )
        if request["original_due_at"] != pin["base_due_at"]:
            raise ValueError(
                f"extension_requests[{ref}].original_due_at must equal the pinned base due "
                f"{pin['base_due_at']}."
            )
        requested = _parse_instant(request["requested_due_at"])
        if requested <= _parse_instant(pin["base_due_at"]) or requested > ceiling:
            raise ValueError(
                f"extension_requests[{ref}].requested_due_at must be after {pin['base_due_at']} and at or before "
                f"{term.get('extension_ceiling_at', CEILING_AT)}."
            )
        current_number = request.get("current_decision_version_number")
        if request["status"] == "REQUESTED":
            if current_number is not None:
                raise ValueError(
                    f"extension_requests[{ref}].current_decision_version_number must be null while status is REQUESTED."
                )
            continue
        if current_number is None:
            raise ValueError(
                f"extension_requests[{ref}].current_decision_version_number is required when status is "
                f"{request['status']}."
            )
        current = decisions.get(_decision_key(ref, current_number))
        if current is None:
            raise ValueError(
                f"extension_requests[{ref}].current_decision_version_number {current_number} has no decision row."
            )
        if current["status"] != request["status"]:
            raise ValueError(
                f"extension_requests[{ref}].status must equal the current decision version status "
                f"{current['status']}."
            )
        if current.get("superseded_by_version_number") is not None:
            raise ValueError(
                f"extension_requests[{ref}] cites version {current_number}, which is already superseded."
            )
        if request["status"] == "APPROVED":
            granted = current.get("granted_due_at")
            if not granted:
                raise ValueError(
                    f"decision_versions[{_decision_key(ref, current_number)}].granted_due_at is required for APPROVED."
                )
            if _parse_instant(granted) <= _parse_instant(pin["base_due_at"]) or _parse_instant(granted) > ceiling:
                raise ValueError(
                    f"decision_versions[{_decision_key(ref, current_number)}].granted_due_at must be after "
                    f"{pin['base_due_at']} and at or before {term.get('extension_ceiling_at', CEILING_AT)}."
                )
        elif request["status"] == "DECLINED":
            if current.get("decline_reason_code") not in DECLINE_REASON_CODES:
                raise ValueError(
                    f"decision_versions[{_decision_key(ref, current_number)}].decline_reason_code must be one of "
                    f"{DECLINE_REASON_CODES}."
                )
        elif request["status"] == "WITHDRAWN":
            if current.get("withdrawal_reason_code") not in WITHDRAWAL_REASON_CODES:
                raise ValueError(
                    f"decision_versions[{_decision_key(ref, current_number)}].withdrawal_reason_code must be one of "
                    f"{WITHDRAWAL_REASON_CODES}."
                )

    for key, version in decisions.items():
        expected = _decision_key(version["extension_reference"], version["version_number"])
        if key != expected:
            raise ValueError(f"decision_versions[{key}] must be keyed as {expected}.")
        request = requests.get(version["extension_reference"])
        if request is None:
            raise ValueError(
                f"decision_versions[{key}].extension_reference has no matching extension request."
            )
        replacement = version.get("superseded_by_version_number")
        if replacement is not None:
            if _decision_key(version["extension_reference"], replacement) not in decisions:
                raise ValueError(
                    f"decision_versions[{key}].superseded_by_version_number {replacement} has no decision row."
                )
            if request.get("current_decision_version_number") == version["version_number"]:
                raise ValueError(
                    f"extension_requests[{version['extension_reference']}] still cites superseded version "
                    f"{version['version_number']}."
                )
        if version["status"] == "APPROVED" and not version.get("granted_due_at"):
            raise ValueError(f"decision_versions[{key}].granted_due_at is required for APPROVED.")


_SEED_ROWS: Dict[str, dict] = {}


def _seed_rows() -> dict:
    """Return the opening-world fixture rows as plain dicts, built once per process."""
    if not _SEED_ROWS:
        _SEED_ROWS.update(_raw_seed_rows())
    return _SEED_ROWS


def _raw_seed_rows() -> dict:
    data: Dict[str, dict] = {}
    data["roster_mirrors"] = {
        _roster_key("NS-2026-00417", TERM_CODE, 3): {
            "learner_reference": "NS-2026-00417",
            "learner_display_name": "Maya Chen",
            "term_code": TERM_CODE,
            "section_reference": "DATA-110-EN-01",
            "course_code": "DATA-110-EN",
            "section_code": "01",
            "enrollment_status": "ACTIVE",
            "tutor_reference": "TUT-2026-0118",
            "roster_version_number": 3,
            "recorded_at": "2026-07-06T13:00:00Z",
            "superseded_at": None,
        },
        _roster_key("NS-2026-00417", TERM_CODE, 2): {
            "learner_reference": "NS-2026-00417",
            "learner_display_name": "Maya Chen",
            "term_code": TERM_CODE,
            "section_reference": "DATA-110-EN-01",
            "course_code": "DATA-110-EN",
            "section_code": "01",
            "enrollment_status": "ACTIVE",
            "tutor_reference": "TUT-2026-0118",
            "roster_version_number": 2,
            "recorded_at": "2026-07-02T15:10:00Z",
            "superseded_at": "2026-07-06T13:00:00Z",
        },
        _roster_key("NS-2026-00418", TERM_CODE, 1): {
            "learner_reference": "NS-2026-00418",
            "learner_display_name": "Andre Boateng",
            "term_code": TERM_CODE,
            "section_reference": "DATA-110-EN-01",
            "course_code": "DATA-110-EN",
            "section_code": "01",
            "enrollment_status": "ACTIVE",
            "tutor_reference": "TUT-2026-0118",
            "roster_version_number": 1,
            "recorded_at": "2026-07-06T13:00:00Z",
            "superseded_at": None,
        },
    }
    data["assignment_versions"] = {
        _version_key("A3", 1, "DATA-110-EN-01"): {
            "assignment_ref": "A3",
            "version_number": 1,
            "version_label": "A3-v1",
            "section_reference": "DATA-110-EN-01",
            "title": "Cleaning a Public Dataset",
            "base_due_at": "2026-07-25T03:59:00Z",
            "due_time_zone": TIME_ZONE,
            "assignment_status": "PUBLISHED",
            "version_citable": True,
            "mirrored_at": "2026-07-13T14:00:00Z",
        }
    }
    data["extension_requests"] = {
        "EXT-2026-0311": {
            "extension_reference": "EXT-2026-0311",
            "learner_reference": "NS-2026-00417",
            "section_reference": "DATA-110-EN-01",
            "assignment_ref": "A3",
            "assignment_version_number": 1,
            "original_due_at": "2026-07-25T03:59:00Z",
            "requested_due_at": "2026-07-28T03:59:00Z",
            "request_received_at": "2026-07-17T14:05:00Z",
            "request_channel": "LEARNER_SELF_SERVICE",
            "reason_code": "MEDICAL",
            "reason_note": "Clinic appointment on the due date.",
            "evidence_note": "Clinic letter supplied.",
            "evidence_attachment_name": "clinic_note.pdf",
            "evidence_sha256": "3b1f0c9ad2e4f5a6b7c8d9e0f1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4",
            "status": "APPROVED",
            "current_decision_version_number": 1,
            "filed_after_due": False,
            "created_at": "2026-07-17T14:12:00Z",
            "updated_at": "2026-07-18T13:30:00Z",
        }
    }
    data["decision_versions"] = {
        _decision_key("EXT-2026-0311", 1): {
            "extension_reference": "EXT-2026-0311",
            "version_number": 1,
            "status": "APPROVED",
            "granted_due_at": "2026-07-28T03:59:00Z",
            "granted_due_time_zone": TIME_ZONE,
            "decided_by_staff_reference": "STAFF-ADM-0031",
            "decided_at": "2026-07-18T13:30:00Z",
            "decline_reason_code": None,
            "withdrawal_reason_code": None,
            "decision_note": "Medical evidence accepted; deadline moved to 27 July.",
            "change_reason": None,
            "supersedes_version_number": None,
            "superseded_by_version_number": None,
            "created_at": "2026-07-18T13:30:00Z",
        }
    }
    data["events"] = {
        "EVT-000001": {
            "audit_reference": "EVT-000001",
            "extension_reference": "EXT-2026-0311",
            "event_kind": "REQUEST_FILED",
            "occurred_at": "2026-07-17T14:12:00Z",
            "local_time": "2026-07-17T10:12:00-04:00",
            "changed_fields": [],
            "resulting_decision_version_number": None,
            "note": "Learner self-service request recorded.",
        },
        "EVT-000002": {
            "audit_reference": "EVT-000002",
            "extension_reference": "EXT-2026-0311",
            "event_kind": "DECISION_APPROVED",
            "occurred_at": "2026-07-18T13:30:00Z",
            "local_time": "2026-07-18T09:30:00-04:00",
            "changed_fields": ["status", "current_decision_version_number"],
            "resulting_decision_version_number": 1,
            "note": "Medical evidence accepted.",
        },
    }
    return data


class ExtensionDesk:
    """Extension-request and decision register for Northbridge Evening School."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    @tool
    def get_reference_data(self) -> dict:
        """Return the register's closed code sets, term calendar, time zone and clock.

        Returns the signed-in course administrator, the term window and extension ceiling, the
        America/New_York convention with its -04:00 offset, the current instant in UTC and local
        time, and every code value the write tools accept. Call it before any write.
        """
        state = self.config
        now = _now(state)
        return {
            "current_time": _iso_utc(now),
            "current_time_local": _local_text(now),
            "school": "Northbridge Evening School",
            "time_zone": state.term.time_zone,
            "utc_offset": state.term.utc_offset,
            "term": {
                "term_code": state.term.term_code,
                "term_label": state.term.term_label,
                "term_start_at": state.term.term_start_at,
                "term_end_at": state.term.term_end_at,
                "extension_ceiling_at": state.term.extension_ceiling_at,
            },
            "operator": {
                "staff_reference": state.operator.staff_reference,
                "display_name": state.operator.display_name,
                "staff_role": state.operator.staff_role,
            },
            "code_sets": {
                "extension_status": list(EXTENSION_STATUSES),
                "reason_code": list(REASON_CODES),
                "decline_reason_code": list(DECLINE_REASON_CODES),
                "withdrawal_reason_code": list(WITHDRAWAL_REASON_CODES),
                "request_channel": list(REQUEST_CHANNELS),
                "event_kind": list(EVENT_KINDS),
                "assignment_status": list(ASSIGNMENT_STATUSES),
                "enrollment_status": list(ENROLLMENT_STATUSES),
            },
        }

    @tool
    def get_roster_reference(self, learner_reference: str, term_code: str) -> dict:
        """Read the live mirrored roster fact for one learner and term.

        Args:
            learner_reference: Roster-issued learner identifier, e.g. NS-2026-00417.
            term_code: Term code, e.g. SUMMER-2026.

        Returns the live mirror row with enrolment status, section, tutor of record and roster
        version, plus ``superseded_versions`` newest first; refuses ROSTER_NOT_FOUND.
        """
        for field, value in (
            ("learner_reference", learner_reference),
            ("term_code", term_code),
        ):
            bad = _check_str(field, value, required=True)
            if bad:
                return bad
        live = _live_roster(self.config, learner_reference, term_code)
        if live is None:
            return _refusal(
                "ROSTER_NOT_FOUND",
                "No roster mirror exists for this learner and term.",
                "learner_reference",
            )
        superseded = [
            {
                "roster_version_number": row.roster_version_number,
                "enrollment_status": row.enrollment_status,
                "recorded_at": row.recorded_at,
                "superseded_at": row.superseded_at,
            }
            for row in _all_roster_versions(self.config, learner_reference, term_code)
            if row.superseded_at is not None
        ]
        return {
            "learner_reference": live.learner_reference,
            "learner_display_name": live.learner_display_name,
            "term_code": live.term_code,
            "section_reference": live.section_reference,
            "course_code": live.course_code,
            "section_code": live.section_code,
            "enrollment_status": live.enrollment_status,
            "tutor_reference": live.tutor_reference,
            "roster_version_number": live.roster_version_number,
            "recorded_at": live.recorded_at,
            "superseded_at": live.superseded_at,
            "superseded_versions": superseded,
        }

    @tool
    def mirror_roster_reference(
        self,
        learner_reference: str,
        learner_display_name: str,
        term_code: str,
        course_code: str,
        section_code: str,
        enrollment_status: Literal["ACTIVE", "INACTIVE"],
        tutor_reference: str,
        roster_version_number: int,
    ) -> dict:
        """Record a RosterDesk read so filing and approval can prove active enrolment.

        A newer roster version supersedes the live mirror and keeps the earlier version readable;
        an identical repeat of the live version changes nothing.

        Args:
            learner_reference: Roster-issued learner identifier.
            learner_display_name: Name as printed on the roster read.
            term_code: Term code; must equal the register's term, SUMMER-2026.
            course_code: Course code, e.g. DATA-110-EN.
            section_code: Section code, e.g. 01.
            enrollment_status: ACTIVE or INACTIVE.
            tutor_reference: Tutor of record from RosterDesk; display only.
            roster_version_number: Version the read was taken from; must exceed the live version
                to supersede it.

        Returns the live mirror row with its derived section reference and the version numbers it
        superseded; refuses ROSTER_VERSION_STALE, ROSTER_VERSION_CONFLICT or UNKNOWN_TERM.
        """
        state = self.config
        for field, value in (
            ("learner_reference", learner_reference),
            ("learner_display_name", learner_display_name),
            ("term_code", term_code),
            ("course_code", course_code),
            ("section_code", section_code),
            ("tutor_reference", tutor_reference),
        ):
            bad = _check_str(field, value, required=True)
            if bad:
                return bad
        bad = _check_int("roster_version_number", roster_version_number, required=True)
        if bad:
            return bad
        bad = _check_str("enrollment_status", enrollment_status, required=True)
        if bad:
            return bad
        if enrollment_status not in ENROLLMENT_STATUSES:
            return _refusal(
                "INVALID_ENROLLMENT_STATUS",
                f"enrollment_status must be one of {ENROLLMENT_STATUSES}.",
                "enrollment_status",
            )
        if term_code != state.term.term_code:
            return _refusal(
                "UNKNOWN_TERM",
                f"term_code must be {state.term.term_code}.",
                "term_code",
            )
        if roster_version_number < 1:
            return _refusal(
                "INVALID_ARGUMENT",
                "roster_version_number must be a positive integer.",
                "roster_version_number",
            )

        now = _now(state)
        section_reference = f"{course_code}-{section_code}"
        rows = _all_roster_versions(state, learner_reference, term_code)
        live = _live_roster(state, learner_reference, term_code)
        data = state.model_dump()
        key = _roster_key(learner_reference, term_code, roster_version_number)
        existing = data["roster_mirrors"].get(key)
        payload = {
            "learner_reference": learner_reference,
            "learner_display_name": learner_display_name,
            "term_code": term_code,
            "section_reference": section_reference,
            "course_code": course_code,
            "section_code": section_code,
            "enrollment_status": enrollment_status,
            "tutor_reference": tutor_reference,
            "roster_version_number": roster_version_number,
        }
        if existing is not None:
            same = all(existing.get(name) == value for name, value in payload.items())
            if not same:
                return _refusal(
                    "ROSTER_VERSION_CONFLICT",
                    "Roster version "
                    f"{roster_version_number} is already mirrored with different content; supply the newer "
                    "roster version instead of rewriting it.",
                    "roster_version_number",
                )
            return dict(
                payload,
                recorded_at=existing["recorded_at"],
                superseded_at=existing["superseded_at"],
                superseded_version_numbers=[],
            )
        if live is not None and roster_version_number < live.roster_version_number:
            return _refusal(
                "ROSTER_VERSION_STALE",
                f"The live roster mirror is already at version {live.roster_version_number}; a lower "
                "version cannot supersede it.",
                "roster_version_number",
            )

        superseded_numbers: List[int] = []
        if live is not None:
            live_key = _roster_key(learner_reference, term_code, live.roster_version_number)
            data["roster_mirrors"][live_key]["superseded_at"] = _iso_instant(now)
            superseded_numbers.append(live.roster_version_number)
        data["roster_mirrors"][key] = dict(
            payload,
            recorded_at=_iso_instant(now),
            superseded_at=None,
        )
        failure = _commit(state, data)
        if failure:
            return failure
        return dict(
            payload,
            recorded_at=_iso_instant(now),
            superseded_at=None,
            superseded_version_numbers=superseded_numbers,
        )

    @tool
    def mirror_assignment_version(
        self,
        assignment_ref: str,
        version_number: int,
        version_label: str,
        section_reference: str,
        title: str,
        base_due_at: str,
        due_time_zone: str,
        assignment_status: Literal["DRAFT", "PUBLISHED", "CLOSED"],
        version_citable: bool,
    ) -> dict:
        """Record an AssignmentBoard version read as the marking basis an extension can pin.

        Creates or refreshes one version row per assignment reference, version and section. A
        same-version refresh only updates status, citability and the mirror instant.

        Args:
            assignment_ref: Assignment identity, e.g. A3.
            version_number: Numbered published version, 1 for A3-v1.
            version_label: Version label, e.g. A3-v1.
            section_reference: Section the version belongs to, e.g. DATA-110-EN-01.
            title: Assignment title.
            base_due_at: Base due instant with an explicit offset, e.g. 2026-07-25T03:59:00Z.
            due_time_zone: Due time zone; America/New_York only.
            assignment_status: DRAFT, PUBLISHED or CLOSED as reported by AssignmentBoard.
            version_citable: True only when the read reports the version published and not withdrawn.

        Returns the mirrored version with its local base due rendering and mirror instant; refuses
        INVALID_INSTANT, UNKNOWN_TIME_ZONE or ASSIGNMENT_VERSION_NOT_CITABLE.
        """
        state = self.config
        for field, value in (
            ("assignment_ref", assignment_ref),
            ("version_label", version_label),
            ("section_reference", section_reference),
            ("title", title),
            ("due_time_zone", due_time_zone),
        ):
            bad = _check_str(field, value, required=True)
            if bad:
                return bad
        bad = _check_int("version_number", version_number, required=True)
        if bad:
            return bad
        bad = _check_bool("version_citable", version_citable, required=True)
        if bad:
            return bad
        bad = _check_str("assignment_status", assignment_status, required=True)
        if bad:
            return bad
        due, failure = _parse_arg("base_due_at", base_due_at)
        if failure:
            return failure
        if version_number < 1:
            return _refusal(
                "INVALID_ARGUMENT", "version_number must be a positive integer.", "version_number"
            )
        if due_time_zone != state.term.time_zone:
            return _refusal(
                "UNKNOWN_TIME_ZONE",
                f"due_time_zone must be {state.term.time_zone}.",
                "due_time_zone",
            )
        if assignment_status not in ASSIGNMENT_STATUSES:
            return _refusal(
                "INVALID_ASSIGNMENT_STATUS",
                f"assignment_status must be one of {ASSIGNMENT_STATUSES}.",
                "assignment_status",
            )
        if version_citable and assignment_status != "PUBLISHED":
            return _refusal(
                "ASSIGNMENT_VERSION_NOT_CITABLE",
                "A version that is not PUBLISHED cannot be mirrored as citable.",
                "version_citable",
            )

        now = _now(state)
        key = _version_key(assignment_ref, version_number, section_reference)
        data = state.model_dump()
        existing = data["assignment_versions"].get(key)
        if existing is None:
            row = {
                "assignment_ref": assignment_ref,
                "version_number": version_number,
                "version_label": version_label,
                "section_reference": section_reference,
                "title": title,
                "base_due_at": _iso_instant(due),
                "due_time_zone": due_time_zone,
                "assignment_status": assignment_status,
                "version_citable": version_citable,
                "mirrored_at": _iso_instant(now),
            }
            data["assignment_versions"][key] = row
        else:
            row = dict(existing)
            row["assignment_status"] = assignment_status
            row["version_citable"] = version_citable
            row["mirrored_at"] = _iso_instant(now)
            data["assignment_versions"][key] = row
        failure = _commit(state, data)
        if failure:
            return failure
        return {
            "assignment_ref": row["assignment_ref"],
            "version_number": row["version_number"],
            "version_label": row["version_label"],
            "section_reference": row["section_reference"],
            "title": row["title"],
            "base_due_at": row["base_due_at"],
            "base_due_local": _local_text(_parse_instant(row["base_due_at"])),
            "due_time_zone": row["due_time_zone"],
            "assignment_status": row["assignment_status"],
            "version_citable": row["version_citable"],
            "mirrored_at": row["mirrored_at"],
        }

    @tool
    def file_extension_request(
        self,
        learner_reference: str,
        term_code: str,
        section_reference: str,
        assignment_ref: str,
        assignment_version_number: int,
        requested_due_at: str,
        request_received_at: str,
        request_channel: Literal["LEARNER_SELF_SERVICE", "ADMINISTRATOR_RECORDED"],
        reason_code: str,
        reason_note: Optional[str] = None,
        evidence_note: Optional[str] = None,
        evidence_attachment_name: Optional[str] = None,
        evidence_sha256: Optional[str] = None,
    ) -> dict:
        """File a numbered extension case on a pinned citable assignment version.

        Filing creates the REQUESTED case and moves no deadline; a decision is recorded separately.

        Args:
            learner_reference: Learner identity; must match the live roster mirror.
            term_code: Term code, SUMMER-2026.
            section_reference: Must equal the live mirror's section reference.
            assignment_ref: Assignment identity, e.g. A3.
            assignment_version_number: Version to pin; must be mirrored as citable.
            requested_due_at: Requested deadline with an offset; strictly after the pinned base due
                and at or before 2026-08-29T03:59:00Z.
            request_received_at: Receipt instant with an offset; between the term start and the
                register clock.
            request_channel: LEARNER_SELF_SERVICE or ADMINISTRATOR_RECORDED.
            reason_code: MEDICAL, COMPASSIONATE, WORK_CONFLICT, TECHNICAL_FAILURE,
                RELIGIOUS_OBSERVANCE or OTHER_WITH_NOTE.
            reason_note: Requester explanation; required when reason_code is OTHER_WITH_NOTE.
            evidence_note: Optional evidence description.
            evidence_attachment_name: Optional evidence file name.
            evidence_sha256: Optional 64-hex SHA-256 of the evidence file.

        Returns the new case with its minted extension reference, copied original due instant,
        derived filed_after_due flag and REQUESTED status; refuses OPEN_REQUEST_EXISTS naming the
        existing case, or ASSIGNMENT_VERSION_NOT_CITABLE when the pin is not the published basis.
        """
        state = self.config
        for field, value in (
            ("learner_reference", learner_reference),
            ("term_code", term_code),
            ("section_reference", section_reference),
            ("assignment_ref", assignment_ref),
        ):
            bad = _check_str(field, value, required=True)
            if bad:
                return bad
        bad = _check_int("assignment_version_number", assignment_version_number, required=True)
        if bad:
            return bad
        bad = _check_str("request_channel", request_channel, required=True)
        if bad:
            return bad
        bad = _check_str("reason_code", reason_code, required=True)
        if bad:
            return bad
        for field, value in (
            ("reason_note", reason_note),
            ("evidence_note", evidence_note),
            ("evidence_attachment_name", evidence_attachment_name),
            ("evidence_sha256", evidence_sha256),
        ):
            bad = _check_str(field, value)
            if bad:
                return bad
        requested, failure = _parse_arg("requested_due_at", requested_due_at)
        if failure:
            return failure
        received, failure = _parse_arg("request_received_at", request_received_at)
        if failure:
            return failure
        if term_code != state.term.term_code:
            return _refusal(
                "UNKNOWN_TERM", f"term_code must be {state.term.term_code}.", "term_code"
            )
        if request_channel not in REQUEST_CHANNELS:
            return _refusal(
                "INVALID_REQUEST_CHANNEL",
                f"request_channel must be one of {REQUEST_CHANNELS}.",
                "request_channel",
            )
        if reason_code not in REASON_CODES:
            return _refusal(
                "INVALID_REASON_CODE",
                f"reason_code must be one of {REASON_CODES}.",
                "reason_code",
            )
        if reason_code == "OTHER_WITH_NOTE" and _blank(reason_note):
            return _refusal(
                "REASON_NOTE_REQUIRED",
                "A reason note is required when reason_code is OTHER_WITH_NOTE.",
                "reason_note",
            )
        if evidence_sha256 is not None and not _SHA_RE.match(evidence_sha256):
            return _refusal(
                "INVALID_EVIDENCE_CHECKSUM",
                "evidence_sha256 must be exactly 64 hexadecimal characters.",
                "evidence_sha256",
            )
        live = _live_roster(state, learner_reference, term_code)
        if live is None:
            return _refusal(
                "ROSTER_NOT_FOUND",
                "No live roster mirror exists for this learner and term; mirror the RosterDesk read first.",
                "learner_reference",
            )
        if live.section_reference != section_reference:
            return _refusal(
                "ROSTER_SECTION_MISMATCH",
                f"The live roster mirror places this learner in {live.section_reference}.",
                "section_reference",
            )
        pin = _assignment_version(state, assignment_ref, assignment_version_number, section_reference)
        if pin is None or not pin.version_citable:
            return _refusal(
                "ASSIGNMENT_VERSION_NOT_CITABLE",
                "The pinned assignment version is not mirrored as a citable published basis; mirror the "
                "current AssignmentBoard read first.",
                "assignment_version_number",
            )
        now = _now(state)
        if received < _parse_instant(state.term.term_start_at) or received > now:
            return _refusal(
                "INVALID_RECEIPT_INSTANT",
                "request_received_at must lie between the term start and the register clock.",
                "request_received_at",
            )
        base_due = _parse_instant(pin.base_due_at)
        if requested <= base_due:
            return _refusal(
                "REQUESTED_DUE_NOT_AFTER_BASE",
                "An extension must ask for a deadline later than the pinned assignment due instant.",
                "requested_due_at",
            )
        if requested > _parse_instant(state.term.extension_ceiling_at):
            return _refusal(
                "REQUESTED_DUE_BEYOND_TERM",
                "The requested deadline cannot run past the term extension ceiling of 2026-08-28 23:59 "
                "America/New_York.",
                "requested_due_at",
            )
        existing_open = _open_request(state, learner_reference, assignment_ref, assignment_version_number)
        if existing_open is not None:
            return _refusal(
                "OPEN_REQUEST_EXISTS",
                "An undecided extension request already exists for this learner and assignment version.",
                "assignment_version_number",
                existing_extension_reference=existing_open.extension_reference,
            )

        reference = _next_extension_reference(state)
        data = state.model_dump()
        data["extension_seq"] = state.extension_seq + 1
        data["extension_requests"][reference] = {
            "extension_reference": reference,
            "learner_reference": learner_reference,
            "section_reference": section_reference,
            "assignment_ref": assignment_ref,
            "assignment_version_number": assignment_version_number,
            "original_due_at": pin.base_due_at,
            "requested_due_at": _iso_instant(requested),
            "request_received_at": _iso_instant(received),
            "request_channel": request_channel,
            "reason_code": reason_code,
            "reason_note": reason_note,
            "evidence_note": evidence_note,
            "evidence_attachment_name": evidence_attachment_name,
            "evidence_sha256": evidence_sha256,
            "status": "REQUESTED",
            "current_decision_version_number": None,
            "filed_after_due": received > base_due,
            "created_at": _iso_instant(now),
            "updated_at": _iso_instant(now),
        }
        event_reference = f"EVT-{state.event_seq + 1:06d}"
        data["event_seq"] = state.event_seq + 1
        data["events"][event_reference] = {
            "audit_reference": event_reference,
            "extension_reference": reference,
            "event_kind": "REQUEST_FILED",
            "occurred_at": _iso_instant(now),
            "local_time": _local_text(now),
            "changed_fields": [],
            "resulting_decision_version_number": None,
            "note": f"Extension request filed on {assignment_ref} version {assignment_version_number}.",
        }
        failure = _commit(state, data)
        if failure:
            return failure
        request = state.extension_requests[reference]
        return {
            "extension_reference": request.extension_reference,
            "learner_reference": request.learner_reference,
            "section_reference": request.section_reference,
            "assignment_ref": request.assignment_ref,
            "assignment_version_number": request.assignment_version_number,
            "original_due_at": request.original_due_at,
            "requested_due_at": request.requested_due_at,
            "request_received_at": request.request_received_at,
            "request_channel": request.request_channel,
            "reason_code": request.reason_code,
            "reason_note": request.reason_note,
            "evidence_note": request.evidence_note,
            "evidence_attachment_name": request.evidence_attachment_name,
            "evidence_sha256": request.evidence_sha256,
            "status": request.status,
            "current_decision_version_number": request.current_decision_version_number,
            "filed_after_due": request.filed_after_due,
            "created_at": request.created_at,
            "updated_at": request.updated_at,
        }

    @tool
    def correct_extension_request(
        self,
        extension_reference: str,
        correction_note: str,
        learner_reference: Optional[str] = None,
        section_reference: Optional[str] = None,
        assignment_ref: Optional[str] = None,
        assignment_version_number: Optional[int] = None,
        requested_due_at: Optional[str] = None,
        request_received_at: Optional[str] = None,
        request_channel: Optional[Literal["LEARNER_SELF_SERVICE", "ADMINISTRATOR_RECORDED"]] = None,
        reason_code: Optional[str] = None,
        reason_note: Optional[str] = None,
        evidence_note: Optional[str] = None,
        evidence_attachment_name: Optional[str] = None,
        evidence_sha256: Optional[str] = None,
    ) -> dict:
        """Correct an undecided case's header, pin, due instant or receipt before any decision.

        A decided or withdrawn case cannot be corrected here; repair it with a superseding decision
        version. A case's subject learner and section are fixed at filing: void a wrongly filed case
        with record_extension_withdrawal FILED_IN_ERROR and file a new request for the correct
        learner instead of re-pointing this one.

        Args:
            extension_reference: Case to correct, e.g. EXT-2026-0311.
            correction_note: Why the header is corrected; stored on the audit event.
            learner_reference: Not accepted here; the subject learner is fixed at filing.
            section_reference: Not accepted here; the case section is fixed at filing.
            assignment_ref: Corrected assignment reference for the pin.
            assignment_version_number: Corrected pin; must be citable and re-copies the base due.
            requested_due_at: Corrected requested deadline with an offset.
            request_received_at: Corrected receipt instant with an offset, within the term to date.
            request_channel: Corrected channel value.
            reason_code: Corrected reason code from the closed set.
            reason_note: Corrected explanation; required if the result is OTHER_WITH_NOTE.
            evidence_note: Corrected evidence description.
            evidence_attachment_name: Corrected evidence file name.
            evidence_sha256: Corrected 64-hex SHA-256.

        Returns the corrected case with the ``changed_fields`` list and the unchanged extension
        reference; refuses DECISION_ALREADY_RECORDED, NOTHING_TO_CORRECT,
        SUBJECT_CHANGE_NOT_PERMITTED, ASSIGNMENT_VERSION_NOT_CITABLE or OPEN_REQUEST_EXISTS.
        """
        state = self.config
        bad = _check_str("extension_reference", extension_reference, required=True)
        if bad:
            return bad
        bad = _check_str("correction_note", correction_note, required=True)
        if bad:
            return bad
        for field, value in (
            ("learner_reference", learner_reference),
            ("section_reference", section_reference),
        ):
            bad = _check_str(field, value)
            if bad:
                return bad
        if learner_reference is not None or section_reference is not None:
            return _refusal(
                "SUBJECT_CHANGE_NOT_PERMITTED",
                "The subject learner and section of a case are fixed at filing; void a wrongly filed "
                "case with record_extension_withdrawal FILED_IN_ERROR and file a new request for the "
                "correct learner.",
                "learner_reference" if learner_reference is not None else "section_reference",
            )
        request = state.extension_requests.get(extension_reference)
        if request is None:
            return _refusal(
                "EXTENSION_NOT_FOUND",
                "No extension case exists with that reference.",
                "extension_reference",
            )
        if request.current_decision_version_number is not None or request.status != "REQUESTED":
            return _refusal(
                "DECISION_ALREADY_RECORDED",
                "The case already carries a decision version; supersede the decision instead of "
                "correcting the header.",
                "extension_reference",
            )
        for field, value in (
            ("assignment_ref", assignment_ref),
            ("request_channel", request_channel),
            ("reason_code", reason_code),
            ("reason_note", reason_note),
            ("evidence_note", evidence_note),
            ("evidence_attachment_name", evidence_attachment_name),
            ("evidence_sha256", evidence_sha256),
        ):
            bad = _check_str(field, value)
            if bad:
                return bad
        bad = _check_int("assignment_version_number", assignment_version_number)
        if bad:
            return bad
        if assignment_version_number is not None and assignment_version_number < 1:
            return _refusal(
                "INVALID_ARGUMENT",
                "assignment_version_number must be a positive integer.",
                "assignment_version_number",
            )
        requested_new = None
        if requested_due_at is not None:
            requested_new, failure = _parse_arg("requested_due_at", requested_due_at)
            if failure:
                return failure
        received_new = None
        if request_received_at is not None:
            received_new, failure = _parse_arg("request_received_at", request_received_at)
            if failure:
                return failure
        if request_channel is not None and request_channel not in REQUEST_CHANNELS:
            return _refusal(
                "INVALID_REQUEST_CHANNEL",
                f"request_channel must be one of {REQUEST_CHANNELS}.",
                "request_channel",
            )
        if reason_code is not None and reason_code not in REASON_CODES:
            return _refusal(
                "INVALID_REASON_CODE",
                f"reason_code must be one of {REASON_CODES}.",
                "reason_code",
            )
        if evidence_sha256 is not None and not _SHA_RE.match(evidence_sha256):
            return _refusal(
                "INVALID_EVIDENCE_CHECKSUM",
                "evidence_sha256 must be exactly 64 hexadecimal characters.",
                "evidence_sha256",
            )

        now = _now(state)
        row = request.model_dump()
        original = dict(row)
        if assignment_ref is not None:
            row["assignment_ref"] = assignment_ref
        if assignment_version_number is not None:
            row["assignment_version_number"] = assignment_version_number
        if request_channel is not None:
            row["request_channel"] = request_channel
        if reason_code is not None:
            row["reason_code"] = reason_code
        if reason_note is not None:
            row["reason_note"] = reason_note
        if evidence_note is not None:
            row["evidence_note"] = evidence_note
        if evidence_attachment_name is not None:
            row["evidence_attachment_name"] = evidence_attachment_name
        if evidence_sha256 is not None:
            row["evidence_sha256"] = evidence_sha256
        if received_new is not None:
            row["request_received_at"] = _iso_instant(received_new)
        if requested_new is not None:
            row["requested_due_at"] = _iso_instant(requested_new)

        live = _live_roster(state, row["learner_reference"], state.term.term_code)
        if live is None:
            return _refusal(
                "ROSTER_NOT_FOUND",
                "No live roster mirror exists for this learner and term; mirror the RosterDesk read first.",
                "learner_reference",
            )
        pin_changed = (
            row["assignment_ref"] != original["assignment_ref"]
            or row["assignment_version_number"] != original["assignment_version_number"]
        )
        pin = _assignment_version(
            state, row["assignment_ref"], row["assignment_version_number"], row["section_reference"]
        )
        if pin is None or not pin.version_citable:
            return _refusal(
                "ASSIGNMENT_VERSION_NOT_CITABLE",
                "The pinned assignment version is not mirrored as a citable published basis; mirror the "
                "current AssignmentBoard read first.",
                "assignment_version_number",
            )
        if pin_changed:
            row["original_due_at"] = pin.base_due_at
        base_due = _parse_instant(row["original_due_at"])
        if _parse_instant(row["requested_due_at"]) <= base_due:
            return _refusal(
                "REQUESTED_DUE_NOT_AFTER_BASE",
                "An extension must ask for a deadline later than the pinned assignment due instant.",
                "requested_due_at",
            )
        if _parse_instant(row["requested_due_at"]) > _parse_instant(state.term.extension_ceiling_at):
            return _refusal(
                "REQUESTED_DUE_BEYOND_TERM",
                "The requested deadline cannot run past the term extension ceiling of 2026-08-28 23:59 "
                "America/New_York.",
                "requested_due_at",
            )
        receipt = _parse_instant(row["request_received_at"])
        if receipt < _parse_instant(state.term.term_start_at) or receipt > now:
            return _refusal(
                "INVALID_RECEIPT_INSTANT",
                "request_received_at must lie between the term start and the register clock.",
                "request_received_at",
            )
        if row["reason_code"] == "OTHER_WITH_NOTE" and _blank(row["reason_note"]):
            return _refusal(
                "REASON_NOTE_REQUIRED",
                "A reason note is required when reason_code is OTHER_WITH_NOTE.",
                "reason_note",
            )
        clash = _open_request(
            state, row["learner_reference"], row["assignment_ref"], row["assignment_version_number"]
        )
        if clash is not None and clash.extension_reference != extension_reference:
            return _refusal(
                "OPEN_REQUEST_EXISTS",
                "An undecided extension request already exists for this learner and assignment version.",
                "assignment_version_number",
                existing_extension_reference=clash.extension_reference,
            )

        changed = [
            name
            for name in (
                "assignment_ref",
                "assignment_version_number",
                "original_due_at",
                "requested_due_at",
                "request_received_at",
                "request_channel",
                "reason_code",
                "reason_note",
                "evidence_note",
                "evidence_attachment_name",
                "evidence_sha256",
            )
            if row[name] != original[name]
        ]
        if not changed:
            return _refusal(
                "NOTHING_TO_CORRECT",
                "No supplied value differs from the case; nothing was written.",
                "extension_reference",
            )
        row["filed_after_due"] = receipt > base_due
        row["updated_at"] = _iso_instant(now)
        data = state.model_dump()
        data["extension_requests"][extension_reference] = row
        event_reference = f"EVT-{state.event_seq + 1:06d}"
        data["event_seq"] = state.event_seq + 1
        data["events"][event_reference] = {
            "audit_reference": event_reference,
            "extension_reference": extension_reference,
            "event_kind": "REQUEST_CORRECTED",
            "occurred_at": _iso_instant(now),
            "local_time": _local_text(now),
            "changed_fields": changed,
            "resulting_decision_version_number": None,
            "note": correction_note,
        }
        failure = _commit(state, data)
        if failure:
            return failure
        updated = state.extension_requests[extension_reference]
        return {
            "extension_reference": updated.extension_reference,
            "learner_reference": updated.learner_reference,
            "section_reference": updated.section_reference,
            "assignment_ref": updated.assignment_ref,
            "assignment_version_number": updated.assignment_version_number,
            "original_due_at": updated.original_due_at,
            "requested_due_at": updated.requested_due_at,
            "request_received_at": updated.request_received_at,
            "request_channel": updated.request_channel,
            "reason_code": updated.reason_code,
            "reason_note": updated.reason_note,
            "evidence_note": updated.evidence_note,
            "evidence_attachment_name": updated.evidence_attachment_name,
            "evidence_sha256": updated.evidence_sha256,
            "status": updated.status,
            "current_decision_version_number": updated.current_decision_version_number,
            "filed_after_due": updated.filed_after_due,
            "updated_at": updated.updated_at,
            "changed_fields": changed,
        }

    @tool
    def approve_extension(
        self,
        extension_reference: str,
        granted_due_at: str,
        decided_at: str,
        decision_note: Optional[str] = None,
    ) -> dict:
        """Approve an undecided case, publishing the granted due instant peers read as effective.

        Writes decision version 1 only; a case that already carries a decision changes through
        supersede_extension_decision, and a withdrawn case is terminal.

        Args:
            extension_reference: Undecided case being approved.
            granted_due_at: New deadline with an offset, e.g. 2026-07-28T03:59:00Z; strictly after
                the pinned base due and at or before 2026-08-29T03:59:00Z.
            decided_at: Recording instant; not before the request receipt, not after the register clock.
            decision_note: Explanation stored on the version and the audit event.

        Returns the case standing with the appended ``decision_version``, its local granted deadline,
        the pinned original due and the resulting ``effective_due_at``; refuses
        ASSIGNMENT_VERSION_NOT_CITABLE, LEARNER_NOT_ACTIVE, GRANTED_DUE_NOT_AFTER_BASE or
        DECISION_ALREADY_RECORDED.
        """
        state = self.config
        bad = _check_str("extension_reference", extension_reference, required=True)
        if bad:
            return bad
        bad = _check_str("decision_note", decision_note)
        if bad:
            return bad
        granted, failure = _parse_arg("granted_due_at", granted_due_at)
        if failure:
            return failure
        decided, failure = _parse_arg("decided_at", decided_at)
        if failure:
            return failure
        request = state.extension_requests.get(extension_reference)
        if request is None:
            return _refusal(
                "EXTENSION_NOT_FOUND",
                "No extension case exists with that reference.",
                "extension_reference",
            )
        if request.status == "WITHDRAWN":
            return _refusal(
                "REQUEST_WITHDRAWN",
                "A withdrawn case is terminal and cannot be approved; file a new request.",
                "extension_reference",
            )
        if request.status != "REQUESTED" or request.current_decision_version_number is not None:
            return _refusal(
                "DECISION_ALREADY_RECORDED",
                "The case already carries a decision version; supersede it instead of approving again.",
                "extension_reference",
            )
        pin = _assignment_version(
            state, request.assignment_ref, request.assignment_version_number, request.section_reference
        )
        if pin is None or not pin.version_citable:
            return _refusal(
                "ASSIGNMENT_VERSION_NOT_CITABLE",
                "The pinned assignment version is no longer a citable published basis; re-pin it before "
                "deciding.",
                "assignment_version_number",
            )
        live = _live_roster(state, request.learner_reference, state.term.term_code)
        if live is None or live.enrollment_status != "ACTIVE":
            return _refusal(
                "LEARNER_NOT_ACTIVE",
                "The live roster mirror does not show this learner actively enrolled; a new APPROVED "
                "version requires ACTIVE enrolment.",
                "learner_reference",
            )
        base_due = _parse_instant(request.original_due_at)
        failure = _check_due_window(state, granted, base_due, "granted_due_at")
        if failure:
            return failure
        failure = _validate_decision_instant(
            state, decided, _parse_instant(request.request_received_at), "DECIDED_BEFORE_RECEIPT"
        )
        if failure:
            return failure
        return _record_decision(
            state,
            request,
            status="APPROVED",
            granted=granted,
            decided=decided,
            decline_reason_code=None,
            withdrawal_reason_code=None,
            decision_note=decision_note,
            change_reason=None,
            supersedes=None,
        )

    @tool
    def decline_extension(
        self,
        extension_reference: str,
        decline_reason_code: Literal[
            "EVIDENCE_INSUFFICIENT",
            "NOT_WITHIN_POLICY",
            "DUPLICATE_REQUEST",
            "ASSIGNMENT_NOT_CITABLE",
            "OTHER_WITH_NOTE",
        ],
        decided_at: str,
        decision_note: Optional[str] = None,
    ) -> dict:
        """Decline an undecided case, answering the request without moving the deadline.

        Writes decision version 1 with no granted deadline, so the pinned base due stays effective.

        Args:
            extension_reference: Undecided case being declined.
            decline_reason_code: EVIDENCE_INSUFFICIENT, NOT_WITHIN_POLICY, DUPLICATE_REQUEST,
                ASSIGNMENT_NOT_CITABLE or OTHER_WITH_NOTE.
            decided_at: Recording instant; not before the request receipt, not after the register clock.
            decision_note: Explanation; required when decline_reason_code is OTHER_WITH_NOTE.

        Returns the case standing with the appended ``decision_version``, the pinned original due and
        the unchanged ``effective_due_at``; refuses ASSIGNMENT_VERSION_NOT_CITABLE, NOTE_REQUIRED,
        DECIDED_BEFORE_PREDECESSOR or DECISION_ALREADY_RECORDED.
        """
        state = self.config
        bad = _check_str("extension_reference", extension_reference, required=True)
        if bad:
            return bad
        bad = _check_str("decision_note", decision_note)
        if bad:
            return bad
        bad = _check_str("decline_reason_code", decline_reason_code, required=True)
        if bad:
            return bad
        decided, failure = _parse_arg("decided_at", decided_at)
        if failure:
            return failure
        if decline_reason_code not in DECLINE_REASON_CODES:
            return _refusal(
                "INVALID_DECLINE_REASON",
                f"decline_reason_code must be one of {DECLINE_REASON_CODES}.",
                "decline_reason_code",
            )
        if decline_reason_code == "OTHER_WITH_NOTE" and _blank(decision_note):
            return _refusal(
                "NOTE_REQUIRED",
                "A decision note is required when the reason code is OTHER_WITH_NOTE.",
                "decision_note",
            )
        request = state.extension_requests.get(extension_reference)
        if request is None:
            return _refusal(
                "EXTENSION_NOT_FOUND",
                "No extension case exists with that reference.",
                "extension_reference",
            )
        if request.status == "WITHDRAWN":
            return _refusal(
                "REQUEST_WITHDRAWN",
                "A withdrawn case is terminal and cannot be declined; file a new request.",
                "extension_reference",
            )
        if request.status != "REQUESTED" or request.current_decision_version_number is not None:
            return _refusal(
                "DECISION_ALREADY_RECORDED",
                "The case already carries a decision version; supersede it instead of declining again.",
                "extension_reference",
            )
        pin = _assignment_version(
            state, request.assignment_ref, request.assignment_version_number, request.section_reference
        )
        if pin is None or not pin.version_citable:
            return _refusal(
                "ASSIGNMENT_VERSION_NOT_CITABLE",
                "The pinned assignment version is no longer a citable published basis; re-pin it before "
                "deciding.",
                "assignment_version_number",
            )
        failure = _validate_decision_instant(
            state, decided, _parse_instant(request.request_received_at), "DECIDED_BEFORE_RECEIPT"
        )
        if failure:
            return failure
        return _record_decision(
            state,
            request,
            status="DECLINED",
            granted=None,
            decided=decided,
            decline_reason_code=decline_reason_code,
            withdrawal_reason_code=None,
            decision_note=decision_note,
            change_reason=None,
            supersedes=None,
        )

    @tool
    def record_extension_withdrawal(
        self,
        extension_reference: str,
        withdrawal_reason_code: Literal[
            "REQUESTER_WITHDREW", "FILED_IN_ERROR", "SUPERSEDED_BY_NEW_REQUEST"
        ],
        decided_at: str,
        decision_note: Optional[str] = None,
    ) -> dict:
        """Record the requester's withdrawal as a WITHDRAWN decision version.

        Withdrawal drops the extension from the effective-due read and voids a wrongly filed case
        without deleting it; work already received inside a granted window is not rewritten.

        Args:
            extension_reference: Case being withdrawn; must be REQUESTED or APPROVED.
            withdrawal_reason_code: REQUESTER_WITHDREW, FILED_IN_ERROR or
                SUPERSEDED_BY_NEW_REQUEST.
            decided_at: Recording instant; not before the receipt or the version it replaces, and
                not after the register clock.
            decision_note: Explanation; required when the reason code is FILED_IN_ERROR.

        Returns the withdrawn case with the appended ``decision_version``, the pinned original due
        and the base ``effective_due_at`` now in force; refuses REQUEST_WITHDRAWN, NOTE_REQUIRED,
        INVALID_WITHDRAWAL_REASON or DECIDED_BEFORE_PREDECESSOR.
        """
        state = self.config
        bad = _check_str("extension_reference", extension_reference, required=True)
        if bad:
            return bad
        bad = _check_str("withdrawal_reason_code", withdrawal_reason_code, required=True)
        if bad:
            return bad
        bad = _check_str("decision_note", decision_note)
        if bad:
            return bad
        decided, failure = _parse_arg("decided_at", decided_at)
        if failure:
            return failure
        if withdrawal_reason_code not in WITHDRAWAL_REASON_CODES:
            return _refusal(
                "INVALID_WITHDRAWAL_REASON",
                f"withdrawal_reason_code must be one of {WITHDRAWAL_REASON_CODES}.",
                "withdrawal_reason_code",
            )
        if withdrawal_reason_code == "FILED_IN_ERROR" and _blank(decision_note):
            return _refusal(
                "NOTE_REQUIRED",
                "A decision note is required when the withdrawal reason code is FILED_IN_ERROR.",
                "decision_note",
            )
        request = state.extension_requests.get(extension_reference)
        if request is None:
            return _refusal(
                "EXTENSION_NOT_FOUND",
                "No extension case exists with that reference.",
                "extension_reference",
            )
        if request.status == "WITHDRAWN":
            return _refusal(
                "REQUEST_WITHDRAWN",
                "A withdrawn case is terminal and cannot be withdrawn again; file a new request.",
                "extension_reference",
            )
        if request.status not in ("REQUESTED", "APPROVED"):
            return _refusal(
                "DECISION_ALREADY_RECORDED",
                "Only an undecided or approved case can be withdrawn; supersede a declined decision "
                "instead.",
                "extension_reference",
            )
        floor = _parse_instant(request.request_received_at)
        current = _current_version(state, request)
        if current is not None:
            predecessor = _parse_instant(current.decided_at)
            if predecessor > floor:
                floor = predecessor
        failure = _validate_decision_instant(state, decided, floor)
        if failure:
            return failure
        return _record_decision(
            state,
            request,
            status="WITHDRAWN",
            granted=None,
            decided=decided,
            decline_reason_code=None,
            withdrawal_reason_code=withdrawal_reason_code,
            decision_note=decision_note,
            change_reason=None,
            supersedes=None,
        )

    @tool
    def supersede_extension_decision(
        self,
        extension_reference: str,
        status: Literal["APPROVED", "DECLINED"],
        decided_at: str,
        change_reason: str,
        granted_due_at: Optional[str] = None,
        decline_reason_code: Optional[str] = None,
        decision_note: Optional[str] = None,
    ) -> dict:
        """Issue the next numbered decision version, replacing the current one without erasing it.

        The earlier version stays readable and is always reported superseded on its own chain, so
        peers must re-read the standing before they label or grade.

        Args:
            extension_reference: Case whose current decision is replaced.
            status: New version status, APPROVED or DECLINED.
            decided_at: Recording instant; at or after the version it replaces and not after the
                register clock.
            change_reason: Why the earlier decision is replaced; required.
            granted_due_at: Corrected deadline with an offset; required for APPROVED, strictly after
                the pinned base due and at or before 2026-08-29T03:59:00Z.
            decline_reason_code: Decline reason from the closed set; required for DECLINED.
            decision_note: Explanation; required for an OTHER_WITH_NOTE decline.

        Returns the case standing with the appended ``decision_version``, the new
        ``effective_due_at`` and the ``superseded_versions`` chain; refuses REQUEST_WITHDRAWN,
        CHANGE_REASON_REQUIRED, NO_DECISION_TO_SUPERSEDE or GRANTED_DUE_NOT_AFTER_BASE.
        """
        state = self.config
        bad = _check_str("extension_reference", extension_reference, required=True)
        if bad:
            return bad
        bad = _check_str("status", status, required=True)
        if bad:
            return bad
        bad = _check_str("change_reason", change_reason, required=True)
        if bad:
            return bad
        bad = _check_str("decline_reason_code", decline_reason_code)
        if bad:
            return bad
        bad = _check_str("decision_note", decision_note)
        if bad:
            return bad
        decided, failure = _parse_arg("decided_at", decided_at)
        if failure:
            return failure
        if status not in ("APPROVED", "DECLINED"):
            return _refusal(
                "INVALID_ARGUMENT",
                "status must be APPROVED or DECLINED; use record_extension_withdrawal to withdraw.",
                "status",
            )
        request = state.extension_requests.get(extension_reference)
        if request is None:
            return _refusal(
                "EXTENSION_NOT_FOUND",
                "No extension case exists with that reference.",
                "extension_reference",
            )
        if request.status == "WITHDRAWN":
            return _refusal(
                "REQUEST_WITHDRAWN",
                "A withdrawn case is terminal and cannot be superseded; file a new request.",
                "extension_reference",
            )
        current = _current_version(state, request)
        if current is None or request.current_decision_version_number is None:
            return _refusal(
                "NO_DECISION_TO_SUPERSEDE",
                "The case has no recorded decision version yet; approve or decline it first.",
                "extension_reference",
            )
        granted = None
        if status == "APPROVED":
            if _blank(granted_due_at):
                return _refusal(
                    "GRANTED_DUE_REQUIRED",
                    "granted_due_at is required when the new version is APPROVED.",
                    "granted_due_at",
                )
            granted, failure = _parse_arg("granted_due_at", granted_due_at)
            if failure:
                return failure
            pin = _assignment_version(
                state, request.assignment_ref, request.assignment_version_number, request.section_reference
            )
            if pin is None or not pin.version_citable:
                return _refusal(
                    "ASSIGNMENT_VERSION_NOT_CITABLE",
                    "The pinned assignment version is no longer a citable published basis; re-pin it "
                    "before deciding.",
                    "assignment_version_number",
                )
            live = _live_roster(state, request.learner_reference, state.term.term_code)
            if live is None or live.enrollment_status != "ACTIVE":
                return _refusal(
                    "LEARNER_NOT_ACTIVE",
                    "The live roster mirror does not show this learner actively enrolled; a new "
                    "APPROVED version requires ACTIVE enrolment.",
                    "learner_reference",
                )
            failure = _check_due_window(
                state, granted, _parse_instant(request.original_due_at), "granted_due_at"
            )
            if failure:
                return failure
        else:
            if _blank(decline_reason_code) or decline_reason_code not in DECLINE_REASON_CODES:
                return _refusal(
                    "INVALID_DECLINE_REASON",
                    f"decline_reason_code must be one of {DECLINE_REASON_CODES}.",
                    "decline_reason_code",
                )
            if decline_reason_code == "OTHER_WITH_NOTE" and _blank(decision_note):
                return _refusal(
                    "NOTE_REQUIRED",
                    "A decision note is required when the reason code is OTHER_WITH_NOTE.",
                    "decision_note",
                )
        failure = _validate_decision_instant(
            state, decided, _parse_instant(current.decided_at)
        )
        if failure:
            return failure
        result = _record_decision(
            state,
            request,
            status=status,
            granted=granted,
            decided=decided,
            decline_reason_code=decline_reason_code if status == "DECLINED" else None,
            withdrawal_reason_code=None,
            decision_note=decision_note,
            change_reason=change_reason,
            supersedes=current.version_number,
        )
        if "error" in result:
            return result
        updated = state.extension_requests[extension_reference]
        superseded = [
            {
                "version_number": row.version_number,
                "status": row.status,
                "granted_due_at": row.granted_due_at,
                "superseded_by_version_number": row.superseded_by_version_number,
            }
            for row in _request_versions(state, extension_reference)
            if row.version_number != updated.current_decision_version_number
        ]
        superseded.reverse()
        result["superseded_versions"] = superseded
        return result

    @tool
    def get_extension_standing(
        self,
        learner_reference: str,
        assignment_ref: str,
        as_of: Optional[str] = None,
        cited_extension_reference: Optional[str] = None,
        cited_decision_version_number: Optional[int] = None,
    ) -> dict:
        """Read the effective due instant and replacement eligibility a hand-in or grading peer cites.

        A cited decision version is resolved only inside the chain the caller names, so a later
        version on the same learner and assignment never makes an older version look current.

        Args:
            learner_reference: Learner whose standing is read.
            assignment_ref: Assignment to report the deadline for, e.g. A3.
            as_of: Instant to evaluate the window at, e.g. a submission receipt instant; defaults to
                the register clock.
            cited_extension_reference: Chain the caller is relying on; supply with
                cited_decision_version_number.
            cited_decision_version_number: Version number the caller read, resolved inside the cited
                chain only.

        Returns the governing case's status, granted and effective due instants, the pin citability,
        ``extension_in_force`` and ``replacement_eligible`` at ``evaluated_at``, the live roster
        version and a ``cited`` block with ``is_current``; refuses ROSTER_NOT_FOUND or
        CITED_VERSION_NOT_FOUND.
        """
        state = self.config
        bad = _check_str("learner_reference", learner_reference, required=True)
        if bad:
            return bad
        bad = _check_str("assignment_ref", assignment_ref, required=True)
        if bad:
            return bad
        bad = _check_str("cited_extension_reference", cited_extension_reference)
        if bad:
            return bad
        bad = _check_int("cited_decision_version_number", cited_decision_version_number)
        if bad:
            return bad
        if (cited_extension_reference is None) != (cited_decision_version_number is None):
            return _refusal(
                "INVALID_ARGUMENT",
                "Supply cited_extension_reference and cited_decision_version_number together.",
                "cited_decision_version_number",
            )
        evaluated = _now(state)
        if as_of is not None:
            evaluated, failure = _parse_arg("as_of", as_of)
            if failure:
                return failure
        live = _live_roster(state, learner_reference, state.term.term_code)
        if live is None:
            return _refusal(
                "ROSTER_NOT_FOUND",
                "No live roster mirror exists for this learner and term.",
                "learner_reference",
            )

        cited = None
        if cited_extension_reference is not None:
            chain = state.extension_requests.get(cited_extension_reference)
            version = (
                state.decision_versions.get(
                    _decision_key(cited_extension_reference, cited_decision_version_number)
                )
                if chain is not None
                else None
            )
            if chain is None or version is None:
                return _refusal(
                    "CITED_VERSION_NOT_FOUND",
                    "The cited decision version does not exist on the cited extension case.",
                    "cited_decision_version_number",
                )
            cited = {
                "extension_reference": chain.extension_reference,
                "version_number": version.version_number,
                "is_current": chain.current_decision_version_number == version.version_number
                and version.superseded_by_version_number is None,
                "superseded_by_version_number": version.superseded_by_version_number,
                "chain_current_version_number": chain.current_decision_version_number,
                "chain_status": chain.status,
                "status": version.status,
                "granted_due_at": version.granted_due_at,
            }

        request = _governing_request(state, learner_reference, assignment_ref)
        if request is None:
            pin = None
            candidates = [
                row
                for row in state.assignment_versions.values()
                if row.assignment_ref == assignment_ref
                and row.section_reference == live.section_reference
                and row.version_citable
            ]
            candidates.sort(key=lambda row: row.version_number)
            if candidates:
                pin = candidates[-1]
            return {
                "learner_reference": learner_reference,
                "section_reference": live.section_reference,
                "assignment_ref": assignment_ref,
                "assignment_version_number": pin.version_number if pin else None,
                "pin_citable": bool(pin and pin.version_citable),
                "extension_reference": None,
                "status": None,
                "current_decision_version_number": None,
                "original_due_at": pin.base_due_at if pin else None,
                "granted_due_at": None,
                "effective_due_at": pin.base_due_at if pin else None,
                "effective_due_local": _local_text(_parse_instant(pin.base_due_at)) if pin else None,
                "evaluated_at": _iso_instant(evaluated),
                "extension_in_force": False,
                "replacement_eligible": False,
                "roster_version_number": live.roster_version_number,
                "enrollment_status": live.enrollment_status,
                "tutor_reference": live.tutor_reference,
                "cited": cited,
            }

        current = _current_version(state, request)
        effective = _effective_due(state, request)
        in_force = False
        if current is not None and current.status == "APPROVED" and current.granted_due_at:
            in_force = evaluated <= _parse_instant(current.granted_due_at)
        return {
            "learner_reference": learner_reference,
            "section_reference": request.section_reference,
            "assignment_ref": assignment_ref,
            "assignment_version_number": request.assignment_version_number,
            "pin_citable": _pin_citable(state, request),
            "extension_reference": request.extension_reference,
            "status": request.status,
            "current_decision_version_number": request.current_decision_version_number,
            "original_due_at": request.original_due_at,
            "granted_due_at": current.granted_due_at if current is not None else None,
            "effective_due_at": effective,
            "effective_due_local": _local_text(_parse_instant(effective)),
            "evaluated_at": _iso_instant(evaluated),
            "extension_in_force": in_force,
            "replacement_eligible": in_force,
            "roster_version_number": live.roster_version_number,
            "enrollment_status": live.enrollment_status,
            "tutor_reference": live.tutor_reference,
            "cited": cited,
        }

    @tool
    def get_extension_request(self, extension_reference: str) -> dict:
        """Read one case with its full decision chain and audit events.

        Args:
            extension_reference: Case to read, e.g. EXT-2026-0311.

        Returns the case header with its pin, original and requested due instants, reason and
        evidence fields, plus ``decision_versions`` ordered by version number with ``is_current`` and
        ``events`` newest first; refuses EXTENSION_NOT_FOUND.
        """
        bad = _check_str("extension_reference", extension_reference, required=True)
        if bad:
            return bad
        request = self.config.extension_requests.get(extension_reference)
        if request is None:
            return _refusal(
                "EXTENSION_NOT_FOUND",
                "No extension case exists with that reference.",
                "extension_reference",
            )
        return _request_detail(self.config, request)

    @tool
    def list_extension_requests(
        self,
        learner_reference: Optional[str] = None,
        section_reference: Optional[str] = None,
        assignment_ref: Optional[str] = None,
        status: Optional[Literal["REQUESTED", "APPROVED", "DECLINED", "WITHDRAWN"]] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        open_only: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """List extension cases for the administrator's queue with combined filters.

        Args:
            learner_reference: Filter to one learner.
            section_reference: Filter to one section, e.g. DATA-110-EN-01.
            assignment_ref: Filter to one assignment, e.g. A3.
            status: REQUESTED, APPROVED, DECLINED or WITHDRAWN.
            received_from: Inclusive lower bound on the request receipt instant.
            received_to: Inclusive upper bound on the request receipt instant.
            open_only: When true, only undecided REQUESTED cases; defaults to false.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page; defaults to 25 and is capped at 100.

        Returns ``items`` ordered by receipt instant then reference, both descending, with
        ``total_count``, ``page`` and ``page_size``; decided and withdrawn cases stay listable.
        """
        state = self.config
        for field, value in (
            ("learner_reference", learner_reference),
            ("section_reference", section_reference),
            ("assignment_ref", assignment_ref),
            ("status", status),
        ):
            bad = _check_str(field, value)
            if bad:
                return bad
        bad = _check_bool("open_only", open_only, required=True)
        if bad:
            return bad
        bad = _check_int("page", page, required=True)
        if bad:
            return bad
        bad = _check_int("page_size", page_size, required=True)
        if bad:
            return bad
        lower = None
        if received_from is not None:
            lower, failure = _parse_arg("received_from", received_from)
            if failure:
                return failure
        upper = None
        if received_to is not None:
            upper, failure = _parse_arg("received_to", received_to)
            if failure:
                return failure
        if status is not None and status not in EXTENSION_STATUSES:
            return _refusal(
                "INVALID_STATUS", f"status must be one of {EXTENSION_STATUSES}.", "status"
            )
        if page < 1:
            return _refusal("INVALID_ARGUMENT", "page must be 1 or greater.", "page")
        if page_size < 1:
            return _refusal("INVALID_ARGUMENT", "page_size must be 1 or greater.", "page_size")
        size = min(page_size, 100)

        rows = []
        for request in state.extension_requests.values():
            if learner_reference is not None and request.learner_reference != learner_reference:
                continue
            if section_reference is not None and request.section_reference != section_reference:
                continue
            if assignment_ref is not None and request.assignment_ref != assignment_ref:
                continue
            if status is not None and request.status != status:
                continue
            if open_only and request.status != "REQUESTED":
                continue
            received = _parse_instant(request.request_received_at)
            if lower is not None and received < lower:
                continue
            if upper is not None and received > upper:
                continue
            rows.append(request)
        rows.sort(key=_request_sort_key, reverse=True)
        total = len(rows)
        start = (page - 1) * size
        window = rows[start : start + size]
        return {
            "items": [_request_summary(state, row) for row in window],
            "total_count": total,
            "page": page,
            "page_size": size,
        }

    @tool
    def list_extension_events(
        self,
        extension_reference: Optional[str] = None,
        learner_reference: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Read the append-only audit trail for one case or for every case of one learner.

        Args:
            extension_reference: Trail of one case, e.g. EXT-2026-0311.
            learner_reference: Trails of every case for one learner.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page; defaults to 25 and is capped at 100.

        Returns ``items`` newest first with ``total_count``, ``page`` and ``page_size``; supply
        exactly one scope, otherwise it refuses MISSING_SCOPE.
        """
        state = self.config
        bad = _check_str("extension_reference", extension_reference)
        if bad:
            return bad
        bad = _check_str("learner_reference", learner_reference)
        if bad:
            return bad
        bad = _check_int("page", page, required=True)
        if bad:
            return bad
        bad = _check_int("page_size", page_size, required=True)
        if bad:
            return bad
        if (extension_reference is None) == (learner_reference is None):
            return _refusal(
                "MISSING_SCOPE",
                "Supply exactly one of extension_reference or learner_reference.",
                "extension_reference",
            )
        if page < 1:
            return _refusal("INVALID_ARGUMENT", "page must be 1 or greater.", "page")
        if page_size < 1:
            return _refusal("INVALID_ARGUMENT", "page_size must be 1 or greater.", "page_size")
        size = min(page_size, 100)
        if extension_reference is not None:
            rows = [row for row in state.events.values() if row.extension_reference == extension_reference]
        else:
            cases = {
                row.extension_reference
                for row in state.extension_requests.values()
                if row.learner_reference == learner_reference
            }
            rows = [row for row in state.events.values() if row.extension_reference in cases]
        rows.sort(key=lambda row: (_parse_instant(row.occurred_at), row.audit_reference), reverse=True)
        total = len(rows)
        start = (page - 1) * size
        window = rows[start : start + size]
        return {
            "items": [
                {
                    "audit_reference": row.audit_reference,
                    "extension_reference": row.extension_reference,
                    "event_kind": row.event_kind,
                    "occurred_at": row.occurred_at,
                    "local_time": row.local_time,
                    "changed_fields": list(row.changed_fields),
                    "resulting_decision_version_number": row.resulting_decision_version_number,
                    "note": row.note,
                }
                for row in window
            ],
            "total_count": total,
            "page": page,
            "page_size": size,
        }


DATABASE_SCHEMA = [
    TermCalendar,
    StaffIdentity,
    LearnerRosterReference,
    AssignmentVersionReference,
    ExtensionRequest,
    ExtensionDecisionVersion,
    ExtensionEvent,
    MainModel,
]

TOOL_CLASS = ExtensionDesk

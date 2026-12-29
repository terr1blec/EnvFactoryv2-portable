"""StaffAtlas: people-operations master data for Kestrel Ridge Outdoor School.

Owns staff identities, namesake resolution, effective-dated role and credential
eligibility, leave status, contact channels and consent. Serves exact
staff-reference reads to RosterGrid, CrewMail and ApprovalGate.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Static reference data
# ---------------------------------------------------------------------------

ROLE_CODES: List[str] = ["LEAD", "FIELD", "HEALTH", "KITCHEN", "MAINT"]
SITE_CODES: List[str] = ["MAIN_CAMPUS"]
CHANNEL_TYPES: List[str] = ["EMAIL", "SMS"]
NOTICE_PURPOSES: List[str] = ["ASSIGNMENT_NOTICE", "LATE_CHANGE_NOTICE"]

ROLE_REQUIREMENTS: Dict[str, List[str]] = {
    "LEAD": ["WFR"],
    "FIELD": ["WFR"],
    "HEALTH": ["WFR"],
    "KITCHEN": ["FOOD_HANDLER"],
    "MAINT": [],
}

SITE_NAME = "Main Campus"
LOCAL_OFFSET = "-07:00"
MAX_RANGE_DAYS = 31
LEAVE_WINDOW_DAYS = 30

ELIGIBILITY_REASONS = [
    "ROLE_NOT_HELD",
    "STATUS_LEAVE",
    "STATUS_INACTIVE",
    "CREDENTIAL_MISSING",
    "CREDENTIAL_EXPIRED",
    "CREDENTIAL_REVOKED",
    "SITE_NOT_ASSIGNED",
]

CORRECTION_REASONS = ["EFFECTIVE_DATE_ERROR", "EMPLOYEE_MISMATCH", "OTHER"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_date(value: str, field: str, code: str = "INVALID_DATE") -> date:
    """Parse a strict YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        raise ValueError(f"{code}: {field} must be a YYYY-MM-DD calendar date.")
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{code}: {field} must be a YYYY-MM-DD calendar date; got {value!r}.")
    if parsed.isoformat() != text:
        raise ValueError(f"{code}: {field} must be a YYYY-MM-DD calendar date; got {value!r}.")
    return parsed


def _parse_timestamp(value: str, field: str, code: str = "INVALID_TIMESTAMP") -> datetime:
    """Parse an ISO-8601 timestamp with a timezone offset."""
    if not isinstance(value, str):
        raise ValueError(f"{code}: {field} must be an ISO-8601 timestamp with an offset.")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{code}: {field} must be an ISO-8601 timestamp; got {value!r}.")
    if parsed.tzinfo is None:
        raise ValueError(f"{code}: {field} must include a timezone offset; got {value!r}.")
    return parsed


def _local_date(ts: str) -> date:
    """Local America/Los_Angeles calendar date of an aware UTC instant."""
    moment = _parse_timestamp(ts, "current_time").astimezone(timezone(timedelta(hours=-7)))
    return moment.date()


def _utc_now_text(ts: str) -> str:
    return _parse_timestamp(ts, "current_time").astimezone(timezone.utc).isoformat()


def _error(code: str, message: str) -> dict:
    return {"success": False, "error": {"code": code, "message": message}}


def _refusal_from(exc: ValueError) -> dict:
    text = str(exc)
    code = "INVALID_REQUEST"
    if ": " in text:
        head, tail = text.split(": ", 1)
        if head and head.replace("_", "").isalnum() and head.isupper():
            code = head
            text = tail
    return _error(code, text)


def _raise(code: str, message: str) -> None:
    raise ValueError(f"{code}: {message}")


def _validate_reference_shape(reference: str) -> bool:
    if not isinstance(reference, str):
        return False
    if len(reference) != 6:
        return False
    if not (reference[0].isalpha() and reference[1].isalpha()):
        return False
    if reference[0] != reference[0].upper() or reference[1] != reference[1].upper():
        return False
    if reference[2] != "-":
        return False
    return reference[3:].isdigit()


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class StaffRecord(BaseModel):
    staff_reference: str = Field(description="Immutable unique cross-system key, e.g. JR-207.")
    display_name: str = Field(description="Human display name; duplicates are expected.")
    given_name: str = Field(description="Legal given name.")
    family_name: str = Field(description="Legal family name.")
    preferred_name: Optional[str] = Field(default=None, description="Preferred name, or null.")
    job_title: str = Field(description="Current job title.")
    department: str = Field(description="Owning department.")
    site_code: Literal["MAIN_CAMPUS"] = Field(description="Home site code.")
    site_name: str = Field(default=SITE_NAME, description="Readable site name.")
    employment_status: Literal["ACTIVE", "INACTIVE"] = Field(
        description="Source employment status; LEAVE is never stored here."
    )
    hire_date: str = Field(description="Local hire date.")
    termination_date: Optional[str] = Field(default=None, description="Local termination date or null.")
    record_version: int = Field(default=1, ge=1, description="Increments on owned leave edits.")
    updated_at: str = Field(description="UTC timestamp of the last change.")


class RoleAssignment(BaseModel):
    role_assignment_id: str = Field(description="Supporting assignment identifier.")
    staff_reference: str = Field(description="Owning staff reference.")
    role_code: Literal["LEAD", "FIELD", "HEALTH", "KITCHEN", "MAINT"] = Field(description="Role code.")
    site_code: Literal["MAIN_CAMPUS"] = Field(description="Site the role is held at.")
    effective_from: str = Field(description="Inclusive local start date.")
    effective_to: Optional[str] = Field(default=None, description="Inclusive local end date or null.")


class Credential(BaseModel):
    credential_id: str = Field(description="Credential identifier.")
    staff_reference: str = Field(description="Owning staff reference.")
    credential_type: Literal["WFR", "FOOD_HANDLER"] = Field(description="Credential type.")
    credential_number: Optional[str] = Field(default=None, description="Certificate number or null.")
    issued_on: str = Field(description="Local issue date.")
    expires_on: str = Field(description="Inclusive local expiry date.")
    verification_status: Literal["VERIFIED", "EXPIRED", "REVOKED", "PENDING"] = Field(
        description="Verification state."
    )
    verified_at: str = Field(description="UTC timestamp of last verification.")
    evidence_reference: str = Field(description="Evidence reference held by people operations.")


class LeaveInterval(BaseModel):
    leave_id: str = Field(description="Identifier of this leave version.")
    staff_reference: str = Field(description="Owning staff reference; immutable.")
    leave_type: Literal["UNPAID_LEAVE", "MEDICAL_LEAVE", "TRAINING_LEAVE"] = Field(
        description="Leave type."
    )
    starts_on: str = Field(description="Inclusive local start date.")
    ends_on: str = Field(description="Inclusive local end date.")
    status: Literal["APPROVED", "PENDING", "CANCELLED", "SUPERSEDED"] = Field(
        description="Only a current APPROVED version affects derived status."
    )
    version: int = Field(ge=1, description="Version number within the supersession chain.")
    supersedes_leave_id: Optional[str] = Field(default=None, description="Prior version or null.")
    reason_code: Optional[Literal["EFFECTIVE_DATE_ERROR", "EMPLOYEE_MISMATCH", "OTHER"]] = Field(
        default=None, description="Correction reason where applicable."
    )
    evidence_reference: str = Field(description="Evidence cited for the interval or correction.")
    recorded_at: str = Field(description="UTC timestamp the version was recorded.")


class ContactRoute(BaseModel):
    route_id: str = Field(description="Route identifier.")
    staff_reference: str = Field(description="Owning staff reference.")
    channel_type: Literal["EMAIL", "SMS"] = Field(description="Channel type.")
    destination: str = Field(description="Email address or E.164-style phone number.")
    notice_purpose: Literal["ASSIGNMENT_NOTICE", "LATE_CHANGE_NOTICE"] = Field(
        description="Consent scope of this route."
    )
    consent_status: Literal["GRANTED", "WITHDRAWN"] = Field(description="Consent status.")
    consent_effective_from: str = Field(description="Local date consent takes effect.")
    valid_through: str = Field(description="Inclusive local date the channel may be used.")
    verified_at: str = Field(description="UTC timestamp the channel was last verified.")
    route_status: Literal["CURRENT", "STALE"] = Field(description="CURRENT or STALE.")


class StaffChangeEvent(BaseModel):
    change_id: str = Field(description="Audit event identifier.")
    staff_reference: str = Field(description="Staff reference affected.")
    entity_type: str = Field(description="Entity type changed, e.g. LeaveInterval.")
    entity_id: str = Field(description="Entity identifier after the change.")
    change_type: str = Field(description="Change type, e.g. LEAVE_SUPERSEDED.")
    effective_from: Optional[str] = Field(default=None, description="Effective local date or null.")
    recorded_at: str = Field(description="UTC timestamp of the event.")
    actor: str = Field(description="Acting operator.")
    reason_code: Optional[str] = Field(default=None, description="Reason code where applicable.")
    previous_version: Optional[int] = Field(default=None, description="Version before the change.")
    new_version: Optional[int] = Field(default=None, description="Version after the change.")


def _seed_staff() -> Dict[str, StaffRecord]:
    rows = [
        StaffRecord(
            staff_reference="JR-104",
            display_name="Jordan Reyes",
            given_name="Jordan",
            family_name="Reyes",
            preferred_name=None,
            job_title="Field Instructor",
            department="Program",
            site_code="MAIN_CAMPUS",
            employment_status="ACTIVE",
            hire_date="2023-04-10",
            termination_date=None,
            record_version=1,
            updated_at="2026-09-22T18:05:00+00:00",
        ),
        StaffRecord(
            staff_reference="JR-207",
            display_name="Jordan Reyes",
            given_name="Jordan",
            family_name="Reyes",
            preferred_name="Jo",
            job_title="Health Aide",
            department="Program",
            site_code="MAIN_CAMPUS",
            employment_status="ACTIVE",
            hire_date="2024-06-03",
            termination_date=None,
            record_version=2,
            updated_at="2026-10-05T14:40:00+00:00",
        ),
        StaffRecord(
            staff_reference="SO-311",
            display_name="Sam Okafor",
            given_name="Sam",
            family_name="Okafor",
            preferred_name=None,
            job_title="Health Aide",
            department="Program",
            site_code="MAIN_CAMPUS",
            employment_status="ACTIVE",
            hire_date="2025-02-17",
            termination_date=None,
            record_version=1,
            updated_at="2026-09-30T16:20:00+00:00",
        ),
        StaffRecord(
            staff_reference="MR-118",
            display_name="Marta Ruiz",
            given_name="Marta",
            family_name="Ruiz",
            preferred_name=None,
            job_title="Field Instructor",
            department="Program",
            site_code="MAIN_CAMPUS",
            employment_status="INACTIVE",
            hire_date="2021-08-16",
            termination_date="2026-09-30",
            record_version=1,
            updated_at="2026-09-30T22:15:00+00:00",
        ),
        StaffRecord(
            staff_reference="DK-402",
            display_name="Devon Kim",
            given_name="Devon",
            family_name="Kim",
            preferred_name=None,
            job_title="Kitchen Lead",
            department="Food Service",
            site_code="MAIN_CAMPUS",
            employment_status="ACTIVE",
            hire_date="2022-05-02",
            termination_date=None,
            record_version=1,
            updated_at="2026-09-11T15:00:00+00:00",
        ),
    ]
    return {row.staff_reference: row for row in rows}


def _seed_roles() -> Dict[str, RoleAssignment]:
    rows = [
        RoleAssignment(
            role_assignment_id="RA-104-FIELD",
            staff_reference="JR-104",
            role_code="FIELD",
            site_code="MAIN_CAMPUS",
            effective_from="2026-03-01",
            effective_to=None,
        ),
        RoleAssignment(
            role_assignment_id="RA-207-HEALTH",
            staff_reference="JR-207",
            role_code="HEALTH",
            site_code="MAIN_CAMPUS",
            effective_from="2026-04-01",
            effective_to=None,
        ),
        RoleAssignment(
            role_assignment_id="RA-311-HEALTH",
            staff_reference="SO-311",
            role_code="HEALTH",
            site_code="MAIN_CAMPUS",
            effective_from="2026-06-01",
            effective_to=None,
        ),
        RoleAssignment(
            role_assignment_id="RA-118-FIELD",
            staff_reference="MR-118",
            role_code="FIELD",
            site_code="MAIN_CAMPUS",
            effective_from="2025-01-06",
            effective_to="2026-09-30",
        ),
        RoleAssignment(
            role_assignment_id="RA-402-KITCHEN",
            staff_reference="DK-402",
            role_code="KITCHEN",
            site_code="MAIN_CAMPUS",
            effective_from="2025-01-06",
            effective_to=None,
        ),
    ]
    return {row.role_assignment_id: row for row in rows}


def _seed_credentials() -> Dict[str, Credential]:
    rows = [
        Credential(
            credential_id="CR-104-WFR",
            staff_reference="JR-104",
            credential_type="WFR",
            credential_number="WFR-2025-3310",
            issued_on="2025-05-14",
            expires_on="2027-05-13",
            verification_status="VERIFIED",
            verified_at="2026-09-22T18:05:00+00:00",
            evidence_reference="EVID-WFR-3310",
        ),
        Credential(
            credential_id="CR-207-WFR",
            staff_reference="JR-207",
            credential_type="WFR",
            credential_number="WFR-2024-8820",
            issued_on="2024-11-01",
            expires_on="2026-10-31",
            verification_status="VERIFIED",
            verified_at="2026-09-28T17:12:00+00:00",
            evidence_reference="EVID-WFR-8820",
        ),
        Credential(
            credential_id="CR-311-WFR",
            staff_reference="SO-311",
            credential_type="WFR",
            credential_number="WFR-2026-1145",
            issued_on="2026-02-09",
            expires_on="2027-03-31",
            verification_status="VERIFIED",
            verified_at="2026-09-30T16:20:00+00:00",
            evidence_reference="EVID-WFR-1145",
        ),
        Credential(
            credential_id="CR-118-WFR",
            staff_reference="MR-118",
            credential_type="WFR",
            credential_number="WFR-2022-4417",
            issued_on="2022-09-30",
            expires_on="2026-09-29",
            verification_status="EXPIRED",
            verified_at="2026-08-14T19:00:00+00:00",
            evidence_reference="EVID-WFR-4417",
        ),
        Credential(
            credential_id="CR-402-FH",
            staff_reference="DK-402",
            credential_type="FOOD_HANDLER",
            credential_number="FH-2026-0092",
            issued_on="2026-01-20",
            expires_on="2029-01-19",
            verification_status="VERIFIED",
            verified_at="2026-09-11T15:00:00+00:00",
            evidence_reference="EVID-FH-0092",
        ),
    ]
    return {row.credential_id: row for row in rows}


def _seed_leaves() -> Dict[str, LeaveInterval]:
    rows = [
        LeaveInterval(
            leave_id="TO-88017",
            staff_reference="JR-207",
            leave_type="UNPAID_LEAVE",
            starts_on="2026-10-14",
            ends_on="2026-10-18",
            status="SUPERSEDED",
            version=1,
            supersedes_leave_id=None,
            reason_code=None,
            evidence_reference="EVID-TO-88017",
            recorded_at="2026-09-28T17:12:00+00:00",
        ),
        LeaveInterval(
            leave_id="TO-88231",
            staff_reference="JR-207",
            leave_type="UNPAID_LEAVE",
            starts_on="2026-10-14",
            ends_on="2026-10-23",
            status="APPROVED",
            version=2,
            supersedes_leave_id="TO-88017",
            reason_code="EFFECTIVE_DATE_ERROR",
            evidence_reference="EVID-TO-88231",
            recorded_at="2026-10-05T14:40:00+00:00",
        ),
        LeaveInterval(
            leave_id="TO-88310",
            staff_reference="SO-311",
            leave_type="TRAINING_LEAVE",
            starts_on="2026-11-09",
            ends_on="2026-11-10",
            status="PENDING",
            version=1,
            supersedes_leave_id=None,
            reason_code=None,
            evidence_reference="EVID-TO-88310",
            recorded_at="2026-10-02T16:30:00+00:00",
        ),
    ]
    return {row.leave_id: row for row in rows}


def _seed_routes() -> Dict[str, ContactRoute]:
    rows = [
        ContactRoute(
            route_id="RT-207-LATE-EMAIL",
            staff_reference="JR-207",
            channel_type="EMAIL",
            destination="j.reyes207@kestrelridge.example",
            notice_purpose="LATE_CHANGE_NOTICE",
            consent_status="GRANTED",
            consent_effective_from="2026-06-01",
            valid_through="2026-12-31",
            verified_at="2026-09-28T17:12:00+00:00",
            route_status="CURRENT",
        ),
        ContactRoute(
            route_id="RT-311-ASSIGN-SMS",
            staff_reference="SO-311",
            channel_type="SMS",
            destination="+1-541-555-0198",
            notice_purpose="ASSIGNMENT_NOTICE",
            consent_status="GRANTED",
            consent_effective_from="2026-07-15",
            valid_through="2026-12-31",
            verified_at="2026-09-30T16:20:00+00:00",
            route_status="CURRENT",
        ),
        ContactRoute(
            route_id="RT-104-ASSIGN-EMAIL",
            staff_reference="JR-104",
            channel_type="EMAIL",
            destination="j.reyes104@kestrelridge.example",
            notice_purpose="ASSIGNMENT_NOTICE",
            consent_status="GRANTED",
            consent_effective_from="2026-05-01",
            valid_through="2026-12-31",
            verified_at="2026-09-22T18:05:00+00:00",
            route_status="CURRENT",
        ),
        ContactRoute(
            route_id="RT-104-LATE-EMAIL-OLD",
            staff_reference="JR-104",
            channel_type="EMAIL",
            destination="jordan.reyes104@oldmail.example",
            notice_purpose="LATE_CHANGE_NOTICE",
            consent_status="WITHDRAWN",
            consent_effective_from="2026-05-01",
            valid_through="2026-12-31",
            verified_at="2026-08-01T17:00:00+00:00",
            route_status="CURRENT",
        ),
    ]
    return {row.route_id: row for row in rows}


def _seed_events() -> Dict[str, StaffChangeEvent]:
    rows = [
        StaffChangeEvent(
            change_id="CE-0001",
            staff_reference="JR-207",
            entity_type="LeaveInterval",
            entity_id="TO-88017",
            change_type="LEAVE_RECORDED",
            effective_from="2026-10-14",
            recorded_at="2026-09-28T17:12:00+00:00",
            actor="people_operations_coordinator",
            reason_code=None,
            previous_version=None,
            new_version=1,
        ),
        StaffChangeEvent(
            change_id="CE-0002",
            staff_reference="JR-207",
            entity_type="LeaveInterval",
            entity_id="TO-88231",
            change_type="LEAVE_SUPERSEDED",
            effective_from="2026-10-14",
            recorded_at="2026-10-05T14:40:00+00:00",
            actor="people_operations_coordinator",
            reason_code="EFFECTIVE_DATE_ERROR",
            previous_version=1,
            new_version=2,
        ),
    ]
    return {row.change_id: row for row in rows}


class StaffAtlasState(BaseModel):
    staff: Dict[str, StaffRecord] = Field(default_factory=_seed_staff, description="Staff records.")
    role_assignments: Dict[str, RoleAssignment] = Field(
        default_factory=_seed_roles, description="Effective-dated role assignments."
    )
    credentials: Dict[str, Credential] = Field(
        default_factory=_seed_credentials, description="Credential evidence."
    )
    leave_intervals: Dict[str, LeaveInterval] = Field(
        default_factory=_seed_leaves, description="Versioned leave intervals."
    )
    contact_routes: Dict[str, ContactRoute] = Field(
        default_factory=_seed_routes, description="Purpose-scoped consented contact routes."
    )
    change_events: Dict[str, StaffChangeEvent] = Field(
        default_factory=_seed_events, description="Audit events."
    )
    current_time: str = Field(
        default="2026-10-05T16:00:00+00:00",
        description="Current instant in UTC ISO-8601; the only clock.",
    )


DATABASE_SCHEMA = [
    StaffRecord,
    RoleAssignment,
    Credential,
    LeaveInterval,
    ContactRoute,
    StaffChangeEvent,
    StaffAtlasState,
]


AUTHORING_POLICY = {
    "seed": [
        "/staff",
        "/role_assignments",
        "/credentials",
        "/leave_intervals",
        "/contact_routes",
        "/change_events",
    ],
    "advance": [],
    "protected": [
        "/staff/*/staff_reference",
        "/leave_intervals/*/staff_reference",
        "/current_time",
    ],
    "collections": {
        "/staff": {"key": "staff_reference"},
        "/role_assignments": {"key": "role_assignment_id"},
        "/credentials": {"key": "credential_id"},
        "/leave_intervals": {"key": "leave_id"},
        "/contact_routes": {"key": "route_id"},
        "/change_events": {"key": "change_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for host-authored Seed/Advance edits."""
    staff = after.get("staff") or {}
    roles = after.get("role_assignments") or {}
    creds = after.get("credentials") or {}
    leaves = after.get("leave_intervals") or {}
    routes = after.get("contact_routes") or {}
    events = after.get("change_events") or {}

    for ref, row in staff.items():
        if row.get("staff_reference") != ref:
            raise ValueError(
                f"StaffRecord /staff/{ref}/staff_reference is {row.get('staff_reference')!r}; "
                f"the key must equal the immutable staff_reference ({ref!r})."
            )
        if row.get("employment_status") not in ("ACTIVE", "INACTIVE"):
            raise ValueError(
                f"StaffRecord {ref} field employment_status accepts ACTIVE or INACTIVE, "
                f"got {row.get('employment_status')!r}."
            )

    for aid, row in roles.items():
        ref = row.get("staff_reference")
        if ref not in staff:
            raise ValueError(
                f"RoleAssignment {aid} field staff_reference cites {ref!r}, which is not in /staff; "
                "add the staff record or cite an existing reference."
            )
        if row.get("role_code") not in ROLE_CODES:
            raise ValueError(
                f"RoleAssignment {aid} field role_code accepts {ROLE_CODES}, got {row.get('role_code')!r}."
            )
        try:
            start = _parse_date(row.get("effective_from", ""), f"RoleAssignment {aid} effective_from")
            end_raw = row.get("effective_to")
            if end_raw is not None:
                end = _parse_date(end_raw, f"RoleAssignment {aid} effective_to")
                if end < start:
                    raise ValueError(
                        f"RoleAssignment {aid} field effective_to ({end_raw}) must not precede "
                        f"effective_from ({row.get('effective_from')})."
                    )
        except ValueError as exc:
            raise ValueError(str(exc))

    for cid, row in creds.items():
        ref = row.get("staff_reference")
        if ref not in staff:
            raise ValueError(
                f"Credential {cid} field staff_reference cites {ref!r}, which is not in /staff; "
                "cite an existing reference."
            )
        if row.get("credential_type") not in ("WFR", "FOOD_HANDLER"):
            raise ValueError(
                f"Credential {cid} field credential_type accepts WFR or FOOD_HANDLER, "
                f"got {row.get('credential_type')!r}."
            )

    for lid, row in leaves.items():
        ref = row.get("staff_reference")
        if ref not in staff:
            raise ValueError(
                f"LeaveInterval {lid} field staff_reference cites {ref!r}, which is not in /staff; "
                "cite an existing reference."
            )
        try:
            start = _parse_date(row.get("starts_on", ""), f"LeaveInterval {lid} starts_on")
            end = _parse_date(row.get("ends_on", ""), f"LeaveInterval {lid} ends_on")
        except ValueError as exc:
            raise ValueError(str(exc))
        if end < start:
            raise ValueError(
                f"LeaveInterval {lid} field ends_on ({row.get('ends_on')}) must not precede "
                f"starts_on ({row.get('starts_on')})."
            )
        if row.get("status") not in ("APPROVED", "PENDING", "CANCELLED", "SUPERSEDED"):
            raise ValueError(
                f"LeaveInterval {lid} field status accepts APPROVED, PENDING, CANCELLED or "
                f"SUPERSEDED, got {row.get('status')!r}."
            )
        prior = row.get("supersedes_leave_id")
        if prior is not None and prior not in leaves:
            raise ValueError(
                f"LeaveInterval {lid} field supersedes_leave_id cites {prior!r}, which is not in "
                "/leave_intervals; retain the superseded version or pass null."
            )

    for rid, row in routes.items():
        ref = row.get("staff_reference")
        if ref not in staff:
            raise ValueError(
                f"ContactRoute {rid} field staff_reference cites {ref!r}, which is not in /staff; "
                "cite an existing reference."
            )
        if row.get("notice_purpose") not in NOTICE_PURPOSES:
            raise ValueError(
                f"ContactRoute {rid} field notice_purpose accepts {NOTICE_PURPOSES}, "
                f"got {row.get('notice_purpose')!r}."
            )

    for cid, row in events.items():
        ref = row.get("staff_reference")
        if ref not in staff:
            raise ValueError(
                f"StaffChangeEvent {cid} field staff_reference cites {ref!r}, which is not in /staff; "
                "cite an existing reference."
            )

    if mode == "seed" and before:
        prior_staff = before.get("staff") or {}
        for ref, row in prior_staff.items():
            new_row = staff.get(ref)
            if new_row is None:
                raise ValueError(
                    f"StaffRecord {ref} cannot be removed; staff references are immutable history."
                )
            if new_row.get("staff_reference") != row.get("staff_reference"):
                raise ValueError(
                    f"StaffRecord {ref} field staff_reference is immutable; it cannot become "
                    f"{new_row.get('staff_reference')!r}."
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class StaffAtlas:
    """People-operations master data for Kestrel Ridge Outdoor School."""

    name = "StaffAtlas"

    def __init__(self, config: dict):
        self.config = StaffAtlasState(**config)

    # -- shared helpers ---------------------------------------------------

    def _today(self) -> date:
        return _local_date(self.config.current_time)

    def _now(self) -> str:
        return _utc_now_text(self.config.current_time)

    def _require_staff(self, staff_reference: str) -> StaffRecord:
        if not isinstance(staff_reference, str) or not staff_reference.strip():
            raise ValueError(
                "INVALID_STAFF_REFERENCE: staff_reference is required as an exact reference "
                "such as JR-207."
            )
        reference = staff_reference.strip()
        record = self.config.staff.get(reference)
        if record is not None:
            return record
        if any(
            row.display_name.strip().lower() == reference.lower()
            for row in self.config.staff.values()
        ):
            raise ValueError(
                "EXACT_STAFF_REFERENCE_REQUIRED: staff_reference must be the exact reference "
                "returned by find_staff_candidates (for example JR-207), not a display name."
            )
        if not _validate_reference_shape(reference):
            raise ValueError(
                f"INVALID_STAFF_REFERENCE: staff_reference {reference!r} must be two uppercase "
                "letters, a hyphen and three digits (for example JR-207)."
            )
        raise ValueError(
            f"STAFF_NOT_FOUND: no staff record exists for reference {reference!r}; "
            "resolve candidates with find_staff_candidates."
        )

    def _require_site(self, site_code: str, code: str = "UNKNOWN_SITE") -> str:
        if not isinstance(site_code, str) or site_code not in SITE_CODES:
            raise ValueError(f"{code}: site_code accepts {SITE_CODES}, got {site_code!r}.")
        return site_code

    def _require_role(self, role_code: str) -> str:
        if not isinstance(role_code, str) or role_code not in ROLE_CODES:
            raise ValueError(
                f"INVALID_ROLE_CODE: role_code accepts {ROLE_CODES}, got {role_code!r}."
            )
        return role_code

    def _derived_status(self, record: StaffRecord, on: date) -> str:
        if record.employment_status == "INACTIVE":
            return "INACTIVE"
        if record.termination_date is not None:
            if _parse_date(record.termination_date, "termination_date") <= on:
                return "INACTIVE"
        for leave in self._current_approved_leaves(record.staff_reference):
            start = _parse_date(leave.starts_on, "starts_on")
            end = _parse_date(leave.ends_on, "ends_on")
            if start <= on <= end:
                return "LEAVE"
        return "ACTIVE"

    def _current_approved_leaves(self, staff_reference: str) -> List[LeaveInterval]:
        rows = [
            leave
            for leave in self.config.leave_intervals.values()
            if leave.staff_reference == staff_reference and leave.status == "APPROVED"
        ]
        return sorted(rows, key=lambda r: (r.starts_on, r.leave_id))

    def _leaves_for(self, staff_reference: str) -> List[LeaveInterval]:
        rows = [l for l in self.config.leave_intervals.values() if l.staff_reference == staff_reference]
        return sorted(rows, key=lambda r: (r.starts_on, r.version, r.leave_id))

    def _route_is_deliverable(self, route: ContactRoute, on: date) -> bool:
        if route.route_status != "CURRENT":
            return False
        if route.consent_status != "GRANTED":
            return False
        start = _parse_date(route.consent_effective_from, "consent_effective_from")
        through = _parse_date(route.valid_through, "valid_through")
        return start <= on <= through

    def _roles_active_on(self, staff_reference: str, on: date) -> List[RoleAssignment]:
        rows = []
        for role in self.config.role_assignments.values():
            if role.staff_reference != staff_reference:
                continue
            start = _parse_date(role.effective_from, "effective_from")
            end = role.effective_to
            if start <= on and (end is None or on <= _parse_date(end, "effective_to")):
                rows.append(role)
        return sorted(rows, key=lambda r: r.role_assignment_id)

    def _credentials_for(self, staff_reference: str) -> List[Credential]:
        rows = [c for c in self.config.credentials.values() if c.staff_reference == staff_reference]
        return sorted(rows, key=lambda r: r.credential_id)

    def _serialize_credential(self, cred: Credential) -> dict:
        return {
            "credential_id": cred.credential_id,
            "credential_type": cred.credential_type,
            "credential_number": cred.credential_number,
            "issued_on": cred.issued_on,
            "expires_on": cred.expires_on,
            "verification_status": cred.verification_status,
            "verified_at": cred.verified_at,
            "evidence_reference": cred.evidence_reference,
        }

    def _serialize_role(self, role: RoleAssignment) -> dict:
        return {
            "role_assignment_id": role.role_assignment_id,
            "role_code": role.role_code,
            "site_code": role.site_code,
            "effective_from": role.effective_from,
            "effective_to": role.effective_to,
        }

    def _serialize_leave(self, leave: LeaveInterval) -> dict:
        return {
            "leave_id": leave.leave_id,
            "staff_reference": leave.staff_reference,
            "leave_type": leave.leave_type,
            "starts_on": leave.starts_on,
            "ends_on": leave.ends_on,
            "status": leave.status,
            "version": leave.version,
            "supersedes_leave_id": leave.supersedes_leave_id,
            "reason_code": leave.reason_code,
            "evidence_reference": leave.evidence_reference,
            "recorded_at": leave.recorded_at,
        }

    def _evaluate_date(self, record: StaffRecord, role_code: str, site_code: str, on: date) -> dict:
        """Per-date eligibility evaluation, shared by read and write paths."""
        reasons: List[str] = []
        role_assignment_id: Optional[str] = None
        leave_id: Optional[str] = None
        leave_version: Optional[int] = None
        credential_ids: List[str] = []
        blocking_credential_ids: List[str] = []

        status = self._derived_status(record, on)
        if status == "INACTIVE":
            reasons.append("STATUS_INACTIVE")

        roles = self._roles_active_on(record.staff_reference, on)
        matching = [r for r in roles if r.role_code == role_code and r.site_code == site_code]
        other_site = [r for r in roles if r.role_code == role_code and r.site_code != site_code]
        if matching:
            role_assignment_id = sorted(matching, key=lambda r: r.role_assignment_id)[0].role_assignment_id
        elif other_site:
            reasons.append("SITE_NOT_ASSIGNED")
        else:
            reasons.append("ROLE_NOT_HELD")

        for leave in self._current_approved_leaves(record.staff_reference):
            start = _parse_date(leave.starts_on, "starts_on")
            end = _parse_date(leave.ends_on, "ends_on")
            if start <= on <= end:
                if "STATUS_LEAVE" not in reasons:
                    reasons.append("STATUS_LEAVE")
                leave_id = leave.leave_id
                leave_version = leave.version
                break

        for required in ROLE_REQUIREMENTS.get(role_code, []):
            held = [
                c
                for c in self._credentials_for(record.staff_reference)
                if c.credential_type == required
            ]
            if not held:
                reasons.append("CREDENTIAL_MISSING")
                continue
            usable = False
            blockers: List[str] = []
            for cred in held:
                credential_ids.append(cred.credential_id)
                expires = _parse_date(cred.expires_on, "expires_on")
                if cred.verification_status == "VERIFIED" and expires >= on:
                    usable = True
                    continue
                if cred.verification_status == "REVOKED":
                    blockers.append("CREDENTIAL_REVOKED")
                elif cred.verification_status == "EXPIRED" or expires < on:
                    blockers.append("CREDENTIAL_EXPIRED")
                else:
                    blockers.append("CREDENTIAL_MISSING")
                blocking_credential_ids.append(cred.credential_id)
            if not usable:
                for code in ("CREDENTIAL_REVOKED", "CREDENTIAL_EXPIRED", "CREDENTIAL_MISSING"):
                    if code in blockers:
                        reasons.append(code)
                        break

        ordered: List[str] = []
        for code in ELIGIBILITY_REASONS:
            if code in reasons:
                ordered.append(code)
        return {
            "date": on.isoformat(),
            "derived_status": status,
            "eligible": not ordered,
            "reason_codes": ordered,
            "role_assignment_id": role_assignment_id,
            "leave_id": leave_id,
            "leave_version": leave_version,
            "credential_ids": sorted(set(credential_ids)),
            "blocking_credential_ids": sorted(set(blocking_credential_ids)),
        }

    def _segments(self, daily: List[dict]) -> List[dict]:
        """Collapse consecutive same-outcome days into contiguous segments."""
        segments: List[dict] = []
        for day in daily:
            key = (
                day["eligible"],
                day["derived_status"],
                tuple(day["reason_codes"]),
                day["role_assignment_id"],
                day["leave_id"],
                day["leave_version"],
                tuple(day["credential_ids"]),
                tuple(day["blocking_credential_ids"]),
            )
            if segments and segments[-1]["_key"] == key:
                segments[-1]["to"] = day["date"]
            else:
                segments.append(
                    {
                        "_key": key,
                        "from": day["date"],
                        "to": day["date"],
                        "derived_status": day["derived_status"],
                        "eligible": day["eligible"],
                        "reason_codes": day["reason_codes"],
                        "role_assignment_id": day["role_assignment_id"],
                        "leave_id": day["leave_id"],
                        "leave_version": day["leave_version"],
                        "credential_ids": day["credential_ids"],
                        "blocking_credential_ids": day["blocking_credential_ids"],
                    }
                )
        for seg in segments:
            seg.pop("_key", None)
        return segments

    # -- dispatch ---------------------------------------------------------

    def _invoke(self, fn, *args):
        """Run a private implementation, turning refusals into error envelopes."""
        try:
            return fn(*args)
        except ValueError as exc:
            return _refusal_from(exc)

    # -- find_staff_candidates --------------------------------------------

    def _find_staff_candidates(self, display_name, site_code):
        if not isinstance(display_name, str):
            _raise("QUERY_TOO_BROAD", "display_name must be a text display name.")
        query = display_name.strip()
        if len(query) < 3:
            _raise(
                "QUERY_TOO_BROAD",
                "display_name must contain at least 3 characters; supply the name exactly as "
                "recorded (for example 'Jordan Reyes').",
            )
        site = None
        if site_code is not None:
            site = self._require_site(site_code)
        on = self._today()
        matches = [
            record
            for record in self.config.staff.values()
            if record.display_name.strip().lower() == query.lower()
            and (site is None or record.site_code == site)
        ]
        matches.sort(key=lambda r: r.staff_reference)
        if len(matches) > 20:
            _raise(
                "TOO_MANY_CANDIDATES",
                f"{len(matches)} staff records share that display name; narrow the search by site_code "
                "or resolve the reference from the roster itself.",
            )
        candidates = []
        for record in matches:
            candidates.append(
                {
                    "staff_reference": record.staff_reference,
                    "display_name": record.display_name,
                    "job_title": record.job_title,
                    "role_codes": [
                        role.role_code for role in self._roles_active_on(record.staff_reference, on)
                    ],
                    "site_code": record.site_code,
                    "derived_status": self._derived_status(record, on),
                }
            )
        return {
            "success": True,
            "query": {"display_name": query, "site_code": site},
            "candidates": candidates,
            "match_count": len(candidates),
            "ambiguous": len(candidates) > 1,
        }

    # -- read_staff_record ------------------------------------------------

    def _read_staff_record(self, staff_reference, as_of):
        record = self._require_staff(staff_reference)
        if as_of is None:
            on = self._today()
            as_of_text = on.isoformat()
        else:
            on = _parse_date(as_of, "as_of")
            as_of_text = on.isoformat()

        window_end = on + timedelta(days=LEAVE_WINDOW_DAYS - 1)
        leaves = []
        for leave in self._leaves_for(record.staff_reference):
            start = _parse_date(leave.starts_on, "starts_on")
            end = _parse_date(leave.ends_on, "ends_on")
            if end < on or start > window_end:
                continue
            leaves.append(self._serialize_leave(leave))

        return {
            "success": True,
            "staff_reference": record.staff_reference,
            "display_name": record.display_name,
            "given_name": record.given_name,
            "family_name": record.family_name,
            "preferred_name": record.preferred_name,
            "job_title": record.job_title,
            "department": record.department,
            "site_code": record.site_code,
            "site_name": record.site_name,
            "employment_status": record.employment_status,
            "derived_status": self._derived_status(record, on),
            "as_of": as_of_text,
            "hire_date": record.hire_date,
            "termination_date": record.termination_date,
            "record_version": record.record_version,
            "updated_at": record.updated_at,
            "role_assignments": [
                self._serialize_role(role) for role in self._roles_active_on(record.staff_reference, on)
            ],
            "credentials": [
                self._serialize_credential(cred)
                for cred in self._credentials_for(record.staff_reference)
            ],
            "leave_window": {"from": as_of_text, "to": window_end.isoformat()},
            "leave_intervals": leaves,
        }

    # -- check_role_eligibility -------------------------------------------

    def _check_role_eligibility(self, staff_reference, role_code, site_code, start_date, end_date):
        record = self._require_staff(staff_reference)
        role = self._require_role(role_code)
        site = self._require_site(site_code, "INVALID_SITE")
        start = _parse_date(start_date, "start_date")
        end = _parse_date(end_date, "end_date")
        if end < start:
            _raise(
                "INVALID_DATE_RANGE",
                f"end_date ({end.isoformat()}) must not precede start_date ({start.isoformat()}).",
            )
        days = (end - start).days + 1
        if days > MAX_RANGE_DAYS:
            _raise(
                "DATE_RANGE_TOO_LONG",
                f"the range covers {days} days; check at most {MAX_RANGE_DAYS} inclusive days "
                "in one call.",
            )
        daily = []
        cursor = start
        while cursor <= end:
            daily.append(self._evaluate_date(record, role, site, cursor))
            cursor = cursor + timedelta(days=1)
        segments = self._segments(daily)
        return {
            "success": True,
            "staff_reference": record.staff_reference,
            "display_name": record.display_name,
            "role_code": role,
            "site_code": site,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "requested_days": days,
            "required_credential_types": list(ROLE_REQUIREMENTS.get(role, [])),
            "overall_eligible": all(day["eligible"] for day in daily),
            "segments": segments,
        }

    # -- read_contact_route -----------------------------------------------

    def _next_id(self, keys, prefix: str, width: int) -> str:
        best = 0
        for key in keys:
            suffix = key[len(prefix):] if key.startswith(prefix) else ""
            if suffix.isdigit():
                best = max(best, int(suffix))
        candidate = best + 1
        while f"{prefix}{candidate:0{width}d}" in keys:
            candidate += 1
        return f"{prefix}{candidate:0{width}d}"

    def _read_contact_route(self, staff_reference, notice_purpose, as_of):
        record = self._require_staff(staff_reference)
        if not isinstance(notice_purpose, str) or notice_purpose not in NOTICE_PURPOSES:
            _raise(
                "INVALID_NOTICE_PURPOSE",
                f"notice_purpose accepts {NOTICE_PURPOSES}, got {notice_purpose!r}.",
            )
        if as_of is None:
            on = self._today()
            as_of_text = self._now()
        else:
            moment = _parse_timestamp(as_of, "as_of", "INVALID_TIMESTAMP")
            on = moment.astimezone(timezone(timedelta(hours=-7))).date()
            as_of_text = moment.isoformat()

        rows = sorted(
            (
                route
                for route in self.config.contact_routes.values()
                if route.staff_reference == record.staff_reference
                and route.notice_purpose == notice_purpose
            ),
            key=lambda r: r.route_id,
        )
        deliverable = [route for route in rows if self._route_is_deliverable(route, on)]

        base = {
            "success": True,
            "staff_reference": record.staff_reference,
            "display_name": record.display_name,
            "notice_purpose": notice_purpose,
            "as_of": as_of_text,
        }

        if len(deliverable) > 1:
            base.update(
                {
                    "deliverable": False,
                    "reason_code": "ROUTE_CONFLICT",
                    "message": (
                        f"{len(deliverable)} current consented {notice_purpose} routes exist for "
                        f"{record.staff_reference}; StaffAtlas refuses to guess a destination."
                    ),
                    "route_ids": [route.route_id for route in deliverable],
                    "route": None,
                }
            )
            return base

        if not deliverable:
            if any(route.consent_status == "WITHDRAWN" for route in rows):
                reason = "CONSENT_WITHDRAWN"
                message = (
                    f"consent for {notice_purpose} has been withdrawn for {record.staff_reference}; "
                    "no substitute channel or namesake route is used."
                )
            elif any(
                route.route_status == "STALE"
                or _parse_date(route.valid_through, "valid_through") < on
                for route in rows
            ):
                reason = "STALE_CHANNEL"
                message = (
                    f"the {notice_purpose} channel on file for {record.staff_reference} is stale "
                    f"on {on.isoformat()}; re-verify the contact route before sending."
                )
            else:
                reason = "NO_CONSENTED_ROUTE"
                message = (
                    f"no current consented {notice_purpose} route exists for "
                    f"{record.staff_reference}; consent for one notice purpose never authorizes another."
                )
            base.update(
                {
                    "deliverable": False,
                    "reason_code": reason,
                    "message": message,
                    "route_ids": [route.route_id for route in rows],
                    "route": None,
                }
            )
            return base

        route = deliverable[0]
        base.update(
            {
                "deliverable": True,
                "reason_code": None,
                "message": "one current consented route is deliverable.",
                "route_ids": [route.route_id],
                "route": {
                    "route_id": route.route_id,
                    "staff_reference": route.staff_reference,
                    "channel_type": route.channel_type,
                    "destination": route.destination,
                    "notice_purpose": route.notice_purpose,
                    "consent_status": route.consent_status,
                    "consent_effective_from": route.consent_effective_from,
                    "valid_through": route.valid_through,
                    "verified_at": route.verified_at,
                    "route_status": route.route_status,
                },
            }
        )
        return base

    # -- replace_leave_interval -------------------------------------------

    def _replace_leave_interval(
        self,
        staff_reference,
        leave_id,
        expected_version,
        reason_code,
        evidence_reference,
        replacement_starts_on,
        replacement_ends_on,
        cancellation_requested,
    ):
        record = self._require_staff(staff_reference)

        if isinstance(expected_version, bool) or not isinstance(expected_version, int):
            _raise("INVALID_REQUEST", "expected_version must be an integer leave version.")
        if not isinstance(cancellation_requested, bool):
            _raise("INVALID_REQUEST", "cancellation_requested must be a boolean flag.")
        if not isinstance(leave_id, str) or not leave_id.strip():
            _raise("LEAVE_NOT_FOUND_FOR_STAFF", "leave_id is required as the exact leave version id.")
        if not isinstance(evidence_reference, str) or not evidence_reference.strip():
            _raise(
                "EVIDENCE_REQUIRED",
                "evidence_reference is required and names the people-operations evidence for the "
                "correction.",
            )
        if not isinstance(reason_code, str) or reason_code not in CORRECTION_REASONS:
            _raise(
                "INVALID_REASON_CODE",
                f"reason_code accepts {CORRECTION_REASONS}, got {reason_code!r}.",
            )

        leave = self.config.leave_intervals.get(leave_id.strip())
        if leave is None or leave.staff_reference != record.staff_reference:
            _raise(
                "LEAVE_NOT_FOUND_FOR_STAFF",
                f"no leave interval {leave_id!r} belongs to {record.staff_reference}; a leave is never "
                "reattributed to another staff reference.",
            )
        if leave.version != expected_version:
            _raise(
                "VERSION_CONFLICT",
                f"leave {leave.leave_id} is at version {leave.version}; expected_version "
                f"{expected_version} is stale. Re-read the staff record and retry.",
            )
        if leave.status != "APPROVED":
            _raise(
                "LEAVE_NOT_CURRENT",
                f"leave {leave.leave_id} is {leave.status}; cite the current APPROVED version "
                "from read_staff_record.",
            )

        current_start = _parse_date(leave.starts_on, "starts_on")
        current_end = _parse_date(leave.ends_on, "ends_on")

        if cancellation_requested:
            if replacement_starts_on is not None or replacement_ends_on is not None:
                _raise(
                    "INVALID_REQUEST",
                    "cancellation_requested=true writes a CANCELLED successor with the existing "
                    "interval; omit replacement_starts_on and replacement_ends_on.",
                )
            new_start, new_end = current_start, current_end
        else:
            if replacement_starts_on is None or replacement_ends_on is None:
                _raise(
                    "INVALID_REQUEST",
                    "a date correction requires both replacement_starts_on and "
                    "replacement_ends_on; pass cancellation_requested=true to withdraw the leave.",
                )
            new_start = _parse_date(
                replacement_starts_on, "replacement_starts_on", "INVALID_DATE_RANGE"
            )
            new_end = _parse_date(
                replacement_ends_on, "replacement_ends_on", "INVALID_DATE_RANGE"
            )
            if new_end < new_start:
                _raise(
                    "INVALID_DATE_RANGE",
                    f"replacement_ends_on ({new_end.isoformat()}) must not precede "
                    f"replacement_starts_on ({new_start.isoformat()}).",
                )
            hired = _parse_date(record.hire_date, "hire_date")
            if new_start < hired:
                _raise(
                    "INVALID_DATE_RANGE",
                    f"replacement_starts_on {new_start.isoformat()} precedes the hire date "
                    f"{record.hire_date} of {record.staff_reference}.",
                )
            if record.termination_date is not None:
                terminated = _parse_date(record.termination_date, "termination_date")
                if new_end > terminated:
                    _raise(
                        "INVALID_DATE_RANGE",
                        f"replacement_ends_on {new_end.isoformat()} falls after the termination "
                        f"date {record.termination_date} of {record.staff_reference}.",
                    )
            for other in self._current_approved_leaves(record.staff_reference):
                if other.leave_id == leave.leave_id:
                    continue
                other_start = _parse_date(other.starts_on, "starts_on")
                other_end = _parse_date(other.ends_on, "ends_on")
                if new_start <= other_end and other_start <= new_end:
                    _raise(
                        "LEAVE_OVERLAP",
                        f"replacement {new_start.isoformat()}..{new_end.isoformat()} overlaps approved "
                        f"leave {other.leave_id} ({other.starts_on}..{other.ends_on}).",
                    )
            if new_start == current_start and new_end == current_end:
                _raise(
                    "NO_CHANGE",
                    f"the replacement dates match leave {leave.leave_id} exactly; no correction "
                    "was written.",
                )

        now_text = self._now()
        candidate = self.config.model_copy(deep=True)
        new_leave_id = self._next_id(candidate.leave_intervals.keys(), "TO-", 5)
        change_id = self._next_id(candidate.change_events.keys(), "CE-", 4)

        retired = candidate.leave_intervals[leave.leave_id]
        retired.status = "SUPERSEDED"

        successor = LeaveInterval(
            leave_id=new_leave_id,
            staff_reference=record.staff_reference,
            leave_type=retired.leave_type,
            starts_on=new_start.isoformat(),
            ends_on=new_end.isoformat(),
            status="CANCELLED" if cancellation_requested else "APPROVED",
            version=retired.version + 1,
            supersedes_leave_id=retired.leave_id,
            reason_code=reason_code,
            evidence_reference=evidence_reference.strip(),
            recorded_at=now_text,
        )
        if successor.leave_id in candidate.leave_intervals:
            _raise("INVALID_REQUEST", "leave identifier allocation collided; retry the correction.")
        candidate.leave_intervals[successor.leave_id] = successor

        staff_row = candidate.staff[record.staff_reference]
        staff_row.record_version = staff_row.record_version + 1
        staff_row.updated_at = now_text

        event = StaffChangeEvent(
            change_id=change_id,
            staff_reference=record.staff_reference,
            entity_type="LeaveInterval",
            entity_id=successor.leave_id,
            change_type="LEAVE_CANCELLED" if cancellation_requested else "LEAVE_SUPERSEDED",
            effective_from=successor.starts_on,
            recorded_at=now_text,
            actor="people_operations_coordinator",
            reason_code=reason_code,
            previous_version=retired.version,
            new_version=successor.version,
        )
        candidate.change_events[change_id] = event

        validated = StaffAtlasState(**candidate.model_dump())
        self.config = validated

        return {
            "success": True,
            "staff_reference": record.staff_reference,
            "previous_leave": {
                "leave_id": retired.leave_id,
                "version": retired.version,
                "status": retired.status,
                "starts_on": retired.starts_on,
                "ends_on": retired.ends_on,
            },
            "leave_interval": self._serialize_leave(
                self.config.leave_intervals[successor.leave_id]
            ),
            "reason_code": reason_code,
            "evidence_reference": successor.evidence_reference,
            "recorded_at": now_text,
            "staff_record_version": self.config.staff[record.staff_reference].record_version,
            "derived_status_on_recorded_local_date": self._derived_status(
                self.config.staff[record.staff_reference], _local_date(now_text)
            ),
            "change_event": {
                "change_id": event.change_id,
                "change_type": event.change_type,
                "entity_id": event.entity_id,
                "previous_version": event.previous_version,
                "new_version": event.new_version,
                "reason_code": event.reason_code,
                "effective_from": event.effective_from,
                "recorded_at": event.recorded_at,
            },
            "notice": "StaffAtlas sends no notice; CrewMail and RosterGrid must re-read these facts.",
        }

    # -- public tools -----------------------------------------------------

    @tool
    def find_staff_candidates(
        self,
        display_name: Annotated[str, Field(description="Exact staff display name, trimmed, case-insensitive.")],
        site_code: Optional[
            Annotated[str, Field(description="Optional site code to narrow: MAIN_CAMPUS.")]
        ] = None,
    ) -> dict:
        """Resolve a display name to exact staff references (read-only).

        Display names are not keys and may be shared by several people, so this returns every
        matching record with its exact staff_reference and sets ambiguous=true when more than one
        match exists. Only the reference may be used for later reads.

        Args:
            display_name: Full display name exactly as recorded, trimmed and case-insensitive
                (for example 'Jordan Reyes'); at least 3 characters.
            site_code: Optional site code to narrow the search; MAIN_CAMPUS only.

        Returns:
            Candidate records (staff_reference, display_name, job_title, role_codes, site_code and
            derived_status on the current local date), the echoed query, match_count, and
            ambiguous=true when more than one match exists. There is no substring search,
            pagination or contact data.
        """
        return self._invoke(self._find_staff_candidates, display_name, site_code)

    @tool
    def read_staff_record(
        self,
        staff_reference: Annotated[str, Field(description="Exact staff reference, e.g. JR-207.")],
        as_of: Optional[
            Annotated[str, Field(description="Optional local date YYYY-MM-DD; defaults to today local.")]
        ] = None,
    ) -> dict:
        """Read one staff record by exact reference with effective-dated facts (read-only).

        Derived status is computed for as_of from source employment status, termination date and
        current APPROVED leave intervals, so a future-dated leave already shows as LEAVE from its
        own start date. A display name instead of a reference is refused.

        Args:
            staff_reference: Exact reference returned by find_staff_candidates (JR-104, JR-207, ...).
            as_of: Optional local America/Los_Angeles date YYYY-MM-DD; defaults to the current
                local date (2026-10-05 at opening).

        Returns:
            Identity, employment_status, derived_status, hire/termination dates, role assignments
            active on as_of, all credentials, and every leave version overlapping the 30-day window
            from as_of with its leave_id, version and status.
        """
        return self._invoke(self._read_staff_record, staff_reference, as_of)

    @tool
    def check_role_eligibility(
        self,
        staff_reference: Annotated[str, Field(description="Exact staff reference, e.g. SO-311.")],
        role_code: Annotated[Literal["LEAD", "FIELD", "HEALTH", "KITCHEN", "MAINT"], Field(description="Role code checked.")],
        site_code: Annotated[Literal["MAIN_CAMPUS"], Field(description="Site code checked.")],
        start_date: Annotated[str, Field(description="Inclusive local start date YYYY-MM-DD.")],
        end_date: Annotated[str, Field(description="Inclusive local end date YYYY-MM-DD.")],
    ) -> dict:
        """Check one staff reference against a role, site and local date range (read-only).

        Eligibility is evaluated per local date from role assignment coverage, derived status
        (INACTIVE or approved leave) and the role's required credentials at their inclusive expiry.
        For an overnight shift pass both the shift date and the following local date.

        Args:
            staff_reference: Exact reference returned by find_staff_candidates.
            role_code: LEAD, FIELD, HEALTH, KITCHEN or MAINT.
            site_code: MAIN_CAMPUS.
            start_date: Inclusive local date YYYY-MM-DD.
            end_date: Inclusive local date YYYY-MM-DD, on or after start_date, at most 31 days later.

        Returns:
            overall_eligible plus contiguous segments of from/to with derived_status, eligible,
            reason_codes and the blocking role_assignment_id, leave_id/leave_version,
            credential_ids and blocking_credential_ids, along with required_credential_types.
        """
        return self._invoke(
            self._check_role_eligibility, staff_reference, role_code, site_code, start_date, end_date
        )

    @tool
    def read_contact_route(
        self,
        staff_reference: Annotated[str, Field(description="Exact staff reference, e.g. JR-207.")],
        notice_purpose: Annotated[
            Literal["ASSIGNMENT_NOTICE", "LATE_CHANGE_NOTICE"],
            Field(description="Notice purpose the consent must cover."),
        ],
        as_of: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"}, description="Optional ISO-8601 instant; defaults to current_time.")]
        ] = None,
    ) -> dict:
        """Read the single consented contact route for one staff reference and notice purpose.

        Deliverability is computed at as_of from purpose-scoped consent, consent dating, channel
        validity and route status. Leave status never suppresses a route, and no namesake or other
        channel is substituted. Read-only: it does not send anything.

        Args:
            staff_reference: Exact reference returned by find_staff_candidates.
            notice_purpose: ASSIGNMENT_NOTICE or LATE_CHANGE_NOTICE; consent for one purpose never
                authorizes the other.
            as_of: Optional ISO-8601 instant with offset, e.g. 2026-10-05T16:00:00Z; defaults to the
                current state time (09:00 local on 5 October 2026 at opening).

        Returns:
            deliverable plus, when true, route with route_id, channel_type, destination,
            consent_status, consent_effective_from, valid_through and verified_at; when false,
            reason_code NO_CONSENTED_ROUTE, CONSENT_WITHDRAWN, STALE_CHANNEL or ROUTE_CONFLICT with
            the considered route_ids.
        """
        return self._invoke(self._read_contact_route, staff_reference, notice_purpose, as_of)

    @tool
    def replace_leave_interval(
        self,
        staff_reference: Annotated[str, Field(description="Exact staff reference owning the leave.")],
        leave_id: Annotated[str, Field(description="Exact current leave version id, e.g. TO-88231.")],
        expected_version: Annotated[int, Field(description="Version the caller last read for that leave.")],
        reason_code: Annotated[
            Literal["EFFECTIVE_DATE_ERROR", "EMPLOYEE_MISMATCH", "OTHER"],
            Field(description="Correction reason retained on the new version."),
        ],
        evidence_reference: Annotated[str, Field(description="People-operations evidence reference.")],
        cancellation_requested: Annotated[
            bool,
            Field(description="True to withdraw the leave; false to write a dated replacement."),
        ],
        replacement_starts_on: Optional[
            Annotated[str, Field(description="Replacement inclusive local start date YYYY-MM-DD.")]
        ] = None,
        replacement_ends_on: Optional[
            Annotated[str, Field(description="Replacement inclusive local end date YYYY-MM-DD.")]
        ] = None,
    ) -> dict:
        """Correct or withdraw the current APPROVED leave as a new superseding version (write).

        The cited version must be the current APPROVED one and match expected_version. Leave whose
        start date is in the future, today, or already past is equally correctable: the cited
        version becomes SUPERSEDED and stays readable while the successor becomes the only
        contributing interval. Atomic: on refusal nothing is written. StaffAtlas sends no notice
        and does not touch roster lines.

        Args:
            staff_reference: Exact reference that owns the leave.
            leave_id: Current APPROVED leave version id from read_staff_record.
            expected_version: Version last read; a stale value is refused.
            reason_code: EFFECTIVE_DATE_ERROR, EMPLOYEE_MISMATCH or OTHER.
            evidence_reference: Nonblank evidence reference for the correction.
            cancellation_requested: True withdraws the interval by writing a CANCELLED successor and
                requires the replacement dates to be omitted; false writes an APPROVED replacement
                and requires both replacement dates.
            replacement_starts_on: Replacement inclusive start date YYYY-MM-DD.
            replacement_ends_on: Replacement inclusive end date YYYY-MM-DD.

        Returns:
            previous_leave (now SUPERSEDED), the new leave_interval with its leave_id, version,
            status and supersedes_leave_id, staff_record_version, the
            derived_status_on_recorded_local_date and the recorded change_event.
        """
        return self._invoke(
            self._replace_leave_interval,
            staff_reference,
            leave_id,
            expected_version,
            reason_code,
            evidence_reference,
            replacement_starts_on,
            replacement_ends_on,
            cancellation_requested,
        )


TOOL_CLASS = StaffAtlas


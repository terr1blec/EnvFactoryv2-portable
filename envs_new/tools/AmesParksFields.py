"""City of Ames Parks and Recreation athletic-field permit desk for Ames Soccer Complex.

The permit officer imports versioned Prairie Cup field-permit applications, drafts and
issues versioned permit decisions (allocation, hours, conditions, denial, revocation)
and reads the facility, field and fee reference rows. The desk decides nothing about
schedules, referees, eligibility or clinical matters.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

import pydantic
from pydantic import BaseModel

from src.utils.decorator import tool


OPENING_TIME = "2026-07-20T14:00:00+00:00"

_DECISIONS = ("APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "REVOKED")
_LIVE_DECISIONS = ("APPROVED", "APPROVED_WITH_CONDITIONS")
_REQUEST_STATUSES = ("SUBMITTED", "WITHDRAWN")

_TIME_RE = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal carrying the desk's error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


def _non_blank_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_TYPE", f"{field} must be a JSON string.", field)
    if not value.strip():
        raise _Refusal("INVALID_VALUE", f"{field} must not be blank.", field)
    return value


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_TYPE", f"{field} must be a JSON integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_VALUE", f"{field} must be at least {minimum}.", field)
    return value


def _as_str_list(value, field: str, allow_empty: bool = True, require_unique: bool = False) -> List[str]:
    if not isinstance(value, list):
        raise _Refusal("INVALID_TYPE", f"{field} must be a JSON array of strings.", field)
    out: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise _Refusal("INVALID_TYPE", f"{field} must contain only strings.", field)
        if not item.strip():
            raise _Refusal("INVALID_VALUE", f"{field} must not contain blank strings.", field)
        out.append(item)
    if require_unique and len(set(out)) != len(out):
        raise _Refusal("INVALID_VALUE", f"{field} must not contain duplicate values.", field)
    if not allow_empty and not out:
        raise _Refusal("INVALID_VALUE", f"{field} must contain at least one value.", field)
    return out


def _parse_local_minutes(value, field: str) -> int:
    if not isinstance(value, str) or not _TIME_RE.match(value):
        raise _Refusal(
            "INVALID_LOCAL_TIME",
            f"{field} must be a 24-hour local HH:MM time with no offset, such as 07:00.",
            field,
        )
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def _parse_event_date(value, field: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal("INVALID_DATE", f"{field} must be a YYYY-MM-DD date.", field)
    try:
        date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} value {value!r} is not a real calendar date.", field)
    return value


def _parse_utc(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-07-20T14:00:00Z.",
            field,
        )
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} value {value!r} is not an ISO 8601 timestamp; use a UTC instant such as 2026-07-20T14:00:00Z.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be UTC, with a trailing Z or +00:00 offset.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _pagination(limit: int, offset: int) -> Tuple[int, int]:
    checked_limit = _as_int(limit, "limit", 1)
    if checked_limit > 200:
        raise _Refusal("INVALID_VALUE", "limit must be between 1 and 200.", "limit")
    checked_offset = _as_int(offset, "offset", 0)
    return checked_limit, checked_offset


def _application_wire(record: "FieldPermitApplication") -> dict:
    return {
        "application_id": record.application_id,
        "application_version": record.application_version,
        "event_id": record.event_id,
        "facility_code": record.facility_code,
        "field_codes": list(record.field_codes),
        "event_dates": list(record.event_dates),
        "daily_start_local": record.daily_start_local,
        "daily_end_local": record.daily_end_local,
        "expected_attendance_per_day": record.expected_attendance_per_day,
        "certificate_of_insurance_ref": record.certificate_of_insurance_ref,
        "request_status": record.request_status,
        "submitted_at": record.submitted_at,
    }


def _permit_wire(record: "FieldPermitDecision") -> dict:
    return {
        "permit_id": record.permit_id,
        "permit_version": record.permit_version,
        "application_id": record.application_id,
        "application_version": record.application_version,
        "decision": record.decision,
        "allocated_field_codes": list(record.allocated_field_codes),
        "approved_start_local": record.approved_start_local,
        "approved_end_local": record.approved_end_local,
        "conditions": list(record.conditions),
        "denial_reason": record.denial_reason,
        "permit_fee_cents": record.permit_fee_cents,
        "issued_at": record.issued_at,
    }


def _draft_wire(record: "PermitDecisionDraft") -> dict:
    return {
        "draft_id": record.draft_id,
        "permit_id": record.permit_id,
        "application_id": record.application_id,
        "application_version": record.application_version,
        "decision": record.decision,
        "allocated_field_codes": list(record.allocated_field_codes),
        "approved_start_local": record.approved_start_local,
        "approved_end_local": record.approved_end_local,
        "conditions": list(record.conditions),
        "denial_reason": record.denial_reason,
        "permit_fee_cents": record.permit_fee_cents,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
    }


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------


class Facility(BaseModel):
    """The single permitted facility and its public operating window."""

    facility_code: str = pydantic.Field(
        default="AMES-SOCCER-COMPLEX",
        description="Facility code used verbatim on every application and decision.",
    )
    name: str = pydantic.Field(default="Ames Soccer Complex", description="Facility display name.")
    city: str = pydantic.Field(default="Ames", description="Municipality.")
    state: str = pydantic.Field(default="Iowa", description="State.")
    country: str = pydantic.Field(default="United States", description="Country.")
    time_zone: str = pydantic.Field(
        default="America/Chicago",
        description="IANA time zone that governs every event date and local HH:MM time of day.",
    )
    public_open_local: str = pydantic.Field(
        default="06:00", description="Earliest local start HH:MM a permit may approve."
    )
    public_close_local: str = pydantic.Field(
        default="22:30", description="Latest local end HH:MM a permit may approve."
    )
    active: bool = pydantic.Field(
        default=True, description="True while the facility may receive new permit decisions."
    )


class Field(BaseModel):
    """One field in the facility inventory; the allocation and conflict key."""

    field_code: str = pydantic.Field(default="AME-F1", description="Field code such as AME-F1.")
    facility_code: str = pydantic.Field(
        default="AMES-SOCCER-COMPLEX", description="Facility that owns the field."
    )
    sort_order: int = pydantic.Field(
        default=1, ge=1, description="Display and conflict ordering of the field within the facility."
    )
    status: Literal["ACTIVE", "CLOSED"] = pydantic.Field(
        default="ACTIVE", description="ACTIVE fields may be allocated; CLOSED fields may not."
    )


class FeeScheduleRate(BaseModel):
    """Local advisory rate the officer uses to price a field-day allocation."""

    rate_code: str = pydantic.Field(
        default="TOURNAMENT_FIELD_DAY", description="Rate code, TOURNAMENT_FIELD_DAY."
    )
    unit: Literal["FIELD_DAY"] = pydantic.Field(
        default="FIELD_DAY", description="Rate unit; the rate is charged per field per event date."
    )
    rate_cents: int = pydantic.Field(
        default=40000, ge=0, description="Rate in integer USD cents per field-day."
    )
    active_year_start: int = pydantic.Field(
        default=2026, ge=2000, description="First calendar year the rate applies to."
    )
    active_year_end: int = pydantic.Field(
        default=2026, ge=2000, description="Last calendar year the rate applies to."
    )


class FieldPermitApplication(BaseModel):
    """A received tournament application version, stored verbatim and never edited locally."""

    application_id: str = pydantic.Field(description="Tournament-owned business ID; identity excludes version.")
    application_version: int = pydantic.Field(ge=1, description="Received version; the highest received version is current.")
    event_id: str = pydantic.Field(description="Tournament event ID, such as PCC-2026.")
    facility_code: str = pydantic.Field(description="Requested facility code, AMES-SOCCER-COMPLEX.")
    field_codes: List[str] = pydantic.Field(description="Requested field codes; non-empty, unique, from the inventory.")
    event_dates: List[str] = pydantic.Field(description="Requested YYYY-MM-DD dates; non-empty and unique.")
    daily_start_local: str = pydantic.Field(description="Requested local start HH:MM in America/Chicago.")
    daily_end_local: str = pydantic.Field(description="Requested local end HH:MM, after the start.")
    expected_attendance_per_day: int = pydantic.Field(ge=0, description="Persons expected per event date.")
    certificate_of_insurance_ref: str = pydantic.Field(description="Non-blank certificate-of-insurance reference.")
    request_status: Literal["SUBMITTED", "WITHDRAWN"] = pydantic.Field(
        description="SUBMITTED or WITHDRAWN; WITHDRAWN is terminal."
    )
    submitted_at: str = pydantic.Field(description="Source submission instant, ISO 8601 UTC.")
    received_at: str = pydantic.Field(description="Desk receipt instant, ISO 8601 UTC; internal ordering only.")


class FieldPermitDecision(BaseModel):
    """One issued permit version: the object exported to the tournament."""

    permit_id: str = pydantic.Field(description="Desk-assigned PRM-2026-NNNN business ID; identity excludes version.")
    permit_version: int = pydantic.Field(ge=1, description="Version of this permit object; first export is 1.")
    application_id: str = pydantic.Field(description="Application business ID named by this decision.")
    application_version: int = pydantic.Field(ge=1, description="Exact application version this decision answers.")
    decision: Literal["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "REVOKED"] = pydantic.Field(
        description="APPROVED and APPROVED_WITH_CONDITIONS are live; DENIED and REVOKED are terminal."
    )
    allocated_field_codes: List[str] = pydantic.Field(description="Allocated field codes; empty on DENIED.")
    approved_start_local: str = pydantic.Field(description="Local daily start HH:MM applied to every event date.")
    approved_end_local: str = pydantic.Field(description="Local daily end HH:MM, after the start.")
    conditions: List[str] = pydantic.Field(description="Free-text conditions; non-empty only on APPROVED_WITH_CONDITIONS.")
    denial_reason: Optional[str] = pydantic.Field(default=None, description="Non-blank only on DENIED; null otherwise.")
    permit_fee_cents: int = pydantic.Field(ge=0, description="USD integer cents assessed; 0 on DENIED.")
    issued_at: str = pydantic.Field(description="Issuance instant, ISO 8601 UTC.")


class PermitDecisionDraft(BaseModel):
    """A local, mutable proposed decision that the tournament cannot see until it is exported."""

    draft_id: str = pydantic.Field(description="Desk-assigned DFT-2026-NNNN local identifier.")
    permit_id: Optional[str] = pydantic.Field(
        default=None, description="Existing live permit to amend or revoke; null for a new permit object."
    )
    application_id: str = pydantic.Field(description="Received application business ID targeted by the draft.")
    application_version: int = pydantic.Field(ge=1, description="Received application version targeted by the draft.")
    decision: Literal["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "REVOKED"] = pydantic.Field(
        description="Proposed decision enum."
    )
    allocated_field_codes: List[str] = pydantic.Field(description="Proposed field allocation.")
    approved_start_local: str = pydantic.Field(description="Proposed local daily start HH:MM.")
    approved_end_local: str = pydantic.Field(description="Proposed local daily end HH:MM.")
    conditions: List[str] = pydantic.Field(description="Proposed free-text conditions.")
    denial_reason: Optional[str] = pydantic.Field(default=None, description="Proposed denial reason, or null.")
    permit_fee_cents: int = pydantic.Field(ge=0, description="Proposed USD integer-cent fee assessment.")
    created_at: str = pydantic.Field(description="Draft creation instant, ISO 8601 UTC.")
    updated_at: str = pydantic.Field(description="Draft last replacement instant, ISO 8601 UTC.")


def _default_field_inventory() -> Dict[str, Field]:
    return {
        "AME-F%d" % index: Field(
            field_code="AME-F%d" % index,
            facility_code="AMES-SOCCER-COMPLEX",
            sort_order=index,
            status="ACTIVE",
        )
        for index in range(1, 7)
    }


def _default_fee_schedule() -> Dict[str, FeeScheduleRate]:
    rate = FeeScheduleRate()
    return {rate.rate_code: rate}


def _default_applications() -> Dict[str, FieldPermitApplication]:
    application = FieldPermitApplication(
        application_id="FPA-2026-0031",
        application_version=1,
        event_id="PCC-2026",
        facility_code="AMES-SOCCER-COMPLEX",
        field_codes=["AME-F1", "AME-F2", "AME-F3", "AME-F4", "AME-F5", "AME-F6"],
        event_dates=["2026-07-24", "2026-07-25", "2026-07-26"],
        daily_start_local="07:00",
        daily_end_local="20:00",
        expected_attendance_per_day=2400,
        certificate_of_insurance_ref="COI-2026-0114",
        request_status="SUBMITTED",
        submitted_at="2026-07-17T16:30:00Z",
        received_at=OPENING_TIME,
    )
    return {"FPA-2026-0031#v1": application}


class MainModel(BaseModel):
    """Complete desk state, loadable from an empty dict."""

    current_time: str = pydantic.Field(
        default=OPENING_TIME, description="Desk clock, ISO 8601 UTC; tools read it and never advance it."
    )
    facility: Facility = pydantic.Field(
        default_factory=Facility, description="The single permitted facility, AMES-SOCCER-COMPLEX."
    )
    field_inventory: Dict[str, Field] = pydantic.Field(
        default_factory=_default_field_inventory, description="Field rows keyed by field_code."
    )
    fee_schedule: Dict[str, FeeScheduleRate] = pydantic.Field(
        default_factory=_default_fee_schedule, description="Advisory rate rows keyed by rate_code."
    )
    applications: Dict[str, FieldPermitApplication] = pydantic.Field(
        default_factory=_default_applications,
        description="Received application versions keyed by '<application_id>#v<application_version>'.",
    )
    permits: Dict[str, FieldPermitDecision] = pydantic.Field(
        default_factory=dict,
        description="Issued permit versions keyed by '<permit_id>#v<permit_version>'.",
    )
    drafts: Dict[str, PermitDecisionDraft] = pydantic.Field(
        default_factory=dict, description="Local draft decisions keyed by draft_id."
    )
    permit_seq: int = pydantic.Field(
        default=0, ge=0, description="Last issued PRM-2026-NNNN sequence number."
    )
    draft_seq: int = pydantic.Field(
        default=0, ge=0, description="Last assigned DFT-2026-NNNN sequence number."
    )


DATABASE_SCHEMA = [
    Facility,
    Field,
    FeeScheduleRate,
    FieldPermitApplication,
    FieldPermitDecision,
    PermitDecisionDraft,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/facility",
        "/field_inventory",
        "/fee_schedule",
        "/applications",
        "/permits",
        "/permit_seq",
        "/draft_seq",
    ],
    "advance": ["/current_time", "/applications"],
    "protected": [
        "/facility/facility_code",
        "/applications/*/application_id",
        "/permits/*/permit_id",
        "/permits/*/issued_at",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants on an authored state; never mutates its inputs."""
    facility = after.get("facility") or {}
    facility_code = facility.get("facility_code")
    inventory = after.get("field_inventory") or {}
    applications = after.get("applications") or {}
    permits = after.get("permits") or {}
    drafts = after.get("drafts") or {}

    for key, application in applications.items():
        expected_key = "%s#v%s" % (application.get("application_id"), application.get("application_version"))
        if key != expected_key:
            raise ValueError(
                "application record %r must be stored under key %r; move it to applications[%r]."
                % (key, expected_key, expected_key)
            )
        if application.get("facility_code") != facility_code:
            raise ValueError(
                "application %s field facility_code is %r but the permitted facility is %r; accepted value: %r."
                % (expected_key, application.get("facility_code"), facility_code, facility_code)
            )
        for code in application.get("field_codes") or []:
            if code not in inventory:
                raise ValueError(
                    "application %s field field_codes contains %r, which is not in field_inventory; accepted values: %s."
                    % (expected_key, code, sorted(inventory))
                )

    for key, permit in permits.items():
        expected_key = "%s#v%s" % (permit.get("permit_id"), permit.get("permit_version"))
        if key != expected_key:
            raise ValueError(
                "permit record %r must be stored under key %r; move it to permits[%r]."
                % (key, expected_key, expected_key)
            )
        app_key = "%s#v%s" % (permit.get("application_id"), permit.get("application_version"))
        if app_key not in applications:
            raise ValueError(
                "permit %s answers application version %s, which is not stored; accepted values: %s."
                % (expected_key, app_key, sorted(applications))
            )
        allocation = permit.get("allocated_field_codes") or []
        conditions = permit.get("conditions") or []
        decision = permit.get("decision")
        for code in allocation:
            if code not in inventory:
                raise ValueError(
                    "permit %s field allocated_field_codes contains %r, which is not in field_inventory; accepted values: %s."
                    % (expected_key, code, sorted(inventory))
                )
        if decision == "DENIED":
            if allocation:
                raise ValueError(
                    "permit %s decision DENIED must have allocated_field_codes []; received %s." % (expected_key, allocation)
                )
            if not (permit.get("denial_reason") or "").strip():
                raise ValueError(
                    "permit %s decision DENIED requires a non-blank denial_reason; received %r."
                    % (expected_key, permit.get("denial_reason"))
                )
            if permit.get("permit_fee_cents") != 0:
                raise ValueError(
                    "permit %s decision DENIED must have permit_fee_cents 0; received %r."
                    % (expected_key, permit.get("permit_fee_cents"))
                )
        elif permit.get("denial_reason") is not None:
            raise ValueError(
                "permit %s decision %s must have denial_reason null; received %r."
                % (expected_key, decision, permit.get("denial_reason"))
            )
        if decision == "APPROVED_WITH_CONDITIONS" and not conditions:
            raise ValueError(
                "permit %s decision APPROVED_WITH_CONDITIONS requires at least one condition; conditions is empty."
                % expected_key
            )
        if decision in ("APPROVED", "DENIED") and conditions:
            raise ValueError(
                "permit %s decision %s must have conditions []; received %s." % (expected_key, decision, conditions)
            )

    for key, draft in drafts.items():
        if draft.get("draft_id") != key:
            raise ValueError("draft record %r must be stored under its draft_id %r." % (key, draft.get("draft_id")))
        app_key = "%s#v%s" % (draft.get("application_id"), draft.get("application_version"))
        if app_key not in applications:
            raise ValueError(
                "draft %s targets application version %s, which is not stored; accepted values: %s."
                % (key, app_key, sorted(applications))
            )

    for key, record in (before.get("applications") or {}).items():
        if applications.get(key) != record:
            raise ValueError(
                "received application version %s is immutable; restore it verbatim (a new version is a new record)." % key
            )
    for key, record in (before.get("permits") or {}).items():
        if permits.get(key) != record:
            raise ValueError(
                "issued permit version %s is immutable; issue a new permit version instead of editing or deleting it." % key
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class AmesParksFields:
    """City of Ames Parks and Recreation athletic-field permit desk for Ames Soccer Complex."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_utc(self.config.current_time, "current_time")

    def _current_application_version(self, application_id: str) -> Optional[int]:
        versions = [a.application_version for a in self.config.applications.values() if a.application_id == application_id]
        return max(versions) if versions else None

    def _application_record(self, application_id: str, application_version: int) -> Optional[FieldPermitApplication]:
        return self.config.applications.get("%s#v%d" % (application_id, application_version))

    def _current_permit(self, permit_id: str) -> Optional[FieldPermitDecision]:
        versions = [p for p in self.config.permits.values() if p.permit_id == permit_id]
        if not versions:
            return None
        return max(versions, key=lambda p: p.permit_version)

    def _permit_ids(self) -> List[str]:
        return sorted({p.permit_id for p in self.config.permits.values()})

    def _live_permit_for_application(self, application_id: str) -> Optional[FieldPermitDecision]:
        for permit_id in self._permit_ids():
            current = self._current_permit(permit_id)
            if current is None or current.application_id != application_id:
                continue
            if current.decision in _LIVE_DECISIONS:
                return current
        return None

    def _active_permits(self, exclude_permit_id: Optional[str] = None):
        active = []
        for permit_id in self._permit_ids():
            if exclude_permit_id is not None and permit_id == exclude_permit_id:
                continue
            current = self._current_permit(permit_id)
            if current is None or current.decision not in _LIVE_DECISIONS:
                continue
            current_version = self._current_application_version(current.application_id)
            if current_version is None or current.application_version != current_version:
                continue
            application = self._application_record(current.application_id, current_version)
            if application is None or application.request_status != "SUBMITTED":
                continue
            active.append((current, application))
        return active

    def _find_conflicts(
        self,
        field_codes: List[str],
        event_dates: List[str],
        start_minute: int,
        end_minute: int,
        exclude_permit_id: Optional[str],
    ) -> List[dict]:
        wanted_dates = set(event_dates)
        conflicts: List[dict] = []
        for permit, application in self._active_permits(exclude_permit_id):
            shared_fields = [code for code in field_codes if code in permit.allocated_field_codes]
            if not shared_fields:
                continue
            permit_start = _parse_local_minutes(permit.approved_start_local, "approved_start_local")
            permit_end = _parse_local_minutes(permit.approved_end_local, "approved_end_local")
            if not (start_minute < permit_end and permit_start < end_minute):
                continue
            shared_dates = [value for value in application.event_dates if value in wanted_dates]
            for field_code in shared_fields:
                for event_date in shared_dates:
                    conflicts.append(
                        {
                            "permit_id": permit.permit_id,
                            "permit_version": permit.permit_version,
                            "application_id": permit.application_id,
                            "field_code": field_code,
                            "event_date": event_date,
                            "start_local": permit.approved_start_local,
                            "end_local": permit.approved_end_local,
                        }
                    )
        conflicts.sort(key=lambda row: (row["event_date"], row["field_code"], row["permit_id"]))
        return conflicts

    def _next_permit_id(self) -> str:
        taken = {permit.permit_id for permit in self.config.permits.values()}
        while True:
            self.config.permit_seq += 1
            candidate = "PRM-2026-%04d" % self.config.permit_seq
            if candidate not in taken:
                return candidate

    def _next_draft_id(self) -> str:
        taken = set(self.config.drafts)
        while True:
            self.config.draft_seq += 1
            candidate = "DFT-2026-%04d" % self.config.draft_seq
            if candidate not in taken:
                return candidate

    def _validate_application_wire(
        self,
        application_id,
        application_version,
        event_id,
        facility_code,
        field_codes,
        event_dates,
        daily_start_local,
        daily_end_local,
        expected_attendance_per_day,
        certificate_of_insurance_ref,
        request_status,
        submitted_at,
    ) -> dict:
        checked_id = _non_blank_str(application_id, "application_id")
        checked_version = _as_int(application_version, "application_version", 1)
        checked_event = _non_blank_str(event_id, "event_id")
        checked_facility = _non_blank_str(facility_code, "facility_code")
        if checked_facility != self.config.facility.facility_code:
            raise _Refusal(
                "UNKNOWN_FACILITY",
                "facility_code %r is not a facility this desk permits; accepted value: %r."
                % (checked_facility, self.config.facility.facility_code),
                "facility_code",
            )
        checked_fields = _as_str_list(field_codes, "field_codes", allow_empty=False, require_unique=True)
        known_fields = set(self.config.field_inventory)
        for code in checked_fields:
            if code not in known_fields:
                raise _Refusal(
                    "UNKNOWN_FIELD_CODE",
                    "field_codes contains %r, which is not in the facility inventory; accepted values: %s."
                    % (code, sorted(known_fields)),
                    "field_codes",
                )
        checked_dates = _as_str_list(event_dates, "event_dates", allow_empty=False, require_unique=True)
        for value in checked_dates:
            _parse_event_date(value, "event_dates")
        start_minute = _parse_local_minutes(daily_start_local, "daily_start_local")
        end_minute = _parse_local_minutes(daily_end_local, "daily_end_local")
        if start_minute >= end_minute:
            raise _Refusal(
                "INVALID_TIME_WINDOW",
                "daily_start_local %r must be earlier than daily_end_local %r." % (daily_start_local, daily_end_local),
                "daily_start_local",
            )
        checked_attendance = _as_int(expected_attendance_per_day, "expected_attendance_per_day", 0)
        checked_certificate = _non_blank_str(certificate_of_insurance_ref, "certificate_of_insurance_ref")
        if request_status not in _REQUEST_STATUSES:
            raise _Refusal(
                "INVALID_REQUEST_STATUS",
                "request_status must be SUBMITTED or WITHDRAWN; received %r." % (request_status,),
                "request_status",
            )
        submitted = _parse_utc(submitted_at, "submitted_at")
        if submitted > self._now():
            raise _Refusal(
                "SUBMITTED_AT_IN_FUTURE",
                "submitted_at %r is later than the desk clock %r; a received application cannot post-date receipt."
                % (submitted_at, self.config.current_time),
                "submitted_at",
            )
        return {
            "application_id": checked_id,
            "application_version": checked_version,
            "event_id": checked_event,
            "facility_code": checked_facility,
            "field_codes": checked_fields,
            "event_dates": checked_dates,
            "daily_start_local": daily_start_local,
            "daily_end_local": daily_end_local,
            "expected_attendance_per_day": checked_attendance,
            "certificate_of_insurance_ref": checked_certificate,
            "request_status": request_status,
            "submitted_at": submitted_at,
        }

    # -- inbound handoff ---------------------------------------------------------------

    @tool
    def import_field_permit_application(
        self,
        application_id: str,
        application_version: int,
        event_id: str,
        facility_code: str,
        field_codes: List[str],
        event_dates: List[str],
        daily_start_local: str,
        daily_end_local: str,
        expected_attendance_per_day: int,
        certificate_of_insurance_ref: str,
        request_status: Literal["SUBMITTED", "WITHDRAWN"],
        submitted_at: str,
    ) -> dict:
        """Receive a tournament field-permit application wire version and store it verbatim as the numbered version named.

        Args:
            application_id: Tournament-owned application business ID; identity excludes the version.
            application_version: Received version, an integer at least 1. A higher version becomes current; a lower
                version is kept as history only.
            event_id: Tournament event ID, such as PCC-2026.
            facility_code: Facility code; the only accepted value is AMES-SOCCER-COMPLEX.
            field_codes: Requested field codes, non-empty and unique, from AME-F1 to AME-F6.
            event_dates: Requested dates as YYYY-MM-DD strings, non-empty and unique.
            daily_start_local: Requested local start as 24-hour HH:MM in America/Chicago, no offset.
            daily_end_local: Requested local end as 24-hour HH:MM, later than the start.
            expected_attendance_per_day: Persons expected per date, an integer at least 0.
            certificate_of_insurance_ref: Non-blank certificate-of-insurance reference.
            request_status: SUBMITTED or WITHDRAWN; WITHDRAWN is terminal.
            submitted_at: Source submission instant, ISO 8601 UTC, not later than the desk clock.

        Returns:
            The stored wire record with all twelve wire keys, ready for a decision. An identical re-import or a
            same-version conflicting payload is refused with an error and writes nothing.
        """
        try:
            wire = self._validate_application_wire(
                application_id,
                application_version,
                event_id,
                facility_code,
                field_codes,
                event_dates,
                daily_start_local,
                daily_end_local,
                expected_attendance_per_day,
                certificate_of_insurance_ref,
                request_status,
                submitted_at,
            )
            key = "%s#v%d" % (wire["application_id"], wire["application_version"])
            stored = self.config.applications.get(key)
            if stored is not None:
                if _application_wire(stored) == wire:
                    raise _Refusal(
                        "DUPLICATE_APPLICATION_VERSION",
                        "Application %s version %d has already been received; no change was written."
                        % (wire["application_id"], wire["application_version"]),
                        "application_version",
                    )
                raise _Refusal(
                    "APPLICATION_VERSION_CONFLICT",
                    "Application %s version %d is already received with different values; a correction must arrive as"
                    " a new version." % (wire["application_id"], wire["application_version"]),
                    "application_version",
                )
            current_version = self._current_application_version(wire["application_id"])
            if current_version is not None:
                current = self._application_record(wire["application_id"], current_version)
                if (
                    current is not None
                    and current.request_status == "WITHDRAWN"
                    and wire["application_version"] > current_version
                ):
                    raise _Refusal(
                        "APPLICATION_TERMINAL",
                        "Application %s version %d is WITHDRAWN and terminal; version %d cannot be received."
                        % (wire["application_id"], current_version, wire["application_version"]),
                        "application_version",
                    )
            record = FieldPermitApplication(received_at=self.config.current_time, **wire)
            self.config.applications[key] = record
            return _application_wire(record)
        except _Refusal as refusal:
            return refusal.envelope()

    # -- application readback ----------------------------------------------------------

    @tool
    def list_field_permit_applications(
        self,
        application_id: Optional[str] = None,
        application_version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read received application versions, including superseded history, with every wire field retained.

        Args:
            application_id: Optional application business ID; omit to list the current version of every application.
            application_version: Optional exact version to read; requires application_id.
            limit: Maximum rows to return, 1-200; default 50.
            offset: Rows to skip, at least 0; default 0.

        Returns:
            {items,total,limit,offset} newest first; an exact version when both identifiers are given, all versions of
            one application newest version first, otherwise one current version per application newest receipt first.
        """
        try:
            page_limit, page_offset = _pagination(limit, offset)
            if application_version is not None and application_id is None:
                raise _Refusal(
                    "MISSING_FIELD",
                    "application_version requires application_id; supply the application business ID.",
                    "application_id",
                )
            rows: List[FieldPermitApplication] = []
            if application_id is not None:
                checked_id = _non_blank_str(application_id, "application_id")
                versions = [a for a in self.config.applications.values() if a.application_id == checked_id]
                versions.sort(key=lambda a: a.application_version, reverse=True)
                if application_version is not None:
                    wanted = _as_int(application_version, "application_version", 1)
                    rows = [a for a in versions if a.application_version == wanted]
                else:
                    rows = versions
            else:
                current_by_id: Dict[str, FieldPermitApplication] = {}
                for application in self.config.applications.values():
                    existing = current_by_id.get(application.application_id)
                    if existing is None or application.application_version > existing.application_version:
                        current_by_id[application.application_id] = application
                rows = sorted(
                    current_by_id.values(),
                    key=lambda a: (a.received_at, a.application_id),
                    reverse=True,
                )
            total = len(rows)
            page = rows[page_offset : page_offset + page_limit]
            return {
                "items": [_application_wire(record) for record in page],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -- drafts ------------------------------------------------------------------------

    @tool
    def save_permit_decision_draft(
        self,
        application_id: str,
        application_version: int,
        decision: Literal["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "REVOKED"],
        allocated_field_codes: List[str],
        approved_start_local: str,
        approved_end_local: str,
        conditions: List[str],
        denial_reason: Optional[str],
        permit_fee_cents: int,
        draft_id: Optional[str] = None,
        permit_id: Optional[str] = None,
    ) -> dict:
        """Create or fully replace a local proposed permit decision; nothing reaches the tournament until export.

        Args:
            application_id: Received application business ID the draft targets.
            application_version: Received application version the draft targets.
            decision: APPROVED, APPROVED_WITH_CONDITIONS, DENIED or REVOKED.
            allocated_field_codes: Proposed field codes from AME-F1 to AME-F6; an empty array when none.
            approved_start_local: Proposed local daily start as 24-hour HH:MM in America/Chicago.
            approved_end_local: Proposed local daily end as 24-hour HH:MM, later than the start.
            conditions: Proposed free-text conditions; an empty array when none.
            denial_reason: Proposed denial reason, or null when the decision is not a denial.
            permit_fee_cents: Proposed USD integer-cent fee, at least 0.
            draft_id: Optional existing draft to replace completely; omit to create a new DFT-2026-NNNN draft.
            permit_id: Optional existing live permit this draft would amend or revoke; omit or null for a new permit object.

        Returns:
            The complete draft with draft_id, permit_id, all proposed values and created_at/updated_at. Conflict,
            currentness and decision-shaped rules are enforced only when the draft is exported.
        """
        try:
            checked_draft_id: Optional[str] = None
            existing: Optional[PermitDecisionDraft] = None
            if draft_id is not None:
                checked_draft_id = _non_blank_str(draft_id, "draft_id")
                existing = self.config.drafts.get(checked_draft_id)
                if existing is None:
                    raise _Refusal(
                        "DRAFT_NOT_FOUND",
                        "Draft %r does not exist; omit draft_id to create a new draft." % checked_draft_id,
                        "draft_id",
                    )
            checked_app_id = _non_blank_str(application_id, "application_id")
            checked_app_version = _as_int(application_version, "application_version", 1)
            application = self._application_record(checked_app_id, checked_app_version)
            if application is None:
                raise _Refusal(
                    "APPLICATION_VERSION_NOT_FOUND",
                    "Application %s version %d has not been received; import it before drafting a decision."
                    % (checked_app_id, checked_app_version),
                    "application_version",
                )
            if decision not in _DECISIONS:
                raise _Refusal(
                    "INVALID_DECISION",
                    "decision must be one of %s; received %r." % (", ".join(_DECISIONS), decision),
                    "decision",
                )
            checked_fields = _as_str_list(
                allocated_field_codes, "allocated_field_codes", allow_empty=True, require_unique=True
            )
            known_fields = set(self.config.field_inventory)
            for code in checked_fields:
                if code not in known_fields:
                    raise _Refusal(
                        "UNKNOWN_FIELD_CODE",
                        "allocated_field_codes contains %r, which is not in the facility inventory; accepted values: %s."
                        % (code, sorted(known_fields)),
                        "allocated_field_codes",
                    )
            start_minute = _parse_local_minutes(approved_start_local, "approved_start_local")
            end_minute = _parse_local_minutes(approved_end_local, "approved_end_local")
            if start_minute >= end_minute:
                raise _Refusal(
                    "INVALID_TIME_WINDOW",
                    "approved_start_local %r must be earlier than approved_end_local %r."
                    % (approved_start_local, approved_end_local),
                    "approved_start_local",
                )
            checked_conditions = _as_str_list(conditions, "conditions", allow_empty=True)
            checked_denial: Optional[str] = None
            if denial_reason is not None:
                if not isinstance(denial_reason, str):
                    raise _Refusal("INVALID_TYPE", "denial_reason must be a string or null.", "denial_reason")
                checked_denial = denial_reason.strip() or None
            checked_fee = _as_int(permit_fee_cents, "permit_fee_cents", 0)
            checked_permit_id: Optional[str] = None
            if permit_id is not None:
                checked_permit_id = _non_blank_str(permit_id, "permit_id")
                current = self._current_permit(checked_permit_id)
                if current is None:
                    raise _Refusal(
                        "PERMIT_NOT_FOUND",
                        "Permit %r does not exist; omit permit_id to draft a new permit object." % checked_permit_id,
                        "permit_id",
                    )
                if current.decision not in _LIVE_DECISIONS:
                    raise _Refusal(
                        "PERMIT_TERMINAL",
                        "Permit %s version %d is %s and terminal; a later permit needs a new permit object."
                        % (current.permit_id, current.permit_version, current.decision),
                        "permit_id",
                    )
                if current.application_id != checked_app_id:
                    raise _Refusal(
                        "APPLICATION_ID_MISMATCH",
                        "Permit %s answers application %s, not %s; application_id cannot change within a permit object."
                        % (current.permit_id, current.application_id, checked_app_id),
                        "permit_id",
                    )
            now = self.config.current_time
            record = PermitDecisionDraft(
                draft_id=checked_draft_id if checked_draft_id is not None else "",
                permit_id=checked_permit_id,
                application_id=checked_app_id,
                application_version=checked_app_version,
                decision=decision,
                allocated_field_codes=checked_fields,
                approved_start_local=approved_start_local,
                approved_end_local=approved_end_local,
                conditions=checked_conditions,
                denial_reason=checked_denial,
                permit_fee_cents=checked_fee,
                created_at=now,
                updated_at=now,
            )
            if existing is not None:
                record = record.model_copy(update={"created_at": existing.created_at})
            else:
                record = record.model_copy(update={"draft_id": self._next_draft_id()})
            self.config.drafts[record.draft_id] = record
            return _draft_wire(record)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_permit_decision_drafts(
        self,
        draft_id: Optional[str] = None,
        application_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read local draft decisions so the officer can review, edit or discard them before export.

        Args:
            draft_id: Optional draft identifier to read.
            application_id: Optional application business ID filter.
            limit: Maximum rows to return, 1-200; default 50.
            offset: Rows to skip, at least 0; default 0.

        Returns:
            {items,total,limit,offset} with complete draft records newest updated_at first; items is empty when no
            draft matches.
        """
        try:
            page_limit, page_offset = _pagination(limit, offset)
            rows = list(self.config.drafts.values())
            if draft_id is not None:
                checked_draft_id = _non_blank_str(draft_id, "draft_id")
                rows = [row for row in rows if row.draft_id == checked_draft_id]
            if application_id is not None:
                checked_app_id = _non_blank_str(application_id, "application_id")
                rows = [row for row in rows if row.application_id == checked_app_id]
            rows.sort(key=lambda row: (row.updated_at, row.draft_id), reverse=True)
            total = len(rows)
            page = rows[page_offset : page_offset + page_limit]
            return {
                "items": [_draft_wire(record) for record in page],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def discard_permit_decision_draft(self, draft_id: str) -> dict:
        """Delete a local draft that will not be exported; no permit and no wire is affected.

        Args:
            draft_id: Draft identifier to delete.

        Returns:
            {draft_id, discarded} confirming removal. An unknown draft is refused and nothing is written.
        """
        try:
            checked_draft_id = _non_blank_str(draft_id, "draft_id")
            if checked_draft_id not in self.config.drafts:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    "Draft %r does not exist; list_permit_decision_drafts shows the current drafts." % checked_draft_id,
                    "draft_id",
                )
            del self.config.drafts[checked_draft_id]
            return {"draft_id": checked_draft_id, "discarded": True}
        except _Refusal as refusal:
            return refusal.envelope()

    # -- outbound handoff --------------------------------------------------------------

    @tool
    def export_field_permit_decision(
        self,
        issued_at: str,
        draft_id: Optional[str] = None,
        permit_id: Optional[str] = None,
        application_id: Optional[str] = None,
        application_version: Optional[int] = None,
        decision: Optional[Literal["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "REVOKED"]] = None,
        allocated_field_codes: Optional[List[str]] = None,
        approved_start_local: Optional[str] = None,
        approved_end_local: Optional[str] = None,
        conditions: Optional[List[str]] = None,
        denial_reason: Optional[str] = None,
        permit_fee_cents: Optional[int] = None,
    ) -> dict:
        """Issue the next version of a permit decision and emit the closed field_permit_decision wire.

        Args:
            issued_at: Issuance instant, ISO 8601 UTC, not before the named application submitted_at nor the prior
                permit version and not later than the desk clock.
            draft_id: Draft to consume; when supplied, omit every other decision input.
            permit_id: Existing live permit to amend or revoke; omit for a new permit object.
            application_id: Named application business ID; required unless draft_id is supplied.
            application_version: Named application version; required unless draft_id is supplied.
            decision: APPROVED, APPROVED_WITH_CONDITIONS, DENIED or REVOKED; required unless draft_id is supplied.
            allocated_field_codes: Allocated field codes for approvals; empty or omitted for DENIED; omitted or matching
                the prior allocation for REVOKED.
            approved_start_local: Approved local daily start HH:MM for approvals; omitted or repeating the declined
                window for DENIED; omitted or matching the prior hours for REVOKED.
            approved_end_local: Approved local daily end HH:MM, later than the start.
            conditions: Conditions, required for APPROVED_WITH_CONDITIONS and empty or omitted otherwise.
            denial_reason: Non-blank only for DENIED; omit or null otherwise.
            permit_fee_cents: USD integer-cent fee, required for approvals; 0 or omitted for DENIED; omitted or matching
                the prior fee for REVOKED.

        Returns:
            The new wire version with permit_id, permit_version, application_id, application_version, decision,
            allocated_field_codes, approved_start_local, approved_end_local, conditions, denial_reason,
            permit_fee_cents and issued_at. Refusals write nothing and keep the consumed draft.
        """
        try:
            issued_instant = _parse_utc(issued_at, "issued_at")
            if issued_instant > self._now():
                raise _Refusal(
                    "ISSUED_AT_IN_FUTURE",
                    "issued_at %r is later than the desk clock %r; a decision cannot be issued in the future."
                    % (issued_at, self.config.current_time),
                    "issued_at",
                )
            draft: Optional[PermitDecisionDraft] = None
            if draft_id is not None:
                supplied = [
                    name
                    for name, value in (
                        ("permit_id", permit_id),
                        ("application_id", application_id),
                        ("application_version", application_version),
                        ("decision", decision),
                        ("allocated_field_codes", allocated_field_codes),
                        ("approved_start_local", approved_start_local),
                        ("approved_end_local", approved_end_local),
                        ("conditions", conditions),
                        ("denial_reason", denial_reason),
                        ("permit_fee_cents", permit_fee_cents),
                    )
                    if value is not None
                ]
                if supplied:
                    raise _Refusal(
                        "DRAFT_INPUT_CONFLICT",
                        "When draft_id is supplied, omit %s; the draft supplies every decision value." % ", ".join(supplied),
                        supplied[0],
                    )
                checked_draft_id = _non_blank_str(draft_id, "draft_id")
                draft = self.config.drafts.get(checked_draft_id)
                if draft is None:
                    raise _Refusal(
                        "DRAFT_NOT_FOUND",
                        "Draft %r does not exist; save_permit_decision_draft creates one." % checked_draft_id,
                        "draft_id",
                    )
                permit_id = draft.permit_id
                application_id = draft.application_id
                application_version = draft.application_version
                decision = draft.decision
                allocated_field_codes = list(draft.allocated_field_codes)
                approved_start_local = draft.approved_start_local
                approved_end_local = draft.approved_end_local
                conditions = list(draft.conditions)
                denial_reason = draft.denial_reason
                permit_fee_cents = draft.permit_fee_cents

            if application_id is None:
                raise _Refusal(
                    "MISSING_FIELD",
                    "application_id is required unless draft_id is supplied.",
                    "application_id",
                )
            if application_version is None:
                raise _Refusal(
                    "MISSING_FIELD",
                    "application_version is required unless draft_id is supplied.",
                    "application_version",
                )
            if decision is None:
                raise _Refusal("MISSING_FIELD", "decision is required unless draft_id is supplied.", "decision")

            checked_app_id = _non_blank_str(application_id, "application_id")
            checked_app_version = _as_int(application_version, "application_version", 1)
            if decision not in _DECISIONS:
                raise _Refusal(
                    "INVALID_DECISION",
                    "decision must be one of %s; received %r." % (", ".join(_DECISIONS), decision),
                    "decision",
                )
            application = self._application_record(checked_app_id, checked_app_version)
            if application is None:
                raise _Refusal(
                    "APPLICATION_VERSION_NOT_FOUND",
                    "Application %s version %d has not been received; this desk decides only received applications."
                    % (checked_app_id, checked_app_version),
                    "application_version",
                )
            if issued_instant < _parse_utc(application.submitted_at, "submitted_at"):
                raise _Refusal(
                    "ISSUED_AT_BEFORE_SUBMISSION",
                    "issued_at %r precedes the submitted_at %r of application %s version %d."
                    % (issued_at, application.submitted_at, checked_app_id, checked_app_version),
                    "issued_at",
                )

            if allocated_field_codes is not None:
                allocated_field_codes = _as_str_list(
                    allocated_field_codes, "allocated_field_codes", allow_empty=True, require_unique=True
                )
            if conditions is not None:
                conditions = _as_str_list(conditions, "conditions", allow_empty=True)
            if approved_start_local is not None:
                _parse_local_minutes(approved_start_local, "approved_start_local")
            if approved_end_local is not None:
                _parse_local_minutes(approved_end_local, "approved_end_local")
            if permit_fee_cents is not None:
                permit_fee_cents = _as_int(permit_fee_cents, "permit_fee_cents", 0)
            if denial_reason is not None:
                if not isinstance(denial_reason, str):
                    raise _Refusal("INVALID_TYPE", "denial_reason must be a string or null.", "denial_reason")
                if not denial_reason.strip():
                    raise _Refusal(
                        "INVALID_VALUE", "denial_reason must be null or a non-blank string.", "denial_reason"
                    )

            prior: Optional[FieldPermitDecision] = None
            checked_permit_id: Optional[str] = None
            if permit_id is not None:
                checked_permit_id = _non_blank_str(permit_id, "permit_id")
                prior = self._current_permit(checked_permit_id)
                if prior is None:
                    raise _Refusal(
                        "PERMIT_NOT_FOUND",
                        "Permit %r does not exist; omit permit_id to issue a new permit object." % checked_permit_id,
                        "permit_id",
                    )
                if prior.decision not in _LIVE_DECISIONS:
                    raise _Refusal(
                        "PERMIT_TERMINAL",
                        "Permit %s version %d is %s and terminal; no further version may be issued and a later permit"
                        " needs a new permit object." % (prior.permit_id, prior.permit_version, prior.decision),
                        "permit_id",
                    )
                if prior.application_id != checked_app_id:
                    raise _Refusal(
                        "APPLICATION_ID_MISMATCH",
                        "Permit %s answers application %s; application_id cannot change within a permit object."
                        % (prior.permit_id, prior.application_id),
                        "permit_id",
                    )
                if issued_instant < _parse_utc(prior.issued_at, "issued_at"):
                    raise _Refusal(
                        "ISSUED_AT_BEFORE_PRIOR_VERSION",
                        "issued_at %r precedes permit %s version %d issued_at %r."
                        % (issued_at, prior.permit_id, prior.permit_version, prior.issued_at),
                        "issued_at",
                    )
            else:
                if decision == "REVOKED":
                    raise _Refusal(
                        "PERMIT_ID_REQUIRED",
                        "REVOKED ends an existing permit; supply the permit_id whose current version is live.",
                        "permit_id",
                    )
                live = self._live_permit_for_application(checked_app_id)
                if live is not None:
                    raise _Refusal(
                        "PERMIT_ALREADY_LIVE",
                        "Permit %s is live for application %s; amend it with permit_id and the next version instead of"
                        " creating a second permit object." % (live.permit_id, checked_app_id),
                        "permit_id",
                    )

            current_app_version = self._current_application_version(checked_app_id)
            if decision == "REVOKED":
                if prior is None:
                    raise _Refusal(
                        "PERMIT_ID_REQUIRED",
                        "REVOKED ends an existing permit; supply the permit_id whose current version is live.",
                        "permit_id",
                    )
                if checked_app_version not in (prior.application_version, current_app_version):
                    raise _Refusal(
                        "APPLICATION_VERSION_INVALID",
                        "REVOKED may name the permit's own application version %d or the current version %r, not %d."
                        % (prior.application_version, current_app_version, checked_app_version),
                        "application_version",
                    )
            else:
                if checked_app_version != current_app_version:
                    raise _Refusal(
                        "APPLICATION_VERSION_NOT_CURRENT",
                        "Application %s version %d is not current (version %r is); decide the current version."
                        % (checked_app_id, checked_app_version, current_app_version),
                        "application_version",
                    )
                if application.request_status != "SUBMITTED":
                    raise _Refusal(
                        "APPLICATION_WITHDRAWN",
                        "Application %s version %d is WITHDRAWN and cannot be decided; a WITHDRAWN application is"
                        " terminal." % (checked_app_id, checked_app_version),
                        "application_version",
                    )

            facility = self.config.facility
            start_minute = 0
            end_minute = 0
            if decision == "REVOKED":
                allocation = list(prior.allocated_field_codes)
                start_local = prior.approved_start_local
                end_local = prior.approved_end_local
                resolved_conditions = list(prior.conditions)
                fee = prior.permit_fee_cents
                resolved_denial: Optional[str] = None
                if allocated_field_codes is not None and list(allocated_field_codes) != allocation:
                    raise _Refusal(
                        "REVOKED_MISMATCH",
                        "REVOKED preserves the live allocation %s; received %s. Omit allocated_field_codes or repeat it."
                        % (allocation, list(allocated_field_codes)),
                        "allocated_field_codes",
                    )
                if approved_start_local is not None and approved_start_local != start_local:
                    raise _Refusal(
                        "REVOKED_MISMATCH",
                        "REVOKED preserves the approved start %r; received %r."
                        % (start_local, approved_start_local),
                        "approved_start_local",
                    )
                if approved_end_local is not None and approved_end_local != end_local:
                    raise _Refusal(
                        "REVOKED_MISMATCH",
                        "REVOKED preserves the approved end %r; received %r." % (end_local, approved_end_local),
                        "approved_end_local",
                    )
                if conditions is not None and list(conditions) != resolved_conditions:
                    raise _Refusal(
                        "REVOKED_MISMATCH",
                        "REVOKED preserves the live conditions %s; received %s. Omit conditions or repeat them."
                        % (resolved_conditions, list(conditions)),
                        "conditions",
                    )
                if permit_fee_cents is not None and permit_fee_cents != fee:
                    raise _Refusal(
                        "REVOKED_MISMATCH",
                        "REVOKED preserves the assessed fee %d cents; received %d."
                        % (fee, permit_fee_cents),
                        "permit_fee_cents",
                    )
                if denial_reason is not None:
                    raise _Refusal(
                        "DENIAL_REASON_NOT_ALLOWED",
                        "denial_reason is null on REVOKED; record the revocation rationale in local notes.",
                        "denial_reason",
                    )
            elif decision == "DENIED":
                if allocated_field_codes:
                    raise _Refusal(
                        "DENIED_ALLOCATION",
                        "DENIED allocates no fields; supply an empty allocated_field_codes array or omit it.",
                        "allocated_field_codes",
                    )
                allocation = []
                if conditions:
                    raise _Refusal(
                        "DENIED_CONDITIONS", "DENIED carries an empty conditions array.", "conditions"
                    )
                resolved_conditions = []
                if denial_reason is None or not denial_reason.strip():
                    raise _Refusal(
                        "DENIAL_REASON_REQUIRED", "DENIED requires a non-blank denial_reason.", "denial_reason"
                    )
                resolved_denial = denial_reason
                if permit_fee_cents not in (None, 0):
                    raise _Refusal(
                        "DENIED_FEE",
                        "DENIED assesses no fee; supply permit_fee_cents 0 or omit it.",
                        "permit_fee_cents",
                    )
                fee = 0
                if approved_start_local is not None and approved_start_local != application.daily_start_local:
                    raise _Refusal(
                        "DENIED_HOURS",
                        "DENIED repeats the declined window %s to %s of the named application version; received %r."
                        % (application.daily_start_local, application.daily_end_local, approved_start_local),
                        "approved_start_local",
                    )
                if approved_end_local is not None and approved_end_local != application.daily_end_local:
                    raise _Refusal(
                        "DENIED_HOURS",
                        "DENIED repeats the declined window %s to %s of the named application version; received %r."
                        % (application.daily_start_local, application.daily_end_local, approved_end_local),
                        "approved_end_local",
                    )
                start_local = application.daily_start_local
                end_local = application.daily_end_local
            else:
                if not allocated_field_codes:
                    raise _Refusal(
                        "ALLOCATION_REQUIRED",
                        "APPROVED and APPROVED_WITH_CONDITIONS require at least one allocated field code.",
                        "allocated_field_codes",
                    )
                allocation = list(allocated_field_codes)
                for code in allocation:
                    field_row = self.config.field_inventory.get(code)
                    if field_row is None:
                        raise _Refusal(
                            "UNKNOWN_FIELD_CODE",
                            "allocated_field_codes contains %r, which is not in the facility inventory; accepted"
                            " values: %s." % (code, sorted(self.config.field_inventory)),
                            "allocated_field_codes",
                        )
                    if field_row.facility_code != application.facility_code:
                        raise _Refusal(
                            "FOREIGN_FIELD_CODE",
                            "Field %r belongs to facility %r, not %r."
                            % (code, field_row.facility_code, application.facility_code),
                            "allocated_field_codes",
                        )
                    if field_row.status != "ACTIVE":
                        raise _Refusal(
                            "FIELD_NOT_ACTIVE",
                            "Field %r is %s; only ACTIVE fields may be allocated."
                            % (code, field_row.status),
                            "allocated_field_codes",
                        )
                if approved_start_local is None or approved_end_local is None:
                    raise _Refusal(
                        "HOURS_REQUIRED",
                        "approved_start_local and approved_end_local are required for APPROVED and"
                        " APPROVED_WITH_CONDITIONS.",
                        "approved_start_local",
                    )
                start_local = approved_start_local
                end_local = approved_end_local
                start_minute = _parse_local_minutes(start_local, "approved_start_local")
                end_minute = _parse_local_minutes(end_local, "approved_end_local")
                if start_minute >= end_minute:
                    raise _Refusal(
                        "INVALID_TIME_WINDOW",
                        "approved_start_local %r must be earlier than approved_end_local %r."
                        % (start_local, end_local),
                        "approved_start_local",
                    )
                if not facility.active:
                    raise _Refusal(
                        "FACILITY_INACTIVE",
                        "Facility %s is not active and cannot receive decisions." % facility.facility_code,
                        "facility_code",
                    )
                open_minute = _parse_local_minutes(facility.public_open_local, "public_open_local")
                close_minute = _parse_local_minutes(facility.public_close_local, "public_close_local")
                if start_minute < open_minute or end_minute > close_minute:
                    raise _Refusal(
                        "OUTSIDE_FACILITY_HOURS",
                        "Approved hours %s-%s fall outside the facility public window %s-%s."
                        % (start_local, end_local, facility.public_open_local, facility.public_close_local),
                        "approved_start_local",
                    )
                requested_start = _parse_local_minutes(application.daily_start_local, "daily_start_local")
                requested_end = _parse_local_minutes(application.daily_end_local, "daily_end_local")
                if start_minute < requested_start or end_minute > requested_end:
                    raise _Refusal(
                        "OUTSIDE_REQUESTED_WINDOW",
                        "Approved hours %s-%s fall outside the requested window %s-%s of application %s version %d;"
                        " a permit may narrow, not extend, the request."
                        % (
                            start_local,
                            end_local,
                            application.daily_start_local,
                            application.daily_end_local,
                            checked_app_id,
                            checked_app_version,
                        ),
                        "approved_start_local",
                    )
                if decision == "APPROVED":
                    if conditions:
                        raise _Refusal(
                            "CONDITIONS_NOT_ALLOWED",
                            "APPROVED carries an empty conditions array; use APPROVED_WITH_CONDITIONS to record"
                            " conditions.",
                            "conditions",
                        )
                    resolved_conditions = []
                else:
                    if not conditions:
                        raise _Refusal(
                            "CONDITIONS_REQUIRED",
                            "APPROVED_WITH_CONDITIONS requires at least one non-blank condition.",
                            "conditions",
                        )
                    resolved_conditions = list(conditions)
                if denial_reason is not None:
                    raise _Refusal(
                        "DENIAL_REASON_NOT_ALLOWED",
                        "denial_reason is null on %s; only DENIED carries a denial reason." % decision,
                        "denial_reason",
                    )
                resolved_denial = None
                if permit_fee_cents is None:
                    raise _Refusal(
                        "FEE_REQUIRED",
                        "permit_fee_cents is required for APPROVED and APPROVED_WITH_CONDITIONS; see"
                        " get_facility_reference for the field-day rate.",
                        "permit_fee_cents",
                    )
                fee = permit_fee_cents
                conflicts = self._find_conflicts(
                    allocation,
                    application.event_dates,
                    start_minute,
                    end_minute,
                    prior.permit_id if prior is not None else None,
                )
                if conflicts:
                    detail = "; ".join(
                        "%s on %s overlaps permit %s (%s-%s)"
                        % (row["field_code"], row["event_date"], row["permit_id"], row["start_local"], row["end_local"])
                        for row in conflicts[:3]
                    )
                    raise _Refusal(
                        "ALLOCATION_CONFLICT",
                        "The proposed allocation overlaps another active permit: %s. Narrow the fields or hours, or"
                        " revoke the conflicting permit first." % detail,
                        "allocated_field_codes",
                    )

            if prior is not None:
                resolved_permit_id = prior.permit_id
                resolved_version = prior.permit_version + 1
            else:
                resolved_permit_id = self._next_permit_id()
                resolved_version = 1

            record = FieldPermitDecision(
                permit_id=resolved_permit_id,
                permit_version=resolved_version,
                application_id=checked_app_id,
                application_version=checked_app_version,
                decision=decision,
                allocated_field_codes=allocation,
                approved_start_local=start_local,
                approved_end_local=end_local,
                conditions=resolved_conditions,
                denial_reason=resolved_denial,
                permit_fee_cents=fee,
                issued_at=issued_at,
            )
            self.config.permits["%s#v%d" % (record.permit_id, record.permit_version)] = record
            if draft is not None:
                self.config.drafts.pop(draft.draft_id, None)
            return _permit_wire(record)
        except _Refusal as refusal:
            return refusal.envelope()

    # -- permit readback ---------------------------------------------------------------

    @tool
    def list_field_permit_decisions(
        self,
        permit_id: Optional[str] = None,
        permit_version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read issued permit versions, including superseded and terminal versions, with every wire field.

        Args:
            permit_id: Optional permit business ID; omit to list the current version of every permit object.
            permit_version: Optional exact version to read; requires permit_id.
            limit: Maximum rows to return, 1-200; default 50.
            offset: Rows to skip, at least 0; default 0.

        Returns:
            {items,total,limit,offset} newest first; an exact version when both identifiers are given, all versions of
            one permit newest version first, otherwise one current version per permit newest issued_at first.
        """
        try:
            page_limit, page_offset = _pagination(limit, offset)
            if permit_version is not None and permit_id is None:
                raise _Refusal(
                    "MISSING_FIELD",
                    "permit_version requires permit_id; supply the permit business ID.",
                    "permit_id",
                )
            rows: List[FieldPermitDecision] = []
            if permit_id is not None:
                checked_permit_id = _non_blank_str(permit_id, "permit_id")
                versions = [p for p in self.config.permits.values() if p.permit_id == checked_permit_id]
                versions.sort(key=lambda p: p.permit_version, reverse=True)
                if permit_version is not None:
                    wanted = _as_int(permit_version, "permit_version", 1)
                    rows = [p for p in versions if p.permit_version == wanted]
                else:
                    rows = versions
            else:
                current_by_id: Dict[str, FieldPermitDecision] = {}
                for permit in self.config.permits.values():
                    existing = current_by_id.get(permit.permit_id)
                    if existing is None or permit.permit_version > existing.permit_version:
                        current_by_id[permit.permit_id] = permit
                rows = sorted(
                    current_by_id.values(),
                    key=lambda p: (p.issued_at, p.permit_id),
                    reverse=True,
                )
            total = len(rows)
            page = rows[page_offset : page_offset + page_limit]
            return {
                "items": [_permit_wire(record) for record in page],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_permit_authorization(self, permit_id: str) -> dict:
        """Derive whether a permit's current version still authorizes field use after application versions change.

        Args:
            permit_id: Permit business ID whose current version is evaluated.

        Returns:
            permit_id, permit_version, application_id, application_version, current_application_version,
            current_request_status, authorization_status (AUTHORIZED, LAPSED or TERMINAL), reason or null, and the
            authorized field codes, event dates and hours (empty and null unless AUTHORIZED). Read-only.
        """
        try:
            checked_permit_id = _non_blank_str(permit_id, "permit_id")
            current = self._current_permit(checked_permit_id)
            if current is None:
                raise _Refusal(
                    "PERMIT_NOT_FOUND",
                    "Permit %r does not exist; list_field_permit_decisions shows the issued permits." % checked_permit_id,
                    "permit_id",
                )
            current_app_version = self._current_application_version(current.application_id)
            current_app = (
                self._application_record(current.application_id, current_app_version)
                if current_app_version is not None
                else None
            )
            named_app = self._application_record(current.application_id, current.application_version)
            view = {
                "permit_id": current.permit_id,
                "permit_version": current.permit_version,
                "application_id": current.application_id,
                "application_version": current.application_version,
                "current_application_version": current_app_version,
                "current_request_status": current_app.request_status if current_app is not None else None,
                "authorization_status": "TERMINAL",
                "reason": None,
                "authorized_field_codes": [],
                "authorized_event_dates": [],
                "authorized_start_local": None,
                "authorized_end_local": None,
            }
            if current.decision not in _LIVE_DECISIONS:
                view["reason"] = "The current permit version is %s and authorizes no field use." % current.decision
                return view
            if current_app_version is None or current.application_version != current_app_version:
                view["authorization_status"] = "LAPSED"
                view["reason"] = (
                    "The permit answers application version %d but version %r is current; issue the next permit"
                    " version naming the current version or revoke the permit."
                    % (current.application_version, current_app_version)
                )
                return view
            if current_app is None or current_app.request_status != "SUBMITTED":
                view["authorization_status"] = "LAPSED"
                view["reason"] = (
                    "The application version the permit answers is %s and authorizes no field use."
                    % (current_app.request_status if current_app is not None else "MISSING")
                )
                return view
            view["authorization_status"] = "AUTHORIZED"
            view["authorized_field_codes"] = list(current.allocated_field_codes)
            view["authorized_event_dates"] = list(named_app.event_dates) if named_app is not None else []
            view["authorized_start_local"] = current.approved_start_local
            view["authorized_end_local"] = current.approved_end_local
            return view
        except _Refusal as refusal:
            return refusal.envelope()

    # -- conflict preview --------------------------------------------------------------

    @tool
    def check_permit_conflicts(
        self,
        application_id: str,
        application_version: int,
        allocated_field_codes: List[str],
        approved_start_local: str,
        approved_end_local: str,
        exclude_permit_id: Optional[str] = None,
    ) -> dict:
        """Preview field and hour overlap against other currently active permits before a decision is exported.

        Args:
            application_id: Received application business ID supplying the event dates.
            application_version: Received application version supplying the event dates.
            allocated_field_codes: Proposed field codes, non-empty and unique, from AME-F1 to AME-F6.
            approved_start_local: Proposed local daily start as 24-hour HH:MM in America/Chicago.
            approved_end_local: Proposed local daily end as 24-hour HH:MM, later than the start.
            exclude_permit_id: Optional permit_id to ignore, normally the permit being amended.

        Returns:
            has_conflicts, conflicts (each naming permit_id, permit_version, application_id, field_code,
            event_date and the blocking start_local/end_local), event_dates and inactive_field_codes. Read-only;
            touching endpoints do not conflict.
        """
        try:
            checked_app_id = _non_blank_str(application_id, "application_id")
            checked_app_version = _as_int(application_version, "application_version", 1)
            application = self._application_record(checked_app_id, checked_app_version)
            if application is None:
                raise _Refusal(
                    "APPLICATION_VERSION_NOT_FOUND",
                    "Application %s version %d has not been received."
                    % (checked_app_id, checked_app_version),
                    "application_version",
                )
            fields = _as_str_list(
                allocated_field_codes, "allocated_field_codes", allow_empty=False, require_unique=True
            )
            for code in fields:
                if code not in self.config.field_inventory:
                    raise _Refusal(
                        "UNKNOWN_FIELD_CODE",
                        "allocated_field_codes contains %r, which is not in the facility inventory; accepted values:"
                        " %s." % (code, sorted(self.config.field_inventory)),
                        "allocated_field_codes",
                    )
            start_minute = _parse_local_minutes(approved_start_local, "approved_start_local")
            end_minute = _parse_local_minutes(approved_end_local, "approved_end_local")
            if start_minute >= end_minute:
                raise _Refusal(
                    "INVALID_TIME_WINDOW",
                    "approved_start_local %r must be earlier than approved_end_local %r."
                    % (approved_start_local, approved_end_local),
                    "approved_start_local",
                )
            checked_exclude: Optional[str] = None
            if exclude_permit_id is not None:
                checked_exclude = _non_blank_str(exclude_permit_id, "exclude_permit_id")
            inactive = [
                code for code in fields if self.config.field_inventory[code].status != "ACTIVE"
            ]
            conflicts = self._find_conflicts(
                fields, list(application.event_dates), start_minute, end_minute, checked_exclude
            )
            return {
                "has_conflicts": bool(conflicts),
                "conflicts": conflicts,
                "event_dates": list(application.event_dates),
                "inactive_field_codes": inactive,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    # -- reference readback ------------------------------------------------------------

    @tool
    def get_facility_reference(self) -> dict:
        """Read the permitted facility, its six field codes and the fee schedule used to price an allocation.

        Args:
            None.

        Returns:
            facility (code, name, city, state, country, time zone, public open and close local times, active),
            fields in sort_order with their status, and the fee_schedule rows active for the desk clock's year.
            Read-only.
        """
        try:
            year = _parse_utc(self.config.current_time, "current_time").year
            fee_rows = [
                {
                    "rate_code": rate.rate_code,
                    "unit": rate.unit,
                    "rate_cents": rate.rate_cents,
                    "active_year_start": rate.active_year_start,
                    "active_year_end": rate.active_year_end,
                }
                for rate in sorted(self.config.fee_schedule.values(), key=lambda row: row.rate_code)
                if rate.active_year_start <= year <= rate.active_year_end
            ]
            field_rows = [
                {
                    "field_code": row.field_code,
                    "facility_code": row.facility_code,
                    "sort_order": row.sort_order,
                    "status": row.status,
                }
                for row in sorted(self.config.field_inventory.values(), key=lambda row: (row.sort_order, row.field_code))
            ]
            facility = self.config.facility
            return {
                "facility": {
                    "facility_code": facility.facility_code,
                    "name": facility.name,
                    "city": facility.city,
                    "state": facility.state,
                    "country": facility.country,
                    "time_zone": facility.time_zone,
                    "public_open_local": facility.public_open_local,
                    "public_close_local": facility.public_close_local,
                    "active": facility.active,
                },
                "fields": field_rows,
                "fee_schedule": fee_rows,
            }
        except _Refusal as refusal:
            return refusal.envelope()


TOOL_CLASS = AmesParksFields

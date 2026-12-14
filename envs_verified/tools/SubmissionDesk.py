"""SubmissionDesk — consulate submission desk for a Bristol visa assistance office.

The submission officer mirrors a TripCase application reference plus DocumentVault's
current per-line evidence read, books the visa-application-centre appointment, records
the lodging with the pinned EUR consular fee, and stores the consulate's returned
reference together with its statuses, further-documents requests and changed departures.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


LOCAL_TZ = ZoneInfo("Europe/London")

CENTRES: Dict[str, str] = {
    "LON": "London visa application centre",
    "MAN": "Manchester visa application centre",
    "EDI": "Edinburgh visa application centre",
}

MAPPED_STATUSES: Dict[str, Dict[str, Optional[str]]] = {
    "received": {
        "implies_outstanding_action": None,
        "case_state_effect": "reference_registered",
        "package_state_effect": "accepted_by_consulate",
    },
    "under_examination": {
        "implies_outstanding_action": None,
        "case_state_effect": "reference_registered",
        "package_state_effect": "accepted_by_consulate",
    },
    "further_documents_requested": {
        "implies_outstanding_action": "awaiting_consulate_detail",
        "case_state_effect": "action_required",
        "package_state_effect": "action_required",
    },
    "departure_date_changed": {
        "implies_outstanding_action": "awaiting_consulate_detail",
        "case_state_effect": "action_required",
        "package_state_effect": "action_required",
    },
    "decision_issued": {
        "implies_outstanding_action": None,
        "case_state_effect": "reference_registered",
        "package_state_effect": "accepted_by_consulate",
    },
    "passport_returned": {
        "implies_outstanding_action": None,
        "case_state_effect": "complete",
        "package_state_effect": "complete",
    },
    "closed": {
        "implies_outstanding_action": None,
        "case_state_effect": "complete",
        "package_state_effect": "complete",
    },
    "withdrawn": {
        "implies_outstanding_action": None,
        "case_state_effect": "complete",
        "package_state_effect": "withdrawn",
    },
}

APPOINTMENT_TYPES = ["submission_biometrics", "document_submission_only", "collection"]

CORRECTION_REASON_CODES = [
    "mis_keyed_reference",
    "date_transcription_error",
    "fee_transcription_error",
    "wrong_appointment",
    "wrong_centre",
    "duplicate_record",
    "superseded_by_consulate_update",
]

APPOINTMENT_CANCEL_REASON_CODES = [
    "wrong_appointment",
    "wrong_centre",
    "duplicate_record",
    "superseded_by_consulate_update",
    "appointment_no_longer_needed",
]

VOID_REASON_CODES = [
    "wrong_application_reference",
    "applicant_withdrew",
    "lodged_elsewhere",
    "duplicate_submission",
]

FURTHER_DOCUMENTS_REASON_CODES = [
    "additional_financial_evidence",
    "missing_insurance",
    "accommodation_evidence",
    "itinerary_change",
    "passport_validity",
    "other_consulate_request",
]

FURTHER_DOCUMENTS_CLOSE_REASON_CODES = [
    "evidence_supplied",
    "consulate_waived_request",
    "application_withdrawn",
]

FEE_BAND_CODES = ["adult", "child_6_11", "under_6"]

CHANNELS = ["consulate_portal", "centre_notice", "consulate_email"]

CASE_STATES = [
    "open",
    "appointment_booked",
    "submitted",
    "reference_registered",
    "action_required",
    "complete",
]

OUTSTANDING_ACTIONS = [
    "awaiting_consulate_detail",
    "further_documents_requested",
    "departure_date_changed",
]

LINE_STATUSES = ["satisfied", "missing", "rejected", "pending"]

EVENT_TYPES = [
    "case_reference_recorded",
    "evidence_status_recorded",
    "appointment_recorded",
    "appointment_cancelled",
    "submission_recorded",
    "submission_corrected",
    "submission_voided",
    "returned_reference_recorded",
    "returned_reference_corrected",
    "consulate_status_recorded",
    "further_documents_opened",
    "further_documents_closed",
    "departure_change_recorded",
    "departure_change_closed",
]

OFFICE_POLICY = {
    "time_zone": "Europe/London",
    "office_hours_local": "09:00-17:30",
    "office_hours_start": "09:00",
    "office_hours_end": "17:30",
    "further_documents_response_days": 10,
    "further_documents_response_days_basis": "office_policy",
    "consulate_decision_period_days": 15,
    "consulate_decision_period_enforced_locally": False,
    "lodging_urgency_exception_supported": False,
    "consular_fee_currency": "EUR",
    "fee_conversion_performed": False,
    "local_date_format": "YYYY-MM-DD",
    "local_datetime_format": "YYYY-MM-DDTHH:MM",
    "instant_format": "ISO-8601 with UTC offset",
}

REFERENCE_CATALOGS: Dict[str, object] = {
    "centres": [{"centre_code": c, "label": l} for c, l in CENTRES.items()],
    "mapped_statuses": [
        {
            "mapped_status": k,
            "implies_outstanding_action": v["implies_outstanding_action"],
            "case_state_effect": v["case_state_effect"],
            "package_state_effect": v["package_state_effect"],
        }
        for k, v in MAPPED_STATUSES.items()
    ],
    "appointment_types": list(APPOINTMENT_TYPES),
    "correction_reason_codes": list(CORRECTION_REASON_CODES),
    "appointment_cancel_reason_codes": list(APPOINTMENT_CANCEL_REASON_CODES),
    "void_reason_codes": list(VOID_REASON_CODES),
    "further_documents_reason_codes": list(FURTHER_DOCUMENTS_REASON_CODES),
    "further_documents_close_reason_codes": list(FURTHER_DOCUMENTS_CLOSE_REASON_CODES),
    "fee_band_codes": list(FEE_BAND_CODES),
    "channels": list(CHANNELS),
    "office_policy": OFFICE_POLICY,
    "case_states": list(CASE_STATES),
    "outstanding_actions": list(OUTSTANDING_ACTIONS),
    "evidence_line_statuses": list(LINE_STATUSES),
    "event_types": list(EVENT_TYPES),
}

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-blank ISO-8601 instant with an offset")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be an ISO-8601 instant with an offset, got {value!r}")
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must carry a UTC offset, got {value!r}")
    return parsed


def _parse_local_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD local date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a YYYY-MM-DD local date, got {value!r}")
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a YYYY-MM-DD local date, got {value!r}")
    return parsed


def _parse_local_datetime(value: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a local date-time YYYY-MM-DDTHH:MM")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a local date-time YYYY-MM-DDTHH:MM, got {value!r}")
    if parsed.tzinfo is not None:
        raise ValueError(f"{field} must be a bare Europe/London local date-time, got {value!r}")
    if parsed.strftime("%Y-%m-%dT%H:%M") != value:
        raise ValueError(f"{field} must be a local date-time YYYY-MM-DDTHH:MM, got {value!r}")
    return parsed


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _local_iso(dt: datetime) -> str:
    return dt.astimezone(LOCAL_TZ).isoformat()


def _local_short(dt: datetime) -> str:
    return dt.astimezone(LOCAL_TZ).strftime("%Y-%m-%dT%H:%M")


def _to_local(dt: datetime) -> datetime:
    return dt.astimezone(LOCAL_TZ)


def _money(value: str) -> str:
    try:
        amount = Decimal(value)
    except (InvalidOperation, TypeError):
        raise ValueError(f"amount {value!r} is not a decimal number")
    if not amount.is_finite():
        raise ValueError(f"amount {value!r} is not finite")
    return str(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _is_blank(value: object) -> bool:
    return not isinstance(value, str) or not value.strip()


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class SubmissionCase(BaseModel):
    application_reference: str
    current_case_reference_version: int
    case_state: str = "open"
    current_submission_reference: Optional[str] = None
    current_returned_reference: Optional[str] = None
    outstanding_action: Optional[str] = None
    created_at: str
    updated_at: str
    voided_at: Optional[str] = None
    void_reason_code: Optional[str] = None


class CaseReferenceVersion(BaseModel):
    application_reference: str
    case_reference_version: int
    supersedes_version: Optional[int] = None
    traveler_display_name: str
    nationality: str
    passport_type: str
    residence_country: str
    travel_purpose: str
    intended_departure_date: str
    intended_return_date: str
    stay_days: int
    rule_set_code: str
    rule_version: str
    content_sha256: str
    effective_from: str
    validity_window_start: str
    validity_window_end: str
    max_stay_days: int
    reference_period_days: int
    lodging_window_earliest_days_before_departure: int
    lodging_window_latest_days_before_departure: int
    consular_fee_schedule: Dict[str, str]
    fee_band_code: str
    checklist_version: str
    readiness_standing: str
    readiness_decided_at: str
    rule_pin_status: str
    recorded_at: str
    recorded_at_local: str


class EvidenceLine(BaseModel):
    line_no: int
    requirement_code: str
    label: str
    status: str
    evidence_references: List[str] = Field(default_factory=list)
    document_expiry_date: Optional[str] = None


class EvidenceStatusRead(BaseModel):
    evidence_read_reference: str
    application_reference: str
    checklist_version: str
    case_reference_version: int
    read_at: str
    read_at_local: str
    lines: List[EvidenceLine] = Field(default_factory=list)
    satisfied: int = 0
    missing: int = 0
    rejected: int = 0
    pending: int = 0
    total: int = 0
    blocking_line_nos: List[int] = Field(default_factory=list)
    note: Optional[str] = None
    recorded_at: str


class ConsulateAppointment(BaseModel):
    appointment_reference: str
    application_reference: str
    centre_code: str
    slot_start_local: str
    slot_start_utc: str
    appointment_type: str
    centre_confirmation_reference: str
    status: str = "booked"
    booked_at: str
    cancelled_at: Optional[str] = None
    cancel_reason_code: Optional[str] = None
    supersedes_appointment_reference: Optional[str] = None


class Submission(BaseModel):
    submission_key: str
    submission_reference: str
    version_no: int
    version_status: str = "current"
    supersedes_version: Optional[int] = None
    application_reference: str
    case_reference_version: int
    checklist_version: str
    evidence_read_reference: str
    appointment_reference: str
    centre_code: str
    submitted_at: str
    submitted_at_local: str
    consular_fee_eur: str
    fee_band_code: str
    centre_receipt_reference: str
    package_state: str = "lodged"
    correction_reason_code: Optional[str] = None
    void_reason_code: Optional[str] = None
    note: Optional[str] = None
    recorded_at: str


class ReturnedReference(BaseModel):
    consulate_returned_reference: str
    application_reference: str
    submission_reference: str
    returned_at: str
    returned_at_local: str
    channel: str
    status: str = "active"
    supersedes_returned_reference: Optional[str] = None
    superseded_by: Optional[str] = None
    correction_reason_code: Optional[str] = None
    note: Optional[str] = None


class ConsulateStatusEvent(BaseModel):
    status_event_reference: str
    application_reference: str
    consulate_returned_reference: str
    label_raw: str
    mapped_status: str
    occurred_at: str
    occurred_at_local: str
    source: str
    outstanding_action: Optional[str] = None
    note: Optional[str] = None
    recorded_at: str


class RequiredLine(BaseModel):
    line_no: Optional[int] = None
    requirement_code: Optional[str] = None
    label: str
    description: str


class FurtherDocumentsRequest(BaseModel):
    request_reference: str
    application_reference: str
    consulate_returned_reference: str
    consulate_request_reference: Optional[str] = None
    requested_at: str
    requested_at_local: str
    response_due_date: str
    required_lines: List[RequiredLine] = Field(default_factory=list)
    reason_code: str
    status: str = "open"
    responded_at: Optional[str] = None
    evidence_read_reference: Optional[str] = None
    basis_note: Optional[str] = None
    close_reason_code: Optional[str] = None
    recorded_at: str


class DepartureChangeRecord(BaseModel):
    change_reference: str
    application_reference: str
    consulate_returned_reference: str
    previous_departure_date: str
    new_departure_date: str
    previous_return_date: str
    new_return_date: str
    effective_from: str
    consulate_notice_reference: Optional[str] = None
    rule_recheck_required: bool = True
    status: str = "open"
    note: Optional[str] = None
    recorded_at: str
    closed_at: Optional[str] = None


class SubmissionEvent(BaseModel):
    event_id: str
    application_reference: str
    subject_reference: Optional[str] = None
    event_type: str
    at: str
    at_local: str
    reason_code: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    note: Optional[str] = None


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    submission_cases: Dict[str, SubmissionCase] = Field(default_factory=dict)
    case_reference_versions: Dict[str, CaseReferenceVersion] = Field(default_factory=dict)
    evidence_reads: Dict[str, EvidenceStatusRead] = Field(default_factory=dict)
    appointments: Dict[str, ConsulateAppointment] = Field(default_factory=dict)
    submissions: Dict[str, Submission] = Field(default_factory=dict)
    returned_references: Dict[str, ReturnedReference] = Field(default_factory=dict)
    consulate_status_events: Dict[str, ConsulateStatusEvent] = Field(default_factory=dict)
    further_documents_requests: Dict[str, FurtherDocumentsRequest] = Field(default_factory=dict)
    departure_changes: Dict[str, DepartureChangeRecord] = Field(default_factory=dict)
    submission_events: Dict[str, SubmissionEvent] = Field(default_factory=dict)
    case_seq: int = 0
    case_ref_seq: int = 0
    evidence_read_seq: int = 0
    appointment_seq: int = 0
    submission_seq: int = 0
    returned_reference_seq: int = 0
    status_event_seq: int = 0
    further_documents_seq: int = 0
    departure_change_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    SubmissionCase,
    CaseReferenceVersion,
    EvidenceLine,
    EvidenceStatusRead,
    ConsulateAppointment,
    Submission,
    ReturnedReference,
    ConsulateStatusEvent,
    RequiredLine,
    FurtherDocumentsRequest,
    DepartureChangeRecord,
    SubmissionEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/submission_cases",
        "/evidence_reads",
        "/appointments",
        "/submissions",
        "/returned_references",
        "/consulate_status_events",
        "/further_documents_requests",
        "/departure_changes",
        "/submission_events",
    ],
    "advance": [
        "/returned_references",
        "/consulate_status_events",
        "/further_documents_requests",
        "/departure_changes",
    ],
    "protected": [
        "/submission_events",
    ],
    "collections": {
        "/submission_cases": {
            "key": "application_reference",
            "counter": "/case_seq",
        },
        "/evidence_reads": {
            "key": "evidence_read_reference",
            "counter": "/evidence_read_seq",
        },
        "/appointments": {
            "key": "appointment_reference",
            "counter": "/appointment_seq",
        },
        "/submissions": {
            "key": "submission_key",
            "counter": "/submission_seq",
        },
        "/returned_references": {
            "key": "consulate_returned_reference",
            "counter": "/returned_reference_seq",
        },
        "/consulate_status_events": {
            "key": "status_event_reference",
            "counter": "/status_event_seq",
        },
        "/further_documents_requests": {
            "key": "request_reference",
            "counter": "/further_documents_seq",
        },
        "/departure_changes": {
            "key": "change_reference",
            "counter": "/departure_change_seq",
        },
        "/submission_events": {
            "key": "event_id",
            "counter": "/event_seq",
        },
    },
}


def _case_ref_key(application_reference: str, version: int) -> str:
    return f"{application_reference}#{version}"


# ---------------------------------------------------------------------------
# opening fixtures (upstream TripCase / DocumentVault facts)
# ---------------------------------------------------------------------------


OPENING_APPLICATION_REFERENCE = "TC-2026-000431"
OPENING_CHECKLIST_VERSION = "CL-PT-SS-v4"

OPENING_FEE_SCHEDULE = {"adult": "90.00", "child_6_11": "45.00", "under_6": "0.00"}

OPENING_LINES = [
    {
        "line_no": 1,
        "requirement_code": "PASSPORT_VALIDITY",
        "label": "Passport valid 3 months beyond departure",
        "status": "satisfied",
        "evidence_references": ["DV-000311"],
        "document_expiry_date": "2031-04-02",
    },
    {
        "line_no": 2,
        "requirement_code": "TRAVEL_MEDICAL_INSURANCE",
        "label": "Travel medical insurance covering EUR 30,000",
        "status": "satisfied",
        "evidence_references": ["DV-000312"],
        "document_expiry_date": "2027-09-30",
    },
    {
        "line_no": 3,
        "requirement_code": "ACCOMMODATION",
        "label": "Accommodation booking for the whole stay",
        "status": "satisfied",
        "evidence_references": ["DV-000313"],
        "document_expiry_date": None,
    },
    {
        "line_no": 4,
        "requirement_code": "MEANS_OF_SUBSISTENCE",
        "label": "Bank statements, last 3 months",
        "status": "satisfied",
        "evidence_references": ["DV-000318"],
        "document_expiry_date": None,
    },
    {
        "line_no": 5,
        "requirement_code": "TRAVEL_ITINERARY",
        "label": "Return flight itinerary",
        "status": "satisfied",
        "evidence_references": ["DV-000315"],
        "document_expiry_date": None,
    },
    {
        "line_no": 6,
        "requirement_code": "UK_RESIDENCE",
        "label": "Evidence of UK residence",
        "status": "satisfied",
        "evidence_references": ["DV-000316"],
        "document_expiry_date": None,
    },
]

OPENING_CASE_REFERENCE = {
    "application_reference": OPENING_APPLICATION_REFERENCE,
    "case_reference_version": 1,
    "supersedes_version": None,
    "traveler_display_name": "A. Okafor",
    "nationality": "NG",
    "passport_type": "ordinary",
    "residence_country": "GB",
    "travel_purpose": "short_stay_tourism",
    "intended_departure_date": "2026-09-20",
    "intended_return_date": "2026-09-27",
    "stay_days": 8,
    "rule_set_code": "PT-SCHENGEN-SHORT-STAY",
    "rule_version": "PT-SS-2026.07",
    "effective_from": "2026-07-01",
    "validity_window_start": "2026-07-01",
    "validity_window_end": "2026-12-31",
    "max_stay_days": 90,
    "reference_period_days": 180,
    "lodging_window_earliest_days_before_departure": 180,
    "lodging_window_latest_days_before_departure": 15,
    "consular_fee_schedule": OPENING_FEE_SCHEDULE,
    "fee_band_code": "adult",
    "checklist_version": OPENING_CHECKLIST_VERSION,
    "readiness_standing": "ready",
    "readiness_decided_at": "2026-07-20T13:40:00+00:00",
    "rule_pin_status": "current",
}


def _opening_state() -> dict:
    """Build the complete opening world: upstream facts only, no local submission case."""
    state = MainModel().model_dump()
    # Mirror TripCase's case header as an upstream fact available for record_case_reference:
    # SubmissionDesk itself owns no case until the officer records it, so the seed carries
    # the evidence read DocumentVault published for the same checklist version.
    read = {
        "evidence_read_reference": "EVR-000001",
        "application_reference": OPENING_APPLICATION_REFERENCE,
        "checklist_version": OPENING_CHECKLIST_VERSION,
        "case_reference_version": 1,
        "read_at": "2026-07-20T14:00:00+00:00",
        "read_at_local": "2026-07-20T15:00",
        "lines": OPENING_LINES,
        "note": "DocumentVault read handed to the submission desk at office opening",
        "recorded_at": "2026-07-20T14:00:00+00:00",
    }
    counts = {"satisfied": 0, "missing": 0, "rejected": 0, "pending": 0}
    blocking: List[int] = []
    for line in OPENING_LINES:
        counts[line["status"]] += 1
        if line["status"] in ("missing", "rejected", "pending"):
            blocking.append(line["line_no"])
    read.update(counts)
    read["total"] = len(OPENING_LINES)
    read["blocking_line_nos"] = blocking
    state["evidence_reads"] = {"EVR-000001": read}
    state["evidence_read_seq"] = 1
    return state


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the WorldAuthor cannot check by path permission alone."""
    before_events = before.get("submission_events") or {}
    after_events = after.get("submission_events") or {}
    for key, row in before_events.items():
        if key not in after_events:
            raise ValueError(f"submission_events/{key} is append-only and cannot be removed")
        if after_events[key] != row:
            raise ValueError(
                f"submission_events/{key} is committed history and cannot be changed; "
                f"append a new event instead"
            )

    before_reads = before.get("evidence_reads") or {}
    after_reads = after.get("evidence_reads") or {}
    for key, row in before_reads.items():
        if key not in after_reads:
            raise ValueError(f"evidence_reads/{key} is an immutable dated read and cannot be removed")
        if after_reads[key] != row:
            raise ValueError(
                f"evidence_reads/{key} is an immutable dated read; record a new read "
                f"for checklist {row.get('checklist_version')} instead of re-dating it"
            )

    before_refs = before.get("case_reference_versions") or {}
    after_refs = after.get("case_reference_versions") or {}
    for key, row in before_refs.items():
        if key not in after_refs:
            raise ValueError(
                f"case_reference_versions/{key} is an immutable mirrored version and cannot be removed"
            )
        if after_refs[key] != row:
            raise ValueError(
                f"case_reference_versions/{key} is immutable; record version "
                f"{row.get('case_reference_version', 0) + 1} to supersede it"
            )

    cases = after.get("submission_cases") or {}
    submissions = after.get("submissions") or {}
    returned = after.get("returned_references") or {}
    appts = after.get("appointments") or {}

    # Submission rows are stored under "<submission_reference>#v<version_no>", so a case
    # pointer naming the submission reference is resolved by scanning the rows.
    sub_by_ref: Dict[str, dict] = {}
    for row in submissions.values():
        row_sub_ref = row.get("submission_reference")
        if row_sub_ref is not None:
            sub_by_ref.setdefault(row_sub_ref, row)

    for app_ref, case in cases.items():
        version_no = case.get("current_case_reference_version")
        key = _case_ref_key(app_ref, version_no)
        if key not in after_refs:
            raise ValueError(
                f"submission_cases/{app_ref}: current_case_reference_version {version_no} "
                f"has no mirrored case_reference_versions/{key}"
            )
        sub_ref = case.get("current_submission_reference")
        if sub_ref is not None:
            sub = sub_by_ref.get(sub_ref)
            if sub is None or sub.get("application_reference") != app_ref:
                raise ValueError(
                    f"submission_cases/{app_ref}: current_submission_reference {sub_ref} "
                    f"does not name a submission of this application reference"
                )
        ref = case.get("current_returned_reference")
        if ref is not None:
            row = returned.get(ref)
            if row is None or row.get("application_reference") != app_ref:
                raise ValueError(
                    f"submission_cases/{app_ref}: current_returned_reference {ref} "
                    f"does not name a returned reference of this application reference"
                )

    active_by_submission: Dict[str, List[str]] = {}
    for value, row in returned.items():
        sub_ref = row.get("submission_reference")
        if sub_ref is not None and sub_ref not in sub_by_ref:
            raise ValueError(
                f"returned_references/{value}: submission_reference {sub_ref} does not exist"
            )
        if row.get("status") == "active":
            active_by_submission.setdefault(sub_ref or "", []).append(value)
    for sub_ref, values in active_by_submission.items():
        if len(values) > 1:
            raise ValueError(
                f"returned_references: submission {sub_ref} holds more than one active "
                f"reference ({', '.join(sorted(values))}); supersede the old one instead"
            )

    for appt_ref, row in appts.items():
        centre = row.get("centre_code")
        if centre not in CENTRES:
            raise ValueError(
                f"appointments/{appt_ref}: centre_code {centre!r} is not one of "
                f"{', '.join(CENTRES)}"
            )

    for sub_ref, row in submissions.items():
        app_ref = row.get("application_reference")
        if app_ref not in cases:
            raise ValueError(
                f"submissions/{sub_ref}: application_reference {app_ref} has no submission case"
            )
        appt_ref = row.get("appointment_reference")
        if appt_ref not in appts:
            raise ValueError(
                f"submissions/{sub_ref}: appointment_reference {appt_ref} does not exist"
            )
        schedule = (after_refs.get(_case_ref_key(app_ref, row.get("case_reference_version"))) or {})
        if not schedule:
            raise ValueError(
                f"submissions/{sub_ref}: case_reference_version {row.get('case_reference_version')} "
                f"has no mirrored version for {app_ref}"
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class SubmissionDesk:
    """The consulate submission desk for Portugal short-stay Schengen applications."""

    def __init__(self, config: dict):
        if config:
            self.config = MainModel(**config)
        else:
            self.config = MainModel(**_opening_state())

    # -- internal helpers -------------------------------------------------

    @property
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _next_id(self, prefix: str, seq_attr: str, width: int, taken: List[str]) -> str:
        seq = getattr(self.config, seq_attr) + 1
        while True:
            candidate = f"{prefix}{seq:0{width}d}"
            if candidate not in taken:
                break
            seq += 1
        setattr(self.config, seq_attr, seq)
        return candidate

    def _submission_ids(self) -> List[str]:
        return [s.submission_reference for s in self.config.submissions.values()]

    def _current_ref_version(self, app_ref: str) -> Optional[CaseReferenceVersion]:
        case = self.config.submission_cases.get(app_ref)
        if case is None:
            return None
        return self.config.case_reference_versions.get(
            _case_ref_key(app_ref, case.current_case_reference_version)
        )

    def _ref_version(self, app_ref: str, version: int) -> Optional[CaseReferenceVersion]:
        return self.config.case_reference_versions.get(_case_ref_key(app_ref, version))

    def _case_submissions(self, app_ref: str) -> List[Submission]:
        rows = [s for s in self.config.submissions.values() if s.application_reference == app_ref]
        return sorted(rows, key=lambda s: (s.submission_reference, s.version_no))

    def _current_submission(self, app_ref: str) -> Optional[Submission]:
        case = self.config.submission_cases.get(app_ref)
        if case is None or case.current_submission_reference is None:
            return None
        rows = [
            s
            for s in self.config.submissions.values()
            if s.submission_reference == case.current_submission_reference
            and s.application_reference == app_ref
            and s.version_status == "current"
        ]
        if not rows:
            return None
        return sorted(rows, key=lambda s: s.version_no)[-1]

    def _open_requests(self, app_ref: str) -> List[FurtherDocumentsRequest]:
        return sorted(
            [
                r
                for r in self.config.further_documents_requests.values()
                if r.application_reference == app_ref and r.status == "open"
            ],
            key=lambda r: r.request_reference,
        )

    def _open_changes(self, app_ref: str) -> List[DepartureChangeRecord]:
        return sorted(
            [
                c
                for c in self.config.departure_changes.values()
                if c.application_reference == app_ref and c.status in ("open", "acknowledged")
            ],
            key=lambda c: c.change_reference,
        )

    def _active_reference(self, app_ref: str) -> Optional[ReturnedReference]:
        case = self.config.submission_cases.get(app_ref)
        if case is None or case.current_returned_reference is None:
            return None
        row = self.config.returned_references.get(case.current_returned_reference)
        if row is None or row.status != "active":
            return None
        return row

    def _status_events(self, app_ref: str) -> List[ConsulateStatusEvent]:
        """Every status event recorded for the case, in reporting order (audit view)."""
        rows = [
            e
            for e in self.config.consulate_status_events.values()
            if e.application_reference == app_ref
        ]
        return sorted(rows, key=lambda e: (e.occurred_at, e.status_event_reference))

    def _current_status_events(self, app_ref: str) -> List[ConsulateStatusEvent]:
        """Status events that still bear on the case's current non-voided submission.

        Events recorded against a voided submission, or against a reference that has been
        voided, stay readable as historical evidence but no longer drive case_state or
        package_state.
        """
        current_sub = self._current_submission(app_ref)
        sub_ref = current_sub.submission_reference if current_sub is not None else None
        rows: List[ConsulateStatusEvent] = []
        for event in self.config.consulate_status_events.values():
            if event.application_reference != app_ref:
                continue
            ref = self.config.returned_references.get(event.consulate_returned_reference)
            if ref is None or ref.status == "void":
                continue
            if sub_ref is None or ref.submission_reference != sub_ref:
                continue
            rows.append(event)
        return sorted(rows, key=lambda e: (e.occurred_at, e.status_event_reference))

    def _latest_status(self, app_ref: str) -> Optional[ConsulateStatusEvent]:
        """Latest status event that still applies to the current submission."""
        rows = self._current_status_events(app_ref)
        return rows[-1] if rows else None

    def _recompute(self, app_ref: str) -> None:
        """G1: single shared rule for case_state / outstanding_action.

        Only status events that still bear on the current non-voided submission drive the
        decision, so a replacement lodgement reads as lodged/submitted until a returned
        reference for that submission is recorded.
        """
        case = self.config.submission_cases.get(app_ref)
        if case is None:
            return
        current_sub = self._current_submission(app_ref)
        active_ref = self._active_reference(app_ref)
        open_reqs = self._open_requests(app_ref)
        open_changes = self._open_changes(app_ref)
        latest = self._latest_status(app_ref)

        outstanding: Optional[str] = None
        if open_reqs:
            outstanding = "further_documents_requested"
        elif open_changes:
            outstanding = "departure_date_changed"
        elif latest is not None and latest.outstanding_action == "awaiting_consulate_detail":
            if not self._detail_provided(app_ref, latest):
                outstanding = "awaiting_consulate_detail"
        case.outstanding_action = outstanding

        if outstanding is not None:
            state = "action_required"
        elif (
            latest is not None
            and latest.mapped_status in ("passport_returned", "closed", "withdrawn")
            and current_sub is not None
        ):
            state = "complete"
        elif active_ref is not None:
            state = "reference_registered"
        elif current_sub is not None:
            state = "submitted"
        elif self._booked_appointment(app_ref) is not None:
            state = "appointment_booked"
        else:
            state = "open"
        case.case_state = state
        case.updated_at = self.config.current_time

        if current_sub is not None:
            if outstanding is not None:
                current_sub.package_state = "action_required"
            elif latest is not None and latest.mapped_status == "withdrawn":
                current_sub.package_state = "withdrawn"
            elif (
                latest is not None
                and latest.mapped_status in ("passport_returned", "closed")
            ):
                current_sub.package_state = "complete"
            elif active_ref is not None:
                current_sub.package_state = "accepted_by_consulate"
            else:
                current_sub.package_state = "lodged"

    def _detail_provided(self, app_ref: str, latest: ConsulateStatusEvent) -> bool:
        """True once the detail record behind a detail-implying status has been recorded."""
        if latest.mapped_status == "further_documents_requested":
            return any(
                r.application_reference == app_ref and r.recorded_at >= latest.recorded_at
                for r in self.config.further_documents_requests.values()
            )
        if latest.mapped_status == "departure_date_changed":
            return any(
                c.application_reference == app_ref and c.recorded_at >= latest.recorded_at
                for c in self.config.departure_changes.values()
            )
        return True

    def _booked_appointment(self, app_ref: str) -> Optional[ConsulateAppointment]:
        rows = [
            a
            for a in self.config.appointments.values()
            if a.application_reference == app_ref and a.status == "booked"
        ]
        if not rows:
            return None
        return sorted(rows, key=lambda a: a.appointment_reference)[-1]

    def _append_event(
        self,
        app_ref: str,
        event_type: str,
        subject_reference: Optional[str],
        reason_code: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
        note: Optional[str] = None,
    ) -> SubmissionEvent:
        event_id = self._next_id(
            "EVT-", "event_seq", 6, list(self.config.submission_events.keys())
        )
        now = self.config.current_time
        event = SubmissionEvent(
            event_id=event_id,
            application_reference=app_ref,
            subject_reference=subject_reference,
            event_type=event_type,
            at=now,
            at_local=_local_short(_parse_instant(now, "current_time")),
            reason_code=reason_code,
            changed_fields=list(changed_fields or []),
            note=note,
        )
        self.config.submission_events[event_id] = event
        return event

    def _install(self, snapshot: dict) -> None:
        self.config = MainModel(**snapshot)

    def _snapshot(self) -> dict:
        return self.config.model_dump()

    def _lodging_window(self, version: CaseReferenceVersion) -> dict:
        dep = _parse_local_date(version.intended_departure_date, "intended_departure_date")
        earliest = dep - timedelta(days=version.lodging_window_earliest_days_before_departure)
        latest = dep - timedelta(days=version.lodging_window_latest_days_before_departure)
        return {
            "earliest_lodging_date": earliest.isoformat(),
            "latest_lodging_date": latest.isoformat(),
            "earliest_days_before_departure": version.lodging_window_earliest_days_before_departure,
            "latest_days_before_departure": version.lodging_window_latest_days_before_departure,
            "intended_departure_date": version.intended_departure_date,
        }

    # -- serializers ------------------------------------------------------

    @staticmethod
    def _ref_version_out(v: CaseReferenceVersion) -> dict:
        return v.model_dump()

    @staticmethod
    def _evidence_out(r: EvidenceStatusRead) -> dict:
        return {
            "evidence_read_reference": r.evidence_read_reference,
            "application_reference": r.application_reference,
            "checklist_version": r.checklist_version,
            "case_reference_version": r.case_reference_version,
            "read_at": r.read_at,
            "read_at_local": r.read_at_local,
            "lines": [line.model_dump() for line in r.lines],
            "counts": {
                "satisfied": r.satisfied,
                "missing": r.missing,
                "rejected": r.rejected,
                "pending": r.pending,
                "total": r.total,
            },
            "blocking_line_nos": list(r.blocking_line_nos),
            "note": r.note,
            "recorded_at": r.recorded_at,
        }

    @staticmethod
    def _appointment_out(a: ConsulateAppointment) -> dict:
        return a.model_dump()

    @staticmethod
    def _submission_out(s: Submission) -> dict:
        return s.model_dump()

    @staticmethod
    def _returned_out(r: ReturnedReference) -> dict:
        return r.model_dump()

    @staticmethod
    def _status_out(e: ConsulateStatusEvent) -> dict:
        return e.model_dump()

    @staticmethod
    def _request_out(r: FurtherDocumentsRequest) -> dict:
        return r.model_dump()

    @staticmethod
    def _change_out(c: DepartureChangeRecord) -> dict:
        return c.model_dump()

    @staticmethod
    def _case_out(c: SubmissionCase) -> dict:
        return c.model_dump()

    @staticmethod
    def _event_out(e: SubmissionEvent) -> dict:
        return e.model_dump()

    def _case_summary(self, case: SubmissionCase) -> dict:
        version = self._current_ref_version(case.application_reference)
        return {
            "application_reference": case.application_reference,
            "traveler_display_name": version.traveler_display_name if version else None,
            "case_reference_version": case.current_case_reference_version,
            "intended_departure_date": version.intended_departure_date if version else None,
            "intended_return_date": version.intended_return_date if version else None,
            "case_state": case.case_state,
            "current_submission_reference": case.current_submission_reference,
            "current_returned_reference": case.current_returned_reference,
            "outstanding_action": case.outstanding_action,
            "updated_at": case.updated_at,
        }

    # -- discovery and reads ---------------------------------------------

    @tool
    def get_reference_data(
        self,
        catalog: Literal[
            "centres",
            "mapped_statuses",
            "appointment_types",
            "correction_reason_codes",
            "appointment_cancel_reason_codes",
            "void_reason_codes",
            "further_documents_reason_codes",
            "further_documents_close_reason_codes",
            "fee_band_codes",
            "channels",
            "office_policy",
            "case_states",
            "outstanding_actions",
            "evidence_line_statuses",
            "event_types",
            "all",
        ],
    ) -> dict:
        """Return one closed catalog of the codes this desk requires.

        Use it before booking, lodging or recording a consulate status so no centre,
        status, reason, band or channel code is guessed. EUR fee amounts are not held
        here: they come from the pinned case version's consular_fee_schedule.

        Args:
            catalog: centres, mapped_statuses, appointment_types,
                correction_reason_codes, appointment_cancel_reason_codes,
                void_reason_codes, further_documents_reason_codes,
                further_documents_close_reason_codes, fee_band_codes, channels,
                office_policy, case_states, outstanding_actions,
                evidence_line_statuses, event_types, or all.

        Returns:
            The requested catalog under `catalog` with `values` (or `total` for all),
            plus the office policy labelling local dates, office hours and the
            further-documents response window as office policy.
        """
        if catalog == "all":
            return {
                "catalog": "all",
                "values": REFERENCE_CATALOGS,
                "total": len(REFERENCE_CATALOGS),
                "office_policy": OFFICE_POLICY,
            }
        if not isinstance(catalog, str) or catalog not in REFERENCE_CATALOGS:
            return _err(
                "invalid_catalog",
                "catalog must be one of " + ", ".join(sorted(REFERENCE_CATALOGS)) + ", all",
                "catalog",
            )
        values = REFERENCE_CATALOGS[catalog]
        total = len(values) if isinstance(values, (list, dict)) else 1
        return {
            "catalog": catalog,
            "values": values,
            "total": total,
            "office_policy": OFFICE_POLICY,
        }

    @tool
    def list_application_cases(
        self,
        application_reference: Optional[str] = None,
        traveler_name: Optional[str] = None,
        case_state: Optional[
            Literal[
                "open",
                "appointment_booked",
                "submitted",
                "reference_registered",
                "action_required",
                "complete",
            ]
        ] = None,
        outstanding_action: Optional[
            Literal[
                "none",
                "awaiting_consulate_detail",
                "further_documents_requested",
                "departure_date_changed",
            ]
        ] = None,
        departure_from: Optional[str] = None,
        departure_to: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List SubmissionDesk cases, newest first, to find the case to work on.

        Args:
            application_reference: Exact TripCase application reference, e.g.
                TC-2026-000431.
            traveler_name: Case-insensitive substring of the mirrored traveller name.
            case_state: open, appointment_booked, submitted, reference_registered,
                action_required or complete.
            outstanding_action: none for cases with no outstanding action, else
                awaiting_consulate_detail, further_documents_requested or
                departure_date_changed.
            departure_from: Earliest current intended departure date, YYYY-MM-DD.
            departure_to: Latest current intended departure date, YYYY-MM-DD.
            limit: Page size 1-100; defaults to 20.
            offset: Number of matches to skip; defaults to 0.

        Returns:
            `items` of case summaries (application reference, traveller, current case
            version, planned dates, case state, submission and returned references,
            outstanding action), with `total`, `limit` and `offset` for paging.
        """
        for name, value in (("limit", limit), ("offset", offset)):
            if isinstance(value, bool) or not isinstance(value, int):
                return _err("invalid_argument", f"{name} must be an integer", name)
        if limit < 1 or limit > 100:
            return _err("invalid_limit", "limit must be between 1 and 100", "limit")
        if offset < 0:
            return _err("invalid_offset", "offset must be 0 or greater", "offset")
        if case_state is not None and case_state not in CASE_STATES:
            return _err(
                "invalid_case_state",
                "case_state must be one of " + ", ".join(CASE_STATES),
                "case_state",
            )
        if outstanding_action is not None and outstanding_action not in (
            ["none"] + OUTSTANDING_ACTIONS
        ):
            return _err(
                "invalid_outstanding_action",
                "outstanding_action must be one of none, "
                + ", ".join(OUTSTANDING_ACTIONS),
                "outstanding_action",
            )
        bounds: Dict[str, date] = {}
        for name, value in (("departure_from", departure_from), ("departure_to", departure_to)):
            if value is None:
                continue
            try:
                bounds[name] = _parse_local_date(value, name)
            except ValueError as exc:
                return _err("invalid_date", str(exc), name)

        summaries = [self._case_summary(c) for c in self.config.submission_cases.values()]
        summaries.sort(
            key=lambda row: (row["updated_at"] or "", row["application_reference"]),
            reverse=True,
        )
        matched: List[dict] = []
        for row in summaries:
            if application_reference is not None and row["application_reference"] != application_reference:
                continue
            if traveler_name is not None:
                name = row["traveler_display_name"] or ""
                if not isinstance(traveler_name, str) or traveler_name.lower() not in name.lower():
                    continue
            if case_state is not None and row["case_state"] != case_state:
                continue
            if outstanding_action is not None:
                if outstanding_action == "none":
                    if row["outstanding_action"] is not None:
                        continue
                elif row["outstanding_action"] != outstanding_action:
                    continue
            departure = row["intended_departure_date"]
            if "departure_from" in bounds:
                if departure is None or _parse_local_date(departure, "departure") < bounds["departure_from"]:
                    continue
            if "departure_to" in bounds:
                if departure is None or _parse_local_date(departure, "departure") > bounds["departure_to"]:
                    continue
            matched.append(row)
        return {
            "items": matched[offset : offset + limit],
            "total": len(matched),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_application_case(self, application_reference: str) -> dict:
        """Read one case in full, including the returned-reference handoff block.

        Args:
            application_reference: TripCase application reference of the case, from
                TripCase or from list_application_cases.

        Returns:
            `case`, its `current_case_reference`, every mirrored `case_reference_versions`
            row, `latest_evidence_read`, `appointments`, all `submissions` versions, all
            `returned_references`, the full `consulate_status_events` trail with
            `latest_status_event` scoped to the current submission, open further-documents
            and departure-change records, and a `handoff` block with the returned
            reference, submission instant, appointment instant, mapped consulate status
            and outstanding action for peers to follow.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        version = self._current_ref_version(application_reference)
        reads = sorted(
            [
                r
                for r in self.config.evidence_reads.values()
                if r.application_reference == application_reference
            ],
            key=lambda r: (r.read_at, r.evidence_read_reference),
            reverse=True,
        )
        appts = sorted(
            [
                a
                for a in self.config.appointments.values()
                if a.application_reference == application_reference
            ],
            key=lambda a: a.appointment_reference,
        )
        subs = self._case_submissions(application_reference)
        refs = sorted(
            [
                r
                for r in self.config.returned_references.values()
                if r.application_reference == application_reference
            ],
            key=lambda r: (r.returned_at, r.consulate_returned_reference),
        )
        events = self._status_events(application_reference)
        latest = self._latest_status(application_reference)
        current_sub = self._current_submission(application_reference)
        active_ref = self._active_reference(application_reference)
        appointment_at = None
        if current_sub is not None:
            cited = self.config.appointments.get(current_sub.appointment_reference)
            if cited is not None:
                appointment_at = cited.slot_start_utc
        return {
            "case": self._case_out(case),
            "current_case_reference": self._ref_version_out(version) if version else None,
            "case_reference_versions": [
                self._ref_version_out(v)
                for v in sorted(
                    [
                        v
                        for v in self.config.case_reference_versions.values()
                        if v.application_reference == application_reference
                    ],
                    key=lambda v: v.case_reference_version,
                )
            ],
            "latest_evidence_read": self._evidence_out(reads[0]) if reads else None,
            "appointments": [self._appointment_out(a) for a in appts],
            "submissions": [self._submission_out(s) for s in subs],
            "returned_references": [self._returned_out(r) for r in refs],
            "consulate_status_events": [self._status_out(e) for e in events],
            "latest_status_event": self._status_out(latest) if latest else None,
            "open_further_documents_requests": [
                self._request_out(r) for r in self._open_requests(application_reference)
            ],
            "open_departure_changes": [
                self._change_out(c) for c in self._open_changes(application_reference)
            ],
            "handoff": {
                "application_reference": application_reference,
                "submission_reference": current_sub.submission_reference if current_sub else None,
                "consulate_returned_reference": active_ref.consulate_returned_reference if active_ref else None,
                "reference_status": active_ref.status if active_ref else None,
                "submitted_at": current_sub.submitted_at if current_sub else None,
                "appointment_at": appointment_at,
                "mapped_consulate_status": latest.mapped_status if latest else None,
                "outstanding_action": case.outstanding_action,
                "case_state": case.case_state,
                "superseded_references": [
                    {
                        "consulate_returned_reference": r.consulate_returned_reference,
                        "status": r.status,
                        "superseded_by": r.superseded_by,
                    }
                    for r in refs
                    if r.status != "active"
                ],
            },
        }

    @tool
    def read_evidence_status(
        self,
        application_reference: str,
        evidence_read_reference: Optional[str] = None,
    ) -> dict:
        """Read the mirrored DocumentVault evidence status the officer cites at lodgement.

        Args:
            application_reference: TripCase application reference whose mirrored reads
                are wanted.
            evidence_read_reference: One specific mirrored read, e.g. EVR-000001; omit
                to return every read for the case, newest first.

        Returns:
            `application_reference`, `current_checklist_version` and `reads`, each with
            its lines, counts, blocking_line_nos, read instants and recorded_at, plus
            `total`; a read whose checklist differs from the current one is visible as a
            mismatch.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        version = self._current_ref_version(application_reference)
        rows = [
            r
            for r in self.config.evidence_reads.values()
            if r.application_reference == application_reference
        ]
        if evidence_read_reference is not None:
            row = self.config.evidence_reads.get(evidence_read_reference)
            if row is None or row.application_reference != application_reference:
                return _err(
                    "evidence_read_not_found",
                    f"no mirrored evidence read {evidence_read_reference} exists for {application_reference}",
                    "evidence_read_reference",
                )
            rows = [row]
        rows.sort(key=lambda r: (r.read_at, r.evidence_read_reference), reverse=True)
        return {
            "application_reference": application_reference,
            "current_checklist_version": version.checklist_version if version else None,
            "reads": [self._evidence_out(r) for r in rows],
            "total": len(rows),
        }

    # -- case mirroring ---------------------------------------------------

    @tool
    def record_case_reference(
        self,
        application_reference: str,
        case_reference_version: int,
        traveler_display_name: str,
        nationality: str,
        passport_type: str,
        residence_country: str,
        travel_purpose: str,
        intended_departure_date: str,
        intended_return_date: str,
        rule_set_code: str,
        rule_version: str,
        effective_from: str,
        validity_window_start: str,
        validity_window_end: str,
        max_stay_days: int,
        reference_period_days: int,
        lodging_window_earliest_days_before_departure: int,
        lodging_window_latest_days_before_departure: int,
        consular_fee_schedule: Dict[str, str],
        fee_band_code: str,
        checklist_version: str,
        readiness_standing: Literal["ready", "not_ready", "pending"],
        readiness_decided_at: str,
        rule_pin_status: Literal["current", "withdrawn"],
    ) -> dict:
        """Mirror TripCase's case header and pinned EntryRules facts as a numbered version.

        Creates the SubmissionDesk case on first use and appends the next immutable
        CaseReferenceVersion; every later booking and lodgement rests on it. A moved
        departure date, a re-pinned rule version or a new checklist version must be sent
        as the next version number, never as an edit of an earlier one.

        Args:
            application_reference: TripCase application reference; the case is created
                if absent.
            case_reference_version: TripCase's version number; 1 for a new case, then
                previous + 1.
            traveler_display_name: Traveller name as TripCase reports it.
            nationality: ISO 3166-1 alpha-2 nationality.
            passport_type: Passport type, e.g. ordinary.
            residence_country: ISO 3166-1 alpha-2 country of residence.
            travel_purpose: Purpose, e.g. short_stay_tourism.
            intended_departure_date: Planned departure local date, YYYY-MM-DD.
            intended_return_date: Planned return local date, YYYY-MM-DD.
            rule_set_code: EntryRules rule set code.
            rule_version: Exact EntryRules version TripCase pinned.
            effective_from: Local date the pin takes effect, YYYY-MM-DD.
            validity_window_start: First local date of the pin's validity, YYYY-MM-DD.
            validity_window_end: Last local date of the pin's validity, YYYY-MM-DD.
            max_stay_days: Maximum stay days carried by the pin.
            reference_period_days: Reference period carried by the pin.
            lodging_window_earliest_days_before_departure: Earliest lodging offset in
                days before departure carried by the pin (e.g. 180).
            lodging_window_latest_days_before_departure: Latest lodging offset in days
                before departure carried by the pin (e.g. 15).
            consular_fee_schedule: EUR amounts per band from the pin, as decimal
                strings, e.g. {"adult":"90.00","child_6_11":"45.00","under_6":"0.00"}.
            fee_band_code: adult, child_6_11 or under_6 for this traveller.
            checklist_version: TripCase's current requirement checklist version.
            readiness_standing: ready, not_ready or pending as TripCase decided.
            readiness_decided_at: Instant TripCase decided readiness, ISO 8601 with
                offset; not after the current time.
            rule_pin_status: current or withdrawn as TripCase reports; withdrawn blocks
                lodgement.

        Returns:
            `case`, the new `case_reference` (with derived stay_days, content_sha256 and
            local recorded instant) and `acknowledged_change_reference` when the new
            dates satisfy an open departure change.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        if isinstance(case_reference_version, bool) or not isinstance(case_reference_version, int):
            return _err(
                "invalid_case_reference_version",
                "case_reference_version must be an integer",
                "case_reference_version",
            )
        for name, value in (
            ("traveler_display_name", traveler_display_name),
            ("nationality", nationality),
            ("passport_type", passport_type),
            ("residence_country", residence_country),
            ("travel_purpose", travel_purpose),
            ("rule_set_code", rule_set_code),
            ("rule_version", rule_version),
            ("checklist_version", checklist_version),
        ):
            if _is_blank(value):
                return _err("invalid_argument", f"{name} must be a non-blank string", name)
        ints = {
            "max_stay_days": max_stay_days,
            "reference_period_days": reference_period_days,
            "lodging_window_earliest_days_before_departure": lodging_window_earliest_days_before_departure,
            "lodging_window_latest_days_before_departure": lodging_window_latest_days_before_departure,
        }
        for name, value in ints.items():
            if isinstance(value, bool) or not isinstance(value, int):
                return _err("invalid_argument", f"{name} must be an integer", name)
            if value < 0:
                return _err("invalid_argument", f"{name} must be 0 or greater", name)
        if max_stay_days < 1 or reference_period_days < 1:
            return _err(
                "invalid_argument",
                "max_stay_days and reference_period_days must be at least 1",
                "max_stay_days",
            )
        if lodging_window_latest_days_before_departure > lodging_window_earliest_days_before_departure:
            return _err(
                "invalid_argument",
                "lodging_window_latest_days_before_departure cannot exceed "
                "lodging_window_earliest_days_before_departure",
                "lodging_window_latest_days_before_departure",
            )
        dates: Dict[str, date] = {}
        for name, value in (
            ("intended_departure_date", intended_departure_date),
            ("intended_return_date", intended_return_date),
            ("effective_from", effective_from),
            ("validity_window_start", validity_window_start),
            ("validity_window_end", validity_window_end),
        ):
            try:
                dates[name] = _parse_local_date(value, name)
            except ValueError as exc:
                return _err("invalid_date", str(exc), name)
        if dates["intended_return_date"] < dates["intended_departure_date"]:
            return _err(
                "invalid_date_range",
                f"intended_return_date {intended_return_date} is before intended_departure_date "
                f"{intended_departure_date}",
                "intended_return_date",
            )
        if dates["validity_window_end"] < dates["validity_window_start"]:
            return _err(
                "invalid_date_range",
                f"validity_window_end {validity_window_end} is before validity_window_start "
                f"{validity_window_start}",
                "validity_window_end",
            )
        if not isinstance(consular_fee_schedule, dict) or not consular_fee_schedule:
            return _err(
                "invalid_fee_schedule",
                "consular_fee_schedule must be an object of band code to EUR decimal string",
                "consular_fee_schedule",
            )
        schedule: Dict[str, str] = {}
        for band, amount in consular_fee_schedule.items():
            if band not in FEE_BAND_CODES:
                return _err(
                    "invalid_fee_band",
                    f"consular_fee_schedule band {band!r} must be one of "
                    + ", ".join(FEE_BAND_CODES),
                    "consular_fee_schedule",
                )
            if not isinstance(amount, str):
                return _err(
                    "invalid_fee_schedule",
                    f"consular_fee_schedule[{band}] must be a decimal string, e.g. \"90.00\"",
                    "consular_fee_schedule",
                )
            try:
                schedule[band] = _money(amount)
            except ValueError as exc:
                return _err("invalid_fee_schedule", str(exc), "consular_fee_schedule")
        if fee_band_code not in FEE_BAND_CODES:
            return _err(
                "invalid_fee_band",
                "fee_band_code must be one of " + ", ".join(FEE_BAND_CODES),
                "fee_band_code",
            )
        if fee_band_code not in schedule:
            return _err(
                "invalid_fee_schedule",
                f"consular_fee_schedule has no amount for band {fee_band_code}",
                "consular_fee_schedule",
            )
        if readiness_standing not in ("ready", "not_ready", "pending"):
            return _err(
                "invalid_readiness_standing",
                "readiness_standing must be ready, not_ready or pending",
                "readiness_standing",
            )
        if rule_pin_status not in ("current", "withdrawn"):
            return _err(
                "invalid_rule_pin_status",
                "rule_pin_status must be current or withdrawn",
                "rule_pin_status",
            )
        try:
            decided_at = _parse_instant(readiness_decided_at, "readiness_decided_at")
        except ValueError as exc:
            return _err("invalid_instant", str(exc), "readiness_decided_at")
        now = self._now
        if decided_at > now:
            return _err(
                "readiness_decision_in_future",
                f"readiness_decided_at {readiness_decided_at} is after the current time "
                f"{self.config.current_time}",
                "readiness_decided_at",
            )

        case = self.config.submission_cases.get(application_reference)
        if case is None:
            if case_reference_version != 1:
                return _err(
                    "version_out_of_sequence",
                    f"case_reference_version {case_reference_version} was supplied but "
                    f"{application_reference} has no case yet; record version 1 first",
                    "case_reference_version",
                )
        else:
            expected = case.current_case_reference_version + 1
            if case_reference_version != expected:
                return _err(
                    "version_out_of_sequence",
                    f"case_reference_version {case_reference_version} was supplied but "
                    f"{application_reference} already holds version "
                    f"{case.current_case_reference_version}; record version {expected} to supersede it",
                    "case_reference_version",
                )

        key = _case_ref_key(application_reference, case_reference_version)
        if key in self.config.case_reference_versions:
            return _err(
                "version_out_of_sequence",
                f"case_reference_versions/{key} already exists and is immutable",
                "case_reference_version",
            )

        stay_days = (dates["intended_return_date"] - dates["intended_departure_date"]).days + 1
        content = {
            "application_reference": application_reference,
            "case_reference_version": case_reference_version,
            "traveler_display_name": traveler_display_name,
            "nationality": nationality,
            "passport_type": passport_type,
            "residence_country": residence_country,
            "travel_purpose": travel_purpose,
            "intended_departure_date": intended_departure_date,
            "intended_return_date": intended_return_date,
            "rule_set_code": rule_set_code,
            "rule_version": rule_version,
            "effective_from": effective_from,
            "validity_window_start": validity_window_start,
            "validity_window_end": validity_window_end,
            "max_stay_days": max_stay_days,
            "reference_period_days": reference_period_days,
            "lodging_window_earliest_days_before_departure": lodging_window_earliest_days_before_departure,
            "lodging_window_latest_days_before_departure": lodging_window_latest_days_before_departure,
            "consular_fee_schedule": schedule,
            "fee_band_code": fee_band_code,
            "checklist_version": checklist_version,
            "readiness_standing": readiness_standing,
            "readiness_decided_at": readiness_decided_at,
            "rule_pin_status": rule_pin_status,
        }
        content_sha256 = hashlib.sha256(
            json.dumps(content, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        version = CaseReferenceVersion(
            application_reference=application_reference,
            case_reference_version=case_reference_version,
            supersedes_version=case_reference_version - 1 if case_reference_version > 1 else None,
            traveler_display_name=traveler_display_name,
            nationality=nationality,
            passport_type=passport_type,
            residence_country=residence_country,
            travel_purpose=travel_purpose,
            intended_departure_date=intended_departure_date,
            intended_return_date=intended_return_date,
            stay_days=stay_days,
            rule_set_code=rule_set_code,
            rule_version=rule_version,
            content_sha256=content_sha256,
            effective_from=effective_from,
            validity_window_start=validity_window_start,
            validity_window_end=validity_window_end,
            max_stay_days=max_stay_days,
            reference_period_days=reference_period_days,
            lodging_window_earliest_days_before_departure=lodging_window_earliest_days_before_departure,
            lodging_window_latest_days_before_departure=lodging_window_latest_days_before_departure,
            consular_fee_schedule=schedule,
            fee_band_code=fee_band_code,
            checklist_version=checklist_version,
            readiness_standing=readiness_standing,
            readiness_decided_at=readiness_decided_at,
            rule_pin_status=rule_pin_status,
            recorded_at=self.config.current_time,
            recorded_at_local=_local_short(now),
        )

        acknowledged = None
        for change in self._open_changes(application_reference):
            if (
                change.new_departure_date == intended_departure_date
                and change.new_return_date == intended_return_date
            ):
                change.status = "acknowledged"
                acknowledged = change.change_reference
                break

        if case is None:
            self.config.case_seq += 1
            case = SubmissionCase(
                application_reference=application_reference,
                current_case_reference_version=case_reference_version,
                case_state="open",
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            self.config.submission_cases[application_reference] = case
        else:
            case.current_case_reference_version = case_reference_version
        self.config.case_reference_versions[key] = version
        self._append_event(
            application_reference,
            "case_reference_recorded",
            f"{application_reference}#v{case_reference_version}",
            changed_fields=["case_reference_version"],
            note=f"pinned rule {rule_version} / checklist {checklist_version}",
        )
        self._recompute(application_reference)
        return {
            "case": {
                "application_reference": case.application_reference,
                "current_case_reference_version": case.current_case_reference_version,
                "case_state": case.case_state,
                "outstanding_action": case.outstanding_action,
            },
            "case_reference": self._ref_version_out(version),
            "acknowledged_change_reference": acknowledged,
        }

    @tool
    def record_evidence_status(
        self,
        application_reference: str,
        checklist_version: str,
        read_at: str,
        lines: List[Dict[str, object]],
        note: Optional[str] = None,
    ) -> dict:
        """Mirror a DocumentVault per-line evidence read as an immutable dated record.

        The read must cover the case's current checklist version and must not be dated
        after the current time or before the mirrored case version it rests on. Counts
        and blocking line numbers are derived here, never taken from the caller.

        Args:
            application_reference: TripCase application reference the read covers.
            checklist_version: Checklist version the read covers; must equal the
                case's current one.
            read_at: Instant DocumentVault took the read, ISO 8601 with offset.
            lines: Requirement lines as reported; each object has line_no (integer),
                requirement_code (string), label (string), status (satisfied, missing,
                rejected or pending), evidence_references (array of strings) and
                document_expiry_date (YYYY-MM-DD or null).
            note: Optional remark carried from DocumentVault.

        Returns:
            The stored `evidence_read` with its minted reference, lines, derived counts
            and blocking_line_nos; cite that reference when checking readiness or
            lodging.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}; "
                f"record the TripCase case reference first",
                "application_reference",
            )
        version = self._current_ref_version(application_reference)
        if version is None:
            return _err(
                "case_reference_missing",
                f"{application_reference} has no current mirrored case reference version",
                "application_reference",
            )
        if checklist_version != version.checklist_version:
            return _err(
                "checklist_version_mismatch",
                f"read covers checklist {checklist_version} but the case is on "
                f"{version.checklist_version}",
                "checklist_version",
            )
        try:
            read_instant = _parse_instant(read_at, "read_at")
        except ValueError as exc:
            return _err("invalid_instant", str(exc), "read_at")
        if read_instant > self._now:
            return _err(
                "read_in_future",
                f"read_at {read_at} is after the current time {self.config.current_time}",
                "read_at",
            )
        if read_instant < _parse_instant(version.recorded_at, "recorded_at"):
            return _err(
                "evidence_read_stale",
                f"read_at {read_at} is before the cited case version was recorded at "
                f"{version.recorded_at}; take a fresh DocumentVault read",
                "read_at",
            )
        if not isinstance(lines, list) or not lines:
            return _err(
                "invalid_lines",
                "lines must be a non-empty array of requirement-line objects",
                "lines",
            )
        parsed_lines: List[EvidenceLine] = []
        seen: List[int] = []
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                return _err("invalid_lines", f"lines[{index}] must be an object", "lines")
            line_no = raw.get("line_no")
            if isinstance(line_no, bool) or not isinstance(line_no, int):
                return _err(
                    "invalid_lines",
                    f"lines[{index}].line_no must be an integer",
                    "lines",
                )
            if line_no in seen:
                return _err(
                    "invalid_lines",
                    f"lines[{index}].line_no {line_no} is duplicated",
                    "lines",
                )
            seen.append(line_no)
            status = raw.get("status")
            if status not in LINE_STATUSES:
                return _err(
                    "invalid_line_status",
                    f"lines[{index}].status must be one of " + ", ".join(LINE_STATUSES),
                    "lines",
                )
            requirement_code = raw.get("requirement_code")
            label = raw.get("label")
            if _is_blank(requirement_code) or _is_blank(label):
                return _err(
                    "invalid_lines",
                    f"lines[{index}].requirement_code and lines[{index}].label must be "
                    f"non-blank strings",
                    "lines",
                )
            refs = raw.get("evidence_references", [])
            if refs is None:
                refs = []
            if not isinstance(refs, list) or any(not isinstance(r, str) for r in refs):
                return _err(
                    "invalid_lines",
                    f"lines[{index}].evidence_references must be an array of strings",
                    "lines",
                )
            expiry = raw.get("document_expiry_date")
            if expiry is not None:
                try:
                    _parse_local_date(expiry, "document_expiry_date")
                except ValueError as exc:
                    return _err("invalid_date", f"lines[{index}]: {exc}", "lines")
            parsed_lines.append(
                EvidenceLine(
                    line_no=line_no,
                    requirement_code=requirement_code,
                    label=label,
                    status=status,
                    evidence_references=list(refs),
                    document_expiry_date=expiry,
                )
            )
        counts = {"satisfied": 0, "missing": 0, "rejected": 0, "pending": 0}
        blocking: List[int] = []
        for line in parsed_lines:
            counts[line.status] += 1
            if line.status in ("missing", "rejected", "pending"):
                blocking.append(line.line_no)
        read_ref = self._next_id(
            "EVR-", "evidence_read_seq", 6, list(self.config.evidence_reads.keys())
        )
        record = EvidenceStatusRead(
            evidence_read_reference=read_ref,
            application_reference=application_reference,
            checklist_version=checklist_version,
            case_reference_version=version.case_reference_version,
            read_at=read_at,
            read_at_local=_local_short(read_instant),
            lines=parsed_lines,
            satisfied=counts["satisfied"],
            missing=counts["missing"],
            rejected=counts["rejected"],
            pending=counts["pending"],
            total=len(parsed_lines),
            blocking_line_nos=sorted(blocking),
            note=note,
            recorded_at=self.config.current_time,
        )
        self.config.evidence_reads[read_ref] = record
        self._append_event(
            application_reference,
            "evidence_status_recorded",
            read_ref,
            changed_fields=["evidence_reads"],
            note=note,
        )
        self._recompute(application_reference)
        return {"evidence_read": self._evidence_out(record)}

    @tool
    def check_submission_readiness(
        self,
        application_reference: str,
        evidence_read_reference: str,
        appointment_reference: str,
        proposed_submitted_at: str,
    ) -> dict:
        """Preview whether a lodging would be accepted, without creating a submission.

        Reports the same findings submit_application would refuse on, in evaluation
        order, plus the lodging window computed from the pinned rule version.

        Args:
            application_reference: TripCase application reference to check.
            evidence_read_reference: Mirrored evidence read the officer intends to cite,
                e.g. EVR-000001.
            appointment_reference: Appointment the officer intends to cite, e.g.
                APT-000001.
            proposed_submitted_at: Intended lodging instant, ISO 8601 with offset.

        Returns:
            `ready` plus the ordered `findings` array (code, severity, message, field),
            the `lodging_window` from the pin and the current `case_state`; a case with
            findings still returns success with ready false.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        try:
            proposed = _parse_instant(proposed_submitted_at, "proposed_submitted_at")
        except ValueError as exc:
            return _err("invalid_instant", str(exc), "proposed_submitted_at")
        findings: List[dict] = []
        version = self._current_ref_version(application_reference)
        if version is None:
            findings.append(
                {
                    "code": "case_reference_missing",
                    "severity": "blocking",
                    "message": f"{application_reference} has no current mirrored case reference version",
                    "field": "application_reference",
                }
            )
            return {
                "application_reference": application_reference,
                "ready": False,
                "findings": findings,
                "lodging_window": None,
                "case_state": case.case_state,
            }
        if version.readiness_standing != "ready":
            findings.append(
                {
                    "code": "case_not_ready",
                    "severity": "blocking",
                    "message": f"TripCase reports readiness {version.readiness_standing}; "
                    f"SubmissionDesk does not overrule that decision",
                    "field": "readiness_standing",
                }
            )
        if version.rule_pin_status != "current":
            findings.append(
                {
                    "code": "rule_pin_withdrawn",
                    "severity": "blocking",
                    "message": f"rule pin {version.rule_version} is {version.rule_pin_status}",
                    "field": "rule_pin_status",
                }
            )
        open_reqs = self._open_requests(application_reference)
        open_changes = self._open_changes(application_reference)
        if open_reqs or open_changes:
            parts = [r.request_reference for r in open_reqs] + [c.change_reference for c in open_changes]
            findings.append(
                {
                    "code": "case_action_outstanding",
                    "severity": "blocking",
                    "message": "open follow-up on this case: " + ", ".join(parts),
                    "field": "application_reference",
                }
            )
        read = self.config.evidence_reads.get(evidence_read_reference)
        if read is None or read.application_reference != application_reference:
            findings.append(
                {
                    "code": "evidence_read_missing",
                    "severity": "blocking",
                    "message": f"no mirrored evidence read {evidence_read_reference} exists for "
                    f"{application_reference}",
                    "field": "evidence_read_reference",
                }
            )
        else:
            if read.checklist_version != version.checklist_version:
                findings.append(
                    {
                        "code": "evidence_read_checklist_mismatch",
                        "severity": "blocking",
                        "message": f"read {read.evidence_read_reference} covers checklist "
                        f"{read.checklist_version} but the case is on {version.checklist_version}",
                        "field": "evidence_read_reference",
                    }
                )
            if _parse_instant(read.read_at, "read_at") < _parse_instant(version.recorded_at, "recorded_at"):
                findings.append(
                    {
                        "code": "evidence_read_stale",
                        "severity": "blocking",
                        "message": f"evidence read {read.evidence_read_reference} was taken at "
                        f"{read.read_at}, before the cited case version was recorded at "
                        f"{version.recorded_at}",
                        "field": "evidence_read_reference",
                    }
                )
            if read.blocking_line_nos:
                findings.append(
                    {
                        "code": "evidence_outstanding",
                        "severity": "blocking",
                        "message": "DocumentVault reports line(s) "
                        + ", ".join(str(n) for n in read.blocking_line_nos)
                        + " missing, rejected or pending",
                        "field": "evidence_read_reference",
                    }
                )
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None or appointment.application_reference != application_reference:
            findings.append(
                {
                    "code": "appointment_missing",
                    "severity": "blocking",
                    "message": f"no appointment {appointment_reference} exists for "
                    f"{application_reference}",
                    "field": "appointment_reference",
                }
            )
        else:
            if appointment.status not in ("booked", "attended"):
                findings.append(
                    {
                        "code": "appointment_missing",
                        "severity": "blocking",
                        "message": f"appointment {appointment_reference} is {appointment.status}, not "
                        f"booked or attended",
                        "field": "appointment_reference",
                    }
                )
            elif _parse_instant(appointment.slot_start_utc, "slot_start_utc") > proposed:
                findings.append(
                    {
                        "code": "appointment_after_lodgement",
                        "severity": "blocking",
                        "message": f"appointment {appointment_reference} starts at "
                        f"{appointment.slot_start_utc}, after the proposed lodging instant "
                        f"{proposed_submitted_at}",
                        "field": "appointment_reference",
                    }
                )
        if proposed > self._now:
            findings.append(
                {
                    "code": "submission_in_future",
                    "severity": "blocking",
                    "message": f"proposed_submitted_at {proposed_submitted_at} is after the current "
                    f"time {self.config.current_time}",
                    "field": "proposed_submitted_at",
                }
            )
        window = self._lodging_window(version)
        lodging_date = _to_local(proposed).date()
        earliest = _parse_local_date(window["earliest_lodging_date"], "earliest_lodging_date")
        latest = _parse_local_date(window["latest_lodging_date"], "latest_lodging_date")
        if lodging_date < earliest or lodging_date > latest:
            findings.append(
                {
                    "code": "outside_lodging_window",
                    "severity": "blocking",
                    "message": f"{lodging_date.isoformat()} is outside the pinned lodging window "
                    f"{window['earliest_lodging_date']} to {window['latest_lodging_date']} for "
                    f"departure {window['intended_departure_date']}",
                    "field": "proposed_submitted_at",
                }
            )
        return {
            "application_reference": application_reference,
            "ready": not findings,
            "findings": findings,
            "lodging_window": window,
            "case_state": case.case_state,
        }

    @tool
    def record_consulate_appointment(
        self,
        application_reference: str,
        centre_code: Literal["LON", "MAN", "EDI"],
        slot_start_local: str,
        appointment_type: Literal[
            "submission_biometrics", "document_submission_only", "collection"
        ],
        centre_confirmation_reference: str,
    ) -> dict:
        """Book the visa-application-centre slot that the lodgement will cite.

        The slot is a Europe/London local date-time inside office hours 09:00-17:30 and
        not before the current time. A new booking supersedes any earlier booked
        appointment, which stays readable as superseded.

        Args:
            application_reference: TripCase application reference the slot is for.
            centre_code: LON, MAN or EDI; Bristol travellers ordinarily use LON.
            slot_start_local: Slot start as a bare Europe/London local date-time,
                YYYY-MM-DDTHH:MM, e.g. 2026-08-24T10:30.
            appointment_type: submission_biometrics or document_submission_only;
                collection only when a decision_issued or passport_returned status is
                already recorded for the case.
            centre_confirmation_reference: The centre's own confirmation reference,
                stored verbatim.

        Returns:
            The booked `appointment` with its minted reference, UTC and local slot
            instants, `case_state`, and `superseded_appointment_reference` when an earlier
            booking was replaced.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        if centre_code not in CENTRES:
            return _err(
                "invalid_centre_code",
                "centre_code must be one of " + ", ".join(CENTRES),
                "centre_code",
            )
        if appointment_type not in APPOINTMENT_TYPES:
            return _err(
                "invalid_appointment_type",
                "appointment_type must be one of " + ", ".join(APPOINTMENT_TYPES),
                "appointment_type",
            )
        if _is_blank(centre_confirmation_reference):
            return _err(
                "invalid_centre_confirmation_reference",
                "centre_confirmation_reference must be a non-blank string",
                "centre_confirmation_reference",
            )
        try:
            local_start = _parse_local_datetime(slot_start_local, "slot_start_local")
        except ValueError as exc:
            return _err("invalid_local_datetime", str(exc), "slot_start_local")
        start_minutes = local_start.hour * 60 + local_start.minute
        if start_minutes < 9 * 60 or start_minutes > 17 * 60 + 30:
            return _err(
                "slot_outside_office_hours",
                f"slot_start_local {slot_start_local} is outside office hours 09:00-17:30 "
                f"Europe/London",
                "slot_start_local",
            )
        slot_instant = local_start.replace(tzinfo=LOCAL_TZ)
        if slot_instant < self._now:
            return _err(
                "slot_in_past",
                f"slot_start_local {slot_start_local} is before the current time",
                "slot_start_local",
            )
        if appointment_type == "collection":
            decision_statuses = {"decision_issued", "passport_returned"}
            if not any(
                e.mapped_status in decision_statuses for e in self._status_events(application_reference)
            ):
                return _err(
                    "collection_not_permitted",
                    "a collection appointment requires a recorded decision_issued or "
                    "passport_returned consulate status for this case",
                    "appointment_type",
                )
        previous = self._booked_appointment(application_reference)
        appt_ref = self._next_id(
            "APT-", "appointment_seq", 6, list(self.config.appointments.keys())
        )
        appointment = ConsulateAppointment(
            appointment_reference=appt_ref,
            application_reference=application_reference,
            centre_code=centre_code,
            slot_start_local=slot_start_local,
            slot_start_utc=_iso(slot_instant),
            appointment_type=appointment_type,
            centre_confirmation_reference=centre_confirmation_reference,
            status="booked",
            booked_at=self.config.current_time,
            supersedes_appointment_reference=previous.appointment_reference if previous else None,
        )
        if previous is not None:
            previous.status = "superseded"
            previous.cancel_reason_code = "superseded_by_consulate_update"
        self.config.appointments[appt_ref] = appointment
        self._append_event(
            application_reference,
            "appointment_recorded",
            appt_ref,
            changed_fields=["appointments"],
            note=f"{centre_code} {slot_start_local}",
        )
        self._recompute(application_reference)
        return {
            "appointment": self._appointment_out(appointment),
            "case_state": case.case_state,
            "superseded_appointment_reference": (
                previous.appointment_reference if previous else None
            ),
        }

    @tool
    def cancel_consulate_appointment(
        self,
        application_reference: str,
        appointment_reference: str,
        cancel_reason_code: Literal[
            "wrong_appointment",
            "wrong_centre",
            "duplicate_record",
            "superseded_by_consulate_update",
            "appointment_no_longer_needed",
        ],
    ) -> dict:
        """Cancel a booked centre appointment with a reason code; the record stays readable.

        Args:
            application_reference: TripCase application reference the appointment belongs to.
            appointment_reference: Appointment to cancel, e.g. APT-000001.
            cancel_reason_code: wrong_appointment, wrong_centre, duplicate_record,
                superseded_by_consulate_update or appointment_no_longer_needed.

        Returns:
            The cancelled `appointment` (status, cancelled_at, cancel_reason_code) and the
            recomputed `case_state`; a cancelled appointment remains visible through
            get_application_case.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        if cancel_reason_code not in APPOINTMENT_CANCEL_REASON_CODES:
            return _err(
                "invalid_reason_code",
                "cancel_reason_code must be one of " + ", ".join(APPOINTMENT_CANCEL_REASON_CODES),
                "cancel_reason_code",
            )
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None or appointment.application_reference != application_reference:
            return _err(
                "appointment_not_found",
                f"no appointment {appointment_reference} exists for {application_reference}",
                "appointment_reference",
            )
        if appointment.status != "booked":
            return _err(
                "appointment_not_cancellable",
                f"appointment {appointment_reference} is {appointment.status}, not booked",
                "appointment_reference",
            )
        current = self._current_submission(application_reference)
        if current is not None and current.appointment_reference == appointment_reference:
            return _err(
                "appointment_in_use",
                f"appointment {appointment_reference} is cited by current submission "
                f"{current.submission_reference}; correct or void the submission first",
                "appointment_reference",
            )
        appointment.status = "cancelled"
        appointment.cancelled_at = self.config.current_time
        appointment.cancel_reason_code = cancel_reason_code
        self._append_event(
            application_reference,
            "appointment_cancelled",
            appointment_reference,
            reason_code=cancel_reason_code,
            changed_fields=["appointments"],
        )
        self._recompute(application_reference)
        return {
            "appointment": self._appointment_out(appointment),
            "case_state": case.case_state,
        }

    @tool
    def submit_application(
        self,
        application_reference: str,
        case_reference_version: int,
        evidence_read_reference: str,
        appointment_reference: str,
        centre_code: Literal["LON", "MAN", "EDI"],
        submitted_at: str,
        centre_receipt_reference: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record the actual consulate lodgement and mint the local submission reference.

        Rests on the case's current mirrored version: it refuses a stale case version, a
        not-ready readiness standing, a withdrawn rule pin, an open follow-up, an
        evidence read that is missing, covers another checklist or predates the cited
        version, blocking evidence lines, a missing or later appointment, a future
        lodging instant, a lodging date outside the pinned window, and a second current
        submission. The EUR consular fee is transcribed from the pin, never converted.

        Args:
            application_reference: TripCase application reference being lodged.
            case_reference_version: Mirrored case version the lodgement rests on; must be
                the case's current version.
            evidence_read_reference: Mirrored DocumentVault read being cited, e.g.
                EVR-000001.
            appointment_reference: Appointment cited by the lodgement; its slot must not
                be after submitted_at.
            centre_code: LON, MAN or EDI; must equal the appointment's centre.
            submitted_at: Lodging instant, ISO 8601 with offset; not in the future and
                inside the pin's lodging window.
            centre_receipt_reference: Receipt reference printed on the centre's receipt,
                stored verbatim.
            note: Optional short remark carried to the event trail.

        Returns:
            The lodged `submission` (reference, version, EUR fee and band, package state),
            the `appointment` now marked attended, the recomputed `case_state`, and the
            `case` pointers.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        if isinstance(case_reference_version, bool) or not isinstance(case_reference_version, int):
            return _err(
                "invalid_case_reference_version",
                "case_reference_version must be an integer",
                "case_reference_version",
            )
        if centre_code not in CENTRES:
            return _err(
                "invalid_centre_code",
                "centre_code must be one of " + ", ".join(CENTRES),
                "centre_code",
            )
        if _is_blank(centre_receipt_reference):
            return _err(
                "invalid_centre_receipt_reference",
                "centre_receipt_reference must be a non-blank string",
                "centre_receipt_reference",
            )
        try:
            submitted = _parse_instant(submitted_at, "submitted_at")
        except ValueError as exc:
            return _err("invalid_instant", str(exc), "submitted_at")

        version = self._current_ref_version(application_reference)
        if version is None:
            return _err(
                "case_reference_missing",
                f"{application_reference} has no current mirrored case reference version",
                "case_reference_version",
            )
        if case_reference_version != case.current_case_reference_version:
            return _err(
                "case_reference_not_current",
                f"case_reference_version {case_reference_version} is not the case's current "
                f"version {case.current_case_reference_version}",
                "case_reference_version",
            )
        if version.readiness_standing != "ready":
            return _err(
                "case_not_ready",
                f"TripCase reports readiness {version.readiness_standing}; SubmissionDesk does "
                f"not overrule that decision",
                "case_reference_version",
            )
        if version.rule_pin_status != "current":
            return _err(
                "rule_pin_withdrawn",
                f"rule pin {version.rule_version} is {version.rule_pin_status}; lodgement is blocked",
                "case_reference_version",
            )
        open_reqs = self._open_requests(application_reference)
        open_changes = self._open_changes(application_reference)
        if open_reqs or open_changes:
            refs = [r.request_reference for r in open_reqs] + [
                c.change_reference for c in open_changes
            ]
            return _err(
                "case_action_outstanding",
                "the case has an open follow-up (" + ", ".join(refs) + "); resolve it first",
                "application_reference",
            )
        read = self.config.evidence_reads.get(evidence_read_reference)
        if read is None or read.application_reference != application_reference:
            return _err(
                "evidence_read_missing",
                f"no mirrored evidence read {evidence_read_reference} exists for "
                f"{application_reference}",
                "evidence_read_reference",
            )
        if read.checklist_version != version.checklist_version:
            return _err(
                "evidence_read_checklist_mismatch",
                f"read {evidence_read_reference} covers checklist {read.checklist_version} but "
                f"the case is on {version.checklist_version}",
                "evidence_read_reference",
            )
        if _parse_instant(read.read_at, "read_at") < _parse_instant(version.recorded_at, "recorded_at"):
            return _err(
                "evidence_read_stale",
                f"evidence read {evidence_read_reference} was taken at {read.read_at}, before the "
                f"cited case version was recorded at {version.recorded_at}",
                "evidence_read_reference",
            )
        if read.blocking_line_nos:
            return _err(
                "evidence_outstanding",
                "DocumentVault reports line(s) "
                + ", ".join(str(n) for n in read.blocking_line_nos)
                + " missing, rejected or pending; the package is not complete",
                "evidence_read_reference",
            )
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None or appointment.application_reference != application_reference:
            return _err(
                "appointment_missing",
                f"no appointment {appointment_reference} exists for {application_reference}",
                "appointment_reference",
            )
        if appointment.status not in ("booked", "attended"):
            return _err(
                "appointment_missing",
                f"appointment {appointment_reference} is {appointment.status}, not booked or attended",
                "appointment_reference",
            )
        if _parse_instant(appointment.slot_start_utc, "slot_start_utc") > submitted:
            return _err(
                "appointment_after_lodgement",
                f"appointment {appointment_reference} starts at {appointment.slot_start_utc}, after "
                f"the submitted_at {submitted_at}",
                "appointment_reference",
            )
        if centre_code != appointment.centre_code:
            return _err(
                "centre_mismatch",
                f"centre_code {centre_code} does not match appointment "
                f"{appointment_reference} centre {appointment.centre_code}",
                "centre_code",
            )
        if submitted > self._now:
            return _err(
                "submission_in_future",
                f"submitted_at {submitted_at} is after the current time {self.config.current_time}",
                "submitted_at",
            )
        window = self._lodging_window(version)
        lodging_date = _to_local(submitted).date()
        earliest = _parse_local_date(window["earliest_lodging_date"], "earliest_lodging_date")
        latest = _parse_local_date(window["latest_lodging_date"], "latest_lodging_date")
        if lodging_date < earliest or lodging_date > latest:
            return _err(
                "outside_lodging_window",
                f"{lodging_date.isoformat()} is outside the pinned lodging window "
                f"{window['earliest_lodging_date']} to {window['latest_lodging_date']} for "
                f"departure {window['intended_departure_date']}; the urgency exception is out "
                f"of scope for this desk",
                "submitted_at",
            )
        if self._current_submission(application_reference) is not None:
            return _err(
                "already_submitted",
                f"{application_reference} already holds a current submission; correct or void it "
                f"instead of lodging again",
                "application_reference",
            )

        fee = version.consular_fee_schedule.get(version.fee_band_code)
        if fee is None:
            return _err(
                "invalid_fee_schedule",
                f"the pinned version has no EUR amount for band {version.fee_band_code}",
                "case_reference_version",
            )
        sub_ref = self._next_id("SUB-", "submission_seq", 4, self._submission_ids())
        record = Submission(
            submission_key=f"{sub_ref}#v1",
            submission_reference=sub_ref,
            version_no=1,
            version_status="current",
            supersedes_version=None,
            application_reference=application_reference,
            case_reference_version=version.case_reference_version,
            checklist_version=version.checklist_version,
            evidence_read_reference=evidence_read_reference,
            appointment_reference=appointment_reference,
            centre_code=centre_code,
            submitted_at=submitted_at,
            submitted_at_local=_local_short(submitted),
            consular_fee_eur=_money(fee),
            fee_band_code=version.fee_band_code,
            centre_receipt_reference=centre_receipt_reference,
            package_state="lodged",
            note=note,
            recorded_at=self.config.current_time,
        )
        appointment.status = "attended"
        self.config.submissions[record.submission_key] = record
        case.current_submission_reference = sub_ref
        self._append_event(
            application_reference,
            "submission_recorded",
            sub_ref,
            changed_fields=["submissions", "current_submission_reference"],
            note=note,
        )
        self._recompute(application_reference)
        return {
            "submission": self._submission_out(record),
            "appointment": {
                "appointment_reference": appointment.appointment_reference,
                "status": appointment.status,
            },
            "case_state": case.case_state,
            "case": {
                "application_reference": case.application_reference,
                "current_submission_reference": case.current_submission_reference,
                "current_returned_reference": case.current_returned_reference,
                "outstanding_action": case.outstanding_action,
            },
        }

    @tool
    def correct_submission(
        self,
        application_reference: str,
        submission_reference: str,
        correction_reason_code: Literal[
            "mis_keyed_reference",
            "date_transcription_error",
            "fee_transcription_error",
            "wrong_appointment",
            "wrong_centre",
            "duplicate_record",
            "superseded_by_consulate_update",
        ],
        submitted_at: Optional[str] = None,
        appointment_reference: Optional[str] = None,
        centre_code: Optional[Literal["LON", "MAN", "EDI"]] = None,
        centre_receipt_reference: Optional[str] = None,
        case_reference_version: Optional[int] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Supersede a lodged submission version with corrected values; earlier stays readable.

        Only the supplied fields change; omitted fields carry forward from the superseded
        version. The EUR fee and band are always re-transcribed from the cited case
        version's pin and cannot be supplied by the caller.

        Args:
            application_reference: TripCase application reference of the lodged submission.
            submission_reference: Local submission reference to correct, e.g. SUB-0001.
            correction_reason_code: mis_keyed_reference, date_transcription_error,
                fee_transcription_error, wrong_appointment, wrong_centre, duplicate_record
                or superseded_by_consulate_update.
            submitted_at: Corrected lodging instant, ISO 8601 with offset; omit to keep.
            appointment_reference: Corrected appointment reference; omit to keep.
            centre_code: Corrected centre LON, MAN or EDI; must match the appointment.
            centre_receipt_reference: Corrected receipt reference; omit to keep.
            case_reference_version: Mirrored case version whose pin supplies the fee; omit
                to keep the existing one. A fee mis-keying is repaired by citing it.
            note: Optional short remark carried to the event trail.

        Returns:
            The new current `submission` version (version_no, supersedes_version, corrected
            values), the `superseded_version` number and the recomputed `case_state`.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        if correction_reason_code not in CORRECTION_REASON_CODES:
            return _err(
                "invalid_reason_code",
                "correction_reason_code must be one of "
                + ", ".join(CORRECTION_REASON_CODES),
                "correction_reason_code",
            )
        current = self._current_submission(application_reference)
        if current is None or current.submission_reference != submission_reference:
            return _err(
                "submission_not_found",
                f"{application_reference} holds no current submission {submission_reference}",
                "submission_reference",
            )
        new_appt_ref = appointment_reference or current.appointment_reference
        appointment = self.config.appointments.get(new_appt_ref)
        if appointment is None or appointment.application_reference != application_reference:
            return _err(
                "appointment_not_found",
                f"no appointment {new_appt_ref} exists for {application_reference}",
                "appointment_reference",
            )
        if appointment.status == "cancelled":
            return _err(
                "appointment_cancelled",
                f"appointment {new_appt_ref} is cancelled and cannot be cited",
                "appointment_reference",
            )
        new_submitted_raw = submitted_at or current.submitted_at
        try:
            new_submitted = _parse_instant(new_submitted_raw, "submitted_at")
        except ValueError as exc:
            return _err("invalid_instant", str(exc), "submitted_at")
        if new_submitted > self._now:
            return _err(
                "submission_in_future",
                f"submitted_at {new_submitted_raw} is after the current time "
                f"{self.config.current_time}",
                "submitted_at",
            )
        if _parse_instant(appointment.slot_start_utc, "slot_start_utc") > new_submitted:
            return _err(
                "appointment_after_lodgement",
                f"appointment {new_appt_ref} starts at {appointment.slot_start_utc}, after the "
                f"corrected submitted_at {new_submitted_raw}",
                "appointment_reference",
            )
        new_centre = centre_code or current.centre_code
        if new_centre not in CENTRES:
            return _err(
                "invalid_centre_code",
                "centre_code must be one of " + ", ".join(CENTRES),
                "centre_code",
            )
        if new_centre != appointment.centre_code:
            return _err(
                "centre_mismatch",
                f"centre_code {new_centre} does not match appointment {new_appt_ref} centre "
                f"{appointment.centre_code}",
                "centre_code",
            )
        new_version_no = case_reference_version or current.case_reference_version
        if isinstance(new_version_no, bool) or not isinstance(new_version_no, int):
            return _err(
                "invalid_case_reference_version",
                "case_reference_version must be an integer",
                "case_reference_version",
            )
        pinned = self._ref_version(application_reference, new_version_no)
        if pinned is None:
            return _err(
                "case_reference_not_found",
                f"{application_reference} has no mirrored case version {new_version_no}",
                "case_reference_version",
            )
        fee = pinned.consular_fee_schedule.get(pinned.fee_band_code)
        if fee is None:
            return _err(
                "invalid_fee_schedule",
                f"the pinned version has no EUR amount for band {pinned.fee_band_code}",
                "case_reference_version",
            )
        new_receipt = centre_receipt_reference or current.centre_receipt_reference
        if _is_blank(new_receipt):
            return _err(
                "invalid_centre_receipt_reference",
                "centre_receipt_reference must be a non-blank string",
                "centre_receipt_reference",
            )

        changed: List[str] = []
        if new_submitted_raw != current.submitted_at:
            changed.append("submitted_at")
        if new_appt_ref != current.appointment_reference:
            changed.append("appointment_reference")
        if new_centre != current.centre_code:
            changed.append("centre_code")
        if new_receipt != current.centre_receipt_reference:
            changed.append("centre_receipt_reference")
        if new_version_no != current.case_reference_version:
            changed.append("case_reference_version")
        if not changed:
            return _err(
                "no_change_supplied",
                "no corrected value differs from the current submission version; supply at "
                "least one of submitted_at, appointment_reference, centre_code, "
                "centre_receipt_reference or case_reference_version",
                "submission_reference",
            )

        current.version_status = "superseded"
        record = Submission(
            submission_key=f"{submission_reference}#v{current.version_no + 1}",
            submission_reference=submission_reference,
            version_no=current.version_no + 1,
            version_status="current",
            supersedes_version=current.version_no,
            application_reference=application_reference,
            case_reference_version=new_version_no,
            checklist_version=pinned.checklist_version,
            evidence_read_reference=current.evidence_read_reference,
            appointment_reference=new_appt_ref,
            centre_code=new_centre,
            submitted_at=new_submitted_raw,
            submitted_at_local=_local_short(new_submitted),
            consular_fee_eur=_money(fee),
            fee_band_code=pinned.fee_band_code,
            centre_receipt_reference=new_receipt,
            package_state=current.package_state,
            correction_reason_code=correction_reason_code,
            note=note,
            recorded_at=self.config.current_time,
        )
        self.config.submissions[record.submission_key] = record
        case.current_submission_reference = submission_reference
        self._append_event(
            application_reference,
            "submission_corrected",
            submission_reference,
            reason_code=correction_reason_code,
            changed_fields=changed,
            note=note,
        )
        self._recompute(application_reference)
        return {
            "submission": self._submission_out(record),
            "superseded_version": current.version_no,
            "case_state": case.case_state,
        }

    @tool
    def void_submission(
        self,
        application_reference: str,
        submission_reference: str,
        void_reason_code: Literal[
            "wrong_application_reference", "applicant_withdrew", "lodged_elsewhere", "duplicate_submission"
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Void a lodged submission; its records stay readable and a replacement may follow.

        The voided version, its returned references and its consulate status events remain
        readable through get_application_case but stop driving the case state, so a
        replacement lodgement reads as lodged/submitted again; the case pointers are
        cleared, an active returned reference is marked void, open further-documents
        requests are cancelled and open departure changes are closed.

        Args:
            application_reference: TripCase application reference of the lodged submission.
            submission_reference: Local submission reference to void, e.g. SUB-0001.
            void_reason_code: wrong_application_reference, applicant_withdrew,
                lodged_elsewhere or duplicate_submission.
            note: Optional short remark carried to the event trail.

        Returns:
            The voided `submission` (version status, package state, void reason), the
            `returned_reference` now marked void when one existed, the cancelled request
            and closed change references, and the recomputed `case_state` with the `case`
            pointers.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        if void_reason_code not in VOID_REASON_CODES:
            return _err(
                "void_reason_code_required",
                "void_reason_code must be one of " + ", ".join(VOID_REASON_CODES),
                "void_reason_code",
            )
        current = self._current_submission(application_reference)
        if current is None or current.submission_reference != submission_reference:
            voided = [
                s
                for s in self.config.submissions.values()
                if s.application_reference == application_reference
                and s.submission_reference == submission_reference
                and s.version_status == "voided"
            ]
            if voided:
                return _err(
                    "already_voided",
                    f"submission {submission_reference} is already voided",
                    "submission_reference",
                )
            return _err(
                "submission_not_found",
                f"{application_reference} holds no current submission {submission_reference}",
                "submission_reference",
            )
        current.version_status = "voided"
        current.void_reason_code = void_reason_code
        current.package_state = "withdrawn"
        active = self._active_reference(application_reference)
        if active is not None:
            active.status = "void"
        cancelled_requests: List[str] = []
        for request in self._open_requests(application_reference):
            request.status = "cancelled"
            request.close_reason_code = "application_withdrawn"
            cancelled_requests.append(request.request_reference)
        closed_changes: List[str] = []
        for change in self._open_changes(application_reference):
            change.status = "closed"
            change.rule_recheck_required = False
            change.closed_at = self.config.current_time
            closed_changes.append(change.change_reference)
        case.current_submission_reference = None
        case.current_returned_reference = None
        self._append_event(
            application_reference,
            "submission_voided",
            submission_reference,
            reason_code=void_reason_code,
            changed_fields=[
                "submissions",
                "returned_references",
                "current_submission_reference",
                "current_returned_reference",
            ],
            note=note,
        )
        self._recompute(application_reference)
        return {
            "submission": {
                "submission_reference": current.submission_reference,
                "version_no": current.version_no,
                "version_status": current.version_status,
                "package_state": current.package_state,
                "void_reason_code": current.void_reason_code,
            },
            "returned_reference": (
                {
                    "consulate_returned_reference": active.consulate_returned_reference,
                    "status": active.status,
                }
                if active is not None
                else None
            ),
            "cancelled_further_documents_requests": cancelled_requests,
            "closed_departure_changes": closed_changes,
            "case_state": case.case_state,
            "case": {
                "application_reference": case.application_reference,
                "current_submission_reference": case.current_submission_reference,
                "current_returned_reference": case.current_returned_reference,
                "outstanding_action": case.outstanding_action,
            },
        }

    # -- returned reference and consulate follow-up -----------------------

    @tool
    def record_returned_reference(
        self,
        application_reference: str,
        submission_reference: str,
        consulate_returned_reference: str,
        returned_at: str,
        channel: Literal["consulate_portal", "centre_notice", "consulate_email"],
        note: Optional[str] = None,
    ) -> dict:
        """Store the consulate's returned reference against a lodged submission.

        The value must differ from the TripCase application reference and from any
        reference already recorded, and only one reference may be active per submission;
        use correct_returned_reference to replace a mis-transcribed one.

        Args:
            application_reference: TripCase application reference the package was lodged
                under.
            submission_reference: Current local submission the reference belongs to, e.g.
                SUB-0001.
            consulate_returned_reference: Reference issued by the consulate, stored
                verbatim, e.g. CONS-PT-8841203.
            returned_at: Instant the consulate returned the reference, ISO 8601 with
                offset; not before the lodgement and not after the current time.
            channel: consulate_portal, centre_notice or consulate_email.
            note: Optional short remark recorded with the reference.

        Returns:
            The active `returned_reference` (value, submission, instants, channel, status),
            the recomputed `case_state` and the `case` pointers CoordinatorDesk and
            TravelerPortal follow.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        current = self._current_submission(application_reference)
        if current is None:
            voided = any(
                s.application_reference == application_reference
                and s.submission_reference == submission_reference
                and s.version_status == "voided"
                for s in self.config.submissions.values()
            )
            if voided:
                return _err(
                    "submission_voided",
                    f"submission {submission_reference} is voided; no returned reference can be "
                    f"recorded against it",
                    "submission_reference",
                )
            return _err(
                "submission_not_found",
                f"{application_reference} holds no current submission {submission_reference}",
                "submission_reference",
            )
        if current.submission_reference != submission_reference:
            return _err(
                "submission_not_found",
                f"{submission_reference} is not the current submission of {application_reference}; "
                f"the current one is {current.submission_reference}",
                "submission_reference",
            )
        if _is_blank(consulate_returned_reference):
            return _err(
                "invalid_consulate_returned_reference",
                "consulate_returned_reference must be a non-blank string",
                "consulate_returned_reference",
            )
        if consulate_returned_reference.strip() == application_reference.strip():
            return _err(
                "reference_not_distinct",
                f"consulate_returned_reference must differ from the TripCase application "
                f"reference {application_reference}",
                "consulate_returned_reference",
            )
        if channel not in CHANNELS:
            return _err(
                "invalid_channel",
                "channel must be one of " + ", ".join(CHANNELS),
                "channel",
            )
        try:
            returned_instant = _parse_instant(returned_at, "returned_at")
        except ValueError as exc:
            return _err("invalid_instant", str(exc), "returned_at")
        if returned_instant < _parse_instant(current.submitted_at, "submitted_at"):
            return _err(
                "returned_before_submission",
                f"returned_at {returned_at} is before the lodgement at {current.submitted_at}",
                "returned_at",
            )
        if returned_instant > self._now:
            return _err(
                "returned_in_future",
                f"returned_at {returned_at} is after the current time {self.config.current_time}",
                "returned_at",
            )
        if consulate_returned_reference in self.config.returned_references:
            return _err(
                "reference_already_recorded",
                f"consulate_returned_reference {consulate_returned_reference} is already recorded; "
                f"store the consulate's new value verbatim",
                "consulate_returned_reference",
            )
        if self._active_reference(application_reference) is not None:
            active = self._active_reference(application_reference)
            return _err(
                "active_reference_exists",
                f"submission {submission_reference} already holds the active reference "
                f"{active.consulate_returned_reference}; use correct_returned_reference to "
                f"supersede it",
                "consulate_returned_reference",
            )
        record = ReturnedReference(
            consulate_returned_reference=consulate_returned_reference,
            application_reference=application_reference,
            submission_reference=submission_reference,
            returned_at=returned_at,
            returned_at_local=_local_short(returned_instant),
            channel=channel,
            status="active",
            note=note,
        )
        self.config.returned_references[consulate_returned_reference] = record
        case.current_returned_reference = consulate_returned_reference
        self._append_event(
            application_reference,
            "returned_reference_recorded",
            consulate_returned_reference,
            changed_fields=["returned_references", "current_returned_reference"],
            note=note,
        )
        self._recompute(application_reference)
        return {
            "returned_reference": self._returned_out(record),
            "case_state": case.case_state,
            "case": {
                "application_reference": case.application_reference,
                "current_returned_reference": case.current_returned_reference,
                "outstanding_action": case.outstanding_action,
            },
        }

    @tool
    def correct_returned_reference(
        self,
        application_reference: str,
        superseded_reference: str,
        consulate_returned_reference: str,
        returned_at: str,
        channel: Literal["consulate_portal", "centre_notice", "consulate_email"],
        correction_reason_code: Literal[
            "mis_keyed_reference",
            "date_transcription_error",
            "fee_transcription_error",
            "wrong_appointment",
            "wrong_centre",
            "duplicate_record",
            "superseded_by_consulate_update",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Supersede a mis-transcribed consulate reference so peers follow the replacement.

        The old value is marked superseded with superseded_by set to the new one and stays
        readable; consulate status events and further-documents requests already recorded
        keep the earlier value as historical evidence.

        Args:
            application_reference: TripCase application reference.
            superseded_reference: The active reference value currently on the case.
            consulate_returned_reference: The corrected value as reported by the consulate;
                must differ from the application reference and the old value.
            returned_at: Instant the consulate returned the corrected reference, ISO 8601
                with offset.
            channel: consulate_portal, centre_notice or consulate_email.
            correction_reason_code: mis_keyed_reference, date_transcription_error,
                fee_transcription_error, wrong_appointment, wrong_centre, duplicate_record
                or superseded_by_consulate_update.
            note: Optional short remark recorded with the replacement.

        Returns:
            The new active `returned_reference`, the `superseded` reference row, and the
            `case` pointers with the corrected reference and recomputed `case_state`.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        if correction_reason_code not in CORRECTION_REASON_CODES:
            return _err(
                "invalid_reason_code",
                "correction_reason_code must be one of "
                + ", ".join(CORRECTION_REASON_CODES),
                "correction_reason_code",
            )
        if channel not in CHANNELS:
            return _err(
                "invalid_channel",
                "channel must be one of " + ", ".join(CHANNELS),
                "channel",
            )
        old = self.config.returned_references.get(superseded_reference)
        if old is None or old.application_reference != application_reference:
            return _err(
                "reference_not_found",
                f"no returned reference {superseded_reference} exists for {application_reference}",
                "superseded_reference",
            )
        if old.status != "active":
            return _err(
                "reference_not_active",
                f"{superseded_reference} is not the active reference for "
                f"{old.submission_reference} (status {old.status})",
                "superseded_reference",
            )
        if _is_blank(consulate_returned_reference):
            return _err(
                "invalid_consulate_returned_reference",
                "consulate_returned_reference must be a non-blank string",
                "consulate_returned_reference",
            )
        if consulate_returned_reference.strip() == application_reference.strip():
            return _err(
                "reference_not_distinct",
                f"consulate_returned_reference must differ from the TripCase application "
                f"reference {application_reference}",
                "consulate_returned_reference",
            )
        if consulate_returned_reference == superseded_reference:
            return _err(
                "reference_unchanged",
                f"consulate_returned_reference equals the reference being superseded "
                f"({superseded_reference})",
                "consulate_returned_reference",
            )
        if consulate_returned_reference in self.config.returned_references:
            return _err(
                "reference_already_recorded",
                f"consulate_returned_reference {consulate_returned_reference} is already recorded",
                "consulate_returned_reference",
            )
        try:
            returned_instant = _parse_instant(returned_at, "returned_at")
        except ValueError as exc:
            return _err("invalid_instant", str(exc), "returned_at")
        submission = None
        current = self._current_submission(application_reference)
        if current is None:
            return _err(
                "submission_not_found",
                f"{application_reference} holds no current submission to carry the corrected "
                f"reference",
                "submission_reference",
            )
        if returned_instant < _parse_instant(current.submitted_at, "submitted_at"):
            return _err(
                "returned_before_submission",
                f"returned_at {returned_at} is before the lodgement at {current.submitted_at}",
                "returned_at",
            )
        if returned_instant > self._now:
            return _err(
                "returned_in_future",
                f"returned_at {returned_at} is after the current time {self.config.current_time}",
                "returned_at",
            )
        old.status = "superseded"
        old.superseded_by = consulate_returned_reference
        old.correction_reason_code = correction_reason_code
        record = ReturnedReference(
            consulate_returned_reference=consulate_returned_reference,
            application_reference=application_reference,
            submission_reference=old.submission_reference,
            returned_at=returned_at,
            returned_at_local=_local_short(returned_instant),
            channel=channel,
            status="active",
            supersedes_returned_reference=superseded_reference,
            correction_reason_code=correction_reason_code,
            note=note,
        )
        self.config.returned_references[consulate_returned_reference] = record
        case.current_returned_reference = consulate_returned_reference
        self._append_event(
            application_reference,
            "returned_reference_corrected",
            consulate_returned_reference,
            reason_code=correction_reason_code,
            changed_fields=["returned_references", "current_returned_reference"],
            note=note,
        )
        self._recompute(application_reference)
        return {
            "returned_reference": self._returned_out(record),
            "superseded": {
                "consulate_returned_reference": old.consulate_returned_reference,
                "status": old.status,
                "superseded_by": old.superseded_by,
            },
            "case": {
                "application_reference": case.application_reference,
                "current_returned_reference": case.current_returned_reference,
                "case_state": case.case_state,
                "outstanding_action": case.outstanding_action,
            },
        }

    @tool
    def record_consulate_status(
        self,
        application_reference: str,
        consulate_returned_reference: str,
        label_raw: str,
        mapped_status: Literal[
            "received",
            "under_examination",
            "further_documents_requested",
            "departure_date_changed",
            "decision_issued",
            "passport_returned",
            "closed",
            "withdrawn",
        ],
        occurred_at: str,
        source: Literal["consulate_portal", "centre_notice", "consulate_email"],
        note: Optional[str] = None,
    ) -> dict:
        """Append a consulate status, keeping its verbatim wording beside the office mapping.

        Statuses must be reported in order and never dated before the reference or the
        previous status. A further-documents or departure-change mapping raises an
        outstanding action until the detail tool records the instruction, so no peer sees
        a complete case with an unresolved action.

        Args:
            application_reference: TripCase application reference.
            consulate_returned_reference: The case's active returned reference the status
                was reported against, e.g. CONS-PT-8841203.
            label_raw: Consulate wording verbatim, e.g. "Passport ready for collection".
            mapped_status: received, under_examination, further_documents_requested,
                departure_date_changed, decision_issued, passport_returned, closed or
                withdrawn.
            occurred_at: Instant the consulate reported the status, ISO 8601 with offset;
                not before the reference, not earlier than the previous status, not after
                the current time.
            source: consulate_portal, centre_notice or consulate_email.
            note: Optional officer remark; not part of the consulate wording.

        Returns:
            The appended `status_event`, the recomputed `case` state and outstanding
            action, and the current `submission` package state.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        active = self._active_reference(application_reference)
        if active is None:
            return _err(
                "returned_reference_missing",
                f"{application_reference} has no active returned reference; record the "
                f"consulate's reference first",
                "consulate_returned_reference",
            )
        if consulate_returned_reference != active.consulate_returned_reference:
            return _err(
                "reference_not_active",
                f"{consulate_returned_reference} is not the active reference for "
                f"{application_reference}; the active one is "
                f"{active.consulate_returned_reference}",
                "consulate_returned_reference",
            )
        if mapped_status not in MAPPED_STATUSES:
            return _err(
                "invalid_mapped_status",
                "mapped_status must be one of " + ", ".join(MAPPED_STATUSES),
                "mapped_status",
            )
        if _is_blank(label_raw):
            return _err(
                "label_required",
                "label_raw must be the consulate's non-blank wording",
                "label_raw",
            )
        if source not in CHANNELS:
            return _err(
                "invalid_source",
                "source must be one of " + ", ".join(CHANNELS),
                "source",
            )
        try:
            occurred = _parse_instant(occurred_at, "occurred_at")
        except ValueError as exc:
            return _err("invalid_instant", str(exc), "occurred_at")
        if occurred < _parse_instant(active.returned_at, "returned_at"):
            return _err(
                "status_before_reference",
                f"occurred_at {occurred_at} is before the returned reference was recorded at "
                f"{active.returned_at}",
                "occurred_at",
            )
        reported = self._status_events(application_reference)
        previous = reported[-1] if reported else None
        if previous is not None and occurred < _parse_instant(previous.occurred_at, "occurred_at"):
            return _err(
                "status_out_of_order",
                f"occurred_at {occurred_at} is earlier than the last recorded status at "
                f"{previous.occurred_at}",
                "occurred_at",
            )
        if occurred > self._now:
            return _err(
                "status_in_future",
                f"occurred_at {occurred_at} is after the current time "
                f"{self.config.current_time}",
                "occurred_at",
            )
        event_ref = self._next_id(
            "CSE-", "status_event_seq", 6, list(self.config.consulate_status_events.keys())
        )
        event = ConsulateStatusEvent(
            status_event_reference=event_ref,
            application_reference=application_reference,
            consulate_returned_reference=consulate_returned_reference,
            label_raw=label_raw,
            mapped_status=mapped_status,
            occurred_at=occurred_at,
            occurred_at_local=_local_short(occurred),
            source=source,
            outstanding_action=MAPPED_STATUSES[mapped_status]["implies_outstanding_action"],
            note=note,
            recorded_at=self.config.current_time,
        )
        self.config.consulate_status_events[event_ref] = event
        self._append_event(
            application_reference,
            "consulate_status_recorded",
            event_ref,
            reason_code=mapped_status,
            changed_fields=["consulate_status_events"],
            note=note,
        )
        self._recompute(application_reference)
        current = self._current_submission(application_reference)
        return {
            "status_event": self._status_out(event),
            "case": {
                "application_reference": case.application_reference,
                "case_state": case.case_state,
                "outstanding_action": case.outstanding_action,
            },
            "submission": (
                {
                    "submission_reference": current.submission_reference,
                    "package_state": current.package_state,
                }
                if current is not None
                else None
            ),
        }

    @tool
    def record_further_documents_request(
        self,
        application_reference: str,
        consulate_returned_reference: str,
        requested_at: str,
        reason_code: Literal[
            "additional_financial_evidence",
            "missing_insurance",
            "accommodation_evidence",
            "itinerary_change",
            "passport_validity",
            "other_consulate_request",
        ],
        required_lines: List[Dict[str, object]],
        consulate_request_reference: Optional[str] = None,
        response_due_date: Optional[str] = None,
        basis_note: Optional[str] = None,
    ) -> dict:
        """Record the consulate's further-documents instruction and its required lines.

        The case stops reading as complete: it moves to action_required with outstanding
        action further_documents_requested and the current submission's package state
        action_required. The response due date is a labelled office policy of 10
        Europe/London calendar days from requested_at unless supplied.

        Args:
            application_reference: TripCase application reference.
            consulate_returned_reference: The case's active returned reference the request
                arrived under.
            requested_at: Instant the consulate issued the request, ISO 8601 with offset;
                not before the reference and not after the current time.
            reason_code: additional_financial_evidence, missing_insurance,
                accommodation_evidence, itinerary_change, passport_validity or
                other_consulate_request.
            required_lines: Non-empty array of objects with line_no (integer or null),
                requirement_code (string or null), label (string) and description
                (string), naming what the consulate asked for.
            consulate_request_reference: The consulate's own request reference, stored
                verbatim; omit when none was given.
            response_due_date: Office target local date YYYY-MM-DD; omit for 10 days after
                requested_at's local date.
            basis_note: Optional remark about the instruction as received.

        Returns:
            The stored `further_documents_request` (reference, lines, due date, status),
            the recomputed `case` state and outstanding action, and the current
            `submission` package state.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        active = self._active_reference(application_reference)
        if active is None:
            return _err(
                "returned_reference_missing",
                f"{application_reference} has no active returned reference",
                "consulate_returned_reference",
            )
        if consulate_returned_reference != active.consulate_returned_reference:
            return _err(
                "reference_not_active",
                f"{consulate_returned_reference} is not the active reference for "
                f"{application_reference}; the active one is "
                f"{active.consulate_returned_reference}",
                "consulate_returned_reference",
            )
        if reason_code not in FURTHER_DOCUMENTS_REASON_CODES:
            return _err(
                "invalid_reason_code",
                "reason_code must be one of " + ", ".join(FURTHER_DOCUMENTS_REASON_CODES),
                "reason_code",
            )
        try:
            requested = _parse_instant(requested_at, "requested_at")
        except ValueError as exc:
            return _err("invalid_instant", str(exc), "requested_at")
        if requested < _parse_instant(active.returned_at, "returned_at"):
            return _err(
                "request_before_reference",
                f"requested_at {requested_at} is before the returned reference was recorded at "
                f"{active.returned_at}",
                "requested_at",
            )
        if requested > self._now:
            return _err(
                "request_in_future",
                f"requested_at {requested_at} is after the current time "
                f"{self.config.current_time}",
                "requested_at",
            )
        if not isinstance(required_lines, list) or not required_lines:
            return _err(
                "required_lines_empty",
                "required_lines must be a non-empty array of requested-line objects",
                "required_lines",
            )
        version = self._current_ref_version(application_reference)
        known_codes: List[str] = []
        known_pairs: List[tuple] = []
        if version is not None:
            reads = [
                r
                for r in self.config.evidence_reads.values()
                if r.application_reference == application_reference
                and r.checklist_version == version.checklist_version
            ]
            reads.sort(key=lambda r: (r.read_at, r.evidence_read_reference))
            if reads:
                for line in reads[-1].lines:
                    known_codes.append(line.requirement_code)
                    known_pairs.append((line.line_no, line.requirement_code))
        parsed: List[RequiredLine] = []
        for index, raw in enumerate(required_lines):
            if not isinstance(raw, dict):
                return _err(
                    "invalid_required_lines",
                    f"required_lines[{index}] must be an object",
                    "required_lines",
                )
            line_no = raw.get("line_no")
            if line_no is not None and (isinstance(line_no, bool) or not isinstance(line_no, int)):
                return _err(
                    "invalid_required_lines",
                    f"required_lines[{index}].line_no must be an integer or null",
                    "required_lines",
                )
            requirement_code = raw.get("requirement_code")
            if requirement_code is not None and not isinstance(requirement_code, str):
                return _err(
                    "invalid_required_lines",
                    f"required_lines[{index}].requirement_code must be a string or null",
                    "required_lines",
                )
            label = raw.get("label")
            if _is_blank(label):
                return _err(
                    "invalid_required_lines",
                    f"required_lines[{index}].label must be a non-blank string",
                    "required_lines",
                )
            description = raw.get("description")
            if description is None:
                description = ""
            if not isinstance(description, str):
                return _err(
                    "invalid_required_lines",
                    f"required_lines[{index}].description must be a string",
                    "required_lines",
                )
            if requirement_code is not None:
                if known_pairs and requirement_code not in known_codes:
                    return _err(
                        "unknown_checklist_line",
                        f"required_lines[{index}].requirement_code {requirement_code} is not a "
                        f"line of checklist {version.checklist_version if version else 'unknown'}",
                        "required_lines",
                    )
                if known_pairs and line_no is not None and (line_no, requirement_code) not in known_pairs:
                    return _err(
                        "unknown_checklist_line",
                        f"required_lines[{index}] line_no {line_no} does not carry "
                        f"requirement_code {requirement_code}",
                        "required_lines",
                    )
            parsed.append(
                RequiredLine(
                    line_no=line_no,
                    requirement_code=requirement_code,
                    label=label,
                    description=description,
                )
            )
        requested_local = _to_local(requested)
        if response_due_date is None:
            due = (requested_local.date() + timedelta(days=10)).isoformat()
        else:
            try:
                due_date = _parse_local_date(response_due_date, "response_due_date")
            except ValueError as exc:
                return _err("invalid_date", str(exc), "response_due_date")
            if due_date < requested_local.date():
                return _err(
                    "due_date_before_request",
                    f"response_due_date {response_due_date} is before the request's local date "
                    f"{requested_local.date().isoformat()}",
                    "response_due_date",
                )
            due = response_due_date
        req_ref = self._next_id(
            "FDR-",
            "further_documents_seq",
            6,
            list(self.config.further_documents_requests.keys()),
        )
        record = FurtherDocumentsRequest(
            request_reference=req_ref,
            application_reference=application_reference,
            consulate_returned_reference=consulate_returned_reference,
            consulate_request_reference=consulate_request_reference,
            requested_at=requested_at,
            requested_at_local=_local_short(requested),
            response_due_date=due,
            required_lines=parsed,
            reason_code=reason_code,
            status="open",
            basis_note=basis_note,
            recorded_at=self.config.current_time,
        )
        self.config.further_documents_requests[req_ref] = record
        self._append_event(
            application_reference,
            "further_documents_opened",
            req_ref,
            reason_code=reason_code,
            changed_fields=["further_documents_requests"],
            note=basis_note,
        )
        self._recompute(application_reference)
        current = self._current_submission(application_reference)
        return {
            "further_documents_request": self._request_out(record),
            "case": {
                "application_reference": case.application_reference,
                "case_state": case.case_state,
                "outstanding_action": case.outstanding_action,
            },
            "submission": (
                {
                    "submission_reference": current.submission_reference,
                    "package_state": current.package_state,
                }
                if current is not None
                else None
            ),
            "office_policy": {
                "response_due_date_basis": "office_policy",
                "response_window_days": 10,
                "consulate_decision_period_enforced_locally": False,
            },
        }

    @tool
    def close_further_documents_request(
        self,
        application_reference: str,
        request_reference: str,
        close_reason_code: Literal[
            "evidence_supplied", "consulate_waived_request", "application_withdrawn"
        ],
        evidence_read_reference: Optional[str] = None,
        basis_note: Optional[str] = None,
    ) -> dict:
        """Close an open further-documents request once the office has answered it.

        Closing as evidence_supplied requires a mirrored evidence read recorded after the
        request whose cited lines are all satisfied; a read recorded before the request, or
        one still showing a cited line missing, rejected or pending, is refused.

        Args:
            application_reference: TripCase application reference.
            request_reference: Further-documents request to close, e.g. FDR-000001.
            close_reason_code: evidence_supplied, consulate_waived_request or
                application_withdrawn.
            evidence_read_reference: Mirrored read recorded after the request showing the
                cited lines satisfied; required for evidence_supplied.
            basis_note: Short statement of what was sent or why the request is closed;
                required for evidence_supplied.

        Returns:
            The closed `further_documents_request`, the recomputed `case` state and
            outstanding action, and the current `submission` package state.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        if close_reason_code not in FURTHER_DOCUMENTS_CLOSE_REASON_CODES:
            return _err(
                "invalid_reason_code",
                "close_reason_code must be one of "
                + ", ".join(FURTHER_DOCUMENTS_CLOSE_REASON_CODES),
                "close_reason_code",
            )
        request = self.config.further_documents_requests.get(request_reference)
        if request is None or request.application_reference != application_reference:
            return _err(
                "request_not_found",
                f"no further-documents request {request_reference} exists for "
                f"{application_reference}",
                "request_reference",
            )
        if request.status != "open":
            return _err(
                "request_not_open",
                f"request {request_reference} is {request.status}, not open",
                "request_reference",
            )
        if close_reason_code == "evidence_supplied":
            if evidence_read_reference is None:
                return _err(
                    "evidence_read_required",
                    "evidence_read_reference is required to close as evidence_supplied",
                    "evidence_read_reference",
                )
            read = self.config.evidence_reads.get(evidence_read_reference)
            if read is None or read.application_reference != application_reference:
                return _err(
                    "evidence_read_not_found",
                    f"no mirrored evidence read {evidence_read_reference} exists for "
                    f"{application_reference}",
                    "evidence_read_reference",
                )
            if read.recorded_at < request.recorded_at:
                return _err(
                    "evidence_read_not_newer",
                    f"evidence read {evidence_read_reference} was recorded before the request "
                    f"was recorded; record a fresh DocumentVault read",
                    "evidence_read_reference",
                )
            if _parse_instant(read.read_at, "read_at") < _parse_instant(
                request.requested_at, "requested_at"
            ):
                return _err(
                    "evidence_read_stale",
                    f"evidence read {evidence_read_reference} was taken at {read.read_at}, before "
                    f"the consulate issued the request at {request.requested_at}",
                    "evidence_read_reference",
                )
            by_code = {line.requirement_code: line for line in read.lines}
            by_no = {line.line_no: line for line in read.lines}
            for wanted in request.required_lines:
                cited = None
                if wanted.line_no is not None:
                    cited = by_no.get(wanted.line_no)
                if cited is None and wanted.requirement_code is not None:
                    cited = by_code.get(wanted.requirement_code)
                if cited is None or cited.status != "satisfied":
                    where = (
                        f"line {wanted.line_no}"
                        if wanted.line_no is not None
                        else f"requirement {wanted.requirement_code or wanted.label}"
                    )
                    return _err(
                        "required_line_not_satisfied",
                        f"evidence read {evidence_read_reference} does not show {where} as "
                        f"satisfied (status "
                        f"{cited.status if cited is not None else 'absent'})",
                        "evidence_read_reference",
                    )
            if _is_blank(basis_note):
                return _err(
                    "basis_note_required",
                    "basis_note is required to close as evidence_supplied",
                    "basis_note",
                )
        if close_reason_code == "application_withdrawn":
            withdrawn = any(
                s.application_reference == application_reference
                and s.version_status == "voided"
                and s.void_reason_code == "applicant_withdrew"
                for s in self.config.submissions.values()
            )
            if not withdrawn:
                return _err(
                    "submission_not_withdrawn",
                    "application_withdrawn requires the case's submission to be voided for "
                    "applicant_withdrew first",
                    "close_reason_code",
                )
        if close_reason_code == "evidence_supplied":
            request.status = "responded"
            request.responded_at = self.config.current_time
            request.evidence_read_reference = evidence_read_reference
        elif close_reason_code == "consulate_waived_request":
            request.status = "closed"
        else:
            request.status = "cancelled"
        request.close_reason_code = close_reason_code
        if basis_note is not None:
            request.basis_note = basis_note
        self._append_event(
            application_reference,
            "further_documents_closed",
            request_reference,
            reason_code=close_reason_code,
            changed_fields=["further_documents_requests"],
            note=basis_note,
        )
        self._recompute(application_reference)
        current = self._current_submission(application_reference)
        return {
            "further_documents_request": self._request_out(request),
            "case": {
                "application_reference": case.application_reference,
                "case_state": case.case_state,
                "outstanding_action": case.outstanding_action,
            },
            "submission": (
                {
                    "submission_reference": current.submission_reference,
                    "package_state": current.package_state,
                }
                if current is not None
                else None
            ),
        }

    @tool
    def record_changed_departure(
        self,
        application_reference: str,
        consulate_returned_reference: str,
        new_departure_date: str,
        new_return_date: str,
        effective_from: str,
        consulate_notice_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record the consulate's changed departure and return dates for the case.

        The previous dates are copied from the current case version, the case moves to
        action_required with outstanding action departure_date_changed, and the rule
        re-check stays required until TripCase's re-pinned version is mirrored and the
        change is closed.

        Args:
            application_reference: TripCase application reference.
            consulate_returned_reference: The case's active returned reference the change
                was reported under.
            new_departure_date: Departure date the consulate reports, YYYY-MM-DD; must
                differ from the date the case holds.
            new_return_date: Return date the consulate reports, YYYY-MM-DD; on or after
                new_departure_date.
            effective_from: Local date the change takes effect, YYYY-MM-DD.
            consulate_notice_reference: The consulate's own notice reference, stored
                verbatim; omit when none.
            note: Optional officer remark.

        Returns:
            The stored `departure_change` (previous and new dates, rule_recheck_required,
            status), the recomputed `case` state and outstanding action, and the current
            `submission` package state.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        active = self._active_reference(application_reference)
        if active is None:
            return _err(
                "returned_reference_missing",
                f"{application_reference} has no active returned reference",
                "consulate_returned_reference",
            )
        if consulate_returned_reference != active.consulate_returned_reference:
            return _err(
                "reference_not_active",
                f"{consulate_returned_reference} is not the active reference for "
                f"{application_reference}; the active one is "
                f"{active.consulate_returned_reference}",
                "consulate_returned_reference",
            )
        version = self._current_ref_version(application_reference)
        if version is None:
            return _err(
                "case_reference_missing",
                f"{application_reference} has no current mirrored case reference version",
                "application_reference",
            )
        try:
            new_dep = _parse_local_date(new_departure_date, "new_departure_date")
            new_ret = _parse_local_date(new_return_date, "new_return_date")
            _parse_local_date(effective_from, "effective_from")
        except ValueError as exc:
            return _err("invalid_date", str(exc), "new_departure_date")
        if new_departure_date == version.intended_departure_date:
            return _err(
                "departure_date_unchanged",
                f"new_departure_date {new_departure_date} equals the date the case already holds",
                "new_departure_date",
            )
        if new_ret < new_dep:
            return _err(
                "invalid_date_range",
                f"new_return_date {new_return_date} is before new_departure_date "
                f"{new_departure_date}",
                "new_return_date",
            )
        change_ref = self._next_id(
            "DCR-", "departure_change_seq", 6, list(self.config.departure_changes.keys())
        )
        record = DepartureChangeRecord(
            change_reference=change_ref,
            application_reference=application_reference,
            consulate_returned_reference=consulate_returned_reference,
            previous_departure_date=version.intended_departure_date,
            new_departure_date=new_departure_date,
            previous_return_date=version.intended_return_date,
            new_return_date=new_return_date,
            effective_from=effective_from,
            consulate_notice_reference=consulate_notice_reference,
            rule_recheck_required=True,
            status="open",
            note=note,
            recorded_at=self.config.current_time,
        )
        self.config.departure_changes[change_ref] = record
        self._append_event(
            application_reference,
            "departure_change_recorded",
            change_ref,
            changed_fields=["departure_changes"],
            note=note,
        )
        self._recompute(application_reference)
        current = self._current_submission(application_reference)
        return {
            "departure_change": self._change_out(record),
            "case": {
                "application_reference": case.application_reference,
                "case_state": case.case_state,
                "outstanding_action": case.outstanding_action,
            },
            "submission": (
                {
                    "submission_reference": current.submission_reference,
                    "package_state": current.package_state,
                }
                if current is not None
                else None
            ),
        }

    @tool
    def close_departure_change(
        self,
        application_reference: str,
        change_reference: str,
        note: Optional[str] = None,
    ) -> dict:
        """Close a departure change once TripCase's re-pinned version for the new dates is mirrored.

        The case's current mirrored version must have been recorded after the change and
        carry exactly the new departure and return dates, and no further-documents request
        may still be open.

        Args:
            application_reference: TripCase application reference.
            change_reference: Departure change to close, e.g. DCR-000001.
            note: Optional remark naming the re-pinned rule version TripCase supplied.

        Returns:
            The closed `departure_change`, the `rechecked_case_reference` that evidences the
            re-check, and the recomputed `case` state and outstanding action.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        case = self.config.submission_cases.get(application_reference)
        if case is None:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        change = self.config.departure_changes.get(change_reference)
        if change is None or change.application_reference != application_reference:
            return _err(
                "change_not_found",
                f"no departure change {change_reference} exists for {application_reference}",
                "change_reference",
            )
        if change.status == "closed":
            return _err(
                "change_already_closed",
                f"departure change {change_reference} is already closed",
                "change_reference",
            )
        version = self._current_ref_version(application_reference)
        if (
            version is None
            or version.recorded_at <= change.recorded_at
            or version.intended_departure_date != change.new_departure_date
            or version.intended_return_date != change.new_return_date
        ):
            held = version.intended_departure_date if version is not None else "none"
            return _err(
                "rule_recheck_missing",
                f"the current case version still holds departure {held}; record the re-pinned "
                f"TripCase version for {change.new_departure_date} first",
                "change_reference",
            )
        open_reqs = self._open_requests(application_reference)
        if open_reqs:
            return _err(
                "further_documents_open",
                "an open further-documents request remains ("
                + ", ".join(r.request_reference for r in open_reqs)
                + "); close it first",
                "change_reference",
            )
        change.status = "closed"
        change.rule_recheck_required = False
        change.closed_at = self.config.current_time
        if note is not None:
            change.note = note
        self._append_event(
            application_reference,
            "departure_change_closed",
            change_reference,
            changed_fields=["departure_changes"],
            note=note,
        )
        self._recompute(application_reference)
        return {
            "departure_change": self._change_out(change),
            "rechecked_case_reference": {
                "case_reference_version": version.case_reference_version,
                "intended_departure_date": version.intended_departure_date,
                "intended_return_date": version.intended_return_date,
                "rule_version": version.rule_version,
                "recorded_at": version.recorded_at,
            },
            "case": {
                "application_reference": case.application_reference,
                "case_state": case.case_state,
                "outstanding_action": case.outstanding_action,
            },
        }

    @tool
    def list_submission_events(
        self,
        application_reference: str,
        event_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read one case's append-only audit trail in ascending event order.

        Args:
            application_reference: TripCase application reference whose trail is wanted.
            event_type: Restrict to one recorded event type, e.g. submission_voided or
                consulate_status_recorded; omit for every event.
            limit: Page size 1-200; defaults to 50.
            offset: Number of events to skip; defaults to 0.

        Returns:
            `items` of events (event_id, subject reference, event type, instant with its
            Europe/London rendering, reason code, changed fields, note) with `total`,
            `limit` and `offset` for paging.
        """
        if _is_blank(application_reference):
            return _err(
                "invalid_application_reference",
                "application_reference must be a non-blank TripCase reference",
                "application_reference",
            )
        if application_reference not in self.config.submission_cases:
            return _err(
                "case_not_found",
                f"no SubmissionDesk case exists for application_reference {application_reference}",
                "application_reference",
            )
        for name, value in (("limit", limit), ("offset", offset)):
            if isinstance(value, bool) or not isinstance(value, int):
                return _err("invalid_argument", f"{name} must be an integer", name)
        if limit < 1 or limit > 200:
            return _err("invalid_limit", "limit must be between 1 and 200", "limit")
        if offset < 0:
            return _err("invalid_offset", "offset must be 0 or greater", "offset")
        if event_type is not None and event_type not in EVENT_TYPES:
            return _err(
                "invalid_event_type",
                "event_type must be one of " + ", ".join(EVENT_TYPES),
                "event_type",
            )
        rows = [
            e
            for e in self.config.submission_events.values()
            if e.application_reference == application_reference
            and (event_type is None or e.event_type == event_type)
        ]
        rows.sort(key=lambda e: e.event_id)
        return {
            "items": [self._event_out(e) for e in rows[offset : offset + limit]],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }


TOOL_CLASS = SubmissionDesk



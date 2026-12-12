"""TripCase - the VisaOffice consultant's case desk for Portugal short-stay Schengen applications."""

from __future__ import annotations

import calendar
import copy
import math
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------
class Refusal(Exception):
    """Internal refusal carrying the public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_dict(self) -> Dict[str, Union[str, Dict[str, str]]]:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


# ---------------------------------------------------------------------------
# Closed catalogues
# ---------------------------------------------------------------------------
TRAVEL_PURPOSES = [
    "tourism",
    "business",
    "visiting_family_or_friends",
    "cultural",
    "sports",
    "official_visit",
    "medical",
    "short_study",
    "transit",
]
PASSPORT_TYPES = ["ordinary", "official", "diplomatic", "service", "emergency_travel_document"]
NATIONALITIES = ["IN", "NG", "CN", "PK", "TR", "ZA", "PH", "UA", "GH", "BR"]
LODGING_BASES = ["hotel", "host", "rental", "other"]
CASE_STATES = ["open", "ready_to_submit", "submitted", "action_required", "closed", "withdrawn"]
DRAFT_STATES = ["staged", "promoted", "discarded"]
APPLICABILITY_OUTCOMES = ["applies", "not_applicable", "conditional", "manual_review"]
ITINERARY_FINDINGS = ["satisfied_by_itinerary", "action_required", "insufficient_data"]
ITINERARY_FINDING_CODES = [
    "passport_validity_shortfall",
    "passport_age_exceeded",
    "stay_exceeds_max_days",
    "insurance_below_threshold",
    "insurance_period_shortfall",
    "lodging_outside_window",
    "lodgement_window_late",
    "lodgement_window_early",
]
READINESS_VALUES = ["ready_to_submit", "not_ready"]
REOPEN_REASON_CODES = [
    "further_documents_requested",
    "departure_date_changed",
    "upstream_rule_version_changed",
    "upstream_rule_version_withdrawn",
]
CONSULATE_STATUS_MAP = {
    "submitted_accepted": "accepted",
    "further_documents_requested": "further_documents_requested",
    "departure_date_changed": "departure_date_changed",
    "other": "other",
}
EVIDENCE_STATUS_LABELS = ["missing", "received", "accepted", "rejected", "expired"]
EVIDENCE_STANDING = ["evidence_accepted", "evidence_outstanding", "not_applicable"]
CLOSE_REASON_CODES = ["decided", "refused", "abandoned_by_traveler", "other"]
WITHDRAW_REASON_CODES = ["traveler_cancelled", "duplicate_case", "incorrect_traveler", "other"]
DISCARD_REASON_CODES = ["traveler_cancelled", "duplicate_draft", "incorrect_traveler", "other"]
FEE_BANDS = ["adult", "child_6_11", "child_under_6", "readmission_agreement_national"]
KNOWN_APPLIES_KEYS = ("nationality", "passport_type", "travel_purpose", "residence_country")
KNOWN_THRESHOLD_KEYS = (
    "months_after_departure",
    "max_issue_age_years",
    "coverage_min_eur",
    "coverage_period",
    "lodging_window",
)

REFERENCE_CATALOGUE: Dict[str, object] = {
    "travel_purposes": TRAVEL_PURPOSES,
    "passport_types": PASSPORT_TYPES,
    "nationalities": NATIONALITIES,
    "residence_country": "GB",
    "destination_country": "PT",
    "lodging_bases": LODGING_BASES,
    "case_states": CASE_STATES,
    "draft_states": DRAFT_STATES,
    "applicability_outcomes": APPLICABILITY_OUTCOMES,
    "itinerary_findings": ITINERARY_FINDINGS,
    "itinerary_finding_codes": ITINERARY_FINDING_CODES,
    "readiness_values": READINESS_VALUES,
    "reopen_reason_codes": REOPEN_REASON_CODES,
    "consulate_status_map": CONSULATE_STATUS_MAP,
    "evidence_status_labels": EVIDENCE_STATUS_LABELS,
    "evidence_standing": EVIDENCE_STANDING,
    "close_reason_codes": CLOSE_REASON_CODES,
    "withdraw_reason_codes": WITHDRAW_REASON_CODES,
    "discard_reason_codes": DISCARD_REASON_CODES,
    "fee_bands": FEE_BANDS,
    "reference_formats": {
        "draft_reference": "DRF-BRS-YYYY-NNNN",
        "application_reference": "VISA-BRS-YYYY-NNNN",
        "pin_id": "PIN-BRS-YYYY-NNNN",
        "evidence_read_id": "EVR-BRS-YYYY-NNNN",
        "submission_record_id": "SUB-BRS-YYYY-NNNN",
    },
    "date_formats": {
        "date": "YYYY-MM-DD",
        "instant": "RFC 3339 UTC, rendered Europe/London on read",
    },
    "pagination": {"default_page_size": 20, "max_page_size": 100},
    "fees": {"consular_currency": "EUR", "office_currency": "GBP", "conversion": "none"},
}


# ---------------------------------------------------------------------------
# Calendar and instant helpers
# ---------------------------------------------------------------------------
def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise Refusal("invalid_field", f"{field} must be a YYYY-MM-DD string", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise Refusal("invalid_field", f"{field} must be a valid calendar date in YYYY-MM-DD form", field)
    if parsed.isoformat() != value:
        raise Refusal("invalid_field", f"{field} must be a zero-padded YYYY-MM-DD date", field)
    return parsed


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise Refusal("invalid_field", f"{field} must be an RFC 3339 date-time string", field)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise Refusal("invalid_field", f"{field} must be an RFC 3339 date-time string", field)
    if parsed.tzinfo is None:
        raise Refusal("invalid_field", f"{field} must carry a UTC offset", field)
    return parsed.astimezone(timezone.utc)


def _normalize_instant(value: object, field: str) -> str:
    return _parse_instant(value, field).isoformat()


def _last_sunday(year: int, month: int) -> date:
    day = date(year, month, 31)
    while day.weekday() != 6:
        day -= timedelta(days=1)
    return day


def _is_bst(moment: datetime) -> bool:
    naive = moment.astimezone(timezone.utc).replace(tzinfo=None)
    start = datetime.combine(_last_sunday(naive.year, 3), time(1, 0))
    end = datetime.combine(_last_sunday(naive.year, 10), time(1, 0))
    return start <= naive < end


def _london_local(instant: str) -> str:
    moment = _parse_instant(instant, "instant")
    offset = 1 if _is_bst(moment) else 0
    local = moment + timedelta(hours=offset)
    return local.replace(tzinfo=None).isoformat() + f"+{offset:02d}:00"


def _add_months(day: date, months: int) -> date:
    year = day.year + (day.month - 1 + months) // 12
    month = (day.month - 1 + months) % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
Number = Union[int, float]
ThresholdValue = Union[str, int, float, bool, None]
ItineraryValue = Union[str, int, float, date, None]


class FeeBand(BaseModel):
    traveler_band: Literal[
        "adult", "child_6_11", "child_under_6", "readmission_agreement_national"
    ]
    amount: Number = Field(description="Consular fee amount as published, never converted.")
    currency: Literal["EUR"] = "EUR"
    source_reference: str = ""


class RequirementLine(BaseModel):
    line_no: int
    requirement_code: str
    label: str
    category: str
    obligation: Literal["mandatory", "conditional"]
    condition_text: Optional[str] = None
    applies_to: Optional[Dict[str, List[str]]] = None
    accepted_evidence: List[str] = Field(default_factory=list)
    thresholds: Optional[Dict[str, ThresholdValue]] = None
    source_reference: str = ""
    notes: Optional[str] = None


class RulePin(BaseModel):
    pin_id: str
    draft_reference: Optional[str] = None
    application_reference: Optional[str] = None
    rule_set_code: str
    rule_version: int
    content_sha256: str
    effective_from: str
    effective_to: Optional[str] = None
    validity_window_start: str
    validity_window_end: str
    max_stay_days: int
    reference_period_days: int
    lodging_window_earliest_days_before_departure: Optional[int] = None
    lodging_window_latest_days_before_departure: Optional[int] = None
    consular_fee_schedule: List[FeeBand] = Field(default_factory=list)
    requirement_lines: List[RequirementLine] = Field(default_factory=list)
    resolved_as_of: str
    pinned_at: str
    pin_status: Literal["current", "superseded_by_pin", "upstream_withdrawn_observed"] = "current"
    superseded_by: Optional[str] = None


class ComparisonLine(BaseModel):
    line_no: int
    requirement_code: str
    category: str
    obligation: str
    applicability: Literal["applies", "not_applicable", "conditional", "manual_review"]
    itinerary_finding: Literal["satisfied_by_itinerary", "action_required", "insufficient_data"]
    evidence_required: bool = False
    finding_code: Optional[str] = None
    finding_note: Optional[str] = None
    condition_text: Optional[str] = None


class CaseFinding(BaseModel):
    finding_code: str
    finding_note: str


class RequirementComparison(BaseModel):
    draft_reference: Optional[str] = None
    application_reference: Optional[str] = None
    comparison_version: int
    supersedes_version: Optional[int] = None
    rule_pin_id: str
    rule_set_code: str
    rule_version: int
    content_sha256: str
    itinerary_revision: int
    intended_departure_date: str
    intended_return_date: str
    stay_days: int
    lines: List[ComparisonLine] = Field(default_factory=list)
    header_findings: List[CaseFinding] = Field(default_factory=list)
    overall_outcome: Literal["satisfied_by_itinerary", "action_required", "insufficient_data"]
    blocking_line_nos: List[int] = Field(default_factory=list)
    lodgement_standing: Literal["within_window", "early", "late"] = "within_window"
    lodgement_finding_code: Optional[str] = None
    reopen_reason_code: Optional[str] = None
    note: Optional[str] = None
    recorded_at: str


class ChecklistLine(BaseModel):
    line_no: int
    requirement_code: str
    label: str
    category: str
    obligation: str
    applies_to: Optional[Dict[str, List[str]]] = None
    accepted_evidence: List[str] = Field(default_factory=list)
    thresholds: Optional[Dict[str, ThresholdValue]] = None
    applicability: Literal["applies", "not_applicable", "conditional", "manual_review"]


class RequirementChecklist(BaseModel):
    application_reference: str
    checklist_version: int
    comparison_version: int
    traveler_display_name: str
    destination_country: str
    nationality: str
    passport_type: str
    travel_purpose: str
    rule_set_code: str
    rule_version: int
    content_sha256: str
    intended_departure_date: str
    intended_return_date: str
    checklist_issued_at: str
    lines: List[ChecklistLine] = Field(default_factory=list)


class EvidenceLine(BaseModel):
    line_no: int
    requirement_code: str
    status_label: Literal["missing", "received", "accepted", "rejected", "expired"]
    mapped_standing: Literal["evidence_accepted", "evidence_outstanding", "not_applicable"]
    evidence_reference: List[str] = Field(default_factory=list)


class EvidenceCounts(BaseModel):
    accepted: int = 0
    outstanding: int = 0
    not_applicable: int = 0


class EvidenceStatusRead(BaseModel):
    evidence_read_id: str
    application_reference: str
    checklist_version: int
    read_at: str
    lines: List[EvidenceLine] = Field(default_factory=list)
    counts: EvidenceCounts = Field(default_factory=EvidenceCounts)
    note: Optional[str] = None


class OutstandingLine(BaseModel):
    line_no: int
    requirement_code: str
    reason: str


class BlockingFinding(BaseModel):
    line_no: Optional[int] = None
    requirement_code: Optional[str] = None
    finding_code: Optional[str] = None
    finding_note: Optional[str] = None


class ReadinessDecision(BaseModel):
    decision_version: int
    application_reference: str
    readiness: Literal["ready_to_submit", "not_ready"]
    comparison_version: int
    checklist_version: int
    evidence_read_id: str
    outstanding_lines: List[OutstandingLine] = Field(default_factory=list)
    blocking_findings: List[BlockingFinding] = Field(default_factory=list)
    decided_at: str
    note: Optional[str] = None
    superseded_by: Optional[int] = None
    reset_reason: Optional[str] = None


class SubmissionStatusRecord(BaseModel):
    submission_record_id: str
    application_reference: str
    consulate_returned_reference: str
    submitted_at: str
    appointment_at: Optional[str] = None
    consulate_status_label_raw: str
    consulate_status: Literal[
        "accepted", "further_documents_requested", "departure_date_changed", "other"
    ]
    outstanding_action: Optional[str] = None
    supersedes_record_id: Optional[str] = None
    note: Optional[str] = None
    recorded_at: str


class CaseEvent(BaseModel):
    event_id: str
    subject_reference: str
    event_type: str
    at: str
    at_local: str
    reason_code: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    note: Optional[str] = None


class CaseDraft(BaseModel):
    draft_reference: str
    status: Literal["staged", "promoted", "discarded"] = "staged"
    traveler_display_name: str
    nationality: str
    passport_type: str
    passport_number: Optional[str] = None
    passport_issue_date: str
    passport_expiry_date: str
    residence_country: Literal["GB"] = "GB"
    uk_residence_permit_type: str
    uk_residence_permit_expiry: str
    destination_country: Literal["PT"] = "PT"
    travel_purpose: str
    intended_departure_date: str
    intended_return_date: str
    stay_days: int
    lodging_basis: str
    lodging_start_date: Optional[str] = None
    lodging_end_date: Optional[str] = None
    insurance_coverage_eur: Optional[Number] = None
    insurance_start_date: Optional[str] = None
    insurance_end_date: Optional[str] = None
    validation_findings: List[str] = Field(default_factory=list)
    application_reference: Optional[str] = None
    created_at: str
    updated_at: str
    discard_reason_code: Optional[str] = None
    discarded_at: Optional[str] = None


class ItineraryRevision(BaseModel):
    application_reference: str
    revision_no: int
    supersedes_revision_no: Optional[int] = None
    traveler_display_name: str
    nationality: str
    passport_type: str
    passport_number: Optional[str] = None
    passport_issue_date: str
    passport_expiry_date: str
    residence_country: Literal["GB"] = "GB"
    uk_residence_permit_type: str
    uk_residence_permit_expiry: str
    destination_country: Literal["PT"] = "PT"
    travel_purpose: str
    intended_departure_date: str
    intended_return_date: str
    stay_days: int
    lodging_basis: str
    lodging_start_date: Optional[str] = None
    lodging_end_date: Optional[str] = None
    insurance_coverage_eur: Optional[Number] = None
    insurance_start_date: Optional[str] = None
    insurance_end_date: Optional[str] = None
    reason_note: Optional[str] = None
    recorded_at: str


class ApplicationCase(BaseModel):
    application_reference: str
    draft_reference: str
    case_state: Literal[
        "open", "ready_to_submit", "submitted", "action_required", "closed", "withdrawn"
    ] = "open"
    traveler_display_name: str
    nationality: str
    passport_type: str
    passport_number: Optional[str] = None
    passport_issue_date: str
    passport_expiry_date: str
    residence_country: Literal["GB"] = "GB"
    uk_residence_permit_type: str
    uk_residence_permit_expiry: str
    destination_country: Literal["PT"] = "PT"
    travel_purpose: str
    current_itinerary_revision: int = 1
    intended_departure_date: str
    intended_return_date: str
    stay_days: int
    lodging_basis: str
    lodging_start_date: Optional[str] = None
    lodging_end_date: Optional[str] = None
    insurance_coverage_eur: Optional[Number] = None
    insurance_start_date: Optional[str] = None
    insurance_end_date: Optional[str] = None
    current_rule_pin_id: Optional[str] = None
    pending_reopen_reason_code: Optional[str] = None
    current_comparison_version: Optional[int] = None
    current_checklist_version: Optional[int] = None
    readiness_standing: Optional[Literal["ready_to_submit", "not_ready"]] = None
    current_submission_status: Optional[
        Literal["accepted", "further_documents_requested", "departure_date_changed", "other"]
    ] = None
    consulate_returned_reference: Optional[str] = None
    outstanding_action: Optional[str] = None
    created_at: str
    updated_at: str
    closed_at: Optional[str] = None
    closure_reason_code: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdraw_reason_code: Optional[str] = None


class TripCaseState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    draft_seq: int = 0
    case_seq: int = 0
    pin_seq: int = 0
    evidence_read_seq: int = 0
    submission_seq: int = 0
    event_seq: int = 0
    drafts: Dict[str, CaseDraft] = Field(default_factory=dict)
    cases: Dict[str, ApplicationCase] = Field(default_factory=dict)
    itinerary_revisions: Dict[str, ItineraryRevision] = Field(default_factory=dict)
    rule_pins: Dict[str, RulePin] = Field(default_factory=dict)
    comparisons: Dict[str, RequirementComparison] = Field(default_factory=dict)
    checklists: Dict[str, RequirementChecklist] = Field(default_factory=dict)
    evidence_reads: Dict[str, EvidenceStatusRead] = Field(default_factory=dict)
    readiness_decisions: Dict[str, ReadinessDecision] = Field(default_factory=dict)
    submission_records: Dict[str, SubmissionStatusRecord] = Field(default_factory=dict)
    events: Dict[str, CaseEvent] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    FeeBand,
    RequirementLine,
    RulePin,
    ComparisonLine,
    CaseFinding,
    RequirementComparison,
    ChecklistLine,
    RequirementChecklist,
    EvidenceLine,
    EvidenceCounts,
    EvidenceStatusRead,
    OutstandingLine,
    BlockingFinding,
    ReadinessDecision,
    SubmissionStatusRecord,
    CaseEvent,
    CaseDraft,
    ItineraryRevision,
    ApplicationCase,
    TripCaseState,
]


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/draft_seq",
        "/case_seq",
        "/pin_seq",
        "/evidence_read_seq",
        "/submission_seq",
        "/event_seq",
        "/cases/*/application_reference",
        "/cases/*/created_at",
        "/drafts/*/draft_reference",
    ],
    "collections": {
        "/drafts": {
            "key": "draft_reference",
            "counter": "/draft_seq",
            "counter_pattern": r"^(?:DRF-BRS-\d{4}-)(\d+)$",
        },
        "/cases": {
            "key": "application_reference",
            "counter": "/case_seq",
            "counter_pattern": r"^(?:VISA-BRS-\d{4}-)(\d+)$",
        },
        "/rule_pins": {
            "key": "pin_id",
            "counter": "/pin_seq",
            "counter_pattern": r"^(?:PIN-BRS-\d{4}-)(\d+)$",
        },
        "/evidence_reads": {
            "key": "evidence_read_id",
            "counter": "/evidence_read_seq",
            "counter_pattern": r"^(?:EVR-BRS-\d{4}-)(\d+)$",
        },
        "/submission_records": {
            "key": "submission_record_id",
            "counter": "/submission_seq",
            "counter_pattern": r"^(?:SUB-BRS-\d{4}-)(\d+)$",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: only cross-record links and terminal history."""
    drafts = after.get("drafts") or {}
    cases = after.get("cases") or {}
    pins = after.get("rule_pins") or {}
    comparisons = after.get("comparisons") or {}
    checklists = after.get("checklists") or {}
    revisions = after.get("itinerary_revisions") or {}

    for ref, case in cases.items():
        draft_ref = case.get("draft_reference")
        if draft_ref and draft_ref not in drafts:
            raise ValueError(
                f"case {ref} field draft_reference cites {draft_ref}, which is not a stored draft; "
                f"add that draft row or point the case at an existing draft"
            )
        pin_id = case.get("current_rule_pin_id")
        if pin_id and pin_id not in pins:
            raise ValueError(
                f"case {ref} field current_rule_pin_id cites {pin_id}, which is not a stored rule pin; "
                f"add the pin row or clear the field"
            )
    for pin_id, pin in pins.items():
        app = pin.get("application_reference")
        if app and app not in cases:
            raise ValueError(
                f"rule pin {pin_id} field application_reference cites {app}, which is not a stored case; "
                f"correct the pointer or clear it"
            )
        draft = pin.get("draft_reference")
        if draft and draft not in drafts:
            raise ValueError(
                f"rule pin {pin_id} field draft_reference cites {draft}, which is not a stored draft; "
                f"correct the pointer or clear it"
            )
    for key, comp in comparisons.items():
        if comp.get("rule_pin_id") not in pins:
            raise ValueError(
                f"comparison {key} field rule_pin_id cites {comp.get('rule_pin_id')}, which is not a stored "
                f"rule pin; add that pin or correct the pointer"
            )
    for key, checklist in checklists.items():
        if checklist.get("application_reference") not in cases:
            raise ValueError(
                f"checklist {key} field application_reference cites "
                f"{checklist.get('application_reference')}, which is not a stored case"
            )
    for key, rev in revisions.items():
        if rev.get("application_reference") not in cases:
            raise ValueError(
                f"itinerary revision {key} field application_reference cites "
                f"{rev.get('application_reference')}, which is not a stored case"
            )
    for ref, old in (before.get("cases") or {}).items():
        if old.get("case_state") in ("closed", "withdrawn"):
            new = cases.get(ref)
            if new is None:
                raise ValueError(
                    f"case {ref} field case_state is terminal ({old.get('case_state')}) and cannot be removed"
                )
            if new.get("case_state") != old.get("case_state"):
                raise ValueError(
                    f"case {ref} field case_state is terminal ({old.get('case_state')}) and cannot be "
                    f"changed to {new.get('case_state')}"
                )


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock hook: move current_time forward and persist nothing else."""
    new_state = dict(state)
    old_raw = new_state.get("current_time") or "2026-07-20T14:00:00+00:00"
    old_dt = _parse_instant(old_raw, "current_time")
    new_dt = _parse_instant(new_time, "new_time")
    if new_dt < old_dt:
        raise ValueError("new_time must not precede current_time")
    new_state["current_time"] = new_dt.isoformat()
    return new_state


def _as_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal("invalid_field", f"{field} must be a number", field)
    if not math.isfinite(float(value)):
        raise Refusal("invalid_field", f"{field} must be a finite number", field)
    return float(value)


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise Refusal("invalid_field", f"{field} must be a string", field)
    if not value.strip():
        raise Refusal("invalid_field", f"{field} must not be blank", field)
    return value


def _closed(value: object, field: str, allowed: List[str]) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise Refusal(
            "invalid_field",
            f"{field} must be one of {', '.join(allowed)}",
            field,
        )
    return value


def _clean_itinerary(
    traveler_display_name: object,
    nationality: object,
    passport_type: object,
    passport_number: object,
    passport_issue_date: object,
    passport_expiry_date: object,
    uk_residence_permit_type: object,
    uk_residence_permit_expiry: object,
    travel_purpose: object,
    intended_departure_date: object,
    intended_return_date: object,
    lodging_basis: object,
    lodging_start_date: object,
    lodging_end_date: object,
    insurance_coverage_eur: object,
    insurance_start_date: object,
    insurance_end_date: object,
) -> Dict[str, object]:
    """Validate and normalise staged itinerary facts; returns the stored field map."""
    name = _require_text(traveler_display_name, "traveler_display_name")
    nationality_code = _closed(nationality, "nationality", NATIONALITIES)
    passport_kind = _closed(passport_type, "passport_type", PASSPORT_TYPES)
    purpose = _closed(travel_purpose, "travel_purpose", TRAVEL_PURPOSES)
    lodging = _closed(lodging_basis, "lodging_basis", LODGING_BASES)

    number: Optional[str] = None
    if passport_number is not None:
        number = _require_text(passport_number, "passport_number")
    permit_type = _require_text(uk_residence_permit_type, "uk_residence_permit_type")

    issued = _parse_date(passport_issue_date, "passport_issue_date")
    expires = _parse_date(passport_expiry_date, "passport_expiry_date")
    permit_expiry = _parse_date(uk_residence_permit_expiry, "uk_residence_permit_expiry")
    departure = _parse_date(intended_departure_date, "intended_departure_date")
    returns = _parse_date(intended_return_date, "intended_return_date")

    if returns <= departure:
        raise Refusal(
            "invalid_field",
            "intended_return_date must be after intended_departure_date",
            "intended_return_date",
        )
    if expires <= departure:
        raise Refusal(
            "invalid_field",
            "passport_expiry_date must be after intended_departure_date",
            "passport_expiry_date",
        )

    lodge_start: Optional[date] = None
    lodge_end: Optional[date] = None
    if lodging_start_date is not None:
        lodge_start = _parse_date(lodging_start_date, "lodging_start_date")
    if lodging_end_date is not None:
        lodge_end = _parse_date(lodging_end_date, "lodging_end_date")
    if lodge_start is not None and lodge_end is not None and lodge_end < lodge_start:
        raise Refusal(
            "invalid_field",
            "lodging_end_date must not precede lodging_start_date",
            "lodging_end_date",
        )

    coverage: Optional[float] = None
    if insurance_coverage_eur is not None:
        coverage = _as_number(insurance_coverage_eur, "insurance_coverage_eur")
        if coverage < 0:
            raise Refusal(
                "invalid_field", "insurance_coverage_eur must be zero or greater", "insurance_coverage_eur"
            )
    ins_start: Optional[date] = None
    ins_end: Optional[date] = None
    if insurance_start_date is not None:
        ins_start = _parse_date(insurance_start_date, "insurance_start_date")
    if insurance_end_date is not None:
        ins_end = _parse_date(insurance_end_date, "insurance_end_date")
    if ins_start is not None and ins_end is not None and ins_end < ins_start:
        raise Refusal(
            "invalid_field",
            "insurance_end_date must not precede insurance_start_date",
            "insurance_end_date",
        )

    findings: List[str] = []
    if ins_start is not None and ins_start > departure:
        findings.append("insurance_start_date is after intended_departure_date")
    if ins_end is not None and ins_end < returns:
        findings.append("insurance_end_date is before intended_return_date")
    if lodge_start is not None and lodge_start < departure:
        findings.append("lodging_start_date is before intended_departure_date")
    if lodge_end is not None and lodge_end > returns:
        findings.append("lodging_end_date is after intended_return_date")
    if permit_expiry < returns:
        findings.append("uk_residence_permit_expiry is before intended_return_date")

    stay_days = (returns - departure).days + 1
    return {
        "traveler_display_name": name,
        "nationality": nationality_code,
        "passport_type": passport_kind,
        "passport_number": number,
        "passport_issue_date": issued.isoformat(),
        "passport_expiry_date": expires.isoformat(),
        "uk_residence_permit_type": permit_type,
        "uk_residence_permit_expiry": permit_expiry.isoformat(),
        "travel_purpose": purpose,
        "intended_departure_date": departure.isoformat(),
        "intended_return_date": returns.isoformat(),
        "stay_days": stay_days,
        "lodging_basis": lodging,
        "lodging_start_date": lodge_start.isoformat() if lodge_start else None,
        "lodging_end_date": lodge_end.isoformat() if lodge_end else None,
        "insurance_coverage_eur": coverage,
        "insurance_start_date": ins_start.isoformat() if ins_start else None,
        "insurance_end_date": ins_end.isoformat() if ins_end else None,
        "validation_findings": findings,
    }


class TripCase:
    """TripCase: the VisaOffice consultant's case desk."""

    def __init__(self, config: dict) -> None:
        if isinstance(config, TripCaseState):
            self.config = TripCaseState(**config.model_dump())
        else:
            self.config = TripCaseState(**config)

    # -- clock -------------------------------------------------------------
    def _now(self) -> str:
        return _normalize_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return date.fromisoformat(_london_local(self._now())[:10])

    def _year(self) -> int:
        return int(self._now()[:4])

    # -- identifiers -------------------------------------------------------
    def _alloc(self, seq_attr: str, template: str, taken: Dict[str, object]) -> str:
        seq = int(getattr(self.config, seq_attr))
        while True:
            seq += 1
            candidate = template.format(year=self._year(), seq=seq)
            if candidate not in taken:
                break
        setattr(self.config, seq_attr, seq)
        return candidate

    def _alloc_draft(self) -> str:
        return self._alloc("draft_seq", "DRF-BRS-{year}-{seq:04d}", self.config.drafts)

    def _alloc_case(self) -> str:
        return self._alloc("case_seq", "VISA-BRS-{year}-{seq:04d}", self.config.cases)

    def _alloc_pin(self) -> str:
        return self._alloc("pin_seq", "PIN-BRS-{year}-{seq:04d}", self.config.rule_pins)

    def _alloc_evr(self) -> str:
        return self._alloc(
            "evidence_read_seq", "EVR-BRS-{year}-{seq:04d}", self.config.evidence_reads
        )

    def _alloc_sub(self) -> str:
        return self._alloc(
            "submission_seq", "SUB-BRS-{year}-{seq:04d}", self.config.submission_records
        )

    # -- events ------------------------------------------------------------
    def _add_event(
        self,
        subject: str,
        event_type: str,
        reason_code: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
        note: Optional[str] = None,
        at: Optional[str] = None,
    ) -> str:
        seq = self.config.event_seq
        while True:
            seq += 1
            event_id = f"EVT-{seq:06d}"
            if event_id not in self.config.events:
                break
        self.config.event_seq = seq
        moment = at or self._now()
        self.config.events[event_id] = CaseEvent(
            event_id=event_id,
            subject_reference=subject,
            event_type=event_type,
            at=moment,
            at_local=_london_local(moment),
            reason_code=reason_code,
            changed_fields=changed_fields or [],
            note=note,
        )
        return event_id

    # -- lookups -----------------------------------------------------------
    def _subject(self, reference: object) -> tuple:
        ref = _require_text(reference, "reference")
        if ref in self.config.cases:
            return "case", self.config.cases[ref]
        if ref in self.config.drafts:
            return "draft", self.config.drafts[ref]
        raise Refusal("case_not_found", f"no case or draft exists for {ref}", "reference")

    def _case(self, reference: object) -> ApplicationCase:
        ref = _require_text(reference, "application_reference")
        case = self.config.cases.get(ref)
        if case is None:
            raise Refusal("case_not_found", f"no case exists for {ref}", "application_reference")
        return case

    def _comparison(self, app_ref: str, version: Optional[int]) -> Optional[RequirementComparison]:
        if version is None:
            return None
        for key in sorted(self.config.comparisons):
            comp = self.config.comparisons[key]
            if comp.application_reference == app_ref and comp.comparison_version == version:
                return comp
        return None

    def _checklist(self, app_ref: str, version: Optional[int]) -> Optional[RequirementChecklist]:
        if version is None:
            return None
        for key in sorted(self.config.checklists):
            row = self.config.checklists[key]
            if row.application_reference == app_ref and row.checklist_version == version:
                return row
        return None

    def _decisions(self, app_ref: str) -> List[ReadinessDecision]:
        rows = [
            row
            for row in self.config.readiness_decisions.values()
            if row.application_reference == app_ref
        ]
        rows.sort(key=lambda row: row.decision_version)
        return rows

    def _latest_decision(self, app_ref: str) -> Optional[ReadinessDecision]:
        rows = self._decisions(app_ref)
        return rows[-1] if rows else None

    def _latest_evidence_read(
        self, app_ref: str, checklist_version: Optional[int] = None
    ) -> Optional[EvidenceStatusRead]:
        rows = [
            row
            for row in self.config.evidence_reads.values()
            if row.application_reference == app_ref
            and (checklist_version is None or row.checklist_version == checklist_version)
        ]
        rows.sort(key=lambda row: (row.read_at, row.evidence_read_id))
        return rows[-1] if rows else None

    def _latest_submission(self, app_ref: str) -> Optional[SubmissionStatusRecord]:
        rows = [
            row
            for row in self.config.submission_records.values()
            if row.application_reference == app_ref
        ]
        rows.sort(key=lambda row: (row.recorded_at, row.submission_record_id))
        return rows[-1] if rows else None

    def _revision(self, app_ref: str, number: Optional[int]) -> Optional[ItineraryRevision]:
        if number is None:
            return None
        for key in sorted(self.config.itinerary_revisions):
            row = self.config.itinerary_revisions[key]
            if row.application_reference == app_ref and row.revision_no == number:
                return row
        return None

    def _draft_pins(self, draft_ref: str) -> List[RulePin]:
        rows = [
            pin
            for pin in self.config.rule_pins.values()
            if pin.draft_reference == draft_ref
        ]
        rows.sort(key=lambda pin: pin.pin_id)
        return rows

    def _current_pin_for(self, kind: str, subject) -> Optional[RulePin]:
        if kind == "case":
            if not subject.current_rule_pin_id:
                return None
            return self.config.rule_pins.get(subject.current_rule_pin_id)
        for pin in reversed(self._draft_pins(subject.draft_reference)):
            if pin.pin_status == "current":
                return pin
        return None

    def _reset_readiness(self, app_ref: str, reason: str) -> None:
        latest = self._latest_decision(app_ref)
        if latest is not None and latest.reset_reason is None:
            latest.reset_reason = reason
        self.config.cases[app_ref].readiness_standing = None

    # -- serialisers -------------------------------------------------------
    @staticmethod
    def _pin_view(pin: RulePin) -> Dict[str, object]:
        return {
            "pin_id": pin.pin_id,
            "draft_reference": pin.draft_reference,
            "application_reference": pin.application_reference,
            "rule_set_code": pin.rule_set_code,
            "rule_version": pin.rule_version,
            "content_sha256": pin.content_sha256,
            "effective_from": pin.effective_from,
            "effective_to": pin.effective_to,
            "validity_window_start": pin.validity_window_start,
            "validity_window_end": pin.validity_window_end,
            "max_stay_days": pin.max_stay_days,
            "reference_period_days": pin.reference_period_days,
            "lodging_window_earliest_days_before_departure": pin.lodging_window_earliest_days_before_departure,
            "lodging_window_latest_days_before_departure": pin.lodging_window_latest_days_before_departure,
            "consular_fee_schedule": [band.model_dump() for band in pin.consular_fee_schedule],
            "requirement_lines": [line.model_dump() for line in pin.requirement_lines],
            "resolved_as_of": pin.resolved_as_of,
            "pinned_at": pin.pinned_at,
            "pin_status": pin.pin_status,
            "superseded_by": pin.superseded_by,
        }

    @staticmethod
    def _comparison_view(comp: RequirementComparison) -> Dict[str, object]:
        return comp.model_dump()

    @staticmethod
    def _checklist_view(row: RequirementChecklist) -> Dict[str, object]:
        return {
            "application_reference": row.application_reference,
            "checklist_version": row.checklist_version,
            "comparison_version": row.comparison_version,
            "traveler_display_name": row.traveler_display_name,
            "destination_country": row.destination_country,
            "nationality": row.nationality,
            "passport_type": row.passport_type,
            "travel_purpose": row.travel_purpose,
            "rule_set_code": row.rule_set_code,
            "rule_version": row.rule_version,
            "content_sha256": row.content_sha256,
            "intended_departure_date": row.intended_departure_date,
            "intended_return_date": row.intended_return_date,
            "checklist_issued_at": row.checklist_issued_at,
            "lines": [line.model_dump() for line in row.lines],
        }

    @staticmethod
    def _draft_view(draft: CaseDraft) -> Dict[str, object]:
        return {
            "draft_reference": draft.draft_reference,
            "status": draft.status,
            "traveler_display_name": draft.traveler_display_name,
            "nationality": draft.nationality,
            "passport_type": draft.passport_type,
            "passport_number": draft.passport_number,
            "passport_issue_date": draft.passport_issue_date,
            "passport_expiry_date": draft.passport_expiry_date,
            "residence_country": draft.residence_country,
            "uk_residence_permit_type": draft.uk_residence_permit_type,
            "uk_residence_permit_expiry": draft.uk_residence_permit_expiry,
            "destination_country": draft.destination_country,
            "travel_purpose": draft.travel_purpose,
            "intended_departure_date": draft.intended_departure_date,
            "intended_return_date": draft.intended_return_date,
            "stay_days": draft.stay_days,
            "lodging_basis": draft.lodging_basis,
            "lodging_start_date": draft.lodging_start_date,
            "lodging_end_date": draft.lodging_end_date,
            "insurance_coverage_eur": draft.insurance_coverage_eur,
            "insurance_start_date": draft.insurance_start_date,
            "insurance_end_date": draft.insurance_end_date,
            "validation_findings": list(draft.validation_findings),
            "application_reference": draft.application_reference,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
            "discard_reason_code": draft.discard_reason_code,
            "discarded_at": draft.discarded_at,
        }

    # ==================================================================
    # Rule pinning and comparison
    # ==================================================================
    @staticmethod
    def _facts(subject) -> Dict[str, object]:
        return {
            "nationality": subject.nationality,
            "passport_type": subject.passport_type,
            "travel_purpose": subject.travel_purpose,
            "residence_country": subject.residence_country,
            "passport_issue_date": subject.passport_issue_date,
            "passport_expiry_date": subject.passport_expiry_date,
            "intended_departure_date": subject.intended_departure_date,
            "intended_return_date": subject.intended_return_date,
            "stay_days": subject.stay_days,
            "lodging_start_date": subject.lodging_start_date,
            "lodging_end_date": subject.lodging_end_date,
            "insurance_coverage_eur": subject.insurance_coverage_eur,
            "insurance_start_date": subject.insurance_start_date,
            "insurance_end_date": subject.insurance_end_date,
        }

    @staticmethod
    def _applicability(line: RequirementLine, facts: Dict[str, object]) -> tuple:
        if line.obligation == "conditional":
            cond_blob = " ".join(
                str(part)
                for part in (
                    line.requirement_code,
                    line.category,
                    line.condition_text or "",
                    line.applies_to or "",
                )
            ).lower()
            if any(tok in cond_blob for tok in ("minor", "under 18", "under_18", "age_under_18")):
                return "not_applicable", "conditional minor requirement does not apply to an adult applicant"
        if line.applies_to is None:
            text = line.condition_text or "the rule states no structured applicability"
            return "manual_review", f"applicability is prose-only: {text}"
        for key in line.applies_to:
            if key not in KNOWN_APPLIES_KEYS:
                text = line.condition_text or f"applies_to key {key} is not an itinerary field"
                return "manual_review", f"applicability cannot be evaluated: {text}"
        for key, values in line.applies_to.items():
            if "*" in values:
                continue
            actual = facts.get(key)
            if not isinstance(actual, str) or actual not in values:
                return "not_applicable", f"itinerary {key} {actual} is outside the line's scope"
        if line.obligation == "conditional":
            return "conditional", None
        return "applies", None

    @staticmethod
    def _evaluate_thresholds(line: RequirementLine, facts: Dict[str, object], pin: RulePin) -> tuple:
        thresholds = line.thresholds or {}
        for key in thresholds:
            if key not in KNOWN_THRESHOLD_KEYS:
                return "insufficient", None, f"threshold {key} is not evaluable by TripCase"
        departure = date.fromisoformat(str(facts["intended_departure_date"]))
        returns = date.fromisoformat(str(facts["intended_return_date"]))
        if "months_after_departure" in thresholds:
            months = int(float(thresholds["months_after_departure"]))
            expiry = date.fromisoformat(str(facts["passport_expiry_date"]))
            required = _add_months(departure, months)
            if expiry < required:
                return (
                    "fail",
                    "passport_validity_shortfall",
                    f"passport expires {expiry.isoformat()}, before the required {required.isoformat()}",
                )
        if "max_issue_age_years" in thresholds:
            years = int(float(thresholds["max_issue_age_years"]))
            issued = date.fromisoformat(str(facts["passport_issue_date"]))
            earliest = _add_months(departure, -12 * years)
            if issued < earliest:
                return (
                    "fail",
                    "passport_age_exceeded",
                    f"passport was issued {issued.isoformat()}, before the latest permitted {earliest.isoformat()}",
                )
        if "coverage_min_eur" in thresholds:
            minimum = float(thresholds["coverage_min_eur"])
            coverage = facts.get("insurance_coverage_eur")
            if coverage is None:
                return "insufficient", None, "insurance_coverage_eur is not recorded for this itinerary"
            if float(coverage) < minimum:
                return (
                    "fail",
                    "insurance_below_threshold",
                    f"stated coverage {coverage} EUR is below the pinned minimum {thresholds['coverage_min_eur']} EUR",
                )
        if "coverage_period" in thresholds:
            ins_start = facts.get("insurance_start_date")
            ins_end = facts.get("insurance_end_date")
            if ins_start is None or ins_end is None:
                return (
                    "insufficient",
                    None,
                    "insurance_start_date and insurance_end_date are needed to test the coverage period",
                )
            if date.fromisoformat(str(ins_start)) > departure or date.fromisoformat(str(ins_end)) < returns:
                return (
                    "fail",
                    "insurance_period_shortfall",
                    f"insurance {ins_start} to {ins_end} does not cover the stay "
                    f"{departure.isoformat()} to {returns.isoformat()}",
                )
        if "lodging_window" in thresholds:
            lodging_start = facts.get("lodging_start_date")
            if lodging_start is None:
                return "insufficient", None, "lodging_start_date is not recorded for this itinerary"
            earliest_offset = pin.lodging_window_earliest_days_before_departure
            latest_offset = pin.lodging_window_latest_days_before_departure
            if earliest_offset is None or latest_offset is None:
                return "insufficient", None, "the pinned rule version sets no lodging window"
            start = date.fromisoformat(str(lodging_start))
            low = departure - timedelta(days=latest_offset)
            high = departure - timedelta(days=earliest_offset)
            if start < low or start > high:
                return (
                    "fail",
                    "lodging_outside_window",
                    f"lodging starts {start.isoformat()}, outside the permitted window "
                    f"{low.isoformat()} to {high.isoformat()}",
                )
        return "pass", None, None

    def _evaluate(self, pin: RulePin, facts: Dict[str, object]) -> tuple:
        lines: List[ComparisonLine] = []
        blocking: List[int] = []
        any_action = False
        all_settled = True
        for line in pin.requirement_lines:
            applicability, note = self._applicability(line, facts)
            code: Optional[str] = None
            finding_note: Optional[str] = note
            evidence_required = False
            if applicability == "not_applicable":
                finding = "satisfied_by_itinerary"
                finding_note = note or "the line does not apply to this itinerary"
            elif applicability == "manual_review":
                finding = "insufficient_data"
                evidence_required = True
                all_settled = False
            else:
                status, code, threshold_note = self._evaluate_thresholds(line, facts, pin)
                if status == "fail":
                    finding = "action_required"
                    evidence_required = bool(line.accepted_evidence)
                    blocking.append(line.line_no)
                    any_action = True
                    all_settled = False
                    finding_note = threshold_note
                elif status == "insufficient":
                    finding = "insufficient_data"
                    evidence_required = True
                    all_settled = False
                    finding_note = threshold_note
                elif line.accepted_evidence:
                    finding = "insufficient_data"
                    evidence_required = True
                    all_settled = False
                    finding_note = "filed evidence required: " + ", ".join(line.accepted_evidence)
                else:
                    finding = "satisfied_by_itinerary"
                    finding_note = "the itinerary meets the pinned requirement"
            lines.append(
                ComparisonLine(
                    line_no=line.line_no,
                    requirement_code=line.requirement_code,
                    category=line.category,
                    obligation=line.obligation,
                    applicability=applicability,
                    itinerary_finding=finding,
                    evidence_required=evidence_required,
                    finding_code=code,
                    finding_note=finding_note,
                    condition_text=line.condition_text if applicability == "manual_review" else None,
                )
            )
        header: List[CaseFinding] = []
        stay_days = int(float(facts["stay_days"]))
        if stay_days > pin.max_stay_days:
            header.append(
                CaseFinding(
                    finding_code="stay_exceeds_max_days",
                    finding_note=(
                        f"stay of {stay_days} days exceeds the pinned maximum of {pin.max_stay_days} "
                        f"days in {pin.reference_period_days} days"
                    ),
                )
            )
            any_action = True
            all_settled = False
        departure = date.fromisoformat(str(facts["intended_departure_date"]))
        earliest = _add_months(departure, -6)
        latest = departure - timedelta(days=15)
        today = self._today()
        if today < earliest:
            standing = "early"
            lodgement_code = "lodgement_window_early"
        elif today > latest:
            standing = "late"
            lodgement_code = "lodgement_window_late"
        else:
            standing = "within_window"
            lodgement_code = None
        if any_action:
            overall = "action_required"
        elif all_settled:
            overall = "satisfied_by_itinerary"
        else:
            overall = "insufficient_data"
        return lines, header, overall, blocking, standing, lodgement_code

    def _comparison_versions(self, reference: str) -> List[RequirementComparison]:
        rows = [
            comp
            for comp in self.config.comparisons.values()
            if comp.application_reference == reference or comp.draft_reference == reference
        ]
        rows.sort(key=lambda comp: comp.comparison_version)
        return rows

    def _checklist_versions(self, app_ref: str) -> List[RequirementChecklist]:
        rows = [row for row in self.config.checklists.values() if row.application_reference == app_ref]
        rows.sort(key=lambda row: row.checklist_version)
        return rows

    def _build_checklist(
        self,
        app_ref: str,
        version: int,
        comp: RequirementComparison,
        pin: RulePin,
        facts: Dict[str, object],
        issued_at: str,
    ) -> RequirementChecklist:
        by_no = {line.line_no: line for line in pin.requirement_lines}
        applicability = {line.line_no: line.applicability for line in comp.lines}
        lines: List[ChecklistLine] = []
        for line in pin.requirement_lines:
            lines.append(
                ChecklistLine(
                    line_no=line.line_no,
                    requirement_code=line.requirement_code,
                    label=line.label,
                    category=line.category,
                    obligation=line.obligation,
                    applies_to=copy.deepcopy(line.applies_to),
                    accepted_evidence=list(line.accepted_evidence),
                    thresholds=copy.deepcopy(line.thresholds),
                    applicability=applicability.get(line.line_no, "manual_review"),
                )
            )
        del by_no
        return RequirementChecklist(
            application_reference=app_ref,
            checklist_version=version,
            comparison_version=comp.comparison_version,
            traveler_display_name=str(facts["traveler_display_name"]),
            destination_country="PT",
            nationality=str(facts["nationality"]),
            passport_type=str(facts["passport_type"]),
            travel_purpose=str(facts["travel_purpose"]),
            rule_set_code=pin.rule_set_code,
            rule_version=pin.rule_version,
            content_sha256=pin.content_sha256,
            intended_departure_date=str(facts["intended_departure_date"]),
            intended_return_date=str(facts["intended_return_date"]),
            checklist_issued_at=issued_at,
            lines=lines,
        )

    @tool
    def record_rule_pin(
        self,
        subject_reference: str,
        rule_set_code: str,
        rule_version: int,
        content_sha256: str,
        effective_from: str,
        validity_window_start: str,
        validity_window_end: str,
        max_stay_days: int,
        reference_period_days: int,
        consular_fee_schedule: List[Dict[str, Union[str, int, float, None]]],
        requirement_lines: List[Dict[str, Union[str, int, float, bool, None, List[str]]]],
        resolved_as_of: str,
        effective_to: Optional[str] = None,
        lodging_window_earliest_days_before_departure: Optional[int] = None,
        lodging_window_latest_days_before_departure: Optional[int] = None,
    ) -> dict:
        """Pin one exact EntryRules rule version to a draft or an issued case.

        The subject is a DRF-BRS-... draft reference before the application reference is
        issued, or a VISA-BRS-... application reference afterwards. The version must cover
        the recorded itinerary: its validity window must contain the intended departure and
        return dates, its effective dates must cover resolved_as_of, the digest must be 64
        lowercase hex characters, line numbers must be unique and ascending, and every fee
        band must be in EUR. A new pin supersedes the prior current pin (recording
        superseded_by), clears the current comparison and standing readiness, and returns a
        ready_to_submit case to open. A prior pin already observed withdrawn upstream keeps
        pin_status upstream_withdrawn_observed and only gains the superseded_by pointer, so
        the withdrawn citation stays readable with its real reason while the new pin is the
        single current one.

        Args:
            subject_reference: DRF-BRS-YYYY-NNNN or VISA-BRS-YYYY-NNNN to pin against.
            rule_set_code: EntryRules rule set code copied verbatim.
            rule_version: EntryRules rule version number copied verbatim.
            content_sha256: The registry content digest, 64 lowercase hex characters.
            effective_from: YYYY-MM-DD the version takes effect in the registry.
            validity_window_start: YYYY-MM-DD of the earliest travel window governed.
            validity_window_end: YYYY-MM-DD of the latest travel window governed.
            max_stay_days: Maximum permitted stay days as published by EntryRules.
            reference_period_days: Reference period in days the maximum stay applies over.
            consular_fee_schedule: Fee bands, each with traveler_band, amount, currency EUR
                and source_reference; display only and never converted.
            requirement_lines: Ordered lines, each with line_no, requirement_code, label,
                category, obligation, condition_text, applies_to, accepted_evidence,
                thresholds, source_reference and notes.
            resolved_as_of: RFC 3339 instant the consultant resolved the version, not later
                than current_time.
            effective_to: YYYY-MM-DD the version stops being effective, or null.
            lodging_window_earliest_days_before_departure: Earliest permitted lodging start
                offset in days before departure, or null when the version sets no window.
            lodging_window_latest_days_before_departure: Latest permitted lodging start
                offset in days before departure, or null when unset.

        Returns:
            The stored pin with its pin_id, digest, requirement lines and pin_status current,
            plus supersedes_pin_id and the cleared current_comparison_version; pass the same
            subject_reference to compare_requirements next.
        """
        try:
            kind, subject = self._subject(subject_reference)
            if kind == "draft":
                if subject.status != "staged":
                    raise Refusal(
                        "draft_not_staged",
                        f"draft {subject.draft_reference} is {subject.status}; a rule pin needs a staged draft",
                        "subject_reference",
                    )
            else:
                if subject.case_state in ("closed", "withdrawn"):
                    raise Refusal(
                        "case_terminal",
                        f"{subject.application_reference} is {subject.case_state} and cannot be pinned",
                        "subject_reference",
                    )
                if subject.case_state == "submitted":
                    raise Refusal(
                        "case_submitted",
                        f"{subject.application_reference} is submitted; reopen_comparison before re-pinning",
                        "subject_reference",
                    )
            code = _require_text(rule_set_code, "rule_set_code")
            if isinstance(rule_version, bool) or not isinstance(rule_version, int) or rule_version < 1:
                raise Refusal("invalid_field", "rule_version must be an integer of at least 1", "rule_version")
            digest = _require_text(content_sha256, "content_sha256")
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise Refusal(
                    "invalid_digest",
                    "content_sha256 must be 64 lowercase hexadecimal characters",
                    "content_sha256",
                )
            eff_from = _parse_date(effective_from, "effective_from")
            eff_to = _parse_date(effective_to, "effective_to") if effective_to is not None else None
            if eff_to is not None and eff_to < eff_from:
                raise Refusal(
                    "invalid_field", "effective_to must not precede effective_from", "effective_to"
                )
            win_start = _parse_date(validity_window_start, "validity_window_start")
            win_end = _parse_date(validity_window_end, "validity_window_end")
            if win_end < win_start:
                raise Refusal(
                    "invalid_field",
                    "validity_window_end must not precede validity_window_start",
                    "validity_window_end",
                )
            departure = date.fromisoformat(subject.intended_departure_date)
            returns = date.fromisoformat(subject.intended_return_date)
            if win_start > departure:
                raise Refusal(
                    "pin_not_covering_itinerary",
                    f"validity_window_start {win_start.isoformat()} is after the intended departure date "
                    f"{departure.isoformat()}",
                    "validity_window_start",
                )
            if win_end < returns:
                raise Refusal(
                    "pin_not_covering_itinerary",
                    f"validity_window_end {win_end.isoformat()} is before the intended return date "
                    f"{returns.isoformat()}",
                    "validity_window_end",
                )
            resolved = _parse_instant(resolved_as_of, "resolved_as_of")
            now = self._now()
            if resolved > _parse_instant(now, "current_time"):
                raise Refusal(
                    "invalid_field",
                    "resolved_as_of must not be later than current_time",
                    "resolved_as_of",
                )
            resolved_date = date.fromisoformat(_london_local(resolved.isoformat())[:10])
            if eff_from > resolved_date:
                raise Refusal(
                    "pin_not_effective",
                    f"effective_from {eff_from.isoformat()} is after resolved_as_of {resolved_date.isoformat()}",
                    "effective_from",
                )
            if eff_to is not None and eff_to < resolved_date:
                raise Refusal(
                    "pin_not_effective",
                    f"effective_to {eff_to.isoformat()} is before resolved_as_of {resolved_date.isoformat()}",
                    "effective_to",
                )
            if isinstance(max_stay_days, bool) or not isinstance(max_stay_days, int) or max_stay_days < 1:
                raise Refusal("invalid_field", "max_stay_days must be a positive integer", "max_stay_days")
            if (
                isinstance(reference_period_days, bool)
                or not isinstance(reference_period_days, int)
                or reference_period_days < 1
            ):
                raise Refusal(
                    "invalid_field",
                    "reference_period_days must be a positive integer",
                    "reference_period_days",
                )
            for field_name, offset in (
                ("lodging_window_earliest_days_before_departure", lodging_window_earliest_days_before_departure),
                ("lodging_window_latest_days_before_departure", lodging_window_latest_days_before_departure),
            ):
                if offset is not None and (
                    isinstance(offset, bool) or not isinstance(offset, int) or offset < 0
                ):
                    raise Refusal(
                        "invalid_field", f"{field_name} must be a non-negative integer or null", field_name
                    )
            if not isinstance(consular_fee_schedule, list) or not consular_fee_schedule:
                raise Refusal(
                    "invalid_field",
                    "consular_fee_schedule must be a non-empty array of fee bands",
                    "consular_fee_schedule",
                )
            bands: List[FeeBand] = []
            for entry in consular_fee_schedule:
                if not isinstance(entry, dict):
                    raise Refusal(
                        "invalid_field",
                        "each consular fee band must be an object",
                        "consular_fee_schedule",
                    )
                band_code = entry.get("traveler_band")
                if band_code not in FEE_BANDS:
                    raise Refusal(
                        "invalid_field",
                        f"traveler_band must be one of {', '.join(FEE_BANDS)}",
                        "consular_fee_schedule",
                    )
                amount = entry.get("amount")
                if isinstance(amount, bool) or not isinstance(amount, (int, float)):
                    raise Refusal(
                        "invalid_field",
                        "each fee band amount must be a number",
                        "consular_fee_schedule",
                    )
                if not math.isfinite(float(amount)) or float(amount) < 0:
                    raise Refusal(
                        "invalid_field",
                        "each fee band amount must be a finite number of zero or more",
                        "consular_fee_schedule",
                    )
                currency = entry.get("currency", "EUR")
                if currency != "EUR":
                    raise Refusal(
                        "invalid_currency",
                        "consular fee bands are published in EUR; no conversion is applied",
                        "consular_fee_schedule",
                    )
                source = entry.get("source_reference", "")
                if not isinstance(source, str):
                    raise Refusal(
                        "invalid_field",
                        "fee band source_reference must be a string",
                        "consular_fee_schedule",
                    )
                bands.append(
                    FeeBand(
                        traveler_band=band_code,
                        amount=amount,
                        currency="EUR",
                        source_reference=source,
                    )
                )
            if not isinstance(requirement_lines, list) or not requirement_lines:
                raise Refusal(
                    "invalid_field",
                    "requirement_lines must be a non-empty array",
                    "requirement_lines",
                )
            parsed_lines: List[RequirementLine] = []
            previous = 0
            for entry in requirement_lines:
                if not isinstance(entry, dict):
                    raise Refusal(
                        "invalid_field", "each requirement line must be an object", "requirement_lines"
                    )
                try:
                    line = RequirementLine(**entry)
                except ValueError as exc:
                    raise Refusal(
                        "invalid_requirement_line",
                        f"requirement line is malformed: {exc}",
                        "requirement_lines",
                    )
                if line.line_no <= previous:
                    raise Refusal(
                        "invalid_requirement_line",
                        f"requirement line numbers must be unique and ascending; {line.line_no} follows {previous}",
                        "requirement_lines",
                    )
                previous = line.line_no
                if line.applies_to is not None:
                    for key, values in line.applies_to.items():
                        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
                            raise Refusal(
                                "invalid_requirement_line",
                                f"applies_to {key} must be an array of strings",
                                "requirement_lines",
                            )
                parsed_lines.append(line)
            pin_id = self._alloc_pin()
            supersedes: Optional[str] = None
            previous_pin = self._current_pin_for(kind, subject)
            if previous_pin is not None:
                supersedes = previous_pin.pin_id
                # A pin observed withdrawn upstream keeps its real terminal status readable so
                # the wrong citation still shows why it stopped governing; only the pointer to
                # the replacing pin is added. Exactly one pin remains current.
                if previous_pin.pin_status != "upstream_withdrawn_observed":
                    previous_pin.pin_status = "superseded_by_pin"
                previous_pin.superseded_by = pin_id
            pin = RulePin(
                pin_id=pin_id,
                draft_reference=subject.draft_reference if kind == "draft" else None,
                application_reference=None if kind == "draft" else subject.application_reference,
                rule_set_code=code,
                rule_version=rule_version,
                content_sha256=digest,
                effective_from=eff_from.isoformat(),
                effective_to=eff_to.isoformat() if eff_to else None,
                validity_window_start=win_start.isoformat(),
                validity_window_end=win_end.isoformat(),
                max_stay_days=max_stay_days,
                reference_period_days=reference_period_days,
                lodging_window_earliest_days_before_departure=lodging_window_earliest_days_before_departure,
                lodging_window_latest_days_before_departure=lodging_window_latest_days_before_departure,
                consular_fee_schedule=bands,
                requirement_lines=parsed_lines,
                resolved_as_of=resolved.isoformat(),
                pinned_at=now,
                pin_status="current",
                superseded_by=None,
            )
            self.config.rule_pins[pin_id] = pin
            if kind == "case":
                subject.current_rule_pin_id = pin_id
                subject.current_comparison_version = None
                if subject.case_state == "ready_to_submit":
                    subject.case_state = "open"
                self._reset_readiness(subject.application_reference, "new_comparison")
                subject.updated_at = now
            if previous_pin is not None:
                self._add_event(
                    subject.draft_reference if kind == "draft" else subject.application_reference,
                    "rule_pin_superseded",
                    changed_fields=["current_rule_pin_id"],
                    note=f"pin {previous_pin.pin_id} superseded by {pin_id}",
                    at=now,
                )
            self._add_event(
                subject.draft_reference if kind == "draft" else subject.application_reference,
                "rule_pinned",
                changed_fields=["current_rule_pin_id", "current_comparison_version"],
                note=f"{code} version {rule_version}",
                at=now,
            )
            view = self._pin_view(pin)
            view["supersedes_pin_id"] = supersedes
            view["current_comparison_version"] = (
                None if kind == "draft" else subject.current_comparison_version
            )
            return view
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def compare_requirements(self, subject_reference: str, note: Optional[str] = None) -> dict:
        """Compare the current pinned requirement lines with the recorded itinerary.

        Refuses when there is no current pin, when the pin was observed withdrawn upstream,
        when its validity window no longer covers the intended departure and return dates
        (a changed date needs a replacement pin first), or when the subject is discarded,
        closed, withdrawn or submitted. Applicability and the structured thresholds are
        evaluated; a line whose condition is prose-only becomes manual_review. On an issued
        case the run also issues the next requirement checklist version for DocumentVault.

        Args:
            subject_reference: DRF-BRS-YYYY-NNNN or VISA-BRS-YYYY-NNNN to compare.
            note: Optional consultant note stored on the comparison.

        Returns:
            The new comparison version with per-line applicability and itinerary findings,
            overall_outcome, blocking_line_nos, lodgement_standing, and for a case the
            issued checklist_version_issued and resulting case_state.
        """
        try:
            kind, subject = self._subject(subject_reference)
            if kind == "draft":
                if subject.status != "staged":
                    raise Refusal(
                        "draft_not_staged",
                        f"draft {subject.draft_reference} is {subject.status}; only a staged draft can be compared",
                        "subject_reference",
                    )
            else:
                if subject.case_state in ("closed", "withdrawn"):
                    raise Refusal(
                        "case_terminal",
                        f"{subject.application_reference} is {subject.case_state} and cannot be compared",
                        "subject_reference",
                    )
                if subject.case_state == "submitted":
                    raise Refusal(
                        "case_submitted",
                        f"{subject.application_reference} is submitted; reopen_comparison before comparing again",
                        "subject_reference",
                    )
            pin = self._current_pin_for(kind, subject)
            if pin is None:
                raise Refusal(
                    "no_current_pin",
                    f"no current rule pin exists for {subject_reference}; record_rule_pin first",
                    "subject_reference",
                )
            if pin.pin_status == "upstream_withdrawn_observed":
                raise Refusal(
                    "pin_withdrawn",
                    f"pin {pin.pin_id} was observed withdrawn upstream; record a replacement pin first",
                    "subject_reference",
                )
            departure = date.fromisoformat(subject.intended_departure_date)
            returns = date.fromisoformat(subject.intended_return_date)
            if not (
                date.fromisoformat(pin.validity_window_start) <= departure
                and date.fromisoformat(pin.validity_window_end) >= returns
            ):
                raise Refusal(
                    "pin_not_covering_itinerary",
                    f"the current pin's validity window {pin.validity_window_start} to "
                    f"{pin.validity_window_end} does not cover the itinerary "
                    f"{departure.isoformat()} to {returns.isoformat()}; record a rule pin for the new travel window first",
                    "subject_reference",
                )
            facts = self._facts(subject)
            lines, header, overall, blocking, standing, lodgement_code = self._evaluate(pin, facts)
            previous_versions = self._comparison_versions(subject_reference)
            next_version = (previous_versions[-1].comparison_version + 1) if previous_versions else 1
            supersedes = previous_versions[-1].comparison_version if previous_versions else None
            now = self._now()
            reopen_reason = subject.pending_reopen_reason_code if kind == "case" else None
            revision_no = subject.current_itinerary_revision if kind == "case" else 0
            comparison = RequirementComparison(
                draft_reference=subject.draft_reference if kind == "draft" else None,
                application_reference=None if kind == "draft" else subject.application_reference,
                comparison_version=next_version,
                supersedes_version=supersedes,
                rule_pin_id=pin.pin_id,
                rule_set_code=pin.rule_set_code,
                rule_version=pin.rule_version,
                content_sha256=pin.content_sha256,
                itinerary_revision=revision_no,
                intended_departure_date=subject.intended_departure_date,
                intended_return_date=subject.intended_return_date,
                stay_days=subject.stay_days,
                lines=lines,
                header_findings=header,
                overall_outcome=overall,
                blocking_line_nos=blocking,
                lodgement_standing=standing,
                lodgement_finding_code=lodgement_code,
                reopen_reason_code=reopen_reason,
                note=note,
                recorded_at=now,
            )
            self.config.comparisons[f"{subject_reference}#{next_version}"] = comparison
            checklist_version: Optional[int] = None
            checklist_view: Optional[Dict[str, object]] = None
            if kind == "case":
                subject.current_comparison_version = next_version
                subject.pending_reopen_reason_code = None
                if subject.case_state in ("action_required", "ready_to_submit"):
                    subject.case_state = "open"
                subject.updated_at = now
                self._reset_readiness(subject.application_reference, "new_comparison")
                existing = self._checklist_versions(subject.application_reference)
                checklist_version = (existing[-1].checklist_version + 1) if existing else 1
                checklist = self._build_checklist(
                    subject.application_reference,
                    checklist_version,
                    comparison,
                    pin,
                    {
                        "traveler_display_name": subject.traveler_display_name,
                        "nationality": subject.nationality,
                        "passport_type": subject.passport_type,
                        "travel_purpose": subject.travel_purpose,
                        "intended_departure_date": subject.intended_departure_date,
                        "intended_return_date": subject.intended_return_date,
                    },
                    now,
                )
                self.config.checklists[
                    f"{subject.application_reference}#{checklist_version}"
                ] = checklist
                subject.current_checklist_version = checklist_version
                checklist_view = self._checklist_view(checklist)
                self._add_event(
                    subject.application_reference,
                    "checklist_issued",
                    changed_fields=["current_checklist_version"],
                    note=f"checklist version {checklist_version} issued from comparison {next_version}",
                    at=now,
                )
            self._add_event(
                subject.draft_reference if kind == "draft" else subject.application_reference,
                "comparison_recorded",
                reason_code=reopen_reason,
                changed_fields=["current_comparison_version"],
                note=note,
                at=now,
            )
            return {
                "application_reference": comparison.application_reference,
                "draft_reference": comparison.draft_reference,
                "comparison_version": next_version,
                "supersedes_version": supersedes,
                "rule_pin_id": pin.pin_id,
                "rule_set_code": pin.rule_set_code,
                "rule_version": pin.rule_version,
                "content_sha256": pin.content_sha256,
                "itinerary_revision": revision_no,
                "intended_departure_date": subject.intended_departure_date,
                "intended_return_date": subject.intended_return_date,
                "stay_days": subject.stay_days,
                "lines": [line.model_dump() for line in lines],
                "header_findings": [item.model_dump() for item in header],
                "overall_outcome": overall,
                "blocking_line_nos": blocking,
                "lodgement_standing": standing,
                "lodgement_finding_code": lodgement_code,
                "reopen_reason_code": reopen_reason,
                "note": note,
                "checklist_version_issued": checklist_version,
                "checklist": checklist_view,
                "case_state": subject.case_state if kind == "case" else subject.status,
                "recorded_at": now,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def issue_application_reference(self, draft_reference: str) -> dict:
        """Promote a staged draft into the durable case and issue the application reference.

        Requires a staged draft carrying a current rule pin and a current comparison. The
        call is refused when the comparison's overall_outcome is action_required (the
        itinerary itself contradicts a pinned threshold and filing evidence cannot cure it)
        or when stay_days exceeds the pinned max_stay_days. On success it mints the next
        VISA-BRS-YYYY-NNNN, backfills the pins and comparisons recorded against the draft,
        creates itinerary revision 1, issues requirement checklist version 1 for
        DocumentVault and marks the draft promoted.

        Args:
            draft_reference: The staged DRF-BRS-YYYY-NNNN to promote.

        Returns:
            The new case with its application_reference, case_state open, cited rule version
            and digest, current comparison and checklist versions, and the full checklist
            (header plus lines in DocumentVault's accepted shape) for the clerk to adopt.
        """
        try:
            draft = self.config.drafts.get(_require_text(draft_reference, "draft_reference"))
            if draft is None:
                raise Refusal(
                    "draft_not_found", f"no draft exists for {draft_reference}", "draft_reference"
                )
            if draft.status != "staged":
                raise Refusal(
                    "draft_not_staged",
                    f"draft {draft.draft_reference} is {draft.status}; only a staged draft can be promoted",
                    "draft_reference",
                )
            pin = self._current_pin_for("draft", draft)
            if pin is None:
                raise Refusal(
                    "no_current_pin",
                    f"draft {draft.draft_reference} has no current rule pin; record_rule_pin first",
                    "draft_reference",
                )
            versions = self._comparison_versions(draft.draft_reference)
            if not versions:
                raise Refusal(
                    "no_current_comparison",
                    f"draft {draft.draft_reference} has no comparison; run compare_requirements first",
                    "draft_reference",
                )
            comparison = versions[-1]
            if comparison.overall_outcome == "action_required":
                blockers = comparison.blocking_line_nos
                header = [item.finding_code for item in comparison.header_findings]
                detail = ", ".join(str(code) for code in header) or (
                    "line " + ", ".join(str(no) for no in blockers) if blockers else "a pinned threshold"
                )
                raise Refusal(
                    "itinerary_finding_blocks_issue",
                    f"comparison {comparison.comparison_version} reports action_required ({detail}); "
                    f"correct the itinerary and re-compare before issuing",
                    "draft_reference",
                )
            if draft.stay_days > pin.max_stay_days:
                raise Refusal(
                    "stay_exceeds_max_days",
                    f"stay of {draft.stay_days} days exceeds the pinned maximum of {pin.max_stay_days} days "
                    f"in {pin.reference_period_days} days",
                    "draft_reference",
                )
            app_ref = self._alloc_case()
            now = self._now()
            case = ApplicationCase(
                application_reference=app_ref,
                draft_reference=draft.draft_reference,
                case_state="open",
                traveler_display_name=draft.traveler_display_name,
                nationality=draft.nationality,
                passport_type=draft.passport_type,
                passport_number=draft.passport_number,
                passport_issue_date=draft.passport_issue_date,
                passport_expiry_date=draft.passport_expiry_date,
                uk_residence_permit_type=draft.uk_residence_permit_type,
                uk_residence_permit_expiry=draft.uk_residence_permit_expiry,
                travel_purpose=draft.travel_purpose,
                current_itinerary_revision=1,
                intended_departure_date=draft.intended_departure_date,
                intended_return_date=draft.intended_return_date,
                stay_days=draft.stay_days,
                lodging_basis=draft.lodging_basis,
                lodging_start_date=draft.lodging_start_date,
                lodging_end_date=draft.lodging_end_date,
                insurance_coverage_eur=draft.insurance_coverage_eur,
                insurance_start_date=draft.insurance_start_date,
                insurance_end_date=draft.insurance_end_date,
                current_rule_pin_id=pin.pin_id,
                current_comparison_version=comparison.comparison_version,
                created_at=now,
                updated_at=now,
            )
            self.config.cases[app_ref] = case
            revision = ItineraryRevision(
                application_reference=app_ref,
                revision_no=1,
                supersedes_revision_no=None,
                traveler_display_name=draft.traveler_display_name,
                nationality=draft.nationality,
                passport_type=draft.passport_type,
                passport_number=draft.passport_number,
                passport_issue_date=draft.passport_issue_date,
                passport_expiry_date=draft.passport_expiry_date,
                uk_residence_permit_type=draft.uk_residence_permit_type,
                uk_residence_permit_expiry=draft.uk_residence_permit_expiry,
                travel_purpose=draft.travel_purpose,
                intended_departure_date=draft.intended_departure_date,
                intended_return_date=draft.intended_return_date,
                stay_days=draft.stay_days,
                lodging_basis=draft.lodging_basis,
                lodging_start_date=draft.lodging_start_date,
                lodging_end_date=draft.lodging_end_date,
                insurance_coverage_eur=draft.insurance_coverage_eur,
                insurance_start_date=draft.insurance_start_date,
                insurance_end_date=draft.insurance_end_date,
                reason_note="issued from draft",
                recorded_at=now,
            )
            self.config.itinerary_revisions[f"{app_ref}#1"] = revision
            for stored_pin in self._draft_pins(draft.draft_reference):
                if stored_pin.application_reference is None:
                    stored_pin.application_reference = app_ref
            for stored_comp in self._comparison_versions(draft.draft_reference):
                if stored_comp.application_reference is None:
                    stored_comp.application_reference = app_ref
            checklist = self._build_checklist(
                app_ref,
                1,
                comparison,
                pin,
                {
                    "traveler_display_name": draft.traveler_display_name,
                    "nationality": draft.nationality,
                    "passport_type": draft.passport_type,
                    "travel_purpose": draft.travel_purpose,
                    "intended_departure_date": draft.intended_departure_date,
                    "intended_return_date": draft.intended_return_date,
                },
                now,
            )
            self.config.checklists[f"{app_ref}#1"] = checklist
            case.current_checklist_version = 1
            draft.status = "promoted"
            draft.application_reference = app_ref
            draft.updated_at = now
            self._add_event(
                app_ref,
                "case_opened",
                changed_fields=["case_state", "application_reference"],
                note=f"promoted from {draft.draft_reference}",
                at=now,
            )
            self._add_event(
                app_ref,
                "checklist_issued",
                changed_fields=["current_checklist_version"],
                note="checklist version 1 issued from comparison " f"{comparison.comparison_version}",
                at=now,
            )
            return {
                "application_reference": app_ref,
                "draft_reference": draft.draft_reference,
                "case_state": case.case_state,
                "traveler_display_name": case.traveler_display_name,
                "destination_country": case.destination_country,
                "nationality": case.nationality,
                "passport_type": case.passport_type,
                "travel_purpose": case.travel_purpose,
                "intended_departure_date": case.intended_departure_date,
                "intended_return_date": case.intended_return_date,
                "stay_days": case.stay_days,
                "current_rule_pin_id": pin.pin_id,
                "rule_set_code": pin.rule_set_code,
                "rule_version": pin.rule_version,
                "content_sha256": pin.content_sha256,
                "current_comparison_version": case.current_comparison_version,
                "current_checklist_version": case.current_checklist_version,
                "readiness_standing": case.readiness_standing,
                "consulate_returned_reference": case.consulate_returned_reference,
                "checklist": self._checklist_view(checklist),
                "created_at": case.created_at,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def get_requirement_checklist(
        self, application_reference: str, checklist_version: Optional[int] = None
    ) -> dict:
        """Read one issued requirement checklist in DocumentVault's accepted field shape.

        Args:
            application_reference: VISA-BRS-YYYY-NNNN case reference.
            checklist_version: Version to read; omit for the case's current checklist version.

        Returns:
            The checklist header (application_reference, checklist_version,
            comparison_version, traveler, destination, nationality, passport type, purpose,
            rule set code, rule version, digest, travel dates, issued instant) and its
            ordered lines with applicability, for the clerk to adopt verbatim.
        """
        try:
            case = self._case(application_reference)
            version = checklist_version
            if version is None:
                version = case.current_checklist_version
            if version is None:
                raise Refusal(
                    "no_current_checklist",
                    f"{case.application_reference} has no issued checklist yet",
                    "checklist_version",
                )
            if isinstance(version, bool) or not isinstance(version, int):
                raise Refusal("invalid_field", "checklist_version must be an integer", "checklist_version")
            row = self._checklist(case.application_reference, version)
            if row is None:
                raise Refusal(
                    "checklist_version_not_found",
                    f"checklist version {version} was never issued for {case.application_reference}",
                    "checklist_version",
                )
            return self._checklist_view(row)
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def record_evidence_status(
        self,
        application_reference: str,
        checklist_version: int,
        lines: List[Dict[str, Union[str, int, List[str], None]]],
        note: Optional[str] = None,
    ) -> dict:
        """Mirror what DocumentVault reported for one checklist version of a case.

        The read must be for the case's current checklist version, and every line number
        must exist in that checklist. Each status label is mapped into TripCase's standing:
        accepted becomes evidence_accepted, a line the comparison found not_applicable
        becomes not_applicable, and every other label becomes evidence_outstanding. The
        read is immutable and does not decide readiness; assess_readiness must run again.

        Args:
            application_reference: VISA-BRS-YYYY-NNNN case the read belongs to.
            checklist_version: The checklist version DocumentVault was queried with; it must
                be the current version.
            lines: Per-line mirror, each an object with line_no, requirement_code,
                status_label (missing, received, accepted, rejected or expired) and
                evidence_reference as an array of DocumentVault evidence ids.
            note: Optional clerk note stored on the read.

        Returns:
            The stored read with its evidence_read_id, per-line mapped_standing, the accepted,
            outstanding and not_applicable counts, and read_at; cite the id when assessing
            readiness.
        """
        try:
            case = self._case(application_reference)
            if case.case_state in ("closed", "withdrawn"):
                raise Refusal(
                    "case_terminal",
                    f"{case.application_reference} is {case.case_state} and cannot take an evidence read",
                    "application_reference",
                )
            if isinstance(checklist_version, bool) or not isinstance(checklist_version, int):
                raise Refusal("invalid_field", "checklist_version must be an integer", "checklist_version")
            if case.current_checklist_version is None:
                raise Refusal(
                    "no_current_checklist",
                    f"{case.application_reference} has no issued checklist yet",
                    "checklist_version",
                )
            if checklist_version != case.current_checklist_version:
                raise Refusal(
                    "stale_checklist_version",
                    f"checklist version {checklist_version} is not the current version "
                    f"{case.current_checklist_version} for {case.application_reference}; a stale read "
                    f"cannot support a decision",
                    "checklist_version",
                )
            checklist = self._checklist(case.application_reference, checklist_version)
            if checklist is None:
                raise Refusal(
                    "checklist_version_not_found",
                    f"checklist version {checklist_version} was never issued for {case.application_reference}",
                    "checklist_version",
                )
            if not isinstance(lines, list) or not lines:
                raise Refusal(
                    "invalid_field", "lines must be a non-empty array of per-line readings", "lines"
                )
            applicability = {line.line_no: line.applicability for line in checklist.lines}
            codes = {line.line_no: line.requirement_code for line in checklist.lines}
            seen: List[int] = []
            parsed: List[EvidenceLine] = []
            counts = EvidenceCounts()
            for entry in lines:
                if not isinstance(entry, dict):
                    raise Refusal("invalid_field", "each line reading must be an object", "lines")
                raw_no = entry.get("line_no")
                if isinstance(raw_no, bool) or not isinstance(raw_no, int):
                    raise Refusal("invalid_field", "each line reading needs an integer line_no", "lines")
                if raw_no not in codes:
                    raise Refusal(
                        "unknown_line_no",
                        f"line {raw_no} is not part of checklist version {checklist_version}",
                        "lines",
                    )
                if raw_no in seen:
                    raise Refusal(
                        "invalid_field",
                        f"line {raw_no} appears more than once in the read",
                        "lines",
                    )
                seen.append(raw_no)
                label = _closed(entry.get("status_label"), "status_label", EVIDENCE_STATUS_LABELS)
                refs = entry.get("evidence_reference")
                if refs is None:
                    refs = []
                if not isinstance(refs, list) or not all(isinstance(item, str) for item in refs):
                    raise Refusal(
                        "invalid_field",
                        f"line {raw_no} evidence_reference must be an array of strings",
                        "lines",
                    )
                requirement_code = entry.get("requirement_code", codes[raw_no])
                if not isinstance(requirement_code, str) or not requirement_code.strip():
                    raise Refusal(
                        "invalid_field",
                        f"line {raw_no} requirement_code must be a non-blank string",
                        "lines",
                    )
                if applicability.get(raw_no) == "not_applicable":
                    standing = "not_applicable"
                    counts.not_applicable += 1
                elif label == "accepted":
                    standing = "evidence_accepted"
                    counts.accepted += 1
                else:
                    standing = "evidence_outstanding"
                    counts.outstanding += 1
                parsed.append(
                    EvidenceLine(
                        line_no=raw_no,
                        requirement_code=requirement_code,
                        status_label=label,
                        mapped_standing=standing,
                        evidence_reference=list(refs),
                    )
                )
            parsed.sort(key=lambda line: line.line_no)
            read_id = self._alloc_evr()
            now = self._now()
            read = EvidenceStatusRead(
                evidence_read_id=read_id,
                application_reference=case.application_reference,
                checklist_version=checklist_version,
                read_at=now,
                lines=parsed,
                counts=counts,
                note=note,
            )
            self.config.evidence_reads[read_id] = read
            self._add_event(
                case.application_reference,
                "evidence_status_recorded",
                changed_fields=["latest_evidence_read"],
                note=note,
                at=now,
            )
            return {
                "evidence_read_id": read_id,
                "application_reference": case.application_reference,
                "checklist_version": checklist_version,
                "read_at": now,
                "read_at_local": _london_local(now),
                "lines": [line.model_dump() for line in parsed],
                "counts": counts.model_dump(),
                "note": note,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def assess_readiness(self, application_reference: str, note: Optional[str] = None) -> dict:
        """Record the versioned readiness decision for one issued case.

        The decision rests on the current comparison, the current checklist version and the
        latest evidence read for that version. It is ready_to_submit only when no comparison
        line carries action_required, no line needs manual review, no case-level finding
        blocks it, and every applicable line maps to evidence_accepted in that read.
        Otherwise the call succeeds with readiness not_ready and enumerates what is missing.

        Args:
            application_reference: VISA-BRS-YYYY-NNNN case to decide.
            note: Optional consultant note stored on the decision.

        Returns:
            The new decision version with readiness, the comparison and checklist versions and
            evidence_read_id it rests on, outstanding_lines, blocking_findings, the resulting
            case_state, and decided_at in UTC and Europe/London local time.
        """
        try:
            case = self._case(application_reference)
            if case.case_state in ("closed", "withdrawn"):
                raise Refusal(
                    "case_terminal",
                    f"{case.application_reference} is {case.case_state} and cannot take a readiness decision",
                    "application_reference",
                )
            if case.case_state == "submitted":
                raise Refusal(
                    "case_submitted",
                    f"{case.application_reference} is submitted; reopen_comparison before deciding readiness again",
                    "application_reference",
                )
            if case.current_comparison_version is None:
                raise Refusal(
                    "no_current_comparison",
                    f"{case.application_reference} has no current comparison; run compare_requirements first",
                    "application_reference",
                )
            if case.current_checklist_version is None:
                raise Refusal(
                    "no_current_checklist",
                    f"{case.application_reference} has no current checklist version",
                    "application_reference",
                )
            comparison = self._comparison(case.application_reference, case.current_comparison_version)
            checklist = self._checklist(case.application_reference, case.current_checklist_version)
            if comparison is None or checklist is None:
                raise Refusal(
                    "no_current_comparison",
                    f"{case.application_reference} is missing its current comparison or checklist record",
                    "application_reference",
                )
            read = self._latest_evidence_read(case.application_reference, case.current_checklist_version)
            if read is None:
                raise Refusal(
                    "no_evidence_read",
                    f"no evidence status read exists for checklist version "
                    f"{case.current_checklist_version} of {case.application_reference}; record the "
                    f"DocumentVault read first",
                    "application_reference",
                )
            standing_by_line = {line.line_no: line for line in read.lines}
            outstanding: List[OutstandingLine] = []
            blocking: List[BlockingFinding] = []
            for item in comparison.header_findings:
                blocking.append(
                    BlockingFinding(
                        line_no=None,
                        requirement_code=None,
                        finding_code=item.finding_code,
                        finding_note=item.finding_note,
                    )
                )
            for line in comparison.lines:
                if line.itinerary_finding == "action_required":
                    blocking.append(
                        BlockingFinding(
                            line_no=line.line_no,
                            requirement_code=line.requirement_code,
                            finding_code=line.finding_code,
                            finding_note=line.finding_note,
                        )
                    )
                    continue
                if line.itinerary_finding == "satisfied_by_itinerary" and not line.evidence_required:
                    continue
                if line.applicability == "not_applicable":
                    continue
                if line.applicability == "manual_review":
                    outstanding.append(
                        OutstandingLine(
                            line_no=line.line_no,
                            requirement_code=line.requirement_code,
                            reason="manual_review",
                        )
                    )
                    continue
                seen = standing_by_line.get(line.line_no)
                if seen is None:
                    outstanding.append(
                        OutstandingLine(
                            line_no=line.line_no,
                            requirement_code=line.requirement_code,
                            reason="evidence_not_yet_received",
                        )
                    )
                    continue
                if seen.mapped_standing == "evidence_accepted":
                    continue
                reason = {
                    "missing": "evidence_missing",
                    "rejected": "evidence_rejected",
                    "expired": "evidence_expired",
                    "received": "evidence_not_yet_received",
                }.get(seen.status_label, "evidence_missing")
                outstanding.append(
                    OutstandingLine(
                        line_no=line.line_no,
                        requirement_code=line.requirement_code,
                        reason=reason,
                    )
                )
            ready = not outstanding and not blocking
            readiness = "ready_to_submit" if ready else "not_ready"
            previous = self._decisions(case.application_reference)
            version = (previous[-1].decision_version + 1) if previous else 1
            if previous:
                previous[-1].superseded_by = version
            now = self._now()
            decision = ReadinessDecision(
                decision_version=version,
                application_reference=case.application_reference,
                readiness=readiness,
                comparison_version=case.current_comparison_version,
                checklist_version=case.current_checklist_version,
                evidence_read_id=read.evidence_read_id,
                outstanding_lines=outstanding,
                blocking_findings=blocking,
                decided_at=now,
                note=note,
                superseded_by=None,
                reset_reason=None,
            )
            self.config.readiness_decisions[f"{case.application_reference}#{version}"] = decision
            case.readiness_standing = readiness
            if ready:
                case.case_state = "ready_to_submit"
                case.outstanding_action = None
            else:
                case.case_state = "open"
            case.updated_at = now
            self._add_event(
                case.application_reference,
                "readiness_decided",
                changed_fields=["readiness_standing", "case_state"],
                note=note,
                at=now,
            )
            return {
                "application_reference": case.application_reference,
                "decision_version": version,
                "readiness": readiness,
                "comparison_version": decision.comparison_version,
                "checklist_version": decision.checklist_version,
                "evidence_read_id": decision.evidence_read_id,
                "outstanding_lines": [item.model_dump() for item in outstanding],
                "blocking_findings": [item.model_dump() for item in blocking],
                "decided_at": now,
                "decided_at_local": _london_local(now),
                "case_state": case.case_state,
                "note": note,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def revise_itinerary(
        self,
        application_reference: str,
        traveler_display_name: str,
        nationality: str,
        passport_type: str,
        passport_issue_date: str,
        passport_expiry_date: str,
        uk_residence_permit_type: str,
        uk_residence_permit_expiry: str,
        travel_purpose: str,
        intended_departure_date: str,
        intended_return_date: str,
        lodging_basis: str,
        passport_number: Optional[str] = None,
        lodging_start_date: Optional[str] = None,
        lodging_end_date: Optional[str] = None,
        insurance_coverage_eur: Optional[float] = None,
        insurance_start_date: Optional[str] = None,
        insurance_end_date: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Record a corrected or changed itinerary on an issued case as a new revision.

        The whole itinerary is replaced rather than patched, and the previous revision is
        superseded, not edited. The call clears the current comparison version and the
        standing readiness decision (reset_reason itinerary_revised) and moves the case to
        action_required, so the consultant must re-pin and re-compare for the new facts. The
        retained pin stays readable but is only re-usable if its validity window still covers
        the new dates; otherwise record_rule_pin is required first.

        Args:
            application_reference: VISA-BRS-YYYY-NNNN case to revise.
            traveler_display_name: Traveler name in the new revision.
            nationality: Nationality from the catalogue.
            passport_type: Passport type from the catalogue.
            passport_issue_date: YYYY-MM-DD issue date in the new revision.
            passport_expiry_date: YYYY-MM-DD expiry, after the new departure date.
            uk_residence_permit_type: Permit type in the new revision.
            uk_residence_permit_expiry: YYYY-MM-DD permit expiry.
            travel_purpose: Short-stay purpose from the catalogue.
            intended_departure_date: New YYYY-MM-DD departure.
            intended_return_date: New YYYY-MM-DD return, after departure.
            lodging_basis: Lodging basis from the catalogue.
            passport_number: Passport number, may be omitted.
            lodging_start_date: YYYY-MM-DD lodging start, may be omitted.
            lodging_end_date: YYYY-MM-DD lodging end, may be omitted.
            insurance_coverage_eur: Stated coverage in EUR, may be omitted.
            insurance_start_date: YYYY-MM-DD insurance start, may be omitted.
            insurance_end_date: YYYY-MM-DD insurance end, may be omitted.
            reason_note: Why the revision was recorded, echoed in the event trail.

        Returns:
            The new revision number, the superseded revision, the revised dates and stay_days,
            the cleared comparison version and readiness, the resulting action_required state
            and the outstanding action needed before readiness can be assessed again.
        """
        try:
            case = self._case(application_reference)
            if case.case_state in ("closed", "withdrawn"):
                raise Refusal(
                    "case_terminal",
                    f"{case.application_reference} is {case.case_state} and cannot be revised",
                    "application_reference",
                )
            fields = _clean_itinerary(
                traveler_display_name,
                nationality,
                passport_type,
                passport_number,
                passport_issue_date,
                passport_expiry_date,
                uk_residence_permit_type,
                uk_residence_permit_expiry,
                travel_purpose,
                intended_departure_date,
                intended_return_date,
                lodging_basis,
                lodging_start_date,
                lodging_end_date,
                insurance_coverage_eur,
                insurance_start_date,
                insurance_end_date,
            )
            note = None
            if reason_note is not None:
                note = _require_text(reason_note, "reason_note")
            previous_no = case.current_itinerary_revision
            revision_no = previous_no + 1
            now = self._now()
            for key, value in fields.items():
                if key == "validation_findings":
                    continue
                setattr(case, key, value)
            case.current_itinerary_revision = revision_no
            case.current_comparison_version = None
            case.updated_at = now
            self._reset_readiness(case.application_reference, "itinerary_revised")
            case.case_state = "action_required"
            case.outstanding_action = (
                f"itinerary revised to depart {case.intended_departure_date}; record a rule pin "
                f"covering {case.intended_departure_date} to {case.intended_return_date} and "
                f"re-compare before readiness can be assessed"
            )
            revision = ItineraryRevision(
                application_reference=case.application_reference,
                revision_no=revision_no,
                supersedes_revision_no=previous_no,
                traveler_display_name=case.traveler_display_name,
                nationality=case.nationality,
                passport_type=case.passport_type,
                passport_number=case.passport_number,
                passport_issue_date=case.passport_issue_date,
                passport_expiry_date=case.passport_expiry_date,
                uk_residence_permit_type=case.uk_residence_permit_type,
                uk_residence_permit_expiry=case.uk_residence_permit_expiry,
                travel_purpose=case.travel_purpose,
                intended_departure_date=case.intended_departure_date,
                intended_return_date=case.intended_return_date,
                stay_days=case.stay_days,
                lodging_basis=case.lodging_basis,
                lodging_start_date=case.lodging_start_date,
                lodging_end_date=case.lodging_end_date,
                insurance_coverage_eur=case.insurance_coverage_eur,
                insurance_start_date=case.insurance_start_date,
                insurance_end_date=case.insurance_end_date,
                reason_note=note,
                recorded_at=now,
            )
            self.config.itinerary_revisions[
                f"{case.application_reference}#{revision_no}"
            ] = revision
            self._add_event(
                case.application_reference,
                "itinerary_revised",
                changed_fields=["intended_departure_date", "intended_return_date", "case_state"],
                note=note,
                at=now,
            )
            return {
                "application_reference": case.application_reference,
                "revision_no": revision_no,
                "supersedes_revision_no": previous_no,
                "intended_departure_date": case.intended_departure_date,
                "intended_return_date": case.intended_return_date,
                "stay_days": case.stay_days,
                "current_comparison_version": case.current_comparison_version,
                "current_checklist_version": case.current_checklist_version,
                "readiness_standing": case.readiness_standing,
                "case_state": case.case_state,
                "outstanding_action": case.outstanding_action,
                "validation_findings": list(fields["validation_findings"]),
                "recorded_at": now,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def record_submission_status(
        self,
        application_reference: str,
        consulate_returned_reference: str,
        submitted_at: str,
        consulate_status_label_raw: str,
        appointment_at: Optional[str] = None,
        outstanding_action: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record the submission outcome SubmissionDesk reported against a ready case.

        The case must currently stand at ready_to_submit; the returned consulate reference is
        transcribed, never minted, must be non-blank and must differ from the application
        reference. The consulate's public label is mapped into the office vocabulary:
        submitted_accepted to accepted, further_documents_requested and
        departure_date_changed unchanged, and anything else to other with the raw label kept.
        An accepted outcome shows the case submitted; a further-documents or changed-departure
        outcome succeeds but moves the case to action_required with a required outstanding
        action, so it stops showing a completed submission.

        Args:
            application_reference: VISA-BRS-YYYY-NNNN case the submission belongs to.
            consulate_returned_reference: Reference the consulate returned, non-blank and
                different from the application reference.
            submitted_at: RFC 3339 instant of submission, not later than current_time.
            consulate_status_label_raw: Public status label read from SubmissionDesk.
            appointment_at: RFC 3339 instant of the consulate appointment, may be omitted.
            outstanding_action: What the consulate requires next; required and non-blank for
                further_documents_requested and departure_date_changed.
            note: Optional officer note stored on the record.

        Returns:
            The stored submission record with its submission_record_id, the returned reference,
            submitted and appointment instants in UTC and Europe/London local time, the mapped
            consulate_status, the resulting case_state and any superseded record id.
        """
        try:
            case = self._case(application_reference)
            if case.case_state in ("closed", "withdrawn"):
                raise Refusal(
                    "case_terminal",
                    f"{case.application_reference} is {case.case_state} and cannot take a submission",
                    "application_reference",
                )
            if case.case_state != "ready_to_submit" or case.readiness_standing != "ready_to_submit":
                raise Refusal(
                    "case_not_ready",
                    f"{case.application_reference} has no standing ready_to_submit decision; "
                    f"assess readiness before recording a submission",
                    "application_reference",
                )
            latest = self._latest_decision(case.application_reference)
            if (
                latest is None
                or latest.readiness != "ready_to_submit"
                or latest.reset_reason is not None
                or latest.checklist_version != case.current_checklist_version
            ):
                raise Refusal(
                    "case_not_ready",
                    f"{case.application_reference} has no standing ready_to_submit decision on checklist "
                    f"version {case.current_checklist_version}; assess readiness again",
                    "application_reference",
                )
            returned = _require_text(consulate_returned_reference, "consulate_returned_reference")
            if returned == case.application_reference:
                raise Refusal(
                    "reference_collision",
                    "consulate_returned_reference must differ from the application_reference; "
                    "they are separate identifiers",
                    "consulate_returned_reference",
                )
            raw_label = _require_text(consulate_status_label_raw, "consulate_status_label_raw")
            submitted = _parse_instant(submitted_at, "submitted_at")
            now = self._now()
            if submitted > _parse_instant(now, "current_time"):
                raise Refusal(
                    "invalid_field",
                    "submitted_at must not be later than current_time",
                    "submitted_at",
                )
            appointment: Optional[datetime] = None
            if appointment_at is not None:
                appointment = _parse_instant(appointment_at, "appointment_at")
                if appointment > _parse_instant(now, "current_time"):
                    raise Refusal(
                        "invalid_field",
                        "appointment_at must not be later than current_time",
                        "appointment_at",
                    )
            mapped = CONSULATE_STATUS_MAP.get(raw_label, "other")
            action: Optional[str] = None
            if outstanding_action is not None:
                action = _require_text(outstanding_action, "outstanding_action")
            if mapped in ("further_documents_requested", "departure_date_changed") and action is None:
                raise Refusal(
                    "invalid_field",
                    f"outstanding_action is required for a {raw_label} outcome so the case cannot "
                    f"show a completed submission",
                    "outstanding_action",
                )
            previous = self._latest_submission(case.application_reference)
            record_id = self._alloc_sub()
            record = SubmissionStatusRecord(
                submission_record_id=record_id,
                application_reference=case.application_reference,
                consulate_returned_reference=returned,
                submitted_at=submitted.isoformat(),
                appointment_at=appointment.isoformat() if appointment else None,
                consulate_status_label_raw=raw_label,
                consulate_status=mapped,
                outstanding_action=None if mapped == "accepted" else action,
                supersedes_record_id=previous.submission_record_id if previous else None,
                note=note,
                recorded_at=now,
            )
            self.config.submission_records[record_id] = record
            case.consulate_returned_reference = returned
            case.current_submission_status = mapped
            if mapped == "accepted":
                case.case_state = "submitted"
                case.outstanding_action = None
            elif mapped in ("further_documents_requested", "departure_date_changed"):
                case.case_state = "action_required"
                case.outstanding_action = action
            else:
                case.outstanding_action = action
            case.updated_at = now
            self._add_event(
                case.application_reference,
                "submission_recorded",
                reason_code=mapped,
                changed_fields=["case_state", "consulate_returned_reference", "current_submission_status"],
                note=note,
                at=now,
            )
            return {
                "submission_record_id": record_id,
                "application_reference": case.application_reference,
                "consulate_returned_reference": returned,
                "submitted_at": record.submitted_at,
                "submitted_at_local": _london_local(record.submitted_at),
                "appointment_at": record.appointment_at,
                "appointment_at_local": _london_local(record.appointment_at) if record.appointment_at else None,
                "consulate_status_label_raw": raw_label,
                "consulate_status": mapped,
                "outstanding_action": record.outstanding_action,
                "case_state": case.case_state,
                "supersedes_record_id": record.supersedes_record_id,
                "note": note,
                "recorded_at": now,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def reopen_comparison(
        self, application_reference: str, reason_code: str, note: Optional[str] = None
    ) -> dict:
        """Return a ready or submitted case to comparison-pending with a coded reason.

        Use this when the consulate asks for further documents, changes the departure date, or
        EntryRules changes or withdraws the pinned version. The case's comparison version and
        standing readiness are cleared and the case moves to open with the reason pending, so
        the next compare_requirements records it and issues the next checklist version that
        DocumentVault adopts.

        Args:
            application_reference: VISA-BRS-YYYY-NNNN case to reopen.
            reason_code: One of further_documents_requested, departure_date_changed,
                upstream_rule_version_changed, upstream_rule_version_withdrawn.
            note: Optional note explaining the reopen, shown in the event trail.

        Returns:
            The reopened case with case_state open, its pending_reopen_reason_code, cleared
            comparison version and readiness, the retained consulate returned reference and the
            outstanding action naming what must be done next.
        """
        try:
            case = self._case(application_reference)
            if case.case_state in ("closed", "withdrawn"):
                raise Refusal(
                    "case_terminal",
                    f"{case.application_reference} is {case.case_state} and cannot be reopened",
                    "application_reference",
                )
            if case.case_state == "open":
                raise Refusal(
                    "invalid_state_transition",
                    f"{case.application_reference} is open; run compare_requirements rather than reopening",
                    "application_reference",
                )
            reason = _closed(reason_code, "reason_code", REOPEN_REASON_CODES)
            actions = {
                "further_documents_requested": "consulate requested further documents; re-compare, "
                "record a fresh evidence read and re-assess readiness",
                "departure_date_changed": "departure date changed; revise the itinerary, re-pin the "
                "rule version for the new dates and re-compare",
                "upstream_rule_version_changed": "the cited rule version changed upstream; pin the "
                "replacement version and re-compare",
                "upstream_rule_version_withdrawn": "the cited rule version was withdrawn upstream; "
                "pin the replacement version and re-compare",
            }
            now = self._now()
            case.current_comparison_version = None
            case.pending_reopen_reason_code = reason
            case.case_state = "open"
            case.outstanding_action = actions[reason]
            case.updated_at = now
            self._reset_readiness(case.application_reference, "reopen")
            self._add_event(
                case.application_reference,
                "comparison_reopened",
                reason_code=reason,
                changed_fields=["current_comparison_version", "readiness_standing", "case_state"],
                note=note,
                at=now,
            )
            return {
                "application_reference": case.application_reference,
                "case_state": case.case_state,
                "pending_reopen_reason_code": case.pending_reopen_reason_code,
                "current_comparison_version": case.current_comparison_version,
                "current_checklist_version": case.current_checklist_version,
                "readiness_standing": case.readiness_standing,
                "consulate_returned_reference": case.consulate_returned_reference,
                "outstanding_action": case.outstanding_action,
                "reopened_at": now,
                "note": note,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def mark_rule_pin_withdrawn(
        self,
        application_reference: str,
        replacement_rule_set_code: Optional[str] = None,
        replacement_rule_version: Optional[int] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record that EntryRules withdrew or replaced the rule version a case cited.

        The cited pin keeps its lines and stays readable, but its pin_status becomes
        upstream_withdrawn_observed. The case's comparison version and standing readiness are
        cleared and the case moves to action_required, so a replacement version must be pinned
        before the case can be judged again.

        Args:
            application_reference: VISA-BRS-YYYY-NNNN case whose current pin is affected.
            replacement_rule_set_code: Rule set code of the replacement version, if known.
            replacement_rule_version: Version number of the replacement version, if known.
            note: Optional note on how the withdrawal was observed.

        Returns:
            The affected pin with pin_status upstream_withdrawn_observed, the suggested
            replacement version, the resulting action_required case_state and the outstanding
            action to perform next.
        """
        try:
            case = self._case(application_reference)
            if case.case_state in ("closed", "withdrawn"):
                raise Refusal(
                    "case_terminal",
                    f"{case.application_reference} is {case.case_state} and cannot record a withdrawn pin",
                    "application_reference",
                )
            pin = self._current_pin_for("case", case)
            if pin is None:
                raise Refusal(
                    "no_current_pin",
                    f"{case.application_reference} has no current rule pin",
                    "application_reference",
                )
            if pin.pin_status == "upstream_withdrawn_observed":
                raise Refusal(
                    "pin_already_withdrawn",
                    f"pin {pin.pin_id} is already marked upstream_withdrawn_observed",
                    "application_reference",
                )
            replacement_code: Optional[str] = None
            if replacement_rule_set_code is not None:
                replacement_code = _require_text(replacement_rule_set_code, "replacement_rule_set_code")
            replacement_version: Optional[int] = None
            if replacement_rule_version is not None:
                if (
                    isinstance(replacement_rule_version, bool)
                    or not isinstance(replacement_rule_version, int)
                    or replacement_rule_version < 1
                ):
                    raise Refusal(
                        "invalid_field",
                        "replacement_rule_version must be an integer of at least 1",
                        "replacement_rule_version",
                    )
                replacement_version = replacement_rule_version
            now = self._now()
            pin.pin_status = "upstream_withdrawn_observed"
            case.current_comparison_version = None
            case.case_state = "action_required"
            case.outstanding_action = (
                f"cited rule version {pin.rule_version} was withdrawn upstream; record a rule pin for "
                f"the replacement version and re-compare"
            )
            case.updated_at = now
            self._reset_readiness(case.application_reference, "new_comparison")
            detail = ""
            if replacement_code is not None:
                detail = f" replacement {replacement_code}"
                if replacement_version is not None:
                    detail += f" version {replacement_version}"
            self._add_event(
                case.application_reference,
                "rule_pin_withdrawn_observed",
                reason_code="upstream_rule_version_withdrawn",
                changed_fields=["current_rule_pin_id", "current_comparison_version", "case_state"],
                note=(note or "") + detail,
                at=now,
            )
            return {
                "application_reference": case.application_reference,
                "pin_id": pin.pin_id,
                "pin_status": pin.pin_status,
                "rule_set_code": pin.rule_set_code,
                "rule_version": pin.rule_version,
                "content_sha256": pin.content_sha256,
                "replacement_rule_set_code": replacement_code,
                "replacement_rule_version": replacement_version,
                "case_state": case.case_state,
                "current_comparison_version": case.current_comparison_version,
                "readiness_standing": case.readiness_standing,
                "outstanding_action": case.outstanding_action,
                "recorded_at": now,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def close_case(self, application_reference: str, reason_code: str, note: Optional[str] = None) -> dict:
        """Close a case with a coded terminal outcome, keeping all history readable.

        Args:
            application_reference: VISA-BRS-YYYY-NNNN case to close.
            reason_code: One of decided, refused, abandoned_by_traveler, other.
            note: Optional note stored on the closure event.

        Returns:
            The closed case with case_state closed, its closure_reason_code and closed_at, the
            retained consulate returned reference and current checklist version. Every pin,
            comparison, checklist, evidence read and submission record stays readable.
        """
        try:
            case = self._case(application_reference)
            if case.case_state in ("closed", "withdrawn"):
                raise Refusal(
                    "case_terminal",
                    f"{case.application_reference} is already {case.case_state}",
                    "application_reference",
                )
            reason = _closed(reason_code, "reason_code", CLOSE_REASON_CODES)
            now = self._now()
            case.case_state = "closed"
            case.closure_reason_code = reason
            case.closed_at = now
            case.outstanding_action = None
            case.updated_at = now
            self._reset_readiness(case.application_reference, "closed")
            self._add_event(
                case.application_reference,
                "case_closed",
                reason_code=reason,
                changed_fields=["case_state", "closure_reason_code", "closed_at"],
                note=note,
                at=now,
            )
            return {
                "application_reference": case.application_reference,
                "case_state": case.case_state,
                "closure_reason_code": case.closure_reason_code,
                "closed_at": now,
                "closed_at_local": _london_local(now),
                "consulate_returned_reference": case.consulate_returned_reference,
                "current_checklist_version": case.current_checklist_version,
                "readiness_standing": case.readiness_standing,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def withdraw_case(self, application_reference: str, reason_code: str, note: Optional[str] = None) -> dict:
        """Abandon a case that has no submission record, with a coded reason.

        Refused once any submission record exists on the case: that path is reopen_comparison
        then close_case. The application reference stays attached to the withdrawn case and is
        never re-issued.

        Args:
            application_reference: VISA-BRS-YYYY-NNNN case to withdraw.
            reason_code: One of traveler_cancelled, duplicate_case, incorrect_traveler, other.
            note: Optional note stored on the withdrawal event.

        Returns:
            The withdrawn case with case_state withdrawn, its withdraw_reason_code and
            withdrawn_at, the retained checklist version and a null consulate returned
            reference; pins, comparisons and checklists stay readable.
        """
        try:
            case = self._case(application_reference)
            if case.case_state in ("closed", "withdrawn"):
                raise Refusal(
                    "case_terminal",
                    f"{case.application_reference} is already {case.case_state}",
                    "application_reference",
                )
            existing = self._latest_submission(case.application_reference)
            if existing is not None:
                raise Refusal(
                    "case_has_submission",
                    f"{case.application_reference} carries submission record "
                    f"{existing.submission_record_id}; reopen the comparison and close the case instead "
                    f"of withdrawing",
                    "application_reference",
                )
            reason = _closed(reason_code, "reason_code", WITHDRAW_REASON_CODES)
            now = self._now()
            case.case_state = "withdrawn"
            case.withdraw_reason_code = reason
            case.withdrawn_at = now
            case.outstanding_action = None
            case.updated_at = now
            self._reset_readiness(case.application_reference, "withdrawn")
            self._add_event(
                case.application_reference,
                "case_withdrawn",
                reason_code=reason,
                changed_fields=["case_state", "withdraw_reason_code", "withdrawn_at"],
                note=note,
                at=now,
            )
            return {
                "application_reference": case.application_reference,
                "case_state": case.case_state,
                "withdraw_reason_code": case.withdraw_reason_code,
                "withdrawn_at": now,
                "withdrawn_at_local": _london_local(now),
                "current_checklist_version": case.current_checklist_version,
                "readiness_standing": case.readiness_standing,
                "consulate_returned_reference": case.consulate_returned_reference,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    # ==================================================================
    # Discovery
    # ==================================================================
    @tool
    def get_reference_catalogue(self) -> dict:
        """Return every closed value set TripCase validates against.

        Returns:
            The travel purposes, passport types, nationalities, lodging bases, case and
            draft states, applicability and finding vocabularies, readiness and reason
            codes, consulate status map, evidence labels, reference formats, date formats,
            pagination limits and currency facts. Requirement categories and codes are not
            listed: they arrive with the pinned EntryRules rule lines.
        """
        return copy.deepcopy(REFERENCE_CATALOGUE)

    @tool
    def create_case_draft(
        self,
        traveler_display_name: str,
        nationality: str,
        passport_type: str,
        passport_issue_date: str,
        passport_expiry_date: str,
        uk_residence_permit_type: str,
        uk_residence_permit_expiry: str,
        travel_purpose: str,
        intended_departure_date: str,
        intended_return_date: str,
        lodging_basis: str,
        passport_number: Optional[str] = None,
        lodging_start_date: Optional[str] = None,
        lodging_end_date: Optional[str] = None,
        insurance_coverage_eur: Optional[float] = None,
        insurance_start_date: Optional[str] = None,
        insurance_end_date: Optional[str] = None,
    ) -> dict:
        """Stage a traveler's Portugal short-stay itinerary under a new draft reference.

        Validates the closed sets (nationality, passport type, purpose, lodging basis) and
        the face-level dates: return after departure, passport expiry after departure,
        lodging and insurance end not before their start. Destination is fixed to PT and
        residence to GB. Nothing is stored when the call is refused.

        Args:
            traveler_display_name: Name to appear on the checklist and case.
            nationality: ISO 3166-1 alpha-2 nationality from the catalogue.
            passport_type: One of ordinary, official, diplomatic, service,
                emergency_travel_document.
            passport_issue_date: YYYY-MM-DD issue date; drives the passport-age threshold.
            passport_expiry_date: YYYY-MM-DD expiry, after the intended departure.
            uk_residence_permit_type: UK residence-permit type held.
            uk_residence_permit_expiry: YYYY-MM-DD permit expiry.
            travel_purpose: Short-stay purpose from the catalogue.
            intended_departure_date: YYYY-MM-DD entry into Schengen.
            intended_return_date: YYYY-MM-DD return, after the departure date.
            lodging_basis: One of hotel, host, rental, other.
            passport_number: Optional passport number, recorded and echoed only.
            lodging_start_date: Optional YYYY-MM-DD lodging start.
            lodging_end_date: Optional YYYY-MM-DD lodging end.
            insurance_coverage_eur: Optional stated medical coverage in EUR, never converted.
            insurance_start_date: Optional YYYY-MM-DD insurance start.
            insurance_end_date: Optional YYYY-MM-DD insurance end.

        Returns:
            The stored draft with its draft_reference, status staged, derived stay_days,
            advisory validation_findings and a null application_reference; keep the
            draft_reference to pin a rule version and compare requirements.
        """
        try:
            fields = _clean_itinerary(
                traveler_display_name,
                nationality,
                passport_type,
                passport_number,
                passport_issue_date,
                passport_expiry_date,
                uk_residence_permit_type,
                uk_residence_permit_expiry,
                travel_purpose,
                intended_departure_date,
                intended_return_date,
                lodging_basis,
                lodging_start_date,
                lodging_end_date,
                insurance_coverage_eur,
                insurance_start_date,
                insurance_end_date,
            )
            draft_ref = self._alloc_draft()
            now = self._now()
            draft = CaseDraft(
                draft_reference=draft_ref,
                status="staged",
                created_at=now,
                updated_at=now,
                **fields,
            )
            self.config.drafts[draft_ref] = draft
            self._add_event(
                draft_ref,
                "draft_created",
                changed_fields=["status", "intended_departure_date", "intended_return_date"],
                at=now,
            )
            return self._draft_view(draft)
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def update_case_draft(
        self,
        draft_reference: str,
        traveler_display_name: str,
        nationality: str,
        passport_type: str,
        passport_issue_date: str,
        passport_expiry_date: str,
        uk_residence_permit_type: str,
        uk_residence_permit_expiry: str,
        travel_purpose: str,
        intended_departure_date: str,
        intended_return_date: str,
        lodging_basis: str,
        passport_number: Optional[str] = None,
        lodging_start_date: Optional[str] = None,
        lodging_end_date: Optional[str] = None,
        insurance_coverage_eur: Optional[float] = None,
        insurance_start_date: Optional[str] = None,
        insurance_end_date: Optional[str] = None,
    ) -> dict:
        """Replace a staged draft's traveler and itinerary fields wholesale.

        Only a draft still in status staged can be replaced; a promoted or discarded draft
        is refused. Every field is replaced rather than merged, the same closed-set and
        date validation as create_case_draft applies, and stay_days and
        validation_findings are recomputed. Rule pins and comparisons already recorded
        against the draft are untouched, so compare_requirements must run again.

        Args:
            draft_reference: The staged DRF-BRS-YYYY-NNNN to replace.
            traveler_display_name: Replacement traveler name.
            nationality: Replacement nationality from the catalogue.
            passport_type: Replacement passport type from the catalogue.
            passport_issue_date: Replacement YYYY-MM-DD issue date.
            passport_expiry_date: Replacement YYYY-MM-DD expiry, after the departure date.
            uk_residence_permit_type: Replacement permit type.
            uk_residence_permit_expiry: Replacement YYYY-MM-DD permit expiry.
            travel_purpose: Replacement short-stay purpose from the catalogue.
            intended_departure_date: Replacement YYYY-MM-DD departure.
            intended_return_date: Replacement YYYY-MM-DD return, after departure.
            lodging_basis: Replacement lodging basis from the catalogue.
            passport_number: Replacement passport number, may be omitted.
            lodging_start_date: Replacement YYYY-MM-DD lodging start, may be omitted.
            lodging_end_date: Replacement YYYY-MM-DD lodging end, may be omitted.
            insurance_coverage_eur: Replacement stated coverage in EUR, may be omitted.
            insurance_start_date: Replacement YYYY-MM-DD insurance start, may be omitted.
            insurance_end_date: Replacement YYYY-MM-DD insurance end, may be omitted.

        Returns:
            The replaced draft with its recomputed stay_days, refreshed validation_findings
            and updated_at; use the same draft_reference for the next pin and comparison.
        """
        try:
            draft = self.config.drafts.get(_require_text(draft_reference, "draft_reference"))
            if draft is None:
                raise Refusal(
                    "draft_not_found",
                    f"no draft exists for {draft_reference}",
                    "draft_reference",
                )
            if draft.status != "staged":
                raise Refusal(
                    "draft_not_editable",
                    f"draft {draft.draft_reference} is {draft.status} and can no longer be replaced",
                    "draft_reference",
                )
            fields = _clean_itinerary(
                traveler_display_name,
                nationality,
                passport_type,
                passport_number,
                passport_issue_date,
                passport_expiry_date,
                uk_residence_permit_type,
                uk_residence_permit_expiry,
                travel_purpose,
                intended_departure_date,
                intended_return_date,
                lodging_basis,
                lodging_start_date,
                lodging_end_date,
                insurance_coverage_eur,
                insurance_start_date,
                insurance_end_date,
            )
            changed = [
                key
                for key, value in fields.items()
                if getattr(draft, key) != value
            ]
            now = self._now()
            for key, value in fields.items():
                setattr(draft, key, value)
            draft.updated_at = now
            self._add_event(
                draft.draft_reference,
                "draft_updated",
                changed_fields=sorted(changed) or ["updated_at"],
                at=now,
            )
            return self._draft_view(draft)
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def discard_case_draft(self, draft_reference: str, reason_code: str) -> dict:
        """Abandon a staged draft with a reason, consuming no application reference.

        Args:
            draft_reference: The staged DRF-BRS-YYYY-NNNN to abandon.
            reason_code: One of traveler_cancelled, duplicate_draft, incorrect_traveler,
                other.

        Returns:
            The draft with status discarded, its discard_reason_code and discarded_at; the
            application_reference stays null and the draft keeps its event trail.
        """
        try:
            draft = self.config.drafts.get(_require_text(draft_reference, "draft_reference"))
            if draft is None:
                raise Refusal(
                    "draft_not_found",
                    f"no draft exists for {draft_reference}",
                    "draft_reference",
                )
            code = _closed(reason_code, "reason_code", DISCARD_REASON_CODES)
            if draft.status == "promoted":
                raise Refusal(
                    "draft_not_staged",
                    f"draft {draft.draft_reference} is promoted; withdraw or close the case instead",
                    "draft_reference",
                )
            if draft.status == "discarded":
                raise Refusal(
                    "draft_not_staged",
                    f"draft {draft.draft_reference} is already discarded",
                    "draft_reference",
                )
            now = self._now()
            draft.status = "discarded"
            draft.discard_reason_code = code
            draft.discarded_at = now
            draft.updated_at = now
            self._add_event(
                draft.draft_reference,
                "draft_discarded",
                reason_code=code,
                changed_fields=["status", "discard_reason_code", "discarded_at"],
                at=now,
            )
            return {
                "draft_reference": draft.draft_reference,
                "status": draft.status,
                "discard_reason_code": draft.discard_reason_code,
                "discarded_at": draft.discarded_at,
                "application_reference": draft.application_reference,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    # ==================================================================
    # Reads
    # ==================================================================
    @tool
    def list_cases(
        self,
        state: Optional[str] = None,
        traveler_name: Optional[str] = None,
        reference: Optional[str] = None,
        departure_from: Optional[str] = None,
        departure_to: Optional[str] = None,
        include_drafts: bool = True,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List cases and drafts newest-first, filtered by state, name, reference or dates.

        Args:
            state: Filter by a case_state (open, ready_to_submit, submitted, action_required,
                closed, withdrawn) or by a draft status (staged, promoted, discarded).
            traveler_name: Case-insensitive substring of the traveler display name.
            reference: Exact application_reference or draft_reference.
            departure_from: YYYY-MM-DD lower bound on intended departure, inclusive.
            departure_to: YYYY-MM-DD upper bound on intended departure, inclusive.
            include_drafts: Whether drafts are listed alongside cases; defaults to true.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page; defaults to 20, maximum 100.

        Returns:
            An items array of case and draft rows (subject_type, reference, case_state,
            traveler, nationality, purpose, dates, cited rule version, readiness, returned
            reference, created_at) with page, page_size and total; an empty items array when
            nothing matches.
        """
        try:
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise Refusal("invalid_field", "page must be an integer of at least 1", "page")
            if isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1:
                raise Refusal("invalid_field", "page_size must be at least 1", "page_size")
            size = min(page_size, 100)
            name_filter: Optional[str] = None
            if traveler_name is not None:
                name_filter = _require_text(traveler_name, "traveler_name").lower()
            ref_filter: Optional[str] = None
            if reference is not None:
                ref_filter = _require_text(reference, "reference")
            state_filter: Optional[str] = None
            if state is not None:
                state_filter = _closed(state, "state", CASE_STATES + DRAFT_STATES)
            lower: Optional[date] = None
            upper: Optional[date] = None
            if departure_from is not None:
                lower = _parse_date(departure_from, "departure_from")
            if departure_to is not None:
                upper = _parse_date(departure_to, "departure_to")
            if lower is not None and upper is not None and upper < lower:
                raise Refusal(
                    "invalid_field", "departure_to must not precede departure_from", "departure_to"
                )
            rows: List[Dict[str, object]] = []
            for case in self.config.cases.values():
                if state_filter is not None and case.case_state != state_filter:
                    continue
                if name_filter is not None and name_filter not in case.traveler_display_name.lower():
                    continue
                if ref_filter is not None and case.application_reference != ref_filter:
                    continue
                departure = date.fromisoformat(case.intended_departure_date)
                if lower is not None and departure < lower:
                    continue
                if upper is not None and departure > upper:
                    continue
                pin = self.config.rule_pins.get(case.current_rule_pin_id or "")
                rows.append(
                    {
                        "subject_type": "case",
                        "reference": case.application_reference,
                        "case_state": case.case_state,
                        "traveler_display_name": case.traveler_display_name,
                        "nationality": case.nationality,
                        "travel_purpose": case.travel_purpose,
                        "intended_departure_date": case.intended_departure_date,
                        "intended_return_date": case.intended_return_date,
                        "rule_set_code": pin.rule_set_code if pin else None,
                        "rule_version": pin.rule_version if pin else None,
                        "readiness_standing": case.readiness_standing,
                        "consulate_returned_reference": case.consulate_returned_reference,
                        "created_at": case.created_at,
                    }
                )
            if include_drafts:
                for draft in self.config.drafts.values():
                    if state_filter is not None and draft.status != state_filter:
                        continue
                    if name_filter is not None and name_filter not in draft.traveler_display_name.lower():
                        continue
                    if ref_filter is not None and draft.draft_reference != ref_filter:
                        continue
                    departure = date.fromisoformat(draft.intended_departure_date)
                    if lower is not None and departure < lower:
                        continue
                    if upper is not None and departure > upper:
                        continue
                    current = None
                    for pin in self._draft_pins(draft.draft_reference):
                        if pin.pin_status == "current":
                            current = pin
                    rows.append(
                        {
                            "subject_type": "draft",
                            "reference": draft.draft_reference,
                            "case_state": draft.status,
                            "traveler_display_name": draft.traveler_display_name,
                            "nationality": draft.nationality,
                            "travel_purpose": draft.travel_purpose,
                            "intended_departure_date": draft.intended_departure_date,
                            "intended_return_date": draft.intended_return_date,
                            "rule_set_code": current.rule_set_code if current else None,
                            "rule_version": current.rule_version if current else None,
                            "readiness_standing": None,
                            "consulate_returned_reference": None,
                            "created_at": draft.created_at,
                        }
                    )
            rows.sort(key=lambda row: (str(row["created_at"]), str(row["reference"])), reverse=True)
            total = len(rows)
            start = (page - 1) * size
            return {
                "items": rows[start : start + size],
                "page": page,
                "page_size": size,
                "total": total,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def get_case(self, reference: str) -> dict:
        """Return the full current picture of one case, or of a staged draft.

        Args:
            reference: VISA-BRS-YYYY-NNNN application reference or DRF-BRS-YYYY-NNNN draft
                reference.

        Returns:
            For a case: the itinerary, current rule pin with digest and fee schedule, superseded
            pins, current comparison, current checklist, latest evidence read, latest readiness
            decision with outstanding_lines and blocking_findings, the submission record with the
            consulate returned reference, the outstanding action and terminal timestamps. For a
            draft: the staged fields with its pins, comparisons and status.
        """
        try:
            kind, subject = self._subject(reference)
            if kind == "draft":
                pins = self._draft_pins(subject.draft_reference)
                current = None
                for pin in pins:
                    if pin.pin_status == "current":
                        current = pin
                comparisons = self._comparison_versions(subject.draft_reference)
                view = self._draft_view(subject)
                view["subject_type"] = "draft"
                view["current_rule_pin"] = self._pin_view(current) if current else None
                view["superseded_pins"] = [
                    {
                        "pin_id": pin.pin_id,
                        "rule_version": pin.rule_version,
                        "pin_status": pin.pin_status,
                        "superseded_by": pin.superseded_by,
                    }
                    for pin in pins
                    if pin.pin_status != "current"
                ]
                view["current_comparison"] = (
                    self._comparison_view(comparisons[-1]) if comparisons else None
                )
                view["comparison_versions"] = [comp.comparison_version for comp in comparisons]
                return view
            case = subject
            pin = self.config.rule_pins.get(case.current_rule_pin_id or "")
            pins = [
                stored
                for stored in self.config.rule_pins.values()
                if stored.application_reference == case.application_reference
            ]
            pins.sort(key=lambda stored: stored.pin_id)
            comparison = self._comparison(case.application_reference, case.current_comparison_version)
            checklist = self._checklist(case.application_reference, case.current_checklist_version)
            read = self._latest_evidence_read(case.application_reference, case.current_checklist_version)
            decision = self._latest_decision(case.application_reference)
            submission = self._latest_submission(case.application_reference)
            outstanding: List[Dict[str, object]] = []
            blocking: List[Dict[str, object]] = []
            if decision is not None and decision.reset_reason is None:
                outstanding = [item.model_dump() for item in decision.outstanding_lines]
                blocking = [item.model_dump() for item in decision.blocking_findings]
            elif comparison is not None:
                for line in comparison.lines:
                    if line.itinerary_finding == "action_required":
                        blocking.append(
                            {
                                "line_no": line.line_no,
                                "requirement_code": line.requirement_code,
                                "finding_code": line.finding_code,
                                "finding_note": line.finding_note,
                            }
                        )
                for item in comparison.header_findings:
                    blocking.append(
                        {
                            "line_no": None,
                            "requirement_code": None,
                            "finding_code": item.finding_code,
                            "finding_note": item.finding_note,
                        }
                    )
            revisions = [
                row
                for row in self.config.itinerary_revisions.values()
                if row.application_reference == case.application_reference
            ]
            revisions.sort(key=lambda row: row.revision_no)
            return {
                "subject_type": "case",
                "application_reference": case.application_reference,
                "draft_reference": case.draft_reference,
                "case_state": case.case_state,
                "traveler_display_name": case.traveler_display_name,
                "nationality": case.nationality,
                "passport_type": case.passport_type,
                "passport_number": case.passport_number,
                "passport_issue_date": case.passport_issue_date,
                "passport_expiry_date": case.passport_expiry_date,
                "residence_country": case.residence_country,
                "uk_residence_permit_type": case.uk_residence_permit_type,
                "uk_residence_permit_expiry": case.uk_residence_permit_expiry,
                "destination_country": case.destination_country,
                "travel_purpose": case.travel_purpose,
                "current_itinerary_revision": case.current_itinerary_revision,
                "itinerary_revisions": [row.revision_no for row in revisions],
                "intended_departure_date": case.intended_departure_date,
                "intended_return_date": case.intended_return_date,
                "stay_days": case.stay_days,
                "lodging_basis": case.lodging_basis,
                "lodging_start_date": case.lodging_start_date,
                "lodging_end_date": case.lodging_end_date,
                "insurance_coverage_eur": case.insurance_coverage_eur,
                "insurance_start_date": case.insurance_start_date,
                "insurance_end_date": case.insurance_end_date,
                "current_rule_pin": self._pin_view(pin) if pin else None,
                "superseded_pins": [
                    {
                        "pin_id": stored.pin_id,
                        "rule_version": stored.rule_version,
                        "pin_status": stored.pin_status,
                        "superseded_by": stored.superseded_by,
                    }
                    for stored in pins
                    if stored.pin_id != case.current_rule_pin_id
                ],
                "current_comparison_version": case.current_comparison_version,
                "current_comparison": self._comparison_view(comparison) if comparison else None,
                "comparison_versions": [
                    comp.comparison_version
                    for comp in self._comparison_versions(case.application_reference)
                ],
                "current_checklist_version": case.current_checklist_version,
                "current_checklist": self._checklist_view(checklist) if checklist else None,
                "checklist_versions": [
                    row.checklist_version
                    for row in self._checklist_versions(case.application_reference)
                ],
                "latest_evidence_read": (
                    {
                        "evidence_read_id": read.evidence_read_id,
                        "checklist_version": read.checklist_version,
                        "read_at": read.read_at,
                        "counts": read.counts.model_dump(),
                        "lines": [line.model_dump() for line in read.lines],
                    }
                    if read
                    else None
                ),
                "latest_readiness_decision": (
                    {
                        "decision_version": decision.decision_version,
                        "readiness": decision.readiness,
                        "comparison_version": decision.comparison_version,
                        "checklist_version": decision.checklist_version,
                        "evidence_read_id": decision.evidence_read_id,
                        "decided_at": decision.decided_at,
                        "superseded_by": decision.superseded_by,
                        "reset_reason": decision.reset_reason,
                    }
                    if decision
                    else None
                ),
                "readiness_standing": case.readiness_standing,
                "pending_reopen_reason_code": case.pending_reopen_reason_code,
                "outstanding_lines": outstanding,
                "blocking_findings": blocking,
                "current_submission_status": case.current_submission_status,
                "consulate_returned_reference": case.consulate_returned_reference,
                "outstanding_action": case.outstanding_action,
                "submission_record": (
                    {
                        "submission_record_id": submission.submission_record_id,
                        "consulate_returned_reference": submission.consulate_returned_reference,
                        "submitted_at": submission.submitted_at,
                        "submitted_at_local": _london_local(submission.submitted_at),
                        "appointment_at": submission.appointment_at,
                        "consulate_status_label_raw": submission.consulate_status_label_raw,
                        "consulate_status": submission.consulate_status,
                        "outstanding_action": submission.outstanding_action,
                        "recorded_at": submission.recorded_at,
                    }
                    if submission
                    else None
                ),
                "created_at": case.created_at,
                "updated_at": case.updated_at,
                "closed_at": case.closed_at,
                "closure_reason_code": case.closure_reason_code,
                "withdrawn_at": case.withdrawn_at,
                "withdraw_reason_code": case.withdraw_reason_code,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}

    @tool
    def list_case_events(self, reference: str, page: int = 1, page_size: int = 20) -> dict:
        """Return the append-only event trail for one case or draft, oldest first.

        Args:
            reference: VISA-BRS-YYYY-NNNN or DRF-BRS-YYYY-NNNN whose trail is wanted.
            page: 1-based page number; defaults to 1.
            page_size: Events per page; defaults to 20, maximum 100.

        Returns:
            An items array of events (event_id, event_type, at, at_local, reason_code,
            changed_fields, note) with page, page_size and total. Events are never edited or
            removed, so discarded drafts, superseded pins, reopened comparisons and terminal
            outcomes stay readable.
        """
        try:
            _require_text(reference, "reference")
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise Refusal("invalid_field", "page must be an integer of at least 1", "page")
            if isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1:
                raise Refusal("invalid_field", "page_size must be at least 1", "page_size")
            if reference not in self.config.cases and reference not in self.config.drafts:
                raise Refusal(
                    "case_not_found", f"no case or draft exists for {reference}", "reference"
                )
            size = min(page_size, 100)
            rows = [
                event
                for event in self.config.events.values()
                if event.subject_reference == reference
            ]
            rows.sort(key=lambda event: event.event_id)
            total = len(rows)
            start = (page - 1) * size
            return {
                "reference": reference,
                "items": [
                    {
                        "event_id": event.event_id,
                        "event_type": event.event_type,
                        "at": event.at,
                        "at_local": event.at_local,
                        "reason_code": event.reason_code,
                        "changed_fields": list(event.changed_fields),
                        "note": event.note,
                    }
                    for event in rows[start : start + size]
                ],
                "page": page,
                "page_size": size,
                "total": total,
            }
        except Refusal as exc:
            return exc.as_dict()
        except ValueError as exc:
            return {"error": {"code": "invalid_field", "message": str(exc)}}


TOOL_CLASS = TripCase

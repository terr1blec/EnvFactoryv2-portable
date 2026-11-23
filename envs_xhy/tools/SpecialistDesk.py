"""SpecialistDesk - the technical specialist's casework desk for Palmetto Process Supply."""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]

SPECIALIST_REF = "SP-01"

# ---------------------------------------------------------------------------
# closed catalogs
# ---------------------------------------------------------------------------
ROOT_CAUSE_CATEGORIES = [
    ("material", "Material"),
    ("manufacturing_defect", "Manufacturing defect"),
    ("handling_storage", "Handling or storage"),
    ("shipping_damage", "Shipping damage"),
    ("installation_error", "Installation error"),
    ("application_misuse", "Application misuse"),
    ("design_limitation", "Design limitation"),
    ("supplier_defect", "Supplier defect"),
    ("undetermined", "Undetermined"),
]

FAILURE_MODES = [
    ("thread_damage", "Thread damage"),
    ("incorrect_dimension", "Incorrect dimension"),
    ("material_porosity", "Material porosity"),
    ("seal_leak", "Seal leak"),
    ("corrosion", "Corrosion"),
    ("fatigue_crack", "Fatigue crack"),
    ("wrong_part_supplied", "Wrong part supplied"),
    ("assembly_error", "Assembly error"),
    ("premature_wear", "Premature wear"),
    ("no_fault_found", "No fault found"),
]

DISPOSITIONS = [
    ("replacement_no_charge", "Replacement at no charge"),
    ("repair_kit_supplied", "Repair kit supplied"),
    ("field_correction_instruction", "Field correction instruction"),
    ("return_for_credit", "Return for credit"),
    ("credit_only", "Credit only"),
    ("no_fault_found_explanation", "No fault found explanation"),
    ("escalate_to_engineering", "Escalate to engineering"),
]

EVIDENCE_KINDS = [
    ("photo", "Photograph"),
    ("inspection_record", "Inspection record"),
    ("test_report", "Test report"),
    ("lab_analysis", "Laboratory analysis"),
    ("returned_sample", "Returned sample"),
    ("production_trace", "Production trace"),
    ("customer_statement", "Customer statement"),
]

EVIDENCE_SOURCES = [
    ("customer", "Customer"),
    ("agent_relay", "Agent relay"),
    ("warehouse", "Warehouse"),
    ("lab", "Laboratory"),
    ("production", "Production"),
]

CONFIDENCES = [
    ("confirmed", "Confirmed"),
    ("probable", "Probable"),
    ("possible", "Possible"),
    ("undetermined", "Undetermined"),
]

ANSWER_VERDICTS = [
    ("applicable", "Applicable"),
    ("partially_applicable", "Partially applicable"),
    ("not_applicable", "Not applicable"),
    ("superseded", "Superseded"),
    ("unable_to_verify", "Unable to verify"),
]

PART_SOURCES = [
    ("customer_reported", "Customer reported"),
    ("returned_sample", "Returned sample"),
    ("production_record", "Production record"),
    ("supplier_record", "Supplier record"),
]

PART_VERIFICATION_STATES = [
    ("reported", "Reported"),
    ("verified", "Verified"),
    ("rejected", "Rejected"),
]

PART_VOID_REASONS = [
    ("incorrect_data", "Incorrect data"),
    ("wrong_part_scope", "Wrong part scope"),
    ("superseded_by_new_evidence", "Superseded by new evidence"),
    ("not_affected", "Not affected"),
]

EVIDENCE_VOID_REASONS = [
    ("evidence_misattributed", "Evidence misattributed"),
    ("incorrect_data", "Incorrect data"),
    ("duplicate_evidence", "Duplicate evidence"),
    ("superseded_by_new_evidence", "Superseded by new evidence"),
    ("not_relevant", "Not relevant"),
]

SUPERSEDE_REASONS = [
    ("new_evidence", "New evidence"),
    ("incorrect_customer_wording", "Incorrect customer wording"),
    ("wrong_part_scope", "Wrong part scope"),
    ("answer_version_changed", "Answer version changed"),
    ("technical_correction", "Technical correction"),
]

WITHDRAWAL_REASONS = [
    ("incorrect_technical_advice", "Incorrect technical advice"),
    ("unsafe_instruction", "Unsafe instruction"),
    ("wrong_part_scope", "Wrong part scope"),
    ("superseded_by_new_evidence", "Superseded by new evidence"),
    ("evidence_misattributed", "Evidence misattributed"),
]

CLOSE_REASONS = [
    ("resolution_returned", "Resolution returned to the agent"),
    ("duplicate_assignment", "Duplicate assignment"),
    ("withdrawn_by_agent", "Withdrawn by agent"),
    ("no_technical_question", "No technical question"),
    ("resolved_directly_by_agent", "Resolved directly by the agent"),
]

NOTE_TYPES = [
    ("working_note", "Working note"),
    ("priority_recommendation", "Priority recommendation"),
    ("escalation_advice", "Escalation advice"),
    ("customer_safe_guidance", "Customer safe guidance"),
    ("evidence_gap", "Evidence gap"),
]

PRIORITIES = [
    ("urgent", "Urgent"),
    ("high", "High"),
    ("normal", "Normal"),
    ("low", "Low"),
]

ASSIGNMENT_STATUSES = [
    ("received", "Received"),
    ("case_opened", "Case opened"),
    ("returned_for_information", "Returned for information"),
    ("resolution_issued", "Resolution issued"),
    ("closed", "Closed"),
]


def _codes(pairs):
    return [code for code, _label in pairs]


ROOT_CAUSE_CODES = _codes(ROOT_CAUSE_CATEGORIES)
FAILURE_MODE_CODES = _codes(FAILURE_MODES)
DISPOSITION_CODES = _codes(DISPOSITIONS)
EVIDENCE_KIND_CODES = _codes(EVIDENCE_KINDS)
EVIDENCE_SOURCE_CODES = _codes(EVIDENCE_SOURCES)
CONFIDENCE_CODES = _codes(CONFIDENCES)
ANSWER_VERDICT_CODES = _codes(ANSWER_VERDICTS)
PART_SOURCE_CODES = _codes(PART_SOURCES)
PART_VERIFICATION_CODES = _codes(PART_VERIFICATION_STATES)
PART_VOID_CODES = _codes(PART_VOID_REASONS)
EVIDENCE_VOID_CODES = _codes(EVIDENCE_VOID_REASONS)
SUPERSEDE_REASON_CODES = _codes(SUPERSEDE_REASONS)
WITHDRAWAL_REASON_CODES = _codes(WITHDRAWAL_REASONS)
CLOSE_REASON_CODES = _codes(CLOSE_REASONS)
NOTE_TYPE_CODES = _codes(NOTE_TYPES)
PRIORITY_CODES = _codes(PRIORITIES)
ASSIGNMENT_STATUS_CODES = _codes(ASSIGNMENT_STATUSES)

# ---------------------------------------------------------------------------
# literal types (closed vocabularies enforced when state loads)
# ---------------------------------------------------------------------------
RootCauseCode = Literal[
    "material", "manufacturing_defect", "handling_storage", "shipping_damage",
    "installation_error", "application_misuse", "design_limitation",
    "supplier_defect", "undetermined",
]
FailureModeCode = Literal[
    "thread_damage", "incorrect_dimension", "material_porosity", "seal_leak",
    "corrosion", "fatigue_crack", "wrong_part_supplied", "assembly_error",
    "premature_wear", "no_fault_found",
]
DispositionCode = Literal[
    "replacement_no_charge", "repair_kit_supplied", "field_correction_instruction",
    "return_for_credit", "credit_only", "no_fault_found_explanation",
    "escalate_to_engineering",
]
ConfidenceCode = Literal["confirmed", "probable", "possible", "undetermined"]
EvidenceKindCode = Literal[
    "photo", "inspection_record", "test_report", "lab_analysis",
    "returned_sample", "production_trace", "customer_statement",
]
EvidenceSourceCode = Literal["customer", "agent_relay", "warehouse", "lab", "production"]
AnswerVerdictCode = Literal[
    "applicable", "partially_applicable", "not_applicable", "superseded",
    "unable_to_verify",
]
PartSourceCode = Literal[
    "customer_reported", "returned_sample", "production_record", "supplier_record",
]
PartVerificationCode = Literal["reported", "verified", "rejected"]
PartVoidReasonCode = Literal[
    "incorrect_data", "wrong_part_scope", "superseded_by_new_evidence", "not_affected",
]
EvidenceVoidReasonCode = Literal[
    "evidence_misattributed", "incorrect_data", "duplicate_evidence",
    "superseded_by_new_evidence", "not_relevant",
]
WithdrawalReasonCode = Literal[
    "incorrect_technical_advice", "unsafe_instruction", "wrong_part_scope",
    "superseded_by_new_evidence", "evidence_misattributed",
]
CloseReasonCode = Literal[
    "resolution_returned", "duplicate_assignment", "withdrawn_by_agent",
    "no_technical_question", "resolved_directly_by_agent",
]
NoteTypeCode = Literal[
    "working_note", "priority_recommendation", "escalation_advice",
    "customer_safe_guidance", "evidence_gap",
]
PriorityCode = Literal["urgent", "high", "normal", "low"]
AssignmentStatusCode = Literal[
    "received", "case_opened", "returned_for_information", "resolution_issued", "closed",
]
CaseStatusCode = Literal[
    "investigating", "returned_for_information", "resolution_draft",
    "resolution_issued", "closed",
]
ResolutionStatusCode = Literal["issued", "superseded", "withdrawn"]
EventType = Literal[
    "case_opened", "diagnosis_recorded", "parts_recorded", "parts_voided",
    "evidence_added", "evidence_voided", "note_added", "answer_assessed",
    "draft_saved", "resolution_issued", "resolution_withdrawn",
    "information_requested", "case_closed", "case_reopened",
]

# ---------------------------------------------------------------------------
# time helpers
# ---------------------------------------------------------------------------
def _new_york():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("America/New_York")
    except Exception:  # pragma: no cover - tz database unavailable
        return None


_TZ = _new_york()


def parse_instant(value):
    """Return a timezone-aware datetime for an ISO-8601 string with offset."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def to_local(instant):
    """Render an instant in the desk time zone (America/New_York)."""
    parsed = parse_instant(instant)
    if parsed is None:
        parsed = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
    if _TZ is not None:
        return parsed.astimezone(_TZ).isoformat()
    return parsed.astimezone(timezone(timedelta(hours=-4))).isoformat()


def parse_calendar_date(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _blank(value):
    return not isinstance(value, str) or value.strip() == ""


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class CitedAnswerVersion(BaseModel):
    answer_ref: str = Field(description="AnswerLibrary answer reference as cited by TicketBoard.")
    version_number: int = Field(ge=1, description="AnswerLibrary version number as cited by TicketBoard.")


class SerialRange(BaseModel):
    from_: str = Field(description="First serial of the inclusive range.")
    to_: str = Field(description="Last serial of the inclusive range.")


class InformationRequest(BaseModel):
    information_needed: List[str] = Field(default_factory=list)
    question_for_customer: str
    requested_at: str


class SpecialistAssignment(BaseModel):
    assignment_reference: str
    ticket_number: str
    status: AssignmentStatusCode = "received"
    assigned_by_ref: str
    specialist_ref: str = SPECIALIST_REF
    question: str
    account_ref: str
    organization_ref: str
    contact_ref: str
    conversation_ref: str
    cited_answer_versions: List[CitedAnswerVersion] = Field(default_factory=list)
    priority_at_assignment: PriorityCode
    ticket_subject: str
    message_received_at: str
    received_at: str
    case_reference: Optional[str] = None


class SpecialistCase(BaseModel):
    case_reference: str
    ticket_number: str
    assignment_reference: str
    specialist_ref: str = SPECIALIST_REF
    status: CaseStatusCode
    product_or_part_subject: str
    current_diagnosis_revision: int = Field(default=0, ge=0)
    current_resolution_reference: Optional[str] = None
    new_diagnosis_required: bool = False
    outstanding_information_request: Optional[InformationRequest] = None
    opened_at: str
    closed_at: Optional[str] = None
    close_reason_code: Optional[CloseReasonCode] = None
    close_note: Optional[str] = None
    reopen_count: int = Field(default=0, ge=0)
    reopen_message_refs: List[str] = Field(default_factory=list)


class DiagnosisRevision(BaseModel):
    revision_reference: str
    case_reference: str
    revision_number: int = Field(ge=1)
    root_cause_category_code: RootCauseCode
    failure_mode_code: FailureModeCode
    summary: str
    detail: str
    confidence_code: ConfidenceCode
    evidence_references: List[str] = Field(default_factory=list)
    supersedes_revision: Optional[int] = None
    superseded_by_revision: Optional[int] = None
    recorded_at: str
    recorded_by: str = SPECIALIST_REF


class AffectedPartRecord(BaseModel):
    part_record_reference: str
    case_reference: str
    part_number: str
    description: Optional[str] = None
    serial_numbers: Optional[List[str]] = None
    serial_range: Optional[SerialRange] = None
    batch_lot_code: Optional[str] = None
    manufacturing_date: Optional[str] = None
    quantity_affected: int = Field(ge=0)
    source_code: PartSourceCode
    verification_state: PartVerificationCode = "reported"
    state: Literal["active", "superseded", "void"] = "active"
    supersedes_part_record_reference: Optional[str] = None
    superseded_by: Optional[str] = None
    void_reason_code: Optional[PartVoidReasonCode] = None
    reason_note: Optional[str] = None
    recorded_at: str


class EvidenceItem(BaseModel):
    evidence_reference: str
    case_reference: str
    kind_code: EvidenceKindCode
    description: str
    source_code: EvidenceSourceCode
    captured_at: Optional[str] = None
    received_at: str
    attachment_reference: Optional[str] = None
    checksum_sha256: Optional[str] = None
    state: Literal["active", "void"] = "active"
    void_reason_code: Optional[EvidenceVoidReasonCode] = None
    void_note: Optional[str] = None
    recorded_at: str


class PrivateNote(BaseModel):
    note_reference: str
    case_reference: str
    note_type_code: NoteTypeCode
    body: str
    author_ref: str = SPECIALIST_REF
    created_at: str
    visibility: Literal["internal"] = "internal"


class AnswerAssessment(BaseModel):
    assessment_reference: str
    case_reference: str
    answer_ref: str
    version_number: int = Field(ge=1)
    verdict_code: AnswerVerdictCode
    applicability_note: str
    state: Literal["current", "superseded"] = "current"
    supersedes_assessment_reference: Optional[str] = None
    superseded_by_assessment_reference: Optional[str] = None
    recorded_at: str
    recorded_by: str = SPECIALIST_REF


class ResolutionVersion(BaseModel):
    resolution_reference: str
    case_reference: str
    ticket_number: str
    version_number: int = Field(ge=1)
    customer_safe_summary: str
    customer_safe_steps: List[str] = Field(default_factory=list)
    limitations_note: Optional[str] = None
    disposition_code: DispositionCode
    diagnosis_revision: int = Field(ge=1)
    affected_parts_summary: str
    affected_part_records: List[str] = Field(default_factory=list)
    affected_parts_not_identified: bool = False
    status: ResolutionStatusCode
    issued_at: str
    issued_by: str = SPECIALIST_REF
    supersedes_resolution_reference: Optional[str] = None
    supersedes_reason_code: Optional[str] = None
    superseded_by_resolution_reference: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdrawal_reason_code: Optional[WithdrawalReasonCode] = None
    withdrawal_note: Optional[str] = None


class ResolutionDraft(BaseModel):
    case_reference: str
    ticket_number: str
    customer_safe_summary: str
    customer_safe_steps: List[str] = Field(default_factory=list)
    limitations_note: Optional[str] = None
    disposition_code: DispositionCode
    diagnosis_revision: int = Field(ge=1)
    saved_at: str


class CaseEvent(BaseModel):
    event_reference: str
    case_reference: str
    ticket_number: str
    event_type: EventType
    occurred_at: str
    actor_ref: str = SPECIALIST_REF
    reason: Optional[str] = None
    before: Dict[str, str] = Field(default_factory=dict)
    after: Dict[str, str] = Field(default_factory=dict)


class SpecialistDeskState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    specialist_ref: str = SPECIALIST_REF
    specialist_name: str = "Dana Whitfield"
    desk_name: str = "Technical Specialist Desk, Palmetto Process Supply, Charleston, SC"
    time_zone: str = "America/New_York"
    utc_offset: str = "-04:00"
    support_hours: str = "08:00-18:00 Monday-Friday"
    assignment_seq: int = 0
    case_seq: int = 0
    part_seq: int = 0
    evidence_seq: int = 0
    note_seq: int = 0
    assessment_seq: int = 0
    resolution_seq: int = 0
    event_seq: int = 0
    assignments: Dict[str, SpecialistAssignment] = Field(default_factory=dict)
    cases: Dict[str, SpecialistCase] = Field(default_factory=dict)
    diagnosis_revisions: Dict[str, DiagnosisRevision] = Field(default_factory=dict)
    part_records: Dict[str, AffectedPartRecord] = Field(default_factory=dict)
    evidence_items: Dict[str, EvidenceItem] = Field(default_factory=dict)
    private_notes: Dict[str, PrivateNote] = Field(default_factory=dict)
    answer_assessments: Dict[str, AnswerAssessment] = Field(default_factory=dict)
    resolutions: Dict[str, ResolutionVersion] = Field(default_factory=dict)
    resolution_drafts: Dict[str, ResolutionDraft] = Field(default_factory=dict)
    case_events: Dict[str, CaseEvent] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": [
        "/assignments",
        "/cases",
        "/diagnosis_revisions",
        "/part_records",
        "/evidence_items",
        "/private_notes",
        "/answer_assessments",
        "/resolutions",
        "/resolution_drafts",
        "/case_events",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/specialist_ref",
        "/specialist_name",
        "/time_zone",
        "/utc_offset",
        "/support_hours",
        "/assignments/*/assignment_reference",
        "/cases/*/case_reference",
        "/resolutions/*/resolution_reference",
    ],
    "collections": {
        "/assignments": {
            "key": "assignment_reference",
            "counter": "/assignment_seq",
            "counter_prefix": "ASG-",
            "counter_offset": 0,
        },
        "/cases": {
            "key": "case_reference",
            "counter": "/case_seq",
            "counter_prefix": "SC-",
            "counter_offset": 0,
        },
        "/diagnosis_revisions": {"key": "revision_reference"},
        "/part_records": {
            "key": "part_record_reference",
            "counter": "/part_seq",
            "counter_prefix": "AP-",
            "counter_offset": 0,
        },
        "/evidence_items": {
            "key": "evidence_reference",
            "counter": "/evidence_seq",
            "counter_prefix": "EV-",
            "counter_offset": 0,
        },
        "/private_notes": {
            "key": "note_reference",
            "counter": "/note_seq",
            "counter_prefix": "PN-",
            "counter_offset": 0,
        },
        "/answer_assessments": {
            "key": "assessment_reference",
            "counter": "/assessment_seq",
            "counter_prefix": "AA-",
            "counter_offset": 0,
        },
        "/resolutions": {
            "key": "resolution_reference",
            "counter": "/resolution_seq",
            "counter_prefix": "RS-",
            "counter_offset": 0,
        },
        "/resolution_drafts": {"key": "case_reference"},
        "/case_events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_prefix": "CE-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of SpecialistDesk state."""
    assignments = after.get("assignments") or {}
    cases = after.get("cases") or {}
    revisions = after.get("diagnosis_revisions") or {}
    parts = after.get("part_records") or {}
    evidence = after.get("evidence_items") or {}
    resolutions = after.get("resolutions") or {}
    drafts = after.get("resolution_drafts") or {}
    events = after.get("case_events") or {}

    for ref, assignment in assignments.items():
        linked = assignment.get("case_reference")
        if linked is not None and linked not in cases:
            raise ValueError(
                f"assignment {ref} points at case {linked} which does not exist; "
                f"either create that case or leave case_reference null"
            )

    for ref, case in cases.items():
        assignment = assignments.get(case.get("assignment_reference"))
        if assignment is None:
            raise ValueError(
                f"case {ref} references assignment {case.get('assignment_reference')} "
                f"which does not exist; record the assignment first"
            )
        if case.get("ticket_number") != assignment.get("ticket_number"):
            raise ValueError(
                f"case {ref} carries ticket {case.get('ticket_number')} but assignment "
                f"{assignment.get('assignment_reference')} carries "
                f"{assignment.get('ticket_number')}; they must match"
            )
        current = case.get("current_resolution_reference")
        if current is not None and current not in resolutions:
            raise ValueError(
                f"case {ref} points at resolution {current} which does not exist"
            )

    for ref, revision in revisions.items():
        if revision.get("case_reference") not in cases:
            raise ValueError(
                f"diagnosis revision {ref} references unknown case "
                f"{revision.get('case_reference')}"
            )
        for ev_ref in revision.get("evidence_references") or []:
            item = evidence.get(ev_ref)
            if item is None:
                raise ValueError(
                    f"diagnosis revision {ref} cites evidence {ev_ref} which does not exist"
                )
            if item.get("case_reference") != revision.get("case_reference"):
                raise ValueError(
                    f"diagnosis revision {ref} cites evidence {ev_ref} from another case"
                )

    for ref, part in parts.items():
        if part.get("case_reference") not in cases:
            raise ValueError(
                f"part record {ref} references unknown case {part.get('case_reference')}"
            )
    for ref, item in evidence.items():
        if item.get("case_reference") not in cases:
            raise ValueError(
                f"evidence item {ref} references unknown case {item.get('case_reference')}"
            )
    for ref, draft in drafts.items():
        if draft.get("case_reference") not in cases:
            raise ValueError(
                f"resolution draft {ref} references unknown case {draft.get('case_reference')}"
            )
    for ref, resolution in resolutions.items():
        if resolution.get("case_reference") not in cases:
            raise ValueError(
                f"resolution {ref} references unknown case {resolution.get('case_reference')}"
            )
    for ref, event in events.items():
        if event.get("case_reference") not in cases:
            raise ValueError(
                f"case event {ref} references unknown case {event.get('case_reference')}"
            )

    for ref, old in (before.get("case_events") or {}).items():
        if events.get(ref) != old:
            raise ValueError(
                f"case event {ref} is append-only and cannot be changed or removed"
            )
    for ref, old in (before.get("resolutions") or {}).items():
        new = resolutions.get(ref)
        if new is None:
            raise ValueError(f"resolution {ref} cannot be deleted; issued versions stay readable")
        if old.get("status") in ("superseded", "withdrawn") and new != old:
            raise ValueError(
                f"resolution {ref} is {old.get('status')} and is immutable; "
                f"issue a new version instead of editing it"
            )
    for ref, old in (before.get("diagnosis_revisions") or {}).items():
        new = revisions.get(ref)
        if new is None:
            raise ValueError(
                f"diagnosis revision {ref} cannot be deleted; supersede it with a new revision"
            )
        stripped_old = {k: v for k, v in old.items() if k != "superseded_by_revision"}
        stripped_new = {k: v for k, v in new.items() if k != "superseded_by_revision"}
        if stripped_old != stripped_new:
            raise ValueError(
                f"diagnosis revision {ref} is immutable; only superseded_by_revision may change"
            )


# ---------------------------------------------------------------------------
# serializers
# ---------------------------------------------------------------------------
def _cited_public(items):
    return [
        {"answer_ref": item.answer_ref, "version_number": item.version_number}
        for item in items
    ]


def _assignment_public(assignment):
    return {
        "assignment_reference": assignment.assignment_reference,
        "ticket_number": assignment.ticket_number,
        "status": assignment.status,
        "assigned_by_ref": assignment.assigned_by_ref,
        "specialist_ref": assignment.specialist_ref,
        "question": assignment.question,
        "account_ref": assignment.account_ref,
        "organization_ref": assignment.organization_ref,
        "contact_ref": assignment.contact_ref,
        "conversation_ref": assignment.conversation_ref,
        "cited_answer_versions": _cited_public(assignment.cited_answer_versions),
        "priority_at_assignment": assignment.priority_at_assignment,
        "ticket_subject": assignment.ticket_subject,
        "message_received_at": assignment.message_received_at,
        "received_at": assignment.received_at,
        "case_reference": assignment.case_reference,
    }


def _information_request_public(request):
    if request is None:
        return None
    return {
        "information_needed": list(request.information_needed),
        "question_for_customer": request.question_for_customer,
        "requested_at": request.requested_at,
    }


def _case_public(case):
    return {
        "case_reference": case.case_reference,
        "ticket_number": case.ticket_number,
        "assignment_reference": case.assignment_reference,
        "specialist_ref": case.specialist_ref,
        "status": case.status,
        "product_or_part_subject": case.product_or_part_subject,
        "current_diagnosis_revision": case.current_diagnosis_revision,
        "current_resolution_reference": case.current_resolution_reference,
        "new_diagnosis_required": case.new_diagnosis_required,
        "outstanding_information_request": _information_request_public(
            case.outstanding_information_request
        ),
        "opened_at": case.opened_at,
        "closed_at": case.closed_at,
        "close_reason_code": case.close_reason_code,
        "close_note": case.close_note,
        "reopen_count": case.reopen_count,
        "reopen_message_refs": list(case.reopen_message_refs),
    }


def _range_public(serial_range):
    if serial_range is None:
        return None
    return {"from": serial_range.from_, "to": serial_range.to_}


def _part_public(record):
    return {
        "part_record_reference": record.part_record_reference,
        "case_reference": record.case_reference,
        "part_number": record.part_number,
        "description": record.description,
        "serial_numbers": list(record.serial_numbers) if record.serial_numbers else None,
        "serial_range": _range_public(record.serial_range),
        "batch_lot_code": record.batch_lot_code,
        "manufacturing_date": record.manufacturing_date,
        "quantity_affected": record.quantity_affected,
        "source_code": record.source_code,
        "verification_state": record.verification_state,
        "state": record.state,
        "supersedes_part_record_reference": record.supersedes_part_record_reference,
        "superseded_by": record.superseded_by,
        "void_reason_code": record.void_reason_code,
        "reason_note": record.reason_note,
        "recorded_at": record.recorded_at,
    }


def _evidence_public(item):
    return {
        "evidence_reference": item.evidence_reference,
        "case_reference": item.case_reference,
        "kind_code": item.kind_code,
        "description": item.description,
        "source_code": item.source_code,
        "captured_at": item.captured_at,
        "received_at": item.received_at,
        "attachment_reference": item.attachment_reference,
        "checksum_sha256": item.checksum_sha256,
        "state": item.state,
        "void_reason_code": item.void_reason_code,
        "void_note": item.void_note,
        "recorded_at": item.recorded_at,
    }


def _note_public(note):
    return {
        "note_reference": note.note_reference,
        "case_reference": note.case_reference,
        "note_type_code": note.note_type_code,
        "body": note.body,
        "author_ref": note.author_ref,
        "created_at": note.created_at,
        "visibility": note.visibility,
    }


def _assessment_public(assessment):
    return {
        "assessment_reference": assessment.assessment_reference,
        "case_reference": assessment.case_reference,
        "answer_ref": assessment.answer_ref,
        "version_number": assessment.version_number,
        "verdict_code": assessment.verdict_code,
        "applicability_note": assessment.applicability_note,
        "state": assessment.state,
        "supersedes_assessment_reference": assessment.supersedes_assessment_reference,
        "superseded_by_assessment_reference": assessment.superseded_by_assessment_reference,
        "recorded_at": assessment.recorded_at,
        "recorded_by": assessment.recorded_by,
    }


def _revision_public(revision, current_number):
    return {
        "revision_reference": revision.revision_reference,
        "revision_number": revision.revision_number,
        "root_cause_category_code": revision.root_cause_category_code,
        "failure_mode_code": revision.failure_mode_code,
        "summary": revision.summary,
        "detail": revision.detail,
        "confidence_code": revision.confidence_code,
        "evidence_references": list(revision.evidence_references),
        "supersedes_revision": revision.supersedes_revision,
        "superseded_by_revision": revision.superseded_by_revision,
        "recorded_at": revision.recorded_at,
        "recorded_by": revision.recorded_by,
        "current": revision.revision_number == current_number,
    }


def _resolution_public(resolution):
    return {
        "resolution_reference": resolution.resolution_reference,
        "case_reference": resolution.case_reference,
        "ticket_number": resolution.ticket_number,
        "version_number": resolution.version_number,
        "status": resolution.status,
        "customer_safe_summary": resolution.customer_safe_summary,
        "customer_safe_steps": list(resolution.customer_safe_steps),
        "limitations_note": resolution.limitations_note,
        "disposition_code": resolution.disposition_code,
        "diagnosis_revision": resolution.diagnosis_revision,
        "affected_parts_summary": resolution.affected_parts_summary,
        "affected_part_records": list(resolution.affected_part_records),
        "affected_parts_not_identified": resolution.affected_parts_not_identified,
        "issued_at": resolution.issued_at,
        "issued_by": resolution.issued_by,
        "supersedes_resolution_reference": resolution.supersedes_resolution_reference,
        "supersedes_reason_code": resolution.supersedes_reason_code,
        "superseded_by_resolution_reference": resolution.superseded_by_resolution_reference,
        "withdrawn_at": resolution.withdrawn_at,
        "withdrawal_reason_code": resolution.withdrawal_reason_code,
        "withdrawal_note": resolution.withdrawal_note,
    }


def _draft_public(draft):
    return {
        "case_reference": draft.case_reference,
        "ticket_number": draft.ticket_number,
        "version_number": None,
        "status": "draft",
        "customer_safe_summary": draft.customer_safe_summary,
        "customer_safe_steps": list(draft.customer_safe_steps),
        "limitations_note": draft.limitations_note,
        "disposition_code": draft.disposition_code,
        "diagnosis_revision": draft.diagnosis_revision,
        "saved_at": draft.saved_at,
    }


def _event_public(event):
    return {
        "event_reference": event.event_reference,
        "case_reference": event.case_reference,
        "ticket_number": event.ticket_number,
        "event_type": event.event_type,
        "occurred_at": event.occurred_at,
        "actor_ref": event.actor_ref,
        "reason": event.reason,
        "before": dict(event.before),
        "after": dict(event.after),
    }


def _parts_summary(records):
    if not records:
        return "No affected part, serial or batch has been identified for this case."
    pieces = []
    for record in sorted(records, key=lambda item: item.part_record_reference):
        bits = [record.part_number]
        if record.description:
            bits.append(record.description)
        if record.serial_numbers:
            label = "serial" if len(record.serial_numbers) == 1 else "serials"
            bits.append(label + " " + ", ".join(record.serial_numbers))
        if record.serial_range is not None:
            bits.append(
                "serial range " + record.serial_range.from_ + " to " + record.serial_range.to_
            )
        if record.batch_lot_code:
            bits.append("batch " + record.batch_lot_code)
        bits.append(str(record.quantity_affected) + " units")
        pieces.append(", ".join(bits))
    return "; ".join(pieces) + "."


class SpecialistDesk:
    """Technical specialist casework desk."""

    def __init__(self, config: dict):
        self.config = SpecialistDeskState(**config)

    # -- helpers ---------------------------------------------------------
    def _err(self, code, message, field=None):
        return {"error": {"code": code, "message": message, "field": field}}

    def _now(self):
        return to_local(self.config.current_time)

    def _now_dt(self):
        return parse_instant(self.config.current_time)

    def _alloc(self, seq_name, prefix, taken=None):
        seq = getattr(self.config, seq_name) + 1
        reference = "%s-%04d" % (prefix, seq)
        while taken is not None and reference in taken:
            seq += 1
            reference = "%s-%04d" % (prefix, seq)
        setattr(self.config, seq_name, seq)
        return reference

    def _get_case(self, case_reference):
        if _blank(case_reference):
            return None, self._err(
                "missing_required_field", "case_reference is required.", "case_reference"
            )
        case = self.config.cases.get(case_reference)
        if case is None:
            return None, self._err(
                "unknown_case",
                "No case exists with reference %s." % case_reference,
                "case_reference",
            )
        return case, None

    def _case_for_ticket(self, ticket_number):
        matches = [
            case for case in self.config.cases.values() if case.ticket_number == ticket_number
        ]
        if not matches:
            return None
        matches.sort(key=lambda item: item.case_reference)
        return matches[-1]

    def _editable(self, case):
        return case.status in ("investigating", "returned_for_information", "resolution_draft")

    def _current_resolution(self, case):
        if case.current_resolution_reference is None:
            return None
        return self.config.resolutions.get(case.current_resolution_reference)

    def _event(self, case, event_type, reason=None, before=None, after=None):
        reference = self._alloc("event_seq", "CE", self.config.case_events)
        self.config.case_events[reference] = CaseEvent(
            event_reference=reference,
            case_reference=case.case_reference,
            ticket_number=case.ticket_number,
            event_type=event_type,
            occurred_at=self._now(),
            actor_ref=self.config.specialist_ref,
            reason=reason,
            before=dict(before or {}),
            after=dict(after or {}),
        )
        return reference

    # -- tools -----------------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Return the signed-in specialist identity, the desk clock, the working time zone and every closed catalog.

        Use this before any write so codes are chosen from the accepted values.

        Returns:
            The specialist identity, current_time (UTC), local_time in America/New_York, utc_offset, support hours and a catalogs object keyed by catalog name, each an array of {code, label}.
        """
        catalogs = {
            "root_cause_category": ROOT_CAUSE_CATEGORIES,
            "failure_mode": FAILURE_MODES,
            "disposition": DISPOSITIONS,
            "evidence_kind": EVIDENCE_KINDS,
            "evidence_source": EVIDENCE_SOURCES,
            "confidence": CONFIDENCES,
            "answer_verdict": ANSWER_VERDICTS,
            "part_source": PART_SOURCES,
            "part_verification_state": PART_VERIFICATION_STATES,
            "void_reason": PART_VOID_REASONS + EVIDENCE_VOID_REASONS,
            "supersede_reason": SUPERSEDE_REASONS,
            "withdrawal_reason": WITHDRAWAL_REASONS,
            "close_reason": CLOSE_REASONS,
            "note_type": NOTE_TYPES,
        }
        return {
            "specialist": {
                "specialist_ref": self.config.specialist_ref,
                "display_name": self.config.specialist_name,
                "desk": self.config.desk_name,
                "time_zone": self.config.time_zone,
                "support_hours": self.config.support_hours,
            },
            "current_time": self.config.current_time,
            "local_time": self._now(),
            "utc_offset": self.config.utc_offset,
            "catalogs": {
                name: [{"code": code, "label": label} for code, label in pairs]
                for name, pairs in catalogs.items()
            },
        }

    @tool
    def record_ticket_assignment(
        self,
        ticket_number: str,
        question: str,
        assigned_by_ref: str,
        account_ref: str,
        organization_ref: str,
        contact_ref: str,
        conversation_ref: str,
        cited_answer_versions: List[Dict[str, Union[str, int]]],
        priority_at_assignment: PriorityCode,
        ticket_subject: str,
        message_received_at: DateTimeStr,
    ) -> dict:
        """Receive a TicketBoard handoff for one ticket number and freeze the assigned question, peer references, cited answers and ticket snapshot.

        Preconditions: one non-closed assignment per ticket number; each cited entry carries answer_ref and an integer version_number of at least 1 (an empty array is allowed); message_received_at is an ISO-8601 instant with offset not later than the desk clock.

        Args:
            ticket_number: TicketBoard ticket identifier, for example TB-1042; stored opaquely.
            question: The technical question exactly as assigned.
            assigned_by_ref: Opaque reference of the queue lead or agent who assigned the ticket.
            account_ref: Opaque CustomerDirectory account reference.
            organization_ref: Opaque CustomerDirectory organization reference.
            contact_ref: Opaque CustomerDirectory contact reference for the named contact.
            conversation_ref: Opaque MailRoom conversation reference; reopen_case later requires the same value.
            cited_answer_versions: Array of {answer_ref, version_number} pairs cited by TicketBoard.
            priority_at_assignment: Frozen TicketBoard priority: urgent, high, normal or low.
            ticket_subject: Frozen TicketBoard subject snapshot.
            message_received_at: When the customer message arrived, ISO-8601 with offset.

        Returns:
            The created assignment object including assignment_reference, status received, the frozen snapshots and case_reference null; pass assignment_reference to open_specialist_case.
        """
        if _blank(ticket_number):
            return self._err(
                "missing_required_field", "ticket_number is required.", "ticket_number"
            )
        for name, value in (
            ("question", question),
            ("assigned_by_ref", assigned_by_ref),
            ("account_ref", account_ref),
            ("organization_ref", organization_ref),
            ("contact_ref", contact_ref),
            ("conversation_ref", conversation_ref),
            ("ticket_subject", ticket_subject),
        ):
            if _blank(value):
                return self._err(
                    "missing_required_field", "%s is required." % name, name
                )
        if priority_at_assignment not in PRIORITY_CODES:
            return self._err(
                "invalid_priority",
                "priority_at_assignment must be one of urgent, high, normal, low.",
                "priority_at_assignment",
            )
        if not isinstance(cited_answer_versions, list):
            return self._err(
                "invalid_cited_answer_version",
                "cited_answer_versions must be an array of {answer_ref, version_number} objects; pass an empty array when nothing was cited.",
                "cited_answer_versions",
            )
        parsed_citations = []
        for entry in cited_answer_versions:
            if not isinstance(entry, dict):
                return self._err(
                    "invalid_cited_answer_version",
                    "Each cited_answer_versions entry must be an object with answer_ref and version_number.",
                    "cited_answer_versions",
                )
            answer_ref = entry.get("answer_ref")
            version_number = entry.get("version_number")
            if _blank(answer_ref):
                return self._err(
                    "invalid_cited_answer_version",
                    "Each cited_answer_versions entry needs a non-empty answer_ref.",
                    "cited_answer_versions",
                )
            if not _is_int(version_number) or version_number < 1:
                return self._err(
                    "invalid_cited_answer_version",
                    "Each cited_answer_versions entry needs an integer version_number of at least 1.",
                    "cited_answer_versions",
                )
            parsed_citations.append(
                CitedAnswerVersion(answer_ref=answer_ref, version_number=version_number)
            )
        received = parse_instant(message_received_at)
        if received is None:
            return self._err(
                "invalid_timestamp",
                "message_received_at must be an ISO-8601 timestamp with an offset, for example 2026-07-20T09:52:00-04:00.",
                "message_received_at",
            )
        if received > self._now_dt():
            return self._err(
                "future_message_received_at",
                "message_received_at must not be later than the current instant %s."
                % self.config.current_time,
                "message_received_at",
            )
        for existing in self.config.assignments.values():
            if existing.ticket_number == ticket_number and existing.status != "closed":
                return self._err(
                    "duplicate_open_assignment",
                    "An open assignment already exists for ticket %s as %s; close that case before recording a new handoff."
                    % (ticket_number, existing.assignment_reference),
                    "ticket_number",
                )
        reference = self._alloc("assignment_seq", "ASG", self.config.assignments)
        assignment = SpecialistAssignment(
            assignment_reference=reference,
            ticket_number=ticket_number,
            status="received",
            assigned_by_ref=assigned_by_ref,
            specialist_ref=self.config.specialist_ref,
            question=question,
            account_ref=account_ref,
            organization_ref=organization_ref,
            contact_ref=contact_ref,
            conversation_ref=conversation_ref,
            cited_answer_versions=parsed_citations,
            priority_at_assignment=priority_at_assignment,
            ticket_subject=ticket_subject,
            message_received_at=message_received_at,
            received_at=self._now(),
            case_reference=None,
        )
        self.config.assignments[reference] = assignment
        return _assignment_public(assignment)

    @tool
    def list_assignments(
        self,
        status: Optional[AssignmentStatusCode] = None,
        ticket_number: Optional[str] = None,
        specialist_ref: Optional[str] = None,
        account_ref: Optional[str] = None,
        received_from: Optional[DateTimeStr] = None,
        received_to: Optional[DateTimeStr] = None,
        page: int = 1,
        per_page: int = 25,
    ) -> dict:
        """List incoming TicketBoard handoffs, newest first, filtered by status, ticket, specialist, account or arrival window.

        Args:
            status: Optional filter: received, case_opened, returned_for_information, resolution_issued or closed.
            ticket_number: Optional exact TicketBoard ticket number filter.
            specialist_ref: Optional specialist filter; only SP-01 exists, so any other value matches nothing.
            account_ref: Optional opaque CustomerDirectory account reference filter.
            received_from: Optional inclusive lower bound on received_at, ISO-8601 with offset.
            received_to: Optional inclusive upper bound on received_at, ISO-8601 with offset.
            page: 1-based page number, default 1.
            per_page: Rows per page, default 25, maximum 100.

        Returns:
            An object with assignments (the snapshot fields including question and cited_answer_versions), page, per_page and total; the array is empty when nothing matches.
        """
        if status is not None and status not in ASSIGNMENT_STATUS_CODES:
            return self._err(
                "invalid_filter_value",
                "status must be one of received, case_opened, returned_for_information, resolution_issued, closed.",
                "status",
            )
        if not _is_int(page) or page < 1:
            return self._err(
                "invalid_filter_value", "page must be an integer of at least 1.", "page"
            )
        if not _is_int(per_page) or per_page < 1 or per_page > 100:
            return self._err(
                "invalid_filter_value",
                "per_page must be an integer between 1 and 100.",
                "per_page",
            )
        lower = None
        if received_from is not None:
            lower = parse_instant(received_from)
            if lower is None:
                return self._err(
                    "invalid_filter_value",
                    "received_from must be an ISO-8601 timestamp with an offset.",
                    "received_from",
                )
        upper = None
        if received_to is not None:
            upper = parse_instant(received_to)
            if upper is None:
                return self._err(
                    "invalid_filter_value",
                    "received_to must be an ISO-8601 timestamp with an offset.",
                    "received_to",
                )
        rows = []
        for assignment in self.config.assignments.values():
            if status is not None and assignment.status != status:
                continue
            if ticket_number is not None and assignment.ticket_number != ticket_number:
                continue
            if specialist_ref is not None and assignment.specialist_ref != specialist_ref:
                continue
            if account_ref is not None and assignment.account_ref != account_ref:
                continue
            received = parse_instant(assignment.received_at)
            if lower is not None and (received is None or received < lower):
                continue
            if upper is not None and (received is None or received > upper):
                continue
            rows.append(assignment)
        rows.sort(key=lambda item: item.assignment_reference)
        rows.sort(
            key=lambda item: parse_instant(item.received_at) or datetime.min.replace(
                tzinfo=timezone.utc
            ),
            reverse=True,
        )
        total = len(rows)
        start = (page - 1) * per_page
        window = rows[start:start + per_page]
        return {
            "assignments": [_assignment_public(item) for item in window],
            "page": page,
            "per_page": per_page,
            "total": total,
        }

    @tool
    def open_specialist_case(
        self,
        assignment_reference: str,
        product_or_part_subject: str,
    ) -> dict:
        """Open the specialist's own casework file for one received assignment and mint the case reference later tools use.

        Preconditions: the assignment exists in status received and no case exists yet for it or for its ticket number.

        Args:
            assignment_reference: The assignment to open a case for (ASG-nnnn).
            product_or_part_subject: The product or part the case is about, as named in the assigned question or evidence; free text, since no product master is kept locally.

        Returns:
            The new case object with case_reference, status investigating, current_diagnosis_revision 0, current_resolution_reference null, opened_at and reopen_count 0.
        """
        if _blank(assignment_reference):
            return self._err(
                "missing_required_field",
                "assignment_reference is required.",
                "assignment_reference",
            )
        if _blank(product_or_part_subject):
            return self._err(
                "missing_required_field",
                "product_or_part_subject is required.",
                "product_or_part_subject",
            )
        assignment = self.config.assignments.get(assignment_reference)
        if assignment is None:
            return self._err(
                "unknown_assignment",
                "No assignment exists with reference %s; record the TicketBoard handoff first."
                % assignment_reference,
                "assignment_reference",
            )
        if assignment.status != "received":
            return self._err(
                "invalid_assignment_status",
                "Assignment %s is %s; only a received assignment can be opened."
                % (assignment_reference, assignment.status),
                "assignment_reference",
            )
        existing = self._case_for_ticket(assignment.ticket_number)
        if existing is not None:
            return self._err(
                "case_already_exists",
                "Case %s already exists for ticket %s."
                % (existing.case_reference, assignment.ticket_number),
                "assignment_reference",
            )
        reference = self._alloc("case_seq", "SC", self.config.cases)
        case = SpecialistCase(
            case_reference=reference,
            ticket_number=assignment.ticket_number,
            assignment_reference=assignment.assignment_reference,
            specialist_ref=self.config.specialist_ref,
            status="investigating",
            product_or_part_subject=product_or_part_subject,
            opened_at=self._now(),
        )
        self.config.cases[reference] = case
        assignment.case_reference = reference
        assignment.status = "case_opened"
        self._event(case, "case_opened", None, {}, {"status": case.status})
        return _case_public(case)

    @tool
    def record_diagnosis(
        self,
        case_reference: str,
        root_cause_category_code: RootCauseCode,
        failure_mode_code: FailureModeCode,
        summary: str,
        detail: str,
        confidence_code: ConfidenceCode,
        evidence_references: Optional[List[str]] = None,
    ) -> dict:
        """Append the next numbered diagnosis revision, superseding the previous one while keeping it readable.

        Preconditions: the case is editable (investigating, returned_for_information or resolution_draft); codes come from get_reference_data; every evidence reference names an active evidence item on this same case.

        Args:
            case_reference: The case being diagnosed (SC-nnnn).
            root_cause_category_code: Catalog code for the root cause category.
            failure_mode_code: Catalog code for the failure mode.
            summary: Short diagnosis headline.
            detail: Long-form technical reasoning; internal text never copied into a customer-safe resolution.
            confidence_code: confirmed, probable, possible or undetermined.
            evidence_references: Optional array of EV-nnnn references on this case that the revision relies on.

        Returns:
            The new revision with revision_number, the supersession links, recorded_at and case_status; the prior revision stays readable through get_case.
        """
        case, error = self._get_case(case_reference)
        if error:
            return error
        if not self._editable(case):
            return self._err(
                "case_not_editable",
                "Case %s is %s; a new diagnosis revision needs an editable case."
                % (case.case_reference, case.status),
                "case_reference",
            )
        if root_cause_category_code not in ROOT_CAUSE_CODES:
            return self._err(
                "invalid_catalog_code",
                "root_cause_category_code must be a catalog code from get_reference_data.",
                "root_cause_category_code",
            )
        if failure_mode_code not in FAILURE_MODE_CODES:
            return self._err(
                "invalid_catalog_code",
                "failure_mode_code must be a catalog code from get_reference_data.",
                "failure_mode_code",
            )
        if confidence_code not in CONFIDENCE_CODES:
            return self._err(
                "invalid_catalog_code",
                "confidence_code must be confirmed, probable, possible or undetermined.",
                "confidence_code",
            )
        if _blank(summary):
            return self._err(
                "missing_required_field", "summary is required.", "summary"
            )
        if _blank(detail):
            return self._err(
                "missing_required_field", "detail is required.", "detail"
            )
        refs = []
        if evidence_references is not None:
            if not isinstance(evidence_references, list):
                return self._err(
                    "unknown_evidence_reference",
                    "evidence_references must be an array of EV-nnnn references.",
                    "evidence_references",
                )
            for ref in evidence_references:
                if _blank(ref):
                    return self._err(
                        "unknown_evidence_reference",
                        "Each evidence reference must be a non-empty EV-nnnn string.",
                        "evidence_references",
                    )
                item = self.config.evidence_items.get(ref)
                if item is None:
                    return self._err(
                        "unknown_evidence_reference",
                        "Evidence %s does not exist on this desk." % ref,
                        "evidence_references",
                    )
                if item.case_reference != case.case_reference:
                    return self._err(
                        "evidence_from_other_case",
                        "Evidence %s belongs to case %s, not %s."
                        % (ref, item.case_reference, case.case_reference),
                        "evidence_references",
                    )
                if item.state != "active":
                    return self._err(
                        "void_evidence_reference",
                        "Evidence %s is void and cannot support a diagnosis revision." % ref,
                        "evidence_references",
                    )
                if ref not in refs:
                    refs.append(ref)
        prior = None
        for revision in self.config.diagnosis_revisions.values():
            if (
                revision.case_reference == case.case_reference
                and revision.revision_number == case.current_diagnosis_revision
            ):
                prior = revision
                break
        number = case.current_diagnosis_revision + 1
        reference = "%s-R%02d" % (case.case_reference, number)
        revision = DiagnosisRevision(
            revision_reference=reference,
            case_reference=case.case_reference,
            revision_number=number,
            root_cause_category_code=root_cause_category_code,
            failure_mode_code=failure_mode_code,
            summary=summary,
            detail=detail,
            confidence_code=confidence_code,
            evidence_references=refs,
            supersedes_revision=prior.revision_number if prior is not None else None,
            superseded_by_revision=None,
            recorded_at=self._now(),
            recorded_by=self.config.specialist_ref,
        )
        before = {"current_diagnosis_revision": str(case.current_diagnosis_revision)}
        if prior is not None:
            prior.superseded_by_revision = number
        self.config.diagnosis_revisions[reference] = revision
        case.current_diagnosis_revision = number
        case.new_diagnosis_required = False
        self._event(
            case,
            "diagnosis_recorded",
            None,
            before,
            {"current_diagnosis_revision": str(number)},
        )
        result = _revision_public(revision, case.current_diagnosis_revision)
        result.pop("current", None)
        result["case_status"] = case.status
        return result

    @tool
    def record_affected_parts(
        self,
        case_reference: str,
        part_number: str,
        quantity_affected: int,
        source_code: PartSourceCode,
        description: Optional[str] = None,
        serial_numbers: Optional[List[str]] = None,
        serial_range: Optional[Dict[str, str]] = None,
        batch_lot_code: Optional[str] = None,
        manufacturing_date: Optional[DateStr] = None,
        verification_state: PartVerificationCode = "reported",
        supersedes_part_record_reference: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Add the part number and traceability facts implicated by the case, or correct an earlier record by superseding it.

        Preconditions: the case is editable; part_number is non-empty; at least one of serial_numbers, serial_range {from,to} or batch_lot_code is supplied; quantity_affected is an integer of at least 0; a supersession names an active record on this same case and carries reason_note.

        Args:
            case_reference: The case the part facts belong to (SC-nnnn).
            part_number: Part number implicated, as reported or read from the sample or production record.
            quantity_affected: Units implicated, integer 0 or greater.
            source_code: customer_reported, returned_sample, production_record or supplier_record.
            description: Optional short description of the part or kit.
            serial_numbers: Optional array of individual serial strings.
            serial_range: Optional inclusive range object {from, to} of serial strings.
            batch_lot_code: Optional batch or lot code.
            manufacturing_date: Optional manufacturing date as YYYY-MM-DD.
            verification_state: reported, verified or rejected; defaults to reported.
            supersedes_part_record_reference: Optional AP-nnnn of an active record on this case that this record replaces.
            reason_note: Reason for the correction; required when superseding.

        Returns:
            The part record with part_record_reference, the traceability facts, state active and any supersession link; active records feed the next resolution's affected-parts summary.
        """
        case, error = self._get_case(case_reference)
        if error:
            return error
        if not self._editable(case):
            return self._err(
                "case_not_editable",
                "Case %s is %s; part facts need an editable case."
                % (case.case_reference, case.status),
                "case_reference",
            )
        if _blank(part_number):
            return self._err(
                "missing_required_field", "part_number is required.", "part_number"
            )
        if description is not None and not isinstance(description, str):
            return self._err(
                "invalid_field_type",
                "description must be a string or null.",
                "description",
            )
        if reason_note is not None and not isinstance(reason_note, str):
            return self._err(
                "invalid_field_type",
                "reason_note must be a string or null.",
                "reason_note",
            )
        serials = None
        if serial_numbers is not None:
            if not isinstance(serial_numbers, list):
                return self._err(
                    "no_traceability_key",
                    "serial_numbers must be an array of serial strings.",
                    "serial_numbers",
                )
            cleaned = []
            for serial in serial_numbers:
                if _blank(serial):
                    return self._err(
                        "no_traceability_key",
                        "serial_numbers entries must be non-empty strings.",
                        "serial_numbers",
                    )
                cleaned.append(serial)
            serials = cleaned or None
        parsed_range = None
        if serial_range is not None:
            if not isinstance(serial_range, dict):
                return self._err(
                    "no_traceability_key",
                    "serial_range must be an object {from, to}.",
                    "serial_range",
                )
            low = serial_range.get("from")
            high = serial_range.get("to")
            if _blank(low) or _blank(high):
                return self._err(
                    "no_traceability_key",
                    "serial_range needs non-empty from and to values.",
                    "serial_range",
                )
            parsed_range = SerialRange(from_=low, to_=high)
        if _blank(batch_lot_code):
            batch_lot_code = None
        if serials is None and parsed_range is None and batch_lot_code is None:
            return self._err(
                "no_traceability_key",
                "Provide serial_numbers, serial_range or batch_lot_code.",
                "batch_lot_code",
            )
        if not _is_int(quantity_affected) or quantity_affected < 0:
            return self._err(
                "invalid_quantity",
                "quantity_affected must be an integer of at least 0.",
                "quantity_affected",
            )
        if source_code not in PART_SOURCE_CODES:
            return self._err(
                "invalid_catalog_code",
                "source_code must be customer_reported, returned_sample, production_record or supplier_record.",
                "source_code",
            )
        if verification_state not in PART_VERIFICATION_CODES:
            return self._err(
                "invalid_catalog_code",
                "verification_state must be reported, verified or rejected.",
                "verification_state",
            )
        mfg_date = None
        if manufacturing_date is not None:
            parsed_date = parse_calendar_date(manufacturing_date)
            if parsed_date is None:
                return self._err(
                    "malformed_manufacturing_date",
                    "manufacturing_date must be a calendar date in YYYY-MM-DD form, for example 2026-05-14.",
                    "manufacturing_date",
                )
            mfg_date = parsed_date.isoformat()
        superseded_record = None
        if supersedes_part_record_reference is not None:
            superseded_record = self.config.part_records.get(
                supersedes_part_record_reference
            )
            if (
                superseded_record is None
                or superseded_record.case_reference != case.case_reference
            ):
                return self._err(
                    "unknown_part_record",
                    "Part record %s does not exist on case %s."
                    % (supersedes_part_record_reference, case.case_reference),
                    "supersedes_part_record_reference",
                )
            if superseded_record.state != "active":
                return self._err(
                    "unknown_part_record",
                    "Part record %s is %s and cannot be superseded again."
                    % (supersedes_part_record_reference, superseded_record.state),
                    "supersedes_part_record_reference",
                )
            if _blank(reason_note):
                return self._err(
                    "missing_reason_note",
                    "reason_note is required when superseding part record %s."
                    % supersedes_part_record_reference,
                    "reason_note",
                )
        reference = self._alloc("part_seq", "AP", self.config.part_records)
        record = AffectedPartRecord(
            part_record_reference=reference,
            case_reference=case.case_reference,
            part_number=part_number,
            description=description,
            serial_numbers=serials,
            serial_range=parsed_range,
            batch_lot_code=batch_lot_code,
            manufacturing_date=mfg_date,
            quantity_affected=quantity_affected,
            source_code=source_code,
            verification_state=verification_state,
            state="active",
            supersedes_part_record_reference=supersedes_part_record_reference,
            superseded_by=None,
            void_reason_code=None,
            reason_note=reason_note,
            recorded_at=self._now(),
        )
        if superseded_record is not None:
            superseded_record.state = "superseded"
            superseded_record.superseded_by = reference
        self.config.part_records[reference] = record
        self._event(
            case,
            "parts_recorded",
            reason_note,
            {},
            {"part_record_reference": reference, "state": "active"},
        )
        return _part_public(record)

    @tool
    def void_affected_parts(
        self,
        case_reference: str,
        part_record_reference: str,
        void_reason_code: PartVoidReasonCode,
        reason_note: str,
    ) -> dict:
        """Retire an affected-part record that is wrong or out of scope, keeping it readable as void.

        Preconditions: the record exists on this case and is active; the case is editable; the record is not frozen into the case's current issued resolution, which must be withdrawn or superseded first.

        Args:
            case_reference: The case owning the record (SC-nnnn).
            part_record_reference: The active record to retire (AP-nnnn).
            void_reason_code: incorrect_data, wrong_part_scope, superseded_by_new_evidence or not_affected.
            reason_note: Explanation of why the record is retired.

        Returns:
            The retired record with state void, void_reason_code, reason_note, voided_at and case_status; the record stays readable through get_case.
        """
        case, error = self._get_case(case_reference)
        if error:
            return error
        if not self._editable(case):
            return self._err(
                "case_not_editable",
                "Case %s is %s; part records can only be voided on an editable case."
                % (case.case_reference, case.status),
                "case_reference",
            )
        record = self.config.part_records.get(part_record_reference)
        if record is None or record.case_reference != case.case_reference:
            return self._err(
                "unknown_part_record",
                "Part record %s does not exist on case %s."
                % (part_record_reference, case.case_reference),
                "part_record_reference",
            )
        if record.state != "active":
            return self._err(
                "part_record_not_active",
                "Part record %s is %s, not active."
                % (part_record_reference, record.state),
                "part_record_reference",
            )
        if void_reason_code not in PART_VOID_CODES:
            return self._err(
                "invalid_catalog_code",
                "void_reason_code must be incorrect_data, wrong_part_scope, superseded_by_new_evidence or not_affected.",
                "void_reason_code",
            )
        if _blank(reason_note):
            return self._err(
                "missing_reason_note",
                "reason_note is required when voiding a part record.",
                "reason_note",
            )
        current = self._current_resolution(case)
        if current is not None and part_record_reference in current.affected_part_records:
            return self._err(
                "part_record_in_issued_resolution",
                "%s is cited by issued resolution %s; withdraw or supersede that resolution first."
                % (part_record_reference, current.resolution_reference),
                "part_record_reference",
            )
        record.state = "void"
        record.void_reason_code = void_reason_code
        record.reason_note = reason_note
        self._event(
            case,
            "parts_voided",
            reason_note,
            {"state": "active"},
            {"part_record_reference": part_record_reference, "state": "void"},
        )
        return {
            "part_record_reference": record.part_record_reference,
            "case_reference": record.case_reference,
            "part_number": record.part_number,
            "batch_lot_code": record.batch_lot_code,
            "state": record.state,
            "void_reason_code": record.void_reason_code,
            "reason_note": record.reason_note,
            "voided_at": self._now(),
            "case_status": case.status,
        }

    @tool
    def add_evidence(
        self,
        case_reference: str,
        kind_code: EvidenceKindCode,
        description: str,
        source_code: EvidenceSourceCode,
        received_at: DateTimeStr,
        captured_at: Optional[DateTimeStr] = None,
        attachment_reference: Optional[str] = None,
        checksum_sha256: Optional[str] = None,
    ) -> dict:
        """Append an immutable evidence item to a case so diagnosis revisions can cite it and a resolution can rest on it.

        Preconditions: the case is editable; codes come from get_reference_data; received_at and captured_at are ISO-8601 instants with offset that are not later than the desk clock, and captured_at is not after received_at; a supplied checksum is 64 lowercase hex characters.

        Args:
            case_reference: The case the evidence belongs to (SC-nnnn).
            kind_code: photo, inspection_record, test_report, lab_analysis, returned_sample, production_trace or customer_statement.
            description: What the evidence shows; internal text never copied into a customer-safe resolution.
            source_code: customer, agent_relay, warehouse, lab or production.
            received_at: When the specialist received the evidence, ISO-8601 with offset.
            captured_at: Optional capture time at the source, ISO-8601 with offset.
            attachment_reference: Optional opaque attachment handle from another system.
            checksum_sha256: Optional 64 lowercase hex character SHA-256 checksum.

        Returns:
            The stored evidence item with evidence_reference, state active and recorded_at; cite evidence_reference from record_diagnosis.
        """
        case, error = self._get_case(case_reference)
        if error:
            return error
        if not self._editable(case):
            return self._err(
                "case_not_editable",
                "Case %s is %s; evidence can only be added to an editable case."
                % (case.case_reference, case.status),
                "case_reference",
            )
        if kind_code not in EVIDENCE_KIND_CODES:
            return self._err(
                "invalid_catalog_code",
                "kind_code must be a catalog code from get_reference_data.",
                "kind_code",
            )
        if source_code not in EVIDENCE_SOURCE_CODES:
            return self._err(
                "invalid_catalog_code",
                "source_code must be customer, agent_relay, warehouse, lab or production.",
                "source_code",
            )
        if _blank(description):
            return self._err(
                "missing_required_field", "description is required.", "description"
            )
        received = parse_instant(received_at)
        if received is None:
            return self._err(
                "invalid_timestamp",
                "received_at must be an ISO-8601 timestamp with an offset.",
                "received_at",
            )
        now = self._now_dt()
        if received > now:
            return self._err(
                "future_timestamp",
                "received_at must not be later than the current instant %s."
                % self.config.current_time,
                "received_at",
            )
        captured = None
        if captured_at is not None:
            captured = parse_instant(captured_at)
            if captured is None:
                return self._err(
                    "invalid_timestamp",
                    "captured_at must be an ISO-8601 timestamp with an offset.",
                    "captured_at",
                )
            if captured > now:
                return self._err(
                    "future_timestamp",
                    "captured_at must not be later than the current instant %s."
                    % self.config.current_time,
                    "captured_at",
                )
            if captured > received:
                return self._err(
                    "captured_after_received",
                    "captured_at must not be after received_at.",
                    "captured_at",
                )
        if attachment_reference is not None and not isinstance(attachment_reference, str):
            return self._err(
                "invalid_field_type",
                "attachment_reference must be a string or null.",
                "attachment_reference",
            )
        if checksum_sha256 is not None and (
            not isinstance(checksum_sha256, str) or not SHA256_RE.match(checksum_sha256)
        ):
            return self._err(
                "malformed_checksum",
                "checksum_sha256 must be exactly 64 lowercase hexadecimal characters.",
                "checksum_sha256",
            )
        reference = self._alloc("evidence_seq", "EV", self.config.evidence_items)
        item = EvidenceItem(
            evidence_reference=reference,
            case_reference=case.case_reference,
            kind_code=kind_code,
            description=description,
            source_code=source_code,
            captured_at=captured_at,
            received_at=received_at,
            attachment_reference=attachment_reference,
            checksum_sha256=checksum_sha256,
            state="active",
            recorded_at=self._now(),
        )
        self.config.evidence_items[reference] = item
        self._event(
            case,
            "evidence_added",
            None,
            {},
            {"evidence_reference": reference, "state": "active"},
        )
        return _evidence_public(item)

    @tool
    def void_evidence(
        self,
        case_reference: str,
        evidence_reference: str,
        void_reason_code: EvidenceVoidReasonCode,
        void_note: str,
    ) -> dict:
        """Retire a wrong, duplicate or mis-attributed evidence item with a reason, keeping it readable as void.

        Preconditions: the item exists on this case and is active; the case is editable; the item is not cited by the diagnosis revision behind the case's current issued resolution, which must be withdrawn or superseded first.

        Args:
            case_reference: The case owning the evidence (SC-nnnn).
            evidence_reference: The active evidence item to retire (EV-nnnn).
            void_reason_code: evidence_misattributed, incorrect_data, duplicate_evidence, superseded_by_new_evidence or not_relevant.
            void_note: Explanation of the void.

        Returns:
            The retired item with state void, void_reason_code, void_note, voided_at and case_status; the item stays readable through get_case.
        """
        case, error = self._get_case(case_reference)
        if error:
            return error
        if not self._editable(case):
            return self._err(
                "case_not_editable",
                "Case %s is %s; evidence can only be voided on an editable case."
                % (case.case_reference, case.status),
                "case_reference",
            )
        item = self.config.evidence_items.get(evidence_reference)
        if item is None or item.case_reference != case.case_reference:
            return self._err(
                "unknown_evidence",
                "Evidence %s does not exist on case %s."
                % (evidence_reference, case.case_reference),
                "evidence_reference",
            )
        if item.state != "active":
            return self._err(
                "evidence_not_active",
                "Evidence %s is already void." % evidence_reference,
                "evidence_reference",
            )
        if void_reason_code not in EVIDENCE_VOID_CODES:
            return self._err(
                "invalid_catalog_code",
                "void_reason_code must be evidence_misattributed, incorrect_data, duplicate_evidence, superseded_by_new_evidence or not_relevant.",
                "void_reason_code",
            )
        if _blank(void_note):
            return self._err(
                "missing_required_field",
                "void_note is required when voiding evidence.",
                "void_note",
            )
        current = self._current_resolution(case)
        if current is not None:
            for revision in self.config.diagnosis_revisions.values():
                if (
                    revision.case_reference == case.case_reference
                    and revision.revision_number == current.diagnosis_revision
                    and evidence_reference in revision.evidence_references
                ):
                    return self._err(
                        "evidence_in_issued_resolution",
                        "%s supports the diagnosis behind issued resolution %s; withdraw or supersede it before voiding this evidence."
                        % (evidence_reference, current.resolution_reference),
                        "evidence_reference",
                    )
        item.state = "void"
        item.void_reason_code = void_reason_code
        item.void_note = void_note
        self._event(
            case,
            "evidence_voided",
            void_note,
            {"state": "active"},
            {"evidence_reference": evidence_reference, "state": "void"},
        )
        return {
            "evidence_reference": item.evidence_reference,
            "case_reference": item.case_reference,
            "kind_code": item.kind_code,
            "state": item.state,
            "void_reason_code": item.void_reason_code,
            "void_note": item.void_note,
            "voided_at": self._now(),
            "case_status": case.status,
        }

    @tool
    def add_private_note(
        self,
        case_reference: str,
        note_type_code: NoteTypeCode,
        body: str,
    ) -> dict:
        """Record internal-only specialist commentary that never reaches the customer or the resolution text.

        Preconditions: the case is not closed. A priority_recommendation note is advice only: it changes no ticket priority, owner, status or deadline.

        Args:
            case_reference: The case the note belongs to (SC-nnnn).
            note_type_code: working_note, priority_recommendation, escalation_advice, customer_safe_guidance or evidence_gap.
            body: The note text; internal only and never copied into a resolution.

        Returns:
            The stored note with note_reference, author_ref SP-01, created_at and visibility internal; readable through get_case only.
        """
        case, error = self._get_case(case_reference)
        if error:
            return error
        if case.status == "closed":
            return self._err(
                "case_closed",
                "Case %s is closed; reopen it before adding notes." % case.case_reference,
                "case_reference",
            )
        if note_type_code not in NOTE_TYPE_CODES:
            return self._err(
                "invalid_catalog_code",
                "note_type_code must be a catalog code from get_reference_data.",
                "note_type_code",
            )
        if _blank(body):
            return self._err("missing_required_field", "body is required.", "body")
        reference = self._alloc("note_seq", "PN", self.config.private_notes)
        note = PrivateNote(
            note_reference=reference,
            case_reference=case.case_reference,
            note_type_code=note_type_code,
            body=body,
            author_ref=self.config.specialist_ref,
            created_at=self._now(),
            visibility="internal",
        )
        self.config.private_notes[reference] = note
        self._event(
            case,
            "note_added",
            note_type_code,
            {},
            {"note_reference": reference, "visibility": "internal"},
        )
        return _note_public(note)

    @tool
    def assess_cited_answer(
        self,
        case_reference: str,
        answer_ref: str,
        version_number: int,
        verdict_code: AnswerVerdictCode,
        applicability_note: str,
    ) -> dict:
        """Record the specialist's verdict on one published AnswerLibrary version that TicketBoard cited on the assignment.

        Preconditions: the case is editable; the pair {answer_ref, version_number} appears in the assignment's cited_answer_versions, so a citation cannot be widened locally; a later assessment of the same pair supersedes the earlier one rather than editing it.

        Args:
            case_reference: The case being worked (SC-nnnn).
            answer_ref: AnswerLibrary answer reference exactly as cited on the assignment.
            version_number: AnswerLibrary version number exactly as cited on the assignment, at least 1.
            verdict_code: applicable, partially_applicable, not_applicable, superseded or unable_to_verify.
            applicability_note: Why this verdict was reached.

        Returns:
            The current assessment with assessment_reference, state current, any supersedes_assessment_reference and recorded_at; the superseded verdict stays readable through get_case.
        """
        case, error = self._get_case(case_reference)
        if error:
            return error
        if not self._editable(case):
            return self._err(
                "case_not_editable",
                "Case %s is %s; cited answers can only be assessed on an editable case."
                % (case.case_reference, case.status),
                "case_reference",
            )
        if _blank(answer_ref):
            return self._err(
                "missing_required_field", "answer_ref is required.", "answer_ref"
            )
        if not _is_int(version_number) or version_number < 1:
            return self._err(
                "invalid_cited_answer_version",
                "version_number must be an integer of at least 1.",
                "version_number",
            )
        if verdict_code not in ANSWER_VERDICT_CODES:
            return self._err(
                "invalid_catalog_code",
                "verdict_code must be a catalog code from get_reference_data.",
                "verdict_code",
            )
        if _blank(applicability_note):
            return self._err(
                "missing_required_field",
                "applicability_note is required.",
                "applicability_note",
            )
        assignment = self.config.assignments.get(case.assignment_reference)
        cited = False
        if assignment is not None:
            for entry in assignment.cited_answer_versions:
                if entry.answer_ref == answer_ref and entry.version_number == version_number:
                    cited = True
                    break
        if not cited:
            return self._err(
                "uncited_answer_version",
                "Answer %s version %d was not cited on assignment %s; only cited versions may be assessed."
                % (answer_ref, version_number, case.assignment_reference),
                "version_number",
            )
        prior = None
        for assessment in self.config.answer_assessments.values():
            if (
                assessment.case_reference == case.case_reference
                and assessment.answer_ref == answer_ref
                and assessment.version_number == version_number
                and assessment.state == "current"
            ):
                prior = assessment
                break
        reference = self._alloc(
            "assessment_seq", "AA", self.config.answer_assessments
        )
        assessment = AnswerAssessment(
            assessment_reference=reference,
            case_reference=case.case_reference,
            answer_ref=answer_ref,
            version_number=version_number,
            verdict_code=verdict_code,
            applicability_note=applicability_note,
            state="current",
            supersedes_assessment_reference=(
                prior.assessment_reference if prior is not None else None
            ),
            superseded_by_assessment_reference=None,
            recorded_at=self._now(),
            recorded_by=self.config.specialist_ref,
        )
        if prior is not None:
            prior.state = "superseded"
            prior.superseded_by_assessment_reference = reference
        self.config.answer_assessments[reference] = assessment
        self._event(
            case,
            "answer_assessed",
            verdict_code,
            {},
            {
                "assessment_reference": reference,
                "answer_ref": answer_ref,
                "verdict_code": verdict_code,
            },
        )
        return _assessment_public(assessment)

    @tool
    def save_resolution_draft(
        self,
        case_reference: str,
        customer_safe_summary: str,
        customer_safe_steps: List[str],
        disposition_code: DispositionCode,
        diagnosis_revision: int,
        limitations_note: Optional[str] = None,
    ) -> dict:
        """Write or replace the case's single internal draft of the customer-safe resolution before it is frozen as a numbered version.

        Preconditions: the case is editable and has a diagnosis revision; diagnosis_revision equals the case's current revision; customer_safe_steps holds at least one non-empty string. The draft is never returned by get_resolution.

        Args:
            case_reference: The case the draft belongs to (SC-nnnn).
            customer_safe_summary: Short customer-facing summary; no internal evidence, private-note or diagnosis-detail text.
            customer_safe_steps: Ordered array of one or more customer-facing instruction strings.
            disposition_code: replacement_no_charge, repair_kit_supplied, field_correction_instruction, return_for_credit, credit_only, no_fault_found_explanation or escalate_to_engineering; a code only, with no amount.
            diagnosis_revision: The diagnosis revision number the wording rests on; must equal the case's current revision.
            limitations_note: Optional customer-safe caveats; required at issue time when a current answer verdict is not_applicable, superseded or unable_to_verify.

        Returns:
            The draft with status draft, resolution_reference null, the saved wording, diagnosis_revision and case_status resolution_draft; pass case_reference to issue_resolution.
        """
        case, error = self._get_case(case_reference)
        if error:
            return error
        if not self._editable(case):
            return self._err(
                "case_not_editable",
                "Case %s is %s; a resolution draft needs an editable case."
                % (case.case_reference, case.status),
                "case_reference",
            )
        if case.current_diagnosis_revision < 1:
            return self._err(
                "no_diagnosis_recorded",
                "Case %s has no diagnosis revision yet; record a diagnosis before drafting a resolution."
                % case.case_reference,
                "case_reference",
            )
        if not _is_int(diagnosis_revision):
            return self._err(
                "diagnosis_revision_stale",
                "diagnosis_revision must be an integer revision number.",
                "diagnosis_revision",
            )
        if diagnosis_revision != case.current_diagnosis_revision:
            return self._err(
                "diagnosis_revision_stale",
                "Revision %d is no longer current; the case is on revision %d."
                % (diagnosis_revision, case.current_diagnosis_revision),
                "diagnosis_revision",
            )
        if _blank(customer_safe_summary):
            return self._err(
                "missing_required_field",
                "customer_safe_summary is required.",
                "customer_safe_summary",
            )
        steps = []
        if not isinstance(customer_safe_steps, list) or not customer_safe_steps:
            return self._err(
                "empty_customer_safe_steps",
                "customer_safe_steps must be an array with at least one non-empty instruction.",
                "customer_safe_steps",
            )
        for step in customer_safe_steps:
            if _blank(step):
                return self._err(
                    "empty_customer_safe_steps",
                    "customer_safe_steps entries must be non-empty strings.",
                    "customer_safe_steps",
                )
            steps.append(step)
        if disposition_code not in DISPOSITION_CODES:
            return self._err(
                "invalid_catalog_code",
                "disposition_code must be a catalog code from get_reference_data.",
                "disposition_code",
            )
        if limitations_note is not None and not isinstance(limitations_note, str):
            return self._err(
                "invalid_field_type",
                "limitations_note must be a string or null.",
                "limitations_note",
            )
        draft = ResolutionDraft(
            case_reference=case.case_reference,
            ticket_number=case.ticket_number,
            customer_safe_summary=customer_safe_summary,
            customer_safe_steps=steps,
            limitations_note=limitations_note,
            disposition_code=disposition_code,
            diagnosis_revision=diagnosis_revision,
            saved_at=self._now(),
        )
        before = {"status": case.status}
        self.config.resolution_drafts[case.case_reference] = draft
        case.status = "resolution_draft"
        self._event(
            case,
            "draft_saved",
            None,
            before,
            {"status": case.status, "diagnosis_revision": str(diagnosis_revision)},
        )
        result = _draft_public(draft)
        result["case_status"] = case.status
        return result

    @tool
    def issue_resolution(
        self,
        case_reference: str,
        affected_parts_not_identified: bool = False,
        supersedes_resolution_reference: Optional[str] = None,
        reason_code: Optional[
            Literal[
                "new_evidence",
                "incorrect_customer_wording",
                "wrong_part_scope",
                "answer_version_changed",
                "technical_correction",
            ]
        ] = None,
    ) -> dict:
        """Freeze the saved draft as the next numbered, immutable, customer-safe resolution the agent retrieves by ticket number.

        Preconditions: a draft exists on the case; the case is editable and carries at least one diagnosis revision and one active evidence item; no outstanding information request and no pending post-reopen diagnosis; the draft revision is still current; active affected-part records exist unless affected_parts_not_identified is declared; a limitations note is present when a current answer verdict is not_applicable, superseded or unable_to_verify; when a current issued version exists it must be named for supersession with a reason_code, and it must be omitted when none exists. Issuing sends nothing: MailRoom owns the outbound message and delivery receipt.

        Args:
            case_reference: The case whose draft is being issued (SC-nnnn).
            affected_parts_not_identified: Declare that no affected part or batch could be identified; accepted only when the case has no active affected-part record. Defaults to false.
            supersedes_resolution_reference: Optional RS-nnnn of the case's current issued version that this version replaces.
            reason_code: Supersession reason, required with supersedes_resolution_reference: new_evidence, incorrect_customer_wording, wrong_part_scope, answer_version_changed or technical_correction.

        Returns:
            The issued version with resolution_reference, version_number, ticket_number, issued_at, the customer-safe text, affected_parts_summary and case_status resolution_issued; cite these in MailRoom and TicketBoard.
        """
        case, error = self._get_case(case_reference)
        if error:
            return error
        if case.status == "closed":
            return self._err(
                "case_closed",
                "Case %s is closed; reopen it before issuing a resolution."
                % case.case_reference,
                "case_reference",
            )
        if reason_code is not None and reason_code not in SUPERSEDE_REASON_CODES:
            return self._err(
                "invalid_catalog_code",
                "reason_code must be new_evidence, incorrect_customer_wording, wrong_part_scope, answer_version_changed or technical_correction.",
                "reason_code",
            )
        if not isinstance(affected_parts_not_identified, bool):
            return self._err(
                "invalid_boolean",
                "affected_parts_not_identified must be true or false.",
                "affected_parts_not_identified",
            )
        draft = self.config.resolution_drafts.get(case.case_reference)
        if draft is None:
            return self._err(
                "no_draft",
                "Case %s has no saved resolution draft; call save_resolution_draft first."
                % case.case_reference,
                "case_reference",
            )
        if not self._editable(case):
            return self._err(
                "case_not_editable",
                "Case %s is %s; a new version needs an editable case."
                % (case.case_reference, case.status),
                "case_reference",
            )
        if case.outstanding_information_request is not None:
            return self._err(
                "information_request_outstanding",
                "Case %s is waiting on information from the agent; reopen the case on new evidence before issuing."
                % case.case_reference,
                "case_reference",
            )
        if case.new_diagnosis_required:
            return self._err(
                "new_diagnosis_required",
                "Case %s was reopened; record a new diagnosis revision before issuing a resolution."
                % case.case_reference,
                "case_reference",
            )
        if case.current_diagnosis_revision < 1:
            return self._err(
                "no_diagnosis_recorded",
                "A resolution requires at least one diagnosis revision.",
                "case_reference",
            )
        if draft.diagnosis_revision != case.current_diagnosis_revision:
            return self._err(
                "diagnosis_revision_stale",
                "The draft rests on revision %d but the case is on revision %d; save the draft again."
                % (draft.diagnosis_revision, case.current_diagnosis_revision),
                "case_reference",
            )
        active_evidence = [
            item
            for item in self.config.evidence_items.values()
            if item.case_reference == case.case_reference and item.state == "active"
        ]
        if not active_evidence:
            return self._err(
                "no_active_evidence",
                "A resolution requires at least one active evidence item on the case.",
                "case_reference",
            )
        active_parts = [
            record
            for record in self.config.part_records.values()
            if record.case_reference == case.case_reference and record.state == "active"
        ]
        if affected_parts_not_identified and active_parts:
            return self._err(
                "affected_parts_present",
                "Case %s has active affected-part records, so affected_parts_not_identified cannot be declared."
                % case.case_reference,
                "affected_parts_not_identified",
            )
        if not affected_parts_not_identified and not active_parts:
            return self._err(
                "no_affected_parts",
                "Record affected part, serial or batch facts, or declare affected_parts_not_identified.",
                "case_reference",
            )
        flagged = False
        for assessment in self.config.answer_assessments.values():
            if assessment.case_reference != case.case_reference:
                continue
            if assessment.state != "current":
                continue
            if assessment.verdict_code in (
                "not_applicable",
                "superseded",
                "unable_to_verify",
            ):
                flagged = True
                break
        if flagged and _blank(draft.limitations_note):
            return self._err(
                "missing_limitations_note",
                "A current cited-answer verdict is not_applicable, superseded or unable_to_verify; record a customer-safe limitations_note in the draft.",
                "limitations_note",
            )
        current = self._current_resolution(case)
        if current is not None:
            if _blank(supersedes_resolution_reference):
                return self._err(
                    "supersession_required",
                    "Case %s has current issued resolution %s; name it in supersedes_resolution_reference with a reason_code."
                    % (case.case_reference, current.resolution_reference),
                    "supersedes_resolution_reference",
                )
            if supersedes_resolution_reference != current.resolution_reference:
                return self._err(
                    "not_current_resolution",
                    "%s is not the current issued resolution for case %s (%s)."
                    % (
                        supersedes_resolution_reference,
                        case.case_reference,
                        current.resolution_reference,
                    ),
                    "supersedes_resolution_reference",
                )
            if reason_code not in SUPERSEDE_REASON_CODES:
                return self._err(
                    "invalid_catalog_code",
                    "reason_code is required when superseding: new_evidence, incorrect_customer_wording, wrong_part_scope, answer_version_changed or technical_correction.",
                    "reason_code",
                )
        else:
            if not _blank(supersedes_resolution_reference):
                return self._err(
                    "supersession_not_applicable",
                    "Case %s has no current issued resolution to supersede."
                    % case.case_reference,
                    "supersedes_resolution_reference",
                )
        version = 0
        for resolution in self.config.resolutions.values():
            if resolution.case_reference == case.case_reference:
                version = max(version, resolution.version_number)
        version += 1
        reference = self._alloc("resolution_seq", "RS", self.config.resolutions)
        summary = _parts_summary(active_parts)
        resolution = ResolutionVersion(
            resolution_reference=reference,
            case_reference=case.case_reference,
            ticket_number=case.ticket_number,
            version_number=version,
            customer_safe_summary=draft.customer_safe_summary,
            customer_safe_steps=list(draft.customer_safe_steps),
            limitations_note=draft.limitations_note,
            disposition_code=draft.disposition_code,
            diagnosis_revision=draft.diagnosis_revision,
            affected_parts_summary=summary,
            affected_part_records=[
                record.part_record_reference
                for record in sorted(
                    active_parts, key=lambda item: item.part_record_reference
                )
            ],
            affected_parts_not_identified=bool(affected_parts_not_identified),
            status="issued",
            issued_at=self._now(),
            issued_by=self.config.specialist_ref,
            supersedes_resolution_reference=(
                current.resolution_reference if current is not None else None
            ),
            supersedes_reason_code=(reason_code if current is not None else None),
            superseded_by_resolution_reference=None,
        )
        before = {"status": case.status}
        if current is not None:
            current.status = "superseded"
            current.superseded_by_resolution_reference = reference
        self.config.resolutions[reference] = resolution
        del self.config.resolution_drafts[case.case_reference]
        case.current_resolution_reference = reference
        case.status = "resolution_issued"
        case.new_diagnosis_required = False
        assignment = self.config.assignments.get(case.assignment_reference)
        if assignment is not None:
            assignment.status = "resolution_issued"
        self._event(
            case,
            "resolution_issued",
            reason_code,
            before,
            {
                "status": case.status,
                "resolution_reference": reference,
                "version_number": str(version),
            },
        )
        result = _resolution_public(resolution)
        result["case_status"] = case.status
        result["assignment_status"] = assignment.status if assignment is not None else None
        return result

    @tool
    def withdraw_resolution(
        self,
        resolution_reference: str,
        withdrawal_reason_code: WithdrawalReasonCode,
        withdrawal_note: str,
    ) -> dict:
        """Stop the case's current issued resolution from being cited, returning the case to investigation while the withdrawn version stays readable.

        Preconditions: the reference names an issued version that is the case's current resolution; the case is not closed.

        Args:
            resolution_reference: The issued version to withdraw (RS-nnnn); must be the case's current issued version.
            withdrawal_reason_code: incorrect_technical_advice, unsafe_instruction, wrong_part_scope, superseded_by_new_evidence or evidence_misattributed.
            withdrawal_note: Explanation of why the customer-facing advice must not be used.

        Returns:
            The withdrawn version with status withdrawn, withdrawn_at, the reason and note, plus case_status investigating and case_current_resolution_reference null.
        """
        if _blank(resolution_reference):
            return self._err(
                "missing_required_field",
                "resolution_reference is required.",
                "resolution_reference",
            )
        resolution = self.config.resolutions.get(resolution_reference)
        if resolution is None:
            return self._err(
                "unknown_resolution",
                "No resolution exists with reference %s." % resolution_reference,
                "resolution_reference",
            )
        case = self.config.cases.get(resolution.case_reference)
        if case is None:
            return self._err(
                "unknown_case",
                "Resolution %s has no case." % resolution_reference,
                "resolution_reference",
            )
        if case.status == "closed":
            return self._err(
                "case_closed",
                "Case %s is closed; reopen it before withdrawing a resolution."
                % case.case_reference,
                "resolution_reference",
            )
        if (
            case.current_resolution_reference != resolution_reference
            or resolution.status != "issued"
        ):
            return self._err(
                "not_current_resolution",
                "%s is not the current issued resolution for case %s."
                % (resolution_reference, case.case_reference),
                "resolution_reference",
            )
        if withdrawal_reason_code not in WITHDRAWAL_REASON_CODES:
            return self._err(
                "invalid_catalog_code",
                "withdrawal_reason_code must be a catalog code from get_reference_data.",
                "withdrawal_reason_code",
            )
        if _blank(withdrawal_note):
            return self._err(
                "missing_required_field",
                "withdrawal_note is required.",
                "withdrawal_note",
            )
        before = {"status": case.status, "current_resolution_reference": resolution_reference}
        resolution.status = "withdrawn"
        resolution.withdrawn_at = self._now()
        resolution.withdrawal_reason_code = withdrawal_reason_code
        resolution.withdrawal_note = withdrawal_note
        case.current_resolution_reference = None
        case.status = "investigating"
        assignment = self.config.assignments.get(case.assignment_reference)
        if assignment is not None:
            assignment.status = "case_opened"
        self._event(
            case,
            "resolution_withdrawn",
            withdrawal_note,
            before,
            {"status": case.status, "current_resolution_reference": ""},
        )
        return {
            "resolution_reference": resolution.resolution_reference,
            "case_reference": resolution.case_reference,
            "ticket_number": resolution.ticket_number,
            "version_number": resolution.version_number,
            "status": resolution.status,
            "withdrawn_at": resolution.withdrawn_at,
            "withdrawal_reason_code": resolution.withdrawal_reason_code,
            "withdrawal_note": resolution.withdrawal_note,
            "superseded_by_resolution_reference": resolution.superseded_by_resolution_reference,
            "case_status": case.status,
            "case_current_resolution_reference": case.current_resolution_reference,
        }

    @tool
    def request_more_evidence(
        self,
        case_reference: str,
        information_needed: List[str],
        question_for_customer: str,
    ) -> dict:
        """Return the case to the agent because the technical question cannot be answered with what is on file.

        Preconditions: the case is investigating, resolution_draft or already returned_for_information. While the request stands, issue_resolution refuses until reopen_case clears it.

        Args:
            case_reference: The case being returned for information (SC-nnnn).
            information_needed: Ordered array of one or more specific items the specialist needs.
            question_for_customer: The customer-facing question the agent should relay verbatim.

        Returns:
            The case_reference, ticket_number, case_status and assignment_status returned_for_information, and the stored outstanding_information_request with its requested_at.
        """
        case, error = self._get_case(case_reference)
        if error:
            return error
        if case.status not in ("investigating", "resolution_draft", "returned_for_information"):
            return self._err(
                "case_not_editable",
                "Case %s is %s; more evidence can only be requested on an investigating or draft case."
                % (case.case_reference, case.status),
                "case_reference",
            )
        items = []
        if not isinstance(information_needed, list) or not information_needed:
            return self._err(
                "empty_information_needed",
                "information_needed must be an array with at least one non-empty item.",
                "information_needed",
            )
        for item in information_needed:
            if _blank(item):
                return self._err(
                    "empty_information_needed",
                    "information_needed entries must be non-empty strings.",
                    "information_needed",
                )
            items.append(item)
        if _blank(question_for_customer):
            return self._err(
                "missing_required_field",
                "question_for_customer is required.",
                "question_for_customer",
            )
        request = InformationRequest(
            information_needed=items,
            question_for_customer=question_for_customer,
            requested_at=self._now(),
        )
        before = {"status": case.status}
        case.outstanding_information_request = request
        case.status = "returned_for_information"
        assignment = self.config.assignments.get(case.assignment_reference)
        if assignment is not None:
            assignment.status = "returned_for_information"
        self._event(
            case,
            "information_requested",
            question_for_customer,
            before,
            {"status": case.status},
        )
        return {
            "case_reference": case.case_reference,
            "ticket_number": case.ticket_number,
            "case_status": case.status,
            "assignment_status": assignment.status if assignment is not None else None,
            "outstanding_information_request": _information_request_public(request),
        }

    @tool
    def get_resolution(
        self,
        resolution_reference: Optional[str] = None,
        ticket_number: Optional[str] = None,
    ) -> dict:
        """Read one numbered customer-safe resolution by reference, or the case's current one by ticket number, before replying to the customer.

        Drafts are never returned; only issued, superseded and withdrawn versions are readable. Supply exactly one of the two identifiers.

        Args:
            resolution_reference: Optional issued version reference (RS-nnnn); use to read a specific superseded or withdrawn version.
            ticket_number: Optional TicketBoard ticket number; returns that case's current issued resolution.

        Returns:
            The version with its status, customer-safe summary and steps, limitations_note, disposition_code, affected_parts_summary, version_number, any supersession or withdrawal links and stale/stale_reason flags; a current version carries the citation values for MailRoom.
        """
        if _blank(resolution_reference) and _blank(ticket_number):
            return self._err(
                "missing_required_field",
                "Provide resolution_reference or ticket_number.",
                "resolution_reference",
            )
        if not _blank(resolution_reference):
            resolution = self.config.resolutions.get(resolution_reference)
            if resolution is None:
                return self._err(
                    "unknown_resolution",
                    "No issued resolution exists with reference %s." % resolution_reference,
                    "resolution_reference",
                )
            case = self.config.cases.get(resolution.case_reference)
            return self._resolution_view(resolution, case)
        case = self._case_for_ticket(ticket_number)
        if case is None:
            return self._err(
                "unknown_case",
                "No case exists for ticket %s." % ticket_number,
                "ticket_number",
            )
        current = self._current_resolution(case)
        if current is None:
            latest = None
            for resolution in self.config.resolutions.values():
                if resolution.case_reference == case.case_reference:
                    if latest is None or resolution.version_number > latest.version_number:
                        latest = resolution
            message = "Ticket %s has no current issued resolution." % ticket_number
            if latest is not None:
                message += (
                    " The latest version %s is %s; read it by resolution_reference."
                    % (latest.resolution_reference, latest.status)
                )
            return self._err("no_current_resolution", message, "ticket_number")
        return self._resolution_view(current, case)

    def _resolution_view(self, resolution, case):
        payload = _resolution_public(resolution)
        stale = False
        stale_reason = None
        if case is not None:
            if case.current_diagnosis_revision > resolution.diagnosis_revision:
                stale = True
                stale_reason = (
                    "The case is now on diagnosis revision %d, newer than revision %d behind this version."
                    % (case.current_diagnosis_revision, resolution.diagnosis_revision)
                )
            elif (
                resolution.resolution_reference == case.current_resolution_reference
                and case.new_diagnosis_required
            ):
                stale = True
                stale_reason = (
                    "The case was reopened on new inbound evidence; a new diagnosis revision and version are required."
                )
        payload["stale"] = stale
        payload["stale_reason"] = stale_reason
        return payload

    @tool
    def get_case(
        self,
        case_reference: Optional[str] = None,
        ticket_number: Optional[str] = None,
        include_events: bool = False,
    ) -> dict:
        """Read one full casework file by case reference or ticket number, including every retained revision, record and version.

        Supply exactly one identifier. The working draft appears in resolution_versions with status draft and a null resolution_reference.

        Args:
            case_reference: Optional case identifier (SC-nnnn).
            ticket_number: Optional TicketBoard ticket number; resolves to that ticket's case.
            include_events: Include the append-only event trail in occurrence order; defaults to false.

        Returns:
            An object with case state, the assignment snapshot, diagnosis_revisions, affected_part_records, evidence_items, private_notes, answer_assessments, resolution_versions and, when requested, events.
        """
        if _blank(case_reference) and _blank(ticket_number):
            return self._err(
                "missing_required_field",
                "Provide case_reference or ticket_number.",
                "case_reference",
            )
        if not _blank(case_reference):
            case, error = self._get_case(case_reference)
            if error:
                return error
        else:
            case = self._case_for_ticket(ticket_number)
            if case is None:
                return self._err(
                    "unknown_case",
                    "No case exists for ticket %s." % ticket_number,
                    "ticket_number",
                )
        assignment = self.config.assignments.get(case.assignment_reference)
        revisions = sorted(
            [
                item
                for item in self.config.diagnosis_revisions.values()
                if item.case_reference == case.case_reference
            ],
            key=lambda item: item.revision_number,
        )
        parts = sorted(
            [
                item
                for item in self.config.part_records.values()
                if item.case_reference == case.case_reference
            ],
            key=lambda item: item.part_record_reference,
        )
        evidence = sorted(
            [
                item
                for item in self.config.evidence_items.values()
                if item.case_reference == case.case_reference
            ],
            key=lambda item: item.evidence_reference,
        )
        notes = sorted(
            [
                item
                for item in self.config.private_notes.values()
                if item.case_reference == case.case_reference
            ],
            key=lambda item: item.note_reference,
        )
        assessments = sorted(
            [
                item
                for item in self.config.answer_assessments.values()
                if item.case_reference == case.case_reference
            ],
            key=lambda item: item.assessment_reference,
        )
        versions = sorted(
            [
                item
                for item in self.config.resolutions.values()
                if item.case_reference == case.case_reference
            ],
            key=lambda item: item.version_number,
        )
        payload = {
            "case": _case_public(case),
            "assignment": _assignment_public(assignment) if assignment else None,
            "diagnosis_revisions": [
                _revision_public(item, case.current_diagnosis_revision) for item in revisions
            ],
            "affected_part_records": [_part_public(item) for item in parts],
            "evidence_items": [_evidence_public(item) for item in evidence],
            "private_notes": [_note_public(item) for item in notes],
            "answer_assessments": [_assessment_public(item) for item in assessments],
            "resolution_versions": [_resolution_public(item) for item in versions],
        }
        draft = self.config.resolution_drafts.get(case.case_reference)
        if draft is not None:
            payload["resolution_versions"].append(_draft_public(draft))
        if include_events:
            events = sorted(
                [
                    item
                    for item in self.config.case_events.values()
                    if item.case_reference == case.case_reference
                ],
                key=lambda item: item.event_reference,
            )
            payload["events"] = [_event_public(item) for item in events]
        return payload

    @tool
    def close_case(
        self,
        reason_code: CloseReasonCode,
        close_note: str,
        case_reference: Optional[str] = None,
        assignment_reference: Optional[str] = None,
    ) -> dict:
        """Terminally close casework, either after the resolution was returned to the agent or without a resolution under an allowed reason.

        Preconditions: the target is not already closed; close_note is non-empty; resolution_returned requires a current issued resolution, while duplicate_assignment, withdrawn_by_agent, no_technical_question and resolved_directly_by_agent require that no issued resolution is current. Supplying assignment_reference retires a handoff recorded against the wrong ticket before any case exists.

        Args:
            reason_code: resolution_returned, duplicate_assignment, withdrawn_by_agent, no_technical_question or resolved_directly_by_agent.
            close_note: Required note explaining the close.
            case_reference: Optional case identifier (SC-nnnn); supply this or assignment_reference.
            assignment_reference: Optional assignment identifier (ASG-nnnn) to retire a handoff that has no case yet.

        Returns:
            The closed case or retired handoff with status closed, closed_at, close_reason_code, current_resolution_reference and assignment_status; every prior revision and version stays readable.
        """
        if _blank(case_reference) and _blank(assignment_reference):
            return self._err(
                "missing_required_field",
                "Provide case_reference or assignment_reference.",
                "case_reference",
            )
        if reason_code not in CLOSE_REASON_CODES:
            return self._err(
                "invalid_close_reason",
                "reason_code must be a close reason from get_reference_data.",
                "reason_code",
            )
        if _blank(close_note):
            return self._err(
                "missing_required_field", "close_note is required.", "close_note"
            )
        case = None
        if not _blank(case_reference):
            case, error = self._get_case(case_reference)
            if error:
                return error
        else:
            assignment = self.config.assignments.get(assignment_reference)
            if assignment is None:
                return self._err(
                    "unknown_assignment",
                    "No assignment exists with reference %s." % assignment_reference,
                    "assignment_reference",
                )
            if assignment.case_reference is not None:
                case = self.config.cases.get(assignment.case_reference)
                if case is None:
                    return self._err(
                        "unknown_case",
                        "Assignment %s points at a case that does not exist."
                        % assignment_reference,
                        "assignment_reference",
                    )
            else:
                if assignment.status == "closed":
                    return self._err(
                        "case_already_closed",
                        "Assignment %s is already closed." % assignment_reference,
                        "assignment_reference",
                    )
                if reason_code == "resolution_returned":
                    return self._err(
                        "resolution_required",
                        "resolution_returned requires a case with a current issued resolution; assignment %s has no case."
                        % assignment_reference,
                        "reason_code",
                    )
                assignment.status = "closed"
                return {
                    "case_reference": None,
                    "ticket_number": assignment.ticket_number,
                    "status": "closed",
                    "closed_at": self._now(),
                    "close_reason_code": reason_code,
                    "close_note": close_note,
                    "current_resolution_reference": None,
                    "assignment_status": assignment.status,
                }
        if case.status == "closed":
            return self._err(
                "case_already_closed",
                "Case %s is already closed; reopen it with new inbound evidence first."
                % case.case_reference,
                "case_reference",
            )
        current = self._current_resolution(case)
        if reason_code == "resolution_returned":
            if current is None:
                return self._err(
                    "resolution_required",
                    "resolution_returned requires a current issued resolution on case %s."
                    % case.case_reference,
                    "reason_code",
                )
        elif current is not None:
            return self._err(
                "resolution_must_be_closed_out",
                "Case %s has current issued resolution %s; use reason_code resolution_returned, or withdraw the version first."
                % (case.case_reference, current.resolution_reference),
                "reason_code",
            )
        before = {"status": case.status}
        case.status = "closed"
        case.closed_at = self._now()
        case.close_reason_code = reason_code
        case.close_note = close_note
        assignment = self.config.assignments.get(case.assignment_reference)
        if assignment is not None:
            assignment.status = "closed"
        self._event(
            case,
            "case_closed",
            close_note,
            before,
            {"status": case.status, "close_reason_code": reason_code},
        )
        return {
            "case_reference": case.case_reference,
            "ticket_number": case.ticket_number,
            "status": case.status,
            "closed_at": case.closed_at,
            "close_reason_code": case.close_reason_code,
            "close_note": case.close_note,
            "current_resolution_reference": case.current_resolution_reference,
            "assignment_status": assignment.status if assignment is not None else None,
        }

    @tool
    def reopen_case(
        self,
        case_reference: str,
        conversation_ref: str,
        inbound_message_ref: str,
        received_at: DateTimeStr,
        reason: str,
    ) -> dict:
        """Reopen casework on new inbound evidence from MailRoom so a new diagnosis revision and a superseding resolution can follow.

        Preconditions: the case is not already investigating on the same evidence; conversation_ref equals the assignment's own conversation reference, so new evidence must arrive in the original thread; inbound_message_ref is new to this case; received_at is not later than the desk clock and not earlier than the case's open or last close.

        Args:
            case_reference: The case to reopen (SC-nnnn).
            conversation_ref: The MailRoom conversation reference carried from TicketBoard's reopen; must match the assignment.
            inbound_message_ref: The new MailRoom inbound message reference that justifies the reopen.
            received_at: When MailRoom received the new inbound message, ISO-8601 with offset.
            reason: What the new evidence changes, in the specialist's words.

        Returns:
            The case with status investigating, reopen_count, new_diagnosis_required true, the outstanding information request cleared, the still-issued current_resolution_reference and its current_resolution_stale flag.
        """
        case, error = self._get_case(case_reference)
        if error:
            return error
        assignment = self.config.assignments.get(case.assignment_reference)
        if assignment is None:
            return self._err(
                "unknown_assignment",
                "Case %s has no assignment on file." % case.case_reference,
                "case_reference",
            )
        if _blank(conversation_ref):
            return self._err(
                "missing_required_field",
                "conversation_ref is required.",
                "conversation_ref",
            )
        if conversation_ref != assignment.conversation_ref:
            return self._err(
                "conversation_mismatch",
                "Conversation %s is not the conversation on assignment %s (%s)."
                % (conversation_ref, assignment.assignment_reference, assignment.conversation_ref),
                "conversation_ref",
            )
        if _blank(inbound_message_ref):
            return self._err(
                "missing_required_field",
                "inbound_message_ref is required.",
                "inbound_message_ref",
            )
        if inbound_message_ref in case.reopen_message_refs:
            return self._err(
                "duplicate_inbound_message",
                "Inbound message %s was already used to reopen case %s."
                % (inbound_message_ref, case.case_reference),
                "inbound_message_ref",
            )
        if _blank(reason):
            return self._err(
                "missing_required_field", "reason is required.", "reason"
            )
        received = parse_instant(received_at)
        if received is None:
            return self._err(
                "invalid_timestamp",
                "received_at must be an ISO-8601 timestamp with an offset.",
                "received_at",
            )
        now = self._now_dt()
        if received > now:
            return self._err(
                "future_timestamp",
                "received_at must not be later than the current instant %s."
                % self.config.current_time,
                "received_at",
            )
        opened = parse_instant(case.opened_at)
        closed = parse_instant(case.closed_at) if case.closed_at else None
        floor = closed if closed is not None and (opened is None or closed > opened) else opened
        if floor is not None and received < floor:
            return self._err(
                "event_before_case_open",
                "received_at must not be earlier than %s, the case's open or last close."
                % floor.isoformat(),
                "received_at",
            )
        before = {
            "status": case.status,
            "new_diagnosis_required": str(case.new_diagnosis_required),
        }
        case.reopen_message_refs.append(inbound_message_ref)
        case.reopen_count = case.reopen_count + 1
        case.outstanding_information_request = None
        case.closed_at = None
        case.close_reason_code = None
        case.close_note = None
        case.new_diagnosis_required = True
        case.status = "investigating"
        assignment.status = "case_opened"
        self._event(
            case,
            "case_reopened",
            reason,
            before,
            {
                "status": case.status,
                "inbound_message_ref": inbound_message_ref,
                "reopen_count": str(case.reopen_count),
            },
        )
        current = self._current_resolution(case)
        stale = False
        if current is not None:
            stale = True
        return {
            "case_reference": case.case_reference,
            "ticket_number": case.ticket_number,
            "status": case.status,
            "reopen_count": case.reopen_count,
            "new_diagnosis_required": case.new_diagnosis_required,
            "outstanding_information_request": None,
            "closed_at": case.closed_at,
            "close_reason_code": case.close_reason_code,
            "current_resolution_reference": case.current_resolution_reference,
            "current_resolution_stale": stale,
            "reopened_at": self._now(),
            "inbound_message_ref": inbound_message_ref,
            "assignment_status": assignment.status,
        }


DATABASE_SCHEMA = [
    CitedAnswerVersion,
    SerialRange,
    InformationRequest,
    SpecialistAssignment,
    SpecialistCase,
    DiagnosisRevision,
    AffectedPartRecord,
    EvidenceItem,
    PrivateNote,
    AnswerAssessment,
    ResolutionVersion,
    ResolutionDraft,
    CaseEvent,
    SpecialistDeskState,
]

TOOL_CLASS = SpecialistDesk

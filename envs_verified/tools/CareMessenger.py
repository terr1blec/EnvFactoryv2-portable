"""CareMessenger: care-coordinator paging, consult, pharmacy and patient messaging.

Cascade Valley Specialty Clinic, Portland, Oregon. One signed-in care coordinator
works Elena Vance's apixaban case. This member records what is said to the
dispensing pharmacy and to the patient, only against a cited standing prior
authorisation and a named dosing-assessment version.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


COORDINATOR_PROVIDER_ID = "PRV-CARE-401"
CASE_PATIENT_ID = "PAT-2026-0418"
CASE_DRUG_CODE = "MED-APIXABAN"
DRUG_NAME_BY_CODE: Dict[str, str] = {"MED-APIXABAN": "apixaban"}

ProviderRole = Literal[
    "attending_nephrologist",
    "clinical_pharmacist",
    "clinical_diagnostics_specialist",
    "cardiologist",
    "care_coordinator",
    "covering_nephrologist",
]
PageUrgency = Literal["routine", "urgent", "stat"]
RouteChannel = Literal["device", "secure_chat", "phone"]
NoticeChannel = Literal["secure_message", "fax", "phone"]
MessageKind = Literal["question", "answer", "note", "correction", "escalation"]
PostedMessageKind = Literal["question", "answer", "note", "escalation"]
ReplyMessageKind = Literal["answer", "correction", "escalation", "note"]
CitationKind = Literal[
    "specimen",
    "staged_panel",
    "dosing_assessment",
    "prior_authorization",
    "patient_instruction",
    "care_digest",
    "clinical_review",
]
InstructionStatus = Literal["published", "superseded", "withdrawn"]
WithdrawalReason = Literal[
    "published-in-error",
    "authorization-revoked",
    "patient-request",
    "duplicate",
    "other",
]
PageStatus = Literal["sent", "acknowledged", "failed"]

CITATION_KINDS = (
    "specimen",
    "staged_panel",
    "dosing_assessment",
    "prior_authorization",
    "patient_instruction",
    "care_digest",
    "clinical_review",
)
ALLOWED_ROLES = (
    "attending_nephrologist",
    "clinical_pharmacist",
    "clinical_diagnostics_specialist",
    "cardiologist",
    "care_coordinator",
    "covering_nephrologist",
)
WITHDRAWAL_REASONS = (
    "published-in-error",
    "authorization-revoked",
    "patient-request",
    "duplicate",
    "other",
)

JsonScalar = Union[int, float, str, bool, None]


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class Patient(BaseModel):
    patient_id: str
    name: str
    sex: Literal["F", "M"]
    age: int = Field(ge=0)
    dob: str
    height_cm: float = Field(gt=0)
    weight_kg: float = Field(gt=0)
    plan_id: str
    member_id: str
    attending_provider_id: str
    pharmacist_provider_id: str


class ProviderDirectoryEntry(BaseModel):
    provider_id: str
    display_name: str
    role: ProviderRole
    specialty: str
    paging_route_channel: RouteChannel
    paging_route_address: str
    accepts_pages: bool
    on_call: bool
    active: bool
    delegate_for_provider_ids: List[str] = Field(default_factory=list)


class ClinicianPage(BaseModel):
    page_ref: str
    patient_id: str
    target_provider_id: str
    requested_by: str
    on_behalf_of_provider_id: Optional[str] = None
    review_reference: Optional[str] = None
    urgency: PageUrgency
    reason: str
    created_at: str
    routed_channel: RouteChannel
    ack_required: bool
    ack_due_at: Optional[str] = None
    status: PageStatus
    failure_reason: Optional[str] = None
    acknowledged_by_provider_id: Optional[str] = None
    acknowledged_at: Optional[str] = None
    ack_latency_seconds: Optional[int] = Field(default=None, ge=0)
    ack_channel: Optional[RouteChannel] = None
    ack_note: Optional[str] = None
    acknowledged_after_due: Optional[bool] = None


class ConsultThread(BaseModel):
    thread_ref: str
    patient_id: str
    subject: str
    review_reference: Optional[str] = None
    created_by_provider_id: str
    created_at: str
    last_activity_at: str
    message_count: int = Field(default=0, ge=0)
    status: Literal["open"] = "open"


class ConsultMember(BaseModel):
    membership_id: str
    thread_ref: str
    provider_id: str
    role: ProviderRole
    added_at: str
    added_by_provider_id: str
    notified: bool
    notified_at: Optional[str] = None


class MessageCitation(BaseModel):
    kind: CitationKind
    ref: str
    note: Optional[str] = None


class ConsultMessage(BaseModel):
    message_ref: str
    thread_ref: str
    author_provider_id: str
    author_role: ProviderRole
    kind: MessageKind
    body: str
    reply_to_message_ref: Optional[str] = None
    citations: List[MessageCitation] = Field(default_factory=list)
    created_at: str


class Pharmacy(BaseModel):
    name: str
    ncpdp_provider_id: str
    phone: Optional[str] = None
    fax: Optional[str] = None
    secure_address: Optional[str] = None


class CitationSnapshot(BaseModel):
    patient_id: str
    drug_code: str
    authorization_ref: str
    authorization_effective_from: str
    authorization_effective_to: str
    authorization_quantity_limit: int
    authorization_copay_usd: float
    assessment_version_ref: str
    assessed_strength_mg: float
    assessed_crcl_ml_min: Optional[float] = None
    basis_specimen_ref: Optional[str] = None


class PharmacyNotice(BaseModel):
    notice_ref: str
    patient_id: str
    pharmacy: Pharmacy
    channel: NoticeChannel
    drug_code: str
    drug_name: str
    strength_mg: float
    frequency: Literal["BID"]
    quantity: int
    days_supply: int
    directions: str
    citation: CitationSnapshot
    sent_at: Optional[str] = None
    status: Literal["sent", "failed"]
    failure_reason: Optional[str] = None
    correction_of_notice_ref: Optional[str] = None


class MedicationInstruction(BaseModel):
    drug_code: str
    drug_name: str
    strength_mg: float
    frequency: Literal["BID"]
    quantity: int
    days_supply: int


class MonitoringReminder(BaseModel):
    text: str
    due_date: str


class PatientInstruction(BaseModel):
    instruction_ref: str
    root_ref: str
    version: int = Field(ge=1)
    patient_id: str
    status: InstructionStatus
    medication: MedicationInstruction
    what_to_watch_for: List[str]
    monitoring_reminder: MonitoringReminder
    basis_specimen_ref: str
    citation: CitationSnapshot
    published_at: str
    supersedes_version: Optional[int] = None
    supersession_reason: Optional[str] = None
    superseded_by_version: Optional[int] = None
    superseded_at: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdrawal_reason_code: Optional[WithdrawalReason] = None
    withdrawal_note: Optional[str] = None


def _default_providers() -> Dict[str, ProviderDirectoryEntry]:
    entries = [
        ProviderDirectoryEntry(
            provider_id="PRV-NEPH-104",
            display_name="Dr. Marcus Ellery",
            role="attending_nephrologist",
            specialty="Nephrology",
            paging_route_channel="device",
            paging_route_address="prv-neph-104@pages.cascadevalley.example",
            accepts_pages=True,
            on_call=False,
            active=True,
            delegate_for_provider_ids=[],
        ),
        ProviderDirectoryEntry(
            provider_id="PRV-PHARM-208",
            display_name="Dr. Priya Nair",
            role="clinical_pharmacist",
            specialty="Clinical Pharmacy",
            paging_route_channel="device",
            paging_route_address="prv-pharm-208@pages.cascadevalley.example",
            accepts_pages=True,
            on_call=True,
            active=True,
            delegate_for_provider_ids=[],
        ),
        ProviderDirectoryEntry(
            provider_id="PRV-CARD-112",
            display_name="Dr. Alan Whitcomb",
            role="cardiologist",
            specialty="Cardiology",
            paging_route_channel="secure_chat",
            paging_route_address="",
            accepts_pages=False,
            on_call=False,
            active=True,
            delegate_for_provider_ids=[],
        ),
        ProviderDirectoryEntry(
            provider_id="PRV-LAB-317",
            display_name="Sana Iqbal",
            role="clinical_diagnostics_specialist",
            specialty="Clinical Diagnostics",
            paging_route_channel="secure_chat",
            paging_route_address="prv-lab-317@chat.cascadevalley.example",
            accepts_pages=True,
            on_call=True,
            active=True,
            delegate_for_provider_ids=[],
        ),
        ProviderDirectoryEntry(
            provider_id="PRV-NEPH-119",
            display_name="Dr. Grace Okafor",
            role="covering_nephrologist",
            specialty="Nephrology (on call)",
            paging_route_channel="phone",
            paging_route_address="+1-503-555-0119",
            accepts_pages=True,
            on_call=True,
            active=True,
            delegate_for_provider_ids=["PRV-NEPH-104"],
        ),
        ProviderDirectoryEntry(
            provider_id=COORDINATOR_PROVIDER_ID,
            display_name="Jordan Reyes",
            role="care_coordinator",
            specialty="Care Coordination",
            paging_route_channel="secure_chat",
            paging_route_address="prv-care-401@chat.cascadevalley.example",
            accepts_pages=False,
            on_call=True,
            active=True,
            delegate_for_provider_ids=[],
        ),
    ]
    return {entry.provider_id: entry for entry in entries}


def _default_patients() -> Dict[str, Patient]:
    patient = Patient(
        patient_id=CASE_PATIENT_ID,
        name="Elena Vance",
        sex="F",
        age=68,
        dob="1958-03-14",
        height_cm=162.0,
        weight_kg=64.0,
        plan_id="PLN-PAC-PPO26",
        member_id="MBR-884120",
        attending_provider_id="PRV-NEPH-104",
        pharmacist_provider_id="PRV-PHARM-208",
    )
    return {patient.patient_id: patient}


class CareMessengerState(BaseModel):
    current_time: str = "2026-07-20T16:00:00Z"
    patients: Dict[str, Patient] = Field(default_factory=_default_patients)
    providers: Dict[str, ProviderDirectoryEntry] = Field(default_factory=_default_providers)
    pages: Dict[str, ClinicianPage] = Field(default_factory=dict)
    threads: Dict[str, ConsultThread] = Field(default_factory=dict)
    members: Dict[str, ConsultMember] = Field(default_factory=dict)
    messages: Dict[str, ConsultMessage] = Field(default_factory=dict)
    notices: Dict[str, PharmacyNotice] = Field(default_factory=dict)
    instructions: Dict[str, PatientInstruction] = Field(default_factory=dict)
    revoked_authorization_refs: List[str] = Field(default_factory=list)
    page_seq: int = 0
    thread_seq: int = 0
    message_seq: int = 0
    notice_seq: int = 0
    instruction_family_seq: int = 0


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


class _Refuse(Exception):
    def __init__(self, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.message = message
        self.field = field


def _refusal(message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, JsonScalar] = {"code": "invalid_request", "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _is_int(value: JsonScalar) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: JsonScalar) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _decimal(value: JsonScalar) -> Decimal:
    return Decimal(str(value))


def _text(value: JsonScalar, field: str, max_len: Optional[int] = None) -> str:
    if not isinstance(value, str):
        raise _Refuse(f"{field} must be a string", field)
    if not value.strip():
        raise _Refuse(f"{field} must be non-blank", field)
    if max_len is not None and len(value) > max_len:
        raise _Refuse(f"{field} must be at most {max_len} characters", field)
    return value


def _optional_text(value: JsonScalar, field: str, max_len: Optional[int] = None) -> Optional[str]:
    if value is None:
        return None
    return _text(value, field, max_len=max_len)


def _integer(value: JsonScalar, field: str, minimum: Optional[int] = None) -> int:
    if not _is_int(value):
        raise _Refuse(f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refuse(f"{field} must be at least {minimum}", field)
    return value


def _number(value: JsonScalar, field: str) -> float:
    if not _is_number(value):
        raise _Refuse(f"{field} must be a finite number", field)
    return float(value)


def _strength(value: JsonScalar, field: str) -> float:
    number = _number(value, field)
    if _decimal(number) not in (Decimal("2.5"), Decimal("5.0")):
        raise _Refuse(f"{field} must be 2.5 or 5.0", field)
    return number


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("must be a non-blank ISO-8601 instant string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("is not a valid ISO-8601 instant") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("must include a UTC offset")
    return parsed


def _instant(value: JsonScalar, field: str) -> datetime:
    try:
        return _parse_instant(value)  # type: ignore[arg-type]
    except ValueError as exc:
        raise _Refuse(f"{field} {exc}", field)


def _instant_safe(value: str) -> datetime:
    try:
        return _parse_instant(value)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def _format_instant(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _calendar_date(value: JsonScalar, field: str) -> str:
    if not isinstance(value, str):
        raise _Refuse(f"{field} must be a YYYY-MM-DD date string", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise _Refuse(f"{field} must be a valid YYYY-MM-DD calendar date", field) from exc
    if parsed.isoformat() != value:
        raise _Refuse(f"{field} must be a valid YYYY-MM-DD calendar date", field)
    return value


def _next_seq(current, existing, make_ref):
    seq = current
    while True:
        seq += 1
        if make_ref(seq) not in existing:
            return seq


def _page_dict(page: ClinicianPage) -> dict:
    return page.model_dump()


def _thread_dict(thread: ConsultThread) -> dict:
    return thread.model_dump()


def _member_dict(member: ConsultMember) -> dict:
    return {
        "thread_ref": member.thread_ref,
        "provider_id": member.provider_id,
        "role": member.role,
        "added_at": member.added_at,
        "added_by_provider_id": member.added_by_provider_id,
        "notified": member.notified,
        "notified_at": member.notified_at,
    }


def _message_dict(message: ConsultMessage) -> dict:
    return message.model_dump()


def _notice_dict(notice: PharmacyNotice) -> dict:
    return notice.model_dump()


def _instruction_dict(instruction: PatientInstruction) -> dict:
    return instruction.model_dump()


def _highlight(text: str, terms: List[str]) -> str:
    if not terms:
        return text
    pattern = re.compile(
        "(" + "|".join(re.escape(term) for term in sorted(terms, key=len, reverse=True)) + ")",
        re.IGNORECASE,
    )
    return pattern.sub(lambda match: "**" + match.group(0) + "**", text)


def _snippet(body: str, terms: List[str]) -> str:
    lower = body.casefold()
    positions = [lower.find(term) for term in terms if lower.find(term) >= 0]
    if positions:
        start = max(0, min(positions) - 80)
    else:
        start = 0
    end = min(len(body), start + 240)
    fragment = body[start:end]
    if start > 0:
        fragment = "\u2026" + fragment
    if end < len(body):
        fragment = fragment + "\u2026"
    return _highlight(fragment, terms)


def _parse_pharmacy(raw: JsonScalar) -> Pharmacy:
    if not isinstance(raw, dict):
        raise _Refuse("pharmacy must be an object", "pharmacy")
    name = _text(raw.get("name"), "pharmacy.name")
    ncpdp = raw.get("ncpdp_provider_id")
    if not isinstance(ncpdp, str) or re.fullmatch(r"\d{7}", ncpdp) is None:
        raise _Refuse("pharmacy.ncpdp_provider_id must be exactly 7 digits", "pharmacy.ncpdp_provider_id")
    phone = _optional_text(raw.get("phone"), "pharmacy.phone")
    fax = _optional_text(raw.get("fax"), "pharmacy.fax")
    secure_address = _optional_text(raw.get("secure_address"), "pharmacy.secure_address")
    if not any(item is not None and item.strip() for item in (phone, fax, secure_address)):
        raise _Refuse(
            "pharmacy must supply at least one of phone, fax or secure_address",
            "pharmacy",
        )
    return Pharmacy(
        name=name,
        ncpdp_provider_id=ncpdp,
        phone=phone,
        fax=fax,
        secure_address=secure_address,
    )


def _parse_medication(raw: JsonScalar, field: str) -> MedicationInstruction:
    if not isinstance(raw, dict):
        raise _Refuse(f"{field} must be an object", field)
    drug_code = raw.get("drug_code")
    if not isinstance(drug_code, str) or drug_code != CASE_DRUG_CODE:
        raise _Refuse(f"{field}.drug_code must be {CASE_DRUG_CODE}", f"{field}.drug_code")
    strength = _strength(raw.get("strength_mg"), f"{field}.strength_mg")
    frequency = raw.get("frequency")
    if frequency != "BID":
        raise _Refuse(f"{field}.frequency must be BID", f"{field}.frequency")
    quantity = _integer(raw.get("quantity"), f"{field}.quantity", minimum=1)
    days_supply = _integer(raw.get("days_supply"), f"{field}.days_supply", minimum=1)
    if quantity != 60:
        raise _Refuse(
            f"{field}.quantity must be 60 for a 30-day twice-daily fill",
            f"{field}.quantity",
        )
    if days_supply != 30:
        raise _Refuse(f"{field}.days_supply must be 30", f"{field}.days_supply")
    return MedicationInstruction(
        drug_code=drug_code,
        drug_name=DRUG_NAME_BY_CODE[drug_code],
        strength_mg=strength,
        frequency="BID",
        quantity=quantity,
        days_supply=days_supply,
    )


def _parse_watch_items(raw: JsonScalar) -> List[str]:
    if not isinstance(raw, list) or not raw:
        raise _Refuse(
            "what_to_watch_for must be a non-empty array of non-blank strings",
            "what_to_watch_for",
        )
    items: List[str] = []
    for index, item in enumerate(raw):
        if not isinstance(item, str) or not item.strip():
            raise _Refuse(
                f"what_to_watch_for[{index}] must be a non-blank string",
                f"what_to_watch_for[{index}]",
            )
        items.append(item)
    return items


def _parse_reminder(raw: JsonScalar) -> MonitoringReminder:
    if not isinstance(raw, dict):
        raise _Refuse("monitoring_reminder must be an object", "monitoring_reminder")
    text = _text(raw.get("text"), "monitoring_reminder.text")
    due_date = _calendar_date(raw.get("due_date"), "monitoring_reminder.due_date")
    return MonitoringReminder(text=text, due_date=due_date)


def _parse_message_citations(raw: JsonScalar) -> List[MessageCitation]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise _Refuse("citations must be an array or null", "citations")
    if len(raw) > 10:
        raise _Refuse("citations may contain at most 10 entries", "citations")
    parsed: List[MessageCitation] = []
    for index, item in enumerate(raw):
        field = f"citations[{index}]"
        if not isinstance(item, dict):
            raise _Refuse(f"{field} must be an object", field)
        kind = item.get("kind")
        if kind not in CITATION_KINDS:
            raise _Refuse(
                f"{field}.kind must be one of " + ", ".join(CITATION_KINDS),
                f"{field}.kind",
            )
        ref = item.get("ref")
        if not isinstance(ref, str) or not ref.strip():
            raise _Refuse(f"{field}.ref must be a non-blank string", f"{field}.ref")
        note = item.get("note")
        if note is not None and not isinstance(note, str):
            raise _Refuse(f"{field}.note must be a string or null", f"{field}.note")
        parsed.append(MessageCitation(kind=kind, ref=ref, note=note))
    return parsed


# ---------------------------------------------------------------------------
# Authoring policy and domain validation
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/patients", "/providers"],
    "advance": [],
    "protected": [
        "/current_time",
        "/pages",
        "/threads",
        "/members",
        "/messages",
        "/notices",
        "/instructions",
        "/revoked_authorization_refs",
        "/page_seq",
        "/thread_seq",
        "/message_seq",
        "/notice_seq",
        "/instruction_family_seq",
        "/patients/*/patient_id",
        "/providers/*/provider_id",
    ],
    "collections": {
        "/patients": {"key": "patient_id"},
        "/providers": {"key": "provider_id"},
        "/pages": {
            "key": "page_ref",
            "counter": "/page_seq",
            "counter_prefix": "PAGE-2026-",
            "counter_offset": 0,
        },
        "/threads": {
            "key": "thread_ref",
            "counter": "/thread_seq",
            "counter_prefix": "THR-2026-",
            "counter_offset": 0,
        },
        "/members": {"key": "membership_id"},
        "/messages": {
            "key": "message_ref",
            "counter": "/message_seq",
            "counter_prefix": "MSG-2026-",
            "counter_offset": 0,
        },
        "/notices": {
            "key": "notice_ref",
            "counter": "/notice_seq",
            "counter_prefix": "PNOT-2026-",
            "counter_offset": 0,
        },
        "/instructions": {
            "key": "instruction_ref",
            "counter": "/instruction_family_seq",
            "counter_pattern": r"PINS-2026-(\d{4})-v\d+",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance edits that could break record links or derived copies."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")
    if not isinstance(after, dict) or not after:
        return

    providers = after.get("providers") or {}
    patients = after.get("patients") or {}
    pages = after.get("pages") or {}
    threads = after.get("threads") or {}
    members = after.get("members") or {}
    messages = after.get("messages") or {}
    notices = after.get("notices") or {}
    instructions = after.get("instructions") or {}

    if CASE_PATIENT_ID not in patients:
        raise ValueError(
            f"patients: {CASE_PATIENT_ID} must remain present; add it under /patients."
        )

    for provider_id, entry in providers.items():
        delegates = entry.get("delegate_for_provider_ids") or []
        for delegate in delegates:
            if delegate not in providers:
                raise ValueError(
                    f"provider {provider_id}: delegate_for_provider_ids names {delegate!r}, "
                    f"which is not in /providers; list a seeded provider_id such as PRV-NEPH-104."
                )

    for patient_id, patient in patients.items():
        for field in ("attending_provider_id", "pharmacist_provider_id"):
            ref = patient.get(field)
            if ref not in providers:
                raise ValueError(
                    f"patient {patient_id}: {field} {ref!r} is not in /providers; "
                    f"use a provider_id present in the directory."
                )

    for page_ref, page in pages.items():
        if page.get("requested_by") != COORDINATOR_PROVIDER_ID:
            raise ValueError(
                f"page {page_ref}: requested_by must be {COORDINATOR_PROVIDER_ID}."
            )
        if page.get("target_provider_id") not in providers:
            raise ValueError(
                f"page {page_ref}: target_provider_id {page.get('target_provider_id')!r} "
                f"is not in /providers; use a directory provider_id."
            )

    for thread_ref, thread in threads.items():
        if thread.get("patient_id") not in patients:
            raise ValueError(
                f"thread {thread_ref}: patient_id {thread.get('patient_id')!r} is not in /patients."
            )
        if thread.get("created_by_provider_id") not in providers:
            raise ValueError(
                f"thread {thread_ref}: created_by_provider_id must be a directory provider_id."
            )

    for membership_id, member in members.items():
        if member.get("thread_ref") not in threads:
            raise ValueError(
                f"member {membership_id}: thread_ref {member.get('thread_ref')!r} does not exist."
            )
        if member.get("provider_id") not in providers:
            raise ValueError(
                f"member {membership_id}: provider_id {member.get('provider_id')!r} is not in /providers."
            )

    counts: Dict[str, int] = {}
    for message_ref, message in messages.items():
        thread_ref = message.get("thread_ref")
        if thread_ref not in threads:
            raise ValueError(
                f"message {message_ref}: thread_ref {thread_ref!r} does not exist."
            )
        counts[thread_ref] = counts.get(thread_ref, 0) + 1
        if message.get("author_provider_id") not in providers:
            raise ValueError(
                f"message {message_ref}: author_provider_id {message.get('author_provider_id')!r} "
                f"is not in /providers."
            )
        parent_ref = message.get("reply_to_message_ref")
        if parent_ref is not None:
            parent = messages.get(parent_ref)
            if parent is None or parent.get("thread_ref") != thread_ref:
                raise ValueError(
                    f"message {message_ref}: reply_to_message_ref {parent_ref!r} is not a message "
                    f"in thread {thread_ref}."
                )

    for thread_ref, thread in threads.items():
        stored = thread.get("message_count")
        actual = counts.get(thread_ref, 0)
        if stored != actual:
            raise ValueError(
                f"thread {thread_ref}: message_count {stored!r} must equal the {actual} "
                f"append-only messages present."
            )

    for notice_ref, notice in notices.items():
        if notice.get("patient_id") not in patients:
            raise ValueError(
                f"notice {notice_ref}: patient_id {notice.get('patient_id')!r} is not in /patients."
            )
        correction = notice.get("correction_of_notice_ref")
        if correction is not None:
            prior = notices.get(correction)
            if prior is None or prior.get("patient_id") != notice.get("patient_id"):
                raise ValueError(
                    f"notice {notice_ref}: correction_of_notice_ref {correction!r} must name an "
                    f"existing notice for the same patient."
                )

    families: Dict[str, List[dict]] = {}
    for instruction_ref, instruction in instructions.items():
        if instruction.get("patient_id") not in patients:
            raise ValueError(
                f"instruction {instruction_ref}: patient_id {instruction.get('patient_id')!r} "
                f"is not in /patients."
            )
        families.setdefault(instruction.get("root_ref"), []).append(instruction)

    for root_ref, versions in families.items():
        numbers = [version.get("version") for version in versions]
        if len(set(numbers)) != len(numbers):
            raise ValueError(f"instruction family {root_ref}: version numbers must be unique.")
        keys = {
            (version.get("patient_id"), (version.get("medication") or {}).get("drug_code"))
            for version in versions
        }
        if len(keys) > 1:
            raise ValueError(
                f"instruction family {root_ref}: all versions must share one patient_id and drug_code."
            )
        if sum(1 for version in versions if version.get("status") == "published") > 1:
            raise ValueError(
                f"instruction family {root_ref}: at most one published version may be live."
            )
        for version in versions:
            for field in ("supersedes_version", "superseded_by_version"):
                reference = version.get(field)
                if reference is not None and reference not in numbers:
                    raise ValueError(
                        f"instruction {version.get('instruction_ref')}: {field} {reference!r} "
                        f"is not a version in family {root_ref}."
                    )


DATABASE_SCHEMA = [
    Patient,
    ProviderDirectoryEntry,
    ClinicianPage,
    ConsultThread,
    ConsultMember,
    MessageCitation,
    ConsultMessage,
    Pharmacy,
    CitationSnapshot,
    PharmacyNotice,
    MedicationInstruction,
    MonitoringReminder,
    PatientInstruction,
    CareMessengerState,
]


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class CareMessenger:
    def __init__(self, config: dict):
        self.config = CareMessengerState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self):
        raw = self.config.current_time
        try:
            return raw, _parse_instant(raw)
        except ValueError as exc:
            raise _Refuse(f"current_time {raw!r} {exc}", "current_time")

    def _require_patient(self, patient_id: JsonScalar) -> Patient:
        if not isinstance(patient_id, str) or not patient_id.strip():
            raise _Refuse("patient_id must be a non-blank string", "patient_id")
        patient = self.config.patients.get(patient_id)
        if patient is None:
            raise _Refuse(
                f"unknown patient_id; this environment serves {CASE_PATIENT_ID}",
                "patient_id",
            )
        return patient

    def _require_provider(self, provider_id: JsonScalar, field: str, active: bool = False) -> ProviderDirectoryEntry:
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise _Refuse(f"{field} must be a non-blank string", field)
        provider = self.config.providers.get(provider_id)
        if provider is None:
            raise _Refuse(
                f"{field} is not in the provider directory; use a provider_id from list_care_providers",
                field,
            )
        if active and not provider.active:
            raise _Refuse(f"{field} is not an active directory provider", field)
        return provider

    def _require_thread(self, thread_ref: JsonScalar) -> ConsultThread:
        if not isinstance(thread_ref, str) or not thread_ref.strip():
            raise _Refuse("thread_ref must be a non-blank string", "thread_ref")
        thread = self.config.threads.get(thread_ref)
        if thread is None:
            raise _Refuse("thread_ref does not exist", "thread_ref")
        return thread

    def _membership_id(self, thread_ref: str, provider_id: str) -> str:
        return f"MEM-{thread_ref}-{provider_id}"

    def _append_message(
        self,
        thread: ConsultThread,
        author: ProviderDirectoryEntry,
        kind: MessageKind,
        body: str,
        citations: List[MessageCitation],
        created_at: str,
        reply_to: Optional[str] = None,
    ):
        seq = _next_seq(
            self.config.message_seq,
            self.config.messages,
            lambda number: f"MSG-2026-{number:04d}",
        )
        message = ConsultMessage(
            message_ref=f"MSG-2026-{seq:04d}",
            thread_ref=thread.thread_ref,
            author_provider_id=author.provider_id,
            author_role=author.role,
            kind=kind,
            body=body,
            reply_to_message_ref=reply_to,
            citations=citations,
            created_at=created_at,
        )
        return seq, message

    def _build_citation(
        self,
        raw: JsonScalar,
        patient_id: str,
        drug_code: str,
        strength_mg: float,
        quantity: int,
        now_dt: datetime,
        field: str = "citation",
    ) -> CitationSnapshot:
        if not isinstance(raw, dict):
            raise _Refuse(f"{field} must be an object", field)
        c_patient = _text(raw.get("patient_id"), f"{field}.patient_id")
        c_drug = _text(raw.get("drug_code"), f"{field}.drug_code")
        auth_ref = _text(raw.get("authorization_ref"), f"{field}.authorization_ref")
        from_raw = _text(
            raw.get("authorization_effective_from"),
            f"{field}.authorization_effective_from",
        )
        to_raw = _text(
            raw.get("authorization_effective_to"),
            f"{field}.authorization_effective_to",
        )
        limit = _integer(
            raw.get("authorization_quantity_limit"),
            f"{field}.authorization_quantity_limit",
            minimum=0,
        )
        copay = _number(raw.get("authorization_copay_usd"), f"{field}.authorization_copay_usd")
        assessment_ref = _text(
            raw.get("assessment_version_ref"),
            f"{field}.assessment_version_ref",
        )
        assessed = _number(raw.get("assessed_strength_mg"), f"{field}.assessed_strength_mg")
        crcl_raw = raw.get("assessed_crcl_ml_min")
        crcl = None if crcl_raw is None else _number(crcl_raw, f"{field}.assessed_crcl_ml_min")
        basis_raw = raw.get("basis_specimen_ref")
        if basis_raw is not None and not isinstance(basis_raw, str):
            raise _Refuse(
                f"{field}.basis_specimen_ref must be a string or null",
                f"{field}.basis_specimen_ref",
            )
        start = _instant(from_raw, f"{field}.authorization_effective_from")
        end = _instant(to_raw, f"{field}.authorization_effective_to")
        if end < start:
            raise _Refuse(
                f"{field}.authorization_effective_to must not precede authorization_effective_from",
                f"{field}.authorization_effective_to",
            )
        if c_patient != patient_id:
            raise _Refuse(
                f"{field}.patient_id must match patient_id {patient_id}",
                f"{field}.patient_id",
            )
        if c_drug != drug_code:
            raise _Refuse(
                f"{field}.drug_code must match drug_code {drug_code}",
                f"{field}.drug_code",
            )
        if _decimal(assessed) != _decimal(strength_mg):
            raise _Refuse(
                f"{field}.assessed_strength_mg must equal the stated strength of {strength_mg} mg",
                f"{field}.assessed_strength_mg",
            )
        if quantity > limit:
            raise _Refuse(
                f"quantity {quantity} exceeds {field}.authorization_quantity_limit {limit}",
                "quantity",
            )
        if now_dt < start:
            raise _Refuse(
                "current_time is outside the authorization window",
                f"{field}.authorization_effective_from",
            )
        if now_dt > end:
            raise _Refuse(
                "current_time is outside the authorization window",
                f"{field}.authorization_effective_to",
            )
        if auth_ref in self.config.revoked_authorization_refs:
            raise _Refuse(
                f"{field}.authorization_ref has been recorded as revoked; cite a different authorization_ref",
                f"{field}.authorization_ref",
            )
        return CitationSnapshot(
            patient_id=c_patient,
            drug_code=c_drug,
            authorization_ref=auth_ref,
            authorization_effective_from=from_raw,
            authorization_effective_to=to_raw,
            authorization_quantity_limit=limit,
            authorization_copay_usd=copay,
            assessment_version_ref=assessment_ref,
            assessed_strength_mg=assessed,
            assessed_crcl_ml_min=crcl,
            basis_specimen_ref=basis_raw,
        )

    # -- paging -------------------------------------------------------------

    @tool
    def page_clinician(
        self,
        target_provider_id: str,
        patient_id: str,
        urgency: PageUrgency,
        reason: str,
        review_reference: Optional[str] = None,
        on_behalf_of_provider_id: Optional[str] = None,
    ) -> dict:
        """Page one directory provider about the patient and record the routed outcome.

        Args:
            target_provider_id: Active directory provider_id from list_care_providers.
            patient_id: Case patient; must be PAT-2026-0418.
            urgency: routine, urgent or stat. urgent sets a 15-minute acknowledgement
                deadline and stat a 5-minute deadline; routine requires none.
            reason: Non-blank page reason, at most 500 characters.
            review_reference: Optional opaque ChartVault review_id carried on the page.
            on_behalf_of_provider_id: Optional active provider_id the page is sent for.

        Returns:
            The full ClinicianPage, including page_ref, routed_channel, status (sent or
            failed), failure_reason, ack_required and ack_due_at; a failed page must be
            re-paged and cannot be acknowledged.
        """
        try:
            patient = self._require_patient(patient_id)
            target = self._require_provider(target_provider_id, "target_provider_id", active=True)
            purpose = _text(reason, "reason", max_len=500)
            if urgency not in ("routine", "urgent", "stat"):
                raise _Refuse("urgency must be one of routine, urgent or stat", "urgency")
            if on_behalf_of_provider_id is not None:
                self._require_provider(on_behalf_of_provider_id, "on_behalf_of_provider_id", active=True)
            if review_reference is not None and not isinstance(review_reference, str):
                raise _Refuse("review_reference must be a string or null", "review_reference")
            now_raw, now_dt = self._now()
            for existing in self.config.pages.values():
                if (
                    existing.target_provider_id != target.provider_id
                    or existing.patient_id != patient.patient_id
                    or existing.status != "sent"
                ):
                    continue
                try:
                    delta = now_dt - _parse_instant(existing.created_at)
                except ValueError:
                    continue
                if timedelta(0) <= delta <= timedelta(minutes=10):
                    raise _Refuse(
                        "an unacknowledged page to this provider for this patient was created "
                        "within the last 10 minutes; wait or record the acknowledgement",
                        "target_provider_id",
                    )
            routable = (target.accepts_pages or target.on_call) and bool(
                target.paging_route_address.strip()
            )
            if urgency == "urgent":
                due_at: Optional[str] = _format_instant(now_dt + timedelta(minutes=15))
            elif urgency == "stat":
                due_at = _format_instant(now_dt + timedelta(minutes=5))
            else:
                due_at = None
            seq = _next_seq(
                self.config.page_seq,
                self.config.pages,
                lambda number: f"PAGE-2026-{number:04d}",
            )
            page = ClinicianPage(
                page_ref=f"PAGE-2026-{seq:04d}",
                patient_id=patient.patient_id,
                target_provider_id=target.provider_id,
                requested_by=COORDINATOR_PROVIDER_ID,
                on_behalf_of_provider_id=on_behalf_of_provider_id,
                review_reference=review_reference,
                urgency=urgency,
                reason=purpose,
                created_at=now_raw,
                routed_channel=target.paging_route_channel,
                ack_required=bool(routable and urgency in ("urgent", "stat")),
                ack_due_at=due_at if routable else None,
                status="sent" if routable else "failed",
                failure_reason=None if routable else "No active paging route",
                acknowledged_by_provider_id=None,
                acknowledged_at=None,
                ack_latency_seconds=None,
                ack_channel=None,
                ack_note=None,
                acknowledged_after_due=None,
            )
            result = _page_dict(page)
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        self.config.page_seq = seq
        self.config.pages[page.page_ref] = page
        return result

    @tool
    def record_page_acknowledgement(
        self,
        page_ref: str,
        acknowledged_by_provider_id: str,
        ack_channel: RouteChannel,
        ack_note: Optional[str] = None,
    ) -> dict:
        """Record who acknowledged a sent page, when and by which channel.

        Args:
            page_ref: page_ref returned by page_clinician.
            acknowledged_by_provider_id: Directory provider_id of the acknowledger; must
                be the page target or a directory provider whose
                delegate_for_provider_ids includes the page target (for example the
                on-call covering nephrologist delegated for the attending).
            ack_channel: device, secure_chat or phone.
            ack_note: Optional note, at most 300 characters.

        Returns:
            The full ClinicianPage with status acknowledged, acknowledged_at,
            ack_latency_seconds, ack_channel, ack_note and acknowledged_after_due. A
            failed page is refused; an already acknowledged page is returned unchanged.
        """
        try:
            if not isinstance(page_ref, str) or not page_ref.strip():
                raise _Refuse("page_ref must be a non-blank string", "page_ref")
            page = self.config.pages.get(page_ref)
            if page is None:
                raise _Refuse("page_ref does not exist", "page_ref")
            if page.status == "failed":
                raise _Refuse(
                    "a failed page cannot be acknowledged; re-page instead",
                    "page_ref",
                )
            if ack_channel not in ("device", "secure_chat", "phone"):
                raise _Refuse("ack_channel must be device, secure_chat or phone", "ack_channel")
            note = _optional_text(ack_note, "ack_note", max_len=300)
            if page.status == "acknowledged":
                return _page_dict(page)
            acknowledger = self._require_provider(
                acknowledged_by_provider_id, "acknowledged_by_provider_id"
            )
            if (
                acknowledger.provider_id != page.target_provider_id
                and page.target_provider_id not in acknowledger.delegate_for_provider_ids
            ):
                raise _Refuse(
                    "acknowledged_by_provider_id must be the page target or a provider "
                    "whose delegate_for_provider_ids includes the page target",
                    "acknowledged_by_provider_id",
                )
            now_raw, now_dt = self._now()
            created_dt = _instant_safe(page.created_at)
            latency = max(0, int((now_dt - created_dt).total_seconds()))
            after_due = False
            if page.ack_due_at is not None:
                after_due = now_dt > _instant_safe(page.ack_due_at)
            page.status = "acknowledged"
            page.acknowledged_by_provider_id = acknowledger.provider_id
            page.acknowledged_at = now_raw
            page.ack_latency_seconds = latency
            page.ack_channel = ack_channel
            page.ack_note = note
            page.acknowledged_after_due = after_due
            return _page_dict(page)
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)

    # -- consult threads ----------------------------------------------------

    @tool
    def create_consult_thread(
        self,
        patient_id: str,
        subject: str,
        review_reference: Optional[str] = None,
        member_provider_ids: Optional[List[str]] = None,
        first_message_body: Optional[str] = None,
    ) -> dict:
        """Open a multidisciplinary consult thread for the patient.

        Args:
            patient_id: Case patient; must be PAT-2026-0418.
            subject: Non-blank thread subject, at most 200 characters.
            review_reference: Optional opaque ChartVault review_id cited by the thread.
            member_provider_ids: Optional active directory provider_id strings added as
                notified members; the coordinator is always a member.
            first_message_body: Optional non-blank opening question text.

        Returns:
            An object with thread (thread_ref, status open), members and messages. A
            duplicate open thread for the same patient and exact subject is refused;
            use list_consult_threads to find the existing thread.
        """
        try:
            patient = self._require_patient(patient_id)
            title = _text(subject, "subject", max_len=200)
            if review_reference is not None and not isinstance(review_reference, str):
                raise _Refuse("review_reference must be a string or null", "review_reference")
            if member_provider_ids is not None:
                if not isinstance(member_provider_ids, list):
                    raise _Refuse("member_provider_ids must be an array or null", "member_provider_ids")
                requested_members: List[str] = []
                for index, provider_id in enumerate(member_provider_ids):
                    provider = self._require_provider(
                        provider_id, f"member_provider_ids[{index}]", active=True
                    )
                    if provider.provider_id not in requested_members:
                        requested_members.append(provider.provider_id)
            else:
                requested_members = []
            if first_message_body is not None:
                body = _text(first_message_body, "first_message_body", max_len=4000)
            else:
                body = None
            now_raw, _now_dt = self._now()
            for existing in self.config.threads.values():
                if (
                    existing.patient_id == patient.patient_id
                    and existing.subject == title
                    and existing.status == "open"
                ):
                    raise _Refuse(
                        "an open thread with this patient and subject already exists",
                        "subject",
                    )
            seq = _next_seq(
                self.config.thread_seq,
                self.config.threads,
                lambda number: f"THR-2026-{number:04d}",
            )
            thread_ref = f"THR-2026-{seq:04d}"
            coordinator = self.config.providers[COORDINATOR_PROVIDER_ID]
            member_ids = [COORDINATOR_PROVIDER_ID]
            for provider_id in requested_members:
                if provider_id not in member_ids:
                    member_ids.append(provider_id)
            members: List[ConsultMember] = []
            for provider_id in member_ids:
                provider = self.config.providers[provider_id]
                members.append(
                    ConsultMember(
                        membership_id=self._membership_id(thread_ref, provider_id),
                        thread_ref=thread_ref,
                        provider_id=provider_id,
                        role=provider.role,
                        added_at=now_raw,
                        added_by_provider_id=COORDINATOR_PROVIDER_ID,
                        notified=True,
                        notified_at=now_raw,
                    )
                )
            message = None
            message_seq = None
            thread = ConsultThread(
                thread_ref=thread_ref,
                patient_id=patient.patient_id,
                subject=title,
                review_reference=review_reference,
                created_by_provider_id=COORDINATOR_PROVIDER_ID,
                created_at=now_raw,
                last_activity_at=now_raw,
                message_count=0,
                status="open",
            )
            if body is not None:
                message_seq, message = self._append_message(
                    thread,
                    coordinator,
                    "question",
                    body,
                    [],
                    now_raw,
                )
                thread.message_count = 1
            result = {
                "thread": _thread_dict(thread),
                "members": [_member_dict(member) for member in sorted(members, key=lambda m: m.provider_id)],
                "messages": [] if message is None else [_message_dict(message)],
            }
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        self.config.thread_seq = seq
        self.config.threads[thread.thread_ref] = thread
        for member in members:
            self.config.members[member.membership_id] = member
        if message is not None and message_seq is not None:
            self.config.message_seq = message_seq
            self.config.messages[message.message_ref] = message
        return result

    @tool
    def add_consult_member(
        self,
        thread_ref: str,
        provider_id: str,
        notify: bool = True,
    ) -> dict:
        """Add a directory provider to a consult thread, optionally appending a notice.

        Args:
            thread_ref: Thread identifier from create_consult_thread.
            provider_id: Active directory provider_id to add; the role comes from the
                provider directory and is never caller supplied.
            notify: When true (default) append a notification note and mark the member
                notified; an existing notified member is returned unchanged.

        Returns:
            An object with member (thread_ref, provider_id, role, added_at, notified,
            notified_at) and notification_message_ref for the appended note, or null
            when no note was appended.
        """
        try:
            thread = self._require_thread(thread_ref)
            provider = self._require_provider(provider_id, "provider_id", active=True)
            if not isinstance(notify, bool):
                raise _Refuse("notify must be a boolean", "notify")
            now_raw, _now_dt = self._now()
            membership_id = self._membership_id(thread.thread_ref, provider.provider_id)
            existing = self.config.members.get(membership_id)
            message = None
            message_seq = None
            if existing is not None:
                member = existing
                if not notify or member.notified:
                    return {
                        "member": _member_dict(member),
                        "notification_message_ref": None,
                    }
                member.notified = True
                member.notified_at = now_raw
            else:
                member = ConsultMember(
                    membership_id=membership_id,
                    thread_ref=thread.thread_ref,
                    provider_id=provider.provider_id,
                    role=provider.role,
                    added_at=now_raw,
                    added_by_provider_id=COORDINATOR_PROVIDER_ID,
                    notified=False,
                    notified_at=None,
                )
            if notify:
                coordinator = self.config.providers[COORDINATOR_PROVIDER_ID]
                note_body = (
                    f"{provider.display_name} ({provider.provider_id}) was added to this "
                    f"consult thread and notified by the care coordinator."
                )
                message_seq, message = self._append_message(
                    thread,
                    coordinator,
                    "note",
                    note_body,
                    [],
                    now_raw,
                )
                member.notified = True
                member.notified_at = now_raw
            thread.last_activity_at = now_raw
            if message is not None:
                thread.message_count += 1
            result = {
                "member": _member_dict(member),
                "notification_message_ref": None if message is None else message.message_ref,
            }
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        self.config.members[member.membership_id] = member
        if message is not None and message_seq is not None:
            self.config.message_seq = message_seq
            self.config.messages[message.message_ref] = message
        return result

    @tool
    def post_consult_message(
        self,
        thread_ref: str,
        author_provider_id: str,
        kind: PostedMessageKind,
        body: str,
        citations: Optional[List[Dict[str, JsonScalar]]] = None,
    ) -> dict:
        """Append an immutable top-level message to a consult thread.

        Args:
            thread_ref: Thread to append to.
            author_provider_id: Directory provider_id of the author; must be a thread
                member.
            kind: question, answer, note or escalation. Corrections use
                reply_consult_message with kind correction.
            body: Non-blank message text, at most 4000 characters.
            citations: Optional array of at most 10 {kind, ref, note} objects; kind is
                one of specimen, staged_panel, dosing_assessment, prior_authorization,
                patient_instruction, care_digest, clinical_review.

        Returns:
            The appended ConsultMessage with message_ref, thread_ref, author, kind, body,
            citations and created_at; read it back with get_consult_thread.
        """
        try:
            thread = self._require_thread(thread_ref)
            if not isinstance(author_provider_id, str) or not author_provider_id.strip():
                raise _Refuse("author_provider_id must be a non-blank string", "author_provider_id")
            membership = self.config.members.get(
                self._membership_id(thread.thread_ref, author_provider_id)
            )
            if membership is None:
                raise _Refuse(
                    "author_provider_id is not a member of this thread",
                    "author_provider_id",
                )
            if kind not in ("question", "answer", "note", "escalation"):
                raise _Refuse(
                    "kind must be question, answer, note or escalation",
                    "kind",
                )
            text = _text(body, "body", max_len=4000)
            parsed_citations = _parse_message_citations(citations)
            author = self.config.providers[membership.provider_id]
            now_raw, _now_dt = self._now()
            seq, message = self._append_message(
                thread,
                author,
                kind,
                text,
                parsed_citations,
                now_raw,
            )
            thread.message_count += 1
            thread.last_activity_at = now_raw
            result = _message_dict(message)
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        self.config.message_seq = seq
        self.config.messages[message.message_ref] = message
        return result

    @tool
    def reply_consult_message(
        self,
        message_ref: str,
        author_provider_id: str,
        body: str,
        kind: ReplyMessageKind = "answer",
        citations: Optional[List[Dict[str, JsonScalar]]] = None,
    ) -> dict:
        """Append an immutable reply to an existing consult message.

        Args:
            message_ref: Parent message_ref being replied to.
            author_provider_id: Directory provider_id of the author; must be a member of
                the parent message's thread.
            body: Non-blank reply text, at most 4000 characters.
            kind: answer (default), correction, escalation or note. Corrections are new
                messages; earlier messages are never edited.
            citations: Optional array of at most 10 {kind, ref, note} citation objects.

        Returns:
            The appended ConsultMessage with reply_to_message_ref set to the parent and
            the same thread_ref; read it back with get_consult_thread.
        """
        try:
            if not isinstance(message_ref, str) or not message_ref.strip():
                raise _Refuse("message_ref must be a non-blank string", "message_ref")
            parent = self.config.messages.get(message_ref)
            if parent is None:
                raise _Refuse("message_ref does not exist", "message_ref")
            thread = self.config.threads.get(parent.thread_ref)
            if thread is None:
                raise _Refuse("message_ref does not exist", "message_ref")
            if not isinstance(author_provider_id, str) or not author_provider_id.strip():
                raise _Refuse("author_provider_id must be a non-blank string", "author_provider_id")
            membership = self.config.members.get(
                self._membership_id(thread.thread_ref, author_provider_id)
            )
            if membership is None:
                raise _Refuse(
                    "author_provider_id is not a member of this thread",
                    "author_provider_id",
                )
            if kind not in ("answer", "correction", "escalation", "note"):
                raise _Refuse(
                    "kind must be answer, correction, escalation or note",
                    "kind",
                )
            text = _text(body, "body", max_len=4000)
            parsed_citations = _parse_message_citations(citations)
            author = self.config.providers[membership.provider_id]
            now_raw, _now_dt = self._now()
            seq, message = self._append_message(
                thread,
                author,
                kind,
                text,
                parsed_citations,
                now_raw,
                reply_to=parent.message_ref,
            )
            thread.message_count += 1
            thread.last_activity_at = now_raw
            result = _message_dict(message)
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        self.config.message_seq = seq
        self.config.messages[message.message_ref] = message
        return result

    @tool
    def search_consult_messages(
        self,
        query: Optional[str] = None,
        thread_ref: Optional[str] = None,
        patient_id: Optional[str] = None,
        author_provider_id: Optional[str] = None,
        from_time: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        to_time: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Keyword-search append-only consult messages with optional filters.

        Args:
            query: Optional whitespace-separated terms; every term must appear in the
                message body or a citation ref. Terms are matched case-insensitively.
            thread_ref: Optional thread filter.
            patient_id: Optional patient filter.
            author_provider_id: Optional author filter.
            from_time: Optional inclusive lower bound on created_at, ISO-8601 instant.
            to_time: Optional inclusive upper bound on created_at, ISO-8601 instant.
            limit: Page size, default 20 and capped at 100.
            offset: Result offset, default 0.

        Returns:
            An object with total, limit, offset and results; each result carries
            thread_ref, thread_subject, message_ref, author, kind, created_at, a
            highlighted snippet and score. Ranked by matched occurrences then recency.
        """
        try:
            if query is not None and not isinstance(query, str):
                raise _Refuse("query must be a string or null", "query")
            if thread_ref is not None and not isinstance(thread_ref, str):
                raise _Refuse("thread_ref must be a string or null", "thread_ref")
            if patient_id is not None and not isinstance(patient_id, str):
                raise _Refuse("patient_id must be a string or null", "patient_id")
            if author_provider_id is not None and not isinstance(author_provider_id, str):
                raise _Refuse("author_provider_id must be a string or null", "author_provider_id")
            start = None if from_time is None else _instant(from_time, "from_time")
            end = None if to_time is None else _instant(to_time, "to_time")
            if start is not None and end is not None and start > end:
                raise _Refuse("from_time must not be after to_time", "from_time")
            page_limit = _integer(limit, "limit", minimum=1)
            page_limit = min(page_limit, 100)
            page_offset = _integer(offset, "offset", minimum=0)
            raw_query = "" if query is None else query
            terms = sorted({term.casefold() for term in raw_query.split() if term})
            if not terms and all(
                value is None or (isinstance(value, str) and not value.strip())
                for value in (thread_ref, patient_id, author_provider_id, from_time, to_time)
            ):
                raise _Refuse("query is blank and no filter was supplied", "query")
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)

        matches = []
        for message in self.config.messages.values():
            thread = self.config.threads.get(message.thread_ref)
            if thread is None:
                continue
            if thread_ref and message.thread_ref != thread_ref:
                continue
            if patient_id and thread.patient_id != patient_id:
                continue
            if author_provider_id and message.author_provider_id != author_provider_id:
                continue
            created = _instant_safe(message.created_at)
            if start is not None and created < start:
                continue
            if end is not None and created > end:
                continue
            haystack = message.body + " " + " ".join(citation.ref for citation in message.citations)
            folded = haystack.casefold()
            counts = {term: folded.count(term) for term in terms}
            if any(count == 0 for count in counts.values()):
                continue
            score = sum(counts.values())
            matches.append((score, created, message, thread))
        matches.sort(key=lambda item: (-item[0], -item[1].timestamp(), item[2].message_ref))
        total = len(matches)
        window = matches[page_offset : page_offset + page_limit]
        results = [
            {
                "thread_ref": message.thread_ref,
                "thread_subject": thread.subject,
                "message_ref": message.message_ref,
                "author_provider_id": message.author_provider_id,
                "author_role": message.author_role,
                "kind": message.kind,
                "created_at": message.created_at,
                "snippet": _snippet(message.body, terms),
                "score": score,
            }
            for score, _created, message, thread in window
        ]
        return {
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "results": results,
        }

    # -- pharmacy notice ----------------------------------------------------

    @tool
    def send_pharmacy_notice(
        self,
        patient_id: str,
        pharmacy: Dict[str, JsonScalar],
        channel: NoticeChannel,
        drug_code: str,
        strength_mg: float,
        frequency: Literal["BID"],
        quantity: int,
        days_supply: int,
        directions: str,
        citation: Dict[str, JsonScalar],
        correction_of_notice_ref: Optional[str] = None,
    ) -> dict:
        """Record and send one pharmacy advisory against a cited authorisation and assessment.

        Args:
            patient_id: Case patient; must be PAT-2026-0418.
            pharmacy: Object with name, 7-digit ncpdp_provider_id and phone, fax and
                secure_address (at least one delivery address required).
            channel: secure_message, fax or phone; a missing address for that channel
                stores a failed notice rather than raising.
            drug_code: MED-APIXABAN.
            strength_mg: 2.5 or 5.0; must equal citation.assessed_strength_mg.
            frequency: BID.
            quantity: Tablet quantity; 60 for a 30-day twice-daily fill, and never more
                than citation.authorization_quantity_limit.
            days_supply: 30.
            directions: Non-blank SIG text.
            citation: Snapshot object with patient_id, drug_code, authorization_ref,
                authorization_effective_from, authorization_effective_to,
                authorization_quantity_limit, authorization_copay_usd,
                assessment_version_ref, assessed_strength_mg, assessed_crcl_ml_min and
                basis_specimen_ref.
            correction_of_notice_ref: Optional earlier sent notice_ref being corrected.

        Returns:
            The full PharmacyNotice with notice_ref, snapshot citation, sent_at and status
            (sent or failed); read it back with get_patient_communication_record. This
            records the advisory here and does not update the pharmacy's own system.
        """
        try:
            patient = self._require_patient(patient_id)
            pharmacy_model = _parse_pharmacy(pharmacy)
            if channel not in ("secure_message", "fax", "phone"):
                raise _Refuse("channel must be secure_message, fax or phone", "channel")
            if not isinstance(drug_code, str) or drug_code != CASE_DRUG_CODE:
                raise _Refuse(f"drug_code must be {CASE_DRUG_CODE}", "drug_code")
            strength = _strength(strength_mg, "strength_mg")
            if frequency != "BID":
                raise _Refuse("frequency must be BID", "frequency")
            qty = _integer(quantity, "quantity", minimum=1)
            if qty != 60:
                raise _Refuse("quantity must be 60 for a 30-day twice-daily fill", "quantity")
            days = _integer(days_supply, "days_supply", minimum=1)
            if days != 30:
                raise _Refuse("days_supply must be 30", "days_supply")
            sig = _text(directions, "directions")
            now_raw, now_dt = self._now()
            citation_model = self._build_citation(
                citation,
                patient.patient_id,
                drug_code,
                strength,
                qty,
                now_dt,
            )
            correction = None
            if correction_of_notice_ref is not None:
                if (
                    not isinstance(correction_of_notice_ref, str)
                    or not correction_of_notice_ref.strip()
                ):
                    raise _Refuse(
                        "correction_of_notice_ref must be a non-blank string or null",
                        "correction_of_notice_ref",
                    )
                prior = self.config.notices.get(correction_of_notice_ref)
                if prior is None:
                    raise _Refuse(
                        "correction_of_notice_ref does not exist",
                        "correction_of_notice_ref",
                    )
                if prior.status != "sent":
                    raise _Refuse(
                        "correction_of_notice_ref must name a sent notice",
                        "correction_of_notice_ref",
                    )
                if prior.patient_id != patient.patient_id:
                    raise _Refuse(
                        "correction_of_notice_ref must name a notice for the same patient",
                        "correction_of_notice_ref",
                    )
                if prior.pharmacy.ncpdp_provider_id != pharmacy_model.ncpdp_provider_id:
                    raise _Refuse(
                        "correction_of_notice_ref must name a notice to the same pharmacy",
                        "correction_of_notice_ref",
                    )
                correction = correction_of_notice_ref
            if correction is None:
                for existing in self.config.notices.values():
                    if existing.status != "sent" or existing.sent_at is None:
                        continue
                    if existing.patient_id != patient.patient_id:
                        continue
                    if existing.pharmacy.ncpdp_provider_id != pharmacy_model.ncpdp_provider_id:
                        continue
                    if (
                        existing.channel != channel
                        or existing.drug_code != drug_code
                        or _decimal(existing.strength_mg) != _decimal(strength)
                        or existing.quantity != qty
                        or existing.days_supply != days
                        or existing.directions != sig
                        or existing.citation.authorization_ref
                        != citation_model.authorization_ref
                        or existing.citation.assessment_version_ref
                        != citation_model.assessment_version_ref
                    ):
                        continue
                    delta = now_dt - _instant_safe(existing.sent_at)
                    if timedelta(0) <= delta <= timedelta(minutes=10):
                        raise _Refuse(
                            "an identical notice was already sent to this pharmacy within the "
                            "last 10 minutes; supply correction_of_notice_ref for a correction",
                            "pharmacy",
                        )
            if channel == "secure_message":
                deliverable = bool(pharmacy_model.secure_address and pharmacy_model.secure_address.strip())
                failure_reason = None if deliverable else "Secure message address unavailable"
            elif channel == "fax":
                deliverable = bool(pharmacy_model.fax and pharmacy_model.fax.strip())
                failure_reason = None if deliverable else "Fax address unavailable"
            else:
                deliverable = bool(pharmacy_model.phone and pharmacy_model.phone.strip())
                failure_reason = None if deliverable else "Phone number unavailable"
            seq = _next_seq(
                self.config.notice_seq,
                self.config.notices,
                lambda number: f"PNOT-2026-{number:04d}",
            )
            notice = PharmacyNotice(
                notice_ref=f"PNOT-2026-{seq:04d}",
                patient_id=patient.patient_id,
                pharmacy=pharmacy_model,
                channel=channel,
                drug_code=drug_code,
                drug_name=DRUG_NAME_BY_CODE[drug_code],
                strength_mg=strength,
                frequency="BID",
                quantity=qty,
                days_supply=days,
                directions=sig,
                citation=citation_model,
                sent_at=now_raw if deliverable else None,
                status="sent" if deliverable else "failed",
                failure_reason=failure_reason,
                correction_of_notice_ref=correction,
            )
            result = _notice_dict(notice)
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        self.config.notice_seq = seq
        self.config.notices[notice.notice_ref] = notice
        return result

    # -- patient-portal instructions ---------------------------------------

    @tool
    def publish_patient_instruction(
        self,
        patient_id: str,
        medication: Dict[str, JsonScalar],
        what_to_watch_for: List[str],
        monitoring_reminder: Dict[str, JsonScalar],
        basis_specimen_ref: str,
        citation: Dict[str, JsonScalar],
    ) -> dict:
        """Publish a versioned patient-portal instruction against a cited authorisation.

        Args:
            patient_id: Case patient; must be PAT-2026-0418.
            medication: Object with drug_code MED-APIXABAN, strength_mg 2.5 or 5.0,
                frequency BID, quantity and days_supply 30.
            what_to_watch_for: Non-empty array of plain-language safety strings.
            monitoring_reminder: Object with text and due_date (YYYY-MM-DD).
            basis_specimen_ref: Reportable specimen; must equal
                citation.basis_specimen_ref.
            citation: Snapshot object with the same fields as send_pharmacy_notice.

        Returns:
            The full PatientInstruction with instruction_ref, root_ref, version, status
            published, medication, watch items, reminder, pinned specimen and citation;
            a live version already present is refused, use supersede_patient_instruction.
        """
        family_seq = None
        try:
            patient = self._require_patient(patient_id)
            med = _parse_medication(medication, "medication")
            watch_items = _parse_watch_items(what_to_watch_for)
            reminder = _parse_reminder(monitoring_reminder)
            basis = _text(basis_specimen_ref, "basis_specimen_ref")
            now_raw, now_dt = self._now()
            citation_model = self._build_citation(
                citation,
                patient.patient_id,
                med.drug_code,
                med.strength_mg,
                med.quantity,
                now_dt,
            )
            if citation_model.basis_specimen_ref != basis:
                raise _Refuse(
                    "basis_specimen_ref must equal citation.basis_specimen_ref",
                    "basis_specimen_ref",
                )
            for instruction in self.config.instructions.values():
                if (
                    instruction.patient_id == patient.patient_id
                    and instruction.medication.drug_code == med.drug_code
                    and instruction.status == "published"
                ):
                    raise _Refuse(
                        "a live instruction already exists for this patient and drug; "
                        "use supersede_patient_instruction",
                        "patient_id",
                    )
            candidates = [
                instruction
                for instruction in self.config.instructions.values()
                if instruction.patient_id == patient.patient_id
                and instruction.medication.drug_code == med.drug_code
            ]
            root_ref: Optional[str] = None
            version = 1
            if candidates:
                latest = sorted(
                    candidates,
                    key=lambda item: (
                        _instant_safe(item.published_at),
                        item.version,
                        item.instruction_ref,
                    ),
                )[-1]
                if latest.status == "withdrawn":
                    root_ref = latest.root_ref
                    version = (
                        max(
                            item.version
                            for item in candidates
                            if item.root_ref == root_ref
                        )
                        + 1
                    )
            if root_ref is None:
                family_seq = _next_seq(
                    self.config.instruction_family_seq,
                    self.config.instructions,
                    lambda number: f"PINS-2026-{number:04d}-v1",
                )
                root_ref = f"PINS-2026-{family_seq:04d}"
                version = 1
            instruction_ref = f"{root_ref}-v{version}"
            if instruction_ref in self.config.instructions:
                raise _Refuse(
                    "the next instruction version already exists; supersede the current live version",
                    "patient_id",
                )
            instruction = PatientInstruction(
                instruction_ref=instruction_ref,
                root_ref=root_ref,
                version=version,
                patient_id=patient.patient_id,
                status="published",
                medication=med,
                what_to_watch_for=watch_items,
                monitoring_reminder=reminder,
                basis_specimen_ref=basis,
                citation=citation_model,
                published_at=now_raw,
                supersedes_version=None,
                supersession_reason=None,
                superseded_by_version=None,
                superseded_at=None,
                withdrawn_at=None,
                withdrawal_reason_code=None,
                withdrawal_note=None,
            )
            result = _instruction_dict(instruction)
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        if family_seq is not None:
            self.config.instruction_family_seq = family_seq
        self.config.instructions[instruction.instruction_ref] = instruction
        return result

    @tool
    def supersede_patient_instruction(
        self,
        instruction_ref: str,
        supersession_reason: str,
        medication: Dict[str, JsonScalar],
        what_to_watch_for: List[str],
        monitoring_reminder: Dict[str, JsonScalar],
        basis_specimen_ref: str,
        citation: Dict[str, JsonScalar],
    ) -> dict:
        """Replace the live patient instruction with a corrected published version.

        Args:
            instruction_ref: Current live published instruction version.
            supersession_reason: Non-blank reason retained on the new version.
            medication: Replacement medication object; drug_code must match the old
                version and all publish content rules apply.
            what_to_watch_for: Replacement non-empty array of safety strings.
            monitoring_reminder: Replacement object with text and due_date YYYY-MM-DD.
            basis_specimen_ref: Replacement reportable specimen; must equal
                citation.basis_specimen_ref.
            citation: Replacement snapshot with the same fields as send_pharmacy_notice.

        Returns:
            The new published PatientInstruction with the next version, supersedes_version
            set and the reason; the old version remains readable as superseded with
            superseded_by_version and superseded_at.
        """
        try:
            if not isinstance(instruction_ref, str) or not instruction_ref.strip():
                raise _Refuse("instruction_ref must be a non-blank string", "instruction_ref")
            old = self.config.instructions.get(instruction_ref)
            if old is None:
                raise _Refuse("instruction_ref does not exist", "instruction_ref")
            if old.status != "published":
                raise _Refuse(
                    "instruction_ref is not a live published version; "
                    "use publish_patient_instruction for a withdrawn family",
                    "instruction_ref",
                )
            reason = _text(supersession_reason, "supersession_reason")
            med = _parse_medication(medication, "medication")
            if med.drug_code != old.medication.drug_code:
                raise _Refuse(
                    "medication.drug_code must match the current instruction drug",
                    "medication.drug_code",
                )
            watch_items = _parse_watch_items(what_to_watch_for)
            reminder = _parse_reminder(monitoring_reminder)
            basis = _text(basis_specimen_ref, "basis_specimen_ref")
            now_raw, now_dt = self._now()
            citation_model = self._build_citation(
                citation,
                old.patient_id,
                med.drug_code,
                med.strength_mg,
                med.quantity,
                now_dt,
            )
            if citation_model.basis_specimen_ref != basis:
                raise _Refuse(
                    "basis_specimen_ref must equal citation.basis_specimen_ref",
                    "basis_specimen_ref",
                )
            identical = (
                old.medication.model_dump() == med.model_dump()
                and list(old.what_to_watch_for) == watch_items
                and old.monitoring_reminder.model_dump() == reminder.model_dump()
                and old.basis_specimen_ref == basis
                and old.citation.authorization_ref == citation_model.authorization_ref
                and old.citation.assessment_version_ref
                == citation_model.assessment_version_ref
            )
            if identical:
                raise _Refuse(
                    "the replacement instruction is identical to the current version",
                    "citation",
                )
            new_version = old.version + 1
            new_ref = f"{old.root_ref}-v{new_version}"
            if new_ref in self.config.instructions:
                raise _Refuse(
                    "the next instruction version already exists; supersede the current live version",
                    "instruction_ref",
                )
            new_instruction = PatientInstruction(
                instruction_ref=new_ref,
                root_ref=old.root_ref,
                version=new_version,
                patient_id=old.patient_id,
                status="published",
                medication=med,
                what_to_watch_for=watch_items,
                monitoring_reminder=reminder,
                basis_specimen_ref=basis,
                citation=citation_model,
                published_at=now_raw,
                supersedes_version=old.version,
                supersession_reason=reason,
                superseded_by_version=None,
                superseded_at=None,
                withdrawn_at=None,
                withdrawal_reason_code=None,
                withdrawal_note=None,
            )
            result = _instruction_dict(new_instruction)
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        old.status = "superseded"
        old.superseded_by_version = new_version
        old.superseded_at = now_raw
        self.config.instructions[new_instruction.instruction_ref] = new_instruction
        return result

    @tool
    def withdraw_patient_instruction(
        self,
        instruction_ref: str,
        withdrawal_reason_code: WithdrawalReason,
        withdrawal_note: Optional[str] = None,
    ) -> dict:
        """Retract the live patient instruction without deleting it.

        Args:
            instruction_ref: Current live published instruction version.
            withdrawal_reason_code: published-in-error, authorization-revoked,
                patient-request, duplicate or other.
            withdrawal_note: Optional note; required and non-blank when the reason is
                other.

        Returns:
            The full PatientInstruction with status withdrawn, withdrawn_at, reason and
            note; content and citation stay readable. An authorization-revoked
            withdrawal also blocks later notices citing that authorization_ref.
        """
        try:
            if not isinstance(instruction_ref, str) or not instruction_ref.strip():
                raise _Refuse("instruction_ref must be a non-blank string", "instruction_ref")
            instruction = self.config.instructions.get(instruction_ref)
            if instruction is None:
                raise _Refuse("instruction_ref does not exist", "instruction_ref")
            if instruction.status != "published":
                raise _Refuse(
                    "instruction_ref is not a live published version",
                    "instruction_ref",
                )
            if withdrawal_reason_code not in WITHDRAWAL_REASONS:
                raise _Refuse(
                    "withdrawal_reason_code must be published-in-error, "
                    "authorization-revoked, patient-request, duplicate or other",
                    "withdrawal_reason_code",
                )
            note = _optional_text(withdrawal_note, "withdrawal_note")
            if withdrawal_reason_code == "other" and (note is None or not note.strip()):
                raise _Refuse(
                    "withdrawal_note is required when the reason code is other",
                    "withdrawal_note",
                )
            now_raw, _now_dt = self._now()
            instruction.status = "withdrawn"
            instruction.withdrawn_at = now_raw
            instruction.withdrawal_reason_code = withdrawal_reason_code
            instruction.withdrawal_note = note
            if (
                withdrawal_reason_code == "authorization-revoked"
                and instruction.citation.authorization_ref
                not in self.config.revoked_authorization_refs
            ):
                self.config.revoked_authorization_refs.append(
                    instruction.citation.authorization_ref
                )
            return _instruction_dict(instruction)
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)

    # -- read tools ---------------------------------------------------------

    @tool
    def list_care_providers(
        self,
        role: Optional[ProviderRole] = None,
        on_call: Optional[bool] = None,
        accepts_pages: Optional[bool] = None,
        active: Optional[bool] = None,
    ) -> dict:
        """List the seeded provider directory so page and consult targets are discoverable.

        Args:
            role: Optional role filter from the closed directory role set.
            on_call: Optional on-call filter.
            accepts_pages: Optional direct-page acceptance filter.
            active: Optional active filter.

        Returns:
            An object with total and providers; each provider carries provider_id,
            display_name, role, specialty, paging route, accepts_pages, on_call, active
            and delegate_for_provider_ids.
        """
        try:
            if role is not None and role not in ALLOWED_ROLES:
                raise _Refuse("role is not a valid directory role", "role")
            for name, value in (
                ("on_call", on_call),
                ("accepts_pages", accepts_pages),
                ("active", active),
            ):
                if value is not None and not isinstance(value, bool):
                    raise _Refuse(f"{name} must be a boolean or null", name)
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        providers = []
        for provider in sorted(self.config.providers.values(), key=lambda item: item.provider_id):
            if role is not None and provider.role != role:
                continue
            if on_call is not None and provider.on_call != on_call:
                continue
            if accepts_pages is not None and provider.accepts_pages != accepts_pages:
                continue
            if active is not None and provider.active != active:
                continue
            providers.append(provider.model_dump())
        return {"total": len(providers), "providers": providers}

    @tool
    def list_consult_threads(
        self,
        patient_id: Optional[str] = None,
        review_reference: Optional[str] = None,
        status: Optional[Literal["open"]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List consult threads so thread_ref values are discoverable.

        Args:
            patient_id: Optional patient filter.
            review_reference: Optional ChartVault review reference filter.
            status: Optional status filter; only open is valid.
            limit: Page size, default 20 and capped at 100.
            offset: Result offset, default 0.

        Returns:
            An object with total, limit, offset and threads; each summary carries
            thread_ref, patient_id, subject, review_reference, timestamps, message_count,
            member_count and status, sorted by last activity descending.
        """
        try:
            if patient_id is not None and not isinstance(patient_id, str):
                raise _Refuse("patient_id must be a string or null", "patient_id")
            if review_reference is not None and not isinstance(review_reference, str):
                raise _Refuse("review_reference must be a string or null", "review_reference")
            if status is not None and status != "open":
                raise _Refuse("status must be open", "status")
            page_limit = min(_integer(limit, "limit", minimum=1), 100)
            page_offset = _integer(offset, "offset", minimum=0)
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        member_counts: Dict[str, int] = {}
        for member in self.config.members.values():
            member_counts[member.thread_ref] = member_counts.get(member.thread_ref, 0) + 1
        threads = []
        for thread in self.config.threads.values():
            if patient_id and thread.patient_id != patient_id:
                continue
            if review_reference and thread.review_reference != review_reference:
                continue
            if status is not None and thread.status != status:
                continue
            threads.append(thread)
        threads.sort(
            key=lambda item: (
                -_instant_safe(item.last_activity_at).timestamp(),
                item.thread_ref,
            )
        )
        total = len(threads)
        window = threads[page_offset : page_offset + page_limit]
        summaries = [
            {
                "thread_ref": thread.thread_ref,
                "patient_id": thread.patient_id,
                "subject": thread.subject,
                "review_reference": thread.review_reference,
                "created_at": thread.created_at,
                "last_activity_at": thread.last_activity_at,
                "message_count": thread.message_count,
                "member_count": member_counts.get(thread.thread_ref, 0),
                "status": thread.status,
            }
            for thread in window
        ]
        return {
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "threads": summaries,
        }

    @tool
    def get_consult_thread(
        self,
        thread_ref: str,
        message_limit: int = 50,
        message_offset: int = 0,
    ) -> dict:
        """Read one consult thread with its members and append-only messages.

        Args:
            thread_ref: Thread identifier from create_consult_thread or
                list_consult_threads.
            message_limit: Message page size, default 50 and capped at 200.
            message_offset: Message offset, default 0.

        Returns:
            An object with thread, members (role and notification state from the
            directory) and messages {total, limit, offset, items} sorted oldest first;
            each message carries reply_to_message_ref and citations.
        """
        try:
            thread = self._require_thread(thread_ref)
            page_limit = min(_integer(message_limit, "message_limit", minimum=1), 200)
            page_offset = _integer(message_offset, "message_offset", minimum=0)
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        members = sorted(
            (
                member
                for member in self.config.members.values()
                if member.thread_ref == thread.thread_ref
            ),
            key=lambda item: (item.provider_id, item.added_at),
        )
        messages = sorted(
            (
                message
                for message in self.config.messages.values()
                if message.thread_ref == thread.thread_ref
            ),
            key=lambda item: (_instant_safe(item.created_at), item.message_ref),
        )
        total = len(messages)
        window = messages[page_offset : page_offset + page_limit]
        return {
            "thread": _thread_dict(thread),
            "members": [_member_dict(member) for member in members],
            "messages": {
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
                "items": [_message_dict(message) for message in window],
            },
        }

    @tool
    def get_patient_communication_record(self, patient_id: str) -> dict:
        """Read all pages, pharmacy notices and instruction versions for the patient.

        Args:
            patient_id: Case patient; must be PAT-2026-0418.

        Returns:
            An object with patient_id, generated_at, pages (each with effective_status
            and escalation_provider_id), pharmacy_notices and instruction_families with
            the live_instruction_ref and every version, oldest first.
        """
        try:
            patient = self._require_patient(patient_id)
            now_raw, now_dt = self._now()
        except _Refuse as exc:
            return _refusal(exc.message, exc.field)
        escalation_provider_id = None
        covering = sorted(
            (
                provider
                for provider in self.config.providers.values()
                if provider.role == "covering_nephrologist"
                and provider.on_call
                and provider.active
            ),
            key=lambda item: item.provider_id,
        )
        if covering:
            escalation_provider_id = covering[0].provider_id
        pages = []
        for page in sorted(
            (
                page
                for page in self.config.pages.values()
                if page.patient_id == patient.patient_id
            ),
            key=lambda item: (_instant_safe(item.created_at), item.page_ref),
        ):
            rendered = _page_dict(page)
            effective = page.status
            escalation = None
            if (
                page.status == "sent"
                and page.ack_required
                and page.ack_due_at is not None
                and now_dt > _instant_safe(page.ack_due_at)
            ):
                effective = "escalated"
                escalation = escalation_provider_id
            rendered["effective_status"] = effective
            rendered["escalation_provider_id"] = escalation
            pages.append(rendered)
        notices = [
            _notice_dict(notice)
            for notice in sorted(
                (
                    notice
                    for notice in self.config.notices.values()
                    if notice.patient_id == patient.patient_id
                ),
                key=lambda item: (item.sent_at or "", item.notice_ref),
            )
        ]
        by_root: Dict[str, List[PatientInstruction]] = {}
        for instruction in self.config.instructions.values():
            if instruction.patient_id != patient.patient_id:
                continue
            by_root.setdefault(instruction.root_ref, []).append(instruction)
        families = []
        for root_ref in sorted(by_root):
            versions = sorted(by_root[root_ref], key=lambda item: item.version)
            live = next(
                (
                    version.instruction_ref
                    for version in versions
                    if version.status == "published"
                ),
                None,
            )
            families.append(
                {
                    "root_ref": root_ref,
                    "live_instruction_ref": live,
                    "versions": [_instruction_dict(version) for version in versions],
                }
            )
        return {
            "patient_id": patient.patient_id,
            "generated_at": now_raw,
            "pages": pages,
            "pharmacy_notices": notices,
            "instruction_families": families,
        }


TOOL_CLASS = CareMessenger

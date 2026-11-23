"""LoanDesk: incoming-loan console for CityMuseum's registrar and loans coordinator.

Records loan requests, versioned USD terms, approve/refuse/withdraw/reinstate decisions and the
current loan standing that SelectionDesk reads before approving an exhibition selection.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on host tz database
    from zoneinfo import ZoneInfo

    _CHICAGO = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CHICAGO = None

# ---------------------------------------------------------------- fixed context
EXHIBITION_REFERENCE = "WORKING-WATER"
EXHIBITION_TITLE = "Working Water: Port Agnes Harbor Trades"
VENUE = "River Gallery"
OPENS = "2026-10-03"
CLOSES = "2027-01-10"
GUIDE_FREEZE = "2026-09-18"
PUBLIC_HOURS = "Tue-Sun 10:00-17:00"
TIME_ZONE = "America/Chicago"
CURRENCY = "USD"
ACTOR = "CityMuseum Registrar"

STATUS_VALUES = ("requested", "terms_recorded", "approved", "refused", "withdrawn")
DECISION_VALUES = ("approved", "refused", "withdrawn", "reinstated")
LOAN_PURPOSE_CODES = (
    "exhibition_display",
    "long_term_loan",
    "study_research",
    "photography_publication",
    "conservation_treatment",
    "touring_exhibition",
)
LENDER_TYPE_CODES = (
    "museum_institution",
    "historical_society",
    "private_individual",
    "private_estate",
    "corporate_collection",
    "gallery_dealer",
)
INSURANCE_BASIS_CODES = (
    "commercial_policy",
    "federal_indemnity",
    "municipal_self_insurance",
    "lender_retained_risk",
)
VALUATION_BASIS_CODES = (
    "lender_declared",
    "museum_appraisal",
    "insurance_schedule",
    "agreed_value",
)
COURIER_ARRANGEMENT_CODES = (
    "no_courier",
    "lender_courier_accompanies",
    "museum_courier_collects",
    "fine_art_transport_agent",
)
REFUSAL_REASON_CODES = (
    "lender_declined",
    "object_unavailable",
    "object_committed_elsewhere",
    "valuation_not_agreed",
    "insurance_unavailable",
    "condition_unacceptable",
    "rights_restriction",
    "period_not_covered",
    "duplicate_request",
)
WITHDRAWAL_REASON_CODES = (
    "lender_withdrew",
    "object_recalled",
    "insurance_lapsed",
    "terms_not_agreed",
    "reference_raised_in_error",
)
CORRECTION_REASON_CODES = (
    "miskeyed_object_number",
    "miskeyed_lender",
    "miskeyed_date",
    "citation_corrected",
    "other_correction",
)
DISPLAY_LOCATION_CODES = (
    "river_gallery_working_water",
    "river_gallery_case_3",
    "river_gallery_wall_east",
)
EVENT_TYPES = (
    "loan_registered",
    "loan_request_corrected",
    "terms_recorded",
    "terms_revised",
    "loan_approved",
    "loan_refused",
    "loan_withdrawn",
    "loan_reinstated",
)
DRAFT_STATUSES = ("open", "registered", "discarded")
OPEN_STATUSES = ("requested", "terms_recorded", "approved")

AUTHORING_POLICY = {
    "seed": ["/lenders", "/drafts", "/loans", "/loan_terms", "/loan_decisions", "/loan_events"],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {
        "/lenders": {
            "key": "lender_reference",
            "counter": "/lender_seq",
            "counter_prefix": "LND-",
            "counter_offset": 0,
        },
        "/drafts": {
            "key": "draft_reference",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-2026-",
            "counter_offset": 0,
        },
        "/loans": {
            "key": "loan_reference",
            "counter": "/loan_seq",
            "counter_prefix": "LOAN-2026-",
            "counter_offset": 0,
        },
        "/loan_terms": {"key": "terms_id"},
        "/loan_decisions": {
            "key": "decision_reference",
            "counter": "/decision_seq",
            "counter_prefix": "DEC-2026-",
            "counter_offset": 0,
        },
        "/loan_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_offset": 0,
        },
    },
}

# ---------------------------------------------------------------- closed types
LenderTypeCode = Literal[
    "museum_institution",
    "historical_society",
    "private_individual",
    "private_estate",
    "corporate_collection",
    "gallery_dealer",
]
LoanPurposeCode = Literal[
    "exhibition_display",
    "long_term_loan",
    "study_research",
    "photography_publication",
    "conservation_treatment",
    "touring_exhibition",
]
InsuranceBasisCode = Literal[
    "commercial_policy",
    "federal_indemnity",
    "municipal_self_insurance",
    "lender_retained_risk",
]
ValuationBasisCode = Literal[
    "lender_declared", "museum_appraisal", "insurance_schedule", "agreed_value"
]
CourierArrangementCode = Literal[
    "no_courier",
    "lender_courier_accompanies",
    "museum_courier_collects",
    "fine_art_transport_agent",
]
RefusalReasonCode = Literal[
    "lender_declined",
    "object_unavailable",
    "object_committed_elsewhere",
    "valuation_not_agreed",
    "insurance_unavailable",
    "condition_unacceptable",
    "rights_restriction",
    "period_not_covered",
    "duplicate_request",
]
WithdrawalReasonCode = Literal[
    "lender_withdrew",
    "object_recalled",
    "insurance_lapsed",
    "terms_not_agreed",
    "reference_raised_in_error",
]
CorrectionReasonCode = Literal[
    "miskeyed_object_number",
    "miskeyed_lender",
    "miskeyed_date",
    "citation_corrected",
    "other_correction",
]
DisplayLocationCode = Literal[
    "river_gallery_working_water", "river_gallery_case_3", "river_gallery_wall_east"
]
LoanStatus = Literal["requested", "terms_recorded", "approved", "refused", "withdrawn"]
DecisionKind = Literal["approved", "refused", "withdrawn", "reinstated"]
DraftStatus = Literal["open", "registered", "discarded"]
EventType = Literal[
    "loan_registered",
    "loan_request_corrected",
    "terms_recorded",
    "terms_revised",
    "loan_approved",
    "loan_refused",
    "loan_withdrawn",
    "loan_reinstated",
]

FieldValue = Optional[Union[str, int, float, bool]]

# ---------------------------------------------------------------- validation
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_COUNTRY_RE = re.compile(r"^[A-Za-z]{2}$")


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("instant must be a string")
    text = value.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _ref_ordinal(reference: str) -> int:
    """Numeric suffix of an identifier such as LOAN-2026-0012, used for stable ordering."""
    suffix = str(reference).rsplit("-", 1)[-1]
    try:
        return int(suffix)
    except (TypeError, ValueError):
        return 0


def _fallback_offset(dt_utc: datetime) -> int:
    month, day = dt_utc.month, dt_utc.day
    if 4 <= month <= 10:
        return -5
    if month == 3:
        return -5 if day >= 8 else -6
    if month == 11:
        return -5 if day <= 1 else -6
    return -6


def _local_dt(dt_utc: datetime) -> datetime:
    if _CHICAGO is not None:
        return dt_utc.astimezone(_CHICAGO)
    return dt_utc.astimezone(timezone(timedelta(hours=_fallback_offset(dt_utc))))


def _parse_local_date(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be a string")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("date must be exactly YYYY-MM-DD")
    return parsed


def _require_str(
    value, field: str, *, non_empty: bool = True, allow_none: bool = False
) -> Optional[str]:
    if value is None:
        if allow_none:
            return None
        raise _Refusal("invalid_argument", f"{field} is required.", field)
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string.", field)
    if non_empty and not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer.", field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_argument", f"{field} must be a boolean.", field)
    return value


def _require_code(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "invalid_code",
            f"{field} must be one of: {', '.join(allowed)}.",
            field,
        )
    return value


def _require_date(value, field: str) -> date:
    try:
        return _parse_local_date(value)
    except (ValueError, TypeError):
        raise _Refusal(
            "invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form.", field
        )


def _require_money(value, field: str, *, allow_zero: bool, code: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", f"{field} must be a USD number.", field)
    if isinstance(value, float) and not math.isfinite(value):
        raise _Refusal("invalid_argument", f"{field} must be a finite number.", field)
    if abs(value) > 10**12:
        raise _Refusal("invalid_argument", f"{field} is out of range.", field)
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise _Refusal("invalid_argument", f"{field} must be a USD number.", field)
    if amount < 0 or (amount == 0 and not allow_zero):
        raise _Refusal(
            code,
            f"{field} must be {'zero or greater' if allow_zero else 'greater than zero'} in USD.",
            field,
        )
    return float(amount)


def _require_str_list(value, field: str) -> List[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise _Refusal("invalid_argument", f"{field} must be an array of strings.", field)
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise _Refusal(
                "invalid_argument", f"{field}[{index}] must be a string.", field
            )
    return list(value)


def _require_page(limit, offset, max_limit: int):
    limit = _require_int(limit, "limit")
    offset = _require_int(offset, "offset")
    if limit < 1 or limit > max_limit:
        raise _Refusal(
            "invalid_argument", f"limit must be between 1 and {max_limit}.", "limit"
        )
    if offset < 0:
        raise _Refusal("invalid_argument", "offset must be zero or greater.", "offset")
    return limit, offset


# ---------------------------------------------------------------- models
class Lender(BaseModel):
    lender_reference: str = Field(description="Immutable lender identifier such as LND-0001.")
    lender_name: str
    lender_type_code: LenderTypeCode
    contact_name: str
    contact_email: str
    contact_phone: Optional[str] = None
    address_line1: Optional[str] = None
    address_line2: Optional[str] = None
    city: Optional[str] = None
    region: Optional[str] = None
    postal_code: Optional[str] = None
    country_code: str = "US"
    is_active: bool = True
    note: Optional[str] = None
    created_at: str
    updated_at: str


class LoanRequestDraft(BaseModel):
    draft_reference: str
    object_number: str
    attribution_version_cited: int
    object_name_as_cited: str
    title_as_cited: Optional[str] = None
    department_code: str
    lender_reference: str
    loan_purpose_code: LoanPurposeCode
    request_received_date: str
    requested_by: str
    note: Optional[str] = None
    status: DraftStatus = "open"
    registered_loan_reference: Optional[str] = None
    created_at: str
    updated_at: str


class LoanRecord(BaseModel):
    loan_reference: str
    object_number: str
    attribution_version_cited: int
    object_name_as_cited: str
    title_as_cited: Optional[str] = None
    department_code: str
    lender_reference: str
    loan_purpose_code: LoanPurposeCode
    exhibition_reference: str = EXHIBITION_REFERENCE
    request_received_date: str
    requested_by: str
    status: LoanStatus = "requested"
    current_terms_version: Optional[int] = None
    approved_terms_version: Optional[int] = None
    refusal_reason_code: Optional[RefusalReasonCode] = None
    withdrawal_reason_code: Optional[WithdrawalReasonCode] = None
    note: Optional[str] = None
    created_at: str
    updated_at: str


class LoanTermsVersion(BaseModel):
    terms_id: str = Field(description="Composite identifier <loan_reference>:<terms_version>.")
    loan_reference: str
    terms_version: int
    loan_period_start: str
    loan_period_end: str
    display_location_code: DisplayLocationCode
    valuation_usd: float
    valuation_basis_code: ValuationBasisCode
    loan_fee_usd: Optional[float] = None
    insurance_basis_code: InsuranceBasisCode
    insurance_evidence_reference: Optional[str] = None
    courier_arrangement_code: CourierArrangementCode
    condition_report_required: bool = False
    credit_line_required: str
    special_conditions: List[str] = Field(default_factory=list)
    lender_agreement_reference: str
    lender_agreement_signed_date: Optional[str] = None
    terms_status: Literal["current", "superseded"] = "current"
    supersedes_version: Optional[int] = None
    recorded_at: str
    recorded_by: str = ACTOR
    note: Optional[str] = None


class LoanDecision(BaseModel):
    decision_reference: str
    loan_reference: str
    terms_version: Optional[int] = None
    decision: DecisionKind
    reason_code: Optional[Union[RefusalReasonCode, WithdrawalReasonCode]] = None
    note: Optional[str] = None
    decided_by: str = ACTOR
    decided_at: str
    standing_after: LoanStatus
    supersedes_decision_reference: Optional[str] = None


class LoanEvent(BaseModel):
    event_id: str
    loan_reference: str
    event_type: EventType
    at: str
    actor: str = ACTOR
    reason_code: Optional[
        Union[RefusalReasonCode, WithdrawalReasonCode, CorrectionReasonCode]
    ] = None
    changed_fields: Dict[str, FieldValue] = Field(default_factory=dict)


def _opening_lenders() -> Dict[str, Lender]:
    specs = [
        (
            "LND-0001",
            "Port Agnes Historical Society",
            "historical_society",
            "Reference Desk",
            "collections@portagneshistory.org",
            "218-555-0142",
            "12 Harbor Street",
            None,
            "Port Agnes",
            "MN",
            "55603",
            "2026-06-02T15:10:00+00:00",
        ),
        (
            "LND-0002",
            "Lake Superior Maritime Museum",
            "museum_institution",
            "Registrar's Office",
            "registrar@lsmm.org",
            "218-555-0177",
            "600 Lake Avenue",
            None,
            "Duluth",
            "MN",
            "55802",
            "2026-06-02T15:12:00+00:00",
        ),
        (
            "LND-0003",
            "Halvorsen Family Estate",
            "private_estate",
            "Ingrid Halvorsen",
            "i.halvorsen@halvorsenestate.org",
            "218-555-0193",
            "PO Box 418",
            None,
            "Port Agnes",
            "MN",
            "55603",
            "2026-06-03T14:40:00+00:00",
        ),
        (
            "LND-0004",
            "North Shore Grain Company Collection",
            "corporate_collection",
            "Corporate Archives",
            "archives@northshoregrain.com",
            "218-555-0121",
            "1400 Dock Street",
            None,
            "Duluth",
            "MN",
            "55802",
            "2026-06-04T16:05:00+00:00",
        ),
    ]
    out: Dict[str, Lender] = {}
    for (
        reference,
        name,
        type_code,
        contact,
        email,
        phone,
        line1,
        line2,
        city,
        region,
        postal,
        created,
    ) in specs:
        out[reference] = Lender(
            lender_reference=reference,
            lender_name=name,
            lender_type_code=type_code,
            contact_name=contact,
            contact_email=email,
            contact_phone=phone,
            address_line1=line1,
            address_line2=line2,
            city=city,
            region=region,
            postal_code=postal,
            country_code="US",
            is_active=True,
            note=None,
            created_at=created,
            updated_at=created,
        )
    return out


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    lenders: Dict[str, Lender] = Field(default_factory=_opening_lenders)
    drafts: Dict[str, LoanRequestDraft] = Field(default_factory=dict)
    loans: Dict[str, LoanRecord] = Field(default_factory=dict)
    loan_terms: Dict[str, LoanTermsVersion] = Field(default_factory=dict)
    loan_decisions: Dict[str, LoanDecision] = Field(default_factory=dict)
    loan_events: Dict[str, LoanEvent] = Field(default_factory=dict)
    lender_seq: int = 4
    draft_seq: int = 0
    loan_seq: int = 0
    decision_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    Lender,
    LoanRequestDraft,
    LoanRecord,
    LoanTermsVersion,
    LoanDecision,
    LoanEvent,
    MainModel,
]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants a Seed or Advance author may not break."""
    loans = after.get("loans") or {}
    lenders = after.get("lenders") or {}
    drafts = after.get("drafts") or {}
    terms = after.get("loan_terms") or {}
    decisions = after.get("loan_decisions") or {}
    events = after.get("loan_events") or {}

    for reference, lender in lenders.items():
        if lender.get("lender_reference") != reference:
            raise ValueError(
                f"lenders[{reference}].lender_reference must equal {reference}"
            )
        if lender.get("lender_type_code") not in LENDER_TYPE_CODES:
            raise ValueError(
                f"lender {reference}.lender_type_code must be one of "
                f"{', '.join(LENDER_TYPE_CODES)}"
            )

    open_objects: Dict[str, str] = {}
    for reference, loan in loans.items():
        if loan.get("loan_reference") != reference:
            raise ValueError(
                f"loans[{reference}].loan_reference must equal {reference}"
            )
        lender_ref = loan.get("lender_reference")
        if lender_ref not in lenders:
            raise ValueError(
                f"loan {reference}.lender_reference {lender_ref} has no lender record; "
                f"add it under /lenders first"
            )
        status = loan.get("status")
        if status not in STATUS_VALUES:
            raise ValueError(
                f"loan {reference}.status must be one of {', '.join(STATUS_VALUES)}"
            )
        if status in OPEN_STATUSES:
            object_number = loan.get("object_number")
            if object_number in open_objects:
                raise ValueError(
                    f"loan {reference} and loan {open_objects[object_number]} both hold "
                    f"open loans for object_number {object_number}; refuse or withdraw one"
                )
            open_objects[object_number] = reference
        if status == "refused" and not loan.get("refusal_reason_code"):
            raise ValueError(
                f"loan {reference}.refusal_reason_code is required while status is refused"
            )
        if status == "withdrawn" and not loan.get("withdrawal_reason_code"):
            raise ValueError(
                f"loan {reference}.withdrawal_reason_code is required while status is withdrawn"
            )
        if status != "refused" and loan.get("refusal_reason_code"):
            raise ValueError(
                f"loan {reference}.refusal_reason_code must be null unless status is refused"
            )
        if status != "withdrawn" and loan.get("withdrawal_reason_code"):
            raise ValueError(
                f"loan {reference}.withdrawal_reason_code must be null unless status is withdrawn"
            )

    current_terms: Dict[str, int] = {}
    for terms_id, term in terms.items():
        if term.get("terms_id") != terms_id:
            raise ValueError(f"loan_terms[{terms_id}].terms_id must equal {terms_id}")
        loan_ref = term.get("loan_reference")
        if loan_ref not in loans:
            raise ValueError(
                f"terms {terms_id}.loan_reference {loan_ref} has no loan record"
            )
        version = term.get("terms_version")
        if not isinstance(version, int) or version < 1:
            raise ValueError(f"terms {terms_id}.terms_version must be an integer >= 1")
        if term.get("terms_status") == "current":
            if loan_ref in current_terms:
                raise ValueError(
                    f"loan {loan_ref} has two current terms versions "
                    f"({current_terms[loan_ref]} and {version})"
                )
            current_terms[loan_ref] = version
        supersedes = term.get("supersedes_version")
        if supersedes is not None:
            previous = terms.get(f"{loan_ref}:{supersedes}")
            if previous is None:
                raise ValueError(
                    f"terms {terms_id}.supersedes_version {supersedes} has no matching "
                    f"version for loan {loan_ref}"
                )
            if previous.get("terms_status") != "superseded":
                raise ValueError(
                    f"terms {loan_ref}:{supersedes}.terms_status must be superseded because "
                    f"version {version} supersedes it"
                )

    for reference, loan in loans.items():
        current = loan.get("current_terms_version")
        if current is not None and current_terms.get(reference) != current:
            raise ValueError(
                f"loan {reference}.current_terms_version {current} does not match its current "
                f"terms version {current_terms.get(reference)}"
            )
        if loan.get("status") == "approved":
            if loan.get("approved_terms_version") != current:
                raise ValueError(
                    f"loan {reference}.approved_terms_version must equal current_terms_version "
                    f"{current} while status is approved"
                )
        elif loan.get("approved_terms_version") is not None:
            raise ValueError(
                f"loan {reference}.approved_terms_version must be null unless status is approved"
            )

    for reference, draft in drafts.items():
        if draft.get("draft_reference") != reference:
            raise ValueError(
                f"drafts[{reference}].draft_reference must equal {reference}"
            )
        if draft.get("lender_reference") not in lenders:
            raise ValueError(
                f"draft {reference}.lender_reference {draft.get('lender_reference')} has no "
                f"lender record"
            )
        if draft.get("status") == "open":
            object_number = draft.get("object_number")
            if object_number in open_objects:
                raise ValueError(
                    f"draft {reference}.object_number {object_number} is already carried by "
                    f"open loan {open_objects[object_number]}"
                )

    for reference, decision in decisions.items():
        if decision.get("loan_reference") not in loans:
            raise ValueError(
                f"decision {reference}.loan_reference {decision.get('loan_reference')} has no "
                f"loan record"
            )
        if decision.get("decision") not in DECISION_VALUES:
            raise ValueError(
                f"decision {reference}.decision must be one of {', '.join(DECISION_VALUES)}"
            )

    for reference, event in events.items():
        if event.get("loan_reference") not in loans:
            raise ValueError(
                f"event {reference}.loan_reference {event.get('loan_reference')} has no loan "
                f"record"
            )
        if event.get("event_type") not in EVENT_TYPES:
            raise ValueError(
                f"event {reference}.event_type must be one of {', '.join(EVENT_TYPES)}"
            )


class LoanDesk:
    """Incoming-loan console for CityMuseum's registrar and loans coordinator."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
        payload: Dict[str, str] = {"code": code, "message": message}
        if field is not None:
            payload["field"] = field
        return {"error": payload}

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_iso(self) -> str:
        return self._now().isoformat()

    def _today(self) -> date:
        return _local_dt(self._now()).date()

    def _local_iso_now(self) -> str:
        return _local_dt(self._now()).isoformat()

    def _alloc_lender(self) -> str:
        while True:
            self.config.lender_seq += 1
            reference = f"LND-{self.config.lender_seq:04d}"
            if reference not in self.config.lenders:
                return reference

    def _alloc_draft(self) -> str:
        while True:
            self.config.draft_seq += 1
            reference = f"DRF-2026-{self.config.draft_seq:04d}"
            if reference not in self.config.drafts:
                return reference

    def _alloc_loan(self) -> str:
        while True:
            self.config.loan_seq += 1
            reference = f"LOAN-2026-{self.config.loan_seq:04d}"
            if reference not in self.config.loans:
                return reference

    def _alloc_decision(self) -> str:
        while True:
            self.config.decision_seq += 1
            reference = f"DEC-2026-{self.config.decision_seq:04d}"
            if reference not in self.config.loan_decisions:
                return reference

    def _alloc_event(self) -> str:
        while True:
            self.config.event_seq += 1
            reference = f"EVT-{self.config.event_seq:06d}"
            if reference not in self.config.loan_events:
                return reference

    def _append_event(
        self,
        loan_reference: str,
        event_type: str,
        changed_fields: Dict[str, FieldValue],
        reason_code: Optional[str] = None,
    ) -> LoanEvent:
        event_id = self._alloc_event()
        event = LoanEvent(
            event_id=event_id,
            loan_reference=loan_reference,
            event_type=event_type,
            at=self._now_iso(),
            actor=ACTOR,
            reason_code=reason_code,
            changed_fields=changed_fields,
        )
        self.config.loan_events[event_id] = event
        return event

    def _append_decision(
        self,
        loan_reference: str,
        decision: str,
        standing_after: str,
        terms_version: Optional[int],
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        supersedes: Optional[str] = None,
    ) -> LoanDecision:
        reference = self._alloc_decision()
        record = LoanDecision(
            decision_reference=reference,
            loan_reference=loan_reference,
            terms_version=terms_version,
            decision=decision,
            reason_code=reason_code,
            note=note,
            decided_by=ACTOR,
            decided_at=self._now_iso(),
            standing_after=standing_after,
            supersedes_decision_reference=supersedes,
        )
        self.config.loan_decisions[reference] = record
        return record

    def _current_terms(self, loan: LoanRecord) -> Optional[LoanTermsVersion]:
        if loan.current_terms_version is None:
            return None
        return self.config.loan_terms.get(
            f"{loan.loan_reference}:{loan.current_terms_version}"
        )

    def _terms_for(self, loan_reference: str) -> List[LoanTermsVersion]:
        items = [
            term
            for term in self.config.loan_terms.values()
            if term.loan_reference == loan_reference
        ]
        items.sort(key=lambda term: term.terms_version, reverse=True)
        return items

    def _decisions_for(self, loan_reference: str) -> List[LoanDecision]:
        items = [
            decision
            for decision in self.config.loan_decisions.values()
            if decision.loan_reference == loan_reference
        ]
        items.sort(key=lambda item: (item.decided_at, _ref_ordinal(item.decision_reference)))
        return items

    def _open_loan_for_object(
        self, object_number: str, exclude: Optional[str] = None
    ) -> Optional[LoanRecord]:
        for loan in sorted(
            self.config.loans.values(), key=lambda item: _ref_ordinal(item.loan_reference)
        ):
            if loan.loan_reference == exclude:
                continue
            if loan.object_number == object_number and loan.status in OPEN_STATUSES:
                return loan
        return None

    def _open_draft_for_object(
        self, object_number: str, exclude: Optional[str] = None
    ) -> Optional[LoanRequestDraft]:
        for draft in sorted(
            self.config.drafts.values(), key=lambda item: _ref_ordinal(item.draft_reference)
        ):
            if draft.draft_reference == exclude:
                continue
            if draft.object_number == object_number and draft.status == "open":
                return draft
        return None

    def _lender_or_refuse(self, lender_reference, *, require_active: bool) -> Lender:
        reference = _require_str(lender_reference, "lender_reference")
        lender = self.config.lenders.get(reference)
        if lender is None:
            raise _Refusal(
                "not_found",
                f"No lender with reference {reference}.",
                "lender_reference",
            )
        if require_active and not lender.is_active:
            raise _Refusal(
                "lender_inactive",
                f"Lender {reference} is inactive and cannot be cited by a new request.",
                "lender_reference",
            )
        return lender

    def _loan_or_refuse(self, loan_reference) -> LoanRecord:
        reference = _require_str(loan_reference, "loan_reference")
        loan = self.config.loans.get(reference)
        if loan is None:
            raise _Refusal(
                "not_found", f"No loan with reference {reference}.", "loan_reference"
            )
        return loan

    def _standing(self, loan: LoanRecord) -> str:
        if loan.status == "approved":
            if loan.approved_terms_version != loan.current_terms_version:
                return "terms_recorded"
        return loan.status

    # ------------------------------------------------------------ serializers
    @staticmethod
    def _lender_summary(lender: Lender) -> dict:
        return {
            "lender_reference": lender.lender_reference,
            "lender_name": lender.lender_name,
            "lender_type_code": lender.lender_type_code,
            "contact_name": lender.contact_name,
            "contact_email": lender.contact_email,
            "city": lender.city,
            "region": lender.region,
            "country_code": lender.country_code,
            "is_active": lender.is_active,
        }

    def _lender_full(self, lender: Lender) -> dict:
        loans = [
            {
                "loan_reference": loan.loan_reference,
                "object_number": loan.object_number,
                "status": loan.status,
            }
            for loan in sorted(
                self.config.loans.values(), key=lambda item: _ref_ordinal(item.loan_reference)
            )
            if loan.lender_reference == lender.lender_reference
        ]
        return {
            "lender_reference": lender.lender_reference,
            "lender_name": lender.lender_name,
            "lender_type_code": lender.lender_type_code,
            "contact_name": lender.contact_name,
            "contact_email": lender.contact_email,
            "contact_phone": lender.contact_phone,
            "address_line1": lender.address_line1,
            "address_line2": lender.address_line2,
            "city": lender.city,
            "region": lender.region,
            "postal_code": lender.postal_code,
            "country_code": lender.country_code,
            "is_active": lender.is_active,
            "note": lender.note,
            "created_at": lender.created_at,
            "updated_at": lender.updated_at,
            "loan_references": loans,
        }

    @staticmethod
    def _draft_full(draft: LoanRequestDraft) -> dict:
        return {
            "draft_reference": draft.draft_reference,
            "object_number": draft.object_number,
            "attribution_version_cited": draft.attribution_version_cited,
            "object_name_as_cited": draft.object_name_as_cited,
            "title_as_cited": draft.title_as_cited,
            "department_code": draft.department_code,
            "lender_reference": draft.lender_reference,
            "loan_purpose_code": draft.loan_purpose_code,
            "request_received_date": draft.request_received_date,
            "requested_by": draft.requested_by,
            "note": draft.note,
            "status": draft.status,
            "registered_loan_reference": draft.registered_loan_reference,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    @staticmethod
    def _terms_full(term: LoanTermsVersion) -> dict:
        return {
            "terms_id": term.terms_id,
            "loan_reference": term.loan_reference,
            "terms_version": term.terms_version,
            "loan_period_start": term.loan_period_start,
            "loan_period_end": term.loan_period_end,
            "display_location_code": term.display_location_code,
            "valuation_usd": term.valuation_usd,
            "valuation_basis_code": term.valuation_basis_code,
            "loan_fee_usd": term.loan_fee_usd,
            "insurance_basis_code": term.insurance_basis_code,
            "insurance_evidence_reference": term.insurance_evidence_reference,
            "courier_arrangement_code": term.courier_arrangement_code,
            "condition_report_required": term.condition_report_required,
            "credit_line_required": term.credit_line_required,
            "special_conditions": list(term.special_conditions),
            "lender_agreement_reference": term.lender_agreement_reference,
            "lender_agreement_signed_date": term.lender_agreement_signed_date,
            "terms_status": term.terms_status,
            "supersedes_version": term.supersedes_version,
            "recorded_at": term.recorded_at,
            "recorded_by": term.recorded_by,
            "note": term.note,
        }

    @staticmethod
    def _decision_full(decision: LoanDecision) -> dict:
        return {
            "decision_reference": decision.decision_reference,
            "loan_reference": decision.loan_reference,
            "terms_version": decision.terms_version,
            "decision": decision.decision,
            "reason_code": decision.reason_code,
            "note": decision.note,
            "decided_by": decision.decided_by,
            "decided_at": decision.decided_at,
            "standing_after": decision.standing_after,
            "supersedes_decision_reference": decision.supersedes_decision_reference,
        }

    @staticmethod
    def _event_full(event: LoanEvent) -> dict:
        return {
            "event_id": event.event_id,
            "loan_reference": event.loan_reference,
            "event_type": event.event_type,
            "at": event.at,
            "actor": event.actor,
            "reason_code": event.reason_code,
            "changed_fields": dict(event.changed_fields),
        }

    @staticmethod
    def _loan_base(loan: LoanRecord) -> dict:
        return {
            "loan_reference": loan.loan_reference,
            "object_number": loan.object_number,
            "attribution_version_cited": loan.attribution_version_cited,
            "object_name_as_cited": loan.object_name_as_cited,
            "title_as_cited": loan.title_as_cited,
            "department_code": loan.department_code,
            "lender_reference": loan.lender_reference,
            "loan_purpose_code": loan.loan_purpose_code,
            "exhibition_reference": loan.exhibition_reference,
            "request_received_date": loan.request_received_date,
            "requested_by": loan.requested_by,
            "status": loan.status,
            "current_terms_version": loan.current_terms_version,
            "approved_terms_version": loan.approved_terms_version,
            "refusal_reason_code": loan.refusal_reason_code,
            "withdrawal_reason_code": loan.withdrawal_reason_code,
            "note": loan.note,
            "created_at": loan.created_at,
            "updated_at": loan.updated_at,
        }

    def _build_terms_payload(
        self,
        *,
        loan_period_start,
        loan_period_end,
        display_location_code,
        valuation_usd,
        valuation_basis_code,
        loan_fee_usd,
        insurance_basis_code,
        insurance_evidence_reference,
        courier_arrangement_code,
        condition_report_required,
        credit_line_required,
        special_conditions,
        lender_agreement_reference,
        lender_agreement_signed_date,
        note,
    ) -> dict:
        start = _require_date(loan_period_start, "loan_period_start")
        end = _require_date(loan_period_end, "loan_period_end")
        exhibition_opens = _parse_local_date(OPENS)
        exhibition_closes = _parse_local_date(CLOSES)
        if start > exhibition_opens:
            raise _Refusal(
                "period_not_covered",
                f"Loan period {start.isoformat()} to {end.isoformat()} does not cover the "
                f"exhibition run {OPENS} to {CLOSES}.",
                "loan_period_start",
            )
        if end < exhibition_closes:
            raise _Refusal(
                "period_not_covered",
                f"Loan period {start.isoformat()} to {end.isoformat()} does not cover the "
                f"exhibition run {OPENS} to {CLOSES}.",
                "loan_period_end",
            )
        location = _require_code(
            display_location_code, "display_location_code", DISPLAY_LOCATION_CODES
        )
        valuation = _require_money(
            valuation_usd, "valuation_usd", allow_zero=False, code="valuation_invalid"
        )
        valuation_basis = _require_code(
            valuation_basis_code, "valuation_basis_code", VALUATION_BASIS_CODES
        )
        fee: Optional[float] = None
        if loan_fee_usd is not None:
            fee = _require_money(
                loan_fee_usd, "loan_fee_usd", allow_zero=True, code="fee_invalid"
            )
        insurance_basis = _require_code(
            insurance_basis_code, "insurance_basis_code", INSURANCE_BASIS_CODES
        )
        evidence = _require_str(
            insurance_evidence_reference,
            "insurance_evidence_reference",
            allow_none=True,
        )
        if insurance_basis != "lender_retained_risk":
            if evidence is None or not evidence.strip():
                raise _Refusal(
                    "insurance_evidence_missing",
                    "insurance_evidence_reference is required unless insurance_basis_code is "
                    "lender_retained_risk.",
                    "insurance_evidence_reference",
                )
        courier = _require_code(
            courier_arrangement_code, "courier_arrangement_code", COURIER_ARRANGEMENT_CODES
        )
        condition_required = _require_bool(
            condition_report_required, "condition_report_required"
        )
        credit_line = _require_str(credit_line_required, "credit_line_required")
        conditions = _require_str_list(special_conditions, "special_conditions")
        agreement_reference = _require_str(
            lender_agreement_reference, "lender_agreement_reference"
        )
        signed: Optional[str] = None
        if lender_agreement_signed_date is not None:
            signed_date = _require_date(
                lender_agreement_signed_date, "lender_agreement_signed_date"
            )
            if signed_date > self._today():
                raise _Refusal(
                    "lender_agreement_date_in_future",
                    f"lender_agreement_signed_date {signed_date.isoformat()} is later than the "
                    f"current local date {self._today().isoformat()}.",
                    "lender_agreement_signed_date",
                )
            signed = signed_date.isoformat()
        terms_note = _require_str(note, "note", non_empty=False, allow_none=True)
        return {
            "loan_period_start": start.isoformat(),
            "loan_period_end": end.isoformat(),
            "display_location_code": location,
            "valuation_usd": valuation,
            "valuation_basis_code": valuation_basis,
            "loan_fee_usd": fee,
            "insurance_basis_code": insurance_basis,
            "insurance_evidence_reference": evidence,
            "courier_arrangement_code": courier,
            "condition_report_required": condition_required,
            "credit_line_required": credit_line,
            "special_conditions": conditions,
            "lender_agreement_reference": agreement_reference,
            "lender_agreement_signed_date": signed,
            "note": terms_note,
        }

    # ------------------------------------------------------------ reference
    @tool
    def get_reference_data(self) -> dict:
        """Return every closed code catalog, the Working Water exhibition block and the current local clock.

        Pure read. Call before any write so no code, date boundary or exhibition value is guessed.

        Returns:
            dict: closed catalogs (status, decision, loan purpose, lender type, insurance basis,
            valuation basis, courier arrangement, refusal reason, withdrawal reason, correction
            reason, display location), the exhibition block, current_local_time in America/Chicago
            and current_utc_time.
        """
        return {
            "status_values": list(STATUS_VALUES),
            "decision_values": list(DECISION_VALUES),
            "loan_purpose_codes": list(LOAN_PURPOSE_CODES),
            "lender_type_codes": list(LENDER_TYPE_CODES),
            "insurance_basis_codes": list(INSURANCE_BASIS_CODES),
            "valuation_basis_codes": list(VALUATION_BASIS_CODES),
            "courier_arrangement_codes": list(COURIER_ARRANGEMENT_CODES),
            "refusal_reason_codes": list(REFUSAL_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
            "display_location_codes": list(DISPLAY_LOCATION_CODES),
            "event_types": list(EVENT_TYPES),
            "draft_status_values": list(DRAFT_STATUSES),
            "exhibition": {
                "exhibition_reference": EXHIBITION_REFERENCE,
                "title": EXHIBITION_TITLE,
                "venue": VENUE,
                "opens": OPENS,
                "closes": CLOSES,
                "guide_freeze_date": GUIDE_FREEZE,
                "public_hours": PUBLIC_HOURS,
                "time_zone": TIME_ZONE,
                "currency": CURRENCY,
            },
            "current_local_time": self._local_iso_now(),
            "current_utc_time": self._now_iso(),
        }

    # ------------------------------------------------------------ lenders
    @tool
    def list_lenders(
        self,
        lender_name: Optional[str] = None,
        lender_type_code: Optional[LenderTypeCode] = None,
        is_active: Optional[bool] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List lender records, newest first, so a request can cite an existing lender_reference.

        Args:
            lender_name: Case-insensitive substring of the lender name, e.g. "Historical".
            lender_type_code: Exact lender type from get_reference_data.
            is_active: true for lenders usable by a new request, false for deactivated lenders.
            limit: Page size 1-100; defaults to 20.
            offset: Records to skip; defaults to 0.

        Returns:
            dict: items of lender summaries, plus total, limit and offset. An unmatched filter
            yields an empty items array, not an error.
        """
        try:
            limit, offset = _require_page(limit, offset, 100)
            if lender_name is not None and not isinstance(lender_name, str):
                raise _Refusal("invalid_argument", "lender_name must be a string.", "lender_name")
            if lender_type_code is not None:
                _require_code(lender_type_code, "lender_type_code", LENDER_TYPE_CODES)
            if is_active is not None:
                _require_bool(is_active, "is_active")
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)
        rows = sorted(
            self.config.lenders.values(),
            key=lambda item: (item.created_at, _ref_ordinal(item.lender_reference)),
            reverse=True,
        )
        if lender_name is not None:
            needle = lender_name.lower()
            rows = [row for row in rows if needle in row.lender_name.lower()]
        if lender_type_code is not None:
            rows = [row for row in rows if row.lender_type_code == lender_type_code]
        if is_active is not None:
            rows = [row for row in rows if row.is_active is is_active]
        page = rows[offset : offset + limit]
        return {
            "items": [self._lender_summary(row) for row in page],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_lender(self, lender_reference: str) -> dict:
        """Read one lender with its full contact block and every loan reference recorded against it.

        Args:
            lender_reference: Lender identifier such as LND-0001, from list_lenders or a loan record.

        Returns:
            dict: the lender record plus loan_references, each with loan_reference, object_number
            and status. An unknown reference returns an error envelope.
        """
        try:
            reference = _require_str(lender_reference, "lender_reference")
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)
        lender = self.config.lenders.get(reference)
        if lender is None:
            return self._refuse(
                "not_found",
                f"No lender with reference {reference}.",
                "lender_reference",
            )
        return self._lender_full(lender)

    @tool
    def save_lender(
        self,
        lender_name: str,
        lender_type_code: LenderTypeCode,
        contact_name: str,
        contact_email: str,
        is_active: bool,
        lender_reference: Optional[str] = None,
        contact_phone: Optional[str] = None,
        address_line1: Optional[str] = None,
        address_line2: Optional[str] = None,
        city: Optional[str] = None,
        region: Optional[str] = None,
        postal_code: Optional[str] = None,
        country_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Create a lender or correct its contact block, type and active flag; lenders are never deleted.

        Deactivating a lender (is_active=false) blocks new drafts and registrations citing it but
        leaves existing loans and their cited lender untouched.

        Args:
            lender_name: Legal or operating name; non-empty.
            lender_type_code: Closed lender type from get_reference_data.
            contact_name: Contact person or office; non-empty.
            contact_email: Contact email address, validated for basic format.
            is_active: true when new requests may cite this lender.
            lender_reference: Existing lender to correct; omit to create a new lender.
            contact_phone: Contact telephone number.
            address_line1: First street address line.
            address_line2: Second street address line.
            city: Address city.
            region: Address state or region, e.g. MN.
            postal_code: Address postal code.
            country_code: ISO 3166-1 alpha-2 code; defaults to US on creation when omitted.
            note: Registrar note about the lender.

        Returns:
            dict: the saved lender record with lender_reference and its loan_references list.
        """
        try:
            name = _require_str(lender_name, "lender_name")
            type_code = _require_code(lender_type_code, "lender_type_code", LENDER_TYPE_CODES)
            contact = _require_str(contact_name, "contact_name")
            email = _require_str(contact_email, "contact_email")
            if not _EMAIL_RE.match(email):
                raise _Refusal(
                    "invalid_email",
                    f"contact_email {email} is not a plausible email address.",
                    "contact_email",
                )
            active = _require_bool(is_active, "is_active")
            phone = _require_str(contact_phone, "contact_phone", non_empty=False, allow_none=True)
            line1 = _require_str(address_line1, "address_line1", non_empty=False, allow_none=True)
            line2 = _require_str(address_line2, "address_line2", non_empty=False, allow_none=True)
            city_value = _require_str(city, "city", non_empty=False, allow_none=True)
            region_value = _require_str(region, "region", non_empty=False, allow_none=True)
            postal = _require_str(postal_code, "postal_code", non_empty=False, allow_none=True)
            country = _require_str(country_code, "country_code", allow_none=True) or "US"
            country = country.upper()
            if not _COUNTRY_RE.match(country):
                raise _Refusal(
                    "invalid_country_code",
                    "country_code must be a two-letter ISO 3166-1 alpha-2 code such as US.",
                    "country_code",
                )
            note_value = _require_str(note, "note", non_empty=False, allow_none=True)
            existing = None
            if lender_reference is not None:
                existing_ref = _require_str(lender_reference, "lender_reference")
                existing = self.config.lenders.get(existing_ref)
                if existing is None:
                    raise _Refusal(
                        "not_found",
                        f"No lender with reference {existing_ref}.",
                        "lender_reference",
                    )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)

        now = self._now_iso()
        if existing is None:
            reference = self._alloc_lender()
            record = Lender(
                lender_reference=reference,
                lender_name=name,
                lender_type_code=type_code,
                contact_name=contact,
                contact_email=email,
                contact_phone=phone,
                address_line1=line1,
                address_line2=line2,
                city=city_value,
                region=region_value,
                postal_code=postal,
                country_code=country,
                is_active=active,
                note=note_value,
                created_at=now,
                updated_at=now,
            )
            self.config.lenders[reference] = record
        else:
            record = existing.model_copy(
                update={
                    "lender_name": name,
                    "lender_type_code": type_code,
                    "contact_name": contact,
                    "contact_email": email,
                    "contact_phone": phone,
                    "address_line1": line1,
                    "address_line2": line2,
                    "city": city_value,
                    "region": region_value,
                    "postal_code": postal,
                    "country_code": country,
                    "is_active": active,
                    "note": note_value,
                    "updated_at": now,
                }
            )
            self.config.lenders[record.lender_reference] = record
        return self._lender_full(record)
    # ------------------------------------------------------------ drafts
    @tool
    def save_loan_request_draft(
        self,
        object_number: str,
        attribution_version_cited: int,
        object_name_as_cited: str,
        department_code: str,
        lender_reference: str,
        loan_purpose_code: LoanPurposeCode,
        request_received_date: str,
        requested_by: str,
        draft_reference: Optional[str] = None,
        title_as_cited: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Stage or replace an unsent loan request so a mis-keyed value is caught before a loan is minted.

        Refuses an object_number already carried by an open loan (requested, terms_recorded or
        approved) or by another open draft, and refuses an inactive lender. No loan reference is
        consumed and the draft stays open.

        Args:
            object_number: CollectionIndex permanent object number carried by the curator, e.g.
                2004.12.3; LoanDesk does not verify it.
            attribution_version_cited: CollectionIndex attribution version relied on, e.g. 2.
            object_name_as_cited: Object name as supplied by the curator.
            department_code: CollectionIndex department code as supplied, e.g. MARITIME.
            lender_reference: Active lender reference from list_lenders, e.g. LND-0001.
            loan_purpose_code: Closed loan purpose from get_reference_data; Working Water uses
                exhibition_display.
            request_received_date: Local America/Chicago date YYYY-MM-DD, not later than today.
            requested_by: Curator or staff member named on the request.
            draft_reference: Open draft to replace wholesale; omit to create a new draft.
            title_as_cited: Object title as supplied by the curator.
            note: Registrar note about the draft.

        Returns:
            dict: the stored draft with draft_reference, status open and registered_loan_reference
            null.
        """
        try:
            obj = _require_str(object_number, "object_number")
            attribution = _require_int(attribution_version_cited, "attribution_version_cited")
            if attribution < 1:
                raise _Refusal(
                    "invalid_argument",
                    "attribution_version_cited must be one or greater.",
                    "attribution_version_cited",
                )
            name = _require_str(object_name_as_cited, "object_name_as_cited")
            department = _require_str(department_code, "department_code")
            lender = self._lender_or_refuse(lender_reference, require_active=True)
            purpose = _require_code(
                loan_purpose_code, "loan_purpose_code", LOAN_PURPOSE_CODES
            )
            received = _require_date(request_received_date, "request_received_date")
            if received > self._today():
                raise _Refusal(
                    "request_date_in_future",
                    f"request_received_date {received.isoformat()} is later than the current "
                    f"local date {self._today().isoformat()}.",
                    "request_received_date",
                )
            requester = _require_str(requested_by, "requested_by")
            title = _require_str(title_as_cited, "title_as_cited", allow_none=True)
            note_value = _require_str(note, "note", non_empty=False, allow_none=True)
            existing = None
            if draft_reference is not None:
                draft_ref = _require_str(draft_reference, "draft_reference")
                existing = self.config.drafts.get(draft_ref)
                if existing is None:
                    raise _Refusal(
                        "not_found",
                        f"No draft with reference {draft_ref}.",
                        "draft_reference",
                    )
                if existing.status != "open":
                    raise _Refusal(
                        "draft_not_open",
                        f"Draft {draft_ref} is {existing.status} and can no longer be replaced.",
                        "draft_reference",
                    )
            conflict = self._open_loan_for_object(obj)
            if conflict is not None:
                raise _Refusal(
                    "duplicate_open_loan",
                    f"Object number {obj} is already carried by open loan "
                    f"{conflict.loan_reference}.",
                    "object_number",
                )
            other = self._open_draft_for_object(
                obj, exclude=existing.draft_reference if existing else None
            )
            if other is not None:
                raise _Refusal(
                    "duplicate_open_draft",
                    f"Object number {obj} is already staged by open draft "
                    f"{other.draft_reference}; register or discard it first.",
                    "object_number",
                )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)

        now = self._now_iso()
        if existing is None:
            reference = self._alloc_draft()
            record = LoanRequestDraft(
                draft_reference=reference,
                object_number=obj,
                attribution_version_cited=attribution,
                object_name_as_cited=name,
                title_as_cited=title,
                department_code=department,
                lender_reference=lender.lender_reference,
                loan_purpose_code=purpose,
                request_received_date=received.isoformat(),
                requested_by=requester,
                note=note_value,
                status="open",
                registered_loan_reference=None,
                created_at=now,
                updated_at=now,
            )
            self.config.drafts[reference] = record
        else:
            record = existing.model_copy(
                update={
                    "object_number": obj,
                    "attribution_version_cited": attribution,
                    "object_name_as_cited": name,
                    "title_as_cited": title,
                    "department_code": department,
                    "lender_reference": lender.lender_reference,
                    "loan_purpose_code": purpose,
                    "request_received_date": received.isoformat(),
                    "requested_by": requester,
                    "note": note_value,
                    "updated_at": now,
                }
            )
            self.config.drafts[record.draft_reference] = record
        return self._draft_full(record)

    @tool
    def list_loan_request_drafts(
        self,
        status: Optional[DraftStatus] = None,
        object_number: Optional[str] = None,
        lender_reference: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List staged loan-request drafts, newest first, so a draft_reference can be registered or discarded.

        Args:
            status: open, registered or discarded.
            object_number: Exact CollectionIndex object number to find drafts for.
            lender_reference: Exact lender reference to find drafts for.
            limit: Page size 1-100; defaults to 20.
            offset: Records to skip; defaults to 0.

        Returns:
            dict: items of draft summaries with status and registered_loan_reference, plus total,
            limit and offset.
        """
        try:
            limit, offset = _require_page(limit, offset, 100)
            if status is not None:
                _require_code(status, "status", DRAFT_STATUSES)
            for field_name, value in (
                ("object_number", object_number),
                ("lender_reference", lender_reference),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal(
                        "invalid_argument", f"{field_name} must be a string.", field_name
                    )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)
        rows = sorted(
            self.config.drafts.values(),
            key=lambda item: (item.created_at, _ref_ordinal(item.draft_reference)),
            reverse=True,
        )
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if object_number is not None:
            rows = [row for row in rows if row.object_number == object_number]
        if lender_reference is not None:
            rows = [row for row in rows if row.lender_reference == lender_reference]
        page = rows[offset : offset + limit]
        items = [
            {
                "draft_reference": row.draft_reference,
                "object_number": row.object_number,
                "attribution_version_cited": row.attribution_version_cited,
                "object_name_as_cited": row.object_name_as_cited,
                "title_as_cited": row.title_as_cited,
                "department_code": row.department_code,
                "lender_reference": row.lender_reference,
                "loan_purpose_code": row.loan_purpose_code,
                "request_received_date": row.request_received_date,
                "requested_by": row.requested_by,
                "note": row.note,
                "status": row.status,
                "registered_loan_reference": row.registered_loan_reference,
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            }
            for row in page
        ]
        return {"items": items, "total": len(rows), "limit": limit, "offset": offset}

    @tool
    def discard_loan_request_draft(self, draft_reference: str, note: str) -> dict:
        """Discard an open draft so a mis-keyed request never becomes a loan record.

        No loan event is appended because no loan exists; the draft stays readable as discarded.

        Args:
            draft_reference: Open draft from list_loan_request_drafts or save_loan_request_draft.
            note: Why the draft is discarded, e.g. "object number keyed as 2004.12.31".

        Returns:
            dict: draft_reference, status discarded, the note and updated_at.
        """
        try:
            reference = _require_str(draft_reference, "draft_reference")
            reason = _require_str(note, "note")
            draft = self.config.drafts.get(reference)
            if draft is None:
                raise _Refusal(
                    "not_found", f"No draft with reference {reference}.", "draft_reference"
                )
            if draft.status != "open":
                raise _Refusal(
                    "draft_not_open",
                    f"Draft {reference} is {draft.status}; only an open draft can be discarded.",
                    "draft_reference",
                )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)
        now = self._now_iso()
        record = draft.model_copy(
            update={"status": "discarded", "note": reason, "updated_at": now}
        )
        self.config.drafts[record.draft_reference] = record
        return {
            "draft_reference": record.draft_reference,
            "status": record.status,
            "note": record.note,
            "registered_loan_reference": record.registered_loan_reference,
            "updated_at": record.updated_at,
        }

    @tool
    def register_loan_request(
        self,
        draft_reference: Optional[str] = None,
        object_number: Optional[str] = None,
        attribution_version_cited: Optional[int] = None,
        object_name_as_cited: Optional[str] = None,
        department_code: Optional[str] = None,
        lender_reference: Optional[str] = None,
        loan_purpose_code: Optional[LoanPurposeCode] = None,
        request_received_date: Optional[str] = None,
        requested_by: Optional[str] = None,
        title_as_cited: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Register a numbered incoming-loan record from an open draft or from the same fields supplied directly.

        The returned loan_reference is what the curator carries to SelectionDesk even before any
        decision. The object_number must not already be carried by an open loan, and the lender
        must exist and be active.

        Args:
            draft_reference: Open draft to register; when supplied the request fields come from it.
            object_number: CollectionIndex object number; required without a draft.
            attribution_version_cited: Attribution version cited; required without a draft.
            object_name_as_cited: Object name as cited; required without a draft.
            department_code: Department code as cited; required without a draft.
            lender_reference: Active lender reference; required without a draft.
            loan_purpose_code: Closed purpose code; required without a draft.
            request_received_date: Local date YYYY-MM-DD, not later than today; required without a draft.
            requested_by: Requesting curator or staff member; required without a draft.
            title_as_cited: Object title as cited.
            note: Registrar note about the loan.

        Returns:
            dict: the registered loan with loan_reference, status requested, null terms versions
            and its created_at.
        """
        try:
            if loan_purpose_code is not None:
                _require_code(loan_purpose_code, "loan_purpose_code", LOAN_PURPOSE_CODES)
            if attribution_version_cited is not None:
                if (
                    isinstance(attribution_version_cited, bool)
                    or not isinstance(attribution_version_cited, int)
                    or attribution_version_cited < 1
                ):
                    raise _Refusal(
                        "invalid_argument",
                        "attribution_version_cited must be an integer of one or greater.",
                        "attribution_version_cited",
                    )
            draft = None
            if draft_reference is not None:
                draft_ref = _require_str(draft_reference, "draft_reference")
                draft = self.config.drafts.get(draft_ref)
                if draft is None:
                    raise _Refusal(
                        "not_found",
                        f"No draft with reference {draft_ref}.",
                        "draft_reference",
                    )
                if draft.status != "open":
                    raise _Refusal(
                        "draft_not_open",
                        f"Draft {draft_ref} is {draft.status}; only an open draft can be "
                        f"registered.",
                        "draft_reference",
                    )
                conflicts = [
                    field_name
                    for field_name, value in (
                        ("object_number", object_number),
                        ("attribution_version_cited", attribution_version_cited),
                        ("object_name_as_cited", object_name_as_cited),
                        ("title_as_cited", title_as_cited),
                        ("department_code", department_code),
                        ("lender_reference", lender_reference),
                        ("loan_purpose_code", loan_purpose_code),
                        ("request_received_date", request_received_date),
                        ("requested_by", requested_by),
                        ("note", note),
                    )
                    if value is not None and value != getattr(draft, field_name)
                ]
                if conflicts:
                    raise _Refusal(
                        "conflicting_arguments",
                        f"{conflicts[0]} conflicts with the values staged on draft "
                        f"{draft_ref}; register with draft_reference alone or correct the draft "
                        f"first.",
                        conflicts[0],
                    )
                source = self._draft_full(draft)
            else:
                obj = _require_str(object_number, "object_number")
                attribution = _require_int(
                    attribution_version_cited, "attribution_version_cited"
                )
                if attribution < 1:
                    raise _Refusal(
                        "invalid_argument",
                        "attribution_version_cited must be one or greater.",
                        "attribution_version_cited",
                    )
                source = {
                    "object_number": obj,
                    "attribution_version_cited": attribution,
                    "object_name_as_cited": _require_str(
                        object_name_as_cited, "object_name_as_cited"
                    ),
                    "title_as_cited": _require_str(
                        title_as_cited, "title_as_cited", allow_none=True
                    ),
                    "department_code": _require_str(department_code, "department_code"),
                    "lender_reference": _require_str(lender_reference, "lender_reference"),
                    "loan_purpose_code": _require_code(
                        loan_purpose_code, "loan_purpose_code", LOAN_PURPOSE_CODES
                    ),
                    "request_received_date": _require_date(
                        request_received_date, "request_received_date"
                    ).isoformat(),
                    "requested_by": _require_str(requested_by, "requested_by"),
                    "note": _require_str(note, "note", non_empty=False, allow_none=True),
                }
            lender = self._lender_or_refuse(source["lender_reference"], require_active=True)
            received = _require_date(
                source["request_received_date"], "request_received_date"
            )
            if received > self._today():
                raise _Refusal(
                    "request_date_in_future",
                    f"request_received_date {received.isoformat()} is later than the current "
                    f"local date {self._today().isoformat()}.",
                    "request_received_date",
                )
            conflict = self._open_loan_for_object(source["object_number"])
            if conflict is not None:
                raise _Refusal(
                    "duplicate_open_loan",
                    f"Object number {source['object_number']} is already carried by open loan "
                    f"{conflict.loan_reference}.",
                    "object_number",
                )
            now = self._now_iso()
            reference = self._alloc_loan()
            record = LoanRecord(
                loan_reference=reference,
                object_number=source["object_number"],
                attribution_version_cited=source["attribution_version_cited"],
                object_name_as_cited=source["object_name_as_cited"],
                title_as_cited=source["title_as_cited"],
                department_code=source["department_code"],
                lender_reference=lender.lender_reference,
                loan_purpose_code=source["loan_purpose_code"],
                exhibition_reference=EXHIBITION_REFERENCE,
                request_received_date=received.isoformat(),
                requested_by=source["requested_by"],
                status="requested",
                current_terms_version=None,
                approved_terms_version=None,
                refusal_reason_code=None,
                withdrawal_reason_code=None,
                note=source["note"],
                created_at=now,
                updated_at=now,
            )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)

        self.config.loans[record.loan_reference] = record
        if draft is not None:
            self.config.drafts[draft.draft_reference] = draft.model_copy(
                update={
                    "status": "registered",
                    "registered_loan_reference": record.loan_reference,
                    "updated_at": now,
                }
            )
        self._append_event(
            record.loan_reference,
            "loan_registered",
            {
                "object_number": record.object_number,
                "attribution_version_cited": record.attribution_version_cited,
                "lender_reference": record.lender_reference,
                "status": "requested",
            },
        )
        return self._loan_base(record)
    # ------------------------------------------------------------ corrections
    @tool
    def correct_loan_request(
        self,
        loan_reference: str,
        correction_reason_code: CorrectionReasonCode,
        note: str,
        object_number: Optional[str] = None,
        attribution_version_cited: Optional[int] = None,
        object_name_as_cited: Optional[str] = None,
        title_as_cited: Optional[str] = None,
        department_code: Optional[str] = None,
        lender_reference: Optional[str] = None,
        loan_purpose_code: Optional[LoanPurposeCode] = None,
        request_received_date: Optional[str] = None,
        requested_by: Optional[str] = None,
    ) -> dict:
        """Repair a registered loan's cited values, appending every earlier value to the event trail.

        Only the supplied fields change. Refused and withdrawn loans are terminal for that
        reference. Once a loan stands approved, object_number, attribution_version_cited and
        lender_reference are locked and must instead be fixed by withdrawing the loan or
        registering a new request.

        Args:
            loan_reference: Loan to correct, from list_loans or register_loan_request.
            correction_reason_code: Closed correction reason from get_reference_data.
            note: Explanation recorded with the correction.
            object_number: Replacement CollectionIndex object number; locked after approval.
            attribution_version_cited: Replacement attribution version cited; locked after approval.
            object_name_as_cited: Corrected object name.
            title_as_cited: Corrected object title.
            department_code: Corrected department code.
            lender_reference: Replacement active lender reference; locked after approval.
            loan_purpose_code: Corrected purpose code from the closed catalog.
            request_received_date: Corrected local date YYYY-MM-DD, not later than today.
            requested_by: Corrected requesting curator or staff member.

        Returns:
            dict: the updated loan record plus a correction block naming the reason code and the
            changed fields.
        """
        try:
            loan = self._loan_or_refuse(loan_reference)
            reason = _require_code(
                correction_reason_code, "correction_reason_code", CORRECTION_REASON_CODES
            )
            note_value = _require_str(note, "note")
            if loan.status in ("refused", "withdrawn"):
                raise _Refusal(
                    "invalid_status_for_correction",
                    f"Loan {loan.loan_reference} is {loan.status}; register a new request instead "
                    f"of correcting it.",
                    "loan_reference",
                )
            updates: Dict[str, object] = {}
            supplied_identity = {
                "object_number": object_number,
                "attribution_version_cited": attribution_version_cited,
                "lender_reference": lender_reference,
            }
            if loan.status == "approved":
                for field_name, value in supplied_identity.items():
                    if value is not None and value != getattr(loan, field_name):
                        raise _Refusal(
                            "identity_locked_after_approval",
                            f"{field_name} cannot change while loan {loan.loan_reference} stands "
                            f"approved; withdraw the loan and register a new request.",
                            field_name,
                        )
            if object_number is not None:
                new_object = _require_str(object_number, "object_number")
                if new_object != loan.object_number:
                    conflict = self._open_loan_for_object(
                        new_object, exclude=loan.loan_reference
                    )
                    if conflict is not None:
                        raise _Refusal(
                            "duplicate_open_loan",
                            f"Object number {new_object} is already carried by open loan "
                            f"{conflict.loan_reference}.",
                            "object_number",
                        )
                updates["object_number"] = new_object
            if attribution_version_cited is not None:
                attribution = _require_int(
                    attribution_version_cited, "attribution_version_cited"
                )
                if attribution < 1:
                    raise _Refusal(
                        "invalid_argument",
                        "attribution_version_cited must be one or greater.",
                        "attribution_version_cited",
                    )
                updates["attribution_version_cited"] = attribution
            if object_name_as_cited is not None:
                updates["object_name_as_cited"] = _require_str(
                    object_name_as_cited, "object_name_as_cited"
                )
            if title_as_cited is not None:
                updates["title_as_cited"] = _require_str(
                    title_as_cited, "title_as_cited", allow_none=True
                )
            if department_code is not None:
                updates["department_code"] = _require_str(
                    department_code, "department_code"
                )
            if lender_reference is not None:
                lender = self._lender_or_refuse(lender_reference, require_active=True)
                updates["lender_reference"] = lender.lender_reference
            if loan_purpose_code is not None:
                updates["loan_purpose_code"] = _require_code(
                    loan_purpose_code, "loan_purpose_code", LOAN_PURPOSE_CODES
                )
            if request_received_date is not None:
                received = _require_date(request_received_date, "request_received_date")
                if received > self._today():
                    raise _Refusal(
                        "request_date_in_future",
                        f"request_received_date {received.isoformat()} is later than the current "
                        f"local date {self._today().isoformat()}.",
                        "request_received_date",
                    )
                updates["request_received_date"] = received.isoformat()
            if requested_by is not None:
                updates["requested_by"] = _require_str(requested_by, "requested_by")
            changed = {
                field_name: value
                for field_name, value in updates.items()
                if getattr(loan, field_name) != value
            }
            if not changed:
                raise _Refusal(
                    "no_change",
                    "No supplied field differs from the current loan record; nothing to correct.",
                    "loan_reference",
                )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)

        now = self._now_iso()
        record = loan.model_copy(update={**changed, "note": note_value, "updated_at": now})
        self.config.loans[record.loan_reference] = record
        self._append_event(
            record.loan_reference,
            "loan_request_corrected",
            {key: value for key, value in changed.items()},
            reason_code=reason,
        )
        payload = self._loan_base(record)
        payload["correction"] = {
            "correction_reason_code": reason,
            "changed_fields": dict(changed),
            "note": note_value,
        }
        return payload

    # ------------------------------------------------------------ terms
    @tool
    def record_loan_terms(
        self,
        loan_reference: str,
        loan_period_start: str,
        loan_period_end: str,
        display_location_code: DisplayLocationCode,
        valuation_usd: float,
        valuation_basis_code: ValuationBasisCode,
        insurance_basis_code: InsuranceBasisCode,
        courier_arrangement_code: CourierArrangementCode,
        condition_report_required: bool,
        credit_line_required: str,
        lender_agreement_reference: str,
        loan_fee_usd: Optional[float] = None,
        insurance_evidence_reference: Optional[str] = None,
        special_conditions: Optional[List[str]] = None,
        lender_agreement_signed_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record terms version 1 for a requested loan so it can be approved, revised or refused.

        The period must cover the Working Water run 2026-10-03 to 2027-01-10; a non-covering period
        is refused with period_not_covered and never clamped. Valuation must exceed zero and the
        credit line and lender agreement reference must be non-empty. Insurance evidence is
        required unless the basis is lender_retained_risk.

        Args:
            loan_reference: Loan in requested status, e.g. LOAN-2026-0001.
            loan_period_start: Local start date YYYY-MM-DD, on or before 2026-10-03.
            loan_period_end: Local end date YYYY-MM-DD, on or after 2027-01-10.
            display_location_code: Closed River Gallery display location code.
            valuation_usd: USD valuation greater than 0, stored to two decimals.
            valuation_basis_code: Closed valuation basis code.
            insurance_basis_code: Closed insurance basis code.
            courier_arrangement_code: Closed courier arrangement code.
            condition_report_required: Whether a condition report is required.
            credit_line_required: Credit line the guide must print; non-empty.
            lender_agreement_reference: Lender agreement document reference; non-empty.
            loan_fee_usd: USD loan fee zero or greater; omit when no fee is charged.
            insurance_evidence_reference: Policy, indemnity or certificate reference.
            special_conditions: Special-condition strings; omit or send an empty array for none.
            lender_agreement_signed_date: Local signature date YYYY-MM-DD; omit while unsigned.
            note: Terms note.

        Returns:
            dict: loan_reference, status terms_recorded, current_terms_version 1 and the recorded
            terms object.
        """
        try:
            loan = self._loan_or_refuse(loan_reference)
            if loan.status != "requested":
                raise _Refusal(
                    "invalid_status_for_terms",
                    f"Loan {loan.loan_reference} is {loan.status}; terms version 1 can only be "
                    f"recorded for a requested loan.",
                    "loan_reference",
                )
            if loan.current_terms_version is not None:
                raise _Refusal(
                    "terms_already_recorded",
                    f"Loan {loan.loan_reference} already has terms version "
                    f"{loan.current_terms_version}; use revise_loan_terms.",
                    "loan_reference",
                )
            payload = self._build_terms_payload(
                loan_period_start=loan_period_start,
                loan_period_end=loan_period_end,
                display_location_code=display_location_code,
                valuation_usd=valuation_usd,
                valuation_basis_code=valuation_basis_code,
                loan_fee_usd=loan_fee_usd,
                insurance_basis_code=insurance_basis_code,
                insurance_evidence_reference=insurance_evidence_reference,
                courier_arrangement_code=courier_arrangement_code,
                condition_report_required=condition_report_required,
                credit_line_required=credit_line_required,
                special_conditions=special_conditions,
                lender_agreement_reference=lender_agreement_reference,
                lender_agreement_signed_date=lender_agreement_signed_date,
                note=note,
            )
            now = self._now_iso()
            term = LoanTermsVersion(
                terms_id=f"{loan.loan_reference}:1",
                loan_reference=loan.loan_reference,
                terms_version=1,
                terms_status="current",
                supersedes_version=None,
                recorded_at=now,
                recorded_by=ACTOR,
                **payload,
            )
            updated = loan.model_copy(
                update={
                    "status": "terms_recorded",
                    "current_terms_version": 1,
                    "approved_terms_version": None,
                    "updated_at": now,
                }
            )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)

        self.config.loan_terms[term.terms_id] = term
        self.config.loans[updated.loan_reference] = updated
        self._append_event(
            updated.loan_reference,
            "terms_recorded",
            {
                "terms_version": 1,
                "status": "terms_recorded",
                "valuation_usd": term.valuation_usd,
                "loan_period_start": term.loan_period_start,
                "loan_period_end": term.loan_period_end,
            },
        )
        return {
            "loan_reference": updated.loan_reference,
            "status": updated.status,
            "current_terms_version": updated.current_terms_version,
            "approved_terms_version": updated.approved_terms_version,
            "terms": self._terms_full(term),
        }

    @tool
    def revise_loan_terms(
        self,
        loan_reference: str,
        expected_current_terms_version: int,
        loan_period_start: str,
        loan_period_end: str,
        display_location_code: DisplayLocationCode,
        valuation_usd: float,
        valuation_basis_code: ValuationBasisCode,
        insurance_basis_code: InsuranceBasisCode,
        courier_arrangement_code: CourierArrangementCode,
        condition_report_required: bool,
        credit_line_required: str,
        lender_agreement_reference: str,
        note: str,
        loan_fee_usd: Optional[float] = None,
        insurance_evidence_reference: Optional[str] = None,
        special_conditions: Optional[List[str]] = None,
        lender_agreement_signed_date: Optional[str] = None,
    ) -> dict:
        """Record the next numbered terms version, superseding the current one so no stale approval survives.

        A revised version clears approved_terms_version and returns an approved loan to
        terms_recorded; the earlier approval decision stays readable. The full replacement terms set
        is validated on the same gate as the first version.

        Args:
            loan_reference: Loan whose terms are being revised.
            expected_current_terms_version: The version the operator believes is current; a stale
                value is refused with stale_terms_version.
            loan_period_start: Local start date YYYY-MM-DD, on or before 2026-10-03.
            loan_period_end: Local end date YYYY-MM-DD, on or after 2027-01-10.
            display_location_code: Closed River Gallery display location code.
            valuation_usd: USD valuation greater than 0, stored to two decimals.
            valuation_basis_code: Closed valuation basis code.
            insurance_basis_code: Closed insurance basis code.
            courier_arrangement_code: Closed courier arrangement code.
            condition_report_required: Whether a condition report is required.
            credit_line_required: Credit line the guide must print; non-empty.
            lender_agreement_reference: Lender agreement document reference; non-empty.
            note: Why the terms changed.
            loan_fee_usd: USD loan fee zero or greater; omit for no fee.
            insurance_evidence_reference: Insurance or indemnity evidence reference.
            special_conditions: Special-condition strings; empty array for none.
            lender_agreement_signed_date: Local signature date YYYY-MM-DD; omit if unsigned.

        Returns:
            dict: loan_reference, status, current_terms_version, null approved_terms_version,
            superseded_terms_version and the new terms object.
        """
        try:
            loan = self._loan_or_refuse(loan_reference)
            expected = _require_int(
                expected_current_terms_version, "expected_current_terms_version"
            )
            note_value = _require_str(note, "note")
            if loan.status not in ("terms_recorded", "approved"):
                raise _Refusal(
                    "invalid_status_for_terms",
                    f"Loan {loan.loan_reference} is {loan.status}; terms can only be revised for a "
                    f"terms_recorded or approved loan.",
                    "loan_reference",
                )
            if loan.current_terms_version is None:
                raise _Refusal(
                    "invalid_status_for_terms",
                    f"Loan {loan.loan_reference} has no terms version to revise; use "
                    f"record_loan_terms.",
                    "loan_reference",
                )
            if expected != loan.current_terms_version:
                raise _Refusal(
                    "stale_terms_version",
                    f"Expected current terms version {expected} but loan "
                    f"{loan.loan_reference} is at version {loan.current_terms_version}; reload "
                    f"the loan.",
                    "expected_current_terms_version",
                )
            payload = self._build_terms_payload(
                loan_period_start=loan_period_start,
                loan_period_end=loan_period_end,
                display_location_code=display_location_code,
                valuation_usd=valuation_usd,
                valuation_basis_code=valuation_basis_code,
                loan_fee_usd=loan_fee_usd,
                insurance_basis_code=insurance_basis_code,
                insurance_evidence_reference=insurance_evidence_reference,
                courier_arrangement_code=courier_arrangement_code,
                condition_report_required=condition_report_required,
                credit_line_required=credit_line_required,
                special_conditions=special_conditions,
                lender_agreement_reference=lender_agreement_reference,
                lender_agreement_signed_date=lender_agreement_signed_date,
                note=note_value,
            )
            previous = self._current_terms(loan)
            if previous is None:
                raise _Refusal(
                    "invalid_status_for_terms",
                    f"Loan {loan.loan_reference} has no current terms version to supersede.",
                    "loan_reference",
                )
            next_version = loan.current_terms_version + 1
            now = self._now_iso()
            superseded = previous.model_copy(update={"terms_status": "superseded"})
            term = LoanTermsVersion(
                terms_id=f"{loan.loan_reference}:{next_version}",
                loan_reference=loan.loan_reference,
                terms_version=next_version,
                terms_status="current",
                supersedes_version=loan.current_terms_version,
                recorded_at=now,
                recorded_by=ACTOR,
                **payload,
            )
            updated = loan.model_copy(
                update={
                    "status": "terms_recorded",
                    "current_terms_version": next_version,
                    "approved_terms_version": None,
                    "updated_at": now,
                }
            )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)

        self.config.loan_terms[superseded.terms_id] = superseded
        self.config.loan_terms[term.terms_id] = term
        self.config.loans[updated.loan_reference] = updated
        self._append_event(
            updated.loan_reference,
            "terms_revised",
            {
                "terms_version": next_version,
                "supersedes_version": term.supersedes_version,
                "status": "terms_recorded",
                "valuation_usd": term.valuation_usd,
                "approved_terms_version": None,
            },
        )
        return {
            "loan_reference": updated.loan_reference,
            "status": updated.status,
            "current_terms_version": updated.current_terms_version,
            "approved_terms_version": updated.approved_terms_version,
            "superseded_terms_version": term.supersedes_version,
            "terms": self._terms_full(term),
        }
    # ------------------------------------------------------------ decisions
    def _approval_blockers(
        self, loan: LoanRecord, term: LoanTermsVersion
    ) -> Optional[_Refusal]:
        if not term.lender_agreement_signed_date:
            return _Refusal(
                "lender_agreement_not_signed",
                f"Terms version {term.terms_version} of {loan.loan_reference} has no lender "
                f"agreement signature date; an unsigned agreement cannot be approved.",
                "terms_version",
            )
        try:
            signed = _parse_local_date(term.lender_agreement_signed_date)
        except (ValueError, TypeError):
            return _Refusal(
                "lender_agreement_not_signed",
                f"Terms version {term.terms_version} of {loan.loan_reference} has an unreadable "
                f"lender agreement signature date.",
                "terms_version",
            )
        if signed > self._today():
            return _Refusal(
                "lender_agreement_not_signed",
                f"The lender agreement for terms version {term.terms_version} is signed "
                f"{term.lender_agreement_signed_date}, later than the decision date "
                f"{self._today().isoformat()}.",
                "terms_version",
            )
        if term.insurance_basis_code != "lender_retained_risk":
            evidence = term.insurance_evidence_reference
            if evidence is None or not evidence.strip():
                return _Refusal(
                    "insurance_evidence_missing",
                    f"Terms version {term.terms_version} of {loan.loan_reference} has insurance "
                    f"basis {term.insurance_basis_code} but no evidence reference.",
                    "terms_version",
                )
        start = _parse_local_date(term.loan_period_start)
        end = _parse_local_date(term.loan_period_end)
        if start > _parse_local_date(OPENS) or end < _parse_local_date(CLOSES):
            return _Refusal(
                "period_not_covered",
                f"Loan period {term.loan_period_start} to {term.loan_period_end} does not cover "
                f"the exhibition run {OPENS} to {CLOSES}.",
                "terms_version",
            )
        if term.valuation_usd is None or term.valuation_usd <= 0:
            return _Refusal(
                "valuation_invalid",
                f"Terms version {term.terms_version} of {loan.loan_reference} has no positive USD "
                f"valuation.",
                "terms_version",
            )
        return None

    @tool
    def approve_loan(
        self, loan_reference: str, terms_version: int, note: Optional[str] = None
    ) -> dict:
        """Approve one exact terms version, producing the approved standing SelectionDesk requires.

        Refused by name with no state change when the loan is not terms_recorded, the version is not
        current, the lender agreement is unsigned, insurance evidence is missing, the period does
        not cover the exhibition or another loan for the same object stands approved.

        Args:
            loan_reference: Loan to approve, e.g. LOAN-2026-0001.
            terms_version: The terms version being approved; must be the current version.
            note: Registrar note about the approval.

        Returns:
            dict: loan_reference, object_number, attribution_version_cited, status approved,
            current and approved terms versions, the appended decision and updated_at.
        """
        try:
            loan = self._loan_or_refuse(loan_reference)
            version = _require_int(terms_version, "terms_version")
            note_value = _require_str(note, "note", non_empty=False, allow_none=True)
            if loan.status != "terms_recorded":
                raise _Refusal(
                    "invalid_status_for_approval",
                    f"Loan {loan.loan_reference} is {loan.status}; only a terms_recorded loan can "
                    f"be approved.",
                    "loan_reference",
                )
            if version != loan.current_terms_version:
                raise _Refusal(
                    "terms_version_not_current",
                    f"Terms version {version} is not the current version "
                    f"{loan.current_terms_version} of loan {loan.loan_reference}.",
                    "terms_version",
                )
            term = self._current_terms(loan)
            if term is None:
                raise _Refusal(
                    "terms_version_not_current",
                    f"Loan {loan.loan_reference} has no current terms version to approve.",
                    "terms_version",
                )
            blocker = self._approval_blockers(loan, term)
            if blocker is not None:
                raise blocker
            competing = self._open_loan_for_object(
                loan.object_number, exclude=loan.loan_reference
            )
            if competing is not None and competing.status == "approved":
                raise _Refusal(
                    "competing_approval",
                    f"Object number {loan.object_number} already stands approved on loan "
                    f"{competing.loan_reference}; withdraw it before approving this one.",
                    "object_number",
                )
            now = self._now_iso()
            updated = loan.model_copy(
                update={
                    "status": "approved",
                    "approved_terms_version": version,
                    "refusal_reason_code": None,
                    "withdrawal_reason_code": None,
                    "updated_at": now,
                }
            )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)

        self.config.loans[updated.loan_reference] = updated
        decision = self._append_decision(
            updated.loan_reference,
            "approved",
            "approved",
            version,
            note=note_value,
        )
        self._append_event(
            updated.loan_reference,
            "loan_approved",
            {
                "status": "approved",
                "approved_terms_version": version,
                "decision_reference": decision.decision_reference,
            },
        )
        return {
            "loan_reference": updated.loan_reference,
            "object_number": updated.object_number,
            "attribution_version_cited": updated.attribution_version_cited,
            "status": updated.status,
            "current_terms_version": updated.current_terms_version,
            "approved_terms_version": updated.approved_terms_version,
            "decision": self._decision_full(decision),
            "updated_at": updated.updated_at,
        }

    @tool
    def refuse_loan(
        self,
        loan_reference: str,
        refusal_reason_code: RefusalReasonCode,
        note: Optional[str] = None,
    ) -> dict:
        """Record a coded refusal so a declined or unusable loan is a readable terminal outcome.

        The object stays out of any approved selection and the record, reason, actor and instant stay
        readable through get_loan and list_loan_events.

        Args:
            loan_reference: Loan to refuse, e.g. LOAN-2026-0002.
            refusal_reason_code: Closed refusal reason from get_reference_data.
            note: Registrar note explaining the refusal.

        Returns:
            dict: loan_reference, object_number, status refused, the refusal reason code, terms
            versions, the appended decision and updated_at.
        """
        try:
            loan = self._loan_or_refuse(loan_reference)
            reason = _require_code(
                refusal_reason_code, "refusal_reason_code", REFUSAL_REASON_CODES
            )
            note_value = _require_str(note, "note", non_empty=False, allow_none=True)
            if loan.status not in ("requested", "terms_recorded"):
                raise _Refusal(
                    "invalid_status_for_refusal",
                    f"Loan {loan.loan_reference} is {loan.status}; only a requested or "
                    f"terms_recorded loan can be refused.",
                    "loan_reference",
                )
            now = self._now_iso()
            updated = loan.model_copy(
                update={
                    "status": "refused",
                    "refusal_reason_code": reason,
                    "approved_terms_version": None,
                    "updated_at": now,
                }
            )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)

        self.config.loans[updated.loan_reference] = updated
        decision = self._append_decision(
            updated.loan_reference,
            "refused",
            "refused",
            updated.current_terms_version,
            reason_code=reason,
            note=note_value,
        )
        self._append_event(
            updated.loan_reference,
            "loan_refused",
            {"status": "refused", "refusal_reason_code": reason},
            reason_code=reason,
        )
        return {
            "loan_reference": updated.loan_reference,
            "object_number": updated.object_number,
            "status": updated.status,
            "refusal_reason_code": updated.refusal_reason_code,
            "current_terms_version": updated.current_terms_version,
            "approved_terms_version": updated.approved_terms_version,
            "decision": self._decision_full(decision),
            "updated_at": updated.updated_at,
        }

    @tool
    def withdraw_loan(
        self,
        loan_reference: str,
        withdrawal_reason_code: WithdrawalReasonCode,
        note: str,
    ) -> dict:
        """End a standing approval or recorded terms so a recalled object immediately stops counting as cleared.

        get_loan_standing turns non-approved at once. The earlier approval decision and every terms
        version stay readable; a fresh attempt needs a new registration, and an erroneous
        withdrawal is repaired only with reinstate_loan.

        Args:
            loan_reference: Loan to withdraw, e.g. LOAN-2026-0001.
            withdrawal_reason_code: Closed withdrawal reason from get_reference_data.
            note: Registrar note explaining the withdrawal, e.g. who recalled the object.

        Returns:
            dict: loan_reference, object_number, status withdrawn, the withdrawal reason code, the
            terms versions, the appended decision and updated_at.
        """
        try:
            loan = self._loan_or_refuse(loan_reference)
            reason = _require_code(
                withdrawal_reason_code, "withdrawal_reason_code", WITHDRAWAL_REASON_CODES
            )
            note_value = _require_str(note, "note")
            if loan.status not in ("approved", "terms_recorded"):
                raise _Refusal(
                    "invalid_status_for_withdrawal",
                    f"Loan {loan.loan_reference} is {loan.status}; only an approved or "
                    f"terms_recorded loan can be withdrawn.",
                    "loan_reference",
                )
            now = self._now_iso()
            updated = loan.model_copy(
                update={
                    "status": "withdrawn",
                    "withdrawal_reason_code": reason,
                    "approved_terms_version": None,
                    "updated_at": now,
                }
            )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)

        self.config.loans[updated.loan_reference] = updated
        decision = self._append_decision(
            updated.loan_reference,
            "withdrawn",
            "withdrawn",
            updated.current_terms_version,
            reason_code=reason,
            note=note_value,
        )
        self._append_event(
            updated.loan_reference,
            "loan_withdrawn",
            {"status": "withdrawn", "withdrawal_reason_code": reason},
            reason_code=reason,
        )
        return {
            "loan_reference": updated.loan_reference,
            "object_number": updated.object_number,
            "status": updated.status,
            "withdrawal_reason_code": updated.withdrawal_reason_code,
            "current_terms_version": updated.current_terms_version,
            "approved_terms_version": updated.approved_terms_version,
            "decision": self._decision_full(decision),
            "updated_at": updated.updated_at,
        }

    @tool
    def reinstate_loan(self, loan_reference: str, note: str) -> dict:
        """Restore the standing a withdrawal removed, without editing or deleting the withdrawal decision.

        The restored standing is derived from the newest effective approval decision for the loan's
        current terms version, so a repeated withdraw/reinstate cycle always returns a previously
        approved loan to approved with its original approved_terms_version. Refused when the loan is
        not withdrawn, when the current terms version differs from the one the withdrawal removed
        (reapprove instead), or when another loan for the same object_number is still requested,
        terms_recorded or approved.

        Args:
            loan_reference: Withdrawn loan to reinstate, e.g. LOAN-2026-0001.
            note: Why the withdrawal was in error and on whose authority the loan is reinstated.

        Returns:
            dict: loan_reference, object_number, restored status, terms versions, the cleared
            withdrawal reason code, the appended decision and updated_at.
        """
        try:
            loan = self._loan_or_refuse(loan_reference)
            note_value = _require_str(note, "note")
            if loan.status != "withdrawn":
                raise _Refusal(
                    "invalid_status_for_reinstatement",
                    f"Loan {loan.loan_reference} is {loan.status}; only a withdrawn loan can be "
                    f"reinstated.",
                    "loan_reference",
                )
            decisions = self._decisions_for(loan.loan_reference)
            if not decisions or decisions[-1].decision != "withdrawn":
                raise _Refusal(
                    "invalid_status_for_reinstatement",
                    f"The newest effective decision on loan {loan.loan_reference} is not a "
                    f"withdrawal.",
                    "loan_reference",
                )
            withdrawal = decisions[-1]
            restore = "terms_recorded"
            if loan.current_terms_version is None:
                raise _Refusal(
                    "invalid_status_for_reinstatement",
                    f"Loan {loan.loan_reference} has no recorded terms to restore.",
                    "loan_reference",
                )
            if (
                withdrawal.terms_version is not None
                and withdrawal.terms_version != loan.current_terms_version
            ):
                raise _Refusal(
                    "terms_revised_since_withdrawal",
                    f"Terms version {loan.current_terms_version} was recorded after the "
                    f"withdrawal of version {withdrawal.terms_version}; reapprove "
                    f"{loan.loan_reference} instead of reinstating it.",
                    "loan_reference",
                )
            for prior in decisions[:-1]:
                if (
                    prior.terms_version == loan.current_terms_version
                    and prior.standing_after == "approved"
                ):
                    restore = "approved"
            competing = self._open_loan_for_object(
                loan.object_number, exclude=loan.loan_reference
            )
            if competing is not None:
                raise _Refusal(
                    "competing_open_loan",
                    f"Object number {loan.object_number} is already carried by open loan "
                    f"{competing.loan_reference} ({competing.status}); refuse or withdraw it "
                    f"before reinstating {loan.loan_reference}.",
                    "object_number",
                )
            now = self._now_iso()
            updated = loan.model_copy(
                update={
                    "status": restore,
                    "approved_terms_version": (
                        loan.current_terms_version if restore == "approved" else None
                    ),
                    "withdrawal_reason_code": None,
                    "updated_at": now,
                }
            )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)

        self.config.loans[updated.loan_reference] = updated
        decision = self._append_decision(
            updated.loan_reference,
            "reinstated",
            restore,
            updated.current_terms_version,
            note=note_value,
            supersedes=withdrawal.decision_reference,
        )
        self._append_event(
            updated.loan_reference,
            "loan_reinstated",
            {
                "status": restore,
                "approved_terms_version": updated.approved_terms_version,
                "withdrawal_reason_code": None,
            },
        )
        return {
            "loan_reference": updated.loan_reference,
            "object_number": updated.object_number,
            "status": updated.status,
            "current_terms_version": updated.current_terms_version,
            "approved_terms_version": updated.approved_terms_version,
            "withdrawal_reason_code": updated.withdrawal_reason_code,
            "decision": self._decision_full(decision),
            "updated_at": updated.updated_at,
        }
    # ------------------------------------------------------------ readbacks
    @tool
    def get_loan_standing(self, loan_reference: str) -> dict:
        """Read one loan's object identity, citation and current standing for SelectionDesk.

        Standing is derived from the current status and current terms version, never a remembered
        approval: SelectionDesk may include the object only when standing is approved.

        Args:
            loan_reference: Loan reference the curator carried, e.g. LOAN-2026-0001.

        Returns:
            dict: loan_reference, object_number, attribution_version_cited, standing, approved and
            current terms versions, loan_period, valuation_usd, insurance_basis_code,
            credit_line_required, reason codes and standing_as_of in America/Chicago.
        """
        try:
            loan = self._loan_or_refuse(loan_reference)
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)
        term = self._current_terms(loan)
        standing = self._standing(loan)
        return {
            "loan_reference": loan.loan_reference,
            "object_number": loan.object_number,
            "attribution_version_cited": loan.attribution_version_cited,
            "standing": standing,
            "approved_terms_version": (
                loan.approved_terms_version if standing == "approved" else None
            ),
            "current_terms_version": loan.current_terms_version,
            "loan_period": (
                {
                    "loan_period_start": term.loan_period_start,
                    "loan_period_end": term.loan_period_end,
                }
                if term is not None
                else None
            ),
            "valuation_usd": term.valuation_usd if term is not None else None,
            "insurance_basis_code": term.insurance_basis_code if term is not None else None,
            "credit_line_required": (
                term.credit_line_required if term is not None else None
            ),
            "refusal_reason_code": loan.refusal_reason_code,
            "withdrawal_reason_code": loan.withdrawal_reason_code,
            "standing_as_of": self._local_iso_now(),
        }

    @tool
    def get_loan(self, loan_reference: str) -> dict:
        """Read one loan in full: identity as cited, lender block, every terms version and every decision.

        The readback used when a selection or guide citation is questioned.

        Args:
            loan_reference: Loan to read, e.g. LOAN-2026-0001.

        Returns:
            dict: the loan record, its lender block, standing, a terms array newest version first
            with terms_status and supersedes_version, and decisions oldest first.
        """
        try:
            loan = self._loan_or_refuse(loan_reference)
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)
        lender = self.config.lenders.get(loan.lender_reference)
        payload = self._loan_base(loan)
        payload["standing"] = self._standing(loan)
        payload["lender"] = (
            {
                "lender_reference": lender.lender_reference,
                "lender_name": lender.lender_name,
                "lender_type_code": lender.lender_type_code,
                "contact_email": lender.contact_email,
            }
            if lender is not None
            else None
        )
        payload["terms"] = [
            self._terms_full(term) for term in self._terms_for(loan.loan_reference)
        ]
        payload["decisions"] = [
            self._decision_full(decision)
            for decision in self._decisions_for(loan.loan_reference)
        ]
        return payload

    @tool
    def list_loans(
        self,
        object_number: Optional[str] = None,
        lender_reference: Optional[str] = None,
        status: Optional[LoanStatus] = None,
        loan_purpose_code: Optional[LoanPurposeCode] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List loan records, newest first, so a curator can route from an object to its loan references.

        All filters are optional and combined with AND; earlier refused or withdrawn attempts are
        included so several attempts for one object remain discoverable.

        Args:
            object_number: Exact CollectionIndex object number, e.g. 2004.12.3.
            lender_reference: Exact lender reference, e.g. LND-0001.
            status: requested, terms_recorded, approved, refused or withdrawn.
            loan_purpose_code: Loan purpose code from the closed catalog.
            received_from: Earliest request_received_date YYYY-MM-DD, inclusive.
            received_to: Latest request_received_date YYYY-MM-DD, inclusive.
            limit: Page size 1-100; defaults to 20.
            offset: Records to skip; defaults to 0.

        Returns:
            dict: items of loan summaries with status and approved terms version, plus total, limit
            and offset.
        """
        try:
            limit, offset = _require_page(limit, offset, 100)
            if status is not None:
                _require_code(status, "status", STATUS_VALUES)
            if loan_purpose_code is not None:
                _require_code(
                    loan_purpose_code, "loan_purpose_code", LOAN_PURPOSE_CODES
                )
            for field_name, value in (
                ("object_number", object_number),
                ("lender_reference", lender_reference),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal(
                        "invalid_argument", f"{field_name} must be a string.", field_name
                    )
            lower = (
                _require_date(received_from, "received_from")
                if received_from is not None
                else None
            )
            upper = (
                _require_date(received_to, "received_to")
                if received_to is not None
                else None
            )
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)
        rows = sorted(
            self.config.loans.values(),
            key=lambda item: (item.created_at, _ref_ordinal(item.loan_reference)),
            reverse=True,
        )
        if object_number is not None:
            rows = [row for row in rows if row.object_number == object_number]
        if lender_reference is not None:
            rows = [row for row in rows if row.lender_reference == lender_reference]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if loan_purpose_code is not None:
            rows = [row for row in rows if row.loan_purpose_code == loan_purpose_code]
        if lower is not None:
            rows = [
                row for row in rows if _parse_local_date(row.request_received_date) >= lower
            ]
        if upper is not None:
            rows = [
                row for row in rows if _parse_local_date(row.request_received_date) <= upper
            ]
        page = rows[offset : offset + limit]
        items = [
            {
                "loan_reference": row.loan_reference,
                "object_number": row.object_number,
                "attribution_version_cited": row.attribution_version_cited,
                "lender_reference": row.lender_reference,
                "loan_purpose_code": row.loan_purpose_code,
                "request_received_date": row.request_received_date,
                "status": row.status,
                "current_terms_version": row.current_terms_version,
                "approved_terms_version": row.approved_terms_version,
            }
            for row in page
        ]
        return {"items": items, "total": len(rows), "limit": limit, "offset": offset}

    @tool
    def list_loan_events(
        self,
        loan_reference: str,
        event_type: Optional[EventType] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read one loan's append-only audit trail, ordered by event instant ascending.

        Args:
            loan_reference: Loan whose audit trail is read, e.g. LOAN-2026-0001.
            event_type: loan_registered, loan_request_corrected, terms_recorded, terms_revised,
                loan_approved, loan_refused, loan_withdrawn or loan_reinstated.
            from_date: Earliest local date YYYY-MM-DD, inclusive.
            to_date: Latest local date YYYY-MM-DD, inclusive.
            limit: Page size 1-200; defaults to 50.
            offset: Events to skip; defaults to 0.

        Returns:
            dict: items of events with actor, reason_code and changed_fields, plus total, limit and
            offset.
        """
        try:
            loan = self._loan_or_refuse(loan_reference)
            limit, offset = _require_page(limit, offset, 200)
            if event_type is not None:
                _require_code(event_type, "event_type", EVENT_TYPES)
            lower = (
                _require_date(from_date, "from_date") if from_date is not None else None
            )
            upper = _require_date(to_date, "to_date") if to_date is not None else None
        except _Refusal as refusal:
            return self._refuse(refusal.code, refusal.message, refusal.field)
        rows = [
            event
            for event in self.config.loan_events.values()
            if event.loan_reference == loan.loan_reference
        ]
        rows.sort(key=lambda item: (_parse_instant(item.at), _ref_ordinal(item.event_id)))
        if event_type is not None:
            rows = [row for row in rows if row.event_type == event_type]
        if lower is not None:
            rows = [
                row for row in rows if _local_dt(_parse_instant(row.at)).date() >= lower
            ]
        if upper is not None:
            rows = [
                row for row in rows if _local_dt(_parse_instant(row.at)).date() <= upper
            ]
        page = rows[offset : offset + limit]
        return {
            "items": [self._event_full(row) for row in page],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }


TOOL_CLASS = LoanDesk

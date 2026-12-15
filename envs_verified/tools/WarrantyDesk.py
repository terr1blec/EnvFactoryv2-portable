"""WarrantyDesk: the warranty administrator's claim, entitlement decision and single replacement desk."""

import calendar
import functools
import json
from datetime import date, datetime, timedelta
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data fixed at opening (America/New_York on Monday 20 July 2026)
# ---------------------------------------------------------------------------
OPERATOR_REF = "warranty-admin@palmetto-process.example"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"
TIME_ZONE = "America/New_York"
NY = ZoneInfo(TIME_ZONE)
SUPPORT_HOURS = {"weekdays": "Monday-Friday", "opens": "08:00", "closes": "18:00"}
CURRENCY = "USD"

CLAIM_STATUSES = ["open", "decided", "wording_published", "closed", "voided"]
DECISION_OUTCOMES = ["covered", "refused"]
WARRANTY_PERIOD_SOURCES = ["resolution", "cited_answer_version", "account_event"]
WITHDRAWAL_REASON_CODES = [
    "intake_corrected",
    "decision_recorded_in_error",
    "entitlement_read_superseded",
    "wrong_serial_recorded",
]
PRIVATE_NOTE_TYPE_CODES = ["cost", "internal_reasoning", "open_question"]
VOID_REASON_CODES = [
    "opened_against_wrong_ticket",
    "duplicate_of_existing_claim",
    "case_withdrawn_by_customer",
]
PARTS_COVERAGE_CODES = [
    {"code": "full_parts_and_labor", "includes_parts": True},
    {"code": "parts_only", "includes_parts": True},
    {"code": "labor_only", "includes_parts": False},
    {"code": "none", "includes_parts": False},
]
PARTS_INCLUDING_CODES = ("full_parts_and_labor", "parts_only")
REFUSAL_REASON_CODES = [
    {
        "code": "parts_coverage_not_included",
        "plain_language": "your current support entitlement does not include parts coverage",
    },
    {
        "code": "outside_warranty_period",
        "plain_language": "the part is outside its warranty period",
    },
    {
        "code": "serial_already_replaced",
        "plain_language": "a replacement for this part or serial has already been issued",
    },
    {
        "code": "failure_not_covered",
        "plain_language": "this type of failure is not covered by the warranty",
    },
    {
        "code": "evidence_insufficient",
        "plain_language": "we could not confirm the part, serial or purchase and install date needed",
    },
]
REFUSAL_CODES = tuple(item["code"] for item in REFUSAL_REASON_CODES)
REFUSAL_PLAIN_LANGUAGE = {item["code"]: item["plain_language"] for item in REFUSAL_REASON_CODES}
COVERAGE_CODE_VALUES = tuple(item["code"] for item in PARTS_COVERAGE_CODES)


# ---------------------------------------------------------------------------
# Closed vocabularies used by the state models
# ---------------------------------------------------------------------------
ClaimStatus = Literal["open", "decided", "wording_published", "closed", "voided"]
Outcome = Literal["covered", "refused"]
WarrantyPeriodSource = Literal["resolution", "cited_answer_version", "account_event"]
PartsCoverageCode = Literal["full_parts_and_labor", "parts_only", "labor_only", "none"]
RefusalCode = Literal[
    "parts_coverage_not_included",
    "outside_warranty_period",
    "serial_already_replaced",
    "failure_not_covered",
    "evidence_insufficient",
]
WithdrawalCode = Literal[
    "intake_corrected",
    "decision_recorded_in_error",
    "entitlement_read_superseded",
    "wrong_serial_recorded",
]
NoteTypeCode = Literal["cost", "internal_reasoning", "open_question"]
VoidReasonCode = Literal[
    "opened_against_wrong_ticket",
    "duplicate_of_existing_claim",
    "case_withdrawn_by_customer",
]


# ---------------------------------------------------------------------------
# Refusal envelope for desk-level operational errors
# ---------------------------------------------------------------------------
class DeskError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


def refuses(fn):
    """Turn DeskError / pydantic validation failures into the desk refusal envelope."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except DeskError as exc:
            return exc.envelope()
        except ValidationError as exc:
            first = exc.errors()[0] if exc.errors() else {"msg": "invalid record"}
            return {
                "success": False,
                "error": {
                    "code": "invalid_state",
                    "message": "The request could not be stored: %s." % first.get("msg"),
                    "field": None,
                },
            }

    return wrapper


# ---------------------------------------------------------------------------
# Small argument helpers (JSON types are checked before any lookup or write)
# ---------------------------------------------------------------------------
def _as_str(value, field, required=False):
    if value is None:
        if required:
            raise DeskError("invalid_argument", "%s is required." % field, field)
        return None
    if not isinstance(value, str):
        raise DeskError("invalid_argument_type", "%s must be a string." % field, field)
    return value


def _need_text(value, field):
    text = _as_str(value, field, required=True)
    if not text.strip():
        raise DeskError("invalid_argument", "%s must not be blank." % field, field)
    return text


def _as_int(value, field, required=False):
    if value is None:
        if required:
            raise DeskError("invalid_argument", "%s is required." % field, field)
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeskError("invalid_argument_type", "%s must be an integer." % field, field)
    return value


def _as_number(value, field, required=False):
    if value is None:
        if required:
            raise DeskError("invalid_argument", "%s is required." % field, field)
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DeskError("invalid_argument_type", "%s must be a number." % field, field)
    if value != value or value in (float("inf"), float("-inf")):
        raise DeskError("invalid_argument", "%s must be a finite number." % field, field)
    return value


def _as_str_list(value, field):
    if value is None:
        return None
    if not isinstance(value, list):
        raise DeskError("invalid_argument_type", "%s must be an array of strings." % field, field)
    checked = []
    for item in value:
        if not isinstance(item, str):
            raise DeskError("invalid_argument_type", "%s entries must be strings." % field, field)
        if not item.strip():
            raise DeskError("invalid_argument", "%s entries must not be blank." % field, field)
        checked.append(item)
    return checked


def _as_date(value, field):
    text = _as_str(value, field)
    if text is None:
        return None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise DeskError("invalid_date", "%s must be a valid YYYY-MM-DD calendar date." % field, field)
    if parsed.isoformat() != text:
        raise DeskError(
            "invalid_date",
            "%s must be written as YYYY-MM-DD, for example %s." % (field, parsed.isoformat()),
            field,
        )
    return parsed


def _add_months(start: date, months: int) -> date:
    year = start.year + (start.month - 1 + months) // 12
    month = (start.month - 1 + months) % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _seq(reference: str) -> int:
    try:
        return int(reference.rsplit("-", 1)[1])
    except (IndexError, ValueError):
        return 0


def _to_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value)


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------
class WarrantyClaim(BaseModel):
    warranty_claim_reference: str = Field(description="WarrantyDesk-local claim identifier WC-<year>-<sequence>.")
    ticket_number: str = Field(description="External TicketBoard ticket number; never edited in place.")
    account_ref: str = Field(description="External CustomerDirectory account reference.")
    contact_ref: str = Field(description="External CustomerDirectory contact reference.")
    conversation_ref: str = Field(description="External MailRoom conversation identifier.")
    original_message_ref: str = Field(description="External MailRoom original inbound message identifier.")
    resolution_reference: str = Field(description="External SpecialistDesk resolution reference.")
    resolution_version_number: int = Field(ge=1, description="Version of that resolution.")
    part_number: str = Field(description="Affected part; one half of the replacement coverage key.")
    failure_statement: str = Field(description="Failure exactly as the customer-safe resolution states it.")
    serial_numbers: List[str] = Field(default_factory=list)
    organization_ref: Optional[str] = None
    batch_lot_code: Optional[str] = None
    answer_ref: Optional[str] = None
    answer_version_number: Optional[int] = None
    purchase_or_install_on: Optional[str] = None
    warranty_start_on: Optional[str] = None
    warranty_term_months: Optional[int] = None
    warranty_expires_on: Optional[str] = None
    warranty_period_source: Optional[WarrantyPeriodSource] = None
    warranty_period_source_reference: Optional[str] = None
    status: ClaimStatus = "open"
    created_at: str
    created_by: str
    closed_at: Optional[str] = None
    voided_at: Optional[str] = None
    void_reason_code: Optional[VoidReasonCode] = None


class EntitlementRead(BaseModel):
    entitlement_read_reference: str
    warranty_claim_reference: str
    account_ref: str
    entitlement_reference: str
    entitlement_version: int = Field(ge=1)
    support_level_code: str
    parts_coverage_code: PartsCoverageCode
    first_response_business_hours: float = Field(ge=0)
    calendar_code: str
    coverage_starts_on: str
    coverage_ends_on: str
    account_event_references: List[str] = Field(default_factory=list)
    as_of_date: str
    read_at: str
    read_by: str
    state: Literal["current", "superseded"] = "current"


class EntitlementDecision(BaseModel):
    decision_reference: str
    warranty_claim_reference: str
    outcome: Outcome
    entitlement_read_reference: str
    resolution_reference: str
    resolution_version_number: int = Field(ge=1)
    part_number: str
    decision_date: str
    decided_at: str
    decided_by: str
    refusal_reason_code: Optional[RefusalCode] = None
    refusal_basis: Optional[str] = None
    decided_serial_number: Optional[str] = None
    decided_batch_lot_code: Optional[str] = None
    state: Literal["active", "withdrawn"] = "active"
    supersedes_decision_reference: Optional[str] = None
    withdrawal_reason_code: Optional[WithdrawalCode] = None
    withdrawal_note: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdrawn_by: Optional[str] = None


class ReplacementAuthorization(BaseModel):
    authorization_reference: str
    decision_reference: str
    warranty_claim_reference: str
    ticket_number: str
    part_number: str
    coverage_key: str
    scope_note: str
    issued_at: str
    quantity: int = Field(default=1, ge=1)
    decided_serial_number: Optional[str] = None
    decided_batch_lot_code: Optional[str] = None
    state: Literal["issued", "void"] = "issued"
    voided_at: Optional[str] = None
    void_reason_code: Optional[str] = None


class CustomerSafeDecisionWording(BaseModel):
    wording_reference: str
    warranty_claim_reference: str
    decision_reference: str
    part_number: str
    outcome: Outcome
    headline: str
    body: str
    next_steps: str
    status: Literal["published", "withdrawn"] = "published"
    refusal_reason_code: Optional[RefusalCode] = None
    published_at: str
    published_by: str


class PrivateClaimNote(BaseModel):
    note_reference: str
    warranty_claim_reference: str
    note_type_code: NoteTypeCode
    body: str
    author_ref: str
    created_at: str
    visibility: Literal["internal"] = "internal"


class ClaimEvent(BaseModel):
    event_reference: str
    warranty_claim_reference: str
    ticket_number: str
    event_type: str
    occurred_at: str
    actor_ref: str
    reason: Optional[str] = None
    before: Dict[str, str] = Field(default_factory=dict)
    after: Dict[str, str] = Field(default_factory=dict)


class WarrantyDeskState(BaseModel):
    current_time: str = INITIAL_TIME
    operator_ref: str = OPERATOR_REF
    warranty_claims: Dict[str, WarrantyClaim] = Field(default_factory=dict)
    entitlement_reads: Dict[str, EntitlementRead] = Field(default_factory=dict)
    decisions: Dict[str, EntitlementDecision] = Field(default_factory=dict)
    authorizations: Dict[str, ReplacementAuthorization] = Field(default_factory=dict)
    wordings: Dict[str, CustomerSafeDecisionWording] = Field(default_factory=dict)
    private_notes: Dict[str, PrivateClaimNote] = Field(default_factory=dict)
    events: Dict[str, ClaimEvent] = Field(default_factory=dict)
    claim_seq: int = Field(default=0, ge=0)
    read_seq: int = Field(default=0, ge=0)
    decision_seq: int = Field(default=0, ge=0)
    authorization_seq: int = Field(default=0, ge=0)
    wording_seq: int = Field(default=0, ge=0)
    note_seq: int = Field(default=0, ge=0)
    event_seq: int = Field(default=0, ge=0)


# ---------------------------------------------------------------------------
# Authoring policy and domain validation for Seed / Advance
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/warranty_claims",
        "/entitlement_reads",
        "/decisions",
        "/authorizations",
        "/wordings",
        "/private_notes",
        "/events",
    ],
    "advance": [],
    "protected": ["/current_time", "/operator_ref"],
    "collections": {
        "/warranty_claims": {
            "key": "warranty_claim_reference",
            "counter": "/claim_seq",
            "counter_pattern": r"WC-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/entitlement_reads": {
            "key": "entitlement_read_reference",
            "counter": "/read_seq",
            "counter_pattern": r"ER-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/decisions": {
            "key": "decision_reference",
            "counter": "/decision_seq",
            "counter_pattern": r"WD-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/authorizations": {
            "key": "authorization_reference",
            "counter": "/authorization_seq",
            "counter_pattern": r"RA-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/wordings": {
            "key": "wording_reference",
            "counter": "/wording_seq",
            "counter_pattern": r"DW-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/private_notes": {
            "key": "note_reference",
            "counter": "/note_seq",
            "counter_pattern": r"PN-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_pattern": r"EV-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed / Advance (path permissions stay with the host)."""
    claims = after.get("warranty_claims") or {}
    reads = after.get("entitlement_reads") or {}
    decisions = after.get("decisions") or {}
    authorizations = after.get("authorizations") or {}
    wordings = after.get("wordings") or {}
    notes = after.get("private_notes") or {}
    events = after.get("events") or {}

    live_by_ticket: Dict[str, str] = {}
    for ref, claim in claims.items():
        if ref != claim.get("warranty_claim_reference"):
            raise ValueError(
                "warranty_claims[%s] must be keyed by its warranty_claim_reference %r."
                % (ref, claim.get("warranty_claim_reference"))
            )
        if claim.get("status") != "voided":
            ticket = claim.get("ticket_number")
            if ticket in live_by_ticket:
                raise ValueError(
                    "ticket_number %r already carries claim %r; only a voided claim releases a ticket, "
                    "so void that claim or reuse its reference." % (ticket, live_by_ticket[ticket])
                )
            live_by_ticket[ticket] = ref

    for ref, read in reads.items():
        if read.get("warranty_claim_reference") not in claims:
            raise ValueError(
                "entitlement_reads[%s] names warranty_claim_reference %r, which is not a stored claim."
                % (ref, read.get("warranty_claim_reference"))
            )

    for ref, decision in decisions.items():
        claim_ref = decision.get("warranty_claim_reference")
        if claim_ref not in claims:
            raise ValueError(
                "decisions[%s] names warranty_claim_reference %r, which is not a stored claim."
                % (ref, claim_ref)
            )
        read_ref = decision.get("entitlement_read_reference")
        if read_ref not in reads:
            raise ValueError(
                "decisions[%s] names entitlement_read_reference %r, which is not a stored read." % (ref, read_ref)
            )

    issued_by_key: Dict[str, str] = {}
    for ref, auth in authorizations.items():
        if auth.get("decision_reference") not in decisions:
            raise ValueError(
                "authorizations[%s] names decision_reference %r, which is not a stored decision."
                % (ref, auth.get("decision_reference"))
            )
        if auth.get("state") == "issued":
            key = auth.get("coverage_key")
            if key in issued_by_key:
                raise ValueError(
                    "coverage_key %r already carries issued authorization %r; at most one single-use "
                    "replacement may be issued per part and serial or lot." % (key, issued_by_key[key])
                )
            issued_by_key[key] = ref

    for ref, wording in wordings.items():
        if wording.get("decision_reference") not in decisions:
            raise ValueError(
                "wordings[%s] names decision_reference %r, which is not a stored decision."
                % (ref, wording.get("decision_reference"))
            )

    for ref, note in notes.items():
        if note.get("warranty_claim_reference") not in claims:
            raise ValueError(
                "private_notes[%s] names warranty_claim_reference %r, which is not a stored claim."
                % (ref, note.get("warranty_claim_reference"))
            )

    for ref, event in events.items():
        if event.get("warranty_claim_reference") not in claims:
            raise ValueError(
                "events[%s] names warranty_claim_reference %r, which is not a stored claim."
                % (ref, event.get("warranty_claim_reference"))
            )

    if mode == "advance":
        for ref, old_event in (before.get("events") or {}).items():
            if events.get(ref) != old_event:
                raise ValueError(
                    "events[%s] is append-only claim history and cannot be rewritten by Advance." % ref
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class WarrantyDesk:
    def __init__(self, config: dict):
        self.config = WarrantyDeskState(**config)

    # -- clock ------------------------------------------------------------
    def _now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time).astimezone(NY)

    def _stamp(self) -> str:
        return self._now().isoformat(timespec="seconds")

    def _today(self) -> date:
        return self._now().date()

    def _utc_offset(self) -> str:
        offset = self._now().utcoffset() or timedelta(0)
        sign = "-" if offset < timedelta(0) else "+"
        minutes = abs(int(offset.total_seconds())) // 60
        return "%s%02d:%02d" % (sign, minutes // 60, minutes % 60)

    # -- identifiers ------------------------------------------------------
    def _alloc(self, prefix: str, seq_field: str, taken) -> str:
        seq = getattr(self.config, seq_field)
        year = self._now().year
        while True:
            seq += 1
            reference = "%s-%d-%04d" % (prefix, year, seq)
            if reference not in taken:
                break
        setattr(self.config, seq_field, seq)
        return reference

    # -- lookups ----------------------------------------------------------
    def _claim(self, claim_ref: str) -> WarrantyClaim:
        claim = self.config.warranty_claims.get(claim_ref)
        if claim is None:
            raise DeskError(
                "claim_not_found",
                "No warranty claim %s exists on this desk." % claim_ref,
                "warranty_claim_reference",
            )
        return claim

    def _live_claim_for_ticket(self, ticket: str) -> Optional[WarrantyClaim]:
        candidates = [
            claim
            for claim in self.config.warranty_claims.values()
            if claim.ticket_number == ticket and claim.status != "voided"
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda claim: (_seq(claim.warranty_claim_reference), claim.created_at))

    def _resolve_claim(self, claim_ref: Optional[str], ticket: Optional[str]) -> WarrantyClaim:
        if claim_ref is None and ticket is None:
            raise DeskError(
                "identifier_required",
                "Supply exactly one of warranty_claim_reference or ticket_number.",
                "warranty_claim_reference",
            )
        if claim_ref is not None and ticket is not None:
            raise DeskError(
                "identifier_ambiguous",
                "Supply only one of warranty_claim_reference or ticket_number.",
                "ticket_number",
            )
        if claim_ref is not None:
            return self._claim(claim_ref)
        claim = self._live_claim_for_ticket(ticket)
        if claim is None:
            raise DeskError(
                "claim_not_found",
                "No warranty claim exists for ticket number %s; reading a ticket creates nothing." % ticket,
                "ticket_number",
            )
        return claim

    def _current_read(self, claim_ref: str) -> Optional[EntitlementRead]:
        reads = [
            read
            for read in self.config.entitlement_reads.values()
            if read.warranty_claim_reference == claim_ref and read.state == "current"
        ]
        if not reads:
            return None
        return max(reads, key=lambda read: _seq(read.entitlement_read_reference))

    def _claim_decisions(self, claim_ref: str) -> List[EntitlementDecision]:
        return sorted(
            [d for d in self.config.decisions.values() if d.warranty_claim_reference == claim_ref],
            key=lambda d: _seq(d.decision_reference),
        )

    def _active_decision(self, claim_ref: str) -> Optional[EntitlementDecision]:
        active = [d for d in self._claim_decisions(claim_ref) if d.state == "active"]
        return active[-1] if active else None

    def _claim_authorization(self, claim_ref: str) -> Optional[ReplacementAuthorization]:
        found = [a for a in self.config.authorizations.values() if a.warranty_claim_reference == claim_ref]
        if not found:
            return None
        issued = [a for a in found if a.state == "issued"]
        pool = issued or found
        return max(pool, key=lambda a: _seq(a.authorization_reference))

    def _decision_authorization(self, decision_ref: str) -> Optional[ReplacementAuthorization]:
        found = [a for a in self.config.authorizations.values() if a.decision_reference == decision_ref]
        if not found:
            return None
        issued = [a for a in found if a.state == "issued"]
        pool = issued or found
        return max(pool, key=lambda a: _seq(a.authorization_reference))

    def _claim_wording(self, claim_ref: str) -> Optional[CustomerSafeDecisionWording]:
        found = [w for w in self.config.wordings.values() if w.warranty_claim_reference == claim_ref]
        if not found:
            return None
        return max(found, key=lambda w: _seq(w.wording_reference))

    def _published_wording(self, decision_ref: str) -> Optional[CustomerSafeDecisionWording]:
        found = [
            w
            for w in self.config.wordings.values()
            if w.decision_reference == decision_ref and w.status == "published"
        ]
        if not found:
            return None
        return max(found, key=lambda w: _seq(w.wording_reference))

    def _coverage_key(self, part_number: str, serial: Optional[str], lot: Optional[str]) -> str:
        if serial is not None:
            return "%s|%s" % (part_number, serial)
        if lot is not None:
            return "%s|%s" % (part_number, lot)
        return "%s|unidentified" % part_number

    def _key_authorizations(self, coverage_key: str) -> List[ReplacementAuthorization]:
        return [a for a in self.config.authorizations.values() if a.coverage_key == coverage_key]

    # -- events -----------------------------------------------------------
    def _append_event(
        self,
        claim: WarrantyClaim,
        event_type: str,
        reason: Optional[str] = None,
        before: Optional[Dict[str, str]] = None,
        after: Optional[Dict[str, str]] = None,
    ) -> ClaimEvent:
        reference = self._alloc("EV", "event_seq", self.config.events)
        event = ClaimEvent(
            event_reference=reference,
            warranty_claim_reference=claim.warranty_claim_reference,
            ticket_number=claim.ticket_number,
            event_type=event_type,
            occurred_at=self._stamp(),
            actor_ref=OPERATOR_REF,
            reason=reason,
            before=before or {},
            after=after or {},
        )
        self.config.events[reference] = event
        return event

    # -- serialisers ------------------------------------------------------
    def _claim_out(self, claim: WarrantyClaim) -> dict:
        return {
            "warranty_claim_reference": claim.warranty_claim_reference,
            "ticket_number": claim.ticket_number,
            "account_ref": claim.account_ref,
            "contact_ref": claim.contact_ref,
            "organization_ref": claim.organization_ref,
            "conversation_ref": claim.conversation_ref,
            "original_message_ref": claim.original_message_ref,
            "answer_ref": claim.answer_ref,
            "answer_version_number": claim.answer_version_number,
            "resolution_reference": claim.resolution_reference,
            "resolution_version_number": claim.resolution_version_number,
            "part_number": claim.part_number,
            "serial_numbers": list(claim.serial_numbers),
            "batch_lot_code": claim.batch_lot_code,
            "failure_statement": claim.failure_statement,
            "purchase_or_install_on": claim.purchase_or_install_on,
            "warranty_start_on": claim.warranty_start_on,
            "warranty_term_months": claim.warranty_term_months,
            "warranty_expires_on": claim.warranty_expires_on,
            "warranty_period_source": claim.warranty_period_source,
            "warranty_period_source_reference": claim.warranty_period_source_reference,
            "status": claim.status,
            "created_at": claim.created_at,
            "created_by": claim.created_by,
            "closed_at": claim.closed_at,
            "voided_at": claim.voided_at,
            "void_reason_code": claim.void_reason_code,
        }

    def _read_out(self, read: EntitlementRead) -> dict:
        return {
            "entitlement_read_reference": read.entitlement_read_reference,
            "warranty_claim_reference": read.warranty_claim_reference,
            "account_ref": read.account_ref,
            "entitlement_reference": read.entitlement_reference,
            "entitlement_version": read.entitlement_version,
            "support_level_code": read.support_level_code,
            "parts_coverage_code": read.parts_coverage_code,
            "first_response_business_hours": read.first_response_business_hours,
            "calendar_code": read.calendar_code,
            "coverage_starts_on": read.coverage_starts_on,
            "coverage_ends_on": read.coverage_ends_on,
            "account_event_references": list(read.account_event_references),
            "as_of_date": read.as_of_date,
            "read_at": read.read_at,
            "read_by": read.read_by,
            "state": read.state,
        }

    def _decision_out(self, decision: EntitlementDecision) -> dict:
        read = self.config.entitlement_reads.get(decision.entitlement_read_reference)
        return {
            "decision_reference": decision.decision_reference,
            "warranty_claim_reference": decision.warranty_claim_reference,
            "outcome": decision.outcome,
            "refusal_reason_code": decision.refusal_reason_code,
            "refusal_basis": decision.refusal_basis,
            "entitlement_read_reference": decision.entitlement_read_reference,
            "entitlement_read_state": read.state if read is not None else None,
            "resolution_reference": decision.resolution_reference,
            "resolution_version_number": decision.resolution_version_number,
            "part_number": decision.part_number,
            "decided_serial_number": decision.decided_serial_number,
            "decided_batch_lot_code": decision.decided_batch_lot_code,
            "decision_date": decision.decision_date,
            "decided_at": decision.decided_at,
            "decided_by": decision.decided_by,
            "state": decision.state,
            "supersedes_decision_reference": decision.supersedes_decision_reference,
            "withdrawal_reason_code": decision.withdrawal_reason_code,
            "withdrawal_note": decision.withdrawal_note,
            "withdrawn_at": decision.withdrawn_at,
        }

    def _auth_out(self, auth: ReplacementAuthorization) -> dict:
        return {
            "authorization_reference": auth.authorization_reference,
            "decision_reference": auth.decision_reference,
            "warranty_claim_reference": auth.warranty_claim_reference,
            "ticket_number": auth.ticket_number,
            "part_number": auth.part_number,
            "coverage_key": auth.coverage_key,
            "decided_serial_number": auth.decided_serial_number,
            "decided_batch_lot_code": auth.decided_batch_lot_code,
            "quantity": auth.quantity,
            "scope_note": auth.scope_note,
            "state": auth.state,
            "issued_at": auth.issued_at,
            "voided_at": auth.voided_at,
            "void_reason_code": auth.void_reason_code,
        }

    def _wording_out(self, wording: CustomerSafeDecisionWording) -> dict:
        return {
            "wording_reference": wording.wording_reference,
            "warranty_claim_reference": wording.warranty_claim_reference,
            "decision_reference": wording.decision_reference,
            "part_number": wording.part_number,
            "outcome": wording.outcome,
            "refusal_reason_code": wording.refusal_reason_code,
            "headline": wording.headline,
            "body": wording.body,
            "next_steps": wording.next_steps,
            "status": wording.status,
            "published_at": wording.published_at,
            "published_by": wording.published_by,
        }

    def _note_out(self, note: PrivateClaimNote) -> dict:
        return {
            "note_reference": note.note_reference,
            "warranty_claim_reference": note.warranty_claim_reference,
            "note_type_code": note.note_type_code,
            "body": note.body,
            "author_ref": note.author_ref,
            "created_at": note.created_at,
            "visibility": note.visibility,
        }

    def _event_out(self, event: ClaimEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "warranty_claim_reference": event.warranty_claim_reference,
            "ticket_number": event.ticket_number,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "actor_ref": event.actor_ref,
            "reason": event.reason,
            "before": dict(event.before),
            "after": dict(event.after),
        }

    # ---- public tools ----
    @tool
    @refuses
    def get_warranty_desk_reference(self) -> dict:
        """Read the warranty desk clock, operator and every closed catalogue before recording a claim or decision.

        Returns
            Operator reference, current_time as an America/New_York instant, time zone with its July UTC
            offset, support hours, currency, and the closed decision, claim-status, warranty-period-source,
            parts-coverage, refusal-reason, withdrawal-reason, private-note-type and void-reason catalogues.
        """
        return {
            "operator_ref": self.config.operator_ref,
            "current_time": self._stamp(),
            "time_zone": TIME_ZONE,
            "utc_offset": self._utc_offset(),
            "support_hours": dict(SUPPORT_HOURS),
            "currency": CURRENCY,
            "decision_outcomes": list(DECISION_OUTCOMES),
            "claim_statuses": list(CLAIM_STATUSES),
            "warranty_period_sources": list(WARRANTY_PERIOD_SOURCES),
            "parts_coverage_codes": [dict(item) for item in PARTS_COVERAGE_CODES],
            "refusal_reason_codes": [dict(item) for item in REFUSAL_REASON_CODES],
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "private_note_type_codes": list(PRIVATE_NOTE_TYPE_CODES),
            "void_reason_codes": list(VOID_REASON_CODES),
        }

    @tool
    @refuses
    def read_claim(
        self,
        warranty_claim_reference: Optional[str] = None,
        ticket_number: Optional[str] = None,
    ) -> dict:
        """Read one warranty claim in full by its desk reference or by the TicketBoard ticket number.

        Args:
            warranty_claim_reference: WarrantyDesk claim identifier WC-<year>-<sequence>; supply exactly one of
                this or ticket_number.
            ticket_number: External TicketBoard ticket number carried by the agent; resolves to that ticket's
                non-voided claim and creates nothing when no claim exists.

        Returns:
            The claim with newest-first entitlement reads and decisions, its authorization and wording records,
            private notes and its event trail; reading a ticket without a claim returns claim_not_found.
        """
        claim_ref = _as_str(warranty_claim_reference, "warranty_claim_reference")
        ticket = _as_str(ticket_number, "ticket_number")
        claim = self._resolve_claim(claim_ref, ticket)
        ref = claim.warranty_claim_reference
        reads = sorted(
            [r for r in self.config.entitlement_reads.values() if r.warranty_claim_reference == ref],
            key=lambda r: _seq(r.entitlement_read_reference),
            reverse=True,
        )
        decisions = sorted(
            self._claim_decisions(ref), key=lambda d: _seq(d.decision_reference), reverse=True
        )
        notes = sorted(
            [n for n in self.config.private_notes.values() if n.warranty_claim_reference == ref],
            key=lambda n: _seq(n.note_reference),
        )
        events = sorted(
            [e for e in self.config.events.values() if e.warranty_claim_reference == ref],
            key=lambda e: _seq(e.event_reference),
        )
        authorization = self._claim_authorization(ref)
        wording = self._claim_wording(ref)
        return {
            "claim": self._claim_out(claim),
            "entitlement_reads": [self._read_out(r) for r in reads],
            "decisions": [self._decision_out(d) for d in decisions],
            "authorization": self._auth_out(authorization) if authorization is not None else None,
            "wording": self._wording_out(wording) if wording is not None else None,
            "private_notes": [self._note_out(n) for n in notes],
            "events": [self._event_out(e) for e in events],
        }

    @tool
    @refuses
    def open_claim_from_ticket(
        self,
        ticket_number: str,
        account_ref: str,
        contact_ref: str,
        conversation_ref: str,
        original_message_ref: str,
        resolution_reference: str,
        resolution_version_number: int,
        part_number: str,
        failure_statement: str,
        organization_ref: Optional[str] = None,
        serial_numbers: Optional[List[str]] = None,
        batch_lot_code: Optional[str] = None,
        answer_ref: Optional[str] = None,
        answer_version_number: Optional[int] = None,
        purchase_or_install_on: Optional[str] = None,
        warranty_start_on: Optional[str] = None,
        warranty_term_months: Optional[int] = None,
        warranty_expires_on: Optional[str] = None,
        warranty_period_source: Optional[Literal["resolution", "cited_answer_version"]] = None,
    ) -> dict:
        """Open the warranty claim for one TicketBoard ticket, carrying the references the agent brought over.

        Args:
            ticket_number: External TicketBoard ticket number; a ticket that still carries a non-voided claim
                is refused, and the ticket number is never editable afterwards.
            account_ref: CustomerDirectory account reference the ticket carries.
            contact_ref: CustomerDirectory contact reference named on the ticket.
            conversation_ref: MailRoom conversation identifier the case lives in.
            original_message_ref: MailRoom inbound message that started the conversation.
            resolution_reference: SpecialistDesk customer-safe resolution reference.
            resolution_version_number: That resolution version, a positive integer.
            part_number: Affected part from the resolution (part half of the coverage key).
            failure_statement: Failure exactly as the customer-safe resolution states it; never internal notes.
            organization_ref: CustomerDirectory organization reference when the ticket carries one.
            serial_numbers: Serial strings from the resolution; optional when neither serial nor lot is yet available (such claims may be refused for evidence_insufficient).
            batch_lot_code: Batch or lot code when the resolution identifies a lot instead of a serial; optional when absent from intake.
            answer_ref: AnswerLibrary answer reference cited on the ticket.
            answer_version_number: Published answer version cited with answer_ref (positive integer).
            purchase_or_install_on: Purchase or install date YYYY-MM-DD, only when one is actually stated.
            warranty_start_on: Warranty start date YYYY-MM-DD.
            warranty_term_months: Warranty term in whole calendar months; with the start date it derives
                warranty_expires_on, clamped to the last valid day of the month.
            warranty_expires_on: Warranty expiry date YYYY-MM-DD when stated directly; it must agree with
                start plus term when both are supplied.
            warranty_period_source: resolution or cited_answer_version at opening; account_event is recorded
                later by correct_claim_intake against a mirrored entitlement read.

        Returns:
            The new warranty_claim_reference with ticket, account and part facts, the derived warranty expiry
            and its source reference, status open, and created_at/created_by; no decision is created yet.
        """
        ticket = _need_text(ticket_number, "ticket_number")
        account = _need_text(account_ref, "account_ref")
        contact = _need_text(contact_ref, "contact_ref")
        conversation = _need_text(conversation_ref, "conversation_ref")
        message = _need_text(original_message_ref, "original_message_ref")
        resolution = _as_str(resolution_reference, "resolution_reference", required=True)
        resolution_version = _as_int(resolution_version_number, "resolution_version_number", required=True)
        if resolution_version < 1:
            raise DeskError(
                "resolution_reference_required",
                "resolution_version_number must be a positive integer.",
                "resolution_version_number",
            )
        if not resolution.strip():
            raise DeskError(
                "resolution_reference_required",
                "resolution_reference must not be blank.",
                "resolution_reference",
            )
        part = _as_str(part_number, "part_number", required=True)
        failure = _as_str(failure_statement, "failure_statement", required=True)
        org = _as_str(organization_ref, "organization_ref")
        if org is not None and not org.strip():
            raise DeskError("invalid_argument", "organization_ref must not be blank when supplied.", "organization_ref")
        serials = _as_str_list(serial_numbers, "serial_numbers")
        lot = _as_str(batch_lot_code, "batch_lot_code")
        if lot is not None and not lot.strip():
            raise DeskError("invalid_argument", "batch_lot_code must not be blank when supplied.", "batch_lot_code")
        answer = _as_str(answer_ref, "answer_ref")
        if answer is not None and not answer.strip():
            raise DeskError("invalid_argument", "answer_ref must not be blank when supplied.", "answer_ref")
        answer_version = _as_int(answer_version_number, "answer_version_number")
        purchase = _as_date(purchase_or_install_on, "purchase_or_install_on")
        start = _as_date(warranty_start_on, "warranty_start_on")
        term = _as_int(warranty_term_months, "warranty_term_months")
        expiry = _as_date(warranty_expires_on, "warranty_expires_on")
        source = _as_str(warranty_period_source, "warranty_period_source")

        existing = self._live_claim_for_ticket(ticket)
        if existing is not None:
            raise DeskError(
                "claim_already_exists_for_ticket",
                "Ticket %s already has warranty claim %s." % (ticket, existing.warranty_claim_reference),
                "ticket_number",
            )
        if not str(part).strip():
            raise DeskError(
                "identifiers_insufficient",
                "Claim for ticket %s needs a non-empty part_number." % ticket,
                "part_number",
            )
        if not str(failure).strip():
            raise DeskError(
                "failure_statement_missing",
                "Claim for ticket %s needs the failure exactly as the customer-safe resolution states it." % ticket,
                "failure_statement",
            )
        if answer_version is not None:
            if answer_version < 1:
                raise DeskError(
                    "invalid_version_number",
                    "answer_version_number must be a positive integer.",
                    "answer_version_number",
                )
            if answer is None:
                raise DeskError(
                    "answer_reference_required",
                    "answer_version_number requires the cited answer_ref.",
                    "answer_ref",
                )
        if source is not None and source not in ("resolution", "cited_answer_version"):
            raise DeskError(
                "warranty_period_source_invalid",
                "warranty_period_source must be resolution or cited_answer_version at opening; account_event is "
                "recorded by correct_claim_intake against a mirrored entitlement read.",
                "warranty_period_source",
            )
        if term is not None and term < 1:
            raise DeskError(
                "warranty_period_incomplete",
                "warranty_term_months must be a positive whole number of months.",
                "warranty_term_months",
            )
        if start is None and (term is not None or expiry is not None):
            raise DeskError(
                "warranty_period_incomplete",
                "warranty_start_on is required with warranty_term_months or warranty_expires_on.",
                "warranty_start_on",
            )
        if start is not None and term is None and expiry is None:
            raise DeskError(
                "warranty_period_incomplete",
                "warranty_start_on needs warranty_term_months or warranty_expires_on.",
                "warranty_term_months",
            )
        if start is not None and term is not None:
            derived = _add_months(start, term)
            if expiry is not None and expiry != derived:
                raise DeskError(
                    "warranty_period_inconsistent",
                    "warranty_expires_on %s contradicts %s plus %d months (%s)."
                    % (expiry.isoformat(), start.isoformat(), term, derived.isoformat()),
                    "warranty_expires_on",
                )
            expiry = derived
        if source is not None and start is None and expiry is None:
            raise DeskError(
                "warranty_period_incomplete",
                "A warranty_period_source needs a stored warranty start or expiry date.",
                "warranty_period_source",
            )
        if source == "cited_answer_version" and (answer is None or answer_version is None):
            raise DeskError(
                "answer_reference_required",
                "warranty_period_source cited_answer_version needs answer_ref and answer_version_number.",
                "answer_ref",
            )

        source_reference = None
        if source == "resolution":
            source_reference = "%s@%d" % (resolution, resolution_version)
        elif source == "cited_answer_version":
            source_reference = "%s@%d" % (answer, answer_version)

        reference = self._alloc("WC", "claim_seq", self.config.warranty_claims)
        stamp = self._stamp()
        claim = WarrantyClaim(
            warranty_claim_reference=reference,
            ticket_number=ticket,
            account_ref=account,
            contact_ref=contact,
            organization_ref=org,
            conversation_ref=conversation,
            original_message_ref=message,
            answer_ref=answer,
            answer_version_number=answer_version,
            resolution_reference=resolution,
            resolution_version_number=resolution_version,
            part_number=part,
            serial_numbers=serials or [],
            batch_lot_code=lot,
            failure_statement=failure,
            purchase_or_install_on=purchase.isoformat() if purchase is not None else None,
            warranty_start_on=start.isoformat() if start is not None else None,
            warranty_term_months=term,
            warranty_expires_on=expiry.isoformat() if expiry is not None else None,
            warranty_period_source=source,
            warranty_period_source_reference=source_reference,
            status="open",
            created_at=stamp,
            created_by=OPERATOR_REF,
        )
        self.config.warranty_claims[reference] = claim
        self._append_event(claim, "claim_opened", reason="Claim opened from ticket %s." % ticket)
        return {
            "warranty_claim_reference": claim.warranty_claim_reference,
            "ticket_number": claim.ticket_number,
            "account_ref": claim.account_ref,
            "part_number": claim.part_number,
            "serial_numbers": list(claim.serial_numbers),
            "batch_lot_code": claim.batch_lot_code,
            "warranty_expires_on": claim.warranty_expires_on,
            "warranty_period_source": claim.warranty_period_source,
            "warranty_period_source_reference": claim.warranty_period_source_reference,
            "status": claim.status,
            "created_at": claim.created_at,
            "created_by": claim.created_by,
        }

    @tool
    @refuses
    def correct_claim_intake(
        self,
        warranty_claim_reference: str,
        correction_reason: str,
        account_ref: Optional[str] = None,
        contact_ref: Optional[str] = None,
        organization_ref: Optional[str] = None,
        conversation_ref: Optional[str] = None,
        original_message_ref: Optional[str] = None,
        answer_ref: Optional[str] = None,
        answer_version_number: Optional[int] = None,
        resolution_reference: Optional[str] = None,
        resolution_version_number: Optional[int] = None,
        part_number: Optional[str] = None,
        serial_numbers: Optional[List[str]] = None,
        batch_lot_code: Optional[str] = None,
        failure_statement: Optional[str] = None,
        purchase_or_install_on: Optional[str] = None,
        warranty_start_on: Optional[str] = None,
        warranty_term_months: Optional[int] = None,
        warranty_expires_on: Optional[str] = None,
        warranty_period_source: Optional[Literal["resolution", "cited_answer_version", "account_event"]] = None,
        warranty_source_reference: Optional[str] = None,
    ) -> dict:
        """Repair mis-keyed intake on an undecided claim, keeping the previous values in its event trail.

        Args:
            warranty_claim_reference: Claim to repair, from read_claim or list_claims.
            correction_reason: Stated reason stored on the intake_corrected event.
            account_ref: Replacement CustomerDirectory account reference; the current entitlement read is
                marked superseded so a fresh read must be recorded before a decision.
            contact_ref: Replacement CustomerDirectory contact reference.
            organization_ref: Replacement CustomerDirectory organization reference.
            conversation_ref: Replacement MailRoom conversation identifier after a ticket re-cite.
            original_message_ref: Replacement MailRoom inbound message identifier.
            answer_ref: Replacement AnswerLibrary answer reference.
            answer_version_number: Replacement published answer version, a positive integer.
            resolution_reference: Replacement SpecialistDesk resolution reference.
            resolution_version_number: Replacement resolution version, a positive integer.
            part_number: Corrected affected part.
            serial_numbers: Corrected serial array; send an empty array to clear serials only when a batch is stored.
            batch_lot_code: Corrected batch or lot code.
            failure_statement: Corrected failure text taken from the customer-safe resolution only.
            purchase_or_install_on: Corrected purchase or install date YYYY-MM-DD.
            warranty_start_on: Corrected warranty start date YYYY-MM-DD.
            warranty_term_months: Corrected warranty term in whole calendar months.
            warranty_expires_on: Corrected warranty expiry date YYYY-MM-DD; must agree with start plus term.
            warranty_period_source: resolution, cited_answer_version or account_event.
            warranty_source_reference: Dated account-event reference from the claim's current entitlement read;
                required only when the warranty period source is account_event.

        Returns:
            The corrected claim plus the intake_corrected event with before/after values; refused with
            decision_active_exists while a decision is active and with claim_terminal once closed or voided.
        """
        claim_ref = _need_text(warranty_claim_reference, "warranty_claim_reference")
        reason = _need_text(correction_reason, "correction_reason")
        claim = self._claim(claim_ref)
        if claim.status in ("closed", "voided"):
            raise DeskError(
                "claim_terminal",
                "Claim %s is %s; its intake can no longer be corrected." % (claim_ref, claim.status),
                "warranty_claim_reference",
            )
        active = self._active_decision(claim_ref)
        if active is not None:
            raise DeskError(
                "decision_active_exists",
                "Claim %s has active decision %s; withdraw the decision before correcting intake."
                % (claim_ref, active.decision_reference),
                "warranty_claim_reference",
            )

        supplied_claims = {
            "account_ref": account_ref,
            "contact_ref": contact_ref,
            "organization_ref": organization_ref,
            "conversation_ref": conversation_ref,
            "original_message_ref": original_message_ref,
            "answer_ref": answer_ref,
            "resolution_reference": resolution_reference,
            "part_number": part_number,
            "batch_lot_code": batch_lot_code,
            "failure_statement": failure_statement,
        }
        proposed = {
            "account_ref": claim.account_ref,
            "contact_ref": claim.contact_ref,
            "organization_ref": claim.organization_ref,
            "conversation_ref": claim.conversation_ref,
            "original_message_ref": claim.original_message_ref,
            "answer_ref": claim.answer_ref,
            "answer_version_number": claim.answer_version_number,
            "resolution_reference": claim.resolution_reference,
            "resolution_version_number": claim.resolution_version_number,
            "part_number": claim.part_number,
            "serial_numbers": list(claim.serial_numbers),
            "batch_lot_code": claim.batch_lot_code,
            "failure_statement": claim.failure_statement,
            "purchase_or_install_on": claim.purchase_or_install_on,
            "warranty_start_on": claim.warranty_start_on,
            "warranty_term_months": claim.warranty_term_months,
            "warranty_expires_on": claim.warranty_expires_on,
            "warranty_period_source": claim.warranty_period_source,
        }

        for name, value in supplied_claims.items():
            text = _as_str(value, name)
            if text is None:
                continue
            if not text.strip():
                raise DeskError("invalid_argument", "%s must not be blank when supplied." % name, name)
            proposed[name] = text

        for name, value in (
            ("answer_version_number", answer_version_number),
            ("resolution_version_number", resolution_version_number),
            ("warranty_term_months", warranty_term_months),
        ):
            number = _as_int(value, name)
            if number is None:
                continue
            if number < 1:
                code = "warranty_period_incomplete" if name == "warranty_term_months" else "invalid_version_number"
                raise DeskError(code, "%s must be a positive integer." % name, name)
            proposed[name] = number

        for name, value in (
            ("purchase_or_install_on", purchase_or_install_on),
            ("warranty_start_on", warranty_start_on),
            ("warranty_expires_on", warranty_expires_on),
        ):
            parsed = _as_date(value, name)
            if parsed is None:
                continue
            proposed[name] = parsed.isoformat()

        serials = _as_str_list(serial_numbers, "serial_numbers")
        if serials is not None:
            proposed["serial_numbers"] = serials
        lot = proposed["batch_lot_code"]
        if lot is not None and not lot.strip():
            raise DeskError("invalid_argument", "batch_lot_code must not be blank.", "batch_lot_code")

        source = _as_str(warranty_period_source, "warranty_period_source")
        source_reference_arg = _as_str(warranty_source_reference, "warranty_source_reference")
        if source is not None:
            if source not in WARRANTY_PERIOD_SOURCES:
                raise DeskError(
                    "warranty_period_source_invalid",
                    "warranty_period_source must be resolution, cited_answer_version or account_event.",
                    "warranty_period_source",
                )
            proposed["warranty_period_source"] = source
        elif source_reference_arg is not None:
            raise DeskError(
                "warranty_period_source_invalid",
                "warranty_source_reference is only meaningful with warranty_period_source account_event.",
                "warranty_period_source",
            )

        if not str(proposed["part_number"]).strip():
            raise DeskError("identifiers_insufficient", "part_number must not be blank.", "part_number")
        # Part-only claims remain valid so evidence_insufficient decisions can be recorded.
        if not str(proposed["failure_statement"]).strip():
            raise DeskError(
                "invalid_argument", "failure_statement must not be blank.", "failure_statement"
            )
        if proposed["answer_version_number"] is not None and not proposed["answer_ref"]:
            raise DeskError(
                "answer_reference_required",
                "answer_version_number requires the cited answer_ref on the claim.",
                "answer_ref",
            )

        start_text = proposed["warranty_start_on"]
        term = proposed["warranty_term_months"]
        expiry_text = proposed["warranty_expires_on"]
        if start_text and term:
            derived = _add_months(date.fromisoformat(start_text), term)
            if expiry_text and date.fromisoformat(expiry_text) != derived:
                raise DeskError(
                    "warranty_period_inconsistent",
                    "warranty_expires_on %s contradicts %s plus %d months (%s)."
                    % (expiry_text, start_text, term, derived.isoformat()),
                    "warranty_expires_on",
                )
            proposed["warranty_expires_on"] = derived.isoformat()
        elif start_text and not expiry_text:
            raise DeskError(
                "warranty_period_incomplete",
                "warranty_start_on needs warranty_term_months or warranty_expires_on.",
                "warranty_term_months",
            )
        elif not start_text and (term or expiry_text):
            raise DeskError(
                "warranty_period_incomplete",
                "warranty_start_on is required with warranty_term_months or warranty_expires_on.",
                "warranty_start_on",
            )

        source_value = proposed["warranty_period_source"]
        derived_source_reference = claim.warranty_period_source_reference
        if source_value == "account_event":
            current = self._current_read(claim_ref)
            if source_reference_arg is None:
                raise DeskError(
                    "account_event_reference_unknown",
                    "warranty_source_reference must name a dated account event from the claim's current "
                    "entitlement read.",
                    "warranty_source_reference",
                )
            if current is None or source_reference_arg not in current.account_event_references:
                raise DeskError(
                    "account_event_reference_unknown",
                    "Account event %s is not recorded on claim %s's current entitlement read; record the "
                    "CustomerDirectory read first." % (source_reference_arg, claim_ref),
                    "warranty_source_reference",
                )
            derived_source_reference = source_reference_arg
        elif source_value == "resolution":
            derived_source_reference = "%s@%d" % (
                proposed["resolution_reference"],
                proposed["resolution_version_number"],
            )
        elif source_value == "cited_answer_version":
            if proposed["answer_ref"] is None or proposed["answer_version_number"] is None:
                raise DeskError(
                    "answer_reference_required",
                    "warranty_period_source cited_answer_version needs answer_ref and "
                    "answer_version_number on the claim.",
                    "answer_ref",
                )
            derived_source_reference = "%s@%d" % (
                proposed["answer_ref"],
                proposed["answer_version_number"],
            )
        proposed["warranty_period_source_reference"] = derived_source_reference

        before: Dict[str, str] = {}
        after: Dict[str, str] = {}
        changes = []
        for name, value in proposed.items():
            current_value = getattr(claim, name)
            if isinstance(value, list):
                changed = list(current_value or []) != list(value)
            else:
                changed = current_value != value
            if changed:
                before[name] = _to_text(current_value)
                after[name] = _to_text(value)
                changes.append((name, value))
        if not changes:
            raise DeskError(
                "no_changes", "None of the supplied values differ from claim %s; nothing was corrected." % claim_ref
            )

        for name, value in changes:
            setattr(claim, name, value)
        if "account_ref" in before:
            for read in self.config.entitlement_reads.values():
                if read.warranty_claim_reference == claim_ref and read.state == "current":
                    read.state = "superseded"
        event = self._append_event(claim, "intake_corrected", reason=reason, before=before, after=after)
        return {"claim": self._claim_out(claim), "event": self._event_out(event)}

    @tool
    @refuses
    def record_entitlement_read(
        self,
        warranty_claim_reference: str,
        account_ref: str,
        entitlement_reference: str,
        entitlement_version: int,
        support_level_code: str,
        parts_coverage_code: str,
        first_response_business_hours: float,
        calendar_code: str,
        coverage_starts_on: str,
        coverage_ends_on: str,
        account_event_references: Optional[List[str]] = None,
        as_of_date: Optional[str] = None,
    ) -> dict:
        """Mirror one CustomerDirectory entitlement read onto the claim as dated, immutable evidence.

        Args:
            warranty_claim_reference: Claim the evidence belongs to.
            account_ref: CustomerDirectory account reference read; it must equal the claim's account_ref.
            entitlement_reference: CustomerDirectory entitlement identifier as displayed there.
            entitlement_version: CustomerDirectory version of that entitlement, a positive integer.
            support_level_code: Peer support-level code mirrored verbatim; not interpreted here.
            parts_coverage_code: full_parts_and_labor, parts_only, labor_only or none.
            first_response_business_hours: Peer first-response target in business hours, mirrored as evidence only
                (WarrantyDesk never computes or changes a TicketBoard deadline).
            calendar_code: Peer business-calendar code mirrored verbatim.
            coverage_starts_on: First covered date YYYY-MM-DD.
            coverage_ends_on: Last covered date YYYY-MM-DD.
            account_event_references: Dated CustomerDirectory account events actually seen in this read.
            as_of_date: Date the mirrored values describe, YYYY-MM-DD; defaults to the local date of current_time
                and may not be in the future.

        Returns:
            The stored entitlement_read with its reference, read_at and state current, plus the reference of the
            read it superseded; CustomerDirectory is never written back to.
        """
        claim_ref = _need_text(warranty_claim_reference, "warranty_claim_reference")
        claim = self._claim(claim_ref)
        if claim.status in ("closed", "voided"):
            raise DeskError(
                "claim_terminal",
                "Claim %s is %s; no entitlement read can be recorded against it." % (claim_ref, claim.status),
                "warranty_claim_reference",
            )
        account = _need_text(account_ref, "account_ref")
        if account != claim.account_ref:
            raise DeskError(
                "account_reference_mismatch",
                "Claim %s is recorded against account %s; the supplied read is for %s."
                % (claim_ref, claim.account_ref, account),
                "account_ref",
            )
        entitlement = _need_text(entitlement_reference, "entitlement_reference")
        version = _as_int(entitlement_version, "entitlement_version", required=True)
        if version < 1:
            raise DeskError(
                "invalid_version_number", "entitlement_version must be a positive integer.", "entitlement_version"
            )
        support = _need_text(support_level_code, "support_level_code")
        coverage = _need_text(parts_coverage_code, "parts_coverage_code")
        if coverage not in COVERAGE_CODE_VALUES:
            raise DeskError(
                "invalid_parts_coverage_code",
                "parts_coverage_code must be one of %s." % ", ".join(COVERAGE_CODE_VALUES),
                "parts_coverage_code",
            )
        hours = _as_number(first_response_business_hours, "first_response_business_hours", required=True)
        if hours < 0:
            raise DeskError(
                "invalid_argument",
                "first_response_business_hours must be zero or greater.",
                "first_response_business_hours",
            )
        calendar_code_text = _need_text(calendar_code, "calendar_code")
        starts = _as_date(coverage_starts_on, "coverage_starts_on")
        ends = _as_date(coverage_ends_on, "coverage_ends_on")
        if starts is None or ends is None:
            raise DeskError(
                "entitlement_fields_incomplete",
                "coverage_starts_on and coverage_ends_on are required so a decision can name the coverage window "
                "it rested on.",
                "coverage_starts_on" if starts is None else "coverage_ends_on",
            )
        if ends < starts:
            raise DeskError(
                "invalid_coverage_window",
                "coverage_ends_on %s precedes coverage_starts_on %s." % (ends.isoformat(), starts.isoformat()),
                "coverage_ends_on",
            )
        seen_events = _as_str_list(account_event_references, "account_event_references") or []
        as_of = _as_date(as_of_date, "as_of_date")
        local_today = self._today()
        if as_of is not None and as_of > local_today:
            raise DeskError(
                "future_dated_evidence",
                "as_of_date %s is later than the local date %s of the desk clock."
                % (as_of.isoformat(), local_today.isoformat()),
                "as_of_date",
            )
        if as_of is None:
            as_of = local_today

        superseded_reference = None
        current_reads = sorted(
            [
                r
                for r in self.config.entitlement_reads.values()
                if r.warranty_claim_reference == claim_ref and r.state == "current"
            ],
            key=lambda r: _seq(r.entitlement_read_reference),
        )
        for read in current_reads:
            read.state = "superseded"
            superseded_reference = read.entitlement_read_reference

        reference = self._alloc("ER", "read_seq", self.config.entitlement_reads)
        stored = EntitlementRead(
            entitlement_read_reference=reference,
            warranty_claim_reference=claim_ref,
            account_ref=account,
            entitlement_reference=entitlement,
            entitlement_version=version,
            support_level_code=support,
            parts_coverage_code=coverage,
            first_response_business_hours=float(hours),
            calendar_code=calendar_code_text,
            coverage_starts_on=starts.isoformat(),
            coverage_ends_on=ends.isoformat(),
            account_event_references=seen_events,
            as_of_date=as_of.isoformat(),
            read_at=self._stamp(),
            read_by=OPERATOR_REF,
            state="current",
        )
        self.config.entitlement_reads[reference] = stored
        self._append_event(
            claim,
            "entitlement_read_recorded",
            reason="CustomerDirectory entitlement %s version %d read as of %s."
            % (entitlement, version, as_of.isoformat()),
        )
        return {
            "entitlement_read": self._read_out(stored),
            "superseded_read_reference": superseded_reference,
        }

    @tool
    @refuses
    def add_private_note(
        self,
        warranty_claim_reference: str,
        note_type_code: str,
        body: str,
    ) -> dict:
        """Keep cost figures, internal reasoning or open questions beside a claim, never in customer wording.

        Args:
            warranty_claim_reference: Claim the note is attached to.
            note_type_code: cost, internal_reasoning or open_question.
            body: Internal note text stored verbatim; it may contain USD amounts and is never readable by the
                customer-safe wording composition path.

        Returns:
            The stored note with its reference, author, local created_at and internal visibility, plus the
            claim's note_count; notes are accepted on open, decided, wording_published and closed claims.
        """
        claim_ref = _need_text(warranty_claim_reference, "warranty_claim_reference")
        claim = self._claim(claim_ref)
        if claim.status == "voided":
            raise DeskError(
                "claim_voided", "Claim %s is voided; no private note can be added." % claim_ref, "warranty_claim_reference"
            )
        note_type = _need_text(note_type_code, "note_type_code")
        if note_type not in PRIVATE_NOTE_TYPE_CODES:
            raise DeskError(
                "note_type_code_invalid",
                "note_type_code must be one of %s." % ", ".join(PRIVATE_NOTE_TYPE_CODES),
                "note_type_code",
            )
        text = _as_str(body, "body", required=True)
        if not text.strip():
            raise DeskError("note_body_required", "body must not be blank.", "body")
        reference = self._alloc("PN", "note_seq", self.config.private_notes)
        note = PrivateClaimNote(
            note_reference=reference,
            warranty_claim_reference=claim_ref,
            note_type_code=note_type,
            body=text,
            author_ref=OPERATOR_REF,
            created_at=self._stamp(),
            visibility="internal",
        )
        self.config.private_notes[reference] = note
        self._append_event(claim, "private_note_added", reason="%s note %s recorded internally." % (note_type, reference))
        count = len([n for n in self.config.private_notes.values() if n.warranty_claim_reference == claim_ref])
        return {"note": self._note_out(note), "note_count": count}

    @tool
    @refuses
    def record_decision(
        self,
        warranty_claim_reference: str,
        outcome: str,
        entitlement_read_reference: str,
        decided_serial_number: Optional[str] = None,
        decided_batch_lot_code: Optional[str] = None,
        supersedes_decision_reference: Optional[str] = None,
        refusal_reason_code: Optional[str] = None,
        refusal_basis: Optional[str] = None,
    ) -> dict:
        """Record the one adjudication of a claim: covered with its single-use authorization, or refused.

        Args:
            warranty_claim_reference: Claim being decided.
            outcome: covered or refused.
            entitlement_read_reference: The claim's current entitlement read, which the decision names as its basis;
                a superseded read is refused so the CustomerDirectory read must be re-cited.
            decided_serial_number: The one serial recorded on the claim that the replacement would cover; supply
                exactly one of this or decided_batch_lot_code (both may be omitted only for a refused decision with
                refusal_reason_code evidence_insufficient when the claim carries neither).
            decided_batch_lot_code: The claim's batch or lot code when the unit is lot-identified.
            supersedes_decision_reference: The claim's latest withdrawn decision this one replaces; required once
                the claim carries a withdrawn decision and omitted otherwise.
            refusal_reason_code: Required when refused; one of the catalogue codes, whose evidentiary trigger must
                be present on the stored claim and read.
            refusal_basis: Written private basis, required for failure_not_covered; never enters customer wording.

        Returns:
            The decision record, the issued replacement authorization for a covered outcome (or null), and the
            claim status decided; any refusal writes nothing at all.
        """
        claim_ref = _need_text(warranty_claim_reference, "warranty_claim_reference")
        claim = self._claim(claim_ref)
        if claim.status == "voided":
            raise DeskError(
                "claim_voided", "Claim %s is voided and accepts no decision." % claim_ref, "warranty_claim_reference"
            )
        if claim.status == "closed":
            raise DeskError(
                "claim_closed", "Claim %s is closed and accepts no decision." % claim_ref, "warranty_claim_reference"
            )
        active_decision = self._active_decision(claim_ref)
        if active_decision is not None:
            raise DeskError(
                "decision_active_exists",
                "Claim %s already has active decision %s; withdraw it before recording another."
                % (claim_ref, active_decision.decision_reference),
                "warranty_claim_reference",
            )

        decision_outcome = _need_text(outcome, "outcome")
        if decision_outcome not in DECISION_OUTCOMES:
            raise DeskError(
                "outcome_invalid",
                "outcome must be one of %s." % ", ".join(DECISION_OUTCOMES),
                "outcome",
            )

        supersedes = _as_str(supersedes_decision_reference, "supersedes_decision_reference")
        withdrawn = [d for d in self._claim_decisions(claim_ref) if d.state == "withdrawn"]
        if withdrawn:
            latest_withdrawn = withdrawn[-1]
            if supersedes is None:
                raise DeskError(
                    "supersedes_reference_required",
                    "Claim %s carries withdrawn decision %s; supersedes_decision_reference must name it."
                    % (claim_ref, latest_withdrawn.decision_reference),
                    "supersedes_decision_reference",
                )
            if supersedes != latest_withdrawn.decision_reference:
                raise DeskError(
                    "supersedes_reference_invalid",
                    "supersedes_decision_reference must be the claim's latest withdrawn decision %s."
                    % latest_withdrawn.decision_reference,
                    "supersedes_decision_reference",
                )
        elif supersedes is not None:
            raise DeskError(
                "supersedes_reference_invalid",
                "Claim %s carries no withdrawn decision to supersede." % claim_ref,
                "supersedes_decision_reference",
            )

        read_ref = _need_text(entitlement_read_reference, "entitlement_read_reference")
        read = self.config.entitlement_reads.get(read_ref)
        if read is None or read.warranty_claim_reference != claim_ref:
            raise DeskError(
                "entitlement_read_missing",
                "Claim %s has no entitlement read %s; record the CustomerDirectory read first."
                % (claim_ref, read_ref),
                "entitlement_read_reference",
            )
        if read.account_ref != claim.account_ref:
            raise DeskError(
                "account_reference_mismatch",
                "Entitlement read %s was taken for account %s but claim %s is recorded against %s."
                % (read_ref, read.account_ref, claim_ref, claim.account_ref),
                "entitlement_read_reference",
            )
        current = self._current_read(claim_ref)
        if current is None:
            raise DeskError(
                "entitlement_read_missing",
                "Claim %s has no current entitlement read; record the CustomerDirectory read first." % claim_ref,
                "entitlement_read_reference",
            )
        if read.state != "current" or current.entitlement_read_reference != read_ref:
            raise DeskError(
                "entitlement_read_stale",
                "Entitlement read %s is superseded; cite the claim's current read %s."
                % (read_ref, current.entitlement_read_reference),
                "entitlement_read_reference",
            )

        serial = _as_str(decided_serial_number, "decided_serial_number")
        lot = _as_str(decided_batch_lot_code, "decided_batch_lot_code")
        if serial is not None and not serial.strip():
            raise DeskError("invalid_argument", "decided_serial_number must not be blank.", "decided_serial_number")
        if lot is not None and not lot.strip():
            raise DeskError("invalid_argument", "decided_batch_lot_code must not be blank.", "decided_batch_lot_code")
        basis = _as_str(refusal_basis, "refusal_basis")
        code = _as_str(refusal_reason_code, "refusal_reason_code")
        unidentified_refusal = (
            decision_outcome == "refused"
            and code == "evidence_insufficient"
            and serial is None
            and lot is None
            and not claim.serial_numbers
            and claim.batch_lot_code is None
        )
        if not unidentified_refusal:
            if (serial is None) == (lot is None):
                raise DeskError(
                    "decision_scope_required",
                    "Supply exactly one of decided_serial_number or decided_batch_lot_code; the part and its serial or "
                    "lot are resolved from the claim's own recorded facts (omit both only for a refused "
                    "evidence_insufficient decision on a claim without serial or lot).",
                    "decided_serial_number",
                )
            if serial is not None:
                if serial not in claim.serial_numbers:
                    raise DeskError(
                        "part_serial_not_on_claim",
                        "Serial %s is not recorded on claim %s (serials: %s)."
                        % (serial, claim_ref, ", ".join(claim.serial_numbers) or "none"),
                        "decided_serial_number",
                    )
            elif claim.batch_lot_code is None or lot != claim.batch_lot_code:
                raise DeskError(
                    "part_serial_not_on_claim",
                    "Lot %s is not the batch_lot_code recorded on claim %s (%s)."
                    % (lot, claim_ref, claim.batch_lot_code or "none"),
                    "decided_batch_lot_code",
                )

        coverage_key = self._coverage_key(claim.part_number, serial, lot)
        key_authorizations = self._key_authorizations(coverage_key)
        today_text = self._today().isoformat()

        if decision_outcome == "covered":
            if key_authorizations:
                existing = key_authorizations[0]
                raise DeskError(
                    "covered_blocked_serial_already_authorized",
                    "Part %s serial or lot %s already carries authorization %s (%s); record a refused decision "
                    "with refusal_reason_code serial_already_replaced."
                    % (claim.part_number, serial or lot, existing.authorization_reference, existing.state),
                    "outcome",
                )
            if read.parts_coverage_code not in PARTS_INCLUDING_CODES:
                raise DeskError(
                    "covered_not_supported",
                    "Mirrored parts_coverage_code %s does not include parts; record the decision as refused with "
                    "refusal_reason_code parts_coverage_not_included." % read.parts_coverage_code,
                    "outcome",
                )
            if not claim.warranty_expires_on:
                raise DeskError(
                    "covered_not_supported",
                    "Claim %s has no dated warranty basis on file; record the decision as refused with "
                    "refusal_reason_code evidence_insufficient." % claim_ref,
                    "outcome",
                )
            if today_text > claim.warranty_expires_on:
                raise DeskError(
                    "covered_not_supported",
                    "Decision date %s is after warranty_expires_on %s; record the decision as refused with "
                    "refusal_reason_code outside_warranty_period." % (today_text, claim.warranty_expires_on),
                    "outcome",
                )
            if today_text < read.coverage_starts_on or today_text > read.coverage_ends_on:
                raise DeskError(
                    "covered_not_supported",
                    "Decision date %s falls outside the mirrored entitlement coverage window %s..%s; record the "
                    "decision as refused with refusal_reason_code parts_coverage_not_included."
                    % (today_text, read.coverage_starts_on, read.coverage_ends_on),
                    "outcome",
                )
            if code is not None:
                raise DeskError(
                    "refusal_code_not_applicable",
                    "refusal_reason_code is only accepted with outcome refused.",
                    "refusal_reason_code",
                )
        else:
            if code is None:
                raise DeskError(
                    "refusal_code_required",
                    "refusal_reason_code is required when the outcome is refused.",
                    "refusal_reason_code",
                )
            if code not in REFUSAL_CODES:
                raise DeskError(
                    "refusal_code_invalid",
                    "refusal_reason_code must be one of %s." % ", ".join(REFUSAL_CODES),
                    "refusal_reason_code",
                )
            if code == "parts_coverage_not_included":
                parts_included = read.parts_coverage_code in PARTS_INCLUDING_CODES
                window_active = read.coverage_starts_on <= today_text <= read.coverage_ends_on
                if parts_included and window_active:
                    raise DeskError(
                        "refusal_code_not_applicable",
                        "Mirrored coverage %s includes parts and is active on %s, so "
                        "parts_coverage_not_included is not supported." % (read.parts_coverage_code, today_text),
                        "refusal_reason_code",
                    )
            elif code == "outside_warranty_period":
                if not claim.warranty_expires_on or today_text <= claim.warranty_expires_on:
                    raise DeskError(
                        "refusal_code_not_applicable",
                        "outside_warranty_period needs a stored warranty_expires_on that decision date %s exceeds."
                        % today_text,
                        "refusal_reason_code",
                    )
            elif code == "serial_already_replaced":
                if not key_authorizations:
                    raise DeskError(
                        "refusal_code_not_applicable",
                        "No replacement authorization exists for coverage key %s, so serial_already_replaced is "
                        "not supported." % coverage_key,
                        "refusal_reason_code",
                    )
            elif code == "evidence_insufficient":
                if claim.warranty_expires_on and (claim.serial_numbers or claim.batch_lot_code is not None):
                    raise DeskError(
                        "refusal_code_not_applicable",
                        "Claim %s carries both a dated warranty basis (expires %s) and a serial/lot identifier, so "
                        "evidence_insufficient is not supported." % (claim_ref, claim.warranty_expires_on),
                        "refusal_reason_code",
                    )
            elif code == "failure_not_covered":
                if basis is None or not basis.strip():
                    raise DeskError(
                        "refusal_basis_required",
                        "failure_not_covered needs a written refusal_basis describing the judgment.",
                        "refusal_basis",
                    )

        stamp = self._stamp()
        decision_reference = self._alloc("WD", "decision_seq", self.config.decisions)
        decision = EntitlementDecision(
            decision_reference=decision_reference,
            warranty_claim_reference=claim_ref,
            outcome=decision_outcome,
            entitlement_read_reference=read_ref,
            resolution_reference=claim.resolution_reference,
            resolution_version_number=claim.resolution_version_number,
            part_number=claim.part_number,
            decision_date=today_text,
            decided_at=stamp,
            decided_by=OPERATOR_REF,
            refusal_reason_code=code,
            refusal_basis=basis,
            decided_serial_number=serial,
            decided_batch_lot_code=lot,
            state="active",
            supersedes_decision_reference=supersedes,
        )
        self.config.decisions[decision_reference] = decision
        authorization = None
        if decision_outcome == "covered":
            authorization_reference = self._alloc("RA", "authorization_seq", self.config.authorizations)
            scope_note = (
                "Replacement of serial %s only." % serial
                if serial is not None
                else "Replacement of batch lot %s only." % lot
            )
            authorization = ReplacementAuthorization(
                authorization_reference=authorization_reference,
                decision_reference=decision_reference,
                warranty_claim_reference=claim_ref,
                ticket_number=claim.ticket_number,
                part_number=claim.part_number,
                coverage_key=coverage_key,
                scope_note=scope_note,
                issued_at=stamp,
                quantity=1,
                decided_serial_number=serial,
                decided_batch_lot_code=lot,
                state="issued",
            )
            self.config.authorizations[authorization_reference] = authorization
        claim.status = "decided"
        self._append_event(
            claim,
            "decision_recorded",
            reason="%s decision %s on coverage key %s." % (decision_outcome, decision_reference, coverage_key),
        )
        return {
            "decision": self._decision_out(decision),
            "authorization": self._auth_out(authorization) if authorization is not None else None,
            "claim_status": claim.status,
        }

    @tool
    @refuses
    def withdraw_decision(
        self,
        warranty_claim_reference: str,
        decision_reference: str,
        withdrawal_reason_code: str,
        withdrawal_note: str,
    ) -> dict:
        """Withdraw an active decision, voiding its authorization so a corrected decision can be recorded.

        Args:
            warranty_claim_reference: Claim carrying the decision to withdraw.
            decision_reference: Active decision returned by record_decision or read_claim.
            withdrawal_reason_code: intake_corrected, decision_recorded_in_error, entitlement_read_superseded
                or wrong_serial_recorded.
            withdrawal_note: Stated reason kept on the withdrawn decision and its event.

        Returns:
            The claim status (open unless the claim was already closed), the withdrawn decision with its reason and
            instant, the voided authorization, and the withdrawn wording status. The coverage key stays flagged
            as previously authorized, so it can only ever carry a serial_already_replaced refusal afterwards.
        """
        claim_ref = _need_text(warranty_claim_reference, "warranty_claim_reference")
        claim = self._claim(claim_ref)
        decision_ref = _need_text(decision_reference, "decision_reference")
        decision = self.config.decisions.get(decision_ref)
        if decision is None or decision.warranty_claim_reference != claim_ref:
            raise DeskError(
                "decision_not_found",
                "Claim %s has no decision %s." % (claim_ref, decision_ref),
                "decision_reference",
            )
        if decision.state == "withdrawn":
            raise DeskError(
                "decision_already_withdrawn",
                "Decision %s is already withdrawn." % decision_ref,
                "decision_reference",
            )
        code = _need_text(withdrawal_reason_code, "withdrawal_reason_code")
        if code not in WITHDRAWAL_REASON_CODES:
            raise DeskError(
                "withdrawal_reason_code_invalid",
                "withdrawal_reason_code must be one of %s." % ", ".join(WITHDRAWAL_REASON_CODES),
                "withdrawal_reason_code",
            )
        note = _as_str(withdrawal_note, "withdrawal_note", required=True)
        if not note.strip():
            raise DeskError(
                "withdrawal_note_required",
                "withdrawal_note must state why the decision is withdrawn.",
                "withdrawal_note",
            )
        stamp = self._stamp()
        decision.state = "withdrawn"
        decision.withdrawal_reason_code = code
        decision.withdrawal_note = note
        decision.withdrawn_at = stamp
        decision.withdrawn_by = OPERATOR_REF

        voided = None
        for auth in self.config.authorizations.values():
            if auth.decision_reference == decision_ref and auth.state == "issued":
                auth.state = "void"
                auth.voided_at = stamp
                auth.void_reason_code = code
                voided = auth
        if voided is None:
            voided = self._decision_authorization(decision_ref)
        wording_status = None
        for wording in self.config.wordings.values():
            if wording.decision_reference == decision_ref and wording.status == "published":
                wording.status = "withdrawn"
                wording_status = "withdrawn"
        if claim.status != "closed":
            claim.status = "open"
        self._append_event(
            claim,
            "decision_withdrawn",
            reason=note,
            before={"decision_reference": decision_ref, "state": "active"},
            after={"decision_reference": decision_ref, "state": "withdrawn", "withdrawal_reason_code": code},
        )
        return {
            "claim_status": claim.status,
            "decision": {
                "decision_reference": decision.decision_reference,
                "state": decision.state,
                "withdrawal_reason_code": decision.withdrawal_reason_code,
                "withdrawal_note": decision.withdrawal_note,
                "withdrawn_at": decision.withdrawn_at,
            },
            "authorization": (
                {
                    "authorization_reference": voided.authorization_reference,
                    "coverage_key": voided.coverage_key,
                    "state": voided.state,
                    "voided_at": voided.voided_at,
                    "void_reason_code": voided.void_reason_code,
                }
                if voided is not None
                else None
            ),
            "wording_status": wording_status,
        }

    @tool
    @refuses
    def publish_decision_wording(self, warranty_claim_reference: str) -> dict:
        """Freeze the customer-safe decision wording the agent must reply with for a claim's active decision.

        Args:
            warranty_claim_reference: Claim whose active decision is published; no free text is accepted, so note
                text, cost figures and refusal bases cannot enter the wording.

        Returns:
            The immutable wording record with headline, body, next steps, the part, outcome and coded reason, plus
            the claim status wording_published. A wrong wording is corrected only by withdrawing the decision.
        """
        claim_ref = _need_text(warranty_claim_reference, "warranty_claim_reference")
        claim = self._claim(claim_ref)
        if claim.status == "voided":
            raise DeskError(
                "claim_voided", "Claim %s is voided and has no decision to publish." % claim_ref, "warranty_claim_reference"
            )
        decision = self._active_decision(claim_ref)
        if decision is None:
            raise DeskError(
                "decision_missing",
                "Claim %s has no active decision to publish." % claim_ref,
                "warranty_claim_reference",
            )
        if self._published_wording(decision.decision_reference) is not None:
            raise DeskError(
                "wording_already_published",
                "Decision %s already carries published customer-safe wording." % decision.decision_reference,
                "warranty_claim_reference",
            )

        serial = decision.decided_serial_number
        lot = decision.decided_batch_lot_code
        if serial is not None:
            label, identifier = "serial", serial
            scope_phrase = " (serial %s)" % serial
        elif lot is not None:
            label, identifier = "batch lot", lot
            scope_phrase = " (batch lot %s)" % lot
        else:
            label, identifier = "", ""
            scope_phrase = ""
        part = decision.part_number
        if decision.outcome == "covered":
            headline = "Warranty coverage approved for part %s" % part
            body = "Your warranty claim for part %s (%s %s) has been approved." % (part, label, identifier)
            next_steps = (
                "One replacement unit will be arranged with our parts team for %s %s; they will confirm dispatch "
                "with you." % (label, identifier)
            )
            wording_code = None
        else:
            wording_code = decision.refusal_reason_code
            headline = "Warranty claim for part %s not approved" % part
            body = "Your warranty claim for part %s%s was reviewed and could not be approved because %s." % (
                part,
                scope_phrase,
                REFUSAL_PLAIN_LANGUAGE[wording_code],
            )
            next_steps = "No replacement will be issued under this claim."

        reference = self._alloc("DW", "wording_seq", self.config.wordings)
        wording = CustomerSafeDecisionWording(
            wording_reference=reference,
            warranty_claim_reference=claim_ref,
            decision_reference=decision.decision_reference,
            part_number=part,
            outcome=decision.outcome,
            headline=headline,
            body=body,
            next_steps=next_steps,
            status="published",
            refusal_reason_code=wording_code,
            published_at=self._stamp(),
            published_by=OPERATOR_REF,
        )
        self.config.wordings[reference] = wording
        if claim.status != "closed":
            claim.status = "wording_published"
        self._append_event(
            claim,
            "wording_published",
            reason="Customer-safe wording %s published for decision %s."
            % (reference, decision.decision_reference),
        )
        return {"wording": self._wording_out(wording), "claim_status": claim.status}

    @tool
    @refuses
    def get_published_wording(
        self,
        ticket_number: Optional[str] = None,
        warranty_claim_reference: Optional[str] = None,
    ) -> dict:
        """Retrieve the frozen customer-safe decision wording the agent replies with, by ticket or claim.

        Args:
            ticket_number: TicketBoard ticket number the agent is working; resolves to its non-voided claim and
                creates nothing.
            warranty_claim_reference: WarrantyDesk claim identifier when the administrator cites the claim directly;
                supply exactly one of this or ticket_number.

        Returns:
            The wording text with its reference, the decision reference and covered or refused outcome, the part,
            the refusal code when refused, the verified contact_ref for the reply and published_at. WarrantyDesk
            sends nothing; MailRoom owns the outbound message and its delivery receipt.
        """
        claim_ref = _as_str(warranty_claim_reference, "warranty_claim_reference")
        ticket = _as_str(ticket_number, "ticket_number")
        claim = self._resolve_claim(claim_ref, ticket)
        ref = claim.warranty_claim_reference
        decision = self._active_decision(ref)
        wording = self._published_wording(decision.decision_reference) if decision is not None else None
        if wording is None:
            raise DeskError(
                "wording_not_published",
                "Claim %s has no published customer-safe wording." % ref,
                "warranty_claim_reference" if warranty_claim_reference is not None else "ticket_number",
            )
        return {
            "wording_reference": wording.wording_reference,
            "warranty_claim_reference": ref,
            "ticket_number": claim.ticket_number,
            "decision_reference": wording.decision_reference,
            "outcome": wording.outcome,
            "refusal_reason_code": wording.refusal_reason_code,
            "part_number": wording.part_number,
            "contact_ref": claim.contact_ref,
            "headline": wording.headline,
            "body": wording.body,
            "next_steps": wording.next_steps,
            "published_at": wording.published_at,
        }

    @tool
    @refuses
    def lookup_part_serial_history(
        self,
        part_number: str,
        serial_number: Optional[str] = None,
        batch_lot_code: Optional[str] = None,
        account_ref: Optional[str] = None,
    ) -> dict:
        """Prove whether a part, serial, lot or account already carries warranty claims or a replacement.

        Args:
            part_number: Affected part to look up; one half of the coverage key.
            serial_number: Serial to check for prior claims or an issued replacement authorization.
            batch_lot_code: Batch or lot code to check when the unit is lot-identified.
            account_ref: CustomerDirectory account reference to widen the lookup to that account's claims.

        Returns:
            One row per matching claim with its ticket, claim status, latest decision outcome and the authorization
            reference and state (issued or void), plus total; supplying no serial, lot or account is refused.
        """
        part = _need_text(part_number, "part_number")
        serial = _as_str(serial_number, "serial_number")
        lot = _as_str(batch_lot_code, "batch_lot_code")
        account = _as_str(account_ref, "account_ref")
        for name, value in (
            ("serial_number", serial),
            ("batch_lot_code", lot),
            ("account_ref", account),
        ):
            if value is not None and not value.strip():
                raise DeskError("invalid_argument", "%s must not be blank when supplied." % name, name)
        if serial is None and lot is None and account is None:
            raise DeskError(
                "scope_required",
                "Supply serial_number, batch_lot_code or account_ref with part_number; a global dump is never "
                "returned.",
                "serial_number",
            )

        matches = []
        candidates = sorted(
            self.config.warranty_claims.values(),
            key=lambda c: _seq(c.warranty_claim_reference),
            reverse=True,
        )
        for claim in candidates:
            if claim.part_number != part:
                continue
            hit = False
            if serial is not None and serial in claim.serial_numbers:
                hit = True
            if lot is not None and claim.batch_lot_code == lot:
                hit = True
            if account is not None and claim.account_ref == account:
                hit = True
            if not hit:
                continue
            decisions = self._claim_decisions(claim.warranty_claim_reference)
            latest = decisions[-1] if decisions else None
            authorization = self._claim_authorization(claim.warranty_claim_reference)
            matches.append(
                {
                    "warranty_claim_reference": claim.warranty_claim_reference,
                    "ticket_number": claim.ticket_number,
                    "account_ref": claim.account_ref,
                    "claim_status": claim.status,
                    "decision_reference": latest.decision_reference if latest is not None else None,
                    "outcome": latest.outcome if latest is not None else None,
                    "refusal_reason_code": latest.refusal_reason_code if latest is not None else None,
                    "decided_serial_number": latest.decided_serial_number if latest is not None else None,
                    "decided_batch_lot_code": latest.decided_batch_lot_code if latest is not None else None,
                    "decided_at": latest.decided_at if latest is not None else None,
                    "authorization_reference": (
                        authorization.authorization_reference if authorization is not None else None
                    ),
                    "authorization_state": authorization.state if authorization is not None else None,
                    "coverage_key": authorization.coverage_key if authorization is not None else None,
                }
            )
        return {
            "part_number": part,
            "serial_number": serial,
            "batch_lot_code": lot,
            "account_ref": account,
            "matches": matches,
            "total": len(matches),
        }

    @tool
    @refuses
    def close_claim(self, warranty_claim_reference: str) -> dict:
        """Close a decided claim once its customer-safe wording is published; closure is WarrantyDesk-local.

        Args:
            warranty_claim_reference: Claim to close; it must carry an active decision and published wording for
                that decision.

        Returns:
            The closed claim summary with closed_at and its decision, authorization and wording references. Closure
            never implies MailRoom delivery or TicketBoard resolution, and the decision may still be withdrawn.
        """
        claim_ref = _need_text(warranty_claim_reference, "warranty_claim_reference")
        claim = self._claim(claim_ref)
        if claim.status == "voided":
            raise DeskError(
                "claim_voided", "Claim %s is voided and cannot be closed." % claim_ref, "warranty_claim_reference"
            )
        if claim.status == "closed":
            raise DeskError(
                "claim_already_closed",
                "Claim %s is already closed." % claim_ref,
                "warranty_claim_reference",
            )
        decision = self._active_decision(claim_ref)
        if decision is None:
            raise DeskError(
                "decision_or_wording_missing",
                "Claim %s cannot close: it has no active decision." % claim_ref,
                "warranty_claim_reference",
            )
        wording = self._published_wording(decision.decision_reference)
        if wording is None:
            raise DeskError(
                "decision_or_wording_missing",
                "Claim %s cannot close: no published wording for its active decision %s."
                % (claim_ref, decision.decision_reference),
                "warranty_claim_reference",
            )
        authorization = self._decision_authorization(decision.decision_reference)
        if decision.outcome == "covered" and (authorization is None or authorization.state != "issued"):
            raise DeskError(
                "decision_or_wording_missing",
                "Claim %s cannot close: covered decision %s carries no issued replacement authorization."
                % (claim_ref, decision.decision_reference),
                "warranty_claim_reference",
            )
        claim.status = "closed"
        claim.closed_at = self._stamp()
        self._append_event(claim, "claim_closed", reason="Claim closed with decision %s." % decision.decision_reference)
        return {
            "warranty_claim_reference": claim.warranty_claim_reference,
            "ticket_number": claim.ticket_number,
            "status": claim.status,
            "closed_at": claim.closed_at,
            "decision_reference": decision.decision_reference,
            "outcome": decision.outcome,
            "authorization_reference": authorization.authorization_reference if authorization is not None else None,
            "wording_reference": wording.wording_reference,
        }

    @tool
    @refuses
    def void_claim(self, warranty_claim_reference: str, void_reason_code: str) -> dict:
        """Abandon a claim that should never have been opened, releasing its ticket number for a fresh claim.

        Args:
            warranty_claim_reference: Claim to abandon.
            void_reason_code: opened_against_wrong_ticket, duplicate_of_existing_claim or
                case_withdrawn_by_customer.

        Returns:
            The voided claim summary with voided_at and void_reason_code plus ticket_number_released true. An active
            decision must be withdrawn first; a withdrawn decision's voided authorization keeps its key flagged.
        """
        claim_ref = _need_text(warranty_claim_reference, "warranty_claim_reference")
        claim = self._claim(claim_ref)
        if claim.status in ("closed", "voided"):
            raise DeskError(
                "claim_terminal",
                "Claim %s is %s and cannot be voided." % (claim_ref, claim.status),
                "warranty_claim_reference",
            )
        active = self._active_decision(claim_ref)
        if active is not None:
            raise DeskError(
                "claim_has_active_decision",
                "Claim %s has active decision %s; withdraw the decision before voiding."
                % (claim_ref, active.decision_reference),
                "warranty_claim_reference",
            )
        code = _need_text(void_reason_code, "void_reason_code")
        if code not in VOID_REASON_CODES:
            raise DeskError(
                "void_reason_code_invalid",
                "void_reason_code must be one of %s." % ", ".join(VOID_REASON_CODES),
                "void_reason_code",
            )
        claim.status = "voided"
        claim.voided_at = self._stamp()
        claim.void_reason_code = code
        self._append_event(claim, "claim_voided", reason="Claim voided: %s." % code)
        return {
            "warranty_claim_reference": claim.warranty_claim_reference,
            "ticket_number": claim.ticket_number,
            "status": claim.status,
            "voided_at": claim.voided_at,
            "void_reason_code": claim.void_reason_code,
            "ticket_number_released": self._live_claim_for_ticket(claim.ticket_number) is None,
        }

    @tool
    @refuses
    def list_claims(
        self,
        status: Optional[str] = None,
        account_ref: Optional[str] = None,
        ticket_number: Optional[str] = None,
        opened_from: Optional[str] = None,
        opened_to: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Scoped worklist of warranty claims, filtered by status, account, ticket or opening-date window.

        Args:
            status: open, decided, wording_published, closed or voided.
            account_ref: CustomerDirectory account reference to list that account's claims.
            ticket_number: TicketBoard ticket number to list the claim opened from it.
            opened_from: Inclusive earliest local opening date YYYY-MM-DD.
            opened_to: Inclusive latest local opening date YYYY-MM-DD.
            page: Page number, default 1.
            per_page: Rows per page, default 20, maximum 100.

        Returns:
            Newest-first claim rows carrying references, part and serial or lot, status, created_at, the latest
            decision outcome and the authorization state, plus page, per_page and total; a scope is required.
        """
        status_filter = _as_str(status, "status")
        account_filter = _as_str(account_ref, "account_ref")
        ticket_filter = _as_str(ticket_number, "ticket_number")
        from_date = _as_date(opened_from, "opened_from")
        to_date = _as_date(opened_to, "opened_to")
        if status_filter is not None and status_filter not in CLAIM_STATUSES:
            raise DeskError(
                "status_invalid",
                "status must be one of %s." % ", ".join(CLAIM_STATUSES),
                "status",
            )
        for name, value in (
            ("account_ref", account_filter),
            ("ticket_number", ticket_filter),
        ):
            if value is not None and not value.strip():
                raise DeskError("invalid_argument", "%s must not be blank when supplied." % name, name)
        page_number = _as_int(page, "page")
        page_size = _as_int(per_page, "per_page")
        page_number = 1 if page_number is None else page_number
        page_size = 20 if page_size is None else page_size
        if page_number < 1 or page_size < 1:
            raise DeskError(
                "invalid_pagination",
                "page and per_page must be one or greater.",
                "page" if page_number < 1 else "per_page",
            )
        if page_size > 100:
            page_size = 100
        if (
            status_filter is None
            and account_filter is None
            and ticket_filter is None
            and from_date is None
            and to_date is None
        ):
            raise DeskError(
                "scope_required",
                "Supply at least one of status, account_ref, ticket_number, opened_from or opened_to.",
                "status",
            )

        rows = []
        claims = sorted(
            self.config.warranty_claims.values(),
            key=lambda c: (_seq(c.warranty_claim_reference), c.created_at),
            reverse=True,
        )
        for claim in claims:
            if status_filter is not None and claim.status != status_filter:
                continue
            if account_filter is not None and claim.account_ref != account_filter:
                continue
            if ticket_filter is not None and claim.ticket_number != ticket_filter:
                continue
            opened_on = claim.created_at[:10]
            if from_date is not None and opened_on < from_date.isoformat():
                continue
            if to_date is not None and opened_on > to_date.isoformat():
                continue
            decisions = self._claim_decisions(claim.warranty_claim_reference)
            latest = decisions[-1] if decisions else None
            authorization = self._claim_authorization(claim.warranty_claim_reference)
            rows.append(
                {
                    "warranty_claim_reference": claim.warranty_claim_reference,
                    "ticket_number": claim.ticket_number,
                    "account_ref": claim.account_ref,
                    "contact_ref": claim.contact_ref,
                    "part_number": claim.part_number,
                    "serial_numbers": list(claim.serial_numbers),
                    "batch_lot_code": claim.batch_lot_code,
                    "status": claim.status,
                    "created_at": claim.created_at,
                    "latest_decision_reference": latest.decision_reference if latest is not None else None,
                    "latest_outcome": latest.outcome if latest is not None else None,
                    "refusal_reason_code": latest.refusal_reason_code if latest is not None else None,
                    "authorization_state": authorization.state if authorization is not None else None,
                }
            )
        total = len(rows)
        start = (page_number - 1) * page_size
        return {
            "claims": rows[start : start + page_size],
            "page": page_number,
            "per_page": page_size,
            "total": total,
        }

DATABASE_SCHEMA = [
    WarrantyClaim,
    EntitlementRead,
    EntitlementDecision,
    ReplacementAuthorization,
    CustomerSafeDecisionWording,
    PrivateClaimNote,
    ClaimEvent,
    WarrantyDeskState,
]

TOOL_CLASS = WarrantyDesk

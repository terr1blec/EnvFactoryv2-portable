"""CardLedger: Harlow Foods' benefits-card transaction register.

The card program administrator's record of posted benefits-card charges and
credits per employee card, with numbered corrections, voids, reinstatements and
the dated per-employee read that ClaimDesk pins and ReviewDesk reconciles
against billed amounts.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on the host's tz database
    from zoneinfo import ZoneInfo

    _NEW_YORK = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NEW_YORK = timezone(timedelta(hours=-4))

OPERATOR = "card_program_administrator"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
CENT = Decimal("0.01")

PLAN_CODES = ("MED-CHOICE", "FSA-HLTH", "FSA-DEP")
PROGRAM_PLAN = {
    "FSA-HLTH-CARD": "FSA-HLTH",
    "HRA-CARD": "MED-CHOICE",
    "FSA-DEP-CARD": "FSA-DEP",
}
PROGRAM_LABELS = {
    "FSA-HLTH-CARD": "health FSA debit card",
    "HRA-CARD": "health reimbursement arrangement card",
    "FSA-DEP-CARD": "dependent-care FSA debit card",
}
CARD_STATUSES = ("ACTIVE", "SUSPENDED", "CLOSED")
TXN_STATUSES = ("POSTED", "VOIDED")
TXN_TYPES = ("PURCHASE", "REFUND")
CHANGE_REASONS = (
    "WRONG-EMPLOYEE-CARD",
    "WRONG-MERCHANT",
    "WRONG-SERVICE-DATE",
    "WRONG-POSTED-DATE",
    "WRONG-AMOUNT",
    "WRONG-TYPE",
    "PROCESSOR-FILE-ERROR",
)
VOID_REASONS = (
    "DUPLICATE-POSTING",
    "MISPOSTED-EMPLOYEE",
    "CHARGE-REVERSED-BY-MERCHANT",
    "ENTERED-IN-ERROR",
    "CARDHOLDER-DISPUTE",
)
REINSTATE_REASONS = (
    "VOID-ENTERED-IN-ERROR",
    "DISPUTE-RESOLVED-IN-FAVOR-OF-CHARGE",
)
MCC_LABELS = {
    "8011": "Doctors/physicians",
    "8021": "Dentists",
    "8042": "Optometrists",
    "8062": "Hospitals",
    "8071": "Medical/dental labs",
    "8099": "Medical services NEC",
    "5912": "Drug stores/pharmacies",
}
READ_EXCLUSION_REASONS = ("MERCHANT-MISMATCH",)
EFFECTIVE_FIELDS = (
    "card_reference",
    "employee_number",
    "merchant_name",
    "merchant_city",
    "merchant_state",
    "merchant_category_code",
    "transaction_date",
    "posted_date",
    "amount_usd",
    "transaction_type",
)


class _Refusal(Exception):
    """A controlled business refusal carrying the register's error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _strict_date(value, field: str, code: str = "INVALID-DATE") -> str:
    if not isinstance(value, str):
        raise _Refusal(code, f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal(code, f"{field}: {value!r} is not a valid calendar date.", field)
    if parsed.isoformat() != value:
        raise _Refusal(
            code,
            f"{field} must be a zero-padded YYYY-MM-DD calendar date; {value!r} does not round-trip.",
            field,
        )
    return value


def _amount(value, field: str = "amount_usd") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "INVALID-AMOUNT",
            f"{field} must be a positive USD number with at most two decimals.",
            field,
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise _Refusal("INVALID-AMOUNT", f"{field} must be a finite USD amount.", field)
    dec = Decimal(str(value))
    if dec <= 0:
        raise _Refusal(
            "INVALID-AMOUNT",
            f"{field} must be greater than 0.00; the sign is carried by transaction_type.",
            field,
        )
    if -dec.as_tuple().exponent > 2:
        raise _Refusal(
            "INVALID-AMOUNT",
            f"{field} must carry at most two decimals; {value!r} has more.",
            field,
        )
    return float(dec.quantize(CENT, rounding=ROUND_HALF_UP))


def _money(value) -> float:
    return float(Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP))


def _decimal(value) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def _text(value, field: str, code: str = "INVALID-TEXT", non_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal(code, f"{field} must be a string.", field)
    if non_empty and len(value) == 0:
        raise _Refusal(code, f"{field} must not be empty.", field)
    return value


def _enum(value, allowed, field: str, code: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(code, f"{field} is not a value this register accepts.", field)
    return value


def _local_date(instant: str) -> str:
    try:
        moment = datetime.fromisoformat(str(instant).replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal("INTERNAL-ERROR", "The register clock does not hold a valid instant.")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_NEW_YORK).date().isoformat()


class EmployeeCard(BaseModel):
    """Benefits-card account for one employee on one plan."""

    card_reference: str = Field(description="Minted card identifier, e.g. CRD-2481-01.")
    employee_number: str = Field(description="Shared cross-desk employee key, digits only.")
    cardholder_display_name: Optional[str] = Field(default=None, description="Display label only.")
    plan_code: Literal["MED-CHOICE", "FSA-HLTH", "FSA-DEP"] = Field(description="Plan the card draws on.")
    card_program_code: Literal["FSA-HLTH-CARD", "HRA-CARD", "FSA-DEP-CARD"] = Field(
        description="Card program, paired with plan_code."
    )
    pan_last_four: str = Field(pattern=r"^\d{4}$", description="Last four digits; never a full PAN.")
    card_status: Literal["ACTIVE", "SUSPENDED", "CLOSED"] = Field(default="ACTIVE", description="Card status.")
    issued_date: str = Field(description="America/New_York date the card was issued.")
    closed_date: Optional[str] = Field(default=None, description="America/New_York close date when CLOSED.")


class CardTransaction(BaseModel):
    """One posted benefits-card line; the effective values are the latest version."""

    transaction_reference: str = Field(description="Minted transaction identifier, e.g. TXN-0001.")
    card_reference: str = Field(description="Card the line currently belongs to.")
    employee_number: str = Field(description="Employee the line currently belongs to.")
    processor_transaction_id: str = Field(description="Processor settlement line id; unique in the register.")
    merchant_name: str = Field(description="Merchant name as posted.")
    merchant_city: str = Field(description="Merchant city.")
    merchant_state: str = Field(description="Two-letter merchant state.")
    merchant_category_code: str = Field(description="Four-digit ISO 18245 merchant category code.")
    transaction_date: str = Field(description="America/New_York date the charge occurred at the merchant.")
    posted_date: str = Field(description="America/New_York date the line settled into the register.")
    amount_usd: float = Field(gt=0, description="Positive USD magnitude to the cent.")
    transaction_type: Literal["PURCHASE", "REFUND"] = Field(description="PURCHASE or REFUND line.")
    status: Literal["POSTED", "VOIDED"] = Field(description="POSTED or VOIDED.")
    current_version: int = Field(default=1, ge=1, description="Latest version number.")
    void_reason_code: Optional[
        Literal[
            "DUPLICATE-POSTING",
            "MISPOSTED-EMPLOYEE",
            "CHARGE-REVERSED-BY-MERCHANT",
            "ENTERED-IN-ERROR",
            "CARDHOLDER-DISPUTE",
        ]
    ] = Field(default=None, description="Void reason when VOIDED.")
    void_note: Optional[str] = Field(default=None, description="Void explanation when VOIDED.")
    voided_at: Optional[str] = Field(default=None, description="Instant the current void was recorded.")
    recorded_at: str = Field(description="Instant version 1 was recorded.")
    recorded_by: str = Field(default=OPERATOR, description="Operator label.")


class CardTransactionVersion(BaseModel):
    """Immutable numbered snapshot of a transaction."""

    version_key: str = Field(description="Storage key, transaction_reference:version_number.")
    transaction_reference: str = Field(description="Transaction this version belongs to.")
    version_number: int = Field(ge=1, description="Sequential version number starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior version; null for version 1.")
    card_reference: str = Field(description="Card effective in this version.")
    employee_number: str = Field(description="Employee effective in this version.")
    processor_transaction_id: str = Field(description="Processor identifier, unchanged across versions.")
    merchant_name: str = Field(description="Merchant name effective in this version.")
    merchant_city: str = Field(description="Merchant city effective in this version.")
    merchant_state: str = Field(description="Merchant state effective in this version.")
    merchant_category_code: str = Field(description="MCC effective in this version.")
    transaction_date: str = Field(description="Merchant-side date effective in this version.")
    posted_date: str = Field(description="Settlement date effective in this version.")
    amount_usd: float = Field(gt=0, description="Positive USD amount effective in this version.")
    transaction_type: Literal["PURCHASE", "REFUND"] = Field(description="Type effective in this version.")
    status: Literal["POSTED", "VOIDED"] = Field(description="Status effective in this version.")
    void_reason_code: Optional[str] = Field(default=None, description="Void reason when this version is VOIDED.")
    void_note: Optional[str] = Field(default=None, description="Void explanation when this version is VOIDED.")
    voided_at: Optional[str] = Field(default=None, description="Void instant when this version is VOIDED.")
    change_reason_code: Optional[str] = Field(default=None, description="Catalog reason for this change.")
    change_note: Optional[str] = Field(default=None, description="Explanation of this change.")
    recorded_at: str = Field(description="Instant this version was recorded.")
    recorded_by: str = Field(default=OPERATOR, description="Operator label.")


class ReadLine(BaseModel):
    """One snapshotted transaction line inside a card transaction read."""

    transaction_reference: str = Field(description="Transaction identifier.")
    version_number: int = Field(description="Version snapshotted.")
    merchant_name: str = Field(description="Merchant name at snapshot time.")
    merchant_category_code: str = Field(description="MCC at snapshot time.")
    transaction_date: str = Field(description="Merchant-side date at snapshot time.")
    posted_date: str = Field(description="Settlement date at snapshot time.")
    amount_usd: float = Field(description="USD amount at snapshot time.")
    transaction_type: Literal["PURCHASE", "REFUND"] = Field(description="Type at snapshot time.")
    status: Literal["POSTED", "VOIDED"] = Field(description="Status at snapshot time.")


class ExcludedLine(BaseModel):
    """Same-day line at a non-matching merchant, surfaced rather than dropped."""

    transaction_reference: str = Field(description="Transaction identifier.")
    version_number: int = Field(default=1, ge=1, description="Version snapshotted.")
    employee_number: str = Field(default="", description="Employee the line belonged to at snapshot time.")
    card_reference: str = Field(default="", description="Card the line belonged to at snapshot time.")
    merchant_name: str = Field(description="Merchant name at snapshot time.")
    amount_usd: float = Field(description="USD amount at snapshot time.")
    transaction_type: Literal["PURCHASE", "REFUND"] = Field(description="Type at snapshot time.")
    status: Literal["POSTED", "VOIDED"] = Field(description="Status at snapshot time.")
    reason_code: Literal["MERCHANT-MISMATCH"] = Field(description="Why the line was excluded.")


class CardTransactionRead(BaseModel):
    """Immutable dated per-employee transaction answer."""

    read_reference: str = Field(description="Minted read identifier, e.g. CRD-READ-0001.")
    employee_number: str = Field(description="Employee the read covers.")
    provider_name: Optional[str] = Field(default=None, description="Provider filter echoed verbatim.")
    service_date: str = Field(description="America/New_York service date matched.")
    read_at: str = Field(description="Instant the read was minted.")
    read_local_date: str = Field(description="America/New_York date of read_at.")
    transactions: List[ReadLine] = Field(default_factory=list, description="Ordered snapshot lines.")
    posted_count: int = Field(default=0, ge=0, description="Snapshotted POSTED lines.")
    voided_count: int = Field(default=0, ge=0, description="Snapshotted VOIDED lines.")
    total_posted_amount: float = Field(default=0.0, description="POSTED purchases minus POSTED refunds.")
    total_purchases: float = Field(default=0.0, description="POSTED purchase total.")
    total_refunds: float = Field(default=0.0, description="POSTED refund total.")
    excluded_same_day: List[ExcludedLine] = Field(
        default_factory=list, description="Same-day lines at other merchants."
    )


class TransactionEvent(BaseModel):
    """Append-only audit trail row for one transaction or one read."""

    event_id: str = Field(description="Minted event identifier, e.g. EVT-00001.")
    subject_reference: str = Field(description="Transaction or read the event belongs to.")
    subject_type: Literal["TRANSACTION", "READ"] = Field(description="TRANSACTION or READ.")
    event_type: Literal["RECORDED", "CORRECTED", "VOIDED", "REINSTATED", "READ-ISSUED"] = Field(
        description="What happened."
    )
    version_number: Optional[int] = Field(default=None, description="Version created; null for READ-ISSUED.")
    occurred_at: str = Field(description="Instant the event occurred.")
    local_date: str = Field(description="America/New_York date of occurred_at.")
    reason_code: Optional[str] = Field(default=None, description="Catalog reason, if any.")
    changed_fields: List[str] = Field(default_factory=list, description="Field names changed.")
    summary: str = Field(description="One-line human summary.")


def _opening_cards() -> Dict[str, EmployeeCard]:
    card = EmployeeCard(
        card_reference="CRD-2481-01",
        employee_number="2481",
        cardholder_display_name="Elena Marsh",
        plan_code="FSA-HLTH",
        card_program_code="FSA-HLTH-CARD",
        pan_last_four="7731",
        card_status="ACTIVE",
        issued_date="2026-01-01",
        closed_date=None,
    )
    return {card.card_reference: card}


def _opening_transactions() -> Dict[str, CardTransaction]:
    txn = CardTransaction(
        transaction_reference="TXN-0001",
        card_reference="CRD-2481-01",
        employee_number="2481",
        processor_transaction_id="PROC-2026-06-29-001",
        merchant_name="Riverbend Urgent Care",
        merchant_city="Ithaca",
        merchant_state="NY",
        merchant_category_code="8011",
        transaction_date="2026-06-29",
        posted_date="2026-06-29",
        amount_usd=148.0,
        transaction_type="PURCHASE",
        status="POSTED",
        current_version=1,
        void_reason_code=None,
        void_note=None,
        voided_at=None,
        recorded_at=OPENING_TIME,
        recorded_by=OPERATOR,
    )
    return {txn.transaction_reference: txn}


def _opening_versions() -> Dict[str, CardTransactionVersion]:
    txn = _opening_transactions()["TXN-0001"]
    version = CardTransactionVersion(
        version_key="TXN-0001:1",
        transaction_reference=txn.transaction_reference,
        version_number=1,
        supersedes_version=None,
        card_reference=txn.card_reference,
        employee_number=txn.employee_number,
        processor_transaction_id=txn.processor_transaction_id,
        merchant_name=txn.merchant_name,
        merchant_city=txn.merchant_city,
        merchant_state=txn.merchant_state,
        merchant_category_code=txn.merchant_category_code,
        transaction_date=txn.transaction_date,
        posted_date=txn.posted_date,
        amount_usd=txn.amount_usd,
        transaction_type=txn.transaction_type,
        status=txn.status,
        void_reason_code=None,
        void_note=None,
        voided_at=None,
        change_reason_code=None,
        change_note=None,
        recorded_at=OPENING_TIME,
        recorded_by=OPERATOR,
    )
    return {version.version_key: version}


def _opening_events() -> Dict[str, TransactionEvent]:
    event = TransactionEvent(
        event_id="EVT-00001",
        subject_reference="TXN-0001",
        subject_type="TRANSACTION",
        event_type="RECORDED",
        version_number=1,
        occurred_at=OPENING_TIME,
        local_date="2026-07-20",
        reason_code=None,
        changed_fields=[],
        summary="Posted purchase recorded at version 1.",
    )
    return {event.event_id: event}


class CardLedgerState(BaseModel):
    """Complete register state."""

    current_time: str = Field(default=OPENING_TIME, description="Operator's current instant, ISO-8601.")
    cards: Dict[str, EmployeeCard] = Field(default_factory=_opening_cards, description="Employee cards by reference.")
    transactions: Dict[str, CardTransaction] = Field(
        default_factory=_opening_transactions, description="Transactions by reference."
    )
    card_versions: Dict[str, CardTransactionVersion] = Field(
        default_factory=_opening_versions, description="Version snapshots by version_key."
    )
    reads: Dict[str, CardTransactionRead] = Field(default_factory=dict, description="Minted reads by reference.")
    events: Dict[str, TransactionEvent] = Field(default_factory=_opening_events, description="Events by id.")


AUTHORING_POLICY = {
    "seed": ["/cards", "/transactions", "/card_versions", "/events"],
    "advance": [],
    "protected": ["/current_time", "/reads"],
    "collections": {
        "/cards": {"key": "card_reference"},
        "/transactions": {"key": "transaction_reference"},
        "/card_versions": {"key": "version_key"},
        "/events": {"key": "event_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the register."""
    _ = mode
    cards = after.get("cards") or {}
    txns = after.get("transactions") or {}
    versions = after.get("card_versions") or {}
    events = after.get("events") or {}
    reads = after.get("reads") or {}

    for event_id, row in (before.get("events") or {}).items():
        if events.get(event_id) != row:
            raise ValueError(
                f"event {event_id} is append-only; keep the recorded event unchanged and append a new event instead"
            )
    for read_reference, row in (before.get("reads") or {}).items():
        if reads.get(read_reference) != row:
            raise ValueError(
                f"card transaction read {read_reference} is immutable evidence; mint a new read with a new "
                f"read_reference instead of editing it"
            )

    active_cards: Dict[tuple, str] = {}
    for reference, card in cards.items():
        if reference != card.get("card_reference"):
            raise ValueError(
                f"card row {reference} field card_reference is {card.get('card_reference')!r}; a card row must be "
                f"stored under its own card_reference"
            )
        expected_plan = PROGRAM_PLAN.get(card.get("card_program_code"))
        if expected_plan != card.get("plan_code"):
            raise ValueError(
                f"card {reference} field card_program_code: {card.get('card_program_code')!r} pairs with plan "
                f"{expected_plan!r}, not plan_code {card.get('plan_code')!r}"
            )
        if card.get("card_status") == "ACTIVE":
            key = (card.get("employee_number"), card.get("plan_code"))
            if key in active_cards:
                raise ValueError(
                    f"card {reference} field card_status: employee {key[0]} already holds ACTIVE card "
                    f"{active_cards[key]} on plan {key[1]}; close that card before adding another"
                )
            active_cards[key] = reference

    processor_ids: Dict[str, str] = {}
    for reference, txn in txns.items():
        if reference != txn.get("transaction_reference"):
            raise ValueError(
                f"transaction row {reference} field transaction_reference is "
                f"{txn.get('transaction_reference')!r}; store the row under its own transaction_reference"
            )
        card = cards.get(txn.get("card_reference"))
        if card is None:
            raise ValueError(
                f"transaction {reference} field card_reference: {txn.get('card_reference')!r} does not exist; "
                f"register that card first"
            )
        if txn.get("employee_number") != card.get("employee_number"):
            raise ValueError(
                f"transaction {reference} field employee_number: {txn.get('employee_number')!r} does not match "
                f"card {card.get('card_reference')} employee {card.get('employee_number')!r}"
            )
        processor_id = txn.get("processor_transaction_id")
        if processor_id in processor_ids:
            raise ValueError(
                f"transaction {reference} field processor_transaction_id: {processor_id!r} is already used by "
                f"{processor_ids[processor_id]}; processor ids are unique"
            )
        processor_ids[processor_id] = reference
        if str(txn.get("posted_date")) < str(txn.get("transaction_date")):
            raise ValueError(
                f"transaction {reference} field posted_date: {txn.get('posted_date')!r} is before "
                f"transaction_date {txn.get('transaction_date')!r}"
            )
        current = txn.get("current_version")
        if not isinstance(current, int) or current < 1:
            raise ValueError(
                f"transaction {reference} field current_version: {current!r} must be an integer of 1 or more"
            )
        snapshot = versions.get(f"{reference}:{current}")
        if snapshot is None:
            raise ValueError(
                f"transaction {reference} field current_version: version {current} has no card_versions row "
                f"{reference}:{current}; add the matching version snapshot"
            )
        for field in EFFECTIVE_FIELDS + ("status", "void_reason_code", "voided_at"):
            if snapshot.get(field) != txn.get(field):
                raise ValueError(
                    f"transaction {reference} field {field}: {txn.get(field)!r} differs from its current version "
                    f"{current} value {snapshot.get(field)!r}; mint a new version instead"
                )
        if txn.get("status") == "VOIDED" and txn.get("void_reason_code") not in VOID_REASONS:
            raise ValueError(
                f"transaction {reference} field void_reason_code: {txn.get('void_reason_code')!r} must be one of "
                f"{list(VOID_REASONS)} while status is VOIDED"
            )


class CardLedger:
    """Harlow Foods' benefits-card transaction register."""

    def __init__(self, config: dict):
        self.config = CardLedgerState(**config)

    # ------------------------------------------------------------------ helpers
    def _today(self) -> str:
        return _local_date(self.config.current_time)

    def _next_card_reference(self, employee_number: str) -> str:
        highest = 0
        pattern = re.compile(rf"^CRD-{re.escape(employee_number)}-(\d+)$")
        for key in self.config.cards:
            match = pattern.match(key)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while f"CRD-{employee_number}-{candidate:02d}" in self.config.cards:
            candidate += 1
        return f"CRD-{employee_number}-{candidate:02d}"

    def _next_transaction_reference(self) -> str:
        highest = 0
        for key in self.config.transactions:
            match = re.match(r"^TXN-(\d+)$", key)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while f"TXN-{candidate:04d}" in self.config.transactions:
            candidate += 1
        return f"TXN-{candidate:04d}"

    def _next_read_reference(self) -> str:
        highest = 0
        for key in self.config.reads:
            match = re.match(r"^CRD-READ-(\d+)$", key)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while f"CRD-READ-{candidate:04d}" in self.config.reads:
            candidate += 1
        return f"CRD-READ-{candidate:04d}"

    def _next_event_reference(self) -> str:
        highest = 0
        for key in self.config.events:
            match = re.match(r"^EVT-(\d+)$", key)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while f"EVT-{candidate:05d}" in self.config.events:
            candidate += 1
        return f"EVT-{candidate:05d}"

    def _card_public(self, card: EmployeeCard) -> dict:
        return {
            "card_reference": card.card_reference,
            "employee_number": card.employee_number,
            "cardholder_display_name": card.cardholder_display_name,
            "plan_code": card.plan_code,
            "card_program_code": card.card_program_code,
            "pan_last_four": card.pan_last_four,
            "card_status": card.card_status,
            "issued_date": card.issued_date,
            "closed_date": card.closed_date,
        }

    def _txn_public(self, txn: CardTransaction) -> dict:
        return {
            "transaction_reference": txn.transaction_reference,
            "current_version": txn.current_version,
            "card_reference": txn.card_reference,
            "employee_number": txn.employee_number,
            "processor_transaction_id": txn.processor_transaction_id,
            "merchant_name": txn.merchant_name,
            "merchant_city": txn.merchant_city,
            "merchant_state": txn.merchant_state,
            "merchant_category_code": txn.merchant_category_code,
            "transaction_date": txn.transaction_date,
            "posted_date": txn.posted_date,
            "amount_usd": _money(txn.amount_usd),
            "currency": "USD",
            "transaction_type": txn.transaction_type,
            "status": txn.status,
            "void_reason_code": txn.void_reason_code,
            "void_note": txn.void_note,
            "voided_at": txn.voided_at,
            "recorded_at": txn.recorded_at,
            "recorded_by": txn.recorded_by,
        }

    def _txn_line(self, txn: CardTransaction) -> dict:
        return {
            "transaction_reference": txn.transaction_reference,
            "current_version": txn.current_version,
            "merchant_name": txn.merchant_name,
            "transaction_date": txn.transaction_date,
            "posted_date": txn.posted_date,
            "amount_usd": _money(txn.amount_usd),
            "transaction_type": txn.transaction_type,
            "status": txn.status,
        }

    def _find_card(
        self,
        card_reference: Optional[str],
        employee_number: Optional[str],
        plan_code: Optional[str],
    ) -> EmployeeCard:
        if plan_code is not None:
            _enum(plan_code, PLAN_CODES, "plan_code", "UNKNOWN-PLAN")
        if card_reference is not None:
            card = self.config.cards.get(card_reference) if isinstance(card_reference, str) else None
            if card is None:
                raise _Refusal(
                    "UNKNOWN-CARD",
                    f"No card exists with reference {card_reference!r}.",
                    "card_reference",
                )
            if employee_number is not None and (
                not isinstance(employee_number, str) or card.employee_number != employee_number
            ):
                raise _Refusal(
                    "CARD-EMPLOYEE-MISMATCH",
                    f"Card {card.card_reference} belongs to employee {card.employee_number}, not "
                    f"{employee_number!r}; omit employee_number or name the cardholder's own employee "
                    "number.",
                    "employee_number",
                )
            return card
        if employee_number is None:
            raise _Refusal(
                "MISSING-IDENTIFIER",
                "Supply card_reference, or employee_number with plan_code when the employee holds several cards.",
                "card_reference",
            )
        if not isinstance(employee_number, str):
            raise _Refusal("UNKNOWN-EMPLOYEE", "employee_number must be a string such as \"2481\".", "employee_number")
        matches = [c for c in self.config.cards.values() if c.employee_number == employee_number]
        if plan_code is not None:
            matches = [c for c in matches if c.plan_code == plan_code]
        if not matches:
            suffix = f" on plan {plan_code}" if plan_code is not None else ""
            raise _Refusal(
                "UNKNOWN-EMPLOYEE",
                f"No benefits card is registered for employee {employee_number}{suffix}.",
                "employee_number",
            )
        if len(matches) > 1:
            raise _Refusal(
                "AMBIGUOUS-CARD",
                f"Employee {employee_number} holds {len(matches)} cards; supply plan_code to choose one.",
                "plan_code",
            )
        return matches[0]

    def _append_event(
        self,
        subject_reference: str,
        subject_type: str,
        event_type: str,
        version_number: Optional[int],
        reason_code: Optional[str],
        changed_fields: List[str],
        summary: str,
    ) -> TransactionEvent:
        event = TransactionEvent(
            event_id=self._next_event_reference(),
            subject_reference=subject_reference,
            subject_type=subject_type,
            event_type=event_type,
            version_number=version_number,
            occurred_at=self.config.current_time,
            local_date=self._today(),
            reason_code=reason_code,
            changed_fields=list(changed_fields),
            summary=summary,
        )
        self.config.events[event.event_id] = event
        return event

    def _snapshot(
        self,
        txn: CardTransaction,
        version_number: int,
        supersedes_version: Optional[int],
        change_reason_code: Optional[str],
        change_note: Optional[str],
    ) -> CardTransactionVersion:
        return CardTransactionVersion(
            version_key=f"{txn.transaction_reference}:{version_number}",
            transaction_reference=txn.transaction_reference,
            version_number=version_number,
            supersedes_version=supersedes_version,
            card_reference=txn.card_reference,
            employee_number=txn.employee_number,
            processor_transaction_id=txn.processor_transaction_id,
            merchant_name=txn.merchant_name,
            merchant_city=txn.merchant_city,
            merchant_state=txn.merchant_state,
            merchant_category_code=txn.merchant_category_code,
            transaction_date=txn.transaction_date,
            posted_date=txn.posted_date,
            amount_usd=txn.amount_usd,
            transaction_type=txn.transaction_type,
            status=txn.status,
            void_reason_code=txn.void_reason_code,
            void_note=txn.void_note,
            voided_at=txn.voided_at,
            change_reason_code=change_reason_code,
            change_note=change_note,
            recorded_at=self.config.current_time,
            recorded_by=OPERATOR,
        )

    def _matches(
        self,
        txn: CardTransaction,
        employee_number: str,
        service_date: str,
        provider_name: Optional[str],
    ) -> bool:
        if txn.employee_number != employee_number:
            return False
        if service_date not in (txn.transaction_date, txn.posted_date):
            return False
        if provider_name is None:
            return True
        return txn.merchant_name.strip().lower() == provider_name.strip().lower()

    def _staleness(self, read: CardTransactionRead) -> tuple:
        found = set()
        included = {line.transaction_reference: line for line in read.transactions}
        excluded = {line.transaction_reference: line for line in read.excluded_same_day}
        for reference, line in included.items():
            txn = self.config.transactions.get(reference)
            if txn is None:
                found.add("corrected_version")
                continue
            if txn.current_version != line.version_number:
                if line.status == "POSTED" and txn.status == "VOIDED":
                    found.add("voided")
                elif line.status == "VOIDED" and txn.status == "POSTED":
                    found.add("reinstated")
                else:
                    found.add("corrected_version")
        for reference, line in excluded.items():
            txn = self.config.transactions.get(reference)
            if txn is None:
                found.add("corrected_version")
                continue
            if txn.current_version != line.version_number:
                if line.status == "POSTED" and txn.status == "VOIDED":
                    found.add("voided")
                elif line.status == "VOIDED" and txn.status == "POSTED":
                    found.add("reinstated")
                else:
                    found.add("corrected_version")
                continue
            now = (txn.merchant_name, _money(txn.amount_usd), txn.transaction_type, txn.status)
            then = (line.merchant_name, _money(line.amount_usd), line.transaction_type, line.status)
            if now != then:
                found.add("corrected_version")
        for reference, txn in self.config.transactions.items():
            if reference in included or reference in excluded:
                continue
            if self._matches(txn, read.employee_number, read.service_date, read.provider_name):
                found.add("newly_posted")
        order = ("corrected_version", "voided", "reinstated", "newly_posted")
        reasons = [reason for reason in order if reason in found]
        return ("STALE" if reasons else "CURRENT"), reasons

    def _read_public(self, read: CardTransactionRead) -> dict:
        standing, reasons = self._staleness(read)
        return {
            "read_reference": read.read_reference,
            "employee_number": read.employee_number,
            "provider_name": read.provider_name,
            "service_date": read.service_date,
            "read_at": read.read_at,
            "read_local_date": read.read_local_date,
            "transactions": [line.model_dump() for line in read.transactions],
            "posted_count": read.posted_count,
            "voided_count": read.voided_count,
            "total_posted_amount": _money(read.total_posted_amount),
            "total_purchases": _money(read.total_purchases),
            "total_refunds": _money(read.total_refunds),
            "excluded_same_day": [line.model_dump() for line in read.excluded_same_day],
            "standing": standing,
            "staleness_reasons": reasons,
        }

    # -------------------------------------------------------------------- tools
    @tool
    def get_reference_data(self) -> dict:
        """Return the register's closed catalogs, currency, time zone and current instant.

        Read-only. Call before intake or a correction so no status, type, program, MCC,
        reason code or date rule has to be guessed.

        Returns:
            dict: catalog lists (`transaction_status`, `transaction_type`, `card_status`,
            `card_program_code` with paired `plan_code`, `change_reason_code`,
            `void_reason_code`, `reinstate_reason_code`, `merchant_category_code`,
            `read_exclusion_reason`) plus `currency`, `time_zone`, `current_time` and
            `current_local_date`.
        """
        try:
            return {
                "currency": "USD",
                "time_zone": "America/New_York",
                "current_time": self.config.current_time,
                "current_local_date": self._today(),
                "transaction_status": list(TXN_STATUSES),
                "transaction_type": list(TXN_TYPES),
                "card_status": list(CARD_STATUSES),
                "card_program_code": [
                    {"code": code, "plan_code": PROGRAM_PLAN[code], "label": PROGRAM_LABELS[code]}
                    for code in PROGRAM_PLAN
                ],
                "change_reason_code": list(CHANGE_REASONS),
                "void_reason_code": list(VOID_REASONS),
                "reinstate_reason_code": list(REINSTATE_REASONS),
                "merchant_category_code": [
                    {"code": code, "label": label} for code, label in MCC_LABELS.items()
                ],
                "read_exclusion_reason": list(READ_EXCLUSION_REASONS),
            }
        except _Refusal as refusal:
            return refusal.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return _err("INTERNAL-ERROR", f"The register could not serve reference data: {exc}")

    @tool
    def register_employee_card(
        self,
        employee_number: str,
        plan_code: Literal["MED-CHOICE", "FSA-HLTH", "FSA-DEP"],
        card_program_code: Literal["FSA-HLTH-CARD", "HRA-CARD", "FSA-DEP-CARD"],
        pan_last_four: str,
        issued_date: str,
        cardholder_display_name: Optional[str] = None,
    ) -> dict:
        """Mint an ACTIVE benefits-card account that settlement lines can be posted against.

        Refuses a non-digit employee number, a program code that does not pair with the plan,
        a last-four that is not exactly four digits, an issue date after the current local
        date, or a second ACTIVE card for the same employee and plan.

        Args:
            employee_number: Shared cross-desk employee key, digits only, e.g. "2481".
            plan_code: Plan the card draws on: MED-CHOICE, FSA-HLTH or FSA-DEP.
            card_program_code: FSA-HLTH-CARD with FSA-HLTH, HRA-CARD with MED-CHOICE,
                FSA-DEP-CARD with FSA-DEP.
            pan_last_four: Last four digits of the card number, exactly four characters.
            issued_date: America/New_York calendar date the card was issued (YYYY-MM-DD).
            cardholder_display_name: Optional display label; not authoritative identity.

        Returns:
            dict: the card record with `card_reference`, `employee_number`, `plan_code`,
            `card_program_code`, `pan_last_four`, `card_status` ACTIVE, `issued_date` and
            `closed_date` null. Use `card_reference` for transaction intake.
        """
        try:
            if not isinstance(employee_number, str) or not re.fullmatch(r"\d+", employee_number):
                raise _Refusal(
                    "INVALID-EMPLOYEE-NUMBER",
                    "employee_number must be digits only, e.g. \"2481\".",
                    "employee_number",
                )
            _enum(plan_code, PLAN_CODES, "plan_code", "UNKNOWN-PLAN")
            _enum(card_program_code, tuple(PROGRAM_PLAN), "card_program_code", "UNKNOWN-CARD-PROGRAM")
            if PROGRAM_PLAN[card_program_code] != plan_code:
                raise _Refusal(
                    "PROGRAM-PLAN-MISMATCH",
                    f"{card_program_code} pairs with plan {PROGRAM_PLAN[card_program_code]}, not {plan_code}.",
                    "card_program_code",
                )
            if not isinstance(pan_last_four, str) or not re.fullmatch(r"\d{4}", pan_last_four):
                raise _Refusal(
                    "INVALID-PAN",
                    "pan_last_four must be exactly four digits; never supply a full card number.",
                    "pan_last_four",
                )
            _strict_date(issued_date, "issued_date")
            if issued_date > self._today():
                raise _Refusal(
                    "FUTURE-DATE",
                    f"issued_date {issued_date} is after the current local date {self._today()}.",
                    "issued_date",
                )
            if cardholder_display_name is not None:
                _text(cardholder_display_name, "cardholder_display_name", "INVALID-TEXT")
            for card in self.config.cards.values():
                if (
                    card.employee_number == employee_number
                    and card.plan_code == plan_code
                    and card.card_status == "ACTIVE"
                ):
                    raise _Refusal(
                        "DUPLICATE-ACTIVE-CARD",
                        f"An ACTIVE card already exists for employee {employee_number} on plan {plan_code}: "
                        f"{card.card_reference}.",
                        "plan_code",
                    )
            card = EmployeeCard(
                card_reference=self._next_card_reference(employee_number),
                employee_number=employee_number,
                cardholder_display_name=cardholder_display_name,
                plan_code=plan_code,
                card_program_code=card_program_code,
                pan_last_four=pan_last_four,
                card_status="ACTIVE",
                issued_date=issued_date,
                closed_date=None,
            )
            self.config.cards[card.card_reference] = card
            return self._card_public(card)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_employee_card(
        self,
        card_reference: Optional[str] = None,
        employee_number: Optional[str] = None,
        plan_code: Optional[Literal["MED-CHOICE", "FSA-HLTH", "FSA-DEP"]] = None,
    ) -> dict:
        """Return one benefits card with its current transaction lines.

        Resolves by `card_reference`, or by `employee_number` optionally narrowed by
        `plan_code`. Refuses a missing identifier, an unknown card or employee, an ambiguous
        employee lookup, and a supplied `employee_number` that disagrees with the named card.
        Read-only.

        Args:
            card_reference: Card identifier from register_employee_card, list_employee_cards
                or a transaction record.
            employee_number: Shared employee key used when card_reference is omitted.
            plan_code: MED-CHOICE, FSA-HLTH or FSA-DEP; narrows an employee lookup.

        Returns:
            dict: the card record plus `transactions`, each at its current version with
            `transaction_reference`, merchant, dates, `amount_usd`, `transaction_type` and
            `status`, ordered by posted date then reference.
        """
        try:
            card = self._find_card(card_reference, employee_number, plan_code)
            rows = [t for t in self.config.transactions.values() if t.card_reference == card.card_reference]
            rows.sort(key=lambda t: (t.posted_date, t.transaction_reference))
            payload = self._card_public(card)
            payload["transactions"] = [self._txn_line(t) for t in rows]
            return payload
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_employee_cards(
        self,
        employee_number: Optional[str] = None,
        plan_code: Optional[Literal["MED-CHOICE", "FSA-HLTH", "FSA-DEP"]] = None,
        card_status: Optional[Literal["ACTIVE", "SUSPENDED", "CLOSED"]] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """List benefits cards, newest identity first by employee number then plan, with paging.

        Filters combine with AND; a filter value that matches nothing returns an empty page
        rather than a refusal. Read-only.

        Args:
            employee_number: Restrict to one employee's cards.
            plan_code: Restrict to MED-CHOICE, FSA-HLTH or FSA-DEP cards.
            card_status: Restrict to ACTIVE, SUSPENDED or CLOSED cards.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 20.

        Returns:
            dict: `page`, `page_size`, `total_count`, `has_more` and `cards`, each with
            `card_reference`, `employee_number`, `plan_code`, `card_program_code`,
            `pan_last_four`, `card_status`, `issued_date` and `transaction_count`.
        """
        try:
            current_page = 1 if page is None else page
            size = 20 if page_size is None else page_size
            if isinstance(current_page, bool) or not isinstance(current_page, int) or current_page < 1:
                raise _Refusal("INVALID-PAGE", "page must be an integer of 1 or more.", "page")
            if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= 100:
                raise _Refusal("INVALID-PAGE-SIZE", "page_size must be between 1 and 100.", "page_size")
            if plan_code is not None:
                _enum(plan_code, PLAN_CODES, "plan_code", "INVALID-FILTER")
            if card_status is not None:
                _enum(card_status, CARD_STATUSES, "card_status", "INVALID-FILTER")
            rows = list(self.config.cards.values())
            if employee_number is not None:
                rows = [c for c in rows if c.employee_number == employee_number]
            if plan_code is not None:
                rows = [c for c in rows if c.plan_code == plan_code]
            if card_status is not None:
                rows = [c for c in rows if c.card_status == card_status]
            rows.sort(key=lambda c: (c.employee_number, c.plan_code, c.card_reference))
            total = len(rows)
            start = (current_page - 1) * size
            window = rows[start : start + size]
            counts: Dict[str, int] = {}
            for txn in self.config.transactions.values():
                counts[txn.card_reference] = counts.get(txn.card_reference, 0) + 1
            cards = []
            for card in window:
                item = self._card_public(card)
                item["transaction_count"] = counts.get(card.card_reference, 0)
                cards.append(item)
            return {
                "page": current_page,
                "page_size": size,
                "total_count": total,
                "has_more": start + size < total,
                "cards": cards,
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def record_card_transaction(
        self,
        processor_transaction_id: str,
        merchant_name: str,
        merchant_city: str,
        merchant_state: str,
        merchant_category_code: str,
        transaction_date: str,
        posted_date: str,
        amount_usd: float,
        transaction_type: Literal["PURCHASE", "REFUND"],
        card_reference: Optional[str] = None,
        employee_number: Optional[str] = None,
        plan_code: Optional[Literal["MED-CHOICE", "FSA-HLTH", "FSA-DEP"]] = None,
        currency: Optional[str] = None,
    ) -> dict:
        """Intake one settled processor line as posted card evidence at version 1.

        The card is resolved from `card_reference` or from `employee_number` plus
        `plan_code`; when both `card_reference` and `employee_number` are supplied they must
        name the same employee. Refuses a non-ACTIVE card, a processor line already in the register, a
        non-positive or over-precise amount, a non-USD currency, an unknown MCC, a settlement
        date before the transaction date, or any date after the current local date.

        Args:
            processor_transaction_id: Settlement-file line id; unique across the register.
            merchant_name: Merchant name as posted, e.g. "Riverbend Urgent Care".
            merchant_city: Merchant city, e.g. "Ithaca".
            merchant_state: Two-letter merchant state, e.g. "NY".
            merchant_category_code: MCC from get_reference_data: 8011, 8021, 8042, 8062,
                8071, 8099 or 5912.
            transaction_date: America/New_York date the charge occurred (YYYY-MM-DD).
            posted_date: America/New_York settlement date, on or after transaction_date.
            amount_usd: Positive USD magnitude to the cent, e.g. 148.00.
            transaction_type: PURCHASE for a charge, REFUND for a separate merchant credit.
            card_reference: Card the line posted to; alternative to employee_number.
            employee_number: Cardholder's shared employee key, e.g. "2481".
            plan_code: MED-CHOICE, FSA-HLTH or FSA-DEP; selects the employee's card.
            currency: Settlement currency; only "USD" is accepted; defaults to USD.

        Returns:
            dict: the transaction at version 1 with `transaction_reference`,
            `current_version`, card and employee keys, merchant and date fields,
            `amount_usd`, `transaction_type`, `status` POSTED and `recorded_at`.
        """
        try:
            if currency is not None:
                if not isinstance(currency, str) or currency.upper() != "USD":
                    raise _Refusal(
                        "UNSUPPORTED-CURRENCY",
                        f"currency {currency!r} is not supported; this register records USD only.",
                        "currency",
                    )
            card = self._find_card(card_reference, employee_number, plan_code)
            if card.card_status != "ACTIVE":
                raise _Refusal(
                    "CARD-NOT-ACTIVE",
                    f"Card {card.card_reference} is {card.card_status}; only ACTIVE cards accept new charges.",
                    "card_reference",
                )
            _text(processor_transaction_id, "processor_transaction_id", "INVALID-PROCESSOR-ID", non_empty=True)
            for existing in self.config.transactions.values():
                if existing.processor_transaction_id == processor_transaction_id:
                    raise _Refusal(
                        "DUPLICATE-PROCESSOR-ID",
                        f"Processor line {processor_transaction_id} is already recorded as "
                        f"{existing.transaction_reference}.",
                        "processor_transaction_id",
                    )
            _text(merchant_name, "merchant_name", "INVALID-TEXT")
            _text(merchant_city, "merchant_city", "INVALID-TEXT")
            if not isinstance(merchant_state, str) or not re.fullmatch(r"[A-Za-z]{2}", merchant_state):
                raise _Refusal(
                    "INVALID-MERCHANT-STATE",
                    "merchant_state must be a two-letter state code such as \"NY\".",
                    "merchant_state",
                )
            if not isinstance(merchant_category_code, str) or merchant_category_code not in MCC_LABELS:
                raise _Refusal(
                    "UNKNOWN-MCC",
                    f"merchant_category_code {merchant_category_code!r} is not in the register's MCC catalog.",
                    "merchant_category_code",
                )
            _strict_date(transaction_date, "transaction_date")
            _strict_date(posted_date, "posted_date")
            _enum(transaction_type, TXN_TYPES, "transaction_type", "INVALID-TYPE")
            amount = _amount(amount_usd)
            today = self._today()
            if transaction_date > today:
                raise _Refusal(
                    "FUTURE-DATE",
                    f"transaction_date {transaction_date} is after the current local date {today}.",
                    "transaction_date",
                )
            if posted_date > today:
                raise _Refusal(
                    "FUTURE-DATE",
                    f"posted_date {posted_date} is after the current local date {today}.",
                    "posted_date",
                )
            if posted_date < transaction_date:
                raise _Refusal(
                    "POSTED-BEFORE-TRANSACTION",
                    f"posted_date {posted_date} is before transaction_date {transaction_date}.",
                    "posted_date",
                )
            txn = CardTransaction(
                transaction_reference=self._next_transaction_reference(),
                card_reference=card.card_reference,
                employee_number=card.employee_number,
                processor_transaction_id=processor_transaction_id,
                merchant_name=merchant_name,
                merchant_city=merchant_city,
                merchant_state=merchant_state.upper(),
                merchant_category_code=merchant_category_code,
                transaction_date=transaction_date,
                posted_date=posted_date,
                amount_usd=amount,
                transaction_type=transaction_type,
                status="POSTED",
                current_version=1,
                void_reason_code=None,
                void_note=None,
                voided_at=None,
                recorded_at=self.config.current_time,
                recorded_by=OPERATOR,
            )
            version = self._snapshot(txn, 1, None, None, None)
            self.config.transactions[txn.transaction_reference] = txn
            self.config.card_versions[version.version_key] = version
            self._append_event(
                txn.transaction_reference,
                "TRANSACTION",
                "RECORDED",
                1,
                None,
                [],
                f"Posted {txn.transaction_type.lower()} recorded at version 1.",
            )
            return self._txn_public(txn)
        except _Refusal as refusal:
            return refusal.payload()

    def _resolve_transaction(self, transaction_reference: str) -> CardTransaction:
        if not isinstance(transaction_reference, str):
            raise _Refusal(
                "UNKNOWN-TRANSACTION",
                f"No transaction exists with reference {transaction_reference!r}.",
                "transaction_reference",
            )
        txn = self.config.transactions.get(transaction_reference)
        if txn is None:
            raise _Refusal(
                "UNKNOWN-TRANSACTION",
                f"No transaction exists with reference {transaction_reference!r}.",
                "transaction_reference",
            )
        return txn

    @tool
    def correct_card_transaction(
        self,
        transaction_reference: str,
        change_reason_code: Literal[
            "WRONG-EMPLOYEE-CARD",
            "WRONG-MERCHANT",
            "WRONG-SERVICE-DATE",
            "WRONG-POSTED-DATE",
            "WRONG-AMOUNT",
            "WRONG-TYPE",
            "PROCESSOR-FILE-ERROR",
        ],
        change_note: str,
        card_reference: Optional[str] = None,
        merchant_name: Optional[str] = None,
        merchant_city: Optional[str] = None,
        merchant_state: Optional[str] = None,
        merchant_category_code: Optional[str] = None,
        transaction_date: Optional[str] = None,
        posted_date: Optional[str] = None,
        amount_usd: Optional[float] = None,
        transaction_type: Optional[Literal["PURCHASE", "REFUND"]] = None,
    ) -> dict:
        """Repair a posted line by minting the next numbered version, keeping the original auditable.

        Supply at least one corrected field. Moving `card_reference` also moves the line's
        `employee_number`, so the old employee's later reads drop it and the new employee's
        reads include it. Every pinned read built on the earlier version becomes STALE.

        Args:
            transaction_reference: Transaction to correct, e.g. "TXN-0001".
            change_reason_code: Catalog reason: WRONG-EMPLOYEE-CARD, WRONG-MERCHANT,
                WRONG-SERVICE-DATE, WRONG-POSTED-DATE, WRONG-AMOUNT, WRONG-TYPE or
                PROCESSOR-FILE-ERROR.
            change_note: Required explanation of what was wrong and what is correct.
            card_reference: Replacement ACTIVE card when the line was misposted.
            merchant_name: Corrected merchant name.
            merchant_city: Corrected merchant city.
            merchant_state: Corrected two-letter merchant state.
            merchant_category_code: Corrected MCC from get_reference_data.
            transaction_date: Corrected merchant-side date (YYYY-MM-DD).
            posted_date: Corrected settlement date (YYYY-MM-DD), on or after transaction_date.
            amount_usd: Corrected positive USD amount to the cent.
            transaction_type: Corrected PURCHASE or REFUND.

        Returns:
            dict: the transaction at its new `current_version` with `supersedes_version`, the
            effective fields, `change_reason_code`, `change_note`, `status` and `recorded_at`.
        """
        try:
            txn = self._resolve_transaction(transaction_reference)
            if txn.status == "VOIDED":
                raise _Refusal(
                    "LINE-VOIDED",
                    f"Transaction {txn.transaction_reference} is VOIDED; use "
                    "reinstate_card_transaction before correcting it.",
                    "transaction_reference",
                )
            _enum(change_reason_code, CHANGE_REASONS, "change_reason_code", "INVALID-CHANGE-REASON")
            _text(change_note, "change_note", "INVALID-TEXT", non_empty=True)

            target_card = txn.card_reference
            if card_reference is not None:
                replacement = self._find_card(card_reference, None, None)
                if replacement.card_status != "ACTIVE":
                    raise _Refusal(
                        "CARD-NOT-ACTIVE",
                        f"Card {replacement.card_reference} is {replacement.card_status}; only ACTIVE cards "
                        "carry posted lines.",
                        "card_reference",
                    )
                target_card = replacement.card_reference
            if merchant_name is not None:
                _text(merchant_name, "merchant_name", "INVALID-TEXT")
            if merchant_city is not None:
                _text(merchant_city, "merchant_city", "INVALID-TEXT")
            if merchant_state is not None and (
                not isinstance(merchant_state, str) or not re.fullmatch(r"[A-Za-z]{2}", merchant_state)
            ):
                raise _Refusal(
                    "INVALID-MERCHANT-STATE",
                    "merchant_state must be a two-letter state code such as \"NY\".",
                    "merchant_state",
                )
            if merchant_category_code is not None:
                if not isinstance(merchant_category_code, str) or merchant_category_code not in MCC_LABELS:
                    raise _Refusal(
                        "UNKNOWN-MCC",
                        f"merchant_category_code {merchant_category_code!r} is not in the register's MCC "
                        "catalog.",
                        "merchant_category_code",
                    )
            if transaction_date is not None:
                _strict_date(transaction_date, "transaction_date")
            if posted_date is not None:
                _strict_date(posted_date, "posted_date")
            if transaction_type is not None:
                _enum(transaction_type, TXN_TYPES, "transaction_type", "INVALID-TYPE")
            new_amount = None if amount_usd is None else _amount(amount_usd)

            effective_date = transaction_date if transaction_date is not None else txn.transaction_date
            effective_posted = posted_date if posted_date is not None else txn.posted_date
            today = self._today()
            if effective_date > today:
                raise _Refusal(
                    "FUTURE-DATE",
                    f"transaction_date {effective_date} is after the current local date {today}.",
                    "transaction_date",
                )
            if effective_posted > today:
                raise _Refusal(
                    "FUTURE-DATE",
                    f"posted_date {effective_posted} is after the current local date {today}.",
                    "posted_date",
                )
            if effective_posted < effective_date:
                raise _Refusal(
                    "POSTED-BEFORE-TRANSACTION",
                    f"posted_date {effective_posted} is before transaction_date {effective_date}.",
                    "posted_date",
                )

            candidate = txn.model_copy(deep=True)
            changed: List[str] = []
            if target_card != txn.card_reference:
                candidate.card_reference = target_card
                candidate.employee_number = self.config.cards[target_card].employee_number
                changed.append("card_reference")
                changed.append("employee_number")
            if merchant_name is not None and merchant_name != txn.merchant_name:
                candidate.merchant_name = merchant_name
                changed.append("merchant_name")
            if merchant_city is not None and merchant_city != txn.merchant_city:
                candidate.merchant_city = merchant_city
                changed.append("merchant_city")
            if merchant_state is not None and merchant_state.upper() != txn.merchant_state:
                candidate.merchant_state = merchant_state.upper()
                changed.append("merchant_state")
            if (
                merchant_category_code is not None
                and merchant_category_code != txn.merchant_category_code
            ):
                candidate.merchant_category_code = merchant_category_code
                changed.append("merchant_category_code")
            if transaction_date is not None and transaction_date != txn.transaction_date:
                candidate.transaction_date = transaction_date
                changed.append("transaction_date")
            if posted_date is not None and posted_date != txn.posted_date:
                candidate.posted_date = posted_date
                changed.append("posted_date")
            if new_amount is not None and _money(new_amount) != _money(txn.amount_usd):
                candidate.amount_usd = new_amount
                changed.append("amount_usd")
            if transaction_type is not None and transaction_type != txn.transaction_type:
                candidate.transaction_type = transaction_type
                changed.append("transaction_type")
            if not changed:
                raise _Refusal(
                    "NO-CHANGE",
                    "Supply at least one corrected value that differs from the current version of "
                    f"{txn.transaction_reference}.",
                    "transaction_reference",
                )

            new_version = txn.current_version + 1
            candidate.current_version = new_version
            version = self._snapshot(candidate, new_version, txn.current_version, change_reason_code, change_note)
            self.config.transactions[candidate.transaction_reference] = candidate
            self.config.card_versions[version.version_key] = version
            self._append_event(
                candidate.transaction_reference,
                "TRANSACTION",
                "CORRECTED",
                new_version,
                change_reason_code,
                changed,
                f"Version {new_version} corrected {', '.join(changed)} ({change_reason_code}).",
            )
            payload = self._txn_public(candidate)
            payload["supersedes_version"] = version.supersedes_version
            payload["change_reason_code"] = change_reason_code
            payload["change_note"] = change_note
            return payload
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def void_card_transaction(
        self,
        transaction_reference: str,
        void_reason_code: Literal[
            "DUPLICATE-POSTING",
            "MISPOSTED-EMPLOYEE",
            "CHARGE-REVERSED-BY-MERCHANT",
            "ENTERED-IN-ERROR",
            "CARDHOLDER-DISPUTE",
        ],
        void_note: str,
    ) -> dict:
        """Withdraw a posted line from the register's posted totals while keeping it readable.

        A register-level withdrawal, not a card-network void. The line and all its versions
        stay readable and appear in later reads with status VOIDED, excluded from posted
        totals; every pinned read that included it becomes STALE.

        Args:
            transaction_reference: Transaction to withdraw, e.g. "TXN-0002".
            void_reason_code: DUPLICATE-POSTING, MISPOSTED-EMPLOYEE,
                CHARGE-REVERSED-BY-MERCHANT, ENTERED-IN-ERROR or CARDHOLDER-DISPUTE.
            void_note: Required explanation of why the line is withdrawn.

        Returns:
            dict: the transaction at its new `current_version` with `status` VOIDED,
            `void_reason_code`, `void_note`, `voided_at` and the effective amount and dates.
        """
        try:
            txn = self._resolve_transaction(transaction_reference)
            if txn.status == "VOIDED":
                raise _Refusal(
                    "ALREADY-VOIDED",
                    f"Transaction {txn.transaction_reference} is already VOIDED.",
                    "transaction_reference",
                )
            _enum(void_reason_code, VOID_REASONS, "void_reason_code", "INVALID-VOID-REASON")
            _text(void_note, "void_note", "INVALID-TEXT", non_empty=True)
            candidate = txn.model_copy(deep=True)
            new_version = txn.current_version + 1
            candidate.status = "VOIDED"
            candidate.void_reason_code = void_reason_code
            candidate.void_note = void_note
            candidate.voided_at = self.config.current_time
            candidate.current_version = new_version
            version = self._snapshot(candidate, new_version, txn.current_version, void_reason_code, void_note)
            self.config.transactions[candidate.transaction_reference] = candidate
            self.config.card_versions[version.version_key] = version
            self._append_event(
                candidate.transaction_reference,
                "TRANSACTION",
                "VOIDED",
                new_version,
                void_reason_code,
                ["status", "void_reason_code", "void_note", "voided_at"],
                f"Line withdrawn from posted totals ({void_reason_code}).",
            )
            return self._txn_public(candidate)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def reinstate_card_transaction(
        self,
        transaction_reference: str,
        reinstate_reason_code: Literal[
            "VOID-ENTERED-IN-ERROR",
            "DISPUTE-RESOLVED-IN-FAVOR-OF-CHARGE",
        ],
        reason_note: str,
    ) -> dict:
        """Restore a mistakenly VOIDED line to POSTED with a catalog reason and a new version.

        Clears the void reason, note and instant, counts the charge in posted totals again, and
        makes every read that snapshotted the voided state STALE.

        Args:
            transaction_reference: VOIDED transaction to restore, e.g. "TXN-0002".
            reinstate_reason_code: VOID-ENTERED-IN-ERROR or
                DISPUTE-RESOLVED-IN-FAVOR-OF-CHARGE.
            reason_note: Required explanation of why the void is being reversed.

        Returns:
            dict: the transaction at its new `current_version` with `status` POSTED, null
            `void_reason_code`, `void_note` and `voided_at`, plus `reinstate_reason_code`,
            `reason_note` and `recorded_at`.
        """
        try:
            txn = self._resolve_transaction(transaction_reference)
            if txn.status != "VOIDED":
                raise _Refusal(
                    "NOT-VOIDED",
                    f"Transaction {txn.transaction_reference} is {txn.status} and cannot be reinstated.",
                    "transaction_reference",
                )
            _enum(reinstate_reason_code, REINSTATE_REASONS, "reinstate_reason_code", "INVALID-REINSTATE-REASON")
            _text(reason_note, "reason_note", "INVALID-TEXT", non_empty=True)
            candidate = txn.model_copy(deep=True)
            new_version = txn.current_version + 1
            candidate.status = "POSTED"
            candidate.void_reason_code = None
            candidate.void_note = None
            candidate.voided_at = None
            candidate.current_version = new_version
            version = self._snapshot(
                candidate, new_version, txn.current_version, reinstate_reason_code, reason_note
            )
            self.config.transactions[candidate.transaction_reference] = candidate
            self.config.card_versions[version.version_key] = version
            self._append_event(
                candidate.transaction_reference,
                "TRANSACTION",
                "REINSTATED",
                new_version,
                reinstate_reason_code,
                ["status", "void_reason_code", "void_note", "voided_at"],
                f"Void reversed; line counts in posted totals again ({reinstate_reason_code}).",
            )
            payload = self._txn_public(candidate)
            payload["reinstate_reason_code"] = reinstate_reason_code
            payload["reason_note"] = reason_note
            return payload
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def read_employee_card_transactions(
        self,
        employee_number: str,
        service_date: str,
        provider_name: Optional[str] = None,
    ) -> dict:
        """Mint the dated per-employee card read that a claim pins and a reviewer offsets.

        Selects the employee's lines whose transaction_date or posted_date equals
        `service_date`. With `provider_name`, only merchant-matching lines count toward
        `posted_count` and the totals, and same-day lines at other merchants are surfaced in
        `excluded_same_day` with the version and owner they had at snapshot time; VOIDED lines
        are listed but excluded from totals. The snapshot is immutable: any later correction,
        void, reinstatement or new matching line (including on an excluded line) only makes it
        STALE.

        Args:
            employee_number: Shared employee key the claim names, e.g. "2481".
            service_date: America/New_York service date (YYYY-MM-DD), not after the current
                local date.
            provider_name: Optional provider name matched case-insensitively against the
                posted merchant name and echoed verbatim.

        Returns:
            dict: `read_reference` to pin, `read_at`, the `transactions` snapshot,
            `posted_count`, `voided_count`, `total_posted_amount`, `total_purchases`,
            `total_refunds`, `excluded_same_day` and `standing` CURRENT.
        """
        try:
            if not isinstance(employee_number, str):
                raise _Refusal(
                    "UNKNOWN-EMPLOYEE",
                    "employee_number must be a string such as \"2481\".",
                    "employee_number",
                )
            cards = [c for c in self.config.cards.values() if c.employee_number == employee_number]
            if not cards:
                raise _Refusal(
                    "UNKNOWN-EMPLOYEE",
                    f"No benefits card is registered for employee {employee_number}.",
                    "employee_number",
                )
            _strict_date(service_date, "service_date")
            if service_date > self._today():
                raise _Refusal(
                    "FUTURE-DATE",
                    f"service_date {service_date} is after the current local date {self._today()}.",
                    "service_date",
                )
            if provider_name is not None:
                _text(provider_name, "provider_name", "INVALID-TEXT")

            same_day = [
                t
                for t in self.config.transactions.values()
                if t.employee_number == employee_number
                and service_date in (t.transaction_date, t.posted_date)
            ]
            same_day.sort(key=lambda t: (t.posted_date, t.transaction_reference))
            included: List[CardTransaction] = []
            excluded: List[ExcludedLine] = []
            for txn in same_day:
                if provider_name is None or txn.merchant_name.strip().lower() == provider_name.strip().lower():
                    included.append(txn)
                else:
                    excluded.append(
                        ExcludedLine(
                            transaction_reference=txn.transaction_reference,
                            version_number=txn.current_version,
                            employee_number=txn.employee_number,
                            card_reference=txn.card_reference,
                            merchant_name=txn.merchant_name,
                            amount_usd=_money(txn.amount_usd),
                            transaction_type=txn.transaction_type,
                            status=txn.status,
                            reason_code="MERCHANT-MISMATCH",
                        )
                    )

            purchases = Decimal("0.00")
            refunds = Decimal("0.00")
            posted = 0
            voided = 0
            lines: List[ReadLine] = []
            for txn in included:
                lines.append(
                    ReadLine(
                        transaction_reference=txn.transaction_reference,
                        version_number=txn.current_version,
                        merchant_name=txn.merchant_name,
                        merchant_category_code=txn.merchant_category_code,
                        transaction_date=txn.transaction_date,
                        posted_date=txn.posted_date,
                        amount_usd=_money(txn.amount_usd),
                        transaction_type=txn.transaction_type,
                        status=txn.status,
                    )
                )
                if txn.status == "POSTED":
                    posted += 1
                    if txn.transaction_type == "PURCHASE":
                        purchases += _decimal(txn.amount_usd)
                    else:
                        refunds += _decimal(txn.amount_usd)
                else:
                    voided += 1

            read = CardTransactionRead(
                read_reference=self._next_read_reference(),
                employee_number=employee_number,
                provider_name=provider_name,
                service_date=service_date,
                read_at=self.config.current_time,
                read_local_date=self._today(),
                transactions=lines,
                posted_count=posted,
                voided_count=voided,
                total_posted_amount=_money(purchases - refunds),
                total_purchases=_money(purchases),
                total_refunds=_money(refunds),
                excluded_same_day=excluded,
            )
            self.config.reads[read.read_reference] = read
            self._append_event(
                read.read_reference,
                "READ",
                "READ-ISSUED",
                None,
                None,
                [],
                f"Card transaction read issued for employee {employee_number} on {service_date} "
                f"({posted} posted, total {_money(purchases - refunds):.2f} USD).",
            )
            return self._read_public(read)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_card_transaction_read(self, read_reference: str) -> dict:
        """Re-serve a pinned card read and report whether it still describes the register.

        The snapshot is returned exactly as minted; `standing` and `staleness_reasons` are
        recomputed from current state, so a correction, void, reinstatement or newly posted
        matching line since `read_at` shows as STALE. Reading never rewrites the snapshot;
        mint a fresh read to reconcile again.

        Args:
            read_reference: Read identifier pinned onto the claim, e.g. "CRD-READ-0001".

        Returns:
            dict: the minted read fields (`employee_number`, `provider_name`, `service_date`,
            `read_at`, `transactions`, counts, totals, `excluded_same_day`) plus `standing`
            CURRENT or STALE and `staleness_reasons`.
        """
        try:
            if not isinstance(read_reference, str) or read_reference not in self.config.reads:
                raise _Refusal(
                    "UNKNOWN-READ",
                    f"No card transaction read exists with reference {read_reference!r}.",
                    "read_reference",
                )
            return self._read_public(self.config.reads[read_reference])
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def get_card_transaction(self, transaction_reference: str) -> dict:
        """Show one transaction with every version and its event trail.

        Read-only. Use it to explain a stale read or defend a correction.

        Args:
            transaction_reference: Transaction identifier, e.g. "TXN-0001".

        Returns:
            dict: the current effective fields plus `versions` ordered newest first, each with
            its full field set and change reason, and `events` ordered by time then id.
        """
        try:
            txn = self._resolve_transaction(transaction_reference)
            versions = [v for v in self.config.card_versions.values() if v.transaction_reference == txn.transaction_reference]
            versions.sort(key=lambda v: v.version_number, reverse=True)
            events = [e for e in self.config.events.values() if e.subject_reference == txn.transaction_reference]
            events.sort(key=lambda e: (e.occurred_at, e.event_id))
            payload = self._txn_public(txn)
            payload["versions"] = [
                {k: v for k, v in version.model_dump().items() if k != "version_key"} for version in versions
            ]
            payload["events"] = [_event_public(e) for e in events]
            return payload
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_card_transactions(
        self,
        employee_number: Optional[str] = None,
        merchant_name: Optional[str] = None,
        transaction_date_from: Optional[str] = None,
        transaction_date_to: Optional[str] = None,
        posted_date_from: Optional[str] = None,
        posted_date_to: Optional[str] = None,
        status: Optional[Literal["POSTED", "VOIDED"]] = None,
        transaction_type: Optional[Literal["PURCHASE", "REFUND"]] = None,
        processor_transaction_id: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Find register lines by employee, merchant, date window, status, type or processor id.

        Filters combine with AND. Returns current-version lines ordered by posted date then
        reference. Read-only.

        Args:
            employee_number: Restrict to one employee's lines.
            merchant_name: Case-insensitive substring match on merchant_name.
            transaction_date_from: Earliest transaction_date, inclusive (YYYY-MM-DD).
            transaction_date_to: Latest transaction_date, inclusive (YYYY-MM-DD).
            posted_date_from: Earliest posted_date, inclusive (YYYY-MM-DD).
            posted_date_to: Latest posted_date, inclusive (YYYY-MM-DD).
            status: POSTED or VOIDED.
            transaction_type: PURCHASE or REFUND.
            processor_transaction_id: Exact processor line identifier.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 20.

        Returns:
            dict: `page`, `page_size`, `total_count`, `has_more` and `transactions`, each with
            its reference, version, card and employee keys, merchant, dates, `amount_usd`,
            `transaction_type` and `status`.
        """
        try:
            current_page = 1 if page is None else page
            size = 20 if page_size is None else page_size
            if isinstance(current_page, bool) or not isinstance(current_page, int) or current_page < 1:
                raise _Refusal("INVALID-PAGE", "page must be an integer of 1 or more.", "page")
            if isinstance(size, bool) or not isinstance(size, int) or not 1 <= size <= 100:
                raise _Refusal("INVALID-PAGE-SIZE", "page_size must be between 1 and 100.", "page_size")
            if status is not None:
                _enum(status, TXN_STATUSES, "status", "INVALID-FILTER")
            if transaction_type is not None:
                _enum(transaction_type, TXN_TYPES, "transaction_type", "INVALID-FILTER")
            for low, high, name in (
                (transaction_date_from, transaction_date_to, "transaction_date"),
                (posted_date_from, posted_date_to, "posted_date"),
            ):
                if low is not None:
                    _strict_date(low, f"{name}_from", "INVALID-DATE-RANGE")
                if high is not None:
                    _strict_date(high, f"{name}_to", "INVALID-DATE-RANGE")
                if low is not None and high is not None and low > high:
                    raise _Refusal(
                        "INVALID-DATE-RANGE",
                        f"{name}_from {low} must not be later than {name}_to {high}.",
                        f"{name}_from",
                    )
            rows = list(self.config.transactions.values())
            if employee_number is not None:
                rows = [t for t in rows if t.employee_number == employee_number]
            if merchant_name is not None:
                if not isinstance(merchant_name, str):
                    raise _Refusal(
                        "INVALID-FILTER",
                        "merchant_name must be a string substring to match.",
                        "merchant_name",
                    )
                needle = merchant_name.strip().lower()
                rows = [t for t in rows if needle in t.merchant_name.lower()]
            if transaction_date_from is not None:
                rows = [t for t in rows if t.transaction_date >= transaction_date_from]
            if transaction_date_to is not None:
                rows = [t for t in rows if t.transaction_date <= transaction_date_to]
            if posted_date_from is not None:
                rows = [t for t in rows if t.posted_date >= posted_date_from]
            if posted_date_to is not None:
                rows = [t for t in rows if t.posted_date <= posted_date_to]
            if status is not None:
                rows = [t for t in rows if t.status == status]
            if transaction_type is not None:
                rows = [t for t in rows if t.transaction_type == transaction_type]
            if processor_transaction_id is not None:
                rows = [t for t in rows if t.processor_transaction_id == processor_transaction_id]
            rows.sort(key=lambda t: (t.posted_date, t.transaction_reference))
            total = len(rows)
            start = (current_page - 1) * size
            window = rows[start : start + size]
            return {
                "page": current_page,
                "page_size": size,
                "total_count": total,
                "has_more": start + size < total,
                "transactions": [self._txn_public(t) for t in window],
            }
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_card_transaction_events(
        self,
        transaction_reference: Optional[str] = None,
        read_reference: Optional[str] = None,
    ) -> dict:
        """List the append-only event trail for one transaction or one card read.

        Supply exactly one subject. Events are never updated or deleted. Read-only.

        Args:
            transaction_reference: Transaction whose events to list, e.g. "TXN-0001".
            read_reference: Read whose events to list, e.g. "CRD-READ-0001".

        Returns:
            dict: `total_count` and `events` ordered by time then id, each with `event_id`,
            `subject_reference`, `subject_type`, `event_type`, `version_number`,
            `occurred_at`, `local_date`, `reason_code`, `changed_fields` and `summary`.
        """
        try:
            if transaction_reference is None and read_reference is None:
                raise _Refusal(
                    "MISSING-IDENTIFIER",
                    "Supply either transaction_reference or read_reference.",
                    "transaction_reference",
                )
            if transaction_reference is not None and read_reference is not None:
                raise _Refusal(
                    "AMBIGUOUS-SUBJECT",
                    "Supply only one of transaction_reference or read_reference.",
                    "read_reference",
                )
            if transaction_reference is not None:
                txn = self._resolve_transaction(transaction_reference)
                subject = txn.transaction_reference
            else:
                if not isinstance(read_reference, str) or read_reference not in self.config.reads:
                    raise _Refusal(
                        "UNKNOWN-READ",
                        f"No card transaction read exists with reference {read_reference!r}.",
                        "read_reference",
                    )
                subject = read_reference
            events = [e for e in self.config.events.values() if e.subject_reference == subject]
            events.sort(key=lambda e: (e.occurred_at, e.event_id))
            return {"total_count": len(events), "events": [_event_public(e) for e in events]}
        except _Refusal as refusal:
            return refusal.payload()


def _event_public(event: TransactionEvent) -> dict:
    return {
        "event_id": event.event_id,
        "subject_reference": event.subject_reference,
        "subject_type": event.subject_type,
        "event_type": event.event_type,
        "version_number": event.version_number,
        "occurred_at": event.occurred_at,
        "local_date": event.local_date,
        "reason_code": event.reason_code,
        "changed_fields": list(event.changed_fields),
        "summary": event.summary,
    }


DATABASE_SCHEMA = [
    EmployeeCard,
    CardTransaction,
    CardTransactionVersion,
    ReadLine,
    ExcludedLine,
    CardTransactionRead,
    TransactionEvent,
    CardLedgerState,
]

TOOL_CLASS = CardLedger

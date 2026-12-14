"""BillDesk: the household treasurer's bill-intake desk for Maplewood, Minnesota.

Records biller invoices (USD amount due, bill date, due date, statement period)
against a PayeeBook payee reference, issues the bill reference downstream payment
scheduling cites, and corrects, reissues or voids bills while keeping every issued
bill reference readable.
"""

import math
from datetime import date, datetime
from datetime import timezone as dt_timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError

try:  # pragma: no cover - the tz database is present on the target host
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None

from src.utils.decorator import tool


BILL_STATUSES = ["DRAFT", "RECORDED", "SUPERSEDED", "VOIDED"]
VOID_REASON_CODES = [
    "DUPLICATE_BILL",
    "RECORDED_IN_ERROR",
    "BILLER_CANCELLED",
    "BILLER_REISSUED",
    "WRONG_PAYEE",
]
CORRECTION_REASON_CODES = [
    "KEYING_ERROR",
    "BILLER_CORRECTION",
    "PERIOD_CORRECTION",
    "PAYEE_REFERENCE_CORRECTION",
]

BillStatus = Literal["RECORDED", "SUPERSEDED", "VOIDED"]
VoidReasonCode = Literal[
    "DUPLICATE_BILL",
    "RECORDED_IN_ERROR",
    "BILLER_CANCELLED",
    "BILLER_REISSUED",
    "WRONG_PAYEE",
]
CorrectionReasonCode = Literal[
    "KEYING_ERROR",
    "BILLER_CORRECTION",
    "PERIOD_CORRECTION",
    "PAYEE_REFERENCE_CORRECTION",
]
EventType = Literal["RECORDED", "CORRECTED", "REVISED", "VOIDED"]
ReasonCode = Literal[
    "DUPLICATE_BILL",
    "RECORDED_IN_ERROR",
    "BILLER_CANCELLED",
    "BILLER_REISSUED",
    "WRONG_PAYEE",
    "KEYING_ERROR",
    "BILLER_CORRECTION",
    "PERIOD_CORRECTION",
    "PAYEE_REFERENCE_CORRECTION",
]


class _Refusal(Exception):
    """Internal control-flow exception carrying a refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        error: Dict[str, str] = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        self.payload = {"error": error}


class PayeeReferenceRecord(BaseModel):
    """Read-only local mirror of a PayeeBook payee reference."""

    payee_reference: str = Field(description="Opaque PayeeBook payee reference, exactly as returned.")
    biller_display_name: str = Field(description="Biller name as PayeeBook holds it.")
    biller_account_number: str = Field(description="The household's account number with the biller.")
    default_funding_account_reference: str = Field(
        description="PayeeBook's funding-account choice for this payee."
    )
    recorded_at: str = Field(description="Server clock instant the mirror was recorded.")


class ChangedField(BaseModel):
    """One field changed by a correction, revision or void."""

    field: str = Field(description="Name of the changed field.")
    prior_value: Optional[Union[str, int, float]] = Field(default=None, description="Value before the event.")
    new_value: Optional[Union[str, int, float]] = Field(default=None, description="Value after the event.")


class BillDraft(BaseModel):
    """Unissued intake record that never carries a bill reference."""

    draft_reference: str = Field(description="Draft identifier issued by save_bill_draft.")
    payee_reference: str = Field(description="Recorded PayeeBook payee reference.")
    biller_invoice_number: Optional[str] = Field(default=None, description="Biller statement number.")
    amount_due: float = Field(description="USD amount the biller states.")
    currency: Literal["USD"] = Field(default="USD", description="Always USD.")
    bill_date: str = Field(description="Statement date, YYYY-MM-DD.")
    due_date: str = Field(description="Due date, YYYY-MM-DD.")
    statement_period_start: str = Field(description="First day of the service period, inclusive.")
    statement_period_end: str = Field(description="Last day of the service period, inclusive.")
    memo: Optional[str] = Field(default=None, description="Optional treasurer note.")
    created_at: str = Field(description="Server clock instant the draft was staged.")
    updated_at: str = Field(description="Server clock instant of the last amendment.")


class Bill(BaseModel):
    """One version of a biller invoice recorded against a payee reference."""

    bill_reference: str = Field(description="Stable bill reference issued at record time (BILL-nnnnnn).")
    lineage_reference: str = Field(description="bill_reference of version 1 of this lineage.")
    version_number: int = Field(description="1 for the first version, incremented by each revision.")
    payee_reference: str = Field(description="PayeeBook reference the bill is attached to.")
    biller_invoice_number: Optional[str] = Field(default=None, description="The biller's own statement number.")
    amount_due: float = Field(description="USD amount the biller states; never a running balance.")
    currency: Literal["USD"] = Field(default="USD", description="Always USD.")
    bill_date: str = Field(description="Statement date, YYYY-MM-DD.")
    due_date: str = Field(description="Due date, YYYY-MM-DD; never earlier than bill_date.")
    statement_period_start: str = Field(description="First day of the service period, inclusive.")
    statement_period_end: str = Field(description="Last day of the service period, inclusive.")
    status: BillStatus = Field(description="RECORDED, SUPERSEDED or VOIDED.")
    supersedes_bill_reference: Optional[str] = Field(default=None, description="Version this record replaced.")
    superseded_by_bill_reference: Optional[str] = Field(default=None, description="Replacement reference.")
    memo: Optional[str] = Field(default=None, description="Optional treasurer note.")
    sync_token: int = Field(default=1, description="Optimistic-concurrency counter.")
    recorded_at: str = Field(description="Server clock instant this version was recorded.")
    updated_at: str = Field(description="Server clock instant of the last change.")
    voided_at: Optional[str] = Field(default=None, description="Server clock instant of the void.")
    void_reason_code: Optional[VoidReasonCode] = Field(default=None, description="Closed void reason catalog value.")
    void_note: Optional[str] = Field(default=None, description="Treasurer note explaining the void.")


class BillVersionEvent(BaseModel):
    """Append-only audit entry for one bill lineage."""

    event_reference: str = Field(description="Event identifier (EVT-nnnnnn).")
    event_type: EventType = Field(description="RECORDED, CORRECTED, REVISED or VOIDED.")
    bill_reference: str = Field(description="The version the event primarily concerns.")
    lineage_reference: str = Field(description="Lineage the event belongs to.")
    related_bill_reference: Optional[str] = Field(default=None, description="Counterpart version for a revision.")
    reason_code: Optional[ReasonCode] = Field(default=None, description="Reason code supplied by the treasurer.")
    note: Optional[str] = Field(default=None, description="Free-text explanation.")
    changed_fields: List[ChangedField] = Field(default_factory=list, description="Changed fields with prior and new values.")
    recorded_at: str = Field(description="Server clock instant of the event.")


AUTHORING_POLICY = {
    "seed": ["/payee_references", "/drafts", "/bills", "/events"],
    "advance": ["/payee_references"],
    "protected": [
        "/bills/*/bill_reference",
        "/bills/*/lineage_reference",
        "/bills/*/version_number",
        "/bills/*/amount_due",
        "/bills/*/due_date",
        "/bills/*/recorded_at",
        "/events/*/event_reference",
    ],
    "collections": {
        "/payee_references": {"key": "payee_reference"},
        "/drafts": {"key": "draft_reference", "counter": "/draft_seq", "counter_prefix": "DRAFT-"},
        "/bills": {"key": "bill_reference", "counter": "/bill_seq", "counter_prefix": "BILL-"},
        "/events": {"key": "event_reference", "counter": "/event_seq", "counter_prefix": "EVT-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for an authored Seed/Advance state change."""
    payees = after.get("payee_references") or {}
    drafts = after.get("drafts") or {}
    bills = after.get("bills") or {}
    events = after.get("events") or {}

    for key, draft in drafts.items():
        ref = draft.get("draft_reference")
        if key != ref:
            raise ValueError(
                f"Draft stored at /drafts/{key} declares draft_reference {ref!r}; the key must equal the draft reference."
            )
        payee = draft.get("payee_reference")
        if payee not in payees:
            raise ValueError(
                f"Draft {ref} cites payee_reference {payee!r}, which is not recorded under /payee_references; "
                f"record that PayeeBook reference first."
            )
        if (draft.get("currency") or "USD") != "USD":
            raise ValueError(f"Draft {ref} must carry currency USD, got {draft.get('currency')!r}.")

    lineages: Dict[str, List[dict]] = {}
    for key, bill in bills.items():
        ref = bill.get("bill_reference")
        if key != ref:
            raise ValueError(
                f"Bill stored at /bills/{key} declares bill_reference {ref!r}; the key must equal the bill reference."
            )
        payee = bill.get("payee_reference")
        if payee not in payees:
            raise ValueError(
                f"Bill {ref} cites payee_reference {payee!r}, which is not recorded under /payee_references; "
                f"record that PayeeBook reference first."
            )
        if (bill.get("currency") or "USD") != "USD":
            raise ValueError(f"Bill {ref} must carry currency USD, got {bill.get('currency')!r}.")
        lineages.setdefault(bill.get("lineage_reference"), []).append(bill)

    for lineage, versions in lineages.items():
        recorded = sorted(v["bill_reference"] for v in versions if v.get("status") == "RECORDED")
        if len(recorded) > 1:
            raise ValueError(
                f"Lineage {lineage} has more than one RECORDED version ({', '.join(recorded)}); "
                f"exactly one version may be current."
            )
        numbers = [v.get("version_number") for v in versions]
        if len(set(numbers)) != len(numbers):
            raise ValueError(
                f"Lineage {lineage} repeats a version_number in {sorted(numbers)}; each version number must be unique."
            )
        ordered = sorted(versions, key=lambda v: v.get("version_number") or 0)
        if ordered[0].get("version_number") != 1:
            raise ValueError(
                f"Lineage {lineage} starts at version_number {ordered[0].get('version_number')}; version 1 must exist."
            )
        for prior, current in zip(ordered, ordered[1:]):
            if current.get("supersedes_bill_reference") != prior.get("bill_reference"):
                raise ValueError(
                    f"Bill {current.get('bill_reference')} (version {current.get('version_number')}) must set "
                    f"supersedes_bill_reference to {prior.get('bill_reference')}."
                )
            if prior.get("superseded_by_bill_reference") != current.get("bill_reference"):
                raise ValueError(
                    f"Bill {prior.get('bill_reference')} (version {prior.get('version_number')}) must set "
                    f"superseded_by_bill_reference to {current.get('bill_reference')}."
                )
        last = ordered[-1]
        if last.get("superseded_by_bill_reference") is not None:
            raise ValueError(
                f"Bill {last.get('bill_reference')} is the newest version of lineage {lineage} and must not carry "
                f"superseded_by_bill_reference {last.get('superseded_by_bill_reference')!r}."
            )
        for version in versions:
            if version.get("status") == "VOIDED" and not version.get("voided_at"):
                raise ValueError(
                    f"Voided bill {version.get('bill_reference')} must carry voided_at, a void_reason_code and a void_note."
                )

    for key, event in events.items():
        ref = event.get("event_reference")
        if key != ref:
            raise ValueError(
                f"Event stored at /events/{key} declares event_reference {ref!r}; the key must equal the event reference."
            )
        if event.get("lineage_reference") not in lineages:
            raise ValueError(
                f"Event {ref} cites lineage {event.get('lineage_reference')!r}, which has no bill under /bills."
            )
        if event.get("bill_reference") not in bills:
            raise ValueError(f"Event {ref} cites bill {event.get('bill_reference')!r}, which is not under /bills.")
        related = event.get("related_bill_reference")
        if related is not None and related not in bills:
            raise ValueError(f"Event {ref} cites related_bill_reference {related!r}, which is not under /bills.")

    for ref, old in (before.get("bills") or {}).items():
        new = bills.get(ref)
        if new is None:
            raise ValueError(f"Bill {ref} already carries an issued reference and cannot be removed from /bills.")
        for name in (
            "bill_reference",
            "lineage_reference",
            "version_number",
            "amount_due",
            "currency",
            "bill_date",
            "due_date",
            "statement_period_start",
            "statement_period_end",
            "recorded_at",
        ):
            if old.get(name) != new.get(name):
                raise ValueError(
                    f"Bill {ref} field {name} is committed history ({old.get(name)!r}) and cannot be changed to "
                    f"{new.get(name)!r}; record a revision instead."
                )
        if old.get("status") in ("VOIDED", "SUPERSEDED") and new.get("status") != old.get("status"):
            raise ValueError(
                f"Bill {ref} is {old.get('status')} and terminal; its status cannot become {new.get('status')!r}."
            )
        if old.get("status") == "VOIDED" and (
            old.get("void_reason_code") != new.get("void_reason_code") or old.get("voided_at") != new.get("voided_at")
        ):
            raise ValueError(f"Bill {ref} is voided; its void_reason_code and voided_at are immutable.")

    for ref, old in (before.get("events") or {}).items():
        if events.get(ref) != old:
            raise ValueError(f"Event {ref} is append-only and cannot be changed or removed.")


class MainModel(BaseModel):
    """Complete BillDesk state."""

    timezone: str = Field(default="America/Chicago", description="Local time zone of the household.")
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Server clock instant.")
    bill_seq: int = Field(default=100, description="Last bill reference number issued.")
    draft_seq: int = Field(default=0, description="Last draft reference number issued.")
    event_seq: int = Field(default=0, description="Last audit event number issued.")
    payee_references: Dict[str, PayeeReferenceRecord] = Field(
        default_factory=dict, description="PayeeBook payee references mirrored locally."
    )
    drafts: Dict[str, BillDraft] = Field(default_factory=dict, description="Staged, unissued invoices.")
    bills: Dict[str, Bill] = Field(default_factory=dict, description="Issued bill versions.")
    events: Dict[str, BillVersionEvent] = Field(default_factory=dict, description="Append-only audit events.")


class BillDesk:
    """BillDesk environment."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    def _local_today(self) -> date:
        raw = self.config.current_time
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=dt_timezone.utc)
        if ZoneInfo is not None:
            try:
                return moment.astimezone(ZoneInfo(self.config.timezone)).date()
            except Exception:  # pragma: no cover - tz database unavailable
                pass
        return moment.date()

    def _install(self, candidate: MainModel) -> None:
        try:
            validated = MainModel(**candidate.model_dump())
        except ValidationError as exc:
            first = exc.errors()[0]
            raise _Refusal("VALIDATION_ERROR", f"The resulting state is invalid: {first.get('msg', 'invalid value')}.")
        self.config = validated

    def _allocate(self, candidate: MainModel, kind: str) -> str:
        if kind == "bill":
            counter, table, prefix = "bill_seq", candidate.bills, "BILL-"
        elif kind == "draft":
            counter, table, prefix = "draft_seq", candidate.drafts, "DRAFT-"
        else:
            counter, table, prefix = "event_seq", candidate.events, "EVT-"
        seq = getattr(candidate, counter)
        while True:
            seq += 1
            reference = f"{prefix}{seq:06d}"
            if reference not in table:
                break
        setattr(candidate, counter, seq)
        return reference

    def _parse_amount(self, value: object, field: str = "amount_due") -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _Refusal("INVALID_AMOUNT", f"{field} must be a JSON number in USD, got {type(value).__name__}.", field)
        number = float(value)
        if not math.isfinite(number):
            raise _Refusal("INVALID_AMOUNT", f"{field} must be a finite number.", field)
        amount = Decimal(str(number))
        if amount <= 0:
            raise _Refusal("INVALID_AMOUNT", f"{field} must be positive, got {value}.", field)
        if -amount.as_tuple().exponent > 2:
            raise _Refusal(
                "INVALID_AMOUNT",
                f"{field} must carry at most 2 decimals, got {value}; write the amount as decimal USD without symbols or separators.",
                field,
            )
        return float(amount)

    def _parse_date(self, value: object, field: str) -> date:
        if not isinstance(value, str):
            raise _Refusal("INVALID_DATE", f"{field} must be a YYYY-MM-DD string, got {type(value).__name__}.", field)
        if len(value) != 10 or value[4] != "-" or value[7] != "-":
            raise _Refusal("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form, got {value!r}.", field)
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date: {value!r}.", field)
        if parsed.isoformat() != value:
            raise _Refusal("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form, got {value!r}.", field)
        return parsed

    def _clean_optional(self, value: object, field: str) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise _Refusal("VALIDATION_ERROR", f"{field} must be a string when supplied, got {type(value).__name__}.", field)
        if value.strip() == "":
            return None
        return value

    def _require_text(self, value: object, field: str) -> str:
        if not isinstance(value, str):
            raise _Refusal("VALIDATION_ERROR", f"{field} is required and must be a string.", field)
        if value.strip() == "":
            raise _Refusal("VALIDATION_ERROR", f"{field} is required and must not be blank.", field)
        return value

    def _validate_invoice(
        self,
        payee_reference: object,
        amount_due: object,
        bill_date: object,
        due_date: object,
        statement_period_start: object,
        statement_period_end: object,
        biller_invoice_number: object,
        memo: object,
    ) -> Dict[str, object]:
        if not isinstance(payee_reference, str) or payee_reference.strip() == "":
            raise _Refusal(
                "VALIDATION_ERROR",
                "payee_reference is required and must be the non-blank reference PayeeBook issued.",
                "payee_reference",
            )
        if payee_reference not in self.config.payee_references:
            raise _Refusal(
                "PAYEE_REFERENCE_NOT_FOUND",
                f"Payee reference {payee_reference} is not recorded in BillDesk; record it with record_payee_reference first.",
                "payee_reference",
            )
        amount = self._parse_amount(amount_due)
        parsed_bill_date = self._parse_date(bill_date, "bill_date")
        parsed_due_date = self._parse_date(due_date, "due_date")
        parsed_period_start = self._parse_date(statement_period_start, "statement_period_start")
        parsed_period_end = self._parse_date(statement_period_end, "statement_period_end")
        if parsed_due_date < parsed_bill_date:
            raise _Refusal(
                "INVALID_DATE_ORDER",
                f"due_date {due_date} is earlier than bill_date {bill_date}.",
                "due_date",
            )
        if parsed_period_end < parsed_period_start:
            raise _Refusal(
                "INVALID_PERIOD",
                f"statement_period_end {statement_period_end} is earlier than statement_period_start {statement_period_start}.",
                "statement_period_end",
            )
        today = self._local_today()
        if parsed_bill_date > today:
            raise _Refusal(
                "FUTURE_BILL_DATE",
                f"bill_date {bill_date} is later than the current local date {today.isoformat()}.",
                "bill_date",
            )
        return {
            "payee_reference": payee_reference,
            "biller_invoice_number": self._clean_optional(biller_invoice_number, "biller_invoice_number"),
            "amount_due": amount,
            "currency": "USD",
            "bill_date": parsed_bill_date.isoformat(),
            "due_date": parsed_due_date.isoformat(),
            "statement_period_start": parsed_period_start.isoformat(),
            "statement_period_end": parsed_period_end.isoformat(),
            "memo": self._clean_optional(memo, "memo"),
        }

    def _duplicate_invoice(
        self, payee_reference: str, invoice_number: Optional[str], exclude_lineage: Optional[str] = None
    ) -> Optional[Bill]:
        if not invoice_number:
            return None
        for bill in self.config.bills.values():
            if bill.status == "VOIDED":
                continue
            if bill.payee_reference != payee_reference:
                continue
            if bill.biller_invoice_number != invoice_number:
                continue
            if exclude_lineage is not None and bill.lineage_reference == exclude_lineage:
                continue
            return bill
        return None

    def _biller_name(self, payee_reference: str) -> str:
        record = self.config.payee_references.get(payee_reference)
        return record.biller_display_name if record is not None else ""

    def _current_ref(self, lineage_reference: str) -> Optional[str]:
        for bill in self.config.bills.values():
            if bill.lineage_reference == lineage_reference and bill.status == "RECORDED":
                return bill.bill_reference
        return None

    def _page(self, limit: object, offset: object) -> Dict[str, int]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise _Refusal("VALIDATION_ERROR", "limit must be an integer between 1 and 100.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise _Refusal("VALIDATION_ERROR", "offset must be an integer of 0 or more.", "offset")
        return {"limit": limit, "offset": offset}

    def _require_token(self, sync_token: object, bill: Bill) -> int:
        if isinstance(sync_token, bool) or not isinstance(sync_token, int):
            raise _Refusal(
                "VALIDATION_ERROR", "sync_token must be the integer token last read for this bill.", "sync_token"
            )
        if sync_token != bill.sync_token:
            raise _Refusal(
                "STALE_SYNC_TOKEN",
                f"Bill {bill.bill_reference} is at sync_token {bill.sync_token} but sync_token {sync_token} was supplied; "
                f"re-read the bill with get_bill and retry.",
                "sync_token",
            )
        return sync_token

    def _changed_fields(self, prior: Dict[str, object], updated: Dict[str, object], fields: List[str]) -> List[dict]:
        changes: List[dict] = []
        for name in fields:
            if prior.get(name) != updated.get(name):
                changes.append({"field": name, "prior_value": prior.get(name), "new_value": updated.get(name)})
        return changes

    def _payee_dict(self, record: PayeeReferenceRecord) -> dict:
        return {
            "payee_reference": record.payee_reference,
            "biller_display_name": record.biller_display_name,
            "biller_account_number": record.biller_account_number,
            "default_funding_account_reference": record.default_funding_account_reference,
            "recorded_at": record.recorded_at,
        }

    def _draft_dict(self, draft: BillDraft) -> dict:
        return {
            "draft_reference": draft.draft_reference,
            "payee_reference": draft.payee_reference,
            "biller_display_name": self._biller_name(draft.payee_reference),
            "biller_invoice_number": draft.biller_invoice_number,
            "amount_due": draft.amount_due,
            "currency": draft.currency,
            "bill_date": draft.bill_date,
            "due_date": draft.due_date,
            "statement_period_start": draft.statement_period_start,
            "statement_period_end": draft.statement_period_end,
            "memo": draft.memo,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    def _bill_dict(self, bill: Bill) -> dict:
        return {
            "bill_reference": bill.bill_reference,
            "lineage_reference": bill.lineage_reference,
            "version_number": bill.version_number,
            "payee_reference": bill.payee_reference,
            "biller_display_name": self._biller_name(bill.payee_reference),
            "biller_invoice_number": bill.biller_invoice_number,
            "amount_due": bill.amount_due,
            "currency": bill.currency,
            "bill_date": bill.bill_date,
            "due_date": bill.due_date,
            "statement_period_start": bill.statement_period_start,
            "statement_period_end": bill.statement_period_end,
            "status": bill.status,
            "supersedes_bill_reference": bill.supersedes_bill_reference,
            "superseded_by_bill_reference": bill.superseded_by_bill_reference,
            "memo": bill.memo,
            "sync_token": bill.sync_token,
            "recorded_at": bill.recorded_at,
            "updated_at": bill.updated_at,
            "voided_at": bill.voided_at,
            "void_reason_code": bill.void_reason_code,
            "void_note": bill.void_note,
        }

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogs and conventions needed to form valid bill inputs.

        Read-only; no state changes. Use the returned status, void-reason and
        correction-reason catalogs when calling record_bill, correct_bill, revise_bill
        or void_bill.

        Returns:
            dict: ``bill_statuses``, ``void_reason_codes``, ``correction_reason_codes``,
            ``currency`` (code and exponent), ``amount_format``, ``date_format``,
            ``statement_period_convention``, ``reason_code_usage`` and ``draft_note``.
        """
        return {
            "bill_statuses": list(BILL_STATUSES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
            "currency": {"code": "USD", "exponent": 2},
            "amount_format": "positive decimal, at most 2 decimals, no currency symbol or thousands separator",
            "date_format": "YYYY-MM-DD calendar date in America/Chicago",
            "statement_period_convention": (
                "biller monthly cycle, start and end inclusive; the household budget period "
                "2026-07-01 to 2026-07-31 is a scheduling frame, not a bill field"
            ),
            "reason_code_usage": (
                "correct_bill and revise_bill take a correction reason code; void_bill takes a void "
                "reason code plus a required note"
            ),
            "draft_note": (
                "DRAFT denotes a staged BillDraft, which never carries a bill_reference; a recorded bill "
                "starts at RECORDED"
            ),
        }

    @tool
    def record_payee_reference(
        self,
        payee_reference: str,
        biller_display_name: str,
        biller_account_number: str,
        default_funding_account_reference: str,
    ) -> dict:
        """Mirror a PayeeBook payee reference so bills can be attached to a resolvable biller.

        The reference is stored once and never edited here: a changed biller name or account
        number must arrive as the new payee reference PayeeBook issued.

        Args:
            payee_reference: Opaque reference exactly as PayeeBook returned it, e.g. PB-PAYEE-0007.
            biller_display_name: Biller name as PayeeBook holds it, e.g. Northline Electric.
            biller_account_number: The household's account number with that biller.
            default_funding_account_reference: PayeeBook's funding-account choice, e.g. ACCT-CHK-2210.

        Returns:
            dict: the stored ``payee_reference`` record with ``biller_display_name``,
            ``biller_account_number``, ``default_funding_account_reference`` and ``recorded_at``;
            on refusal an ``error`` object with ``code``, ``message`` and ``field``.
        """
        try:
            for name, value in (
                ("payee_reference", payee_reference),
                ("biller_display_name", biller_display_name),
                ("biller_account_number", biller_account_number),
                ("default_funding_account_reference", default_funding_account_reference),
            ):
                if not isinstance(value, str):
                    raise _Refusal("VALIDATION_ERROR", f"{name} is required and must be a string.", name)
            if payee_reference.strip() == "":
                raise _Refusal(
                    "VALIDATION_ERROR", "payee_reference is required and must not be blank.", "payee_reference"
                )
            existing = self.config.payee_references.get(payee_reference)
            if existing is not None:
                raise _Refusal(
                    "PAYEE_REFERENCE_ALREADY_RECORDED",
                    f"Payee reference {payee_reference} is already recorded as {existing.biller_display_name}; "
                    "a changed biller name or account number arrives as the new payee reference PayeeBook issues.",
                    "payee_reference",
                )
            if biller_display_name.strip() == "":
                raise _Refusal(
                    "VALIDATION_ERROR", "biller_display_name is required and must not be blank.", "biller_display_name"
                )
            if biller_account_number.strip() == "":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "biller_account_number is required and must not be blank.",
                    "biller_account_number",
                )
            record = PayeeReferenceRecord(
                payee_reference=payee_reference,
                biller_display_name=biller_display_name,
                biller_account_number=biller_account_number,
                default_funding_account_reference=default_funding_account_reference,
                recorded_at=self._now(),
            )
            candidate = MainModel(**self.config.model_dump())
            candidate.payee_references[payee_reference] = record
            self._install(candidate)
            return self._payee_dict(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_payee_references(
        self,
        payee_reference: Optional[str] = None,
        query: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List recorded payee references to confirm a reference resolves before keying a bill.

        Read-only. Ordered by ``recorded_at`` ascending.

        Args:
            payee_reference: Exact payee reference to look up, e.g. PB-PAYEE-0007; omit to list all.
            query: Case-insensitive substring matched against biller_display_name or biller_account_number.
            limit: Maximum rows to return, 1-100; default 25.
            offset: Rows to skip; default 0.

        Returns:
            dict: ``payee_references`` array of mirrored records, plus ``total``, ``limit`` and
            ``offset``; an unmatched filter returns an empty array with total 0.
        """
        try:
            page = self._page(limit, offset)
            if payee_reference is not None and not isinstance(payee_reference, str):
                raise _Refusal("VALIDATION_ERROR", "payee_reference must be a string when supplied.", "payee_reference")
            if query is not None and not isinstance(query, str):
                raise _Refusal("VALIDATION_ERROR", "query must be a string when supplied.", "query")
            needle = query.lower() if isinstance(query, str) else None
            rows = []
            for record in sorted(
                self.config.payee_references.values(), key=lambda r: (r.recorded_at, r.payee_reference)
            ):
                if payee_reference is not None and record.payee_reference != payee_reference:
                    continue
                if needle is not None:
                    haystack = f"{record.biller_display_name}\n{record.biller_account_number}".lower()
                    if needle not in haystack:
                        continue
                rows.append(self._payee_dict(record))
            window = rows[page["offset"] : page["offset"] + page["limit"]]
            return {
                "payee_references": window,
                "total": len(rows),
                "limit": page["limit"],
                "offset": page["offset"],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def save_bill_draft(
        self,
        payee_reference: str,
        amount_due: float,
        bill_date: str,
        due_date: str,
        statement_period_start: str,
        statement_period_end: str,
        biller_invoice_number: Optional[str] = None,
        memo: Optional[str] = None,
    ) -> dict:
        """Stage a biller invoice as a draft that carries no bill reference yet.

        Validates that the payee reference resolves, the amount is positive USD with at most
        two decimals, due_date is on or after bill_date, the statement period ends on or after
        it starts, and bill_date is not after the current local date. Drafts are invisible to
        list_bills, get_bill and check_bill_reference.

        Args:
            payee_reference: Recorded PayeeBook payee reference this invoice belongs to.
            amount_due: USD amount the biller states; positive, at most 2 decimals.
            bill_date: Statement date the biller issued, YYYY-MM-DD; not in the future.
            due_date: Payment due date, YYYY-MM-DD; on or after bill_date.
            statement_period_start: First day of the biller's service period, inclusive, YYYY-MM-DD.
            statement_period_end: Last day of the service period, inclusive; on or after the start.
            biller_invoice_number: The biller's own statement number, e.g. NL-2026-07-4471; optional.
            memo: Optional treasurer note about the staged invoice.

        Returns:
            dict: the staged draft with ``draft_reference``, the invoice facts, ``currency``,
            ``biller_display_name``, ``created_at`` and ``updated_at``; on refusal an ``error`` object.
        """
        try:
            fields = self._validate_invoice(
                payee_reference,
                amount_due,
                bill_date,
                due_date,
                statement_period_start,
                statement_period_end,
                biller_invoice_number,
                memo,
            )
            candidate = MainModel(**self.config.model_dump())
            draft_reference = self._allocate(candidate, "draft")
            draft = BillDraft(
                draft_reference=draft_reference,
                created_at=self._now(),
                updated_at=self._now(),
                **fields,
            )
            candidate.drafts[draft_reference] = draft
            self._install(candidate)
            return self._draft_dict(draft)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def update_bill_draft(
        self,
        draft_reference: str,
        payee_reference: Optional[str] = None,
        amount_due: Optional[float] = None,
        bill_date: Optional[str] = None,
        due_date: Optional[str] = None,
        statement_period_start: Optional[str] = None,
        statement_period_end: Optional[str] = None,
        biller_invoice_number: Optional[str] = None,
        memo: Optional[str] = None,
    ) -> dict:
        """Amend a staged draft before it is issued, returning the complete updated draft.

        Omitted arguments keep their stored values; an empty string clears
        ``biller_invoice_number`` or ``memo``. The resulting draft is re-validated exactly as
        save_bill_draft validates it.

        Args:
            draft_reference: Draft to amend, from save_bill_draft or list_bill_drafts.
            payee_reference: Replacement recorded payee reference.
            amount_due: Replacement USD amount, positive with at most 2 decimals.
            bill_date: Replacement statement date, YYYY-MM-DD, not in the future.
            due_date: Replacement due date, YYYY-MM-DD, on or after bill_date.
            statement_period_start: Replacement first day of the service period, YYYY-MM-DD.
            statement_period_end: Replacement last day of the service period, YYYY-MM-DD.
            biller_invoice_number: Replacement biller statement number; an empty string clears it.
            memo: Replacement note; an empty string clears it.

        Returns:
            dict: the updated draft including ``draft_reference``, all invoice facts and
            ``updated_at``; on refusal an ``error`` object with ``code``, ``message`` and ``field``.
        """
        try:
            if not isinstance(draft_reference, str) or draft_reference.strip() == "":
                raise _Refusal("VALIDATION_ERROR", "draft_reference is required.", "draft_reference")
            draft = self.config.drafts.get(draft_reference)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND", f"No draft exists with reference {draft_reference}.", "draft_reference"
                )
            merged = {
                "payee_reference": draft.payee_reference if payee_reference is None else payee_reference,
                "amount_due": draft.amount_due if amount_due is None else amount_due,
                "bill_date": draft.bill_date if bill_date is None else bill_date,
                "due_date": draft.due_date if due_date is None else due_date,
                "statement_period_start": (
                    draft.statement_period_start if statement_period_start is None else statement_period_start
                ),
                "statement_period_end": (
                    draft.statement_period_end if statement_period_end is None else statement_period_end
                ),
                "biller_invoice_number": (
                    draft.biller_invoice_number if biller_invoice_number is None else biller_invoice_number
                ),
                "memo": draft.memo if memo is None else memo,
            }
            fields = self._validate_invoice(
                merged["payee_reference"],
                merged["amount_due"],
                merged["bill_date"],
                merged["due_date"],
                merged["statement_period_start"],
                merged["statement_period_end"],
                merged["biller_invoice_number"],
                merged["memo"],
            )
            updated = BillDraft(
                draft_reference=draft.draft_reference,
                created_at=draft.created_at,
                updated_at=self._now(),
                **fields,
            )
            candidate = MainModel(**self.config.model_dump())
            candidate.drafts[draft.draft_reference] = updated
            self._install(candidate)
            return self._draft_dict(updated)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def discard_bill_draft(self, draft_reference: str) -> dict:
        """Discard a staged draft so it is never issued; no bill reference is consumed.

        No bill and no audit event is written, and the draft never appears in
        list_bill_drafts again.

        Args:
            draft_reference: Draft to discard, from save_bill_draft or list_bill_drafts.

        Returns:
            dict: the final staged content of the draft with ``discarded`` true; on refusal an
            ``error`` object with ``code``, ``message`` and ``field``.
        """
        try:
            if not isinstance(draft_reference, str) or draft_reference.strip() == "":
                raise _Refusal("VALIDATION_ERROR", "draft_reference is required.", "draft_reference")
            draft = self.config.drafts.get(draft_reference)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND", f"No draft exists with reference {draft_reference}.", "draft_reference"
                )
            candidate = MainModel(**self.config.model_dump())
            del candidate.drafts[draft_reference]
            self._install(candidate)
            return {
                "draft_reference": draft.draft_reference,
                "payee_reference": draft.payee_reference,
                "biller_invoice_number": draft.biller_invoice_number,
                "amount_due": draft.amount_due,
                "currency": draft.currency,
                "bill_date": draft.bill_date,
                "due_date": draft.due_date,
                "statement_period_start": draft.statement_period_start,
                "statement_period_end": draft.statement_period_end,
                "memo": draft.memo,
                "discarded": True,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_bill_drafts(
        self,
        payee_reference: Optional[str] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List staged drafts still awaiting issue, ordered by created_at descending.

        Read-only. Drafts never appear in bill listings.

        Args:
            payee_reference: Restrict to drafts keyed against this payee reference.
            limit: Maximum rows to return, 1-100; default 25.
            offset: Rows to skip; default 0.

        Returns:
            dict: ``drafts`` array of staged drafts, plus ``total``, ``limit`` and ``offset``;
            nothing matching returns an empty array with total 0.
        """
        try:
            page = self._page(limit, offset)
            if payee_reference is not None and not isinstance(payee_reference, str):
                raise _Refusal("VALIDATION_ERROR", "payee_reference must be a string when supplied.", "payee_reference")
            rows = []
            for draft in sorted(
                self.config.drafts.values(), key=lambda d: (d.created_at, d.draft_reference), reverse=True
            ):
                if payee_reference is not None and draft.payee_reference != payee_reference:
                    continue
                rows.append(self._draft_dict(draft))
            window = rows[page["offset"] : page["offset"] + page["limit"]]
            return {
                "drafts": window,
                "total": len(rows),
                "limit": page["limit"],
                "offset": page["offset"],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_bill(
        self,
        draft_reference: Optional[str] = None,
        payee_reference: Optional[str] = None,
        amount_due: Optional[float] = None,
        bill_date: Optional[str] = None,
        due_date: Optional[str] = None,
        statement_period_start: Optional[str] = None,
        statement_period_end: Optional[str] = None,
        biller_invoice_number: Optional[str] = None,
        memo: Optional[str] = None,
    ) -> dict:
        """Issue a biller invoice as a citable bill and return the bill_reference to cite.

        Supply either ``draft_reference`` alone (its staged facts are used and the draft is
        consumed) or the invoice fields directly. The payee reference must already be recorded,
        the amount positive USD with at most two decimals, due_date on or after bill_date, the
        statement period ordered, bill_date not after the current local date, and the biller
        invoice number unused by another non-voided bill for the same payee (use revise_bill to
        reissue a bill). Nothing is scheduled or settled here.

        Args:
            draft_reference: Staged draft to issue; the invoice fields must then be omitted.
            payee_reference: Recorded payee reference; required without a draft.
            amount_due: USD amount the biller states; positive, at most 2 decimals.
            bill_date: Statement date, YYYY-MM-DD, not in the future.
            due_date: Due date, YYYY-MM-DD, on or after bill_date.
            statement_period_start: First day of the service period, inclusive, YYYY-MM-DD.
            statement_period_end: Last day of the service period, inclusive, YYYY-MM-DD.
            biller_invoice_number: The biller's own statement number; optional, checked for duplicates.
            memo: Optional treasurer note stored on this bill version.

        Returns:
            dict: the complete bill with ``bill_reference``, ``lineage_reference``,
            ``version_number`` 1, ``status`` RECORDED, ``sync_token`` 1, amount due, due date,
            statement period and ``biller_display_name``; on refusal an ``error`` object.
        """
        try:
            direct = {
                "payee_reference": payee_reference,
                "amount_due": amount_due,
                "bill_date": bill_date,
                "due_date": due_date,
                "statement_period_start": statement_period_start,
                "statement_period_end": statement_period_end,
                "biller_invoice_number": biller_invoice_number,
                "memo": memo,
            }
            supplied = {name: value for name, value in direct.items() if value is not None}
            if draft_reference is not None:
                if not isinstance(draft_reference, str) or draft_reference.strip() == "":
                    raise _Refusal("VALIDATION_ERROR", "draft_reference must not be blank.", "draft_reference")
                if supplied:
                    raise _Refusal(
                        "AMBIGUOUS_INPUT",
                        "Supply either draft_reference or the invoice fields, not both; received both "
                        f"draft_reference and {', '.join(sorted(supplied))}.",
                        sorted(supplied)[0],
                    )
                draft = self.config.drafts.get(draft_reference)
                if draft is None:
                    raise _Refusal(
                        "DRAFT_NOT_FOUND", f"No draft exists with reference {draft_reference}.", "draft_reference"
                    )
                source = {
                    "payee_reference": draft.payee_reference,
                    "amount_due": draft.amount_due,
                    "bill_date": draft.bill_date,
                    "due_date": draft.due_date,
                    "statement_period_start": draft.statement_period_start,
                    "statement_period_end": draft.statement_period_end,
                    "biller_invoice_number": draft.biller_invoice_number,
                    "memo": draft.memo,
                }
            else:
                for name in (
                    "payee_reference",
                    "amount_due",
                    "bill_date",
                    "due_date",
                    "statement_period_start",
                    "statement_period_end",
                ):
                    if direct[name] is None:
                        raise _Refusal(
                            "VALIDATION_ERROR",
                            f"{name} is required when no draft_reference is supplied.",
                            name,
                        )
                source = direct
            fields = self._validate_invoice(
                source["payee_reference"],
                source["amount_due"],
                source["bill_date"],
                source["due_date"],
                source["statement_period_start"],
                source["statement_period_end"],
                source["biller_invoice_number"],
                source["memo"],
            )
            duplicate = self._duplicate_invoice(fields["payee_reference"], fields["biller_invoice_number"])
            if duplicate is not None:
                raise _Refusal(
                    "DUPLICATE_BILLER_INVOICE_NUMBER",
                    f"Biller invoice number {fields['biller_invoice_number']} is already recorded on non-voided "
                    f"bill {duplicate.bill_reference} for payee {fields['payee_reference']}; use revise_bill to "
                    "reissue that bill.",
                    "biller_invoice_number",
                )
            candidate = MainModel(**self.config.model_dump())
            bill_reference = self._allocate(candidate, "bill")
            bill = Bill(
                bill_reference=bill_reference,
                lineage_reference=bill_reference,
                version_number=1,
                status="RECORDED",
                sync_token=1,
                recorded_at=self._now(),
                updated_at=self._now(),
                **fields,
            )
            event = BillVersionEvent(
                event_reference=self._allocate(candidate, "event"),
                event_type="RECORDED",
                bill_reference=bill_reference,
                lineage_reference=bill_reference,
                related_bill_reference=None,
                reason_code=None,
                note=None,
                changed_fields=[],
                recorded_at=self._now(),
            )
            candidate.bills[bill_reference] = bill
            candidate.events[event.event_reference] = event
            if draft_reference is not None:
                candidate.drafts.pop(draft_reference, None)
            self._install(candidate)
            return self._bill_dict(bill)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_bill(self, bill_reference: str) -> dict:
        """Read one bill version by reference, showing whether it is still the citable version.

        Superseded and voided versions remain readable indefinitely. BillDesk reports no
        payment state.

        Args:
            bill_reference: Bill reference to read, e.g. BILL-000101, from record_bill, revise_bill or list_bills.

        Returns:
            dict: ``bill`` with every bill field and ``biller_display_name``, plus ``current`` and
            ``current_bill_reference`` naming the live version of the lineage; on refusal an ``error`` object.
        """
        try:
            if not isinstance(bill_reference, str) or bill_reference.strip() == "":
                raise _Refusal("VALIDATION_ERROR", "bill_reference is required.", "bill_reference")
            bill = self.config.bills.get(bill_reference)
            if bill is None:
                raise _Refusal(
                    "BILL_NOT_FOUND", f"No bill exists with reference {bill_reference}.", "bill_reference"
                )
            current_reference = self._current_ref(bill.lineage_reference)
            return {
                "bill": self._bill_dict(bill),
                "current": bill.status == "RECORDED",
                "current_bill_reference": current_reference,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_bills(
        self,
        payee_reference: Optional[str] = None,
        status: Optional[Literal["RECORDED", "SUPERSEDED", "VOIDED"]] = None,
        bill_date_from: Optional[str] = None,
        bill_date_to: Optional[str] = None,
        due_date_from: Optional[str] = None,
        due_date_to: Optional[str] = None,
        statement_period_start_from: Optional[str] = None,
        statement_period_end_to: Optional[str] = None,
        include_history: bool = False,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Find recorded bills, defaulting to the citable current versions, ordered newest first.

        Read-only. With ``include_history`` false only RECORDED versions are returned; with true
        every version is returned and ``status`` may narrow it. Date bounds are inclusive, and the
        statement-period filters keep bills whose period overlaps the supplied window.

        Args:
            payee_reference: Restrict to bills attached to this payee reference.
            status: One of RECORDED, SUPERSEDED or VOIDED; only meaningful with include_history true.
            bill_date_from: Earliest bill_date, inclusive, YYYY-MM-DD.
            bill_date_to: Latest bill_date, inclusive, YYYY-MM-DD.
            due_date_from: Earliest due_date, inclusive, YYYY-MM-DD.
            due_date_to: Latest due_date, inclusive, YYYY-MM-DD.
            statement_period_start_from: Keep bills whose statement_period_end is on or after this date.
            statement_period_end_to: Keep bills whose statement_period_start is on or before this date.
            include_history: Include SUPERSEDED and VOIDED versions; default false.
            limit: Maximum rows to return, 1-100; default 25.
            offset: Rows to skip; default 0.

        Returns:
            dict: ``bills`` array of full bill rows with ``biller_display_name``, plus ``total``,
            ``limit`` and ``offset``; nothing matching returns an empty array with total 0.
        """
        try:
            page = self._page(limit, offset)
            if payee_reference is not None and not isinstance(payee_reference, str):
                raise _Refusal("VALIDATION_ERROR", "payee_reference must be a string when supplied.", "payee_reference")
            if status is not None and status not in ("RECORDED", "SUPERSEDED", "VOIDED"):
                raise _Refusal(
                    "VALIDATION_ERROR", "status must be one of RECORDED, SUPERSEDED or VOIDED.", "status"
                )
            if not isinstance(include_history, bool):
                raise _Refusal("VALIDATION_ERROR", "include_history must be a boolean.", "include_history")
            bounds = {}
            for name, value in (
                ("bill_date_from", bill_date_from),
                ("bill_date_to", bill_date_to),
                ("due_date_from", due_date_from),
                ("due_date_to", due_date_to),
                ("statement_period_start_from", statement_period_start_from),
                ("statement_period_end_to", statement_period_end_to),
            ):
                bounds[name] = None if value is None else self._parse_date(value, name).isoformat()
            for low, high, label in (
                ("bill_date_from", "bill_date_to", "bill_date"),
                ("due_date_from", "due_date_to", "due_date"),
            ):
                if bounds[low] is not None and bounds[high] is not None and bounds[low] > bounds[high]:
                    raise _Refusal(
                        "INVALID_DATE_RANGE",
                        f"{low} {bounds[low]} is later than {high} {bounds[high]}.",
                        low,
                    )
            rows = []
            for bill in sorted(
                self.config.bills.values(), key=lambda b: (b.recorded_at, b.bill_reference), reverse=True
            ):
                if payee_reference is not None and bill.payee_reference != payee_reference:
                    continue
                if not include_history and bill.status != "RECORDED":
                    continue
                if status is not None and bill.status != status:
                    continue
                if bounds["bill_date_from"] is not None and bill.bill_date < bounds["bill_date_from"]:
                    continue
                if bounds["bill_date_to"] is not None and bill.bill_date > bounds["bill_date_to"]:
                    continue
                if bounds["due_date_from"] is not None and bill.due_date < bounds["due_date_from"]:
                    continue
                if bounds["due_date_to"] is not None and bill.due_date > bounds["due_date_to"]:
                    continue
                if (
                    bounds["statement_period_start_from"] is not None
                    and bill.statement_period_end < bounds["statement_period_start_from"]
                ):
                    continue
                if (
                    bounds["statement_period_end_to"] is not None
                    and bill.statement_period_start > bounds["statement_period_end_to"]
                ):
                    continue
                rows.append(self._bill_dict(bill))
            window = rows[page["offset"] : page["offset"] + page["limit"]]
            return {
                "bills": window,
                "total": len(rows),
                "limit": page["limit"],
                "offset": page["offset"],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def correct_bill(
        self,
        bill_reference: str,
        sync_token: int,
        reason_code: CorrectionReasonCode,
        note: Optional[str] = None,
        payee_reference: Optional[str] = None,
        biller_invoice_number: Optional[str] = None,
        bill_date: Optional[str] = None,
        statement_period_start: Optional[str] = None,
        statement_period_end: Optional[str] = None,
        memo: Optional[str] = None,
        amount_due: Optional[float] = None,
        due_date: Optional[str] = None,
    ) -> dict:
        """Repair mis-keyed descriptive facts on the current bill version under the same reference.

        Only biller_invoice_number, bill_date, statement period, memo and payee_reference may
        change; amount_due and due_date are biller facts reachable only through revise_bill and
        are refused here. Omitted arguments keep their stored values, and an empty string clears
        biller_invoice_number or memo. The version must be the current RECORDED one and
        sync_token must match the token last read.

        Args:
            bill_reference: Current bill version to correct, e.g. BILL-000101.
            sync_token: The sync_token last read for this version; stale values are refused.
            reason_code: KEYING_ERROR, BILLER_CORRECTION, PERIOD_CORRECTION or PAYEE_REFERENCE_CORRECTION.
            note: Optional explanation stored on the audit event.
            payee_reference: Replacement recorded payee reference when the wrong payee was selected.
            biller_invoice_number: Replacement biller statement number; an empty string clears it.
            bill_date: Replacement statement date, YYYY-MM-DD, not in the future.
            statement_period_start: Replacement first day of the service period, YYYY-MM-DD.
            statement_period_end: Replacement last day of the service period, YYYY-MM-DD.
            memo: Replacement note; an empty string clears it.
            amount_due: Refused if supplied; use revise_bill for a changed biller amount.
            due_date: Refused if supplied; use revise_bill for a changed biller due date.

        Returns:
            dict: ``bill`` with the corrected version, plus ``current``,
            ``current_bill_reference`` and a ``correction`` object holding ``reason_code`` and
            ``changed_fields``; on refusal an ``error`` object with ``code``, ``message``, ``field``.
        """
        try:
            bill = self._lookup_bill(bill_reference)
            if bill.status == "VOIDED":
                raise _Refusal(
                    "BILL_VOIDED",
                    f"Bill {bill.bill_reference} is voided and cannot be corrected.",
                    "bill_reference",
                )
            if bill.status == "SUPERSEDED":
                raise _Refusal(
                    "BILL_SUPERSEDED",
                    f"Bill {bill.bill_reference} is superseded by {bill.superseded_by_bill_reference}; "
                    "correct the current version of the lineage instead.",
                    "bill_reference",
                )
            self._require_token(sync_token, bill)
            for name, value in (("amount_due", amount_due), ("due_date", due_date)):
                if value is not None:
                    raise _Refusal(
                        "BILLER_FACT_IMMUTABLE",
                        f"{name} is a biller fact; record the reissued statement with revise_bill instead of "
                        "correcting it.",
                        name,
                    )
            if reason_code not in CORRECTION_REASON_CODES:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "reason_code must be one of KEYING_ERROR, BILLER_CORRECTION, PERIOD_CORRECTION or "
                    "PAYEE_REFERENCE_CORRECTION.",
                    "reason_code",
                )
            prior = {
                "payee_reference": bill.payee_reference,
                "biller_invoice_number": bill.biller_invoice_number,
                "bill_date": bill.bill_date,
                "statement_period_start": bill.statement_period_start,
                "statement_period_end": bill.statement_period_end,
                "memo": bill.memo,
            }
            updated = dict(prior)
            if payee_reference is not None:
                if not isinstance(payee_reference, str) or payee_reference.strip() == "":
                    raise _Refusal(
                        "VALIDATION_ERROR", "payee_reference must be a non-blank string.", "payee_reference"
                    )
                if payee_reference not in self.config.payee_references:
                    raise _Refusal(
                        "PAYEE_REFERENCE_NOT_FOUND",
                        f"Payee reference {payee_reference} is not recorded in BillDesk; record it first.",
                        "payee_reference",
                    )
                updated["payee_reference"] = payee_reference
            if biller_invoice_number is not None:
                updated["biller_invoice_number"] = self._clean_optional(biller_invoice_number, "biller_invoice_number")
            if memo is not None:
                updated["memo"] = self._clean_optional(memo, "memo")
            if bill_date is not None:
                parsed_bill_date = self._parse_date(bill_date, "bill_date")
                today = self._local_today()
                if parsed_bill_date > today:
                    raise _Refusal(
                        "FUTURE_BILL_DATE",
                        f"bill_date {bill_date} is later than the current local date {today.isoformat()}.",
                        "bill_date",
                    )
                updated["bill_date"] = parsed_bill_date.isoformat()
            if statement_period_start is not None:
                updated["statement_period_start"] = self._parse_date(
                    statement_period_start, "statement_period_start"
                ).isoformat()
            if statement_period_end is not None:
                updated["statement_period_end"] = self._parse_date(
                    statement_period_end, "statement_period_end"
                ).isoformat()
            if updated["bill_date"] > bill.due_date:
                raise _Refusal(
                    "INVALID_DATE_ORDER",
                    f"bill_date {updated['bill_date']} is later than the unchanged due_date {bill.due_date}; "
                    "a due date change goes through revise_bill.",
                    "bill_date",
                )
            if updated["statement_period_end"] < updated["statement_period_start"]:
                raise _Refusal(
                    "INVALID_PERIOD",
                    f"statement_period_end {updated['statement_period_end']} is earlier than "
                    f"statement_period_start {updated['statement_period_start']}.",
                    "statement_period_end",
                )
            duplicate = self._duplicate_invoice(
                updated["payee_reference"], updated["biller_invoice_number"], exclude_lineage=bill.lineage_reference
            )
            if duplicate is not None:
                raise _Refusal(
                    "DUPLICATE_BILLER_INVOICE_NUMBER",
                    f"Biller invoice number {updated['biller_invoice_number']} is already recorded on non-voided "
                    f"bill {duplicate.bill_reference} for payee {updated['payee_reference']}.",
                    "biller_invoice_number",
                )
            changes = self._changed_fields(prior, updated, list(prior.keys()))
            if not changes:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "No descriptive field changed; supply at least one different value to correct.",
                    "bill_reference",
                )
            corrected = bill.model_copy(
                update={
                    "sync_token": bill.sync_token + 1,
                    "updated_at": self._now(),
                    **updated,
                }
            )
            candidate = MainModel(**self.config.model_dump())
            event = BillVersionEvent(
                event_reference=self._allocate(candidate, "event"),
                event_type="CORRECTED",
                bill_reference=bill.bill_reference,
                lineage_reference=bill.lineage_reference,
                related_bill_reference=None,
                reason_code=reason_code,
                note=self._clean_optional(note, "note"),
                changed_fields=[ChangedField(**change) for change in changes],
                recorded_at=self._now(),
            )
            candidate.bills[bill.bill_reference] = corrected
            candidate.events[event.event_reference] = event
            self._install(candidate)
            return {
                "bill": self._bill_dict(corrected),
                "current": True,
                "current_bill_reference": self._current_ref(corrected.lineage_reference),
                "correction": {"reason_code": reason_code, "changed_fields": changes},
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def revise_bill(
        self,
        bill_reference: str,
        sync_token: int,
        amount_due: float,
        reason_code: CorrectionReasonCode,
        note: Optional[str] = None,
        due_date: Optional[str] = None,
        bill_date: Optional[str] = None,
        biller_invoice_number: Optional[str] = None,
        statement_period_start: Optional[str] = None,
        statement_period_end: Optional[str] = None,
        memo: Optional[str] = None,
    ) -> dict:
        """Record the biller's reissued statement, issuing a new bill_reference for the new amount.

        The prior version becomes SUPERSEDED with its amount due, due date and reference
        untouched, so a payment already settled against it still matches. Omitted facts are
        inherited from the prior version. The prior version must be the current RECORDED one and
        sync_token must match the token last read.

        Args:
            bill_reference: Current version being reissued, e.g. BILL-000101.
            sync_token: The sync_token last read for that version; stale values are refused.
            amount_due: Reissued USD amount the biller now states; positive, at most 2 decimals.
            reason_code: BILLER_CORRECTION when the biller reissued, KEYING_ERROR when keyed wrong.
            note: Optional explanation stored on the revision event.
            due_date: Replacement due date, YYYY-MM-DD; inherited from the prior version when omitted.
            bill_date: Replacement statement date, YYYY-MM-DD; inherited when omitted.
            biller_invoice_number: New biller statement number when the reissue carries one; inherited when omitted.
            statement_period_start: Replacement period start, YYYY-MM-DD; inherited when omitted.
            statement_period_end: Replacement period end, YYYY-MM-DD; inherited when omitted.
            memo: Note for the new version; inherited when omitted.

        Returns:
            dict: ``bill`` (the new RECORDED version at version_number + 1) with its new
            ``bill_reference``, plus ``superseded_bill_reference`` and ``previous_amount_due``;
            on refusal an ``error`` object with ``code``, ``message``, ``field``.
        """
        try:
            bill = self._lookup_bill(bill_reference)
            if bill.status == "VOIDED":
                raise _Refusal(
                    "BILL_VOIDED",
                    f"Bill {bill.bill_reference} is voided and cannot be revised.",
                    "bill_reference",
                )
            if bill.status == "SUPERSEDED":
                raise _Refusal(
                    "BILL_SUPERSEDED",
                    f"Bill {bill.bill_reference} is superseded by {bill.superseded_by_bill_reference}; "
                    "revise the current version of the lineage instead.",
                    "bill_reference",
                )
            self._require_token(sync_token, bill)
            if reason_code not in CORRECTION_REASON_CODES:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "reason_code must be one of KEYING_ERROR, BILLER_CORRECTION, PERIOD_CORRECTION or "
                    "PAYEE_REFERENCE_CORRECTION.",
                    "reason_code",
                )
            fields = self._validate_invoice(
                bill.payee_reference,
                amount_due,
                bill.bill_date if bill_date is None else bill_date,
                bill.due_date if due_date is None else due_date,
                bill.statement_period_start if statement_period_start is None else statement_period_start,
                bill.statement_period_end if statement_period_end is None else statement_period_end,
                bill.biller_invoice_number if biller_invoice_number is None else biller_invoice_number,
                bill.memo if memo is None else memo,
            )
            duplicate = self._duplicate_invoice(
                fields["payee_reference"], fields["biller_invoice_number"], exclude_lineage=bill.lineage_reference
            )
            if duplicate is not None:
                raise _Refusal(
                    "DUPLICATE_BILLER_INVOICE_NUMBER",
                    f"Biller invoice number {fields['biller_invoice_number']} is already recorded on non-voided "
                    f"bill {duplicate.bill_reference} for payee {fields['payee_reference']}.",
                    "biller_invoice_number",
                )
            prior_facts = {
                "amount_due": bill.amount_due,
                "bill_date": bill.bill_date,
                "due_date": bill.due_date,
                "biller_invoice_number": bill.biller_invoice_number,
                "statement_period_start": bill.statement_period_start,
                "statement_period_end": bill.statement_period_end,
                "memo": bill.memo,
            }
            candidate = MainModel(**self.config.model_dump())
            new_reference = self._allocate(candidate, "bill")
            revised = Bill(
                bill_reference=new_reference,
                lineage_reference=bill.lineage_reference,
                version_number=bill.version_number + 1,
                status="RECORDED",
                sync_token=1,
                supersedes_bill_reference=bill.bill_reference,
                superseded_by_bill_reference=None,
                recorded_at=self._now(),
                updated_at=self._now(),
                **fields,
            )
            superseded = bill.model_copy(
                update={
                    "status": "SUPERSEDED",
                    "superseded_by_bill_reference": new_reference,
                    "sync_token": bill.sync_token + 1,
                    "updated_at": self._now(),
                }
            )
            changes = self._changed_fields(prior_facts, fields, list(prior_facts.keys()))
            changes.append(
                {"field": "status", "prior_value": "RECORDED", "new_value": "SUPERSEDED"}
            )
            event = BillVersionEvent(
                event_reference=self._allocate(candidate, "event"),
                event_type="REVISED",
                bill_reference=new_reference,
                lineage_reference=bill.lineage_reference,
                related_bill_reference=bill.bill_reference,
                reason_code=reason_code,
                note=self._clean_optional(note, "note"),
                changed_fields=[ChangedField(**change) for change in changes],
                recorded_at=self._now(),
            )
            candidate.bills[bill.bill_reference] = superseded
            candidate.bills[new_reference] = revised
            candidate.events[event.event_reference] = event
            self._install(candidate)
            return {
                "bill": self._bill_dict(revised),
                "superseded_bill_reference": bill.bill_reference,
                "previous_amount_due": bill.amount_due,
            }
        except _Refusal as refusal:
            return refusal.payload

    def _lookup_bill(self, bill_reference: object) -> Bill:
        if not isinstance(bill_reference, str) or bill_reference.strip() == "":
            raise _Refusal("VALIDATION_ERROR", "bill_reference is required.", "bill_reference")
        bill = self.config.bills.get(bill_reference)
        if bill is None:
            raise _Refusal("BILL_NOT_FOUND", f"No bill exists with reference {bill_reference}.", "bill_reference")
        return bill

    def _lineage_versions(self, lineage_reference: str) -> List[Bill]:
        return sorted(
            (bill for bill in self.config.bills.values() if bill.lineage_reference == lineage_reference),
            key=lambda b: b.version_number,
        )

    @tool
    def void_bill(
        self,
        bill_reference: str,
        sync_token: int,
        void_reason_code: VoidReasonCode,
        void_note: str,
    ) -> dict:
        """Terminally retire a bill recorded in error, duplicated or cancelled by the biller.

        The target must be the current RECORDED version and sync_token must match the token last
        read. The record is never deleted: its reference, amount due and due date stay readable.
        No replacement reference is issued, a predecessor is not revived, and a second void is
        refused.

        Args:
            bill_reference: Current bill version to void, e.g. BILL-000101.
            sync_token: The sync_token last read for this version; stale values are refused.
            void_reason_code: DUPLICATE_BILL, RECORDED_IN_ERROR, BILLER_CANCELLED, BILLER_REISSUED or WRONG_PAYEE.
            void_note: Required treasurer explanation retained with the voided record.

        Returns:
            dict: ``bill`` with ``status`` VOIDED, ``voided_at``, ``void_reason_code`` and
            ``void_note``, plus ``current`` false and ``current_bill_reference`` null; on refusal
            an ``error`` object with ``code``, ``message``, ``field``.
        """
        try:
            bill = self._lookup_bill(bill_reference)
            if bill.status == "VOIDED":
                raise _Refusal(
                    "BILL_ALREADY_VOIDED",
                    f"Bill {bill.bill_reference} was already voided on {bill.voided_at}.",
                    "bill_reference",
                )
            if bill.status == "SUPERSEDED":
                raise _Refusal(
                    "BILL_SUPERSEDED",
                    f"Bill {bill.bill_reference} is superseded by {bill.superseded_by_bill_reference} and cannot be "
                    "voided; void the current version of the lineage instead.",
                    "bill_reference",
                )
            self._require_token(sync_token, bill)
            if void_reason_code not in VOID_REASON_CODES:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "void_reason_code must be one of DUPLICATE_BILL, RECORDED_IN_ERROR, BILLER_CANCELLED, "
                    "BILLER_REISSUED or WRONG_PAYEE.",
                    "void_reason_code",
                )
            if not isinstance(void_note, str) or void_note.strip() == "":
                raise _Refusal(
                    "VALIDATION_ERROR", "void_note is required and must not be blank.", "void_note"
                )
            now = self._now()
            voided = bill.model_copy(
                update={
                    "status": "VOIDED",
                    "voided_at": now,
                    "void_reason_code": void_reason_code,
                    "void_note": void_note,
                    "sync_token": bill.sync_token + 1,
                    "updated_at": now,
                }
            )
            candidate = MainModel(**self.config.model_dump())
            event = BillVersionEvent(
                event_reference=self._allocate(candidate, "event"),
                event_type="VOIDED",
                bill_reference=bill.bill_reference,
                lineage_reference=bill.lineage_reference,
                related_bill_reference=None,
                reason_code=void_reason_code,
                note=void_note,
                changed_fields=[
                    ChangedField(field="status", prior_value="RECORDED", new_value="VOIDED"),
                    ChangedField(field="void_reason_code", prior_value=None, new_value=void_reason_code),
                ],
                recorded_at=now,
            )
            candidate.bills[bill.bill_reference] = voided
            candidate.events[event.event_reference] = event
            self._install(candidate)
            return {
                "bill": self._bill_dict(voided),
                "current": False,
                "current_bill_reference": self._current_ref(voided.lineage_reference),
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_bill_versions(self, bill_reference: str) -> dict:
        """Show every version of one bill lineage in order with its status and references.

        Read-only and unpaginated. Use it to tell which bill_reference is current after a reissue.

        Args:
            bill_reference: Any version reference in the lineage, e.g. BILL-000101 or BILL-000118.

        Returns:
            dict: ``lineage_reference``, ``current_bill_reference`` (null when no version is
            RECORDED) and ``versions`` ordered by version_number with each version's facts, status
            and ``current`` flag; on refusal an ``error`` object.
        """
        try:
            bill = self._lookup_bill(bill_reference)
            versions = self._lineage_versions(bill.lineage_reference)
            current_reference = self._current_ref(bill.lineage_reference)
            rows = []
            for version in versions:
                rows.append(
                    {
                        "bill_reference": version.bill_reference,
                        "version_number": version.version_number,
                        "status": version.status,
                        "amount_due": version.amount_due,
                        "currency": version.currency,
                        "bill_date": version.bill_date,
                        "due_date": version.due_date,
                        "statement_period_start": version.statement_period_start,
                        "statement_period_end": version.statement_period_end,
                        "biller_invoice_number": version.biller_invoice_number,
                        "payee_reference": version.payee_reference,
                        "biller_display_name": self._biller_name(version.payee_reference),
                        "supersedes_bill_reference": version.supersedes_bill_reference,
                        "superseded_by_bill_reference": version.superseded_by_bill_reference,
                        "void_reason_code": version.void_reason_code,
                        "voided_at": version.voided_at,
                        "sync_token": version.sync_token,
                        "recorded_at": version.recorded_at,
                        "current": version.bill_reference == current_reference,
                    }
                )
            return {
                "lineage_reference": bill.lineage_reference,
                "current_bill_reference": current_reference,
                "versions": rows,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_bill_events(self, bill_reference: str) -> dict:
        """Read the append-only history of one bill lineage, oldest event first.

        Read-only. Explains a corrected date, period, payee reference, reissue or void after the
        bill shows only current values.

        Args:
            bill_reference: Any version reference in the lineage whose audit history is wanted.

        Returns:
            dict: ``lineage_reference``, ``events`` with ``event_reference``, ``event_type``,
            ``bill_reference``, ``related_bill_reference``, ``reason_code``, ``note``,
            ``changed_fields`` and ``recorded_at``, plus ``total``; on refusal an ``error`` object.
        """
        try:
            bill = self._lookup_bill(bill_reference)
            events = sorted(
                (
                    event
                    for event in self.config.events.values()
                    if event.lineage_reference == bill.lineage_reference
                ),
                key=lambda e: (e.recorded_at, e.event_reference),
            )
            rows = []
            for event in events:
                row = self._event_dict(event)
                row["lineage_reference"] = event.lineage_reference
                rows.append(row)
            return {
                "lineage_reference": bill.lineage_reference,
                "events": rows,
                "total": len(rows),
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def check_bill_reference(self, bill_reference: str) -> dict:
        """Resolve a bill reference for a downstream caller such as payment scheduling.

        Read-only. Reports existence, whether the version is still the citable current one, and
        the amount due and due date it carries. SUPERSEDED and VOIDED versions resolve with
        ``current`` false; drafts and unknown references return ``resolvable`` false without an
        error. No audit trail is exposed and no payment state is implied.

        Args:
            bill_reference: Bill reference to validate, e.g. BILL-000101, or a draft reference such as DRAFT-000003.

        Returns:
            dict: ``resolvable``, ``bill_reference``, ``status``, ``current``,
            ``current_bill_reference``, ``payee_reference``, ``biller_display_name``,
            ``amount_due``, ``currency`` and ``due_date``; a non-resolvable reference returns
            ``resolvable`` false with a ``reason``.
        """
        if not isinstance(bill_reference, str) or bill_reference.strip() == "":
            return {
                "resolvable": False,
                "bill_reference": bill_reference if isinstance(bill_reference, str) else None,
                "status": None,
                "current": False,
                "current_bill_reference": None,
                "reason": "NOT_FOUND",
            }
        bill = self.config.bills.get(bill_reference)
        if bill is None:
            reason = "DRAFT_REFERENCE_IS_NOT_A_BILL" if bill_reference in self.config.drafts else "NOT_FOUND"
            return {
                "resolvable": False,
                "bill_reference": bill_reference,
                "status": None,
                "current": False,
                "current_bill_reference": None,
                "reason": reason,
            }
        current_reference = self._current_ref(bill.lineage_reference)
        return {
            "resolvable": True,
            "bill_reference": bill.bill_reference,
            "status": bill.status,
            "current": bill.bill_reference == current_reference,
            "current_bill_reference": current_reference,
            "payee_reference": bill.payee_reference,
            "biller_display_name": self._biller_name(bill.payee_reference),
            "amount_due": bill.amount_due,
            "currency": bill.currency,
            "due_date": bill.due_date,
        }

    def _event_dict(self, event: BillVersionEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "event_type": event.event_type,
            "bill_reference": event.bill_reference,
            "related_bill_reference": event.related_bill_reference,
            "reason_code": event.reason_code,
            "note": event.note,
            "changed_fields": [change.model_dump() for change in event.changed_fields],
            "recorded_at": event.recorded_at,
        }


DATABASE_SCHEMA = [PayeeReferenceRecord, ChangedField, BillDraft, Bill, BillVersionEvent, MainModel]
TOOL_CLASS = BillDesk

"""PayoutBook: Harlow Foods' reimbursement payment ledger (Ithaca, New York).

The reimbursement accountant mirrors ReviewDesk determinations as the only basis
for paying, checks prior payments per employee and service date, schedules USD
payouts on Thursday runs, releases them to mint the payment reference and value
date, and handles returns, reissues and overpayment recoveries.
"""

from __future__ import annotations

import calendar as _calendar
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from zoneinfo import ZoneInfo

from src.utils.decorator import tool

_MONEY_RE = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.[0-9]{1,2})?$")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TZ_NAME = "America/New_York"
RUN_WEEKDAY = "THURSDAY"
CUT_OFF_LOCAL = "15:00"
CURRENCY = "USD"
PLAN_CODE = "FSA-HLTH"
OPENING_TIME = "2026-07-20T14:00:00+00:00"

HOLIDAYS: Dict[str, str] = {
    "2026-01-01": "New Year's Day",
    "2026-05-25": "Memorial Day",
    "2026-06-19": "Juneteenth National Independence Day",
    "2026-07-03": "Independence Day (observed)",
    "2026-09-07": "Labor Day",
    "2026-10-12": "Columbus Day",
    "2026-11-11": "Veterans Day",
    "2026-11-26": "Thanksgiving Day",
    "2026-12-25": "Christmas Day",
}

PAYMENT_STATES = ["SCHEDULED", "POSTED", "RETURNED", "REISSUED", "CANCELLED"]
RECOVERY_STATES = [
    "RECOVERY_PENDING",
    "OFFSET_APPLIED",
    "EMPLOYEE_REPAYMENT_REQUESTED",
    "WRITTEN_OFF",
]
RETURN_CODES = ["R01", "R02", "R03"]

ZERO = "0.00"


def _money(value: Decimal) -> str:
    return str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _dec(text: str) -> Decimal:
    return Decimal(text)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class DeterminationRecord(BaseModel):
    determination_reference: str
    determination_version: int = Field(ge=1)
    supersedes_version: Optional[int] = None
    superseded_by_determination_version: Optional[int] = None
    claim_reference: str
    employee_number: str
    employee_display_name: str
    plan_year: int
    plan_code: str
    service_date: str
    provider_name: str
    billed_amount_usd: str
    card_total_posted_usd: str
    prior_reimbursement_usd: str
    ceiling_amount_usd: str
    within_ceiling: bool
    outcome: Literal["APPROVED", "PARTIAL", "DENIED"]
    approved_amount_usd: str
    employee_review_deadline: str
    currency: str = CURRENCY
    issued_at: str
    standing: Literal["STANDING", "SUPERSEDED", "WITHDRAWN"] = "STANDING"
    standing_changed_at: Optional[str] = None
    standing_reason_code: Optional[str] = None
    overpayment_exposure_usd: str = ZERO
    recorded_at: str


class PayeeDestination(BaseModel):
    destination_reference: str
    employee_number: str
    payment_method: Literal["DIRECT_DEPOSIT", "CHECK"]
    bank_name: str
    account_holder_name: str
    account_last4: Optional[str] = None
    status: Literal["ACTIVE", "UNVERIFIED", "CLOSED", "SUPERSEDED"] = "UNVERIFIED"
    verified_at: Optional[str] = None
    registered_at: str
    supersedes_destination_reference: Optional[str] = None


class PriorPaymentSnapshot(BaseModel):
    payment_reference: Optional[str] = None
    entry_reference: str
    state: str
    amount_usd: str
    net_amount_usd: str
    run_date: str
    payment_date: Optional[str] = None


class PriorPaymentExcluded(BaseModel):
    payment_reference: Optional[str] = None
    entry_reference: str
    state: str
    reason: str


class PriorPaymentRead(BaseModel):
    read_reference: str
    employee_number: str
    service_date: str
    read_at: str
    finding: Literal["NO_PRIOR_PAYMENT", "PRIOR_PAYMENT_FOUND"]
    counted_count: int = 0
    counted_total_usd: str = ZERO
    payments: List[PriorPaymentSnapshot] = Field(default_factory=list)
    excluded: List[PriorPaymentExcluded] = Field(default_factory=list)
    currency: str = CURRENCY


class PaymentEvent(BaseModel):
    occurred_at: str
    local_date: str
    event: str
    detail: str


class ReimbursementPayment(BaseModel):
    entry_reference: str
    payment_reference: Optional[str] = None
    determination_reference: str
    determination_version: int
    claim_reference: str
    employee_number: str
    employee_display_name: str
    service_date: str
    plan_code: str
    amount_usd: str
    prior_paid_offset_usd: str = ZERO
    recovery_offset_usd: str = ZERO
    offset_applied_usd: str = ZERO
    net_amount_usd: str
    currency: str = CURRENCY
    payment_method: Literal["DIRECT_DEPOSIT", "CHECK"]
    destination_reference: Optional[str] = None
    account_last4: Optional[str] = None
    prior_payment_read_reference: Optional[str] = None
    recovery_reference: Optional[str] = None
    run_date: str
    payment_date: Optional[str] = None
    state: Literal[
        "SCHEDULED", "POSTED", "RETURNED", "REISSUED", "CANCELLED"
    ] = "SCHEDULED"
    scheduled_at: str
    released_at: Optional[str] = None
    posted_at: Optional[str] = None
    cancelled_at: Optional[str] = None
    cancel_reason_code: Optional[str] = None
    return_code: Optional[str] = None
    returned_at: Optional[str] = None
    replaces_payment_reference: Optional[str] = None
    replaced_by_payment_reference: Optional[str] = None
    history: List[PaymentEvent] = Field(default_factory=list)


class RecoveryAdjustment(BaseModel):
    recovery_reference: str
    employee_number: str
    claim_reference: str
    service_date: str
    determination_reference: str
    determination_version: int
    overpaid_payment_reference: str
    amount_usd: str
    disposition: Literal[
        "OFFSET_FUTURE_PAYMENT",
        "EMPLOYEE_REPAYMENT_REQUESTED",
        "WRITTEN_OFF",
    ]
    state: Literal[
        "RECOVERY_PENDING",
        "OFFSET_APPLIED",
        "EMPLOYEE_REPAYMENT_REQUESTED",
        "WRITTEN_OFF",
    ]
    offsets_payment_reference: Optional[str] = None
    recorded_at: str
    offset_applied_at: Optional[str] = None
    offset_released_at: Optional[str] = None


class EmployeeRef(BaseModel):
    employee_number: str
    display_name: str


def _opening_destinations() -> Dict[str, PayeeDestination]:
    row = PayeeDestination(
        destination_reference="PAYD-2026-0001",
        employee_number="2481",
        payment_method="DIRECT_DEPOSIT",
        bank_name="Tompkins Community Bank",
        account_holder_name="Elena Marsh",
        account_last4="4417",
        status="ACTIVE",
        verified_at="2026-01-05T14:00:00Z",
        registered_at="2026-01-05T14:00:00Z",
    )
    return {row.destination_reference: row}


def _opening_employees() -> Dict[str, EmployeeRef]:
    row = EmployeeRef(employee_number="2481", display_name="Elena Marsh")
    return {row.employee_number: row}


class MainModel(BaseModel):
    current_time: str = OPENING_TIME
    determinations: Dict[str, DeterminationRecord] = Field(default_factory=dict)
    destinations: Dict[str, PayeeDestination] = Field(
        default_factory=_opening_destinations
    )
    prior_payment_reads: Dict[str, PriorPaymentRead] = Field(default_factory=dict)
    payments: Dict[str, ReimbursementPayment] = Field(default_factory=dict)
    recoveries: Dict[str, RecoveryAdjustment] = Field(default_factory=dict)
    employees: Dict[str, EmployeeRef] = Field(default_factory=_opening_employees)


DATABASE_SCHEMA = [
    DeterminationRecord,
    PayeeDestination,
    PriorPaymentSnapshot,
    PriorPaymentExcluded,
    PriorPaymentRead,
    PaymentEvent,
    ReimbursementPayment,
    RecoveryAdjustment,
    EmployeeRef,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/employees",
        "/destinations",
        "/determinations",
        "/prior_payment_reads",
        "/payments",
        "/recoveries",
    ],
    "advance": [],
    "protected": [
        "/determinations/*/determination_reference",
        "/determinations/*/determination_version",
        "/determinations/*/claim_reference",
        "/payments/*/entry_reference",
        "/payments/*/payment_reference",
        "/payments/*/history",
        "/destinations/*/destination_reference",
        "/recoveries/*/recovery_reference",
        "/prior_payment_reads/*/read_reference",
    ],
    "collections": {
        "/employees": {"key": "employee_number"},
        "/destinations": {"key": "destination_reference"},
        "/prior_payment_reads": {"key": "read_reference"},
        "/payments": {"key": "entry_reference"},
        "/recoveries": {"key": "recovery_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits."""
    # Money already posted is historical fact: committed payment rows cannot be
    # rewritten in a way that changes the amount, state or links of a posted item.
    before_pays = before.get("payments", {}) or {}
    after_pays = after.get("payments", {}) or {}
    for key, row in after_pays.items():
        prior = before_pays.get(key)
        if prior is None:
            continue
        if prior.get("state") in ("POSTED", "RETURNED", "REISSUED"):
            for fld in (
                "amount_usd",
                "net_amount_usd",
                "payment_reference",
                "payment_date",
                "state",
                "employee_number",
                "service_date",
            ):
                if prior.get(fld) != row.get(fld):
                    raise ValueError(
                        f"payment {key} is already settled; field {fld} cannot be "
                        f"changed from {prior.get(fld)!r} to {row.get(fld)!r}"
                    )
    # A payment must reference a mirrored determination version.
    dets = after.get("determinations", {}) or {}
    for key, row in after_pays.items():
        ref = row.get("determination_reference")
        ver = row.get("determination_version")
        target = dets.get(f"{ref}@{ver}")
        if target is None:
            raise ValueError(
                f"payment {key} cites determination {ref} version {ver} which is "
                f"not mirrored; mirror it as {ref}@{ver} first"
            )
    # Recovery offsets must point at an existing payment.
    for key, row in (after.get("recoveries", {}) or {}).items():
        over = row.get("overpaid_payment_reference")
        if over and not any(
            p.get("payment_reference") == over for p in after_pays.values()
        ):
            raise ValueError(
                f"recovery {key} names overpaid payment {over} which is not in the "
                f"ledger; add that payment row first"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PayoutBook:
    """Reimbursement payment ledger for Harlow Foods' benefits office."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- clock helpers ------------------------------------------------------
    def _now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time)

    @staticmethod
    def _utc(moment: datetime) -> str:
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _now_iso(self) -> str:
        return self._utc(self._now())

    @staticmethod
    def _local(moment: datetime) -> datetime:
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(ZoneInfo(TZ_NAME))

    def _local_date(self, moment: Optional[datetime] = None) -> str:
        return self._local(moment or self._now()).date().isoformat()

    def _local_hm(self, moment: Optional[datetime] = None) -> str:
        return self._local(moment or self._now()).strftime("%H:%M")

    def _cutoff_passed(self, run_date: str) -> bool:
        today = self._local_date()
        if run_date < today:
            return True
        if run_date > today:
            return False
        return self._local_hm() >= CUT_OFF_LOCAL

    # -- validation helpers -------------------------------------------------
    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        err: Dict[str, str] = {"code": code, "message": message}
        if field:
            err["field"] = field
        return {"success": False, "error": err}

    @staticmethod
    def _parse_date(text: object) -> Optional[date]:
        if not isinstance(text, str):
            return None
        try:
            parsed = date.fromisoformat(text)
        except ValueError:
            return None
        if parsed.isoformat() != text:
            return None
        return parsed

    @staticmethod
    def _parse_instant(text: object) -> Optional[datetime]:
        if not isinstance(text, str):
            return None
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    @staticmethod
    def _parse_money(text: object) -> Optional[Decimal]:
        if not isinstance(text, str) or _MONEY_RE.match(text) is None:
            return None
        try:
            value = Decimal(text)
        except InvalidOperation:
            return None
        if not value.is_finite() or value < 0:
            return None
        return value.quantize(Decimal("0.01"))

    @staticmethod
    def _parse_int(value: object) -> Optional[int]:
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return value

    def _run_date_error(self, run_date: object) -> Optional[dict]:
        parsed = self._parse_date(run_date)
        if parsed is None:
            return self._err(
                "INVALID_DATE",
                f"run_date must be a YYYY-MM-DD calendar date, not {run_date!r}",
                "run_date",
            )
        text = str(run_date)
        if parsed.weekday() != 3:
            return self._err(
                "RUN_DATE_NOT_A_RUN_DAY",
                f"{text} is a {_calendar.day_name[parsed.weekday()]}; payments run "
                f"on Thursdays",
                "run_date",
            )
        if text in HOLIDAYS:
            return self._err(
                "RUN_DATE_NOT_A_RUN_DAY",
                f"{text} is a US federal holiday ({HOLIDAYS[text]}); payments do not "
                f"run that day",
                "run_date",
            )
        if text < self._local_date():
            return self._err(
                "RUN_DATE_IN_PAST",
                f"run_date {text} is before today {self._local_date()} in "
                f"America/New_York",
                "run_date",
            )
        return None

    def _next_run_date(self, after: Optional[str] = None) -> str:
        start = self._parse_date(after) if after else self._parse_date(
            self._local_date()
        )
        assert start is not None
        candidate = start
        for _ in range(0, 400):
            if candidate.weekday() == 3 and candidate.isoformat() not in HOLIDAYS:
                if after is None or candidate.isoformat() > after:
                    return candidate.isoformat()
            candidate = candidate + timedelta(days=1)
        return candidate.isoformat()

    # -- record lookups -----------------------------------------------------
    @staticmethod
    def _det_key(reference: str, version: int) -> str:
        return f"{reference}@{version}"

    def _det(
        self, reference: object, version: object
    ) -> Optional[DeterminationRecord]:
        if not isinstance(reference, str):
            return None
        num = self._parse_int(version)
        if num is None:
            return None
        return self.config.determinations.get(self._det_key(reference, num))

    def _det_versions(self, reference: str) -> List[DeterminationRecord]:
        rows = [
            d
            for d in self.config.determinations.values()
            if d.determination_reference == reference
        ]
        rows.sort(key=lambda d: d.determination_version)
        return rows

    def _highest_det(self, reference: str) -> Optional[DeterminationRecord]:
        rows = self._det_versions(reference)
        return rows[-1] if rows else None

    def _payability_error(self, det: DeterminationRecord) -> Optional[dict]:
        if det.standing != "STANDING":
            return self._err(
                "DETERMINATION_NOT_STANDING",
                f"{det.determination_reference} version {det.determination_version} is "
                f"{det.standing}; only a STANDING version can be paid",
                "determination_version",
            )
        if det.outcome not in ("APPROVED", "PARTIAL") or _dec(
            det.approved_amount_usd
        ) <= 0:
            return self._err(
                "DETERMINATION_NOT_PAYABLE",
                f"{det.determination_reference} version {det.determination_version} is "
                f"{det.outcome} for {det.approved_amount_usd}; there is nothing to pay",
                "determination_version",
            )
        if det.currency != CURRENCY:
            return self._err(
                "CURRENCY_NOT_USD",
                f"determination currency {det.currency} is not payable; only USD is "
                f"disbursed by this ledger",
                "determination_version",
            )
        if not det.within_ceiling:
            return self._err(
                "AMOUNT_EXCEEDS_RECONCILED_CEILING",
                f"approved {det.approved_amount_usd} exceeds the reconciled ceiling "
                f"{det.ceiling_amount_usd} for {det.claim_reference}; obtain a "
                f"superseding determination from the claims reviewer",
                "determination_version",
            )
        return None

    def _posted_payments(
        self, employee_number: str, service_date: str
    ) -> List[ReimbursementPayment]:
        rows = [
            p
            for p in self.config.payments.values()
            if p.state == "POSTED"
            and p.employee_number == employee_number
            and p.service_date == service_date
        ]
        rows.sort(key=lambda p: (p.payment_reference or "", p.entry_reference))
        return rows

    def _posted_total(self, employee_number: str, service_date: str) -> Decimal:
        total = Decimal("0.00")
        for row in self._posted_payments(employee_number, service_date):
            total += _dec(row.net_amount_usd)
        return total

    def _current_destination(
        self, employee_number: str
    ) -> Optional[PayeeDestination]:
        rows = [
            d
            for d in self.config.destinations.values()
            if d.employee_number == employee_number and d.status != "SUPERSEDED"
        ]
        rows.sort(key=lambda d: (d.registered_at, d.destination_reference))
        return rows[-1] if rows else None

    def _live_payment_for(
        self, reference: str, version: int, exclude: Optional[str] = None
    ) -> Optional[ReimbursementPayment]:
        for pay in self.config.payments.values():
            if exclude and pay.entry_reference == exclude:
                continue
            if (
                pay.determination_reference == reference
                and pay.determination_version == version
                and pay.state in ("SCHEDULED", "POSTED")
            ):
                return pay
        return None

    def _payment_by_reference(
        self, reference: object
    ) -> Optional[ReimbursementPayment]:
        if not isinstance(reference, str):
            return None
        for pay in self.config.payments.values():
            if pay.payment_reference == reference:
                return pay
        return None

    @staticmethod
    def _next_ref(prefix: str, existing: List[str]) -> str:
        highest = 0
        for ref in existing:
            if not isinstance(ref, str) or not ref.startswith(prefix):
                continue
            suffix = ref[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
        while True:
            highest += 1
            candidate = f"{prefix}{highest:04d}"
            if candidate not in existing:
                return candidate

    # -- event trail --------------------------------------------------------
    def _append_history(
        self,
        pay: ReimbursementPayment,
        event: str,
        detail: str,
        occurred_at: Optional[str] = None,
    ) -> None:
        stamp = occurred_at or self._now_iso()
        moment = self._parse_instant(stamp)
        pay.history.append(
            PaymentEvent(
                occurred_at=stamp,
                local_date=self._local_date(moment),
                event=event,
                detail=detail,
            )
        )

    # -- response builders --------------------------------------------------
    def _det_response(self, det: DeterminationRecord) -> dict:
        return {
            "determination_reference": det.determination_reference,
            "determination_version": det.determination_version,
            "supersedes_version": det.supersedes_version,
            "claim_reference": det.claim_reference,
            "employee_number": det.employee_number,
            "employee_display_name": det.employee_display_name,
            "plan_year": det.plan_year,
            "plan_code": det.plan_code,
            "service_date": det.service_date,
            "provider_name": det.provider_name,
            "billed_amount_usd": det.billed_amount_usd,
            "card_total_posted_usd": det.card_total_posted_usd,
            "prior_reimbursement_usd": det.prior_reimbursement_usd,
            "ceiling_amount_usd": det.ceiling_amount_usd,
            "within_ceiling": det.within_ceiling,
            "outcome": det.outcome,
            "approved_amount_usd": det.approved_amount_usd,
            "employee_review_deadline": det.employee_review_deadline,
            "currency": det.currency,
            "issued_at": det.issued_at,
            "standing": det.standing,
            "standing_changed_at": det.standing_changed_at,
            "standing_reason_code": det.standing_reason_code,
            "superseded_by_determination_version": (
                det.superseded_by_determination_version
            ),
            "overpayment_exposure_usd": det.overpayment_exposure_usd,
            "recorded_at": det.recorded_at,
        }

    def _payment_response(self, pay: ReimbursementPayment) -> dict:
        return {
            "entry_reference": pay.entry_reference,
            "payment_reference": pay.payment_reference,
            "determination_reference": pay.determination_reference,
            "determination_version": pay.determination_version,
            "claim_reference": pay.claim_reference,
            "employee_number": pay.employee_number,
            "employee_display_name": pay.employee_display_name,
            "service_date": pay.service_date,
            "plan_code": pay.plan_code,
            "amount_usd": pay.amount_usd,
            "prior_paid_offset_usd": pay.prior_paid_offset_usd,
            "recovery_offset_usd": pay.recovery_offset_usd,
            "offset_applied_usd": pay.offset_applied_usd,
            "net_amount_usd": pay.net_amount_usd,
            "currency": pay.currency,
            "payment_method": pay.payment_method,
            "destination_reference": pay.destination_reference,
            "account_last4": pay.account_last4,
            "prior_payment_read_reference": pay.prior_payment_read_reference,
            "recovery_reference": pay.recovery_reference,
            "run_date": pay.run_date,
            "payment_date": pay.payment_date,
            "state": pay.state,
            "scheduled_at": pay.scheduled_at,
            "released_at": pay.released_at,
            "posted_at": pay.posted_at,
            "cancelled_at": pay.cancelled_at,
            "cancel_reason_code": pay.cancel_reason_code,
            "return_code": pay.return_code,
            "returned_at": pay.returned_at,
            "replaces_payment_reference": pay.replaces_payment_reference,
            "replaced_by_payment_reference": pay.replaced_by_payment_reference,
            "history": [
                {
                    "occurred_at": item.occurred_at,
                    "local_date": item.local_date,
                    "event": item.event,
                    "detail": item.detail,
                }
                for item in pay.history
            ],
        }

    def _payment_summary(self, pay: ReimbursementPayment) -> dict:
        return {
            "entry_reference": pay.entry_reference,
            "payment_reference": pay.payment_reference,
            "employee_number": pay.employee_number,
            "claim_reference": pay.claim_reference,
            "service_date": pay.service_date,
            "determination_reference": pay.determination_reference,
            "determination_version": pay.determination_version,
            "amount_usd": pay.amount_usd,
            "net_amount_usd": pay.net_amount_usd,
            "run_date": pay.run_date,
            "payment_date": pay.payment_date,
            "state": pay.state,
        }

    def _destination_response(self, dest: PayeeDestination) -> dict:
        return {
            "destination_reference": dest.destination_reference,
            "employee_number": dest.employee_number,
            "payment_method": dest.payment_method,
            "bank_name": dest.bank_name,
            "account_holder_name": dest.account_holder_name,
            "account_last4": dest.account_last4,
            "status": dest.status,
            "verified_at": dest.verified_at,
            "registered_at": dest.registered_at,
            "supersedes_destination_reference": (
                dest.supersedes_destination_reference
            ),
            "payable": dest.status == "ACTIVE",
        }

    def _recovery_response(self, rec: RecoveryAdjustment) -> dict:
        return {
            "recovery_reference": rec.recovery_reference,
            "employee_number": rec.employee_number,
            "claim_reference": rec.claim_reference,
            "service_date": rec.service_date,
            "determination_reference": rec.determination_reference,
            "determination_version": rec.determination_version,
            "overpaid_payment_reference": rec.overpaid_payment_reference,
            "amount_usd": rec.amount_usd,
            "disposition": rec.disposition,
            "state": rec.state,
            "offsets_payment_reference": rec.offsets_payment_reference,
            "recorded_at": rec.recorded_at,
            "offset_applied_at": rec.offset_applied_at,
            "offset_released_at": rec.offset_released_at,
        }

    def _read_response(
        self, read: PriorPaymentRead, freshness: Optional[str] = None
    ) -> dict:
        payload = {
            "read_reference": read.read_reference,
            "employee_number": read.employee_number,
            "service_date": read.service_date,
            "read_at": read.read_at,
            "finding": read.finding,
            "counted_count": read.counted_count,
            "counted_total_usd": read.counted_total_usd,
            "payments": [
                {
                    "payment_reference": row.payment_reference,
                    "entry_reference": row.entry_reference,
                    "state": row.state,
                    "amount_usd": row.amount_usd,
                    "net_amount_usd": row.net_amount_usd,
                    "run_date": row.run_date,
                    "payment_date": row.payment_date,
                }
                for row in read.payments
            ],
            "excluded": [
                {
                    "payment_reference": row.payment_reference,
                    "entry_reference": row.entry_reference,
                    "state": row.state,
                    "reason": row.reason,
                }
                for row in read.excluded
            ],
            "currency": read.currency,
        }
        if freshness is not None:
            payload["freshness"] = freshness
        return payload

    # -- shared write helpers ----------------------------------------------
    def _require_str(self, value: object, field: str) -> Optional[dict]:
        if not isinstance(value, str):
            return self._err(
                "INVALID_FIELD",
                f"{field} must be a string, not {value!r}",
                field,
            )
        return None

    def _build_prior_read(
        self, employee_number: str, service_date: str
    ) -> PriorPaymentRead:
        """Build the dated duplicate-check snapshot without storing it."""
        year = self._local_date()[:4]
        read_reference = self._next_ref(
            f"PPR-{year}-", list(self.config.prior_payment_reads.keys())
        )
        payments: List[PriorPaymentSnapshot] = []
        excluded: List[PriorPaymentExcluded] = []
        total = Decimal("0.00")
        rows = [
            p
            for p in self.config.payments.values()
            if p.employee_number == employee_number
            and p.service_date == service_date
        ]
        rows.sort(key=lambda p: p.entry_reference)
        for pay in rows:
            if pay.state == "POSTED":
                total += _dec(pay.net_amount_usd)
                payments.append(
                    PriorPaymentSnapshot(
                        payment_reference=pay.payment_reference,
                        entry_reference=pay.entry_reference,
                        state=pay.state,
                        amount_usd=pay.amount_usd,
                        net_amount_usd=pay.net_amount_usd,
                        run_date=pay.run_date,
                        payment_date=pay.payment_date,
                    )
                )
            else:
                reasons = {
                    "SCHEDULED": "scheduled on a run but not released yet",
                    "CANCELLED": "cancelled entry never disbursed money",
                    "RETURNED": "returned by the bank; the money was not delivered",
                    "REISSUED": "replaced by a reissued payment reference",
                }
                excluded.append(
                    PriorPaymentExcluded(
                        payment_reference=pay.payment_reference,
                        entry_reference=pay.entry_reference,
                        state=pay.state,
                        reason=reasons.get(pay.state, "state is not counted as paid"),
                    )
                )
        read = PriorPaymentRead(
            read_reference=read_reference,
            employee_number=employee_number,
            service_date=service_date,
            read_at=self._now_iso(),
            finding=(
                "PRIOR_PAYMENT_FOUND" if payments else "NO_PRIOR_PAYMENT"
            ),
            counted_count=len(payments),
            counted_total_usd=_money(total),
            payments=payments,
            excluded=excluded,
        )
        return read

    def _mint_prior_read(
        self, employee_number: str, service_date: str
    ) -> PriorPaymentRead:
        read = self._build_prior_read(employee_number, service_date)
        self.config.prior_payment_reads[read.read_reference] = read
        return read

    def _read_is_current(self, read: PriorPaymentRead) -> bool:
        snapshot = sorted(
            (
                row.entry_reference,
                row.payment_reference or "",
                row.net_amount_usd,
            )
            for row in read.payments
        )
        live = sorted(
            (pay.entry_reference, pay.payment_reference or "", pay.net_amount_usd)
            for pay in self._posted_payments(read.employee_number, read.service_date)
        )
        return snapshot == live

    def _reopen_recovery(self, pay: ReimbursementPayment) -> Optional[str]:
        """Give an absorbed recovery back to RECOVERY_PENDING; the entry's money is not re-priced."""
        reopened: Optional[str] = None
        if pay.recovery_reference:
            rec = self.config.recoveries.get(pay.recovery_reference)
            if (
                rec is not None
                and rec.state == "OFFSET_APPLIED"
                and rec.offsets_payment_reference == pay.entry_reference
            ):
                rec.state = "RECOVERY_PENDING"
                rec.offsets_payment_reference = None
                rec.offset_released_at = self._now_iso()
                reopened = rec.recovery_reference
            pay.recovery_reference = None
        return reopened

    def _cancel_scheduled_for(
        self, reference: str, reason_code: str
    ) -> tuple[List[str], List[str]]:
        cancelled: List[str] = []
        reopened: List[str] = []
        rows = [
            p
            for p in self.config.payments.values()
            if p.determination_reference == reference and p.state == "SCHEDULED"
        ]
        rows.sort(key=lambda p: p.entry_reference)
        for pay in rows:
            pay.state = "CANCELLED"
            pay.cancelled_at = self._now_iso()
            pay.cancel_reason_code = reason_code
            released = self._reopen_recovery(pay)
            if released:
                reopened.append(released)
            self._append_history(
                pay,
                "CANCELLED",
                f"{reason_code}; run {pay.run_date} item withdrawn",
                pay.cancelled_at,
            )
            cancelled.append(pay.entry_reference)
        return cancelled, reopened

    # =====================================================================
    # Tools: basis for paying (mirror)
    # =====================================================================
    @tool
    def record_determination(
        self,
        determination_reference: str,
        determination_version: int,
        claim_reference: str,
        employee_number: str,
        employee_display_name: str,
        plan_year: int,
        plan_code: str,
        service_date: str,
        provider_name: str,
        billed_amount_usd: str,
        card_total_posted_usd: str,
        prior_reimbursement_usd: str,
        outcome: Literal["APPROVED", "PARTIAL", "DENIED"],
        approved_amount_usd: str,
        employee_review_deadline: str,
        issued_at: str,
        currency: Literal["USD"] = "USD",
    ) -> dict:
        """Mirror a numbered ReviewDesk determination version as the ledger's only basis for paying.

        Args:
            determination_reference: Reviewer-minted reference, stable across versions
                (e.g. DET-2026-0001).
            determination_version: Version issued by the reviewer; must exceed any version
                already mirrored for the reference.
            claim_reference: ClaimDesk claim the determination adjudicates.
            employee_number: Shared employee key; 2481 for Elena Marsh.
            employee_display_name: Employee name as printed on the determination.
            plan_year: Plan year of the expense (2026).
            plan_code: Only FSA-HLTH is payable by this ledger.
            service_date: Service date, YYYY-MM-DD America/New_York.
            provider_name: Provider named on the adjudicated expense.
            billed_amount_usd: Billed total as reconciled, decimal USD string ("486.00").
            card_total_posted_usd: Benefits-card total the reviewer netted ("148.00").
            prior_reimbursement_usd: Prior reimbursement the reviewer netted ("0.00").
            outcome: APPROVED, PARTIAL or DENIED; only the first two are payable.
            approved_amount_usd: Approved payout, decimal USD string ("338.00").
            employee_review_deadline: Reviewer-owned deadline, YYYY-MM-DD (2026-08-19);
                mirrored verbatim and never recomputed here.
            issued_at: ISO-8601 instant the reviewer issued this version; not in the future.
            currency: USD only; defaults to USD.

        Returns:
            The stored determination mirror: reference, version, derived ceiling_amount_usd
            and within_ceiling, standing, overpayment_exposure_usd and recorded_at.
        """
        for field, value in (
            ("determination_reference", determination_reference),
            ("claim_reference", claim_reference),
            ("employee_number", employee_number),
            ("employee_display_name", employee_display_name),
            ("plan_code", plan_code),
            ("service_date", service_date),
            ("provider_name", provider_name),
            ("employee_review_deadline", employee_review_deadline),
            ("issued_at", issued_at),
        ):
            bad = self._require_str(value, field)
            if bad:
                return bad
        version = self._parse_int(determination_version)
        if version is None or version < 1:
            return self._err(
                "INVALID_VERSION",
                f"determination_version must be a positive integer, not "
                f"{determination_version!r}",
                "determination_version",
            )
        year = self._parse_int(plan_year)
        if year is None:
            return self._err(
                "INVALID_PLAN_YEAR",
                f"plan_year must be an integer, not {plan_year!r}",
                "plan_year",
            )
        if plan_code != PLAN_CODE:
            return self._err(
                "PLAN_CODE_NOT_SUPPORTED",
                f"plan_code {plan_code!r} is not payable here; only {PLAN_CODE} "
                f"reimbursements are disbursed",
                "plan_code",
            )
        if currency != CURRENCY:
            return self._err(
                "CURRENCY_NOT_USD",
                f"currency {currency!r} is not payable; this ledger disburses USD only",
                "currency",
            )
        if outcome not in ("APPROVED", "PARTIAL", "DENIED"):
            return self._err(
                "INVALID_OUTCOME",
                f"outcome must be APPROVED, PARTIAL or DENIED, not {outcome!r}",
                "outcome",
            )
        amounts: Dict[str, Decimal] = {}
        for field, value in (
            ("billed_amount_usd", billed_amount_usd),
            ("card_total_posted_usd", card_total_posted_usd),
            ("prior_reimbursement_usd", prior_reimbursement_usd),
            ("approved_amount_usd", approved_amount_usd),
        ):
            parsed = self._parse_money(value)
            if parsed is None:
                return self._err(
                    "INVALID_AMOUNT",
                    f"{field} must be a non-negative decimal USD string to the cent, "
                    f"not {value!r}",
                    field,
                )
            amounts[field] = parsed
        if self._parse_date(service_date) is None:
            return self._err(
                "INVALID_DATE",
                f"service_date must be a YYYY-MM-DD calendar date, not {service_date!r}",
                "service_date",
            )
        if self._parse_date(employee_review_deadline) is None:
            return self._err(
                "INVALID_DATE",
                "employee_review_deadline must be a YYYY-MM-DD calendar date, not "
                f"{employee_review_deadline!r}",
                "employee_review_deadline",
            )
        issued = self._parse_instant(issued_at)
        if issued is None:
            return self._err(
                "INVALID_DATE",
                f"issued_at must be an ISO-8601 instant, not {issued_at!r}",
                "issued_at",
            )
        if issued > self._now():
            return self._err(
                "ISSUED_IN_FUTURE",
                f"issued_at {issued_at} is after the current instant "
                f"{self._now_iso()}",
                "issued_at",
            )
        key = self._det_key(determination_reference, version)
        if key in self.config.determinations:
            return self._err(
                "DETERMINATION_ALREADY_MIRRORED",
                f"{determination_reference} version {version} is already mirrored",
                "determination_version",
            )
        previous = self._highest_det(determination_reference)
        if previous is not None and version <= previous.determination_version:
            return self._err(
                "VERSION_NOT_HIGHER",
                f"determination_version {version} is not higher than the stored version "
                f"{previous.determination_version} for {determination_reference}",
                "determination_version",
            )
        ceiling = (
            amounts["billed_amount_usd"]
            - amounts["card_total_posted_usd"]
            - amounts["prior_reimbursement_usd"]
        )
        approved = amounts["approved_amount_usd"]
        posted = Decimal("0.00")
        for pay in self.config.payments.values():
            if (
                pay.state == "POSTED"
                and pay.claim_reference == claim_reference
                and pay.service_date == service_date
            ):
                posted += _dec(pay.net_amount_usd)
        exposure = posted - approved
        if exposure < 0:
            exposure = Decimal("0.00")
        now = self._now_iso()
        record = DeterminationRecord(
            determination_reference=determination_reference,
            determination_version=version,
            supersedes_version=(
                previous.determination_version if previous is not None else None
            ),
            claim_reference=claim_reference,
            employee_number=employee_number,
            employee_display_name=employee_display_name,
            plan_year=year,
            plan_code=plan_code,
            service_date=service_date,
            provider_name=provider_name,
            billed_amount_usd=_money(amounts["billed_amount_usd"]),
            card_total_posted_usd=_money(amounts["card_total_posted_usd"]),
            prior_reimbursement_usd=_money(amounts["prior_reimbursement_usd"]),
            ceiling_amount_usd=_money(ceiling),
            within_ceiling=approved <= ceiling,
            outcome=outcome,
            approved_amount_usd=_money(approved),
            employee_review_deadline=employee_review_deadline,
            currency=currency,
            issued_at=issued_at,
            standing="STANDING",
            overpayment_exposure_usd=_money(exposure),
            recorded_at=now,
        )
        retired = [
            d
            for d in self._det_versions(determination_reference)
            if d.standing == "STANDING"
        ]
        for old in retired:
            old.standing = "SUPERSEDED"
            old.standing_changed_at = now
            old.standing_reason_code = "SUPERSEDED_BY_HIGHER_VERSION"
            old.superseded_by_determination_version = version
        self.config.determinations[key] = record
        self._cancel_scheduled_for(determination_reference, "SUPERSEDED_DETERMINATION")
        return self._det_response(record)

    @tool
    def update_determination_standing(
        self,
        determination_reference: str,
        determination_version: int,
        standing: Literal["WITHDRAWN", "SUPERSEDED"],
        reason_code: Literal[
            "REVIEW_CORRECTION",
            "EMPLOYEE_APPEAL",
            "DOCUMENT_WITHDRAWN",
            "ADMIN_ERROR",
        ],
    ) -> dict:
        """Record a standing change reported by ReviewDesk so a stale determination cannot be paid.

        Args:
            determination_reference: Reference of the mirrored determination to change.
            determination_version: Exact version whose standing changes.
            standing: WITHDRAWN, or SUPERSEDED when a higher version is already mirrored.
            reason_code: REVIEW_CORRECTION, EMPLOYEE_APPEAL, DOCUMENT_WITHDRAWN or ADMIN_ERROR.

        Returns:
            The changed version with its new standing, the cancelled scheduled entry references
            and any recovery references returned to RECOVERY_PENDING; posted money is untouched.
        """
        if standing not in ("WITHDRAWN", "SUPERSEDED"):
            return self._err(
                "INVALID_STANDING",
                f"standing must be WITHDRAWN or SUPERSEDED, not {standing!r}",
                "standing",
            )
        if reason_code not in (
            "REVIEW_CORRECTION",
            "EMPLOYEE_APPEAL",
            "DOCUMENT_WITHDRAWN",
            "ADMIN_ERROR",
        ):
            return self._err(
                "INVALID_REASON_CODE",
                "reason_code must be REVIEW_CORRECTION, EMPLOYEE_APPEAL, "
                "DOCUMENT_WITHDRAWN or ADMIN_ERROR",
                "reason_code",
            )
        bad = self._require_str(determination_reference, "determination_reference")
        if bad:
            return bad
        det = self._det(determination_reference, determination_version)
        if det is None:
            return self._err(
                "DETERMINATION_NOT_FOUND",
                f"no mirrored determination {determination_reference} version "
                f"{determination_version!r}",
                "determination_version",
            )
        if det.standing != "STANDING":
            return self._err(
                "DETERMINATION_NOT_STANDING",
                f"{det.determination_reference} version {det.determination_version} is "
                f"already {det.standing}",
                "determination_version",
            )
        if standing == "SUPERSEDED":
            highest = self._highest_det(determination_reference)
            if highest is None or highest.determination_version <= det.determination_version:
                return self._err(
                    "VERSION_NOT_HIGHER",
                    f"no version higher than {det.determination_version} is mirrored for "
                    f"{determination_reference}; record the superseding version first",
                    "standing",
                )
            det.superseded_by_determination_version = highest.determination_version
        now = self._now_iso()
        det.standing = standing
        det.standing_reason_code = reason_code
        det.standing_changed_at = now
        cancel_code = (
            "WITHDRAWN_DETERMINATION"
            if standing == "WITHDRAWN"
            else "SUPERSEDED_DETERMINATION"
        )
        cancelled, reopened = self._cancel_scheduled_for(
            determination_reference, cancel_code
        )
        return {
            "determination_reference": det.determination_reference,
            "determination_version": det.determination_version,
            "standing": det.standing,
            "standing_reason_code": det.standing_reason_code,
            "standing_changed_at": det.standing_changed_at,
            "cancelled_payments": cancelled,
            "reopened_recovery_references": reopened,
        }

    @tool
    def list_determinations(
        self,
        standing: Optional[Literal["STANDING", "SUPERSEDED", "WITHDRAWN"]] = None,
        employee_number: Optional[str] = None,
        claim_reference: Optional[str] = None,
        determination_reference: Optional[str] = None,
        service_date: Optional[str] = None,
        payable_only: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List mirrored determination versions, newest recorded first, to find approved-but-unpaid work.

        Args:
            standing: Keep only STANDING, SUPERSEDED or WITHDRAWN versions.
            employee_number: Keep only this employee, e.g. 2481.
            claim_reference: Keep only this claim reference.
            determination_reference: Keep all versions of this determination reference.
            service_date: Keep only this service date, YYYY-MM-DD.
            payable_only: Keep only versions this ledger could pay right now. Defaults to false.
            limit: Page size, 1-100. Defaults to 20.
            offset: Rows to skip. Defaults to 0.

        Returns:
            determinations rows (reference, version, claim, approved amount, deadline, standing,
            within_ceiling, overpayment exposure) plus total, limit and offset.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            return self._err("INVALID_PAGE", "limit must be between 1 and 100", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._err(
                "INVALID_PAGE", "offset must be 0 or greater", "offset"
            )
        if isinstance(payable_only, str):
            return self._err(
                "INVALID_FIELD",
                f"payable_only must be a boolean, not {payable_only!r}",
                "payable_only",
            )
        if standing is not None and standing not in (
            "STANDING",
            "SUPERSEDED",
            "WITHDRAWN",
        ):
            return self._err(
                "INVALID_STANDING",
                f"standing must be one of STANDING, SUPERSEDED, WITHDRAWN, not "
                f"{standing!r}",
                "standing",
            )
        rows = list(self.config.determinations.values())
        rows.sort(
            key=lambda d: (d.recorded_at, d.determination_reference, d.determination_version),
            reverse=True,
        )
        kept = []
        for det in rows:
            if standing is not None and det.standing != standing:
                continue
            if employee_number is not None and det.employee_number != employee_number:
                continue
            if claim_reference is not None and det.claim_reference != claim_reference:
                continue
            if (
                determination_reference is not None
                and det.determination_reference != determination_reference
            ):
                continue
            if service_date is not None and det.service_date != service_date:
                continue
            if payable_only and self._payability_error(det) is not None:
                continue
            kept.append(det)
        window = kept[offset: offset + limit]
        return {
            "determinations": [self._det_response(det) for det in window],
            "total": len(kept),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def register_payee_destination(
        self,
        employee_number: str,
        payment_method: Literal["DIRECT_DEPOSIT", "CHECK"],
        bank_name: str,
        account_holder_name: str,
        account_last4: Optional[str] = None,
        status: Literal["ACTIVE", "UNVERIFIED", "CLOSED"] = "UNVERIFIED",
    ) -> dict:
        """Put the employee's remit-to record on file, or replace it, so a reimbursement has an ACTIVE account.

        Args:
            employee_number: Employee the remit record belongs to; 2481 for Elena Marsh.
            payment_method: DIRECT_DEPOSIT (ACH credit) or CHECK.
            bank_name: Bank or payee institution on file.
            account_holder_name: Name on the receiving account; must match the employee on file
                for that number when paying by DIRECT_DEPOSIT.
            account_last4: Last four digits of the receiving account; required for
                DIRECT_DEPOSIT and shown to the claimant.
            status: ACTIVE (payable), UNVERIFIED or CLOSED. Defaults to UNVERIFIED.

        Returns:
            The stored destination with its minted destination_reference, status, verified_at
            and the supersedes_destination_reference of the record it replaced.
        """
        for field, value in (
            ("employee_number", employee_number),
            ("bank_name", bank_name),
            ("account_holder_name", account_holder_name),
        ):
            bad = self._require_str(value, field)
            if bad:
                return bad
        if payment_method not in ("DIRECT_DEPOSIT", "CHECK"):
            return self._err(
                "INVALID_PAYMENT_METHOD",
                f"payment_method must be DIRECT_DEPOSIT or CHECK, not "
                f"{payment_method!r}",
                "payment_method",
            )
        if status not in ("ACTIVE", "UNVERIFIED", "CLOSED"):
            return self._err(
                "INVALID_STATUS",
                f"status must be ACTIVE, UNVERIFIED or CLOSED, not {status!r}",
                "status",
            )
        if account_last4 is not None and not isinstance(account_last4, str):
            return self._err(
                "INVALID_FIELD",
                f"account_last4 must be a string, not {account_last4!r}",
                "account_last4",
            )
        if payment_method == "DIRECT_DEPOSIT":
            if account_last4 is None or not re.fullmatch(r"[0-9]{4}", account_last4):
                return self._err(
                    "MISSING_DESTINATION_DETAIL",
                    "a DIRECT_DEPOSIT destination needs account_last4 as exactly four "
                    f"digits, not {account_last4!r}",
                    "account_last4",
                )
            known = self.config.employees.get(employee_number)
            if known is not None and known.display_name != account_holder_name:
                return self._err(
                    "ACCOUNT_HOLDER_MISMATCH",
                    f"account_holder_name must match the employee on file for "
                    f"employee_number {employee_number} ({known.display_name}), not "
                    f"{account_holder_name!r}",
                    "account_holder_name",
                )
        now = self._now_iso()
        previous = self._current_destination(employee_number)
        year = self._local_date()[:4]
        reference = self._next_ref(
            f"PAYD-{year}-", list(self.config.destinations.keys())
        )
        if previous is not None:
            previous.status = "SUPERSEDED"
        record = PayeeDestination(
            destination_reference=reference,
            employee_number=employee_number,
            payment_method=payment_method,
            bank_name=bank_name,
            account_holder_name=account_holder_name,
            account_last4=account_last4,
            status=status,
            verified_at=now if status == "ACTIVE" else None,
            registered_at=now,
            supersedes_destination_reference=(
                previous.destination_reference if previous is not None else None
            ),
        )
        self.config.destinations[reference] = record
        return self._destination_response(record)

    @tool
    def get_payee_destination(
        self, employee_number: str, include_history: bool = False
    ) -> dict:
        """Read the employee's current remit record and whether it is payable, before scheduling or release.

        Args:
            employee_number: Employee whose remit record is read; 2481 for Elena Marsh.
            include_history: Also return retired (SUPERSEDED) records. Defaults to false.

        Returns:
            destination (reference, method, bank, holder, last4, status, payable) and, when
            requested, the retired history rows oldest first.
        """
        bad = self._require_str(employee_number, "employee_number")
        if bad:
            return bad
        if isinstance(include_history, str):
            return self._err(
                "INVALID_FIELD",
                f"include_history must be a boolean, not {include_history!r}",
                "include_history",
            )
        current = self._current_destination(employee_number)
        if current is None:
            return self._err(
                "DESTINATION_NOT_FOUND",
                f"no payee destination on file for employee_number {employee_number}",
                "employee_number",
            )
        history: List[dict] = []
        if include_history:
            rows = [
                d
                for d in self.config.destinations.values()
                if d.employee_number == employee_number
                and d.destination_reference != current.destination_reference
            ]
            rows.sort(key=lambda d: (d.registered_at, d.destination_reference))
            history = [self._destination_response(d) for d in rows]
        return {"destination": self._destination_response(current), "history": history}

    # =====================================================================
    # Tools: duplicate / prior-payment check and run calendar
    # =====================================================================
    @tool
    def create_prior_payment_read(
        self, employee_number: str, service_date: str
    ) -> dict:
        """Mint the dated duplicate check for one employee and service date that scheduling pins as evidence.

        Args:
            employee_number: Employee the duplicate check covers; 2481 for Elena Marsh.
            service_date: Service date the check covers, YYYY-MM-DD; 2026-06-29 for the
                opening case.

        Returns:
            The stored read: read_reference, read_at, finding, counted_count,
            counted_total_usd, the counted payments and the excluded states with reasons.
        """
        bad = self._require_str(employee_number, "employee_number")
        if bad:
            return bad
        if self._parse_date(service_date) is None:
            return self._err(
                "INVALID_DATE",
                f"service_date must be a YYYY-MM-DD calendar date, not {service_date!r}",
                "service_date",
            )
        read = self._mint_prior_read(employee_number, service_date)
        return self._read_response(read)

    @tool
    def get_prior_payment_read(self, read_reference: str) -> dict:
        """Read back a stored duplicate check unchanged, with a freshness judgement computed now.

        Args:
            read_reference: Reference returned by create_prior_payment_read, e.g. PPR-2026-0001.

        Returns:
            The immutable snapshot (finding, counted_count, counted_total_usd, payments,
            excluded) plus freshness CURRENT when nothing posted for that service since read_at,
            STALE otherwise.
        """
        bad = self._require_str(read_reference, "read_reference")
        if bad:
            return bad
        read = self.config.prior_payment_reads.get(read_reference)
        if read is None:
            return self._err(
                "READ_NOT_FOUND",
                f"no prior payment read {read_reference}; mint one with "
                f"create_prior_payment_read",
                "read_reference",
            )
        freshness = "CURRENT" if self._read_is_current(read) else "STALE"
        return self._read_response(read, freshness)

    @tool
    def get_run_calendar(self) -> dict:
        """Report the local date and time, the run weekday, the cut-off and the next valid run dates.

        Returns:
            current_local_date and current_local_time, the run_weekday and cut_off_local,
            today_is_run_day with today_run_state, next_run_date and the upcoming_run_dates
            after it, plus the holiday skips in the year window.
        """
        today = self._local_date()
        is_run_day = today in self._run_days_between(today, today)
        upcoming: List[str] = []
        cursor = self._next_run_date()
        upcoming.append(cursor)
        for _ in range(3):
            cursor = self._next_run_date(cursor)
            upcoming.append(cursor)
        year = int(today[:4])
        skips = [
            {"date": text, "name": name}
            for text, name in sorted(HOLIDAYS.items())
            if text[:4] == str(year)
        ]
        return {
            "current_local_date": today,
            "current_local_time": self._local_hm(),
            "time_zone": TZ_NAME,
            "run_weekday": RUN_WEEKDAY,
            "cut_off_local": CUT_OFF_LOCAL,
            "today_is_run_day": is_run_day,
            "today_run_state": (
                ("CLOSED" if self._cutoff_passed(today) else "OPEN")
                if is_run_day
                else None
            ),
            "next_run_date": upcoming[0],
            "upcoming_run_dates": upcoming,
            "holiday_skips": skips,
        }

    def _run_days_between(self, start: str, end: str) -> List[str]:
        begin = self._parse_date(start)
        finish = self._parse_date(end)
        if begin is None or finish is None:
            return []
        found: List[str] = []
        cursor = begin
        while cursor <= finish:
            text = cursor.isoformat()
            if cursor.weekday() == 3 and text not in HOLIDAYS:
                found.append(text)
            cursor = cursor + timedelta(days=1)
        return found

    # =====================================================================
    # Tools: run and release
    # =====================================================================
    def _destination_gate(self, employee_number: str) -> Union[dict, PayeeDestination]:
        dest = self._current_destination(employee_number)
        if dest is None:
            return self._err(
                "DESTINATION_MISSING",
                f"employee {employee_number} has no payee destination on file; register "
                f"one with register_payee_destination",
                "employee_number",
            )
        if dest.status != "ACTIVE":
            return self._err(
                "DESTINATION_NOT_PAYABLE",
                f"payee destination {dest.destination_reference} is {dest.status}; "
                f"payment requires an ACTIVE destination",
                "employee_number",
            )
        return dest

    def _resolve_read(
        self, read_reference: Optional[str], employee_number: str, service_date: str
    ) -> Union[dict, PriorPaymentRead]:
        if read_reference is None:
            # Built but not stored: the caller installs it only once the whole
            # request is accepted, so a refusal leaves the state untouched.
            return self._build_prior_read(employee_number, service_date)
        bad = self._require_str(read_reference, "prior_payment_read_reference")
        if bad:
            return bad
        read = self.config.prior_payment_reads.get(read_reference)
        if read is None:
            return self._err(
                "READ_NOT_FOUND",
                f"no prior payment read {read_reference}",
                "prior_payment_read_reference",
            )
        if read.employee_number != employee_number or read.service_date != service_date:
            return self._err(
                "PRIOR_PAYMENT_READ_MISMATCH",
                f"read {read_reference} covers employee {read.employee_number} service "
                f"{read.service_date}, not employee {employee_number} service "
                f"{service_date}",
                "prior_payment_read_reference",
            )
        return read

    @tool
    def schedule_payment(
        self,
        determination_reference: str,
        determination_version: int,
        run_date: str,
        prior_payment_read_reference: Optional[str] = None,
        recovery_reference: Optional[str] = None,
    ) -> dict:
        """Place a standing determination's approved USD amount on a Thursday run, netting prior money.

        Args:
            determination_reference: Mirrored determination to pay, from list_determinations.
            determination_version: Version to pay; must be the STANDING, payable version.
            run_date: Thursday run date, YYYY-MM-DD; 2026-07-23 is the next run after the
                opening instant.
            prior_payment_read_reference: Optional read_reference to pin as the duplicate
                evidence; a fresh read is minted when omitted and must cover the same
                employee and service date and still be CURRENT.
            recovery_reference: Optional open RECOVERY_PENDING recovery to net against this
                payout for the same employee.

        Returns:
            The SCHEDULED entry: entry_reference, gross amount_usd, prior_paid_offset_usd,
            recovery_offset_usd, net_amount_usd, run_date and the snapshotted destination.
        """
        bad = self._require_str(determination_reference, "determination_reference")
        if bad:
            return bad
        det = self._det(determination_reference, determination_version)
        if det is None:
            return self._err(
                "DETERMINATION_NOT_FOUND",
                f"no mirrored determination {determination_reference} version "
                f"{determination_version!r}; record it with record_determination",
                "determination_version",
            )
        gate = self._payability_error(det)
        if gate:
            return gate
        run_problem = self._run_date_error(run_date)
        if run_problem:
            return run_problem
        if self._cutoff_passed(str(run_date)):
            return self._err(
                "RUN_CLOSED",
                f"run {run_date} closed at {CUT_OFF_LOCAL} {TZ_NAME}; schedule to "
                f"{self._next_run_date(str(run_date))}",
                "run_date",
            )
        existing = self._live_payment_for(
            det.determination_reference, det.determination_version
        )
        if existing is not None:
            return self._err(
                "DUPLICATE_PAYMENT",
                f"{det.determination_reference} version {det.determination_version} "
                f"already has {existing.entry_reference} in state {existing.state}",
                "determination_version",
            )
        dest = self._destination_gate(det.employee_number)
        if isinstance(dest, dict):
            return dest
        read = self._resolve_read(
            prior_payment_read_reference, det.employee_number, det.service_date
        )
        if isinstance(read, dict):
            return read
        if not self._read_is_current(read):
            return self._err(
                "PRIOR_PAYMENT_READ_STALE",
                f"read {read.read_reference} no longer matches money posted for employee "
                f"{det.employee_number} service {det.service_date}; mint a fresh read",
                "prior_payment_read_reference",
            )
        prior_offset = self._posted_total(det.employee_number, det.service_date)
        approved = _dec(det.approved_amount_usd)
        recovery_offset = Decimal("0.00")
        recovery: Optional[RecoveryAdjustment] = None
        if recovery_reference is not None:
            bad = self._require_str(recovery_reference, "recovery_reference")
            if bad:
                return bad
            recovery = self.config.recoveries.get(recovery_reference)
            if (
                recovery is None
                or recovery.state != "RECOVERY_PENDING"
                or recovery.employee_number != det.employee_number
            ):
                return self._err(
                    "RECOVERY_NOT_AVAILABLE",
                    f"recovery {recovery_reference} is not an open RECOVERY_PENDING "
                    f"balance for employee {det.employee_number}",
                    "recovery_reference",
                )
            recovery_offset = _dec(recovery.amount_usd)
        net = approved - prior_offset - recovery_offset
        if net <= 0:
            if recovery_offset > 0 and net <= 0:
                return self._err(
                    "RECOVERY_EXCEEDS_PAYMENT",
                    f"offsets of {_money(prior_offset + recovery_offset)} would leave "
                    f"nothing to disburse from the approved {det.approved_amount_usd}",
                    "recovery_reference",
                )
            return self._err(
                "ALREADY_PAID_IN_FULL",
                f"{_money(prior_offset)} is already posted for employee "
                f"{det.employee_number} service {det.service_date}, which meets the "
                f"approved {det.approved_amount_usd}; there is nothing left to pay",
                "determination_version",
            )
        now = self._now_iso()
        year = self._local_date()[:4]
        entry_reference = self._next_ref(
            f"PMT-{year}-", list(self.config.payments.keys())
        )
        payment = ReimbursementPayment(
            entry_reference=entry_reference,
            determination_reference=det.determination_reference,
            determination_version=det.determination_version,
            claim_reference=det.claim_reference,
            employee_number=det.employee_number,
            employee_display_name=det.employee_display_name,
            service_date=det.service_date,
            plan_code=det.plan_code,
            amount_usd=det.approved_amount_usd,
            prior_paid_offset_usd=_money(prior_offset),
            recovery_offset_usd=_money(recovery_offset),
            offset_applied_usd=_money(prior_offset + recovery_offset),
            net_amount_usd=_money(net),
            currency=det.currency,
            payment_method=dest.payment_method,
            destination_reference=dest.destination_reference,
            account_last4=dest.account_last4,
            prior_payment_read_reference=read.read_reference,
            recovery_reference=recovery.recovery_reference if recovery else None,
            run_date=str(run_date),
            state="SCHEDULED",
            scheduled_at=now,
        )
        self._append_history(payment, "SCHEDULED", f"run {payment.run_date}")
        if read.read_reference not in self.config.prior_payment_reads:
            self.config.prior_payment_reads[read.read_reference] = read
        if recovery is not None:
            recovery.state = "OFFSET_APPLIED"
            recovery.offsets_payment_reference = entry_reference
            recovery.offset_applied_at = now
        self.config.payments[entry_reference] = payment
        return self._payment_response(payment)

    @tool
    def reschedule_payment(
        self,
        entry_reference: str,
        run_date: str,
        prior_payment_read_reference: Optional[str] = None,
    ) -> dict:
        """Move a scheduled payment to another Thursday run without re-pricing or re-authorizing it.

        Args:
            entry_reference: Ledger entry from schedule_payment, e.g. PMT-2026-0001.
            run_date: New Thursday run date, YYYY-MM-DD, today or later.
            prior_payment_read_reference: Optional fresher read_reference to pin in place of the
                current one; it must cover the same employee and service date.

        Returns:
            The entry with previous_run_date, the unchanged amounts and recovery offset, its
            run_date and full history; an offset-carrying item stays OFFSET_APPLIED and movable.
        """
        bad = self._require_str(entry_reference, "entry_reference")
        if bad:
            return bad
        payment = self.config.payments.get(entry_reference)
        if payment is None:
            return self._err(
                "PAYMENT_NOT_FOUND",
                f"no ledger entry {entry_reference}",
                "entry_reference",
            )
        if payment.state != "SCHEDULED":
            return self._err(
                "PAYMENT_NOT_SCHEDULED",
                f"{entry_reference} is {payment.state}; only a SCHEDULED entry can be "
                f"rescheduled",
                "entry_reference",
            )
        run_problem = self._run_date_error(run_date)
        if run_problem:
            return run_problem
        if str(run_date) == payment.run_date:
            return self._err(
                "RESCHEDULE_DATE_UNCHANGED",
                f"{entry_reference} is already on run {payment.run_date}; give a later "
                f"Thursday run date",
                "run_date",
            )
        if self._cutoff_passed(str(run_date)):
            return self._err(
                "RUN_CLOSED",
                f"run {run_date} closed at {CUT_OFF_LOCAL} {TZ_NAME}; use "
                f"{self._next_run_date(str(run_date))}",
                "run_date",
            )
        if prior_payment_read_reference is not None:
            bad = self._require_str(
                prior_payment_read_reference, "prior_payment_read_reference"
            )
            if bad:
                return bad
            read = self.config.prior_payment_reads.get(prior_payment_read_reference)
            if read is None:
                return self._err(
                    "READ_NOT_FOUND",
                    f"no prior payment read {prior_payment_read_reference}",
                    "prior_payment_read_reference",
                )
            if (
                read.employee_number != payment.employee_number
                or read.service_date != payment.service_date
            ):
                return self._err(
                    "PRIOR_PAYMENT_READ_MISMATCH",
                    f"read {read.read_reference} covers employee {read.employee_number} "
                    f"service {read.service_date}, not employee "
                    f"{payment.employee_number} service {payment.service_date}",
                    "prior_payment_read_reference",
                )
            payment.prior_payment_read_reference = read.read_reference
        previous_run = payment.run_date
        payment.run_date = str(run_date)
        self._append_history(
            payment, "RESCHEDULED", f"run {previous_run} moved to {payment.run_date}"
        )
        payload = self._payment_response(payment)
        payload["previous_run_date"] = previous_run
        return payload

    @tool
    def cancel_payment(
        self,
        entry_reference: str,
        reason_code: Literal[
            "ACCOUNTANT_CORRECTION",
            "SUPERSEDED_DETERMINATION",
            "WITHDRAWN_DETERMINATION",
            "DUPLICATE_ENTRY",
        ],
    ) -> dict:
        """Cancel a scheduled payment that should not go out and give back any recovery offset it carried.

        Args:
            entry_reference: Scheduled ledger entry to cancel, e.g. PMT-2026-0001.
            reason_code: ACCOUNTANT_CORRECTION, SUPERSEDED_DETERMINATION,
                WITHDRAWN_DETERMINATION or DUPLICATE_ENTRY.

        Returns:
            The CANCELLED entry with cancelled_at, cancel_reason_code and
            reopened_recovery_reference; the determination stays payable for a later run.
        """
        bad = self._require_str(entry_reference, "entry_reference")
        if bad:
            return bad
        payment = self.config.payments.get(entry_reference)
        if payment is None:
            return self._err(
                "PAYMENT_NOT_FOUND",
                f"no ledger entry {entry_reference}",
                "entry_reference",
            )
        if reason_code not in (
            "ACCOUNTANT_CORRECTION",
            "SUPERSEDED_DETERMINATION",
            "WITHDRAWN_DETERMINATION",
            "DUPLICATE_ENTRY",
        ):
            return self._err(
                "INVALID_REASON_CODE",
                "reason_code must be ACCOUNTANT_CORRECTION, "
                "SUPERSEDED_DETERMINATION, WITHDRAWN_DETERMINATION or "
                "DUPLICATE_ENTRY",
                "reason_code",
            )
        if payment.state != "SCHEDULED":
            hint = (
                "record a bank return instead"
                if payment.state == "POSTED"
                else "only a SCHEDULED entry can be cancelled"
            )
            return self._err(
                "PAYMENT_NOT_SCHEDULED",
                f"{entry_reference} is {payment.state}; {hint}",
                "entry_reference",
            )
        now = self._now_iso()
        payment.state = "CANCELLED"
        payment.cancelled_at = now
        payment.cancel_reason_code = reason_code
        reopened = self._reopen_recovery(payment)
        self._append_history(
            payment, "CANCELLED", f"{reason_code}; run {payment.run_date} item withdrawn"
        )
        return {
            "entry_reference": payment.entry_reference,
            "state": payment.state,
            "cancel_reason_code": payment.cancel_reason_code,
            "cancelled_at": payment.cancelled_at,
            "amount_usd": payment.amount_usd,
            "recovery_reference": payment.recovery_reference,
            "reopened_recovery_reference": reopened,
            "determination_reference": payment.determination_reference,
            "determination_version": payment.determination_version,
        }

    def _run_day_only_error(self, run_date: object) -> Optional[dict]:
        parsed = self._parse_date(run_date)
        if parsed is None:
            return self._err(
                "INVALID_DATE",
                f"run_date must be a YYYY-MM-DD calendar date, not {run_date!r}",
                "run_date",
            )
        text = str(run_date)
        if parsed.weekday() != 3:
            return self._err(
                "RUN_DATE_NOT_A_RUN_DAY",
                f"{text} is a {_calendar.day_name[parsed.weekday()]}; payments run "
                f"on Thursdays",
                "run_date",
            )
        if text in HOLIDAYS:
            return self._err(
                "RUN_DATE_NOT_A_RUN_DAY",
                f"{text} is a US federal holiday ({HOLIDAYS[text]}); payments do not "
                f"run that day",
                "run_date",
            )
        return None

    def _release_checks(
        self, payment: ReimbursementPayment
    ) -> Optional[dict]:
        if payment.state == "POSTED":
            return self._err(
                "ITEM_ALREADY_RELEASED",
                f"{payment.entry_reference} is already POSTED as "
                f"{payment.payment_reference}",
                "entry_reference",
            )
        if payment.state != "SCHEDULED":
            return self._err(
                "PAYMENT_NOT_SCHEDULED",
                f"{payment.entry_reference} is {payment.state}; only a SCHEDULED "
                f"entry can be released",
                "entry_reference",
            )
        det = self._det(
            payment.determination_reference, payment.determination_version
        )
        highest = self._highest_det(payment.determination_reference)
        if det is None or highest is None or (
            highest.determination_version != payment.determination_version
        ):
            current = (
                f"version {highest.determination_version}"
                if highest is not None
                else "no mirrored version"
            )
            return self._err(
                "DETERMINATION_NOT_STANDING",
                f"{payment.determination_reference} version "
                f"{payment.determination_version} is no longer the current standing "
                f"version ({current} is); cancel this entry and schedule the current one",
                "entry_reference",
            )
        gate = self._payability_error(det)
        if gate:
            return gate
        read_ref = payment.prior_payment_read_reference
        read = (
            self.config.prior_payment_reads.get(read_ref)
            if read_ref is not None
            else None
        )
        if read is None:
            return self._err(
                "PRIOR_PAYMENT_READ_STALE",
                f"{payment.entry_reference} has no usable pinned prior-payment read; "
                f"cancel and reschedule with a fresh read",
                "entry_reference",
            )
        if not self._read_is_current(read):
            return self._err(
                "PRIOR_PAYMENT_READ_STALE",
                f"pinned read {read.read_reference} no longer matches money posted for "
                f"employee {payment.employee_number} service {payment.service_date}; "
                f"cancel and reschedule so the new money is netted",
                "entry_reference",
            )
        other = self._live_payment_for(
            payment.determination_reference,
            payment.determination_version,
            exclude=payment.entry_reference,
        )
        if other is not None and other.state == "POSTED":
            return self._err(
                "DUPLICATE_PAYMENT",
                f"{payment.determination_reference} version "
                f"{payment.determination_version} is already posted as "
                f"{other.payment_reference}",
                "entry_reference",
            )
        posted_now = self._posted_total(payment.employee_number, payment.service_date)
        if posted_now > _dec(payment.prior_paid_offset_usd):
            return self._err(
                "DUPLICATE_PAYMENT",
                f"{_money(posted_now)} is posted for employee "
                f"{payment.employee_number} service {payment.service_date}, more than "
                f"the {payment.prior_paid_offset_usd} netted at scheduling; cancel and "
                f"reschedule so the new money is netted",
                "entry_reference",
            )
        run_problem = self._run_day_only_error(payment.run_date)
        if run_problem:
            return run_problem
        if payment.run_date < self._local_date():
            return self._err(
                "RUN_DATE_IN_PAST",
                f"run {payment.run_date} is before today {self._local_date()} in "
                f"America/New_York; reschedule the item to "
                f"{self._next_run_date()}",
                "entry_reference",
            )
        if self._cutoff_passed(payment.run_date):
            return self._err(
                "RUN_CLOSED",
                f"run {payment.run_date} closed at {CUT_OFF_LOCAL} {TZ_NAME}; "
                f"reschedule the item to {self._next_run_date(payment.run_date)}",
                "entry_reference",
            )
        dest = self._destination_gate(payment.employee_number)
        if isinstance(dest, dict):
            return dest
        return None

    def _release_one(self, payment: ReimbursementPayment) -> dict:
        problem = self._release_checks(payment)
        if problem:
            return problem
        dest = self._current_destination(payment.employee_number)
        assert dest is not None
        now = self._now_iso()
        year = self._local_date()[:4]
        taken = [
            p.payment_reference
            for p in self.config.payments.values()
            if p.payment_reference
        ]
        reference = self._next_ref(f"PAY-{year}-", taken)
        payment.payment_reference = reference
        payment.payment_date = payment.run_date
        payment.state = "POSTED"
        payment.released_at = now
        payment.posted_at = now
        payment.destination_reference = dest.destination_reference
        payment.payment_method = dest.payment_method
        payment.account_last4 = dest.account_last4
        self._append_history(
            payment,
            "POSTED",
            f"{reference} value date {payment.payment_date} to "
            f"{dest.destination_reference}",
        )
        if payment.replaces_payment_reference:
            original = self._payment_by_reference(payment.replaces_payment_reference)
            if original is not None and original.state == "RETURNED":
                original.state = "REISSUED"
                original.replaced_by_payment_reference = reference
                self._append_history(
                    original,
                    "REISSUED",
                    f"replaced by {reference}",
                )
        return self._payment_response(payment)

    @tool
    def release_payment(self, entry_reference: str) -> dict:
        """Release one scheduled payment: mint the payment reference and value date, and post it.

        Args:
            entry_reference: Scheduled ledger entry to release, e.g. PMT-2026-0001.

        Returns:
            The POSTED payment with payment_reference, payment_date equal to run_date,
            released_at, posted_at, net_amount_usd and the refreshed ACTIVE destination;
            refusals name the authorizing evidence that failed and change nothing.
        """
        bad = self._require_str(entry_reference, "entry_reference")
        if bad:
            return bad
        payment = self.config.payments.get(entry_reference)
        if payment is None:
            return self._err(
                "PAYMENT_NOT_FOUND",
                f"no ledger entry {entry_reference}",
                "entry_reference",
            )
        return self._release_one(payment)

    @tool
    def release_run(self, run_date: str) -> dict:
        """Release every scheduled item on one Thursday run, reporting a coded result per item.

        Args:
            run_date: Thursday run date to clear, YYYY-MM-DD; 2026-07-23 for the opening case.

        Returns:
            The run summary: released rows (entry, payment reference, employee, claim, net
            amount, payment_date), refused rows with reason_code and detail, and the counts
            and totals for the day.
        """
        run_problem = self._run_date_error(run_date)
        if run_problem:
            return run_problem
        if self._cutoff_passed(str(run_date)):
            return self._err(
                "RUN_CLOSED",
                f"run {run_date} closed at {CUT_OFF_LOCAL} {TZ_NAME}; move unreleased "
                f"items to {self._next_run_date(str(run_date))} with reschedule_payment",
                "run_date",
            )
        scheduled = [
            p
            for p in self.config.payments.values()
            if p.run_date == str(run_date) and p.state == "SCHEDULED"
        ]
        scheduled.sort(key=lambda p: (p.employee_number, p.entry_reference))
        released: List[dict] = []
        refused: List[dict] = []
        released_total = Decimal("0.00")
        for payment in scheduled:
            result = self._release_one(payment)
            if result.get("success") is False:
                err = result["error"]
                refused.append(
                    {
                        "entry_reference": payment.entry_reference,
                        "employee_number": payment.employee_number,
                        "reason_code": err["code"],
                        "detail": err["message"],
                    }
                )
                continue
            released_total += _dec(payment.net_amount_usd)
            released.append(
                {
                    "entry_reference": payment.entry_reference,
                    "payment_reference": payment.payment_reference,
                    "employee_number": payment.employee_number,
                    "claim_reference": payment.claim_reference,
                    "net_amount_usd": payment.net_amount_usd,
                    "state": payment.state,
                    "payment_date": payment.payment_date,
                }
            )
        posted_total = Decimal("0.00")
        for payment in self.config.payments.values():
            if payment.run_date == str(run_date) and payment.state == "POSTED":
                posted_total += _dec(payment.net_amount_usd)
        return {
            "run_date": str(run_date),
            "released": released,
            "refused": refused,
            "released_count": len(released),
            "released_total_usd": _money(released_total),
            "refused_count": len(refused),
            "posted_total_usd": _money(posted_total),
        }

    @tool
    def get_payment_run(self, run_date: str) -> dict:
        """Read one run date in full: items, offsets, totals, posted payments and the cut-off state.

        Args:
            run_date: Thursday run date to read, YYYY-MM-DD.

        Returns:
            state OPEN or CLOSED, cut_off_local, scheduled and posted counts and totals, and
            item rows ordered by employee_number with amounts, offsets and recovery references.
        """
        run_problem = self._run_day_only_error(run_date)
        if run_problem:
            return run_problem
        rows = [
            p
            for p in self.config.payments.values()
            if p.run_date == str(run_date) and p.state in ("SCHEDULED", "POSTED")
        ]
        rows.sort(key=lambda p: (p.employee_number, p.entry_reference))
        scheduled_total = Decimal("0.00")
        posted_total = Decimal("0.00")
        scheduled_count = 0
        posted_count = 0
        items: List[dict] = []
        for payment in rows:
            if payment.state == "SCHEDULED":
                scheduled_count += 1
                scheduled_total += _dec(payment.net_amount_usd)
            else:
                posted_count += 1
                posted_total += _dec(payment.net_amount_usd)
            items.append(
                {
                    "entry_reference": payment.entry_reference,
                    "payment_reference": payment.payment_reference,
                    "employee_number": payment.employee_number,
                    "claim_reference": payment.claim_reference,
                    "determination_reference": payment.determination_reference,
                    "determination_version": payment.determination_version,
                    "amount_usd": payment.amount_usd,
                    "offset_applied_usd": payment.offset_applied_usd,
                    "net_amount_usd": payment.net_amount_usd,
                    "recovery_reference": payment.recovery_reference,
                    "state": payment.state,
                }
            )
        return {
            "run_date": str(run_date),
            "state": (
                "CLOSED" if self._cutoff_passed(str(run_date)) else "OPEN"
            ),
            "cut_off_local": CUT_OFF_LOCAL,
            "scheduled_count": scheduled_count,
            "scheduled_total_usd": _money(scheduled_total),
            "posted_count": posted_count,
            "posted_total_usd": _money(posted_total),
            "items": items,
        }

    @tool
    def get_payment(
        self,
        payment_reference: Optional[str] = None,
        entry_reference: Optional[str] = None,
    ) -> dict:
        """Read one ledger entry with every amount and its full event history.

        Args:
            payment_reference: Payment reference minted at release, e.g. PAY-2026-0001.
            entry_reference: Ledger entry reference minted at scheduling, e.g. PMT-2026-0001;
                accepts any state, including SCHEDULED and CANCELLED.

        Returns:
            The payment with gross and net amounts, offsets, determination version, snapshotted
            destination, run and payment dates, return and replacement links, and history rows.
        """
        if payment_reference is None and entry_reference is None:
            return self._err(
                "PAYMENT_NOT_FOUND",
                "give either payment_reference or entry_reference to read a payment",
                "payment_reference",
            )
        payment: Optional[ReimbursementPayment] = None
        if entry_reference is not None:
            bad = self._require_str(entry_reference, "entry_reference")
            if bad:
                return bad
            payment = self.config.payments.get(entry_reference)
        if payment is None and payment_reference is not None:
            bad = self._require_str(payment_reference, "payment_reference")
            if bad:
                return bad
            payment = self._payment_by_reference(payment_reference)
        if payment is None:
            shown = payment_reference or entry_reference
            return self._err(
                "PAYMENT_NOT_FOUND",
                f"no payment matches {shown}",
                (
                    "payment_reference"
                    if payment_reference is not None
                    else "entry_reference"
                ),
            )
        return self._payment_response(payment)

    @tool
    def list_payments(
        self,
        employee_number: Optional[str] = None,
        claim_reference: Optional[str] = None,
        service_date: Optional[str] = None,
        state: Optional[str] = None,
        run_date: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Find payments by employee, claim, service date, state or run date, most recent run first.

        Args:
            employee_number: Keep only this employee, e.g. 2481.
            claim_reference: Keep only this claim reference.
            service_date: Keep only this service date, YYYY-MM-DD.
            state: SCHEDULED, POSTED, RETURNED, REISSUED or CANCELLED.
            run_date: Keep only this Thursday run date, YYYY-MM-DD.
            limit: Page size, 1-100. Defaults to 20.
            offset: Rows to skip. Defaults to 0.

        Returns:
            payments rows (entry and payment references, employee, claim, service date,
            determination, net amount, run and payment dates, state) plus total, limit, offset.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            return self._err("INVALID_PAGE", "limit must be between 1 and 100", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._err("INVALID_PAGE", "offset must be 0 or greater", "offset")
        if state is not None and state not in PAYMENT_STATES:
            return self._err(
                "INVALID_STATE",
                f"state must be one of {', '.join(PAYMENT_STATES)}",
                "state",
            )
        rows = list(self.config.payments.values())
        rows.sort(key=lambda p: (p.run_date, p.entry_reference), reverse=True)
        kept = []
        for pay in rows:
            if employee_number is not None and pay.employee_number != employee_number:
                continue
            if claim_reference is not None and pay.claim_reference != claim_reference:
                continue
            if service_date is not None and pay.service_date != service_date:
                continue
            if state is not None and pay.state != state:
                continue
            if run_date is not None and pay.run_date != run_date:
                continue
            kept.append(pay)
        window = kept[offset: offset + limit]
        return {
            "payments": [self._payment_summary(pay) for pay in window],
            "total": len(kept),
            "limit": limit,
            "offset": offset,
        }

    # =====================================================================
    # Tools: after settlement
    # =====================================================================
    @tool
    def record_payment_return(
        self,
        payment_reference: str,
        return_code: Literal["R01", "R02", "R03"],
        returned_at: Optional[str] = None,
    ) -> dict:
        """Record the bank's return of a posted reimbursement so the money stops counting as paid.

        Args:
            payment_reference: Posted payment being returned, e.g. PAY-2026-0001.
            return_code: R01 insufficient funds, R02 account closed, R03 no account or unable
                to locate.
            returned_at: ISO-8601 instant the return was received; defaults to the current
                instant and must be on or after the payment_date.

        Returns:
            The RETURNED payment with return_code, returned_at, its unchanged net_amount_usd
            and any reopened_recovery_reference; the determination stays payable for reissue.
        """
        bad = self._require_str(payment_reference, "payment_reference")
        if bad:
            return bad
        if return_code not in RETURN_CODES:
            return self._err(
                "INVALID_RETURN_CODE",
                f"return_code must be one of {', '.join(RETURN_CODES)}",
                "return_code",
            )
        payment = self._payment_by_reference(payment_reference)
        if payment is None:
            return self._err(
                "PAYMENT_NOT_FOUND",
                f"no payment {payment_reference}",
                "payment_reference",
            )
        if payment.state in ("RETURNED", "REISSUED"):
            return self._err(
                "ALREADY_RETURNED",
                f"{payment_reference} is already {payment.state} with return code "
                f"{payment.return_code}",
                "payment_reference",
            )
        if payment.state != "POSTED":
            return self._err(
                "PAYMENT_NOT_SCHEDULED",
                f"{payment_reference} is {payment.state}; only a POSTED payment can be "
                f"returned by the bank",
                "payment_reference",
            )
        if returned_at is None:
            stamp = self._now_iso()
        else:
            moment = self._parse_instant(returned_at)
            if moment is None:
                return self._err(
                    "INVALID_DATE",
                    f"returned_at must be an ISO-8601 instant, not {returned_at!r}",
                    "returned_at",
                )
            if moment > self._now():
                return self._err(
                    "RETURN_IN_FUTURE",
                    f"returned_at {returned_at} is after the current instant "
                    f"{self._now_iso()}",
                    "returned_at",
                )
            stamp = self._utc(moment)
        value_date = payment.payment_date or payment.run_date
        if self._local_date(self._parse_instant(stamp)) < value_date:
            return self._err(
                "RETURN_BEFORE_VALUE_DATE",
                f"a return cannot be recorded before the value date {value_date}",
                "returned_at",
            )
        payment.state = "RETURNED"
        payment.return_code = return_code
        payment.returned_at = stamp
        reopened = self._reopen_recovery(payment)
        self._append_history(payment, "RETURNED", f"{return_code} bank return", stamp)
        return {
            "entry_reference": payment.entry_reference,
            "payment_reference": payment.payment_reference,
            "state": payment.state,
            "return_code": payment.return_code,
            "returned_at": payment.returned_at,
            "amount_usd": payment.amount_usd,
            "net_amount_usd": payment.net_amount_usd,
            "payment_date": payment.payment_date,
            "recovery_reference": payment.recovery_reference,
            "reopened_recovery_reference": reopened,
            "replaced_by_payment_reference": payment.replaced_by_payment_reference,
            "determination_reference": payment.determination_reference,
            "determination_version": payment.determination_version,
        }

    @tool
    def reissue_payment(
        self,
        payment_reference: str,
        run_date: str,
        recovery_reference: Optional[str] = None,
    ) -> dict:
        """Pay a returned reimbursement again under a new ledger entry linked to the returned original.

        Args:
            payment_reference: Returned payment reference to reissue, e.g. PAY-2026-0001.
            run_date: Thursday run date for the replacement, YYYY-MM-DD, today or later.
            recovery_reference: Optional open RECOVERY_PENDING recovery to net against the
                replacement payout for the same employee.

        Returns:
            The new SCHEDULED entry with its entry_reference, replaces_payment_reference, the
            re-derived offsets, net amount, pinned prior-payment read and run date.
        """
        bad = self._require_str(payment_reference, "payment_reference")
        if bad:
            return bad
        original = self._payment_by_reference(payment_reference)
        if original is None:
            return self._err(
                "PAYMENT_NOT_FOUND",
                f"no payment {payment_reference}",
                "payment_reference",
            )
        if original.state != "RETURNED":
            return self._err(
                "PAYMENT_NOT_SCHEDULED",
                f"{payment_reference} is {original.state}; only a RETURNED payment can be "
                f"reissued",
                "payment_reference",
            )
        det = self._det(
            original.determination_reference, original.determination_version
        )
        highest = self._highest_det(original.determination_reference)
        if det is None or highest is None or (
            highest.determination_version != original.determination_version
        ):
            return self._err(
                "DETERMINATION_NOT_STANDING",
                f"{original.determination_reference} version "
                f"{original.determination_version} is not the current standing version; "
                f"schedule the current determination instead of reissuing",
                "payment_reference",
            )
        gate = self._payability_error(det)
        if gate:
            return gate
        run_problem = self._run_date_error(run_date)
        if run_problem:
            return run_problem
        if self._cutoff_passed(str(run_date)):
            return self._err(
                "RUN_CLOSED",
                f"run {run_date} closed at {CUT_OFF_LOCAL} {TZ_NAME}; use "
                f"{self._next_run_date(str(run_date))}",
                "run_date",
            )
        dest = self._destination_gate(original.employee_number)
        if isinstance(dest, dict):
            return dest
        live = self._live_payment_for(
            original.determination_reference, original.determination_version
        )
        if live is not None:
            return self._err(
                "DUPLICATE_PAYMENT",
                f"{original.determination_reference} version "
                f"{original.determination_version} already has {live.entry_reference} "
                f"in state {live.state}",
                "payment_reference",
            )
        prior_offset = self._posted_total(
            original.employee_number, original.service_date
        )
        gross = _dec(original.amount_usd)
        recovery_offset = Decimal("0.00")
        recovery: Optional[RecoveryAdjustment] = None
        if recovery_reference is not None:
            bad = self._require_str(recovery_reference, "recovery_reference")
            if bad:
                return bad
            recovery = self.config.recoveries.get(recovery_reference)
            if (
                recovery is None
                or recovery.state != "RECOVERY_PENDING"
                or recovery.employee_number != original.employee_number
            ):
                return self._err(
                    "RECOVERY_NOT_AVAILABLE",
                    f"recovery {recovery_reference} is not an open RECOVERY_PENDING "
                    f"balance for employee {original.employee_number}",
                    "recovery_reference",
                )
            recovery_offset = _dec(recovery.amount_usd)
        net = gross - prior_offset - recovery_offset
        if net <= 0:
            return self._err(
                "ALREADY_PAID_IN_FULL",
                f"{_money(prior_offset)} is already posted for employee "
                f"{original.employee_number} service {original.service_date}; nothing "
                f"would be disbursed by the reissue",
                "payment_reference",
            )
        read = self._build_prior_read(
            original.employee_number, original.service_date
        )
        now = self._now_iso()
        year = self._local_date()[:4]
        entry_reference = self._next_ref(
            f"PMT-{year}-", list(self.config.payments.keys())
        )
        payment = ReimbursementPayment(
            entry_reference=entry_reference,
            determination_reference=original.determination_reference,
            determination_version=original.determination_version,
            claim_reference=original.claim_reference,
            employee_number=original.employee_number,
            employee_display_name=original.employee_display_name,
            service_date=original.service_date,
            plan_code=original.plan_code,
            amount_usd=original.amount_usd,
            prior_paid_offset_usd=_money(prior_offset),
            recovery_offset_usd=_money(recovery_offset),
            offset_applied_usd=_money(prior_offset + recovery_offset),
            net_amount_usd=_money(net),
            currency=original.currency,
            payment_method=dest.payment_method,
            destination_reference=dest.destination_reference,
            account_last4=dest.account_last4,
            prior_payment_read_reference=read.read_reference,
            recovery_reference=recovery.recovery_reference if recovery else None,
            run_date=str(run_date),
            state="SCHEDULED",
            scheduled_at=now,
            replaces_payment_reference=payment_reference,
        )
        self._append_history(
            payment,
            "SCHEDULED",
            f"reissue of {payment_reference} on run {payment.run_date}",
        )
        if read.read_reference not in self.config.prior_payment_reads:
            self.config.prior_payment_reads[read.read_reference] = read
        if recovery is not None:
            recovery.state = "OFFSET_APPLIED"
            recovery.offsets_payment_reference = entry_reference
            recovery.offset_applied_at = now
        self.config.payments[entry_reference] = payment
        return self._payment_response(payment)

    @tool
    def record_recovery_adjustment(
        self,
        overpaid_payment_reference: str,
        determination_reference: str,
        determination_version: int,
        disposition: Literal[
            "OFFSET_FUTURE_PAYMENT",
            "EMPLOYEE_REPAYMENT_REQUESTED",
            "WRITTEN_OFF",
        ],
    ) -> dict:
        """Record the excess a posted payment carried after a downward supersession, without editing it.

        Args:
            overpaid_payment_reference: Posted payment reference that carried the excess, e.g.
                PAY-2026-0001.
            determination_reference: Determination that was superseded downward.
            determination_version: The reduced STANDING version the excess is measured against.
            disposition: OFFSET_FUTURE_PAYMENT (leaves an absorbable balance),
                EMPLOYEE_REPAYMENT_REQUESTED or WRITTEN_OFF (recorded terminal).

        Returns:
            The stored recovery with its recovery_reference, amount_usd (the remaining
            recoverable balance, never more than the exposure), state and
            offsets_payment_reference; the overpaid payment itself is never changed.
        """
        bad = self._require_str(
            overpaid_payment_reference, "overpaid_payment_reference"
        )
        if bad:
            return bad
        if disposition not in (
            "OFFSET_FUTURE_PAYMENT",
            "EMPLOYEE_REPAYMENT_REQUESTED",
            "WRITTEN_OFF",
        ):
            return self._err(
                "INVALID_DISPOSITION",
                "disposition must be OFFSET_FUTURE_PAYMENT, "
                "EMPLOYEE_REPAYMENT_REQUESTED or WRITTEN_OFF",
                "disposition",
            )
        payment = self._payment_by_reference(overpaid_payment_reference)
        if payment is None or payment.state not in ("POSTED", "REISSUED"):
            return self._err(
                "PAYMENT_NOT_FOUND",
                f"no posted payment {overpaid_payment_reference} to recover from",
                "overpaid_payment_reference",
            )
        det = self._det(determination_reference, determination_version)
        if det is None:
            return self._err(
                "DETERMINATION_NOT_FOUND",
                f"no mirrored determination {determination_reference} version "
                f"{determination_version!r}",
                "determination_version",
            )
        highest = self._highest_det(determination_reference)
        if det.standing != "STANDING" or highest is None or (
            highest.determination_version != det.determination_version
        ):
            return self._err(
                "DETERMINATION_NOT_STANDING",
                f"{determination_reference} version {determination_version} is not the "
                f"current STANDING version; record the reduced version first",
                "determination_version",
            )
        already_recovered = Decimal("0.00")
        for rec in self.config.recoveries.values():
            if rec.overpaid_payment_reference != overpaid_payment_reference:
                continue
            if rec.state == "RECOVERY_PENDING":
                return self._err(
                    "DUPLICATE_RECOVERY",
                    f"recovery {rec.recovery_reference} is already open for "
                    f"{overpaid_payment_reference}; absorb or dispose of it before "
                    f"recording another",
                    "overpaid_payment_reference",
                )
            if rec.state != "WRITTEN_OFF":
                already_recovered += _dec(rec.amount_usd)
        posted = Decimal("0.00")
        for row in self.config.payments.values():
            if (
                row.state == "POSTED"
                and row.claim_reference == det.claim_reference
                and row.service_date == det.service_date
            ):
                posted += _dec(row.net_amount_usd)
        excess = posted - _dec(det.approved_amount_usd)
        if excess <= 0:
            return self._err(
                "NO_OVERPAYMENT_FOUND",
                f"posted money for {det.claim_reference} ({_money(posted)}) does not "
                f"exceed the standing approved amount {det.approved_amount_usd}",
                "determination_version",
            )
        exposure = _dec(det.overpayment_exposure_usd)
        if excess > exposure:
            excess = exposure
        remaining = excess - already_recovered
        if remaining <= 0:
            return self._err(
                "NO_OVERPAYMENT_FOUND",
                f"the overpayment exposure {det.overpayment_exposure_usd} for "
                f"{overpaid_payment_reference} is already covered by recorded "
                f"recoveries ({_money(already_recovered)}); nothing further can be "
                f"recovered from it",
                "overpaid_payment_reference",
            )
        excess = remaining
        now = self._now_iso()
        year = self._local_date()[:4]
        reference = self._next_ref(
            f"REC-{year}-", list(self.config.recoveries.keys())
        )
        state = (
            "RECOVERY_PENDING"
            if disposition == "OFFSET_FUTURE_PAYMENT"
            else disposition
        )
        record = RecoveryAdjustment(
            recovery_reference=reference,
            employee_number=det.employee_number,
            claim_reference=det.claim_reference,
            service_date=det.service_date,
            determination_reference=det.determination_reference,
            determination_version=det.determination_version,
            overpaid_payment_reference=overpaid_payment_reference,
            amount_usd=_money(excess),
            disposition=disposition,
            state=state,
            recorded_at=now,
        )
        self.config.recoveries[reference] = record
        return self._recovery_response(record)

    @tool
    def list_recovery_adjustments(
        self,
        employee_number: Optional[str] = None,
        claim_reference: Optional[str] = None,
        state: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List overpayment recoveries, newest first, showing which balances are still open.

        Args:
            employee_number: Keep only this employee, e.g. 2481.
            claim_reference: Keep only this claim reference.
            state: RECOVERY_PENDING, OFFSET_APPLIED, EMPLOYEE_REPAYMENT_REQUESTED or
                WRITTEN_OFF.
            limit: Page size, 1-100. Defaults to 20.
            offset: Rows to skip. Defaults to 0.

        Returns:
            recoveries rows with amount_usd, disposition, state, the overpaid payment and the
            absorbing payment reference, plus total, limit and offset.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            return self._err("INVALID_PAGE", "limit must be between 1 and 100", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._err("INVALID_PAGE", "offset must be 0 or greater", "offset")
        if state is not None and state not in RECOVERY_STATES:
            return self._err(
                "INVALID_STATE",
                f"state must be one of {', '.join(RECOVERY_STATES)}",
                "state",
            )
        rows = list(self.config.recoveries.values())
        rows.sort(key=lambda r: (r.recorded_at, r.recovery_reference), reverse=True)
        kept = []
        for rec in rows:
            if employee_number is not None and rec.employee_number != employee_number:
                continue
            if claim_reference is not None and rec.claim_reference != claim_reference:
                continue
            if state is not None and rec.state != state:
                continue
            kept.append(rec)
        window = kept[offset: offset + limit]
        return {
            "recoveries": [self._recovery_response(rec) for rec in window],
            "total": len(kept),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_claim_payment_standing(
        self,
        claim_reference: Optional[str] = None,
        employee_number: Optional[str] = None,
        service_date: Optional[str] = None,
    ) -> dict:
        """Serve the claimant-facing view of one claim's money: standing, amount, date and reference.

        Args:
            claim_reference: ClaimDesk claim reference to report on, e.g. CLM-2026-0148.
            employee_number: Employee number, used with service_date when claim_reference is
                omitted.
            service_date: Service date, YYYY-MM-DD, used with employee_number.

        Returns:
            payment_standing (POSTED, REISSUED, RETURNED, SCHEDULED or NOT_PAID),
            posted_amount_usd, payment_date, payment_reference, the payments newest first, the
            mirrored determination with its review deadline, and open recoveries.
        """
        if claim_reference is None and (employee_number is None or service_date is None):
            return self._err(
                "CLAIM_PAYMENT_NOT_FOUND",
                "give claim_reference, or employee_number together with service_date",
                "claim_reference",
            )
        if service_date is not None and self._parse_date(service_date) is None:
            return self._err(
                "INVALID_DATE",
                f"service_date must be a YYYY-MM-DD calendar date, not {service_date!r}",
                "service_date",
            )
        dets = [
            d
            for d in self.config.determinations.values()
            if (
                claim_reference is not None
                and d.claim_reference == claim_reference
            )
            or (
                claim_reference is None
                and d.employee_number == employee_number
                and d.service_date == service_date
            )
        ]
        payments = [
            p
            for p in self.config.payments.values()
            if (
                claim_reference is not None
                and p.claim_reference == claim_reference
            )
            or (
                claim_reference is None
                and p.employee_number == employee_number
                and p.service_date == service_date
            )
        ]
        recoveries = [
            r
            for r in self.config.recoveries.values()
            if (
                claim_reference is not None
                and r.claim_reference == claim_reference
            )
            or (
                claim_reference is None
                and r.employee_number == employee_number
                and r.service_date == service_date
            )
        ]
        if not dets and not payments:
            shown = claim_reference or (
                f"employee {employee_number} service {service_date}"
            )
            return self._err(
                "CLAIM_PAYMENT_NOT_FOUND",
                f"no determination or payment on file for {shown}",
                (
                    "claim_reference"
                    if claim_reference is not None
                    else "employee_number"
                ),
            )
        payments.sort(
            key=lambda p: (p.payment_date or p.run_date, p.entry_reference),
            reverse=True,
        )
        posted = [p for p in payments if p.state == "POSTED"]
        replacement = [p for p in posted if p.replaces_payment_reference]
        scheduled = [p for p in payments if p.state == "SCHEDULED"]
        returned = [p for p in payments if p.state == "RETURNED"]
        if replacement:
            standing = "REISSUED"
        elif posted:
            standing = "POSTED"
        elif returned:
            standing = "RETURNED"
        elif scheduled:
            standing = "SCHEDULED"
        else:
            standing = "NOT_PAID"
        primary = (replacement or posted or scheduled or returned or payments)[0]
        posted_total = Decimal("0.00")
        for pay in posted:
            posted_total += _dec(pay.net_amount_usd)
        latest_det = None
        if dets:
            dets.sort(
                key=lambda d: (
                    1 if d.standing == "STANDING" else 0,
                    d.determination_version,
                ),
                reverse=True,
            )
            latest_det = dets[0]
        open_recoveries = [
            self._recovery_response(r)
            for r in sorted(
                (r for r in recoveries if r.state == "RECOVERY_PENDING"),
                key=lambda r: r.recovery_reference,
            )
        ]
        return {
            "claim_reference": primary.claim_reference,
            "employee_number": primary.employee_number,
            "service_date": primary.service_date,
            "payment_standing": standing,
            "posted_amount_usd": _money(posted_total),
            "payment_date": primary.payment_date if posted else None,
            "payment_reference": primary.payment_reference if posted else None,
            "payments": [
                {
                    "payment_reference": pay.payment_reference,
                    "state": pay.state,
                    "amount_usd": pay.amount_usd,
                    "net_amount_usd": pay.net_amount_usd,
                    "run_date": pay.run_date,
                    "payment_date": pay.payment_date,
                    "account_last4": pay.account_last4,
                }
                for pay in payments
            ],
            "determination": (
                {
                    "determination_reference": latest_det.determination_reference,
                    "determination_version": latest_det.determination_version,
                    "outcome": latest_det.outcome,
                    "approved_amount_usd": latest_det.approved_amount_usd,
                    "employee_review_deadline": (
                        latest_det.employee_review_deadline
                    ),
                    "standing": latest_det.standing,
                }
                if latest_det is not None
                else None
            ),
            "open_recoveries": open_recoveries,
        }


TOOL_CLASS = PayoutBook

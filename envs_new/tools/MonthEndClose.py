"""MonthEndClose - MapleAdvisory's controller console for the September 2026 close.

The console receives versioned AR aging, AP aging and bank-reconciliation snapshots from the
subledger owners, evaluates close readiness, records controller-local adjustments, locks the
period and reopens it for correction. It never mutates a peer ledger and emits no outbound wire.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

EASTERN = ZoneInfo("America/New_York")
CLOSE_PERIOD = "2026-09"
FISCAL_YEAR = 2026
OPERATING_ACCOUNT = "BANK-OPER-01"
CENT = Decimal("0.01")
MAX_MONEY = Decimal("1000000000000")


# ---------------------------------------------------------------------------
# refusal envelope and input validation helpers (runtime argument boundary)
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal carrying the console's native error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        field: Optional[str] = None,
        errors: Optional[List[dict]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.errors = errors

    def envelope(self) -> dict:
        error: dict = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        if self.errors is not None:
            error["errors"] = self.errors
        return {"success": False, "error": error}


def _req_id(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal("invalid_field", f"{field} must be a non-empty string.", field)
    return value


def _req_text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_field", f"{field} must be a non-empty narrative string.", field)
    return value


def _req_int(value, field: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "invalid_field",
            f"{field} must be an integer of at least {minimum}.",
            field,
        )
    if value < minimum:
        raise _Refusal("invalid_field", f"{field} must be at least {minimum}.", field)
    return value


def _req_money(value, field: str, *, positive: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "invalid_field",
            f"{field} must be a JSON number of decimal USD with at most two decimals.",
            field,
        )
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise _Refusal("invalid_amount", f"{field} must be a finite USD amount.", field)
    exponent = amount.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise _Refusal(
            "invalid_amount",
            f"{field} must have at most two decimal places; received {value}.",
            field,
        )
    if amount < 0:
        raise _Refusal("invalid_amount", f"{field} must be non-negative; received {value}.", field)
    if positive and amount <= 0:
        raise _Refusal("invalid_amount", f"{field} must be greater than 0.00; received {value}.", field)
    if amount > MAX_MONEY:
        raise _Refusal("invalid_amount", f"{field} exceeds the supported range of {MAX_MONEY} USD.", field)
    return amount


def _req_period(value, field: str = "period") -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
        raise _Refusal(
            "invalid_field",
            f"{field} must be a YYYY-MM accounting period in America/New_York.",
            field,
        )
    month = int(value[5:])
    if month < 1 or month > 12:
        raise _Refusal("invalid_field", f"{field} must name a real calendar month 01-12.", field)
    return value


def _req_date(value, field: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise _Refusal("invalid_field", f"{field} must be a YYYY-MM-DD calendar date.", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("invalid_field", f"{field} is not a real calendar date: {value}.", field)


def _state_money(value: float) -> Decimal:
    return Decimal(str(value))


def _money_out(value: Decimal) -> float:
    return float(value.quantize(CENT, ROUND_HALF_UP))


def _fmt(value: Decimal) -> str:
    return f"{value.quantize(CENT, ROUND_HALF_UP):.2f}"


def _local_date(raw: str) -> date:
    try:
        instant = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        instant = datetime(2026, 10, 1, 13, 0, tzinfo=timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    return instant.astimezone(EASTERN).date()


def _previous_period(period: str) -> str:
    year = int(period[:4])
    month = int(period[5:])
    if month == 1:
        return f"{year - 1}-12"
    return f"{year}-{month - 1:02d}"


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------


class ReopenEvent(BaseModel):
    reopened_at: str = Field(description="Timezone-aware ISO 8601 instant when the period was reopened.")
    reason: str = Field(description="Controller-supplied reason for reopening the period.")


class ClosePeriod(BaseModel):
    period: str = Field(description="Accounting period in YYYY-MM, America/New_York.")
    start_date: str = Field(description="First calendar day of the period, YYYY-MM-DD.")
    end_date: str = Field(description="Last calendar day of the period, YYYY-MM-DD.")
    fiscal_year: int = Field(description="Fiscal year the period belongs to; FY2026.")
    status: Literal["OPEN", "LOCKED"] = Field(
        description="OPEN permits controller adjustments; LOCKED blocks them until the period is reopened."
    )
    locked_at: Optional[str] = Field(
        default=None,
        description="Instant of the current lock; null while the period is OPEN.",
    )
    reopen_history: List[ReopenEvent] = Field(
        default_factory=list,
        description="Audit trail of reopen events for this period, oldest first.",
    )


class ReceivedARAgingSnapshot(BaseModel):
    aging_id: str = Field(description="Exact AR aging business ID received from ClientBilling.")
    version: int = Field(ge=1, description="Positive version starting at 1; the highest received version is current.")
    period: str = Field(description="Accounting period covered by the aging, YYYY-MM.")
    as_of_date: str = Field(description="Aging cutoff date, YYYY-MM-DD.")
    currency: Literal["USD"] = Field(description="Currency of the amounts; always USD.")
    total_ar: float = Field(ge=0, description="Total AR in decimal USD.")
    current_amount: float = Field(ge=0, description="Current AR bucket in decimal USD.")
    days_30: float = Field(ge=0, description="1-30 day past-due bucket in decimal USD.")
    days_60: float = Field(ge=0, description="31-60 day past-due bucket in decimal USD.")
    days_90_plus: float = Field(ge=0, description="61-plus day past-due bucket in decimal USD.")
    status: Literal["FINAL", "SUPERSEDED"] = Field(
        description="Producer status; only FINAL evidence can satisfy a close."
    )
    received_at: str = Field(description="Instant the version was stored, taken from the console clock.")
    is_current: bool = Field(description="True only for the highest received version of this aging_id.")


class ReceivedAPAgingSnapshot(BaseModel):
    aging_id: str = Field(description="Exact AP aging business ID received from AccountsPayable.")
    version: int = Field(ge=1, description="Positive version starting at 1; the highest received version is current.")
    period: str = Field(description="Accounting period covered by the aging, YYYY-MM.")
    as_of_date: str = Field(description="Aging cutoff date, YYYY-MM-DD.")
    currency: Literal["USD"] = Field(description="Currency of the amounts; always USD.")
    total_ap: float = Field(ge=0, description="Total AP in decimal USD.")
    current_amount: float = Field(ge=0, description="Current AP bucket in decimal USD.")
    days_30: float = Field(ge=0, description="1-30 day past-due bucket in decimal USD.")
    days_60: float = Field(ge=0, description="31-60 day past-due bucket in decimal USD.")
    days_90_plus: float = Field(ge=0, description="61-plus day past-due bucket in decimal USD.")
    status: Literal["FINAL", "SUPERSEDED"] = Field(
        description="Producer status; only FINAL evidence can satisfy a close."
    )
    received_at: str = Field(description="Instant the version was stored, taken from the console clock.")
    is_current: bool = Field(description="True only for the highest received version of this aging_id.")


class ReceivedBankReconciliation(BaseModel):
    reconciliation_id: str = Field(description="Exact reconciliation business ID received from TreasuryOperations.")
    version: int = Field(ge=1, description="Positive version starting at 1; the highest received version is current.")
    period: str = Field(description="Accounting period reconciled, YYYY-MM.")
    account_id: str = Field(description="Bank account reconciled; BANK-OPER-01.")
    statement_date: str = Field(description="Bank statement date, YYYY-MM-DD.")
    opening_balance: float = Field(ge=0, description="Opening bank balance in decimal USD.")
    closing_balance: float = Field(ge=0, description="Closing bank balance in decimal USD.")
    cleared_total: float = Field(ge=0, description="Cleared total in decimal USD.")
    outstanding_total: float = Field(ge=0, description="Outstanding total in decimal USD; memo only.")
    currency: Literal["USD"] = Field(description="Currency of the amounts; always USD.")
    status: Literal["BALANCED", "EXCEPTION"] = Field(
        description="BALANCED means opening_balance plus cleared_total equals closing_balance."
    )
    received_at: str = Field(description="Instant the version was stored, taken from the console clock.")
    is_current: bool = Field(description="True only for the highest received version of this reconciliation_id.")


class CloseAdjustment(BaseModel):
    adjustment_id: str = Field(description="Local identifier ADJ-2026-09-NNNN allocated in sequence.")
    period: str = Field(description="Period the adjustment belongs to; 2026-09.")
    adjustment_type: Literal["ACCRUAL", "DEFERRAL", "RECLASS"] = Field(
        description="Controller-local adjustment classification."
    )
    amount: float = Field(gt=0, description="Positive decimal USD amount, exact to cents.")
    direction: Literal["DEBIT", "CREDIT"] = Field(description="Direction combined with amount for the signed net.")
    reason: str = Field(description="Required narrative explaining the adjustment.")
    client_id: Optional[str] = Field(default=None, description="Optional existing client subject; null when absent.")
    vendor_id: Optional[str] = Field(default=None, description="Optional existing vendor subject; null when absent.")
    employee_id: Optional[str] = Field(default=None, description="Optional existing employee subject; null when absent.")
    engagement_id: Optional[str] = Field(default=None, description="Optional existing engagement subject; null when absent.")
    status: Literal["RECORDED", "VOID"] = Field(description="Only RECORDED rows enter a close roll-up.")
    recorded_at: str = Field(description="Instant the adjustment was recorded.")
    voided_at: Optional[str] = Field(default=None, description="Instant the adjustment was voided; null while RECORDED.")
    void_reason: Optional[str] = Field(default=None, description="Reason supplied when voided; null while RECORDED.")


class AdjustmentRollup(BaseModel):
    adjustment_type: Literal["ACCRUAL", "DEFERRAL", "RECLASS"] = Field(description="Adjustment classification.")
    count: int = Field(ge=0, description="Number of RECORDED adjustments of this type.")
    debit_total: float = Field(ge=0, description="Sum of DEBIT amounts for this type in decimal USD.")
    credit_total: float = Field(ge=0, description="Sum of CREDIT amounts for this type in decimal USD.")
    net_amount: float = Field(description="debit_total minus credit_total in decimal USD.")


class CloseWarning(BaseModel):
    code: str = Field(description="Stable warning code, for example PRIOR_BALANCE_CONTINUITY.")
    message: str = Field(description="Human-readable explanation of the accepted warning.")


class PeriodCloseRecord(BaseModel):
    period: str = Field(description="Closed period; 2026-09.")
    sequence: int = Field(ge=1, description="Positive lock sequence for the period, starting at 1.")
    locked_at: str = Field(description="Instant of the lock.")
    consumed_ar_aging_id: str = Field(description="Exact AR aging ID consumed by this lock.")
    consumed_ar_aging_version: int = Field(ge=1, description="Exact AR aging version consumed by this lock.")
    consumed_ap_aging_id: str = Field(description="Exact AP aging ID consumed by this lock.")
    consumed_ap_aging_version: int = Field(ge=1, description="Exact AP aging version consumed by this lock.")
    consumed_reconciliation_id: str = Field(description="Exact bank reconciliation ID consumed by this lock.")
    consumed_reconciliation_version: int = Field(ge=1, description="Exact bank reconciliation version consumed by this lock.")
    total_ar: float = Field(ge=0, description="AR total from the consumed aging in decimal USD.")
    total_ap: float = Field(ge=0, description="AP total from the consumed aging in decimal USD.")
    closing_balance: float = Field(ge=0, description="Closing balance from the consumed reconciliation in decimal USD.")
    cleared_total: float = Field(ge=0, description="Cleared total from the consumed reconciliation in decimal USD.")
    outstanding_total: float = Field(ge=0, description="Outstanding total from the consumed reconciliation; memo only.")
    adjustment_count: int = Field(ge=0, description="Number of RECORDED adjustments included; VOID rows excluded.")
    adjustment_net_amount: float = Field(description="DEBIT totals minus CREDIT totals across included adjustments.")
    adjustment_rollup: List[AdjustmentRollup] = Field(
        default_factory=list, description="Per-type roll-up sorted by adjustment_type."
    )
    warnings: List[CloseWarning] = Field(
        default_factory=list, description="Accepted readiness warnings recorded at lock time."
    )
    warning_note: Optional[str] = Field(
        default=None, description="Operator note supplied when warnings were accepted; null if none."
    )


class PriorPeriodBalance(BaseModel):
    period: str = Field(description="Prior period, YYYY-MM.")
    bank_closing_balance: float = Field(
        ge=0, description="Locked closing balance of BANK-OPER-01 for that period in decimal USD."
    )


class ReferenceRecord(BaseModel):
    record_type: Literal["CLIENT", "VENDOR", "EMPLOYEE", "ENGAGEMENT", "BANK_ACCOUNT"] = Field(
        description="Kind of reference row."
    )
    record_id: str = Field(description="Exact case-sensitive business ID.")
    name: str = Field(description="Human-readable reference name.")
    client_id: Optional[str] = Field(default=None, description="Owning client for ENGAGEMENT rows; null otherwise.")
    currency: Optional[str] = Field(default=None, description="USD for BANK_ACCOUNT rows; null otherwise.")


def _seed_close_periods() -> Dict[str, ClosePeriod]:
    periods: Dict[str, ClosePeriod] = {}
    for month in range(1, 10):
        start = date(FISCAL_YEAR, month, 1)
        if month == 12:
            end = date(FISCAL_YEAR, 12, 31)
        else:
            end = date(FISCAL_YEAR, month + 1, 1) - timedelta(days=1)
        locked = month < 9
        locked_at = None
        if locked:
            locked_at = f"{date(FISCAL_YEAR, month + 1, 2).isoformat()}T15:00:00+00:00"
        periods[f"{FISCAL_YEAR}-{month:02d}"] = ClosePeriod(
            period=f"{FISCAL_YEAR}-{month:02d}",
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            fiscal_year=FISCAL_YEAR,
            status="LOCKED" if locked else "OPEN",
            locked_at=locked_at,
            reopen_history=[],
        )
    return periods


def _seed_prior_period_balances() -> Dict[str, PriorPeriodBalance]:
    return {"2026-08": PriorPeriodBalance(period="2026-08", bank_closing_balance=401275.80)}


def _seed_reference_records() -> Dict[str, ReferenceRecord]:
    rows = [
        ReferenceRecord(record_type="CLIENT", record_id="C-0142", name="Cape Fear Utilities"),
        ReferenceRecord(record_type="CLIENT", record_id="C-0187", name="Piedmont Health Alliance"),
        ReferenceRecord(record_type="VENDOR", record_id="V-0031", name="Piedmont Research Partners"),
        ReferenceRecord(record_type="VENDOR", record_id="V-0044", name="Carolina Cloud Services"),
        ReferenceRecord(record_type="EMPLOYEE", record_id="EMP-0142", name="Jordan Ellis"),
        ReferenceRecord(record_type="EMPLOYEE", record_id="EMP-0207", name="Priya Raman"),
        ReferenceRecord(
            record_type="ENGAGEMENT",
            record_id="ENG-2026-0142",
            name="Cape Fear grid modernization",
            client_id="C-0142",
        ),
        ReferenceRecord(
            record_type="ENGAGEMENT",
            record_id="ENG-2026-0187",
            name="Piedmont Health operating model",
            client_id="C-0187",
        ),
        ReferenceRecord(
            record_type="BANK_ACCOUNT",
            record_id=OPERATING_ACCOUNT,
            name="MapleAdvisory operating account",
            currency="USD",
        ),
    ]
    return {f"{row.record_type}@{row.record_id}": row for row in rows}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-10-01T13:00:00+00:00",
        description="Console clock; timezone-aware ISO 8601 instant owned by the runtime.",
    )
    close_periods: Dict[str, ClosePeriod] = Field(
        default_factory=_seed_close_periods,
        description="FY2026 close periods keyed by period; 2026-01..2026-08 LOCKED, 2026-09 OPEN.",
    )
    received_ar_agings: Dict[str, ReceivedARAgingSnapshot] = Field(
        default_factory=dict,
        description="Every received AR aging version keyed as aging_id@version.",
    )
    received_ap_agings: Dict[str, ReceivedAPAgingSnapshot] = Field(
        default_factory=dict,
        description="Every received AP aging version keyed as aging_id@version.",
    )
    received_bank_reconciliations: Dict[str, ReceivedBankReconciliation] = Field(
        default_factory=dict,
        description="Every received bank-reconciliation version keyed as reconciliation_id@version.",
    )
    close_adjustments: Dict[str, CloseAdjustment] = Field(
        default_factory=dict,
        description="Controller-local adjustments keyed by adjustment_id.",
    )
    period_close_records: Dict[str, PeriodCloseRecord] = Field(
        default_factory=dict,
        description="Immutable lock records keyed as period@sequence.",
    )
    prior_period_balances: Dict[str, PriorPeriodBalance] = Field(
        default_factory=_seed_prior_period_balances,
        description="Read-only prior-period closing balances keyed by period.",
    )
    reference_records: Dict[str, ReferenceRecord] = Field(
        default_factory=_seed_reference_records,
        description="Static reference rows keyed as record_type@record_id.",
    )
    adjustment_seq: int = Field(
        default=0,
        description="Last issued ADJ-2026-09 number; counter owned by the runtime.",
    )


DATABASE_SCHEMA = [
    ReopenEvent,
    ClosePeriod,
    ReceivedARAgingSnapshot,
    ReceivedAPAgingSnapshot,
    ReceivedBankReconciliation,
    CloseAdjustment,
    AdjustmentRollup,
    CloseWarning,
    PeriodCloseRecord,
    PriorPeriodBalance,
    ReferenceRecord,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/close_periods", "/prior_period_balances", "/reference_records"],
    "advance": [
        "/received_ar_agings",
        "/received_ap_agings",
        "/received_bank_reconciliations",
    ],
    "protected": [
        "/reference_records/*/record_id",
        "/close_periods/*/period",
        "/close_adjustments/*/adjustment_id",
    ],
    "collections": {
        "/close_adjustments": {
            "key": "adjustment_id",
            "counter": "/adjustment_seq",
            "counter_prefix": "ADJ-2026-09-",
        }
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate authoring writes: received snapshots stay immutable and currentness stays derived."""
    if mode not in ("seed", "advance"):
        return

    families = (
        ("received_ar_agings", "aging_id"),
        ("received_ap_agings", "aging_id"),
        ("received_bank_reconciliations", "reconciliation_id"),
    )
    for family, id_field in families:
        prior = before.get(family) or {}
        current = after.get(family) or {}
        for key, row in prior.items():
            if key not in current:
                raise ValueError(
                    f"{family}[{key}] was deleted; received snapshots must be retained for audit."
                )
            if current[key] != row:
                raise ValueError(
                    f"{family}[{key}] was edited; received snapshots are immutable - "
                    f"ask the producer for a new version and import it instead."
                )
        highest: Dict[str, int] = {}
        for row in current.values():
            rid = row.get(id_field)
            version = int(row.get("version") or 0)
            if version > highest.get(rid, 0):
                highest[rid] = version
        for key, row in current.items():
            rid = row.get(id_field)
            expected = int(row.get("version") or 0) == highest.get(rid)
            if bool(row.get("is_current")) != expected:
                raise ValueError(
                    f"{family}[{key}].is_current must be {expected}: is_current is true only for the "
                    f"highest received version of {id_field} {rid}."
                )

    prior_records = before.get("period_close_records") or {}
    current_records = after.get("period_close_records") or {}
    for key, row in prior_records.items():
        if key not in current_records:
            raise ValueError(
                f"period_close_records[{key}] was deleted; locked close records are immutable history."
            )
        if current_records[key] != row:
            raise ValueError(
                f"period_close_records[{key}] was edited; a re-lock must add a new sequence instead."
            )
    for key, row in current_records.items():
        expected_key = f"{row.get('period')}@{row.get('sequence')}"
        if key != expected_key:
            raise ValueError(
                f"period_close_records[{key}] must be stored under {expected_key} (period@sequence)."
            )

    references = after.get("reference_records") or {}
    adjustments = after.get("close_adjustments") or {}
    for key, row in adjustments.items():
        if key != row.get("adjustment_id"):
            raise ValueError(
                f"close_adjustments[{key}] must be stored under its adjustment_id {row.get('adjustment_id')}."
            )
        status = row.get("status")
        if status == "VOID":
            if not row.get("voided_at") or not str(row.get("void_reason") or "").strip():
                raise ValueError(
                    f"close_adjustments[{key}] is VOID and must carry voided_at and a non-empty void_reason."
                )
        elif status == "RECORDED":
            if row.get("voided_at") is not None or row.get("void_reason") is not None:
                raise ValueError(
                    f"close_adjustments[{key}] is RECORDED and must have null voided_at and void_reason."
                )
        engagement_id = row.get("engagement_id")
        client_id = row.get("client_id")
        if engagement_id and client_id:
            engagement = references.get(f"ENGAGEMENT@{engagement_id}")
            if engagement is not None and engagement.get("client_id") != client_id:
                raise ValueError(
                    f"close_adjustments[{key}].engagement_id {engagement_id} belongs to client "
                    f"{engagement.get('client_id')}, not {client_id}."
                )

    if mode == "advance":
        prior_refs = before.get("reference_records") or {}
        current_refs = after.get("reference_records") or {}
        for key, row in prior_refs.items():
            if current_refs.get(key) != row:
                raise ValueError(
                    f"reference_records[{key}] changed; static reference rows are seed-only, not advance."
                )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class MonthEndClose:
    """The controller's console for MapleAdvisory's September 2026 close."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _install(self, candidate: MainModel) -> MainModel:
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return validated

    def _local_date(self) -> date:
        return _local_date(self.config.current_time)

    def _current_row(self, family: str, id_field: str, period: str):
        rows = list(getattr(self.config, family).values())
        highest = {}
        for row in rows:
            rid = getattr(row, id_field)
            current = highest.get(rid)
            if current is None or row.version > current.version:
                highest[rid] = row
        candidates = sorted(highest.values(), key=lambda r: getattr(r, id_field))
        preferred = [row for row in candidates if row.period == period]
        if preferred:
            preferred.sort(key=lambda r: (-r.version, getattr(r, id_field)))
            return preferred[0]
        return candidates[0] if candidates else None

    def _evaluate_aging(
        self,
        family: str,
        id_field: str,
        id_key: str,
        label: str,
        field_prefix: str,
        total_field: str,
        period: str,
        cutoff: str,
    ):
        row = self._current_row(family, id_field, period)
        blockers: List[dict] = []
        if row is None:
            blockers.append(
                {"field": field_prefix, "message": f"No {label} has been received for {period}."}
            )
            return (
                {
                    "received": False,
                    id_key: None,
                    "current_version": None,
                    "status": None,
                    "eligible": False,
                    "blockers": blockers,
                },
                blockers,
                None,
            )
        rid = getattr(row, id_field)
        if row.period != period:
            blockers.append(
                {
                    "field": f"{field_prefix}.period",
                    "message": f"{label} {rid} version {row.version} covers period {row.period}; {period} is required.",
                }
            )
        if row.as_of_date != cutoff:
            blockers.append(
                {
                    "field": f"{field_prefix}.as_of_date",
                    "message": (
                        f"{label} {rid} version {row.version} as_of_date {row.as_of_date} is not the "
                        f"{period} period end {cutoff}."
                    ),
                }
            )
        if row.status != "FINAL":
            blockers.append(
                {
                    "field": f"{field_prefix}.status",
                    "message": (
                        f"{label} {rid} version {row.version} status is {row.status}; FINAL is required for close."
                    ),
                }
            )
        total = _state_money(getattr(row, total_field))
        bucket_sum = (
            _state_money(row.current_amount)
            + _state_money(row.days_30)
            + _state_money(row.days_60)
            + _state_money(row.days_90_plus)
        )
        if bucket_sum != total:
            blockers.append(
                {
                    "field": f"{field_prefix}.{total_field}",
                    "message": (
                        f"{label} {rid} version {row.version} buckets sum to {_fmt(bucket_sum)} but "
                        f"{total_field} is {_fmt(total)}."
                    ),
                }
            )
        evidence = {
            "received": True,
            id_key: rid,
            "current_version": row.version,
            "status": row.status,
            "eligible": not blockers,
            "blockers": blockers,
        }
        return evidence, blockers, row

    def _evaluate_reconciliation(self, period: str, cutoff: str):
        row = self._current_row("received_bank_reconciliations", "reconciliation_id", period)
        blockers: List[dict] = []
        if row is None:
            blockers.append(
                {"field": "bank_reconciliation", "message": f"No bank reconciliation has been received for {period}."}
            )
            return (
                {
                    "received": False,
                    "current_reconciliation_id": None,
                    "current_version": None,
                    "status": None,
                    "eligible": False,
                    "blockers": blockers,
                },
                blockers,
                None,
            )
        rid = row.reconciliation_id
        if row.period != period:
            blockers.append(
                {
                    "field": "bank_reconciliation.period",
                    "message": (
                        f"Bank reconciliation {rid} version {row.version} covers period {row.period}; "
                        f"{period} is required."
                    ),
                }
            )
        if row.statement_date != cutoff:
            blockers.append(
                {
                    "field": "bank_reconciliation.statement_date",
                    "message": (
                        f"Bank reconciliation {rid} version {row.version} statement_date {row.statement_date} "
                        f"is not the {period} period end {cutoff}."
                    ),
                }
            )
        if row.account_id != OPERATING_ACCOUNT:
            blockers.append(
                {
                    "field": "bank_reconciliation.account_id",
                    "message": (
                        f"Bank reconciliation {rid} version {row.version} account_id {row.account_id} is not "
                        f"{OPERATING_ACCOUNT}."
                    ),
                }
            )
        if row.status != "BALANCED":
            blockers.append(
                {
                    "field": "bank_reconciliation.status",
                    "message": (
                        f"Bank reconciliation {rid} version {row.version} status is {row.status}; "
                        f"BALANCED is required for close."
                    ),
                }
            )
        opening = _state_money(row.opening_balance)
        closing = _state_money(row.closing_balance)
        cleared = _state_money(row.cleared_total)
        if opening + cleared != closing:
            blockers.append(
                {
                    "field": "bank_reconciliation.closing_balance",
                    "message": (
                        f"Bank reconciliation {rid} version {row.version} opening_balance {_fmt(opening)} plus "
                        f"cleared_total {_fmt(cleared)} does not equal closing_balance {_fmt(closing)}."
                    ),
                }
            )
        evidence = {
            "received": True,
            "current_reconciliation_id": rid,
            "current_version": row.version,
            "status": row.status,
            "eligible": not blockers,
            "blockers": blockers,
        }
        return evidence, blockers, row

    def _readiness(self, period: str):
        period_row = self.config.close_periods[period]
        cutoff = period_row.end_date
        ar_evidence, ar_blockers, ar_row = self._evaluate_aging(
            "received_ar_agings", "aging_id", "current_aging_id", "AR aging", "ar_aging", "total_ar", period, cutoff
        )
        ap_evidence, ap_blockers, ap_row = self._evaluate_aging(
            "received_ap_agings", "aging_id", "current_aging_id", "AP aging", "ap_aging", "total_ap", period, cutoff
        )
        rec_evidence, rec_blockers, rec_row = self._evaluate_reconciliation(period, cutoff)

        blockers: List[dict] = list(ar_blockers) + list(ap_blockers) + list(rec_blockers)
        open_prior = sorted(
            p
            for p, row in self.config.close_periods.items()
            if p < period and row.status != "LOCKED"
        )
        if open_prior:
            blockers.append(
                {
                    "field": "prior_periods",
                    "message": (
                        f"Earlier FY2026 periods {', '.join(open_prior)} are not locked; {period} cannot be "
                        f"locked until they are closed."
                    ),
                }
            )

        warnings: List[dict] = []
        if rec_row is not None:
            prior_period = _previous_period(period)
            prior = self.config.prior_period_balances.get(prior_period)
            if prior is not None:
                opening = _state_money(rec_row.opening_balance)
                prior_balance = _state_money(prior.bank_closing_balance)
                if opening != prior_balance:
                    warnings.append(
                        {
                            "code": "PRIOR_BALANCE_CONTINUITY",
                            "message": (
                                f"Reconciliation opening_balance {_fmt(opening)} does not equal {prior_period} "
                                f"locked bank closing balance {_fmt(prior_balance)}."
                            ),
                            "requires_note": True,
                        }
                    )

        records = [row for row in self.config.period_close_records.values() if row.period == period]
        latest = max(records, key=lambda r: r.sequence) if records else None
        stale = False
        if latest is not None:
            checks = (
                (ar_row, latest.consumed_ar_aging_id, latest.consumed_ar_aging_version, "aging_id"),
                (ap_row, latest.consumed_ap_aging_id, latest.consumed_ap_aging_version, "aging_id"),
                (
                    rec_row,
                    latest.consumed_reconciliation_id,
                    latest.consumed_reconciliation_version,
                    "reconciliation_id",
                ),
            )
            for row, consumed_id, consumed_version, attribute in checks:
                if row is None or getattr(row, attribute) != consumed_id or row.version != consumed_version:
                    stale = True

        if period_row.status == "LOCKED":
            close_state = "LOCKED_STALE" if stale else "LOCKED_CURRENT"
        else:
            close_state = "REOPENED" if records else "OPEN"

        report = {
            "period": period,
            "period_status": period_row.status,
            "close_state": close_state,
            "lockable": period_row.status == "OPEN" and not blockers,
            "blockers": blockers,
            "warnings": warnings,
            "stale_close": stale,
            "latest_close_sequence": latest.sequence if latest is not None else 0,
            "evidence": {
                "ar_aging": ar_evidence,
                "ap_aging": ap_evidence,
                "bank_reconciliation": rec_evidence,
            },
        }
        return report, {"ar": ar_row, "ap": ap_row, "rec": rec_row}

    def _adjustment_summary(self, period: str):
        recorded = [
            row
            for row in self.config.close_adjustments.values()
            if row.period == period and row.status == "RECORDED"
        ]
        groups = {}
        net_total = Decimal("0")
        for row in recorded:
            amount = _state_money(row.amount)
            group = groups.get(row.adjustment_type)
            if group is None:
                group = {"count": 0, "debit": Decimal("0"), "credit": Decimal("0")}
                groups[row.adjustment_type] = group
            group["count"] += 1
            if row.direction == "DEBIT":
                group["debit"] = group["debit"] + amount
            else:
                group["credit"] = group["credit"] + amount
        rollup: List[dict] = []
        for adjustment_type in sorted(groups):
            group = groups[adjustment_type]
            net = group["debit"] - group["credit"]
            net_total = net_total + net
            rollup.append(
                {
                    "adjustment_type": adjustment_type,
                    "count": group["count"],
                    "debit_total": _money_out(group["debit"]),
                    "credit_total": _money_out(group["credit"]),
                    "net_amount": _money_out(net),
                }
            )
        count = sum(group["count"] for group in groups.values())
        return count, _money_out(net_total), rollup

    def _check_subject(self, record_type: str, record_id: Optional[str], field: str):
        if record_id is None:
            return None
        _req_id(record_id, field)
        row = self.config.reference_records.get(f"{record_type}@{record_id}")
        if row is None:
            raise _Refusal(
                "unknown_reference",
                f"{field} {record_id} is not a known {record_type} in this console.",
                field,
            )
        return row

    # -- intake -------------------------------------------------------------

    @tool
    def import_ar_aging(
        self,
        aging_id: str,
        version: int,
        period: str,
        as_of_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        currency: str,
        total_ar: float,
        current_amount: float,
        days_30: float,
        days_60: float,
        days_90_plus: float,
        status: Literal["FINAL", "SUPERSEDED"],
    ) -> dict:
        """Receive one verbatim AR aging wire from ClientBilling for the September close.

        Stores the version unchanged, keeps earlier versions for audit, and marks only the highest
        received version current. A duplicate (aging_id, version) is refused with no write, and a
        period or date other than September 2026 is stored but blocks the close.

        Args:
            aging_id: Exact AR aging business ID from ClientBilling.
            version: Positive version starting at 1; the highest received version becomes current.
            period: YYYY-MM period in America/New_York.
            as_of_date: YYYY-MM-DD aging cutoff date.
            currency: Must be USD.
            total_ar: Total AR in decimal USD, non-negative, at most two decimals.
            current_amount: Current AR bucket in decimal USD.
            days_30: 1-30 day past-due bucket in decimal USD.
            days_60: 31-60 day past-due bucket in decimal USD.
            days_90_plus: 61-plus day past-due bucket in decimal USD.
            status: FINAL or SUPERSEDED.

        Returns:
            The stored version with every wire value plus received_at and is_current, or an error
            envelope with code duplicate_import, invalid_field, invalid_amount or invalid_aging_buckets.
        """
        try:
            aging_id = _req_id(aging_id, "aging_id")
            version = _req_int(version, "version", 1)
            period = _req_period(period)
            _req_date(as_of_date, "as_of_date")
            if currency != "USD":
                raise _Refusal("invalid_currency", "currency must be USD.", "currency")
            if status not in ("FINAL", "SUPERSEDED"):
                raise _Refusal("invalid_field", "status must be FINAL or SUPERSEDED.", "status")
            total = _req_money(total_ar, "total_ar")
            current = _req_money(current_amount, "current_amount")
            bucket_30 = _req_money(days_30, "days_30")
            bucket_60 = _req_money(days_60, "days_60")
            bucket_90 = _req_money(days_90_plus, "days_90_plus")
            bucket_sum = current + bucket_30 + bucket_60 + bucket_90
            if bucket_sum != total:
                raise _Refusal(
                    "invalid_aging_buckets",
                    (
                        f"current_amount + days_30 + days_60 + days_90_plus equal {_fmt(bucket_sum)} but "
                        f"total_ar is {_fmt(total)}; AR aging {aging_id} version {version} was not stored."
                    ),
                    "total_ar",
                )
            key = f"{aging_id}@{version}"
            if key in self.config.received_ar_agings:
                raise _Refusal(
                    "duplicate_import",
                    f"AR aging {aging_id} version {version} has already been received.",
                    "version",
                )
            candidate = self.config.model_copy(deep=True)
            candidate.received_ar_agings[key] = ReceivedARAgingSnapshot(
                aging_id=aging_id,
                version=version,
                period=period,
                as_of_date=as_of_date,
                currency=currency,
                total_ar=_money_out(total),
                current_amount=_money_out(current),
                days_30=_money_out(bucket_30),
                days_60=_money_out(bucket_60),
                days_90_plus=_money_out(bucket_90),
                status=status,
                received_at=self.config.current_time,
                is_current=True,
            )
            highest: Dict[str, int] = {}
            for row in candidate.received_ar_agings.values():
                if row.version > highest.get(row.aging_id, 0):
                    highest[row.aging_id] = row.version
            for row in candidate.received_ar_agings.values():
                row.is_current = row.version == highest.get(row.aging_id)
            validated = self._install(candidate)
            return validated.received_ar_agings[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_ap_aging(
        self,
        aging_id: str,
        version: int,
        period: str,
        as_of_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        currency: str,
        total_ap: float,
        current_amount: float,
        days_30: float,
        days_60: float,
        days_90_plus: float,
        status: Literal["FINAL", "SUPERSEDED"],
    ) -> dict:
        """Receive one verbatim AP aging wire from AccountsPayable for the September close.

        Stores the version unchanged, keeps earlier versions for audit, and marks only the highest
        received version current. A duplicate (aging_id, version) is refused with no write, and a
        period or date other than September 2026 is stored but blocks the close.

        Args:
            aging_id: Exact AP aging business ID from AccountsPayable.
            version: Positive version starting at 1; the highest received version becomes current.
            period: YYYY-MM period in America/New_York.
            as_of_date: YYYY-MM-DD aging cutoff date.
            currency: Must be USD.
            total_ap: Total AP in decimal USD, non-negative, at most two decimals.
            current_amount: Current AP bucket in decimal USD.
            days_30: 1-30 day past-due bucket in decimal USD.
            days_60: 31-60 day past-due bucket in decimal USD.
            days_90_plus: 61-plus day past-due bucket in decimal USD.
            status: FINAL or SUPERSEDED.

        Returns:
            The stored version with every wire value plus received_at and is_current, or an error
            envelope with code duplicate_import, invalid_field, invalid_amount or invalid_aging_buckets.
        """
        try:
            aging_id = _req_id(aging_id, "aging_id")
            version = _req_int(version, "version", 1)
            period = _req_period(period)
            _req_date(as_of_date, "as_of_date")
            if currency != "USD":
                raise _Refusal("invalid_currency", "currency must be USD.", "currency")
            if status not in ("FINAL", "SUPERSEDED"):
                raise _Refusal("invalid_field", "status must be FINAL or SUPERSEDED.", "status")
            total = _req_money(total_ap, "total_ap")
            current = _req_money(current_amount, "current_amount")
            bucket_30 = _req_money(days_30, "days_30")
            bucket_60 = _req_money(days_60, "days_60")
            bucket_90 = _req_money(days_90_plus, "days_90_plus")
            bucket_sum = current + bucket_30 + bucket_60 + bucket_90
            if bucket_sum != total:
                raise _Refusal(
                    "invalid_aging_buckets",
                    (
                        f"current_amount + days_30 + days_60 + days_90_plus equal {_fmt(bucket_sum)} but "
                        f"total_ap is {_fmt(total)}; AP aging {aging_id} version {version} was not stored."
                    ),
                    "total_ap",
                )
            key = f"{aging_id}@{version}"
            if key in self.config.received_ap_agings:
                raise _Refusal(
                    "duplicate_import",
                    f"AP aging {aging_id} version {version} has already been received.",
                    "version",
                )
            candidate = self.config.model_copy(deep=True)
            candidate.received_ap_agings[key] = ReceivedAPAgingSnapshot(
                aging_id=aging_id,
                version=version,
                period=period,
                as_of_date=as_of_date,
                currency=currency,
                total_ap=_money_out(total),
                current_amount=_money_out(current),
                days_30=_money_out(bucket_30),
                days_60=_money_out(bucket_60),
                days_90_plus=_money_out(bucket_90),
                status=status,
                received_at=self.config.current_time,
                is_current=True,
            )
            highest: Dict[str, int] = {}
            for row in candidate.received_ap_agings.values():
                if row.version > highest.get(row.aging_id, 0):
                    highest[row.aging_id] = row.version
            for row in candidate.received_ap_agings.values():
                row.is_current = row.version == highest.get(row.aging_id)
            validated = self._install(candidate)
            return validated.received_ap_agings[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_bank_reconciliation(
        self,
        reconciliation_id: str,
        version: int,
        period: str,
        account_id: str,
        statement_date: Annotated[str, Field(json_schema_extra={"format": "date"})],
        opening_balance: float,
        closing_balance: float,
        cleared_total: float,
        outstanding_total: float,
        currency: str,
        status: Literal["BALANCED", "EXCEPTION"],
    ) -> dict:
        """Receive one verbatim bank-reconciliation wire from TreasuryOperations for the September close.

        Stores the version unchanged and marks only the highest received version current. BALANCED
        requires opening_balance plus cleared_total to equal closing_balance exactly; EXCEPTION may
        fail that identity and is stored as an ineligible but readable version. outstanding_total is
        memo only. A duplicate (reconciliation_id, version) is refused with no write.

        Args:
            reconciliation_id: Exact reconciliation business ID from TreasuryOperations.
            version: Positive version starting at 1; the highest received version becomes current.
            period: YYYY-MM period in America/New_York.
            account_id: Must be BANK-OPER-01, the MapleAdvisory operating account.
            statement_date: YYYY-MM-DD bank statement date.
            opening_balance: Opening balance in decimal USD, non-negative.
            closing_balance: Closing balance in decimal USD, non-negative.
            cleared_total: Cleared total in decimal USD, non-negative.
            outstanding_total: Outstanding total in decimal USD; memo only.
            currency: Must be USD.
            status: BALANCED or EXCEPTION.

        Returns:
            The stored version with every wire value plus received_at and is_current, or an error
            envelope such as duplicate_import, invalid_account or unbalanced_reconciliation.
        """
        try:
            reconciliation_id = _req_id(reconciliation_id, "reconciliation_id")
            version = _req_int(version, "version", 1)
            period = _req_period(period)
            account_id = _req_id(account_id, "account_id")
            _req_date(statement_date, "statement_date")
            if currency != "USD":
                raise _Refusal("invalid_currency", "currency must be USD.", "currency")
            if status not in ("BALANCED", "EXCEPTION"):
                raise _Refusal("invalid_field", "status must be BALANCED or EXCEPTION.", "status")
            if account_id != OPERATING_ACCOUNT:
                raise _Refusal(
                    "invalid_account",
                    (
                        f"account_id {account_id} is not the MapleAdvisory operating account "
                        f"{OPERATING_ACCOUNT}."
                    ),
                    "account_id",
                )
            opening = _req_money(opening_balance, "opening_balance")
            closing = _req_money(closing_balance, "closing_balance")
            cleared = _req_money(cleared_total, "cleared_total")
            outstanding = _req_money(outstanding_total, "outstanding_total")
            if status == "BALANCED" and opening + cleared != closing:
                raise _Refusal(
                    "unbalanced_reconciliation",
                    (
                        f"opening_balance {_fmt(opening)} plus cleared_total {_fmt(cleared)} equals "
                        f"{_fmt(opening + cleared)}, not closing_balance {_fmt(closing)}; "
                        f"send status EXCEPTION for an unresolved variance."
                    ),
                    "closing_balance",
                )
            key = f"{reconciliation_id}@{version}"
            if key in self.config.received_bank_reconciliations:
                raise _Refusal(
                    "duplicate_import",
                    f"Bank reconciliation {reconciliation_id} version {version} has already been received.",
                    "version",
                )
            candidate = self.config.model_copy(deep=True)
            candidate.received_bank_reconciliations[key] = ReceivedBankReconciliation(
                reconciliation_id=reconciliation_id,
                version=version,
                period=period,
                account_id=account_id,
                statement_date=statement_date,
                opening_balance=_money_out(opening),
                closing_balance=_money_out(closing),
                cleared_total=_money_out(cleared),
                outstanding_total=_money_out(outstanding),
                currency=currency,
                status=status,
                received_at=self.config.current_time,
                is_current=True,
            )
            highest: Dict[str, int] = {}
            for row in candidate.received_bank_reconciliations.values():
                if row.version > highest.get(row.reconciliation_id, 0):
                    highest[row.reconciliation_id] = row.version
            for row in candidate.received_bank_reconciliations.values():
                row.is_current = row.version == highest.get(row.reconciliation_id)
            validated = self._install(candidate)
            return validated.received_bank_reconciliations[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    # -- readback of received evidence --------------------------------------

    @tool
    def list_ar_agings(
        self,
        aging_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["FINAL", "SUPERSEDED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List every received AR aging version, including non-current and superseded rows.

        Args:
            aging_id: Optional exact AR aging ID filter; omit to return all aging IDs.
            version: Optional exact version filter.
            status: Optional status filter, FINAL or SUPERSEDED.
            current_only: When true return only the current version of each aging_id; defaults to false.

        Returns:
            An items array of AR aging versions (all wire values plus received_at and is_current)
            sorted by aging_id then version, and an integer count.
        """
        try:
            if aging_id is not None:
                aging_id = _req_id(aging_id, "aging_id")
            if version is not None:
                version = _req_int(version, "version", 1)
            if status is not None and status not in ("FINAL", "SUPERSEDED"):
                raise _Refusal("invalid_field", "status must be FINAL or SUPERSEDED.", "status")
            if current_only is None:
                only_current = False
            elif isinstance(current_only, bool):
                only_current = current_only
            else:
                raise _Refusal("invalid_field", "current_only must be a boolean.", "current_only")
        except _Refusal as exc:
            return exc.envelope()
        rows = sorted(
            self.config.received_ar_agings.values(), key=lambda r: (r.aging_id, r.version)
        )
        items = []
        for row in rows:
            if aging_id is not None and row.aging_id != aging_id:
                continue
            if version is not None and row.version != version:
                continue
            if status is not None and row.status != status:
                continue
            if only_current and not row.is_current:
                continue
            items.append(row.model_dump())
        return {"items": items, "count": len(items)}

    @tool
    def list_ap_agings(
        self,
        aging_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["FINAL", "SUPERSEDED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List every received AP aging version, including non-current and superseded rows.

        Args:
            aging_id: Optional exact AP aging ID filter; omit to return all aging IDs.
            version: Optional exact version filter.
            status: Optional status filter, FINAL or SUPERSEDED.
            current_only: When true return only the current version of each aging_id; defaults to false.

        Returns:
            An items array of AP aging versions (all wire values plus received_at and is_current)
            sorted by aging_id then version, and an integer count.
        """
        try:
            if aging_id is not None:
                aging_id = _req_id(aging_id, "aging_id")
            if version is not None:
                version = _req_int(version, "version", 1)
            if status is not None and status not in ("FINAL", "SUPERSEDED"):
                raise _Refusal("invalid_field", "status must be FINAL or SUPERSEDED.", "status")
            if current_only is None:
                only_current = False
            elif isinstance(current_only, bool):
                only_current = current_only
            else:
                raise _Refusal("invalid_field", "current_only must be a boolean.", "current_only")
        except _Refusal as exc:
            return exc.envelope()
        rows = sorted(
            self.config.received_ap_agings.values(), key=lambda r: (r.aging_id, r.version)
        )
        items = []
        for row in rows:
            if aging_id is not None and row.aging_id != aging_id:
                continue
            if version is not None and row.version != version:
                continue
            if status is not None and row.status != status:
                continue
            if only_current and not row.is_current:
                continue
            items.append(row.model_dump())
        return {"items": items, "count": len(items)}

    @tool
    def list_bank_reconciliations(
        self,
        reconciliation_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[Literal["BALANCED", "EXCEPTION"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List every received bank-reconciliation version, including non-current and exception rows.

        Args:
            reconciliation_id: Optional exact reconciliation ID filter.
            version: Optional exact version filter.
            status: Optional status filter, BALANCED or EXCEPTION.
            current_only: When true return only the current version of each ID; defaults to false.

        Returns:
            An items array of reconciliation versions (all wire values plus received_at and
            is_current) sorted by reconciliation_id then version, and an integer count.
        """
        try:
            if reconciliation_id is not None:
                reconciliation_id = _req_id(reconciliation_id, "reconciliation_id")
            if version is not None:
                version = _req_int(version, "version", 1)
            if status is not None and status not in ("BALANCED", "EXCEPTION"):
                raise _Refusal("invalid_field", "status must be BALANCED or EXCEPTION.", "status")
            if current_only is None:
                only_current = False
            elif isinstance(current_only, bool):
                only_current = current_only
            else:
                raise _Refusal("invalid_field", "current_only must be a boolean.", "current_only")
        except _Refusal as exc:
            return exc.envelope()
        rows = sorted(
            self.config.received_bank_reconciliations.values(),
            key=lambda r: (r.reconciliation_id, r.version),
        )
        items = []
        for row in rows:
            if reconciliation_id is not None and row.reconciliation_id != reconciliation_id:
                continue
            if version is not None and row.version != version:
                continue
            if status is not None and row.status != status:
                continue
            if only_current and not row.is_current:
                continue
            items.append(row.model_dump())
        return {"items": items, "count": len(items)}

    # -- close periods and readiness ---------------------------------------

    @tool
    def list_close_periods(self, period: Optional[str] = None) -> dict:
        """List FY2026 close periods with lock status and reopen history.

        Args:
            period: Optional YYYY-MM filter; omit to return every seeded period.

        Returns:
            An items array of periods (period, start_date, end_date, fiscal_year, status, locked_at,
            reopen_history) sorted by period, and an integer count.
        """
        try:
            if period is not None:
                period = _req_period(period)
        except _Refusal as exc:
            return exc.envelope()
        rows = sorted(self.config.close_periods.values(), key=lambda r: r.period)
        items = [
            row.model_dump() for row in rows if period is None or row.period == period
        ]
        return {"items": items, "count": len(items)}

    @tool
    def evaluate_close_readiness(self, period: str) -> dict:
        """Evaluate a close period against the current highest received evidence without writing.

        Selects the highest received version of each evidence family and reports eligibility:
        FINAL status, period and cutoff dates matching the period end, USD, bucket totals equal to
        total_ar or total_ap, BALANCED reconciliation whose opening_balance plus cleared_total equals
        closing_balance. Missing or ineligible evidence and any unlocked earlier FY2026 period are
        blockers; an opening_balance that differs from the prior period's locked bank closing balance
        is a warning needing a note at lock.

        Args:
            period: Period to evaluate; must be 2026-09.

        Returns:
            An object with period, period_status, close_state (OPEN, LOCKED_CURRENT, LOCKED_STALE or
            REOPENED), lockable, blockers, warnings with requires_note, stale_close,
            latest_close_sequence and per-family evidence detail.
        """
        try:
            period = _req_period(period)
            if period not in self.config.close_periods:
                raise _Refusal(
                    "unknown_period", f"Period {period} is not an FY2026 period in this console.", "period"
                )
            if period != CLOSE_PERIOD:
                raise _Refusal(
                    "unsupported_period", "MonthEndClose evaluates the FY2026 close only for 2026-09.", "period"
                )
        except _Refusal as exc:
            return exc.envelope()
        report, _rows = self._readiness(period)
        return report

    # -- controller-local adjustments --------------------------------------

    @tool
    def record_close_adjustment(
        self,
        period: str,
        adjustment_type: Literal["ACCRUAL", "DEFERRAL", "RECLASS"],
        amount: float,
        direction: Literal["DEBIT", "CREDIT"],
        reason: str,
        client_id: Optional[str] = None,
        vendor_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        engagement_id: Optional[str] = None,
    ) -> dict:
        """Record a controller-local adjusting entry for an open, already-ended period.

        The entry exists only in MonthEndClose and is never posted to a peer subledger. The period
        must be OPEN and its end date must have passed in America/New_York; any supplied client,
        vendor, employee or engagement must be a known reference row, and a supplied engagement must
        belong to a supplied client.

        Args:
            period: Period to adjust; 2026-09 while it is OPEN.
            adjustment_type: ACCRUAL, DEFERRAL or RECLASS.
            amount: Positive decimal USD amount above 0.00, at most two decimals.
            direction: DEBIT or CREDIT.
            reason: Required non-empty narrative explaining the adjustment.
            client_id: Optional existing client ID from list_reference_records.
            vendor_id: Optional existing vendor ID.
            employee_id: Optional existing employee ID.
            engagement_id: Optional existing engagement ID.

        Returns:
            The RECORDED adjustment with its new adjustment_id, recorded_at, subjects and null void
            fields, or an error envelope such as period_locked, period_not_ended or unknown_reference.
        """
        try:
            period = _req_period(period)
            if adjustment_type not in ("ACCRUAL", "DEFERRAL", "RECLASS"):
                raise _Refusal(
                    "invalid_field", "adjustment_type must be ACCRUAL, DEFERRAL or RECLASS.", "adjustment_type"
                )
            if direction not in ("DEBIT", "CREDIT"):
                raise _Refusal("invalid_field", "direction must be DEBIT or CREDIT.", "direction")
            amount_value = _req_money(amount, "amount", positive=True)
            reason = _req_text(reason, "reason")
            period_row = self.config.close_periods.get(period)
            if period_row is None:
                raise _Refusal(
                    "unknown_period", f"Period {period} is not an FY2026 period in this console.", "period"
                )
            if period_row.status != "OPEN":
                raise _Refusal(
                    "period_locked",
                    (
                        f"Period {period} is locked; reopen_close_period is required before recording an "
                        f"adjustment."
                    ),
                    "period",
                )
            period_end = date.fromisoformat(period_row.end_date)
            if self._local_date() <= period_end:
                raise _Refusal(
                    "period_not_ended",
                    (
                        f"Period {period} ends {period_row.end_date} in America/New_York; adjustments can "
                        f"only be recorded once the period has ended."
                    ),
                    "period",
                )
            engagement = self._check_subject("ENGAGEMENT", engagement_id, "engagement_id")
            client = self._check_subject("CLIENT", client_id, "client_id")
            self._check_subject("VENDOR", vendor_id, "vendor_id")
            self._check_subject("EMPLOYEE", employee_id, "employee_id")
            if engagement is not None and client is not None and engagement.client_id != client.record_id:
                raise _Refusal(
                    "subject_mismatch",
                    (
                        f"engagement_id {engagement.record_id} belongs to client {engagement.client_id}, "
                        f"not {client.record_id}."
                    ),
                    "engagement_id",
                )
            candidate = self.config.model_copy(deep=True)
            sequence = self.config.adjustment_seq
            while True:
                sequence += 1
                adjustment_id = f"ADJ-2026-09-{sequence:04d}"
                if adjustment_id not in candidate.close_adjustments:
                    break
            candidate.adjustment_seq = sequence
            candidate.close_adjustments[adjustment_id] = CloseAdjustment(
                adjustment_id=adjustment_id,
                period=period,
                adjustment_type=adjustment_type,
                amount=_money_out(amount_value),
                direction=direction,
                reason=reason,
                client_id=client_id,
                vendor_id=vendor_id,
                employee_id=employee_id,
                engagement_id=engagement_id,
                status="RECORDED",
                recorded_at=self.config.current_time,
                voided_at=None,
                void_reason=None,
            )
            validated = self._install(candidate)
            return validated.close_adjustments[adjustment_id].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def void_close_adjustment(self, adjustment_id: str, reason: str) -> dict:
        """Void one recorded controller-local adjustment while its period is open.

        The row remains readable as audit with the void reason and instant, and it is excluded from
        every later close roll-up. A locked period must be reopened before voiding.

        Args:
            adjustment_id: Local adjustment_id returned by record_close_adjustment.
            reason: Required non-empty reason for the void.

        Returns:
            The adjustment with status VOID, voided_at and void_reason set, or an error envelope such
            as unknown_adjustment, already_voided or period_locked.
        """
        try:
            adjustment_id = _req_id(adjustment_id, "adjustment_id")
            reason = _req_text(reason, "reason")
            adjustment = self.config.close_adjustments.get(adjustment_id)
            if adjustment is None:
                raise _Refusal(
                    "unknown_adjustment",
                    f"Adjustment {adjustment_id} is not recorded in this console.",
                    "adjustment_id",
                )
            period_row = self.config.close_periods.get(adjustment.period)
            if period_row is None or period_row.status != "OPEN":
                raise _Refusal(
                    "period_locked",
                    (
                        f"Period {adjustment.period} is locked; reopen_close_period is required before "
                        f"voiding adjustment {adjustment_id}."
                    ),
                    "adjustment_id",
                )
            if adjustment.status == "VOID":
                raise _Refusal(
                    "already_voided",
                    f"Adjustment {adjustment_id} was already voided at {adjustment.voided_at}.",
                    "adjustment_id",
                )
            candidate = self.config.model_copy(deep=True)
            row = candidate.close_adjustments[adjustment_id]
            row.status = "VOID"
            row.voided_at = self.config.current_time
            row.void_reason = reason
            validated = self._install(candidate)
            return validated.close_adjustments[adjustment_id].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_close_adjustments(
        self,
        period: Optional[str] = None,
        status: Optional[Literal["RECORDED", "VOID"]] = None,
        adjustment_id: Optional[str] = None,
    ) -> dict:
        """List controller-local adjustments, including voided rows and their reasons.

        Args:
            period: Optional YYYY-MM period filter.
            status: Optional status filter, RECORDED or VOID.
            adjustment_id: Optional exact adjustment_id filter.

        Returns:
            An items array of adjustments (type, amount, direction, reason, subjects, status, void
            detail) sorted by adjustment_id, and an integer count.
        """
        try:
            if period is not None:
                period = _req_period(period)
            if status is not None and status not in ("RECORDED", "VOID"):
                raise _Refusal("invalid_field", "status must be RECORDED or VOID.", "status")
            if adjustment_id is not None:
                adjustment_id = _req_id(adjustment_id, "adjustment_id")
        except _Refusal as exc:
            return exc.envelope()
        rows = sorted(self.config.close_adjustments.values(), key=lambda r: r.adjustment_id)
        items = []
        for row in rows:
            if period is not None and row.period != period:
                continue
            if status is not None and row.status != status:
                continue
            if adjustment_id is not None and row.adjustment_id != adjustment_id:
                continue
            items.append(row.model_dump())
        return {"items": items, "count": len(items)}

    # -- lock / reopen ------------------------------------------------------

    @tool
    def lock_close_period(self, period: str, warning_note: Optional[str] = None) -> dict:
        """Lock a period against its current evidence and recorded adjustments.

        Re-evaluates readiness at the lock instant: all three current snapshots must be present and
        eligible, every earlier FY2026 period must already be LOCKED, the period end must have passed
        in America/New_York and the period must be OPEN. Readiness warnings do not block but require a
        non-empty warning_note, which is stored on the immutable close record.

        Args:
            period: Period to lock; must be 2026-09 and OPEN.
            warning_note: Non-empty note required when evaluate_close_readiness reports warnings;
                ignored when there are none.

        Returns:
            The new immutable close record naming the consumed aging and reconciliation versions,
            totals, adjustment roll-up and accepted warnings, or an error envelope such as
            close_not_ready (with an errors list), period_locked or warning_note_required.
        """
        try:
            period = _req_period(period)
            period_row = self.config.close_periods.get(period)
            if period_row is None:
                raise _Refusal(
                    "unknown_period", f"Period {period} is not an FY2026 period in this console.", "period"
                )
            if period != CLOSE_PERIOD:
                raise _Refusal("unsupported_period", "Only 2026-09 can be locked in this console.", "period")
            if period_row.status == "LOCKED":
                raise _Refusal(
                    "period_locked",
                    (
                        f"Period {period} is already locked; reopen_close_period is required before locking "
                        f"again."
                    ),
                    "period",
                )
            if self._local_date() <= date.fromisoformat(period_row.end_date):
                raise _Refusal(
                    "period_not_ended",
                    (
                        f"Period {period} ends {period_row.end_date} in America/New_York; it cannot be locked "
                        f"until that date has passed."
                    ),
                    "period",
                )
            open_prior = sorted(
                p
                for p, row in self.config.close_periods.items()
                if p < period and row.status != "LOCKED"
            )
            if open_prior:
                raise _Refusal(
                    "prior_period_open",
                    (
                        f"Earlier FY2026 periods {', '.join(open_prior)} are not locked; close them before "
                        f"{period}."
                    ),
                    "period",
                )
            report, rows = self._readiness(period)
            blockers = report["blockers"]
            if blockers:
                count = len(blockers)
                suffix = "blocker remains" if count == 1 else "blockers remain"
                raise _Refusal(
                    "close_not_ready",
                    f"September 2026 cannot be locked; {count} readiness {suffix}.",
                    None,
                    errors=blockers,
                )
            warnings = report["warnings"]
            note: Optional[str] = None
            if warnings:
                if not isinstance(warning_note, str) or not warning_note.strip():
                    raise _Refusal(
                        "warning_note_required",
                        (
                            "Locking requires a non-empty warning_note because readiness reports: "
                            + "; ".join(w["code"] for w in warnings)
                            + "."
                        ),
                        "warning_note",
                    )
                note = warning_note
            ar_row = rows["ar"]
            ap_row = rows["ap"]
            rec_row = rows["rec"]
            adjustment_count, adjustment_net, rollup = self._adjustment_summary(period)
            candidate = self.config.model_copy(deep=True)
            sequence = 0
            for row in candidate.period_close_records.values():
                if row.period == period and row.sequence > sequence:
                    sequence = row.sequence
            sequence += 1
            key = f"{period}@{sequence}"
            candidate.period_close_records[key] = PeriodCloseRecord(
                period=period,
                sequence=sequence,
                locked_at=self.config.current_time,
                consumed_ar_aging_id=ar_row.aging_id,
                consumed_ar_aging_version=ar_row.version,
                consumed_ap_aging_id=ap_row.aging_id,
                consumed_ap_aging_version=ap_row.version,
                consumed_reconciliation_id=rec_row.reconciliation_id,
                consumed_reconciliation_version=rec_row.version,
                total_ar=_money_out(_state_money(ar_row.total_ar)),
                total_ap=_money_out(_state_money(ap_row.total_ap)),
                closing_balance=_money_out(_state_money(rec_row.closing_balance)),
                cleared_total=_money_out(_state_money(rec_row.cleared_total)),
                outstanding_total=_money_out(_state_money(rec_row.outstanding_total)),
                adjustment_count=adjustment_count,
                adjustment_net_amount=adjustment_net,
                adjustment_rollup=[AdjustmentRollup(**item) for item in rollup],
                warnings=[CloseWarning(code=row["code"], message=row["message"]) for row in warnings],
                warning_note=note,
            )
            candidate.close_periods[period].status = "LOCKED"
            candidate.close_periods[period].locked_at = self.config.current_time
            validated = self._install(candidate)
            return validated.period_close_records[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def reopen_close_period(self, period: str, reason: str) -> dict:
        """Reopen the locked September 2026 period so corrected evidence can be received and re-locked.

        Prior close records and received snapshots are untouched; the reopen is appended to the
        period's reopen history. After reopening, imports remain allowed, adjustments can be recorded
        or voided, and lock_close_period creates the next sequence.

        Args:
            period: Period to reopen; must be 2026-09 and LOCKED.
            reason: Required non-empty reason for reopening.

        Returns:
            The period row with status OPEN, locked_at null and the appended reopen_history entry, or
            an error envelope such as not_locked, unsupported_period or unknown_period.
        """
        try:
            period = _req_period(period)
            reason = _req_text(reason, "reason")
            period_row = self.config.close_periods.get(period)
            if period_row is None:
                raise _Refusal(
                    "unknown_period", f"Period {period} is not an FY2026 period in this console.", "period"
                )
            if period != CLOSE_PERIOD:
                raise _Refusal("unsupported_period", "Only 2026-09 can be reopened in this console.", "period")
            if period_row.status != "LOCKED":
                raise _Refusal(
                    "not_locked",
                    f"Period {period} is already open; only a locked period can be reopened.",
                    "period",
                )
            candidate = self.config.model_copy(deep=True)
            row = candidate.close_periods[period]
            row.reopen_history.append(
                ReopenEvent(reopened_at=self.config.current_time, reason=reason)
            )
            row.status = "OPEN"
            row.locked_at = None
            validated = self._install(candidate)
            return validated.close_periods[period].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_close_records(
        self, period: Optional[str] = None, sequence: Optional[int] = None
    ) -> dict:
        """List every immutable lock record with consumed versions, totals and adjustment roll-up.

        Args:
            period: Optional exact YYYY-MM period filter.
            sequence: Optional exact lock sequence filter.

        Returns:
            An items array of close records including consumed evidence IDs and versions, totals,
            adjustment_rollup, accepted warnings and is_latest (true for the highest sequence of its
            period), sorted by period then sequence, and an integer count.
        """
        try:
            if period is not None:
                period = _req_period(period)
            if sequence is not None:
                sequence = _req_int(sequence, "sequence", 1)
        except _Refusal as exc:
            return exc.envelope()
        rows = sorted(
            self.config.period_close_records.values(), key=lambda r: (r.period, r.sequence)
        )
        latest: Dict[str, int] = {}
        for row in rows:
            if row.sequence > latest.get(row.period, 0):
                latest[row.period] = row.sequence
        items = []
        for row in rows:
            if period is not None and row.period != period:
                continue
            if sequence is not None and row.sequence != sequence:
                continue
            item = row.model_dump()
            item["is_latest"] = row.sequence == latest.get(row.period)
            items.append(item)
        return {"items": items, "count": len(items)}

    # -- reference data -----------------------------------------------------

    @tool
    def list_reference_records(
        self,
        record_type: Literal["CLIENT", "VENDOR", "EMPLOYEE", "ENGAGEMENT", "BANK_ACCOUNT"],
        record_id: Optional[str] = None,
    ) -> dict:
        """List static reference rows used to validate adjustment subjects and the bank account.

        Args:
            record_type: CLIENT, VENDOR, EMPLOYEE, ENGAGEMENT or BANK_ACCOUNT.
            record_id: Optional exact case-sensitive reference ID filter.

        Returns:
            An items array of reference rows with record_type, record_id and name (ENGAGEMENT rows
            also carry client_id, BANK_ACCOUNT rows carry currency) sorted by record_id, and a count.
        """
        try:
            if record_type not in ("CLIENT", "VENDOR", "EMPLOYEE", "ENGAGEMENT", "BANK_ACCOUNT"):
                raise _Refusal(
                    "invalid_field",
                    "record_type must be CLIENT, VENDOR, EMPLOYEE, ENGAGEMENT or BANK_ACCOUNT.",
                    "record_type",
                )
            if record_id is not None:
                record_id = _req_id(record_id, "record_id")
        except _Refusal as exc:
            return exc.envelope()
        rows = sorted(self.config.reference_records.values(), key=lambda r: r.record_id)
        items = []
        for row in rows:
            if row.record_type != record_type:
                continue
            if record_id is not None and row.record_id != record_id:
                continue
            item = {
                "record_type": row.record_type,
                "record_id": row.record_id,
                "name": row.name,
            }
            if row.record_type == "ENGAGEMENT":
                item["client_id"] = row.client_id
            if row.record_type == "BANK_ACCOUNT":
                item["currency"] = row.currency
            items.append(item)
        return {"items": items, "count": len(items)}


TOOL_CLASS = MonthEndClose

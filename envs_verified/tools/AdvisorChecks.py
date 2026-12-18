"""AdvisorChecks: the compliance analysis desk at Fernwell Partners."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool

try:  # pragma: no cover - depends on the platform tz database
    from zoneinfo import ZoneInfo

    _PACIFIC = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    _PACIFIC = None

ANALYST = "Ines Halloran"
DEFAULT_CURRENT_TIME = "2026-07-20T15:00:00+00:00"
SEED_HOUSEHOLD_ID = "hh_okonkwo"
SEED_TAXABLE_ID = "acct_okonkwo_taxable"
SEED_IRA_ID = "acct_okonkwo_ira"
SEED_SNAPSHOT_REF = "snap_0001"
SEED_RUN_REF = "run_0001"
SEED_VALUATION_DATE = "2026-07-17"

KEY_ORDER: List[str] = [
    "single_issuer_cap",
    "sector_cap_utilities",
    "liquidity_floor",
    "leveraged_borrowing",
    "excluded_issuers",
]
PERCENT_KEYS = {"single_issuer_cap", "sector_cap_utilities", "liquidity_floor"}
KEY_UNITS: Dict[str, str] = {
    "single_issuer_cap": "percent_of_account_market_value",
    "sector_cap_utilities": "percent_of_account_market_value",
    "liquidity_floor": "percent_of_account_market_value",
    "leveraged_borrowing": "prohibition",
    "excluded_issuers": "issuer_or_class_exclusion",
}
ACCOUNT_TYPE_ORDER = {"taxable_brokerage": 0, "traditional_ira": 1}

AccountType = Literal["taxable_brokerage", "traditional_ira"]
RestrictionKey = Literal[
    "single_issuer_cap",
    "sector_cap_utilities",
    "liquidity_floor",
    "leveraged_borrowing",
    "excluded_issuers",
]
RuleStatus = Literal["durable", "exception", "revoked"]
RuleUnit = Literal[
    "percent_of_account_market_value",
    "usd_amount",
    "prohibition",
    "issuer_or_class_exclusion",
]
SecurityType = Literal["common_stock", "mutual_fund", "cash_equivalent", "aggregate_other"]
SnapshotStatus = Literal["current", "superseded"]
RunStatus = Literal["draft", "completed", "superseded"]
Verdict = Literal["pass", "fail", "not_governed"]
TreatedAs = Literal[
    "issuer",
    "sector_member",
    "non_utilities_issuer",
    "cash_equivalent",
    "diversified_fund",
    "aggregate_remainder",
    "other_position",
    "excluded_subject",
    "revoked_exclusion_subject",
]
ResultFlag = Literal[
    "at_limit_zero_headroom",
    "exception_expires",
    "revoked_exclusion_matched",
    "excluded_issuer_held",
    "no_rule_recorded_for_account",
]
AmendmentClassification = Literal[
    "touched_by_amendment",
    "untouched_unchanged",
    "unexpected_change",
    "changed_outside_amendment",
    "not_applicable",
]


class _Refusal(Exception):
    """A controlled refusal carrying the member's error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        field: Optional[str] = None,
        detail: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.detail = detail

    def envelope(self) -> dict:
        errors: List[dict] = []
        if self.field is not None:
            errors.append({"field": self.field, "message": self.detail or self.message})
        return {"error": {"code": self.code, "message": self.message, "errors": errors}}


# ---------------------------------------------------------------------------
# scalar helpers
# ---------------------------------------------------------------------------


def _num(value: object, field: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise _Refusal(
            "validation_error",
            f"{field} must be a finite number",
            field,
            "a JSON number is required",
        )
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise _Refusal(
                "validation_error",
                f"{field} must be a finite number",
                field,
                "infinity and NaN are not accepted",
            )
        result = Decimal(str(value))
    else:
        raise _Refusal(
            "validation_error",
            f"{field} must be a finite number",
            field,
            f"received {type(value).__name__}",
        )
    if not result.is_finite():
        raise _Refusal(
            "validation_error",
            f"{field} must be a finite number",
            field,
            "infinity and NaN are not accepted",
        )
    return result


def _pct_of(numerator: Decimal, denominator: Decimal) -> Decimal:
    if denominator == 0:
        return Decimal(0)
    return numerator / denominator * Decimal(100)


def _usd_out(amount: Decimal) -> float:
    return float(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _pct_out(pct: Decimal) -> float:
    return float(pct.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


def _usd_text(amount: Decimal) -> str:
    return f"{amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f}"


def _pct_text(pct: Decimal) -> str:
    return f"{pct.quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}"


def _parse_date(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "validation_error",
            f"{field} must be an ISO date string",
            field,
            "expected YYYY-MM-DD",
        )
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "validation_error",
            f"{field} must be an ISO calendar date",
            field,
            f"{value!r} is not YYYY-MM-DD",
        )
    if parsed.isoformat() != value:
        raise _Refusal(
            "validation_error",
            f"{field} must be an ISO calendar date written YYYY-MM-DD",
            field,
            f"{value!r} is not in the accepted form",
        )
    return value


def _local_date_of(instant: str) -> str:
    text = instant.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if _PACIFIC is None:  # pragma: no cover
        return moment.date().isoformat()
    return moment.astimezone(_PACIFIC).date().isoformat()


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "validation_error",
            f"{field} must be a non-empty string",
            field,
            "a non-blank string is required",
        )
    return value


def _decimal_text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _value_text(value: object, field: str, numeric: bool = True) -> str:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise _Refusal(
                "validation_error",
                f"{field} must be a non-empty value",
                field,
                "a non-blank value is required",
            )
        if not numeric:
            return text
        try:
            parsed = Decimal(text)
        except (InvalidOperation, ValueError):
            raise _Refusal(
                "validation_error",
                f"{field} must be decimal percentage text",
                field,
                f"{value!r} is not a decimal number",
            )
    else:
        if not numeric:
            raise _Refusal(
                "validation_error",
                f"{field} must be a non-empty string",
                field,
                f"received {type(value).__name__}",
            )
        parsed = _num(value, field)
    if not parsed.is_finite() or parsed <= 0:
        raise _Refusal(
            "validation_error",
            f"{field} must be greater than zero",
            field,
            "a positive decimal percentage is required",
        )
    return _decimal_text(parsed)


def _key_value_text(value: object, field: str, key: str) -> str:
    """Validate a rule value the same way whichever field it arrives in."""
    if key in PERCENT_KEYS:
        return _value_text(value, field, numeric=True)
    if key == "leveraged_borrowing":
        if not isinstance(value, str) or value.strip().lower() != "prohibited":
            raise _Refusal(
                "invalid_basis_value",
                f"{field} must be prohibited for leveraged_borrowing",
                field,
                "accepted value: prohibited",
            )
        return "prohibited"
    return _value_text(value, field, numeric=False)


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class Household(BaseModel):
    household_id: str
    client_name: str
    practice_name: str
    timezone: str
    currency: str


class Account(BaseModel):
    account_id: str
    household_id: str
    account_type: AccountType
    label: str
    currency: str


class SecurityMaster(BaseModel):
    security_ref: str
    display_name: str
    ticker_symbol: str
    issuer_name: Optional[str] = None
    security_type: SecurityType
    gics_sector: Optional[str] = None
    gics_industry: Optional[str] = None
    is_cash_equivalent: bool = False
    is_diversified_fund: bool = False
    exclusion_classes: List[str] = Field(default_factory=list)


class ValuationSnapshot(BaseModel):
    snapshot_ref: str
    household_id: str
    valuation_date: str
    source: str
    captured_at: str
    status: SnapshotStatus = "current"
    supersedes_snapshot_ref: Optional[str] = None
    superseded_by_snapshot_ref: Optional[str] = None
    supersede_reason: Optional[str] = None


class AccountValuation(BaseModel):
    valuation_id: str
    snapshot_ref: str
    account_id: str
    market_value_usd: float = Field(gt=0)
    borrowing_balance_usd: Optional[float] = Field(default=None, ge=0)
    valuation_date: str


class Position(BaseModel):
    position_id: str
    snapshot_ref: str
    account_id: str
    security_ref: str
    market_value_usd: float = Field(ge=0)


class TestedItem(BaseModel):
    label: str
    value_usd: float
    pct_of_account: float
    treated_as: TreatedAs
    included_in_test: bool
    note: Optional[str] = None


class ExceptionApplied(BaseModel):
    value: str
    effective_date: str
    expiry_date: str
    days_remaining: int


class AmendmentUnderReview(BaseModel):
    key: RestrictionKey
    prior_value: Optional[str] = None
    new_value: str
    effective_date: str
    session_reference: Optional[str] = None


class RuleBasis(BaseModel):
    basis_id: str
    run_ref: str
    key: RestrictionKey
    value: str
    unit: RuleUnit
    scope_account_id: Optional[str] = None
    status: RuleStatus
    effective_date: str
    expiry_date: Optional[str] = None
    revoked_on: Optional[str] = None
    register_citation: str
    register_read_as_of: str


class ResultCounts(BaseModel):
    pass_count: int = 0
    fail_count: int = 0
    not_governed: int = 0


class KeyResult(BaseModel):
    result_id: str
    run_ref: str
    key: RestrictionKey
    account_id: str
    verdict: Verdict
    governing_basis_ids: List[str] = Field(default_factory=list)
    limit_value: Optional[str] = None
    limit_unit: Optional[RuleUnit] = None
    observed_value_pct: Optional[float] = None
    observed_value_usd: Optional[float] = None
    ceiling_usd: Optional[float] = None
    floor_usd: Optional[float] = None
    headroom_usd: Optional[float] = None
    headroom_pp: Optional[float] = None
    exception_applied: Optional[ExceptionApplied] = None
    flags: List[ResultFlag] = Field(default_factory=list)
    tested_items: List[TestedItem] = Field(default_factory=list)
    basis_text: str = ""
    amendment_classification: AmendmentClassification = "not_applicable"


class CheckRun(BaseModel):
    run_ref: str
    household_id: str
    snapshot_ref: str
    valuation_date: str
    as_of_date: str
    status: RunStatus = "draft"
    created_at: str
    completed_at: Optional[str] = None
    analyst: str = ANALYST
    amendment_under_review: Optional[AmendmentUnderReview] = None
    baseline_run_ref: Optional[str] = None
    supersedes_run_ref: Optional[str] = None
    superseded_by_run_ref: Optional[str] = None
    supersede_reason: Optional[str] = None
    result_counts: Optional[ResultCounts] = None


# ---------------------------------------------------------------------------
# evaluation core (shared by the seeded baseline and evaluate_check_run)
# ---------------------------------------------------------------------------


def _is_issuer(sec: SecurityMaster) -> bool:
    return (
        sec.issuer_name is not None
        and not sec.is_cash_equivalent
        and sec.security_type not in ("cash_equivalent", "aggregate_other")
        and not sec.is_diversified_fund
    )


def _classify(sec: SecurityMaster) -> str:
    if sec.is_cash_equivalent or sec.security_type == "cash_equivalent":
        return "cash_equivalent"
    if sec.security_type == "aggregate_other":
        return "aggregate_remainder"
    if sec.is_diversified_fund:
        return "diversified_fund"
    if sec.issuer_name is not None:
        return "issuer"
    return "other_position"


def _tested_item(sec: SecurityMaster, value: Decimal, mv: Decimal, mode: str) -> TestedItem:
    base = _classify(sec)
    treated = base
    included = False
    if mode == "issuer_test":
        treated = base
        included = base == "issuer"
    elif mode == "sector_test":
        if base == "issuer":
            treated = "sector_member" if sec.gics_sector == "Utilities" else "non_utilities_issuer"
            included = treated == "sector_member"
        else:
            treated = base
            included = False
    else:
        treated = base
        included = base == "cash_equivalent"
    return TestedItem(
        label=sec.display_name,
        value_usd=_usd_out(value),
        pct_of_account=_pct_out(_pct_of(value, mv)),
        treated_as=treated,
        included_in_test=included,
        note=None,
    )


def _applicable(row: RuleBasis, as_of: str) -> bool:
    if row.status == "revoked":
        return False
    if row.effective_date > as_of:
        return False
    if row.expiry_date is not None and as_of > row.expiry_date:
        return False
    return True


def _governing_rows(
    basis: List[RuleBasis], key: str, account_id: str, as_of: str
) -> Tuple[Optional[RuleBasis], Optional[RuleBasis]]:
    rows = [
        row
        for row in basis
        if row.key == key and row.scope_account_id in (None, account_id)
    ]
    durable = sorted(
        [r for r in rows if r.status == "durable" and _applicable(r, as_of)],
        key=lambda r: (r.effective_date, r.basis_id),
    )
    exceptions = sorted(
        [
            r
            for r in rows
            if r.status == "exception"
            and r.scope_account_id == account_id
            and _applicable(r, as_of)
        ],
        key=lambda r: (r.effective_date, r.basis_id),
    )
    return (
        exceptions[-1] if exceptions else None,
        durable[-1] if durable else None,
    )


def _rule_pct(row: RuleBasis) -> Decimal:
    try:
        value = Decimal(row.value)
    except (InvalidOperation, ValueError):
        raise _Refusal(
            "invalid_basis_value",
            f"Rule basis {row.basis_id} value {row.value!r} is not a decimal percentage",
            f"basis[{row.key}].value",
            "supply decimal percentage text such as 8 or 20",
        )
    if not value.is_finite() or value <= 0:
        raise _Refusal(
            "invalid_basis_value",
            f"Rule basis {row.basis_id} value {row.value!r} must be greater than zero",
            f"basis[{row.key}].value",
            "a positive decimal percentage is required",
        )
    return value


def _rule_phrase(governing: List[RuleBasis]) -> str:
    primary = governing[0]
    text = f"{primary.status} {primary.value}% effective {primary.effective_date}"
    if primary.expiry_date:
        text += f" and expiring {primary.expiry_date}"
    if len(governing) > 1:
        secondary = governing[1]
        text += (
            f", overriding {secondary.status} {secondary.value}%"
            f" effective {secondary.effective_date}"
        )
    return text


def _measure(
    key: str,
    positions: List[Position],
    securities: Dict[str, SecurityMaster],
    mv: Decimal,
) -> Tuple[Decimal, List[TestedItem], str]:
    if key == "single_issuer_cap":
        groups: Dict[str, Decimal] = {}
        for pos in positions:
            sec = securities[pos.security_ref]
            if _is_issuer(sec):
                amount = _num(pos.market_value_usd, "market_value_usd")
                groups[sec.issuer_name or sec.security_ref] = (
                    groups.get(sec.issuer_name or sec.security_ref, Decimal(0)) + amount
                )
        ordered = sorted(groups.items(), key=lambda kv: (-kv[1], kv[0]))
        if ordered:
            observed = ordered[0][1]
            subject = f"Issuer {ordered[0][0]}"
        else:
            observed = Decimal(0)
            subject = "No itemised issuer position"
        items = [
            _tested_item(securities[p.security_ref], _num(p.market_value_usd, "mv"), mv, "issuer_test")
            for p in positions
        ]
        return observed, items, subject
    if key == "sector_cap_utilities":
        observed = Decimal(0)
        for pos in positions:
            sec = securities[pos.security_ref]
            if _is_issuer(sec) and sec.gics_sector == "Utilities":
                observed += _num(pos.market_value_usd, "market_value_usd")
        items = [
            _tested_item(securities[p.security_ref], _num(p.market_value_usd, "mv"), mv, "sector_test")
            for p in positions
        ]
        return observed, items, "Utilities sector holdings"
    observed = Decimal(0)
    for pos in positions:
        sec = securities[pos.security_ref]
        if sec.is_cash_equivalent or sec.security_type == "cash_equivalent":
            observed += _num(pos.market_value_usd, "market_value_usd")
    items = [
        _tested_item(securities[p.security_ref], _num(p.market_value_usd, "mv"), mv, "liquidity_test")
        for p in positions
    ]
    return observed, items, "Cash and money market equivalents"


def _matches_exclusion(sec: SecurityMaster, subject: str) -> bool:
    wanted = subject.strip().lower()
    if not wanted:
        return False
    if sec.issuer_name is not None and sec.issuer_name.strip().lower() == wanted:
        return True
    return any(str(cls).strip().lower() == wanted for cls in sec.exclusion_classes)


def _evaluate_key(
    run_ref: str,
    key: str,
    account: Account,
    av: AccountValuation,
    positions: List[Position],
    securities: Dict[str, SecurityMaster],
    basis: List[RuleBasis],
    as_of: str,
) -> KeyResult:
    mv = _num(av.market_value_usd, "market_value_usd")
    result_id = f"{run_ref}:{key}:{account.account_id}"

    if key in PERCENT_KEYS:
        exception_row, durable_row = _governing_rows(basis, key, account.account_id, as_of)
        if exception_row is None and durable_row is None:
            raise _Refusal(
                "no_applicable_rule",
                f"No {key} row applies to account {account.account_id} as of {as_of}",
                f"basis[{key}]",
                "supply the register row that governs this account and date",
            )
        governing = [r for r in (exception_row, durable_row) if r is not None]
        limit_pct = _rule_pct(governing[0])
        observed, items, subject = _measure(key, positions, securities, mv)
        observed_pct = _pct_of(observed, mv)
        flags: List[str] = []
        exception_applied = None
        if exception_row is not None and exception_row.expiry_date:
            days = (date.fromisoformat(exception_row.expiry_date) - date.fromisoformat(as_of)).days
            exception_applied = ExceptionApplied(
                value=exception_row.value,
                effective_date=exception_row.effective_date,
                expiry_date=exception_row.expiry_date,
                days_remaining=days,
            )
            flags.append("exception_expires")
        if key == "liquidity_floor":
            floor = limit_pct / Decimal(100) * mv
            headroom_usd = observed - floor
            headroom_pp = observed_pct - limit_pct
            verdict = "pass" if observed >= floor else "fail"
            ceiling_usd = None
            floor_usd = _usd_out(floor)
        else:
            ceiling = limit_pct / Decimal(100) * mv
            headroom_usd = ceiling - observed
            headroom_pp = limit_pct - observed_pct
            verdict = "pass" if observed <= ceiling else "fail"
            ceiling_usd = _usd_out(ceiling)
            floor_usd = None
        if headroom_usd == 0:
            flags.insert(0, "at_limit_zero_headroom")
        basis_text = (
            f"{subject} {_usd_text(observed)} USD / account market value"
            f" {_usd_text(mv)} USD = {_pct_text(observed_pct)}% against"
            f" {_rule_phrase(governing)}."
        )
        return KeyResult(
            result_id=result_id,
            run_ref=run_ref,
            key=key,  # type: ignore[arg-type]
            account_id=account.account_id,
            verdict=verdict,  # type: ignore[arg-type]
            governing_basis_ids=[r.basis_id for r in governing],
            limit_value=governing[0].value,
            limit_unit=governing[0].unit,
            observed_value_pct=_pct_out(observed_pct),
            observed_value_usd=_usd_out(observed),
            ceiling_usd=ceiling_usd,
            floor_usd=floor_usd,
            headroom_usd=_usd_out(headroom_usd),
            headroom_pp=_pct_out(headroom_pp),
            exception_applied=exception_applied,
            flags=flags,  # type: ignore[arg-type]
            tested_items=items,
            basis_text=basis_text,
        )

    if key == "leveraged_borrowing":
        exception_row, durable_row = _governing_rows(basis, key, account.account_id, as_of)
        governing = [r for r in (exception_row, durable_row) if r is not None]
        balance_raw = av.borrowing_balance_usd
        balance_text = "unknown" if balance_raw is None else f"{_usd_text(_num(balance_raw, 'bb'))} USD"
        if not governing:
            return KeyResult(
                result_id=result_id,
                run_ref=run_ref,
                key=key,  # type: ignore[arg-type]
                account_id=account.account_id,
                verdict="not_governed",
                governing_basis_ids=[],
                observed_value_usd=None if balance_raw is None else _usd_out(_num(balance_raw, "bb")),
                flags=["no_rule_recorded_for_account"],
                basis_text=(
                    f"No borrowing restriction recorded for this account; borrowing balance"
                    f" {balance_text}."
                ),
            )
        if balance_raw is None:
            raise _Refusal(
                "missing_borrowing_balance",
                "A governed borrowing prohibition cannot be tested without a borrowing balance",
                f"accounts[{account.account_id}].borrowing_balance_usd",
                f"null on snapshot {av.snapshot_ref}",
            )
        balance = _num(balance_raw, "bb")
        verdict = "fail" if balance > 0 else "pass"
        basis_text = (
            f"Borrowing balance {_usd_text(balance)} USD against"
            f" {governing[0].status} prohibition effective {governing[0].effective_date}"
            f" scoped to {account.label}."
        )
        return KeyResult(
            result_id=result_id,
            run_ref=run_ref,
            key=key,  # type: ignore[arg-type]
            account_id=account.account_id,
            verdict=verdict,  # type: ignore[arg-type]
            governing_basis_ids=[r.basis_id for r in governing],
            limit_value=governing[0].value,
            limit_unit=governing[0].unit,
            observed_value_usd=_usd_out(balance),
            basis_text=basis_text,
        )

    rows = [
        row
        for row in basis
        if row.key == "excluded_issuers" and row.scope_account_id in (None, account.account_id)
    ]
    if not rows:
        return KeyResult(
            result_id=result_id,
            run_ref=run_ref,
            key=key,  # type: ignore[arg-type]
            account_id=account.account_id,
            verdict="not_governed",
            flags=["no_rule_recorded_for_account"],
            basis_text="No exclusion rule recorded for this account.",
        )
    active = [r for r in rows if _applicable(r, as_of)]
    revoked = [r for r in rows if r.status == "revoked"]
    items: List[TestedItem] = []
    matched_active_value = Decimal(0)
    matched_active_labels: List[str] = []
    revoked_notes: List[str] = []
    flags = []
    for row in active:
        for pos in positions:
            sec = securities[pos.security_ref]
            amount = _num(pos.market_value_usd, "market_value_usd")
            if _matches_exclusion(sec, row.value) and amount > 0:
                matched_active_value += amount
                matched_active_labels.append(sec.display_name)
                items.append(
                    TestedItem(
                        label=sec.display_name,
                        value_usd=_usd_out(amount),
                        pct_of_account=_pct_out(_pct_of(amount, mv)),
                        treated_as="excluded_subject",
                        included_in_test=True,
                        note=f"matches {row.status} exclusion {row.value} effective {row.effective_date}",
                    )
                )
    for row in revoked:
        for pos in positions:
            sec = securities[pos.security_ref]
            amount = _num(pos.market_value_usd, "market_value_usd")
            if _matches_exclusion(sec, row.value) and amount > 0:
                items.append(
                    TestedItem(
                        label=sec.display_name,
                        value_usd=_usd_out(amount),
                        pct_of_account=_pct_out(_pct_of(amount, mv)),
                        treated_as="revoked_exclusion_subject",
                        included_in_test=False,
                        note=f"permitted: exclusion {row.value} revoked on {row.revoked_on}",
                    )
                )
                revoked_notes.append(
                    f"{sec.display_name} {_usd_text(amount)} USD"
                    f" ({_pct_text(_pct_of(amount, mv))}%) is held and permitted because the"
                    f" exclusion was revoked on {row.revoked_on}."
                )
    if matched_active_value > 0:
        flags.append("excluded_issuer_held")
    if revoked_notes:
        flags.append("revoked_exclusion_matched")
    verdict = "fail" if matched_active_value > 0 else "pass"
    active_subjects = sorted({r.value for r in active})
    if active_subjects:
        active_text = ", ".join(active_subjects)
    else:
        active_text = "none"
    basis_text = f"Active exclusion subjects: {active_text}."
    if matched_active_value > 0:
        basis_text += (
            f" Held excluded value {_usd_text(matched_active_value)} USD"
            f" ({_pct_text(_pct_of(matched_active_value, mv))}%) in"
            f" {', '.join(sorted(matched_active_labels))}."
        )
    else:
        basis_text += " No position in an actively excluded issuer or class is held."
    if revoked_notes:
        basis_text += " " + " ".join(revoked_notes)
    return KeyResult(
        result_id=result_id,
        run_ref=run_ref,
        key=key,  # type: ignore[arg-type]
        account_id=account.account_id,
        verdict=verdict,  # type: ignore[arg-type]
        governing_basis_ids=[r.basis_id for r in active],
        limit_value=", ".join(active_subjects) if active_subjects else None,
        limit_unit="issuer_or_class_exclusion" if active_subjects else None,
        observed_value_pct=_pct_out(_pct_of(matched_active_value, mv)),
        observed_value_usd=_usd_out(matched_active_value),
        flags=flags,  # type: ignore[arg-type]
        tested_items=items,
        basis_text=basis_text,
    )


def _counts(results: List[KeyResult]) -> ResultCounts:
    counts = ResultCounts()
    for result in results:
        if result.verdict == "pass":
            counts.pass_count += 1
        elif result.verdict == "fail":
            counts.fail_count += 1
        else:
            counts.not_governed += 1
    return counts


def _evaluate_run_core(
    snapshot_ref: str,
    run_ref: str,
    as_of: str,
    accounts: List[Account],
    valuations: Dict[str, AccountValuation],
    positions: List[Position],
    securities: Dict[str, SecurityMaster],
    basis: List[RuleBasis],
) -> List[KeyResult]:
    ordered = sorted(
        accounts, key=lambda a: (ACCOUNT_TYPE_ORDER.get(a.account_type, 9), a.account_id)
    )
    sector_tested = any(row.key == "sector_cap_utilities" for row in basis)
    results: List[KeyResult] = []
    for account in ordered:
        av = valuations.get(account.account_id)
        if av is None:
            raise _Refusal(
                "missing_account_valuation",
                f"Account {account.account_id} has no valuation on snapshot {snapshot_ref}",
                f"accounts[{account.account_id}].market_value_usd",
                "record a valuation line for this account before evaluating",
            )
        if av.market_value_usd is None or _num(av.market_value_usd, "market_value_usd") <= 0:
            raise _Refusal(
                "invalid_market_value",
                f"Account {account.account_id} market value on {snapshot_ref} must be greater than zero",
                f"accounts[{account.account_id}].market_value_usd",
                "a positive stated account market value is required",
            )
        acct_positions = [p for p in positions if p.account_id == account.account_id]
        for pos in acct_positions:
            if pos.security_ref not in securities:
                raise _Refusal(
                    "unknown_security",
                    f"Security {pos.security_ref} on snapshot {snapshot_ref} is not in the security master",
                    f"positions[{pos.position_id}].security_ref",
                    "add the security to the security master first",
                )
            sec = securities[pos.security_ref]
            if sector_tested and not (
                sec.is_cash_equivalent
                or sec.security_type in ("cash_equivalent", "aggregate_other")
                or sec.is_diversified_fund
            ):
                if sec.gics_sector is None:
                    raise _Refusal(
                        "missing_sector",
                        f"Security {sec.security_ref} in {account.account_id} has no GICS sector while sector_cap_utilities is tested",
                        f"positions[{pos.position_id}].security_ref",
                        "record the GICS sector or drop the sector key from this run",
                    )
        for key in KEY_ORDER:
            results.append(
                _evaluate_key(
                    run_ref, key, account, av, acct_positions, securities, basis, as_of
                )
            )
    return results


# ---------------------------------------------------------------------------
# opening fixtures
# ---------------------------------------------------------------------------


def _seed_households() -> Dict[str, Household]:
    return {
        SEED_HOUSEHOLD_ID: Household(
            household_id=SEED_HOUSEHOLD_ID,
            client_name="Nadia Okonkwo",
            practice_name="Fernwell Partners",
            timezone="America/Los_Angeles",
            currency="USD",
        )
    }


def _seed_accounts() -> Dict[str, Account]:
    rows = [
        Account(
            account_id=SEED_TAXABLE_ID,
            household_id=SEED_HOUSEHOLD_ID,
            account_type="taxable_brokerage",
            label="Okonkwo Taxable Brokerage",
            currency="USD",
        ),
        Account(
            account_id=SEED_IRA_ID,
            household_id=SEED_HOUSEHOLD_ID,
            account_type="traditional_ira",
            label="Okonkwo Traditional IRA",
            currency="USD",
        ),
    ]
    return {row.account_id: row for row in rows}


def _seed_securities() -> Dict[str, SecurityMaster]:
    rows = [
        dict(
            security_ref="ALDRDG",
            display_name="Alder Ridge Utilities",
            ticker_symbol="ALDRDG",
            issuer_name="Alder Ridge Utilities",
            security_type="common_stock",
            gics_sector="Utilities",
            gics_industry="Multi-Utilities",
        ),
        dict(
            security_ref="CSCGRD",
            display_name="Cascade Grid Holdings",
            ticker_symbol="CSCGRD",
            issuer_name="Cascade Grid Holdings",
            security_type="common_stock",
            gics_sector="Utilities",
            gics_industry="Electric Utilities",
        ),
        dict(
            security_ref="NTHVDS",
            display_name="Northvale Defense Systems",
            ticker_symbol="NTHVDS",
            issuer_name="Northvale Defense Systems",
            security_type="common_stock",
            gics_sector="Industrials",
            gics_industry="Aerospace & Defense",
        ),
        dict(
            security_ref="MRHBNK",
            display_name="Meridian Harbor Bank",
            ticker_symbol="MRHBNK",
            issuer_name="Meridian Harbor Bank",
            security_type="common_stock",
            gics_sector="Financials",
            gics_industry="Banks",
        ),
        dict(
            security_ref="KSTTMK",
            display_name="Kestrel Total Market Fund",
            ticker_symbol="KSTTMK",
            issuer_name=None,
            security_type="mutual_fund",
            is_diversified_fund=True,
        ),
        dict(
            security_ref="CASH-USD",
            display_name="Cash and money market",
            ticker_symbol="CASH",
            security_type="cash_equivalent",
            is_cash_equivalent=True,
        ),
        dict(
            security_ref="CASH-USD-IRA",
            display_name="Cash",
            ticker_symbol="CASH",
            security_type="cash_equivalent",
            is_cash_equivalent=True,
        ),
        dict(
            security_ref="OTHER-AGG",
            display_name="Other positions, not itemised",
            ticker_symbol="OTHER",
            security_type="aggregate_other",
        ),
    ]
    return {row["security_ref"]: SecurityMaster(**row) for row in rows}


def _seed_snapshots() -> Dict[str, ValuationSnapshot]:
    snap = ValuationSnapshot(
        snapshot_ref=SEED_SNAPSHOT_REF,
        household_id=SEED_HOUSEHOLD_ID,
        valuation_date=SEED_VALUATION_DATE,
        source="custodian valuation, 2026-07-17 close",
        captured_at="2026-07-20T14:40:00+00:00",
        status="current",
    )
    return {snap.snapshot_ref: snap}


def _seed_account_valuation_rows() -> List[AccountValuation]:
    rows = [
        AccountValuation(
            valuation_id=f"{SEED_SNAPSHOT_REF}:{SEED_TAXABLE_ID}",
            snapshot_ref=SEED_SNAPSHOT_REF,
            account_id=SEED_TAXABLE_ID,
            market_value_usd=1480000.0,
            borrowing_balance_usd=0.0,
            valuation_date=SEED_VALUATION_DATE,
        ),
        AccountValuation(
            valuation_id=f"{SEED_SNAPSHOT_REF}:{SEED_IRA_ID}",
            snapshot_ref=SEED_SNAPSHOT_REF,
            account_id=SEED_IRA_ID,
            market_value_usd=942000.0,
            borrowing_balance_usd=0.0,
            valuation_date=SEED_VALUATION_DATE,
        ),
    ]
    return rows


def _seed_account_valuations() -> Dict[str, AccountValuation]:
    return {row.valuation_id: row for row in _seed_account_valuation_rows()}


def _seed_positions() -> Dict[str, Position]:
    rows: List[Tuple[str, str, float]] = [
        (SEED_TAXABLE_ID, "ALDRDG", 118400.0),
        (SEED_TAXABLE_ID, "CSCGRD", 96200.0),
        (SEED_TAXABLE_ID, "NTHVDS", 44400.0),
        (SEED_TAXABLE_ID, "MRHBNK", 59200.0),
        (SEED_TAXABLE_ID, "CASH-USD", 148000.0),
        (SEED_TAXABLE_ID, "OTHER-AGG", 1013800.0),
        (SEED_IRA_ID, "ALDRDG", 103620.0),
        (SEED_IRA_ID, "CSCGRD", 56520.0),
        (SEED_IRA_ID, "KSTTMK", 603000.0),
        (SEED_IRA_ID, "CASH-USD-IRA", 178860.0),
    ]
    out: Dict[str, Position] = {}
    for account_id, security_ref, value in rows:
        position_id = f"{SEED_SNAPSHOT_REF}:{account_id}:{security_ref}"
        out[position_id] = Position(
            position_id=position_id,
            snapshot_ref=SEED_SNAPSHOT_REF,
            account_id=account_id,
            security_ref=security_ref,
            market_value_usd=value,
        )
    return out


def _seed_basis_rows() -> List[RuleBasis]:
    raw = [
        dict(
            key="single_issuer_cap",
            value="8",
            unit="percent_of_account_market_value",
            scope_account_id=None,
            status="durable",
            effective_date="2026-04-14",
            register_citation="lim_ssc_2026_04_14",
        ),
        dict(
            key="single_issuer_cap",
            value="11",
            unit="percent_of_account_market_value",
            scope_account_id=SEED_IRA_ID,
            status="exception",
            effective_date="2026-06-18",
            expiry_date="2026-09-30",
            register_citation="lim_ssc_exc_2026_06_18",
        ),
        dict(
            key="sector_cap_utilities",
            value="25",
            unit="percent_of_account_market_value",
            scope_account_id=None,
            status="durable",
            effective_date="2026-05-02",
            register_citation="lim_sector_2026_05_02",
        ),
        dict(
            key="liquidity_floor",
            value="10",
            unit="percent_of_account_market_value",
            scope_account_id=None,
            status="durable",
            effective_date="2025-01-02",
            register_citation="lim_liq_2025_01_02",
        ),
        dict(
            key="leveraged_borrowing",
            value="prohibited",
            unit="prohibition",
            scope_account_id=SEED_IRA_ID,
            status="durable",
            effective_date="2025-08-05",
            register_citation="lim_lev_ira_2025_08_05",
        ),
        dict(
            key="excluded_issuers",
            value="tobacco",
            unit="issuer_or_class_exclusion",
            scope_account_id=None,
            status="durable",
            effective_date="2025-11-12",
            register_citation="lim_excl_tobacco_2025_11_12",
        ),
        dict(
            key="excluded_issuers",
            value="Northvale Defense Systems",
            unit="issuer_or_class_exclusion",
            scope_account_id=None,
            status="revoked",
            effective_date="2025-12-01",
            revoked_on="2026-07-08",
            register_citation="lim_excl_northvale_2025_12_01",
        ),
    ]
    rows = []
    for index, row in enumerate(raw):
        rows.append(
            RuleBasis(
                basis_id=f"{SEED_RUN_REF}:basis:{index:02d}",
                run_ref=SEED_RUN_REF,
                register_read_as_of="2026-07-20",
                **row,
            )
        )
    return rows


def _build_seed_baseline() -> Tuple[
    Dict[str, CheckRun], Dict[str, RuleBasis], Dict[str, KeyResult]
]:
    accounts = _seed_accounts()
    securities = _seed_securities()
    valuations = {
        row.account_id: row for row in _seed_account_valuation_rows()
    }
    positions = list(_seed_positions().values())
    basis_rows = _seed_basis_rows()
    results = _evaluate_run_core(
        SEED_SNAPSHOT_REF,
        SEED_RUN_REF,
        "2026-07-20",
        list(accounts.values()),
        valuations,
        positions,
        securities,
        basis_rows,
    )
    run = CheckRun(
        run_ref=SEED_RUN_REF,
        household_id=SEED_HOUSEHOLD_ID,
        snapshot_ref=SEED_SNAPSHOT_REF,
        valuation_date=SEED_VALUATION_DATE,
        as_of_date="2026-07-20",
        status="completed",
        created_at="2026-07-20T14:45:00+00:00",
        completed_at="2026-07-20T14:50:00+00:00",
        result_counts=_counts(results),
    )
    return (
        {run.run_ref: run},
        {row.basis_id: row for row in basis_rows},
        {result.result_id: result for result in results},
    )


def _seed_check_runs() -> Dict[str, CheckRun]:
    return _build_seed_baseline()[0]


def _seed_rule_bases() -> Dict[str, RuleBasis]:
    return _build_seed_baseline()[1]


def _seed_key_results() -> Dict[str, KeyResult]:
    return _build_seed_baseline()[2]


AUTHORING_POLICY = {
    "seed": [
        "/households",
        "/accounts",
        "/securities",
        "/snapshots",
        "/account_valuations",
        "/positions",
        "/rule_bases",
        "/key_results",
        "/check_runs",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/check_runs/*/created_at",
        "/check_runs/*/completed_at",
        "/check_runs/*/snapshot_ref",
        "/check_runs/*/as_of_date",
        "/check_runs/*/household_id",
    ],
    "collections": {
        "/households": {"key": "household_id"},
        "/accounts": {"key": "account_id"},
        "/securities": {"key": "security_ref"},
        "/snapshots": {"key": "snapshot_ref", "counter": "/snapshot_seq", "counter_prefix": "snap_"},
        "/positions": {"key": "position_id"},
        "/rule_bases": {"key": "basis_id"},
        "/key_results": {"key": "result_id"},
        "/check_runs": {"key": "run_ref", "counter": "/run_seq", "counter_prefix": "run_"},
    },
}


class AdvisorChecksState(BaseModel):
    current_time: str = DEFAULT_CURRENT_TIME
    households: Dict[str, Household] = Field(default_factory=_seed_households)
    accounts: Dict[str, Account] = Field(default_factory=_seed_accounts)
    securities: Dict[str, SecurityMaster] = Field(default_factory=_seed_securities)
    snapshots: Dict[str, ValuationSnapshot] = Field(default_factory=_seed_snapshots)
    account_valuations: Dict[str, AccountValuation] = Field(
        default_factory=_seed_account_valuations
    )
    positions: Dict[str, Position] = Field(default_factory=_seed_positions)
    rule_bases: Dict[str, RuleBasis] = Field(default_factory=_seed_rule_bases)
    key_results: Dict[str, KeyResult] = Field(default_factory=_seed_key_results)
    check_runs: Dict[str, CheckRun] = Field(default_factory=_seed_check_runs)
    run_seq: int = Field(default=1, ge=0)
    snapshot_seq: int = Field(default=1, ge=0)


DATABASE_SCHEMA = [
    Household,
    Account,
    SecurityMaster,
    ValuationSnapshot,
    AccountValuation,
    Position,
    TestedItem,
    ExceptionApplied,
    AmendmentUnderReview,
    RuleBasis,
    ResultCounts,
    KeyResult,
    CheckRun,
    AdvisorChecksState,
]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed and Advance authoring writes."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")

    households = after.get("households") or {}
    accounts = after.get("accounts") or {}
    securities = after.get("securities") or {}
    snapshots = after.get("snapshots") or {}
    valuations = after.get("account_valuations") or {}
    positions = after.get("positions") or {}
    runs = after.get("check_runs") or {}
    basis = after.get("rule_bases") or {}
    results = after.get("key_results") or {}

    for account_id, account in accounts.items():
        if account.get("household_id") not in households:
            raise ValueError(
                f"account {account_id} field household_id {account.get('household_id')!r}"
                f" does not exist; accepted values: {sorted(households)}"
            )

    current: Dict[str, List[str]] = {}
    for ref, snap in snapshots.items():
        if snap.get("household_id") not in households:
            raise ValueError(
                f"snapshot {ref} field household_id {snap.get('household_id')!r}"
                f" does not exist; accepted values: {sorted(households)}"
            )
        if snap.get("status") == "current":
            current.setdefault(snap["household_id"], []).append(ref)
    for household_id, refs in current.items():
        if len(refs) > 1:
            raise ValueError(
                f"household {household_id} has more than one current snapshot"
                f" {sorted(refs)}; exactly one may be current"
            )

    for valuation_id, av in valuations.items():
        snap = snapshots.get(av.get("snapshot_ref") or "")
        if snap is None:
            raise ValueError(
                f"account valuation {valuation_id} field snapshot_ref"
                f" {av.get('snapshot_ref')!r} does not exist;"
                f" accepted values: {sorted(snapshots)}"
            )
        if av.get("account_id") not in accounts:
            raise ValueError(
                f"account valuation {valuation_id} field account_id"
                f" {av.get('account_id')!r} does not exist;"
                f" accepted values: {sorted(accounts)}"
            )
        if av.get("valuation_date") != snap.get("valuation_date"):
            raise ValueError(
                f"account valuation {valuation_id} field valuation_date"
                f" {av.get('valuation_date')!r} must equal snapshot {snap.get('snapshot_ref')}"
                f" valuation_date {snap.get('valuation_date')!r}"
            )
        if not (_num(av.get("market_value_usd"), "market_value_usd") > 0):
            raise ValueError(
                f"account valuation {valuation_id} field market_value_usd must be greater than zero"
            )

    itemised: Dict[str, Decimal] = {}
    for position_id, pos in positions.items():
        if pos.get("snapshot_ref") not in snapshots:
            raise ValueError(
                f"position {position_id} field snapshot_ref {pos.get('snapshot_ref')!r}"
                f" does not exist; accepted values: {sorted(snapshots)}"
            )
        if pos.get("security_ref") not in securities:
            raise ValueError(
                f"position {position_id} field security_ref {pos.get('security_ref')!r}"
                f" does not exist; accepted values: {sorted(securities)}"
            )
        key = f"{pos.get('snapshot_ref')}:{pos.get('account_id')}"
        if key not in valuations:
            raise ValueError(
                f"position {position_id} field account_id {pos.get('account_id')!r}"
                f" has no valuation on snapshot {pos.get('snapshot_ref')};"
                f" accepted values: {sorted(valuations)}"
            )
        itemised[key] = itemised.get(key, Decimal(0)) + _num(
            pos.get("market_value_usd"), "market_value_usd"
        )
    for key, total in itemised.items():
        stated = _num(valuations[key].get("market_value_usd"), "market_value_usd")
        if total > stated:
            raise ValueError(
                f"positions of {key} sum to {total} USD and may not exceed the stated"
                f" market_value_usd {stated} USD; reduce the itemised lines"
            )

    for run_ref, run in runs.items():
        snap = snapshots.get(run.get("snapshot_ref") or "")
        if snap is None:
            raise ValueError(
                f"check run {run_ref} field snapshot_ref {run.get('snapshot_ref')!r}"
                f" does not exist; accepted values: {sorted(snapshots)}"
            )
        if run.get("household_id") not in households:
            raise ValueError(
                f"check run {run_ref} field household_id {run.get('household_id')!r}"
                f" does not exist; accepted values: {sorted(households)}"
            )
        if (run.get("as_of_date") or "") < (snap.get("valuation_date") or ""):
            raise ValueError(
                f"check run {run_ref} field as_of_date {run.get('as_of_date')!r} precedes"
                f" snapshot {snap.get('snapshot_ref')} valuation_date"
                f" {snap.get('valuation_date')!r}; accepted values: on or after that date"
            )
        previous = (before.get("check_runs") or {}).get(run_ref)
        if previous and previous.get("status") in ("completed", "superseded"):
            if run.get("status") == "draft":
                raise ValueError(
                    f"check run {run_ref} field status may not return to 'draft' after"
                    f" completion; accepted values: completed, superseded"
                )
            for field_name in ("household_id", "snapshot_ref", "as_of_date", "created_at", "completed_at"):
                if previous.get(field_name) != run.get(field_name):
                    raise ValueError(
                        f"check run {run_ref} field {field_name} is committed history and"
                        f" cannot change from {previous.get(field_name)!r} to"
                        f" {run.get(field_name)!r}; create a new run instead"
                    )
            for basis_id, row in (before.get("rule_bases") or {}).items():
                if row.get("run_ref") == run_ref and basis.get(basis_id) != row:
                    raise ValueError(
                        f"rule basis {basis_id} of completed run {run_ref} is immutable;"
                        f" accepted: the stored row unchanged, or a new run"
                    )
            for result_id, row in (before.get("key_results") or {}).items():
                if row.get("run_ref") == run_ref and results.get(result_id) != row:
                    raise ValueError(
                        f"key result {result_id} of completed run {run_ref} is immutable;"
                        f" accepted: the stored result unchanged, or a new run"
                    )

    for basis_id, row in basis.items():
        if row.get("run_ref") not in runs:
            raise ValueError(
                f"rule basis {basis_id} field run_ref {row.get('run_ref')!r} does not exist;"
                f" accepted values: {sorted(runs)}"
            )
        scoped = row.get("scope_account_id")
        if scoped is not None and scoped not in accounts:
            raise ValueError(
                f"rule basis {basis_id} field scope_account_id {scoped!r} does not exist;"
                f" accepted values: null for household-wide, or {sorted(accounts)}"
            )

    for result_id, row in results.items():
        if row.get("run_ref") not in runs:
            raise ValueError(
                f"key result {result_id} field run_ref {row.get('run_ref')!r} does not exist;"
                f" accepted values: {sorted(runs)}"
            )
        if row.get("account_id") not in accounts:
            raise ValueError(
                f"key result {result_id} field account_id {row.get('account_id')!r} does not"
                f" exist; accepted values: {sorted(accounts)}"
            )
        for basis_id in row.get("governing_basis_ids") or []:
            if basis_id not in basis:
                raise ValueError(
                    f"key result {result_id} field governing_basis_ids cites {basis_id!r}"
                    f" which does not exist; accepted values: {sorted(basis)}"
                )


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock hook: move current_time forward, leaving records untouched."""
    _parse_date(_local_date_of(new_time), "new_time")
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


class AdvisorChecks:
    """Compliance analysis desk: holdings snapshot against copied register rules."""

    def __init__(self, config: dict):
        self.config = AdvisorChecksState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    def _local_today(self) -> str:
        return _local_date_of(self.config.current_time)

    def _current_snapshot(self, household_id: str) -> Optional[ValuationSnapshot]:
        found: Optional[ValuationSnapshot] = None
        for snap in self.config.snapshots.values():
            if snap.household_id != household_id or snap.status != "current":
                continue
            if found is None or snap.snapshot_ref > found.snapshot_ref:
                found = snap
        return found

    def _latest_completed_run_ref(self, household_id: str) -> Optional[str]:
        best: Optional[Tuple[Tuple[str, str], str]] = None
        for run in self.config.check_runs.values():
            if run.household_id != household_id or run.status != "completed":
                continue
            key = (run.completed_at or "", run.run_ref)
            if best is None or key > best[0]:
                best = (key, run.run_ref)
        return best[1] if best else None

    def _household_summary(self, household: Household) -> dict:
        current = self._current_snapshot(household.household_id)
        account_count = sum(
            1
            for acct in self.config.accounts.values()
            if acct.household_id == household.household_id
        )
        return {
            "household_id": household.household_id,
            "client_name": household.client_name,
            "account_count": account_count,
            "latest_valuation_date": current.valuation_date if current else None,
            "latest_completed_run_ref": self._latest_completed_run_ref(household.household_id),
        }

    def _account_order(self, account_id: str) -> Tuple[int, str]:
        account = self.config.accounts.get(account_id)
        rank = ACCOUNT_TYPE_ORDER.get(account.account_type, 9) if account else 9
        return (rank, account_id)

    def _valuations_for_snapshot(self, snapshot_ref: str) -> List[AccountValuation]:
        rows = [
            av for av in self.config.account_valuations.values() if av.snapshot_ref == snapshot_ref
        ]
        return sorted(rows, key=lambda av: self._account_order(av.account_id))

    def _positions_for(self, snapshot_ref: str, account_id: str) -> List[Position]:
        return [
            pos
            for pos in self.config.positions.values()
            if pos.snapshot_ref == snapshot_ref and pos.account_id == account_id
        ]

    def _run_basis(self, run_ref: str) -> List[RuleBasis]:
        rows = [row for row in self.config.rule_bases.values() if row.run_ref == run_ref]
        return sorted(rows, key=lambda row: row.basis_id)

    def _run_results(self, run_ref: str) -> List[KeyResult]:
        rows = [res for res in self.config.key_results.values() if res.run_ref == run_ref]
        order = {key: index for index, key in enumerate(KEY_ORDER)}
        return sorted(
            rows, key=lambda res: (order.get(res.key, 9), self._account_order(res.account_id))
        )

    def _basis_payload(self, row: RuleBasis) -> dict:
        return {
            "basis_id": row.basis_id,
            "key": row.key,
            "value": row.value,
            "unit": row.unit,
            "scope_account_id": row.scope_account_id,
            "status": row.status,
            "effective_date": row.effective_date,
            "expiry_date": row.expiry_date,
            "revoked_on": row.revoked_on,
            "register_citation": row.register_citation,
            "register_read_as_of": row.register_read_as_of,
        }

    def _result_payload(self, result: KeyResult) -> dict:
        governing = [
            self._basis_payload(self.config.rule_bases[basis_id])
            for basis_id in result.governing_basis_ids
            if basis_id in self.config.rule_bases
        ]
        return {
            "result_id": result.result_id,
            "run_ref": result.run_ref,
            "key": result.key,
            "account_id": result.account_id,
            "verdict": result.verdict,
            "governing_basis": governing,
            "limit_value": result.limit_value,
            "limit_unit": result.limit_unit,
            "observed_value_pct": result.observed_value_pct,
            "observed_value_usd": result.observed_value_usd,
            "ceiling_usd": result.ceiling_usd,
            "floor_usd": result.floor_usd,
            "headroom_usd": result.headroom_usd,
            "headroom_pp": result.headroom_pp,
            "exception_applied": (
                result.exception_applied.model_dump() if result.exception_applied else None
            ),
            "flags": list(result.flags),
            "tested_items": [item.model_dump() for item in result.tested_items],
            "basis_text": result.basis_text,
            "amendment_classification": result.amendment_classification,
        }

    def _counts_payload(self, counts: Optional[ResultCounts]) -> Optional[dict]:
        if counts is None:
            return None
        return {
            "pass": counts.pass_count,
            "fail": counts.fail_count,
            "not_governed": counts.not_governed,
        }

    def _run_payload(self, run: CheckRun, include_results: bool = True) -> dict:
        payload = {
            "run_ref": run.run_ref,
            "household_id": run.household_id,
            "snapshot_ref": run.snapshot_ref,
            "valuation_date": run.valuation_date,
            "as_of_date": run.as_of_date,
            "status": run.status,
            "created_at": run.created_at,
            "completed_at": run.completed_at,
            "analyst": run.analyst,
            "amendment_under_review": (
                run.amendment_under_review.model_dump() if run.amendment_under_review else None
            ),
            "baseline_run_ref": run.baseline_run_ref,
            "supersedes_run_ref": run.supersedes_run_ref,
            "superseded_by_run_ref": run.superseded_by_run_ref,
            "supersede_reason": run.supersede_reason,
            "result_counts": self._counts_payload(run.result_counts),
            "basis": [self._basis_payload(row) for row in self._run_basis(run.run_ref)],
        }
        if include_results:
            payload["results"] = [self._result_payload(res) for res in self._run_results(run.run_ref)]
        return payload

    def _snapshot_payload(self, snap: ValuationSnapshot) -> dict:
        accounts_payload = []
        for av in self._valuations_for_snapshot(snap.snapshot_ref):
            account = self.config.accounts.get(av.account_id)
            mv = _num(av.market_value_usd, "market_value_usd")
            itemised = Decimal(0)
            position_payload = []
            for pos in self._positions_for(snap.snapshot_ref, av.account_id):
                sec = self.config.securities.get(pos.security_ref)
                amount = _num(pos.market_value_usd, "market_value_usd")
                itemised += amount
                position_payload.append(
                    {
                        "position_id": pos.position_id,
                        "security_ref": pos.security_ref,
                        "display_name": sec.display_name if sec else pos.security_ref,
                        "ticker_symbol": sec.ticker_symbol if sec else None,
                        "security_type": sec.security_type if sec else None,
                        "issuer_name": sec.issuer_name if sec else None,
                        "gics_sector": sec.gics_sector if sec else None,
                        "gics_industry": sec.gics_industry if sec else None,
                        "is_cash_equivalent": sec.is_cash_equivalent if sec else False,
                        "is_diversified_fund": sec.is_diversified_fund if sec else False,
                        "exclusion_classes": list(sec.exclusion_classes) if sec else [],
                        "market_value_usd": _usd_out(amount),
                        "pct_of_account": _pct_out(_pct_of(amount, mv)),
                    }
                )
            remainder = mv - itemised
            accounts_payload.append(
                {
                    "account_id": av.account_id,
                    "account_type": account.account_type if account else None,
                    "label": account.label if account else av.account_id,
                    "market_value_usd": av.market_value_usd,
                    "borrowing_balance_usd": av.borrowing_balance_usd,
                    "valuation_date": av.valuation_date,
                    "itemised_total_usd": _usd_out(itemised),
                    "unallocated_remainder_usd": _usd_out(remainder),
                    "reconciles": remainder == 0,
                    "positions": position_payload,
                }
            )
        return {
            "snapshot": {
                "snapshot_ref": snap.snapshot_ref,
                "household_id": snap.household_id,
                "valuation_date": snap.valuation_date,
                "source": snap.source,
                "captured_at": snap.captured_at,
                "status": snap.status,
                "supersedes_snapshot_ref": snap.supersedes_snapshot_ref,
                "superseded_by_snapshot_ref": snap.superseded_by_snapshot_ref,
                "supersede_reason": snap.supersede_reason,
            },
            "accounts": accounts_payload,
        }

    def _next_run_ref(self) -> Tuple[str, int]:
        seq = max(self.config.run_seq, 0) + 1
        while f"run_{seq:04d}" in self.config.check_runs:
            seq += 1
        return f"run_{seq:04d}", seq

    def _next_snapshot_ref(self) -> Tuple[str, int]:
        seq = max(self.config.snapshot_seq, 0) + 1
        while f"snap_{seq:04d}" in self.config.snapshots:
            seq += 1
        return f"snap_{seq:04d}", seq

    # --- tools ---

    @tool
    def find_household(self, query: str) -> dict:
        """Resolve a client name or household id to the compliance household handle.

        Case-insensitive substring discovery with no prior conversation; use the returned
        household_id with get_household and the latest_completed_run_ref with get_check_run.

        Args:
            query: Client name, household id or distinctive fragment, e.g. Okonkwo or
                hh_okonkwo. A blank query is refused.

        Returns:
            {"households": [...]} with household_id, client_name, account_count,
            latest_valuation_date and latest_completed_run_ref (null until a run completes);
            an unmatched query returns an empty list rather than an error.
        """
        try:
            if not isinstance(query, str) or not query.strip():
                raise _Refusal(
                    "validation_error",
                    "query must be a non-empty string",
                    "query",
                    "a non-blank client name or household id fragment is required",
                )
            needle = query.strip().lower()
            matches = [
                self._household_summary(household)
                for household in self.config.households.values()
                if needle in household.client_name.lower()
                or needle in household.household_id.lower()
            ]
            return {"households": matches}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_household(self, household_id: str) -> dict:
        """Read the household block with current per-account values and snapshot identity.

        Supplies the account_ids, stated market values, borrowing balances and
        current_snapshot_ref that create_check_run needs. Read-only.

        Args:
            household_id: Stable handle from find_household, e.g. hh_okonkwo.

        Returns:
            {"household": {...}, "accounts": [...], "current_snapshot_ref": str|null,
            "latest_completed_run_ref": str|null, "run_count": int}; each account carries
            account_id, account_type, label, currency, market_value_usd,
            borrowing_balance_usd and valuation_date of the current snapshot.
        """
        try:
            household_id = _text(household_id, "household_id")
            household = self.config.households.get(household_id)
            if household is None:
                raise _Refusal(
                    "unknown_household",
                    "No household matches household_id",
                    "household_id",
                    f"not found; accepted values: {sorted(self.config.households)}",
                )
            current = self._current_snapshot(household.household_id)
            accounts_payload = []
            if current is not None:
                for av in self._valuations_for_snapshot(current.snapshot_ref):
                    account = self.config.accounts.get(av.account_id)
                    if account is None:
                        continue
                    accounts_payload.append(
                        {
                            "account_id": account.account_id,
                            "account_type": account.account_type,
                            "label": account.label,
                            "currency": account.currency,
                            "market_value_usd": av.market_value_usd,
                            "borrowing_balance_usd": av.borrowing_balance_usd,
                            "valuation_date": av.valuation_date,
                        }
                    )
            run_count = sum(
                1
                for run in self.config.check_runs.values()
                if run.household_id == household.household_id
            )
            return {
                "household": {
                    "household_id": household.household_id,
                    "client_name": household.client_name,
                    "practice_name": household.practice_name,
                    "timezone": household.timezone,
                    "currency": household.currency,
                },
                "accounts": accounts_payload,
                "current_snapshot_ref": current.snapshot_ref if current else None,
                "latest_completed_run_ref": self._latest_completed_run_ref(
                    household.household_id
                ),
                "run_count": run_count,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_valuation_snapshot(self, snapshot_ref: str) -> dict:
        """Read the dated holdings evidence a check run is evaluated against.

        Percentages are always shares of the stated account market value, never of the
        itemised line sum, so an under-itemised account still reconciles through
        unallocated_remainder_usd. Superseded snapshots stay readable with status superseded.

        Args:
            snapshot_ref: Snapshot identifier from get_household, e.g. snap_0001.

        Returns:
            {"snapshot": {status, valuation_date, supersede links}, "accounts": [...]} where
            each account carries market_value_usd, borrowing_balance_usd, itemised_total_usd,
            unallocated_remainder_usd, reconciles and resolved positions with pct_of_account.
        """
        try:
            snapshot_ref = _text(snapshot_ref, "snapshot_ref")
            snap = self.config.snapshots.get(snapshot_ref)
            if snap is None:
                raise _Refusal(
                    "unknown_snapshot",
                    "No valuation snapshot matches snapshot_ref",
                    "snapshot_ref",
                    f"not found; accepted values: {sorted(self.config.snapshots)}",
                )
            return self._snapshot_payload(snap)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def record_valuation_snapshot(
        self,
        household_id: str,
        valuation_date: str,
        source: str,
        accounts: List[
            Dict[str, Union[str, float, int, None, List[Dict[str, Union[str, float, int]]]]]
        ],
        supersedes_snapshot_ref: Optional[str] = None,
        supersede_reason: Optional[str] = None,
    ) -> dict:
        """Receive a custodian valuation as a new immutable snapshot or as a correction of one.

        Nothing is stored when any line is refused. A correction retires the household's
        current snapshot (it stays readable) and later runs cite the replacement; existing
        check runs and their stored results are never rewritten.

        Args:
            household_id: Household the valuation belongs to, e.g. hh_okonkwo.
            valuation_date: ISO close date, e.g. 2026-07-17; not after the current local
                date in America/Los_Angeles.
            source: Provenance text, e.g. custodian valuation, 2026-07-17 close.
            accounts: One item per account: {account_id, market_value_usd (greater than 0),
                borrowing_balance_usd (number or null), positions: [{security_ref,
                market_value_usd (0 or more)}]}. Itemised lines may not exceed the stated
                market value and need not sum to it.
            supersedes_snapshot_ref: Current snapshot being corrected; omit only when the
                household has no current snapshot.
            supersede_reason: Why the prior snapshot is retired; required with
                supersedes_snapshot_ref and refused without it.

        Returns:
            {"snapshot": {status, captured_at, supersede links},
            "superseded_snapshot_ref": str|null, "accounts": [{account_id,
            market_value_usd, borrowing_balance_usd, position_count, itemised_total_usd,
            unallocated_remainder_usd}]}.
        """
        try:
            household_id = _text(household_id, "household_id")
            if household_id not in self.config.households:
                raise _Refusal(
                    "unknown_household",
                    "No household matches household_id",
                    "household_id",
                    f"not found; accepted values: {sorted(self.config.households)}",
                )
            valuation_date = _parse_date(valuation_date, "valuation_date")
            today = self._local_today()
            if valuation_date > today:
                raise _Refusal(
                    "future_valuation_date",
                    "A valuation date may not follow the current local date",
                    "valuation_date",
                    f"received {valuation_date}; accepted values: on or before {today}",
                )
            source = _text(source, "source")
            if not isinstance(accounts, list) or not accounts:
                raise _Refusal(
                    "validation_error",
                    "accounts must be a non-empty list",
                    "accounts",
                    "supply at least one account valuation",
                )
            previous: Optional[ValuationSnapshot] = None
            if supersedes_snapshot_ref is not None:
                supersedes_snapshot_ref = _text(
                    supersedes_snapshot_ref, "supersedes_snapshot_ref"
                )
                previous = self.config.snapshots.get(supersedes_snapshot_ref)
                if previous is None:
                    raise _Refusal(
                        "unknown_snapshot",
                        "No valuation snapshot matches supersedes_snapshot_ref",
                        "supersedes_snapshot_ref",
                        f"not found; accepted values: {sorted(self.config.snapshots)}",
                    )
                if previous.household_id != household_id:
                    raise _Refusal(
                        "snapshot_household_mismatch",
                        "The snapshot being replaced belongs to another household",
                        "supersedes_snapshot_ref",
                        f"snapshot {previous.snapshot_ref} belongs to {previous.household_id}",
                    )
                if previous.status != "current":
                    raise _Refusal(
                        "snapshot_not_current",
                        "Only the household's current snapshot can be replaced",
                        "supersedes_snapshot_ref",
                        f"snapshot {previous.snapshot_ref} is {previous.status}",
                    )
                if not isinstance(supersede_reason, str) or not supersede_reason.strip():
                    raise _Refusal(
                        "supersede_reason_required",
                        "A replacement snapshot must state why the prior snapshot is retired",
                        "supersede_reason",
                        "a non-blank reason is required with supersedes_snapshot_ref",
                    )
            else:
                if supersede_reason is not None:
                    raise _Refusal(
                        "supersede_reason_without_supersession",
                        "supersede_reason is only accepted when replacing a current snapshot",
                        "supersede_reason",
                        "omit it, or supply supersedes_snapshot_ref",
                    )
                current = self._current_snapshot(household_id)
                if current is not None:
                    raise _Refusal(
                        "current_snapshot_exists",
                        "A current snapshot already exists; supply supersedes_snapshot_ref",
                        "supersedes_snapshot_ref",
                        f"required because {current.snapshot_ref} is current",
                    )
            snapshot_ref, next_snapshot_seq = self._next_snapshot_ref()
            new_valuations: List[AccountValuation] = []
            new_positions: List[Position] = []
            summaries: List[dict] = []
            seen_accounts: List[str] = []
            for index, item in enumerate(accounts):
                if not isinstance(item, dict):
                    raise _Refusal(
                        "validation_error",
                        f"accounts[{index}] must be an object",
                        f"accounts[{index}]",
                        "expected account_id, market_value_usd, borrowing_balance_usd, positions",
                    )
                account_id = item.get("account_id")
                if not isinstance(account_id, str) or account_id not in self.config.accounts:
                    raise _Refusal(
                        "unknown_account",
                        f"accounts[{index}].account_id is not a known account",
                        f"accounts[{index}].account_id",
                        f"accepted values: {sorted(self.config.accounts)}",
                    )
                if self.config.accounts[account_id].household_id != household_id:
                    raise _Refusal(
                        "account_household_mismatch",
                        "An account valuation must belong to the stated household",
                        f"accounts[{index}].account_id",
                        f"account {account_id} belongs to"
                        f" {self.config.accounts[account_id].household_id}",
                    )
                if account_id in seen_accounts:
                    raise _Refusal(
                        "duplicate_account",
                        f"accounts[{index}].account_id repeats {account_id}",
                        f"accounts[{index}].account_id",
                        "supply exactly one valuation line per account",
                    )
                seen_accounts.append(account_id)
                mv = _num(
                    item.get("market_value_usd"), f"accounts[{index}].market_value_usd"
                )
                if mv <= 0:
                    raise _Refusal(
                        "invalid_market_value",
                        "A stated account market value must be greater than zero",
                        f"accounts[{index}].market_value_usd",
                        "every percentage rule divides by this value",
                    )
                if "borrowing_balance_usd" not in item:
                    raise _Refusal(
                        "missing_borrowing_balance",
                        "borrowing_balance_usd is required (a number, or null when unknown)",
                        f"accounts[{index}].borrowing_balance_usd",
                        "supply the balance reported by the custodian",
                    )
                balance_raw = item.get("borrowing_balance_usd")
                balance: Optional[float] = None
                if balance_raw is not None:
                    parsed_balance = _num(
                        balance_raw, f"accounts[{index}].borrowing_balance_usd"
                    )
                    if parsed_balance < 0:
                        raise _Refusal(
                            "invalid_borrowing_balance",
                            "A borrowing balance may not be negative",
                            f"accounts[{index}].borrowing_balance_usd",
                            "supply zero or a positive balance",
                        )
                    balance = float(parsed_balance)
                position_items = item.get("positions", [])
                if not isinstance(position_items, list):
                    raise _Refusal(
                        "validation_error",
                        f"accounts[{index}].positions must be a list",
                        f"accounts[{index}].positions",
                        "supply a list of {security_ref, market_value_usd} objects",
                    )
                itemised = Decimal(0)
                seen_securities: List[str] = []
                for j, position in enumerate(position_items):
                    if not isinstance(position, dict):
                        raise _Refusal(
                            "validation_error",
                            f"accounts[{index}].positions[{j}] must be an object",
                            f"accounts[{index}].positions[{j}]",
                            "expected {security_ref, market_value_usd}",
                        )
                    security_ref = position.get("security_ref")
                    if (
                        not isinstance(security_ref, str)
                        or security_ref not in self.config.securities
                    ):
                        raise _Refusal(
                            "unknown_security",
                            f"accounts[{index}].positions[{j}].security_ref is unknown",
                            f"accounts[{index}].positions[{j}].security_ref",
                            f"accepted values: {sorted(self.config.securities)}",
                        )
                    if security_ref in seen_securities:
                        raise _Refusal(
                            "duplicate_position",
                            f"accounts[{index}].positions[{j}] repeats {security_ref}",
                            f"accounts[{index}].positions[{j}].security_ref",
                            "combine repeated lines into one position",
                        )
                    seen_securities.append(security_ref)
                    amount = _num(
                        position.get("market_value_usd"),
                        f"accounts[{index}].positions[{j}].market_value_usd",
                    )
                    if amount < 0:
                        raise _Refusal(
                            "invalid_position_value",
                            "A position value may not be negative",
                            f"accounts[{index}].positions[{j}].market_value_usd",
                            "supply zero or a positive amount",
                        )
                    itemised += amount
                    new_positions.append(
                        Position(
                            position_id=f"{snapshot_ref}:{account_id}:{security_ref}",
                            snapshot_ref=snapshot_ref,
                            account_id=account_id,
                            security_ref=security_ref,
                            market_value_usd=float(amount),
                        )
                    )
                if itemised > mv:
                    raise _Refusal(
                        "position_total_exceeds_market_value",
                        "Itemised positions may not exceed the stated account market value",
                        f"accounts[{index}].positions",
                        f"itemised {itemised} USD exceeds market_value_usd {mv} USD",
                    )
                new_valuations.append(
                    AccountValuation(
                        valuation_id=f"{snapshot_ref}:{account_id}",
                        snapshot_ref=snapshot_ref,
                        account_id=account_id,
                        market_value_usd=float(mv),
                        borrowing_balance_usd=balance,
                        valuation_date=valuation_date,
                    )
                )
                summaries.append(
                    {
                        "account_id": account_id,
                        "market_value_usd": float(mv),
                        "borrowing_balance_usd": balance,
                        "position_count": len(position_items),
                        "itemised_total_usd": _usd_out(itemised),
                        "unallocated_remainder_usd": _usd_out(mv - itemised),
                    }
                )
            snapshot = ValuationSnapshot(
                snapshot_ref=snapshot_ref,
                household_id=household_id,
                valuation_date=valuation_date,
                source=source,
                captured_at=self.config.current_time,
                status="current",
                supersedes_snapshot_ref=previous.snapshot_ref if previous else None,
            )
            for av in new_valuations:
                self.config.account_valuations[av.valuation_id] = av
            for position in new_positions:
                self.config.positions[position.position_id] = position
            self.config.snapshots[snapshot_ref] = snapshot
            if previous is not None:
                previous.status = "superseded"
                previous.superseded_by_snapshot_ref = snapshot_ref
                previous.supersede_reason = supersede_reason
            self.config.snapshot_seq = next_snapshot_seq
            return {
                "snapshot": self._snapshot_payload(snapshot)["snapshot"],
                "superseded_snapshot_ref": previous.snapshot_ref if previous else None,
                "accounts": summaries,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def create_check_run(
        self,
        household_id: str,
        snapshot_ref: str,
        basis: List[Dict[str, Optional[str]]],
        as_of_date: Optional[str] = None,
        amendment_under_review: Optional[Dict[str, Optional[str]]] = None,
        baseline_run_ref: Optional[str] = None,
        supersedes_run_ref: Optional[str] = None,
        supersede_reason: Optional[str] = None,
    ) -> dict:
        """Create the draft run that records the copied register basis and its as-of date.

        No results are produced here; call evaluate_check_run to complete the run. Each basis
        row is the analyst's own copy of an AdvisorLimits register entry identified by
        register_citation: it is evidence of what the register said, never authority, and it
        is never written back. A refused request stores nothing.

        Args:
            household_id: Household being checked, e.g. hh_okonkwo.
            snapshot_ref: Snapshot to evaluate, from get_household.
            basis: Copied register rows, each {key, value, unit, scope_account_id (or null),
                status, effective_date, expiry_date (or null), revoked_on (or null),
                register_citation, register_read_as_of}. Include every key that governs the
                household plus any revoked exclusion whose subject is held.
            as_of_date: ISO date at which rule applicability is judged; defaults to the
                current local date and must lie between the snapshot valuation_date and that
                date, both inclusive.
            amendment_under_review: Optional {key, prior_value, new_value, effective_date,
                session_reference} identifying the session amendment this run tests.
            baseline_run_ref: Earlier completed run used to classify untouched keys.
            supersedes_run_ref: Completed run this run corrects.
            supersede_reason: Why the prior run is corrected; required with
                supersedes_run_ref and refused without it.

        Returns:
            {"run": {...}} with status draft, as_of_date, amendment_under_review, baseline and
            supersede links, result_counts null and the stored basis rows; pass the returned
            run_ref to evaluate_check_run.
        """
        try:
            household_id = _text(household_id, "household_id")
            if household_id not in self.config.households:
                raise _Refusal(
                    "unknown_household",
                    "No household matches household_id",
                    "household_id",
                    f"not found; accepted values: {sorted(self.config.households)}",
                )
            snapshot_ref = _text(snapshot_ref, "snapshot_ref")
            snapshot = self.config.snapshots.get(snapshot_ref)
            if snapshot is None:
                raise _Refusal(
                    "unknown_snapshot",
                    "No valuation snapshot matches snapshot_ref",
                    "snapshot_ref",
                    f"not found; accepted values: {sorted(self.config.snapshots)}",
                )
            if snapshot.household_id != household_id:
                raise _Refusal(
                    "snapshot_household_mismatch",
                    "The snapshot belongs to another household",
                    "snapshot_ref",
                    f"snapshot {snapshot_ref} belongs to {snapshot.household_id}",
                )
            if snapshot.status != "current":
                raise _Refusal(
                    "snapshot_superseded",
                    "A run cannot be struck against a superseded snapshot",
                    "snapshot_ref",
                    f"snapshot {snapshot_ref} is superseded by"
                    f" {snapshot.superseded_by_snapshot_ref}; cite the replacement snapshot",
                )
            today = self._local_today()
            as_of = today if as_of_date is None else _parse_date(as_of_date, "as_of_date")
            if as_of < snapshot.valuation_date:
                raise _Refusal(
                    "as_of_before_snapshot",
                    "A snapshot cannot be judged as of a date before it was struck",
                    "as_of_date",
                    f"received {as_of}; accepted values: {snapshot.valuation_date} through {today}",
                )
            if as_of > today:
                raise _Refusal(
                    "as_of_after_current_date",
                    "The as-of date may not follow the current local date",
                    "as_of_date",
                    f"received {as_of}; accepted values: {snapshot.valuation_date} through {today}",
                )
            if not isinstance(basis, list) or not basis:
                raise _Refusal(
                    "validation_error",
                    "basis must be a non-empty list of register rows",
                    "basis",
                    "copy the governing rows from the restrictions register",
                )
            parsed_rows: List[dict] = []
            seen: List[tuple] = []
            for index, row in enumerate(basis):
                if not isinstance(row, dict):
                    raise _Refusal(
                        "validation_error",
                        f"basis[{index}] must be an object",
                        f"basis[{index}]",
                        "expected the register row fields",
                    )
                key = row.get("key")
                if not isinstance(key, str) or key not in KEY_UNITS:
                    raise _Refusal(
                        "unknown_key",
                        f"basis[{index}].key is not a shared restriction key",
                        f"basis[{index}].key",
                        f"accepted values: {sorted(KEY_UNITS)}",
                    )
                unit = row.get("unit")
                if unit != KEY_UNITS[key]:
                    raise _Refusal(
                        "invalid_unit",
                        f"basis[{index}].unit is not valid for {key}",
                        f"basis[{index}].unit",
                        f"accepted value: {KEY_UNITS[key]}",
                    )
                status = row.get("status")
                if status not in ("durable", "exception", "revoked"):
                    raise _Refusal(
                        "invalid_status",
                        f"basis[{index}].status is not a register status",
                        f"basis[{index}].status",
                        "accepted values: durable, exception, revoked",
                    )
                effective = _parse_date(
                    row.get("effective_date"), f"basis[{index}].effective_date"
                )
                expiry_raw = row.get("expiry_date")
                expiry = (
                    None
                    if expiry_raw is None
                    else _parse_date(expiry_raw, f"basis[{index}].expiry_date")
                )
                revoked_raw = row.get("revoked_on")
                revoked_on = (
                    None
                    if revoked_raw is None
                    else _parse_date(revoked_raw, f"basis[{index}].revoked_on")
                )
                scope = row.get("scope_account_id")
                if scope is not None:
                    if not isinstance(scope, str) or scope not in self.config.accounts:
                        raise _Refusal(
                            "unknown_account",
                            f"basis[{index}].scope_account_id is not a known account",
                            f"basis[{index}].scope_account_id",
                            f"accepted values: null for household-wide, or {sorted(self.config.accounts)}",
                        )
                    if self.config.accounts[scope].household_id != household_id:
                        raise _Refusal(
                            "account_household_mismatch",
                            f"basis[{index}].scope_account_id is not an account of this household",
                            f"basis[{index}].scope_account_id",
                            f"account {scope} belongs to"
                            f" {self.config.accounts[scope].household_id}",
                        )
                if status == "exception":
                    if scope is None:
                        raise _Refusal(
                            "exception_scope_required",
                            f"basis[{index}] is an exception and must be scoped to one account",
                            f"basis[{index}].scope_account_id",
                            f"accepted values: {sorted(self.config.accounts)}",
                        )
                    if expiry is None:
                        raise _Refusal(
                            "exception_expiry_required",
                            f"basis[{index}] is an exception and must carry an expiry_date",
                            f"basis[{index}].expiry_date",
                            "an exception lapses on its expiry date",
                        )
                    if expiry < effective:
                        raise _Refusal(
                            "invalid_expiry",
                            f"basis[{index}].expiry_date precedes its effective_date",
                            f"basis[{index}].expiry_date",
                            f"accepted values: on or after {effective}",
                        )
                elif expiry is not None:
                    raise _Refusal(
                        "expiry_not_allowed",
                        f"basis[{index}] is {status} and may not carry an expiry_date",
                        f"basis[{index}].expiry_date",
                        "only exception rows carry an expiry_date",
                    )
                if status == "revoked":
                    if revoked_on is None:
                        raise _Refusal(
                            "revoked_on_required",
                            f"basis[{index}] is revoked and must carry revoked_on",
                            f"basis[{index}].revoked_on",
                            "the register records the revocation date",
                        )
                elif revoked_on is not None:
                    raise _Refusal(
                        "revoked_on_not_allowed",
                        f"basis[{index}] is {status} and may not carry revoked_on",
                        f"basis[{index}].revoked_on",
                        "only revoked rows carry revoked_on",
                    )
                citation = row.get("register_citation")
                if not isinstance(citation, str) or not citation.strip():
                    raise _Refusal(
                        "register_citation_required",
                        f"basis[{index}].register_citation is required",
                        f"basis[{index}].register_citation",
                        "cite the register entry id, key and effective date",
                    )
                read_as_of = _parse_date(
                    row.get("register_read_as_of"),
                    f"basis[{index}].register_read_as_of",
                )
                if read_as_of > today:
                    raise _Refusal(
                        "register_read_in_future",
                        f"basis[{index}].register_read_as_of follows the current local date",
                        f"basis[{index}].register_read_as_of",
                        f"accepted values: on or before {today}",
                    )
                value = _key_value_text(row.get("value"), f"basis[{index}].value", key)
                if effective > as_of:
                    raise _Refusal(
                        "basis_not_yet_effective",
                        "A basis row cannot apply to an as-of date earlier than its effective date",
                        f"basis[{index}].effective_date",
                        f"{effective} is after as_of_date {as_of}",
                    )
                signature = (key, scope, status, value)
                if signature in seen:
                    raise _Refusal(
                        "duplicate_basis_row",
                        f"basis[{index}] repeats an identical {key} row for the same scope and status",
                        f"basis[{index}]",
                        "supply each register value once per run",
                    )
                seen.append(signature)
                parsed_rows.append(
                    {
                        "key": key,
                        "value": value,
                        "unit": unit,
                        "scope_account_id": scope,
                        "status": status,
                        "effective_date": effective,
                        "expiry_date": expiry,
                        "revoked_on": revoked_on,
                        "register_citation": citation.strip(),
                        "register_read_as_of": read_as_of,
                    }
                )
            amendment: Optional[AmendmentUnderReview] = None
            if amendment_under_review is not None:
                if not isinstance(amendment_under_review, dict):
                    raise _Refusal(
                        "validation_error",
                        "amendment_under_review must be an object",
                        "amendment_under_review",
                        "expected key, prior_value, new_value, effective_date, session_reference",
                    )
                raw_key = amendment_under_review.get("key")
                if not isinstance(raw_key, str) or raw_key not in KEY_UNITS:
                    raise _Refusal(
                        "unknown_key",
                        "amendment_under_review.key is not a shared restriction key",
                        "amendment_under_review.key",
                        f"accepted values: {sorted(KEY_UNITS)}",
                    )
                amendment_effective = _parse_date(
                    amendment_under_review.get("effective_date"),
                    "amendment_under_review.effective_date",
                )
                new_value = _key_value_text(
                    amendment_under_review.get("new_value"),
                    "amendment_under_review.new_value",
                    raw_key,
                )
                prior_raw = amendment_under_review.get("prior_value")
                prior_value = (
                    None
                    if prior_raw is None
                    else _key_value_text(
                        prior_raw,
                        "amendment_under_review.prior_value",
                        raw_key,
                    )
                )
                session_reference = amendment_under_review.get("session_reference")
                if session_reference is not None:
                    session_reference = _text(
                        session_reference, "amendment_under_review.session_reference"
                    )
                matched = [
                    candidate
                    for candidate in parsed_rows
                    if candidate["key"] == raw_key
                    and candidate["effective_date"] == amendment_effective
                    and candidate["status"] != "revoked"
                ]
                if not matched:
                    raise _Refusal(
                        "amendment_not_in_basis",
                        "amendment_under_review must name a non-revoked basis row of this run",
                        "amendment_under_review.effective_date",
                        f"no {raw_key} row effective {amendment_effective} is present",
                    )
                if not any(
                    candidate["value"].strip().lower() == new_value.strip().lower()
                    for candidate in matched
                ):
                    raise _Refusal(
                        "amendment_value_mismatch",
                        "amendment_under_review.new_value must equal the matching basis row value",
                        "amendment_under_review.new_value",
                        f"the {raw_key} row effective {amendment_effective} carries"
                        f" {matched[0]['value']}",
                    )
                amendment = AmendmentUnderReview(
                    key=raw_key,
                    prior_value=prior_value,
                    new_value=new_value,
                    effective_date=amendment_effective,
                    session_reference=session_reference,
                )
            baseline_run: Optional[CheckRun] = None
            if baseline_run_ref is not None:
                baseline_run_ref = _text(baseline_run_ref, "baseline_run_ref")
                baseline_run = self.config.check_runs.get(baseline_run_ref)
                if baseline_run is None:
                    raise _Refusal(
                        "unknown_run",
                        "No check run matches baseline_run_ref",
                        "baseline_run_ref",
                        f"not found; accepted values: {sorted(self.config.check_runs)}",
                    )
                if baseline_run.status != "completed":
                    raise _Refusal(
                        "invalid_baseline_run",
                        "The baseline run must be completed",
                        "baseline_run_ref",
                        f"run {baseline_run_ref} is {baseline_run.status}",
                    )
                if baseline_run.household_id != household_id:
                    raise _Refusal(
                        "baseline_household_mismatch",
                        "The baseline run belongs to another household",
                        "baseline_run_ref",
                        f"run {baseline_run_ref} belongs to {baseline_run.household_id}",
                    )
            supersedes_run: Optional[CheckRun] = None
            if supersedes_run_ref is not None:
                supersedes_run_ref = _text(supersedes_run_ref, "supersedes_run_ref")
                supersedes_run = self.config.check_runs.get(supersedes_run_ref)
                if supersedes_run is None:
                    raise _Refusal(
                        "unknown_run",
                        "No check run matches supersedes_run_ref",
                        "supersedes_run_ref",
                        f"not found; accepted values: {sorted(self.config.check_runs)}",
                    )
                if supersedes_run.status != "completed":
                    raise _Refusal(
                        "invalid_superseded_run",
                        "Only a completed run can be corrected",
                        "supersedes_run_ref",
                        f"run {supersedes_run_ref} is {supersedes_run.status}",
                    )
                if supersedes_run.household_id != household_id:
                    raise _Refusal(
                        "supersede_household_mismatch",
                        "The corrected run belongs to another household",
                        "supersedes_run_ref",
                        f"run {supersedes_run_ref} belongs to {supersedes_run.household_id}",
                    )
                if not isinstance(supersede_reason, str) or not supersede_reason.strip():
                    raise _Refusal(
                        "supersede_reason_required",
                        "A correcting run must state why the prior run is superseded",
                        "supersede_reason",
                        "a non-blank reason is required with supersedes_run_ref",
                    )
            elif supersede_reason is not None:
                raise _Refusal(
                    "supersede_reason_without_supersession",
                    "supersede_reason is only accepted when correcting a completed run",
                    "supersede_reason",
                    "omit it, or supply supersedes_run_ref",
                )
            run_ref, next_run_seq = self._next_run_ref()
            rows = []
            for index, row in enumerate(parsed_rows):
                rows.append(
                    RuleBasis(
                        basis_id=f"{run_ref}:basis:{index:02d}",
                        run_ref=run_ref,
                        **row,
                    )
                )
            run = CheckRun(
                run_ref=run_ref,
                household_id=household_id,
                snapshot_ref=snapshot_ref,
                valuation_date=snapshot.valuation_date,
                as_of_date=as_of,
                status="draft",
                created_at=self.config.current_time,
                amendment_under_review=amendment,
                baseline_run_ref=baseline_run.run_ref if baseline_run else None,
                supersedes_run_ref=supersedes_run.run_ref if supersedes_run else None,
                supersede_reason=(
                    supersede_reason.strip()
                    if supersedes_run is not None and supersede_reason is not None
                    else None
                ),
            )
            self.config.check_runs[run_ref] = run
            for row in rows:
                self.config.rule_bases[row.basis_id] = row
            self.config.run_seq = next_run_seq
            return {"run": self._run_payload(run, include_results=False)}
        except _Refusal as refusal:
            return refusal.envelope()

    def _governing_signature(self, result: KeyResult) -> tuple:
        rows = [
            self.config.rule_bases[basis_id]
            for basis_id in result.governing_basis_ids
            if basis_id in self.config.rule_bases
        ]
        return tuple(
            (
                row.key,
                row.value,
                row.unit,
                row.scope_account_id,
                row.status,
                row.effective_date,
                row.expiry_date,
            )
            for row in rows
        )

    def _classify(
        self,
        result: KeyResult,
        baseline_results: Dict[Tuple[str, str], KeyResult],
        amendment_key: Optional[str],
        baseline_run_ref: Optional[str],
    ) -> str:
        if baseline_run_ref is None:
            return "not_applicable"
        baseline = baseline_results.get((result.key, result.account_id))
        if baseline is None:
            return "changed_outside_amendment"
        if amendment_key is not None and result.key == amendment_key:
            return "touched_by_amendment"
        if self._governing_signature(result) != self._governing_signature(baseline):
            return "changed_outside_amendment"
        if result.limit_value != baseline.limit_value:
            return "changed_outside_amendment"
        if (
            result.verdict != baseline.verdict
            or result.headroom_usd != baseline.headroom_usd
            or result.headroom_pp != baseline.headroom_pp
        ):
            return "unexpected_change"
        return "untouched_unchanged"

    def _run_warnings(self, run: CheckRun) -> List[dict]:
        warnings: List[dict] = []
        today = self._local_today()
        if run.status == "superseded":
            warnings.append(
                {
                    "code": "run_superseded",
                    "message": f"Run {run.run_ref} was superseded by"
                    f" {run.superseded_by_run_ref}: {run.supersede_reason}",
                }
            )
        snapshot = self.config.snapshots.get(run.snapshot_ref)
        if snapshot is not None and snapshot.status != "current":
            warnings.append(
                {
                    "code": "snapshot_superseded",
                    "message": f"Snapshot {snapshot.snapshot_ref} was superseded by"
                    f" {snapshot.superseded_by_snapshot_ref}; cite the replacement",
                }
            )
        for result in self._run_results(run.run_ref):
            applied = result.exception_applied
            if applied is not None and applied.expiry_date < today:
                warnings.append(
                    {
                        "code": "exception_expired_since_run",
                        "message": f"The {result.key} exception for {result.account_id} expired"
                        f" {applied.expiry_date}; this run keeps its {run.as_of_date} verdict and a"
                        " new run is required for the current truth",
                    }
                )
        return warnings

    @tool
    def evaluate_check_run(self, run_ref: str) -> dict:
        """Execute a draft run atomically and store its per-key, per-account verdicts.

        Applicability is decided at the run's as_of_date: a durable row governs every later
        date, an account-scoped exception overrides it only inside its inclusive window, and a
        revoked row never governs but stays visible in the basis. Every percentage uses the
        stated account market value. A refusal leaves the run in draft with no stored results;
        a completed run is immutable and is corrected by a new run citing supersedes_run_ref.

        Args:
            run_ref: Draft run from create_check_run.

        Returns:
            {"run": {... status completed, completed_at, result_counts, supersede links},
            "results": [...]} with verdict, governing_basis, limit, observed values, ceiling or
            floor, headroom, exception_applied, flags, tested_items, basis_text and
            amendment_classification for each key and account.
        """
        try:
            run_ref = _text(run_ref, "run_ref")
            run = self.config.check_runs.get(run_ref)
            if run is None:
                raise _Refusal(
                    "unknown_run",
                    "No check run matches run_ref",
                    "run_ref",
                    f"not found; accepted values: {sorted(self.config.check_runs)}",
                )
            if run.status != "draft":
                raise _Refusal(
                    "run_not_draft",
                    "Only a draft run can be evaluated; stored results are immutable",
                    "run_ref",
                    f"run {run_ref} is {run.status}; create a new run instead",
                )
            snapshot = self.config.snapshots.get(run.snapshot_ref)
            if snapshot is None:
                raise _Refusal(
                    "unknown_snapshot",
                    "The run cites a snapshot that no longer exists",
                    "run_ref",
                    f"snapshot {run.snapshot_ref} not found",
                )
            accounts = [
                account
                for account in self.config.accounts.values()
                if account.household_id == run.household_id
            ]
            valuations = {
                av.account_id: av
                for av in self.config.account_valuations.values()
                if av.snapshot_ref == run.snapshot_ref
            }
            positions = [
                pos
                for pos in self.config.positions.values()
                if pos.snapshot_ref == run.snapshot_ref
            ]
            basis = self._run_basis(run.run_ref)
            for row in basis:
                if row.effective_date > run.as_of_date:
                    raise _Refusal(
                        "basis_not_yet_effective",
                        "A basis row cannot be applied before its effective date",
                        f"basis[{row.key}].effective_date",
                        f"{row.effective_date} is after as_of_date {run.as_of_date}",
                    )
            results = _evaluate_run_core(
                run.snapshot_ref,
                run.run_ref,
                run.as_of_date,
                accounts,
                valuations,
                positions,
                self.config.securities,
                basis,
            )
            baseline_results: Dict[Tuple[str, str], KeyResult] = {}
            if run.baseline_run_ref is not None:
                baseline = self.config.check_runs.get(run.baseline_run_ref)
                if baseline is not None:
                    baseline_results = {
                        (row.key, row.account_id): row
                        for row in self._run_results(baseline.run_ref)
                    }
            amendment_key = (
                run.amendment_under_review.key
                if run.amendment_under_review is not None
                else None
            )
            for result in results:
                result.amendment_classification = self._classify(
                    result, baseline_results, amendment_key, run.baseline_run_ref
                )
            counts = _counts(results)
            for result in results:
                self.config.key_results[result.result_id] = result
            run.status = "completed"
            run.completed_at = self.config.current_time
            run.result_counts = counts
            if run.supersedes_run_ref is not None:
                previous = self.config.check_runs.get(run.supersedes_run_ref)
                if previous is not None and previous.status == "completed":
                    previous.status = "superseded"
                    previous.superseded_by_run_ref = run.run_ref
                    previous.supersede_reason = run.supersede_reason
            payload = self._run_payload(run, include_results=False)
            return {
                "run": payload,
                "results": [self._result_payload(row) for row in self._run_results(run.run_ref)],
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_check_run(self, run_ref: str) -> dict:
        """Read a draft, completed or superseded run with all of its stored evidence.

        Warnings are computed from the member's current_time, never from caller-supplied
        time, so a stale run is flagged rather than silently recomputed. Read-only.

        Args:
            run_ref: Run to read, from create_check_run, find_household or a prior read.

        Returns:
            {"run": {... basis rows, amendment, baseline and supersede links, result_counts},
            "results": [one row per key and account], "warnings": [{code, message}]} where a
            warning covers a superseded run or snapshot or an exception that has expired.
        """
        try:
            run_ref = _text(run_ref, "run_ref")
            run = self.config.check_runs.get(run_ref)
            if run is None:
                raise _Refusal(
                    "unknown_run",
                    "No check run matches run_ref",
                    "run_ref",
                    f"not found; accepted values: {sorted(self.config.check_runs)}",
                )
            return {
                "run": self._run_payload(run, include_results=False),
                "results": [self._result_payload(row) for row in self._run_results(run.run_ref)],
                "warnings": self._run_warnings(run),
            }
        except _Refusal as refusal:
            return refusal.envelope()

    def _observed_text(self, result: KeyResult) -> Optional[str]:
        if result.observed_value_pct is not None:
            return f"{_pct_text(Decimal(str(result.observed_value_pct)))}%"
        if result.observed_value_usd is not None:
            return f"{_usd_text(Decimal(str(result.observed_value_usd)))} USD"
        return None

    def _limit_text(self, result: KeyResult) -> Optional[str]:
        if result.limit_value is None:
            return None
        if result.limit_unit == "percent_of_account_market_value":
            if result.exception_applied is not None:
                return (
                    f"{result.limit_value}% exception through"
                    f" {result.exception_applied.expiry_date}"
                )
            return f"{result.limit_value}%"
        if result.limit_unit == "prohibition":
            return "prohibited"
        return result.limit_value

    def _headroom_text(self, result: KeyResult) -> Optional[str]:
        if result.headroom_usd is None:
            return None
        text = f"{_usd_text(Decimal(str(result.headroom_usd)))} USD"
        if result.headroom_pp is not None:
            text += f" ({_pct_text(Decimal(str(result.headroom_pp)))} pp)"
        return text

    @tool
    def compare_check_runs(self, baseline_run_ref: str, candidate_run_ref: str) -> dict:
        """Compare two completed runs to prove which keys the amendment touched.

        A row is untouched_unchanged only when the candidate declares no amendment for that
        key and its governing basis, verdict and headroom all match the baseline; a moved
        verdict on an identical basis is unexpected_change, and a changed governing value
        outside the declared amendment is changed_outside_amendment. Read-only.

        Args:
            baseline_run_ref: Earlier completed run, e.g. run_0001.
            candidate_run_ref: Later completed run to compare against it.

        Returns:
            {"comparison": {household_id, runs, amendment_key, touched_keys, untouched_keys,
            unexpected_changes, rows, missing_in_baseline, missing_in_candidate}}; each row
            carries both governing values, verdicts, headrooms and its classification.
        """
        try:
            baseline_run_ref = _text(baseline_run_ref, "baseline_run_ref")
            candidate_run_ref = _text(candidate_run_ref, "candidate_run_ref")
            baseline = self.config.check_runs.get(baseline_run_ref)
            candidate = self.config.check_runs.get(candidate_run_ref)
            if baseline is None or candidate is None:
                missing = baseline_run_ref if baseline is None else candidate_run_ref
                raise _Refusal(
                    "unknown_run",
                    "No check run matches the supplied reference",
                    "baseline_run_ref" if baseline is None else "candidate_run_ref",
                    f"{missing} not found; accepted values: {sorted(self.config.check_runs)}",
                )
            for run in (baseline, candidate):
                if run.status != "completed":
                    raise _Refusal(
                        "invalid_comparison",
                        "Both runs must be completed and belong to the same household",
                        "candidate_run_ref" if run is candidate else "baseline_run_ref",
                        f"run {run.run_ref} is {run.status}",
                    )
            if baseline.household_id != candidate.household_id:
                raise _Refusal(
                    "invalid_comparison",
                    "Both runs must be completed and belong to the same household",
                    "candidate_run_ref",
                    f"run {candidate_run_ref} belongs to {candidate.household_id}",
                )
            base_rows = {
                (row.key, row.account_id): row for row in self._run_results(baseline.run_ref)
            }
            cand_rows = {
                (row.key, row.account_id): row for row in self._run_results(candidate.run_ref)
            }
            amendment_key = (
                candidate.amendment_under_review.key
                if candidate.amendment_under_review is not None
                else None
            )
            account_ids = sorted(
                {account_id for (_key, account_id) in list(base_rows) + list(cand_rows)},
                key=self._account_order,
            )
            rows: List[dict] = []
            touched: List[str] = []
            untouched: List[str] = []
            unexpected: List[str] = []
            missing_in_baseline: List[dict] = []
            missing_in_candidate: List[dict] = []
            for key in KEY_ORDER:
                present = False
                all_untouched = True
                key_touched = False
                for account_id in account_ids:
                    base_row = base_rows.get((key, account_id))
                    cand_row = cand_rows.get((key, account_id))
                    if base_row is None and cand_row is None:
                        continue
                    present = True
                    if base_row is None:
                        missing_in_baseline.append({"key": key, "account_id": account_id})
                    if cand_row is None:
                        missing_in_candidate.append({"key": key, "account_id": account_id})
                    if base_row is None or cand_row is None:
                        classification = "changed_outside_amendment"
                        governing_value_changed = True
                        verdict_changed = True
                        headroom_changed = True
                    else:
                        governing_value_changed = (
                            self._governing_signature(cand_row)
                            != self._governing_signature(base_row)
                            or cand_row.limit_value != base_row.limit_value
                        )
                        verdict_changed = cand_row.verdict != base_row.verdict
                        headroom_changed = (
                            cand_row.headroom_usd != base_row.headroom_usd
                            or cand_row.headroom_pp != base_row.headroom_pp
                        )
                        if amendment_key is not None and key == amendment_key:
                            classification = "touched_by_amendment"
                        elif governing_value_changed:
                            classification = "changed_outside_amendment"
                        elif verdict_changed or headroom_changed:
                            classification = "unexpected_change"
                        else:
                            classification = "untouched_unchanged"
                    if classification != "untouched_unchanged":
                        all_untouched = False
                    if classification in ("touched_by_amendment", "changed_outside_amendment"):
                        key_touched = True
                    if classification == "unexpected_change" and key not in unexpected:
                        unexpected.append(key)
                    rows.append(
                        {
                            "key": key,
                            "account_id": account_id,
                            "baseline_governing_value": (
                                base_row.limit_value if base_row is not None else None
                            ),
                            "candidate_governing_value": (
                                cand_row.limit_value if cand_row is not None else None
                            ),
                            "governing_value_changed": governing_value_changed,
                            "baseline_verdict": (
                                base_row.verdict if base_row is not None else None
                            ),
                            "candidate_verdict": (
                                cand_row.verdict if cand_row is not None else None
                            ),
                            "verdict_changed": verdict_changed,
                            "baseline_headroom_usd": (
                                base_row.headroom_usd if base_row is not None else None
                            ),
                            "candidate_headroom_usd": (
                                cand_row.headroom_usd if cand_row is not None else None
                            ),
                            "headroom_changed": headroom_changed,
                            "classification": classification,
                            "unexpected_change": classification == "unexpected_change",
                        }
                    )
                if present and key_touched and key not in touched:
                    touched.append(key)
                if present and all_untouched and key not in untouched:
                    untouched.append(key)
            return {
                "comparison": {
                    "household_id": candidate.household_id,
                    "baseline_run_ref": baseline.run_ref,
                    "candidate_run_ref": candidate.run_ref,
                    "amendment_key": amendment_key,
                    "touched_keys": touched,
                    "untouched_keys": untouched,
                    "unexpected_changes": unexpected,
                    "rows": rows,
                    "missing_in_baseline": missing_in_baseline,
                    "missing_in_candidate": missing_in_candidate,
                }
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_evidence_cite(self, run_ref: str) -> dict:
        """Return the compact evidence block a session record or summary may cite.

        The block is derived on demand from a completed run and stores nothing; it cites the
        register entry behind every verdict and never carries session or summary text. A draft
        is refused, and retired evidence is returned with do_not_use set.

        Args:
            run_ref: Completed run to cite, e.g. run_0001.

        Returns:
            {"evidence": {run, snapshot, valuation_date, as_of_date, accounts, lines with
            verdict, observed, limit, headroom and basis_citation, exception_expiries,
            touched_keys, untouched_keys, result_counts, do_not_use, do_not_use_reason}}.
        """
        try:
            run_ref = _text(run_ref, "run_ref")
            run = self.config.check_runs.get(run_ref)
            if run is None:
                raise _Refusal(
                    "unknown_run",
                    "No check run matches run_ref",
                    "run_ref",
                    f"not found; accepted values: {sorted(self.config.check_runs)}",
                )
            if run.status == "draft":
                raise _Refusal(
                    "run_not_completed",
                    "Evidence can only be cited from a completed run",
                    "run_ref",
                    "status is draft; evaluate_check_run completes the run",
                )
            snapshot = self.config.snapshots.get(run.snapshot_ref)
            reasons: List[str] = []
            if run.status == "superseded":
                reasons.append(
                    f"run {run.run_ref} was superseded by {run.superseded_by_run_ref}:"
                    f" {run.supersede_reason}"
                )
            if snapshot is not None and snapshot.status != "current":
                reasons.append(
                    f"snapshot {snapshot.snapshot_ref} was superseded by"
                    f" {snapshot.superseded_by_snapshot_ref}: {snapshot.supersede_reason}"
                )
            results = self._run_results(run.run_ref)
            lines: List[dict] = []
            expiries: List[dict] = []
            touched: List[str] = []
            untouched: List[str] = []
            for result in results:
                citations = [
                    self.config.rule_bases[basis_id].register_citation
                    for basis_id in result.governing_basis_ids
                    if basis_id in self.config.rule_bases
                ]
                lines.append(
                    {
                        "key": result.key,
                        "account_id": result.account_id,
                        "verdict": result.verdict,
                        "observed": self._observed_text(result),
                        "limit": self._limit_text(result),
                        "headroom": self._headroom_text(result),
                        "basis_citation": ", ".join(citations) if citations else None,
                        "basis_text": result.basis_text,
                        "flags": list(result.flags),
                    }
                )
                if result.exception_applied is not None:
                    expiries.append(
                        {
                            "key": result.key,
                            "account_id": result.account_id,
                            "expiry_date": result.exception_applied.expiry_date,
                            "days_remaining": result.exception_applied.days_remaining,
                        }
                    )
                if result.amendment_classification == "touched_by_amendment":
                    if result.key not in touched:
                        touched.append(result.key)
                if result.amendment_classification != "untouched_unchanged":
                    if result.key in untouched:
                        untouched.remove(result.key)
                elif result.key not in untouched and result.key not in touched:
                    untouched.append(result.key)
            accounts_payload = []
            for av in self._valuations_for_snapshot(run.snapshot_ref):
                account = self.config.accounts.get(av.account_id)
                accounts_payload.append(
                    {
                        "account_id": av.account_id,
                        "label": account.label if account else av.account_id,
                        "market_value_usd": av.market_value_usd,
                        "borrowing_balance_usd": av.borrowing_balance_usd,
                    }
                )
            return {
                "evidence": {
                    "run_ref": run.run_ref,
                    "household_id": run.household_id,
                    "snapshot_ref": run.snapshot_ref,
                    "valuation_date": run.valuation_date,
                    "as_of_date": run.as_of_date,
                    "accounts": accounts_payload,
                    "lines": lines,
                    "exception_expiries": expiries,
                    "touched_keys": touched,
                    "untouched_keys": [key for key in untouched if key not in touched],
                    "result_counts": self._counts_payload(run.result_counts),
                    "do_not_use": bool(reasons),
                    "do_not_use_reason": " ".join(reasons) if reasons else None,
                }
            }
        except _Refusal as refusal:
            return refusal.envelope()


TOOL_CLASS = AdvisorChecks

"""Ledgerline billing-operations console for HarborCloud's billing analyst.

Receives Covenant's versioned SLA credit decisions, applies or voids USD account
credit memos with effective instants, exports versioned memo snapshots to
HarborDesk, and provides account credit reconciliation reads.
"""

import math
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool

CURRENCY = "USD"
_OUTCOMES = ("APPROVED", "PARTIAL", "DENIED")
_REASON_CODES = (
    "SLA_RESPONSE_BREACH",
    "SLA_AVAILABILITY_BREACH",
    "GOODWILL",
    "NO_BREACH",
    "OUT_OF_SCOPE",
)
_MEMO_STATUSES = ("APPLIED", "VOIDED")
_MAX_AMOUNT = Decimal("1000000000")
_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_DATE_TIME_HINT = {"format": "date-time"}


# --------------------------------------------------------------------------- #
# Time, money and reference helpers
# --------------------------------------------------------------------------- #
try:  # pragma: no cover - tzdata is normally present
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = None


def _nth_sunday_utc(year: int, month: int, n: int, hour_utc: int) -> datetime:
    first = datetime(year, month, 1, tzinfo=timezone.utc)
    first_sunday = 1 + (6 - first.weekday()) % 7
    return datetime(year, month, first_sunday + 7 * (n - 1), hour_utc, tzinfo=timezone.utc)


def _eastern_offset_hours(utc: datetime) -> int:
    dst_start = _nth_sunday_utc(utc.year, 3, 2, 7)
    dst_end = _nth_sunday_utc(utc.year, 11, 1, 6)
    return -4 if dst_start <= utc < dst_end else -5


def _eastern_period(instant: datetime) -> str:
    """America/New_York YYYY-MM label for an aware instant (monthly credit period)."""
    utc = instant.astimezone(timezone.utc)
    if _EASTERN is not None:
        return utc.astimezone(_EASTERN).strftime("%Y-%m")
    return (utc + timedelta(hours=_eastern_offset_hours(utc))).strftime("%Y-%m")


def _parse_instant(value: object, field: str = "timestamp") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO 8601 date-time string")
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except Exception:
        raise ValueError(f"{field} must be an ISO 8601 date-time; received {value!r}")
    if parsed.tzinfo is None or parsed.tzinfo.utcoffset(parsed) is None:
        raise ValueError(f"{field} must include a timezone offset; received {value!r}")
    return parsed


def _to_cents(value: object) -> int:
    """Exact smallest-unit conversion for a USD amount declared at 2 decimals."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError("amount must be a JSON number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("amount must be finite")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"amount {value!r} is not a valid decimal value")
    if not amount.is_finite():
        raise ValueError("amount must be finite")
    if abs(amount) > _MAX_AMOUNT:
        raise ValueError(f"amount {amount} is outside the supported range (at most {_MAX_AMOUNT})")
    cents = amount * 100
    if cents != cents.to_integral_value():
        raise ValueError(f"amount {amount} must have at most two decimal places")
    return int(cents)


def _money(value: object) -> float:
    return _to_cents(value) / 100


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def _period_ok(period: Optional[str]) -> bool:
    if period is None:
        return True
    return isinstance(period, str) and _PERIOD_RE.match(period) is not None


def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    out = {"success": False, "code": code, "message": message}
    if field is not None:
        out["field"] = field
    return out


def _default_accounts() -> Dict[str, "Account"]:
    rows = (
        ("ACCT-1001", "Casco Bay Health"),
        ("ACCT-1002", "Kestrel Freight"),
        ("ACCT-1003", "North Atlantic Title"),
        ("ACCT-1004", "Pine State Utilities"),
        ("ACCT-1005", "Breakwater Analytics"),
    )
    return {account_id: Account(account_id=account_id, account_name=name) for account_id, name in rows}


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #
class Account(BaseModel):
    """Read-only customer account reference row; HarborDesk owns IDs and labels."""

    account_id: str = Field(description="Authoritative common party identifier, e.g. ACCT-1004.")
    account_name: str = Field(description="HarborDesk display-label snapshot; account_id is authoritative.")


class ReceivedCreditDecision(BaseModel):
    """Immutable local copy of one Covenant credit-decision wire version."""

    decision_id: str = Field(description="Stable Covenant business decision ID; joins all versions.")
    decision_version: int = Field(ge=1, description="Version number starting at 1; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1, otherwise the immediately prior decision version."
    )
    review_request_id: str = Field(description="Covenant review_request_id carried unchanged.")
    review_request_version: int = Field(ge=1, description="Exact reviewed request version, carried unchanged.")
    case_id: str = Field(description="HarborDesk case ID carried unchanged; Ledgerline does not own cases.")
    account_id: str = Field(description="Authoritative customer account ID; must exist in the account reference.")
    outcome: Literal["APPROVED", "PARTIAL", "DENIED"] = Field(description="Closed Covenant credit outcome.")
    credit_amount: float = Field(
        ge=0,
        description="Decimal USD amount quantized to two places; DENIED is 0.00. Copied, never recomputed.",
    )
    currency: Literal["USD"] = Field(description="USD, uppercase ISO code fixed by the shared contract.")
    sla_target_minutes: Optional[int] = Field(
        ge=0, description="Covenant plan/SLA snapshot in minutes, carried unchanged and never recomputed."
    )
    actual_minutes: int = Field(
        ge=0, description="Covenant measured minutes, carried unchanged and never recomputed."
    )
    reason_code: Literal[
        "SLA_RESPONSE_BREACH",
        "SLA_AVAILABILITY_BREACH",
        "GOODWILL",
        "NO_BREACH",
        "OUT_OF_SCOPE",
    ] = Field(description="Closed Covenant reason code; stored only.")
    decided_at: str = Field(description="Timezone-aware ISO 8601 instant when Covenant decided.")

    @model_validator(mode="after")
    def _check_decision(self) -> "ReceivedCreditDecision":
        if self.decision_version == 1:
            if self.supersedes_version is not None:
                raise ValueError("supersedes_version must be null on decision version 1")
        elif self.supersedes_version is None or self.supersedes_version >= self.decision_version:
            raise ValueError("supersedes_version must name the immediately prior decision version")
        cents = _to_cents(self.credit_amount)
        if self.outcome == "DENIED" and cents != 0:
            raise ValueError("DENIED decisions must carry credit_amount 0.00")
        if self.outcome in ("APPROVED", "PARTIAL") and cents <= 0:
            raise ValueError(f"{self.outcome} decisions require a positive credit_amount")
        _parse_instant(self.decided_at, "decided_at")
        return self


class MemoWirePayload(BaseModel):
    """Complete memo snapshot exported to HarborDesk; exactly the shared wire keys."""

    memo_id: str = Field(description="Ledgerline memo business ID.")
    memo_version: int = Field(description="Exact memo version exported.")
    supersedes_version: Optional[int] = Field(default=None, description="Null on version 1, else the prior version.")
    decision_id: str = Field(description="Cited Covenant decision ID.")
    decision_version: int = Field(description="Exact cited decision version.")
    case_id: str = Field(description="HarborDesk case ID carried from the cited decision.")
    account_id: str = Field(description="Authoritative customer account ID.")
    amount: float = Field(description="Decimal USD amount quantized to two places.")
    currency: Literal["USD"] = Field(description="USD.")
    status: Literal["APPLIED", "VOIDED"] = Field(description="APPLIED applies the credit, VOIDED reverses it.")
    effective_at: str = Field(description="Timezone-aware ISO 8601 accounting-effective instant.")


class CreditMemo(BaseModel):
    """One Ledgerline-owned credit memo version; prior versions are never rewritten."""

    memo_id: str = Field(description="Stable Ledgerline memo business ID, MEMO-2026-NNNN.")
    memo_version: int = Field(ge=1, description="Version number starting at 1; highest is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1, otherwise the immediately prior memo version."
    )
    decision_id: str = Field(description="Cited Covenant decision ID.")
    decision_version: int = Field(ge=1, description="Exact cited decision version; a void retains the reversed one.")
    case_id: str = Field(description="HarborDesk case ID carried from the applied decision.")
    account_id: str = Field(description="Authoritative customer account ID.")
    amount: float = Field(
        ge=0, description="Decimal USD amount quantized to two places; APPLIED copies the decision, VOIDED reverses."
    )
    currency: Literal["USD"] = Field(description="USD.")
    status: Literal["APPLIED", "VOIDED"] = Field(description="APPLIED or VOIDED; a VOIDED current version is terminal.")
    effective_at: str = Field(
        description="Timezone-aware ISO 8601 accounting-effective instant; period derived in America/New_York."
    )
    change_reason: Optional[str] = Field(
        default=None, description="Local correction or void explanation; null on the initial apply; never exported."
    )

    @model_validator(mode="after")
    def _check_memo(self) -> "CreditMemo":
        if self.memo_version == 1:
            if self.supersedes_version is not None:
                raise ValueError("supersedes_version must be null on memo version 1")
            if self.change_reason is not None:
                raise ValueError("change_reason must be null on memo version 1")
        else:
            if self.supersedes_version != self.memo_version - 1:
                raise ValueError("supersedes_version must equal the immediately prior memo version")
            if not isinstance(self.change_reason, str) or not self.change_reason.strip():
                raise ValueError("change_reason is required on memo versions after the first")
        _to_cents(self.amount)
        _parse_instant(self.effective_at, "effective_at")
        return self


class MemoDispatch(BaseModel):
    """Local per-version export state: which memo version HarborDesk has been sent."""

    memo_id: str = Field(description="Memo business ID exported.")
    memo_version: int = Field(ge=1, description="Exact memo version exported.")
    dispatched_at: str = Field(description="Timezone-aware instant from current_time when the version was exported.")
    payload: MemoWirePayload = Field(description="Exact wire snapshot retained for no-op re-export.")

    @field_validator("dispatched_at")
    @classmethod
    def _check_dispatched_at(cls, value: str) -> str:
        _parse_instant(value, "dispatched_at")
        return value


class LedgerlineState(BaseModel):
    """Complete Ledgerline state: reference rows, received wires, memo versions, exports."""

    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="Runtime-owned current instant; every tool stamps and compares against it.",
    )
    accounts: Dict[str, Account] = Field(
        default_factory=_default_accounts, description="Read-only customer account reference keyed by account_id."
    )
    decisions: Dict[str, ReceivedCreditDecision] = Field(
        default_factory=dict,
        description="Received Covenant decision versions keyed '<decision_id>:<decision_version>'.",
    )
    memos: Dict[str, CreditMemo] = Field(
        default_factory=dict, description="Memo versions keyed '<memo_id>:<memo_version>'."
    )
    dispatches: Dict[str, MemoDispatch] = Field(
        default_factory=dict, description="HarborDesk memo exports keyed '<memo_id>:<memo_version>'."
    )
    memo_seq: int = Field(default=0, ge=0, description="Last issued MEMO-2026-NNNN sequence number.")


DATABASE_SCHEMA = [
    Account,
    ReceivedCreditDecision,
    MemoWirePayload,
    CreditMemo,
    MemoDispatch,
    LedgerlineState,
]


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": ["/decisions", "/memos", "/dispatches"],
    "advance": [],
    "protected": ["/accounts", "/current_time", "/memo_seq"],
    "collections": {},
}


def _row_field(row: dict, name: str, label: str):
    if not isinstance(row, dict) or name not in row:
        raise ValueError(f"{label}: missing field {name}")
    return row[name]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: links, copies and version chains."""
    _ = (before, mode)
    accounts = after.get("accounts") or {}
    decisions = after.get("decisions") or {}
    memos = after.get("memos") or {}
    dispatches = after.get("dispatches") or {}

    by_decision: Dict[str, List[dict]] = {}
    for key, row in decisions.items():
        label = f"decision {key}"
        decision_id = _row_field(row, "decision_id", label)
        version = _row_field(row, "decision_version", label)
        if key != f"{decision_id}:{version}":
            raise ValueError(f"{label}: storage key must be '<decision_id>:<decision_version>'")
        account_id = _row_field(row, "account_id", label)
        if account_id not in accounts:
            raise ValueError(
                f"{label}: account_id {account_id} is not in the account reference "
                f"({', '.join(sorted(accounts)) or 'none'})"
            )
        try:
            cents = _to_cents(_row_field(row, "credit_amount", label))
        except ValueError as exc:
            raise ValueError(f"{label}: credit_amount {row.get('credit_amount')!r}: {exc}")
        outcome = _row_field(row, "outcome", label)
        if outcome == "DENIED" and cents != 0:
            raise ValueError(f"{label}: outcome DENIED requires credit_amount 0.00, received {cents / 100}")
        if outcome in ("APPROVED", "PARTIAL") and cents <= 0:
            raise ValueError(f"{label}: outcome {outcome} requires a positive credit_amount, received {cents / 100}")
        try:
            _parse_instant(_row_field(row, "decided_at", label), "decided_at")
        except ValueError as exc:
            raise ValueError(f"{label}: {exc}")
        supersedes = row.get("supersedes_version")
        if version == 1 and supersedes is not None:
            raise ValueError(f"{label}: supersedes_version must be null on version 1")
        if version != 1 and supersedes != version - 1:
            raise ValueError(f"{label}: supersedes_version must be {version - 1}, received {supersedes}")
        by_decision.setdefault(decision_id, []).append(row)

    for decision_id, rows in by_decision.items():
        versions = sorted(_row_field(r, "decision_version", f"decision {decision_id}") for r in rows)
        if versions != list(range(1, versions[-1] + 1)):
            raise ValueError(
                f"decision {decision_id}: held versions must be contiguous from 1, received {versions}"
            )

    by_memo: Dict[str, List[dict]] = {}
    for key, row in memos.items():
        label = f"memo {key}"
        memo_id = _row_field(row, "memo_id", label)
        version = _row_field(row, "memo_version", label)
        if key != f"{memo_id}:{version}":
            raise ValueError(f"{label}: storage key must be '<memo_id>:<memo_version>'")
        cited_key = f"{_row_field(row, 'decision_id', label)}:{_row_field(row, 'decision_version', label)}"
        cited = decisions.get(cited_key)
        if cited is None:
            raise ValueError(f"{label}: cited decision version {cited_key} has not been received")
        if _to_cents(_row_field(row, "amount", label)) != _to_cents(cited["credit_amount"]):
            raise ValueError(
                f"{label}: amount {row.get('amount')!r} must equal cited decision credit_amount "
                f"{cited['credit_amount']!r}"
            )
        if row.get("currency") != cited.get("currency"):
            raise ValueError(f"{label}: currency {row.get('currency')!r} must equal the cited decision currency")
        status = _row_field(row, "status", label)
        if status not in _MEMO_STATUSES:
            raise ValueError(f"{label}: status must be one of {list(_MEMO_STATUSES)}, received {status!r}")
        effective = _parse_instant(_row_field(row, "effective_at", label), "effective_at")
        decided = _parse_instant(cited["decided_at"], "decided_at")
        if status == "APPLIED" and cited["outcome"] == "DENIED":
            raise ValueError(f"{label}: an APPLIED memo cannot cite DENIED decision {cited_key}")
        supersedes = row.get("supersedes_version")
        if version == 1:
            if supersedes is not None:
                raise ValueError(f"{label}: supersedes_version must be null on version 1")
            if effective < decided:
                raise ValueError(f"{label}: effective_at precedes cited decided_at {cited['decided_at']}")
        else:
            if supersedes != version - 1:
                raise ValueError(f"{label}: supersedes_version must be {version - 1}, received {supersedes}")
            if not isinstance(row.get("change_reason"), str) or not row["change_reason"].strip():
                raise ValueError(f"{label}: change_reason is required on versions after the first")
            prior = memos.get(f"{memo_id}:{version - 1}")
            if prior is None:
                raise ValueError(f"{label}: prior version {memo_id}:{version - 1} is missing")
            if status == "VOIDED":
                if _to_cents(row.get("amount")) != _to_cents(prior.get("amount")):
                    raise ValueError(f"{label}: a VOIDED version must retain the reversed amount {prior.get('amount')!r}")
                if effective < _parse_instant(prior["effective_at"], "effective_at"):
                    raise ValueError(f"{label}: effective_at precedes the reversed version effective_at")
        by_memo.setdefault(memo_id, []).append(row)

    for memo_id, rows in by_memo.items():
        versions = sorted(_row_field(r, "memo_version", f"memo {memo_id}") for r in rows)
        if versions != list(range(1, versions[-1] + 1)):
            raise ValueError(f"memo {memo_id}: held versions must be contiguous from 1, received {versions}")

    for key, row in dispatches.items():
        label = f"dispatch {key}"
        memo_id = _row_field(row, "memo_id", label)
        version = _row_field(row, "memo_version", label)
        if key != f"{memo_id}:{version}":
            raise ValueError(f"{label}: storage key must be '<memo_id>:<memo_version>'")
        memo = memos.get(key)
        if memo is None:
            raise ValueError(f"{label}: exported memo version {key} does not exist")
        payload = _row_field(row, "payload", label)
        for field in ("decision_id", "decision_version", "case_id", "account_id", "currency", "status", "effective_at"):
            if payload.get(field) != memo.get(field):
                raise ValueError(
                    f"{label}: payload {field} {payload.get(field)!r} must match memo version value {memo.get(field)!r}"
                )
        if _to_cents(payload.get("amount")) != _to_cents(memo.get("amount")):
            raise ValueError(f"{label}: payload amount must match memo version amount {memo.get('amount')!r}")


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class Ledgerline:
    """Billing operations console used by HarborCloud's billing analyst."""

    def __init__(self, config: dict):
        self.config = LedgerlineState(**config)

    # -- helpers ---------------------------------------------------------- #
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _decision_at(self, decision_id: str, version: int) -> Optional[ReceivedCreditDecision]:
        return self.config.decisions.get(f"{decision_id}:{version}")

    def _highest_decision_version(self, decision_id: str) -> int:
        versions = [d.decision_version for d in self.config.decisions.values() if d.decision_id == decision_id]
        return max(versions) if versions else 0

    def _current_decision(self, decision_id: str) -> Optional[ReceivedCreditDecision]:
        highest = self._highest_decision_version(decision_id)
        if highest == 0:
            return None
        return self._decision_at(decision_id, highest)

    def _current_memo(self, memo_id: str) -> Optional[CreditMemo]:
        rows = [m for m in self.config.memos.values() if m.memo_id == memo_id]
        if not rows:
            return None
        return max(rows, key=lambda m: m.memo_version)

    def _active_application(self, decision_id: str, decision_version: int) -> Optional[str]:
        """Memo ID whose current version is APPLIED against this exact decision version."""
        for memo_id in sorted({m.memo_id for m in self.config.memos.values()}):
            current = self._current_memo(memo_id)
            if current is None or current.status != "APPLIED":
                continue
            if current.decision_id == decision_id and current.decision_version == decision_version:
                return memo_id
        return None

    def _citing_memo(self, decision_id: str, decision_version: int) -> Optional[CreditMemo]:
        """Any held memo version, across every memo_id and including superseded/VOIDED ones."""
        rows = [
            m
            for m in self.config.memos.values()
            if m.decision_id == decision_id and m.decision_version == decision_version
        ]
        if not rows:
            return None
        return max(rows, key=lambda m: (m.memo_id, m.memo_version))

    def _peek_memo_id(self) -> Tuple[int, str]:
        taken = {m.memo_id for m in self.config.memos.values()}
        seq = self.config.memo_seq
        while True:
            seq += 1
            candidate = f"MEMO-2026-{seq:04d}"
            if candidate not in taken:
                return seq, candidate

    @staticmethod
    def _decision_wire(decision: ReceivedCreditDecision) -> dict:
        return {
            "decision_id": decision.decision_id,
            "decision_version": decision.decision_version,
            "supersedes_version": decision.supersedes_version,
            "review_request_id": decision.review_request_id,
            "review_request_version": decision.review_request_version,
            "case_id": decision.case_id,
            "account_id": decision.account_id,
            "outcome": decision.outcome,
            "credit_amount": _money(decision.credit_amount),
            "currency": decision.currency,
            "sla_target_minutes": decision.sla_target_minutes,
            "actual_minutes": decision.actual_minutes,
            "reason_code": decision.reason_code,
            "decided_at": decision.decided_at,
        }

    @staticmethod
    def _memo_wire(memo: CreditMemo) -> dict:
        return {
            "memo_id": memo.memo_id,
            "memo_version": memo.memo_version,
            "supersedes_version": memo.supersedes_version,
            "decision_id": memo.decision_id,
            "decision_version": memo.decision_version,
            "case_id": memo.case_id,
            "account_id": memo.account_id,
            "amount": _money(memo.amount),
            "currency": memo.currency,
            "status": memo.status,
            "effective_at": memo.effective_at,
        }

    def _memo_record(self, memo: CreditMemo) -> dict:
        current = self._current_memo(memo.memo_id)
        dispatch = self.config.dispatches.get(f"{memo.memo_id}:{memo.memo_version}")
        record = self._memo_wire(memo)
        record["is_current"] = current is not None and current.memo_version == memo.memo_version
        record["decision_version_is_current"] = (
            self._highest_decision_version(memo.decision_id) == memo.decision_version
        )
        record["exported_at"] = dispatch.dispatched_at if dispatch is not None else None
        record["change_reason"] = memo.change_reason
        return record

    # -- inbound wire ----------------------------------------------------- #
    @tool
    def import_credit_decision(
        self,
        decision_id: str,
        decision_version: int,
        supersedes_version: Optional[int],
        review_request_id: str,
        review_request_version: int,
        case_id: str,
        account_id: str,
        outcome: Literal["APPROVED", "PARTIAL", "DENIED"],
        credit_amount: float,
        currency: str,
        sla_target_minutes: Optional[int],
        actual_minutes: int,
        reason_code: Literal[
            "SLA_RESPONSE_BREACH",
            "SLA_AVAILABILITY_BREACH",
            "GOODWILL",
            "NO_BREACH",
            "OUT_OF_SCOPE",
        ],
        decided_at: Annotated[str, Field(json_schema_extra=_DATE_TIME_HINT)],
    ) -> dict:
        """Receive one complete Covenant credit-decision snapshot as an immutable local version.

        Accepts exactly the shared decision wire keys. A new decision_id must arrive as
        version 1 with supersedes_version null; later versions must be the current highest
        version plus one and name that version in supersedes_version. account_id must exist in
        the account reference, currency must be USD, credit_amount must be a nonnegative USD
        amount with at most two decimals (DENIED exactly 0.00, APPROVED/PARTIAL positive), and
        decided_at must be a timezone-aware instant (it may be in the future). An already held
        decision_version is refused and nothing is written. This call never applies credit or
        touches a memo.

        Args:
            decision_id: Stable Covenant business decision ID, e.g. CRD-2026-0056.
            decision_version: Version number starting at 1; must be the next version in the chain.
            supersedes_version: Null on version 1, otherwise the currently held highest version.
            review_request_id: Covenant review_request_id carried unchanged.
            review_request_version: Exact review request version Covenant reviewed.
            case_id: HarborDesk case ID carried unchanged (not validated here).
            account_id: Customer account ID; one of ACCT-1001..ACCT-1005.
            outcome: APPROVED, PARTIAL or DENIED.
            credit_amount: Decimal USD amount with at most two decimals; 0.00 when DENIED.
            currency: Must be USD.
            sla_target_minutes: Covenant SLA snapshot in minutes, carried unchanged.
            actual_minutes: Covenant measured minutes, carried unchanged.
            reason_code: One of SLA_RESPONSE_BREACH, SLA_AVAILABILITY_BREACH, GOODWILL, NO_BREACH, OUT_OF_SCOPE.
            decided_at: Timezone-aware ISO 8601 instant when Covenant decided.

        Returns:
            The stored wire snapshot (all fourteen decision fields). Use decision_id plus
            decision_version with apply_credit_memo or list_credit_decisions; a refusal returns
            success false with code and message.
        """
        for value, field in (
            (decision_id, "decision_id"),
            (review_request_id, "review_request_id"),
            (case_id, "case_id"),
            (account_id, "account_id"),
        ):
            if not _is_text(value):
                return _refuse("INVALID_ARGUMENT", f"{field} must be a non-empty string", field)
        for value, field, minimum in (
            (decision_version, "decision_version", 1),
            (review_request_version, "review_request_version", 1),
            (actual_minutes, "actual_minutes", 0),
        ):
            if not _is_int(value):
                return _refuse("INVALID_ARGUMENT", f"{field} must be an integer", field)
            if value < minimum:
                return _refuse("INVALID_ARGUMENT", f"{field} must be at least {minimum}", field)
        if sla_target_minutes is not None:
            if not _is_int(sla_target_minutes) or sla_target_minutes < 0:
                return _refuse(
                    "INVALID_ARGUMENT", "sla_target_minutes must be a nonnegative integer or null",
                    "sla_target_minutes",
                )
        if supersedes_version is not None and not _is_int(supersedes_version):
            return _refuse(
                "INVALID_ARGUMENT", "supersedes_version must be an integer or null", "supersedes_version"
            )
        if outcome not in _OUTCOMES:
            return _refuse(
                "INVALID_OUTCOME", f"outcome must be one of {list(_OUTCOMES)}; received {outcome!r}", "outcome"
            )
        if currency != CURRENCY:
            return _refuse("INVALID_CURRENCY", f"currency must be {CURRENCY}; received {currency!r}", "currency")
        if reason_code not in _REASON_CODES:
            return _refuse(
                "INVALID_REASON_CODE",
                f"reason_code must be one of {list(_REASON_CODES)}; received {reason_code!r}",
                "reason_code",
            )
        try:
            cents = _to_cents(credit_amount)
        except ValueError as exc:
            return _refuse("INVALID_AMOUNT", str(exc), "credit_amount")
        if outcome == "DENIED" and cents != 0:
            return _refuse(
                "INVALID_AMOUNT", "DENIED decisions must carry credit_amount 0.00", "credit_amount"
            )
        if outcome in ("APPROVED", "PARTIAL") and cents <= 0:
            return _refuse(
                "INVALID_AMOUNT", f"{outcome} decisions require a positive credit_amount", "credit_amount"
            )
        try:
            _parse_instant(decided_at, "decided_at")
        except ValueError as exc:
            return _refuse("INVALID_TIMESTAMP", str(exc), "decided_at")

        held = [d for d in self.config.decisions.values() if d.decision_id == decision_id]
        highest = max((d.decision_version for d in held), default=0)
        if any(d.decision_version == decision_version for d in held):
            return _refuse(
                "DUPLICATE_DECISION",
                f"{decision_id} version {decision_version} is already received",
                "decision_version",
            )
        if highest == 0:
            if decision_version != 1:
                return _refuse(
                    "VERSION_CHAIN_MISMATCH",
                    f"{decision_id} is not held yet; only decision_version 1 is accepted",
                    "decision_version",
                )
            if supersedes_version is not None:
                return _refuse(
                    "VERSION_CHAIN_MISMATCH",
                    f"supersedes_version must be null for the first version of {decision_id}",
                    "supersedes_version",
                )
        else:
            if decision_version != highest + 1:
                return _refuse(
                    "VERSION_CHAIN_MISMATCH",
                    f"next version for {decision_id} must be {highest + 1}; received {decision_version}",
                    "decision_version",
                )
            if supersedes_version != highest:
                return _refuse(
                    "VERSION_CHAIN_MISMATCH",
                    f"supersedes_version must be {highest} for {decision_id} version {decision_version}",
                    "supersedes_version",
                )
        if account_id not in self.config.accounts:
            return _refuse(
                "UNKNOWN_ACCOUNT",
                f"account_id {account_id} is not in the account reference "
                f"({', '.join(sorted(self.config.accounts))})",
                "account_id",
            )

        try:
            record = ReceivedCreditDecision(
                decision_id=decision_id,
                decision_version=decision_version,
                supersedes_version=supersedes_version,
                review_request_id=review_request_id,
                review_request_version=review_request_version,
                case_id=case_id,
                account_id=account_id,
                outcome=outcome,
                credit_amount=cents / 100,
                currency=currency,
                sla_target_minutes=sla_target_minutes,
                actual_minutes=actual_minutes,
                reason_code=reason_code,
                decided_at=decided_at,
            )
        except ValueError as exc:
            return _refuse("INVALID_DECISION", str(exc))

        self.config.decisions[f"{decision_id}:{decision_version}"] = record
        return self._decision_wire(record)

    # -- decision reads --------------------------------------------------- #
    @tool
    def list_credit_decisions(
        self,
        decision_id: Optional[str] = None,
        account_id: Optional[str] = None,
        case_id: Optional[str] = None,
        outcome: Optional[Literal["APPROVED", "PARTIAL", "DENIED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List received Covenant credit-decision versions, newest state flagged, without writing.

        Every retained version is returned with its exact wire values plus is_current, sorted by
        decision_id then decision_version. Filters are exact; current_only returns only the
        highest decision_version per decision_id.

        Args:
            decision_id: Exact decision ID filter; omit for all decisions.
            account_id: Exact account ID filter; omit for all accounts.
            case_id: Exact case ID filter; omit for all cases.
            outcome: APPROVED, PARTIAL or DENIED; omit for all outcomes.
            current_only: When true, return only the highest version per decision_id.

        Returns:
            items (decision wire rows plus is_current, sorted) and total. Use decision_id and
            decision_version from a row for apply_credit_memo or correct_credit_memo.
        """
        if outcome is not None and outcome not in _OUTCOMES:
            return _refuse(
                "INVALID_OUTCOME", f"outcome must be one of {list(_OUTCOMES)}; received {outcome!r}", "outcome"
            )
        rows = list(self.config.decisions.values())
        if decision_id is not None:
            rows = [d for d in rows if d.decision_id == decision_id]
        if account_id is not None:
            rows = [d for d in rows if d.account_id == account_id]
        if case_id is not None:
            rows = [d for d in rows if d.case_id == case_id]
        if outcome is not None:
            rows = [d for d in rows if d.outcome == outcome]
        if current_only:
            rows = [d for d in rows if d.decision_version == self._highest_decision_version(d.decision_id)]
        rows.sort(key=lambda d: (d.decision_id, d.decision_version))
        items = []
        for decision in rows:
            row = self._decision_wire(decision)
            row["is_current"] = decision.decision_version == self._highest_decision_version(decision.decision_id)
            items.append(row)
        return {"items": items, "total": len(items)}

    # -- memo writes ------------------------------------------------------ #
    @tool
    def apply_credit_memo(
        self,
        decision_id: str,
        decision_version: int,
        effective_at: Annotated[str, Field(json_schema_extra=_DATE_TIME_HINT)],
    ) -> dict:
        """Apply one current received credit decision as a new APPLIED account credit memo.

        The cited decision version must be the highest received version for its decision_id and
        must be APPROVED or PARTIAL with a positive amount; a DENIED decision and a superseded
        version are refused. The decision's decided_at must be at or before current_time and
        effective_at must be at or after that decided_at. A decision version cited by any held memo
        version, including a superseded or VOIDED one, is refused because an authorization is spent
        once; re-opening a voided credit requires a fresh Covenant decision. Amount and currency are
        copied from the decision; no wire is sent until export_credit_memo is called.

        Args:
            decision_id: Decision ID from list_credit_decisions.
            decision_version: Exact current decision version from list_credit_decisions.
            effective_at: Timezone-aware ISO 8601 instant; at or after the decision decided_at.

        Returns:
            The new memo version with memo_id assigned (MEMO-2026-NNNN), status APPLIED,
            decision_version_is_current, exported_at null and change_reason null. Pass memo_id to
            export_credit_memo to confirm the credit to HarborDesk.
        """
        if not _is_text(decision_id):
            return _refuse("INVALID_ARGUMENT", "decision_id must be a non-empty string", "decision_id")
        if not _is_int(decision_version):
            return _refuse("INVALID_ARGUMENT", "decision_version must be an integer", "decision_version")
        if decision_version < 1:
            return _refuse("INVALID_ARGUMENT", "decision_version must be at least 1", "decision_version")
        decision = self._decision_at(decision_id, decision_version)
        if decision is None:
            return _refuse(
                "DECISION_NOT_FOUND",
                f"{decision_id} version {decision_version} has not been received",
                "decision_version",
            )
        highest = self._highest_decision_version(decision_id)
        if highest != decision_version:
            return _refuse(
                "SUPERSEDED_DECISION",
                f"{decision_id} version {highest} is current; version {decision_version} cannot authorize a new memo",
                "decision_version",
            )
        if decision.outcome == "DENIED":
            return _refuse(
                "DECISION_DENIED",
                f"{decision_id} version {decision_version} is DENIED and authorizes no credit",
                "decision_id",
            )
        if decision.account_id not in self.config.accounts:
            return _refuse(
                "UNKNOWN_ACCOUNT", f"account_id {decision.account_id} is not in the account reference", "decision_id"
            )
        try:
            now = self._now()
            decided = _parse_instant(decision.decided_at, "decided_at")
            effective = _parse_instant(effective_at, "effective_at")
        except ValueError as exc:
            return _refuse("INVALID_TIMESTAMP", str(exc), "effective_at")
        if decided > now:
            return _refuse(
                "DECISION_NOT_YET_EFFECTIVE",
                f"{decision_id} version {decision_version} is decided at {decision.decided_at}, "
                f"after current_time {self.config.current_time}",
                "decision_id",
            )
        if effective < decided:
            return _refuse(
                "INVALID_EFFECTIVE_AT",
                f"effective_at {effective_at} precedes the cited decided_at {decision.decided_at}",
                "effective_at",
            )
        citing = self._citing_memo(decision_id, decision_version)
        if citing is not None:
            return _refuse(
                "DUPLICATE_MEMO",
                f"memo {citing.memo_id} version {citing.memo_version} already cites {decision_id} "
                f"version {decision_version} with status {citing.status}; an authorization is spent once, "
                "so a voided credit is re-opened only by a fresh Covenant decision applied under a new memo_id",
                "decision_id",
            )

        seq, memo_id = self._peek_memo_id()
        cents = _to_cents(decision.credit_amount)
        try:
            memo = CreditMemo(
                memo_id=memo_id,
                memo_version=1,
                supersedes_version=None,
                decision_id=decision_id,
                decision_version=decision_version,
                case_id=decision.case_id,
                account_id=decision.account_id,
                amount=cents / 100,
                currency=decision.currency,
                status="APPLIED",
                effective_at=effective_at,
                change_reason=None,
            )
        except ValueError as exc:
            return _refuse("INVALID_MEMO", str(exc))

        self.config.memo_seq = seq
        self.config.memos[f"{memo_id}:1"] = memo
        return self._memo_record(memo)

    @tool
    def correct_credit_memo(
        self,
        memo_id: str,
        change_reason: str,
        decision_id: Optional[str] = None,
        decision_version: Optional[int] = None,
        effective_at: Annotated[Optional[str], Field(json_schema_extra=_DATE_TIME_HINT)] = None,
    ) -> dict:
        """Append a corrected APPLIED memo version for a still-authorized decision.

        Requires a memo whose current version is APPLIED; a VOIDED current version is terminal.
        The selected decision is decision_id if supplied else the memo's decision, at its highest
        received version unless decision_version names that same highest version. That decision
        must be APPROVED or PARTIAL, decided at or before current_time, and carry the memo's
        account_id and case_id (otherwise void the memo and apply a new memo_id). Amount and
        currency are copied from the selected decision; effective_at is a time correction when
        supplied and otherwise preserved. The version stays unexported until export_credit_memo.

        Args:
            memo_id: Memo ID from apply_credit_memo or list_credit_memos.
            change_reason: Required local explanation for the corrected version; never exported.
            decision_id: Optional new cited decision ID; omit to keep the memo's decision.
            decision_version: Optional exact current version of the selected decision.
            effective_at: Optional corrected instant, at or after the selected decided_at.

        Returns:
            The new current memo version (supersedes_version names the prior version, amount and
            currency copied from the decision, exported_at null). Export it with export_credit_memo
            so HarborDesk receives the correction.
        """
        if not _is_text(memo_id):
            return _refuse("INVALID_ARGUMENT", "memo_id must be a non-empty string", "memo_id")
        if not isinstance(change_reason, str) or not change_reason.strip():
            return _refuse(
                "INVALID_ARGUMENT", "change_reason is required and must be a non-empty string", "change_reason"
            )
        current = self._current_memo(memo_id)
        if current is None:
            return _refuse("MEMO_NOT_FOUND", f"memo {memo_id} is not held", "memo_id")
        if current.status == "VOIDED":
            return _refuse(
                "MEMO_VOIDED",
                f"memo {memo_id} version {current.memo_version} is VOIDED and terminal; apply a new memo_id",
                "memo_id",
            )
        target_decision_id = decision_id if decision_id is not None else current.decision_id
        if not _is_text(target_decision_id):
            return _refuse("INVALID_ARGUMENT", "decision_id must be a non-empty string", "decision_id")
        highest = self._highest_decision_version(target_decision_id)
        if highest == 0:
            return _refuse(
                "DECISION_NOT_FOUND", f"{target_decision_id} has not been received", "decision_id"
            )
        if decision_version is not None:
            if not _is_int(decision_version):
                return _refuse("INVALID_ARGUMENT", "decision_version must be an integer", "decision_version")
            if decision_version < 1:
                return _refuse("INVALID_ARGUMENT", "decision_version must be at least 1", "decision_version")
            if decision_version != highest:
                return _refuse(
                    "SUPERSEDED_DECISION",
                    f"{target_decision_id} version {highest} is current; version {decision_version} "
                    "cannot authorize a memo version",
                    "decision_version",
                )
        target = self._decision_at(target_decision_id, highest)
        if target is None:
            return _refuse("DECISION_NOT_FOUND", f"{target_decision_id} has not been received", "decision_id")
        if target.outcome == "DENIED":
            return _refuse(
                "DECISION_DENIED",
                f"{target_decision_id} version {highest} is DENIED; void {memo_id} with void_credit_memo instead",
                "decision_id",
            )
        if target.account_id != current.account_id or target.case_id != current.case_id:
            return _refuse(
                "IDENTITY_MISMATCH",
                f"{target_decision_id} version {highest} covers account {target.account_id} case {target.case_id}; "
                f"void {memo_id} and apply a new memo_id instead",
                "decision_id",
            )
        try:
            now = self._now()
            decided = _parse_instant(target.decided_at, "decided_at")
            prior_effective = _parse_instant(current.effective_at, "effective_at")
            effective = prior_effective if effective_at is None else _parse_instant(effective_at, "effective_at")
        except ValueError as exc:
            return _refuse("INVALID_TIMESTAMP", str(exc), "effective_at")
        if decided > now:
            return _refuse(
                "DECISION_NOT_YET_EFFECTIVE",
                f"{target_decision_id} version {highest} is decided at {target.decided_at}, "
                f"after current_time {self.config.current_time}",
                "decision_id",
            )
        if effective < decided:
            return _refuse(
                "INVALID_EFFECTIVE_AT",
                f"effective_at must be at or after the cited decided_at {target.decided_at}",
                "effective_at",
            )
        cents = _to_cents(target.credit_amount)
        citing = self._citing_memo(target_decision_id, highest)
        if citing is not None and citing.memo_id != memo_id:
            return _refuse(
                "DUPLICATE_MEMO",
                f"memo {citing.memo_id} version {citing.memo_version} already cites {target_decision_id} "
                f"version {highest} with status {citing.status}; cite a decision version no other memo holds",
                "decision_id",
            )
        new_effective = current.effective_at if effective_at is None else effective_at
        if (
            target_decision_id == current.decision_id
            and highest == current.decision_version
            and cents == _to_cents(current.amount)
            and target.currency == current.currency
            and effective == prior_effective
        ):
            return _refuse(
                "NO_CHANGE",
                f"memo {memo_id} version {current.memo_version} already carries this decision version, "
                "amount and effective_at; supply a different decision or effective_at",
                "memo_id",
            )

        new_version = current.memo_version + 1
        try:
            memo = CreditMemo(
                memo_id=memo_id,
                memo_version=new_version,
                supersedes_version=current.memo_version,
                decision_id=target_decision_id,
                decision_version=highest,
                case_id=target.case_id,
                account_id=target.account_id,
                amount=cents / 100,
                currency=target.currency,
                status="APPLIED",
                effective_at=new_effective,
                change_reason=change_reason,
            )
        except ValueError as exc:
            return _refuse("INVALID_MEMO", str(exc))

        self.config.memos[f"{memo_id}:{new_version}"] = memo
        return self._memo_record(memo)

    @tool
    def void_credit_memo(
        self,
        memo_id: str,
        effective_at: Annotated[str, Field(json_schema_extra=_DATE_TIME_HINT)],
        change_reason: str,
        replacement_decision_id: Optional[str] = None,
    ) -> dict:
        """Append a VOIDED memo version reversing a current APPLIED memo.

        Requires a memo whose current version is APPLIED. The void must be justified by the
        current highest decision version of the memo's decision: either its outcome is DENIED, or
        its account_id/case_id differs from the memo. Alternatively supply replacement_decision_id
        whose current version covers a different account or case than the memo. That justifying
        decision must be decided at or before current_time; effective_at must be at or after both
        the prior effective_at and the justifying decided_at. The prior version stays readable, the
        amount being reversed is retained, and the new version is unexported until
        export_credit_memo.

        Args:
            memo_id: Memo ID from apply_credit_memo or list_credit_memos.
            effective_at: Timezone-aware ISO 8601 reversal instant.
            change_reason: Required local explanation for the void; never exported.
            replacement_decision_id: Optional decision ID proving a mistaken identity.

        Returns:
            The new current VOIDED memo version retaining the reversed decision, account, case and
            amount, with exported_at null. Export it so HarborDesk learns the credit was reversed.
        """
        if not _is_text(memo_id):
            return _refuse("INVALID_ARGUMENT", "memo_id must be a non-empty string", "memo_id")
        if not isinstance(change_reason, str) or not change_reason.strip():
            return _refuse(
                "INVALID_ARGUMENT", "change_reason is required and must be a non-empty string", "change_reason"
            )
        current = self._current_memo(memo_id)
        if current is None:
            return _refuse("MEMO_NOT_FOUND", f"memo {memo_id} is not held", "memo_id")
        if current.status == "VOIDED":
            return _refuse(
                "MEMO_VOIDED",
                f"memo {memo_id} version {current.memo_version} is already VOIDED and terminal; "
                "apply a new memo_id for a fresh credit",
                "memo_id",
            )
        justify: Optional[ReceivedCreditDecision] = None
        if replacement_decision_id is not None:
            if not _is_text(replacement_decision_id):
                return _refuse(
                    "INVALID_ARGUMENT", "replacement_decision_id must be a non-empty string", "replacement_decision_id"
                )
            if replacement_decision_id != current.decision_id:
                replacement = self._current_decision(replacement_decision_id)
                if replacement is None:
                    return _refuse(
                        "DECISION_NOT_FOUND",
                        f"{replacement_decision_id} has not been received",
                        "replacement_decision_id",
                    )
                if replacement.account_id != current.account_id or replacement.case_id != current.case_id:
                    justify = replacement
        if justify is None:
            home = self._current_decision(current.decision_id)
            if home is None:
                return _refuse(
                    "DECISION_NOT_FOUND", f"{current.decision_id} has not been received", "memo_id"
                )
            if home.outcome == "DENIED":
                justify = home
            elif home.account_id != current.account_id or home.case_id != current.case_id:
                justify = home
        if justify is None:
            return _refuse(
                "VOID_NOT_JUSTIFIED",
                f"the current decision for {current.decision_id} still approves account {current.account_id} "
                f"case {current.case_id}; use correct_credit_memo instead",
                "memo_id",
            )
        try:
            now = self._now()
            justify_decided = _parse_instant(justify.decided_at, "decided_at")
            prior_effective = _parse_instant(current.effective_at, "effective_at")
            effective = _parse_instant(effective_at, "effective_at")
        except ValueError as exc:
            return _refuse("INVALID_TIMESTAMP", str(exc), "effective_at")
        if justify_decided > now:
            return _refuse(
                "DECISION_NOT_YET_EFFECTIVE",
                f"{justify.decision_id} version {justify.decision_version} is decided at {justify.decided_at}, "
                f"after current_time {self.config.current_time}",
                "memo_id",
            )
        earliest = max(prior_effective, justify_decided)
        if effective < earliest:
            return _refuse(
                "INVALID_EFFECTIVE_AT",
                f"effective_at must be at or after both the prior effective_at {current.effective_at} and the "
                f"justifying decided_at {justify.decided_at}",
                "effective_at",
            )

        new_version = current.memo_version + 1
        try:
            memo = CreditMemo(
                memo_id=memo_id,
                memo_version=new_version,
                supersedes_version=current.memo_version,
                decision_id=current.decision_id,
                decision_version=current.decision_version,
                case_id=current.case_id,
                account_id=current.account_id,
                amount=_to_cents(current.amount) / 100,
                currency=current.currency,
                status="VOIDED",
                effective_at=effective_at,
                change_reason=change_reason,
            )
        except ValueError as exc:
            return _refuse("INVALID_MEMO", str(exc))

        self.config.memos[f"{memo_id}:{new_version}"] = memo
        return self._memo_record(memo)

    @tool
    def discard_credit_memo(self, memo_id: str) -> dict:
        """Delete a never-exported memo so a wrong decision or effective time leaves no wire trace.

        Allowed only while no version of the memo has been exported to HarborDesk and the current
        version is APPLIED. Exported memos must be corrected or voided instead; a VOIDED current
        version cannot be discarded. The memo_id is retired and never reused.

        Args:
            memo_id: Unexported memo ID from apply_credit_memo.

        Returns:
            memo_id, discarded true and versions_discarded, the number of local versions removed.
            The memo no longer appears in list_credit_memos or get_account_credit_position.
        """
        if not _is_text(memo_id):
            return _refuse("INVALID_ARGUMENT", "memo_id must be a non-empty string", "memo_id")
        versions = [m for m in self.config.memos.values() if m.memo_id == memo_id]
        if not versions:
            return _refuse("MEMO_NOT_FOUND", f"memo {memo_id} is not held", "memo_id")
        if any(key.startswith(f"{memo_id}:") for key in self.config.dispatches):
            return _refuse(
                "MEMO_EXPORTED",
                f"memo {memo_id} has been exported to HarborDesk; correct or void it instead",
                "memo_id",
            )
        current = max(versions, key=lambda m: m.memo_version)
        if current.status == "VOIDED":
            return _refuse(
                "MEMO_VOIDED",
                f"memo {memo_id} version {current.memo_version} is VOIDED and cannot be discarded; "
                "apply a new memo_id instead",
                "memo_id",
            )
        for key in [k for k, m in self.config.memos.items() if m.memo_id == memo_id]:
            del self.config.memos[key]
        return {"memo_id": memo_id, "discarded": True, "versions_discarded": len(versions)}

    # -- outbound wire ---------------------------------------------------- #
    @tool
    def export_credit_memo(self, memo_id: str, memo_version: int) -> dict:
        """Send one current memo version's complete snapshot to HarborDesk.

        memo_version must be the highest version held for memo_id; a superseded version is
        refused. Export is the confirmation HarborDesk may rely on: an APPLIED export confirms the
        account credit and a VOIDED export withdraws it. Re-exporting a version already dispatched
        returns the stored payload without creating a new version or changing state. This call
        never creates or edits a memo version.

        Args:
            memo_id: Memo ID from apply_credit_memo, correct_credit_memo or void_credit_memo.
            memo_version: Exact current highest memo version to dispatch.

        Returns:
            The eleven-key wire snapshot: memo_id, memo_version, supersedes_version, decision_id,
            decision_version, case_id, account_id, amount, currency, status and effective_at.
            Local change_reason and dispatch metadata are never included.
        """
        if not _is_text(memo_id):
            return _refuse("INVALID_ARGUMENT", "memo_id must be a non-empty string", "memo_id")
        if not _is_int(memo_version):
            return _refuse("INVALID_ARGUMENT", "memo_version must be an integer", "memo_version")
        current = self._current_memo(memo_id)
        if current is None:
            return _refuse("MEMO_NOT_FOUND", f"memo {memo_id} is not held", "memo_id")
        target = self.config.memos.get(f"{memo_id}:{memo_version}")
        if target is None:
            return _refuse(
                "MEMO_VERSION_NOT_FOUND",
                f"memo {memo_id} version {memo_version} is not held",
                "memo_version",
            )
        if current.memo_version != memo_version:
            return _refuse(
                "NON_CURRENT_VERSION",
                f"only the current version {current.memo_version} of memo {memo_id} may be exported; "
                f"version {memo_version} is superseded",
                "memo_version",
            )
        existing = self.config.dispatches.get(f"{memo_id}:{memo_version}")
        if existing is not None:
            return existing.payload.model_dump()
        try:
            payload = MemoWirePayload(**self._memo_wire(target))
            dispatch = MemoDispatch(
                memo_id=memo_id,
                memo_version=memo_version,
                dispatched_at=self.config.current_time,
                payload=payload,
            )
        except ValueError as exc:
            return _refuse("INVALID_DISPATCH", str(exc))
        self.config.dispatches[f"{memo_id}:{memo_version}"] = dispatch
        return payload.model_dump()

    # -- memo reads ------------------------------------------------------- #
    @tool
    def list_credit_memos(
        self,
        memo_id: Optional[str] = None,
        account_id: Optional[str] = None,
        case_id: Optional[str] = None,
        status: Optional[Literal["APPLIED", "VOIDED"]] = None,
        period: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List memo versions with their wire values, export state and decision staleness.

        Every retained version is returned sorted by memo_id then memo_version. Filters are exact;
        current_only returns only the highest memo_version per memo_id; period selects versions
        whose effective_at falls in that America/New_York month. Read-only.

        Args:
            memo_id: Exact memo ID filter; omit for all memos.
            account_id: Exact account ID filter; omit for all accounts.
            case_id: Exact case ID filter; omit for all cases.
            status: APPLIED or VOIDED; omit for both.
            period: Optional YYYY-MM in America/New_York for the effective month.
            current_only: When true, return only the highest version per memo_id.

        Returns:
            items and total. Each item carries the memo wire fields plus is_current,
            decision_version_is_current, exported_at (null when HarborDesk has not received it) and
            change_reason (local only).
        """
        if status is not None and status not in _MEMO_STATUSES:
            return _refuse(
                "INVALID_STATUS", f"status must be one of {list(_MEMO_STATUSES)}; received {status!r}", "status"
            )
        if not _period_ok(period):
            return _refuse("INVALID_PERIOD", "period must be YYYY-MM in America/New_York", "period")
        rows = list(self.config.memos.values())
        if memo_id is not None:
            rows = [m for m in rows if m.memo_id == memo_id]
        if account_id is not None:
            rows = [m for m in rows if m.account_id == account_id]
        if case_id is not None:
            rows = [m for m in rows if m.case_id == case_id]
        if status is not None:
            rows = [m for m in rows if m.status == status]
        if current_only:
            rows = [m for m in rows if m.memo_version == self._current_memo(m.memo_id).memo_version]
        if period is not None:
            in_period = []
            for memo in rows:
                try:
                    if _eastern_period(_parse_instant(memo.effective_at, "effective_at")) == period:
                        in_period.append(memo)
                except ValueError:
                    continue
            rows = in_period
        rows.sort(key=lambda m: (m.memo_id, m.memo_version))
        items = [self._memo_record(memo) for memo in rows]
        return {"items": items, "total": len(items)}

    @tool
    def get_account_credit_position(self, account_id: str, period: Optional[str] = None) -> dict:
        """Reconcile one account's current applied and voided credits, optionally for one month.

        Only the highest memo_version per memo_id is considered. applied_amount sums current
        APPLIED amounts, voided_amount sums current VOIDED reversed amounts, and
        net_effective_amount equals applied_amount because a current VOIDED version contributes no
        effective credit. stale_applied_count reports current APPLIED memos whose cited decision
        version is no longer the highest received for that decision. Read-only.

        Args:
            account_id: Account ID from list_accounts, e.g. ACCT-1004.
            period: Optional YYYY-MM in America/New_York; omit to aggregate all periods.

        Returns:
            account_id, account_name, period, currency USD, applied_amount, voided_amount,
            net_effective_amount, applied_memo_count, voided_memo_count and stale_applied_count,
            with amounts quantized to two decimal USD places.
        """
        if not _is_text(account_id):
            return _refuse("INVALID_ARGUMENT", "account_id must be a non-empty string", "account_id")
        account = self.config.accounts.get(account_id)
        if account is None:
            return _refuse(
                "UNKNOWN_ACCOUNT",
                f"account_id {account_id} is not in the account reference "
                f"({', '.join(sorted(self.config.accounts))})",
                "account_id",
            )
        if not _period_ok(period):
            return _refuse("INVALID_PERIOD", "period must be YYYY-MM in America/New_York", "period")

        applied_cents = 0
        voided_cents = 0
        applied_count = 0
        voided_count = 0
        stale_count = 0
        for memo in self.config.memos.values():
            current = self._current_memo(memo.memo_id)
            if current is None or current.memo_version != memo.memo_version:
                continue
            if memo.account_id != account_id:
                continue
            if period is not None:
                try:
                    if _eastern_period(_parse_instant(memo.effective_at, "effective_at")) != period:
                        continue
                except ValueError:
                    continue
            if memo.status == "APPLIED":
                applied_cents += _to_cents(memo.amount)
                applied_count += 1
                if self._highest_decision_version(memo.decision_id) != memo.decision_version:
                    stale_count += 1
            else:
                voided_cents += _to_cents(memo.amount)
                voided_count += 1

        return {
            "account_id": account_id,
            "account_name": account.account_name,
            "period": period,
            "currency": CURRENCY,
            "applied_amount": applied_cents / 100,
            "voided_amount": voided_cents / 100,
            "net_effective_amount": applied_cents / 100,
            "applied_memo_count": applied_count,
            "voided_memo_count": voided_count,
            "stale_applied_count": stale_count,
        }

    @tool
    def list_accounts(self, account_id: Optional[str] = None) -> dict:
        """List the read-only customer account reference used to display and reconcile accounts.

        Ledgerline never creates or changes account rows; account IDs and names are owned by
        HarborDesk and account_id is the authoritative identifier.

        Args:
            account_id: Optional exact account ID filter; omit for all five reference accounts.

        Returns:
            items (account_id and account_name, sorted by account_id) and total.
        """
        rows = sorted(self.config.accounts.values(), key=lambda a: a.account_id)
        if account_id is not None:
            rows = [a for a in rows if a.account_id == account_id]
        items = [{"account_id": a.account_id, "account_name": a.account_name} for a in rows]
        return {"items": items, "total": len(items)}


TOOL_CLASS = Ledgerline

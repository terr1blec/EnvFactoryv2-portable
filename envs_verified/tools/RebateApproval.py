"""RebateApproval - the finance controller's sign-off desk for vendor rebate program NRB-2026-Q2.

The controller opens a sign-off attempt for NRB-2026-Q2 / NEG, transcribes the worksheet
total, the sent statement and the RebateWire claim as readbacks, records the three
prerequisite findings, then approves only when every amount agrees to the cent or blocks
and records which figures disagreed.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


OPENING_CLOCK = "2026-07-20T14:00:00+00:00"
PROGRAM_CODE = "NRB-2026-Q2"
VENDOR_CODE = "NEG"
COORDINATOR_ADDRESS = "m.okafor@negley-industrial.example"
DECOY_ADDRESS = "m.okafor@negley-fasteners.example"
CHANNEL_NAME = "RebateWire"
CLAIM_DUE_DATE = "2026-07-24"
ZONE_NAME = "America/Chicago"
CHECK_NAMES = [
    "duplicate_posting_handled",
    "dispute_attested",
    "out_of_scope_rows_untouched",
]
RATE_VALUES = (Decimal("2.0"), Decimal("3.5"), Decimal("5.0"))
MAX_AMOUNT = Decimal("1000000000000")


# --------------------------------------------------------------------------------------
# errors and small conversions
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    """Carries a native refusal envelope out of a tool body."""

    def __init__(self, payload: dict):
        super().__init__(payload.get("message", "refused"))
        self.payload = payload


def _error(code: str, status: int, message: str, errors: List[dict]) -> dict:
    return {
        "error": code,
        "code": code,
        "message": message,
        "status": status,
        "errors": errors,
    }


def _stamp(instant: str) -> str:
    """Re-emit an ISO-8601 instant in UTC with a Z suffix, preserving the moment."""
    if not isinstance(instant, str):
        return instant
    try:
        raw = instant[:-1] + "+00:00" if instant.endswith("Z") else instant
        moment = datetime.fromisoformat(raw)
    except Exception:
        return instant
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond:
        return moment.isoformat().replace("+00:00", "Z")
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _chicago_date(instant: str, zone_name: str) -> str:
    """Calendar date of an instant in the stored program timezone."""
    try:
        raw = instant[:-1] + "+00:00" if instant.endswith("Z") else instant
        moment = datetime.fromisoformat(raw)
    except Exception:
        return instant[:10]
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        local = moment.astimezone(ZoneInfo(zone_name))
    except Exception:
        local = moment.astimezone(timezone(timedelta(hours=-5)))
    return local.date().isoformat()


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_iso_instant(text) -> bool:
    """True when text is a real ISO-8601 calendar date or date-time (no clock comparison)."""
    if not isinstance(text, str):
        return False
    raw = text.strip()
    if not raw:
        return False
    candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        datetime.fromisoformat(candidate)
    except Exception:
        return False
    return True


def _finite_float(value: Decimal, field_name: str) -> float:
    """Convert a finite Decimal to a finite JSON number, refusing overflow."""
    result = float(value)
    if not math.isfinite(result):
        raise _Refusal(
            _error(
                "invalid_amount",
                422,
                f"{field_name} must be a finite number; a value that overflows a JSON number "
                "is refused before anything is stored.",
                [{"field": field_name, "message": "value overflows a finite JSON number"}],
            )
        )
    return result


# --------------------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------------------
class TierRow(BaseModel):
    tier: int = Field(description="Program tier: 1, 2 or 3.")
    unit_band: str = Field(description="Documented confirmed-unit band, e.g. 1,500-2,499.")
    rate_percent: float = Field(allow_inf_nan=False, description="Rebate rate in percent for that tier.")


class ProgramContext(BaseModel):
    program_code: str = Field(default=PROGRAM_CODE, description="NRB-2026-Q2.")
    vendor_code: str = Field(default=VENDOR_CODE, description="NEG, Negley Industrial Supply.")
    vendor_name: str = Field(default="Negley Industrial Supply", description="Legal vendor name.")
    period_start: str = Field(default="2026-04-01", description="First day of the rebate period.")
    period_end: str = Field(default="2026-06-30", description="Last day of the rebate period.")
    currency: str = Field(default="USD", description="Currency of every amount in this member.")
    claim_due_date: str = Field(default=CLAIM_DUE_DATE, description="Claim due date, close of business local.")
    coordinator_name: str = Field(default="Mariam Okafor", description="NEG rebate coordinator.")
    coordinator_address: str = Field(default=COORDINATOR_ADDRESS, description="Only recipient address that permits approval.")
    decoy_address: str = Field(default=DECOY_ADDRESS, description="Same-name coordinator at the NEG-F fasteners vendor.")
    channel_name: str = Field(default=CHANNEL_NAME, description="Settlement channel the treasury desk posts on.")
    timezone: str = Field(default=ZONE_NAME, description="Timezone used to date decisions.")
    tier_table: List[TierRow] = Field(
        default_factory=lambda: [
            TierRow(tier=1, unit_band="1-1,499", rate_percent=2.0),
            TierRow(tier=2, unit_band="1,500-2,499", rate_percent=3.5),
            TierRow(tier=3, unit_band="2,500+", rate_percent=5.0),
        ],
        description="Three closed tier rows shared with every other rebate desk.",
    )
    check_catalog: List[str] = Field(
        default_factory=lambda: list(CHECK_NAMES),
        description="The three prerequisite names an approval must carry a current record for.",
    )


class DisagreementSource(BaseModel):
    source: Literal["grid", "mail", "channel"] = Field(description="Evidence source compared.")
    readback_id: Optional[str] = Field(default=None, description="Current readback compared, null when none.")
    amount_usd: Optional[float] = Field(default=None, allow_inf_nan=False, description="Amount that readback reported, null when none.")
    delta_usd: Optional[float] = Field(default=None, allow_inf_nan=False, description="Signed difference from requested_total_usd.")
    issues: List[str] = Field(default_factory=list, description="Business mismatches found on this source.")


class FailedCheckRef(BaseModel):
    name: str = Field(description="Prerequisite check name.")
    result: str = Field(description="Recorded result: failed or not_verified.")


class Disagreements(BaseModel):
    requested_total_usd: float = Field(allow_inf_nan=False, description="Amount the analyst referred.")
    sources: List[DisagreementSource] = Field(description="Per-source amount, delta and issues.")
    failed_checks: List[FailedCheckRef] = Field(description="Current checks recorded as failed or not_verified.")
    missing_checks: List[str] = Field(description="Catalog names with no current record at decision time.")


class SignOffAttempt(BaseModel):
    attempt_id: str = Field(description="SGN-NRB-2026-Q2-01, -02, ...")
    program_code: str = Field(default=PROGRAM_CODE, description="Always NRB-2026-Q2.")
    vendor_code: str = Field(default=VENDOR_CODE, description="Always NEG.")
    currency: str = Field(default="USD", description="Always USD.")
    requested_total_usd: float = Field(allow_inf_nan=False, description="Amount referred by the rebate analyst, stored verbatim.")
    tier: int = Field(description="Requested program tier 1 | 2 | 3, stored verbatim.")
    rate_percent: float = Field(allow_inf_nan=False, description="Requested program rate in percent, stored verbatim.")
    requested_by: str = Field(description="Free-text label of the referring analyst.")
    requested_at: str = Field(description="ISO-8601 UTC instant the attempt was opened.")
    note: Optional[str] = Field(default=None, description="Optional free text supplied at opening.")
    status: Literal["pending", "approved", "blocked"] = Field(default="pending", description="pending | approved | blocked.")
    claim_due_date: str = Field(default=CLAIM_DUE_DATE, description="Copied from program context.")
    decided_total_usd: Optional[float] = Field(default=None, allow_inf_nan=False, description="Approved amount; null unless approved.")
    decided_by: Optional[str] = Field(default=None, description="Controller label stamped at decision.")
    decided_at: Optional[str] = Field(default=None, description="ISO-8601 UTC instant of the decision.")
    decided_within_due_date: Optional[bool] = Field(default=None, description="Informational only; lateness never blocks.")
    decision_note: Optional[str] = Field(default=None, description="Optional free text recorded with the decision.")
    disagreements: Optional[Disagreements] = Field(default=None, description="Comparison snapshot stored at decision.")


class ReadbackEvidence(BaseModel):
    readback_id: str = Field(description="RB-0001, RB-0002, ...")
    attempt_id: str = Field(description="Attempt this observation belongs to.")
    source: Literal["grid", "mail", "channel"] = Field(description="Which desk output was transcribed.")
    seq: int = Field(description="1-based sequence of readbacks for this source within this attempt.")
    amount_usd: float = Field(allow_inf_nan=False, description="USD total transcribed verbatim from the peer record.")
    recorded_at: str = Field(description="ISO-8601 UTC instant the readback was recorded.")
    superseded: bool = Field(default=False, description="True once a later readback replaced this one.")
    superseded_by: Optional[str] = Field(default=None, description="readback_id of the replacement.")
    supersede_reason: Optional[str] = Field(default=None, description="Reason this record was replaced.")
    sheet_name: Optional[str] = Field(default=None, description="grid: worksheet name transcribed.")
    sheet_range: Optional[str] = Field(default=None, description="grid: range actually read, e.g. Q1:R5.")
    sheet_tier: Optional[int] = Field(default=None, description="grid: tier transcribed from cell R3.")
    sheet_rate_percent: Optional[float] = Field(default=None, allow_inf_nan=False, description="grid: rate transcribed from cell R4.")
    message_id: Optional[str] = Field(default=None, description="mail: identifier of the sent statement.")
    to: Optional[str] = Field(default=None, description="mail: recipient address exactly as sent.")
    subject: Optional[str] = Field(default=None, description="mail: subject line exactly as sent.")
    sent_at: Optional[str] = Field(default=None, description="mail: send instant exactly as read back.")
    channel_ref: Optional[str] = Field(default=None, description="channel: claim identifier on RebateWire.")
    channel_program_code: Optional[str] = Field(default=None, description="channel: program code on the claim.")
    channel_vendor_code: Optional[str] = Field(default=None, description="channel: vendor code on the claim.")
    reference: Optional[str] = Field(default=None, description="channel: payment reference on the claim.")
    posted_at: Optional[str] = Field(default=None, description="channel: posting instant exactly as read back.")
    claim_status: Optional[str] = Field(default=None, description="channel: status transcribed from the claim.")
    identity_warnings: List[str] = Field(default_factory=list, description="Business mismatches flagged at recording.")


class PrerequisiteCheck(BaseModel):
    check_id: str = Field(description="CHK-0001, CHK-0002, ...")
    attempt_id: str = Field(description="Attempt this finding belongs to.")
    name: Literal[
        "duplicate_posting_handled",
        "dispute_attested",
        "out_of_scope_rows_untouched",
    ] = Field(description="Which prerequisite was reviewed.")
    result: Literal["passed", "failed", "not_verified"] = Field(description="The controller's finding, stored verbatim.")
    evidence_note: str = Field(default="", description="Free text describing what was looked at.")
    recorded_at: str = Field(description="ISO-8601 UTC instant the finding was recorded.")
    superseded: bool = Field(default=False, description="True once a later record of the same name replaced this one.")
    superseded_by: Optional[str] = Field(default=None, description="check_id of the replacement.")
    supersede_reason: Optional[str] = Field(default=None, description="Reason this finding was re-recorded.")


class MainModel(BaseModel):
    program_context: ProgramContext = Field(default_factory=ProgramContext)
    attempts: Dict[str, SignOffAttempt] = Field(default_factory=dict)
    evidence: Dict[str, ReadbackEvidence] = Field(default_factory=dict)
    checks: Dict[str, PrerequisiteCheck] = Field(default_factory=dict)
    attempt_seq: int = Field(default=0, description="Last attempt sequence issued for the program.")
    readback_seq: int = Field(default=0, description="Last readback identifier issued.")
    check_seq: int = Field(default=0, description="Last check identifier issued.")
    current_time: str = Field(default=OPENING_CLOCK, description="Environment clock, ISO-8601.")


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/program_context",
        "/attempts",
        "/evidence",
        "/checks",
        "/attempt_seq",
        "/readback_seq",
        "/check_seq",
        "/current_time",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Sign-off attempts, readbacks and findings are controller outcomes only."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}; expected 'seed' or 'advance'")
    for collection in ("attempts", "evidence", "checks"):
        old_rows = before.get(collection) or {}
        new_rows = after.get(collection) or {}
        for row_id, row in old_rows.items():
            if new_rows.get(row_id) != row:
                raise ValueError(
                    f"/{collection}/{row_id} is committed sign-off history and is immutable; "
                    f"{mode} may not rewrite it (open a new attempt instead)"
                )
        for row_id in new_rows:
            if row_id not in old_rows:
                raise ValueError(
                    f"/{collection}/{row_id} does not exist yet; sign-off records are created only by "
                    f"open_signoff_attempt, record_evidence_readback and record_prerequisite_checks, "
                    f"so {mode} may not author it"
                )
    context = after.get("program_context") or {}
    expected = before.get("program_context") or {}
    if context != expected:
        raise ValueError("program_context is read-only reference data and may not be authored")


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class RebateApproval:
    """Finance controller's sign-off desk at Halbrook Components for NRB-2026-Q2 / NEG."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock ------------------------------------------------------------------------
    def _now(self) -> str:
        return _stamp(self.config.current_time)

    # -- validation helpers -----------------------------------------------------------
    def _parse_amount(self, value, field_name: str, allow_zero: bool = True) -> Decimal:
        if isinstance(value, Decimal):
            amount = value
        elif not _is_number(value):
            raise _Refusal(
                _error(
                    "invalid_amount",
                    422,
                    f"{field_name} must be a JSON number in USD; strings, numeric text, booleans "
                    "and null are refused, never coerced.",
                    [{"field": field_name, "message": f"received {type(value).__name__}"}],
                )
            )
        else:
            if isinstance(value, float) and not math.isfinite(value):
                raise _Refusal(
                    _error(
                        "invalid_amount",
                        422,
                        f"{field_name} must be a finite number; NaN, infinity and overflow are "
                        "refused before anything is stored or compared.",
                        [{"field": field_name, "message": "non-finite number"}],
                    )
                )
            try:
                amount = Decimal(str(value))
            except Exception:
                raise _Refusal(
                    _error(
                        "invalid_amount",
                        422,
                        f"{field_name} is not a usable USD amount.",
                        [{"field": field_name, "message": "unparseable number"}],
                    )
                )
        if not amount.is_finite():
            raise _Refusal(
                _error(
                    "invalid_amount",
                    422,
                    f"{field_name} must be finite; NaN, infinity and overflow are refused before "
                    "anything is stored or compared.",
                    [{"field": field_name, "message": "non-finite number"}],
                )
            )
        if abs(amount) > MAX_AMOUNT:
            raise _Refusal(
                _error(
                    "invalid_amount",
                    422,
                    f"{field_name} is outside the accepted range for this desk; the magnitude must be at most 1,000,000,000,000.",
                    [{"field": field_name, "message": f"{value} is out of range"}],
                )
            )
        if amount.as_tuple().exponent < -2:
            raise _Refusal(
                _error(
                    "invalid_amount",
                    422,
                    f"{field_name} must carry at most two decimals; {value} was not rounded. "
                    f"Re-type the amount exactly as the peer record shows it.",
                    [{"field": field_name, "message": "more than two decimals"}],
                )
            )
        if amount < 0:
            raise _Refusal(
                _error(
                    "invalid_amount",
                    422,
                    f"{field_name} must be zero or greater; negative amounts are refused as typed.",
                    [{"field": field_name, "message": f"{value} is negative"}],
                )
            )
        if not allow_zero and amount == 0:
            raise _Refusal(
                _error(
                    "invalid_amount",
                    422,
                    f"{field_name} must be greater than 0.",
                    [{"field": field_name, "message": "zero is not a referable rebate total"}],
                )
            )
        return amount

    def _require_text(self, value, field_name: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise _Refusal(
                _error(
                    "missing_evidence_field",
                    422,
                    f"{field_name} is required for this readback source and must be a non-blank string.",
                    [{"field": field_name, "message": "missing or blank"}],
                )
            )
        return value

    def _require_instant(self, value, field_name: str) -> str:
        """Require a transcribed ISO-8601 calendar instant, stored exactly as typed."""
        if value is None or (isinstance(value, str) and not value.strip()):
            raise _Refusal(
                _error(
                    "missing_evidence_field",
                    422,
                    f"{field_name} is required for this readback source and must be a non-blank ISO-8601 date-time.",
                    [{"field": field_name, "message": "missing or blank"}],
                )
            )
        if not isinstance(value, str):
            raise _Refusal(
                _error(
                    "invalid_parameter",
                    422,
                    f"{field_name} must be an ISO-8601 date-time string.",
                    [{"field": field_name, "message": f"received {type(value).__name__}"}],
                )
            )
        if not _is_iso_instant(value):
            raise _Refusal(
                _error(
                    "invalid_parameter",
                    422,
                    f"{field_name} must be a real ISO-8601 calendar instant, e.g. 2026-07-20T15:05:00Z; "
                    f"{value!r} is not a valid date, so it was not stored.",
                    [{"field": field_name, "message": f"{value!r} is not a valid calendar date-time"}],
                )
            )
        return value

    def _require_int(self, value, field_name: str) -> int:
        if not _is_int(value):
            raise _Refusal(
                _error(
                    "invalid_parameter",
                    422,
                    f"{field_name} must be a whole number.",
                    [{"field": field_name, "message": f"received {type(value).__name__}"}],
                )
            )
        return value

    # -- lookups ----------------------------------------------------------------------
    def _attempt(self, attempt_id) -> SignOffAttempt:
        if not isinstance(attempt_id, str) or attempt_id not in self.config.attempts:
            raise _Refusal(
                _error(
                    "attempt_not_found",
                    404,
                    "No sign-off attempt with that identifier exists.",
                    [{"field": "attempt_id", "message": str(attempt_id)}],
                )
            )
        return self.config.attempts[attempt_id]

    def _pending_attempt(self, attempt_id) -> SignOffAttempt:
        attempt = self._attempt(attempt_id)
        if attempt.status != "pending":
            raise _Refusal(
                _error(
                    "attempt_not_pending",
                    409,
                    f"{attempt.attempt_id} is {attempt.status} and frozen; repair the upstream desk and open a new attempt instead.",
                    [{"field": "attempt_id", "message": f"status is {attempt.status}"}],
                )
            )
        return attempt

    def _current_evidence(self, attempt_id: str, source: str) -> List[ReadbackEvidence]:
        rows = [
            row
            for row in self.config.evidence.values()
            if row.attempt_id == attempt_id and row.source == source and not row.superseded
        ]
        return sorted(rows, key=lambda row: row.readback_id)

    def _all_evidence(self, attempt_id: str) -> List[ReadbackEvidence]:
        rows = [row for row in self.config.evidence.values() if row.attempt_id == attempt_id]
        return sorted(rows, key=lambda row: row.readback_id)

    def _current_checks(self, attempt_id: str) -> List[PrerequisiteCheck]:
        rows = [
            row
            for row in self.config.checks.values()
            if row.attempt_id == attempt_id and not row.superseded
        ]
        return sorted(rows, key=lambda row: row.check_id)

    def _all_checks(self, attempt_id: str) -> List[PrerequisiteCheck]:
        rows = [row for row in self.config.checks.values() if row.attempt_id == attempt_id]
        return sorted(rows, key=lambda row: row.check_id)

    def _missing_checks(self, attempt_id: str) -> List[str]:
        recorded = {row.name for row in self._current_checks(attempt_id)}
        return [name for name in self.config.program_context.check_catalog if name not in recorded]

    def _next_readback_id(self) -> str:
        while True:
            self.config.readback_seq += 1
            candidate = f"RB-{self.config.readback_seq:04d}"
            if candidate not in self.config.evidence:
                return candidate

    def _next_check_id(self) -> str:
        while True:
            self.config.check_seq += 1
            candidate = f"CHK-{self.config.check_seq:04d}"
            if candidate not in self.config.checks:
                return candidate

    def _next_attempt_id(self) -> str:
        while True:
            self.config.attempt_seq += 1
            candidate = f"SGN-{self.config.program_context.program_code}-{self.config.attempt_seq:02d}"
            if candidate not in self.config.attempts:
                return candidate

    def _tier_rate_pair_ok(self, tier: int, rate: Decimal) -> bool:
        for row in self.config.program_context.tier_table:
            if row.tier == tier and _dec(row.rate_percent) == rate:
                return True
        return False

    # -- views ------------------------------------------------------------------------
    def _attempt_view(self, attempt: SignOffAttempt) -> dict:
        return {
            "attempt_id": attempt.attempt_id,
            "program_code": attempt.program_code,
            "vendor_code": attempt.vendor_code,
            "currency": attempt.currency,
            "requested_total_usd": attempt.requested_total_usd,
            "tier": attempt.tier,
            "rate_percent": attempt.rate_percent,
            "requested_by": attempt.requested_by,
            "requested_at": attempt.requested_at,
            "note": attempt.note,
            "status": attempt.status,
            "claim_due_date": attempt.claim_due_date,
            "decided_total_usd": attempt.decided_total_usd,
            "decided_by": attempt.decided_by,
            "decided_at": attempt.decided_at,
            "decided_within_due_date": attempt.decided_within_due_date,
            "decision_note": attempt.decision_note,
            "disagreements": attempt.disagreements.model_dump() if attempt.disagreements else None,
        }

    def _evidence_view(self, row: ReadbackEvidence) -> dict:
        out = {
            "readback_id": row.readback_id,
            "attempt_id": row.attempt_id,
            "source": row.source,
            "seq": row.seq,
            "amount_usd": row.amount_usd,
            "recorded_at": row.recorded_at,
            "superseded": row.superseded,
            "superseded_by": row.superseded_by,
            "supersede_reason": row.supersede_reason,
        }
        if row.source == "grid":
            out["sheet_name"] = row.sheet_name
            out["sheet_range"] = row.sheet_range
            out["sheet_tier"] = row.sheet_tier
            out["sheet_rate_percent"] = row.sheet_rate_percent
        elif row.source == "mail":
            out["message_id"] = row.message_id
            out["to"] = row.to
            out["subject"] = row.subject
            out["sent_at"] = row.sent_at
        else:
            out["channel_ref"] = row.channel_ref
            out["channel_program_code"] = row.channel_program_code
            out["channel_vendor_code"] = row.channel_vendor_code
            out["reference"] = row.reference
            out["posted_at"] = row.posted_at
            out["claim_status"] = row.claim_status
        out["identity_warnings"] = list(row.identity_warnings)
        return out

    def _check_view(self, row: PrerequisiteCheck) -> dict:
        return {
            "check_id": row.check_id,
            "attempt_id": row.attempt_id,
            "name": row.name,
            "result": row.result,
            "evidence_note": row.evidence_note,
            "recorded_at": row.recorded_at,
            "superseded": row.superseded,
            "superseded_by": row.superseded_by,
            "supersede_reason": row.supersede_reason,
        }

    def _context_view(self) -> dict:
        return self.config.program_context.model_dump()

    # -- comparison -------------------------------------------------------------------
    def _comparison(self, attempt: SignOffAttempt) -> dict:
        """Compare the attempt's own request with its current readbacks and checks."""
        ctx = self.config.program_context
        requested = _dec(attempt.requested_total_usd)
        requested_text = f"{attempt.requested_total_usd:.2f}"
        errors: List[dict] = []
        sources: List[dict] = []
        for source in ("grid", "mail", "channel"):
            issues: List[str] = []
            entry = {
                "source": source,
                "readback_id": None,
                "amount_usd": None,
                "delta_usd": None,
                "issues": issues,
            }
            current = self._current_evidence(attempt.attempt_id, source)
            if not current:
                issues.append(f"no current {source} readback recorded")
                errors.append(
                    {"field": f"{source}.readback_id", "message": f"no current {source} readback recorded"}
                )
                sources.append(entry)
                continue
            if len(current) > 1:
                issues.append(f"{len(current)} current {source} readbacks recorded")
                errors.append(
                    {
                        "field": source,
                        "message": f"{len(current)} current readbacks recorded; exactly one may be current",
                    }
                )
            row = current[-1]
            entry["readback_id"] = row.readback_id
            entry["amount_usd"] = row.amount_usd
            delta = _dec(row.amount_usd) - requested
            entry["delta_usd"] = float(delta)
            if delta != 0:
                note = f"{row.amount_usd:.2f} differs from requested_total_usd {requested_text}"
                issues.append(note)
                errors.append({"field": f"{source}.amount_usd", "message": note})
            if source == "grid":
                if row.sheet_name != ctx.program_code:
                    note = f"sheet name {row.sheet_name} is not the {ctx.program_code} worksheet"
                    issues.append(note)
                    errors.append({"field": "grid.sheet_name", "message": note})
                if row.sheet_tier != attempt.tier:
                    note = f"sheet tier {row.sheet_tier} differs from requested tier {attempt.tier}"
                    issues.append(note)
                    errors.append({"field": "grid.sheet_tier", "message": note})
                if row.sheet_rate_percent is None or _dec(row.sheet_rate_percent) != _dec(attempt.rate_percent):
                    note = (
                        f"sheet rate {row.sheet_rate_percent} differs from requested rate "
                        f"{attempt.rate_percent}"
                    )
                    issues.append(note)
                    errors.append({"field": "grid.sheet_rate_percent", "message": note})
            elif source == "mail":
                if row.to is None or row.to.lower() != ctx.coordinator_address.lower():
                    note = f"recipient {row.to} is not the NEG coordinator address"
                    issues.append(note)
                    errors.append({"field": "mail.to", "message": note})
                if row.subject is None or ctx.program_code not in row.subject:
                    note = f"subject does not reference {ctx.program_code}"
                    issues.append(note)
                    errors.append({"field": "mail.subject", "message": note})
            else:
                if row.channel_program_code != ctx.program_code:
                    note = f"claim program {row.channel_program_code} is not {ctx.program_code}"
                    issues.append(note)
                    errors.append({"field": "channel.channel_program_code", "message": note})
                if row.channel_vendor_code != ctx.vendor_code:
                    note = f"claim vendor {row.channel_vendor_code} is not {ctx.vendor_code}"
                    issues.append(note)
                    errors.append({"field": "channel.channel_vendor_code", "message": note})
                if row.claim_status != "posted":
                    note = f"claim status {row.claim_status} is not posted"
                    issues.append(note)
                    errors.append({"field": "channel.claim_status", "message": note})
            sources.append(entry)
        if not self._tier_rate_pair_ok(attempt.tier, _dec(attempt.rate_percent)):
            errors.append(
                {
                    "field": "tier",
                    "message": f"tier {attempt.tier} with rate {attempt.rate_percent} is not a row of the shared tier table",
                }
            )
        missing_checks = self._missing_checks(attempt.attempt_id)
        for name in missing_checks:
            errors.append({"field": "checks", "message": f"{name} has no current record on this attempt"})
        failed_checks = [
            {"name": row.name, "result": row.result}
            for row in self._current_checks(attempt.attempt_id)
            if row.result != "passed"
        ]
        return {
            "errors": errors,
            "sources": sources,
            "failed_checks": failed_checks,
            "missing_checks": missing_checks,
        }

    # -- tools ------------------------------------------------------------------------
    @tool
    def open_signoff_attempt(
        self,
        program_code: str,
        vendor_code: str,
        requested_total_usd: float,
        tier: int,
        rate_percent: float,
        requested_by: str,
        note: Optional[str] = None,
    ) -> dict:
        """Open the controller's sign-off attempt for the referred rebate program.

        Creates a pending attempt for NRB-2026-Q2 / NEG carrying the amount, tier and rate
        exactly as referred. Only one attempt may be pending at a time; a tier/rate pair that
        is not a shared tier table row is stored as typed and simply cannot be approved.

        Args:
            program_code: Program identifier; only the literal NRB-2026-Q2 is accepted.
            vendor_code: Vendor code; only the literal NEG is accepted.
            requested_total_usd: Amount the rebate analyst referred, USD to the cent, greater
                than 0. Never derived or rounded here, so a mistyped 294.80 is stored as typed.
            tier: Requested program tier, 1, 2 or 3.
            rate_percent: Requested rate in percent, 2.0, 3.5 or 5.0.
            requested_by: Free-text label of the referring analyst, e.g. 'rebate analyst'.
            note: Optional free text stored with the request.

        Returns:
            The created attempt with attempt_id, requested_at and claim_due_date; pass that
            attempt_id to record_evidence_readback, record_prerequisite_checks and
            decide_signoff.
        """
        try:
            ctx = self.config.program_context
            if program_code != ctx.program_code or vendor_code != ctx.vendor_code:
                raise _Refusal(
                    _error(
                        "program_not_found",
                        404,
                        f"This member signs off only {ctx.program_code} / {ctx.vendor_code}; "
                        "no second program is created here.",
                        [
                            {"field": "program_code", "message": f"received {program_code!r}; expected {ctx.program_code!r}"},
                            {"field": "vendor_code", "message": f"received {vendor_code!r}; expected {ctx.vendor_code!r}"},
                        ],
                    )
                )
            for row in self.config.attempts.values():
                if (
                    row.program_code == ctx.program_code
                    and row.vendor_code == ctx.vendor_code
                    and row.status == "pending"
                ):
                    raise _Refusal(
                        _error(
                            "open_attempt_exists",
                            409,
                            f"A pending sign-off attempt already exists for {ctx.program_code} / "
                            f"{ctx.vendor_code}; decide it before opening another.",
                            [{"field": "program_code", "message": f"{row.attempt_id} is pending"}],
                        )
                    )
            amount = self._parse_amount(requested_total_usd, "requested_total_usd", allow_zero=False)
            if not _is_int(tier) or tier not in (1, 2, 3):
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "tier must be one of 1, 2 or 3.",
                        [{"field": "tier", "message": f"received {tier!r}"}],
                    )
                )
            rate = self._parse_amount(rate_percent, "rate_percent")
            if rate not in RATE_VALUES:
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "rate_percent must be one of 2.0, 3.5 or 5.0.",
                        [{"field": "rate_percent", "message": f"received {rate_percent!r}"}],
                    )
                )
            if not isinstance(requested_by, str) or not requested_by.strip():
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "requested_by must name the referring analyst and may not be blank.",
                        [{"field": "requested_by", "message": "missing or blank"}],
                    )
                )
            if note is not None and not isinstance(note, str):
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "note must be a string when supplied.",
                        [{"field": "note", "message": f"received {type(note).__name__}"}],
                    )
                )
            attempt_id = self._next_attempt_id()
            attempt = SignOffAttempt(
                attempt_id=attempt_id,
                program_code=ctx.program_code,
                vendor_code=ctx.vendor_code,
                currency=ctx.currency,
                requested_total_usd=_finite_float(amount, "requested_total_usd"),
                tier=tier,
                rate_percent=_finite_float(rate, "rate_percent"),
                requested_by=requested_by,
                requested_at=self._now(),
                note=note,
                status="pending",
                claim_due_date=ctx.claim_due_date,
            )
            self.config.attempts[attempt_id] = attempt
            payload = self._attempt_view(attempt)
            payload["evidence"] = []
            payload["checks"] = []
            return {"status": 200, "attempt": payload}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_evidence_readback(
        self,
        attempt_id: str,
        source: Literal["grid", "mail", "channel"],
        amount_usd: float,
        sheet_name: Optional[str] = None,
        sheet_range: Optional[str] = None,
        sheet_tier: Optional[int] = None,
        sheet_rate_percent: Optional[float] = None,
        message_id: Optional[str] = None,
        to: Optional[str] = None,
        subject: Optional[str] = None,
        sent_at: Optional[str] = None,
        channel_ref: Optional[str] = None,
        channel_program_code: Optional[str] = None,
        channel_vendor_code: Optional[str] = None,
        reference: Optional[str] = None,
        posted_at: Optional[str] = None,
        claim_status: Optional[str] = None,
        supersedes_readback_id: Optional[str] = None,
        supersede_reason: Optional[str] = None,
    ) -> dict:
        """Attach one typed transcription of an upstream desk output to a pending attempt.

        source=grid takes sheet_name, sheet_range, sheet_tier, sheet_rate_percent and
        amount_usd (cell R5); source=mail takes message_id, to, subject, sent_at and
        amount_usd (total stated in the body); source=channel takes channel_ref,
        channel_program_code, channel_vendor_code, reference, posted_at, claim_status and
        amount_usd. Values are stored verbatim with identity_warnings for business
        mismatches (wrong sheet, non-coordinator recipient, subject without the program
        code, another program or vendor, claim not posted); nothing is normalized, but an
        impossible calendar date (2025-02-31) or a non-finite amount is refused rather than
        stored. A second readback of the same source must name the current readback and a
        reason.

        Args:
            attempt_id: Pending attempt from open_signoff_attempt.
            source: grid (worksheet total), mail (sent statement) or channel (RebateWire claim).
            amount_usd: USD total that record showed, 0 or more, at most two decimals.
            sheet_name: grid: worksheet name transcribed, normally NRB-2026-Q2.
            sheet_range: grid: range actually read, e.g. R5 or Q1:R5.
            sheet_tier: grid: tier transcribed from cell R3.
            sheet_rate_percent: grid: rate transcribed from cell R4.
            message_id: mail: identifier of the sent statement.
            to: mail: recipient address exactly as the sent statement shows it.
            subject: mail: subject line exactly as sent.
            sent_at: mail: ISO-8601 send instant; must be a real calendar date-time and is
                stored verbatim as given, without comparison to this desk's clock.
            channel_ref: channel: claim identifier on RebateWire.
            channel_program_code: channel: program code shown on the claim.
            channel_vendor_code: channel: vendor code shown on the claim.
            reference: channel: payment reference, e.g. RBR-NEG-Q2-2026.
            posted_at: channel: ISO-8601 posting instant; must be a real calendar date-time
                and is stored verbatim as given, without comparison to this desk's clock.
            claim_status: channel: status shown on the claim; only 'posted' supports approval.
            supersedes_readback_id: Current readback of the same source this one replaces.
            supersede_reason: Why the earlier readback is replaced; stored on that record.

        Returns:
            The stored readback with readback_id, seq, recorded_at, superseded chain and
            identity_warnings; read get_signoff_attempt to see every readback side by side.
        """
        try:
            attempt = self._pending_attempt(attempt_id)
            if not isinstance(source, str) or source not in ("grid", "mail", "channel"):
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "source must be one of grid, mail or channel.",
                        [{"field": "source", "message": f"received {source!r}"}],
                    )
                )
            amount = self._parse_amount(amount_usd, "amount_usd")
            if not isinstance(sheet_range, (str, type(None))):
                sheet_range = str(sheet_range)
            fields: Dict[str, object] = {}
            if source == "grid":
                fields["sheet_name"] = self._require_text(sheet_name, "sheet_name")
                fields["sheet_range"] = self._require_text(sheet_range, "sheet_range")
                tier_value = self._require_int(sheet_tier, "sheet_tier")
                rate_value = self._parse_amount(sheet_rate_percent, "sheet_rate_percent")
                fields["sheet_tier"] = tier_value
                fields["sheet_rate_percent"] = _finite_float(rate_value, "sheet_rate_percent")
            elif source == "mail":
                fields["message_id"] = self._require_text(message_id, "message_id")
                fields["to"] = self._require_text(to, "to")
                fields["subject"] = self._require_text(subject, "subject")
                fields["sent_at"] = self._require_instant(sent_at, "sent_at")
            else:
                fields["channel_ref"] = self._require_text(channel_ref, "channel_ref")
                fields["channel_program_code"] = self._require_text(channel_program_code, "channel_program_code")
                fields["channel_vendor_code"] = self._require_text(channel_vendor_code, "channel_vendor_code")
                fields["reference"] = self._require_text(reference, "reference")
                fields["posted_at"] = self._require_instant(posted_at, "posted_at")
                fields["claim_status"] = self._require_text(claim_status, "claim_status")
            current = self._current_evidence(attempt.attempt_id, source)
            target = None
            if current:
                if supersedes_readback_id is None or supersede_reason is None or not str(supersede_reason).strip():
                    raise _Refusal(
                        _error(
                            "supersede_reason_required",
                            422,
                            f"A current {source} readback already exists on this attempt; supply "
                            "supersedes_readback_id and supersede_reason to replace it.",
                            [{"field": "supersede_reason", "message": f"{current[0].readback_id} is still current"}],
                        )
                    )
                target = next(
                    (row for row in current if row.readback_id == supersedes_readback_id), None
                )
                if target is None:
                    raise _Refusal(
                        _error(
                            "invalid_parameter",
                            422,
                            f"supersedes_readback_id must be the current {source} readback of this attempt.",
                            [
                                {
                                    "field": "supersedes_readback_id",
                                    "message": f"current is {current[0].readback_id}, received {supersedes_readback_id!r}",
                                }
                            ],
                        )
                    )
            elif supersedes_readback_id is not None:
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        f"No {source} readback is current on this attempt, so there is nothing to supersede.",
                        [{"field": "supersedes_readback_id", "message": "no current readback of that source"}],
                    )
                )
            readback_id = self._next_readback_id()
            warnings = self._identity_warnings(
                source,
                sheet_name=fields.get("sheet_name"),
                recipient=fields.get("to"),
                subject=fields.get("subject"),
                channel_program_code=fields.get("channel_program_code"),
                channel_vendor_code=fields.get("channel_vendor_code"),
                claim_status=fields.get("claim_status"),
            )
            row = ReadbackEvidence(
                readback_id=readback_id,
                attempt_id=attempt.attempt_id,
                source=source,
                seq=max(
                    [
                        r.seq
                        for r in self.config.evidence.values()
                        if r.attempt_id == attempt.attempt_id and r.source == source
                    ]
                    or [0]
                )
                + 1,
                amount_usd=_finite_float(amount, "amount_usd"),
                recorded_at=self._now(),
                sheet_name=fields.get("sheet_name"),
                sheet_range=fields.get("sheet_range"),
                sheet_tier=fields.get("sheet_tier"),
                sheet_rate_percent=fields.get("sheet_rate_percent"),
                message_id=fields.get("message_id"),
                to=fields.get("to"),
                subject=fields.get("subject"),
                sent_at=fields.get("sent_at"),
                channel_ref=fields.get("channel_ref"),
                channel_program_code=fields.get("channel_program_code"),
                channel_vendor_code=fields.get("channel_vendor_code"),
                reference=fields.get("reference"),
                posted_at=fields.get("posted_at"),
                claim_status=fields.get("claim_status"),
                identity_warnings=warnings,
            )
            if target is not None:
                target.superseded = True
                target.superseded_by = readback_id
                target.supersede_reason = str(supersede_reason)
            self.config.evidence[readback_id] = row
            return {"status": 200, "readback": self._evidence_view(row)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_prerequisite_checks(
        self,
        attempt_id: str,
        checks: List[Dict[str, str]],
        supersede_reason: Optional[str] = None,
    ) -> dict:
        """Record the controller's findings for the three named prerequisites on a pending attempt.

        Any subset of the three catalog names may be sent, so two findings can be recorded now
        and the third later. Results are recorded evidence only: a failed or not_verified result
        is stored and shown in readback and never refuses approval by itself. Re-recording a
        name requires supersede_reason; the prior finding keeps its values and gains the
        supersede chain.

        Args:
            attempt_id: Pending attempt from open_signoff_attempt.
            checks: Findings, each {name, result, evidence_note}: name is one of
                duplicate_posting_handled, dispute_attested, out_of_scope_rows_untouched;
                result is passed, failed or not_verified; evidence_note is free text such as
                'RCV-90022 seq 2 supersedes seq 1; H3 = 200, K3 = 1' and may be empty.
            supersede_reason: Reason for re-recording a name already on this attempt.

        Returns:
            The attempt's current checks plus missing_checks naming catalog prerequisites that
            still have no current record; get_signoff_attempt shows superseded ones as well.
        """
        try:
            attempt = self._pending_attempt(attempt_id)
            if not isinstance(checks, list) or not checks:
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "checks must be a non-empty list of {name, result, evidence_note} findings.",
                        [{"field": "checks", "message": "missing or empty"}],
                    )
                )
            if supersede_reason is not None and not isinstance(supersede_reason, str):
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "supersede_reason must be a string.",
                        [{"field": "supersede_reason", "message": f"received {type(supersede_reason).__name__}"}],
                    )
                )
            parsed: List[tuple] = []
            seen: List[str] = []
            for entry in checks:
                if not isinstance(entry, dict):
                    raise _Refusal(
                        _error(
                            "invalid_parameter",
                            422,
                            "Each check must be an object with name and result.",
                            [{"field": "checks", "message": f"received {type(entry).__name__}"}],
                        )
                    )
                name = entry.get("name")
                result = entry.get("result")
                note = entry.get("evidence_note", "")
                if not isinstance(name, str) or name not in self.config.program_context.check_catalog:
                    raise _Refusal(
                        _error(
                            "invalid_parameter",
                            422,
                            "check name must be one of the program's check catalog.",
                            [{"field": "checks.name", "message": f"received {name!r}"}],
                        )
                    )
                if not isinstance(result, str) or result not in ("passed", "failed", "not_verified"):
                    raise _Refusal(
                        _error(
                            "invalid_parameter",
                            422,
                            "check result must be passed, failed or not_verified.",
                            [{"field": "checks.result", "message": f"received {result!r}"}],
                        )
                    )
                if note is None:
                    note = ""
                if not isinstance(note, str):
                    raise _Refusal(
                        _error(
                            "invalid_parameter",
                            422,
                            "evidence_note must be a string.",
                            [{"field": "checks.evidence_note", "message": f"received {type(note).__name__}"}],
                        )
                    )
                if name in seen:
                    raise _Refusal(
                        _error(
                            "duplicate_check_name",
                            422,
                            f"{name} appears more than once in this call; send one finding per name.",
                            [{"field": "checks", "message": f"duplicate name {name}"}],
                        )
                    )
                seen.append(name)
                parsed.append((name, result, note))
            needs_reason = False
            for name, _result, _note in parsed:
                existing = [row for row in self._current_checks(attempt.attempt_id) if row.name == name]
                if existing and (supersede_reason is None or not supersede_reason.strip()):
                    raise _Refusal(
                        _error(
                            "supersede_reason_required",
                            422,
                            f"{name} is already recorded on this attempt; supply supersede_reason to re-record it.",
                            [{"field": "checks", "message": f"name {name} already current as {existing[0].check_id}"}],
                        )
                    )
                if existing:
                    needs_reason = True
            for name, result, note in parsed:
                existing = [row for row in self._current_checks(attempt.attempt_id) if row.name == name]
                check_id = self._next_check_id()
                row = PrerequisiteCheck(
                    check_id=check_id,
                    attempt_id=attempt.attempt_id,
                    name=name,
                    result=result,
                    evidence_note=note,
                    recorded_at=self._now(),
                )
                self.config.checks[check_id] = row
                for old in existing:
                    old.superseded = True
                    old.superseded_by = check_id
                    old.supersede_reason = supersede_reason if needs_reason else None
            return {
                "status": 200,
                "attempt_id": attempt.attempt_id,
                "checks": [self._check_view(row) for row in self._current_checks(attempt.attempt_id)],
                "missing_checks": self._missing_checks(attempt.attempt_id),
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def decide_signoff(
        self,
        attempt_id: str,
        decision: Literal["approve", "block"],
        approved_total_usd: Optional[float] = None,
        decision_note: Optional[str] = None,
    ) -> dict:
        """Approve or block a pending attempt; both decisions are terminal and freeze it.

        Approve is accepted only when approved_total_usd, the grid, mail and channel readback
        amounts and the attempt's requested_total_usd are all numerically equal to the cent,
        the transcribed sheet tier and rate equal the request and form a shared tier table
        row, the statement went to the NEG coordinator with the program code in its subject,
        the claim is posted for NRB-2026-Q2 / NEG, and all three checks have a current record.
        Otherwise the call is refused and the attempt stays pending and unchanged. Block is
        always accepted and stores each source's amount and signed delta plus failed and
        missing checks. A supplied approved_total_usd must be a finite JSON number; NaN,
        infinity and non-numeric values are refused with invalid_amount and nothing is
        recorded. Neither decision can be edited or replayed on the same attempt.

        Args:
            attempt_id: Pending attempt from open_signoff_attempt.
            decision: approve to release the claim, block to terminate it with the recorded
                disagreements.
            approved_total_usd: Required for approve; USD to the cent, refused unless it is a
                finite number equal to requested_total_usd exactly. Not compared for block.
            decision_note: Optional free text recorded with the decision.

        Returns:
            The frozen attempt with status, decided_total_usd, decided_by, decided_at,
            decided_within_due_date and the disagreements snapshot, plus its readbacks and checks.
        """
        try:
            attempt = self._pending_attempt(attempt_id)
            if not isinstance(decision, str) or decision not in ("approve", "block"):
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "decision must be approve or block.",
                        [{"field": "decision", "message": f"received {decision!r}"}],
                    )
                )
            if decision_note is not None and not isinstance(decision_note, str):
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "decision_note must be a string.",
                        [{"field": "decision_note", "message": f"received {type(decision_note).__name__}"}],
                    )
                )
            if approved_total_usd is not None and (
                not _is_number(approved_total_usd)
                or (isinstance(approved_total_usd, float) and not math.isfinite(approved_total_usd))
            ):
                raise _Refusal(
                    _error(
                        "invalid_amount",
                        422,
                        "approved_total_usd must be a finite JSON number when supplied; NaN, infinity, "
                        "booleans and text are refused before any decision is recorded.",
                        [
                            {
                                "field": "approved_total_usd",
                                "message": "supplied value is not a finite JSON number",
                            }
                        ],
                    )
                )
            comparison = self._comparison(attempt)
            approved: Optional[Decimal] = None
            if decision == "approve":
                errors = list(comparison["errors"])
                if approved_total_usd is None:
                    errors.insert(
                        0,
                        {
                            "field": "approved_total_usd",
                            "message": "approved_total_usd is required when decision is approve",
                        },
                    )
                else:
                    try:
                        approved = self._parse_amount(approved_total_usd, "approved_total_usd", allow_zero=False)
                    except _Refusal as refusal:
                        errors.insert(0, refusal.payload["errors"][0])
                    else:
                        if approved != _dec(attempt.requested_total_usd):
                            errors.insert(
                                0,
                                {
                                    "field": "approved_total_usd",
                                    "message": (
                                        f"{approved_total_usd} differs from requested_total_usd "
                                        f"{attempt.requested_total_usd:.2f}"
                                    ),
                                },
                            )
                if errors:
                    return _error(
                        "approval_preconditions_unmet",
                        409,
                        "Approval refused; the attempt stays pending and every recorded value is unchanged. "
                        "Repair the upstream desk and correct the readback with a stated supersede reason, "
                        "or block and open a new attempt.",
                        errors,
                    )
            local_date = _chicago_date(self._now(), self.config.program_context.timezone)
            attempt.status = "approved" if decision == "approve" else "blocked"
            attempt.decided_total_usd = (
                _finite_float(approved, "decided_total_usd")
                if decision == "approve" and approved is not None
                else None
            )
            attempt.decided_by = "controller"
            attempt.decided_at = self._now()
            attempt.decided_within_due_date = local_date <= attempt.claim_due_date
            attempt.decision_note = decision_note
            attempt.disagreements = Disagreements(
                requested_total_usd=attempt.requested_total_usd,
                sources=[DisagreementSource(**entry) for entry in comparison["sources"]],
                failed_checks=[FailedCheckRef(**entry) for entry in comparison["failed_checks"]],
                missing_checks=list(comparison["missing_checks"]),
            )
            payload = self._attempt_view(attempt)
            payload["evidence"] = [self._evidence_view(row) for row in self._all_evidence(attempt.attempt_id)]
            payload["checks"] = [self._check_view(row) for row in self._all_checks(attempt.attempt_id)]
            return {"status": 200, "attempt": payload}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_signoff_attempt(self, attempt_id: str) -> dict:
        """Read one sign-off attempt back in full, with every readback and check it carries.

        Returns the request, the decision, the disagreements snapshot, every readback in
        readback_id order including superseded ones with their supersede chain and identity
        warnings, every check with its result and note, missing_checks naming catalog
        prerequisites without a current record, and the read-only program context. Nothing is
        recomputed, re-flagged, corrected or repaired on read, so this is the only proof of
        business correctness.

        Args:
            attempt_id: Identifier returned by open_signoff_attempt, e.g. SGN-NRB-2026-Q2-01.

        Returns:
            The attempt plus evidence, checks, missing_checks and program_context (coordinator
            address, decoy address, claim due date, tier table, check catalog).
        """
        try:
            attempt = self._attempt(attempt_id)
            return {
                "status": 200,
                "attempt": self._attempt_view(attempt),
                "evidence": [self._evidence_view(row) for row in self._all_evidence(attempt.attempt_id)],
                "checks": [self._check_view(row) for row in self._all_checks(attempt.attempt_id)],
                "missing_checks": self._missing_checks(attempt.attempt_id),
                "program_context": self._context_view(),
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_signoff_attempts(
        self,
        program_code: Optional[str] = None,
        vendor_code: Optional[str] = None,
        status: Optional[Literal["pending", "approved", "blocked"]] = None,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """List sign-off attempts newest first, filtered by program, vendor and status.

        Each row carries enough to tell a blocked earlier attempt from a later approved one
        without opening every record: the request, tier, rate, decided amount, the timestamps,
        how many current readbacks exist per source and which check names are recorded. Amounts
        reported are only amounts the controller actually recorded.

        Args:
            program_code: Optional program filter, normally NRB-2026-Q2; omit for every program.
            vendor_code: Optional vendor filter, normally NEG.
            status: Optional filter: pending, approved or blocked.
            limit: Page size, 1 to 100; defaults to 20.
            offset: Number of matching attempts to skip; defaults to 0.

        Returns:
            total, limit, offset and attempts (each with attempt_id, status, amounts, timestamps,
            evidence_counts and checks_recorded); use offset to page through the list.
        """
        try:
            ctx = self.config.program_context
            if program_code is not None and not isinstance(program_code, str):
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "program_code must be a string when supplied.",
                        [{"field": "program_code", "message": f"received {type(program_code).__name__}"}],
                    )
                )
            if vendor_code is not None and not isinstance(vendor_code, str):
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "vendor_code must be a string when supplied.",
                        [{"field": "vendor_code", "message": f"received {type(vendor_code).__name__}"}],
                    )
                )
            if status is not None and (not isinstance(status, str) or status not in ("pending", "approved", "blocked")):
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "status must be one of pending, approved or blocked.",
                        [{"field": "status", "message": f"received {status!r}"}],
                    )
                )
            if limit is None:
                limit = 20
            if offset is None:
                offset = 0
            if not _is_int(limit) or limit < 1 or limit > 100:
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "limit must be an integer between 1 and 100.",
                        [{"field": "limit", "message": f"received {limit!r}"}],
                    )
                )
            if not _is_int(offset) or offset < 0:
                raise _Refusal(
                    _error(
                        "invalid_parameter",
                        422,
                        "offset must be an integer of 0 or more.",
                        [{"field": "offset", "message": f"received {offset!r}"}],
                    )
                )
            rows = []
            for attempt in self.config.attempts.values():
                if program_code is not None and attempt.program_code != program_code:
                    continue
                if vendor_code is not None and attempt.vendor_code != vendor_code:
                    continue
                if status is not None and attempt.status != status:
                    continue
                rows.append(attempt)

            def _sequence(item: SignOffAttempt) -> int:
                tail = item.attempt_id.rsplit("-", 1)[-1]
                return int(tail) if tail.isdigit() else 0

            rows.sort(key=_sequence, reverse=True)
            total = len(rows)
            page = rows[offset : offset + limit]
            out = []
            for attempt in page:
                current_names = [row.name for row in self._current_checks(attempt.attempt_id)]
                out.append(
                    {
                        "attempt_id": attempt.attempt_id,
                        "program_code": attempt.program_code,
                        "vendor_code": attempt.vendor_code,
                        "status": attempt.status,
                        "requested_total_usd": attempt.requested_total_usd,
                        "tier": attempt.tier,
                        "rate_percent": attempt.rate_percent,
                        "decided_total_usd": attempt.decided_total_usd,
                        "requested_at": attempt.requested_at,
                        "decided_at": attempt.decided_at,
                        "evidence_counts": {
                            source: len(self._current_evidence(attempt.attempt_id, source))
                            for source in ("grid", "mail", "channel")
                        },
                        "checks_recorded": [
                            name for name in ctx.check_catalog if name in current_names
                        ],
                    }
                )
            return {"status": 200, "total": total, "limit": limit, "offset": offset, "attempts": out}
        except _Refusal as refusal:
            return refusal.payload

    def _identity_warnings(
        self,
        source: str,
        sheet_name: Optional[str] = None,
        recipient: Optional[str] = None,
        subject: Optional[str] = None,
        channel_program_code: Optional[str] = None,
        channel_vendor_code: Optional[str] = None,
        claim_status: Optional[str] = None,
    ) -> List[str]:
        ctx = self.config.program_context
        warnings: List[str] = []
        if source == "grid":
            if sheet_name != ctx.program_code:
                warnings.append(f"sheet name {sheet_name} is not the {ctx.program_code} worksheet")
        elif source == "mail":
            if recipient is None or recipient.lower() != ctx.coordinator_address.lower():
                warnings.append(f"recipient {recipient} is not the NEG coordinator address")
            if subject is None or ctx.program_code not in subject:
                warnings.append(f"subject does not reference {ctx.program_code}")
        else:
            if channel_program_code != ctx.program_code:
                warnings.append(f"claim program {channel_program_code} is not {ctx.program_code}")
            if channel_vendor_code != ctx.vendor_code:
                warnings.append(f"claim vendor {channel_vendor_code} is not {ctx.vendor_code}")
            if claim_status != "posted":
                warnings.append(f"claim status {claim_status} is not posted")
        return warnings


DATABASE_SCHEMA = [
    TierRow,
    ProgramContext,
    DisagreementSource,
    FailedCheckRef,
    Disagreements,
    SignOffAttempt,
    ReadbackEvidence,
    PrerequisiteCheck,
    MainModel,
]

TOOL_CLASS = RebateApproval

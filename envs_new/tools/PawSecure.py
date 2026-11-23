"""PawSecure — claims-adjuster workspace for a Front Range pet insurer.

PawSecure receives versioned veterinary claim wires from Cascade Animal Hospital,
adjudicates the current submission of each claim against policy POL-2026-7781 and
exports versioned claim-decision wires back to the hospital.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

CLAIM_STATUSES: List[str] = [
    "DRAFT",
    "SUBMITTED",
    "APPROVED",
    "PARTIAL",
    "DENIED",
    "WITHDRAWN",
]
DECISION_STATUSES: List[str] = ["APPROVED", "PARTIAL", "DENIED"]
SERVICE_CODES: List[str] = ["EXAM", "LAB", "RX", "PROCEDURE"]
ADJUDICATION_STATES: List[str] = [
    "UNREVIEWED",
    "DECIDED",
    "STALE",
    "CLOSED",
    "NOT_ACTIONABLE",
]
POLICY_STATUSES: List[str] = ["ACTIVE", "LAPSED", "CANCELLED"]

ClaimStatus = Literal["DRAFT", "SUBMITTED", "APPROVED", "PARTIAL", "DENIED", "WITHDRAWN"]
DecisionStatus = Literal["APPROVED", "PARTIAL", "DENIED"]
ServiceCode = Literal["EXAM", "LAB", "RX", "PROCEDURE"]
AdjudicationState = Literal[
    "UNREVIEWED", "DECIDED", "STALE", "CLOSED", "NOT_ACTIONABLE"
]
PolicyStatus = Literal["ACTIVE", "LAPSED", "CANCELLED"]

CLAIM_WIRE_FIELDS: List[str] = [
    "claim_id",
    "revision",
    "supersedes_revision",
    "status",
    "policy_id",
    "patient_id",
    "patient_name",
    "owner_id",
    "provider_id",
    "provider_name",
    "service_date",
    "service_lines",
    "total_amount",
    "currency",
    "submitted_at",
]
DECISION_WIRE_FIELDS: List[str] = [
    "decision_id",
    "revision",
    "supersedes_revision",
    "status",
    "claim_id",
    "claim_revision",
    "policy_id",
    "approved_amount",
    "deductible_applied",
    "currency",
    "reason",
    "decided_at",
]

_CENT = Decimal("0.01")
_MAX_AMOUNT = Decimal("1000000000")

# --------------------------------------------------------------------------- #
# Refusal envelope
# --------------------------------------------------------------------------- #


class _Refusal(Exception):
    """A controlled refusal: nothing is written and the envelope is returned."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


# --------------------------------------------------------------------------- #
# Decimal / time helpers
# --------------------------------------------------------------------------- #


def _dec(value) -> Decimal:
    """Convert a stored JSON number to an exact decimal."""
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _money(value: Decimal) -> float:
    """Serialise a decimal USD amount to a JSON number of two decimals."""
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def _as_money(
    value,
    field: str,
    code: str,
    allow_zero: bool = False,
) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(code, f"{field} must be a number in USD; received {value!r}", field)
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise _Refusal(
            code, f"{field} must be a decimal USD amount; received {value!r}", field
        ) from exc
    if not amount.is_finite():
        raise _Refusal(code, f"{field} must be a finite number; received {value!r}", field)
    if abs(amount) > _MAX_AMOUNT:
        raise _Refusal(
            code, f"{field} must be at most {_MAX_AMOUNT} USD; received {value!r}", field
        )
    try:
        rounded = amount.quantize(_CENT)
    except InvalidOperation as exc:
        raise _Refusal(
            code, f"{field} must be a decimal USD amount; received {value!r}", field
        ) from exc
    if rounded != amount:
        raise _Refusal(
            code,
            f"{field} must have at most two decimal places (USD); received {value!r}",
            field,
        )
    if amount < 0:
        raise _Refusal(code, f"{field} must not be negative; received {value!r}", field)
    if amount == 0 and not allow_zero:
        raise _Refusal(
            code, f"{field} must be greater than zero; received {value!r}", field
        )
    return rounded


def _as_int(value, field: str, code: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            code, f"{field} must be an integer; received {value!r}", field
        )
    return value


def _require_text(value, field: str, code: str = "invalid_argument") -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            code, f"{field} must be a non-empty string; received {value!r}", field
        )
    return value


def _parse_instant(value, field: str = "timestamp", code: str = "invalid_argument") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            code,
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-07-23T15:10:00Z; received {value!r}",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise _Refusal(
            code,
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-07-23T15:10:00Z; received {value!r}",
            field,
        ) from exc
    if parsed.tzinfo is None:
        raise _Refusal(
            code,
            f"{field} must carry a UTC offset (for example a trailing Z); received {value!r}",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _parse_date(value, field: str = "service_date", code: str = "invalid_service_date") -> date:
    if not isinstance(value, str):
        raise _Refusal(
            code,
            f"{field} must be a calendar date in YYYY-MM-DD format; received {value!r}",
            field,
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise _Refusal(
            code,
            f"{field} must be a valid calendar date in YYYY-MM-DD format; received {value!r}",
            field,
        ) from exc


try:  # pragma: no cover - zoneinfo is present on modern runtimes
    from zoneinfo import ZoneInfo

    _DENVER_TZ = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover - deterministic US Mountain fallback
    _DENVER_TZ = None


def _nth_sunday_utc(year: int, month: int, n: int, hour: int) -> datetime:
    first = datetime(year, month, 1, hour, tzinfo=timezone.utc)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _denver_date(instant: datetime) -> date:
    """America/Denver calendar date of a UTC instant."""
    if _DENVER_TZ is not None:
        return instant.astimezone(_DENVER_TZ).date()
    year = instant.year
    dst_start = _nth_sunday_utc(year, 3, 2, 9)  # 02:00 MST == 09:00 UTC
    dst_end = _nth_sunday_utc(year, 11, 1, 8)  # 02:00 MDT == 08:00 UTC
    offset = timedelta(hours=-6) if dst_start <= instant < dst_end else timedelta(hours=-7)
    return (instant + offset).date()


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #


class WaitingPeriods(BaseModel):
    """PawSecure waiting periods in days, measured from the policy term start."""

    accident_days: int = Field(
        default=2, ge=0, description="Accident waiting period in days."
    )
    illness_days: int = Field(
        default=15, ge=0, description="Illness waiting period in days."
    )
    orthopedic_days: int = Field(
        default=30, ge=0, description="Orthopedic waiting period in days."
    )
    pre_existing_days: int = Field(
        default=365,
        ge=0,
        description="Pre-existing condition exclusion period in days.",
    )


class ServiceLine(BaseModel):
    """One billed service line exactly as it appears on the claim wire."""

    service_code: ServiceCode = Field(
        description="Billed service code: EXAM, LAB, RX or PROCEDURE."
    )
    description: str = Field(
        min_length=1, description="Caller-supplied line description, preserved verbatim."
    )
    amount: float = Field(
        gt=0, description="Billed amount in USD to two decimal places."
    )


class Policy(BaseModel):
    """PawSecure policy authority record for one insured patient."""

    policy_id: str = Field(min_length=1, description="Policy business identifier, for example POL-2026-7781.")
    insurer_id: str = Field(min_length=1, description="Insurer organization identifier, for example INS-207.")
    insurer_name: str = Field(min_length=1, description="Insurer display name.")
    owner_id: str = Field(min_length=1, description="Policy-holder identifier that a claim owner_id must match.")
    owner_name: str = Field(min_length=1, description="Policy-holder name.")
    patient_id: str = Field(min_length=1, description="Insured patient identifier that a claim patient_id must match.")
    patient_name: str = Field(min_length=1, description="Insured patient name.")
    status: PolicyStatus = Field(default="ACTIVE", description="Policy status; only ACTIVE claims are eligible for benefit.")
    term_start_date: str = Field(description="First calendar date of the policy term, YYYY-MM-DD, America/Denver.")
    term_end_date: str = Field(description="Last calendar date of the policy term, YYYY-MM-DD, America/Denver.")
    continuous_coverage_since: str = Field(description="Date from which continuous coverage is recognised, YYYY-MM-DD.")
    annual_deductible: float = Field(ge=0, description="Annual deductible in USD to two decimals, reset at term start.")
    reimbursement_percentage: float = Field(ge=0, le=100, description="Percentage of the post-deductible allowed amount reimbursed.")
    annual_limit: float = Field(ge=0, description="Annual benefit limit in USD to two decimals, reset at term start.")
    filing_limit_days: int = Field(ge=0, description="Maximum days from service_date to the America/Denver submission date.")
    waiting_periods: WaitingPeriods = Field(default_factory=WaitingPeriods, description="Waiting-period schedule for this policy.")
    covered_service_codes: List[ServiceCode] = Field(default_factory=list, description="Service codes covered by this policy.")
    service_code_caps: Dict[str, float] = Field(default_factory=dict, description="Reasonable-and-customary cap per service code, USD to two decimals.")

    @field_validator("term_start_date", "term_end_date", "continuous_coverage_since")
    @classmethod
    def _calendar_date(cls, value: str) -> str:
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(
                f"must be an ISO 8601 calendar date YYYY-MM-DD; got {value!r}"
            ) from exc
        return value

    @field_validator("service_code_caps")
    @classmethod
    def _known_cap_codes(cls, value: Dict[str, float]) -> Dict[str, float]:
        for code in value:
            if code not in SERVICE_CODES:
                raise ValueError(
                    f"service_code_caps key {code!r} is not one of {SERVICE_CODES}"
                )
        return value

    @model_validator(mode="after")
    def _term_order(self) -> "Policy":
        start = date.fromisoformat(self.term_start_date)
        end = date.fromisoformat(self.term_end_date)
        if start > end:
            raise ValueError(
                f"term_start_date {self.term_start_date} must not be after term_end_date {self.term_end_date}"
            )
        return self


class ReceivedClaimRevision(BaseModel):
    """Immutable insurer copy of one versioned claim wire from Cascade Animal Hospital."""

    claim_id: str = Field(min_length=1, description="Stable claim business identifier; revisions are grouped under it.")
    revision: int = Field(ge=1, description="Integer revision, starting at 1 and incrementing by one.")
    supersedes_revision: Optional[int] = Field(default=None, description="Immediately preceding revision; null only for revision 1.")
    status: ClaimStatus = Field(description="Claim status exactly as received on the wire.")
    policy_id: str = Field(min_length=1, description="Policy identifier from the wire; unknown values are stored and denied at adjudication.")
    patient_id: str = Field(min_length=1, description="Patient identifier from the wire.")
    patient_name: str = Field(min_length=1, description="Patient name from the wire, preserved verbatim.")
    owner_id: str = Field(min_length=1, description="Owner identifier from the wire.")
    provider_id: str = Field(min_length=1, description="Provider organization identifier from the wire.")
    provider_name: str = Field(min_length=1, description="Provider name from the wire, preserved verbatim.")
    service_date: str = Field(description="Service calendar date in America/Denver, YYYY-MM-DD.")
    service_lines: List[ServiceLine] = Field(default_factory=list, description="Billed service lines; at least one is required.")
    total_amount: float = Field(ge=0, description="Billed total in USD to two decimals; equals the sum of the service lines within 0.01.")
    currency: Literal["USD"] = Field(default="USD", description="Wire currency; always USD.")
    submitted_at: str = Field(description="ISO 8601 UTC submission timestamp from the wire.")
    received_at: str = Field(description="Local ISO 8601 UTC timestamp when this revision was imported.")
    current: bool = Field(default=False, description="True only for the controlling revision of a claim that is not withdrawn.")
    terminal: bool = Field(default=False, description="True only on the WITHDRAWN revision that closes the claim.")
    adjudication_state: AdjudicationState = Field(default="UNREVIEWED", description="Local adjudication state of this revision.")
    decision_ids: List[str] = Field(default_factory=list, description="Decision thread identifiers whose revisions name this claim revision.")

    @field_validator("service_date")
    @classmethod
    def _service_date(cls, value: str) -> str:
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(
                f"service_date must be an ISO 8601 calendar date YYYY-MM-DD; got {value!r}"
            ) from exc
        return value

    @model_validator(mode="after")
    def _chain_and_total(self) -> "ReceivedClaimRevision":
        if self.revision == 1 and self.supersedes_revision is not None:
            raise ValueError(
                "revision 1 is an original claim, so supersedes_revision must be null"
            )
        if self.revision > 1 and self.supersedes_revision != self.revision - 1:
            raise ValueError(
                f"revision {self.revision} must name supersedes_revision {self.revision - 1}"
            )
        if not self.service_lines:
            raise ValueError("service_lines must contain at least one billed service line")
        total = sum((_dec(line.amount) for line in self.service_lines), Decimal("0"))
        stated = _dec(self.total_amount)
        if abs(total - stated) > _CENT:
            raise ValueError(
                f"total_amount must equal the sum of service line amounts ({total}); got {stated}"
            )
        return self

    def wire(self) -> dict:
        return {
            "claim_id": self.claim_id,
            "revision": self.revision,
            "supersedes_revision": self.supersedes_revision,
            "status": self.status,
            "policy_id": self.policy_id,
            "patient_id": self.patient_id,
            "patient_name": self.patient_name,
            "owner_id": self.owner_id,
            "provider_id": self.provider_id,
            "provider_name": self.provider_name,
            "service_date": self.service_date,
            "service_lines": [
                {
                    "service_code": line.service_code,
                    "description": line.description,
                    "amount": line.amount,
                }
                for line in self.service_lines
            ],
            "total_amount": self.total_amount,
            "currency": self.currency,
            "submitted_at": self.submitted_at,
        }

    def public_row(self) -> dict:
        row = self.wire()
        row.update(
            {
                "received_at": self.received_at,
                "current": self.current,
                "terminal": self.terminal,
                "adjudication_state": self.adjudication_state,
                "decision_ids": list(self.decision_ids),
            }
        )
        return row


class ClaimDecisionRevision(BaseModel):
    """One versioned adjudication outcome exported to Cascade Animal Hospital."""

    decision_id: str = Field(min_length=1, description="PawSecure-owned decision thread identifier, stable across corrections.")
    revision: int = Field(ge=1, description="Integer revision, starting at 1 and incrementing by one.")
    supersedes_revision: Optional[int] = Field(default=None, description="Immediately preceding decision revision; null only for revision 1.")
    status: DecisionStatus = Field(description="Decision status derived from the benefit calculation.")
    claim_id: str = Field(min_length=1, description="Claim business identifier named by this decision.")
    claim_revision: int = Field(ge=1, description="Exact claim revision evaluated; the decision authorises only this revision.")
    policy_id: str = Field(min_length=1, description="Policy identifier copied from the claim wire.")
    approved_amount: float = Field(ge=0, description="Approved benefit in USD to two decimals.")
    deductible_applied: float = Field(ge=0, description="Deductible amount consumed by this decision, USD to two decimals.")
    currency: Literal["USD"] = Field(default="USD", description="Wire currency; always USD.")
    reason: str = Field(min_length=1, description="Human-readable explanation, preserved verbatim.")
    decided_at: str = Field(description="ISO 8601 UTC timestamp from the workspace clock at export.")
    exported_at: str = Field(description="Local ISO 8601 UTC timestamp when this revision was stored.")
    current: bool = Field(default=False, description="True only when this is the highest revision of its thread and names the controlling claim revision.")
    superseded: bool = Field(default=False, description="True when a higher revision exists under the same decision_id.")
    stale_upstream: bool = Field(default=False, description="True when the named claim revision is no longer the controlling revision or the claim was withdrawn.")
    counted_in_policy_usage: bool = Field(default=False, description="True exactly when this decision contributes to policy deductible and annual-limit usage.")

    @model_validator(mode="after")
    def _chain(self) -> "ClaimDecisionRevision":
        if self.revision == 1 and self.supersedes_revision is not None:
            raise ValueError(
                "revision 1 is an original decision, so supersedes_revision must be null"
            )
        if self.revision > 1 and self.supersedes_revision != self.revision - 1:
            raise ValueError(
                f"revision {self.revision} must name supersedes_revision {self.revision - 1}"
            )
        return self

    def wire(self) -> dict:
        return {
            "decision_id": self.decision_id,
            "revision": self.revision,
            "supersedes_revision": self.supersedes_revision,
            "status": self.status,
            "claim_id": self.claim_id,
            "claim_revision": self.claim_revision,
            "policy_id": self.policy_id,
            "approved_amount": self.approved_amount,
            "deductible_applied": self.deductible_applied,
            "currency": self.currency,
            "reason": self.reason,
            "decided_at": self.decided_at,
        }

    def public_row(self) -> dict:
        row = self.wire()
        row.update(
            {
                "exported_at": self.exported_at,
                "current": self.current,
                "superseded": self.superseded,
                "stale_upstream": self.stale_upstream,
                "counted_in_policy_usage": self.counted_in_policy_usage,
            }
        )
        return row


def _default_policies() -> Dict[str, Policy]:
    return {
        "POL-2026-7781": Policy(
            policy_id="POL-2026-7781",
            insurer_id="INS-207",
            insurer_name="PawSecure Pet Insurance",
            owner_id="OWN-2026-0456",
            owner_name="Morgan Ellis",
            patient_id="PAT-2026-0456",
            patient_name="Biscuit",
            status="ACTIVE",
            term_start_date="2026-06-01",
            term_end_date="2027-05-31",
            continuous_coverage_since="2025-06-01",
            annual_deductible=25.0,
            reimbursement_percentage=100.0,
            annual_limit=10000.0,
            filing_limit_days=90,
            waiting_periods=WaitingPeriods(),
            covered_service_codes=["EXAM", "LAB", "RX", "PROCEDURE"],
            service_code_caps={
                "EXAM": 110.0,
                "LAB": 180.0,
                "RX": 80.0,
                "PROCEDURE": 1500.0,
            },
        )
    }


class MainModel(BaseModel):
    """Complete PawSecure state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Workspace clock as an ISO 8601 UTC instant; the runtime advances it.",
    )
    policies: Dict[str, Policy] = Field(
        default_factory=_default_policies,
        description="Policy authority records keyed by policy_id.",
    )
    claim_revisions: Dict[str, ReceivedClaimRevision] = Field(
        default_factory=dict,
        description="Received claim revisions keyed by '<claim_id>#<revision>'.",
    )
    claim_decisions: Dict[str, ClaimDecisionRevision] = Field(
        default_factory=dict,
        description="Exported decision revisions keyed by '<decision_id>#<revision>'.",
    )


DATABASE_SCHEMA = [
    WaitingPeriods,
    ServiceLine,
    Policy,
    ReceivedClaimRevision,
    ClaimDecisionRevision,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/policies"],
    "advance": [],
    "protected": [
        "/policies/*/policy_id",
        "/policies/*/insurer_id",
        "/policies/*/owner_id",
        "/policies/*/patient_id",
    ],
    "collections": {"/policies": {"key": "policy_id"}},
}


# --------------------------------------------------------------------------- #
# Authoring validation
# --------------------------------------------------------------------------- #


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate PawSecure domain invariants for an authored seed/advance state.

    Checks reference-record keying, policy term plausibility, claim revision chains,
    service-line totals and decision/claim links. It never mutates its inputs.
    """
    policies = after.get("policies") or {}
    for key, policy in policies.items():
        policy_id = policy.get("policy_id")
        if key != policy_id:
            raise ValueError(
                f"policies[{key!r}] must be keyed by its policy_id; expected {policy_id!r}"
            )
        covered = policy.get("covered_service_codes") or []
        if not covered:
            raise ValueError(
                f"policy {policy_id} must declare at least one covered service code from {SERVICE_CODES}"
            )
        for code in (policy.get("service_code_caps") or {}):
            if code not in covered:
                raise ValueError(
                    f"policy {policy_id} service_code_caps has unknown service_code {code!r}; allowed {sorted(covered)}"
                )
        start = date.fromisoformat(policy["term_start_date"])
        end = date.fromisoformat(policy["term_end_date"])
        if start > end:
            raise ValueError(
                f"policy {policy_id} term_start_date {start.isoformat()} must not be after term_end_date {end.isoformat()}"
            )

    claims = after.get("claim_revisions") or {}
    by_claim: Dict[str, List[dict]] = {}
    for key, claim in claims.items():
        claim_id = claim.get("claim_id")
        revision = claim.get("revision")
        expected_key = f"{claim_id}#{revision}"
        if key != expected_key:
            raise ValueError(
                f"claim_revisions[{key!r}] must be keyed as '<claim_id>#<revision>'; expected {expected_key!r}"
            )
        if claim.get("currency") != "USD":
            raise ValueError(
                f"claim {claim_id} revision {revision} currency must be USD; got {claim.get('currency')!r}"
            )
        status = claim.get("status")
        if status not in CLAIM_STATUSES:
            raise ValueError(
                f"claim {claim_id} revision {revision} status must be one of {CLAIM_STATUSES}; got {status!r}"
            )
        lines = claim.get("service_lines") or []
        if not lines:
            raise ValueError(
                f"claim {claim_id} revision {revision} must carry at least one service line"
            )
        total = Decimal("0")
        for index, line in enumerate(lines):
            code = line.get("service_code")
            if code not in SERVICE_CODES:
                raise ValueError(
                    f"claim {claim_id} revision {revision} service_lines[{index}].service_code must be one of {SERVICE_CODES}; got {code!r}"
                )
            amount = _dec(line.get("amount"))
            if amount <= 0:
                raise ValueError(
                    f"claim {claim_id} revision {revision} service_lines[{index}].amount must be positive; got {line.get('amount')!r}"
                )
            total += amount
        stated = _dec(claim.get("total_amount"))
        if abs(total - stated) > _CENT:
            raise ValueError(
                f"claim {claim_id} revision {revision} total_amount must equal the service line sum {total}; got {stated}"
            )
        by_claim.setdefault(claim_id, []).append(claim)

    for claim_id, revisions in by_claim.items():
        revisions.sort(key=lambda row: row["revision"])
        for index, claim in enumerate(revisions):
            revision = claim["revision"]
            expected_supersedes = None if revision == 1 else revision - 1
            if claim.get("supersedes_revision") != expected_supersedes:
                raise ValueError(
                    f"claim {claim_id} revision {revision} supersedes_revision must be {expected_supersedes}; got {claim.get('supersedes_revision')!r}"
                )
            if revision != index + 1:
                raise ValueError(
                    f"claim {claim_id} revisions must be contiguous from 1; found revision {revision} in position {index + 1}"
                )
        withdrawn = [row for row in revisions if row["status"] == "WITHDRAWN"]
        if withdrawn:
            first_withdrawal = withdrawn[0]["revision"]
            if first_withdrawal == 1:
                raise ValueError(
                    f"claim {claim_id} withdrawal must be a correction (revision > 1), never revision 1"
                )
            if revisions[-1]["revision"] != first_withdrawal:
                raise ValueError(
                    f"claim {claim_id} was withdrawn at revision {first_withdrawal}; revision {revisions[-1]['revision']} is not accepted after a withdrawal"
                )

    decisions = after.get("claim_decisions") or {}
    for key, decision in decisions.items():
        decision_id = decision.get("decision_id")
        revision = decision.get("revision")
        expected_key = f"{decision_id}#{revision}"
        if key != expected_key:
            raise ValueError(
                f"claim_decisions[{key!r}] must be keyed as '<decision_id>#<revision>'; expected {expected_key!r}"
            )
        expected_supersedes = None if revision == 1 else revision - 1
        if decision.get("supersedes_revision") != expected_supersedes:
            raise ValueError(
                f"decision {decision_id} revision {revision} supersedes_revision must be {expected_supersedes}; got {decision.get('supersedes_revision')!r}"
            )
        if decision.get("status") not in DECISION_STATUSES:
            raise ValueError(
                f"decision {decision_id} revision {revision} status must be one of {DECISION_STATUSES}; got {decision.get('status')!r}"
            )
        if decision.get("currency") != "USD":
            raise ValueError(
                f"decision {decision_id} revision {revision} currency must be USD; got {decision.get('currency')!r}"
            )
        claim_key = f"{decision.get('claim_id')}#{decision.get('claim_revision')}"
        target = claims.get(claim_key)
        if target is None:
            raise ValueError(
                f"decision {decision_id} revision {revision} names claim revision {claim_key}, which has not been received"
            )
        if decision.get("policy_id") != target.get("policy_id"):
            raise ValueError(
                f"decision {decision_id} revision {revision} policy_id must match claim {claim_key} policy_id {target.get('policy_id')!r}; got {decision.get('policy_id')!r}"
            )
        for amount_field in ("approved_amount", "deductible_applied"):
            if _dec(decision.get(amount_field)) < 0:
                raise ValueError(
                    f"decision {decision_id} revision {revision} {amount_field} must not be negative; got {decision.get(amount_field)!r}"
                )

    if mode == "advance":
        before_claims = before.get("claim_revisions") or {}
        for key, claim in claims.items():
            previous = before_claims.get(key)
            if previous is None:
                continue
            for field in CLAIM_WIRE_FIELDS:
                if previous.get(field) != claim.get(field):
                    raise ValueError(
                        f"received claim revision {key} field {field} is immutable; a correction must arrive as revision {claim.get('revision') + 1} naming supersedes_revision {claim.get('revision')}"
                    )
        before_decisions = before.get("claim_decisions") or {}
        for key, decision in decisions.items():
            previous = before_decisions.get(key)
            if previous is None:
                continue
            for field in DECISION_WIRE_FIELDS:
                if previous.get(field) != decision.get(field):
                    raise ValueError(
                        f"exported decision revision {key} field {field} is immutable; a correction must be exported as revision {decision.get('revision') + 1}"
                    )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


def advance(state: dict, new_time: str) -> dict:
    """Apply the runtime clock advance.

    PawSecure has no automatic time-driven record transitions: only the workspace clock
    moves, and adjudication effects are applied by explicit tool calls.
    """
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


class PawSecure:
    """Claims-adjuster workspace of PawSecure Pet Insurance (INS-207), Denver."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------- #

    def _claim_key(self, claim_id: str, revision: int) -> str:
        return f"{claim_id}#{revision}"

    def _decision_key(self, decision_id: str, revision: int) -> str:
        return f"{decision_id}#{revision}"

    def _revisions_of(self, claim_id: str) -> List[ReceivedClaimRevision]:
        rows = [
            row
            for row in self.config.claim_revisions.values()
            if row.claim_id == claim_id
        ]
        rows.sort(key=lambda row: row.revision)
        return rows

    def _thread_revisions(self, decision_id: str) -> List[ClaimDecisionRevision]:
        rows = [
            row
            for row in self.config.claim_decisions.values()
            if row.decision_id == decision_id
        ]
        rows.sort(key=lambda row: row.revision)
        return rows

    def _refresh_flags(self) -> None:
        """Recompute every derived currentness/staleness flag from the stored records."""
        cfg = self.config
        by_claim: Dict[str, List[ReceivedClaimRevision]] = {}
        for revision in cfg.claim_revisions.values():
            by_claim.setdefault(revision.claim_id, []).append(revision)

        controlling: Dict[str, ReceivedClaimRevision] = {}
        terminal: Dict[str, ReceivedClaimRevision] = {}
        for claim_id, revisions in by_claim.items():
            revisions.sort(key=lambda row: row.revision)
            latest = revisions[-1]
            if latest.status == "WITHDRAWN":
                terminal[claim_id] = latest
            else:
                controlling[claim_id] = latest

        thread_max: Dict[str, int] = {}
        for decision in cfg.claim_decisions.values():
            thread_max[decision.decision_id] = max(
                thread_max.get(decision.decision_id, 0), decision.revision
            )

        named: Dict[str, List[str]] = {}
        for decision in cfg.claim_decisions.values():
            key = self._claim_key(decision.claim_id, decision.claim_revision)
            ids = named.setdefault(key, [])
            if decision.decision_id not in ids:
                ids.append(decision.decision_id)

        for key, revision in cfg.claim_revisions.items():
            revision.decision_ids = sorted(named.get(key, []))

        decided_keys: List[str] = []
        for decision in cfg.claim_decisions.values():
            decision.superseded = decision.revision < thread_max.get(
                decision.decision_id, decision.revision
            )
            target = cfg.claim_revisions.get(
                self._claim_key(decision.claim_id, decision.claim_revision)
            )
            controller = controlling.get(decision.claim_id)
            decision.stale_upstream = (
                target is None
                or controller is None
                or target.revision != controller.revision
            )
            decision.current = (not decision.superseded) and (
                not decision.stale_upstream
            )
            decision.counted_in_policy_usage = decision.current
            if decision.current:
                decided_keys.append(
                    self._claim_key(decision.claim_id, decision.claim_revision)
                )

        for key, revision in cfg.claim_revisions.items():
            revision.current = controlling.get(revision.claim_id) is revision
            revision.terminal = terminal.get(revision.claim_id) is revision
            if revision.terminal:
                revision.adjudication_state = "CLOSED"
            elif revision.current:
                if revision.status != "SUBMITTED":
                    revision.adjudication_state = "NOT_ACTIONABLE"
                elif key in decided_keys:
                    revision.adjudication_state = "DECIDED"
                else:
                    revision.adjudication_state = "UNREVIEWED"
            else:
                revision.adjudication_state = (
                    "STALE" if revision.decision_ids else "NOT_ACTIONABLE"
                )

    def _usage(
        self,
        policy: Policy,
        term_start: date,
        term_end: date,
        exclude_decision_ids: Optional[List[str]] = None,
    ):
        """Recompute deductible and annual-limit usage from current decisions."""
        excluded = set(exclude_decision_ids or [])
        deductible_used = Decimal("0")
        limit_used = Decimal("0")
        for decision in self.config.claim_decisions.values():
            if not decision.counted_in_policy_usage:
                continue
            if decision.decision_id in excluded:
                continue
            if decision.policy_id != policy.policy_id:
                continue
            claim = self.config.claim_revisions.get(
                self._claim_key(decision.claim_id, decision.claim_revision)
            )
            if claim is None:
                continue
            try:
                service_day = date.fromisoformat(claim.service_date)
            except ValueError:
                continue
            if term_start <= service_day <= term_end:
                deductible_used += _dec(decision.deductible_applied)
                limit_used += _dec(decision.approved_amount)
        return deductible_used, limit_used

    def _adjudicate(
        self,
        claim: ReceivedClaimRevision,
        exclude_decision_ids: Optional[List[str]] = None,
    ) -> dict:
        """Apply policy eligibility, R&C, deductible, reimbursement and limit rules."""
        policy = self.config.policies.get(claim.policy_id)
        service_day = _parse_date(claim.service_date)

        caps = policy.service_code_caps if policy is not None else {}
        covered = policy.covered_service_codes if policy is not None else []
        line_calculations: List[dict] = []
        allowed_total = Decimal("0")
        for line in claim.service_lines:
            billed = _dec(line.amount)
            if policy is not None and line.service_code in covered:
                cap = _dec(caps.get(line.service_code, 0))
                allowed = min(billed, cap)
            else:
                cap = Decimal("0")
                allowed = Decimal("0")
            allowed_total += allowed
            line_calculations.append(
                {
                    "service_code": line.service_code,
                    "billed_amount": billed,
                    "r_and_c_cap": cap,
                    "allowed_amount": allowed,
                }
            )

        denial_reason: Optional[str] = None
        term_start: Optional[date] = None
        term_end: Optional[date] = None
        if policy is None:
            denial_reason = "Denied: policy not found"
        elif policy.status != "ACTIVE":
            denial_reason = "Denied: policy not active on service date"
        elif (
            claim.patient_id != policy.patient_id
            or claim.owner_id != policy.owner_id
        ):
            denial_reason = "Denied: patient/policy mismatch"
        else:
            term_start = date.fromisoformat(policy.term_start_date)
            term_end = date.fromisoformat(policy.term_end_date)
            if service_day < term_start or service_day > term_end:
                denial_reason = "Denied: service date outside policy term"
            else:
                periods = policy.waiting_periods
                wait_days = max(
                    periods.accident_days,
                    periods.illness_days,
                    periods.orthopedic_days,
                )
                ready_on = term_start + timedelta(days=wait_days)
                if service_day < ready_on:
                    denial_reason = (
                        "Denied: service date within policy waiting period"
                    )
                else:
                    submitted_day = _denver_date(
                        _parse_instant(claim.submitted_at, "submitted_at")
                    )
                    if (submitted_day - service_day).days > policy.filing_limit_days:
                        denial_reason = (
                            f"Denied: claim submitted after {policy.filing_limit_days}-day filing limit"
                        )

        remaining_deductible = Decimal("0")
        remaining_limit = Decimal("0")
        if policy is not None and term_start is not None and term_end is not None:
            deductible_used, limit_used = self._usage(
                policy, term_start, term_end, exclude_decision_ids
            )
            remaining_deductible = max(
                Decimal("0"), _dec(policy.annual_deductible) - deductible_used
            )
            remaining_limit = max(
                Decimal("0"), _dec(policy.annual_limit) - limit_used
            )

        if denial_reason is not None:
            return {
                "eligible": False,
                "line_calculations": line_calculations,
                "allowed_total": allowed_total,
                "remaining_deductible_before": remaining_deductible,
                "deductible_applied": Decimal("0"),
                "post_deductible": Decimal("0"),
                "calculated": Decimal("0"),
                "remaining_annual_limit_before": remaining_limit,
                "approved_amount": Decimal("0"),
                "status": "DENIED",
                "reason": denial_reason,
            }

        deductible_applied = min(remaining_deductible, allowed_total)
        post_deductible = allowed_total - deductible_applied
        calculated = (
            post_deductible
            * _dec(policy.reimbursement_percentage)
            / Decimal("100")
        ).quantize(_CENT, rounding=ROUND_HALF_UP)
        limit_capped = calculated > remaining_limit
        approved_amount = min(calculated, remaining_limit).quantize(
            _CENT, rounding=ROUND_HALF_UP
        )

        if approved_amount <= 0:
            status = "DENIED"
            if allowed_total > 0 and post_deductible <= 0:
                reason = "Denied: applied to annual deductible"
            elif limit_capped or (calculated > 0 and remaining_limit <= 0):
                reason = "Denied: annual limit exhausted"
            else:
                reason = "Denied: no covered services"
        else:
            fully_allowed = allowed_total == _dec(claim.total_amount)
            if fully_allowed and not limit_capped:
                status = "APPROVED"
                reason = (
                    "Covered accident and illness benefits after deductible"
                    if deductible_applied > 0
                    else "Covered accident and illness benefits"
                )
            else:
                status = "PARTIAL"
                reason = (
                    "Partially covered: annual benefit limit applied"
                    if limit_capped
                    else "Partially covered: reasonable and customary limit applied"
                )

        return {
            "eligible": True,
            "line_calculations": line_calculations,
            "allowed_total": allowed_total,
            "remaining_deductible_before": remaining_deductible,
            "deductible_applied": deductible_applied,
            "post_deductible": post_deductible,
            "calculated": calculated,
            "remaining_annual_limit_before": remaining_limit,
            "approved_amount": approved_amount,
            "status": status,
            "reason": reason,
        }

    # -- tools -------------------------------------------------------------- #

    @tool
    def import_claim(
        self,
        claim_id: str,
        revision: int,
        supersedes_revision: Optional[int],
        status: str,
        policy_id: str,
        patient_id: str,
        patient_name: str,
        owner_id: str,
        provider_id: str,
        provider_name: str,
        service_date: str,
        service_lines: list,
        total_amount: float,
        currency: str,
        submitted_at: str,
    ) -> dict:
        """Store one complete versioned claim wire received from Cascade Animal Hospital.

        The claim revision is preserved verbatim and becomes the controlling revision for its
        claim_id, superseding lower revisions and making decisions that name them stale. A
        WITHDRAWN revision must be a correction (revision > 1) and is terminal. Structural,
        revision-chain and temporal defects are refused with no write; an unknown policy or a
        patient/owner mismatch is stored and adjudicated later as a denial.

        Args:
            claim_id: Stable claim business identifier from the Cascade wire (for example CLM-2026-0034); revisions group under it.
            revision: Integer >= 1; the original claim is revision 1 and each correction increments by exactly one.
            supersedes_revision: Immediate predecessor revision, or null for an original revision; revision 1 must be null and revision N > 1 must be N-1.
            status: Wire claim status, one of DRAFT, SUBMITTED, APPROVED, PARTIAL, DENIED, WITHDRAWN. Only SUBMITTED can be adjudicated.
            policy_id: Policy identifier exactly as received; an unknown policy is stored and later denied, never refused here.
            patient_id: Patient identifier from the wire; compared with the policy only during adjudication.
            patient_name: Patient name from the wire, preserved verbatim.
            owner_id: Policy-holder identifier from the wire; compared with the policy only during adjudication.
            provider_id: Provider organization identifier from the wire (for example SP-002).
            provider_name: Provider name from the wire, preserved verbatim.
            service_date: Service calendar date in America/Denver as YYYY-MM-DD; must not be after the America/Denver date of submitted_at.
            service_lines: Non-empty list of objects with keys service_code (EXAM, LAB, RX or PROCEDURE), description (string) and amount (positive USD number with at most two decimals).
            total_amount: Billed total in USD with at most two decimals; must equal the sum of the service-line amounts within 0.01.
            currency: Wire currency; must be USD.
            submitted_at: ISO 8601 UTC submission timestamp; must not be after the workspace current_time nor before the predecessor revision's submitted_at.

        Returns:
            The stored wire with the local overlay received_at, current, terminal, adjudication_state and decision_ids, or an error envelope with code, message and field and no state change.
        """
        try:
            claim_id = _require_text(claim_id, "claim_id", "invalid_claim_id").strip()
            revision = _as_int(revision, "revision", "invalid_revision_chain")
            if revision < 1:
                raise _Refusal(
                    "invalid_revision_chain",
                    f"revision must be an integer >= 1; received {revision}",
                    "revision",
                )
            if supersedes_revision is not None:
                supersedes_revision = _as_int(
                    supersedes_revision, "supersedes_revision", "invalid_revision_chain"
                )
            if not isinstance(status, str) or status not in CLAIM_STATUSES:
                raise _Refusal(
                    "invalid_status",
                    f"status must be one of {CLAIM_STATUSES}; received {status!r}",
                    "status",
                )
            policy_id = _require_text(policy_id, "policy_id")
            patient_id = _require_text(patient_id, "patient_id")
            patient_name = _require_text(patient_name, "patient_name")
            owner_id = _require_text(owner_id, "owner_id")
            provider_id = _require_text(provider_id, "provider_id")
            provider_name = _require_text(provider_name, "provider_name")
            if not isinstance(currency, str) or currency != "USD":
                raise _Refusal(
                    "invalid_currency",
                    f"currency must be USD; received {currency!r}",
                    "currency",
                )

            if not isinstance(service_lines, list) or not service_lines:
                raise _Refusal(
                    "service_lines_required",
                    "service_lines must be a non-empty list of {service_code, description, amount} objects.",
                    "service_lines",
                )
            parsed_lines: List[ServiceLine] = []
            for index, raw in enumerate(service_lines):
                if not isinstance(raw, dict):
                    raise _Refusal(
                        "invalid_service_line",
                        f"service_lines[{index}] must be an object with service_code, description and amount.",
                        f"service_lines[{index}]",
                    )
                code = raw.get("service_code")
                if not isinstance(code, str) or code not in SERVICE_CODES:
                    raise _Refusal(
                        "invalid_service_code",
                        f"service_lines[{index}].service_code must be one of {SERVICE_CODES}; received {code!r}",
                        f"service_lines[{index}].service_code",
                    )
                description = raw.get("description")
                if not isinstance(description, str) or not description.strip():
                    raise _Refusal(
                        "invalid_service_line",
                        f"service_lines[{index}].description must be a non-empty string; received {description!r}",
                        f"service_lines[{index}].description",
                    )
                amount = _as_money(
                    raw.get("amount"),
                    f"service_lines[{index}].amount",
                    "invalid_service_line_amount",
                )
                parsed_lines.append(
                    ServiceLine(
                        service_code=code,
                        description=description,
                        amount=_money(amount),
                    )
                )
            total = _as_money(total_amount, "total_amount", "invalid_total_amount")
            line_sum = sum((_dec(line.amount) for line in parsed_lines), Decimal("0"))
            if abs(line_sum - total) > _CENT:
                raise _Refusal(
                    "total_amount_mismatch",
                    f"total_amount {_money(total)} must equal the sum of service line amounts {_money(line_sum)} within 0.01.",
                    "total_amount",
                )

            submitted_dt = _parse_instant(
                submitted_at, "submitted_at", "invalid_submitted_at"
            )
            now_dt = _parse_instant(self.config.current_time, "current_time")
            if submitted_dt > now_dt:
                raise _Refusal(
                    "submitted_at_in_future",
                    f"submitted_at {submitted_at!r} is after the workspace current time {self.config.current_time!r}.",
                    "submitted_at",
                )
            service_day = _parse_date(service_date, "service_date", "invalid_service_date")
            submission_day = _denver_date(submitted_dt)
            if service_day > submission_day:
                raise _Refusal(
                    "service_date_after_submission",
                    f"service_date {service_day.isoformat()} is after the America/Denver submission date {submission_day.isoformat()}.",
                    "service_date",
                )

            key = self._claim_key(claim_id, revision)
            existing = self._revisions_of(claim_id)
            incoming = {
                "claim_id": claim_id,
                "revision": revision,
                "supersedes_revision": supersedes_revision,
                "status": status,
                "policy_id": policy_id,
                "patient_id": patient_id,
                "patient_name": patient_name,
                "owner_id": owner_id,
                "provider_id": provider_id,
                "provider_name": provider_name,
                "service_date": service_day.isoformat(),
                "service_lines": [
                    {
                        "service_code": line.service_code,
                        "description": line.description,
                        "amount": line.amount,
                    }
                    for line in parsed_lines
                ],
                "total_amount": _money(total),
                "currency": "USD",
                "submitted_at": submitted_at.strip(),
            }

            stored = self.config.claim_revisions.get(key)
            if stored is not None:
                if stored.wire() == incoming:
                    raise _Refusal(
                        "duplicate_claim_revision",
                        f"Claim revision {claim_id} revision {revision} has already been received.",
                        "revision",
                    )
                next_revision = max(row.revision for row in existing) + 1
                raise _Refusal(
                    "conflicting_claim_revision",
                    f"Claim revision {claim_id} revision {revision} was already received with different values; a correction must use revision {next_revision} naming supersedes_revision {next_revision - 1}.",
                    "revision",
                )

            withdrawn = [row for row in existing if row.status == "WITHDRAWN"]
            if withdrawn:
                raise _Refusal(
                    "claim_withdrawn",
                    f"Claim {claim_id} was withdrawn at revision {withdrawn[0].revision}; no further revision or decision is accepted for it.",
                    "claim_id",
                )

            if status == "WITHDRAWN" and revision == 1:
                raise _Refusal(
                    "invalid_revision_chain",
                    f"A WITHDRAWN claim must be sent as a correction (revision > 1) of claim {claim_id}; revision 1 cannot be WITHDRAWN.",
                    "status",
                )

            received_revisions = [row.revision for row in existing]
            if revision == 1:
                if supersedes_revision is not None:
                    raise _Refusal(
                        "invalid_revision_chain",
                        f"revision 1 is the original claim, so supersedes_revision must be null; received {supersedes_revision}.",
                        "supersedes_revision",
                    )
                if existing:
                    raise _Refusal(
                        "invalid_revision_chain",
                        f"claim {claim_id} already has revision {max(received_revisions)}; revision 1 can only be received once.",
                        "revision",
                    )
            else:
                if supersedes_revision != revision - 1:
                    raise _Refusal(
                        "invalid_revision_chain",
                        f"revision {revision} must name supersedes_revision {revision - 1}; received {supersedes_revision}.",
                        "supersedes_revision",
                    )
                if revision - 1 not in received_revisions:
                    raise _Refusal(
                        "invalid_revision_chain",
                        f"revision {revision} supersedes revision {revision - 1}, which has not been received for claim {claim_id}.",
                        "supersedes_revision",
                    )
                highest = max(received_revisions)
                if revision != highest + 1:
                    raise _Refusal(
                        "invalid_revision_chain",
                        f"revision {revision} leaves a gap in claim {claim_id}; the next accepted revision is {highest + 1} naming supersedes_revision {highest}.",
                        "revision",
                    )
                prior = self.config.claim_revisions[
                    self._claim_key(claim_id, revision - 1)
                ]
                if submitted_dt < _parse_instant(prior.submitted_at, "submitted_at"):
                    raise _Refusal(
                        "submitted_at_out_of_order",
                        f"submitted_at {incoming['submitted_at']!r} precedes revision {revision - 1} submitted_at {prior.submitted_at!r}; a correction cannot be submitted earlier than its predecessor.",
                        "submitted_at",
                    )

            record = ReceivedClaimRevision(
                claim_id=claim_id,
                revision=revision,
                supersedes_revision=supersedes_revision,
                status=status,
                policy_id=policy_id,
                patient_id=patient_id,
                patient_name=patient_name,
                owner_id=owner_id,
                provider_id=provider_id,
                provider_name=provider_name,
                service_date=service_day.isoformat(),
                service_lines=parsed_lines,
                total_amount=_money(total),
                currency="USD",
                submitted_at=incoming["submitted_at"],
                received_at=self.config.current_time,
                current=False,
                terminal=False,
                adjudication_state="NOT_ACTIONABLE",
                decision_ids=[],
            )
            self.config.claim_revisions[key] = record
            self._refresh_flags()
            return record.public_row()
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def read_claims(
        self,
        claim_id: Optional[str] = None,
        policy_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        status: Optional[str] = None,
        submitted_from: Optional[str] = None,
        submitted_to: Optional[str] = None,
        include_history: bool = False,
    ) -> dict:
        """List received claim revisions with their local adjudication state.

        Filters combine with AND. By default one controlling revision is returned per claim:
        the WITHDRAWN revision if the claim is terminal, otherwise the highest received
        revision. Nothing is written.

        Args:
            claim_id: Optional exact claim business identifier filter.
            policy_id: Optional exact policy identifier filter.
            patient_id: Optional exact patient identifier filter.
            status: Optional claim status filter, one of DRAFT, SUBMITTED, APPROVED, PARTIAL, DENIED, WITHDRAWN.
            submitted_from: Optional inclusive lower bound on submitted_at as an ISO 8601 UTC timestamp.
            submitted_to: Optional inclusive upper bound on submitted_at as an ISO 8601 UTC timestamp.
            include_history: When true every received revision is returned; when false only the controlling revision per claim. Default false.

        Returns:
            An object with a claims array, newest last, each row carrying every received wire field plus received_at, current, terminal, adjudication_state and decision_ids; unknown filters yield an empty array.
        """
        try:
            if include_history is not None and not isinstance(include_history, bool):
                raise _Refusal(
                    "invalid_argument",
                    f"include_history must be a boolean; received {include_history!r}",
                    "include_history",
                )
            for name, value in (
                ("claim_id", claim_id),
                ("policy_id", policy_id),
                ("patient_id", patient_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal(
                        "invalid_argument",
                        f"{name} must be a string; received {value!r}",
                        name,
                    )
            if status is not None:
                if not isinstance(status, str) or status not in CLAIM_STATUSES:
                    raise _Refusal(
                        "invalid_status",
                        f"status must be one of {CLAIM_STATUSES}; received {status!r}",
                        "status",
                    )
            lower = (
                _parse_instant(submitted_from, "submitted_from")
                if submitted_from is not None
                else None
            )
            upper = (
                _parse_instant(submitted_to, "submitted_to")
                if submitted_to is not None
                else None
            )

            rows: List[ReceivedClaimRevision]
            if include_history:
                rows = list(self.config.claim_revisions.values())
            else:
                rows = []
                for cid in {row.claim_id for row in self.config.claim_revisions.values()}:
                    revisions = self._revisions_of(cid)
                    rows.append(revisions[-1])
            rows.sort(key=lambda row: (row.claim_id, row.revision))

            selected: List[ReceivedClaimRevision] = []
            for row in rows:
                if claim_id is not None and row.claim_id != claim_id:
                    continue
                if policy_id is not None and row.policy_id != policy_id:
                    continue
                if patient_id is not None and row.patient_id != patient_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if lower is not None or upper is not None:
                    submitted = _parse_instant(row.submitted_at, "submitted_at")
                    if lower is not None and submitted < lower:
                        continue
                    if upper is not None and submitted > upper:
                        continue
                selected.append(row)
            return {"claims": [row.public_row() for row in selected]}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def read_policy(self, policy_id: str, service_date: str) -> dict:
        """Return policy terms and derived benefit usage for the term containing a service date.

        Usage sums deductible_applied and approved_amount from current decision revisions only;
        superseded, stale and withdrawn-claim decisions are excluded. When the service date falls
        outside the policy term, in_term is false and every usage amount is 0.0. Nothing is written.

        Args:
            policy_id: Policy business identifier to read, for example POL-2026-7781.
            service_date: Calendar date in America/Denver as YYYY-MM-DD used to select the term and compute usage.

        Returns:
            The policy record with waiting periods, covered service codes, R&C caps, the echoed service_date, an in_term flag and a usage object with deductible_used, deductible_remaining, annual_limit_used and annual_limit_remaining.
        """
        try:
            policy_id = _require_text(policy_id, "policy_id")
            policy = self.config.policies.get(policy_id)
            if policy is None:
                raise _Refusal(
                    "policy_not_found",
                    f"Policy {policy_id!r} is not held by PawSecure; available policies are {sorted(self.config.policies)}.",
                    "policy_id",
                )
            service_day = _parse_date(service_date, "service_date")
            term_start = date.fromisoformat(policy.term_start_date)
            term_end = date.fromisoformat(policy.term_end_date)
            in_term = term_start <= service_day <= term_end
            deductible_used = Decimal("0")
            limit_used = Decimal("0")
            deductible_remaining = Decimal("0")
            limit_remaining = Decimal("0")
            if in_term:
                deductible_used, limit_used = self._usage(policy, term_start, term_end)
                deductible_remaining = max(
                    Decimal("0"), _dec(policy.annual_deductible) - deductible_used
                )
                limit_remaining = max(
                    Decimal("0"), _dec(policy.annual_limit) - limit_used
                )
            return {
                "policy_id": policy.policy_id,
                "insurer_id": policy.insurer_id,
                "insurer_name": policy.insurer_name,
                "owner_id": policy.owner_id,
                "owner_name": policy.owner_name,
                "patient_id": policy.patient_id,
                "patient_name": policy.patient_name,
                "status": policy.status,
                "term_start_date": policy.term_start_date,
                "term_end_date": policy.term_end_date,
                "continuous_coverage_since": policy.continuous_coverage_since,
                "annual_deductible": float(policy.annual_deductible),
                "reimbursement_percentage": float(policy.reimbursement_percentage),
                "annual_limit": float(policy.annual_limit),
                "filing_limit_days": int(policy.filing_limit_days),
                "waiting_periods": policy.waiting_periods.model_dump(),
                "covered_service_codes": list(policy.covered_service_codes),
                "service_code_caps": {
                    code: float(policy.service_code_caps[code])
                    for code in SERVICE_CODES
                    if code in policy.service_code_caps
                },
                "service_date": service_day.isoformat(),
                "in_term": in_term,
                "usage": {
                    "deductible_used": _money(deductible_used),
                    "deductible_remaining": _money(deductible_remaining),
                    "annual_limit_used": _money(limit_used),
                    "annual_limit_remaining": _money(limit_remaining),
                },
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def preview_claim_decision(self, claim_id: str, claim_revision: int) -> dict:
        """Calculate, without writing, the decision PawSecure would export for a claim revision.

        The claim revision must be the current controlling SUBMITTED revision of a claim that is
        not withdrawn. The preview uses exactly the export rules and excludes the claim's own
        existing decision thread from policy usage, so it mirrors a correction. Nothing is written.

        Args:
            claim_id: Claim business identifier of the received claim.
            claim_revision: Exact received claim revision to preview; must be the current controlling SUBMITTED revision.

        Returns:
            An object with eligible, per-line billed/R&C/allowed amounts, allowed_total, remaining_deductible_before, deductible_applied, post_deductible, calculated, remaining_annual_limit_before, approved_amount, status and reason.
        """
        try:
            claim_id = _require_text(claim_id, "claim_id")
            claim_revision = _as_int(claim_revision, "claim_revision", "invalid_argument")
            revisions = self._revisions_of(claim_id)
            if not revisions:
                raise _Refusal(
                    "claim_not_found",
                    f"Claim {claim_id!r} has not been received; import the Cascade claim wire first.",
                    "claim_id",
                )
            if any(row.status == "WITHDRAWN" for row in revisions):
                raise _Refusal(
                    "claim_withdrawn",
                    f"Claim {claim_id} is withdrawn and cannot be adjudicated.",
                    "claim_id",
                )
            claim = self.config.claim_revisions.get(
                self._claim_key(claim_id, claim_revision)
            )
            if claim is None:
                raise _Refusal(
                    "claim_not_found",
                    f"Claim {claim_id} revision {claim_revision} has not been received; available revisions are {[row.revision for row in revisions]}.",
                    "claim_revision",
                )
            if revisions[-1].revision != claim_revision or claim.status != "SUBMITTED":
                raise _Refusal(
                    "claim_not_actionable",
                    f"Only the current SUBMITTED revision can be previewed; claim {claim_id} current revision is {revisions[-1].revision} with status {revisions[-1].status}.",
                    "claim_revision",
                )
            threads = sorted(
                {
                    decision.decision_id
                    for decision in self.config.claim_decisions.values()
                    if decision.claim_id == claim_id
                }
            )
            calculation = self._adjudicate(claim, exclude_decision_ids=threads)
            return {
                "claim_id": claim.claim_id,
                "claim_revision": claim.revision,
                "policy_id": claim.policy_id,
                "eligible": calculation["eligible"],
                "allowed_total": _money(calculation["allowed_total"]),
                "remaining_deductible_before": _money(
                    calculation["remaining_deductible_before"]
                ),
                "deductible_applied": _money(calculation["deductible_applied"]),
                "post_deductible": _money(calculation["post_deductible"]),
                "calculated": _money(calculation["calculated"]),
                "remaining_annual_limit_before": _money(
                    calculation["remaining_annual_limit_before"]
                ),
                "approved_amount": _money(calculation["approved_amount"]),
                "status": calculation["status"],
                "reason": calculation["reason"],
                "line_calculations": [
                    {
                        "service_code": line["service_code"],
                        "billed_amount": _money(line["billed_amount"]),
                        "r_and_c_cap": _money(line["r_and_c_cap"]),
                        "allowed_amount": _money(line["allowed_amount"]),
                    }
                    for line in calculation["line_calculations"]
                ],
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def export_claim_decision(
        self,
        claim_id: str,
        claim_revision: int,
        decision_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> dict:
        """Adjudicate one current SUBMITTED claim revision and export the versioned decision wire.

        Status, approved_amount and deductible_applied are always derived from the named claim
        revision's service lines and the policy R&C, deductible, reimbursement and annual-limit
        rules; a supplied reason is narrative only. Omit decision_id for a claim's first decision;
        supply the existing decision_id to correct it, which emits the next revision and supersedes
        the earlier one. An unchanged duplicate export is refused with no write.

        Args:
            claim_id: Claim business identifier of the received claim to adjudicate.
            claim_revision: Exact claim revision to name in the decision; must be the current controlling SUBMITTED revision.
            decision_id: Optional existing decision thread to correct; omit only when the claim has no decision thread yet.
            reason: Optional non-empty explanation stored verbatim in the wire; omitted means a canonical reason phrase.

        Returns:
            The exported decision wire (decision_id, revision, supersedes_revision, status, claim_id, claim_revision, policy_id, approved_amount, deductible_applied, currency, reason, decided_at), or an error envelope and no state change.
        """
        try:
            claim_id = _require_text(claim_id, "claim_id")
            claim_revision = _as_int(claim_revision, "claim_revision", "invalid_argument")
            if decision_id is not None:
                decision_id = _require_text(decision_id, "decision_id")

            revisions = self._revisions_of(claim_id)
            if not revisions:
                raise _Refusal(
                    "claim_not_found",
                    f"Claim {claim_id!r} has not been received; import the Cascade claim wire first.",
                    "claim_id",
                )
            withdrawn = [row for row in revisions if row.status == "WITHDRAWN"]
            if withdrawn:
                raise _Refusal(
                    "claim_withdrawn",
                    f"Claim {claim_id} was withdrawn at revision {withdrawn[0].revision}; no decision can be exported for it.",
                    "claim_id",
                )
            claim = self.config.claim_revisions.get(
                self._claim_key(claim_id, claim_revision)
            )
            if claim is None:
                raise _Refusal(
                    "claim_not_found",
                    f"Claim {claim_id} revision {claim_revision} has not been received; available revisions are {[row.revision for row in revisions]}.",
                    "claim_revision",
                )
            current = revisions[-1]
            if current.revision != claim_revision or claim.status != "SUBMITTED":
                raise _Refusal(
                    "claim_not_actionable",
                    f"Only the current SUBMITTED revision can be decided; claim {claim_id} current revision is {current.revision} with status {current.status}.",
                    "claim_revision",
                )

            claim_threads = sorted(
                {
                    decision.decision_id
                    for decision in self.config.claim_decisions.values()
                    if decision.claim_id == claim_id
                }
            )

            if decision_id is None:
                if claim_threads:
                    raise _Refusal(
                        "decision_id_required",
                        f"Claim {claim_id} already has decision thread {claim_threads}; supply that decision_id to correct it.",
                        "decision_id",
                    )
                base = (
                    "CLD-" + claim_id[4:]
                    if claim_id.startswith("CLM-")
                    else "CLD-" + claim_id
                )
                if any(
                    decision.decision_id == base
                    for decision in self.config.claim_decisions.values()
                ):
                    raise _Refusal(
                        "decision_id_unavailable",
                        f"Decision thread {base} already belongs to another claim; supply a decision_id instead.",
                        "decision_id",
                    )
                thread = base
                revision = 1
                supersedes = None
                exclude_ids: List[str] = []
            else:
                thread_rows = self._thread_revisions(decision_id)
                if not thread_rows:
                    raise _Refusal(
                        "decision_not_found",
                        f"Decision thread {decision_id!r} does not exist; omit decision_id to open a new thread for claim {claim_id}.",
                        "decision_id",
                    )
                if any(row.claim_id != claim_id for row in thread_rows):
                    raise _Refusal(
                        "decision_id_claim_mismatch",
                        f"Decision thread {decision_id} belongs to claim {thread_rows[0].claim_id}, not {claim_id}.",
                        "decision_id",
                    )
                latest = thread_rows[-1]
                thread = decision_id
                revision = latest.revision + 1
                supersedes = latest.revision
                exclude_ids = [decision_id]

            calculation = self._adjudicate(claim, exclude_decision_ids=exclude_ids)
            approved_amount = calculation["approved_amount"]
            deductible_applied = calculation["deductible_applied"]

            now_dt = _parse_instant(self.config.current_time, "current_time")
            submitted_dt = _parse_instant(claim.submitted_at, "submitted_at")
            if now_dt < submitted_dt:
                raise _Refusal(
                    "temporal_violation",
                    f"decided_at {self.config.current_time!r} must not precede the claim submitted_at {claim.submitted_at!r}.",
                    "decided_at",
                )
            if decision_id is not None:
                prior_dt = _parse_instant(thread_rows[-1].decided_at, "decided_at")
                if now_dt < prior_dt:
                    raise _Refusal(
                        "temporal_violation",
                        f"decided_at {self.config.current_time!r} must not precede the prior decision revision decided_at {thread_rows[-1].decided_at!r}.",
                        "decided_at",
                    )

            if reason is None:
                final_reason = calculation["reason"]
            else:
                if not isinstance(reason, str) or not reason.strip():
                    raise _Refusal(
                        "invalid_reason",
                        f"reason must be a non-empty string when supplied; received {reason!r}",
                        "reason",
                    )
                final_reason = reason

            if decision_id is not None:
                latest = thread_rows[-1]
                unchanged = (
                    latest.claim_revision == claim_revision
                    and latest.status == calculation["status"]
                    and _dec(latest.approved_amount) == approved_amount
                    and _dec(latest.deductible_applied) == deductible_applied
                    and latest.currency == "USD"
                    and latest.reason == final_reason
                )
                if unchanged:
                    raise _Refusal(
                        "duplicate_decision_export",
                        f"Decision {decision_id} revision {latest.revision} already records claim {claim_id} revision {claim_revision} with status {latest.status} and the same amounts and reason; change the reason or name a later claim revision to export revision {revision}.",
                        "reason",
                    )

            record = ClaimDecisionRevision(
                decision_id=thread,
                revision=revision,
                supersedes_revision=supersedes,
                status=calculation["status"],
                claim_id=claim_id,
                claim_revision=claim_revision,
                policy_id=claim.policy_id,
                approved_amount=_money(approved_amount),
                deductible_applied=_money(deductible_applied),
                currency="USD",
                reason=final_reason,
                decided_at=self.config.current_time,
                exported_at=self.config.current_time,
                current=False,
                superseded=False,
                stale_upstream=False,
                counted_in_policy_usage=False,
            )
            self.config.claim_decisions[
                self._decision_key(thread, revision)
            ] = record
            self._refresh_flags()
            return record.wire()
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def read_claim_decisions(
        self,
        decision_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        status: Optional[str] = None,
        decided_from: Optional[str] = None,
        decided_to: Optional[str] = None,
        include_history: bool = False,
    ) -> dict:
        """List exported decision revisions with all wire values and current/stale/usage flags.

        Filters combine with AND. By default only the latest revision of each decision thread is
        returned; the flags show whether that revision is current, superseded, stale against a
        later claim revision, and counted in policy usage. Nothing is written.

        Args:
            decision_id: Optional exact decision thread identifier filter.
            claim_id: Optional exact claim business identifier filter.
            status: Optional decision status filter, one of APPROVED, PARTIAL, DENIED.
            decided_from: Optional inclusive lower bound on decided_at as an ISO 8601 UTC timestamp.
            decided_to: Optional inclusive upper bound on decided_at as an ISO 8601 UTC timestamp.
            include_history: When true every decision revision is returned; when false only the latest revision per thread. Default false.

        Returns:
            An object with a decisions array, sorted by decision_id then revision, each row carrying every decision wire field plus exported_at, current, superseded, stale_upstream and counted_in_policy_usage; unknown filters yield an empty array.
        """
        try:
            if include_history is not None and not isinstance(include_history, bool):
                raise _Refusal(
                    "invalid_argument",
                    f"include_history must be a boolean; received {include_history!r}",
                    "include_history",
                )
            for name, value in (("decision_id", decision_id), ("claim_id", claim_id)):
                if value is not None and not isinstance(value, str):
                    raise _Refusal(
                        "invalid_argument",
                        f"{name} must be a string; received {value!r}",
                        name,
                    )
            if status is not None:
                if not isinstance(status, str) or status not in DECISION_STATUSES:
                    raise _Refusal(
                        "invalid_status",
                        f"status must be one of {DECISION_STATUSES}; received {status!r}",
                        "status",
                    )
            lower = (
                _parse_instant(decided_from, "decided_from")
                if decided_from is not None
                else None
            )
            upper = (
                _parse_instant(decided_to, "decided_to")
                if decided_to is not None
                else None
            )

            rows: List[ClaimDecisionRevision]
            if include_history:
                rows = list(self.config.claim_decisions.values())
            else:
                rows = []
                for thread in {
                    row.decision_id for row in self.config.claim_decisions.values()
                }:
                    rows.append(self._thread_revisions(thread)[-1])
            rows.sort(key=lambda row: (row.decision_id, row.revision))

            selected: List[ClaimDecisionRevision] = []
            for row in rows:
                if decision_id is not None and row.decision_id != decision_id:
                    continue
                if claim_id is not None and row.claim_id != claim_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if lower is not None or upper is not None:
                    decided = _parse_instant(row.decided_at, "decided_at")
                    if lower is not None and decided < lower:
                        continue
                    if upper is not None and decided > upper:
                        continue
                selected.append(row)
            return {"decisions": [row.public_row() for row in selected]}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def read_reference_data(self) -> dict:
        """Return the organization IDs, service-code catalog and closed status vocabularies.

        This is the discovery surface for interpreting received claims and decisions; the
        reasonable-and-customary caps come from the stored policy record. Nothing is written.

        Returns:
            An object with organizations (insurer INS-207 and provider SP-002), service_codes with covered flag and r_and_c_cap, plus the accepted claim_statuses and decision_statuses.
        """
        policy = self.config.policies.get("POL-2026-7781")
        caps = policy.service_code_caps if policy is not None else {}
        return {
            "organizations": [
                {
                    "organization_id": "INS-207",
                    "name": "PawSecure Pet Insurance",
                    "role": "insurer",
                },
                {
                    "organization_id": "SP-002",
                    "name": "Cascade Animal Hospital",
                    "role": "provider",
                },
            ],
            "service_codes": [
                {
                    "service_code": code,
                    "covered": True,
                    "r_and_c_cap": float(caps.get(code, 0.0)),
                }
                for code in SERVICE_CODES
            ],
            "claim_statuses": list(CLAIM_STATUSES),
            "decision_statuses": list(DECISION_STATUSES),
        }


TOOL_CLASS = PawSecure

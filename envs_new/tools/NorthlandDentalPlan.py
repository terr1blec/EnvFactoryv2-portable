"""Northland Dental Plan (PLAN-021) claim adjudication workspace.

Payer-side member of the TwinCitiesDental network.  Receives versioned dental claim
wires from Riverview Dental, adjudicates them against the PLAN-021 benefit grid and
exports versioned PAID/DENIED claim decisions.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Deterministic calendar helpers (America/Chicago, US DST rules)
# --------------------------------------------------------------------------------------

UTC = timezone.utc
_CLAIM_STATUSES = ("SUBMITTED", "CORRECTED", "WITHDRAWN")
_DECISION_STATUSES = ("PAID", "DENIED")
_REVERSAL_REASONS = ("CLAIM_WITHDRAWN", "CLAIM_CORRECTED", "DECISION_AMENDED", "DECISION_CORRECTION")


def _nth_sunday(year: int, month: int, n: int) -> date:
    """Date of the n-th Sunday of a month."""
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _chicago_dt(dt: datetime) -> datetime:
    """Convert a UTC instant to naive America/Chicago local time."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt = dt.astimezone(UTC)
    year = dt.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), datetime.min.time(), tzinfo=UTC) + timedelta(hours=8)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), datetime.min.time(), tzinfo=UTC) + timedelta(hours=7)
    offset_hours = -5 if dst_start <= dt < dst_end else -6
    return (dt + timedelta(hours=offset_hours)).replace(tzinfo=None)


def _parse_ts(value) -> Optional[datetime]:
    """Parse an ISO 8601 timestamp into an aware UTC datetime."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _parse_date(value) -> Optional[date]:
    """Parse a strict YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    try:
        return date(int(text[0:4]), int(text[5:7]), int(text[8:10]))
    except ValueError:
        return None


def _add_months(value: date, months: int) -> date:
    """Add calendar months, clamping the day to the target month end."""
    total = (value.year * 12 + (value.month - 1)) + months
    year, month = divmod(total, 12)
    month += 1
    if month == 12:
        last_day = 31
    else:
        nxt = date(year, month + 1, 1)
        last_day = (nxt - timedelta(days=1)).day
    return date(year, month, min(value.day, last_day))


def _due_date(received_at: str) -> str:
    """America/Chicago calendar date 30 days after a local receipt timestamp."""
    parsed = _parse_ts(received_at)
    if parsed is None:
        return ""
    return (_chicago_dt(parsed).date() + timedelta(days=30)).isoformat()


def _to_cents(value) -> int:
    """Convert a USD amount to integer cents, half-up."""
    return int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _from_cents(cents: int) -> float:
    """Convert integer cents to a JSON-compatible USD float."""
    return float(Decimal(int(cents)) / Decimal(100))


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


# --------------------------------------------------------------------------------------
# Static reference data
# --------------------------------------------------------------------------------------


class FeeScheduleEntry(BaseModel):
    procedure_code: str = Field(description="CDT procedure code, e.g. D2740.")
    description: str = Field(description="Human-readable procedure description.")
    allowed_amount_usd: float = Field(description="Contracted allowed amount in USD.")
    category: str = Field(description="Benefit category, e.g. MAJOR_RESTORATIVE.")


class CarcEntry(BaseModel):
    code: str = Field(description="X12 claim adjustment reason code.")
    description: str = Field(description="Abridged X12 description of the reason code.")
    group_code: Literal["CO", "PR", "OA", "PI"] = Field(description="X12 adjustment group code used locally.")


class GroupCodeEntry(BaseModel):
    code: Literal["CO", "PR", "OA", "PI"] = Field(description="X12 adjustment group code.")
    description: str = Field(description="Group code description.")


class PlanBenefitReference(BaseModel):
    plan_id: str = Field(default="PLAN-021", description="Payer plan ID.")
    plan_name: str = Field(default="Northland Dental Plan", description="Payer display name.")
    participating_practice_id: str = Field(default="PRAC-014", description="Participating practice ID.")
    site_id: str = Field(default="SITE-02", description="Participating practice site ID.")
    benefit_year: int = Field(default=2026, description="Calendar benefit year covered by this grid.")
    benefit_year_start: str = Field(default="2026-01-01", description="Benefit year start date.")
    benefit_year_end: str = Field(default="2026-12-31", description="Benefit year end date.")
    annual_maximum_usd: float = Field(default=2000.0, description="Annual maximum per patient_ref per benefit year.")
    deductible_usd: float = Field(default=50.0, description="Major-restorative deductible per patient_ref per benefit year.")
    coinsurance_patient_pct: float = Field(default=0.30, description="Patient coinsurance share for major restorative.")
    fee_schedule: List[FeeScheduleEntry] = Field(default_factory=list, description="Covered procedure fee schedule.")
    decision_window_days: int = Field(default=30, description="Clean-claim decision window in calendar days after receipt.")
    filing_limit_months: int = Field(default=6, description="Provider filing limit in calendar months after service date.")
    carc_catalog: List[CarcEntry] = Field(default_factory=list, description="Claim adjustment reason codes used locally.")
    group_codes: List[GroupCodeEntry] = Field(default_factory=list, description="X12 adjustment group codes.")


def _default_benefit_reference() -> PlanBenefitReference:
    return PlanBenefitReference(
        fee_schedule=[
            FeeScheduleEntry(
                procedure_code="D2740",
                description="porcelain/ceramic crown",
                allowed_amount_usd=980.0,
                category="MAJOR_RESTORATIVE",
            )
        ],
        carc_catalog=[
            CarcEntry(code="1", description="Deductible Amount", group_code="PR"),
            CarcEntry(code="2", description="Coinsurance Amount", group_code="PR"),
            CarcEntry(code="3", description="Co-payment Amount", group_code="PR"),
            CarcEntry(
                code="18",
                description="Exact duplicate claim/service (Use only with Group Code OA except where state workers' compensation regulations requires CO)",
                group_code="OA",
            ),
            CarcEntry(code="29", description="The time limit for filing has expired", group_code="CO"),
            CarcEntry(
                code="45",
                description="Charge exceeds fee schedule/maximum allowable or contracted/legislated fee arrangement (use only with Group Codes PR or CO depending upon liability)",
                group_code="CO",
            ),
            CarcEntry(code="96", description="Non-covered charge(s)", group_code="CO"),
            CarcEntry(code="110", description="Billing date predates service date", group_code="CO"),
            CarcEntry(code="119", description="Benefit maximum for this time period or occurrence has been reached", group_code="PR"),
            CarcEntry(
                code="123",
                description="Payer refund due to overpayment (reversal handling, local only)",
                group_code="PI",
            ),
            CarcEntry(
                code="151",
                description="Payment adjusted because the payer deems the information submitted does not support this many/frequency of services",
                group_code="PR",
            ),
            CarcEntry(code="169", description="Alternate benefit has been provided", group_code="CO"),
            CarcEntry(code="181", description="Procedure code was invalid on the date of service", group_code="CO"),
        ],
        group_codes=[
            GroupCodeEntry(code="CO", description="Contractual Obligation"),
            GroupCodeEntry(code="PR", description="Patient Responsibility"),
            GroupCodeEntry(code="OA", description="Other Adjustment"),
            GroupCodeEntry(code="PI", description="Payer Initiated Reductions"),
        ],
    )


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class ReceivedClaim(BaseModel):
    claim_id: str = Field(description="Contract claim identifier, fixed for a claim thread.")
    claim_version: int = Field(ge=1, description="Positive integer version; highest version for a claim_id is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null at version 1; otherwise the immediately prior claim_version.")
    status: Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"] = Field(description="Wire claim status as received.")
    practice_id: str = Field(description="Declared submitting practice ID.")
    patient_ref: str = Field(description="Pseudonymous practice-assigned patient reference.")
    case_id: str = Field(description="Declared restoration case identifier.")
    case_version: int = Field(ge=1, description="Declared version of the case work order.")
    delivery_id: str = Field(description="Declared courier shipment_id from the delivery confirmation.")
    procedure_code: str = Field(description="CDT procedure code.")
    service_date: str = Field(description="Calendar date of service in America/Chicago, YYYY-MM-DD.")
    billed_amount_usd: float = Field(gt=0, description="Submitted charge in USD, exact to cents.")
    submitted_at: str = Field(description="ISO 8601 UTC source submission timestamp, preserved unchanged.")
    received_at: str = Field(description="Payer-local ISO 8601 UTC receipt timestamp.")
    is_current: bool = Field(default=False, description="True when this claim_version is the highest for its claim_id.")
    decision_due_date: str = Field(default="", description="America/Chicago calendar date 30 days after received_at.")
    current_decision_id: Optional[str] = Field(default=None, description="Decision thread for this exact claim version, or null.")
    current_decision_version: Optional[int] = Field(default=None, description="Highest decision_version for this exact claim version, or null.")
    current_decision_status: Optional[str] = Field(default=None, description="PAID or DENIED for this exact claim version, or null.")

    @field_validator("service_date")
    @classmethod
    def _check_service_date(cls, value: str) -> str:
        if _parse_date(value) is None:
            raise ValueError("service_date must be a calendar date in YYYY-MM-DD format")
        return value

    @field_validator("submitted_at", "received_at")
    @classmethod
    def _check_wire_timestamp(cls, value: str) -> str:
        if _parse_ts(value) is None:
            raise ValueError("timestamp must be an ISO 8601 instant")
        return value


class ClaimDecision(BaseModel):
    decision_id: str = Field(description="Payer-generated decision thread ID; reused on amendment.")
    decision_version: int = Field(ge=1, description="Starts at 1 and increments on amendment.")
    supersedes_version: Optional[int] = Field(default=None, description="Null at version 1; otherwise the prior decision_version.")
    status: Literal["PAID", "DENIED"] = Field(description="Decision status.")
    claim_id: str = Field(description="Claim thread this decision references.")
    claim_version: int = Field(ge=1, description="Exact claim version this decision references.")
    payer_id: str = Field(default="PLAN-021", description="Payer ID.")
    patient_ref: str = Field(description="Patient reference copied from the referenced claim.")
    allowed_amount_usd: float = Field(ge=0, description="Plan-recognized allowed amount in USD.")
    patient_responsibility_usd: float = Field(ge=0, description="Patient responsibility in USD.")
    decision_date: str = Field(description="America/Chicago calendar date of decided_at.")
    decided_at: str = Field(description="ISO 8601 UTC export timestamp.")
    is_current: bool = Field(default=False, description="True when this decision_version is the highest for its decision_id.")
    is_effective: bool = Field(default=False, description="True only when PAID, current decision version, current claim version and not reversed.")
    decision_due_date: str = Field(default="", description="America/Chicago decision due date from the claim's received_at plus 30 days.")
    is_late: bool = Field(default=False, description="True when decision_date is after decision_due_date.")
    reversal_id: Optional[str] = Field(default=None, description="Local PaymentReversal ID for this decision version, else null.")

    @field_validator("decision_date")
    @classmethod
    def _check_decision_date(cls, value: str) -> str:
        if _parse_date(value) is None:
            raise ValueError("decision_date must be a calendar date in YYYY-MM-DD format")
        return value

    @field_validator("decided_at")
    @classmethod
    def _check_decided_at(cls, value: str) -> str:
        if _parse_ts(value) is None:
            raise ValueError("decided_at must be an ISO 8601 instant")
        return value


class AdjustmentEntry(BaseModel):
    code: str = Field(description="Claim adjustment reason code (CARC).")
    group_code: Literal["CO", "PR", "OA", "PI"] = Field(description="X12 adjustment group code.")
    amount_usd: float = Field(description="Adjustment amount in USD.")


class ClaimAdjudication(BaseModel):
    adjudication_id: str = Field(description="Payer-generated audit ID.")
    decision_id: str = Field(description="Decision thread this basis explains.")
    decision_version: int = Field(ge=1, description="Exact decision version this basis explains.")
    claim_id: str = Field(description="Claim thread adjudicated.")
    claim_version: int = Field(ge=1, description="Exact claim version adjudicated.")
    billed_amount_usd: float = Field(ge=0, description="Submitted charge from the claim.")
    allowed_amount_usd: float = Field(ge=0, description="Plan-recognized allowed amount used in the decision.")
    contractual_write_off_usd: float = Field(ge=0, description="Billed minus allowed for covered fee-schedule claims.")
    deductible_applied_usd: float = Field(ge=0, description="Deductible amount applied to this claim.")
    coinsurance_usd: float = Field(ge=0, description="Patient coinsurance amount after deductible.")
    annual_maximum_cap_usd: float = Field(ge=0, description="Additional patient responsibility when plan payment is capped by the annual maximum.")
    plan_paid_usd: float = Field(ge=0, description="Allowed minus patient responsibility.")
    patient_responsibility_usd: float = Field(ge=0, description="Patient responsibility in the decision.")
    annual_maximum_before_usd: float = Field(ge=0, description="Remaining annual maximum before this decision.")
    annual_maximum_after_usd: float = Field(ge=0, description="Remaining annual maximum after this decision.")
    denial_reason_code: Optional[str] = Field(default=None, description="Primary CARC for DENIED decisions; null for PAID.")
    adjustment_group_code: Optional[str] = Field(default=None, description="Primary X12 group code for DENIED decisions; null for PAID.")
    adjustment_codes: List[AdjustmentEntry] = Field(default_factory=list, description="Applied local audit adjustments.")
    basis_note: str = Field(default="", description="Short human-readable rule explanation.")


class BenefitAccumulation(BaseModel):
    patient_ref: str = Field(description="Pseudonymous patient reference.")
    benefit_year: int = Field(description="Calendar year of service_date.")
    allowed_total_usd: float = Field(default=0.0, description="Sum of allowed amounts over effective PAID decisions.")
    paid_total_usd: float = Field(default=0.0, description="Sum of plan payments over effective PAID decisions.")
    deductible_applied_usd: float = Field(default=0.0, description="Sum of deductible applied over effective PAID decisions.")
    annual_maximum_usd: float = Field(default=2000.0, description="PLAN-021 annual maximum.")
    remaining_annual_maximum_usd: float = Field(default=2000.0, description="max(0, annual_maximum_usd minus paid_total_usd).")
    remaining_deductible_usd: float = Field(default=50.0, description="max(0, 50.00 minus deductible_applied_usd).")
    effective_decision_ids: List[str] = Field(default_factory=list, description="decision_id:decision_version strings currently counted.")


class PaymentReversal(BaseModel):
    reversal_id: str = Field(description="Payer-generated reversal ID.")
    decision_id: str = Field(description="Reversed decision thread.")
    decision_version: int = Field(ge=1, description="Exact reversed decision version.")
    claim_id: str = Field(description="Claim thread referenced by the decision.")
    claim_version: int = Field(ge=1, description="Exact claim version referenced by the decision.")
    patient_ref: str = Field(description="Patient reference from the reversed decision.")
    reason: Literal["CLAIM_WITHDRAWN", "CLAIM_CORRECTED", "DECISION_AMENDED", "DECISION_CORRECTION"] = Field(
        description="Local reason for the recovery."
    )
    recovered_amount_usd: float = Field(ge=0, description="Plan payment recovered.")
    reversal_date: str = Field(description="America/Chicago calendar date of recorded_at.")
    recorded_at: str = Field(description="ISO 8601 UTC current_time when the reversal was recorded.")

    @field_validator("reversal_date")
    @classmethod
    def _check_reversal_date(cls, value: str) -> str:
        if _parse_date(value) is None:
            raise ValueError("reversal_date must be a calendar date in YYYY-MM-DD format")
        return value

    @field_validator("recorded_at")
    @classmethod
    def _check_recorded_at(cls, value: str) -> str:
        if _parse_ts(value) is None:
            raise ValueError("recorded_at must be an ISO 8601 instant")
        return value


class NorthlandDentalPlanState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Runtime clock, ISO 8601 UTC.")
    claims: Dict[str, ReceivedClaim] = Field(default_factory=dict, description="Received claim versions keyed by claim_id:claim_version.")
    decisions: Dict[str, ClaimDecision] = Field(default_factory=dict, description="Claim decision versions keyed by decision_id:decision_version.")
    adjudications: Dict[str, ClaimAdjudication] = Field(default_factory=dict, description="Local adjudication basis keyed by adjudication_id.")
    reversals: Dict[str, PaymentReversal] = Field(default_factory=dict, description="Local payment reversals keyed by reversal_id.")
    benefit_reference: PlanBenefitReference = Field(default_factory=_default_benefit_reference, description="Static PLAN-021 benefit grid and code catalogs.")
    decision_seq: int = Field(default=0, ge=0, description="Decision ID counter.")
    adjudication_seq: int = Field(default=0, ge=0, description="Adjudication ID counter.")
    reversal_seq: int = Field(default=0, ge=0, description="Reversal ID counter.")


DATABASE_SCHEMA = [
    FeeScheduleEntry,
    CarcEntry,
    GroupCodeEntry,
    PlanBenefitReference,
    ReceivedClaim,
    AdjustmentEntry,
    ClaimDecision,
    ClaimAdjudication,
    BenefitAccumulation,
    PaymentReversal,
    NorthlandDentalPlanState,
]


AUTHORING_POLICY = {
    "seed": ["/claims", "/decisions", "/adjudications", "/reversals"],
    "advance": [],
    "protected": [
        "/benefit_reference",
        "/current_time",
        "/decision_seq",
        "/adjudication_seq",
        "/reversal_seq",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate payer-local domain links after a Seed/Advance edit."""
    claims = after.get("claims") or {}
    decisions = after.get("decisions") or {}
    adjudications = after.get("adjudications") or {}
    reversals = after.get("reversals") or {}

    for key, claim in claims.items():
        if not isinstance(claim, dict):
            continue
        cid = claim.get("claim_id")
        cver = claim.get("claim_version")
        if str(key) != "{}:{}".format(cid, cver):
            raise ValueError(
                "claim row {!r}: the row key must be claim_id:claim_version, expected {!r}.".format(key, "{}:{}".format(cid, cver))
            )
        sup = claim.get("supersedes_version")
        if cver == 1 and sup is not None:
            raise ValueError("claim {!r}: version 1 must have supersedes_version null, got {!r}.".format(key, sup))
        if isinstance(cver, int) and cver > 1 and sup != cver - 1:
            raise ValueError(
                "claim {!r}: version {} must set supersedes_version {}, got {!r}.".format(key, cver, cver - 1, sup)
            )

    basis_by_decision: dict = {}
    for adj in adjudications.values():
        if isinstance(adj, dict):
            basis_by_decision["{}".format("{}:{}".format(adj.get("decision_id"), adj.get("decision_version")))] = adj

    for key, dec in decisions.items():
        if not isinstance(dec, dict):
            continue
        ck = "{}:{}".format(dec.get("claim_id"), dec.get("claim_version"))
        claim = claims.get(ck)
        if not isinstance(claim, dict):
            raise ValueError("decision {!r}: references claim version {!r}, which is not held.".format(key, ck))
        if claim.get("patient_ref") != dec.get("patient_ref"):
            raise ValueError(
                "decision {!r}: patient_ref {!r} must equal claim {!r} patient_ref {!r}.".format(
                    key, dec.get("patient_ref"), ck, claim.get("patient_ref")
                )
            )
        dver = dec.get("decision_version")
        sup = dec.get("supersedes_version")
        if dver == 1 and sup is not None:
            raise ValueError("decision {!r}: version 1 must have supersedes_version null, got {!r}.".format(key, sup))
        if isinstance(dver, int) and dver > 1 and sup != dver - 1:
            raise ValueError(
                "decision {!r}: version {} must set supersedes_version {}, got {!r}.".format(key, dver, dver - 1, sup)
            )
        allowed = dec.get("allowed_amount_usd") or 0.0
        patient = dec.get("patient_responsibility_usd")
        patient = 0.0 if patient is None else patient
        if allowed < patient or patient < 0:
            raise ValueError(
                "decision {!r}: allowed_amount_usd {} must be >= patient_responsibility_usd {} >= 0.".format(key, allowed, patient)
            )
        if dec.get("status") == "PAID" and round(allowed - patient, 2) <= 0:
            basis = basis_by_decision.get("{}".format("{}:{}".format(dec.get("decision_id"), dver)))
            absorbed = basis is not None and round(basis.get("deductible_applied_usd") or 0.0, 2) == round(allowed, 2)
            if not absorbed or allowed <= 0:
                raise ValueError(
                    "decision {!r}: a PAID decision with plan payment 0.00 is valid only when the whole allowed amount "
                    "{} is absorbed by the deductible (the matching adjudication must set deductible_applied_usd to "
                    "{:.2f}).".format(key, allowed, allowed)
                )

    for key, adj in adjudications.items():
        if not isinstance(adj, dict):
            continue
        dk = "{}:{}".format(adj.get("decision_id"), adj.get("decision_version"))
        if dk not in decisions:
            raise ValueError("adjudication {!r}: explains decision version {!r}, which is not held.".format(key, dk))

    for key, rev in reversals.items():
        if not isinstance(rev, dict):
            continue
        dk = "{}:{}".format(rev.get("decision_id"), rev.get("decision_version"))
        dec = decisions.get(dk)
        if not isinstance(dec, dict):
            raise ValueError("reversal {!r}: reverses decision version {!r}, which is not held.".format(key, dk))
        if dec.get("status") != "PAID":
            raise ValueError(
                "reversal {!r}: only a PAID decision can be reversed, but decision version {!r} is {}.".format(
                    key, dk, dec.get("status")
                )
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class NorthlandDentalPlan:
    """Adjudication workspace for Northland Dental Plan (PLAN-021)."""

    def __init__(self, config: dict):
        self.config = NorthlandDentalPlanState(**config)

    # -- internal helpers ---------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _now_utc(self) -> Optional[datetime]:
        return _parse_ts(self.config.current_time)

    def _chicago_year(self) -> int:
        parsed = self._now_utc()
        if parsed is None:
            return self.config.benefit_reference.benefit_year
        return _chicago_dt(parsed).year

    def _claim_max_versions(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for claim in self.config.claims.values():
            current = out.get(claim.claim_id)
            if current is None or claim.claim_version > current:
                out[claim.claim_id] = claim.claim_version
        return out

    def _decision_max_versions(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for dec in self.config.decisions.values():
            current = out.get(dec.decision_id)
            if current is None or dec.decision_version > current:
                out[dec.decision_id] = dec.decision_version
        return out

    def _decisions_for_claim_version(self, claim_id: str, claim_version: int) -> List[ClaimDecision]:
        found = [
            dec
            for dec in self.config.decisions.values()
            if dec.claim_id == claim_id and dec.claim_version == claim_version
        ]
        found.sort(key=lambda d: (d.decision_id, d.decision_version))
        return found

    def _current_decision_for_claim_version(self, claim_id: str, claim_version: int) -> Optional[ClaimDecision]:
        found = self._decisions_for_claim_version(claim_id, claim_version)
        if not found:
            return None
        return max(found, key=lambda d: d.decision_version)

    def _reversal_for(self, decision_id: str, decision_version: int) -> Optional[PaymentReversal]:
        for rev in self.config.reversals.values():
            if rev.decision_id == decision_id and rev.decision_version == decision_version:
                return rev
        return None

    def _adjudication_for(self, decision_id: str, decision_version: int) -> Optional[ClaimAdjudication]:
        for adj in self.config.adjudications.values():
            if adj.decision_id == decision_id and adj.decision_version == decision_version:
                return adj
        return None

    def _decision_is_effective(self, dec: ClaimDecision) -> bool:
        if dec.status != "PAID":
            return False
        if self._decision_max_versions().get(dec.decision_id) != dec.decision_version:
            return False
        claim = self.config.claims.get("{}:{}".format(dec.claim_id, dec.claim_version))
        if claim is None:
            return False
        if self._claim_max_versions().get(dec.claim_id) != dec.claim_version:
            return False
        return self._reversal_for(dec.decision_id, dec.decision_version) is None

    def _next_id(self, counter_name: str, prefix: str, taken) -> str:
        seq = getattr(self.config, counter_name)
        while True:
            seq += 1
            candidate = "{}-{:06d}".format(prefix, seq)
            if candidate not in taken:
                break
        setattr(self.config, counter_name, seq)
        return candidate

    def _accumulation(self, patient_ref: str, benefit_year: int, exclude_claim=None) -> dict:
        claim_max = self._claim_max_versions()
        dec_max = self._decision_max_versions()
        paid_cents = 0
        allowed_cents = 0
        deductible_cents = 0
        counted: List[str] = []
        for dec in self.config.decisions.values():
            if dec.status != "PAID":
                continue
            if dec_max.get(dec.decision_id) != dec.decision_version:
                continue
            if claim_max.get(dec.claim_id) != dec.claim_version:
                continue
            if self._reversal_for(dec.decision_id, dec.decision_version) is not None:
                continue
            if exclude_claim is not None and exclude_claim == (dec.claim_id, dec.claim_version):
                continue
            claim = self.config.claims.get("{}:{}".format(dec.claim_id, dec.claim_version))
            if claim is None or claim.patient_ref != patient_ref:
                continue
            service = _parse_date(claim.service_date)
            if service is None or service.year != benefit_year:
                continue
            allowed_cents += _to_cents(dec.allowed_amount_usd)
            paid_cents += _to_cents(dec.allowed_amount_usd) - _to_cents(dec.patient_responsibility_usd)
            adj = self._adjudication_for(dec.decision_id, dec.decision_version)
            if adj is not None:
                deductible_cents += _to_cents(adj.deductible_applied_usd)
            counted.append("{}:{}".format(dec.decision_id, dec.decision_version))
        counted.sort()
        return {
            "allowed_cents": allowed_cents,
            "paid_cents": paid_cents,
            "deductible_cents": deductible_cents,
            "decision_ids": counted,
        }

    def _duplicate_paid_decision(self, claim: ReceivedClaim) -> Optional[ClaimDecision]:
        claim_max = self._claim_max_versions()
        dec_max = self._decision_max_versions()
        for dec in self.config.decisions.values():
            if dec.status != "PAID":
                continue
            if dec.claim_id == claim.claim_id:
                continue
            if dec_max.get(dec.decision_id) != dec.decision_version:
                continue
            if claim_max.get(dec.claim_id) != dec.claim_version:
                continue
            if self._reversal_for(dec.decision_id, dec.decision_version) is not None:
                continue
            other = self.config.claims.get("{}:{}".format(dec.claim_id, dec.claim_version))
            if other is None:
                continue
            if other.case_id == claim.case_id and other.case_version == claim.case_version:
                return dec
        return None

    def _adjudicate(self, claim: ReceivedClaim) -> dict:
        ref = self.config.benefit_reference
        fees = {entry.procedure_code: entry for entry in ref.fee_schedule}
        billed_cents = _to_cents(claim.billed_amount_usd)
        service_date = date.fromisoformat(claim.service_date)
        submitted_utc = _parse_ts(claim.submitted_at)
        submitted_local = _chicago_dt(submitted_utc).date()
        accumulation = self._accumulation(
            claim.patient_ref, service_date.year, exclude_claim=(claim.claim_id, claim.claim_version)
        )
        annual_max_cents = _to_cents(ref.annual_maximum_usd)
        deductible_cents = _to_cents(ref.deductible_usd)
        remaining_max_cents = max(0, annual_max_cents - accumulation["paid_cents"])
        remaining_deductible_cents = max(0, deductible_cents - accumulation["deductible_cents"])

        outcome = {
            "status": "PAID",
            "billed_cents": billed_cents,
            "allowed_cents": 0,
            "write_off_cents": 0,
            "deductible_cents": 0,
            "coinsurance_cents": 0,
            "cap_cents": 0,
            "plan_cents": 0,
            "patient_cents": 0,
            "max_before_cents": remaining_max_cents,
            "max_after_cents": remaining_max_cents,
            "denial_reason_code": None,
            "adjustment_group_code": None,
            "adjustments": [],
            "basis_note": "",
        }

        def deny(code: str, group: str, note: str, allowed_cents: int = 0, write_off_cents: int = 0) -> dict:
            result = dict(outcome)
            result["status"] = "DENIED"
            result["allowed_cents"] = allowed_cents
            result["write_off_cents"] = write_off_cents
            result["deductible_cents"] = 0
            result["coinsurance_cents"] = 0
            result["cap_cents"] = 0
            result["plan_cents"] = 0
            result["patient_cents"] = allowed_cents
            result["max_after_cents"] = remaining_max_cents
            result["denial_reason_code"] = code
            result["adjustment_group_code"] = group
            result["basis_note"] = note
            adjustments = []
            if write_off_cents > 0:
                adjustments.append({"code": "45", "group_code": "CO", "amount_cents": write_off_cents})
            adjustments.append({"code": code, "group_code": group, "amount_cents": allowed_cents})
            result["adjustments"] = adjustments
            return result

        fee_entry = fees.get(claim.procedure_code)
        if fee_entry is None:
            return deny(
                "96",
                "CO",
                "Procedure code {} is not on the PLAN-021 fee schedule and is non-covered.".format(claim.procedure_code),
            )

        if service_date.year != ref.benefit_year:
            return deny(
                "181",
                "CO",
                "Procedure code {} is invalid on service date {}; the PLAN-021 benefit year is {}.".format(
                    claim.procedure_code, claim.service_date, ref.benefit_year
                ),
            )

        if submitted_local < service_date:
            return deny(
                "110",
                "CO",
                "Claim submission date {} (America/Chicago) predates service date {}.".format(
                    submitted_local.isoformat(), service_date.isoformat()
                ),
            )

        filing_limit = _add_months(service_date, ref.filing_limit_months)
        if submitted_local > filing_limit:
            return deny(
                "29",
                "CO",
                "Filing limit expired: service date {} plus {} months is {}; claim submitted {}.".format(
                    service_date.isoformat(), ref.filing_limit_months, filing_limit.isoformat(), submitted_local.isoformat()
                ),
            )

        duplicate = self._duplicate_paid_decision(claim)
        if duplicate is not None:
            return deny(
                "18",
                "OA",
                "Exact duplicate restoration: claim {} version {} already holds an effective PAID decision for case {} version {}.".format(
                    duplicate.claim_id, duplicate.claim_version, claim.case_id, claim.case_version
                ),
            )

        fee_cents = _to_cents(fee_entry.allowed_amount_usd)
        allowed_cents = min(billed_cents, fee_cents)
        write_off_cents = billed_cents - allowed_cents

        if allowed_cents <= remaining_deductible_cents:
            absorbed_adjustments = []
            if write_off_cents > 0:
                absorbed_adjustments.append({"code": "45", "group_code": "CO", "amount_cents": write_off_cents})
            absorbed_adjustments.append({"code": "1", "group_code": "PR", "amount_cents": allowed_cents})
            absorbed_note = (
                "{} fee schedule {:.2f}; billed {:.2f}; contractual write-off {:.2f}; remaining deductible {:.2f} "
                "absorbs the whole allowed amount {:.2f}; plan paid 0.00; remaining annual maximum {:.2f} unchanged."
            ).format(
                claim.procedure_code,
                _from_cents(fee_cents),
                _from_cents(billed_cents),
                _from_cents(write_off_cents),
                _from_cents(remaining_deductible_cents),
                _from_cents(allowed_cents),
                _from_cents(remaining_max_cents),
            )
            absorbed = dict(outcome)
            absorbed.update(
                {
                    "status": "PAID",
                    "allowed_cents": allowed_cents,
                    "write_off_cents": write_off_cents,
                    "deductible_cents": allowed_cents,
                    "coinsurance_cents": 0,
                    "cap_cents": 0,
                    "plan_cents": 0,
                    "patient_cents": allowed_cents,
                    "max_after_cents": remaining_max_cents,
                    "adjustments": absorbed_adjustments,
                    "basis_note": absorbed_note,
                }
            )
            return absorbed

        if remaining_max_cents <= 0:
            return deny(
                "119",
                "PR",
                "Annual maximum of {:.2f} USD for patient {} in benefit year {} is exhausted; allowed {:.2f} is patient responsibility.".format(
                    _from_cents(annual_max_cents), claim.patient_ref, service_date.year, _from_cents(allowed_cents)
                ),
                allowed_cents=allowed_cents,
                write_off_cents=write_off_cents,
            )

        deductible_applied_cents = min(remaining_deductible_cents, allowed_cents)
        after_deductible_cents = allowed_cents - deductible_applied_cents
        coinsurance_cents = int(
            (Decimal(after_deductible_cents) * Decimal(str(ref.coinsurance_patient_pct))).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )
        base_plan_cents = allowed_cents - deductible_applied_cents - coinsurance_cents
        plan_cents = min(base_plan_cents, remaining_max_cents)
        cap_cents = base_plan_cents - plan_cents
        patient_cents = allowed_cents - plan_cents
        adjustments = []
        if write_off_cents > 0:
            adjustments.append({"code": "45", "group_code": "CO", "amount_cents": write_off_cents})
        if deductible_applied_cents > 0:
            adjustments.append({"code": "1", "group_code": "PR", "amount_cents": deductible_applied_cents})
        if coinsurance_cents > 0:
            adjustments.append({"code": "2", "group_code": "PR", "amount_cents": coinsurance_cents})
        if cap_cents > 0:
            adjustments.append({"code": "119", "group_code": "PR", "amount_cents": cap_cents})

        note = (
            "{} allowed {:.2f}; billed {:.2f}; contractual write-off {:.2f}; remaining deductible {:.2f}; "
            "{:.0f}% patient coinsurance on {:.2f} = {:.2f}; plan paid {:.2f}; remaining annual maximum after {:.2f}."
        ).format(
            claim.procedure_code,
            _from_cents(allowed_cents),
            _from_cents(billed_cents),
            _from_cents(write_off_cents),
            _from_cents(remaining_deductible_cents),
            float(ref.coinsurance_patient_pct) * 100,
            _from_cents(after_deductible_cents),
            _from_cents(coinsurance_cents),
            _from_cents(plan_cents),
            _from_cents(remaining_max_cents - plan_cents),
        )

        result = dict(outcome)
        result.update(
            {
                "status": "PAID",
                "allowed_cents": allowed_cents,
                "write_off_cents": write_off_cents,
                "deductible_cents": deductible_applied_cents,
                "coinsurance_cents": coinsurance_cents,
                "cap_cents": cap_cents,
                "plan_cents": plan_cents,
                "patient_cents": patient_cents,
                "max_after_cents": remaining_max_cents - plan_cents,
                "adjustments": adjustments,
                "basis_note": note,
            }
        )
        return result

    def _refresh(self) -> None:
        cfg = self.config
        claim_max = self._claim_max_versions()
        dec_max = self._decision_max_versions()
        for claim in cfg.claims.values():
            claim.is_current = claim_max.get(claim.claim_id) == claim.claim_version
            claim.decision_due_date = _due_date(claim.received_at)
            current = self._current_decision_for_claim_version(claim.claim_id, claim.claim_version)
            if current is None:
                claim.current_decision_id = None
                claim.current_decision_version = None
                claim.current_decision_status = None
            else:
                claim.current_decision_id = current.decision_id
                claim.current_decision_version = current.decision_version
                claim.current_decision_status = current.status
        for dec in cfg.decisions.values():
            claim = cfg.claims.get("{}:{}".format(dec.claim_id, dec.claim_version))
            dec.is_current = dec_max.get(dec.decision_id) == dec.decision_version
            dec.decision_due_date = _due_date(claim.received_at) if claim is not None else ""
            dec.is_late = bool(dec.decision_due_date) and dec.decision_date > dec.decision_due_date
            reversal = self._reversal_for(dec.decision_id, dec.decision_version)
            dec.reversal_id = reversal.reversal_id if reversal is not None else None
            dec.is_effective = (
                dec.status == "PAID"
                and dec.is_current
                and claim is not None
                and claim_max.get(dec.claim_id) == dec.claim_version
                and reversal is None
            )

    # -- serializers --------------------------------------------------------------------

    def _claim_public(self, claim: ReceivedClaim) -> dict:
        current = self._current_decision_for_claim_version(claim.claim_id, claim.claim_version)
        summary = None
        if current is not None:
            summary = {
                "decision_id": current.decision_id,
                "decision_version": current.decision_version,
                "status": current.status,
                "decision_date": current.decision_date,
                "decided_at": current.decided_at,
                "is_effective": self._decision_is_effective(current),
                "is_reversed": self._reversal_for(current.decision_id, current.decision_version) is not None,
            }
        return {
            "claim_id": claim.claim_id,
            "claim_version": claim.claim_version,
            "supersedes_version": claim.supersedes_version,
            "status": claim.status,
            "practice_id": claim.practice_id,
            "patient_ref": claim.patient_ref,
            "case_id": claim.case_id,
            "case_version": claim.case_version,
            "delivery_id": claim.delivery_id,
            "procedure_code": claim.procedure_code,
            "service_date": claim.service_date,
            "billed_amount_usd": claim.billed_amount_usd,
            "submitted_at": claim.submitted_at,
            "received_at": claim.received_at,
            "is_current": self._claim_max_versions().get(claim.claim_id) == claim.claim_version,
            "decision_due_date": _due_date(claim.received_at),
            "current_decision": summary,
        }

    def _adjudication_public(self, adj: ClaimAdjudication) -> dict:
        return {
            "adjudication_id": adj.adjudication_id,
            "decision_id": adj.decision_id,
            "decision_version": adj.decision_version,
            "claim_id": adj.claim_id,
            "claim_version": adj.claim_version,
            "billed_amount_usd": adj.billed_amount_usd,
            "allowed_amount_usd": adj.allowed_amount_usd,
            "contractual_write_off_usd": adj.contractual_write_off_usd,
            "deductible_applied_usd": adj.deductible_applied_usd,
            "coinsurance_usd": adj.coinsurance_usd,
            "annual_maximum_cap_usd": adj.annual_maximum_cap_usd,
            "plan_paid_usd": adj.plan_paid_usd,
            "patient_responsibility_usd": adj.patient_responsibility_usd,
            "annual_maximum_before_usd": adj.annual_maximum_before_usd,
            "annual_maximum_after_usd": adj.annual_maximum_after_usd,
            "denial_reason_code": adj.denial_reason_code,
            "adjustment_group_code": adj.adjustment_group_code,
            "adjustment_codes": [
                {"code": item.code, "group_code": item.group_code, "amount_usd": item.amount_usd}
                for item in adj.adjustment_codes
            ],
            "basis_note": adj.basis_note,
        }

    def _reversal_public(self, rev: PaymentReversal) -> dict:
        return {
            "reversal_id": rev.reversal_id,
            "decision_id": rev.decision_id,
            "decision_version": rev.decision_version,
            "claim_id": rev.claim_id,
            "claim_version": rev.claim_version,
            "patient_ref": rev.patient_ref,
            "reason": rev.reason,
            "recovered_amount_usd": rev.recovered_amount_usd,
            "reversal_date": rev.reversal_date,
            "recorded_at": rev.recorded_at,
        }

    def _decision_public(self, dec: ClaimDecision) -> dict:
        claim = self.config.claims.get("{}:{}".format(dec.claim_id, dec.claim_version))
        due = _due_date(claim.received_at) if claim is not None else ""
        reversal = self._reversal_for(dec.decision_id, dec.decision_version)
        adj = self._adjudication_for(dec.decision_id, dec.decision_version)
        return {
            "decision_id": dec.decision_id,
            "decision_version": dec.decision_version,
            "supersedes_version": dec.supersedes_version,
            "status": dec.status,
            "claim_id": dec.claim_id,
            "claim_version": dec.claim_version,
            "payer_id": dec.payer_id,
            "patient_ref": dec.patient_ref,
            "allowed_amount_usd": dec.allowed_amount_usd,
            "patient_responsibility_usd": dec.patient_responsibility_usd,
            "decision_date": dec.decision_date,
            "decided_at": dec.decided_at,
            "is_current": self._decision_max_versions().get(dec.decision_id) == dec.decision_version,
            "is_effective": self._decision_is_effective(dec),
            "decision_due_date": due,
            "is_late": bool(due) and dec.decision_date > due,
            "reversal": self._reversal_public(reversal) if reversal is not None else None,
            "adjudication": self._adjudication_public(adj) if adj is not None else None,
        }

    def _require_current_claim(self, claim_id, claim_version):
        if not isinstance(claim_id, str) or not claim_id.strip():
            return None, _err("invalid_argument", "claim_id must be a non-empty string.", "claim_id")
        if not _is_int(claim_version) or claim_version < 1:
            return None, _err("invalid_argument", "claim_version must be a positive integer.", "claim_version")
        claim = self.config.claims.get("{}:{}".format(claim_id, claim_version))
        if claim is None:
            return None, _err(
                "claim_not_found",
                "No claim {} version {} is held by the payer.".format(claim_id, claim_version),
                "claim_version",
            )
        if self._claim_max_versions().get(claim_id) != claim_version:
            return None, _err(
                "claim_not_current",
                "Claim {} version {} is superseded; version {} is current.".format(
                    claim_id, claim_version, self._claim_max_versions().get(claim_id)
                ),
                "claim_version",
            )
        if claim.status == "WITHDRAWN":
            return None, _err(
                "claim_withdrawn",
                "Claim {} version {} is WITHDRAWN and cannot be decided.".format(claim_id, claim_version),
                "claim_version",
            )
        return claim, None

    def _paginate(self, items: List[dict], limit, offset):
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err("invalid_pagination", "limit must be an integer between 1 and 200.", "limit")
        if not _is_int(offset) or offset < 0:
            return _err("invalid_pagination", "offset must be a non-negative integer.", "offset")
        total = len(items)
        return {"items": items[offset : offset + limit], "total": total, "limit": limit, "offset": offset}

    # -- tools -------------------------------------------------------------------------

    @tool
    def import_claim(
        self,
        claim_id: str,
        claim_version: int,
        supersedes_version: Optional[int],
        status: Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"],
        practice_id: str,
        patient_ref: str,
        case_id: str,
        case_version: int,
        delivery_id: str,
        procedure_code: str,
        service_date: str,
        billed_amount_usd: float,
        submitted_at: str,
    ) -> dict:
        """Receive one complete claim wire version from Riverview Dental and store it verbatim for adjudication.

        Requires the thirteen fixed contract keys. Version 1 must be SUBMITTED with a null
        supersedes_version; later versions must name the immediately prior version and be
        CORRECTED or WITHDRAWN, preserving practice_id, patient_ref, case_id, case_version,
        delivery_id and submitted_at. A version lower than the highest already held is stored
        as history and never becomes current. Receipt is stamped with the payer clock.

        Args:
            claim_id: Contract claim thread ID, stored exactly as received.
            claim_version: Positive integer version; highest for the thread is current.
            supersedes_version: Null at version 1, otherwise the immediately prior version.
            status: SUBMITTED, CORRECTED, or WITHDRAWN.
            practice_id: Declared submitting practice ID (PRAC-014 in this network).
            patient_ref: Pseudonymous practice-assigned patient reference.
            case_id: Declared restoration case ID.
            case_version: Declared case work-order version, a positive integer.
            delivery_id: Declared courier shipment_id.
            procedure_code: CDT code; D2740 is the covered porcelain/ceramic crown.
            service_date: Calendar date of service in America/Chicago, YYYY-MM-DD.
            billed_amount_usd: Submitted charge in USD, greater than 0, at most two decimals.
            submitted_at: ISO 8601 UTC submission timestamp, not later than the payer clock.

        Returns:
            The stored claim with all wire values plus received_at, is_current,
            decision_due_date and current_decision. A refusal returns an error object with
            code and message and writes nothing.
        """
        for name, value in (
            ("claim_id", claim_id),
            ("practice_id", practice_id),
            ("patient_ref", patient_ref),
            ("case_id", case_id),
            ("delivery_id", delivery_id),
            ("procedure_code", procedure_code),
        ):
            if not isinstance(value, str):
                return _err("invalid_argument", "{} must be a string.".format(name), name)
            if not value.strip():
                return _err("invalid_argument", "{} must not be empty.".format(name), name)
        if not _is_int(claim_version) or claim_version < 1:
            return _err("invalid_argument", "claim_version must be a positive integer.", "claim_version")
        if not _is_int(case_version) or case_version < 1:
            return _err("invalid_argument", "case_version must be a positive integer.", "case_version")
        if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
            return _err(
                "invalid_supersedes_version",
                "supersedes_version must be null or a positive integer.",
                "supersedes_version",
            )
        if not isinstance(status, str) or status not in _CLAIM_STATUSES:
            return _err("invalid_status", "status must be SUBMITTED, CORRECTED, or WITHDRAWN.", "status")

        if claim_version == 1:
            if supersedes_version is not None:
                return _err(
                    "invalid_supersedes_version",
                    "Claim version 1 must have supersedes_version null, got {}.".format(supersedes_version),
                    "supersedes_version",
                )
            if status != "SUBMITTED":
                return _err("invalid_status", "Claim version 1 must have status SUBMITTED.", "status")
        else:
            if supersedes_version is None:
                return _err(
                    "invalid_supersedes_version",
                    "Claim version {} must set supersedes_version to {}.".format(claim_version, claim_version - 1),
                    "supersedes_version",
                )
            if supersedes_version != claim_version - 1:
                return _err(
                    "invalid_supersedes_version",
                    "Claim version {} must set supersedes_version to {}, got {}.".format(
                        claim_version, claim_version - 1, supersedes_version
                    ),
                    "supersedes_version",
                )
            if status == "SUBMITTED":
                return _err(
                    "invalid_status",
                    "Claim version {} must be CORRECTED or WITHDRAWN; SUBMITTED is only valid at version 1.".format(
                        claim_version
                    ),
                    "status",
                )

        if not _is_number(billed_amount_usd):
            return _err("invalid_amount", "billed_amount_usd must be a finite number.", "billed_amount_usd")
        billed_decimal = Decimal(str(billed_amount_usd))
        if billed_decimal <= 0:
            return _err("invalid_amount", "billed_amount_usd must be greater than 0.", "billed_amount_usd")
        if billed_decimal.as_tuple().exponent < -2:
            return _err(
                "invalid_amount",
                "billed_amount_usd must be exact to cents (at most two decimal places), got {}.".format(billed_amount_usd),
                "billed_amount_usd",
            )

        parsed_service = _parse_date(service_date)
        if parsed_service is None:
            return _err(
                "invalid_service_date",
                "service_date must be a calendar date in YYYY-MM-DD format, got {!r}.".format(service_date),
                "service_date",
            )
        parsed_submitted = _parse_ts(submitted_at)
        if parsed_submitted is None:
            return _err(
                "invalid_submitted_at",
                "submitted_at must be an ISO 8601 timestamp, got {!r}.".format(submitted_at),
                "submitted_at",
            )
        now = self._now_utc()
        if now is None:
            return _err("invalid_clock", "The payer clock is not a valid ISO 8601 timestamp.", "current_time")
        if parsed_submitted > now:
            return _err(
                "submitted_at_in_future",
                "submitted_at {} is later than the payer current_time {}.".format(
                    submitted_at, self.config.current_time
                ),
                "submitted_at",
            )

        key = "{}:{}".format(claim_id, claim_version)
        existing = self.config.claims.get(key)
        if existing is not None:
            same = (
                existing.claim_id == claim_id
                and existing.claim_version == claim_version
                and existing.supersedes_version == supersedes_version
                and existing.status == status
                and existing.practice_id == practice_id
                and existing.patient_ref == patient_ref
                and existing.case_id == case_id
                and existing.case_version == case_version
                and existing.delivery_id == delivery_id
                and existing.procedure_code == procedure_code
                and existing.service_date == service_date
                and _to_cents(existing.billed_amount_usd) == _to_cents(billed_decimal)
                and _parse_ts(existing.submitted_at) == parsed_submitted
            )
            if same:
                return _err(
                    "duplicate_claim_version",
                    "Claim {} version {} already exists with identical values.".format(claim_id, claim_version),
                    "claim_version",
                )
            return _err(
                "claim_version_conflict",
                "Claim {} version {} already exists with different values and cannot be replaced.".format(
                    claim_id, claim_version
                ),
                "claim_version",
            )

        if claim_version > 1:
            prior = self.config.claims.get("{}:{}".format(claim_id, claim_version - 1))
            if prior is not None:
                for field_name, new_value in (
                    ("practice_id", practice_id),
                    ("patient_ref", patient_ref),
                    ("case_id", case_id),
                    ("case_version", case_version),
                    ("delivery_id", delivery_id),
                ):
                    prior_value = getattr(prior, field_name)
                    if prior_value != new_value:
                        return _err(
                            "correction_changes_identity",
                            "A correction must preserve {}={!r}; changing it requires a WITHDRAWN version of claim {} "
                            "and a new claim_id.".format(field_name, prior_value, claim_id),
                            field_name,
                        )
                if _parse_ts(prior.submitted_at) != parsed_submitted:
                    return _err(
                        "correction_changes_identity",
                        "A correction must preserve submitted_at={!r} unchanged.".format(prior.submitted_at),
                        "submitted_at",
                    )

        record = ReceivedClaim(
            claim_id=claim_id,
            claim_version=claim_version,
            supersedes_version=supersedes_version,
            status=status,
            practice_id=practice_id,
            patient_ref=patient_ref,
            case_id=case_id,
            case_version=case_version,
            delivery_id=delivery_id,
            procedure_code=procedure_code,
            service_date=service_date,
            billed_amount_usd=_from_cents(_to_cents(billed_decimal)),
            submitted_at=submitted_at,
            received_at=self.config.current_time,
        )
        self.config.claims[key] = record
        self._refresh()
        return self._claim_public(record)

    @tool
    def list_claims(
        self,
        claim_id: Optional[str] = None,
        claim_version: Optional[int] = None,
        status: Optional[Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"]] = None,
        patient_ref: Optional[str] = None,
        case_id: Optional[str] = None,
        procedure_code: Optional[str] = None,
        current_only: Optional[bool] = False,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """List payer-held claim versions with currentness, decision due date and decision summary.

        Read-only. Results are ordered by claim_id ascending then claim_version ascending;
        current_only keeps only the highest claim_version of each claim thread.

        Args:
            claim_id: Exact claim thread ID filter.
            claim_version: Exact claim version filter.
            status: SUBMITTED, CORRECTED, or WITHDRAWN filter.
            patient_ref: Exact patient reference filter.
            case_id: Exact restoration case ID filter.
            procedure_code: Exact CDT procedure code filter.
            current_only: If true, return only the highest claim_version per claim_id.
            limit: Page size, 1-200; default 50.
            offset: Zero-based page offset; default 0.

        Returns:
            An object with items (claim objects), total, limit and offset. Each item carries
            the thirteen wire values plus received_at, is_current, decision_due_date and
            current_decision.
        """
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _err("invalid_filter", "current_only must be a boolean.", "current_only")
        for name, value in (
            ("claim_id", claim_id),
            ("patient_ref", patient_ref),
            ("case_id", case_id),
            ("procedure_code", procedure_code),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_filter", "{} must be a string when supplied.".format(name), name)
        if claim_version is not None and (not _is_int(claim_version) or claim_version < 1):
            return _err("invalid_filter", "claim_version must be a positive integer when supplied.", "claim_version")
        if status is not None and (not isinstance(status, str) or status not in _CLAIM_STATUSES):
            return _err("invalid_filter", "status must be SUBMITTED, CORRECTED, or WITHDRAWN when supplied.", "status")

        claim_max = self._claim_max_versions()
        selected = []
        for claim in self.config.claims.values():
            if claim_id is not None and claim.claim_id != claim_id:
                continue
            if claim_version is not None and claim.claim_version != claim_version:
                continue
            if status is not None and claim.status != status:
                continue
            if patient_ref is not None and claim.patient_ref != patient_ref:
                continue
            if case_id is not None and claim.case_id != case_id:
                continue
            if procedure_code is not None and claim.procedure_code != procedure_code:
                continue
            if current_only and claim_max.get(claim.claim_id) != claim.claim_version:
                continue
            selected.append(claim)
        selected.sort(key=lambda c: (c.claim_id, c.claim_version))
        items = [self._claim_public(c) for c in selected]
        return self._paginate(items, limit, offset)

    @tool
    def get_claim(self, claim_id: str, claim_version: int) -> dict:
        """Read one exact payer-held claim version with its wire values and local adjudication context.

        Read-only.

        Args:
            claim_id: Claim thread ID to read.
            claim_version: Exact claim version to read.

        Returns:
            The claim with the thirteen wire values plus received_at, is_current,
            decision_due_date and current_decision (decision_id, decision_version, status,
            decision_date, decided_at, is_effective, is_reversed), or an error object.
        """
        if not isinstance(claim_id, str) or not claim_id.strip():
            return _err("invalid_argument", "claim_id must be a non-empty string.", "claim_id")
        if not _is_int(claim_version) or claim_version < 1:
            return _err("invalid_argument", "claim_version must be a positive integer.", "claim_version")
        claim = self.config.claims.get("{}:{}".format(claim_id, claim_version))
        if claim is None:
            return _err(
                "claim_not_found",
                "No claim {} version {} is held by the payer.".format(claim_id, claim_version),
                "claim_version",
            )
        return self._claim_public(claim)

    @tool
    def preview_adjudication(self, claim_id: str, claim_version: int) -> dict:
        """Compute the candidate PAID or DENIED outcome for a current claim version without writing.

        Applies the same precedence and money rules as export_claim_decision, excluding any
        existing decision for this exact claim version from benefit accumulation so an
        amendment preview matches. A business denial is a successful preview, not a refusal.

        Args:
            claim_id: Claim thread ID to preview.
            claim_version: Exact current claim version to preview.

        Returns:
            An object with status (PAID or DENIED), allowed_amount_usd,
            patient_responsibility_usd, plan_paid_usd, contractual_write_off_usd,
            deductible_applied_usd, coinsurance_usd, annual_maximum_cap_usd,
            annual_maximum_before_usd, annual_maximum_after_usd, denial_reason_code,
            adjustment_group_code, adjustment_codes and basis_note.
        """
        claim, error = self._require_current_claim(claim_id, claim_version)
        if error is not None:
            return error
        outcome = self._adjudicate(claim)
        return {
            "claim_id": claim.claim_id,
            "claim_version": claim.claim_version,
            "status": outcome["status"],
            "allowed_amount_usd": _from_cents(outcome["allowed_cents"]),
            "patient_responsibility_usd": _from_cents(outcome["patient_cents"]),
            "plan_paid_usd": _from_cents(outcome["plan_cents"]),
            "contractual_write_off_usd": _from_cents(outcome["write_off_cents"]),
            "deductible_applied_usd": _from_cents(outcome["deductible_cents"]),
            "coinsurance_usd": _from_cents(outcome["coinsurance_cents"]),
            "annual_maximum_cap_usd": _from_cents(outcome["cap_cents"]),
            "annual_maximum_before_usd": _from_cents(outcome["max_before_cents"]),
            "annual_maximum_after_usd": _from_cents(outcome["max_after_cents"]),
            "denial_reason_code": outcome["denial_reason_code"],
            "adjustment_group_code": outcome["adjustment_group_code"],
            "adjustment_codes": [
                {
                    "code": item["code"],
                    "group_code": item["group_code"],
                    "amount_usd": _from_cents(item["amount_cents"]),
                }
                for item in outcome["adjustments"]
            ],
            "basis_note": outcome["basis_note"],
        }

    @tool
    def export_claim_decision(self, claim_id: str, claim_version: int, decision_id: Optional[str] = None) -> dict:
        """Issue a new versioned PAID or DENIED decision for the current claim version, or amend the current decision.

        The claim version must be the highest received for its claim_id and must not be
        WITHDRAWN. Omit decision_id to open a new decision thread; supply the existing
        decision thread ID to amend it, which increments decision_version and names the prior
        version. Status and amounts are derived from the PLAN-021 benefit grid, never supplied;
        a PAID outcome carries plan payment 0.00 only when the remaining deductible absorbs the
        whole allowed amount. decided_at is the payer clock and decision_date its America/Chicago
        calendar date.

        Args:
            claim_id: Claim thread ID to decide.
            claim_version: Exact current claim version to decide.
            decision_id: Existing decision thread to amend; omit only when creating the first
                decision for this claim version.

        Returns:
            The twelve decision wire keys: decision_id, decision_version, supersedes_version,
            status, claim_id, claim_version, payer_id, patient_ref, allowed_amount_usd,
            patient_responsibility_usd, decision_date, decided_at.
        """
        claim, error = self._require_current_claim(claim_id, claim_version)
        if error is not None:
            return error
        if decision_id is not None and (not isinstance(decision_id, str) or not decision_id.strip()):
            return _err("invalid_argument", "decision_id must be a non-empty string when supplied.", "decision_id")

        now = self._now_utc()
        received = _parse_ts(claim.received_at)
        if now is None or received is None:
            return _err("invalid_decision_time", "The payer clock or claim receipt time is not a valid timestamp.", "decided_at")
        if now < received:
            return _err(
                "invalid_decision_time",
                "The payer current_time {} is earlier than the claim's local receipt time {}.".format(
                    self.config.current_time, claim.received_at
                ),
                "decided_at",
            )

        existing = self._decisions_for_claim_version(claim.claim_id, claim.claim_version)
        prior_version: Optional[int] = None
        thread_id: Optional[str] = None
        if decision_id is None:
            if existing:
                current = max(existing, key=lambda d: d.decision_version)
                return _err(
                    "duplicate_decision",
                    "Claim {} version {} already has decision {} version {}; pass decision_id to amend it.".format(
                        claim.claim_id, claim.claim_version, current.decision_id, current.decision_version
                    ),
                    "decision_id",
                )
        else:
            thread = [d for d in self.config.decisions.values() if d.decision_id == decision_id]
            if not thread:
                return _err(
                    "decision_not_found",
                    "No decision thread {} is held by the payer.".format(decision_id),
                    "decision_id",
                )
            current = max(thread, key=lambda d: d.decision_version)
            if current.claim_id != claim.claim_id or current.claim_version != claim.claim_version:
                return _err(
                    "decision_mismatch",
                    "Decision {} version {} references claim {} version {}, not claim {} version {}; claim_id, "
                    "claim_version and patient_ref cannot be changed by amendment.".format(
                        decision_id,
                        current.decision_version,
                        current.claim_id,
                        current.claim_version,
                        claim.claim_id,
                        claim.claim_version,
                    ),
                    "decision_id",
                )
            if current.patient_ref != claim.patient_ref:
                return _err(
                    "decision_mismatch",
                    "Decision {} version {} carries patient_ref {!r}, which no longer matches the claim.".format(
                        decision_id, current.decision_version, current.patient_ref
                    ),
                    "decision_id",
                )
            thread_id = decision_id
            prior_version = current.decision_version

        outcome = self._adjudicate(claim)
        allowed_cents = outcome["allowed_cents"]
        patient_cents = outcome["patient_cents"]
        plan_cents = outcome["plan_cents"]
        if not (allowed_cents >= patient_cents >= 0) or allowed_cents != plan_cents + patient_cents:
            return _err(
                "invalid_amount_decomposition",
                "Adjudication produced allowed {} with plan paid {} and patient responsibility {}.".format(
                    _from_cents(allowed_cents), _from_cents(plan_cents), _from_cents(patient_cents)
                ),
            )
        if outcome["status"] == "PAID" and plan_cents <= 0:
            if not (
                allowed_cents > 0
                and patient_cents == allowed_cents
                and outcome["deductible_cents"] == allowed_cents
            ):
                return _err(
                    "invalid_amount_decomposition",
                    "A PAID decision with a 0.00 plan payment is only valid when the remaining deductible absorbs the "
                    "whole allowed amount, but allowed {} carries deductible {} and patient responsibility {}.".format(
                        _from_cents(allowed_cents),
                        _from_cents(outcome["deductible_cents"]),
                        _from_cents(patient_cents),
                    ),
                )

        ref = self.config.benefit_reference
        year = self._chicago_year()
        if thread_id is None:
            new_id = self._next_id(
                "decision_seq", "DEC-{}".format(year), {d.decision_id for d in self.config.decisions.values()}
            )
            decision_version = 1
            supersedes = None
        else:
            new_id = thread_id
            decision_version = (prior_version or 0) + 1
            supersedes = prior_version

        decided_at = self.config.current_time
        decided_local = _chicago_dt(now)
        decision_date = decided_local.date().isoformat()

        decision = ClaimDecision(
            decision_id=new_id,
            decision_version=decision_version,
            supersedes_version=supersedes,
            status=outcome["status"],
            claim_id=claim.claim_id,
            claim_version=claim.claim_version,
            payer_id=ref.plan_id,
            patient_ref=claim.patient_ref,
            allowed_amount_usd=_from_cents(allowed_cents),
            patient_responsibility_usd=_from_cents(patient_cents),
            decision_date=decision_date,
            decided_at=decided_at,
        )
        adjudication_id = self._next_id(
            "adjudication_seq",
            "ADJ-{}".format(year),
            set(self.config.adjudications.keys()),
        )
        adjudication = ClaimAdjudication(
            adjudication_id=adjudication_id,
            decision_id=new_id,
            decision_version=decision_version,
            claim_id=claim.claim_id,
            claim_version=claim.claim_version,
            billed_amount_usd=_from_cents(outcome["billed_cents"]),
            allowed_amount_usd=_from_cents(allowed_cents),
            contractual_write_off_usd=_from_cents(outcome["write_off_cents"]),
            deductible_applied_usd=_from_cents(outcome["deductible_cents"]),
            coinsurance_usd=_from_cents(outcome["coinsurance_cents"]),
            annual_maximum_cap_usd=_from_cents(outcome["cap_cents"]),
            plan_paid_usd=_from_cents(plan_cents),
            patient_responsibility_usd=_from_cents(patient_cents),
            annual_maximum_before_usd=_from_cents(outcome["max_before_cents"]),
            annual_maximum_after_usd=_from_cents(outcome["max_after_cents"]),
            denial_reason_code=outcome["denial_reason_code"],
            adjustment_group_code=outcome["adjustment_group_code"],
            adjustment_codes=[
                AdjustmentEntry(
                    code=item["code"],
                    group_code=item["group_code"],
                    amount_usd=_from_cents(item["amount_cents"]),
                )
                for item in outcome["adjustments"]
            ],
            basis_note=outcome["basis_note"],
        )

        self.config.decisions["{}:{}".format(new_id, decision_version)] = decision
        self.config.adjudications[adjudication_id] = adjudication
        self._refresh()
        return {
            "decision_id": decision.decision_id,
            "decision_version": decision.decision_version,
            "supersedes_version": decision.supersedes_version,
            "status": decision.status,
            "claim_id": decision.claim_id,
            "claim_version": decision.claim_version,
            "payer_id": decision.payer_id,
            "patient_ref": decision.patient_ref,
            "allowed_amount_usd": decision.allowed_amount_usd,
            "patient_responsibility_usd": decision.patient_responsibility_usd,
            "decision_date": decision.decision_date,
            "decided_at": decision.decided_at,
        }

    @tool
    def list_decisions(
        self,
        decision_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        claim_version: Optional[int] = None,
        status: Optional[Literal["PAID", "DENIED"]] = None,
        patient_ref: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        current_only: Optional[bool] = False,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """List decision versions with wire values, currentness, reversal and local adjudication basis.

        Read-only. Results are ordered by decided_at descending then decision_id ascending;
        current_only keeps only the highest decision_version of each decision thread.

        Args:
            decision_id: Exact decision thread ID filter.
            claim_id: Exact claim thread ID filter.
            claim_version: Exact claim version filter.
            status: PAID or DENIED filter.
            patient_ref: Exact patient reference filter.
            date_from: Inclusive decision_date lower bound, YYYY-MM-DD.
            date_to: Inclusive decision_date upper bound, YYYY-MM-DD.
            current_only: If true, return only the highest decision_version per decision_id.
            limit: Page size, 1-200; default 50.
            offset: Zero-based page offset; default 0.

        Returns:
            An object with items, total, limit and offset. Each item carries the twelve wire
            keys plus is_current, is_effective, decision_due_date, is_late, reversal and
            adjudication.
        """
        if current_only is None:
            current_only = False
        if not isinstance(current_only, bool):
            return _err("invalid_filter", "current_only must be a boolean.", "current_only")
        for name, value in (
            ("decision_id", decision_id),
            ("claim_id", claim_id),
            ("patient_ref", patient_ref),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_filter", "{} must be a string when supplied.".format(name), name)
        if claim_version is not None and (not _is_int(claim_version) or claim_version < 1):
            return _err("invalid_filter", "claim_version must be a positive integer when supplied.", "claim_version")
        if status is not None and (not isinstance(status, str) or status not in _DECISION_STATUSES):
            return _err("invalid_filter", "status must be PAID or DENIED when supplied.", "status")
        lower = None
        if date_from is not None:
            lower = _parse_date(date_from)
            if lower is None:
                return _err("invalid_filter", "date_from must be a calendar date in YYYY-MM-DD format.", "date_from")
        upper = None
        if date_to is not None:
            upper = _parse_date(date_to)
            if upper is None:
                return _err("invalid_filter", "date_to must be a calendar date in YYYY-MM-DD format.", "date_to")

        dec_max = self._decision_max_versions()
        selected = []
        for dec in self.config.decisions.values():
            if decision_id is not None and dec.decision_id != decision_id:
                continue
            if claim_id is not None and dec.claim_id != claim_id:
                continue
            if claim_version is not None and dec.claim_version != claim_version:
                continue
            if status is not None and dec.status != status:
                continue
            if patient_ref is not None and dec.patient_ref != patient_ref:
                continue
            decision_day = _parse_date(dec.decision_date)
            if lower is not None and (decision_day is None or decision_day < lower):
                continue
            if upper is not None and (decision_day is None or decision_day > upper):
                continue
            if current_only and dec_max.get(dec.decision_id) != dec.decision_version:
                continue
            selected.append(dec)

        def sort_key(dec: ClaimDecision):
            parsed = _parse_ts(dec.decided_at)
            stamp = -parsed.timestamp() if parsed is not None else 0.0
            return (stamp, dec.decision_id, dec.decision_version)

        selected.sort(key=sort_key)
        items = [self._decision_public(d) for d in selected]
        return self._paginate(items, limit, offset)

    @tool
    def get_decision(self, decision_id: str, decision_version: Optional[int] = None) -> dict:
        """Read one decision version, or the current version of its thread, with lineage and local basis.

        Read-only.

        Args:
            decision_id: Decision thread ID to read.
            decision_version: Exact decision version to read; omit for the highest version.

        Returns:
            The decision with the twelve wire keys plus is_current, is_effective,
            decision_due_date, is_late, reversal and adjudication (CARC/group codes and
            benefit usage), or an error object.
        """
        if not isinstance(decision_id, str) or not decision_id.strip():
            return _err("invalid_argument", "decision_id must be a non-empty string.", "decision_id")
        thread = [d for d in self.config.decisions.values() if d.decision_id == decision_id]
        if not thread:
            return _err(
                "decision_not_found",
                "No decision thread {} is held by the payer.".format(decision_id),
                "decision_id",
            )
        if decision_version is None:
            selected = max(thread, key=lambda d: d.decision_version)
        else:
            if not _is_int(decision_version) or decision_version < 1:
                return _err("invalid_argument", "decision_version must be a positive integer.", "decision_version")
            selected = next((d for d in thread if d.decision_version == decision_version), None)
            if selected is None:
                return _err(
                    "decision_not_found",
                    "Decision {} has no version {}; the highest held version is {}.".format(
                        decision_id, decision_version, max(d.decision_version for d in thread)
                    ),
                    "decision_version",
                )
        return self._decision_public(selected)

    @tool
    def get_benefit_reference(self) -> dict:
        """Read the static PLAN-021 benefit grid, fee schedule, windows and code catalogs.

        Read-only; no parameters.

        Returns:
            The plan_id, plan_name, participating practice and site, benefit year, annual
            maximum, deductible, patient coinsurance percentage, decision window, filing
            limit, fee_schedule, carc_catalog and group_codes used to explain a decision.
        """
        ref = self.config.benefit_reference
        return {
            "plan_id": ref.plan_id,
            "plan_name": ref.plan_name,
            "participating_practice_id": ref.participating_practice_id,
            "site_id": ref.site_id,
            "benefit_year": ref.benefit_year,
            "benefit_year_start": ref.benefit_year_start,
            "benefit_year_end": ref.benefit_year_end,
            "annual_maximum_usd": ref.annual_maximum_usd,
            "deductible_usd": ref.deductible_usd,
            "coinsurance_patient_pct": ref.coinsurance_patient_pct,
            "decision_window_days": ref.decision_window_days,
            "filing_limit_months": ref.filing_limit_months,
            "fee_schedule": [
                {
                    "procedure_code": entry.procedure_code,
                    "description": entry.description,
                    "allowed_amount_usd": entry.allowed_amount_usd,
                    "category": entry.category,
                }
                for entry in ref.fee_schedule
            ],
            "carc_catalog": [
                {"code": item.code, "description": item.description, "group_code": item.group_code}
                for item in ref.carc_catalog
            ],
            "group_codes": [{"code": item.code, "description": item.description} for item in ref.group_codes],
        }

    @tool
    def get_benefit_accumulation(self, patient_ref: str, benefit_year: int) -> dict:
        """Read the annual maximum and deductible ledger for a patient reference and benefit year.

        Read-only. Counts only effective PAID decisions: PAID status, highest decision_version
        of its thread, claiming the current claim_version of its claim thread, and without a
        local payment reversal.

        Args:
            patient_ref: Pseudonymous patient reference to total.
            benefit_year: Calendar benefit year, 2026 for this plan.

        Returns:
            The patient_ref, benefit_year, allowed_total_usd, paid_total_usd,
            deductible_applied_usd, annual_maximum_usd, remaining_annual_maximum_usd,
            remaining_deductible_usd and effective_decision_ids (decision_id:version strings).
        """
        if not isinstance(patient_ref, str) or not patient_ref.strip():
            return _err("invalid_argument", "patient_ref must be a non-empty string.", "patient_ref")
        if not _is_int(benefit_year) or benefit_year < 1:
            return _err("invalid_argument", "benefit_year must be a positive integer.", "benefit_year")
        ref = self.config.benefit_reference
        accumulation = self._accumulation(patient_ref, benefit_year)
        annual_max_cents = _to_cents(ref.annual_maximum_usd)
        deductible_cents = _to_cents(ref.deductible_usd)
        return {
            "patient_ref": patient_ref,
            "benefit_year": benefit_year,
            "allowed_total_usd": _from_cents(accumulation["allowed_cents"]),
            "paid_total_usd": _from_cents(accumulation["paid_cents"]),
            "deductible_applied_usd": _from_cents(accumulation["deductible_cents"]),
            "annual_maximum_usd": _from_cents(annual_max_cents),
            "remaining_annual_maximum_usd": _from_cents(max(0, annual_max_cents - accumulation["paid_cents"])),
            "remaining_deductible_usd": _from_cents(max(0, deductible_cents - accumulation["deductible_cents"])),
            "effective_decision_ids": accumulation["decision_ids"],
        }

    @tool
    def record_payment_reversal(
        self,
        decision_id: str,
        decision_version: int,
        reason: Literal["CLAIM_WITHDRAWN", "CLAIM_CORRECTED", "DECISION_AMENDED", "DECISION_CORRECTION"],
    ) -> dict:
        """Record a local recovery for a PAID decision version without altering the exported decision.

        Requires a PAID decision with no existing reversal. The reason must match the actual
        condition: CLAIM_WITHDRAWN when the highest claim version held for the decision's
        claim_id is WITHDRAWN, CLAIM_CORRECTED when a higher, non-withdrawn claim version exists,
        DECISION_AMENDED when a higher decision version exists, or DECISION_CORRECTION only for a
        still-current decision on a current, non-withdrawn claim version.

        Args:
            decision_id: Decision thread to reverse.
            decision_version: Exact PAID decision version to reverse.
            reason: CLAIM_WITHDRAWN, CLAIM_CORRECTED, DECISION_AMENDED, or DECISION_CORRECTION.

        Returns:
            The reversal_id, decision_id, decision_version, claim_id, claim_version,
            patient_ref, reason, recovered_amount_usd, reversal_date and recorded_at. The
            exported decision wire record is unchanged and becomes non-effective.
        """
        if not isinstance(decision_id, str) or not decision_id.strip():
            return _err("invalid_argument", "decision_id must be a non-empty string.", "decision_id")
        if not _is_int(decision_version) or decision_version < 1:
            return _err("invalid_argument", "decision_version must be a positive integer.", "decision_version")
        if not isinstance(reason, str) or reason not in _REVERSAL_REASONS:
            return _err(
                "invalid_argument",
                "reason must be CLAIM_WITHDRAWN, CLAIM_CORRECTED, DECISION_AMENDED, or DECISION_CORRECTION.",
                "reason",
            )

        decision = self.config.decisions.get("{}:{}".format(decision_id, decision_version))
        if decision is None:
            return _err(
                "decision_not_found",
                "Decision {} version {} is not held by the payer.".format(decision_id, decision_version),
                "decision_version",
            )
        if decision.status != "PAID":
            return _err(
                "not_paid",
                "Decision {} version {} is {}, so there is no plan payment to recover.".format(
                    decision_id, decision_version, decision.status
                ),
                "decision_version",
            )
        if self._reversal_for(decision_id, decision_version) is not None:
            return _err(
                "duplicate_reversal",
                "Decision {} version {} already has a recorded payment reversal.".format(decision_id, decision_version),
                "decision_version",
            )

        claim_max = self._claim_max_versions()
        dec_max = self._decision_max_versions()
        current_claim_version = claim_max.get(decision.claim_id)
        current_claim = (
            self.config.claims.get("{}:{}".format(decision.claim_id, current_claim_version))
            if current_claim_version is not None
            else None
        )
        if current_claim is None:
            computed_reason: Optional[str] = None
        elif current_claim.status == "WITHDRAWN":
            computed_reason = "CLAIM_WITHDRAWN"
        elif current_claim_version > decision.claim_version:
            computed_reason = "CLAIM_CORRECTED"
        elif dec_max.get(decision.decision_id, 0) > decision.decision_version:
            computed_reason = "DECISION_AMENDED"
        else:
            computed_reason = "DECISION_CORRECTION"

        if computed_reason is None:
            return _err(
                "reversal_reason_mismatch",
                "Decision {} version {} references claim {} version {}, which the payer no longer holds, so no "
                "reversal reason resolves; restore the claim version and retry.".format(
                    decision_id, decision_version, decision.claim_id, decision.claim_version
                ),
                "reason",
            )
        if reason != computed_reason:
            return _err(
                "reversal_reason_mismatch",
                "reason {} does not apply to decision {} version {}: claim {} is at version {} with status {} and the "
                "highest decision version is {}, so the applicable reason is {}.".format(
                    reason,
                    decision_id,
                    decision_version,
                    decision.claim_id,
                    current_claim_version,
                    current_claim.status,
                    dec_max.get(decision.decision_id),
                    computed_reason,
                ),
                "reason",
            )

        now = self._now_utc()
        if now is None:
            return _err("invalid_clock", "The payer clock is not a valid ISO 8601 timestamp.", "current_time")
        year = self._chicago_year()
        reversal_id = self._next_id(
            "reversal_seq", "REV-{}".format(year), set(self.config.reversals.keys())
        )
        recovered_cents = _to_cents(decision.allowed_amount_usd) - _to_cents(decision.patient_responsibility_usd)
        reversal = PaymentReversal(
            reversal_id=reversal_id,
            decision_id=decision.decision_id,
            decision_version=decision.decision_version,
            claim_id=decision.claim_id,
            claim_version=decision.claim_version,
            patient_ref=decision.patient_ref,
            reason=reason,
            recovered_amount_usd=_from_cents(recovered_cents),
            reversal_date=_chicago_dt(now).date().isoformat(),
            recorded_at=self.config.current_time,
        )
        self.config.reversals[reversal_id] = reversal
        self._refresh()
        return self._reversal_public(reversal)

    @tool
    def list_payment_reversals(
        self,
        decision_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        patient_ref: Optional[str] = None,
        reason: Optional[
            Literal["CLAIM_WITHDRAWN", "CLAIM_CORRECTED", "DECISION_AMENDED", "DECISION_CORRECTION"]
        ] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """List local payment reversals for audit and released benefit usage.

        Read-only. Results are ordered by recorded_at descending then reversal_id ascending.

        Args:
            decision_id: Exact decision thread ID filter.
            claim_id: Exact claim thread ID filter.
            patient_ref: Exact patient reference filter.
            reason: CLAIM_WITHDRAWN, CLAIM_CORRECTED, DECISION_AMENDED, or DECISION_CORRECTION filter.
            date_from: Inclusive reversal_date lower bound, YYYY-MM-DD.
            date_to: Inclusive reversal_date upper bound, YYYY-MM-DD.
            limit: Page size, 1-200; default 50.
            offset: Zero-based page offset; default 0.

        Returns:
            An object with items (reversal_id, decision_id, decision_version, claim_id,
            claim_version, patient_ref, reason, recovered_amount_usd, reversal_date,
            recorded_at), total, limit and offset.
        """
        for name, value in (
            ("decision_id", decision_id),
            ("claim_id", claim_id),
            ("patient_ref", patient_ref),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_filter", "{} must be a string when supplied.".format(name), name)
        if reason is not None and (not isinstance(reason, str) or reason not in _REVERSAL_REASONS):
            return _err(
                "invalid_filter",
                "reason must be CLAIM_WITHDRAWN, CLAIM_CORRECTED, DECISION_AMENDED, or DECISION_CORRECTION when supplied.",
                "reason",
            )
        lower = None
        if date_from is not None:
            lower = _parse_date(date_from)
            if lower is None:
                return _err("invalid_filter", "date_from must be a calendar date in YYYY-MM-DD format.", "date_from")
        upper = None
        if date_to is not None:
            upper = _parse_date(date_to)
            if upper is None:
                return _err("invalid_filter", "date_to must be a calendar date in YYYY-MM-DD format.", "date_to")

        selected = []
        for rev in self.config.reversals.values():
            if decision_id is not None and rev.decision_id != decision_id:
                continue
            if claim_id is not None and rev.claim_id != claim_id:
                continue
            if patient_ref is not None and rev.patient_ref != patient_ref:
                continue
            if reason is not None and rev.reason != reason:
                continue
            reversal_day = _parse_date(rev.reversal_date)
            if lower is not None and (reversal_day is None or reversal_day < lower):
                continue
            if upper is not None and (reversal_day is None or reversal_day > upper):
                continue
            selected.append(rev)

        def sort_key(rev: PaymentReversal):
            parsed = _parse_ts(rev.recorded_at)
            stamp = -parsed.timestamp() if parsed is not None else 0.0
            return (stamp, rev.reversal_id)

        selected.sort(key=sort_key)
        items = [self._reversal_public(r) for r in selected]
        return self._paginate(items, limit, offset)


TOOL_CLASS = NorthlandDentalPlan

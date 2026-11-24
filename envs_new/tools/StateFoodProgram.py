"""StateFoodProgram — TEFAP state program office console for the Harvest Bend, Wisconsin network.

The state imports the food bank's versioned reimbursement claims, binds each claim to an eligible
recipient agency from its own agreement ledger, adjudicates eligible pounds against state periods,
rates and fiscal-year suballocations, and exports versioned PAID or VOID remittance advices.
"""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CENT = Decimal("0.01")
MAX_MONEY = Decimal("1000000000")
MAX_POUNDS = 100000000
OPENING_TIME = "2026-03-02T14:00:00+00:00"


# ---------------------------------------------------------------------------
# small module-level helpers
# ---------------------------------------------------------------------------
def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the native refusal envelope."""
    error = {"code": code, "message": message}
    if field:
        error["field"] = field
    return {"error": error}


def _cents(value) -> int:
    """Exact integer cents for a stored decimal amount."""
    return int((Decimal(str(value)) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _money_float(value) -> float:
    """Round a money value half-up to cents and return a JSON-compatible float."""
    return float(Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP))


def _as_date(value) -> Optional[date]:
    """Parse a strict ISO 8601 calendar date string."""
    if isinstance(value, datetime) or not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _as_int(value) -> Optional[int]:
    """Accept a JSON integer (or an integral float) and reject everything else."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _nth_sunday(year: int, month: int, n: int) -> date:
    """The nth Sunday of a month (used for the US Central daylight-saving rule)."""
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------
class ProgramCode(BaseModel):
    """A TEFAP program code the state accepts on the claim wire."""

    code: Literal["TEFAP"] = Field(default="TEFAP", description="Program code accepted on reimbursement_claim wires; TEFAP only.")
    state_program_id: str = Field(default="TEFAP-WI", description="State program instance identifier, e.g. TEFAP-WI.")


class ProgramPeriod(BaseModel):
    """One of the state's claim cycles; a claim period must equal a stored cycle exactly."""

    period_code: str = Field(default="", description="Calendar-quarter code, e.g. 2025-Q4 or 2026-Q1.")
    program: Literal["TEFAP"] = Field(default="TEFAP", description="Program the cycle belongs to; TEFAP only.")
    period_start: str = Field(default="", description="First day of the cycle, ISO 8601 America/Chicago calendar date.")
    period_end: str = Field(default="", description="Last day of the cycle; a claim ending later than today is not importable.")


class ReimbursementRate(BaseModel):
    """State policy rate fixing the allowable administrative amount per approved pound."""

    rate_id: str = Field(default="", description="Rate row identifier, e.g. RATE-TEFAP-2025.")
    program: Literal["TEFAP"] = Field(default="TEFAP", description="Program the rate applies to; TEFAP only.")
    effective_from: str = Field(default="", description="First day the rate applies, ISO 8601 date.")
    effective_to: str = Field(default="", description="Last day the rate applies, ISO 8601 date.")
    rate_usd_per_pound: float = Field(default=0.0, ge=0, description="USD per whole pound, up to four decimals; multiplied by approved pounds and rounded half-up to cents.")


class EraAgreement(BaseModel):
    """State agreement ledger row for an eligible recipient agency (ERA)."""

    era_id: str = Field(default="", description="Agreement ledger identifier used as the claim binding value, e.g. HB-FB-001.")
    legal_name: str = Field(default="", description="Legal name of the agency, e.g. Harvest Bend Food Bank.")
    program: Literal["TEFAP"] = Field(default="TEFAP", description="Program the agreement covers; TEFAP only.")
    agreement_type: Literal["EMERGENCY_FEEDING_ORGANIZATION", "OTHER_ERA"] = Field(default="EMERGENCY_FEEDING_ORGANIZATION", description="Agreement type; affects only the pass-through indicator, never eligibility.")
    effective_date: str = Field(default="", description="First day the agreement covers, ISO 8601 date.")
    expiry_date: str = Field(default="", description="Last day the agreement covers; a claim period must fall entirely inside effective_date..expiry_date.")


class AdminFundAllocation(BaseModel):
    """Per-ERA administrative suballocation for a federal fiscal year (Oct 1 - Sep 30)."""

    allocation_id: str = Field(default="", description="Allocation ledger row identifier, e.g. AFA-2026-HBFB.")
    program: Literal["TEFAP"] = Field(default="TEFAP", description="Program the allocation belongs to; TEFAP only.")
    fiscal_year: int = Field(default=2026, ge=2000, description="Federal fiscal year label; FFY2026 runs 2025-10-01 to 2026-09-30.")
    fiscal_year_start: str = Field(default="", description="First day of the fiscal year; a payment counts when its paid_date falls inside this window.")
    fiscal_year_end: str = Field(default="", description="Last day of the fiscal year, ISO 8601 date.")
    era_id: str = Field(default="", description="Agency holding the suballocation; must be an EraAgreement identifier.")
    state_allocation_usd: float = Field(default=0.0, ge=0, description="State TEFAP administrative allocation for the fiscal year, USD.")
    pass_through_floor_pct: int = Field(default=40, ge=0, le=100, description="Readback indicator of the 40 percent pass-through floor; exceeding the floor is never an error.")
    suballocation_usd: float = Field(default=0.0, ge=0, description="Amount suballocated to this agency for the fiscal year, USD.")


class ReceivedClaimVersion(BaseModel):
    """The state's immutable copy of one reimbursement_claim wire version."""

    record_key: str = Field(default="", description="Collection key, always '<claim_id>#v<version>'.")
    claim_id: str = Field(default="", description="Business identifier from the wire, e.g. CLM-2025-Q4-012; fixed across all versions.")
    version: int = Field(default=1, ge=1, description="Positive integer wire version; the highest stored version per claim_id is current.")
    previous_version: Optional[int] = Field(default=None, description="Immediately prior version under the same claim_id; null only on version 1, the sole nullable wire field.")
    status: Literal["SUBMITTED"] = Field(default="SUBMITTED", description="Wire status; the reimbursement_claim contract defines only SUBMITTED.")
    program: Literal["TEFAP"] = Field(default="TEFAP", description="Program code from the wire; the only accepted value is TEFAP.")
    period_start: str = Field(default="", description="First calendar day of the claim period, ISO 8601 America/Chicago calendar date.")
    period_end: str = Field(default="", description="Last calendar day of the claim period; matched against ProgramPeriod.")
    eligible_pounds: int = Field(default=0, ge=0, description="Whole pounds the food bank claims as eligible, non-negative.")
    claim_amount_usd: float = Field(default=0.0, ge=0, description="Claimed administrative amount in USD with at most two decimals, non-negative.")
    period_code: str = Field(default="", description="Local only: the ProgramPeriod matched by period_start/period_end, e.g. 2025-Q4.")
    received_at: str = Field(default="", description="Local only: ISO 8601 UTC instant the version was imported.")
    is_current: bool = Field(default=True, description="Local only: true for the highest stored version of this claim_id.")
    bound_era_id: Optional[str] = Field(default=None, description="Local only claimant binding to an EraAgreement, outside the wire; null until assign_claim_era binds the claim.")


class ClaimReviewDecision(BaseModel):
    """The state's adjudication of exactly one claim version."""

    decision_id: str = Field(default="", description="State-assigned identifier, e.g. DEC-2026-0001.")
    claim_id: str = Field(default="", description="The received claim this decision adjudicates.")
    claim_version: int = Field(default=1, ge=1, description="The exact claim version pinned by this decision.")
    era_id: str = Field(default="", description="Claimant ERA bound to the claim at decision time; a later rebinding retires the decision.")
    outcome: Literal["APPROVED", "ADJUSTED", "DENIED"] = Field(default="APPROVED", description="Derived outcome: APPROVED, ADJUSTED or DENIED.")
    approved_eligible_pounds: int = Field(default=0, ge=0, description="Pounds the state approves, 0 to the claimed eligible_pounds.")
    approved_amount_usd: float = Field(default=0.0, ge=0, description="Derived: rate x approved pounds rounded half-up to cents, capped at the claimed amount.")
    rate_id: str = Field(default="", description="ReimbursementRate row whose effective window contains the claim period.")
    rate_usd_per_pound: float = Field(default=0.0, ge=0, description="The applied rate value in USD per pound, copied from the rate row.")
    decided_at: str = Field(default="", description="ISO 8601 UTC instant the decision was recorded.")
    status: Literal["ACTIVE", "SUPERSEDED"] = Field(default="ACTIVE", description="ACTIVE or SUPERSEDED; only ACTIVE decisions can feed a new advice draft.")


class RemittanceDraft(BaseModel):
    """An unsent advice change that consumes no wire version until it is exported."""

    draft_id: str = Field(default="", description="State-assigned draft identifier, e.g. DRF-2026-0001; reused when the same target is re-prepared.")
    target_advice_id: Optional[str] = Field(default=None, description="Existing advice being corrected or voided; null for a brand new advice.")
    base_version: Optional[int] = Field(default=None, description="Current advice version the correction was prepared against; null for a brand new advice.")
    decision_id: str = Field(default="", description="Authorizing ClaimReviewDecision; for corrections, the decision the advice was originally built from.")
    claim_id: str = Field(default="", description="Claim being paid.")
    claim_version: int = Field(default=1, ge=1, description="Claim version being paid; fixed for a correction of an existing advice.")
    status: Literal["PAID", "VOID"] = Field(default="PAID", description="Intended wire status: PAID or VOID.")
    paid_amount_usd: float = Field(default=0.0, ge=0, description="Intended paid amount in USD; for VOID it repeats the current advice version's value.")
    paid_date: str = Field(default="", description="Intended payment date, America/Chicago calendar date.")
    prepared_at: str = Field(default="", description="ISO 8601 UTC instant the draft was first prepared.")
    updated_at: str = Field(default="", description="ISO 8601 UTC instant the draft was last replaced.")


class RemittanceAdviceVersion(BaseModel):
    """One immutable version of the outbound remittance_advice wire."""

    record_key: str = Field(default="", description="Collection key, always '<advice_id>#v<version>'.")
    advice_id: str = Field(default="", description="State-assigned advice identifier, e.g. REM-2026-0001; fixed across versions, never reused after a void.")
    version: int = Field(default=1, ge=1, description="Positive integer wire version.")
    previous_version: Optional[int] = Field(default=None, description="Immediately prior version under the same advice_id; null only on version 1.")
    status: Literal["PAID", "VOID"] = Field(default="PAID", description="PAID or VOID; VOID is terminal for the advice_id.")
    claim_id: str = Field(default="", description="Paid claim, fixed across versions of this advice.")
    claim_version: int = Field(default=1, ge=1, description="Paid claim version, fixed across versions of this advice.")
    paid_amount_usd: float = Field(default=0.0, ge=0, description="Paid administrative amount in USD, two decimals; a VOID version repeats the paid version's value.")
    paid_date: str = Field(default="", description="Payment calendar date in America/Chicago; on or after the claim period_end and never after the current local date.")
    decision_id: str = Field(default="", description="Local only: the ClaimReviewDecision that authorized the advice.")
    era_id: str = Field(default="", description="Local only: ERA charged for the payment, captured from the claim binding at export.")
    exported_at: str = Field(default="", description="Local only: ISO 8601 UTC instant this version was exported.")
    is_current: bool = Field(default=True, description="Local only: true for the highest version of this advice_id.")


# ---------------------------------------------------------------------------
# shipped reference data
# ---------------------------------------------------------------------------
def _default_programs() -> Dict[str, ProgramCode]:
    return {"TEFAP": ProgramCode(code="TEFAP", state_program_id="TEFAP-WI")}


def _default_periods() -> Dict[str, ProgramPeriod]:
    rows = [
        ("2025-Q4", "2025-10-01", "2025-12-31"),
        ("2026-Q1", "2026-01-01", "2026-03-31"),
        ("2026-Q2", "2026-04-01", "2026-06-30"),
        ("2026-Q3", "2026-07-01", "2026-09-30"),
        ("2026-Q4", "2026-10-01", "2026-12-31"),
    ]
    return {
        code: ProgramPeriod(period_code=code, program="TEFAP", period_start=start, period_end=end)
        for code, start, end in rows
    }


def _default_rates() -> Dict[str, ReimbursementRate]:
    return {
        "RATE-TEFAP-2025": ReimbursementRate(
            rate_id="RATE-TEFAP-2025",
            program="TEFAP",
            effective_from="2025-10-01",
            effective_to="2025-12-31",
            rate_usd_per_pound=0.22,
        ),
        "RATE-TEFAP-2026": ReimbursementRate(
            rate_id="RATE-TEFAP-2026",
            program="TEFAP",
            effective_from="2026-01-01",
            effective_to="2026-12-31",
            rate_usd_per_pound=0.25,
        ),
    }


def _default_era_agreements() -> Dict[str, EraAgreement]:
    return {
        "HB-FB-001": EraAgreement(
            era_id="HB-FB-001",
            legal_name="Harvest Bend Food Bank",
            program="TEFAP",
            agreement_type="EMERGENCY_FEEDING_ORGANIZATION",
            effective_date="2025-10-01",
            expiry_date="2026-09-30",
        ),
        "CAI-002": EraAgreement(
            era_id="CAI-002",
            legal_name="Community Action, Inc.",
            program="TEFAP",
            agreement_type="OTHER_ERA",
            effective_date="2026-01-01",
            expiry_date="2026-12-31",
        ),
    }


def _default_allocations() -> Dict[str, AdminFundAllocation]:
    rows = [
        ("AFA-2026-HBFB", "HB-FB-001", 2026, "2025-10-01", "2026-09-30", 240000.0, 85000.0),
        ("AFA-2026-CAI", "CAI-002", 2026, "2025-10-01", "2026-09-30", 240000.0, 12000.0),
        ("AFA-2027-HBFB", "HB-FB-001", 2027, "2026-10-01", "2027-09-30", 240000.0, 85000.0),
        ("AFA-2027-CAI", "CAI-002", 2027, "2026-10-01", "2027-09-30", 240000.0, 12000.0),
    ]
    return {
        allocation_id: AdminFundAllocation(
            allocation_id=allocation_id,
            program="TEFAP",
            fiscal_year=fiscal_year,
            fiscal_year_start=start,
            fiscal_year_end=end,
            era_id=era_id,
            state_allocation_usd=state_allocation,
            pass_through_floor_pct=40,
            suballocation_usd=suballocation,
        )
        for allocation_id, era_id, fiscal_year, start, end, state_allocation, suballocation in rows
    }


class StateFoodProgramConfig(BaseModel):
    """Complete state program office state: received wires, local decisions, drafts and exported advices."""

    current_time: str = Field(default=OPENING_TIME, description="Current instant, ISO 8601 UTC; tools stamp new records with it and derive the America/Chicago local date from it.")
    programs: Dict[str, ProgramCode] = Field(default_factory=_default_programs, description="Program catalog keyed by program code.")
    periods: Dict[str, ProgramPeriod] = Field(default_factory=_default_periods, description="TEFAP-WI claim cycles keyed by period_code.")
    rates: Dict[str, ReimbursementRate] = Field(default_factory=_default_rates, description="State reimbursement rate rows keyed by rate_id.")
    era_agreements: Dict[str, EraAgreement] = Field(default_factory=_default_era_agreements, description="ERA agreement ledger keyed by era_id.")
    allocations: Dict[str, AdminFundAllocation] = Field(default_factory=_default_allocations, description="Fiscal-year suballocations keyed by allocation_id.")
    claims: Dict[str, ReceivedClaimVersion] = Field(default_factory=dict, description="Imported claim versions keyed by '<claim_id>#v<version>'.")
    claim_decisions: Dict[str, ClaimReviewDecision] = Field(default_factory=dict, description="Recorded review decisions keyed by decision_id.")
    remittance_drafts: Dict[str, RemittanceDraft] = Field(default_factory=dict, description="Pending unsent advice changes keyed by draft_id.")
    remittance_advices: Dict[str, RemittanceAdviceVersion] = Field(default_factory=dict, description="Exported advice versions keyed by '<advice_id>#v<version>'.")
    decision_seq: int = Field(default=0, ge=0, description="Counter for state-assigned decision identifiers.")
    draft_seq: int = Field(default=0, ge=0, description="Counter for state-assigned draft identifiers.")
    advice_seq: int = Field(default=0, ge=0, description="Counter for state-assigned advice identifiers.")


DATABASE_SCHEMA = [
    ProgramCode,
    ProgramPeriod,
    ReimbursementRate,
    EraAgreement,
    AdminFundAllocation,
    ReceivedClaimVersion,
    ClaimReviewDecision,
    RemittanceDraft,
    RemittanceAdviceVersion,
    StateFoodProgramConfig,
]


AUTHORING_POLICY = {
    "seed": ["/claims", "/programs", "/periods", "/rates", "/era_agreements", "/allocations"],
    "advance": [],
    "protected": [],
    "collections": {
        "/claims": {"key": "record_key"},
        "/claim_decisions": {"key": "decision_id", "counter": "/decision_seq"},
        "/remittance_drafts": {"key": "draft_id", "counter": "/draft_seq"},
        "/remittance_advices": {"key": "record_key", "counter": "/advice_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks claim identity, period links or version currentness."""
    claims = after.get("claims", {}) or {}
    periods = after.get("periods", {}) or {}
    eras = after.get("era_agreements", {}) or {}
    families: Dict[str, List[dict]] = {}

    for key, row in claims.items():
        claim_id = row.get("claim_id")
        version = row.get("version")
        if key != f"{claim_id}#v{version}":
            raise ValueError(f"claims['{key}']: record_key must be '{claim_id}#v{version}'")
        period = periods.get(row.get("period_code"))
        if period is None:
            raise ValueError(
                f"claim {claim_id} v{version}: period_code '{row.get('period_code')}' is not a stored period; "
                f"use one of {sorted(periods)}"
            )
        if period.get("period_start") != row.get("period_start") or period.get("period_end") != row.get("period_end"):
            raise ValueError(
                f"claim {claim_id} v{version}: period_start/period_end {row.get('period_start')}..{row.get('period_end')} "
                f"must equal period {row.get('period_code')} "
                f"{period.get('period_start')}..{period.get('period_end')}"
            )
        previous = row.get("previous_version")
        if version == 1 and previous is not None:
            raise ValueError(f"claim {claim_id} v1: previous_version must be null, got {previous}")
        if version != 1:
            if previous != version - 1:
                raise ValueError(f"claim {claim_id} v{version}: previous_version must be {version - 1}, got {previous}")
            if f"{claim_id}#v{version - 1}" not in claims:
                raise ValueError(
                    f"claim {claim_id} v{version}: previous version {version - 1} must be stored as "
                    f"'{claim_id}#v{version - 1}'"
                )
        families.setdefault(claim_id, []).append(row)

    for claim_id in sorted(families):
        rows = families[claim_id]
        top = max(r["version"] for r in rows)
        for row in rows:
            expected = row["version"] == top
            if bool(row.get("is_current")) != expected:
                raise ValueError(
                    f"claim {claim_id} v{row['version']}: is_current must be {expected} because version {top} is current"
                )
        bindings = sorted({r.get("bound_era_id") for r in rows if r.get("bound_era_id") is not None})
        if len(bindings) > 1:
            raise ValueError(
                f"claim {claim_id}: bound_era_id must be identical on every stored version, got {bindings}"
            )
        if bindings and bindings[0] not in eras:
            raise ValueError(
                f"claim {claim_id}: bound_era_id '{bindings[0]}' is not in era_agreements; use one of {sorted(eras)}"
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class StateFoodProgram:
    """TEFAP state program office console for the Harvest Bend, Wisconsin network."""

    def __init__(self, config: dict):
        self.config = StateFoodProgramConfig(**config)

    # -------------------- clock --------------------
    def _now(self) -> datetime:
        raw = self.config.current_time
        try:
            parsed = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            parsed = datetime(2026, 3, 2, 14, 0, 0, tzinfo=timezone.utc)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _central(instant: datetime) -> datetime:
        """America/Chicago wall clock: CST (UTC-6) / CDT (UTC-5) by the US DST rule."""
        start = datetime.combine(_nth_sunday(instant.year, 3, 2), time(8, 0), tzinfo=timezone.utc)
        end = datetime.combine(_nth_sunday(instant.year, 11, 1), time(7, 0), tzinfo=timezone.utc)
        offset = -5 if start <= instant < end else -6
        return instant + timedelta(hours=offset)

    def _local_date(self) -> date:
        return self._central(self._now()).date()

    def _utc_stamp(self, instant: datetime) -> str:
        return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _now_stamp(self) -> str:
        return self._utc_stamp(self._now())

    # -------------------- lookups --------------------
    def _claim(self, claim_id: str, version: int) -> Optional[ReceivedClaimVersion]:
        return self.config.claims.get(f"{claim_id}#v{version}")

    def _claim_family(self, claim_id: str) -> List[ReceivedClaimVersion]:
        return sorted(
            (c for c in self.config.claims.values() if c.claim_id == claim_id),
            key=lambda c: c.version,
        )

    def _top_version(self, claim_id: str) -> int:
        versions = [c.version for c in self.config.claims.values() if c.claim_id == claim_id]
        return max(versions) if versions else 0

    def _period_for(self, start: str, end: str) -> Optional[ProgramPeriod]:
        for code in sorted(self.config.periods):
            period = self.config.periods[code]
            if period.period_start == start and period.period_end == end:
                return period
        return None

    def _rate_for(self, start: str, end: str) -> Optional[ReimbursementRate]:
        for rate_id in sorted(self.config.rates):
            rate = self.config.rates[rate_id]
            if rate.effective_from <= start and rate.effective_to >= end:
                return rate
        return None

    def _allocation_for(self, era_id: str, period_end: str) -> Optional[AdminFundAllocation]:
        for allocation_id in sorted(self.config.allocations):
            allocation = self.config.allocations[allocation_id]
            if allocation.era_id != era_id:
                continue
            if allocation.fiscal_year_start <= period_end <= allocation.fiscal_year_end:
                return allocation
        return None

    def _agreement_state(self, claim: ReceivedClaimVersion) -> Tuple[Optional[EraAgreement], str]:
        era_id = claim.bound_era_id
        if not era_id:
            return None, "NO_ERA_BOUND"
        era = self.config.era_agreements.get(era_id)
        if era is None:
            return None, "ERA_NOT_FOUND"
        if era.program != claim.program:
            return era, "AGREEMENT_NOT_COVERING_PERIOD"
        if not (era.effective_date <= claim.period_start and era.expiry_date >= claim.period_end):
            return era, "AGREEMENT_NOT_COVERING_PERIOD"
        return era, "OK"

    def _current_advices(self) -> List[RemittanceAdviceVersion]:
        latest: Dict[str, RemittanceAdviceVersion] = {}
        for advice_id, version, row in sorted(
            ((a.advice_id, a.version, a) for a in self.config.remittance_advices.values()),
            key=lambda item: (item[0], item[1]),
        ):
            latest[advice_id] = row
        return [latest[key] for key in sorted(latest)]

    def _current_advice(self, advice_id: str) -> Optional[RemittanceAdviceVersion]:
        rows = [a for a in self.config.remittance_advices.values() if a.advice_id == advice_id]
        return max(rows, key=lambda a: a.version) if rows else None

    def _active_advice_for_claim_version(self, claim_id: str, claim_version: int) -> Optional[RemittanceAdviceVersion]:
        for advice in self._current_advices():
            if advice.claim_id == claim_id and advice.claim_version == claim_version and advice.status == "PAID":
                return advice
        return None

    def _paid_for_claim(self, claim_id: str, exclude_advice_id: Optional[str] = None) -> Decimal:
        total = Decimal("0")
        for advice in self._current_advices():
            if advice.status != "PAID" or advice.claim_id != claim_id:
                continue
            if exclude_advice_id is not None and advice.advice_id == exclude_advice_id:
                continue
            total += Decimal(str(advice.paid_amount_usd))
        return total

    def _paid_for_era(
        self,
        era_id: str,
        fiscal_year_start: str,
        fiscal_year_end: str,
        exclude_advice_id: Optional[str] = None,
    ) -> Decimal:
        total = Decimal("0")
        for advice in self._current_advices():
            if advice.status != "PAID" or advice.era_id != era_id:
                continue
            if exclude_advice_id is not None and advice.advice_id == exclude_advice_id:
                continue
            if not (fiscal_year_start <= advice.paid_date <= fiscal_year_end):
                continue
            total += Decimal(str(advice.paid_amount_usd))
        return total

    def _active_decision(self, claim_id: str, claim_version: int) -> Optional[ClaimReviewDecision]:
        rows = sorted(self.config.claim_decisions.values(), key=lambda d: (d.decided_at, d.decision_id))
        for decision in rows:
            if decision.claim_id == claim_id and decision.claim_version == claim_version and decision.status == "ACTIVE":
                return decision
        return None

    def _next_id(self, counter_attr: str, prefix: str, taken) -> Tuple[str, int]:
        seq = int(getattr(self.config, counter_attr))
        while True:
            seq += 1
            candidate = f"{prefix}-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _err_int(self, value, field: str, minimum: int) -> Optional[dict]:
        parsed = _as_int(value)
        if parsed is None or parsed < minimum:
            return _refuse("invalid_value", f"{field} must be an integer of at least {minimum}", field)
        return None

    @staticmethod
    def _check_money(value, field: str, allow_zero: bool, max_places: int = 2) -> Optional[dict]:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return _refuse("invalid_value", f"{field} must be a JSON number in USD", field)
        dec = Decimal(str(value))
        if not dec.is_finite():
            return _refuse("invalid_value", f"{field} must be a finite number", field)
        if dec < 0 or (dec == 0 and not allow_zero):
            qualifier = "non-negative" if allow_zero else "greater than 0"
            return _refuse("invalid_value", f"{field} must be {qualifier}", field)
        if dec >= MAX_MONEY:
            return _refuse("invalid_value", f"{field} must be less than {int(MAX_MONEY)} USD", field)
        if -dec.as_tuple().exponent > max_places:
            return _refuse("invalid_value", f"{field} must have at most {max_places} decimal places", field)
        return None

    def _validate_paid_date(self, claim: ReceivedClaimVersion, value) -> Optional[dict]:
        parsed = _as_date(value)
        if parsed is None:
            return _refuse("invalid_date", "paid_date must be an ISO 8601 calendar date (YYYY-MM-DD)", "paid_date")
        if parsed < date.fromisoformat(claim.period_end):
            return _refuse(
                "invalid_paid_date",
                f"paid_date {parsed.isoformat()} is before the claim period_end {claim.period_end}",
                "paid_date",
            )
        today = self._local_date()
        if parsed > today:
            return _refuse(
                "invalid_paid_date",
                f"paid_date {parsed.isoformat()} is after the current local date {today.isoformat()}",
                "paid_date",
            )
        return None

    # -------------------- serializers --------------------
    def _claim_row(self, claim: ReceivedClaimVersion) -> dict:
        return {
            "claim_id": claim.claim_id,
            "version": claim.version,
            "previous_version": claim.previous_version,
            "status": claim.status,
            "program": claim.program,
            "period_start": claim.period_start,
            "period_end": claim.period_end,
            "eligible_pounds": claim.eligible_pounds,
            "claim_amount_usd": _money_float(claim.claim_amount_usd),
            "period_code": claim.period_code,
            "received_at": claim.received_at,
            "is_current": claim.version == self._top_version(claim.claim_id),
            "bound_era_id": claim.bound_era_id,
        }

    @staticmethod
    def _decision_row(decision: ClaimReviewDecision) -> dict:
        return {
            "decision_id": decision.decision_id,
            "claim_id": decision.claim_id,
            "claim_version": decision.claim_version,
            "era_id": decision.era_id,
            "outcome": decision.outcome,
            "approved_eligible_pounds": decision.approved_eligible_pounds,
            "approved_amount_usd": _money_float(decision.approved_amount_usd),
            "rate_id": decision.rate_id,
            "rate_usd_per_pound": decision.rate_usd_per_pound,
            "decided_at": decision.decided_at,
            "status": decision.status,
        }

    @staticmethod
    def _draft_row(draft: RemittanceDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "target_advice_id": draft.target_advice_id,
            "base_version": draft.base_version,
            "decision_id": draft.decision_id,
            "claim_id": draft.claim_id,
            "claim_version": draft.claim_version,
            "status": draft.status,
            "paid_amount_usd": _money_float(draft.paid_amount_usd),
            "paid_date": draft.paid_date,
            "prepared_at": draft.prepared_at,
            "updated_at": draft.updated_at,
        }

    def _advice_row(self, advice: RemittanceAdviceVersion) -> dict:
        current = self._current_advice(advice.advice_id)
        return {
            "advice_id": advice.advice_id,
            "version": advice.version,
            "previous_version": advice.previous_version,
            "status": advice.status,
            "claim_id": advice.claim_id,
            "claim_version": advice.claim_version,
            "paid_amount_usd": _money_float(advice.paid_amount_usd),
            "paid_date": advice.paid_date,
            "decision_id": advice.decision_id,
            "era_id": advice.era_id,
            "exported_at": advice.exported_at,
            "is_current": current is not None and current.version == advice.version,
        }

    @staticmethod
    def _advice_wire(advice: RemittanceAdviceVersion) -> dict:
        return {
            "advice_id": advice.advice_id,
            "version": advice.version,
            "previous_version": advice.previous_version,
            "status": advice.status,
            "claim_id": advice.claim_id,
            "claim_version": advice.claim_version,
            "paid_amount_usd": _money_float(advice.paid_amount_usd),
            "paid_date": advice.paid_date,
        }

    # ==================================================================
    # tools
    # ==================================================================
    @tool
    def import_reimbursement_claim(
        self,
        claim_id: str,
        version: int,
        previous_version: Optional[int],
        status: Literal["SUBMITTED"],
        program: Literal["TEFAP"],
        period_start: str,
        period_end: str,
        eligible_pounds: int,
        claim_amount_usd: float,
    ) -> dict:
        """Import one versioned TEFAP reimbursement_claim wire exactly as the food bank sent it.

        The complete wire is validated before anything is stored: previous_version is the only nullable
        key and must be null exactly on version 1 (otherwise version-1, which must already be stored);
        status must be SUBMITTED and program TEFAP; period_start/period_end must equal a stored TEFAP-WI
        claim period whose end is not after the current America/Chicago date; eligible_pounds is a
        non-negative whole number of pounds and claim_amount_usd a non-negative USD amount with at most
        two decimals. The stored version is immutable, the highest version of a claim_id becomes current,
        and ACTIVE decisions pinned to lower versions are retired. A duplicate or value-conflicting
        version is refused with no write.

        Args:
            claim_id: Wire business identifier, e.g. CLM-2025-Q4-012; fixed across versions.
            version: Positive integer wire version; 1 on first submission.
            previous_version: Immediately prior version under the same claim_id; null only when version is 1.
            status: Wire status; SUBMITTED is the only accepted value.
            program: Program code; TEFAP is the only accepted value.
            period_start: First day of the claim period, ISO 8601 date (YYYY-MM-DD).
            period_end: Last day of the claim period; must equal a stored period and not be in the future.
            eligible_pounds: Whole pounds claimed as eligible, 0 or more.
            claim_amount_usd: Claimed administrative amount in USD, 0 or more, at most two decimals.

        Returns:
            The stored version with period_code, received_at, is_current and bound_era_id (null until
            assign_claim_era binds the claim), or an error envelope with code and field.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _refuse("invalid_value", "claim_id must be a non-empty string", "claim_id")
        err = self._err_int(version, "version", 1)
        if err:
            return err
        version = _as_int(version)
        if previous_version is not None:
            err = self._err_int(previous_version, "previous_version", 1)
            if err:
                return err
            previous_version = _as_int(previous_version)
        if status != "SUBMITTED":
            return _refuse("invalid_value", "status must be SUBMITTED; no other claim status exists on the wire", "status")
        if not isinstance(program, str) or program not in self.config.programs:
            return _refuse("invalid_value", f"program must be one of {sorted(self.config.programs)}", "program")
        start_date = _as_date(period_start)
        if start_date is None:
            return _refuse("invalid_date", "period_start must be an ISO 8601 calendar date (YYYY-MM-DD)", "period_start")
        end_date = _as_date(period_end)
        if end_date is None:
            return _refuse("invalid_date", "period_end must be an ISO 8601 calendar date (YYYY-MM-DD)", "period_end")
        if end_date < start_date:
            return _refuse("invalid_value", "period_end must not precede period_start", "period_end")
        err = self._err_int(eligible_pounds, "eligible_pounds", 0)
        if err:
            return err
        eligible_pounds = _as_int(eligible_pounds)
        if eligible_pounds > MAX_POUNDS:
            return _refuse(
                "invalid_value", f"eligible_pounds must be at most {MAX_POUNDS} whole pounds", "eligible_pounds"
            )
        err = self._check_money(claim_amount_usd, "claim_amount_usd", allow_zero=True, max_places=2)
        if err:
            return err

        start_text = start_date.isoformat()
        end_text = end_date.isoformat()
        period = self._period_for(start_text, end_text)
        if period is None:
            return _refuse(
                "period_not_found",
                f"period {start_text}..{end_text} does not match a stored TEFAP-WI claim period",
                "period_start",
            )
        today = self._local_date()
        if end_date > today:
            return _refuse(
                "period_not_closed",
                f"period_end {end_text} is after the current local date {today.isoformat()}",
                "period_end",
            )

        record_key = f"{claim_id}#v{version}"
        existing = self.config.claims.get(record_key)
        if existing is not None:
            identical = (
                existing.previous_version == previous_version
                and existing.status == status
                and existing.program == program
                and existing.period_start == start_text
                and existing.period_end == end_text
                and existing.eligible_pounds == eligible_pounds
                and _cents(existing.claim_amount_usd) == _cents(claim_amount_usd)
            )
            if identical:
                return _refuse(
                    "claim_version_exists",
                    f"claim {claim_id} version {version} is already imported at {existing.received_at}",
                    "version",
                )
            return _refuse(
                "claim_version_conflict",
                f"claim {claim_id} version {version} is already imported with different values; reissue the "
                f"correction as version {version + 1}",
                "version",
            )

        if version == 1:
            if previous_version is not None:
                return _refuse(
                    "invalid_previous_version",
                    "previous_version must be null when version is 1",
                    "previous_version",
                )
        else:
            if previous_version != version - 1:
                return _refuse(
                    "invalid_previous_version",
                    f"previous_version must be {version - 1} for version {version}",
                    "previous_version",
                )
            if f"{claim_id}#v{version - 1}" not in self.config.claims:
                return _refuse(
                    "version_chain_gap",
                    f"previous version {version - 1} of claim {claim_id} has not been imported; import it first",
                    "previous_version",
                )

        family = self._claim_family(claim_id)
        inherited_binding = family[-1].bound_era_id if family else None
        claim = ReceivedClaimVersion(
            record_key=record_key,
            claim_id=claim_id,
            version=version,
            previous_version=previous_version,
            status="SUBMITTED",
            program="TEFAP",
            period_start=start_text,
            period_end=end_text,
            eligible_pounds=eligible_pounds,
            claim_amount_usd=_money_float(claim_amount_usd),
            period_code=period.period_code,
            received_at=self._now_stamp(),
            is_current=True,
            bound_era_id=inherited_binding,
        )

        self.config.claims[record_key] = claim
        top = self._top_version(claim_id)
        for row in self._claim_family(claim_id):
            row.is_current = row.version == top
        for decision in self.config.claim_decisions.values():
            if decision.claim_id == claim_id and decision.claim_version != top and decision.status == "ACTIVE":
                decision.status = "SUPERSEDED"
        return self._claim_row(claim)

    @tool
    def list_reimbursement_claims(self, claim_id: Optional[str] = None, current_only: Optional[bool] = False) -> dict:
        """List stored reimbursement_claim versions exactly as the state received them, with history.

        Rows repeat every wire field verbatim plus period_code, received_at, is_current and bound_era_id,
        ordered by claim_id then version. Read-only: no clock, currentness flag or binding is changed.
        An unknown claim_id returns an empty list.

        Args:
            claim_id: Restrict to one claim family; omit to list every received claim and version.
            current_only: When true, return only the highest stored version of each claim_id; defaults to false.

        Returns:
            {"claims": [...], "count": n} where each row carries the wire values plus local receipt fields;
            use claim_id and version with preview_claim_review and record_claim_review_decision.
        """
        if claim_id is not None and not isinstance(claim_id, str):
            return _refuse("invalid_value", "claim_id must be a string when provided", "claim_id")
        if current_only is not None and not isinstance(current_only, bool):
            return _refuse("invalid_value", "current_only must be a boolean when provided", "current_only")
        flag = bool(current_only)
        rows = []
        for key in sorted(self.config.claims):
            claim = self.config.claims[key]
            if claim_id is not None and claim.claim_id != claim_id:
                continue
            row = self._claim_row(claim)
            if flag and not row["is_current"]:
                continue
            rows.append(row)
        rows.sort(key=lambda r: (r["claim_id"], r["version"]))
        return {"claims": rows, "count": len(rows)}

    @tool
    def assign_claim_era(self, claim_id: str, era_id: str) -> dict:
        """Set or correct the local claimant binding of a received claim; the wire carries no claimant field.

        The claim must exist and era_id must be in the agreement ledger. Rebinding is refused while the
        claim still has a non-void remittance advice; void that advice first. Imported wire values are never
        modified: only bound_era_id is written, on every stored version of the claim, and every ACTIVE
        decision for the claim is retired so no stale decision can authorize payment. Repeating the current
        binding writes nothing.

        Args:
            claim_id: Claim family to bind, from list_reimbursement_claims.
            era_id: Agreement ledger identifier from list_reference_data era_agreements, e.g. HB-FB-001.

        Returns:
            {"claim_id", "bound_era_id", "era_legal_name", "versions_updated", "superseded_decision_ids"};
            re-run preview_claim_review to see the new agreement eligibility.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _refuse("invalid_value", "claim_id must be a non-empty string", "claim_id")
        if not isinstance(era_id, str) or not era_id:
            return _refuse("invalid_value", "era_id must be a non-empty string", "era_id")
        family = self._claim_family(claim_id)
        if not family:
            return _refuse("claim_not_found", f"claim {claim_id} has not been imported", "claim_id")
        era = self.config.era_agreements.get(era_id)
        if era is None:
            return _refuse(
                "era_not_found",
                f"era_id {era_id} is not in the agreement ledger; use one of {sorted(self.config.era_agreements)}",
                "era_id",
            )
        if family[-1].bound_era_id == era_id:
            return {
                "claim_id": claim_id,
                "bound_era_id": era_id,
                "era_legal_name": era.legal_name,
                "versions_updated": 0,
                "superseded_decision_ids": [],
            }
        for advice in self._current_advices():
            if advice.claim_id == claim_id and advice.status == "PAID":
                return _refuse(
                    "payment_active",
                    f"claim {claim_id} is paid by advice {advice.advice_id} v{advice.version}; export a VOID "
                    f"version before rebinding the claimant",
                    "claim_id",
                )
        for claim in family:
            claim.bound_era_id = era_id
        superseded = []
        for decision in sorted(self.config.claim_decisions.values(), key=lambda d: d.decision_id):
            if decision.claim_id == claim_id and decision.status == "ACTIVE":
                decision.status = "SUPERSEDED"
                superseded.append(decision.decision_id)
        return {
            "claim_id": claim_id,
            "bound_era_id": era_id,
            "era_legal_name": era.legal_name,
            "versions_updated": len(family),
            "superseded_decision_ids": superseded,
        }

    @tool
    def preview_claim_review(self, claim_id: str, claim_version: int) -> dict:
        """Read-only adjudication preview for one stored claim version; writes nothing.

        Reports agreement coverage, the rate in effect, the rate x claimed pounds amount, the difference
        from the claimed amount, the remaining headroom for the claim after existing non-void payments, and
        the bound ERA's remaining fiscal-year suballocation. A non-current claim version is previewed but
        flagged, because only a current version can be adjudicated.

        Args:
            claim_id: Claim family to evaluate, from list_reimbursement_claims.
            claim_version: Exact stored version to evaluate.

        Returns:
            Eligibility reason, rate, claimed and computed amounts, already-paid and remaining-for-claim
            figures, fiscal-year suballocation position, and the ACTIVE decision id for that version if any;
            or an error envelope with claim_not_found.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _refuse("invalid_value", "claim_id must be a non-empty string", "claim_id")
        err = self._err_int(claim_version, "claim_version", 1)
        if err:
            return err
        claim_version = _as_int(claim_version)
        claim = self._claim(claim_id, claim_version)
        if claim is None:
            return _refuse(
                "claim_not_found",
                f"claim {claim_id} version {claim_version} has not been imported",
                "claim_version",
            )

        era, reason = self._agreement_state(claim)
        rate = self._rate_for(claim.period_start, claim.period_end)
        if reason == "OK" and rate is None:
            reason = "NO_RATE_FOR_PERIOD"

        claimed_amount = Decimal(str(claim.claim_amount_usd)).quantize(CENT, rounding=ROUND_HALF_UP)
        paid_for_claim = self._paid_for_claim(claim.claim_id)
        computed_amount: Optional[Decimal] = None
        difference: Optional[Decimal] = None
        remaining_for_claim: Optional[Decimal] = None
        if rate is not None:
            computed_amount = (Decimal(str(rate.rate_usd_per_pound)) * Decimal(claim.eligible_pounds)).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
            difference = claimed_amount - computed_amount
            remaining_for_claim = max(Decimal("0"), min(computed_amount, claimed_amount) - paid_for_claim)

        allocation = self._allocation_for(era.era_id, claim.period_end) if era is not None else None
        paid_to_era: Optional[Decimal] = None
        remaining_suballocation: Optional[Decimal] = None
        if allocation is not None:
            paid_to_era = self._paid_for_era(era.era_id, allocation.fiscal_year_start, allocation.fiscal_year_end)
            remaining_suballocation = Decimal(str(allocation.suballocation_usd)) - paid_to_era

        active = self._active_decision(claim.claim_id, claim.version)
        return {
            "claim_id": claim.claim_id,
            "claim_version": claim.version,
            "is_current_claim_version": claim.version == self._top_version(claim.claim_id),
            "period_code": claim.period_code,
            "bound_era_id": claim.bound_era_id,
            "era_legal_name": era.legal_name if era is not None else None,
            "agreement_eligible": reason == "OK",
            "agreement_reason": reason,
            "rate_id": rate.rate_id if rate is not None else None,
            "rate_usd_per_pound": rate.rate_usd_per_pound if rate is not None else None,
            "claimed_eligible_pounds": claim.eligible_pounds,
            "claimed_amount_usd": _money_float(claimed_amount),
            "computed_amount_usd": _money_float(computed_amount) if computed_amount is not None else None,
            "difference_usd": _money_float(difference) if difference is not None else None,
            "already_paid_for_claim_usd": _money_float(paid_for_claim),
            "remaining_for_claim_usd": _money_float(remaining_for_claim) if remaining_for_claim is not None else None,
            "fiscal_year": allocation.fiscal_year if allocation is not None else None,
            "suballocation_usd": _money_float(allocation.suballocation_usd) if allocation is not None else None,
            "paid_to_era_in_fiscal_year_usd": _money_float(paid_to_era) if paid_to_era is not None else None,
            "remaining_suballocation_usd": (
                _money_float(remaining_suballocation) if remaining_suballocation is not None else None
            ),
            "active_decision_id": active.decision_id if active is not None else None,
        }

    @tool
    def record_claim_review_decision(self, claim_id: str, claim_version: int, approved_eligible_pounds: int) -> dict:
        """Record the state's adjudication of the current version of one claim; the amount is derived, not typed.

        The claim version must exist, be the current version of its claim_id, and have a bound ERA whose
        agreement covers the whole claim period; a rate row must cover the period. approved_eligible_pounds
        is an integer from 0 to the claimed pounds. The approved amount is the rate x approved pounds
        rounded half-up to cents, capped at the claimed amount; the outcome is DENIED when that amount is
        zero, APPROVED when every claimed pound and the full claim amount are approved, otherwise ADJUSTED.
        Any earlier ACTIVE decision for the same claim version is superseded. A denial stays local and
        exports no wire.

        Args:
            claim_id: Claim family being adjudicated, from list_reimbursement_claims.
            claim_version: Exact claim version being adjudicated; must be the current version.
            approved_eligible_pounds: Pounds the state approves, 0 to the claimed eligible_pounds; 0 denies.

        Returns:
            The stored decision with decision_id, derived outcome and approved_amount_usd, applied rate and
            status; use decision_id with prepare_remittance_draft to authorize a payment.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _refuse("invalid_value", "claim_id must be a non-empty string", "claim_id")
        err = self._err_int(claim_version, "claim_version", 1)
        if err:
            return err
        claim_version = _as_int(claim_version)
        claim = self._claim(claim_id, claim_version)
        if claim is None:
            return _refuse(
                "claim_not_found",
                f"claim {claim_id} version {claim_version} has not been imported",
                "claim_version",
            )
        top = self._top_version(claim_id)
        if claim.version != top:
            return _refuse(
                "claim_version_not_current",
                f"claim {claim_id} version {claim.version} is superseded by version {top}; decide the current version",
                "claim_version",
            )
        era, reason = self._agreement_state(claim)
        if reason != "OK":
            return _refuse(
                "era_not_eligible",
                f"claim {claim_id} v{claim.version} cannot be decided: {reason}",
                "claim_id",
            )
        rate = self._rate_for(claim.period_start, claim.period_end)
        if rate is None:
            return _refuse(
                "rate_not_found",
                f"no reimbursement rate covers period {claim.period_start}..{claim.period_end}",
                "claim_version",
            )
        err = self._err_int(approved_eligible_pounds, "approved_eligible_pounds", 0)
        if err:
            return err
        approved_pounds = _as_int(approved_eligible_pounds)
        if approved_pounds > claim.eligible_pounds:
            return _refuse(
                "invalid_value",
                f"approved_eligible_pounds must be between 0 and the claimed {claim.eligible_pounds}",
                "approved_eligible_pounds",
            )

        claimed_amount = Decimal(str(claim.claim_amount_usd)).quantize(CENT, rounding=ROUND_HALF_UP)
        computed = (Decimal(str(rate.rate_usd_per_pound)) * Decimal(approved_pounds)).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        approved_amount = min(computed, claimed_amount)
        if _cents(approved_amount) == 0:
            outcome = "DENIED"
        elif approved_pounds == claim.eligible_pounds and _cents(approved_amount) == _cents(claimed_amount):
            outcome = "APPROVED"
        else:
            outcome = "ADJUSTED"

        for existing in self.config.claim_decisions.values():
            if (
                existing.claim_id == claim.claim_id
                and existing.claim_version == claim.version
                and existing.status == "ACTIVE"
            ):
                existing.status = "SUPERSEDED"

        decision_id, seq = self._next_id(
            "decision_seq",
            f"DEC-{self._local_date().year}",
            set(self.config.claim_decisions.keys()),
        )
        decision = ClaimReviewDecision(
            decision_id=decision_id,
            claim_id=claim.claim_id,
            claim_version=claim.version,
            era_id=era.era_id,
            outcome=outcome,
            approved_eligible_pounds=approved_pounds,
            approved_amount_usd=_money_float(approved_amount),
            rate_id=rate.rate_id,
            rate_usd_per_pound=rate.rate_usd_per_pound,
            decided_at=self._now_stamp(),
            status="ACTIVE",
        )
        self.config.claim_decisions[decision_id] = decision
        self.config.decision_seq = seq
        return self._decision_row(decision)

    @tool
    def list_claim_review_decisions(
        self,
        claim_id: str,
        claim_version: Optional[int] = None,
        status: Optional[Literal["ACTIVE", "SUPERSEDED"]] = None,
    ) -> dict:
        """List recorded adjudications for a claim, including superseded ones, ordered by decided_at.

        Read-only. An unknown claim_id or a filter with no match returns an empty list.

        Args:
            claim_id: Claim family whose decisions are returned, from list_reimbursement_claims.
            claim_version: Restrict to decisions pinned to one claim version; omit for all versions.
            status: Restrict to ACTIVE or SUPERSEDED; omit for both.

        Returns:
            {"decisions": [...], "count": n}; each row carries decision_id, pinned claim_version, era_id,
            outcome, approved pounds and amount, applied rate and status.
        """
        if not isinstance(claim_id, str) or not claim_id:
            return _refuse("invalid_value", "claim_id must be a non-empty string", "claim_id")
        if claim_version is not None:
            err = self._err_int(claim_version, "claim_version", 1)
            if err:
                return err
            claim_version = _as_int(claim_version)
        if status is not None and status not in ("ACTIVE", "SUPERSEDED"):
            return _refuse("invalid_value", "status must be ACTIVE or SUPERSEDED", "status")
        rows = []
        for decision in sorted(
            self.config.claim_decisions.values(), key=lambda d: (d.decided_at, d.decision_id)
        ):
            if decision.claim_id != claim_id:
                continue
            if claim_version is not None and decision.claim_version != claim_version:
                continue
            if status is not None and decision.status != status:
                continue
            rows.append(self._decision_row(decision))
        return {"decisions": rows, "count": len(rows)}

    @tool
    def prepare_remittance_draft(self, decision_id: str, paid_amount_usd: float, paid_date: str) -> dict:
        """Build or revise the unsent advice for a new payment from an ACTIVE decision; nothing is sent yet.

        The decision must exist, be ACTIVE, pin the current claim version and approve a positive amount.
        No non-void advice may already pay that claim version, because corrections go through
        prepare_advice_revision. The amount must be greater than zero, at most two decimals, within the
        decision's approved amount minus amounts already paid against the same claim_id, and within the
        bound ERA's remaining fiscal-year suballocation. paid_date must be on or after the claim period_end
        and not after the current America/Chicago date. Calling again for the same decision replaces the
        pending draft in place and reuses its draft_id.

        Args:
            decision_id: Authorizing decision from record_claim_review_decision or list_claim_review_decisions.
            paid_amount_usd: Amount to pay in USD, greater than 0 and at most two decimals.
            paid_date: Payment date as YYYY-MM-DD in America/Chicago, at or after period_end and not in the future.

        Returns:
            The draft with draft_id, target_advice_id (null), claim_id, claim_version, PAID status, amount,
            date and timestamps; pass draft_id to export_remittance_advice.
        """
        if not isinstance(decision_id, str) or not decision_id:
            return _refuse("invalid_value", "decision_id must be a non-empty string", "decision_id")
        decision = self.config.claim_decisions.get(decision_id)
        if decision is None:
            return _refuse(
                "decision_not_found",
                f"decision {decision_id} does not exist; list decisions with list_claim_review_decisions",
                "decision_id",
            )
        if decision.status != "ACTIVE":
            return _refuse(
                "decision_superseded",
                f"decision {decision_id} is {decision.status}; record a decision on the current claim version",
                "decision_id",
            )
        claim = self._claim(decision.claim_id, decision.claim_version)
        if claim is None:
            return _refuse(
                "claim_not_found",
                f"claim {decision.claim_id} version {decision.claim_version} has not been imported",
                "decision_id",
            )
        top = self._top_version(claim.claim_id)
        if claim.version != top:
            return _refuse(
                "decision_superseded",
                f"decision {decision_id} pins claim version {claim.version}, but version {top} is current",
                "decision_id",
            )
        if _cents(decision.approved_amount_usd) <= 0:
            return _refuse(
                "decision_denied",
                f"decision {decision_id} approved no amount, so no payment can be prepared",
                "decision_id",
            )
        existing_advice = self._active_advice_for_claim_version(claim.claim_id, claim.version)
        if existing_advice is not None:
            return _refuse(
                "advice_already_exported",
                f"claim {claim.claim_id} v{claim.version} is already paid by advice "
                f"{existing_advice.advice_id} v{existing_advice.version}; use prepare_advice_revision",
                "decision_id",
            )
        err = self._check_money(paid_amount_usd, "paid_amount_usd", allow_zero=False, max_places=2)
        if err:
            return err
        err = self._validate_paid_date(claim, paid_date)
        if err:
            return err
        headroom = Decimal(str(decision.approved_amount_usd)) - self._paid_for_claim(claim.claim_id)
        if _cents(paid_amount_usd) > _cents(headroom):
            return _refuse(
                "amount_exceeds_approval",
                f"paid_amount_usd {_money_float(paid_amount_usd)} exceeds the remaining approved "
                f"{_money_float(max(Decimal('0'), headroom))} for claim {claim.claim_id}",
                "paid_amount_usd",
            )
        allocation = self._allocation_for(decision.era_id, claim.period_end)
        if allocation is None:
            return _refuse(
                "suballocation_not_found",
                f"ERA {decision.era_id} has no suballocation covering period_end {claim.period_end}",
                "decision_id",
            )
        remaining = Decimal(str(allocation.suballocation_usd)) - self._paid_for_era(
            decision.era_id, allocation.fiscal_year_start, allocation.fiscal_year_end
        )
        if _cents(paid_amount_usd) > _cents(remaining):
            return _refuse(
                "amount_exceeds_suballocation",
                f"paid_amount_usd {_money_float(paid_amount_usd)} exceeds the remaining suballocation "
                f"{_money_float(max(Decimal('0'), remaining))} of ERA {decision.era_id}",
                "paid_amount_usd",
            )

        now = self._now_stamp()
        pending = None
        for draft in sorted(self.config.remittance_drafts.values(), key=lambda d: d.draft_id):
            if draft.target_advice_id is None and draft.decision_id == decision_id:
                pending = draft
                break
        if pending is not None:
            pending.claim_id = claim.claim_id
            pending.claim_version = claim.version
            pending.status = "PAID"
            pending.paid_amount_usd = _money_float(paid_amount_usd)
            pending.paid_date = paid_date
            pending.updated_at = now
            return self._draft_row(pending)

        draft_id, seq = self._next_id(
            "draft_seq",
            f"DRF-{self._local_date().year}",
            set(self.config.remittance_drafts.keys()),
        )
        draft = RemittanceDraft(
            draft_id=draft_id,
            target_advice_id=None,
            base_version=None,
            decision_id=decision_id,
            claim_id=claim.claim_id,
            claim_version=claim.version,
            status="PAID",
            paid_amount_usd=_money_float(paid_amount_usd),
            paid_date=paid_date,
            prepared_at=now,
            updated_at=now,
        )
        self.config.remittance_drafts[draft_id] = draft
        self.config.draft_seq = seq
        return self._draft_row(draft)

    @tool
    def prepare_advice_revision(
        self,
        advice_id: str,
        status: Literal["PAID", "VOID"],
        paid_amount_usd: float,
        paid_date: str,
    ) -> dict:
        """Build or revise the unsent correction or void of an already exported advice; nothing is sent yet.

        The advice must exist and its current version must still be PAID, because a VOID advice is terminal.
        A VOID draft must repeat the current version's paid_amount_usd and paid_date exactly, because no wire
        field may be null. A PAID draft must change the amount or the date, keep the date on or after the
        claim period_end and not after the current America/Chicago date, and fit the authorizing decision's
        approved amount and the ERA's remaining fiscal-year suballocation, both computed excluding this
        advice's own current version. Re-preparing replaces the pending draft and re-records base_version.

        Args:
            advice_id: Exported advice to correct or void, from export_remittance_advice or list_remittance_advices.
            status: Intended wire status: PAID for a correction, VOID to cancel the payment.
            paid_amount_usd: Intended paid amount in USD; for VOID it must equal the current version's amount.
            paid_date: Intended payment date YYYY-MM-DD; for VOID it must equal the current version's date.

        Returns:
            The draft with draft_id, target_advice_id, base_version, pinned decision and claim version,
            intended status, amount, date and timestamps; pass draft_id to export_remittance_advice.
        """
        if not isinstance(advice_id, str) or not advice_id:
            return _refuse("invalid_value", "advice_id must be a non-empty string", "advice_id")
        if status not in ("PAID", "VOID"):
            return _refuse("invalid_value", "status must be PAID or VOID", "status")
        current = self._current_advice(advice_id)
        if current is None:
            return _refuse(
                "advice_not_found",
                f"advice {advice_id} has not been exported; list advices with list_remittance_advices",
                "advice_id",
            )
        if current.status != "PAID":
            return _refuse(
                "advice_void",
                f"advice {advice_id} v{current.version} is VOID and terminal; a replacement payment needs a new advice",
                "advice_id",
            )
        claim = self._claim(current.claim_id, current.claim_version)
        if claim is None:
            return _refuse(
                "claim_not_found",
                f"claim {current.claim_id} version {current.claim_version} referenced by advice {advice_id} is missing",
                "advice_id",
            )
        err = self._check_money(paid_amount_usd, "paid_amount_usd", allow_zero=status == "VOID", max_places=2)
        if err:
            return err
        if status == "VOID":
            if _cents(paid_amount_usd) != _cents(current.paid_amount_usd) or paid_date != current.paid_date:
                return _refuse(
                    "invalid_value",
                    f"a VOID version must repeat paid_amount_usd {_money_float(current.paid_amount_usd)} and "
                    f"paid_date {current.paid_date} of advice {advice_id} v{current.version}",
                    "paid_amount_usd",
                )
        else:
            if _cents(paid_amount_usd) == _cents(current.paid_amount_usd) and paid_date == current.paid_date:
                return _refuse(
                    "no_change",
                    "a PAID correction must change paid_amount_usd or paid_date",
                    "paid_amount_usd",
                )
            err = self._validate_paid_date(claim, paid_date)
            if err:
                return err
            decision = self.config.claim_decisions.get(current.decision_id)
            if decision is None:
                return _refuse(
                    "decision_not_found",
                    f"authorizing decision {current.decision_id} of advice {advice_id} is missing",
                    "advice_id",
                )
            headroom = Decimal(str(decision.approved_amount_usd)) - self._paid_for_claim(
                current.claim_id, exclude_advice_id=advice_id
            )
            if _cents(paid_amount_usd) > _cents(headroom):
                return _refuse(
                    "amount_exceeds_approval",
                    f"paid_amount_usd {_money_float(paid_amount_usd)} exceeds the remaining approved "
                    f"{_money_float(max(Decimal('0'), headroom))} for claim {current.claim_id}",
                    "paid_amount_usd",
                )
            allocation = self._allocation_for(current.era_id, claim.period_end)
            if allocation is None:
                return _refuse(
                    "suballocation_not_found",
                    f"ERA {current.era_id} has no suballocation covering period_end {claim.period_end}",
                    "advice_id",
                )
            remaining = Decimal(str(allocation.suballocation_usd)) - self._paid_for_era(
                current.era_id,
                allocation.fiscal_year_start,
                allocation.fiscal_year_end,
                exclude_advice_id=advice_id,
            )
            if _cents(paid_amount_usd) > _cents(remaining):
                return _refuse(
                    "amount_exceeds_suballocation",
                    f"paid_amount_usd {_money_float(paid_amount_usd)} exceeds the remaining suballocation "
                    f"{_money_float(max(Decimal('0'), remaining))} of ERA {current.era_id}",
                    "paid_amount_usd",
                )

        now = self._now_stamp()
        pending = None
        for draft in sorted(self.config.remittance_drafts.values(), key=lambda d: d.draft_id):
            if draft.target_advice_id == advice_id:
                pending = draft
                break
        if pending is not None:
            pending.base_version = current.version
            pending.decision_id = current.decision_id
            pending.claim_id = current.claim_id
            pending.claim_version = current.claim_version
            pending.status = status
            pending.paid_amount_usd = _money_float(paid_amount_usd)
            pending.paid_date = paid_date
            pending.updated_at = now
            return self._draft_row(pending)

        draft_id, seq = self._next_id(
            "draft_seq",
            f"DRF-{self._local_date().year}",
            set(self.config.remittance_drafts.keys()),
        )
        draft = RemittanceDraft(
            draft_id=draft_id,
            target_advice_id=advice_id,
            base_version=current.version,
            decision_id=current.decision_id,
            claim_id=current.claim_id,
            claim_version=current.claim_version,
            status=status,
            paid_amount_usd=_money_float(paid_amount_usd),
            paid_date=paid_date,
            prepared_at=now,
            updated_at=now,
        )
        self.config.remittance_drafts[draft_id] = draft
        self.config.draft_seq = seq
        return self._draft_row(draft)

    @tool
    def discard_remittance_draft(self, draft_id: str) -> dict:
        """Abandon an unsent draft so a mistaken subject, amount, date or void leaves no wire version.

        The draft is removed and can never be exported; no advice version or advice identifier is created
        or changed. Refused with draft_not_found for an unknown or already exported draft.

        Args:
            draft_id: Pending draft to abandon, from prepare_remittance_draft, prepare_advice_revision or
                list_remittance_drafts.

        Returns:
            {"draft_id", "discarded": true, "discarded_at"} where discarded_at is the current UTC instant.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return _refuse("invalid_value", "draft_id must be a non-empty string", "draft_id")
        if draft_id not in self.config.remittance_drafts:
            return _refuse(
                "draft_not_found",
                f"draft {draft_id} is not pending; list pending drafts with list_remittance_drafts",
                "draft_id",
            )
        discarded_at = self._now_stamp()
        del self.config.remittance_drafts[draft_id]
        return {"draft_id": draft_id, "discarded": True, "discarded_at": discarded_at}

    @tool
    def list_remittance_drafts(self) -> dict:
        """List every pending unsent advice change, ordered by prepared_at; read-only.

        Returns:
            {"drafts": [...], "count": n} where each draft carries draft_id, target advice and base version,
            authorizing decision, pinned claim version, intended status, amount, date and timestamps;
            an empty list means nothing is pending.
        """
        rows = [
            self._draft_row(draft)
            for draft in sorted(self.config.remittance_drafts.values(), key=lambda d: (d.prepared_at, d.draft_id))
        ]
        return {"drafts": rows, "count": len(rows)}

    @tool
    def export_remittance_advice(self, draft_id: str) -> dict:
        """Export the remittance_advice wire version for a pending draft after re-checking every rule at send time.

        A new-advice draft is re-validated against the ACTIVE decision on the current claim version, the ERA
        agreement, the approved-amount headroom for the claim, the ERA's remaining fiscal-year
        suballocation and the paid_date window; it then releases a new advice_id as version 1 with
        previous_version null. A revision draft requires the advice to still be PAID and still at the
        draft's base_version, keeps advice_id, claim_id and claim_version fixed, and emits the next version
        with previous_version naming the current one; a VOID draft must still repeat the current amount and
        date. A declined export leaves the draft and the advice chain unchanged.

        Args:
            draft_id: Pending draft to turn into a wire version, from prepare_remittance_draft,
                prepare_advice_revision or list_remittance_drafts.

        Returns:
            The exported wire with exactly advice_id, version, previous_version, status, claim_id,
            claim_version, paid_amount_usd and paid_date; read the history back with list_remittance_advices.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return _refuse("invalid_value", "draft_id must be a non-empty string", "draft_id")
        draft = self.config.remittance_drafts.get(draft_id)
        if draft is None:
            return _refuse(
                "draft_not_found",
                f"draft {draft_id} is not pending; list pending drafts with list_remittance_drafts",
                "draft_id",
            )

        now = self._now_stamp()
        new_counter: Optional[int] = None

        if draft.target_advice_id is None:
            decision = self.config.claim_decisions.get(draft.decision_id)
            if decision is None:
                return _refuse(
                    "decision_not_found",
                    f"authorizing decision {draft.decision_id} does not exist",
                    "draft_id",
                )
            if decision.status != "ACTIVE":
                return _refuse(
                    "decision_superseded",
                    f"decision {decision.decision_id} is {decision.status}; record a decision on the current claim version",
                    "draft_id",
                )
            claim = self._claim(decision.claim_id, decision.claim_version)
            if claim is None:
                return _refuse(
                    "claim_not_found",
                    f"claim {decision.claim_id} version {decision.claim_version} has not been imported",
                    "draft_id",
                )
            top = self._top_version(claim.claim_id)
            if claim.version != top:
                return _refuse(
                    "decision_superseded",
                    f"decision {decision.decision_id} pins claim version {claim.version}, but version {top} is current",
                    "draft_id",
                )
            _, reason = self._agreement_state(claim)
            if reason != "OK":
                return _refuse(
                    "era_not_eligible",
                    f"claim {claim.claim_id} v{claim.version} cannot be paid: {reason}",
                    "draft_id",
                )
            existing = self._active_advice_for_claim_version(claim.claim_id, claim.version)
            if existing is not None:
                return _refuse(
                    "advice_already_exported",
                    f"claim {claim.claim_id} v{claim.version} is already paid by advice "
                    f"{existing.advice_id} v{existing.version}; use prepare_advice_revision",
                    "draft_id",
                )
            if _cents(draft.paid_amount_usd) <= 0:
                return _refuse("invalid_value", "paid_amount_usd must be greater than 0", "paid_amount_usd")
            headroom = Decimal(str(decision.approved_amount_usd)) - self._paid_for_claim(claim.claim_id)
            if _cents(draft.paid_amount_usd) > _cents(headroom):
                return _refuse(
                    "amount_exceeds_approval",
                    f"paid_amount_usd {_money_float(draft.paid_amount_usd)} exceeds the remaining approved "
                    f"{_money_float(max(Decimal('0'), headroom))} for claim {claim.claim_id}",
                    "paid_amount_usd",
                )
            allocation = self._allocation_for(decision.era_id, claim.period_end)
            if allocation is None:
                return _refuse(
                    "suballocation_not_found",
                    f"ERA {decision.era_id} has no suballocation covering period_end {claim.period_end}",
                    "draft_id",
                )
            remaining = Decimal(str(allocation.suballocation_usd)) - self._paid_for_era(
                decision.era_id, allocation.fiscal_year_start, allocation.fiscal_year_end
            )
            if _cents(draft.paid_amount_usd) > _cents(remaining):
                return _refuse(
                    "amount_exceeds_suballocation",
                    f"paid_amount_usd {_money_float(draft.paid_amount_usd)} exceeds the remaining "
                    f"suballocation {_money_float(max(Decimal('0'), remaining))} of ERA {decision.era_id}",
                    "paid_amount_usd",
                )
            err = self._validate_paid_date(claim, draft.paid_date)
            if err:
                return err
            advice_id, seq = self._next_id(
                "advice_seq",
                f"REM-{self._local_date().year}",
                set(self.config.remittance_advices.keys()),
            )
            new_counter = seq
            version = 1
            previous_version = None
            advice_claim_id = claim.claim_id
            advice_claim_version = claim.version
            era_id = decision.era_id
            decision_id = decision.decision_id
            wire_status = "PAID"
        else:
            rows = [a for a in self.config.remittance_advices.values() if a.advice_id == draft.target_advice_id]
            if not rows:
                return _refuse(
                    "advice_not_found",
                    f"advice {draft.target_advice_id} has not been exported",
                    "draft_id",
                )
            current = max(rows, key=lambda a: a.version)
            if current.status != "PAID":
                return _refuse(
                    "advice_void",
                    f"advice {current.advice_id} v{current.version} is VOID and terminal",
                    "draft_id",
                )
            if draft.base_version != current.version:
                return _refuse(
                    "stale_draft",
                    f"draft was prepared against advice version {draft.base_version}, but version "
                    f"{current.version} is current; re-prepare the revision",
                    "draft_id",
                )
            claim = self._claim(current.claim_id, current.claim_version)
            if claim is None:
                return _refuse(
                    "claim_not_found",
                    f"claim {current.claim_id} version {current.claim_version} referenced by advice "
                    f"{current.advice_id} is missing",
                    "draft_id",
                )
            if draft.status == "VOID":
                if _cents(draft.paid_amount_usd) != _cents(current.paid_amount_usd) or draft.paid_date != current.paid_date:
                    return _refuse(
                        "invalid_value",
                        f"a VOID version must repeat paid_amount_usd {_money_float(current.paid_amount_usd)} and "
                        f"paid_date {current.paid_date} of advice {current.advice_id} v{current.version}",
                        "paid_amount_usd",
                    )
            else:
                if _cents(draft.paid_amount_usd) == _cents(current.paid_amount_usd) and draft.paid_date == current.paid_date:
                    return _refuse(
                        "no_change",
                        "a PAID correction must change paid_amount_usd or paid_date",
                        "paid_amount_usd",
                    )
                err = self._validate_paid_date(claim, draft.paid_date)
                if err:
                    return err
                decision = self.config.claim_decisions.get(current.decision_id)
                if decision is None:
                    return _refuse(
                        "decision_not_found",
                        f"authorizing decision {current.decision_id} of advice {current.advice_id} is missing",
                        "draft_id",
                    )
                headroom = Decimal(str(decision.approved_amount_usd)) - self._paid_for_claim(
                    current.claim_id, exclude_advice_id=current.advice_id
                )
                if _cents(draft.paid_amount_usd) > _cents(headroom):
                    return _refuse(
                        "amount_exceeds_approval",
                        f"paid_amount_usd {_money_float(draft.paid_amount_usd)} exceeds the remaining approved "
                        f"{_money_float(max(Decimal('0'), headroom))} for claim {current.claim_id}",
                        "paid_amount_usd",
                    )
                allocation = self._allocation_for(current.era_id, claim.period_end)
                if allocation is None:
                    return _refuse(
                        "suballocation_not_found",
                        f"ERA {current.era_id} has no suballocation covering period_end {claim.period_end}",
                        "draft_id",
                    )
                remaining = Decimal(str(allocation.suballocation_usd)) - self._paid_for_era(
                    current.era_id,
                    allocation.fiscal_year_start,
                    allocation.fiscal_year_end,
                    exclude_advice_id=current.advice_id,
                )
                if _cents(draft.paid_amount_usd) > _cents(remaining):
                    return _refuse(
                        "amount_exceeds_suballocation",
                        f"paid_amount_usd {_money_float(draft.paid_amount_usd)} exceeds the remaining "
                        f"suballocation {_money_float(max(Decimal('0'), remaining))} of ERA {current.era_id}",
                        "paid_amount_usd",
                    )
            advice_id = current.advice_id
            version = current.version + 1
            previous_version = current.version
            advice_claim_id = current.claim_id
            advice_claim_version = current.claim_version
            era_id = current.era_id
            decision_id = current.decision_id
            wire_status = draft.status

        record_key = f"{advice_id}#v{version}"
        if record_key in self.config.remittance_advices:
            return _refuse(
                "advice_version_conflict",
                f"advice {advice_id} version {version} already exists; preserve the chain by re-preparing",
                "draft_id",
            )

        advice = RemittanceAdviceVersion(
            record_key=record_key,
            advice_id=advice_id,
            version=version,
            previous_version=previous_version,
            status=wire_status,
            claim_id=advice_claim_id,
            claim_version=advice_claim_version,
            paid_amount_usd=_money_float(draft.paid_amount_usd),
            paid_date=draft.paid_date,
            decision_id=decision_id,
            era_id=era_id,
            exported_at=now,
            is_current=True,
        )

        for existing_row in self.config.remittance_advices.values():
            if existing_row.advice_id == advice_id:
                existing_row.is_current = False
        self.config.remittance_advices[record_key] = advice
        if new_counter is not None:
            self.config.advice_seq = new_counter
        del self.config.remittance_drafts[draft_id]
        return self._advice_wire(advice)

    @tool
    def list_remittance_advices(
        self,
        advice_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        status: Optional[Literal["PAID", "VOID"]] = None,
    ) -> dict:
        """List every exported remittance_advice version, ordered by advice_id then version; read-only.

        Each row repeats the eight wire keys plus decision_id, era_id, exported_at and is_current, so a
        correction or void chain is fully readable. No filter match returns an empty list.

        Args:
            advice_id: Restrict to one advice and its full version history; omit to list all advices.
            claim_id: Restrict to advices paying one claim family.
            status: Restrict to PAID or VOID; omit for both.

        Returns:
            {"advices": [...], "count": n}; use advice_id with prepare_advice_revision to correct or void.
        """
        if advice_id is not None and not isinstance(advice_id, str):
            return _refuse("invalid_value", "advice_id must be a string when provided", "advice_id")
        if claim_id is not None and not isinstance(claim_id, str):
            return _refuse("invalid_value", "claim_id must be a string when provided", "claim_id")
        if status is not None and status not in ("PAID", "VOID"):
            return _refuse("invalid_value", "status must be PAID or VOID", "status")
        rows = []
        for advice in sorted(
            self.config.remittance_advices.values(), key=lambda a: (a.advice_id, a.version)
        ):
            if advice_id is not None and advice.advice_id != advice_id:
                continue
            if claim_id is not None and advice.claim_id != claim_id:
                continue
            if status is not None and advice.status != status:
                continue
            rows.append(self._advice_row(advice))
        return {"advices": rows, "count": len(rows)}

    @tool
    def list_reference_data(self) -> dict:
        """List the governing reference rows and closed catalogs the state adjudicates against; read-only.

        Period OPEN/CLOSED status, agreement SCHEDULED/ACTIVE/EXPIRED status and each allocation's
        paid_to_date_usd and remaining_usd are derived from the current_time clock and the current non-void
        advice versions, never stored.

        Returns:
            {"programs", "periods", "rates", "era_agreements", "allocations", "advice_statuses",
            "review_outcomes"}; allocations show suballocation_usd, paid_to_date_usd and remaining_usd.
        """
        today = self._local_date()

        programs = [
            {"code": self.config.programs[code].code, "state_program_id": self.config.programs[code].state_program_id}
            for code in sorted(self.config.programs)
        ]
        periods = []
        for code in sorted(self.config.periods):
            period = self.config.periods[code]
            periods.append(
                {
                    "period_code": period.period_code,
                    "program": period.program,
                    "period_start": period.period_start,
                    "period_end": period.period_end,
                    "status": "OPEN" if date.fromisoformat(period.period_end) >= today else "CLOSED",
                }
            )
        rates = [
            {
                "rate_id": self.config.rates[rate_id].rate_id,
                "program": self.config.rates[rate_id].program,
                "effective_from": self.config.rates[rate_id].effective_from,
                "effective_to": self.config.rates[rate_id].effective_to,
                "rate_usd_per_pound": self.config.rates[rate_id].rate_usd_per_pound,
            }
            for rate_id in sorted(self.config.rates)
        ]
        era_agreements = []
        for era_id in sorted(self.config.era_agreements):
            era = self.config.era_agreements[era_id]
            if today < date.fromisoformat(era.effective_date):
                era_status = "SCHEDULED"
            elif today > date.fromisoformat(era.expiry_date):
                era_status = "EXPIRED"
            else:
                era_status = "ACTIVE"
            era_agreements.append(
                {
                    "era_id": era.era_id,
                    "legal_name": era.legal_name,
                    "program": era.program,
                    "agreement_type": era.agreement_type,
                    "effective_date": era.effective_date,
                    "expiry_date": era.expiry_date,
                    "status": era_status,
                }
            )
        allocations = []
        for allocation_id in sorted(self.config.allocations):
            allocation = self.config.allocations[allocation_id]
            paid = self._paid_for_era(allocation.era_id, allocation.fiscal_year_start, allocation.fiscal_year_end)
            allocations.append(
                {
                    "allocation_id": allocation.allocation_id,
                    "program": allocation.program,
                    "fiscal_year": allocation.fiscal_year,
                    "fiscal_year_start": allocation.fiscal_year_start,
                    "fiscal_year_end": allocation.fiscal_year_end,
                    "era_id": allocation.era_id,
                    "state_allocation_usd": _money_float(allocation.state_allocation_usd),
                    "pass_through_floor_pct": allocation.pass_through_floor_pct,
                    "suballocation_usd": _money_float(allocation.suballocation_usd),
                    "paid_to_date_usd": _money_float(paid),
                    "remaining_usd": _money_float(Decimal(str(allocation.suballocation_usd)) - paid),
                }
            )
        return {
            "programs": programs,
            "periods": periods,
            "rates": rates,
            "era_agreements": era_agreements,
            "allocations": allocations,
            "advice_statuses": ["PAID", "VOID"],
            "review_outcomes": ["APPROVED", "ADJUSTED", "DENIED"],
        }


TOOL_CLASS = StateFoodProgram

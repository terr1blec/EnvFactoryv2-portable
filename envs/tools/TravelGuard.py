
from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from enum import Enum
import uuid
import re
from datetime import datetime, timedelta, timezone

from src.utils.decorator import tool

# ============================================================
# Database Schema
# ============================================================

class InsuranceProvider(BaseModel):
    """A travel insurance provider."""
    code: str = Field(..., pattern=r"^[A-Z]{2,5}$", description="Unique provider code (2-5 uppercase chars)")
    name: str = Field(..., description="Full legal name of the provider")
    rating: str = Field(..., description="Financial strength rating (e.g., AAA, A+)")
    contact_phone: str = Field(..., pattern=r"^\+[1-9]\d{1,14}$", description="Customer service phone number in E.164 format")
    website: str = Field(..., description="Provider website URL")
    active: bool = Field(default=True, description="Whether the provider is currently on-platform")


class InsurancePlan(BaseModel):
    """An insurance plan offered by a provider."""
    code: str = Field(..., max_length=20, description="Unique plan code (max 20 chars)")
    provider_code: str = Field(..., description="FK to InsuranceProvider")
    name: str = Field(..., description="Display name of the plan")
    description: str = Field(..., description="Marketing description")
    tier: str = Field(..., pattern=r"^(BASIC|STANDARD|PREMIUM|ELITE)$", description="Plan tier: BASIC, STANDARD, PREMIUM, ELITE")
    type: str = Field(..., pattern=r"^(SINGLE_TRIP|ANNUAL_MULTI_TRIP)$", description="SINGLE_TRIP or ANNUAL_MULTI_TRIP")
    max_trip_duration_days: int = Field(default=180, ge=1, description="Maximum days per trip covered")
    max_trip_cost: float = Field(default=100000.0, ge=0, description="Maximum trip cost covered")
    max_covered_age: int = Field(default=79, ge=0, description="Maximum age at purchase")
    min_covered_age: int = Field(default=0, ge=0, description="Minimum age at purchase")
    cfar_available: bool = Field(default=False, description="Whether CFAR upgrade is offered")
    cfar_refund_pct: float = Field(default=0.0, ge=0, le=100, description="Percentage of trip cost CFAR reimburses")
    cfar_purchase_window_days: int = Field(default=14, ge=0, description="Days from initial payment to buy CFAR")
    pre_existing_waiver_window_days: int = Field(default=15, ge=0, description="Days from initial payment for waiver")
    cooling_off_days: int = Field(default=14, ge=0, description="Days policy can be cancelled for full refund")
    currency: str = Field(default="USD", description="ISO 4217 pricing currency")
    base_premium_rate: float = Field(default=5.0, ge=0, description="Base rate as percentage of trip cost")
    active: bool = Field(default=True, description="Whether the plan is currently bookable")


class CoverageBenefit(BaseModel):
    """Coverage benefit details for a plan."""
    id: str = Field(default="", description="Unique identifier (UUID)")
    plan_code: str = Field(..., description="FK to InsurancePlan")
    coverage_type: str = Field(..., description="Type of coverage (e.g., TRIP_CANCELLATION)")
    name: str = Field(..., description="Display name")
    description: str = Field(default="", description="Description of what this benefit covers")
    limit_amount: float = Field(default=0.0, ge=0, description="Maximum benefit amount per occurrence")
    limit_type: str = Field(default="FIXED", pattern=r"^(FIXED|PERCENT_OF_TRIP_COST|PER_DAY)$", description="FIXED, PERCENT_OF_TRIP_COST, or PER_DAY")
    limit_unit: str = Field(default="", description="Unit for per-day limits (e.g., DAY)")
    deductible_amount: float = Field(default=0.0, ge=0, description="Amount deducted from each claim")
    deductible_type: str = Field(default="NONE", pattern=r"^(NONE|PER_CLAIM|PER_DAY|WAITING_PERIOD)$", description="NONE, PER_CLAIM, PER_DAY, WAITING_PERIOD")
    waiting_hours: int = Field(default=0, ge=0, description="Hours before coverage activates")
    per_item_limit: float = Field(default=0.0, ge=0, description="Per-item sub-limit (baggage)")
    is_optional: bool = Field(default=False, description="Whether this is an optional add-on")
    optional_premium: float = Field(default=0.0, ge=0, description="Additional premium if optional")


class DestinationZone(BaseModel):
    """Risk zone for destinations."""
    code: str = Field(..., pattern=r"^Z[1-9]$", description="Zone code (e.g., Z1, Z2, Z3, Z4)")
    name: str = Field(..., description="Display name (e.g., Low Risk)")
    risk_multiplier: float = Field(default=1.0, ge=0, description="Premium multiplier for this zone")
    description: str = Field(default="", description="Risk description")


class CountryZone(BaseModel):
    """Maps a country to its destination zone."""
    country_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")
    country_name: str = Field(..., description="Full country name")
    zone_code: str = Field(..., description="FK to DestinationZone")
    notes: str = Field(default="", description="Travel advisory notes")


class Traveler(BaseModel):
    """A traveler being covered."""
    id: str = Field(default="", description="Unique identifier (UUID)")
    first_name: str = Field(..., description="Given name")
    last_name: str = Field(..., description="Family name")
    date_of_birth: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="ISO 8601 date")
    gender: str = Field(..., pattern=r"^(MALE|FEMALE)$", description="MALE or FEMALE")
    email: str = Field(default="", description="Contact email")
    phone: str = Field(default="", description="Contact phone in E.164 format")
    nationality: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 nationality country code")
    is_primary: bool = Field(default=False, description="Whether this is the policyholder")
    has_pre_existing_condition: bool = Field(default=False, description="Whether the traveler has a pre-existing medical condition")


class TripDetail(BaseModel):
    """Details of a trip being insured."""
    id: str = Field(default="", description="Unique identifier (UUID)")
    origin_country: str = Field(..., pattern=r"^[A-Z]{2}$", description="Departure country code")
    destination_countries: List[str] = Field(default_factory=list, description="List of destination country codes (max 10)")
    departure_date_time: str = Field(..., description="ISO 8601 datetime of scheduled departure")
    return_date_time: str = Field(..., description="ISO 8601 datetime of scheduled return")
    trip_cost: float = Field(default=0.0, ge=0, description="Total prepaid non-refundable trip cost")
    trip_purpose: str = Field(default="LEISURE", pattern=r"^(LEISURE|BUSINESS|STUDY|VOLUNTEER|OTHER)$", description="LEISURE, BUSINESS, STUDY, VOLUNTEER, OTHER")


class PolicyQuote(BaseModel):
    """A firm priced quote for a plan."""
    id: str = Field(default="", description="Unique quote identifier (UUID)")
    plan_code: str = Field(..., description="The plan being quoted")
    trip_detail_id: str = Field(default="", description="FK to TripDetail")
    travelers: List[Traveler] = Field(default_factory=list, description="List of Traveler objects (1-20)")
    total_premium: float = Field(default=0.0, ge=0, description="Total premium amount")
    premium_breakdown: dict = Field(default_factory=dict, description="Breakdown by traveler and optional add-ons")
    currency: str = Field(default="USD", description="Premium currency (ISO 4217)")
    coverage_summary: list = Field(default_factory=list, description="Per-coverage-type limit details")
    status: str = Field(default="VALID", pattern=r"^(VALID|EXPIRED|CONVERTED|CANCELLED)$", description="VALID, EXPIRED, CONVERTED, CANCELLED")
    created_at: str = Field(default="", description="ISO 8601 timestamp of creation")
    expires_at: str = Field(default="", description="ISO 8601 timestamp of expiry (30 min from creation)")
    underwriting_notes: list = Field(default_factory=list, description="Conditions, exclusions, or flags from underwriting")
    cfar_included: bool = Field(default=False, description="Whether CFAR add-on is included")
    trip_detail: Optional[TripDetail] = Field(default=None, description="Associated trip detail")


class TravelInsurancePolicy(BaseModel):
    """An issued travel insurance policy."""
    policy_number: str = Field(default="", description="Unique policy number (8-20 alphanumeric chars)")
    quote_id: str = Field(default="", description="FK to PolicyQuote")
    plan_code: str = Field(default="", description="The plan purchased")
    provider_code: str = Field(default="", description="Underwriting provider code")
    status: str = Field(default="ACTIVE", pattern=r"^(ACTIVE|CANCELLED|EXPIRED|CLAIMED)$", description="ACTIVE, CANCELLED, EXPIRED, CLAIMED")
    holder_first_name: str = Field(default="", description="Policyholder first name")
    holder_last_name: str = Field(default="", description="Policyholder last name")
    effective_date: str = Field(default="", description="ISO 8601 date coverage starts")
    expiry_date: str = Field(default="", description="ISO 8601 date coverage ends")
    total_premium_paid: float = Field(default=0.0, ge=0, description="Amount paid")
    currency: str = Field(default="USD", description="Payment currency (ISO 4217)")
    payment_method: str = Field(default="CREDIT_CARD", description="CREDIT_CARD, DEBIT_CARD, WIRE_TRANSFER")
    payment_last_four: str = Field(default="", description="Last 4 digits of card")
    cooling_off_deadline: str = Field(default="", description="ISO 8601 date for full-refund cancellation")
    created_at: str = Field(default="", description="ISO 8601 timestamp of issuance")
    cancelled_at: str = Field(default="", description="ISO 8601 timestamp of cancellation")
    cancellation_refund_amount: float = Field(default=0.0, description="Refund amount if cancelled")
    affiliate_reference_id: str = Field(default="", description="Idempotency key for purchase")
    holder_email: str = Field(default="", description="Policyholder email")
    holder_phone: str = Field(default="", description="Policyholder phone")
    travelers: List[Traveler] = Field(default_factory=list, description="Travelers covered by this policy")


class Claim(BaseModel):
    """A claim filed against a policy."""
    id: str = Field(default="", description="Unique claim identifier (UUID)")
    policy_number: str = Field(..., description="FK to TravelInsurancePolicy")
    claim_type: str = Field(..., description="Type of claim (e.g., TRIP_CANCELLATION)")
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|SUBMITTED|UNDER_REVIEW|ADDITIONAL_INFO_REQUIRED|APPROVED|PARTIALLY_APPROVED|REJECTED|PAID)$", description="Claim status")
    incident_date: str = Field(..., description="ISO 8601 date of incident")
    incident_description: str = Field(default="", max_length=5000, description="Description of the incident (max 5000 chars)")
    amount_requested: float = Field(default=0.0, ge=0, description="Total amount claimed")
    amount_approved: float = Field(default=0.0, ge=0, description="Amount approved after adjudication")
    amount_paid: float = Field(default=0.0, ge=0, description="Amount actually paid out")
    currency: str = Field(default="USD", description="Claim currency (ISO 4217)")
    deductible_applied: float = Field(default=0.0, ge=0, description="Deductible applied to this claim")
    adjuster_notes: str = Field(default="", description="Internal notes from claims adjuster")
    rejection_reason: str = Field(default="", description="Reason if rejected")
    delay_hours: Optional[float] = Field(default=None, ge=0, description="Actual delay hours (for TRIP_DELAY claims)")
    filed_at: str = Field(default="", description="ISO 8601 timestamp of submission")
    resolved_at: str = Field(default="", description="ISO 8601 timestamp of resolution")
    created_at: str = Field(default="", description="ISO 8601 timestamp of record creation")


class ClaimDocument(BaseModel):
    """A document attached to a claim."""
    id: str = Field(default="", description="Unique document identifier (UUID)")
    claim_id: str = Field(..., description="FK to Claim")
    document_type: str = Field(..., description="MEDICAL_REPORT, POLICE_REPORT, RECEIPT, etc.")
    file_name: str = Field(..., description="Original filename with extension")
    description: str = Field(default="", description="User-provided description")
    uploaded_at: str = Field(default="", description="ISO 8601 timestamp of upload")


# ============================================================
# Main Scenario Model
# ============================================================

class TravelGuardScenario(BaseModel):
    """Top-level scenario model holding the full travel insurance marketplace state."""
    current_time: str = Field(default="2024-06-15T12:00:00Z", description="Current time as an ISO-8601 string")
    initial_payment_date: str = Field(default="2024-06-01", description="ISO 8601 date when initial trip payment was made (used for CFAR and pre-existing waiver windows)")

    # Master data
    providers: Dict[str, InsuranceProvider] = Field(default_factory=dict, description="Insurance providers keyed by code")
    plans: Dict[str, InsurancePlan] = Field(default_factory=dict, description="Insurance plans keyed by code")
    coverages: Dict[str, CoverageBenefit] = Field(default_factory=dict, description="Coverage benefits keyed by id")
    destination_zones: Dict[str, DestinationZone] = Field(default_factory=lambda: {
        "Z1": DestinationZone(code="Z1", name="Low Risk", risk_multiplier=1.0, description="Low risk destinations"),
        "Z2": DestinationZone(code="Z2", name="Moderate Risk", risk_multiplier=1.2, description="Moderate risk destinations"),
        "Z3": DestinationZone(code="Z3", name="High Risk", risk_multiplier=1.5, description="High risk destinations"),
        "Z4": DestinationZone(code="Z4", name="Extreme Risk", risk_multiplier=2.0, description="Extreme risk destinations"),
    }, description="Destination risk zones keyed by zone code")
    country_zones: Dict[str, CountryZone] = Field(default_factory=dict, description="Country-to-zone mapping keyed by country code")

    # Transactional data
    quotes: Dict[str, PolicyQuote] = Field(default_factory=dict, description="Policy quotes keyed by id")
    policies: Dict[str, TravelInsurancePolicy] = Field(default_factory=dict, description="Travel insurance policies keyed by policy number")
    claims: Dict[str, Claim] = Field(default_factory=dict, description="Claims keyed by id")
    claim_documents: Dict[str, ClaimDocument] = Field(default_factory=dict, description="Claim documents keyed by id")

    # Tracking
    trip_details: Dict[str, TripDetail] = Field(default_factory=dict, description="Trip details keyed by id")
    travelers_registry: Dict[str, Traveler] = Field(default_factory=dict, description="Travelers keyed by id")

    # Cumulative payouts: policy_number -> coverage_type -> total_paid
    cumulative_payouts: Dict[str, Dict[str, float]] = Field(default_factory=dict, description="Cumulative payouts per policy per coverage type")

    # Annual multi-trip history: keyed by holder identifier -> list of trip end datetimes
    annual_trip_history: Dict[str, List[str]] = Field(default_factory=dict, description="For ANNUAL_MULTI_TRIP, tracks return datetimes per traveler/holder")


DATABASE_SCHEMA = [
    InsuranceProvider, InsurancePlan, CoverageBenefit,
    DestinationZone, CountryZone,
    Traveler, TripDetail, PolicyQuote,
    TravelInsurancePolicy, Claim, ClaimDocument,
    TravelGuardScenario
]


# ============================================================
# Environment Class
# ============================================================

class TravelGuard:
    """A GDS-inspired travel insurance marketplace API."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = TravelGuardScenario(**config)

    # ─── Helpers ──────────────────────────────────────────────

    def _now(self) -> datetime:
        """Parse current_time to datetime (UTC)."""
        return datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))

    def _from_iso(self, s: str) -> datetime:
        if not s:
            return self._now()
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    def _to_iso(self, dt: datetime) -> str:
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _to_date_iso(self, dt: datetime) -> str:
        return dt.strftime("%Y-%m-%d")

    def _uuid(self) -> str:
        return str(uuid.uuid4())

    def _parse_date(self, s: str) -> datetime:
        """Parse an ISO date string (date or datetime) to datetime."""
        s = s.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            dt = datetime.strptime(s, "%Y-%m-%d")
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    def _age_from_dob(self, dob: str, reference_date: Optional[str] = None) -> int:
        """Calculate age from date_of_birth."""
        dob_dt = self._parse_date(dob)
        ref = self._parse_date(reference_date) if reference_date else self._now()
        age = ref.year - dob_dt.year
        if (ref.month, ref.day) < (dob_dt.month, dob_dt.day):
            age -= 1
        return age

    def _age_surcharge_multiplier(self, age: int) -> float:
        """Get premium surcharge multiplier based on age."""
        if age >= 80:
            return -1  # not eligible
        if age >= 70:
            return 2.5
        if age >= 60:
            return 1.5
        return 1.0

    def _get_zone_multiplier(self, destination_countries: List[str]) -> float:
        """Get the highest risk multiplier for the given countries."""
        max_mult = 1.0
        for cc in destination_countries:
            cz = self.config.country_zones.get(cc)
            if cz:
                zone = self.config.destination_zones.get(cz.zone_code)
                if zone and zone.risk_multiplier > max_mult:
                    max_mult = zone.risk_multiplier
        return max_mult

    def _get_benefit(self, plan_code: str, claim_type: str) -> Optional[CoverageBenefit]:
        """Get the coverage benefit for a plan and claim type."""
        for cb in self.config.coverages.values():
            if cb.plan_code == plan_code and cb.coverage_type == claim_type:
                return cb
        return None

    def _luhn_check(self, card_number: str) -> bool:
        """Validate a credit card number using the Luhn algorithm."""
        if not card_number or not card_number.isdigit():
            return False
        digits = [int(d) for d in card_number]
        checksum = 0
        alt = False
        for d in reversed(digits):
            if alt:
                d *= 2
                if d > 9:
                    d -= 9
            checksum += d
            alt = not alt
        return checksum % 10 == 0

    def _get_card_brand(self, card_number: str) -> str:
        """Identify card brand from number prefix."""
        if card_number.startswith("4"):
            return "VISA"
        if card_number.startswith("5"):
            return "MASTERCARD"
        if card_number.startswith("3"):
            return "AMEX"
        if card_number.startswith("6"):
            return "DISCOVER"
        return "UNKNOWN"

    def _generate_policy_number(self) -> str:
        """Generate a unique policy number in format TG-XXXX-XXXX-XXXX."""
        import random
        import string
        while True:
            parts = []
            for _ in range(3):
                part = ''.join(random.choices(string.ascii_uppercase + string.digits, k=4))
                parts.append(part)
            pn = f"TG-{parts[0]}-{parts[1]}-{parts[2]}"
            if pn not in self.config.policies:
                return pn

    def _is_valid_filename(self, filename: str) -> bool:
        """Check file extension is allowed."""
        allowed = {".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx"}
        ext = filename.lower()
        ext = "." + ext.split(".")[-1] if "." in ext else ""
        return ext in allowed

    def _check_annual_multi_trip_gap(self, holder_key: str, return_dt: datetime, departure_dt: datetime) -> Optional[str]:
        """Check 24-hour gap for annual multi-trip plans. Returns error message or None."""
        history = self.config.annual_trip_history.get(holder_key, [])
        for prev_return_str in history:
            prev_return = self._from_iso(prev_return_str)
            gap = (departure_dt - prev_return).total_seconds() / 3600
            if gap < 24:
                return f"Consecutive trips must have at least 24 hours gap. Only {gap:.1f} hours since last trip ended."
        return None

    # ─── Tools ────────────────────────────────────────────────

    @tool
    def search_plans(self,
                     destination_countries: Optional[List[str]] = None,
                     departure_date: Optional[str] = None,
                     return_date: Optional[str] = None,
                     traveler_ages: Optional[List[int]] = None,
                     trip_cost: Optional[float] = None,
                     trip_purpose: str = "LEISURE",
                     provider_codes: Optional[List[str]] = None,
                     min_tier: Optional[str] = None,
                     required_coverages: Optional[List[str]] = None,
                     max_premium: Optional[float] = None,
                     currency: str = "USD") -> dict:
        """Browse available insurance plans from all active providers.

        Returns plans matching basic trip parameters. Supports filtering by provider,
        tier, coverage features, and destination zone. Calculates destination risk
        zones from country list and filters plans that accept the given trip duration,
        max traveler age, and trip cost. Returns plans sorted by total premium (lowest first).

        Args:
            destination_countries: List of destination country codes (ISO alpha-2).
            departure_date: Trip departure date (ISO date).
            return_date: Trip return date (ISO date).
            traveler_ages: Ages of all travelers to be covered.
            trip_cost: Total prepaid non-refundable trip cost.
            trip_purpose: LEISURE, BUSINESS, STUDY, VOLUNTEER, OTHER.
            provider_codes: Filter by specific provider codes.
            min_tier: Minimum plan tier (BASIC, STANDARD, PREMIUM, ELITE).
            required_coverages: Must-have coverage types.
            max_premium: Maximum total premium.
            currency: ISO 4217 currency.

        Returns:
            List of matching plans with estimated premiums.
        """
        now = self._now()

        # Compute trip duration
        trip_duration_days = None
        if departure_date and return_date:
            dep = self._parse_date(departure_date)
            ret = self._parse_date(return_date)
            trip_duration_days = (ret - dep).days

        # Get max age
        max_age = max(traveler_ages) if traveler_ages else None

        # Get zone multiplier
        zone_mult = self._get_zone_multiplier(destination_countries or [])

        results = []
        for plan in self.config.plans.values():
            if not plan.active:
                continue
            if plan.currency != currency:
                continue

            # Provider filter
            if provider_codes and plan.provider_code not in provider_codes:
                continue
            prov = self.config.providers.get(plan.provider_code)
            if not prov or not prov.active:
                continue

            # Tier filter
            tier_order = {"BASIC": 0, "STANDARD": 1, "PREMIUM": 2, "ELITE": 3}
            if min_tier and tier_order.get(plan.tier, 0) < tier_order.get(min_tier, 0):
                continue

            # Trip duration check
            if trip_duration_days is not None and trip_duration_days > plan.max_trip_duration_days:
                continue

            # Age check
            if max_age is not None:
                if max_age > plan.max_covered_age or max_age < plan.min_covered_age:
                    continue
                # 80+ not eligible
                if max_age >= 80:
                    continue

            # Trip cost check
            if trip_cost is not None and trip_cost > plan.max_trip_cost:
                continue

            # Required coverages
            if required_coverages:
                plan_coverages = [c.coverage_type for c in self.config.coverages.values()
                                  if c.plan_code == plan.code and not c.is_optional]
                if not all(rc in plan_coverages for rc in required_coverages):
                    continue

            # Estimate premium
            est_premium = 0.0
            if traveler_ages and trip_cost:
                base = trip_cost * (plan.base_premium_rate / 100.0)
                for age in traveler_ages:
                    mult = self._age_surcharge_multiplier(age)
                    if mult < 0:
                        est_premium = None
                        break
                    est_premium += base * mult
                if est_premium is not None:
                    est_premium *= zone_mult

            if est_premium is None:
                continue

            if max_premium is not None and est_premium > max_premium:
                continue

            results.append({
                "plan_code": plan.code,
                "plan_name": plan.name,
                "provider_code": plan.provider_code,
                "provider_name": prov.name,
                "tier": plan.tier,
                "type": plan.type,
                "estimated_premium": round(est_premium, 2),
                "currency": plan.currency,
                "max_trip_cost": plan.max_trip_cost,
                "max_covered_age": plan.max_covered_age,
                "cfar_available": plan.cfar_available,
            })

        results.sort(key=lambda r: r["estimated_premium"])
        return {"plans": results, "total": len(results)}

    @tool
    def get_quote(self,
                  plan_code: str,
                  destination_countries: Optional[List[str]] = None,
                  departure_date_time: Optional[str] = None,
                  return_date_time: Optional[str] = None,
                  trip_cost: Optional[float] = None,
                  trip_purpose: str = "LEISURE",
                  origin_country: Optional[str] = None,
                  travelers: Optional[List[dict]] = None,
                  cfar_requested: bool = False,
                  currency: str = "USD") -> dict:
        """Get a firm, priced quote for a specific plan with detailed coverage breakdown.

        Triggers underwriting and returns a PolicyQuote with exact premium, coverage
        limits, and any underwriting flags. Calculates destination risk zone and applies
        zone multiplier. Applies age-based premium for each traveler. Checks CFAR
        eligibility based on stored initial_payment_date. Generates a PolicyQuote with
        30-minute validity.

        Args:
            plan_code: Plan to quote.
            destination_countries: Destination country codes (ISO alpha-2).
            departure_date_time: Departure datetime (ISO 8601).
            return_date_time: Return datetime (ISO 8601).
            trip_cost: Total prepaid non-refundable trip cost.
            trip_purpose: Purpose of travel.
            origin_country: ISO alpha-2 departure country code.
            travelers: Array of traveler objects with fields: first_name, last_name,
                       date_of_birth, gender, nationality, optionally has_pre_existing_condition.
            cfar_requested: Whether to include CFAR if available.
            currency: ISO 4217 currency.

        Returns:
            The PolicyQuote object.
        """
        now = self._now()

        # Validate plan
        plan = self.config.plans.get(plan_code)
        if not plan:
            return {"error": f"Plan {plan_code} not found"}
        if not plan.active:
            return {"error": f"Plan {plan_code} is not active"}
        prov = self.config.providers.get(plan.provider_code)
        if not prov or not prov.active:
            return {"error": f"Provider {plan.provider_code} is not active"}

        if not travelers or len(travelers) == 0:
            return {"error": "At least one traveler is required"}
        if len(travelers) > 20:
            return {"error": "Maximum 20 travelers per quote"}

        # Parse travelers
        traveler_objects = []
        for t in travelers:
            # Generate id if not present
            t_id = t.get("id", self._uuid())
            traveler = Traveler(
                id=t_id,
                first_name=t["first_name"],
                last_name=t["last_name"],
                date_of_birth=t["date_of_birth"],
                gender=t.get("gender", "MALE"),
                email=t.get("email", ""),
                phone=t.get("phone", ""),
                nationality=t["nationality"],
                is_primary=t.get("is_primary", False),
                has_pre_existing_condition=t.get("has_pre_existing_condition", False),
            )
            traveler_objects.append(traveler)
            self.config.travelers_registry[t_id] = traveler

        # Validate ages
        for t in traveler_objects:
            age = self._age_from_dob(t.date_of_birth)
            if age < plan.min_covered_age:
                return {"error": f"Traveler {t.first_name} {t.last_name} is under minimum age {plan.min_covered_age}"}
            if age > plan.max_covered_age:
                return {"error": f"Traveler {t.first_name} {t.last_name} is over maximum age {plan.max_covered_age}"}
            if age >= 80:
                return {"error": f"Traveler {t.first_name} {t.last_name} is {age} years old and not eligible"}
            # Age surcharge check
            mult = self._age_surcharge_multiplier(age)
            if mult < 0:
                return {"error": f"Traveler {t.first_name} {t.last_name} age {age} not eligible"}

        # Create trip detail
        td_id = self._uuid()
        trip_detail = TripDetail(
            id=td_id,
            origin_country=origin_country or (traveler_objects[0].nationality if traveler_objects else "US"),
            destination_countries=destination_countries or [],
            departure_date_time=departure_date_time or "",
            return_date_time=return_date_time or "",
            trip_cost=trip_cost or 0.0,
            trip_purpose=trip_purpose,
        )
        self.config.trip_details[td_id] = trip_detail

        # Trip cost check
        if trip_cost and trip_cost > plan.max_trip_cost:
            return {"error": f"Trip cost {trip_cost} exceeds plan max {plan.max_trip_cost}"}

        # Trip duration check
        if departure_date_time and return_date_time:
            dep_dt = self._parse_date(departure_date_time)
            ret_dt = self._parse_date(return_date_time)
            duration_days = (ret_dt - dep_dt).days
            if duration_days > plan.max_trip_duration_days:
                return {"error": f"Trip duration {duration_days} days exceeds plan max {plan.max_trip_duration_days} days"}

        # Annual multi-trip gap check
        if plan.type == "ANNUAL_MULTI_TRIP" and departure_date_time and return_date_time:
            dep_dt = self._parse_date(departure_date_time)
            ret_dt = self._parse_date(return_date_time)
            # Use primary traveler id as holder key
            primary = [t for t in traveler_objects if t.is_primary] or traveler_objects
            holder_key = primary[0].id
            err = self._check_annual_multi_trip_gap(holder_key, None, dep_dt)
            # Actually we need to check against existing trips - use the last return as reference
            # The helper checks all previous returns against new departure
            # But we need the actual returns. Let's adapt:
            history = self.config.annual_trip_history.get(holder_key, [])
            for prev_return_str in history:
                prev_return = self._from_iso(prev_return_str)
                gap = (dep_dt - prev_return).total_seconds() / 3600
                if gap < 24:
                    return {"error": f"Annual multi-trip requires at least 24 hours between trips. Only {gap:.1f} hours since last trip ended."}

        # Zone multiplier
        zone_mult = self._get_zone_multiplier(destination_countries or [])

        # Calculate premium
        base_premium_per_traveler = (trip_cost or 0) * (plan.base_premium_rate / 100.0)
        total_premium = 0.0
        premium_breakdown = {}
        underwriting_notes = []

        for t in traveler_objects:
            age = self._age_from_dob(t.date_of_birth)
            mult = self._age_surcharge_multiplier(age)
            traveler_premium = base_premium_per_traveler * mult * zone_mult
            total_premium += traveler_premium
            premium_breakdown[t.id] = {
                "name": f"{t.first_name} {t.last_name}",
                "age": age,
                "age_multiplier": mult,
                "zone_multiplier": zone_mult,
                "base_premium": round(base_premium_per_traveler, 2),
                "premium": round(traveler_premium, 2),
            }

        # CFAR check
        cfar_included = False
        if cfar_requested:
            if plan.cfar_available:
                # Check purchase window: quote time - initial_payment_date <= cfar_purchase_window_days
                init_pay_date = self._parse_date(self.config.initial_payment_date)
                days_since_init = (now - init_pay_date).days
                if days_since_init <= plan.cfar_purchase_window_days:
                    cfar_included = True
                    # Add CFAR premium (typically a percentage of total premium)
                    cfar_cost = total_premium * 0.15  # typical CFAR surcharge
                    total_premium += cfar_cost
                    premium_breakdown["cfar"] = {
                        "name": "Cancel For Any Reason",
                        "premium": round(cfar_cost, 2),
                        "refund_pct": plan.cfar_refund_pct,
                    }
                    underwriting_notes.append(f"CFAR included: {plan.cfar_refund_pct}% refund of trip cost")
                else:
                    underwriting_notes.append(f"CFAR not available: {days_since_init} days since initial payment exceeds {plan.cfar_purchase_window_days}-day window")
            else:
                underwriting_notes.append("CFAR not available for this plan")

        # Pre-existing condition waiver check
        init_pay_date = self._parse_date(self.config.initial_payment_date)
        days_since_init = (now - init_pay_date).days
        if days_since_init > plan.pre_existing_waiver_window_days:
            has_pre_existing = any(t.has_pre_existing_condition for t in traveler_objects)
            if has_pre_existing:
                underwriting_notes.append(f"WARNING: Pre-existing condition waiver window ({plan.pre_existing_waiver_window_days} days) has expired. Medical claims related to pre-existing conditions may be rejected.")

        # Build coverage summary
        coverage_summary = []
        for cb in self.config.coverages.values():
            if cb.plan_code == plan_code and not cb.is_optional:
                limit_val = cb.limit_amount
                if cb.limit_type == "PERCENT_OF_TRIP_COST" and trip_cost:
                    limit_val = trip_cost * (cb.limit_amount / 100.0)
                coverage_summary.append({
                    "coverage_type": cb.coverage_type,
                    "name": cb.name,
                    "limit_amount": limit_val,
                    "limit_type": cb.limit_type,
                    "deductible_amount": cb.deductible_amount,
                    "deductible_type": cb.deductible_type,
                    "waiting_hours": cb.waiting_hours,
                    "per_item_limit": cb.per_item_limit,
                })

        # Create quote
        q_id = self._uuid()
        created_at = self._to_iso(now)
        expires_at = self._to_iso(now + timedelta(minutes=30))

        quote = PolicyQuote(
            id=q_id,
            plan_code=plan_code,
            trip_detail_id=td_id,
            travelers=traveler_objects,
            total_premium=round(total_premium, 2),
            premium_breakdown=premium_breakdown,
            currency=currency,
            coverage_summary=coverage_summary,
            status="VALID",
            created_at=created_at,
            expires_at=expires_at,
            underwriting_notes=underwriting_notes,
            cfar_included=cfar_included,
            trip_detail=trip_detail,
        )
        self.config.quotes[q_id] = quote

        return quote.model_dump()

    @tool
    def bind_policy(self,
                    quote_id: str,
                    holder_first_name: str,
                    holder_last_name: str,
                    holder_email: str = "",
                    holder_phone: str = "",
                    payment_method: str = "CREDIT_CARD",
                    card_number: Optional[str] = None,
                    card_expiry_month: Optional[str] = None,
                    card_expiry_year: Optional[str] = None,
                    card_cvv: Optional[str] = None,
                    card_holder_name: Optional[str] = None,
                    billing_address: Optional[str] = None,
                    billing_city: Optional[str] = None,
                    billing_country: Optional[str] = None,
                    affiliate_reference_id: Optional[str] = None) -> dict:
        """Purchase/issue a policy from a valid quote.

        Validates quote freshness (30-min window), checks quote not already converted,
        validates payment card (Luhn check, expiry, CVV, brand acceptance per provider),
        creates TravelInsurancePolicy with status ACTIVE, sets effective_date and
        cooling_off_deadline, generates unique policy number (TG-XXXX-XXXX-XXXX),
        and updates quote status to CONVERTED. Supports idempotency via affiliate_reference_id.

        Args:
            quote_id: ID of a valid PolicyQuote.
            holder_first_name: Policyholder first name.
            holder_last_name: Policyholder last name.
            holder_email: Policyholder email.
            holder_phone: Policyholder phone.
            payment_method: CREDIT_CARD, DEBIT_CARD, WIRE_TRANSFER.
            card_number: Credit card number.
            card_expiry_month: Expiry month (MM).
            card_expiry_year: Expiry year (YYYY).
            card_cvv: 3-4 digit CVV.
            card_holder_name: Name on card.
            billing_address: Street address for billing.
            billing_city: City.
            billing_country: Country code.
            affiliate_reference_id: Idempotency key.

        Returns:
            The issued TravelInsurancePolicy.
        """
        # Idempotency check
        if affiliate_reference_id:
            for existing_policy in self.config.policies.values():
                if existing_policy.affiliate_reference_id == affiliate_reference_id:
                    return existing_policy.model_dump()

        # Get quote
        quote = self.config.quotes.get(quote_id)
        if not quote:
            return {"error": f"Quote {quote_id} not found"}

        if quote.status != "VALID":
            return {"error": f"Quote status is {quote.status}, cannot bind"}

        # Check expiry
        now = self._now()
        expires_at = self._from_iso(quote.expires_at)
        if now > expires_at:
            quote.status = "EXPIRED"
            return {"error": "Quote has expired (valid for 30 minutes only)"}

        # Get plan
        plan = self.config.plans.get(quote.plan_code)
        if not plan:
            return {"error": f"Plan {quote.plan_code} not found"}

        # Validate payment
        if payment_method in ("CREDIT_CARD", "DEBIT_CARD"):
            if not card_number:
                return {"error": "Card number is required"}
            if not card_expiry_month or not card_expiry_year:
                return {"error": "Card expiry is required"}
            if not card_cvv:
                return {"error": "CVV is required"}

            # Luhn check
            if not self._luhn_check(card_number):
                return {"error": "Invalid card number (failed Luhn check)"}

            # Card expiry check
            exp_month = int(card_expiry_month)
            exp_year = int(card_expiry_year)
            exp_date = datetime(exp_year, exp_month, 1, tzinfo=timezone.utc)
            # Card is valid if expiry month is after current month
            if exp_date <= now.replace(day=1, hour=0, minute=0, second=0, microsecond=0):
                return {"error": "Card is expired"}

            # CVV check
            if not (len(card_cvv) in (3, 4) and card_cvv.isdigit()):
                return {"error": "Invalid CVV"}

            # Brand check per provider
            brand = self._get_card_brand(card_number)
            if plan.provider_code == "AXA" and brand == "AMEX":
                return {"error": "AXA does not accept American Express (AMEX) cards"}

        # Get trip detail
        trip_detail = self.config.trip_details.get(quote.trip_detail_id)

        # Calculate dates
        effective_date = now
        if trip_detail and trip_detail.departure_date_time:
            dep_dt = self._parse_date(trip_detail.departure_date_time)
            # Coverage starts on departure date (or purchase date if later)
            effective_date = dep_dt if dep_dt > now else now

        # Expiry date based on return or 1 year for annual
        if plan.type == "ANNUAL_MULTI_TRIP":
            expiry_date = effective_date + timedelta(days=365)
        elif trip_detail and trip_detail.return_date_time:
            ret_dt = self._parse_date(trip_detail.return_date_time)
            expiry_date = ret_dt
        else:
            expiry_date = effective_date + timedelta(days=plan.max_trip_duration_days)

        # Cooling off deadline
        cooling_off_deadline = now + timedelta(days=plan.cooling_off_days)

        # Generate policy number
        policy_number = self._generate_policy_number()

        # Track for annual multi-trip
        if plan.type == "ANNUAL_MULTI_TRIP" and trip_detail and trip_detail.return_date_time:
            primary = [t for t in quote.travelers if t.is_primary] or quote.travelers
            if primary:
                holder_key = primary[0].id
                if holder_key not in self.config.annual_trip_history:
                    self.config.annual_trip_history[holder_key] = []
                self.config.annual_trip_history[holder_key].append(trip_detail.return_date_time)

        # Initialize cumulative payouts
        self.config.cumulative_payouts[policy_number] = {}

        # Create policy
        policy = TravelInsurancePolicy(
            policy_number=policy_number,
            quote_id=quote_id,
            plan_code=quote.plan_code,
            provider_code=plan.provider_code,
            status="ACTIVE",
            holder_first_name=holder_first_name,
            holder_last_name=holder_last_name,
            effective_date=self._to_date_iso(effective_date),
            expiry_date=self._to_date_iso(expiry_date),
            total_premium_paid=quote.total_premium,
            currency=quote.currency,
            payment_method=payment_method,
            payment_last_four=card_number[-4:] if card_number and len(card_number) >= 4 else "",
            cooling_off_deadline=self._to_date_iso(cooling_off_deadline),
            created_at=self._to_iso(now),
            cancelled_at="",
            cancellation_refund_amount=0.0,
            affiliate_reference_id=affiliate_reference_id or "",
            holder_email=holder_email,
            holder_phone=holder_phone,
            travelers=quote.travelers,
        )
        self.config.policies[policy_number] = policy

        # Update quote status
        quote.status = "CONVERTED"

        return policy.model_dump()

    @tool
    def get_policy(self, policy_number: str) -> dict:
        """Retrieve full details of an existing policy by policy number.

        Args:
            policy_number: Policy number.

        Returns:
            The TravelInsurancePolicy with coverage summary.
        """
        policy = self.config.policies.get(policy_number)
        if not policy:
            return {"error": f"Policy {policy_number} not found"}

        result = policy.model_dump()

        # Add coverage summary from quote
        quote = self.config.quotes.get(policy.quote_id)
        if quote and quote.coverage_summary:
            result["coverage_summary"] = quote.coverage_summary

        return result

    @tool
    def list_policies(self,
                      status: Optional[str] = None,
                      provider_code: Optional[str] = None,
                      holder_email: Optional[str] = None,
                      date_from: Optional[str] = None,
                      date_to: Optional[str] = None,
                      page: int = 1,
                      per_page: int = 20) -> dict:
        """List policies with optional filtering by status, provider, holder email, and date range.

        Args:
            status: Filter by status (ACTIVE, CANCELLED, EXPIRED).
            provider_code: Filter by provider code.
            holder_email: Filter by policyholder email.
            date_from: ISO date; only policies created on or after this date.
            date_to: ISO date; only policies created up to this date.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated list of policies.
        """
        per_page = min(per_page, 100)
        filtered = []
        for policy in self.config.policies.values():
            if status and policy.status != status:
                continue
            if provider_code and policy.provider_code != provider_code:
                continue
            if holder_email and policy.holder_email != holder_email:
                continue
            if date_from:
                from_dt = self._parse_date(date_from)
                created = self._from_iso(policy.created_at)
                if created < from_dt:
                    continue
            if date_to:
                to_dt = self._parse_date(date_to)
                created = self._from_iso(policy.created_at)
                if created > to_dt.replace(hour=23, minute=59, second=59):
                    continue
            filtered.append(policy.model_dump())

        total = len(filtered)
        start = (page - 1) * per_page
        end = start + per_page
        page_results = filtered[start:end]

        return {
            "policies": page_results,
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": (total + per_page - 1) // per_page if total > 0 else 0,
        }

    @tool
    def cancel_policy(self,
                      policy_number: str,
                      reason: Optional[str] = None,
                      simulate: bool = False) -> dict:
        """Cancel a policy within the cooling-off period for full refund, or outside it with no refund.

        If a claim has been filed on the policy, cancellation is not allowed.
        Optionally simulate the refund without cancelling.

        Args:
            policy_number: Policy to cancel.
            reason: Reason for cancellation.
            simulate: If true, return refund estimate without cancelling.

        Returns:
            Cancellation result with refund amount.
        """
        policy = self.config.policies.get(policy_number)
        if not policy:
            return {"error": f"Policy {policy_number} not found"}

        if policy.status != "ACTIVE":
            return {"error": f"Policy status is {policy.status}, cannot cancel"}

        # Check if claims exist
        for claim in self.config.claims.values():
            if claim.policy_number == policy_number and claim.status not in ("DRAFT", "REJECTED"):
                return {"error": "Cannot cancel policy with active or submitted claims"}

        now = self._now()
        cooling_deadline = self._parse_date(policy.cooling_off_deadline)

        if now <= cooling_deadline:
            refund_amount = policy.total_premium_paid
        else:
            refund_amount = 0.0

        if simulate:
            return {
                "policy_number": policy_number,
                "refund_amount": refund_amount,
                "currency": policy.currency,
                "within_cooling_off": now <= cooling_deadline,
                "cooling_off_deadline": policy.cooling_off_deadline,
                "simulated": True,
            }

        # Actually cancel
        policy.status = "CANCELLED"
        policy.cancelled_at = self._to_iso(now)
        policy.cancellation_refund_amount = refund_amount

        return {
            "policy_number": policy_number,
            "status": "CANCELLED",
            "refund_amount": refund_amount,
            "currency": policy.currency,
            "reason": reason or "",
            "cancelled_at": policy.cancelled_at,
        }

    @tool
    def file_claim(self,
                   policy_number: str,
                   claim_type: str,
                   incident_date: str,
                   incident_description: str,
                   amount_requested: float,
                   currency: str = "USD",
                   documents: Optional[List[dict]] = None,
                   delay_hours: Optional[float] = None) -> dict:
        """Submit a claim against an active policy.

        Validates policy is ACTIVE, incident date within coverage period, claim type is
        covered, amount does not exceed coverage limit, checks for no duplicate claim,
        records deductible if applicable. Creates Claim with status SUBMITTED and
        any attached documents.

        Args:
            policy_number: Policy to claim against.
            claim_type: TRIP_CANCELLATION, TRIP_INTERRUPTION, TRIP_DELAY, MEDICAL_EXPENSE,
                       MEDICAL_EVACUATION, BAGGAGE_LOSS, BAGGAGE_DELAY, AD_D.
            incident_date: ISO date of incident.
            incident_description: Description (max 5000 chars).
            amount_requested: Amount being claimed.
            currency: Currency of amount.
            documents: List of document objects: {document_type, file_name, description}.
            delay_hours: Actual delay in hours (required for TRIP_DELAY claims).

        Returns:
            The created Claim object.
        """
        if len(incident_description) > 5000:
            return {"error": "Incident description exceeds 5000 characters"}

        # Validate policy
        policy = self.config.policies.get(policy_number)
        if not policy:
            return {"error": f"Policy {policy_number} not found"}
        if policy.status != "ACTIVE":
            return {"error": f"Policy status is {policy.status}, cannot file claim"}

        # Validate incident date is within coverage period
        inc_dt = self._parse_date(incident_date)
        eff_dt = self._parse_date(policy.effective_date)
        exp_dt = self._parse_date(policy.expiry_date)
        if inc_dt < eff_dt:
            return {"error": f"Incident date {incident_date} is before policy effective date {policy.effective_date}"}
        if inc_dt > exp_dt:
            return {"error": f"Incident date {incident_date} is after policy expiry date {policy.expiry_date}"}

        # 90-day filing window
        now = self._now()
        days_since_incident = (now - inc_dt).days
        if days_since_incident > 90:
            return {"error": f"Claim must be filed within 90 days of incident ({days_since_incident} days have passed)"}

        # Get plan and benefit
        plan = self.config.plans.get(policy.plan_code)
        if not plan:
            return {"error": f"Plan {policy.plan_code} not found"}

        benefit = self._get_benefit(policy.plan_code, claim_type)
        if not benefit:
            return {"error": f"Coverage type {claim_type} not found for plan {policy.plan_code}"}

        # Check for duplicate claim
        for existing_claim in self.config.claims.values():
            if (existing_claim.policy_number == policy_number and
                existing_claim.claim_type == claim_type and
                existing_claim.incident_date == incident_date and
                existing_claim.status not in ("REJECTED",)):
                return {"error": "A claim with the same type and incident date already exists"}

        # Check cumulative payouts
        cum_payouts = self.config.cumulative_payouts.get(policy_number, {})
        already_paid = cum_payouts.get(claim_type, 0.0)

        # Determine coverage limit
        limit_val = benefit.limit_amount
        if benefit.limit_type == "PERCENT_OF_TRIP_COST":
            # Get trip cost from quote's trip detail
            quote = self.config.quotes.get(policy.quote_id)
            trip_cost = 0.0
            if quote and quote.trip_detail:
                trip_cost = quote.trip_detail.trip_cost
            limit_val = trip_cost * (benefit.limit_amount / 100.0)

        remaining_limit = limit_val - already_paid
        if remaining_limit <= 0:
            return {"error": f"Coverage limit ({limit_val}) for {claim_type} has been fully exhausted"}

        # Amount check
        adjusted_amount = amount_requested

        # TRIP_DELAY: check waiting hours
        if claim_type == "TRIP_DELAY":
            if delay_hours is None:
                return {"error": "delay_hours is required for TRIP_DELAY claims"}
            if delay_hours < benefit.waiting_hours:
                return {"error": f"Trip delay of {delay_hours}h is less than the waiting period of {benefit.waiting_hours}h. Claim rejected."}

        # BAGGAGE_LOSS: apply per-item sub-limit
        if claim_type == "BAGGAGE_LOSS" and benefit.per_item_limit > 0:
            adjusted_amount = min(adjusted_amount, benefit.per_item_limit)

        # Cap by remaining limit
        if adjusted_amount > remaining_limit:
            adjusted_amount = remaining_limit

        # Pre-existing condition check for medical claims
        if claim_type in ("MEDICAL_EXPENSE", "MEDICAL_EVACUATION"):
            init_pay_date = self._parse_date(self.config.initial_payment_date)
            purchase_date = self._from_iso(policy.created_at)
            days_since_init = (purchase_date - init_pay_date).days
            if days_since_init > plan.pre_existing_waiver_window_days:
                # Check if any traveler has pre-existing condition
                for traveler in policy.travelers:
                    if traveler.has_pre_existing_condition:
                        return {"error": f"Claim rejected: Traveler {traveler.first_name} {traveler.last_name} has a pre-existing condition and the waiver window ({plan.pre_existing_waiver_window_days} days from initial payment) has expired."}

        # Create claim
        claim_id = self._uuid()
        created_at = self._to_iso(now)

        claim = Claim(
            id=claim_id,
            policy_number=policy_number,
            claim_type=claim_type,
            status="SUBMITTED",
            incident_date=incident_date,
            incident_description=incident_description,
            amount_requested=adjusted_amount,
            amount_approved=0.0,
            amount_paid=0.0,
            currency=currency,
            deductible_applied=0.0,
            adjuster_notes="",
            rejection_reason="",
            delay_hours=delay_hours,
            filed_at=created_at,
            resolved_at="",
            created_at=created_at,
        )
        self.config.claims[claim_id] = claim

        # Attach documents
        doc_results = []
        for doc_data in (documents or []):
            doc_type = doc_data.get("document_type", "OTHER")
            file_name = doc_data.get("file_name", "document.pdf")
            doc_desc = doc_data.get("description", "")

            if not self._is_valid_filename(file_name):
                return {"error": f"Invalid file format: {file_name}. Allowed: .pdf, .jpg, .jpeg, .png, .doc, .docx"}

            doc_id = self._uuid()
            doc = ClaimDocument(
                id=doc_id,
                claim_id=claim_id,
                document_type=doc_type,
                file_name=file_name,
                description=doc_desc,
                uploaded_at=created_at,
            )
            self.config.claim_documents[doc_id] = doc
            doc_results.append(doc.model_dump())

        result = claim.model_dump()
        result["documents"] = doc_results
        return result

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Retrieve full details and status of a claim, including associated documents and status history.

        Args:
            claim_id: Claim ID.

        Returns:
            The Claim with associated documents.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": f"Claim {claim_id} not found"}

        result = claim.model_dump()
        # Attach documents
        docs = [d.model_dump() for d in self.config.claim_documents.values() if d.claim_id == claim_id]
        result["documents"] = docs
        return result

    @tool
    def list_claims(self,
                    policy_number: Optional[str] = None,
                    status: Optional[str] = None,
                    claim_type: Optional[str] = None,
                    page: int = 1,
                    per_page: int = 20) -> dict:
        """List claims with optional filtering by policy, status, or claim type.

        Args:
            policy_number: Filter by policy number.
            status: Filter by claim status.
            claim_type: Filter by claim type.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated list of claims.
        """
        per_page = min(per_page, 100)
        filtered = []
        for claim in self.config.claims.values():
            if policy_number and claim.policy_number != policy_number:
                continue
            if status and claim.status != status:
                continue
            if claim_type and claim.claim_type != claim_type:
                continue
            filtered.append(claim.model_dump())

        total = len(filtered)
        start = (page - 1) * per_page
        end = start + per_page
        page_results = filtered[start:end]

        return {
            "claims": page_results,
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": (total + per_page - 1) // per_page if total > 0 else 0,
        }

    @tool
    def add_claim_document(self,
                           claim_id: str,
                           document_type: str,
                           file_name: str,
                           description: Optional[str] = None) -> dict:
        """Upload a supporting document to an existing claim.

        Validates claim is not closed. If claim is ADDITIONAL_INFO_REQUIRED and all
        required documents are now present, auto-advances claim to UNDER_REVIEW.

        Args:
            claim_id: Claim to attach document to.
            document_type: MEDICAL_REPORT, POLICE_REPORT, RECEIPT, AIRLINE_DELAY_CERTIFICATE,
                          ITINERARY, PROOF_OF_PAYMENT, CANCELLATION_NOTICE, OTHER.
            file_name: Filename with extension (.pdf, .jpg, .jpeg, .png, .doc, .docx).
            description: Description of document.

        Returns:
            The created ClaimDocument.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": f"Claim {claim_id} not found"}

        closed_statuses = {"APPROVED", "PARTIALLY_APPROVED", "REJECTED", "PAID"}
        if claim.status in closed_statuses:
            return {"error": f"Claim status is {claim.status}, cannot add documents"}

        if not self._is_valid_filename(file_name):
            return {"error": f"Invalid file format: {file_name}. Allowed: .pdf, .jpg, .jpeg, .png, .doc, .docx"}

        now = self._now()
        doc_id = self._uuid()
        doc = ClaimDocument(
            id=doc_id,
            claim_id=claim_id,
            document_type=document_type,
            file_name=file_name,
            description=description or "",
            uploaded_at=self._to_iso(now),
        )
        self.config.claim_documents[doc_id] = doc

        # Auto-advance from ADDITIONAL_INFO_REQUIRED to UNDER_REVIEW
        if claim.status == "ADDITIONAL_INFO_REQUIRED":
            claim.status = "UNDER_REVIEW"

        return doc.model_dump()

    @tool
    def get_coverage_details(self, plan_code: str) -> dict:
        """Get detailed coverage information (limits, exclusions, sub-limits) for a specific plan.

        Args:
            plan_code: Plan to inspect.

        Returns:
            Full list of CoverageBenefit objects for the plan.
        """
        plan = self.config.plans.get(plan_code)
        if not plan:
            return {"error": f"Plan {plan_code} not found"}

        coverages = [c.model_dump() for c in self.config.coverages.values() if c.plan_code == plan_code]
        return {
            "plan_code": plan_code,
            "plan_name": plan.name,
            "coverages": coverages,
        }

    @tool
    def approve_claim(self,
                      claim_id: str,
                      adjuster_notes: Optional[str] = None,
                      approved_amount: Optional[float] = None) -> dict:
        """Approve or partially approve a claim.

        Validates the claim is in a reviewable status (SUBMITTED, UNDER_REVIEW).
        Retrieves the associated benefit and policy. Applies the deductible:
        if deductible_type == "PER_CLAIM", subtract deductible_amount;
        if == "WAITING_PERIOD", ensure the waiting period has elapsed.
        Updates claim.amount_approved, claim.amount_paid, and cumulative payouts.

        Args:
            claim_id: The claim to adjudicate.
            adjuster_notes: Internal notes from the claims adjuster.
            approved_amount: Specific approved amount (if None, use amount_requested
                           minus deductible).

        Returns:
            Updated Claim object.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": f"Claim {claim_id} not found"}

        if claim.status not in ("SUBMITTED", "UNDER_REVIEW"):
            return {"error": f"Claim status is {claim.status}, cannot approve. Must be SUBMITTED or UNDER_REVIEW."}

        # Get policy and benefit
        policy = self.config.policies.get(claim.policy_number)
        if not policy:
            return {"error": f"Policy {claim.policy_number} not found"}

        benefit = self._get_benefit(policy.plan_code, claim.claim_type)
        if not benefit:
            return {"error": f"No coverage benefit for {claim.claim_type} on plan {policy.plan_code}"}

        # Determine base amount
        base_amount = approved_amount if approved_amount is not None else claim.amount_requested

        # Check cumulative payouts
        cum_payouts = self.config.cumulative_payouts.get(claim.policy_number, {})
        already_paid = cum_payouts.get(claim.claim_type, 0.0)

        limit_val = benefit.limit_amount
        if benefit.limit_type == "PERCENT_OF_TRIP_COST":
            quote = self.config.quotes.get(policy.quote_id)
            trip_cost = quote.trip_detail.trip_cost if quote and quote.trip_detail else 0.0
            limit_val = trip_cost * (benefit.limit_amount / 100.0)

        remaining_limit = limit_val - already_paid
        if base_amount > remaining_limit:
            base_amount = remaining_limit

        # Apply deductible
        deductible_applied = 0.0
        if benefit.deductible_type == "PER_CLAIM":
            deductible_applied = min(benefit.deductible_amount, base_amount)
            base_amount -= deductible_applied
        elif benefit.deductible_type == "WAITING_PERIOD":
            # Check if waiting period has elapsed (for TRIP_DELAY)
            if claim.claim_type == "TRIP_DELAY":
                if claim.delay_hours is not None and claim.delay_hours < benefit.waiting_hours:
                    return {"error": f"Waiting period of {benefit.waiting_hours}h has not been met (actual delay: {claim.delay_hours}h)"}
            deductible_applied = 0.0  # Waiting period is a time-based deductible, not monetary

        # BAGGAGE_LOSS: ensure per-item limit
        if claim.claim_type == "BAGGAGE_LOSS" and benefit.per_item_limit > 0:
            base_amount = min(base_amount, benefit.per_item_limit)

        # Final approved amount
        final_approved = max(0.0, base_amount)
        final_paid = final_approved

        # Update policy status to CLAIMED if not already
        if policy.status == "ACTIVE":
            policy.status = "CLAIMED"

        # Update claim
        now = self._now()
        claim.status = "APPROVED" if final_approved == claim.amount_requested else "PARTIALLY_APPROVED"
        claim.amount_approved = final_approved
        claim.amount_paid = final_paid
        claim.deductible_applied = deductible_applied
        claim.adjuster_notes = adjuster_notes or ""
        claim.resolved_at = self._to_iso(now)

        # Update cumulative payouts
        if claim.policy_number not in self.config.cumulative_payouts:
            self.config.cumulative_payouts[claim.policy_number] = {}
        if claim.claim_type not in self.config.cumulative_payouts[claim.policy_number]:
            self.config.cumulative_payouts[claim.policy_number][claim.claim_type] = 0.0
        self.config.cumulative_payouts[claim.policy_number][claim.claim_type] += final_paid

        return claim.model_dump()


TOOL_CLASS = TravelGuard

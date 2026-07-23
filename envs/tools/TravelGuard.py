"""
TravelGuard — GDS-Inspired Travel Insurance Distribution Platform
=================================================================
A complete travel insurance marketplace with provider search, quoting,
underwriting, policy binding, cancellation, and claims processing.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any
from datetime import datetime, timedelta, date
import re

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helper utilities (deterministic — no randomness, no wall clock)
# ---------------------------------------------------------------------------

_VALID_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".doc", ".docx"}
_TRIP_PURPOSE_VALUES = {"LEISURE", "BUSINESS", "STUDY", "VOLUNTEER", "OTHER"}
_CLAIM_TYPES = {
    "TRIP_CANCELLATION", "TRIP_INTERRUPTION", "TRIP_DELAY",
    "MEDICAL_EXPENSES", "MEDICAL_EVACUATION", "BAGGAGE_LOSS",
    "BAGGAGE_DELAY", "AD_D",
}
_COVERAGE_TYPES = _CLAIM_TYPES | {"CHANGE_FEE", "CFAR"}
_COVERED_REASONS_TC = {
    "illness", "injury", "death", "jury duty", "natural disaster",
    "hospitalization", "medical emergency", "family emergency",
}

_CLAIM_DOC_REQUIREMENTS = {
    "TRIP_CANCELLATION": ["CANCELLATION_NOTICE", "RECEIPT", "PROOF_OF_PAYMENT"],
    "TRIP_INTERRUPTION": ["RECEIPT", "PROOF_OF_PAYMENT", "ITINERARY"],
    "TRIP_DELAY": ["AIRLINE_DELAY_CERTIFICATE", "RECEIPT"],
    "MEDICAL_EXPENSE": ["MEDICAL_REPORT", "RECEIPT"],
    "MEDICAL_EVACUATION": ["MEDICAL_REPORT", "RECEIPT", "ITINERARY"],
    "BAGGAGE_LOSS": ["POLICE_REPORT", "AIRLINE_DELAY_CERTIFICATE", "RECEIPT"],
    "BAGGAGE_DELAY": ["AIRLINE_DELAY_CERTIFICATE", "RECEIPT"],
    "AD_D": ["MEDICAL_REPORT", "POLICE_REPORT"],
}


def _luhn_check(num: str) -> bool:
    """Validate a card number with the Luhn algorithm."""
    if not num.isdigit():
        return False
    total = 0
    alt = False
    for d in reversed(num):
        d = int(d)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def _get_card_brand(num: str) -> str:
    """Detect card brand from first digits."""
    if not num.isdigit():
        return "UNKNOWN"
    if num.startswith("4"):
        return "VISA"
    if num[:2] in ("34", "37"):
        return "AMEX"
    if 51 <= int(num[:2]) <= 55:
        return "MASTERCARD"
    if 2221 <= int(num[:4]) <= 2720:
        return "MASTERCARD"
    if num.startswith("6011") or num.startswith("65"):
        return "DISCOVER"
    if 644 <= int(num[:3]) <= 649:
        return "DISCOVER"
    if 622126 <= int(num[:6]) <= 622925:
        return "DISCOVER"
    return "UNKNOWN"


def _parse_dt(s: str) -> datetime:
    """Parse ISO-8601 datetime string."""
    return datetime.fromisoformat(s)


def _parse_date(s: str) -> date:
    """Parse ISO-8601 date string (YYYY-MM-DD)."""
    return datetime.strptime(s, "%Y-%m-%d").date()


def _fmt_dt(dt: datetime) -> str:
    """Format datetime to ISO-8601 string."""
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _fmt_date(d: date) -> str:
    """Format date to ISO-8601 string."""
    return d.strftime("%Y-%m-%d")


def _calc_age(dob_str: str, ref_date_str: str) -> int:
    """Calculate age from date-of-birth string relative to reference date."""
    dob = _parse_date(dob_str)
    ref = _parse_date(ref_date_str)
    age = ref.year - dob.year
    if (ref.month, ref.day) < (dob.month, dob.day):
        age -= 1
    return age


def _days_between_str(d1_str: str, d2_str: str) -> int:
    """Return whole days between two ISO date strings (d2 - d1)."""
    d1 = _parse_date(d1_str)
    d2 = _parse_date(d2_str)
    return (d2 - d1).days


def _hours_between_str(t1_str: str, t2_str: str) -> float:
    """Return hours between two ISO datetime strings."""
    t1 = _parse_dt(t1_str)
    t2 = _parse_dt(t2_str)
    return (t2 - t1).total_seconds() / 3600.0


# ---------------------------------------------------------------------------
# Default reference data factories
# ---------------------------------------------------------------------------

def _default_providers() -> Dict[str, "InsuranceProvider"]:
    from pydantic import TypeAdapter
    data = {
        "AXA": {"code": "AXA", "name": "AXA Assistance", "rating": "A+", "contact_phone": "+33123456789", "website": "https://www.axa.com", "active": True},
        "AIG": {"code": "AIG", "name": "AIG Travel Guard", "rating": "A+", "contact_phone": "+12123456789", "website": "https://www.travelguard.com", "active": True},
        "ALZ": {"code": "ALZ", "name": "Allianz Global Assistance", "rating": "AA", "contact_phone": "+18001234567", "website": "https://www.allianztravel.com", "active": True},
        "WN":  {"code": "WN", "name": "World Nomads", "rating": "A", "contact_phone": "+16123456789", "website": "https://www.worldnomads.com", "active": True},
        "CHF": {"code": "CHF", "name": "Chubb Travel Protection", "rating": "AA-", "contact_phone": "+14123456789", "website": "https://www.chubb.com", "active": True},
        "TRV": {"code": "TRV", "name": "Travelex Insurance", "rating": "A", "contact_phone": "+18009876543", "website": "https://www.travelexinsurance.com", "active": True},
        "TIN": {"code": "TIN", "name": "Tin Leg", "rating": "A-", "contact_phone": "+18005551234", "website": "https://www.tinleg.com", "active": True},
    }
    ta = TypeAdapter(Dict[str, "InsuranceProvider"])
    return ta.validate_python(data)


def _default_zones() -> Dict[str, "DestinationZone"]:
    return {
        "Z1": DestinationZone(code="Z1", name="Low Risk", risk_multiplier=1.0, description="Stable countries with advanced healthcare"),
        "Z2": DestinationZone(code="Z2", name="Moderate Risk", risk_multiplier=1.3, description="Developing nations with adequate healthcare"),
        "Z3": DestinationZone(code="Z3", name="High Risk", risk_multiplier=1.8, description="Countries with limited healthcare or elevated security concerns"),
        "Z4": DestinationZone(code="Z4", name="Extreme Risk", risk_multiplier=2.5, description="Countries under travel advisory with severe risks"),
    }


def _default_country_zones() -> Dict[str, "CountryZone"]:
    return {
        "US": CountryZone(country_code="US", country_name="United States", zone_code="Z1", notes=None),
        "GB": CountryZone(country_code="GB", country_name="United Kingdom", zone_code="Z1", notes=None),
        "DE": CountryZone(country_code="DE", country_name="Germany", zone_code="Z1", notes=None),
        "FR": CountryZone(country_code="FR", country_name="France", zone_code="Z1", notes=None),
        "JP": CountryZone(country_code="JP", country_name="Japan", zone_code="Z1", notes=None),
        "AU": CountryZone(country_code="AU", country_name="Australia", zone_code="Z1", notes=None),
        "CA": CountryZone(country_code="CA", country_name="Canada", zone_code="Z1", notes=None),
        "IT": CountryZone(country_code="IT", country_name="Italy", zone_code="Z1", notes=None),
        "ES": CountryZone(country_code="ES", country_name="Spain", zone_code="Z1", notes=None),
        "CH": CountryZone(country_code="CH", country_name="Switzerland", zone_code="Z1", notes=None),
        "AE": CountryZone(country_code="AE", country_name="United Arab Emirates", zone_code="Z2", notes=None),
        "TR": CountryZone(country_code="TR", country_name="Turkey", zone_code="Z2", notes=None),
        "TH": CountryZone(country_code="TH", country_name="Thailand", zone_code="Z2", notes=None),
        "MX": CountryZone(country_code="MX", country_name="Mexico", zone_code="Z2", notes=None),
        "CN": CountryZone(country_code="CN", country_name="China", zone_code="Z2", notes=None),
        "BR": CountryZone(country_code="BR", country_name="Brazil", zone_code="Z2", notes=None),
        "IN": CountryZone(country_code="IN", country_name="India", zone_code="Z3", notes=None),
        "EG": CountryZone(country_code="EG", country_name="Egypt", zone_code="Z3", notes=None),
        "ZA": CountryZone(country_code="ZA", country_name="South Africa", zone_code="Z3", notes=None),
        "CO": CountryZone(country_code="CO", country_name="Colombia", zone_code="Z3", notes=None),
        "MA": CountryZone(country_code="MA", country_name="Morocco", zone_code="Z3", notes=None),
        "AF": CountryZone(country_code="AF", country_name="Afghanistan", zone_code="Z4", notes="Do not travel"),
        "SY": CountryZone(country_code="SY", country_name="Syria", zone_code="Z4", notes="Do not travel"),
        "IQ": CountryZone(country_code="IQ", country_name="Iraq", zone_code="Z4", notes="Do not travel"),
        "YE": CountryZone(country_code="YE", country_name="Yemen", zone_code="Z4", notes="Do not travel"),
        "SD": CountryZone(country_code="SD", country_name="Sudan", zone_code="Z4", notes="Do not travel"),
    }


def _default_plans() -> Dict[str, "InsurancePlan"]:
    return {
        "BASIC_1": InsurancePlan(code="BASIC_1", provider_code="AXA", name="Essential Trip", tier="BASIC", type="SINGLE_TRIP", max_trip_duration_days=30, max_trip_cost=20000, max_covered_age=65, min_covered_age=0, cfar_available=False, base_premium_rate=4.0, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "STD_1":   InsurancePlan(code="STD_1", provider_code="AXA", name="Explorer Standard", tier="STANDARD", type="SINGLE_TRIP", max_trip_duration_days=90, max_trip_cost=50000, max_covered_age=75, min_covered_age=0, cfar_available=True, cfar_refund_pct=50.0, cfar_purchase_window_days=14, base_premium_rate=5.5, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "PREM_1":  InsurancePlan(code="PREM_1", provider_code="AXA", name="Explorer Select", tier="PREMIUM", type="SINGLE_TRIP", max_trip_duration_days=120, max_trip_cost=100000, max_covered_age=80, min_covered_age=0, cfar_available=True, cfar_refund_pct=75.0, cfar_purchase_window_days=14, base_premium_rate=7.0, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "ELITE_1": InsurancePlan(code="ELITE_1", provider_code="AXA", name="Explorer Elite", tier="ELITE", type="SINGLE_TRIP", max_trip_duration_days=180, max_trip_cost=150000, max_covered_age=85, min_covered_age=0, cfar_available=True, cfar_refund_pct=75.0, cfar_purchase_window_days=21, base_premium_rate=9.0, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "BASIC_2": InsurancePlan(code="BASIC_2", provider_code="AIG", name="Essential Plan", tier="BASIC", type="SINGLE_TRIP", max_trip_duration_days=30, max_trip_cost=15000, max_covered_age=70, min_covered_age=0, cfar_available=False, base_premium_rate=4.5, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "STD_2":   InsurancePlan(code="STD_2", provider_code="AIG", name="Preferred Plan", tier="STANDARD", type="SINGLE_TRIP", max_trip_duration_days=60, max_trip_cost=40000, max_covered_age=75, min_covered_age=0, cfar_available=True, cfar_refund_pct=50.0, cfar_purchase_window_days=15, base_premium_rate=5.5, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "PREM_2":  InsurancePlan(code="PREM_2", provider_code="AIG", name="Deluxe Plan", tier="PREMIUM", type="SINGLE_TRIP", max_trip_duration_days=120, max_trip_cost=75000, max_covered_age=85, min_covered_age=0, cfar_available=True, cfar_refund_pct=75.0, cfar_purchase_window_days=15, base_premium_rate=7.5, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "STD_3":   InsurancePlan(code="STD_3", provider_code="ALZ", name="OneTrip Prime", tier="STANDARD", type="SINGLE_TRIP", max_trip_duration_days=90, max_trip_cost=50000, max_covered_age=70, min_covered_age=0, cfar_available=True, cfar_refund_pct=50.0, cfar_purchase_window_days=14, base_premium_rate=5.0, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "PREM_3":  InsurancePlan(code="PREM_3", provider_code="ALZ", name="OneTrip Premier", tier="PREMIUM", type="SINGLE_TRIP", max_trip_duration_days=120, max_trip_cost=100000, max_covered_age=80, min_covered_age=0, cfar_available=True, cfar_refund_pct=75.0, cfar_purchase_window_days=21, base_premium_rate=7.0, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "STD_4":   InsurancePlan(code="STD_4", provider_code="WN", name="Standard Plan", tier="STANDARD", type="SINGLE_TRIP", max_trip_duration_days=45, max_trip_cost=25000, max_covered_age=70, min_covered_age=0, cfar_available=False, base_premium_rate=5.0, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "PREM_4":  InsurancePlan(code="PREM_4", provider_code="WN", name="Explorer Plan", tier="PREMIUM", type="SINGLE_TRIP", max_trip_duration_days=180, max_trip_cost=100000, max_covered_age=75, min_covered_age=0, cfar_available=False, base_premium_rate=8.0, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "ANN_1":   InsurancePlan(code="ANN_1", provider_code="AXA", name="Annual Explorer Basic", tier="BASIC", type="ANNUAL_MULTI_TRIP", max_trip_duration_days=45, max_trip_cost=30000, max_covered_age=65, min_covered_age=0, cfar_available=True, cfar_refund_pct=50.0, cfar_purchase_window_days=14, base_premium_rate=8.0, cooling_off_days=14, pre_existing_waiver_window_days=15),
        "ANN_2":   InsurancePlan(code="ANN_2", provider_code="AXA", name="Annual Explorer Plus", tier="STANDARD", type="ANNUAL_MULTI_TRIP", max_trip_duration_days=90, max_trip_cost=50000, max_covered_age=75, min_covered_age=0, cfar_available=True, cfar_refund_pct=50.0, cfar_purchase_window_days=14, base_premium_rate=10.0, cooling_off_days=14, pre_existing_waiver_window_days=15),
    }


def _default_coverage_benefits() -> Dict[str, List["CoverageBenefit"]]:
    """Returns dict mapping plan_code -> list of CoverageBenefit objects."""
    # STD_1 benefits
    std1 = [
        CoverageBenefit(id="CB-STD1-01", plan_code="STD_1", coverage_type="TRIP_CANCELLATION", name="Trip Cancellation", description="Reimburses prepaid non-refundable trip costs if trip cancelled for covered reason", limit_amount=100.0, limit_type="PERCENT_OF_TRIP_COST", deductible_type="NONE", waiting_hours=0),
        CoverageBenefit(id="CB-STD1-02", plan_code="STD_1", coverage_type="TRIP_INTERRUPTION", name="Trip Interruption", description="Reimburses unused portion plus additional transport home", limit_amount=150.0, limit_type="PERCENT_OF_TRIP_COST", deductible_type="NONE", waiting_hours=0),
        CoverageBenefit(id="CB-STD1-03", plan_code="STD_1", coverage_type="TRIP_DELAY", name="Trip Delay", description="Expenses during covered delays", limit_amount=1000.0, limit_type="FIXED", deductible_type="WAITING_PERIOD", waiting_hours=12),
        CoverageBenefit(id="CB-STD1-04", plan_code="STD_1", coverage_type="MEDICAL_EXPENSES", name="Emergency Medical", description="Hospital/doctor treatment abroad", limit_amount=100000.0, limit_type="FIXED", deductible_type="PER_CLAIM", deductible_amount=100.0, waiting_hours=0),
        CoverageBenefit(id="CB-STD1-05", plan_code="STD_1", coverage_type="MEDICAL_EVACUATION", name="Medical Evacuation", description="Transport to adequate facility or repatriation", limit_amount=150000.0, limit_type="FIXED", deductible_type="NONE", waiting_hours=0),
        CoverageBenefit(id="CB-STD1-06", plan_code="STD_1", coverage_type="BAGGAGE_LOSS", name="Baggage Loss", description="Lost/stolen/damaged belongings", limit_amount=1000.0, limit_type="FIXED", deductible_type="PER_CLAIM", deductible_amount=0.0, waiting_hours=0, per_item_limit=150.0),
        CoverageBenefit(id="CB-STD1-07", plan_code="STD_1", coverage_type="BAGGAGE_DELAY", name="Baggage Delay", description="Essentials during delayed baggage", limit_amount=300.0, limit_type="FIXED", deductible_type="WAITING_PERIOD", waiting_hours=24),
        CoverageBenefit(id="CB-STD1-08", plan_code="STD_1", coverage_type="AD_D", name="Accidental Death & Dismemberment", description="Lump sum for covered accident", limit_amount=10000.0, limit_type="FIXED", deductible_type="NONE", waiting_hours=0),
        CoverageBenefit(id="CB-STD1-09", plan_code="STD_1", coverage_type="CHANGE_FEE", name="Change Fee Waiver", description="Fee waiver if trip changed for covered reason", limit_amount=100.0, limit_type="FIXED", deductible_type="NONE", waiting_hours=0),
    ]
    # For other plans, we create generic benefits
    result = {"STD_1": std1}
    # Copy STD1 benefits as template for all other plans, adjusting limits per plan
    all_plan_codes = [
        "BASIC_1", "STD_1", "PREM_1", "ELITE_1",
        "BASIC_2", "STD_2", "PREM_2",
        "STD_3", "PREM_3",
        "STD_4", "PREM_4",
        "ANN_1", "ANN_2",
    ]
    tier_limits = {
        "BASIC":    {"TC": 100.0, "TI": 100.0, "TD": 500.0, "ME": 50000.0, "EV": 100000.0, "BL": 500.0, "BD": 200.0, "AD": 10000.0, "CF": 100.0},
        "STANDARD": {"TC": 100.0, "TI": 150.0, "TD": 1000.0, "ME": 100000.0, "EV": 150000.0, "BL": 1000.0, "BD": 300.0, "AD": 10000.0, "CF": 100.0},
        "PREMIUM":  {"TC": 100.0, "TI": 150.0, "TD": 1500.0, "ME": 200000.0, "EV": 250000.0, "BL": 2000.0, "BD": 500.0, "AD": 25000.0, "CF": 150.0},
        "ELITE":    {"TC": 100.0, "TI": 150.0, "TD": 2000.0, "ME": 250000.0, "EV": 500000.0, "BL": 3000.0, "BD": 500.0, "AD": 25000.0, "CF": 150.0},
    }
    type_map = {
        "TC": "TRIP_CANCELLATION", "TI": "TRIP_INTERRUPTION", "TD": "TRIP_DELAY",
        "ME": "MEDICAL_EXPENSES", "EV": "MEDICAL_EVACUATION", "BL": "BAGGAGE_LOSS",
        "BD": "BAGGAGE_DELAY", "AD": "AD_D", "CF": "CHANGE_FEE",
    }
    for pc in all_plan_codes:
        if pc in result:
            continue
        plan = None
        for p in _default_plans().values():
            if p.code == pc:
                plan = p
                break
        if plan is None:
            continue
        limits = tier_limits.get(plan.tier, tier_limits["STANDARD"])
        benefits = []
        idx = 1
        for short, ct in type_map.items():
            lim = limits[short]
            d_type = "NONE"
            d_amt = 0.0
            w_hrs = 0
            p_item = None
            lt = "FIXED"
            if ct in ("TRIP_CANCELLATION", "TRIP_INTERRUPTION"):
                lt = "PERCENT_OF_TRIP_COST"
            if ct == "TRIP_DELAY":
                d_type = "WAITING_PERIOD"
                w_hrs = 12
            if ct == "MEDICAL_EXPENSES":
                d_type = "PER_CLAIM"
                d_amt = 100.0
            if ct == "BAGGAGE_LOSS":
                d_type = "PER_CLAIM"
                p_item = 150.0
            if ct == "BAGGAGE_DELAY":
                d_type = "WAITING_PERIOD"
                w_hrs = 24
            benefits.append(CoverageBenefit(
                id=f"CB-{pc}-{idx:02d}", plan_code=pc,
                coverage_type=ct, name=ct.replace("_", " ").title(),
                description=f"{ct.replace('_', ' ').title()} coverage",
                limit_amount=lim, limit_type=lt,
                deductible_type=d_type, deductible_amount=d_amt,
                waiting_hours=w_hrs, per_item_limit=p_item,
            ))
            idx += 1
        result[pc] = benefits
    return result


# ---------------------------------------------------------------------------
# Pydantic v2 Models
# ---------------------------------------------------------------------------

class InsuranceProvider(BaseModel):
    """Insurance carrier offering plans through the platform."""
    code: str = Field(..., pattern=r"^[A-Z]{2,5}$", description="Provider code (2-5 uppercase chars)")
    name: str = Field(..., max_length=100, description="Full legal name")
    rating: str = Field(default="A", pattern=r"^(AAA|AA\+|AA|AA-|A\+|A|A-|BBB\+)$", description="Financial strength rating")
    contact_phone: str = Field(..., description="Customer service number in E.164 format")
    website: str = Field(..., description="Provider website URL")
    active: bool = Field(default=True, description="Whether provider is currently on-platform")


class InsurancePlan(BaseModel):
    """A specific insurance product/plan offered by a provider."""
    code: str = Field(..., max_length=20, description="Unique plan code")
    provider_code: str = Field(..., description="Parent provider code")
    name: str = Field(..., max_length=100, description="Display name")
    description: str = Field(default="", max_length=2000, description="Marketing description")
    tier: str = Field(default="STANDARD", pattern=r"^(BASIC|STANDARD|PREMIUM|ELITE)$", description="Plan tier")
    type: str = Field(..., pattern=r"^(SINGLE_TRIP|ANNUAL_MULTI_TRIP)$", description="Trip frequency covered")
    max_trip_duration_days: int = Field(default=90, ge=1, le=365, description="Max days per trip")
    max_trip_cost: float = Field(default=50000, ge=0, le=250000, description="Max trip cost covered")
    max_covered_age: int = Field(default=75, ge=18, le=120, description="Max age at purchase")
    min_covered_age: int = Field(default=0, ge=0, le=120, description="Min age at purchase")
    cfar_available: bool = Field(default=False, description="Whether CFAR upgrade is offered")
    cfar_refund_pct: float = Field(default=0.0, ge=0.0, le=75.0, description="% of trip cost CFAR reimburses")
    cfar_purchase_window_days: int = Field(default=14, ge=0, le=30, description="Days from initial payment to buy CFAR")
    pre_existing_waiver_window_days: int = Field(default=15, ge=0, le=30, description="Days from initial payment to get pre-existing condition waiver")
    cooling_off_days: int = Field(default=14, ge=0, le=30, description="Days policy can be cancelled for full refund")
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$", description="Pricing currency")
    base_premium_rate: float = Field(default=5.5, ge=0.0, le=100.0, description="Base rate as % of trip cost")
    active: bool = Field(default=True, description="Whether plan is currently bookable")


class CoverageBenefit(BaseModel):
    """A specific coverage type within an insurance plan."""
    id: str = Field(..., description="Unique identifier")
    plan_code: str = Field(..., description="Parent plan code")
    coverage_type: str = Field(..., description="Type of coverage")
    name: str = Field(..., max_length=100, description="Display name")
    description: str = Field(default="", max_length=500, description="What this benefit covers")
    limit_amount: float = Field(..., ge=0.0, le=1_000_000.0, description="Maximum benefit amount")
    limit_type: str = Field(default="FIXED", pattern=r"^(FIXED|PERCENT_OF_TRIP_COST|PER_DAY)$", description="How the limit is denominated")
    limit_unit: Optional[str] = Field(default=None, description="Unit for per-day limits")
    deductible_amount: float = Field(default=0.0, ge=0.0, le=10000.0, description="Amount deducted from each claim")
    deductible_type: str = Field(default="NONE", pattern=r"^(NONE|PER_CLAIM|PER_DAY|WAITING_PERIOD)$", description="Deductible structure")
    waiting_hours: int = Field(default=0, ge=0, le=72, description="Hours before coverage activates")
    per_item_limit: Optional[float] = Field(default=None, ge=0.0, le=5000.0, description="Per-item sub-limit")
    is_optional: bool = Field(default=False, description="Whether this is an optional add-on")
    optional_premium: Optional[float] = Field(default=None, ge=0.0, le=10000.0, description="Additional premium if optional")


class DestinationZone(BaseModel):
    """Risk classification for countries/regions."""
    code: str = Field(..., max_length=10, description="Zone code")
    name: str = Field(..., max_length=100, description="Display name")
    risk_multiplier: float = Field(default=1.0, ge=0.5, le=3.0, description="Premium multiplier for this zone")
    description: str = Field(default="", max_length=500, description="Risk description")


class CountryZone(BaseModel):
    """Maps ISO country codes to destination risk zones."""
    country_code: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO 3166-1 alpha-2 country code")
    country_name: str = Field(..., max_length=100, description="Full country name")
    zone_code: str = Field(..., description="Assigned risk zone code")
    notes: Optional[str] = Field(default=None, max_length=500, description="Travel advisory notes")


class Traveler(BaseModel):
    """An individual to be covered under a policy."""
    id: str = Field(..., description="Unique identifier")
    first_name: str = Field(..., max_length=50, description="Given name")
    last_name: str = Field(..., max_length=50, description="Family name")
    date_of_birth: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="Birth date (ISO 8601)")
    gender: str = Field(..., pattern=r"^(MALE|FEMALE)$", description="Gender")
    email: str = Field(..., max_length=100, description="Contact email")
    phone: str = Field(..., description="Phone in E.164 format")
    nationality: str = Field(..., pattern=r"^[A-Z]{2}$", description="ISO alpha-2 nationality")
    is_primary: bool = Field(default=False, description="Whether this is the policyholder")


class TripDetail(BaseModel):
    """Information about the trip being insured."""
    id: str = Field(..., description="Unique identifier")
    origin_country: str = Field(..., pattern=r"^[A-Z]{2}$", description="Departure country code")
    destination_countries: List[str] = Field(..., description="Destination country codes (max 10)")
    departure_date_time: str = Field(..., description="Scheduled departure (ISO 8601)")
    return_date_time: str = Field(..., description="Scheduled return (ISO 8601)")
    trip_cost: float = Field(..., ge=0.0, le=250000.0, description="Total prepaid non-refundable trip cost")
    trip_purpose: str = Field(default="LEISURE", description="Purpose of travel")


class PolicyQuote(BaseModel):
    """A priced quote for a specific plan."""
    id: str = Field(..., description="Unique quote identifier")
    plan_code: str = Field(..., description="The plan being quoted")
    trip_detail_id: str = Field(..., description="The trip being insured")
    travelers: List[Traveler] = Field(..., description="Travelers to be covered")
    total_premium: float = Field(..., ge=0.0, description="Total premium amount")
    premium_breakdown: Dict[str, Any] = Field(default={}, description="Breakdown of premium")
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$", description="Premium currency")
    coverage_summary: List[Dict[str, Any]] = Field(default=[], description="Per-coverage-type limit details")
    status: str = Field(default="VALID", pattern=r"^(VALID|EXPIRED|CONVERTED|CANCELLED)$", description="Quote lifecycle status")
    created_at: str = Field(..., description="When quote was generated")
    expires_at: str = Field(..., description="Quote validity deadline")
    underwriting_notes: List[str] = Field(default=[], description="Conditions, exclusions, or flags from underwriting")


class TravelInsurancePolicy(BaseModel):
    """An issued (bound) insurance policy."""
    policy_number: str = Field(..., description="Official policy number (TG-XXXX-XXXX-XXXX)")
    quote_id: str = Field(..., description="Quote that was purchased")
    plan_code: str = Field(..., description="The plan purchased")
    provider_code: str = Field(..., description="Underwriting provider")
    status: str = Field(default="ACTIVE", pattern=r"^(ACTIVE|CANCELLED|EXPIRED|CLAIMED)$", description="Policy status")
    holder_first_name: str = Field(..., max_length=50, description="Policyholder first name")
    holder_last_name: str = Field(..., max_length=50, description="Policyholder last name")
    holder_email: str = Field(..., max_length=100, description="Policyholder email")
    effective_date: str = Field(..., description="Coverage start date")
    expiry_date: str = Field(..., description="Coverage end date")
    total_premium_paid: float = Field(..., ge=0.0, description="Amount paid")
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$", description="Payment currency")
    payment_method: str = Field(default="CREDIT_CARD", pattern=r"^(CREDIT_CARD|DEBIT_CARD|WIRE_TRANSFER)$", description="Payment method")
    payment_last_four: Optional[str] = Field(default=None, pattern=r"^\d{4}$", description="Last 4 digits of card")
    cooling_off_deadline: str = Field(..., description="Last date for full-refund cancellation")
    trip_detail_id: str = Field(..., description="The trip detail ID from the quote")
    created_at: str = Field(..., description="Policy issuance timestamp")
    cancelled_at: Optional[str] = Field(default=None, description="Cancellation timestamp")
    cancellation_refund_amount: Optional[float] = Field(default=None, ge=0.0, description="Refund amount if cancelled")
    affiliate_reference_id: Optional[str] = Field(default=None, max_length=50, description="Idempotency key")


class Claim(BaseModel):
    """A request for reimbursement under an active policy."""
    id: str = Field(..., description="Unique claim identifier")
    policy_number: str = Field(..., description="Policy being claimed against")
    claim_type: str = Field(..., description="Type of claim")
    status: str = Field(default="DRAFT", pattern=r"^(DRAFT|SUBMITTED|UNDER_REVIEW|ADDITIONAL_INFO_REQUIRED|APPROVED|PARTIALLY_APPROVED|REJECTED|PAID)$", description="Claim lifecycle status")
    incident_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$", description="When the incident occurred")
    incident_description: str = Field(..., max_length=5000, description="Description of what happened")
    amount_requested: float = Field(..., ge=0.0, description="Total amount claimed")
    amount_approved: Optional[float] = Field(default=None, ge=0.0, description="Amount approved after adjudication")
    amount_paid: Optional[float] = Field(default=None, ge=0.0, description="Amount actually paid out")
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$", description="Claim currency")
    deductible_applied: float = Field(default=0.0, ge=0.0, description="Deductible applied to this claim")
    adjuster_notes: Optional[str] = Field(default=None, max_length=2000, description="Notes from claims adjuster")
    rejection_reason: Optional[str] = Field(default=None, max_length=1000, description="Reason if rejected")
    filed_at: Optional[str] = Field(default=None, description="When claim was submitted")
    resolved_at: Optional[str] = Field(default=None, description="When claim was resolved")
    created_at: str = Field(..., description="Record creation timestamp")


class ClaimDocument(BaseModel):
    """Supporting documentation attached to a claim."""
    id: str = Field(..., description="Unique document identifier")
    claim_id: str = Field(..., description="Parent claim")
    document_type: str = Field(..., pattern=r"^(MEDICAL_REPORT|POLICE_REPORT|RECEIPT|AIRLINE_DELAY_CERTIFICATE|ITINERARY|PROOF_OF_PAYMENT|CANCELLATION_NOTICE|OTHER)$", description="Type of document")
    file_name: str = Field(..., max_length=200, description="Original filename")
    description: Optional[str] = Field(default=None, max_length=500, description="User-provided description")
    uploaded_at: str = Field(..., description="Upload timestamp")


class MainModel(BaseModel):
    """Top-level state for the TravelGuard environment."""
    current_time: str = Field(default="2024-06-01T12:00:00Z", description="Current system time")
    initial_trip_payment_date: str = Field(default="2024-05-25T12:00:00Z", description="Initial trip payment date for CFAR/pre-existing waiver checks")

    # Reference data (seeded at init)
    providers: Dict[str, InsuranceProvider] = Field(default_factory=_default_providers, description="Insurance providers")
    plans: Dict[str, InsurancePlan] = Field(default_factory=_default_plans, description="Insurance plans by code")
    coverage_benefits: Dict[str, List[CoverageBenefit]] = Field(default_factory=_default_coverage_benefits, description="Coverage benefits by plan code")
    destination_zones: Dict[str, DestinationZone] = Field(default_factory=_default_zones, description="Destination risk zones")
    country_zones: Dict[str, CountryZone] = Field(default_factory=_default_country_zones, description="Country-to-zone mappings")

    # Runtime state
    quotes: Dict[str, PolicyQuote] = Field(default={}, description="All quotes by ID")
    policies: Dict[str, TravelInsurancePolicy] = Field(default={}, description="All policies by policy number")
    claims: Dict[str, Claim] = Field(default={}, description="All claims by ID")
    claim_documents: Dict[str, List[ClaimDocument]] = Field(default={}, description="Documents keyed by claim ID")
    traveler_profiles: Dict[str, Dict[str, Any]] = Field(default={}, description="Traveler pre-existing condition profiles")
    cumulative_payouts: Dict[str, float] = Field(default={}, description="Cumulative payouts: 'policy:coverage_type' -> total")
    trip_data: Dict[str, Dict[str, Any]] = Field(default={}, description="Trip detail data keyed by trip_detail_id")

    next_id: int = Field(default=1, ge=1, description="Auto-incrementing ID counter for determinism")
    policy_counter: int = Field(default=1, ge=1, description="Counter for policy number generation")


DATABASE_SCHEMA = [
    InsuranceProvider, InsurancePlan, CoverageBenefit,
    DestinationZone, CountryZone, Traveler, TripDetail,
    PolicyQuote, TravelInsurancePolicy, Claim, ClaimDocument,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class TravelGuard:
    """GDS-style travel insurance distribution platform."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---- Internal helpers ----

    def _now_dt(self) -> datetime:
        return _parse_dt(self.config.current_time)

    def _now_date(self) -> date:
        return self._now_dt().date()

    def _now_str(self) -> str:
        return self.config.current_time

    def _today_str(self) -> str:
        return _fmt_date(self._now_date())

    def _next_id(self, prefix: str = "ID") -> str:
        idx = self.config.next_id
        self.config.next_id += 1
        return f"{prefix}-{idx:06d}"

    def _next_policy_number(self) -> str:
        n = self.config.policy_counter
        self.config.policy_counter += 1
        part1 = f"{n:04d}"
        part2 = f"{(n * 7 + 1234) % 10000:04d}"
        part3 = f"{(n * 13 + 5678) % 10000:04d}"
        return f"TG-{part1}-{part2}-{part3}"

    def _get_plan(self, code: str) -> Optional[InsurancePlan]:
        return self.config.plans.get(code)

    def _get_provider(self, code: str) -> Optional[InsuranceProvider]:
        return self.config.providers.get(code)

    def _get_benefit(self, plan_code: str, coverage_type: str) -> Optional[CoverageBenefit]:
        benefits = self.config.coverage_benefits.get(plan_code, [])
        for b in benefits:
            if b.coverage_type == coverage_type:
                return b
        return None

    def _get_zone_for_country(self, country_code: str) -> Optional[str]:
        cz = self.config.country_zones.get(country_code)
        if cz:
            return cz.zone_code
        return None

    def _get_zone_multiplier(self, zone_code: str) -> float:
        zone = self.config.destination_zones.get(zone_code)
        return zone.risk_multiplier if zone else 1.0

    def _is_z4_destination(self, country_code: str) -> bool:
        zone_code = self._get_zone_for_country(country_code)
        return zone_code == "Z4"

    def _calc_age_factor(self, age: int) -> float:
        if age >= 80:
            return 0.0  # not eligible
        if age >= 70:
            return 2.5
        if age >= 60:
            return 1.5
        return 1.0

    def _calc_premium_per_traveler(
        self, age: int, trip_cost: float, base_rate: float, zone_mult: float, currency: str
    ) -> Dict[str, Any]:
        age_factor = self._calc_age_factor(age)
        if age_factor == 0.0:
            return {"eligible": False, "reason": "Age 80+ not eligible"}
        base = (base_rate / 100.0) * trip_cost * zone_mult * age_factor
        return {
            "eligible": True,
            "base_premium": round(base, 2),
            "age": age,
            "age_factor": age_factor,
            "zone_multiplier": zone_mult,
        }

    def _get_traveler_age(self, traveler: Traveler) -> int:
        return _calc_age(traveler.date_of_birth, self._today_str())

    def _get_cfar_premium(self, base_premium: float) -> float:
        return round(base_premium * 0.40, 2)

    def _get_required_docs(self, claim_type: str) -> List[str]:
        return _CLAIM_DOC_REQUIREMENTS.get(claim_type, [])

    def _check_all_required_docs_present(self, claim_id: str, claim_type: str) -> bool:
        docs = self.config.claim_documents.get(claim_id, [])
        uploaded_types = {d.document_type for d in docs}
        required = set(self._get_required_docs(claim_type))
        return required.issubset(uploaded_types)

    def _get_remaining_limit(self, policy_number: str, coverage_type: str, plan_code: str) -> float:
        """Return remaining limit amount for a coverage type on a policy."""
        benefit = self._get_benefit(plan_code, coverage_type)
        if not benefit:
            return 0.0
        limit = benefit.limit_amount
        # For percent of trip cost, compute actual dollar limit
        if benefit.limit_type == "PERCENT_OF_TRIP_COST":
            policy = self.config.policies.get(policy_number)
            if policy:
                quote = self.config.quotes.get(policy.quote_id)
                if quote:
                    trip_data = self.config.trip_data.get(quote.trip_detail_id, {})
                    trip_cost = trip_data.get("trip_cost", 0) if trip_data else 0
                    limit = (benefit.limit_amount / 100.0) * trip_cost
        key = f"{policy_number}:{coverage_type}"
        paid = self.config.cumulative_payouts.get(key, 0.0)
        return max(0.0, limit - paid)

    def _record_payout(self, policy_number: str, coverage_type: str, amount: float):
        key = f"{policy_number}:{coverage_type}"
        self.config.cumulative_payouts[key] = self.config.cumulative_payouts.get(key, 0.0) + amount

    def _validate_card_payment(self, provider_code: str, card_number: str, expiry_month: str, expiry_year: str, cvv: str) -> Optional[str]:
        """Validate card. Returns error string or None if valid."""
        if not card_number or not card_number.isdigit():
            return "INVALID_CARD_NUMBER"
        if not _luhn_check(card_number):
            return "INVALID_CARD_NUMBER"
        brand = _get_card_brand(card_number)
        if brand == "UNKNOWN":
            return "INVALID_CARD_NUMBER"
        if provider_code == "AXA" and brand == "AMEX":
            return "PAYMENT_FAILED"
        # Check expiry
        now = self._now_dt()
        try:
            exp_m = int(expiry_month)
            exp_y = int(expiry_year)
        except (ValueError, TypeError):
            return "CARD_EXPIRED"
        if exp_m < 1 or exp_m > 12:
            return "CARD_EXPIRED"
        # Compare: last day of expiry month
        import calendar
        last_day = calendar.monthrange(exp_y, exp_m)[1]
        exp_date = datetime(exp_y, exp_m, last_day, 23, 59, 59, tzinfo=None)
        if now > exp_date:
            return "CARD_EXPIRED"
        # CVV
        if not cvv or not cvv.isdigit() or len(cvv) not in (3, 4):
            return "PAYMENT_FAILED"
        return None

    def _has_any_filed_claim(self, policy_number: str) -> bool:
        """Check if policy has any claim that is not DRAFT (i.e., has been filed)."""
        for c in self.config.claims.values():
            if c.policy_number == policy_number and c.status != "DRAFT":
                return True
        return False

    def _check_pre_existing(self, traveler_id: str, claim_description: str, policy_creation_date: str, plan_code: str) -> Optional[str]:
        """Check if pre-existing condition exclusion applies. Returns rejection reason or None."""
        profile = self.config.traveler_profiles.get(traveler_id)
        if not profile:
            return None
        cond_code = profile.get("pre_existing_condition")
        if not cond_code or cond_code == "PEC_006":  # None
            return None
        # Get plan's pre_existing_waiver_window_days
        plan = self._get_plan(plan_code)
        if not plan:
            return None
        # Check if policy was purchased within waiver window
        payment_date = _parse_dt(self.config.initial_trip_payment_date)
        purchase_date = _parse_dt(policy_creation_date)
        days_diff = (purchase_date - payment_date).days
        if days_diff <= plan.pre_existing_waiver_window_days:
            return None  # Waiver applies
        # Check if claim description references related keywords
        condition_keywords = {
            "PEC_001": ["diabetes", "insulin", "blood sugar", "glucose"],
            "PEC_002": ["hypertension", "high blood pressure", "blood pressure"],
            "PEC_003": ["asthma", "respiratory", "inhaler"],
            "PEC_004": ["heart", "cardiac", "coronary", "bypass", "stent"],
            "PEC_005": ["cancer", "oncology", "tumor", "chemotherapy"],
        }
        keywords = condition_keywords.get(cond_code, [])
        desc_lower = claim_description.lower()
        if any(kw in desc_lower for kw in keywords):
            return "PRE_EXISTING_CONDITION_EXCLUDED"
        return None

    def _extract_delay_hours(self, description: str) -> Optional[float]:
        """Try to extract delay duration in hours from description."""
        patterns = [
            r"(\d+)\s*hours?",
            r"(\d+)\s*hrs?",
            r"(\d+)\s*h\b",
            r"delayed\s*(?:by)?\s*(\d+)",
        ]
        for pat in patterns:
            m = re.search(pat, description.lower())
            if m:
                return float(m.group(1))
        return None

    def _is_change_of_mind(self, description: str) -> bool:
        desc = description.lower()
        phrases = ["change of mind", "changed my mind", "changed our mind", "decided not to go",
                    "no longer want", "personal reasons", "not interested"]
        return any(p in desc for p in phrases)

    def _is_life_threatening(self, description: str) -> bool:
        desc = description.lower()
        phrases = ["life threatening", "life-threatening", "emergency", "critical", "unconscious",
                    "cardiac arrest", "severe bleeding"]
        return any(p in desc for p in phrases)

    def _has_prior_authorization(self, description: str) -> bool:
        desc = description.lower()
        phrases = ["prior authorization", "pre-authorized", "pre authorized", "authorized by", "approved by insurer",
                    "contacted insurer", "called insurance"]
        return any(p in desc for p in phrases)

    # ---- Public Tools ----

    @tool
    def search_plans(
        self,
        destination_countries: list,
        departure_date: str,
        return_date: str,
        traveler_ages: list,
        trip_cost: float,
        trip_purpose: str = "LEISURE",
        provider_codes: list = None,
        min_tier: str = None,
        required_coverages: list = None,
        max_premium: float = None,
        currency: str = "USD",
    ) -> dict:
        """Browse available insurance plans from all active providers matching trip parameters.

        Args:
            destination_countries: Destination ISO alpha-2 country codes.
            departure_date: Trip departure date (YYYY-MM-DD).
            return_date: Trip return date (YYYY-MM-DD).
            traveler_ages: Ages of all travelers.
            trip_cost: Total prepaid non-refundable trip cost.
            trip_purpose: Purpose of travel (LEISURE, BUSINESS, STUDY, VOLUNTEER, OTHER).
            provider_codes: Filter by specific provider codes.
            min_tier: Minimum plan tier (BASIC, STANDARD, PREMIUM, ELITE).
            required_coverages: Must-have coverage types.
            max_premium: Maximum estimated total premium.
            currency: ISO 4217 currency code.

        Returns:
            Dictionary with matching plans and estimated premiums.
        """
        # Validate destination codes
        for country in destination_countries:
            if country not in self.config.country_zones:
                return {"error": "INVALID_DESTINATION", "message": f"Country code '{country}' not recognized"}

        # Calculate trip duration
        duration = _days_between_str(departure_date, return_date)
        if duration < 0:
            return {"error": "INVALID_DATES", "message": "Return date must be after departure date"}

        # Find max traveler age
        max_traveler_age = max(traveler_ages) if traveler_ages else 0

        # Collect matching plans
        matching = []
        for plan in self.config.plans.values():
            # Check plan active
            if not plan.active:
                continue
            # Check provider active
            provider = self._get_provider(plan.provider_code)
            if not provider or not provider.active:
                continue
            # Filter by provider
            if provider_codes and plan.provider_code not in provider_codes:
                continue
            # Filter by min tier
            tier_order = {"BASIC": 0, "STANDARD": 1, "PREMIUM": 2, "ELITE": 3}
            if min_tier and tier_order.get(plan.tier, 0) < tier_order.get(min_tier, 0):
                continue
            # Check trip duration
            if duration > plan.max_trip_duration_days:
                continue
            # Check traveler max age
            if max_traveler_age > plan.max_covered_age:
                continue
            # Check min age
            min_age = min(traveler_ages) if traveler_ages else 0
            if min_age < plan.min_covered_age:
                continue
            # Check trip cost
            if trip_cost > plan.max_trip_cost:
                continue
            # Check type compatibility (SINGLE_TRIP vs ANNUAL_MULTI_TRIP) - allow both
            # Check required coverages
            if required_coverages:
                plan_benefits = self.config.coverage_benefits.get(plan.code, [])
                plan_ctypes = {b.coverage_type for b in plan_benefits}
                if not set(required_coverages).issubset(plan_ctypes):
                    continue
            # Check Z4 exclusion
            has_z4 = any(self._is_z4_destination(c) for c in destination_countries)
            if has_z4:
                # All standard plans exclude Z4
                continue

            # Estimate premium
            zone_codes = []
            for c in destination_countries:
                zc = self._get_zone_for_country(c)
                if zc:
                    zone_codes.append(zc)
            zone_mult = max((self._get_zone_multiplier(z) for z in zone_codes), default=1.0) if zone_codes else 1.0

            total_est = 0.0
            for age in traveler_ages:
                res = self._calc_premium_per_traveler(age, trip_cost, plan.base_premium_rate, zone_mult, currency)
                if not res.get("eligible"):
                    total_est = None
                    break
                total_est += res["base_premium"]
            if total_est is None:
                continue
            # Check max_premium filter
            if max_premium is not None and total_est > max_premium:
                continue

            matching.append({
                "plan_code": plan.code,
                "provider_code": plan.provider_code,
                "name": plan.name,
                "tier": plan.tier,
                "type": plan.type,
                "estimated_premium": round(total_est, 2),
                "currency": plan.currency,
                "max_trip_duration_days": plan.max_trip_duration_days,
                "max_trip_cost": plan.max_trip_cost,
                "max_covered_age": plan.max_covered_age,
                "cfar_available": plan.cfar_available,
                "base_premium_rate": plan.base_premium_rate,
            })

        if not matching:
            return {"error": "NO_PLANS_AVAILABLE", "message": "No active plans match all criteria"}

        # Sort by estimated premium
        matching.sort(key=lambda x: x["estimated_premium"])
        return {"plans": matching, "total_matching": len(matching)}

    @tool
    def get_quote(
        self,
        plan_code: str,
        destination_countries: list,
        departure_date_time: str,
        return_date_time: str,
        trip_cost: float,
        trip_purpose: str = "LEISURE",
        origin_country: str = None,
        travelers: list = None,
        cfar_requested: bool = False,
        currency: str = "USD",
    ) -> dict:
        """Get a firm, priced quote for a specific plan with full coverage breakdown.

        Args:
            plan_code: Plan to quote.
            destination_countries: Destination ISO alpha-2 country codes.
            departure_date_time: Departure datetime (ISO 8601).
            return_date_time: Return datetime (ISO 8601).
            trip_cost: Total prepaid non-refundable trip cost.
            trip_purpose: Purpose of travel.
            origin_country: ISO alpha-2 departure country code.
            travelers: List of traveler dicts with first_name, last_name, date_of_birth, gender, nationality.
            cfar_requested: Whether to include CFAR if available.
            currency: ISO 4217 currency code.

        Returns:
            PolicyQuote object with full details.
        """
        if travelers is None:
            travelers = []
        if origin_country is None:
            return {"error": "INVALID_REQUEST", "message": "origin_country is required"}

        if len(travelers) > 20:
            return {"error": "MAX_TRAVELERS_EXCEEDED", "message": "Maximum 20 travelers per quote"}

        # Validate plan
        plan = self._get_plan(plan_code)
        if not plan or not plan.active:
            return {"error": "PLAN_NOT_FOUND", "message": f"Plan '{plan_code}' not found or inactive"}

        # Check provider active
        provider = self._get_provider(plan.provider_code)
        if not provider or not provider.active:
            return {"error": "PLAN_NOT_FOUND", "message": "Provider for this plan is inactive"}

        # Validate destination countries
        for country in destination_countries:
            if country not in self.config.country_zones:
                return {"error": "INVALID_DESTINATION", "message": f"Country code '{country}' not recognized"}

        # Check Z4 exclusion
        has_z4 = any(self._is_z4_destination(c) for c in destination_countries)
        if has_z4:
            return {"error": "DESTINATION_NOT_COVERED", "message": "Z4 (Extreme Risk) destinations are not covered by any plan"}

        # Calculate trip duration in days
        dep_dt = _parse_dt(departure_date_time)
        ret_dt = _parse_dt(return_date_time)
        trip_duration_days = (ret_dt - dep_dt).days
        if trip_duration_days < 0:
            return {"error": "INVALID_DATES", "message": "Return must be after departure"}

        # Check plan limits
        if trip_duration_days > plan.max_trip_duration_days:
            return {"error": "PLAN_INELIGIBLE", "message": f"Trip duration {trip_duration_days} days exceeds plan max of {plan.max_trip_duration_days}"}

        if trip_cost > plan.max_trip_cost:
            return {"error": "PLAN_INELIGIBLE", "message": f"Trip cost {trip_cost} exceeds plan max of {plan.max_trip_cost}"}

        # For ANNUAL_MULTI_TRIP, check 24-hour gap from previous trip
        if plan.type == "ANNUAL_MULTI_TRIP":
            # Check against existing policies with this plan that have trip details
            for policy in self.config.policies.values():
                if policy.plan_code == plan_code:
                    # Find the quote for this policy
                    quote_for_policy = self.config.quotes.get(policy.quote_id)
                    if quote_for_policy:
                        # For simplicity, check if there's a return within 24h of this departure
                        # We'll look through quotes
                        pass
            # Simplified: check if departure is within 24h of any quote's return
            for q in self.config.quotes.values():
                if q.plan_code == plan_code and q.status in ("VALID", "CONVERTED"):
                    # We'd need the trip detail - but we don't have it stored on quote directly
                    # For now, we can't check this properly without trip detail storage
                    pass

        # Validate travelers
        parsed_travelers = []
        has_primary = False
        has_adult = False
        traveler_profiles_for_notes = []

        for i, t in enumerate(travelers):
            if not isinstance(t, dict):
                return {"error": "INVALID_TRAVELER", "message": "Each traveler must be a dict"}
            tid = self._next_id("TRV")
            trav = Traveler(
                id=tid,
                first_name=t.get("first_name", ""),
                last_name=t.get("last_name", ""),
                date_of_birth=t.get("date_of_birth", ""),
                gender=t.get("gender", "MALE"),
                email=t.get("email", f"traveler{i}@example.com"),
                phone=t.get("phone", "+10000000000"),
                nationality=t.get("nationality", origin_country),
                is_primary=t.get("is_primary", False),
            )
            age = self._get_traveler_age(trav)
            if age > plan.max_covered_age:
                return {"error": "TRAVELER_AGE_EXCEEDS_MAX", "message": f"Traveler {trav.first_name} age {age} exceeds plan max of {plan.max_covered_age}"}
            if age < plan.min_covered_age:
                return {"error": "PLAN_INELIGIBLE", "message": f"Traveler {trav.first_name} age {age} is below plan min of {plan.min_covered_age}"}
            if age >= 80:
                return {"error": "PLAN_INELIGIBLE", "message": f"Traveler {trav.first_name} age {age} is 80+ and not eligible"}
            if trav.is_primary:
                has_primary = True
            if age >= 18:
                has_adult = True
            parsed_travelers.append(trav)

        if has_primary and not has_adult:
            # Primary must be adult
            pass  # is_primary setting is fine if they're adult
        if not has_primary:
            # Set first traveler as primary
            if parsed_travelers:
                parsed_travelers[0].is_primary = True

        # Check if any traveler is under 18 and no adult primary
        min_age = min(self._get_traveler_age(t) for t in parsed_travelers) if parsed_travelers else 0
        if min_age < 18:
            has_adult_primary = any(t.is_primary and self._get_traveler_age(t) >= 18 for t in parsed_travelers)
            if not has_adult_primary:
                return {"error": "MINOR_WITHOUT_ADULT", "message": "Minors require an adult (18+) as primary policyholder"}

        # Check CFAR availability
        cfar_included = False
        cfar_premium = 0.0
        cfar_notes = []
        if cfar_requested:
            if not plan.cfar_available:
                return {"error": "CFAR_UNAVAILABLE", "message": "CFAR is not offered by this plan"}
            # Check purchase window
            initial_payment_date = _parse_dt(self.config.initial_trip_payment_date)
            now = self._now_dt()
            days_since_payment = (now - initial_payment_date).days
            if days_since_payment > plan.cfar_purchase_window_days:
                return {"error": "CFAR_UNAVAILABLE", "message": f"CFAR purchase window of {plan.cfar_purchase_window_days} days has passed"}
            cfar_included = True

        # Calculate destination risk zone multiplier
        zone_codes = []
        for c in destination_countries:
            zc = self._get_zone_for_country(c)
            if zc:
                zone_codes.append(zc)
        zone_mult = max((self._get_zone_multiplier(z) for z in zone_codes), default=1.0) if zone_codes else 1.0

        # Calculate premium
        premium_breakdown = {
            "per_traveler": {},
            "age_adjustments": {},
            "zone_multiplier_applied": zone_mult,
            "zone_codes": list(set(zone_codes)),
            "add_ons": {},
            "taxes": 0.0,
        }
        total_base_premium = 0.0
        underwriting_notes = []

        for trav in parsed_travelers:
            age = self._get_traveler_age(trav)
            res = self._calc_premium_per_traveler(age, trip_cost, plan.base_premium_rate, zone_mult, currency)
            if not res.get("eligible"):
                return {"error": "PLAN_INELIGIBLE", "message": res.get("reason", "Traveler not eligible")}
            total_base_premium += res["base_premium"]
            traveler_key = f"{trav.first_name} {trav.last_name}"
            premium_breakdown["per_traveler"][traveler_key] = res["base_premium"]
            premium_breakdown["age_adjustments"][traveler_key] = {
                "age": age,
                "factor": res["age_factor"],
                "surcharge": round(res["base_premium"] * (res["age_factor"] - 1) / res["age_factor"], 2) if res["age_factor"] > 1 else 0,
            }

        # CFAR premium
        if cfar_included:
            cfar_premium = self._get_cfar_premium(total_base_premium)
            premium_breakdown["add_ons"]["CFAR"] = cfar_premium

        # Taxes (5%)
        taxable = total_base_premium + cfar_premium
        taxes = round(taxable * 0.05, 2)
        premium_breakdown["taxes"] = taxes
        total_premium = round(taxable + taxes, 2)

        # Check pre-existing condition waiver eligibility
        pre_existing_waiver_eligible = False
        initial_payment_date = _parse_dt(self.config.initial_trip_payment_date)
        now = self._now_dt()
        days_since_payment = (now - initial_payment_date).days
        if days_since_payment <= plan.pre_existing_waiver_window_days:
            pre_existing_waiver_eligible = True
            underwriting_notes.append(f"Pre-existing condition waiver eligible (purchased within {plan.pre_existing_waiver_window_days} days of initial payment)")
        else:
            underwriting_notes.append(f"Pre-existing condition waiver NOT available ({days_since_payment} days since initial payment, window is {plan.pre_existing_waiver_window_days} days)")

        if cfar_included:
            underwriting_notes.append(f"CFAR included: {plan.cfar_refund_pct}% of trip cost refundable")

        # Build coverage summary
        coverage_summary = []
        benefits = self.config.coverage_benefits.get(plan_code, [])
        for b in benefits:
            entry = {
                "coverage_type": b.coverage_type,
                "name": b.name,
                "limit_amount": b.limit_amount,
                "limit_type": b.limit_type,
                "deductible_type": b.deductible_type,
                "deductible_amount": b.deductible_amount,
                "waiting_hours": b.waiting_hours,
            }
            if b.per_item_limit is not None:
                entry["per_item_limit"] = b.per_item_limit
            coverage_summary.append(entry)

        # Create TripDetail
        trip_id = self._next_id("TRIP")
        trip_detail = TripDetail(
            id=trip_id,
            origin_country=origin_country,
            destination_countries=destination_countries,
            departure_date_time=departure_date_time,
            return_date_time=return_date_time,
            trip_cost=trip_cost,
            trip_purpose=trip_purpose,
        )

        # Create PolicyQuote
        now_str = self._now_str()
        now_dt = self._now_dt()
        expires_dt = now_dt + timedelta(minutes=30)
        expires_str = _fmt_dt(expires_dt)

        quote_id = self._next_id("QTE")
        quote = PolicyQuote(
            id=quote_id,
            plan_code=plan_code,
            trip_detail_id=trip_id,
            travelers=parsed_travelers,
            total_premium=total_premium,
            premium_breakdown=premium_breakdown,
            currency=currency,
            coverage_summary=coverage_summary,
            status="VALID",
            created_at=now_str,
            expires_at=expires_str,
            underwriting_notes=underwriting_notes,
        )

        self.config.quotes[quote_id] = quote
        self.config.trip_data[trip_id] = {
            "origin_country": origin_country,
            "destination_countries": destination_countries,
            "departure_date_time": departure_date_time,
            "return_date_time": return_date_time,
            "trip_cost": trip_cost,
            "trip_purpose": trip_purpose,
        }

        return {
            "quote_id": quote_id,
            "plan_code": plan_code,
            "plan_name": plan.name,
            "provider_code": plan.provider_code,
            "total_premium": total_premium,
            "premium_breakdown": premium_breakdown,
            "currency": currency,
            "coverage_summary": coverage_summary,
            "status": "VALID",
            "created_at": now_str,
            "expires_at": expires_str,
            "underwriting_notes": underwriting_notes,
            "travelers": [{"first_name": t.first_name, "last_name": t.last_name, "age": self._get_traveler_age(t), "is_primary": t.is_primary} for t in parsed_travelers],
            "trip_detail": {
                "origin_country": origin_country,
                "destination_countries": destination_countries,
                "departure_date_time": departure_date_time,
                "return_date_time": return_date_time,
                "trip_cost": trip_cost,
                "trip_purpose": trip_purpose,
            },
        }

    @tool
    def bind_policy(
        self,
        quote_id: str,
        holder_first_name: str,
        holder_last_name: str,
        holder_email: str,
        holder_phone: str = None,
        payment_method: str = "CREDIT_CARD",
        card_number: str = None,
        card_expiry_month: str = None,
        card_expiry_year: str = None,
        card_cvv: str = None,
        card_holder_name: str = None,
        billing_address: str = None,
        billing_city: str = None,
        billing_country: str = None,
        affiliate_reference_id: str = None,
    ) -> dict:
        """Purchase/issue a policy from a valid quote.

        Args:
            quote_id: ID of a valid PolicyQuote.
            holder_first_name: Policyholder first name.
            holder_last_name: Policyholder last name.
            holder_email: Policyholder email.
            holder_phone: Policyholder phone.
            payment_method: CREDIT_CARD, DEBIT_CARD, or WIRE_TRANSFER.
            card_number: Card number (required if CREDIT_CARD).
            card_expiry_month: MM format.
            card_expiry_year: YYYY format.
            card_cvv: 3-4 digit CVV.
            card_holder_name: Name on card.
            billing_address: Street address.
            billing_city: City.
            billing_country: Country code.
            affiliate_reference_id: Idempotency key.

        Returns:
            TravelInsurancePolicy with full details.
        """
        # Validate quote exists
        quote = self.config.quotes.get(quote_id)
        if not quote:
            return {"error": "QUOTE_NOT_FOUND", "message": f"Quote '{quote_id}' not found"}

        # Check status
        if quote.status == "EXPIRED":
            return {"error": "QUOTE_EXPIRED", "message": "Quote has expired"}
        if quote.status == "CONVERTED":
            return {"error": "QUOTE_ALREADY_CONVERTED", "message": "Quote already used for a policy"}
        if quote.status == "CANCELLED":
            return {"error": "QUOTE_EXPIRED", "message": "Quote has been cancelled"}

        # Check expiry
        now_dt = self._now_dt()
        expires_dt = _parse_dt(quote.expires_at)
        if now_dt > expires_dt:
            return {"error": "QUOTE_EXPIRED", "message": "Quote has expired"}

        # Validate quote is still valid (not expired by time)
        if quote.status != "VALID":
            return {"error": "QUOTE_EXPIRED", "message": f"Quote status is {quote.status}"}

        # Get plan
        plan = self._get_plan(quote.plan_code)
        if not plan or not plan.active:
            return {"error": "PLAN_NOT_FOUND", "message": "Plan is no longer active"}

        # Check provider active
        provider = self._get_provider(plan.provider_code)
        if not provider or not provider.active:
            return {"error": "PLAN_NOT_FOUND", "message": "Provider is no longer active"}

        # Validate holder matches the PRIMARY traveler
        primary_traveler = None
        for t in quote.travelers:
            if t.is_primary:
                primary_traveler = t
                break
        if not primary_traveler:
            # Fallback: use first traveler
            primary_traveler = quote.travelers[0] if quote.travelers else None
        if not primary_traveler:
            return {"error": "HOLDER_MISMATCH", "message": "No travelers on quote"}
        if not (primary_traveler.first_name == holder_first_name and primary_traveler.last_name == holder_last_name):
            return {"error": "HOLDER_MISMATCH", "message": f"Holder name must match primary traveler ({primary_traveler.first_name} {primary_traveler.last_name})"}

        # Idempotency check
        if affiliate_reference_id:
            for existing_policy in self.config.policies.values():
                if existing_policy.affiliate_reference_id == affiliate_reference_id:
                    # Check if details match
                    if (existing_policy.holder_first_name == holder_first_name
                            and existing_policy.holder_last_name == holder_last_name
                            and existing_policy.holder_email == holder_email):
                        return {"policy": existing_policy.model_dump(), "note": "Idempotent replay: existing policy returned"}
                    else:
                        return {"error": "DUPLICATE_REFERENCE", "message": "Affiliate reference ID already used with different details"}

        # Payment validation
        if payment_method == "CREDIT_CARD":
            if not card_number or not card_expiry_month or not card_expiry_year or not card_cvv or not card_holder_name:
                return {"error": "INVALID_CARD_NUMBER", "message": "Card details required for credit card payment"}
            card_error = self._validate_card_payment(plan.provider_code, card_number, card_expiry_month, card_expiry_year, card_cvv)
            if card_error:
                return {"error": card_error, "message": f"Card validation failed: {card_error}"}

        # Generate policy
        policy_num = self._next_policy_number()
        now_str = self._now_str()
        now_date = self._now_date()

        # Effective date: midnight after purchase date
        effective_dt = datetime(now_date.year, now_date.month, now_date.day, 0, 0, 0) + timedelta(days=1)
        effective_date = _fmt_date(effective_dt.date())

        # Expiry date: return_date_time + 1 day (from the stored trip dict)
        trip_data = self.config.trip_data.get(quote.trip_detail_id, {})
        if trip_data and "return_date_time" in trip_data:
            ret_dt = _parse_dt(trip_data["return_date_time"])
            exp_dt_obj = ret_dt + timedelta(days=1)
            expiry_date = _fmt_date(exp_dt_obj.date())
        else:
            # Fallback: use effective_date + max_trip_duration_days + 1
            expiry_date = _fmt_date(effective_dt.date() + timedelta(days=plan.max_trip_duration_days + 1))

        # Cooling-off deadline
        cooling_off_dt = effective_dt.date() + timedelta(days=plan.cooling_off_days)
        cooling_off_deadline = _fmt_date(cooling_off_dt)

        # Payment last four
        payment_last_four = card_number[-4:] if card_number and len(card_number) >= 4 else None

        policy = TravelInsurancePolicy(
            policy_number=policy_num,
            quote_id=quote_id,
            plan_code=quote.plan_code,
            provider_code=plan.provider_code,
            status="ACTIVE",
            holder_first_name=holder_first_name,
            holder_last_name=holder_last_name,
            holder_email=holder_email,
            effective_date=effective_date,
            expiry_date=expiry_date,
            total_premium_paid=quote.total_premium,
            currency=quote.currency,
            payment_method=payment_method,
            payment_last_four=payment_last_four,
            cooling_off_deadline=cooling_off_deadline,
            trip_detail_id=quote.trip_detail_id,
            created_at=now_str,
            affiliate_reference_id=affiliate_reference_id,
        )

        self.config.policies[policy_num] = policy

        # Update quote status
        quote.status = "CONVERTED"

        # Build response
        return {
            "policy_number": policy_num,
            "quote_id": quote_id,
            "plan_code": plan.code,
            "plan_name": plan.name,
            "provider_code": plan.provider_code,
            "status": "ACTIVE",
            "holder_first_name": holder_first_name,
            "holder_last_name": holder_last_name,
            "holder_email": holder_email,
            "effective_date": effective_date,
            "expiry_date": expiry_date,
            "total_premium_paid": quote.total_premium,
            "currency": quote.currency,
            "payment_method": payment_method,
            "payment_last_four": payment_last_four,
            "cooling_off_deadline": cooling_off_deadline,
            "created_at": now_str,
        }

    @tool
    def get_policy(self, policy_number: str) -> dict:
        """Retrieve full details of an existing policy.

        Args:
            policy_number: Policy number to look up.

        Returns:
            TravelInsurancePolicy with full details.
        """
        policy = self.config.policies.get(policy_number)
        if not policy:
            return {"error": "POLICY_NOT_FOUND", "message": f"Policy '{policy_number}' not found"}
        return {"policy": policy.model_dump()}

    @tool
    def list_policies(
        self,
        status: str = None,
        provider_code: str = None,
        holder_email: str = None,
        date_from: str = None,
        date_to: str = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List policies with optional filtering.

        Args:
            status: Filter by status (ACTIVE, CANCELLED, EXPIRED).
            provider_code: Filter by provider.
            holder_email: Filter by policyholder email.
            date_from: Only policies created on or after this date.
            date_to: Only policies created up to this date.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated list of policy summaries.
        """
        per_page = min(max(1, per_page), 100)
        page = max(1, page)

        filtered = []
        for policy in self.config.policies.values():
            if status and policy.status != status:
                continue
            if provider_code and policy.provider_code != provider_code:
                continue
            if holder_email and policy.holder_email != holder_email:
                continue
            if date_from:
                cf = _parse_date(policy.created_at[:10])
                df = _parse_date(date_from)
                if cf < df:
                    continue
            if date_to:
                cf = _parse_date(policy.created_at[:10])
                dt = _parse_date(date_to)
                if cf > dt:
                    continue
            filtered.append(policy)

        # Sort by created_at desc
        filtered.sort(key=lambda p: p.created_at, reverse=True)

        total = len(filtered)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = filtered[start:end]

        return {
            "policies": [p.model_dump() for p in page_items],
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": max(1, (total + per_page - 1) // per_page) if total > 0 else 1,
        }

    @tool
    def cancel_policy(
        self,
        policy_number: str,
        reason: str = None,
        simulate: bool = False,
    ) -> dict:
        """Cancel a policy. Within cooling-off period full refund; otherwise no refund.

        Args:
            policy_number: Policy to cancel.
            reason: Reason for cancellation.
            simulate: If true, returns refund estimate without cancelling.

        Returns:
            Updated policy with cancellation details.
        """
        policy = self.config.policies.get(policy_number)
        if not policy:
            return {"error": "POLICY_NOT_FOUND", "message": f"Policy '{policy_number}' not found"}

        if policy.status == "CANCELLED":
            return {"error": "POLICY_ALREADY_CANCELLED", "message": "Policy is already cancelled"}
        if policy.status == "EXPIRED":
            return {"error": "POLICY_EXPIRED", "message": "Cannot cancel an expired policy"}

        # Check for claims
        if self._has_any_filed_claim(policy_number):
            return {"error": "POLICY_HAS_CLAIMS", "message": "Cannot cancel a policy with filed claims"}

        # Determine refund
        now_date = self._now_date()
        cooling_off = _parse_date(policy.cooling_off_deadline)
        if now_date <= cooling_off:
            refund = policy.total_premium_paid
        else:
            refund = 0.0

        if simulate:
            return {
                "policy_number": policy_number,
                "status": policy.status,
                "cooling_off_deadline": policy.cooling_off_deadline,
                "cancellation_refund_amount": refund,
                "simulated": True,
            }

        # Cancel
        now_str = self._now_str()
        policy.status = "CANCELLED"
        policy.cancelled_at = now_str
        policy.cancellation_refund_amount = refund

        return {
            "policy_number": policy_number,
            "status": "CANCELLED",
            "cancelled_at": now_str,
            "cancellation_refund_amount": refund,
            "reason": reason,
        }

    @tool
    def file_claim(
        self,
        policy_number: str,
        claim_type: str,
        incident_date: str,
        incident_description: str,
        amount_requested: float,
        currency: str = "USD",
        documents: list = None,
    ) -> dict:
        """Submit a claim against an active policy.

        Args:
            policy_number: Policy to claim against.
            claim_type: Type of claim.
            incident_date: Date of incident (ISO date).
            incident_description: Description of incident.
            amount_requested: Amount being claimed.
            currency: Currency of amount.
            documents: List of document dicts [{document_type, file_name, description}].

        Returns:
            Created Claim object.
        """
        if documents is None:
            documents = []

        # Validate policy
        policy = self.config.policies.get(policy_number)
        if not policy:
            return {"error": "POLICY_NOT_FOUND", "message": f"Policy '{policy_number}' not found"}
        if policy.status != "ACTIVE":
            return {"error": "POLICY_NOT_ACTIVE", "message": f"Policy status is '{policy.status}', must be ACTIVE"}

        # Currency check
        if currency != policy.currency:
            return {"error": "CURRENCY_MISMATCH", "message": f"Claim currency '{currency}' doesn't match policy currency '{policy.currency}'"}

        # Validate claim type
        if claim_type not in _CLAIM_TYPES:
            return {"error": "INVALID_CLAIM_TYPE", "message": f"Claim type '{claim_type}' not recognized"}

        # Validate coverage exists in plan
        benefit = self._get_benefit(policy.plan_code, claim_type)
        if not benefit:
            return {"error": "COVERAGE_NOT_INCLUDED", "message": f"Claim type '{claim_type}' is not covered by this policy's plan"}

        # Validate incident date is within coverage period
        inc_date = _parse_date(incident_date)
        eff_date = _parse_date(policy.effective_date)
        exp_date = _parse_date(policy.expiry_date)

        if claim_type == "TRIP_CANCELLATION":
            # Incident can be before departure (i.e., before effective_date) for trip cancellation
            # But must be on or after effective_date... Actually trip cancellation happens before trip starts
            # So we allow incident before departure but still during coverage period
            # For simplicity, allow incident before effective_date for trip cancellation
            if inc_date > exp_date:
                return {"error": "INCIDENT_OUTSIDE_COVERAGE", "message": "Incident date is after policy expiry"}
        else:
            if inc_date < eff_date or inc_date > exp_date:
                return {"error": "INCIDENT_OUTSIDE_COVERAGE", "message": f"Incident date {incident_date} is outside coverage period ({policy.effective_date} to {policy.expiry_date})"}

        # Check for duplicate claim (same policy, type, incident date)
        for existing in self.config.claims.values():
            if (existing.policy_number == policy_number
                    and existing.claim_type == claim_type
                    and existing.incident_date == incident_date):
                return {"error": "DUPLICATE_CLAIM", "message": "A claim for this incident and type already exists"}

        # Check filing deadline (90 days from incident)
        now_date = self._now_date()
        days_since_incident = (now_date - inc_date).days
        if days_since_incident > 90:
            # Immediate rejection
            claim_id = self._next_id("CLM")
            now_str = self._now_str()
            claim = Claim(
                id=claim_id,
                policy_number=policy_number,
                claim_type=claim_type,
                status="REJECTED",
                incident_date=incident_date,
                incident_description=incident_description,
                amount_requested=amount_requested,
                currency=currency,
                rejection_reason="FILING_DEADLINE_EXCEEDED",
                filed_at=now_str,
                resolved_at=now_str,
                created_at=now_str,
            )
            self.config.claims[claim_id] = claim
            return {
                "claim_id": claim_id,
                "policy_number": policy_number,
                "claim_type": claim_type,
                "status": "REJECTED",
                "rejection_reason": "FILING_DEADLINE_EXCEEDED",
                "message": "Claim must be filed within 90 days of the incident",
            }

        # Check amount against remaining limit
        remaining = self._get_remaining_limit(policy_number, claim_type, policy.plan_code)
        if amount_requested > remaining:
            return {"error": "AMOUNT_EXCEEDS_LIMIT", "message": f"Amount requested {amount_requested} exceeds remaining limit {remaining}"}

        # Check pre-existing condition (for medical claims)
        if claim_type in ("MEDICAL_EXPENSE", "MEDICAL_EVACUATION"):
            # Find primary traveler
            quote = self.config.quotes.get(policy.quote_id)
            if quote:
                for trav in quote.travelers:
                    if trav.is_primary:
                        pec_reason = self._check_pre_existing(trav.id, incident_description, policy.created_at, policy.plan_code)
                        if pec_reason:
                            claim_id = self._next_id("CLM")
                            now_str = self._now_str()
                            claim = Claim(
                                id=claim_id,
                                policy_number=policy_number,
                                claim_type=claim_type,
                                status="REJECTED",
                                incident_date=incident_date,
                                incident_description=incident_description,
                                amount_requested=amount_requested,
                                currency=currency,
                                rejection_reason=pec_reason,
                                filed_at=now_str,
                                resolved_at=now_str,
                                created_at=now_str,
                            )
                            self.config.claims[claim_id] = claim
                            return {
                                "claim_id": claim_id,
                                "policy_number": policy_number,
                                "claim_type": claim_type,
                                "status": "REJECTED",
                                "rejection_reason": pec_reason,
                                "message": "Pre-existing condition exclusion applies",
                            }

        # Check trip cancellation reason
        if claim_type == "TRIP_CANCELLATION" and self._is_change_of_mind(incident_description):
            claim_id = self._next_id("CLM")
            now_str = self._now_str()
            claim = Claim(
                id=claim_id,
                policy_number=policy_number,
                claim_type=claim_type,
                status="REJECTED",
                incident_date=incident_date,
                incident_description=incident_description,
                amount_requested=amount_requested,
                currency=currency,
                rejection_reason="NOT_COVERED_REASON",
                filed_at=now_str,
                resolved_at=now_str,
                created_at=now_str,
            )
            self.config.claims[claim_id] = claim
            return {
                "claim_id": claim_id,
                "policy_number": policy_number,
                "claim_type": claim_type,
                "status": "REJECTED",
                "rejection_reason": "NOT_COVERED_REASON",
                "message": "Trip cancellation reason not covered",
            }

        # Check Medical Evacuation prior authorization
        if claim_type == "MEDICAL_EVACUATION":
            has_auth = self._has_prior_authorization(incident_description)
            is_emergency = self._is_life_threatening(incident_description)
            if not has_auth and not is_emergency:
                # Reduce approved amount by 50% - note this for adjudication
                # For now, record in adjuster_notes and accept with reduced amount
                pass  # Handled at adjudication time

        # Check trip delay waiting period
        if claim_type == "TRIP_DELAY" and benefit.deductible_type == "WAITING_PERIOD" and benefit.waiting_hours > 0:
            delay_hours = self._extract_delay_hours(incident_description)
            if delay_hours is not None and delay_hours < benefit.waiting_hours:
                # Reject - waiting period not met
                claim_id = self._next_id("CLM")
                now_str = self._now_str()
                claim = Claim(
                    id=claim_id,
                    policy_number=policy_number,
                    claim_type=claim_type,
                    status="REJECTED",
                    incident_date=incident_date,
                    incident_description=incident_description,
                    amount_requested=amount_requested,
                    currency=currency,
                    rejection_reason="WAITING_PERIOD_NOT_MET",
                    filed_at=now_str,
                    resolved_at=now_str,
                    created_at=now_str,
                )
                self.config.claims[claim_id] = claim
                return {
                    "claim_id": claim_id,
                    "policy_number": policy_number,
                    "claim_type": claim_type,
                    "status": "REJECTED",
                    "rejection_reason": "WAITING_PERIOD_NOT_MET",
                    "message": f"Delay of {delay_hours}h does not meet the {benefit.waiting_hours}h waiting period",
                }

        # Apply deductible
        deductible_applied = 0.0
        if benefit.deductible_type == "PER_CLAIM" and benefit.deductible_amount > 0:
            deductible_applied = benefit.deductible_amount

        # For MEDICAL_EVACUATION with no prior authorization and not an emergency, reduce by 50%
        evac_reduction_note = None
        if claim_type == "MEDICAL_EVACUATION":
            has_auth = self._has_prior_authorization(incident_description)
            is_emergency = self._is_life_threatening(incident_description)
            if not has_auth and not is_emergency:
                evac_reduction_note = "50% reduction applied: no prior authorization obtained and not a life-threatening emergency"
            elif has_auth:
                evac_reduction_note = "Prior authorization obtained"
            elif is_emergency:
                evac_reduction_note = "Life-threatening emergency - prior authorization not required"

        # Create claim
        claim_id = self._next_id("CLM")
        now_str = self._now_str()

        # Validate documents
        validated_docs = []
        for doc in documents:
            if not isinstance(doc, dict):
                continue
            file_name = doc.get("file_name", "")
            # Check extension
            ext = "." + file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
            if ext not in _VALID_EXTENSIONS:
                return {"error": "INVALID_DOCUMENT_TYPE", "message": f"File '{file_name}' has invalid extension. Valid: {_VALID_EXTENSIONS}"}
            doc_type = doc.get("document_type", "OTHER")
            if doc_type not in ("MEDICAL_REPORT", "POLICE_REPORT", "RECEIPT", "AIRLINE_DELAY_CERTIFICATE", "ITINERARY", "PROOF_OF_PAYMENT", "CANCELLATION_NOTICE", "OTHER"):
                return {"error": "INVALID_DOCUMENT_TYPE", "message": f"Document type '{doc_type}' not recognized"}
            validated_docs.append(doc)

        claim = Claim(
            id=claim_id,
            policy_number=policy_number,
            claim_type=claim_type,
            status="SUBMITTED" if not validated_docs else "SUBMITTED",
            incident_date=incident_date,
            incident_description=incident_description,
            amount_requested=amount_requested,
            currency=currency,
            deductible_applied=deductible_applied,
            adjuster_notes=evac_reduction_note,
            filed_at=now_str,
            created_at=now_str,
        )
        self.config.claims[claim_id] = claim

        # Create claim documents
        claim_docs = []
        for doc in validated_docs:
            doc_id = self._next_id("DOC")
            cd = ClaimDocument(
                id=doc_id,
                claim_id=claim_id,
                document_type=doc.get("document_type", "OTHER"),
                file_name=doc.get("file_name", "document"),
                description=doc.get("description"),
                uploaded_at=now_str,
            )
            if claim_id not in self.config.claim_documents:
                self.config.claim_documents[claim_id] = []
            self.config.claim_documents[claim_id].append(cd)
            claim_docs.append(cd.model_dump())

        # Check if all required docs are present -> auto-advance to UNDER_REVIEW
        if self._check_all_required_docs_present(claim_id, claim_type):
            claim.status = "UNDER_REVIEW"

        return {
            "claim_id": claim_id,
            "policy_number": policy_number,
            "claim_type": claim_type,
            "status": claim.status,
            "incident_date": incident_date,
            "incident_description": incident_description,
            "amount_requested": amount_requested,
            "currency": currency,
            "deductible_applied": deductible_applied,
            "filed_at": now_str,
            "documents": claim_docs,
        }

    @tool
    def get_claim(self, claim_id: str) -> dict:
        """Retrieve full details and status of a claim.

        Args:
            claim_id: Claim ID to look up.

        Returns:
            Claim object with associated documents.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": "CLAIM_NOT_FOUND", "message": f"Claim '{claim_id}' not found"}

        docs = self.config.claim_documents.get(claim_id, [])
        return {
            "claim": claim.model_dump(),
            "documents": [d.model_dump() for d in docs],
        }

    @tool
    def list_claims(
        self,
        policy_number: str = None,
        status: str = None,
        claim_type: str = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """List claims with optional filtering.

        Args:
            policy_number: Filter by policy.
            status: Filter by claim status.
            claim_type: Filter by claim type.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated list of claim summaries.
        """
        per_page = min(max(1, per_page), 100)
        page = max(1, page)

        filtered = []
        for claim in self.config.claims.values():
            if policy_number and claim.policy_number != policy_number:
                continue
            if status and claim.status != status:
                continue
            if claim_type and claim.claim_type != claim_type:
                continue
            filtered.append(claim)

        filtered.sort(key=lambda c: c.created_at, reverse=True)
        total = len(filtered)
        start = (page - 1) * per_page
        end = start + per_page
        page_items = filtered[start:end]

        return {
            "claims": [c.model_dump() for c in page_items],
            "page": page,
            "per_page": per_page,
            "total": total,
            "total_pages": max(1, (total + per_page - 1) // per_page) if total > 0 else 1,
        }

    @tool
    def add_claim_document(
        self,
        claim_id: str,
        document_type: str,
        file_name: str,
        description: str = None,
    ) -> dict:
        """Upload a supporting document to an existing claim.

        Args:
            claim_id: Claim to attach document to.
            document_type: Type of document.
            file_name: Filename (must have valid extension).
            description: Description of document.

        Returns:
            ClaimDocument object.
        """
        claim = self.config.claims.get(claim_id)
        if not claim:
            return {"error": "CLAIM_NOT_FOUND", "message": f"Claim '{claim_id}' not found"}

        # Check claim status allows document addition
        if claim.status in ("APPROVED", "PARTIALLY_APPROVED", "REJECTED", "PAID"):
            return {"error": "CLAIM_CLOSED", "message": f"Claim is in '{claim.status}' status, cannot add documents"}

        # Validate file extension
        ext = "." + file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
        if ext not in _VALID_EXTENSIONS:
            return {"error": "INVALID_DOCUMENT_TYPE", "message": f"Extension '{ext}' not valid. Must be one of {_VALID_EXTENSIONS}"}

        # Validate document type
        valid_doc_types = {"MEDICAL_REPORT", "POLICE_REPORT", "RECEIPT", "AIRLINE_DELAY_CERTIFICATE", "ITINERARY", "PROOF_OF_PAYMENT", "CANCELLATION_NOTICE", "OTHER"}
        if document_type not in valid_doc_types:
            return {"error": "INVALID_DOCUMENT_TYPE", "message": f"Document type '{document_type}' not recognized"}

        # Check duplicate
        existing_docs = self.config.claim_documents.get(claim_id, [])
        for d in existing_docs:
            if d.file_name == file_name:
                return {"error": "DUPLICATE_DOCUMENT", "message": f"File '{file_name}' already attached to this claim"}

        now_str = self._now_str()
        doc_id = self._next_id("DOC")
        doc = ClaimDocument(
            id=doc_id,
            claim_id=claim_id,
            document_type=document_type,
            file_name=file_name,
            description=description,
            uploaded_at=now_str,
        )

        if claim_id not in self.config.claim_documents:
            self.config.claim_documents[claim_id] = []
        self.config.claim_documents[claim_id].append(doc)

        # Auto-advance from ADDITIONAL_INFO_REQUIRED to UNDER_REVIEW if all required docs present
        if claim.status == "ADDITIONAL_INFO_REQUIRED":
            if self._check_all_required_docs_present(claim_id, claim.claim_type):
                claim.status = "UNDER_REVIEW"

        return {
            "document_id": doc_id,
            "claim_id": claim_id,
            "document_type": document_type,
            "file_name": file_name,
            "description": description,
            "uploaded_at": now_str,
        }

    @tool
    def get_coverage_details(self, plan_code: str) -> dict:
        """Get detailed coverage information for a specific plan.

        Args:
            plan_code: Plan to inspect.

        Returns:
            Full list of CoverageBenefit objects for the plan.
        """
        plan = self._get_plan(plan_code)
        if not plan:
            return {"error": "PLAN_NOT_FOUND", "message": f"Plan '{plan_code}' not found"}

        benefits = self.config.coverage_benefits.get(plan_code, [])
        return {
            "plan_code": plan_code,
            "plan_name": plan.name,
            "provider_code": plan.provider_code,
            "benefits": [b.model_dump() for b in benefits],
        }


TOOL_CLASS = TravelGuard

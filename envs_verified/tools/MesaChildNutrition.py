"""MesaChildNutrition — CACFP nutrition sponsor claims console (Juniper County, CO).

The sponsor's claims specialist imports Maple Grove Early Learning's versioned monthly
meal-count claims, adjudicates them against the sponsor's own program-month, site
agreement and rate catalogs, and exports versioned PAID / DENIED / VOID reimbursement
confirmations. At opening only reference catalogs exist.
"""

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Fixed shared reference values
# --------------------------------------------------------------------------------------
PROGRAM_YEAR_ID = "JCC-2026-27"
FOOD_PROGRAM_ID = "CACFP-CO-2026"
COUNTY_CODE = "JUNIPER-CO"
SERVED_PROVIDER_SITE_ID = "MGEL-0142"
MEAL_TYPE_CODES = ("BREAKFAST", "LUNCH", "SNACK", "SUPPER")

_CENT = Decimal("0.01")
_MONEY_PATTERN = r"^\d+\.\d{2}$"
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
_INSTANT_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(\.\d{1,6})?(?:Z|[+-]00:00)$"
)


# --------------------------------------------------------------------------------------
# Small deterministic helpers
# --------------------------------------------------------------------------------------
def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _claim_key(nutrition_claim_id: str, claim_version: int) -> str:
    return "{}:v{}".format(nutrition_claim_id, claim_version)


def _conf_key(reimbursement_id: str, reimbursement_version: int) -> str:
    return "{}:v{}".format(reimbursement_id, reimbursement_version)


def _money(value) -> Decimal:
    return Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP)


def _money_str(value) -> str:
    return format(_money(value), "f")


def _money_out(value) -> float:
    return float(_money(value))


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _parse_date(text) -> Optional[date]:
    if not isinstance(text, str):
        return None
    match = _DATE_RE.match(text)
    if match is None:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _parse_program_month(text) -> Optional[Tuple[int, int]]:
    if not isinstance(text, str):
        return None
    match = _MONTH_RE.match(text)
    if match is None:
        return None
    year = int(match.group(1))
    month = int(match.group(2))
    if month < 1 or month > 12:
        return None
    return year, month


def _parse_instant(text) -> Optional[datetime]:
    if not isinstance(text, str):
        return None
    match = _INSTANT_RE.match(text)
    if match is None:
        return None
    try:
        parsed = datetime(
            int(match.group(1)),
            int(match.group(2)),
            int(match.group(3)),
            int(match.group(4)),
            int(match.group(5)),
            int(match.group(6)),
            tzinfo=timezone.utc,
        )
    except ValueError:
        return None
    if match.group(7):
        digits = (match.group(7).lstrip(".") + "000000")[:6]
        parsed = parsed.replace(microsecond=int(digits))
    return parsed


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _denver_date_of(instant: datetime) -> date:
    """America/Denver calendar date for a UTC instant (US DST rule, no tzdata needed)."""
    utc = instant.astimezone(timezone.utc).replace(tzinfo=None)
    year = utc.year
    dst_start = datetime(year, 3, _nth_sunday(year, 3, 2).day, 9, 0)    # 02:00 MST
    dst_end = datetime(year, 11, _nth_sunday(year, 11, 1).day, 8, 0)    # 02:00 MDT
    offset = -6 if dst_start <= utc < dst_end else -7
    return (utc + timedelta(hours=offset)).date()


def _month_last_day(year: int, month: int) -> date:
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def _lookup_rate(
    program_months: Dict[str, dict],
    meal_rates: Dict[str, dict],
    program_month: str,
    meal_type: str,
) -> Optional[str]:
    """Return the single rate value covering the whole program month, else None."""
    month = program_months.get(program_month)
    if month is None:
        return None
    rows = [
        row
        for _, row in sorted(meal_rates.items())
        if row.get("food_program_id") == FOOD_PROGRAM_ID
        and row.get("meal_type") == meal_type
        and row.get("effective_from") <= month.get("month_start")
        and row.get("effective_to") >= month.get("month_end")
    ]
    if len(rows) != 1:
        return None
    return rows[0].get("rate_per_meal")


# --------------------------------------------------------------------------------------
# Reference-data seeds
# --------------------------------------------------------------------------------------
def _seed_program_years() -> Dict[str, "ProgramYear"]:
    return {
        PROGRAM_YEAR_ID: ProgramYear(
            program_year_id=PROGRAM_YEAR_ID,
            start_date="2026-07-01",
            end_date="2027-06-30",
        )
    }


def _seed_program_months() -> Dict[str, "ProgramMonth"]:
    rows: Dict[str, ProgramMonth] = {}
    year, month = 2026, 7
    for _ in range(12):
        start = date(year, month, 1)
        end = _month_last_day(year, month)
        key = "{:04d}-{:02d}".format(year, month)
        rows[key] = ProgramMonth(
            program_month=key,
            program_year_id=PROGRAM_YEAR_ID,
            month_start=start.isoformat(),
            month_end=end.isoformat(),
            claim_deadline=(end + timedelta(days=60)).isoformat(),
        )
        month += 1
        if month == 13:
            month = 1
            year += 1
    return rows


def _seed_meal_types() -> Dict[str, "MealType"]:
    return {
        "BREAKFAST": MealType(code="BREAKFAST", label="Breakfast"),
        "LUNCH": MealType(code="LUNCH", label="Lunch"),
        "SNACK": MealType(code="SNACK", label="Snack"),
        "SUPPER": MealType(code="SUPPER", label="Supper"),
    }


def _seed_meal_rates() -> Dict[str, "MealRate"]:
    values = {
        "BREAKFAST": "1.90",
        "LUNCH": "3.40",
        "SNACK": "0.90",
        "SUPPER": "3.40",
    }
    rows: Dict[str, MealRate] = {}
    for meal_type in MEAL_TYPE_CODES:
        rate_id = "{}-{}".format(FOOD_PROGRAM_ID, meal_type)
        rows[rate_id] = MealRate(
            rate_id=rate_id,
            food_program_id=FOOD_PROGRAM_ID,
            meal_type=meal_type,  # type: ignore[arg-type]
            effective_from="2026-07-01",
            effective_to="2027-06-30",
            rate_per_meal=values[meal_type],
        )
    return rows


def _seed_provider_sites() -> Dict[str, "ProviderSite"]:
    return {
        SERVED_PROVIDER_SITE_ID: ProviderSite(
            provider_site_id=SERVED_PROVIDER_SITE_ID,
            provider_name="Maple Grove Early Learning",
            county_code=COUNTY_CODE,
            site_type="CENTER",
        )
    }


def _seed_provider_agreements() -> Dict[str, "ProviderAgreement"]:
    return {
        "AGR-CACFP-2026-0142": ProviderAgreement(
            agreement_id="AGR-CACFP-2026-0142",
            provider_site_id=SERVED_PROVIDER_SITE_ID,
            food_program_id=FOOD_PROGRAM_ID,
            approved_meal_types=["BREAKFAST", "LUNCH", "SNACK"],
            effective_date="2026-07-01",
            expiration_date="2027-06-30",
            agreement_status="ACTIVE",
        )
    }


def _seed_counties() -> Dict[str, "County"]:
    return {
        COUNTY_CODE: County(county_code=COUNTY_CODE, name="Juniper County, Colorado")
    }


def _seed_food_programs() -> Dict[str, "FoodProgram"]:
    return {
        FOOD_PROGRAM_ID: FoodProgram(
            food_program_id=FOOD_PROGRAM_ID,
            name="Colorado CACFP Program Year 2026-27",
        )
    }


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------
class ProgramYear(BaseModel):
    program_year_id: str = Field(
        default=PROGRAM_YEAR_ID, description="Program-year code; seeded as JCC-2026-27."
    )
    start_date: str = Field(
        default="2026-07-01",
        pattern=_DATE_RE.pattern,
        description="First program-year date in America/Denver (YYYY-MM-DD).",
    )
    end_date: str = Field(
        default="2027-06-30",
        pattern=_DATE_RE.pattern,
        description="Last program-year date in America/Denver (YYYY-MM-DD).",
    )


class ProgramMonth(BaseModel):
    program_month: str = Field(
        default="2026-07",
        pattern=_MONTH_RE.pattern,
        description="Calendar month of the program year in YYYY-MM format.",
    )
    program_year_id: str = Field(
        default=PROGRAM_YEAR_ID, description="Owning program-year code."
    )
    month_start: str = Field(
        default="2026-07-01",
        pattern=_DATE_RE.pattern,
        description="First calendar date of the program month in America/Denver.",
    )
    month_end: str = Field(
        default="2026-07-31",
        pattern=_DATE_RE.pattern,
        description="Last calendar date of the program month in America/Denver.",
    )
    claim_deadline: str = Field(
        default="2026-09-29",
        pattern=_DATE_RE.pattern,
        description="60th calendar day after month_end; a claim submitted on this Denver date is timely.",
    )


class MealType(BaseModel):
    code: str = Field(
        default="BREAKFAST",
        description="Meal-type code; one of BREAKFAST, LUNCH, SNACK, SUPPER.",
    )
    label: str = Field(default="Breakfast", description="Human-readable meal-type label.")


class MealRate(BaseModel):
    rate_id: str = Field(default="", description="Local rate-row identifier.")
    food_program_id: str = Field(
        default=FOOD_PROGRAM_ID, description="Food-program code; seeded as CACFP-CO-2026."
    )
    meal_type: Literal["BREAKFAST", "LUNCH", "SNACK", "SUPPER"] = Field(
        default="BREAKFAST", description="Meal type this rate row prices."
    )
    effective_from: str = Field(
        default="2026-07-01",
        pattern=_DATE_RE.pattern,
        description="Inclusive first date the rate applies, America/Denver.",
    )
    effective_to: str = Field(
        default="2027-06-30",
        pattern=_DATE_RE.pattern,
        description="Inclusive last date the rate applies, America/Denver.",
    )
    rate_per_meal: str = Field(
        default="0.00",
        pattern=_MONEY_PATTERN,
        description="USD per meal with two decimals (sponsor-local reference value).",
    )


class ProviderSite(BaseModel):
    provider_site_id: str = Field(
        default=SERVED_PROVIDER_SITE_ID, description="Provider site code served by this sponsor."
    )
    provider_name: str = Field(
        default="Maple Grove Early Learning", description="Operating name of the provider site."
    )
    county_code: str = Field(default=COUNTY_CODE, description="County code of the site.")
    site_type: Literal["CENTER", "DAY_CARE_HOME"] = Field(
        default="CENTER", description="Site category."
    )


class ProviderAgreement(BaseModel):
    agreement_id: str = Field(default="", description="Agreement identifier.")
    provider_site_id: str = Field(
        default=SERVED_PROVIDER_SITE_ID, description="Site covered by the agreement."
    )
    food_program_id: str = Field(
        default=FOOD_PROGRAM_ID, description="Food-program code of the agreement."
    )
    approved_meal_types: List[Literal["BREAKFAST", "LUNCH", "SNACK", "SUPPER"]] = Field(
        default_factory=list,
        description="Meal types the site is approved to serve and claim under this agreement.",
    )
    effective_date: str = Field(
        default="2026-07-01",
        pattern=_DATE_RE.pattern,
        description="Inclusive first date of agreement coverage.",
    )
    expiration_date: str = Field(
        default="2027-06-30",
        pattern=_DATE_RE.pattern,
        description="Inclusive last date of agreement coverage.",
    )
    agreement_status: Literal["ACTIVE", "SUSPENDED", "TERMINATED"] = Field(
        default="ACTIVE", description="Only an ACTIVE agreement authorizes claims."
    )


class County(BaseModel):
    county_code: str = Field(default=COUNTY_CODE, description="County code; JUNIPER-CO.")
    name: str = Field(
        default="Juniper County, Colorado", description="County display name."
    )


class FoodProgram(BaseModel):
    food_program_id: str = Field(
        default=FOOD_PROGRAM_ID, description="Food-program code; CACFP-CO-2026."
    )
    name: str = Field(
        default="Colorado CACFP Program Year 2026-27",
        description="Food-program display name.",
    )


class ReceivedMealCountClaimVersion(BaseModel):
    claim_key: str = Field(
        default="",
        description="Local storage key, exactly '<nutrition_claim_id>:v<claim_version>'.",
    )
    nutrition_claim_id: str = Field(
        default="", description="Center's business claim identifier from the wire."
    )
    claim_version: int = Field(
        default=1, ge=1, description="Center's integer claim version from the wire."
    )
    claim_type: Literal["ORIGINAL", "ADJUSTMENT"] = Field(
        default="ORIGINAL", description="ORIGINAL or ADJUSTMENT from the wire."
    )
    prior_claim_id: Optional[str] = Field(
        default=None,
        description="Null for ORIGINAL; the earlier paid claim ID for ADJUSTMENT.",
    )
    provider_site_id: str = Field(default="", description="Provider site from the wire.")
    program_month: str = Field(
        default="2026-07",
        pattern=_MONTH_RE.pattern,
        description="Claim month in YYYY-MM format from the wire.",
    )
    meal_type: Literal["BREAKFAST", "LUNCH", "SNACK", "SUPPER"] = Field(
        default="LUNCH", description="Meal type claimed on the wire."
    )
    enrolled_children: int = Field(
        default=0, ge=0, description="Monthly enrolled-child count; context only."
    )
    meals_served: int = Field(
        default=0, ge=0, description="Monthly meals served; reimbursable meals for PAID."
    )
    claim_status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="Claim status from the wire."
    )
    submitted_at: str = Field(
        default="",
        description="ISO 8601 UTC submission instant from the wire (America/Denver date is used for lateness).",
    )
    received_at: str = Field(
        default="",
        description="ISO 8601 UTC import instant set from the sponsor's current_time.",
    )
    is_current: bool = Field(
        default=False,
        description="Derived: true only for the highest received claim_version of this nutrition_claim_id.",
    )


class ClaimReviewDecision(BaseModel):
    decision_id: str = Field(default="", description="Local decision identifier.")
    nutrition_claim_id: str = Field(
        default="", description="Claim identifier adjudicated."
    )
    claim_version: int = Field(
        default=1, ge=1, description="Exact claim version adjudicated."
    )
    outcome: Literal["PAID", "DENIED"] = Field(
        default="DENIED", description="Review outcome; VOIDED belongs to a confirmation, not a review."
    )
    reimbursable_meals: int = Field(
        default=0, ge=0, description="Meals served for PAID, 0 for DENIED."
    )
    rate_per_meal: str = Field(
        default="0.00",
        pattern=_MONEY_PATTERN,
        description="USD per meal applied; 0.00 when no single rate covers the month.",
    )
    approved_amount: str = Field(
        default="0.00",
        pattern=_MONEY_PATTERN,
        description="Reimbursable meals times rate for PAID, otherwise 0.00.",
    )
    reason_code: Optional[Literal["NOT_ELIGIBLE", "RATE_MISMATCH", "DUPLICATE"]] = Field(
        default=None, description="Null for PAID; a denial reason otherwise."
    )
    decided_at: str = Field(
        default="", description="ISO 8601 UTC decision instant from the sponsor's current_time."
    )
    status: Literal["ACTIVE", "SUPERSEDED", "RETIRED"] = Field(
        default="ACTIVE", description="Local decision status."
    )


class ReimbursementDraft(BaseModel):
    draft_id: str = Field(default="", description="Local draft identifier.")
    target_reimbursement_id: Optional[str] = Field(
        default=None,
        description="Null for a new confirmation; otherwise the reimbursement_id being revised.",
    )
    base_version: Optional[int] = Field(
        default=None,
        description="Null for a new confirmation; otherwise the current highest version at preparation.",
    )
    decision_id: Optional[str] = Field(
        default=None, description="Authorizing decision; null for a VOID."
    )
    nutrition_claim_id: str = Field(
        default="", description="Claim identifier named by the pending confirmation."
    )
    claim_version: int = Field(
        default=1, ge=1, description="Exact claim version named by the pending confirmation."
    )
    decision: Literal["PAID", "DENIED", "VOID"] = Field(
        default="PAID", description="Decision of the pending confirmation."
    )
    reimbursed_amount: str = Field(
        default="0.00",
        pattern=_MONEY_PATTERN,
        description="USD with two decimals; approved amount for PAID, 0.00 for DENIED or VOID.",
    )
    reason_code: Optional[
        Literal["NOT_ELIGIBLE", "RATE_MISMATCH", "DUPLICATE", "VOIDED"]
    ] = Field(default=None, description="Null for PAID, the denial reason, or VOIDED.")
    paid_date: str = Field(
        default="2026-07-20",
        pattern=_DATE_RE.pattern,
        description="America/Denver calendar date of payment or void.",
    )
    prepared_at: str = Field(default="", description="ISO 8601 UTC instant first prepared.")
    updated_at: str = Field(default="", description="ISO 8601 UTC instant of the latest edit.")


class ReimbursementConfirmationVersion(BaseModel):
    confirmation_key: str = Field(
        default="",
        description="Local storage key, exactly '<reimbursement_id>:v<reimbursement_version>'.",
    )
    reimbursement_id: str = Field(default="", description="Sponsor's business identifier.")
    reimbursement_version: int = Field(
        default=1, ge=1, description="Integer version; highest version of an ID is current."
    )
    nutrition_claim_id: str = Field(
        default="", description="Claim identifier named by this confirmation."
    )
    claim_version: int = Field(
        default=1, ge=1, description="Exact claim version named by this confirmation."
    )
    provider_site_id: str = Field(
        default="", description="Provider site copied from the named received claim version."
    )
    decision: Literal["PAID", "DENIED", "VOID"] = Field(
        default="PAID", description="PAID, DENIED or VOID."
    )
    reimbursed_amount: str = Field(
        default="0.00",
        pattern=_MONEY_PATTERN,
        description="Approved amount for PAID, otherwise 0.00.",
    )
    reason_code: Optional[
        Literal["NOT_ELIGIBLE", "RATE_MISMATCH", "DUPLICATE", "VOIDED"]
    ] = Field(default=None, description="Null for PAID; denial reason; VOIDED for a VOID.")
    paid_date: str = Field(
        default="2026-07-20",
        pattern=_DATE_RE.pattern,
        description="America/Denver calendar date of payment or void.",
    )
    confirmation_at: str = Field(
        default="", description="ISO 8601 UTC export instant from the sponsor's current_time."
    )
    is_current: bool = Field(
        default=False,
        description="Derived: true only for the highest reimbursement_version of this reimbursement_id.",
    )


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Sponsor's current instant, ISO 8601 UTC; the only clock in state.",
    )
    program_years: Dict[str, ProgramYear] = Field(
        default_factory=_seed_program_years,
        description="Program-year catalog keyed by program_year_id.",
    )
    program_months: Dict[str, ProgramMonth] = Field(
        default_factory=_seed_program_months,
        description="Twelve program-month rows keyed by YYYY-MM.",
    )
    meal_types: Dict[str, MealType] = Field(
        default_factory=_seed_meal_types,
        description="Closed meal-type catalog keyed by code.",
    )
    meal_rates: Dict[str, MealRate] = Field(
        default_factory=_seed_meal_rates,
        description="Per-meal rate rows keyed by rate_id.",
    )
    provider_sites: Dict[str, ProviderSite] = Field(
        default_factory=_seed_provider_sites,
        description="Provider-site catalog keyed by provider_site_id.",
    )
    provider_agreements: Dict[str, ProviderAgreement] = Field(
        default_factory=_seed_provider_agreements,
        description="Site agreements keyed by agreement_id.",
    )
    counties: Dict[str, County] = Field(
        default_factory=_seed_counties, description="County catalog keyed by county_code."
    )
    food_programs: Dict[str, FoodProgram] = Field(
        default_factory=_seed_food_programs,
        description="Food-program catalog keyed by food_program_id.",
    )
    received_claims: Dict[str, ReceivedMealCountClaimVersion] = Field(
        default_factory=dict,
        description="Received meal-count claim versions keyed by claim_key.",
    )
    claim_review_decisions: Dict[str, ClaimReviewDecision] = Field(
        default_factory=dict, description="Adjudication decisions keyed by decision_id."
    )
    reimbursement_drafts: Dict[str, ReimbursementDraft] = Field(
        default_factory=dict, description="Unsent confirmation drafts keyed by draft_id."
    )
    reimbursement_confirmations: Dict[str, ReimbursementConfirmationVersion] = Field(
        default_factory=dict,
        description="Exported confirmation versions keyed by confirmation_key.",
    )
    decision_seq: int = Field(
        default=0, ge=0, description="Last decision_id sequence number issued."
    )
    draft_seq: int = Field(
        default=0, ge=0, description="Last draft_id sequence number issued."
    )


DATABASE_SCHEMA = [
    ProgramYear,
    ProgramMonth,
    MealType,
    MealRate,
    ProviderSite,
    ProviderAgreement,
    County,
    FoodProgram,
    ReceivedMealCountClaimVersion,
    ClaimReviewDecision,
    ReimbursementDraft,
    ReimbursementConfirmationVersion,
    MainModel,
]


# --------------------------------------------------------------------------------------
# Authoring policy / validation
# --------------------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/program_years",
        "/program_months",
        "/meal_types",
        "/meal_rates",
        "/provider_sites",
        "/provider_agreements",
        "/counties",
        "/food_programs",
        "/received_claims",
        "/claim_review_decisions",
        "/reimbursement_confirmations",
        "/reimbursement_drafts",
    ],
    "advance": ["/received_claims", "/reimbursement_confirmations"],
    "protected": [
        "/received_claims/*/is_current",
        "/reimbursement_confirmations/*/is_current",
    ],
    "collections": {
        "/received_claims": {"key": "claim_key"},
        "/claim_review_decisions": {
            "key": "decision_id",
            "counter": "/decision_seq",
            "counter_prefix": "DEC-2026-",
        },
        "/reimbursement_confirmations": {"key": "confirmation_key"},
        "/reimbursement_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-2026-",
        },
    },
}

_CLAIM_WIRE_FIELDS = (
    "nutrition_claim_id",
    "claim_version",
    "claim_type",
    "prior_claim_id",
    "provider_site_id",
    "program_month",
    "meal_type",
    "enrolled_children",
    "meals_served",
    "claim_status",
    "submitted_at",
)

_CONFIRMATION_WIRE_FIELDS = (
    "reimbursement_id",
    "reimbursement_version",
    "nutrition_claim_id",
    "claim_version",
    "provider_site_id",
    "decision",
    "reimbursed_amount",
    "reason_code",
    "paid_date",
    "confirmation_at",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check links and derived totals Seed/Advance could break. Never mutates."""
    claims = after.get("received_claims") or {}
    confirmations = after.get("reimbursement_confirmations") or {}
    decisions = after.get("claim_review_decisions") or {}
    drafts = after.get("reimbursement_drafts") or {}
    before_claims = before.get("received_claims") or {}
    before_confirmations = before.get("reimbursement_confirmations") or {}
    program_months = after.get("program_months") or {}
    meal_rates = after.get("meal_rates") or {}

    for key, row in claims.items():
        expected = _claim_key(row.get("nutrition_claim_id"), row.get("claim_version"))
        if key != expected:
            raise ValueError(
                "/received_claims/{}: claim_key must equal '{}' for nutrition_claim_id {} "
                "claim_version {}.".format(
                    key,
                    expected,
                    row.get("nutrition_claim_id"),
                    row.get("claim_version"),
                )
            )
        previous = before_claims.get(key)
        if previous is not None:
            for field in _CLAIM_WIRE_FIELDS:
                if previous.get(field) != row.get(field):
                    raise ValueError(
                        "/received_claims/{}/{}: a received claim version is immutable; "
                        "keep '{}' and send a higher claim_version instead.".format(
                            key, field, previous.get(field)
                        )
                    )

    for key in before_claims:
        if key not in claims:
            raise ValueError(
                "/received_claims/{}: received claim versions are retained; re-add the row "
                "with its original values.".format(key)
            )

    for key, row in confirmations.items():
        expected = _conf_key(
            row.get("reimbursement_id"), row.get("reimbursement_version")
        )
        if key != expected:
            raise ValueError(
                "/reimbursement_confirmations/{}: confirmation_key must equal '{}'.".format(
                    key, expected
                )
            )
        claim = claims.get(
            _claim_key(row.get("nutrition_claim_id"), row.get("claim_version"))
        )
        if claim is None:
            raise ValueError(
                "/reimbursement_confirmations/{}: nutrition_claim_id {} claim_version {} "
                "is not held; import that claim version first.".format(
                    key, row.get("nutrition_claim_id"), row.get("claim_version")
                )
            )
        if row.get("provider_site_id") != claim.get("provider_site_id"):
            raise ValueError(
                "/reimbursement_confirmations/{}/provider_site_id: must equal the named "
                "claim's provider_site_id '{}'.".format(
                    key, claim.get("provider_site_id")
                )
            )
        amount = _money(row.get("reimbursed_amount"))
        if row.get("decision") in ("DENIED", "VOID"):
            if amount != _money("0.00"):
                raise ValueError(
                    "/reimbursement_confirmations/{}/reimbursed_amount: a {} confirmation "
                    "must carry 0.00.".format(key, row.get("decision"))
                )
        else:
            rate = _lookup_rate(
                program_months,
                meal_rates,
                claim.get("program_month"),
                claim.get("meal_type"),
            )
            if rate is not None:
                expected_amount = _money(Decimal(claim.get("meals_served") or 0) * Decimal(rate))
                if amount != expected_amount:
                    raise ValueError(
                        "/reimbursement_confirmations/{}/reimbursed_amount: PAID must equal "
                        "meals_served {} x rate {} = {}.".format(
                            key, claim.get("meals_served"), rate, _money_str(expected_amount)
                        )
                    )

    for key in before_confirmations:
        if key not in confirmations:
            raise ValueError(
                "/reimbursement_confirmations/{}: exported confirmation versions are "
                "retained; add a higher reimbursement_version instead of removing one.".format(
                    key
                )
            )

    for key, row in decisions.items():
        if (
            claims.get(_claim_key(row.get("nutrition_claim_id"), row.get("claim_version")))
            is None
        ):
            raise ValueError(
                "/claim_review_decisions/{}/claim_version: decision names nutrition_claim_id "
                "{} claim_version {}, which is not held.".format(
                    key, row.get("nutrition_claim_id"), row.get("claim_version")
                )
            )

    for key, row in drafts.items():
        target = row.get("target_reimbursement_id")
        if target is not None and not any(
            conf.get("reimbursement_id") == target for conf in confirmations.values()
        ):
            raise ValueError(
                "/reimbursement_drafts/{}/target_reimbursement_id: '{}' has no exported "
                "confirmation to revise.".format(key, target)
            )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class MesaChildNutrition:
    """CACFP nutrition sponsor claims console for Juniper County, Colorado."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- lookups
    def _find_claim(
        self, nutrition_claim_id: str, claim_version: int
    ) -> Optional[ReceivedMealCountClaimVersion]:
        return self.config.received_claims.get(
            _claim_key(nutrition_claim_id, claim_version)
        )

    def _current_claim_version(self, nutrition_claim_id: str) -> Optional[int]:
        versions = [
            row.claim_version
            for row in self.config.received_claims.values()
            if row.nutrition_claim_id == nutrition_claim_id
        ]
        return max(versions) if versions else None

    def _is_current_claim(self, claim: ReceivedMealCountClaimVersion) -> bool:
        return (
            self._current_claim_version(claim.nutrition_claim_id) == claim.claim_version
        )

    def _is_current_confirmation(
        self, conf: ReimbursementConfirmationVersion
    ) -> bool:
        best = 0
        for row in self.config.reimbursement_confirmations.values():
            if row.reimbursement_id == conf.reimbursement_id:
                best = max(best, row.reimbursement_version)
        return conf.reimbursement_version == best

    def _current_confirmations(self) -> List[ReimbursementConfirmationVersion]:
        best: Dict[str, ReimbursementConfirmationVersion] = {}
        for row in self.config.reimbursement_confirmations.values():
            current = best.get(row.reimbursement_id)
            if current is None or row.reimbursement_version > current.reimbursement_version:
                best[row.reimbursement_id] = row
        return [best[key] for key in sorted(best)]

    def _confirmation_versions(
        self, reimbursement_id: str
    ) -> List[ReimbursementConfirmationVersion]:
        return sorted(
            (
                row
                for row in self.config.reimbursement_confirmations.values()
                if row.reimbursement_id == reimbursement_id
            ),
            key=lambda row: row.reimbursement_version,
        )

    def _current_paid_confirmation(
        self, nutrition_claim_id: Optional[str]
    ) -> Optional[ReimbursementConfirmationVersion]:
        if not nutrition_claim_id:
            return None
        for conf in self._current_confirmations():
            if conf.decision == "PAID" and conf.nutrition_claim_id == nutrition_claim_id:
                return conf
        return None

    def _unvoided_paid_for_claim_id(
        self, nutrition_claim_id: str, claim_version: int
    ) -> Optional[ReimbursementConfirmationVersion]:
        for conf in self._current_confirmations():
            if (
                conf.nutrition_claim_id == nutrition_claim_id
                and conf.decision == "PAID"
                and conf.claim_version != claim_version
            ):
                return conf
        return None

    def _active_decision(
        self, nutrition_claim_id: str, claim_version: int
    ) -> Optional[ClaimReviewDecision]:
        found = [
            row
            for row in self.config.claim_review_decisions.values()
            if row.nutrition_claim_id == nutrition_claim_id
            and row.claim_version == claim_version
            and row.status == "ACTIVE"
        ]
        if not found:
            return None
        found.sort(key=lambda row: row.decision_id)
        return found[-1]

    def _rate_row(self, program_month: str, meal_type: str) -> Optional[MealRate]:
        month = self.config.program_months.get(program_month)
        if month is None:
            return None
        rows = sorted(
            (
                row
                for row in self.config.meal_rates.values()
                if row.food_program_id == FOOD_PROGRAM_ID
                and row.meal_type == meal_type
                and row.effective_from <= month.month_start
                and row.effective_to >= month.month_end
            ),
            key=lambda row: row.rate_id,
        )
        if len(rows) != 1:
            return None
        return rows[0]

    def _current_denver_date(self) -> date:
        instant = _parse_instant(self.config.current_time)
        return _denver_date_of(instant)

    def _denver_date_of_text(self, text: str) -> Optional[date]:
        instant = _parse_instant(text)
        if instant is None:
            return None
        return _denver_date_of(instant)

    def _next_decision_id(self) -> str:
        taken = set(self.config.claim_review_decisions.keys())
        seq = self.config.decision_seq
        while True:
            seq += 1
            candidate = "DEC-2026-{:04d}".format(seq)
            if candidate not in taken:
                break
        self.config.decision_seq = seq
        return candidate

    def _next_draft_id(self) -> str:
        taken = set(self.config.reimbursement_drafts.keys())
        seq = self.config.draft_seq
        while True:
            seq += 1
            candidate = "DRF-2026-{:04d}".format(seq)
            if candidate not in taken:
                break
        self.config.draft_seq = seq
        return candidate

    def _next_reimbursement_id(self, program_month: str) -> str:
        prefix = "NUTREM-{}-".format(program_month)
        taken = {
            row.reimbursement_id
            for row in self.config.reimbursement_confirmations.values()
        }
        seq = 0
        for existing in taken:
            if existing.startswith(prefix) and existing[len(prefix):].isdigit():
                seq = max(seq, int(existing[len(prefix):]))
        while True:
            seq += 1
            candidate = "{}{:03d}".format(prefix, seq)
            if candidate not in taken:
                return candidate

    # ------------------------------------------------------------ adjudication
    def _adjudicate(self, claim: ReceivedMealCountClaimVersion) -> dict:
        month = self.config.program_months.get(claim.program_month)
        program_month_valid = month is not None

        agreement_rows = sorted(
            (
                row
                for row in self.config.provider_agreements.values()
                if row.provider_site_id == claim.provider_site_id
                and row.food_program_id == FOOD_PROGRAM_ID
            ),
            key=lambda row: row.agreement_id,
        )
        chosen: Optional[ProviderAgreement] = None
        covers_month = False
        for row in agreement_rows:
            if row.agreement_status != "ACTIVE":
                continue
            if (
                month is not None
                and row.effective_date <= month.month_start
                and row.expiration_date >= month.month_end
            ):
                chosen = row
                covers_month = True
                break
        if chosen is None and agreement_rows:
            chosen = agreement_rows[0]
        meal_type_approved = bool(
            chosen is not None and claim.meal_type in chosen.approved_meal_types
        )
        site_agreement = {
            "agreement_id": chosen.agreement_id if chosen is not None else None,
            "agreement_status": chosen.agreement_status if chosen is not None else None,
            "covers_program_month": covers_month,
            "approved_meal_types": (
                list(chosen.approved_meal_types) if chosen is not None else []
            ),
            "meal_type_approved": meal_type_approved,
        }
        site_eligible = covers_month and meal_type_approved

        submitted_instant = _parse_instant(claim.submitted_at)
        submitted_denver = (
            _denver_date_of(submitted_instant) if submitted_instant is not None else None
        )
        claim_deadline = month.claim_deadline if month is not None else None
        deadline_date = _parse_date(claim_deadline)
        timely = bool(
            deadline_date is not None
            and submitted_denver is not None
            and submitted_denver <= deadline_date
        )

        adjustment_basis = None
        prior_paid = False
        if claim.claim_type == "ADJUSTMENT":
            prior_confirmation = self._current_paid_confirmation(claim.prior_claim_id)
            prior_paid = prior_confirmation is not None
            adjustment_basis = {
                "prior_claim_id": claim.prior_claim_id,
                "prior_claim_paid": prior_paid,
                "prior_reimbursement_id": (
                    prior_confirmation.reimbursement_id
                    if prior_confirmation is not None
                    else None
                ),
            }

        rate_row = self._rate_row(claim.program_month, claim.meal_type)

        duplicate = {
            "duplicate_found": False,
            "conflicting_nutrition_claim_id": None,
            "conflicting_reimbursement_id": None,
        }
        for conf in self._current_confirmations():
            if conf.decision != "PAID":
                continue
            if conf.nutrition_claim_id == claim.nutrition_claim_id:
                continue
            named = self._find_claim(conf.nutrition_claim_id, conf.claim_version)
            if named is None:
                continue
            if (
                named.provider_site_id != claim.provider_site_id
                or named.program_month != claim.program_month
                or named.meal_type != claim.meal_type
            ):
                continue
            if (
                claim.claim_type == "ADJUSTMENT"
                and prior_paid
                and conf.nutrition_claim_id == claim.prior_claim_id
            ):
                continue
            duplicate = {
                "duplicate_found": True,
                "conflicting_nutrition_claim_id": conf.nutrition_claim_id,
                "conflicting_reimbursement_id": conf.reimbursement_id,
            }
            break

        reason: Optional[str] = None
        if not program_month_valid:
            reason = "NOT_ELIGIBLE"
        elif not site_eligible:
            reason = "NOT_ELIGIBLE"
        elif not timely:
            reason = "NOT_ELIGIBLE"
        elif claim.claim_type == "ADJUSTMENT" and not prior_paid:
            reason = "NOT_ELIGIBLE"
        elif rate_row is None:
            reason = "RATE_MISMATCH"
        elif duplicate["duplicate_found"]:
            reason = "DUPLICATE"

        outcome = "PAID" if reason is None else "DENIED"
        rate_value = rate_row.rate_per_meal if rate_row is not None else "0.00"
        if reason is None:
            reimbursable_meals = claim.meals_served
            approved_amount = _money(Decimal(reimbursable_meals) * Decimal(rate_value))
        else:
            reimbursable_meals = 0
            approved_amount = _money("0.00")

        adjudicable = self._is_current_claim(claim) and claim.claim_status == "SUBMITTED"
        return {
            "program_month_valid": program_month_valid,
            "claim_deadline": claim_deadline,
            "submitted_date_denver": (
                submitted_denver.isoformat() if submitted_denver is not None else None
            ),
            "timely": timely,
            "site_agreement": site_agreement,
            "adjustment_basis": adjustment_basis,
            "rate": (
                {
                    "rate_id": rate_row.rate_id,
                    "rate_per_meal": _money_out(rate_row.rate_per_meal),
                }
                if rate_row is not None
                else None
            ),
            "duplicate": duplicate,
            "rate_per_meal": rate_value,
            "reimbursable_meals": reimbursable_meals,
            "approved_amount": approved_amount,
            "outcome": outcome,
            "reason_code": reason,
            "adjudicable": adjudicable,
            "proposed_outcome": outcome if adjudicable else None,
            "proposed_reason_code": reason if adjudicable else None,
        }

    # ---------------------------------------------------------------- serializers
    @staticmethod
    def _claim_out(claim: ReceivedMealCountClaimVersion, is_current: bool) -> dict:
        return {
            "nutrition_claim_id": claim.nutrition_claim_id,
            "claim_version": claim.claim_version,
            "claim_type": claim.claim_type,
            "prior_claim_id": claim.prior_claim_id,
            "provider_site_id": claim.provider_site_id,
            "program_month": claim.program_month,
            "meal_type": claim.meal_type,
            "enrolled_children": claim.enrolled_children,
            "meals_served": claim.meals_served,
            "claim_status": claim.claim_status,
            "submitted_at": claim.submitted_at,
            "received_at": claim.received_at,
            "is_current": is_current,
        }

    @staticmethod
    def _decision_out(decision: ClaimReviewDecision) -> dict:
        return {
            "decision_id": decision.decision_id,
            "nutrition_claim_id": decision.nutrition_claim_id,
            "claim_version": decision.claim_version,
            "outcome": decision.outcome,
            "reimbursable_meals": decision.reimbursable_meals,
            "rate_per_meal": _money_out(decision.rate_per_meal),
            "approved_amount": _money_out(decision.approved_amount),
            "reason_code": decision.reason_code,
            "decided_at": decision.decided_at,
            "status": decision.status,
        }

    @staticmethod
    def _draft_out(draft: ReimbursementDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "target_reimbursement_id": draft.target_reimbursement_id,
            "base_version": draft.base_version,
            "decision_id": draft.decision_id,
            "nutrition_claim_id": draft.nutrition_claim_id,
            "claim_version": draft.claim_version,
            "decision": draft.decision,
            "reimbursed_amount": _money_out(draft.reimbursed_amount),
            "reason_code": draft.reason_code,
            "paid_date": draft.paid_date,
            "prepared_at": draft.prepared_at,
            "updated_at": draft.updated_at,
        }

    @staticmethod
    def _confirmation_out(
        conf: ReimbursementConfirmationVersion, is_current: bool
    ) -> dict:
        return {
            "reimbursement_id": conf.reimbursement_id,
            "reimbursement_version": conf.reimbursement_version,
            "nutrition_claim_id": conf.nutrition_claim_id,
            "claim_version": conf.claim_version,
            "provider_site_id": conf.provider_site_id,
            "decision": conf.decision,
            "reimbursed_amount": _money_out(conf.reimbursed_amount),
            "reason_code": conf.reason_code,
            "paid_date": conf.paid_date,
            "confirmation_at": conf.confirmation_at,
            "is_current": is_current,
        }

    # ---------------------------------------------------------------- tools
    @tool
    def import_meal_count_claim(
        self,
        nutrition_claim_id: str,
        claim_version: int,
        claim_type: Literal["ORIGINAL", "ADJUSTMENT"],
        prior_claim_id: Optional[str],
        provider_site_id: str,
        program_month: str,
        meal_type: Literal["BREAKFAST", "LUNCH", "SNACK", "SUPPER"],
        enrolled_children: int,
        meals_served: int,
        claim_status: Literal["SUBMITTED", "WITHDRAWN"],
        submitted_at: str,
    ) -> dict:
        """Receive one versioned monthly meal-count claim from MapleGroveEarlyLearning.

        Stores the meal_count_claim wire version immutably and makes it available for
        adjudication and readback; receipt does not adjudicate, so a late or ineligible
        claim is still accepted and later denied. Exact re-imports and conflicting
        values for a held claim_version are refused without any write.

        Args:
            nutrition_claim_id: Center's business claim identifier from the wire.
            claim_version: Integer claim version, 1 or higher.
            claim_type: ORIGINAL (prior_claim_id null) or ADJUSTMENT (prior_claim_id set).
            prior_claim_id: Null for ORIGINAL; for ADJUSTMENT the earlier paid claim ID.
            provider_site_id: Provider site from the wire; eligibility is judged later.
            program_month: Claim month in YYYY-MM format, month 01-12.
            meal_type: BREAKFAST, LUNCH, SNACK or SUPPER.
            enrolled_children: Non-negative monthly enrolled-child count (context only).
            meals_served: Non-negative monthly meals served.
            claim_status: SUBMITTED or WITHDRAWN.
            submitted_at: ISO 8601 UTC instant, not later than the sponsor's current time.

        Returns:
            The stored claim version with every wire field plus received_at and
            is_current, or an error object with a code such as DUPLICATE_IMPORT,
            VERSION_CONFLICT or VERSION_ORDER_CONFLICT.
        """
        if not isinstance(nutrition_claim_id, str) or not nutrition_claim_id.strip():
            return _err(
                "INVALID_ARGUMENT",
                "'nutrition_claim_id' must be a non-empty string.",
                "nutrition_claim_id",
            )
        if not _is_int(claim_version) or claim_version < 1:
            return _err(
                "INVALID_ARGUMENT",
                "'claim_version' must be an integer greater than or equal to 1.",
                "claim_version",
            )
        if claim_type not in ("ORIGINAL", "ADJUSTMENT"):
            return _err(
                "INVALID_ARGUMENT",
                "'claim_type' must be ORIGINAL or ADJUSTMENT.",
                "claim_type",
            )
        if claim_type == "ORIGINAL":
            if prior_claim_id is not None:
                return _err(
                    "INVALID_ARGUMENT",
                    "An ORIGINAL claim requires 'prior_claim_id' to be null.",
                    "prior_claim_id",
                )
        else:
            if not isinstance(prior_claim_id, str) or not prior_claim_id.strip():
                return _err(
                    "INVALID_ARGUMENT",
                    "An ADJUSTMENT claim requires a non-empty 'prior_claim_id' naming the "
                    "earlier paid claim.",
                    "prior_claim_id",
                )
        if not isinstance(provider_site_id, str) or not provider_site_id.strip():
            return _err(
                "INVALID_ARGUMENT",
                "'provider_site_id' must be a non-empty string.",
                "provider_site_id",
            )
        if _parse_program_month(program_month) is None:
            return _err(
                "INVALID_ARGUMENT",
                "'program_month' must be in YYYY-MM format with a month between 01 and 12.",
                "program_month",
            )
        if meal_type not in MEAL_TYPE_CODES:
            return _err(
                "INVALID_ARGUMENT",
                "'meal_type' must be BREAKFAST, LUNCH, SNACK or SUPPER.",
                "meal_type",
            )
        if not _is_int(enrolled_children) or enrolled_children < 0:
            return _err(
                "INVALID_ARGUMENT",
                "'enrolled_children' must be a non-negative integer.",
                "enrolled_children",
            )
        if not _is_int(meals_served) or meals_served < 0:
            return _err(
                "INVALID_ARGUMENT",
                "'meals_served' must be a non-negative integer.",
                "meals_served",
            )
        if claim_status not in ("SUBMITTED", "WITHDRAWN"):
            return _err(
                "INVALID_ARGUMENT",
                "'claim_status' must be SUBMITTED or WITHDRAWN.",
                "claim_status",
            )
        submitted_instant = _parse_instant(submitted_at)
        if submitted_instant is None:
            return _err(
                "INVALID_ARGUMENT",
                "'submitted_at' must be an ISO 8601 UTC timestamp such as "
                "2026-08-05T14:20:00Z.",
                "submitted_at",
            )
        now_instant = _parse_instant(self.config.current_time)
        if now_instant is not None and submitted_instant > now_instant:
            return _err(
                "INVALID_ARGUMENT",
                "'submitted_at' {} is later than the sponsor's current time {}.".format(
                    submitted_at, self.config.current_time
                ),
                "submitted_at",
            )

        key = _claim_key(nutrition_claim_id, claim_version)
        existing = self.config.received_claims.get(key)
        incoming = {
            "nutrition_claim_id": nutrition_claim_id,
            "claim_version": claim_version,
            "claim_type": claim_type,
            "prior_claim_id": prior_claim_id,
            "provider_site_id": provider_site_id,
            "program_month": program_month,
            "meal_type": meal_type,
            "enrolled_children": enrolled_children,
            "meals_served": meals_served,
            "claim_status": claim_status,
            "submitted_at": submitted_at,
        }
        if existing is not None:
            identical = all(
                getattr(existing, field) == value for field, value in incoming.items()
            )
            if identical:
                return _err(
                    "DUPLICATE_IMPORT",
                    "This claim version has already been received with identical values.",
                    "claim_version",
                )
            return _err(
                "VERSION_CONFLICT",
                "{} v{} has already been received with different values; a correction "
                "must use a higher claim_version.".format(nutrition_claim_id, claim_version),
                "claim_version",
            )

        for row in self.config.received_claims.values():
            if row.nutrition_claim_id != nutrition_claim_id:
                continue
            row_instant = _parse_instant(row.submitted_at)
            if row_instant is None:
                continue
            if row.claim_version < claim_version and row_instant > submitted_instant:
                return _err(
                    "VERSION_ORDER_CONFLICT",
                    "claim_version {} has submitted_at {}, which is later than "
                    "claim_version {} submitted_at {}; submitted_at must not decrease as "
                    "claim_version increases.".format(
                        row.claim_version,
                        row.submitted_at,
                        claim_version,
                        submitted_at,
                    ),
                    "submitted_at",
                )
            if row.claim_version > claim_version and row_instant < submitted_instant:
                return _err(
                    "VERSION_ORDER_CONFLICT",
                    "claim_version {} has submitted_at {}, which is earlier than "
                    "claim_version {} submitted_at {}; submitted_at must not decrease as "
                    "claim_version increases.".format(
                        row.claim_version,
                        row.submitted_at,
                        claim_version,
                        submitted_at,
                    ),
                    "submitted_at",
                )

        new_row = ReceivedMealCountClaimVersion(
            claim_key=key,
            received_at=self.config.current_time,
            is_current=False,
            **incoming
        )
        group = [
            row
            for row in self.config.received_claims.values()
            if row.nutrition_claim_id == nutrition_claim_id
        ]
        group.append(new_row)
        top_version = max(row.claim_version for row in group)
        for row in group:
            row.is_current = row.claim_version == top_version
        self.config.received_claims[key] = new_row

        if top_version == claim_version:
            for decision in self.config.claim_review_decisions.values():
                if (
                    decision.nutrition_claim_id == nutrition_claim_id
                    and decision.claim_version < claim_version
                    and decision.status == "ACTIVE"
                ):
                    decision.status = "RETIRED"

        return self._claim_out(new_row, new_row.is_current)

    @tool
    def list_meal_count_claims(
        self,
        nutrition_claim_id: Optional[str] = None,
        claim_version: Optional[int] = None,
        provider_site_id: Optional[str] = None,
        program_month: Optional[str] = None,
        meal_type: Optional[Literal["BREAKFAST", "LUNCH", "SNACK", "SUPPER"]] = None,
        claim_status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received meal-count claim versions, newest version first per claim ID.

        Read-only discovery over the sponsor's stored copies, including superseded and
        WITHDRAWN versions, so an exact claim version can be chosen for preview or
        decision. Filters combine; an empty result is a successful empty page.

        Args:
            nutrition_claim_id: Optional exact claim identifier filter.
            claim_version: Optional exact claim version filter.
            provider_site_id: Optional exact provider site filter.
            program_month: Optional YYYY-MM program-month filter.
            meal_type: Optional meal-type filter.
            claim_status: Optional SUBMITTED or WITHDRAWN filter.
            current_only: When true, keep only the highest received version per claim ID.
            limit: Maximum rows to return, 1 through 200.
            offset: Number of matching rows to skip.

        Returns:
            An object with claims (each carrying every wire field plus received_at and
            is_current), total matching count, limit and offset for paging.
        """
        if nutrition_claim_id is not None and not isinstance(nutrition_claim_id, str):
            return _err(
                "INVALID_ARGUMENT",
                "'nutrition_claim_id' must be a string when supplied.",
                "nutrition_claim_id",
            )
        if claim_version is not None and not _is_int(claim_version):
            return _err(
                "INVALID_ARGUMENT",
                "'claim_version' must be an integer when supplied.",
                "claim_version",
            )
        if provider_site_id is not None and not isinstance(provider_site_id, str):
            return _err(
                "INVALID_ARGUMENT",
                "'provider_site_id' must be a string when supplied.",
                "provider_site_id",
            )
        if program_month is not None and not isinstance(program_month, str):
            return _err(
                "INVALID_ARGUMENT",
                "'program_month' must be a string when supplied.",
                "program_month",
            )
        if meal_type is not None and meal_type not in MEAL_TYPE_CODES:
            return _err(
                "INVALID_ARGUMENT",
                "'meal_type' must be BREAKFAST, LUNCH, SNACK or SUPPER.",
                "meal_type",
            )
        if claim_status is not None and claim_status not in ("SUBMITTED", "WITHDRAWN"):
            return _err(
                "INVALID_ARGUMENT",
                "'claim_status' must be SUBMITTED or WITHDRAWN.",
                "claim_status",
            )
        if not isinstance(current_only, bool):
            return _err(
                "INVALID_ARGUMENT",
                "'current_only' must be a boolean.",
                "current_only",
            )
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err(
                "INVALID_ARGUMENT",
                "'limit' must be an integer between 1 and 200.",
                "limit",
            )
        if not _is_int(offset) or offset < 0:
            return _err(
                "INVALID_ARGUMENT",
                "'offset' must be an integer greater than or equal to 0.",
                "offset",
            )

        rows = []
        for row in self.config.received_claims.values():
            is_current = self._is_current_claim(row)
            if nutrition_claim_id is not None and row.nutrition_claim_id != nutrition_claim_id:
                continue
            if claim_version is not None and row.claim_version != claim_version:
                continue
            if provider_site_id is not None and row.provider_site_id != provider_site_id:
                continue
            if program_month is not None and row.program_month != program_month:
                continue
            if meal_type is not None and row.meal_type != meal_type:
                continue
            if claim_status is not None and row.claim_status != claim_status:
                continue
            if current_only and not is_current:
                continue
            rows.append((row, is_current))

        rows.sort(key=lambda item: (item[0].nutrition_claim_id, -item[0].claim_version))
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "claims": [self._claim_out(row, is_current) for row, is_current in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def preview_claim_adjudication(
        self, nutrition_claim_id: str, claim_version: int
    ) -> dict:
        """Preview the sponsor's eligibility, rate, amount and duplicate findings.

        Read-only: shows program-month validity, site-agreement coverage, the Denver
        submission date against the claim deadline, adjustment basis, applicable rate,
        duplicate finding and the proposed outcome for one held claim version. Nothing
        is written, so a preview can be repeated freely before a decision is recorded.

        Args:
            nutrition_claim_id: Exact claim identifier from list_meal_count_claims.
            claim_version: Exact claim version to preview.

        Returns:
            The claim's eligibility findings with reimbursable_meals, approved_amount,
            adjudicable, proposed_outcome and proposed_reason_code, or NOT_FOUND when the
            version is not held.
        """
        if not isinstance(nutrition_claim_id, str) or not nutrition_claim_id.strip():
            return _err(
                "INVALID_ARGUMENT",
                "'nutrition_claim_id' must be a non-empty string.",
                "nutrition_claim_id",
            )
        if not _is_int(claim_version):
            return _err(
                "INVALID_ARGUMENT",
                "'claim_version' must be an integer.",
                "claim_version",
            )
        claim = self._find_claim(nutrition_claim_id, claim_version)
        if claim is None:
            return _err(
                "NOT_FOUND",
                "Claim version {} v{} has not been received by this sponsor.".format(
                    nutrition_claim_id, claim_version
                ),
                "claim_version",
            )

        info = self._adjudicate(claim)
        return {
            "nutrition_claim_id": claim.nutrition_claim_id,
            "claim_version": claim.claim_version,
            "is_current": self._is_current_claim(claim),
            "claim_status": claim.claim_status,
            "provider_site_id": claim.provider_site_id,
            "program_month": claim.program_month,
            "meal_type": claim.meal_type,
            "submitted_at": claim.submitted_at,
            "program_month_valid": info["program_month_valid"],
            "claim_deadline": info["claim_deadline"],
            "submitted_date_denver": info["submitted_date_denver"],
            "timely": info["timely"],
            "site_agreement": info["site_agreement"],
            "adjustment_basis": info["adjustment_basis"],
            "rate": info["rate"],
            "duplicate": info["duplicate"],
            "reimbursable_meals": info["reimbursable_meals"],
            "approved_amount": _money_out(info["approved_amount"]),
            "adjudicable": info["adjudicable"],
            "proposed_outcome": info["proposed_outcome"],
            "proposed_reason_code": info["proposed_reason_code"],
        }

    @tool
    def record_claim_review_decision(
        self, nutrition_claim_id: str, claim_version: int
    ) -> dict:
        """Record the sponsor's derived adjudication of one current claim version.

        All money is derived from the sponsor's own tables and the claim: nothing about
        the outcome, reimbursable meals, rate or amount is caller-supplied. Only the
        current, SUBMITTED version of a claim can be adjudicated, and an ACTIVE decision
        with identical derived values is refused so repeats write nothing.

        Args:
            nutrition_claim_id: Current claim identifier from list_meal_count_claims.
            claim_version: Exact current claim version to adjudicate.

        Returns:
            The stored decision with decision_id, outcome, reimbursable_meals,
            rate_per_meal, approved_amount, reason_code, decided_at and status, ready to
            be used by prepare_reimbursement_draft.
        """
        if not isinstance(nutrition_claim_id, str) or not nutrition_claim_id.strip():
            return _err(
                "INVALID_ARGUMENT",
                "'nutrition_claim_id' must be a non-empty string.",
                "nutrition_claim_id",
            )
        if not _is_int(claim_version):
            return _err(
                "INVALID_ARGUMENT",
                "'claim_version' must be an integer.",
                "claim_version",
            )
        claim = self._find_claim(nutrition_claim_id, claim_version)
        if claim is None:
            return _err(
                "NOT_FOUND",
                "Claim version {} v{} has not been received by this sponsor.".format(
                    nutrition_claim_id, claim_version
                ),
                "claim_version",
            )
        current_version = self._current_claim_version(nutrition_claim_id)
        if current_version != claim_version:
            return _err(
                "CLAIM_VERSION_NOT_CURRENT",
                "claim_version {} is no longer current; claim_version {} is current for "
                "{} and must be adjudicated instead.".format(
                    claim_version, current_version, nutrition_claim_id
                ),
                "claim_version",
            )
        if claim.claim_status == "WITHDRAWN":
            return _err(
                "CLAIM_WITHDRAWN",
                "Claim version {} v{} is WITHDRAWN and cannot be adjudicated.".format(
                    nutrition_claim_id, claim_version
                ),
                "claim_version",
            )

        info = self._adjudicate(claim)
        outcome = info["outcome"]
        reason = info["reason_code"]
        reimbursable_meals = info["reimbursable_meals"]
        rate_value = _money_str(info["rate_per_meal"])
        approved_amount = _money_str(info["approved_amount"])

        for decision in self.config.claim_review_decisions.values():
            if (
                decision.nutrition_claim_id == nutrition_claim_id
                and decision.claim_version == claim_version
                and decision.status == "ACTIVE"
                and decision.outcome == outcome
                and (decision.reason_code or None) == (reason or None)
                and decision.reimbursable_meals == reimbursable_meals
                and _money_str(decision.rate_per_meal) == rate_value
                and _money_str(decision.approved_amount) == approved_amount
            ):
                return _err(
                    "ALREADY_DECIDED",
                    "An ACTIVE decision {} already records this adjudication for {} v{}.".format(
                        decision.decision_id, nutrition_claim_id, claim_version
                    ),
                    "claim_version",
                )

        decision_id = self._next_decision_id()
        for decision in self.config.claim_review_decisions.values():
            if (
                decision.nutrition_claim_id == nutrition_claim_id
                and decision.claim_version == claim_version
                and decision.status == "ACTIVE"
            ):
                decision.status = "SUPERSEDED"

        stored = ClaimReviewDecision(
            decision_id=decision_id,
            nutrition_claim_id=nutrition_claim_id,
            claim_version=claim_version,
            outcome=outcome,
            reimbursable_meals=reimbursable_meals,
            rate_per_meal=rate_value,
            approved_amount=approved_amount,
            reason_code=reason,
            decided_at=self.config.current_time,
            status="ACTIVE",
        )
        self.config.claim_review_decisions[decision_id] = stored
        return self._decision_out(stored)

    @tool
    def list_claim_review_decisions(
        self,
        nutrition_claim_id: Optional[str] = None,
        claim_version: Optional[int] = None,
        status: Optional[Literal["ACTIVE", "SUPERSEDED", "RETIRED"]] = None,
        outcome: Optional[Literal["PAID", "DENIED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List claim review decisions, newest first, including retired and superseded ones.

        Read-only history so the operator can find the ACTIVE authority for a claim
        version and see what a correction superseded or retired. Filters combine; an
        empty result is a successful empty page.

        Args:
            nutrition_claim_id: Optional exact claim identifier filter.
            claim_version: Optional exact claim version filter.
            status: Optional ACTIVE, SUPERSEDED or RETIRED filter.
            outcome: Optional PAID or DENIED filter.
            limit: Maximum rows to return, 1 through 200.
            offset: Number of matching rows to skip.

        Returns:
            An object with decisions (decision_id, outcome, reimbursable_meals,
            rate_per_meal, approved_amount, reason_code, decided_at, status), total,
            limit and offset.
        """
        if nutrition_claim_id is not None and not isinstance(nutrition_claim_id, str):
            return _err(
                "INVALID_ARGUMENT",
                "'nutrition_claim_id' must be a string when supplied.",
                "nutrition_claim_id",
            )
        if claim_version is not None and not _is_int(claim_version):
            return _err(
                "INVALID_ARGUMENT",
                "'claim_version' must be an integer when supplied.",
                "claim_version",
            )
        if status is not None and status not in ("ACTIVE", "SUPERSEDED", "RETIRED"):
            return _err(
                "INVALID_ARGUMENT",
                "'status' must be ACTIVE, SUPERSEDED or RETIRED.",
                "status",
            )
        if outcome is not None and outcome not in ("PAID", "DENIED"):
            return _err(
                "INVALID_ARGUMENT", "'outcome' must be PAID or DENIED.", "outcome"
            )
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err(
                "INVALID_ARGUMENT",
                "'limit' must be an integer between 1 and 200.",
                "limit",
            )
        if not _is_int(offset) or offset < 0:
            return _err(
                "INVALID_ARGUMENT",
                "'offset' must be an integer greater than or equal to 0.",
                "offset",
            )

        rows = []
        for row in self.config.claim_review_decisions.values():
            if nutrition_claim_id is not None and row.nutrition_claim_id != nutrition_claim_id:
                continue
            if claim_version is not None and row.claim_version != claim_version:
                continue
            if status is not None and row.status != status:
                continue
            if outcome is not None and row.outcome != outcome:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row.decided_at, row.decision_id), reverse=True)
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "decisions": [self._decision_out(row) for row in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def prepare_reimbursement_draft(self, decision_id: str, paid_date: str) -> dict:
        """Build or edit the unsent confirmation for a claim version with no confirmation.

        Uses an ACTIVE decision as the only authority; the amount and reason are derived
        from that decision, never typed. Refused when the claim version is superseded or
        WITHDRAWN, when a confirmation already names it, or while an earlier paid
        confirmation of the same claim ID is still unvoided. No version is consumed and an
        existing draft for the same claim identity is edited in place.

        Args:
            decision_id: ACTIVE decision identifier from record_claim_review_decision.
            paid_date: America/Denver calendar date YYYY-MM-DD, not before the decision
                date and not after the sponsor's current date.

        Returns:
            The pending draft with draft_id, decision, reimbursed_amount, reason_code and
            paid_date; pass draft_id to export_reimbursement_confirmation.
        """
        if not isinstance(decision_id, str) or not decision_id.strip():
            return _err(
                "INVALID_ARGUMENT",
                "'decision_id' must be a non-empty string.",
                "decision_id",
            )
        if _parse_date(paid_date) is None:
            return _err(
                "INVALID_ARGUMENT",
                "'paid_date' must be a real calendar date in YYYY-MM-DD format.",
                "paid_date",
            )
        decision = self.config.claim_review_decisions.get(decision_id)
        if decision is None:
            return _err(
                "NOT_FOUND",
                "No claim review decision '{}' exists.".format(decision_id),
                "decision_id",
            )
        if decision.status != "ACTIVE":
            return _err(
                "DECISION_NOT_ACTIVE",
                "Decision '{}' is {} and cannot authorize a confirmation.".format(
                    decision_id, decision.status
                ),
                "decision_id",
            )
        claim = self._find_claim(decision.nutrition_claim_id, decision.claim_version)
        if claim is None:
            return _err(
                "CLAIM_VERSION_NOT_HELD",
                "The claim version named by decision '{}' is not held.".format(decision_id),
                "decision_id",
            )
        if not self._is_current_claim(claim):
            return _err(
                "CLAIM_VERSION_NOT_CURRENT",
                "Claim version {} v{} is no longer current; adjudicate the current version "
                "and export a VOID for any confirmation naming this one.".format(
                    decision.nutrition_claim_id, decision.claim_version
                ),
                "decision_id",
            )
        if claim.claim_status == "WITHDRAWN":
            return _err(
                "CLAIM_WITHDRAWN",
                "Claim version {} v{} is WITHDRAWN.".format(
                    decision.nutrition_claim_id, decision.claim_version
                ),
                "decision_id",
            )
        for conf in self.config.reimbursement_confirmations.values():
            if (
                conf.nutrition_claim_id == claim.nutrition_claim_id
                and conf.claim_version == claim.claim_version
            ):
                return _err(
                    "CONFIRMATION_ALREADY_EXISTS",
                    "Confirmation {} v{} already names {} v{}; use "
                    "prepare_confirmation_revision to correct or void it.".format(
                        conf.reimbursement_id,
                        conf.reimbursement_version,
                        claim.nutrition_claim_id,
                        claim.claim_version,
                    ),
                    "decision_id",
                )
        blocking = self._unvoided_paid_for_claim_id(
            claim.nutrition_claim_id, claim.claim_version
        )
        if blocking is not None:
            return _err(
                "PRIOR_PAYMENT_NOT_VOIDED",
                "A current PAID confirmation {} for {} v{} must be VOIDed before a new "
                "confirmation is prepared.".format(
                    blocking.reimbursement_id,
                    blocking.nutrition_claim_id,
                    blocking.claim_version,
                ),
                "decision_id",
            )

        paid = _parse_date(paid_date)
        decided_denver = self._denver_date_of_text(decision.decided_at)
        today = self._current_denver_date()
        if decided_denver is not None and paid < decided_denver:
            return _err(
                "PAID_DATE_BEFORE_DECISION",
                "'paid_date' {} is earlier than the decision date {} (America/Denver).".format(
                    paid_date, decided_denver.isoformat()
                ),
                "paid_date",
            )
        if paid > today:
            return _err(
                "PAID_DATE_IN_FUTURE",
                "'paid_date' {} is later than the sponsor's current Denver date {}.".format(
                    paid_date, today.isoformat()
                ),
                "paid_date",
            )

        if decision.outcome == "PAID":
            draft_decision = "PAID"
            amount = _money_str(decision.approved_amount)
            reason = None
        else:
            draft_decision = "DENIED"
            amount = "0.00"
            reason = decision.reason_code

        pending = None
        for draft in self.config.reimbursement_drafts.values():
            if (
                draft.target_reimbursement_id is None
                and draft.nutrition_claim_id == claim.nutrition_claim_id
                and draft.claim_version == claim.claim_version
            ):
                pending = draft
                break

        if pending is not None:
            pending.decision_id = decision_id
            pending.decision = draft_decision
            pending.reimbursed_amount = amount
            pending.reason_code = reason
            pending.paid_date = paid_date
            pending.updated_at = self.config.current_time
            return self._draft_out(pending)

        draft_id = self._next_draft_id()
        stored = ReimbursementDraft(
            draft_id=draft_id,
            target_reimbursement_id=None,
            base_version=None,
            decision_id=decision_id,
            nutrition_claim_id=claim.nutrition_claim_id,
            claim_version=claim.claim_version,
            decision=draft_decision,
            reimbursed_amount=amount,
            reason_code=reason,
            paid_date=paid_date,
            prepared_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        self.config.reimbursement_drafts[draft_id] = stored
        return self._draft_out(stored)

    @tool
    def prepare_confirmation_revision(
        self,
        reimbursement_id: str,
        target_decision: Literal["PAID", "DENIED", "VOID"],
        paid_date: str,
    ) -> dict:
        """Build or edit the unsent correction or VOID of an exported confirmation.

        Payment history is never edited in place: the revision becomes a higher version of
        the same reimbursement_id, whose claim identity (nutrition_claim_id and
        claim_version) cannot change. A PAID or DENIED revision needs an ACTIVE decision
        matching that claim version; a VOID needs none and stores 0.00 with reason VOIDED.

        Args:
            reimbursement_id: Exported identifier from list_reimbursement_confirmations.
            target_decision: PAID, DENIED or VOID for the revision.
            paid_date: America/Denver date YYYY-MM-DD, not before the decision date (or,
                for VOID, the current version's paid_date) and not after today.

        Returns:
            The pending draft with draft_id, target_reimbursement_id, base_version,
            decision, reimbursed_amount, reason_code and paid_date; pass its draft_id to
            export_reimbursement_confirmation.
        """
        if not isinstance(reimbursement_id, str) or not reimbursement_id.strip():
            return _err(
                "INVALID_ARGUMENT",
                "'reimbursement_id' must be a non-empty string.",
                "reimbursement_id",
            )
        if target_decision not in ("PAID", "DENIED", "VOID"):
            return _err(
                "INVALID_ARGUMENT",
                "'target_decision' must be PAID, DENIED or VOID.",
                "target_decision",
            )
        if _parse_date(paid_date) is None:
            return _err(
                "INVALID_ARGUMENT",
                "'paid_date' must be a real calendar date in YYYY-MM-DD format.",
                "paid_date",
            )
        versions = self._confirmation_versions(reimbursement_id)
        if not versions:
            return _err(
                "NOT_FOUND",
                "No exported confirmation '{}' exists.".format(reimbursement_id),
                "reimbursement_id",
            )
        current_conf = versions[-1]
        claim = self._find_claim(current_conf.nutrition_claim_id, current_conf.claim_version)
        if claim is None:
            return _err(
                "CLAIM_VERSION_NOT_HELD",
                "The claim version named by '{}' is not held.".format(reimbursement_id),
                "reimbursement_id",
            )
        paid = _parse_date(paid_date)
        today = self._current_denver_date()
        if paid > today:
            return _err(
                "PAID_DATE_IN_FUTURE",
                "'paid_date' {} is later than the sponsor's current Denver date {}.".format(
                    paid_date, today.isoformat()
                ),
                "paid_date",
            )

        if target_decision == "VOID":
            if current_conf.decision == "VOID":
                return _err(
                    "ALREADY_VOID",
                    "The current version {} v{} of '{}' is already a VOID.".format(
                        reimbursement_id,
                        current_conf.reimbursement_version,
                        reimbursement_id,
                    ),
                    "target_decision",
                )
            current_paid = _parse_date(current_conf.paid_date)
            if current_paid is not None and paid < current_paid:
                return _err(
                    "PAID_DATE_BEFORE_CURRENT_VERSION",
                    "'paid_date' {} is earlier than the current version paid_date {}.".format(
                        paid_date, current_conf.paid_date
                    ),
                    "paid_date",
                )
            decision_id = None
            amount = "0.00"
            reason = "VOIDED"
        else:
            if not self._is_current_claim(claim):
                return _err(
                    "CLAIM_VERSION_NOT_CURRENT",
                    "Claim version {} v{} is no longer current; a VOID is the only revision "
                    "left for it.".format(
                        current_conf.nutrition_claim_id, current_conf.claim_version
                    ),
                    "reimbursement_id",
                )
            if claim.claim_status == "WITHDRAWN":
                return _err(
                    "CLAIM_WITHDRAWN",
                    "Claim version {} v{} is WITHDRAWN; only a VOID revision is allowed.".format(
                        current_conf.nutrition_claim_id, current_conf.claim_version
                    ),
                    "reimbursement_id",
                )
            decision = self._active_decision(
                current_conf.nutrition_claim_id, current_conf.claim_version
            )
            if decision is None:
                return _err(
                    "DECISION_NOT_ACTIVE",
                    "No ACTIVE decision exists for {} v{}; record a decision before revising "
                    "to {}.".format(
                        current_conf.nutrition_claim_id,
                        current_conf.claim_version,
                        target_decision,
                    ),
                    "target_decision",
                )
            if decision.outcome != target_decision:
                return _err(
                    "DECISION_OUTCOME_MISMATCH",
                    "The ACTIVE decision {} records {} but the revision requests {}.".format(
                        decision.decision_id, decision.outcome, target_decision
                    ),
                    "target_decision",
                )
            decided_denver = self._denver_date_of_text(decision.decided_at)
            if decided_denver is not None and paid < decided_denver:
                return _err(
                    "PAID_DATE_BEFORE_DECISION",
                    "'paid_date' {} is earlier than the decision date {} (America/Denver).".format(
                        paid_date, decided_denver.isoformat()
                    ),
                    "paid_date",
                )
            decision_id = decision.decision_id
            if decision.outcome == "PAID":
                amount = _money_str(decision.approved_amount)
                reason = None
            else:
                amount = "0.00"
                reason = decision.reason_code

        pending = None
        for draft in self.config.reimbursement_drafts.values():
            if draft.target_reimbursement_id == reimbursement_id:
                pending = draft
                break

        if pending is not None:
            pending.base_version = current_conf.reimbursement_version
            pending.decision_id = decision_id
            pending.nutrition_claim_id = current_conf.nutrition_claim_id
            pending.claim_version = current_conf.claim_version
            pending.decision = target_decision
            pending.reimbursed_amount = amount
            pending.reason_code = reason
            pending.paid_date = paid_date
            pending.updated_at = self.config.current_time
            return self._draft_out(pending)

        draft_id = self._next_draft_id()
        stored = ReimbursementDraft(
            draft_id=draft_id,
            target_reimbursement_id=reimbursement_id,
            base_version=current_conf.reimbursement_version,
            decision_id=decision_id,
            nutrition_claim_id=current_conf.nutrition_claim_id,
            claim_version=current_conf.claim_version,
            decision=target_decision,
            reimbursed_amount=amount,
            reason_code=reason,
            paid_date=paid_date,
            prepared_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        self.config.reimbursement_drafts[draft_id] = stored
        return self._draft_out(stored)

    @tool
    def discard_reimbursement_draft(self, draft_id: str) -> dict:
        """Discard an unsent reimbursement draft so a known-wrong confirmation is never sent.

        The draft disappears without consuming a reimbursement_id or a version, and
        received claims, decisions and exported confirmations are untouched.

        Args:
            draft_id: Draft identifier from list_reimbursement_drafts or a prepare tool.

        Returns:
            An object with discarded true and the draft_id, or NOT_FOUND when no such draft
            is pending.
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _err(
                "INVALID_ARGUMENT",
                "'draft_id' must be a non-empty string.",
                "draft_id",
            )
        if draft_id not in self.config.reimbursement_drafts:
            return _err(
                "NOT_FOUND",
                "No unsent reimbursement draft '{}' exists.".format(draft_id),
                "draft_id",
            )
        del self.config.reimbursement_drafts[draft_id]
        return {"discarded": True, "draft_id": draft_id}

    @tool
    def list_reimbursement_drafts(
        self,
        target_reimbursement_id: Optional[str] = None,
        nutrition_claim_id: Optional[str] = None,
        claim_version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List pending unsent reimbursement drafts, most recently edited first.

        Read-only view of drafts that have not consumed a version, so the operator can
        edit, export or discard them. Filters combine; an empty result is a successful
        empty page.

        Args:
            target_reimbursement_id: Optional exported identifier being revised.
            nutrition_claim_id: Optional claim identifier filter.
            claim_version: Optional exact claim version filter.
            limit: Maximum rows to return, 1 through 200.
            offset: Number of matching rows to skip.

        Returns:
            An object with drafts (draft_id, target_reimbursement_id, base_version,
            decision, reimbursed_amount, reason_code, paid_date, prepared_at, updated_at),
            total, limit and offset.
        """
        if target_reimbursement_id is not None and not isinstance(
            target_reimbursement_id, str
        ):
            return _err(
                "INVALID_ARGUMENT",
                "'target_reimbursement_id' must be a string when supplied.",
                "target_reimbursement_id",
            )
        if nutrition_claim_id is not None and not isinstance(nutrition_claim_id, str):
            return _err(
                "INVALID_ARGUMENT",
                "'nutrition_claim_id' must be a string when supplied.",
                "nutrition_claim_id",
            )
        if claim_version is not None and not _is_int(claim_version):
            return _err(
                "INVALID_ARGUMENT",
                "'claim_version' must be an integer when supplied.",
                "claim_version",
            )
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err(
                "INVALID_ARGUMENT",
                "'limit' must be an integer between 1 and 200.",
                "limit",
            )
        if not _is_int(offset) or offset < 0:
            return _err(
                "INVALID_ARGUMENT",
                "'offset' must be an integer greater than or equal to 0.",
                "offset",
            )

        rows = []
        for row in self.config.reimbursement_drafts.values():
            if (
                target_reimbursement_id is not None
                and row.target_reimbursement_id != target_reimbursement_id
            ):
                continue
            if nutrition_claim_id is not None and row.nutrition_claim_id != nutrition_claim_id:
                continue
            if claim_version is not None and row.claim_version != claim_version:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (row.updated_at, row.draft_id), reverse=True)
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "drafts": [self._draft_out(row) for row in page],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def export_reimbursement_confirmation(self, draft_id: str) -> dict:
        """Export the pending draft as the next immutable reimbursement_confirmation version.

        Re-checks the authorizing decision, claim currentness, claim status, duplicate
        position and paid_date at export time, so a draft prepared against stale evidence
        is refused rather than sent. A new claim version emits version 1 of a fresh
        NUTREM identifier; a correction or VOID of an unchanged claim identity emits the
        next version of the same identifier.

        Args:
            draft_id: Pending draft identifier from a prepare tool or
                list_reimbursement_drafts.

        Returns:
            The exported reimbursement_confirmation wire object (reimbursement_id,
            reimbursement_version, nutrition_claim_id, claim_version, provider_site_id,
            decision, reimbursed_amount, reason_code, paid_date, confirmation_at).
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _err(
                "INVALID_ARGUMENT",
                "'draft_id' must be a non-empty string.",
                "draft_id",
            )
        draft = self.config.reimbursement_drafts.get(draft_id)
        if draft is None:
            return _err(
                "NOT_FOUND",
                "No unsent reimbursement draft '{}' exists.".format(draft_id),
                "draft_id",
            )
        claim = self._find_claim(draft.nutrition_claim_id, draft.claim_version)
        if claim is None:
            return _err(
                "CLAIM_VERSION_NOT_HELD",
                "The claim version {} v{} named by the draft is not held.".format(
                    draft.nutrition_claim_id, draft.claim_version
                ),
                "draft_id",
            )
        paid = _parse_date(draft.paid_date)
        if paid is None:
            return _err(
                "INVALID_ARGUMENT",
                "The draft's paid_date is not a real calendar date.",
                "draft_id",
            )
        today = self._current_denver_date()

        if draft.target_reimbursement_id is None:
            if not self._is_current_claim(claim):
                return _err(
                    "CLAIM_VERSION_NOT_CURRENT",
                    "Claim version {} v{} has been superseded by version {}; export a VOID "
                    "if it was paid, then adjudicate the current version.".format(
                        claim.nutrition_claim_id,
                        claim.claim_version,
                        self._current_claim_version(claim.nutrition_claim_id),
                    ),
                    "draft_id",
                )
            if claim.claim_status == "WITHDRAWN":
                return _err(
                    "CLAIM_WITHDRAWN",
                    "Claim version {} v{} is WITHDRAWN; no confirmation can be exported "
                    "for it.".format(claim.nutrition_claim_id, claim.claim_version),
                    "draft_id",
                )
            for conf in self.config.reimbursement_confirmations.values():
                if (
                    conf.nutrition_claim_id == claim.nutrition_claim_id
                    and conf.claim_version == claim.claim_version
                ):
                    return _err(
                        "CONFIRMATION_ALREADY_EXISTS",
                        "Confirmation {} v{} already names {} v{}; discard this draft and "
                        "prepare a revision instead.".format(
                            conf.reimbursement_id,
                            conf.reimbursement_version,
                            claim.nutrition_claim_id,
                            claim.claim_version,
                        ),
                        "draft_id",
                    )
            blocking = self._unvoided_paid_for_claim_id(
                claim.nutrition_claim_id, claim.claim_version
            )
            if blocking is not None:
                return _err(
                    "PRIOR_PAYMENT_NOT_VOIDED",
                    "A current PAID confirmation {} for {} v{} must be VOIDed first.".format(
                        blocking.reimbursement_id,
                        blocking.nutrition_claim_id,
                        blocking.claim_version,
                    ),
                    "draft_id",
                )
            decision = self.config.claim_review_decisions.get(draft.decision_id or "")
            if decision is None:
                return _err(
                    "DECISION_NOT_FOUND",
                    "The authorizing decision '{}' no longer exists.".format(
                        draft.decision_id
                    ),
                    "draft_id",
                )
            if decision.status != "ACTIVE":
                return _err(
                    "DECISION_NOT_ACTIVE",
                    "Decision '{}' is {}; record a current decision and prepare a new "
                    "draft.".format(decision.decision_id, decision.status),
                    "draft_id",
                )
            decided_denver = self._denver_date_of_text(decision.decided_at)
            if decided_denver is not None and paid < decided_denver:
                return _err(
                    "PAID_DATE_BEFORE_DECISION",
                    "'paid_date' {} is earlier than the decision date {} "
                    "(America/Denver).".format(draft.paid_date, decided_denver.isoformat()),
                    "draft_id",
                )
            if paid > today:
                return _err(
                    "PAID_DATE_IN_FUTURE",
                    "'paid_date' {} is later than the sponsor's current Denver date "
                    "{}.".format(draft.paid_date, today.isoformat()),
                    "draft_id",
                )
            info = self._adjudicate(claim)
            if info["outcome"] != draft.decision or (info["reason_code"] or None) != (
                draft.reason_code or None
            ):
                return _err(
                    "ADJUDICATION_CHANGED",
                    "{} v{} now adjudicates {} ({}), not the draft's {} ({}); discard the "
                    "draft and prepare a new one.".format(
                        claim.nutrition_claim_id,
                        claim.claim_version,
                        info["outcome"],
                        info["reason_code"],
                        draft.decision,
                        draft.reason_code,
                    ),
                    "draft_id",
                )
            expected_amount = _money_str(info["approved_amount"])
            if _money_str(draft.reimbursed_amount) != expected_amount:
                return _err(
                    "ADJUDICATION_CHANGED",
                    "The derived amount is {} but the draft carries {}.".format(
                        expected_amount, _money_str(draft.reimbursed_amount)
                    ),
                    "draft_id",
                )
            reimbursement_id = self._next_reimbursement_id(claim.program_month)
            version = 1
            amount = expected_amount
            reason = info["reason_code"]
            decision_value = draft.decision
        else:
            reimbursement_id = draft.target_reimbursement_id
            versions = self._confirmation_versions(reimbursement_id)
            if not versions:
                return _err(
                    "NOT_FOUND",
                    "No exported confirmation '{}' exists to revise.".format(
                        reimbursement_id
                    ),
                    "draft_id",
                )
            current_conf = versions[-1]
            if draft.base_version != current_conf.reimbursement_version:
                return _err(
                    "STALE_DRAFT",
                    "Draft '{}' was prepared against version {} of '{}', but version {} is "
                    "now current; discard the draft and prepare a new revision.".format(
                        draft_id,
                        draft.base_version,
                        reimbursement_id,
                        current_conf.reimbursement_version,
                    ),
                    "draft_id",
                )
            if (
                draft.nutrition_claim_id != current_conf.nutrition_claim_id
                or draft.claim_version != current_conf.claim_version
            ):
                return _err(
                    "CLAIM_IDENTITY_CHANGED",
                    "A revision must name claim version {} v{}; retargeting needs a new "
                    "reimbursement_id after a VOID.".format(
                        current_conf.nutrition_claim_id, current_conf.claim_version
                    ),
                    "draft_id",
                )
            if draft.decision == "VOID":
                if current_conf.decision == "VOID":
                    return _err(
                        "ALREADY_VOID",
                        "The current version {} of '{}' is already a VOID.".format(
                            current_conf.reimbursement_version, reimbursement_id
                        ),
                        "draft_id",
                    )
                current_paid = _parse_date(current_conf.paid_date)
                if current_paid is not None and paid < current_paid:
                    return _err(
                        "PAID_DATE_BEFORE_CURRENT_VERSION",
                        "'paid_date' {} is earlier than the current version paid_date "
                        "{}.".format(draft.paid_date, current_conf.paid_date),
                        "draft_id",
                    )
                if paid > today:
                    return _err(
                        "PAID_DATE_IN_FUTURE",
                        "'paid_date' {} is later than the sponsor's current Denver date "
                        "{}.".format(draft.paid_date, today.isoformat()),
                        "draft_id",
                    )
                amount = "0.00"
                reason = "VOIDED"
                decision_value = "VOID"
            else:
                if not self._is_current_claim(claim):
                    return _err(
                        "CLAIM_VERSION_NOT_CURRENT",
                        "Claim version {} v{} has been superseded by version {}; only a VOID "
                        "can be exported for it.".format(
                            claim.nutrition_claim_id,
                            claim.claim_version,
                            self._current_claim_version(claim.nutrition_claim_id),
                        ),
                        "draft_id",
                    )
                if claim.claim_status == "WITHDRAWN":
                    return _err(
                        "CLAIM_WITHDRAWN",
                        "Claim version {} v{} is WITHDRAWN; only a VOID can be "
                        "exported.".format(claim.nutrition_claim_id, claim.claim_version),
                        "draft_id",
                    )
                decision = self._active_decision(
                    claim.nutrition_claim_id, claim.claim_version
                )
                if decision is None:
                    return _err(
                        "DECISION_NOT_ACTIVE",
                        "No ACTIVE decision exists for {} v{}.".format(
                            claim.nutrition_claim_id, claim.claim_version
                        ),
                        "draft_id",
                    )
                if decision.outcome != draft.decision:
                    return _err(
                        "DECISION_OUTCOME_MISMATCH",
                        "The ACTIVE decision {} records {}, not the draft's {}.".format(
                            decision.decision_id, decision.outcome, draft.decision
                        ),
                        "draft_id",
                    )
                decided_denver = self._denver_date_of_text(decision.decided_at)
                if decided_denver is not None and paid < decided_denver:
                    return _err(
                        "PAID_DATE_BEFORE_DECISION",
                        "'paid_date' {} is earlier than the decision date {} "
                        "(America/Denver).".format(
                            draft.paid_date, decided_denver.isoformat()
                        ),
                        "draft_id",
                    )
                if paid > today:
                    return _err(
                        "PAID_DATE_IN_FUTURE",
                        "'paid_date' {} is later than the sponsor's current Denver date "
                        "{}.".format(draft.paid_date, today.isoformat()),
                        "draft_id",
                    )
                info = self._adjudicate(claim)
                if info["outcome"] != draft.decision or (info["reason_code"] or None) != (
                    draft.reason_code or None
                ):
                    return _err(
                        "ADJUDICATION_CHANGED",
                        "{} v{} now adjudicates {} ({}), not the draft's {} ({}).".format(
                            claim.nutrition_claim_id,
                            claim.claim_version,
                            info["outcome"],
                            info["reason_code"],
                            draft.decision,
                            draft.reason_code,
                        ),
                        "draft_id",
                    )
                amount = _money_str(info["approved_amount"])
                reason = info["reason_code"]
                decision_value = draft.decision

            if decision_value == "PAID":
                for conf in self._current_confirmations():
                    if (
                        conf.decision == "PAID"
                        and conf.nutrition_claim_id == claim.nutrition_claim_id
                        and conf.reimbursement_id != reimbursement_id
                    ):
                        return _err(
                            "CONFLICTING_PAID_CONFIRMATION",
                            "A current PAID confirmation {} already names another version of "
                            "{}; VOID it first.".format(
                                conf.reimbursement_id, claim.nutrition_claim_id
                            ),
                            "draft_id",
                        )

            identical = (
                current_conf.decision == decision_value
                and _money_str(current_conf.reimbursed_amount) == amount
                and (current_conf.reason_code or None) == (reason or None)
                and current_conf.paid_date == draft.paid_date
            )
            if identical:
                return _err(
                    "IDENTICAL_VERSION",
                    "Version {} of '{}' already carries this decision, amount, reason and "
                    "paid_date; nothing would change.".format(
                        current_conf.reimbursement_version, reimbursement_id
                    ),
                    "draft_id",
                )
            version = current_conf.reimbursement_version + 1

        new_conf = ReimbursementConfirmationVersion(
            confirmation_key=_conf_key(reimbursement_id, version),
            reimbursement_id=reimbursement_id,
            reimbursement_version=version,
            nutrition_claim_id=claim.nutrition_claim_id,
            claim_version=claim.claim_version,
            provider_site_id=claim.provider_site_id,
            decision=decision_value,
            reimbursed_amount=amount,
            reason_code=reason,
            paid_date=draft.paid_date,
            confirmation_at=self.config.current_time,
            is_current=True,
        )
        group = [
            row
            for row in self.config.reimbursement_confirmations.values()
            if row.reimbursement_id == reimbursement_id
        ]
        for row in group:
            row.is_current = False
        self.config.reimbursement_confirmations[
            _conf_key(reimbursement_id, version)
        ] = new_conf
        del self.config.reimbursement_drafts[draft_id]

        return {
            "reimbursement_id": new_conf.reimbursement_id,
            "reimbursement_version": new_conf.reimbursement_version,
            "nutrition_claim_id": new_conf.nutrition_claim_id,
            "claim_version": new_conf.claim_version,
            "provider_site_id": new_conf.provider_site_id,
            "decision": new_conf.decision,
            "reimbursed_amount": _money_out(new_conf.reimbursed_amount),
            "reason_code": new_conf.reason_code,
            "paid_date": new_conf.paid_date,
            "confirmation_at": new_conf.confirmation_at,
        }

    @tool
    def list_reimbursement_confirmations(
        self,
        reimbursement_id: Optional[str] = None,
        nutrition_claim_id: Optional[str] = None,
        provider_site_id: Optional[str] = None,
        decision: Optional[Literal["PAID", "DENIED", "VOID"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported reimbursement confirmation versions, newest version first.

        Read-only history of every exported version, including superseded PAID, DENIED and
        terminal VOID versions, with is_current marking the highest version of each
        reimbursement_id. Filters combine; an empty result is a successful empty page.

        Args:
            reimbursement_id: Optional exact reimbursement identifier filter.
            nutrition_claim_id: Optional exact claim identifier filter.
            provider_site_id: Optional exact provider site filter.
            decision: Optional PAID, DENIED or VOID filter.
            current_only: When true, keep only the highest version per reimbursement_id.
            limit: Maximum rows to return, 1 through 200.
            offset: Number of matching rows to skip.

        Returns:
            An object with confirmations (every wire field plus is_current), total, limit
            and offset for paging.
        """
        if reimbursement_id is not None and not isinstance(reimbursement_id, str):
            return _err(
                "INVALID_ARGUMENT",
                "'reimbursement_id' must be a string when supplied.",
                "reimbursement_id",
            )
        if nutrition_claim_id is not None and not isinstance(nutrition_claim_id, str):
            return _err(
                "INVALID_ARGUMENT",
                "'nutrition_claim_id' must be a string when supplied.",
                "nutrition_claim_id",
            )
        if provider_site_id is not None and not isinstance(provider_site_id, str):
            return _err(
                "INVALID_ARGUMENT",
                "'provider_site_id' must be a string when supplied.",
                "provider_site_id",
            )
        if decision is not None and decision not in ("PAID", "DENIED", "VOID"):
            return _err(
                "INVALID_ARGUMENT",
                "'decision' must be PAID, DENIED or VOID.",
                "decision",
            )
        if not isinstance(current_only, bool):
            return _err(
                "INVALID_ARGUMENT",
                "'current_only' must be a boolean.",
                "current_only",
            )
        if not _is_int(limit) or limit < 1 or limit > 200:
            return _err(
                "INVALID_ARGUMENT",
                "'limit' must be an integer between 1 and 200.",
                "limit",
            )
        if not _is_int(offset) or offset < 0:
            return _err(
                "INVALID_ARGUMENT",
                "'offset' must be an integer greater than or equal to 0.",
                "offset",
            )

        rows = []
        for row in self.config.reimbursement_confirmations.values():
            is_current = self._is_current_confirmation(row)
            if reimbursement_id is not None and row.reimbursement_id != reimbursement_id:
                continue
            if nutrition_claim_id is not None and row.nutrition_claim_id != nutrition_claim_id:
                continue
            if provider_site_id is not None and row.provider_site_id != provider_site_id:
                continue
            if decision is not None and row.decision != decision:
                continue
            if current_only and not is_current:
                continue
            rows.append((row, is_current))
        rows.sort(
            key=lambda item: (item[0].reimbursement_id, -item[0].reimbursement_version)
        )
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "confirmations": [
                self._confirmation_out(row, is_current) for row, is_current in page
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_reference_data(self) -> dict:
        """Read the sponsor's reference catalogs for program year 2026-27.

        Returns the program year, the twelve program months with their CACFP submission
        deadlines, the closed meal-type catalog, the per-meal rate table, the served
        provider site, the site agreement, the county and the food program, so every
        identifier used by import, decision and export is discoverable. Read-only.

        Returns:
            An object keyed by program_years, program_months, meal_types, meal_rates,
            provider_sites, provider_agreements, counties and food_programs, each holding
            its rows.
        """
        return {
            "program_years": [
                self.config.program_years[key].model_dump()
                for key in sorted(self.config.program_years)
            ],
            "program_months": [
                self.config.program_months[key].model_dump()
                for key in sorted(self.config.program_months)
            ],
            "meal_types": [
                self.config.meal_types[key].model_dump()
                for key in sorted(self.config.meal_types)
            ],
            "meal_rates": [
                {
                    "rate_id": self.config.meal_rates[key].rate_id,
                    "food_program_id": self.config.meal_rates[key].food_program_id,
                    "meal_type": self.config.meal_rates[key].meal_type,
                    "effective_from": self.config.meal_rates[key].effective_from,
                    "effective_to": self.config.meal_rates[key].effective_to,
                    "rate_per_meal": _money_out(
                        self.config.meal_rates[key].rate_per_meal
                    ),
                }
                for key in sorted(self.config.meal_rates)
            ],
            "provider_sites": [
                self.config.provider_sites[key].model_dump()
                for key in sorted(self.config.provider_sites)
            ],
            "provider_agreements": [
                self.config.provider_agreements[key].model_dump()
                for key in sorted(self.config.provider_agreements)
            ],
            "counties": [
                self.config.counties[key].model_dump()
                for key in sorted(self.config.counties)
            ],
            "food_programs": [
                self.config.food_programs[key].model_dump()
                for key in sorted(self.config.food_programs)
            ],
        }


TOOL_CLASS = MesaChildNutrition

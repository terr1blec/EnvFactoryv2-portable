"""JuniperChildCareNetwork.

Intake-and-referral console for Juniper County's 2026-27 early-childhood network: local
family/child records, CCCAP screening evidence, the versioned enrollment-referral wire to
Maple Grove Early Learning (MGEL-0142) and the enrollment confirmations received back.
"""

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

TIME_ZONE_NAME = "America/Denver"
DENVER = ZoneInfo(TIME_ZONE_NAME)
COUNTY_CODE = "JUNIPER-CO"
COUNTY_NAME = "Juniper County, Colorado"
PROGRAM_CODE = "JCC-2026-27"
PROGRAM_START_DATE = "2026-07-01"
PROGRAM_END_DATE = "2027-06-30"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"
CARE_LEVELS = ("INFANT", "TODDLER", "PRESCHOOL")
ENROLLMENT_STATUSES = ("ENROLLED", "WAITLISTED", "DECLINED")
BASE_FPG_MONTHLY = Decimal("1330.00")
ADDITIONAL_PERSON_FPG_MONTHLY = Decimal("473.333333")
ENTRY_PCT_FPL = Decimal("185.0")

_ACTIVITY_MEANINGS = {
    "EMPLOYMENT": "Employment",
    "SELF_EMPLOYMENT": "Self-employment",
    "JOB_SEARCH": "Job search",
    "TRAINING": "Training",
    "BASIC_EDUCATION": "Basic education",
    "POST_SECONDARY": "Post-secondary education",
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,9})?)?(Z|[+-]\d{2}:\d{2})?$"
)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
_PHONE_RE = re.compile(r"^[\d+()\-.\s]{7,32}$")


class ToolError(Exception):
    """Internal refusal that is rendered as the console's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


def _error_envelope(exc: ToolError):
    body = {"code": exc.code, "message": exc.message}
    if exc.field:
        body["field"] = exc.field
    return {"error": body}


# --------------------------------------------------------------------------- helpers


def _require_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise ToolError(
            "INVALID_ARGUMENT", "{0} must be a string; got {1}.".format(field, type(value).__name__), field
        )
    if not value.strip():
        raise ToolError("INVALID_ARGUMENT", "{0} must not be empty.".format(field), field)
    return value


def _require_clean_text(value, field: str, max_length: int = 200) -> str:
    text = _require_text(value, field).strip()
    if len(text) > max_length:
        raise ToolError(
            "INVALID_ARGUMENT",
            "{0} must be at most {1} characters.".format(field, max_length),
            field,
        )
    return text


def _require_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(
            "INVALID_ARGUMENT", "{0} must be an integer; got {1}.".format(field, type(value).__name__), field
        )
    if minimum is not None and value < minimum:
        raise ToolError("INVALID_ARGUMENT", "{0} must be at least {1}; got {2}.".format(field, minimum, value), field)
    if maximum is not None and value > maximum:
        raise ToolError("INVALID_ARGUMENT", "{0} must be at most {1}; got {2}.".format(field, maximum, value), field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise ToolError(
            "INVALID_ARGUMENT", "{0} must be a JSON boolean; got {1}.".format(field, type(value).__name__), field
        )
    return value


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise ToolError(
            "INVALID_ARGUMENT", "{0} must be a calendar date in YYYY-MM-DD form; got {1!r}.".format(field, value), field
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise ToolError(
            "INVALID_ARGUMENT", "{0} is not a real calendar date: {1!r}.".format(field, value), field
        )


def _parse_timestamp(value, field: str) -> datetime:
    if not isinstance(value, str) or not _TS_RE.match(value.strip()):
        raise ToolError(
            "INVALID_ARGUMENT",
            "{0} must be an ISO 8601 timestamp such as 2026-07-20T14:00:00Z; got {1!r}.".format(field, value),
            field,
        )
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ToolError(
            "INVALID_ARGUMENT", "{0} is not a valid timestamp: {1!r}.".format(field, value), field
        )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_ts(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now(config) -> datetime:
    return _parse_timestamp(config.current_time, "current_time")


def _today(config) -> date:
    return _now(config).astimezone(DENVER).date()


def _money(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError(
            "INVALID_ARGUMENT",
            "{0} must be a JSON number of USD; got {1}.".format(field, type(value).__name__),
            field,
        )
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ToolError("INVALID_ARGUMENT", "{0} must be a finite amount.".format(field), field)
    if amount < 0:
        raise ToolError("INVALID_ARGUMENT", "{0} must not be negative; got {1}.".format(field, value), field)
    if -amount.as_tuple().exponent > 2:
        raise ToolError(
            "INVALID_ARGUMENT", "{0} allows at most two decimal places; got {1}.".format(field, value), field
        )
    return float(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _hours(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolError(
            "INVALID_ARGUMENT",
            "{0} must be a JSON number of decimal hours; got {1}.".format(field, type(value).__name__),
            field,
        )
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ToolError("INVALID_ARGUMENT", "{0} must be a finite number of hours.".format(field), field)
    if amount <= 0 or amount >= 168:
        raise ToolError(
            "INVALID_ARGUMENT",
            "{0} must be greater than 0 and less than 168.0; got {1}.".format(field, value),
            field,
        )
    quarters = amount * 4
    if quarters != quarters.to_integral_value():
        raise ToolError(
            "INVALID_ARGUMENT",
            "{0} must be in 0.25 hour increments; got {1}.".format(field, value),
            field,
        )
    return float(amount)


def _optional_phone(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolError("INVALID_ARGUMENT", "phone must be a string or null.", "phone")
    text = value.strip()
    if not text:
        return None
    digits = sum(1 for char in text if char.isdigit())
    if not _PHONE_RE.match(text) or digits < 7:
        raise ToolError(
            "INVALID_ARGUMENT",
            "phone must be a dialable contact number such as 303-555-0100; got {0!r}.".format(value),
            "phone",
        )
    return text


def _optional_email(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolError("INVALID_ARGUMENT", "email must be a string or null.", "email")
    text = value.strip()
    if not text:
        return None
    if not _EMAIL_RE.match(text):
        raise ToolError(
            "INVALID_ARGUMENT",
            "email must look like name@example.org; got {0!r}.".format(value),
            "email",
        )
    return text


def _page_args(limit, offset):
    return (
        _require_int(limit, "limit", minimum=1, maximum=100),
        _require_int(offset, "offset", minimum=0),
    )


def _page(items, limit: int, offset: int):
    return {"items": items[offset: offset + limit], "total": len(items), "limit": limit, "offset": offset}


def _peek_id(taken_ids, prefix: str, sequence: int, width: int):
    taken = set(taken_ids)
    cursor = sequence
    while True:
        cursor += 1
        candidate = "{0}{1:0{2}d}".format(prefix, cursor, width)
        if candidate not in taken:
            return candidate, cursor


def _age_years(born: date, on: date) -> int:
    return on.year - born.year - ((on.month, on.day) < (born.month, born.day))


def _child_age_eligible(child: "Child", on: date) -> bool:
    born = date.fromisoformat(child.date_of_birth)
    age = _age_years(born, on)
    if age < 13:
        return True
    return bool(child.additional_care_needs) and age < 19


def _family_residency_verified(family: "Family", on: date) -> bool:
    if family.residency_verified_on is None:
        return False
    try:
        verified = date.fromisoformat(family.residency_verified_on)
    except ValueError:
        return False
    return verified <= on


def _entry_limit(config, household_size: int) -> Decimal:
    for row in config.income_guidelines.values():
        if row.program_year == PROGRAM_CODE and row.household_size == household_size:
            return Decimal(str(row.entry_monthly_limit))
    fpg = BASE_FPG_MONTHLY + (household_size - 1) * ADDITIONAL_PERSON_FPG_MONTHLY
    return (fpg * ENTRY_PCT_FPL / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _screening_order_key(screening: "EligibilityScreening"):
    return (_parse_timestamp(screening.screened_at, "screened_at"), screening.screening_id)


def _latest_screening(config, child_id: str):
    candidates = [row for row in config.screenings.values() if row.child_id == child_id]
    if not candidates:
        return None
    return max(candidates, key=_screening_order_key)


def _screening_export_current(config, screening: "EligibilityScreening") -> bool:
    today = _today(config)
    if date.fromisoformat(screening.valid_through) < today:
        return False
    family = config.families.get(screening.family_id)
    child = config.children.get(screening.child_id)
    if family is None or child is None:
        return False
    if child.family_id != family.family_id:
        return False
    if screening.household_size != family.household_size:
        return False
    if screening.residency_verified != _family_residency_verified(family, today):
        return False
    if screening.child_age_eligible != _child_age_eligible(child, today):
        return False
    if screening.child_status_verified != bool(child.citizenship_or_lawful_status_verified):
        return False
    return True


def _resolve_subsidy(config, child_id: str, subsidy_eligible: bool, subsidy_basis: str):
    if subsidy_basis == "NOT_SEEKING":
        if subsidy_eligible:
            raise ToolError(
                "INVALID_SUBSIDY_BASIS",
                "subsidy_basis NOT_SEEKING is only valid with subsidy_eligible false.",
                "subsidy_basis",
            )
        return None
    latest = _latest_screening(config, child_id)
    if latest is None:
        raise ToolError(
            "SCREENING_REQUIRED",
            "No eligibility screening exists for child {0}; record one, or use subsidy_basis NOT_SEEKING with subsidy_eligible false.".format(child_id),
            "subsidy_basis",
        )
    if not _screening_export_current(config, latest):
        raise ToolError(
            "STALE_SCREENING",
            "Latest screening {0} for child {1} is not export-current; record a new screening before using subsidy_basis SCREENING.".format(
                latest.screening_id, child_id
            ),
            "subsidy_basis",
        )
    required = "ELIGIBLE" if subsidy_eligible else "INELIGIBLE"
    if latest.result != required:
        raise ToolError(
            "SCREENING_MISMATCH",
            "Latest screening {0} for child {1} has result {2}; subsidy_eligible {3} requires result {4}.".format(
                latest.screening_id, child_id, latest.result, subsidy_eligible, required
            ),
            "subsidy_basis",
        )
    return latest.screening_id


def _validate_referral_terms(config, values, require_current: bool) -> None:
    start = _parse_date(values.get("authorized_start_date"), "authorized_start_date")
    end = _parse_date(values.get("authorized_end_date"), "authorized_end_date")
    program_start = date.fromisoformat(PROGRAM_START_DATE)
    program_end = date.fromisoformat(PROGRAM_END_DATE)
    if not program_start <= start <= program_end:
        raise ToolError(
            "INVALID_ARGUMENT",
            "authorized_start_date {0} is outside program year {1} ({2} to {3}).".format(
                start.isoformat(), PROGRAM_CODE, PROGRAM_START_DATE, PROGRAM_END_DATE
            ),
            "authorized_start_date",
        )
    if not program_start <= end <= program_end:
        raise ToolError(
            "INVALID_ARGUMENT",
            "authorized_end_date {0} is outside program year {1} ({2} to {3}).".format(
                end.isoformat(), PROGRAM_CODE, PROGRAM_START_DATE, PROGRAM_END_DATE
            ),
            "authorized_end_date",
        )
    if end < start:
        raise ToolError(
            "INVALID_ARGUMENT",
            "authorized_end_date {0} is before authorized_start_date {1}.".format(end.isoformat(), start.isoformat()),
            "authorized_end_date",
        )
    _hours(values.get("authorized_hours_per_week"), "authorized_hours_per_week")
    level = values.get("care_level")
    if level not in CARE_LEVELS:
        raise ToolError(
            "INVALID_ARGUMENT",
            "care_level must be one of {0}; got {1!r}.".format(", ".join(CARE_LEVELS), level),
            "care_level",
        )
    if not require_current:
        return
    family = config.families.get(values.get("family_id") or "")
    if family is None:
        raise ToolError(
            "NOT_FOUND",
            "No family {0} exists; create it with create_family or use list_families.".format(values.get("family_id")),
            "family_id",
        )
    child = config.children.get(values.get("child_id") or "")
    if child is None:
        raise ToolError(
            "NOT_FOUND",
            "No child {0} exists; create it with create_child or use list_children.".format(values.get("child_id")),
            "child_id",
        )
    if child.family_id != family.family_id:
        raise ToolError(
            "CHILD_FAMILY_MISMATCH",
            "Child {0} belongs to family {1}, not {2}.".format(child.child_id, child.family_id, family.family_id),
            "child_id",
        )
    if not child.active:
        raise ToolError(
            "CHILD_INACTIVE",
            "Child {0} is not active; an ACTIVE referral needs an active child record.".format(child.child_id),
            "child_id",
        )
    site = config.provider_sites.get(values.get("provider_site_id") or "")
    if site is None:
        raise ToolError(
            "NOT_FOUND",
            "No provider site {0} in the directory; list_provider_sites shows the sites available.".format(
                values.get("provider_site_id")
            ),
            "provider_site_id",
        )
    if site.directory_status != "ACTIVE":
        raise ToolError(
            "PROVIDER_INACTIVE",
            "Provider site {0} has directory_status {1}; only ACTIVE sites can be referred.".format(
                site.provider_site_id, site.directory_status
            ),
            "provider_site_id",
        )
    if level not in site.care_levels_served:
        raise ToolError(
            "CARE_LEVEL_NOT_SERVED",
            "Provider site {0} serves {1}; it does not serve {2}.".format(
                site.provider_site_id, ", ".join(site.care_levels_served) or "no care levels", level
            ),
            "care_level",
        )


def _get_family(config, family_id):
    key = _require_text(family_id, "family_id")
    family = config.families.get(key)
    if family is None:
        raise ToolError(
            "NOT_FOUND", "No family {0} exists; list_families shows the family IDs available.".format(key), "family_id"
        )
    return family


def _get_child(config, child_id):
    key = _require_text(child_id, "child_id")
    child = config.children.get(key)
    if child is None:
        raise ToolError(
            "NOT_FOUND", "No child {0} exists; list_children shows the child IDs available.".format(key), "child_id"
        )
    return child


def _get_referral(config, referral_id, referral_version):
    rid = _require_text(referral_id, "referral_id")
    version = _require_int(referral_version, "referral_version", minimum=1)
    referral = config.referrals.get("{0}:v{1}".format(rid, version))
    if referral is None:
        raise ToolError(
            "NOT_FOUND",
            "No referral version {0} v{1} is held; list_enrollment_referrals shows the versions available.".format(rid, version),
            "referral_version",
        )
    return referral


def _sent_versions(config, referral_id: str):
    return [
        row
        for row in config.referrals.values()
        if row.referral_id == referral_id and row.issued_at is not None
    ]


def _unsent_versions(config, referral_id: str):
    return [
        row
        for row in config.referrals.values()
        if row.referral_id == referral_id and row.issued_at is None
    ]


def _current_sent_version(config, referral_id: str):
    sent = _sent_versions(config, referral_id)
    if not sent:
        return None
    return max(sent, key=lambda row: row.referral_version)


# --------------------------------------------------------------------------- models


class Family(BaseModel):
    family_id: str = Field(description="Stable business key FAM-2026-NNNN, e.g. FAM-2026-1187.")
    primary_caretaker_name: str = Field(description="Pseudonymous display name of the adult with physical custody.")
    county_code: Literal["JUNIPER-CO"] = Field(
        default=COUNTY_CODE, description="County of residence; only JUNIPER-CO is accepted."
    )
    household_size: int = Field(ge=1, description="CCCAP household count: caretakers, children under 18 and under-19 high-school students.")
    phone: Optional[str] = Field(default=None, description="Local contact phone, or null when unknown.")
    email: Optional[str] = Field(default=None, description="Local contact email, or null when unknown.")
    residency_verified_on: Optional[str] = Field(
        default=None, description="America/Denver date Juniper County residence was verified; null until verified."
    )


class Child(BaseModel):
    child_id: str = Field(description="Stable business key CHD-2026-NNNN, e.g. CHD-2026-3345.")
    family_id: str = Field(description="Owning family business key.")
    date_of_birth: str = Field(description="America/Denver date of birth, YYYY-MM-DD, not in the future.")
    care_level: Literal["INFANT", "TODDLER", "PRESCHOOL"] = Field(
        description="Requested service level; a service selection, not a legal age-band conversion."
    )
    citizenship_or_lawful_status_verified: bool = Field(
        default=False, description="True when the child's citizenship or lawful status is verified."
    )
    additional_care_needs: bool = Field(
        default=False, description="True when verified additional care needs exist; supports age eligibility from 13 to 18."
    )
    active: bool = Field(default=True, description="Local active flag; ACTIVE referrals require an active child.")


class EligibilityScreening(BaseModel):
    screening_id: str = Field(description="Local screening key SCR-2026-NNNN.")
    family_id: str = Field(description="Family screened at this point in time.")
    child_id: str = Field(description="Child screened at this point in time.")
    screened_at: str = Field(description="ISO 8601 UTC timestamp when the screening was recorded.")
    income_period_start: str = Field(description="America/Denver first date of the income lookback.")
    income_period_end: str = Field(description="America/Denver last date of the income lookback; never after the current Denver date.")
    household_size: int = Field(ge=1, description="Snapshot of Family.household_size at screening.")
    gross_monthly_income: float = Field(ge=0, description="USD gross monthly income, two decimals.")
    countable_monthly_income: float = Field(ge=0, description="USD countable monthly income, two decimals; compared to the entry limit.")
    asset_attestation: bool = Field(description="True when household attested assets at or below USD 1,000,000.")
    residency_verified: bool = Field(description="Derived from Family.residency_verified_on being non-null and not future.")
    physical_custody: bool = Field(description="True when physical custody during the requested care period is verified.")
    eligible_activity: Literal[
        "EMPLOYMENT", "SELF_EMPLOYMENT", "JOB_SEARCH", "TRAINING", "BASIC_EDUCATION", "POST_SECONDARY"
    ] = Field(description="CCCAP eligible-activity code.")
    nontraditional_care_requested: bool = Field(description="True when weekend, evening or overnight care is requested.")
    activity_schedule_verified: bool = Field(description="True when the activity schedule is verified; required for ELIGIBLE when nontraditional care is requested.")
    child_age_eligible: bool = Field(description="Derived: under 13, or under 19 with additional care needs.")
    child_status_verified: bool = Field(description="Derived from Child.citizenship_or_lawful_status_verified.")
    result: Literal["ELIGIBLE", "INELIGIBLE"] = Field(description="Local screening result, not a county determination.")
    valid_through: str = Field(description="Inclusive America/Denver date 30 days after the screened Denver date.")


class ProviderSite(BaseModel):
    provider_site_id: str = Field(description="Shared provider site identifier, e.g. MGEL-0142.")
    provider_name: str = Field(description="Provider display name.")
    county_code: Literal["JUNIPER-CO"] = Field(default=COUNTY_CODE, description="County code of the site.")
    care_levels_served: List[Literal["INFANT", "TODDLER", "PRESCHOOL"]] = Field(
        default_factory=list, description="Care-level codes the local directory says the site serves."
    )
    directory_status: Literal["ACTIVE", "INACTIVE"] = Field(
        default="ACTIVE", description="Local directory status; only ACTIVE sites can receive ACTIVE referrals."
    )


class ProgramYear(BaseModel):
    program_code: str = Field(default=PROGRAM_CODE, description="Program code, JCC-2026-27.")
    start_date: str = Field(default=PROGRAM_START_DATE, description="Program-year first date, 2026-07-01.")
    end_date: str = Field(default=PROGRAM_END_DATE, description="Program-year last date, 2027-06-30.")
    time_zone: str = Field(default=TIME_ZONE_NAME, description="IANA time zone used for calendar dates and boundaries.")


class IncomeGuideline(BaseModel):
    program_year: str = Field(default=PROGRAM_CODE, description="Program year these guideline amounts belong to.")
    household_size: int = Field(ge=1, description="Household size for this row.")
    fpg_100_monthly: float = Field(ge=0, description="100 percent federal poverty guideline monthly amount in USD.")
    entry_pct_fpl: float = Field(ge=0, description="Local entry percentage of the federal poverty guideline.")
    entry_monthly_limit: float = Field(ge=0, description="Monthly countable-income entry limit in USD, rounded half-up to cents.")


class EligibleActivity(BaseModel):
    code: Literal[
        "EMPLOYMENT", "SELF_EMPLOYMENT", "JOB_SEARCH", "TRAINING", "BASIC_EDUCATION", "POST_SECONDARY"
    ] = Field(description="CCCAP eligible-activity code.")
    meaning: str = Field(description="Human-readable meaning of the activity code.")


class EnrollmentReferral(BaseModel):
    record_key: str = Field(description="Local composite key '{referral_id}:v{referral_version}' and mapping key.")
    referral_id: str = Field(description="Business referral key REF-2026-NNNN shared with the center.")
    referral_version: int = Field(ge=1, description="Integer version; the highest sent version of a referral_id is current.")
    family_id: str = Field(description="Family business key from the network's Family record.")
    child_id: str = Field(description="Child business key from the network's Child record.")
    provider_site_id: str = Field(description="Provider site identifier from the local directory.")
    authorized_start_date: str = Field(description="America/Denver proposed care start date inside JCC-2026-27.")
    authorized_end_date: str = Field(description="America/Denver proposed care end date inside JCC-2026-27.")
    care_level: Literal["INFANT", "TODDLER", "PRESCHOOL"] = Field(description="Requested service level.")
    authorized_hours_per_week: float = Field(gt=0, lt=168, description="Decimal hours per week in 0.25 increments.")
    subsidy_eligible: bool = Field(description="Network screening flag, not a county eligibility determination.")
    referral_status: Literal["ACTIVE", "WITHDRAWN"] = Field(description="ACTIVE or WITHDRAWN; WITHDRAWN is terminal for the referral_id.")
    issued_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null while the version is an unsent draft.")
    screening_id: Optional[str] = Field(default=None, description="Local link to the supporting screening; null when the basis is NOT_SEEKING.")
    subsidy_basis: Literal["SCREENING", "NOT_SEEKING"] = Field(
        default="NOT_SEEKING", description="SCREENING when screening evidence supports the flag, NOT_SEEKING when the family declined screening."
    )


class EnrollmentConfirmationReceipt(BaseModel):
    receipt_id: str = Field(description="Local receipt key RCPT-NNNNNN.")
    referral_id: str = Field(description="Wire referral_id preserved verbatim.")
    referral_version: int = Field(ge=1, description="Wire referral_version preserved verbatim.")
    provider_site_id: str = Field(description="Wire provider_site_id preserved verbatim.")
    child_id: str = Field(description="Wire child_id preserved verbatim.")
    enrollment_status: Literal["ENROLLED", "WAITLISTED", "DECLINED"] = Field(description="Wire enrollment_status preserved verbatim.")
    enrollment_date: str = Field(description="Wire America/Denver enrollment date preserved verbatim.")
    confirmed_at: str = Field(description="Wire ISO 8601 UTC confirmation timestamp preserved verbatim.")
    received_at: str = Field(description="Local ISO 8601 UTC receipt timestamp used for tie-breaking and audit.")


# --------------------------------------------------------------------------- seed data


def _seed_families() -> Dict[str, Family]:
    family = Family(
        family_id="FAM-2026-1187",
        primary_caretaker_name="Rivera, A.",
        county_code=COUNTY_CODE,
        household_size=4,
        phone=None,
        email=None,
        residency_verified_on=None,
    )
    return {family.family_id: family}


def _seed_children() -> Dict[str, Child]:
    child = Child(
        child_id="CHD-2026-3345",
        family_id="FAM-2026-1187",
        date_of_birth="2022-04-15",
        care_level="PRESCHOOL",
        citizenship_or_lawful_status_verified=True,
        additional_care_needs=False,
        active=True,
    )
    return {child.child_id: child}


def _seed_provider_sites() -> Dict[str, ProviderSite]:
    site = ProviderSite(
        provider_site_id="MGEL-0142",
        provider_name="Maple Grove Early Learning",
        county_code=COUNTY_CODE,
        care_levels_served=["INFANT", "TODDLER", "PRESCHOOL"],
        directory_status="ACTIVE",
    )
    return {site.provider_site_id: site}


def _seed_program_years() -> Dict[str, ProgramYear]:
    year = ProgramYear()
    return {year.program_code: year}


def _seed_income_guidelines() -> Dict[str, IncomeGuideline]:
    seeded = {}
    for size, fpg in ((1, 1330.0), (4, 2750.0), (8, 4643.333333)):
        limit = (Decimal(str(fpg)) * ENTRY_PCT_FPL / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        row = IncomeGuideline(
            program_year=PROGRAM_CODE,
            household_size=size,
            fpg_100_monthly=fpg,
            entry_pct_fpl=float(ENTRY_PCT_FPL),
            entry_monthly_limit=float(limit),
        )
        seeded["{0}:{1}".format(PROGRAM_CODE, size)] = row
    return seeded


def _seed_eligible_activities() -> Dict[str, EligibleActivity]:
    return {
        code: EligibleActivity(code=code, meaning=meaning)
        for code, meaning in _ACTIVITY_MEANINGS.items()
    }


def _seed_referrals() -> Dict[str, EnrollmentReferral]:
    referral = EnrollmentReferral(
        record_key="REF-2026-0042:v1",
        referral_id="REF-2026-0042",
        referral_version=1,
        family_id="FAM-2026-1187",
        child_id="CHD-2026-3345",
        provider_site_id="MGEL-0142",
        authorized_start_date="2026-08-03",
        authorized_end_date=PROGRAM_END_DATE,
        care_level="PRESCHOOL",
        authorized_hours_per_week=40.0,
        subsidy_eligible=False,
        referral_status="ACTIVE",
        issued_at=None,
        screening_id=None,
        subsidy_basis="NOT_SEEKING",
    )
    return {referral.record_key: referral}


class MainModel(BaseModel):
    current_time: str = Field(
        default=INITIAL_TIME, description="Simulator clock in ISO 8601 UTC; all timestamps and Denver dates derive from it."
    )
    families: Dict[str, Family] = Field(default_factory=_seed_families, description="Family records keyed by family_id.")
    children: Dict[str, Child] = Field(default_factory=_seed_children, description="Child records keyed by child_id.")
    screenings: Dict[str, EligibilityScreening] = Field(
        default_factory=dict, description="Eligibility screening evidence keyed by screening_id."
    )
    provider_sites: Dict[str, ProviderSite] = Field(
        default_factory=_seed_provider_sites, description="Local provider directory keyed by provider_site_id."
    )
    program_years: Dict[str, ProgramYear] = Field(
        default_factory=_seed_program_years, description="Program-year reference rows keyed by program_code."
    )
    income_guidelines: Dict[str, IncomeGuideline] = Field(
        default_factory=_seed_income_guidelines, description="Income screening thresholds keyed by program_year:household_size."
    )
    eligible_activities: Dict[str, EligibleActivity] = Field(
        default_factory=_seed_eligible_activities, description="CCCAP eligible activities keyed by code."
    )
    referrals: Dict[str, EnrollmentReferral] = Field(
        default_factory=_seed_referrals, description="All referral versions keyed by '{referral_id}:v{referral_version}'."
    )
    receipts: Dict[str, EnrollmentConfirmationReceipt] = Field(
        default_factory=dict, description="Received enrollment confirmations keyed by receipt_id."
    )
    family_seq: int = Field(default=1187, ge=0, description="Last issued FAM-2026-NNNN number.")
    child_seq: int = Field(default=3345, ge=0, description="Last issued CHD-2026-NNNN number.")
    screening_seq: int = Field(default=0, ge=0, description="Last issued SCR-2026-NNNN number.")
    referral_seq: int = Field(default=42, ge=0, description="Last issued REF-2026-NNNN number; never reused.")
    receipt_seq: int = Field(default=0, ge=0, description="Last issued RCPT-NNNNNN number.")


DATABASE_SCHEMA = [
    Family,
    Child,
    EligibilityScreening,
    ProviderSite,
    ProgramYear,
    IncomeGuideline,
    EligibleActivity,
    EnrollmentReferral,
    EnrollmentConfirmationReceipt,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/families",
        "/children",
        "/screenings",
        "/provider_sites",
        "/program_years",
        "/income_guidelines",
        "/eligible_activities",
        "/referrals",
    ],
    "advance": ["/receipts"],
    "protected": [
        "/families/*/family_id",
        "/children/*/child_id",
        "/screenings/*/screening_id",
        "/referrals/*/referral_id",
        "/referrals/*/referral_version",
        "/referrals/*/record_key",
        "/receipts/*/receipt_id",
    ],
    "collections": {
        "/families": {"key": "family_id", "counter": "/family_seq", "counter_prefix": "FAM-2026-", "counter_offset": 0},
        "/children": {"key": "child_id", "counter": "/child_seq", "counter_prefix": "CHD-2026-", "counter_offset": 0},
        "/screenings": {"key": "screening_id", "counter": "/screening_seq", "counter_prefix": "SCR-2026-", "counter_offset": 0},
        "/referrals": {"key": "record_key"},
        "/receipts": {"key": "receipt_id", "counter": "/receipt_seq", "counter_prefix": "RCPT-", "counter_offset": 0},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for Seed/Advance writes; never mutates its inputs."""
    if mode not in ("seed", "advance"):
        raise ValueError("unknown authoring mode {0!r}; expected 'seed' or 'advance'".format(mode))
    previous = MainModel(**before) if before else MainModel()
    current = MainModel(**after)

    for key, family in current.families.items():
        if key != family.family_id:
            raise ValueError(
                "/families/{0}: stored under {0} but family_id is {1}; the mapping key must equal family_id".format(
                    key, family.family_id
                )
            )
    for key, child in current.children.items():
        if key != child.child_id:
            raise ValueError(
                "/children/{0}: stored under {0} but child_id is {1}; the mapping key must equal child_id".format(
                    key, child.child_id
                )
            )
        if child.family_id not in current.families:
            raise ValueError(
                "child {0}: family_id {1} does not exist; add the family row or use an existing family_id".format(
                    child.child_id, child.family_id
                )
            )
    for key, screening in current.screenings.items():
        if key != screening.screening_id:
            raise ValueError(
                "/screenings/{0}: mapping key must equal screening_id {1}".format(key, screening.screening_id)
            )
        if screening.family_id not in current.families:
            raise ValueError(
                "screening {0}: family_id {1} does not exist".format(screening.screening_id, screening.family_id)
            )
        child = current.children.get(screening.child_id)
        if child is None:
            raise ValueError(
                "screening {0}: child_id {1} does not exist".format(screening.screening_id, screening.child_id)
            )
        if child.family_id != screening.family_id:
            raise ValueError(
                "screening {0}: child {1} belongs to family {2}, not {3}; accepted values are the child's own family_id".format(
                    screening.screening_id, child.child_id, child.family_id, screening.family_id
                )
            )
    for key, receipt in current.receipts.items():
        if key != receipt.receipt_id:
            raise ValueError("/receipts/{0}: mapping key must equal receipt_id {1}".format(key, receipt.receipt_id))
        named = current.referrals.get("{0}:v{1}".format(receipt.referral_id, receipt.referral_version))
        if named is None:
            raise ValueError(
                "receipt {0}: referral {1} v{2} is not held; a confirmation must name a held referral version".format(
                    receipt.receipt_id, receipt.referral_id, receipt.referral_version
                )
            )
        if named.issued_at is None:
            raise ValueError(
                "receipt {0}: referral {1} v{2} has no issued_at; a confirmation can only name an exported version".format(
                    receipt.receipt_id, receipt.referral_id, receipt.referral_version
                )
            )
        if receipt.child_id != named.child_id or receipt.provider_site_id != named.provider_site_id:
            raise ValueError(
                "receipt {0}: child_id/provider_site_id {1}/{2} must equal the named referral version's {3}/{4}".format(
                    receipt.receipt_id,
                    receipt.child_id,
                    receipt.provider_site_id,
                    named.child_id,
                    named.provider_site_id,
                )
            )

    identities: Dict[str, List[tuple]] = {}
    for key, referral in current.referrals.items():
        expected = "{0}:v{1}".format(referral.referral_id, referral.referral_version)
        if referral.record_key != expected or key != expected:
            raise ValueError(
                "/referrals/{0}: record_key must be '{1}' and also the mapping key; got {2}".format(
                    key, expected, referral.record_key
                )
            )
        if referral.family_id not in current.families:
            raise ValueError(
                "referral {0} v{1}: family_id {2} does not exist".format(
                    referral.referral_id, referral.referral_version, referral.family_id
                )
            )
        if referral.child_id not in current.children:
            raise ValueError(
                "referral {0} v{1}: child_id {2} does not exist".format(
                    referral.referral_id, referral.referral_version, referral.child_id
                )
            )
        if referral.provider_site_id not in current.provider_sites:
            raise ValueError(
                "referral {0} v{1}: provider_site_id {2} is not in the directory".format(
                    referral.referral_id, referral.referral_version, referral.provider_site_id
                )
            )
        if referral.subsidy_basis == "NOT_SEEKING" and (referral.subsidy_eligible or referral.screening_id is not None):
            raise ValueError(
                "referral {0} v{1}: subsidy_basis NOT_SEEKING requires subsidy_eligible false and screening_id null".format(
                    referral.referral_id, referral.referral_version
                )
            )
        if referral.subsidy_basis == "SCREENING" and referral.screening_id is None:
            raise ValueError(
                "referral {0} v{1}: subsidy_basis SCREENING requires a screening_id".format(
                    referral.referral_id, referral.referral_version
                )
            )
        if referral.screening_id is not None:
            screening = current.screenings.get(referral.screening_id)
            if screening is None:
                raise ValueError(
                    "referral {0} v{1}: screening_id {2} does not exist".format(
                        referral.referral_id, referral.referral_version, referral.screening_id
                    )
                )
            if screening.child_id != referral.child_id:
                raise ValueError(
                    "referral {0} v{1}: screening {2} screens child {3}, not {4}".format(
                        referral.referral_id,
                        referral.referral_version,
                        screening.screening_id,
                        screening.child_id,
                        referral.child_id,
                    )
                )
        identities.setdefault(referral.referral_id, []).append(
            (referral.family_id, referral.child_id, referral.provider_site_id)
        )

    for referral_id, identity_rows in identities.items():
        distinct = sorted(set(identity_rows))
        if len(distinct) > 1:
            raise ValueError(
                "referral {0}: versions disagree on identity {1}; a changed child, family link or provider site needs a new referral_id".format(
                    referral_id, distinct
                )
            )
        versions = [row for row in current.referrals.values() if row.referral_id == referral_id]
        withdrawn = [row for row in versions if row.issued_at is not None and row.referral_status == "WITHDRAWN"]
        if withdrawn:
            terminal = max(withdrawn, key=lambda row: row.referral_version)
            later = sorted(
                row.referral_version
                for row in versions
                if row.issued_at is not None and row.referral_version > terminal.referral_version
            )
            if later:
                raise ValueError(
                    "referral {0}: WITHDRAWN version {1} is terminal, but sent version(s) {2} exist; use a new referral_id".format(
                        referral_id, terminal.referral_version, later
                    )
                )

    for key, frozen in previous.referrals.items():
        if frozen.issued_at is None:
            continue
        stored = current.referrals.get(key)
        if stored is None:
            raise ValueError(
                "referral {0} v{1}: already sent at {2} and cannot be deleted".format(
                    frozen.referral_id, frozen.referral_version, frozen.issued_at
                )
            )
        if stored.model_dump() != frozen.model_dump():
            raise ValueError(
                "referral {0} v{1}: already sent at {2}; a correction must be a new version, not an edit".format(
                    frozen.referral_id, frozen.referral_version, frozen.issued_at
                )
            )
    for key, received in previous.receipts.items():
        stored = current.receipts.get(key)
        if stored is None or stored.model_dump() != received.model_dump():
            raise ValueError(
                "receipt {0}: already received at {1} and cannot be changed or removed".format(
                    received.receipt_id, received.received_at
                )
            )


def advance(state: dict, new_time: str) -> dict:
    """Move the simulator clock forward; no referral state changes with time alone."""
    config = MainModel(**state)
    target = _parse_timestamp(new_time, "new_time")
    if target < _now(config):
        raise ValueError("new_time {0} is earlier than current_time {1}".format(new_time, config.current_time))
    updated = config.model_dump()
    updated["current_time"] = new_time
    return updated


# --------------------------------------------------------------------------- serializers


def _family_out(family: Family):
    return {
        "family_id": family.family_id,
        "primary_caretaker_name": family.primary_caretaker_name,
        "county_code": family.county_code,
        "household_size": family.household_size,
        "phone": family.phone,
        "email": family.email,
        "residency_verified_on": family.residency_verified_on,
    }


def _child_out(child: Child):
    return {
        "child_id": child.child_id,
        "family_id": child.family_id,
        "date_of_birth": child.date_of_birth,
        "care_level": child.care_level,
        "citizenship_or_lawful_status_verified": child.citizenship_or_lawful_status_verified,
        "additional_care_needs": child.additional_care_needs,
        "active": child.active,
    }


def _screening_out(screening: EligibilityScreening):
    return {
        "screening_id": screening.screening_id,
        "family_id": screening.family_id,
        "child_id": screening.child_id,
        "screened_at": screening.screened_at,
        "income_period_start": screening.income_period_start,
        "income_period_end": screening.income_period_end,
        "household_size": screening.household_size,
        "gross_monthly_income": screening.gross_monthly_income,
        "countable_monthly_income": screening.countable_monthly_income,
        "asset_attestation": screening.asset_attestation,
        "residency_verified": screening.residency_verified,
        "physical_custody": screening.physical_custody,
        "eligible_activity": screening.eligible_activity,
        "nontraditional_care_requested": screening.nontraditional_care_requested,
        "activity_schedule_verified": screening.activity_schedule_verified,
        "child_age_eligible": screening.child_age_eligible,
        "child_status_verified": screening.child_status_verified,
        "result": screening.result,
        "valid_through": screening.valid_through,
    }


def _provider_out(site: ProviderSite):
    return {
        "provider_site_id": site.provider_site_id,
        "provider_name": site.provider_name,
        "county_code": site.county_code,
        "care_levels_served": list(site.care_levels_served),
        "directory_status": site.directory_status,
    }


def _referral_out(referral: EnrollmentReferral):
    return {
        "referral_id": referral.referral_id,
        "referral_version": referral.referral_version,
        "family_id": referral.family_id,
        "child_id": referral.child_id,
        "provider_site_id": referral.provider_site_id,
        "authorized_start_date": referral.authorized_start_date,
        "authorized_end_date": referral.authorized_end_date,
        "care_level": referral.care_level,
        "authorized_hours_per_week": referral.authorized_hours_per_week,
        "subsidy_eligible": referral.subsidy_eligible,
        "referral_status": referral.referral_status,
        "issued_at": referral.issued_at,
        "screening_id": referral.screening_id,
        "subsidy_basis": referral.subsidy_basis,
    }


def _wire_out(referral: EnrollmentReferral):
    return {
        "referral_id": referral.referral_id,
        "referral_version": referral.referral_version,
        "family_id": referral.family_id,
        "child_id": referral.child_id,
        "provider_site_id": referral.provider_site_id,
        "authorized_start_date": referral.authorized_start_date,
        "authorized_end_date": referral.authorized_end_date,
        "care_level": referral.care_level,
        "authorized_hours_per_week": referral.authorized_hours_per_week,
        "subsidy_eligible": referral.subsidy_eligible,
        "referral_status": referral.referral_status,
        "issued_at": referral.issued_at,
    }


def _receipt_out(receipt: EnrollmentConfirmationReceipt):
    return {
        "receipt_id": receipt.receipt_id,
        "referral_id": receipt.referral_id,
        "referral_version": receipt.referral_version,
        "provider_site_id": receipt.provider_site_id,
        "child_id": receipt.child_id,
        "enrollment_status": receipt.enrollment_status,
        "enrollment_date": receipt.enrollment_date,
        "confirmed_at": receipt.confirmed_at,
        "received_at": receipt.received_at,
    }


# --------------------------------------------------------------------------- tools


class JuniperChildCareNetwork:
    """Intake-and-referral coordinator console for Juniper County's 2026-27 early-childhood network."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- family and child intake -------------------------------------------------

    @tool
    def create_family(
        self,
        primary_caretaker_name: str,
        county_code: str,
        household_size: int,
        phone: Optional[str] = None,
        email: Optional[str] = None,
    ):
        """Creates a local Juniper County family record that children, screenings and referrals reference.

        Args:
            primary_caretaker_name: Pseudonymous display name of the adult with physical custody.
            county_code: County of residence; only JUNIPER-CO is accepted.
            household_size: CCCAP household count, an integer of at least 1.
            phone: Optional dialable contact phone such as 303-555-0100; null when unknown.
            email: Optional contact email such as name@example.org; null when unknown.

        Returns:
            The created family with its generated FAM-2026-NNNN family_id, county JUNIPER-CO and
            residency_verified_on null; no referral or wire is produced.
        """
        try:
            config = self.config
            name = _require_clean_text(primary_caretaker_name, "primary_caretaker_name")
            if not isinstance(county_code, str) or county_code.strip() != COUNTY_CODE:
                raise ToolError(
                    "UNSUPPORTED_COUNTY",
                    "county_code must be {0} (Juniper County, Colorado); got {1!r}.".format(COUNTY_CODE, county_code),
                    "county_code",
                )
            size = _require_int(household_size, "household_size", minimum=1)
            phone_value = _optional_phone(phone)
            email_value = _optional_email(email)
            family_id, cursor = _peek_id(
                [row.family_id for row in config.families.values()], "FAM-2026-", config.family_seq, 4
            )
            family = Family(
                family_id=family_id,
                primary_caretaker_name=name,
                county_code=COUNTY_CODE,
                household_size=size,
                phone=phone_value,
                email=email_value,
                residency_verified_on=None,
            )
            config.families[family.family_id] = family
            config.family_seq = cursor
            return _family_out(family)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def update_family(
        self,
        family_id: str,
        primary_caretaker_name: Optional[str] = None,
        household_size: Optional[int] = None,
        phone: Optional[str] = None,
        email: Optional[str] = None,
        residency_verified_on: Optional[str] = None,
    ):
        """Corrects an existing family's caretaker name, household size, contacts or residency verification.

        Omitted arguments are left unchanged. For phone, email and residency_verified_on, pass an
        empty string to clear the stored value. A changed household size or residency makes earlier
        screenings stale for export until the child is re-screened; sent referrals are never edited.

        Args:
            family_id: Family business key from create_family or list_families.
            primary_caretaker_name: New pseudonymous caretaker name; omit to keep unchanged.
            household_size: New CCCAP household count, at least 1; omit to keep unchanged.
            phone: New contact phone, "" to clear; omit to keep unchanged.
            email: New contact email, "" to clear; omit to keep unchanged.
            residency_verified_on: America/Denver verification date YYYY-MM-DD not after today, "" to clear; omit to keep unchanged.

        Returns:
            The updated family record with every retained field; no referral or wire is produced.
        """
        try:
            config = self.config
            family = _get_family(config, family_id)
            updates = family.model_dump()
            if primary_caretaker_name is not None:
                updates["primary_caretaker_name"] = _require_clean_text(
                    primary_caretaker_name, "primary_caretaker_name"
                )
            if household_size is not None:
                updates["household_size"] = _require_int(household_size, "household_size", minimum=1)
            if phone is not None:
                updates["phone"] = _optional_phone(phone)
            if email is not None:
                updates["email"] = _optional_email(email)
            if residency_verified_on is not None:
                if isinstance(residency_verified_on, str) and not residency_verified_on.strip():
                    updates["residency_verified_on"] = None
                else:
                    verified = _parse_date(residency_verified_on, "residency_verified_on")
                    if verified > _today(config):
                        raise ToolError(
                            "INVALID_ARGUMENT",
                            "residency_verified_on {0} is after the current Denver date; verification cannot be dated in the future.".format(
                                verified.isoformat()
                            ),
                            "residency_verified_on",
                        )
                    updates["residency_verified_on"] = verified.isoformat()
            updated = Family.model_validate(updates)
            config.families[updated.family_id] = updated
            return _family_out(updated)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def create_child(
        self,
        family_id: str,
        date_of_birth: str,
        care_level: str,
        citizenship_or_lawful_status_verified: bool,
        additional_care_needs: bool,
        active: bool = True,
    ):
        """Creates a local child record linked to an existing family so screening and referral drafting can use it.

        Args:
            family_id: Owning family business key from create_family or list_families.
            date_of_birth: America/Denver date of birth YYYY-MM-DD, not in the future.
            care_level: Service selection, one of INFANT, TODDLER, PRESCHOOL.
            citizenship_or_lawful_status_verified: True when citizenship or lawful status is verified.
            additional_care_needs: True when verified additional care needs exist.
            active: Local active flag; defaults to true.

        Returns:
            The created child with its generated CHD-2026-NNNN child_id and retained fields; no referral or wire is produced.
        """
        try:
            config = self.config
            family = _get_family(config, family_id)
            born = _parse_date(date_of_birth, "date_of_birth")
            if born > _today(config):
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "date_of_birth {0} is after the current Denver date.".format(born.isoformat()),
                    "date_of_birth",
                )
            if not isinstance(care_level, str) or care_level not in CARE_LEVELS:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "care_level must be one of {0}; got {1!r}.".format(", ".join(CARE_LEVELS), care_level),
                    "care_level",
                )
            citizen = _require_bool(citizenship_or_lawful_status_verified, "citizenship_or_lawful_status_verified")
            needs = _require_bool(additional_care_needs, "additional_care_needs")
            is_active = _require_bool(active, "active")
            child_id, cursor = _peek_id(
                [row.child_id for row in config.children.values()], "CHD-2026-", config.child_seq, 4
            )
            child = Child(
                child_id=child_id,
                family_id=family.family_id,
                date_of_birth=born.isoformat(),
                care_level=care_level,
                citizenship_or_lawful_status_verified=citizen,
                additional_care_needs=needs,
                active=is_active,
            )
            config.children[child.child_id] = child
            config.child_seq = cursor
            return _child_out(child)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def update_child(
        self,
        child_id: str,
        family_id: Optional[str] = None,
        date_of_birth: Optional[str] = None,
        care_level: Optional[str] = None,
        citizenship_or_lawful_status_verified: Optional[bool] = None,
        additional_care_needs: Optional[bool] = None,
        active: Optional[bool] = None,
    ):
        """Corrects an existing child's family link, birth date, care level, status evidence or active flag.

        Omitted arguments are left unchanged. A changed family link, birth date, citizenship status or
        additional-care-needs flag makes prior screenings stale for export until the child is
        re-screened; sent referrals are never edited.

        Args:
            child_id: Child business key from create_child or list_children.
            family_id: New owning family business key; omit to keep unchanged.
            date_of_birth: New America/Denver birth date YYYY-MM-DD, not in the future; omit to keep unchanged.
            care_level: New service level, one of INFANT, TODDLER, PRESCHOOL; omit to keep unchanged.
            citizenship_or_lawful_status_verified: New verification flag; omit to keep unchanged.
            additional_care_needs: New additional-care-needs flag; omit to keep unchanged.
            active: New local active flag; omit to keep unchanged.

        Returns:
            The updated child record with every retained field; no referral or wire is produced.
        """
        try:
            config = self.config
            child = _get_child(config, child_id)
            updates = child.model_dump()
            if family_id is not None:
                updates["family_id"] = _get_family(config, family_id).family_id
            if date_of_birth is not None:
                born = _parse_date(date_of_birth, "date_of_birth")
                if born > _today(config):
                    raise ToolError(
                        "INVALID_ARGUMENT",
                        "date_of_birth {0} is after the current Denver date.".format(born.isoformat()),
                        "date_of_birth",
                    )
                updates["date_of_birth"] = born.isoformat()
            if care_level is not None:
                if not isinstance(care_level, str) or care_level not in CARE_LEVELS:
                    raise ToolError(
                        "INVALID_ARGUMENT",
                        "care_level must be one of {0}; got {1!r}.".format(", ".join(CARE_LEVELS), care_level),
                        "care_level",
                    )
                updates["care_level"] = care_level
            if citizenship_or_lawful_status_verified is not None:
                updates["citizenship_or_lawful_status_verified"] = _require_bool(
                    citizenship_or_lawful_status_verified, "citizenship_or_lawful_status_verified"
                )
            if additional_care_needs is not None:
                updates["additional_care_needs"] = _require_bool(additional_care_needs, "additional_care_needs")
            if active is not None:
                updates["active"] = _require_bool(active, "active")
            updated = Child.model_validate(updates)
            config.children[updated.child_id] = updated
            return _child_out(updated)
        except ToolError as exc:
            return _error_envelope(exc)

    # -- eligibility screening --------------------------------------------------

    @tool
    def record_eligibility_screening(
        self,
        family_id: str,
        child_id: str,
        income_period_start: str,
        income_period_end: str,
        gross_monthly_income: float,
        countable_monthly_income: float,
        asset_attestation: bool,
        physical_custody_verified: bool,
        eligible_activity: str,
        nontraditional_care_requested: bool,
        activity_schedule_verified: bool,
    ):
        """Records point-in-time CCCAP screening evidence for a child; unmet criteria yield INELIGIBLE, not a refusal.

        Args:
            family_id: Family business key from create_family or list_families.
            child_id: Child business key that must belong to family_id.
            income_period_start: America/Denver first date of the income lookback YYYY-MM-DD.
            income_period_end: America/Denver last date of the lookback, not after today and at most 30 days after the start.
            gross_monthly_income: USD gross monthly income, at least 0 with at most two decimals.
            countable_monthly_income: USD countable monthly income, at least 0 with at most two decimals; compared to the entry limit.
            asset_attestation: True when household assets do not exceed USD 1,000,000.
            physical_custody_verified: True when physical custody during the care period is verified.
            eligible_activity: One of EMPLOYMENT, SELF_EMPLOYMENT, JOB_SEARCH, TRAINING, BASIC_EDUCATION, POST_SECONDARY.
            nontraditional_care_requested: True when weekend, evening or overnight care is requested.
            activity_schedule_verified: True when the activity schedule is verified.

        Returns:
            The recorded screening with derived household size, residency, age and status evidence, the
            result ELIGIBLE or INELIGIBLE, and valid_through 30 days out; no referral changes.
        """
        try:
            config = self.config
            family = _get_family(config, family_id)
            child = _get_child(config, child_id)
            if child.family_id != family.family_id:
                raise ToolError(
                    "CHILD_FAMILY_MISMATCH",
                    "Child {0} belongs to family {1}, not {2}.".format(child.child_id, child.family_id, family.family_id),
                    "child_id",
                )
            start = _parse_date(income_period_start, "income_period_start")
            end = _parse_date(income_period_end, "income_period_end")
            today = _today(config)
            if start > end:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "income_period_start {0} is after income_period_end {1}.".format(start.isoformat(), end.isoformat()),
                    "income_period_start",
                )
            if end > today:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "income_period_end {0} is after the current Denver date {1}; screen only completed lookback periods.".format(
                        end.isoformat(), today.isoformat()
                    ),
                    "income_period_end",
                )
            if (end - start).days > 30:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "income lookback {0} to {1} spans more than 30 days; use at most the prior 30 days.".format(
                        start.isoformat(), end.isoformat()
                    ),
                    "income_period_start",
                )
            gross = _money(gross_monthly_income, "gross_monthly_income")
            countable = _money(countable_monthly_income, "countable_monthly_income")
            attested = _require_bool(asset_attestation, "asset_attestation")
            custody = _require_bool(physical_custody_verified, "physical_custody_verified")
            nontraditional = _require_bool(nontraditional_care_requested, "nontraditional_care_requested")
            schedule_verified = _require_bool(activity_schedule_verified, "activity_schedule_verified")
            if not isinstance(eligible_activity, str) or eligible_activity not in _ACTIVITY_MEANINGS:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "eligible_activity must be one of {0}; got {1!r}.".format(", ".join(sorted(_ACTIVITY_MEANINGS)), eligible_activity),
                    "eligible_activity",
                )
            residency = _family_residency_verified(family, today)
            age_ok = _child_age_eligible(child, today)
            status_ok = bool(child.citizenship_or_lawful_status_verified)
            schedule_ok = schedule_verified if nontraditional else True
            limit = _entry_limit(config, family.household_size)
            income_ok = Decimal(str(countable)) <= limit
            eligible = bool(residency and attested and custody and age_ok and status_ok and schedule_ok and income_ok)
            screening_id, cursor = _peek_id(
                [row.screening_id for row in config.screenings.values()], "SCR-2026-", config.screening_seq, 4
            )
            screening = EligibilityScreening(
                screening_id=screening_id,
                family_id=family.family_id,
                child_id=child.child_id,
                screened_at=_fmt_ts(_now(config)),
                income_period_start=start.isoformat(),
                income_period_end=end.isoformat(),
                household_size=family.household_size,
                gross_monthly_income=gross,
                countable_monthly_income=countable,
                asset_attestation=attested,
                residency_verified=residency,
                physical_custody=custody,
                eligible_activity=eligible_activity,
                nontraditional_care_requested=nontraditional,
                activity_schedule_verified=schedule_verified,
                child_age_eligible=age_ok,
                child_status_verified=status_ok,
                result="ELIGIBLE" if eligible else "INELIGIBLE",
                valid_through=(today + timedelta(days=30)).isoformat(),
            )
            config.screenings[screening.screening_id] = screening
            config.screening_seq = cursor
            return _screening_out(screening)
        except ToolError as exc:
            return _error_envelope(exc)

    # -- reads ------------------------------------------------------------------

    @tool
    def list_families(
        self,
        family_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Lists local family records with retained contact and residency fields, ordered by family_id.

        Args:
            family_id: Optional exact family business key filter.
            limit: Page size from 1 to 100; defaults to 50.
            offset: Zero-based offset; defaults to 0.

        Returns:
            An object with items (family_id and all retained fields), total, limit and offset for paging;
            read-only, no state changes.
        """
        try:
            config = self.config
            page_limit, page_offset = _page_args(limit, offset)
            filter_id = None if family_id is None else _require_text(family_id, "family_id")
            rows = [
                _family_out(row)
                for key, row in sorted(config.families.items())
                if filter_id is None or row.family_id == filter_id
            ]
            return _page(rows, page_limit, page_offset)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def list_children(
        self,
        child_id: Optional[str] = None,
        family_id: Optional[str] = None,
        active: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Lists local child records with family linkage, care level and status evidence, ordered by child_id.

        Args:
            child_id: Optional exact child business key filter.
            family_id: Optional owning family business key filter.
            active: Optional active-flag filter.
            limit: Page size from 1 to 100; defaults to 50.
            offset: Zero-based offset; defaults to 0.

        Returns:
            An object with items (child_id and all retained fields), total, limit and offset for paging;
            read-only, no state changes.
        """
        try:
            config = self.config
            page_limit, page_offset = _page_args(limit, offset)
            filter_child = None if child_id is None else _require_text(child_id, "child_id")
            filter_family = None if family_id is None else _require_text(family_id, "family_id")
            if active is not None:
                _require_bool(active, "active")
            rows = []
            for key, row in sorted(config.children.items()):
                if filter_child is not None and row.child_id != filter_child:
                    continue
                if filter_family is not None and row.family_id != filter_family:
                    continue
                if active is not None and row.active is not active:
                    continue
                rows.append(_child_out(row))
            return _page(rows, page_limit, page_offset)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def list_eligibility_screenings(
        self,
        screening_id: Optional[str] = None,
        family_id: Optional[str] = None,
        child_id: Optional[str] = None,
        result: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Lists screening evidence, newest first, flagging the latest screening and whether it is export-current.

        Args:
            screening_id: Optional exact screening_id filter.
            family_id: Optional family business key filter.
            child_id: Optional child business key filter.
            result: Optional result filter: ELIGIBLE or INELIGIBLE.
            limit: Page size from 1 to 100; defaults to 50.
            offset: Zero-based offset; defaults to 0.

        Returns:
            An object with items (every screening field plus is_latest and is_export_current), total, limit
            and offset, ordered by screened_at then screening_id descending; read-only.
        """
        try:
            config = self.config
            page_limit, page_offset = _page_args(limit, offset)
            filter_id = None if screening_id is None else _require_text(screening_id, "screening_id")
            filter_family = None if family_id is None else _require_text(family_id, "family_id")
            filter_child = None if child_id is None else _require_text(child_id, "child_id")
            if result is not None and result not in ("ELIGIBLE", "INELIGIBLE"):
                raise ToolError(
                    "INVALID_ARGUMENT", "result must be ELIGIBLE or INELIGIBLE; got {0!r}.".format(result), "result"
                )
            latest_by_child = {}
            for row in config.screenings.values():
                current_best = latest_by_child.get(row.child_id)
                if current_best is None or _screening_order_key(row) > _screening_order_key(current_best):
                    latest_by_child[row.child_id] = row
            ordered = sorted(
                config.screenings.values(), key=_screening_order_key, reverse=True
            )
            rows = []
            for row in ordered:
                if filter_id is not None and row.screening_id != filter_id:
                    continue
                if filter_family is not None and row.family_id != filter_family:
                    continue
                if filter_child is not None and row.child_id != filter_child:
                    continue
                if result is not None and row.result != result:
                    continue
                item = _screening_out(row)
                latest = latest_by_child.get(row.child_id)
                is_latest = latest is not None and latest.screening_id == row.screening_id
                item["is_latest"] = is_latest
                item["is_export_current"] = is_latest and _screening_export_current(config, row)
                rows.append(item)
            return _page(rows, page_limit, page_offset)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def list_provider_sites(
        self,
        provider_site_id: Optional[str] = None,
        directory_status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Lists local provider directory rows, ordered by provider_site_id; a row is not proof of licensure or a slot.

        Args:
            provider_site_id: Optional exact provider site identifier; MGEL-0142 is seeded.
            directory_status: Optional status filter: ACTIVE or INACTIVE.
            limit: Page size from 1 to 100; defaults to 50.
            offset: Zero-based offset; defaults to 0.

        Returns:
            An object with items (provider_site_id, provider_name, county_code, care_levels_served and
            directory_status), total, limit and offset; read-only.
        """
        try:
            config = self.config
            page_limit, page_offset = _page_args(limit, offset)
            filter_id = None if provider_site_id is None else _require_text(provider_site_id, "provider_site_id")
            if directory_status is not None and directory_status not in ("ACTIVE", "INACTIVE"):
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "directory_status must be ACTIVE or INACTIVE; got {0!r}.".format(directory_status),
                    "directory_status",
                )
            rows = []
            for key, row in sorted(config.provider_sites.items()):
                if filter_id is not None and row.provider_site_id != filter_id:
                    continue
                if directory_status is not None and row.directory_status != directory_status:
                    continue
                rows.append(_provider_out(row))
            return _page(rows, page_limit, page_offset)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def get_reference_catalog(self):
        """Returns the fixed program-year, county, care-level, eligible-activity and income-guideline reference values.

        Returns:
            An object with program_year, county, care_levels, eligible_activities, income_guidelines and the
            household_size_rule interpolation basis used when screening a size without a seeded row.
        """
        try:
            config = self.config
            years = sorted(config.program_years.values(), key=lambda row: row.program_code)
            if years:
                year = years[0]
                program_year = {
                    "program_code": year.program_code,
                    "start_date": year.start_date,
                    "end_date": year.end_date,
                    "time_zone": year.time_zone,
                }
            else:
                program_year = {
                    "program_code": PROGRAM_CODE,
                    "start_date": PROGRAM_START_DATE,
                    "end_date": PROGRAM_END_DATE,
                    "time_zone": TIME_ZONE_NAME,
                }
            activities = [
                {"code": row.code, "meaning": row.meaning}
                for key, row in sorted(config.eligible_activities.items())
            ]
            guidelines = [
                {
                    "program_year": row.program_year,
                    "household_size": row.household_size,
                    "fpg_100_monthly": row.fpg_100_monthly,
                    "entry_pct_fpl": row.entry_pct_fpl,
                    "entry_monthly_limit": row.entry_monthly_limit,
                }
                for key, row in sorted(
                    config.income_guidelines.items(), key=lambda pair: pair[1].household_size
                )
            ]
            return {
                "program_year": program_year,
                "county": {"code": COUNTY_CODE, "name": COUNTY_NAME, "time_zone": TIME_ZONE_NAME},
                "care_levels": list(CARE_LEVELS),
                "eligible_activities": activities,
                "income_guidelines": guidelines,
                "household_size_rule": {
                    "base_household_size": 1,
                    "base_fpg_100_monthly": float(BASE_FPG_MONTHLY),
                    "additional_person_fpg_monthly": float(ADDITIONAL_PERSON_FPG_MONTHLY),
                    "entry_pct_fpl": float(ENTRY_PCT_FPL),
                    "rounding": "entry_monthly_limit rounded half-up to cents",
                },
            }
        except ToolError as exc:
            return _error_envelope(exc)

    # -- referral drafting and versioning ---------------------------------------

    @tool
    def create_referral_draft(
        self,
        family_id: str,
        child_id: str,
        provider_site_id: str,
        authorized_start_date: str,
        authorized_hours_per_week: float,
        subsidy_eligible: bool,
        subsidy_basis: str,
        authorized_end_date: str = PROGRAM_END_DATE,
        care_level: Optional[str] = None,
    ):
        """Creates an unsent ACTIVE referral draft (version 1) for an active child at an active provider site.

        The site must serve the care level, dates must lie inside program year JCC-2026-27 with start on or
        before end, and hours must be 0 < h < 168 in 0.25 increments. subsity_eligible true needs the
        child's latest export-current screening to be ELIGIBLE; false needs it INELIGIBLE, unless
        subsidy_basis is NOT_SEEKING.

        Args:
            family_id: Family business key from list_families.
            child_id: Child business key belonging to family_id, active.
            provider_site_id: Site identifier from list_provider_sites that serves the care level.
            authorized_start_date: America/Denver care start date YYYY-MM-DD inside the program year.
            authorized_hours_per_week: Decimal hours per week, 0 < h < 168 in 0.25 increments.
            subsidy_eligible: Screening flag to place on the draft.
            subsidy_basis: SCREENING or NOT_SEEKING; NOT_SEEKING requires subsidy_eligible false.
            authorized_end_date: America/Denver care end date; defaults to 2027-06-30.
            care_level: INFANT, TODDLER or PRESCHOOL; defaults to the child's care level.

        Returns:
            The unsent draft with its generated REF-2026-NNNN referral_id, version 1, referral_status ACTIVE,
            issued_at null and the supporting screening_id; no wire is produced.
        """
        try:
            config = self.config
            family = _get_family(config, family_id)
            child = _get_child(config, child_id)
            if child.family_id != family.family_id:
                raise ToolError(
                    "CHILD_FAMILY_MISMATCH",
                    "Child {0} belongs to family {1}, not {2}.".format(child.child_id, child.family_id, family.family_id),
                    "child_id",
                )
            level = child.care_level if care_level is None else care_level
            site_key = _require_text(provider_site_id, "provider_site_id")
            flag = _require_bool(subsidy_eligible, "subsidy_eligible")
            if subsidy_basis not in ("SCREENING", "NOT_SEEKING"):
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "subsidy_basis must be SCREENING or NOT_SEEKING; got {0!r}.".format(subsidy_basis),
                    "subsidy_basis",
                )
            candidate = {
                "family_id": family.family_id,
                "child_id": child.child_id,
                "provider_site_id": site_key,
                "authorized_start_date": authorized_start_date,
                "authorized_end_date": authorized_end_date,
                "care_level": level,
                "authorized_hours_per_week": authorized_hours_per_week,
                "subsidy_eligible": flag,
                "subsidy_basis": subsidy_basis,
                "referral_status": "ACTIVE",
                "issued_at": None,
            }
            _validate_referral_terms(config, candidate, require_current=True)
            screening_id = _resolve_subsidy(config, child.child_id, flag, subsidy_basis)
            referral_id, cursor = _peek_id(
                [row.referral_id for row in config.referrals.values()], "REF-2026-", config.referral_seq, 4
            )
            referral = EnrollmentReferral(
                record_key="{0}:v1".format(referral_id),
                referral_id=referral_id,
                referral_version=1,
                family_id=family.family_id,
                child_id=child.child_id,
                provider_site_id=candidate["provider_site_id"],
                authorized_start_date=_parse_date(authorized_start_date, "authorized_start_date").isoformat(),
                authorized_end_date=_parse_date(authorized_end_date, "authorized_end_date").isoformat(),
                care_level=level,
                authorized_hours_per_week=_hours(authorized_hours_per_week, "authorized_hours_per_week"),
                subsidy_eligible=flag,
                referral_status="ACTIVE",
                issued_at=None,
                screening_id=screening_id,
                subsidy_basis=subsidy_basis,
            )
            config.referrals[referral.record_key] = referral
            config.referral_seq = cursor
            return _referral_out(referral)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def update_referral_draft(
        self,
        referral_id: str,
        referral_version: int,
        authorized_start_date: Optional[str] = None,
        authorized_end_date: Optional[str] = None,
        care_level: Optional[str] = None,
        authorized_hours_per_week: Optional[float] = None,
        subsidy_eligible: Optional[bool] = None,
        subsidy_basis: Optional[str] = None,
    ):
        """Edits one unsent ACTIVE referral version in place, keeping its referral_id, version and identity.

        Omitted arguments are left unchanged. The complete resulting referral is revalidated: family and
        child linkage, active child and provider, served care level, program-year dates, hour increments and
        the subsidy evidence rule. Sent versions and unsent WITHDRAWN versions cannot be edited.

        Args:
            referral_id: Referral business key from create_referral_draft or list_enrollment_referrals.
            referral_version: Exact unsent version to edit.
            authorized_start_date: New America/Denver start date YYYY-MM-DD; omit to keep unchanged.
            authorized_end_date: New America/Denver end date YYYY-MM-DD; omit to keep unchanged.
            care_level: New service level INFANT, TODDLER or PRESCHOOL; omit to keep unchanged.
            authorized_hours_per_week: New hours per week, 0 < h < 168 in 0.25 increments; omit to keep unchanged.
            subsidy_eligible: New screening flag; omit to keep unchanged.
            subsidy_basis: New basis SCREENING or NOT_SEEKING; omit to keep unchanged.

        Returns:
            The updated unsent draft with its re-derived screening_id; no wire is produced and no version is added.
        """
        try:
            config = self.config
            referral = _get_referral(config, referral_id, referral_version)
            if referral.issued_at is not None:
                raise ToolError(
                    "VERSION_SENT",
                    "Referral {0} v{1} was exported at {2} and is immutable; use prepare_referral_correction for a new version.".format(
                        referral.referral_id, referral.referral_version, referral.issued_at
                    ),
                    "referral_version",
                )
            if referral.referral_status != "ACTIVE":
                raise ToolError(
                    "VERSION_NOT_ACTIVE",
                    "Referral {0} v{1} is an unsent WITHDRAWN version and cannot be edited; discard it or export it to close the referral.".format(
                        referral.referral_id, referral.referral_version
                    ),
                    "referral_version",
                )
            candidate = referral.model_dump()
            if authorized_start_date is not None:
                candidate["authorized_start_date"] = authorized_start_date
            if authorized_end_date is not None:
                candidate["authorized_end_date"] = authorized_end_date
            if care_level is not None:
                candidate["care_level"] = care_level
            if authorized_hours_per_week is not None:
                candidate["authorized_hours_per_week"] = authorized_hours_per_week
            if subsidy_eligible is not None:
                candidate["subsidy_eligible"] = _require_bool(subsidy_eligible, "subsidy_eligible")
            if subsidy_basis is not None:
                if subsidy_basis not in ("SCREENING", "NOT_SEEKING"):
                    raise ToolError(
                        "INVALID_ARGUMENT",
                        "subsidy_basis must be SCREENING or NOT_SEEKING; got {0!r}.".format(subsidy_basis),
                        "subsidy_basis",
                    )
                candidate["subsidy_basis"] = subsidy_basis
            _validate_referral_terms(config, candidate, require_current=True)
            candidate["screening_id"] = _resolve_subsidy(
                config, candidate["child_id"], candidate["subsidy_eligible"], candidate["subsidy_basis"]
            )
            candidate["authorized_start_date"] = _parse_date(
                candidate["authorized_start_date"], "authorized_start_date"
            ).isoformat()
            candidate["authorized_end_date"] = _parse_date(
                candidate["authorized_end_date"], "authorized_end_date"
            ).isoformat()
            candidate["authorized_hours_per_week"] = _hours(
                candidate["authorized_hours_per_week"], "authorized_hours_per_week"
            )
            updated = EnrollmentReferral.model_validate(candidate)
            config.referrals[updated.record_key] = updated
            return _referral_out(updated)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def prepare_referral_correction(self, referral_id: str):
        """Creates the next unsent version of a sent ACTIVE referral so dates, hours, care level or subsidy fields can change.

        Args:
            referral_id: Referral business key whose highest sent version is ACTIVE, from list_enrollment_referrals.

        Returns:
            The new unsent draft (highest sent version plus one) copying the sent identity and care terms with
            issued_at null; edit it with update_referral_draft, then export it.
        """
        try:
            config = self.config
            rid = _require_text(referral_id, "referral_id")
            current = _current_sent_version(config, rid)
            if current is None:
                raise ToolError(
                    "REFERRAL_NOT_SENT",
                    "Referral {0} has no sent version; edit its draft with update_referral_draft instead.".format(rid),
                    "referral_id",
                )
            if current.referral_status == "WITHDRAWN":
                raise ToolError(
                    "REFERRAL_WITHDRAWN",
                    "Referral {0} highest sent version {1} is WITHDRAWN and terminal; a later attempt needs a new referral_id.".format(
                        rid, current.referral_version
                    ),
                    "referral_id",
                )
            pending = _unsent_versions(config, rid)
            if pending:
                raise ToolError(
                    "DRAFT_EXISTS",
                    "Referral {0} already has unsent version {1}; edit or discard it before preparing another version.".format(
                        rid, min(row.referral_version for row in pending)
                    ),
                    "referral_id",
                )
            version = max(row.referral_version for row in config.referrals.values() if row.referral_id == rid) + 1
            draft = EnrollmentReferral(
                record_key="{0}:v{1}".format(rid, version),
                referral_id=rid,
                referral_version=version,
                family_id=current.family_id,
                child_id=current.child_id,
                provider_site_id=current.provider_site_id,
                authorized_start_date=current.authorized_start_date,
                authorized_end_date=current.authorized_end_date,
                care_level=current.care_level,
                authorized_hours_per_week=current.authorized_hours_per_week,
                subsidy_eligible=current.subsidy_eligible,
                referral_status="ACTIVE",
                issued_at=None,
                screening_id=current.screening_id,
                subsidy_basis=current.subsidy_basis,
            )
            config.referrals[draft.record_key] = draft
            return _referral_out(draft)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def prepare_referral_withdrawal(self, referral_id: str):
        """Creates the next unsent WITHDRAWN version of a sent ACTIVE referral so a changed or expired plan can be closed.

        Args:
            referral_id: Referral business key whose highest sent version is ACTIVE, from list_enrollment_referrals.

        Returns:
            The new unsent WITHDRAWN version (highest sent version plus one) with the same identity and care
            terms and issued_at null; export_enrollment_referral then sends it to close the referral.
        """
        try:
            config = self.config
            rid = _require_text(referral_id, "referral_id")
            current = _current_sent_version(config, rid)
            if current is None:
                raise ToolError(
                    "REFERRAL_NOT_SENT",
                    "Referral {0} has no sent version; an unsent draft is discarded with discard_referral_draft, not withdrawn.".format(
                        rid
                    ),
                    "referral_id",
                )
            if current.referral_status == "WITHDRAWN":
                raise ToolError(
                    "REFERRAL_WITHDRAWN",
                    "Referral {0} highest sent version {1} is already WITHDRAWN and terminal; a later attempt needs a new referral_id.".format(
                        rid, current.referral_version
                    ),
                    "referral_id",
                )
            pending = _unsent_versions(config, rid)
            if pending:
                raise ToolError(
                    "DRAFT_EXISTS",
                    "Referral {0} already has unsent version {1}; edit or discard it before preparing a withdrawal.".format(
                        rid, min(row.referral_version for row in pending)
                    ),
                    "referral_id",
                )
            version = max(row.referral_version for row in config.referrals.values() if row.referral_id == rid) + 1
            draft = EnrollmentReferral(
                record_key="{0}:v{1}".format(rid, version),
                referral_id=rid,
                referral_version=version,
                family_id=current.family_id,
                child_id=current.child_id,
                provider_site_id=current.provider_site_id,
                authorized_start_date=current.authorized_start_date,
                authorized_end_date=current.authorized_end_date,
                care_level=current.care_level,
                authorized_hours_per_week=current.authorized_hours_per_week,
                subsidy_eligible=current.subsidy_eligible,
                referral_status="WITHDRAWN",
                issued_at=None,
                screening_id=current.screening_id,
                subsidy_basis=current.subsidy_basis,
            )
            config.referrals[draft.record_key] = draft
            return _referral_out(draft)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def discard_referral_draft(self, referral_id: str, referral_version: int):
        """Deletes one unsent referral version; sent versions must instead be closed by a WITHDRAWN export.

        Args:
            referral_id: Referral business key from create_referral_draft or prepare_referral_correction/withdrawal.
            referral_version: Exact unsent version to delete.

        Returns:
            An object with referral_id, referral_version and discarded true; the version is no longer
            readable and its referral_id is never reused.
        """
        try:
            config = self.config
            referral = _get_referral(config, referral_id, referral_version)
            if referral.issued_at is not None:
                raise ToolError(
                    "VERSION_SENT",
                    "Referral {0} v{1} was exported at {2}; close it with prepare_referral_withdrawal and export_enrollment_referral.".format(
                        referral.referral_id, referral.referral_version, referral.issued_at
                    ),
                    "referral_version",
                )
            del config.referrals[referral.record_key]
            return {
                "referral_id": referral.referral_id,
                "referral_version": referral.referral_version,
                "discarded": True,
            }
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def export_enrollment_referral(self, referral_id: str, referral_version: int):
        """Exports one unsent referral version as the bare enrollment-referral wire to Maple Grove Early Learning.

        ACTIVE versions must still have an active child in family_id, an active directory site serving the
        care level, valid program-year dates with an end date on or after today, valid hours and matching
        current screening evidence. WITHDRAWN versions skip the current-linkage, subsidy and end-date checks
        so expiry never blocks terminal closure.

        Args:
            referral_id: Referral business key from create_referral_draft, prepare_referral_correction or prepare_referral_withdrawal.
            referral_version: Exact unsent version to export.

        Returns:
            The frozen wire payload with the twelve contract keys, referral_version, referral_status and
            issued_at set to the current UTC time; an already exported version is refused with no write.
        """
        try:
            config = self.config
            referral = _get_referral(config, referral_id, referral_version)
            if referral.issued_at is not None:
                raise ToolError(
                    "ALREADY_EXPORTED",
                    "Referral {0} v{1} was already exported at {2}; prepare a new version for another wire.".format(
                        referral.referral_id, referral.referral_version, referral.issued_at
                    ),
                    "referral_version",
                )
            sent_versions = [row.referral_version for row in _sent_versions(config, referral.referral_id)]
            if sent_versions and max(sent_versions) >= referral.referral_version:
                raise ToolError(
                    "STALE_VERSION",
                    "Referral {0} v{1} is not greater than the highest sent version {2}.".format(
                        referral.referral_id, referral.referral_version, max(sent_versions)
                    ),
                    "referral_version",
                )
            candidate = referral.model_dump()
            if referral.referral_status == "ACTIVE":
                _validate_referral_terms(config, candidate, require_current=True)
                end_date = _parse_date(referral.authorized_end_date, "authorized_end_date")
                if end_date < _today(config):
                    raise ToolError(
                        "REFERRAL_EXPIRED",
                        "Referral {0} v{1} authorized_end_date {2} has passed; an ACTIVE referral cannot be sent. Prepare and export a WITHDRAWN version to close it.".format(
                            referral.referral_id, referral.referral_version, end_date.isoformat()
                        ),
                        "authorized_end_date",
                    )
                candidate["screening_id"] = _resolve_subsidy(
                    config, referral.child_id, referral.subsidy_eligible, referral.subsidy_basis
                )
            else:
                _validate_referral_terms(config, candidate, require_current=False)
                candidate["screening_id"] = referral.screening_id
            candidate["issued_at"] = _fmt_ts(_now(config))
            frozen = EnrollmentReferral.model_validate(candidate)
            config.referrals[frozen.record_key] = frozen
            return _wire_out(frozen)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def import_enrollment_confirmation(
        self,
        referral_id: str,
        referral_version: int,
        provider_site_id: str,
        child_id: str,
        enrollment_status: str,
        enrollment_date: str,
        confirmed_at: str,
    ):
        """Receives Maple Grove Early Learning's flat enrollment-confirmation wire for an already-exported referral version.

        The named version must be held and sent, with matching child_id and provider_site_id. confirmed_at
        must fall between that version's issued_at and the console's current time. ENROLLED is refused against
        a WITHDRAWN version, must fall inside the authorized window and must not post-date a later sent
        withdrawal. An exact duplicate is refused with no write.

        Args:
            referral_id: Wire referral_id naming a held sent referral version.
            referral_version: Wire referral_version naming that exact sent version.
            provider_site_id: Wire provider_site_id; must match the named version.
            child_id: Wire child_id; must match the named version.
            enrollment_status: ENROLLED, WAITLISTED or DECLINED.
            enrollment_date: Wire America/Denver enrollment date YYYY-MM-DD, preserved verbatim.
            confirmed_at: Wire ISO 8601 UTC confirmation timestamp, preserved verbatim.

        Returns:
            The stored receipt with receipt_id, all seven wire fields and received_at; the referral itself is
            never changed and no enrollment record is created.
        """
        try:
            config = self.config
            rid = _require_text(referral_id, "referral_id")
            version = _require_int(referral_version, "referral_version", minimum=1)
            site_id = _require_text(provider_site_id, "provider_site_id")
            child_key = _require_text(child_id, "child_id")
            if enrollment_status not in ENROLLMENT_STATUSES:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "enrollment_status must be one of {0}; got {1!r}.".format(", ".join(ENROLLMENT_STATUSES), enrollment_status),
                    "enrollment_status",
                )
            enroll_day = _parse_date(enrollment_date, "enrollment_date")
            confirmed_dt = _parse_timestamp(confirmed_at, "confirmed_at")
            named = config.referrals.get("{0}:v{1}".format(rid, version))
            if named is None:
                raise ToolError(
                    "REFERRAL_NOT_FOUND",
                    "No referral {0} v{1} is held; the named producer version must be exported or received before its confirmation.".format(
                        rid, version
                    ),
                    "referral_version",
                )
            if named.issued_at is None:
                raise ToolError(
                    "REFERRAL_NOT_SENT",
                    "Referral {0} v{1} has not been exported; a confirmation can only name a sent version.".format(rid, version),
                    "referral_version",
                )
            if child_key != named.child_id:
                raise ToolError(
                    "IDENTITY_MISMATCH",
                    "Confirmation child_id {0} does not match referral {1} v{2} child_id {3}.".format(
                        child_key, rid, version, named.child_id
                    ),
                    "child_id",
                )
            if site_id != named.provider_site_id:
                raise ToolError(
                    "IDENTITY_MISMATCH",
                    "Confirmation provider_site_id {0} does not match referral {1} v{2} provider_site_id {3}.".format(
                        site_id, rid, version, named.provider_site_id
                    ),
                    "provider_site_id",
                )
            now = _now(config)
            if confirmed_dt > now:
                raise ToolError(
                    "FUTURE_EVENT",
                    "confirmed_at {0} is after the current time {1}; future confirmations cannot be processed.".format(
                        confirmed_at, _fmt_ts(now)
                    ),
                    "confirmed_at",
                )
            issued_dt = _parse_timestamp(named.issued_at, "issued_at")
            if confirmed_dt < issued_dt:
                raise ToolError(
                    "EVENT_PRECEDES_REFERRAL",
                    "confirmed_at {0} is before referral {1} v{2} was issued at {3}; a confirmation cannot precede the referral version it answers.".format(
                        confirmed_at, rid, version, named.issued_at
                    ),
                    "confirmed_at",
                )
            enroll_text = enroll_day.isoformat()
            if enrollment_status == "ENROLLED":
                if named.referral_status == "WITHDRAWN":
                    raise ToolError(
                        "WITHDRAWN_REFERRAL",
                        "Referral {0} v{1} is WITHDRAWN; an ENROLLED confirmation cannot be received against it.".format(rid, version),
                        "enrollment_status",
                    )
                window_start = date.fromisoformat(named.authorized_start_date)
                window_end = date.fromisoformat(named.authorized_end_date)
                if not window_start <= enroll_day <= window_end:
                    raise ToolError(
                        "ENROLLMENT_OUTSIDE_WINDOW",
                        "enrollment_date {0} is outside referral {1} v{2} authorized window {3} to {4}.".format(
                            enroll_text, rid, version, window_start.isoformat(), window_end.isoformat()
                        ),
                        "enrollment_date",
                    )
                for other in config.referrals.values():
                    if (
                        other.referral_id == rid
                        and other.issued_at is not None
                        and other.referral_status == "WITHDRAWN"
                        and other.referral_version > version
                    ):
                        withdrawal_day = _parse_timestamp(other.issued_at, "issued_at").astimezone(DENVER).date()
                        if enroll_day > withdrawal_day:
                            raise ToolError(
                                "WITHDRAWN_REFERRAL",
                                "enrollment_date {0} is after withdrawal version {1} issued on {2}; an ENROLLED confirmation cannot post-date the withdrawal.".format(
                                    enroll_text, other.referral_version, withdrawal_day.isoformat()
                                ),
                                "enrollment_date",
                            )
            confirmed_text = confirmed_at.strip()
            now_stamp = _fmt_ts(now)
            for existing in config.receipts.values():
                if (
                    existing.referral_id == rid
                    and existing.referral_version == version
                    and existing.provider_site_id == site_id
                    and existing.child_id == child_key
                    and existing.enrollment_status == enrollment_status
                    and existing.enrollment_date == enroll_text
                    and existing.confirmed_at == confirmed_text
                ):
                    raise ToolError(
                        "DUPLICATE_CONFIRMATION",
                        "An identical enrollment confirmation has already been received for referral {0} v{1}.".format(rid, version),
                        "referral_version",
                    )
            for existing in config.receipts.values():
                if existing.referral_id != rid or existing.referral_version != version:
                    continue
                if (
                    _parse_timestamp(existing.confirmed_at, "confirmed_at") == confirmed_dt
                    and existing.received_at == now_stamp
                ):
                    raise ToolError(
                        "AMBIGUOUS_CONFIRMATION",
                        "Two distinct confirmations for referral {0} v{1} share confirmed_at {2} and the same receipt time; the current reported status cannot be resolved.".format(
                            rid, version, confirmed_text
                        ),
                        "confirmed_at",
                    )
            receipt_id, cursor = _peek_id(
                [row.receipt_id for row in config.receipts.values()], "RCPT-", config.receipt_seq, 6
            )
            receipt = EnrollmentConfirmationReceipt(
                receipt_id=receipt_id,
                referral_id=rid,
                referral_version=version,
                provider_site_id=site_id,
                child_id=child_key,
                enrollment_status=enrollment_status,
                enrollment_date=enroll_text,
                confirmed_at=confirmed_text,
                received_at=now_stamp,
            )
            config.receipts[receipt.receipt_id] = receipt
            config.receipt_seq = cursor
            return _receipt_out(receipt)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def list_enrollment_referrals(
        self,
        referral_id: Optional[str] = None,
        referral_version: Optional[int] = None,
        family_id: Optional[str] = None,
        child_id: Optional[str] = None,
        provider_site_id: Optional[str] = None,
        referral_status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Lists every referral version, drafts and sent versions included, ordered by referral_id then version.

        Args:
            referral_id: Optional referral business key filter.
            referral_version: Optional exact version filter.
            family_id: Optional family business key filter.
            child_id: Optional child business key filter.
            provider_site_id: Optional provider site filter.
            referral_status: Optional status filter: ACTIVE or WITHDRAWN.
            limit: Page size from 1 to 100; defaults to 50.
            offset: Zero-based offset; defaults to 0.

        Returns:
            An object with items (all wire fields plus screening_id, subsidy_basis and is_current, true only
            for the highest sent version of its referral_id), total, limit and offset; read-only.
        """
        try:
            config = self.config
            page_limit, page_offset = _page_args(limit, offset)
            filter_id = None if referral_id is None else _require_text(referral_id, "referral_id")
            filter_version = (
                None if referral_version is None else _require_int(referral_version, "referral_version", minimum=1)
            )
            filter_family = None if family_id is None else _require_text(family_id, "family_id")
            filter_child = None if child_id is None else _require_text(child_id, "child_id")
            filter_site = None if provider_site_id is None else _require_text(provider_site_id, "provider_site_id")
            if referral_status is not None and referral_status not in ("ACTIVE", "WITHDRAWN"):
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "referral_status must be ACTIVE or WITHDRAWN; got {0!r}.".format(referral_status),
                    "referral_status",
                )
            current_by_id = {}
            for row in config.referrals.values():
                if row.issued_at is None:
                    continue
                best = current_by_id.get(row.referral_id)
                if best is None or row.referral_version > best.referral_version:
                    current_by_id[row.referral_id] = row
            ordered = [
                row
                for key, row in sorted(
                    config.referrals.items(), key=lambda pair: (pair[1].referral_id, pair[1].referral_version)
                )
            ]
            rows = []
            for row in ordered:
                if filter_id is not None and row.referral_id != filter_id:
                    continue
                if filter_version is not None and row.referral_version != filter_version:
                    continue
                if filter_family is not None and row.family_id != filter_family:
                    continue
                if filter_child is not None and row.child_id != filter_child:
                    continue
                if filter_site is not None and row.provider_site_id != filter_site:
                    continue
                if referral_status is not None and row.referral_status != referral_status:
                    continue
                item = _referral_out(row)
                current = current_by_id.get(row.referral_id)
                item["is_current"] = current is not None and current.record_key == row.record_key
                rows.append(item)
            return _page(rows, page_limit, page_offset)
        except ToolError as exc:
            return _error_envelope(exc)

    @tool
    def list_enrollment_confirmations(
        self,
        receipt_id: Optional[str] = None,
        referral_id: Optional[str] = None,
        referral_version: Optional[int] = None,
        child_id: Optional[str] = None,
        provider_site_id: Optional[str] = None,
        enrollment_status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ):
        """Lists received enrollment confirmations, oldest receipt first, flagging each version's current reported status.

        Args:
            receipt_id: Optional exact local receipt key filter.
            referral_id: Optional wire referral_id filter.
            referral_version: Optional wire referral_version filter.
            child_id: Optional wire child_id filter.
            provider_site_id: Optional wire provider_site_id filter.
            enrollment_status: Optional filter: ENROLLED, WAITLISTED or DECLINED.
            limit: Page size from 1 to 100; defaults to 50.
            offset: Zero-based offset; defaults to 0.

        Returns:
            An object with items (all seven wire fields plus receipt_id, received_at and
            is_current_for_version), total, limit and offset, ordered by received_at then receipt_id; read-only.
        """
        try:
            config = self.config
            page_limit, page_offset = _page_args(limit, offset)
            filter_receipt = None if receipt_id is None else _require_text(receipt_id, "receipt_id")
            filter_id = None if referral_id is None else _require_text(referral_id, "referral_id")
            filter_version = (
                None if referral_version is None else _require_int(referral_version, "referral_version", minimum=1)
            )
            filter_child = None if child_id is None else _require_text(child_id, "child_id")
            filter_site = None if provider_site_id is None else _require_text(provider_site_id, "provider_site_id")
            if enrollment_status is not None and enrollment_status not in ENROLLMENT_STATUSES:
                raise ToolError(
                    "INVALID_ARGUMENT",
                    "enrollment_status must be one of {0}; got {1!r}.".format(", ".join(ENROLLMENT_STATUSES), enrollment_status),
                    "enrollment_status",
                )
            latest_by_version = {}
            for row in config.receipts.values():
                key = (row.referral_id, row.referral_version)
                best = latest_by_version.get(key)
                if best is None:
                    latest_by_version[key] = row
                    continue
                rank_new = (_parse_timestamp(row.confirmed_at, "confirmed_at"), _parse_timestamp(row.received_at, "received_at"))
                rank_best = (
                    _parse_timestamp(best.confirmed_at, "confirmed_at"),
                    _parse_timestamp(best.received_at, "received_at"),
                )
                if rank_new > rank_best:
                    latest_by_version[key] = row
            ordered = sorted(
                config.receipts.values(),
                key=lambda row: (_parse_timestamp(row.received_at, "received_at"), row.receipt_id),
            )
            rows = []
            for row in ordered:
                if filter_receipt is not None and row.receipt_id != filter_receipt:
                    continue
                if filter_id is not None and row.referral_id != filter_id:
                    continue
                if filter_version is not None and row.referral_version != filter_version:
                    continue
                if filter_child is not None and row.child_id != filter_child:
                    continue
                if filter_site is not None and row.provider_site_id != filter_site:
                    continue
                if enrollment_status is not None and row.enrollment_status != enrollment_status:
                    continue
                item = _receipt_out(row)
                best = latest_by_version.get((row.referral_id, row.referral_version))
                item["is_current_for_version"] = best is not None and best.receipt_id == row.receipt_id
                rows.append(item)
            return _page(rows, page_limit, page_offset)
        except ToolError as exc:
            return _error_envelope(exc)


TOOL_CLASS = JuniperChildCareNetwork

"""PrairieYouthLivestock: the Cedar County 4-H/FFA youth livestock coordinator's
eligibility desk for the 2026 Cedar County Fair market-livestock show.

The desk maintains exhibitor membership, animal identification, ownership evidence and
official weigh-in evidence, and drafts, corrects, withdraws and exports the versioned
eligibility roster wire to CedarCountyFairBoard. Fair entries, health clearances, sale
results and transport custody are peer records and are not held here.
"""

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Shared reference data
# --------------------------------------------------------------------------------------

FAIR_ID = "FAIR-2026-CEDAR"
PROGRAM_YEAR = 2026
AGE_REFERENCE_DATE = date(2026, 1, 1)
LAST_ISSUED_CENTRAL_OFFSET = 6

SPECIES_TO_DIVISION: Dict[str, str] = {
    "BEEF": "MARKET_STEER",
    "SWINE": "MARKET_HOG",
    "SHEEP": "MARKET_LAMB",
    "GOAT": "MARKET_GOAT",
}

DISQUALIFYING_REASONS = {
    "OWNERSHIP_MISMATCH",
    "LATE_POSSESSION",
    "LATE_WEIGH_IN",
    "WEIGHT_OUT_OF_BAND",
    "HEAD_CAP_REACHED",
}

DateTimeText = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateText = Annotated[str, Field(json_schema_extra={"format": "date"})]


# --------------------------------------------------------------------------------------
# Errors and small parsing helpers
# --------------------------------------------------------------------------------------

class _ToolError(Exception):
    """Internal refusal carrying the shared error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _guard(fn, *args) -> dict:
    try:
        return fn(*args)
    except _ToolError as exc:
        return exc.envelope()


def _require_text(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a non-empty string", field)
    return value


def _optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _require_text(value, field)


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a boolean", field)
    return value


def _require_int(value, field: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be an integer", field)
    return value


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a YYYY-MM-DD calendar date string", field)
    text = value.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a YYYY-MM-DD calendar date string", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _ToolError("INVALID_ARGUMENT", f"{field} is not a valid calendar date: {value!r}", field)


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or value.strip() == "":
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be an ISO 8601 date-time string with a timezone offset", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be an ISO 8601 date-time string with a timezone offset", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must include a timezone offset", field)
    return parsed


def _normalize_instant(parsed: datetime) -> str:
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _nth_sunday(year: int, month: int, occurrence: int) -> date:
    first = date(year, month, 1)
    shift = (6 - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (occurrence - 1))


def _central_offset_hours(instant: datetime) -> int:
    """US Central offset for an aware instant (-5 CDT, -6 CST), computed without tzdata."""
    utc = instant.astimezone(timezone.utc)
    dst_start = datetime.combine(_nth_sunday(utc.year, 3, 2), time(8, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(utc.year, 11, 1), time(7, 0), tzinfo=timezone.utc)
    return -5 if dst_start <= utc < dst_end else -6


def _chicago_date(instant: datetime) -> date:
    return (instant.astimezone(timezone.utc) + timedelta(hours=_central_offset_hours(instant))).date()


def _age_on_reference(dob: date) -> int:
    years = AGE_REFERENCE_DATE.year - dob.year
    if (dob.month, dob.day) > (AGE_REFERENCE_DATE.month, AGE_REFERENCE_DATE.day):
        years -= 1
    return years


def _weight_decimal(value):
    """Convert a declared 0.1-lb-precision weight to Decimal, refusing bad precision."""
    if not _is_number(value):
        raise _ToolError("INVALID_ARGUMENT", "weight_lb must be a number", "weight_lb")
    if not math.isfinite(float(value)):
        raise _ToolError("INVALID_ARGUMENT", "weight_lb must be a finite number", "weight_lb")
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise _ToolError("INVALID_ARGUMENT", "weight_lb must be a decimal number", "weight_lb")
    if amount <= 0:
        raise _ToolError("INVALID_ARGUMENT", "weight_lb must be greater than zero", "weight_lb")
    try:
        rounded = amount.quantize(Decimal("0.1"))
    except InvalidOperation:
        raise _ToolError("INVALID_ARGUMENT", "weight_lb must be expressible to one decimal place", "weight_lb")
    if rounded != amount:
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"weight_lb {value} has more than one decimal place; the official scale weight is rounded to 0.1 lb",
            "weight_lb",
        )
    return amount


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------

class Exhibitor(BaseModel):
    """A youth member whose membership, identity and age eligibility the coordinator verifies."""

    exhibitor_id: str = Field(description="Exact case-sensitive youth exhibitor identifier, such as EXH-1042.")
    exhibitor_display_name: str = Field(description="Display name carried into every roster wire version.")
    date_of_birth: str = Field(description="Birth date as YYYY-MM-DD, used for age on 2026-01-01 in America/Chicago.")
    member_organization: str = Field(description="4-H club or FFA chapter name, stored exactly as supplied.")
    membership_program: Literal["4H", "FFA", "DUAL"] = Field(description="Membership program: 4H, FFA or DUAL.")
    program_year: int = Field(default=PROGRAM_YEAR, description="Program year; always 2026 for this environment.")
    membership_verified: bool = Field(description="Whether youth membership and the project/SAE basis are verified for 2026.")
    membership_verified_at: Optional[str] = Field(default=None, description="Verification instant; null exactly when membership_verified is false.")
    member_age_as_of_jan_1: int = Field(default=0, ge=0, description="Derived whole-year age on 2026-01-01 in America/Chicago.")


class Animal(BaseModel):
    """An individual market animal and its identification evidence."""

    animal_id: str = Field(description="Exact case-sensitive animal identifier, such as ANI-2087.")
    species: Literal["BEEF", "SWINE", "SHEEP", "GOAT"] = Field(description="Closed species catalog; maps deterministically to one market division.")
    breed: str = Field(description="Uppercase breed code such as ANGUS_CROSS; carried verbatim and never gating.")
    primary_id_type: Literal["EAR_TAG", "RFID", "TATTOO", "SCRAPIE_TAG"] = Field(description="Closed primary identification type catalog.")
    primary_id_value: str = Field(description="Primary official identification value; unique across animals.")
    secondary_id_value: Optional[str] = Field(default=None, description="Optional secondary identification value; null when none.")


class OwnershipRecord(BaseModel):
    """Evidence that one exhibitor owned or possessed one animal from a stated date."""

    ownership_record_id: str = Field(description="Server-created exact identifier for this evidence record.")
    animal_id: str = Field(description="Animal whose ownership is evidenced.")
    exhibitor_id: str = Field(description="Exhibitor who owned or possessed the animal.")
    ownership_type: Literal["OWNED", "FAMILY_OWNED", "LEASED"] = Field(description="Closed ownership type: OWNED, FAMILY_OWNED or LEASED.")
    possession_start_date: str = Field(description="America/Chicago calendar date (YYYY-MM-DD) continuous possession began.")
    verified_by: str = Field(description="Name or office of the person who verified the ownership evidence.")
    verified_at: str = Field(description="Timezone-aware verification instant, not after the current time.")
    voided_at: Optional[str] = Field(default=None, description="Instant the record was retired; null while non-voided.")
    void_reason: Optional[str] = Field(default=None, description="Reason supplied when voiding; null while non-voided.")


class WeighInRecord(BaseModel):
    """An official scale weight for one animal; the current record supplies the roster weight."""

    weigh_in_record_id: str = Field(description="Server-created exact identifier for this weigh-in record.")
    animal_id: str = Field(description="Animal whose official weight is recorded.")
    weighed_at: str = Field(description="Timezone-aware instant of weighing, not after the current time.")
    weight_lb: float = Field(gt=0, description="Decimal pounds greater than zero at one decimal place.")
    weight_unit: Literal["lb"] = Field(default="lb", description="Always exactly lb.")
    supersedes_weigh_in_record_id: Optional[str] = Field(default=None, description="Prior current weigh-in this record replaces; null when none.")
    superseded_at: Optional[str] = Field(default=None, description="Instant a later weigh-in superseded this record; null while not superseded.")
    voided_at: Optional[str] = Field(default=None, description="Instant this record was voided as wrong; null while non-voided.")
    void_reason: Optional[str] = Field(default=None, description="Reason supplied when voiding; null while non-voided.")

    @field_validator("weight_lb")
    @classmethod
    def _one_decimal_place(cls, value: float) -> float:
        if not math.isfinite(value) or value <= 0:
            raise ValueError("weight_lb must be a finite positive decimal pound value")
        amount = Decimal(str(value))
        if amount != amount.quantize(Decimal("0.1")):
            raise ValueError("weight_lb must be expressible to one decimal place")
        return value


class DivisionRequirement(BaseModel):
    """Static 2026 fair-book configuration for one market division."""

    division_code: Literal["MARKET_STEER", "MARKET_HOG", "MARKET_LAMB", "MARKET_GOAT"] = Field(description="Closed division code.")
    species: Literal["BEEF", "SWINE", "SHEEP", "GOAT"] = Field(description="Species mapped to this division.")
    program_year: int = Field(default=PROGRAM_YEAR, description="Program year; 2026 for all shipped rows.")
    weight_min_lb: float = Field(ge=0, description="Inclusive lower weight bound in pounds.")
    weight_max_lb: float = Field(ge=0, description="Inclusive upper weight bound in pounds.")
    member_age_min: int = Field(ge=0, description="Minimum age as of 2026-01-01.")
    member_age_max: int = Field(ge=0, description="Maximum age as of 2026-01-01.")
    max_sale_eligible_head_per_exhibitor: int = Field(ge=0, description="Maximum current exported ELIGIBLE rosters per exhibitor per division.")
    ownership_deadline: str = Field(description="America/Chicago calendar date by which possession must have begun; that date is timely.")
    weigh_in_deadline: str = Field(description="Timezone-aware deadline for an eligibility-supporting weigh-in; exactly at the deadline is timely.")


class EligibilityRosterVersion(BaseModel):
    """One version of the versioned eligibility roster wire plus local-only metadata."""

    roster_id: str = Field(description="Exact case-sensitive roster business object identifier; shared by all versions.")
    version: int = Field(ge=1, description="Positive contiguous version number.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediate predecessor version; null only on version 1.")
    fair_id: Literal["FAIR-2026-CEDAR"] = Field(default=FAIR_ID, description="Always exactly FAIR-2026-CEDAR.")
    exhibitor_id: str = Field(description="Exhibitor subject of the roster; fixed for the roster object after version 1.")
    exhibitor_display_name: str = Field(description="Exhibitor display name snapshot used when the version was prepared.")
    animal_id: str = Field(description="Animal subject of the roster; fixed for the roster object after version 1.")
    species: Literal["BEEF", "SWINE", "SHEEP", "GOAT"] = Field(description="Animal species snapshot.")
    breed: str = Field(description="Animal breed snapshot, carried verbatim and never gating.")
    division_code: Literal["MARKET_STEER", "MARKET_HOG", "MARKET_LAMB", "MARKET_GOAT"] = Field(description="Market division derived from species.")
    weigh_in_weight_lb: float = Field(gt=0, description="Current official weight in decimal pounds rounded to 0.1 lb.")
    weight_unit: Literal["lb"] = Field(default="lb", description="Always exactly lb.")
    eligibility_status: Literal["ELIGIBLE", "INELIGIBLE", "PENDING", "WITHDRAWN"] = Field(description="Computed eligibility determination carried on the wire.")
    roster_status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED, or WITHDRAWN for a withdrawal version.")
    verified_at: Optional[str] = Field(default=None, description="Evaluation completion instant; null exactly when eligibility_status is PENDING.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Non-null exactly when roster_status is WITHDRAWN.")
    draft_state: Literal["DRAFT", "EXPORTED"] = Field(default="DRAFT", description="Local-only draft state; never part of the wire.")
    drafted_at: str = Field(description="Local-only instant the version was first drafted.")
    exported_at: Optional[str] = Field(default=None, description="Local-only instant the version was exported; null for unsent drafts.")
    eligibility_reasons: List[str] = Field(default_factory=list, description="Local-only reason codes explaining PENDING or INELIGIBLE.")
    supporting_ownership_record_ids: List[str] = Field(default_factory=list, description="Local-only ownership record IDs used for the determination.")
    supporting_weigh_in_record_ids: List[str] = Field(default_factory=list, description="Local-only weigh-in record IDs used for the determination.")


# --------------------------------------------------------------------------------------
# Opening fixtures and reference rows
# --------------------------------------------------------------------------------------

def _default_exhibitors() -> Dict[str, Exhibitor]:
    rows = [
        Exhibitor(
            exhibitor_id="EXH-1042",
            exhibitor_display_name="Jordan Hale",
            date_of_birth="2009-04-18",
            member_organization="Cedar County 4-H",
            membership_program="4H",
            program_year=PROGRAM_YEAR,
            membership_verified=True,
            membership_verified_at="2026-07-20T12:40:00Z",
            member_age_as_of_jan_1=16,
        ),
        Exhibitor(
            exhibitor_id="EXH-1050",
            exhibitor_display_name="Riley Novak",
            date_of_birth="2011-09-02",
            member_organization="Hartington FFA",
            membership_program="FFA",
            program_year=PROGRAM_YEAR,
            membership_verified=True,
            membership_verified_at="2026-07-19T15:20:00Z",
            member_age_as_of_jan_1=14,
        ),
        Exhibitor(
            exhibitor_id="EXH-1058",
            exhibitor_display_name="Morgan Koehler",
            date_of_birth="2012-03-11",
            member_organization="Cedar County 4-H",
            membership_program="4H",
            program_year=PROGRAM_YEAR,
            membership_verified=False,
            membership_verified_at=None,
            member_age_as_of_jan_1=13,
        ),
        Exhibitor(
            exhibitor_id="EXH-1063",
            exhibitor_display_name="Casey Dendinger",
            date_of_birth="2008-11-05",
            member_organization="Cedar County 4-H",
            membership_program="4H",
            program_year=PROGRAM_YEAR,
            membership_verified=True,
            membership_verified_at="2026-07-19T16:05:00Z",
            member_age_as_of_jan_1=17,
        ),
    ]
    return {row.exhibitor_id: row for row in rows}


def _default_animals() -> Dict[str, Animal]:
    rows = [
        Animal(animal_id="ANI-2087", species="BEEF", breed="ANGUS_CROSS", primary_id_type="EAR_TAG", primary_id_value="2087-ET-01", secondary_id_value=None),
        Animal(animal_id="ANI-2091", species="SWINE", breed="CROSSBRED", primary_id_type="RFID", primary_id_value="840-0031-2091", secondary_id_value="SW-2091-02"),
        Animal(animal_id="ANI-2094", species="SHEEP", breed="HAMPSHIRE_CROSS", primary_id_type="EAR_TAG", primary_id_value="SH-2094-01", secondary_id_value=None),
        Animal(animal_id="ANI-2096", species="GOAT", breed="BOER_CROSS", primary_id_type="SCRAPIE_TAG", primary_id_value="GO-2096-SC", secondary_id_value=None),
        Animal(animal_id="ANI-2098", species="SHEEP", breed="SUFFOLK_CROSS", primary_id_type="TATTOO", primary_id_value="SU-2098-T", secondary_id_value=None),
        Animal(animal_id="ANI-2101", species="BEEF", breed="HEREFORD_CROSS", primary_id_type="EAR_TAG", primary_id_value="2101-ET-01", secondary_id_value=None),
        Animal(animal_id="ANI-2103", species="GOAT", breed="KIKO_CROSS", primary_id_type="EAR_TAG", primary_id_value="GO-2103-01", secondary_id_value=None),
    ]
    return {row.animal_id: row for row in rows}


def _default_ownership_records() -> Dict[str, OwnershipRecord]:
    rows = [
        OwnershipRecord(ownership_record_id="OWN-2026-0001", animal_id="ANI-2087", exhibitor_id="EXH-1042", ownership_type="OWNED", possession_start_date="2025-09-15", verified_by="Cedar County 4-H/FFA Coordinator", verified_at="2026-07-20T12:35:00Z"),
        OwnershipRecord(ownership_record_id="OWN-2026-0002", animal_id="ANI-2091", exhibitor_id="EXH-1050", ownership_type="OWNED", possession_start_date="2026-04-20", verified_by="Cedar County 4-H/FFA Coordinator", verified_at="2026-07-19T15:25:00Z"),
        OwnershipRecord(ownership_record_id="OWN-2026-0003", animal_id="ANI-2094", exhibitor_id="EXH-1063", ownership_type="OWNED", possession_start_date="2026-05-15", verified_by="Cedar County 4-H/FFA Coordinator", verified_at="2026-07-19T16:10:00Z"),
        OwnershipRecord(ownership_record_id="OWN-2026-0004", animal_id="ANI-2096", exhibitor_id="EXH-1063", ownership_type="FAMILY_OWNED", possession_start_date="2026-06-01", verified_by="Cedar County 4-H/FFA Coordinator", verified_at="2026-07-19T16:15:00Z"),
        OwnershipRecord(ownership_record_id="OWN-2026-0005", animal_id="ANI-2098", exhibitor_id="EXH-1050", ownership_type="LEASED", possession_start_date="2026-03-10", verified_by="Cedar County 4-H/FFA Coordinator", verified_at="2026-07-19T15:30:00Z"),
        OwnershipRecord(ownership_record_id="OWN-2026-0006", animal_id="ANI-2101", exhibitor_id="EXH-1042", ownership_type="OWNED", possession_start_date="2025-10-01", verified_by="Cedar County 4-H/FFA Coordinator", verified_at="2026-07-20T12:38:00Z"),
        OwnershipRecord(ownership_record_id="OWN-2026-0007", animal_id="ANI-2103", exhibitor_id="EXH-1058", ownership_type="OWNED", possession_start_date="2026-05-01", verified_by="Cedar County 4-H/FFA Coordinator", verified_at="2026-07-20T12:45:00Z"),
    ]
    return {row.ownership_record_id: row for row in rows}


def _default_weigh_in_records() -> Dict[str, WeighInRecord]:
    rows = [
        WeighInRecord(weigh_in_record_id="WIN-2026-0001", animal_id="ANI-2087", weighed_at="2026-07-20T12:15:00Z", weight_lb=1248.5),
        WeighInRecord(weigh_in_record_id="WIN-2026-0002", animal_id="ANI-2091", weighed_at="2026-07-19T15:35:00Z", weight_lb=255.0),
        WeighInRecord(weigh_in_record_id="WIN-2026-0003", animal_id="ANI-2096", weighed_at="2026-07-19T16:20:00Z", weight_lb=78.5),
        WeighInRecord(weigh_in_record_id="WIN-2026-0004", animal_id="ANI-2098", weighed_at="2026-07-19T15:40:00Z", weight_lb=152.0),
        WeighInRecord(weigh_in_record_id="WIN-2026-0005", animal_id="ANI-2101", weighed_at="2026-07-20T12:25:00Z", weight_lb=1180.0),
        WeighInRecord(weigh_in_record_id="WIN-2026-0006", animal_id="ANI-2103", weighed_at="2026-07-20T12:50:00Z", weight_lb=82.5),
    ]
    return {row.weigh_in_record_id: row for row in rows}


def _default_division_requirements() -> Dict[str, DivisionRequirement]:
    rows = [
        DivisionRequirement(division_code="MARKET_STEER", species="BEEF", program_year=PROGRAM_YEAR, weight_min_lb=1000.0, weight_max_lb=1400.0, member_age_min=8, member_age_max=18, max_sale_eligible_head_per_exhibitor=1, ownership_deadline="2026-02-15", weigh_in_deadline="2026-07-21T22:00:00Z"),
        DivisionRequirement(division_code="MARKET_HOG", species="SWINE", program_year=PROGRAM_YEAR, weight_min_lb=220.0, weight_max_lb=290.0, member_age_min=8, member_age_max=18, max_sale_eligible_head_per_exhibitor=1, ownership_deadline="2026-05-15", weigh_in_deadline="2026-07-21T22:00:00Z"),
        DivisionRequirement(division_code="MARKET_LAMB", species="SHEEP", program_year=PROGRAM_YEAR, weight_min_lb=100.0, weight_max_lb=140.0, member_age_min=8, member_age_max=18, max_sale_eligible_head_per_exhibitor=1, ownership_deadline="2026-05-15", weigh_in_deadline="2026-07-21T22:00:00Z"),
        DivisionRequirement(division_code="MARKET_GOAT", species="GOAT", program_year=PROGRAM_YEAR, weight_min_lb=60.0, weight_max_lb=110.0, member_age_min=8, member_age_max=18, max_sale_eligible_head_per_exhibitor=1, ownership_deadline="2026-05-15", weigh_in_deadline="2026-07-21T22:00:00Z"),
    ]
    return {row.division_code: row for row in rows}


def _default_roster_versions() -> Dict[str, EligibilityRosterVersion]:
    opening = EligibilityRosterVersion(
        roster_id="ROST-2026-0014",
        version=1,
        supersedes_version=None,
        fair_id=FAIR_ID,
        exhibitor_id="EXH-1042",
        exhibitor_display_name="Jordan Hale",
        animal_id="ANI-2087",
        species="BEEF",
        breed="ANGUS_CROSS",
        division_code="MARKET_STEER",
        weigh_in_weight_lb=1248.5,
        weight_unit="lb",
        eligibility_status="ELIGIBLE",
        roster_status="SUBMITTED",
        verified_at="2026-07-20T12:40:00Z",
        withdrawal_reason=None,
        draft_state="EXPORTED",
        drafted_at="2026-07-20T12:40:00Z",
        exported_at="2026-07-20T13:00:00Z",
        eligibility_reasons=[],
        supporting_ownership_record_ids=["OWN-2026-0001"],
        supporting_weigh_in_record_ids=["WIN-2026-0001"],
    )
    return {f"{opening.roster_id}:{opening.version}": opening}


class MainModel(BaseModel):
    """Complete PrairieYouthLivestock state."""

    current_time: str = Field(default="2026-07-20T13:00:00+00:00", description="Runtime-owned current instant; ISO 8601 timezone-aware.")
    exhibitors: Dict[str, Exhibitor] = Field(default_factory=_default_exhibitors, description="Exhibitor membership records keyed by exhibitor_id.")
    animals: Dict[str, Animal] = Field(default_factory=_default_animals, description="Market animal records keyed by animal_id.")
    ownership_records: Dict[str, OwnershipRecord] = Field(default_factory=_default_ownership_records, description="Ownership evidence keyed by ownership_record_id.")
    weigh_in_records: Dict[str, WeighInRecord] = Field(default_factory=_default_weigh_in_records, description="Weigh-in evidence keyed by weigh_in_record_id.")
    division_requirements: Dict[str, DivisionRequirement] = Field(default_factory=_default_division_requirements, description="2026 fair-book configuration keyed by division_code.")
    roster_versions: Dict[str, EligibilityRosterVersion] = Field(default_factory=_default_roster_versions, description="Roster versions keyed by '<roster_id>:<version>'.")
    ownership_seq: int = Field(default=7, ge=0, description="Last issued ownership record sequence number.")
    weigh_in_seq: int = Field(default=6, ge=0, description="Last issued weigh-in record sequence number.")


DATABASE_SCHEMA = [
    Exhibitor,
    Animal,
    OwnershipRecord,
    WeighInRecord,
    DivisionRequirement,
    EligibilityRosterVersion,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/exhibitors",
        "/animals",
        "/ownership_records",
        "/weigh_in_records",
        "/roster_versions",
    ],
    "advance": [],
    "protected": [
        "/division_requirements",
    ],
    "collections": {
        "/exhibitors": {"key": "exhibitor_id"},
        "/animals": {"key": "animal_id"},
        "/ownership_records": {
            "key": "ownership_record_id",
            "counter": "/ownership_seq",
            "counter_prefix": "OWN-2026-",
        },
        "/weigh_in_records": {
            "key": "weigh_in_record_id",
            "counter": "/weigh_in_seq",
            "counter_prefix": "WIN-2026-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring. Raises ValueError; never mutates."""
    exhibitors = after.get("exhibitors") or {}
    animals = after.get("animals") or {}
    requirements = after.get("division_requirements") or {}
    ownership = after.get("ownership_records") or {}
    weigh_ins = after.get("weigh_in_records") or {}
    rosters = after.get("roster_versions") or {}

    current_owner: Dict[str, str] = {}
    for record_id in sorted(ownership):
        record = ownership[record_id]
        animal_id = record.get("animal_id")
        exhibitor_id = record.get("exhibitor_id")
        if animal_id not in animals:
            raise ValueError(
                f"ownership record {record_id} field animal_id is {animal_id!r}, which is not a known animal; "
                f"use an existing animal_id such as {sorted(animals)[0] if animals else 'ANI-2087'}"
            )
        if exhibitor_id not in exhibitors:
            raise ValueError(
                f"ownership record {record_id} field exhibitor_id is {exhibitor_id!r}, which is not a known exhibitor; "
                f"use an existing exhibitor_id such as {sorted(exhibitors)[0] if exhibitors else 'EXH-1042'}"
            )
        if record.get("voided_at") is None:
            if animal_id in current_owner:
                raise ValueError(
                    f"animal {animal_id} has two non-voided ownership records {current_owner[animal_id]} and {record_id}; "
                    "keep at most one current record and void the retired one"
                )
            current_owner[animal_id] = record_id

    current_weight: Dict[str, str] = {}
    for record_id in sorted(weigh_ins):
        record = weigh_ins[record_id]
        animal_id = record.get("animal_id")
        if animal_id not in animals:
            raise ValueError(
                f"weigh-in record {record_id} field animal_id is {animal_id!r}, which is not a known animal; "
                f"use an existing animal_id such as {sorted(animals)[0] if animals else 'ANI-2087'}"
            )
        supersedes = record.get("supersedes_weigh_in_record_id")
        if supersedes is not None and supersedes not in weigh_ins:
            raise ValueError(
                f"weigh-in record {record_id} field supersedes_weigh_in_record_id is {supersedes!r}, which is not a known weigh-in record"
            )
        if record.get("voided_at") is None and record.get("superseded_at") is None:
            if animal_id in current_weight:
                raise ValueError(
                    f"animal {animal_id} has two current weigh-in records {current_weight[animal_id]} and {record_id}; "
                    "keep one current record and void or supersede the other"
                )
            current_weight[animal_id] = record_id

    for key in sorted(rosters):
        record = rosters[key]
        roster_id = record.get("roster_id")
        version = record.get("version")
        ex_id = record.get("exhibitor_id")
        animal_id = record.get("animal_id")
        if ex_id not in exhibitors:
            raise ValueError(
                f"roster {roster_id} version {version} field exhibitor_id is {ex_id!r}, which is not a known exhibitor"
            )
        animal = animals.get(animal_id)
        if animal is None:
            raise ValueError(
                f"roster {roster_id} version {version} field animal_id is {animal_id!r}, which is not a known animal"
            )
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ValueError(f"roster {roster_id} field version is {version!r}; accepted values are integers of 1 or greater")
        if version == 1:
            if record.get("supersedes_version") is not None:
                raise ValueError(f"roster {roster_id} version 1 field supersedes_version must be null, got {record.get('supersedes_version')!r}")
        else:
            if record.get("supersedes_version") != version - 1:
                raise ValueError(
                    f"roster {roster_id} version {version} field supersedes_version is {record.get('supersedes_version')!r}; "
                    f"accepted value is the immediate predecessor {version - 1}"
                )
            if f"{roster_id}:{version - 1}" not in rosters:
                raise ValueError(
                    f"roster {roster_id} version {version} cites predecessor {version - 1}, which is missing; keep versions contiguous"
                )
        expected_division = SPECIES_TO_DIVISION.get(animal.get("species"))
        if record.get("division_code") != expected_division:
            raise ValueError(
                f"roster {roster_id} version {version} field division_code is {record.get('division_code')!r} but animal "
                f"{animal_id} species {animal.get('species')} maps to {expected_division}"
            )
        if requirements and record.get("division_code") not in requirements:
            raise ValueError(
                f"roster {roster_id} version {version} field division_code {record.get('division_code')!r} has no division requirement row"
            )
        if record.get("weight_unit") != "lb":
            raise ValueError(f"roster {roster_id} version {version} field weight_unit must be 'lb'")
        status = record.get("eligibility_status")
        if status not in ("ELIGIBLE", "INELIGIBLE", "PENDING", "WITHDRAWN"):
            raise ValueError(
                f"roster {roster_id} version {version} field eligibility_status is {status!r}; accepted values are "
                "ELIGIBLE, INELIGIBLE, PENDING or WITHDRAWN"
            )
        if status == "PENDING" and record.get("verified_at") is not None:
            raise ValueError(
                f"roster {roster_id} version {version} field verified_at is {record.get('verified_at')!r}; it must be null when eligibility_status is PENDING"
            )
        if status != "PENDING" and record.get("verified_at") is None:
            raise ValueError(
                f"roster {roster_id} version {version} field verified_at is null; it is required when eligibility_status is {status}"
            )
        roster_status = record.get("roster_status")
        if roster_status == "WITHDRAWN":
            if not record.get("withdrawal_reason"):
                raise ValueError(
                    f"roster {roster_id} version {version} field withdrawal_reason must be a non-empty reason when roster_status is WITHDRAWN"
                )
        elif roster_status == "SUBMITTED":
            if record.get("withdrawal_reason") is not None:
                raise ValueError(
                    f"roster {roster_id} version {version} field withdrawal_reason must be null when roster_status is SUBMITTED"
                )
        else:
            raise ValueError(
                f"roster {roster_id} version {version} field roster_status is {roster_status!r}; accepted values are SUBMITTED or WITHDRAWN"
            )
        draft_state = record.get("draft_state")
        if draft_state == "EXPORTED":
            if record.get("exported_at") is None:
                raise ValueError(f"roster {roster_id} version {version} field exported_at must be set when draft_state is EXPORTED")
        elif draft_state == "DRAFT":
            if record.get("exported_at") is not None:
                raise ValueError(f"roster {roster_id} version {version} field exported_at must be null when draft_state is DRAFT")
        else:
            raise ValueError(
                f"roster {roster_id} version {version} field draft_state is {draft_state!r}; accepted values are DRAFT or EXPORTED"
            )


# --------------------------------------------------------------------------------------
# Serializers
# --------------------------------------------------------------------------------------

def _exhibitor_out(record: Exhibitor) -> dict:
    return {
        "exhibitor_id": record.exhibitor_id,
        "exhibitor_display_name": record.exhibitor_display_name,
        "date_of_birth": record.date_of_birth,
        "member_organization": record.member_organization,
        "membership_program": record.membership_program,
        "program_year": record.program_year,
        "membership_verified": record.membership_verified,
        "membership_verified_at": record.membership_verified_at,
        "member_age_as_of_jan_1": record.member_age_as_of_jan_1,
    }


def _animal_out(record: Animal) -> dict:
    return {
        "animal_id": record.animal_id,
        "species": record.species,
        "breed": record.breed,
        "primary_id_type": record.primary_id_type,
        "primary_id_value": record.primary_id_value,
        "secondary_id_value": record.secondary_id_value,
    }


def _ownership_out(record: OwnershipRecord) -> dict:
    return {
        "ownership_record_id": record.ownership_record_id,
        "animal_id": record.animal_id,
        "exhibitor_id": record.exhibitor_id,
        "ownership_type": record.ownership_type,
        "possession_start_date": record.possession_start_date,
        "verified_by": record.verified_by,
        "verified_at": record.verified_at,
        "voided_at": record.voided_at,
        "void_reason": record.void_reason,
    }


def _weigh_in_out(record: WeighInRecord) -> dict:
    return {
        "weigh_in_record_id": record.weigh_in_record_id,
        "animal_id": record.animal_id,
        "weighed_at": record.weighed_at,
        "weight_lb": record.weight_lb,
        "weight_unit": record.weight_unit,
        "supersedes_weigh_in_record_id": record.supersedes_weigh_in_record_id,
        "superseded_at": record.superseded_at,
        "voided_at": record.voided_at,
        "void_reason": record.void_reason,
    }


def _wire(record: EligibilityRosterVersion) -> dict:
    return {
        "roster_id": record.roster_id,
        "version": record.version,
        "supersedes_version": record.supersedes_version,
        "fair_id": record.fair_id,
        "exhibitor_id": record.exhibitor_id,
        "exhibitor_display_name": record.exhibitor_display_name,
        "animal_id": record.animal_id,
        "species": record.species,
        "breed": record.breed,
        "division_code": record.division_code,
        "weigh_in_weight_lb": record.weigh_in_weight_lb,
        "weight_unit": record.weight_unit,
        "eligibility_status": record.eligibility_status,
        "roster_status": record.roster_status,
        "verified_at": record.verified_at,
        "withdrawal_reason": record.withdrawal_reason,
    }


def _local(record: EligibilityRosterVersion) -> dict:
    return {
        "draft_state": record.draft_state,
        "drafted_at": record.drafted_at,
        "exported_at": record.exported_at,
        "eligibility_reasons": list(record.eligibility_reasons),
        "supporting_ownership_record_ids": list(record.supporting_ownership_record_ids),
        "supporting_weigh_in_record_ids": list(record.supporting_weigh_in_record_ids),
    }


def _roster_item(record: EligibilityRosterVersion, is_current: bool) -> dict:
    return {"wire": _wire(record), "local": _local(record), "is_current": is_current}


def _roster_key(roster_id: str, version: int) -> str:
    return f"{roster_id}:{version}"


def _paginate(items: List[dict], page, page_size) -> dict:
    page_number = _require_int(page if page is not None else 1, "page")
    if page_number < 1:
        raise _ToolError("INVALID_ARGUMENT", "page must be one or greater", "page")
    size = _require_int(page_size if page_size is not None else 20, "page_size")
    if size < 1 or size > 100:
        raise _ToolError("INVALID_ARGUMENT", "page_size must be between 1 and 100", "page_size")
    total = len(items)
    start = (page_number - 1) * size
    return {
        "items": items[start:start + size],
        "page": page_number,
        "page_size": size,
        "total": total,
    }


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class PrairieYouthLivestock:
    """Cedar County 4-H/FFA youth livestock coordinator's eligibility desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- lookups / helpers

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _current_ownership(self, animal_id: str) -> Optional[OwnershipRecord]:
        for record_id in sorted(self.config.ownership_records):
            record = self.config.ownership_records[record_id]
            if record.animal_id == animal_id and record.voided_at is None:
                return record
        return None

    def _current_weigh_in(self, animal_id: str) -> Optional[WeighInRecord]:
        for record_id in sorted(self.config.weigh_in_records):
            record = self.config.weigh_in_records[record_id]
            if record.animal_id == animal_id and record.voided_at is None and record.superseded_at is None:
                return record
        return None

    def _roster_object_ids(self) -> List[str]:
        return sorted({record.roster_id for record in self.config.roster_versions.values()})

    def _versions_for(self, roster_id: str) -> List[EligibilityRosterVersion]:
        rows = [r for r in self.config.roster_versions.values() if r.roster_id == roster_id]
        return sorted(rows, key=lambda r: r.version)

    def _get_version(self, roster_id: str, version: int) -> Optional[EligibilityRosterVersion]:
        return self.config.roster_versions.get(_roster_key(roster_id, version))

    def _highest_version(self, roster_id: str) -> Optional[int]:
        rows = self._versions_for(roster_id)
        return rows[-1].version if rows else None

    def _latest_exported(self, roster_id: str) -> Optional[EligibilityRosterVersion]:
        exported = [r for r in self._versions_for(roster_id) if r.draft_state == "EXPORTED"]
        return exported[-1] if exported else None

    def _roster_exists(self, roster_id: str) -> bool:
        return bool(self._versions_for(roster_id))

    def _require_roster(self, roster_id, version) -> EligibilityRosterVersion:
        rid = _require_text(roster_id, "roster_id")
        number = _require_int(version, "version")
        record = self._get_version(rid, number)
        if record is None:
            raise _ToolError("NOT_FOUND", f"roster {rid} version {number} does not exist", "version")
        return record

    def _active_roster_for_animal(self, animal_id: str, exclude_roster_id: Optional[str]) -> Optional[str]:
        for roster_id in self._roster_object_ids():
            if roster_id == exclude_roster_id:
                continue
            versions = self._versions_for(roster_id)
            if not versions or versions[0].animal_id != animal_id:
                continue
            highest = versions[-1]
            latest_exported = self._latest_exported(roster_id)
            if highest.roster_status != "WITHDRAWN" or (
                latest_exported is not None and latest_exported.roster_status != "WITHDRAWN"
            ):
                return roster_id
        return None

    def _head_cap(self, exhibitor_id: str, division_code: str, exclude_roster_id: Optional[str]) -> tuple:
        requirement = self.config.division_requirements.get(division_code)
        if requirement is None:
            raise _ToolError(
                "REFERENCE_MISSING",
                f"no division requirement row exists for division_code {division_code!r}",
                "division_code",
            )
        count = 0
        for roster_id in self._roster_object_ids():
            if roster_id == exclude_roster_id:
                continue
            latest_exported = self._latest_exported(roster_id)
            if latest_exported is None:
                continue
            if (
                latest_exported.roster_status == "SUBMITTED"
                and latest_exported.eligibility_status == "ELIGIBLE"
                and latest_exported.exhibitor_id == exhibitor_id
                and latest_exported.division_code == division_code
            ):
                count += 1
        return count, requirement.max_sale_eligible_head_per_exhibitor

    def _next_ownership_id(self) -> str:
        taken = set(self.config.ownership_records)
        for record in self.config.ownership_records.values():
            taken.add(record.ownership_record_id)
        for version in self.config.roster_versions.values():
            taken.update(version.supporting_ownership_record_ids)
        sequence = self.config.ownership_seq
        while True:
            sequence += 1
            candidate = f"OWN-2026-{sequence:04d}"
            if candidate not in taken:
                self.config.ownership_seq = sequence
                return candidate

    def _next_weigh_in_id(self) -> str:
        taken = set(self.config.weigh_in_records)
        for record in self.config.weigh_in_records.values():
            taken.add(record.weigh_in_record_id)
        for version in self.config.roster_versions.values():
            taken.update(version.supporting_weigh_in_record_ids)
        sequence = self.config.weigh_in_seq
        while True:
            sequence += 1
            candidate = f"WIN-2026-{sequence:04d}"
            if candidate not in taken:
                self.config.weigh_in_seq = sequence
                return candidate

    # ------------------------------------------------------------------- evaluation core

    def _evaluation(self, exhibitor_id: str, animal_id: str, exclude_roster_id: Optional[str]) -> dict:
        exhibitor = self.config.exhibitors[exhibitor_id]
        animal = self.config.animals[animal_id]
        division_code = SPECIES_TO_DIVISION[animal.species]
        requirement = self.config.division_requirements.get(division_code)
        if requirement is None:
            raise _ToolError(
                "REFERENCE_MISSING",
                f"no division requirement row exists for division_code {division_code!r}",
                "division_code",
            )

        current_ownership = self._current_ownership(animal_id)
        current_weigh_in = self._current_weigh_in(animal_id)
        reasons: List[str] = []

        membership_ok = (
            exhibitor.membership_verified
            and requirement.member_age_min <= exhibitor.member_age_as_of_jan_1 <= requirement.member_age_max
        )
        if not membership_ok:
            reasons.append("MEMBERSHIP_UNVERIFIED")

        if current_ownership is None:
            reasons.append("NO_CURRENT_OWNERSHIP")
        elif current_ownership.exhibitor_id != exhibitor_id:
            reasons.append("OWNERSHIP_MISMATCH")
        elif _parse_date(current_ownership.possession_start_date, "possession_start_date") > _parse_date(
            requirement.ownership_deadline, "ownership_deadline"
        ):
            reasons.append("LATE_POSSESSION")

        official_weight = None
        if current_weigh_in is None:
            reasons.append("NO_CURRENT_WEIGH_IN")
        else:
            official_weight = Decimal(str(current_weigh_in.weight_lb))
            if _parse_instant(current_weigh_in.weighed_at, "weighed_at") > _parse_instant(
                requirement.weigh_in_deadline, "weigh_in_deadline"
            ):
                reasons.append("LATE_WEIGH_IN")
            low = Decimal(str(requirement.weight_min_lb))
            high = Decimal(str(requirement.weight_max_lb))
            if not (low <= official_weight <= high):
                reasons.append("WEIGHT_OUT_OF_BAND")

        head_cap_count, head_cap_max = self._head_cap(exhibitor_id, division_code, exclude_roster_id)
        if head_cap_count >= head_cap_max:
            reasons.append("HEAD_CAP_REACHED")

        if any(reason in DISQUALIFYING_REASONS for reason in reasons):
            eligibility_status = "INELIGIBLE"
        elif reasons:
            eligibility_status = "PENDING"
        else:
            eligibility_status = "ELIGIBLE"

        verified_at = None if eligibility_status == "PENDING" else self.config.current_time

        return {
            "exhibitor_id": exhibitor_id,
            "animal_id": animal_id,
            "species": animal.species,
            "division_code": division_code,
            "official_weight_lb": current_weigh_in.weight_lb if current_weigh_in is not None else None,
            "weight_unit": "lb",
            "current_ownership_record_id": current_ownership.ownership_record_id if current_ownership is not None else None,
            "current_weigh_in_record_id": current_weigh_in.weigh_in_record_id if current_weigh_in is not None else None,
            "eligibility_status": eligibility_status,
            "verified_at": verified_at,
            "eligibility_reasons": reasons,
            "head_cap_count": head_cap_count,
            "max_sale_eligible_head_per_exhibitor": head_cap_max,
            "blocking_roster_id": self._active_roster_for_animal(animal_id, exclude_roster_id),
            "division_requirement": requirement.model_dump(),
        }

    def _derived_fields(self, exhibitor_id: str, animal_id: str, exclude_roster_id: Optional[str]) -> dict:
        evaluation = self._evaluation(exhibitor_id, animal_id, exclude_roster_id)
        if evaluation["official_weight_lb"] is None:
            raise _ToolError(
                "MISSING_WEIGH_IN",
                f"animal {animal_id} has no current weigh-in record; record a weigh-in before preparing a roster so "
                "weigh_in_weight_lb is a real scale weight",
                "animal_id",
            )
        current_ownership = self._current_ownership(animal_id)
        current_weigh_in = self._current_weigh_in(animal_id)
        return {
            "exhibitor_display_name": self.config.exhibitors[exhibitor_id].exhibitor_display_name,
            "species": self.config.animals[animal_id].species,
            "breed": self.config.animals[animal_id].breed,
            "division_code": evaluation["division_code"],
            "weigh_in_weight_lb": evaluation["official_weight_lb"],
            "eligibility_status": evaluation["eligibility_status"],
            "verified_at": evaluation["verified_at"],
            "eligibility_reasons": evaluation["eligibility_reasons"],
            "supporting_ownership_record_ids": [current_ownership.ownership_record_id] if current_ownership is not None else [],
            "supporting_weigh_in_record_ids": [current_weigh_in.weigh_in_record_id] if current_weigh_in is not None else [],
        }

    def _require_evidence_for_draft(self, exhibitor_id: str, animal_id: str) -> None:
        if self._current_weigh_in(animal_id) is None:
            raise _ToolError(
                "MISSING_WEIGH_IN",
                f"animal {animal_id} has no current weigh-in record; record a weigh-in before preparing a roster so "
                "weigh_in_weight_lb is a real scale weight",
                "animal_id",
            )
        current_ownership = self._current_ownership(animal_id)
        if current_ownership is not None and current_ownership.exhibitor_id != exhibitor_id:
            raise _ToolError(
                "OWNERSHIP_MISMATCH",
                f"animal {animal_id} is currently owned by {current_ownership.exhibitor_id} on record "
                f"{current_ownership.ownership_record_id}; the roster must name that exhibitor",
                "exhibitor_id",
            )

    # ------------------------------------------------------------------ exhibitor tools

    def _create_exhibitor(self, exhibitor_id, exhibitor_display_name, date_of_birth, member_organization,
                          membership_program, membership_verified, membership_verified_at) -> dict:
        new_id = _require_text(exhibitor_id, "exhibitor_id")
        name = _require_text(exhibitor_display_name, "exhibitor_display_name")
        organization = _require_text(member_organization, "member_organization")
        if membership_program not in ("4H", "FFA", "DUAL"):
            raise _ToolError("INVALID_ARGUMENT", "membership_program must be 4H, FFA or DUAL", "membership_program")
        birth = _parse_date(date_of_birth, "date_of_birth")
        age = _age_on_reference(birth)
        if age < 8 or age > 18:
            raise _ToolError(
                "INVALID_ARGUMENT",
                f"date_of_birth {date_of_birth} yields age {age} on 2026-01-01; youth exhibitor age must be 8 through 18",
                "date_of_birth",
            )
        checked = _require_bool(membership_verified, "membership_verified")
        stamp = self._membership_stamp(checked, membership_verified_at)
        if new_id in self.config.exhibitors:
            raise _ToolError("DUPLICATE_EXHIBITOR", f"exhibitor {new_id} already exists", "exhibitor_id")
        record = Exhibitor(
            exhibitor_id=new_id,
            exhibitor_display_name=name,
            date_of_birth=date_of_birth.strip(),
            member_organization=organization,
            membership_program=membership_program,
            program_year=PROGRAM_YEAR,
            membership_verified=checked,
            membership_verified_at=stamp,
            member_age_as_of_jan_1=age,
        )
        self.config.exhibitors[new_id] = record
        return _exhibitor_out(record)

    def _membership_stamp(self, verified: bool, stamp) -> Optional[str]:
        if verified:
            if stamp is None:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "membership_verified_at is required when membership_verified is true",
                    "membership_verified_at",
                )
            parsed = _parse_instant(stamp, "membership_verified_at")
            if parsed > self._now():
                raise _ToolError(
                    "FUTURE_TIMESTAMP",
                    f"membership_verified_at {stamp} is after the current time {self.config.current_time}",
                    "membership_verified_at",
                )
            return _normalize_instant(parsed)
        if stamp is not None:
            raise _ToolError(
                "INVALID_ARGUMENT",
                "membership_verified_at must be null when membership_verified is false",
                "membership_verified_at",
            )
        return None

    def _update_exhibitor(self, exhibitor_id, exhibitor_display_name, date_of_birth, member_organization,
                          membership_program, membership_verified, membership_verified_at) -> dict:
        existing_id = _require_text(exhibitor_id, "exhibitor_id")
        if existing_id not in self.config.exhibitors:
            raise _ToolError("NOT_FOUND", f"exhibitor {existing_id} does not exist", "exhibitor_id")
        name = _require_text(exhibitor_display_name, "exhibitor_display_name")
        organization = _require_text(member_organization, "member_organization")
        if membership_program not in ("4H", "FFA", "DUAL"):
            raise _ToolError("INVALID_ARGUMENT", "membership_program must be 4H, FFA or DUAL", "membership_program")
        birth = _parse_date(date_of_birth, "date_of_birth")
        age = _age_on_reference(birth)
        if age < 8 or age > 18:
            raise _ToolError(
                "INVALID_ARGUMENT",
                f"date_of_birth {date_of_birth} yields age {age} on 2026-01-01; youth exhibitor age must be 8 through 18",
                "date_of_birth",
            )
        checked = _require_bool(membership_verified, "membership_verified")
        stamp = self._membership_stamp(checked, membership_verified_at)
        record = self.config.exhibitors[existing_id].model_copy(
            update={
                "exhibitor_display_name": name,
                "date_of_birth": date_of_birth.strip(),
                "member_organization": organization,
                "membership_program": membership_program,
                "membership_verified": checked,
                "membership_verified_at": stamp,
                "member_age_as_of_jan_1": age,
            }
        )
        self.config.exhibitors[existing_id] = record
        return _exhibitor_out(record)

    # --------------------------------------------------------------------- animal tools

    def _create_animal(self, animal_id, species, breed, primary_id_type, primary_id_value, secondary_id_value) -> dict:
        new_id = _require_text(animal_id, "animal_id")
        if species not in SPECIES_TO_DIVISION:
            raise _ToolError("INVALID_ARGUMENT", "species must be BEEF, SWINE, SHEEP or GOAT", "species")
        breed_code = _require_text(breed, "breed")
        if primary_id_type not in ("EAR_TAG", "RFID", "TATTOO", "SCRAPIE_TAG"):
            raise _ToolError(
                "INVALID_ARGUMENT",
                "primary_id_type must be EAR_TAG, RFID, TATTOO or SCRAPIE_TAG",
                "primary_id_type",
            )
        primary_value = _require_text(primary_id_value, "primary_id_value")
        secondary_value = _optional_text(secondary_id_value, "secondary_id_value")
        if new_id in self.config.animals:
            raise _ToolError("DUPLICATE_ANIMAL", f"animal {new_id} already exists", "animal_id")
        self._assert_unique_primary_id(primary_value, None)
        record = Animal(
            animal_id=new_id,
            species=species,
            breed=breed_code,
            primary_id_type=primary_id_type,
            primary_id_value=primary_value,
            secondary_id_value=secondary_value,
        )
        self.config.animals[new_id] = record
        return _animal_out(record)

    def _assert_unique_primary_id(self, primary_value: str, allow_animal_id: Optional[str]) -> None:
        for animal_id in sorted(self.config.animals):
            animal = self.config.animals[animal_id]
            if animal_id == allow_animal_id:
                continue
            if animal.primary_id_value == primary_value:
                raise _ToolError(
                    "DUPLICATE_IDENTIFICATION",
                    f"primary_id_value {primary_value} is already recorded on animal {animal_id}",
                    "primary_id_value",
                )

    def _update_animal(self, animal_id, species, breed, primary_id_type, primary_id_value, secondary_id_value) -> dict:
        existing_id = _require_text(animal_id, "animal_id")
        if existing_id not in self.config.animals:
            raise _ToolError("NOT_FOUND", f"animal {existing_id} does not exist", "animal_id")
        if species not in SPECIES_TO_DIVISION:
            raise _ToolError("INVALID_ARGUMENT", "species must be BEEF, SWINE, SHEEP or GOAT", "species")
        breed_code = _require_text(breed, "breed")
        if primary_id_type not in ("EAR_TAG", "RFID", "TATTOO", "SCRAPIE_TAG"):
            raise _ToolError(
                "INVALID_ARGUMENT",
                "primary_id_type must be EAR_TAG, RFID, TATTOO or SCRAPIE_TAG",
                "primary_id_type",
            )
        primary_value = _require_text(primary_id_value, "primary_id_value")
        secondary_value = _optional_text(secondary_id_value, "secondary_id_value")
        self._assert_unique_primary_id(primary_value, existing_id)
        record = self.config.animals[existing_id].model_copy(
            update={
                "species": species,
                "breed": breed_code,
                "primary_id_type": primary_id_type,
                "primary_id_value": primary_value,
                "secondary_id_value": secondary_value,
            }
        )
        self.config.animals[existing_id] = record
        return _animal_out(record)

    # ------------------------------------------------------------------- evidence tools

    def _record_ownership(self, animal_id, exhibitor_id, ownership_type, possession_start_date,
                          verified_by, verified_at) -> dict:
        animal_key = _require_text(animal_id, "animal_id")
        exhibitor_key = _require_text(exhibitor_id, "exhibitor_id")
        if animal_key not in self.config.animals:
            raise _ToolError("NOT_FOUND", f"animal {animal_key} does not exist", "animal_id")
        if exhibitor_key not in self.config.exhibitors:
            raise _ToolError("NOT_FOUND", f"exhibitor {exhibitor_key} does not exist", "exhibitor_id")
        if ownership_type not in ("OWNED", "FAMILY_OWNED", "LEASED"):
            raise _ToolError(
                "INVALID_ARGUMENT", "ownership_type must be OWNED, FAMILY_OWNED or LEASED", "ownership_type"
            )
        start = _parse_date(possession_start_date, "possession_start_date")
        now = self._now()
        today_chicago = _chicago_date(now)
        if start > today_chicago:
            raise _ToolError(
                "INVALID_ARGUMENT",
                f"possession_start_date {start} is after the current America/Chicago date {today_chicago}",
                "possession_start_date",
            )
        verifier = _require_text(verified_by, "verified_by")
        verified_instant = _parse_instant(verified_at, "verified_at")
        if verified_instant > now:
            raise _ToolError(
                "FUTURE_TIMESTAMP",
                f"verified_at {verified_at} is after the current time {self.config.current_time}",
                "verified_at",
            )
        if _chicago_date(verified_instant) < start:
            raise _ToolError(
                "INVALID_ARGUMENT",
                f"verified_at {verified_at} falls on an America/Chicago date before possession_start_date {start}",
                "verified_at",
            )
        current = self._current_ownership(animal_key)
        if current is not None:
            raise _ToolError(
                "CONFLICTING_OWNERSHIP",
                f"animal {animal_key} already has current ownership record {current.ownership_record_id} naming "
                f"{current.exhibitor_id}; void it before recording replacement evidence",
                "animal_id",
            )
        record = OwnershipRecord(
            ownership_record_id=self._next_ownership_id(),
            animal_id=animal_key,
            exhibitor_id=exhibitor_key,
            ownership_type=ownership_type,
            possession_start_date=possession_start_date.strip(),
            verified_by=verifier,
            verified_at=_normalize_instant(verified_instant),
            voided_at=None,
            void_reason=None,
        )
        self.config.ownership_records[record.ownership_record_id] = record
        return _ownership_out(record)

    def _void_ownership_record(self, ownership_record_id, void_reason) -> dict:
        record_id = _require_text(ownership_record_id, "ownership_record_id")
        reason = _require_text(void_reason, "void_reason")
        record = self.config.ownership_records.get(record_id)
        if record is None:
            raise _ToolError("NOT_FOUND", f"ownership record {record_id} does not exist", "ownership_record_id")
        if record.voided_at is not None:
            raise _ToolError(
                "ALREADY_VOIDED",
                f"ownership record {record_id} was already voided at {record.voided_at}",
                "ownership_record_id",
            )
        updated = record.model_copy(update={"voided_at": self.config.current_time, "void_reason": reason})
        self.config.ownership_records[record_id] = updated
        return _ownership_out(updated)

    def _record_weigh_in(self, animal_id, weighed_at, weight_lb, supersedes_weigh_in_record_id) -> dict:
        animal_key = _require_text(animal_id, "animal_id")
        if animal_key not in self.config.animals:
            raise _ToolError("NOT_FOUND", f"animal {animal_key} does not exist", "animal_id")
        weighed_instant = _parse_instant(weighed_at, "weighed_at")
        now = self._now()
        if weighed_instant > now:
            raise _ToolError(
                "FUTURE_TIMESTAMP",
                f"weighed_at {weighed_at} is after the current time {self.config.current_time}",
                "weighed_at",
            )
        weight_amount = _weight_decimal(weight_lb)
        supersedes = _optional_text(supersedes_weigh_in_record_id, "supersedes_weigh_in_record_id")
        current = self._current_weigh_in(animal_key)
        predecessor = None
        if current is None:
            if supersedes is not None:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    f"animal {animal_key} has no current weigh-in record; supersedes_weigh_in_record_id must be null",
                    "supersedes_weigh_in_record_id",
                )
        else:
            if supersedes != current.weigh_in_record_id:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    f"animal {animal_key} current weigh-in is {current.weigh_in_record_id}; supersedes_weigh_in_record_id "
                    "must name that record",
                    "supersedes_weigh_in_record_id",
                )
            if weighed_instant < _parse_instant(current.weighed_at, "weighed_at"):
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    f"weighed_at {weighed_at} precedes the superseded weigh-in {current.weigh_in_record_id} at {current.weighed_at}",
                    "weighed_at",
                )
            predecessor = current
        record = WeighInRecord(
            weigh_in_record_id=self._next_weigh_in_id(),
            animal_id=animal_key,
            weighed_at=_normalize_instant(weighed_instant),
            weight_lb=float(weight_amount),
            weight_unit="lb",
            supersedes_weigh_in_record_id=supersedes,
            superseded_at=None,
            voided_at=None,
            void_reason=None,
        )
        if predecessor is not None:
            self.config.weigh_in_records[predecessor.weigh_in_record_id] = predecessor.model_copy(
                update={"superseded_at": self.config.current_time}
            )
        self.config.weigh_in_records[record.weigh_in_record_id] = record
        return _weigh_in_out(record)

    def _void_weigh_in(self, weigh_in_record_id, void_reason) -> dict:
        record_id = _require_text(weigh_in_record_id, "weigh_in_record_id")
        reason = _require_text(void_reason, "void_reason")
        record = self.config.weigh_in_records.get(record_id)
        if record is None:
            raise _ToolError("NOT_FOUND", f"weigh-in record {record_id} does not exist", "weigh_in_record_id")
        if record.voided_at is not None:
            raise _ToolError(
                "ALREADY_VOIDED",
                f"weigh-in record {record_id} was already voided at {record.voided_at}",
                "weigh_in_record_id",
            )
        updated = record.model_copy(update={"voided_at": self.config.current_time, "void_reason": reason})
        self.config.weigh_in_records[record_id] = updated
        return _weigh_in_out(updated)

    # ------------------------------------------------------------------ evaluation tool

    def _evaluate_eligibility(self, exhibitor_id, animal_id, exclude_roster_id) -> dict:
        exhibitor_key = _require_text(exhibitor_id, "exhibitor_id")
        animal_key = _require_text(animal_id, "animal_id")
        if exhibitor_key not in self.config.exhibitors:
            raise _ToolError("NOT_FOUND", f"exhibitor {exhibitor_key} does not exist", "exhibitor_id")
        if animal_key not in self.config.animals:
            raise _ToolError("NOT_FOUND", f"animal {animal_key} does not exist", "animal_id")
        exclude = _optional_text(exclude_roster_id, "exclude_roster_id")
        if exclude is not None and not self._roster_exists(exclude):
            raise _ToolError("NOT_FOUND", f"roster {exclude} does not exist", "exclude_roster_id")
        return self._evaluation(exhibitor_key, animal_key, exclude)

    # ---------------------------------------------------------------------- roster tools

    def _create_roster_draft(self, roster_id, exhibitor_id, animal_id) -> dict:
        rid = _require_text(roster_id, "roster_id")
        exhibitor_key = _require_text(exhibitor_id, "exhibitor_id")
        animal_key = _require_text(animal_id, "animal_id")
        if self._roster_exists(rid):
            raise _ToolError(
                "DUPLICATE_ROSTER",
                f"roster {rid} already exists; prepare a new version of that roster_id instead",
                "roster_id",
            )
        if exhibitor_key not in self.config.exhibitors:
            raise _ToolError("NOT_FOUND", f"exhibitor {exhibitor_key} does not exist", "exhibitor_id")
        if animal_key not in self.config.animals:
            raise _ToolError("NOT_FOUND", f"animal {animal_key} does not exist", "animal_id")
        self._require_evidence_for_draft(exhibitor_key, animal_key)
        blocking = self._active_roster_for_animal(animal_key, None)
        if blocking is not None:
            raise _ToolError(
                "ACTIVE_ROSTER_EXISTS",
                f"animal {animal_key} already has non-withdrawn roster {blocking}; prepare a new version of that "
                "roster_id instead of a second roster object",
                "animal_id",
            )
        derived = self._derived_fields(exhibitor_key, animal_key, rid)
        record = EligibilityRosterVersion(
            roster_id=rid,
            version=1,
            supersedes_version=None,
            fair_id=FAIR_ID,
            exhibitor_id=exhibitor_key,
            exhibitor_display_name=derived["exhibitor_display_name"],
            animal_id=animal_key,
            species=derived["species"],
            breed=derived["breed"],
            division_code=derived["division_code"],
            weigh_in_weight_lb=derived["weigh_in_weight_lb"],
            weight_unit="lb",
            eligibility_status=derived["eligibility_status"],
            roster_status="SUBMITTED",
            verified_at=derived["verified_at"],
            withdrawal_reason=None,
            draft_state="DRAFT",
            drafted_at=self.config.current_time,
            exported_at=None,
            eligibility_reasons=derived["eligibility_reasons"],
            supporting_ownership_record_ids=derived["supporting_ownership_record_ids"],
            supporting_weigh_in_record_ids=derived["supporting_weigh_in_record_ids"],
        )
        self.config.roster_versions[_roster_key(rid, 1)] = record
        return {"wire": _wire(record), "local": _local(record)}

    def _predecessor_exported_eligible(self, roster_id: str, version: int) -> bool:
        if version <= 1:
            return False
        predecessor = self._get_version(roster_id, version - 1)
        if predecessor is None:
            return False
        return (
            predecessor.draft_state == "EXPORTED"
            and predecessor.roster_status == "SUBMITTED"
            and predecessor.eligibility_status == "ELIGIBLE"
        )

    def _refresh_roster_draft(self, roster_id, version) -> dict:
        record = self._require_roster(roster_id, version)
        if record.version != self._highest_version(record.roster_id):
            raise _ToolError(
                "NOT_HIGHEST_VERSION",
                f"roster {record.roster_id} version {record.version} is not the highest local version "
                f"({self._highest_version(record.roster_id)}); refresh that version instead",
                "version",
            )
        if record.draft_state != "DRAFT":
            raise _ToolError(
                "NOT_A_DRAFT",
                f"roster {record.roster_id} version {record.version} is already exported and cannot be refreshed; "
                "prepare a correction or a withdrawal version",
                "version",
            )
        if record.roster_status != "SUBMITTED":
            raise _ToolError(
                "INVALID_STATE",
                f"roster {record.roster_id} version {record.version} is a WITHDRAWN draft; export or discard it",
                "version",
            )
        self._require_evidence_for_draft(record.exhibitor_id, record.animal_id)
        derived = self._derived_fields(record.exhibitor_id, record.animal_id, record.roster_id)
        if self._predecessor_exported_eligible(record.roster_id, record.version) and derived["eligibility_status"] != "ELIGIBLE":
            raise _ToolError(
                "DOWNGRADE_NOT_ALLOWED",
                f"predecessor version {record.version - 1} was exported as ELIGIBLE and current evidence now yields "
                f"{derived['eligibility_status']}; discard this draft and prepare a withdrawal version instead",
                "version",
            )
        updated = record.model_copy(
            update={
                "exhibitor_display_name": derived["exhibitor_display_name"],
                "species": derived["species"],
                "breed": derived["breed"],
                "division_code": derived["division_code"],
                "weigh_in_weight_lb": derived["weigh_in_weight_lb"],
                "eligibility_status": derived["eligibility_status"],
                "verified_at": derived["verified_at"],
                "eligibility_reasons": derived["eligibility_reasons"],
                "supporting_ownership_record_ids": derived["supporting_ownership_record_ids"],
                "supporting_weigh_in_record_ids": derived["supporting_weigh_in_record_ids"],
            }
        )
        self.config.roster_versions[_roster_key(record.roster_id, record.version)] = updated
        return {"wire": _wire(updated), "local": _local(updated)}

    def _prepare_roster_correction(self, roster_id) -> dict:
        rid = _require_text(roster_id, "roster_id")
        if not self._roster_exists(rid):
            raise _ToolError("NOT_FOUND", f"roster {rid} does not exist", "roster_id")
        highest_version = self._highest_version(rid)
        highest = self._get_version(rid, highest_version)
        if highest.draft_state != "EXPORTED":
            raise _ToolError(
                "DRAFT_PENDING",
                f"roster {rid} version {highest_version} is an unsent draft; export or discard it before preparing a correction",
                "roster_id",
            )
        if highest.roster_status != "SUBMITTED":
            raise _ToolError(
                "ROSTER_TERMINAL",
                f"roster {rid} version {highest_version} is already WITHDRAWN; re-entry requires a new roster_id",
                "roster_id",
            )
        self._require_evidence_for_draft(highest.exhibitor_id, highest.animal_id)
        derived = self._derived_fields(highest.exhibitor_id, highest.animal_id, rid)
        if highest.eligibility_status == "ELIGIBLE" and derived["eligibility_status"] != "ELIGIBLE":
            raise _ToolError(
                "DOWNGRADE_NOT_ALLOWED",
                f"roster {rid} version {highest_version} was exported as ELIGIBLE and current evidence now yields "
                f"{derived['eligibility_status']}; prepare a withdrawal version instead",
                "roster_id",
            )
        record = EligibilityRosterVersion(
            roster_id=rid,
            version=highest_version + 1,
            supersedes_version=highest_version,
            fair_id=FAIR_ID,
            exhibitor_id=highest.exhibitor_id,
            exhibitor_display_name=derived["exhibitor_display_name"],
            animal_id=highest.animal_id,
            species=derived["species"],
            breed=derived["breed"],
            division_code=derived["division_code"],
            weigh_in_weight_lb=derived["weigh_in_weight_lb"],
            weight_unit="lb",
            eligibility_status=derived["eligibility_status"],
            roster_status="SUBMITTED",
            verified_at=derived["verified_at"],
            withdrawal_reason=None,
            draft_state="DRAFT",
            drafted_at=self.config.current_time,
            exported_at=None,
            eligibility_reasons=derived["eligibility_reasons"],
            supporting_ownership_record_ids=derived["supporting_ownership_record_ids"],
            supporting_weigh_in_record_ids=derived["supporting_weigh_in_record_ids"],
        )
        self.config.roster_versions[_roster_key(rid, record.version)] = record
        return {"wire": _wire(record), "local": _local(record)}

    def _prepare_roster_withdrawal(self, roster_id, withdrawal_reason) -> dict:
        rid = _require_text(roster_id, "roster_id")
        reason = _require_text(withdrawal_reason, "withdrawal_reason")
        if not self._roster_exists(rid):
            raise _ToolError("NOT_FOUND", f"roster {rid} does not exist", "roster_id")
        highest_version = self._highest_version(rid)
        highest = self._get_version(rid, highest_version)
        if highest.draft_state != "EXPORTED":
            raise _ToolError(
                "DRAFT_PENDING",
                f"roster {rid} version {highest_version} is an unsent draft; export or discard it before preparing a withdrawal",
                "roster_id",
            )
        if highest.roster_status != "SUBMITTED":
            raise _ToolError(
                "ROSTER_TERMINAL",
                f"roster {rid} version {highest_version} is already WITHDRAWN; the roster is terminal and re-entry "
                "requires a new roster_id",
                "roster_id",
            )
        record = EligibilityRosterVersion(
            roster_id=rid,
            version=highest_version + 1,
            supersedes_version=highest_version,
            fair_id=FAIR_ID,
            exhibitor_id=highest.exhibitor_id,
            exhibitor_display_name=highest.exhibitor_display_name,
            animal_id=highest.animal_id,
            species=highest.species,
            breed=highest.breed,
            division_code=highest.division_code,
            weigh_in_weight_lb=highest.weigh_in_weight_lb,
            weight_unit="lb",
            eligibility_status=highest.eligibility_status,
            roster_status="WITHDRAWN",
            verified_at=highest.verified_at,
            withdrawal_reason=reason,
            draft_state="DRAFT",
            drafted_at=self.config.current_time,
            exported_at=None,
            eligibility_reasons=list(highest.eligibility_reasons),
            supporting_ownership_record_ids=list(highest.supporting_ownership_record_ids),
            supporting_weigh_in_record_ids=list(highest.supporting_weigh_in_record_ids),
        )
        self.config.roster_versions[_roster_key(rid, record.version)] = record
        return {"wire": _wire(record), "local": _local(record)}

    def _discard_roster_draft(self, roster_id, version) -> dict:
        record = self._require_roster(roster_id, version)
        if record.draft_state != "DRAFT":
            raise _ToolError(
                "EXPORTED_NOT_DISCARDABLE",
                f"roster {record.roster_id} version {record.version} is exported; retire it with a later WITHDRAWN "
                "version instead of discarding",
                "version",
            )
        if record.version != self._highest_version(record.roster_id):
            raise _ToolError(
                "NOT_HIGHEST_VERSION",
                f"roster {record.roster_id} version {record.version} is not the highest local version; discard the "
                "highest draft instead",
                "version",
            )
        del self.config.roster_versions[_roster_key(record.roster_id, record.version)]
        return {"roster_id": record.roster_id, "version": record.version, "discarded": True}

    def _export_eligibility_roster(self, roster_id, version) -> dict:
        record = self._require_roster(roster_id, version)
        rid = record.roster_id
        if record.draft_state == "EXPORTED":
            raise _ToolError(
                "ALREADY_EXPORTED",
                f"Roster {rid} version {record.version} has already been exported at {record.exported_at}",
                "version",
            )
        highest_version = self._highest_version(rid)
        if record.version != highest_version:
            raise _ToolError(
                "NOT_HIGHEST_VERSION",
                f"roster {rid} version {record.version} is not the highest local version ({highest_version}); "
                "export that version instead",
                "version",
            )
        if record.version == 1:
            if record.supersedes_version is not None:
                raise _ToolError(
                    "VERSION_STRUCTURE",
                    f"roster {rid} version 1 must have supersedes_version null, not {record.supersedes_version}",
                    "version",
                )
        else:
            if record.supersedes_version != record.version - 1:
                raise _ToolError(
                    "VERSION_STRUCTURE",
                    f"roster {rid} version {record.version} must have supersedes_version {record.version - 1}, "
                    f"not {record.supersedes_version}",
                    "version",
                )
            if self._get_version(rid, record.version - 1) is None:
                raise _ToolError(
                    "VERSION_STRUCTURE",
                    f"roster {rid} version {record.version} cites predecessor {record.version - 1}, which is not stored "
                    "locally; versions must be contiguous",
                    "version",
                )

        if record.roster_status == "WITHDRAWN":
            if not record.withdrawal_reason:
                raise _ToolError(
                    "MISSING_WITHDRAWAL_REASON",
                    f"roster {rid} version {record.version} is a withdrawal and needs a non-empty withdrawal_reason",
                    "withdrawal_reason",
                )
        else:
            if record.withdrawal_reason is not None:
                raise _ToolError(
                    "INVALID_STATE",
                    f"roster {rid} version {record.version} is SUBMITTED and must have withdrawal_reason null",
                    "withdrawal_reason",
                )
            if self._current_weigh_in(record.animal_id) is None:
                raise _ToolError(
                    "MISSING_WEIGH_IN",
                    f"animal {record.animal_id} has no current weigh-in record, so weigh_in_weight_lb cannot be supported",
                    "animal_id",
                )
            evaluation = self._evaluation(record.exhibitor_id, record.animal_id, rid)
            mismatch_field = None
            detail = ""
            if record.exhibitor_display_name != self.config.exhibitors[record.exhibitor_id].exhibitor_display_name:
                mismatch_field = "exhibitor_display_name"
                detail = (
                    f"stored {record.exhibitor_display_name!r} but current evidence yields "
                    f"{self.config.exhibitors[record.exhibitor_id].exhibitor_display_name!r}"
                )
            elif record.species != evaluation["species"]:
                mismatch_field = "species"
                detail = f"stored {record.species!r} but current evidence yields {evaluation['species']!r}"
            elif record.breed != self.config.animals[record.animal_id].breed:
                mismatch_field = "breed"
                detail = (
                    f"stored {record.breed!r} but current evidence yields "
                    f"{self.config.animals[record.animal_id].breed!r}"
                )
            elif record.division_code != evaluation["division_code"]:
                mismatch_field = "division_code"
                detail = f"stored {record.division_code!r} but current evidence yields {evaluation['division_code']!r}"
            elif Decimal(str(record.weigh_in_weight_lb)) != Decimal(str(evaluation["official_weight_lb"])):
                mismatch_field = "weigh_in_weight_lb"
                detail = (
                    f"stored {record.weigh_in_weight_lb} but the current official weigh-in is "
                    f"{evaluation['official_weight_lb']}"
                )
            elif record.eligibility_status != evaluation["eligibility_status"]:
                mismatch_field = "eligibility_status"
                detail = (
                    f"stored {record.eligibility_status!r} but current evidence yields "
                    f"{evaluation['eligibility_status']!r}"
                )
            elif list(record.eligibility_reasons) != list(evaluation["eligibility_reasons"]):
                mismatch_field = "eligibility_reasons"
                detail = (
                    f"stored {record.eligibility_reasons} but current evidence yields "
                    f"{evaluation['eligibility_reasons']}"
                )
            elif record.eligibility_status == "PENDING" and record.verified_at is not None:
                mismatch_field = "verified_at"
                detail = f"a PENDING version must carry verified_at null, not {record.verified_at}"
            elif record.eligibility_status != "PENDING" and record.verified_at is None:
                mismatch_field = "verified_at"
                detail = f"an {record.eligibility_status} version needs a verified_at instant"
            if mismatch_field is not None:
                raise _ToolError(
                    "STALE_DRAFT",
                    f"roster {rid} version {record.version} is stale on {mismatch_field}: {detail}; call "
                    "refresh_roster_draft first",
                    mismatch_field,
                )

        if self._predecessor_exported_eligible(rid, record.version):
            if record.roster_status != "WITHDRAWN" and record.eligibility_status != "ELIGIBLE":
                raise _ToolError(
                    "DOWNGRADE_NOT_ALLOWED",
                    f"roster {rid} version {record.version - 1} was exported as ELIGIBLE; version {record.version} "
                    f"cannot be delivered as {record.eligibility_status}. Prepare a WITHDRAWN version instead",
                    "eligibility_status",
                )

        updated = record.model_copy(
            update={"draft_state": "EXPORTED", "exported_at": self.config.current_time}
        )
        self.config.roster_versions[_roster_key(rid, record.version)] = updated
        return _wire(updated)

    # ------------------------------------------------------------------- readback tools

    def _get_eligibility_roster(self, roster_id, version) -> dict:
        record = self._require_roster(roster_id, version)
        return {"wire": _wire(record), "local": _local(record)}

    def _list_eligibility_rosters(self, roster_id, animal_id, exhibitor_id, eligibility_status,
                                  roster_status, current_only, page, page_size) -> dict:
        rid_filter = _optional_text(roster_id, "roster_id")
        animal_filter = _optional_text(animal_id, "animal_id")
        exhibitor_filter = _optional_text(exhibitor_id, "exhibitor_id")
        if eligibility_status is not None and eligibility_status not in (
            "ELIGIBLE", "INELIGIBLE", "PENDING", "WITHDRAWN"
        ):
            raise _ToolError(
                "INVALID_ARGUMENT",
                "eligibility_status must be ELIGIBLE, INELIGIBLE, PENDING or WITHDRAWN",
                "eligibility_status",
            )
        if roster_status is not None and roster_status not in ("SUBMITTED", "WITHDRAWN"):
            raise _ToolError("INVALID_ARGUMENT", "roster_status must be SUBMITTED or WITHDRAWN", "roster_status")
        only_current = _require_bool(current_only if current_only is not None else False, "current_only")

        rows = sorted(self.config.roster_versions.values(), key=lambda r: (r.roster_id, r.version))
        items: List[dict] = []
        for record in rows:
            is_current = record.version == self._highest_version(record.roster_id)
            if only_current and not is_current:
                continue
            if rid_filter is not None and record.roster_id != rid_filter:
                continue
            if animal_filter is not None and record.animal_id != animal_filter:
                continue
            if exhibitor_filter is not None and record.exhibitor_id != exhibitor_filter:
                continue
            if eligibility_status is not None and record.eligibility_status != eligibility_status:
                continue
            if roster_status is not None and record.roster_status != roster_status:
                continue
            items.append(_roster_item(record, is_current))
        return _paginate(items, page, page_size)

    def _list_exhibitors(self, exhibitor_id, member_organization, membership_program, membership_verified,
                         page, page_size) -> dict:
        id_filter = _optional_text(exhibitor_id, "exhibitor_id")
        org_filter = _optional_text(member_organization, "member_organization")
        if membership_program is not None and membership_program not in ("4H", "FFA", "DUAL"):
            raise _ToolError("INVALID_ARGUMENT", "membership_program must be 4H, FFA or DUAL", "membership_program")
        verified_filter = None
        if membership_verified is not None:
            verified_filter = _require_bool(membership_verified, "membership_verified")

        items: List[dict] = []
        for key in sorted(self.config.exhibitors):
            record = self.config.exhibitors[key]
            if id_filter is not None and record.exhibitor_id != id_filter:
                continue
            if org_filter is not None and record.member_organization != org_filter:
                continue
            if membership_program is not None and record.membership_program != membership_program:
                continue
            if verified_filter is not None and record.membership_verified != verified_filter:
                continue
            items.append(_exhibitor_out(record))
        return _paginate(items, page, page_size)

    def _list_animals(self, animal_id, species, exhibitor_id, page, page_size) -> dict:
        id_filter = _optional_text(animal_id, "animal_id")
        if species is not None and species not in SPECIES_TO_DIVISION:
            raise _ToolError("INVALID_ARGUMENT", "species must be BEEF, SWINE, SHEEP or GOAT", "species")
        owner_filter = _optional_text(exhibitor_id, "exhibitor_id")

        items: List[dict] = []
        for key in sorted(self.config.animals):
            record = self.config.animals[key]
            if id_filter is not None and record.animal_id != id_filter:
                continue
            if species is not None and record.species != species:
                continue
            current = self._current_ownership(record.animal_id)
            owner_id = current.exhibitor_id if current is not None else None
            if owner_filter is not None and owner_id != owner_filter:
                continue
            item = _animal_out(record)
            item["current_owner_exhibitor_id"] = owner_id
            items.append(item)
        return _paginate(items, page, page_size)

    def _get_animal_evidence(self, animal_id) -> dict:
        key = _require_text(animal_id, "animal_id")
        if key not in self.config.animals:
            raise _ToolError("NOT_FOUND", f"animal {key} does not exist", "animal_id")
        ownership_rows = sorted(
            (r for r in self.config.ownership_records.values() if r.animal_id == key),
            key=lambda r: (r.verified_at, r.ownership_record_id),
        )
        weigh_in_rows = sorted(
            (r for r in self.config.weigh_in_records.values() if r.animal_id == key),
            key=lambda r: (r.weighed_at, r.weigh_in_record_id),
        )
        return {
            "animal": _animal_out(self.config.animals[key]),
            "ownership_records": [_ownership_out(r) for r in ownership_rows],
            "weigh_in_records": [_weigh_in_out(r) for r in weigh_in_rows],
        }

    # ------------------------------------------------------------------- public tools

    @tool
    def create_exhibitor(
        self,
        exhibitor_id: str,
        exhibitor_display_name: str,
        date_of_birth: DateText,
        member_organization: str,
        membership_program: Literal["4H", "FFA", "DUAL"],
        membership_verified: bool,
        membership_verified_at: Optional[DateTimeText],
    ) -> dict:
        """Register a new 2026 youth exhibitor before ownership and roster work.

        Args:
            exhibitor_id: Exact case-sensitive identifier such as EXH-2001; must be unused.
            exhibitor_display_name: Name carried into roster versions prepared from this exhibitor.
            date_of_birth: Birth date as YYYY-MM-DD; age on 2026-01-01 must be 8 through 18.
            member_organization: 4-H club or FFA chapter name, stored exactly.
            membership_program: 4H, FFA or DUAL.
            membership_verified: Whether 2026 youth membership and project/SAE basis is verified.
            membership_verified_at: ISO 8601 timezone-aware verification instant; required when
                membership_verified is true and null when false, never after the current time.

        Returns:
            The stored exhibitor with program_year 2026 and derived member_age_as_of_jan_1, or an
            error envelope leaving state unchanged.
        """
        return _guard(
            self._create_exhibitor,
            exhibitor_id,
            exhibitor_display_name,
            date_of_birth,
            member_organization,
            membership_program,
            membership_verified,
            membership_verified_at,
        )

    @tool
    def update_exhibitor(
        self,
        exhibitor_id: str,
        exhibitor_display_name: str,
        date_of_birth: DateText,
        member_organization: str,
        membership_program: Literal["4H", "FFA", "DUAL"],
        membership_verified: bool,
        membership_verified_at: Optional[DateTimeText],
    ) -> dict:
        """Replace an exhibitor's mutable membership facts in full.

        Args:
            exhibitor_id: Existing exact exhibitor identifier; immutable.
            exhibitor_display_name: Replacement display name.
            date_of_birth: Replacement birth date as YYYY-MM-DD; age on 2026-01-01 must stay 8 through 18.
            member_organization: Replacement club or chapter name.
            membership_program: Replacement program: 4H, FFA or DUAL.
            membership_verified: Replacement verification state.
            membership_verified_at: Verification instant; non-null when verified, null when not,
                never after the current time.

        Returns:
            The updated exhibitor record. Exported roster versions are untouched; existing drafts go
            stale and must be refreshed or discarded. Unknown IDs return an error with no write.
        """
        return _guard(
            self._update_exhibitor,
            exhibitor_id,
            exhibitor_display_name,
            date_of_birth,
            member_organization,
            membership_program,
            membership_verified,
            membership_verified_at,
        )

    @tool
    def create_animal(
        self,
        animal_id: str,
        species: Literal["BEEF", "SWINE", "SHEEP", "GOAT"],
        breed: str,
        primary_id_type: Literal["EAR_TAG", "RFID", "TATTOO", "SCRAPIE_TAG"],
        primary_id_value: str,
        secondary_id_value: Optional[str],
    ) -> dict:
        """Register a market animal and its identification evidence.

        Args:
            animal_id: Exact case-sensitive identifier such as ANI-2099; must be unused.
            species: BEEF, SWINE, SHEEP or GOAT; maps to MARKET_STEER, MARKET_HOG, MARKET_LAMB or MARKET_GOAT.
            breed: Uppercase breed code such as CROSSBRED, stored verbatim and never gating eligibility.
            primary_id_type: EAR_TAG, RFID, TATTOO or SCRAPIE_TAG.
            primary_id_value: Primary official identification value; unique across all animals.
            secondary_id_value: Optional secondary identification value, or null.

        Returns:
            The stored animal record, or an error envelope for a duplicate identifier or identification
            value with no state change.
        """
        return _guard(
            self._create_animal,
            animal_id,
            species,
            breed,
            primary_id_type,
            primary_id_value,
            secondary_id_value,
        )

    @tool
    def update_animal(
        self,
        animal_id: str,
        species: Literal["BEEF", "SWINE", "SHEEP", "GOAT"],
        breed: str,
        primary_id_type: Literal["EAR_TAG", "RFID", "TATTOO", "SCRAPIE_TAG"],
        primary_id_value: str,
        secondary_id_value: Optional[str],
    ) -> dict:
        """Replace an animal's species, breed and identification evidence in full.

        Args:
            animal_id: Existing exact animal identifier; immutable.
            species: Replacement species: BEEF, SWINE, SHEEP or GOAT; a change moves the derived division.
            breed: Replacement uppercase breed code.
            primary_id_type: Replacement identification type: EAR_TAG, RFID, TATTOO or SCRAPIE_TAG.
            primary_id_value: Replacement primary identification value; unique across all animals.
            secondary_id_value: Replacement secondary identification value, or null.

        Returns:
            The updated animal record. Exported roster versions are untouched; drafts go stale and
            exported rosters need a correction or withdrawal version. Unknown IDs return an error.
        """
        return _guard(
            self._update_animal,
            animal_id,
            species,
            breed,
            primary_id_type,
            primary_id_value,
            secondary_id_value,
        )

    @tool
    def record_ownership(
        self,
        animal_id: str,
        exhibitor_id: str,
        ownership_type: Literal["OWNED", "FAMILY_OWNED", "LEASED"],
        possession_start_date: DateText,
        verified_by: str,
        verified_at: DateTimeText,
    ) -> dict:
        """Record current ownership or possession evidence linking one animal to one exhibitor.

        Args:
            animal_id: Existing animal whose ownership is evidenced.
            exhibitor_id: Existing exhibitor claimed as owner or possessor.
            ownership_type: OWNED, FAMILY_OWNED or LEASED.
            possession_start_date: America/Chicago date YYYY-MM-DD when continuous possession began;
                not after the current America/Chicago date.
            verified_by: Name or office of the verifier.
            verified_at: ISO 8601 timezone-aware verification instant, not after the current time and
                not on an America/Chicago date before the possession start date.

        Returns:
            The stored ownership record with its server-created ownership_record_id, or an error
            envelope when the animal already has a current ownership record.
        """
        return _guard(
            self._record_ownership,
            animal_id,
            exhibitor_id,
            ownership_type,
            possession_start_date,
            verified_by,
            verified_at,
        )

    @tool
    def void_ownership_record(self, ownership_record_id: str, void_reason: str) -> dict:
        """Retire mistaken or unsupported ownership evidence without deleting its history.

        Args:
            ownership_record_id: Existing non-voided ownership record to retire.
            void_reason: Reason the evidence is being voided.

        Returns:
            The voided record with voided_at and void_reason filled in. The animal then has no current
            ownership record until a replacement is recorded; rosters are not touched.
        """
        return _guard(self._void_ownership_record, ownership_record_id, void_reason)

    @tool
    def record_weigh_in(
        self,
        animal_id: str,
        weighed_at: DateTimeText,
        weight_lb: float,
        supersedes_weigh_in_record_id: Optional[str],
    ) -> dict:
        """Record an official scale weight that supplies the roster weight and band decision.

        Args:
            animal_id: Existing animal being weighed.
            weighed_at: ISO 8601 timezone-aware weighing instant, not after the current time and not
                before a superseded predecessor's weighed_at.
            weight_lb: Positive decimal pounds at one decimal place; only one decimal is accepted.
            supersedes_weigh_in_record_id: The current weigh-in record being replaced, or null when the
                animal has no current weigh-in.

        Returns:
            The stored weigh-in record with its server-created weigh_in_record_id; the superseded
            predecessor keeps its history with superseded_at set.
        """
        return _guard(self._record_weigh_in, animal_id, weighed_at, weight_lb, supersedes_weigh_in_record_id)

    @tool
    def void_weigh_in(self, weigh_in_record_id: str, void_reason: str) -> dict:
        """Retire a wrong weigh-in so it no longer supplies the official weight.

        Args:
            weigh_in_record_id: Existing non-voided weigh-in record to retire.
            void_reason: Reason the weigh-in is being voided.

        Returns:
            The voided record with voided_at and void_reason filled in. If it was the current weight the
            animal has none until a replacement weigh-in is recorded.
        """
        return _guard(self._void_weigh_in, weigh_in_record_id, void_reason)

    @tool
    def evaluate_eligibility(self, exhibitor_id: str, animal_id: str, exclude_roster_id: Optional[str]) -> dict:
        """Preview eligibility, reasons and division configuration before drafting a roster.

        Args:
            exhibitor_id: Existing exhibitor to evaluate.
            animal_id: Existing animal to evaluate.
            exclude_roster_id: Existing roster object to exclude from the active-roster and head-cap
                checks, or null for a new roster.

        Returns:
            The derived division_code, official_weight_lb, current evidence record IDs, computed
            eligibility_status with its reasons, head_cap_count against the division cap, any
            blocking_roster_id for the animal, and the division_requirement row used. Nothing is written.
        """
        return _guard(self._evaluate_eligibility, exhibitor_id, animal_id, exclude_roster_id)

    @tool
    def create_roster_draft(self, roster_id: str, exhibitor_id: str, animal_id: str) -> dict:
        """Create version 1 of a new roster object as an unsent draft from current evidence.

        Args:
            roster_id: New exact roster object identifier such as ROST-2026-0100; must be unused.
            exhibitor_id: Existing exhibitor subject of the roster.
            animal_id: Existing animal subject of the roster.

        Returns:
            The draft's 16-key wire plus local draft_state, drafted_at, eligibility_reasons and support
            record IDs. Refused when the animal has no current weigh-in, current ownership names another
            exhibitor, or the animal already has a non-withdrawn roster object.
        """
        return _guard(self._create_roster_draft, roster_id, exhibitor_id, animal_id)

    @tool
    def refresh_roster_draft(self, roster_id: str, version: int) -> dict:
        """Recompute an unsent SUBMITTED draft from current evidence, keeping its version identity.

        Args:
            roster_id: Existing roster object identifier.
            version: Existing highest unsent draft version to recompute.

        Returns:
            The recomputed wire and local metadata. Refused without change when the version is not the
            highest unsent SUBMITTED draft, the animal has no current weigh-in, ownership names another
            exhibitor, or an ELIGIBLE predecessor would be downgraded.
        """
        return _guard(self._refresh_roster_draft, roster_id, version)

    @tool
    def prepare_roster_correction(self, roster_id: str) -> dict:
        """Prepare the next unsent version of an exported, non-terminal roster after corrected evidence.

        Args:
            roster_id: Existing roster object identifier whose highest local version is exported and SUBMITTED.

        Returns:
            The new unsent draft wire with version incremented and supersedes_version naming the prior
            export, plus local metadata. Refused without change when a draft is pending, the roster is
            already withdrawn, evidence is missing, or an ELIGIBLE export would be downgraded.
        """
        return _guard(self._prepare_roster_correction, roster_id)

    @tool
    def prepare_roster_withdrawal(self, roster_id: str, withdrawal_reason: str) -> dict:
        """Prepare the next unsent version that withdraws an exported roster to the fair board.

        Args:
            roster_id: Existing roster object identifier whose highest local version is exported and SUBMITTED.
            withdrawal_reason: Non-empty business reason recorded on the WITHDRAWN wire.

        Returns:
            The new unsent withdrawal draft: prior wire values with roster_status WITHDRAWN, the reason,
            and the preserved eligibility_status and verified_at. A terminal roster is refused.
        """
        return _guard(self._prepare_roster_withdrawal, roster_id, withdrawal_reason)

    @tool
    def discard_roster_draft(self, roster_id: str, version: int) -> dict:
        """Delete an unsent roster draft so it leaves no wire trace and its version number is reusable.

        Args:
            roster_id: Roster object owning the unsent draft.
            version: Existing unsent draft version; must be the highest local version.

        Returns:
            A confirmation with roster_id, version and discarded true. Exported or non-highest versions
            are refused with no write.
        """
        return _guard(self._discard_roster_draft, roster_id, version)

    @tool
    def export_eligibility_roster(self, roster_id: str, version: int) -> dict:
        """Emit one unsent roster version as the bare eligibility-roster wire to CedarCountyFairBoard.

        Args:
            roster_id: Existing roster object identifier.
            version: Highest local unsent draft version to export.

        Returns:
            The 16-key wire exactly as stored; the version becomes EXPORTED with exported_at recorded
            locally. Re-export, stale drafts, downgrades, missing weigh-ins and unsupported ELIGIBLE or
            PENDING versions return an error envelope with no write.
        """
        return _guard(self._export_eligibility_roster, roster_id, version)

    @tool
    def get_eligibility_roster(self, roster_id: str, version: int) -> dict:
        """Read one roster version exactly as exported together with its local metadata.

        Args:
            roster_id: Existing roster object identifier.
            version: Existing version number, including superseded, withdrawn and unsent versions.

        Returns:
            An object whose wire holds exactly the 16 shared wire keys and whose local holds draft_state,
            drafted_at, exported_at, eligibility_reasons and the supporting ownership and weigh-in IDs.
        """
        return _guard(self._get_eligibility_roster, roster_id, version)

    @tool
    def list_eligibility_rosters(
        self,
        roster_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        exhibitor_id: Optional[str] = None,
        eligibility_status: Optional[Literal["ELIGIBLE", "INELIGIBLE", "PENDING", "WITHDRAWN"]] = None,
        roster_status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List roster versions, including drafts, superseded versions and terminal withdrawals.

        Args:
            roster_id: Optional exact roster object filter.
            animal_id: Optional exact animal filter.
            exhibitor_id: Optional exact exhibitor filter.
            eligibility_status: Optional filter: ELIGIBLE, INELIGIBLE, PENDING or WITHDRAWN.
            roster_status: Optional filter: SUBMITTED or WITHDRAWN.
            current_only: When true return only the highest local version per roster_id; default false.
            page: One-based result page; default 1.
            page_size: Results per page, default 20 and maximum 100.

        Returns:
            items sorted by roster_id then version, each with wire, local and is_current, plus page,
            page_size and total.
        """
        return _guard(
            self._list_eligibility_rosters,
            roster_id,
            animal_id,
            exhibitor_id,
            eligibility_status,
            roster_status,
            current_only,
            page,
            page_size,
        )

    @tool
    def list_exhibitors(
        self,
        exhibitor_id: Optional[str] = None,
        member_organization: Optional[str] = None,
        membership_program: Optional[Literal["4H", "FFA", "DUAL"]] = None,
        membership_verified: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List exhibitor membership records used by ownership and roster work.

        Args:
            exhibitor_id: Optional exact exhibitor identifier filter.
            member_organization: Optional exact club or chapter name filter.
            membership_program: Optional filter: 4H, FFA or DUAL.
            membership_verified: Optional verification-state filter.
            page: One-based result page; default 1.
            page_size: Results per page, default 20 and maximum 100.

        Returns:
            items sorted by exhibitor_id with the full exhibitor record including program_year 2026 and
            member_age_as_of_jan_1, plus page, page_size and total.
        """
        return _guard(
            self._list_exhibitors,
            exhibitor_id,
            member_organization,
            membership_program,
            membership_verified,
            page,
            page_size,
        )

    @tool
    def list_animals(
        self,
        animal_id: Optional[str] = None,
        species: Optional[Literal["BEEF", "SWINE", "SHEEP", "GOAT"]] = None,
        exhibitor_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List market animals with identification evidence and their current owner.

        Args:
            animal_id: Optional exact animal identifier filter.
            species: Optional filter: BEEF, SWINE, SHEEP or GOAT.
            exhibitor_id: Optional filter on the animal's current non-voided ownership record.
            page: One-based result page; default 1.
            page_size: Results per page, default 20 and maximum 100.

        Returns:
            items sorted by animal_id with the animal fields plus current_owner_exhibitor_id (null when
            no current ownership exists), and page, page_size and total.
        """
        return _guard(self._list_animals, animal_id, species, exhibitor_id, page, page_size)

    @tool
    def get_animal_evidence(self, animal_id: str) -> dict:
        """Read every ownership and weigh-in record for one animal, including retired history.

        Args:
            animal_id: Existing animal identifier whose evidence is read.

        Returns:
            The animal, all ownership_records sorted by verified_at then record ID, and all
            weigh_in_records sorted by weighed_at then record ID; voided and superseded rows remain.
        """
        return _guard(self._get_animal_evidence, animal_id)


TOOL_CLASS = PrairieYouthLivestock

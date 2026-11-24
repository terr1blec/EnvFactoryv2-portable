"""Cornerstone Pantry: TEFAP partner-agency workspace for Harvest Bend, Wisconsin.

One signed-in operator (the Cornerstone Pantry director, pantry CP-003, program
TEFAP-WI) drafts and exports versioned agency orders, imports the food bank's
shipment manifests and the carrier's delivery confirmations, signs receipts,
records household distributions, and exports versioned monthly distribution
reports.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Shared reference vocabulary (closed catalogs)
# ---------------------------------------------------------------------------

COMMODITY_CODES: List[str] = ["PRODUCE", "DAIRY", "PROTEIN", "SHELF_STABLE", "BAKERY"]
TEMPERATURE_ZONES: List[str] = ["REFRIGERATED", "FROZEN", "AMBIENT"]
PROGRAM_SOURCES: List[str] = ["TEFAP", "OTHER"]
DISPOSITIONS: List[str] = ["ACCEPTED", "ACCEPTED_WITH_HOLD", "REJECTED"]
WEEKDAY_INDEX: Dict[str, int] = {
    "MONDAY": 0,
    "TUESDAY": 1,
    "WEDNESDAY": 2,
    "THURSDAY": 3,
    "FRIDAY": 4,
    "SATURDAY": 5,
    "SUNDAY": 6,
}

CommodityCode = Literal["PRODUCE", "DAIRY", "PROTEIN", "SHELF_STABLE", "BAKERY"]
TemperatureZone = Literal["REFRIGERATED", "FROZEN", "AMBIENT"]
ProgramSource = Literal["TEFAP", "OTHER"]
DispositionCode = Literal["ACCEPTED", "ACCEPTED_WITH_HOLD", "REJECTED"]


# ---------------------------------------------------------------------------
# Errors and small validation helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """Internal control-flow error converted into the public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _json_type(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _build(model_cls, **kwargs):
    try:
        return model_cls(**kwargs)
    except ValidationError as exc:
        errors = exc.errors()
        first = errors[0] if errors else {"msg": "invalid value", "loc": ()}
        loc = ".".join(str(part) for part in first.get("loc", ()))
        raise _Refusal(
            "INVALID_ARGUMENT",
            "Invalid %s value%s: %s" % (model_cls.__name__, (" at " + loc) if loc else "", first.get("msg", "invalid value")),
            loc or None,
        )


def _as_str(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a string, got %s" % (field, _json_type(value)), field)
    if not allow_empty and value == "":
        raise _Refusal("INVALID_ARGUMENT", "%s must be a non-empty string" % field, field)
    return value


def _as_optional_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _as_str(value, field)


def _as_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", "%s must be an integer, got %s" % (field, _json_type(value)), field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", "%s must be at least %d, got %d" % (field, minimum, value), field)
    if maximum is not None and value > maximum:
        raise _Refusal("INVALID_ARGUMENT", "%s must be at most %d, got %d" % (field, maximum, value), field)
    return value


def _as_optional_int(value, field: str) -> Optional[int]:
    if value is None:
        return None
    return _as_int(value, field)


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a boolean, got %s" % (field, _json_type(value)), field)
    return value


def _as_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a number, got %s" % (field, _json_type(value)), field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a finite number, got %r" % (field, value), field)
    return number


def _as_temperature(value, field: str) -> float:
    number = _as_number(value, field)
    scaled = number * 10.0
    if abs(scaled - round(scaled)) > 1e-9:
        raise _Refusal(
            "INVALID_ARGUMENT",
            "%s must be degrees Fahrenheit to at most one decimal place, got %r" % (field, value),
            field,
        )
    return round(number, 1)


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _as_date(value, field: str) -> date:
    text = _as_str(value, field)
    if not _DATE_RE.match(text):
        raise _Refusal("INVALID_ARGUMENT", "%s must be a YYYY-MM-DD calendar date, got %r" % (field, text), field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _Refusal("INVALID_ARGUMENT", "%s is not a valid calendar date: %r" % (field, text), field)


def _parse_utc(text: str) -> datetime:
    """Parse an ISO 8601 timestamp into an aware UTC datetime (raises ValueError)."""
    raw = text
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        raise ValueError("timestamp has no UTC offset")
    return parsed.astimezone(timezone.utc)


def _as_utc_ts(value, field: str) -> datetime:
    text = _as_str(value, field)
    try:
        parsed = _parse_utc(text)
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            "%s must be an ISO 8601 UTC timestamp such as 2026-03-09T15:40:00Z, got %r" % (field, text),
            field,
        )
    return parsed


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> int:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return 1 + offset + 7 * (n - 1)


def _chicago_offset(utc_dt: datetime) -> timedelta:
    """America/Chicago UTC offset for an instant, using the US DST rules."""
    year = utc_dt.year
    dst_start_day = _nth_weekday_of_month(year, 3, 6, 2)  # second Sunday in March
    dst_end_day = _nth_weekday_of_month(year, 11, 6, 1)  # first Sunday in November
    dst_start = datetime(year, 3, dst_start_day, 8, 0, tzinfo=timezone.utc)  # 02:00 CST
    dst_end = datetime(year, 11, dst_end_day, 7, 0, tzinfo=timezone.utc)  # 02:00 CDT
    if dst_start <= utc_dt < dst_end:
        return timedelta(hours=-5)
    return timedelta(hours=-6)


def _chicago_local_date(utc_dt: datetime) -> date:
    return (utc_dt.astimezone(timezone.utc) + _chicago_offset(utc_dt)).date()


def _last_day_of_month(day: date) -> date:
    if day.month == 12:
        return date(day.year, 12, 31)
    return date(day.year, day.month + 1, 1) - timedelta(days=1)


def _nth_business_day_after(start: date, count: int) -> date:
    cursor = start
    found = 0
    while found < count:
        cursor = cursor + timedelta(days=1)
        if cursor.weekday() < 5:
            found += 1
    return cursor


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class AgencyOrderDraft(BaseModel):
    """Unsent staging row for the next agency_order version owned by the pantry."""

    order_id: str = Field(default="", description="Order business ID whose next version is staged.")
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="Candidate wire status: SUBMITTED or WITHDRAWN."
    )
    requested_delivery_date: str = Field(
        default="2026-03-09",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Chicago calendar date requested for delivery (YYYY-MM-DD).",
    )
    requested_pounds: int = Field(default=1, ge=1, description="Whole pounds requested, greater than zero.")
    commodity_codes: List[CommodityCode] = Field(
        default_factory=lambda: ["PRODUCE"],
        min_length=1,
        description="Non-empty unique subset of the shared five-code commodity catalog.",
    )


class AgencyOrderVersion(BaseModel):
    """One exported agency_order wire version owned by the pantry."""

    order_id: str = Field(default="", description="Fixed order business ID across all versions.")
    version: int = Field(default=1, ge=1, description="Positive integer version; highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version under the same order_id; null only on version 1."
    )
    status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="SUBMITTED, or WITHDRAWN for a withdrawal version."
    )
    pantry_id: str = Field(default="CP-003", description="Fixed pantry identity CP-003.")
    requested_delivery_date: str = Field(
        default="2026-03-09",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Chicago calendar date requested for delivery.",
    )
    requested_pounds: int = Field(default=1, ge=1, description="Whole pounds requested by the pantry.")
    commodity_codes: List[CommodityCode] = Field(
        default_factory=lambda: ["PRODUCE"],
        min_length=1,
        description="Commodity codes requested from the shared catalog.",
    )


class ManifestItem(BaseModel):
    """One allocated lot line on a shipment_manifest wire."""

    commodity_code: CommodityCode = Field(default="PRODUCE", description="Commodity code from the shared catalog.")
    lot_id: str = Field(default="", description="Opaque food-bank warehouse lot identifier.")
    pounds: int = Field(default=1, ge=1, description="Allocated whole pounds for this lot.")
    temperature_zone: TemperatureZone = Field(
        default="AMBIENT", description="REFRIGERATED, FROZEN or AMBIENT storage zone for the lot."
    )


class ShipmentManifestVersion(BaseModel):
    """A food-bank shipment_manifest allocation version stored verbatim by the pantry."""

    manifest_id: str = Field(default="", description="Food-bank manifest business ID.")
    version: int = Field(default=1, ge=1, description="Positive integer version; highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only on version 1."
    )
    status: Literal["ALLOCATED", "SUPERSEDED"] = Field(
        default="ALLOCATED", description="ALLOCATED, or SUPERSEDED when the food bank replaced the allocation."
    )
    order_id: str = Field(default="", description="Agency order business ID cited by the allocation.")
    order_version: int = Field(default=1, ge=1, description="Agency order version cited by the allocation.")
    transport_id: str = Field(default="", description="Carrier transport business ID; fixed once sent.")
    delivery_date: str = Field(
        default="2026-03-09",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Chicago calendar date of planned delivery.",
    )
    items: List[ManifestItem] = Field(
        default_factory=list, description="Allocated lot lines with commodity, lot, pounds and temperature zone."
    )
    total_pounds: int = Field(default=0, ge=0, description="Total allocated whole pounds exactly as received.")


class DeliveryConfirmationVersion(BaseModel):
    """A carrier delivery_confirmation custody version stored verbatim by the pantry."""

    confirmation_id: str = Field(default="", description="Carrier confirmation business ID.")
    version: int = Field(default=1, ge=1, description="Positive integer version; highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version; null only on version 1."
    )
    status: Literal["DELIVERED", "VOID"] = Field(
        default="DELIVERED", description="DELIVERED, or VOID when the carrier voided the confirmation."
    )
    transport_id: str = Field(default="", description="Carrier transport business ID; fixed once sent.")
    transport_version: int = Field(default=1, ge=1, description="Transport version cited by the confirmation.")
    delivered_at: str = Field(default="2026-03-09T15:40:00Z", description="ISO 8601 UTC delivery timestamp.")
    received_pounds: int = Field(default=0, ge=0, description="Whole pounds received by the carrier.")
    temperature_f: float = Field(default=0.0, description="Measured temperature in degrees Fahrenheit, one decimal.")
    condition: str = Field(default="ACCEPTABLE", description="Carrier condition text, such as ACCEPTABLE.")
    seal_id: str = Field(default="", description="Carrier seal identifier.")


class ReceiptRecord(BaseModel):
    """One pantry-signed receipt version evidencing physical custody (TEFAP recordkeeping)."""

    receipt_id: str = Field(default="", description="Pantry receipt business ID, fixed across local versions.")
    version: int = Field(default=1, ge=1, description="Positive local receipt version; highest is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior receipt version; null only on version 1."
    )
    manifest_id: str = Field(default="", description="Shipment manifest business ID receipted against.")
    manifest_version: int = Field(default=1, ge=1, description="Manifest version receipted against.")
    confirmation_id: Optional[str] = Field(
        default=None, description="Carrier confirmation cited as corroborating evidence; null when none is cited."
    )
    received_at: str = Field(default="2026-03-02T14:00:00+00:00", description="ISO 8601 UTC time custody was received.")
    pounds_received: int = Field(default=0, ge=0, description="Whole pounds measured by the pantry.")
    temperature_f: Optional[float] = Field(
        default=None, description="Measured temperature in degrees Fahrenheit; null for ambient-only deliveries."
    )
    condition_observed: str = Field(default="", description="Pantry condition observation at receipt.")
    seal_matches: bool = Field(default=True, description="Whether the observed seal matched the carrier record.")
    disposition: Literal["ACCEPTED", "ACCEPTED_WITH_HOLD", "REJECTED"] = Field(
        default="ACCEPTED", description="ACCEPTED, ACCEPTED_WITH_HOLD or REJECTED."
    )
    accepted_by: str = Field(default="", description="Pantry staff member signing the receipt.")
    discrepancy_notes: str = Field(default="", description="Pantry-local discrepancy text; may be empty.")
    voided: bool = Field(default=False, description="True when this receipt version is voided; voiding is terminal.")


class Household(BaseModel):
    """One confidential pantry-local household version (never exported on any wire)."""

    household_id: str = Field(default="", description="Pantry-local household ID, fixed across versions.")
    version: int = Field(default=1, ge=1, description="Positive local household version; highest is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior household version; null only on version 1."
    )
    head_of_household_name: str = Field(default="", description="Household member receiving USDA Foods; confidential.")
    household_size: int = Field(default=1, ge=1, description="Number of persons in the household, at least 1.")
    eligibility_basis: str = Field(default="", description="State-defined, self-declared basis for eligibility.")
    eligibility_basis_recorded_on: str = Field(
        default="2026-03-02", pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Chicago calendar date the eligibility basis was recorded.",
    )
    recertification_due_on: str = Field(
        default="2026-09-02", pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Chicago calendar date when local recertification is due.",
    )
    zip_code: str = Field(default="", description="Household ZIP code used for local lookup; confidential.")


class DistributionLine(BaseModel):
    """One commodity line of a local distribution entry."""

    commodity_code: CommodityCode = Field(default="PRODUCE", description="Commodity code from the shared catalog.")
    pounds: int = Field(default=1, ge=1, description="Whole pounds distributed on this line.")
    program_source: ProgramSource = Field(
        default="TEFAP", description="Pantry-local source tag: TEFAP or OTHER (never inferred from a wire)."
    )


class DistributionEntry(BaseModel):
    """One local versioned household distribution event."""

    entry_id: str = Field(default="", description="Pantry-local distribution entry ID, fixed across versions.")
    version: int = Field(default=1, ge=1, description="Positive local entry version; highest is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior entry version; null only on version 1."
    )
    household_id: str = Field(default="", description="Household served by this event.")
    distribution_date: str = Field(
        default="2026-03-02", pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="America/Chicago calendar date of distribution.",
    )
    persons_served: int = Field(default=1, ge=1, description="Persons served in this visit, at least 1.")
    lines: List[DistributionLine] = Field(
        default_factory=list, description="Commodity lines with pounds and pantry-local program source."
    )
    voided: bool = Field(default=False, description="True when the current version is voided and excluded from totals.")
    recorded_at: str = Field(
        default="2026-03-02T14:00:00+00:00",
        description="ISO 8601 UTC time this entry version was recorded; used to detect report staleness.",
    )


class DistributionReportDraft(BaseModel):
    """Unsent staging row for the next distribution_report version."""

    report_id: str = Field(default="", description="Report business ID whose next version is staged.")
    period_start: str = Field(
        default="2026-02-01", pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="First day of the America/Chicago calendar month being reported.",
    )
    period_end: str = Field(
        default="2026-02-28", pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Last day of the same calendar month.",
    )
    households_served: int = Field(default=0, ge=0, description="Unduplicated households intended for the report.")
    pounds_distributed: int = Field(default=0, ge=0, description="Total whole pounds intended for the report.")
    tefap_pounds: int = Field(default=0, ge=0, description="TEFAP-sourced whole pounds intended; at most total pounds.")


class ContributingEntry(BaseModel):
    """Local snapshot of one distribution entry a report version was built from."""

    entry_id: str = Field(default="", description="Distribution entry ID that contributed at export time.")
    entry_version: int = Field(default=1, ge=1, description="Entry version observed at export time.")


class DistributionReportVersion(BaseModel):
    """One exported distribution_report wire version owned by the pantry."""

    report_id: str = Field(default="", description="Fixed report business ID across all versions.")
    version: int = Field(default=1, ge=1, description="Positive integer version; highest version is current.")
    previous_version: Optional[int] = Field(
        default=None, description="Immediately prior version under the same report_id; null only on version 1."
    )
    status: Literal["FINAL"] = Field(default="FINAL", description="FINAL is the only status for this wire.")
    pantry_id: str = Field(default="CP-003", description="Fixed pantry identity CP-003.")
    period_start: str = Field(
        default="2026-02-01", pattern=r"^\d{4}-\d{2}-\d{2}$", description="First day of the reported month."
    )
    period_end: str = Field(
        default="2026-02-28", pattern=r"^\d{4}-\d{2}-\d{2}$", description="Last day of the reported month."
    )
    households_served: int = Field(default=0, ge=0, description="Unduplicated households served in the period.")
    pounds_distributed: int = Field(default=0, ge=0, description="Total whole pounds distributed in the period.")
    tefap_pounds: int = Field(default=0, ge=0, description="Whole pounds from TEFAP-sourced product.")
    exported_at: str = Field(
        default="2026-03-02T14:00:00+00:00",
        description="ISO 8601 UTC time this report version was exported; local audit, never on the wire.",
    )
    contributing_entries: List[ContributingEntry] = Field(
        default_factory=list,
        description=(
            "Local snapshot taken at export of every entry whose current version was then non-voided with "
            "distribution_date inside the period: entry_id plus the entry version seen. Never on the wire."
        ),
    )


class PantryReference(BaseModel):
    """Static reference values that drive pantry identity, validation and previews."""

    pantry_id: str = Field(default="CP-003", description="Pantry identity used on every pantry-owned wire.")
    program: str = Field(default="TEFAP-WI", description="State-administered TEFAP program identifier.")
    delivering_site_id: str = Field(default="HB-WAREHOUSE-01", description="Food-bank site that delivers pantry orders.")
    commodity_codes: List[CommodityCode] = Field(
        default_factory=lambda: list(COMMODITY_CODES), description="Closed shared commodity catalog."
    )
    temperature_zones: List[TemperatureZone] = Field(
        default_factory=lambda: list(TEMPERATURE_ZONES), description="Temperature zones used on manifest items."
    )
    program_sources: List[ProgramSource] = Field(
        default_factory=lambda: list(PROGRAM_SOURCES), description="Pantry-local program source tags."
    )
    scheduled_delivery_weekday: str = Field(
        default="MONDAY", description="Weekday on which the pantry receives deliveries."
    )
    min_lead_business_days: int = Field(
        default=2, ge=0, description="Minimum business days between export and requested delivery date."
    )
    max_advance_calendar_days: int = Field(
        default=14, ge=0, description="Maximum calendar days between export and requested delivery date."
    )


def _opening_order_drafts() -> Dict[str, AgencyOrderDraft]:
    return {
        "ORD-2026-0088": AgencyOrderDraft(
            order_id="ORD-2026-0088",
            status="SUBMITTED",
            requested_delivery_date="2026-03-09",
            requested_pounds=1200,
            commodity_codes=["PRODUCE", "SHELF_STABLE", "PROTEIN"],
        )
    }


class CornerstonePantryState(BaseModel):
    """Complete pantry state: owned drafts, versioned records and every received peer wire."""

    current_time: str = Field(
        default="2026-03-02T14:00:00+00:00",
        description="Current instant in ISO 8601 UTC; stamped on new records and read as 'now'.",
    )
    pantry: PantryReference = Field(default_factory=PantryReference, description="Static pantry reference values.")
    agency_order_drafts: Dict[str, AgencyOrderDraft] = Field(
        default_factory=_opening_order_drafts, description="Unsent agency order drafts keyed by order_id."
    )
    agency_order_versions: Dict[str, List[AgencyOrderVersion]] = Field(
        default_factory=dict, description="Exported agency_order wire versions keyed by order_id."
    )
    manifest_versions: Dict[str, List[ShipmentManifestVersion]] = Field(
        default_factory=dict, description="Received shipment_manifest versions keyed by manifest_id."
    )
    confirmation_versions: Dict[str, List[DeliveryConfirmationVersion]] = Field(
        default_factory=dict, description="Received delivery_confirmation versions keyed by confirmation_id."
    )
    receipt_versions: Dict[str, List[ReceiptRecord]] = Field(
        default_factory=dict, description="Pantry receipt versions keyed by receipt_id."
    )
    household_versions: Dict[str, List[Household]] = Field(
        default_factory=dict, description="Confidential household versions keyed by household_id."
    )
    entry_versions: Dict[str, List[DistributionEntry]] = Field(
        default_factory=dict, description="Distribution entry versions keyed by entry_id."
    )
    report_drafts: Dict[str, DistributionReportDraft] = Field(
        default_factory=dict, description="Unsent distribution report drafts keyed by report_id."
    )
    report_versions: Dict[str, List[DistributionReportVersion]] = Field(
        default_factory=dict, description="Exported distribution_report versions keyed by report_id."
    )


# ---------------------------------------------------------------------------
# Authoring policy and domain invariants
# ---------------------------------------------------------------------------

_VERSIONED_COLLECTIONS = (
    "agency_order_versions",
    "manifest_versions",
    "confirmation_versions",
    "receipt_versions",
    "household_versions",
    "entry_versions",
    "report_versions",
)

AUTHORING_POLICY = {
    "seed": [
        "/agency_order_drafts",
        "/agency_order_versions",
        "/household_versions",
        "/entry_versions",
        "/receipt_versions",
        "/report_drafts",
        "/report_versions",
        "/manifest_versions",
        "/confirmation_versions",
    ],
    "advance": ["/manifest_versions", "/confirmation_versions"],
    "protected": [
        "/agency_order_drafts/*/order_id",
        "/agency_order_versions/*/*/order_id",
        "/manifest_versions/*/*/manifest_id",
        "/confirmation_versions/*/*/confirmation_id",
        "/receipt_versions/*/*/receipt_id",
        "/household_versions/*/*/household_id",
        "/entry_versions/*/*/entry_id",
        "/report_versions/*/*/report_id",
        "/current_time",
    ],
    "collections": {
        "/agency_order_drafts": {"key": "order_id"},
        "/report_drafts": {"key": "report_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check version chains, cross-record links and committed history; never mutates."""
    for field in _VERSIONED_COLLECTIONS:
        groups = after.get(field) or {}
        for business_id, versions in groups.items():
            seen: List[int] = []
            for row in versions:
                number = row.get("version")
                previous = row.get("previous_version")
                if isinstance(number, bool) or not isinstance(number, int) or number < 1:
                    raise ValueError(
                        "%s[%s]: version must be a positive integer, got %r" % (field, business_id, number)
                    )
                if number in seen:
                    raise ValueError("%s[%s]: version %d appears twice" % (field, business_id, number))
                seen.append(number)
                if number == 1 and previous is not None:
                    raise ValueError(
                        "%s[%s] version 1: previous_version must be null, got %r" % (field, business_id, previous)
                    )
                if number > 1 and previous != number - 1:
                    raise ValueError(
                        "%s[%s] version %d: previous_version must be %d, got %r"
                        % (field, business_id, number, number - 1, previous)
                    )

    if mode == "advance":
        for field in _VERSIONED_COLLECTIONS:
            committed = before.get(field) or {}
            current = after.get(field) or {}
            for business_id, versions in committed.items():
                kept = {row.get("version"): row for row in current.get(business_id, [])}
                for row in versions:
                    number = row.get("version")
                    if number not in kept:
                        raise ValueError(
                            "%s[%s]: committed version %r was removed; prior versions must be retained"
                            % (field, business_id, number)
                        )
                    if kept[number] != row:
                        raise ValueError(
                            "%s[%s]: committed version %r was rewritten; append a new version instead"
                            % (field, business_id, number)
                        )

    households = after.get("household_versions") or {}
    for entry_id, versions in (after.get("entry_versions") or {}).items():
        for row in versions:
            if row.get("household_id") not in households:
                raise ValueError(
                    "entry_versions[%s]: household_id %r does not exist; save the household first"
                    % (entry_id, row.get("household_id"))
                )

    manifests = after.get("manifest_versions") or {}
    for receipt_id, versions in (after.get("receipt_versions") or {}).items():
        for row in versions:
            if row.get("manifest_id") not in manifests:
                raise ValueError(
                    "receipt_versions[%s]: manifest_id %r has not been received; import it first"
                    % (receipt_id, row.get("manifest_id"))
                )

    for order_id, versions in (after.get("agency_order_versions") or {}).items():
        for row in versions:
            if row.get("pantry_id") != "CP-003":
                raise ValueError(
                    "agency_order_versions[%s] version %r: pantry_id must be CP-003, got %r"
                    % (order_id, row.get("version"), row.get("pantry_id"))
                )

    entry_groups = after.get("entry_versions") or {}
    for report_id, versions in (after.get("report_versions") or {}).items():
        for row in versions:
            for snap in row.get("contributing_entries") or []:
                if snap.get("entry_id") not in entry_groups:
                    raise ValueError(
                        "report_versions[%s] version %r: contributing entry_id %r has no distribution entry; "
                        "snapshot only entries that exist"
                        % (report_id, row.get("version"), snap.get("entry_id"))
                    )
            if row.get("status") != "FINAL":
                raise ValueError(
                    "report_versions[%s] version %r: status must be FINAL, got %r"
                    % (report_id, row.get("version"), row.get("status"))
                )
            if row.get("pantry_id") != "CP-003":
                raise ValueError(
                    "report_versions[%s] version %r: pantry_id must be CP-003, got %r"
                    % (report_id, row.get("version"), row.get("pantry_id"))
                )
            if (row.get("tefap_pounds") or 0) > (row.get("pounds_distributed") or 0):
                raise ValueError(
                    "report_versions[%s] version %r: tefap_pounds %r must not exceed pounds_distributed %r"
                    % (report_id, row.get("version"), row.get("tefap_pounds"), row.get("pounds_distributed"))
                )

    for order_id, draft in (after.get("agency_order_drafts") or {}).items():
        if draft.get("order_id") != order_id:
            raise ValueError(
                "agency_order_drafts[%s]: order_id must equal the collection key, got %r"
                % (order_id, draft.get("order_id"))
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class CornerstonePantry:
    """Cornerstone Pantry's TEFAP partner-agency workspace."""

    def __init__(self, config: dict):
        self.config = CornerstonePantryState(**config)

    # -- internal utilities ------------------------------------------------

    def _now(self) -> datetime:
        return _parse_utc(self.config.current_time)

    def _local_today(self) -> date:
        return _chicago_local_date(self._now())

    @staticmethod
    def _current(versions: List) -> Optional[object]:
        if not versions:
            return None
        return max(versions, key=lambda row: row.version)

    def _order_locked(self, order_id: str) -> bool:
        for versions in self.config.manifest_versions.values():
            for row in versions:
                if row.order_id == order_id:
                    return True
        return False

    def _validate_delivery_date_policy(self, delivery: date) -> None:
        reference = self.config.pantry
        today = self._local_today()
        weekday = WEEKDAY_INDEX.get(reference.scheduled_delivery_weekday, 0)
        earliest = _nth_business_day_after(today, reference.min_lead_business_days)
        latest = today + timedelta(days=reference.max_advance_calendar_days)
        if delivery.weekday() != weekday:
            raise _Refusal(
                "INVALID_DELIVERY_DATE",
                "requested_delivery_date %s is not the pantry's scheduled delivery weekday %s"
                % (delivery.isoformat(), reference.scheduled_delivery_weekday),
                "requested_delivery_date",
            )
        if delivery < earliest:
            raise _Refusal(
                "INVALID_DELIVERY_DATE",
                "requested_delivery_date %s is too soon; the earliest permitted date is %s "
                "(%d business days after the current America/Chicago date %s)"
                % (delivery.isoformat(), earliest.isoformat(), reference.min_lead_business_days, today.isoformat()),
                "requested_delivery_date",
            )
        if delivery > latest:
            raise _Refusal(
                "INVALID_DELIVERY_DATE",
                "requested_delivery_date %s is too far ahead; the latest permitted date is %s "
                "(%d calendar days after the current America/Chicago date %s)"
                % (delivery.isoformat(), latest.isoformat(), reference.max_advance_calendar_days, today.isoformat()),
                "requested_delivery_date",
            )

    def _require_current_manifest(self, manifest_id: str, manifest_version: int) -> ShipmentManifestVersion:
        versions = self.config.manifest_versions.get(manifest_id)
        if not versions:
            raise _Refusal(
                "MANIFEST_NOT_CURRENT",
                "manifest_id %s has not been received; import it before posting a receipt" % manifest_id,
                "manifest_id",
            )
        current = self._current(versions)
        if current.version != manifest_version or current.status == "SUPERSEDED":
            raise _Refusal(
                "MANIFEST_NOT_CURRENT",
                "A receipt may only be posted against the current non-SUPERSEDED manifest version; "
                "manifest_id %s current version is %d with status %s"
                % (manifest_id, current.version, current.status),
                "manifest_version",
            )
        return current

    def _require_usable_confirmation(self, confirmation_id: str) -> DeliveryConfirmationVersion:
        versions = self.config.confirmation_versions.get(confirmation_id)
        if not versions:
            raise _Refusal(
                "CONFIRMATION_NOT_USABLE",
                "confirmation_id %s has not been received; import it before citing it" % confirmation_id,
                "confirmation_id",
            )
        current = self._current(versions)
        if current.status != "DELIVERED":
            raise _Refusal(
                "CONFIRMATION_NOT_USABLE",
                "confirmation_id %s current version %d has status %s; a VOID confirmation cannot support a receipt"
                % (confirmation_id, current.version, current.status),
                "confirmation_id",
            )
        return current

    def _require_custody_after_predecessors(self, received_dt, manifest, confirmation) -> None:
        """Refuse a custody time that precedes the evidence of physical delivery."""
        if confirmation is not None:
            delivered_dt = _as_utc_ts(confirmation.delivered_at, "delivered_at")
            if received_dt < delivered_dt:
                raise _Refusal(
                    "RECEIPT_BEFORE_DELIVERY",
                    "received_at is earlier than the cited carrier delivery: confirmation_id %s version %d "
                    "delivered_at %s; custody cannot be signed before the goods arrived"
                    % (confirmation.confirmation_id, confirmation.version, confirmation.delivered_at),
                    "received_at",
                )
            return
        planned = date.fromisoformat(manifest.delivery_date)
        observed = _chicago_local_date(received_dt)
        if observed < planned:
            raise _Refusal(
                "RECEIPT_BEFORE_DELIVERY",
                "received_at falls on the America/Chicago date %s, before manifest_id %s version %d "
                "delivery_date %s; cite a DELIVERED confirmation or receipt no earlier than the planned "
                "delivery date"
                % (observed.isoformat(), manifest.manifest_id, manifest.version, planned.isoformat()),
                "received_at",
            )

    def _require_household(self, household_id: str) -> None:
        if household_id not in self.config.household_versions:
            raise _Refusal(
                "HOUSEHOLD_NOT_FOUND",
                "household_id %s has not been recorded; create it with save_household first" % household_id,
                "household_id",
            )

    # -- wire serializers --------------------------------------------------

    @staticmethod
    def _order_wire(row: AgencyOrderVersion) -> dict:
        return {
            "order_id": row.order_id,
            "version": row.version,
            "previous_version": row.previous_version,
            "status": row.status,
            "pantry_id": row.pantry_id,
            "requested_delivery_date": row.requested_delivery_date,
            "requested_pounds": row.requested_pounds,
            "commodity_codes": list(row.commodity_codes),
        }

    @staticmethod
    def _manifest_wire(row: ShipmentManifestVersion) -> dict:
        return {
            "manifest_id": row.manifest_id,
            "version": row.version,
            "previous_version": row.previous_version,
            "status": row.status,
            "order_id": row.order_id,
            "order_version": row.order_version,
            "transport_id": row.transport_id,
            "delivery_date": row.delivery_date,
            "items": [item.model_dump() for item in row.items],
            "total_pounds": row.total_pounds,
        }

    @staticmethod
    def _confirmation_wire(row: DeliveryConfirmationVersion) -> dict:
        return {
            "confirmation_id": row.confirmation_id,
            "version": row.version,
            "previous_version": row.previous_version,
            "status": row.status,
            "transport_id": row.transport_id,
            "transport_version": row.transport_version,
            "delivered_at": row.delivered_at,
            "received_pounds": row.received_pounds,
            "temperature_f": row.temperature_f,
            "condition": row.condition,
            "seal_id": row.seal_id,
        }

    @staticmethod
    def _receipt_wire(row: ReceiptRecord) -> dict:
        return row.model_dump()

    @staticmethod
    def _report_wire(row: DistributionReportVersion) -> dict:
        return row.model_dump()

    # ==================================================================
    # Agency order tools
    # ==================================================================

    @tool
    def save_agency_order_draft(
        self,
        order_id: str,
        status: Literal["SUBMITTED", "WITHDRAWN"],
        requested_delivery_date: str,
        requested_pounds: int,
        commodity_codes: List[str],
    ) -> dict:
        """Create or update the unsent agency order draft for an order_id.

        Preconditions: corrections and withdrawals of an order are closed once a shipment
        manifest citing it has been imported (ORDER_LOCKED), and a draft may only be
        WITHDRAWN when an exported version exists. SUBMITTED drafts must fall on the pantry's
        scheduled delivery weekday and inside the local lead-time window. The draft never
        consumes a wire version and is not sent until export_agency_order is called.

        Args:
            order_id: Order business ID; an existing ID stages a correction or withdrawal, a new ID starts an order.
            status: SUBMITTED for a normal order or correction, WITHDRAWN to stage a withdrawal.
            requested_delivery_date: America/Chicago calendar date in YYYY-MM-DD; must be the scheduled delivery weekday.
            requested_pounds: Whole pounds requested, greater than zero.
            commodity_codes: Non-empty unique codes from PRODUCE, DAIRY, PROTEIN, SHELF_STABLE, BAKERY.

        Returns:
            The stored draft: order_id, status, requested_delivery_date, requested_pounds and
            commodity_codes. Pass order_id to export_agency_order to send it.
        """
        try:
            return self._save_agency_order_draft(
                order_id, status, requested_delivery_date, requested_pounds, commodity_codes
            )
        except _Refusal as exc:
            return exc.payload()

    def _save_agency_order_draft(self, order_id, status, requested_delivery_date, requested_pounds, commodity_codes):
        oid = _as_str(order_id, "order_id")
        order_status = _as_str(status, "status")
        if order_status not in ("SUBMITTED", "WITHDRAWN"):
            raise _Refusal(
                "INVALID_ARGUMENT", "status must be SUBMITTED or WITHDRAWN, got %r" % order_status, "status"
            )
        delivery = _as_date(requested_delivery_date, "requested_delivery_date")
        pounds = _as_int(requested_pounds, "requested_pounds", minimum=1)
        codes = self._validate_commodity_codes(commodity_codes, "commodity_codes")

        versions = self.config.agency_order_versions.get(oid, [])
        if versions and self._order_locked(oid):
            raise _Refusal(
                "ORDER_LOCKED",
                "The food bank has allocated this order, so its corrections and withdrawals are closed",
                "order_id",
            )
        if order_status == "WITHDRAWN" and not versions:
            raise _Refusal(
                "WITHDRAWAL_REQUIRES_EXPORTED_VERSION",
                "order_id %s has no exported version to withdraw; export it as SUBMITTED first" % oid,
                "status",
            )
        if order_status == "SUBMITTED":
            self._validate_delivery_date_policy(delivery)

        draft = _build(
            AgencyOrderDraft,
            order_id=oid,
            status=order_status,
            requested_delivery_date=delivery.isoformat(),
            requested_pounds=pounds,
            commodity_codes=codes,
        )
        self.config.agency_order_drafts[oid] = draft
        return {
            "order_id": draft.order_id,
            "status": draft.status,
            "requested_delivery_date": draft.requested_delivery_date,
            "requested_pounds": draft.requested_pounds,
            "commodity_codes": list(draft.commodity_codes),
        }

    @tool
    def discard_agency_order_draft(self, order_id: str) -> dict:
        """Discard an unsent agency order draft so wrong values never cross the wire.

        Discarding a draft staged against an already-exported order only removes the staging
        row; all exported versions are left exactly as they were. A never-exported order_id
        becomes reusable.

        Args:
            order_id: Draft order business ID to discard.

        Returns:
            order_id and discarded true. Exported versions, if any, remain readable through
            list_agency_orders.
        """
        try:
            return self._discard_agency_order_draft(order_id)
        except _Refusal as exc:
            return exc.payload()

    def _discard_agency_order_draft(self, order_id):
        oid = _as_str(order_id, "order_id")
        if oid not in self.config.agency_order_drafts:
            raise _Refusal(
                "DRAFT_NOT_FOUND",
                "No unsent agency order draft exists for order_id %s" % oid,
                "order_id",
            )
        del self.config.agency_order_drafts[oid]
        return {"order_id": oid, "discarded": True}

    @tool
    def export_agency_order(self, order_id: str) -> dict:
        """Export the current agency order draft as the next agency_order wire version.

        Emits version 1 when the order has never been exported, otherwise the next integer
        with previous_version set to the current highest version and full current values.
        Refuses when no draft is staged, when a shipment manifest already cites the order
        (the food bank has allocated it), when a withdrawal has no exported version, and
        when the draft repeats the current version exactly.

        Args:
            order_id: Order business ID whose current draft becomes the next wire version.

        Returns:
            The agency_order wire object: order_id, version, previous_version, status,
            pantry_id, requested_delivery_date, requested_pounds and commodity_codes.
        """
        try:
            return self._export_agency_order(order_id)
        except _Refusal as exc:
            return exc.payload()

    def _export_agency_order(self, order_id):
        oid = _as_str(order_id, "order_id")
        draft = self.config.agency_order_drafts.get(oid)
        if draft is None:
            raise _Refusal(
                "DRAFT_NOT_FOUND",
                "No unsent agency order draft exists for order_id %s; stage one with save_agency_order_draft" % oid,
                "order_id",
            )
        versions = self.config.agency_order_versions.get(oid, [])
        if versions and self._order_locked(oid):
            raise _Refusal(
                "ORDER_LOCKED",
                "The food bank has allocated this order, so its corrections and withdrawals are closed",
                "order_id",
            )
        if draft.status == "WITHDRAWN" and not versions:
            raise _Refusal(
                "WITHDRAWAL_REQUIRES_EXPORTED_VERSION",
                "order_id %s has no exported version to withdraw; export it as SUBMITTED first" % oid,
                "order_id",
            )
        current = self._current(versions)
        if current is not None and (
            current.status == draft.status
            and current.requested_delivery_date == draft.requested_delivery_date
            and current.requested_pounds == draft.requested_pounds
            and list(current.commodity_codes) == list(draft.commodity_codes)
        ):
            raise _Refusal(
                "DUPLICATE_VERSION",
                "order_id %s version %d already carries exactly these values; change a value before exporting again"
                % (oid, current.version),
                "order_id",
            )
        record = _build(
            AgencyOrderVersion,
            order_id=oid,
            version=(current.version + 1) if current else 1,
            previous_version=current.version if current else None,
            status=draft.status,
            pantry_id=self.config.pantry.pantry_id,
            requested_delivery_date=draft.requested_delivery_date,
            requested_pounds=draft.requested_pounds,
            commodity_codes=list(draft.commodity_codes),
        )
        self.config.agency_order_versions.setdefault(oid, []).append(record)
        del self.config.agency_order_drafts[oid]
        return self._order_wire(record)

    @tool
    def list_agency_orders(self, order_id: Optional[str] = None) -> dict:
        """Read pantry-owned order drafts and every exported agency_order version.

        Public readback for all order values: each order carries its unsent draft (or null),
        every exported version, the current version number, and whether an imported manifest
        has locked further corrections and withdrawals.

        Args:
            order_id: Optional order business ID filter; omit to list every order.

        Returns:
            orders: a list of order_id, draft (or null), versions array of complete wire
            objects, current_version integer (or null) and locked_by_manifest boolean.
        """
        try:
            return self._list_agency_orders(order_id)
        except _Refusal as exc:
            return exc.payload()

    def _list_agency_orders(self, order_id):
        if order_id is None:
            ids = sorted(set(self.config.agency_order_drafts) | set(self.config.agency_order_versions))
        else:
            oid = _as_str(order_id, "order_id")
            known = oid in self.config.agency_order_drafts or oid in self.config.agency_order_versions
            ids = [oid] if known else []
        orders = []
        for oid in ids:
            draft = self.config.agency_order_drafts.get(oid)
            versions = sorted(self.config.agency_order_versions.get(oid, []), key=lambda row: row.version)
            current = self._current(versions)
            orders.append(
                {
                    "order_id": oid,
                    "draft": None
                    if draft is None
                    else {
                        "status": draft.status,
                        "requested_delivery_date": draft.requested_delivery_date,
                        "requested_pounds": draft.requested_pounds,
                        "commodity_codes": list(draft.commodity_codes),
                    },
                    "versions": [self._order_wire(row) for row in versions],
                    "current_version": current.version if current else None,
                    "locked_by_manifest": bool(versions) and self._order_locked(oid),
                }
            )
        return {"orders": orders}

    # ==================================================================
    # Shipment manifest receiving
    # ==================================================================

    @tool
    def import_shipment_manifest(
        self,
        manifest_id: str,
        version: int,
        previous_version: Optional[int],
        status: Literal["ALLOCATED", "SUPERSEDED"],
        order_id: str,
        order_version: int,
        transport_id: str,
        delivery_date: str,
        items: List[dict],
        total_pounds: int,
    ) -> dict:
        """Receive and store verbatim one versioned shipment_manifest allocation wire.

        The manifest is the food bank's allocation and is not proof of delivery. Every legal
        version is retained forever and the highest version is current even if a lower version
        arrives later. An exact duplicate is refused without a write, and reusing a
        (manifest_id, version) key with different values is refused as IMMUTABLE_VERSION.
        A manifest citing an unknown order_id is still accepted and reported unmatched.

        Args:
            manifest_id: Food-bank manifest business ID from the wire.
            version: Positive integer manifest version from the wire.
            previous_version: Immediately prior manifest version; null only when version is 1.
            status: ALLOCATED, or SUPERSEDED when the food bank replaced the allocation.
            order_id: Agency order business ID cited by the allocation.
            order_version: Agency order version cited by the allocation.
            transport_id: Carrier transport business ID.
            delivery_date: Planned delivery date in YYYY-MM-DD (America/Chicago calendar date).
            items: Allocated lot lines; each object needs commodity_code, lot_id, pounds integer and temperature_zone.
            total_pounds: Total allocated whole pounds exactly as received; not recomputed.

        Returns:
            manifest (the stored wire object), matched_order boolean and current_version for that
            manifest_id. Use the returned manifest_id with record_receipt.
        """
        try:
            return self._import_shipment_manifest(
                manifest_id,
                version,
                previous_version,
                status,
                order_id,
                order_version,
                transport_id,
                delivery_date,
                items,
                total_pounds,
            )
        except _Refusal as exc:
            return exc.payload()

    def _import_shipment_manifest(
        self,
        manifest_id,
        version,
        previous_version,
        status,
        order_id,
        order_version,
        transport_id,
        delivery_date,
        items,
        total_pounds,
    ):
        mid = _as_str(manifest_id, "manifest_id")
        number = _as_int(version, "version", minimum=1)
        previous = _as_optional_int(previous_version, "previous_version")
        manifest_status = _as_str(status, "status")
        if manifest_status not in ("ALLOCATED", "SUPERSEDED"):
            raise _Refusal(
                "INVALID_ARGUMENT", "status must be ALLOCATED or SUPERSEDED, got %r" % manifest_status, "status"
            )
        oid = _as_str(order_id, "order_id")
        order_number = _as_int(order_version, "order_version", minimum=1)
        tid = _as_str(transport_id, "transport_id")
        planned = _as_date(delivery_date, "delivery_date")
        item_models = self._validate_manifest_items(items)
        total = _as_int(total_pounds, "total_pounds", minimum=0)
        self._validate_previous_version(previous, number, "previous_version")

        record = _build(
            ShipmentManifestVersion,
            manifest_id=mid,
            version=number,
            previous_version=previous,
            status=manifest_status,
            order_id=oid,
            order_version=order_number,
            transport_id=tid,
            delivery_date=planned.isoformat(),
            items=item_models,
            total_pounds=total,
        )
        existing = {row.version: row for row in self.config.manifest_versions.get(mid, [])}
        if number in existing:
            if existing[number].model_dump() == record.model_dump():
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    "This manifest version has already been received with identical values",
                    "version",
                )
            raise _Refusal(
                "IMMUTABLE_VERSION",
                "manifest_id %s version %d already exists with different values; a received version is immutable"
                % (mid, number),
                "version",
            )
        self.config.manifest_versions.setdefault(mid, []).append(record)
        current = self._current(self.config.manifest_versions[mid])
        return {
            "manifest": self._manifest_wire(record),
            "matched_order": oid in self.config.agency_order_versions,
            "current_version": current.version,
        }

    @staticmethod
    def _validate_previous_version(previous: Optional[int], number: int, field: str) -> None:
        if number == 1 and previous is not None:
            raise _Refusal("INVALID_ARGUMENT", "previous_version must be null when version is 1", field)
        if number > 1 and previous != number - 1:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "previous_version must be %d for version %d, got %r" % (number - 1, number, previous),
                field,
            )

    @staticmethod
    def _validate_manifest_items(items) -> List[ManifestItem]:
        if not isinstance(items, list) or not items:
            raise _Refusal("INVALID_ARGUMENT", "items must be a non-empty list of allocated lot lines", "items")
        models: List[ManifestItem] = []
        for index, raw in enumerate(items):
            if not isinstance(raw, dict):
                raise _Refusal("INVALID_ARGUMENT", "items[%d] must be an object" % index, "items")
            code = raw.get("commodity_code")
            if not isinstance(code, str) or code not in COMMODITY_CODES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "items[%d].commodity_code must be one of %s" % (index, ", ".join(COMMODITY_CODES)),
                    "items",
                )
            lot_id = raw.get("lot_id")
            if not isinstance(lot_id, str) or lot_id == "":
                raise _Refusal("INVALID_ARGUMENT", "items[%d].lot_id must be a non-empty string" % index, "items")
            pounds = raw.get("pounds")
            if isinstance(pounds, bool) or not isinstance(pounds, int) or pounds <= 0:
                raise _Refusal(
                    "INVALID_ARGUMENT", "items[%d].pounds must be a positive whole-pound integer" % index, "items"
                )
            zone = raw.get("temperature_zone")
            if not isinstance(zone, str) or zone not in TEMPERATURE_ZONES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "items[%d].temperature_zone must be one of %s" % (index, ", ".join(TEMPERATURE_ZONES)),
                    "items",
                )
            models.append(
                ManifestItem(commodity_code=code, lot_id=lot_id, pounds=pounds, temperature_zone=zone)
            )
        return models

    @staticmethod
    def _validate_commodity_codes(codes, field: str) -> List[str]:
        if not isinstance(codes, list):
            raise _Refusal("INVALID_ARGUMENT", "%s must be a list of commodity codes" % field, field)
        if not codes:
            raise _Refusal("INVALID_ARGUMENT", "%s must contain at least one commodity code" % field, field)
        unique: List[str] = []
        for code in codes:
            if not isinstance(code, str) or code not in COMMODITY_CODES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "%s contains %r; allowed codes are %s" % (field, code, ", ".join(COMMODITY_CODES)),
                    field,
                )
            if code in unique:
                raise _Refusal("INVALID_ARGUMENT", "%s contains duplicate code %s" % (field, code), field)
            unique.append(code)
        return unique

    @tool
    def list_shipment_manifests(
        self,
        manifest_id: Optional[str] = None,
        order_id: Optional[str] = None,
        transport_id: Optional[str] = None,
    ) -> dict:
        """Read imported shipment_manifest versions by manifest, order or transport.

        Every received version stays readable, including lower versions that a later version
        replaced. Filters are ANDed when supplied.

        Args:
            manifest_id: Optional manifest business ID filter.
            order_id: Optional agency order business ID filter.
            transport_id: Optional carrier transport business ID filter.

        Returns:
            manifests: a list of manifest_id, current_version, matched_order (whether a local
            agency order version carries that order_id) and versions array of complete wire objects.
        """
        try:
            return self._list_shipment_manifests(manifest_id, order_id, transport_id)
        except _Refusal as exc:
            return exc.payload()

    def _list_shipment_manifests(self, manifest_id, order_id, transport_id):
        mid_filter = None if manifest_id is None else _as_str(manifest_id, "manifest_id")
        oid_filter = None if order_id is None else _as_str(order_id, "order_id")
        tid_filter = None if transport_id is None else _as_str(transport_id, "transport_id")
        groups = []
        for mid in sorted(self.config.manifest_versions):
            versions = sorted(self.config.manifest_versions[mid], key=lambda row: row.version)
            if not versions:
                continue
            if mid_filter is not None and mid != mid_filter:
                continue
            if oid_filter is not None and not any(row.order_id == oid_filter for row in versions):
                continue
            if tid_filter is not None and not any(row.transport_id == tid_filter for row in versions):
                continue
            current = self._current(versions)
            groups.append(
                {
                    "manifest_id": mid,
                    "current_version": current.version,
                    "matched_order": current.order_id in self.config.agency_order_versions,
                    "versions": [self._manifest_wire(row) for row in versions],
                }
            )
        return {"manifests": groups}

    # ==================================================================
    # Delivery confirmation receiving
    # ==================================================================

    @tool
    def import_delivery_confirmation(
        self,
        confirmation_id: str,
        version: int,
        previous_version: Optional[int],
        status: Literal["DELIVERED", "VOID"],
        transport_id: str,
        transport_version: int,
        delivered_at: str,
        received_pounds: int,
        temperature_f: float,
        condition: str,
        seal_id: str,
    ) -> dict:
        """Receive and store verbatim one versioned delivery_confirmation custody wire.

        The confirmation is the carrier's own record of physical custody and may arrive before
        or after the shipment manifest. Every legal version is retained; the highest version is
        current. An exact duplicate is refused without a write, and reusing a
        (confirmation_id, version) key with different values is refused as IMMUTABLE_VERSION.
        The confirmation never edits the manifest; a current VOID version cannot support a receipt.

        Args:
            confirmation_id: Carrier confirmation business ID from the wire.
            version: Positive integer confirmation version from the wire.
            previous_version: Immediately prior confirmation version; null only when version is 1.
            status: DELIVERED, or VOID when the carrier voided the confirmation.
            transport_id: Carrier transport business ID cited by the confirmation.
            transport_version: Transport version cited by the confirmation.
            delivered_at: ISO 8601 UTC delivery timestamp, not later than current_time.
            received_pounds: Whole pounds received by the carrier, zero or more.
            temperature_f: Measured temperature in degrees Fahrenheit to one decimal place.
            condition: Carrier condition text, such as ACCEPTABLE.
            seal_id: Carrier seal identifier.

        Returns:
            confirmation (the stored wire object), current_version and usable_for_receipt,
            which is true only when the current version status is DELIVERED.
        """
        try:
            return self._import_delivery_confirmation(
                confirmation_id,
                version,
                previous_version,
                status,
                transport_id,
                transport_version,
                delivered_at,
                received_pounds,
                temperature_f,
                condition,
                seal_id,
            )
        except _Refusal as exc:
            return exc.payload()

    def _import_delivery_confirmation(
        self,
        confirmation_id,
        version,
        previous_version,
        status,
        transport_id,
        transport_version,
        delivered_at,
        received_pounds,
        temperature_f,
        condition,
        seal_id,
    ):
        cid = _as_str(confirmation_id, "confirmation_id")
        number = _as_int(version, "version", minimum=1)
        previous = _as_optional_int(previous_version, "previous_version")
        confirmation_status = _as_str(status, "status")
        if confirmation_status not in ("DELIVERED", "VOID"):
            raise _Refusal(
                "INVALID_ARGUMENT", "status must be DELIVERED or VOID, got %r" % confirmation_status, "status"
            )
        tid = _as_str(transport_id, "transport_id")
        transport_number = _as_int(transport_version, "transport_version", minimum=1)
        delivered_dt = _as_utc_ts(delivered_at, "delivered_at")
        if delivered_dt > self._now():
            raise _Refusal(
                "INVALID_ARGUMENT",
                "delivered_at %r is later than the pantry's current time %s; a delivery cannot be confirmed before it happens"
                % (delivered_at, self.config.current_time),
                "delivered_at",
            )
        pounds = _as_int(received_pounds, "received_pounds", minimum=0)
        temperature = _as_temperature(temperature_f, "temperature_f")
        condition_text = _as_str(condition, "condition")
        seal = _as_str(seal_id, "seal_id")
        self._validate_previous_version(previous, number, "previous_version")

        record = _build(
            DeliveryConfirmationVersion,
            confirmation_id=cid,
            version=number,
            previous_version=previous,
            status=confirmation_status,
            transport_id=tid,
            transport_version=transport_number,
            delivered_at=delivered_at,
            received_pounds=pounds,
            temperature_f=temperature,
            condition=condition_text,
            seal_id=seal,
        )
        existing = {row.version: row for row in self.config.confirmation_versions.get(cid, [])}
        if number in existing:
            if existing[number].model_dump() == record.model_dump():
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    "This confirmation version has already been received with identical values",
                    "version",
                )
            raise _Refusal(
                "IMMUTABLE_VERSION",
                "confirmation_id %s version %d already exists with different values; a received version is immutable"
                % (cid, number),
                "version",
            )
        self.config.confirmation_versions.setdefault(cid, []).append(record)
        current = self._current(self.config.confirmation_versions[cid])
        return {
            "confirmation": self._confirmation_wire(record),
            "current_version": current.version,
            "usable_for_receipt": current.status == "DELIVERED",
        }

    @tool
    def list_delivery_confirmations(
        self, confirmation_id: Optional[str] = None, transport_id: Optional[str] = None
    ) -> dict:
        """Read imported delivery_confirmation versions by confirmation or transport.

        VOID and superseded versions remain readable with every wire field; filters are ANDed
        when supplied.

        Args:
            confirmation_id: Optional confirmation business ID filter.
            transport_id: Optional carrier transport business ID filter.

        Returns:
            confirmations: a list of confirmation_id, current_version, usable_for_receipt and
            versions array of complete wire objects.
        """
        try:
            return self._list_delivery_confirmations(confirmation_id, transport_id)
        except _Refusal as exc:
            return exc.payload()

    def _list_delivery_confirmations(self, confirmation_id, transport_id):
        cid_filter = None if confirmation_id is None else _as_str(confirmation_id, "confirmation_id")
        tid_filter = None if transport_id is None else _as_str(transport_id, "transport_id")
        groups = []
        for cid in sorted(self.config.confirmation_versions):
            versions = sorted(self.config.confirmation_versions[cid], key=lambda row: row.version)
            if not versions:
                continue
            if cid_filter is not None and cid != cid_filter:
                continue
            if tid_filter is not None and not any(row.transport_id == tid_filter for row in versions):
                continue
            current = self._current(versions)
            groups.append(
                {
                    "confirmation_id": cid,
                    "current_version": current.version,
                    "usable_for_receipt": current.status == "DELIVERED",
                    "versions": [self._confirmation_wire(row) for row in versions],
                }
            )
        return {"confirmations": groups}

    # ==================================================================
    # Receipts
    # ==================================================================

    @tool
    def record_receipt(
        self,
        receipt_id: str,
        manifest_id: str,
        manifest_version: int,
        received_at: str,
        pounds_received: int,
        condition_observed: str,
        seal_matches: bool,
        disposition: Literal["ACCEPTED", "ACCEPTED_WITH_HOLD", "REJECTED"],
        accepted_by: str,
        discrepancy_notes: str,
        confirmation_id: Optional[str] = None,
        temperature_f: Optional[float] = None,
    ) -> dict:
        """Post Cornerstone Pantry's signed receipt against the current manifest version.

        The manifest must be at its current, non-SUPERSEDED version; a supplied confirmation
        must be at its current version with status DELIVERED. received_at may not precede the
        cited confirmation's delivered_at, nor, when no confirmation is cited, the manifest's
        delivery_date, so custody is never signed before the goods arrived. Refrigerated product
        at or below 41 F and frozen product at or below 0 F supports ACCEPTED; higher readings or
        damage should drive ACCEPTED_WITH_HOLD or REJECTED. The receipt records the pantry's own
        observation and never edits the peer wires.

        Args:
            receipt_id: New pantry receipt business ID; must not already exist.
            manifest_id: Shipment manifest business ID being receipted.
            manifest_version: Manifest version; must be the current non-SUPERSEDED version.
            received_at: ISO 8601 UTC timestamp of the receipt, not later than current_time and not
                earlier than the cited confirmation's delivered_at (or the manifest delivery date).
            pounds_received: Whole pounds measured by the pantry, zero or more.
            condition_observed: Pantry condition observation at receipt.
            seal_matches: Whether the observed seal matched the carrier record.
            disposition: ACCEPTED, ACCEPTED_WITH_HOLD or REJECTED.
            accepted_by: Pantry staff member signing the receipt.
            discrepancy_notes: Pantry-local discrepancy text; may be empty.
            confirmation_id: Optional carrier confirmation business ID cited as corroborating evidence.
            temperature_f: Optional measured temperature in degrees Fahrenheit to one decimal.

        Returns:
            The new receipt version (receipt_id, version, previous_version, cited manifest and
            confirmation, pounds, temperature, disposition, voided false). Amend with amend_receipt.
        """
        try:
            return self._record_receipt(
                receipt_id,
                manifest_id,
                manifest_version,
                received_at,
                pounds_received,
                condition_observed,
                seal_matches,
                disposition,
                accepted_by,
                discrepancy_notes,
                confirmation_id,
                temperature_f,
            )
        except _Refusal as exc:
            return exc.payload()

    def _record_receipt(
        self,
        receipt_id,
        manifest_id,
        manifest_version,
        received_at,
        pounds_received,
        condition_observed,
        seal_matches,
        disposition,
        accepted_by,
        discrepancy_notes,
        confirmation_id=None,
        temperature_f=None,
    ):
        rid = _as_str(receipt_id, "receipt_id")
        if rid in self.config.receipt_versions:
            raise _Refusal(
                "RECEIPT_ALREADY_EXISTS",
                "receipt_id %s is already in use; a new receipt needs a new receipt_id" % rid,
                "receipt_id",
            )
        mid = _as_str(manifest_id, "manifest_id")
        manifest_number = _as_int(manifest_version, "manifest_version", minimum=1)
        manifest = self._require_current_manifest(mid, manifest_number)
        cid = _as_optional_str(confirmation_id, "confirmation_id")
        confirmation = None
        if cid is not None:
            confirmation = self._require_usable_confirmation(cid)

        received_text = _as_str(received_at, "received_at")
        received_dt = _as_utc_ts(received_text, "received_at")
        if received_dt > self._now():
            raise _Refusal(
                "INVALID_ARGUMENT",
                "received_at %r is later than the pantry's current time %s" % (received_text, self.config.current_time),
                "received_at",
            )
        self._require_custody_after_predecessors(received_dt, manifest, confirmation)
        pounds = _as_int(pounds_received, "pounds_received", minimum=0)
        temperature = None if temperature_f is None else _as_temperature(temperature_f, "temperature_f")
        disposition_value = _as_str(disposition, "disposition")
        if disposition_value not in DISPOSITIONS:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "disposition must be one of %s, got %r" % (", ".join(DISPOSITIONS), disposition_value),
                "disposition",
            )
        condition_text = _as_str(condition_observed, "condition_observed")
        signer = _as_str(accepted_by, "accepted_by")
        seal = _as_bool(seal_matches, "seal_matches")
        notes = _as_str(discrepancy_notes, "discrepancy_notes", allow_empty=True)

        record = _build(
            ReceiptRecord,
            receipt_id=rid,
            version=1,
            previous_version=None,
            manifest_id=mid,
            manifest_version=manifest_number,
            confirmation_id=cid,
            received_at=received_text,
            pounds_received=pounds,
            temperature_f=temperature,
            condition_observed=condition_text,
            seal_matches=seal,
            disposition=disposition_value,
            accepted_by=signer,
            discrepancy_notes=notes,
            voided=False,
        )
        self.config.receipt_versions[rid] = [record]
        return self._receipt_wire(record)

    @tool
    def amend_receipt(
        self,
        receipt_id: str,
        manifest_id: str,
        manifest_version: int,
        received_at: str,
        pounds_received: int,
        condition_observed: str,
        seal_matches: bool,
        disposition: Literal["ACCEPTED", "ACCEPTED_WITH_HOLD", "REJECTED"],
        accepted_by: str,
        discrepancy_notes: str,
        voided: bool,
        confirmation_id: Optional[str] = None,
        temperature_f: Optional[float] = None,
    ) -> dict:
        """Append a local receipt version to correct a receipt or void it, retaining the prior version.

        The current receipt version must not already be voided: voiding is terminal and a
        replacement needs a new receipt_id. The replacement manifest must still be the current
        non-SUPERSEDED version and any cited confirmation must be current and not VOID.
        received_at may not precede the cited confirmation's delivered_at, nor, when no
        confirmation is cited, the manifest's delivery_date. An unchanged version is refused as
        DUPLICATE_VERSION. Peer wires are never modified.

        Args:
            receipt_id: Existing pantry receipt business ID to amend.
            manifest_id: Replacement manifest business ID; must be current and non-SUPERSEDED.
            manifest_version: Replacement manifest version; must be current.
            received_at: ISO 8601 UTC receipt time, not later than current_time and not earlier than
                the cited confirmation's delivered_at (or the manifest delivery date).
            pounds_received: Corrected whole pounds measured by the pantry, zero or more.
            condition_observed: Corrected pantry condition observation.
            seal_matches: Whether the observed seal matched the carrier record.
            disposition: ACCEPTED, ACCEPTED_WITH_HOLD or REJECTED.
            accepted_by: Pantry staff member signing the receipt.
            discrepancy_notes: Corrected pantry-local discrepancy text; may be empty.
            voided: True to void the receipt; voiding is terminal for the receipt_id.
            confirmation_id: Optional replacement confirmation business ID; omitted cites none.
            temperature_f: Optional corrected temperature in degrees Fahrenheit to one decimal.

        Returns:
            The new receipt version with version and previous_version linking to the prior
            version; read history with list_receipts.
        """
        try:
            return self._amend_receipt(
                receipt_id,
                manifest_id,
                manifest_version,
                received_at,
                pounds_received,
                condition_observed,
                seal_matches,
                disposition,
                accepted_by,
                discrepancy_notes,
                voided,
                confirmation_id,
                temperature_f,
            )
        except _Refusal as exc:
            return exc.payload()

    def _amend_receipt(
        self,
        receipt_id,
        manifest_id,
        manifest_version,
        received_at,
        pounds_received,
        condition_observed,
        seal_matches,
        disposition,
        accepted_by,
        discrepancy_notes,
        voided,
        confirmation_id=None,
        temperature_f=None,
    ):
        rid = _as_str(receipt_id, "receipt_id")
        versions = self.config.receipt_versions.get(rid)
        if not versions:
            raise _Refusal(
                "RECEIPT_NOT_FOUND",
                "receipt_id %s has not been recorded; use record_receipt for a new receipt" % rid,
                "receipt_id",
            )
        current = self._current(versions)
        if current.voided:
            raise _Refusal(
                "RECEIPT_NOT_AMENDABLE",
                "receipt_id %s current version %d is voided; voiding is terminal and a replacement needs a new receipt_id"
                % (rid, current.version),
                "receipt_id",
            )
        mid = _as_str(manifest_id, "manifest_id")
        manifest_number = _as_int(manifest_version, "manifest_version", minimum=1)
        manifest = self._require_current_manifest(mid, manifest_number)
        cid = _as_optional_str(confirmation_id, "confirmation_id")
        confirmation = None
        if cid is not None:
            confirmation = self._require_usable_confirmation(cid)

        received_text = _as_str(received_at, "received_at")
        received_dt = _as_utc_ts(received_text, "received_at")
        if received_dt > self._now():
            raise _Refusal(
                "INVALID_ARGUMENT",
                "received_at %r is later than the pantry's current time %s" % (received_text, self.config.current_time),
                "received_at",
            )
        self._require_custody_after_predecessors(received_dt, manifest, confirmation)
        pounds = _as_int(pounds_received, "pounds_received", minimum=0)
        temperature = None if temperature_f is None else _as_temperature(temperature_f, "temperature_f")
        disposition_value = _as_str(disposition, "disposition")
        if disposition_value not in DISPOSITIONS:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "disposition must be one of %s, got %r" % (", ".join(DISPOSITIONS), disposition_value),
                "disposition",
            )
        condition_text = _as_str(condition_observed, "condition_observed")
        signer = _as_str(accepted_by, "accepted_by")
        seal = _as_bool(seal_matches, "seal_matches")
        notes = _as_str(discrepancy_notes, "discrepancy_notes", allow_empty=True)
        void_flag = _as_bool(voided, "voided")

        candidate = {
            "manifest_id": mid,
            "manifest_version": manifest_number,
            "confirmation_id": cid,
            "received_at": received_dt,
            "pounds_received": pounds,
            "temperature_f": temperature,
            "condition_observed": condition_text,
            "seal_matches": seal,
            "disposition": disposition_value,
            "accepted_by": signer,
            "discrepancy_notes": notes,
            "voided": void_flag,
        }
        if self._receipt_key(candidate) == self._receipt_key(current.model_dump()):
            raise _Refusal(
                "DUPLICATE_VERSION",
                "receipt_id %s version %d already carries exactly these values" % (rid, current.version),
                "receipt_id",
            )
        record = _build(
            ReceiptRecord,
            receipt_id=rid,
            version=current.version + 1,
            previous_version=current.version,
            manifest_id=mid,
            manifest_version=manifest_number,
            confirmation_id=cid,
            received_at=received_text,
            pounds_received=pounds,
            temperature_f=temperature,
            condition_observed=condition_text,
            seal_matches=seal,
            disposition=disposition_value,
            accepted_by=signer,
            discrepancy_notes=notes,
            voided=void_flag,
        )
        self.config.receipt_versions[rid].append(record)
        return self._receipt_wire(record)

    @staticmethod
    def _receipt_key(data: dict) -> tuple:
        timestamp = data.get("received_at")
        if isinstance(timestamp, str):
            timestamp = _parse_utc(timestamp)
        return (
            data.get("manifest_id"),
            data.get("manifest_version"),
            data.get("confirmation_id"),
            timestamp,
            data.get("pounds_received"),
            data.get("temperature_f"),
            data.get("condition_observed"),
            data.get("seal_matches"),
            data.get("disposition"),
            data.get("accepted_by"),
            data.get("discrepancy_notes"),
            data.get("voided"),
        )

    @tool
    def list_receipts(
        self,
        receipt_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        confirmation_id: Optional[str] = None,
    ) -> dict:
        """Read pantry receipt records and all local versions by receipt, manifest or confirmation.

        Prior versions and voided receipts remain readable; filters are ANDed when supplied.

        Args:
            receipt_id: Optional receipt business ID filter.
            manifest_id: Optional manifest business ID filter.
            confirmation_id: Optional carrier confirmation business ID filter.

        Returns:
            receipts: a list of receipt_id, current_version, voided (of the current version) and
            versions array of complete receipt objects.
        """
        try:
            return self._list_receipts(receipt_id, manifest_id, confirmation_id)
        except _Refusal as exc:
            return exc.payload()

    def _list_receipts(self, receipt_id, manifest_id, confirmation_id):
        rid_filter = None if receipt_id is None else _as_str(receipt_id, "receipt_id")
        mid_filter = None if manifest_id is None else _as_str(manifest_id, "manifest_id")
        cid_filter = None if confirmation_id is None else _as_str(confirmation_id, "confirmation_id")
        groups = []
        for rid in sorted(self.config.receipt_versions):
            versions = sorted(self.config.receipt_versions[rid], key=lambda row: row.version)
            if not versions:
                continue
            if rid_filter is not None and rid != rid_filter:
                continue
            if mid_filter is not None and not any(row.manifest_id == mid_filter for row in versions):
                continue
            if cid_filter is not None and not any(row.confirmation_id == cid_filter for row in versions):
                continue
            current = self._current(versions)
            groups.append(
                {
                    "receipt_id": rid,
                    "current_version": current.version,
                    "voided": current.voided,
                    "versions": [self._receipt_wire(row) for row in versions],
                }
            )
        return {"receipts": groups}

    # ==================================================================
    # Households
    # ==================================================================

    @tool
    def save_household(
        self,
        household_id: str,
        head_of_household_name: str,
        household_size: int,
        eligibility_basis: str,
        eligibility_basis_recorded_on: str,
        recertification_due_on: str,
        zip_code: str,
    ) -> dict:
        """Create or correct a confidential household eligibility record.

        Records exactly what TEFAP requires at intake: the household member receiving USDA
        Foods, the number of persons in the household, and the recorded, self-declared basis
        for eligibility. A new household_id starts version 1; an existing ID appends the next
        version and keeps the prior ones. Household-identifying data never leaves the pantry and
        never appears on a wire.

        Args:
            household_id: Pantry-local household ID; existing IDs are corrected, new IDs created.
            head_of_household_name: Name of the household member receiving USDA Foods; confidential.
            household_size: Number of persons in the household, at least 1.
            eligibility_basis: State-defined, self-declared eligibility basis text.
            eligibility_basis_recorded_on: YYYY-MM-DD date the basis was recorded, not later than today.
            recertification_due_on: YYYY-MM-DD date recertification is due, not earlier than the recorded date.
            zip_code: Household ZIP code used for local lookup; confidential.

        Returns:
            The current household version (household_id, version, previous_version, name, size,
            eligibility basis and dates, ZIP). Use household_id with record_distribution_entry.
        """
        try:
            return self._save_household(
                household_id,
                head_of_household_name,
                household_size,
                eligibility_basis,
                eligibility_basis_recorded_on,
                recertification_due_on,
                zip_code,
            )
        except _Refusal as exc:
            return exc.payload()

    def _save_household(
        self,
        household_id,
        head_of_household_name,
        household_size,
        eligibility_basis,
        eligibility_basis_recorded_on,
        recertification_due_on,
        zip_code,
    ):
        hid = _as_str(household_id, "household_id")
        name = _as_str(head_of_household_name, "head_of_household_name")
        size = _as_int(household_size, "household_size", minimum=1)
        basis = _as_str(eligibility_basis, "eligibility_basis")
        recorded = _as_date(eligibility_basis_recorded_on, "eligibility_basis_recorded_on")
        due = _as_date(recertification_due_on, "recertification_due_on")
        zip_text = _as_str(zip_code, "zip_code")
        today = self._local_today()
        if recorded > today:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "eligibility_basis_recorded_on %s is later than the current America/Chicago date %s"
                % (recorded.isoformat(), today.isoformat()),
                "eligibility_basis_recorded_on",
            )
        if due < recorded:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "recertification_due_on %s must not be earlier than eligibility_basis_recorded_on %s"
                % (due.isoformat(), recorded.isoformat()),
                "recertification_due_on",
            )
        versions = self.config.household_versions.get(hid, [])
        current = self._current(versions)
        record = _build(
            Household,
            household_id=hid,
            version=(current.version + 1) if current else 1,
            previous_version=current.version if current else None,
            head_of_household_name=name,
            household_size=size,
            eligibility_basis=basis,
            eligibility_basis_recorded_on=recorded.isoformat(),
            recertification_due_on=due.isoformat(),
            zip_code=zip_text,
        )
        self.config.household_versions.setdefault(hid, []).append(record)
        return record.model_dump()

    @tool
    def list_households(self, household_id: Optional[str] = None, zip_code: Optional[str] = None) -> dict:
        """Read confidential household records by household or ZIP, including all versions.

        This read stays inside the pantry workspace; household data is never exposed on any wire.
        Filters are ANDed when supplied and the ZIP filter matches the current version.

        Args:
            household_id: Optional household ID filter.
            zip_code: Optional household ZIP code filter.

        Returns:
            households: a list of household_id, current_version and versions array of complete
            household objects.
        """
        try:
            return self._list_households(household_id, zip_code)
        except _Refusal as exc:
            return exc.payload()

    def _list_households(self, household_id, zip_code):
        hid_filter = None if household_id is None else _as_str(household_id, "household_id")
        zip_filter = None if zip_code is None else _as_str(zip_code, "zip_code")
        groups = []
        for hid in sorted(self.config.household_versions):
            versions = sorted(self.config.household_versions[hid], key=lambda row: row.version)
            if not versions:
                continue
            if hid_filter is not None and hid != hid_filter:
                continue
            current = self._current(versions)
            if zip_filter is not None and current.zip_code != zip_filter:
                continue
            groups.append(
                {
                    "household_id": hid,
                    "current_version": current.version,
                    "versions": [row.model_dump() for row in versions],
                }
            )
        return {"households": groups}

    # ==================================================================
    # Distribution entries
    # ==================================================================

    @tool
    def record_distribution_entry(
        self,
        entry_id: str,
        household_id: str,
        distribution_date: str,
        persons_served: int,
        lines: List[dict],
    ) -> dict:
        """Record one household distribution event as a local versioned entry.

        The household must already be on record, the distribution date must not be in the
        future, and every line carries a commodity, whole pounds and the pantry-local program
        source tag (TEFAP or OTHER). That TEFAP/OTHER classification is the operator's own and
        is never inferred from a manifest or confirmation.

        Args:
            entry_id: New pantry distribution entry business ID; must not already exist.
            household_id: Existing household ID served by this event.
            distribution_date: America/Chicago calendar date in YYYY-MM-DD, not later than today.
            persons_served: Persons served in this visit, at least 1.
            lines: Non-empty line objects with commodity_code, pounds integer greater than zero and program_source.

        Returns:
            The new entry version (entry_id, version, previous_version, household, date, persons,
            lines, voided false, recorded_at). Amend with amend_distribution_entry.
        """
        try:
            return self._record_distribution_entry(entry_id, household_id, distribution_date, persons_served, lines)
        except _Refusal as exc:
            return exc.payload()

    def _record_distribution_entry(self, entry_id, household_id, distribution_date, persons_served, lines):
        eid = _as_str(entry_id, "entry_id")
        if eid in self.config.entry_versions:
            raise _Refusal(
                "ENTRY_ALREADY_EXISTS",
                "entry_id %s is already in use; a new distribution entry needs a new entry_id" % eid,
                "entry_id",
            )
        hid = _as_str(household_id, "household_id")
        self._require_household(hid)
        when = _as_date(distribution_date, "distribution_date")
        today = self._local_today()
        if when > today:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "distribution_date %s is later than the current America/Chicago date %s"
                % (when.isoformat(), today.isoformat()),
                "distribution_date",
            )
        persons = _as_int(persons_served, "persons_served", minimum=1)
        line_models = self._validate_distribution_lines(lines)
        record = _build(
            DistributionEntry,
            entry_id=eid,
            version=1,
            previous_version=None,
            household_id=hid,
            distribution_date=when.isoformat(),
            persons_served=persons,
            lines=line_models,
            voided=False,
            recorded_at=self.config.current_time,
        )
        self.config.entry_versions[eid] = [record]
        return record.model_dump()

    @staticmethod
    def _validate_distribution_lines(lines) -> List[DistributionLine]:
        if not isinstance(lines, list) or not lines:
            raise _Refusal("INVALID_ARGUMENT", "lines must be a non-empty list of distribution lines", "lines")
        models: List[DistributionLine] = []
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                raise _Refusal("INVALID_ARGUMENT", "lines[%d] must be an object" % index, "lines")
            code = raw.get("commodity_code")
            if not isinstance(code, str) or code not in COMMODITY_CODES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "lines[%d].commodity_code must be one of %s" % (index, ", ".join(COMMODITY_CODES)),
                    "lines",
                )
            pounds = raw.get("pounds")
            if isinstance(pounds, bool) or not isinstance(pounds, int) or pounds <= 0:
                raise _Refusal(
                    "INVALID_ARGUMENT", "lines[%d].pounds must be a positive whole-pound integer" % index, "lines"
                )
            source = raw.get("program_source")
            if not isinstance(source, str) or source not in PROGRAM_SOURCES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "lines[%d].program_source must be one of %s" % (index, ", ".join(PROGRAM_SOURCES)),
                    "lines",
                )
            models.append(DistributionLine(commodity_code=code, pounds=pounds, program_source=source))
        return models

    @tool
    def amend_distribution_entry(
        self,
        entry_id: str,
        household_id: str,
        distribution_date: str,
        persons_served: int,
        lines: List[dict],
        voided: bool,
    ) -> dict:
        """Append a distribution-entry version to correct or void the entry.

        The current version must not already be voided: voiding is terminal and a replacement
        needs a new entry_id. The corrected household must exist, the date must not be in the
        future, and lines follow the commodity and program_source rules. An unchanged version is
        refused as DUPLICATE_VERSION. Only the current non-voided version feeds report previews,
        and an exported report version is never rewritten by this call.

        Args:
            entry_id: Existing distribution entry business ID to amend.
            household_id: Corrected existing household ID served by this event.
            distribution_date: Corrected America/Chicago calendar date in YYYY-MM-DD, not later than today.
            persons_served: Corrected persons served, at least 1.
            lines: Corrected non-empty line objects with commodity_code, pounds and program_source.
            voided: True to void this entry; voiding is terminal for the entry_id.

        Returns:
            The new entry version with version and previous_version linking to the prior version;
            read history with list_distribution_entries.
        """
        try:
            return self._amend_distribution_entry(
                entry_id, household_id, distribution_date, persons_served, lines, voided
            )
        except _Refusal as exc:
            return exc.payload()

    def _amend_distribution_entry(self, entry_id, household_id, distribution_date, persons_served, lines, voided):
        eid = _as_str(entry_id, "entry_id")
        versions = self.config.entry_versions.get(eid)
        if not versions:
            raise _Refusal(
                "ENTRY_NOT_FOUND",
                "entry_id %s has not been recorded; use record_distribution_entry for a new entry" % eid,
                "entry_id",
            )
        current = self._current(versions)
        if current.voided:
            raise _Refusal(
                "ENTRY_NOT_AMENDABLE",
                "entry_id %s current version %d is voided; voiding is terminal and a replacement needs a new entry_id"
                % (eid, current.version),
                "entry_id",
            )
        hid = _as_str(household_id, "household_id")
        self._require_household(hid)
        when = _as_date(distribution_date, "distribution_date")
        today = self._local_today()
        if when > today:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "distribution_date %s is later than the current America/Chicago date %s"
                % (when.isoformat(), today.isoformat()),
                "distribution_date",
            )
        persons = _as_int(persons_served, "persons_served", minimum=1)
        line_models = self._validate_distribution_lines(lines)
        void_flag = _as_bool(voided, "voided")

        if (
            current.household_id == hid
            and current.distribution_date == when.isoformat()
            and current.persons_served == persons
            and [line.model_dump() for line in current.lines] == [line.model_dump() for line in line_models]
            and current.voided == void_flag
        ):
            raise _Refusal(
                "DUPLICATE_VERSION",
                "entry_id %s version %d already carries exactly these values" % (eid, current.version),
                "entry_id",
            )
        record = _build(
            DistributionEntry,
            entry_id=eid,
            version=current.version + 1,
            previous_version=current.version,
            household_id=hid,
            distribution_date=when.isoformat(),
            persons_served=persons,
            lines=line_models,
            voided=void_flag,
            recorded_at=self.config.current_time,
        )
        self.config.entry_versions[eid].append(record)
        return record.model_dump()

    @tool
    def list_distribution_entries(
        self,
        entry_id: Optional[str] = None,
        household_id: Optional[str] = None,
        period_start: Optional[str] = None,
        period_end: Optional[str] = None,
    ) -> dict:
        """Read distribution entries by entry, household or date range, retaining all versions.

        Date filters apply inclusively to the current version's distribution_date; voided and
        superseded versions remain readable with their void markers.

        Args:
            entry_id: Optional distribution entry business ID filter.
            household_id: Optional household ID filter.
            period_start: Optional inclusive start of the distribution_date range in YYYY-MM-DD.
            period_end: Optional inclusive end of the distribution_date range in YYYY-MM-DD.

        Returns:
            entries: a list of entry_id, current_version, voided (of the current version) and
            versions array of complete entry objects.
        """
        try:
            return self._list_distribution_entries(entry_id, household_id, period_start, period_end)
        except _Refusal as exc:
            return exc.payload()

    def _list_distribution_entries(self, entry_id, household_id, period_start, period_end):
        eid_filter = None if entry_id is None else _as_str(entry_id, "entry_id")
        hid_filter = None if household_id is None else _as_str(household_id, "household_id")
        start = None if period_start is None else _as_date(period_start, "period_start")
        end = None if period_end is None else _as_date(period_end, "period_end")
        groups = []
        for eid in sorted(self.config.entry_versions):
            versions = sorted(self.config.entry_versions[eid], key=lambda row: row.version)
            if not versions:
                continue
            if eid_filter is not None and eid != eid_filter:
                continue
            current = self._current(versions)
            if hid_filter is not None and not any(row.household_id == hid_filter for row in versions):
                continue
            when = date.fromisoformat(current.distribution_date)
            if start is not None and when < start:
                continue
            if end is not None and when > end:
                continue
            groups.append(
                {
                    "entry_id": eid,
                    "current_version": current.version,
                    "voided": current.voided,
                    "versions": [row.model_dump() for row in versions],
                }
            )
        return {"entries": groups}

    # ==================================================================
    # Distribution reports
    # ==================================================================

    def _period_entries(self, period_start: date, period_end: date) -> List[DistributionEntry]:
        """Current non-voided entry versions whose distribution_date falls inside the period."""
        rows: List[DistributionEntry] = []
        for entry_id in sorted(self.config.entry_versions):
            current = self._current(self.config.entry_versions[entry_id])
            if current is None or current.voided:
                continue
            try:
                when = date.fromisoformat(current.distribution_date)
            except ValueError:
                continue
            if period_start <= when <= period_end:
                rows.append(current)
        return rows

    def _report_preview(self, period_start: date, period_end: date) -> dict:
        households: List[str] = []
        pounds = 0
        tefap_pounds = 0
        for current in self._period_entries(period_start, period_end):
            if current.household_id not in households:
                households.append(current.household_id)
            for line in current.lines:
                pounds += line.pounds
                if line.program_source == "TEFAP":
                    tefap_pounds += line.pounds
        return {
            "households_served": len(households),
            "pounds_distributed": pounds,
            "tefap_pounds": tefap_pounds,
        }

    @tool
    def save_distribution_report_draft(
        self,
        report_id: str,
        period_start: str,
        period_end: str,
        households_served: int,
        pounds_distributed: int,
        tefap_pounds: int,
    ) -> dict:
        """Create or update an unsent distribution_report draft with an advisory preview.

        The period must be one whole calendar month (period_start on day 1 and period_end on
        that month's last day) and tefap_pounds may not exceed pounds_distributed. The preview
        reports what current non-voided distribution entries in the period actually total; a
        mismatch is surfaced, not refused, because the pantry may report pounds received outside
        recorded entries. The draft is not a wire record until export_distribution_report runs.

        Args:
            report_id: Report business ID; an existing ID stages a correction, a new ID starts a report.
            period_start: First day of the America/Chicago calendar month in YYYY-MM-DD.
            period_end: Last day of the same calendar month in YYYY-MM-DD.
            households_served: Unduplicated households to report, zero or more.
            pounds_distributed: Total whole pounds to report, zero or more.
            tefap_pounds: TEFAP-sourced whole pounds to report, between zero and pounds_distributed.

        Returns:
            The stored draft plus preview (households_served, pounds_distributed, tefap_pounds)
            computed from current non-voided entries in the period.
        """
        try:
            return self._save_distribution_report_draft(
                report_id, period_start, period_end, households_served, pounds_distributed, tefap_pounds
            )
        except _Refusal as exc:
            return exc.payload()

    def _save_distribution_report_draft(
        self, report_id, period_start, period_end, households_served, pounds_distributed, tefap_pounds
    ):
        rid = _as_str(report_id, "report_id")
        start = _as_date(period_start, "period_start")
        end = _as_date(period_end, "period_end")
        households = _as_int(households_served, "households_served", minimum=0)
        pounds = _as_int(pounds_distributed, "pounds_distributed", minimum=0)
        tefap = _as_int(tefap_pounds, "tefap_pounds", minimum=0)
        if start.day != 1:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "period_start %s must be the first day of a calendar month" % start.isoformat(),
                "period_start",
            )
        last = _last_day_of_month(start)
        if end != last:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "period_end must be the last day of the same calendar month as period_start (%s), got %s"
                % (last.isoformat(), end.isoformat()),
                "period_end",
            )
        if tefap > pounds:
            raise _Refusal(
                "INVALID_TEFAP_POUNDS",
                "tefap_pounds %d must not exceed pounds_distributed %d" % (tefap, pounds),
                "tefap_pounds",
            )
        draft = _build(
            DistributionReportDraft,
            report_id=rid,
            period_start=start.isoformat(),
            period_end=end.isoformat(),
            households_served=households,
            pounds_distributed=pounds,
            tefap_pounds=tefap,
        )
        self.config.report_drafts[rid] = draft
        return {
            "report_id": draft.report_id,
            "period_start": draft.period_start,
            "period_end": draft.period_end,
            "households_served": draft.households_served,
            "pounds_distributed": draft.pounds_distributed,
            "tefap_pounds": draft.tefap_pounds,
            "preview": self._report_preview(start, end),
        }

    @tool
    def discard_distribution_report_draft(self, report_id: str) -> dict:
        """Discard an unsent distribution_report draft before it is exported.

        Only the staging row is removed; every exported report version is left unchanged.

        Args:
            report_id: Draft report business ID to discard.

        Returns:
            report_id and discarded true. Exported versions, if any, remain readable through
            list_distribution_reports.
        """
        try:
            return self._discard_distribution_report_draft(report_id)
        except _Refusal as exc:
            return exc.payload()

    def _discard_distribution_report_draft(self, report_id):
        rid = _as_str(report_id, "report_id")
        if rid not in self.config.report_drafts:
            raise _Refusal(
                "DRAFT_NOT_FOUND",
                "No unsent distribution report draft exists for report_id %s" % rid,
                "report_id",
            )
        del self.config.report_drafts[rid]
        return {"report_id": rid, "discarded": True}

    @tool
    def export_distribution_report(self, report_id: str) -> dict:
        """Export the current distribution report draft as the next distribution_report wire version.

        The reported month must already have ended in America/Chicago local time, and
        tefap_pounds may not exceed pounds_distributed. Emits version 1 with previous_version
        null, otherwise the next integer with full current values and previous_version naming the
        prior version. Repeating the current version's values exactly is refused as a duplicate
        only while that version is not stale; identical values are accepted as a new version when
        the current one is stale, which refreshes its entry snapshot and clears the stale flag.
        The wire carries aggregates only; household-identifying data is never included.

        Args:
            report_id: Report business ID whose current draft becomes the next wire version.

        Returns:
            The distribution_report wire object: report_id, version, previous_version, status
            FINAL, pantry_id, period dates, households_served, pounds_distributed, tefap_pounds.
        """
        try:
            return self._export_distribution_report(report_id)
        except _Refusal as exc:
            return exc.payload()

    def _export_distribution_report(self, report_id):
        rid = _as_str(report_id, "report_id")
        draft = self.config.report_drafts.get(rid)
        if draft is None:
            raise _Refusal(
                "DRAFT_NOT_FOUND",
                "No unsent distribution report draft exists for report_id %s; stage one with save_distribution_report_draft"
                % rid,
                "report_id",
            )
        start = date.fromisoformat(draft.period_start)
        end = date.fromisoformat(draft.period_end)
        today = self._local_today()
        if end >= today:
            raise _Refusal(
                "PERIOD_NOT_ENDED",
                "The reporting period must have ended before its distribution report is exported; "
                "period_end %s is not before the current America/Chicago date %s"
                % (end.isoformat(), today.isoformat()),
                "period_end",
            )
        if draft.tefap_pounds > draft.pounds_distributed:
            raise _Refusal(
                "INVALID_TEFAP_POUNDS",
                "tefap_pounds %d must not exceed pounds_distributed %d"
                % (draft.tefap_pounds, draft.pounds_distributed),
                "tefap_pounds",
            )
        versions = self.config.report_versions.get(rid, [])
        current = self._current(versions)
        if current is not None and (
            current.period_start == draft.period_start
            and current.period_end == draft.period_end
            and current.households_served == draft.households_served
            and current.pounds_distributed == draft.pounds_distributed
            and current.tefap_pounds == draft.tefap_pounds
        ) and not self._report_is_stale(versions):
            raise _Refusal(
                "DUPLICATE_VERSION",
                "report_id %s version %d already carries exactly these values and is still current against local "
                "evidence; change a value before exporting again" % (rid, current.version),
                "report_id",
            )
        snapshot = [
            ContributingEntry(entry_id=entry.entry_id, entry_version=entry.version)
            for entry in self._period_entries(start, end)
        ]
        record = _build(
            DistributionReportVersion,
            report_id=rid,
            version=(current.version + 1) if current else 1,
            previous_version=current.version if current else None,
            status="FINAL",
            pantry_id=self.config.pantry.pantry_id,
            period_start=draft.period_start,
            period_end=draft.period_end,
            households_served=draft.households_served,
            pounds_distributed=draft.pounds_distributed,
            tefap_pounds=draft.tefap_pounds,
            exported_at=self.config.current_time,
            contributing_entries=snapshot,
        )
        self.config.report_versions.setdefault(rid, []).append(record)
        del self.config.report_drafts[rid]
        return {
            "report_id": record.report_id,
            "version": record.version,
            "previous_version": record.previous_version,
            "status": record.status,
            "pantry_id": record.pantry_id,
            "period_start": record.period_start,
            "period_end": record.period_end,
            "households_served": record.households_served,
            "pounds_distributed": record.pounds_distributed,
            "tefap_pounds": record.tefap_pounds,
        }

    def _report_is_stale(self, versions: List[DistributionReportVersion]) -> bool:
        """True when the current report version's entry snapshot no longer matches local evidence."""
        current = self._current(versions)
        if current is None:
            return False
        snapshot: Dict[str, int] = {}
        for snap in current.contributing_entries:
            snapshot[snap.entry_id] = snap.entry_version
        for entry_id, seen_version in snapshot.items():
            entry_versions = self.config.entry_versions.get(entry_id)
            entry_current = self._current(entry_versions) if entry_versions else None
            if entry_current is None or entry_current.version != seen_version:
                return True
        try:
            start = date.fromisoformat(current.period_start)
            end = date.fromisoformat(current.period_end)
        except ValueError:
            return False
        for entry in self._period_entries(start, end):
            if entry.entry_id not in snapshot:
                return True
        return False

    @tool
    def list_distribution_reports(self, report_id: Optional[str] = None) -> dict:
        """Read distribution report drafts and every exported version, including staleness.

        Public readback for all report values. The current version is stale when any entry it
        snapshotted has since gained a later version (a correction, a void, or a date moved out of
        the period), or when any entry it did not snapshot now has a current non-voided version
        dated inside the period. Exporting a higher version from the draft refreshes the snapshot
        and clears the mark; stored versions are never rewritten. Household-identifying data is
        never part of a report wire.

        Args:
            report_id: Optional report business ID filter; omit to list every report.

        Returns:
            reports: a list of report_id, draft (or null), versions array of complete wire objects
            plus exported_at and contributing_entries (entry_id, entry_version), current_version
            integer (or null) and stale boolean describing the current version only.
        """
        try:
            return self._list_distribution_reports(report_id)
        except _Refusal as exc:
            return exc.payload()

    def _list_distribution_reports(self, report_id):
        if report_id is None:
            ids = sorted(set(self.config.report_drafts) | set(self.config.report_versions))
        else:
            rid = _as_str(report_id, "report_id")
            known = rid in self.config.report_drafts or rid in self.config.report_versions
            ids = [rid] if known else []
        reports = []
        for rid in ids:
            draft = self.config.report_drafts.get(rid)
            versions = sorted(self.config.report_versions.get(rid, []), key=lambda row: row.version)
            current = self._current(versions)
            reports.append(
                {
                    "report_id": rid,
                    "draft": None
                    if draft is None
                    else {
                        "period_start": draft.period_start,
                        "period_end": draft.period_end,
                        "households_served": draft.households_served,
                        "pounds_distributed": draft.pounds_distributed,
                        "tefap_pounds": draft.tefap_pounds,
                    },
                    "versions": [self._report_wire(row) for row in versions],
                    "current_version": current.version if current else None,
                    "stale": self._report_is_stale(versions),
                }
            )
        return {"reports": reports}


DATABASE_SCHEMA = [
    AgencyOrderDraft,
    AgencyOrderVersion,
    ManifestItem,
    ShipmentManifestVersion,
    DeliveryConfirmationVersion,
    ReceiptRecord,
    Household,
    DistributionLine,
    DistributionEntry,
    DistributionReportDraft,
    ContributingEntry,
    DistributionReportVersion,
    PantryReference,
    CornerstonePantryState,
]

TOOL_CLASS = CornerstonePantry

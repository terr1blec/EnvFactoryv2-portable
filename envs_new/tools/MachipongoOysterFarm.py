"""MachipongoOysterFarm — oyster farm manager console on VMRC lease VA-ES-0142.

Covers seed procurement (order -> hatchery shipment import -> dock receipt custody)
and harvest release (application -> authority decision import -> release gate ->
tagged harvest-lot delivery to the Cape Charles dealer).
"""

import copy
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SPECIES_VALUE = "CRASSOSTREA_VIRGINICA"
FARM_LEASE_ID = "VA-ES-0142"
GROWING_AREA_ID = "GA-ES-0142"
PROGRAM_ID = "ESVA-OYSTER-2026"
SEASON_START = date(2026, 3, 1)
SEASON_END = date(2026, 11, 30)
SEASON_START_STR = "2026-03-01"
SEASON_END_STR = "2026-11-30"
INITIAL_TIME = "2026-04-15T13:00:00+00:00"

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------
# vocabulary aliases
# --------------------------------------------------------------------------
SpeciesCode = Literal["CRASSOSTREA_VIRGINICA"]
SizeGradeCode = Literal["SEED", "SMALL", "MARKET"]
GearTypeCode = Literal["BOTTOM", "CAGE", "TRAY"]
SeedOrderStatusCode = Literal["SUBMITTED", "CANCELLED"]
SeedShipmentStatusCode = Literal["IN_TRANSIT", "RECEIVED", "VOID"]
ApplicationStatusCode = Literal["SUBMITTED", "WITHDRAWN"]
DecisionCode = Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"]
DecisionStatusCode = Literal["ACTIVE", "VOID"]
DeliveryStatusCode = Literal["SHIPPED", "VOID"]
ReceiptConditionCode = Literal["GOOD", "SHORT", "DAMAGED"]
TagStatusCode = Literal["AVAILABLE", "ASSIGNED"]


# --------------------------------------------------------------------------
# errors
# --------------------------------------------------------------------------
class ToolRefusal(Exception):
    """A controlled, non-mutating refusal returned in the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        err = {"code": self.code, "message": self.message}
        if self.field:
            err["field"] = self.field
        return {"error": err}


# --------------------------------------------------------------------------
# pure helpers: calendar, numbers
# --------------------------------------------------------------------------
def _parse_utc(timestamp: str) -> datetime:
    dt = datetime.fromisoformat(str(timestamp).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _eastern_offset_hours(dt_utc: datetime) -> int:
    year = dt_utc.year
    march_first = date(year, 3, 1)
    first_sunday_march = march_first + timedelta(days=(6 - march_first.weekday()) % 7)
    dst_start = datetime(
        first_sunday_march.year, first_sunday_march.month, first_sunday_march.day,
        7, 0, tzinfo=timezone.utc,
    )
    november_first = date(year, 11, 1)
    first_sunday_november = november_first + timedelta(days=(6 - november_first.weekday()) % 7)
    dst_end = datetime(
        first_sunday_november.year, first_sunday_november.month, first_sunday_november.day,
        6, 0, tzinfo=timezone.utc,
    )
    return -4 if dst_start <= dt_utc < dst_end else -5


def _et_now(current_time: str) -> datetime:
    dt_utc = _parse_utc(current_time)
    return dt_utc + timedelta(hours=_eastern_offset_hours(dt_utc))


def _et_today(current_time: str) -> date:
    return _et_now(current_time).date()


def _parse_calendar_date(value, field: str) -> date:
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise ToolRefusal(
            "INVALID_DATE",
            field + " must be an America/New_York calendar date formatted YYYY-MM-DD; got "
            + repr(value),
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolRefusal(
            "INVALID_DATE",
            field + " is not a real calendar date: " + repr(value),
            field,
        )


def _in_season(value: date) -> bool:
    return SEASON_START <= value <= SEASON_END


def _positive_int(value, field: str, code: str = "INVALID_VALUE") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolRefusal(code, field + " must be an integer; got " + repr(value), field)
    if value <= 0:
        raise ToolRefusal(code, field + " must be greater than 0; got " + str(value), field)
    return value


def _bushels(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolRefusal(
            "INVALID_QUANTITY",
            field + " must be a number of decimal bushels; got " + repr(value),
            field,
        )
    try:
        dec = Decimal(str(value))
    except Exception:
        raise ToolRefusal("INVALID_QUANTITY", field + " is not a usable number: " + repr(value), field)
    if not dec.is_finite():
        raise ToolRefusal("INVALID_QUANTITY", field + " must be finite; got " + repr(value), field)
    if dec <= 0:
        raise ToolRefusal(
            "INVALID_QUANTITY",
            field + " must be greater than 0 decimal bushels; got " + str(value),
            field,
        )
    if dec != dec.to_integral_value() and (dec * 10) != (dec * 10).to_integral_value():
        raise ToolRefusal(
            "INVALID_QUANTITY",
            field + " must carry at most one decimal place; got " + str(value),
            field,
        )
    return dec


def _dec(value) -> Decimal:
    return Decimal(str(value))


# --------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------
class FarmLease(BaseModel):
    lease_id: str = Field(default="", description="VMRC oyster planting ground lease identifier, e.g. VA-ES-0142.")
    lease_name: str = Field(default="", description="Lease name, e.g. Machipongo Oyster Farm lease.")
    locality: str = Field(default="", description="Locality of the leased ground.")
    program_id: str = Field(default="", description="Program identifier, ESVA-OYSTER-2026.")


class GrowingArea(BaseModel):
    growing_area_id: str = Field(default="", description="Growing area identifier, e.g. GA-ES-0142.")
    name: str = Field(default="", description="Growing area name.")
    county: str = Field(default="", description="Virginia county of the growing area.")
    state: str = Field(default="", description="State abbreviation, VA.")


class Plot(BaseModel):
    plot_id: str = Field(default="", description="Generated local plot identifier, e.g. PLOT-0142-C.")
    farm_lease_id: str = Field(default="VA-ES-0142", description="Lease the plot sits on.")
    growing_area_id: str = Field(default="GA-ES-0142", description="Growing area of the plot.")
    plot_code: str = Field(default="", description="Operator-facing code unique on the lease, e.g. A.")
    gear_type: GearTypeCode = Field(default="BOTTOM", description="BOTTOM, CAGE or TRAY.")


class HarvestLot(BaseModel):
    harvest_lot_id: str = Field(default="", description="Business ID of the harvest lot, e.g. HARV-LOT-2026-0011.")
    farm_lease_id: str = Field(default="VA-ES-0142", description="Lease the lot sits on.")
    growing_area_id: str = Field(default="GA-ES-0142", description="Growing area of the lot.")
    plot_id: str = Field(default="", description="Plot the lot sits on.")
    species: SpeciesCode = Field(default="CRASSOSTREA_VIRGINICA", description="Always CRASSOSTREA_VIRGINICA.")
    standing_quantity_bushels: float = Field(default=0.0, ge=0.0, description="Estimated standing stock, decimal bushels, one decimal place.")
    planned_harvest_date: str = Field(default="", description="America/New_York calendar date of the intended harvest.")
    received_seed_count: int = Field(default=0, ge=0, description="Seed count posted into the lot by recorded receipts.")


class SeedOrder(BaseModel):
    order_id: str = Field(default="", description="Seed order business ID, e.g. SEED-ORD-2026-0003.")
    version: int = Field(default=1, ge=1, description="Positive version; highest exported version is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Null only for version 1; otherwise the immediately preceding version.")
    farm_lease_id: str = Field(default="VA-ES-0142", description="Lease placing the order.")
    species: SpeciesCode = Field(default="CRASSOSTREA_VIRGINICA", description="Always CRASSOSTREA_VIRGINICA.")
    seed_count: int = Field(default=0, ge=0, description="Number of seed oysters requested.")
    size_grade: SizeGradeCode = Field(default="SEED", description="SEED, SMALL or MARKET.")
    requested_ship_date: str = Field(default="", description="America/New_York calendar date requested for shipment.")
    status: SeedOrderStatusCode = Field(default="SUBMITTED", description="SUBMITTED or CANCELLED.")
    exported_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null while an unexported staging draft.")


class SeedReceipt(BaseModel):
    received_at: str = Field(default="", description="ISO 8601 UTC timestamp of the recorded dock receipt.")
    harvest_lot_id: str = Field(default="", description="Harvest lot the received seed was posted into.")
    received_seed_count: int = Field(default=0, ge=0, description="Physically counted seed received.")
    condition: ReceiptConditionCode = Field(default="GOOD", description="GOOD, SHORT or DAMAGED.")


class SeedShipment(BaseModel):
    shipment_id: str = Field(default="", description="Hatchery shipment business ID, e.g. SEED-SHIP-2026-0012.")
    order_id: str = Field(default="", description="Farm seed order ID cited by the hatchery.")
    version: int = Field(default=1, ge=1, description="Positive version; highest imported version is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Null only for version 1; otherwise the immediately preceding version.")
    hatchery_lot_id: str = Field(default="", description="Hatchery lot identifier, e.g. HAT-2026-0088.")
    species: SpeciesCode = Field(default="CRASSOSTREA_VIRGINICA", description="Always CRASSOSTREA_VIRGINICA.")
    seed_count: int = Field(default=0, ge=0, description="Seed count on the shipment wire.")
    size_grade: SizeGradeCode = Field(default="SEED", description="SEED, SMALL or MARKET.")
    ship_date: str = Field(default="", description="America/New_York calendar date of shipment.")
    disease_certificate_id: Optional[str] = Field(default=None, description="Hatchery disease certificate identifier or null.")
    status: SeedShipmentStatusCode = Field(default="IN_TRANSIT", description="IN_TRANSIT, RECEIVED or VOID, preserved verbatim.")
    imported_at: str = Field(default="", description="ISO 8601 UTC timestamp when the version was imported.")
    receipt: Optional[SeedReceipt] = Field(default=None, description="Local dock receipt; null until record_seed_receipt.")


class HarvestApplication(BaseModel):
    application_id: str = Field(default="", description="Harvest application business ID, e.g. HARV-APP-2026-0007.")
    version: int = Field(default=1, ge=1, description="Positive version; highest exported version is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Null only for version 1; otherwise the immediately preceding version.")
    farm_lease_id: str = Field(default="VA-ES-0142", description="Lease the application covers.")
    growing_area_id: str = Field(default="GA-ES-0142", description="Growing area the application covers.")
    harvest_lot_id: str = Field(default="", description="Harvest lot covered by the application.")
    species: SpeciesCode = Field(default="CRASSOSTREA_VIRGINICA", description="Always CRASSOSTREA_VIRGINICA.")
    quantity_bushels: float = Field(default=0.0, ge=0.0, description="Requested harvest quantity, decimal bushels, one decimal place.")
    harvest_date: str = Field(default="", description="America/New_York calendar date of the planned harvest.")
    status: ApplicationStatusCode = Field(default="SUBMITTED", description="SUBMITTED or WITHDRAWN.")
    exported_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null while an unexported staging draft.")


class HarvestDecision(BaseModel):
    decision_id: str = Field(default="", description="Authority decision business ID, e.g. HARV-DEC-2026-0088.")
    application_id: str = Field(default="", description="Farm application ID covered by the decision.")
    application_version: int = Field(default=1, ge=1, description="Exact farm application version authorized.")
    version: int = Field(default=1, ge=1, description="Positive decision version; highest imported version is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Null only for version 1; otherwise the immediately preceding decision version.")
    growing_area_id: str = Field(default="", description="Growing area named by the authority.")
    decision: DecisionCode = Field(default="APPROVED", description="APPROVED, CONDITIONAL, DENIED or WITHDRAWN.")
    valid_from: str = Field(default="", description="Inclusive America/New_York validity start date.")
    valid_through: str = Field(default="", description="Inclusive America/New_York validity end date.")
    status: DecisionStatusCode = Field(default="ACTIVE", description="ACTIVE or VOID.")
    imported_at: str = Field(default="", description="ISO 8601 UTC timestamp when the version was imported.")


class HarvestLotDelivery(BaseModel):
    delivery_id: str = Field(default="", description="Delivery business ID, e.g. DEL-2026-0210.")
    harvest_lot_id: str = Field(default="", description="Harvest lot delivered.")
    version: int = Field(default=1, ge=1, description="Positive version; highest exported version is current.")
    predecessor_version: Optional[int] = Field(default=None, description="Null only for version 1; otherwise the immediately preceding version.")
    authorization_id: str = Field(default="", description="Harvest decision ID cited as authority.")
    authorization_version: int = Field(default=1, ge=1, description="Exact harvest decision version cited as authority.")
    farm_lease_id: str = Field(default="VA-ES-0142", description="Lease the delivered lot came from.")
    quantity_bushels: float = Field(default=0.0, ge=0.0, description="Delivered quantity, decimal bushels, one decimal place.")
    harvest_date: str = Field(default="", description="America/New_York calendar date the lot was harvested.")
    tag_number: str = Field(default="", description="Pre-approved Virginia harvester tag number, preserved verbatim.")
    status: DeliveryStatusCode = Field(default="SHIPPED", description="SHIPPED or VOID.")
    exported_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null while an unexported staging draft.")


class HarvesterTag(BaseModel):
    tag_number: str = Field(default="", description="Opaque approved tag string, e.g. VA-ES-0142-2026-0011.")
    status: TagStatusCode = Field(default="AVAILABLE", description="AVAILABLE or ASSIGNED; never returns to AVAILABLE.")
    assigned_delivery_id: Optional[str] = Field(default=None, description="Null while AVAILABLE; delivery ID after assignment.")
    assigned_delivery_version: Optional[int] = Field(default=None, description="Null while AVAILABLE; delivery version that first assigned the tag.")


# --------------------------------------------------------------------------
# opening fixtures
# --------------------------------------------------------------------------
def _seed_leases() -> Dict[str, FarmLease]:
    return {
        FARM_LEASE_ID: FarmLease(
            lease_id=FARM_LEASE_ID,
            lease_name="Machipongo Oyster Farm lease",
            locality="Machipongo, Northampton County, Virginia",
            program_id=PROGRAM_ID,
        )
    }


def _seed_growing_areas() -> Dict[str, GrowingArea]:
    return {
        GROWING_AREA_ID: GrowingArea(
            growing_area_id=GROWING_AREA_ID,
            name="Seaside Growing Area 0142",
            county="Northampton County",
            state="VA",
        )
    }


def _seed_plots() -> Dict[str, Plot]:
    return {
        "PLOT-0142-A": Plot(
            plot_id="PLOT-0142-A",
            farm_lease_id=FARM_LEASE_ID,
            growing_area_id=GROWING_AREA_ID,
            plot_code="A",
            gear_type="BOTTOM",
        ),
        "PLOT-0142-B": Plot(
            plot_id="PLOT-0142-B",
            farm_lease_id=FARM_LEASE_ID,
            growing_area_id=GROWING_AREA_ID,
            plot_code="B",
            gear_type="CAGE",
        ),
    }


def _seed_harvest_lots() -> Dict[str, HarvestLot]:
    return {
        "HARV-LOT-2026-0011": HarvestLot(
            harvest_lot_id="HARV-LOT-2026-0011",
            farm_lease_id=FARM_LEASE_ID,
            growing_area_id=GROWING_AREA_ID,
            plot_id="PLOT-0142-A",
            species=SPECIES_VALUE,
            standing_quantity_bushels=18.5,
            planned_harvest_date="2026-04-22",
            received_seed_count=0,
        )
    }


def _seed_seed_orders() -> Dict[str, List[SeedOrder]]:
    return {
        "SEED-ORD-2026-0003": [
            SeedOrder(
                order_id="SEED-ORD-2026-0003",
                version=1,
                predecessor_version=None,
                farm_lease_id=FARM_LEASE_ID,
                species=SPECIES_VALUE,
                seed_count=250000,
                size_grade="SEED",
                requested_ship_date="2026-05-04",
                status="SUBMITTED",
                exported_at=INITIAL_TIME,
            )
        ]
    }


def _seed_harvest_applications() -> Dict[str, List[HarvestApplication]]:
    return {
        "HARV-APP-2026-0007": [
            HarvestApplication(
                application_id="HARV-APP-2026-0007",
                version=1,
                predecessor_version=None,
                farm_lease_id=FARM_LEASE_ID,
                growing_area_id=GROWING_AREA_ID,
                harvest_lot_id="HARV-LOT-2026-0011",
                species=SPECIES_VALUE,
                quantity_bushels=18.5,
                harvest_date="2026-04-22",
                status="SUBMITTED",
                exported_at=INITIAL_TIME,
            )
        ]
    }


def _seed_harvester_tags() -> Dict[str, HarvesterTag]:
    tags: Dict[str, HarvesterTag] = {}
    for suffix in ("0011", "0012", "0013", "0014"):
        number = "VA-ES-0142-2026-" + suffix
        tags[number] = HarvesterTag(
            tag_number=number,
            status="AVAILABLE",
            assigned_delivery_id=None,
            assigned_delivery_version=None,
        )
    return tags


# --------------------------------------------------------------------------
# main state model
# --------------------------------------------------------------------------
class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="ISO 8601 UTC instant the farm clock reads; every tool stamps records with it.")
    leases: Dict[str, FarmLease] = Field(default_factory=_seed_leases, description="Farm lease reference records keyed by lease ID.")
    growing_areas: Dict[str, GrowingArea] = Field(default_factory=_seed_growing_areas, description="Growing area reference records keyed by growing area ID.")
    plots: Dict[str, Plot] = Field(default_factory=_seed_plots, description="Farm plots keyed by plot ID.")
    harvest_lots: Dict[str, HarvestLot] = Field(default_factory=_seed_harvest_lots, description="Harvest lots keyed by harvest lot ID.")
    seed_orders: Dict[str, List[SeedOrder]] = Field(default_factory=_seed_seed_orders, description="Seed order versions keyed by order ID, ordered by version.")
    seed_shipments: Dict[str, List[SeedShipment]] = Field(default_factory=dict, description="Imported seed shipment versions keyed by shipment ID, ordered by version.")
    harvest_applications: Dict[str, List[HarvestApplication]] = Field(default_factory=_seed_harvest_applications, description="Harvest application versions keyed by application ID, ordered by version.")
    harvest_decisions: Dict[str, List[HarvestDecision]] = Field(default_factory=dict, description="Imported harvest decision versions keyed by decision ID, ordered by version.")
    harvest_lot_deliveries: Dict[str, List[HarvestLotDelivery]] = Field(default_factory=dict, description="Harvest lot delivery versions keyed by delivery ID, ordered by version.")
    harvester_tags: Dict[str, HarvesterTag] = Field(default_factory=_seed_harvester_tags, description="Pre-approved harvester tag stock keyed by tag number.")
    harvest_lot_seq: int = Field(default=11, ge=0, description="Last issued numeric suffix for generated harvest lot IDs.")
    seed_order_seq: int = Field(default=3, ge=0, description="Last issued numeric suffix for generated seed order IDs.")
    application_seq: int = Field(default=7, ge=0, description="Last issued numeric suffix for generated harvest application IDs.")
    delivery_seq: int = Field(default=210, ge=0, description="Last issued numeric suffix for generated delivery IDs.")


# --------------------------------------------------------------------------
# authoring policy
# --------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/leases",
        "/leases/*",
        "/growing_areas",
        "/growing_areas/*",
        "/plots",
        "/plots/*",
        "/harvest_lots",
        "/harvest_lots/*",
        "/seed_orders",
        "/seed_orders/*",
        "/harvest_applications",
        "/harvest_applications/*",
        "/harvester_tags",
        "/harvester_tags/*",
        "/harvest_lot_seq",
        "/seed_order_seq",
        "/application_seq",
        "/delivery_seq",
    ],
    "advance": [
        "/seed_shipments",
        "/seed_shipments/*",
        "/harvest_decisions",
        "/harvest_decisions/*",
    ],
    "protected": [
        "/plots/*/plot_id",
        "/harvest_lots/*/harvest_lot_id",
        "/harvester_tags/*/tag_number",
    ],
    "collections": {
        "/plots": {"key": "plot_id"},
        "/harvest_lots": {
            "key": "harvest_lot_id",
            "counter": "/harvest_lot_seq",
            "counter_prefix": "HARV-LOT-2026-",
        },
        "/harvester_tags": {"key": "tag_number"},
    },
}


def _chain_check(rows_by_id: dict, name: str, draftable: bool) -> None:
    for bid in sorted(rows_by_id):
        versions = rows_by_id[bid] or []
        if not versions:
            raise ValueError(
                name + " " + str(bid) + ": at least version 1 must exist; the version list is empty"
            )
        seen: Dict[int, dict] = {}
        for row in versions:
            version = row.get("version")
            if isinstance(version, bool) or not isinstance(version, int) or version < 1:
                raise ValueError(
                    name + " " + str(bid) + " field version: must be a positive integer; got "
                    + repr(version)
                )
            if version in seen:
                raise ValueError(
                    name + " " + str(bid) + " field version: version " + str(version)
                    + " appears twice; keep exactly one row per version"
                )
            seen[version] = row
        expected = list(range(1, max(seen) + 1))
        if sorted(seen) != expected:
            raise ValueError(
                name + " " + str(bid) + " field version: versions must run contiguously from 1; got "
                + repr(sorted(seen)) + ", expected " + repr(expected)
            )
        for version in expected:
            want = None if version == 1 else version - 1
            got = seen[version].get("predecessor_version")
            if got != want:
                raise ValueError(
                    name + " " + str(bid) + " version " + str(version)
                    + " field predecessor_version: must be " + repr(want) + "; got " + repr(got)
                )
        if draftable and len(expected) > 1:
            highest = max(seen)
            for version in expected[:-1]:
                if seen[version].get("exported_at") is None:
                    raise ValueError(
                        name + " " + str(bid) + " version " + str(version)
                        + " field exported_at: only the highest version (" + str(highest)
                        + ") may be an unexported staging draft; this version must carry an export timestamp"
                    )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check cross-record farm invariants for authored Seed/Advance state."""
    leases = after.get("leases") or {}
    areas = after.get("growing_areas") or {}
    plots = after.get("plots") or {}
    lots = after.get("harvest_lots") or {}
    orders = after.get("seed_orders") or {}
    shipments = after.get("seed_shipments") or {}
    applications = after.get("harvest_applications") or {}
    decisions = after.get("harvest_decisions") or {}
    deliveries = after.get("harvest_lot_deliveries") or {}
    tags = after.get("harvester_tags") or {}

    lease_ids = sorted(leases)
    area_ids = sorted(areas)

    plot_codes: Dict[str, List[str]] = {}
    for plot_id in sorted(plots):
        plot = plots[plot_id] or {}
        if plot.get("farm_lease_id") not in leases:
            raise ValueError(
                "plot " + str(plot_id) + " field farm_lease_id: " + repr(plot.get("farm_lease_id"))
                + " is not a known lease; use one of " + repr(lease_ids)
            )
        if plot.get("growing_area_id") not in areas:
            raise ValueError(
                "plot " + str(plot_id) + " field growing_area_id: " + repr(plot.get("growing_area_id"))
                + " is not a known growing area; use one of " + repr(area_ids)
            )
        code = plot.get("plot_code")
        key = str(plot.get("farm_lease_id"))
        seen_codes = plot_codes.setdefault(key, [])
        if code in seen_codes:
            raise ValueError(
                "plot " + str(plot_id) + " field plot_code: " + repr(code)
                + " already exists on lease " + key + "; use a distinct plot_code"
            )
        seen_codes.append(code)

    for lot_id in sorted(lots):
        lot = lots[lot_id] or {}
        if lot.get("plot_id") not in plots:
            raise ValueError(
                "harvest lot " + str(lot_id) + " field plot_id: " + repr(lot.get("plot_id"))
                + " is not a known plot; use one of " + repr(sorted(plots))
            )
        if lot.get("farm_lease_id") not in leases:
            raise ValueError(
                "harvest lot " + str(lot_id) + " field farm_lease_id: " + repr(lot.get("farm_lease_id"))
                + " is not a known lease; use one of " + repr(lease_ids)
            )
        if lot.get("growing_area_id") not in areas:
            raise ValueError(
                "harvest lot " + str(lot_id) + " field growing_area_id: " + repr(lot.get("growing_area_id"))
                + " is not a known growing area; use one of " + repr(area_ids)
            )

    _chain_check(orders, "seed order", True)
    _chain_check(applications, "harvest application", True)
    _chain_check(deliveries, "harvest-lot delivery", True)
    _chain_check(shipments, "seed shipment", False)
    _chain_check(decisions, "harvest decision", False)

    for order_id in sorted(orders):
        for row in orders[order_id] or []:
            if row.get("farm_lease_id") not in leases:
                raise ValueError(
                    "seed order " + str(order_id) + " version " + str(row.get("version"))
                    + " field farm_lease_id: " + repr(row.get("farm_lease_id"))
                    + " is not a known lease; use one of " + repr(lease_ids)
                )

    receipt_totals: Dict[str, int] = {}
    for shipment_id in sorted(shipments):
        holders = []
        for row in shipments[shipment_id] or []:
            if row.get("order_id") not in orders:
                raise ValueError(
                    "seed shipment " + str(shipment_id) + " version " + str(row.get("version"))
                    + " field order_id: " + repr(row.get("order_id"))
                    + " is not a seed order the farm holds; use one of " + repr(sorted(orders))
                )
            receipt = row.get("receipt")
            if receipt:
                holders.append(row)
        if len(holders) > 1:
            raise ValueError(
                "seed shipment " + str(shipment_id) + " field receipt: only one version may carry the "
                "farm receipt; found receipt on versions "
                + repr([r.get("version") for r in holders])
            )
        if holders:
            receipt = holders[0]["receipt"]
            lot_id = receipt.get("harvest_lot_id")
            if lot_id not in lots:
                raise ValueError(
                    "seed shipment " + str(shipment_id) + " receipt field harvest_lot_id: "
                    + repr(lot_id) + " is not a known harvest lot; use one of " + repr(sorted(lots))
                )
            count = receipt.get("received_seed_count")
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError(
                    "seed shipment " + str(shipment_id)
                    + " receipt field received_seed_count: must be a non-negative integer; got "
                    + repr(count)
                )
            receipt_totals[lot_id] = receipt_totals.get(lot_id, 0) + count

    for application_id in sorted(applications):
        for row in applications[application_id] or []:
            if row.get("harvest_lot_id") not in lots:
                raise ValueError(
                    "harvest application " + str(application_id) + " version " + str(row.get("version"))
                    + " field harvest_lot_id: " + repr(row.get("harvest_lot_id"))
                    + " is not a known harvest lot; use one of " + repr(sorted(lots))
                )
            if row.get("farm_lease_id") not in leases:
                raise ValueError(
                    "harvest application " + str(application_id) + " version " + str(row.get("version"))
                    + " field farm_lease_id: " + repr(row.get("farm_lease_id"))
                    + " is not a known lease; use one of " + repr(lease_ids)
                )
            if row.get("growing_area_id") not in areas:
                raise ValueError(
                    "harvest application " + str(application_id) + " version " + str(row.get("version"))
                    + " field growing_area_id: " + repr(row.get("growing_area_id"))
                    + " is not a known growing area; use one of " + repr(area_ids)
                )

    for decision_id in sorted(decisions):
        for row in decisions[decision_id] or []:
            app_versions = applications.get(row.get("application_id"))
            if not app_versions:
                raise ValueError(
                    "harvest decision " + str(decision_id) + " version " + str(row.get("version"))
                    + " field application_id: " + repr(row.get("application_id"))
                    + " is not a harvest application the farm holds; use one of "
                    + repr(sorted(applications))
                )
            known = [r.get("version") for r in app_versions]
            if row.get("application_version") not in known:
                raise ValueError(
                    "harvest decision " + str(decision_id) + " version " + str(row.get("version"))
                    + " field application_version: " + repr(row.get("application_version"))
                    + " is not a version of application " + str(row.get("application_id"))
                    + "; use one of " + repr(known)
                )

    for delivery_id in sorted(deliveries):
        for row in deliveries[delivery_id] or []:
            if row.get("harvest_lot_id") not in lots:
                raise ValueError(
                    "harvest-lot delivery " + str(delivery_id) + " version " + str(row.get("version"))
                    + " field harvest_lot_id: " + repr(row.get("harvest_lot_id"))
                    + " is not a known harvest lot; use one of " + repr(sorted(lots))
                )
            decision_versions = decisions.get(row.get("authorization_id"))
            if not decision_versions:
                raise ValueError(
                    "harvest-lot delivery " + str(delivery_id) + " version " + str(row.get("version"))
                    + " field authorization_id: " + repr(row.get("authorization_id"))
                    + " is not an imported harvest decision; use one of " + repr(sorted(decisions))
                )
            known = [r.get("version") for r in decision_versions]
            if row.get("authorization_version") not in known:
                raise ValueError(
                    "harvest-lot delivery " + str(delivery_id) + " version " + str(row.get("version"))
                    + " field authorization_version: " + repr(row.get("authorization_version"))
                    + " is not a version of decision " + str(row.get("authorization_id"))
                    + "; use one of " + repr(known)
                )

    for tag_number in sorted(tags):
        tag = tags[tag_number] or {}
        if tag.get("status") == "ASSIGNED":
            delivery_id = tag.get("assigned_delivery_id")
            if delivery_id not in deliveries:
                raise ValueError(
                    "harvester tag " + str(tag_number) + " field assigned_delivery_id: "
                    + repr(delivery_id) + " is not a delivery the farm holds; use one of "
                    + repr(sorted(deliveries)) + " or set the tag back to AVAILABLE"
                )

    for lot_id in sorted(lots):
        want = receipt_totals.get(lot_id, 0)
        got = (lots[lot_id] or {}).get("received_seed_count")
        if got != want:
            raise ValueError(
                "harvest lot " + str(lot_id) + " field received_seed_count: " + repr(got)
                + " does not equal the " + str(want) + " seed counted into it by shipment receipts; "
                "set it to " + str(want) + " or correct the receipts"
            )


# --------------------------------------------------------------------------
# serializers (public response contracts)
# --------------------------------------------------------------------------
def _seed_order_wire(rec: SeedOrder) -> dict:
    return {
        "order_id": rec.order_id,
        "version": rec.version,
        "predecessor_version": rec.predecessor_version,
        "farm_lease_id": rec.farm_lease_id,
        "species": rec.species,
        "seed_count": rec.seed_count,
        "size_grade": rec.size_grade,
        "requested_ship_date": rec.requested_ship_date,
        "status": rec.status,
    }


def _seed_shipment_wire(rec: SeedShipment) -> dict:
    return {
        "shipment_id": rec.shipment_id,
        "order_id": rec.order_id,
        "version": rec.version,
        "predecessor_version": rec.predecessor_version,
        "hatchery_lot_id": rec.hatchery_lot_id,
        "species": rec.species,
        "seed_count": rec.seed_count,
        "size_grade": rec.size_grade,
        "ship_date": rec.ship_date,
        "disease_certificate_id": rec.disease_certificate_id,
        "status": rec.status,
    }


def _harvest_application_wire(rec: HarvestApplication) -> dict:
    return {
        "application_id": rec.application_id,
        "version": rec.version,
        "predecessor_version": rec.predecessor_version,
        "farm_lease_id": rec.farm_lease_id,
        "growing_area_id": rec.growing_area_id,
        "harvest_lot_id": rec.harvest_lot_id,
        "species": rec.species,
        "quantity_bushels": rec.quantity_bushels,
        "harvest_date": rec.harvest_date,
        "status": rec.status,
    }


def _harvest_decision_wire(rec: HarvestDecision) -> dict:
    return {
        "decision_id": rec.decision_id,
        "application_id": rec.application_id,
        "application_version": rec.application_version,
        "version": rec.version,
        "predecessor_version": rec.predecessor_version,
        "growing_area_id": rec.growing_area_id,
        "decision": rec.decision,
        "valid_from": rec.valid_from,
        "valid_through": rec.valid_through,
        "status": rec.status,
    }


def _delivery_wire(rec: HarvestLotDelivery) -> dict:
    return {
        "delivery_id": rec.delivery_id,
        "harvest_lot_id": rec.harvest_lot_id,
        "version": rec.version,
        "predecessor_version": rec.predecessor_version,
        "authorization_id": rec.authorization_id,
        "authorization_version": rec.authorization_version,
        "farm_lease_id": rec.farm_lease_id,
        "quantity_bushels": rec.quantity_bushels,
        "harvest_date": rec.harvest_date,
        "tag_number": rec.tag_number,
        "status": rec.status,
    }


def _receipt_dict(rec: Optional[SeedReceipt]) -> Optional[dict]:
    if rec is None:
        return None
    return {
        "received_at": rec.received_at,
        "harvest_lot_id": rec.harvest_lot_id,
        "received_seed_count": rec.received_seed_count,
        "condition": rec.condition,
    }


# --------------------------------------------------------------------------
# helpers over versioned row dicts
# --------------------------------------------------------------------------
def _rows_by_version(rows: Optional[List[dict]]) -> List[dict]:
    return list(rows or [])


def _highest(rows: List[dict]) -> Optional[dict]:
    best = None
    for row in rows:
        if best is None or row.get("version", 0) > best.get("version", 0):
            best = row
    return best


def _current_exported(rows: List[dict]) -> Optional[dict]:
    exported = [row for row in rows if row.get("exported_at") is not None]
    return _highest(exported)


def _draft(rows: List[dict]) -> Optional[dict]:
    for row in rows:
        if row.get("exported_at") is None:
            return row
    return None


def _find_row(rows, version: int):
    """Find a version among state rows (plain dicts) or stored models."""
    for row in rows:
        if isinstance(row, dict):
            current = row.get("version")
        else:
            current = getattr(row, "version", None)
        if current == version:
            return row
    return None


def _next_id(state: dict, counter_key: str, prefix: str, width: int, taken: dict) -> str:
    seq = int(state.get(counter_key) or 0)
    while True:
        seq += 1
        candidate = prefix + str(seq).zfill(width)
        if candidate not in taken:
            state[counter_key] = seq
            return candidate


def _next_plot_id(state: dict) -> str:
    taken = state.get("plots") or {}
    n = 0
    while True:
        n += 1
        label = ""
        k = n
        while k > 0:
            k, rem = divmod(k - 1, 26)
            label = chr(65 + rem) + label
        candidate = "PLOT-0142-" + label
        if candidate not in taken:
            return candidate


# --------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------
class MachipongoOysterFarm:
    """Oyster farm manager console on VMRC lease VA-ES-0142."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- internals ----------------
    def _snapshot(self) -> dict:
        return copy.deepcopy(self.config.model_dump())

    def _install(self, state: dict) -> None:
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            raise ToolRefusal(
                "STATE_VALIDATION_FAILED",
                "the resulting farm state is invalid: " + str(exc),
                "state",
            )

    def _require_text(self, value, field: str, code: str = "INVALID_VALUE") -> str:
        if not isinstance(value, str) or not value.strip():
            raise ToolRefusal(code, field + " must be a non-empty string; got " + repr(value), field)
        return value

    def _require_lease(self, state: dict, lease_id, field: str = "farm_lease_id") -> str:
        self._require_text(lease_id, field)
        if lease_id not in (state.get("leases") or {}):
            raise ToolRefusal(
                "UNKNOWN_LEASE",
                field + " must be a known lease ID; known leases: "
                + repr(sorted(state.get("leases") or {})),
                field,
            )
        return lease_id

    def _require_area(self, state: dict, area_id, field: str = "growing_area_id") -> str:
        self._require_text(area_id, field)
        if area_id not in (state.get("growing_areas") or {}):
            raise ToolRefusal(
                "UNKNOWN_GROWING_AREA",
                field + " must be a known growing area ID; known growing areas: "
                + repr(sorted(state.get("growing_areas") or {})),
                field,
            )
        return area_id

    def _require_seed_count(self, value, field: str = "seed_count") -> int:
        return _positive_int(value, field, "INVALID_SEED_COUNT")

    def _require_species(self, value, field: str = "species") -> str:
        if value != SPECIES_VALUE:
            raise ToolRefusal(
                "INVALID_SPECIES",
                field + " must be " + SPECIES_VALUE + "; got " + repr(value),
                field,
            )
        return SPECIES_VALUE

    def _require_size_grade(self, value, field: str = "size_grade") -> str:
        if value not in ("SEED", "SMALL", "MARKET"):
            raise ToolRefusal(
                "INVALID_SIZE_GRADE",
                field + " must be one of SEED, SMALL, MARKET; got " + repr(value),
                field,
            )
        return value

    # ---------------- release gate ----------------
    def _gate(
        self,
        state: dict,
        harvest_lot_id: str,
        authorization_id: str,
        authorization_version: int,
        harvest_date: str,
        harvest_day: date,
        quantity: Decimal,
        exclude_delivery_id: Optional[str],
    ) -> dict:
        lots = state.get("harvest_lots") or {}
        deliveries = state.get("harvest_lot_deliveries") or {}
        applications = state.get("harvest_applications") or {}
        decisions = state.get("harvest_decisions") or {}

        lot = lots.get(harvest_lot_id)

        current_deliveries = []
        for delivery_id in sorted(deliveries):
            current = _current_exported(_rows_by_version(deliveries.get(delivery_id)))
            if current is None or current.get("status") == "VOID":
                continue
            if exclude_delivery_id is not None and delivery_id == exclude_delivery_id:
                continue
            current_deliveries.append(current)

        delivered_against = Decimal("0")
        delivered_from_lot = Decimal("0")
        for row in current_deliveries:
            value = _dec(row.get("quantity_bushels") or 0)
            if (row.get("authorization_id") == authorization_id
                    and row.get("authorization_version") == authorization_version):
                delivered_against += value
            if row.get("harvest_lot_id") == harvest_lot_id:
                delivered_from_lot += value

        decision_rows = _rows_by_version(decisions.get(authorization_id))
        decision = _find_row(decision_rows, authorization_version)

        application_rows: List[dict] = []
        current_application = None
        if decision is not None:
            application_rows = _rows_by_version(applications.get(decision.get("application_id")))
            current_application = _current_exported(application_rows)

        authorized = Decimal("0")
        if current_application is not None:
            authorized = _dec(current_application.get("quantity_bushels") or 0)

        standing = Decimal("0")
        if lot is not None:
            standing = _dec(lot.get("standing_quantity_bushels") or 0)

        reason = ""
        if lot is None:
            reason = "UNKNOWN_HARVEST_LOT"
        elif not decision_rows:
            reason = "UNKNOWN_AUTHORIZATION"
        elif decision is None:
            reason = "UNKNOWN_AUTHORIZATION_VERSION"
        elif decision_version_is_superseded(decision_rows, decision):
            reason = "AUTHORIZATION_VERSION_SUPERSEDED"
        elif decision.get("status") != "ACTIVE":
            reason = "AUTHORIZATION_NOT_ACTIVE"
        elif decision.get("decision") not in ("APPROVED", "CONDITIONAL"):
            reason = "DECISION_NOT_APPROVING"
        elif current_application is None:
            reason = "APPLICATION_NOT_EXPORTED"
        elif decision.get("application_version") != current_application.get("version"):
            reason = "APPLICATION_VERSION_SUPERSEDED"
        elif current_application.get("status") != "SUBMITTED":
            reason = "APPLICATION_WITHDRAWN"
        elif current_application.get("harvest_lot_id") != harvest_lot_id:
            reason = "APPLICATION_LOT_MISMATCH"
        elif (decision.get("growing_area_id") != lot.get("growing_area_id")
              or current_application.get("growing_area_id") != lot.get("growing_area_id")):
            reason = "GROWING_AREA_MISMATCH"
        elif not _in_season(harvest_day):
            reason = "HARVEST_DATE_OUTSIDE_SEASON"
        elif not (str(decision.get("valid_from")) <= harvest_date <= str(decision.get("valid_through"))):
            reason = "HARVEST_DATE_OUTSIDE_AUTHORIZATION"
        elif quantity + delivered_against > authorized:
            reason = "EXCEEDS_AUTHORIZED_QUANTITY"
        elif quantity + delivered_from_lot > standing:
            reason = "EXCEEDS_LOT_STANDING_QUANTITY"

        return {
            "eligible": reason == "",
            "blocking_reason": reason,
            "authorized": authorized,
            "delivered_against": delivered_against,
            "delivered_from_lot": delivered_from_lot,
            "standing": standing,
        }

    def _gate_response(self, state: dict, gate: dict, delivery_id: Optional[str]) -> dict:
        authorized = gate["authorized"]
        delivered_against = gate["delivered_against"]
        delivered_from_lot = gate["delivered_from_lot"]
        standing = gate["standing"]
        remaining_authorization = authorized - delivered_against
        if remaining_authorization < 0:
            remaining_authorization = Decimal("0")
        remaining_lot = standing - delivered_from_lot
        if remaining_lot < 0:
            remaining_lot = Decimal("0")

        available: List[str] = []
        for tag_number in sorted(state.get("harvester_tags") or {}):
            tag = state["harvester_tags"][tag_number]
            if tag.get("status") == "AVAILABLE":
                available.append(tag_number)
        if delivery_id:
            for tag_number in sorted(state.get("harvester_tags") or {}):
                tag = state["harvester_tags"][tag_number]
                if tag.get("status") == "ASSIGNED" and tag.get("assigned_delivery_id") == delivery_id:
                    if tag_number not in available:
                        available.append(tag_number)
        available.sort()

        return {
            "eligible": gate["eligible"],
            "blocking_reason": gate["blocking_reason"],
            "authorized_quantity_bushels": float(authorized),
            "delivered_against_authorization_bushels": float(delivered_against),
            "remaining_authorization_bushels": float(remaining_authorization),
            "delivered_from_lot_bushels": float(delivered_from_lot),
            "remaining_lot_bushels": float(remaining_lot),
            "available_tag_numbers": available,
        }

    # ---------------- plots ----------------
    @tool
    def create_plot(
        self,
        farm_lease_id: str,
        growing_area_id: str,
        plot_code: str,
        gear_type: Literal["BOTTOM", "CAGE", "TRAY"],
    ) -> dict:
        """Create a farm plot on lease VA-ES-0142 for grouping seed postings and harvest lots.

        Args:
            farm_lease_id: Lease ID the plot sits on; must be VA-ES-0142.
            growing_area_id: Growing area ID of the plot; must be GA-ES-0142.
            plot_code: Operator-facing code, unique among the plots on that lease, e.g. "C".
            gear_type: BOTTOM, CAGE or TRAY.

        Returns:
            The created plot with plot_id (generated as the next free PLOT-0142-<letter>),
            farm_lease_id, growing_area_id, plot_code and gear_type; use plot_id with
            create_harvest_lot.
        """
        try:
            state = self._snapshot()
            self._require_lease(state, farm_lease_id)
            self._require_area(state, growing_area_id)
            self._require_text(plot_code, "plot_code", "INVALID_PLOT_CODE")
            if gear_type not in ("BOTTOM", "CAGE", "TRAY"):
                raise ToolRefusal(
                    "INVALID_GEAR_TYPE",
                    "gear_type must be one of BOTTOM, CAGE, TRAY; got " + repr(gear_type),
                    "gear_type",
                )
            for existing in (state.get("plots") or {}).values():
                if existing.get("farm_lease_id") == farm_lease_id and existing.get("plot_code") == plot_code:
                    raise ToolRefusal(
                        "DUPLICATE_PLOT_CODE",
                        "plot_code already exists on this lease",
                        "plot_code",
                    )
            plot_id = _next_plot_id(state)
            state["plots"][plot_id] = {
                "plot_id": plot_id,
                "farm_lease_id": farm_lease_id,
                "growing_area_id": growing_area_id,
                "plot_code": plot_code,
                "gear_type": gear_type,
            }
            self._install(state)
            rec = self.config.plots[plot_id]
            return {
                "plot_id": rec.plot_id,
                "farm_lease_id": rec.farm_lease_id,
                "growing_area_id": rec.growing_area_id,
                "plot_code": rec.plot_code,
                "gear_type": rec.gear_type,
            }
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_plots(self, plot_id: Optional[str] = None, gear_type: Optional[str] = None) -> dict:
        """List the farm plots on lease VA-ES-0142 so a plot_id can be chosen for a new harvest lot.

        Args:
            plot_id: Optional exact plot ID filter, e.g. "PLOT-0142-A".
            gear_type: Optional gear filter: BOTTOM, CAGE or TRAY.

        Returns:
            {"plots": [...]} sorted by plot_id, each row carrying plot_id, farm_lease_id,
            growing_area_id, plot_code and gear_type.
        """
        rows = []
        for pid in sorted(self.config.plots):
            rec = self.config.plots[pid]
            if plot_id is not None and rec.plot_id != plot_id:
                continue
            if gear_type is not None and rec.gear_type != gear_type:
                continue
            rows.append({
                "plot_id": rec.plot_id,
                "farm_lease_id": rec.farm_lease_id,
                "growing_area_id": rec.growing_area_id,
                "plot_code": rec.plot_code,
                "gear_type": rec.gear_type,
            })
        return {"plots": rows}

    # ---------------- harvest lots ----------------
    @tool
    def create_harvest_lot(
        self,
        plot_id: str,
        standing_quantity_bushels: float,
        planned_harvest_date: str,
        harvest_lot_id: Optional[str] = None,
    ) -> dict:
        """Create a harvest lot on an existing plot to receive seed postings and later harvest deliveries.

        Args:
            plot_id: Existing plot ID from list_plots; lease, growing area and species are copied from it.
            standing_quantity_bushels: Estimated standing stock in decimal bushels, greater than 0, at most one decimal place.
            planned_harvest_date: America/New_York calendar date (YYYY-MM-DD) within 2026-03-01 to 2026-11-30.
            harvest_lot_id: Optional business ID, e.g. "HARV-LOT-2026-0012"; generated when omitted and must be unused.

        Returns:
            The created lot with harvest_lot_id, farm_lease_id, growing_area_id, plot_id, species,
            standing_quantity_bushels, planned_harvest_date and received_seed_count (starts at 0).
        """
        try:
            state = self._snapshot()
            self._require_text(plot_id, "plot_id", "UNKNOWN_PLOT")
            plot = (state.get("plots") or {}).get(plot_id)
            if plot is None:
                raise ToolRefusal(
                    "UNKNOWN_PLOT",
                    "plot_id is not a plot on this farm; known plots: " + repr(sorted(state.get("plots") or {})),
                    "plot_id",
                )
            quantity = _bushels(standing_quantity_bushels, "standing_quantity_bushels")
            planned = _parse_calendar_date(planned_harvest_date, "planned_harvest_date")
            if not _in_season(planned):
                raise ToolRefusal(
                    "OUT_OF_SEASON",
                    "planned_harvest_date must fall within 2026-03-01 to 2026-11-30 America/New_York; got "
                    + planned_harvest_date,
                    "planned_harvest_date",
                )
            lots = state["harvest_lots"]
            if harvest_lot_id is None or (isinstance(harvest_lot_id, str) and not harvest_lot_id.strip()):
                lot_id = _next_id(state, "harvest_lot_seq", "HARV-LOT-2026-", 4, lots)
            else:
                self._require_text(harvest_lot_id, "harvest_lot_id", "INVALID_HARVEST_LOT_ID")
                if harvest_lot_id in lots:
                    raise ToolRefusal(
                        "DUPLICATE_HARVEST_LOT",
                        "harvest_lot_id already exists; use a new ID or omit it to generate one",
                        "harvest_lot_id",
                    )
                lot_id = harvest_lot_id
            lots[lot_id] = {
                "harvest_lot_id": lot_id,
                "farm_lease_id": plot.get("farm_lease_id"),
                "growing_area_id": plot.get("growing_area_id"),
                "plot_id": plot_id,
                "species": SPECIES_VALUE,
                "standing_quantity_bushels": float(quantity),
                "planned_harvest_date": planned_harvest_date,
                "received_seed_count": 0,
            }
            self._install(state)
            rec = self.config.harvest_lots[lot_id]
            return {
                "harvest_lot_id": rec.harvest_lot_id,
                "farm_lease_id": rec.farm_lease_id,
                "growing_area_id": rec.growing_area_id,
                "plot_id": rec.plot_id,
                "species": rec.species,
                "standing_quantity_bushels": rec.standing_quantity_bushels,
                "planned_harvest_date": rec.planned_harvest_date,
                "received_seed_count": rec.received_seed_count,
            }
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_harvest_lots(
        self,
        harvest_lot_id: Optional[str] = None,
        plot_id: Optional[str] = None,
        growing_area_id: Optional[str] = None,
    ) -> dict:
        """Read harvest lots with plot, standing quantity, planned date and seed received.

        Args:
            harvest_lot_id: Optional exact lot ID filter.
            plot_id: Optional plot ID filter.
            growing_area_id: Optional growing area ID filter.

        Returns:
            {"lots": [...]} sorted by harvest_lot_id, each row carrying harvest_lot_id, farm_lease_id,
            growing_area_id, plot_id, species, standing_quantity_bushels, planned_harvest_date and
            received_seed_count.
        """
        rows = []
        for lot_key in sorted(self.config.harvest_lots):
            rec = self.config.harvest_lots[lot_key]
            if harvest_lot_id is not None and rec.harvest_lot_id != harvest_lot_id:
                continue
            if plot_id is not None and rec.plot_id != plot_id:
                continue
            if growing_area_id is not None and rec.growing_area_id != growing_area_id:
                continue
            rows.append({
                "harvest_lot_id": rec.harvest_lot_id,
                "farm_lease_id": rec.farm_lease_id,
                "growing_area_id": rec.growing_area_id,
                "plot_id": rec.plot_id,
                "species": rec.species,
                "standing_quantity_bushels": rec.standing_quantity_bushels,
                "planned_harvest_date": rec.planned_harvest_date,
                "received_seed_count": rec.received_seed_count,
            })
        return {"lots": rows}

    # ---------------- seed orders ----------------
    @tool
    def create_seed_order(
        self,
        order_id: Optional[str] = None,
        farm_lease_id: Optional[str] = None,
        species: Optional[Literal["CRASSOSTREA_VIRGINICA"]] = None,
        seed_count: Optional[int] = None,
        size_grade: Optional[Literal["SEED", "SMALL", "MARKET"]] = None,
        requested_ship_date: Optional[str] = None,
        status: Literal["SUBMITTED", "CANCELLED"] = "SUBMITTED",
    ) -> dict:
        """Save an unexported staging draft seed order version for later export to SeasideHatchery.

        Omit order_id to start a new order (version 1). Supply an existing order_id to correct the
        unstaged values or to cancel it; a CANCELLED draft may only restate the current exported
        fields. Nothing is sent and no external state changes until export_seed_order is called.

        Args:
            order_id: Existing order ID to revise; omit to create a new order with a generated ID.
            farm_lease_id: Lease placing the order, must be VA-ES-0142; required for a new order, copied when omitted.
            species: Must be CRASSOSTREA_VIRGINICA; required for a new order, copied when omitted.
            seed_count: Positive integer seed count; required for a new order, copied when omitted.
            size_grade: SEED, SMALL or MARKET; required for a new order, copied when omitted.
            requested_ship_date: America/New_York date (YYYY-MM-DD) within 2026-03-01 to 2026-11-30 for SUBMITTED.
            status: SUBMITTED (default) or CANCELLED, which is only allowed for an already exported order.

        Returns:
            The staging draft with order_id, version, predecessor_version, farm_lease_id, species,
            seed_count, size_grade, requested_ship_date, status and exported_at (null until exported).
        """
        try:
            state = self._snapshot()
            orders = state["seed_orders"]
            if status not in ("SUBMITTED", "CANCELLED"):
                raise ToolRefusal(
                    "INVALID_STATUS",
                    "status must be SUBMITTED or CANCELLED; got " + repr(status),
                    "status",
                )
            new_order = order_id is None or (isinstance(order_id, str) and not order_id.strip())

            if new_order:
                if status == "CANCELLED":
                    raise ToolRefusal(
                        "CANCELLED_REQUIRES_EXISTING",
                        "a new seed order must start as SUBMITTED; CANCELLED is a later version of an exported order",
                        "status",
                    )
                if farm_lease_id is None or seed_count is None or size_grade is None \
                        or requested_ship_date is None or species is None:
                    missing = []
                    if farm_lease_id is None:
                        missing.append("farm_lease_id")
                    if species is None:
                        missing.append("species")
                    if seed_count is None:
                        missing.append("seed_count")
                    if size_grade is None:
                        missing.append("size_grade")
                    if requested_ship_date is None:
                        missing.append("requested_ship_date")
                    raise ToolRefusal(
                        "MISSING_FIELD",
                        "a new seed order requires " + ", ".join(missing),
                        missing[0],
                    )
                lease = self._require_lease(state, farm_lease_id)
                spec = self._require_species(species)
                count = self._require_seed_count(seed_count)
                grade = self._require_size_grade(size_grade)
                ship = _parse_calendar_date(requested_ship_date, "requested_ship_date")
                if not _in_season(ship):
                    raise ToolRefusal(
                        "OUT_OF_SEASON",
                        "requested_ship_date must fall within 2026-03-01 to 2026-11-30 America/New_York; got "
                        + requested_ship_date,
                        "requested_ship_date",
                    )
                oid = _next_id(state, "seed_order_seq", "SEED-ORD-2026-", 4, orders)
                orders[oid] = [{
                    "order_id": oid,
                    "version": 1,
                    "predecessor_version": None,
                    "farm_lease_id": lease,
                    "species": spec,
                    "seed_count": count,
                    "size_grade": grade,
                    "requested_ship_date": requested_ship_date,
                    "status": "SUBMITTED",
                    "exported_at": None,
                }]
                self._install(state)
                return _seed_order_wire(self.config.seed_orders[oid][0]) | {"exported_at": None}

            self._require_text(order_id, "order_id", "UNKNOWN_ORDER")
            rows = _rows_by_version(orders.get(order_id))
            if not rows:
                raise ToolRefusal(
                    "UNKNOWN_ORDER",
                    "order_id is not a seed order the farm holds; known orders: " + repr(sorted(orders)),
                    "order_id",
                )
            current = _current_exported(rows)
            draft = _draft(rows)
            if current is not None and current.get("status") == "CANCELLED":
                raise ToolRefusal(
                    "TERMINAL_STATUS",
                    "The current order version is CANCELLED and cannot be revised",
                    "order_id",
                )
            source = draft if draft is not None else current
            if source is None:
                raise ToolRefusal(
                    "UNKNOWN_ORDER",
                    "order_id has no stored version to revise",
                    "order_id",
                )

            if status == "CANCELLED":
                if current is None:
                    raise ToolRefusal(
                        "CANCELLED_REQUIRES_EXISTING",
                        "CANCELLED requires an already exported current version of this order",
                        "status",
                    )
                source = current
                supplied = {
                    "farm_lease_id": farm_lease_id,
                    "species": species,
                    "seed_count": seed_count,
                    "size_grade": size_grade,
                    "requested_ship_date": requested_ship_date,
                }
                mismatched = []
                for field_name in sorted(supplied):
                    value = supplied[field_name]
                    if value is not None and value != source.get(field_name):
                        mismatched.append(field_name)
                if mismatched:
                    raise ToolRefusal(
                        "CANCEL_FIELDS_IMMUTABLE",
                        "a CANCELLED version must restate the current exported values of "
                        + ", ".join(mismatched) + "; omit them or repeat "
                        + repr([source.get(name) for name in mismatched]),
                        mismatched[0],
                    )

            lease_value = farm_lease_id if farm_lease_id is not None else source.get("farm_lease_id")
            species_value = species if species is not None else source.get("species")
            count_value = seed_count if seed_count is not None else source.get("seed_count")
            grade_value = size_grade if size_grade is not None else source.get("size_grade")
            ship_value = (requested_ship_date if requested_ship_date is not None
                          else source.get("requested_ship_date"))

            lease = self._require_lease(state, lease_value)
            spec = self._require_species(species_value)
            count = self._require_seed_count(count_value)
            grade = self._require_size_grade(grade_value)
            ship = _parse_calendar_date(ship_value, "requested_ship_date")
            if status == "SUBMITTED" and not _in_season(ship):
                raise ToolRefusal(
                    "OUT_OF_SEASON",
                    "requested_ship_date must fall within 2026-03-01 to 2026-11-30 America/New_York; got "
                    + str(ship_value),
                    "requested_ship_date",
                )

            fields = {
                "order_id": order_id,
                "farm_lease_id": lease,
                "species": spec,
                "seed_count": count,
                "size_grade": grade,
                "requested_ship_date": ship_value,
                "status": status,
                "exported_at": None,
            }
            if draft is not None:
                fields["version"] = draft.get("version")
                fields["predecessor_version"] = draft.get("predecessor_version")
                orders[order_id] = [fields if row is draft else row for row in rows]
                written_version = fields["version"]
            else:
                base_version = current.get("version") if current is not None else 0
                fields["version"] = base_version + 1
                fields["predecessor_version"] = base_version if current is not None else None
                rows.append(fields)
                orders[order_id] = rows
                written_version = fields["version"]

            self._install(state)
            stored = _find_row(list(self.config.seed_orders[order_id]), written_version)
            return _seed_order_wire(stored) | {"exported_at": None}
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def export_seed_order(self, order_id: str) -> dict:
        """Send the current unexported staging draft seed order version to SeasideHatchery.

        Args:
            order_id: Seed order ID returned by create_seed_order.

        Returns:
            The exported wire payload with order_id, version, predecessor_version, farm_lease_id,
            species, seed_count, size_grade, requested_ship_date and status; this version is now current.
        """
        try:
            state = self._snapshot()
            orders = state["seed_orders"]
            self._require_text(order_id, "order_id", "UNKNOWN_ORDER")
            rows = _rows_by_version(orders.get(order_id))
            if not rows:
                raise ToolRefusal(
                    "UNKNOWN_ORDER",
                    "order_id is not a seed order the farm holds; known orders: " + repr(sorted(orders)),
                    "order_id",
                )
            current = _current_exported(rows)
            if current is not None and current.get("status") == "CANCELLED":
                raise ToolRefusal(
                    "TERMINAL_STATUS",
                    "The current order version is CANCELLED and cannot be revised",
                    "order_id",
                )
            draft = _draft(rows)
            if draft is None:
                raise ToolRefusal(
                    "NO_DRAFT",
                    "No unexported seed order draft exists for this order_id",
                    "order_id",
                )
            draft["exported_at"] = self.config.current_time
            version = draft.get("version")
            self._install(state)
            stored = _find_row(list(self.config.seed_orders[order_id]), version)
            return _seed_order_wire(stored)
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_seed_orders(
        self,
        order_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Read every version of the farm seed orders, including staging drafts, for correction and audit.

        Args:
            order_id: Optional exact order ID filter.
            version: Optional exact version filter.
            status: Optional status filter: SUBMITTED or CANCELLED.

        Returns:
            {"orders": [...]} sorted by order_id then version; each row carries the nine wire fields
            plus exported_at (ISO 8601 UTC, or null for an unexported staging draft).
        """
        rows = []
        for oid in sorted(self.config.seed_orders):
            for rec in self.config.seed_orders[oid]:
                if order_id is not None and rec.order_id != order_id:
                    continue
                if version is not None and rec.version != version:
                    continue
                if status is not None and rec.status != status:
                    continue
                row = _seed_order_wire(rec)
                row["exported_at"] = rec.exported_at
                rows.append(row)
        rows.sort(key=lambda r: (r["order_id"], r["version"]))
        return {"orders": rows}

    # ---------------- seed shipments ----------------
    @tool
    def import_seed_shipment(
        self,
        shipment_id: str,
        order_id: str,
        version: int,
        predecessor_version: Optional[int],
        hatchery_lot_id: str,
        species: Literal["CRASSOSTREA_VIRGINICA"],
        seed_count: int,
        size_grade: Literal["SEED", "SMALL", "MARKET"],
        ship_date: str,
        disease_certificate_id: Optional[str],
        status: Literal["IN_TRANSIT", "RECEIVED", "VOID"],
    ) -> dict:
        """Import a hatchery-authored seed shipment version for a seed order the farm holds.

        Every wire value is stored verbatim and the highest imported version becomes current; the
        import transfers no custody and changes no harvest lot. An exact repeat of a stored version is
        refused without writing, and a VOID version is terminal.

        Args:
            shipment_id: Hatchery shipment ID, e.g. "SEED-SHIP-2026-0012".
            order_id: Local seed order ID cited by the hatchery; must be an order the farm holds.
            version: Positive shipment version, exactly one greater than the highest imported version.
            predecessor_version: Null for version 1; otherwise the immediately preceding version.
            hatchery_lot_id: Hatchery lot identifier, e.g. "HAT-2026-0088".
            species: Must be CRASSOSTREA_VIRGINICA.
            seed_count: Positive integer seed count on the shipment wire.
            size_grade: SEED, SMALL or MARKET.
            ship_date: America/New_York calendar date (YYYY-MM-DD) of shipment.
            disease_certificate_id: Hatchery disease certificate identifier, or null.
            status: IN_TRANSIT, RECEIVED or VOID.

        Returns:
            The stored shipment version with all eleven wire fields plus imported_at; record seed
            custody separately with record_seed_receipt.
        """
        try:
            state = self._snapshot()
            shipments = state["seed_shipments"]
            self._require_text(shipment_id, "shipment_id", "INVALID_SHIPMENT_ID")
            self._require_text(order_id, "order_id", "UNKNOWN_ORDER")
            if order_id not in (state.get("seed_orders") or {}):
                raise ToolRefusal(
                    "UNKNOWN_ORDER",
                    "order_id is not a seed order the farm holds; known orders: "
                    + repr(sorted(state.get("seed_orders") or {})),
                    "order_id",
                )
            self._require_species(species)
            _positive_int(version, "version", "INVALID_VERSION")
            self._require_text(hatchery_lot_id, "hatchery_lot_id", "INVALID_HATCHERY_LOT")
            _positive_int(seed_count, "seed_count", "INVALID_SEED_COUNT")
            self._require_size_grade(size_grade)
            _parse_calendar_date(ship_date, "ship_date")
            if disease_certificate_id is not None:
                self._require_text(disease_certificate_id, "disease_certificate_id", "INVALID_CERTIFICATE")
            if status not in ("IN_TRANSIT", "RECEIVED", "VOID"):
                raise ToolRefusal(
                    "INVALID_STATUS",
                    "status must be IN_TRANSIT, RECEIVED or VOID; got " + repr(status),
                    "status",
                )
            if predecessor_version is not None:
                _positive_int(predecessor_version, "predecessor_version", "INVALID_VERSION_CHAIN")

            incoming = {
                "shipment_id": shipment_id,
                "order_id": order_id,
                "version": version,
                "predecessor_version": predecessor_version,
                "hatchery_lot_id": hatchery_lot_id,
                "species": species,
                "seed_count": seed_count,
                "size_grade": size_grade,
                "ship_date": ship_date,
                "disease_certificate_id": disease_certificate_id,
                "status": status,
            }

            rows = _rows_by_version(shipments.get(shipment_id))
            existing = _find_row(rows, version)
            if existing is not None:
                identical = all(existing.get(key) == incoming[key] for key in incoming)
                if identical:
                    raise ToolRefusal(
                        "DUPLICATE_IMPORT",
                        "This shipment version has already been imported with identical values",
                        "shipment_id",
                    )
                raise ToolRefusal(
                    "VERSION_CONFLICT",
                    "Version " + str(version) + " of shipment " + shipment_id
                    + " is already imported with different values; a correction needs the next version",
                    "version",
                )

            if rows:
                highest = _highest(rows)
                if highest.get("status") == "VOID":
                    raise ToolRefusal(
                        "TERMINAL_STATUS",
                        "The highest imported version of this shipment is VOID and no later version may revive it",
                        "shipment_id",
                    )
                expected = int(highest.get("version")) + 1
                if version != expected:
                    raise ToolRefusal(
                        "INVALID_VERSION_CHAIN",
                        "version must be " + str(expected) + " (the highest imported version plus one); got "
                        + str(version),
                        "version",
                    )
                if predecessor_version != highest.get("version"):
                    raise ToolRefusal(
                        "INVALID_VERSION_CHAIN",
                        "predecessor_version must name the immediately preceding version "
                        + str(highest.get("version")) + "; got " + repr(predecessor_version),
                        "predecessor_version",
                    )
            else:
                if version != 1:
                    raise ToolRefusal(
                        "INVALID_VERSION_CHAIN",
                        "a new shipment_id must start at version 1; got " + str(version),
                        "version",
                    )
                if predecessor_version is not None:
                    raise ToolRefusal(
                        "INVALID_VERSION_CHAIN",
                        "predecessor_version must be null for version 1; got " + repr(predecessor_version),
                        "predecessor_version",
                    )

            record = dict(incoming)
            record["imported_at"] = self.config.current_time
            record["receipt"] = None
            rows.append(record)
            shipments[shipment_id] = rows
            self._install(state)
            stored = _find_row(list(self.config.seed_shipments[shipment_id]), version)
            return _seed_shipment_wire(stored) | {"imported_at": stored.imported_at}
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_seed_shipments(
        self,
        shipment_id: Optional[str] = None,
        order_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Read imported seed shipment versions together with their local receipt and custody data.

        Args:
            shipment_id: Optional exact shipment ID filter.
            order_id: Optional seed order ID filter.
            version: Optional exact version filter.
            status: Optional status filter: IN_TRANSIT, RECEIVED or VOID.

        Returns:
            {"shipments": [...]} sorted by shipment_id then version; each row carries the eleven wire
            fields plus imported_at and receipt (null, or received_at, harvest_lot_id,
            received_seed_count and condition).
        """
        rows = []
        for sid in sorted(self.config.seed_shipments):
            for rec in self.config.seed_shipments[sid]:
                if shipment_id is not None and rec.shipment_id != shipment_id:
                    continue
                if order_id is not None and rec.order_id != order_id:
                    continue
                if version is not None and rec.version != version:
                    continue
                if status is not None and rec.status != status:
                    continue
                row = _seed_shipment_wire(rec)
                row["imported_at"] = rec.imported_at
                row["receipt"] = _receipt_dict(rec.receipt)
                rows.append(row)
        rows.sort(key=lambda r: (r["shipment_id"], r["version"]))
        return {"shipments": rows}

    @tool
    def record_seed_receipt(
        self,
        shipment_id: str,
        shipment_version: int,
        harvest_lot_id: str,
        received_seed_count: int,
        condition: Literal["GOOD", "SHORT", "DAMAGED"],
    ) -> dict:
        """Record physical dock receipt of the current seed shipment version, transferring seed custody.

        The named version must be the highest imported version and still IN_TRANSIT. A GOOD receipt
        must count exactly the shipment seed_count, SHORT must count less, DAMAGED accepts any positive
        count. The first receipt posts the count to the harvest lot; a later receipt is a correction
        that moves the single receipt and adjusts both affected lots, keeping the original received_at
        and never rewriting imported wire values.

        Args:
            shipment_id: Imported shipment ID from list_seed_shipments.
            shipment_version: Current highest version to receive.
            harvest_lot_id: Existing harvest lot that receives the seed posting.
            received_seed_count: Positive physically counted seed.
            condition: GOOD, SHORT or DAMAGED.

        Returns:
            The shipment record with all eleven wire fields, imported_at and its receipt object
            (received_at, harvest_lot_id, received_seed_count, condition).
        """
        try:
            state = self._snapshot()
            shipments = state["seed_shipments"]
            lots = state["harvest_lots"]
            self._require_text(shipment_id, "shipment_id", "UNKNOWN_SHIPMENT")
            rows = _rows_by_version(shipments.get(shipment_id))
            if not rows:
                raise ToolRefusal(
                    "UNKNOWN_SHIPMENT",
                    "shipment_id is not an imported seed shipment; known shipments: " + repr(sorted(shipments)),
                    "shipment_id",
                )
            _positive_int(shipment_version, "shipment_version", "INVALID_VERSION")
            highest = _highest(rows)
            if highest.get("version") != shipment_version:
                raise ToolRefusal(
                    "SHIPMENT_VERSION_SUPERSEDED",
                    "shipment_version must be the current highest imported version "
                    + str(highest.get("version")) + "; got " + str(shipment_version),
                    "shipment_version",
                )
            if highest.get("status") != "IN_TRANSIT":
                raise ToolRefusal(
                    "SHIPMENT_NOT_RECEIVABLE",
                    "The current shipment version is not IN_TRANSIT",
                    "shipment_version",
                )
            self._require_text(harvest_lot_id, "harvest_lot_id", "UNKNOWN_HARVEST_LOT")
            if harvest_lot_id not in lots:
                raise ToolRefusal(
                    "UNKNOWN_HARVEST_LOT",
                    "harvest_lot_id is not a harvest lot on this farm; known lots: " + repr(sorted(lots)),
                    "harvest_lot_id",
                )
            _positive_int(received_seed_count, "received_seed_count", "INVALID_SEED_COUNT")
            if condition not in ("GOOD", "SHORT", "DAMAGED"):
                raise ToolRefusal(
                    "INVALID_CONDITION",
                    "condition must be GOOD, SHORT or DAMAGED; got " + repr(condition),
                    "condition",
                )
            shipment_count = int(highest.get("seed_count") or 0)
            if condition == "GOOD" and received_seed_count != shipment_count:
                raise ToolRefusal(
                    "CONDITION_MISMATCH",
                    "a GOOD receipt must count exactly the shipment seed_count "
                    + str(shipment_count) + "; got " + str(received_seed_count),
                    "received_seed_count",
                )
            if condition == "SHORT" and received_seed_count >= shipment_count:
                raise ToolRefusal(
                    "CONDITION_MISMATCH",
                    "a SHORT receipt must count less than the shipment seed_count "
                    + str(shipment_count) + "; got " + str(received_seed_count),
                    "received_seed_count",
                )

            holder = None
            for row in rows:
                if row.get("receipt"):
                    holder = row
                    break

            if holder is None:
                highest["receipt"] = {
                    "received_at": self.config.current_time,
                    "harvest_lot_id": harvest_lot_id,
                    "received_seed_count": received_seed_count,
                    "condition": condition,
                }
                lots[harvest_lot_id]["received_seed_count"] = (
                    int(lots[harvest_lot_id].get("received_seed_count") or 0) + received_seed_count
                )
            else:
                old = holder["receipt"]
                old_lot_id = old.get("harvest_lot_id")
                old_count = int(old.get("received_seed_count") or 0)
                if old_lot_id in lots:
                    remaining = int(lots[old_lot_id].get("received_seed_count") or 0) - old_count
                    if remaining < 0:
                        raise ToolRefusal(
                            "INCONSISTENT_RECEIPT",
                            "harvest lot " + str(old_lot_id) + " would drop below zero received seed; "
                            "its received_seed_count is " + str(lots[old_lot_id].get("received_seed_count"))
                            + " but the stored receipt counted " + str(old_count),
                            "harvest_lot_id",
                        )
                    lots[old_lot_id]["received_seed_count"] = remaining
                received_at = old.get("received_at")
                holder["receipt"] = None
                highest["receipt"] = {
                    "received_at": received_at,
                    "harvest_lot_id": harvest_lot_id,
                    "received_seed_count": received_seed_count,
                    "condition": condition,
                }
                lots[harvest_lot_id]["received_seed_count"] = (
                    int(lots[harvest_lot_id].get("received_seed_count") or 0) + received_seed_count
                )

            self._install(state)
            stored = _find_row(list(self.config.seed_shipments[shipment_id]), shipment_version)
            return _seed_shipment_wire(stored) | {
                "imported_at": stored.imported_at,
                "receipt": _receipt_dict(stored.receipt),
            }
        except ToolRefusal as exc:
            return exc.envelope()

    # ---------------- harvest applications ----------------
    def _validate_application_fields(
        self,
        state: dict,
        lot_id: str,
        quantity_value,
        harvest_date_value: str,
        *,
        enforce_today: bool,
        status: str,
    ) -> dict:
        lots = state.get("harvest_lots") or {}
        self._require_text(lot_id, "harvest_lot_id", "UNKNOWN_HARVEST_LOT")
        lot = lots.get(lot_id)
        if lot is None:
            raise ToolRefusal(
                "UNKNOWN_HARVEST_LOT",
                "harvest_lot_id is not a harvest lot on this farm; known lots: " + repr(sorted(lots)),
                "harvest_lot_id",
            )
        quantity = _bushels(quantity_value, "quantity_bushels")
        standing = _dec(lot.get("standing_quantity_bushels") or 0)
        if quantity > standing:
            raise ToolRefusal(
                "EXCEEDS_LOT_STANDING_QUANTITY",
                "quantity_bushels must not exceed the lot standing quantity "
                + str(float(standing)) + "; got " + str(float(quantity)),
                "quantity_bushels",
            )
        harvest_day = _parse_calendar_date(harvest_date_value, "harvest_date")
        if not _in_season(harvest_day):
            raise ToolRefusal(
                "OUT_OF_SEASON",
                "harvest_date must fall within 2026-03-01 to 2026-11-30 America/New_York; got "
                + str(harvest_date_value),
                "harvest_date",
            )
        if enforce_today and status == "SUBMITTED":
            today = _et_today(self.config.current_time)
            if harvest_day < today:
                raise ToolRefusal(
                    "HARVEST_DATE_IN_PAST",
                    "a new SUBMITTED application needs a harvest_date on or after the current "
                    "America/New_York date " + today.isoformat() + "; got " + str(harvest_date_value),
                    "harvest_date",
                )
        return {
            "harvest_lot_id": lot_id,
            "farm_lease_id": lot.get("farm_lease_id"),
            "growing_area_id": lot.get("growing_area_id"),
            "species": lot.get("species"),
            "quantity_bushels": float(quantity),
            "harvest_date": harvest_date_value,
            "harvest_day": harvest_day,
        }

    @tool
    def create_harvest_application(
        self,
        application_id: Optional[str] = None,
        harvest_lot_id: Optional[str] = None,
        quantity_bushels: Optional[float] = None,
        harvest_date: Optional[str] = None,
        status: Literal["SUBMITTED", "WITHDRAWN"] = "SUBMITTED",
    ) -> dict:
        """Save an unexported staging draft harvest application version for later export to the authority.

        Omit application_id to start a new application (version 1); supply an existing application_id
        to correct it or to withdraw it, where a WITHDRAWN draft may only restate the current exported
        fields. Lease, growing area and species are copied from the harvest lot. Nothing is sent until
        export_harvest_application is called.

        Args:
            application_id: Existing application ID to revise; omit to create a new application with a generated ID.
            harvest_lot_id: Existing lot ID; required for a new application, copied when omitted for an existing one.
            quantity_bushels: Requested quantity, greater than 0, one decimal place, no more than lot standing stock.
            harvest_date: America/New_York date (YYYY-MM-DD) within the season; not before today for a new SUBMITTED application.
            status: SUBMITTED (default) or WITHDRAWN, which is only allowed for an exported application.

        Returns:
            The staging draft with application_id, version, predecessor_version, farm_lease_id,
            growing_area_id, harvest_lot_id, species, quantity_bushels, harvest_date, status and
            exported_at (null until exported).
        """
        try:
            state = self._snapshot()
            applications = state["harvest_applications"]
            if status not in ("SUBMITTED", "WITHDRAWN"):
                raise ToolRefusal(
                    "INVALID_STATUS",
                    "status must be SUBMITTED or WITHDRAWN; got " + repr(status),
                    "status",
                )
            new_application = application_id is None or (
                isinstance(application_id, str) and not application_id.strip()
            )

            if new_application:
                if status == "WITHDRAWN":
                    raise ToolRefusal(
                        "WITHDRAWN_REQUIRES_EXISTING",
                        "a new harvest application must start as SUBMITTED; WITHDRAWN is a later version of an exported application",
                        "status",
                    )
                missing = []
                if harvest_lot_id is None:
                    missing.append("harvest_lot_id")
                if quantity_bushels is None:
                    missing.append("quantity_bushels")
                if harvest_date is None:
                    missing.append("harvest_date")
                if missing:
                    raise ToolRefusal(
                        "MISSING_FIELD",
                        "a new harvest application requires " + ", ".join(missing),
                        missing[0],
                    )
                fields = self._validate_application_fields(
                    state, harvest_lot_id, quantity_bushels, harvest_date,
                    enforce_today=True, status="SUBMITTED",
                )
                for other_id in sorted(applications):
                    current = _current_exported(_rows_by_version(applications[other_id]))
                    if current is None or current.get("status") != "SUBMITTED":
                        continue
                    if (current.get("harvest_lot_id") == harvest_lot_id
                            and current.get("harvest_date") == harvest_date):
                        raise ToolRefusal(
                            "DUPLICATE_APPLICATION",
                            "application " + other_id + " version " + str(current.get("version"))
                            + " is already a current SUBMITTED application for this harvest lot on "
                            + str(harvest_date) + "; correct that application instead",
                            "harvest_date",
                        )
                aid = _next_id(state, "application_seq", "HARV-APP-2026-", 4, applications)
                applications[aid] = [{
                    "application_id": aid,
                    "version": 1,
                    "predecessor_version": None,
                    "farm_lease_id": fields["farm_lease_id"],
                    "growing_area_id": fields["growing_area_id"],
                    "harvest_lot_id": fields["harvest_lot_id"],
                    "species": fields["species"],
                    "quantity_bushels": fields["quantity_bushels"],
                    "harvest_date": fields["harvest_date"],
                    "status": "SUBMITTED",
                    "exported_at": None,
                }]
                self._install(state)
                rec = self.config.harvest_applications[aid][0]
                return _harvest_application_wire(rec) | {"exported_at": None}

            self._require_text(application_id, "application_id", "UNKNOWN_APPLICATION")
            rows = _rows_by_version(applications.get(application_id))
            if not rows:
                raise ToolRefusal(
                    "UNKNOWN_APPLICATION",
                    "application_id is not a harvest application the farm holds; known applications: "
                    + repr(sorted(applications)),
                    "application_id",
                )
            current = _current_exported(rows)
            draft = _draft(rows)
            if current is not None and current.get("status") == "WITHDRAWN":
                raise ToolRefusal(
                    "TERMINAL_STATUS",
                    "The current application version is WITHDRAWN and cannot be revised",
                    "application_id",
                )
            source = draft if draft is not None else current
            if source is None:
                raise ToolRefusal(
                    "UNKNOWN_APPLICATION",
                    "application_id has no stored version to revise",
                    "application_id",
                )

            if status == "WITHDRAWN":
                if current is None:
                    raise ToolRefusal(
                        "WITHDRAWN_REQUIRES_EXISTING",
                        "WITHDRAWN requires an already exported current version of this application",
                        "status",
                    )
                source = current
                supplied = {
                    "harvest_lot_id": harvest_lot_id,
                    "quantity_bushels": quantity_bushels,
                    "harvest_date": harvest_date,
                }
                mismatched = []
                for field_name in sorted(supplied):
                    value = supplied[field_name]
                    if value is not None and value != source.get(field_name):
                        mismatched.append(field_name)
                if mismatched:
                    raise ToolRefusal(
                        "WITHDRAW_FIELDS_IMMUTABLE",
                        "a WITHDRAWN version must restate the current exported values of "
                        + ", ".join(mismatched) + "; omit them",
                        mismatched[0],
                    )

            lot_value = harvest_lot_id if harvest_lot_id is not None else source.get("harvest_lot_id")
            quantity_value = quantity_bushels if quantity_bushels is not None else source.get("quantity_bushels")
            date_value = harvest_date if harvest_date is not None else source.get("harvest_date")

            next_version = int(draft.get("version")) if draft is not None else (
                int(current.get("version")) + 1 if current is not None else 1
            )
            enforce_today = status == "SUBMITTED" and next_version == 1

            fields = self._validate_application_fields(
                state, lot_value, quantity_value, date_value,
                enforce_today=enforce_today, status=status,
            )

            record = {
                "application_id": application_id,
                "farm_lease_id": fields["farm_lease_id"],
                "growing_area_id": fields["growing_area_id"],
                "harvest_lot_id": fields["harvest_lot_id"],
                "species": fields["species"],
                "quantity_bushels": fields["quantity_bushels"],
                "harvest_date": fields["harvest_date"],
                "status": status,
                "exported_at": None,
            }
            if draft is not None:
                record["version"] = draft.get("version")
                record["predecessor_version"] = draft.get("predecessor_version")
                applications[application_id] = [record if row is draft else row for row in rows]
            else:
                base_version = int(current.get("version")) if current is not None else 0
                record["version"] = base_version + 1
                record["predecessor_version"] = base_version if current is not None else None
                rows.append(record)
                applications[application_id] = rows

            written_version = record["version"]
            self._install(state)
            stored = _find_row(list(self.config.harvest_applications[application_id]), written_version)
            return _harvest_application_wire(stored) | {"exported_at": None}
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def export_harvest_application(self, application_id: str) -> dict:
        """Send the current unexported staging draft harvest application version to the authority.

        A SUBMITTED version-1 draft must still carry a harvest_date inside the 2026 season and not
        before the current America/New_York date; later correction versions and WITHDRAWN drafts skip
        that current-date check.

        Args:
            application_id: Application ID returned by create_harvest_application.

        Returns:
            The exported wire payload with application_id, version, predecessor_version, farm_lease_id,
            growing_area_id, harvest_lot_id, species, quantity_bushels, harvest_date and status; this
            version is now the current one the release gate reads.
        """
        try:
            state = self._snapshot()
            applications = state["harvest_applications"]
            self._require_text(application_id, "application_id", "UNKNOWN_APPLICATION")
            rows = _rows_by_version(applications.get(application_id))
            if not rows:
                raise ToolRefusal(
                    "UNKNOWN_APPLICATION",
                    "application_id is not a harvest application the farm holds; known applications: "
                    + repr(sorted(applications)),
                    "application_id",
                )
            current = _current_exported(rows)
            if current is not None and current.get("status") == "WITHDRAWN":
                raise ToolRefusal(
                    "TERMINAL_STATUS",
                    "The current application version is WITHDRAWN and cannot be revised",
                    "application_id",
                )
            draft = _draft(rows)
            if draft is None:
                raise ToolRefusal(
                    "NO_DRAFT",
                    "No unexported harvest application draft exists for this application_id",
                    "application_id",
                )
            if draft.get("status") == "SUBMITTED" and int(draft.get("version")) == 1:
                harvest_day = _parse_calendar_date(draft.get("harvest_date"), "harvest_date")
                if not _in_season(harvest_day):
                    raise ToolRefusal(
                        "OUT_OF_SEASON",
                        "harvest_date must fall within 2026-03-01 to 2026-11-30 America/New_York; got "
                        + str(draft.get("harvest_date")),
                        "harvest_date",
                    )
                today = _et_today(self.config.current_time)
                if harvest_day < today:
                    raise ToolRefusal(
                        "HARVEST_DATE_IN_PAST",
                        "a SUBMITTED version-1 application needs a harvest_date on or after the current "
                        "America/New_York date " + today.isoformat() + "; got " + str(draft.get("harvest_date")),
                        "harvest_date",
                    )
            draft["exported_at"] = self.config.current_time
            version = draft.get("version")
            self._install(state)
            stored = _find_row(list(self.config.harvest_applications[application_id]), version)
            return _harvest_application_wire(stored)
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_harvest_applications(
        self,
        application_id: Optional[str] = None,
        harvest_lot_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Read every version of the farm harvest applications, including staging drafts, for audit.

        Args:
            application_id: Optional exact application ID filter.
            harvest_lot_id: Optional harvest lot ID filter.
            version: Optional exact version filter.
            status: Optional status filter: SUBMITTED or WITHDRAWN.

        Returns:
            {"applications": [...]} sorted by application_id then version; each row carries the ten
            wire fields plus exported_at (ISO 8601 UTC, or null for an unexported staging draft).
        """
        rows = []
        for aid in sorted(self.config.harvest_applications):
            for rec in self.config.harvest_applications[aid]:
                if application_id is not None and rec.application_id != application_id:
                    continue
                if harvest_lot_id is not None and rec.harvest_lot_id != harvest_lot_id:
                    continue
                if version is not None and rec.version != version:
                    continue
                if status is not None and rec.status != status:
                    continue
                row = _harvest_application_wire(rec)
                row["exported_at"] = rec.exported_at
                rows.append(row)
        rows.sort(key=lambda r: (r["application_id"], r["version"]))
        return {"applications": rows}

    # ---------------- harvest decisions ----------------
    @tool
    def import_harvest_decision(
        self,
        decision_id: str,
        application_id: str,
        application_version: int,
        version: int,
        predecessor_version: Optional[int],
        growing_area_id: str,
        decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"],
        valid_from: str,
        valid_through: str,
        status: Literal["ACTIVE", "VOID"],
    ) -> dict:
        """Import an authority-authored harvest decision version that authorizes one application version.

        Values are stored verbatim and the highest imported version becomes current; application_id and
        application_version are fixed across versions of one decision_id. Importing transfers no
        custody and marks nothing harvested. An exact repeat of a stored version is refused without
        writing, and a VOID version is terminal.

        Args:
            decision_id: Authority decision ID, e.g. "HARV-DEC-2026-0088".
            application_id: Farm application ID covered by the decision; must exist locally.
            application_version: Exact existing application version this decision version authorizes.
            version: Positive decision version, exactly one greater than the highest imported version.
            predecessor_version: Null for version 1; otherwise the immediately preceding decision version.
            growing_area_id: Growing area named by the authority; must match the lot to pass the release gate.
            decision: APPROVED, CONDITIONAL, DENIED or WITHDRAWN.
            valid_from: Inclusive America/New_York validity start date (YYYY-MM-DD).
            valid_through: Inclusive America/New_York validity end date (YYYY-MM-DD).
            status: ACTIVE or VOID.

        Returns:
            The stored decision version with all ten wire fields plus imported_at; check release
            eligibility with check_release_eligibility before exporting a delivery.
        """
        try:
            state = self._snapshot()
            decisions = state["harvest_decisions"]
            applications = state["harvest_applications"]
            self._require_text(decision_id, "decision_id", "INVALID_DECISION_ID")
            self._require_text(application_id, "application_id", "UNKNOWN_APPLICATION")
            if application_id not in applications:
                raise ToolRefusal(
                    "UNKNOWN_APPLICATION",
                    "application_id is not a harvest application the farm holds; known applications: "
                    + repr(sorted(applications)),
                    "application_id",
                )
            _positive_int(application_version, "application_version", "INVALID_APPLICATION_VERSION")
            known_versions = [row.get("version") for row in applications[application_id]]
            if application_version not in known_versions:
                raise ToolRefusal(
                    "INVALID_APPLICATION_VERSION",
                    "application_version must be an existing version of " + application_id
                    + "; known versions: " + repr(known_versions),
                    "application_version",
                )
            _positive_int(version, "version", "INVALID_VERSION")
            self._require_text(growing_area_id, "growing_area_id", "INVALID_GROWING_AREA")
            if decision not in ("APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"):
                raise ToolRefusal(
                    "INVALID_DECISION",
                    "decision must be APPROVED, CONDITIONAL, DENIED or WITHDRAWN; got " + repr(decision),
                    "decision",
                )
            if status not in ("ACTIVE", "VOID"):
                raise ToolRefusal(
                    "INVALID_STATUS",
                    "status must be ACTIVE or VOID; got " + repr(status),
                    "status",
                )
            start = _parse_calendar_date(valid_from, "valid_from")
            end = _parse_calendar_date(valid_through, "valid_through")
            if start > end:
                raise ToolRefusal(
                    "INVALID_VALIDITY_WINDOW",
                    "valid_from must not be later than valid_through; got " + valid_from
                    + " through " + valid_through,
                    "valid_from",
                )
            if predecessor_version is not None:
                _positive_int(predecessor_version, "predecessor_version", "INVALID_VERSION_CHAIN")

            incoming = {
                "decision_id": decision_id,
                "application_id": application_id,
                "application_version": application_version,
                "version": version,
                "predecessor_version": predecessor_version,
                "growing_area_id": growing_area_id,
                "decision": decision,
                "valid_from": valid_from,
                "valid_through": valid_through,
                "status": status,
            }

            rows = _rows_by_version(decisions.get(decision_id))
            existing = _find_row(rows, version)
            if existing is not None:
                identical = all(existing.get(key) == incoming[key] for key in incoming)
                if identical:
                    raise ToolRefusal(
                        "DUPLICATE_IMPORT",
                        "This decision version has already been imported with identical values",
                        "decision_id",
                    )
                raise ToolRefusal(
                    "VERSION_CONFLICT",
                    "Version " + str(version) + " of decision " + decision_id
                    + " is already imported with different values; a correction needs the next version",
                    "version",
                )

            if rows:
                highest = _highest(rows)
                if highest.get("status") == "VOID":
                    raise ToolRefusal(
                        "TERMINAL_STATUS",
                        "The highest imported version of this decision is VOID and no later version may revive it",
                        "decision_id",
                    )
                expected = int(highest.get("version")) + 1
                if version != expected:
                    raise ToolRefusal(
                        "INVALID_VERSION_CHAIN",
                        "version must be " + str(expected) + " (the highest imported version plus one); got "
                        + str(version),
                        "version",
                    )
                if predecessor_version != highest.get("version"):
                    raise ToolRefusal(
                        "INVALID_VERSION_CHAIN",
                        "predecessor_version must name the immediately preceding decision version "
                        + str(highest.get("version")) + "; got " + repr(predecessor_version),
                        "predecessor_version",
                    )
                if (highest.get("application_id") != application_id
                        or highest.get("application_version") != application_version):
                    raise ToolRefusal(
                        "APPLICATION_VERSION_MISMATCH",
                        "decision " + decision_id + " already authorizes application "
                        + str(highest.get("application_id")) + " version "
                        + str(highest.get("application_version"))
                        + "; every version of one decision_id must keep that pair",
                        "application_version",
                    )
            else:
                if version != 1:
                    raise ToolRefusal(
                        "INVALID_VERSION_CHAIN",
                        "a new decision_id must start at version 1; got " + str(version),
                        "version",
                    )
                if predecessor_version is not None:
                    raise ToolRefusal(
                        "INVALID_VERSION_CHAIN",
                        "predecessor_version must be null for version 1; got " + repr(predecessor_version),
                        "predecessor_version",
                    )

            record = dict(incoming)
            record["imported_at"] = self.config.current_time
            rows.append(record)
            decisions[decision_id] = rows
            self._install(state)
            stored = _find_row(list(self.config.harvest_decisions[decision_id]), version)
            return _harvest_decision_wire(stored) | {"imported_at": stored.imported_at}
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_harvest_decisions(
        self,
        decision_id: Optional[str] = None,
        application_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Read every imported version of the authority harvest decisions for gate evaluation and audit.

        Args:
            decision_id: Optional exact decision ID filter.
            application_id: Optional application ID filter.
            version: Optional exact version filter.
            status: Optional status filter: ACTIVE or VOID.

        Returns:
            {"decisions": [...]} sorted by decision_id then version; each row carries all ten wire
            fields plus imported_at, so callers can cite the current decision version.
        """
        rows = []
        for did in sorted(self.config.harvest_decisions):
            for rec in self.config.harvest_decisions[did]:
                if decision_id is not None and rec.decision_id != decision_id:
                    continue
                if application_id is not None and rec.application_id != application_id:
                    continue
                if version is not None and rec.version != version:
                    continue
                if status is not None and rec.status != status:
                    continue
                row = _harvest_decision_wire(rec)
                row["imported_at"] = rec.imported_at
                rows.append(row)
        rows.sort(key=lambda r: (r["decision_id"], r["version"]))
        return {"decisions": rows}

    # ---------------- release eligibility ----------------
    @tool
    def check_release_eligibility(
        self,
        harvest_lot_id: str,
        authorization_id: str,
        authorization_version: int,
        harvest_date: str,
        quantity_bushels: float,
        delivery_id: Optional[str] = None,
    ) -> dict:
        """Preview whether a proposed harvest-lot delivery is authorized by the cited current decision.

        Checks currentness of both the cited decision version and the farm application version, the
        decision value and status, growing-area agreement with the lot, the inclusive validity window
        and 2026 season, and the remaining application and standing-lot quantities. This read persists
        nothing, including the gate outcome.

        Args:
            harvest_lot_id: Harvest lot proposed for delivery.
            authorization_id: Decision ID cited by the proposed delivery.
            authorization_version: Exact decision version cited; must equal the current imported version.
            harvest_date: Proposed America/New_York harvest date (YYYY-MM-DD).
            quantity_bushels: Proposed quantity, greater than 0, one decimal place.
            delivery_id: Optional delivery being corrected, excluded from cumulative delivered quantities.

        Returns:
            eligible, blocking_reason ("" when eligible), authorized_quantity_bushels,
            delivered_against_authorization_bushels, remaining_authorization_bushels,
            delivered_from_lot_bushels, remaining_lot_bushels and available_tag_numbers.
        """
        try:
            quantity = _bushels(quantity_bushels, "quantity_bushels")
            harvest_day = _parse_calendar_date(harvest_date, "harvest_date")
            _positive_int(authorization_version, "authorization_version", "INVALID_VERSION")
            self._require_text(harvest_lot_id, "harvest_lot_id", "UNKNOWN_HARVEST_LOT")
            self._require_text(authorization_id, "authorization_id", "UNKNOWN_AUTHORIZATION")
            state = self.config.model_dump()
            gate = self._gate(
                state,
                harvest_lot_id,
                authorization_id,
                authorization_version,
                harvest_date,
                harvest_day,
                quantity,
                delivery_id,
            )
            return self._gate_response(state, gate, delivery_id)
        except ToolRefusal as exc:
            return exc.envelope()

    # ---------------- harvest-lot deliveries ----------------
    @tool
    def create_harvest_lot_delivery(
        self,
        delivery_id: Optional[str] = None,
        harvest_lot_id: Optional[str] = None,
        authorization_id: Optional[str] = None,
        authorization_version: Optional[int] = None,
        quantity_bushels: Optional[float] = None,
        harvest_date: Optional[str] = None,
        tag_number: Optional[str] = None,
        status: Literal["SHIPPED", "VOID"] = "SHIPPED",
    ) -> dict:
        """Save an unexported staging draft harvest-lot delivery version citing an authorization and tag.

        Omit delivery_id to start a new delivery (version 1); supply an existing delivery_id to correct
        it or to void it, where a VOID draft may only restate the current exported fields. The release
        gate is not evaluated here; it runs when the SHIPPED draft is exported. A correction may reuse
        the tag already assigned to the same delivery or pick another AVAILABLE tag.

        Args:
            delivery_id: Existing delivery ID to revise; omit to create a new delivery with a generated ID.
            harvest_lot_id: Existing lot ID; required for a new delivery, copied when omitted.
            authorization_id: Imported decision ID to cite; required for a new delivery, copied when omitted.
            authorization_version: An existing version of that decision to cite; required for a new delivery.
            quantity_bushels: Delivery quantity, greater than 0, one decimal place.
            harvest_date: America/New_York harvest date (YYYY-MM-DD) within the 2026 season for SHIPPED drafts.
            tag_number: Approved harvester tag number, preserved verbatim; AVAILABLE or already assigned to this delivery.
            status: SHIPPED (default) or VOID, which is only allowed for an exported delivery.

        Returns:
            The staging draft with delivery_id, harvest_lot_id, version, predecessor_version,
            authorization_id, authorization_version, farm_lease_id, quantity_bushels, harvest_date,
            tag_number, status and exported_at (null until exported).
        """
        try:
            state = self._snapshot()
            deliveries = state["harvest_lot_deliveries"]
            lots = state["harvest_lots"]
            decisions = state["harvest_decisions"]
            tags = state["harvester_tags"]

            if status not in ("SHIPPED", "VOID"):
                raise ToolRefusal(
                    "INVALID_STATUS",
                    "status must be SHIPPED or VOID; got " + repr(status),
                    "status",
                )
            new_delivery = delivery_id is None or (
                isinstance(delivery_id, str) and not delivery_id.strip()
            )

            if new_delivery:
                if status == "VOID":
                    raise ToolRefusal(
                        "VOID_REQUIRES_EXISTING",
                        "a new delivery must start as SHIPPED; VOID is a later version of an exported delivery",
                        "status",
                    )
                missing = []
                if harvest_lot_id is None:
                    missing.append("harvest_lot_id")
                if authorization_id is None:
                    missing.append("authorization_id")
                if authorization_version is None:
                    missing.append("authorization_version")
                if quantity_bushels is None:
                    missing.append("quantity_bushels")
                if harvest_date is None:
                    missing.append("harvest_date")
                if tag_number is None:
                    missing.append("tag_number")
                if missing:
                    raise ToolRefusal(
                        "MISSING_FIELD",
                        "a new harvest-lot delivery requires " + ", ".join(missing),
                        missing[0],
                    )
                source = None
            else:
                self._require_text(delivery_id, "delivery_id", "UNKNOWN_DELIVERY")
                rows = _rows_by_version(deliveries.get(delivery_id))
                if not rows:
                    raise ToolRefusal(
                        "UNKNOWN_DELIVERY",
                        "delivery_id is not a delivery the farm holds; known deliveries: "
                        + repr(sorted(deliveries)),
                        "delivery_id",
                    )
                current = _current_exported(rows)
                draft = _draft(rows)
                if current is not None and current.get("status") == "VOID":
                    raise ToolRefusal(
                        "TERMINAL_STATUS",
                        "The current delivery version is VOID and cannot be revised",
                        "delivery_id",
                    )
                source = draft if draft is not None else current
                if status == "VOID":
                    if current is None:
                        raise ToolRefusal(
                            "VOID_REQUIRES_EXISTING",
                            "VOID requires an already exported current version of this delivery",
                            "status",
                        )
                    source = current
                    supplied = {
                        "harvest_lot_id": harvest_lot_id,
                        "authorization_id": authorization_id,
                        "authorization_version": authorization_version,
                        "quantity_bushels": quantity_bushels,
                        "harvest_date": harvest_date,
                        "tag_number": tag_number,
                    }
                    mismatched = []
                    for field_name in sorted(supplied):
                        value = supplied[field_name]
                        if value is not None and value != source.get(field_name):
                            mismatched.append(field_name)
                    if mismatched:
                        raise ToolRefusal(
                            "VOID_FIELDS_IMMUTABLE",
                            "a VOID version must restate the current exported values of "
                            + ", ".join(mismatched) + "; omit them",
                            mismatched[0],
                        )

            lot_value = harvest_lot_id if harvest_lot_id is not None else (source or {}).get("harvest_lot_id")
            auth_value = authorization_id if authorization_id is not None else (source or {}).get("authorization_id")
            auth_version_value = (authorization_version if authorization_version is not None
                                  else (source or {}).get("authorization_version"))
            quantity_value = (quantity_bushels if quantity_bushels is not None
                              else (source or {}).get("quantity_bushels"))
            date_value = harvest_date if harvest_date is not None else (source or {}).get("harvest_date")
            tag_value = tag_number if tag_number is not None else (source or {}).get("tag_number")

            self._require_text(lot_value, "harvest_lot_id", "UNKNOWN_HARVEST_LOT")
            lot = lots.get(lot_value)
            if lot is None:
                raise ToolRefusal(
                    "UNKNOWN_HARVEST_LOT",
                    "harvest_lot_id is not a harvest lot on this farm; known lots: " + repr(sorted(lots)),
                    "harvest_lot_id",
                )
            self._require_text(auth_value, "authorization_id", "UNKNOWN_AUTHORIZATION")
            decision_rows = _rows_by_version(decisions.get(auth_value))
            if not decision_rows:
                raise ToolRefusal(
                    "UNKNOWN_AUTHORIZATION",
                    "authorization_id is not an imported harvest decision; known decisions: "
                    + repr(sorted(decisions)),
                    "authorization_id",
                )
            _positive_int(auth_version_value, "authorization_version", "INVALID_VERSION")
            known_versions = [row.get("version") for row in decision_rows]
            if auth_version_value not in known_versions:
                raise ToolRefusal(
                    "UNKNOWN_AUTHORIZATION_VERSION",
                    "authorization_version must be an imported version of " + auth_value
                    + "; known versions: " + repr(known_versions),
                    "authorization_version",
                )
            quantity = _bushels(quantity_value, "quantity_bushels")
            if status == "SHIPPED":
                harvest_day = _parse_calendar_date(date_value, "harvest_date")
                if not _in_season(harvest_day):
                    raise ToolRefusal(
                        "OUT_OF_SEASON",
                        "harvest_date must fall within 2026-03-01 to 2026-11-30 America/New_York; got "
                        + str(date_value),
                        "harvest_date",
                    )
            self._require_text(tag_value, "tag_number", "TAG_NOT_AVAILABLE")
            tag = tags.get(tag_value)
            if tag is None:
                raise ToolRefusal(
                    "TAG_NOT_AVAILABLE",
                    "tag_number is not part of the farm's approved harvester tag stock; available tags: "
                    + repr(sorted(t for t in tags if tags[t].get("status") == "AVAILABLE")),
                    "tag_number",
                )
            if tag.get("status") == "ASSIGNED":
                if new_delivery or tag.get("assigned_delivery_id") != delivery_id:
                    raise ToolRefusal(
                        "TAG_NOT_AVAILABLE",
                        "tag_number is not available and is not assigned to this delivery",
                        "tag_number",
                    )

            record = {
                "delivery_id": delivery_id if not new_delivery else None,
                "harvest_lot_id": lot_value,
                "authorization_id": auth_value,
                "authorization_version": auth_version_value,
                "farm_lease_id": lot.get("farm_lease_id"),
                "quantity_bushels": float(quantity),
                "harvest_date": date_value,
                "tag_number": tag_value,
                "status": status,
                "exported_at": None,
            }

            if new_delivery:
                did = _next_id(state, "delivery_seq", "DEL-2026-", 4, deliveries)
                record["delivery_id"] = did
                record["version"] = 1
                record["predecessor_version"] = None
                deliveries[did] = [record]
            else:
                rows = _rows_by_version(deliveries.get(delivery_id))
                draft = _draft(rows)
                current = _current_exported(rows)
                if draft is not None:
                    record["version"] = draft.get("version")
                    record["predecessor_version"] = draft.get("predecessor_version")
                    deliveries[delivery_id] = [record if row is draft else row for row in rows]
                else:
                    base_version = int(current.get("version")) if current is not None else 0
                    record["version"] = base_version + 1
                    record["predecessor_version"] = base_version if current is not None else None
                    rows.append(record)
                    deliveries[delivery_id] = rows
                did = delivery_id

            written_version = record["version"]
            self._install(state)
            stored = _find_row(list(self.config.harvest_lot_deliveries[did]), written_version)
            return _delivery_wire(stored) | {"exported_at": None}
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def export_harvest_lot_delivery(self, delivery_id: str) -> dict:
        """Send the current unexported staging draft delivery version to Cape Charles Dealer.

        A SHIPPED draft is released only after the full authority gate passes against the cited
        current decision version and the current application version; on success the harvester tag
        becomes ASSIGNED to this delivery. A VOID draft exports without the gate and never reassigns a
        tag. No lot custody changes here; the dealer's receipt moves custody.

        Args:
            delivery_id: Delivery ID returned by create_harvest_lot_delivery.

        Returns:
            The exported wire payload with delivery_id, harvest_lot_id, version, predecessor_version,
            authorization_id, authorization_version, farm_lease_id, quantity_bushels, harvest_date,
            tag_number and status; this version is now current.
        """
        try:
            state = self._snapshot()
            deliveries = state["harvest_lot_deliveries"]
            tags = state["harvester_tags"]
            self._require_text(delivery_id, "delivery_id", "UNKNOWN_DELIVERY")
            rows = _rows_by_version(deliveries.get(delivery_id))
            if not rows:
                raise ToolRefusal(
                    "UNKNOWN_DELIVERY",
                    "delivery_id is not a delivery the farm holds; known deliveries: "
                    + repr(sorted(deliveries)),
                    "delivery_id",
                )
            current = _current_exported(rows)
            if current is not None and current.get("status") == "VOID":
                raise ToolRefusal(
                    "TERMINAL_STATUS",
                    "The current delivery version is VOID and cannot be revised",
                    "delivery_id",
                )
            draft = _draft(rows)
            if draft is None:
                raise ToolRefusal(
                    "NO_DRAFT",
                    "No unexported harvest-lot delivery draft exists for this delivery_id",
                    "delivery_id",
                )

            if draft.get("status") == "SHIPPED":
                quantity = _dec(draft.get("quantity_bushels") or 0)
                harvest_date = draft.get("harvest_date")
                harvest_day = _parse_calendar_date(harvest_date, "harvest_date")
                gate = self._gate(
                    state,
                    draft.get("harvest_lot_id"),
                    draft.get("authorization_id"),
                    draft.get("authorization_version"),
                    harvest_date,
                    harvest_day,
                    quantity,
                    delivery_id,
                )
                if not gate["eligible"]:
                    raise ToolRefusal(
                        "NOT_AUTHORIZED",
                        "Release gate failed: " + gate["blocking_reason"],
                        "authorization_version",
                    )
                tag = tags.get(draft.get("tag_number"))
                if tag is None:
                    raise ToolRefusal(
                        "TAG_NOT_AVAILABLE",
                        "tag_number is not part of the farm's approved harvester tag stock",
                        "tag_number",
                    )
                if tag.get("status") == "AVAILABLE":
                    tag["status"] = "ASSIGNED"
                    tag["assigned_delivery_id"] = delivery_id
                    tag["assigned_delivery_version"] = draft.get("version")
                elif tag.get("assigned_delivery_id") != delivery_id:
                    raise ToolRefusal(
                        "TAG_NOT_AVAILABLE",
                        "tag_number is assigned to another delivery and cannot be reused",
                        "tag_number",
                    )

            draft["exported_at"] = self.config.current_time
            version = draft.get("version")
            self._install(state)
            stored = _find_row(list(self.config.harvest_lot_deliveries[delivery_id]), version)
            return _delivery_wire(stored)
        except ToolRefusal as exc:
            return exc.envelope()

    @tool
    def list_harvest_lot_deliveries(
        self,
        delivery_id: Optional[str] = None,
        harvest_lot_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Read every delivery version with its cited authorization and assigned tag for audit.

        Args:
            delivery_id: Optional exact delivery ID filter.
            harvest_lot_id: Optional harvest lot ID filter.
            version: Optional exact version filter.
            status: Optional status filter: SHIPPED or VOID.

        Returns:
            {"deliveries": [...]} sorted by delivery_id then version; each row carries the eleven wire
            fields plus exported_at (ISO 8601 UTC, or null for an unexported staging draft).
        """
        rows = []
        for did in sorted(self.config.harvest_lot_deliveries):
            for rec in self.config.harvest_lot_deliveries[did]:
                if delivery_id is not None and rec.delivery_id != delivery_id:
                    continue
                if harvest_lot_id is not None and rec.harvest_lot_id != harvest_lot_id:
                    continue
                if version is not None and rec.version != version:
                    continue
                if status is not None and rec.status != status:
                    continue
                row = _delivery_wire(rec)
                row["exported_at"] = rec.exported_at
                rows.append(row)
        rows.sort(key=lambda r: (r["delivery_id"], r["version"]))
        return {"deliveries": rows}


def decision_version_is_superseded(decision_rows: List[dict], decision: dict) -> bool:
    """True when a higher imported version of the same decision_id exists."""
    highest = _highest(decision_rows)
    if highest is None:
        return True
    return decision.get("version") != highest.get("version")


DATABASE_SCHEMA = [
    FarmLease,
    GrowingArea,
    Plot,
    HarvestLot,
    SeedOrder,
    SeedReceipt,
    SeedShipment,
    HarvestApplication,
    HarvestDecision,
    HarvestLotDelivery,
    HarvesterTag,
    MainModel,
]

TOOL_CLASS = MachipongoOysterFarm

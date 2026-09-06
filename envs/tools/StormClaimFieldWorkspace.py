"""StormClaimFieldWorkspace — single-claim property-inspection workspace.

Reproduces the public workflows a field adjuster touches for the Halvorsen
farmhouse claim CLM-2026-04172: ArcGIS parcel lookup, field photo/sketch/finding
capture, NOAA/SWDI storm verification, Xactimate-style estimating from the
regional price list MNWC8X_JUL26, contractor-quote reconciliation, reporting,
and deadline-bound submission.

All state lives in the Pydantic main model (StormClaimWorkspaceState) so that
``model_dump()`` captures the complete workspace.
"""

import math
import re
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
DEFAULT_PRICE_LIST = "MNWC8X_JUL26"
CLAIM_ID = "CLM-2026-04172"
DEFAULT_CLOCK = "2026-08-25T09:00:00-05:00"
DEFAULT_DEADLINE = "2026-08-26T17:00:00-05:00"
DEFAULT_LOSS_DATE = "2026-08-14"

ALLOWED_SURFACE_TYPES = {"roof_plane", "soffit", "interior_ceiling", "interior_wall"}
ALLOWED_PHOTO_COMPONENTS = {"roof", "soffit", "interior", "exterior", "other"}
ALLOWED_FINDING_COMPONENTS = {"roof", "soffit", "interior", "other"}
ALLOWED_DAMAGE_TYPES = {"hail_impact", "wind_uplift", "water_intrusion", "collateral"}
ALLOWED_SEVERITIES = {"minor", "moderate", "severe"}

CATEGORY_GROUP = {
    "RFG": "ROOF",
    "EXT": "SOFFIT",
    "SDG": "SOFFIT",
    "GUT": "GUTTERS",
    "DRW": "INTERIOR-WATER",
    "PNT": "INTERIOR-WATER",
    "WTR": "INTERIOR-WATER",
    "GNL": "ROOF",
}

CATEGORY_AGE_KEY = {
    "RFG": "roof_age_years",
    "EXT": "exterior_age_years",
    "SDG": "exterior_age_years",
    "GUT": "exterior_age_years",
    "DRW": "interior_age_years",
    "PNT": "interior_age_years",
    "WTR": "interior_age_years",
    "GNL": "roof_age_years",
}

CATEGORY_FROM_UNIT = {
    "SQ": "RFG",
    "SF": "EXT",
    "LF": "EXT",
    "EA": "EXT",
    "EA/DAY": "WTR",
    "LOAD": "GNL",
}


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in miles between two WGS84 points."""
    r = 3958.8
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return r * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _parse_iso_date(value, fallback: Optional[date] = None) -> Optional[date]:
    """Parse an ISO date/datetime string into a ``date`` (first 10 chars)."""
    if value is None:
        return fallback
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return fallback if fallback is not None else date.fromisoformat(DEFAULT_LOSS_DATE)


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------
class ParcelGeometry(BaseModel):
    """ArcGIS esriGeometryPolygon rings in WGS84."""
    rings: List[List[List[float]]] = Field(default=[], description="Polygon rings as [x, y] coordinate pairs")
    spatialReference: Dict[str, int] = Field(default={"wkid": 4326}, description="Spatial reference of the rings")


class Centroid(BaseModel):
    """Derived parcel centroid used for storm radius queries."""
    lat: float = Field(..., ge=-90, le=90, description="Centroid latitude (WGS84)")
    lon: float = Field(..., ge=-180, le=180, description="Centroid longitude (WGS84)")


class NWSContext(BaseModel):
    """NWS /points-style metadata derived from the parcel centroid."""
    cwa: str = Field(default="FGF", description="NWS county warning area")
    county_zone_url: str = Field(default="https://api.weather.gov/zones/county/MNC051", description="NWS county zone URL")
    time_zone: str = Field(default="America/Chicago", description="Local time zone at the parcel")


class EstimateOptions(BaseModel):
    """Policy math configuration used by estimate calculation."""
    price_list: str = Field(default=DEFAULT_PRICE_LIST, description="Active regional price list")
    tax_rate: float = Field(default=0.06875, ge=0, description="Sales-tax fraction (MN default)")
    include_oop: bool = Field(default=True, description="Whether overhead and profit can apply")
    deductible: float = Field(default=2500.0, ge=0, description="Policy deductible in dollars")
    roof_age_years: int = Field(default=15, ge=0, description="Roof component age at loss")
    exterior_age_years: int = Field(default=15, ge=0, description="Exterior component age at loss")
    interior_age_years: int = Field(default=10, ge=0, description="Interior component age at loss")
    policy_type: str = Field(default="rcv", description="rcv or acv settlement basis")


class Parcel(BaseModel):
    """County assessor parcel reference with polygon geometry and NWS context."""
    parcel_id: str = Field(..., description="Grant County PIN, e.g. 27-0114-000")
    owner_name: str = Field(default="", description="Assessor OWNER_NAME")
    property_address: str = Field(default="", description="Assessor PROPERTY_ADDRESS")
    property_zip: str = Field(default="", description="Assessor PROPERTY_ZIP")
    gis_acres: float = Field(default=0.0, ge=0, description="Assessor GIS_Acres")
    township: int = Field(default=0, ge=0, description="PLSS township")
    range: int = Field(default=0, ge=0, description="PLSS range")
    section: int = Field(default=0, ge=0, description="PLSS section")
    city_twp_name: str = Field(default="", description="City or township name")
    legal: str = Field(default="", description="Legal description from the assessor")
    geometry: ParcelGeometry = Field(default_factory=ParcelGeometry, description="Polygon geometry in WGS84")
    centroid: Centroid = Field(..., description="Derived parcel centroid")
    county_fips: str = Field(default="27051", description="County FIPS (Grant County, MN)")
    nws_context: NWSContext = Field(default_factory=NWSContext, description="NWS /points-style metadata")


class Photo(BaseModel):
    """Field photo documentation linked to findings and estimate line items."""
    photo_id: str = Field(..., description="Photo key, e.g. PH-0001")
    claim_id: str = Field(..., description="Owning claim")
    file_name: str = Field(..., description="Image file name")
    captured_at: str = Field(..., description="EXIF-style capture timestamp")
    latitude: float = Field(..., ge=-90, le=90, description="WGS84 latitude")
    longitude: float = Field(..., ge=-180, le=180, description="WGS84 longitude")
    bearing: int = Field(default=0, ge=0, le=359, description="Compass bearing of the shot")
    description: str = Field(..., description="Required field note")
    component: str = Field(..., description="roof, soffit, interior, exterior, or other")
    finding_id: Optional[str] = Field(default=None, description="Optional linked finding")
    line_item_id: Optional[str] = Field(default=None, description="Optional linked estimate line item")


class Surface(BaseModel):
    """Sketch surface whose measured dimensions drive automatic line-item quantities."""
    surface_id: str = Field(..., description="Sketch surface key, e.g. SF-001")
    claim_id: str = Field(..., description="Owning claim")
    surface_type: str = Field(..., description="roof_plane, soffit, interior_ceiling, or interior_wall")
    name: str = Field(..., description="Required surface label")
    length_ft: float = Field(..., gt=0, description="Measured length in feet")
    width_ft: float = Field(..., gt=0, description="Measured width in feet")
    area_sqft: float = Field(default=0.0, ge=0, description="Computed length x width")
    roof_pitch: str = Field(default="6/12", description="Rise/run for roof_plane")
    slope_factor: float = Field(default=1.0, ge=0, description="Computed slope factor")
    effective_sqft: float = Field(default=0.0, ge=0, description="Area x slope factor for roof_plane, else area")
    notes: str = Field(default="", description="Field notes")


class Finding(BaseModel):
    """Documented damage observation tied to a component and location."""
    finding_id: str = Field(..., description="Finding key, e.g. FD-001")
    claim_id: str = Field(..., description="Owning claim")
    component: str = Field(..., description="roof, soffit, interior, or other")
    location: str = Field(..., description="Required location description")
    damage_type: str = Field(..., description="hail_impact, wind_uplift, water_intrusion, or collateral")
    severity: str = Field(..., description="minor, moderate, or severe")
    evidence: str = Field(default="", description="Narrative evidence")
    test_square_hits: Optional[int] = Field(default=None, ge=0, le=100, description="Hits per roof test square")
    surface_id: Optional[str] = Field(default=None, description="Optional linked sketch surface")
    photo_ids: List[str] = Field(default=[], description="Linked photo identifiers")


class PriceListItem(BaseModel):
    """Regional Xactimate-style price-list reference."""
    selector_code: str = Field(..., description="Price-list key, e.g. RFG-RR-ARCHSHG-SQ")
    category: str = Field(..., description="Trade-group prefix")
    description: str = Field(..., description="Line-item description")
    unit: str = Field(..., description="Xactimate unit: SQ, SF, LF, EA, EA/DAY, or LOAD")
    unit_price: float = Field(..., ge=0, description="Regional unit price in dollars")
    life_years: Optional[int] = Field(default=None, ge=0, description="Useful life for ACV depreciation")
    waste_default: float = Field(default=0.0, ge=0, description="Default waste fraction for auto quantity")
    surface_source: Optional[str] = Field(default=None, description="roof_sq or sf auto-quantity source rule")
    price_list: str = Field(default=DEFAULT_PRICE_LIST, description="Owning price list")


class LineItem(BaseModel):
    """Unit of the Xactimate-style estimate."""
    line_item_id: str = Field(..., description="Line item key, e.g. LI-001")
    claim_id: str = Field(..., description="Owning claim")
    selector_code: str = Field(..., description="Price-list selector or custom quote description")
    description: str = Field(..., description="Required line description")
    category: str = Field(..., description="Trade-group category")
    unit: str = Field(..., description="Xactimate unit")
    quantity: float = Field(..., gt=0, description="Quantity in the line's unit")
    unit_price: float = Field(..., ge=0, description="Unit price")
    line_total: float = Field(default=0.0, ge=0, description="Computed quantity x unit_price")
    age_years: int = Field(default=0, ge=0, description="Component age at loss")
    depreciation_rate: float = Field(default=0.0, ge=0, le=1, description="Computed min(0.8, age / life)")
    depreciation: float = Field(default=0.0, ge=0, description="Computed line_total x depreciation_rate")
    taxable: bool = Field(default=True, description="Whether the line is taxable")
    group: str = Field(default="", description="Estimate grouping code")
    supplement: bool = Field(default=False, description="True when added via add_supplement_item")
    surface_id: Optional[str] = Field(default=None, description="Optional source sketch surface")
    photo_ids: List[str] = Field(default=[], description="Linked photo identifiers")
    notes: str = Field(default="", description="Scope justification")


class QuoteLine(BaseModel):
    """One line in the claimant's contractor bid."""
    quote_line_id: str = Field(..., description="Quote line key, e.g. QL-001")
    description: str = Field(..., description="Contractor line description")
    quantity: float = Field(..., gt=0, description="Bid quantity")
    unit: str = Field(..., description="Bid unit")
    unit_price: float = Field(..., gt=0, description="Bid unit price")
    total: float = Field(default=0.0, ge=0, description="Computed quantity x unit_price")
    supplemented: bool = Field(default=False, description="True when added to the estimate as a supplement")


class ContractorQuote(BaseModel):
    """Claimant contractor bid imported structurally for reconciliation."""
    quote_id: str = Field(..., description="Quote record key")
    claim_id: str = Field(..., description="Owning claim")
    contractor_name: str = Field(..., description="Contractor business name")
    quote_number: str = Field(..., description="Contractor quote number")
    quote_date: str = Field(..., description="Quote date")
    total_bid: float = Field(default=0.0, ge=0, description="Computed sum of quote line totals")
    line_items: List[QuoteLine] = Field(default=[], description="Quote lines in the bid")


class Reconciliation(BaseModel):
    """Line-by-line comparison result and supplement status."""
    reconciliation_id: str = Field(..., description="Reconciliation key, e.g. RC-001")
    claim_id: str = Field(..., description="Owning claim")
    estimate_rcv: float = Field(default=0.0, ge=0, description="Current estimate RCV")
    quote_total: float = Field(default=0.0, ge=0, description="Contractor bid total")
    difference: float = Field(default=0.0, description="quote_total - estimate_rcv")
    gap_pct: float = Field(default=0.0, description="difference / estimate_rcv")
    escalation_flag: bool = Field(default=False, description="True when gap_pct > 0.25")
    matched_lines: List[QuoteLine] = Field(default=[], description="Quote lines matched to estimate lines")
    missing_lines: List[QuoteLine] = Field(default=[], description="Quote lines with no estimate match")
    understated_lines: List[QuoteLine] = Field(default=[], description="Estimate total more than 10% below quote")
    overstated_lines: List[QuoteLine] = Field(default=[], description="Estimate total more than 10% above quote")
    status: str = Field(default="open", description="open, in_review, or complete")
    notes: str = Field(default="", description="Optional reconciliation notes")


class StormEvent(BaseModel):
    """NOAA/SWDI-style severe-weather record used to verify a qualifying storm."""
    event_id: str = Field(..., description="Event key, e.g. EVT-10452")
    source: str = Field(..., description="swdi_nx3hail, swdi_plsr, or storm_events")
    event_type: str = Field(..., description="NWS event type, e.g. Hail")
    begin_date_time: str = Field(..., description="Event begin in GMT")
    end_date_time: str = Field(..., description="Event end in GMT; may equal begin")
    magnitude: float = Field(..., ge=0, description="Hail size in inches or wind speed in knots")
    magnitude_type: str = Field(..., description="Hail Size or Wind Speed")
    state: str = Field(default="MN", description="Two-letter state")
    county: str = Field(..., description="County name")
    fips: str = Field(..., description="County FIPS")
    begin_lat: float = Field(..., ge=-90, le=90, description="Begin latitude, WGS84")
    begin_lon: float = Field(..., ge=-180, le=180, description="Begin longitude, WGS84")
    end_lat: float = Field(..., ge=-90, le=90, description="End latitude, WGS84")
    end_lon: float = Field(..., ge=-180, le=180, description="End longitude, WGS84")
    source_name: str = Field(..., description="Reporting source")
    qualifying: bool = Field(default=False, description="True when hail >= 1.00 in or wind >= 50 kt")


class ReportSection(BaseModel):
    """One rendered report section."""
    key: str = Field(..., description="Section key")
    content: str = Field(default="", description="Rendered section text")


class Report(BaseModel):
    """Generated deliverable: estimate report or reconciliation report."""
    report_id: str = Field(..., description="Report key, e.g. RPT-001")
    claim_id: str = Field(..., description="Owning claim")
    type: str = Field(..., description="estimate_report or reconciliation_report")
    generated_at: str = Field(..., description="ISO generation time")
    sections: List[ReportSection] = Field(default=[], description="Ordered report sections")
    content: str = Field(default="", description="Rendered report text")


class Claim(BaseModel):
    """The claim file; owns all workspace state, deadline, and lifecycle."""
    claim_id: str = Field(..., description="Claim number")
    policy_number: str = Field(..., description="HO-3 policy number")
    insured_name: str = Field(..., description="Named insured")
    property_address: str = Field(..., description="Property address")
    parcel_id: str = Field(..., description="Grant County PIN anchoring the claim")
    date_of_loss: str = Field(..., description="ISO date of loss")
    cause_of_loss: str = Field(default="hail/wind", description="Reported peril")
    deductible: float = Field(default=2500.0, ge=0, description="Policy deductible in dollars")
    policy_type: str = Field(default="rcv", description="rcv or acv settlement basis")
    adjuster_name: str = Field(default="A. Brooks", description="Field adjuster")
    status: str = Field(default="draft", description="draft, inspection, estimating, report_ready, or submitted")
    deadline: str = Field(default=DEFAULT_DEADLINE, description="Hard submission deadline")
    clock: str = Field(default=DEFAULT_CLOCK, description="Simulated workspace clock")
    estimate_options: EstimateOptions = Field(default_factory=EstimateOptions, description="Estimate math configuration")
    created_at: str = Field(default="", description="ISO creation timestamp")
    storm_verified: bool = Field(default=False, description="Result of the last verify_storm call")
    verification_event_ids: List[str] = Field(default=[], description="Event IDs returned by verify_storm")
    nearest_qualifying_event_id: Optional[str] = Field(default=None, description="Nearest qualifying event from verify_storm")


# ---------------------------------------------------------------------------
# Seed reference data
# ---------------------------------------------------------------------------
def _seed_parcels() -> Dict[str, Parcel]:
    """Seed Grant County assessor parcels (synthetic, schema-faithful)."""
    rows = [
        ("27-0114-000", "Halvorsen, Erik & Ingrid", "27564 Co Rd 14", "56311", 38.62, 127, 43, 14, "Barrett", 45.9135, -95.9045),
        ("27-0115-000", "Olson, Darla", "27590 Co Rd 14", "56311", 2.40, 127, 43, 14, "Barrett", 45.9090, -95.9030),
        ("27-0121-000", "Swenson, Paul", "27610 170th Ave", "56311", 5.10, 127, 43, 15, "Barrett", 45.9180, -95.9100),
        ("27-0086-000", "Lindgren Farm LLC", "26845 170th Ave", "56311", 160.00, 127, 43, 11, "Barrett", 45.9250, -95.8950),
        ("27-0094-000", "Nelson, Greta", "27022 Co Rd 9", "56311", 1.90, 127, 43, 14, "Barrett", 45.9070, -95.9120),
        ("12-0162-000", "", "31947 Co Rd 10", "56309", 0.0, 0, 0, 0, "Elbow Lake", 45.8500, -95.7500),
        ("12-0163-000", "", "31927 Co Rd 10", "56309", 0.0, 0, 0, 0, "Elbow Lake", 45.8510, -95.7480),
    ]
    parcels = {}
    for pid, owner, addr, zipcode, acres, twp, rng, sec, city, lat, lon in rows:
        rings = [
            [
                [lon - 0.0005, lat - 0.0005],
                [lon + 0.0005, lat - 0.0005],
                [lon + 0.0005, lat + 0.0005],
                [lon - 0.0005, lat + 0.0005],
                [lon - 0.0005, lat - 0.0005],
            ]
        ]
        parcels[pid] = Parcel(
            parcel_id=pid,
            owner_name=owner,
            property_address=addr,
            property_zip=zipcode,
            gis_acres=acres,
            township=twp,
            range=rng,
            section=sec,
            city_twp_name=city,
            legal=f"S{sec}, T{twp}N, R{rng}W" if sec else "",
            geometry=ParcelGeometry(rings=rings),
            centroid=Centroid(lat=lat, lon=lon),
            county_fips="27051",
            nws_context=NWSContext(
                cwa="FGF",
                county_zone_url="https://api.weather.gov/zones/county/MNC051",
                time_zone="America/Chicago",
            ),
        )
    return parcels


def _seed_price_list() -> Dict[str, PriceListItem]:
    """Seed the regional price list MNWC8X_JUL26 (synthetic but structurally faithful)."""
    rows = [
        # selector_code, category, description, unit, unit_price, life_years, waste, surface_source
        ("RFG-RR-ARCHSHG-SQ", "RFG", "R&R composition shingles, architectural (30 yr)", "SQ", 525.00, 30, 0.10, "roof_sq"),
        ("RFG-RM-ADDLYR-SQ", "RFG", "Remove composition shingles, additional layer", "SQ", 65.00, None, None, None),
        ("RFG-RR-SYNTHUND-SQ", "RFG", "R&R synthetic underlayment", "SQ", 75.00, 30, 0.05, "roof_sq"),
        ("RFG-RR-ICEWATERSH-SQ", "RFG", "R&R ice and water shield", "SQ", 110.00, 30, 0.05, "roof_sq"),
        ("RFG-RR-DRIPEDGE-LF", "RFG", "R&R drip edge (aluminum)", "LF", 2.20, 30, None, None),
        ("RFG-RR-STEPFLASH-EA", "RFG", "R&R step flashing", "EA", 12.50, 30, None, None),
        ("RFG-RR-PIPEJACK-EA", "RFG", "R&R pipe jack/flashing", "EA", 35.00, 30, None, None),
        ("RFG-RR-RIDGEVENT-LF", "RFG", "R&R ridge vent", "LF", 3.75, 30, None, None),
        ("RFG-RR-HIPRIDGECAP-LF", "RFG", "R&R hip and ridge cap shingles", "LF", 3.25, 30, 0.10, None),
        ("RFG-RR-VALLEYMETAL-LF", "RFG", "R&R valley metal", "LF", 4.50, 30, None, None),
        ("RFG-RR-STARTER-LF", "RFG", "R&R starter strip", "LF", 1.85, 30, None, None),
        ("RFG-ADJ-STEEP-SQ", "RFG", "Additional charge, steep roof (7/12-9/12)", "SQ", 55.00, None, None, None),
        ("RFG-RR-DECKING-SF", "RFG", "R&R wood decking (1/2\" CDX plywood)", "SF", 3.95, 30, 0.10, "sf"),
        ("RFG-DEBRIS-LOAD", "GNL", "Roof debris haul-off", "LOAD", 275.00, None, None, None),
        ("EXT-RR-SOFFIT-SF", "EXT", "R&R soffit (vinyl/aluminum)", "SF", 6.50, 25, 0.05, "sf"),
        ("EXT-RR-FASCIA-LF", "EXT", "R&R fascia (aluminum)", "LF", 8.75, 25, None, None),
        ("GUT-RR-GUTTER-LF", "GUT", "R&R aluminum seamless gutters (5\")", "LF", 7.50, 25, None, None),
        ("GUT-RR-DOWNSPOUT-LF", "GUT", "R&R aluminum downspouts", "LF", 5.50, 25, None, None),
        ("DRW-RR-DRYWALL-SF", "DRW", "R&R drywall 1/2\" (hang only)", "SF", 4.60, 25, 0.10, "sf"),
        ("DRW-FINISH-SF", "DRW", "Drywall tape, mud, finish (level 4)", "SF", 2.40, 25, None, "sf"),
        ("PNT-INT-2COAT-SF", "PNT", "Interior paint, 2 coats", "SF", 1.85, 15, None, "sf"),
        ("PNT-TRIM-BASE-LF", "PNT", "R&R baseboard (paint grade)", "LF", 4.25, 20, None, None),
        ("WTR-EXTRACTION-SF", "WTR", "Water extraction (standing water)", "SF", 0.55, None, None, "sf"),
        ("WTR-DEHUM-EADAY", "WTR", "Dehumidifier setup & monitoring", "EA/DAY", 85.00, None, None, None),
        ("WTR-AIRMOVER-EADAY", "WTR", "Air mover setup & monitoring", "EA/DAY", 45.00, None, None, None),
        ("WTR-MOISTURE-EA", "WTR", "Moisture readings/monitoring", "EA", 65.00, None, None, None),
        ("WTR-ANTIMICROB-SF", "WTR", "Antimicrobial treatment", "SF", 0.35, None, None, "sf"),
    ]
    items = {}
    for code, cat, desc, unit, price, life, waste, source in rows:
        items[code] = PriceListItem(
            selector_code=code,
            category=cat,
            description=desc,
            unit=unit,
            unit_price=price,
            life_years=life,
            waste_default=waste if waste is not None else 0.0,
            surface_source=source,
            price_list=DEFAULT_PRICE_LIST,
        )
    return items


def _seed_storm_events() -> Dict[str, StormEvent]:
    """Seed NOAA/SWDI-style severe-weather records."""
    events = [
        StormEvent(
            event_id="EVT-10452", source="swdi_nx3hail", event_type="Hail",
            begin_date_time="2026-08-14T19:40:00Z", end_date_time="2026-08-14T19:40:00Z",
            magnitude=1.75, magnitude_type="Hail Size", state="MN", county="Grant", fips="27051",
            begin_lat=45.913, begin_lon=-95.905, end_lat=45.913, end_lon=-95.905,
            source_name="Trained Spotter", qualifying=True,
        ),
        StormEvent(
            event_id="EVT-10453", source="swdi_plsr", event_type="Thunderstorm Wind",
            begin_date_time="2026-08-14T19:52:00Z", end_date_time="2026-08-14T19:52:00Z",
            magnitude=58.0, magnitude_type="Wind Speed", state="MN", county="Grant", fips="27051",
            begin_lat=45.910, begin_lon=-95.900, end_lat=45.910, end_lon=-95.900,
            source_name="Emergency Mgr", qualifying=True,
        ),
        StormEvent(
            event_id="EVT-10401", source="swdi_plsr", event_type="Hail",
            begin_date_time="2026-08-02T21:05:00Z", end_date_time="2026-08-02T21:05:00Z",
            magnitude=0.75, magnitude_type="Hail Size", state="MN", county="Grant", fips="27051",
            begin_lat=45.920, begin_lon=-95.880, end_lat=45.920, end_lon=-95.880,
            source_name="Public", qualifying=False,
        ),
    ]
    return {ev.event_id: ev for ev in events}


class StormClaimWorkspaceState(BaseModel):
    """Top-level workspace model holding the complete environment state."""
    claims: Dict[str, Claim] = Field(default={}, description="Claims keyed by claim id")
    parcels: Dict[str, Parcel] = Field(default_factory=_seed_parcels, description="Parcel service records keyed by PIN")
    price_list: Dict[str, PriceListItem] = Field(default_factory=_seed_price_list, description="Regional price list keyed by selector code")
    storm_events: Dict[str, StormEvent] = Field(default_factory=_seed_storm_events, description="NOAA/SWDI storm records keyed by event id")
    photos: Dict[str, Photo] = Field(default={}, description="Field photos keyed by photo id")
    surfaces: Dict[str, Surface] = Field(default={}, description="Sketch surfaces keyed by surface id")
    findings: Dict[str, Finding] = Field(default={}, description="Loss-scope findings keyed by finding id")
    line_items: Dict[str, LineItem] = Field(default={}, description="Estimate line items keyed by line item id")
    contractor_quotes: Dict[str, ContractorQuote] = Field(default={}, description="Imported contractor quotes keyed by quote id")
    reconciliations: Dict[str, Reconciliation] = Field(default={}, description="Reconciliation results keyed by reconciliation id")
    reports: Dict[str, Report] = Field(default={}, description="Generated reports keyed by report id")
    photo_counter: int = Field(default=0, ge=0, description="Deterministic photo id counter")
    surface_counter: int = Field(default=0, ge=0, description="Deterministic surface id counter")
    finding_counter: int = Field(default=0, ge=0, description="Deterministic finding id counter")
    line_item_counter: int = Field(default=0, ge=0, description="Deterministic line item id counter")
    quote_counter: int = Field(default=0, ge=0, description="Deterministic quote id counter")
    quote_line_counter: int = Field(default=0, ge=0, description="Deterministic quote line id counter")
    reconciliation_counter: int = Field(default=0, ge=0, description="Deterministic reconciliation id counter")
    report_counter: int = Field(default=0, ge=0, description="Deterministic report id counter")
    estimate_counter: int = Field(default=0, ge=0, description="Deterministic estimate id counter")


DATABASE_SCHEMA = [
    ParcelGeometry,
    Centroid,
    NWSContext,
    EstimateOptions,
    Parcel,
    Photo,
    Surface,
    Finding,
    PriceListItem,
    LineItem,
    QuoteLine,
    ContractorQuote,
    Reconciliation,
    StormEvent,
    ReportSection,
    Report,
    Claim,
    StormClaimWorkspaceState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class StormClaimFieldWorkspace:
    """Single-claim property-inspection workspace for CLM-2026-04172."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = StormClaimWorkspaceState(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------
    def _advance_clock(self, claim: Claim, minutes: int) -> None:
        """Advance a claim's simulated clock by ``minutes``."""
        claim.clock = (datetime.fromisoformat(claim.clock) + timedelta(minutes=minutes)).isoformat()

    def _peek_clock(self, claim: Claim, minutes: int) -> str:
        """Compute the clock ``minutes`` from now without mutating state."""
        return (datetime.fromisoformat(claim.clock) + timedelta(minutes=minutes)).isoformat()

    def _slope_factor(self, pitch: str) -> float:
        """Compute the roof slope factor sqrt(rise^2 + run^2) / run."""
        m = re.match(r"^(\d+)/(\d+)$", (pitch or "6/12").strip())
        if not m:
            m = re.match(r"^(\d+)/(\d+)$", "6/12")
        rise = int(m.group(1))
        run = int(m.group(2))
        if run <= 0:
            return 1.0
        return round(math.sqrt(rise * rise + run * run) / run, 3)

    def _age_for_category(self, claim: Claim, category: str) -> int:
        """Default component age from estimate options by trade category."""
        key = CATEGORY_AGE_KEY.get(category, "roof_age_years")
        return getattr(claim.estimate_options, key)

    def _life_years_for(self, line_item: LineItem) -> Optional[int]:
        """Look up the price-list useful life for a line item's selector."""
        item = self.config.price_list.get(line_item.selector_code)
        if item is not None and item.life_years is not None:
            return item.life_years
        return None

    def _normalize(self, text: str) -> str:
        """Normalize a description for deterministic fuzzy matching."""
        s = (text or "").lower()
        s = re.sub(r"[^a-z0-9 ]", " ", s)
        tokens = s.split()
        stems = []
        for tok in tokens:
            t = tok
            if len(t) > 4:
                for suffix in ("ing", "es", "s"):
                    if t.endswith(suffix):
                        t = t[: -len(suffix)]
                        break
            stems.append(t)
        return " ".join(stems)

    def _token_overlap(self, a: str, b: str) -> int:
        """Count shared normalized tokens between two strings."""
        return len(set(a.split()) & set(b.split()))

    def _match_price_item(self, description: str) -> Optional[PriceListItem]:
        """Best price-list item by token overlap, or None."""
        qn = self._normalize(description)
        qtokens = set(qn.split())
        best = None
        best_score = 0
        for item in sorted(self.config.price_list.values(), key=lambda i: i.selector_code):
            score = len(qtokens & set(self._normalize(item.description).split()))
            if score > best_score:
                best = item
                best_score = score
        return best if best_score > 0 else None

    def _price_list_meta(self, price_list: str) -> Optional[dict]:
        """Return metadata for a known price list, or None."""
        if price_list != DEFAULT_PRICE_LIST:
            return None
        region = price_list.split("_")[0]
        suffix = price_list.split("_")[1]
        month_map = {
            "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
            "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
        }
        month = month_map.get(suffix[:3].upper(), 7)
        year = 2000 + int(suffix[3:])
        return {"region": region, "effective_date": f"{year:04d}-{month:02d}-26"}

    def _query_storm(self, claim: Optional[Claim], parcel: Optional[Parcel], date_from: Optional[str],
                     date_to: Optional[str], radius_mi: float, event_types: List[str]):
        """Query seeded SWDI-style records; returns (events, qualifying, nearest)."""
        dfrom = _parse_iso_date(date_from)
        dto = _parse_iso_date(date_to)
        centroid = parcel.centroid
        found = []
        for ev in sorted(self.config.storm_events.values(), key=lambda e: e.event_id):
            if ev.event_type not in event_types:
                continue
            ed = _parse_iso_date(ev.begin_date_time)
            if dfrom is not None and ed < dfrom:
                continue
            if dto is not None and ed > dto:
                continue
            dist = _haversine_miles(centroid.lat, centroid.lon, ev.begin_lat, ev.begin_lon)
            if dist > radius_mi:
                continue
            qualifying = (ev.magnitude_type == "Hail Size" and ev.magnitude >= 1.00) or (
                ev.magnitude_type == "Wind Speed" and ev.magnitude >= 50
            )
            found.append((ev, dist, qualifying))
        found.sort(key=lambda t: (-t[0].magnitude, t[0].event_id))
        events = [t[0] for t in found]
        qualifying = any(t[2] for t in found)
        qualifying_events = [t for t in found if t[2]]
        nearest = min(qualifying_events, key=lambda t: (t[1], t[0].event_id))[0] if qualifying_events else None
        return events, qualifying, nearest

    def _event_payload(self, ev: StormEvent) -> dict:
        """Full storm-event payload with recomputed qualifying flag."""
        d = ev.model_dump()
        d["qualifying"] = (ev.magnitude_type == "Hail Size" and ev.magnitude >= 1.00) or (
            ev.magnitude_type == "Wind Speed" and ev.magnitude >= 50
        )
        return d

    def _nearest_payload(self, ev: StormEvent) -> dict:
        """Subset payload for the nearest qualifying event."""
        return {
            "event_id": ev.event_id,
            "event_type": ev.event_type,
            "begin_date_time": ev.begin_date_time,
            "magnitude": ev.magnitude,
            "magnitude_type": ev.magnitude_type,
            "county": ev.county,
            "fips": ev.fips,
            "begin_lat": ev.begin_lat,
            "begin_lon": ev.begin_lon,
            "source_name": ev.source_name,
        }

    def _estimate_math(self, claim: Claim) -> dict:
        """Compute official estimate totals from active line items and options."""
        items = sorted(
            [li for li in self.config.line_items.values() if li.claim_id == claim.claim_id],
            key=lambda li: li.line_item_id,
        )
        opts = claim.estimate_options
        line_details = []
        subtotal = 0.0
        dep_total = 0.0
        for li in items:
            line_total = round(li.quantity * li.unit_price, 2)
            life = self._life_years_for(li)
            if life:
                rate = round(min(0.8, li.age_years / life), 4)
            else:
                rate = 0.0
            dep = round(line_total * rate, 2)
            subtotal = round(subtotal + line_total, 2)
            dep_total = round(dep_total + dep, 2)
            line_details.append({
                "line_item_id": li.line_item_id,
                "selector_code": li.selector_code,
                "description": li.description,
                "unit": li.unit,
                "quantity": li.quantity,
                "unit_price": li.unit_price,
                "line_total": line_total,
                "age_years": li.age_years,
                "life_years": life,
                "depreciation_rate": rate,
                "depreciation": dep,
                "group": li.group,
                "supplement": li.supplement,
            })
        categories = sorted({li.category for li in items})
        oop_eligible = bool(opts.include_oop and len(categories) >= 3)
        oandp = round(subtotal * 0.20, 2) if oop_eligible else 0.0
        tax = round(subtotal * opts.tax_rate, 2)
        rcv = round(subtotal + oandp + tax, 2)
        acv = round(rcv - dep_total, 2)
        net_acv = round(max(0.0, acv - claim.deductible), 2)
        return {
            "items": items,
            "line_details": line_details,
            "subtotal": subtotal,
            "categories": categories,
            "oop_eligible": oop_eligible,
            "oandp": oandp,
            "tax": tax,
            "rcv": rcv,
            "depreciation": dep_total,
            "acv": acv,
            "net_acv": net_acv,
            "recoverable_depreciation": dep_total,
        }

    def _storm_verification(self, claim: Claim):
        """Return (verified, nearest_event) using stored or default query results."""
        if claim.verification_event_ids:
            if claim.storm_verified and claim.nearest_qualifying_event_id:
                ev = self.config.storm_events.get(claim.nearest_qualifying_event_id)
                return claim.storm_verified, ev
            return claim.storm_verified, None
        parcel = self.config.parcels.get(claim.parcel_id)
        date_from = (_parse_iso_date(claim.date_of_loss) - timedelta(days=3)).isoformat()
        date_to = (_parse_iso_date(claim.date_of_loss) + timedelta(days=3)).isoformat()
        try:
            events, qualifying, nearest = self._query_storm(
                claim, parcel, date_from, date_to, 10.0, ["Hail", "Thunderstorm Wind"]
            )
        except Exception:
            events, qualifying, nearest = [], False, None
        return qualifying, nearest

    def _photo_warnings(self, claim: Claim) -> List[str]:
        """Line items with no linked photo (report coverage warnings)."""
        warnings = []
        items = sorted(
            [li for li in self.config.line_items.values() if li.claim_id == claim.claim_id],
            key=lambda li: li.line_item_id,
        )
        for li in items:
            linked = set(li.photo_ids)
            for p in self.config.photos.values():
                if p.claim_id == claim.claim_id and p.line_item_id == li.line_item_id:
                    linked.add(p.photo_id)
            if not linked:
                warnings.append(li.line_item_id)
        return warnings

    def _latest_quote(self, claim_id: str) -> Optional[ContractorQuote]:
        quotes = [q for q in self.config.contractor_quotes.values() if q.claim_id == claim_id]
        return max(quotes, key=lambda q: q.quote_id) if quotes else None

    def _latest_reconciliation(self, claim_id: str) -> Optional[Reconciliation]:
        recs = [r for r in self.config.reconciliations.values() if r.claim_id == claim_id]
        return max(recs, key=lambda r: r.reconciliation_id) if recs else None

    def _format_duration(self, delta: timedelta) -> str:
        days = delta.days
        hours = delta.seconds // 3600
        minutes = (delta.seconds % 3600) // 60
        return f"{days}d {hours:02d}h {minutes:02d}m"

    # ------------------------------------------------------------------
    # Setup & discovery
    # ------------------------------------------------------------------
    @tool
    def create_claim(self, policy_number: str, insured_name: str, property_address: str,
                     parcel_id: str, date_of_loss: str, cause_of_loss: str = "hail/wind",
                     deductible: float = 2500.0, deadline: str = DEFAULT_DEADLINE) -> dict:
        """Start the single-claim workspace after validating the parcel exists.

        Args:
            policy_number: HO-3 policy number.
            insured_name: Named insured.
            property_address: Property address.
            parcel_id: Grant County PIN anchoring the claim.
            date_of_loss: ISO date of loss.
            cause_of_loss: Reported peril (default hail/wind).
            deductible: Policy deductible in dollars.
            deadline: Submission deadline.

        Returns:
            The created Claim.
        """
        if parcel_id not in self.config.parcels:
            return {"error": "PARCEL_NOT_FOUND"}
        if self.config.claims:
            return {"error": "DUPLICATE_CLAIM"}
        clock = DEFAULT_CLOCK
        claim = Claim(
            claim_id=CLAIM_ID,
            policy_number=policy_number,
            insured_name=insured_name,
            property_address=property_address,
            parcel_id=parcel_id,
            date_of_loss=date_of_loss,
            cause_of_loss=cause_of_loss,
            deductible=deductible,
            policy_type="rcv",
            adjuster_name="A. Brooks",
            status="draft",
            deadline=deadline,
            clock=clock,
            created_at=clock,
            estimate_options=EstimateOptions(deductible=deductible),
        )
        self.config.claims[claim.claim_id] = claim
        return claim.model_dump()

    @tool
    def search_parcels(self, address: Optional[str] = None, owner: Optional[str] = None,
                       pin: Optional[str] = None, county: str = "Grant County, MN",
                       max_results: int = 10) -> dict:
        """Locate parcels on the county GIS service by address, owner, or PIN.

        Args:
            address: Address fragment to match.
            owner: Owner name fragment to match.
            pin: Parcel PIN to match.
            county: County filter.
            max_results: Maximum parcel summaries to return.

        Returns:
            An ArcGIS FeatureServer query-shaped parcel summary response.
        """
        if county.lower() != "grant county, mn":
            return {
                "displayFieldName": "PINNODASH",
                "fieldAliases": {
                    "PARCELID": "Parcel ID",
                    "PINNODASH": "Parcel ID",
                    "OWNER_NAME": "Owner Name",
                    "PROPERTY_ADDRESS": "Property Address",
                    "PROPERTY_ZIP": "Property Zip Code",
                    "GIS_Acres": "GIS Acres",
                },
                "fields": [
                    {"name": "PARCELID", "type": "esriFieldTypeString", "alias": "Parcel ID", "length": 50},
                    {"name": "OWNER_NAME", "type": "esriFieldTypeString", "alias": "Owner Name", "length": 255},
                    {"name": "GIS_Acres", "type": "esriFieldTypeDouble", "alias": "GIS Acres"},
                ],
                "features": [],
                "exceededTransferLimit": False,
            }
        matches = []
        for p in sorted(self.config.parcels.values(), key=lambda p: p.parcel_id):
            if address and address.lower() not in p.property_address.lower():
                continue
            if owner and owner.lower() not in p.owner_name.lower():
                continue
            if pin:
                pin_norm = pin.lower().replace("-", "")
                if pin_norm not in p.parcel_id.lower().replace("-", ""):
                    continue
            matches.append(p)
        exceeded = len(matches) > max_results
        limited = matches[:max_results] if max_results >= 0 else matches
        features = [{
            "attributes": {
                "PARCELID": p.parcel_id,
                "PINNODASH": p.parcel_id.replace("-", ""),
                "OWNER_NAME": p.owner_name,
                "PROPERTY_ADDRESS": p.property_address,
                "PROPERTY_ZIP": p.property_zip,
                "GIS_Acres": p.gis_acres,
            }
        } for p in limited]
        return {
            "displayFieldName": "PINNODASH",
            "fieldAliases": {
                "PARCELID": "Parcel ID",
                "PINNODASH": "Parcel ID",
                "OWNER_NAME": "Owner Name",
                "PROPERTY_ADDRESS": "Property Address",
                "PROPERTY_ZIP": "Property Zip Code",
                "GIS_Acres": "GIS Acres",
            },
            "fields": [
                {"name": "PARCELID", "type": "esriFieldTypeString", "alias": "Parcel ID", "length": 50},
                {"name": "OWNER_NAME", "type": "esriFieldTypeString", "alias": "Owner Name", "length": 255},
                {"name": "GIS_Acres", "type": "esriFieldTypeDouble", "alias": "GIS Acres"},
            ],
            "features": features,
            "exceededTransferLimit": exceeded,
        }

    @tool
    def get_parcel(self, parcel_id: str) -> dict:
        """Return the full parcel record with geometry, centroid, and NWS context.

        Args:
            parcel_id: Grant County PIN to retrieve.

        Returns:
            The full Parcel record.
        """
        p = self.config.parcels.get(parcel_id)
        if p is None:
            return {"error": "PARCEL_NOT_FOUND"}
        return p.model_dump()

    @tool
    def verify_storm(self, claim_id: str, parcel_id: Optional[str] = None,
                     date_from: Optional[str] = None, date_to: Optional[str] = None,
                     radius_mi: float = 10.0, event_types: Optional[list] = None) -> dict:
        """Verify a qualifying NOAA/SWDI storm event near the parcel.

        Args:
            claim_id: Claim whose parcel and date window are used.
            parcel_id: Parcel to center the radius query.
            date_from: Start of verification window.
            date_to: End of verification window.
            radius_mi: Search radius in miles (0, 15].
            event_types: Storm event types to include.

        Returns:
            A verification result with qualifying flag, events, and nearest qualifying event.
        """
        if radius_mi <= 0 or radius_mi > 15:
            return {"error": "INVALID_RADIUS"}
        claim = self.config.claims.get(claim_id) if claim_id else None
        if claim_id and claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        pid = parcel_id if parcel_id is not None else (claim.parcel_id if claim else None)
        if pid is None:
            return {"error": "PARCEL_NOT_FOUND"}
        parcel = self.config.parcels.get(pid)
        if parcel is None:
            return {"error": "PARCEL_NOT_FOUND"}
        types = list(event_types) if event_types else ["Hail", "Thunderstorm Wind"]
        if claim is not None:
            if date_from is None:
                date_from = (_parse_iso_date(claim.date_of_loss) - timedelta(days=3)).isoformat()
            if date_to is None:
                date_to = (_parse_iso_date(claim.date_of_loss) + timedelta(days=3)).isoformat()
        events, qualifying, nearest = self._query_storm(claim, parcel, date_from, date_to, radius_mi, types)
        if not events:
            return {"error": "NO_STORM_DATA"}
        if claim is not None:
            claim.storm_verified = qualifying
            claim.verification_event_ids = [e.event_id for e in events]
            claim.nearest_qualifying_event_id = nearest.event_id if nearest is not None else None
        return {
            "qualifying": qualifying,
            "nearest_qualifying": self._nearest_payload(nearest) if nearest is not None else None,
            "events": [self._event_payload(e) for e in events],
        }

    # ------------------------------------------------------------------
    # Field capture
    # ------------------------------------------------------------------
    @tool
    def capture_photo(self, claim_id: str, file_name: str, description: str,
                      captured_at: Optional[str] = None, latitude: Optional[float] = None,
                      longitude: Optional[float] = None, bearing: int = 0,
                      component: str = "", finding_id: Optional[str] = None,
                      line_item_id: Optional[str] = None) -> dict:
        """Record a field photo with timestamp, GPS, bearing, and optional links.

        Args:
            claim_id: Owning claim.
            file_name: Image file name.
            description: Required photo description.
            captured_at: EXIF-style capture time; defaults to the workspace clock.
            latitude: WGS84 latitude; defaults to the parcel centroid.
            longitude: WGS84 longitude; defaults to the parcel centroid.
            bearing: Compass bearing, 0-359.
            component: roof, soffit, interior, exterior, or other.
            finding_id: Optional finding link.
            line_item_id: Optional estimate line-item link.

        Returns:
            The created Photo.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        if component not in ALLOWED_PHOTO_COMPONENTS:
            return {"error": "INVALID_COMPONENT"}
        ts = captured_at if captured_at is not None else self._peek_clock(claim, 20)
        if str(ts)[:10] < str(claim.date_of_loss)[:10]:
            return {"error": "DATE_BEFORE_LOSS"}
        parcel = self.config.parcels.get(claim.parcel_id)
        lat = latitude if latitude is not None else parcel.centroid.lat
        lon = longitude if longitude is not None else parcel.centroid.lon
        lat = max(-90.0, min(90.0, lat))
        lon = max(-180.0, min(180.0, lon))
        bearing = int(bearing) % 360
        self.config.photo_counter += 1
        photo = Photo(
            photo_id=f"PH-{self.config.photo_counter:04d}",
            claim_id=claim_id,
            file_name=file_name,
            captured_at=ts,
            latitude=lat,
            longitude=lon,
            bearing=bearing,
            description=description,
            component=component,
            finding_id=finding_id,
            line_item_id=line_item_id,
        )
        self.config.photos[photo.photo_id] = photo
        if claim.status == "draft":
            claim.status = "inspection"
        self._advance_clock(claim, 20)
        return photo.model_dump()

    @tool
    def add_surface(self, claim_id: str, surface_type: str, name: str,
                    length_ft: float, width_ft: float, roof_pitch: str = "6/12",
                    notes: Optional[str] = None) -> dict:
        """Capture a sketch surface with computed area and slope factor.

        Args:
            claim_id: Owning claim.
            surface_type: roof_plane, soffit, interior_ceiling, or interior_wall.
            name: Required surface label.
            length_ft: Measured length in feet, > 0.
            width_ft: Measured width in feet, > 0.
            roof_pitch: Rise/run for roof_plane.
            notes: Field notes.

        Returns:
            The created Surface.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        if surface_type not in ALLOWED_SURFACE_TYPES:
            return {"error": "INVALID_SURFACE_TYPE"}
        if length_ft is None or width_ft is None or length_ft <= 0 or width_ft <= 0:
            return {"error": "INVALID_DIMENSION"}
        area = round(length_ft * width_ft, 2)
        if surface_type == "roof_plane":
            slope = self._slope_factor(roof_pitch)
            effective = round(area * slope, 3)
        else:
            slope = 1.0
            effective = round(area, 3)
        self.config.surface_counter += 1
        surface = Surface(
            surface_id=f"SF-{self.config.surface_counter:03d}",
            claim_id=claim_id,
            surface_type=surface_type,
            name=name,
            length_ft=length_ft,
            width_ft=width_ft,
            area_sqft=area,
            roof_pitch=roof_pitch if surface_type == "roof_plane" else "6/12",
            slope_factor=slope,
            effective_sqft=effective,
            notes=notes or "",
        )
        self.config.surfaces[surface.surface_id] = surface
        if claim.status == "draft":
            claim.status = "inspection"
        self._advance_clock(claim, 20)
        return surface.model_dump()

    @tool
    def update_surface(self, surface_id: str, length_ft: Optional[float] = None,
                       width_ft: Optional[float] = None, roof_pitch: Optional[str] = None,
                       name: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Correct a sketch surface and recompute derived areas.

        Args:
            surface_id: Surface to update.
            length_ft: New measured length; null leaves unchanged.
            width_ft: New measured width; null leaves unchanged.
            roof_pitch: New roof pitch; null leaves unchanged.
            name: New surface name.
            notes: New field notes.

        Returns:
            The updated Surface.
        """
        surface = self.config.surfaces.get(surface_id)
        if surface is None:
            return {"error": "SURFACE_NOT_FOUND"}
        if length_ft is not None:
            if length_ft <= 0:
                return {"error": "INVALID_DIMENSION"}
            surface.length_ft = length_ft
        if width_ft is not None:
            if width_ft <= 0:
                return {"error": "INVALID_DIMENSION"}
            surface.width_ft = width_ft
        if roof_pitch is not None:
            surface.roof_pitch = roof_pitch
        if name is not None:
            surface.name = name
        if notes is not None:
            surface.notes = notes
        surface.area_sqft = round(surface.length_ft * surface.width_ft, 2)
        if surface.surface_type == "roof_plane":
            surface.slope_factor = self._slope_factor(surface.roof_pitch)
            surface.effective_sqft = round(surface.area_sqft * surface.slope_factor, 3)
        else:
            surface.slope_factor = 1.0
            surface.effective_sqft = round(surface.area_sqft, 3)
        claim = self.config.claims.get(surface.claim_id)
        if claim is not None:
            self._advance_clock(claim, 20)
        return surface.model_dump()

    @tool
    def add_finding(self, claim_id: str, component: str, location: str,
                    damage_type: str, severity: str, evidence: Optional[str] = None,
                    test_square_hits: Optional[int] = None, surface_id: Optional[str] = None,
                    photo_ids: Optional[list] = None) -> dict:
        """Record a loss-scope finding tied to a component and location.

        Args:
            claim_id: Owning claim.
            component: roof, soffit, interior, or other.
            location: Required location description.
            damage_type: hail_impact, wind_uplift, water_intrusion, or collateral.
            severity: minor, moderate, or severe.
            evidence: Narrative evidence.
            test_square_hits: Optional hits per roof test square.
            surface_id: Optional linked sketch surface.
            photo_ids: Optional linked photo identifiers.

        Returns:
            The created Finding.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        if component not in ALLOWED_FINDING_COMPONENTS:
            return {"error": "INVALID_COMPONENT"}
        if damage_type not in ALLOWED_DAMAGE_TYPES:
            return {"error": "INVALID_DAMAGE_TYPE"}
        if severity not in ALLOWED_SEVERITIES:
            return {"error": "INVALID_SEVERITY"}
        if test_square_hits is not None and not (0 <= test_square_hits <= 100):
            return {"error": "INVALID_TEST_SQUARE_HITS"}
        self.config.finding_counter += 1
        finding = Finding(
            finding_id=f"FD-{self.config.finding_counter:03d}",
            claim_id=claim_id,
            component=component,
            location=location,
            damage_type=damage_type,
            severity=severity,
            evidence=evidence or "",
            test_square_hits=test_square_hits,
            surface_id=surface_id,
            photo_ids=list(photo_ids) if photo_ids else [],
        )
        self.config.findings[finding.finding_id] = finding
        if claim.status == "draft":
            claim.status = "inspection"
        self._advance_clock(claim, 20)
        return finding.model_dump()

    @tool
    def update_finding(self, finding_id: str, component: Optional[str] = None,
                       location: Optional[str] = None, damage_type: Optional[str] = None,
                       severity: Optional[str] = None, evidence: Optional[str] = None,
                       test_square_hits: Optional[int] = None, surface_id: Optional[str] = None,
                       photo_ids: Optional[list] = None) -> dict:
        """Correct a recorded finding.

        Args:
            finding_id: Finding to update.
            component: New component.
            location: New location.
            damage_type: New damage type.
            severity: New severity.
            evidence: New narrative evidence.
            test_square_hits: New test-square hits.
            surface_id: New surface link.
            photo_ids: New photo link list.

        Returns:
            The updated Finding.
        """
        finding = self.config.findings.get(finding_id)
        if finding is None:
            return {"error": "FINDING_NOT_FOUND"}
        if component is not None:
            if component not in ALLOWED_FINDING_COMPONENTS:
                return {"error": "INVALID_COMPONENT"}
            finding.component = component
        if location is not None:
            finding.location = location
        if damage_type is not None:
            if damage_type not in ALLOWED_DAMAGE_TYPES:
                return {"error": "INVALID_DAMAGE_TYPE"}
            finding.damage_type = damage_type
        if severity is not None:
            if severity not in ALLOWED_SEVERITIES:
                return {"error": "INVALID_SEVERITY"}
            finding.severity = severity
        if evidence is not None:
            finding.evidence = evidence
        if test_square_hits is not None:
            if not (0 <= test_square_hits <= 100):
                return {"error": "INVALID_TEST_SQUARE_HITS"}
            finding.test_square_hits = test_square_hits
        if surface_id is not None:
            finding.surface_id = surface_id
        if photo_ids is not None:
            finding.photo_ids = list(photo_ids)
        claim = self.config.claims.get(finding.claim_id)
        if claim is not None:
            self._advance_clock(claim, 20)
        return finding.model_dump()

    @tool
    def list_surfaces(self, claim_id: str) -> dict:
        """Verify the sketch surfaces captured for a claim.

        Args:
            claim_id: Owning claim.

        Returns:
            A dictionary with the claim id and its surfaces.
        """
        surfaces = sorted(
            [s for s in self.config.surfaces.values() if s.claim_id == claim_id],
            key=lambda s: s.surface_id,
        )
        return {"claim_id": claim_id, "surfaces": [s.model_dump() for s in surfaces]}

    @tool
    def list_findings(self, claim_id: str) -> dict:
        """Verify the loss-scope findings documented for a claim.

        Args:
            claim_id: Owning claim.

        Returns:
            A dictionary with the claim id and its findings.
        """
        findings = sorted(
            [f for f in self.config.findings.values() if f.claim_id == claim_id],
            key=lambda f: f.finding_id,
        )
        return {"claim_id": claim_id, "findings": [f.model_dump() for f in findings]}

    @tool
    def list_photos(self, claim_id: str, linked_only: bool = False) -> dict:
        """Verify the photo evidence captured for a claim.

        Args:
            claim_id: Owning claim.
            linked_only: Return only photos linked to a finding or line item.

        Returns:
            A dictionary with the claim id and its photos.
        """
        photos = sorted(
            [p for p in self.config.photos.values() if p.claim_id == claim_id],
            key=lambda p: p.photo_id,
        )
        if linked_only:
            photos = [p for p in photos if p.finding_id or p.line_item_id]
        return {"claim_id": claim_id, "photos": [p.model_dump() for p in photos]}

    # ------------------------------------------------------------------
    # Estimating
    # ------------------------------------------------------------------
    @tool
    def search_line_items(self, query: Optional[str] = None, category: Optional[str] = None,
                          price_list: str = DEFAULT_PRICE_LIST) -> dict:
        """Discover valid price-list selector codes and prices.

        Args:
            query: Description fragment to search.
            category: Optional trade-category filter.
            price_list: Price list to search.

        Returns:
            A dictionary with matching PriceListItem results.
        """
        results = []
        for item in sorted(self.config.price_list.values(), key=lambda i: i.selector_code):
            if item.price_list != price_list:
                continue
            if category and item.category != category:
                continue
            if query:
                if query.lower() not in item.description.lower():
                    continue
            results.append(item.model_dump())
        return {"claim_id": None, "results": results}

    @tool
    def get_price_list(self, price_list: str = DEFAULT_PRICE_LIST,
                       region: Optional[str] = None,
                       effective_date: Optional[str] = None) -> dict:
        """Verify the active regional price list and its item count.

        Args:
            price_list: Price list identifier.
            region: Optional region label.
            effective_date: Optional effective date override.

        Returns:
            Price-list metadata with the item count.
        """
        meta = self._price_list_meta(price_list)
        if meta is None:
            return {"error": "INVALID_PRICE_LIST"}
        count = sum(1 for i in self.config.price_list.values() if i.price_list == price_list)
        return {
            "price_list": price_list,
            "region": region if region else meta["region"],
            "effective_date": effective_date if effective_date else meta["effective_date"],
            "item_count": count,
        }

    @tool
    def add_line_item(self, claim_id: str, selector_code: Optional[str] = None,
                      query: Optional[str] = None, surface_id: Optional[str] = None,
                      quantity: Optional[float] = None, waste_pct: Optional[float] = None,
                      unit_price_override: Optional[float] = None, age_years: Optional[int] = None,
                      group: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Build an estimate line item from a price-list selector or search query.

        Args:
            claim_id: Owning claim.
            selector_code: Price-list selector code.
            query: Description search used when selector_code is absent.
            surface_id: Optional source sketch surface for quantity derivation.
            quantity: Manual quantity; required when no surface is supplied.
            waste_pct: Waste fraction for roof_plane auto-quantity.
            unit_price_override: Optional override of the price-list unit price.
            age_years: Component age at loss for depreciation.
            group: Estimate group.
            notes: Scope justification.

        Returns:
            The created LineItem.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        item = None
        if selector_code:
            item = self.config.price_list.get(selector_code)
            if item is None:
                return {"error": "LINE_ITEM_NOT_FOUND"}
        elif query:
            matches = sorted(
                [i for i in self.config.price_list.values() if query.lower() in i.description.lower()],
                key=lambda i: i.selector_code,
            )
            if not matches:
                return {"error": "LINE_ITEM_NOT_FOUND"}
            item = matches[0]
        else:
            return {"error": "LINE_ITEM_NOT_FOUND"}

        surface = None
        if surface_id is not None:
            surface = self.config.surfaces.get(surface_id)
            if surface is None:
                return {"error": "SURFACE_NOT_FOUND"}
            if quantity is None:
                if surface.surface_type == "roof_plane":
                    waste = waste_pct if waste_pct is not None else (item.waste_default if item.waste_default is not None else 0.0)
                    qty = round(surface.effective_sqft * (1 + waste) / 100, 2)
                else:
                    qty = round(surface.effective_sqft, 2)
            else:
                qty = quantity
        else:
            if quantity is None or quantity <= 0:
                return {"error": "QUANTITY_INVALID"}
            qty = quantity

        if qty is None or qty <= 0:
            return {"error": "QUANTITY_INVALID"}

        price = unit_price_override if unit_price_override is not None else item.unit_price
        if price < 0:
            return {"error": "INVALID_UNIT_PRICE"}

        if age_years is None:
            age = self._age_for_category(claim, item.category)
        else:
            if age_years < 0:
                return {"error": "INVALID_AGE"}
            age = age_years

        grp = group if group else CATEGORY_GROUP.get(item.category, item.category)
        line_total = round(qty * price, 2)
        life = item.life_years
        if life:
            rate = round(min(0.8, age / life), 4)
        else:
            rate = 0.0
        dep = round(line_total * rate, 2)

        self.config.line_item_counter += 1
        li = LineItem(
            line_item_id=f"LI-{self.config.line_item_counter:03d}",
            claim_id=claim_id,
            selector_code=item.selector_code,
            description=item.description,
            category=item.category,
            unit=item.unit,
            quantity=qty,
            unit_price=price,
            line_total=line_total,
            age_years=age,
            depreciation_rate=rate,
            depreciation=dep,
            group=grp,
            surface_id=surface_id,
            notes=notes or "",
        )
        self.config.line_items[li.line_item_id] = li
        if claim.status in ("draft", "inspection"):
            claim.status = "estimating"
        self._advance_clock(claim, 10)
        return li.model_dump()

    @tool
    def update_line_item(self, line_item_id: str, quantity: Optional[float] = None,
                         unit_price: Optional[float] = None, age_years: Optional[int] = None,
                         notes: Optional[str] = None, photo_ids: Optional[list] = None) -> dict:
        """Correct an estimate line item and recompute money fields.

        Args:
            line_item_id: Line item to update.
            quantity: New quantity > 0.
            unit_price: New unit price.
            age_years: New component age at loss.
            notes: New notes.
            photo_ids: New linked photo identifier list.

        Returns:
            The updated LineItem.
        """
        li = self.config.line_items.get(line_item_id)
        if li is None:
            return {"error": "LINE_ITEM_NOT_FOUND"}
        if quantity is not None:
            if quantity <= 0:
                return {"error": "QUANTITY_INVALID"}
            li.quantity = quantity
        if unit_price is not None:
            if unit_price < 0:
                return {"error": "INVALID_UNIT_PRICE"}
            li.unit_price = unit_price
        if age_years is not None:
            if age_years < 0:
                return {"error": "INVALID_AGE"}
            li.age_years = age_years
        if notes is not None:
            li.notes = notes
        if photo_ids is not None:
            li.photo_ids = list(photo_ids)
        li.line_total = round(li.quantity * li.unit_price, 2)
        life = self._life_years_for(li)
        if life:
            rate = round(min(0.8, li.age_years / life), 4)
        else:
            rate = 0.0
        li.depreciation_rate = rate
        li.depreciation = round(li.line_total * rate, 2)
        claim = self.config.claims.get(li.claim_id)
        if claim is not None:
            self._advance_clock(claim, 10)
        return li.model_dump()

    @tool
    def remove_line_item(self, line_item_id: str) -> dict:
        """Remove an estimate line item.

        Args:
            line_item_id: Line item to remove.

        Returns:
            A removal confirmation.
        """
        if line_item_id not in self.config.line_items:
            return {"error": "LINE_ITEM_NOT_FOUND"}
        li = self.config.line_items.pop(line_item_id)
        claim = self.config.claims.get(li.claim_id)
        if claim is not None:
            self._advance_clock(claim, 10)
        return {"line_item_id": line_item_id, "removed": True}

    @tool
    def list_line_items(self, claim_id: str, group_by: Optional[str] = "group") -> dict:
        """Verify the active estimate line items and per-group subtotals.

        Args:
            claim_id: Owning claim.
            group_by: category or group; null disables grouping.

        Returns:
            A dictionary with the line items and group subtotals.
        """
        items = sorted(
            [li for li in self.config.line_items.values() if li.claim_id == claim_id],
            key=lambda li: li.line_item_id,
        )
        if group_by not in ("category", "group"):
            return {
                "claim_id": claim_id,
                "group_by": None,
                "line_items": [li.model_dump() for li in items],
                "group_subtotals": [],
            }
        subtotals = {}
        for li in items:
            key = li.category if group_by == "category" else li.group
            subtotals[key] = round(subtotals.get(key, 0.0) + li.line_total, 2)
        group_list = [{"group": k, "subtotal": v} for k, v in sorted(subtotals.items())]
        return {
            "claim_id": claim_id,
            "group_by": group_by,
            "line_items": [li.model_dump() for li in items],
            "group_subtotals": group_list,
        }

    @tool
    def set_estimate_options(self, claim_id: str, price_list: str = DEFAULT_PRICE_LIST,
                             tax_rate: float = 0.06875, include_oop: bool = True,
                             deductible: Optional[float] = None, roof_age_years: int = 15,
                             exterior_age_years: int = 15, interior_age_years: int = 10,
                             policy_type: str = "rcv") -> dict:
        """Configure policy math used by estimate calculation.

        Args:
            claim_id: Owning claim.
            price_list: Active price list.
            tax_rate: Sales-tax fraction.
            include_oop: Whether overhead and profit can apply.
            deductible: Policy deductible; defaults to the claim deductible.
            roof_age_years: Roof component age at loss.
            exterior_age_years: Exterior component age at loss.
            interior_age_years: Interior component age at loss.
            policy_type: rcv or acv settlement basis.

        Returns:
            The updated estimate options.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        if self._price_list_meta(price_list) is None:
            return {"error": "INVALID_PRICE_LIST"}
        opts = claim.estimate_options
        opts.price_list = price_list
        opts.tax_rate = tax_rate
        opts.include_oop = include_oop
        if deductible is not None:
            claim.deductible = deductible
            opts.deductible = deductible
        opts.roof_age_years = roof_age_years
        opts.exterior_age_years = exterior_age_years
        opts.interior_age_years = interior_age_years
        opts.policy_type = policy_type
        claim.policy_type = policy_type
        self._advance_clock(claim, 10)
        return {
            "claim_id": claim.claim_id,
            "price_list": opts.price_list,
            "tax_rate": opts.tax_rate,
            "include_oop": opts.include_oop,
            "deductible": opts.deductible,
            "roof_age_years": opts.roof_age_years,
            "exterior_age_years": opts.exterior_age_years,
            "interior_age_years": opts.interior_age_years,
            "policy_type": opts.policy_type,
        }

    @tool
    def recalculate_estimate(self, claim_id: str) -> dict:
        """Produce official Xactimate-style totals from active line items.

        Args:
            claim_id: Owning claim.

        Returns:
            An EstimateSummary with totals and per-line details.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        items = [li for li in self.config.line_items.values() if li.claim_id == claim_id]
        if not items:
            return {"error": "NO_LINE_ITEMS"}
        m = self._estimate_math(claim)
        self.config.estimate_counter += 1
        letter = chr(ord("A") + (self.config.estimate_counter - 1) % 26)
        estimate_id = f"EST-{claim.claim_id.replace('CLM-', '')}-{letter}"
        self._advance_clock(claim, 10)
        return {
            "estimate_id": estimate_id,
            "price_list": claim.estimate_options.price_list,
            "line_item_count": len(items),
            "trade_categories": m["categories"],
            "oop_eligible": m["oop_eligible"],
            "subtotal": m["subtotal"],
            "oandp": m["oandp"],
            "tax": m["tax"],
            "rcv": m["rcv"],
            "depreciation": m["depreciation"],
            "acv": m["acv"],
            "deductible": claim.deductible,
            "net_acv": m["net_acv"],
            "recoverable_depreciation": m["recoverable_depreciation"],
            "line_items": m["line_details"],
        }

    # ------------------------------------------------------------------
    # Contractor quote & reconciliation
    # ------------------------------------------------------------------
    @tool
    def import_contractor_quote(self, claim_id: str, contractor_name: str,
                                quote_number: str, quote_date: str,
                                line_items: Optional[list] = None) -> dict:
        """Load the claimant's contractor bid structurally.

        Args:
            claim_id: Owning claim.
            contractor_name: Contractor business name.
            quote_number: Contractor quote number.
            quote_date: Quote date.
            line_items: Quote lines as {description, quantity, unit, unit_price}.

        Returns:
            The created ContractorQuote.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        if not line_items:
            return {"error": "INVALID_LINE"}
        parsed = []
        total = 0.0
        for raw in line_items:
            if not isinstance(raw, dict):
                return {"error": "INVALID_LINE"}
            desc = raw.get("description")
            unit = raw.get("unit")
            if not isinstance(desc, str) or not desc.strip():
                return {"error": "INVALID_LINE"}
            if not isinstance(unit, str) or not unit.strip():
                return {"error": "INVALID_LINE"}
            qty = raw.get("quantity")
            price = raw.get("unit_price")
            try:
                qty = float(qty)
                price = float(price)
            except (TypeError, ValueError):
                return {"error": "INVALID_LINE"}
            if qty <= 0 or price <= 0:
                return {"error": "INVALID_LINE"}
            total = round(total + qty * price, 2)
            parsed.append({"description": desc, "quantity": qty, "unit": unit, "unit_price": price})
        self.config.quote_counter += 1
        quote_id = f"QT-{self.config.quote_counter:03d}"
        quote_lines = []
        for p in parsed:
            self.config.quote_line_counter += 1
            quote_lines.append(QuoteLine(
                quote_line_id=f"QL-{self.config.quote_line_counter:03d}",
                description=p["description"],
                quantity=p["quantity"],
                unit=p["unit"],
                unit_price=p["unit_price"],
                total=round(p["quantity"] * p["unit_price"], 2),
            ))
        quote = ContractorQuote(
            quote_id=quote_id,
            claim_id=claim_id,
            contractor_name=contractor_name,
            quote_number=quote_number,
            quote_date=quote_date,
            total_bid=total,
            line_items=quote_lines,
        )
        self.config.contractor_quotes[quote_id] = quote
        self._advance_clock(claim, 10)
        return quote.model_dump()

    @tool
    def reconcile_quote(self, claim_id: str) -> dict:
        """Compare the contractor quote to the estimate line-by-line.

        Args:
            claim_id: Owning claim.

        Returns:
            A ReconciliationSummary with matched/missing/understated/overstated lines.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        quote = self._latest_quote(claim_id)
        if quote is None:
            return {"error": "QUOTE_NOT_FOUND"}
        items = sorted(
            [li for li in self.config.line_items.values() if li.claim_id == claim_id],
            key=lambda li: li.line_item_id,
        )
        if not items:
            return {"error": "NO_LINE_ITEMS"}
        m = self._estimate_math(claim)
        estimate_rcv = m["rcv"]
        est_norms = [self._normalize(li.description) for li in items]
        used = set()
        matched = []
        missing = []
        understated = []
        overstated = []
        for ql in quote.line_items:
            qn = self._normalize(ql.description)
            best_idx = None
            best_score = 0
            for i, en in enumerate(est_norms):
                if i in used:
                    continue
                score = self._token_overlap(qn, en)
                if score > best_score:
                    best_score = score
                    best_idx = i
            if best_idx is not None and best_score > 0:
                used.add(best_idx)
                est_total = round(items[best_idx].quantity * items[best_idx].unit_price, 2)
                if est_total < round(ql.total * 0.9, 2):
                    understated.append(ql)
                elif est_total > round(ql.total * 1.1, 2):
                    overstated.append(ql)
                else:
                    matched.append(ql)
            else:
                missing.append(ql)
        difference = round(quote.total_bid - estimate_rcv, 2)
        gap_pct = round(difference / estimate_rcv, 3) if estimate_rcv else 0.0
        escalation = gap_pct > 0.25
        actionable = len(missing) + len(understated) + len(overstated)
        if actionable == 0:
            status = "complete"
        elif any(q.supplemented for q in quote.line_items):
            status = "in_review"
        else:
            status = "open"
        self.config.reconciliation_counter += 1
        recon = Reconciliation(
            reconciliation_id=f"RC-{self.config.reconciliation_counter:03d}",
            claim_id=claim_id,
            estimate_rcv=estimate_rcv,
            quote_total=quote.total_bid,
            difference=difference,
            gap_pct=gap_pct,
            escalation_flag=escalation,
            matched_lines=matched,
            missing_lines=missing,
            understated_lines=understated,
            overstated_lines=overstated,
            status=status,
        )
        self.config.reconciliations[recon.reconciliation_id] = recon
        self._advance_clock(claim, 10)
        return {
            "reconciliation_id": recon.reconciliation_id,
            "estimate_rcv": estimate_rcv,
            "quote_total": quote.total_bid,
            "difference": difference,
            "gap_pct": gap_pct,
            "escalation_flag": escalation,
            "matched_lines": [q.model_dump() for q in matched],
            "missing_lines": [q.model_dump() for q in missing],
            "understated_lines": [q.model_dump() for q in understated],
            "overstated_lines": [q.model_dump() for q in overstated],
            "status": status,
        }

    @tool
    def add_supplement_item(self, claim_id: str, quote_line_id: str) -> dict:
        """Supplement the estimate with a contractor-quote line.

        Args:
            claim_id: Owning claim.
            quote_line_id: Contractor quote line to supplement.

        Returns:
            The created supplement LineItem.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        quote = None
        ql = None
        for q in self.config.contractor_quotes.values():
            if q.claim_id != claim_id:
                continue
            for line in q.line_items:
                if line.quote_line_id == quote_line_id:
                    quote = q
                    ql = line
                    break
            if ql is not None:
                break
        if ql is None:
            return {"error": "QUOTE_LINE_NOT_FOUND"}
        if ql.supplemented:
            return {"error": "ALREADY_SUPPLEMENTED"}
        item = self._match_price_item(ql.description)
        if item is not None:
            selector = item.selector_code
            category = item.category
        else:
            selector = ql.description
            category = CATEGORY_FROM_UNIT.get(ql.unit, "GNL")
        grp = CATEGORY_GROUP.get(category, category)
        age = self._age_for_category(claim, category)
        line_total = round(ql.quantity * ql.unit_price, 2)
        life = item.life_years if item is not None else None
        if life:
            rate = round(min(0.8, age / life), 4)
        else:
            rate = 0.0
        dep = round(line_total * rate, 2)
        self.config.line_item_counter += 1
        li = LineItem(
            line_item_id=f"LI-{self.config.line_item_counter:03d}",
            claim_id=claim_id,
            selector_code=selector,
            description=ql.description,
            category=category,
            unit=ql.unit,
            quantity=ql.quantity,
            unit_price=ql.unit_price,
            line_total=line_total,
            age_years=age,
            depreciation_rate=rate,
            depreciation=dep,
            group=grp,
            supplement=True,
            notes="supplement — per contractor quote",
        )
        self.config.line_items[li.line_item_id] = li
        ql.supplemented = True
        recon = self._latest_reconciliation(claim_id)
        if recon is not None:
            recon.status = "in_review"
            for lst in (recon.missing_lines, recon.understated_lines, recon.overstated_lines):
                for line in lst:
                    if line.quote_line_id == quote_line_id:
                        line.supplemented = True
        if claim.status in ("draft", "inspection"):
            claim.status = "estimating"
        self._advance_clock(claim, 10)
        return li.model_dump()

    # ------------------------------------------------------------------
    # Reports & submission
    # ------------------------------------------------------------------
    @tool
    def generate_estimate_report(self, claim_id: str, include_photos: bool = True,
                                 include_sketch: bool = True) -> dict:
        """Generate the Xactimate-style estimate deliverable.

        Args:
            claim_id: Owning claim.
            include_photos: Include the photos section.
            include_sketch: Include the sketch section.

        Returns:
            The generated estimate Report.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        items = [li for li in self.config.line_items.values() if li.claim_id == claim_id]
        if not items:
            return {"error": "NO_LINE_ITEMS"}
        self._advance_clock(claim, 15)
        m = self._estimate_math(claim)
        verified, event = self._storm_verification(claim)
        sections = []
        cover_parts = [
            "Xactimate-style Estimate",
            f"Claim {claim.claim_id}",
            claim.insured_name,
            claim.property_address,
            f"Price list {claim.estimate_options.price_list}",
            f"Date of loss {claim.date_of_loss}",
        ]
        if verified and event is not None:
            unit = "in" if event.magnitude_type == "Hail Size" else "kt"
            cover_parts.append(f"Storm verified: {event.event_type} {event.magnitude} {unit} (NOAA)")
        else:
            cover_parts.append("Storm not verified")
        sections.append({"key": "cover", "content": " | ".join(cover_parts)})
        groups = sorted({li.group for li in items})
        sections.append({"key": "line_items", "content": f"{len(items)} line items, grouped {' / '.join(groups) or '—'}"})
        summary = (
            f"Subtotal {m['subtotal']:,.2f} | O&P {m['oandp']:,.2f} | Tax {m['tax']:,.2f} | "
            f"RCV {m['rcv']:,.2f} | Depreciation {m['depreciation']:,.2f} | ACV {m['acv']:,.2f} | "
            f"Deductible {claim.deductible:,.2f} | Net ACV {m['net_acv']:,.2f}"
        )
        sections.append({"key": "summary", "content": summary})
        dep_lines = []
        for d in m["line_details"]:
            life = d["life_years"] if d["life_years"] is not None else "-"
            dep_lines.append(f"{d['line_item_id']}: {d['age_years']}/{life} -> {d['depreciation_rate']:.2f} ({d['depreciation']:,.2f})")
        sections.append({"key": "depreciation_schedule", "content": "per-line rate=min(0.8, age/life) ... " + "; ".join(dep_lines)})
        if include_photos:
            warnings = self._photo_warnings(claim)
            photo_count = sum(1 for p in self.config.photos.values() if p.claim_id == claim_id)
            sections.append({"key": "photos", "content": f"{photo_count} photos attached; photo_warnings: {warnings}"})
        if include_sketch:
            surfaces = sorted(
                [s for s in self.config.surfaces.values() if s.claim_id == claim_id],
                key=lambda s: s.surface_id,
            )
            parts = []
            for s in surfaces:
                if s.surface_type == "roof_plane":
                    parts.append(f"{s.name} ({round(s.effective_sqft / 100, 1)} SQ)")
                else:
                    parts.append(f"{s.name} ({round(s.effective_sqft, 1)} SF)")
            sections.append({"key": "sketch", "content": f"{len(surfaces)} surfaces: {', '.join(parts) or '—'}"})
        self.config.report_counter += 1
        report = Report(
            report_id=f"RPT-{self.config.report_counter:03d}",
            claim_id=claim_id,
            type="estimate_report",
            generated_at=claim.clock,
            sections=[ReportSection(**s) for s in sections],
            content=f"Xactimate-style Estimate | {claim.claim_id}",
        )
        self.config.reports[report.report_id] = report
        if claim.status != "submitted":
            claim.status = "report_ready"
        return report.model_dump()

    @tool
    def generate_reconciliation_report(self, claim_id: str) -> dict:
        """Generate the reconciliation deliverable.

        Args:
            claim_id: Owning claim.

        Returns:
            The generated reconciliation Report.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        quote = self._latest_quote(claim_id)
        if quote is None:
            return {"error": "QUOTE_NOT_FOUND"}
        recon = self._latest_reconciliation(claim_id)
        if recon is None:
            return {"error": "RECONCILIATION_NOT_RUN"}
        self._advance_clock(claim, 15)
        parts = []
        if recon.missing_lines:
            parts.append(
                "Missing " + str(len(recon.missing_lines)) + " lines: "
                + "; ".join(f"{q.description} {q.total:,.2f}" for q in recon.missing_lines)
            )
        if recon.understated_lines:
            parts.append(
                "Understated " + str(len(recon.understated_lines)) + " lines: "
                + "; ".join(f"{q.description} {q.total:,.2f}" for q in recon.understated_lines)
            )
        if recon.overstated_lines:
            parts.append(
                "Overstated " + str(len(recon.overstated_lines)) + " lines: "
                + "; ".join(f"{q.description} {q.total:,.2f}" for q in recon.overstated_lines)
            )
        escalation_txt = "escalation" if recon.escalation_flag else "no escalation"
        parts.append(f"Gap {recon.gap_pct * 100:.1f}% — {escalation_txt}.")
        self.config.report_counter += 1
        report = Report(
            report_id=f"RPT-{self.config.report_counter:03d}",
            claim_id=claim_id,
            type="reconciliation_report",
            generated_at=claim.clock,
            sections=[ReportSection(key="reconciliation", content=" ".join(parts))],
            content=f"Reconciliation Report | {claim.claim_id}",
        )
        self.config.reports[report.report_id] = report
        if claim.status != "submitted":
            claim.status = "report_ready"
        return report.model_dump()

    @tool
    def get_dashboard(self, claim_id: str) -> dict:
        """Return status, counts, totals, reconciliation, and readiness checklist.

        Args:
            claim_id: Owning claim.

        Returns:
            A Dashboard summary with the readiness checklist.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        photo_count = sum(1 for p in self.config.photos.values() if p.claim_id == claim_id)
        surface_count = sum(1 for s in self.config.surfaces.values() if s.claim_id == claim_id)
        finding_count = sum(1 for f in self.config.findings.values() if f.claim_id == claim_id)
        items = [li for li in self.config.line_items.values() if li.claim_id == claim_id]
        item_count = len(items)
        estimate = {"rcv": 0.0, "acv": 0.0, "net_acv": 0.0}
        if items:
            m = self._estimate_math(claim)
            estimate = {"rcv": m["rcv"], "acv": m["acv"], "net_acv": m["net_acv"]}
        verified, _ = self._storm_verification(claim)
        quote = self._latest_quote(claim_id)
        recon = self._latest_reconciliation(claim_id)
        quote_imported = quote is not None
        recon_status = recon.status if recon is not None else None
        recon_missing = len(recon.missing_lines) if recon is not None else 0
        recon_gap = recon.gap_pct if recon is not None else 0.0
        has_est_report = any(
            r.type == "estimate_report" and r.claim_id == claim_id for r in self.config.reports.values()
        )
        checklist = [
            {"item": "storm_verified", "ok": verified},
            {"item": "photos_captured", "ok": photo_count > 0},
            {"item": "estimate_complete", "ok": item_count > 0},
            {"item": "estimate_report_generated", "ok": has_est_report},
        ]
        if quote_imported:
            checklist.append({
                "item": "quote_reconciled",
                "ok": recon is not None and recon.status == "complete",
                "required": "quote imported",
            })
        deadline_dt = datetime.fromisoformat(claim.deadline)
        clock_dt = datetime.fromisoformat(claim.clock)
        checklist.append({"item": "before_deadline", "ok": clock_dt < deadline_dt})
        return {
            "claim_id": claim_id,
            "status": claim.status,
            "deadline": claim.deadline,
            "clock": claim.clock,
            "remaining": self._format_duration(deadline_dt - clock_dt),
            "counts": {
                "photos": photo_count,
                "surfaces": surface_count,
                "findings": finding_count,
                "line_items": item_count,
            },
            "estimate": estimate,
            "storm_verified": verified,
            "reconciliation": {
                "quote_imported": quote_imported,
                "status": recon_status,
                "missing": recon_missing,
                "gap_pct": recon_gap,
            },
            "checklist": checklist,
        }

    @tool
    def submit_claim(self, claim_id: str) -> dict:
        """Submit the completed claim before the deadline.

        Args:
            claim_id: Owning claim.

        Returns:
            A submission receipt.
        """
        claim = self.config.claims.get(claim_id)
        if claim is None:
            return {"error": "CLAIM_NOT_FOUND"}
        has_est_report = any(
            r.type == "estimate_report" and r.claim_id == claim_id for r in self.config.reports.values()
        )
        if not has_est_report:
            return {"error": "ESTIMATE_REPORT_REQUIRED"}
        quote = self._latest_quote(claim_id)
        if quote is not None:
            recon = self._latest_reconciliation(claim_id)
            if recon is None or recon.status != "complete":
                return {"error": "RECONCILIATION_REQUIRED"}
        if not datetime.fromisoformat(claim.clock) < datetime.fromisoformat(claim.deadline):
            return {"error": "DEADLINE_EXCEEDED"}
        claim.status = "submitted"
        return {"claim_id": claim_id, "status": "submitted", "submitted_at": claim.clock}


TOOL_CLASS = StormClaimFieldWorkspace

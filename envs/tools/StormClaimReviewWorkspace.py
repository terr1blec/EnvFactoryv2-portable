"""
StormClaimReviewWorkspace — a clocked claims field-and-review environment for senior adjuster Marcus.

Implements a Verisk XactAnalysis-style review workflow for the seeded Halvorsen claim
(CLM-2026-04172) plus a field track where Marcus inspects, estimates, and submits his own
Lindgren claim (CLM-2026-04190) using Grant County MN parcels, NOAA SWDI storm verification,
and an Xactimate-style regional price list with O&P/depreciation math.
"""

import math
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Geometry(BaseModel):
    """Polygon ring geometry with spatial reference (wkid 4326)."""
    rings: List[List[List[float]]] = Field(
        default_factory=list, description="Polygon rings as [ring][point][x,y]"
    )
    spatialReference: Dict[str, int] = Field(
        default_factory=lambda: {"wkid": 4326}, description="Spatial reference object"
    )


class Centroid(BaseModel):
    """Parcel centroid coordinate."""
    lat: float = Field(..., description="Centroid latitude")
    lon: float = Field(..., description="Centroid longitude")


class NwsContext(BaseModel):
    """NWS /points-style context for a parcel."""
    cwa: str = Field(..., description="NWS weather forecast office code")
    county_zone_url: str = Field(..., description="NWS county zone URL")
    time_zone: str = Field(..., description="IANA time zone")


class EstimateOptions(BaseModel):
    """Estimate-math options used by all total calculations."""
    price_list: str = Field(default="MNWC8X_JUL26", description="Active price list name")
    tax_rate: float = Field(default=0.06875, ge=0, description="Sales-tax rate")
    include_oop: bool = Field(default=True, description="Whether O&P is included when eligible")
    deductible: float = Field(default=2500.0, ge=0, description="Deductible applied to ACV")
    roof_age_years: int = Field(default=15, ge=0, description="Default roof component age")
    exterior_age_years: int = Field(default=15, ge=0, description="Default exterior component age")
    interior_age_years: int = Field(default=15, ge=0, description="Default interior component age")
    policy_type: str = Field(default="rcv", description="rcv or acv policy type")


class Claim(BaseModel):
    """A claim; owns the simulated workspace clock."""
    claim_id: str = Field(..., description="Claim number")
    policy_number: str = Field(..., description="HO-3 policy number")
    insured_name: str = Field(..., description="Named insured")
    property_address: str = Field(..., description="Property address")
    parcel_id: str = Field(..., description="Grant County PIN anchoring the claim")
    date_of_loss: str = Field(..., description="ISO date of loss")
    adjuster_name: str = Field(..., description="Field adjuster")
    deadline: str = Field(..., description="Hard submission/approval deadline")
    clock: str = Field(..., description="Simulated workspace clock")
    created_at: str = Field(..., description="ISO creation timestamp")
    cause_of_loss: str = Field(default="hail/wind", description="Cause of loss")
    deductible: float = Field(default=2500.0, ge=0, description="Deductible applied to ACV")
    policy_type: str = Field(default="rcv", description="rcv or acv")
    status: str = Field(default="draft", description="Claim lifecycle status")
    estimate_options: EstimateOptions = Field(
        default_factory=EstimateOptions, description="Estimate math options"
    )


class Parcel(BaseModel):
    """Grant County assessor parcel returned by the ArcGIS FeatureServer."""
    parcel_id: str = Field(..., description="Grant County PIN")
    owner_name: str = Field(..., description="Assessor owner name")
    property_address: str = Field(..., description="Assessor property address")
    property_zip: str = Field(..., description="Property zip code")
    gis_acres: float = Field(..., ge=0, description="GIS acres")
    township: str = Field(..., description="Township designation")
    range: str = Field(..., description="Range designation")
    section: str = Field(..., description="Section designation")
    city_twp_name: str = Field(..., description="City or township name")
    legal: str = Field(..., description="Legal description text")
    geometry: Geometry = Field(..., description="Polygon geometry")
    centroid: Centroid = Field(..., description="Centroid coordinate")
    county_fips: str = Field(default="27051", description="County FIPS code")
    nws_context: NwsContext = Field(..., description="NWS /points context")


class Photo(BaseModel):
    """Field photo evidence."""
    photo_id: str = Field(..., description="Photo identifier")
    claim_id: str = Field(..., description="Owning claim")
    file_name: str = Field(..., description="Photo file name")
    captured_at: str = Field(..., description="ISO capture timestamp")
    latitude: float = Field(..., description="GPS latitude")
    longitude: float = Field(..., description="GPS longitude")
    description: str = Field(..., description="Photo description")
    component: str = Field(..., description="roof, soffit, interior, exterior, or other")
    bearing: int = Field(default=0, ge=0, le=359, description="Compass bearing 0-359")
    finding_id: Optional[str] = Field(default=None, description="Linked finding")
    line_item_id: Optional[str] = Field(default=None, description="Linked line item")


class Surface(BaseModel):
    """Sketch element producing area and effective square footage."""
    surface_id: str = Field(..., description="Surface identifier")
    claim_id: str = Field(..., description="Owning claim")
    surface_type: str = Field(..., description="roof_plane, soffit, interior_ceiling, or interior_wall")
    name: str = Field(..., description="Surface name")
    length_ft: float = Field(..., ge=0, description="Length in feet")
    width_ft: float = Field(..., ge=0, description="Width in feet")
    area_sqft: float = Field(..., ge=0, description="Computed length x width")
    effective_sqft: float = Field(..., ge=0, description="Area adjusted by slope for roof planes")
    slope_factor: float = Field(default=1.0, ge=0, description="sqrt(rise^2+run^2)/run")
    roof_pitch: str = Field(default="6/12", description="Roof pitch, e.g. 6/12")
    notes: Optional[str] = Field(default=None, description="Free text notes")


class Finding(BaseModel):
    """Documented loss-scope observation."""
    finding_id: str = Field(..., description="Finding identifier")
    claim_id: str = Field(..., description="Owning claim")
    component: str = Field(..., description="Component affected")
    location: str = Field(..., description="Location description")
    damage_type: str = Field(..., description="hail_impact, wind_uplift, water_intrusion, or collateral")
    severity: str = Field(..., description="minor, moderate, or severe")
    evidence: str = Field(..., description="Narrative evidence")
    test_square_hits: Optional[int] = Field(default=None, ge=0, le=100, description="Test-square hit count")
    surface_id: Optional[str] = Field(default=None, description="Linked surface")
    photo_ids: List[str] = Field(default_factory=list, description="Linked photo IDs")


class PriceListItem(BaseModel):
    """Regional Xactimate-style price list item."""
    selector_code: str = Field(..., description="Price-list selector code")
    category: str = Field(..., description="Trade prefix, e.g. RFG")
    description: str = Field(..., description="Line description")
    unit: str = Field(..., description="SQ, SF, LF, EA, HR, or LOAD")
    unit_price: float = Field(..., ge=0, description="Price per unit")
    price_list: str = Field(..., description="Active price list name")
    life_years: Optional[int] = Field(default=None, ge=0, description="Useful life; null means non-depreciable")
    waste_default: float = Field(default=0.0, ge=0, description="Default waste percentage")


class LineItem(BaseModel):
    """One estimate line with computed money fields."""
    line_item_id: str = Field(..., description="Line item identifier")
    claim_id: str = Field(..., description="Owning claim")
    selector_code: str = Field(..., description="Price-list selector code")
    description: str = Field(..., description="Line description")
    category: str = Field(..., description="Trade category")
    unit: str = Field(..., description="Unit of measure")
    quantity: float = Field(..., ge=0, description="Quantity")
    unit_price: float = Field(..., ge=0, description="Price per unit")
    line_total: float = Field(..., ge=0, description="Computed quantity x unit_price")
    group: str = Field(..., description="Estimate group")
    age_years: Optional[int] = Field(default=None, ge=0, description="Component age for depreciation")
    depreciation_rate: float = Field(default=0.0, ge=0, description="min(0.8, age/life)")
    depreciation: float = Field(default=0.0, ge=0, description="line_total x depreciation_rate")
    supplement: bool = Field(default=False, description="Supplement flag")
    surface_id: Optional[str] = Field(default=None, description="Linked surface")
    photo_ids: List[str] = Field(default_factory=list, description="Linked photo IDs")
    notes: Optional[str] = Field(default=None, description="Free text notes")


class StormEvent(BaseModel):
    """NOAA SWDI severe-weather record."""
    event_id: str = Field(..., description="SWDI event identifier")
    source: str = Field(..., description="swdi_nx3hail, swdi_plsr, or storm_events")
    event_type: str = Field(..., description="Hail or Thunderstorm Wind")
    begin_date_time: str = Field(..., description="Event begin time")
    end_date_time: str = Field(..., description="Event end time")
    magnitude: float = Field(..., description="Hail inches or wind knots")
    magnitude_type: str = Field(..., description="Hail Size or Wind Speed")
    state: str = Field(..., description="State code")
    county: str = Field(..., description="County name")
    fips: str = Field(..., description="County FIPS")
    begin_lat: float = Field(..., description="Begin latitude")
    begin_lon: float = Field(..., description="Begin longitude")
    end_lat: float = Field(..., description="End latitude")
    end_lon: float = Field(..., description="End longitude")
    source_name: str = Field(..., description="Source name")
    qualifying: bool = Field(..., description="hail >= 1.00 in or wind >= 50 kt")


class Report(BaseModel):
    """Generated estimate deliverable."""
    report_id: str = Field(..., description="Report identifier")
    claim_id: str = Field(..., description="Owning claim")
    generated_at: str = Field(..., description="ISO generation timestamp")
    type: str = Field(default="estimate_report", description="Report type")
    sections: List[str] = Field(default_factory=list, description="Section names")
    content: str = Field(default="", description="Report content text")


class EstimateVersion(BaseModel):
    """Immutable, versioned snapshot of an estimate."""
    estimate_version_id: str = Field(..., description="Version identifier")
    claim_id: str = Field(..., description="Owning claim")
    version_no: int = Field(..., ge=1, description="1-based version number")
    created_by: str = Field(..., description="A. Brooks or Marcus")
    created_at: str = Field(..., description="ISO timestamp")
    estimate_status: str = Field(default="submitted", description="submitted, revised, or approved")
    subtotal: float = Field(default=0.0, ge=0, description="Sum of line totals")
    oandp: float = Field(default=0.0, ge=0, description="Overhead and profit")
    tax: float = Field(default=0.0, ge=0, description="Sales tax")
    rcv: float = Field(default=0.0, ge=0, description="Replacement cost value")
    depreciation: float = Field(default=0.0, ge=0, description="Total depreciation")
    acv: float = Field(default=0.0, ge=0, description="Actual cash value")
    net_acv: float = Field(default=0.0, ge=0, description="ACV after deductible")
    line_item_count: int = Field(default=0, ge=0, description="Number of line items")
    change_summary: str = Field(default="", description="Revision change summary")


class ReviewAssignment(BaseModel):
    """XactAnalysis-style review record connecting claim, reviewer, and adjuster."""
    assignment_id: str = Field(..., description="Assignment identifier")
    claim_id: str = Field(..., description="Claim under review")
    reviewer: str = Field(..., description="Reviewer")
    adjuster: str = Field(..., description="Junior adjuster")
    submitted_at: str = Field(..., description="When the junior submitted the estimate")
    due_date: str = Field(..., description="Claim deadline")
    status: str = Field(default="submitted_for_review", description="Review lifecycle status")
    submitted_version_no: int = Field(default=1, ge=1, description="Initial submitted version")
    current_version_no: int = Field(default=1, ge=1, description="Latest version number")
    priority: str = Field(default="normal", description="Review priority")
    summary: str = Field(default="", description="Review summary note")


class ReviewRecommendation(BaseModel):
    """Coaching annotation attached to an estimate line item."""
    recommendation_id: str = Field(..., description="Recommendation identifier")
    assignment_id: str = Field(..., description="Owning review assignment")
    recommendation_type: str = Field(..., description="quantity, unit_price, description, documentation, remove_line, or add_line")
    severity: str = Field(..., description="minor, major, or required")
    note: str = Field(..., description="Required coaching text")
    created_at: str = Field(..., description="ISO creation timestamp")
    line_item_id: Optional[str] = Field(default=None, description="Target line item")
    suggested_quantity: Optional[float] = Field(default=None, ge=0, description="Suggested quantity")
    suggested_unit_price: Optional[float] = Field(default=None, ge=0, description="Suggested unit price")
    suggested_description: Optional[str] = Field(default=None, description="Suggested description")
    suggested_selector_code: Optional[str] = Field(default=None, description="Suggested selector code for add_line")
    status: str = Field(default="open", description="open, accepted, declined, or resolved")
    resolved_at: Optional[str] = Field(default=None, description="Set when status leaves open")


class LossNoteAnnotation(BaseModel):
    """Coaching note attached to a finding (loss-scope note)."""
    annotation_id: str = Field(..., description="Annotation identifier")
    assignment_id: str = Field(..., description="Owning review assignment")
    finding_id: str = Field(..., description="Finding being coached on")
    severity: str = Field(..., description="minor, major, or required")
    note: str = Field(..., description="Required coaching text")
    created_at: str = Field(..., description="ISO creation timestamp")


class ReviewChecklistItem(BaseModel):
    """One row of the review validation checklist."""
    item_key: str = Field(..., description="Checklist key")
    assignment_id: str = Field(..., description="Owning review assignment")
    label: str = Field(..., description="Human-readable check name")
    status: str = Field(..., description="pass, fail, or na")
    detail: str = Field(..., description="Explanation")


class ReviewNote(BaseModel):
    """General coaching/message note on the review thread."""
    note_id: str = Field(..., description="Note identifier")
    assignment_id: str = Field(..., description="Owning review assignment")
    author: str = Field(..., description="Marcus or A. Brooks")
    body: str = Field(..., description="Required note text")
    created_at: str = Field(..., description="ISO creation timestamp")


class PriceListInfo(BaseModel):
    """Price-list metadata for get_price_list."""
    price_list: str = Field(..., description="Price list name")
    region: str = Field(..., description="Region label")
    effective_date: str = Field(..., description="Effective date")


# ---------------------------------------------------------------------------
# Reference data and seed builders
# ---------------------------------------------------------------------------

_PRICE_DATA = [
    ("RFG-RR-ARCHSHG-SQ", "RFG", "R&R composition shingles, architectural (30 yr)", "SQ", 525.00, 30, 0.10),
    ("RFG-RR-3TAB-SQ", "RFG", "R&R composition shingles, 3-tab (25 yr)", "SQ", 445.00, 25, 0.10),
    ("RFG-RR-DECKING-SF", "RFG", 'R&R roof decking, plywood 1/2"', "SF", 3.90, 30, 0.00),
    ("RFG-RR-HIPRIDGECAP-LF", "RFG", "Hip & ridge cap shingles", "LF", 4.10, 30, 0.00),
    ("RFG-RR-ICEWATER-SF", "RFG", 'Ice & water shield, 36"', "SF", 0.85, 30, 0.00),
    ("RFG-RR-FELT-SQ", "RFG", "30# felt underlayment", "SQ", 12.00, 30, 0.05),
    ("RFG-RR-STARTER-LF", "RFG", "Starter course shingles", "LF", 1.15, 30, 0.00),
    ("SOF-RR-VINYLSOFFIT-SF", "SOF", "R&R vinyl soffit", "SF", 4.35, 25, 0.00),
    ("SOF-RR-FASCIA-LF", "SOF", "R&R fascia board, primed", "LF", 6.50, 25, 0.00),
    ("SOF-RR-ALUMWRAP-LF", "SOF", "Aluminum fascia wrap", "LF", 3.25, 25, 0.00),
    ("GUT-RR-SEAMLESS-LF", "GUT", 'R&R seamless gutters, 5"', "LF", 11.00, 25, 0.00),
    ("GUT-RR-DOWNSPOUT-LF", "GUT", "R&R downspouts", "LF", 5.25, 25, 0.00),
    ("DRW-RR-CEILING-SF", "DRW", "R&R drywall ceiling", "SF", 3.60, 30, 0.00),
    ("DRW-RR-WALL-SF", "DRW", "R&R drywall wall", "SF", 3.60, 30, 0.00),
    ("PNT-PRIME-SF", "PNT", "Prime & paint drywall", "SF", 1.95, 15, 0.00),
    ("WTR-EXTRACT-HR", "WTR", "Water extraction service", "HR", 95.00, None, 0.00),
    ("WTR-REM-CARPET-SF", "WTR", "Remove & dispose carpet", "SF", 0.75, None, 0.00),
    ("GNL-DB-MOBILIZATION-EA", "GNL", "Mobilization / setup", "EA", 250.00, None, 0.00),
    ("GNL-DB-DUMPSTER-LOAD", "GNL", "Dumpster & disposal", "LOAD", 185.00, None, 0.00),
]

_PRICE_MAP: Dict[str, PriceListItem] = {}
for _code, _cat, _desc, _unit, _price, _life, _waste in _PRICE_DATA:
    _PRICE_MAP[_code] = PriceListItem(
        selector_code=_code,
        category=_cat,
        description=_desc,
        unit=_unit,
        unit_price=float(_price),
        price_list="MNWC8X_JUL26",
        life_years=_life,
        waste_default=float(_waste),
    )

# Seeded Halvorsen draft v1 line item specs: (id, selector, qty, price, age, group, photo_ids, notes)
_SEED_LINE_SPECS = [
    ("LI-001", "RFG-RR-ARCHSHG-SQ", 24.3, 525.00, 15, "ROOF", ["PH-0001", "PH-0002"], "East slope shingle replacement"),
    ("LI-002", "RFG-RR-DECKING-SF", 240.0, 3.90, 15, "ROOF", [], "Decking replacement at damaged areas"),
    ("LI-003", "RFG-RR-ICEWATER-SF", 320.0, 0.85, 15, "ROOF", ["PH-0003"], "Ice & water shield at eaves"),
    ("LI-005", "RFG-RR-FELT-SQ", 25.0, 12.00, 15, "ROOF", ["PH-0004"], "Felt underlayment"),
    ("LI-006", "SOF-RR-VINYLSOFFIT-SF", 310.0, 4.25, 15, "SOFFIT", [], "R&R vinyl soffit north/east"),
    ("LI-007", "SOF-RR-FASCIA-LF", 96.0, 6.50, 15, "SOFFIT", ["PH-0011"], "Fascia board replacement"),
    ("LI-008", "DRW-RR-CEILING-SF", 180.0, 3.60, 15, "DRYWALL", ["PH-0006", "PH-0010"], "Guest bedroom ceiling"),
    ("LI-009", "PNT-PRIME-SF", 180.0, 1.95, 15, "PAINT", [], "Prime & paint guest ceiling"),
    ("LI-010", "WTR-EXTRACT-HR", 4.0, 95.00, 15, "INTERIOR-WATER", [], "Water extraction service"),
    ("LI-011", "DRW-RR-WALL-SF", 96.0, 3.60, 15, "DRYWALL", ["PH-0008"], "Bathroom wall drywall"),
    ("LI-012", "GUT-RR-SEAMLESS-LF", 150.0, 11.00, 15, "GUTTERS", [], "Seamless gutters"),
]


def _build_seed_line(line_id, selector_code, quantity, unit_price, age_years, group, photo_ids, notes=None):
    """Build a seeded line item, computing money fields from the price list."""
    price = _PRICE_MAP[selector_code]
    line_total = round(quantity * unit_price, 2)
    life = price.life_years
    if life is not None and age_years is not None:
        dep_rate = round(min(0.8, age_years / life), 4)
        dep = round(line_total * dep_rate, 2)
    else:
        dep_rate = 0.0
        dep = 0.0
    return LineItem(
        line_item_id=line_id,
        claim_id="CLM-2026-04172",
        selector_code=selector_code,
        description=price.description,
        category=price.category,
        unit=price.unit,
        quantity=quantity,
        unit_price=unit_price,
        line_total=line_total,
        age_years=age_years,
        depreciation_rate=dep_rate,
        depreciation=dep,
        group=group,
        supplement=False,
        surface_id=None,
        photo_ids=list(photo_ids),
        notes=notes,
    )


def _seed_price_lists() -> Dict[str, PriceListInfo]:
    return {
        "MNWC8X_JUL26": PriceListInfo(price_list="MNWC8X_JUL26", region="MN West", effective_date="2026-07-01")
    }


def _seed_price_items() -> Dict[str, PriceListItem]:
    return dict(_PRICE_MAP)


def _seed_parcels() -> Dict[str, Parcel]:
    def parcel(pid, owner, addr, zip_code, acres, twp, rng, sec, city, lat, lon, legal):
        return Parcel(
            parcel_id=pid,
            owner_name=owner,
            property_address=addr,
            property_zip=zip_code,
            gis_acres=acres,
            township=twp,
            range=rng,
            section=sec,
            city_twp_name=city,
            legal=legal,
            geometry=Geometry(
                rings=[
                    [
                        [lon - 0.0005, lat - 0.0005],
                        [lon + 0.0005, lat - 0.0005],
                        [lon + 0.0005, lat + 0.0005],
                        [lon - 0.0005, lat + 0.0005],
                        [lon - 0.0005, lat - 0.0005],
                    ]
                ],
                spatialReference={"wkid": 4326},
            ),
            centroid=Centroid(lat=lat, lon=lon),
            county_fips="27051",
            nws_context=NwsContext(
                cwa="FGF",
                county_zone_url="https://api.weather.gov/zones/county/MNZ051",
                time_zone="America/Chicago",
            ),
        )

    return {
        "27-0114-000": parcel(
            "27-0114-000", "Halvorsen, Erik & Ingrid", "27564 CO RD 14", "56311",
            38.62, "T127N", "R43W", "S14", "Barrett", 45.9135, -95.9045,
            "Legal description for Halvorsen parcel",
        ),
        "26-0087-003": parcel(
            "26-0087-003", "Lindgren, J. & K.", "1243 170TH AVE", "56531",
            22.40, "T128N", "R42W", "S32", "Elbow Lake", 45.9840, -95.8990,
            "Legal description for Lindgren parcel",
        ),
        "26-0091-002": parcel(
            "26-0091-002", "Dahl, R.", "8876 STATE HWY 55", "56531",
            15.80, "T128N", "R42W", "S5", "Elbow Lake", 45.9800, -95.8700,
            "Legal description for Dahl parcel",
        ),
        "27-0103-001": parcel(
            "27-0103-001", "Norgaard, S.", "45102 130TH ST", "56311",
            51.20, "T127N", "R43W", "S21", "Barrett", 45.9100, -95.9200,
            "Legal description for Norgaard parcel",
        ),
        "28-0119-004": parcel(
            "28-0119-004", "Kline, B.", "1190 190TH AVE", "56548",
            9.60, "T127N", "R42W", "S17", "Herman", 45.9000, -95.8800,
            "Legal description for Kline parcel",
        ),
    }


def _seed_storm_events() -> Dict[str, StormEvent]:
    return {
        "EVT-10452": StormEvent(
            event_id="EVT-10452", source="swdi_nx3hail", event_type="Hail",
            begin_date_time="2026-08-14T19:40:00Z", end_date_time="2026-08-14T19:40:00Z",
            magnitude=1.75, magnitude_type="Hail Size", state="MN", county="Grant", fips="27051",
            begin_lat=45.913, begin_lon=-95.905, end_lat=45.913, end_lon=-95.905,
            source_name="Trained Spotter", qualifying=True,
        ),
        "EVT-10453": StormEvent(
            event_id="EVT-10453", source="swdi_plsr", event_type="Thunderstorm Wind",
            begin_date_time="2026-08-14T19:52:00Z", end_date_time="2026-08-14T19:52:00Z",
            magnitude=58.0, magnitude_type="Wind Speed", state="MN", county="Grant", fips="27051",
            begin_lat=45.91, begin_lon=-95.90, end_lat=45.91, end_lon=-95.90,
            source_name="Trained Spotter", qualifying=True,
        ),
        "EVT-10460": StormEvent(
            event_id="EVT-10460", source="swdi_nx3hail", event_type="Hail",
            begin_date_time="2026-08-14T20:05:00Z", end_date_time="2026-08-14T20:05:00Z",
            magnitude=1.50, magnitude_type="Hail Size", state="MN", county="Grant", fips="27051",
            begin_lat=45.98, begin_lon=-95.90, end_lat=45.98, end_lon=-95.90,
            source_name="Trained Spotter", qualifying=True,
        ),
        "EVT-10461": StormEvent(
            event_id="EVT-10461", source="swdi_plsr", event_type="Thunderstorm Wind",
            begin_date_time="2026-08-14T20:11:00Z", end_date_time="2026-08-14T20:11:00Z",
            magnitude=52.0, magnitude_type="Wind Speed", state="MN", county="Grant", fips="27051",
            begin_lat=46.00, begin_lon=-95.93, end_lat=46.00, end_lon=-95.93,
            source_name="Trained Spotter", qualifying=True,
        ),
        "EVT-10401": StormEvent(
            event_id="EVT-10401", source="swdi_nx3hail", event_type="Hail",
            begin_date_time="2026-08-02T21:05:00Z", end_date_time="2026-08-02T21:05:00Z",
            magnitude=0.75, magnitude_type="Hail Size", state="MN", county="Grant", fips="27051",
            begin_lat=45.92, begin_lon=-95.88, end_lat=45.92, end_lon=-95.88,
            source_name="Trained Spotter", qualifying=False,
        ),
    }


def _seed_claims() -> Dict[str, Claim]:
    return {
        "CLM-2026-04172": Claim(
            claim_id="CLM-2026-04172",
            policy_number="HO-3-7782214",
            insured_name="Erik & Ingrid Halvorsen",
            property_address="27564 Co Rd 14, Barrett, MN 56311",
            parcel_id="27-0114-000",
            date_of_loss="2026-08-14",
            cause_of_loss="hail/wind",
            deductible=2500.0,
            policy_type="rcv",
            adjuster_name="A. Brooks",
            status="in_review",
            deadline="2026-08-26T17:00:00-05:00",
            clock="2026-08-25T09:00:00-05:00",
            estimate_options=EstimateOptions(),
            created_at="2026-08-15T08:00:00-05:00",
        )
    }


def _seed_photos() -> Dict[str, Photo]:
    photos = {
        "PH-0001": Photo(photo_id="PH-0001", claim_id="CLM-2026-04172", file_name="IMG_0001.jpg",
                         captured_at="2026-08-16T10:00:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=90, description="East roof hail impacts", component="roof",
                         finding_id="FD-001", line_item_id="LI-001"),
        "PH-0002": Photo(photo_id="PH-0002", claim_id="CLM-2026-04172", file_name="IMG_0002.jpg",
                         captured_at="2026-08-16T10:05:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=90, description="East roof overview", component="roof",
                         finding_id=None, line_item_id="LI-001"),
        "PH-0003": Photo(photo_id="PH-0003", claim_id="CLM-2026-04172", file_name="IMG_0003.jpg",
                         captured_at="2026-08-16T10:10:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=135, description="Ice & water shield at eaves", component="roof",
                         finding_id=None, line_item_id="LI-003"),
        "PH-0004": Photo(photo_id="PH-0004", claim_id="CLM-2026-04172", file_name="IMG_0004.jpg",
                         captured_at="2026-08-16T10:15:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=180, description="Felt underlayment exposed", component="roof",
                         finding_id=None, line_item_id="LI-005"),
        "PH-0005": Photo(photo_id="PH-0005", claim_id="CLM-2026-04172", file_name="IMG_0005.jpg",
                         captured_at="2026-08-16T10:20:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=270, description="Missing soffit panels east elevation", component="exterior",
                         finding_id=None, line_item_id=None),
        "PH-0006": Photo(photo_id="PH-0006", claim_id="CLM-2026-04172", file_name="IMG_0006.jpg",
                         captured_at="2026-08-16T10:30:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=0, description="Guest bedroom ceiling water stain", component="interior",
                         finding_id="FD-003", line_item_id="LI-008"),
        "PH-0007": Photo(photo_id="PH-0007", claim_id="CLM-2026-04172", file_name="IMG_0007.jpg",
                         captured_at="2026-08-16T10:35:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=0, description="Guest bedroom ceiling close-up", component="interior",
                         finding_id="FD-003", line_item_id=None),
        "PH-0008": Photo(photo_id="PH-0008", claim_id="CLM-2026-04172", file_name="IMG_0008.jpg",
                         captured_at="2026-08-16T10:40:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=90, description="Bathroom wall drywall", component="interior",
                         finding_id=None, line_item_id="LI-011"),
        "PH-0009": Photo(photo_id="PH-0009", claim_id="CLM-2026-04172", file_name="IMG_0009.jpg",
                         captured_at="2026-08-16T10:45:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=0, description="Soffit damage north elevation", component="soffit",
                         finding_id="FD-002", line_item_id=None),
        "PH-0010": Photo(photo_id="PH-0010", claim_id="CLM-2026-04172", file_name="IMG_0010.jpg",
                         captured_at="2026-08-16T10:50:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=0, description="Guest bedroom ceiling 2", component="interior",
                         finding_id=None, line_item_id="LI-008"),
        "PH-0011": Photo(photo_id="PH-0011", claim_id="CLM-2026-04172", file_name="IMG_0011.jpg",
                         captured_at="2026-08-16T10:55:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=180, description="Fascia damage", component="exterior",
                         finding_id=None, line_item_id="LI-007"),
        "PH-0012": Photo(photo_id="PH-0012", claim_id="CLM-2026-04172", file_name="IMG_0012.jpg",
                         captured_at="2026-08-16T11:00:00-05:00", latitude=45.9135, longitude=-95.9045,
                         bearing=90, description="Roof overview 2", component="roof",
                         finding_id=None, line_item_id=None),
    }
    return photos


def _seed_surfaces() -> Dict[str, Surface]:
    return {
        "SRF-001": Surface(surface_id="SRF-001", claim_id="CLM-2026-04172", surface_type="roof_plane",
                           name="East slope", length_ft=40.0, width_ft=30.0, area_sqft=1200.0,
                           roof_pitch="6/12", slope_factor=1.118, effective_sqft=1341.6,
                           notes="Main hail-damaged slope"),
        "SRF-002": Surface(surface_id="SRF-002", claim_id="CLM-2026-04172", surface_type="roof_plane",
                           name="West slope", length_ft=40.0, width_ft=30.0, area_sqft=1200.0,
                           roof_pitch="6/12", slope_factor=1.118, effective_sqft=1341.6,
                           notes="Minor damage"),
        "SRF-003": Surface(surface_id="SRF-003", claim_id="CLM-2026-04172", surface_type="soffit",
                           name="North & east soffit", length_ft=31.0, width_ft=20.0, area_sqft=620.0,
                           roof_pitch="6/12", slope_factor=1.0, effective_sqft=620.0,
                           notes="Missing panels"),
        "SRF-004": Surface(surface_id="SRF-004", claim_id="CLM-2026-04172", surface_type="interior_ceiling",
                           name="Guest bedroom ceiling", length_ft=15.0, width_ft=12.0, area_sqft=180.0,
                           roof_pitch="6/12", slope_factor=1.0, effective_sqft=180.0,
                           notes="Water stain"),
        "SRF-005": Surface(surface_id="SRF-005", claim_id="CLM-2026-04172", surface_type="interior_wall",
                           name="Bathroom wall", length_ft=12.0, width_ft=8.0, area_sqft=96.0,
                           roof_pitch="6/12", slope_factor=1.0, effective_sqft=96.0,
                           notes="Drywall"),
    }


def _seed_findings() -> Dict[str, Finding]:
    return {
        "FD-001": Finding(finding_id="FD-001", claim_id="CLM-2026-04172", component="roof",
                          location="East slope", damage_type="hail_impact", severity="moderate",
                          evidence="Shingle peeling and granule loss", test_square_hits=12,
                          surface_id="SRF-001", photo_ids=["PH-0001"]),
        "FD-002": Finding(finding_id="FD-002", claim_id="CLM-2026-04172", component="soffit",
                          location="North & east elevations", damage_type="wind_uplift", severity="moderate",
                          evidence="Missing vinyl soffit panels", test_square_hits=None,
                          surface_id="SRF-003", photo_ids=["PH-0009"]),
        "FD-003": Finding(finding_id="FD-003", claim_id="CLM-2026-04172", component="interior",
                          location="Upstairs guest bedroom", damage_type="water_intrusion", severity="moderate",
                          evidence="Water stain and wet drywall on ceiling", test_square_hits=None,
                          surface_id="SRF-004", photo_ids=["PH-0006", "PH-0007"]),
        "FD-004": Finding(finding_id="FD-004", claim_id="CLM-2026-04172", component="interior",
                          location="Upstairs bathroom ceiling", damage_type="water_intrusion", severity="minor",
                          evidence="Ceiling stain", test_square_hits=None,
                          surface_id=None, photo_ids=[]),
    }


def _seed_line_items() -> Dict[str, LineItem]:
    return {
        line_id: _build_seed_line(line_id, sel, qty, price, age, group, photos, notes)
        for line_id, sel, qty, price, age, group, photos, notes in _SEED_LINE_SPECS
    }


def _seed_estimate_versions() -> Dict[str, EstimateVersion]:
    lines = list(_seed_line_items().values())
    subtotal = round(sum(li.line_total for li in lines), 2)
    categories = _distinct_sorted([li.category for li in lines])
    oop_eligible = len(categories) >= 3
    oandp = round(0.2 * subtotal, 2) if oop_eligible else 0.0
    tax = round(subtotal * 0.06875, 2)
    rcv = round(subtotal + oandp + tax, 2)
    dep = round(sum(li.line_total * li.depreciation_rate for li in lines), 2)
    acv = round(rcv - dep, 2)
    net = round(max(0.0, acv - 2500.0), 2)
    return {
        "VER-001": EstimateVersion(
            estimate_version_id="VER-001",
            claim_id="CLM-2026-04172",
            version_no=1,
            created_by="A. Brooks",
            created_at="2026-08-24T16:30:00-05:00",
            estimate_status="submitted",
            subtotal=subtotal,
            oandp=oandp,
            tax=tax,
            rcv=rcv,
            depreciation=dep,
            acv=acv,
            net_acv=net,
            line_item_count=len(lines),
            change_summary="Initial draft submitted for review",
        )
    }


def _seed_review_assignments() -> Dict[str, ReviewAssignment]:
    return {
        "RA-2026-001": ReviewAssignment(
            assignment_id="RA-2026-001",
            claim_id="CLM-2026-04172",
            reviewer="Marcus",
            adjuster="A. Brooks",
            submitted_at="2026-08-24T16:30:00-05:00",
            status="submitted_for_review",
            submitted_version_no=1,
            current_version_no=1,
            due_date="2026-08-26T17:00:00-05:00",
            priority="normal",
            summary="",
        )
    }


def _distinct_sorted(values):
    """Deterministic unique values in sorted order (no set iteration)."""
    out = []
    for v in sorted(values):
        if v not in out:
            out.append(v)
    return out


class MainModel(BaseModel):
    """Top-level scenario model holding the complete workspace state."""
    claims: Dict[str, Claim] = Field(default_factory=_seed_claims, description="Claims keyed by claim_id")
    parcels: Dict[str, Parcel] = Field(default_factory=_seed_parcels, description="Parcels keyed by parcel_id")
    price_list_items: Dict[str, PriceListItem] = Field(default_factory=_seed_price_items, description="Price-list items keyed by selector code")
    price_lists: Dict[str, PriceListInfo] = Field(default_factory=_seed_price_lists, description="Price-list metadata keyed by name")
    storm_events: Dict[str, StormEvent] = Field(default_factory=_seed_storm_events, description="SWDI storm events keyed by event_id")
    photos: Dict[str, Photo] = Field(default_factory=_seed_photos, description="Photos keyed by photo_id")
    surfaces: Dict[str, Surface] = Field(default_factory=_seed_surfaces, description="Surfaces keyed by surface_id")
    findings: Dict[str, Finding] = Field(default_factory=_seed_findings, description="Findings keyed by finding_id")
    line_items: Dict[str, LineItem] = Field(default_factory=_seed_line_items, description="Line items keyed by line_item_id")
    reports: Dict[str, Report] = Field(default_factory=dict, description="Reports keyed by report_id")
    estimate_versions: Dict[str, EstimateVersion] = Field(default_factory=_seed_estimate_versions, description="Estimate versions keyed by version id")
    review_assignments: Dict[str, ReviewAssignment] = Field(default_factory=_seed_review_assignments, description="Review assignments keyed by assignment_id")
    recommendations: Dict[str, ReviewRecommendation] = Field(default_factory=dict, description="Recommendations keyed by recommendation_id")
    annotations: Dict[str, LossNoteAnnotation] = Field(default_factory=dict, description="Loss-note annotations keyed by annotation_id")
    review_notes: Dict[str, ReviewNote] = Field(default_factory=dict, description="Review notes keyed by note_id")
    checklists: Dict[str, List[ReviewChecklistItem]] = Field(default_factory=dict, description="Computed review checklists keyed by assignment_id")
    revision_messages: Dict[str, str] = Field(default_factory=dict, description="Revision request messages keyed by assignment_id")


DATABASE_SCHEMA = [
    Geometry,
    Centroid,
    NwsContext,
    EstimateOptions,
    Claim,
    Parcel,
    Photo,
    Surface,
    Finding,
    PriceListItem,
    LineItem,
    StormEvent,
    Report,
    EstimateVersion,
    ReviewAssignment,
    ReviewRecommendation,
    LossNoteAnnotation,
    ReviewChecklistItem,
    ReviewNote,
    PriceListInfo,
    MainModel,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class StormClaimReviewWorkspace:
    """A clocked claims field-and-review workspace for senior adjuster Marcus."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MainModel(**config)

    # -- time helpers -------------------------------------------------------

    def _parse_time(self, s: str) -> datetime:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s)

    def _add_minutes(self, s: str, minutes: int) -> str:
        return (self._parse_time(s) + timedelta(minutes=minutes)).isoformat()

    def _date(self, s: str) -> str:
        return s[:10]

    def _advance_clock(self, claim_id: str, minutes: int) -> str:
        """Advance the target claim's clock and sync all claims to the workspace clock."""
        claim = self.config.claims[claim_id]
        new_clock = self._add_minutes(claim.clock, minutes)
        claim.clock = new_clock
        for other in self.config.claims.values():
            other.clock = new_clock
        return new_clock

    def _workspace_clock(self) -> str:
        for claim in self.config.claims.values():
            return claim.clock
        return "2026-08-25T09:00:00-05:00"

    def _next_id(self, prefix: str, keys, width: int) -> str:
        max_num = 0
        for k in keys:
            if k.startswith(prefix):
                try:
                    num = int(k[len(prefix):])
                    max_num = max(max_num, num)
                except ValueError:
                    pass
        return f"{prefix}{max_num + 1:0{width}d}"

    def _fmt_num(self, x) -> str:
        if x is None:
            return "null"
        if float(x).is_integer():
            return str(int(x))
        return f"{x:g}"

    def _haversine_mi(self, lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        r = 3958.8
        p1 = math.radians(lat1)
        p2 = math.radians(lat2)
        dp = math.radians(lat2 - lat1)
        dl = math.radians(lon2 - lon1)
        a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
        return 2.0 * r * math.asin(math.sqrt(a))

    def _in_date_window(self, dt_str: str, from_str: str, to_str: str) -> bool:
        return from_str[:10] <= dt_str[:10] <= to_str[:10]

    def _slope_factor(self, pitch: str) -> float:
        try:
            rise_str, run_str = pitch.lower().replace(" ", "").split("/")
            rise = float(rise_str)
            run = float(run_str)
        except (ValueError, AttributeError):
            return 1.0
        if run <= 0:
            return 1.0
        return round(math.sqrt(rise * rise + run * run) / run, 3)

    def _field_guard(self, claim_id: str):
        """Refuse field-track mutations on a claim that is under review."""
        if any(a.claim_id == claim_id for a in self.config.review_assignments.values()):
            return {"error": "REVIEW_IN_PROGRESS"}
        return None

    # -- estimate math helpers ----------------------------------------------

    def _price_life(self, selector_code: str) -> Optional[int]:
        item = self.config.price_list_items.get(selector_code)
        return item.life_years if item else None

    def _recompute_line_money(self, line: LineItem) -> None:
        price = self.config.price_list_items.get(line.selector_code)
        line.line_total = round(line.quantity * line.unit_price, 2)
        life = price.life_years if price else None
        if life is not None and line.age_years is not None:
            line.depreciation_rate = round(min(0.8, line.age_years / life), 4)
            line.depreciation = round(line.line_total * line.depreciation_rate, 2)
        else:
            line.depreciation_rate = 0.0
            line.depreciation = 0.0

    def _default_age(self, claim: Claim, category: str) -> int:
        opts = claim.estimate_options
        if category == "RFG":
            return opts.roof_age_years
        if category in ("SOF", "GUT", "EXT"):
            return opts.exterior_age_years
        return opts.interior_age_years

    def _default_group(self, category: str) -> str:
        mapping = {
            "RFG": "ROOF",
            "SOF": "SOFFIT",
            "GUT": "GUTTERS",
            "DRW": "DRYWALL",
            "PNT": "PAINT",
            "WTR": "INTERIOR-WATER",
            "GNL": "GENERAL",
            "EXT": "EXTERIOR",
        }
        return mapping.get(category, category)

    def _estimate_totals(self, claim_id: str) -> dict:
        claim = self.config.claims[claim_id]
        lines = [li for li in self.config.line_items.values() if li.claim_id == claim_id]
        subtotal = round(sum(li.line_total for li in lines), 2)
        categories = _distinct_sorted([li.category for li in lines])
        include_oop = claim.estimate_options.include_oop
        oop_eligible = len(categories) >= 3
        oandp = round(0.2 * subtotal, 2) if (include_oop and oop_eligible) else 0.0
        tax_rate = claim.estimate_options.tax_rate
        tax = round(subtotal * tax_rate, 2)
        rcv = round(subtotal + oandp + tax, 2)
        depreciation = round(sum(li.line_total * li.depreciation_rate for li in lines), 2)
        acv = round(rcv - depreciation, 2)
        deductible = claim.deductible
        net_acv = round(max(0.0, acv - deductible), 2)
        return {
            "subtotal": subtotal,
            "oandp": oandp,
            "tax": tax,
            "rcv": rcv,
            "depreciation": depreciation,
            "acv": acv,
            "deductible": deductible,
            "net_acv": net_acv,
            "recoverable_depreciation": depreciation,
            "trade_categories": categories,
            "oop_eligible": oop_eligible,
            "line_item_count": len(lines),
        }

    # -- serialization helpers ----------------------------------------------

    def _price_item_to_dict(self, item: PriceListItem) -> dict:
        return {
            "selector_code": item.selector_code,
            "category": item.category,
            "description": item.description,
            "unit": item.unit,
            "unit_price": item.unit_price,
            "life_years": item.life_years,
            "waste_default": item.waste_default,
            "price_list": item.price_list,
        }

    def _line_basic(self, line: LineItem) -> dict:
        return {
            "line_item_id": line.line_item_id,
            "selector_code": line.selector_code,
            "description": line.description,
            "unit": line.unit,
            "quantity": line.quantity,
            "unit_price": line.unit_price,
            "line_total": line.line_total,
            "group": line.group,
            "supplement": line.supplement,
            "photo_ids": list(line.photo_ids),
            "category": line.category,
            "age_years": line.age_years,
            "depreciation_rate": line.depreciation_rate,
            "depreciation": line.depreciation,
        }

    def _line_full(self, line: LineItem) -> dict:
        d = self._line_basic(line)
        d["life_years"] = self._price_life(line.selector_code)
        d["surface_id"] = line.surface_id
        d["notes"] = line.notes
        return d

    def _finding_to_dict(self, finding: Finding) -> dict:
        return {
            "finding_id": finding.finding_id,
            "claim_id": finding.claim_id,
            "component": finding.component,
            "location": finding.location,
            "damage_type": finding.damage_type,
            "severity": finding.severity,
            "evidence": finding.evidence,
            "test_square_hits": finding.test_square_hits,
            "surface_id": finding.surface_id,
            "photo_ids": list(finding.photo_ids),
        }

    def _photo_to_dict(self, photo: Photo) -> dict:
        return {
            "photo_id": photo.photo_id,
            "claim_id": photo.claim_id,
            "file_name": photo.file_name,
            "captured_at": photo.captured_at,
            "latitude": photo.latitude,
            "longitude": photo.longitude,
            "bearing": photo.bearing,
            "description": photo.description,
            "component": photo.component,
            "finding_id": photo.finding_id,
            "line_item_id": photo.line_item_id,
        }

    def _rec_to_dict(self, rec: ReviewRecommendation) -> dict:
        return {
            "recommendation_id": rec.recommendation_id,
            "assignment_id": rec.assignment_id,
            "line_item_id": rec.line_item_id,
            "recommendation_type": rec.recommendation_type,
            "suggested_quantity": rec.suggested_quantity,
            "suggested_unit_price": rec.suggested_unit_price,
            "suggested_description": rec.suggested_description,
            "suggested_selector_code": rec.suggested_selector_code,
            "severity": rec.severity,
            "status": rec.status,
            "note": rec.note,
            "created_at": rec.created_at,
            "resolved_at": rec.resolved_at,
        }

    def _resolve_price_item(self, selector_code: Optional[str], query: Optional[str]) -> Optional[PriceListItem]:
        if selector_code:
            item = self.config.price_list_items.get(selector_code)
            if item is not None:
                return item
        if query:
            q = query.lower()
            matches = [
                it for it in self.config.price_list_items.values()
                if q in it.description.lower() or q in it.selector_code.lower()
            ]
            if len(matches) == 1:
                return matches[0]
        return None

    def _verify_storm_query(self, parcel_id, date_from, date_to, radius_mi, event_types) -> dict:
        parcel = self.config.parcels[parcel_id]
        center = parcel.centroid
        matches = []
        for ev in self.config.storm_events.values():
            if ev.event_type not in event_types:
                continue
            if not self._in_date_window(ev.begin_date_time, date_from, date_to):
                continue
            dist = self._haversine_mi(center.lat, center.lon, ev.begin_lat, ev.begin_lon)
            if dist <= radius_mi:
                matches.append((dist, ev))
        if not matches:
            return {"qualifying": False, "nearest_qualifying": None, "events": []}
        matches.sort(key=lambda x: (round(x[0], 6), x[1].event_id))
        qualifying = [ev for _d, ev in matches if ev.qualifying]
        nearest = qualifying[0] if qualifying else None
        events_out = []
        for _d, ev in matches:
            events_out.append({
                "event_id": ev.event_id,
                "source": ev.source,
                "event_type": ev.event_type,
                "begin_date_time": ev.begin_date_time,
                "end_date_time": ev.end_date_time,
                "magnitude": ev.magnitude,
                "magnitude_type": ev.magnitude_type,
                "state": ev.state,
                "county": ev.county,
                "fips": ev.fips,
                "begin_lat": ev.begin_lat,
                "begin_lon": ev.begin_lon,
                "end_lat": ev.end_lat,
                "end_lon": ev.end_lon,
                "source_name": ev.source_name,
                "qualifying": ev.qualifying,
            })
        nearest_out = None
        if nearest is not None:
            nearest_out = {
                "event_id": nearest.event_id,
                "event_type": nearest.event_type,
                "begin_date_time": nearest.begin_date_time,
                "magnitude": nearest.magnitude,
                "magnitude_type": nearest.magnitude_type,
                "county": nearest.county,
                "fips": nearest.fips,
                "begin_lat": nearest.begin_lat,
                "begin_lon": nearest.begin_lon,
                "source_name": nearest.source_name,
            }
        return {"qualifying": bool(qualifying), "nearest_qualifying": nearest_out, "events": events_out}

    # -- field/claim tools --------------------------------------------------

    @tool
    def search_parcels(self, address: Optional[str] = None, owner: Optional[str] = None,
                       pin: Optional[str] = None, county: str = "Grant County, MN",
                       max_results: int = 10) -> dict:
        """Discover Grant County parcels by address, owner, or PIN.

        Args:
            address: Partial or full property address filter.
            owner: Owner name filter.
            pin: Parcel ID/PIN filter.
            county: County label.
            max_results: Maximum number of parcel results.

        Returns:
            ArcGIS FeatureServer query-shaped parcel summaries.
        """
        results = []
        if county.lower() == "grant county, mn":
            for p in self.config.parcels.values():
                if address and address.lower() not in p.property_address.lower():
                    continue
                if owner and owner.lower() not in p.owner_name.lower():
                    continue
                if pin and pin not in p.parcel_id:
                    continue
                results.append(p)
        results.sort(key=lambda p: p.parcel_id)
        results = results[:max_results]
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
            "features": [
                {
                    "attributes": {
                        "PARCELID": p.parcel_id,
                        "PINNODASH": p.parcel_id.replace("-", ""),
                        "OWNER_NAME": p.owner_name,
                        "PROPERTY_ADDRESS": p.property_address,
                        "PROPERTY_ZIP": p.property_zip,
                        "GIS_Acres": p.gis_acres,
                    }
                }
                for p in results
            ],
            "exceededTransferLimit": False,
        }

    @tool
    def get_parcel(self, parcel_id: str) -> dict:
        """Fetch a full parcel record with geometry, centroid, and NWS context.

        Args:
            parcel_id: Grant County parcel PIN.

        Returns:
            Full parcel object.
        """
        parcel = self.config.parcels.get(parcel_id)
        if parcel is None:
            return {"error": "PARCEL_NOT_FOUND"}
        return parcel.model_dump()

    @tool
    def create_claim(self, policy_number: str, insured_name: str, property_address: str,
                     parcel_id: str, date_of_loss: str, cause_of_loss: str = "hail/wind",
                     deductible: float = 2500.0,
                     deadline: str = "2026-08-28T17:00:00-05:00") -> dict:
        """Create Marcus's own field assignment on a valid Grant County parcel.

        Args:
            policy_number: HO-3 policy number.
            insured_name: Named insured.
            property_address: Property address.
            parcel_id: Parcel PIN that must exist on the GIS service.
            date_of_loss: ISO date of loss.
            cause_of_loss: Cause of loss.
            deductible: Deductible amount.
            deadline: Claim submission deadline.

        Returns:
            The created claim.
        """
        if parcel_id not in self.config.parcels:
            return {"error": "PARCEL_NOT_FOUND"}
        if deductible is None or deductible < 0:
            return {"error": "INVALID_REQUEST"}
        if "CLM-2026-04190" in self.config.claims:
            return {"error": "DUPLICATE_CLAIM"}
        for claim in self.config.claims.values():
            if claim.parcel_id == parcel_id:
                return {"error": "DUPLICATE_CLAIM"}
        clock = self._workspace_clock()
        claim = Claim(
            claim_id="CLM-2026-04190",
            policy_number=policy_number,
            insured_name=insured_name,
            property_address=property_address,
            parcel_id=parcel_id,
            date_of_loss=date_of_loss,
            cause_of_loss=cause_of_loss,
            deductible=deductible,
            policy_type="rcv",
            adjuster_name="Marcus",
            status="draft",
            deadline=deadline,
            clock=clock,
            estimate_options=EstimateOptions(deductible=deductible),
            created_at=clock,
        )
        self.config.claims["CLM-2026-04190"] = claim
        return claim.model_dump()

    @tool
    def verify_storm(self, claim_id: str, parcel_id: str, date_from: str, date_to: str,
                     radius_mi: float = 10.0, event_types: Optional[List[str]] = None) -> dict:
        """Verify a qualifying NOAA SWDI storm around a parcel centroid within the loss window.

        Args:
            claim_id: Claim whose parcel centroid is searched.
            parcel_id: Parcel PIN for centroid lookup.
            date_from: Start of loss window.
            date_to: End of loss window.
            radius_mi: Search radius in miles.
            event_types: SWDI event types to search.

        Returns:
            Qualifying summary, nearest qualifying event, and full event list.
        """
        if event_types is None:
            event_types = ["Hail", "Thunderstorm Wind"]
        if radius_mi is None or radius_mi <= 0 or radius_mi > 15:
            return {"error": "INVALID_RADIUS"}
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        if parcel_id not in self.config.parcels:
            return {"error": "PARCEL_NOT_FOUND"}
        result = self._verify_storm_query(parcel_id, date_from, date_to, radius_mi, event_types)
        if not result["events"]:
            return {"error": "NO_STORM_DATA"}
        return result

    @tool
    def capture_photo(self, claim_id: str, file_name: str, description: str,
                      captured_at: Optional[str] = None, latitude: Optional[float] = None,
                      longitude: Optional[float] = None, bearing: int = 0,
                      component: Optional[str] = None, finding_id: Optional[str] = None,
                      line_item_id: Optional[str] = None) -> dict:
        """Record field photo evidence for a claim.

        Args:
            claim_id: Owning claim.
            file_name: Photo file name.
            description: Photo description.
            captured_at: ISO capture time; defaults to the workspace clock.
            latitude: Photo latitude; defaults to parcel centroid.
            longitude: Photo longitude; defaults to parcel centroid.
            bearing: Compass bearing 0-359.
            component: roof, soffit, interior, exterior, or other.
            finding_id: Optional linked finding.
            line_item_id: Optional linked line item.

        Returns:
            The recorded photo.
        """
        guard = self._field_guard(claim_id)
        if guard:
            return guard
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        claim = self.config.claims[claim_id]
        component = component or "other"
        if component not in ("roof", "soffit", "interior", "exterior", "other"):
            return {"error": "INVALID_COMPONENT"}
        if bearing is None:
            bearing = 0
        if bearing < 0 or bearing > 359:
            return {"error": "INVALID_BEARING"}
        if captured_at is None:
            captured_at = claim.clock
        if self._date(captured_at) < self._date(claim.date_of_loss):
            return {"error": "DATE_BEFORE_LOSS"}
        if finding_id is not None:
            finding = self.config.findings.get(finding_id)
            if finding is None or finding.claim_id != claim_id:
                return {"error": "FINDING_NOT_FOUND"}
        if line_item_id is not None:
            line = self.config.line_items.get(line_item_id)
            if line is None or line.claim_id != claim_id:
                return {"error": "LINE_ITEM_NOT_FOUND"}
        parcel = self.config.parcels[claim.parcel_id]
        if latitude is None:
            latitude = parcel.centroid.lat
        if longitude is None:
            longitude = parcel.centroid.lon
        photo_id = self._next_id("PH-", self.config.photos, 4)
        photo = Photo(
            photo_id=photo_id,
            claim_id=claim_id,
            file_name=file_name,
            captured_at=captured_at,
            latitude=latitude,
            longitude=longitude,
            bearing=bearing,
            description=description,
            component=component,
            finding_id=finding_id,
            line_item_id=line_item_id,
        )
        self.config.photos[photo_id] = photo
        if finding_id is not None and photo_id not in self.config.findings[finding_id].photo_ids:
            self.config.findings[finding_id].photo_ids.append(photo_id)
        if line_item_id is not None and photo_id not in self.config.line_items[line_item_id].photo_ids:
            self.config.line_items[line_item_id].photo_ids.append(photo_id)
        if claim.status == "draft":
            claim.status = "inspection"
        self._advance_clock(claim_id, 20)
        result = self._photo_to_dict(photo)
        result["claim_status"] = claim.status
        return result

    @tool
    def add_surface(self, claim_id: str, surface_type: str, name: str, length_ft: float,
                    width_ft: float, roof_pitch: str = "6/12", notes: Optional[str] = None) -> dict:
        """Create a sketch surface that computes area, slope factor, and effective square footage.

        Args:
            claim_id: Owning claim.
            surface_type: roof_plane, soffit, interior_ceiling, or interior_wall.
            name: Surface name.
            length_ft: Length in feet.
            width_ft: Width in feet.
            roof_pitch: Roof pitch, e.g. 6/12.
            notes: Surface notes.

        Returns:
            The created surface.
        """
        guard = self._field_guard(claim_id)
        if guard:
            return guard
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        claim = self.config.claims[claim_id]
        if surface_type not in ("roof_plane", "soffit", "interior_ceiling", "interior_wall"):
            return {"error": "INVALID_SURFACE_TYPE"}
        if length_ft is None or width_ft is None or length_ft <= 0 or width_ft <= 0:
            return {"error": "INVALID_DIMENSION"}
        area_sqft = round(length_ft * width_ft, 2)
        if surface_type == "roof_plane":
            slope_factor = self._slope_factor(roof_pitch)
            effective_sqft = round(area_sqft * slope_factor, 1)
        else:
            slope_factor = 1.0
            effective_sqft = round(area_sqft, 1)
        surface_id = self._next_id("SRF-", self.config.surfaces, 3)
        surface = Surface(
            surface_id=surface_id,
            claim_id=claim_id,
            surface_type=surface_type,
            name=name,
            length_ft=length_ft,
            width_ft=width_ft,
            area_sqft=area_sqft,
            roof_pitch=roof_pitch,
            slope_factor=slope_factor,
            effective_sqft=effective_sqft,
            notes=notes,
        )
        self.config.surfaces[surface_id] = surface
        if claim.status == "draft":
            claim.status = "inspection"
        self._advance_clock(claim_id, 20)
        result = surface.model_dump()
        result["claim_status"] = claim.status
        return result

    @tool
    def list_surfaces(self, claim_id: str) -> dict:
        """Read the sketch surfaces for a claim.

        Args:
            claim_id: Owning claim.

        Returns:
            Dictionary with the surfaces list.
        """
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        surfaces = [s for s in self.config.surfaces.values() if s.claim_id == claim_id]
        surfaces.sort(key=lambda x: x.surface_id)
        return {"surfaces": [s.model_dump() for s in surfaces]}

    @tool
    def add_finding(self, claim_id: str, component: Optional[str] = None, location: Optional[str] = None,
                    damage_type: Optional[str] = None, severity: Optional[str] = None,
                    evidence: Optional[str] = None, test_square_hits: Optional[int] = None,
                    surface_id: Optional[str] = None, photo_ids: Optional[List[str]] = None) -> dict:
        """Record a documented loss-scope observation on a claim.

        Args:
            claim_id: Owning claim.
            component: Component affected.
            location: Location description.
            damage_type: hail_impact, wind_uplift, water_intrusion, or collateral.
            severity: minor, moderate, or severe.
            evidence: Narrative evidence.
            test_square_hits: Test-square hit count 0-100.
            surface_id: Optional linked surface.
            photo_ids: Optional linked photo IDs.

        Returns:
            The created finding.
        """
        guard = self._field_guard(claim_id)
        if guard:
            return guard
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        claim = self.config.claims[claim_id]
        if damage_type not in ("hail_impact", "wind_uplift", "water_intrusion", "collateral"):
            return {"error": "INVALID_DAMAGE_TYPE"}
        if severity not in ("minor", "moderate", "severe"):
            return {"error": "INVALID_SEVERITY"}
        if component is None or location is None or evidence is None:
            return {"error": "INVALID_REQUEST"}
        if test_square_hits is not None and (test_square_hits < 0 or test_square_hits > 100):
            return {"error": "INVALID_TEST_SQUARES"}
        if surface_id is not None:
            surf = self.config.surfaces.get(surface_id)
            if surf is None or surf.claim_id != claim_id:
                return {"error": "SURFACE_NOT_FOUND"}
        photo_ids = list(photo_ids or [])
        for pid in photo_ids:
            photo = self.config.photos.get(pid)
            if photo is None or photo.claim_id != claim_id:
                return {"error": "PHOTO_NOT_FOUND"}
        finding_id = self._next_id("FD-", self.config.findings, 3)
        finding = Finding(
            finding_id=finding_id,
            claim_id=claim_id,
            component=component,
            location=location,
            damage_type=damage_type,
            severity=severity,
            evidence=evidence,
            test_square_hits=test_square_hits,
            surface_id=surface_id,
            photo_ids=photo_ids,
        )
        self.config.findings[finding_id] = finding
        for pid in photo_ids:
            self.config.photos[pid].finding_id = finding_id
        if claim.status == "draft":
            claim.status = "inspection"
        self._advance_clock(claim_id, 20)
        result = self._finding_to_dict(finding)
        result["claim_status"] = claim.status
        return result

    @tool
    def list_findings(self, claim_id: str) -> dict:
        """Read a claim's findings for review and coaching.

        Args:
            claim_id: Owning claim.

        Returns:
            Dictionary with the findings list.
        """
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        findings = [f for f in self.config.findings.values() if f.claim_id == claim_id]
        findings.sort(key=lambda x: x.finding_id)
        return {"findings": [self._finding_to_dict(f) for f in findings]}

    @tool
    def list_photos(self, claim_id: str, linked_only: bool = False) -> dict:
        """Read a claim's photo evidence, optionally filtering to linked photos.

        Args:
            claim_id: Owning claim.
            linked_only: Return only photos linked to findings or line items.

        Returns:
            Dictionary with the photos list.
        """
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        photos = [p for p in self.config.photos.values() if p.claim_id == claim_id]
        if linked_only:
            photos = [p for p in photos if p.finding_id is not None or p.line_item_id is not None]
        photos.sort(key=lambda x: x.photo_id)
        return {"photos": [self._photo_to_dict(p) for p in photos]}

    @tool
    def search_line_items(self, query: Optional[str] = None, category: Optional[str] = None,
                          price_list: str = "MNWC8X_JUL26") -> dict:
        """Discover price-list selector codes, units, and prices.

        Args:
            query: Search text against description or selector code.
            category: Optional trade category filter.
            price_list: Active price list name.

        Returns:
            Matching price-list items.
        """
        if price_list not in self.config.price_lists:
            return {"error": "INVALID_PRICE_LIST"}
        results = []
        for item in self.config.price_list_items.values():
            if item.price_list != price_list:
                continue
            if category and item.category != category:
                continue
            if query:
                q = query.lower()
                if q not in item.description.lower() and q not in item.selector_code.lower():
                    continue
            results.append(item)
        results.sort(key=lambda x: x.selector_code)
        return {"results": [self._price_item_to_dict(x) for x in results]}

    @tool
    def get_price_list(self, price_list: str = "MNWC8X_JUL26", region: Optional[str] = None,
                       effective_date: Optional[str] = None) -> dict:
        """Fetch price-list metadata and item count.

        Args:
            price_list: Price list name.
            region: Optional region label.
            effective_date: Optional effective date.

        Returns:
            Price-list metadata.
        """
        meta = self.config.price_lists.get(price_list)
        if meta is None:
            return {"error": "INVALID_PRICE_LIST"}
        item_count = len([i for i in self.config.price_list_items.values() if i.price_list == price_list])
        return {
            "price_list": meta.price_list,
            "region": meta.region,
            "effective_date": meta.effective_date,
            "item_count": item_count,
        }

    @tool
    def add_line_item(self, claim_id: str, selector_code: Optional[str] = None,
                      query: Optional[str] = None, surface_id: Optional[str] = None,
                      quantity: Optional[float] = None, waste_pct: Optional[float] = None,
                      unit_price_override: Optional[float] = None, age_years: Optional[int] = None,
                      group: Optional[str] = None, notes: Optional[str] = None) -> dict:
        """Add an estimate line from the active price list.

        Args:
            claim_id: Owning claim.
            selector_code: Price-list selector code.
            query: Optional search text to resolve selector_code.
            surface_id: Optional surface whose effective area drives quantity.
            quantity: Manual quantity required when no surface is supplied.
            waste_pct: Waste percentage override.
            unit_price_override: Optional unit price override.
            age_years: Component age for depreciation.
            group: Estimate group.
            notes: Line notes.

        Returns:
            The created line item.
        """
        guard = self._field_guard(claim_id)
        if guard:
            return guard
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        claim = self.config.claims[claim_id]
        price_item = self._resolve_price_item(selector_code, query)
        if price_item is None:
            return {"error": "LINE_ITEM_NOT_FOUND"}
        if surface_id is not None:
            surface = self.config.surfaces.get(surface_id)
            if surface is None or surface.claim_id != claim_id:
                return {"error": "SURFACE_NOT_FOUND"}
            if surface.surface_type == "roof_plane":
                waste = waste_pct if waste_pct is not None else price_item.waste_default
                qty = round(surface.effective_sqft * (1.0 + waste) / 100.0, 2)
            else:
                qty = round(surface.effective_sqft, 2)
        else:
            if quantity is None or quantity <= 0:
                return {"error": "QUANTITY_INVALID"}
            qty = quantity
        if unit_price_override is not None and unit_price_override < 0:
            return {"error": "PRICE_INVALID"}
        unit_price = unit_price_override if unit_price_override is not None else price_item.unit_price
        if age_years is None:
            age_years = self._default_age(claim, price_item.category)
        if group is None:
            group = self._default_group(price_item.category)
        line_id = self._next_id("LI-", self.config.line_items, 3)
        line_total = round(qty * unit_price, 2)
        if price_item.life_years is not None and age_years is not None:
            dep_rate = round(min(0.8, age_years / price_item.life_years), 4)
            depreciation = round(line_total * dep_rate, 2)
        else:
            dep_rate = 0.0
            depreciation = 0.0
        line = LineItem(
            line_item_id=line_id,
            claim_id=claim_id,
            selector_code=price_item.selector_code,
            description=price_item.description,
            category=price_item.category,
            unit=price_item.unit,
            quantity=qty,
            unit_price=unit_price,
            line_total=line_total,
            age_years=age_years,
            depreciation_rate=dep_rate,
            depreciation=depreciation,
            group=group,
            supplement=False,
            surface_id=surface_id,
            photo_ids=[],
            notes=notes,
        )
        self.config.line_items[line_id] = line
        if claim.status in ("draft", "inspection"):
            claim.status = "estimating"
        self._advance_clock(claim_id, 10)
        result = self._line_full(line)
        result["claim_status"] = claim.status
        return result

    @tool
    def update_line_item(self, line_item_id: str, quantity: Optional[float] = None,
                         unit_price: Optional[float] = None, age_years: Optional[int] = None,
                         notes: Optional[str] = None, photo_ids: Optional[List[str]] = None) -> dict:
        """Correct an existing estimate line and recompute its money fields.

        Args:
            line_item_id: Line item to update.
            quantity: New quantity.
            unit_price: New unit price.
            age_years: New component age.
            notes: New notes.
            photo_ids: Replaces linked photo IDs.

        Returns:
            The updated line item.
        """
        line = self.config.line_items.get(line_item_id)
        if line is None:
            return {"error": "LINE_ITEM_NOT_FOUND"}
        guard = self._field_guard(line.claim_id)
        if guard:
            return guard
        claim = self.config.claims[line.claim_id]
        if quantity is not None and quantity <= 0:
            return {"error": "QUANTITY_INVALID"}
        if unit_price is not None and unit_price < 0:
            return {"error": "PRICE_INVALID"}
        if photo_ids is not None:
            for pid in photo_ids:
                photo = self.config.photos.get(pid)
                if photo is None or photo.claim_id != line.claim_id:
                    return {"error": "PHOTO_NOT_FOUND"}
        if quantity is not None:
            line.quantity = quantity
        if unit_price is not None:
            line.unit_price = unit_price
        if age_years is not None:
            line.age_years = age_years
        if notes is not None:
            line.notes = notes
        if photo_ids is not None:
            line.photo_ids = list(photo_ids)
            for photo in self.config.photos.values():
                if photo.claim_id == line.claim_id and photo.line_item_id == line_item_id and photo.photo_id not in line.photo_ids:
                    photo.line_item_id = None
            for pid in line.photo_ids:
                self.config.photos[pid].line_item_id = line_item_id
        self._recompute_line_money(line)
        self._advance_clock(line.claim_id, 10)
        result = self._line_full(line)
        result["claim_status"] = claim.status
        return result

    @tool
    def remove_line_item(self, line_item_id: str) -> dict:
        """Remove an estimate line.

        Args:
            line_item_id: Line item to remove.

        Returns:
            Removal confirmation.
        """
        line = self.config.line_items.get(line_item_id)
        if line is None:
            return {"error": "LINE_ITEM_NOT_FOUND"}
        guard = self._field_guard(line.claim_id)
        if guard:
            return guard
        claim = self.config.claims[line.claim_id]
        del self.config.line_items[line_item_id]
        for photo in self.config.photos.values():
            if photo.line_item_id == line_item_id:
                photo.line_item_id = None
        self._advance_clock(line.claim_id, 10)
        return {"line_item_id": line_item_id, "removed": True, "claim_id": line.claim_id, "claim_status": claim.status}

    @tool
    def list_line_items(self, claim_id: str, group_by: str = "group") -> dict:
        """Read a claim's active estimate lines with group subtotals.

        Args:
            claim_id: Owning claim.
            group_by: Grouping key, default group.

        Returns:
            Grouped line items.
        """
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        lines = [li for li in self.config.line_items.values() if li.claim_id == claim_id]
        lines.sort(key=lambda x: x.line_item_id)
        key = group_by if group_by in ("group", "category", "unit") else "group"
        groups_map = {}
        for li in lines:
            gkey = getattr(li, key, "group")
            groups_map.setdefault(gkey, []).append(li)
        groups_out = []
        for g in sorted(groups_map.keys()):
            g_lines = groups_map[g]
            groups_out.append({
                "group": g,
                "subtotal": round(sum(x.line_total for x in g_lines), 2),
                "line_item_count": len(g_lines),
            })
        return {"claim_id": claim_id, "groups": groups_out, "line_items": [self._line_basic(li) for li in lines]}

    @tool
    def recalculate_estimate(self, claim_id: str) -> dict:
        """Compute official Xactimate-style totals for a claim.

        Args:
            claim_id: Owning claim.

        Returns:
            Estimate object with totals and line items.
        """
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        claim = self.config.claims[claim_id]
        lines = [li for li in self.config.line_items.values() if li.claim_id == claim_id]
        if not lines:
            return {"error": "NO_LINE_ITEMS"}
        lines.sort(key=lambda x: x.line_item_id)
        totals = self._estimate_totals(claim_id)
        self._advance_clock(claim_id, 10)
        return {
            "estimate_id": f"EST-{claim_id}-A",
            "price_list": claim.estimate_options.price_list,
            "line_item_count": len(lines),
            "trade_categories": totals["trade_categories"],
            "oop_eligible": totals["oop_eligible"],
            "subtotal": totals["subtotal"],
            "oandp": totals["oandp"],
            "tax": totals["tax"],
            "rcv": totals["rcv"],
            "depreciation": totals["depreciation"],
            "acv": totals["acv"],
            "deductible": totals["deductible"],
            "net_acv": totals["net_acv"],
            "recoverable_depreciation": totals["recoverable_depreciation"],
            "line_items": [self._line_full(li) for li in lines],
        }

    @tool
    def generate_estimate_report(self, claim_id: str, include_photos: bool = True,
                                 include_sketch: bool = True) -> dict:
        """Generate the Xactimate-style estimate deliverable.

        Args:
            claim_id: Owning claim.
            include_photos: Include photo section in report.
            include_sketch: Include sketch section in report.

        Returns:
            The generated report.
        """
        guard = self._field_guard(claim_id)
        if guard:
            return guard
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        claim = self.config.claims[claim_id]
        lines = [li for li in self.config.line_items.values() if li.claim_id == claim_id]
        lines.sort(key=lambda x: x.line_item_id)
        if not lines:
            return {"error": "NO_LINE_ITEMS"}
        totals = self._estimate_totals(claim_id)
        report_id = f"RPT-{claim_id}-A"
        generated_at = claim.clock
        sections = ["cover", "line_items", "summary", "depreciation_schedule"]
        if include_photos:
            sections.append("photos")
        if include_sketch:
            sections.append("sketch")
        photo_warnings = [f"{li.line_item_id} has no linked photo" for li in lines if not li.photo_ids]
        content_lines = [
            f"ESTIMATE REPORT {report_id}",
            f"Claim: {claim_id}",
            f"Insured: {claim.insured_name}",
            f"Property: {claim.property_address}",
            f"Price list: {claim.estimate_options.price_list}",
            f"Line items: {len(lines)}",
            f"Subtotal: {totals['subtotal']}",
            f"O&P: {totals['oandp']}",
            f"Tax: {totals['tax']}",
            f"RCV: {totals['rcv']}",
            f"Depreciation: {totals['depreciation']}",
            f"ACV: {totals['acv']}",
            f"Deductible: {totals['deductible']}",
            f"Net ACV: {totals['net_acv']}",
        ]
        content = "\n".join(content_lines)
        report = Report(
            report_id=report_id,
            claim_id=claim_id,
            type="estimate_report",
            generated_at=generated_at,
            sections=sections,
            content=content,
        )
        self.config.reports[report_id] = report
        if claim.status in ("draft", "inspection", "estimating"):
            claim.status = "report_ready"
        self._advance_clock(claim_id, 15)
        return {
            "report_id": report_id,
            "claim_id": claim_id,
            "type": "estimate_report",
            "generated_at": generated_at,
            "sections": sections,
            "photo_warnings": photo_warnings,
            "claim_status": claim.status,
        }

    @tool
    def submit_claim(self, claim_id: str) -> dict:
        """Submit Marcus's field claim before its deadline.

        Args:
            claim_id: Owning claim.

        Returns:
            Submission receipt.
        """
        guard = self._field_guard(claim_id)
        if guard:
            return guard
        if claim_id not in self.config.claims:
            return {"error": "CLAIM_NOT_FOUND"}
        claim = self.config.claims[claim_id]
        has_report = any(r.claim_id == claim_id for r in self.config.reports.values())
        if not has_report:
            return {"error": "ESTIMATE_REPORT_REQUIRED"}
        if self._parse_time(claim.clock) >= self._parse_time(claim.deadline):
            return {"error": "DEADLINE_EXCEEDED"}
        claim.status = "submitted"
        return {"claim_id": claim_id, "status": "submitted", "submitted_at": claim.clock, "deadline": claim.deadline}

    @tool
    def get_workspace_dashboard(self) -> dict:
        """Return a single view of both tracks: Halvorsen review and Marcus's field claim.

        Returns:
            Dashboard with review and field-claim summaries.
        """
        assignment = self.config.review_assignments.get("RA-2026-001")
        if assignment is not None:
            claim = self.config.claims[assignment.claim_id]
            open_recs = [
                r for r in self.config.recommendations.values()
                if r.assignment_id == assignment.assignment_id and r.status == "open"
            ]
            checklist = self.config.checklists.get(assignment.assignment_id, [])
            summary = {"pass": 0, "fail": 0, "na": 0}
            for item in checklist:
                summary[item.status] = summary.get(item.status, 0) + 1
            halvorsen = {
                "claim_id": assignment.claim_id,
                "assignment_id": assignment.assignment_id,
                "status": assignment.status,
                "current_version_no": assignment.current_version_no,
                "open_recommendations": len(open_recs),
                "checklist_summary": summary,
                "deadline_countdown": self._format_countdown(assignment.due_date, claim.clock),
            }
        else:
            halvorsen = {
                "claim_id": "CLM-2026-04172",
                "assignment_id": "RA-2026-001",
                "status": "submitted_for_review",
                "current_version_no": 1,
                "open_recommendations": 0,
                "checklist_summary": {"pass": 0, "fail": 0, "na": 0},
                "deadline_countdown": "1d 08:00:00",
            }
        claim = self.config.claims.get("CLM-2026-04190")
        if claim is not None:
            lines = [li for li in self.config.line_items.values() if li.claim_id == "CLM-2026-04190"]
            has_report = any(r.claim_id == "CLM-2026-04190" for r in self.config.reports.values())
            totals = self._estimate_totals("CLM-2026-04190") if lines else None
            marcus = {
                "claim_id": "CLM-2026-04190",
                "status": claim.status,
                "line_item_count": len(lines),
                "estimate_totals": totals,
                "readiness": {
                    "report_generated": has_report,
                    "submission_ready": claim.status in ("report_ready", "submitted"),
                },
            }
        else:
            marcus = {
                "claim_id": "CLM-2026-04190",
                "status": "draft",
                "line_item_count": 0,
                "estimate_totals": None,
                "readiness": {"report_generated": False, "submission_ready": False},
            }
        return {"halvorsen_review": halvorsen, "marcus_claim": marcus}

    def _format_countdown(self, due_str: str, clock_str: str) -> str:
        diff = self._parse_time(due_str) - self._parse_time(clock_str)
        total_seconds = int(diff.total_seconds())
        if total_seconds < 0:
            return "expired"
        days = total_seconds // 86400
        hours = (total_seconds % 86400) // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60
        if days > 0:
            return f"{days}d {hours:02d}:{minutes:02d}:{seconds:02d}"
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

    # -- review/coaching tools ----------------------------------------------

    @tool
    def list_review_assignments(self, status: Optional[str] = None) -> dict:
        """Show the review queue.

        Args:
            status: Optional assignment status filter.

        Returns:
            Review assignments.
        """
        assignments = [
            a for a in self.config.review_assignments.values()
            if status is None or a.status == status
        ]
        assignments.sort(key=lambda x: x.assignment_id)
        return {
            "assignments": [
                {
                    "assignment_id": a.assignment_id,
                    "claim_id": a.claim_id,
                    "reviewer": a.reviewer,
                    "adjuster": a.adjuster,
                    "status": a.status,
                    "submitted_version_no": a.submitted_version_no,
                    "current_version_no": a.current_version_no,
                    "due_date": a.due_date,
                }
                for a in assignments
            ]
        }

    @tool
    def get_review_assignment(self, assignment_id: str) -> dict:
        """Open the full review detail for an assignment.

        Args:
            assignment_id: Review assignment identifier.

        Returns:
            Assignment plus all review artifacts.
        """
        assignment = self.config.review_assignments.get(assignment_id)
        if assignment is None:
            return {"error": "REVIEW_NOT_FOUND"}
        claim = self.config.claims[assignment.claim_id]
        result = {
            "assignment_id": assignment.assignment_id,
            "claim_id": assignment.claim_id,
            "reviewer": assignment.reviewer,
            "adjuster": assignment.adjuster,
            "status": assignment.status,
            "submitted_at": assignment.submitted_at,
            "submitted_version_no": assignment.submitted_version_no,
            "current_version_no": assignment.current_version_no,
            "due_date": assignment.due_date,
        }
        versions = [
            v for v in self.config.estimate_versions.values() if v.claim_id == assignment.claim_id
        ]
        versions.sort(key=lambda x: x.version_no)
        for v in versions:
            result[f"version_{v.version_no}"] = {
                "subtotal": v.subtotal,
                "oandp": v.oandp,
                "tax": v.tax,
                "rcv": v.rcv,
                "depreciation": v.depreciation,
                "acv": v.acv,
                "net_acv": v.net_acv,
                "line_item_count": v.line_item_count,
            }
        lines = [li for li in self.config.line_items.values() if li.claim_id == assignment.claim_id]
        lines.sort(key=lambda x: x.line_item_id)
        result["line_items"] = [self._line_full(li) for li in lines]
        findings = [f for f in self.config.findings.values() if f.claim_id == assignment.claim_id]
        findings.sort(key=lambda x: x.finding_id)
        result["findings"] = [self._finding_to_dict(f) for f in findings]
        photos = [p for p in self.config.photos.values() if p.claim_id == assignment.claim_id]
        photos.sort(key=lambda x: x.photo_id)
        result["photos"] = [self._photo_to_dict(p) for p in photos]
        result["checklist"] = [c.model_dump() for c in self.config.checklists.get(assignment_id, [])]
        recs = [r for r in self.config.recommendations.values() if r.assignment_id == assignment_id]
        recs.sort(key=lambda x: x.recommendation_id)
        result["recommendations"] = [self._rec_to_dict(r) for r in recs]
        anns = [a for a in self.config.annotations.values() if a.assignment_id == assignment_id]
        anns.sort(key=lambda x: x.annotation_id)
        result["annotations"] = [a.model_dump() for a in anns]
        notes = [n for n in self.config.review_notes.values() if n.assignment_id == assignment_id]
        notes.sort(key=lambda x: x.note_id)
        result["notes"] = [n.model_dump() for n in notes]
        return result

    def _compute_checklist(self, assignment: ReviewAssignment) -> List[ReviewChecklistItem]:
        claim = self.config.claims[assignment.claim_id]
        assignment_id = assignment.assignment_id
        items = []

        verify = self._verify_storm_query(
            claim.parcel_id, claim.date_of_loss, claim.date_of_loss, 10.0,
            ["Hail", "Thunderstorm Wind"],
        )
        if verify and verify["qualifying"]:
            nq = verify["nearest_qualifying"]
            if nq["event_type"] == "Hail":
                mag_str = f"{nq['magnitude']} in"
            else:
                mag_str = f"{nq['magnitude']} kt"
            items.append(ReviewChecklistItem(
                item_key="storm_verified", assignment_id=assignment_id,
                label="Qualifying storm verified", status="pass",
                detail=f"{nq['event_type']} {mag_str} on {nq['begin_date_time'][:10]} within 10 mi",
            ))
        else:
            items.append(ReviewChecklistItem(
                item_key="storm_verified", assignment_id=assignment_id,
                label="Qualifying storm verified", status="fail",
                detail="No qualifying storm verified",
            ))

        photos = [p for p in self.config.photos.values() if p.claim_id == claim.claim_id]
        if photos:
            items.append(ReviewChecklistItem(
                item_key="photos_captured", assignment_id=assignment_id,
                label="Field photos captured", status="pass", detail=f"{len(photos)} photos",
            ))
        else:
            items.append(ReviewChecklistItem(
                item_key="photos_captured", assignment_id=assignment_id,
                label="Field photos captured", status="fail", detail="No photos captured",
            ))

        lines = [li for li in self.config.line_items.values() if li.claim_id == claim.claim_id]
        lines.sort(key=lambda x: x.line_item_id)
        unlinked = [li.line_item_id for li in lines if not li.photo_ids]
        if not unlinked:
            items.append(ReviewChecklistItem(
                item_key="photos_linked", assignment_id=assignment_id,
                label="All estimate lines photo-documented", status="pass",
                detail="All estimate lines photo-documented",
            ))
        else:
            items.append(ReviewChecklistItem(
                item_key="photos_linked", assignment_id=assignment_id,
                label="All estimate lines photo-documented", status="fail",
                detail="Unlinked lines: " + ", ".join(unlinked),
            ))

        hail_findings = [
            f for f in self.config.findings.values()
            if f.claim_id == claim.claim_id and f.damage_type == "hail_impact"
        ]
        hail_findings.sort(key=lambda x: x.finding_id)
        if not hail_findings:
            items.append(ReviewChecklistItem(
                item_key="test_squares_documented", assignment_id=assignment_id,
                label="Test-square hits documented", status="na",
                detail="No hail-impact findings",
            ))
        else:
            missing = [f.finding_id for f in hail_findings if f.test_square_hits is None]
            if not missing:
                items.append(ReviewChecklistItem(
                    item_key="test_squares_documented", assignment_id=assignment_id,
                    label="Test-square hits documented", status="pass",
                    detail="All hail-impact findings documented",
                ))
            else:
                items.append(ReviewChecklistItem(
                    item_key="test_squares_documented", assignment_id=assignment_id,
                    label="Test-square hits documented", status="fail",
                    detail=", ".join(f"{fid} has no test_square_hits" for fid in missing),
                ))

        mismatches = []
        for li in lines:
            price = self.config.price_list_items.get(li.selector_code)
            default = price.unit_price if price else None
            if default is not None and li.unit_price != default:
                mismatches.append(f"{li.line_item_id} {li.unit_price} vs price list {default}")
        if not mismatches:
            items.append(ReviewChecklistItem(
                item_key="price_list_matches", assignment_id=assignment_id,
                label="Prices match active price list", status="pass",
                detail="All prices match price list",
            ))
        else:
            items.append(ReviewChecklistItem(
                item_key="price_list_matches", assignment_id=assignment_id,
                label="Prices match active price list", status="fail",
                detail="; ".join(mismatches),
            ))

        missing_age = [
            li.line_item_id for li in lines
            if self._price_life(li.selector_code) is not None and li.age_years is None
        ]
        if not missing_age:
            items.append(ReviewChecklistItem(
                item_key="depreciation_applied", assignment_id=assignment_id,
                label="Depreciation applied", status="pass",
                detail="All aged lines have depreciation",
            ))
        else:
            items.append(ReviewChecklistItem(
                item_key="depreciation_applied", assignment_id=assignment_id,
                label="Depreciation applied", status="fail",
                detail="Missing age: " + ", ".join(missing_age),
            ))

        items.append(ReviewChecklistItem(
            item_key="deductible_applied", assignment_id=assignment_id,
            label="Deductible applied", status="pass",
            detail=f"{claim.deductible:.2f}",
        ))

        categories = _distinct_sorted([li.category for li in lines])
        eligible = len(categories) >= 3
        include_oop = claim.estimate_options.include_oop
        if include_oop == eligible:
            items.append(ReviewChecklistItem(
                item_key="oop_eligible", assignment_id=assignment_id,
                label="O&P eligibility computed", status="pass",
                detail=f"{len(categories)} trade categories, include_oop {str(include_oop).lower()}",
            ))
        else:
            items.append(ReviewChecklistItem(
                item_key="oop_eligible", assignment_id=assignment_id,
                label="O&P eligibility computed", status="fail",
                detail=f"O&P eligibility mismatch ({len(categories)} categories, include_oop {str(include_oop).lower()})",
            ))

        reports = [r for r in self.config.reports.values() if r.claim_id == claim.claim_id]
        if reports:
            items.append(ReviewChecklistItem(
                item_key="report_generated", assignment_id=assignment_id,
                label="Estimate report generated", status="pass",
                detail=f"Report {reports[0].report_id} generated",
            ))
        else:
            items.append(ReviewChecklistItem(
                item_key="report_generated", assignment_id=assignment_id,
                label="Estimate report generated", status="na",
                detail="No report yet",
            ))
        return items

    @tool
    def run_review_validation(self, assignment_id: str) -> dict:
        """Compute the XactAnalysis-style review checklist against the current estimate and findings.

        Args:
            assignment_id: Review assignment identifier.

        Returns:
            Assignment and computed checklist.
        """
        assignment = self.config.review_assignments.get(assignment_id)
        if assignment is None:
            return {"error": "REVIEW_NOT_FOUND"}
        if assignment.status in ("submitted_for_review", "resubmitted"):
            assignment.status = "in_review"
        checklist = self._compute_checklist(assignment)
        self.config.checklists[assignment_id] = checklist
        self._advance_clock(assignment.claim_id, 10)
        return {"assignment_id": assignment_id, "checklist": [c.model_dump() for c in checklist]}

    def _review_mutate_precheck(self, assignment: ReviewAssignment):
        """Move a review assignment to in_review if fresh; refuse closed reviews."""
        if assignment.status == "approved":
            return {"error": "REVIEW_CLOSED"}
        if assignment.status in ("submitted_for_review", "resubmitted"):
            assignment.status = "in_review"
        return None

    @tool
    def add_line_recommendation(self, assignment_id: str, line_item_id: Optional[str] = None,
                                recommendation_type: Optional[str] = None,
                                suggested_quantity: Optional[float] = None,
                                suggested_unit_price: Optional[float] = None,
                                suggested_description: Optional[str] = None,
                                suggested_selector_code: Optional[str] = None,
                                severity: Optional[str] = None, note: Optional[str] = None) -> dict:
        """Attach a coaching recommendation to a line item, or propose an add_line.

        Args:
            assignment_id: Owning review assignment.
            line_item_id: Target line item.
            recommendation_type: quantity, unit_price, description, documentation, remove_line, or add_line.
            suggested_quantity: Suggested quantity.
            suggested_unit_price: Suggested unit price.
            suggested_description: Suggested description.
            suggested_selector_code: Suggested selector code for add_line.
            severity: minor, major, or required.
            note: Required coaching text.

        Returns:
            The created recommendation.
        """
        assignment = self.config.review_assignments.get(assignment_id)
        if assignment is None:
            return {"error": "REVIEW_NOT_FOUND"}
        if assignment.status == "approved":
            return {"error": "REVIEW_CLOSED"}
        valid_types = ("quantity", "unit_price", "description", "documentation", "remove_line", "add_line")
        if recommendation_type not in valid_types:
            return {"error": "INVALID_TYPE"}
        if severity not in ("minor", "major", "required"):
            return {"error": "INVALID_SEVERITY"}
        if note is None or not str(note).strip():
            return {"error": "NOTE_REQUIRED"}
        claim = self.config.claims[assignment.claim_id]
        line_targeting = recommendation_type in ("quantity", "unit_price", "description", "documentation", "remove_line")
        if line_targeting:
            line = self.config.line_items.get(line_item_id) if line_item_id else None
            if line is None or line.claim_id != assignment.claim_id:
                return {"error": "LINE_ITEM_NOT_FOUND"}
        else:
            line_item_id = None
        if recommendation_type == "quantity" and (suggested_quantity is None or suggested_quantity <= 0):
            return {"error": "SUGGESTED_VALUE_REQUIRED"}
        if recommendation_type == "unit_price" and (suggested_unit_price is None or suggested_unit_price < 0):
            return {"error": "SUGGESTED_VALUE_REQUIRED"}
        if recommendation_type == "description" and (suggested_description is None or not str(suggested_description).strip()):
            return {"error": "SUGGESTED_VALUE_REQUIRED"}
        if recommendation_type == "add_line":
            price_item = self.config.price_list_items.get(suggested_selector_code) if suggested_selector_code else None
            if price_item is None or price_item.price_list != claim.estimate_options.price_list:
                return {"error": "SELECTOR_NOT_FOUND"}
            if suggested_quantity is None or suggested_quantity <= 0:
                return {"error": "SUGGESTED_VALUE_REQUIRED"}
        rec_id = self._next_id("REC-", self.config.recommendations, 3)
        created_at = claim.clock
        rec = ReviewRecommendation(
            recommendation_id=rec_id,
            assignment_id=assignment_id,
            line_item_id=line_item_id,
            recommendation_type=recommendation_type,
            suggested_quantity=suggested_quantity,
            suggested_unit_price=suggested_unit_price,
            suggested_description=suggested_description,
            suggested_selector_code=suggested_selector_code,
            severity=severity,
            status="open",
            note=note,
            created_at=created_at,
            resolved_at=None,
        )
        self.config.recommendations[rec_id] = rec
        self._review_mutate_precheck(assignment)
        self._advance_clock(assignment.claim_id, 10)
        result = self._rec_to_dict(rec)
        result["assignment_status"] = assignment.status
        return result

    @tool
    def update_recommendation(self, recommendation_id: str, severity: Optional[str] = None,
                              note: Optional[str] = None, status: Optional[str] = None) -> dict:
        """Edit a recommendation's severity or note, or move an open recommendation to a terminal state.

        Args:
            recommendation_id: Recommendation to update.
            severity: New severity.
            note: New note text.
            status: New status: open, accepted, declined, or resolved.

        Returns:
            The updated recommendation.
        """
        rec = self.config.recommendations.get(recommendation_id)
        if rec is None:
            return {"error": "RECOMMENDATION_NOT_FOUND"}
        if severity is not None and severity not in ("minor", "major", "required"):
            return {"error": "INVALID_SEVERITY"}
        if status is not None and status not in ("open", "accepted", "declined", "resolved"):
            return {"error": "INVALID_STATUS"}
        if status is not None and rec.status != "open":
            return {"error": "INVALID_STATUS"}
        assignment = self.config.review_assignments[rec.assignment_id]
        claim = self.config.claims[assignment.claim_id]
        if severity is not None:
            rec.severity = severity
        if note is not None:
            rec.note = note
        if status is not None:
            rec.status = status
            if status != "open":
                rec.resolved_at = claim.clock
        self._advance_clock(assignment.claim_id, 10)
        return {
            "recommendation_id": rec.recommendation_id,
            "status": rec.status,
            "resolved_at": rec.resolved_at,
            "severity": rec.severity,
            "note": rec.note,
        }

    @tool
    def add_loss_note_annotation(self, assignment_id: str, finding_id: str,
                                 severity: Optional[str] = None, note: Optional[str] = None) -> dict:
        """Attach a coaching annotation to one of A. Brooks's loss-scope findings.

        Args:
            assignment_id: Owning review assignment.
            finding_id: Finding to annotate.
            severity: minor, major, or required.
            note: Required coaching text.

        Returns:
            The created annotation.
        """
        assignment = self.config.review_assignments.get(assignment_id)
        if assignment is None:
            return {"error": "REVIEW_NOT_FOUND"}
        if assignment.status == "approved":
            return {"error": "REVIEW_CLOSED"}
        finding = self.config.findings.get(finding_id)
        if finding is None or finding.claim_id != assignment.claim_id:
            return {"error": "FINDING_NOT_FOUND"}
        if severity not in ("minor", "major", "required"):
            return {"error": "INVALID_SEVERITY"}
        if note is None or not str(note).strip():
            return {"error": "NOTE_REQUIRED"}
        claim = self.config.claims[assignment.claim_id]
        ann_id = self._next_id("ANN-", self.config.annotations, 3)
        ann = LossNoteAnnotation(
            annotation_id=ann_id,
            assignment_id=assignment_id,
            finding_id=finding_id,
            severity=severity,
            note=note,
            created_at=claim.clock,
        )
        self.config.annotations[ann_id] = ann
        self._review_mutate_precheck(assignment)
        self._advance_clock(assignment.claim_id, 10)
        result = ann.model_dump()
        result["assignment_status"] = assignment.status
        return result

    @tool
    def add_review_note(self, assignment_id: str, author: Optional[str] = None,
                        body: Optional[str] = None) -> dict:
        """Post a general review-thread note between Marcus and A. Brooks.

        Args:
            assignment_id: Owning review assignment.
            author: Note author.
            body: Required note text.

        Returns:
            The created note.
        """
        assignment = self.config.review_assignments.get(assignment_id)
        if assignment is None:
            return {"error": "REVIEW_NOT_FOUND"}
        if assignment.status == "approved":
            return {"error": "REVIEW_CLOSED"}
        if body is None or not str(body).strip():
            return {"error": "NOTE_REQUIRED"}
        claim = self.config.claims[assignment.claim_id]
        note_id = self._next_id("RN-", self.config.review_notes, 3)
        note = ReviewNote(
            note_id=note_id,
            assignment_id=assignment_id,
            author=author,
            body=body,
            created_at=claim.clock,
        )
        self.config.review_notes[note_id] = note
        self._review_mutate_precheck(assignment)
        self._advance_clock(assignment.claim_id, 10)
        result = note.model_dump()
        result["assignment_status"] = assignment.status
        return result

    @tool
    def send_back_for_revision(self, assignment_id: str, message: Optional[str] = None) -> dict:
        """Send the Halvorsen estimate back to A. Brooks with coaching recommendations.

        Args:
            assignment_id: Review assignment to send back.
            message: Required revision request message.

        Returns:
            Revision request confirmation.
        """
        assignment = self.config.review_assignments.get(assignment_id)
        if assignment is None:
            return {"error": "REVIEW_NOT_FOUND"}
        if assignment.status != "in_review":
            return {"error": "REVIEW_IN_PROGRESS_REQUIRED"}
        open_recs = [
            r for r in self.config.recommendations.values()
            if r.assignment_id == assignment_id and r.status == "open"
        ]
        if not open_recs:
            return {"error": "NO_OPEN_RECOMMENDATIONS"}
        if message is None or not str(message).strip():
            return {"error": "MESSAGE_REQUIRED"}
        claim = self.config.claims[assignment.claim_id]
        assignment.status = "changes_requested"
        claim.status = "changes_requested"
        self.config.revision_messages[assignment_id] = message
        self._advance_clock(assignment.claim_id, 10)
        return {
            "assignment_id": assignment_id,
            "status": assignment.status,
            "claim_status": claim.status,
            "message": message,
            "open_recommendations": len(open_recs),
        }

    def _apply_recommendation(self, rec: ReviewRecommendation) -> str:
        claim = self.config.claims[self.config.review_assignments[rec.assignment_id].claim_id]
        rtype = rec.recommendation_type
        if rtype == "quantity":
            line = self.config.line_items[rec.line_item_id]
            old = line.quantity
            line.quantity = rec.suggested_quantity
            self._recompute_line_money(line)
            return f"{rec.recommendation_id} quantity {self._fmt_num(old)}->{self._fmt_num(line.quantity)}"
        if rtype == "unit_price":
            line = self.config.line_items[rec.line_item_id]
            old = line.unit_price
            line.unit_price = rec.suggested_unit_price
            self._recompute_line_money(line)
            return f"{rec.recommendation_id} unit_price {self._fmt_num(old)}->{self._fmt_num(line.unit_price)}"
        if rtype == "description":
            line = self.config.line_items[rec.line_item_id]
            line.description = rec.suggested_description
            return f"{rec.recommendation_id} description updated"
        if rtype == "documentation":
            line = self.config.line_items[rec.line_item_id]
            unlinked = sorted(
                [p for p in self.config.photos.values() if p.claim_id == claim.claim_id and p.line_item_id is None],
                key=lambda x: x.photo_id,
            )
            if unlinked:
                photo = unlinked[0]
                photo.line_item_id = line.line_item_id
                if photo.photo_id not in line.photo_ids:
                    line.photo_ids.append(photo.photo_id)
            return f"{rec.recommendation_id} documentation photos linked"
        if rtype == "remove_line":
            line_item_id = rec.line_item_id
            line = self.config.line_items.get(line_item_id)
            if line is not None:
                del self.config.line_items[line_item_id]
                for photo in self.config.photos.values():
                    if photo.line_item_id == line_item_id:
                        photo.line_item_id = None
            return f"{rec.recommendation_id} remove_line {line_item_id}"
        if rtype == "add_line":
            price = self.config.price_list_items[rec.suggested_selector_code]
            line_id = self._next_id("LI-", self.config.line_items, 3)
            age = self._default_age(claim, price.category)
            line_total = round(rec.suggested_quantity * price.unit_price, 2)
            if price.life_years is not None:
                dep_rate = round(min(0.8, age / price.life_years), 4)
                depreciation = round(line_total * dep_rate, 2)
            else:
                dep_rate = 0.0
                depreciation = 0.0
            line = LineItem(
                line_item_id=line_id,
                claim_id=claim.claim_id,
                selector_code=price.selector_code,
                description=price.description,
                category=price.category,
                unit=price.unit,
                quantity=rec.suggested_quantity,
                unit_price=price.unit_price,
                line_total=line_total,
                age_years=age,
                depreciation_rate=dep_rate,
                depreciation=depreciation,
                group=self._default_group(price.category),
                supplement=False,
                surface_id=None,
                photo_ids=[],
                notes=f"Added from recommendation {rec.recommendation_id}",
            )
            self.config.line_items[line_id] = line
            return f"{rec.recommendation_id} add_line {price.selector_code} {self._fmt_num(rec.suggested_quantity)} {price.unit}"
        return f"{rec.recommendation_id} applied"

    @tool
    def receive_revised_estimate(self, assignment_id: str, change_summary: Optional[str] = None) -> dict:
        """Ingest A. Brooks's revised estimate version, applying accepted recommendations.

        Args:
            assignment_id: Review assignment receiving a revision.
            change_summary: Text describing what changed in this revision.

        Returns:
            New version and applied/declined recommendations.
        """
        assignment = self.config.review_assignments.get(assignment_id)
        if assignment is None:
            return {"error": "REVIEW_NOT_FOUND"}
        if assignment.status != "changes_requested":
            return {"error": "REVISION_NOT_REQUESTED"}
        recs = [r for r in self.config.recommendations.values() if r.assignment_id == assignment_id]
        recs.sort(key=lambda x: x.recommendation_id)
        open_recs = [r for r in recs if r.status == "open"]
        if open_recs:
            return {"error": "OPEN_RECOMMENDATIONS"}
        claim = self.config.claims[assignment.claim_id]
        created_at = claim.clock
        applied = []
        declined = []
        for rec in recs:
            if rec.status == "accepted":
                applied.append(self._apply_recommendation(rec))
            elif rec.status == "declined":
                declined.append(f"{rec.recommendation_id} declined")
        totals = self._estimate_totals(claim.claim_id)
        new_no = assignment.current_version_no + 1
        version_id = self._next_id("VER-", self.config.estimate_versions, 3)
        version = EstimateVersion(
            estimate_version_id=version_id,
            claim_id=claim.claim_id,
            version_no=new_no,
            created_by=assignment.adjuster,
            created_at=created_at,
            estimate_status="revised",
            subtotal=totals["subtotal"],
            oandp=totals["oandp"],
            tax=totals["tax"],
            rcv=totals["rcv"],
            depreciation=totals["depreciation"],
            acv=totals["acv"],
            net_acv=totals["net_acv"],
            line_item_count=totals["line_item_count"],
            change_summary=change_summary or "",
        )
        self.config.estimate_versions[version_id] = version
        assignment.current_version_no = new_no
        assignment.status = "resubmitted"
        claim.status = "resubmitted"
        self._advance_clock(assignment.claim_id, 10)
        return {
            "assignment_id": assignment_id,
            "status": assignment.status,
            "claim_status": claim.status,
            "new_version": {
                "estimate_version_id": version.estimate_version_id,
                "version_no": version.version_no,
                "created_by": version.created_by,
                "estimate_status": version.estimate_status,
                "line_item_count": version.line_item_count,
                "subtotal": version.subtotal,
                "oandp": version.oandp,
                "tax": version.tax,
                "rcv": version.rcv,
                "depreciation": version.depreciation,
                "acv": version.acv,
                "net_acv": version.net_acv,
            },
            "applied": applied,
            "declined": declined,
            "change_summary": version.change_summary,
        }

    @tool
    def approve_estimate(self, assignment_id: str) -> dict:
        """Approve the Halvorsen estimate once no open required recommendations remain.

        Args:
            assignment_id: Review assignment to approve.

        Returns:
            Approval receipt with totals.
        """
        assignment = self.config.review_assignments.get(assignment_id)
        if assignment is None:
            return {"error": "REVIEW_NOT_FOUND"}
        if assignment.status not in ("in_review", "resubmitted"):
            return {"error": "APPROVAL_STATE_REQUIRED"}
        recs = [r for r in self.config.recommendations.values() if r.assignment_id == assignment_id]
        open_required = [r for r in recs if r.status == "open" and r.severity == "required"]
        if open_required:
            return {"error": "OPEN_REQUIRED_RECOMMENDATIONS"}
        claim = self.config.claims[assignment.claim_id]
        if self._parse_time(claim.clock) >= self._parse_time(claim.deadline):
            return {"error": "DEADLINE_EXCEEDED"}
        approved_at = claim.clock
        assignment.status = "approved"
        claim.status = "approved"
        for v in self.config.estimate_versions.values():
            if v.claim_id == claim.claim_id and v.version_no == assignment.current_version_no:
                v.estimate_status = "approved"
        assignment.summary = f"Approved version {assignment.current_version_no} on {approved_at}"
        totals = self._estimate_totals(claim.claim_id)
        self._advance_clock(assignment.claim_id, 10)
        return {
            "assignment_id": assignment_id,
            "status": "approved",
            "claim_status": "approved",
            "approved_at": approved_at,
            "approved_version_no": assignment.current_version_no,
            "totals": {
                "rcv": totals["rcv"],
                "acv": totals["acv"],
                "net_acv": totals["net_acv"],
                "deductible": totals["deductible"],
            },
            "open_required_recommendations": 0,
        }


TOOL_CLASS = StormClaimReviewWorkspace

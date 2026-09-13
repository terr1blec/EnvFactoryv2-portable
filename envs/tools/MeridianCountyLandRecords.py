"""Meridian County land-records & property-dispute portal.

Joins the immutable recorder index (deeds / recorded plats), the Regrid-style
parcel file, neighbour permit and notice disclosure, an Open311-style
boundary-encroachment complaint intake, and Accela-style inspector site-visit
scheduling with notice generation.
"""

import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants / reference data
# ---------------------------------------------------------------------------

JURISDICTION_ID = "meridiancounty.gov"
AGENCY_RESPONSIBLE = "Land Records & Code Enforcement Division"
DEFAULT_WINDOW_ID = "MERIDIAN-2026Q2"
MAX_FILE_BYTES = 26214400
ALLOWED_CONTENT_TYPES = [
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/tiff",
    "image/heic",
]
ENTITY_TYPES = [
    "parcel",
    "complaint",
    "inspection",
    "permit",
    "notice",
    "recorded_document",
]
DOCUMENT_GROUPS = [
    "SURVEY",
    "PHOTOGRAPH",
    "CORRESPONDENCE",
    "NOTICE",
    "PERMIT",
    "DEED",
    "APPLICATION",
]
ATTACHMENT_KINDS = [
    "survey_exhibit",
    "boundary_photograph",
    "complaint_correspondence",
    "recorded_plat_image",
    "notice_image",
    "permit_plan",
]
SERVICE_NOTICE_TEXT = (
    "The Division will inspect the subject property and require the responsible "
    "party to correct within 21 days and/or issue a Notice of Violation of the "
    "Land Use Code."
)

INSPECTION_TYPES = [
    "BOUNDARY_ENCROACHMENT_SITE_VISIT",
    "SURVEY_EXHIBIT_VERIFICATION",
    "MONUMENT_VERIFICATION",
    "ADJACENT_PARCEL_IMPACT",
    "REINSPECTION_COMPLIANCE",
    "NATURAL_FEATURE_ASSESSMENT",
    "DRAINAGE_ASSESSMENT",
    "UTILITY_LOCATE_REVIEW",
]

SLOT_TEMPLATES = [
    ("08:00:00", "10:00:00"),
    ("09:00:00", "11:00:00"),
    ("10:00:00", "12:00:00"),
    ("13:00:00", "15:00:00"),
    ("14:00:00", "16:00:00"),
    ("15:00:00", "17:00:00"),
]

SURVEY_CATEGORY_BY_TYPE = {
    "ALTA_NSPS_LAND_TITLE": "ALTA/NSPS Land Title Survey",
    "BOUNDARY": "Boundary Survey",
    "TOPOGRAPHIC": "Topographic Survey",
    "LOT_LINE_ADJUSTMENT": "Lot Line Adjustment",
    "RECORD_OF_SURVEY": "Record of Survey",
    "MONUMENT_RETRACEMENT": "Monument Retracement",
}

SERVICE_INSPECTION_TYPE = {
    "BNDRY-ENC": "BOUNDARY_ENCROACHMENT_SITE_VISIT",
    "BNDRY-MON": "MONUMENT_VERIFICATION",
    "BNDRY-SUR": "SURVEY_EXHIBIT_VERIFICATION",
    "BNDRY-DRN": "DRAINAGE_ASSESSMENT",
    "BNDRY-ACC": "ADJACENT_PARCEL_IMPACT",
    "BNDRY-TRE": "NATURAL_FEATURE_ASSESSMENT",
    "BNDRY-STR": "BOUNDARY_ENCROACHMENT_SITE_VISIT",
    "BNDRY-DRW": "ADJACENT_PARCEL_IMPACT",
    "BNDRY-UTL": "UTILITY_LOCATE_REVIEW",
    "NOV-APP": "REINSPECTION_COMPLIANCE",
}

RECORD_COMPLAINT = "complaint_received"
STAGE_UNDER_REVIEW = "under_review"
STAGE_INSPECTION_SCHEDULED = "inspection_scheduled"
STAGE_INSPECTION_COMPLETED = "inspection_completed"
STAGE_NOTICE_ISSUED = "notice_issued"
STAGE_CLOSED_WITHDRAWN = "closed_withdrawn"

HELD_INSPECTION_STATUSES = ["Pending", "Scheduled", "In Progress"]
FINISHED_INSPECTION_STATUSES = ["Completed", "Canceled"]


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------

def _iso(value: datetime) -> str:
    """Format a datetime as an ISO-8601 w3 string with an explicit timezone."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    text = value.isoformat()
    if text.endswith("+00:00"):
        text = text[:-6] + "Z"
    return text


def _parse_dt(value: str) -> datetime:
    """Parse an ISO-8601 date or datetime string into a timezone-aware datetime."""
    text = str(value).strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_date(value: str) -> date:
    """Parse an ISO-8601 date (or the date part of a datetime) string."""
    text = str(value).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return date.fromisoformat(text[:10])
    raise ValueError("invalid date")


def _norm(value: str) -> str:
    """Normalize a comparison token (uppercase alphanumerics only)."""
    return "".join(ch for ch in str(value).upper() if ch.isalnum())


def _norm_time(value: str) -> Optional[str]:
    """Normalize a clock time to HH:MM:SS, or None when malformed."""
    text = str(value).strip()
    if not text:
        return None
    parts = text.split(":")
    if len(parts) == 2:
        parts.append("00")
    if len(parts) != 3:
        return None
    try:
        hour, minute, second = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if not (0 <= hour < 24 and 0 <= minute < 60 and 0 <= second < 60):
        return None
    return "%02d:%02d:%02d" % (hour, minute, second)


def _ampm(value: str) -> str:
    """Return AM or PM for an HH:MM:SS clock time."""
    hour = int(str(value).split(":")[0])
    return "AM" if hour < 12 else "PM"


def _haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres between two WGS84 points."""
    import math

    radius = 6371008.8
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlam = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlam / 2.0) ** 2
    )
    return 2.0 * radius * math.asin(min(1.0, math.sqrt(a)))


def _iter_rings(coords: list) -> list:
    """Yield every linear ring found in a GeoJSON coordinate array."""
    rings = []
    if not coords:
        return rings
    first = coords[0]
    if not first:
        return rings
    if isinstance(first[0], (int, float)):
        rings.append(coords)
        return rings
    for child in coords:
        rings.extend(_iter_rings(child))
    return rings


def _all_edges(geometry) -> List[tuple]:
    """Return canonical polygon edges as (key, p1, p2) tuples."""
    edges = []
    if geometry is None or not geometry.coordinates:
        return edges
    for ring in _iter_rings(list(geometry.coordinates)):
        for index in range(len(ring) - 1):
            p1 = (round(float(ring[index][0]), 7), round(float(ring[index][1]), 7))
            p2 = (round(float(ring[index + 1][0]), 7), round(float(ring[index + 1][1]), 7))
            if p1 == p2:
                continue
            edges.append((tuple(sorted([p1, p2])), p1, p2))
    return edges


def _all_vertices(geometry) -> List[tuple]:
    """Return the rounded vertices of every ring of a geometry."""
    vertices = []
    if geometry is None or not geometry.coordinates:
        return vertices
    for ring in _iter_rings(list(geometry.coordinates)):
        for point in ring:
            vertices.append(
                (round(float(point[0]), 7), round(float(point[1]), 7))
            )
    return vertices


def _shared_boundary(first, second) -> tuple:
    """Return (shared_length_m, wkt) for two parcel records."""
    edge_map = {}
    for key, p1, p2 in _all_edges(first.geometry):
        edge_map[key] = (p1, p2)
    shared_keys = sorted(set(edge_map.keys()) & set(k for k, _, _ in _all_edges(second.geometry)))
    if not shared_keys:
        return 0.0, None
    total = 0.0
    points = []
    for key in shared_keys:
        p1, p2 = edge_map[key]
        total += _haversine_m(p1[1], p1[0], p2[1], p2[0])
        for point in (p1, p2):
            if not points or points[-1] != point:
                points.append(point)
    wkt = "LINESTRING (%s)" % ", ".join("%.6f %.6f" % (p[0], p[1]) for p in points)
    return total, wkt


def _touches(first, second) -> bool:
    """Whether two parcels share at least one vertex."""
    return bool(set(_all_vertices(first.geometry)) & set(_all_vertices(second.geometry)))


def _point_in_ring(x: float, y: float, ring: list) -> bool:
    """Ray-casting point-in-ring test using (x=lon, y=lat)."""
    inside = False
    count = len(ring)
    if count < 3:
        return False
    j = count - 1
    for i in range(count):
        xi, yi = float(ring[i][0]), float(ring[i][1])
        xj, yj = float(ring[j][0]), float(ring[j][1])
        if (yi > y) != (yj > y):
            if x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
        j = i
    return inside


def _point_in_parcel(lat: float, lon: float, parcel) -> bool:
    """Whether a WGS84 point falls inside a parcel polygon."""
    if parcel.geometry is None or not parcel.geometry.coordinates:
        return False
    for ring in _iter_rings(list(parcel.geometry.coordinates)):
        if _point_in_ring(lon, lat, ring):
            return True
    return False


def _county_key(parcel_id: str) -> str:
    """Return the /country/state/county prefix of a Regrid path."""
    parts = [p for p in str(parcel_id).strip("/").split("/") if p]
    return "/" + "/".join(parts[:3]) if len(parts) >= 3 else "/" + "/".join(parts)


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------

class ParcelGeometry(BaseModel):
    """GeoJSON boundary geometry for a parcel (WGS84 / RFC 7946)."""

    type: str = Field(
        default="Polygon",
        description="GeoJSON geometry type: Polygon or MultiPolygon.",
    )
    coordinates: List[List[List[float]]] = Field(
        default_factory=list,
        description="Rings of [longitude, latitude] positions (Polygon geometry).",
    )


class Parcel(BaseModel):
    """A unit of land: identity, geometry, ownership and recorded history anchor."""

    parcel_id: str = Field(
        default="",
        description="Portal key equal to the Regrid path, e.g. /us/tx/meridian/pinewood/6471.",
    )
    parcel_number: str = Field(
        default="",
        description="Assessor Parcel Number (APN); unique per county.",
    )
    alternate_parcel_numbers: List[str] = Field(
        default_factory=list,
        description="Former or alternate APNs; APN search spans primary and alternate values.",
    )
    ll_uuid: str = Field(default="", description="Persistent global Regrid parcel UUID.")
    headline: str = Field(default="", description="Human-friendly display address.")
    situs_address: str = Field(default="", description="Street address of the land.")
    situs_city: str = Field(default="", description="Situs city.")
    situs_state: str = Field(default="", description="Two-character situs state code.")
    situs_postal_code: str = Field(default="", description="Situs postal code.")
    county_fips: str = Field(default="", description="Five-digit county FIPS code.")
    jurisdiction_id: str = Field(
        default=JURISDICTION_ID, description="Open311 jurisdiction identifier."
    )
    legal_description: str = Field(
        default="", description="Metes-and-bounds or lot/block description indexed by the recorder."
    )
    area_acres: float = Field(default=0.0, ge=0.0, description="Assessed acreage.")
    zoning: Optional[str] = Field(default=None, description="Standardized zoning code, or null.")
    land_use: Optional[str] = Field(
        default=None, description="Standardized land-use classification, or null."
    )
    geometry: ParcelGeometry = Field(
        default_factory=ParcelGeometry, description="Parcel boundary in WGS84."
    )
    latitude: float = Field(default=0.0, description="WGS84 latitude (parcel centroid by default).")
    longitude: float = Field(default=0.0, description="WGS84 longitude (parcel centroid by default).")
    owner_of_record: str = Field(default="", description="Current deeded owner of record.")
    last_assessor_update: str = Field(
        default="", description="ISO 8601 date of the last assessor attribute update."
    )
    record_status: str = Field(
        default="active", description="active, historic, or merged; all remain addressable."
    )
    inspection_district: str = Field(
        default="", description="Code-enforcement inspection district covering the parcel."
    )
    public_visible: bool = Field(
        default=True, description="Whether the parcel file is readable by non-owners."
    )


class Party(BaseModel):
    """Owner of record, claimant, respondent, surveyor, agent, or attorney."""

    party_id: str = Field(default="", description="Primary key.")
    parcel_id: str = Field(default="", description="Parcel this party attaches to.")
    party_role: str = Field(
        default="owner_of_record",
        description="owner_of_record, co_owner, claimant, respondent_owner, agent, attorney, or surveyor.",
    )
    party_type: str = Field(default="individual", description="individual or organization.")
    full_name: str = Field(default="", description="Display name.")
    organization_name: Optional[str] = Field(
        default=None, description="Required when party_type is organization."
    )
    mailing_address_line1: str = Field(default="", description="Owner mailing address line.")
    mailing_city: str = Field(default="", description="Mailing city.")
    mailing_state: str = Field(default="", description="Two-character mailing state.")
    mailing_postal_code: str = Field(default="", description="Mailing postal code.")
    email: Optional[str] = Field(default=None, description="Optional contact email.")
    phone: Optional[str] = Field(default=None, description="Optional contact phone.")
    source: str = Field(
        default="deed_index",
        description="deed_index, assessor_roll, complaint_submitter, or permit_applicant.",
    )
    deed_reference: Optional[str] = Field(
        default=None, description="Instrument number that vested this owner, or null."
    )
    active: bool = Field(default=True, description="False for historical owners.")


class RecordedDocument(BaseModel):
    """An immutable recorder-assigned instrument; append-only."""

    instrument_number: str = Field(
        default="", description="Recorder-assigned unique instrument number; immutable."
    )
    book: Optional[str] = Field(default=None, description="Legacy book reference, or null.")
    page: Optional[str] = Field(default=None, description="Legacy page reference, or null.")
    document_type: str = Field(default="", description="Indexed recorder document type.")
    recording_date: str = Field(
        default="", description="ISO 8601 recording date; immutable and not future."
    )
    parcel_id: str = Field(default="", description="Primary parcel indexed from the document.")
    parcel_number: str = Field(default="", description="APN indexed from the document.")
    grantor: List[str] = Field(default_factory=list, description="Indexed conveying parties.")
    grantee: List[str] = Field(default_factory=list, description="Indexed receiving parties.")
    legal_description: str = Field(default="", description="Legal description as indexed.")
    surveyor_name: Optional[str] = Field(
        default=None, description="Licensed surveyor of record for survey/plat instruments."
    )
    surveyor_license_number: Optional[str] = Field(
        default=None, description="State registration number accompanying surveyor_name."
    )
    survey_date: Optional[str] = Field(
        default=None, description="Date the survey was performed; not later than recording_date."
    )
    page_count: int = Field(default=1, ge=1, description="Number of scanned pages.")
    consideration_amount: Optional[float] = Field(
        default=None, ge=0.0, description="Transfer consideration where stated, or null."
    )
    image_url: str = Field(default="", description="Scanned image URL.")
    status: str = Field(
        default="recorded",
        description="recorded, corrected, released, superseded, or vacated.",
    )
    correcting_instrument_number: Optional[str] = Field(
        default=None, description="Instrument that corrects or releases this one, or null."
    )


class Attachment(BaseModel):
    """Uploaded survey exhibit, dated boundary photograph, or correspondence."""

    attachment_id: str = Field(default="", description="Primary key.")
    entity_type: str = Field(
        default="parcel",
        description="parcel, complaint, inspection, permit, notice, or recorded_document.",
    )
    entity_id: str = Field(default="", description="Identifier of the attached entity.")
    document_group: str = Field(
        default="SURVEY",
        description="SURVEY, PHOTOGRAPH, CORRESPONDENCE, NOTICE, PERMIT, DEED, or APPLICATION.",
    )
    document_category: str = Field(default="", description="Finer category within the group.")
    attachment_kind: str = Field(
        default="survey_exhibit",
        description="survey_exhibit, boundary_photograph, complaint_correspondence, recorded_plat_image, notice_image, or permit_plan.",
    )
    file_name: str = Field(default="", description="Original file name, at most 255 characters.")
    content_type: str = Field(default="application/pdf", description="Validated MIME type.")
    size_bytes: int = Field(default=1, ge=1, description="File size from 1 to 26,214,400 bytes.")
    sha256: str = Field(default="", description="64-hex-character integrity and dedupe digest.")
    virtual_folder: Optional[str] = Field(
        default=None, description="Organizing folder path."
    )
    uploaded_by: str = Field(default="public_portal", description="Account identifier of uploader.")
    uploaded_date: str = Field(default="", description="Server-time upload datetime.")
    status: str = Field(default="pending", description="pending, accepted, or rejected.")
    status_date: str = Field(default="", description="Datetime of last status change.")
    rejection_reason: Optional[str] = Field(
        default=None, description="Required when status is rejected."
    )
    public_visible: bool = Field(
        default=False, description="Whether neighbours may see the attachment."
    )
    title_viewable: bool = Field(default=True, description="Title-view privilege flag.")
    downloadable: bool = Field(default=True, description="Download privilege flag.")
    deletable: bool = Field(
        default=True, description="True until linked to a filed complaint or recorded document."
    )
    captured_at: Optional[str] = Field(
        default=None, description="Required for boundary_photograph; not future."
    )
    capture_latitude: Optional[float] = Field(
        default=None, description="Optional WGS84 latitude of photograph."
    )
    capture_longitude: Optional[float] = Field(
        default=None, description="Optional WGS84 longitude of photograph."
    )
    capture_bearing_deg: Optional[float] = Field(
        default=None, ge=0.0, lt=360.0, description="Optional compass bearing, 0 to under 360."
    )
    survey_type: Optional[str] = Field(default=None, description="Required for survey_exhibit.")
    surveyor_license: Optional[str] = Field(default=None, description="Required for survey_exhibit.")
    survey_date: Optional[str] = Field(default=None, description="Required for survey_exhibit.")
    correspondence_direction: Optional[str] = Field(
        default=None, description="inbound or outbound; required for correspondence."
    )
    correspondence_date: Optional[str] = Field(
        default=None, description="Date of the letter or email; not future."
    )
    correspondent_name: Optional[str] = Field(
        default=None, description="Who sent or received the correspondence."
    )
    description: Optional[str] = Field(
        default=None, description="Free-form caption up to 2000 characters."
    )


class Permit(BaseModel):
    """A development or land-use permit on a parcel."""

    permit_id: str = Field(default="", description="Primary key.")
    permit_number: str = Field(default="", description="Agency-issued unique permit number.")
    parcel_id: str = Field(default="", description="Permitted parcel.")
    parcel_number: str = Field(default="", description="Permitted parcel APN.")
    record_type: str = Field(default="", description="Accela-style permit record type.")
    description: str = Field(default="", description="Scope description.")
    scope_structures: List[str] = Field(
        default_factory=list, description="Structures that can encroach."
    )
    applicant_name: str = Field(default="", description="Applicant name.")
    applied_date: str = Field(default="", description="Application date, not future.")
    issued_date: Optional[str] = Field(default=None, description="Issue date, or null.")
    expiration_date: Optional[str] = Field(
        default=None, description="Expiration date after issued_date, or null."
    )
    finaled_date: Optional[str] = Field(default=None, description="Final inspection date, or null.")
    status: str = Field(default="applied", description="Permit lifecycle status.")
    public_visible: bool = Field(
        default=True, description="Whether non-owning callers may see the permit."
    )


class NoticeRecord(BaseModel):
    """A notice of violation, encroachment notice, or abatement order."""

    notice_id: str = Field(default="", description="Primary key.")
    notice_number: str = Field(default="", description="Unique notice number.")
    parcel_id: str = Field(default="", description="Parcel the notice burdens.")
    parcel_number: str = Field(default="", description="APN of the burdened parcel.")
    notice_type: str = Field(default="", description="Notice type code.")
    issued_by: str = Field(default="", description="Issuing agency or unit.")
    issued_date: str = Field(default="", description="Issue date, not future.")
    violation_description: str = Field(default="", description="Description of the violation.")
    code_section: str = Field(default="", description="Cited ordinance section.")
    related_complaint_id: Optional[str] = Field(
        default=None, description="Case that generated the notice, or null."
    )
    related_permit_id: Optional[str] = Field(default=None, description="Related permit, or null.")
    compliance_due_date: str = Field(
        default="", description="Correction deadline after issued_date."
    )
    served_method: str = Field(default="certified_mail", description="How the notice was served.")
    status: str = Field(default="issued", description="Notice lifecycle status.")
    status_date: str = Field(default="", description="Datetime of last status change.")
    status_notes: Optional[str] = Field(default=None, description="Explanation of state change.")
    document_id: Optional[str] = Field(default=None, description="Scanned notice attachment.")
    public_visible: bool = Field(
        default=True, description="Whether non-owning callers may see the notice."
    )


class AttributeValue(BaseModel):
    """One allowed key/name option of a list-typed service attribute."""

    key: str = Field(default="", description="Machine value submitted by the filer.")
    name: str = Field(default="", description="Human-readable option label.")


class ComplaintAttributeDef(BaseModel):
    """An Open311 service-definition attribute definition."""

    service_code: str = Field(default="", description="Owning service.")
    code: str = Field(default="", description="Attribute identifier used as attribute[code]=value.")
    datatype: str = Field(
        default="string",
        description="string, number, datetime, text, singlevaluelist, or multivaluelist.",
    )
    variable: bool = Field(default=True, description="True when user input is needed.")
    required: bool = Field(default=False, description="Whether the attribute is required.")
    order: int = Field(default=1, ge=1, description="Display order, unique per service.")
    description: str = Field(default="", description="Instructions to the filer.")
    datatype_description: Optional[str] = Field(default=None, description="Optional datatype hint.")
    values: List[AttributeValue] = Field(
        default_factory=list, description="Allowed options for list datatypes."
    )


class ComplaintType(BaseModel):
    """An Open311 service catalogue entry."""

    service_code: str = Field(default="", description="Unique service request type key.")
    service_name: str = Field(default="", description="Human-readable service name.")
    description: str = Field(default="", description="Brief service description.")
    group: str = Field(default="property_disputes", description="Category grouping.")
    metadata: bool = Field(
        default=True, description="Whether a service-definition call is required."
    )
    type: str = Field(default="realtime", description="realtime, batch, or blackbox.")
    keywords: str = Field(default="", description="Comma-separated search synonyms.")
    active: bool = Field(default=True, description="Whether the service may be filed.")
    intake_window_id: str = Field(default=DEFAULT_WINDOW_ID, description="Governing intake window.")
    required_document_groups: List[str] = Field(
        default_factory=lambda: ["SURVEY", "PHOTOGRAPH"],
        description="Evidence document groups mandatory before filing.",
    )
    sla_days: int = Field(default=10, ge=1, le=30, description="Expected fulfilment days.")


class CaseNote(BaseModel):
    """One entry on a complaint's case timeline."""

    note_id: str = Field(default="", description="Primary key.")
    note_type: str = Field(
        default="clerk_note",
        description="party_statement, clerk_note, or respondent_response.",
    )
    note: str = Field(default="", description="Note text up to 2000 characters.")
    media_attachment_ids: List[str] = Field(
        default_factory=list, description="Attachments associated with the note."
    )
    created_datetime: str = Field(default="", description="When the note was recorded.")


class Complaint(BaseModel):
    """A filed boundary-encroachment case (Open311 request + workflow stage)."""

    complaint_id: str = Field(default="", description="Open311 service_request_id, generated on filing.")
    service_code: str = Field(default="", description="Filed service type.")
    service_name: str = Field(default="", description="Service name from complaint_type.")
    jurisdiction_id: str = Field(default=JURISDICTION_ID, description="Jurisdiction identifier.")
    subject_parcel_id: str = Field(default="", description="Claimant parcel.")
    subject_parcel_number: str = Field(default="", description="Claimant parcel APN.")
    respondent_parcel_id: str = Field(default="", description="Adjacent neighbour parcel.")
    respondent_parcel_number: str = Field(default="", description="Neighbour parcel APN.")
    address_string: Optional[str] = Field(default=None, description="Complaint location.")
    address_id: Optional[str] = Field(default=None, description="Optional internal address id.")
    lat: Optional[float] = Field(default=None, description="WGS84 latitude if no address string.")
    long: Optional[float] = Field(default=None, description="WGS84 longitude if no address string.")
    description: str = Field(default="", description="Full narrative up to 4000 characters.")
    media_url: Optional[str] = Field(default=None, description="URL to an uploaded attachment.")
    attributes: Dict[str, Union[str, int, float, List[str]]] = Field(
        default_factory=dict, description="attribute[code]=value pairs."
    )
    status: str = Field(default="open", description="open or closed.")
    case_stage: str = Field(default=RECORD_COMPLAINT, description="Code-enforcement stage.")
    status_notes: Optional[str] = Field(
        default=None, description="Explanation required on closure or stage change."
    )
    agency_responsible: str = Field(
        default=AGENCY_RESPONSIBLE, description="Responsible agency."
    )
    service_notice: Optional[str] = Field(
        default=None, description="Action expected to fulfil the request."
    )
    requested_datetime: str = Field(default="", description="Filing datetime with timezone.")
    updated_datetime: str = Field(default="", description="Last modified datetime.")
    expected_datetime: str = Field(default="", description="requested_datetime plus sla_days.")
    closed_datetime: Optional[str] = Field(
        default=None, description="Required when status is closed."
    )
    submitter_name: Optional[str] = Field(default=None, description="Submitter name.")
    submitter_email: Optional[str] = Field(default=None, description="Submitter email.")
    submitter_phone: Optional[str] = Field(default=None, description="Submitter phone.")
    account_id: Optional[str] = Field(default=None, description="Optional Open311 account id.")
    public_visible: bool = Field(
        default=False, description="If false, respondent-side fields are redacted."
    )
    duplicate_of_complaint_id: Optional[str] = Field(
        default=None, description="Set when the complaint is deduplicated."
    )
    case_notes: List[CaseNote] = Field(
        default_factory=list, description="Case timeline entries."
    )


class Inspection(BaseModel):
    """An inspector site visit on a complaint."""

    inspection_id: str = Field(default="", description="Generated primary key.")
    complaint_id: str = Field(default="", description="Owning case.")
    type: str = Field(
        default="BOUNDARY_ENCROACHMENT_SITE_VISIT", description="Inspection type."
    )
    inspector_id: str = Field(default="", description="Assigned inspector id.")
    inspector_full_name: str = Field(default="", description="Assigned inspector display name.")
    district_id: str = Field(default="", description="Coverage district.")
    status: str = Field(
        default="Pending", description="Pending, Scheduled, In Progress, Completed, or Canceled."
    )
    category: Optional[str] = Field(default=None, description="Insp Scheduled once scheduled.")
    schedule_date: Optional[str] = Field(default=None, description="Scheduled date.")
    schedule_start_time: Optional[str] = Field(default=None, description="HH:MM:SS start time.")
    schedule_end_time: Optional[str] = Field(default=None, description="HH:MM:SS end time.")
    schedule_start_ampm: Optional[str] = Field(default=None, description="AM or PM.")
    schedule_end_ampm: Optional[str] = Field(default=None, description="AM or PM.")
    request_comment: Optional[str] = Field(default=None, description="Requestor comment.")
    requestor_name: Optional[str] = Field(default=None, description="Requestor name.")
    requestor_phone: Optional[str] = Field(default=None, description="Requestor phone.")
    request_date: Optional[str] = Field(default=None, description="When the visit was requested.")
    completed_date: Optional[str] = Field(default=None, description="Completion date.")
    completed_time: Optional[str] = Field(default=None, description="Completion time.")
    result_type: Optional[str] = Field(default=None, description="Approved, Denied, or Informational.")
    result_comment: Optional[str] = Field(default=None, description="Inspector result comment.")
    major_violation: int = Field(default=0, ge=0, description="Major violation count.")
    required_inspection: str = Field(default="Y", description="Y or N.")
    latitude: Optional[float] = Field(default=None, description="WGS84 inspection latitude.")
    longitude: Optional[float] = Field(default=None, description="WGS84 inspection longitude.")
    surveyor_present: bool = Field(default=False, description="Whether a licensed surveyor attended.")
    generated_notice_id: Optional[str] = Field(
        default=None, description="Notice spawned by an adverse result, or null."
    )


class InspectionSlot(BaseModel):
    """A read-only bookable site-visit slot derived from inspector, type and policy."""

    slot_id: str = Field(default="", description="Primary key.")
    type: str = Field(default="", description="Inspection type.")
    inspector_id: str = Field(default="", description="Inspector offering the slot.")
    district_id: str = Field(default="", description="District of the slot.")
    date: str = Field(default="", description="Date within the booking horizon.")
    start_time: str = Field(default="", description="HH:MM:SS start time.")
    end_time: str = Field(default="", description="HH:MM:SS end time.")
    available: bool = Field(default=True, description="False once held by an inspection.")


class IntakeWindow(BaseModel):
    """Published intake and scheduling policy for a service."""

    window_id: str = Field(default="", description="Primary key.")
    service_code: str = Field(default="", description="Governing service.")
    opens_at: str = Field(default="", description="Overall filing window open instant.")
    closes_at: str = Field(default="", description="Overall filing window close instant.")
    days_of_week: List[int] = Field(
        default_factory=lambda: [1, 2, 3, 4, 5],
        description="Counter days, 1=Monday through 7=Sunday.",
    )
    daily_start_time: str = Field(default="08:00", description="Daily counter opening time.")
    daily_end_time: str = Field(default="17:00", description="Daily counter closing time.")
    slot_horizon_days: int = Field(default=28, ge=1, le=31, description="Booking horizon in days.")
    schedule_cutoff_hours: int = Field(default=24, ge=0, description="Minimum lead time.")
    min_days_out: int = Field(default=1, ge=0, description="Minimum days out for a slot.")
    max_days_out: int = Field(default=28, ge=0, description="Maximum days out for a slot.")
    capacity_per_day: int = Field(default=6, ge=1, description="Visits per inspector per day.")
    required_document_groups: List[str] = Field(
        default_factory=lambda: ["SURVEY", "PHOTOGRAPH"],
        description="Evidence document groups required for filing.",
    )


class Inspector(BaseModel):
    """An inspector who may perform specific inspection types in a district."""

    inspector_id: str = Field(default="", description="Primary key.")
    full_name: str = Field(default="", description="Inspector display name.")
    district_id: str = Field(default="", description="Coverage district.")
    inspection_types: List[str] = Field(
        default_factory=list, description="Inspection types this inspector may perform."
    )
    license_number: Optional[str] = Field(
        default=None, description="Optional surveyor or engineering registration."
    )
    active: bool = Field(default=True, description="Whether the inspector may receive bookings.")


# ---------------------------------------------------------------------------
# Default fixtures for the catalogue / policy layer
# ---------------------------------------------------------------------------

_COMPLAINT_TYPE_ROWS = [
    ("BNDRY-ENC", "Boundary Encroachment", "property_disputes", True,
     "boundary, encroachment, fence, property line",
     "A structure, fence, wall, driveway, utility line or grading appears to cross the recorded property line between two parcels."),
    ("BNDRY-MON", "Boundary Monument Disturbed", "property_disputes", True,
     "monument, pin, corner, survey marker",
     "A survey monument, pin or corner marker appears to be displaced or missing."),
    ("BNDRY-SUR", "Survey Exhibit Verification", "land_records", True,
     "survey, plat, exhibit, metes and bounds",
     "Review of a recorded survey exhibit or plat against the parcel of record."),
    ("BNDRY-DRN", "Drainage or Grading Dispute", "property_disputes", True,
     "drainage, grading, swale, runoff",
     "Grading or drainage work appears to alter the flow of water across a property line."),
    ("BNDRY-ACC", "Access and Easement Dispute", "property_disputes", True,
     "easement, access, right of way",
     "Access across a recorded easement or right of way is disputed between neighbours."),
    ("BNDRY-TRE", "Boundary Tree or Hedge Dispute", "property_disputes", True,
     "tree, hedge, vegetation, overhang",
     "A tree, hedge or other vegetation on or across the boundary line is disputed."),
    ("BNDRY-STR", "Structure Across Boundary Line", "property_disputes", True,
     "wall, footing, garage, structure",
     "A building, wall or footing appears to be constructed across the boundary line."),
    ("BNDRY-DRW", "Driveway or Approach Encroachment", "property_disputes", True,
     "driveway, apron, approach, curb",
     "A driveway, apron or approach appears to encroach across the property line."),
    ("BNDRY-UTL", "Utility Line Encroachment", "property_disputes", True,
     "utility, conduit, pipe, service line",
     "A utility line, conduit or pipe appears to cross the property line without an easement."),
    ("BNDRY-PER", "Encroachment Permit Review", "permits_land_use", True,
     "permit, encroachment permit, right of way",
     "Review of an encroachment permit against the recorded parcel lines."),
    ("DEED-COR", "Deed Correction or Scrivener's Error", "land_records", True,
     "deed, correction, instrument",
     "A recorded deed contains a scrivener's error that requires correction by a new instrument."),
    ("PLAT-REC", "Plat or Survey Recording Question", "land_records", True,
     "plat, recording, book and page",
     "A question about the recording of a plat or survey and its book and page reference."),
    ("NOV-APP", "Notice of Violation Appeal", "code_enforcement", True,
     "notice, violation, appeal, abatement",
     "Appeal of a notice of violation issued by code enforcement."),
    ("RCD-REC", "Request Recorded Document Copy", "land_records", False,
     "copy, certified, image",
     "Request a certified or plain copy of a recorded document image."),
    ("ASR-COR", "Assessor Record Correction", "land_records", True,
     "assessor, APN, acreage, owner",
     "Correction of an assessor record such as APN, acreage or owner of record."),
    ("CMP-STS", "Case Status Enquiry", "property_disputes", False,
     "status, case, update",
     "Enquiry about the status of an existing complaint case."),
]


def _default_complaint_types() -> Dict[str, ComplaintType]:
    """Build the default Open311 service catalogue."""
    catalog: Dict[str, ComplaintType] = {}
    for code, name, group, meta, keywords, display in _COMPLAINT_TYPE_ROWS:
        catalog[code] = ComplaintType(
            service_code=code,
            service_name=name,
            description=display,
            group=group,
            metadata=meta,
            type="realtime",
            keywords=keywords,
            active=True,
            intake_window_id=DEFAULT_WINDOW_ID,
            required_document_groups=["SURVEY", "PHOTOGRAPH"],
            sla_days=10,
        )
    return catalog


_BNDRY_ENC_ATTRS = [
    ("ENCROACH_TYPE", "singlevaluelist", True, 1,
     "What type of improvement crosses the line?",
     "Select the type of encroaching improvement",
     [("STR", "Structure Footing"), ("FEN", "Fence"), ("WAL", "Wall"),
      ("DRV", "Driveway/Approach"), ("LND", "Landscaping"), ("GRD", "Grading"),
      ("UTL", "Utility Line"), ("TRE", "Tree/Hedge")]),
    ("DATE_FIRST_OBSERVED", "datetime", True, 2,
     "When did you first observe the encroachment?", None, []),
    ("EST_ENCROACH_FT", "number", False, 3,
     "Estimated depth of encroachment in feet across the line.", None, []),
    ("MONUMENT_CONDITION", "singlevaluelist", True, 4,
     "Condition of the corner monument at the disputed line", None,
     [("INT", "Intact"), ("DIS", "Displaced"), ("MIS", "Missing"), ("NON", "None Found")]),
    ("SURVEY_AVAILABLE", "singlevaluelist", True, 5,
     "Is a survey available?", None, [("Y", "Yes"), ("N", "No")]),
    ("PRIOR_CORRESPONDENCE", "singlevaluelist", True, 6,
     "Has there been prior correspondence with the neighbour?", None,
     [("Y", "Yes"), ("N", "No")]),
    ("AFFECTED_IMPROVEMENT", "multivaluelist", False, 7,
     "Which improvements are affected?", None,
     [("FEN", "Fence"), ("SHD", "Shed"), ("GAR", "Garage"), ("PAT", "Patio"),
      ("RWL", "Retaining Wall"), ("SEP", "Septic"), ("POL", "Pool")]),
    ("REQUESTED_RESOLUTION", "singlevaluelist", True, 8,
     "What resolution is requested?", None,
     [("SUR", "Surveyor Verification"), ("ABT", "Notice to Abate"),
      ("MED", "Mediation Referral"), ("PRM", "Permit Condition Review"),
      ("LEG", "Legal Referral")]),
    ("ACCESS_PERMISSION", "singlevaluelist", True, 9,
     "May the inspector enter the subject parcel?", None, [("Y", "Yes"), ("N", "No")]),
    ("NARRATIVE", "text", False, 10,
     "Additional detail about the encroachment.", None, []),
]


def _default_attribute_defs() -> Dict[str, ComplaintAttributeDef]:
    """Build the default service-definition attributes for BNDRY-ENC."""
    defs: Dict[str, ComplaintAttributeDef] = {}
    for code, datatype, required, order, display, dtype_desc, values in _BNDRY_ENC_ATTRS:
        defs["BNDRY-ENC:%s" % code] = ComplaintAttributeDef(
            service_code="BNDRY-ENC",
            code=code,
            datatype=datatype,
            variable=True,
            required=required,
            order=order,
            description=display,
            datatype_description=dtype_desc,
            values=[AttributeValue(key=k, name=n) for k, n in values],
        )
    return defs


def _default_intake_windows() -> Dict[str, IntakeWindow]:
    """Build the default intake / scheduling policy window."""
    return {
        DEFAULT_WINDOW_ID: IntakeWindow(
            window_id=DEFAULT_WINDOW_ID,
            service_code="BNDRY-ENC",
            opens_at="2026-04-06T08:00:00-05:00",
            closes_at="2026-06-30T17:00:00-05:00",
            days_of_week=[1, 2, 3, 4, 5],
            daily_start_time="08:00",
            daily_end_time="17:00",
            slot_horizon_days=28,
            schedule_cutoff_hours=24,
            min_days_out=1,
            max_days_out=28,
            capacity_per_day=6,
            required_document_groups=["SURVEY", "PHOTOGRAPH"],
        )
    }


def _default_inspectors() -> Dict[str, Inspector]:
    """Build the default inspector roster."""
    rows = [
        ("INS-114", "M. Okafor", "D1 North"),
        ("INS-118", "R. Delgado", "D1 North"),
        ("INS-203", "T. Lindqvist", "D2 Central"),
        ("INS-207", "A. Bhatt", "D2 Central"),
        ("INS-311", "J. Fairweather", "D3 South"),
        ("INS-315", "L. Ngata", "D3 South"),
    ]
    roster: Dict[str, Inspector] = {}
    for inspector_id, name, district in rows:
        roster[inspector_id] = Inspector(
            inspector_id=inspector_id,
            full_name=name,
            district_id=district,
            inspection_types=list(INSPECTION_TYPES),
            license_number=None,
            active=True,
        )
    return roster


class MeridianCountyState(BaseModel):
    """Complete portal state: parcel file, recorder index, and case workflow."""

    current_time: str = Field(
        default="2026-04-14T10:37:38-05:00", description="Current time as an ISO-8601 string."
    )
    jurisdiction_id: str = Field(
        default=JURISDICTION_ID, description="Open311 jurisdiction identifier."
    )
    parcels: Dict[str, Parcel] = Field(default_factory=dict, description="Parcels keyed by parcel_id.")
    parties: Dict[str, Party] = Field(default_factory=dict, description="Parties keyed by party_id.")
    recorded_documents: Dict[str, RecordedDocument] = Field(
        default_factory=dict, description="Recorder instruments keyed by instrument_number."
    )
    attachments: Dict[str, Attachment] = Field(
        default_factory=dict, description="Attachments keyed by attachment_id."
    )
    permits: Dict[str, Permit] = Field(default_factory=dict, description="Permits keyed by permit_id.")
    notices: Dict[str, NoticeRecord] = Field(
        default_factory=dict, description="Notice records keyed by notice_id."
    )
    complaint_types: Dict[str, ComplaintType] = Field(
        default_factory=_default_complaint_types, description="Service catalogue keyed by service_code."
    )
    complaint_attribute_defs: Dict[str, ComplaintAttributeDef] = Field(
        default_factory=_default_attribute_defs,
        description="Service-definition attributes keyed by service_code:code.",
    )
    intake_windows: Dict[str, IntakeWindow] = Field(
        default_factory=_default_intake_windows, description="Intake windows keyed by window_id."
    )
    inspectors: Dict[str, Inspector] = Field(
        default_factory=_default_inspectors, description="Inspectors keyed by inspector_id."
    )
    complaints: Dict[str, Complaint] = Field(
        default_factory=dict, description="Complaints keyed by complaint_id."
    )
    inspections: Dict[str, Inspection] = Field(
        default_factory=dict, description="Inspections keyed by inspection_id."
    )
    complaint_counter: int = Field(default=293900, ge=0, description="Next complaint service request id.")
    inspection_counter: int = Field(default=4410, ge=0, description="Next inspection sequence id.")
    attachment_counter: int = Field(default=0, ge=0, description="Next attachment sequence id.")
    notice_counter: int = Field(default=11800, ge=0, description="Next notice sequence id.")
    note_counter: int = Field(default=0, ge=0, description="Next case-note sequence id.")


DATABASE_SCHEMA = [
    ParcelGeometry,
    Parcel,
    Party,
    RecordedDocument,
    Attachment,
    Permit,
    NoticeRecord,
    AttributeValue,
    ComplaintAttributeDef,
    ComplaintType,
    CaseNote,
    Complaint,
    Inspection,
    InspectionSlot,
    IntakeWindow,
    Inspector,
    MeridianCountyState,
]


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/jurisdiction_id",
        "/parcels",
        "/parties",
        "/recorded_documents",
        "/attachments",
        "/permits",
        "/notices",
        "/complaint_types",
        "/complaint_attribute_defs",
        "/intake_windows",
        "/inspectors",
        "/complaints",
        "/inspections",
        "/complaint_counter",
        "/inspection_counter",
        "/attachment_counter",
        "/notice_counter",
        "/note_counter",
    ],
    "advance": [
        "/current_time",
        "/attachments",
        "/complaints",
        "/inspections",
        "/notices",
        "/complaint_counter",
        "/inspection_counter",
        "/attachment_counter",
        "/notice_counter",
        "/note_counter",
    ],
    "protected": [
        "/parcels",
        "/parties",
        "/recorded_documents",
        "/permits",
        "/complaint_types",
        "/complaint_attribute_defs",
        "/intake_windows",
        "/inspectors",
    ],
    "collections": {
        "/parcels": {"key": "parcel_id"},
        "/parties": {"key": "party_id"},
        "/recorded_documents": {"key": "instrument_number"},
        "/attachments": {"key": "attachment_id", "counter": "/attachment_counter"},
        "/permits": {"key": "permit_id"},
        "/notices": {"key": "notice_id", "counter": "/notice_counter"},
        "/complaint_types": {"key": "service_code"},
        "/complaint_attribute_defs": {"key": "code"},
        "/complaints": {"key": "complaint_id", "counter": "/complaint_counter"},
        "/inspections": {"key": "inspection_id", "counter": "/inspection_counter"},
        "/intake_windows": {"key": "window_id"},
        "/inspectors": {"key": "inspector_id"},
    },
}


def _authoring_diff(before, after, prefix=""):
    """Yield the deepest JSON pointers whose values differ between two states."""
    if isinstance(before, dict) and isinstance(after, dict):
        keys = sorted(set(list(before.keys()) + list(after.keys())), key=str)
        for key in keys:
            pointer = "%s/%s" % (prefix, key)
            if key not in before or key not in after:
                yield pointer
            else:
                for item in _authoring_diff(before[key], after[key], pointer):
                    yield item
        return
    if isinstance(before, list) and isinstance(after, list):
        if len(before) != len(after):
            yield prefix or "/"
            return
        for index in range(len(before)):
            for item in _authoring_diff(before[index], after[index], "%s/%d" % (prefix, index)):
                yield item
        return
    if before != after or type(before) is not type(after):
        yield prefix or "/"


def _authoring_matches(pointer: str, prefix: str) -> bool:
    """Whether a JSON pointer falls under a policy prefix ('*' matches one segment)."""
    pointer_parts = [p for p in str(pointer).split("/") if p != ""]
    prefix_parts = [p for p in str(prefix).split("/") if p != ""]
    if len(prefix_parts) > len(pointer_parts):
        return False
    for lhs, rhs in zip(pointer_parts, prefix_parts):
        if rhs == "*":
            continue
        if lhs != rhs:
            return False
    return True


def _authoring_validate_state(state: dict) -> None:
    """Raise ValueError for broken links, identity conflicts, or incomplete effects."""
    if not isinstance(state, dict):
        raise ValueError("state must be a JSON object")

    parcels = state.get("parcels", {}) or {}
    complaints = state.get("complaints", {}) or {}
    permits = state.get("permits", {}) or {}
    inspections = state.get("inspections", {}) or {}
    notices = state.get("notices", {}) or {}
    documents = state.get("recorded_documents", {}) or {}
    parties = state.get("parties", {}) or {}
    attachments = state.get("attachments", {}) or {}

    rows = [
        ("parcels", parcels, "parcel_id"),
        ("parties", parties, "party_id"),
        ("recorded_documents", documents, "instrument_number"),
        ("attachments", attachments, "attachment_id"),
        ("permits", permits, "permit_id"),
        ("notices", notices, "notice_id"),
        ("complaints", complaints, "complaint_id"),
        ("inspections", inspections, "inspection_id"),
    ]
    for name, collection, key_field in rows:
        if not isinstance(collection, dict):
            raise ValueError("%s must be an object keyed by %s" % (name, key_field))
        for key, row in collection.items():
            if not isinstance(row, dict):
                raise ValueError("%s row %s is not an object" % (name, key))
            row_key = row.get(key_field)
            if row_key and str(row_key) != str(key):
                raise ValueError(
                    "%s row key %s conflicts with %s=%s"
                    % (name, key, key_field, row_key)
                )

    for key, party in parties.items():
        if party.get("parcel_id") not in parcels:
            raise ValueError("party %s references unknown parcel %s" % (key, party.get("parcel_id")))

    for key, document in documents.items():
        if document.get("parcel_id") not in parcels:
            raise ValueError(
                "recorded document %s references unknown parcel %s" % (key, document.get("parcel_id"))
            )
        correcting = document.get("correcting_instrument_number")
        if correcting and correcting not in documents:
            raise ValueError(
                "recorded document %s points at unknown correcting instrument %s" % (key, correcting)
            )

    for key, permit in permits.items():
        if permit.get("parcel_id") not in parcels:
            raise ValueError("permit %s references unknown parcel %s" % (key, permit.get("parcel_id")))
        issued = permit.get("issued_date")
        applied = permit.get("applied_date")
        if issued and applied and str(issued) < str(applied):
            raise ValueError("permit %s has issued_date before applied_date" % key)

    for key, notice in notices.items():
        if notice.get("parcel_id") not in parcels:
            raise ValueError("notice %s references unknown parcel %s" % (key, notice.get("parcel_id")))
        related = notice.get("related_complaint_id")
        if related and related not in complaints:
            raise ValueError("notice %s references unknown complaint %s" % (key, related))
        issued = notice.get("issued_date")
        due = notice.get("compliance_due_date")
        if issued and due and str(due) <= str(issued):
            raise ValueError("notice %s has compliance_due_date not after issued_date" % key)

    for key, complaint in complaints.items():
        subject = complaint.get("subject_parcel_id")
        respondent = complaint.get("respondent_parcel_id")
        if subject not in parcels:
            raise ValueError("complaint %s references unknown subject parcel %s" % (key, subject))
        if respondent not in parcels:
            raise ValueError("complaint %s references unknown respondent parcel %s" % (key, respondent))
        if subject == respondent:
            raise ValueError("complaint %s names the same parcel twice" % key)
        if complaint.get("subject_parcel_number") and complaint.get("subject_parcel_number") != parcels[subject].get("parcel_number"):
            raise ValueError("complaint %s carries a conflicting subject parcel number" % key)
        duplicate = complaint.get("duplicate_of_complaint_id")
        if duplicate and duplicate not in complaints:
            raise ValueError("complaint %s references unknown duplicate %s" % (key, duplicate))
        if complaint.get("status") == "closed":
            if not complaint.get("closed_datetime"):
                raise ValueError("closed complaint %s has no closed_datetime" % key)
            if not complaint.get("status_notes"):
                raise ValueError("closed complaint %s has no status_notes" % key)

    for key, inspection in inspections.items():
        if inspection.get("complaint_id") not in complaints:
            raise ValueError(
                "inspection %s references unknown complaint %s" % (key, inspection.get("complaint_id"))
            )
        if inspection.get("status") == "Completed":
            if not inspection.get("completed_date"):
                raise ValueError("completed inspection %s has no completed_date" % key)
            if not inspection.get("result_type"):
                raise ValueError("completed inspection %s has no result_type" % key)

    for pointer, spec in AUTHORING_POLICY["collections"].items():
        collection = state.get(pointer.strip("/"), {})
        counter = spec.get("counter")
        if counter and isinstance(collection, dict) and collection:
            raw = state.get(counter.strip("/"), 0)
            if not isinstance(raw, int) or raw < 0:
                raise ValueError("counter %s must be a non-negative integer" % counter)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate an authored seed/advance transition; raises ValueError when invalid."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")
    allowed = AUTHORING_POLICY.get(mode, [])
    protected = AUTHORING_POLICY.get("protected", [])
    changes = sorted(set(_authoring_diff(before, after)))
    for pointer in changes:
        if any(_authoring_matches(pointer, prefix) for prefix in protected):
            raise ValueError("protected pointer %s may not be written in %s mode" % (pointer, mode))
        if not any(_authoring_matches(pointer, prefix) for prefix in allowed):
            raise ValueError("pointer %s is not writable in %s mode" % (pointer, mode))
    if mode == "advance":
        committed = ["/parcels", "/parties", "/recorded_documents", "/permits"]
        for pointer in changes:
            if any(_authoring_matches(pointer, prefix) for prefix in committed):
                raise ValueError("committed history %s may not be rewritten" % pointer)
    _authoring_validate_state(after)


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class MeridianCountyLandRecords:
    """County land-records and property-dispute portal."""

    def __init__(self, config: dict):
        """Initialize the environment; all state lives in self.config."""
        self.config = MeridianCountyState(**config)

    # -- internal helpers ---------------------------------------------------

    def _err(self, code: int, description: str):
        """Build the standard error envelope."""
        return [{"code": code, "description": description}]

    def _check(
        self,
        field: str,
        value,
        kind: str = "str",
        min_value: Optional[float] = None,
        max_value: Optional[float] = None,
        max_len: Optional[int] = None,
    ) -> Tuple[Optional[list], Union[str, int, float, bool, List[str], date, datetime, None]]:
        """Validate one tool parameter; return (error_envelope_or_None, value).

        Malformed requests are refused with a controlled 400 envelope instead of
        crashing or being silently coerced.
        """
        if value is None:
            return None, None
        if kind == "bool":
            if not isinstance(value, bool):
                return self._err(400, "INVALID_PARAMETER: %s must be a boolean." % field), None
            return None, value
        if kind == "dict":
            if not isinstance(value, dict):
                return (
                    self._err(400, "INVALID_PARAMETER: %s must be an object of key/value pairs." % field),
                    None,
                )
            return None, value
        if kind == "list_str":
            if isinstance(value, (str, bytes, dict)) or not isinstance(value, (list, tuple)):
                return self._err(400, "INVALID_PARAMETER: %s must be an array of strings." % field), None
            items = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    return (
                        self._err(
                            400,
                            "INVALID_PARAMETER: %s must contain only non-empty strings." % field,
                        ),
                        None,
                    )
                items.append(item)
            return None, items
        if kind == "int" or kind == "float":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return self._err(400, "INVALID_PARAMETER: %s must be a number." % field), None
            number = value
            if kind == "int":
                if isinstance(number, float):
                    if (not number.is_integer()) or abs(number) > 1e15:
                        return (
                            self._err(400, "INVALID_PARAMETER: %s must be a whole number." % field),
                            None,
                        )
                number = int(number)
            else:
                number = float(number)
            if min_value is not None and number < min_value:
                return (
                    self._err(400, "INVALID_PARAMETER: %s must be at least %s." % (field, min_value)),
                    None,
                )
            if max_value is not None and number > max_value:
                return (
                    self._err(400, "INVALID_PARAMETER: %s must be at most %s." % (field, max_value)),
                    None,
                )
            return None, number
        if not isinstance(value, str):
            return self._err(400, "INVALID_PARAMETER: %s must be a string." % field), None
        if max_len is not None and len(value) > max_len:
            return (
                self._err(
                    400, "PARAMETER_TOO_LONG: %s must be at most %d characters." % (field, max_len)
                ),
                None,
            )
        return None, value

    def _clamp_limit(self, value, default: int, ceiling: int = 1000) -> int:
        """Clamp a validated numeric limit into the supported reporting range."""
        if value is None:
            return default
        return max(1, min(ceiling, int(value)))

    def _require(self, field: str, value):
        """Validate a required string parameter; returns (error_envelope_or_None, text).

        A missing or blank required parameter is a malformed request and is refused
        with a 400 envelope before any part of the request is processed or written.
        """
        error, text = self._check(field, value)
        if error is not None:
            return error, None
        if text is None or not str(text).strip():
            return (
                self._err(400, "MISSING_PARAMETER: %s is required and may not be blank." % field),
                None,
            )
        return None, str(text)

    def _now(self) -> datetime:
        """Current instant taken from the state clock."""
        return _parse_dt(self.config.current_time)

    def _today(self) -> date:
        """Current local date taken from the state clock."""
        return self._now().date()

    def _find_by_uuid(self, ll_uuid: str):
        """Look up a parcel by its persistent Regrid uuid."""
        for parcel in sorted(self.config.parcels.values(), key=lambda p: p.parcel_id):
            if parcel.ll_uuid == str(ll_uuid):
                return parcel
        return None

    def _parcel_feature(self, parcel: Parcel, score: float) -> dict:
        """Shape one parcel as a Regrid-style GeoJSON feature."""
        parts = [p for p in parcel.parcel_id.strip("/").split("/") if p]
        feature_id = int(parts[-1]) if parts and parts[-1].isdigit() else 0
        return {
            "type": "Feature",
            "id": feature_id,
            "geometry": parcel.geometry.model_dump(),
            "properties": {
                "headline": parcel.headline,
                "path": parcel.parcel_id,
                "ll_uuid": parcel.ll_uuid,
                "score": score,
                "fields": {
                    "parcelnumb": parcel.parcel_number,
                    "alt_parcelnumb": parcel.alternate_parcel_numbers[0]
                    if parcel.alternate_parcel_numbers
                    else None,
                    "situs_address": parcel.situs_address,
                    "owner": parcel.owner_of_record,
                    "zoning": parcel.zoning,
                    "usedesc": parcel.land_use,
                    "area_acres": parcel.area_acres,
                    "legaldesc": parcel.legal_description,
                    "lat": parcel.latitude,
                    "lon": parcel.longitude,
                },
                "context": {
                    "city": parcel.situs_city,
                    "county": parts[2] if len(parts) >= 3 else "",
                    "path": _county_key(parcel.parcel_id),
                },
            },
        }

    def _adjacent_rows(self, parcel: Parcel, shared_only: bool) -> List[dict]:
        """Return neighbour rows for a parcel."""
        rows = []
        if parcel.geometry is None or not parcel.geometry.coordinates:
            return rows
        for other in sorted(self.config.parcels.values(), key=lambda p: p.parcel_id):
            if other.parcel_id == parcel.parcel_id:
                continue
            if other.geometry is None or not other.geometry.coordinates:
                continue
            length, wkt = _shared_boundary(parcel, other)
            if length > 0:
                rows.append(
                    {
                        "parcel_id": other.parcel_id,
                        "parcel_number": other.parcel_number,
                        "headline": other.headline,
                        "owner_of_record": other.owner_of_record,
                        "shared_boundary_length_m": round(length, 2),
                        "shared_boundary_wkt": wkt,
                    }
                )
            elif not shared_only and _touches(parcel, other):
                rows.append(
                    {
                        "parcel_id": other.parcel_id,
                        "parcel_number": other.parcel_number,
                        "headline": other.headline,
                        "owner_of_record": other.owner_of_record,
                        "shared_boundary_length_m": 0.0,
                        "shared_boundary_wkt": None,
                    }
                )
        rows.sort(key=lambda row: (-row["shared_boundary_length_m"], row["parcel_id"]))
        return rows

    def _is_adjacent(self, first: Parcel, second: Parcel) -> bool:
        """Whether two parcels share a boundary segment."""
        length, _ = _shared_boundary(first, second)
        return length > 0

    def _parcel_disputed(self, parcel_id: str) -> bool:
        """Whether any complaint names the parcel as subject or respondent."""
        for complaint in sorted(self.config.complaints.values(), key=lambda c: c.complaint_id):
            if complaint.subject_parcel_id == parcel_id:
                return True
            if complaint.respondent_parcel_id == parcel_id:
                return True
        return False

    def _policy_window(self, complaint: Optional[Complaint]):
        """Resolve the intake window governing a case, or the first configured one."""
        window = None
        if complaint is not None:
            ctype = self.config.complaint_types.get(complaint.service_code)
            if ctype is not None:
                window = self.config.intake_windows.get(ctype.intake_window_id)
        if window is None:
            windows = sorted(self.config.intake_windows.values(), key=lambda w: w.window_id)
            window = windows[0] if windows else None
        return window

    def _policy(self, window: Optional[IntakeWindow]) -> dict:
        """Resolve concrete scheduling policy values."""
        if window is None:
            return {
                "horizon": 28,
                "cutoff": 24,
                "min_out": 1,
                "max_out": 28,
                "capacity": 6,
                "dows": [1, 2, 3, 4, 5],
                "tz": timezone.utc,
                "daily_start": "08:00",
                "daily_end": "17:00",
            }
        return {
            "horizon": window.slot_horizon_days,
            "cutoff": window.schedule_cutoff_hours,
            "min_out": window.min_days_out,
            "max_out": window.max_days_out,
            "capacity": window.capacity_per_day,
            "dows": list(window.days_of_week),
            "tz": _parse_dt(window.opens_at).tzinfo or timezone.utc,
            "daily_start": window.daily_start_time,
            "daily_end": window.daily_end_time,
        }

    def _window_state(self, window: IntakeWindow, now: datetime) -> tuple:
        """Return (status, next_open_datetime) for an intake window at an instant."""
        tz = _parse_dt(window.opens_at).tzinfo or timezone.utc
        opens = _parse_dt(window.opens_at)
        closes = _parse_dt(window.closes_at)
        if now < opens or now > closes:
            return "window_closed", self._next_open(window, now)
        local = now.astimezone(tz)
        if local.isoweekday() not in list(window.days_of_week):
            return "hours_closed", self._next_open(window, now)
        start = time.fromisoformat(window.daily_start_time)
        end = time.fromisoformat(window.daily_end_time)
        if not (start <= local.time().replace(tzinfo=None) <= end):
            return "hours_closed", self._next_open(window, now)
        return "open", None

    def _next_open(self, window: IntakeWindow, now: datetime) -> Optional[str]:
        """Next instant the counter opens, or None within the configured horizon."""
        tz = _parse_dt(window.opens_at).tzinfo or timezone.utc
        opens = _parse_dt(window.opens_at)
        closes = _parse_dt(window.closes_at)
        start = time.fromisoformat(window.daily_start_time)
        local_date = now.astimezone(tz).date()
        for offset in range(0, 120):
            candidate_date = local_date + timedelta(days=offset)
            if candidate_date.isoweekday() not in list(window.days_of_week):
                continue
            candidate = datetime.combine(candidate_date, start, tzinfo=tz)
            if candidate < opens:
                candidate = opens
            if candidate > closes:
                return None
            if candidate > now:
                return _iso(candidate)
        return None

    def _held_bookings(self, exclude_inspection: Optional[str] = None) -> Dict[tuple, str]:
        """Map (inspector, date, start_time) to the inspection holding the slot."""
        held: Dict[tuple, str] = {}
        for inspection in sorted(self.config.inspections.values(), key=lambda i: i.inspection_id):
            if inspection.status not in HELD_INSPECTION_STATUSES:
                continue
            if exclude_inspection and inspection.inspection_id == exclude_inspection:
                continue
            if not inspection.schedule_date or not inspection.schedule_start_time:
                continue
            held[(inspection.inspector_id, inspection.schedule_date, inspection.schedule_start_time)] = (
                inspection.inspection_id
            )
        return held

    def _inspection_count(self, inspector_id: str, day: str) -> int:
        """Number of held visits by one inspector on one date."""
        count = 0
        for inspection in self.config.inspections.values():
            if inspection.status not in HELD_INSPECTION_STATUSES:
                continue
            if inspection.inspector_id == inspector_id and inspection.schedule_date == day:
                count += 1
        return count

    def _inspection_payload(self, inspection: Inspection) -> dict:
        """Shape one inspection as an Accela-style result object."""
        payload = {
            "id": inspection.inspection_id,
            "inspection_id": inspection.inspection_id,
            "complaint_id": inspection.complaint_id,
            "type": inspection.type,
            "category": inspection.category,
            "status": inspection.status,
            "inspectorId": inspection.inspector_id,
            "inspectorFullName": inspection.inspector_full_name,
            "districtId": inspection.district_id,
            "scheduleDate": inspection.schedule_date,
            "scheduleStartTime": inspection.schedule_start_time,
            "scheduleEndTime": inspection.schedule_end_time,
            "scheduleStartAMPM": inspection.schedule_start_ampm,
            "scheduleEndAMPM": inspection.schedule_end_ampm,
            "requestComment": inspection.request_comment,
            "requestDate": inspection.request_date,
            "completedDate": inspection.completed_date,
            "completedTime": inspection.completed_time,
            "resultType": inspection.result_type,
            "resultComment": inspection.result_comment,
            "majorViolation": inspection.major_violation,
            "requiredInspection": inspection.required_inspection,
            "latitude": inspection.latitude,
            "longitude": inspection.longitude,
            "surveyor_present": inspection.surveyor_present,
        }
        if inspection.generated_notice_id:
            payload["generatedNoticeId"] = inspection.generated_notice_id
        return payload

    def _latest_inspection_summary(self, complaint_id: str) -> Optional[dict]:
        """Summarise the most recent inspection for a complaint."""
        rows = [i for i in self.config.inspections.values() if i.complaint_id == complaint_id]
        if not rows:
            return None
        rows.sort(key=lambda i: (i.schedule_date or "", i.inspection_id), reverse=True)
        latest = rows[0]
        return {
            "inspection_id": latest.inspection_id,
            "type": latest.type,
            "status": latest.status,
            "category": latest.category,
            "schedule_date": latest.schedule_date,
            "schedule_start_time": latest.schedule_start_time,
            "schedule_end_time": latest.schedule_end_time,
            "schedule_start_ampm": latest.schedule_start_ampm,
            "inspector_id": latest.inspector_id,
            "inspector_full_name": latest.inspector_full_name,
        }

    def _linked_notice_summaries(self, complaint_id: str) -> List[dict]:
        """Summarise notices spawned by a complaint."""
        rows = [
            n
            for n in self.config.notices.values()
            if n.related_complaint_id == complaint_id
        ]
        rows.sort(key=lambda n: n.notice_id)
        return [
            {
                "notice_id": n.notice_id,
                "notice_number": n.notice_number,
                "notice_type": n.notice_type,
                "status": n.status,
                "issued_date": n.issued_date,
            }
            for n in rows
        ]

    def _complaint_payload(self, complaint: Complaint) -> dict:
        """Shape one complaint as the Open311 single-request response."""
        subject = self.config.parcels.get(complaint.subject_parcel_id)
        return {
            "service_request_id": complaint.complaint_id,
            "status": complaint.status,
            "status_notes": complaint.status_notes,
            "service_name": complaint.service_name,
            "service_code": complaint.service_code,
            "description": complaint.description,
            "agency_responsible": complaint.agency_responsible,
            "service_notice": complaint.service_notice,
            "requested_datetime": complaint.requested_datetime,
            "updated_datetime": complaint.updated_datetime,
            "expected_datetime": complaint.expected_datetime,
            "address": complaint.address_string,
            "address_id": complaint.address_id,
            "zipcode": subject.situs_postal_code if subject else None,
            "lat": complaint.lat if complaint.lat is not None else (subject.latitude if subject else None),
            "long": complaint.long if complaint.long is not None else (subject.longitude if subject else None),
            "media_url": complaint.media_url,
            "case_stage": complaint.case_stage,
            "subject_parcel_number": complaint.subject_parcel_number,
            "respondent_parcel_number": complaint.respondent_parcel_number,
            "attributes": complaint.attributes,
            "latest_inspection": self._latest_inspection_summary(complaint.complaint_id),
            "linked_notices": self._linked_notice_summaries(complaint.complaint_id),
        }

    def _complaint_short(self, complaint: Complaint) -> dict:
        """Shape one complaint as the Open311 list entry."""
        subject = self.config.parcels.get(complaint.subject_parcel_id)
        return {
            "service_request_id": complaint.complaint_id,
            "status": complaint.status,
            "status_notes": complaint.status_notes,
            "service_name": complaint.service_name,
            "service_code": complaint.service_code,
            "description": complaint.description,
            "agency_responsible": complaint.agency_responsible,
            "service_notice": complaint.service_notice,
            "requested_datetime": complaint.requested_datetime,
            "updated_datetime": complaint.updated_datetime,
            "expected_datetime": complaint.expected_datetime,
            "address": complaint.address_string,
            "address_id": complaint.address_id,
            "zipcode": subject.situs_postal_code if subject else None,
            "lat": complaint.lat if complaint.lat is not None else (subject.latitude if subject else None),
            "long": complaint.long if complaint.long is not None else (subject.longitude if subject else None),
            "media_url": complaint.media_url,
            "case_stage": complaint.case_stage,
        }

    def _entity_exists(self, entity_type: str, entity_id: str) -> bool:
        """Whether the referenced entity exists."""
        if entity_type == "parcel":
            return entity_id in self.config.parcels
        if entity_type == "complaint":
            return entity_id in self.config.complaints
        if entity_type == "inspection":
            return entity_id in self.config.inspections
        if entity_type == "permit":
            return entity_id in self.config.permits
        if entity_type == "notice":
            return entity_id in self.config.notices
        if entity_type == "recorded_document":
            return entity_id in self.config.recorded_documents
        return False

    def _entity_id_forms(self, entity_type: str, entity_id: str) -> Optional[List[str]]:
        """Return the accepted entity_id spellings, or None when the entity is absent."""
        if entity_type == "parcel":
            if entity_id in self.config.parcels:
                parcel = self.config.parcels[entity_id]
                return [parcel.parcel_id, parcel.parcel_number]
            for parcel in sorted(self.config.parcels.values(), key=lambda p: p.parcel_id):
                if parcel.parcel_number == entity_id:
                    return [parcel.parcel_id, parcel.parcel_number]
            return None
        if self._entity_exists(entity_type, entity_id):
            return [entity_id]
        return None

    def _subject_evidence(self, subject_parcel_id: str) -> List[Attachment]:
        """Pending/accepted attachments lodged against the subject parcel."""
        parcel = self.config.parcels.get(subject_parcel_id)
        forms = [parcel.parcel_id, parcel.parcel_number] if parcel is not None else [subject_parcel_id]
        rows = [
            a
            for a in self.config.attachments.values()
            if a.entity_type == "parcel"
            and a.entity_id in forms
            and a.status in ("pending", "accepted")
        ]
        rows.sort(key=lambda a: a.attachment_id)
        return rows

    def _missing_evidence(
        self, service_code: str, subject_parcel_id: str, requested: datetime, attributes: dict
    ) -> List[str]:
        """Document groups still required before the complaint may be filed."""
        missing = []
        complaint_type = self.config.complaint_types.get(service_code)
        groups = (
            list(complaint_type.required_document_groups)
            if complaint_type is not None
            else ["SURVEY", "PHOTOGRAPH"]
        )
        evidence = self._subject_evidence(subject_parcel_id)
        if "SURVEY" in groups:
            if not any(a.attachment_kind == "survey_exhibit" for a in evidence):
                missing.append("SURVEY")
        if "PHOTOGRAPH" in groups:
            fresh = False
            for attachment in evidence:
                if attachment.attachment_kind != "boundary_photograph" or not attachment.captured_at:
                    continue
                try:
                    captured = _parse_dt(attachment.captured_at)
                except ValueError:
                    continue
                if abs((requested - captured).total_seconds()) <= 365 * 86400:
                    fresh = True
                    break
            if not fresh:
                missing.append("PHOTOGRAPH")
        if str(attributes.get("PRIOR_CORRESPONDENCE", "")).upper() == "Y":
            matched = False
            for attachment in evidence:
                if attachment.document_group != "CORRESPONDENCE" or not attachment.correspondence_date:
                    continue
                try:
                    sent = _parse_dt(attachment.correspondence_date)
                except ValueError:
                    continue
                if sent <= requested:
                    matched = True
                    break
            if not matched:
                missing.append("CORRESPONDENCE")
        return missing

    def _clean_attributes(
        self, service_code: str, attributes: dict, reference_time: Optional[datetime] = None
    ) -> tuple:
        """Validate attribute codes/datatypes; return (error_or_None, cleaned dict)."""
        supplied = attributes or {}
        malformed = sorted(str(code) for code, raw in supplied.items() if isinstance(raw, dict))
        if malformed:
            return (
                self._err(
                    400,
                    "MALFORMED_ATTRIBUTE: %s must be a scalar or an array of option keys, not a nested object."
                    % ", ".join(malformed),
                ),
                {},
            )
        defs = sorted(
            [d for d in self.config.complaint_attribute_defs.values() if d.service_code == service_code],
            key=lambda d: d.code,
        )
        known = [d.code for d in defs]
        unknown = sorted(
            str(code) for code in supplied.keys() if str(code) not in known
        )
        if unknown:
            return (
                self._err(
                    400,
                    "UNKNOWN_ATTRIBUTE: %s is not defined for service_code %s."
                    % (", ".join(unknown), service_code),
                ),
                {},
            )
        missing = []
        invalid = []
        cleaned: Dict[str, Union[str, int, float, List[str]]] = {}
        for definition in defs:
            raw = supplied.get(definition.code)
            if raw is None or raw == "" or raw == []:
                if definition.required:
                    missing.append(definition.code)
                continue
            valid = True
            if definition.datatype == "singlevaluelist":
                valid = str(raw) in [v.key for v in definition.values]
            elif definition.datatype == "multivaluelist":
                if isinstance(raw, list) and raw:
                    valid = all(str(item) in [v.key for v in definition.values] for item in raw)
                else:
                    valid = False
            elif definition.datatype == "number":
                if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                    valid = False
                else:
                    numeric = float(raw)
                    valid = math.isfinite(numeric) and numeric >= 0.0
            elif definition.datatype == "datetime":
                valid = isinstance(raw, str)
                moment = None
                if valid:
                    try:
                        moment = _parse_dt(raw)
                    except (ValueError, TypeError):
                        valid = False
                if valid and reference_time is not None and moment > reference_time:
                    valid = False
            else:
                valid = isinstance(raw, str)
            if not valid:
                invalid.append(definition.code)
                continue
            if isinstance(raw, list):
                cleaned[definition.code] = [str(item) for item in raw]
            elif isinstance(raw, bool):
                cleaned[definition.code] = str(raw)
            elif isinstance(raw, (int, float, str)):
                cleaned[definition.code] = raw
            else:
                cleaned[definition.code] = str(raw)
        if missing:
            return (
                self._err(400, "MISSING_REQUIRED_ATTRIBUTE: %s" % ", ".join(sorted(missing))),
                cleaned,
            )
        if invalid:
            return (
                self._err(400, "INVALID_ATTRIBUTE_VALUE: %s" % ", ".join(sorted(invalid))),
                cleaned,
            )
        return None, cleaned

    def _media_url_resolves(self, media_url: Optional[str], parcel_id: str) -> bool:
        """Whether a media URL resolves to a lodged attachment on the parcel."""
        if not media_url:
            return True
        parcel = self.config.parcels.get(parcel_id)
        forms = [parcel.parcel_id, parcel.parcel_number] if parcel is not None else [parcel_id]
        for attachment in self.config.attachments.values():
            if attachment.entity_type != "parcel" or attachment.entity_id not in forms:
                continue
            if attachment.status == "rejected":
                continue
            if attachment.file_name and attachment.file_name in media_url:
                return True
            if attachment.attachment_id and attachment.attachment_id in media_url:
                return True
        return False

    def _window_checks(self, service_code: str) -> tuple:
        """Return (error_or_None, window) applying the intake window and counter hours."""
        complaint_type = self.config.complaint_types.get(service_code)
        window = None
        if complaint_type is not None:
            window = self.config.intake_windows.get(complaint_type.intake_window_id)
        if window is None:
            return None, None
        status, next_open = self._window_state(window, self._now())
        if status == "window_closed":
            return (
                self._err(
                    400,
                    "INTAKE_WINDOW_CLOSED: %s intake is closed for window %s. It reopens %s."
                    % (service_code, window.window_id, next_open or "on the next published window"),
                ),
                window,
            )
        if status == "hours_closed":
            return (
                self._err(
                    400,
                    "INTAKE_HOURS_CLOSED: %s intake counter is closed; hours are %s-%s on days %s. It reopens %s."
                    % (
                        service_code,
                        window.daily_start_time,
                        window.daily_end_time,
                        ",".join(str(d) for d in sorted(window.days_of_week)),
                        next_open or "on the next counter day",
                    ),
                ),
                window,
            )
        return None, window

    def _inspectable_type(self, complaint: Optional[Complaint], requested_type: Optional[str]) -> str:
        """Resolve the inspection type for a request."""
        if requested_type:
            return str(requested_type)
        if complaint is not None:
            mapped = SERVICE_INSPECTION_TYPE.get(complaint.service_code)
            if mapped:
                return mapped
        return "BOUNDARY_ENCROACHMENT_SITE_VISIT"

    # -- Discovery & parcel-file review -------------------------------------

    @tool
    def search_parcels(
        self,
        apn: Optional[str] = None,
        address: Optional[str] = None,
        owner_name: Optional[str] = None,
        lat: Optional[float] = None,
        long: Optional[float] = None,
        radius_m: int = 0,
        path_prefix: Optional[str] = None,
        limit: int = 20,
    ) -> Union[dict, list]:
        """Locate parcel files by APN, address, owner name, point, or path prefix.

        Args:
            apn: Assessor Parcel Number; searched in primary and alternate APN fields.
            address: Situs address search string.
            owner_name: Owner-of-record name search string.
            lat: WGS84 latitude for a point search; used with long.
            long: WGS84 longitude for a point search; used with lat.
            radius_m: Point-search radius in metres; 0 means a point-in-parcel lookup.
            path_prefix: Jurisdiction path prefix such as /us/tx/meridian.
            limit: Maximum features to return, 1 to 1000.

        Returns:
            A GeoJSON FeatureCollection of parcel features, or a 400 error envelope
            when the criteria are blank, incomplete, or malformed.
        """
        error, apn = self._check("apn", apn)
        if error is not None:
            return error
        error, address = self._check("address", address)
        if error is not None:
            return error
        error, owner_name = self._check("owner_name", owner_name)
        if error is not None:
            return error
        error, path_prefix = self._check("path_prefix", path_prefix)
        if error is not None:
            return error
        error, lat = self._check("lat", lat, "float", min_value=-90.0, max_value=90.0)
        if error is not None:
            return error
        error, long = self._check("long", long, "float", min_value=-180.0, max_value=180.0)
        if error is not None:
            return error
        error, radius_m = self._check("radius_m", radius_m, "int", min_value=0)
        if error is not None:
            return error
        if radius_m is None:
            radius_m = 0
        error, limit = self._check("limit", limit, "int")
        if error is not None:
            return error
        row_limit = self._clamp_limit(limit, 20)
        if (lat is None) != (long is None):
            return self._err(400, "INVALID_PARAMETER: lat and long must be provided together.")
        if radius_m and (lat is None or long is None):
            return self._err(400, "INVALID_PARAMETER: radius_m requires both lat and long.")
        criteria = {
            "apn": apn,
            "address": address,
            "owner_name": owner_name,
            "path_prefix": path_prefix,
        }
        for criterion in ("apn", "address", "owner_name", "path_prefix"):
            raw = criteria[criterion]
            if raw is None:
                continue
            if not str(raw).strip():
                return self._err(
                    400,
                    "INVALID_SEARCH_CRITERION: %s is blank; omit it or supply a non-blank value."
                    % criterion,
                )
            criteria[criterion] = str(raw).strip()
        apn = criteria["apn"]
        address = criteria["address"]
        owner_name = criteria["owner_name"]
        path_prefix = criteria["path_prefix"]
        if path_prefix is not None and not path_prefix.startswith("/"):
            return self._err(
                400,
                "INVALID_SEARCH_CRITERION: path_prefix must be an absolute jurisdiction path "
                "such as /us/tx/meridian.",
            )
        if not any(criteria.values()) and not (lat is not None and long is not None):
            return self._err(
                400,
                "MISSING_SEARCH_CRITERION: provide apn, address, owner_name, or lat with long.",
            )

        matches = []
        for parcel in sorted(self.config.parcels.values(), key=lambda p: p.parcel_id):
            if path_prefix and not parcel.parcel_id.startswith(str(path_prefix)):
                continue
            score = 0.0
            if apn:
                query = _norm(apn)
                if query and query == _norm(parcel.parcel_number):
                    score = max(score, 100.0)
                elif any(query == _norm(alt) for alt in parcel.alternate_parcel_numbers):
                    score = max(score, 95.0)
                elif query and query in _norm(parcel.parcel_number):
                    score = max(score, 80.0)
            if address:
                query = str(address).strip().lower()
                if query and query in parcel.situs_address.lower():
                    score = max(score, 92.0)
                elif query and query in parcel.headline.lower():
                    score = max(score, 88.0)
            if owner_name:
                query = str(owner_name).strip().lower()
                if query and query in parcel.owner_of_record.lower():
                    score = max(score, 90.0)
            if lat is not None and long is not None:
                if radius_m and radius_m > 0:
                    if _haversine_m(float(lat), float(long), parcel.latitude, parcel.longitude) <= radius_m:
                        score = max(score, 90.0)
                elif _point_in_parcel(float(lat), float(long), parcel):
                    score = max(score, 93.0)
            if score > 0.0:
                matches.append((score, parcel))

        if address and path_prefix is None:
            counties = set(_county_key(parcel.parcel_id) for _, parcel in matches)
            if len(counties) > 1:
                return self._err(
                    400,
                    "AMBIGUOUS_ADDRESS: the address matches parcels in multiple counties; "
                    "include path_prefix to select one jurisdiction.",
                )

        matches.sort(key=lambda pair: (-pair[0], pair[1].parcel_id))
        features = [self._parcel_feature(parcel, score) for score, parcel in matches[:row_limit]]
        return {"parcels": {"type": "FeatureCollection", "features": features}}

    @tool
    def get_parcel(self, parcel_id: Optional[str] = None, ll_uuid: Optional[str] = None) -> Union[dict, list]:
        """Read one parcel file header with geometry, ownership, and adjacency count.

        Args:
            parcel_id: Portal parcel key, usually from search_parcels.
            ll_uuid: Alternative Regrid globally unique parcel id.

        Returns:
            The parcel entity, its adjacent parcel count, or an error envelope.
        """
        error, parcel_id = self._check("parcel_id", parcel_id)
        if error is not None:
            return error
        error, ll_uuid = self._check("ll_uuid", ll_uuid)
        if error is not None:
            return error
        if not parcel_id and not ll_uuid:
            return self._err(400, "INVALID_GEOMETRY_ID: provide parcel_id or ll_uuid.")
        parcel = None
        if parcel_id:
            if not str(parcel_id).startswith("/"):
                return self._err(
                    400,
                    "INVALID_GEOMETRY_ID: parcel_id %s is not a valid Regrid path." % parcel_id,
                )
            parcel = self.config.parcels.get(str(parcel_id))
        else:
            parcel = self._find_by_uuid(str(ll_uuid))
        if parcel is None:
            return self._err(
                404,
                "PARCEL_NOT_FOUND: parcel %s does not exist."
                % (parcel_id if parcel_id else ll_uuid),
            )
        return {
            "parcel": parcel.model_dump(),
            "adjacent_parcel_count": len(self._adjacent_rows(parcel, True)),
        }

    @tool
    def list_parcel_owners(
        self,
        parcel_id: Optional[str] = None,
        role_filter: Optional[List[str]] = None,
        include_inactive: bool = False,
    ) -> Union[dict, list]:
        """List the parties attached to a parcel, including deeded owners.

        Args:
            parcel_id: Parcel whose parties are requested.
            role_filter: Optional party roles to include.
            include_inactive: Include historical inactive party rows.

        Returns:
            A list of party rows, or an error envelope.
        """
        error, parcel_id = self._require("parcel_id", parcel_id)
        if error is not None:
            return error
        error, role_filter = self._check("role_filter", role_filter, "list_str")
        if error is not None:
            return error
        error, include_inactive = self._check("include_inactive", include_inactive, "bool")
        if error is not None:
            return error
        if include_inactive is None:
            include_inactive = False
        parcel = self.config.parcels.get(str(parcel_id)) if parcel_id else None
        if parcel is None:
            return self._err(
                404, "PARCEL_NOT_FOUND: parcel_id %s does not exist." % parcel_id
            )
        wanted = [str(item) for item in role_filter] if role_filter else None
        rows = []
        for party in sorted(self.config.parties.values(), key=lambda p: p.party_id):
            if party.parcel_id != parcel.parcel_id:
                continue
            if wanted and party.party_role not in wanted:
                continue
            if not include_inactive and not party.active:
                continue
            rows.append(party.model_dump())
        return rows

    @tool
    def list_adjacent_parcels(
        self,
        parcel_id: Optional[str] = None,
        shared_boundary_only: bool = True,
        limit: int = 10,
    ) -> Union[dict, list]:
        """Find the respondent parcel by polygon adjacency to a subject parcel.

        Args:
            parcel_id: Subject parcel whose neighbours are requested.
            shared_boundary_only: Return only parcels sharing a boundary segment.
            limit: Maximum neighbour rows to return.

        Returns:
            A list of neighbour rows with shared boundary geometry, or an error envelope.
        """
        error, parcel_id = self._require("parcel_id", parcel_id)
        if error is not None:
            return error
        error, shared_boundary_only = self._check(
            "shared_boundary_only", shared_boundary_only, "bool"
        )
        if error is not None:
            return error
        if shared_boundary_only is None:
            shared_boundary_only = True
        error, limit = self._check("limit", limit, "int")
        if error is not None:
            return error
        row_limit = self._clamp_limit(limit, 10, ceiling=100)
        parcel = self.config.parcels.get(str(parcel_id)) if parcel_id else None
        if parcel is None:
            return self._err(
                404, "PARCEL_NOT_FOUND: parcel_id %s does not exist." % parcel_id
            )
        if parcel.geometry is None or not parcel.geometry.coordinates:
            return self._err(
                409,
                "GEOMETRY_UNAVAILABLE: parcel geometry is not available for adjacency computation.",
            )
        return self._adjacent_rows(parcel, bool(shared_boundary_only))[:row_limit]

    @tool
    def list_recorded_documents(
        self,
        parcel_id: Optional[str] = None,
        document_type: Optional[List[str]] = None,
        recorded_from: Optional[str] = None,
        recorded_to: Optional[str] = None,
        limit: int = 50,
    ) -> Union[dict, list]:
        """List the recorder index for a parcel, newest first.

        Args:
            parcel_id: Parcel whose recorder index is requested.
            document_type: Optional recorder document types to include.
            recorded_from: Optional earliest recording date.
            recorded_to: Optional latest recording date.
            limit: Maximum index rows to return.

        Returns:
            A list of recorder index entries, or an error envelope.
        """
        error, parcel_id = self._require("parcel_id", parcel_id)
        if error is not None:
            return error
        error, document_type = self._check("document_type", document_type, "list_str")
        if error is not None:
            return error
        error, recorded_from = self._check("recorded_from", recorded_from)
        if error is not None:
            return error
        error, recorded_to = self._check("recorded_to", recorded_to)
        if error is not None:
            return error
        error, limit = self._check("limit", limit, "int")
        if error is not None:
            return error
        row_limit = self._clamp_limit(limit, 50)
        parcel = self.config.parcels.get(str(parcel_id)) if parcel_id else None
        if parcel is None:
            return self._err(
                404, "PARCEL_NOT_FOUND: parcel_id %s does not exist." % parcel_id
            )
        start = end = None
        try:
            if recorded_from:
                start = _parse_date(recorded_from)
            if recorded_to:
                end = _parse_date(recorded_to)
        except ValueError:
            return self._err(
                400, "INVALID_DATE_RANGE: recorded_from and recorded_to must be ISO 8601 dates."
            )
        if start and end and start > end:
            return self._err(
                400, "INVALID_DATE_RANGE: recorded_from must be earlier than or equal to recorded_to."
            )
        wanted = [str(item) for item in document_type] if document_type else None
        rows = []
        for document in sorted(
            self.config.recorded_documents.values(),
            key=lambda d: d.instrument_number,
            reverse=True,
        ):
            if document.parcel_id != parcel.parcel_id:
                continue
            if wanted and document.document_type not in wanted:
                continue
            try:
                day = _parse_date(document.recording_date)
            except ValueError:
                continue
            if start and day < start:
                continue
            if end and day > end:
                continue
            rows.append(document.model_dump())
        rows.sort(
            key=lambda row: (row["recording_date"], row["instrument_number"]), reverse=True
        )
        return rows[:row_limit]

    @tool
    def get_recorded_document(self, instrument_number: Optional[str] = None) -> Union[dict, list]:
        """Read one immutable recorder instrument and its linked attachments.

        Args:
            instrument_number: Recorder instrument number.

        Returns:
            The full recorded document with linked attachments, or an error envelope.
        """
        error, instrument_number = self._require("instrument_number", instrument_number)
        if error is not None:
            return error
        document = (
            self.config.recorded_documents.get(str(instrument_number))
            if instrument_number
            else None
        )
        if document is None:
            return self._err(
                404,
                "INSTRUMENT_NOT_FOUND: instrument_number %s does not exist." % instrument_number,
            )
        payload = document.model_dump()
        linked = []
        for attachment in sorted(self.config.attachments.values(), key=lambda a: a.attachment_id):
            if (
                attachment.entity_type == "recorded_document"
                and attachment.entity_id == document.instrument_number
            ):
                linked.append(
                    {
                        "attachment_id": attachment.attachment_id,
                        "document_group": attachment.document_group,
                        "document_category": attachment.document_category,
                        "file_name": attachment.file_name,
                        "public_visible": attachment.public_visible,
                    }
                )
        payload["linked_attachments"] = linked
        return payload

    @tool
    def list_parcel_attachments(
        self,
        entity_type: Optional[str] = None,
        entity_id: Optional[str] = None,
        document_group: Optional[List[str]] = None,
        attachment_kind: Optional[List[str]] = None,
        accepted_only: bool = False,
        limit: int = 50,
    ) -> Union[dict, list]:
        """List attachment metadata lodged against a parcel, case, or record.

        Args:
            entity_type: parcel, complaint, inspection, permit, notice, or recorded_document.
            entity_id: Identifier of the attached entity.
            document_group: Optional document groups to include.
            attachment_kind: Optional attachment kinds to include.
            accepted_only: Return only accepted attachments.
            limit: Maximum attachment metadata rows to return.

        Returns:
            A list of attachment metadata rows, or an error envelope.
        """
        error, entity_type = self._check("entity_type", entity_type)
        if error is not None:
            return error
        error, entity_id = self._require("entity_id", entity_id)
        if error is not None:
            return error
        error, document_group = self._check("document_group", document_group, "list_str")
        if error is not None:
            return error
        error, attachment_kind = self._check("attachment_kind", attachment_kind, "list_str")
        if error is not None:
            return error
        error, accepted_only = self._check("accepted_only", accepted_only, "bool")
        if error is not None:
            return error
        if accepted_only is None:
            accepted_only = False
        error, limit = self._check("limit", limit, "int")
        if error is not None:
            return error
        row_limit = self._clamp_limit(limit, 50)
        if not entity_type or str(entity_type) not in ENTITY_TYPES:
            return self._err(
                400, "INVALID_ENTITY_TYPE: entity_type must be one of %s." % ", ".join(ENTITY_TYPES)
            )
        entity_type = str(entity_type)
        entity_id = str(entity_id) if entity_id is not None else ""
        forms = self._entity_id_forms(entity_type, entity_id)
        if forms is None:
            return self._err(
                404, "ENTITY_NOT_FOUND: %s %s does not exist." % (entity_type, entity_id)
            )
        wanted_groups = [str(item) for item in document_group] if document_group else None
        wanted_kinds = [str(item) for item in attachment_kind] if attachment_kind else None
        rows = []
        titled = 0
        for attachment in sorted(self.config.attachments.values(), key=lambda a: a.attachment_id):
            if attachment.entity_type != entity_type or attachment.entity_id not in forms:
                continue
            if not attachment.title_viewable:
                continue
            titled += 1
            if wanted_groups and attachment.document_group not in wanted_groups:
                continue
            if wanted_kinds and attachment.attachment_kind not in wanted_kinds:
                continue
            if accepted_only and attachment.status != "accepted":
                continue
            rows.append(
                {
                    "attachment_id": attachment.attachment_id,
                    "entity_type": attachment.entity_type,
                    "entity_id": attachment.entity_id,
                    "document_group": attachment.document_group,
                    "document_category": attachment.document_category,
                    "attachment_kind": attachment.attachment_kind,
                    "file_name": attachment.file_name,
                    "content_type": attachment.content_type,
                    "size_bytes": attachment.size_bytes,
                    "sha256": attachment.sha256,
                    "captured_at": attachment.captured_at,
                    "uploaded_date": attachment.uploaded_date,
                    "status": attachment.status,
                    "public_visible": attachment.public_visible,
                    "has_thumbnail": str(attachment.content_type).startswith("image/"),
                }
            )
        if titled == 0 and self._entity_attachment_count(entity_type, forms) > 0:
            return self._err(
                403, "TITLE_NOT_VIEWABLE: caller lacks title-view privilege for this entity."
            )
        rows.sort(key=lambda row: (row["uploaded_date"], row["attachment_id"]), reverse=True)
        return rows[:row_limit]

    def _entity_attachment_count(self, entity_type: str, entity_ids: List[str]) -> int:
        """Number of attachments lodged against an entity regardless of privilege."""
        return len(
            [
                a
                for a in self.config.attachments.values()
                if a.entity_type == entity_type and a.entity_id in entity_ids
            ]
        )

    @tool
    def get_attachment(self, attachment_id: Optional[str] = None, thumbnail: bool = False) -> Union[dict, list]:
        """Open one attachment for full metadata and a download or thumbnail URL.

        Args:
            attachment_id: Attachment identifier.
            thumbnail: Request a thumbnail URL instead of the full download URL.

        Returns:
            The document metadata with URLs, or an error envelope.
        """
        error, attachment_id = self._require("attachment_id", attachment_id)
        if error is not None:
            return error
        error, thumbnail = self._check("thumbnail", thumbnail, "bool")
        if error is not None:
            return error
        if thumbnail is None:
            thumbnail = False
        attachment = (
            self.config.attachments.get(str(attachment_id)) if attachment_id else None
        )
        if attachment is None:
            return self._err(
                404, "ATTACHMENT_NOT_FOUND: attachment_id %s does not exist." % attachment_id
            )
        if not thumbnail and not attachment.downloadable:
            return self._err(
                403, "DOWNLOAD_NOT_ALLOWED: attachment is not downloadable by this caller."
            )
        if thumbnail and not attachment.title_viewable:
            return self._err(
                403, "DOWNLOAD_NOT_ALLOWED: attachment thumbnail is not viewable by this caller."
            )
        base = "https://records.meridiancounty.gov/v4/documents/%s" % attachment.attachment_id
        category_value = _norm(attachment.document_group) or attachment.document_group
        result = {
            "id": attachment.attachment_id,
            "category": {"text": attachment.document_category, "value": category_value},
            "group": {"text": attachment.document_group, "value": attachment.document_group},
            "entityId": attachment.entity_id,
            "entityType": attachment.entity_type,
            "fileName": attachment.file_name,
            "size": attachment.size_bytes,
            "source": "MeridianCountyEDMS",
            "status": {"text": attachment.status, "value": attachment.status[:1].upper()},
            "statusDate": attachment.status_date,
            "type": attachment.content_type,
            "uploadedBy": attachment.uploaded_by,
            "uploadedDate": attachment.uploaded_date,
            "virtualFolders": attachment.virtual_folder,
            "deletable": attachment.deletable,
            "downloadable": attachment.downloadable,
            "titleViewable": attachment.title_viewable,
            "description": attachment.description,
            "attachment_kind": attachment.attachment_kind,
            "document_group": attachment.document_group,
            "captured_at": attachment.captured_at,
            "capture_latitude": attachment.capture_latitude,
            "capture_longitude": attachment.capture_longitude,
            "capture_bearing_deg": attachment.capture_bearing_deg,
            "public_visible": attachment.public_visible,
            "sha256": attachment.sha256,
        }
        if thumbnail:
            result["thumbnail_url"] = "%s/thumbnail?pixelWidth=256&pixelHeight=256" % base
            result["download_url"] = None
        else:
            result["download_url"] = "%s/download" % base
            result["thumbnail_url"] = None
        return {"result": result, "status": 0}

    @tool
    def list_parcel_permits(
        self,
        parcel_id: Optional[str] = None,
        status: Optional[List[str]] = None,
        record_type: Optional[List[str]] = None,
        issued_from: Optional[str] = None,
        issued_to: Optional[str] = None,
    ) -> Union[dict, list]:
        """List permits on a parcel, redacting non-public rows for outside callers.

        Args:
            parcel_id: Parcel whose permits are requested.
            status: Optional permit statuses to include.
            record_type: Optional permit record types to include.
            issued_from: Optional earliest issued date.
            issued_to: Optional latest issued date.

        Returns:
            A list of permit rows, or an error envelope.
        """
        error, parcel_id = self._require("parcel_id", parcel_id)
        if error is not None:
            return error
        error, status = self._check("status", status, "list_str")
        if error is not None:
            return error
        error, record_type = self._check("record_type", record_type, "list_str")
        if error is not None:
            return error
        error, issued_from = self._check("issued_from", issued_from)
        if error is not None:
            return error
        error, issued_to = self._check("issued_to", issued_to)
        if error is not None:
            return error
        parcel = self.config.parcels.get(str(parcel_id)) if parcel_id else None
        if parcel is None:
            return self._err(
                404, "PARCEL_NOT_FOUND: parcel_id %s does not exist." % parcel_id
            )
        privileged = self._parcel_disputed(parcel.parcel_id)
        if not parcel.public_visible and not privileged:
            return self._err(
                403, "PARCEL_ACCESS_DENIED: parcel is marked non-public for this caller."
            )
        try:
            start = _parse_date(issued_from) if issued_from else None
            end = _parse_date(issued_to) if issued_to else None
        except ValueError:
            return self._err(400, "INVALID_DATE_FORMAT: issued_from and issued_to must be dates.")
        if start and end and start > end:
            return self._err(400, "INVALID_DATE_RANGE: issued_from must not be after issued_to.")
        wanted_status = [str(item) for item in status] if status else None
        wanted_types = [str(item) for item in record_type] if record_type else None
        rows = []
        for permit in sorted(self.config.permits.values(), key=lambda p: p.permit_id):
            if permit.parcel_id != parcel.parcel_id:
                continue
            if wanted_status and permit.status not in wanted_status:
                continue
            if wanted_types and permit.record_type not in wanted_types:
                continue
            if permit.issued_date:
                try:
                    day = _parse_date(permit.issued_date)
                except ValueError:
                    day = None
                if day is not None and start and day < start:
                    continue
                if day is not None and end and day > end:
                    continue
            if not privileged and not permit.public_visible:
                continue
            row = permit.model_dump()
            row["redacted"] = False
            rows.append(row)
        rows.sort(key=lambda row: (row.get("applied_date") or "", row["permit_id"]))
        return rows

    @tool
    def list_parcel_notices(
        self,
        parcel_id: Optional[str] = None,
        notice_type: Optional[List[str]] = None,
        status: Optional[List[str]] = None,
        issued_from: Optional[str] = None,
        issued_to: Optional[str] = None,
    ) -> Union[dict, list]:
        """List notice records on a parcel, redacting non-public rows for outside callers.

        Args:
            parcel_id: Parcel whose notices are requested.
            notice_type: Optional notice types to include.
            status: Optional notice statuses to include.
            issued_from: Optional earliest issued date.
            issued_to: Optional latest issued date.

        Returns:
            A list of notice rows, or an error envelope.
        """
        error, parcel_id = self._require("parcel_id", parcel_id)
        if error is not None:
            return error
        error, notice_type = self._check("notice_type", notice_type, "list_str")
        if error is not None:
            return error
        error, status = self._check("status", status, "list_str")
        if error is not None:
            return error
        error, issued_from = self._check("issued_from", issued_from)
        if error is not None:
            return error
        error, issued_to = self._check("issued_to", issued_to)
        if error is not None:
            return error
        parcel = self.config.parcels.get(str(parcel_id)) if parcel_id else None
        if parcel is None:
            return self._err(
                404, "PARCEL_NOT_FOUND: parcel_id %s does not exist." % parcel_id
            )
        privileged = self._parcel_disputed(parcel.parcel_id)
        if not parcel.public_visible and not privileged:
            return self._err(
                403, "PARCEL_ACCESS_DENIED: parcel is marked non-public for this caller."
            )
        try:
            start = _parse_date(issued_from) if issued_from else None
            end = _parse_date(issued_to) if issued_to else None
        except ValueError:
            return self._err(400, "INVALID_DATE_FORMAT: issued_from and issued_to must be dates.")
        if start and end and start > end:
            return self._err(400, "INVALID_DATE_RANGE: issued_from must not be after issued_to.")
        wanted_types = [str(item) for item in notice_type] if notice_type else None
        wanted_status = [str(item) for item in status] if status else None
        rows = []
        for notice in sorted(self.config.notices.values(), key=lambda n: n.notice_id):
            if notice.parcel_id != parcel.parcel_id:
                continue
            if wanted_types and notice.notice_type not in wanted_types:
                continue
            if wanted_status and notice.status not in wanted_status:
                continue
            if notice.issued_date:
                try:
                    day = _parse_date(notice.issued_date)
                except ValueError:
                    day = None
                if day is not None and start and day < start:
                    continue
                if day is not None and end and day > end:
                    continue
            if not privileged and not notice.public_visible:
                continue
            row = notice.model_dump()
            row["redacted"] = False
            rows.append(row)
        rows.sort(key=lambda row: (row.get("issued_date") or "", row["notice_id"]))
        return rows

    @tool
    def get_notice_record(self, notice_id: Optional[str] = None) -> Union[dict, list]:
        """Read one notice's terms, cited code, deadline, and linked case or permit.

        Args:
            notice_id: Notice identifier.

        Returns:
            The notice with linked complaint and permit summaries, or an error envelope.
        """
        error, notice_id = self._require("notice_id", notice_id)
        if error is not None:
            return error
        notice = self.config.notices.get(str(notice_id)) if notice_id else None
        if notice is None:
            return self._err(
                404, "NOTICE_NOT_FOUND: notice_id %s does not exist." % notice_id
            )
        privileged = self._parcel_disputed(notice.parcel_id)
        if not notice.public_visible and not privileged:
            return self._err(
                403, "NOTICE_NOT_PUBLIC: notice is not public and caller lacks access."
            )
        payload = notice.model_dump()
        complaint = (
            self.config.complaints.get(notice.related_complaint_id)
            if notice.related_complaint_id
            else None
        )
        if complaint is not None:
            payload["linked_complaint"] = {
                "service_request_id": complaint.complaint_id,
                "service_code": complaint.service_code,
                "status": complaint.status,
                "case_stage": complaint.case_stage,
            }
        else:
            payload["linked_complaint"] = None
        permit = self.config.permits.get(notice.related_permit_id) if notice.related_permit_id else None
        if permit is not None:
            payload["linked_permit"] = {
                "permit_id": permit.permit_id,
                "permit_number": permit.permit_number,
                "record_type": permit.record_type,
                "status": permit.status,
            }
        else:
            payload["linked_permit"] = None
        return payload

    # -- Complaint catalogue & intake rules ---------------------------------

    @tool
    def list_complaint_types(self, group: Optional[str] = None, active_only: bool = True) -> Union[dict, list]:
        """List the Open311 service catalogue of filable complaint types.

        Args:
            group: Optional service group filter such as property_disputes.
            active_only: Return only active services.

        Returns:
            A list of service list entries, or an error envelope.
        """
        error, group = self._check("group", group)
        if error is not None:
            return error
        error, active_only = self._check("active_only", active_only, "bool")
        if error is not None:
            return error
        if active_only is None:
            active_only = True
        rows = []
        for service in sorted(self.config.complaint_types.values(), key=lambda s: s.service_code):
            if group and service.group != str(group):
                continue
            if active_only and not service.active:
                continue
            rows.append(
                {
                    "service_code": service.service_code,
                    "service_name": service.service_name,
                    "description": service.description,
                    "metadata": service.metadata,
                    "type": service.type,
                    "keywords": service.keywords,
                    "group": service.group,
                }
            )
        return rows

    @tool
    def get_complaint_type(self, service_code: Optional[str] = None) -> Union[dict, list]:
        """Return the Open311 service definition for a complaint type.

        Args:
            service_code: Service code from list_complaint_types.

        Returns:
            The service definition with ordered attribute definitions, or an error envelope.
        """
        error, service_code = self._check("service_code", service_code)
        if error is not None:
            return error
        if not service_code:
            return self._err(400, "SERVICE_CODE_NOT_PROVIDED: service_code is required.")
        service = self.config.complaint_types.get(str(service_code))
        if service is None or not service.active:
            return self._err(
                404, "SERVICE_CODE_NOT_FOUND: service_code %s is not active." % service_code
            )
        defs = sorted(
            [
                d
                for d in self.config.complaint_attribute_defs.values()
                if d.service_code == service.service_code
            ],
            key=lambda d: (d.order, d.code),
        )
        attributes = []
        for definition in defs:
            attributes.append(
                {
                    "variable": definition.variable,
                    "code": definition.code,
                    "datatype": definition.datatype,
                    "required": definition.required,
                    "datatype_description": definition.datatype_description,
                    "order": definition.order,
                    "description": definition.description,
                    "values": [
                        {"key": value.key, "name": value.name} for value in definition.values
                    ],
                }
            )
        return {"service_code": service.service_code, "attributes": attributes}

    @tool
    def get_intake_calendar(self, service_code: Optional[str] = None, weeks_ahead: int = 4) -> Union[dict, list]:
        """Confirm the intake window, counter hours, and site-visit capacity horizon.

        Args:
            service_code: Service code whose intake window and slot horizon are requested.
            weeks_ahead: Number of weeks of capacity to show, 1 to 4.

        Returns:
            The window, open flag, next open datetime, horizon, and per-day capacity.
        """
        error, service_code = self._require("service_code", service_code)
        if error is not None:
            return error
        error, weeks_ahead = self._check("weeks_ahead", weeks_ahead, "int")
        if error is not None:
            return error
        if weeks_ahead is None:
            weeks_ahead = 4
        service = self.config.complaint_types.get(str(service_code)) if service_code else None
        if service is None:
            return self._err(
                404, "SERVICE_CODE_NOT_FOUND: service_code %s is not configured." % service_code
            )
        weeks = int(weeks_ahead)
        if weeks < 1 or weeks > 4:
            return self._err(400, "WEEKS_OUT_OF_RANGE: weeks_ahead must be between 1 and 4.")
        window = self.config.intake_windows.get(service.intake_window_id)
        if window is None:
            return self._err(
                404, "SERVICE_CODE_NOT_FOUND: no intake window for service_code %s." % service_code
            )
        now = self._now()
        status, next_open = self._window_state(window, now)
        policy = self._policy(window)
        horizon = min(weeks * 7, policy["horizon"])
        tz = policy["tz"]
        today = now.astimezone(tz).date()
        active_inspectors = len([i for i in self.config.inspectors.values() if i.active])
        days = []
        for offset in range(0, horizon + 1):
            day = today + timedelta(days=offset)
            booked = self._inspection_count_on(str(day))
            counter_open = day.isoweekday() in list(window.days_of_week)
            if counter_open:
                total = active_inspectors * policy["capacity"]
                available = max(0, total - booked)
            else:
                available = 0
            days.append(
                {
                    "date": day.isoformat(),
                    "day_of_week": day.isoweekday(),
                    "counter_open": counter_open,
                    "slots_available": available,
                    "slots_booked": booked,
                }
            )
        return {
            "window": window.model_dump(),
            "is_open": status == "open",
            "next_open_datetime": next_open,
            "horizon_days": horizon,
            "days": days,
        }

    def _inspection_count_on(self, day: str) -> int:
        """Number of held visits on a date across all inspectors."""
        return len(
            [
                i
                for i in self.config.inspections.values()
                if i.status in HELD_INSPECTION_STATUSES and i.schedule_date == day
            ]
        )

    # -- Evidence attachment ------------------------------------------------

    def _validate_upload(
        self,
        entity_type: Optional[str],
        entity_id: Optional[str],
        file_name: Optional[str],
        content_type: Optional[str],
        size_bytes: Optional[int],
        sha256: Optional[str],
    ):
        """Common upload validation; returns (error_or_None, normalized values)."""
        if not entity_type or str(entity_type) not in ENTITY_TYPES:
            return (
                self._err(
                    400,
                    "INVALID_ENTITY_TYPE: entity_type must be one of %s." % ", ".join(ENTITY_TYPES),
                ),
                None,
            )
        entity_type = str(entity_type)
        entity_id = str(entity_id) if entity_id is not None else ""
        if not entity_id.strip():
            return (
                self._err(400, "MISSING_PARAMETER: entity_id is required."),
                None,
            )
        if entity_type == "recorded_document":
            return (
                self._err(
                    409,
                    "ENTITY_LOCKED: recorded-document attachments are read-only; file a new instrument instead.",
                ),
                None,
            )
        forms = self._entity_id_forms(entity_type, entity_id)
        if forms is None:
            return (
                self._err(
                    404, "ENTITY_NOT_FOUND: %s %s does not exist." % (entity_type, entity_id)
                ),
                None,
            )
        entity_id = forms[0]
        error, file_name = self._check("file_name", file_name)
        if error is not None:
            return error, None
        if not file_name or not str(file_name).strip():
            return self._err(400, "MISSING_FILE_NAME: file_name is required."), None
        file_name = str(file_name).strip()
        if len(file_name) > 255:
            return self._err(400, "FILE_NAME_TOO_LONG: file_name must be at most 255 characters."), None
        if content_type not in ALLOWED_CONTENT_TYPES:
            return (
                self._err(
                    415,
                    "UNSUPPORTED_MEDIA_TYPE: content_type %s is not supported." % content_type,
                ),
                None,
            )
        error, size = self._check("size_bytes", size_bytes, "int", min_value=1)
        if error is not None:
            return (
                self._err(400, "INVALID_FILE_SIZE: size_bytes must be an integer of at least 1."),
                None,
            )
        if size > MAX_FILE_BYTES:
            return (
                self._err(
                    413,
                    "FILE_TOO_LARGE: size_bytes %d exceeds the 26,214,400 byte limit." % size,
                ),
                None,
            )
        digest = str(sha256).strip().lower() if sha256 is not None else ""
        if len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
            return (
                self._err(400, "INVALID_SHA256: sha256 must be a 64-character hexadecimal digest."),
                None,
            )
        for existing in self.config.attachments.values():
            if existing.sha256 and existing.sha256.lower() == digest:
                return (
                    self._err(
                        409,
                        "DUPLICATE_SHA256: an identical file is already attached as %s."
                        % existing.attachment_id,
                    ),
                    None,
                )
        return None, (entity_type, entity_id, str(file_name), str(content_type), size, digest)

    def _new_attachment_id(self) -> str:
        """Allocate the next attachment identifier."""
        identifier = "ATT-%s-%03d" % (self._today().isoformat(), self.config.attachment_counter)
        self.config.attachment_counter += 1
        return identifier

    def _default_virtual_folder(self, entity_type: str, entity_id: str) -> str:
        """Default organizing folder for an upload."""
        if entity_type == "parcel":
            return "/parcels/%s" % entity_id
        return "/%s/%s" % (entity_type, entity_id)

    @tool
    def attach_survey_exhibit(
        self,
        entity_type: Optional[str] = None,
        entity_id: Optional[str] = None,
        file_name: Optional[str] = None,
        content_type: Optional[str] = None,
        size_bytes: Optional[int] = None,
        sha256: Optional[str] = None,
        survey_type: Optional[str] = None,
        surveyor_license: Optional[str] = None,
        survey_date: Optional[str] = None,
        description: Optional[str] = None,
        virtual_folder: Optional[str] = None,
    ) -> Union[dict, list]:
        """Attach a survey exhibit as pending evidence for a parcel or case.

        Args:
            entity_type: parcel, complaint, inspection, permit, notice, or recorded_document.
            entity_id: Identifier of the entity receiving the exhibit.
            file_name: Original file name, at most 255 characters; blank or non-text values are refused with 400.
            content_type: application/pdf, image/jpeg, image/png, image/tiff, or image/heic.
            size_bytes: File size from 1 to 26,214,400 bytes.
            sha256: 64-hex-character file digest.
            survey_type: ALTA_NSPS_LAND_TITLE, BOUNDARY, TOPOGRAPHIC, LOT_LINE_ADJUSTMENT, RECORD_OF_SURVEY, or MONUMENT_RETRACEMENT.
            surveyor_license: Licensed surveyor registration number.
            survey_date: Date of survey; not later than the upload date.
            description: Optional caption up to 2000 characters.
            virtual_folder: Optional organizing folder path.

        Returns:
            The created attachment id, status, and upload datetime, or an error envelope.
        """
        error, survey_type = self._check("survey_type", survey_type)
        if error is not None:
            return error
        error, surveyor_license = self._check("surveyor_license", surveyor_license)
        if error is not None:
            return error
        error, survey_date = self._check("survey_date", survey_date)
        if error is not None:
            return error
        error, description = self._check("description", description)
        if error is not None:
            return error
        error, virtual_folder = self._check("virtual_folder", virtual_folder)
        if error is not None:
            return error
        error, normalized = self._validate_upload(
            entity_type, entity_id, file_name, content_type, size_bytes, sha256
        )
        if error is not None:
            return error
        entity_type, entity_id, file_name, content_type, size, digest = normalized
        if not surveyor_license or not str(surveyor_license).strip():
            return self._err(
                400, "MISSING_SURVEYOR_LICENSE: surveyor_license is required for survey exhibits."
            )
        surveyor_license = str(surveyor_license).strip()
        if not survey_type:
            return self._err(
                400, "MISSING_SURVEY_TYPE: survey_type is required for survey exhibits."
            )
        if survey_type not in SURVEY_CATEGORY_BY_TYPE:
            return self._err(
                400,
                "INVALID_SURVEY_TYPE: survey_type must be one of %s."
                % ", ".join(sorted(SURVEY_CATEGORY_BY_TYPE.keys())),
            )
        if not survey_date:
            return self._err(400, "MISSING_SURVEY_DATE: survey_date is required for survey exhibits.")
        try:
            performed = _parse_date(survey_date)
        except ValueError:
            return self._err(400, "INVALID_SURVEY_DATE: survey_date must be an ISO 8601 date.")
        now = self._now()
        if performed > now.date():
            return self._err(
                400,
                "SURVEY_DATE_AFTER_UPLOAD: survey_date may not be later than the upload date.",
            )
        if description is not None and len(str(description)) > 2000:
            return self._err(400, "DESCRIPTION_TOO_LONG: description must be at most 2000 characters.")
        attachment = Attachment(
            attachment_id=self._new_attachment_id(),
            entity_type=entity_type,
            entity_id=entity_id,
            document_group="SURVEY",
            document_category=SURVEY_CATEGORY_BY_TYPE[survey_type],
            attachment_kind="survey_exhibit",
            file_name=file_name,
            content_type=content_type,
            size_bytes=size,
            sha256=digest,
            virtual_folder=virtual_folder or self._default_virtual_folder(entity_type, entity_id),
            uploaded_by="public_portal",
            uploaded_date=_iso(now),
            status="pending",
            status_date=_iso(now),
            public_visible=False,
            deletable=True,
            survey_type=survey_type,
            surveyor_license=str(surveyor_license),
            survey_date=performed.isoformat(),
            description=description,
        )
        self.config.attachments[attachment.attachment_id] = attachment
        return {
            "attachment_id": attachment.attachment_id,
            "status": attachment.status,
            "uploaded_date": attachment.uploaded_date,
        }

    @tool
    def attach_boundary_photograph(
        self,
        entity_type: Optional[str] = None,
        entity_id: Optional[str] = None,
        file_name: Optional[str] = None,
        content_type: Optional[str] = None,
        size_bytes: Optional[int] = None,
        sha256: Optional[str] = None,
        captured_at: Optional[str] = None,
        capture_latitude: Optional[float] = None,
        capture_longitude: Optional[float] = None,
        capture_bearing_deg: Optional[float] = None,
        description: Optional[str] = None,
    ) -> Union[dict, list]:
        """Attach a dated boundary photograph as pending evidence for a parcel or case.

        Args:
            entity_type: parcel, complaint, inspection, permit, notice, or recorded_document.
            entity_id: Identifier of the entity receiving the photograph.
            file_name: Original file name, at most 255 characters; blank or non-text values are refused with 400.
            content_type: application/pdf, image/jpeg, image/png, image/tiff, or image/heic.
            size_bytes: File size from 1 to 26,214,400 bytes.
            sha256: 64-hex-character file digest.
            captured_at: Required ISO 8601 datetime with Z or an offset; not in the future.
            capture_latitude: Optional WGS84 latitude of capture.
            capture_longitude: Optional WGS84 longitude of capture.
            capture_bearing_deg: Optional bearing from 0 up to but not including 360.
            description: Optional caption up to 2000 characters.

        Returns:
            The created attachment id, status, and upload datetime, or an error envelope.
        """
        error, captured_at = self._check("captured_at", captured_at)
        if error is not None:
            return error
        error, capture_latitude = self._check(
            "capture_latitude", capture_latitude, "float", min_value=-90.0, max_value=90.0
        )
        if error is not None:
            return error
        error, capture_longitude = self._check(
            "capture_longitude", capture_longitude, "float", min_value=-180.0, max_value=180.0
        )
        if error is not None:
            return error
        error, capture_bearing_deg = self._check("capture_bearing_deg", capture_bearing_deg, "float")
        if error is not None:
            return error
        error, description = self._check("description", description)
        if error is not None:
            return error
        error, normalized = self._validate_upload(
            entity_type, entity_id, file_name, content_type, size_bytes, sha256
        )
        if error is not None:
            return error
        entity_type, entity_id, file_name, content_type, size, digest = normalized
        if not captured_at:
            return self._err(
                400, "MISSING_CAPTURE_DATE: captured_at is required for boundary photographs."
            )
        try:
            captured = _parse_dt(captured_at)
        except (ValueError, TypeError):
            return self._err(
                400,
                "INVALID_DATETIME_FORMAT: captured_at must be an ISO 8601 datetime with a timezone.",
            )
        now = self._now()
        if captured > now:
            return self._err(
                400, "CAPTURE_DATE_IN_FUTURE: captured_at may not be in the future."
            )
        if capture_bearing_deg is not None and not (0.0 <= float(capture_bearing_deg) < 360.0):
            return self._err(
                400, "INVALID_BEARING: capture_bearing_deg must be from 0 up to but not including 360."
            )
        if description is not None and len(str(description)) > 2000:
            return self._err(400, "DESCRIPTION_TOO_LONG: description must be at most 2000 characters.")
        attachment = Attachment(
            attachment_id=self._new_attachment_id(),
            entity_type=entity_type,
            entity_id=entity_id,
            document_group="PHOTOGRAPH",
            document_category="Boundary Photograph",
            attachment_kind="boundary_photograph",
            file_name=file_name,
            content_type=content_type,
            size_bytes=size,
            sha256=digest,
            virtual_folder=self._default_virtual_folder(entity_type, entity_id),
            uploaded_by="public_portal",
            uploaded_date=_iso(now),
            status="pending",
            status_date=_iso(now),
            public_visible=False,
            deletable=True,
            captured_at=_iso(captured),
            capture_latitude=float(capture_latitude) if capture_latitude is not None else None,
            capture_longitude=float(capture_longitude) if capture_longitude is not None else None,
            capture_bearing_deg=float(capture_bearing_deg) if capture_bearing_deg is not None else None,
            description=description,
        )
        self.config.attachments[attachment.attachment_id] = attachment
        return {
            "attachment_id": attachment.attachment_id,
            "status": attachment.status,
            "uploaded_date": attachment.uploaded_date,
        }

    @tool
    def attach_correspondence(
        self,
        entity_type: Optional[str] = None,
        entity_id: Optional[str] = None,
        file_name: Optional[str] = None,
        content_type: Optional[str] = None,
        size_bytes: Optional[int] = None,
        sha256: Optional[str] = None,
        correspondence_direction: Optional[str] = None,
        correspondence_date: Optional[str] = None,
        correspondent_name: Optional[str] = None,
        description: Optional[str] = None,
    ) -> Union[dict, list]:
        """Attach prior complaint correspondence as pending evidence.

        Args:
            entity_type: parcel, complaint, inspection, permit, notice, or recorded_document.
            entity_id: Identifier of the entity receiving the correspondence.
            file_name: Original file name, at most 255 characters; blank or non-text values are refused with 400.
            content_type: application/pdf, image/jpeg, image/png, image/tiff, or image/heic.
            size_bytes: File size from 1 to 26,214,400 bytes.
            sha256: 64-hex-character file digest.
            correspondence_direction: inbound or outbound.
            correspondence_date: Date of the letter or email; not in the future.
            correspondent_name: Who sent or received the correspondence.
            description: Optional caption up to 2000 characters.

        Returns:
            The created attachment id, status, and upload datetime, or an error envelope.
        """
        error, correspondence_direction = self._check(
            "correspondence_direction", correspondence_direction
        )
        if error is not None:
            return error
        error, correspondence_date = self._check("correspondence_date", correspondence_date)
        if error is not None:
            return error
        error, correspondent_name = self._check("correspondent_name", correspondent_name)
        if error is not None:
            return error
        error, description = self._check("description", description)
        if error is not None:
            return error
        error, normalized = self._validate_upload(
            entity_type, entity_id, file_name, content_type, size_bytes, sha256
        )
        if error is not None:
            return error
        entity_type, entity_id, file_name, content_type, size, digest = normalized
        if correspondence_direction not in ("inbound", "outbound"):
            return self._err(
                400, "INVALID_DIRECTION: correspondence_direction must be inbound or outbound."
            )
        if not correspondence_date:
            return self._err(
                400, "MISSING_CORRESPONDENCE_DATE: correspondence_date is required."
            )
        try:
            sent = _parse_date(correspondence_date)
        except ValueError:
            return self._err(
                400, "INVALID_DATE_FORMAT: correspondence_date must be an ISO 8601 date."
            )
        now = self._now()
        if sent > now.date():
            return self._err(
                400, "CORRESPONDENCE_DATE_IN_FUTURE: correspondence_date may not be in the future."
            )
        if not correspondent_name or not str(correspondent_name).strip():
            return self._err(
                400, "MISSING_CORRESPONDENT_NAME: correspondent_name is required for correspondence."
            )
        correspondent_name = str(correspondent_name).strip()
        if description is not None and len(str(description)) > 2000:
            return self._err(400, "DESCRIPTION_TOO_LONG: description must be at most 2000 characters.")
        attachment = Attachment(
            attachment_id=self._new_attachment_id(),
            entity_type=entity_type,
            entity_id=entity_id,
            document_group="CORRESPONDENCE",
            document_category="Neighbour Letter"
            if correspondence_direction == "inbound"
            else "Demand Letter",
            attachment_kind="complaint_correspondence",
            file_name=file_name,
            content_type=content_type,
            size_bytes=size,
            sha256=digest,
            virtual_folder=self._default_virtual_folder(entity_type, entity_id),
            uploaded_by="public_portal",
            uploaded_date=_iso(now),
            status="pending",
            status_date=_iso(now),
            public_visible=False,
            deletable=True,
            correspondence_direction=str(correspondence_direction),
            correspondence_date=sent.isoformat(),
            correspondent_name=str(correspondent_name),
            description=description,
        )
        self.config.attachments[attachment.attachment_id] = attachment
        return {
            "attachment_id": attachment.attachment_id,
            "status": attachment.status,
            "uploaded_date": attachment.uploaded_date,
        }

    @tool
    def delete_attachment(
        self, attachment_id: Optional[str] = None, reason: Optional[str] = None
    ) -> Union[dict, list]:
        """Delete an attachment before it is locked to a filed complaint or record.

        Args:
            attachment_id: Attachment to delete.
            reason: Optional recovery reason; echoed if the attachment is locked.

        Returns:
            A deletion acknowledgement, or an error envelope.
        """
        error, attachment_id = self._require("attachment_id", attachment_id)
        if error is not None:
            return error
        error, reason = self._check("reason", reason)
        if error is not None:
            return error
        attachment = self.config.attachments.get(str(attachment_id)) if attachment_id else None
        if attachment is None:
            return self._err(
                404, "ATTACHMENT_NOT_FOUND: attachment_id %s does not exist." % attachment_id
            )
        if attachment.entity_type == "recorded_document":
            return self._err(
                403,
                "DELETE_NOT_ALLOWED: attachments to a recorded instrument may not be deleted.",
            )
        if not attachment.deletable:
            suffix = " Reason supplied: %s" % reason if reason else ""
            return self._err(
                409,
                "ATTACHMENT_LOCKED: attachment is linked to a filed complaint or recorded document; "
                "file a superseding supplement instead.%s" % suffix,
            )
        del self.config.attachments[attachment.attachment_id]
        return {"deleted": True, "attachment_id": attachment.attachment_id}

    # -- Complaint lifecycle ------------------------------------------------

    @tool
    def file_complaint(
        self,
        service_code: Optional[str] = None,
        subject_parcel_id: Optional[str] = None,
        respondent_parcel_id: Optional[str] = None,
        address_string: Optional[str] = None,
        lat: Optional[float] = None,
        long: Optional[float] = None,
        description: Optional[str] = None,
        attributes: Optional[dict] = None,
        media_url: Optional[str] = None,
        submitter_name: Optional[str] = None,
        submitter_email: Optional[str] = None,
        submitter_phone: Optional[str] = None,
        account_id: Optional[str] = None,
    ) -> Union[dict, list]:
        """Submit a boundary-encroachment complaint and open the enforcement case.

        Args:
            service_code: Complaint service code, typically BNDRY-ENC.
            subject_parcel_id: Claimant parcel from search_parcels or get_parcel.
            respondent_parcel_id: Adjacent respondent parcel from list_adjacent_parcels.
            address_string: Complaint location; required if lat and long are absent.
            lat: WGS84 latitude; required with long if address_string is absent.
            long: WGS84 longitude; required with lat if address_string is absent.
            description: Full narrative up to 4000 characters, no HTML or code.
            attributes: attribute[code]=value pairs satisfying the service definition.
            media_url: Optional URL resolving to an uploaded attachment for the subject.
            submitter_name: Submitter name; at least one contact field is required.
            submitter_email: Submitter email; at least one contact field is required.
            submitter_phone: Submitter phone; at least one contact field is required.
            account_id: Optional Open311 account identifier.

        Returns:
            The Open311 POST response list with the service request id, or an error envelope.
        """
        error, service_code = self._require("service_code", service_code)
        if error is not None:
            return error
        error, subject_parcel_id = self._require("subject_parcel_id", subject_parcel_id)
        if error is not None:
            return error
        error, respondent_parcel_id = self._require("respondent_parcel_id", respondent_parcel_id)
        if error is not None:
            return error
        error, address_string = self._check("address_string", address_string, max_len=255)
        if error is not None:
            return error
        error, lat = self._check("lat", lat, "float", min_value=-90.0, max_value=90.0)
        if error is not None:
            return error
        error, long = self._check("long", long, "float", min_value=-180.0, max_value=180.0)
        if error is not None:
            return error
        error, description = self._check("description", description)
        if error is not None:
            return error
        error, attributes = self._check("attributes", attributes, "dict")
        if error is not None:
            return error
        error, media_url = self._check("media_url", media_url, max_len=2048)
        if error is not None:
            return error
        error, submitter_name = self._check("submitter_name", submitter_name, max_len=200)
        if error is not None:
            return error
        error, submitter_email = self._check("submitter_email", submitter_email, max_len=320)
        if error is not None:
            return error
        error, submitter_phone = self._check("submitter_phone", submitter_phone, max_len=64)
        if error is not None:
            return error
        error, account_id = self._check("account_id", account_id, max_len=200)
        if error is not None:
            return error
        if (lat is None) != (long is None):
            return self._err(400, "INVALID_PARAMETER: lat and long must be provided together.")
        if address_string is not None:
            address_string = str(address_string).strip() or None
        if description is not None:
            description = str(description).strip() or None
        if media_url is not None:
            media_url = str(media_url).strip() or None
        if submitter_name is not None:
            submitter_name = str(submitter_name).strip() or None
        if submitter_email is not None:
            submitter_email = str(submitter_email).strip() or None
        if submitter_phone is not None:
            submitter_phone = str(submitter_phone).strip() or None
        if account_id is not None:
            account_id = str(account_id).strip() or None

        complaint_type = self.config.complaint_types.get(str(service_code)) if service_code else None
        if complaint_type is None or not complaint_type.active:
            return self._err(
                404, "SERVICE_CODE_NOT_FOUND: service_code %s is not active." % service_code
            )
        window_error, _window = self._window_checks(str(service_code))
        if window_error is not None:
            return window_error

        subject = self.config.parcels.get(str(subject_parcel_id)) if subject_parcel_id else None
        if subject is None:
            return self._err(
                404, "PARCEL_NOT_FOUND: subject parcel %s does not exist." % subject_parcel_id
            )
        respondent = (
            self.config.parcels.get(str(respondent_parcel_id)) if respondent_parcel_id else None
        )
        if respondent is None:
            return self._err(
                404, "PARCEL_NOT_FOUND: respondent parcel %s does not exist." % respondent_parcel_id
            )
        if subject.parcel_id == respondent.parcel_id or not self._is_adjacent(subject, respondent):
            return self._err(
                409,
                "PARCEL_NOT_ADJACENT: parcel %s does not share a boundary with subject parcel %s. "
                "Use list_adjacent_parcels to select the respondent parcel."
                % (respondent.parcel_number, subject.parcel_number),
            )
        if not address_string and not (lat is not None and long is not None):
            return self._err(
                400,
                "MISSING_LOCATION: provide address_string or both lat and long.",
            )
        if not description:
            return self._err(400, "MISSING_DESCRIPTION: description is required.")
        if len(str(description)) > 4000:
            return self._err(
                400, "DESCRIPTION_TOO_LONG: description may not exceed 4000 characters."
            )
        attributes = attributes or {}
        if not isinstance(attributes, dict):
            return self._err(400, "INVALID_ATTRIBUTES: attributes must be an object of code/value pairs.")
        attribute_error, cleaned = self._clean_attributes(
            str(service_code), attributes, self._now()
        )
        if attribute_error is not None:
            return attribute_error
        if not (submitter_name or submitter_email or submitter_phone):
            return self._err(
                400,
                "MISSING_SUBMITTER_CONTACT: provide submitter_name, submitter_email, or submitter_phone.",
            )
        now = self._now()
        missing = self._missing_evidence(str(service_code), subject.parcel_id, now, cleaned)
        if missing:
            return self._err(
                409,
                "MISSING_REQUIRED_EVIDENCE: attach evidence for document group(s) %s before filing."
                % ", ".join(sorted(missing)),
            )
        if not self._media_url_resolves(media_url, subject.parcel_id):
            return self._err(
                400,
                "INVALID_MEDIA_URL: media_url does not resolve to an accepted attachment on the subject parcel.",
            )
        for existing in sorted(self.config.complaints.values(), key=lambda c: c.complaint_id):
            if (
                existing.subject_parcel_id == subject.parcel_id
                and existing.service_code == complaint_type.service_code
                and existing.respondent_parcel_id == respondent.parcel_id
                and existing.status == "open"
            ):
                try:
                    previous = _parse_dt(existing.requested_datetime)
                except ValueError:
                    continue
                if abs((now - previous).total_seconds()) <= 90 * 86400:
                    return [
                        {
                            "code": 409,
                            "description": (
                                "DUPLICATE_COMPLAINT: an open complaint for the same subject parcel, "
                                "service and respondent parcel already exists."
                            ),
                            "duplicate_of_complaint_id": existing.complaint_id,
                        }
                    ]

        complaint_id = str(self.config.complaint_counter)
        self.config.complaint_counter += 1
        complaint = Complaint(
            complaint_id=complaint_id,
            service_code=complaint_type.service_code,
            service_name=complaint_type.service_name,
            jurisdiction_id=self.config.jurisdiction_id,
            subject_parcel_id=subject.parcel_id,
            subject_parcel_number=subject.parcel_number,
            respondent_parcel_id=respondent.parcel_id,
            respondent_parcel_number=respondent.parcel_number,
            address_string=str(address_string) if address_string else None,
            address_id=None,
            lat=float(lat) if lat is not None else None,
            long=float(long) if long is not None else None,
            description=str(description),
            media_url=str(media_url) if media_url else None,
            attributes=cleaned,
            status="open",
            case_stage=RECORD_COMPLAINT,
            status_notes="Complaint received at counter; evidence review pending.",
            agency_responsible=AGENCY_RESPONSIBLE,
            service_notice=SERVICE_NOTICE_TEXT,
            requested_datetime=_iso(now),
            updated_datetime=_iso(now),
            expected_datetime=_iso(now + timedelta(days=complaint_type.sla_days)),
            closed_datetime=None,
            submitter_name=str(submitter_name) if submitter_name else None,
            submitter_email=str(submitter_email) if submitter_email else None,
            submitter_phone=str(submitter_phone) if submitter_phone else None,
            account_id=str(account_id) if account_id else None,
            public_visible=False,
            duplicate_of_complaint_id=None,
        )
        self.config.complaints[complaint_id] = complaint
        for attachment in self.config.attachments.values():
            if (
                attachment.entity_type == "parcel"
                and attachment.entity_id in (subject.parcel_id, subject.parcel_number)
                and attachment.attachment_kind
                in ("survey_exhibit", "boundary_photograph", "complaint_correspondence")
            ):
                attachment.deletable = False
        return [
            {
                "service_request_id": complaint_id,
                "service_notice": SERVICE_NOTICE_TEXT,
                "account_id": complaint.account_id,
            }
        ]

    @tool
    def get_complaint(self, complaint_id: Optional[str] = None) -> Union[dict, list]:
        """Check case status, stage, attributes, latest inspection, and linked notices.

        Args:
            complaint_id: Service request id returned by file_complaint.

        Returns:
            The Open311 single-request shape with portal extensions, or an error envelope.
        """
        error, complaint_id = self._require("complaint_id", complaint_id)
        if error is not None:
            return error
        complaint = self.config.complaints.get(str(complaint_id))
        if complaint is None:
            return self._err(
                404, "COMPLAINT_NOT_FOUND: complaint_id %s does not exist." % complaint_id
            )
        return self._complaint_payload(complaint)

    @tool
    def list_complaints(
        self,
        parcel_id: Optional[str] = None,
        service_code: Optional[List[str]] = None,
        status: Optional[List[str]] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        limit: int = 1000,
    ) -> Union[dict, list]:
        """Review and deduplicate cases over a bounded date window.

        Args:
            parcel_id: Optional parcel filter, matching subject or respondent parcel.
            service_code: Optional service code filter.
            status: Optional open or closed status filter.
            start_date: Optional start of the requested_datetime window.
            end_date: Optional end of the requested_datetime window.
            limit: Maximum requests to return.

        Returns:
            An Open311 Service Requests array with case stage, or an error envelope.
        """
        error, parcel_id = self._check("parcel_id", parcel_id)
        if error is not None:
            return error
        if parcel_id is not None and not str(parcel_id).strip():
            return self._err(
                400, "INVALID_PARAMETER: parcel_id is blank; omit it to list every parcel."
            )
        error, service_code = self._check("service_code", service_code, "list_str")
        if error is not None:
            return error
        error, status = self._check("status", status, "list_str")
        if error is not None:
            return error
        error, start_date = self._check("start_date", start_date)
        if error is not None:
            return error
        error, end_date = self._check("end_date", end_date)
        if error is not None:
            return error
        error, limit = self._check("limit", limit, "int")
        if error is not None:
            return error
        row_limit = self._clamp_limit(limit, 1000)
        now = self._now()
        try:
            start = _parse_dt(start_date) if start_date else now - timedelta(days=90)
            end = _parse_dt(end_date) if end_date else now
        except (ValueError, TypeError):
            return self._err(400, "INVALID_DATE_FORMAT: start_date and end_date must be ISO 8601.")
        if end < start:
            return self._err(400, "INVALID_DATE_RANGE: start_date must not be after end_date.")
        if end - start > timedelta(days=90):
            return self._err(
                400, "DATE_RANGE_TOO_LARGE: list_complaints window may not exceed 90 days."
            )
        wanted_services = [str(item) for item in service_code] if service_code else None
        wanted_status = [str(item) for item in status] if status else None
        rows = []
        for complaint in self.config.complaints.values():
            if parcel_id and parcel_id not in (
                complaint.subject_parcel_id,
                complaint.respondent_parcel_id,
            ):
                continue
            if wanted_services and complaint.service_code not in wanted_services:
                continue
            if wanted_status and complaint.status not in wanted_status:
                continue
            try:
                requested = _parse_dt(complaint.requested_datetime)
            except ValueError:
                continue
            if requested < start or requested > end:
                continue
            rows.append((requested, complaint))
        rows.sort(key=lambda pair: (pair[0], pair[1].complaint_id), reverse=True)
        return [self._complaint_short(complaint) for _, complaint in rows[:row_limit]]

    @tool
    def add_complaint_note(
        self,
        complaint_id: Optional[str] = None,
        note: Optional[str] = None,
        note_type: str = "clerk_note",
        media_attachment_ids: Optional[List[str]] = None,
    ) -> Union[dict, list]:
        """Record a material case fact on the complaint timeline.

        Args:
            complaint_id: Case to annotate.
            note: Note text up to 2000 characters.
            note_type: party_statement, clerk_note, or respondent_response.
            media_attachment_ids: Optional attachment ids to associate with the note.

        Returns:
            The updated complaint summary, or an error envelope.
        """
        error, complaint_id = self._require("complaint_id", complaint_id)
        if error is not None:
            return error
        error, note = self._require("note", note)
        if error is not None:
            return error
        error, note_type = self._check("note_type", note_type)
        if error is not None:
            return error
        if note_type is None:
            note_type = "clerk_note"
        error, media_attachment_ids = self._check(
            "media_attachment_ids", media_attachment_ids, "list_str"
        )
        if error is not None:
            return error
        complaint = self.config.complaints.get(str(complaint_id)) if complaint_id else None
        if complaint is None:
            return self._err(
                404, "COMPLAINT_NOT_FOUND: complaint_id %s does not exist." % complaint_id
            )
        if complaint.status == "closed":
            return self._err(
                409, "CASE_CLOSED: cannot add a note to a closed complaint."
            )
        if not note:
            return self._err(400, "MISSING_NOTE: note is required.")
        if len(str(note)) > 2000:
            return self._err(400, "NOTE_TOO_LONG: note may not exceed 2000 characters.")
        if note_type not in ("party_statement", "clerk_note", "respondent_response"):
            return self._err(
                400,
                "INVALID_NOTE_TYPE: note_type must be party_statement, clerk_note, or respondent_response.",
            )
        attached = []
        for identifier in media_attachment_ids or []:
            attachment = self.config.attachments.get(str(identifier))
            if attachment is None:
                return self._err(
                    404, "ATTACHMENT_NOT_FOUND: attachment_id %s does not exist." % identifier
                )
            attached.append(attachment.attachment_id)
        now = self._now()
        note_id = "NOTE-%06d" % self.config.note_counter
        self.config.note_counter += 1
        complaint.case_notes.append(
            CaseNote(
                note_id=note_id,
                note_type=str(note_type),
                note=str(note),
                media_attachment_ids=attached,
                created_datetime=_iso(now),
            )
        )
        complaint.status_notes = str(note)
        complaint.updated_datetime = _iso(now)
        if complaint.case_stage == RECORD_COMPLAINT:
            complaint.case_stage = STAGE_UNDER_REVIEW
        for identifier in attached:
            self.config.attachments[identifier].deletable = False
        return {
            "complaint_id": complaint.complaint_id,
            "status": complaint.status,
            "case_stage": complaint.case_stage,
            "status_notes": complaint.status_notes,
            "updated_datetime": complaint.updated_datetime,
        }

    @tool
    def withdraw_complaint(
        self, complaint_id: Optional[str] = None, reason: Optional[str] = None
    ) -> Union[dict, list]:
        """Withdraw a complaint before any site visit reaches In Progress or Completed.

        Args:
            complaint_id: Open complaint to withdraw.
            reason: Reason recorded in status_notes.

        Returns:
            The updated complaint, or an error envelope.
        """
        error, complaint_id = self._require("complaint_id", complaint_id)
        if error is not None:
            return error
        error, reason = self._require("reason", reason)
        if error is not None:
            return error
        complaint = self.config.complaints.get(str(complaint_id)) if complaint_id else None
        if complaint is None:
            return self._err(
                404, "COMPLAINT_NOT_FOUND: complaint_id %s does not exist." % complaint_id
            )
        if complaint.status == "closed":
            return self._err(409, "CASE_CLOSED: complaint is already closed.")
        if not reason:
            return self._err(400, "MISSING_REASON: reason is required.")
        for inspection in self.config.inspections.values():
            if inspection.complaint_id != complaint.complaint_id:
                continue
            if inspection.status in ("In Progress", "Completed"):
                return self._err(
                    409,
                    "INSPECTION_ALREADY_CONDUCTED: an inspection is In Progress or Completed and "
                    "the case cannot be withdrawn.",
                )
        now = self._now()
        for inspection in self.config.inspections.values():
            if inspection.complaint_id == complaint.complaint_id and inspection.status == "Scheduled":
                inspection.status = "Canceled"
        complaint.status = "closed"
        complaint.case_stage = STAGE_CLOSED_WITHDRAWN
        complaint.status_notes = str(reason)
        complaint.closed_datetime = _iso(now)
        complaint.updated_datetime = _iso(now)
        return complaint.model_dump()

    # -- Site-visit scheduling ----------------------------------------------

    @tool
    def list_inspection_slots(
        self,
        complaint_id: Optional[str] = None,
        type: Optional[str] = None,
        district_id: Optional[str] = None,
        inspector_id: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        limit: int = 200,
    ) -> Union[dict, list]:
        """Find bookable inspector site-visit times within the rolling four-week horizon.

        Args:
            complaint_id: Optional complaint whose type and district constrain slots.
            type: Optional inspection type filter.
            district_id: Optional district filter.
            inspector_id: Optional inspector filter.
            start_date: Optional first date, default today.
            end_date: Optional last date, default start_date plus slot_horizon_days.
            limit: Maximum inspector groups to return.

        Returns:
            Accela-style grouped availability under result, or an error envelope.
        """
        error, complaint_id = self._check("complaint_id", complaint_id)
        if error is not None:
            return error
        error, type = self._check("type", type)
        if error is not None:
            return error
        error, district_id = self._check("district_id", district_id)
        if error is not None:
            return error
        error, inspector_id = self._check("inspector_id", inspector_id)
        if error is not None:
            return error
        error, start_date = self._check("start_date", start_date)
        if error is not None:
            return error
        error, end_date = self._check("end_date", end_date)
        if error is not None:
            return error
        error, limit = self._check("limit", limit, "int")
        if error is not None:
            return error
        for _field, _value in (
            ("complaint_id", complaint_id),
            ("type", type),
            ("district_id", district_id),
            ("inspector_id", inspector_id),
        ):
            if _value is not None and not str(_value).strip():
                return self._err(
                    400, "INVALID_PARAMETER: %s is blank; omit it instead." % _field
                )
        group_limit = self._clamp_limit(limit, 200)
        complaint = None
        if complaint_id:
            complaint = self.config.complaints.get(str(complaint_id))
            if complaint is None:
                return self._err(
                    404, "COMPLAINT_NOT_FOUND: complaint_id %s does not exist." % complaint_id
                )
        inspection_type = self._inspectable_type(complaint, type)
        if inspection_type not in INSPECTION_TYPES:
            return self._err(
                403,
                "TYPE_NOT_INSPECTABLE: %s is not an inspectable type for this portal." % inspection_type,
            )
        window = self._policy_window(complaint)
        policy = self._policy(window)
        tz = policy["tz"]
        now = self._now()
        today = now.astimezone(tz).date()
        try:
            first_day = _parse_date(start_date) if start_date else today
            last_day = (
                _parse_date(end_date) if end_date else first_day + timedelta(days=policy["horizon"])
            )
        except ValueError:
            return self._err(400, "INVALID_DATE_FORMAT: start_date and end_date must be ISO 8601 dates.")
        if last_day < first_day:
            return self._err(400, "INVALID_DATE_RANGE: end_date must not precede start_date.")
        if (last_day - first_day).days > 31:
            return self._err(
                400, "DATE_RANGE_TOO_LARGE: list_inspection_slots range may not exceed 31 days."
            )
        lower = today + timedelta(days=policy["min_out"])
        upper = today + timedelta(days=policy["horizon"])
        window_start = max(first_day, lower)
        window_end = min(last_day, upper)
        cutoff_instant = now + timedelta(hours=policy["cutoff"])
        held = self._held_bookings()
        groups = []
        for inspector in sorted(self.config.inspectors.values(), key=lambda i: i.inspector_id):
            if not inspector.active:
                continue
            if inspector_id and inspector.inspector_id != str(inspector_id):
                continue
            if district_id and inspector.district_id != str(district_id):
                continue
            if inspection_type not in inspector.inspection_types:
                continue
            dates = []
            if window_start <= window_end:
                cursor = window_start
                while cursor <= window_end:
                    if cursor.isoweekday() in policy["dows"]:
                        slots = []
                        for start_time, end_time in SLOT_TEMPLATES:
                            if self._inspection_count(inspector.inspector_id, cursor.isoformat()) >= policy["capacity"]:
                                break
                            if (inspector.inspector_id, cursor.isoformat(), start_time) in held:
                                continue
                            start_instant = datetime.combine(
                                cursor, time.fromisoformat(start_time), tzinfo=tz
                            )
                            if start_instant < cutoff_instant:
                                continue
                            slots.append(
                                {
                                    "startTime": start_time,
                                    "endTime": end_time,
                                    "startDate": cursor.isoformat(),
                                    "endDate": cursor.isoformat(),
                                }
                            )
                        if slots:
                            dates.append({"date": cursor.isoformat(), "times": slots})
                    cursor += timedelta(days=1)
            if dates:
                groups.append(
                    {
                        "inspectorId": inspector.inspector_id,
                        "inspectorFullName": inspector.full_name,
                        "districtId": inspector.district_id,
                        "availableDates": dates,
                    }
                )
        return {"result": groups[:group_limit], "status": 0}

    @tool
    def book_inspection(
        self,
        complaint_id: Optional[str] = None,
        type: Optional[str] = None,
        inspector_id: Optional[str] = None,
        district_id: Optional[str] = None,
        schedule_date: Optional[str] = None,
        schedule_start_time: Optional[str] = None,
        schedule_end_time: Optional[str] = None,
        request_comment: Optional[str] = None,
        requestor_name: Optional[str] = None,
        requestor_phone: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
    ) -> Union[dict, list]:
        """Book an inspector site visit and advance the complaint case stage.

        Args:
            complaint_id: Case receiving the inspection.
            type: Inspection type, typically BOUNDARY_ENCROACHMENT_SITE_VISIT.
            inspector_id: Inspector from list_inspection_slots.
            district_id: District matching the inspector and parcel.
            schedule_date: Date from list_inspection_slots.
            schedule_start_time: Start time from list_inspection_slots.
            schedule_end_time: Optional end time from list_inspection_slots.
            request_comment: Optional request comment.
            requestor_name: Optional requestor name.
            requestor_phone: Optional requestor phone.
            latitude: Optional WGS84 latitude, default parcel centroid.
            longitude: Optional WGS84 longitude, default parcel centroid.

        Returns:
            The created inspection under result, or an error envelope.
        """
        error, complaint_id = self._require("complaint_id", complaint_id)
        if error is not None:
            return error
        error, type = self._require("type", type)
        if error is not None:
            return error
        error, inspector_id = self._require("inspector_id", inspector_id)
        if error is not None:
            return error
        error, district_id = self._require("district_id", district_id)
        if error is not None:
            return error
        error, schedule_date = self._require("schedule_date", schedule_date)
        if error is not None:
            return error
        error, schedule_start_time = self._require("schedule_start_time", schedule_start_time)
        if error is not None:
            return error
        error, schedule_end_time = self._check("schedule_end_time", schedule_end_time)
        if error is not None:
            return error
        error, request_comment = self._check("request_comment", request_comment)
        if error is not None:
            return error
        error, requestor_name = self._check("requestor_name", requestor_name)
        if error is not None:
            return error
        error, requestor_phone = self._check("requestor_phone", requestor_phone)
        if error is not None:
            return error
        error, latitude = self._check("latitude", latitude, "float", min_value=-90.0, max_value=90.0)
        if error is not None:
            return error
        error, longitude = self._check(
            "longitude", longitude, "float", min_value=-180.0, max_value=180.0
        )
        if error is not None:
            return error
        complaint = self.config.complaints.get(str(complaint_id)) if complaint_id else None
        if complaint is None:
            return self._err(
                404, "COMPLAINT_NOT_FOUND: complaint_id %s does not exist." % complaint_id
            )
        if complaint.status == "closed":
            return self._err(409, "CASE_CLOSED: cannot book a visit on a closed complaint.")
        inspection_type = str(type) if type else None
        if not inspection_type or inspection_type not in INSPECTION_TYPES:
            return self._err(
                403,
                "TYPE_NOT_INSPECTABLE: %s is not an inspectable type for this portal." % inspection_type,
            )
        inspector = self.config.inspectors.get(str(inspector_id)) if inspector_id else None
        if inspector is None or not inspector.active:
            return self._err(
                400, "INSPECTOR_TYPE_MISMATCH: inspector %s is unknown or inactive." % inspector_id
            )
        if inspection_type not in inspector.inspection_types:
            return self._err(
                400,
                "INSPECTOR_TYPE_MISMATCH: inspector %s does not perform %s."
                % (inspector.inspector_id, inspection_type),
            )
        if not district_id or inspector.district_id != str(district_id):
            return self._err(
                400,
                "DISTRICT_MISMATCH: district_id %s does not match inspector district %s."
                % (district_id, inspector.district_id),
            )
        for inspection in self.config.inspections.values():
            if (
                inspection.complaint_id == complaint.complaint_id
                and inspection.status in HELD_INSPECTION_STATUSES
            ):
                return self._err(
                    409,
                    "INSPECTION_ALREADY_OPEN: complaint %s already has an open site visit."
                    % complaint.complaint_id,
                )
        missing = self._missing_evidence(
            complaint.service_code, complaint.subject_parcel_id, self._now(), complaint.attributes
        )
        if missing:
            return self._err(
                409,
                "MISSING_REQUIRED_EVIDENCE: document group(s) %s are not in good standing."
                % ", ".join(sorted(missing)),
            )
        try:
            day = _parse_date(schedule_date) if schedule_date else None
        except ValueError:
            return self._err(400, "INVALID_DATE_FORMAT: schedule_date must be an ISO 8601 date.")
        if day is None:
            return self._err(400, "MISSING_SCHEDULE_DATE: schedule_date is required.")
        start_time = _norm_time(schedule_start_time) if schedule_start_time else None
        if start_time is None:
            return self._err(400, "INVALID_START_TIME: schedule_start_time must be HH:MM or HH:MM:SS.")
        window = self._policy_window(complaint)
        policy = self._policy(window)
        tz = policy["tz"]
        now = self._now()
        today = now.astimezone(tz).date()
        if day < today + timedelta(days=policy["min_out"]) or day > today + timedelta(days=policy["horizon"]):
            return self._err(
                400,
                "DATE_OUTSIDE_HORIZON: %s is outside the bookable window %s to %s."
                % (day.isoformat(), (today + timedelta(days=policy["min_out"])).isoformat(),
                   (today + timedelta(days=policy["horizon"])).isoformat()),
            )
        template = None
        for candidate_start, candidate_end in SLOT_TEMPLATES:
            if candidate_start == start_time:
                template = (candidate_start, candidate_end)
                break
        if template is None:
            return self._err(
                409, "SLOT_UNAVAILABLE: the requested start time is not an offered slot template."
            )
        end_time = _norm_time(schedule_end_time) if schedule_end_time else template[1]
        if end_time is None:
            return self._err(400, "INVALID_END_TIME: schedule_end_time must be HH:MM or HH:MM:SS.")
        if end_time != template[1]:
            return self._err(
                400,
                "INVALID_END_TIME: schedule_end_time must match the offered slot end %s."
                % template[1],
            )
        start_instant = datetime.combine(day, time.fromisoformat(start_time), tzinfo=tz)
        if start_instant < now + timedelta(hours=policy["cutoff"]):
            return self._err(
                400,
                "SCHEDULE_CUTOFF_PASSED: the visit must be booked at least %d hours ahead."
                % policy["cutoff"],
            )
        if (inspector.inspector_id, day.isoformat(), start_time) in self._held_bookings():
            return self._err(
                409, "SLOT_UNAVAILABLE: the requested inspector slot is already booked."
            )
        if self._inspection_count(inspector.inspector_id, day.isoformat()) >= policy["capacity"]:
            return self._err(
                409, "SLOT_UNAVAILABLE: the inspector has reached the daily capacity."
            )
        subject = self.config.parcels.get(complaint.subject_parcel_id)
        inspection_id = "INSP-%d-%06d" % (now.year, self.config.inspection_counter)
        self.config.inspection_counter += 1
        inspection = Inspection(
            inspection_id=inspection_id,
            complaint_id=complaint.complaint_id,
            type=inspection_type,
            inspector_id=inspector.inspector_id,
            inspector_full_name=inspector.full_name,
            district_id=inspector.district_id,
            status="Scheduled",
            category="Insp Scheduled",
            schedule_date=day.isoformat(),
            schedule_start_time=start_time,
            schedule_end_time=end_time,
            schedule_start_ampm=_ampm(start_time),
            schedule_end_ampm=_ampm(end_time),
            request_comment=str(request_comment) if request_comment else None,
            requestor_name=str(requestor_name) if requestor_name else None,
            requestor_phone=str(requestor_phone) if requestor_phone else None,
            request_date=_iso(now),
            completed_date=None,
            completed_time=None,
            result_type=None,
            result_comment=None,
            major_violation=0,
            required_inspection="Y",
            latitude=float(latitude) if latitude is not None else (subject.latitude if subject else None),
            longitude=float(longitude) if longitude is not None else (subject.longitude if subject else None),
            surveyor_present=False,
        )
        self.config.inspections[inspection_id] = inspection
        complaint.case_stage = STAGE_INSPECTION_SCHEDULED
        complaint.updated_datetime = _iso(now)
        return {"result": [self._inspection_payload(inspection)], "status": 0}

    @tool
    def reschedule_inspection(
        self,
        inspection_id: Optional[str] = None,
        schedule_date: Optional[str] = None,
        schedule_start_time: Optional[str] = None,
        schedule_end_time: Optional[str] = None,
        inspector_id: Optional[str] = None,
        request_comment: Optional[str] = None,
    ) -> Union[dict, list]:
        """Move a booked site visit to a new compliant slot in one transaction.

        Args:
            inspection_id: Booked inspection to move.
            schedule_date: New date within the horizon.
            schedule_start_time: New start time.
            schedule_end_time: New end time.
            inspector_id: Optional new inspector.
            request_comment: Optional reschedule comment.

        Returns:
            The updated inspection under result, or an error envelope.
        """
        error, inspection_id = self._require("inspection_id", inspection_id)
        if error is not None:
            return error
        error, schedule_date = self._require("schedule_date", schedule_date)
        if error is not None:
            return error
        error, schedule_start_time = self._require("schedule_start_time", schedule_start_time)
        if error is not None:
            return error
        error, schedule_end_time = self._require("schedule_end_time", schedule_end_time)
        if error is not None:
            return error
        error, inspector_id = self._check("inspector_id", inspector_id)
        if error is not None:
            return error
        error, request_comment = self._check("request_comment", request_comment)
        if error is not None:
            return error
        inspection = self.config.inspections.get(str(inspection_id)) if inspection_id else None
        if inspection is None:
            return self._err(
                404, "INSPECTION_NOT_FOUND: inspection_id %s does not exist." % inspection_id
            )
        if inspection.status in FINISHED_INSPECTION_STATUSES:
            return self._err(
                409, "INSPECTION_FINISHED: inspection is already Completed or Canceled."
            )
        complaint = self.config.complaints.get(inspection.complaint_id)
        window = self._policy_window(complaint)
        policy = self._policy(window)
        tz = policy["tz"]
        now = self._now()
        if inspection.schedule_date and inspection.schedule_start_time:
            existing_start = datetime.combine(
                _parse_date(inspection.schedule_date),
                time.fromisoformat(inspection.schedule_start_time),
                tzinfo=tz,
            )
            if existing_start < now + timedelta(hours=policy["cutoff"]):
                return self._err(
                    400,
                    "SCHEDULE_CUTOFF_PASSED: the existing visit is inside the %d hour cut-off."
                    % policy["cutoff"],
                )
        try:
            day = _parse_date(schedule_date) if schedule_date else None
        except ValueError:
            return self._err(400, "INVALID_DATE_FORMAT: schedule_date must be an ISO 8601 date.")
        if day is None:
            return self._err(400, "MISSING_SCHEDULE_DATE: schedule_date is required.")
        start_time = _norm_time(schedule_start_time) if schedule_start_time else None
        if start_time is None:
            return self._err(400, "INVALID_START_TIME: schedule_start_time must be HH:MM or HH:MM:SS.")
        end_time = _norm_time(schedule_end_time) if schedule_end_time else None
        if end_time is None:
            return self._err(400, "INVALID_END_TIME: schedule_end_time must be HH:MM or HH:MM:SS.")
        slot_template = None
        for candidate_start, candidate_end in SLOT_TEMPLATES:
            if candidate_start == start_time:
                slot_template = (candidate_start, candidate_end)
                break
        if slot_template is None:
            return self._err(
                409, "SLOT_UNAVAILABLE: the requested start time is not an offered slot template."
            )
        if end_time != slot_template[1]:
            return self._err(
                400,
                "INVALID_END_TIME: schedule_end_time must match the offered slot end %s."
                % slot_template[1],
            )
        today = now.astimezone(tz).date()
        if day < today + timedelta(days=policy["min_out"]) or day > today + timedelta(days=policy["horizon"]):
            return self._err(
                400,
                "DATE_OUTSIDE_HORIZON: %s is outside the bookable window %s to %s."
                % (day.isoformat(), (today + timedelta(days=policy["min_out"])).isoformat(),
                   (today + timedelta(days=policy["horizon"])).isoformat()),
            )
        start_instant = datetime.combine(day, time.fromisoformat(start_time), tzinfo=tz)
        if start_instant < now + timedelta(hours=policy["cutoff"]):
            return self._err(
                400,
                "SCHEDULE_CUTOFF_PASSED: the visit must be at least %d hours ahead."
                % policy["cutoff"],
            )
        target_inspector = inspection.inspector_id
        if inspector_id:
            candidate = self.config.inspectors.get(str(inspector_id))
            if candidate is None or not candidate.active:
                return self._err(
                    400, "INSPECTOR_TYPE_MISMATCH: inspector %s is unknown or inactive." % inspector_id
                )
            if inspection.type not in candidate.inspection_types:
                return self._err(
                    400,
                    "INSPECTOR_TYPE_MISMATCH: inspector %s does not perform %s."
                    % (candidate.inspector_id, inspection.type),
                )
            target_inspector = candidate.inspector_id
        held = self._held_bookings(exclude_inspection=inspection.inspection_id)
        if (target_inspector, day.isoformat(), start_time) in held:
            return self._err(
                409, "SLOT_UNAVAILABLE: the requested replacement slot is not available."
            )
        if self._inspection_count(target_inspector, day.isoformat()) >= policy["capacity"] and (
            inspection.schedule_date != day.isoformat()
        ):
            return self._err(
                409, "SLOT_UNAVAILABLE: the inspector has reached the daily capacity."
            )
        inspection.inspector_id = target_inspector
        target = self.config.inspectors.get(target_inspector)
        if target is not None:
            inspection.inspector_full_name = target.full_name
            inspection.district_id = target.district_id
        inspection.schedule_date = day.isoformat()
        inspection.schedule_start_time = start_time
        inspection.schedule_end_time = end_time
        inspection.schedule_start_ampm = _ampm(start_time)
        inspection.schedule_end_ampm = _ampm(end_time)
        if request_comment:
            inspection.request_comment = str(request_comment)
        inspection.status = "Scheduled"
        inspection.category = "Insp Scheduled"
        if complaint is not None:
            complaint.case_stage = STAGE_INSPECTION_SCHEDULED
            complaint.updated_datetime = _iso(now)
        return {"result": [self._inspection_payload(inspection)], "status": 0}

    @tool
    def cancel_inspection(
        self, inspection_id: Optional[str] = None, reason: Optional[str] = None
    ) -> Union[dict, list]:
        """Cancel a booked site visit before the cut-off and free its slot.

        Args:
            inspection_id: Booked inspection to cancel.
            reason: Cancellation reason.

        Returns:
            The Accela-style multi-delete result, or an error envelope.
        """
        error, inspection_id = self._require("inspection_id", inspection_id)
        if error is not None:
            return error
        error, reason = self._require("reason", reason)
        if error is not None:
            return error
        inspection = self.config.inspections.get(str(inspection_id)) if inspection_id else None
        if inspection is None:
            return self._err(
                404, "INSPECTION_NOT_FOUND: inspection_id %s does not exist." % inspection_id
            )
        if inspection.status in FINISHED_INSPECTION_STATUSES:
            return self._err(
                409, "INSPECTION_FINISHED: inspection is already Completed or Canceled."
            )
        if not reason:
            return self._err(400, "MISSING_REASON: reason is required.")
        complaint = self.config.complaints.get(inspection.complaint_id)
        window = self._policy_window(complaint)
        policy = self._policy(window)
        tz = policy["tz"]
        now = self._now()
        if inspection.schedule_date and inspection.schedule_start_time:
            existing_start = datetime.combine(
                _parse_date(inspection.schedule_date),
                time.fromisoformat(inspection.schedule_start_time),
                tzinfo=tz,
            )
            if existing_start < now + timedelta(hours=policy["cutoff"]):
                return self._err(
                    400,
                    "SCHEDULE_CUTOFF_PASSED: cancellation is not permitted inside the schedule cut-off window.",
                )
        inspection.status = "Canceled"
        if complaint is not None:
            complaint.case_stage = STAGE_UNDER_REVIEW
            complaint.status_notes = str(reason)
            complaint.updated_datetime = _iso(now)
        return [
            {
                "code": 0,
                "id": inspection.inspection_id,
                "isSuccess": True,
                "message": "Inspection canceled and slot released.",
            }
        ]

    @tool
    def get_inspection(
        self, inspection_id: Optional[str] = None, complaint_id: Optional[str] = None
    ) -> Union[dict, list]:
        """Read one inspection, or list every visit recorded for a complaint.

        Args:
            inspection_id: Specific inspection to read.
            complaint_id: Complaint whose inspections should be listed.

        Returns:
            The inspection(s) under result, or an error envelope.
        """
        error, inspection_id = self._check("inspection_id", inspection_id)
        if error is not None:
            return error
        error, complaint_id = self._check("complaint_id", complaint_id)
        if error is not None:
            return error
        if not inspection_id and not complaint_id:
            return self._err(
                400, "INSPECTION_ID_OR_COMPLAINT_ID_REQUIRED: provide inspection_id or complaint_id."
            )
        if inspection_id:
            inspection = self.config.inspections.get(str(inspection_id))
            if inspection is None:
                return self._err(
                    404, "INSPECTION_NOT_FOUND: inspection_id %s does not exist." % inspection_id
                )
            return {"result": [self._inspection_payload(inspection)], "status": 0}
        complaint = self.config.complaints.get(str(complaint_id))
        if complaint is None:
            return self._err(
                404, "COMPLAINT_NOT_FOUND: complaint_id %s does not exist." % complaint_id
            )
        rows = [
            i
            for i in self.config.inspections.values()
            if i.complaint_id == complaint.complaint_id
        ]
        rows.sort(key=lambda i: (i.schedule_date or "", i.inspection_id))
        return {"result": [self._inspection_payload(i) for i in rows], "status": 0}

    @tool
    def record_inspection_result(
        self,
        inspection_id: Optional[str] = None,
        result_type: Optional[str] = None,
        result_comment: Optional[str] = None,
        completed_date: Optional[str] = None,
        completed_time: Optional[str] = None,
        major_violation: int = 0,
        surveyor_present: bool = False,
    ) -> Union[dict, list]:
        """Complete a scheduled inspection and propagate an adverse finding to a notice.

        Args:
            inspection_id: Scheduled inspection to complete.
            result_type: Approved, Denied, or Informational.
            result_comment: Inspector result comment; required with result_type.
            completed_date: Completion date, not future.
            completed_time: Optional completion time.
            major_violation: Non-negative violation count; default 0.
            surveyor_present: Whether a licensed surveyor attended; default false.

        Returns:
            The completed inspection under result with any generated notice id.
        """
        error, inspection_id = self._require("inspection_id", inspection_id)
        if error is not None:
            return error
        error, result_type = self._require("result_type", result_type)
        if error is not None:
            return error
        error, result_comment = self._require("result_comment", result_comment)
        if error is not None:
            return error
        error, completed_date = self._require("completed_date", completed_date)
        if error is not None:
            return error
        error, completed_time = self._check("completed_time", completed_time)
        if error is not None:
            return error
        error, major_violation = self._check("major_violation", major_violation, "int", min_value=0)
        if error is not None:
            return self._err(
                400, "INVALID_MAJOR_VIOLATION: major_violation must be a non-negative integer."
            )
        if major_violation is None:
            major_violation = 0
        error, surveyor_present = self._check("surveyor_present", surveyor_present, "bool")
        if error is not None:
            return error
        if surveyor_present is None:
            surveyor_present = False
        inspection = self.config.inspections.get(str(inspection_id)) if inspection_id else None
        if inspection is None:
            return self._err(
                404, "INSPECTION_NOT_FOUND: inspection_id %s does not exist." % inspection_id
            )
        if inspection.status in FINISHED_INSPECTION_STATUSES:
            return self._err(
                409, "INSPECTION_FINISHED: inspection is already Completed or Canceled."
            )
        if inspection.status not in ("Scheduled", "In Progress"):
            return self._err(
                400, "INSPECTION_NOT_SCHEDULED: only Scheduled or In Progress inspections may be completed."
            )
        if result_type not in ("Approved", "Denied", "Informational"):
            return self._err(
                400, "INVALID_RESULT_TYPE: result_type must be Approved, Denied, or Informational."
            )
        if not result_comment:
            return self._err(400, "MISSING_RESULT_COMMENT: result_comment is required.")
        if not completed_date:
            return self._err(400, "MISSING_COMPLETED_DATE: completed_date is required.")
        try:
            if len(str(completed_date).strip()) == 10:
                day = _parse_date(completed_date)
                completed_instant = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
            else:
                completed_instant = _parse_dt(completed_date)
                day = completed_instant.date()
        except ValueError:
            return self._err(
                400, "INVALID_DATE_FORMAT: completed_date must be an ISO 8601 date or datetime."
            )
        try:
            violation_count = int(major_violation)
        except (TypeError, ValueError):
            return self._err(400, "INVALID_MAJOR_VIOLATION: major_violation must be a non-negative integer.")
        if violation_count < 0:
            return self._err(400, "INVALID_MAJOR_VIOLATION: major_violation must be a non-negative integer.")
        normalized_time = _norm_time(completed_time) if completed_time else None
        if completed_time and normalized_time is None:
            return self._err(400, "INVALID_TIME: completed_time must be HH:MM or HH:MM:SS.")

        complaint = self.config.complaints.get(inspection.complaint_id)
        now = self._now()
        if completed_instant < now:
            current_time = now
        else:
            current_time = completed_instant

        inspection.status = "Completed"
        inspection.completed_date = (
            "%sT00:00:00Z" % day.isoformat()
            if len(str(completed_date).strip()) == 10
            else _iso(completed_instant)
        )
        inspection.completed_time = normalized_time or inspection.schedule_start_time or "12:00:00"
        inspection.result_type = result_type
        inspection.result_comment = str(result_comment)
        inspection.major_violation = violation_count
        inspection.surveyor_present = bool(surveyor_present)

        generated_notice_id = None
        if result_type == "Denied" and violation_count > 0 and complaint is not None:
            respondent = self.config.parcels.get(complaint.respondent_parcel_id)
            notice_number = "%d-%06d" % (day.year, self.config.notice_counter)
            notice_id = "NOV-%s" % notice_number
            self.config.notice_counter += 1
            related_permit = None
            for permit in sorted(self.config.permits.values(), key=lambda p: p.permit_id):
                if permit.parcel_id == complaint.respondent_parcel_id and permit.status == "issued":
                    related_permit = permit.permit_id
                    break
            status_notes = None
            if not surveyor_present:
                status_notes = "No licensed surveyor attended the site visit."
            notice = NoticeRecord(
                notice_id=notice_id,
                notice_number=notice_number,
                parcel_id=complaint.respondent_parcel_id,
                parcel_number=respondent.parcel_number if respondent else complaint.respondent_parcel_number,
                notice_type="NOTICE_OF_VIOLATION",
                issued_by="Code Enforcement Division",
                issued_date=day.isoformat(),
                violation_description=str(result_comment),
                code_section="LUC 14.32.040(B)",
                related_complaint_id=complaint.complaint_id,
                related_permit_id=related_permit,
                compliance_due_date=(day + timedelta(days=30)).isoformat(),
                served_method="certified_mail",
                status="issued",
                status_date=_iso(current_time),
                status_notes=status_notes,
                document_id=None,
                public_visible=True,
            )
            self.config.notices[notice_id] = notice
            generated_notice_id = notice_id
            inspection.generated_notice_id = notice_id
            complaint.case_stage = STAGE_NOTICE_ISSUED
            complaint.status_notes = (
                "Notice of violation %s issued following the site visit." % notice_id
            )
        elif complaint is not None:
            complaint.case_stage = STAGE_INSPECTION_COMPLETED
            complaint.status_notes = "Inspection completed with result %s." % result_type

        self.config.current_time = _iso(current_time)
        if complaint is not None:
            complaint.updated_datetime = self.config.current_time
        return {"result": [self._inspection_payload(inspection)], "status": 0}


TOOL_CLASS = MeridianCountyLandRecords

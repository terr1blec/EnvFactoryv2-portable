"""StudyDesk: engagement-manager desk of Tilden Survey for study case CVT-2026-07.

Owns the client and its contacts, numbered brief versions with the client's
editable-handover spec, and the deliverable register: it records the analysts'
workbook and deck version declarations, checks sheet names and order,
editability and slide positions, assembles numbered deliverables, records
delivery and the client's acceptance or revision request.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TIME_ZONE = "America/Los_Angeles"
LOCAL_OFFSET = timedelta(hours=-7)  # PDT on 2026-07-20

MEDIA_TYPES = {
    "XLSX": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "PPTX": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}

CONTACT_ROLES = ["PRIMARY_CONTACT", "DATA_OWNER", "EXECUTIVE_SPONSOR"]
DELIVERY_METHODS = ["EMAIL", "PORTAL_LINK", "SHARED_FOLDER"]
RESPONSE_TYPES = ["ACCEPTANCE", "REVISION_REQUEST"]
REQUEST_CATEGORIES = [
    "FIGURE_CORRECTION",
    "PRESENTATION_LAYOUT",
    "SHEET_OR_SLIDE_STRUCTURE",
    "ADDITIONAL_ANALYSIS",
    "SCOPE_CHANGE",
]
CASE_STATUSES = ["OPEN", "REVISION_REQUESTED", "ACCEPTED"]
DELIVERABLE_STATUSES = [
    "ASSEMBLED",
    "DELIVERED",
    "ACCEPTED",
    "REVISION_REQUESTED",
    "SUPERSEDED",
    "VOID",
]
DELIVERY_STATUSES = ["RECORDED", "VOID"]
CLIENT_RESPONSE_STATUSES = ["OPEN", "ADDRESSED", "WITHDRAWN", "VOID"]
SUPERSESSION_REASON_CODES = [
    "RESPONSE_SET_CORRECTION",
    "CLIENT_REVISION_REQUEST",
    "HANDOVER_SPEC_REISSUE",
    "ASSEMBLY_ERROR",
]
VOID_REASON_CODES = [
    "WRONG_RECIPIENT",
    "WRONG_DELIVERY_METHOD",
    "WRONG_DELIVERY_INSTANT",
    "RECORDED_IN_ERROR",
    "DUPLICATE",
    "WRONG_CASE",
]
HANDOVER_FINDING_CODES = [
    "SHEET_MISSING",
    "SHEET_EXTRA",
    "SHEET_ORDER_MISMATCH",
    "TABLE_NOT_EDITABLE",
    "SLIDE_COUNT_MISMATCH",
    "SLIDE_POSITION_MISMATCH",
    "SLIDE4_RANGE_UNBOUND",
    "DECK_WORKBOOK_VERSION_MISMATCH",
    "CURRENCY_CONTENT_PRESENT",
    "BASE_COUNT_MISSING",
    "RESULT_SET_CITATION_MISSING",
    "CITED_VERSION_NOT_NEWER",
]
CONTENT_KINDS = ["text", "table", "chart"]

REQUIRED_SHEETS = ["Zone Summary", "Q3 Frequency", "Q5 Ratings"]
REQUIRED_TABLES = [
    {"sheet_name": "Zone Summary", "table_name": "ZoneSummaryTable"},
    {"sheet_name": "Q3 Frequency", "table_name": "Q3FrequencyTable"},
    {"sheet_name": "Q5 Ratings", "table_name": "Q5RatingsTable"},
]
REQUIRED_SLIDES = [
    {
        "position": 1,
        "title": "Summer 2026 Rider Survey",
        "required_content": ["STUDY_TITLE", "CLIENT_NAME", "BRIEF_VERSION"],
        "required_bound_ranges": [],
    },
    {
        "position": 2,
        "title": "Objectives and Method",
        "required_content": ["OBJECTIVES", "METHOD"],
        "required_bound_ranges": [],
    },
    {
        "position": 3,
        "title": "Fieldwork and Response Disposition",
        "required_content": ["FIELDWORK_WINDOW", "USABLE_COUNT", "WITHDRAWN_COUNT"],
        "required_bound_ranges": [],
    },
    {
        "position": 4,
        "title": "Zone Headline and Zone Table",
        "required_content": ["ZONE_HEADLINE_FIGURE", "ZONE_TABLE"],
        "required_bound_ranges": ["ZoneHeadlineMean", "ZoneSummaryTable"],
    },
    {
        "position": 5,
        "title": "Q3 Frequency Findings",
        "required_content": ["Q3_FREQUENCY_TABLE"],
        "required_bound_ranges": [],
    },
    {
        "position": 6,
        "title": "Q5 Ratings and Recommendations",
        "required_content": ["Q5_RATING_TABLE", "RECOMMENDATIONS"],
        "required_bound_ranges": [],
    },
]
SITE_CODES = [f"S{i:02d}" for i in range(1, 13)]
ZONE_CODES = [
    {"code": "Z1", "label": "North"},
    {"code": "Z2", "label": "Central"},
    {"code": "Z3", "label": "South"},
]
QUESTION_CODES = [f"Q{i}" for i in range(1, 9)]

INVALID_SHEET_CHARS = set(':\\/?*[]')


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class ClientOrganization(BaseModel):
    client_reference: str = Field(description="Stable client identifier.")
    legal_name: str = Field(description="Registered client name.")
    short_name: str = Field(description="Short form used on workbook and deck.")
    sector: str = Field(description="Client sector.")
    city: str = Field(description="Client city.")
    region: str = Field(description="Client region.")
    country: str = Field(description="ISO 3166-1 alpha-2 country code.")
    default_time_zone: str = Field(description="IANA zone for client local dates.")
    status: Literal["ACTIVE", "SUPERSEDED", "ARCHIVED"] = Field(description="Client status.")


class ClientContact(BaseModel):
    contact_reference: str = Field(description="Contact identifier CON-000N.")
    client_reference: str = Field(description="Owning client.")
    name: str = Field(description="Person's full name.")
    role_code: Literal["PRIMARY_CONTACT", "DATA_OWNER", "EXECUTIVE_SPONSOR"] = Field(
        description="Closed contact role catalog."
    )
    email: str = Field(description="Contact e-mail.")
    phone: Optional[str] = Field(default=None, description="Optional telephone number.")
    status: Literal["ACTIVE", "SUPERSEDED", "INACTIVE"] = Field(description="Contact status.")
    superseded_by_contact_reference: Optional[str] = Field(
        default=None, description="Replacement contact that retired this one."
    )
    change_reason: Optional[str] = Field(default=None, description="Why this contact was retired.")
    created_at: str = Field(description="UTC instant the contact record was created.")


class StudyCase(BaseModel):
    case_reference: str = Field(description="Study case identifier.")
    client_reference: str = Field(description="Client of record.")
    study_title: str = Field(description="Study title.")
    status: Literal["OPEN", "REVISION_REQUESTED", "ACCEPTED"] = Field(description="Case status.")
    current_brief_version: int = Field(description="Highest issued brief version.")
    opened_at: str = Field(description="UTC instant the case was opened.")


class ZoneScopeEntry(BaseModel):
    code: str = Field(description="Zone code Z1, Z2 or Z3.")
    label: str = Field(description="Zone label.")


class RatingScale(BaseModel):
    min: int = Field(description="Lowest rating value.")
    max: int = Field(description="Highest rating value.")
    integer: bool = Field(description="Whether ratings are integers.")


class RequiredTable(BaseModel):
    sheet_name: str = Field(description="Sheet carrying the table.")
    table_name: str = Field(description="Named table or range on that sheet.")
    editable: bool = Field(default=True, description="Whether the table must stay editable.")


class WorkbookSpec(BaseModel):
    format: Literal["XLSX"] = Field(description="Workbook format.")
    media_type: str = Field(description="OOXML media type.")
    sheets: List[str] = Field(description="Ordered required sheet names.")
    required_tables: List[RequiredTable] = Field(description="Per-sheet required tables.")


class DeckSlideSpec(BaseModel):
    position: int = Field(description="Slide position, 1-based.")
    title: str = Field(description="Required slide title.")
    required_content: List[str] = Field(description="Required slide content keys.")
    required_bound_ranges: List[str] = Field(description="Named workbook ranges the slide must bind.")
    must_bind_cited_workbook: bool = Field(
        default=False, description="Whether the slide must bind the cited workbook version."
    )


class DeckSpec(BaseModel):
    format: Literal["PPTX"] = Field(description="Deck format.")
    media_type: str = Field(description="OOXML media type.")
    slide_count: int = Field(description="Required slide count.")
    slides: List[DeckSlideSpec] = Field(description="Ordered required slide positions.")


class EditableHandoverSpec(BaseModel):
    workbook: WorkbookSpec = Field(description="Workbook handover requirements.")
    deck: DeckSpec = Field(description="Deck handover requirements.")


class BriefVersion(BaseModel):
    case_reference: str = Field(description="Case the brief belongs to.")
    version: int = Field(description="Brief version number.")
    issued_on: str = Field(description="Local calendar date the version was issued.")
    change_reason: str = Field(description="What moved relative to the superseded version.")
    supersedes_version: Optional[int] = Field(default=None, description="Replaced brief version.")
    client_request_reference: Optional[str] = Field(
        default=None, description="Client response that prompted the amendment."
    )
    fieldwork_window_start: str = Field(description="First fieldwork date.")
    fieldwork_window_end: str = Field(description="Last fieldwork date.")
    question_scope: List[str] = Field(description="Ordered question codes.")
    site_scope: List[str] = Field(description="Ordered site codes.")
    zone_scope: List[ZoneScopeEntry] = Field(description="Ordered zone scope.")
    rating_scale: RatingScale = Field(description="The only rating scale used downstream.")
    output_content_rule: str = Field(description="Client-facing content rule.")
    recipient_contact_reference: str = Field(description="Active contact receiving the deliverable.")
    deliverable_due_date: str = Field(description="Local calendar due date.")
    editable_handover_spec: EditableHandoverSpec = Field(description="Editable handover spec.")


class ResultSetCitation(BaseModel):
    result_set_reference: str = Field(description="Cited result set reference.")
    label: str = Field(description="Group label the figure belongs to.")
    base_count: Optional[int] = Field(default=None, description="Base count behind the figure.")
    includes_percentages: bool = Field(default=False, description="Whether percentages are shown.")


class SheetDetail(BaseModel):
    sheet_name: str = Field(description="Declared sheet name.")
    table_or_range_name: str = Field(description="Named table or range on the sheet.")
    editable: bool = Field(description="Whether the table stays editable.")
    result_set_citations: List[ResultSetCitation] = Field(
        default_factory=list, description="Result sets this sheet cites."
    )


class WorkbookVersionCitation(BaseModel):
    workbook_version_reference: str = Field(description="Analyst's workbook version reference.")
    version_number: int = Field(description="Analyst's workbook version number.")
    case_reference: str = Field(description="Case the citation belongs to.")
    sheet_names_in_order: List[str] = Field(description="Declared sheet names in order.")
    sheet_details: List[SheetDetail] = Field(description="One entry per declared sheet.")
    file_checksum: Optional[str] = Field(default=None, description="Optional file checksum.")
    checksum_algorithm: Optional[str] = Field(default=None, description="Checksum algorithm.")
    declares_currency_amounts: bool = Field(
        default=False, description="Whether currency or amount content is declared."
    )
    supersedes_workbook_version_reference: Optional[str] = Field(
        default=None, description="Earlier workbook version this one replaces."
    )
    recorded_at: str = Field(description="UTC instant the citation was recorded.")


class SlideDeclaration(BaseModel):
    position: int = Field(description="Declared slide position.")
    title: str = Field(description="Declared slide title.")
    editable: bool = Field(description="Whether slide content stays editable.")
    content_kind: Literal["text", "table", "chart"] = Field(description="Declared content kind.")
    content_keys: List[str] = Field(default_factory=list, description="Declared content keys.")
    bound_workbook_version_reference: Optional[str] = Field(
        default=None, description="Workbook version this slide binds."
    )
    bound_range_names: List[str] = Field(default_factory=list, description="Named ranges bound.")


class DeckVersionCitation(BaseModel):
    deck_version_reference: str = Field(description="Analyst's deck version reference.")
    version_number: int = Field(description="Analyst's deck version number.")
    case_reference: str = Field(description="Case the citation belongs to.")
    bound_workbook_version_reference: str = Field(description="Workbook version the deck binds.")
    slide_count: int = Field(description="Declared slide count.")
    slides: List[SlideDeclaration] = Field(description="Ordered slide declarations.")
    result_set_citations: List[ResultSetCitation] = Field(description="Result sets the deck cites.")
    declares_currency_amounts: bool = Field(
        default=False, description="Whether currency or amount content is declared."
    )
    supersedes_deck_version_reference: Optional[str] = Field(
        default=None, description="Earlier deck version this one replaces."
    )
    recorded_at: str = Field(description="UTC instant the citation was recorded.")


class HandoverFinding(BaseModel):
    code: str = Field(description="Coded handover finding.")
    spec_element: str = Field(description="Spec element the finding names.")
    detail: str = Field(description="Human-readable detail.")


class DeliverableVersion(BaseModel):
    deliverable_reference: str = Field(description="Deliverable identifier.")
    case_reference: str = Field(description="Case the deliverable belongs to.")
    version_number: int = Field(description="Deliverable version number in assembly order.")
    status: Literal[
        "ASSEMBLED",
        "DELIVERED",
        "ACCEPTED",
        "REVISION_REQUESTED",
        "SUPERSEDED",
        "VOID",
    ] = Field(description="Deliverable status.")
    brief_version: int = Field(description="Brief version in force at assembly.")
    workbook_version_reference: str = Field(description="Frozen workbook citation reference.")
    workbook_version_number: int = Field(description="Workbook version number as cited.")
    deck_version_reference: str = Field(description="Frozen deck citation reference.")
    deck_version_number: int = Field(description="Deck version number as cited.")
    handover_check_findings: List[HandoverFinding] = Field(
        default_factory=list, description="Findings produced at assembly."
    )
    verified_spec_elements: List[str] = Field(
        default_factory=list, description="Spec elements the assembly check verified."
    )
    due_date: str = Field(description="Deliverable due date from the brief.")
    assembled_at: str = Field(description="UTC instant of assembly.")
    assembled_at_local: str = Field(description="Assembly instant in local time.")
    supersedes_version_number: Optional[int] = Field(
        default=None, description="Deliverable version this one replaces."
    )
    supersession_reason_code: Optional[str] = Field(
        default=None, description="Coded supersession reason."
    )
    supersession_note: Optional[str] = Field(default=None, description="Stated supersession detail.")
    client_request_reference: Optional[str] = Field(
        default=None, description="Client response this version answers."
    )
    superseded_by_version_number: Optional[int] = Field(
        default=None, description="Version that superseded this one."
    )
    superseded_at: Optional[str] = Field(default=None, description="UTC instant superseded.")
    void_reason_code: Optional[str] = Field(default=None, description="Coded void reason.")
    void_note: Optional[str] = Field(default=None, description="Stated void detail.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant of the void.")


class DeliveryRecord(BaseModel):
    delivery_reference: str = Field(description="Delivery identifier.")
    case_reference: str = Field(description="Case the delivery belongs to.")
    deliverable_version_reference: str = Field(description="Exact deliverable version handed over.")
    deliverable_version_number: int = Field(description="Version number of the deliverable.")
    recipient_contact_reference: str = Field(description="Contact who received the deliverable.")
    recipient_name: str = Field(description="Recipient name snapshotted at delivery time.")
    recipient_email: str = Field(description="Recipient e-mail snapshotted at delivery time.")
    method_code: Literal["EMAIL", "PORTAL_LINK", "SHARED_FOLDER"] = Field(
        description="Closed delivery method catalog."
    )
    delivered_at: str = Field(description="UTC instant the handover happened.")
    delivered_at_local: str = Field(description="That instant in local time.")
    delivered_late: bool = Field(description="Whether the local delivery date is after the due date.")
    note: Optional[str] = Field(default=None, description="Optional handover note.")
    status: Literal["RECORDED", "VOID"] = Field(description="Delivery status.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant of the void.")
    void_reason_code: Optional[str] = Field(default=None, description="Coded void reason.")
    void_note: Optional[str] = Field(default=None, description="Stated void detail.")


class ClientResponse(BaseModel):
    response_reference: str = Field(description="Response identifier CR-000N.")
    case_reference: str = Field(description="Case the reply concerns.")
    deliverable_version_reference: str = Field(description="Delivered version the reply names.")
    deliverable_version_number: int = Field(description="Version number of the deliverable.")
    response_type: Literal["ACCEPTANCE", "REVISION_REQUEST"] = Field(description="Reply type.")
    stated_by_contact_reference: str = Field(description="Contact whose written reply this is.")
    stated_by_name: str = Field(description="That contact's name at recording time.")
    stated_at: str = Field(description="UTC instant the contact stated the reply.")
    stated_at_local: str = Field(description="That instant in local time.")
    received_at: str = Field(description="UTC instant the manager recorded the reply.")
    request_category: Optional[str] = Field(
        default=None, description="Revision request category; null for acceptance."
    )
    reason_text: Optional[str] = Field(default=None, description="The contact's stated reason.")
    affected_area: Optional[str] = Field(default=None, description="What the request touches.")
    status: Literal["OPEN", "ADDRESSED", "WITHDRAWN", "VOID"] = Field(
        description="Response status."
    )
    addressed_by_deliverable_version_reference: Optional[str] = Field(
        default=None, description="Superseding deliverable that answers this request."
    )
    resolution_reason: Optional[str] = Field(default=None, description="How it was resolved.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant of the void.")
    void_reason_code: Optional[str] = Field(default=None, description="Coded void reason.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T16:00:00+00:00", description="Desk clock, UTC.")
    contact_seq: int = Field(default=0, description="Contact reference counter.")
    delivery_seq: int = Field(default=0, description="Delivery reference counter.")
    response_seq: int = Field(default=0, description="Client response reference counter.")
    clients: Dict[str, ClientOrganization] = Field(
        default_factory=lambda: dict(_opening_world()["clients"]),  # type: ignore[arg-type]
        description="Client organizations by reference.",
    )
    contacts: Dict[str, ClientContact] = Field(
        default_factory=lambda: dict(_opening_world()["contacts"]),  # type: ignore[arg-type]
        description="Client contacts by reference.",
    )
    study_cases: Dict[str, StudyCase] = Field(
        default_factory=lambda: dict(_opening_world()["study_cases"]),  # type: ignore[arg-type]
        description="Study cases by case reference.",
    )
    brief_versions: Dict[str, BriefVersion] = Field(
        default_factory=lambda: dict(_opening_world()["brief_versions"]),  # type: ignore[arg-type]
        description="Brief versions keyed by 'case|version'.",
    )
    workbook_citations: Dict[str, WorkbookVersionCitation] = Field(
        default_factory=dict, description="Workbook citations by workbook version reference."
    )
    deck_citations: Dict[str, DeckVersionCitation] = Field(
        default_factory=dict, description="Deck citations by deck version reference."
    )
    deliverables: Dict[str, DeliverableVersion] = Field(
        default_factory=dict, description="Deliverable versions by deliverable reference."
    )
    deliveries: Dict[str, DeliveryRecord] = Field(
        default_factory=dict, description="Delivery records by delivery reference."
    )
    client_responses: Dict[str, ClientResponse] = Field(
        default_factory=dict, description="Client responses by response reference."
    )


# ---------------------------------------------------------------------------
# Opening world
# ---------------------------------------------------------------------------


def _brief_spec(sheets: List[str], tables: List[RequiredTable], slide_count: int,
                slides: List[DeckSlideSpec]) -> EditableHandoverSpec:
    return EditableHandoverSpec(
        workbook=WorkbookSpec(
            format="XLSX",
            media_type=MEDIA_TYPES["XLSX"],
            sheets=list(sheets),
            required_tables=tables,
        ),
        deck=DeckSpec(
            format="PPTX",
            media_type=MEDIA_TYPES["PPTX"],
            slide_count=slide_count,
            slides=slides,
        ),
    )


def _slide_specs(positions: List[Dict[str, object]]) -> List[DeckSlideSpec]:
    out: List[DeckSlideSpec] = []
    for entry in positions:
        out.append(
            DeckSlideSpec(
                position=int(entry["position"]),
                title=str(entry["title"]),
                required_content=list(entry["required_content"]),  # type: ignore[arg-type]
                required_bound_ranges=list(entry["required_bound_ranges"]),  # type: ignore[arg-type]
                must_bind_cited_workbook=int(entry["position"]) == 4,
            )
        )
    return out


def _opening_briefs() -> Dict[str, BriefVersion]:
    v1_sheets = ["Zone Summary", "Q5 Ratings", "Q3 Frequency"]
    v1_tables = [
        RequiredTable(sheet_name="Zone Summary", table_name="ZoneSummaryTable"),
        RequiredTable(sheet_name="Q5 Ratings", table_name="Q5RatingsTable"),
        RequiredTable(sheet_name="Q3 Frequency", table_name="Q3FrequencyTable"),
    ]
    v1_slides = [
        {"position": 1, "title": "Summer 2026 Rider Survey",
         "required_content": ["STUDY_TITLE", "CLIENT_NAME", "BRIEF_VERSION"],
         "required_bound_ranges": []},
        {"position": 2, "title": "Objectives and Method",
         "required_content": ["OBJECTIVES", "METHOD"], "required_bound_ranges": []},
        {"position": 3, "title": "Fieldwork and Response Disposition",
         "required_content": ["FIELDWORK_WINDOW", "USABLE_COUNT", "WITHDRAWN_COUNT"],
         "required_bound_ranges": []},
        {"position": 4, "title": "Zone Headline and Zone Table",
         "required_content": ["ZONE_HEADLINE_FIGURE", "ZONE_TABLE"],
         "required_bound_ranges": ["ZoneHeadlineMean", "ZoneSummaryTable"]},
        {"position": 5, "title": "Q5 Ratings and Recommendations",
         "required_content": ["Q5_RATING_TABLE", "RECOMMENDATIONS"],
         "required_bound_ranges": []},
        {"position": 6, "title": "Q3 Frequency Findings",
         "required_content": ["Q3_FREQUENCY_TABLE"], "required_bound_ranges": []},
    ]
    zones = [ZoneScopeEntry(code=z["code"], label=z["label"]) for z in ZONE_CODES]
    scale = RatingScale(min=1, max=5, integer=True)
    rule = "Counts, percentages and 1-5 rating means only; no currency amounts."
    v1 = BriefVersion(
        case_reference="CVT-2026-07",
        version=1,
        issued_on="2026-06-24",
        change_reason="Initial brief issued when the case was opened.",
        supersedes_version=None,
        client_request_reference=None,
        fieldwork_window_start="2026-06-29",
        fieldwork_window_end="2026-07-10",
        question_scope=list(QUESTION_CODES),
        site_scope=list(SITE_CODES),
        zone_scope=zones,
        rating_scale=scale,
        output_content_rule=rule,
        recipient_contact_reference="CON-0001",
        deliverable_due_date="2026-07-15",
        editable_handover_spec=_brief_spec(v1_sheets, v1_tables, 6, _slide_specs(v1_slides)),
    )
    v2_tables = [RequiredTable(**t) for t in REQUIRED_TABLES]
    v2 = BriefVersion(
        case_reference="CVT-2026-07",
        version=2,
        issued_on="2026-07-02",
        change_reason=(
            "Client moved the fieldwork window one week later and fixed the workbook sheet "
            "order and six-slide deck order."
        ),
        supersedes_version=1,
        client_request_reference=None,
        fieldwork_window_start="2026-07-06",
        fieldwork_window_end="2026-07-17",
        question_scope=list(QUESTION_CODES),
        site_scope=list(SITE_CODES),
        zone_scope=zones,
        rating_scale=scale,
        output_content_rule=rule,
        recipient_contact_reference="CON-0001",
        deliverable_due_date="2026-07-22",
        editable_handover_spec=_brief_spec(REQUIRED_SHEETS, v2_tables, 6, _slide_specs(REQUIRED_SLIDES)),
    )
    return {"CVT-2026-07|1": v1, "CVT-2026-07|2": v2}


def _opening_world() -> Dict[str, object]:
    client = ClientOrganization(
        client_reference="CLI-CVT",
        legal_name="Crescent Valley Transit",
        short_name="CVT",
        sector="public transit authority",
        city="Corvallis",
        region="Oregon",
        country="US",
        default_time_zone=TIME_ZONE,
        status="ACTIVE",
    )
    contact = ClientContact(
        contact_reference="CON-0001",
        client_reference="CLI-CVT",
        name="Marisol Vega",
        role_code="PRIMARY_CONTACT",
        email="m.vega@crescentvalleytransit.org",
        phone="+1-541-555-0148",
        status="ACTIVE",
        created_at="2026-06-20T17:20:00Z",
    )
    case = StudyCase(
        case_reference="CVT-2026-07",
        client_reference="CLI-CVT",
        study_title="Summer 2026 Rider Survey",
        status="OPEN",
        current_brief_version=2,
        opened_at="2026-06-24T18:05:00Z",
    )
    return {
        "current_time": "2026-07-20T16:00:00+00:00",
        "contact_seq": 1,
        "clients": {"CLI-CVT": client},
        "contacts": {"CON-0001": contact},
        "study_cases": {"CVT-2026-07": case},
        "brief_versions": _opening_briefs(),
    }


AUTHORING_POLICY = {
    "seed": [
        "/clients",
        "/contacts",
        "/study_cases",
        "/brief_versions",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/workbook_citations",
        "/deck_citations",
        "/deliverables",
        "/deliveries",
        "/client_responses",
        "/contact_seq",
        "/delivery_seq",
        "/response_seq",
    ],
    "collections": {
        "/clients": {"key": "client_reference"},
        "/contacts": {"key": "contact_reference", "counter": "/contact_seq"},
        "/study_cases": {"key": "case_reference"},
        "/deliveries": {"key": "delivery_reference", "counter": "/delivery_seq"},
        "/client_responses": {"key": "response_reference", "counter": "/response_seq"},
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now(config: MainModel) -> datetime:
    return datetime.fromisoformat(config.current_time)


def _local(dt: datetime) -> datetime:
    return dt.astimezone(timezone(LOCAL_OFFSET))


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _iso_local(dt: datetime) -> str:
    return _local(dt).isoformat()


def _parse_instant(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_date(value: str) -> date:
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError(f"'{value}' is not a zero-padded YYYY-MM-DD date.")
    return parsed


def _err(code: str, message: str, field: Optional[str] = None) -> Dict[str, object]:
    error: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _sheet_name_ok(name: str) -> bool:
    return 1 <= len(name) <= 31 and not (set(name) & INVALID_SHEET_CHARS)


def _brief_key(case_reference: str, version: int) -> str:
    return f"{case_reference}|{version}"


def _contact_out(c: ClientContact) -> Dict[str, object]:
    return {
        "contact_reference": c.contact_reference,
        "client_reference": c.client_reference,
        "name": c.name,
        "role_code": c.role_code,
        "email": c.email,
        "phone": c.phone,
        "status": c.status,
        "superseded_by_contact_reference": c.superseded_by_contact_reference,
        "change_reason": c.change_reason,
        "created_at": c.created_at,
    }


def _client_out(client: ClientOrganization, contacts: List[ClientContact]) -> Dict[str, object]:
    return {
        "client_reference": client.client_reference,
        "legal_name": client.legal_name,
        "short_name": client.short_name,
        "sector": client.sector,
        "city": client.city,
        "region": client.region,
        "country": client.country,
        "default_time_zone": client.default_time_zone,
        "status": client.status,
        "contacts": [_contact_out(c) for c in contacts],
    }


def _spec_out(spec: EditableHandoverSpec) -> Dict[str, object]:
    return {
        "workbook": {
            "format": spec.workbook.format,
            "media_type": spec.workbook.media_type,
            "sheets": list(spec.workbook.sheets),
            "required_tables": [
                {"sheet_name": t.sheet_name, "table_name": t.table_name, "editable": t.editable}
                for t in spec.workbook.required_tables
            ],
        },
        "deck": {
            "format": spec.deck.format,
            "media_type": spec.deck.media_type,
            "slide_count": spec.deck.slide_count,
            "slides": [
                {
                    "position": s.position,
                    "title": s.title,
                    "required_content": list(s.required_content),
                    "required_bound_ranges": list(s.required_bound_ranges),
                    "must_bind_cited_workbook": s.must_bind_cited_workbook,
                }
                for s in spec.deck.slides
            ],
        },
    }


def _brief_out(brief: BriefVersion, is_current: bool) -> Dict[str, object]:
    return {
        "case_reference": brief.case_reference,
        "version": brief.version,
        "issued_on": brief.issued_on,
        "change_reason": brief.change_reason,
        "supersedes_version": brief.supersedes_version,
        "client_request_reference": brief.client_request_reference,
        "fieldwork_window_start": brief.fieldwork_window_start,
        "fieldwork_window_end": brief.fieldwork_window_end,
        "question_scope": list(brief.question_scope),
        "site_scope": list(brief.site_scope),
        "zone_scope": [{"code": z.code, "label": z.label} for z in brief.zone_scope],
        "rating_scale": {
            "min": brief.rating_scale.min,
            "max": brief.rating_scale.max,
            "integer": brief.rating_scale.integer,
        },
        "output_content_rule": brief.output_content_rule,
        "recipient_contact_reference": brief.recipient_contact_reference,
        "deliverable_due_date": brief.deliverable_due_date,
        "is_current": is_current,
        "editable_handover_spec": _spec_out(brief.editable_handover_spec),
    }


def _citation_out(c: ResultSetCitation) -> Dict[str, object]:
    return {
        "result_set_reference": c.result_set_reference,
        "label": c.label,
        "base_count": c.base_count,
        "includes_percentages": c.includes_percentages,
    }


def _workbook_out(w: WorkbookVersionCitation, has_newer: bool) -> Dict[str, object]:
    return {
        "workbook_version_reference": w.workbook_version_reference,
        "version_number": w.version_number,
        "case_reference": w.case_reference,
        "sheet_names_in_order": list(w.sheet_names_in_order),
        "sheet_details": [
            {
                "sheet_name": d.sheet_name,
                "table_or_range_name": d.table_or_range_name,
                "editable": d.editable,
                "result_set_citations": [_citation_out(x) for x in d.result_set_citations],
            }
            for d in w.sheet_details
        ],
        "file_checksum": w.file_checksum,
        "checksum_algorithm": w.checksum_algorithm,
        "declares_currency_amounts": w.declares_currency_amounts,
        "supersedes_workbook_version_reference": w.supersedes_workbook_version_reference,
        "has_newer_version": has_newer,
        "recorded_at": w.recorded_at,
    }


def _slide_out(s: SlideDeclaration) -> Dict[str, object]:
    return {
        "position": s.position,
        "title": s.title,
        "editable": s.editable,
        "content_kind": s.content_kind,
        "content_keys": list(s.content_keys),
        "bound_workbook_version_reference": s.bound_workbook_version_reference,
        "bound_range_names": list(s.bound_range_names),
    }


def _deck_out(d: DeckVersionCitation, has_newer: bool) -> Dict[str, object]:
    return {
        "deck_version_reference": d.deck_version_reference,
        "version_number": d.version_number,
        "case_reference": d.case_reference,
        "bound_workbook_version_reference": d.bound_workbook_version_reference,
        "slide_count": d.slide_count,
        "slides": [_slide_out(s) for s in d.slides],
        "result_set_citations": [_citation_out(x) for x in d.result_set_citations],
        "declares_currency_amounts": d.declares_currency_amounts,
        "supersedes_deck_version_reference": d.supersedes_deck_version_reference,
        "has_newer_version": has_newer,
        "recorded_at": d.recorded_at,
    }


def _delivery_out(d: DeliveryRecord) -> Dict[str, object]:
    return {
        "delivery_reference": d.delivery_reference,
        "case_reference": d.case_reference,
        "deliverable_version_reference": d.deliverable_version_reference,
        "deliverable_version_number": d.deliverable_version_number,
        "recipient_contact_reference": d.recipient_contact_reference,
        "recipient_name": d.recipient_name,
        "recipient_email": d.recipient_email,
        "method_code": d.method_code,
        "delivered_at": d.delivered_at,
        "delivered_at_local": d.delivered_at_local,
        "delivered_late": d.delivered_late,
        "note": d.note,
        "status": d.status,
        "voided_at": d.voided_at,
        "void_reason_code": d.void_reason_code,
        "void_note": d.void_note,
    }


def _response_out(r: ClientResponse) -> Dict[str, object]:
    return {
        "response_reference": r.response_reference,
        "case_reference": r.case_reference,
        "deliverable_version_reference": r.deliverable_version_reference,
        "deliverable_version_number": r.deliverable_version_number,
        "response_type": r.response_type,
        "stated_by_contact_reference": r.stated_by_contact_reference,
        "stated_by_name": r.stated_by_name,
        "stated_at": r.stated_at,
        "stated_at_local": r.stated_at_local,
        "received_at": r.received_at,
        "request_category": r.request_category,
        "reason_text": r.reason_text,
        "affected_area": r.affected_area,
        "status": r.status,
        "addressed_by_deliverable_version_reference": r.addressed_by_deliverable_version_reference,
        "resolution_reason": r.resolution_reason,
        "voided_at": r.voided_at,
        "void_reason_code": r.void_reason_code,
    }


def _deliverable_out(d: DeliverableVersion, is_latest: bool) -> Dict[str, object]:
    return {
        "deliverable_reference": d.deliverable_reference,
        "case_reference": d.case_reference,
        "version_number": d.version_number,
        "status": d.status,
        "brief_version": d.brief_version,
        "workbook_version_reference": d.workbook_version_reference,
        "workbook_version_number": d.workbook_version_number,
        "deck_version_reference": d.deck_version_reference,
        "deck_version_number": d.deck_version_number,
        "handover_check_findings": [
            {"code": f.code, "spec_element": f.spec_element, "detail": f.detail}
            for f in d.handover_check_findings
        ],
        "verified_spec_elements": list(d.verified_spec_elements),
        "due_date": d.due_date,
        "assembled_at": d.assembled_at,
        "assembled_at_local": d.assembled_at_local,
        "supersedes_version_number": d.supersedes_version_number,
        "supersession_reason_code": d.supersession_reason_code,
        "supersession_note": d.supersession_note,
        "client_request_reference": d.client_request_reference,
        "superseded_by_version_number": d.superseded_by_version_number,
        "superseded_at": d.superseded_at,
        "void_reason_code": d.void_reason_code,
        "void_note": d.void_note,
        "voided_at": d.voided_at,
        "is_latest_version": is_latest,
    }


# ---------------------------------------------------------------------------
# Tool payload aliases
# ---------------------------------------------------------------------------

CitationPayload = Dict[str, Union[str, int, bool, None]]
SheetPayload = Dict[str, Union[str, bool, List[CitationPayload]]]
SlidePayload = Dict[str, Union[str, int, bool, List[str]]]


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class StudyDesk:
    """Engagement-manager desk for study case CVT-2026-07."""

    def __init__(self, config: dict):
        base = _opening_world()
        supplied = dict(config or {})
        base.update(supplied)
        self.config = MainModel(**base)

    # -- helpers ---------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _today_local(self) -> date:
        return _local(self._now()).date()

    def _case(self, case_reference: str) -> Optional[StudyCase]:
        return self.config.study_cases.get(case_reference)

    def _brief(self, case_reference: str, version: int) -> Optional[BriefVersion]:
        return self.config.brief_versions.get(_brief_key(case_reference, version))

    def _current_brief(self, case: StudyCase) -> BriefVersion:
        return self._brief(case.case_reference, case.current_brief_version)  # type: ignore[return-value]

    def _issued_versions(self, case_reference: str) -> List[int]:
        return sorted(
            b.version
            for b in self.config.brief_versions.values()
            if b.case_reference == case_reference
        )

    def _active_contact(self, client_reference: str, contact_reference: str):
        contact = self.config.contacts.get(contact_reference)
        if contact is None or contact.client_reference != client_reference:
            return None
        if contact.status != "ACTIVE":
            return None
        return contact

    def _workbook(self, case_reference: str, ref: str):
        wb = self.config.workbook_citations.get(ref)
        if wb is None or wb.case_reference != case_reference:
            return None
        return wb

    def _deck(self, case_reference: str, ref: str):
        deck = self.config.deck_citations.get(ref)
        if deck is None or deck.case_reference != case_reference:
            return None
        return deck

    def _deliverables_of(self, case_reference: str) -> List[DeliverableVersion]:
        rows = [d for d in self.config.deliverables.values() if d.case_reference == case_reference]
        return sorted(rows, key=lambda d: d.version_number)

    def _deliverable_by_number(self, case_reference: str, number: int):
        for d in self.config.deliverables.values():
            if d.case_reference == case_reference and d.version_number == number:
                return d
        return None

    def _latest_deliverable(self, case_reference: str) -> Optional[DeliverableVersion]:
        rows = self._deliverables_of(case_reference)
        return rows[-1] if rows else None

    def _live_deliveries(self, deliverable_reference: str) -> List[DeliveryRecord]:
        rows = [
            d
            for d in self.config.deliveries.values()
            if d.deliverable_version_reference == deliverable_reference and d.status == "RECORDED"
        ]
        return sorted(rows, key=lambda d: d.delivery_reference)

    def _live_responses(self, deliverable_reference: str) -> List[ClientResponse]:
        rows = [
            r
            for r in self.config.client_responses.values()
            if r.deliverable_version_reference == deliverable_reference
            and r.status in ("OPEN", "ADDRESSED")
        ]
        return sorted(rows, key=lambda r: r.response_reference)

    @staticmethod
    def _is_int(value: object) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)

    # -- handover check --------------------------------------------------

    def _run_check(self, case: StudyCase, wb: WorkbookVersionCitation, deck: DeckVersionCitation):
        brief = self._current_brief(case)
        spec = brief.editable_handover_spec
        findings: List[HandoverFinding] = []
        passed: List[str] = []

        required_sheets = list(spec.workbook.sheets)
        declared_sheets = list(wb.sheet_names_in_order)
        sheets_ok = True
        for name in required_sheets:
            if name not in declared_sheets:
                findings.append(
                    HandoverFinding(
                        code="SHEET_MISSING",
                        spec_element="workbook.sheets",
                        detail=f"Required sheet '{name}' is missing from workbook {wb.workbook_version_reference}.",
                    )
                )
                sheets_ok = False
        for name in declared_sheets:
            if name not in required_sheets:
                findings.append(
                    HandoverFinding(
                        code="SHEET_EXTRA",
                        spec_element="workbook.sheets",
                        detail=f"Workbook {wb.workbook_version_reference} declares extra sheet '{name}'.",
                    )
                )
                sheets_ok = False
        if sheets_ok and declared_sheets != required_sheets:
            findings.append(
                HandoverFinding(
                    code="SHEET_ORDER_MISMATCH",
                    spec_element="workbook.sheets",
                    detail=(
                        f"Workbook {wb.workbook_version_reference} declares sheets "
                        f"{declared_sheets} but the brief requires {required_sheets}."
                    ),
                )
            )
            sheets_ok = False
        if sheets_ok:
            passed.append("workbook.sheets")

        details = {d.sheet_name: d for d in wb.sheet_details}
        tables_ok = True
        for table in spec.workbook.required_tables:
            detail = details.get(table.sheet_name)
            if detail is None:
                findings.append(
                    HandoverFinding(
                        code="TABLE_NOT_EDITABLE",
                        spec_element="workbook.required_tables",
                        detail=(
                            f"Sheet '{table.sheet_name}' declares no table entry for "
                            f"'{table.table_name}'."
                        ),
                    )
                )
                tables_ok = False
                continue
            if detail.table_or_range_name != table.table_name:
                findings.append(
                    HandoverFinding(
                        code="TABLE_NOT_EDITABLE",
                        spec_element="workbook.required_tables",
                        detail=(
                            f"Sheet '{table.sheet_name}' declares '{detail.table_or_range_name}' "
                            f"instead of the required '{table.table_name}'."
                        ),
                    )
                )
                tables_ok = False
            if not detail.editable:
                findings.append(
                    HandoverFinding(
                        code="TABLE_NOT_EDITABLE",
                        spec_element="workbook.required_tables",
                        detail=(
                            f"Sheet '{table.sheet_name}' table '{table.table_name}' is declared "
                            "non-editable."
                        ),
                    )
                )
                tables_ok = False
        if tables_ok:
            passed.append("workbook.required_tables")

        count_ok = True
        if deck.slide_count != spec.deck.slide_count:
            findings.append(
                HandoverFinding(
                    code="SLIDE_COUNT_MISMATCH",
                    spec_element="deck.slide_count",
                    detail=(
                        f"Deck {deck.deck_version_reference} declares {deck.slide_count} slides but "
                        f"the brief requires {spec.deck.slide_count}."
                    ),
                )
            )
            count_ok = False
        if count_ok:
            passed.append("deck.slide_count")

        by_position = {s.position: s for s in deck.slides}
        slides_ok = True
        for req in spec.deck.slides:
            slide = by_position.get(req.position)
            if slide is None:
                findings.append(
                    HandoverFinding(
                        code="SLIDE_POSITION_MISMATCH",
                        spec_element=f"deck.slides[{req.position}]",
                        detail=(
                            f"Slide position {req.position} ('{req.title}') is missing from deck "
                            f"{deck.deck_version_reference}."
                        ),
                    )
                )
                slides_ok = False
                continue
            if slide.title != req.title:
                findings.append(
                    HandoverFinding(
                        code="SLIDE_POSITION_MISMATCH",
                        spec_element=f"deck.slides[{req.position}]",
                        detail=(
                            f"Slide {req.position} is titled '{slide.title}' but the brief requires "
                            f"'{req.title}'."
                        ),
                    )
                )
                slides_ok = False
            missing_keys = [k for k in req.required_content if k not in slide.content_keys]
            if missing_keys:
                findings.append(
                    HandoverFinding(
                        code="SLIDE_POSITION_MISMATCH",
                        spec_element=f"deck.slides[{req.position}]",
                        detail=(
                            f"Slide {req.position} does not declare required content "
                            f"{missing_keys}."
                        ),
                    )
                )
                slides_ok = False
            if not slide.editable:
                findings.append(
                    HandoverFinding(
                        code="SLIDE_POSITION_MISMATCH",
                        spec_element=f"deck.slides[{req.position}]",
                        detail=f"Slide {req.position} is declared non-editable.",
                    )
                )
                slides_ok = False
        if slides_ok:
            passed.append("deck.slides")

        bind_ok = True
        bound_spec = next((r for r in spec.deck.slides if r.must_bind_cited_workbook), None)
        if bound_spec is not None:
            slide = by_position.get(bound_spec.position)
            element = f"deck.slides[{bound_spec.position}].bound_ranges"
            if slide is None:
                findings.append(
                    HandoverFinding(
                        code="SLIDE4_RANGE_UNBOUND",
                        spec_element=element,
                        detail=(
                            f"Deck {deck.deck_version_reference} has no slide at position "
                            f"{bound_spec.position} to bind workbook "
                            f"{wb.workbook_version_reference}."
                        ),
                    )
                )
                bind_ok = False
            else:
                missing_ranges = [
                    r for r in bound_spec.required_bound_ranges if r not in slide.bound_range_names
                ]
                if missing_ranges:
                    findings.append(
                        HandoverFinding(
                            code="SLIDE4_RANGE_UNBOUND",
                            spec_element=element,
                            detail=(
                                f"Slide {bound_spec.position} does not bind required named range(s) "
                                f"{missing_ranges} of workbook {wb.workbook_version_reference}."
                            ),
                        )
                    )
                    bind_ok = False
                if slide.bound_workbook_version_reference != wb.workbook_version_reference:
                    findings.append(
                        HandoverFinding(
                            code="SLIDE4_RANGE_UNBOUND",
                            spec_element=element,
                            detail=(
                                f"Slide {bound_spec.position} binds workbook "
                                f"'{slide.bound_workbook_version_reference}' instead of the cited "
                                f"'{wb.workbook_version_reference}'."
                            ),
                        )
                    )
                    bind_ok = False
        if bind_ok:
            passed.append("deck.slides[4].bound_ranges")

        version_ok = True
        if deck.bound_workbook_version_reference != wb.workbook_version_reference:
            findings.append(
                HandoverFinding(
                    code="DECK_WORKBOOK_VERSION_MISMATCH",
                    spec_element="deck.bound_workbook_version",
                    detail=(
                        f"Deck {deck.deck_version_reference} binds "
                        f"{deck.bound_workbook_version_reference} but the deliverable cites "
                        f"{wb.workbook_version_reference}."
                    ),
                )
            )
            version_ok = False
        if version_ok:
            passed.append("deck.bound_workbook_version")

        currency_ok = True
        if wb.declares_currency_amounts:
            findings.append(
                HandoverFinding(
                    code="CURRENCY_CONTENT_PRESENT",
                    spec_element="content.currency",
                    detail=(
                        f"Workbook {wb.workbook_version_reference} declares currency or amount "
                        "content."
                    ),
                )
            )
            currency_ok = False
        if deck.declares_currency_amounts:
            findings.append(
                HandoverFinding(
                    code="CURRENCY_CONTENT_PRESENT",
                    spec_element="content.currency",
                    detail=(
                        f"Deck {deck.deck_version_reference} declares currency or amount content."
                    ),
                )
            )
            currency_ok = False
        if currency_ok:
            passed.append("content.currency")

        base_ok = True
        citations = [
            (f"workbook.sheet_details[{d.sheet_name}]", c)
            for d in wb.sheet_details
            for c in d.result_set_citations
        ] + [("deck.result_set_citations", c) for c in deck.result_set_citations]
        for element, citation in citations:
            if citation.includes_percentages and citation.base_count is None:
                findings.append(
                    HandoverFinding(
                        code="BASE_COUNT_MISSING",
                        spec_element=element,
                        detail=(
                            f"Result set {citation.result_set_reference} label "
                            f"'{citation.label}' declares percentages without a base count."
                        ),
                    )
                )
                base_ok = False
        if base_ok:
            passed.append("content.base_counts")

        cites_ok = True
        for detail in wb.sheet_details:
            if not detail.result_set_citations:
                findings.append(
                    HandoverFinding(
                        code="RESULT_SET_CITATION_MISSING",
                        spec_element=f"workbook.sheet_details[{detail.sheet_name}]",
                        detail=f"Sheet '{detail.sheet_name}' cites no result set.",
                    )
                )
                cites_ok = False
        if not deck.result_set_citations:
            findings.append(
                HandoverFinding(
                    code="RESULT_SET_CITATION_MISSING",
                    spec_element="deck.result_set_citations",
                    detail=f"Deck {deck.deck_version_reference} cites no result set.",
                )
            )
            cites_ok = False
        if cites_ok:
            passed.append("citations.result_sets")

        stale_ok = True
        newer_wb = [
            w
            for w in self.config.workbook_citations.values()
            if w.case_reference == case.case_reference and w.version_number > wb.version_number
        ]
        if newer_wb:
            top = max(w.version_number for w in newer_wb)
            findings.append(
                HandoverFinding(
                    code="CITED_VERSION_NOT_NEWER",
                    spec_element="citations.not_stale",
                    detail=(
                        f"Workbook {wb.workbook_version_reference} is stale; workbook version "
                        f"{top} is already recorded on case {case.case_reference}."
                    ),
                )
            )
            stale_ok = False
        newer_deck = [
            d
            for d in self.config.deck_citations.values()
            if d.case_reference == case.case_reference and d.version_number > deck.version_number
        ]
        if newer_deck:
            top = max(d.version_number for d in newer_deck)
            findings.append(
                HandoverFinding(
                    code="CITED_VERSION_NOT_NEWER",
                    spec_element="citations.not_stale",
                    detail=(
                        f"Deck {deck.deck_version_reference} is stale; deck version {top} is "
                        f"already recorded on case {case.case_reference}."
                    ),
                )
            )
            stale_ok = False
        if stale_ok:
            passed.append("citations.not_stale")

        return findings, passed

    # -- tools: reference data and client ---------------------------------

    @tool
    def get_reference_data(self) -> Dict[str, object]:
        """Return the closed catalogs and brief-fixed reference values for this desk.

        Returns:
            The desk time zone, the two OOXML media types, every closed catalog used by other
            tools, and the fixed study reference values (required workbook sheets in order, the
            six deck slide positions, slide 4's named ranges, site and zone codes, question codes
            and the 1-5 rating scale).
        """
        return {
            "time_zone": TIME_ZONE,
            "media_types": dict(MEDIA_TYPES),
            "contact_roles": list(CONTACT_ROLES),
            "delivery_methods": list(DELIVERY_METHODS),
            "response_types": list(RESPONSE_TYPES),
            "request_categories": list(REQUEST_CATEGORIES),
            "case_statuses": list(CASE_STATUSES),
            "deliverable_statuses": list(DELIVERABLE_STATUSES),
            "delivery_statuses": list(DELIVERY_STATUSES),
            "client_response_statuses": list(CLIENT_RESPONSE_STATUSES),
            "supersession_reason_codes": list(SUPERSESSION_REASON_CODES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "handover_finding_codes": list(HANDOVER_FINDING_CODES),
            "content_kinds": list(CONTENT_KINDS),
            "required_workbook_sheets": list(REQUIRED_SHEETS),
            "required_deck_slides": [
                {
                    "position": s["position"],
                    "title": s["title"],
                    "required_content": list(s["required_content"]),  # type: ignore[arg-type]
                    "required_bound_ranges": list(s["required_bound_ranges"]),  # type: ignore[arg-type]
                }
                for s in REQUIRED_SLIDES
            ],
            "required_workbook_tables": [dict(t) for t in REQUIRED_TABLES],
            "site_codes": list(SITE_CODES),
            "zone_codes": [dict(z) for z in ZONE_CODES],
            "question_codes": list(QUESTION_CODES),
            "rating_scale": {"min": 1, "max": 5, "integer": True},
        }

    @tool
    def get_client(self, client_reference: str) -> Dict[str, object]:
        """Read the client of record with all of its contacts, including superseded ones.

        Args:
            client_reference: Client identifier, CLI-CVT for this desk (see get_study_case).

        Returns:
            The organization with its contacts ordered by contact_reference, each carrying role,
            e-mail, status and the supersession fields, so an active recipient can be named.
        """
        if not isinstance(client_reference, str) or not client_reference.strip():
            return _err("INVALID_ARGUMENT", "client_reference must be a non-blank string.",
                        "client_reference")
        client = self.config.clients.get(client_reference)
        if client is None:
            return _err(
                "CLIENT_NOT_FOUND",
                f"No client matches client_reference '{client_reference}'.",
                "client_reference",
            )
        contacts = sorted(
            (c for c in self.config.contacts.values() if c.client_reference == client_reference),
            key=lambda c: c.contact_reference,
        )
        return _client_out(client, contacts)

    @tool
    def add_client_contact(
        self,
        client_reference: str,
        name: str,
        role_code: Literal["PRIMARY_CONTACT", "DATA_OWNER", "EXECUTIVE_SPONSOR"],
        email: str,
        phone: Optional[str] = None,
        supersedes_contact_reference: Optional[str] = None,
        change_reason: Optional[str] = None,
    ) -> Dict[str, object]:
        """Register an active client contact and optionally retire the person they replace.

        Args:
            client_reference: Client that will own the contact, CLI-CVT.
            name: Full name of the person at the client; required, non-blank.
            role_code: PRIMARY_CONTACT, DATA_OWNER or EXECUTIVE_SPONSOR.
            email: Contact e-mail, snapshotted onto every delivery to this person.
            phone: Optional telephone number.
            supersedes_contact_reference: Active contact being retired, for example CON-0001.
            change_reason: Why the predecessor is retired; required when superseding.

        Returns:
            The new contact plus superseded_contact (null when nobody was retired); the new
            reference is the one later briefs, deliveries and responses name.
        """
        if not isinstance(client_reference, str) or not client_reference.strip():
            return _err("INVALID_ARGUMENT", "client_reference must be a non-blank string.",
                        "client_reference")
        if self.config.clients.get(client_reference) is None:
            return _err(
                "CLIENT_NOT_FOUND",
                f"No client matches client_reference '{client_reference}'.",
                "client_reference",
            )
        if not isinstance(name, str) or not name.strip():
            return _err("INVALID_ARGUMENT", "name must be a non-blank string.", "name")
        if not isinstance(email, str) or not email.strip():
            return _err("INVALID_ARGUMENT", "email must be a non-blank string.", "email")
        if role_code not in CONTACT_ROLES:
            return _err(
                "INVALID_ROLE_CODE",
                f"role_code '{role_code}' is not one of {CONTACT_ROLES}.",
                "role_code",
            )
        if phone is not None and not isinstance(phone, str):
            return _err("INVALID_ARGUMENT", "phone must be a string when supplied.", "phone")
        predecessor = None
        if supersedes_contact_reference is not None:
            if not isinstance(supersedes_contact_reference, str):
                return _err("INVALID_ARGUMENT",
                            "supersedes_contact_reference must be a string.",
                            "supersedes_contact_reference")
            predecessor = self.config.contacts.get(supersedes_contact_reference)
            if predecessor is None or predecessor.client_reference != client_reference:
                return _err(
                    "CONTACT_NOT_FOUND",
                    f"No contact '{supersedes_contact_reference}' belongs to client "
                    f"'{client_reference}'.",
                    "supersedes_contact_reference",
                )
            if predecessor.status != "ACTIVE":
                return _err(
                    "CONTACT_NOT_ACTIVE",
                    f"Contact {predecessor.contact_reference} is {predecessor.status} and cannot "
                    "be superseded again.",
                    "supersedes_contact_reference",
                )
            if not isinstance(change_reason, str) or not change_reason.strip():
                return _err(
                    "CHANGE_REASON_REQUIRED",
                    "change_reason is required when superseding a contact.",
                    "change_reason",
                )
        for existing in self.config.contacts.values():
            if (
                existing.client_reference == client_reference
                and existing.status == "ACTIVE"
                and existing.email.lower() == email.strip().lower()
            ):
                return _err(
                    "EMAIL_IN_USE",
                    f"Active contact {existing.contact_reference} already uses that e-mail.",
                    "email",
                )

        seq = self.config.contact_seq
        while True:
            seq += 1
            reference = f"CON-{seq:04d}"
            if reference not in self.config.contacts:
                break
        now = _now(self.config)
        contact = ClientContact(
            contact_reference=reference,
            client_reference=client_reference,
            name=name.strip(),
            role_code=role_code,
            email=email.strip(),
            phone=phone,
            status="ACTIVE",
            created_at=_iso_utc(now),
        )
        new_contacts = dict(self.config.contacts)
        new_contacts[reference] = contact
        superseded_out = None
        if predecessor is not None:
            retired = predecessor.model_copy(
                update={
                    "status": "SUPERSEDED",
                    "superseded_by_contact_reference": reference,
                    "change_reason": change_reason,
                }
            )
            new_contacts[predecessor.contact_reference] = retired
            superseded_out = {
                "contact_reference": retired.contact_reference,
                "name": retired.name,
                "status": retired.status,
                "superseded_by_contact_reference": retired.superseded_by_contact_reference,
                "change_reason": retired.change_reason,
            }
        candidate = self.config.model_copy(update={"contacts": new_contacts, "contact_seq": seq})
        self.config = MainModel(**candidate.model_dump())
        return {"contact": _contact_out(contact), "superseded_contact": superseded_out}

    @tool
    def list_study_cases(
        self,
        client_reference: Optional[str] = None,
        status: Optional[Literal["OPEN", "REVISION_REQUESTED", "ACCEPTED"]] = None,
        due_before: Optional[str] = None,
    ) -> Dict[str, object]:
        """List study cases filtered by client, status or due date, so CVT-2026-07 is discoverable.

        Args:
            client_reference: Restrict to one client, for example CLI-CVT.
            status: Restrict to OPEN, REVISION_REQUESTED or ACCEPTED.
            due_before: Latest acceptable current-brief due date as YYYY-MM-DD in
                America/Los_Angeles, inclusive.

        Returns:
            A cases array ordered by case_reference, each with the current brief version, its due
            date and the latest deliverable version number and status (null when none), plus total.
        """
        cutoff = None
        if due_before is not None:
            if not isinstance(due_before, str):
                return _err("INVALID_ARGUMENT", "due_before must be a YYYY-MM-DD string.",
                            "due_before")
            try:
                cutoff = _parse_date(due_before)
            except ValueError as exc:
                return _err("INVALID_DATE", str(exc), "due_before")
        if status is not None and status not in CASE_STATUSES:
            return _err("INVALID_STATUS", f"status '{status}' is not one of {CASE_STATUSES}.",
                        "status")
        rows: List[Dict[str, object]] = []
        for case in sorted(self.config.study_cases.values(), key=lambda c: c.case_reference):
            if client_reference is not None and case.client_reference != client_reference:
                continue
            if status is not None and case.status != status:
                continue
            brief = self._current_brief(case)
            if cutoff is not None:
                try:
                    due = _parse_date(brief.deliverable_due_date)
                except ValueError:
                    continue
                if due > cutoff:
                    continue
            latest = self._latest_deliverable(case.case_reference)
            rows.append(
                {
                    "case_reference": case.case_reference,
                    "client_reference": case.client_reference,
                    "study_title": case.study_title,
                    "status": case.status,
                    "current_brief_version": case.current_brief_version,
                    "deliverable_due_date": brief.deliverable_due_date,
                    "latest_deliverable_version": latest.version_number if latest else None,
                    "latest_deliverable_status": latest.status if latest else None,
                    "opened_at": case.opened_at,
                }
            )
        return {"cases": rows, "total": len(rows)}

    @tool
    def get_study_case(self, case_reference: str) -> Dict[str, object]:
        """Read study case CVT-2026-07 with its client, current brief and issued versions.

        Args:
            case_reference: Study case identifier, CVT-2026-07.

        Returns:
            The case record, the client references and names, the current brief summarized with
            its window, recipient and due date, the brief versions issued, and the latest
            deliverable version number and status (null when nothing was assembled).
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        client = self.config.clients.get(case.client_reference)
        brief = self._current_brief(case)
        recipient = self.config.contacts.get(brief.recipient_contact_reference)
        latest = self._latest_deliverable(case.case_reference)
        return {
            "case_reference": case.case_reference,
            "client_reference": case.client_reference,
            "client_legal_name": client.legal_name if client else None,
            "client_short_name": client.short_name if client else None,
            "study_title": case.study_title,
            "status": case.status,
            "opened_at": case.opened_at,
            "current_brief_version": case.current_brief_version,
            "current_brief": {
                "version": brief.version,
                "issued_on": brief.issued_on,
                "fieldwork_window_start": brief.fieldwork_window_start,
                "fieldwork_window_end": brief.fieldwork_window_end,
                "recipient_contact_reference": brief.recipient_contact_reference,
                "recipient_name": recipient.name if recipient else None,
                "deliverable_due_date": brief.deliverable_due_date,
                "workbook_sheets": list(brief.editable_handover_spec.workbook.sheets),
                "deck_slide_count": brief.editable_handover_spec.deck.slide_count,
            },
            "brief_versions_issued": self._issued_versions(case.case_reference),
            "latest_deliverable": {
                "version_number": latest.version_number if latest else None,
                "status": latest.status if latest else None,
                "deliverable_reference": latest.deliverable_reference if latest else None,
            },
        }

    @tool
    def list_brief_versions(self, case_reference: str) -> Dict[str, object]:
        """List every brief version issued for a case, newest first.

        Args:
            case_reference: Study case identifier, CVT-2026-07.

        Returns:
            One row per version with its issue date, change reason, the version it supersedes and
            whether it is current, plus the current version number and total.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        rows: List[Dict[str, object]] = []
        for version in sorted(self._issued_versions(case.case_reference), reverse=True):
            brief = self._brief(case.case_reference, version)
            rows.append(
                {
                    "version": brief.version,
                    "issued_on": brief.issued_on,
                    "change_reason": brief.change_reason,
                    "supersedes_version": brief.supersedes_version,
                    "client_request_reference": brief.client_request_reference,
                    "is_current": version == case.current_brief_version,
                }
            )
        return {
            "case_reference": case.case_reference,
            "current_brief_version": case.current_brief_version,
            "brief_versions": rows,
            "total": len(rows),
        }

    @tool
    def get_brief_version(self, case_reference: str, version: int) -> Dict[str, object]:
        """Read one exact brief version, including a superseded one.

        Args:
            case_reference: Study case identifier, CVT-2026-07.
            version: Brief version number to read, for example 1 or 2.

        Returns:
            The full immutable brief: window, question, site and zone scopes, rating scale,
            content rule, recipient, due date and the nested editable_handover_spec with the
            ordered workbook sheets, per-sheet tables and six ordered slide positions.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if not self._is_int(version):
            return _err("INVALID_ARGUMENT", "version must be an integer.", "version")
        brief = self._brief(case.case_reference, version)
        if brief is None:
            return _err(
                "BRIEF_VERSION_NOT_FOUND",
                f"Brief version {version} was never issued on case {case.case_reference}.",
                "version",
            )
        return _brief_out(brief, version == case.current_brief_version)

    # -- brief validation -------------------------------------------------

    def _validate_spec_inputs(
        self,
        sheets: List[str],
        tables: List[RequiredTable],
        slides: List[DeckSlideSpec],
        slide_count: int,
    ) -> Optional[Dict[str, object]]:
        if not sheets:
            return _err("SHEETS_REQUIRED", "The workbook sheet list must not be empty.",
                        "workbook_sheets")
        seen: List[str] = []
        for name in sheets:
            if not isinstance(name, str) or not name:
                return _err("INVALID_SHEET_NAME", "Every sheet name must be a non-empty string.",
                            "workbook_sheets")
            if name in seen:
                return _err("DUPLICATE_SHEET_NAME", f"Sheet name '{name}' is declared twice.",
                            "workbook_sheets")
            if not _sheet_name_ok(name):
                return _err(
                    "INVALID_SHEET_NAME",
                    f"Sheet name '{name}' cannot exist in Excel: 1-31 characters and none of "
                    ": \\ / ? * [ ].",
                    "workbook_sheets",
                )
            seen.append(name)
        for table in tables:
            if table.sheet_name not in sheets:
                return _err(
                    "TABLE_SHEET_UNKNOWN",
                    f"Required table '{table.table_name}' names sheet '{table.sheet_name}' which "
                    f"is not in the sheet list {sheets}.",
                    "required_tables",
                )
            if not table.table_name:
                return _err("INVALID_TABLE_NAME", "Every required table needs a table_name.",
                            "required_tables")
        if slide_count != 6:
            return _err(
                "SLIDE_COUNT_MISMATCH",
                f"The deck must have exactly 6 slides, not {slide_count}.",
                "deck_slides",
            )
        if len(slides) != slide_count:
            return _err(
                "SLIDE_COUNT_MISMATCH",
                f"deck_slides declares {len(slides)} positions but slide_count is {slide_count}.",
                "deck_slides",
            )
        if [s.position for s in slides] != list(range(1, slide_count + 1)):
            return _err(
                "SLIDE_POSITION_INVALID",
                f"Slide positions must be exactly 1-{slide_count} in order.",
                "deck_slides",
            )
        for slide in slides:
            if not slide.title:
                return _err("INVALID_SLIDE_TITLE",
                            f"Slide position {slide.position} needs a title.", "deck_slides")
        return None

    @tool
    def issue_brief_version(
        self,
        case_reference: str,
        change_reason: str,
        client_request_reference: Optional[str] = None,
        fieldwork_window_start: Optional[str] = None,
        fieldwork_window_end: Optional[str] = None,
        question_scope: Optional[List[str]] = None,
        site_scope: Optional[List[str]] = None,
        workbook_sheets: Optional[List[str]] = None,
        required_tables: Optional[List[Dict[str, str]]] = None,
        deck_slides: Optional[List[Dict[str, Union[int, str, List[str]]]]] = None,
        recipient_contact_reference: Optional[str] = None,
        deliverable_due_date: Optional[str] = None,
    ) -> Dict[str, object]:
        """Issue the next immutable brief version, carrying forward any field not supplied.

        Args:
            case_reference: Study case being amended, CVT-2026-07.
            change_reason: Mandatory statement of what moved and why.
            client_request_reference: Open revision request this amendment answers, for example
                CR-0001, from list_client_responses.
            fieldwork_window_start: New first fieldwork date as YYYY-MM-DD.
            fieldwork_window_end: New last fieldwork date as YYYY-MM-DD.
            question_scope: New ordered question codes, a subset of Q1-Q8.
            site_scope: New ordered site codes, a subset of S01-S12.
            workbook_sheets: New ordered workbook sheet names.
            required_tables: New per-sheet tables as objects {sheet_name, table_name}.
            deck_slides: New ordered slide positions as objects {position, title,
                required_content, required_bound_ranges}; positions must be 1-6 in order.
            recipient_contact_reference: Active client contact who receives the deliverable.
            deliverable_due_date: New due date as a YYYY-MM-DD local calendar date.

        Returns:
            The new brief version with its sheet order and slide count; it becomes current and
            every earlier version stays readable and unchanged.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if case.status == "ACCEPTED":
            return _err(
                "CASE_ACCEPTED",
                f"Case {case.case_reference} is ACCEPTED; no further brief version may be issued.",
                "case_reference",
            )
        if not isinstance(change_reason, str) or not change_reason.strip():
            return _err("CHANGE_REASON_REQUIRED", "change_reason is required.", "change_reason")
        current = self._current_brief(case)

        request_ref = current.client_request_reference
        if client_request_reference is not None:
            if not isinstance(client_request_reference, str):
                return _err("INVALID_ARGUMENT", "client_request_reference must be a string.",
                            "client_request_reference")
            request = self.config.client_responses.get(client_request_reference)
            if (
                request is None
                or request.case_reference != case.case_reference
                or request.status != "OPEN"
                or request.response_type != "REVISION_REQUEST"
            ):
                return _err(
                    "CLIENT_REQUEST_NOT_OPEN",
                    f"No OPEN revision request '{client_request_reference}' exists on case "
                    f"{case.case_reference}.",
                    "client_request_reference",
                )
            request_ref = client_request_reference

        window_start = current.fieldwork_window_start
        window_end = current.fieldwork_window_end
        for value, name in (
            (fieldwork_window_start, "fieldwork_window_start"),
            (fieldwork_window_end, "fieldwork_window_end"),
            (deliverable_due_date, "deliverable_due_date"),
        ):
            if value is None:
                continue
            if not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a YYYY-MM-DD string.", name)
            try:
                _parse_date(value)
            except ValueError as exc:
                return _err("INVALID_DATE", str(exc), name)
        if fieldwork_window_start is not None:
            window_start = fieldwork_window_start
        if fieldwork_window_end is not None:
            window_end = fieldwork_window_end
        if _parse_date(window_start) > _parse_date(window_end):
            return _err(
                "INVALID_WINDOW",
                f"The fieldwork window start {window_start} is after its end {window_end}.",
                "fieldwork_window_start",
            )
        due_date = current.deliverable_due_date if deliverable_due_date is None else deliverable_due_date

        questions = list(current.question_scope)
        if question_scope is not None:
            if not isinstance(question_scope, list) or not question_scope:
                return _err("INVALID_SCOPE", "question_scope must be a non-empty list.",
                            "question_scope")
            ordered: List[str] = []
            for code in question_scope:
                if not isinstance(code, str) or code not in QUESTION_CODES:
                    return _err(
                        "INVALID_SCOPE",
                        f"question_scope entry '{code}' is not one of {QUESTION_CODES}.",
                        "question_scope",
                    )
                if code in ordered:
                    return _err("INVALID_SCOPE", f"question_scope repeats '{code}'.",
                                "question_scope")
                ordered.append(code)
            questions = ordered

        sites = list(current.site_scope)
        if site_scope is not None:
            if not isinstance(site_scope, list) or not site_scope:
                return _err("INVALID_SCOPE", "site_scope must be a non-empty list.", "site_scope")
            ordered_sites: List[str] = []
            for code in site_scope:
                if not isinstance(code, str) or code not in SITE_CODES:
                    return _err(
                        "INVALID_SCOPE",
                        f"site_scope entry '{code}' is not one of {SITE_CODES}.",
                        "site_scope",
                    )
                if code in ordered_sites:
                    return _err("INVALID_SCOPE", f"site_scope repeats '{code}'.", "site_scope")
                ordered_sites.append(code)
            sites = ordered_sites

        recipient = current.recipient_contact_reference
        if recipient_contact_reference is not None:
            if not isinstance(recipient_contact_reference, str):
                return _err("INVALID_ARGUMENT", "recipient_contact_reference must be a string.",
                            "recipient_contact_reference")
            if self._active_contact(case.client_reference, recipient_contact_reference) is None:
                return _err(
                    "CONTACT_NOT_ACTIVE",
                    f"Contact '{recipient_contact_reference}' is not an ACTIVE contact of client "
                    f"{case.client_reference}.",
                    "recipient_contact_reference",
                )
            recipient = recipient_contact_reference

        sheets = list(current.editable_handover_spec.workbook.sheets)
        if workbook_sheets is not None:
            if not isinstance(workbook_sheets, list):
                return _err("INVALID_ARGUMENT", "workbook_sheets must be a list.",
                            "workbook_sheets")
            sheets = [str(name) for name in workbook_sheets]

        tables = [t.model_copy() for t in current.editable_handover_spec.workbook.required_tables]
        if required_tables is not None:
            if not isinstance(required_tables, list):
                return _err("INVALID_ARGUMENT", "required_tables must be a list.",
                            "required_tables")
            built_tables: List[RequiredTable] = []
            for entry in required_tables:
                if not isinstance(entry, dict):
                    return _err("INVALID_ARGUMENT",
                                "Each required_tables entry must be an object.",
                                "required_tables")
                sheet_name = entry.get("sheet_name")
                table_name = entry.get("table_name")
                if not isinstance(sheet_name, str) or not isinstance(table_name, str):
                    return _err(
                        "INVALID_ARGUMENT",
                        "Each required_tables entry needs string sheet_name and table_name.",
                        "required_tables",
                    )
                built_tables.append(
                    RequiredTable(sheet_name=sheet_name, table_name=table_name, editable=True)
                )
            tables = built_tables

        slides = [s.model_copy() for s in current.editable_handover_spec.deck.slides]
        slide_count = current.editable_handover_spec.deck.slide_count
        if deck_slides is not None:
            if not isinstance(deck_slides, list):
                return _err("INVALID_ARGUMENT", "deck_slides must be a list.", "deck_slides")
            built_slides: List[DeckSlideSpec] = []
            for entry in deck_slides:
                if not isinstance(entry, dict):
                    return _err("INVALID_ARGUMENT", "Each deck_slides entry must be an object.",
                                "deck_slides")
                position = entry.get("position")
                title = entry.get("title")
                content = entry.get("required_content", [])
                ranges = entry.get("required_bound_ranges", [])
                if not self._is_int(position):
                    return _err("INVALID_ARGUMENT",
                                "Each deck_slides entry needs an integer position.",
                                "deck_slides")
                if not isinstance(title, str):
                    return _err("INVALID_ARGUMENT",
                                "Each deck_slides entry needs a string title.", "deck_slides")
                if not isinstance(content, list) or not all(isinstance(c, str) for c in content):
                    return _err(
                        "INVALID_ARGUMENT",
                        "required_content must be a list of content keys.",
                        "deck_slides",
                    )
                if not isinstance(ranges, list) or not all(isinstance(r, str) for r in ranges):
                    return _err(
                        "INVALID_ARGUMENT",
                        "required_bound_ranges must be a list of range names.",
                        "deck_slides",
                    )
                built_slides.append(
                    DeckSlideSpec(
                        position=int(position),
                        title=title,
                        required_content=list(content),
                        required_bound_ranges=list(ranges),
                        must_bind_cited_workbook=int(position) == 4,
                    )
                )
            slides = built_slides

        problem = self._validate_spec_inputs(sheets, tables, slides, slide_count)
        if problem is not None:
            return problem

        unchanged = (
            sheets == current.editable_handover_spec.workbook.sheets
            and [(t.sheet_name, t.table_name) for t in tables]
            == [(t.sheet_name, t.table_name) for t in current.editable_handover_spec.workbook.required_tables]
            and [
                (s.position, s.title, s.required_content, s.required_bound_ranges) for s in slides
            ]
            == [
                (s.position, s.title, s.required_content, s.required_bound_ranges)
                for s in current.editable_handover_spec.deck.slides
            ]
            and window_start == current.fieldwork_window_start
            and window_end == current.fieldwork_window_end
            and questions == current.question_scope
            and sites == current.site_scope
            and recipient == current.recipient_contact_reference
            and due_date == current.deliverable_due_date
            and request_ref == current.client_request_reference
        )
        if unchanged:
            return _err(
                "BRIEF_UNCHANGED",
                f"No supplied field differs from brief version {current.version}.",
                "change_reason",
            )

        new_version = max(self._issued_versions(case.case_reference)) + 1
        new_brief = BriefVersion(
            case_reference=case.case_reference,
            version=new_version,
            issued_on=self._today_local().isoformat(),
            change_reason=change_reason.strip(),
            supersedes_version=current.version,
            client_request_reference=request_ref,
            fieldwork_window_start=window_start,
            fieldwork_window_end=window_end,
            question_scope=questions,
            site_scope=sites,
            zone_scope=[z.model_copy() for z in current.zone_scope],
            rating_scale=current.rating_scale.model_copy(),
            output_content_rule=current.output_content_rule,
            recipient_contact_reference=recipient,
            deliverable_due_date=due_date,
            editable_handover_spec=EditableHandoverSpec(
                workbook=WorkbookSpec(
                    format="XLSX",
                    media_type=MEDIA_TYPES["XLSX"],
                    sheets=list(sheets),
                    required_tables=tables,
                ),
                deck=DeckSpec(
                    format="PPTX",
                    media_type=MEDIA_TYPES["PPTX"],
                    slide_count=slide_count,
                    slides=slides,
                ),
            ),
        )
        briefs = dict(self.config.brief_versions)
        briefs[_brief_key(case.case_reference, new_version)] = new_brief
        updated_case = case.model_copy(update={"current_brief_version": new_version})
        cases = dict(self.config.study_cases)
        cases[case.case_reference] = updated_case
        candidate = self.config.model_copy(
            update={"brief_versions": briefs, "study_cases": cases}
        )
        self.config = MainModel(**candidate.model_dump())
        return {
            "case_reference": new_brief.case_reference,
            "version": new_brief.version,
            "issued_on": new_brief.issued_on,
            "change_reason": new_brief.change_reason,
            "supersedes_version": new_brief.supersedes_version,
            "client_request_reference": new_brief.client_request_reference,
            "fieldwork_window_start": new_brief.fieldwork_window_start,
            "fieldwork_window_end": new_brief.fieldwork_window_end,
            "deliverable_due_date": new_brief.deliverable_due_date,
            "recipient_contact_reference": new_brief.recipient_contact_reference,
            "workbook_sheets": list(new_brief.editable_handover_spec.workbook.sheets),
            "deck_slide_count": new_brief.editable_handover_spec.deck.slide_count,
            "is_current": True,
        }

    # -- citations --------------------------------------------------------

    def _parse_citation_list(self, raw: object, field_name: str):
        if not isinstance(raw, list):
            return None, _err("INVALID_ARGUMENT", f"{field_name} must be a list.", field_name)
        out: List[ResultSetCitation] = []
        for entry in raw:
            if not isinstance(entry, dict):
                return None, _err(
                    "INVALID_ARGUMENT", f"Each {field_name} entry must be an object.", field_name
                )
            reference = entry.get("result_set_reference")
            label = entry.get("label")
            base = entry.get("base_count")
            pct = entry.get("includes_percentages", False)
            if not isinstance(reference, str) or not reference.strip():
                return None, _err(
                    "INVALID_ARGUMENT",
                    "result_set_reference must be a non-blank string.",
                    field_name,
                )
            if not isinstance(label, str) or not label.strip():
                return None, _err(
                    "INVALID_ARGUMENT", "label must be a non-blank string.", field_name
                )
            if base is not None and (not self._is_int(base) or base < 0):
                return None, _err(
                    "INVALID_BASE_COUNT",
                    "base_count must be a non-negative integer when supplied.",
                    field_name,
                )
            if not isinstance(pct, bool):
                return None, _err(
                    "INVALID_ARGUMENT", "includes_percentages must be a boolean.", field_name
                )
            out.append(
                ResultSetCitation(
                    result_set_reference=reference,
                    label=label,
                    base_count=base,
                    includes_percentages=pct,
                )
            )
        return out, None

    @tool
    def record_workbook_citation(
        self,
        case_reference: str,
        workbook_version_reference: str,
        version_number: int,
        sheet_names_in_order: List[str],
        sheet_details: List[SheetPayload],
        declares_currency_amounts: bool = False,
        file_checksum: Optional[str] = None,
        checksum_algorithm: Optional[str] = None,
        supersedes_workbook_version_reference: Optional[str] = None,
    ) -> Dict[str, object]:
        """Record the analyst's handed-over workbook version declaration for later checking.

        Args:
            case_reference: Study case the workbook was built for, CVT-2026-07.
            workbook_version_reference: The analyst's own workbook reference, stored verbatim.
            version_number: The analyst's workbook version number, unique per case.
            sheet_names_in_order: Declared sheet names in workbook document order.
            sheet_details: One object per declared sheet {sheet_name, table_or_range_name,
                editable, result_set_citations:[{result_set_reference, label, base_count,
                includes_percentages}]}.
            declares_currency_amounts: True when any currency or amount content is declared.
            file_checksum: Optional checksum of the handed-over file.
            checksum_algorithm: Algorithm for file_checksum; required with a checksum.
            supersedes_workbook_version_reference: Earlier workbook version this one replaces.

        Returns:
            The stored citation with its sheet order and per-sheet tables; check_handover and
            assemble_deliverable then evaluate it against the current brief.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if case.status == "ACCEPTED":
            return _err(
                "CASE_ACCEPTED",
                f"Case {case.case_reference} is ACCEPTED; no further citation is accepted.",
                "case_reference",
            )
        if not isinstance(workbook_version_reference, str) or not workbook_version_reference.strip():
            return _err(
                "INVALID_ARGUMENT",
                "workbook_version_reference must be a non-blank string.",
                "workbook_version_reference",
            )
        if not self._is_int(version_number) or version_number < 1:
            return _err("INVALID_VERSION_NUMBER", "version_number must be an integer >= 1.",
                        "version_number")
        if not isinstance(sheet_names_in_order, list) or not sheet_names_in_order:
            return _err("SHEETS_REQUIRED", "sheet_names_in_order must be a non-empty list.",
                        "sheet_names_in_order")
        seen: List[str] = []
        for name in sheet_names_in_order:
            if not isinstance(name, str) or not name:
                return _err("INVALID_SHEET_NAME", "Every sheet name must be a non-empty string.",
                            "sheet_names_in_order")
            if name in seen:
                return _err("DUPLICATE_SHEET_NAME", f"Sheet name '{name}' is declared twice.",
                            "sheet_names_in_order")
            if not _sheet_name_ok(name):
                return _err(
                    "INVALID_SHEET_NAME",
                    f"Sheet name '{name}' cannot exist in Excel: 1-31 characters and none of "
                    ": \\ / ? * [ ].",
                    "sheet_names_in_order",
                )
            seen.append(name)
        if not isinstance(sheet_details, list):
            return _err("INVALID_ARGUMENT", "sheet_details must be a list.", "sheet_details")
        details: List[SheetDetail] = []
        for entry in sheet_details:
            if not isinstance(entry, dict):
                return _err("INVALID_ARGUMENT", "Each sheet_details entry must be an object.",
                            "sheet_details")
            sheet_name = entry.get("sheet_name")
            table_name = entry.get("table_or_range_name")
            editable = entry.get("editable")
            raw_citations = entry.get("result_set_citations", [])
            if not isinstance(sheet_name, str) or sheet_name not in seen:
                return _err(
                    "SHEET_DETAIL_UNKNOWN_SHEET",
                    f"sheet_details names sheet '{sheet_name}' which is not in "
                    f"sheet_names_in_order {seen}.",
                    "sheet_details",
                )
            if not isinstance(table_name, str) or not table_name.strip():
                return _err(
                    "TABLE_NAME_REQUIRED",
                    f"Sheet '{sheet_name}' declares no table_or_range_name.",
                    "sheet_details",
                )
            if not isinstance(editable, bool):
                return _err(
                    "INVALID_ARGUMENT",
                    f"Sheet '{sheet_name}' needs a boolean editable flag.",
                    "sheet_details",
                )
            citations, problem = self._parse_citation_list(raw_citations, "sheet_details")
            if problem is not None:
                return problem
            details.append(
                SheetDetail(
                    sheet_name=sheet_name,
                    table_or_range_name=table_name,
                    editable=editable,
                    result_set_citations=citations,
                )
            )
        covered = [d.sheet_name for d in details]
        for name in seen:
            if name not in covered:
                return _err(
                    "SHEET_DETAIL_MISSING",
                    f"Declared sheet '{name}' has no sheet_details entry.",
                    "sheet_details",
                )
        if not isinstance(declares_currency_amounts, bool):
            return _err("INVALID_ARGUMENT", "declares_currency_amounts must be a boolean.",
                        "declares_currency_amounts")
        if file_checksum is not None:
            if not isinstance(file_checksum, str) or not file_checksum.strip():
                return _err("INVALID_ARGUMENT", "file_checksum must be a non-blank string.",
                            "file_checksum")
            if not isinstance(checksum_algorithm, str) or not checksum_algorithm.strip():
                return _err("CHECKSUM_ALGORITHM_REQUIRED",
                            "checksum_algorithm is required with file_checksum.",
                            "checksum_algorithm")
        elif checksum_algorithm is not None:
            return _err("CHECKSUM_REQUIRED", "checksum_algorithm requires file_checksum.",
                        "file_checksum")
        if supersedes_workbook_version_reference is not None:
            if not isinstance(supersedes_workbook_version_reference, str):
                return _err("INVALID_ARGUMENT",
                            "supersedes_workbook_version_reference must be a string.",
                            "supersedes_workbook_version_reference")
        for existing in self.config.workbook_citations.values():
            if (
                existing.case_reference == case.case_reference
                and existing.version_number == version_number
            ):
                return _err(
                    "WORKBOOK_VERSION_ALREADY_RECORDED",
                    f"Workbook version {version_number} is already recorded on case "
                    f"{case.case_reference} as {existing.workbook_version_reference}.",
                    "version_number",
                )
            if existing.workbook_version_reference == workbook_version_reference:
                return _err(
                    "WORKBOOK_REFERENCE_ALREADY_RECORDED",
                    f"Workbook reference '{workbook_version_reference}' is already recorded.",
                    "workbook_version_reference",
                )

        citation = WorkbookVersionCitation(
            workbook_version_reference=workbook_version_reference,
            version_number=version_number,
            case_reference=case.case_reference,
            sheet_names_in_order=list(sheet_names_in_order),
            sheet_details=details,
            file_checksum=file_checksum,
            checksum_algorithm=checksum_algorithm,
            declares_currency_amounts=declares_currency_amounts,
            supersedes_workbook_version_reference=supersedes_workbook_version_reference,
            recorded_at=_iso_utc(_now(self.config)),
        )
        store = dict(self.config.workbook_citations)
        store[citation.workbook_version_reference] = citation
        candidate = self.config.model_copy(update={"workbook_citations": store})
        self.config = MainModel(**candidate.model_dump())
        return _workbook_out(citation, False)

    @tool
    def record_deck_citation(
        self,
        case_reference: str,
        deck_version_reference: str,
        version_number: int,
        bound_workbook_version_reference: str,
        slides: List[SlidePayload],
        result_set_citations: List[CitationPayload],
        declares_currency_amounts: bool = False,
        supersedes_deck_version_reference: Optional[str] = None,
    ) -> Dict[str, object]:
        """Record the analyst's handed-over deck version declaration and its workbook binding.

        Args:
            case_reference: Study case the deck was built for, CVT-2026-07.
            deck_version_reference: The analyst's own deck reference, stored verbatim.
            version_number: The analyst's deck version number, unique per case.
            bound_workbook_version_reference: Workbook citation already recorded on the case that
                this deck binds; it must equal the workbook cited at assembly.
            slides: Ordered slide declarations {position, title, editable, content_kind
                (text|table|chart), content_keys, bound_workbook_version_reference,
                bound_range_names}.
            result_set_citations: Result sets the deck cites {result_set_reference, label,
                base_count, includes_percentages}.
            declares_currency_amounts: True when any currency or amount content is declared.
            supersedes_deck_version_reference: Earlier deck version this one replaces.

        Returns:
            The stored citation with its slide count and per-position declarations; mismatches with
            the brief are reported by check_handover, not refused here.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if case.status == "ACCEPTED":
            return _err(
                "CASE_ACCEPTED",
                f"Case {case.case_reference} is ACCEPTED; no further citation is accepted.",
                "case_reference",
            )
        if not isinstance(deck_version_reference, str) or not deck_version_reference.strip():
            return _err(
                "INVALID_ARGUMENT",
                "deck_version_reference must be a non-blank string.",
                "deck_version_reference",
            )
        if not self._is_int(version_number) or version_number < 1:
            return _err("INVALID_VERSION_NUMBER", "version_number must be an integer >= 1.",
                        "version_number")
        if not isinstance(bound_workbook_version_reference, str):
            return _err(
                "INVALID_ARGUMENT",
                "bound_workbook_version_reference must be a string.",
                "bound_workbook_version_reference",
            )
        if self._workbook(case.case_reference, bound_workbook_version_reference) is None:
            return _err(
                "BOUND_WORKBOOK_NOT_RECORDED",
                f"No workbook citation '{bound_workbook_version_reference}' is recorded on case "
                f"{case.case_reference}.",
                "bound_workbook_version_reference",
            )
        if not isinstance(slides, list) or not slides:
            return _err("SLIDES_REQUIRED", "slides must be a non-empty list.", "slides")
        parsed: List[SlideDeclaration] = []
        positions: List[int] = []
        for entry in slides:
            if not isinstance(entry, dict):
                return _err("INVALID_ARGUMENT", "Each slides entry must be an object.", "slides")
            position = entry.get("position")
            title = entry.get("title")
            editable = entry.get("editable")
            kind = entry.get("content_kind")
            keys = entry.get("content_keys", [])
            bound = entry.get("bound_workbook_version_reference")
            ranges = entry.get("bound_range_names", [])
            if not self._is_int(position) or position < 1:
                return _err("INVALID_SLIDE_POSITION",
                            "Each slide needs an integer position >= 1.", "slides")
            if position in positions:
                return _err("INVALID_SLIDE_POSITION",
                            f"Slide position {position} is declared twice.", "slides")
            positions.append(position)
            if not isinstance(title, str) or not title.strip():
                return _err("INVALID_SLIDE_TITLE",
                            f"Slide position {position} needs a title.", "slides")
            if not isinstance(editable, bool):
                return _err("INVALID_ARGUMENT",
                            f"Slide position {position} needs a boolean editable flag.", "slides")
            if not isinstance(kind, str) or kind not in CONTENT_KINDS:
                return _err(
                    "INVALID_CONTENT_KIND",
                    f"Slide position {position} declares content_kind '{kind}'; expected one of "
                    f"{CONTENT_KINDS}.",
                    "slides",
                )
            if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
                return _err("INVALID_ARGUMENT",
                            "content_keys must be a list of strings.", "slides")
            if bound is not None and not isinstance(bound, str):
                return _err("INVALID_ARGUMENT",
                            "bound_workbook_version_reference must be a string.", "slides")
            if not isinstance(ranges, list) or not all(isinstance(r, str) for r in ranges):
                return _err("INVALID_ARGUMENT",
                            "bound_range_names must be a list of strings.", "slides")
            parsed.append(
                SlideDeclaration(
                    position=position,
                    title=title,
                    editable=editable,
                    content_kind=kind,
                    content_keys=list(keys),
                    bound_workbook_version_reference=bound,
                    bound_range_names=list(ranges),
                )
            )
        citations, problem = self._parse_citation_list(result_set_citations,
                                                      "result_set_citations")
        if problem is not None:
            return problem
        if not isinstance(declares_currency_amounts, bool):
            return _err("INVALID_ARGUMENT", "declares_currency_amounts must be a boolean.",
                        "declares_currency_amounts")
        if supersedes_deck_version_reference is not None and not isinstance(
            supersedes_deck_version_reference, str
        ):
            return _err("INVALID_ARGUMENT",
                        "supersedes_deck_version_reference must be a string.",
                        "supersedes_deck_version_reference")
        for existing in self.config.deck_citations.values():
            if (
                existing.case_reference == case.case_reference
                and existing.version_number == version_number
            ):
                return _err(
                    "DECK_VERSION_ALREADY_RECORDED",
                    f"Deck version {version_number} is already recorded on case "
                    f"{case.case_reference} as {existing.deck_version_reference}.",
                    "version_number",
                )
            if existing.deck_version_reference == deck_version_reference:
                return _err(
                    "DECK_REFERENCE_ALREADY_RECORDED",
                    f"Deck reference '{deck_version_reference}' is already recorded.",
                    "deck_version_reference",
                )

        citation = DeckVersionCitation(
            deck_version_reference=deck_version_reference,
            version_number=version_number,
            case_reference=case.case_reference,
            bound_workbook_version_reference=bound_workbook_version_reference,
            slide_count=len(parsed),
            slides=parsed,
            result_set_citations=citations,
            declares_currency_amounts=declares_currency_amounts,
            supersedes_deck_version_reference=supersedes_deck_version_reference,
            recorded_at=_iso_utc(_now(self.config)),
        )
        store = dict(self.config.deck_citations)
        store[citation.deck_version_reference] = citation
        candidate = self.config.model_copy(update={"deck_citations": store})
        self.config = MainModel(**candidate.model_dump())
        return _deck_out(citation, False)

    @tool
    def list_version_citations(self, case_reference: str) -> Dict[str, object]:
        """Read back the workbook and deck version declarations recorded on a case.

        Args:
            case_reference: Study case identifier, CVT-2026-07.

        Returns:
            Every workbook and deck citation, newest version number first, each with its declared
            structure and a has_newer_version flag, plus total. Empty arrays when nothing is
            recorded yet.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        workbooks = sorted(
            (
                w
                for w in self.config.workbook_citations.values()
                if w.case_reference == case.case_reference
            ),
            key=lambda w: w.version_number,
            reverse=True,
        )
        decks = sorted(
            (
                d
                for d in self.config.deck_citations.values()
                if d.case_reference == case.case_reference
            ),
            key=lambda d: d.version_number,
            reverse=True,
        )
        top_wb = workbooks[0].version_number if workbooks else 0
        top_deck = decks[0].version_number if decks else 0
        wb_rows = [_workbook_out(w, w.version_number < top_wb) for w in workbooks]
        deck_rows = [_deck_out(d, d.version_number < top_deck) for d in decks]
        return {
            "case_reference": case.case_reference,
            "workbook_citations": wb_rows,
            "deck_citations": deck_rows,
            "total": len(wb_rows) + len(deck_rows),
        }

    @tool
    def check_handover(
        self,
        case_reference: str,
        workbook_version_reference: str,
        deck_version_reference: str,
    ) -> Dict[str, object]:
        """Run the editable-handover compliance check as a dry run against the current brief.

        Args:
            case_reference: Study case whose current brief the check is evaluated against.
            workbook_version_reference: Workbook citation to check, from list_version_citations.
            deck_version_reference: Deck citation to check, from list_version_citations.

        Returns:
            blocking plus coded findings (each code, spec_element and detail) and the spec elements
            that passed; any finding blocks assembly, and nothing is stored.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if not isinstance(workbook_version_reference, str):
            return _err("INVALID_ARGUMENT", "workbook_version_reference must be a string.",
                        "workbook_version_reference")
        wb = self._workbook(case.case_reference, workbook_version_reference)
        if wb is None:
            return _err(
                "CITATION_NOT_FOUND",
                f"No workbook citation '{workbook_version_reference}' is recorded on case "
                f"{case.case_reference}.",
                "workbook_version_reference",
            )
        if not isinstance(deck_version_reference, str):
            return _err("INVALID_ARGUMENT", "deck_version_reference must be a string.",
                        "deck_version_reference")
        deck = self._deck(case.case_reference, deck_version_reference)
        if deck is None:
            return _err(
                "CITATION_NOT_FOUND",
                f"No deck citation '{deck_version_reference}' is recorded on case "
                f"{case.case_reference}.",
                "deck_version_reference",
            )
        findings, passed = self._run_check(case, wb, deck)
        return {
            "case_reference": case.case_reference,
            "brief_version": case.current_brief_version,
            "workbook_version_reference": wb.workbook_version_reference,
            "deck_version_reference": deck.deck_version_reference,
            "blocking": bool(findings),
            "findings": [
                {"code": f.code, "spec_element": f.spec_element, "detail": f.detail}
                for f in findings
            ],
            "passed_spec_elements": passed,
        }

    # -- deliverables -----------------------------------------------------

    def _pending_predecessor(self, case_reference: str) -> Optional[DeliverableVersion]:
        rows = [
            d
            for d in self._deliverables_of(case_reference)
            if d.status in ("DELIVERED", "ACCEPTED", "REVISION_REQUESTED")
        ]
        return rows[-1] if rows else None

    def _latest_live_version(self, case_reference: str) -> Optional[DeliverableVersion]:
        rows = [d for d in self._deliverables_of(case_reference) if d.status != "VOID"]
        return rows[-1] if rows else None

    @tool
    def assemble_deliverable(
        self,
        case_reference: str,
        workbook_version_reference: str,
        deck_version_reference: str,
        supersedes_version_number: Optional[int] = None,
        supersession_reason_code: Optional[
            Literal[
                "RESPONSE_SET_CORRECTION",
                "CLIENT_REVISION_REQUEST",
                "HANDOVER_SPEC_REISSUE",
                "ASSEMBLY_ERROR",
            ]
        ] = None,
        supersession_note: Optional[str] = None,
        client_request_reference: Optional[str] = None,
    ) -> Dict[str, object]:
        """Mint the next numbered deliverable version after the editable-handover check passes.

        Args:
            case_reference: Study case being assembled, CVT-2026-07.
            workbook_version_reference: Workbook citation to freeze, from
                list_version_citations.
            deck_version_reference: Deck citation to freeze; it must bind that same workbook
                version.
            supersedes_version_number: Delivered version this assembly replaces; required once a
                prior version was delivered and is not yet superseded.
            supersession_reason_code: RESPONSE_SET_CORRECTION, CLIENT_REVISION_REQUEST,
                HANDOVER_SPEC_REISSUE or ASSEMBLY_ERROR; required with supersedes_version_number.
            supersession_note: Stated detail of why the earlier version is replaced.
            client_request_reference: OPEN revision request this version answers, for example
                CR-0001; required when the reason code is CLIENT_REVISION_REQUEST.

        Returns:
            The frozen deliverable version with its status ASSEMBLED, the verified spec elements,
            due date and supersession fields; any coded finding refuses assembly instead.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if case.status == "ACCEPTED":
            return _err(
                "CASE_ACCEPTED",
                f"Case {case.case_reference} is ACCEPTED; no further deliverable may be assembled.",
                "case_reference",
            )
        wb = self._workbook(case.case_reference, workbook_version_reference)
        if wb is None:
            return _err(
                "CITATION_NOT_FOUND",
                f"No workbook citation '{workbook_version_reference}' is recorded on case "
                f"{case.case_reference}.",
                "workbook_version_reference",
            )
        deck = self._deck(case.case_reference, deck_version_reference)
        if deck is None:
            return _err(
                "CITATION_NOT_FOUND",
                f"No deck citation '{deck_version_reference}' is recorded on case "
                f"{case.case_reference}.",
                "deck_version_reference",
            )
        findings, passed = self._run_check(case, wb, deck)
        if findings:
            return _err(
                "HANDOVER_CHECK_FAILED",
                "The cited versions do not satisfy the editable-handover spec; run check_handover "
                f"to read the coded findings ({findings[0].code}).",
                "deck_version_reference",
            )

        pending = self._pending_predecessor(case.case_reference)
        latest_live = self._latest_live_version(case.case_reference)
        if supersedes_version_number is None:
            if pending is not None:
                return _err(
                    "SUPERSESSION_REQUIRED",
                    f"Deliverable version {pending.version_number} was delivered and is not "
                    "superseded; name it in supersedes_version_number with a reason code.",
                    "supersedes_version_number",
                )
        else:
            if not self._is_int(supersedes_version_number):
                return _err("INVALID_ARGUMENT",
                            "supersedes_version_number must be an integer.",
                            "supersedes_version_number")
            target = self._deliverable_by_number(case.case_reference, supersedes_version_number)
            if target is None:
                return _err(
                    "SUPERSEDED_VERSION_NOT_FOUND",
                    f"Deliverable version {supersedes_version_number} does not exist on case "
                    f"{case.case_reference}.",
                    "supersedes_version_number",
                )
            if target.status == "VOID":
                return _err(
                    "SUPERSEDED_VERSION_VOID",
                    f"Deliverable version {supersedes_version_number} is VOID and cannot be "
                    "superseded; assemble without supersedes_version_number.",
                    "supersedes_version_number",
                )
            if target.status not in ("DELIVERED", "ACCEPTED", "REVISION_REQUESTED"):
                return _err(
                    "SUPERSEDED_VERSION_NOT_DELIVERED",
                    f"Deliverable version {supersedes_version_number} is {target.status} and was "
                    "never delivered, so it cannot be superseded.",
                    "supersedes_version_number",
                )
            if latest_live is None or target.version_number != latest_live.version_number:
                newest = latest_live.version_number if latest_live else None
                return _err(
                    "SUPERSEDED_VERSION_NOT_LATEST",
                    f"Deliverable version {supersedes_version_number} is not the latest version on "
                    f"case {case.case_reference}; the latest is {newest}.",
                    "supersedes_version_number",
                )
            if supersession_reason_code is None:
                return _err(
                    "SUPERSESSION_REASON_REQUIRED",
                    "supersession_reason_code is required when superseding a delivered version.",
                    "supersession_reason_code",
                )
        if supersession_reason_code is not None and supersession_reason_code not in (
            SUPERSESSION_REASON_CODES
        ):
            return _err(
                "INVALID_REASON_CODE",
                f"supersession_reason_code '{supersession_reason_code}' is not one of "
                f"{SUPERSESSION_REASON_CODES}.",
                "supersession_reason_code",
            )
        if supersedes_version_number is None and supersession_reason_code is not None:
            return _err(
                "SUPERSESSION_TARGET_REQUIRED",
                "supersession_reason_code needs supersedes_version_number.",
                "supersedes_version_number",
            )

        addressed = None
        if client_request_reference is not None:
            if not isinstance(client_request_reference, str):
                return _err("INVALID_ARGUMENT", "client_request_reference must be a string.",
                            "client_request_reference")
            addressed = self.config.client_responses.get(client_request_reference)
            if (
                addressed is None
                or addressed.case_reference != case.case_reference
                or addressed.status != "OPEN"
                or addressed.response_type != "REVISION_REQUEST"
            ):
                return _err(
                    "CLIENT_REQUEST_NOT_OPEN",
                    f"No OPEN revision request '{client_request_reference}' exists on case "
                    f"{case.case_reference}.",
                    "client_request_reference",
                )
            if (
                supersession_reason_code == "CLIENT_REVISION_REQUEST"
                and addressed.deliverable_version_number != supersedes_version_number
            ):
                return _err(
                    "CLIENT_REQUEST_VERSION_MISMATCH",
                    f"Revision request {client_request_reference} names deliverable version "
                    f"{addressed.deliverable_version_number}, not "
                    f"{supersedes_version_number}.",
                    "client_request_reference",
                )
        elif supersession_reason_code == "CLIENT_REVISION_REQUEST":
            return _err(
                "CLIENT_REQUEST_REQUIRED",
                "client_request_reference is required when the reason code is "
                "CLIENT_REVISION_REQUEST.",
                "client_request_reference",
            )

        now = _now(self.config)
        versions = [d.version_number for d in self._deliverables_of(case.case_reference)]
        new_number = (max(versions) if versions else 0) + 1
        brief = self._current_brief(case)
        deliverable = DeliverableVersion(
            deliverable_reference=f"DLV-{case.case_reference}-V{new_number}",
            case_reference=case.case_reference,
            version_number=new_number,
            status="ASSEMBLED",
            brief_version=brief.version,
            workbook_version_reference=wb.workbook_version_reference,
            workbook_version_number=wb.version_number,
            deck_version_reference=deck.deck_version_reference,
            deck_version_number=deck.version_number,
            handover_check_findings=[],
            verified_spec_elements=list(passed),
            due_date=brief.deliverable_due_date,
            assembled_at=_iso_utc(now),
            assembled_at_local=_iso_local(now),
            supersedes_version_number=supersedes_version_number,
            supersession_reason_code=supersession_reason_code,
            supersession_note=supersession_note,
            client_request_reference=client_request_reference,
        )
        deliverables = dict(self.config.deliverables)
        deliverables[deliverable.deliverable_reference] = deliverable
        responses = dict(self.config.client_responses)
        addressed_status = None
        if addressed is not None:
            updated = addressed.model_copy(
                update={
                    "status": "ADDRESSED",
                    "addressed_by_deliverable_version_reference": deliverable.deliverable_reference,
                    "resolution_reason": (
                        f"Answered by {deliverable.deliverable_reference}"
                        + (f": {supersession_note}" if supersession_note else ".")
                    ),
                }
            )
            responses[updated.response_reference] = updated
            addressed_status = "ADDRESSED"
        candidate = self.config.model_copy(
            update={"deliverables": deliverables, "client_responses": responses}
        )
        self.config = MainModel(**candidate.model_dump())
        out = _deliverable_out(deliverable, True)
        out["addressed_client_request_status"] = addressed_status
        out["case_status"] = case.status
        return out

    @tool
    def record_delivery(
        self,
        case_reference: str,
        deliverable_version_reference: str,
        recipient_contact_reference: str,
        method_code: Literal["EMAIL", "PORTAL_LINK", "SHARED_FOLDER"],
        delivered_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Record the handover of one assembled deliverable version to one active client contact.

        Args:
            case_reference: Study case being delivered, CVT-2026-07.
            deliverable_version_reference: Exact assembled version to hand over, for example
                DLV-CVT-2026-07-V1, from list_deliverable_versions.
            recipient_contact_reference: ACTIVE contact of the case's client, from get_client.
            method_code: EMAIL, PORTAL_LINK or SHARED_FOLDER.
            delivered_at: UTC instant of the handover as an ISO 8601 date-time, for example
                2026-07-20T17:05:00Z; it may not be in the future.
            note: Optional handover note.

        Returns:
            The delivery record with delivered_late, the deliverable's new DELIVERED status and any
            superseded predecessor version number, so the client reply can then be recorded.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if case.status == "ACCEPTED":
            return _err(
                "CASE_ACCEPTED",
                f"Case {case.case_reference} is ACCEPTED; no further delivery may be recorded.",
                "case_reference",
            )
        deliverable = None
        for row in self._deliverables_of(case.case_reference):
            if row.deliverable_reference == deliverable_version_reference:
                deliverable = row
                break
        if deliverable is None:
            return _err(
                "DELIVERABLE_NOT_FOUND",
                f"No deliverable '{deliverable_version_reference}' was assembled on case "
                f"{case.case_reference}.",
                "deliverable_version_reference",
            )
        if deliverable.status != "ASSEMBLED":
            return _err(
                "DELIVERABLE_NOT_ASSEMBLED",
                f"Deliverable {deliverable.deliverable_reference} is {deliverable.status} and "
                "cannot be delivered.",
                "deliverable_version_reference",
            )
        if deliverable.brief_version != case.current_brief_version:
            return _err(
                "BRIEF_VERSION_SUPERSEDED",
                f"Deliverable {deliverable.deliverable_reference} cites brief version "
                f"{deliverable.brief_version} but brief version {case.current_brief_version} is "
                "in force; assemble a new deliverable.",
                "deliverable_version_reference",
            )
        if not isinstance(recipient_contact_reference, str):
            return _err("INVALID_ARGUMENT", "recipient_contact_reference must be a string.",
                        "recipient_contact_reference")
        recipient = self._active_contact(case.client_reference, recipient_contact_reference)
        if recipient is None:
            return _err(
                "CONTACT_NOT_ACTIVE",
                f"Contact '{recipient_contact_reference}' is not an ACTIVE contact of client "
                f"{case.client_reference}.",
                "recipient_contact_reference",
            )
        if method_code not in DELIVERY_METHODS:
            return _err(
                "INVALID_METHOD_CODE",
                f"method_code '{method_code}' is not one of {DELIVERY_METHODS}.",
                "method_code",
            )
        if not isinstance(delivered_at, str) or not delivered_at.strip():
            return _err("INVALID_ARGUMENT", "delivered_at must be an ISO 8601 date-time string.",
                        "delivered_at")
        try:
            instant = _parse_instant(delivered_at)
        except ValueError:
            return _err("INVALID_INSTANT", "delivered_at must be an ISO 8601 date-time.",
                        "delivered_at")
        now = _now(self.config)
        if instant > now:
            return _err(
                "DELIVERY_IN_FUTURE",
                f"delivered_at {delivered_at} is after the desk clock {_iso_utc(now)}.",
                "delivered_at",
            )
        if instant < _parse_instant(deliverable.assembled_at):
            return _err(
                "DELIVERY_BEFORE_ASSEMBLY",
                f"delivered_at {delivered_at} precedes the assembly instant "
                f"{deliverable.assembled_at}.",
                "delivered_at",
            )
        if note is not None and not isinstance(note, str):
            return _err("INVALID_ARGUMENT", "note must be a string.", "note")

        brief = self._brief(case.case_reference, deliverable.brief_version)
        due = _parse_date(brief.deliverable_due_date)
        late = _local(instant).date() > due

        seq = self.config.delivery_seq
        while True:
            seq += 1
            reference = f"DEL-{seq:04d}"
            if reference not in self.config.deliveries:
                break
        record = DeliveryRecord(
            delivery_reference=reference,
            case_reference=case.case_reference,
            deliverable_version_reference=deliverable.deliverable_reference,
            deliverable_version_number=deliverable.version_number,
            recipient_contact_reference=recipient.contact_reference,
            recipient_name=recipient.name,
            recipient_email=recipient.email,
            method_code=method_code,
            delivered_at=_iso_utc(instant),
            delivered_at_local=_iso_local(instant),
            delivered_late=late,
            note=note,
            status="RECORDED",
        )
        deliveries = dict(self.config.deliveries)
        deliveries[reference] = record
        deliverables = dict(self.config.deliverables)
        superseded_number = None
        if (
            deliverable.supersedes_version_number is not None
            and deliverable.supersession_reason_code is not None
        ):
            predecessor = self._deliverable_by_number(
                case.case_reference, deliverable.supersedes_version_number
            )
            if predecessor is not None and predecessor.status != "VOID":
                deliverables[predecessor.deliverable_reference] = predecessor.model_copy(
                    update={
                        "status": "SUPERSEDED",
                        "superseded_by_version_number": deliverable.version_number,
                        "superseded_at": _iso_utc(instant),
                    }
                )
                superseded_number = predecessor.version_number
        deliverables[deliverable.deliverable_reference] = deliverable.model_copy(
            update={"status": "DELIVERED"}
        )
        case_status = case.status
        cases = dict(self.config.study_cases)
        if case.status == "REVISION_REQUESTED":
            case_status = "OPEN"
            cases[case.case_reference] = case.model_copy(update={"status": "OPEN"})
        candidate = self.config.model_copy(
            update={
                "deliveries": deliveries,
                "deliverables": deliverables,
                "study_cases": cases,
                "delivery_seq": seq,
            }
        )
        self.config = MainModel(**candidate.model_dump())
        out = _delivery_out(record)
        out["deliverable_status"] = "DELIVERED"
        out["superseded_deliverable_version_number"] = superseded_number
        out["case_status"] = case_status
        return out

    @tool
    def void_delivery(
        self,
        case_reference: str,
        delivery_reference: str,
        void_reason_code: Literal[
            "WRONG_RECIPIENT",
            "WRONG_DELIVERY_METHOD",
            "WRONG_DELIVERY_INSTANT",
            "DUPLICATE",
            "RECORDED_IN_ERROR",
            "WRONG_CASE",
        ],
        void_note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Void a delivery recorded with the wrong recipient, method or instant so it can be redone.

        Args:
            case_reference: Study case the delivery belongs to, CVT-2026-07.
            delivery_reference: Delivery to void, for example DEL-0001, from
                get_deliverable_version.
            void_reason_code: WRONG_RECIPIENT, WRONG_DELIVERY_METHOD, WRONG_DELIVERY_INSTANT,
                DUPLICATE, RECORDED_IN_ERROR or WRONG_CASE.
            void_note: What was wrong and what will be re-recorded.

        Returns:
            The voided delivery and the resulting deliverable status (ASSEMBLED when no live
            delivery remains) plus any predecessor version restored to DELIVERED.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        record = self.config.deliveries.get(delivery_reference) if isinstance(
            delivery_reference, str
        ) else None
        if record is None or record.case_reference != case.case_reference:
            return _err(
                "DELIVERY_NOT_FOUND",
                f"No delivery '{delivery_reference}' is recorded on case {case.case_reference}.",
                "delivery_reference",
            )
        if record.status == "VOID":
            return _err(
                "DELIVERY_ALREADY_VOID",
                f"Delivery {record.delivery_reference} is already VOID.",
                "delivery_reference",
            )
        if void_reason_code not in VOID_REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                f"void_reason_code '{void_reason_code}' is not one of {VOID_REASON_CODES}.",
                "void_reason_code",
            )
        if self._live_responses(record.deliverable_version_reference):
            return _err(
                "DELIVERY_HAS_RESPONSE",
                f"A live client response names {record.deliverable_version_reference}; void that "
                "response before voiding its delivery.",
                "delivery_reference",
            )
        now = _now(self.config)
        deliveries = dict(self.config.deliveries)
        deliveries[record.delivery_reference] = record.model_copy(
            update={
                "status": "VOID",
                "voided_at": _iso_utc(now),
                "void_reason_code": void_reason_code,
                "void_note": void_note,
            }
        )
        deliverables = dict(self.config.deliverables)
        deliverable = None
        for row in self._deliverables_of(case.case_reference):
            if row.deliverable_reference == record.deliverable_version_reference:
                deliverable = row
                break
        deliverable_status = deliverable.status if deliverable else None
        restored = None
        remaining = [
            d
            for d in deliveries.values()
            if d.deliverable_version_reference == record.deliverable_version_reference
            and d.status == "RECORDED"
        ]
        if deliverable is not None and not remaining and deliverable.status == "DELIVERED":
            deliverables[deliverable.deliverable_reference] = deliverable.model_copy(
                update={"status": "ASSEMBLED"}
            )
            deliverable_status = "ASSEMBLED"
            if deliverable.supersedes_version_number is not None:
                predecessor = self._deliverable_by_number(
                    case.case_reference, deliverable.supersedes_version_number
                )
                if (
                    predecessor is not None
                    and predecessor.status == "SUPERSEDED"
                    and predecessor.superseded_by_version_number == deliverable.version_number
                ):
                    deliverables[predecessor.deliverable_reference] = predecessor.model_copy(
                        update={"status": "DELIVERED", "superseded_by_version_number": None,
                                "superseded_at": None}
                    )
                    restored = predecessor.version_number
        candidate = self.config.model_copy(
            update={"deliveries": deliveries, "deliverables": deliverables}
        )
        self.config = MainModel(**candidate.model_dump())
        return {
            "delivery_reference": record.delivery_reference,
            "status": "VOID",
            "void_reason_code": void_reason_code,
            "void_note": void_note,
            "voided_at": _iso_utc(now),
            "deliverable_version_reference": record.deliverable_version_reference,
            "deliverable_status": deliverable_status,
            "restored_deliverable_version_number": restored,
        }

    # -- client responses -------------------------------------------------

    @tool
    def record_client_response(
        self,
        case_reference: str,
        deliverable_version_reference: str,
        response_type: Literal["ACCEPTANCE", "REVISION_REQUEST"],
        stated_by_contact_reference: str,
        stated_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        reason_text: Optional[str] = None,
        request_category: Optional[
            Literal[
                "FIGURE_CORRECTION",
                "PRESENTATION_LAYOUT",
                "SHEET_OR_SLIDE_STRUCTURE",
                "ADDITIONAL_ANALYSIS",
                "SCOPE_CHANGE",
            ]
        ] = None,
        affected_area: Optional[str] = None,
    ) -> Dict[str, object]:
        """Record the client contact's written acceptance or revision request on a delivered version.

        Args:
            case_reference: Study case the reply concerns, CVT-2026-07.
            deliverable_version_reference: Exact DELIVERED version the contact replied about.
            response_type: ACCEPTANCE or REVISION_REQUEST.
            stated_by_contact_reference: ACTIVE client contact whose written reply this is; must
                hold a live delivery of that exact version.
            stated_at: UTC instant the contact stated the reply as an ISO 8601 date-time; it may
                not precede the delivery nor follow the desk clock.
            reason_text: The contact's stated reason in their words; required for a revision
                request.
            request_category: For a revision request: FIGURE_CORRECTION, PRESENTATION_LAYOUT,
                SHEET_OR_SLIDE_STRUCTURE, ADDITIONAL_ANALYSIS or SCOPE_CHANGE.
            affected_area: What the request touches, for example 'Q5 Ratings sheet and slide 4'.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if case.status == "ACCEPTED":
            return _err(
                "CASE_ACCEPTED",
                f"Case {case.case_reference} is ACCEPTED; no further client reply is recorded.",
                "case_reference",
            )
        deliverable = None
        for row in self._deliverables_of(case.case_reference):
            if row.deliverable_reference == deliverable_version_reference:
                deliverable = row
                break
        if deliverable is None:
            return _err(
                "DELIVERABLE_NOT_FOUND",
                f"No deliverable '{deliverable_version_reference}' was assembled on case "
                f"{case.case_reference}.",
                "deliverable_version_reference",
            )
        if deliverable.status == "SUPERSEDED":
            newest = deliverable.superseded_by_version_number
            return _err(
                "DELIVERABLE_SUPERSEDED",
                f"Deliverable {deliverable.deliverable_reference} is SUPERSEDED by version "
                f"{newest}; the reply must name the version delivered last.",
                "deliverable_version_reference",
            )
        if deliverable.status not in ("DELIVERED",):
            return _err(
                "DELIVERABLE_NOT_DELIVERED",
                f"Deliverable {deliverable.deliverable_reference} is {deliverable.status}; a reply "
                "can only be recorded against a DELIVERED version.",
                "deliverable_version_reference",
            )
        if response_type not in RESPONSE_TYPES:
            return _err(
                "INVALID_RESPONSE_TYPE",
                f"response_type '{response_type}' is not one of {RESPONSE_TYPES}.",
                "response_type",
            )
        if not isinstance(stated_by_contact_reference, str):
            return _err("INVALID_ARGUMENT", "stated_by_contact_reference must be a string.",
                        "stated_by_contact_reference")
        contact = self._active_contact(case.client_reference, stated_by_contact_reference)
        if contact is None:
            return _err(
                "CONTACT_NOT_ACTIVE",
                f"Contact '{stated_by_contact_reference}' is not an ACTIVE contact of client "
                f"{case.client_reference}.",
                "stated_by_contact_reference",
            )
        live = [
            d
            for d in self._live_deliveries(deliverable.deliverable_reference)
            if d.recipient_contact_reference == stated_by_contact_reference
        ]
        if not live:
            return _err(
                "NO_LIVE_DELIVERY",
                f"No live delivery of {deliverable.deliverable_reference} to "
                f"{stated_by_contact_reference} exists; the reply must name the version the "
                "contact received.",
                "stated_by_contact_reference",
            )
        delivery = live[0]
        if self._live_responses(deliverable.deliverable_reference):
            return _err(
                "RESPONSE_ALREADY_RECORDED",
                f"A live client response already names "
                f"{deliverable.deliverable_reference}; void it before recording another.",
                "deliverable_version_reference",
            )
        if not isinstance(stated_at, str) or not stated_at.strip():
            return _err("INVALID_ARGUMENT", "stated_at must be an ISO 8601 date-time string.",
                        "stated_at")
        try:
            stated = _parse_instant(stated_at)
        except ValueError:
            return _err("INVALID_INSTANT", "stated_at must be an ISO 8601 date-time.", "stated_at")
        now = _now(self.config)
        if stated > now:
            return _err(
                "RESPONSE_IN_FUTURE",
                f"stated_at {stated_at} is after the desk clock {_iso_utc(now)}.",
                "stated_at",
            )
        if stated < _parse_instant(delivery.delivered_at):
            return _err(
                "RESPONSE_BEFORE_DELIVERY",
                f"stated_at {stated_at} precedes the delivery instant {delivery.delivered_at}.",
                "stated_at",
            )
        if reason_text is not None and not isinstance(reason_text, str):
            return _err("INVALID_ARGUMENT", "reason_text must be a string.", "reason_text")
        if affected_area is not None and not isinstance(affected_area, str):
            return _err("INVALID_ARGUMENT", "affected_area must be a string.", "affected_area")
        if response_type == "ACCEPTANCE":
            if request_category is not None:
                return _err(
                    "CATEGORY_NOT_ALLOWED",
                    "request_category applies only to a REVISION_REQUEST.",
                    "request_category",
                )
        else:
            if request_category is None or request_category not in REQUEST_CATEGORIES:
                return _err(
                    "REQUEST_CATEGORY_REQUIRED",
                    f"A revision request needs request_category, one of {REQUEST_CATEGORIES}.",
                    "request_category",
                )
            if not isinstance(reason_text, str) or not reason_text.strip():
                return _err(
                    "REASON_TEXT_REQUIRED",
                    "reason_text is required for a REVISION_REQUEST.",
                    "reason_text",
                )

        seq = self.config.response_seq
        while True:
            seq += 1
            reference = f"CR-{seq:04d}"
            if reference not in self.config.client_responses:
                break
        response = ClientResponse(
            response_reference=reference,
            case_reference=case.case_reference,
            deliverable_version_reference=deliverable.deliverable_reference,
            deliverable_version_number=deliverable.version_number,
            response_type=response_type,
            stated_by_contact_reference=contact.contact_reference,
            stated_by_name=contact.name,
            stated_at=_iso_utc(stated),
            stated_at_local=_iso_local(stated),
            received_at=_iso_utc(now),
            request_category=request_category if response_type == "REVISION_REQUEST" else None,
            reason_text=reason_text,
            affected_area=affected_area,
            status="OPEN",
        )
        responses = dict(self.config.client_responses)
        responses[reference] = response
        new_deliverable_status = (
            "ACCEPTED" if response_type == "ACCEPTANCE" else "REVISION_REQUESTED"
        )
        deliverables = dict(self.config.deliverables)
        deliverables[deliverable.deliverable_reference] = deliverable.model_copy(
            update={"status": new_deliverable_status}
        )
        case_status = "ACCEPTED" if response_type == "ACCEPTANCE" else "REVISION_REQUESTED"
        cases = dict(self.config.study_cases)
        cases[case.case_reference] = case.model_copy(update={"status": case_status})
        candidate = self.config.model_copy(
            update={
                "client_responses": responses,
                "deliverables": deliverables,
                "study_cases": cases,
                "response_seq": seq,
            }
        )
        self.config = MainModel(**candidate.model_dump())
        out = _response_out(response)
        out["deliverable_status"] = new_deliverable_status
        out["case_status"] = case_status
        return out

    @tool
    def void_client_response(
        self,
        case_reference: str,
        response_reference: str,
        void_reason_code: Literal[
            "RECORDED_IN_ERROR", "WRONG_RECIPIENT", "WRONG_CASE", "DUPLICATE"
        ],
        void_note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Void an acceptance or revision request recorded against the wrong version or person.

        Args:
            case_reference: Study case the reply concerns, CVT-2026-07.
            response_reference: Response to void, for example CR-0001, from
                get_deliverable_version.
            void_reason_code: RECORDED_IN_ERROR, WRONG_RECIPIENT, WRONG_CASE or DUPLICATE.
            void_note: What was wrong and which reply will be recorded instead.

        Returns:
            The voided response with the deliverable's and case's resulting statuses; an ADDRESSED
            response cannot be voided.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        response = self.config.client_responses.get(response_reference) if isinstance(
            response_reference, str
        ) else None
        if response is None or response.case_reference != case.case_reference:
            return _err(
                "RESPONSE_NOT_FOUND",
                f"No client response '{response_reference}' is recorded on case "
                f"{case.case_reference}.",
                "response_reference",
            )
        if response.status == "ADDRESSED":
            return _err(
                "RESPONSE_ALREADY_ADDRESSED",
                f"Response {response.response_reference} is ADDRESSED by "
                f"{response.addressed_by_deliverable_version_reference} and cannot be voided.",
                "response_reference",
            )
        if response.status != "OPEN":
            return _err(
                "RESPONSE_NOT_OPEN",
                f"Response {response.response_reference} is {response.status} and cannot be voided.",
                "response_reference",
            )
        if void_reason_code not in ("RECORDED_IN_ERROR", "WRONG_RECIPIENT", "WRONG_CASE",
                                    "DUPLICATE"):
            return _err(
                "INVALID_REASON_CODE",
                "void_reason_code must be RECORDED_IN_ERROR, WRONG_RECIPIENT, WRONG_CASE or "
                "DUPLICATE.",
                "void_reason_code",
            )
        now = _now(self.config)
        responses = dict(self.config.client_responses)
        responses[response.response_reference] = response.model_copy(
            update={
                "status": "VOID",
                "voided_at": _iso_utc(now),
                "void_reason_code": void_reason_code,
            }
        )
        deliverables = dict(self.config.deliverables)
        deliverable_status = None
        for row in self._deliverables_of(case.case_reference):
            if row.deliverable_reference == response.deliverable_version_reference:
                if row.status in ("ACCEPTED", "REVISION_REQUESTED"):
                    deliverables[row.deliverable_reference] = row.model_copy(
                        update={"status": "DELIVERED"}
                    )
                    deliverable_status = "DELIVERED"
                else:
                    deliverable_status = row.status
                break
        case_status = "OPEN"
        cases = dict(self.config.study_cases)
        if case.status in ("ACCEPTED", "REVISION_REQUESTED"):
            cases[case.case_reference] = case.model_copy(update={"status": "OPEN"})
        candidate = self.config.model_copy(
            update={
                "client_responses": responses,
                "deliverables": deliverables,
                "study_cases": cases,
            }
        )
        self.config = MainModel(**candidate.model_dump())
        return {
            "response_reference": response.response_reference,
            "status": "VOID",
            "void_reason_code": void_reason_code,
            "void_note": void_note,
            "voided_at": _iso_utc(now),
            "deliverable_version_reference": response.deliverable_version_reference,
            "deliverable_status": deliverable_status,
            "case_status": case_status,
        }

    @tool
    def void_deliverable(
        self,
        case_reference: str,
        version_number: int,
        void_reason_code: Literal["DUPLICATE", "RECORDED_IN_ERROR", "WRONG_CASE"],
        void_note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Void an assembled deliverable that was never delivered, so the mistake stays readable.

        Args:
            case_reference: Study case the deliverable belongs to, CVT-2026-07.
            version_number: Assembled deliverable version number to void, for example 1.
            void_reason_code: DUPLICATE, RECORDED_IN_ERROR or WRONG_CASE.
            void_note: What was wrong, for example 'Assembled with the stale deck binding'.

        Returns:
            The voided deliverable and any client request reopened because this version had
            addressed it; the version number is never reused and a delivered version is refused.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if not self._is_int(version_number):
            return _err("INVALID_ARGUMENT", "version_number must be an integer.",
                        "version_number")
        deliverable = self._deliverable_by_number(case.case_reference, version_number)
        if deliverable is None:
            return _err(
                "DELIVERABLE_NOT_FOUND",
                f"Deliverable version {version_number} was never assembled on case "
                f"{case.case_reference}.",
                "version_number",
            )
        if deliverable.status != "ASSEMBLED":
            if deliverable.status == "VOID":
                return _err(
                    "DELIVERABLE_ALREADY_VOID",
                    f"Deliverable {deliverable.deliverable_reference} is already VOID.",
                    "version_number",
                )
            return _err(
                "DELIVERABLE_DELIVERED",
                f"{deliverable.deliverable_reference} is {deliverable.status}; a delivered version "
                "is superseded through a new assembly, never voided.",
                "version_number",
            )
        if self._live_deliveries(deliverable.deliverable_reference):
            return _err(
                "DELIVERABLE_DELIVERED",
                f"{deliverable.deliverable_reference} has a live delivery; assemble a superseding "
                "version instead of voiding it.",
                "version_number",
            )
        if void_reason_code not in ("DUPLICATE", "RECORDED_IN_ERROR", "WRONG_CASE"):
            return _err(
                "INVALID_REASON_CODE",
                "void_reason_code must be DUPLICATE, RECORDED_IN_ERROR or WRONG_CASE.",
                "void_reason_code",
            )
        now = _now(self.config)
        deliverables = dict(self.config.deliverables)
        deliverables[deliverable.deliverable_reference] = deliverable.model_copy(
            update={
                "status": "VOID",
                "void_reason_code": void_reason_code,
                "void_note": void_note,
                "voided_at": _iso_utc(now),
            }
        )
        responses = dict(self.config.client_responses)
        reopened = None
        for row in self.config.client_responses.values():
            if (
                row.case_reference == case.case_reference
                and row.status == "ADDRESSED"
                and row.addressed_by_deliverable_version_reference
                == deliverable.deliverable_reference
            ):
                responses[row.response_reference] = row.model_copy(
                    update={
                        "status": "OPEN",
                        "addressed_by_deliverable_version_reference": None,
                        "resolution_reason": None,
                    }
                )
                reopened = row.response_reference
        candidate = self.config.model_copy(
            update={"deliverables": deliverables, "client_responses": responses}
        )
        self.config = MainModel(**candidate.model_dump())
        return {
            "deliverable_reference": deliverable.deliverable_reference,
            "version_number": deliverable.version_number,
            "status": "VOID",
            "void_reason_code": void_reason_code,
            "void_note": void_note,
            "voided_at": _iso_utc(now),
            "reopened_client_request_reference": reopened,
            "case_status": case.status,
        }

    # -- readback ---------------------------------------------------------

    @tool
    def get_deliverable_version(self, case_reference: str, version_number: int) -> Dict[str, object]:
        """Read one exact deliverable version with its deliveries and client responses.

        Args:
            case_reference: Study case identifier, CVT-2026-07.
            version_number: Deliverable version number to read, for example 1.

        Returns:
            The immutable deliverable with frozen citations and verified spec elements, the
            deliveries naming it and the client responses naming it (live and void), and whether it
            is the latest version.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if not self._is_int(version_number):
            return _err("INVALID_ARGUMENT", "version_number must be an integer.",
                        "version_number")
        deliverable = self._deliverable_by_number(case.case_reference, version_number)
        if deliverable is None:
            return _err(
                "DELIVERABLE_NOT_FOUND",
                f"Deliverable version {version_number} was never assembled on case "
                f"{case.case_reference}.",
                "version_number",
            )
        latest = self._latest_deliverable(case.case_reference)
        out = _deliverable_out(
            deliverable,
            latest is not None and latest.version_number == deliverable.version_number,
        )
        deliveries = sorted(
            (
                d
                for d in self.config.deliveries.values()
                if d.case_reference == case.case_reference
                and d.deliverable_version_reference == deliverable.deliverable_reference
            ),
            key=lambda d: d.delivery_reference,
        )
        responses = sorted(
            (
                r
                for r in self.config.client_responses.values()
                if r.case_reference == case.case_reference
                and r.deliverable_version_reference == deliverable.deliverable_reference
            ),
            key=lambda r: r.response_reference,
        )
        brief = self._brief(case.case_reference, deliverable.brief_version)
        out["cited_brief"] = {
            "version": deliverable.brief_version,
            "workbook_sheets": list(brief.editable_handover_spec.workbook.sheets),
            "deck_slide_count": brief.editable_handover_spec.deck.slide_count,
            "deliverable_due_date": brief.deliverable_due_date,
        }
        out["deliveries"] = [_delivery_out(d) for d in deliveries]
        out["client_responses"] = [_response_out(r) for r in responses]
        return out

    @tool
    def list_deliverable_versions(
        self,
        case_reference: str,
        status: Optional[
            Literal[
                "ASSEMBLED",
                "DELIVERED",
                "ACCEPTED",
                "REVISION_REQUESTED",
                "SUPERSEDED",
                "VOID",
            ]
        ] = None,
    ) -> Dict[str, object]:
        """List the deliverable versions on a case, newest first, with status and delivery state.

        Args:
            case_reference: Study case identifier, CVT-2026-07.
            status: Optional filter to ASSEMBLED, DELIVERED, ACCEPTED, REVISION_REQUESTED,
                SUPERSEDED or VOID.

        Returns:
            Rows with version, reference, status, cited brief, workbook and deck versions, due
            date, latest live delivery time, supersession fields, is_latest_version and the live
            response count, plus total.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if status is not None and status not in DELIVERABLE_STATUSES:
            return _err(
                "INVALID_STATUS",
                f"status '{status}' is not one of {DELIVERABLE_STATUSES}.",
                "status",
            )
        rows: List[Dict[str, object]] = []
        latest = self._latest_deliverable(case.case_reference)
        for deliverable in sorted(
            self._deliverables_of(case.case_reference),
            key=lambda d: d.version_number,
            reverse=True,
        ):
            if status is not None and deliverable.status != status:
                continue
            live = self._live_deliveries(deliverable.deliverable_reference)
            rows.append(
                {
                    "version_number": deliverable.version_number,
                    "deliverable_reference": deliverable.deliverable_reference,
                    "status": deliverable.status,
                    "brief_version": deliverable.brief_version,
                    "workbook_version_number": deliverable.workbook_version_number,
                    "deck_version_number": deliverable.deck_version_number,
                    "due_date": deliverable.due_date,
                    "assembled_at": deliverable.assembled_at,
                    "delivered_at": live[-1].delivered_at if live else None,
                    "delivered_late": live[-1].delivered_late if live else None,
                    "supersedes_version_number": deliverable.supersedes_version_number,
                    "supersession_reason_code": deliverable.supersession_reason_code,
                    "superseded_by_version_number": deliverable.superseded_by_version_number,
                    "is_latest_version": latest is not None
                    and latest.version_number == deliverable.version_number,
                    "live_response_count": len(
                        self._live_responses(deliverable.deliverable_reference)
                    ),
                }
            )
        return {
            "case_reference": case.case_reference,
            "current_brief_version": case.current_brief_version,
            "deliverables": rows,
            "total": len(rows),
        }

    @tool
    def list_client_responses(
        self,
        case_reference: str,
        status: Optional[Literal["OPEN", "ADDRESSED", "WITHDRAWN", "VOID"]] = None,
        response_type: Optional[Literal["ACCEPTANCE", "REVISION_REQUEST"]] = None,
    ) -> Dict[str, object]:
        """List the client's recorded replies for a case, newest stated first.

        Args:
            case_reference: Study case identifier, CVT-2026-07.
            status: Optional filter to OPEN, ADDRESSED, WITHDRAWN or VOID.
            response_type: Optional filter to ACCEPTANCE or REVISION_REQUEST.

        Returns:
            Rows with reference, type, deliverable version, stating contact, stated and local
            times, category, reason, affected area, status and the addressing deliverable, plus
            total; empty when the client has not replied.
        """
        if not isinstance(case_reference, str) or not case_reference.strip():
            return _err("INVALID_ARGUMENT", "case_reference must be a non-blank string.",
                        "case_reference")
        case = self._case(case_reference)
        if case is None:
            return _err(
                "CASE_NOT_FOUND",
                f"No study case matches case_reference '{case_reference}'.",
                "case_reference",
            )
        if status is not None and status not in CLIENT_RESPONSE_STATUSES:
            return _err(
                "INVALID_STATUS",
                f"status '{status}' is not one of {CLIENT_RESPONSE_STATUSES}.",
                "status",
            )
        if response_type is not None and response_type not in RESPONSE_TYPES:
            return _err(
                "INVALID_RESPONSE_TYPE",
                f"response_type '{response_type}' is not one of {RESPONSE_TYPES}.",
                "response_type",
            )
        rows = [
            r
            for r in self.config.client_responses.values()
            if r.case_reference == case.case_reference
            and (status is None or r.status == status)
            and (response_type is None or r.response_type == response_type)
        ]
        rows.sort(key=lambda r: (_parse_instant(r.stated_at), r.response_reference), reverse=True)
        return {
            "case_reference": case.case_reference,
            "responses": [_response_out(r) for r in rows],
            "total": len(rows),
        }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed and Advance edits against the study desk's domain invariants."""
    before_model = MainModel(**(before or {}))
    after_model = MainModel(**(after or {}))

    for reference, contact in after_model.contacts.items():
        if contact.contact_reference != reference:
            raise ValueError(
                f"Contact {reference}: field contact_reference must equal its key "
                f"'{reference}', not '{contact.contact_reference}'."
            )
        if contact.client_reference not in after_model.clients:
            raise ValueError(
                f"Contact {reference}: field client_reference '{contact.client_reference}' is not "
                f"a known client; accepted values are {sorted(after_model.clients)}."
            )
        if contact.status == "SUPERSEDED":
            replacement = contact.superseded_by_contact_reference
            if replacement is None or replacement not in after_model.contacts:
                raise ValueError(
                    f"Contact {reference}: SUPERSEDED needs superseded_by_contact_reference "
                    f"naming an existing contact, not '{replacement}'."
                )
            if not contact.change_reason:
                raise ValueError(
                    f"Contact {reference}: field change_reason is required when the contact is "
                    "SUPERSEDED."
                )

    for case_reference, case in after_model.study_cases.items():
        if case.case_reference != case_reference:
            raise ValueError(
                f"Study case {case_reference}: field case_reference must equal its key."
            )
        if case.client_reference not in after_model.clients:
            raise ValueError(
                f"Study case {case_reference}: field client_reference "
                f"'{case.client_reference}' is not a known client; accepted values are "
                f"{sorted(after_model.clients)}."
            )
        issued = [
            b.version
            for b in after_model.brief_versions.values()
            if b.case_reference == case_reference
        ]
        if case.current_brief_version not in issued:
            raise ValueError(
                f"Study case {case_reference}: field current_brief_version "
                f"{case.current_brief_version} has no brief version; issued versions are "
                f"{sorted(issued)}."
            )

    for key, brief in after_model.brief_versions.items():
        if key != f"{brief.case_reference}|{brief.version}":
            raise ValueError(
                f"Brief {key}: the key must be '<case_reference>|<version>', matching "
                f"'{brief.case_reference}|{brief.version}'."
            )
        if brief.case_reference not in after_model.study_cases:
            raise ValueError(
                f"Brief {key}: field case_reference '{brief.case_reference}' is not a known study "
                f"case; accepted values are {sorted(after_model.study_cases)}."
            )
        if brief.recipient_contact_reference not in after_model.contacts:
            raise ValueError(
                f"Brief {key}: field recipient_contact_reference "
                f"'{brief.recipient_contact_reference}' is not a known contact."
            )
        for table in brief.editable_handover_spec.workbook.required_tables:
            if table.sheet_name not in brief.editable_handover_spec.workbook.sheets:
                raise ValueError(
                    f"Brief {key}: required table '{table.table_name}' names sheet "
                    f"'{table.sheet_name}', which is not in the sheet list "
                    f"{brief.editable_handover_spec.workbook.sheets}."
                )

    for reference, citation in after_model.workbook_citations.items():
        if citation.case_reference not in after_model.study_cases:
            raise ValueError(
                f"Workbook citation {reference}: field case_reference "
                f"'{citation.case_reference}' is not a known study case."
            )
    for reference, citation in after_model.deck_citations.items():
        if citation.case_reference not in after_model.study_cases:
            raise ValueError(
                f"Deck citation {reference}: field case_reference '{citation.case_reference}' is "
                "not a known study case."
            )
        bound = citation.bound_workbook_version_reference
        if bound not in after_model.workbook_citations:
            raise ValueError(
                f"Deck citation {reference}: field bound_workbook_version_reference '{bound}' is "
                f"not a recorded workbook citation; accepted values are "
                f"{sorted(after_model.workbook_citations)}."
            )

    before_deliverables = before_model.deliverables
    for reference, deliverable in after_model.deliverables.items():
        if deliverable.case_reference not in after_model.study_cases:
            raise ValueError(
                f"Deliverable {reference}: field case_reference '{deliverable.case_reference}' is "
                "not a known study case."
            )
        if deliverable.workbook_version_reference not in after_model.workbook_citations:
            raise ValueError(
                f"Deliverable {reference}: field workbook_version_reference "
                f"'{deliverable.workbook_version_reference}' is not a recorded workbook citation."
            )
        if deliverable.deck_version_reference not in after_model.deck_citations:
            raise ValueError(
                f"Deliverable {reference}: field deck_version_reference "
                f"'{deliverable.deck_version_reference}' is not a recorded deck citation."
            )
        if deliverable.handover_check_findings:
            raise ValueError(
                f"Deliverable {reference}: field handover_check_findings must be empty; a coded "
                "finding refuses assembly, so only a clean check may be stored."
            )
        original = before_deliverables.get(reference)
        if original is not None:
            for field in (
                "brief_version",
                "workbook_version_reference",
                "deck_version_reference",
                "version_number",
                "due_date",
                "assembled_at",
            ):
                if getattr(original, field) != getattr(deliverable, field):
                    raise ValueError(
                        f"Deliverable {reference}: field {field} is frozen at assembly and cannot "
                        f"change from '{getattr(original, field)}' to "
                        f"'{getattr(deliverable, field)}'; supersede the version instead."
                    )

    before_deliveries = before_model.deliveries
    for reference, record in after_model.deliveries.items():
        if record.deliverable_version_reference not in after_model.deliverables:
            raise ValueError(
                f"Delivery {reference}: field deliverable_version_reference "
                f"'{record.deliverable_version_reference}' is not an assembled deliverable."
            )
        if record.recipient_contact_reference not in after_model.contacts:
            raise ValueError(
                f"Delivery {reference}: field recipient_contact_reference "
                f"'{record.recipient_contact_reference}' is not a known contact."
            )
        original = before_deliveries.get(reference)
        if original is not None and original.status == "RECORDED" and record.status == "VOID":
            if self_live_response(after_model, reference):
                raise ValueError(
                    f"Delivery {reference}: a live client response still names "
                    f"{record.deliverable_version_reference}; void that response first."
                )

    for reference, response in after_model.client_responses.items():
        if response.deliverable_version_reference not in after_model.deliverables:
            raise ValueError(
                f"Client response {reference}: field deliverable_version_reference "
                f"'{response.deliverable_version_reference}' is not an assembled deliverable."
            )
        if response.stated_by_contact_reference not in after_model.contacts:
            raise ValueError(
                f"Client response {reference}: field stated_by_contact_reference "
                f"'{response.stated_by_contact_reference}' is not a known contact."
            )
        if response.status == "ADDRESSED":
            addressing = response.addressed_by_deliverable_version_reference
            if addressing is None or addressing not in after_model.deliverables:
                raise ValueError(
                    f"Client response {reference}: ADDRESSED needs "
                    f"addressed_by_deliverable_version_reference naming an assembled deliverable, "
                    f"not '{addressing}'."
                )


def self_live_response(model: MainModel, delivery_reference: str) -> bool:
    record = model.deliveries.get(delivery_reference)
    if record is None:
        return False
    for response in model.client_responses.values():
        if (
            response.deliverable_version_reference == record.deliverable_version_reference
            and response.status in ("OPEN", "ADDRESSED")
        ):
            return True
    return False


DATABASE_SCHEMA = [
    ClientOrganization,
    ClientContact,
    StudyCase,
    ZoneScopeEntry,
    RatingScale,
    RequiredTable,
    WorkbookSpec,
    DeckSlideSpec,
    DeckSpec,
    EditableHandoverSpec,
    BriefVersion,
    ResultSetCitation,
    SheetDetail,
    WorkbookVersionCitation,
    SlideDeclaration,
    DeckVersionCitation,
    HandoverFinding,
    DeliverableVersion,
    DeliveryRecord,
    ClientResponse,
    MainModel,
]


TOOL_CLASS = StudyDesk

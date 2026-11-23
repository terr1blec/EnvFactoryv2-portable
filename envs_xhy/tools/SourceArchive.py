from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Closed catalogs (module level reference data)
# ---------------------------------------------------------------------------

DOCUMENT_KINDS = [
    "harbor_commission_report",
    "city_directory",
    "plat_map",
    "newspaper_issue",
    "photograph",
    "postcard",
    "manuscript_ledger",
    "oral_history_transcript",
    "pamphlet",
    "typescript_study",
]

ACCESS_CONDITIONS = [
    "open",
    "reading_room_only",
    "donor_restricted",
    "closed_period",
    "unprocessed",
]

REVISION_KINDS = [
    "original_item",
    "issuer_reissue",
    "corrected_scan",
    "replacement_copy",
]

SUPERSESSION_REASONS = [
    "issuer_reissue",
    "corrected_scan",
    "replacement_copy",
    "additional_pages_found",
    "wrong_file_replaced",
]

RETIREMENT_REASONS = [
    "issuer_retraction",
    "registered_in_error",
    "donor_withdrawal",
    "unrecoverable_damage",
    "deaccessioned",
]

FINDINGS = ["supports", "challenges", "inconclusive"]

CLAIM_ELEMENTS = ["maker", "date_of_making", "place_of_making", "provenance"]

REFUSAL_REASONS = [
    "donor_restriction",
    "closure_period",
    "unprocessed_collection",
    "condition_too_fragile",
    "rights_holder_refusal",
]

ANCHOR_TYPES = ["page", "page_line_range", "plate_image_region"]

WITHDRAWAL_REASONS = [
    "source_does_not_support",
    "claim_withdrawn",
    "recorded_in_error",
    "duplicate_of_other_check",
]

CHECK_CORRECTION_REASONS = [
    "miskeyed_anchor",
    "miskeyed_peer_identity",
    "miskeyed_wording",
    "misstated_claim",
    "misstated_finding",
    "other_archivist_correction",
]

DOCUMENT_CORRECTION_REASONS = [
    "cataloguing_error",
    "donor_information",
    "issuer_information",
    "binding_correction",
    "access_condition_change",
]

REQUESTER_ROLES = ["curator", "librarian", "registrar"]

PURPOSES = ["attribution_verification", "label_research", "provenance_research"]

PRINTED_KINDS = [
    "harbor_commission_report",
    "city_directory",
    "plat_map",
    "newspaper_issue",
    "pamphlet",
    "typescript_study",
]

UNIQUE_KINDS = [
    "photograph",
    "postcard",
    "manuscript_ledger",
    "oral_history_transcript",
]

COLLECTIONS = [
    {"collection_reference": "PA-LH-HCR", "title": "Port Agnes Harbor Commission records"},
    {"collection_reference": "PA-LH-CEP", "title": "City Engineer plat books"},
    {"collection_reference": "PA-LH-SDB", "title": "Sorensen & Dahl boatyard papers"},
    {"collection_reference": "PA-LH-PAR", "title": "Port Agnes Register newspaper morgue"},
    {"collection_reference": "PA-LH-HPS", "title": "Harbor photographic survey"},
]

COLLECTION_CODES = [c["collection_reference"] for c in COLLECTIONS]

CHECK_STATUSES = ["citable", "stale", "replaced", "withdrawn"]

STATUS_REASON_CODES = [
    "source_revision_superseded",
    "source_document_retired",
    "replaced_by_recheck",
    "withdrawn_by_archivist",
]

ARCHIVIST = "archivist@pa-library.local"
LOCAL_TZ = timezone(timedelta(hours=-5))

HASH_RE = re.compile(r"^[0-9a-f]{64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
XYWH_RE = re.compile(r"^#?xywh=(\d+),(\d+),(\d+),(\d+)$")
XYWH_PLAIN_RE = re.compile(r"^\d+,\d+,\d+,\d+$")
PCT_RE = re.compile(r"^pct:\d+(?:\.\d+)?,\d+(?:\.\d+)?,\d+(?:\.\d+)?,\d+(?:\.\d+)?$")

WHITESPACE_RE = re.compile(r"\s+")


def _norm_text(value: str) -> str:
    return WHITESPACE_RE.sub(" ", value).strip().lower()


def _valid_region(value: str) -> bool:
    return value in ("full", "square") or bool(
        XYWH_RE.match(value) or PCT_RE.match(value) or XYWH_PLAIN_RE.match(value)
    )


def _region_key(value: str) -> str:
    if value in ("full", "square"):
        return value
    match = XYWH_RE.match(value)
    if match:
        return ",".join(match.groups())
    return value


class Refusal(Exception):
    """A controlled business refusal; nothing is written to state."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


AnchorInput = Dict[str, Union[str, int, bool, float, None]]
RevisionInput = Dict[str, Union[str, int, bool, float, None, List[AnchorInput]]]


def _parse_date(value: str, field: str) -> date:
    """Parse a strict YYYY-MM-DD calendar date."""
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD form; got {value!r}.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a real calendar date in YYYY-MM-DD form; got {value!r}.")
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a calendar date in YYYY-MM-DD form; got {value!r}.")
    return parsed


def _parse_instant(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=LOCAL_TZ)
    return dt.astimezone(LOCAL_TZ)


def _local_date(instant: str) -> date:
    return _parse_instant(instant).date()


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------

class CorrectionEntry(BaseModel):
    correction_index: int
    reason_code: str
    note: str
    changed_fields: List[str] = Field(default_factory=list)
    prior_values: Dict[str, Union[str, int, bool, List[str], None]] = Field(default_factory=dict)
    at: str


class CheckEvent(BaseModel):
    event: str
    at: str
    reason_code: Optional[str] = None
    note: Optional[str] = None


class AnchorPassage(BaseModel):
    anchor_id: str
    revision_id: str
    anchor_type: Literal["page", "page_line_range", "plate_image_region"]
    page_label: Optional[str] = None
    page_number: Optional[int] = None
    line_start: Optional[int] = None
    line_end: Optional[int] = None
    plate_label: Optional[str] = None
    figure_label: Optional[str] = None
    image_region: Optional[str] = None
    heading: Optional[str] = None
    text: Optional[str] = None
    caption: Optional[str] = None
    is_illustration: bool = False


class SourceRevision(BaseModel):
    revision_id: str
    source_reference: str
    revision_number: int = Field(ge=1)
    revision_kind: Literal["original_item", "issuer_reissue", "corrected_scan", "replacement_copy"]
    issued_date: str
    received_at: str
    file_hash: str
    file_name: str
    page_count: int = Field(ge=0)
    plate_count: int = Field(ge=0)
    anchor_coverage_summary: str
    change_summary: Optional[str] = None
    status: Literal["current", "superseded"] = "current"
    superseded_at: Optional[str] = None
    superseded_by_revision_id: Optional[str] = None
    supersession_reason_code: Optional[str] = None


class SourceDocument(BaseModel):
    source_reference: str
    former_references: List[str] = Field(default_factory=list)
    collection_reference: str
    series_title: Optional[str] = None
    title: str
    creator_name_as_printed: str
    issuing_body: Optional[str] = None
    document_kind: Literal[
        "harbor_commission_report",
        "city_directory",
        "plat_map",
        "newspaper_issue",
        "photograph",
        "postcard",
        "manuscript_ledger",
        "oral_history_transcript",
        "pamphlet",
        "typescript_study",
    ]
    dates_of_creation_display: str
    date_earliest: Optional[str] = None
    date_latest: Optional[str] = None
    place_of_creation: Optional[str] = None
    extent: str
    language_code: str = "en"
    publisher_or_printer_note: Optional[str] = None
    edition_statement_note: Optional[str] = None
    library_work_id: Optional[str] = None
    library_author_id: Optional[str] = None
    library_edition_id: Optional[str] = None
    access_condition_code: Literal[
        "open",
        "reading_room_only",
        "donor_restricted",
        "closed_period",
        "unprocessed",
    ]
    closure_until: Optional[str] = None
    access_note: Optional[str] = None
    rights_note: Optional[str] = None
    reproduction_permitted: bool = False
    status: Literal["active", "retired"] = "active"
    retired_at: Optional[str] = None
    retirement_reason_code: Optional[str] = None
    retirement_note: Optional[str] = None
    reinstated_at: Optional[str] = None
    current_revision_id: str
    revision_count: int = Field(ge=1)
    catalogued_at: str
    updated_at: str
    corrections: List[CorrectionEntry] = Field(default_factory=list)


class AccessDecision(BaseModel):
    access_decision_reference: str
    source_reference: str
    requester_name: str
    requester_role: Literal["curator", "librarian", "registrar"]
    purpose: Literal["attribution_verification", "label_research", "provenance_research"]
    decision: Literal["granted", "refused"]
    valid_from: str
    valid_through: Optional[str] = None
    refusal_reason_code: Optional[str] = None
    first_consultation_date: Optional[str] = None
    note: Optional[str] = None
    decided_by: str
    decided_at: str


class PageAnchor(BaseModel):
    page_label: Optional[str] = None
    line_start: Optional[int] = None
    line_end: Optional[int] = None


class ImageAnchor(BaseModel):
    plate_label: Optional[str] = None
    figure_label: Optional[str] = None
    image_region: Optional[str] = None


class CitationCheck(BaseModel):
    citation_check_reference: str
    object_number: str
    attribution_version: str
    claim_element: Literal["maker", "date_of_making", "place_of_making", "provenance"]
    claim_summary: str
    checked_wording: Optional[str] = None
    finding: Literal["supports", "challenges", "inconclusive"]
    document_language: str
    source_reference: str
    revision_id: str
    revision_number: int = Field(ge=1)
    anchor_type: Literal["page", "page_line_range", "plate_image_region"]
    page_anchor: Optional[PageAnchor] = None
    image_anchor: Optional[ImageAnchor] = None
    library_work_id: Optional[str] = None
    library_author_id: Optional[str] = None
    library_edition_id: Optional[str] = None
    opened_at: str
    checked_at: str
    checked_by: str
    status: Literal["citable", "stale", "replaced", "withdrawn"] = "citable"
    citable: bool = True
    status_reason_code: Optional[str] = None
    replaces_check_reference: Optional[str] = None
    replaced_by_check_reference: Optional[str] = None
    corrections: List[CorrectionEntry] = Field(default_factory=list)
    events: List[CheckEvent] = Field(default_factory=list)


class OpenEvent(BaseModel):
    open_event_id: str
    revision_id: str
    source_reference: str
    anchor_id: str
    anchor_type: Literal["page", "page_line_range", "plate_image_region"]
    page_label: Optional[str] = None
    line_start: Optional[int] = None
    line_end: Optional[int] = None
    plate_label: Optional[str] = None
    image_region: Optional[str] = None
    opened_at: str


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    documents: Dict[str, SourceDocument] = Field(default_factory=dict)
    revisions: Dict[str, SourceRevision] = Field(default_factory=dict)
    anchors: Dict[str, AnchorPassage] = Field(default_factory=dict)
    access_decisions: Dict[str, AccessDecision] = Field(default_factory=dict)
    citation_checks: Dict[str, CitationCheck] = Field(default_factory=dict)
    open_events: Dict[str, OpenEvent] = Field(default_factory=dict)
    access_decision_seq: int = 0
    citation_check_seq: int = 0
    open_event_seq: int = 0


AUTHORING_POLICY = {
    "seed": [
        "/documents",
        "/revisions",
        "/anchors",
        "/access_decisions",
        "/citation_checks",
    ],
    "advance": ["/open_events"],
    "protected": [
        "/current_time",
        "/access_decision_seq",
        "/citation_check_seq",
        "/open_event_seq",
        "/documents/*/source_reference",
        "/revisions/*/revision_id",
        "/anchors/*/anchor_id",
        "/citation_checks/*/citation_check_reference",
        "/open_events/*/open_event_id",
    ],
    "collections": {
        "/documents": {"key": "source_reference"},
        "/revisions": {"key": "revision_id"},
        "/anchors": {"key": "anchor_id"},
        "/access_decisions": {"key": "access_decision_reference", "counter": "/access_decision_seq"},
        "/citation_checks": {"key": "citation_check_reference", "counter": "/citation_check_seq"},
        "/open_events": {"key": "open_event_id", "counter": "/open_event_seq"},
    },
}


# ---------------------------------------------------------------------------
# Opening holdings (single revision each, no checks and no access decisions)
# ---------------------------------------------------------------------------

def _h(tag: str) -> str:
    return (tag * 64)[:64]


_SEED: List[dict] = [
    {
        "doc": dict(
            source_reference="PA-LH-HCR-0001",
            collection_reference="PA-LH-HCR",
            series_title="Annual reports",
            title="Annual report of the Harbor Commission of Port Agnes, 1911",
            creator_name_as_printed="Port Agnes Harbor Commission",
            issuing_body="City of Port Agnes",
            document_kind="harbor_commission_report",
            dates_of_creation_display="1911",
            date_earliest="1911-01-01",
            date_latest="1911-12-31",
            place_of_creation="Port Agnes, Minnesota",
            extent="42 p.",
            language_code="en",
            publisher_or_printer_note="Register Job Office, Port Agnes",
            former_references=["HCR-1911"],
            access_condition_code="open",
            rights_note="Public domain.",
            reproduction_permitted=True,
        ),
        "revision": dict(
            revision_kind="original_item",
            issued_date="1911-01-01",
            file_hash=_h("9c2b6f0d5a7e4c1183bd20f6a4e59c7d"),
            file_name="hcr_1911_annual_report.pdf",
            page_count=42,
            plate_count=0,
        ),
        "anchors": [
            dict(anchor_type="page", page_label="p. 1", page_number=1, heading="Title page",
                 text="Annual report of the Harbor Commission of Port Agnes for the year 1911. Printed by the Register Job Office, Port Agnes, Minnesota."),
            dict(anchor_type="page_line_range", page_label="p. 12", page_number=12,
                 line_start=4, line_end=9, heading="Wharf repairs",
                 text="The north wharf was repaired during the summer of 1911 under the direction of the harbor master, and the cost was charged to the wharf fund."),
            dict(anchor_type="page_line_range", page_label="p. 27", page_number=27,
                 line_start=2, line_end=7, heading="Ferry service",
                 text="The launch Annie M. carried passengers between the east slip and the west slip throughout the season, running under charter to the commission."),
        ],
    },
    {
        "doc": dict(
            source_reference="PA-LH-SDB-0003",
            collection_reference="PA-LH-SDB",
            series_title="Boatyard ledgers",
            title="Sorensen & Dahl boatyard ledger, 1908-1916",
            creator_name_as_printed="Sorensen & Dahl",
            document_kind="manuscript_ledger",
            dates_of_creation_display="1908-1916",
            date_earliest="1908-01-01",
            date_latest="1916-12-31",
            place_of_creation="Port Agnes, Minnesota",
            extent="1 v. (unpaged)",
            language_code="en",
            former_references=["SDB-LEDGER-1"],
            access_condition_code="donor_restricted",
            access_note="Donor family restricts consultation of the ledger.",
            rights_note="Donor retains literary rights; citation permitted.",
            reproduction_permitted=False,
        ),
        "revision": dict(
            revision_kind="original_item",
            issued_date="1916-12-31",
            file_hash=_h("1a4d7c39e2b58f6017cd93ae5b28f4d1"),
            file_name="sdb_ledger_1908_1916.pdf",
            page_count=180,
            plate_count=0,
        ),
        "anchors": [
            dict(anchor_type="page_line_range", page_label="p. 44", page_number=44,
                 line_start=1, line_end=6, heading="Launch accounts",
                 text="Annie M., launch, 1910. Built by Sorensen & Dahl, boatbuilders, for the harbor ferry service. Final payment received 14 November 1910."),
            dict(anchor_type="page", page_label="p. 51", page_number=51, heading="Suppliers",
                 text="Oak planking, iron knees, and copper fastenings purchased from the Port Agnes Hardware Company for the launch Annie M."),
        ],
    },
    {
        "doc": dict(
            source_reference="PA-LH-CEP-0014",
            collection_reference="PA-LH-CEP",
            series_title="Plat books",
            title="City Engineer plat book, sheet 14, harbor district",
            creator_name_as_printed="Office of the City Engineer",
            issuing_body="City of Port Agnes",
            document_kind="plat_map",
            dates_of_creation_display="1923",
            date_earliest="1923-01-01",
            date_latest="1923-12-31",
            place_of_creation="Port Agnes, Minnesota",
            extent="1 sheet; 61 x 92 cm",
            language_code="en",
            former_references=["CEP-PLAT-14"],
            access_condition_code="open",
            rights_note="Public domain.",
            reproduction_permitted=True,
        ),
        "revision": dict(
            revision_kind="original_item",
            issued_date="1923-05-01",
            file_hash=_h("3f1a82bd74c0693ea5d20b8f6c41e97d"),
            file_name="cep_plat_14_1923.tif",
            page_count=1,
            plate_count=1,
        ),
        "anchors": [
            dict(anchor_type="plate_image_region", plate_label="Sheet 14",
                 figure_label="Harbor district, north wharves", image_region="1240,380,900,420",
                 heading="Harbor district", is_illustration=True,
                 caption="Sheet 14, harbor district, showing the north wharves and the ferry slips, Port Agnes, 1923."),
            dict(anchor_type="plate_image_region", plate_label="Sheet 14", figure_label="Legend",
                 image_region="pct:5,80,30,15", heading="Legend", is_illustration=True,
                 caption="Legend: wharf lines, bulkhead lines, and riparian lots."),
        ],
    },
    {
        "doc": dict(
            source_reference="PA-LH-HPS-0002",
            collection_reference="PA-LH-HPS",
            series_title="Docks and wharves",
            title="Ferry slip at the east dock, Port Agnes",
            creator_name_as_printed="Unknown",
            document_kind="photograph",
            dates_of_creation_display="ca. 1912",
            date_earliest="1911-01-01",
            date_latest="1913-12-31",
            place_of_creation="Port Agnes, Minnesota",
            extent="1 photograph: b&w; 13 x 18 cm",
            language_code="en",
            access_condition_code="open",
            rights_note="Public domain.",
            reproduction_permitted=True,
        ),
        "revision": dict(
            revision_kind="original_item",
            issued_date="1912-06-01",
            file_hash=_h("6d90c1f8a34b72e05c9e8d1a47f3b206"),
            file_name="hps_east_dock_1912.tif",
            page_count=1,
            plate_count=1,
        ),
        "anchors": [
            dict(anchor_type="plate_image_region", plate_label="Plate 7",
                 figure_label="Ferry slip, east dock", image_region="1240,380,900,420",
                 heading="East dock", is_illustration=True,
                 caption="Ferry slip at the east dock, Port Agnes, ca. 1912. The launch Annie M. at the wharf."),
        ],
    },
    {
        "doc": dict(
            source_reference="PA-LH-PAR-0002",
            collection_reference="PA-LH-PAR",
            series_title="Newspaper morgue",
            title="Port Agnes Register, 14 March 1911",
            creator_name_as_printed="Port Agnes Register",
            issuing_body="Port Agnes Register Company",
            document_kind="newspaper_issue",
            dates_of_creation_display="1911-03-14",
            date_earliest="1911-03-14",
            date_latest="1911-03-14",
            place_of_creation="Port Agnes, Minnesota",
            extent="8 p.",
            language_code="en",
            publisher_or_printer_note="Port Agnes Register Company",
            access_condition_code="open",
            rights_note="Public domain.",
            reproduction_permitted=True,
        ),
        "revision": dict(
            revision_kind="original_item",
            issued_date="1911-03-14",
            file_hash=_h("a71f3c0e95b26d48f1c7a03b8e52d694"),
            file_name="par_1911_03_14.pdf",
            page_count=8,
            plate_count=0,
        ),
        "anchors": [
            dict(anchor_type="page_line_range", page_label="p. 3", page_number=3,
                 line_start=12, line_end=18, heading="Launch notes",
                 text="The launch Annie M. was built by Sorensen & Dahl, boatbuilders, in the winter of 1910 and ran the harbor ferry until 1919."),
            dict(anchor_type="page", page_label="p. 3", page_number=3, heading="Marine notes",
                 text="Harbor commission meets Tuesday. Dredging of the east slip continues under the engineer's direction."),
        ],
    },
    {
        "doc": dict(
            source_reference="PA-LH-SDB-0004",
            collection_reference="PA-LH-SDB",
            series_title="Daybooks",
            title="Sorensen & Dahl daybook fragment, 1911",
            creator_name_as_printed="Sorensen & Dahl",
            document_kind="manuscript_ledger",
            dates_of_creation_display="1911",
            date_earliest="1911-01-01",
            date_latest="1911-12-31",
            place_of_creation="Port Agnes, Minnesota",
            extent="1 folder (12 p.)",
            language_code="en",
            access_condition_code="reading_room_only",
            access_note="Consult in the local-history room only.",
            rights_note="Citation permitted.",
            reproduction_permitted=False,
        ),
        "revision": dict(
            revision_kind="original_item",
            issued_date="1911-12-31",
            file_hash=_h("c04e7b2f8d19a653e0b7c41f95d2863a"),
            file_name="sdb_daybook_1911.pdf",
            page_count=12,
            plate_count=0,
        ),
        "anchors": [
            dict(anchor_type="page_line_range", page_label="p. 2", page_number=2,
                 line_start=1, line_end=5, heading="Repairs",
                 text="Repairs to the launch Annie M., April 1911: new oak garboard strake fitted at the Sorensen & Dahl yard."),
        ],
    },
    {
        "doc": dict(
            source_reference="PA-LH-HCR-0002",
            collection_reference="PA-LH-HCR",
            series_title="Printed rules",
            title="Rules and regulations for the harbor of Port Agnes, 1909",
            creator_name_as_printed="Port Agnes Harbor Commission",
            issuing_body="City of Port Agnes",
            document_kind="pamphlet",
            dates_of_creation_display="1909",
            date_earliest="1909-01-01",
            date_latest="1909-12-31",
            place_of_creation="Port Agnes, Minnesota",
            extent="16 p.",
            language_code="en",
            access_condition_code="open",
            rights_note="Public domain.",
            reproduction_permitted=True,
        ),
        "revision": dict(
            revision_kind="original_item",
            issued_date="1909-04-01",
            file_hash=_h("2b8f4e61d9073ca5b7e10f42a6c9d385"),
            file_name="hcr_1909_harbor_rules.pdf",
            page_count=16,
            plate_count=0,
        ),
        "anchors": [
            dict(anchor_type="page_line_range", page_label="p. 5", page_number=5,
                 line_start=1, line_end=4, heading="Ferry regulations",
                 text="Ferry launches shall land passengers only at the slips designated by the harbor master."),
        ],
    },
]


def _coverage(anchors: List[AnchorPassage]) -> str:
    pages = sum(1 for a in anchors if a.anchor_type in ("page", "page_line_range"))
    images = sum(1 for a in anchors if a.anchor_type == "plate_image_region")
    parts: List[str] = []
    if pages:
        parts.append(f"{pages} page anchor" + ("s" if pages != 1 else ""))
    if images:
        parts.append(f"{images} image region" + ("s" if images != 1 else ""))
    return "; ".join(parts)


def _seed_state() -> MainModel:
    model = MainModel()
    now = model.current_time
    for spec in _SEED:
        doc_fields = dict(spec["doc"])
        ref = doc_fields["source_reference"]
        revision_id = f"{ref}-R1"
        anchors: List[AnchorPassage] = []
        for index, raw in enumerate(spec["anchors"], start=1):
            anchors.append(
                AnchorPassage(
                    anchor_id=f"{revision_id}-A{index:02d}",
                    revision_id=revision_id,
                    **raw,
                )
            )
        revision = SourceRevision(
            revision_id=revision_id,
            source_reference=ref,
            revision_number=1,
            received_at=now,
            anchor_coverage_summary=_coverage(anchors),
            status="current",
            **spec["revision"],
        )
        document = SourceDocument(
            **doc_fields,
            current_revision_id=revision_id,
            revision_count=1,
            catalogued_at=now,
            updated_at=now,
        )
        model.documents[ref] = document
        model.revisions[revision_id] = revision
        for anchor in anchors:
            model.anchors[anchor.anchor_id] = anchor
    return model


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: links, uniqueness and status copies."""
    model = MainModel(**after)
    former_seen: Dict[str, str] = {}
    edition_seen: Dict[str, str] = {}
    for ref, doc in model.documents.items():
        if doc.source_reference != ref:
            raise ValueError(
                f"documents[{ref}].source_reference is {doc.source_reference!r}; "
                f"a document row must be stored under its own source_reference."
            )
        for former in doc.former_references:
            if former in former_seen and former_seen[former] != ref:
                raise ValueError(
                    f"documents[{ref}].former_references contains {former!r}, already carried by "
                    f"{former_seen[former]}; legacy call numbers must be unique across all holdings."
                )
            former_seen[former] = ref
        if doc.library_edition_id and doc.status == "active":
            other = edition_seen.get(doc.library_edition_id)
            if other and other != ref:
                raise ValueError(
                    f"documents[{ref}].library_edition_id {doc.library_edition_id!r} is already bound to "
                    f"active document {other}; only one active document may carry an edition."
                )
            edition_seen[doc.library_edition_id] = ref
        if doc.access_condition_code == "closed_period" and not doc.closure_until:
            raise ValueError(
                f"documents[{ref}].closure_until is null while access_condition_code is closed_period; "
                f"supply the last closed local date (YYYY-MM-DD)."
            )
        if doc.access_condition_code not in ("closed_period", "donor_restricted") and doc.closure_until:
            raise ValueError(
                f"documents[{ref}].closure_until is set to {doc.closure_until!r} while access_condition_code "
                f"is {doc.access_condition_code!r}; closure dates belong only to closed_period (required) or "
                f"donor_restricted (optional) documents."
            )
        if doc.current_revision_id not in model.revisions:
            raise ValueError(
                f"documents[{ref}].current_revision_id {doc.current_revision_id!r} has no SourceRevision row; "
                f"add the revision or name an existing one."
            )
        current = model.revisions[doc.current_revision_id]
        if current.source_reference != ref:
            raise ValueError(
                f"documents[{ref}].current_revision_id points at {current.revision_id}, which belongs to "
                f"{current.source_reference}; a document may only name its own revision."
            )
        own = [r for r in model.revisions.values() if r.source_reference == ref]
        if doc.revision_count != len(own):
            raise ValueError(
                f"documents[{ref}].revision_count is {doc.revision_count} but {len(own)} revision rows exist; "
                f"set revision_count to the number of its revisions."
            )
        if current.status != "current":
            raise ValueError(
                f"documents[{ref}].current_revision_id {current.revision_id} has status {current.status!r}; "
                f"the named current revision must be current."
            )
    for rid, rev in model.revisions.items():
        if rev.revision_id != rid:
            raise ValueError(
                f"revisions[{rid}].revision_id is {rev.revision_id!r}; a revision row must be stored under its id."
            )
        if rev.source_reference not in model.documents:
            raise ValueError(
                f"revisions[{rid}].source_reference {rev.source_reference!r} is not a registered document; "
                f"register the document first or fix the reference."
            )
        if rev.status == "current":
            if rev.superseded_at or rev.superseded_by_revision_id or rev.supersession_reason_code:
                raise ValueError(
                    f"revisions[{rid}] is current but carries supersession fields; clear superseded_at, "
                    f"superseded_by_revision_id and supersession_reason_code."
                )
        else:
            if not rev.superseded_at or not rev.superseded_by_revision_id:
                raise ValueError(
                    f"revisions[{rid}] has status superseded but is missing superseded_at or "
                    f"superseded_by_revision_id; name the instant and the replacing revision."
                )
    for aid, anchor in model.anchors.items():
        if anchor.anchor_id != aid:
            raise ValueError(f"anchors[{aid}].anchor_id is {anchor.anchor_id!r}; store the row under its id.")
        if anchor.revision_id not in model.revisions:
            raise ValueError(
                f"anchors[{aid}].revision_id {anchor.revision_id!r} is not a revision; "
                f"an anchor must belong to an accessioned revision."
            )
    for dref, decision in model.access_decisions.items():
        if decision.access_decision_reference != dref:
            raise ValueError(
                f"access_decisions[{dref}].access_decision_reference is "
                f"{decision.access_decision_reference!r}; store the row under its reference."
            )
        if decision.source_reference not in model.documents:
            raise ValueError(
                f"access_decisions[{dref}].source_reference {decision.source_reference!r} is not a document; "
                f"decisions must concern a registered holding."
            )
        if decision.decision == "refused" and not decision.refusal_reason_code:
            raise ValueError(
                f"access_decisions[{dref}].refusal_reason_code is null for a refused decision; "
                f"supply one of the refusal reason codes."
            )
        if decision.decision == "granted" and decision.refusal_reason_code:
            raise ValueError(
                f"access_decisions[{dref}].refusal_reason_code is set on a granted decision; "
                f"clear it for grants."
            )
    for cref, check in model.citation_checks.items():
        if check.citation_check_reference != cref:
            raise ValueError(
                f"citation_checks[{cref}].citation_check_reference is "
                f"{check.citation_check_reference!r}; store the row under its reference."
            )
        if check.revision_id not in model.revisions:
            raise ValueError(
                f"citation_checks[{cref}].revision_id {check.revision_id!r} is not a revision; "
                f"a check binds an accessioned revision."
            )
        revision = model.revisions[check.revision_id]
        if revision.source_reference != check.source_reference:
            raise ValueError(
                f"citation_checks[{cref}].source_reference {check.source_reference!r} does not match "
                f"revision {check.revision_id} of {revision.source_reference!r}."
            )
        if check.citable != (check.status == "citable"):
            raise ValueError(
                f"citation_checks[{cref}].citable is {check.citable} while status is {check.status!r}; "
                f"citable must be true only for status citable."
            )
        if check.replaced_by_check_reference and check.replaced_by_check_reference not in model.citation_checks:
            raise ValueError(
                f"citation_checks[{cref}].replaced_by_check_reference "
                f"{check.replaced_by_check_reference!r} is not a check; name an existing replacement."
            )
    for oid, event in model.open_events.items():
        if event.open_event_id != oid:
            raise ValueError(f"open_events[{oid}].open_event_id is {event.open_event_id!r}; store by id.")
        if event.revision_id not in model.revisions:
            raise ValueError(
                f"open_events[{oid}].revision_id {event.revision_id!r} is not a revision; "
                f"an open event must name an accessioned revision."
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class SourceArchive:
    """Port Agnes Library local-history room archival evidence console."""

    def __init__(self, config: dict):
        if config:
            self.config = MainModel(**config)
        else:
            self.config = _seed_state()

    # -- plumbing ---------------------------------------------------------

    def _guard(self, fn, *args):
        try:
            return fn(*args)
        except Refusal as exc:
            return exc.envelope()
        except ValueError as exc:
            return {"error": {"code": "invalid_request", "message": str(exc), "field": None}}

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> date:
        return _local_date(self.config.current_time)

    def _need_str(self, value, field: str) -> str:
        if value is None:
            raise Refusal("missing_field", f"{field} is required.", field)
        if not isinstance(value, str):
            raise Refusal("invalid_type", f"{field} must be a string.", field)
        if not value.strip():
            raise Refusal("missing_field", f"{field} must not be blank.", field)
        return value

    def _opt_str(self, value, field: str) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise Refusal("invalid_type", f"{field} must be a string or null.", field)
        return value

    def _need_int(self, value, field: str, minimum: Optional[int] = None) -> int:
        if value is None:
            raise Refusal("missing_field", f"{field} is required.", field)
        if isinstance(value, bool) or not isinstance(value, int):
            raise Refusal("invalid_type", f"{field} must be an integer.", field)
        if minimum is not None and value < minimum:
            raise Refusal("invalid_value", f"{field} must be at least {minimum}.", field)
        return value

    def _opt_int(self, value, field: str, minimum: Optional[int] = None) -> Optional[int]:
        if value is None:
            return None
        return self._need_int(value, field, minimum)

    def _need_bool(self, value, field: str) -> bool:
        if value is None:
            raise Refusal("missing_field", f"{field} is required.", field)
        if not isinstance(value, bool):
            raise Refusal("invalid_type", f"{field} must be true or false.", field)
        return value

    def _need_date(self, value, field: str) -> str:
        if value is None:
            raise Refusal("missing_field", f"{field} is required.", field)
        if not isinstance(value, str):
            raise Refusal("invalid_type", f"{field} must be a date string.", field)
        try:
            return _parse_date(value, field).isoformat()
        except ValueError as exc:
            raise Refusal("invalid_date", str(exc), field)

    def _opt_date(self, value, field: str) -> Optional[str]:
        if value is None:
            return None
        return self._need_date(value, field)

    def _doc(self, source_reference):
        ref = self._need_str(source_reference, "source_reference")
        doc = self.config.documents.get(ref)
        if doc is None:
            raise Refusal(
                "source_not_found",
                f"No holding is registered under {ref}; use search_holdings to find a source reference.",
                "source_reference",
            )
        return doc

    def _rev(self, revision_id: str):
        rev = self.config.revisions.get(revision_id)
        if rev is None:
            raise Refusal(
                "revision_not_found",
                f"No revision {revision_id} is accessioned; read the document for its revision chain.",
                "revision_id",
            )
        return rev

    def _check(self, reference):
        ref = self._need_str(reference, "citation_check_reference")
        check = self.config.citation_checks.get(ref)
        if check is None:
            raise Refusal(
                "citation_check_not_found",
                f"No citation check {ref} is recorded; use list_citation_checks to find one.",
                "citation_check_reference",
            )
        return check

    # -- anchor helpers ---------------------------------------------------

    def _anchors_for(self, revision_id: str) -> List[AnchorPassage]:
        return sorted(
            (a for a in self.config.anchors.values() if a.revision_id == revision_id),
            key=lambda a: a.anchor_id,
        )

    def _resolve_anchor(
        self,
        revision_id: str,
        anchor_id: Optional[str],
        page_label: Optional[str],
        line_start: Optional[int],
        line_end: Optional[int],
        plate_label: Optional[str],
        image_region: Optional[str],
    ) -> AnchorPassage:
        anchors = self._anchors_for(revision_id)
        if anchor_id is not None:
            for anchor in anchors:
                if anchor.anchor_id == anchor_id:
                    return anchor
            raise Refusal(
                "anchor_not_in_coverage",
                f"Anchor {anchor_id} is not in the coverage of revision {revision_id}; "
                f"read the document's anchor coverage for its anchor_ids.",
                "anchor_id",
            )
        candidates = list(anchors)
        if page_label is not None:
            candidates = [a for a in candidates if a.page_label == page_label]
        if plate_label is not None:
            candidates = [a for a in candidates if a.plate_label == plate_label]
        if image_region is not None:
            key = _region_key(image_region)
            candidates = [a for a in candidates if a.image_region and _region_key(a.image_region) == key]
        if line_start is not None:
            wanted_end = line_end if line_end is not None else line_start
            candidates = [
                a
                for a in candidates
                if a.line_start is not None
                and a.line_end is not None
                and a.line_start <= line_start
                and a.line_end >= wanted_end
            ]
        if not candidates:
            raise Refusal(
                "anchor_not_in_coverage",
                f"No anchor of revision {revision_id} matches the requested page, plate, region or lines; "
                f"read the document's anchor coverage for the available anchors.",
                "anchor_id",
            )
        if line_start is not None:
            for anchor in candidates:
                if anchor.anchor_type == "page_line_range":
                    return anchor
        return candidates[0]

    def _passage_text(self, anchor: AnchorPassage) -> str:
        if anchor.anchor_type == "plate_image_region":
            return anchor.caption or ""
        return anchor.text or ""

    def _wording_in_passage(self, anchor: AnchorPassage, wording: str) -> bool:
        needle = _norm_text(wording)
        if not needle:
            return False
        return needle in _norm_text(self._passage_text(anchor))

    def _covering_open(self, revision_id: str, anchor_id: str) -> Optional[OpenEvent]:
        matches = [
            e
            for e in self.config.open_events.values()
            if e.revision_id == revision_id and e.anchor_id == anchor_id
        ]
        if not matches:
            return None
        matches.sort(key=lambda e: (e.opened_at, e.open_event_id))
        return matches[-1]

    def _next_id(self, counter_attr: str, prefix: str, width: int) -> str:
        seq = getattr(self.config, counter_attr) + 1
        while True:
            candidate = f"{prefix}{seq:0{width}d}"
            if counter_attr == "open_event_seq":
                taken = candidate in self.config.open_events
            elif counter_attr == "access_decision_seq":
                taken = candidate in self.config.access_decisions
            else:
                taken = candidate in self.config.citation_checks
            if not taken:
                setattr(self.config, counter_attr, seq)
                return candidate
            seq += 1

    # -- serializers ------------------------------------------------------

    def _anchor_payload(self, anchor: AnchorPassage, with_text: bool = False) -> dict:
        payload = {
            "anchor_id": anchor.anchor_id,
            "anchor_type": anchor.anchor_type,
            "page_label": anchor.page_label,
            "page_number": anchor.page_number,
            "line_start": anchor.line_start,
            "line_end": anchor.line_end,
            "plate_label": anchor.plate_label,
            "figure_label": anchor.figure_label,
            "image_region": anchor.image_region,
            "heading": anchor.heading,
            "is_illustration": anchor.is_illustration,
        }
        if with_text:
            payload["text"] = anchor.text
            payload["caption"] = anchor.caption
        return payload

    def _revision_payload(self, rev: SourceRevision) -> dict:
        return {
            "revision_id": rev.revision_id,
            "revision_number": rev.revision_number,
            "revision_kind": rev.revision_kind,
            "issued_date": rev.issued_date,
            "received_at": rev.received_at,
            "file_hash": rev.file_hash,
            "file_name": rev.file_name,
            "page_count": rev.page_count,
            "plate_count": rev.plate_count,
            "anchor_coverage_summary": rev.anchor_coverage_summary,
            "change_summary": rev.change_summary,
            "status": rev.status,
            "superseded_at": rev.superseded_at,
            "superseded_by_revision_id": rev.superseded_by_revision_id,
            "supersession_reason_code": rev.supersession_reason_code,
            "anchor_coverage": [self._anchor_payload(a) for a in self._anchors_for(rev.revision_id)],
        }

    def _decision_payload(self, decision: AccessDecision) -> dict:
        return {
            "access_decision_reference": decision.access_decision_reference,
            "source_reference": decision.source_reference,
            "requester_name": decision.requester_name,
            "requester_role": decision.requester_role,
            "purpose": decision.purpose,
            "decision": decision.decision,
            "valid_from": decision.valid_from,
            "valid_through": decision.valid_through,
            "refusal_reason_code": decision.refusal_reason_code,
            "first_consultation_date": decision.first_consultation_date,
            "note": decision.note,
            "decided_by": decision.decided_by,
            "decided_at": decision.decided_at,
        }

    def _check_payload(self, check: CitationCheck) -> dict:
        return {
            "citation_check_reference": check.citation_check_reference,
            "object_number": check.object_number,
            "attribution_version": check.attribution_version,
            "claim_element": check.claim_element,
            "claim_summary": check.claim_summary,
            "checked_wording": check.checked_wording,
            "finding": check.finding,
            "document_language": check.document_language,
            "source_reference": check.source_reference,
            "revision_id": check.revision_id,
            "revision_number": check.revision_number,
            "anchor_type": check.anchor_type,
            "page_anchor": check.page_anchor.model_dump() if check.page_anchor else None,
            "image_anchor": check.image_anchor.model_dump() if check.image_anchor else None,
            "library_work_id": check.library_work_id,
            "library_author_id": check.library_author_id,
            "library_edition_id": check.library_edition_id,
            "opened_at": check.opened_at,
            "checked_at": check.checked_at,
            "checked_by": check.checked_by,
            "status": check.status,
            "citable": check.citable,
            "status_reason_code": check.status_reason_code,
            "replaces_check_reference": check.replaces_check_reference,
            "replaced_by_check_reference": check.replaced_by_check_reference,
            "corrections": [c.model_dump() for c in check.corrections],
            "events": [e.model_dump() for e in check.events],
        }

    def _checks_for_document(self, source_reference: str) -> List[CitationCheck]:
        return [c for c in self.config.citation_checks.values() if c.source_reference == source_reference]

    def _check_counts(self, source_reference: str) -> dict:
        counts = {status: 0 for status in CHECK_STATUSES}
        for check in self._checks_for_document(source_reference):
            counts[check.status] += 1
        return counts

    # -- reference data ---------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Return the room's closed catalogs, collection codes, clock context and validation rules.

        Read-only: call it before registering a document, recording an access decision or
        recording a citation check so that no code or format is guessed.

        Returns:
            dict: room context (time_zone, local_date, opening_hours), catalogs of every closed
            vocabulary, the printed/unique document-kind split, the collection codes and the
            validation rules for hashes, image regions, verbatim wording and the access gate.
        """
        return self._guard(self._reference_data)

    def _reference_data(self) -> dict:
        return {
            "room": {
                "name": "Port Agnes Library Local History Room",
                "time_zone": "America/Chicago",
                "local_date": self._today().isoformat(),
                "current_time": self.config.current_time,
                "opening_hours": "Mon-Sat 10:00-17:00",
            },
            "catalogs": {
                "document_kind": DOCUMENT_KINDS,
                "access_condition_code": ACCESS_CONDITIONS,
                "revision_kind": REVISION_KINDS,
                "supersession_reason_code": SUPERSESSION_REASONS,
                "retirement_reason_code": RETIREMENT_REASONS,
                "finding": FINDINGS,
                "claim_element": CLAIM_ELEMENTS,
                "refusal_reason_code": REFUSAL_REASONS,
                "anchor_type": ANCHOR_TYPES,
                "withdrawal_reason_code": WITHDRAWAL_REASONS,
                "check_correction_reason_code": CHECK_CORRECTION_REASONS,
                "document_correction_reason_code": DOCUMENT_CORRECTION_REASONS,
                "check_status": CHECK_STATUSES,
                "check_status_reason_code": STATUS_REASON_CODES,
                "requester_role": REQUESTER_ROLES,
                "purpose": PURPOSES,
            },
            "printed_document_kinds": PRINTED_KINDS,
            "unique_document_kinds": UNIQUE_KINDS,
            "collections": COLLECTIONS,
            "rules": {
                "image_region_syntax": "IIIF Image API 3.0 region: full, square, x,y,w,h or pct:x,y,w,h",
                "file_hash_format": "SHA-256, 64 lowercase hex characters",
                "verbatim_test": (
                    "checked_wording must appear in the opened passage (text, or caption for "
                    "plate_image_region) after whitespace collapsing, case-insensitively"
                ),
                "access_gate": (
                    "open needs no decision; reading_room_only, donor_restricted and unprocessed need a "
                    "granted decision valid on the local open date; closed_period cannot be opened before "
                    "closure_until elapses and no decision overrides it"
                ),
                "instants_are_server_set": (
                    "received_at, opened_at, checked_at, decided_at and every status transition use the "
                    "console clock in America/Chicago; caller-supplied times are not accepted"
                ),
                "printed_kinds_need_library_ids": (
                    "a citation check on a printed document_kind needs library_work_id and library_author_id, "
                    "supplied or already bound to the document"
                ),
            },
        }

    # -- discovery --------------------------------------------------------

    @tool
    def search_holdings(
        self,
        query: Optional[str] = None,
        document_kind: Optional[str] = None,
        collection_reference: Optional[str] = None,
        creator_name: Optional[str] = None,
        issued_from: Optional[str] = None,
        issued_to: Optional[str] = None,
        access_condition_code: Optional[str] = None,
        status: Literal["active", "retired"] = "active",
        former_reference: Optional[str] = None,
        has_citation_checks: Optional[bool] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Search this room's accessioned holdings only, never a web or union catalogue.

        All supplied filters are AND-combined. Text matches title, creator as printed, issuing body
        and series title case-insensitively; issued_from/issued_to are inclusive YYYY-MM-DD bounds
        on the document's creation range; former_reference matches a legacy call number exactly;
        has_citation_checks true keeps documents with at least one citable check.

        Args:
            query: Free text over title, creator as printed, issuing body and series title.
            document_kind: One document_kind catalog value from get_reference_data.
            collection_reference: One collection code, e.g. PA-LH-HCR.
            creator_name: Substring of creator_name_as_printed.
            issued_from: ISO date (YYYY-MM-DD); keeps documents whose range reaches on or after it.
            issued_to: ISO date (YYYY-MM-DD); keeps documents whose range starts on or before it.
            access_condition_code: One access_condition_code catalog value.
            status: active (default) or retired; retired holdings need an explicit request.
            former_reference: Legacy call number to match exactly.
            has_citation_checks: true keeps documents with a citable check, false those with none.
            limit: Page size 1-100, default 20.
            offset: Documents to skip, default 0.

        Returns:
            dict: items[] each with source_reference, title, kind, collection, creator, dates, access
            condition, status, current_revision, revision_count and check counts, plus total, limit
            and offset for paging.
        """
        return self._guard(
            self._search_holdings,
            query,
            document_kind,
            collection_reference,
            creator_name,
            issued_from,
            issued_to,
            access_condition_code,
            status,
            former_reference,
            has_citation_checks,
            limit,
            offset,
        )

    def _search_holdings(
        self,
        query,
        document_kind,
        collection_reference,
        creator_name,
        issued_from,
        issued_to,
        access_condition_code,
        status,
        former_reference,
        has_citation_checks,
        limit,
        offset,
    ) -> dict:
        if document_kind is not None and document_kind not in DOCUMENT_KINDS:
            raise Refusal(
                "document_kind_not_in_catalog",
                f"document_kind {document_kind!r} is not in the catalog; see get_reference_data.",
                "document_kind",
            )
        if collection_reference is not None and collection_reference not in COLLECTION_CODES:
            raise Refusal(
                "collection_not_in_catalog",
                f"collection_reference {collection_reference!r} is not one of {COLLECTION_CODES}.",
                "collection_reference",
            )
        if access_condition_code is not None and access_condition_code not in ACCESS_CONDITIONS:
            raise Refusal(
                "access_condition_not_in_catalog",
                f"access_condition_code {access_condition_code!r} is not in the catalog.",
                "access_condition_code",
            )
        if status not in ("active", "retired"):
            raise Refusal("invalid_status", "status must be active or retired.", "status")
        limit = self._need_int(limit, "limit", 1)
        if limit > 100:
            raise Refusal("invalid_value", "limit must be between 1 and 100.", "limit")
        offset = self._need_int(offset, "offset", 0)
        from_date = self._opt_date(issued_from, "issued_from")
        to_date = self._opt_date(issued_to, "issued_to")
        if has_citation_checks is not None and not isinstance(has_citation_checks, bool):
            raise Refusal("invalid_type", "has_citation_checks must be true or false.", "has_citation_checks")
        rows = []
        for doc in sorted(self.config.documents.values(), key=lambda d: d.source_reference):
            if doc.status != status:
                continue
            if document_kind is not None and doc.document_kind != document_kind:
                continue
            if collection_reference is not None and doc.collection_reference != collection_reference:
                continue
            if access_condition_code is not None and doc.access_condition_code != access_condition_code:
                continue
            if query:
                haystack = " ".join(
                    filter(
                        None,
                        [
                            doc.title,
                            doc.creator_name_as_printed,
                            doc.issuing_body,
                            doc.series_title,
                        ],
                    )
                ).lower()
                if query.lower() not in haystack:
                    continue
            if creator_name is not None and creator_name.lower() not in doc.creator_name_as_printed.lower():
                continue
            if former_reference is not None and former_reference not in doc.former_references:
                continue
            if from_date is not None and doc.date_latest is not None and doc.date_latest < from_date:
                continue
            if to_date is not None and doc.date_earliest is not None and doc.date_earliest > to_date:
                continue
            counts = self._check_counts(doc.source_reference)
            if has_citation_checks is True and counts["citable"] == 0:
                continue
            if has_citation_checks is False and counts["citable"] > 0:
                continue
            current = self.config.revisions[doc.current_revision_id]
            rows.append(
                {
                    "source_reference": doc.source_reference,
                    "title": doc.title,
                    "document_kind": doc.document_kind,
                    "collection_reference": doc.collection_reference,
                    "creator_name_as_printed": doc.creator_name_as_printed,
                    "dates_of_creation_display": doc.dates_of_creation_display,
                    "date_earliest": doc.date_earliest,
                    "date_latest": doc.date_latest,
                    "access_condition_code": doc.access_condition_code,
                    "status": doc.status,
                    "current_revision": {
                        "revision_id": current.revision_id,
                        "revision_number": current.revision_number,
                        "status": current.status,
                    },
                    "revision_count": doc.revision_count,
                    "citable_check_count": counts["citable"],
                    "stale_check_count": counts["stale"],
                }
            )
        total = len(rows)
        return {"items": rows[offset: offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def get_source_document(self, source_reference: str) -> dict:
        """Read one holding in full: description, access block, revision chain, anchor coverage, decisions.

        Read-only. The anchor coverage of every revision lists anchor_id, type, page or plate
        labels, IIIF region, heading and is_illustration (never transcribed text) so an anchor can
        be chosen for open_passage. Access decisions and citation-check counts are included.

        Args:
            source_reference: Room-minted reference from search_holdings, e.g. PA-LH-HCR-0001.

        Returns:
            dict: the description and rights fields, status and retirement fields, library binding,
            corrections[], every revision with its supersession trail and anchor coverage,
            access_decisions[] and citation_check_counts.
        """
        return self._guard(self._get_source_document, source_reference)

    def _get_source_document(self, source_reference) -> dict:
        doc = self._doc(source_reference)
        revisions = sorted(
            (r for r in self.config.revisions.values() if r.source_reference == doc.source_reference),
            key=lambda r: r.revision_number,
        )
        decisions = sorted(
            (d for d in self.config.access_decisions.values() if d.source_reference == doc.source_reference),
            key=lambda d: (d.decided_at, d.access_decision_reference),
        )
        return {
            "source_reference": doc.source_reference,
            "former_references": list(doc.former_references),
            "collection_reference": doc.collection_reference,
            "series_title": doc.series_title,
            "title": doc.title,
            "creator_name_as_printed": doc.creator_name_as_printed,
            "issuing_body": doc.issuing_body,
            "document_kind": doc.document_kind,
            "dates_of_creation_display": doc.dates_of_creation_display,
            "date_earliest": doc.date_earliest,
            "date_latest": doc.date_latest,
            "place_of_creation": doc.place_of_creation,
            "extent": doc.extent,
            "language_code": doc.language_code,
            "publisher_or_printer_note": doc.publisher_or_printer_note,
            "edition_statement_note": doc.edition_statement_note,
            "library_work_id": doc.library_work_id,
            "library_author_id": doc.library_author_id,
            "library_edition_id": doc.library_edition_id,
            "access_condition_code": doc.access_condition_code,
            "closure_until": doc.closure_until,
            "access_note": doc.access_note,
            "rights_note": doc.rights_note,
            "reproduction_permitted": doc.reproduction_permitted,
            "status": doc.status,
            "retired_at": doc.retired_at,
            "retirement_reason_code": doc.retirement_reason_code,
            "retirement_note": doc.retirement_note,
            "reinstated_at": doc.reinstated_at,
            "current_revision_id": doc.current_revision_id,
            "revision_count": doc.revision_count,
            "catalogued_at": doc.catalogued_at,
            "updated_at": doc.updated_at,
            "corrections": [c.model_dump() for c in doc.corrections],
            "revisions": [self._revision_payload(r) for r in revisions],
            "access_decisions": [self._decision_payload(d) for d in decisions],
            "citation_check_counts": self._check_counts(doc.source_reference),
        }

    @tool
    def get_citation_check(self, citation_check_reference: str) -> dict:
        """Read one citation check in full, including its citable flag, status reason and event trail.

        Read-only. Use it when a citation looks stale, and to confirm the exact evidence SelectionDesk
        will verify before approving a selection version.

        Args:
            citation_check_reference: Minted check identifier, e.g. PA-CC-00042.

        Returns:
            dict: the peer object_number/attribution_version pair, claim element and summary, source and
            revision binding, anchor, checked_wording, finding, library identifiers, opened_at,
            checked_at, status, citable, status_reason_code, replacement links, corrections and events.
        """
        return self._guard(self._get_citation_check, citation_check_reference)

    def _get_citation_check(self, citation_check_reference) -> dict:
        return self._check_payload(self._check(citation_check_reference))

    @tool
    def get_citation_check_lineage(self, citation_check_reference: str) -> dict:
        """Walk a check's whole replacement chain to show which member is currently citable.

        Read-only. Follows replaces_check_reference back to the earliest check and
        replaced_by_check_reference forward to the latest; withdrawn or stale members stay in the
        chain and are reported as they stand.

        Args:
            citation_check_reference: Any member of the chain, e.g. PA-CC-00042 or its replacement.

        Returns:
            dict: the object_number, attribution_version and claim_element shared by the chain,
            current_citable_reference (null when none is citable) and chain[] in chronological order
            with each member's revision, finding, status, citable and status_reason_code.
        """
        return self._guard(self._get_citation_check_lineage, citation_check_reference)

    def _get_citation_check_lineage(self, citation_check_reference) -> dict:
        start = self._check(citation_check_reference)
        chain_ids: List[str] = [start.citation_check_reference]
        cursor = start
        seen = {start.citation_check_reference}
        while cursor.replaces_check_reference:
            previous = self.config.citation_checks.get(cursor.replaces_check_reference)
            if previous is None or previous.citation_check_reference in seen:
                break
            chain_ids.insert(0, previous.citation_check_reference)
            seen.add(previous.citation_check_reference)
            cursor = previous
        cursor = start
        while cursor.replaced_by_check_reference:
            following = self.config.citation_checks.get(cursor.replaced_by_check_reference)
            if following is None or following.citation_check_reference in seen:
                break
            chain_ids.append(following.citation_check_reference)
            seen.add(following.citation_check_reference)
            cursor = following
        members = [self.config.citation_checks[ref] for ref in chain_ids]
        current = next((m for m in members if m.citable), None)
        return {
            "object_number": start.object_number,
            "attribution_version": start.attribution_version,
            "claim_element": start.claim_element,
            "current_citable_reference": current.citation_check_reference if current else None,
            "chain": [
                {
                    "citation_check_reference": m.citation_check_reference,
                    "revision_id": m.revision_id,
                    "revision_number": m.revision_number,
                    "finding": m.finding,
                    "status": m.status,
                    "citable": m.citable,
                    "status_reason_code": m.status_reason_code,
                    "checked_at": m.checked_at,
                }
                for m in members
            ],
        }

    @tool
    def list_citation_checks(
        self,
        object_number: Optional[str] = None,
        attribution_version: Optional[str] = None,
        source_reference: Optional[str] = None,
        status: Optional[str] = None,
        finding: Optional[str] = None,
        claim_element: Optional[str] = None,
        check_references: Optional[List[str]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the standing of citation checks; the single call a curator makes before approving a version.

        Read-only. Filters are AND-combined, except check_references, which returns exactly those
        references in the order given. Results are ordered by checked_at descending then reference.

        Args:
            object_number: CollectionIndex object identifier recorded on the check.
            attribution_version: Attribution version recorded on the check, used with object_number.
            source_reference: Restrict to checks citing this document.
            status: citable, stale, replaced or withdrawn.
            finding: supports, challenges or inconclusive.
            claim_element: maker, date_of_making, place_of_making or provenance.
            check_references: Explicit list of check references to return.
            limit: Page size 1-100, default 20.
            offset: Checks to skip, default 0.

        Returns:
            dict: items[] with the peer pair, claim element, finding, source/revision binding, status,
            citable, status_reason_code and replaced_by_check_reference, plus total, limit, offset and
            not_found_references for any unknown reference in check_references.
        """
        return self._guard(
            self._list_citation_checks,
            object_number,
            attribution_version,
            source_reference,
            status,
            finding,
            claim_element,
            check_references,
            limit,
            offset,
        )

    def _list_citation_checks(
        self,
        object_number,
        attribution_version,
        source_reference,
        status,
        finding,
        claim_element,
        check_references,
        limit,
        offset,
    ) -> dict:
        if status is not None and status not in CHECK_STATUSES:
            raise Refusal(
                "check_status_not_in_catalog",
                f"status {status!r} is not one of {CHECK_STATUSES}.",
                "status",
            )
        if finding is not None and finding not in FINDINGS:
            raise Refusal("finding_not_in_catalog", f"finding {finding!r} is not one of {FINDINGS}.", "finding")
        if claim_element is not None and claim_element not in CLAIM_ELEMENTS:
            raise Refusal(
                "claim_element_not_in_catalog",
                f"claim_element {claim_element!r} is not one of {CLAIM_ELEMENTS}.",
                "claim_element",
            )
        limit = self._need_int(limit, "limit", 1)
        if limit > 100:
            raise Refusal("invalid_value", "limit must be between 1 and 100.", "limit")
        offset = self._need_int(offset, "offset", 0)
        not_found: List[str] = []
        if check_references is not None:
            if not isinstance(check_references, list):
                raise Refusal("invalid_type", "check_references must be a list of strings.", "check_references")
            selected: List[CitationCheck] = []
            for ref in check_references:
                if not isinstance(ref, str):
                    raise Refusal("invalid_type", "check_references must contain strings.", "check_references")
                found = self.config.citation_checks.get(ref)
                if found is None:
                    not_found.append(ref)
                else:
                    selected.append(found)
        else:
            selected = list(self.config.citation_checks.values())
            if object_number is not None:
                selected = [c for c in selected if c.object_number == object_number]
            if attribution_version is not None:
                selected = [c for c in selected if c.attribution_version == attribution_version]
            if source_reference is not None:
                selected = [c for c in selected if c.source_reference == source_reference]
            if status is not None:
                selected = [c for c in selected if c.status == status]
            if finding is not None:
                selected = [c for c in selected if c.finding == finding]
            if claim_element is not None:
                selected = [c for c in selected if c.claim_element == claim_element]
            selected.sort(key=lambda c: c.citation_check_reference)
            selected.sort(key=lambda c: c.checked_at, reverse=True)
        items = [
            {
                "citation_check_reference": c.citation_check_reference,
                "object_number": c.object_number,
                "attribution_version": c.attribution_version,
                "claim_element": c.claim_element,
                "finding": c.finding,
                "source_reference": c.source_reference,
                "revision_id": c.revision_id,
                "revision_number": c.revision_number,
                "status": c.status,
                "citable": c.citable,
                "status_reason_code": c.status_reason_code,
                "checked_at": c.checked_at,
                "replaced_by_check_reference": c.replaced_by_check_reference,
            }
            for c in selected[offset: offset + limit]
        ]
        return {
            "items": items,
            "total": len(selected),
            "limit": limit,
            "offset": offset,
            "not_found_references": not_found,
        }

    @tool
    def list_access_decisions(
        self,
        source_reference: Optional[str] = None,
        decision: Optional[str] = None,
        requester_role: Optional[str] = None,
        purpose: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List consultation decisions on file so a covering grant or a refusal stays discoverable.

        Read-only. Filters are AND-combined and results are ordered by decided_at descending; the
        same rows also appear inside get_source_document.

        Args:
            source_reference: Restrict to decisions about this document.
            decision: granted or refused.
            requester_role: curator, librarian or registrar.
            purpose: attribution_verification, label_research or provenance_research.
            limit: Page size 1-100, default 20.
            offset: Decisions to skip, default 0.

        Returns:
            dict: items[] each with the decision reference, source, requester, role, purpose, decision,
            validity window, refusal reason and first consultation date, plus total, limit and offset.
        """
        return self._guard(
            self._list_access_decisions, source_reference, decision, requester_role, purpose, limit, offset
        )

    def _list_access_decisions(self, source_reference, decision, requester_role, purpose, limit, offset) -> dict:
        if decision is not None and decision not in ("granted", "refused"):
            raise Refusal("invalid_decision", "decision must be granted or refused.", "decision")
        if requester_role is not None and requester_role not in REQUESTER_ROLES:
            raise Refusal(
                "requester_role_not_in_catalog",
                f"requester_role {requester_role!r} is not one of {REQUESTER_ROLES}.",
                "requester_role",
            )
        if purpose is not None and purpose not in PURPOSES:
            raise Refusal(
                "purpose_not_in_catalog", f"purpose {purpose!r} is not one of {PURPOSES}.", "purpose"
            )
        limit = self._need_int(limit, "limit", 1)
        if limit > 100:
            raise Refusal("invalid_value", "limit must be between 1 and 100.", "limit")
        offset = self._need_int(offset, "offset", 0)
        selected = list(self.config.access_decisions.values())
        if source_reference is not None:
            selected = [d for d in selected if d.source_reference == source_reference]
        if decision is not None:
            selected = [d for d in selected if d.decision == decision]
        if requester_role is not None:
            selected = [d for d in selected if d.requester_role == requester_role]
        if purpose is not None:
            selected = [d for d in selected if d.purpose == purpose]
        selected.sort(key=lambda d: d.access_decision_reference)
        selected.sort(key=lambda d: d.decided_at, reverse=True)
        return {
            "items": [self._decision_payload(d) for d in selected[offset: offset + limit]],
            "total": len(selected),
            "limit": limit,
            "offset": offset,
        }

    # -- accessioning -----------------------------------------------------

    def _parse_anchors(self, raw, revision_id: str) -> List[AnchorPassage]:
        if raw is None:
            raise Refusal(
                "anchors_required",
                "An anchor index of at least one passage is required; supply anchors[].",
                "anchors",
            )
        if not isinstance(raw, list):
            raise Refusal("invalid_type", "anchors must be a list of anchor objects.", "anchors")
        if not raw:
            raise Refusal(
                "anchors_required",
                "An anchor index of at least one passage is required; supply anchors[].",
                "anchors",
            )
        parsed: List[AnchorPassage] = []
        for position, entry in enumerate(raw):
            if not isinstance(entry, dict):
                raise Refusal("invalid_type", f"anchors[{position}] must be an object.", "anchors")
            anchor_type = entry.get("anchor_type")
            if not isinstance(anchor_type, str) or anchor_type not in ANCHOR_TYPES:
                raise Refusal(
                    "anchor_type_not_in_catalog",
                    f"anchors[{position}].anchor_type must be one of {ANCHOR_TYPES}.",
                    "anchor_type",
                )
            page_label = self._opt_str(entry.get("page_label"), "page_label")
            page_number = self._opt_int(entry.get("page_number"), "page_number", 1)
            line_start = self._opt_int(entry.get("line_start"), "line_start", 1)
            line_end = self._opt_int(entry.get("line_end"), "line_end", 1)
            plate_label = self._opt_str(entry.get("plate_label"), "plate_label")
            figure_label = self._opt_str(entry.get("figure_label"), "figure_label")
            image_region = self._opt_str(entry.get("image_region"), "image_region")
            heading = self._opt_str(entry.get("heading"), "heading")
            text = self._opt_str(entry.get("text"), "text")
            caption = self._opt_str(entry.get("caption"), "caption")
            if anchor_type == "plate_image_region":
                if not image_region or not _valid_region(image_region):
                    raise Refusal(
                        "invalid_image_region",
                        f"anchors[{position}] is a plate_image_region and needs a valid IIIF region "
                        f"(full, square, x,y,w,h or pct:x,y,w,h); got {image_region!r}.",
                        "image_region",
                    )
                is_illustration = True
                page_label = None
                line_start = None
                line_end = None
            else:
                if not page_label or not page_label.strip():
                    raise Refusal(
                        "anchor_missing_page_label",
                        f"anchors[{position}] of type {anchor_type} needs a page_label, e.g. 'p. 3'.",
                        "page_label",
                    )
                if anchor_type == "page_line_range":
                    if line_start is None or line_end is None:
                        raise Refusal(
                            "anchor_missing_lines",
                            f"anchors[{position}] is a page_line_range and needs line_start and line_end.",
                            "line_start",
                        )
                    if line_end < line_start:
                        raise Refusal(
                            "invalid_line_range",
                            f"anchors[{position}].line_end ({line_end}) is before line_start ({line_start}).",
                            "line_end",
                        )
                else:
                    line_start = None
                    line_end = None
                image_region = None
                is_illustration = False
            parsed.append(
                AnchorPassage(
                    anchor_id=f"{revision_id}-A{position + 1:02d}",
                    revision_id=revision_id,
                    anchor_type=anchor_type,
                    page_label=page_label,
                    page_number=page_number,
                    line_start=line_start,
                    line_end=line_end,
                    plate_label=plate_label,
                    figure_label=figure_label,
                    image_region=image_region,
                    heading=heading,
                    text=text,
                    caption=caption,
                    is_illustration=is_illustration,
                )
            )
        return parsed

    def _check_hash(self, value, field: str) -> str:
        if not isinstance(value, str) or not HASH_RE.match(value):
            raise Refusal(
                "invalid_file_hash",
                f"{field} must be a SHA-256 digest of 64 lowercase hex characters; got {value!r}.",
                field,
            )
        return value

    def _next_source_reference(self, collection_reference: str) -> str:
        prefix = collection_reference + "-"
        highest = 0
        for existing in self.config.documents:
            if existing.startswith(prefix):
                tail = existing[len(prefix):]
                if tail.isdigit():
                    highest = max(highest, int(tail))
        seq = highest + 1
        while f"{prefix}{seq:04d}" in self.config.documents:
            seq += 1
        return f"{prefix}{seq:04d}"

    def _former_reference_conflict(self, values: List[str], own_reference: Optional[str]) -> Optional[str]:
        for other in self.config.documents.values():
            if own_reference is not None and other.source_reference == own_reference:
                continue
            for value in values:
                if value in other.former_references:
                    return other.source_reference
        return None

    def _edition_conflict(self, edition_id: Optional[str], own_reference: Optional[str]) -> Optional[str]:
        if not edition_id:
            return None
        for other in self.config.documents.values():
            if own_reference is not None and other.source_reference == own_reference:
                continue
            if other.status == "active" and other.library_edition_id == edition_id:
                return other.source_reference
        return None

    def _access_closure_check(self, condition: str, closure_until: Optional[str], field: str) -> None:
        if condition == "closed_period":
            if not closure_until:
                raise Refusal(
                    "closure_until_required",
                    "access_condition_code closed_period needs closure_until, the last closed local day "
                    "(YYYY-MM-DD).",
                    field,
                )
            return
        if closure_until and condition != "donor_restricted":
            raise Refusal(
                "closure_until_not_permitted",
                f"closure_until may only be supplied for closed_period (required) or donor_restricted; "
                f"access_condition_code is {condition!r}.",
                field,
            )

    @tool
    def register_source_document(
        self,
        collection_reference: str,
        title: str,
        creator_name_as_printed: str,
        document_kind: str,
        dates_of_creation_display: str,
        extent: str,
        access_condition_code: str,
        revision: dict,
        series_title: Optional[str] = None,
        issuing_body: Optional[str] = None,
        date_earliest: Optional[str] = None,
        date_latest: Optional[str] = None,
        place_of_creation: Optional[str] = None,
        language_code: str = "en",
        publisher_or_printer_note: Optional[str] = None,
        edition_statement_note: Optional[str] = None,
        former_references: Optional[List[str]] = None,
        library_work_id: Optional[str] = None,
        library_author_id: Optional[str] = None,
        library_edition_id: Optional[str] = None,
        closure_until: Optional[str] = None,
        access_note: Optional[str] = None,
        rights_note: Optional[str] = None,
        reproduction_permitted: bool = False,
    ) -> dict:
        """Accession a new holding: mint source_reference and revision 1 with its hash and anchor index.

        The reference is PA-LH-<collection suffix>-<4 digits>, the next free number in the collection,
        never reused even after retirement; catalogued_at, received_at and updated_at are server-set.
        At least one anchor is required. Duplicate legacy call numbers, an edition already bound to
        another active document, a hash that is not 64 lowercase hex characters, an unknown catalog
        code, or closed_period without closure_until all refuse and store nothing.

        Args:
            collection_reference: Collection code, e.g. PA-LH-HCR.
            title: Title as the room will catalogue it.
            creator_name_as_printed: Creator exactly as printed on the item.
            document_kind: One document_kind catalog value.
            dates_of_creation_display: Human-readable date statement, e.g. 'ca. 1912'.
            extent: Extent statement, e.g. '42 p.'.
            access_condition_code: One access_condition_code catalog value.
            revision: Revision 1 payload with issued_date (YYYY-MM-DD), file_hash, file_name,
                page_count, plate_count and anchors[]; each anchor has anchor_type, page_label,
                page_number, line_start, line_end, plate_label, figure_label, image_region, heading,
                text and caption.
            series_title: Series within the collection; omit at collection level.
            issuing_body: Body that issued the item as printed.
            date_earliest: ISO date lower bound of creation; omit when unknown.
            date_latest: ISO date upper bound of creation; omit when unknown.
            place_of_creation: Place of creation or publication.
            language_code: ISO 639-1 code, default en.
            publisher_or_printer_note: Printer or publisher statement as transcribed.
            edition_statement_note: ISBD edition or printing wording.
            former_references: Legacy call numbers, each unused across all holdings.
            library_work_id: LibraryCatalog work identifier, peer-owned and optional.
            library_author_id: LibraryCatalog author identifier, peer-owned and optional.
            library_edition_id: LibraryCatalog edition identifier; at most one active document may hold it.
            closure_until: Last closed local day (YYYY-MM-DD); required for closed_period, permitted for
                donor_restricted, refused for every other condition.
            access_note: Access condition statement for the finding aid.
            rights_note: Conditions governing reproduction.
            reproduction_permitted: Whether images may be reproduced; default false.

        Returns:
            dict: source_reference, status, current_revision_id, revision_count, catalogued_at,
            anchor_count and the revision object; use current_revision_id with open_passage next.
        """
        return self._guard(
            self._register_source_document,
            collection_reference,
            title,
            creator_name_as_printed,
            document_kind,
            dates_of_creation_display,
            extent,
            access_condition_code,
            revision,
            series_title,
            issuing_body,
            date_earliest,
            date_latest,
            place_of_creation,
            language_code,
            publisher_or_printer_note,
            edition_statement_note,
            former_references,
            library_work_id,
            library_author_id,
            library_edition_id,
            closure_until,
            access_note,
            rights_note,
            reproduction_permitted,
        )

    def _register_source_document(
        self,
        collection_reference,
        title,
        creator_name_as_printed,
        document_kind,
        dates_of_creation_display,
        extent,
        access_condition_code,
        revision,
        series_title,
        issuing_body,
        date_earliest,
        date_latest,
        place_of_creation,
        language_code,
        publisher_or_printer_note,
        edition_statement_note,
        former_references,
        library_work_id,
        library_author_id,
        library_edition_id,
        closure_until,
        access_note,
        rights_note,
        reproduction_permitted,
    ) -> dict:
        if not isinstance(collection_reference, str) or collection_reference not in COLLECTION_CODES:
            raise Refusal(
                "collection_not_in_catalog",
                f"collection_reference must be one of {COLLECTION_CODES}.",
                "collection_reference",
            )
        if not isinstance(document_kind, str) or document_kind not in DOCUMENT_KINDS:
            raise Refusal(
                "document_kind_not_in_catalog",
                f"document_kind must be one of {DOCUMENT_KINDS}.",
                "document_kind",
            )
        if not isinstance(access_condition_code, str) or access_condition_code not in ACCESS_CONDITIONS:
            raise Refusal(
                "access_condition_not_in_catalog",
                f"access_condition_code must be one of {ACCESS_CONDITIONS}.",
                "access_condition_code",
            )
        title = self._need_str(title, "title")
        creator = self._need_str(creator_name_as_printed, "creator_name_as_printed")
        display_dates = self._need_str(dates_of_creation_display, "dates_of_creation_display")
        extent = self._need_str(extent, "extent")
        language_code = self._need_str(language_code, "language_code")
        series_title = self._opt_str(series_title, "series_title")
        issuing_body = self._opt_str(issuing_body, "issuing_body")
        place_of_creation = self._opt_str(place_of_creation, "place_of_creation")
        publisher_or_printer_note = self._opt_str(publisher_or_printer_note, "publisher_or_printer_note")
        edition_statement_note = self._opt_str(edition_statement_note, "edition_statement_note")
        library_work_id = self._opt_str(library_work_id, "library_work_id")
        library_author_id = self._opt_str(library_author_id, "library_author_id")
        library_edition_id = self._opt_str(library_edition_id, "library_edition_id")
        access_note = self._opt_str(access_note, "access_note")
        rights_note = self._opt_str(rights_note, "rights_note")
        earliest = self._opt_date(date_earliest, "date_earliest")
        latest = self._opt_date(date_latest, "date_latest")
        if earliest and latest and earliest > latest:
            raise Refusal(
                "invalid_date_range",
                f"date_earliest {earliest} is after date_latest {latest}.",
                "date_earliest",
            )
        closure = self._opt_date(closure_until, "closure_until")
        self._access_closure_check(access_condition_code, closure, "closure_until")
        if not isinstance(reproduction_permitted, bool):
            raise Refusal(
                "invalid_type", "reproduction_permitted must be true or false.", "reproduction_permitted"
            )
        if former_references is not None:
            if not isinstance(former_references, list) or not all(isinstance(v, str) for v in former_references):
                raise Refusal(
                    "invalid_type", "former_references must be a list of strings.", "former_references"
                )
        former = list(former_references or [])
        if len(set(former)) != len(former):
            raise Refusal(
                "duplicate_former_reference",
                "former_references contains the same call number twice; each legacy reference must be unique.",
                "former_references",
            )
        clash = self._former_reference_conflict(former, None)
        if clash is not None:
            raise Refusal(
                "former_reference_already_used",
                f"A legacy call number in former_references is already carried by holding {clash}; "
                f"legacy references must be unique across all holdings, active or retired.",
                "former_references",
            )
        bound = self._edition_conflict(library_edition_id, None)
        if bound is not None:
            raise Refusal(
                "library_edition_already_bound",
                f"LibraryCatalog edition {library_edition_id} is already bound to active document {bound}.",
                "library_edition_id",
            )
        if not isinstance(revision, dict):
            raise Refusal("invalid_type", "revision must be an object with the revision 1 payload.", "revision")
        issued_date = self._need_date(revision.get("issued_date"), "issued_date")
        file_hash = self._check_hash(revision.get("file_hash"), "file_hash")
        file_name = self._need_str(revision.get("file_name"), "file_name")
        page_count = self._need_int(revision.get("page_count"), "page_count", 0)
        plate_count = self._need_int(revision.get("plate_count"), "plate_count", 0)
        source_reference = self._next_source_reference(collection_reference)
        revision_id = f"{source_reference}-R1"
        anchors = self._parse_anchors(revision.get("anchors"), revision_id)
        now = self._now()
        new_revision = SourceRevision(
            revision_id=revision_id,
            source_reference=source_reference,
            revision_number=1,
            revision_kind="original_item",
            issued_date=issued_date,
            received_at=now,
            file_hash=file_hash,
            file_name=file_name,
            page_count=page_count,
            plate_count=plate_count,
            anchor_coverage_summary=_coverage(anchors),
            change_summary=None,
            status="current",
        )
        document = SourceDocument(
            source_reference=source_reference,
            former_references=former,
            collection_reference=collection_reference,
            series_title=series_title,
            title=title,
            creator_name_as_printed=creator,
            issuing_body=issuing_body,
            document_kind=document_kind,
            dates_of_creation_display=display_dates,
            date_earliest=earliest,
            date_latest=latest,
            place_of_creation=place_of_creation,
            extent=extent,
            language_code=language_code,
            publisher_or_printer_note=publisher_or_printer_note,
            edition_statement_note=edition_statement_note,
            library_work_id=library_work_id,
            library_author_id=library_author_id,
            library_edition_id=library_edition_id,
            access_condition_code=access_condition_code,
            closure_until=closure,
            access_note=access_note,
            rights_note=rights_note,
            reproduction_permitted=reproduction_permitted,
            status="active",
            current_revision_id=revision_id,
            revision_count=1,
            catalogued_at=now,
            updated_at=now,
        )
        self.config.documents[source_reference] = document
        self.config.revisions[revision_id] = new_revision
        for anchor in anchors:
            self.config.anchors[anchor.anchor_id] = anchor
        return {
            "source_reference": source_reference,
            "status": document.status,
            "current_revision_id": revision_id,
            "revision_count": 1,
            "catalogued_at": now,
            "anchor_count": len(anchors),
            "revision": {
                "revision_id": revision_id,
                "revision_number": 1,
                "revision_kind": "original_item",
                "issued_date": issued_date,
                "received_at": now,
                "file_hash": file_hash,
                "file_name": file_name,
                "status": "current",
            },
        }

    # -- corrections and revisions ----------------------------------------

    @tool
    def correct_source_document(
        self,
        source_reference: str,
        reason_code: str,
        note: str,
        title: Optional[str] = None,
        creator_name_as_printed: Optional[str] = None,
        issuing_body: Optional[str] = None,
        series_title: Optional[str] = None,
        dates_of_creation_display: Optional[str] = None,
        date_earliest: Optional[str] = None,
        date_latest: Optional[str] = None,
        place_of_creation: Optional[str] = None,
        extent: Optional[str] = None,
        language_code: Optional[str] = None,
        publisher_or_printer_note: Optional[str] = None,
        edition_statement_note: Optional[str] = None,
        former_references: Optional[List[str]] = None,
        library_work_id: Optional[str] = None,
        library_author_id: Optional[str] = None,
        library_edition_id: Optional[str] = None,
        access_condition_code: Optional[str] = None,
        closure_until: Optional[str] = None,
        access_note: Optional[str] = None,
        rights_note: Optional[str] = None,
        reproduction_permitted: Optional[bool] = None,
    ) -> dict:
        """Repair a catalogued description, access condition or library binding, preserving prior values.

        Only the supplied fields change; one corrections[] entry records the reason code, note, changed
        fields and prior values, and updated_at is server-set. A supplied value equal to the stored one
        is never recorded as changed, and a call that changes nothing refuses. No revision, hash, anchor or recorded
        citation check is ever altered, and a document may be corrected while retired without becoming
        openable. An unknown reason code, no supplied field, a legacy call number already used by another
        holding, an edition bound to another active document, or an inconsistent closure date refuses.

        Args:
            source_reference: Document to correct, from search_holdings or get_source_document.
            reason_code: cataloguing_error, donor_information, issuer_information, binding_correction or
                access_condition_change.
            note: What was wrong and what the correction relies on.
            title: Corrected title.
            creator_name_as_printed: Corrected creator as printed.
            issuing_body: Corrected issuing body.
            series_title: Corrected series title.
            dates_of_creation_display: Corrected date statement.
            date_earliest: Corrected ISO date (YYYY-MM-DD) lower bound.
            date_latest: Corrected ISO date (YYYY-MM-DD) upper bound.
            place_of_creation: Corrected place of creation.
            extent: Corrected extent statement.
            language_code: Corrected ISO 639-1 language code.
            publisher_or_printer_note: Corrected printer or publisher statement.
            edition_statement_note: Corrected edition or printing wording.
            former_references: Replacement list of legacy call numbers, each unique across holdings.
            library_work_id: Corrected LibraryCatalog work identifier.
            library_author_id: Corrected LibraryCatalog author identifier.
            library_edition_id: Corrected LibraryCatalog edition identifier.
            access_condition_code: Corrected access condition catalog value.
            closure_until: Corrected closure end date (YYYY-MM-DD); required when the resulting condition
                is closed_period, permitted for donor_restricted, refused for every other condition.
            access_note: Corrected access note.
            rights_note: Corrected rights note.
            reproduction_permitted: Corrected reproduction permission.

        Returns:
            dict: source_reference, updated_at, changed_fields and the appended correction object with its
            correction_index, reason code, note, changed fields, prior values and at instant.
        """
        return self._guard(
            self._correct_source_document,
            source_reference,
            reason_code,
            note,
            title,
            creator_name_as_printed,
            issuing_body,
            series_title,
            dates_of_creation_display,
            date_earliest,
            date_latest,
            place_of_creation,
            extent,
            language_code,
            publisher_or_printer_note,
            edition_statement_note,
            former_references,
            library_work_id,
            library_author_id,
            library_edition_id,
            access_condition_code,
            closure_until,
            access_note,
            rights_note,
            reproduction_permitted,
        )

    def _correct_source_document(
        self,
        source_reference,
        reason_code,
        note,
        title,
        creator_name_as_printed,
        issuing_body,
        series_title,
        dates_of_creation_display,
        date_earliest,
        date_latest,
        place_of_creation,
        extent,
        language_code,
        publisher_or_printer_note,
        edition_statement_note,
        former_references,
        library_work_id,
        library_author_id,
        library_edition_id,
        access_condition_code,
        closure_until,
        access_note,
        rights_note,
        reproduction_permitted,
    ) -> dict:
        doc = self._doc(source_reference)
        if not isinstance(reason_code, str) or reason_code not in DOCUMENT_CORRECTION_REASONS:
            raise Refusal(
                "correction_reason_not_in_catalog",
                f"reason_code must be one of {DOCUMENT_CORRECTION_REASONS}.",
                "reason_code",
            )
        note = self._need_str(note, "note")
        supplied = {
            "title": title,
            "creator_name_as_printed": creator_name_as_printed,
            "issuing_body": issuing_body,
            "series_title": series_title,
            "dates_of_creation_display": dates_of_creation_display,
            "place_of_creation": place_of_creation,
            "extent": extent,
            "language_code": language_code,
            "publisher_or_printer_note": publisher_or_printer_note,
            "edition_statement_note": edition_statement_note,
            "library_work_id": library_work_id,
            "library_author_id": library_author_id,
            "library_edition_id": library_edition_id,
            "access_note": access_note,
            "rights_note": rights_note,
        }
        changes: Dict[str, object] = {}
        for field, value in supplied.items():
            if value is None:
                continue
            changes[field] = self._opt_str(value, field)
        if date_earliest is not None:
            changes["date_earliest"] = self._need_date(date_earliest, "date_earliest")
        if date_latest is not None:
            changes["date_latest"] = self._need_date(date_latest, "date_latest")
        if reproduction_permitted is not None:
            changes["reproduction_permitted"] = self._need_bool(
                reproduction_permitted, "reproduction_permitted"
            )
        if access_condition_code is not None:
            if access_condition_code not in ACCESS_CONDITIONS:
                raise Refusal(
                    "access_condition_not_in_catalog",
                    f"access_condition_code must be one of {ACCESS_CONDITIONS}.",
                    "access_condition_code",
                )
            changes["access_condition_code"] = access_condition_code
        if former_references is not None:
            if not isinstance(former_references, list) or not all(
                isinstance(v, str) for v in former_references
            ):
                raise Refusal(
                    "invalid_type", "former_references must be a list of strings.", "former_references"
                )
            if len(set(former_references)) != len(former_references):
                raise Refusal(
                    "duplicate_former_reference",
                    "former_references repeats a legacy call number; each must be unique.",
                    "former_references",
                )
            clash = self._former_reference_conflict(former_references, doc.source_reference)
            if clash is not None:
                raise Refusal(
                    "former_reference_already_used",
                    f"A legacy call number is already carried by holding {clash}; legacy references must "
                    f"be unique across all holdings, active or retired.",
                    "former_references",
                )
            changes["former_references"] = list(former_references)
        if closure_until is not None:
            changes["closure_until"] = self._need_date(closure_until, "closure_until")
        if not changes:
            raise Refusal(
                "no_correctable_field",
                "Supply at least one correctable field; source_reference and revision content cannot be "
                "corrected (a content change is a new revision).",
                "source_reference",
            )
        resulting_condition = changes.get("access_condition_code", doc.access_condition_code)
        if "closure_until" in changes:
            resulting_closure = changes["closure_until"]
        elif resulting_condition in ("closed_period", "donor_restricted"):
            resulting_closure = doc.closure_until
        else:
            resulting_closure = None
        self._access_closure_check(str(resulting_condition), resulting_closure, "closure_until")
        if resulting_closure != doc.closure_until:
            changes["closure_until"] = resulting_closure
        else:
            changes.pop("closure_until", None)
        changes = {field: value for field, value in changes.items() if getattr(doc, field) != value}
        if not changes:
            raise Refusal(
                "no_correctable_field",
                f"Every supplied value on {doc.source_reference} already matches the stored value; supply "
                f"at least one field whose value actually changes.",
                "source_reference",
            )
        earliest = changes.get("date_earliest", doc.date_earliest)
        latest = changes.get("date_latest", doc.date_latest)
        if earliest and latest and str(earliest) > str(latest):
            raise Refusal(
                "invalid_date_range",
                f"date_earliest {earliest} would be after date_latest {latest}.",
                "date_earliest",
            )
        if "library_edition_id" in changes:
            bound = self._edition_conflict(changes["library_edition_id"], doc.source_reference)
            if bound is not None:
                raise Refusal(
                    "library_edition_already_bound",
                    f"LibraryCatalog edition {changes['library_edition_id']} is already bound to active "
                    f"document {bound}.",
                    "library_edition_id",
                )
        changed_fields = sorted(changes)
        prior = {field: getattr(doc, field) for field in changed_fields}
        now = self._now()
        entry = CorrectionEntry(
            correction_index=len(doc.corrections) + 1,
            reason_code=reason_code,
            note=note,
            changed_fields=changed_fields,
            prior_values=prior,
            at=now,
        )
        for field, value in changes.items():
            setattr(doc, field, value)
        doc.corrections.append(entry)
        doc.updated_at = now
        return {
            "source_reference": doc.source_reference,
            "updated_at": now,
            "changed_fields": changed_fields,
            "correction": entry.model_dump(),
        }

    @tool
    def record_source_revision(
        self,
        source_reference: str,
        revision_kind: str,
        supersession_reason_code: str,
        issued_date: str,
        file_hash: str,
        file_name: str,
        page_count: int,
        plate_count: int,
        change_summary: str,
        anchors: List[dict],
    ) -> dict:
        """Accession a reissue, corrected scan or replacement copy as the document's new current revision.

        The prior current revision becomes superseded at the same instant and every check bound to it
        that is not already withdrawn or replaced becomes stale with source_revision_superseded; no
        check is rebound, so a recheck is required before a selection version can cite it again.
        At least one anchor is required. A retired document, revision_kind original_item or an unknown
        code, a corrected_scan whose hash equals the current revision's, a blank change summary or a
        malformed anchor index refuses and stores nothing.

        Args:
            source_reference: Document receiving the new revision.
            revision_kind: issuer_reissue, corrected_scan or replacement_copy.
            supersession_reason_code: issuer_reissue, corrected_scan, replacement_copy,
                additional_pages_found or wrong_file_replaced.
            issued_date: ISO date (YYYY-MM-DD) the reissue was issued; may predate receipt.
            file_hash: SHA-256 of the new capture, 64 lowercase hex characters.
            file_name: File name of the new capture.
            page_count: Pages captured in the new revision.
            plate_count: Plates or illustrations captured in the new revision.
            change_summary: What changed against the prior revision.
            anchors: Anchor index of at least one anchor object with anchor_type, page_label,
                page_number, line_start, line_end, plate_label, figure_label, image_region, heading,
                text and caption.

        Returns:
            dict: source_reference, current_revision_id, revision_count, the new revision, the superseded
            revision and staled_checks[] naming the checks that must be rechecked.
        """
        return self._guard(
            self._record_source_revision,
            source_reference,
            revision_kind,
            supersession_reason_code,
            issued_date,
            file_hash,
            file_name,
            page_count,
            plate_count,
            change_summary,
            anchors,
        )

    def _record_source_revision(
        self,
        source_reference,
        revision_kind,
        supersession_reason_code,
        issued_date,
        file_hash,
        file_name,
        page_count,
        plate_count,
        change_summary,
        anchors,
    ) -> dict:
        doc = self._doc(source_reference)
        if doc.status != "active":
            raise Refusal(
                "document_retired",
                f"Document {doc.source_reference} is retired and cannot receive a new revision.",
                "source_reference",
            )
        if not isinstance(revision_kind, str) or revision_kind not in (
            "issuer_reissue",
            "corrected_scan",
            "replacement_copy",
        ):
            raise Refusal(
                "revision_kind_not_allowed",
                "revision_kind must be issuer_reissue, corrected_scan or replacement_copy; original_item "
                "is minted only by register_source_document.",
                "revision_kind",
            )
        if not isinstance(supersession_reason_code, str) or supersession_reason_code not in SUPERSESSION_REASONS:
            raise Refusal(
                "supersession_reason_not_in_catalog",
                f"supersession_reason_code must be one of {SUPERSESSION_REASONS}.",
                "supersession_reason_code",
            )
        issued = self._need_date(issued_date, "issued_date")
        digest = self._check_hash(file_hash, "file_hash")
        name = self._need_str(file_name, "file_name")
        pages = self._need_int(page_count, "page_count", 0)
        plates = self._need_int(plate_count, "plate_count", 0)
        summary = self._need_str(change_summary, "change_summary")
        current = self.config.revisions[doc.current_revision_id]
        if revision_kind == "corrected_scan" and digest == current.file_hash:
            raise Refusal(
                "file_hash_unchanged",
                f"A corrected_scan must carry a different file hash from the current revision "
                f"{current.revision_id}; {digest} is identical.",
                "file_hash",
            )
        number = doc.revision_count + 1
        revision_id = f"{doc.source_reference}-R{number}"
        parsed = self._parse_anchors(anchors, revision_id)
        now = self._now()
        new_revision = SourceRevision(
            revision_id=revision_id,
            source_reference=doc.source_reference,
            revision_number=number,
            revision_kind=revision_kind,
            issued_date=issued,
            received_at=now,
            file_hash=digest,
            file_name=name,
            page_count=pages,
            plate_count=plates,
            anchor_coverage_summary=_coverage(parsed),
            change_summary=summary,
            status="current",
        )
        current.status = "superseded"
        current.superseded_at = now
        current.superseded_by_revision_id = revision_id
        current.supersession_reason_code = supersession_reason_code
        self.config.revisions[revision_id] = new_revision
        for anchor in parsed:
            self.config.anchors[anchor.anchor_id] = anchor
        doc.current_revision_id = revision_id
        doc.revision_count = number
        doc.updated_at = now
        staled: List[str] = []
        for check in self._checks_for_document(doc.source_reference):
            if check.revision_id != current.revision_id:
                continue
            if check.status in ("withdrawn", "replaced"):
                continue
            check.status = "stale"
            check.citable = False
            check.status_reason_code = "source_revision_superseded"
            check.events.append(
                CheckEvent(
                    event="stale",
                    at=now,
                    reason_code="source_revision_superseded",
                    note=f"Revision {current.revision_id} superseded by {revision_id}.",
                )
            )
            staled.append(check.citation_check_reference)
        return {
            "source_reference": doc.source_reference,
            "current_revision_id": revision_id,
            "revision_count": number,
            "revision": {
                "revision_id": revision_id,
                "revision_number": number,
                "revision_kind": revision_kind,
                "supersession_reason_code": supersession_reason_code,
                "issued_date": issued,
                "received_at": now,
                "status": "current",
                "change_summary": summary,
            },
            "superseded_revision": {
                "revision_id": current.revision_id,
                "status": "superseded",
                "superseded_at": now,
                "superseded_by_revision_id": revision_id,
            },
            "staled_checks": sorted(staled),
        }

    # -- retirement -------------------------------------------------------

    @tool
    def retire_source_document(self, source_reference: str, retirement_reason_code: str, note: str) -> dict:
        """Terminally withdraw a holding from use while keeping its reference and history readable.

        Sets status retired with a server-set retired_at, records the reason code and note, and stales
        every citable check on the document with source_document_retired. No open, access decision or
        new check is possible afterwards, and the reference is never reissued. An already retired
        document or an unknown reason code refuses and stores nothing.

        Args:
            source_reference: Document to retire.
            retirement_reason_code: issuer_retraction, registered_in_error, donor_withdrawal,
                unrecoverable_damage or deaccessioned.
            note: Why the document leaves use, and who decided.

        Returns:
            dict: source_reference, status, retired_at, retirement_reason_code, retirement_note,
            staled_checks[] and reinstatable (true, so reinstate_source_document can be used).
        """
        return self._guard(self._retire_source_document, source_reference, retirement_reason_code, note)

    def _retire_source_document(self, source_reference, retirement_reason_code, note) -> dict:
        doc = self._doc(source_reference)
        if doc.status == "retired":
            raise Refusal(
                "document_already_retired",
                f"Document {doc.source_reference} is already retired; use reinstate_source_document to "
                f"undo a mistaken retirement.",
                "source_reference",
            )
        if not isinstance(retirement_reason_code, str) or retirement_reason_code not in RETIREMENT_REASONS:
            raise Refusal(
                "retirement_reason_not_in_catalog",
                f"retirement_reason_code must be one of {RETIREMENT_REASONS}.",
                "retirement_reason_code",
            )
        note = self._need_str(note, "note")
        now = self._now()
        staled: List[str] = []
        for check in self._checks_for_document(doc.source_reference):
            if check.status in ("withdrawn", "replaced"):
                continue
            check.status = "stale"
            check.citable = False
            check.status_reason_code = "source_document_retired"
            check.events.append(
                CheckEvent(
                    event="stale",
                    at=now,
                    reason_code="source_document_retired",
                    note=f"Document {doc.source_reference} retired.",
                )
            )
            staled.append(check.citation_check_reference)
        doc.status = "retired"
        doc.retired_at = now
        doc.retirement_reason_code = retirement_reason_code
        doc.retirement_note = note
        doc.updated_at = now
        return {
            "source_reference": doc.source_reference,
            "status": doc.status,
            "retired_at": now,
            "retirement_reason_code": retirement_reason_code,
            "retirement_note": note,
            "staled_checks": sorted(staled),
            "reinstatable": True,
        }

    @tool
    def reinstate_source_document(self, source_reference: str, note: str) -> dict:
        """Undo a mistaken retirement so the document and its current revision are openable again.

        Sets status active, clears the retirement fields and records reinstated_at. Checks staled by
        the retirement stay stale with their reason and are never revived here; each is recovered by
        recheck_citation_check against the current revision. A document that is not retired refuses.

        Args:
            source_reference: Retired document to reinstate, from search_holdings with status retired.
            note: Why the retirement was mistaken and who authorised the reinstatement.

        Returns:
            dict: source_reference, status, reinstated_at, current_revision_id, still_stale_checks[]
            and revived_checks[] (always empty, since reinstatement revives nothing).
        """
        return self._guard(self._reinstate_source_document, source_reference, note)

    def _reinstate_source_document(self, source_reference, note) -> dict:
        doc = self._doc(source_reference)
        if doc.status != "retired":
            raise Refusal(
                "document_not_retired",
                f"Document {doc.source_reference} is active, not retired; there is nothing to reinstate.",
                "source_reference",
            )
        note = self._need_str(note, "note")
        now = self._now()
        doc.status = "active"
        doc.retired_at = None
        doc.retirement_reason_code = None
        doc.retirement_note = None
        doc.reinstated_at = now
        doc.updated_at = now
        stale = sorted(
            c.citation_check_reference
            for c in self._checks_for_document(doc.source_reference)
            if c.status_reason_code == "source_document_retired"
        )
        return {
            "source_reference": doc.source_reference,
            "status": doc.status,
            "reinstated_at": now,
            "current_revision_id": doc.current_revision_id,
            "still_stale_checks": stale,
            "revived_checks": [],
        }

    # -- access decisions -------------------------------------------------

    @tool
    def record_access_decision(
        self,
        source_reference: str,
        requester_name: str,
        requester_role: str,
        purpose: str,
        decision: str,
        valid_from: str,
        valid_through: Optional[str] = None,
        refusal_reason_code: Optional[str] = None,
        first_consultation_date: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record the room's grant or refusal for consultation of a document that is not open.

        A refusal is stored and readable exactly like a grant; a later decision is a new record whose
        validity window governs. decided_by and decided_at are server-set. An open document, a retired
        document, a grant against a closed_period document whose closure has not elapsed, a refusal
        without a reason code or a reason code on a grant, an inverted window, or a first consultation
        date that is a Sunday or outside the window all refuse and store nothing.

        Args:
            source_reference: Document the request concerns.
            requester_name: Name of the person requesting consultation.
            requester_role: curator, librarian or registrar.
            purpose: attribution_verification, label_research or provenance_research.
            decision: granted or refused.
            valid_from: ISO local date (YYYY-MM-DD) from which the decision applies.
            valid_through: ISO local date through which it applies, inclusive; omit for no expiry.
            refusal_reason_code: Required when refused: donor_restriction, closure_period,
                unprocessed_collection, condition_too_fragile or rights_holder_refusal.
            first_consultation_date: Optional first on-site date (YYYY-MM-DD); must be Monday-Saturday
                and inside the validity window.
            note: Archivist's note explaining the decision.

        Returns:
            dict: the recorded decision with access_decision_reference, validity window, refusal reason,
            first consultation date, decided_by and decided_at; use the reference to audit the grant.
        """
        return self._guard(
            self._record_access_decision,
            source_reference,
            requester_name,
            requester_role,
            purpose,
            decision,
            valid_from,
            valid_through,
            refusal_reason_code,
            first_consultation_date,
            note,
        )

    def _record_access_decision(
        self,
        source_reference,
        requester_name,
        requester_role,
        purpose,
        decision,
        valid_from,
        valid_through,
        refusal_reason_code,
        first_consultation_date,
        note,
    ) -> dict:
        doc = self._doc(source_reference)
        if doc.status != "active":
            raise Refusal(
                "document_retired",
                f"Document {doc.source_reference} is retired; no access decision can be recorded for it.",
                "source_reference",
            )
        if doc.access_condition_code == "open":
            raise Refusal(
                "document_is_open",
                f"Document {doc.source_reference} is open-accessioned and needs no access decision; "
                f"open_passage can be called directly.",
                "source_reference",
            )
        requester_name = self._need_str(requester_name, "requester_name")
        if not isinstance(requester_role, str) or requester_role not in REQUESTER_ROLES:
            raise Refusal(
                "requester_role_not_in_catalog",
                f"requester_role must be one of {REQUESTER_ROLES}.",
                "requester_role",
            )
        if not isinstance(purpose, str) or purpose not in PURPOSES:
            raise Refusal(
                "purpose_not_in_catalog", f"purpose must be one of {PURPOSES}.", "purpose"
            )
        if not isinstance(decision, str) or decision not in ("granted", "refused"):
            raise Refusal("invalid_decision", "decision must be granted or refused.", "decision")
        start = self._need_date(valid_from, "valid_from")
        end = self._opt_date(valid_through, "valid_through")
        if end is not None and end < start:
            raise Refusal(
                "invalid_validity_window",
                f"valid_through {end} is before valid_from {start}.",
                "valid_through",
            )
        reason = self._opt_str(refusal_reason_code, "refusal_reason_code")
        if decision == "refused":
            if not reason:
                raise Refusal(
                    "refusal_reason_required",
                    f"A refused decision needs a refusal_reason_code from {REFUSAL_REASONS}.",
                    "refusal_reason_code",
                )
            if reason not in REFUSAL_REASONS:
                raise Refusal(
                    "refusal_reason_not_in_catalog",
                    f"refusal_reason_code must be one of {REFUSAL_REASONS}.",
                    "refusal_reason_code",
                )
        else:
            if reason:
                raise Refusal(
                    "refusal_reason_not_permitted",
                    "A granted decision carries no refusal_reason_code.",
                    "refusal_reason_code",
                )
            if doc.access_condition_code == "closed_period":
                today = self._today()
                if doc.closure_until and today <= _parse_date(doc.closure_until, "closure_until"):
                    raise Refusal(
                        "closure_period_not_elapsed",
                        f"Document {doc.source_reference} is closed through {doc.closure_until}; no access "
                        f"decision can grant consultation before then.",
                        "decision",
                    )
        first = self._opt_date(first_consultation_date, "first_consultation_date")
        if first is not None:
            if _parse_date(first, "first_consultation_date").weekday() == 6:
                raise Refusal(
                    "first_consultation_on_sunday",
                    f"first_consultation_date {first} is a Sunday; the room opens Monday-Saturday.",
                    "first_consultation_date",
                )
            if first < start:
                raise Refusal(
                    "first_consultation_before_validity",
                    f"first_consultation_date {first} is before valid_from {start}.",
                    "first_consultation_date",
                )
            if end is not None and first > end:
                raise Refusal(
                    "first_consultation_after_validity",
                    f"first_consultation_date {first} is after valid_through {end}.",
                    "first_consultation_date",
                )
        note = self._opt_str(note, "note")
        now = self._now()
        reference = self._next_id("access_decision_seq", "PA-AD-", 4)
        record = AccessDecision(
            access_decision_reference=reference,
            source_reference=doc.source_reference,
            requester_name=requester_name,
            requester_role=requester_role,
            purpose=purpose,
            decision=decision,
            valid_from=start,
            valid_through=end,
            refusal_reason_code=reason,
            first_consultation_date=first,
            note=note,
            decided_by=ARCHIVIST,
            decided_at=now,
        )
        self.config.access_decisions[reference] = record
        return self._decision_payload(record)

    # -- opening ----------------------------------------------------------

    def _access_gate(self, doc: SourceDocument) -> None:
        today = self._today()
        if doc.access_condition_code == "open":
            return
        if doc.access_condition_code == "closed_period":
            if doc.closure_until and today <= _parse_date(doc.closure_until, "closure_until"):
                raise Refusal(
                    "closure_period_not_elapsed",
                    f"Document {doc.source_reference} is closed through {doc.closure_until}; no access "
                    f"decision overrides a closure period.",
                    "source_reference",
                )
            return
        decisions = [
            d for d in self.config.access_decisions.values() if d.source_reference == doc.source_reference
        ]
        grants = [d for d in decisions if d.decision == "granted"]
        for grant in grants:
            start = _parse_date(grant.valid_from, "valid_from")
            end = _parse_date(grant.valid_through, "valid_through") if grant.valid_through else None
            if start <= today and (end is None or today <= end):
                return
        if grants:
            raise Refusal(
                "access_decision_expired",
                f"Document {doc.source_reference} is {doc.access_condition_code} and no granted decision "
                f"covers the local open date {today.isoformat()}; the window is expired or not yet begun.",
                "source_reference",
            )
        if decisions:
            raise Refusal(
                "access_decision_refused",
                f"Document {doc.source_reference} has only refused access decisions on file; the curator "
                f"must route around this source.",
                "source_reference",
            )
        raise Refusal(
            "access_decision_required",
            f"Document {doc.source_reference} is {doc.access_condition_code} and no granted access "
            f"decision is on file; record one with record_access_decision.",
            "source_reference",
        )

    @tool
    def open_passage(
        self,
        source_reference: str,
        revision_id: Optional[str] = None,
        anchor_id: Optional[str] = None,
        page_label: Optional[str] = None,
        line_start: Optional[int] = None,
        line_end: Optional[int] = None,
        plate_label: Optional[str] = None,
        image_region: Optional[str] = None,
    ) -> dict:
        """Open one anchor of one revision, return the transcribed passage and record the open event.

        The anchor is resolved by anchor_id or by page_label / plate_label with optional lines or IIIF
        region. Open documents need nothing; reading_room_only, donor_restricted and unprocessed need a
        granted decision covering the local open date; closed_period refuses until closure_until has
        passed whatever decisions exist. Opening a superseded revision is allowed for historical reading
        but citable_for_new_check is false.

        Args:
            source_reference: Document being opened.
            revision_id: Revision to open; defaults to the document's current revision.
            anchor_id: Exact anchor from the revision's anchor coverage, e.g. PA-LH-PAR-0002-R1-A01.
            page_label: Page designation used instead of anchor_id, e.g. 'p. 3'.
            line_start: First line requested when narrowing to a page_line_range anchor.
            line_end: Last line requested when narrowing to a page_line_range anchor.
            plate_label: Plate designation used instead of anchor_id for image anchors.
            image_region: IIIF region string to match an image anchor, e.g. 1240,380,900,420.

        Returns:
            dict: open_event_id, revision identity and status, the anchor fields, heading, text or
            caption, is_illustration, reproduction_permitted, opened_at and citable_for_new_check.
        """
        return self._guard(
            self._open_passage,
            source_reference,
            revision_id,
            anchor_id,
            page_label,
            line_start,
            line_end,
            plate_label,
            image_region,
        )

    def _open_passage(
        self,
        source_reference,
        revision_id,
        anchor_id,
        page_label,
        line_start,
        line_end,
        plate_label,
        image_region,
    ) -> dict:
        doc = self._doc(source_reference)
        if doc.status != "active":
            raise Refusal(
                "document_retired",
                f"Document {doc.source_reference} is retired and cannot be opened.",
                "source_reference",
            )
        target = doc.current_revision_id if revision_id is None else self._need_str(revision_id, "revision_id")
        rev = self._rev(target)
        if rev.source_reference != doc.source_reference:
            raise Refusal(
                "revision_not_of_document",
                f"Revision {rev.revision_id} belongs to {rev.source_reference}, not to "
                f"{doc.source_reference}.",
                "revision_id",
            )
        self._access_gate(doc)
        anchor = self._resolve_anchor(
            rev.revision_id,
            self._opt_str(anchor_id, "anchor_id"),
            self._opt_str(page_label, "page_label"),
            self._opt_int(line_start, "line_start", 1),
            self._opt_int(line_end, "line_end", 1),
            self._opt_str(plate_label, "plate_label"),
            self._opt_str(image_region, "image_region"),
        )
        now = self._now()
        event_id = self._next_id("open_event_seq", "PA-OPEN-", 6)
        event = OpenEvent(
            open_event_id=event_id,
            revision_id=rev.revision_id,
            source_reference=doc.source_reference,
            anchor_id=anchor.anchor_id,
            anchor_type=anchor.anchor_type,
            page_label=anchor.page_label,
            line_start=anchor.line_start,
            line_end=anchor.line_end,
            plate_label=anchor.plate_label,
            image_region=anchor.image_region,
            opened_at=now,
        )
        self.config.open_events[event_id] = event
        return {
            "open_event_id": event_id,
            "source_reference": doc.source_reference,
            "revision_id": rev.revision_id,
            "revision_number": rev.revision_number,
            "revision_status": rev.status,
            "anchor_id": anchor.anchor_id,
            "anchor_type": anchor.anchor_type,
            "page_label": anchor.page_label,
            "line_start": anchor.line_start,
            "line_end": anchor.line_end,
            "plate_label": anchor.plate_label,
            "figure_label": anchor.figure_label,
            "image_region": anchor.image_region,
            "heading": anchor.heading,
            "text": anchor.text,
            "caption": anchor.caption,
            "is_illustration": anchor.is_illustration,
            "reproduction_permitted": doc.reproduction_permitted,
            "opened_at": now,
            "citable_for_new_check": rev.status == "current",
        }

    # -- citation checks --------------------------------------------------

    def _anchor_for_check(self, check: CitationCheck) -> AnchorPassage:
        page = check.page_anchor
        image = check.image_anchor
        return self._resolve_anchor(
            check.revision_id,
            None,
            page.page_label if page else None,
            page.line_start if page else None,
            page.line_end if page else None,
            image.plate_label if image else None,
            image.image_region if image else None,
        )

    def _anchor_fields(self, anchor: AnchorPassage) -> dict:
        if anchor.anchor_type == "plate_image_region":
            return {
                "anchor_type": anchor.anchor_type,
                "page_anchor": None,
                "image_anchor": ImageAnchor(
                    plate_label=anchor.plate_label,
                    figure_label=anchor.figure_label,
                    image_region=anchor.image_region,
                ),
            }
        return {
            "anchor_type": anchor.anchor_type,
            "page_anchor": PageAnchor(
                page_label=anchor.page_label,
                line_start=anchor.line_start,
                line_end=anchor.line_end,
            ),
            "image_anchor": None,
        }

    def _library_identity(self, doc, finding, work, author, edition):
        work = self._opt_str(work, "library_work_id") or doc.library_work_id
        author = self._opt_str(author, "library_author_id") or doc.library_author_id
        edition = self._opt_str(edition, "library_edition_id") or doc.library_edition_id
        if doc.document_kind in PRINTED_KINDS:
            if not work or not author:
                raise Refusal(
                    "library_identity_required",
                    f"Document {doc.source_reference} is a printed {doc.document_kind}; a citation check "
                    f"needs library_work_id and library_author_id, supplied or already bound.",
                    "library_work_id",
                )
        if doc.library_edition_id and edition and edition != doc.library_edition_id:
            raise Refusal(
                "library_edition_mismatch",
                f"library_edition_id {edition} differs from the edition {doc.library_edition_id} bound to "
                f"document {doc.source_reference}.",
                "library_edition_id",
            )
        return work, author, edition

    @tool
    def record_citation_check(
        self,
        object_number: str,
        attribution_version: str,
        claim_element: str,
        claim_summary: str,
        finding: str,
        source_reference: str,
        revision_id: Optional[str] = None,
        anchor_id: Optional[str] = None,
        page_label: Optional[str] = None,
        line_start: Optional[int] = None,
        line_end: Optional[int] = None,
        plate_label: Optional[str] = None,
        image_region: Optional[str] = None,
        checked_wording: Optional[str] = None,
        library_work_id: Optional[str] = None,
        library_author_id: Optional[str] = None,
        library_edition_id: Optional[str] = None,
    ) -> dict:
        """Record that a cited source supports, challenges or leaves inconclusive an attribution claim.

        Requires an open event covering the same revision and anchor and requires that revision to be the
        document's current revision; opened_at is copied from that open and checked_at is server-set. For
        supports and challenges checked_wording is required and must appear in the opened passage after
        whitespace collapsing, case-insensitively; an inconclusive finding may omit it. A retired
        document, a superseded revision, a missing open, wording not in the passage, a printed kind
        without library work and author identifiers, or an edition that differs from the bound one
        refuses and stores nothing.

        Args:
            object_number: CollectionIndex object identifier, recorded verbatim, e.g. 1998.42.7.
            attribution_version: CollectionIndex attribution version, recorded verbatim, e.g. 3.
            claim_element: maker, date_of_making, place_of_making or provenance.
            claim_summary: The curator's stated claim being tested, in the curator's words.
            finding: supports, challenges or inconclusive.
            source_reference: Document cited.
            revision_id: Revision the evidence was read in; defaults to the current revision.
            anchor_id: Anchor from the opened passage.
            page_label: Page designation of the opened passage when anchor_id is omitted.
            line_start: First line of the opened passage; must match the covering open.
            line_end: Last line of the opened passage; must match the covering open.
            plate_label: Plate designation of an opened image anchor.
            image_region: IIIF region of an opened image anchor, e.g. 1240,380,900,420.
            checked_wording: Verbatim wording from the opened passage; required unless inconclusive.
            library_work_id: LibraryCatalog work identifier; defaults to the document's binding.
            library_author_id: LibraryCatalog author identifier; defaults to the document's binding.
            library_edition_id: LibraryCatalog edition actually checked; must match the bound edition.

        Returns:
            dict: the new citation_check_reference with the peer pair, claim element, finding, wording,
            source and revision binding, anchor, library identifiers, opened_at, checked_at, status and
            citable; carry the reference into SelectionDesk.
        """
        return self._guard(
            self._record_citation_check,
            object_number,
            attribution_version,
            claim_element,
            claim_summary,
            finding,
            source_reference,
            revision_id,
            anchor_id,
            page_label,
            line_start,
            line_end,
            plate_label,
            image_region,
            checked_wording,
            library_work_id,
            library_author_id,
            library_edition_id,
        )

    def _record_citation_check(
        self,
        object_number,
        attribution_version,
        claim_element,
        claim_summary,
        finding,
        source_reference,
        revision_id,
        anchor_id,
        page_label,
        line_start,
        line_end,
        plate_label,
        image_region,
        checked_wording,
        library_work_id,
        library_author_id,
        library_edition_id,
    ) -> dict:
        object_number = self._need_str(object_number, "object_number")
        attribution_version = self._need_str(attribution_version, "attribution_version")
        claim_summary = self._need_str(claim_summary, "claim_summary")
        if not isinstance(claim_element, str) or claim_element not in CLAIM_ELEMENTS:
            raise Refusal(
                "claim_element_not_in_catalog",
                f"claim_element must be one of {CLAIM_ELEMENTS}.",
                "claim_element",
            )
        if not isinstance(finding, str) or finding not in FINDINGS:
            raise Refusal("finding_not_in_catalog", f"finding must be one of {FINDINGS}.", "finding")
        doc = self._doc(source_reference)
        if doc.status != "active":
            raise Refusal(
                "document_retired",
                f"Document {doc.source_reference} is retired; no new citation check can be recorded.",
                "source_reference",
            )
        target = doc.current_revision_id if revision_id is None else self._need_str(revision_id, "revision_id")
        if target != doc.current_revision_id:
            raise Refusal(
                "revision_not_current",
                f"Revision {target} is not the current revision {doc.current_revision_id} of "
                f"{doc.source_reference}; open and check the current revision instead.",
                "revision_id",
            )
        rev = self._rev(target)
        anchor = self._resolve_anchor(
            rev.revision_id,
            self._opt_str(anchor_id, "anchor_id"),
            self._opt_str(page_label, "page_label"),
            self._opt_int(line_start, "line_start", 1),
            self._opt_int(line_end, "line_end", 1),
            self._opt_str(plate_label, "plate_label"),
            self._opt_str(image_region, "image_region"),
        )
        opened = self._covering_open(rev.revision_id, anchor.anchor_id)
        if opened is None:
            raise Refusal(
                "no_open_for_anchor",
                f"No open event covers revision {rev.revision_id} at anchor {anchor.anchor_id}; call "
                f"open_passage first and cite only what was consulted.",
                "anchor_id",
            )
        wording = self._opt_str(checked_wording, "checked_wording")
        if finding in ("supports", "challenges"):
            if not wording or not wording.strip():
                raise Refusal(
                    "checked_wording_required",
                    f"A {finding} finding needs checked_wording quoted verbatim from the opened passage.",
                    "checked_wording",
                )
            if not self._wording_in_passage(anchor, wording):
                raise Refusal(
                    "wording_not_in_opened_passage",
                    f"checked_wording does not appear in the passage opened for {anchor.anchor_id}.",
                    "checked_wording",
                )
        elif wording and not self._wording_in_passage(anchor, wording):
            raise Refusal(
                "wording_not_in_opened_passage",
                f"checked_wording does not appear in the passage opened for {anchor.anchor_id}.",
                "checked_wording",
            )
        work, author, edition = self._library_identity(
            doc, finding, library_work_id, library_author_id, library_edition_id
        )
        now = self._now()
        reference = self._next_id("citation_check_seq", "PA-CC-", 5)
        check = CitationCheck(
            citation_check_reference=reference,
            object_number=object_number,
            attribution_version=attribution_version,
            claim_element=claim_element,
            claim_summary=claim_summary,
            checked_wording=wording,
            finding=finding,
            document_language=doc.language_code,
            source_reference=doc.source_reference,
            revision_id=rev.revision_id,
            revision_number=rev.revision_number,
            library_work_id=work,
            library_author_id=author,
            library_edition_id=edition,
            opened_at=opened.opened_at,
            checked_at=now,
            checked_by=ARCHIVIST,
            status="citable",
            citable=True,
            status_reason_code=None,
            events=[CheckEvent(event="recorded", at=now)],
            **self._anchor_fields(anchor),
        )
        self.config.citation_checks[reference] = check
        return self._check_payload(check)

    @tool
    def correct_citation_check(
        self,
        citation_check_reference: str,
        reason_code: str,
        note: str,
        checked_wording: Optional[str] = None,
        claim_summary: Optional[str] = None,
        claim_element: Optional[str] = None,
        finding: Optional[str] = None,
        object_number: Optional[str] = None,
        attribution_version: Optional[str] = None,
        library_work_id: Optional[str] = None,
        library_author_id: Optional[str] = None,
        library_edition_id: Optional[str] = None,
    ) -> dict:
        """Repair a check's wording, claim, finding or peer identifiers, retaining the originals.

        Only the supplied fields change and one corrections[] entry records the reason, note, changed
        fields and prior values. The revision binding, opened_at and checked_at never change, and a
        check is never re-keyed to a different source document. A corrected checked_wording must still
        appear verbatim in the passage of the check's opened revision. Correcting a stale, replaced or
        withdrawn check is allowed and does not restore its citable flag.

        Args:
            citation_check_reference: Check to correct, e.g. PA-CC-00001.
            reason_code: miskeyed_anchor, miskeyed_peer_identity, miskeyed_wording, misstated_claim,
                misstated_finding or other_archivist_correction.
            note: What was wrong and what the correction relies on.
            checked_wording: Corrected verbatim wording from the opened passage.
            claim_summary: Corrected statement of the claim tested.
            claim_element: Corrected claim element catalog value.
            finding: Corrected finding catalog value.
            object_number: Corrected CollectionIndex object identifier.
            attribution_version: Corrected CollectionIndex attribution version.
            library_work_id: Corrected LibraryCatalog work identifier.
            library_author_id: Corrected LibraryCatalog author identifier.
            library_edition_id: Corrected LibraryCatalog edition identifier.

        Returns:
            dict: citation_check_reference, changed_fields, status, citable and the appended correction
            with its index, reason code, note, changed fields, prior values and at instant.
        """
        return self._guard(
            self._correct_citation_check,
            citation_check_reference,
            reason_code,
            note,
            checked_wording,
            claim_summary,
            claim_element,
            finding,
            object_number,
            attribution_version,
            library_work_id,
            library_author_id,
            library_edition_id,
        )

    def _correct_citation_check(
        self,
        citation_check_reference,
        reason_code,
        note,
        checked_wording,
        claim_summary,
        claim_element,
        finding,
        object_number,
        attribution_version,
        library_work_id,
        library_author_id,
        library_edition_id,
    ) -> dict:
        check = self._check(citation_check_reference)
        if not isinstance(reason_code, str) or reason_code not in CHECK_CORRECTION_REASONS:
            raise Refusal(
                "correction_reason_not_in_catalog",
                f"reason_code must be one of {CHECK_CORRECTION_REASONS}.",
                "reason_code",
            )
        note = self._need_str(note, "note")
        changes: Dict[str, object] = {}
        for field, value in (
            ("checked_wording", checked_wording),
            ("claim_summary", claim_summary),
            ("object_number", object_number),
            ("attribution_version", attribution_version),
            ("library_work_id", library_work_id),
            ("library_author_id", library_author_id),
            ("library_edition_id", library_edition_id),
        ):
            if value is None:
                continue
            if field in ("object_number", "attribution_version"):
                changes[field] = self._need_str(value, field)
            else:
                changes[field] = self._opt_str(value, field)
        if claim_element is not None:
            if claim_element not in CLAIM_ELEMENTS:
                raise Refusal(
                    "claim_element_not_in_catalog",
                    f"claim_element must be one of {CLAIM_ELEMENTS}.",
                    "claim_element",
                )
            changes["claim_element"] = claim_element
        if finding is not None:
            if finding not in FINDINGS:
                raise Refusal("finding_not_in_catalog", f"finding must be one of {FINDINGS}.", "finding")
            changes["finding"] = finding
        if not changes:
            raise Refusal(
                "no_correctable_field",
                "Supply at least one correctable field; source_reference and revision_id are never "
                "re-keyed (record a fresh check instead).",
                "citation_check_reference",
            )
        changes = {field: value for field, value in changes.items() if getattr(check, field) != value}
        if not changes:
            raise Refusal(
                "no_correctable_field",
                f"Every supplied value on {check.citation_check_reference} already matches the stored "
                f"value; supply at least one field whose value actually changes.",
                "citation_check_reference",
            )
        if "checked_wording" in changes:
            anchor = self._anchor_for_check(check)
            if not self._wording_in_passage(anchor, str(changes["checked_wording"])):
                raise Refusal(
                    "wording_not_in_opened_passage",
                    f"The corrected checked_wording is not verbatim in the passage of {anchor.anchor_id}; "
                    f"withdraw this check and record a fresh one.",
                    "checked_wording",
                )
        changed_fields = sorted(changes)
        prior = {field: getattr(check, field) for field in changed_fields}
        now = self._now()
        entry = CorrectionEntry(
            correction_index=len(check.corrections) + 1,
            reason_code=reason_code,
            note=note,
            changed_fields=changed_fields,
            prior_values=prior,
            at=now,
        )
        for field, value in changes.items():
            setattr(check, field, value)
        check.corrections.append(entry)
        check.events.append(
            CheckEvent(event="corrected", at=now, reason_code=reason_code, note=note)
        )
        return {
            "citation_check_reference": check.citation_check_reference,
            "changed_fields": changed_fields,
            "status": check.status,
            "citable": check.citable,
            "correction": entry.model_dump(),
        }

    @tool
    def withdraw_citation_check(
        self, citation_check_reference: str, withdrawal_reason_code: str, note: str
    ) -> dict:
        """Terminally retract a citable check while keeping its wording, anchor and reason readable.

        Sets status withdrawn with status_reason_code withdrawn_by_archivist and citable false and records
        the withdrawal reason and note in events[]. The wording, anchor, finding, revision binding and any
        corrections stay readable, but the check can never be cited or rechecked again. A check that is
        not currently citable, or an unknown reason code, refuses and stores nothing.

        Args:
            citation_check_reference: Check to withdraw, e.g. PA-CC-00001.
            withdrawal_reason_code: source_does_not_support, claim_withdrawn, recorded_in_error or
                duplicate_of_other_check.
            note: Why the check is retracted and what the curator should rely on instead.

        Returns:
            dict: citation_check_reference, status, citable, status_reason_code, withdrawn_at,
            withdrawal_reason_code and checked_wording_retained so the retraction stays auditable.
        """
        return self._guard(
            self._withdraw_citation_check, citation_check_reference, withdrawal_reason_code, note
        )

    def _withdraw_citation_check(self, citation_check_reference, withdrawal_reason_code, note) -> dict:
        check = self._check(citation_check_reference)
        if not isinstance(withdrawal_reason_code, str) or withdrawal_reason_code not in WITHDRAWAL_REASONS:
            raise Refusal(
                "withdrawal_reason_not_in_catalog",
                f"withdrawal_reason_code must be one of {WITHDRAWAL_REASONS}.",
                "withdrawal_reason_code",
            )
        note = self._need_str(note, "note")
        if check.status != "citable":
            raise Refusal(
                "check_not_citable",
                f"Check {check.citation_check_reference} has status {check.status}; only a citable check "
                f"can be withdrawn. Withdrawal is terminal.",
                "citation_check_reference",
            )
        now = self._now()
        check.status = "withdrawn"
        check.citable = False
        check.status_reason_code = "withdrawn_by_archivist"
        check.events.append(
            CheckEvent(
                event="withdrawn",
                at=now,
                reason_code=withdrawal_reason_code,
                note=note,
            )
        )
        return {
            "citation_check_reference": check.citation_check_reference,
            "status": check.status,
            "citable": check.citable,
            "status_reason_code": check.status_reason_code,
            "withdrawn_at": now,
            "withdrawal_reason_code": withdrawal_reason_code,
            "checked_wording_retained": check.checked_wording,
        }

    @tool
    def recheck_citation_check(
        self,
        citation_check_reference: str,
        anchor_id: Optional[str] = None,
        checked_wording: Optional[str] = None,
        finding: Optional[str] = None,
        claim_summary: Optional[str] = None,
    ) -> dict:
        """Verify the same claim against the current revision, minting a replacement check.

        Copies the peer pair, claim element and claim summary from the earlier check unless overridden,
        requires an open event covering the document's current revision at the same anchor identity (or
        the anchor_id given), and mints a new check with replaces_check_reference set while the earlier
        check becomes replaced with replaced_by_recheck. Works on a citable, stale or replaced check. A
        retired document, a withdrawn earlier check, a missing open, an anchor absent from the current
        revision, or wording that no longer appears all refuse and store nothing.

        Args:
            citation_check_reference: The earlier check being rechecked, e.g. PA-CC-00001.
            anchor_id: Anchor in the current revision to check against; defaults to the same page or plate
                anchor identity when present.
            checked_wording: Wording to verify in the current revision; defaults to the earlier wording.
            finding: Finding for the replacement check; defaults to the earlier finding.
            claim_summary: Restated claim summary when the claim itself is restated.

        Returns:
            dict: the new citation_check_reference, replaces_check_reference, peer pair, claim element,
            finding, wording, current revision binding, anchor, opened_at, checked_at, status and citable,
            plus earlier_check showing the replaced status and the new replacement reference.
        """
        return self._guard(
            self._recheck_citation_check,
            citation_check_reference,
            anchor_id,
            checked_wording,
            finding,
            claim_summary,
        )

    def _recheck_citation_check(
        self, citation_check_reference, anchor_id, checked_wording, finding, claim_summary
    ) -> dict:
        earlier = self._check(citation_check_reference)
        doc = self._doc(earlier.source_reference)
        if doc.status != "active":
            raise Refusal(
                "document_retired",
                f"Document {doc.source_reference} is retired; reinstate it before rechecking.",
                "source_reference",
            )
        if earlier.status == "withdrawn":
            raise Refusal(
                "check_withdrawn",
                f"Check {earlier.citation_check_reference} is withdrawn; withdrawal is terminal, so record "
                f"a fresh check from a fresh open instead.",
                "citation_check_reference",
            )
        rev = self._rev(doc.current_revision_id)
        if anchor_id is not None:
            anchor = self._resolve_anchor(
                rev.revision_id, self._need_str(anchor_id, "anchor_id"), None, None, None, None, None
            )
        else:
            page = earlier.page_anchor
            image = earlier.image_anchor
            anchor = self._resolve_anchor(
                rev.revision_id,
                None,
                page.page_label if page else None,
                page.line_start if page else None,
                page.line_end if page else None,
                image.plate_label if image else None,
                image.image_region if image else None,
            )
        opened = self._covering_open(rev.revision_id, anchor.anchor_id)
        if opened is None:
            raise Refusal(
                "no_open_for_anchor",
                f"No open event covers the current revision {rev.revision_id} at anchor "
                f"{anchor.anchor_id}; open the current revision first.",
                "anchor_id",
            )
        result_finding = earlier.finding if finding is None else finding
        if not isinstance(result_finding, str) or result_finding not in FINDINGS:
            raise Refusal("finding_not_in_catalog", f"finding must be one of {FINDINGS}.", "finding")
        wording = earlier.checked_wording if checked_wording is None else self._opt_str(
            checked_wording, "checked_wording"
        )
        if result_finding in ("supports", "challenges"):
            if not wording:
                raise Refusal(
                    "checked_wording_required",
                    f"A {result_finding} finding needs checked_wording; the earlier check carries none.",
                    "checked_wording",
                )
            if not self._wording_in_passage(anchor, wording):
                raise Refusal(
                    "wording_not_in_current_revision",
                    f"The wording no longer appears in revision {rev.revision_id} at {anchor.anchor_id}; "
                    f"record a fresh check with the new wording and finding, then withdraw the old one.",
                    "checked_wording",
                )
        summary = earlier.claim_summary if claim_summary is None else self._need_str(
            claim_summary, "claim_summary"
        )
        now = self._now()
        reference = self._next_id("citation_check_seq", "PA-CC-", 5)
        check = CitationCheck(
            citation_check_reference=reference,
            object_number=earlier.object_number,
            attribution_version=earlier.attribution_version,
            claim_element=earlier.claim_element,
            claim_summary=summary,
            checked_wording=wording,
            finding=result_finding,
            document_language=doc.language_code,
            source_reference=doc.source_reference,
            revision_id=rev.revision_id,
            revision_number=rev.revision_number,
            library_work_id=earlier.library_work_id,
            library_author_id=earlier.library_author_id,
            library_edition_id=earlier.library_edition_id,
            opened_at=opened.opened_at,
            checked_at=now,
            checked_by=ARCHIVIST,
            status="citable",
            citable=True,
            status_reason_code=None,
            replaces_check_reference=earlier.citation_check_reference,
            events=[CheckEvent(event="recorded", at=now, note=f"Recheck of {earlier.citation_check_reference}.")],
            **self._anchor_fields(anchor),
        )
        self.config.citation_checks[reference] = check
        earlier.status = "replaced"
        earlier.citable = False
        earlier.status_reason_code = "replaced_by_recheck"
        earlier.replaced_by_check_reference = reference
        earlier.events.append(
            CheckEvent(
                event="replaced",
                at=now,
                reason_code="replaced_by_recheck",
                note=f"Replaced by {reference} against revision {rev.revision_id}.",
            )
        )
        payload = self._check_payload(check)
        payload["earlier_check"] = {
            "citation_check_reference": earlier.citation_check_reference,
            "status": earlier.status,
            "citable": earlier.citable,
            "status_reason_code": earlier.status_reason_code,
            "replaced_by_check_reference": earlier.replaced_by_check_reference,
        }
        return payload


DATABASE_SCHEMA = [
    CorrectionEntry,
    CheckEvent,
    AnchorPassage,
    SourceRevision,
    SourceDocument,
    AccessDecision,
    PageAnchor,
    ImageAnchor,
    CitationCheck,
    OpenEvent,
    MainModel,
]

TOOL_CLASS = SourceArchive

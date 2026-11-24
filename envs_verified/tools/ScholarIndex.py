"""ScholarIndex — the scholarly index editor's desk at Marston Library, Calder University.

Maintains the published record of articles keyed by DOI (venue, typed dates, author
order, abstract, preprint relations) and records dated, field-by-field index checks
against the library's held edition record so the reference librarian can carry a
documented disagreement — never a chosen winner — into a numbered bibliography.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

try:  # pragma: no cover - zoneinfo is available on the target runtime
    from zoneinfo import ZoneInfo

    CHICAGO_TZ = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    CHICAGO_TZ = timezone(timedelta(hours=-5))
TIME_ZONE = "America/Chicago"

PUBLICATION_TYPES = [
    "journal-article",
    "proceedings-article",
    "book-chapter",
    "posted-content",
    "book",
]
RELATION_TYPES = ["is-preprint-of", "has-preprint", "is-version-of", "is-same-as"]
ASSERTED_BY = ["publisher", "aggregator"]
DATE_TYPES = ["published-online", "published-print", "issued"]
DATE_PRECISIONS = ["year", "year-month", "year-month-day"]
AUTHOR_SEQUENCES = ["first", "additional"]
CHECK_FIELDS = [
    "title",
    "venue",
    "publisher",
    "publication_year",
    "author_order",
    "author_count",
]
CHECK_STATUSES = ["AGREE", "DISAGREE", "NOT_COMPARABLE", "NOT_SUPPLIED"]
OVERALL_STANDINGS = ["AGREE", "DISAGREE", "PARTIAL", "NOT_COMPARABLE"]
VERSION_CITED_VALUES = [
    "published version of record",
    "preprint",
    "other version",
]
MATCHED_DATE_TYPES = ["published-online", "published-print", "issued", "none"]

CORRECTION_REASONS = [
    "publisher_metadata_correction",
    "publication_date_corrected",
    "author_order_corrected",
    "author_name_corrected",
    "orcid_added",
    "venue_corrected",
    "title_corrected",
    "abstract_corrected",
    "typo",
]
RETIREMENT_REASONS = [
    "recorded_in_error",
    "wrong_doi",
    "duplicate",
    "not_the_published_version",
]
CHECK_VOID_REASONS = [
    "wrong_held_facts",
    "wrong_edition_reference",
    "wrong_doi_supplied",
    "superseded_by_newer_check",
]
DRAFT_DISCARD_REASONS = [
    "mistyped_doi",
    "wrong_venue",
    "duplicate_of_indexed_doi",
    "abandoned",
    "other",
]
RELATION_INACTIVATION_REASONS = ["endpoint_retired", "wrong_relation"]
EVENT_TYPES = [
    "article_registered",
    "article_corrected",
    "relation_recorded",
    "article_retired",
    "check_issued",
    "check_voided",
    "draft_discarded",
]

RawRow = Dict[str, Union[str, int, List[int], List[str], None]]
PriorValue = Union[
    None,
    str,
    int,
    List[str],
    List[Dict[str, Union[str, int, List[int], List[str], None]]],
]
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
DOI_PREFIXES = ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/",
                "http://dx.doi.org/", "doi:")
ORCID_RE = re.compile(r"^https://orcid\.org/(\d{4}-\d{4}-\d{4}-\d{3}[\dX])$")
ISSN_RE = re.compile(r"^\d{4}-?\d{3}[\dX]$")

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def strip_doi_prefix(value: str) -> str:
    """Trim a DOI string and strip its resolver prefix, keeping original casing."""
    text = (value or "").strip()
    lowered = text.lower()
    for prefix in DOI_PREFIXES:
        if lowered.startswith(prefix):
            text = text[len(prefix):]
            break
    return text.strip()


def normalize_doi(value: str) -> str:
    """Normalize a DOI string: trim, strip resolver prefix, lowercase."""
    return strip_doi_prefix(value).lower()


def doi_syntax_ok(value: str) -> bool:
    if not value:
        return False
    if any(ch.isspace() for ch in value):
        return False
    return bool(DOI_RE.match(value))


def issn_check_ok(value: str) -> bool:
    digits = value.replace("-", "").upper()
    if len(digits) != 8:
        return False
    total = 0
    for index, ch in enumerate(digits[:7]):
        if not ch.isdigit():
            return False
        total += int(ch) * (8 - index)
    last = digits[7]
    remainder = (11 - (total % 11)) % 11
    expected = "X" if remainder == 10 else str(remainder)
    return last == expected


def orcid_check_ok(value: str) -> bool:
    match = ORCID_RE.match(value)
    if not match:
        return False
    body = match.group(1).replace("-", "")
    total = 0
    for ch in body[:15]:
        total = (total + int(ch)) * 2
    remainder = total % 11
    result = (12 - remainder) % 11
    expected = "X" if result == 10 else str(result)
    return body[15] == expected


def classify_identifier(value: str) -> str:
    """Classify an identifier string into a family name."""
    raw = (value or "").strip()
    compact = raw.replace("-", "").replace(" ", "").upper()
    lowered = raw.lower()
    for prefix in DOI_PREFIXES:
        if lowered.startswith(prefix):
            return "doi"
    if DOI_RE.match(normalize_doi(raw)):
        return "doi"
    if re.match(r"^\d{9}[\dX]$", compact):
        return "isbn"
    if re.match(r"^\d{13}$", compact):
        return "isbn"
    if ISSN_RE.match(raw) or (re.match(r"^\d{7}[\dX]$", compact) and len(compact) == 8):
        return "issn"
    if re.match(r"^NCT\d{8}$", compact):
        return "registration"
    if re.match(r"^\d{4}-\d{6}-\d{2}$", raw):
        return "registration"
    if re.match(r"^EUDRACT", compact):
        return "registration"
    return "unknown"


def parse_instant(value: str) -> datetime:
    return datetime.fromisoformat(value)


def to_utc_iso(value: str) -> str:
    return parse_instant(value).astimezone(timezone.utc).replace(
        microsecond=0
    ).isoformat()


def chicago_of(value: str) -> Dict[str, str]:
    moment = parse_instant(value).astimezone(CHICAGO_TZ)
    return {
        "utc": parse_instant(value).astimezone(timezone.utc).isoformat(),
        "local": moment.isoformat(),
        "time_zone": TIME_ZONE,
    }


def chicago_date(value: str) -> str:
    return parse_instant(value).astimezone(CHICAGO_TZ).date().isoformat()


def fold_text(value: Optional[str]) -> str:
    """Case- and punctuation-folded text for comparison."""
    if not value:
        return ""
    lowered = value.lower()
    kept = [ch if (ch.isalnum() or ch.isspace()) else " " for ch in lowered]
    return " ".join("".join(kept).split())


def fold_person(value: Optional[str]) -> str:
    return fold_text(value)


def parse_iso_date(value: str) -> str:
    text = (value or "").strip()
    parsed = datetime.strptime(text, "%Y-%m-%d").date()
    if parsed.isoformat() != text:
        raise ValueError(text)
    return text


def strip_markup(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    return " ".join(text.split())


# --------------------------------------------------------------------------- #
# Reference data
# --------------------------------------------------------------------------- #

VENUES: Dict[str, Dict[str, Optional[str]]] = {
    "ARGH": {
        "venue_code": "ARGH",
        "venue_title": "Ashbury Review of Great Lakes History",
        "publisher": "Marston Scholarly Press",
        "issn_print": "2770-4416",
        "issn_online": "2770-4424",
        "venue_type": "journal",
    },
    "MAS": {
        "venue_code": "MAS",
        "venue_title": "Midwestern Archival Studies",
        "publisher": "Calder University Press",
        "issn_print": "2688-3090",
        "issn_online": None,
        "venue_type": "journal",
    },
    "CULP-HIST": {
        "venue_code": "CULP-HIST",
        "venue_title": "Calder Studies in Regional History",
        "publisher": "Calder University Press",
        "issn_print": None,
        "issn_online": None,
        "venue_type": "book-series",
    },
}


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #


class Venue(BaseModel):
    venue_code: str
    venue_title: str
    publisher: str
    issn_print: Optional[str] = None
    issn_online: Optional[str] = None
    venue_type: str


class PublicationDate(BaseModel):
    date_type: Literal["published-online", "published-print", "issued"]
    date_parts: List[int] = Field(default_factory=list)
    precision: Literal["year", "year-month", "year-month-day"] = "year"
    date_source: str = ""


class ArticleAuthor(BaseModel):
    position: int = 0
    sequence: Literal["first", "additional"] = "additional"
    given: str = ""
    family: str = ""
    name_as_published: str = ""
    orcid: Optional[str] = None
    affiliation_names: List[str] = Field(default_factory=list)


class VersionRelation(BaseModel):
    relation_id: str
    from_doi: str
    to_doi: str
    relation_type: Literal[
        "is-preprint-of", "has-preprint", "is-version-of", "is-same-as"
    ]
    asserted_by: Literal["publisher", "aggregator"]
    evidence_note: str = ""
    recorded_at: str
    status: Literal["active", "inactive"] = "active"
    inactivation_reason: Optional[str] = None


class ArticleRecord(BaseModel):
    article_id: str
    doi: str
    doi_as_registered: str
    publication_type: Literal[
        "journal-article",
        "proceedings-article",
        "book-chapter",
        "posted-content",
        "book",
    ]
    title: str
    subtitle: Optional[str] = None
    venue_code: Optional[str] = None
    venue_title: Optional[str] = None
    publisher: Optional[str] = None
    issn_values: List[Dict[str, str]] = Field(default_factory=list)
    volume: Optional[str] = None
    issue: Optional[str] = None
    page_range: Optional[str] = None
    language: Optional[str] = None
    subject_terms: List[str] = Field(default_factory=list)
    abstract_text: str = ""
    index_status: Literal["active", "retired"] = "active"
    superseded_by_doi: Optional[str] = None
    reinstates_article_id: Optional[str] = None
    revision_number: int = 1
    indexed_at: str = ""
    last_updated_at: str = ""
    dates: List[PublicationDate] = Field(default_factory=list)
    authors: List[ArticleAuthor] = Field(default_factory=list)


class DraftFields(BaseModel):
    publication_type: Optional[
        Literal[
            "journal-article",
            "proceedings-article",
            "book-chapter",
            "posted-content",
            "book",
        ]
    ] = None
    title: Optional[str] = None
    subtitle: Optional[str] = None
    venue_code: Optional[str] = None
    publisher: Optional[str] = None
    volume: Optional[str] = None
    issue: Optional[str] = None
    page_range: Optional[str] = None
    language: Optional[str] = None
    subject_terms: Optional[List[str]] = None
    abstract_text: Optional[str] = None
    dates: Optional[List[PublicationDate]] = None
    authors: Optional[List[ArticleAuthor]] = None


class IndexDraft(BaseModel):
    draft_id: str
    doi: str = ""
    doi_as_registered: str = ""
    draft_fields: DraftFields = Field(default_factory=DraftFields)
    updated_at: str = ""


class ComparisonRow(BaseModel):
    field: Literal[
        "title",
        "venue",
        "publisher",
        "publication_year",
        "author_order",
        "author_count",
    ]
    status: Literal["AGREE", "DISAGREE", "NOT_COMPARABLE", "NOT_SUPPLIED"]
    held_value: Optional[
        Union[str, int, List[str], List[Dict[str, Union[str, List[int]]]]]
    ] = None
    published_value: Optional[
        Union[str, int, List[str], List[Dict[str, Union[str, List[int]]]]]
    ] = None
    matched_date_type: Optional[
        Literal["published-online", "published-print", "issued", "none"]
    ] = None
    version_difference: bool = False
    note: Optional[str] = None


class HeldFacts(BaseModel):
    title_as_held: Optional[str] = None
    year_as_held: Optional[int] = None
    authors_as_held: Optional[List[str]] = None
    publisher_as_held: Optional[str] = None
    venue_as_held: Optional[str] = None
    edition_id: Optional[str] = None
    isbn_as_held: Optional[str] = None


class IndexCheck(BaseModel):
    index_check_ref: str
    doi_supplied: str
    doi: str
    article_id: str
    version_cited: Literal[
        "published version of record", "preprint", "other version"
    ]
    related_published_doi: Optional[str] = None
    version_note: Optional[str] = None
    held_facts: HeldFacts = Field(default_factory=HeldFacts)
    comparisons: List[ComparisonRow] = Field(default_factory=list)
    overall_standing: Literal["AGREE", "DISAGREE", "PARTIAL", "NOT_COMPARABLE"]
    disagreement_count: int = 0
    index_currency_as_of: str = ""
    checked_at: str = ""
    checked_by: str = "scholarly index editor"
    status: Literal["issued", "voided"] = "issued"
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    voided_at: Optional[str] = None
    replaced_by_index_check_ref: Optional[str] = None


class IndexEvent(BaseModel):
    event_id: str
    event_type: Literal[
        "article_registered",
        "article_corrected",
        "relation_recorded",
        "article_retired",
        "check_issued",
        "check_voided",
        "draft_discarded",
    ]
    article_id: Optional[str] = None
    doi: Optional[str] = None
    index_check_ref: Optional[str] = None
    at: str = ""
    actor: str = "scholarly index editor"
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    prior_values: Dict[str, PriorValue] = Field(default_factory=dict)


class MainModel(BaseModel):
    current_time: str = "2026-07-20T15:00:00+00:00"
    index_currency_as_of: str = "2026-07-17"
    article_seq: int = 3
    draft_seq: int = 1
    relation_seq: int = 1
    check_seq: int = 0
    event_seq: int = 3
    venues: Dict[str, Venue] = Field(
        default_factory=lambda: {
            code: Venue(**row) for code, row in VENUES.items()
        }
    )
    articles: Dict[str, ArticleRecord] = Field(default_factory=dict)
    drafts: Dict[str, IndexDraft] = Field(default_factory=dict)
    relations: Dict[str, VersionRelation] = Field(default_factory=dict)
    checks: Dict[str, IndexCheck] = Field(default_factory=dict)
    events: Dict[str, IndexEvent] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    Venue,
    PublicationDate,
    ArticleAuthor,
    VersionRelation,
    ArticleRecord,
    DraftFields,
    IndexDraft,
    ComparisonRow,
    HeldFacts,
    IndexCheck,
    IndexEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/articles",
        "/relations",
        "/events",
        "/drafts",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/index_currency_as_of",
        "/article_seq",
        "/draft_seq",
        "/relation_seq",
        "/check_seq",
        "/event_seq",
        "/articles",
        "/drafts",
        "/relations",
        "/checks",
        "/events",
        "/venues",
    ],
    "collections": {
        "/articles": {"key": "article_id", "counter": "/article_seq"},
        "/drafts": {"key": "draft_id", "counter": "/draft_seq"},
        "/relations": {"key": "relation_id", "counter": "/relation_seq"},
        "/checks": {"key": "index_check_ref", "counter": "/check_seq"},
        "/events": {"key": "event_id", "counter": "/event_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring."""
    articles = after.get("articles", {}) or {}
    active: Dict[str, str] = {}
    for aid, row in articles.items():
        doi = (row or {}).get("doi") or ""
        if (row or {}).get("index_status") == "active":
            if doi in active:
                raise ValueError(
                    f"articles.{aid}.doi: DOI {doi} is already active on "
                    f"{active[doi]}; only one active record per normalized DOI is "
                    "allowed (retire the other record first)."
                )
            active[doi] = aid
        venue_code = (row or {}).get("venue_code")
        if venue_code and venue_code not in (after.get("venues") or {}):
            raise ValueError(
                f"articles.{aid}.venue_code: {venue_code!r} is not a reference "
                f"venue; accepted codes are {sorted((after.get('venues') or {}).keys())}."
            )
    before_articles = before.get("articles", {}) or {}
    for aid, row in articles.items():
        old = before_articles.get(aid)
        if old is None:
            continue
        if old.get("doi") != row.get("doi"):
            raise ValueError(
                f"articles.{aid}.doi: a DOI never changes; retire the record and "
                f"register {row.get('doi')!r} separately."
            )
    events_before = before.get("events", {}) or {}
    for eid, row in (after.get("events", {}) or {}).items():
        old = events_before.get(eid)
        if old is not None and old != row:
            raise ValueError(
                f"events.{eid}: index events are append-only and may not be rewritten."
            )
    relations = after.get("relations", {}) or {}
    for rid, row in relations.items():
        for endpoint in ("from_doi", "to_doi"):
            doi = (row or {}).get(endpoint)
            if doi and doi not in active and doi not in {
                a.get("doi") for a in articles.values()
            }:
                raise ValueError(
                    f"relations.{rid}.{endpoint}: DOI {doi} has no article record; "
                    "record both endpoints before relating them."
                )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


def _opening_articles() -> Dict[str, ArticleRecord]:
    marisol = ArticleAuthor(
        position=1,
        sequence="first",
        given="Marisol",
        family="Okonkwo",
        name_as_published="Marisol Okonkwo",
        orcid="https://orcid.org/0000-0002-1825-0097",
        affiliation_names=["Calder University"],
    )
    daniel = ArticleAuthor(
        position=2,
        sequence="additional",
        given="Daniel",
        family="Okonkwo",
        name_as_published="Daniel Okonkwo",
        orcid=None,
        affiliation_names=[],
    )
    art1 = ArticleRecord(
        article_id="ART-000001",
        doi="10.1234/example.2026.0211",
        doi_as_registered="10.1234/example.2026.0211",
        publication_type="journal-article",
        title="Shoreline Labor and the Great Lakes Timber Trade, 1880-1915",
        subtitle=None,
        venue_code="ARGH",
        venue_title="Ashbury Review of Great Lakes History",
        publisher="Marston Scholarly Press",
        issn_values=[{"value": "2770-4416", "issn_type": "print"},
                     {"value": "2770-4424", "issn_type": "online"}],
        volume="42",
        issue="2",
        page_range="211-238",
        language="en",
        subject_terms=["History"],
        abstract_text=(
            "Shoreline labor organized the Great Lakes timber trade between 1880 "
            "and 1915, and the wharf ledgers record its hiring practices."
        ),
        index_status="active",
        revision_number=1,
        indexed_at="2026-07-15T14:22:00+00:00",
        last_updated_at="2026-07-15T14:22:00+00:00",
        dates=[
            PublicationDate(
                date_type="published-online",
                date_parts=[2025, 11, 4],
                precision="year-month-day",
                date_source="publisher-deposit",
            ),
            PublicationDate(
                date_type="published-print",
                date_parts=[2026, 4],
                precision="year-month",
                date_source="publisher-deposit",
            ),
        ],
        authors=[marisol, daniel],
    )
    art2 = ArticleRecord(
        article_id="ART-000002",
        doi="10.48550/arxiv.2503.01122",
        doi_as_registered="10.48550/arXiv.2503.01122",
        publication_type="posted-content",
        title="Shoreline Labor and the Great Lakes Timber Trade, 1880-1915",
        subtitle=None,
        venue_code=None,
        venue_title=None,
        publisher=None,
        issn_values=[],
        language="en",
        subject_terms=["History"],
        abstract_text=(
            "Preprint version of a study of shoreline labor in the Great Lakes "
            "timber trade."
        ),
        index_status="active",
        revision_number=1,
        indexed_at="2026-07-15T14:25:00+00:00",
        last_updated_at="2026-07-15T14:25:00+00:00",
        dates=[
            PublicationDate(
                date_type="issued",
                date_parts=[2025, 3, 14],
                precision="year-month-day",
                date_source="arxiv-listing",
            )
        ],
        authors=[
            ArticleAuthor(
                position=1,
                sequence="first",
                given="Marisol",
                family="Okonkwo",
                name_as_published="M. Okonkwo",
                orcid="https://orcid.org/0000-0002-1825-0097",
                affiliation_names=["Calder University"],
            ),
            ArticleAuthor(
                position=2,
                sequence="additional",
                given="Daniel",
                family="Okonkwo",
                name_as_published="D. Okonkwo",
                orcid=None,
                affiliation_names=[],
            ),
        ],
    )
    art3 = ArticleRecord(
        article_id="ART-000003",
        doi="10.48550/arxiv.2601.00417",
        doi_as_registered="10.48550/arXiv.2601.00417",
        publication_type="posted-content",
        title="Wharf Ledgers as Evidence",
        subtitle=None,
        venue_code=None,
        venue_title=None,
        publisher=None,
        issn_values=[],
        language="en",
        subject_terms=["History", "Archival Studies"],
        abstract_text=(
            "A methodological note on reading wharf ledgers as evidence of "
            "harbor employment."
        ),
        index_status="active",
        revision_number=1,
        indexed_at="2026-07-16T09:10:00+00:00",
        last_updated_at="2026-07-16T09:10:00+00:00",
        dates=[
            PublicationDate(
                date_type="issued",
                date_parts=[2026, 1, 12],
                precision="year-month-day",
                date_source="arxiv-listing",
            )
        ],
        authors=[
            ArticleAuthor(
                position=1,
                sequence="first",
                given="Adaeze",
                family="Nwosu",
                name_as_published="A. Nwosu",
                orcid=None,
                affiliation_names=["Calder University"],
            )
        ],
    )
    return {row.article_id: row for row in (art1, art2, art3)}


def _opening_relations() -> Dict[str, VersionRelation]:
    rel = VersionRelation(
        relation_id="REL-000001",
        from_doi="10.1234/example.2026.0211",
        to_doi="10.48550/arxiv.2503.01122",
        relation_type="has-preprint",
        asserted_by="publisher",
        evidence_note="Crossref relation map on the published deposit.",
        recorded_at="2026-07-15T14:26:00+00:00",
        status="active",
    )
    return {rel.relation_id: rel}


def _opening_drafts() -> Dict[str, IndexDraft]:
    draft = IndexDraft(
        draft_id="DFT-000001",
        doi="10.1234/example.2026.0402",
        doi_as_registered="10.1234/example.2026.0402",
        draft_fields={
            "publication_type": "journal-article",
            "title": "Harbor Payrolls and the Seasonal Wharf Economy",
            "subtitle": None,
            "venue_code": "MAS",
            "publisher": None,
            "volume": None,
            "issue": None,
            "page_range": None,
            "language": "en",
            "subject_terms": ["History"],
            "abstract_text": "",
            "dates": [
                {
                    "date_type": "published-online",
                    "date_parts": [2026, 3, 5],
                    "date_source": "publisher-deposit",
                }
            ],
            "authors": [
                {
                    "sequence": "first",
                    "given": "Adaeze",
                    "family": "Nwosu",
                    "name_as_published": "A. Nwosu",
                    "orcid": None,
                    "affiliation_names": ["Calder University"],
                }
            ],
        },
        updated_at="2026-07-17T16:40:00+00:00",
    )
    return {draft.draft_id: draft}


def _opening_events() -> Dict[str, IndexEvent]:
    rows = [
        IndexEvent(
            event_id="EVT-000001",
            event_type="article_registered",
            article_id="ART-000001",
            doi="10.1234/example.2026.0211",
            at="2026-07-15T14:22:00+00:00",
            changed_fields=[],
            prior_values={},
        ),
        IndexEvent(
            event_id="EVT-000002",
            event_type="article_registered",
            article_id="ART-000002",
            doi="10.48550/arxiv.2503.01122",
            at="2026-07-15T14:25:00+00:00",
            changed_fields=[],
            prior_values={},
        ),
        IndexEvent(
            event_id="EVT-000003",
            event_type="article_registered",
            article_id="ART-000003",
            doi="10.48550/arxiv.2601.00417",
            at="2026-07-16T09:10:00+00:00",
            changed_fields=[],
            prior_values={},
        ),
    ]
    return {row.event_id: row for row in rows}


class ScholarIndex:
    """The scholarly index editor's desk at Marston Library."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not config:
            self.config.articles = _opening_articles()
            self.config.relations = _opening_relations()
            self.config.drafts = _opening_drafts()
            self.config.events = _opening_events()

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    def _now(self) -> str:
        return self.config.current_time

    def _error(self, code: str, message: str, field: Optional[str] = None) -> dict:
        return {
            "status": "error",
            "error": {"code": code, "message": message, "field": field},
        }

    def _next_event_id(self) -> str:
        while True:
            self.config.event_seq += 1
            candidate = f"EVT-{self.config.event_seq:06d}"
            if candidate not in self.config.events:
                return candidate

    def _append_event(
        self,
        event_type: str,
        *,
        article_id: Optional[str] = None,
        doi: Optional[str] = None,
        index_check_ref: Optional[str] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
        prior_values: Optional[Dict[str, object]] = None,
    ) -> IndexEvent:
        event_id = self._next_event_id()
        event = IndexEvent(
            event_id=event_id,
            event_type=event_type,
            article_id=article_id,
            doi=doi,
            index_check_ref=index_check_ref,
            at=self._now(),
            reason_code=reason_code,
            note=note,
            changed_fields=changed_fields or [],
            prior_values=prior_values or {},
        )
        self.config.events[event_id] = event
        return event

    def _find_active_by_doi(self, doi: str) -> Optional[ArticleRecord]:
        for row in self.config.articles.values():
            if row.doi == doi and row.index_status == "active":
                return row
        return None

    def _find_any_by_doi(self, doi: str) -> List[ArticleRecord]:
        rows = [r for r in self.config.articles.values() if r.doi == doi]
        return sorted(rows, key=lambda r: r.article_id)

    def _venue_for(self, code: Optional[str]) -> Optional[Venue]:
        if not code:
            return None
        return self.config.venues.get(code)

    def _issn_values(self, code: Optional[str]) -> List[Dict[str, str]]:
        venue = self._venue_for(code)
        if venue is None:
            return []
        out: List[Dict[str, str]] = []
        if venue.issn_print:
            out.append({"value": venue.issn_print, "issn_type": "print"})
        if venue.issn_online:
            out.append({"value": venue.issn_online, "issn_type": "online"})
        return out

    def _active_relations_for(self, doi: str) -> List[VersionRelation]:
        rows = [
            r
            for r in self.config.relations.values()
            if r.status == "active" and (r.from_doi == doi or r.to_doi == doi)
        ]
        return sorted(rows, key=lambda r: r.relation_id)

    def _all_relations_for(self, doi: str) -> List[VersionRelation]:
        rows = [
            r
            for r in self.config.relations.values()
            if r.from_doi == doi or r.to_doi == doi
        ]
        return sorted(rows, key=lambda r: r.relation_id)

    def _relation_links(self, article: ArticleRecord) -> List[dict]:
        out: List[dict] = []
        for rel in self._all_relations_for(article.doi):
            outgoing = rel.from_doi == article.doi
            row = {
                "relation_id": rel.relation_id,
                "direction": "outgoing" if outgoing else "incoming",
                "relation_type": rel.relation_type,
                "to_doi": rel.to_doi if outgoing else rel.from_doi,
                "asserted_by": rel.asserted_by,
                "evidence_note": rel.evidence_note,
                "status": rel.status,
            }
            if rel.inactivation_reason:
                row["inactivation_reason"] = rel.inactivation_reason
            out.append(row)
        return out

    def _relation_map(self, article: ArticleRecord) -> Dict[str, List[dict]]:
        mapping: Dict[str, List[dict]] = {}
        for rel in self._active_relations_for(article.doi):
            if rel.from_doi != article.doi:
                continue
            mapping.setdefault(rel.relation_type, []).append(
                {
                    "id": rel.to_doi,
                    "id-type": "doi",
                    "asserted-by": rel.asserted_by,
                }
            )
        return mapping

    def _date_objects(self, article: ArticleRecord) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for date in article.dates:
            out[date.date_type] = {"date-parts": [list(date.date_parts)]}
        return out

    def _author_array(self, article: ArticleRecord) -> List[dict]:
        rows: List[dict] = []
        for author in sorted(article.authors, key=lambda a: a.position):
            row: Dict[str, object] = {
                "given": author.given,
                "family": author.family,
                "sequence": author.sequence,
                "affiliation": [{"name": name} for name in author.affiliation_names],
            }
            if author.orcid:
                row["ORCID"] = author.orcid
            rows.append(row)
        return rows

    def _work_message(self, article: ArticleRecord) -> dict:
        message: Dict[str, object] = {
            "DOI": article.doi_as_registered,
            "type": article.publication_type,
            "title": [article.title],
        }
        if article.subtitle:
            message["subtitle"] = [article.subtitle]
        if article.venue_title:
            message["container-title"] = [article.venue_title]
        if article.publisher:
            message["publisher"] = article.publisher
        issns = [row["value"] for row in article.issn_values]
        if issns:
            message["ISSN"] = issns
            message["ISSN-type"] = [
                {"value": row["value"], "type": row["issn_type"]}
                for row in article.issn_values
            ]
        message.update(self._date_objects(article))
        if article.volume:
            message["volume"] = article.volume
        if article.issue:
            message["issue"] = article.issue
        if article.page_range:
            message["page"] = article.page_range
        message["author"] = self._author_array(article)
        message["abstract"] = article.abstract_text
        relations = self._relation_map(article)
        if relations:
            message["relation"] = relations
        if article.language:
            message["language"] = article.language
        message["subject"] = list(article.subject_terms)
        message["article_id"] = article.article_id
        message["index_status"] = article.index_status
        message["revision_number"] = article.revision_number
        return message

    def _trim_item(self, article: ArticleRecord) -> dict:
        item: Dict[str, object] = {
            "DOI": article.doi_as_registered,
            "type": article.publication_type,
            "title": [article.title],
        }
        if article.venue_title:
            item["container-title"] = [article.venue_title]
        item.update(self._date_objects(article))
        item["author"] = [
            {
                "given": author.given,
                "family": author.family,
                "sequence": author.sequence,
            }
            for author in sorted(article.authors, key=lambda a: a.position)
        ]
        item["article_id"] = article.article_id
        item["index_status"] = article.index_status
        return item

    def _record_view(self, article: ArticleRecord) -> dict:
        history = sorted(
            (
                e
                for e in self.config.events.values()
                if e.article_id == article.article_id
            ),
            key=lambda e: e.event_id,
        )
        return {
            "article_id": article.article_id,
            "doi": article.doi,
            "doi_as_registered": article.doi_as_registered,
            "publication_type": article.publication_type,
            "title": article.title,
            "subtitle": article.subtitle,
            "venue_code": article.venue_code,
            "venue_title": article.venue_title,
            "publisher": article.publisher,
            "issn_values": [dict(row) for row in article.issn_values],
            "volume": article.volume,
            "issue": article.issue,
            "page_range": article.page_range,
            "language": article.language,
            "subject_terms": list(article.subject_terms),
            "abstract_text": article.abstract_text,
            "index_status": article.index_status,
            "superseded_by_doi": article.superseded_by_doi,
            "reinstates_article_id": article.reinstates_article_id,
            "revision_number": article.revision_number,
            "indexed_at": article.indexed_at,
            "last_updated_at": article.last_updated_at,
            "dates": [
                {
                    "date_type": date.date_type,
                    "date_parts": list(date.date_parts),
                    "precision": date.precision,
                    "date_source": date.date_source,
                }
                for date in article.dates
            ],
            "authors": [
                {
                    "position": author.position,
                    "sequence": author.sequence,
                    "given": author.given,
                    "family": author.family,
                    "name_as_published": author.name_as_published,
                    "orcid": author.orcid,
                    "affiliation_names": list(author.affiliation_names),
                }
                for author in sorted(article.authors, key=lambda a: a.position)
            ],
            "relations": self._relation_links(article),
            "revision_history": [
                {
                    "event_id": e.event_id,
                    "event_type": e.event_type,
                    "at": e.at,
                    "reason_code": e.reason_code,
                    "note": e.note,
                    "changed_fields": list(e.changed_fields),
                    "prior_values": dict(e.prior_values),
                }
                for e in history
            ],
        }

    def _validate_identifier(self, value: str) -> Optional[dict]:
        family = classify_identifier(value)
        if family == "doi":
            return None
        normalized = normalize_doi(value)
        if family == "isbn":
            return self._error(
                "invalid_identifier",
                f"{value} is an ISBN, which identifies a library edition, not a "
                "published article record; ask TitleIndex for edition identifiers.",
                "doi",
            )
        if family == "issn":
            return self._error(
                "invalid_identifier",
                f"{value} is an ISSN, which identifies a venue; the venue record "
                "belongs to TitleIndex and the index covers it through venue_code.",
                "doi",
            )
        if family == "registration":
            return self._error(
                "invalid_identifier",
                f"{value} is a study registration identifier, which is owned by "
                "StudyRegistry and is never substituted for a DOI.",
                "doi",
            )
        return self._error(
            "invalid_identifier",
            f"{value} is not a DOI; a DOI must match 10.<4-9 digit registrant>/<suffix> "
            f"(normalized {normalized!r}).",
            "doi",
        )

    def _normalize_doi_or_error(
        self, value: str
    ) -> Tuple[Optional[str], Optional[dict]]:
        if not isinstance(value, str):
            return None, self._error(
                "invalid_argument", "doi must be a non-empty string.", "doi"
            )
        if not value.strip():
            return None, self._error(
                "invalid_argument", "doi must be a non-empty string.", "doi"
            )
        refusal = self._validate_identifier(value)
        if refusal:
            return None, refusal
        normalized = normalize_doi(value)
        if not doi_syntax_ok(normalized):
            return None, self._error(
                "invalid_identifier",
                f"{value!r} does not match the DOI syntax "
                "10.<4-9 digit registrant>/<suffix>.",
                "doi",
            )
        return normalized, None

    # ------------------------------------------------------------------ #
    # Discovery / read tools
    # ------------------------------------------------------------------ #

    @tool
    def search_articles(
        self,
        query: Optional[str] = None,
        author_family: Optional[str] = None,
        author_given: Optional[str] = None,
        venue_code: Optional[str] = None,
        issn: Optional[str] = None,
        year: Optional[int] = None,
        publication_type: Optional[str] = None,
        include_retired: bool = False,
        rows: int = 20,
        offset: int = 0,
    ) -> dict:
        """Search registered published records; unsent drafts are never returned.

        Args:
            query: Free-text words matched case-insensitively against title,
                subtitle, abstract, author names and subject terms.
            author_family: Family name of any published author.
            author_given: Given name or initial of a published author.
            venue_code: Reference venue code such as ARGH, MAS or CULP-HIST.
            issn: ISSN as printed, with or without hyphen, of the referenced venue.
            year: Four-digit year matched against any typed date of the record.
            publication_type: journal-article, proceedings-article, book-chapter,
                posted-content or book.
            include_retired: Include retired records. Defaults to false.
            rows: Page size, 1 to 100. Defaults to 20.
            offset: Zero-based offset into the ordered result set. Defaults to 0.

        Returns:
            A Crossref-shaped work list with total-results, items-per-page, offset and
            trimmed items carrying DOI, article_id and index_status, plus
            index_currency_as_of.
        """
        if publication_type is not None and publication_type not in PUBLICATION_TYPES:
            return self._error(
                "invalid_filter",
                "publication_type must be one of "
                + ", ".join(PUBLICATION_TYPES)
                + ".",
                "publication_type",
            )
        if year is not None and (isinstance(year, bool) or not isinstance(year, int)):
            return self._error(
                "invalid_filter", "year must be an integer four-digit year.", "year"
            )
        if isinstance(rows, bool) or not isinstance(rows, int):
            return self._error("invalid_filter", "rows must be an integer.", "rows")
        if isinstance(offset, bool) or not isinstance(offset, int):
            return self._error(
                "invalid_filter", "offset must be an integer.", "offset"
            )
        if rows < 1:
            return self._error(
                "invalid_filter", "rows must be between 1 and 100.", "rows"
            )
        if rows > 100:
            rows = 100
        if offset < 0:
            return self._error(
                "invalid_filter", "offset must be zero or greater.", "offset"
            )
        if not isinstance(include_retired, bool):
            return self._error(
                "invalid_filter", "include_retired must be a boolean.",
                "include_retired",
            )
        for name, value in (
            ("query", query),
            ("author_family", author_family),
            ("author_given", author_given),
            ("venue_code", venue_code),
            ("issn", issn),
        ):
            if value is not None and not isinstance(value, str):
                return self._error(
                    "invalid_filter", f"{name} must be a string.", name
                )

        wanted_issn = None
        if issn is not None:
            wanted_issn = issn.replace("-", "").strip().upper()

        candidates = sorted(
            self.config.articles.values(), key=lambda a: a.article_id
        )
        matched: List[ArticleRecord] = []
        for article in candidates:
            if article.index_status == "retired" and not include_retired:
                continue
            if publication_type is not None and (
                article.publication_type != publication_type
            ):
                continue
            if venue_code is not None and (article.venue_code or "") != venue_code:
                continue
            if year is not None and not any(
                date.date_parts and date.date_parts[0] == year
                for date in article.dates
            ):
                continue
            if author_family is not None:
                wanted = author_family.strip().lower()
                if not any(
                    author.family.lower() == wanted for author in article.authors
                ):
                    continue
            if author_given is not None:
                wanted = author_given.strip().lower()
                if not any(
                    wanted in author.given.lower()
                    or author.name_as_published.lower().startswith(wanted)
                    for author in article.authors
                ):
                    continue
            if wanted_issn is not None:
                venue = self._venue_for(article.venue_code)
                pool = []
                if venue is not None:
                    pool = [venue.issn_print or "", venue.issn_online or ""]
                if wanted_issn not in [p.replace("-", "").upper() for p in pool]:
                    continue
            if query is not None:
                needle = query.strip().lower()
                if needle:
                    haystack = " ".join(
                        [
                            article.title or "",
                            article.subtitle or "",
                            article.abstract_text or "",
                            " ".join(
                                f"{a.given} {a.family} {a.name_as_published}"
                                for a in article.authors
                            ),
                            " ".join(article.subject_terms),
                        ]
                    ).lower()
                    if needle not in haystack:
                        continue
            matched.append(article)

        total = len(matched)
        page = matched[offset: offset + rows]
        return {
            "status": "ok",
            "message-type": "work-list",
            "message-version": "1.0.0",
            "message": {
                "total-results": total,
                "items-per-page": rows,
                "offset": offset,
                "items": [self._trim_item(a) for a in page],
            },
            "index_currency_as_of": self.config.index_currency_as_of,
        }

    @tool
    def resolve_doi(self, doi: str) -> dict:
        """Resolve one DOI exactly as held against this index and return the published record.

        Args:
            doi: DOI string as held, with or without resolver prefix and in any
                casing, for example https://doi.org/10.1234/Example.2026.0211. An
                ISBN, ISSN or study-registration identifier is refused with the owning
                desk named.

        Returns:
            A Crossref-shaped work envelope with message-type work: the full published
            record and its relation map, or status retired with surviving_doi. Unknown
            DOIs are refused.
        """
        normalized, refusal = self._normalize_doi_or_error(doi)
        if refusal:
            return refusal
        active = self._find_active_by_doi(normalized)
        if active is not None:
            return {
                "status": "ok",
                "message-type": "work",
                "message-version": "1.0.0",
                "message": self._work_message(active),
                "index_currency_as_of": self.config.index_currency_as_of,
            }
        retired = [
            r for r in self._find_any_by_doi(normalized)
            if r.index_status == "retired"
        ]
        if retired:
            record = retired[-1]
            reason = None
            for event in sorted(
                self.config.events.values(), key=lambda e: e.event_id
            ):
                if (
                    event.event_type == "article_retired"
                    and event.article_id == record.article_id
                ):
                    reason = event.reason_code
            return {
                "status": "retired",
                "message-type": "work",
                "message-version": "1.0.0",
                "message": {
                    "DOI": record.doi_as_registered,
                    "title": [record.title],
                    "article_id": record.article_id,
                    "index_status": "retired",
                    "superseded_by_doi": record.superseded_by_doi,
                    "retired_reason_code": reason,
                },
                "surviving_doi": record.superseded_by_doi,
                "index_currency_as_of": self.config.index_currency_as_of,
            }
        return self._error(
            "doi_not_found",
            f"Resource not found: no index record for DOI {normalized}.",
            "doi",
        )

    @tool
    def validate_doi(self, doi: str) -> dict:
        """Check a DOI string's syntax and identifier family before any write or comparison.

        Args:
            doi: Identifier string as typed or held, in any casing and with or
                without a resolver prefix. An ISBN, ISSN or study-registration value
                is reported as its own family with the desk that owns it.

        Returns:
            A validation result with valid, doi_normalized, identifier_family,
            owning_desk, reason, and whether a record already holds the DOI
            (exists, existing_article_id, index_status, superseded_by_doi).
        """
        if not isinstance(doi, str):
            return self._error(
                "invalid_argument", "doi must be a non-empty string.", "doi"
            )
        if not doi.strip():
            return self._error(
                "invalid_argument", "doi must be a non-empty string.", "doi"
            )
        family = classify_identifier(doi)
        if family != "doi":
            desk = {
                "isbn": "TitleIndex",
                "issn": "TitleIndex",
                "registration": "StudyRegistry",
            }.get(family, "ScholarIndex")
            reason = {
                "isbn": "An ISBN identifies a library edition, not a published "
                "article record; ask TitleIndex for edition identifiers.",
                "issn": "An ISSN identifies a venue, not an article; the venue "
                "record belongs to TitleIndex and is referenced here by venue_code.",
                "registration": "A study registration identifier is owned by "
                "StudyRegistry and is cited separately from the DOI.",
                "unknown": "The value is not a DOI; a DOI must match "
                "10.<4-9 digit registrant>/<suffix>.",
            }[family]
            return {
                "valid": False,
                "doi": doi,
                "doi_normalized": None,
                "identifier_family": family,
                "owning_desk": desk,
                "reason": reason,
                "exists": False,
                "existing_article_id": None,
                "index_status": None,
                "superseded_by_doi": None,
            }
        normalized = normalize_doi(doi)
        if not doi_syntax_ok(normalized):
            return {
                "valid": False,
                "doi": doi,
                "doi_normalized": None,
                "identifier_family": "unknown",
                "owning_desk": "ScholarIndex",
                "reason": "The value is not a DOI; a DOI must match "
                "10.<4-9 digit registrant>/<suffix> with no whitespace.",
                "exists": False,
                "existing_article_id": None,
                "index_status": None,
                "superseded_by_doi": None,
            }
        rows = self._find_any_by_doi(normalized)
        active = [r for r in rows if r.index_status == "active"]
        existing = active[0] if active else (rows[-1] if rows else None)
        return {
            "valid": True,
            "doi": doi,
            "doi_normalized": normalized,
            "identifier_family": "doi",
            "owning_desk": "ScholarIndex",
            "reason": None,
            "exists": existing is not None,
            "existing_article_id": existing.article_id if existing else None,
            "index_status": existing.index_status if existing else None,
            "superseded_by_doi": existing.superseded_by_doi if existing else None,
        }

    @tool
    def get_article(self, article_id: str) -> dict:
        """Read one complete indexed article record, active or retired.

        Args:
            article_id: Local record identity such as ART-000001, as returned by
                search_articles, resolve_doi or a recorded index check.

        Returns:
            The record with dates[], ordered authors[], relations[] and
            revision_history[] from the audit. Unsent drafts are never returned;
            an unknown article_id is refused.
        """
        if not isinstance(article_id, str) or not article_id.strip():
            return self._error(
                "invalid_argument",
                "article_id must be a non-empty string.",
                "article_id",
            )
        article = self.config.articles.get(article_id.strip())
        if article is None:
            return self._error(
                "article_not_found",
                f"No index record with article_id {article_id}.",
                "article_id",
            )
        return self._record_view(article)

    # ------------------------------------------------------------------ #
    # Parsers shared by draft and write tools
    # ------------------------------------------------------------------ #

    def _parse_dates(
        self, raw: Optional[List[RawRow]]
    ) -> Tuple[Optional[List[PublicationDate]], Optional[dict]]:
        if not isinstance(raw, list):
            return None, self._error(
                "invalid_dates", "dates must be an array of date objects.", "dates"
            )
        parsed: List[PublicationDate] = []
        seen: List[str] = []
        for index, entry in enumerate(raw):
            if not isinstance(entry, dict):
                return None, self._error(
                    "invalid_dates",
                    f"dates[{index}] must be an object with date_type and date_parts.",
                    "dates",
                )
            date_type = entry.get("date_type")
            if date_type not in DATE_TYPES:
                return None, self._error(
                    "invalid_dates",
                    f"dates[{index}].date_type must be one of "
                    + ", ".join(DATE_TYPES)
                    + ".",
                    "dates",
                )
            if date_type in seen:
                return None, self._error(
                    "invalid_dates",
                    f"dates[{index}].date_type {date_type} appears more than once; "
                    "at most one entry per date_type is allowed.",
                    "dates",
                )
            parts = entry.get("date_parts")
            if not isinstance(parts, list) or not (1 <= len(parts) <= 3):
                return None, self._error(
                    "invalid_dates",
                    f"dates[{index}].date_parts must be an integer array of length 1 "
                    "to 3.",
                    "dates",
                )
            numbers: List[int] = []
            for part in parts:
                if isinstance(part, bool) or not isinstance(part, int):
                    return None, self._error(
                        "invalid_dates",
                        f"dates[{index}].date_parts must contain integers only.",
                        "dates",
                    )
                numbers.append(part)
            try:
                if len(numbers) == 1:
                    if not (1000 <= numbers[0] <= 9999):
                        raise ValueError
                elif len(numbers) == 2:
                    datetime(numbers[0], numbers[1], 1)
                else:
                    datetime(numbers[0], numbers[1], numbers[2])
            except (ValueError, TypeError):
                return None, self._error(
                    "invalid_dates",
                    f"dates[{index}].date_parts {numbers} is not a real calendar date.",
                    "dates",
                )
            precision = DATE_PRECISIONS[len(numbers) - 1]
            supplied_precision = entry.get("precision")
            if supplied_precision is not None and supplied_precision != precision:
                return None, self._error(
                    "invalid_dates",
                    f"dates[{index}].precision {supplied_precision!r} disagrees with "
                    f"a date_parts length of {len(numbers)}; expected {precision}.",
                    "dates",
                )
            source = entry.get("date_source")
            if source is None:
                source = "publisher-deposit"
            if not isinstance(source, str):
                return None, self._error(
                    "invalid_dates",
                    f"dates[{index}].date_source must be a string.",
                    "dates",
                )
            seen.append(date_type)
            parsed.append(
                PublicationDate(
                    date_type=date_type,
                    date_parts=numbers,
                    precision=precision,
                    date_source=source,
                )
            )
        return parsed, None

    def _parse_authors(
        self, raw: Optional[List[RawRow]]
    ) -> Tuple[Optional[List[ArticleAuthor]], Optional[dict]]:
        if not isinstance(raw, list):
            return None, self._error(
                "invalid_authors",
                "authors must be an array of author objects.",
                "authors",
            )
        parsed: List[ArticleAuthor] = []
        for index, entry in enumerate(raw):
            if not isinstance(entry, dict):
                return None, self._error(
                    "invalid_authors",
                    f"authors[{index}] must be an object with given and family.",
                    "authors",
                )
            given = entry.get("given")
            family = entry.get("family")
            if not isinstance(given, str) or not given.strip():
                return None, self._error(
                    "invalid_authors",
                    f"authors[{index}].given must be a non-empty string.",
                    "authors",
                )
            if not isinstance(family, str) or not family.strip():
                return None, self._error(
                    "invalid_authors",
                    f"authors[{index}].family must be a non-empty string.",
                    "authors",
                )
            sequence = entry.get("sequence")
            if sequence is None:
                sequence = "first" if index == 0 else "additional"
            if sequence not in AUTHOR_SEQUENCES:
                return None, self._error(
                    "invalid_authors",
                    f"authors[{index}].sequence must be first or additional.",
                    "authors",
                )
            if index == 0 and sequence != "first":
                return None, self._error(
                    "invalid_authors",
                    "authors[0].sequence must be first; position 1 carries the first "
                    "author sequence.",
                    "authors",
                )
            if index > 0 and sequence != "additional":
                return None, self._error(
                    "invalid_authors",
                    f"authors[{index}].sequence must be additional; only position 1 "
                    "carries first.",
                    "authors",
                )
            display = entry.get("name_as_published")
            if display is None:
                display = f"{given.strip()} {family.strip()}"
            if not isinstance(display, str):
                return None, self._error(
                    "invalid_authors",
                    f"authors[{index}].name_as_published must be a string.",
                    "authors",
                )
            orcid = entry.get("orcid")
            if orcid is not None:
                if not isinstance(orcid, str) or not orcid_check_ok(orcid):
                    return None, self._error(
                        "invalid_orcid",
                        f"authors[{index}].orcid {orcid!r} is not a valid ORCID; "
                        "expected https://orcid.org/0000-0000-0000-0000 with a valid "
                        "ISO 7064 MOD 11-2 check digit, or null.",
                        "authors",
                    )
            affiliations = entry.get("affiliation_names")
            if affiliations is None:
                affiliations = []
            if not isinstance(affiliations, list) or not all(
                isinstance(name, str) for name in affiliations
            ):
                return None, self._error(
                    "invalid_authors",
                    f"authors[{index}].affiliation_names must be an array of strings.",
                    "authors",
                )
            parsed.append(
                ArticleAuthor(
                    position=index + 1,
                    sequence=sequence,
                    given=given.strip(),
                    family=family.strip(),
                    name_as_published=display.strip(),
                    orcid=orcid,
                    affiliation_names=list(affiliations),
                )
            )
        return parsed, None

    def _draft_readiness(self, fields: DraftFields) -> Tuple[bool, List[str]]:
        missing: List[str] = []
        if not fields.publication_type:
            missing.append("publication_type")
        if not (fields.title or "").strip():
            missing.append("title")
        if not fields.dates:
            missing.append("dates")
        if not fields.authors:
            missing.append("authors")
        if fields.publication_type != "posted-content" and not fields.venue_code:
            missing.append("venue_code")
        return (not missing, missing)

    def _draft_view(self, draft: IndexDraft) -> dict:
        fields = draft.draft_fields
        ready, missing = self._draft_readiness(fields)
        return {
            "draft_id": draft.draft_id,
            "doi": draft.doi,
            "doi_as_registered": draft.doi_as_registered,
            "publication_type": fields.publication_type,
            "title": fields.title,
            "registration_ready": ready,
            "missing_fields": missing,
            "updated_at": draft.updated_at,
        }

    def _full_draft_fields(self, fields: DraftFields) -> dict:
        return {
            "publication_type": fields.publication_type,
            "title": fields.title,
            "subtitle": fields.subtitle,
            "venue_code": fields.venue_code,
            "publisher": fields.publisher,
            "volume": fields.volume,
            "issue": fields.issue,
            "page_range": fields.page_range,
            "language": fields.language,
            "subject_terms": None
            if fields.subject_terms is None
            else list(fields.subject_terms),
            "abstract_text": fields.abstract_text,
            "dates": None
            if fields.dates is None
            else [
                {
                    "date_type": date.date_type,
                    "date_parts": list(date.date_parts),
                    "precision": date.precision,
                    "date_source": date.date_source,
                }
                for date in fields.dates
            ],
            "authors": None
            if fields.authors is None
            else [
                {
                    "sequence": author.sequence,
                    "given": author.given,
                    "family": author.family,
                    "name_as_published": author.name_as_published,
                    "orcid": author.orcid,
                    "affiliation_names": list(author.affiliation_names),
                }
                for author in fields.authors
            ],
        }

    # ------------------------------------------------------------------ #
    # Reference data and draft tools
    # ------------------------------------------------------------------ #

    @tool
    def list_reference_data(self) -> dict:
        """Return every closed catalogue, the venues, and the desk clock and currency date.

        Returns:
            publication_types, relation_types, asserted_by, date_types,
            date_precisions, author_sequences, check_fields, check_statuses,
            overall_standings, version_cited values, matched_date_type values,
            reason_codes, venues[], index_currency_as_of and current_time with its
            America/Chicago local rendering.
        """
        now = self._now()
        local = chicago_of(now)["local"]
        moment = parse_instant(local)
        weekday = moment.strftime("%A")
        return {
            "index_currency_as_of": self.config.index_currency_as_of,
            "current_time": {
                "utc": parse_instant(now).astimezone(timezone.utc).isoformat(),
                "local": local,
                "time_zone": TIME_ZONE,
                "weekday": weekday,
                "reference_desk_open": weekday not in ("Saturday", "Sunday")
                and 9 <= moment.hour < 17,
            },
            "publication_types": list(PUBLICATION_TYPES),
            "relation_types": list(RELATION_TYPES),
            "asserted_by": list(ASSERTED_BY),
            "date_types": list(DATE_TYPES),
            "date_precisions": list(DATE_PRECISIONS),
            "author_sequences": list(AUTHOR_SEQUENCES),
            "check_fields": list(CHECK_FIELDS),
            "check_statuses": list(CHECK_STATUSES),
            "overall_standings": list(OVERALL_STANDINGS),
            "version_cited_values": list(VERSION_CITED_VALUES),
            "matched_date_types": list(MATCHED_DATE_TYPES),
            "reason_codes": {
                "corrections": list(CORRECTION_REASONS),
                "retirements": list(RETIREMENT_REASONS),
                "check_voids": list(CHECK_VOID_REASONS),
                "draft_discards": list(DRAFT_DISCARD_REASONS),
                "relation_inactivations": list(RELATION_INACTIVATION_REASONS),
            },
            "venues": [
                {
                    "venue_code": venue.venue_code,
                    "venue_title": venue.venue_title,
                    "publisher": venue.publisher,
                    "issn_print": venue.issn_print,
                    "issn_online": venue.issn_online,
                    "venue_type": venue.venue_type,
                }
                for venue in sorted(
                    self.config.venues.values(), key=lambda v: v.venue_code
                )
            ],
        }

    @tool
    def save_index_draft(
        self,
        doi: str,
        draft_id: Optional[str] = None,
        publication_type: Optional[str] = None,
        title: Optional[str] = None,
        subtitle: Optional[str] = None,
        venue_code: Optional[str] = None,
        publisher: Optional[str] = None,
        volume: Optional[str] = None,
        issue: Optional[str] = None,
        page_range: Optional[str] = None,
        language: Optional[str] = None,
        subject_terms: Optional[List[str]] = None,
        abstract_text: Optional[str] = None,
        dates: Optional[List[RawRow]] = None,
        authors: Optional[List[RawRow]] = None,
    ) -> dict:
        """Stage an unsent article record; nothing becomes resolvable until registration.

        Args:
            doi: DOI as deposited, with or without resolver prefix. Required even when
                amending. An ISBN, ISSN or registration identifier is refused naming
                its owning desk.
            draft_id: Existing draft to amend, from list_index_drafts. Omit to start
                a new draft.
            publication_type: journal-article, proceedings-article, book-chapter,
                posted-content or book.
            title: Primary title as published.
            subtitle: Subtitle as published.
            venue_code: Venue from list_reference_data, required at registration for
                every type except posted-content.
            publisher: Publisher as published; derived from the venue when omitted.
            volume: Volume as published.
            issue: Issue as published.
            page_range: Page range as published, for example 211-238.
            language: Language code as published, for example en.
            subject_terms: Subject terms as strings; an empty array clears them.
            abstract_text: Abstract as plain text; any JATS markup is stripped.
            dates: Typed dates, each with date_type, date_parts (integer array of
                length 1 to 3) and date_source. At most one entry per date_type; an
                empty array clears the staged dates.
            authors: Published author list in order, each with sequence, given,
                family, name_as_published, orcid (valid ORCID URL or null) and
                affiliation_names. Position is derived from array order.

        Returns:
            The staged draft with draft_id, doi_as_registered, the full draft_fields
            payload and updated_at; that draft_id is what register_article_record
            consumes.
        """
        normalized, refusal = self._normalize_doi_or_error(doi)
        if refusal:
            return refusal
        if publication_type is not None and publication_type not in PUBLICATION_TYPES:
            return self._error(
                "invalid_argument",
                "publication_type must be one of "
                + ", ".join(PUBLICATION_TYPES)
                + ".",
                "publication_type",
            )
        for name, value in (
            ("title", title),
            ("subtitle", subtitle),
            ("venue_code", venue_code),
            ("publisher", publisher),
            ("volume", volume),
            ("issue", issue),
            ("page_range", page_range),
            ("language", language),
            ("abstract_text", abstract_text),
        ):
            if value is not None and not isinstance(value, str):
                return self._error(
                    "invalid_argument", f"{name} must be a string.", name
                )
        if subject_terms is not None:
            if not isinstance(subject_terms, list) or not all(
                isinstance(term, str) for term in subject_terms
            ):
                return self._error(
                    "invalid_argument",
                    "subject_terms must be an array of strings.",
                    "subject_terms",
                )
        if venue_code is not None and venue_code not in self.config.venues:
            return self._error(
                "unknown_venue",
                f"venue_code {venue_code!r} is not reference data; accepted codes are "
                + ", ".join(sorted(self.config.venues))
                + ".",
                "venue_code",
            )

        existing: Optional[IndexDraft] = None
        if draft_id is not None:
            if not isinstance(draft_id, str) or not draft_id.strip():
                return self._error(
                    "invalid_argument",
                    "draft_id must be a non-empty string when supplied.",
                    "draft_id",
                )
            existing = self.config.drafts.get(draft_id.strip())
            if existing is None:
                return self._error(
                    "draft_not_found",
                    f"No open draft with draft_id {draft_id}.",
                    "draft_id",
                )

        for other in self.config.drafts.values():
            if existing is not None and other.draft_id == existing.draft_id:
                continue
            if other.doi == normalized:
                return self._error(
                    "draft_exists",
                    f"Draft {other.draft_id} already stages DOI {normalized}; amend "
                    "that draft instead of opening a second one.",
                    "doi",
                )
        active = self._find_active_by_doi(normalized)
        if active is not None:
            return self._error(
                "duplicate_doi",
                f"DOI {normalized} is already held by active record "
                f"{active.article_id}; correct that record instead of staging a "
                "draft.",
                "doi",
            )

        if existing is not None:
            fields = existing.draft_fields.model_copy(deep=True)
        else:
            fields = DraftFields()
        if publication_type is not None:
            fields.publication_type = publication_type
        if title is not None:
            fields.title = title
        if subtitle is not None:
            fields.subtitle = subtitle
        if venue_code is not None:
            fields.venue_code = venue_code
        if publisher is not None:
            fields.publisher = publisher
        if volume is not None:
            fields.volume = volume
        if issue is not None:
            fields.issue = issue
        if page_range is not None:
            fields.page_range = page_range
        if language is not None:
            fields.language = language
        if subject_terms is not None:
            fields.subject_terms = list(subject_terms)
        if abstract_text is not None:
            fields.abstract_text = strip_markup(abstract_text)
        if dates is not None:
            parsed_dates, refusal = self._parse_dates(dates)
            if refusal:
                return refusal
            fields.dates = parsed_dates
        if authors is not None:
            parsed_authors, refusal = self._parse_authors(authors)
            if refusal:
                return refusal
            fields.authors = parsed_authors

        if existing is None:
            self.config.draft_seq += 1
            while f"DFT-{self.config.draft_seq:06d}" in self.config.drafts:
                self.config.draft_seq += 1
            draft = IndexDraft(
                draft_id=f"DFT-{self.config.draft_seq:06d}",
                doi=normalized,
                doi_as_registered=strip_doi_prefix(doi),
                draft_fields=fields,
                updated_at=self._now(),
            )
            self.config.drafts[draft.draft_id] = draft
        else:
            existing.doi = normalized
            existing.doi_as_registered = strip_doi_prefix(doi)
            existing.draft_fields = fields
            existing.updated_at = self._now()
            draft = existing
        return {
            "draft_id": draft.draft_id,
            "doi": draft.doi,
            "doi_as_registered": draft.doi_as_registered,
            "draft_fields": self._full_draft_fields(draft.draft_fields),
            "updated_at": draft.updated_at,
        }

    @tool
    def list_index_drafts(self, doi: Optional[str] = None) -> dict:
        """List open unsent drafts with their registration readiness.

        Args:
            doi: Restrict to the draft staged for this DOI, matched after
                normalization.

        Returns:
            drafts[] newest first with draft_id, doi, publication_type, title,
            registration_ready, missing_fields and updated_at, plus the total.
        """
        normalized: Optional[str] = None
        if doi is not None:
            if not isinstance(doi, str):
                return self._error(
                    "invalid_argument",
                    "doi must be a string when supplied.",
                    "doi",
                )
            normalized = normalize_doi(doi)
        rows = [
            draft
            for draft in self.config.drafts.values()
            if normalized is None or draft.doi == normalized
        ]
        rows.sort(key=lambda d: (d.updated_at, d.draft_id), reverse=True)
        return {
            "drafts": [self._draft_view(draft) for draft in rows],
            "total": len(rows),
        }

    @tool
    def discard_index_draft(
        self,
        draft_id: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Throw away an unsent draft with a reason; no article_id is minted or freed.

        Args:
            draft_id: Draft to discard, from list_index_drafts.
            reason_code: One of mistyped_doi, wrong_venue, duplicate_of_indexed_doi,
                abandoned, other.
            note: Free note recording what was wrong with the staged record.

        Returns:
            draft_id, discarded, reason_code, note, discarded_at and the audit
            event_id; the discarded DOI remains registrable later.
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return self._error(
                "invalid_argument",
                "draft_id must be a non-empty string.",
                "draft_id",
            )
        draft = self.config.drafts.get(draft_id.strip())
        if draft is None:
            return self._error(
                "draft_not_found",
                f"No open draft with draft_id {draft_id}.",
                "draft_id",
            )
        if reason_code not in DRAFT_DISCARD_REASONS:
            return self._error(
                "invalid_reason_code",
                "reason_code must be one of "
                + ", ".join(DRAFT_DISCARD_REASONS)
                + ".",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._error(
                "invalid_argument", "note must be a string.", "note"
            )
        event = self._append_event(
            "draft_discarded",
            doi=draft.doi,
            reason_code=reason_code,
            note=note,
            changed_fields=["draft_id"],
            prior_values={"draft_id": draft.draft_id},
        )
        del self.config.drafts[draft.draft_id]
        return {
            "draft_id": draft.draft_id,
            "discarded": True,
            "reason_code": reason_code,
            "note": note,
            "discarded_at": event.at,
            "event_id": event.event_id,
        }

    # ------------------------------------------------------------------ #
    # Index maintenance writes
    # ------------------------------------------------------------------ #

    def _allocate_article_id(self) -> str:
        while True:
            self.config.article_seq += 1
            candidate = f"ART-{self.config.article_seq:06d}"
            if candidate not in self.config.articles:
                return candidate

    def _allocate_relation_id(self) -> str:
        while True:
            self.config.relation_seq += 1
            candidate = f"REL-{self.config.relation_seq:06d}"
            if candidate not in self.config.relations:
                return candidate

    def _advance_currency(self) -> None:
        today = chicago_date(self._now())
        if today > self.config.index_currency_as_of:
            self.config.index_currency_as_of = today

    @tool
    def register_article_record(
        self,
        draft_id: str,
        reinstates_article_id: Optional[str] = None,
    ) -> dict:
        """Register a staged draft as a resolvable record with a minted article_id.

        Args:
            draft_id: Draft to register, from list_index_drafts or save_index_draft.
                The draft must carry a valid DOI, a publication_type, a title, at
                least one typed date, an author list whose first position carries
                sequence first, and a venue_code unless the type is posted-content.
            reinstates_article_id: Article id of the retired record for the same DOI
                that this registration replaces; required only when that DOI already
                has a retired record and no active one.

        Returns:
            The new record's article_id, DOI, derived venue facts, dates, authors,
            index_currency_as_of and the audit event_id. The draft is deleted; a
            duplicate active DOI is refused.
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return self._error(
                "invalid_argument",
                "draft_id must be a non-empty string.",
                "draft_id",
            )
        draft = self.config.drafts.get(draft_id.strip())
        if draft is None:
            return self._error(
                "draft_not_found",
                f"No open draft with draft_id {draft_id}.",
                "draft_id",
            )
        fields = draft.draft_fields
        ready, missing = self._draft_readiness(fields)
        if not ready:
            return self._error(
                "incomplete_draft",
                "Draft " + draft.draft_id + " is missing " + ", ".join(missing)
                + "; the draft is kept intact.",
                "draft_id",
            )
        normalized = draft.doi
        active = self._find_active_by_doi(normalized)
        if active is not None:
            return self._error(
                "duplicate_doi",
                f"DOI {normalized} is already held by active record "
                f"{active.article_id}; correct that record instead.",
                "draft_id",
            )
        retired = [
            row
            for row in self._find_any_by_doi(normalized)
            if row.index_status == "retired"
        ]
        reinstates: Optional[str] = None
        if retired:
            if not isinstance(reinstates_article_id, str) or not (
                reinstates_article_id.strip()
            ):
                return self._error(
                    "reinstatement_required",
                    f"DOI {normalized} has retired record {retired[-1].article_id}; "
                    "supply reinstates_article_id naming that record to register it "
                    "again.",
                    "reinstates_article_id",
                )
            named = self.config.articles.get(reinstates_article_id.strip())
            if named is None:
                return self._error(
                    "article_not_found",
                    f"No index record with article_id {reinstates_article_id}.",
                    "reinstates_article_id",
                )
            if named.index_status != "retired":
                return self._error(
                    "invalid_reinstatement",
                    f"Record {named.article_id} is not retired; only a retired record "
                    "can be reinstated.",
                    "reinstates_article_id",
                )
            if named.doi != normalized:
                return self._error(
                    "invalid_reinstatement",
                    f"Record {named.article_id} holds DOI {named.doi}, not "
                    f"{normalized}.",
                    "reinstates_article_id",
                )
            reinstates = named.article_id

        venue = self._venue_for(fields.venue_code)
        if fields.venue_code and venue is None:
            return self._error(
                "unknown_venue",
                f"venue_code {fields.venue_code!r} is not reference data; accepted "
                "codes are " + ", ".join(sorted(self.config.venues)) + ".",
                "venue_code",
            )
        publisher = fields.publisher
        if publisher is None and venue is not None:
            publisher = venue.publisher

        article_id = self._allocate_article_id()
        record = ArticleRecord(
            article_id=article_id,
            doi=normalized,
            doi_as_registered=strip_doi_prefix(draft.doi_as_registered)
            or normalized,
            publication_type=fields.publication_type,
            title=(fields.title or "").strip(),
            subtitle=fields.subtitle,
            venue_code=fields.venue_code,
            venue_title=venue.venue_title if venue else None,
            publisher=publisher,
            issn_values=self._issn_values(fields.venue_code),
            volume=fields.volume,
            issue=fields.issue,
            page_range=fields.page_range,
            language=fields.language,
            subject_terms=list(fields.subject_terms or []),
            abstract_text=fields.abstract_text or "",
            index_status="active",
            superseded_by_doi=None,
            reinstates_article_id=reinstates,
            revision_number=1,
            indexed_at=self._now(),
            last_updated_at=self._now(),
            dates=[d.model_copy(deep=True) for d in (fields.dates or [])],
            authors=[a.model_copy(deep=True) for a in (fields.authors or [])],
        )
        self.config.articles[article_id] = record
        self._advance_currency()
        event = self._append_event(
            "article_registered",
            article_id=article_id,
            doi=normalized,
            changed_fields=["article_id"],
            prior_values={"article_id": article_id},
        )
        del self.config.drafts[draft.draft_id]
        return {
            "article_id": record.article_id,
            "doi": record.doi,
            "doi_as_registered": record.doi_as_registered,
            "publication_type": record.publication_type,
            "title": record.title,
            "venue_code": record.venue_code,
            "venue_title": record.venue_title,
            "publisher": record.publisher,
            "issn_values": [dict(row) for row in record.issn_values],
            "index_status": record.index_status,
            "revision_number": record.revision_number,
            "reinstates_article_id": record.reinstates_article_id,
            "indexed_at": record.indexed_at,
            "dates": [
                {
                    "date_type": d.date_type,
                    "date_parts": list(d.date_parts),
                    "precision": d.precision,
                    "date_source": d.date_source,
                }
                for d in record.dates
            ],
            "authors": [
                {
                    "position": a.position,
                    "sequence": a.sequence,
                    "given": a.given,
                    "family": a.family,
                    "name_as_published": a.name_as_published,
                    "orcid": a.orcid,
                    "affiliation_names": list(a.affiliation_names),
                }
                for a in record.authors
            ],
            "index_currency_as_of": self.config.index_currency_as_of,
            "event_id": event.event_id,
        }

    @tool
    def correct_article_record(
        self,
        article_id: str,
        reason_code: str,
        note: Optional[str] = None,
        title: Optional[str] = None,
        subtitle: Optional[str] = None,
        venue_code: Optional[str] = None,
        publisher: Optional[str] = None,
        volume: Optional[str] = None,
        issue: Optional[str] = None,
        page_range: Optional[str] = None,
        abstract_text: Optional[str] = None,
        dates: Optional[List[RawRow]] = None,
        authors: Optional[List[RawRow]] = None,
    ) -> dict:
        """Repair a published fact append-only, keeping the replaced value in the audit.

        Args:
            article_id: Active record to correct, from search_articles, resolve_doi or
                get_article. Retired records are refused.
            reason_code: One of publisher_metadata_correction,
                publication_date_corrected, author_order_corrected,
                author_name_corrected, orcid_added, venue_corrected, title_corrected,
                abstract_corrected, typo.
            note: What was wrong and where the corrected value was seen.
            title: Replacement primary title.
            subtitle: Replacement subtitle.
            venue_code: Replacement venue from list_reference_data; refreshes
                venue_title, ISSNs and the default publisher.
            publisher: Replacement publisher of record.
            volume: Replacement volume.
            issue: Replacement issue.
            page_range: Replacement page range.
            abstract_text: Replacement abstract as plain text.
            dates: Replacement typed-date list, each with date_type, date_parts and
                date_source; replaces all stored dates and must leave at least one.
            authors: Replacement ordered author list, each with sequence, given,
                family, name_as_published, orcid and affiliation_names; position is
                derived from array order.

        Returns:
            article_id, doi, the new revision_number, changed_fields, the replaced
            prior_values, the corrected authors, index_currency_as_of and event_id.
            A DOI can never be changed here.
        """
        if not isinstance(article_id, str) or not article_id.strip():
            return self._error(
                "invalid_argument",
                "article_id must be a non-empty string.",
                "article_id",
            )
        record = self.config.articles.get(article_id.strip())
        if record is None:
            return self._error(
                "article_not_found",
                f"No index record with article_id {article_id}.",
                "article_id",
            )
        if record.index_status == "retired":
            return self._error(
                "record_retired",
                f"Record {record.article_id} is retired; register a replacement record "
                "instead of correcting it.",
                "article_id",
            )
        if reason_code not in CORRECTION_REASONS:
            return self._error(
                "invalid_reason_code",
                "reason_code must be one of "
                + ", ".join(CORRECTION_REASONS)
                + ".",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._error("invalid_argument", "note must be a string.", "note")
        for name, value in (
            ("title", title),
            ("subtitle", subtitle),
            ("venue_code", venue_code),
            ("publisher", publisher),
            ("volume", volume),
            ("issue", issue),
            ("page_range", page_range),
            ("abstract_text", abstract_text),
        ):
            if value is not None and not isinstance(value, str):
                return self._error(
                    "invalid_argument", f"{name} must be a string.", name
                )
        if venue_code is not None and venue_code not in self.config.venues:
            return self._error(
                "unknown_venue",
                f"venue_code {venue_code!r} is not reference data; accepted codes are "
                + ", ".join(sorted(self.config.venues))
                + ".",
                "venue_code",
            )

        candidate = record.model_copy(deep=True)
        changed: List[str] = []
        prior: Dict[str, PriorValue] = {}

        def prior_authors() -> List[Dict[str, Union[str, int, List[int], List[str], None]]]:
            return [
                {
                    "position": a.position,
                    "sequence": a.sequence,
                    "given": a.given,
                    "family": a.family,
                    "name_as_published": a.name_as_published,
                    "orcid": a.orcid or "",
                    "affiliation_names": list(a.affiliation_names),
                }
                for a in sorted(candidate.authors, key=lambda a: a.position)
            ]

        if title is not None:
            if not title.strip():
                return self._error(
                    "invalid_argument",
                    "title must be a non-empty string.",
                    "title",
                )
            prior["title"] = candidate.title
            candidate.title = title.strip()
            changed.append("title")
        if subtitle is not None:
            prior["subtitle"] = candidate.subtitle or ""
            candidate.subtitle = subtitle
            changed.append("subtitle")
        if venue_code is not None:
            prior["venue_code"] = candidate.venue_code or ""
            prior["venue_title"] = candidate.venue_title or ""
            venue = self._venue_for(venue_code)
            candidate.venue_code = venue_code
            candidate.venue_title = venue.venue_title if venue else None
            candidate.issn_values = self._issn_values(venue_code)
            if publisher is None and venue is not None:
                prior["publisher"] = candidate.publisher or ""
                candidate.publisher = venue.publisher
                if "publisher" not in changed:
                    changed.append("publisher")
            changed.extend(["venue_code", "venue_title", "issn_values"])
        if publisher is not None:
            if "publisher" not in prior:
                prior["publisher"] = candidate.publisher or ""
            candidate.publisher = publisher
            if "publisher" not in changed:
                changed.append("publisher")
        if volume is not None:
            prior["volume"] = candidate.volume or ""
            candidate.volume = volume
            changed.append("volume")
        if issue is not None:
            prior["issue"] = candidate.issue or ""
            candidate.issue = issue
            changed.append("issue")
        if page_range is not None:
            prior["page_range"] = candidate.page_range or ""
            candidate.page_range = page_range
            changed.append("page_range")
        if abstract_text is not None:
            prior["abstract_text"] = candidate.abstract_text
            candidate.abstract_text = strip_markup(abstract_text)
            changed.append("abstract_text")
        if dates is not None:
            parsed_dates, refusal = self._parse_dates(dates)
            if refusal:
                return refusal
            if not parsed_dates:
                return self._error(
                    "invalid_dates",
                    "a record must keep at least one typed date.",
                    "dates",
                )
            prior["dates"] = [
                {
                    "date_type": d.date_type,
                    "date_parts": list(d.date_parts),
                    "precision": d.precision,
                    "date_source": d.date_source,
                }
                for d in candidate.dates
            ]
            candidate.dates = parsed_dates
            changed.append("dates")
        if authors is not None:
            parsed_authors, refusal = self._parse_authors(authors)
            if refusal:
                return refusal
            if not parsed_authors:
                return self._error(
                    "invalid_authors",
                    "a record must keep at least one author.",
                    "authors",
                )
            prior["authors"] = prior_authors()
            candidate.authors = parsed_authors
            changed.append("authors")

        if not changed:
            return self._error(
                "no_changes",
                "Supply at least one published fact to correct.",
                None,
            )

        candidate.revision_number = record.revision_number + 1
        candidate.last_updated_at = self._now()
        ArticleRecord.model_validate(candidate.model_dump())
        self.config.articles[record.article_id] = candidate
        self._advance_currency()
        event = self._append_event(
            "article_corrected",
            article_id=candidate.article_id,
            doi=candidate.doi,
            reason_code=reason_code,
            note=note,
            changed_fields=changed,
            prior_values=prior,
        )
        return {
            "article_id": candidate.article_id,
            "doi": candidate.doi,
            "revision_number": candidate.revision_number,
            "changed_fields": changed,
            "prior_values": prior,
            "reason_code": reason_code,
            "note": note,
            "last_updated_at": candidate.last_updated_at,
            "authors": [
                {
                    "position": a.position,
                    "sequence": a.sequence,
                    "given": a.given,
                    "family": a.family,
                    "name_as_published": a.name_as_published,
                    "orcid": a.orcid,
                    "affiliation_names": list(a.affiliation_names),
                }
                for a in candidate.authors
            ],
            "dates": [
                {
                    "date_type": d.date_type,
                    "date_parts": list(d.date_parts),
                    "precision": d.precision,
                    "date_source": d.date_source,
                }
                for d in candidate.dates
            ],
            "index_currency_as_of": self.config.index_currency_as_of,
            "event_id": event.event_id,
        }

    @tool
    def record_version_relation(
        self,
        from_doi: str,
        to_doi: str,
        relation_type: str,
        asserted_by: str,
        evidence_note: str,
    ) -> dict:
        """Link two active indexed DOIs as preprint, version or equivalent.

        Args:
            from_doi: DOI asserting the relation, as held; normalized before lookup.
                For a preprint pointing at its published version this is the
                preprint DOI.
            to_doi: DOI the relation points at, as held; normalized before lookup.
            relation_type: One of is-preprint-of, has-preprint, is-version-of,
                is-same-as.
            asserted_by: publisher or aggregator, as declared on the deposit.
            evidence_note: Where the assertion was seen, recorded verbatim.

        Returns:
            The relation_id, both normalized DOIs, relation_type, asserted_by,
            evidence_note, status, recorded_at and the audit event_id. The relation
            is immutable; an unknown or retired endpoint, a self-link, a duplicate
            and a second preprint-to-published link are refused.
        """
        if relation_type not in RELATION_TYPES:
            return self._error(
                "invalid_argument",
                "relation_type must be one of "
                + ", ".join(RELATION_TYPES)
                + ".",
                "relation_type",
            )
        if asserted_by not in ASSERTED_BY:
            return self._error(
                "invalid_argument",
                "asserted_by must be publisher or aggregator.",
                "asserted_by",
            )
        if not isinstance(evidence_note, str) or not evidence_note.strip():
            return self._error(
                "invalid_argument",
                "evidence_note must be a non-empty string naming where the "
                "assertion was seen.",
                "evidence_note",
            )
        endpoints: List[str] = []
        for name, value in (("from_doi", from_doi), ("to_doi", to_doi)):
            normalized, refusal = self._normalize_doi_or_error(value)
            if refusal:
                return self._error(
                    refusal["error"]["code"], refusal["error"]["message"], name
                )
            active = self._find_active_by_doi(normalized)
            if active is None:
                retired = [
                    row
                    for row in self._find_any_by_doi(normalized)
                    if row.index_status == "retired"
                ]
                if retired:
                    return self._error(
                        "record_retired",
                        f"DOI {normalized} is retired"
                        + (
                            f" and superseded by {retired[-1].superseded_by_doi}"
                            if retired[-1].superseded_by_doi
                            else ""
                        )
                        + "; a relation needs two active records.",
                        name,
                    )
                return self._error(
                    "doi_not_found",
                    f"No index record for DOI {normalized}; register both endpoints "
                    "before relating them.",
                    name,
                )
            endpoints.append(normalized)
        left, right = endpoints[0], endpoints[1]
        if left == right:
            return self._error(
                "self_relation",
                f"DOI {left} cannot be related to itself.",
                "to_doi",
            )
        for rel in self.config.relations.values():
            if (
                rel.from_doi == left
                and rel.to_doi == right
                and rel.relation_type == relation_type
            ):
                return self._error(
                    "duplicate_relation",
                    f"Relation {rel.relation_id} already records {left} "
                    f"{relation_type} {right}; relations are immutable.",
                    "relation_type",
                )
        if relation_type == "is-preprint-of":
            for rel in self.config.relations.values():
                if (
                    rel.relation_type == "is-preprint-of"
                    and rel.from_doi == left
                    and rel.to_doi != right
                ):
                    return self._error(
                        "relation_conflict",
                        f"DOI {left} is already recorded as a preprint of "
                        f"{rel.to_doi}.",
                        "relation_type",
                    )
        if relation_type == "has-preprint":
            for rel in self.config.relations.values():
                if (
                    rel.relation_type == "has-preprint"
                    and rel.to_doi == right
                    and rel.from_doi != left
                ):
                    return self._error(
                        "relation_conflict",
                        f"DOI {right} is already recorded as a preprint of "
                        f"{rel.from_doi}.",
                        "relation_type",
                    )
        relation_id = self._allocate_relation_id()
        relation = VersionRelation(
            relation_id=relation_id,
            from_doi=left,
            to_doi=right,
            relation_type=relation_type,
            asserted_by=asserted_by,
            evidence_note=evidence_note,
            recorded_at=self._now(),
            status="active",
        )
        self.config.relations[relation_id] = relation
        event = self._append_event(
            "relation_recorded",
            article_id=self._find_active_by_doi(left).article_id,
            doi=left,
            note=evidence_note,
            changed_fields=["relation_id", "relation_type"],
            prior_values={
                "relation_id": relation_id,
                "relation_type": relation_type,
            },
        )
        return {
            "relation_id": relation.relation_id,
            "from_doi": relation.from_doi,
            "to_doi": relation.to_doi,
            "relation_type": relation.relation_type,
            "asserted_by": relation.asserted_by,
            "evidence_note": relation.evidence_note,
            "status": relation.status,
            "recorded_at": relation.recorded_at,
            "event_id": event.event_id,
        }

    @tool
    def retire_article_record(
        self,
        article_id: str,
        reason_code: str,
        superseded_by_doi: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Withdraw a record terminally while keeping it and its audit readable.

        Args:
            article_id: Record to retire, from search_articles, resolve_doi or
                get_article.
            reason_code: One of recorded_in_error, wrong_doi, duplicate,
                not_the_published_version.
            superseded_by_doi: DOI of the record that survives, when the retirement
                replaces one DOI with another; omitted for a plain withdrawal.
            note: Why the record was retired, kept in the audit.

        Returns:
            article_id, doi, index_status retired, superseded_by_doi, the reason, the
            relation ids deactivated, index_currency_as_of and event_id. Retirement
            is terminal and deactivates every relation touching the record.
        """
        if not isinstance(article_id, str) or not article_id.strip():
            return self._error(
                "invalid_argument",
                "article_id must be a non-empty string.",
                "article_id",
            )
        record = self.config.articles.get(article_id.strip())
        if record is None:
            return self._error(
                "article_not_found",
                f"No index record with article_id {article_id}.",
                "article_id",
            )
        if record.index_status == "retired":
            return self._error(
                "record_retired",
                f"Record {record.article_id} is already retired.",
                "article_id",
            )
        if reason_code not in RETIREMENT_REASONS:
            return self._error(
                "invalid_reason_code",
                "reason_code must be one of "
                + ", ".join(RETIREMENT_REASONS)
                + ".",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._error("invalid_argument", "note must be a string.", "note")
        survivor: Optional[str] = None
        if superseded_by_doi is not None:
            survivor, refusal = self._normalize_doi_or_error(superseded_by_doi)
            if refusal:
                return self._error(
                    refusal["error"]["code"],
                    refusal["error"]["message"],
                    "superseded_by_doi",
                )
            if survivor == record.doi:
                return self._error(
                    "invalid_supersession",
                    "superseded_by_doi must name a different DOI than the record being "
                    "retired.",
                    "superseded_by_doi",
                )
            if not self._find_any_by_doi(survivor):
                return self._error(
                    "doi_not_found",
                    f"No index record for DOI {survivor}; register the surviving "
                    "record before naming it.",
                    "superseded_by_doi",
                )
        deactivated: List[str] = []
        for rel in self.config.relations.values():
            if rel.status != "active":
                continue
            if record.doi in (rel.from_doi, rel.to_doi):
                rel.status = "inactive"
                rel.inactivation_reason = "endpoint_retired"
                deactivated.append(rel.relation_id)
        record.index_status = "retired"
        record.superseded_by_doi = survivor
        record.last_updated_at = self._now()
        self._advance_currency()
        event = self._append_event(
            "article_retired",
            article_id=record.article_id,
            doi=record.doi,
            reason_code=reason_code,
            note=note,
            changed_fields=["index_status", "superseded_by_doi", "relations"],
            prior_values={
                "index_status": "active",
                "superseded_by_doi": "",
            },
        )
        return {
            "article_id": record.article_id,
            "doi": record.doi,
            "index_status": record.index_status,
            "superseded_by_doi": record.superseded_by_doi,
            "reason_code": reason_code,
            "note": note,
            "last_updated_at": record.last_updated_at,
            "relations_deactivated": deactivated,
            "index_currency_as_of": self.config.index_currency_as_of,
            "event_id": event.event_id,
        }

    # ------------------------------------------------------------------ #
    # Handoff read: index checks
    # ------------------------------------------------------------------ #

    def _check_view(self, check: IndexCheck) -> dict:
        return {
            "index_check_ref": check.index_check_ref,
            "doi_supplied": check.doi_supplied,
            "doi": check.doi,
            "article_id": check.article_id,
            "version_cited": check.version_cited,
            "related_published_doi": check.related_published_doi,
            "version_note": check.version_note,
            "held_facts": {
                "title_as_held": check.held_facts.title_as_held,
                "year_as_held": check.held_facts.year_as_held,
                "authors_as_held": None
                if check.held_facts.authors_as_held is None
                else list(check.held_facts.authors_as_held),
                "publisher_as_held": check.held_facts.publisher_as_held,
                "venue_as_held": check.held_facts.venue_as_held,
                "edition_id": check.held_facts.edition_id,
                "isbn_as_held": check.held_facts.isbn_as_held,
            },
            "comparisons": [
                {
                    "field": row.field,
                    "status": row.status,
                    "held_value": row.held_value,
                    "published_value": row.published_value,
                    "matched_date_type": row.matched_date_type,
                    "version_difference": row.version_difference,
                    "note": row.note,
                }
                for row in check.comparisons
            ],
            "overall_standing": check.overall_standing,
            "disagreement_count": check.disagreement_count,
            "index_currency_as_of": check.index_currency_as_of,
            "checked_at": chicago_of(check.checked_at),
            "checked_by": check.checked_by,
            "status": check.status,
            "void_reason_code": check.void_reason_code,
            "void_note": check.void_note,
            "voided_at": check.voided_at,
            "replaced_by_index_check_ref": check.replaced_by_index_check_ref,
        }

    def _person_matches(self, held: str, published: str) -> Tuple[bool, bool]:
        left = fold_person(held)
        right = fold_person(published)
        if not left or not right:
            return False, False
        if left == right:
            return True, False
        left_tokens = left.split()
        right_tokens = right.split()
        if left_tokens[-1] != right_tokens[-1]:
            return False, False
        if left_tokens[0][0] != right_tokens[0][0]:
            return False, False
        return True, True

    def _version_cited(
        self, article: ArticleRecord
    ) -> Tuple[str, Optional[str], Optional[str]]:
        if article.publication_type != "posted-content":
            return "published version of record", None, None
        for rel in self._active_relations_for(article.doi):
            if rel.relation_type == "is-preprint-of" and rel.from_doi == article.doi:
                return "preprint", rel.to_doi, None
        for rel in self._active_relations_for(article.doi):
            if rel.relation_type == "has-preprint" and rel.to_doi == article.doi:
                return "preprint", rel.from_doi, None
        return (
            "other version",
            None,
            "No preprint-to-published relation is recorded for this DOI, so the "
            "published version cannot be named from this index.",
        )

    @tool
    def compare_with_edition_record(
        self,
        doi: str,
        title_as_held: Optional[str] = None,
        year_as_held: Optional[int] = None,
        authors_as_held: Optional[List[str]] = None,
        publisher_as_held: Optional[str] = None,
        venue_as_held: Optional[str] = None,
        edition_id: Optional[str] = None,
        isbn_as_held: Optional[str] = None,
    ) -> dict:
        """Record an immutable index check comparing the published record with held edition facts.

        Args:
            doi: DOI as the librarian holds it, with or without resolver prefix and in
                any casing; normalized before lookup. An ISBN, ISSN or registration
                identifier is refused naming its owning desk.
            title_as_held: Title exactly as the citation gives it; compared case- and
                punctuation-folded against the published primary title.
            year_as_held: Four-digit publication year as the citation gives it; matched
                against the published-online, published-print and issued dates.
            authors_as_held: Author names in the order the citation prints them, as
                strings such as Marisol Okonkwo; drives author_order and author_count.
            publisher_as_held: Publisher as the held edition states it.
            venue_as_held: Venue or series title as the held edition states it.
            edition_id: Opaque edition identifier supplied by TitleIndex; echoed and
                never validated here.
            isbn_as_held: Opaque ISBN as held; echoed and explicitly not verified here.

        Returns:
            The recorded check: index_check_ref, version_cited with
            related_published_doi, one comparison row per field with status,
            matched_date_type and version_difference, overall_standing,
            disagreement_count, index_currency_as_of and checked_at. Nothing is
            resolved and no winner is chosen.
        """
        normalized, refusal = self._normalize_doi_or_error(doi)
        if refusal:
            return refusal
        for name, value in (
            ("title_as_held", title_as_held),
            ("publisher_as_held", publisher_as_held),
            ("venue_as_held", venue_as_held),
            ("edition_id", edition_id),
            ("isbn_as_held", isbn_as_held),
        ):
            if value is not None and not isinstance(value, str):
                return self._error(
                    "invalid_argument", f"{name} must be a string.", name
                )
        if year_as_held is not None and (
            isinstance(year_as_held, bool) or not isinstance(year_as_held, int)
        ):
            return self._error(
                "invalid_argument",
                "year_as_held must be an integer four-digit year.",
                "year_as_held",
            )
        if year_as_held is not None and not (1000 <= year_as_held <= 9999):
            return self._error(
                "invalid_argument",
                "year_as_held must be a four-digit year.",
                "year_as_held",
            )
        if authors_as_held is not None:
            if not isinstance(authors_as_held, list) or not all(
                isinstance(name, str) for name in authors_as_held
            ):
                return self._error(
                    "invalid_argument",
                    "authors_as_held must be an array of strings.",
                    "authors_as_held",
                )
        supplied = any(
            value is not None
            for value in (
                title_as_held,
                year_as_held,
                authors_as_held,
                publisher_as_held,
                venue_as_held,
            )
        )
        if not supplied:
            return self._error(
                "no_held_facts",
                "Supply at least one held edition fact to compare; this desk does "
                "not echo a record back as a check.",
                "title_as_held",
            )
        article = self._find_active_by_doi(normalized)
        if article is None:
            retired = [
                row
                for row in self._find_any_by_doi(normalized)
                if row.index_status == "retired"
            ]
            if retired:
                survivor = retired[-1].superseded_by_doi
                return self._error(
                    "record_retired",
                    f"DOI {normalized} is retired"
                    + (f" and superseded by {survivor}" if survivor else "")
                    + "; run the check against the surviving record.",
                    "doi",
                )
            return self._error(
                "doi_not_found",
                f"Resource not found: no index record for DOI {normalized}.",
                "doi",
            )

        dates_published = [
            {
                "date_type": date.date_type,
                "date_parts": list(date.date_parts),
            }
            for date in article.dates
        ]
        published_names = [
            author.name_as_published or f"{author.given} {author.family}"
            for author in sorted(article.authors, key=lambda a: a.position)
        ]
        rows: List[ComparisonRow] = []

        # title
        if title_as_held is None:
            rows.append(
                ComparisonRow(
                    field="title",
                    status="NOT_SUPPLIED",
                    held_value=None,
                    published_value=article.title,
                )
            )
        else:
            note = None
            status = "AGREE"
            if fold_text(title_as_held) != fold_text(article.title):
                status = "DISAGREE"
                note = "Held title differs from the published primary title."
            elif title_as_held.strip() != article.title:
                note = "Held title matches the published primary title after case "
                "and punctuation folding."
            rows.append(
                ComparisonRow(
                    field="title",
                    status=status,
                    held_value=title_as_held,
                    published_value=article.title,
                    note=note,
                )
            )

        # venue
        if venue_as_held is None:
            rows.append(
                ComparisonRow(
                    field="venue",
                    status="NOT_SUPPLIED",
                    held_value=None,
                    published_value=article.venue_title,
                )
            )
        elif article.venue_title is None:
            rows.append(
                ComparisonRow(
                    field="venue",
                    status="NOT_COMPARABLE",
                    held_value=venue_as_held,
                    published_value=None,
                    note="This record is posted content with no container, so no "
                    "published venue exists to compare.",
                )
            )
        else:
            status = (
                "AGREE"
                if fold_text(venue_as_held) == fold_text(article.venue_title)
                else "DISAGREE"
            )
            rows.append(
                ComparisonRow(
                    field="venue",
                    status=status,
                    held_value=venue_as_held,
                    published_value=article.venue_title,
                    note=None
                    if status == "AGREE"
                    else "Held venue differs from the published container title.",
                )
            )

        # publisher
        if publisher_as_held is None:
            rows.append(
                ComparisonRow(
                    field="publisher",
                    status="NOT_SUPPLIED",
                    held_value=None,
                    published_value=article.publisher,
                )
            )
        elif article.publisher is None:
            rows.append(
                ComparisonRow(
                    field="publisher",
                    status="NOT_COMPARABLE",
                    held_value=publisher_as_held,
                    published_value=None,
                    note="This record is posted content with no publisher of record.",
                )
            )
        else:
            status = (
                "AGREE"
                if fold_text(publisher_as_held) == fold_text(article.publisher)
                else "DISAGREE"
            )
            rows.append(
                ComparisonRow(
                    field="publisher",
                    status=status,
                    held_value=publisher_as_held,
                    published_value=article.publisher,
                    note=None
                    if status == "AGREE"
                    else "Held publisher differs from the publisher of record.",
                )
            )

        # publication_year
        if year_as_held is None:
            rows.append(
                ComparisonRow(
                    field="publication_year",
                    status="NOT_SUPPLIED",
                    held_value=None,
                    published_value=dates_published,
                    matched_date_type=None,
                )
            )
        else:
            matching = [
                date
                for date in article.dates
                if date.date_parts and date.date_parts[0] == year_as_held
            ]
            differing = [
                date
                for date in article.dates
                if date.date_parts and date.date_parts[0] != year_as_held
            ]
            if matching and differing:
                matched = matching[0]
                status = "DISAGREE"
                other = differing[0]
                note = (
                    f"Held year matches the {matched.date_type} date "
                    + self._format_parts(matched.date_parts)
                    + f"; the {other.date_type} date is "
                    + self._format_parts(other.date_parts)
                    + ". Version difference, not an error."
                )
                rows.append(
                    ComparisonRow(
                        field="publication_year",
                        status=status,
                        held_value=year_as_held,
                        published_value=dates_published,
                        matched_date_type=matched.date_type,
                        version_difference=True,
                        note=note,
                    )
                )
            elif matching:
                matched = matching[0]
                rows.append(
                    ComparisonRow(
                        field="publication_year",
                        status="AGREE",
                        held_value=year_as_held,
                        published_value=dates_published,
                        matched_date_type=matched.date_type,
                        version_difference=False,
                        note=None,
                    )
                )
            else:
                rows.append(
                    ComparisonRow(
                        field="publication_year",
                        status="DISAGREE",
                        held_value=year_as_held,
                        published_value=dates_published,
                        matched_date_type="none",
                        version_difference=False,
                        note="No typed date of the published record carries the held "
                        "year.",
                    )
                )

        # author_order
        if authors_as_held is None:
            rows.append(
                ComparisonRow(
                    field="author_order",
                    status="NOT_SUPPLIED",
                    held_value=None,
                    published_value=published_names,
                )
            )
        else:
            mismatches: List[int] = []
            initials = False
            for index, held in enumerate(authors_as_held):
                if index >= len(published_names):
                    mismatches.append(index)
                    continue
                ok, used_initials = self._person_matches(
                    held, published_names[index]
                )
                if not ok:
                    mismatches.append(index)
                elif used_initials:
                    initials = True
            if len(authors_as_held) > len(published_names):
                mismatches.extend(range(len(published_names), len(authors_as_held)))
            if mismatches:
                note = "Held author order differs from the published order"
                if 0 in mismatches:
                    note += "; the first author differs"
                rows.append(
                    ComparisonRow(
                        field="author_order",
                        status="DISAGREE",
                        held_value=list(authors_as_held),
                        published_value=published_names,
                        note=note + ".",
                    )
                )
            else:
                note = None
                if initials:
                    note = (
                        "Initials in the held citation expand to the published given "
                        "names in the same order."
                    )
                rows.append(
                    ComparisonRow(
                        field="author_order",
                        status="AGREE",
                        held_value=list(authors_as_held),
                        published_value=published_names,
                        note=note,
                    )
                )

        # author_count
        if authors_as_held is None:
            rows.append(
                ComparisonRow(
                    field="author_count",
                    status="NOT_SUPPLIED",
                    held_value=None,
                    published_value=len(published_names),
                )
            )
        else:
            rows.append(
                ComparisonRow(
                    field="author_count",
                    status="AGREE"
                    if len(authors_as_held) == len(published_names)
                    else "DISAGREE",
                    held_value=len(authors_as_held),
                    published_value=len(published_names),
                )
            )

        disagreements = sum(1 for row in rows if row.status == "DISAGREE")
        comparable = [row for row in rows if row.status != "NOT_SUPPLIED"]
        if disagreements:
            standing = "DISAGREE"
        elif not comparable:
            standing = "NOT_COMPARABLE"
        elif all(row.status == "NOT_COMPARABLE" for row in comparable):
            standing = "NOT_COMPARABLE"
        elif any(row.status == "NOT_COMPARABLE" for row in comparable):
            standing = "PARTIAL"
        else:
            standing = "AGREE"

        version_cited, related, version_note = self._version_cited(article)
        checked_at = parse_instant(self._now()).astimezone(timezone.utc).isoformat()
        while True:
            self.config.check_seq += 1
            ref = f"CHK-{self.config.check_seq:06d}"
            if ref not in self.config.checks:
                break
        check = IndexCheck(
            index_check_ref=ref,
            doi_supplied=doi.strip(),
            doi=normalized,
            article_id=article.article_id,
            version_cited=version_cited,
            related_published_doi=related,
            version_note=version_note,
            held_facts=HeldFacts(
                title_as_held=title_as_held,
                year_as_held=year_as_held,
                authors_as_held=None
                if authors_as_held is None
                else list(authors_as_held),
                publisher_as_held=publisher_as_held,
                venue_as_held=venue_as_held,
                edition_id=edition_id,
                isbn_as_held=isbn_as_held,
            ),
            comparisons=rows,
            overall_standing=standing,
            disagreement_count=disagreements,
            index_currency_as_of=self.config.index_currency_as_of,
            checked_at=checked_at,
            checked_by="scholarly index editor",
            status="issued",
        )
        IndexCheck.model_validate(check.model_dump())
        self.config.checks[ref] = check
        event = self._append_event(
            "check_issued",
            article_id=article.article_id,
            doi=normalized,
            index_check_ref=ref,
            note=None,
            changed_fields=["index_check_ref"],
            prior_values={"index_check_ref": ref},
        )
        out = self._check_view(check)
        out["event_id"] = event.event_id
        return out

    def _format_parts(self, parts: List[int]) -> str:
        if len(parts) == 1:
            return f"{parts[0]:04d}"
        if len(parts) == 2:
            return f"{parts[0]:04d}-{parts[1]:02d}"
        return f"{parts[0]:04d}-{parts[1]:02d}-{parts[2]:02d}"

    @tool
    def get_index_check(self, index_check_ref: str) -> dict:
        """Read one recorded index check in full, issued or voided.

        Args:
            index_check_ref: Check reference such as CHK-000001, from
                compare_with_edition_record or list_index_checks.

        Returns:
            The check with its held facts echoed, every comparison row,
            overall_standing, version_cited with related_published_doi,
            index_currency_as_of, checked_at in UTC and America/Chicago local, and
            any void reason, voided_at and replacement reference.
        """
        if not isinstance(index_check_ref, str) or not index_check_ref.strip():
            return self._error(
                "invalid_argument",
                "index_check_ref must be a non-empty string.",
                "index_check_ref",
            )
        check = self.config.checks.get(index_check_ref.strip())
        if check is None:
            return self._error(
                "check_not_found",
                f"No index check with reference {index_check_ref}.",
                "index_check_ref",
            )
        return self._check_view(check)

    @tool
    def list_index_checks(
        self,
        doi: Optional[str] = None,
        status: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        rows: int = 20,
        offset: int = 0,
    ) -> dict:
        """List recorded index checks newest first, filtered by DOI, status and date window.

        Args:
            doi: Restrict to checks run against this DOI, matched after
                normalization.
            status: issued or voided; omit for both.
            from_date: Earliest checked_at date to include, as YYYY-MM-DD in
                America/Chicago local time.
            to_date: Latest checked_at date to include, inclusive, as YYYY-MM-DD in
                America/Chicago local time.
            rows: Page size, 1 to 100. Defaults to 20.
            offset: Zero-based offset into the ordered result set. Defaults to 0.

        Returns:
            total, rows, offset and checks[] newest first with index_check_ref, doi,
            article_id, version_cited, overall_standing, disagreement_count,
            index_currency_as_of, checked_at and status. Reads only.
        """
        if status is not None and status not in ("issued", "voided"):
            return self._error(
                "invalid_argument", "status must be issued or voided.", "status"
            )
        normalized: Optional[str] = None
        if doi is not None:
            if not isinstance(doi, str):
                return self._error(
                    "invalid_argument",
                    "doi must be a string when supplied.",
                    "doi",
                )
            normalized = normalize_doi(doi)
        bounds: List[str] = []
        for name, value in (("from_date", from_date), ("to_date", to_date)):
            if value is None:
                bounds.append("")
                continue
            if not isinstance(value, str):
                return self._error(
                    "invalid_argument",
                    f"{name} must be YYYY-MM-DD.",
                    name,
                )
            try:
                bounds.append(parse_iso_date(value))
            except ValueError:
                return self._error(
                    "invalid_argument",
                    f"{name} must be a real calendar date written YYYY-MM-DD.",
                    name,
                )
        if isinstance(rows, bool) or not isinstance(rows, int) or rows < 1:
            return self._error(
                "invalid_argument", "rows must be an integer from 1 to 100.", "rows"
            )
        if rows > 100:
            rows = 100
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._error(
                "invalid_argument", "offset must be zero or greater.", "offset"
            )
        selected = []
        for check in self.config.checks.values():
            if normalized is not None and check.doi != normalized:
                continue
            if status is not None and check.status != status:
                continue
            local_date = chicago_date(check.checked_at)
            if bounds[0] and local_date < bounds[0]:
                continue
            if bounds[1] and local_date > bounds[1]:
                continue
            selected.append(check)
        selected.sort(
            key=lambda c: (c.checked_at, c.index_check_ref), reverse=True
        )
        page = selected[offset: offset + rows]
        return {
            "total": len(selected),
            "rows": rows,
            "offset": offset,
            "checks": [
                {
                    "index_check_ref": check.index_check_ref,
                    "doi": check.doi,
                    "article_id": check.article_id,
                    "version_cited": check.version_cited,
                    "overall_standing": check.overall_standing,
                    "disagreement_count": check.disagreement_count,
                    "index_currency_as_of": check.index_currency_as_of,
                    "checked_at": chicago_of(check.checked_at),
                    "status": check.status,
                    "replaced_by_index_check_ref": check.replaced_by_index_check_ref,
                }
                for check in page
            ],
        }

    @tool
    def void_index_check(
        self,
        index_check_ref: str,
        reason_code: str,
        note: Optional[str] = None,
        replaced_by_index_check_ref: Optional[str] = None,
    ) -> dict:
        """Retire a check built on wrong held facts while its as-of facts stay readable.

        Args:
            index_check_ref: Check to void, from compare_with_edition_record or
                list_index_checks.
            reason_code: One of wrong_held_facts, wrong_edition_reference,
                wrong_doi_supplied, superseded_by_newer_check.
            note: What was wrong with the held facts or reference.
            replaced_by_index_check_ref: The later issued check for the same DOI that
                supersedes this one, when it has already been run.

        Returns:
            index_check_ref, status voided, void_reason_code, void_note, voided_at,
            replaced_by_index_check_ref, the unchanged overall_standing and
            index_currency_as_of, checked_at and the audit event_id.
        """
        if not isinstance(index_check_ref, str) or not index_check_ref.strip():
            return self._error(
                "invalid_argument",
                "index_check_ref must be a non-empty string.",
                "index_check_ref",
            )
        check = self.config.checks.get(index_check_ref.strip())
        if check is None:
            return self._error(
                "check_not_found",
                f"No index check with reference {index_check_ref}.",
                "index_check_ref",
            )
        if check.status == "voided":
            return self._error(
                "check_already_voided",
                f"Index check {check.index_check_ref} is already voided by "
                f"{check.void_reason_code}.",
                "index_check_ref",
            )
        if reason_code not in CHECK_VOID_REASONS:
            return self._error(
                "invalid_reason_code",
                "reason_code must be one of "
                + ", ".join(CHECK_VOID_REASONS)
                + ".",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._error("invalid_argument", "note must be a string.", "note")
        replacement: Optional[str] = None
        if replaced_by_index_check_ref is not None:
            if not isinstance(replaced_by_index_check_ref, str) or not (
                replaced_by_index_check_ref.strip()
            ):
                return self._error(
                    "invalid_argument",
                    "replaced_by_index_check_ref must be a non-empty string.",
                    "replaced_by_index_check_ref",
                )
            replacement = replaced_by_index_check_ref.strip()
            other = self.config.checks.get(replacement)
            if other is None:
                return self._error(
                    "check_not_found",
                    f"No index check with reference {replacement}.",
                    "replaced_by_index_check_ref",
                )
            if replacement == check.index_check_ref:
                return self._error(
                    "invalid_replacement",
                    "A check cannot replace itself.",
                    "replaced_by_index_check_ref",
                )
            if other.doi != check.doi:
                return self._error(
                    "invalid_replacement",
                    f"Index check {replacement} was run against DOI {other.doi}, not "
                    f"{check.doi}.",
                    "replaced_by_index_check_ref",
                )
        check.status = "voided"
        check.void_reason_code = reason_code
        check.void_note = note
        check.voided_at = self._now()
        check.replaced_by_index_check_ref = replacement
        event = self._append_event(
            "check_voided",
            article_id=check.article_id,
            doi=check.doi,
            index_check_ref=check.index_check_ref,
            reason_code=reason_code,
            note=note,
            changed_fields=["status", "void_reason_code"],
            prior_values={"status": "issued"},
        )
        return {
            "index_check_ref": check.index_check_ref,
            "status": check.status,
            "void_reason_code": check.void_reason_code,
            "void_note": check.void_note,
            "voided_at": chicago_of(check.voided_at),
            "replaced_by_index_check_ref": check.replaced_by_index_check_ref,
            "overall_standing": check.overall_standing,
            "index_currency_as_of": check.index_currency_as_of,
            "checked_at": chicago_of(check.checked_at),
            "event_id": event.event_id,
        }

    @tool
    def list_index_events(
        self,
        event_type: Optional[str] = None,
        article_id: Optional[str] = None,
        doi: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        rows: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the desk's append-only audit, newest first, with prior values.

        Args:
            event_type: One of article_registered, article_corrected,
                relation_recorded, article_retired, check_issued, check_voided,
                draft_discarded.
            article_id: Restrict to events for one record.
            doi: Restrict to events for one DOI, matched after normalization.
            from_date: Earliest event date to include, YYYY-MM-DD in America/Chicago
                local time.
            to_date: Latest event date to include, inclusive, YYYY-MM-DD in
                America/Chicago local time.
            rows: Page size, 1 to 100. Defaults to 20.
            offset: Zero-based offset into the ordered result set. Defaults to 0.

        Returns:
            total, rows, offset and events[] newest first with event_id, event_type,
            article_id, doi, index_check_ref, at in UTC and local, reason_code, note,
            changed_fields and prior_values. Reads only.
        """
        if event_type is not None and event_type not in EVENT_TYPES:
            return self._error(
                "invalid_argument",
                "event_type must be one of " + ", ".join(EVENT_TYPES) + ".",
                "event_type",
            )
        for name, value in (("article_id", article_id), ("doi", doi)):
            if value is not None and not isinstance(value, str):
                return self._error(
                    "invalid_argument", f"{name} must be a string.", name
                )
        normalized: Optional[str] = None
        if doi is not None:
            normalized = normalize_doi(doi)
        bounds: List[str] = []
        for name, value in (("from_date", from_date), ("to_date", to_date)):
            if value is None:
                bounds.append("")
                continue
            if not isinstance(value, str):
                return self._error(
                    "invalid_argument", f"{name} must be YYYY-MM-DD.", name
                )
            try:
                bounds.append(parse_iso_date(value))
            except ValueError:
                return self._error(
                    "invalid_argument",
                    f"{name} must be a real calendar date written YYYY-MM-DD.",
                    name,
                )
        if isinstance(rows, bool) or not isinstance(rows, int) or rows < 1:
            return self._error(
                "invalid_argument", "rows must be an integer from 1 to 100.", "rows"
            )
        if rows > 100:
            rows = 100
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._error(
                "invalid_argument", "offset must be zero or greater.", "offset"
            )
        selected = []
        for event in self.config.events.values():
            if event_type is not None and event.event_type != event_type:
                continue
            if article_id is not None and event.article_id != article_id:
                continue
            if normalized is not None and event.doi != normalized:
                continue
            local_date = chicago_date(event.at)
            if bounds[0] and local_date < bounds[0]:
                continue
            if bounds[1] and local_date > bounds[1]:
                continue
            selected.append(event)
        selected.sort(key=lambda e: e.event_id, reverse=True)
        page = selected[offset: offset + rows]
        return {
            "total": len(selected),
            "rows": rows,
            "offset": offset,
            "events": [
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "article_id": event.article_id,
                    "doi": event.doi,
                    "index_check_ref": event.index_check_ref,
                    "at": chicago_of(event.at),
                    "reason_code": event.reason_code,
                    "note": event.note,
                    "changed_fields": list(event.changed_fields),
                    "prior_values": dict(event.prior_values),
                }
                for event in page
            ],
        }


TOOL_CLASS = ScholarIndex

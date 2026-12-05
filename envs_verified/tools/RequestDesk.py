"""RequestDesk: Marston Library's evidence-request case desk (Calder University).

The reference librarian records a reader's filed claim and held citation, records each
fact verified against its single owning desk, and issues numbered, immutable sourced
bibliography versions, revising by a new version when a correction or withdrawal lands.
"""

from __future__ import annotations

import re
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CURRENT_TIME = "2026-07-20T15:00:00+00:00"
LOCAL_TIME = "2026-07-20T10:00:00-05:00"
TIME_ZONE = "America/Chicago"
DESK_HOURS = "09:00-17:00 Monday-Friday"
SAME_DAY_CUTOFF = "16:00"
CATALOGUE_CURRENCY = "2026-07-17"
CURRENCY = "USD"
LIBRARIAN = "librarian.marston"

REQUESTED_OUTPUT_TYPES = ["identifiers", "corrected_citation", "supporting_section"]
ENTRY_KINDS = ["work_edition", "published_article", "registered_study", "supporting_passage"]
FINDING_DESKS = ["title_index", "scholar_index", "study_registry", "full_text_shelf", "errata_desk"]
DISAGREEMENT_FIELD_CODES = ["publication_year", "author_order", "title", "publisher", "venue"]
STANDING_CODES = [
    "no_notice",
    "correction_issued",
    "expression_of_concern",
    "retracted",
    "removed",
    "superseded",
    "reinstated",
]
UNVERIFIABLE_REASON_CODES = [
    "no_matching_record",
    "author_ambiguity_unresolved",
    "identifier_untracked",
    "locator_withdrawn",
    "outside_catalogue_currency",
    "held_facts_incomplete",
]
ENTRY_OUTCOMES = [
    "verified_current",
    "already_current_with_notice",
    "corrected_citation",
    "superseded_identifier",
    "retracted",
    "uncitable_pending_relocation",
    "unverifiable",
]
VERSION_STATUSES = ["issued", "superseded", "void"]
REQUEST_OUTCOMES = ["current_as_held", "corrected", "partially_unverifiable"]
REQUEST_STATUSES = ["filed", "under_work", "issued"]
CASE_STATUSES = ["open", "ready", "issued", "needs_new_version"]
SCHEMES = ["doi", "isbn", "registration"]
LOCATOR_TYPES = ["pdf_page", "section_anchor", "latex_line_range"]
LOCATOR_STATUSES = ["resolving", "needs_revalidation", "void"]
DATE_TYPES = ["published-online", "published-print", "issued"]
PRECISIONS = ["year", "month", "day"]
DATE_BASES = ["first_posted_actual", "first_posted_anticipated"]
OVERALL_STATUSES = [
    "COMPLETED",
    "TERMINATED",
    "WITHDRAWN",
    "RECRUITING",
    "ACTIVE_NOT_RECRUITING",
    "ENROLLING_BY_INVITATION",
    "UNKNOWN",
]
RESULTS_STANDINGS = ["none", "current", "superseded", "withdrawn"]

REQUEST_REPAIR_REASONS = [
    "mis_keyed_reference",
    "wrong_reader_account",
    "claim_mis_stated",
    "output_type_mis_stated",
]
ENTRY_REPAIR_REASONS = [
    "held_fact_mistyped",
    "question_rescoped",
    "entry_kind_changed",
    "output_changed",
    "sequence_changed",
]
ENTRY_WITHDRAW_REASONS = ["duplicate_entry", "claim_not_pursued", "wrong_scope"]
FINDING_REASONS = ["finding_mis_recorded", "source_corrected"]
DISAGREEMENT_WITHDRAW_REASONS = ["findings_superseded", "readings_reconciled", "mis_recorded"]
VOID_REASONS = ["wrong_facts", "wrong_reader", "wrong_entry_set"]

REQUIRED_FINDINGS_BY_ENTRY_KIND = {
    "work_edition": ["catalog_finding"],
    "published_article": ["index_finding"],
    "registered_study": ["registry_finding"],
    "supporting_passage": ["locator_finding", "one of catalog_finding, index_finding or registry_finding"],
}

DESK_REFERENCE = {
    "current_time": CURRENT_TIME,
    "time_zone": TIME_ZONE,
    "local_time": LOCAL_TIME,
    "desk_hours_local": DESK_HOURS,
    "same_day_cutoff_local": SAME_DAY_CUTOFF,
    "catalogue_currency_as_of": CATALOGUE_CURRENCY,
    "currency": CURRENCY,
    "fees": {"evidence_request": 0, "bibliography_version": 0},
    "requested_output_types": REQUESTED_OUTPUT_TYPES,
    "entry_kinds": ENTRY_KINDS,
    "finding_desks": FINDING_DESKS,
    "identifier_schemes": {
        "doi": {
            "owning_desk": "scholar_index",
            "shape": "prefix 10. followed by registrant and suffix, e.g. 10.1177/0146621609336126",
        },
        "isbn": {
            "owning_desk": "title_index",
            "shape": "ISBN-10 or ISBN-13 with valid check digit, e.g. 978-0-226-75234-1",
        },
        "registration": {
            "owning_desk": "study_registry",
            "shape": "NCT followed by 8 digits, e.g. NCT01234567",
        },
    },
    "required_findings_by_entry_kind": REQUIRED_FINDINGS_BY_ENTRY_KIND,
    "disagreement_field_codes": DISAGREEMENT_FIELD_CODES,
    "correction_standing_codes": STANDING_CODES,
    "unverifiable_reason_codes": UNVERIFIABLE_REASON_CODES,
    "entry_outcomes": ENTRY_OUTCOMES,
    "version_statuses": VERSION_STATUSES,
    "request_outcomes": REQUEST_OUTCOMES,
    "request_statuses": REQUEST_STATUSES,
    "case_statuses": CASE_STATUSES,
    "locator_types": LOCATOR_TYPES,
    "locator_statuses": LOCATOR_STATUSES,
    "request_repair_reason_codes": REQUEST_REPAIR_REASONS,
    "entry_repair_reason_codes": ENTRY_REPAIR_REASONS,
    "entry_withdraw_reason_codes": ENTRY_WITHDRAW_REASONS,
    "finding_reason_codes": FINDING_REASONS,
    "disagreement_withdraw_reason_codes": DISAGREEMENT_WITHDRAW_REASONS,
    "void_reason_codes": VOID_REASONS,
}

# ---------------------------------------------------------------------------
# Helpers: parsing and formatting
# ---------------------------------------------------------------------------

_DT_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[Tt ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?"
    r"([Zz]|[+-]\d{2}:?\d{2})$"
)
_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_MONTH_RE = re.compile(r"^(\d{4})-(\d{2})$")
_YEAR_RE = re.compile(r"^(\d{4})$")
_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
_NCT_RE = re.compile(r"^NCT\d{8}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")


def _days_from_civil(y: int, m: int, d: int) -> int:
    y -= 1 if m <= 2 else 0
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _civil_from_days(z: int):
    z += 719468
    era = (z if z >= 0 else z - 146096) // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + (3 if mp < 10 else -9)
    return (y + (1 if m <= 2 else 0), m, d)


def _parse_date(value: str) -> Optional[str]:
    """Return a canonical YYYY-MM-DD string, or None when invalid."""
    if not isinstance(value, str):
        return None
    m = _DATE_RE.match(value)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return None
    try:
        if _civil_from_days(_days_from_civil(y, mo, d)) != (y, mo, d):
            return None
    except Exception:
        return None
    return "%04d-%02d-%02d" % (y, mo, d)


def _parse_instant(value: str) -> Optional[int]:
    """Return epoch seconds for an ISO 8601 instant with an offset, or None."""
    if not isinstance(value, str):
        return None
    m = _DT_RE.match(value)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hh, mi = int(m.group(4)), int(m.group(5))
    ss = int(m.group(6)) if m.group(6) else 0
    if not (1 <= mo <= 12 and 1 <= d <= 31 and hh < 24 and mi < 60 and ss < 60):
        return None
    if _civil_from_days(_days_from_civil(y, mo, d)) != (y, mo, d):
        return None
    off = m.group(7)
    if off in ("Z", "z"):
        offs = 0
    else:
        sign = 1 if off[0] == "+" else -1
        body = off[1:].replace(":", "")
        offs = sign * (int(body[:2]) * 3600 + int(body[2:]) * 60)
    return _days_from_civil(y, mo, d) * 86400 + hh * 3600 + mi * 60 + ss - offs


def _valid_instant(value: str) -> bool:
    return _parse_instant(value) is not None


def _local_day_and_minutes(instant: str):
    """Return (local date tuple, minutes since local midnight) in America/Chicago (CDT, UTC-5)."""
    secs = _parse_instant(instant)
    if secs is None:
        return None
    local = secs - 5 * 3600
    days = local // 86400
    rem = local - days * 86400
    y, m, d = _civil_from_days(days)
    return (y, m, d), rem // 60


def _same_day_target(filed_at: str) -> Optional[str]:
    """Same-day work target from the 16:00 local cutoff and Mon-Fri desk days."""
    got = _local_day_and_minutes(filed_at)
    if got is None:
        return None
    (y, m, d), minutes = got
    day = _days_from_civil(y, m, d)
    weekday = (day + 3) % 7  # 0 = Monday
    if minutes > 16 * 60:
        day += 1
    while True:
        weekday = (day + 3) % 7
        if weekday < 5:
            break
        day += 1
    ty, tm, td = _civil_from_days(day)
    return "%04d-%02d-%02d" % (ty, tm, td)


def _date_parts(value: str, precision: str) -> List[int]:
    parts = value.split("-")
    out = [int(parts[0])]
    if precision in ("month", "day") and len(parts) > 1:
        out.append(int(parts[1]))
    if precision == "day" and len(parts) > 2:
        out.append(int(parts[2]))
    return out


def _check_date_shape(value: str, precision: str) -> bool:
    if not isinstance(value, str):
        return False
    if precision == "year":
        m = _YEAR_RE.match(value)
        return bool(m) and _parse_date(value + "-01-01") is not None
    if precision == "month":
        m = _MONTH_RE.match(value)
        if not m:
            return False
        mo = int(m.group(2))
        return 1 <= mo <= 12
    if precision == "day":
        return _parse_date(value) == value
    return False


def _isbn_valid(raw: str) -> bool:
    if not isinstance(raw, str):
        return False
    digits = raw.replace("-", "").replace(" ", "")
    if len(digits) == 10:
        if not re.match(r"^\d{9}[\dXx]$", digits):
            return False
        total = 0
        for i, ch in enumerate(digits[:9]):
            total += (10 - i) * int(ch)
        last = digits[9].upper()
        total += 10 if last == "X" else int(last)
        return total % 11 == 0
    if len(digits) == 13:
        if not digits.isdigit():
            return False
        total = 0
        for i, ch in enumerate(digits[:12]):
            total += int(ch) * (1 if i % 2 == 0 else 3)
        check = (10 - total % 10) % 10
        return check == int(digits[12])
    return False


def _isbn_shape(raw: str) -> bool:
    return isinstance(raw, str) and re.match(r"^[0-9Xx\- ]+$", raw) is not None


_DECLARATIVE_START_RE = re.compile(
    r"^(the|it|this|that|there)\b[^?]*\b(is|are|was|were|has|have|had)\b", re.I
)
_ANSWER_ASSERTION_RE = re.compile(r"\bthe answer is\b", re.I)
_VALUE_IN_TEXT_RE = re.compile(r"\d|\"[^\"]+\"|'[^']+'")
_INTERROGATIVE_RE = re.compile(
    r"\b(which|what|when|where|who|whom|whose|how|whether|does|do|did|is|are|was|were|"
    r"can|could|should|would|has|have|had)\b",
    re.I,
)
_YEAR_IN_TEXT_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")


def _question_states_conclusion(text: str) -> bool:
    """True when the text is not a question, or asserts the specific answer it should test."""
    if not isinstance(text, str):
        return True
    body = text.strip()
    if not body.endswith("?"):
        return True
    core = body[:-1].strip()
    if not core:
        return True
    if _ANSWER_ASSERTION_RE.search(core):
        return True
    if _DECLARATIVE_START_RE.search(core) and _VALUE_IN_TEXT_RE.search(core):
        return True
    if _YEAR_IN_TEXT_RE.search(core) and not _INTERROGATIVE_RE.search(core):
        return True
    return False


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _refusal(code: str, message: str, field: Optional[str] = None, recovery: Optional[str] = None) -> dict:
    body = {"code": code, "message": message, "field": field}
    if recovery:
        body["recovery"] = recovery
    return {"error": body}


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class CitationHeld(BaseModel):
    author_as_held: Optional[str] = None
    title_as_held: Optional[str] = None
    year_as_held: Optional[str] = None
    publisher_as_held: Optional[str] = None
    edition_statement_as_held: Optional[str] = None
    doi_as_held: Optional[str] = None
    isbn_as_held: Optional[str] = None
    registration_identifier_as_held: Optional[str] = None
    passage_as_held: Optional[str] = None


class PriorValue(BaseModel):
    field: str
    prior_value: Optional[str] = None
    reason_code: str
    corrected_at: str


class EvidenceRequest(BaseModel):
    request_ref: str
    reader_account_ref: str
    reader_display_name: str
    filed_at: str
    claim_as_stated: str
    citation_as_held: CitationHeld = Field(default_factory=CitationHeld)
    requested_output_type: Literal["identifiers", "corrected_citation", "supporting_section"]
    status: Literal["filed", "under_work", "issued"] = "filed"
    prior_values: List[PriorValue] = Field(default_factory=list)
    recorded_at: str = CURRENT_TIME


class CaseEvent(BaseModel):
    event_id: int
    event_type: str
    case_ref: str
    entry_ref: Optional[str] = None
    version_number: Optional[int] = None
    at: str
    actor: str
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    prior_values: List[str] = Field(default_factory=list)


class EvidenceCase(BaseModel):
    case_ref: str
    request_ref: str
    reader_account_ref: str
    claim: str
    opened_at: str
    opened_by: str
    verification_as_of: str
    same_day_target_date: str
    status: Literal["open", "ready", "issued", "needs_new_version"] = "open"
    pending_reissue: bool = False
    current_version_number: int = 0
    version_refs: List[dict] = Field(default_factory=list)
    events: List[CaseEvent] = Field(default_factory=list)


class CaseEntry(BaseModel):
    entry_ref: str
    case_ref: str
    sequence: int
    entry_kind: Literal["work_edition", "published_article", "registered_study", "supporting_passage"]
    claim_excerpt: str
    question: str
    citation_as_held: CitationHeld = Field(default_factory=CitationHeld)
    needed_output: Literal["identifiers", "corrected_citation", "supporting_section"]
    status: Literal["open", "verified", "unverifiable", "withdrawn"] = "open"
    unverifiable_reason_code: Optional[str] = None
    unverifiable_note: Optional[str] = None
    unverifiable_source_reference: Optional[str] = None
    unverifiable_cleared_at: Optional[str] = None
    withdraw_reason_code: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdraw_note: Optional[str] = None
    prior_values: List[PriorValue] = Field(default_factory=list)


class NameResolution(BaseModel):
    name_as_held: str
    resolution: Literal["resolved", "ambiguous"]
    person_id: Optional[str] = None
    matched_variant_form: Optional[str] = None
    candidate_person_ids: List[str] = Field(default_factory=list)


class Creator(BaseModel):
    family: str
    given: Optional[str] = None
    name_as_printed: Optional[str] = None


class CatalogFinding(BaseModel):
    finding_ref: str
    entry_ref: str
    work_id: str
    edition_id: str
    work_title: str
    edition_title: str
    publisher: str
    publisher_place: str
    isbn: Optional[str] = None
    work_date_of_work: Optional[str] = None
    edition_publication_date: str
    publication_date_precision: Literal["year", "month", "day"]
    printed_creator_order: List[Creator] = Field(default_factory=list)
    name_resolutions: List[NameResolution] = Field(default_factory=list)
    source_reference: str
    recorded_at: str
    supersedes_finding_ref: Optional[str] = None
    superseded_by: Optional[str] = None
    stale_against_entry: bool = False
    reason_code: Optional[str] = None


class TypedDate(BaseModel):
    date_type: Literal["published-online", "published-print", "issued"]
    date_parts: List[int]
    precision: Literal["year", "month", "day"]


class AuthorOrderRow(BaseModel):
    position: int
    sequence: Literal["first", "additional"]
    family: str
    given: Optional[str] = None
    orcid: Optional[str] = None
    name_as_published: Optional[str] = None


class VersionRelation(BaseModel):
    related_doi: str
    relation_type: str
    asserted_by: Optional[str] = None


class IndexFinding(BaseModel):
    finding_ref: str
    entry_ref: str
    doi: str
    title: str
    venue_title: str
    publisher: str
    volume: Optional[str] = None
    issue: Optional[str] = None
    page_range: Optional[str] = None
    publication_dates: List[TypedDate] = Field(default_factory=list)
    author_order: List[AuthorOrderRow] = Field(default_factory=list)
    version_relation: Optional[VersionRelation] = None
    index_check_ref: Optional[str] = None
    overall_standing: str
    index_currency_as_of: str
    source_reference: str
    recorded_at: str
    supersedes_finding_ref: Optional[str] = None
    superseded_by: Optional[str] = None
    stale_against_entry: bool = False
    reason_code: Optional[str] = None


class RegistryFinding(BaseModel):
    finding_ref: str
    entry_ref: str
    registration_identifier: str
    registration_date: str
    registration_date_basis: str
    sponsor_name: str
    sponsor_class: str
    protocol_version: str
    protocol_effective_date: str
    results_standing: Literal["none", "current", "superseded", "withdrawn"]
    results_posting_version: Optional[str] = None
    superseded_by_registration_identifier: Optional[str] = None
    overall_status: str
    status_verified_date: str
    source_reference: str
    recorded_at: str
    supersedes_finding_ref: Optional[str] = None
    superseded_by: Optional[str] = None
    stale_against_entry: bool = False
    reason_code: Optional[str] = None


class LocatorTarget(BaseModel):
    page: Optional[int] = None
    anchor_id: Optional[str] = None
    file_path: Optional[str] = None
    start_line: Optional[int] = None
    end_line: Optional[int] = None


class LocatorFinding(BaseModel):
    locator_ref: str
    entry_ref: str
    deposit_ref: str
    version_number: int
    checksum: str
    locator_type: Literal["pdf_page", "section_anchor", "latex_line_range"]
    target: LocatorTarget
    target_label: str
    effective_status: Literal["resolving", "needs_revalidation", "void"]
    status_reason: Optional[str] = None
    replaces_locator_ref: Optional[str] = None
    replaced_by_locator_ref: Optional[str] = None
    recorded_at: str
    stale_against_entry: bool = False
    superseded_by: Optional[str] = None


class StandingRow(BaseModel):
    identifier_id: str
    scheme: Literal["doi", "isbn", "registration"]
    value: str
    owning_desk: str
    standing_code: Literal[
        "no_notice",
        "correction_issued",
        "expression_of_concern",
        "retracted",
        "removed",
        "superseded",
        "reinstated",
    ]
    controlling_notice_ref: Optional[str] = None
    notice_type: Optional[str] = None
    notice_date: Optional[str] = None
    effective_date: Optional[str] = None
    effective_date_basis: Optional[str] = None
    corrected_facts: Dict[str, str] = Field(default_factory=dict)
    superseded_by_value: Optional[str] = None


class CorrectionStanding(BaseModel):
    standing_ref: str
    case_ref: str
    as_of: str
    watch_currency_as_of: str
    entries: List[StandingRow] = Field(default_factory=list)
    source_reference: str
    recorded_at: str
    superseded_by: Optional[str] = None


class Reading(BaseModel):
    source_desk: str
    value: str
    source_reference: str


class Disagreement(BaseModel):
    disagreement_ref: str
    entry_ref: str
    field_code: Literal["publication_year", "author_order", "title", "publisher", "venue"]
    reading_a: Reading
    reading_b: Reading
    note: Optional[str] = None
    recorded_at: str
    withdrawn_at: Optional[str] = None
    withdraw_reason_code: Optional[str] = None


class IssuedIdentifier(BaseModel):
    scheme: str
    value: str
    owning_desk: str


class IssuedLocator(BaseModel):
    locator_ref: str
    version_number: int
    checksum: str
    locator_type: str
    target: LocatorTarget
    target_label: str
    effective_status: str


class IssuedStanding(BaseModel):
    standing_ref: Optional[str] = None
    as_of: Optional[str] = None
    standing_code: Optional[str] = None
    controlling_notice_ref: Optional[str] = None
    notice_type: Optional[str] = None
    effective_date: Optional[str] = None


class IssuedReading(BaseModel):
    source_desk: str
    value: str


class IssuedDisagreement(BaseModel):
    field_code: str
    reading_a: IssuedReading
    reading_b: IssuedReading
    note: Optional[str] = None


class IssuedEntry(BaseModel):
    entry_ref: str
    entry_kind: str
    verified_as_of: Optional[str] = None
    citation_corrected: dict
    identifiers: List[IssuedIdentifier] = Field(default_factory=list)
    locator: Optional[IssuedLocator] = None
    correction_standing: IssuedStanding = Field(default_factory=IssuedStanding)
    disagreements: List[IssuedDisagreement] = Field(default_factory=list)
    ambiguity_note: Optional[str] = None
    unverifiable_note: Optional[str] = None
    entry_outcome: str


class BibliographyVersion(BaseModel):
    version_ref: str
    version_number: int
    case_ref: str
    request_ref: str
    issued_at: str
    issued_by: str
    verification_as_of: str
    watch_currency_as_of: Optional[str] = None
    catalogue_currency_as_of: str = CATALOGUE_CURRENCY
    supersedes_version_number: Optional[int] = None
    status: Literal["issued", "superseded", "void"] = "issued"
    superseded_by_version_number: Optional[int] = None
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    request_outcome: str
    entries: List[IssuedEntry] = Field(default_factory=list)


class MainModel(BaseModel):
    current_time: str = CURRENT_TIME
    case_seq: int = 0
    entry_seq: int = 0
    catalog_finding_seq: int = 0
    index_finding_seq: int = 0
    registry_finding_seq: int = 0
    standing_seq: int = 0
    disagreement_seq: int = 0
    event_seq: int = 0
    requests: Dict[str, EvidenceRequest] = Field(default_factory=dict)
    cases: Dict[str, EvidenceCase] = Field(default_factory=dict)
    entries: Dict[str, CaseEntry] = Field(default_factory=dict)
    catalog_findings: Dict[str, CatalogFinding] = Field(default_factory=dict)
    index_findings: Dict[str, IndexFinding] = Field(default_factory=dict)
    registry_findings: Dict[str, RegistryFinding] = Field(default_factory=dict)
    locator_findings: Dict[str, LocatorFinding] = Field(default_factory=dict)
    correction_standings: Dict[str, CorrectionStanding] = Field(default_factory=dict)
    disagreements: Dict[str, Disagreement] = Field(default_factory=dict)
    versions: Dict[str, BibliographyVersion] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    CitationHeld,
    PriorValue,
    EvidenceRequest,
    CaseEvent,
    EvidenceCase,
    CaseEntry,
    NameResolution,
    Creator,
    CatalogFinding,
    TypedDate,
    AuthorOrderRow,
    VersionRelation,
    IndexFinding,
    RegistryFinding,
    LocatorTarget,
    LocatorFinding,
    StandingRow,
    CorrectionStanding,
    Reading,
    Disagreement,
    IssuedIdentifier,
    IssuedLocator,
    IssuedStanding,
    IssuedReading,
    IssuedDisagreement,
    IssuedEntry,
    BibliographyVersion,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/requests",
        "/cases",
        "/entries",
        "/catalog_findings",
        "/index_findings",
        "/registry_findings",
        "/locator_findings",
        "/correction_standings",
        "/disagreements",
        "/versions",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/case_seq",
        "/entry_seq",
        "/catalog_finding_seq",
        "/index_finding_seq",
        "/registry_finding_seq",
        "/standing_seq",
        "/disagreement_seq",
        "/event_seq",
    ],
    "collections": {
        "/requests": {"key": "request_ref"},
        "/cases": {"key": "case_ref"},
        "/entries": {"key": "entry_ref"},
        "/catalog_findings": {"key": "finding_ref"},
        "/index_findings": {"key": "finding_ref"},
        "/registry_findings": {"key": "finding_ref"},
        "/locator_findings": {"key": "locator_ref"},
        "/correction_standings": {"key": "standing_ref"},
        "/disagreements": {"key": "disagreement_ref"},
        "/versions": {"key": "version_ref"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: links between records and version immutability."""
    b_entries = before.get("entries") or {}
    a_entries = after.get("entries") or {}
    b_cases = before.get("cases") or {}
    a_cases = after.get("cases") or {}
    a_requests = after.get("requests") or {}

    for ref, entry in a_entries.items():
        case_ref = entry.get("case_ref")
        if case_ref not in a_cases:
            raise ValueError(
                "entry %s: field case_ref %r does not name an existing case; supply a case_ref present in /cases"
                % (ref, case_ref)
            )
        if ref in b_entries:
            prior = b_entries[ref]
            if prior.get("case_ref") != case_ref:
                raise ValueError(
                    "entry %s: field case_ref cannot change from %r to %r; a re-scoped entry is a new entry"
                    % (ref, prior.get("case_ref"), case_ref)
                )
    for ref, case in a_cases.items():
        req = case.get("request_ref")
        if req not in a_requests:
            raise ValueError(
                "case %s: field request_ref %r does not name an existing request; record the request first"
                % (ref, req)
            )
        if ref in b_cases and b_cases[ref].get("request_ref") != req:
            raise ValueError(
                "case %s: field request_ref cannot change from %r to %r; one case per request reference"
                % (ref, b_cases[ref].get("request_ref"), req)
            )

    for kind, field in (
        ("catalog_findings", "finding_ref"),
        ("index_findings", "finding_ref"),
        ("registry_findings", "finding_ref"),
        ("locator_findings", "locator_ref"),
        ("disagreements", "disagreement_ref"),
    ):
        for ref, row in (after.get(kind) or {}).items():
            eref = row.get("entry_ref")
            if eref not in a_entries:
                raise ValueError(
                    "%s %s: field entry_ref %r does not name an existing entry; supply an entry_ref present in /entries"
                    % (kind, ref, eref)
                )

    b_versions = before.get("versions") or {}
    for ref, ver in (after.get("versions") or {}).items():
        if ref in b_versions:
            prior = b_versions[ref]
            for frozen in ("version_number", "case_ref", "request_ref", "entries", "issued_at"):
                if prior.get(frozen) != ver.get(frozen):
                    raise ValueError(
                        "version %s: field %s is frozen once issued; void it and issue a new version instead"
                        % (ref, frozen)
                    )
            if prior.get("status") == "void" and ver.get("status") != "void":
                raise ValueError(
                    "version %s: field status cannot leave 'void'; issue a replacement version instead" % ref
                )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


def _as_int(value) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _clean(value) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


class RequestDesk:
    """Marston Library evidence-request case desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock / id helpers -------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _alloc(
        self,
        attr: str,
        prefix: str,
        width: int = 4,
        taken: Optional[Dict[str, BaseModel]] = None,
    ) -> str:
        """Mint the next identifier, skipping any value already present in the collection."""
        seq = getattr(self.config, attr)
        while True:
            seq += 1
            candidate = "%s-%0*d" % (prefix, width, seq)
            if taken is None or candidate not in taken:
                break
        setattr(self.config, attr, seq)
        return candidate

    def _next_event_id(self) -> int:
        """Next audit event id, never colliding with a seeded event."""
        highest = self.config.event_seq
        for row in self.config.cases.values():
            for event in row.events:
                if event.event_id > highest:
                    highest = event.event_id
        self.config.event_seq = highest + 1
        return self.config.event_seq

    def _event(self, case, event_type, entry_ref=None, version_number=None,
               reason_code=None, note=None, changed_fields=None, prior_values=None):
        case.events.append(
            CaseEvent(
                event_id=self._next_event_id(),
                event_type=event_type,
                case_ref=case.case_ref,
                entry_ref=entry_ref,
                version_number=version_number,
                at=self._now(),
                actor=LIBRARIAN,
                reason_code=reason_code,
                note=note,
                changed_fields=list(changed_fields or []),
                prior_values=list(prior_values or []),
            )
        )

    # -- lookups ------------------------------------------------------------

    def _case(self, case_ref) -> Optional[EvidenceCase]:
        if not isinstance(case_ref, str):
            return None
        return self.config.cases.get(case_ref)

    def _entry(self, entry_ref) -> Optional[CaseEntry]:
        if not isinstance(entry_ref, str):
            return None
        return self.config.entries.get(entry_ref)

    def _entries_of(self, case_ref: str) -> List[CaseEntry]:
        rows = [e for e in self.config.entries.values() if e.case_ref == case_ref]
        return sorted(rows, key=lambda e: (e.sequence, e.entry_ref))

    def _current(self, collection: dict, entry_ref: str) -> Optional[BaseModel]:
        rows = [f for f in collection.values() if f.entry_ref == entry_ref and f.superseded_by is None]
        rows.sort(key=lambda f: getattr(f, "recorded_at", ""))
        return rows[-1] if rows else None

    def _current_locator(self, entry_ref: str) -> Optional[LocatorFinding]:
        rows = [
            f
            for f in self.config.locator_findings.values()
            if f.entry_ref == entry_ref
        ]
        rows.sort(key=lambda f: (f.recorded_at, f.locator_ref))
        live = [f for f in rows if f.superseded_by is None]
        if live:
            return live[-1]
        return rows[-1] if rows else None

    def _findings(self, entry_ref: str) -> dict:
        return {
            "catalog_finding": self._current(self.config.catalog_findings, entry_ref),
            "index_finding": self._current(self.config.index_findings, entry_ref),
            "registry_finding": self._current(self.config.registry_findings, entry_ref),
            "locator_finding": self._current_locator(entry_ref),
        }

    def _identifiers(self, findings: dict) -> List[dict]:
        rows: List[dict] = []
        cat = findings.get("catalog_finding")
        if cat is not None and cat.isbn:
            rows.append({"scheme": "isbn", "value": cat.isbn, "owning_desk": "title_index"})
        idx = findings.get("index_finding")
        if idx is not None and idx.doi:
            rows.append({"scheme": "doi", "value": idx.doi, "owning_desk": "scholar_index"})
        reg = findings.get("registry_finding")
        if reg is not None and reg.registration_identifier:
            rows.append(
                {"scheme": "registration", "value": reg.registration_identifier, "owning_desk": "study_registry"}
            )
        return rows

    def _issued_year(self, index_finding) -> Optional[int]:
        issued = [d for d in index_finding.publication_dates if d.date_type == "issued"]
        printed = [d for d in index_finding.publication_dates if d.date_type == "published-print"]
        row = issued[0] if issued else (printed[0] if printed else None)
        if row is None or not row.date_parts:
            return None
        return row.date_parts[0]

    def _catalog_year(self, catalog_finding) -> Optional[int]:
        if not catalog_finding.edition_publication_date:
            return None
        try:
            return int(catalog_finding.edition_publication_date.split("-")[0])
        except ValueError:
            return None

    def _required_disagreements(self, entry: CaseEntry, findings: dict) -> List[dict]:
        cat = findings.get("catalog_finding")
        idx = findings.get("index_finding")
        missing: List[dict] = []
        if cat is None or idx is None:
            return missing
        cat_year = self._catalog_year(cat)
        idx_year = self._issued_year(idx)
        if cat_year is not None and idx_year is not None and cat_year != idx_year:
            missing.append(
                {
                    "field_code": "publication_year",
                    "reason": "catalogue edition year %s differs from the index issued year %s"
                    % (cat_year, idx_year),
                }
            )
        printed = [(c.family or "").strip().lower() for c in cat.printed_creator_order]
        published = [(a.family or "").strip().lower() for a in idx.author_order]
        if printed and published and printed != published:
            missing.append(
                {
                    "field_code": "author_order",
                    "reason": "printed creator order %s differs from published author order %s"
                    % (", ".join(printed), ", ".join(published)),
                }
            )
        recorded = {d.field_code for d in self._open_disagreements(entry.entry_ref)}
        return [row for row in missing if row["field_code"] not in recorded]

    def _open_disagreements(self, entry_ref: str) -> List[Disagreement]:
        rows = [
            d
            for d in self.config.disagreements.values()
            if d.entry_ref == entry_ref and d.withdrawn_at is None
        ]
        return sorted(rows, key=lambda d: d.disagreement_ref)

    def _required_present(self, entry: CaseEntry, findings: dict) -> bool:
        kind = entry.entry_kind
        if kind == "work_edition" and findings["catalog_finding"] is None:
            return False
        if kind == "published_article" and findings["index_finding"] is None:
            return False
        if kind == "registered_study" and findings["registry_finding"] is None:
            return False
        if kind == "supporting_passage":
            if findings["locator_finding"] is None:
                return False
            if not (
                findings["catalog_finding"] or findings["index_finding"] or findings["registry_finding"]
            ):
                return False
        if entry.needed_output == "supporting_section" and findings["locator_finding"] is None:
            return False
        for key in ("catalog_finding", "index_finding", "registry_finding", "locator_finding"):
            row = findings[key]
            if row is not None and getattr(row, "stale_against_entry", False):
                return False
        return True

    def _entry_ready(self, entry: CaseEntry) -> bool:
        if entry.status == "withdrawn":
            return False
        if entry.status == "unverifiable":
            return True
        findings = self._findings(entry.entry_ref)
        if not self._required_present(entry, findings):
            return False
        if self._required_disagreements(entry, findings):
            return False
        return True

    def _refresh_entry(self, entry: CaseEntry) -> str:
        if entry.status in ("withdrawn",):
            return entry.status
        findings = self._findings(entry.entry_ref)
        if self._required_present(entry, findings) and not self._required_disagreements(entry, findings):
            if entry.status != "unverifiable":
                entry.status = "verified"
        elif entry.status == "verified":
            entry.status = "open"
        return entry.status

    def _mark_dirty(self, case: EvidenceCase, reason: str) -> None:
        if case.current_version_number > 0:
            case.status = "needs_new_version"
            case.pending_reissue = True
        self._event(case, "case_evidence_changed", reason_code=reason)

    def _recompute_case_status(self, case: EvidenceCase) -> str:
        if case.current_version_number > 0 and case.pending_reissue:
            case.status = "needs_new_version"
        elif case.current_version_number > 0 and case.status == "issued":
            case.status = "issued"
        else:
            live = [e for e in self._entries_of(case.case_ref) if e.status != "withdrawn"]
            for entry in live:
                self._refresh_entry(entry)
            if live and all(self._entry_ready(e) for e in live):
                case.status = "ready"
            else:
                case.status = "open"
        req = self.config.requests.get(case.request_ref)
        if req is not None:
            req.status = "issued" if case.status == "issued" else "under_work"
        return case.status

    def _standing_in_force(self, case_ref: str) -> Optional[CorrectionStanding]:
        rows = [s for s in self.config.correction_standings.values() if s.case_ref == case_ref]
        rows.sort(key=lambda s: (s.recorded_at, s.standing_ref))
        return rows[-1] if rows else None

    def _case_status_of_entry(self, entry: CaseEntry) -> Optional[EvidenceCase]:
        return self.config.cases.get(entry.case_ref)

    # -- serializers --------------------------------------------------------

    @staticmethod
    def _request_out(req: EvidenceRequest) -> dict:
        return {
            "request_ref": req.request_ref,
            "reader_account_ref": req.reader_account_ref,
            "reader_display_name": req.reader_display_name,
            "filed_at": req.filed_at,
            "claim_as_stated": req.claim_as_stated,
            "citation_as_held": req.citation_as_held.model_dump(),
            "requested_output_type": req.requested_output_type,
            "status": req.status,
            "prior_values": [p.model_dump() for p in req.prior_values],
            "recorded_at": req.recorded_at,
            "same_day_target_date": _same_day_target(req.filed_at),
        }

    @staticmethod
    def _case_head(case: EvidenceCase) -> dict:
        return {
            "case_ref": case.case_ref,
            "request_ref": case.request_ref,
            "reader_account_ref": case.reader_account_ref,
            "claim": case.claim,
            "opened_at": case.opened_at,
            "opened_by": case.opened_by,
            "verification_as_of": case.verification_as_of,
            "same_day_target_date": case.same_day_target_date,
            "status": case.status,
            "current_version_number": case.current_version_number,
            "version_refs": list(case.version_refs),
        }

    @staticmethod
    def _entry_out(entry: CaseEntry) -> dict:
        return {
            "entry_ref": entry.entry_ref,
            "case_ref": entry.case_ref,
            "sequence": entry.sequence,
            "entry_kind": entry.entry_kind,
            "claim_excerpt": entry.claim_excerpt,
            "question": entry.question,
            "citation_as_held": entry.citation_as_held.model_dump(),
            "needed_output": entry.needed_output,
            "status": entry.status,
            "unverifiable_reason_code": entry.unverifiable_reason_code,
            "unverifiable_note": entry.unverifiable_note,
            "unverifiable_source_reference": entry.unverifiable_source_reference,
            "unverifiable_cleared_at": entry.unverifiable_cleared_at,
            "withdraw_reason_code": entry.withdraw_reason_code,
            "withdrawn_at": entry.withdrawn_at,
            "withdraw_note": entry.withdraw_note,
            "prior_values": [p.model_dump() for p in entry.prior_values],
        }

    # ==================================================================
    # Reads: desk reference and queue
    # ==================================================================

    @tool
    def get_desk_reference(self) -> dict:
        """Return the desk clock and every closed catalogue the write tools validate against.

        Returns the desk clock, the America/Chicago local time, desk hours, the same-day
        cutoff, catalogue currency, fees, and the closed sets of output types, entry kinds,
        finding desks, identifier schemes with their owning desk, disagreement field codes,
        correction standing codes, unverifiable reason codes, outcomes and repair reason codes.
        """
        body = dict(DESK_REFERENCE)
        body["current_time"] = self.config.current_time
        return body

    @tool
    def list_evidence_requests(
        self,
        status: Optional[Literal["filed", "under_work", "issued"]] = None,
        reader_account_ref: Optional[str] = None,
        filed_from: Optional[str] = None,
        filed_to: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List filed evidence requests newest first with case and version state.

        Args:
            status: Restrict to one request status; omit for all.
            reader_account_ref: Restrict to requests owned by this reader account.
            filed_from: ISO 8601 instant; keep requests filed at or after it.
            filed_to: ISO 8601 instant; keep requests filed at or before it.
            limit: Page size 1-100; defaults to 20.
            offset: Rows to skip; defaults to 0.

        Returns the page of request summaries with total, limit and offset. Each item carries
        request_ref, the owning reader, filed_at, requested_output_type, request status,
        case_ref (null when no case exists yet), current_version_number and same_day_target_date.
        """
        if status is not None and status not in REQUEST_STATUSES:
            return _refusal(
                "invalid_status_filter",
                "status must be one of filed, under_work, issued.",
                "status",
                "call get_desk_reference for the closed set of request statuses.",
            )
        for label, value in (("filed_from", filed_from), ("filed_to", filed_to)):
            if value is not None and not _valid_instant(value):
                return _refusal(
                    "invalid_instant",
                    "%s must be an ISO 8601 instant with an offset, e.g. 2026-07-20T09:42:00-05:00." % label,
                    label,
                )
        if limit is None:
            size = 20
        else:
            got = _as_int(limit)
            if got is None or not (1 <= got <= 100):
                return _refusal("invalid_limit", "limit must be an integer from 1 to 100.", "limit")
            size = got
        if offset is None:
            skip = 0
        else:
            got = _as_int(offset)
            if got is None or got < 0:
                return _refusal("invalid_offset", "offset must be an integer of 0 or more.", "offset")
            skip = got
        lo = _parse_instant(filed_from) if filed_from else None
        hi = _parse_instant(filed_to) if filed_to else None
        rows = []
        for req in self.config.requests.values():
            if status is not None and req.status != status:
                continue
            if reader_account_ref is not None and req.reader_account_ref != reader_account_ref:
                continue
            stamp = _parse_instant(req.filed_at)
            if lo is not None and (stamp is None or stamp < lo):
                continue
            if hi is not None and (stamp is None or stamp > hi):
                continue
            rows.append(req)
        rows.sort(key=lambda r: (_parse_instant(r.filed_at) or 0, r.request_ref), reverse=True)
        case_by_request = {c.request_ref: c for c in self.config.cases.values()}
        items = []
        for req in rows[skip: skip + size]:
            case = case_by_request.get(req.request_ref)
            items.append(
                {
                    "request_ref": req.request_ref,
                    "reader_account_ref": req.reader_account_ref,
                    "reader_display_name": req.reader_display_name,
                    "filed_at": req.filed_at,
                    "requested_output_type": req.requested_output_type,
                    "status": req.status,
                    "case_ref": case.case_ref if case else None,
                    "current_version_number": case.current_version_number if case else 0,
                    "same_day_target_date": _same_day_target(req.filed_at),
                }
            )
        return {"items": items, "total": len(rows), "limit": size, "offset": skip}

    @tool
    def record_evidence_request(
        self,
        request_ref: str,
        reader_account_ref: str,
        reader_display_name: str,
        filed_at: str,
        claim_as_stated: str,
        citation_as_held: Dict[str, str],
        requested_output_type: Literal["identifiers", "corrected_citation", "supporting_section"],
    ) -> dict:
        """Record the ReadingRoom handoff so the request reference becomes the case key.

        Args:
            request_ref: Opaque reference ReadingRoom issued; stored verbatim.
            reader_account_ref: Signed-in reader account that owns the request.
            reader_display_name: Reader name as ReadingRoom reported it.
            filed_at: Filing instant, ISO 8601 with the America/Chicago offset; not later than the desk clock.
            claim_as_stated: The reader's own wording of the claim, stored verbatim.
            citation_as_held: Held citation keys author_as_held, title_as_held, year_as_held,
                publisher_as_held, edition_statement_as_held, doi_as_held, isbn_as_held,
                registration_identifier_as_held, passage_as_held; stored verbatim.
            requested_output_type: identifiers, corrected_citation or supporting_section.

        Returns the created request (or the existing one with created false on an exact repeat),
        its status and the same_day_target_date derived from filed_at and the 16:00 local cutoff.
        """
        ref = _clean(request_ref)
        if ref is None:
            return _refusal("invalid_request_ref", "request_ref must be a non-empty string.", "request_ref")
        account = _clean(reader_account_ref)
        if account is None:
            return _refusal(
                "invalid_reader_account_ref",
                "reader_account_ref must be a non-empty string.",
                "reader_account_ref",
            )
        if not isinstance(reader_display_name, str) or not reader_display_name.strip():
            return _refusal(
                "invalid_reader_display_name",
                "reader_display_name must be a non-empty string.",
                "reader_display_name",
            )
        if not isinstance(claim_as_stated, str) or not claim_as_stated.strip():
            return _refusal(
                "invalid_claim",
                "claim_as_stated must be a non-empty string.",
                "claim_as_stated",
            )
        if requested_output_type not in REQUESTED_OUTPUT_TYPES:
            return _refusal(
                "invalid_requested_output_type",
                "requested_output_type must be one of identifiers, corrected_citation, supporting_section.",
                "requested_output_type",
            )
        if not _valid_instant(filed_at):
            return _refusal(
                "invalid_filed_at",
                "filed_at must be an ISO 8601 instant with an offset, e.g. 2026-07-20T09:42:00-05:00.",
                "filed_at",
            )
        if _parse_instant(filed_at) > _parse_instant(self.config.current_time):
            return _refusal(
                "filed_at_in_future",
                "filed_at %s is later than the desk clock %s." % (filed_at, self.config.current_time),
                "filed_at",
                "re-file with the instant ReadingRoom actually stamped.",
            )
        if citation_as_held is None:
            citation_as_held = {}
        if not isinstance(citation_as_held, dict):
            return _refusal(
                "invalid_citation_as_held",
                "citation_as_held must be an object of the held citation keys.",
                "citation_as_held",
            )
        allowed = set(CitationHeld.model_fields.keys())
        unknown = [k for k in citation_as_held if k not in allowed]
        if unknown:
            return _refusal(
                "unknown_citation_key",
                "citation_as_held keys must come from the held-citation set; unknown: %s." % ", ".join(sorted(unknown)),
                "citation_as_held",
            )
        for key, value in citation_as_held.items():
            if value is not None and not isinstance(value, str):
                return _refusal(
                    "invalid_citation_value",
                    "citation_as_held.%s must be a string as the reader holds it." % key,
                    "citation_as_held",
                )
        existing = self.config.requests.get(ref)
        if existing is not None:
            if existing.reader_account_ref != account:
                return _refusal(
                    "request_ref_owned_by_other_reader",
                    "request_ref %s is already recorded for a different reader account." % ref,
                    "request_ref",
                )
            return {"created": False, "request": self._request_out(existing),
                    "same_day_target_date": _same_day_target(existing.filed_at)}
        held = CitationHeld(**{k: v for k, v in citation_as_held.items() if v is not None})
        req = EvidenceRequest(
            request_ref=ref,
            reader_account_ref=account,
            reader_display_name=reader_display_name,
            filed_at=filed_at,
            claim_as_stated=claim_as_stated,
            citation_as_held=held,
            requested_output_type=requested_output_type,
            status="filed",
            recorded_at=self._now(),
        )
        self.config.requests[ref] = req
        return {
            "created": True,
            "request": self._request_out(req),
            "same_day_target_date": _same_day_target(req.filed_at),
        }

    @tool
    def correct_request_record(
        self,
        request_ref: str,
        reason_code: Literal[
            "mis_keyed_reference", "wrong_reader_account", "claim_mis_stated", "output_type_mis_stated"
        ],
        new_request_ref: Optional[str] = None,
        reader_account_ref: Optional[str] = None,
        reader_display_name: Optional[str] = None,
        claim_as_stated: Optional[str] = None,
        requested_output_type: Optional[Literal["identifiers", "corrected_citation", "supporting_section"]] = None,
    ) -> dict:
        """Repair a mis-recorded request header append-only, keeping the original values.

        Args:
            request_ref: Current reference of the request to repair.
            reason_code: mis_keyed_reference, wrong_reader_account, claim_mis_stated or
                output_type_mis_stated; recorded with every changed field.
            new_request_ref: Replacement reference when the reference itself was mis-keyed;
                must not belong to another request.
            reader_account_ref: Corrected owning reader account.
            reader_display_name: Corrected reader name.
            claim_as_stated: Corrected wording of the reader's claim.
            requested_output_type: Corrected output type.

        Returns the repaired request with its append-only prior_values and the case reference;
        an already-issued case is moved to needs_new_version rather than silently amended.
        """
        ref = _clean(request_ref)
        req = self.config.requests.get(ref) if ref else None
        if req is None:
            return _refusal(
                "request_not_recorded",
                "No evidence request is recorded for that reference.",
                "request_ref",
                "list_evidence_requests shows every recorded request reference.",
            )
        if reason_code not in REQUEST_REPAIR_REASONS:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be one of %s." % ", ".join(REQUEST_REPAIR_REASONS),
                "reason_code",
            )
        changes: List[tuple] = []
        new_ref = _clean(new_request_ref)
        if new_ref is not None and new_ref != ref:
            if new_ref in self.config.requests:
                return _refusal(
                    "request_ref_in_use",
                    "The replacement request reference already belongs to another request.",
                    "new_request_ref",
                )
            case = self._case_for_request(ref)
            if case is not None and case.current_version_number > 0:
                return _refusal(
                    "rekey_after_issue",
                    "Case %s already has an issued version carrying request reference %s." % (case.case_ref, ref),
                    "new_request_ref",
                    "void the issued version first, then re-key the request and issue a replacement.",
                )
            changes.append(("request_ref", ref, new_ref))
        if reader_account_ref is not None:
            value = _clean(reader_account_ref)
            if value is None:
                return _refusal(
                    "invalid_reader_account_ref", "reader_account_ref must be a non-empty string.",
                    "reader_account_ref",
                )
            if value != req.reader_account_ref:
                changes.append(("reader_account_ref", req.reader_account_ref, value))
        if reader_display_name is not None:
            value = _clean(reader_display_name)
            if value is None:
                return _refusal(
                    "invalid_reader_display_name", "reader_display_name must be a non-empty string.",
                    "reader_display_name",
                )
            if value != req.reader_display_name:
                changes.append(("reader_display_name", req.reader_display_name, value))
        if claim_as_stated is not None:
            if not isinstance(claim_as_stated, str) or not claim_as_stated.strip():
                return _refusal(
                    "invalid_claim", "claim_as_stated must be a non-empty string.", "claim_as_stated"
                )
            if claim_as_stated != req.claim_as_stated:
                changes.append(("claim_as_stated", req.claim_as_stated, claim_as_stated))
        if requested_output_type is not None:
            if requested_output_type not in REQUESTED_OUTPUT_TYPES:
                return _refusal(
                    "invalid_requested_output_type",
                    "requested_output_type must be one of identifiers, corrected_citation, supporting_section.",
                    "requested_output_type",
                )
            if requested_output_type != req.requested_output_type:
                changes.append(("requested_output_type", req.requested_output_type, requested_output_type))
        if not changes:
            return _refusal(
                "no_change_supplied",
                "Supply at least one header field whose value actually changes.",
                None,
                "omit unchanged fields; a repeat with identical values records nothing.",
            )
        for field, prior, value in changes:
            req.prior_values.append(
                PriorValue(
                    field=field,
                    prior_value=str(prior) if prior is not None else None,
                    reason_code=reason_code,
                    corrected_at=self._now(),
                )
            )
        for field, prior, value in changes:
            setattr(req, field, value)
        case = self._case_for_request(ref)
        if new_ref is not None and new_ref != ref:
            self.config.requests.pop(ref, None)
            self.config.requests[new_ref] = req
            if case is not None:
                case.request_ref = new_ref
        if case is not None:
            case.claim = req.claim_as_stated
            case.reader_account_ref = req.reader_account_ref
            self._event(
                case,
                "request_header_corrected",
                reason_code=reason_code,
                changed_fields=[c[0] for c in changes],
                prior_values=["%s=%s" % (c[0], c[1]) for c in changes],
            )
            if case.current_version_number > 0:
                case.status = "needs_new_version"
                case.pending_reissue = True
        return {
            "request_ref": req.request_ref,
            "status": req.status,
            "case_ref": case.case_ref if case else None,
            "prior_values": [p.model_dump() for p in req.prior_values],
            "recorded_at": req.recorded_at,
        }

    def _case_for_request(self, request_ref: str) -> Optional[EvidenceCase]:
        for case in self.config.cases.values():
            if case.request_ref == request_ref:
                return case
        return None

    @tool
    def open_case(self, request_ref: str) -> dict:
        """Open the evidence case on a recorded request reference, minting the case reference.

        Args:
            request_ref: Reference of the recorded ReadingRoom request, from
                list_evidence_requests or record_evidence_request.

        Returns created (false with the existing case on a repeat open) and the case header with
        case_ref, copied claim and reader account, opened_at, verification_as_of and the
        same_day_target_date derived from filed_at against the 16:00 local cutoff.
        """
        ref = _clean(request_ref)
        req = self.config.requests.get(ref) if ref else None
        if req is None:
            return _refusal(
                "request_not_recorded",
                "No evidence request is recorded for that reference.",
                "request_ref",
                "record the ReadingRoom handoff first with record_evidence_request.",
            )
        existing = self._case_for_request(ref)
        if existing is not None:
            return {"created": False, "case": self._case_head(existing)}
        if _parse_instant(self.config.current_time) < _parse_instant(req.filed_at):
            return _refusal(
                "clock_before_filing",
                "The desk clock %s precedes filed_at %s." % (self.config.current_time, req.filed_at),
                "request_ref",
            )
        case_ref = self._alloc("case_seq", "CASE", taken=self.config.cases)
        case = EvidenceCase(
            case_ref=case_ref,
            request_ref=ref,
            reader_account_ref=req.reader_account_ref,
            claim=req.claim_as_stated,
            opened_at=self._now(),
            opened_by=LIBRARIAN,
            verification_as_of=self._now(),
            same_day_target_date=_same_day_target(req.filed_at) or "",
            status="open",
        )
        self.config.cases[case_ref] = case
        req.status = "under_work"
        self._event(case, "case_opened", note="same_day_target_date %s" % case.same_day_target_date)
        return {"created": True, "case": self._case_head(case)}

    @tool
    def get_case(self, case_ref: str, include_events: Optional[bool] = None) -> dict:
        """Read one case with every entry, finding, disagreement, standing read and version.

        Args:
            case_ref: Case reference returned by open_case.
            include_events: Include the append-only case events; defaults to true.

        Returns the case header, entries in sequence order each with its current catalogue,
        index, registry and locator findings (stale and superseded rows flagged), every earlier
        locator kept readable in locator_history, unverifiable mark and held citation, the
        disagreements, the correction standing in force plus earlier reads, the version list and
        the staff-only source references an issued version must not expose.
        """
        case = self._case(case_ref)
        if case is None:
            return _refusal("case_not_found", "No case exists for that case reference.", "case_ref")
        if include_events is None:
            include_events = True
        elif not isinstance(include_events, bool):
            return _refusal(
                "invalid_include_events", "include_events must be a boolean.", "include_events"
            )
        entries_out = []
        for entry in self._entries_of(case.case_ref):
            findings = self._findings(entry.entry_ref)
            row = self._entry_out(entry)
            for key in ("catalog_finding", "index_finding", "registry_finding", "locator_finding"):
                found = findings[key]
                row[key] = found.model_dump() if found is not None else None
            row["disagreements"] = [
                d.model_dump() for d in self._open_disagreements(entry.entry_ref)
            ]
            row["all_disagreements"] = [
                d.model_dump()
                for d in sorted(self.config.disagreements.values(), key=lambda d: d.disagreement_ref)
                if d.entry_ref == entry.entry_ref
            ]
            row["required_disagreements"] = self._required_disagreements(entry, findings)
            row["locator_history"] = [
                loc.model_dump()
                for loc in sorted(
                    (
                        f
                        for f in self.config.locator_findings.values()
                        if f.entry_ref == entry.entry_ref
                    ),
                    key=lambda f: (f.recorded_at, f.locator_ref),
                )
            ]
            row["identifiers"] = self._identifiers(findings)
            entries_out.append(row)
        standings = [
            s for s in self.config.correction_standings.values() if s.case_ref == case.case_ref
        ]
        standings.sort(key=lambda s: (s.recorded_at, s.standing_ref))
        in_force = standings[-1] if standings else None
        versions = [
            v for v in self.config.versions.values() if v.case_ref == case.case_ref
        ]
        versions.sort(key=lambda v: v.version_number)
        body = {
            "case": self._case_head(case),
            "entries": entries_out,
            "correction_standing": in_force.model_dump() if in_force else None,
            "earlier_standings": [s.model_dump() for s in standings[:-1]],
            "versions": [
                {
                    "version_number": v.version_number,
                    "version_ref": v.version_ref,
                    "status": v.status,
                    "superseded_by_version_number": v.superseded_by_version_number,
                    "request_outcome": v.request_outcome,
                }
                for v in versions
            ],
        }
        if include_events:
            body["events"] = [e.model_dump() for e in case.events]
        return body

    @tool
    def add_case_entry(
        self,
        case_ref: str,
        entry_kind: Literal["work_edition", "published_article", "registered_study", "supporting_passage"],
        claim_excerpt: str,
        question: str,
        needed_output: Literal["identifiers", "corrected_citation", "supporting_section"],
        citation_as_held: Optional[Dict[str, str]] = None,
        sequence: Optional[int] = None,
    ) -> dict:
        """Split the claim into one checkable entry: a question plus held facts and needed output.

        Args:
            case_ref: Case the entry belongs to, from open_case.
            entry_kind: work_edition, published_article, registered_study or supporting_passage;
                fixes the finding set the entry needs before issue.
            claim_excerpt: The part of the reader's claim this entry tests.
            question: The question the entry must answer, ending in a question mark; it must not
                state the conclusion it is meant to test.
            needed_output: identifiers, corrected_citation or supporting_section.
            citation_as_held: Per-entry held citation subset recorded verbatim: author_as_held,
                title_as_held, year_as_held, publisher_as_held, edition_statement_as_held,
                doi_as_held, isbn_as_held, registration_identifier_as_held, passage_as_held.
            sequence: Positive position within the case; defaults to one past the highest.

        Returns the created entry and the recomputed case status. A case whose current version is
        still issued is refused, because a new entry is never folded into an issued version.
        """
        case = self._case(case_ref)
        if case is None:
            return _refusal("case_not_found", "No case exists for that case reference.", "case_ref")
        if case.status == "issued":
            return _refusal(
                "case_issued",
                "Case %s currently carries an issued bibliography version; a new entry is never folded into it."
                % case.case_ref,
                "case_ref",
                "record a fresh finding, standing read, correction or re-location so the case moves to "
                "needs_new_version, then add the entry and issue a replacement version.",
            )
        if entry_kind not in ENTRY_KINDS:
            return _refusal(
                "invalid_entry_kind", "entry_kind must be one of %s." % ", ".join(ENTRY_KINDS), "entry_kind"
            )
        if needed_output not in REQUESTED_OUTPUT_TYPES:
            return _refusal(
                "invalid_needed_output",
                "needed_output must be one of identifiers, corrected_citation, supporting_section.",
                "needed_output",
            )
        if not isinstance(claim_excerpt, str) or not claim_excerpt.strip():
            return _refusal(
                "invalid_claim_excerpt", "claim_excerpt must be a non-empty string.", "claim_excerpt"
            )
        if not isinstance(question, str) or not question.strip():
            return _refusal("invalid_question", "question must be a non-empty string.", "question")
        if _question_states_conclusion(question):
            return _refusal(
                "entry_states_conclusion",
                "An entry records a question ending in a question mark, not the answer it is meant to test.",
                "question",
                "reword as a question, e.g. 'Which year does the held edition carry?'.",
            )
        if citation_as_held is None:
            citation_as_held = {}
        if not isinstance(citation_as_held, dict):
            return _refusal(
                "invalid_citation_as_held",
                "citation_as_held must be an object of the held citation keys.",
                "citation_as_held",
            )
        allowed = set(CitationHeld.model_fields.keys())
        unknown = [k for k in citation_as_held if k not in allowed]
        if unknown:
            return _refusal(
                "unknown_citation_key",
                "citation_as_held keys must come from the held-citation set; unknown: %s."
                % ", ".join(sorted(unknown)),
                "citation_as_held",
            )
        for key, value in citation_as_held.items():
            if value is not None and not isinstance(value, str):
                return _refusal(
                    "invalid_citation_value",
                    "citation_as_held.%s must be a string as the reader holds it." % key,
                    "citation_as_held",
                )
        if sequence is None:
            existing = self._entries_of(case.case_ref)
            seq = max([e.sequence for e in existing], default=0) + 1
        else:
            got = _as_int(sequence)
            if got is None or got < 1:
                return _refusal("invalid_sequence", "sequence must be a positive integer.", "sequence")
            seq = got
        held = CitationHeld(**{k: v for k, v in citation_as_held.items() if v is not None})
        request = self.config.requests.get(case.request_ref)
        merged = request.citation_as_held if request is not None else CitationHeld()
        def have(attr: str) -> bool:
            for source in (held, merged):
                value = getattr(source, attr)
                if isinstance(value, str) and value.strip():
                    return True
            return False
        if entry_kind == "work_edition" and not have("title_as_held"):
            return _refusal(
                "held_facts_incomplete",
                "A work_edition entry needs a held title in the request or entry citation.",
                "citation_as_held",
            )
        if entry_kind == "published_article" and not (have("title_as_held") or have("doi_as_held")):
            return _refusal(
                "held_facts_incomplete",
                "A published_article entry needs a held title or DOI.",
                "citation_as_held",
            )
        if entry_kind == "registered_study" and not (
            have("registration_identifier_as_held") or have("title_as_held")
        ):
            return _refusal(
                "held_facts_incomplete",
                "A registered_study entry needs a held registration identifier or study title.",
                "citation_as_held",
            )
        if entry_kind == "supporting_passage" and not (have("passage_as_held") or have("title_as_held")):
            return _refusal(
                "held_facts_incomplete",
                "A supporting_passage entry needs a held passage or title.",
                "citation_as_held",
            )
        entry_ref = self._alloc("entry_seq", "ENT", taken=self.config.entries)
        entry = CaseEntry(
            entry_ref=entry_ref,
            case_ref=case.case_ref,
            sequence=seq,
            entry_kind=entry_kind,
            claim_excerpt=claim_excerpt,
            question=question,
            citation_as_held=held,
            needed_output=needed_output,
            status="open",
        )
        self.config.entries[entry_ref] = entry
        self._event(case, "entry_added", entry_ref=entry_ref, changed_fields=["entry_kind", "question"])
        if case.current_version_number > 0:
            case.status = "needs_new_version"
            case.pending_reissue = True
        status = self._recompute_case_status(case)
        return {"entry": self._entry_out(entry), "case_status": status}

    @tool
    def correct_case_entry(
        self,
        entry_ref: str,
        reason_code: Literal[
            "held_fact_mistyped", "question_rescoped", "entry_kind_changed", "output_changed", "sequence_changed"
        ],
        question: Optional[str] = None,
        claim_excerpt: Optional[str] = None,
        entry_kind: Optional[
            Literal["work_edition", "published_article", "registered_study", "supporting_passage"]
        ] = None,
        needed_output: Optional[Literal["identifiers", "corrected_citation", "supporting_section"]] = None,
        citation_as_held: Optional[Dict[str, str]] = None,
        sequence: Optional[int] = None,
    ) -> dict:
        """Repair a mis-scoped or mis-keyed entry append-only and stale its existing findings.

        Args:
            entry_ref: Entry to repair, from add_case_entry or get_case.
            reason_code: held_fact_mistyped, question_rescoped, entry_kind_changed, output_changed
                or sequence_changed; recorded with every changed field.
            question: Reworded question ending in a question mark.
            claim_excerpt: Corrected excerpt of the reader's claim.
            entry_kind: Corrected kind; a change makes every existing finding stale.
            needed_output: Corrected output type.
            citation_as_held: Held-citation sub-keys to replace, recorded verbatim; unmentioned
                keys keep their values.
            sequence: Corrected positive position within the case.

        Returns the repaired entry with prior_values and the finding references it flagged stale,
        plus the recomputed case status; an issued case moves to needs_new_version.
        """
        entry = self._entry(entry_ref)
        if entry is None:
            return _refusal(
                "entry_not_found", "No case entry exists for that entry reference.", "entry_ref"
            )
        if entry.status == "withdrawn":
            return _refusal(
                "entry_withdrawn",
                "A withdrawn entry cannot be corrected; create a new entry instead.",
                "entry_ref",
            )
        if reason_code not in ENTRY_REPAIR_REASONS:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be one of %s." % ", ".join(ENTRY_REPAIR_REASONS),
                "reason_code",
            )
        case = self._case_status_of_entry(entry)
        changes: List[tuple] = []
        if question is not None:
            if not isinstance(question, str) or not question.strip():
                return _refusal("invalid_question", "question must be a non-empty string.", "question")
            if _question_states_conclusion(question):
                return _refusal(
                    "entry_states_conclusion",
                    "An entry records a question ending in a question mark, not the answer it is meant to test.",
                    "question",
                )
            if question != entry.question:
                changes.append(("question", entry.question, question))
        if claim_excerpt is not None:
            if not isinstance(claim_excerpt, str) or not claim_excerpt.strip():
                return _refusal(
                    "invalid_claim_excerpt", "claim_excerpt must be a non-empty string.", "claim_excerpt"
                )
            if claim_excerpt != entry.claim_excerpt:
                changes.append(("claim_excerpt", entry.claim_excerpt, claim_excerpt))
        if entry_kind is not None:
            if entry_kind not in ENTRY_KINDS:
                return _refusal(
                    "invalid_entry_kind",
                    "entry_kind must be one of %s." % ", ".join(ENTRY_KINDS),
                    "entry_kind",
                )
            if entry_kind != entry.entry_kind:
                changes.append(("entry_kind", entry.entry_kind, entry_kind))
        if needed_output is not None:
            if needed_output not in REQUESTED_OUTPUT_TYPES:
                return _refusal(
                    "invalid_needed_output",
                    "needed_output must be one of identifiers, corrected_citation, supporting_section.",
                    "needed_output",
                )
            if needed_output != entry.needed_output:
                changes.append(("needed_output", entry.needed_output, needed_output))
        if sequence is not None:
            got = _as_int(sequence)
            if got is None or got < 1:
                return _refusal("invalid_sequence", "sequence must be a positive integer.", "sequence")
            if got != entry.sequence:
                changes.append(("sequence", str(entry.sequence), str(got)))
        if citation_as_held is not None:
            if not isinstance(citation_as_held, dict):
                return _refusal(
                    "invalid_citation_as_held",
                    "citation_as_held must be an object of the held citation keys.",
                    "citation_as_held",
                )
            allowed = set(CitationHeld.model_fields.keys())
            unknown = [k for k in citation_as_held if k not in allowed]
            if unknown:
                return _refusal(
                    "unknown_citation_key",
                    "citation_as_held keys must come from the held-citation set; unknown: %s."
                    % ", ".join(sorted(unknown)),
                    "citation_as_held",
                )
            for key, value in citation_as_held.items():
                if value is not None and not isinstance(value, str):
                    return _refusal(
                        "invalid_citation_value",
                        "citation_as_held.%s must be a string as the reader holds it." % key,
                        "citation_as_held",
                    )
                current = getattr(entry.citation_as_held, key)
                if (value or None) != current:
                    changes.append(("citation_as_held.%s" % key, current, value))
        if not changes:
            return _refusal(
                "no_change_supplied",
                "Supply at least one entry field whose value actually changes.",
                None,
            )
        for field, prior, value in changes:
            entry.prior_values.append(
                PriorValue(
                    field=field,
                    prior_value=str(prior) if prior is not None else None,
                    reason_code=reason_code,
                    corrected_at=self._now(),
                )
            )
        for field, prior, value in changes:
            if field.startswith("citation_as_held."):
                setattr(entry.citation_as_held, field.split(".", 1)[1], value)
            elif field == "sequence":
                entry.sequence = int(value)
            else:
                setattr(entry, field, value)
        flagged: List[str] = []
        for collection in (
            self.config.catalog_findings,
            self.config.index_findings,
            self.config.registry_findings,
            self.config.locator_findings,
        ):
            for finding in collection.values():
                if finding.entry_ref == entry.entry_ref and finding.superseded_by is None:
                    finding.stale_against_entry = True
                    flagged.append(getattr(finding, "finding_ref", None) or finding.locator_ref)
        if entry.status != "unverifiable":
            entry.status = "open"
        if case is not None:
            self._event(
                case,
                "entry_corrected",
                entry_ref=entry.entry_ref,
                reason_code=reason_code,
                changed_fields=[c[0] for c in changes],
                prior_values=["%s=%s" % (c[0], c[1]) for c in changes],
            )
            if case.current_version_number > 0:
                case.status = "needs_new_version"
                case.pending_reissue = True
        status = self._recompute_case_status(case) if case is not None else "open"
        return {
            "entry": self._entry_out(entry),
            "findings_flagged_stale": sorted(f for f in flagged if f),
            "case_status": status,
        }

    @tool
    def withdraw_case_entry(
        self,
        entry_ref: str,
        reason_code: Literal["duplicate_entry", "claim_not_pursued", "wrong_scope"],
        note: Optional[str] = None,
    ) -> dict:
        """Retire a duplicate or abandoned entry so it can never appear in a version.

        Args:
            entry_ref: Entry to retire, from get_case.
            reason_code: duplicate_entry, claim_not_pursued or wrong_scope.
            note: Short plain note recorded with the withdrawal.

        Returns the withdrawn entry (its findings, held citation and prior values stay readable)
        and the recomputed case status; a withdrawn entry is excluded from every later version.
        """
        entry = self._entry(entry_ref)
        if entry is None:
            return _refusal(
                "entry_not_found", "No case entry exists for that entry reference.", "entry_ref"
            )
        if entry.status == "withdrawn":
            return _refusal(
                "entry_already_withdrawn", "That entry is already withdrawn.", "entry_ref"
            )
        if reason_code not in ENTRY_WITHDRAW_REASONS:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be one of %s." % ", ".join(ENTRY_WITHDRAW_REASONS),
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _refusal("invalid_note", "note must be a string when supplied.", "note")
        entry.status = "withdrawn"
        entry.withdraw_reason_code = reason_code
        entry.withdrawn_at = self._now()
        entry.withdraw_note = note
        case = self._case_status_of_entry(entry)
        if case is not None:
            self._event(
                case,
                "entry_withdrawn",
                entry_ref=entry.entry_ref,
                reason_code=reason_code,
                note=note,
            )
            if case.current_version_number > 0:
                case.status = "needs_new_version"
                case.pending_reissue = True
        status = self._recompute_case_status(case) if case is not None else "open"
        return {"entry": self._entry_out(entry), "case_status": status}

    # ==================================================================
    # Findings
    # ==================================================================

    def _finding_entry(self, entry_ref, collection: dict):
        entry = self._entry(entry_ref)
        if entry is None:
            return None, _refusal(
                "entry_not_found", "No case entry exists for that entry reference.", "entry_ref"
            )
        if entry.status == "withdrawn":
            return None, _refusal(
                "entry_withdrawn", "A withdrawn entry accepts no finding; create a new entry instead.", "entry_ref"
            )
        return entry, None

    def _supersede_check(self, collection: dict, entry_ref: str, supersedes, reason_code):
        current = self._current(collection, entry_ref)
        if current is None:
            if supersedes is not None:
                return _refusal(
                    "supersedes_target_missing",
                    "No current finding on this entry matches supersedes_finding_ref.",
                    "supersedes_finding_ref",
                )
            return None
        ref = getattr(current, "finding_ref", None) or getattr(current, "locator_ref", None)
        if supersedes is None:
            return _refusal(
                "current_finding_exists",
                "A current finding %s already answers this entry; supersede it explicitly." % ref,
                "supersedes_finding_ref",
                "pass supersedes_finding_ref=%s with reason_code finding_mis_recorded or source_corrected." % ref,
            )
        if supersedes != ref:
            return _refusal(
                "supersedes_target_mismatch",
                "supersedes_finding_ref must name the current finding %s." % ref,
                "supersedes_finding_ref",
            )
        if reason_code not in FINDING_REASONS:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be one of %s when superseding a finding." % ", ".join(FINDING_REASONS),
                "reason_code",
            )
        return None

    @tool
    def record_catalog_finding(
        self,
        entry_ref: str,
        work_id: str,
        edition_id: str,
        work_title: str,
        publisher: str,
        publisher_place: str,
        edition_publication_date: str,
        publication_date_precision: Literal["year", "month", "day"],
        printed_creator_order: List[Dict[str, str]],
        name_resolutions: List[Dict[str, str]],
        source_reference: str,
        edition_title: Optional[str] = None,
        isbn: Optional[str] = None,
        work_date_of_work: Optional[str] = None,
        supersedes_finding_ref: Optional[str] = None,
        reason_code: Optional[Literal["finding_mis_recorded", "source_corrected"]] = None,
    ) -> dict:
        """Record the TitleIndex answer: work and edition identity, imprint and resolved names.

        Args:
            entry_ref: Entry the catalogue answer belongs to, from get_case.
            work_id: TitleIndex work identifier taken from the source reference.
            edition_id: TitleIndex edition identifier for the edition the library holds.
            work_title: Title of the work as catalogued.
            publisher: Imprint publisher of the edition as catalogued.
            publisher_place: Imprint place of the edition as catalogued.
            edition_publication_date: Edition date shaped to the precision, e.g. 2009, 2009-04, 2009-04-11.
            publication_date_precision: year, month or day; must agree with the date shape.
            printed_creator_order: Creators in printed order as [{family, given, name_as_printed}].
            name_resolutions: One row per held name form: {name_as_held, resolution, person_id,
                matched_variant_form, candidate_person_ids}. An ambiguous row carries at least two
                candidate ids and no person_id.
            source_reference: TitleIndex resolution or citation call reference; staff-only.
            edition_title: Title of this edition; defaults to work_title.
            isbn: ISBN of this edition with a valid check digit; omit when the edition has none.
            work_date_of_work: Date of the work itself, e.g. 2008; omit when the catalogue states none.
            supersedes_finding_ref: finding_ref of the current catalogue answer being replaced.
            reason_code: finding_mis_recorded or source_corrected; required when superseding.

        Returns the recorded finding with its finding_ref, the entry status, the case status and any
        disagreement the desk must now record before the entry can be issued.
        """
        entry, refusal = self._finding_entry(entry_ref, self.config.catalog_findings)
        if refusal is not None:
            return refusal
        for label, value in (("work_id", work_id), ("edition_id", edition_id), ("work_title", work_title),
                             ("publisher", publisher), ("publisher_place", publisher_place),
                             ("source_reference", source_reference)):
            if not isinstance(value, str) or not value.strip():
                return _refusal(
                    "invalid_%s" % label, "%s must be a non-empty string." % label, label
                )
        if publication_date_precision not in PRECISIONS:
            return _refusal(
                "invalid_precision",
                "publication_date_precision must be year, month or day.",
                "publication_date_precision",
            )
        if not _check_date_shape(edition_publication_date, publication_date_precision):
            return _refusal(
                "date_shape_mismatch",
                "edition_publication_date %r does not match %s precision; use YYYY, YYYY-MM or YYYY-MM-DD."
                % (edition_publication_date, publication_date_precision),
                "edition_publication_date",
            )
        year_text = edition_publication_date.split("-")[0]
        if int(year_text) > int(self.config.current_time[:4]):
            return _refusal(
                "edition_date_in_future",
                "edition_publication_date %s is later than the desk clock." % edition_publication_date,
                "edition_publication_date",
            )
        if work_date_of_work is not None and not _check_date_shape(work_date_of_work, "year"):
            return _refusal(
                "invalid_work_date",
                "work_date_of_work must be a four-digit year when supplied.",
                "work_date_of_work",
            )
        if isbn is not None:
            if not _isbn_shape(isbn):
                return _refusal(
                    "identifier_scheme_mismatch",
                    "isbn must be an ISBN-10 or ISBN-13, not a DOI or registration identifier.",
                    "isbn",
                )
            if not _isbn_valid(isbn):
                return _refusal(
                    "isbn_check_digit_invalid",
                    "isbn %s fails its check digit." % isbn,
                    "isbn",
                    "copy the ISBN exactly as TitleIndex reports it.",
                )
        if not isinstance(printed_creator_order, list) or not printed_creator_order:
            return _refusal(
                "invalid_printed_creator_order",
                "printed_creator_order must be a non-empty list of creators.",
                "printed_creator_order",
            )
        creators: List[Creator] = []
        for index, row in enumerate(printed_creator_order):
            if not isinstance(row, dict):
                return _refusal(
                    "invalid_printed_creator_order",
                    "printed_creator_order[%d] must be an object." % index,
                    "printed_creator_order",
                )
            family = row.get("family")
            if not isinstance(family, str) or not family.strip():
                return _refusal(
                    "invalid_printed_creator_order",
                    "printed_creator_order[%d].family must be a non-empty string." % index,
                    "printed_creator_order",
                )
            given = row.get("given")
            name_as_printed = row.get("name_as_printed")
            for label, value in (("given", given), ("name_as_printed", name_as_printed)):
                if value is not None and not isinstance(value, str):
                    return _refusal(
                        "invalid_printed_creator_order",
                        "printed_creator_order[%d].%s must be a string." % (index, label),
                        "printed_creator_order",
                    )
            creators.append(Creator(family=family, given=given, name_as_printed=name_as_printed))
        if not isinstance(name_resolutions, list):
            return _refusal(
                "invalid_name_resolutions",
                "name_resolutions must be a list of resolution rows.",
                "name_resolutions",
            )
        resolutions: List[NameResolution] = []
        for index, row in enumerate(name_resolutions):
            if not isinstance(row, dict):
                return _refusal(
                    "invalid_name_resolutions",
                    "name_resolutions[%d] must be an object." % index,
                    "name_resolutions",
                )
            held = row.get("name_as_held")
            if not isinstance(held, str) or not held.strip():
                return _refusal(
                    "invalid_name_resolutions",
                    "name_resolutions[%d].name_as_held must be a non-empty string." % index,
                    "name_resolutions",
                )
            resolution = row.get("resolution")
            if resolution not in ("resolved", "ambiguous"):
                return _refusal(
                    "invalid_name_resolutions",
                    "name_resolutions[%d].resolution must be resolved or ambiguous." % index,
                    "name_resolutions",
                )
            person_id = row.get("person_id")
            candidates = row.get("candidate_person_ids") or []
            matched = row.get("matched_variant_form")
            if person_id is not None and not isinstance(person_id, str):
                return _refusal(
                    "invalid_name_resolutions",
                    "name_resolutions[%d].person_id must be a string or omitted." % index,
                    "name_resolutions",
                )
            if matched is not None and not isinstance(matched, str):
                return _refusal(
                    "invalid_name_resolutions",
                    "name_resolutions[%d].matched_variant_form must be a string or omitted." % index,
                    "name_resolutions",
                )
            if not isinstance(candidates, list) or any(not isinstance(c, str) for c in candidates):
                return _refusal(
                    "invalid_name_resolutions",
                    "name_resolutions[%d].candidate_person_ids must be a list of strings." % index,
                    "name_resolutions",
                )
            if resolution == "ambiguous":
                if person_id:
                    return _refusal(
                        "ambiguous_name_collapsed",
                        "An ambiguous name resolution must carry at least two candidate_person_ids and no single person_id.",
                        "name_resolutions",
                    )
                if len(set(candidates)) < 2:
                    return _refusal(
                        "ambiguous_name_collapsed",
                        "An ambiguous name resolution must carry at least two candidate_person_ids and no single person_id.",
                        "name_resolutions",
                    )
            else:
                if not person_id:
                    return _refusal(
                        "resolved_name_without_person_id",
                        "A resolved name form must carry the person_id TitleIndex returned.",
                        "name_resolutions",
                    )
            resolutions.append(
                NameResolution(
                    name_as_held=held,
                    resolution=resolution,
                    person_id=person_id or None,
                    matched_variant_form=matched,
                    candidate_person_ids=list(dict.fromkeys(candidates)),
                )
            )
        if reason_code is not None and reason_code not in FINDING_REASONS:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be finding_mis_recorded or source_corrected when supplied.",
                "reason_code",
            )
        bad = self._supersede_check(self.config.catalog_findings, entry.entry_ref, supersedes_finding_ref, reason_code)
        if bad is not None:
            return bad
        case = self._case_status_of_entry(entry)
        prior = self._current(self.config.catalog_findings, entry.entry_ref)
        finding_ref = self._alloc("catalog_finding_seq", "TIX", taken=self.config.catalog_findings)
        finding = CatalogFinding(
            finding_ref=finding_ref,
            entry_ref=entry.entry_ref,
            work_id=work_id,
            edition_id=edition_id,
            work_title=work_title,
            edition_title=edition_title if edition_title else work_title,
            publisher=publisher,
            publisher_place=publisher_place,
            isbn=isbn,
            work_date_of_work=work_date_of_work,
            edition_publication_date=edition_publication_date,
            publication_date_precision=publication_date_precision,
            printed_creator_order=creators,
            name_resolutions=resolutions,
            source_reference=source_reference,
            recorded_at=self._now(),
            supersedes_finding_ref=supersedes_finding_ref,
            reason_code=reason_code,
        )
        self.config.catalog_findings[finding_ref] = finding
        if prior is not None:
            prior.superseded_by = finding_ref
        if entry.status == "unverifiable":
            entry.unverifiable_cleared_at = self._now()
            entry.status = "open"
        if case is not None:
            self._event(case, "catalog_finding_recorded", entry_ref=entry.entry_ref,
                        reason_code=reason_code)
            self._mark_dirty(case, "catalog_finding_recorded")
        status = self._recompute_case_status(case) if case is not None else "open"
        findings = self._findings(entry.entry_ref)
        return {
            "finding": finding.model_dump(),
            "entry_status": entry.status,
            "case_status": status,
            "disagreements_required": self._required_disagreements(entry, findings),
        }

    @tool
    def record_index_finding(
        self,
        entry_ref: str,
        doi: str,
        title: str,
        venue_title: str,
        publisher: str,
        publication_dates: List[Dict[str, Union[str, int, List[int]]]],
        author_order: List[Dict[str, Union[str, int]]],
        overall_standing: str,
        index_currency_as_of: str,
        source_reference: str,
        volume: Optional[str] = None,
        issue: Optional[str] = None,
        page_range: Optional[str] = None,
        version_relation: Optional[Dict[str, str]] = None,
        index_check_ref: Optional[str] = None,
        supersedes_finding_ref: Optional[str] = None,
        reason_code: Optional[Literal["finding_mis_recorded", "source_corrected"]] = None,
    ) -> dict:
        """Record the ScholarIndex answer: DOI, venue, typed dates, author order and version relation.

        Args:
            entry_ref: Entry the published-record answer belongs to.
            doi: DOI as registered, prefix 10.; never an ISBN or a registration identifier.
            title: Article title as indexed.
            venue_title: Container title (journal or proceedings) as indexed.
            publisher: Publisher as indexed.
            publication_dates: Typed dates [{date_type, date_parts, precision}] with at least one
                issued row; date_type is published-online, published-print or issued.
            author_order: Published author order [{position, sequence, family, given, orcid,
                name_as_published}].
            overall_standing: Standing ScholarIndex reports, e.g. active or updated.
            index_currency_as_of: Instant ScholarIndex states its index was current at.
            source_reference: ScholarIndex call reference; staff-only.
            volume: Volume as indexed, kept as text.
            issue: Issue as indexed.
            page_range: Printed page range, e.g. 101-118.
            version_relation: {related_doi, relation_type, asserted_by}; omit when there is none.
            index_check_ref: ScholarIndex edition-comparison check reference.
            supersedes_finding_ref: finding_ref of the current index answer being replaced.
            reason_code: finding_mis_recorded or source_corrected; required when superseding.

        Returns the recorded finding, the entry and case status and any publication-year or
        author-order disagreement the desk must record before issue.
        """
        entry, refusal = self._finding_entry(entry_ref, self.config.index_findings)
        if refusal is not None:
            return refusal
        if not isinstance(doi, str) or not _DOI_RE.match(doi.strip()):
            return _refusal(
                "identifier_scheme_mismatch",
                "doi must be a DOI beginning 10.; a registration identifier or ISBN belongs in its own scheme.",
                "doi",
            )
        for label, value in (("title", title), ("venue_title", venue_title), ("publisher", publisher),
                             ("overall_standing", overall_standing), ("source_reference", source_reference)):
            if not isinstance(value, str) or not value.strip():
                return _refusal("invalid_%s" % label, "%s must be a non-empty string." % label, label)
        for label, value in (("volume", volume), ("issue", issue), ("page_range", page_range)):
            if value is not None and not isinstance(value, str):
                return _refusal("invalid_%s" % label, "%s must be a string when supplied." % label, label)
        if not _valid_instant(index_currency_as_of):
            return _refusal(
                "invalid_index_currency_as_of",
                "index_currency_as_of must be an ISO 8601 instant with an offset.",
                "index_currency_as_of",
            )
        if _parse_instant(index_currency_as_of) > _parse_instant(self.config.current_time):
            return _refusal(
                "index_currency_in_future",
                "index_currency_as_of is later than the desk clock.",
                "index_currency_as_of",
            )
        if not isinstance(publication_dates, list) or not publication_dates:
            return _refusal(
                "invalid_publication_dates",
                "publication_dates must be a non-empty list of typed dates.",
                "publication_dates",
            )
        typed: List[TypedDate] = []
        for index, row in enumerate(publication_dates):
            if not isinstance(row, dict):
                return _refusal(
                    "invalid_publication_dates",
                    "publication_dates[%d] must be an object." % index,
                    "publication_dates",
                )
            date_type = row.get("date_type")
            precision = row.get("precision")
            parts = row.get("date_parts")
            if date_type not in DATE_TYPES:
                return _refusal(
                    "invalid_publication_dates",
                    "publication_dates[%d].date_type must be published-online, published-print or issued." % index,
                    "publication_dates",
                )
            if precision not in PRECISIONS:
                return _refusal(
                    "invalid_publication_dates",
                    "publication_dates[%d].precision must be year, month or day." % index,
                    "publication_dates",
                )
            if not isinstance(parts, list) or not parts or any(
                isinstance(p, bool) or not isinstance(p, int) for p in parts
            ):
                return _refusal(
                    "invalid_publication_dates",
                    "publication_dates[%d].date_parts must be a list of integers." % index,
                    "publication_dates",
                )
            need = {"year": 1, "month": 2, "day": 3}[precision]
            if len(parts) != need:
                return _refusal(
                    "date_shape_mismatch",
                    "publication_dates[%d].date_parts has %d parts but %s precision needs %d."
                    % (index, len(parts), precision, need),
                    "publication_dates",
                )
            text = "%04d-%02d-%02d" % tuple(parts + [1] * (3 - len(parts)))
            if precision != "year":
                if not (1 <= parts[1] <= 12):
                    return _refusal(
                        "date_shape_mismatch",
                        "publication_dates[%d] month must be 1-12." % index,
                        "publication_dates",
                    )
            if precision == "day":
                if _parse_date(text) != text:
                    return _refusal(
                        "date_shape_mismatch",
                        "publication_dates[%d] is not a real calendar day." % index,
                        "publication_dates",
                    )
            typed.append(TypedDate(date_type=date_type, date_parts=list(parts), precision=precision))
        if not any(d.date_type == "issued" for d in typed):
            return _refusal(
                "issued_date_missing",
                "publication_dates must carry an issued row; published-online and published-print are separate.",
                "publication_dates",
            )
        if not isinstance(author_order, list) or not author_order:
            return _refusal(
                "invalid_author_order", "author_order must be a non-empty list of authors.", "author_order"
            )
        authors: List[AuthorOrderRow] = []
        for index, row in enumerate(author_order):
            if not isinstance(row, dict):
                return _refusal(
                    "invalid_author_order", "author_order[%d] must be an object." % index, "author_order"
                )
            position = row.get("position")
            sequence = row.get("sequence")
            family = row.get("family")
            if isinstance(position, bool) or not isinstance(position, int) or position != index + 1:
                return _refusal(
                    "invalid_author_order",
                    "author_order positions must be a contiguous 1..n starting at 1; row %d is out of order."
                    % index,
                    "author_order",
                )
            expected = "first" if index == 0 else "additional"
            if sequence != expected:
                return _refusal(
                    "invalid_author_order",
                    "author_order[%d].sequence must be %r: one first then additional rows."
                    % (index, expected),
                    "author_order",
                )
            if not isinstance(family, str) or not family.strip():
                return _refusal(
                    "invalid_author_order",
                    "author_order[%d].family must be a non-empty string." % index,
                    "author_order",
                )
            for label in ("given", "orcid", "name_as_published"):
                value = row.get(label)
                if value is not None and not isinstance(value, str):
                    return _refusal(
                        "invalid_author_order",
                        "author_order[%d].%s must be a string or omitted." % (index, label),
                        "author_order",
                    )
            authors.append(
                AuthorOrderRow(
                    position=position,
                    sequence=sequence,
                    family=family,
                    given=row.get("given"),
                    orcid=row.get("orcid"),
                    name_as_published=row.get("name_as_published"),
                )
            )
        relation = None
        if version_relation is not None:
            if not isinstance(version_relation, dict):
                return _refusal(
                    "invalid_version_relation",
                    "version_relation must be an object {related_doi, relation_type, asserted_by}.",
                    "version_relation",
                )
            related = version_relation.get("related_doi")
            relation_type = version_relation.get("relation_type")
            if not isinstance(related, str) or not _DOI_RE.match(related.strip()):
                return _refusal(
                    "version_relation_target_missing",
                    "version_relation.related_doi must be the related DOI beginning 10.",
                    "version_relation",
                )
            if not isinstance(relation_type, str) or not relation_type.strip():
                return _refusal(
                    "invalid_version_relation",
                    "version_relation.relation_type must be a non-empty string, e.g. is-preprint-of.",
                    "version_relation",
                )
            asserted = version_relation.get("asserted_by")
            if asserted is not None and not isinstance(asserted, str):
                return _refusal(
                    "invalid_version_relation",
                    "version_relation.asserted_by must be a string or omitted.",
                    "version_relation",
                )
            relation = VersionRelation(
                related_doi=related, relation_type=relation_type, asserted_by=asserted
            )
        if index_check_ref is not None and not isinstance(index_check_ref, str):
            return _refusal(
                "invalid_index_check_ref", "index_check_ref must be a string or omitted.", "index_check_ref"
            )
        if reason_code is not None and reason_code not in FINDING_REASONS:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be finding_mis_recorded or source_corrected when supplied.",
                "reason_code",
            )
        bad = self._supersede_check(self.config.index_findings, entry.entry_ref, supersedes_finding_ref, reason_code)
        if bad is not None:
            return bad
        case = self._case_status_of_entry(entry)
        prior = self._current(self.config.index_findings, entry.entry_ref)
        finding_ref = self._alloc("index_finding_seq", "SIX", taken=self.config.index_findings)
        finding = IndexFinding(
            finding_ref=finding_ref,
            entry_ref=entry.entry_ref,
            doi=doi,
            title=title,
            venue_title=venue_title,
            publisher=publisher,
            volume=volume,
            issue=issue,
            page_range=page_range,
            publication_dates=typed,
            author_order=authors,
            version_relation=relation,
            index_check_ref=index_check_ref,
            overall_standing=overall_standing,
            index_currency_as_of=index_currency_as_of,
            source_reference=source_reference,
            recorded_at=self._now(),
            supersedes_finding_ref=supersedes_finding_ref,
            reason_code=reason_code,
        )
        self.config.index_findings[finding_ref] = finding
        if prior is not None:
            prior.superseded_by = finding_ref
        if entry.status == "unverifiable":
            entry.unverifiable_cleared_at = self._now()
            entry.status = "open"
        if case is not None:
            self._event(case, "index_finding_recorded", entry_ref=entry.entry_ref, reason_code=reason_code)
            self._mark_dirty(case, "index_finding_recorded")
        status = self._recompute_case_status(case) if case is not None else "open"
        findings = self._findings(entry.entry_ref)
        return {
            "finding": finding.model_dump(),
            "entry_status": entry.status,
            "case_status": status,
            "disagreements_required": self._required_disagreements(entry, findings),
        }

    @tool
    def record_registry_finding(
        self,
        entry_ref: str,
        registration_identifier: str,
        registration_date: str,
        registration_date_basis: str,
        sponsor_name: str,
        sponsor_class: str,
        protocol_version: str,
        protocol_effective_date: str,
        results_standing: Literal["none", "current", "superseded", "withdrawn"],
        overall_status: str,
        status_verified_date: str,
        source_reference: str,
        results_posting_version: Optional[str] = None,
        superseded_by_registration_identifier: Optional[str] = None,
        supersedes_finding_ref: Optional[str] = None,
        reason_code: Optional[Literal["finding_mis_recorded", "source_corrected"]] = None,
    ) -> dict:
        """Record the StudyRegistry answer: registration identifier, sponsor, protocol and results standing.

        Args:
            entry_ref: Entry the registry answer belongs to.
            registration_identifier: NCT followed by 8 digits, e.g. NCT01234567; never a DOI or ISBN.
            registration_date: First-posted registration date YYYY-MM-DD, distinct from the last update date.
            registration_date_basis: Basis the registry gives, e.g. first_posted_actual.
            sponsor_name: Lead sponsor name as registered.
            sponsor_class: Lead sponsor class as registered, e.g. OTHER, INDUSTRY, NIH.
            protocol_version: Registry-local protocol version in force, e.g. v3.
            protocol_effective_date: Date that protocol version became effective, YYYY-MM-DD.
            results_standing: none, current, superseded or withdrawn; superseded needs a target.
            overall_status: Registry overall status enum as reported, e.g. COMPLETED.
            status_verified_date: Date the registry states its record was verified, e.g. 2026-03.
            source_reference: StudyRegistry call reference; staff-only.
            results_posting_version: Version label of the results posting in force; omit when none.
            superseded_by_registration_identifier: Registry identifier superseding this record's
                results; required when results_standing is superseded.
            supersedes_finding_ref: finding_ref of the current registry answer being replaced.
            reason_code: finding_mis_recorded or source_corrected; required when superseding.

        Returns the recorded finding, the entry and case status and any sponsor or date divergence
        from the held citation that the desk must record as a disagreement.
        """
        entry, refusal = self._finding_entry(entry_ref, self.config.registry_findings)
        if refusal is not None:
            return refusal
        if not isinstance(registration_identifier, str) or not _NCT_RE.match(registration_identifier.strip()):
            return _refusal(
                "identifier_scheme_mismatch",
                "registration_identifier must be NCT followed by 8 digits; a DOI or ISBN belongs in its own scheme.",
                "registration_identifier",
            )
        for label, value in (("sponsor_name", sponsor_name), ("sponsor_class", sponsor_class),
                             ("protocol_version", protocol_version), ("source_reference", source_reference),
                             ("registration_date_basis", registration_date_basis)):
            if not isinstance(value, str) or not value.strip():
                return _refusal("invalid_%s" % label, "%s must be a non-empty string." % label, label)
        if registration_date_basis not in DATE_BASES:
            return _refusal(
                "invalid_registration_date_basis",
                "registration_date_basis must be one of %s." % ", ".join(DATE_BASES),
                "registration_date_basis",
            )
        if _parse_date(registration_date) != registration_date:
            return _refusal(
                "invalid_registration_date",
                "registration_date must be a real calendar date written YYYY-MM-DD.",
                "registration_date",
            )
        if _parse_date(protocol_effective_date) != protocol_effective_date:
            return _refusal(
                "invalid_protocol_effective_date",
                "protocol_effective_date must be a real calendar date written YYYY-MM-DD.",
                "protocol_effective_date",
            )
        if protocol_effective_date < registration_date:
            return _refusal(
                "protocol_date_before_registration",
                "protocol_effective_date %s precedes registration_date %s."
                % (protocol_effective_date, registration_date),
                "protocol_effective_date",
            )
        if protocol_effective_date > self.config.current_time[:10]:
            return _refusal(
                "protocol_date_in_future",
                "protocol_effective_date %s is later than the desk clock." % protocol_effective_date,
                "protocol_effective_date",
            )
        if results_standing not in RESULTS_STANDINGS:
            return _refusal(
                "invalid_results_standing",
                "results_standing must be one of %s." % ", ".join(RESULTS_STANDINGS),
                "results_standing",
            )
        if results_standing == "superseded":
            if not isinstance(superseded_by_registration_identifier, str) or not _NCT_RE.match(
                superseded_by_registration_identifier.strip()
            ):
                return _refusal(
                    "supersession_target_missing",
                    "results_standing superseded requires superseded_by_registration_identifier in NCT form.",
                    "superseded_by_registration_identifier",
                )
            if superseded_by_registration_identifier == registration_identifier:
                return _refusal(
                    "supersession_target_self",
                    "superseded_by_registration_identifier must differ from the registration identifier.",
                    "superseded_by_registration_identifier",
                )
        elif superseded_by_registration_identifier is not None:
            return _refusal(
                "supersession_target_unexpected",
                "superseded_by_registration_identifier applies only when results_standing is superseded.",
                "superseded_by_registration_identifier",
            )
        if results_posting_version is not None and not isinstance(results_posting_version, str):
            return _refusal(
                "invalid_results_posting_version",
                "results_posting_version must be a string or omitted.",
                "results_posting_version",
            )
        if results_standing in ("current", "superseded") and not results_posting_version:
            return _refusal(
                "results_posting_version_missing",
                "A %s results standing needs the version label of the posting in force." % results_standing,
                "results_posting_version",
            )
        if overall_status not in OVERALL_STATUSES:
            return _refusal(
                "invalid_overall_status",
                "overall_status must be one of %s." % ", ".join(OVERALL_STATUSES),
                "overall_status",
            )
        if not isinstance(status_verified_date, str) or not re.match(r"^\d{4}-\d{2}$", status_verified_date):
            return _refusal(
                "invalid_status_verified_date",
                "status_verified_date must be YYYY-MM as the registry states it.",
                "status_verified_date",
            )
        if reason_code is not None and reason_code not in FINDING_REASONS:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be finding_mis_recorded or source_corrected when supplied.",
                "reason_code",
            )
        bad = self._supersede_check(
            self.config.registry_findings, entry.entry_ref, supersedes_finding_ref, reason_code
        )
        if bad is not None:
            return bad
        case = self._case_status_of_entry(entry)
        prior = self._current(self.config.registry_findings, entry.entry_ref)
        finding_ref = self._alloc("registry_finding_seq", "SRX", taken=self.config.registry_findings)
        finding = RegistryFinding(
            finding_ref=finding_ref,
            entry_ref=entry.entry_ref,
            registration_identifier=registration_identifier,
            registration_date=registration_date,
            registration_date_basis=registration_date_basis,
            sponsor_name=sponsor_name,
            sponsor_class=sponsor_class,
            protocol_version=protocol_version,
            protocol_effective_date=protocol_effective_date,
            results_standing=results_standing,
            results_posting_version=results_posting_version,
            superseded_by_registration_identifier=superseded_by_registration_identifier,
            overall_status=overall_status,
            status_verified_date=status_verified_date,
            source_reference=source_reference,
            recorded_at=self._now(),
            supersedes_finding_ref=supersedes_finding_ref,
            reason_code=reason_code,
        )
        self.config.registry_findings[finding_ref] = finding
        if prior is not None:
            prior.superseded_by = finding_ref
        if entry.status == "unverifiable":
            entry.unverifiable_cleared_at = self._now()
            entry.status = "open"
        if case is not None:
            self._event(case, "registry_finding_recorded", entry_ref=entry.entry_ref, reason_code=reason_code)
            self._mark_dirty(case, "registry_finding_recorded")
        status = self._recompute_case_status(case) if case is not None else "open"
        required = []
        held = entry.citation_as_held
        if held.publisher_as_held and held.publisher_as_held.strip() != sponsor_name:
            required.append(
                {
                    "field_code": "publisher",
                    "reason": "the held citation names %r as publisher; the registry names the sponsor %r"
                    % (held.publisher_as_held, sponsor_name),
                }
            )
        return {
            "finding": finding.model_dump(),
            "entry_status": entry.status,
            "case_status": status,
            "disagreements_required": required,
        }

    @tool
    def record_locator_finding(
        self,
        entry_ref: str,
        locator_ref: str,
        deposit_ref: str,
        version_number: int,
        checksum: str,
        locator_type: Literal["pdf_page", "section_anchor", "latex_line_range"],
        target: Dict[str, Union[str, int]],
        target_label: str,
        effective_status: Literal["resolving", "needs_revalidation", "void"],
        status_reason: Optional[str] = None,
        replaces_locator_ref: Optional[str] = None,
    ) -> dict:
        """Record the FullTextShelf locator binding a held passage to one file version and checksum.

        Args:
            entry_ref: Entry the locator supports.
            locator_ref: FullTextShelf locator reference, printed in the issued entry.
            deposit_ref: FullTextShelf deposit reference the file version belongs to.
            version_number: File version the locator is bound to, 1 or greater.
            checksum: SHA-256 of that exact file version: 64 lowercase hex characters.
            locator_type: pdf_page, section_anchor or latex_line_range; fixes the target keys.
            target: {page} for pdf_page, {anchor_id} for section_anchor,
                {file_path, start_line, end_line} for latex_line_range.
            target_label: Human descriptor printed in the bibliography, e.g. p. 214 of version 2.
            effective_status: resolving, needs_revalidation or void; only resolving is citable.
            status_reason: Why the locator is not resolving; required for non-resolving statuses.
            replaces_locator_ref: Earlier locator this one replaces after re-location.

        Returns the recorded locator, the entry and case status; a non-resolving locator leaves the
        entry uncitable and moves an issued case to needs_new_version.
        """
        entry, refusal = self._finding_entry(entry_ref, self.config.locator_findings)
        if refusal is not None:
            return refusal
        ref = _clean(locator_ref)
        if ref is None:
            return _refusal("invalid_locator_ref", "locator_ref must be a non-empty string.", "locator_ref")
        if ref in self.config.locator_findings:
            return _refusal(
                "locator_ref_in_use",
                "locator_ref %s is already recorded; a replacement locator carries its own reference." % ref,
                "locator_ref",
            )
        if _clean(deposit_ref) is None:
            return _refusal("invalid_deposit_ref", "deposit_ref must be a non-empty string.", "deposit_ref")
        got = _as_int(version_number)
        if got is None or got < 1:
            return _refusal(
                "invalid_version_number", "version_number must be an integer of 1 or more.", "version_number"
            )
        if not isinstance(checksum, str) or not _SHA_RE.match(checksum):
            return _refusal(
                "invalid_checksum",
                "checksum must be the file version's SHA-256 as 64 lowercase hex characters.",
                "checksum",
            )
        if locator_type not in LOCATOR_TYPES:
            return _refusal(
                "invalid_locator_type",
                "locator_type must be one of %s." % ", ".join(LOCATOR_TYPES),
                "locator_type",
            )
        if not isinstance(target, dict):
            return _refusal("locator_target_mismatch", "target must be an object.", "target")
        needed = {
            "pdf_page": {"page"},
            "section_anchor": {"anchor_id"},
            "latex_line_range": {"file_path", "start_line", "end_line"},
        }[locator_type]
        if set(target.keys()) != needed:
            return _refusal(
                "locator_target_mismatch",
                "target keys must match locator_type %s: expected %s."
                % (locator_type, ", ".join(sorted(needed))),
                "target",
            )
        page = anchor = path = start = end = None
        if locator_type == "pdf_page":
            page = _as_int(target.get("page"))
            if page is None or page < 1:
                return _refusal(
                    "locator_target_mismatch",
                    "target.page must be a positive integer PDF page.",
                    "target",
                )
        elif locator_type == "section_anchor":
            anchor = _clean(target.get("anchor_id"))
            if anchor is None:
                return _refusal(
                    "locator_target_mismatch", "target.anchor_id must be a non-empty string.", "target"
                )
        else:
            path = _clean(target.get("file_path"))
            start = _as_int(target.get("start_line"))
            end = _as_int(target.get("end_line"))
            if path is None or start is None or end is None or start < 1 or end < start:
                return _refusal(
                    "locator_target_mismatch",
                    "target needs file_path, start_line >= 1 and end_line >= start_line.",
                    "target",
                )
        if _clean(target_label) is None:
            return _refusal(
                "invalid_target_label", "target_label must be a non-empty descriptor.", "target_label"
            )
        if effective_status not in LOCATOR_STATUSES:
            return _refusal(
                "invalid_effective_status",
                "effective_status must be one of %s." % ", ".join(LOCATOR_STATUSES),
                "effective_status",
            )
        if effective_status != "resolving" and _clean(status_reason) is None:
            return _refusal(
                "status_reason_missing",
                "A locator recorded %s needs status_reason saying why it does not resolve." % effective_status,
                "status_reason",
            )
        previous = None
        if replaces_locator_ref is not None:
            if not isinstance(replaces_locator_ref, str):
                return _refusal(
                    "replaces_target_missing",
                    "replaces_locator_ref must be a locator reference.",
                    "replaces_locator_ref",
                )
            if replaces_locator_ref == ref:
                return _refusal(
                    "locator_replaces_itself", "A locator cannot replace itself.", "replaces_locator_ref"
                )
            previous = self.config.locator_findings.get(replaces_locator_ref)
            if previous is None:
                return _refusal(
                    "replaces_target_missing",
                    "replaces_locator_ref names no recorded locator.",
                    "replaces_locator_ref",
                )
            if previous.entry_ref != entry.entry_ref:
                return _refusal(
                    "replaces_target_mismatch",
                    "replaces_locator_ref %s belongs to entry %s."
                    % (replaces_locator_ref, previous.entry_ref),
                    "replaces_locator_ref",
                )
        case = self._case_status_of_entry(entry)
        prior_current = self._current_locator(entry.entry_ref)
        finding = LocatorFinding(
            locator_ref=ref,
            entry_ref=entry.entry_ref,
            deposit_ref=deposit_ref,
            version_number=got,
            checksum=checksum,
            locator_type=locator_type,
            target=LocatorTarget(
                page=page, anchor_id=anchor, file_path=path, start_line=start, end_line=end
            ),
            target_label=target_label,
            effective_status=effective_status,
            status_reason=status_reason,
            replaces_locator_ref=replaces_locator_ref,
            recorded_at=self._now(),
        )
        self.config.locator_findings[ref] = finding
        for prior_row in (previous, prior_current):
            if prior_row is None or prior_row.locator_ref == ref:
                continue
            if prior_row.replaced_by_locator_ref is None:
                prior_row.replaced_by_locator_ref = ref
            if prior_row.superseded_by is None:
                prior_row.superseded_by = ref
        if effective_status != "resolving" and entry.status == "verified":
            entry.status = "open"
        if case is not None:
            self._event(case, "locator_finding_recorded", entry_ref=entry.entry_ref,
                        note=effective_status)
            self._mark_dirty(case, "locator_finding_recorded")
        status = self._recompute_case_status(case) if case is not None else "open"
        return {
            "finding": finding.model_dump(),
            "entry_status": entry.status,
            "case_status": status,
            "citable": effective_status == "resolving",
        }

    # ==================================================================
    # Correction standing, disagreements and unverifiable marks
    # ==================================================================

    def _held_value(self, entry: CaseEntry, attr: str) -> Optional[str]:
        value = getattr(entry.citation_as_held, attr)
        if isinstance(value, str) and value.strip():
            return value
        case = self._case_status_of_entry(entry)
        if case is not None:
            request = self.config.requests.get(case.request_ref)
            if request is not None:
                other = getattr(request.citation_as_held, attr)
                if isinstance(other, str) and other.strip():
                    return other
        return None

    def _case_identifiers(self, case: EvidenceCase) -> Dict[tuple, List[str]]:
        found: Dict[tuple, List[str]] = {}
        for entry in self._entries_of(case.case_ref):
            for row in self._identifiers(self._findings(entry.entry_ref)):
                key = (row["scheme"], row["value"])
                refs = found.setdefault(key, [])
                if entry.entry_ref not in refs:
                    refs.append(entry.entry_ref)
        return found

    @tool
    def record_correction_standing(
        self,
        case_ref: str,
        as_of: str,
        watch_currency_as_of: str,
        entries: List[Dict[str, Union[str, int]]],
        source_reference: str,
    ) -> dict:
        """Record the ErrataDesk standing read for the identifiers the case has collected.

        Args:
            case_ref: Case the standing read belongs to.
            as_of: Instant ErrataDesk states the standing as of; not after the desk clock and not
                before the request's filed_at.
            watch_currency_as_of: Instant ErrataDesk's watch list was current at; not later than as_of.
            entries: One row per identifier: {identifier_id, scheme (doi|isbn|registration), value,
                owning_desk, standing_code, controlling_notice_ref, notice_type, notice_date,
                effective_date, effective_date_basis, corrected_facts, superseded_by_value}.
            source_reference: ErrataDesk standing call reference; staff-only.

        Returns the new read in force with its standing_ref, the affected entry references and the
        case status. Earlier reads stay readable and a read later than an issued version's
        verification moves the case to needs_new_version.
        """
        case = self._case(case_ref)
        if case is None:
            return _refusal("case_not_found", "No case exists for that case reference.", "case_ref")
        request = self.config.requests.get(case.request_ref)
        if _clean(source_reference) is None:
            return _refusal(
                "invalid_source_reference", "source_reference must be a non-empty string.", "source_reference"
            )
        if not _valid_instant(as_of):
            return _refusal(
                "invalid_as_of", "as_of must be an ISO 8601 instant with an offset.", "as_of"
            )
        if _parse_instant(as_of) > _parse_instant(self.config.current_time):
            return _refusal(
                "as_of_in_future",
                "as_of %s is later than the desk clock %s." % (as_of, self.config.current_time),
                "as_of",
                "ask ErrataDesk for the standing as of an instant the desk has already reached.",
            )
        if request is not None and _parse_instant(as_of) < _parse_instant(request.filed_at):
            return _refusal(
                "as_of_before_filing",
                "as_of %s precedes the request's filed_at %s." % (as_of, request.filed_at),
                "as_of",
            )
        if not _valid_instant(watch_currency_as_of):
            return _refusal(
                "invalid_watch_currency_as_of",
                "watch_currency_as_of must be an ISO 8601 instant with an offset.",
                "watch_currency_as_of",
            )
        if _parse_instant(watch_currency_as_of) > _parse_instant(as_of):
            return _refusal(
                "watch_currency_after_as_of",
                "watch_currency_as_of %s is later than as_of %s." % (watch_currency_as_of, as_of),
                "watch_currency_as_of",
            )
        if not isinstance(entries, list) or not entries:
            return _refusal(
                "invalid_entries", "entries must be a non-empty list of standing rows.", "entries"
            )
        known = self._case_identifiers(case)
        as_of_day = "%04d-%02d-%02d" % (_local_day_and_minutes(as_of)[0])
        rows: List[StandingRow] = []
        seen: List[tuple] = []
        affected: List[str] = []
        for index, row in enumerate(entries):
            if not isinstance(row, dict):
                return _refusal(
                    "invalid_entries", "entries[%d] must be an object." % index, "entries"
                )
            identifier_id = row.get("identifier_id")
            scheme = row.get("scheme")
            value = row.get("value")
            owning_desk = row.get("owning_desk")
            code = row.get("standing_code")
            if not isinstance(identifier_id, str) or not identifier_id.strip():
                return _refusal(
                    "invalid_entries", "entries[%d].identifier_id must be a non-empty string." % index,
                    "entries",
                )
            if scheme not in SCHEMES:
                return _refusal(
                    "invalid_entries",
                    "entries[%d].scheme must be doi, isbn or registration." % index,
                    "entries",
                )
            if not isinstance(value, str) or not value.strip():
                return _refusal(
                    "invalid_entries", "entries[%d].value must be a non-empty string." % index, "entries"
                )
            if (scheme, value) not in known:
                return _refusal(
                    "standing_scheme_mismatch",
                    "entries[%d]: no current finding on case %s records a %s identifier %r."
                    % (index, case.case_ref, scheme, value),
                    "entries",
                    "read the identifier values from get_case before recording the standing read.",
                )
            expected_desk = {
                "doi": "scholar_index", "isbn": "title_index", "registration": "study_registry"
            }[scheme]
            if owning_desk is None:
                owning_desk = expected_desk
            if owning_desk != expected_desk:
                return _refusal(
                    "identifier_scheme_mismatch",
                    "entries[%d].owning_desk must be %s for a %s identifier." % (index, expected_desk, scheme),
                    "entries",
                )
            if code not in STANDING_CODES:
                return _refusal(
                    "invalid_standing_code",
                    "entries[%d].standing_code must be one of %s." % (index, ", ".join(STANDING_CODES)),
                    "entries",
                )
            notice_ref = row.get("controlling_notice_ref")
            notice_type = row.get("notice_type")
            notice_date = row.get("notice_date")
            effective_date = row.get("effective_date")
            basis = row.get("effective_date_basis")
            if code != "no_notice":
                if not isinstance(notice_ref, str) or not notice_ref.strip():
                    return _refusal(
                        "controlling_notice_missing",
                        "entries[%d] with standing_code %s needs controlling_notice_ref." % (index, code),
                        "entries",
                    )
                if not isinstance(notice_type, str) or not notice_type.strip():
                    return _refusal(
                        "controlling_notice_missing",
                        "entries[%d] needs notice_type, e.g. correction, retraction or expression_of_concern."
                        % index,
                        "entries",
                    )
                if _parse_date(notice_date or "") != notice_date:
                    return _refusal(
                        "invalid_notice_date",
                        "entries[%d].notice_date must be a real calendar date YYYY-MM-DD." % index,
                        "entries",
                    )
                if _parse_date(effective_date or "") != effective_date:
                    return _refusal(
                        "invalid_effective_date",
                        "entries[%d].effective_date must be a real calendar date YYYY-MM-DD." % index,
                        "entries",
                    )
                if effective_date > as_of_day:
                    return _refusal(
                        "effective_date_after_as_of",
                        "entries[%d].effective_date %s is later than the read's as_of."
                        % (index, effective_date),
                        "entries",
                    )
                if basis is not None and not isinstance(basis, str):
                    return _refusal(
                        "invalid_entries", "entries[%d].effective_date_basis must be a string." % index,
                        "entries",
                    )
            facts = row.get("corrected_facts") or {}
            if not isinstance(facts, dict) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in facts.items()
            ):
                return _refusal(
                    "invalid_entries",
                    "entries[%d].corrected_facts must be an object of string field to corrected value."
                    % index,
                    "entries",
                )
            superseded_value = row.get("superseded_by_value")
            if superseded_value is not None and not isinstance(superseded_value, str):
                return _refusal(
                    "invalid_entries",
                    "entries[%d].superseded_by_value must be a string or omitted." % index,
                    "entries",
                )
            if (scheme, value) in seen:
                return _refusal(
                    "duplicate_identifier_row",
                    "entries[%d] repeats the %s identifier %r already listed in this read." % (index, scheme, value),
                    "entries",
                )
            seen.append((scheme, value))
            for ref in known[(scheme, value)]:
                if ref not in affected:
                    affected.append(ref)
            rows.append(
                StandingRow(
                    identifier_id=identifier_id,
                    scheme=scheme,
                    value=value,
                    owning_desk=owning_desk,
                    standing_code=code,
                    controlling_notice_ref=notice_ref,
                    notice_type=notice_type,
                    notice_date=notice_date,
                    effective_date=effective_date,
                    effective_date_basis=basis,
                    corrected_facts=dict(facts),
                    superseded_by_value=superseded_value,
                )
            )
        previous = self._standing_in_force(case.case_ref)
        standing_ref = self._alloc("standing_seq", "ERX", taken=self.config.correction_standings)
        standing = CorrectionStanding(
            standing_ref=standing_ref,
            case_ref=case.case_ref,
            as_of=as_of,
            watch_currency_as_of=watch_currency_as_of,
            entries=rows,
            source_reference=source_reference,
            recorded_at=self._now(),
        )
        self.config.correction_standings[standing_ref] = standing
        if previous is not None:
            previous.superseded_by = standing_ref
        self._event(case, "correction_standing_recorded", reason_code=None, note=standing_ref)
        self._mark_dirty(case, "correction_standing_recorded")
        status = self._recompute_case_status(case)
        return {
            "standing": standing.model_dump(),
            "affected_entry_refs": affected,
            "case_status": status,
        }

    @tool
    def record_disagreement(
        self,
        entry_ref: str,
        field_code: Literal["publication_year", "author_order", "title", "publisher", "venue"],
        reading_a: Dict[str, str],
        reading_b: Dict[str, str],
        note: Optional[str] = None,
    ) -> dict:
        """Record that two owning desks read the same field of one entry differently.

        Args:
            entry_ref: Entry whose field diverges.
            field_code: publication_year, author_order, title, publisher or venue.
            reading_a: {source_desk, value, source_reference} for the first reading.
            reading_b: {source_desk, value, source_reference} for the second reading; the desk must
                differ from reading_a.
            note: Plain note on what diverges, printed with both readings.

        Returns the open disagreement with its disagreement_ref and the entry and case status. Both
        readings are carried into the issued version; the desk never selects one.
        """
        entry = self._entry(entry_ref)
        if entry is None:
            return _refusal(
                "entry_not_found", "No case entry exists for that entry reference.", "entry_ref"
            )
        if entry.status == "withdrawn":
            return _refusal(
                "entry_withdrawn", "A withdrawn entry records no disagreement.", "entry_ref"
            )
        if field_code not in DISAGREEMENT_FIELD_CODES:
            return _refusal(
                "invalid_field_code",
                "field_code must be one of %s." % ", ".join(DISAGREEMENT_FIELD_CODES),
                "field_code",
            )
        readings = []
        for label, row in (("reading_a", reading_a), ("reading_b", reading_b)):
            if not isinstance(row, dict):
                return _refusal(
                    "invalid_reading", "%s must be an object {source_desk, value, source_reference}." % label,
                    label,
                )
            desk = row.get("source_desk")
            value = row.get("value")
            source = row.get("source_reference")
            if desk not in FINDING_DESKS:
                return _refusal(
                    "invalid_reading",
                    "%s.source_desk must be one of %s." % (label, ", ".join(FINDING_DESKS)),
                    label,
                )
            if not isinstance(value, str) or not value.strip():
                return _refusal(
                    "invalid_reading", "%s.value must be a non-empty string." % label, label
                )
            if not isinstance(source, str) or not source.strip():
                return _refusal(
                    "invalid_reading",
                    "%s.source_reference must name the peer desk's answer." % label,
                    label,
                )
            readings.append(Reading(source_desk=desk, value=value, source_reference=source))
        if readings[0].source_desk == readings[1].source_desk:
            return _refusal(
                "same_desk_readings",
                "A disagreement must name two different owning desks.",
                "reading_b",
            )
        if note is not None and not isinstance(note, str):
            return _refusal("invalid_note", "note must be a string when supplied.", "note")
        for existing in self._open_disagreements(entry.entry_ref):
            if existing.field_code == field_code:
                return _refusal(
                    "duplicate_disagreement",
                    "An open disagreement %s already records %s for this entry."
                    % (existing.disagreement_ref, field_code),
                    "field_code",
                    "withdraw the earlier disagreement before recording a replacement.",
                )
        case = self._case_status_of_entry(entry)
        disagreement_ref = self._alloc("disagreement_seq", "DIS", taken=self.config.disagreements)
        disagreement = Disagreement(
            disagreement_ref=disagreement_ref,
            entry_ref=entry.entry_ref,
            field_code=field_code,
            reading_a=readings[0],
            reading_b=readings[1],
            note=note,
            recorded_at=self._now(),
        )
        self.config.disagreements[disagreement_ref] = disagreement
        if case is not None:
            self._event(case, "disagreement_recorded", entry_ref=entry.entry_ref, note=field_code)
            self._mark_dirty(case, "disagreement_recorded")
        status = self._recompute_case_status(case) if case is not None else "open"
        return {
            "disagreement": disagreement.model_dump(),
            "entry_status": entry.status,
            "case_status": status,
        }

    @tool
    def withdraw_disagreement(
        self,
        disagreement_ref: str,
        reason_code: Literal["findings_superseded", "readings_reconciled", "mis_recorded"],
        note: Optional[str] = None,
    ) -> dict:
        """Retire a divergence whose findings have since been superseded and now agree.

        Args:
            disagreement_ref: Disagreement to retire, from record_disagreement or get_case.
            reason_code: findings_superseded, readings_reconciled or mis_recorded.
            note: Short plain note recorded with the withdrawal.

        Returns the withdrawn disagreement, which stays readable in get_case and is not printed in
        later versions, and the recomputed case status.
        """
        if not isinstance(disagreement_ref, str) or disagreement_ref not in self.config.disagreements:
            return _refusal(
                "disagreement_not_found",
                "No disagreement is recorded for that reference.",
                "disagreement_ref",
            )
        disagreement = self.config.disagreements[disagreement_ref]
        if disagreement.withdrawn_at is not None:
            return _refusal(
                "disagreement_already_withdrawn", "That disagreement is already withdrawn.", "disagreement_ref"
            )
        if reason_code not in DISAGREEMENT_WITHDRAW_REASONS:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be one of %s." % ", ".join(DISAGREEMENT_WITHDRAW_REASONS),
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return _refusal("invalid_note", "note must be a string when supplied.", "note")
        disagreement.withdrawn_at = self._now()
        disagreement.withdraw_reason_code = reason_code
        entry = self._entry(disagreement.entry_ref)
        case = self._case_status_of_entry(entry) if entry is not None else None
        if case is not None:
            self._event(
                case,
                "disagreement_withdrawn",
                entry_ref=disagreement.entry_ref,
                reason_code=reason_code,
                note=note,
            )
            self._mark_dirty(case, "disagreement_withdrawn")
        status = self._recompute_case_status(case) if case is not None else "open"
        return {"disagreement": disagreement.model_dump(), "case_status": status}

    @tool
    def mark_entry_unverifiable(
        self,
        entry_ref: str,
        reason_code: Literal[
            "no_matching_record",
            "author_ambiguity_unresolved",
            "identifier_untracked",
            "locator_withdrawn",
            "outside_catalogue_currency",
            "held_facts_incomplete",
        ],
        plain_note: str,
        source_reference: str,
    ) -> dict:
        """State in plain words what could not be verified for an entry.

        Args:
            entry_ref: Entry to mark, from get_case.
            reason_code: no_matching_record, author_ambiguity_unresolved, identifier_untracked,
                locator_withdrawn, outside_catalogue_currency or held_facts_incomplete.
            plain_note: Plain statement of what could not be verified, printed verbatim.
            source_reference: Peer reference supporting the unverifiable statement.

        Returns the marked entry with its note and reason, plus the case status. A later superseding
        finding clears the mark while the note stays readable.
        """
        entry = self._entry(entry_ref)
        if entry is None:
            return _refusal(
                "entry_not_found", "No case entry exists for that entry reference.", "entry_ref"
            )
        if entry.status == "withdrawn":
            return _refusal(
                "entry_withdrawn", "A withdrawn entry cannot be marked unverifiable.", "entry_ref"
            )
        if reason_code not in UNVERIFIABLE_REASON_CODES:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be one of %s." % ", ".join(UNVERIFIABLE_REASON_CODES),
                "reason_code",
            )
        if not isinstance(plain_note, str) or not plain_note.strip():
            return _refusal(
                "invalid_plain_note", "plain_note must be a non-empty statement.", "plain_note"
            )
        if _clean(source_reference) is None:
            return _refusal(
                "invalid_source_reference", "source_reference must be a non-empty string.", "source_reference"
            )
        findings = self._findings(entry.entry_ref)
        if self._required_present(entry, findings) and not self._required_disagreements(entry, findings):
            return _refusal(
                "entry_already_complete",
                "The entry holds a complete current finding set; resolve it or record a disagreement instead.",
                "entry_ref",
            )
        entry.status = "unverifiable"
        entry.unverifiable_reason_code = reason_code
        entry.unverifiable_note = plain_note
        entry.unverifiable_source_reference = source_reference
        entry.unverifiable_cleared_at = None
        case = self._case_status_of_entry(entry)
        if case is not None:
            self._event(case, "entry_marked_unverifiable", entry_ref=entry.entry_ref, reason_code=reason_code)
            if case.current_version_number > 0:
                case.status = "needs_new_version"
                case.pending_reissue = True
        status = self._recompute_case_status(case) if case is not None else "open"
        return {"entry": self._entry_out(entry), "case_status": status}

    # ==================================================================
    # Issuance and reader-facing reads
    # ==================================================================

    def _citation_item(self, entry: CaseEntry, findings: dict) -> dict:
        cat = findings.get("catalog_finding")
        idx = findings.get("index_finding")
        reg = findings.get("registry_finding")
        item: dict = {"id": entry.entry_ref}
        if entry.entry_kind == "published_article" and idx is not None:
            item["type"] = "article-journal"
            item["title"] = idx.title
            item["author"] = [{"family": a.family, "given": a.given} for a in idx.author_order]
            item["container-title"] = idx.venue_title
            item["publisher"] = idx.publisher
            if idx.volume:
                item["volume"] = idx.volume
            if idx.issue:
                item["issue"] = idx.issue
            if idx.page_range:
                item["page"] = idx.page_range
            issued = [d for d in idx.publication_dates if d.date_type == "issued"]
            if issued:
                item["issued"] = {"date-parts": [list(issued[0].date_parts)]}
            item["DOI"] = idx.doi
            if cat is not None:
                item["publisher-place"] = cat.publisher_place
                if cat.isbn:
                    item["ISBN"] = cat.isbn
        elif cat is not None:
            item["type"] = "chapter" if entry.entry_kind == "supporting_passage" else "book"
            item["title"] = cat.edition_title or cat.work_title
            if entry.entry_kind == "supporting_passage" and cat.work_title != cat.edition_title:
                item["container-title"] = cat.work_title
            item["author"] = [{"family": c.family, "given": c.given} for c in cat.printed_creator_order]
            item["publisher"] = cat.publisher
            item["publisher-place"] = cat.publisher_place
            item["issued"] = {
                "date-parts": [_date_parts(cat.edition_publication_date, cat.publication_date_precision)]
            }
            if cat.isbn:
                item["ISBN"] = cat.isbn
            if idx is not None:
                item["DOI"] = idx.doi
        elif reg is not None:
            item["type"] = "report"
            held_title = self._held_value(entry, "title_as_held")
            item["title"] = held_title if held_title else reg.registration_identifier
            item["publisher"] = reg.sponsor_name
            item["issued"] = {"date-parts": [[int(reg.registration_date[:4])]]}
        else:
            item["type"] = "document"
            item["title"] = self._held_value(entry, "title_as_held") or entry.claim_excerpt
        return item

    def _ambiguity_note(self, findings: dict) -> Optional[str]:
        cat = findings.get("catalog_finding")
        if cat is None:
            return None
        notes = []
        for row in cat.name_resolutions:
            if row.resolution == "ambiguous":
                notes.append(
                    "The held author form %s matches %d authority records: %s."
                    % (row.name_as_held, len(row.candidate_person_ids), ", ".join(row.candidate_person_ids))
                )
        return " ".join(notes) if notes else None

    _FACT_ATTRS = {
        "publication_year": "year_as_held",
        "year": "year_as_held",
        "title": "title_as_held",
        "author": "author_as_held",
        "author_order": "author_as_held",
        "publisher": "publisher_as_held",
        "doi": "doi_as_held",
        "isbn": "isbn_as_held",
        "registration_identifier": "registration_identifier_as_held",
        "edition_statement": "edition_statement_as_held",
    }

    def _held_matches(self, entry: CaseEntry, findings: dict, rows: List[StandingRow]) -> bool:
        facts: Dict[str, str] = {}
        for row in rows:
            for key, value in row.corrected_facts.items():
                facts[key] = value
        if facts:
            for key, value in facts.items():
                attr = self._FACT_ATTRS.get(key)
                if attr is None:
                    return False
                held = self._held_value(entry, attr)
                if held is None:
                    return False
                if attr == "year_as_held":
                    if held.strip()[:4] != value.strip()[:4]:
                        return False
                elif held.strip().lower() != value.strip().lower():
                    return False
            return True
        item = self._citation_item(entry, findings)
        held_year = self._held_value(entry, "year_as_held")
        parts = (item.get("issued") or {}).get("date-parts")
        if held_year and parts:
            if held_year.strip()[:4] != str(parts[0][0]):
                return False
        held_title = self._held_value(entry, "title_as_held")
        if held_title and item.get("title"):
            if held_title.strip().lower() != str(item["title"]).strip().lower():
                return False
        return True

    def _entry_outcome(self, entry: CaseEntry, findings: dict, rows: List[StandingRow]) -> str:
        if entry.status == "unverifiable":
            return "unverifiable"
        locator = findings.get("locator_finding")
        if locator is not None and locator.effective_status != "resolving":
            return "uncitable_pending_relocation"
        codes = [r.standing_code for r in rows]
        if "retracted" in codes or "removed" in codes:
            return "retracted"
        if "superseded" in codes:
            return "superseded_identifier"
        if any(c in ("correction_issued", "reinstated") for c in codes):
            if self._held_matches(entry, findings, rows):
                return "already_current_with_notice"
            return "corrected_citation"
        return "verified_current"

    @tool
    def issue_bibliography_version(
        self,
        case_ref: str,
        verification_as_of: str,
        supersedes_version_number: Optional[int] = None,
        entry_refs: Optional[List[str]] = None,
    ) -> dict:
        """Freeze the case's verified entries into the next numbered bibliography version.

        Args:
            case_ref: Case to issue from, from open_case or get_case.
            verification_as_of: Instant the version states its findings verified at; not after the
                desk clock, not before filed_at, not before the latest finding recorded_at it relies
                on, and not later than the correction standing read's as_of.
            supersedes_version_number: The issued version this one replaces: omit for the first
                version or when the current version was voided; otherwise must equal the case's
                current version number.
            entry_refs: Entry references to freeze into this version; omit to include every
                non-withdrawn entry in sequence order.

        Returns the issued version with its version_ref, per-entry corrected citation, identifier rows
        with owning desks, locator with file version and checksum, correction standing with effective
        date, both readings of any disagreement and entry outcomes, plus the case status.
        """
        case = self._case(case_ref)
        if case is None:
            return _refusal("case_not_found", "No case exists for that case reference.", "case_ref")
        request = self.config.requests.get(case.request_ref)
        if not _valid_instant(verification_as_of):
            return _refusal(
                "invalid_verification_as_of",
                "verification_as_of must be an ISO 8601 instant with an offset.",
                "verification_as_of",
            )
        stamp = _parse_instant(verification_as_of)
        if stamp > _parse_instant(self.config.current_time):
            return _refusal(
                "verification_in_future",
                "verification_as_of %s is later than the desk clock %s."
                % (verification_as_of, self.config.current_time),
                "verification_as_of",
            )
        if request is not None and stamp < _parse_instant(request.filed_at):
            return _refusal(
                "verification_before_filing",
                "verification_as_of %s precedes the request's filed_at %s."
                % (verification_as_of, request.filed_at),
                "verification_as_of",
            )
        if entry_refs is None:
            selected = [e for e in self._entries_of(case.case_ref) if e.status != "withdrawn"]
        else:
            if not isinstance(entry_refs, list) or not entry_refs:
                return _refusal(
                    "invalid_entry_refs",
                    "entry_refs must be a non-empty list of entry references.",
                    "entry_refs",
                    "omit entry_refs to freeze every non-withdrawn entry.",
                )
            selected = []
            for ref in entry_refs:
                entry = self._entry(ref)
                if entry is None or entry.case_ref != case.case_ref:
                    return _refusal(
                        "entry_not_on_case",
                        "Entry %r does not belong to case %s." % (ref, case.case_ref),
                        "entry_refs",
                    )
                if entry.status == "withdrawn":
                    return _refusal(
                        "entry_withdrawn",
                        "Entry %s is withdrawn and cannot appear in a version." % entry.entry_ref,
                        "entry_refs",
                        "omit the withdrawn entry from entry_refs.",
                    )
                if entry.entry_ref in [e.entry_ref for e in selected]:
                    return _refusal(
                        "duplicate_entry_ref",
                        "Entry %s is listed twice." % entry.entry_ref,
                        "entry_refs",
                    )
                selected.append(entry)
            selected.sort(key=lambda e: (e.sequence, e.entry_ref))
        if not selected:
            return _refusal(
                "no_issuable_entries",
                "The case has no non-withdrawn entry to issue.",
                "entry_refs",
                "add a case entry with add_case_entry first.",
            )
        current = None
        if case.current_version_number > 0:
            for ver in self.config.versions.values():
                if ver.case_ref == case.case_ref and ver.version_number == case.current_version_number:
                    current = ver
        if current is not None and current.status == "issued":
            if supersedes_version_number is None:
                return _refusal(
                    "supersedes_version_missing",
                    "Version %d is issued on this case; a replacement must supersede it."
                    % current.version_number,
                    "supersedes_version_number",
                    "pass supersedes_version_number=%d." % current.version_number,
                )
            if _as_int(supersedes_version_number) != current.version_number:
                return _refusal(
                    "supersedes_version_mismatch",
                    "supersedes_version_number must equal the case's current version %d; versions may "
                    "not be skipped or forked." % current.version_number,
                    "supersedes_version_number",
                    "pass supersedes_version_number=%d." % current.version_number,
                )
            if case.status == "issued" and not case.pending_reissue:
                return _refusal(
                    "nothing_changed_since_issue",
                    "Version %d is in force and no evidence has changed since it was issued."
                    % current.version_number,
                    "case_ref",
                    "record a fresh finding, standing read or re-location before issuing a new version.",
                )
        elif supersedes_version_number is not None:
            return _refusal(
                "supersedes_not_applicable",
                "This case has no issued version in force to supersede; omit supersedes_version_number.",
                "supersedes_version_number",
            )
        standing = self._standing_in_force(case.case_ref)
        if standing is None:
            return _refusal(
                "correction_standing_missing",
                "No ErrataDesk standing read is recorded for this case.",
                "case_ref",
                "record the standing with record_correction_standing before issuing.",
            )
        if _parse_instant(standing.as_of) < stamp:
            return _refusal(
                "correction_standing_stale",
                "The standing read in force (as_of %s) is earlier than verification_as_of %s."
                % (standing.as_of, verification_as_of),
                "verification_as_of",
                "record a fresh standing read as of the desk clock, then issue with that instant.",
            )
        rows_by_key = {(row.scheme, row.value): row for row in standing.entries}
        prepared: List[IssuedEntry] = []
        for entry in selected:
            findings = self._findings(entry.entry_ref)
            if entry.status != "unverifiable" and not self._required_present(entry, findings):
                stale = sorted(
                    getattr(row, "finding_ref", None) or row.locator_ref
                    for row in findings.values()
                    if row is not None and getattr(row, "stale_against_entry", False)
                )
                detail = (
                    " Findings flagged stale by an entry correction: %s." % ", ".join(stale)
                    if stale
                    else ""
                )
                return _refusal(
                    "required_finding_missing",
                    "Entry %s (%s) has no current finding set for its kind and needed output.%s"
                    % (entry.entry_ref, entry.entry_kind, detail),
                    "entry_refs",
                    "re-record each stale or missing finding with the owning desk's answer, or mark the "
                    "entry unverifiable with a plain note.",
                )
            required = self._required_disagreements(entry, findings)
            if required and entry.status != "unverifiable":
                return _refusal(
                    "required_disagreement_missing",
                    "Entry %s: %s; record the disagreement before issuing."
                    % (entry.entry_ref, required[0]["reason"]),
                    "entry_refs",
                    "call record_disagreement with both readings and both source references.",
                )
            relied = [f for f in findings.values() if f is not None]
            for finding in relied:
                if _parse_instant(finding.recorded_at) > stamp:
                    return _refusal(
                        "verification_before_finding",
                        "Entry %s relies on a finding recorded at %s, later than verification_as_of %s."
                        % (entry.entry_ref, finding.recorded_at, verification_as_of),
                        "verification_as_of",
                        "issue with verification_as_of at or after the instant the findings were recorded.",
                    )
            identifiers = self._identifiers(findings)
            for row in identifiers:
                if (row["scheme"], row["value"]) not in rows_by_key:
                    return _refusal(
                        "standing_identifier_missing",
                        "The standing read %s has no row for the %s identifier %s printed on entry %s."
                        % (standing.standing_ref, row["scheme"], row["value"], entry.entry_ref),
                        "case_ref",
                        "record a fresh standing read covering every identifier the version prints.",
                    )
            standing_rows = [rows_by_key[(r["scheme"], r["value"])] for r in identifiers]
            chosen = None
            for row in standing_rows:
                if row.standing_code != "no_notice":
                    chosen = row
                    break
            if chosen is None and standing_rows:
                chosen = standing_rows[0]
            locator = findings.get("locator_finding")
            issued_locator = None
            if locator is not None:
                issued_locator = IssuedLocator(
                    locator_ref=locator.locator_ref,
                    version_number=locator.version_number,
                    checksum=locator.checksum,
                    locator_type=locator.locator_type,
                    target=locator.target,
                    target_label=locator.target_label,
                    effective_status=locator.effective_status,
                )
            disagreements = [
                IssuedDisagreement(
                    field_code=d.field_code,
                    reading_a=IssuedReading(source_desk=d.reading_a.source_desk, value=d.reading_a.value),
                    reading_b=IssuedReading(source_desk=d.reading_b.source_desk, value=d.reading_b.value),
                    note=d.note,
                )
                for d in self._open_disagreements(entry.entry_ref)
            ]
            verified_as_of = None
            if relied:
                verified_as_of = max((f.recorded_at for f in relied), key=lambda v: _parse_instant(v))
            prepared.append(
                IssuedEntry(
                    entry_ref=entry.entry_ref,
                    entry_kind=entry.entry_kind,
                    verified_as_of=verified_as_of,
                    citation_corrected=self._citation_item(entry, findings),
                    identifiers=[IssuedIdentifier(**row) for row in identifiers],
                    locator=issued_locator,
                    correction_standing=IssuedStanding(
                        standing_ref=standing.standing_ref,
                        as_of=standing.as_of,
                        standing_code=chosen.standing_code if chosen is not None else "no_notice",
                        controlling_notice_ref=chosen.controlling_notice_ref if chosen is not None else None,
                        notice_type=chosen.notice_type if chosen is not None else None,
                        effective_date=chosen.effective_date if chosen is not None else None,
                    ),
                    disagreements=disagreements,
                    ambiguity_note=self._ambiguity_note(findings),
                    unverifiable_note=entry.unverifiable_note
                    if entry.status == "unverifiable"
                    else None,
                    entry_outcome=self._entry_outcome(entry, findings, standing_rows),
                )
            )
        outcomes = [row.entry_outcome for row in prepared]
        if any(code in ("unverifiable", "uncitable_pending_relocation") for code in outcomes):
            request_outcome = "partially_unverifiable"
        elif all(code in ("verified_current", "already_current_with_notice") for code in outcomes):
            request_outcome = "current_as_held"
        else:
            request_outcome = "corrected"
        version_number = case.current_version_number + 1
        version_ref = "BIB-%s-%02d" % (case.case_ref.split("-")[-1], version_number)
        if version_ref in self.config.versions:
            return _refusal(
                "version_ref_in_use",
                "Version reference %s is already recorded; the case's version numbering is out of step."
                % version_ref,
                "case_ref",
                "read get_case for the case's version list and issue against its current version number.",
            )
        version = BibliographyVersion(
            version_ref=version_ref,
            version_number=version_number,
            case_ref=case.case_ref,
            request_ref=case.request_ref,
            issued_at=self._now(),
            issued_by=LIBRARIAN,
            verification_as_of=verification_as_of,
            watch_currency_as_of=standing.watch_currency_as_of,
            catalogue_currency_as_of=CATALOGUE_CURRENCY,
            supersedes_version_number=current.version_number
            if (current is not None and current.status == "issued")
            else None,
            status="issued",
            request_outcome=request_outcome,
            entries=prepared,
        )
        if current is not None and current.status == "issued":
            current.status = "superseded"
            current.superseded_by_version_number = version_number
        self.config.versions[version_ref] = version
        case.current_version_number = version_number
        case.verification_as_of = verification_as_of
        case.status = "issued"
        case.pending_reissue = False
        case.version_refs = [
            {"version_number": v.version_number, "version_ref": v.version_ref, "status": v.status}
            for v in sorted(
                (v for v in self.config.versions.values() if v.case_ref == case.case_ref),
                key=lambda v: v.version_number,
            )
        ]
        if request is not None:
            request.status = "issued"
        self._event(case, "version_issued", version_number=version_number, note=request_outcome)
        return {"version": version.model_dump(), "case_status": case.status}

    @tool
    def get_bibliography_version(self, case_ref: str, version_number: Optional[int] = None) -> dict:
        """Read one issued bibliography version exactly as the requesting reader may see it.

        Args:
            case_ref: Case the version belongs to.
            version_number: Version to read; omit for the case's latest version.

        Returns the version with its status and, when superseded, its successor, plus per entry the
        corrected citation, identifier rows with owning desks, locator with file version and checksum,
        correction standing with notice reference and effective date, both readings of any disagreement
        and any unverifiable note. Staff source references and case notes are excluded.
        """
        case = self._case(case_ref)
        if case is None:
            return _refusal("case_not_found", "No case exists for that case reference.", "case_ref")
        versions = [v for v in self.config.versions.values() if v.case_ref == case.case_ref]
        if not versions:
            return _refusal(
                "version_not_found", "The case has no bibliography version yet.", "case_ref"
            )
        if version_number is None:
            version = max(versions, key=lambda v: v.version_number)
        else:
            got = _as_int(version_number)
            if got is None or got < 1:
                return _refusal(
                    "invalid_version_number", "version_number must be a positive integer.", "version_number"
                )
            matches = [v for v in versions if v.version_number == got]
            if not matches:
                return _refusal(
                    "version_not_found",
                    "The case has no bibliography version with that number.",
                    "version_number",
                )
            version = matches[0]
        return version.model_dump()

    @tool
    def void_bibliography_version(
        self,
        case_ref: str,
        version_number: int,
        reason_code: Literal["wrong_facts", "wrong_reader", "wrong_entry_set"],
        note: str,
    ) -> dict:
        """Void a version issued on wrong facts, to the wrong reader or from the wrong entry set.

        Args:
            case_ref: Case the version belongs to.
            version_number: Version to void, from get_case's version list.
            reason_code: wrong_facts, wrong_reader or wrong_entry_set.
            note: Plain note recorded with the void and readable on the version.

        Returns the voided version (its frozen content unchanged), the case status and the next
        version number, which a replacement issue must take with no supersedes value.
        """
        case = self._case(case_ref)
        if case is None:
            return _refusal("case_not_found", "No case exists for that case reference.", "case_ref")
        got = _as_int(version_number)
        if got is None or got < 1:
            return _refusal(
                "invalid_version_number", "version_number must be a positive integer.", "version_number"
            )
        matches = [
            v
            for v in self.config.versions.values()
            if v.case_ref == case.case_ref and v.version_number == got
        ]
        if not matches:
            return _refusal(
                "version_not_found", "The case has no bibliography version with that number.", "version_number"
            )
        version = matches[0]
        if version.status == "void":
            return _refusal("version_already_void", "That version is already void.", "version_number")
        if reason_code not in VOID_REASONS:
            return _refusal(
                "invalid_reason_code",
                "reason_code must be one of %s." % ", ".join(VOID_REASONS),
                "reason_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _refusal("invalid_note", "note must be a plain non-empty note.", "note")
        was_current = version.status == "issued" and version.version_number == case.current_version_number
        version.status = "void"
        version.void_reason_code = reason_code
        version.void_note = note
        case.version_refs = [
            {"version_number": v.version_number, "version_ref": v.version_ref, "status": v.status}
            for v in sorted(
                (v for v in self.config.versions.values() if v.case_ref == case.case_ref),
                key=lambda v: v.version_number,
            )
        ]
        if was_current:
            case.status = "needs_new_version"
            case.pending_reissue = True
            request = self.config.requests.get(case.request_ref)
            if request is not None:
                request.status = "under_work"
        self._event(
            case,
            "version_voided",
            version_number=version.version_number,
            reason_code=reason_code,
            note=note,
        )
        return {
            "version": {
                "version_ref": version.version_ref,
                "version_number": version.version_number,
                "status": version.status,
                "void_reason_code": version.void_reason_code,
                "void_note": version.void_note,
                "superseded_by_version_number": version.superseded_by_version_number,
                "entries_frozen": len(version.entries),
            },
            "case_status": case.status,
            "next_version_number": case.current_version_number + 1,
        }


TOOL_CLASS = RequestDesk

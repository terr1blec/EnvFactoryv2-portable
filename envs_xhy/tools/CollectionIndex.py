"""CollectionIndex — CityMuseum collections registrar's cataloguing console.

Staff console of the municipal history museum at Port Agnes, Minnesota. Owns
object identity (permanent object numbers), catalogue description, provenance,
rights, and versioned, cited-source attribution. It never decides loan standing,
holds bibliographic records or approves selections.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

CURRENT_INSTANT = "2026-07-20T14:00:00+00:00"
TIME_ZONE = "America/Chicago"
REGISTRAR = "collections_registrar"

RIGHTS_STATEMENTS: List[str] = [
    "http://rightsstatements.org/vocab/InC/1.0/",
    "http://rightsstatements.org/vocab/InC-OW-EU/1.0/",
    "http://rightsstatements.org/vocab/InC-EDU/1.0/",
    "http://rightsstatements.org/vocab/InC-NC/1.0/",
    "http://rightsstatements.org/vocab/InC-RUU/1.0/",
    "http://rightsstatements.org/vocab/NoC-CR/1.0/",
    "http://rightsstatements.org/vocab/NoC-NC/1.0/",
    "http://rightsstatements.org/vocab/NoC-OKLR/1.0/",
    "http://rightsstatements.org/vocab/NoC-US/1.0/",
    "http://rightsstatements.org/vocab/CNE/1.0/",
    "http://rightsstatements.org/vocab/UND/1.0/",
    "http://rightsstatements.org/vocab/NKC/1.0/",
    "https://creativecommons.org/publicdomain/zero/1.0/",
    "https://creativecommons.org/publicdomain/mark/1.0/",
    "https://creativecommons.org/licenses/by/4.0/",
    "https://creativecommons.org/licenses/by-sa/4.0/",
    "https://creativecommons.org/licenses/by-nd/4.0/",
    "https://creativecommons.org/licenses/by-nc/4.0/",
    "https://creativecommons.org/licenses/by-nc-sa/4.0/",
    "https://creativecommons.org/licenses/by-nc-nd/4.0/",
]

DEPARTMENTS = [
    {
        "department_code": "MAR",
        "name": "Maritime History",
        "description": "Harbor trades, boatbuilding and fishing gear.",
        "collecting_scope": "Vessels, models, gear and workwear of Port Agnes harbor trades, 1850-1960.",
        "is_active": True,
    },
    {
        "department_code": "DEC",
        "name": "Decorative Arts & Design",
        "description": "Domestic and commercial design objects of the harbor district.",
        "collecting_scope": "Furniture, ceramics, metalwork and trade-sign design made or used in Port Agnes.",
        "is_active": True,
    },
    {
        "department_code": "DOC",
        "name": "Archives & Documents",
        "description": "Manuscripts, maps, charts and printed ephemera.",
        "collecting_scope": "Harbor commission records, charts, ledgers and printed ephemera of the lake trade.",
        "is_active": True,
    },
    {
        "department_code": "PHO",
        "name": "Photographs",
        "description": "Historic photography of the port and its workforce.",
        "collecting_scope": "Daguerreotypes to 1960 press photography documenting Port Agnes harbor life.",
        "is_active": True,
    },
    {
        "department_code": "ART",
        "name": "Fine Art",
        "description": "Paintings, drawings and prints of the harbor trade.",
        "collecting_scope": "Works depicting Port Agnes harbor trades, with emphasis on regional makers.",
        "is_active": True,
    },
]

ATTRIBUTION_QUALIFIERS = [
    "attributed_to",
    "workshop_of",
    "circle_of",
    "follower_of",
    "school_of",
    "after",
    "unattributed",
    "unknown_maker",
]
UNIDENTIFIED_QUALIFIERS = ("unattributed", "unknown_maker")
ATTRIBUTION_REASON_CODES = [
    "new_research",
    "source_correction",
    "cataloguing_error",
    "connoisseurship_review",
    "former_attribution_confirmed",
    "collection_review",
]
RETIREMENT_REASON_CODES = [
    "deaccessioned",
    "transferred_out",
    "record_replaced",
    "registered_in_error",
]
VOID_REASON_CODES = [
    "wrong_source",
    "wrong_anchor",
    "wrong_maker",
    "duplicate_record",
    "data_entry_error",
]
DATE_QUALIFIERS = ["exact", "circa", "before", "after", "range", "period", "unknown"]
DIMENSION_UNITS = ["cm", "mm", "in"]
AUTHORITY_SCHEMES = ["ULAN", "LOCNAF", "VIAF", "TGN", "local"]
ACTOR_KINDS = ["person", "organization", "unidentified", "unknown"]
ANCHOR_TYPES = ["page", "image"]
OBJECT_STATUSES = ["draft", "catalogued", "retired"]
ATTRIBUTION_STATUSES = ["current", "superseded", "void"]
ATTRIBUTION_BASES = ["documented_source", "curatorial_convention", "undetermined"]
OWNERSHIP_BASES = ["permanent_collection", "loan_in"]
EVENT_TYPES = [
    "draft_created",
    "draft_replaced",
    "draft_discarded",
    "catalogued",
    "details_revised",
    "attribution_revised",
    "attribution_voided",
    "retired",
    "restored",
]
DETAIL_FIELDS = [
    "department_code",
    "object_name",
    "title",
    "brief_description",
    "production",
    "materials_and_technique",
    "dimensions",
    "provenance_summary",
    "ownership_entries",
    "credit_line",
    "rights_statement_uri",
    "rights_holder",
    "ownership_basis",
    "loan_reference",
    "former_object_numbers",
]
CITATION_FIELDS = [
    "source_reference",
    "source_revision_id",
    "anchor_type",
    "page_or_image_anchor",
    "citation_check_reference",
    "checked_at",
]


# --------------------------------------------------------------------------- #
# Nested models
# --------------------------------------------------------------------------- #


class AuthorityId(BaseModel):
    scheme: Literal["ULAN", "LOCNAF", "VIAF", "TGN", "local"]
    value: str


class MakerBlock(BaseModel):
    display_name: str
    actor_kind: Literal["person", "organization", "unidentified", "unknown"]
    authority_ids: List[AuthorityId] = Field(default_factory=list)
    maker_place: Optional[str] = None


class Citation(BaseModel):
    source_reference: str
    source_revision_id: str
    anchor_type: Literal["page", "image"]
    page_or_image_anchor: str
    citation_check_reference: str
    checked_at: str


class ProductionDateGroup(BaseModel):
    date_display: Optional[str] = None
    date_earliest: Optional[str] = None
    date_latest: Optional[str] = None
    date_qualifier: Literal[
        "exact", "circa", "before", "after", "range", "period", "unknown"
    ] = "unknown"
    place_name: Optional[str] = None
    place_authority_id: Optional[str] = None
    culture_or_period: Optional[str] = None


class Dimension(BaseModel):
    part: Optional[str] = None
    height: Optional[float] = None
    width: Optional[float] = None
    depth: Optional[float] = None
    diameter: Optional[float] = None
    unit: Literal["cm", "mm", "in"]


class OwnershipEntry(BaseModel):
    sequence: int
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    display_date: Optional[str] = None
    holder_name: str
    note: Optional[str] = None


class Department(BaseModel):
    department_code: str
    name: str
    description: str
    collecting_scope: str
    is_active: bool = True


class AttributionVersion(BaseModel):
    object_number: str
    attribution_version: int
    maker: Optional[MakerBlock] = None
    attribution_qualifier: Literal[
        "attributed_to",
        "workshop_of",
        "circle_of",
        "follower_of",
        "school_of",
        "after",
        "unattributed",
        "unknown_maker",
    ]
    date_display: Optional[str] = None
    date_earliest: Optional[str] = None
    date_latest: Optional[str] = None
    date_qualifier: Literal[
        "exact", "circa", "before", "after", "range", "period", "unknown"
    ] = "unknown"
    place_name: Optional[str] = None
    place_authority_id: Optional[str] = None
    culture_or_period: Optional[str] = None
    basis: Literal["documented_source", "curatorial_convention", "undetermined"]
    citation: Optional[Citation] = None
    reason_code: Literal[
        "new_research",
        "source_correction",
        "cataloguing_error",
        "connoisseurship_review",
        "former_attribution_confirmed",
        "collection_review",
    ]
    note: Optional[str] = None
    status: Literal["current", "superseded", "void"] = "current"
    supersedes_version: Optional[int] = None
    superseded_by_version: Optional[int] = None
    voided_at: Optional[str] = None
    void_reason_code: Optional[
        Literal[
            "wrong_source",
            "wrong_anchor",
            "wrong_maker",
            "duplicate_record",
            "data_entry_error",
        ]
    ] = None
    void_note: Optional[str] = None
    recorded_at: str
    recorded_by: str = REGISTRAR


class RevisionSnapshot(BaseModel):
    department_code: Optional[str] = None
    object_name: Optional[str] = None
    title: Optional[str] = None
    brief_description: Optional[str] = None
    production: Optional[ProductionDateGroup] = None
    materials_and_technique: Optional[List[str]] = None
    dimensions: Optional[List[Dimension]] = None
    provenance_summary: Optional[str] = None
    ownership_entries: Optional[List[OwnershipEntry]] = None
    credit_line: Optional[str] = None
    rights_statement_uri: Optional[str] = None
    rights_holder: Optional[str] = None
    ownership_basis: Optional[str] = None
    loan_reference: Optional[str] = None
    former_object_numbers: Optional[List[str]] = None


class ObjectRevision(BaseModel):
    object_number: str
    revision_number: int
    changed_fields: List[str] = Field(default_factory=list)
    snapshot: RevisionSnapshot = Field(default_factory=RevisionSnapshot)
    reason_code: str
    note: Optional[str] = None
    recorded_at: str
    recorded_by: str = REGISTRAR


class ObjectRecord(BaseModel):
    object_number: str
    former_object_numbers: List[str] = Field(default_factory=list)
    department_code: str
    object_name: str
    title: Optional[str] = None
    brief_description: Optional[str] = None
    production: Optional[ProductionDateGroup] = None
    materials_and_technique: List[str] = Field(default_factory=list)
    dimensions: List[Dimension] = Field(default_factory=list)
    provenance_summary: Optional[str] = None
    ownership_entries: List[OwnershipEntry] = Field(default_factory=list)
    credit_line: Optional[str] = None
    rights_statement_uri: Optional[str] = None
    rights_holder: Optional[str] = None
    ownership_basis: Literal["permanent_collection", "loan_in"] = "permanent_collection"
    loan_reference: Optional[str] = None
    loan_reference_recorded_at: Optional[str] = None
    status: Literal["draft", "catalogued", "retired"] = "draft"
    current_attribution_version: Optional[int] = None
    attribution_version_count: int = 0
    catalogued_at: Optional[str] = None
    retired_at: Optional[str] = None
    retirement_reason_code: Optional[str] = None
    retirement_note: Optional[str] = None
    created_at: str
    updated_at: str


class ObjectEvent(BaseModel):
    event_id: int
    object_number: str
    attribution_version: Optional[int] = None
    event_type: Literal[
        "draft_created",
        "draft_replaced",
        "draft_discarded",
        "catalogued",
        "details_revised",
        "attribution_revised",
        "attribution_voided",
        "retired",
        "restored",
    ]
    at: str
    actor: str = REGISTRAR
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)


class ReferenceVocabulary(BaseModel):
    vocabulary_name: str
    values: List[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Main state model
# --------------------------------------------------------------------------- #


class MainModel(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    current_time: str = CURRENT_INSTANT
    departments: Dict[str, Department] = Field(
        default_factory=lambda: _opening_departments()
    )
    objects: Dict[str, ObjectRecord] = Field(
        default_factory=lambda: _opening_objects()
    )
    attribution_versions: Dict[str, AttributionVersion] = Field(
        default_factory=lambda: _opening_attributions()
    )
    object_revisions: Dict[str, ObjectRevision] = Field(default_factory=dict)
    object_events: Dict[str, ObjectEvent] = Field(
        default_factory=lambda: _opening_events()
    )
    vocabularies: Dict[str, ReferenceVocabulary] = Field(
        default_factory=lambda: _opening_vocabularies()
    )
    object_event_seq: int = 5
    detail_revision_seq: int = 0


DATABASE_SCHEMA = [
    AuthorityId,
    MakerBlock,
    Citation,
    ProductionDateGroup,
    Dimension,
    OwnershipEntry,
    Department,
    AttributionVersion,
    RevisionSnapshot,
    ObjectRevision,
    ObjectRecord,
    ObjectEvent,
    ReferenceVocabulary,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/departments",
        "/objects",
        "/attribution_versions",
        "/object_revisions",
        "/object_events",
    ],
    "advance": [],
    "protected": [
        "/objects/*/object_number",
        "/attribution_versions/*/object_number",
        "/attribution_versions/*/attribution_version",
        "/attribution_versions/*/recorded_at",
    ],
    "collections": {
        "/departments": {"key": "department_code"},
        "/objects": {"key": "object_number"},
    },
}


# --------------------------------------------------------------------------- #
# Refusals and input validation helpers
# --------------------------------------------------------------------------- #


class Refusal(Exception):
    """A controlled refusal carrying the console's error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


OBJECT_NUMBER_RE = re.compile(r"^[A-Z]{2,6} \d{4}(?:\.\d+)*$")
DEPARTMENT_CODE_RE = re.compile(r"^[A-Z]{2,4}$")


def _norm_object_number(value) -> str:
    if not isinstance(value, str):
        raise Refusal(
            "invalid_object_number",
            "object_number must be a string such as 'PAHM 1938.14.2'.",
            "object_number",
        )
    text = " ".join(value.split())
    if not text:
        raise Refusal("missing_object_number", "object_number is required.", "object_number")
    prefix, separator, rest = text.partition(" ")
    return prefix.upper() + separator + rest


def _require_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise Refusal("invalid_argument", f"{field} must be a string.", field)
    return value


def _optional_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise Refusal("invalid_argument", f"{field} must be a string.", field)
    return value


def _require_choice(value, field: str, allowed: List[str]) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise Refusal(
            "invalid_value",
            f"{field} must be one of: {', '.join(allowed)}.",
            field,
        )
    return value


def _iso_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise Refusal(
            "invalid_date", f"{field} must be an ISO 8601 calendar date (YYYY-MM-DD).", field
        )
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise Refusal(
            "invalid_date",
            f"{field} must be an ISO 8601 calendar date in YYYY-MM-DD form; received {value!r}.",
            field,
        )
    if parsed.isoformat() != text:
        raise Refusal(
            "invalid_date",
            f"{field} must be an ISO 8601 calendar date in YYYY-MM-DD form; received {value!r}.",
            field,
        )
    return parsed


def _instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise Refusal(
            "invalid_instant", f"{field} must be an ISO 8601 instant with a UTC offset.", field
        )
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise Refusal(
            "invalid_instant",
            f"{field} must be an ISO 8601 instant with a UTC offset; received {value!r}.",
            field,
        )
    if parsed.tzinfo is None:
        raise Refusal(
            "invalid_instant",
            f"{field} must carry a UTC offset, e.g. 2026-07-20T14:00:00+00:00; received {value!r}.",
            field,
        )
    return parsed


class _UnsetType(str):
    """Sentinel distinguishing an omitted argument from an explicit null."""


_UNSET: _UnsetType = _UnsetType("__omitted__")

_DATE_FRAGMENT_RE = re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)")


def _check_display_date(value: Optional[str], field: str) -> Optional[str]:
    """Reject a display date that embeds an impossible calendar date."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise Refusal("invalid_date", f"{field} must be a string.", field)
    for match in _DATE_FRAGMENT_RE.finditer(value):
        year, month, day = (int(part) for part in match.groups())
        try:
            date(year, month, day)
        except ValueError:
            raise Refusal(
                "invalid_date",
                f"{field} contains the impossible calendar date {match.group(0)!r}; use a real date or a display phrase such as 'c. 1908'.",
                field,
            )
    return value


def _dimension_models(raw, field: str = "dimensions") -> Optional[List[Dimension]]:
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise Refusal(
            "invalid_dimensions", f"{field} must be an array of dimension objects.", field
        )
    allowed = {"part", "height", "width", "depth", "diameter", "unit"}
    rows: List[Dimension] = []
    for index, item in enumerate(raw):
        where = f"{field}[{index}]"
        if not isinstance(item, dict):
            raise Refusal(
                "invalid_dimensions",
                f"{where} must be an object with part, height, width, depth, diameter and unit.",
                where,
            )
        unknown = sorted(set(item) - allowed)
        if unknown:
            raise Refusal(
                "invalid_dimensions",
                f"{where} has unknown keys: {', '.join(unknown)}; accepted keys are part, height, width, depth, diameter, unit.",
                where,
            )
        if "unit" not in item:
            raise Refusal(
                "invalid_dimensions",
                f"{where}.unit is required and must be one of cm, mm, in.",
                f"{where}.unit",
            )
        unit = _require_choice(item["unit"], f"{where}.unit", DIMENSION_UNITS)
        part = _optional_str(item.get("part"), f"{where}.part")
        numbers: Dict[str, Optional[float]] = {}
        for key in ("height", "width", "depth", "diameter"):
            value = item.get(key)
            if value is None:
                numbers[key] = None
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise Refusal(
                    "invalid_dimensions",
                    f"{where}.{key} must be a finite non-negative number or null.",
                    f"{where}.{key}",
                )
            number = float(value)
            if not math.isfinite(number) or number < 0:
                raise Refusal(
                    "invalid_dimensions",
                    f"{where}.{key} must be a finite non-negative number or null.",
                    f"{where}.{key}",
                )
            numbers[key] = number
        rows.append(Dimension(part=part, unit=unit, **numbers))
    return rows


def _ownership_models(raw, field: str = "ownership_entries") -> Optional[List[OwnershipEntry]]:
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise Refusal(
            "invalid_ownership_entries",
            f"{field} must be an array of ownership statements.",
            field,
        )
    allowed = {"sequence", "date_from", "date_to", "display_date", "holder_name", "note"}
    rows: List[OwnershipEntry] = []
    for index, item in enumerate(raw):
        where = f"{field}[{index}]"
        if not isinstance(item, dict):
            raise Refusal(
                "invalid_ownership_entries",
                f"{where} must be an object with sequence, date_from, date_to, display_date, holder_name and note.",
                where,
            )
        unknown = sorted(set(item) - allowed)
        if unknown:
            raise Refusal(
                "invalid_ownership_entries",
                f"{where} has unknown keys: {', '.join(unknown)}; accepted keys are sequence, date_from, date_to, display_date, holder_name, note.",
                where,
            )
        sequence = item.get("sequence")
        if isinstance(sequence, bool) or not isinstance(sequence, int):
            raise Refusal(
                "invalid_ownership_entries",
                f"{where}.sequence must be an integer.",
                f"{where}.sequence",
            )
        holder = item.get("holder_name")
        if not isinstance(holder, str) or not holder.strip():
            raise Refusal(
                "invalid_ownership_entries",
                f"{where}.holder_name must be a non-empty string.",
                f"{where}.holder_name",
            )
        date_from = item.get("date_from")
        date_to = item.get("date_to")
        parsed_from = _iso_date(date_from, f"{where}.date_from") if date_from is not None else None
        parsed_to = _iso_date(date_to, f"{where}.date_to") if date_to is not None else None
        if parsed_from and parsed_to and parsed_from > parsed_to:
            raise Refusal(
                "invalid_date_range",
                f"{where}.date_from {parsed_from.isoformat()} is later than {where}.date_to {parsed_to.isoformat()}.",
                f"{where}.date_from",
            )
        rows.append(
            OwnershipEntry(
                sequence=sequence,
                date_from=parsed_from.isoformat() if parsed_from else None,
                date_to=parsed_to.isoformat() if parsed_to else None,
                display_date=_optional_str(item.get("display_date"), f"{where}.display_date"),
                holder_name=holder,
                note=_optional_str(item.get("note"), f"{where}.note"),
            )
        )
    return rows


def _production_model(raw, field: str = "production") -> Optional[ProductionDateGroup]:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise Refusal(
            "invalid_production",
            f"{field} must be an object with date_display, date_earliest, date_latest, date_qualifier, place_name, place_authority_id and culture_or_period.",
            field,
        )
    allowed = {
        "date_display",
        "date_earliest",
        "date_latest",
        "date_qualifier",
        "place_name",
        "place_authority_id",
        "culture_or_period",
    }
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise Refusal(
            "invalid_production",
            f"{field} has unknown keys: {', '.join(unknown)}; accepted keys are date_display, date_earliest, date_latest, date_qualifier, place_name, place_authority_id, culture_or_period.",
            field,
        )
    qualifier = raw.get("date_qualifier", "unknown")
    qualifier = _require_choice(qualifier, f"{field}.date_qualifier", DATE_QUALIFIERS)
    earliest_raw = raw.get("date_earliest")
    latest_raw = raw.get("date_latest")
    earliest = _iso_date(earliest_raw, f"{field}.date_earliest") if earliest_raw is not None else None
    latest = _iso_date(latest_raw, f"{field}.date_latest") if latest_raw is not None else None
    if earliest and latest and earliest > latest:
        raise Refusal(
            "invalid_date_range",
            f"{field}.date_earliest {earliest.isoformat()} is later than {field}.date_latest {latest.isoformat()}.",
            f"{field}.date_earliest",
        )
    display = _optional_str(raw.get("date_display"), f"{field}.date_display")
    display = _check_display_date(display, f"{field}.date_display")
    return ProductionDateGroup(
        date_display=display,
        date_earliest=earliest.isoformat() if earliest else None,
        date_latest=latest.isoformat() if latest else None,
        date_qualifier=qualifier,
        place_name=_optional_str(raw.get("place_name"), f"{field}.place_name"),
        place_authority_id=_optional_str(
            raw.get("place_authority_id"), f"{field}.place_authority_id"
        ),
        culture_or_period=_optional_str(
            raw.get("culture_or_period"), f"{field}.culture_or_period"
        ),
    )


def _maker_model(raw, qualifier: str, basis: str) -> Optional[MakerBlock]:
    if basis == "undetermined":
        if raw is not None:
            raise Refusal(
                "invalid_maker",
                "basis undetermined records no maker; omit maker and use qualifier unattributed or unknown_maker.",
                "maker",
            )
        if qualifier not in UNIDENTIFIED_QUALIFIERS:
            raise Refusal(
                "invalid_maker",
                f"basis undetermined pairs with qualifier unattributed or unknown_maker, not {qualifier!r}.",
                "attribution_qualifier",
            )
        return None
    if qualifier in UNIDENTIFIED_QUALIFIERS:
        raise Refusal(
            "invalid_maker",
            f"qualifier {qualifier!r} requires basis 'undetermined' and no maker block.",
            "basis",
        )
    if raw is None:
        raise Refusal(
            "invalid_maker",
            f"qualifier {qualifier!r} requires a maker block with display_name and actor_kind.",
            "maker",
        )
    if not isinstance(raw, dict):
        raise Refusal(
            "invalid_maker",
            "maker must be an object with display_name, actor_kind, authority_ids and maker_place.",
            "maker",
        )
    allowed = {"display_name", "actor_kind", "authority_ids", "maker_place"}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise Refusal(
            "invalid_maker",
            f"maker has unknown keys: {', '.join(unknown)}; accepted keys are display_name, actor_kind, authority_ids, maker_place.",
            "maker",
        )
    display_name = raw.get("display_name")
    if not isinstance(display_name, str) or not display_name.strip():
        raise Refusal(
            "invalid_maker", "maker.display_name must be a non-empty string.", "maker.display_name"
        )
    actor_kind = _require_choice(
        raw.get("actor_kind"), "maker.actor_kind", ACTOR_KINDS
    )
    authority_raw = raw.get("authority_ids")
    authority_ids: List[AuthorityId] = []
    if authority_raw is not None:
        if not isinstance(authority_raw, list):
            raise Refusal(
                "invalid_maker",
                "maker.authority_ids must be an array of objects with scheme and value.",
                "maker.authority_ids",
            )
        for index, entry in enumerate(authority_raw):
            where = f"maker.authority_ids[{index}]"
            if not isinstance(entry, dict):
                raise Refusal(
                    "invalid_maker",
                    f"{where} must be an object with scheme and value.",
                    where,
                )
            extra = sorted(set(entry) - {"scheme", "value"})
            if extra:
                raise Refusal(
                    "invalid_maker",
                    f"{where} has unknown keys: {', '.join(extra)}; accepted keys are scheme and value.",
                    where,
                )
            scheme = _require_choice(entry.get("scheme"), f"{where}.scheme", AUTHORITY_SCHEMES)
            value = entry.get("value")
            if not isinstance(value, str) or not value.strip():
                raise Refusal(
                    "invalid_maker", f"{where}.value must be a non-empty string.", f"{where}.value"
                )
            authority_ids.append(AuthorityId(scheme=scheme, value=value))
    return MakerBlock(
        display_name=display_name,
        actor_kind=actor_kind,
        authority_ids=authority_ids,
        maker_place=_optional_str(raw.get("maker_place"), "maker.maker_place"),
    )


def _citation_model(raw, basis: str, now_instant: str) -> Optional[Citation]:
    if basis != "documented_source":
        if raw is not None:
            raise Refusal(
                "unexpected_citation",
                f"basis {basis!r} records no citation; omit citation or use basis 'documented_source' with a SourceArchive check.",
                "citation",
            )
        return None
    if not isinstance(raw, dict):
        raise Refusal(
            "incomplete_citation",
            "basis documented_source requires source_reference, source_revision_id, anchor_type, page_or_image_anchor, citation_check_reference and checked_at from SourceArchive.",
            "citation",
        )
    unknown = sorted(set(raw) - set(CITATION_FIELDS))
    if unknown:
        raise Refusal(
            "incomplete_citation",
            f"citation has unknown keys: {', '.join(unknown)}; accepted keys are {', '.join(CITATION_FIELDS)}.",
            "citation",
        )
    values: Dict[str, str] = {}
    for field in CITATION_FIELDS:
        value = raw.get(field)
        if not isinstance(value, str) or not value.strip():
            raise Refusal(
                "incomplete_citation",
                f"basis documented_source requires citation.{field}; accepted values are non-empty strings transcribed from SourceArchive.",
                f"citation.{field}",
            )
        values[field] = value
    anchor_type = _require_choice(values["anchor_type"], "citation.anchor_type", ANCHOR_TYPES)
    checked = _instant(values["checked_at"], "citation.checked_at")
    now = _instant(now_instant, "current_time")
    if checked > now:
        raise Refusal(
            "future_citation_check",
            f"citation.checked_at {values['checked_at']} is later than the console clock {now_instant}; a citation check cannot be dated in the future.",
            "citation.checked_at",
        )
    return Citation(
        source_reference=values["source_reference"],
        source_revision_id=values["source_revision_id"],
        anchor_type=anchor_type,
        page_or_image_anchor=values["page_or_image_anchor"],
        citation_check_reference=values["citation_check_reference"],
        checked_at=values["checked_at"],
    )


# --------------------------------------------------------------------------- #
# Opening fixtures
# --------------------------------------------------------------------------- #


_OPENING_OBJECT_ROWS = [
    {
        "object_number": "PAHM 1938.14.2",
        "department_code": "MAR",
        "object_name": "gill-net boat model",
        "title": "Two-masted gill-net boat",
        "brief_description": "Rigged model of a Port Agnes gill-net boat, built to the maker's own lines.",
        "production": {
            "date_display": "c. 1908",
            "date_earliest": "1907-01-01",
            "date_latest": "1909-12-31",
            "date_qualifier": "circa",
            "place_name": "Port Agnes, Minnesota",
            "place_authority_id": None,
            "culture_or_period": None,
        },
        "materials_and_technique": ["white oak", "galvanized steel", "cotton netting"],
        "dimensions": [
            {
                "part": "overall",
                "height": 42.5,
                "width": 61.0,
                "depth": 14.0,
                "diameter": None,
                "unit": "cm",
            }
        ],
        "provenance_summary": "Built by the maker's family, Port Agnes; transferred to the museum, 1938.",
        "ownership_entries": [
            {
                "sequence": 1,
                "date_from": "1908-01-01",
                "date_to": None,
                "display_date": "1908",
                "holder_name": "Bergström family, Port Agnes",
                "note": None,
            }
        ],
        "credit_line": "Gift of the Bergström family, 1938",
        "rights_statement_uri": "http://rightsstatements.org/vocab/InC/1.0/",
        "rights_holder": "CityMuseum, Port Agnes",
        "ownership_basis": "permanent_collection",
        "loan_reference": None,
        "loan_reference_recorded_at": None,
    },
    {
        "object_number": "PAHM 1951.7.1",
        "department_code": "MAR",
        "object_name": "fish-house beam scale",
        "title": "Fish-house beam scale",
        "brief_description": "Cast-iron beam scale used to weigh lake trout at the Third Street fish house.",
        "production": {
            "date_display": "1911",
            "date_earliest": "1911-01-01",
            "date_latest": "1911-12-31",
            "date_qualifier": "exact",
            "place_name": "Port Agnes, Minnesota",
            "place_authority_id": None,
            "culture_or_period": None,
        },
        "materials_and_technique": ["cast iron", "brass"],
        "dimensions": [
            {
                "part": "beam",
                "height": None,
                "width": 96.0,
                "depth": None,
                "diameter": None,
                "unit": "cm",
            }
        ],
        "provenance_summary": "Used at the Third Street fish house until 1949; gift of the Port Agnes Fishermen's Co-operative, 1951.",
        "ownership_entries": [
            {
                "sequence": 1,
                "date_from": "1911-01-01",
                "date_to": "1949-12-31",
                "display_date": "1911-1949",
                "holder_name": "Port Agnes Fishermen's Co-operative",
                "note": None,
            }
        ],
        "credit_line": "Gift of the Port Agnes Fishermen's Co-operative, 1951",
        "rights_statement_uri": "http://rightsstatements.org/vocab/InC/1.0/",
        "rights_holder": "CityMuseum, Port Agnes",
        "ownership_basis": "permanent_collection",
        "loan_reference": None,
        "loan_reference_recorded_at": None,
    },
    {
        "object_number": "PAHM 1972.3.11",
        "department_code": "DOC",
        "object_name": "harbor chart",
        "title": "Port Agnes harbor chart, 1908",
        "brief_description": "Ink-on-linen chart of the harbor with the coal dock and both piers.",
        "production": {
            "date_display": "1908",
            "date_earliest": "1908-01-01",
            "date_latest": "1908-12-31",
            "date_qualifier": "exact",
            "place_name": "Port Agnes, Minnesota",
            "place_authority_id": None,
            "culture_or_period": None,
        },
        "materials_and_technique": ["ink on linen"],
        "dimensions": [
            {
                "part": "sheet",
                "height": 68.0,
                "width": 104.0,
                "depth": None,
                "diameter": None,
                "unit": "cm",
            }
        ],
        "provenance_summary": "Transferred from the Port Agnes Harbor Commission offices, 1972.",
        "ownership_entries": [],
        "credit_line": "Transfer from the Port Agnes Harbor Commission, 1972",
        "rights_statement_uri": "http://rightsstatements.org/vocab/NoC-US/1.0/",
        "rights_holder": None,
        "ownership_basis": "permanent_collection",
        "loan_reference": None,
        "loan_reference_recorded_at": None,
    },
    {
        "object_number": "PAHM 1963.2.7",
        "department_code": "ART",
        "object_name": "painting",
        "title": "View of Port Agnes Harbor",
        "brief_description": "Harbor with coal dock and fish tugs, oil on canvas.",
        "production": {
            "date_display": "c. 1908",
            "date_earliest": "1907-01-01",
            "date_latest": "1909-12-31",
            "date_qualifier": "circa",
            "place_name": "Port Agnes, Minnesota",
            "place_authority_id": None,
            "culture_or_period": None,
        },
        "materials_and_technique": ["oil on canvas"],
        "dimensions": [
            {
                "part": "support",
                "height": 61.0,
                "width": 91.5,
                "depth": None,
                "diameter": None,
                "unit": "cm",
            }
        ],
        "provenance_summary": "Ahlgren collection, Duluth, by 1930; on loan to CityMuseum for Working Water, 2026.",
        "ownership_entries": [
            {
                "sequence": 1,
                "date_from": "1930-01-01",
                "date_to": None,
                "display_date": "by 1930",
                "holder_name": "Ahlgren collection, Duluth",
                "note": None,
            }
        ],
        "credit_line": "Lent by the Ahlgren collection, Duluth",
        "rights_statement_uri": "http://rightsstatements.org/vocab/InC/1.0/",
        "rights_holder": "Ahlgren collection, Duluth",
        "ownership_basis": "loan_in",
        "loan_reference": "LOAN-2026-0042",
        "loan_reference_recorded_at": CURRENT_INSTANT,
    },
    {
        "object_number": "PAHM 1921.5.3",
        "department_code": "PHO",
        "object_name": "photograph",
        "title": "Fish tug crew at the coal dock",
        "brief_description": "Gelatin silver print of a fish tug crew unloading at the coal dock.",
        "production": {
            "date_display": "c. 1915",
            "date_earliest": "1913-01-01",
            "date_latest": "1917-12-31",
            "date_qualifier": "circa",
            "place_name": "Port Agnes, Minnesota",
            "place_authority_id": None,
            "culture_or_period": None,
        },
        "materials_and_technique": ["gelatin silver print"],
        "dimensions": [
            {
                "part": "image",
                "height": 12.0,
                "width": 17.0,
                "depth": None,
                "diameter": None,
                "unit": "cm",
            }
        ],
        "provenance_summary": "Found in the Harbor Commission photograph file; accessioned 1921.",
        "ownership_entries": [],
        "credit_line": "CityMuseum collection, transferred 1921",
        "rights_statement_uri": "http://rightsstatements.org/vocab/NoC-US/1.0/",
        "rights_holder": None,
        "ownership_basis": "permanent_collection",
        "loan_reference": None,
        "loan_reference_recorded_at": None,
    },
]

_OPENING_ATTRIBUTION_ROWS = [
    {
        "object_number": "PAHM 1938.14.2",
        "attribution_version": 1,
        "maker": {
            "display_name": "Bergström, Sofia",
            "actor_kind": "person",
            "authority_ids": [{"scheme": "ULAN", "value": "500123456"}],
            "maker_place": "Port Agnes, Minnesota",
        },
        "attribution_qualifier": "attributed_to",
        "date_display": "c. 1908",
        "date_earliest": "1907-01-01",
        "date_latest": "1909-12-31",
        "date_qualifier": "circa",
        "place_name": "Port Agnes, Minnesota",
        "basis": "documented_source",
        "citation": {
            "source_reference": "Port Agnes Harbor Commission Annual Report 1908",
            "source_revision_id": "SRC-1908-AR-rev1",
            "anchor_type": "page",
            "page_or_image_anchor": "p. 14",
            "citation_check_reference": "CHK-2026-0031",
            "checked_at": CURRENT_INSTANT,
        },
        "reason_code": "new_research",
        "note": "Attribution taken from the 1908 commission report.",
    },
    {
        "object_number": "PAHM 1951.7.1",
        "attribution_version": 1,
        "maker": {
            "display_name": "Halvorsen, Martin",
            "actor_kind": "person",
            "authority_ids": [{"scheme": "LOCNAF", "value": "n 2026 12345"}],
            "maker_place": "Port Agnes, Minnesota",
        },
        "attribution_qualifier": "attributed_to",
        "date_display": "1911",
        "date_earliest": "1911-01-01",
        "date_latest": "1911-12-31",
        "date_qualifier": "exact",
        "place_name": "Port Agnes, Minnesota",
        "basis": "documented_source",
        "citation": {
            "source_reference": "Port Agnes Trades Gazette, 12 May 1911",
            "source_revision_id": "SRC-1911-TG-rev1",
            "anchor_type": "page",
            "page_or_image_anchor": "p. 3",
            "citation_check_reference": "CHK-2026-0032",
            "checked_at": CURRENT_INSTANT,
        },
        "reason_code": "new_research",
        "note": "Scale maker named in the 1911 trades notice.",
    },
    {
        "object_number": "PAHM 1972.3.11",
        "attribution_version": 1,
        "maker": {
            "display_name": "Port Agnes Harbor Commission",
            "actor_kind": "organization",
            "authority_ids": [],
            "maker_place": "Port Agnes, Minnesota",
        },
        "attribution_qualifier": "attributed_to",
        "date_display": "1908",
        "date_earliest": "1908-01-01",
        "date_latest": "1908-12-31",
        "date_qualifier": "exact",
        "place_name": "Port Agnes, Minnesota",
        "basis": "documented_source",
        "citation": {
            "source_reference": "Port Agnes Harbor Commission Annual Report 1908",
            "source_revision_id": "SRC-1908-AR-rev1",
            "anchor_type": "image",
            "page_or_image_anchor": "plate 2",
            "citation_check_reference": "CHK-2026-0033",
            "checked_at": CURRENT_INSTANT,
        },
        "reason_code": "new_research",
        "note": "Chart reproduced as plate 2 of the commission report.",
    },
    {
        "object_number": "PAHM 1963.2.7",
        "attribution_version": 1,
        "maker": {
            "display_name": "Lindqvist, Anders",
            "actor_kind": "person",
            "authority_ids": [{"scheme": "ULAN", "value": "500123457"}],
            "maker_place": "Port Agnes, Minnesota",
        },
        "attribution_qualifier": "attributed_to",
        "date_display": "c. 1908",
        "date_earliest": "1907-01-01",
        "date_latest": "1909-12-31",
        "date_qualifier": "circa",
        "place_name": "Port Agnes, Minnesota",
        "basis": "documented_source",
        "citation": {
            "source_reference": "Port Agnes Harbor Commission Annual Report 1908",
            "source_revision_id": "SRC-1908-AR-rev1",
            "anchor_type": "page",
            "page_or_image_anchor": "p. 14",
            "citation_check_reference": "CHK-2026-0031",
            "checked_at": CURRENT_INSTANT,
        },
        "reason_code": "new_research",
        "note": "Attribution taken from the 1908 commission report.",
    },
    {
        "object_number": "PAHM 1921.5.3",
        "attribution_version": 1,
        "maker": None,
        "attribution_qualifier": "unknown_maker",
        "date_display": "c. 1915",
        "date_earliest": "1913-01-01",
        "date_latest": "1917-12-31",
        "date_qualifier": "circa",
        "place_name": "Port Agnes, Minnesota",
        "basis": "undetermined",
        "citation": None,
        "reason_code": "collection_review",
        "note": "No photographer credited on the print; attribution kept undetermined.",
    },
]


def _opening_departments() -> Dict[str, Department]:
    return {entry["department_code"]: Department(**entry) for entry in DEPARTMENTS}


def _opening_objects() -> Dict[str, ObjectRecord]:
    rows: Dict[str, ObjectRecord] = {}
    for row in _OPENING_OBJECT_ROWS:
        record = ObjectRecord(
            **row,
            status="catalogued",
            current_attribution_version=1,
            attribution_version_count=1,
            created_at=CURRENT_INSTANT,
            updated_at=CURRENT_INSTANT,
            catalogued_at=CURRENT_INSTANT,
        )
        rows[record.object_number] = record
    return rows


def _opening_attributions() -> Dict[str, AttributionVersion]:
    rows: Dict[str, AttributionVersion] = {}
    for row in _OPENING_ATTRIBUTION_ROWS:
        version = AttributionVersion(
            **row, status="current", recorded_at=CURRENT_INSTANT, recorded_by=REGISTRAR
        )
        rows[f"{version.object_number}#{version.attribution_version}"] = version
    return rows


def _opening_events() -> Dict[str, ObjectEvent]:
    rows: Dict[str, ObjectEvent] = {}
    for index, row in enumerate(_OPENING_ATTRIBUTION_ROWS, start=1):
        rows[f"EVT-{index}"] = ObjectEvent(
            event_id=index,
            object_number=row["object_number"],
            attribution_version=row["attribution_version"],
            event_type="catalogued",
            at=CURRENT_INSTANT,
            actor=REGISTRAR,
            reason_code=row["reason_code"],
            note=None,
            changed_fields=[],
        )
    return rows


def _opening_vocabularies() -> Dict[str, ReferenceVocabulary]:
    rows = {
        "object_statuses": OBJECT_STATUSES,
        "attribution_statuses": ATTRIBUTION_STATUSES,
        "attribution_bases": ATTRIBUTION_BASES,
        "attribution_qualifiers": ATTRIBUTION_QUALIFIERS,
        "attribution_reason_codes": ATTRIBUTION_REASON_CODES,
        "retirement_reason_codes": RETIREMENT_REASON_CODES,
        "void_reason_codes": VOID_REASON_CODES,
        "date_qualifiers": DATE_QUALIFIERS,
        "dimension_units": DIMENSION_UNITS,
        "authority_schemes": AUTHORITY_SCHEMES,
        "actor_kinds": ACTOR_KINDS,
        "anchor_types": ANCHOR_TYPES,
        "event_types": EVENT_TYPES,
        "rights_statements": RIGHTS_STATEMENTS,
        "ownership_bases": OWNERSHIP_BASES,
        "detail_fields": DETAIL_FIELDS,
    }
    return {
        name: ReferenceVocabulary(vocabulary_name=name, values=list(values))
        for name, values in rows.items()
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the catalogue state."""

    state = MainModel(**after)
    for key, obj in state.objects.items():
        if obj.object_number != key:
            raise ValueError(
                f"objects['{key}'].object_number is {obj.object_number!r}; a row must be stored under its own object_number."
            )
        if obj.department_code not in state.departments:
            raise ValueError(
                f"objects['{key}'].department_code {obj.department_code!r} names no department; accepted values are {sorted(state.departments)}."
            )
        if obj.status == "catalogued" and obj.rights_statement_uri not in RIGHTS_STATEMENTS:
            raise ValueError(
                f"objects['{key}'].rights_statement_uri {obj.rights_statement_uri!r} is not in the rights catalog; accepted values are {RIGHTS_STATEMENTS}."
            )
        if obj.status == "draft" and obj.attribution_version_count:
            raise ValueError(
                f"objects['{key}'] is a draft with attribution_version_count {obj.attribution_version_count}; a draft records no attribution versions."
            )
        if obj.ownership_basis == "loan_in" and not obj.loan_reference:
            raise ValueError(
                f"objects['{key}'].ownership_basis is 'loan_in' but loan_reference is empty; record the LoanDesk reference or use 'permanent_collection'."
            )
    for key, obj in state.objects.items():
        for former in obj.former_object_numbers:
            replaced = state.objects.get(former)
            if replaced is not None and replaced.status != "retired":
                raise ValueError(
                    f"objects['{key}'].former_object_numbers lists {former!r}, which is still {replaced.status}; only a retired record may be replaced."
                )
    current_versions: Dict[str, int] = {}
    for key, version in state.attribution_versions.items():
        if version.object_number not in state.objects:
            raise ValueError(
                f"attribution_versions['{key}'].object_number {version.object_number!r} names no object; accepted values are {sorted(state.objects)}."
            )
        if version.status == "current":
            if version.object_number in current_versions:
                raise ValueError(
                    f"attribution_versions['{key}'] is current but {version.object_number} already has current version {current_versions[version.object_number]}; exactly one non-void version may be current."
                )
            current_versions[version.object_number] = version.attribution_version
    for key, obj in state.objects.items():
        if obj.current_attribution_version is not None:
            version = state.attribution_versions.get(
                f"{key}#{obj.current_attribution_version}"
            )
            if version is None or version.status != "current":
                raise ValueError(
                    f"objects['{key}'].current_attribution_version is {obj.current_attribution_version} but no current attribution version carries that number; set it to the current version or null."
                )
    for key, revision in state.object_revisions.items():
        if revision.object_number not in state.objects:
            raise ValueError(
                f"object_revisions['{key}'].object_number {revision.object_number!r} names no object; accepted values are {sorted(state.objects)}."
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class CollectionIndex:
    """CityMuseum collections registrar's cataloguing console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #
    def _now(self) -> str:
        return self.config.current_time

    def _attr_key(self, object_number: str, version: int) -> str:
        return f"{object_number}#{version}"

    def _versions_for(self, object_number: str) -> List[AttributionVersion]:
        rows = [
            version
            for version in self.config.attribution_versions.values()
            if version.object_number == object_number
        ]
        return sorted(rows, key=lambda version: version.attribution_version)

    def _version(
        self, object_number: str, version: int
    ) -> Optional[AttributionVersion]:
        return self.config.attribution_versions.get(self._attr_key(object_number, version))

    def _current_version(self, object_number: str) -> Optional[AttributionVersion]:
        obj = self.config.objects.get(object_number)
        if obj is None or obj.current_attribution_version is None:
            return None
        return self._version(object_number, obj.current_attribution_version)

    def _revisions_for(self, object_number: str) -> List[ObjectRevision]:
        rows = [
            revision
            for revision in self.config.object_revisions.values()
            if revision.object_number == object_number
        ]
        return sorted(rows, key=lambda revision: revision.revision_number)

    def _events_for(self, object_number: str) -> List[ObjectEvent]:
        rows = [
            event
            for event in self.config.object_events.values()
            if event.object_number == object_number
        ]
        return sorted(rows, key=lambda event: event.event_id)

    def _next_event_id(self) -> int:
        highest = max((event.event_id for event in self.config.object_events.values()), default=0)
        return max(highest, self.config.object_event_seq) + 1

    def _append_event(
        self,
        object_number: str,
        event_type: str,
        *,
        attribution_version: Optional[int] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
    ) -> ObjectEvent:
        event_id = self._next_event_id()
        event = ObjectEvent(
            event_id=event_id,
            object_number=object_number,
            attribution_version=attribution_version,
            event_type=event_type,
            at=self._now(),
            actor=REGISTRAR,
            reason_code=reason_code,
            note=note,
            changed_fields=list(changed_fields or []),
        )
        self.config.object_events[f"EVT-{event_id}"] = event
        self.config.object_event_seq = event_id
        return event

    def _find_object(self, value) -> ObjectRecord:
        try:
            normalized = _norm_object_number(value)
        except Refusal:
            raise Refusal(
                "object_not_found",
                "object_number must be a string object number such as 'PAHM 1938.14.2'.",
                "object_number",
            )
        obj = self.config.objects.get(normalized)
        if obj is not None:
            return obj
        for other in self.config.objects.values():
            if normalized in other.former_object_numbers:
                raise Refusal(
                    "object_not_found",
                    f"No object is recorded under {normalized}; that number is recorded as a former number of {other.object_number}.",
                    "object_number",
                )
        raise Refusal(
            "object_not_found",
            f"No object is recorded under {normalized}.",
            "object_number",
        )

    def _validate_candidate(self, objects: Dict[str, ObjectRecord]) -> None:
        """Validate the complete candidate state before installing a write."""
        before = self.config.model_dump()
        after = self.config.model_dump()
        after["objects"] = {
            key: value.model_dump() for key, value in objects.items()
        }
        try:
            validate_authoring(before, after, "advance")
        except ValueError as exc:
            raise Refusal("state_invariant", str(exc))

    def _dept_payload(self, department: Department) -> dict:
        live = sum(
            1
            for obj in self.config.objects.values()
            if obj.department_code == department.department_code
            and obj.status == "catalogued"
        )
        return {
            "department_code": department.department_code,
            "name": department.name,
            "description": department.description,
            "collecting_scope": department.collecting_scope,
            "is_active": department.is_active,
            "live_object_count": live,
        }

    def _maker_payload(self, maker: Optional[MakerBlock]) -> Optional[dict]:
        if maker is None:
            return None
        return {
            "display_name": maker.display_name,
            "actor_kind": maker.actor_kind,
            "authority_ids": [
                {"scheme": entry.scheme, "value": entry.value}
                for entry in maker.authority_ids
            ],
            "maker_place": maker.maker_place,
        }

    def _citation_payload(self, citation: Optional[Citation]) -> Optional[dict]:
        if citation is None:
            return None
        return {field: getattr(citation, field) for field in CITATION_FIELDS}

    def _attribution_payload(self, version: AttributionVersion) -> dict:
        return {
            "object_number": version.object_number,
            "attribution_version": version.attribution_version,
            "maker": self._maker_payload(version.maker),
            "attribution_qualifier": version.attribution_qualifier,
            "date_display": version.date_display,
            "date_earliest": version.date_earliest,
            "date_latest": version.date_latest,
            "date_qualifier": version.date_qualifier,
            "place_name": version.place_name,
            "place_authority_id": version.place_authority_id,
            "culture_or_period": version.culture_or_period,
            "basis": version.basis,
            "citation": self._citation_payload(version.citation),
            "reason_code": version.reason_code,
            "note": version.note,
            "status": version.status,
            "supersedes_version": version.supersedes_version,
            "superseded_by_version": version.superseded_by_version,
            "voided_at": version.voided_at,
            "void_reason_code": version.void_reason_code,
            "void_note": version.void_note,
            "recorded_at": version.recorded_at,
            "recorded_by": version.recorded_by,
        }

    def _attribution_summary(self, version: AttributionVersion) -> dict:
        return {
            "attribution_version": version.attribution_version,
            "maker_display_name": (
                version.maker.display_name if version.maker else None
            ),
            "attribution_qualifier": version.attribution_qualifier,
            "status": version.status,
            "basis": version.basis,
            "reason_code": version.reason_code,
            "recorded_at": version.recorded_at,
        }

    def _event_payload(self, event: ObjectEvent) -> dict:
        return {
            "event_id": event.event_id,
            "object_number": event.object_number,
            "attribution_version": event.attribution_version,
            "event_type": event.event_type,
            "at": event.at,
            "actor": event.actor,
            "reason_code": event.reason_code,
            "note": event.note,
            "changed_fields": list(event.changed_fields),
        }

    def _attribution_state(self, object_number: str) -> str:
        versions = self._versions_for(object_number)
        if not versions:
            return "none"
        if any(version.status == "current" for version in versions):
            return "current"
        if any(version.status == "void" for version in versions):
            return "has_voided"
        if any(version.status == "superseded" for version in versions):
            return "superseded"
        return "none"

    def _object_payload(self, obj: ObjectRecord, include_events: bool = False) -> dict:
        payload = obj.model_dump()
        replacement = None
        for other in sorted(
            self.config.objects.values(), key=lambda row: row.object_number
        ):
            if (
                other.object_number != obj.object_number
                and obj.object_number in other.former_object_numbers
            ):
                replacement = {
                    "object_number": other.object_number,
                    "status": other.status,
                    "object_name": other.object_name,
                }
                break
        payload["replaced_by"] = replacement
        payload["attribution_versions"] = [
            self._attribution_summary(version)
            for version in self._versions_for(obj.object_number)
        ]
        payload["detail_revision_count"] = len(self._revisions_for(obj.object_number))
        result: Dict[str, object] = {"object": payload}
        if include_events:
            result["events"] = [
                self._event_payload(event) for event in self._events_for(obj.object_number)
            ]
        return result

    def _build_version(
        self,
        object_number: str,
        version_number: int,
        *,
        maker: Optional[MakerBlock],
        attribution_qualifier: str,
        date_display: Optional[str],
        date_earliest: Optional[str],
        date_latest: Optional[str],
        date_qualifier: str,
        place_name: Optional[str],
        place_authority_id: Optional[str],
        culture_or_period: Optional[str],
        basis: str,
        citation: Optional[Citation],
        reason_code: str,
        note: Optional[str],
        status: str,
        supersedes_version: Optional[int],
    ) -> AttributionVersion:
        return AttributionVersion(
            object_number=object_number,
            attribution_version=version_number,
            maker=maker,
            attribution_qualifier=attribution_qualifier,
            date_display=date_display,
            date_earliest=date_earliest,
            date_latest=date_latest,
            date_qualifier=date_qualifier,
            place_name=place_name,
            place_authority_id=place_authority_id,
            culture_or_period=culture_or_period,
            basis=basis,
            citation=citation,
            reason_code=reason_code,
            note=note,
            status=status,
            supersedes_version=supersedes_version,
            recorded_at=self._now(),
            recorded_by=REGISTRAR,
        )

    # ------------------------------------------------------------------ #
    # reference data and department browse
    # ------------------------------------------------------------------ #

    @tool
    def get_reference_data(self) -> dict:
        """Returns the console clock context and every closed vocabulary a write validates against.

        Args:
            None.

        Returns:
            Dict with current_time (ISO 8601 instant with offset), time_zone, instant_format and
            vocabularies: departments, statuses, qualifiers, reason codes, rights statements,
            date qualifiers, units, authority schemes, actor kinds, anchor types and event types.
        """
        vocabularies = {
            name: list(entry.values) for name, entry in self.config.vocabularies.items()
        }
        vocabularies["departments"] = [
            {"department_code": dept.department_code, "name": dept.name}
            for dept in sorted(
                self.config.departments.values(), key=lambda d: d.department_code
            )
        ]
        return {
            "current_time": self.config.current_time,
            "time_zone": TIME_ZONE,
            "instant_format": "ISO 8601 instant with UTC offset, e.g. 2026-07-20T14:00:00+00:00",
            "vocabularies": vocabularies,
        }

    @tool
    def list_departments(self, is_active: Optional[bool] = None) -> dict:
        """Lists curatorial departments ordered by code, each with a live catalogued-object count.

        Args:
            is_active: When supplied, returns only departments whose active flag equals it;
                omit to return active and inactive departments alike.

        Returns:
            Dict with departments (department_code, name, description, collecting_scope,
            is_active, live_object_count) and total. The code is what searches and object
            writes require.
        """
        if is_active is not None and not isinstance(is_active, bool):
            return {
                "error": {
                    "code": "invalid_argument",
                    "message": "is_active must be true or false.",
                    "field": "is_active",
                }
            }
        rows = [
            self._dept_payload(department)
            for department in sorted(
                self.config.departments.values(), key=lambda d: d.department_code
            )
            if is_active is None or department.is_active == is_active
        ]
        return {"departments": rows, "total": len(rows)}

    @tool
    def save_department(
        self,
        department_code: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        collecting_scope: Optional[str] = None,
        is_active: Optional[bool] = None,
    ) -> dict:
        """Creates a curatorial department or corrects its name, description, scope or active flag.

        The code is trimmed and upper-cased, then used as an immutable key: renaming never
        changes the code that objects and downstream citations refer to. Omitted fields are
        retained on correction; name is required when creating.

        Args:
            department_code: Stable key of 2-4 letters, e.g. 'MAR'.
            name: Display name, e.g. 'Maritime History'.
            description: Short description shown in browse.
            collecting_scope: Free-text statement of what the department collects.
            is_active: Whether the department is collecting; defaults to true at creation.

        Returns:
            Dict with department (code, name, description, collecting_scope, is_active,
            live_object_count) as stored.
        """
        try:
            if not isinstance(department_code, str):
                raise Refusal(
                    "invalid_department_code",
                    "department_code must be 2-4 letters, e.g. 'MAR'.",
                    "department_code",
                )
            code = department_code.strip().upper()
            if not DEPARTMENT_CODE_RE.match(code):
                raise Refusal(
                    "invalid_department_code",
                    "department_code must be 2-4 letters after trimming, e.g. 'MAR'.",
                    "department_code",
                )
            for label, value in (
                ("name", name),
                ("description", description),
                ("collecting_scope", collecting_scope),
            ):
                if value is not None and (not isinstance(value, str) or not value.strip()):
                    raise Refusal(
                        "invalid_department_field",
                        f"{label} must be a non-empty string when supplied.",
                        label,
                    )
            if is_active is not None and not isinstance(is_active, bool):
                raise Refusal(
                    "invalid_department_field", "is_active must be true or false.", "is_active"
                )
            existing = self.config.departments.get(code)
            if existing is None:
                if name is None:
                    raise Refusal(
                        "missing_department_name",
                        f"name is required when creating department {code}, e.g. 'Maritime History'.",
                        "name",
                    )
                record = Department(
                    department_code=code,
                    name=name,
                    description=description if description is not None else "",
                    collecting_scope=(
                        collecting_scope if collecting_scope is not None else ""
                    ),
                    is_active=True if is_active is None else is_active,
                )
            else:
                record = existing.model_copy(
                    update={
                        "name": name if name is not None else existing.name,
                        "description": (
                            description if description is not None else existing.description
                        ),
                        "collecting_scope": (
                            collecting_scope
                            if collecting_scope is not None
                            else existing.collecting_scope
                        ),
                        "is_active": (
                            is_active if is_active is not None else existing.is_active
                        ),
                    }
                )
            self.config.departments[code] = record
            return {"department": self._dept_payload(record)}
        except Refusal as exc:
            return exc.payload

    @tool
    def check_object_number(self, object_number: str) -> dict:
        """Checks a proposed object number for format and existing use without reserving it.

        The value is trimmed, internal whitespace is collapsed and the letter prefix is
        upper-cased before checking. A malformed proposal is reported with is_valid_format
        false rather than refused.

        Args:
            object_number: The proposed number, e.g. 'PAHM 1908.4.1'.

        Returns:
            Dict with proposed, normalized, is_valid_format, format_message, is_in_use,
            in_use_by (object_number, status, object_name) and is_former_number_of naming
            the replacement record that lists this number as replaced, even when the retired
            record itself is still in the catalogue; nothing is reserved.
        """
        try:
            normalized = _norm_object_number(object_number)
        except Refusal as exc:
            return exc.payload
        is_valid = bool(OBJECT_NUMBER_RE.match(normalized))
        existing = self.config.objects.get(normalized)
        in_use_by = None
        if existing is not None:
            in_use_by = {
                "object_number": existing.object_number,
                "status": existing.status,
                "object_name": existing.object_name,
            }
        former_of = None
        for other in sorted(
            self.config.objects.values(), key=lambda obj: obj.object_number
        ):
            if (
                other.object_number != normalized
                and normalized in other.former_object_numbers
            ):
                former_of = {
                    "object_number": other.object_number,
                    "status": other.status,
                    "object_name": other.object_name,
                }
                break
        return {
            "proposed": object_number,
            "normalized": normalized,
            "is_valid_format": is_valid,
            "format_message": (
                None
                if is_valid
                else "object_number must look like 'PAHM 1938.14.2': 2-6 letters, one space, a four-digit year, then dot-separated numbers."
            ),
            "is_in_use": existing is not None,
            "in_use_by": in_use_by,
            "is_former_number_of": former_of,
            "reserved": False,
        }

    @tool
    def search_objects(
        self,
        query: Optional[str] = None,
        department_code: Optional[str] = None,
        object_name: Optional[str] = None,
        object_number_prefix: Optional[str] = None,
        date_from: Annotated[str, Field(json_schema_extra={"format": "date"})] = None,
        date_to: Annotated[str, Field(json_schema_extra={"format": "date"})] = None,
        ownership_basis: Optional[
            Literal["permanent_collection", "loan_in"]
        ] = None,
        attribution_status: Optional[
            Literal["current", "superseded", "has_voided", "none"]
        ] = None,
        has_loan_reference: Optional[bool] = None,
        status: Literal["catalogued", "draft", "retired"] = "catalogued",
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Searches the catalogue and returns identity rows a curator can cite downstream.

        Free text matches object number, title, object name, description, materials, provenance
        and the current attribution's maker and place, case-insensitively; filters combine with
        AND. Drafts are excluded unless status is 'draft'; retired objects are excluded unless
        requested. An inverted date window is refused.

        Args:
            query: Free text to match.
            department_code: One department code from list_departments, e.g. 'MAR'.
            object_name: Exact controlled object name, e.g. 'gill-net boat model'.
            object_number_prefix: Match numbers beginning with this value, e.g. 'PAHM 1938'.
            date_from: Earliest production date bound to match (YYYY-MM-DD); rows whose
                date_latest is on or after it.
            date_to: Latest production date bound to match (YYYY-MM-DD); rows whose
                date_earliest is on or before it.
            ownership_basis: 'permanent_collection' or 'loan_in'.
            attribution_status: 'current', 'superseded', 'has_voided' or 'none'.
            has_loan_reference: true only objects with a recorded loan_reference, false only those without.
            status: Object status filter; defaults to 'catalogued'.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 25.

        Returns:
            Dict with results (object_number, department_code, object_name, title,
            maker_display_name, attribution_version, attribution_status, ownership_basis,
            loan_reference, rights_statement_uri, status), page, page_size, total, has_more.
        """
        try:
            for label, value in (
                ("query", query),
                ("department_code", department_code),
                ("object_name", object_name),
                ("object_number_prefix", object_number_prefix),
            ):
                if value is not None and not isinstance(value, str):
                    raise Refusal(
                        "invalid_argument", f"{label} must be a string when supplied.", label
                    )
            if ownership_basis is not None:
                _require_choice(ownership_basis, "ownership_basis", OWNERSHIP_BASES)
            if attribution_status is not None:
                _require_choice(
                    attribution_status,
                    "attribution_status",
                    ["current", "superseded", "has_voided", "none"],
                )
            _require_choice(status, "status", OBJECT_STATUSES)
            if has_loan_reference is not None and not isinstance(has_loan_reference, bool):
                raise Refusal(
                    "invalid_argument",
                    "has_loan_reference must be true or false when supplied.",
                    "has_loan_reference",
                )
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise Refusal("invalid_page", "page must be an integer of 1 or more.", "page")
            if (
                isinstance(page_size, bool)
                or not isinstance(page_size, int)
                or page_size < 1
                or page_size > 100
            ):
                raise Refusal(
                    "invalid_page_size", "page_size must be an integer from 1 to 100.", "page_size"
                )
            start = _iso_date(date_from, "date_from") if date_from is not None else None
            end = _iso_date(date_to, "date_to") if date_to is not None else None
            if start and end and start > end:
                raise Refusal(
                    "invalid_date_range",
                    "date_from must not be later than date_to.",
                    "date_from",
                )
            prefix = None
            if object_number_prefix is not None:
                prefix = " ".join(object_number_prefix.split())
                head, separator, rest = prefix.partition(" ")
                prefix = head.upper() + separator + rest
            needle = query.strip().lower() if query else None
            dept_filter = None
            if department_code is not None:
                dept_filter = department_code.strip().upper()
                if not DEPARTMENT_CODE_RE.match(dept_filter):
                    raise Refusal(
                        "invalid_department_code",
                        "department_code must be 2-4 letters, e.g. 'MAR'.",
                        "department_code",
                    )
            rows: List[dict] = []
            for obj in sorted(
                self.config.objects.values(), key=lambda row: row.object_number
            ):
                if obj.status != status:
                    continue
                if dept_filter is not None and obj.department_code != dept_filter:
                    continue
                if object_name is not None and obj.object_name != object_name:
                    continue
                if prefix is not None and not obj.object_number.startswith(prefix):
                    continue
                if ownership_basis is not None and obj.ownership_basis != ownership_basis:
                    continue
                if has_loan_reference is not None:
                    if bool(obj.loan_reference) != has_loan_reference:
                        continue
                if start is not None or end is not None:
                    latest = obj.production.date_latest if obj.production else None
                    earliest = obj.production.date_earliest if obj.production else None
                    if start is not None and (latest is None or latest < start.isoformat()):
                        continue
                    if end is not None and (earliest is None or earliest > end.isoformat()):
                        continue
                versions = self._versions_for(obj.object_number)
                if attribution_status is not None:
                    has_current = any(v.status == "current" for v in versions)
                    has_void = any(v.status == "void" for v in versions)
                    has_nonvoid = any(v.status != "void" for v in versions)
                    if attribution_status == "current" and not has_current:
                        continue
                    if attribution_status == "superseded" and (has_current or not has_nonvoid):
                        continue
                    if attribution_status == "has_voided" and not has_void:
                        continue
                    if attribution_status == "none" and versions:
                        continue
                if needle is not None:
                    current = self._current_version(obj.object_number)
                    haystack = [
                        obj.object_number,
                        obj.object_name,
                        obj.title or "",
                        obj.brief_description or "",
                        obj.provenance_summary or "",
                        " ".join(obj.materials_and_technique),
                        current.maker.display_name if current and current.maker else "",
                        current.place_name if current and current.place_name else "",
                    ]
                    if not any(needle in part.lower() for part in haystack):
                        continue
                current = self._current_version(obj.object_number)
                rows.append(
                    {
                        "object_number": obj.object_number,
                        "department_code": obj.department_code,
                        "object_name": obj.object_name,
                        "title": obj.title,
                        "maker_display_name": (
                            current.maker.display_name if current and current.maker else None
                        ),
                        "attribution_version": obj.current_attribution_version,
                        "attribution_status": self._attribution_state(obj.object_number),
                        "ownership_basis": obj.ownership_basis,
                        "loan_reference": obj.loan_reference,
                        "rights_statement_uri": obj.rights_statement_uri,
                        "status": obj.status,
                    }
                )
            total = len(rows)
            offset = (page - 1) * page_size
            window = rows[offset : offset + page_size]
            return {
                "results": window,
                "page": page,
                "page_size": page_size,
                "total": total,
                "has_more": offset + page_size < total,
            }
        except Refusal as exc:
            return exc.payload

    @tool
    def get_object(self, object_number: str, include_events: bool = False) -> dict:
        """Reads one complete object record by its stable object number.

        Drafts and retired objects are readable here. An unknown number, or a number recorded as
        a former number of another record, is refused with a message naming the replacement.

        Args:
            object_number: The stable object number, e.g. 'PAHM 1938.14.2'.
            include_events: When true, also returns the append-only events array; defaults to false.

        Returns:
            Dict with object (identity, description, production date group, materials,
            dimensions, provenance, rights, ownership basis, loan reference, status, current
            attribution version, attribution_versions summaries, detail_revision_count, and
            replaced_by naming the record that lists this number as replaced, null when none)
            and, when requested, events.
        """
        try:
            if include_events is not None and not isinstance(include_events, bool):
                raise Refusal(
                    "invalid_argument",
                    "include_events must be true or false.",
                    "include_events",
                )
            obj = self._find_object(object_number)
            return self._object_payload(obj, include_events=bool(include_events))
        except Refusal as exc:
            return exc.payload

    @tool
    def get_attribution_version(self, object_number: str, attribution_version: int) -> dict:
        """Reads one exact object_number + attribution_version pair, including its status.

        A superseded or voided version is returned in full with its replacement or void details,
        so a downstream member can detect that the version it cited is no longer current.

        Args:
            object_number: The object whose version is read.
            attribution_version: Integer version number, starting at 1.

        Returns:
            Dict with attribution (every recorded field, citation block, status, supersedes and
            superseded_by, void details, recorded_at, recorded_by) and is_citable, true only
            when the version is current.
        """
        try:
            obj = self._find_object(object_number)
            if isinstance(attribution_version, bool) or not isinstance(
                attribution_version, int
            ):
                raise Refusal(
                    "attribution_version_not_found",
                    "attribution_version must be an integer version number starting at 1.",
                    "attribution_version",
                )
            version = self._version(obj.object_number, attribution_version)
            if version is None:
                raise Refusal(
                    "attribution_version_not_found",
                    f"{obj.object_number} has no attribution version {attribution_version}.",
                    "attribution_version",
                )
            return {
                "attribution": self._attribution_payload(version),
                "is_citable": version.status == "current",
            }
        except Refusal as exc:
            return exc.payload

    @tool
    def list_attribution_versions(
        self,
        object_number: str,
        status: Optional[Literal["current", "superseded", "void"]] = None,
    ) -> dict:
        """Lists one object's attribution versions newest-first with their status and citation.

        A former attribution stays visible rather than disappearing. Drafts, catalogued and
        retired objects are all readable.

        Args:
            object_number: The object whose attribution history is listed.
            status: Optional filter: 'current', 'superseded' or 'void'.

        Returns:
            Dict with object_number, current_attribution_version (null when every version is
            void), versions rows (version, maker_display_name, qualifier, status, basis, reason
            code, citation reference and revision, superseded_by, void reason, recorded_at,
            is_citable) and total.
        """
        try:
            if status is not None:
                _require_choice(status, "status", ATTRIBUTION_STATUSES)
            obj = self._find_object(object_number)
            versions = sorted(
                self._versions_for(obj.object_number),
                key=lambda version: version.attribution_version,
                reverse=True,
            )
            rows = [
                {
                    "attribution_version": version.attribution_version,
                    "maker_display_name": (
                        version.maker.display_name if version.maker else None
                    ),
                    "attribution_qualifier": version.attribution_qualifier,
                    "status": version.status,
                    "basis": version.basis,
                    "reason_code": version.reason_code,
                    "citation_source_reference": (
                        version.citation.source_reference if version.citation else None
                    ),
                    "citation_source_revision_id": (
                        version.citation.source_revision_id if version.citation else None
                    ),
                    "superseded_by_version": version.superseded_by_version,
                    "void_reason_code": version.void_reason_code,
                    "recorded_at": version.recorded_at,
                    "is_citable": version.status == "current",
                }
                for version in versions
                if status is None or version.status == status
            ]
            return {
                "object_number": obj.object_number,
                "current_attribution_version": obj.current_attribution_version,
                "versions": rows,
                "total": len(rows),
            }
        except Refusal as exc:
            return exc.payload

    @tool
    def list_object_revisions(self, object_number: str) -> dict:
        """Reads one object's non-attribution detail corrections newest-first.

        Args:
            object_number: The object whose detail revision chain is read.

        Returns:
            Dict with object_number, revisions (revision_number, changed_fields, snapshot of the
            stored values, reason_code, note, recorded_at, recorded_by) and total; an object
            with no corrections returns an empty array.
        """
        try:
            obj = self._find_object(object_number)
            revisions = sorted(
                self._revisions_for(obj.object_number),
                key=lambda revision: revision.revision_number,
                reverse=True,
            )
            rows = [
                {
                    "revision_number": revision.revision_number,
                    "changed_fields": list(revision.changed_fields),
                    "snapshot": {
                        key: value
                        for key, value in revision.snapshot.model_dump().items()
                        if key in revision.changed_fields
                    },
                    "reason_code": revision.reason_code,
                    "note": revision.note,
                    "recorded_at": revision.recorded_at,
                    "recorded_by": revision.recorded_by,
                }
                for revision in revisions
            ]
            return {
                "object_number": obj.object_number,
                "revisions": rows,
                "total": len(rows),
            }
        except Refusal as exc:
            return exc.payload

    @tool
    def list_object_events(
        self,
        object_number: str,
        event_type: Optional[
            Literal[
                "draft_created",
                "draft_replaced",
                "draft_discarded",
                "catalogued",
                "details_revised",
                "attribution_revised",
                "attribution_voided",
                "retired",
                "restored",
            ]
        ] = None,
        date_from: Annotated[str, Field(json_schema_extra={"format": "date"})] = None,
        date_to: Annotated[str, Field(json_schema_extra={"format": "date"})] = None,
    ) -> dict:
        """Lists one object's append-only audit events in recording order.

        Args:
            object_number: The object whose events are listed.
            event_type: Optional filter such as 'attribution_revised' or 'retired'.
            date_from: Earliest event date to include (YYYY-MM-DD).
            date_to: Latest event date to include (YYYY-MM-DD).

        Returns:
            Dict with object_number, events (event_id, attribution_version, event_type, at,
            actor, reason_code, note, changed_fields) and total.
        """
        try:
            if event_type is not None:
                _require_choice(event_type, "event_type", EVENT_TYPES)
            start = _iso_date(date_from, "date_from") if date_from is not None else None
            end = _iso_date(date_to, "date_to") if date_to is not None else None
            if start and end and start > end:
                raise Refusal(
                    "invalid_date_range",
                    "date_from must not be later than date_to.",
                    "date_from",
                )
            obj = self._find_object(object_number)
            rows = []
            for event in self._events_for(obj.object_number):
                if event_type is not None and event.event_type != event_type:
                    continue
                day = event.at[:10]
                if start is not None and day < start.isoformat():
                    continue
                if end is not None and day > end.isoformat():
                    continue
                rows.append(self._event_payload(event))
            return {
                "object_number": obj.object_number,
                "events": rows,
                "total": len(rows),
            }
        except Refusal as exc:
            return exc.payload

    # ------------------------------------------------------------------ #
    # draft lifecycle
    # ------------------------------------------------------------------ #

    @tool
    def save_object_draft(
        self,
        object_number: str,
        department_code: str,
        object_name: str,
        title: Optional[str] = None,
        brief_description: Optional[str] = None,
        production: Optional[Dict[str, str]] = None,
        materials_and_technique: Optional[List[str]] = None,
        dimensions: Optional[List[Dict[str, Union[str, int, float]]]] = None,
        provenance_summary: Optional[str] = None,
        ownership_entries: Optional[List[Dict[str, Union[str, int]]]] = None,
        credit_line: Optional[str] = None,
        rights_statement_uri: Optional[str] = None,
        rights_holder: Optional[str] = None,
        ownership_basis: Literal["permanent_collection", "loan_in"] = "permanent_collection",
        loan_reference: Optional[str] = None,
    ) -> dict:
        """Creates or replaces an unsent draft object that cannot yet be cited downstream.

        A draft is invisible to default search. Supplied fields replace stored values and omitted
        fields are retained; a number already carried by a catalogued or retired record, or listed
        as another record's former number, is refused. A loan_in draft may be saved without a
        loan_reference but cannot then be catalogued.

        Args:
            object_number: Proposed permanent number, e.g. 'PAHM 2026.1.1'; reuse of a draft's
                own number replaces that draft.
            department_code: Owning department code from list_departments.
            object_name: Controlled object name, e.g. 'net-mending needle'.
            title: The object's own title, if it has one.
            brief_description: Short catalogue description.
            production: Date group with keys date_display, date_earliest, date_latest,
                date_qualifier, place_name, place_authority_id, culture_or_period.
            materials_and_technique: Ordered material statements, e.g. ['white oak'].
            dimensions: Objects with keys part, height, width, depth, diameter, unit (cm|mm|in).
            provenance_summary: Free-text provenance statement.
            ownership_entries: Objects with keys sequence, date_from, date_to, display_date,
                holder_name, note; gaps are normal and never filled in.
            credit_line: Credit line as it must appear on a label.
            rights_statement_uri: One URI from the rights catalog; required before cataloguing.
            rights_holder: Named rights holder, when known.
            ownership_basis: 'permanent_collection' (default) or 'loan_in'.
            loan_reference: Opaque LoanDesk reference transcribed for a loan_in object.

        Returns:
            Dict with object: the stored draft including object_number, status 'draft', fields and
            timestamps; publish it with catalogue_object once complete.
        """
        try:
            normalized = _norm_object_number(object_number)
            if not OBJECT_NUMBER_RE.match(normalized):
                raise Refusal(
                    "invalid_object_number",
                    "object_number must look like 'PAHM 1938.14.2': 2-6 letters, one space, a four-digit year, then dot-separated numbers.",
                    "object_number",
                )
            if not isinstance(department_code, str) or not department_code.strip():
                raise Refusal(
                    "missing_department", "department_code is required.", "department_code"
                )
            dept_code = department_code.strip().upper()
            if dept_code not in self.config.departments:
                raise Refusal(
                    "unknown_department",
                    f"department_code {dept_code!r} names no department; accepted codes are {sorted(self.config.departments)}.",
                    "department_code",
                )
            if not isinstance(object_name, str) or not object_name.strip():
                raise Refusal("missing_object_name", "object_name is required.", "object_name")
            _require_choice(ownership_basis, "ownership_basis", OWNERSHIP_BASES)
            existing = self.config.objects.get(normalized)
            if existing is not None and existing.status != "draft":
                raise Refusal(
                    "object_number_in_use",
                    f"{normalized} is already a {existing.status} object and cannot be overwritten by a draft.",
                    "object_number",
                )
            for other in self.config.objects.values():
                if other is not existing and normalized in other.former_object_numbers:
                    raise Refusal(
                        "object_number_in_use",
                        f"{normalized} is recorded as a former number of {other.object_number} and cannot be reused.",
                        "object_number",
                    )
            now = self._now()
            if existing is None:
                data: Dict[str, object] = {
                    "object_number": normalized,
                    "former_object_numbers": [],
                    "department_code": dept_code,
                    "object_name": object_name,
                    "title": None,
                    "brief_description": None,
                    "production": None,
                    "materials_and_technique": [],
                    "dimensions": [],
                    "provenance_summary": None,
                    "ownership_entries": [],
                    "credit_line": None,
                    "rights_statement_uri": None,
                    "rights_holder": None,
                    "ownership_basis": "permanent_collection",
                    "loan_reference": None,
                    "loan_reference_recorded_at": None,
                    "status": "draft",
                    "current_attribution_version": None,
                    "attribution_version_count": 0,
                    "catalogued_at": None,
                    "retired_at": None,
                    "retirement_reason_code": None,
                    "retirement_note": None,
                    "created_at": now,
                    "updated_at": now,
                }
            else:
                data = existing.model_dump()
                data["department_code"] = dept_code
                data["object_name"] = object_name
            changed: List[str] = ["department_code", "object_name"]
            if title is not None:
                data["title"] = _require_str(title, "title")
                changed.append("title")
            if brief_description is not None:
                data["brief_description"] = _require_str(
                    brief_description, "brief_description"
                )
                changed.append("brief_description")
            if production is not None:
                data["production"] = _production_model(production).model_dump()
                changed.append("production")
            if materials_and_technique is not None:
                if not isinstance(materials_and_technique, list) or not all(
                    isinstance(item, str) for item in materials_and_technique
                ):
                    raise Refusal(
                        "invalid_materials",
                        "materials_and_technique must be an array of strings.",
                        "materials_and_technique",
                    )
                data["materials_and_technique"] = list(materials_and_technique)
                changed.append("materials_and_technique")
            if dimensions is not None:
                data["dimensions"] = [
                    row.model_dump() for row in _dimension_models(dimensions) or []
                ]
                changed.append("dimensions")
            if provenance_summary is not None:
                data["provenance_summary"] = _require_str(
                    provenance_summary, "provenance_summary"
                )
                changed.append("provenance_summary")
            if ownership_entries is not None:
                data["ownership_entries"] = [
                    row.model_dump() for row in _ownership_models(ownership_entries) or []
                ]
                changed.append("ownership_entries")
            if credit_line is not None:
                data["credit_line"] = _require_str(credit_line, "credit_line")
                changed.append("credit_line")
            if rights_statement_uri is not None:
                data["rights_statement_uri"] = _require_choice(
                    rights_statement_uri, "rights_statement_uri", RIGHTS_STATEMENTS
                )
                changed.append("rights_statement_uri")
            if rights_holder is not None:
                data["rights_holder"] = _require_str(rights_holder, "rights_holder")
                changed.append("rights_holder")
            if ownership_basis != data.get("ownership_basis"):
                changed.append("ownership_basis")
            data["ownership_basis"] = ownership_basis
            if loan_reference is not None:
                if not isinstance(loan_reference, str) or not loan_reference.strip():
                    raise Refusal(
                        "invalid_loan_reference",
                        "loan_reference must be a non-empty string transcribed from LoanDesk.",
                        "loan_reference",
                    )
                if loan_reference != data.get("loan_reference"):
                    data["loan_reference"] = loan_reference
                    data["loan_reference_recorded_at"] = now
                    changed.append("loan_reference")
            if ownership_basis == "permanent_collection":
                if data.get("loan_reference") is not None:
                    changed.append("loan_reference")
                data["loan_reference"] = None
                data["loan_reference_recorded_at"] = None
            data["updated_at"] = now
            record = ObjectRecord(**data)
            self.config.objects[normalized] = record
            self._append_event(
                normalized,
                "draft_created" if existing is None else "draft_replaced",
                reason_code=None,
                changed_fields=sorted(set(changed)),
            )
            return {"object": record.model_dump()}
        except Refusal as exc:
            return exc.payload

    @tool
    def discard_object_draft(self, object_number: str) -> dict:
        """Deletes a never-catalogued draft and frees its number for a later record.

        This is the only way to clear a wrongly started draft. A catalogued object is corrected by
        revise_object_details and a retired one by restore_object, so both are refused here.

        Args:
            object_number: The draft to delete; it must currently be in status 'draft'.

        Returns:
            Dict with object_number, discarded true, status_before 'draft' and discarded_at; the
            number is free for a later save_object_draft.
        """
        try:
            obj = self._find_object(object_number)
            if obj.status != "draft":
                raise Refusal(
                    "not_a_draft",
                    f"{obj.object_number} is {obj.status}; correct it with revise_object_details or retire_object instead of discarding it.",
                    "object_number",
                )
            discarded_at = self._now()
            event_id = self._next_event_id()
            del self.config.objects[obj.object_number]
            event = ObjectEvent(
                event_id=event_id,
                object_number=obj.object_number,
                attribution_version=None,
                event_type="draft_discarded",
                at=discarded_at,
                actor=REGISTRAR,
                reason_code=None,
                note=None,
                changed_fields=[],
            )
            self.config.object_events[f"EVT-{event_id}"] = event
            self.config.object_event_seq = event_id
            return {
                "object_number": obj.object_number,
                "discarded": True,
                "status_before": "draft",
                "discarded_at": discarded_at,
            }
        except Refusal as exc:
            return exc.payload

    @tool
    def catalogue_object(
        self,
        object_number: str,
        attribution_qualifier: Literal[
            "attributed_to",
            "workshop_of",
            "circle_of",
            "follower_of",
            "school_of",
            "after",
            "unattributed",
            "unknown_maker",
        ],
        basis: Literal["documented_source", "curatorial_convention", "undetermined"],
        reason_code: Literal[
            "new_research",
            "source_correction",
            "cataloguing_error",
            "connoisseurship_review",
            "former_attribution_confirmed",
            "collection_review",
        ],
        maker: Optional[Dict[str, Union[str, List[Dict[str, str]]]]] = None,
        date_display: Optional[str] = None,
        date_earliest: Annotated[str, Field(json_schema_extra={"format": "date"})] = None,
        date_latest: Annotated[str, Field(json_schema_extra={"format": "date"})] = None,
        date_qualifier: Literal[
            "exact", "circa", "before", "after", "range", "period", "unknown"
        ] = "unknown",
        place_name: Optional[str] = None,
        place_authority_id: Optional[str] = None,
        culture_or_period: Optional[str] = None,
        citation: Optional[Dict[str, str]] = None,
        note: Optional[str] = None,
        former_object_numbers: Optional[List[str]] = None,
    ) -> dict:
        """Publishes a complete draft and records its first, citable attribution version.

        The draft must carry a department, an object name and a rights statement from the closed
        catalog, and a loan_in draft must already carry its LoanDesk loan_reference. Basis
        documented_source requires the full SourceArchive citation block; curatorial_convention
        and undetermined record no citation. Each former_object_numbers entry must currently be a
        retired object number.

        Args:
            object_number: The draft to publish; it must currently be in status 'draft'.
            attribution_qualifier: One of attributed_to, workshop_of, circle_of, follower_of,
                school_of, after, unattributed, unknown_maker.
            basis: documented_source, curatorial_convention or undetermined.
            reason_code: Why version 1 is recorded, e.g. 'new_research' or 'collection_review'.
            maker: Block with display_name, actor_kind (person, organization, unidentified,
                unknown), authority_ids [{scheme, value}] and maker_place; omit for unattributed
                or unknown_maker.
            date_display: Attributed date as catalogued, e.g. 'c. 1908'.
            date_earliest: ISO 8601 earliest bound (YYYY-MM-DD).
            date_latest: ISO 8601 latest bound (YYYY-MM-DD); not earlier than date_earliest.
            date_qualifier: exact, circa, before, after, range, period or unknown.
            place_name: Place of production as attributed.
            place_authority_id: External TGN or local place id, stored as a string.
            culture_or_period: Culture or period as attributed.
            citation: SourceArchive transcription with source_reference, source_revision_id,
                anchor_type (page|image), page_or_image_anchor, citation_check_reference,
                checked_at; required exactly when basis is documented_source.
            note: Free-text note recorded with the version.
            former_object_numbers: Numbers of retired records this record replaces.

        Returns:
            Dict with object (status 'catalogued', current_attribution_version 1 and related
            identity fields) and attribution (the frozen version 1). Carry object_number plus
            attribution_version downstream.
        """
        try:
            obj = self._find_object(object_number)
            if obj.status != "draft":
                raise Refusal(
                    "object_not_a_draft",
                    f"{obj.object_number} is {obj.status}; only a draft can be catalogued.",
                    "object_number",
                )
            if obj.department_code not in self.config.departments:
                raise Refusal(
                    "missing_department",
                    f"{obj.object_number}.department_code {obj.department_code!r} names no department; accepted codes are {sorted(self.config.departments)}.",
                    "department_code",
                )
            if not obj.object_name or not obj.object_name.strip():
                raise Refusal(
                    "missing_object_name",
                    f"{obj.object_number} has no object_name; save the draft with a controlled name first.",
                    "object_name",
                )
            if obj.rights_statement_uri not in RIGHTS_STATEMENTS:
                raise Refusal(
                    "missing_rights_statement",
                    f"{obj.object_number} has no rights statement from the closed catalog; record one with save_object_draft before cataloguing.",
                    "rights_statement_uri",
                )
            if obj.ownership_basis == "loan_in" and not obj.loan_reference:
                raise Refusal(
                    "missing_loan_reference",
                    f"{obj.object_number} is loan_in without a loan_reference; record the LoanDesk reference with save_object_draft before cataloguing.",
                    "loan_reference",
                )
            _require_choice(attribution_qualifier, "attribution_qualifier", ATTRIBUTION_QUALIFIERS)
            _require_choice(basis, "basis", ATTRIBUTION_BASES)
            _require_choice(reason_code, "reason_code", ATTRIBUTION_REASON_CODES)
            _require_choice(date_qualifier, "date_qualifier", DATE_QUALIFIERS)
            date_display = _check_display_date(date_display, "date_display")
            maker_model = _maker_model(maker, attribution_qualifier, basis)
            citation_model = _citation_model(citation, basis, self._now())
            earliest = _iso_date(date_earliest, "date_earliest") if date_earliest else None
            latest = _iso_date(date_latest, "date_latest") if date_latest else None
            if earliest and latest and earliest > latest:
                raise Refusal(
                    "invalid_date_range",
                    "date_earliest must not be later than date_latest.",
                    "date_earliest",
                )
            formers: List[str] = []
            if former_object_numbers is not None:
                if not isinstance(former_object_numbers, list):
                    raise Refusal(
                        "invalid_former_object_numbers",
                        "former_object_numbers must be an array of object numbers.",
                        "former_object_numbers",
                    )
                for entry in former_object_numbers:
                    former = _norm_object_number(entry)
                    replaced = self.config.objects.get(former)
                    if replaced is None:
                        raise Refusal(
                            "unknown_former_object_number",
                            f"former_object_numbers entry {former!r} names no object; only a retired record can be replaced.",
                            "former_object_numbers",
                        )
                    if replaced.status != "retired":
                        raise Refusal(
                            "former_object_number_not_retired",
                            f"former_object_numbers entry {former!r} is {replaced.status}; retire it with retire_object before listing it as replaced.",
                            "former_object_numbers",
                        )
                    if former == obj.object_number:
                        raise Refusal(
                            "invalid_former_object_numbers",
                            "former_object_numbers cannot include the object's own number.",
                            "former_object_numbers",
                        )
                    formers.append(former)
            now = self._now()
            version = self._build_version(
                obj.object_number,
                1,
                maker=maker_model,
                attribution_qualifier=attribution_qualifier,
                date_display=date_display,
                date_earliest=earliest.isoformat() if earliest else None,
                date_latest=latest.isoformat() if latest else None,
                date_qualifier=date_qualifier,
                place_name=place_name,
                place_authority_id=place_authority_id,
                culture_or_period=culture_or_period,
                basis=basis,
                citation=citation_model,
                reason_code=reason_code,
                note=note,
                status="current",
                supersedes_version=None,
            )
            updated = obj.model_copy(
                update={
                    "status": "catalogued",
                    "former_object_numbers": formers,
                    "current_attribution_version": 1,
                    "attribution_version_count": 1,
                    "catalogued_at": now,
                    "updated_at": now,
                }
            )
            candidate = ObjectRecord(**updated.model_dump())
            self.config.objects[obj.object_number] = candidate
            self.config.attribution_versions[
                self._attr_key(obj.object_number, 1)
            ] = version
            self._append_event(
                obj.object_number,
                "catalogued",
                attribution_version=1,
                reason_code=reason_code,
                note=note,
                changed_fields=[],
            )
            return {
                "object": {
                    "object_number": candidate.object_number,
                    "status": candidate.status,
                    "department_code": candidate.department_code,
                    "object_name": candidate.object_name,
                    "rights_statement_uri": candidate.rights_statement_uri,
                    "ownership_basis": candidate.ownership_basis,
                    "loan_reference": candidate.loan_reference,
                    "current_attribution_version": candidate.current_attribution_version,
                    "attribution_version_count": candidate.attribution_version_count,
                    "former_object_numbers": list(candidate.former_object_numbers),
                    "catalogued_at": candidate.catalogued_at,
                },
                "attribution": self._attribution_payload(version),
            }
        except Refusal as exc:
            return exc.payload

    @tool
    def revise_object_details(
        self,
        object_number: str,
        reason_code: Literal[
            "new_research",
            "source_correction",
            "cataloguing_error",
            "connoisseurship_review",
            "former_attribution_confirmed",
            "collection_review",
        ],
        note: Optional[str] = None,
        department_code: Optional[str] = None,
        object_name: Optional[str] = None,
        title: Optional[str] = _UNSET,
        brief_description: Optional[str] = None,
        production: Optional[Dict[str, str]] = None,
        materials_and_technique: Optional[List[str]] = None,
        dimensions: Optional[List[Dict[str, Union[str, int, float]]]] = None,
        provenance_summary: Optional[str] = None,
        ownership_entries: Optional[List[Dict[str, Union[str, int]]]] = None,
        credit_line: Optional[str] = None,
        rights_statement_uri: Optional[str] = None,
        rights_holder: Optional[str] = None,
        ownership_basis: Optional[Literal["permanent_collection", "loan_in"]] = None,
        loan_reference: Optional[str] = None,
        former_object_numbers: Optional[List[str]] = None,
    ) -> dict:
        """Corrects catalogue description fields on a catalogued object as a new detail revision.

        Supplied fields replace stored values and omitted fields are retained; attribution versions
        are never touched, so a version cited downstream stays exactly as recorded. The object
        number cannot be changed here. Switching to loan_in needs a loan_reference already stored
        or supplied; switching to permanent_collection clears the loan reference and its instant.

        Args:
            object_number: The catalogued object to correct.
            reason_code: Why the correction is recorded, e.g. 'cataloguing_error'.
            note: Free-text explanation of the correction.
            department_code: Corrected owning department code from list_departments.
            object_name: Corrected controlled object name.
            title: Corrected title; pass null to clear it, omit to retain the stored title.
            brief_description: Corrected short description.
            production: Corrected date group with date_display, date_earliest, date_latest,
                date_qualifier, place_name, place_authority_id, culture_or_period.
            materials_and_technique: Replacement ordered list of material statements.
            dimensions: Replacement list of objects with part, height, width, depth, diameter, unit.
            provenance_summary: Corrected provenance statement.
            ownership_entries: Replacement ownership statements with sequence, date_from,
                date_to, display_date, holder_name, note.
            credit_line: Corrected credit line.
            rights_statement_uri: Corrected rights URI from the closed catalog.
            rights_holder: Corrected rights holder.
            ownership_basis: permanent_collection or loan_in.
            loan_reference: Opaque LoanDesk reference; required when switching to loan_in unless
                one is already stored.
            former_object_numbers: Replacement list of replaced numbers, each a retired object number.

        Returns:
            Dict with object (status, department, rights, ownership basis, loan reference,
            current_attribution_version, updated_at) and revision (revision_number, changed_fields,
            snapshot, reason_code, recorded_at).
        """
        try:
            obj = self._find_object(object_number)
            if obj.status != "catalogued":
                raise Refusal(
                    "object_not_catalogued",
                    f"{obj.object_number} is {obj.status}; edit a draft with save_object_draft, or restore a retired object before revising it.",
                    "object_number",
                )
            _require_choice(reason_code, "reason_code", ATTRIBUTION_REASON_CODES)
            data = obj.model_dump()
            changed: List[str] = []
            if department_code is not None:
                if not isinstance(department_code, str) or not department_code.strip():
                    raise Refusal(
                        "missing_department", "department_code must be a department code.", "department_code"
                    )
                dept_code = department_code.strip().upper()
                if dept_code not in self.config.departments:
                    raise Refusal(
                        "unknown_department",
                        f"department_code {dept_code!r} names no department; accepted codes are {sorted(self.config.departments)}.",
                        "department_code",
                    )
                if dept_code != data["department_code"]:
                    data["department_code"] = dept_code
                    changed.append("department_code")
            if object_name is not None:
                if not isinstance(object_name, str) or not object_name.strip():
                    raise Refusal(
                        "missing_object_name", "object_name must be a non-empty string.", "object_name"
                    )
                if object_name != data["object_name"]:
                    data["object_name"] = object_name
                    changed.append("object_name")
            if title is not _UNSET:
                if title is not None:
                    _require_str(title, "title")
                if title != data.get("title"):
                    data["title"] = title
                    changed.append("title")
            if brief_description is not None:
                value = _require_str(brief_description, "brief_description")
                if value != data.get("brief_description"):
                    data["brief_description"] = value
                    changed.append("brief_description")
            if production is not None:
                model = _production_model(production)
                if model.model_dump() != data.get("production"):
                    data["production"] = model.model_dump()
                    changed.append("production")
            if materials_and_technique is not None:
                if not isinstance(materials_and_technique, list) or not all(
                    isinstance(item, str) for item in materials_and_technique
                ):
                    raise Refusal(
                        "invalid_materials",
                        "materials_and_technique must be an array of strings.",
                        "materials_and_technique",
                    )
                if list(materials_and_technique) != data.get("materials_and_technique"):
                    data["materials_and_technique"] = list(materials_and_technique)
                    changed.append("materials_and_technique")
            if dimensions is not None:
                rows = [row.model_dump() for row in _dimension_models(dimensions) or []]
                if rows != data.get("dimensions"):
                    data["dimensions"] = rows
                    changed.append("dimensions")
            if provenance_summary is not None:
                value = _require_str(provenance_summary, "provenance_summary")
                if value != data.get("provenance_summary"):
                    data["provenance_summary"] = value
                    changed.append("provenance_summary")
            if ownership_entries is not None:
                rows = [row.model_dump() for row in _ownership_models(ownership_entries) or []]
                if rows != data.get("ownership_entries"):
                    data["ownership_entries"] = rows
                    changed.append("ownership_entries")
            if credit_line is not None:
                value = _require_str(credit_line, "credit_line")
                if value != data.get("credit_line"):
                    data["credit_line"] = value
                    changed.append("credit_line")
            if rights_statement_uri is not None:
                value = _require_choice(
                    rights_statement_uri, "rights_statement_uri", RIGHTS_STATEMENTS
                )
                if value != data.get("rights_statement_uri"):
                    data["rights_statement_uri"] = value
                    changed.append("rights_statement_uri")
            if rights_holder is not None:
                value = _require_str(rights_holder, "rights_holder")
                if value != data.get("rights_holder"):
                    data["rights_holder"] = value
                    changed.append("rights_holder")
            now = self._now()
            if loan_reference is not None:
                if not isinstance(loan_reference, str) or not loan_reference.strip():
                    raise Refusal(
                        "invalid_loan_reference",
                        "loan_reference must be a non-empty string transcribed from LoanDesk.",
                        "loan_reference",
                    )
                if loan_reference != data.get("loan_reference"):
                    data["loan_reference"] = loan_reference
                    data["loan_reference_recorded_at"] = now
                    changed.append("loan_reference")
            if ownership_basis is not None:
                _require_choice(ownership_basis, "ownership_basis", OWNERSHIP_BASES)
                if ownership_basis != data.get("ownership_basis"):
                    data["ownership_basis"] = ownership_basis
                    changed.append("ownership_basis")
            if data.get("ownership_basis") == "loan_in":
                if not data.get("loan_reference"):
                    raise Refusal(
                        "missing_loan_reference",
                        f"{obj.object_number} would be loan_in without a loan_reference; supply the LoanDesk reference or keep ownership_basis permanent_collection.",
                        "loan_reference",
                    )
            else:
                if data.get("loan_reference") is not None:
                    if "loan_reference" not in changed:
                        changed.append("loan_reference")
                    data["loan_reference"] = None
                    data["loan_reference_recorded_at"] = None
            if former_object_numbers is not None:
                if not isinstance(former_object_numbers, list):
                    raise Refusal(
                        "invalid_former_object_numbers",
                        "former_object_numbers must be an array of object numbers.",
                        "former_object_numbers",
                    )
                formers: List[str] = []
                for entry in former_object_numbers:
                    former = _norm_object_number(entry)
                    if former == obj.object_number:
                        raise Refusal(
                            "invalid_former_object_numbers",
                            "former_object_numbers cannot include the object's own number.",
                            "former_object_numbers",
                        )
                    replaced = self.config.objects.get(former)
                    if replaced is None or replaced.status != "retired":
                        raise Refusal(
                            "former_object_number_not_retired",
                            f"former_object_numbers entry {former!r} is not a retired object; only a retired record can be listed as replaced.",
                            "former_object_numbers",
                        )
                    formers.append(former)
                if formers != list(data.get("former_object_numbers") or []):
                    data["former_object_numbers"] = formers
                    changed.append("former_object_numbers")
            if not changed:
                raise Refusal(
                    "no_changes",
                    f"No supplied field differs from {obj.object_number}; supply at least one corrected value.",
                    None,
                )
            data["updated_at"] = now
            candidate = ObjectRecord(**data)
            snapshot = {
                field: data.get(field) for field in changed if field in DETAIL_FIELDS
            }
            revision_number = len(self._revisions_for(obj.object_number)) + 1
            revision = ObjectRevision(
                object_number=obj.object_number,
                revision_number=revision_number,
                changed_fields=sorted(changed),
                snapshot=snapshot,
                reason_code=reason_code,
                note=note,
                recorded_at=now,
                recorded_by=REGISTRAR,
            )
            self.config.objects[obj.object_number] = candidate
            self.config.object_revisions[
                f"{obj.object_number}#{revision_number}"
            ] = revision
            self.config.detail_revision_seq = max(
                self.config.detail_revision_seq, revision_number
            )
            self._append_event(
                obj.object_number,
                "details_revised",
                reason_code=reason_code,
                note=note,
                changed_fields=sorted(changed),
            )
            return {
                "object": {
                    "object_number": candidate.object_number,
                    "status": candidate.status,
                    "department_code": candidate.department_code,
                    "rights_statement_uri": candidate.rights_statement_uri,
                    "ownership_basis": candidate.ownership_basis,
                    "loan_reference": candidate.loan_reference,
                    "loan_reference_recorded_at": candidate.loan_reference_recorded_at,
                    "current_attribution_version": candidate.current_attribution_version,
                    "attribution_version_count": candidate.attribution_version_count,
                    "updated_at": candidate.updated_at,
                },
                "revision": {
                    "revision_number": revision.revision_number,
                    "changed_fields": list(revision.changed_fields),
                    "snapshot": {
                        key: value
                        for key, value in revision.snapshot.model_dump().items()
                        if key in revision.changed_fields
                    },
                    "reason_code": revision.reason_code,
                    "recorded_at": revision.recorded_at,
                },
            }
        except Refusal as exc:
            return exc.payload

    @tool
    def revise_attribution(
        self,
        object_number: str,
        attribution_qualifier: Literal[
            "attributed_to",
            "workshop_of",
            "circle_of",
            "follower_of",
            "school_of",
            "after",
            "unattributed",
            "unknown_maker",
        ],
        basis: Literal["documented_source", "curatorial_convention", "undetermined"],
        reason_code: Literal[
            "new_research",
            "source_correction",
            "cataloguing_error",
            "connoisseurship_review",
            "former_attribution_confirmed",
            "collection_review",
        ],
        maker: Optional[Dict[str, Union[str, List[Dict[str, str]]]]] = None,
        date_display: Optional[str] = None,
        date_earliest: Annotated[str, Field(json_schema_extra={"format": "date"})] = None,
        date_latest: Annotated[str, Field(json_schema_extra={"format": "date"})] = None,
        date_qualifier: Literal[
            "exact", "circa", "before", "after", "range", "period", "unknown"
        ] = "unknown",
        place_name: Optional[str] = None,
        place_authority_id: Optional[str] = None,
        culture_or_period: Optional[str] = None,
        citation: Optional[Dict[str, str]] = None,
        note: Optional[str] = None,
        expected_current_version: Optional[int] = None,
    ) -> dict:
        """Records the next attribution version, superseding the current one without altering it.

        The new version becomes current and the previous current version keeps every field and
        citation while being marked superseded. A reissued source is handled by citing the new
        source_revision_id in a new version, never by editing the old one. When every earlier
        version is void, the new version is numbered count+1 and supersedes nothing.

        Args:
            object_number: The catalogued object whose attribution is revised.
            attribution_qualifier: One of attributed_to, workshop_of, circle_of, follower_of,
                school_of, after, unattributed, unknown_maker.
            basis: documented_source (citation required), curatorial_convention or undetermined.
            reason_code: Why the version is recorded, e.g. 'source_correction'.
            maker: Block with display_name, actor_kind, authority_ids [{scheme, value}] and
                maker_place; omit for unattributed or unknown_maker.
            date_display: Attributed date as catalogued, e.g. 'c. 1908'.
            date_earliest: ISO 8601 earliest bound (YYYY-MM-DD).
            date_latest: ISO 8601 latest bound (YYYY-MM-DD); not earlier than date_earliest.
            date_qualifier: exact, circa, before, after, range, period or unknown.
            place_name: Place of production as attributed.
            place_authority_id: External TGN or local place id, stored as a string.
            culture_or_period: Culture or period as attributed.
            citation: SourceArchive transcription with source_reference, source_revision_id,
                anchor_type (page|image), page_or_image_anchor, citation_check_reference and
                checked_at; required exactly when basis is documented_source.
            note: Free-text note recorded with the version.
            expected_current_version: The version the caller believes is current; a mismatch is
                refused as stale so a concurrent change is not silently overwritten.

        Returns:
            Dict with attribution (the new current version), object (object_number,
            current_attribution_version, attribution_version_count) and superseded_version.
        """
        try:
            obj = self._find_object(object_number)
            if obj.status != "catalogued":
                raise Refusal(
                    "object_not_catalogued",
                    f"{obj.object_number} is {obj.status}; only a catalogued object records an attribution revision.",
                    "object_number",
                )
            if expected_current_version is not None:
                if isinstance(expected_current_version, bool) or not isinstance(
                    expected_current_version, int
                ):
                    raise Refusal(
                        "invalid_expected_version",
                        "expected_current_version must be an integer version number.",
                        "expected_current_version",
                    )
                if expected_current_version != obj.current_attribution_version:
                    raise Refusal(
                        "stale_attribution_version",
                        f"expected_current_version {expected_current_version} does not match the current attribution version {obj.current_attribution_version}.",
                        "expected_current_version",
                    )
            _require_choice(attribution_qualifier, "attribution_qualifier", ATTRIBUTION_QUALIFIERS)
            _require_choice(basis, "basis", ATTRIBUTION_BASES)
            _require_choice(reason_code, "reason_code", ATTRIBUTION_REASON_CODES)
            _require_choice(date_qualifier, "date_qualifier", DATE_QUALIFIERS)
            date_display = _check_display_date(date_display, "date_display")
            maker_model = _maker_model(maker, attribution_qualifier, basis)
            citation_model = _citation_model(citation, basis, self._now())
            earliest = _iso_date(date_earliest, "date_earliest") if date_earliest else None
            latest = _iso_date(date_latest, "date_latest") if date_latest else None
            if earliest and latest and earliest > latest:
                raise Refusal(
                    "invalid_date_range",
                    "date_earliest must not be later than date_latest.",
                    "date_earliest",
                )
            current = self._current_version(obj.object_number)
            version_number = obj.attribution_version_count + 1
            if self._version(obj.object_number, version_number) is not None:
                taken = max(
                    version.attribution_version
                    for version in self._versions_for(obj.object_number)
                )
                version_number = taken + 1
            now = self._now()
            version = self._build_version(
                obj.object_number,
                version_number,
                maker=maker_model,
                attribution_qualifier=attribution_qualifier,
                date_display=date_display,
                date_earliest=earliest.isoformat() if earliest else None,
                date_latest=latest.isoformat() if latest else None,
                date_qualifier=date_qualifier,
                place_name=place_name,
                place_authority_id=place_authority_id,
                culture_or_period=culture_or_period,
                basis=basis,
                citation=citation_model,
                reason_code=reason_code,
                note=note,
                status="current",
                supersedes_version=(
                    current.attribution_version if current is not None else None
                ),
            )
            if current is not None:
                self.config.attribution_versions[
                    self._attr_key(obj.object_number, current.attribution_version)
                ] = current.model_copy(
                    update={"status": "superseded", "superseded_by_version": version_number}
                )
            self.config.attribution_versions[
                self._attr_key(obj.object_number, version_number)
            ] = version
            updated = obj.model_copy(
                update={
                    "current_attribution_version": version_number,
                    "attribution_version_count": max(
                        obj.attribution_version_count, version_number
                    ),
                    "updated_at": now,
                }
            )
            self.config.objects[obj.object_number] = ObjectRecord(**updated.model_dump())
            self._append_event(
                obj.object_number,
                "attribution_revised",
                attribution_version=version_number,
                reason_code=reason_code,
                note=note,
                changed_fields=[],
            )
            return {
                "attribution": self._attribution_payload(version),
                "object": {
                    "object_number": obj.object_number,
                    "current_attribution_version": version_number,
                    "attribution_version_count": max(
                        obj.attribution_version_count, version_number
                    ),
                },
                "superseded_version": (
                    current.attribution_version if current is not None else None
                ),
            }
        except Refusal as exc:
            return exc.payload

    @tool
    def void_attribution_version(
        self,
        object_number: str,
        attribution_version: int,
        void_reason_code: Literal[
            "wrong_source", "wrong_anchor", "wrong_maker", "duplicate_record", "data_entry_error"
        ],
        void_note: Optional[str] = None,
    ) -> dict:
        """Marks one recorded attribution version void without deleting it.

        The correction path for a version recorded against the wrong source, anchor or maker. If the
        voided version was current, the highest-numbered non-void version becomes current again and
        its superseded_by_version is cleared; if none remains, the object has no current attribution
        and nothing is citable. A void version stays readable and can never be current again.

        Args:
            object_number: The object whose version is being voided.
            attribution_version: The integer version number to void; it must exist and not be void.
            void_reason_code: wrong_source, wrong_anchor, wrong_maker, duplicate_record or
                data_entry_error.
            void_note: Free-text explanation of why the version is void.

        Returns:
            Dict with attribution (the voided version's status and void details), object
            (current_attribution_version, attribution_version_count) and restored_current_version.
        """
        try:
            obj = self._find_object(object_number)
            if isinstance(attribution_version, bool) or not isinstance(attribution_version, int):
                raise Refusal(
                    "attribution_version_not_found",
                    "attribution_version must be an integer version number.",
                    "attribution_version",
                )
            version = self._version(obj.object_number, attribution_version)
            if version is None:
                raise Refusal(
                    "attribution_version_not_found",
                    f"{obj.object_number} has no attribution version {attribution_version}.",
                    "attribution_version",
                )
            if version.status == "void":
                raise Refusal(
                    "attribution_version_already_void",
                    f"Attribution version {attribution_version} of {obj.object_number} is already void.",
                    "attribution_version",
                )
            _require_choice(void_reason_code, "void_reason_code", VOID_REASON_CODES)
            now = self._now()
            voided = version.model_copy(
                update={
                    "status": "void",
                    "superseded_by_version": None,
                    "voided_at": now,
                    "void_reason_code": void_reason_code,
                    "void_note": void_note,
                }
            )
            was_current = version.status == "current"
            restored_version: Optional[AttributionVersion] = None
            if was_current:
                candidates = [
                    other
                    for other in self._versions_for(obj.object_number)
                    if other.attribution_version != attribution_version
                    and other.status != "void"
                ]
                if candidates:
                    restored_version = max(
                        candidates, key=lambda row: row.attribution_version
                    )
                    self.config.attribution_versions[
                        self._attr_key(
                            obj.object_number, restored_version.attribution_version
                        )
                    ] = restored_version.model_copy(
                        update={"status": "current", "superseded_by_version": None}
                    )
            self.config.attribution_versions[
                self._attr_key(obj.object_number, attribution_version)
            ] = voided
            if was_current:
                new_current = (
                    restored_version.attribution_version
                    if restored_version is not None
                    else None
                )
                updated = obj.model_copy(
                    update={"current_attribution_version": new_current, "updated_at": now}
                )
                self.config.objects[obj.object_number] = ObjectRecord(
                    **updated.model_dump()
                )
            self._append_event(
                obj.object_number,
                "attribution_voided",
                attribution_version=attribution_version,
                reason_code=void_reason_code,
                note=void_note,
                changed_fields=[],
            )
            current_object = self.config.objects[obj.object_number]
            return {
                "attribution": {
                    "object_number": voided.object_number,
                    "attribution_version": voided.attribution_version,
                    "status": voided.status,
                    "superseded_by_version": voided.superseded_by_version,
                    "voided_at": voided.voided_at,
                    "void_reason_code": voided.void_reason_code,
                    "void_note": voided.void_note,
                    "recorded_at": voided.recorded_at,
                },
                "object": {
                    "object_number": current_object.object_number,
                    "current_attribution_version": current_object.current_attribution_version,
                    "attribution_version_count": current_object.attribution_version_count,
                    "citable_attribution": current_object.current_attribution_version
                    is not None,
                },
                "restored_current_version": (
                    restored_version.attribution_version
                    if restored_version is not None
                    else None
                ),
            }
        except Refusal as exc:
            return exc.payload

    @tool
    def retire_object(
        self,
        object_number: str,
        retirement_reason_code: Literal[
            "deaccessioned", "transferred_out", "record_replaced", "registered_in_error"
        ],
        retirement_note: Optional[str] = None,
    ) -> dict:
        """Terminally withdraws a catalogued object from the current catalogue.

        The number stays permanently in use and is never reassigned; every attribution version,
        detail revision and event stays readable. The object drops out of default search and can
        only return through restore_object.

        Args:
            object_number: The catalogued object to retire.
            retirement_reason_code: deaccessioned, transferred_out, record_replaced or
                registered_in_error.
            retirement_note: Free-text explanation retained with the retirement and after any restore.

        Returns:
            Dict with object (object_number, status 'retired', retired_at, retirement reason and
            note, current_attribution_version, attribution_version_count,
            former_object_numbers).
        """
        try:
            obj = self._find_object(object_number)
            if obj.status == "retired":
                raise Refusal(
                    "already_retired", f"{obj.object_number} is already retired.", "object_number"
                )
            if obj.status != "catalogued":
                raise Refusal(
                    "object_not_catalogued",
                    f"{obj.object_number} is a {obj.status}; a draft is discarded with discard_object_draft, not retired.",
                    "object_number",
                )
            _require_choice(
                retirement_reason_code, "retirement_reason_code", RETIREMENT_REASON_CODES
            )
            now = self._now()
            updated = obj.model_copy(
                update={
                    "status": "retired",
                    "retired_at": now,
                    "retirement_reason_code": retirement_reason_code,
                    "retirement_note": retirement_note,
                    "updated_at": now,
                }
            )
            candidate = ObjectRecord(**updated.model_dump())
            self.config.objects[obj.object_number] = candidate
            self._append_event(
                obj.object_number,
                "retired",
                reason_code=retirement_reason_code,
                note=retirement_note,
                changed_fields=[],
            )
            return {
                "object": {
                    "object_number": candidate.object_number,
                    "status": candidate.status,
                    "retired_at": candidate.retired_at,
                    "retirement_reason_code": candidate.retirement_reason_code,
                    "retirement_note": candidate.retirement_note,
                    "current_attribution_version": candidate.current_attribution_version,
                    "attribution_version_count": candidate.attribution_version_count,
                    "former_object_numbers": list(candidate.former_object_numbers),
                }
            }
        except Refusal as exc:
            return exc.payload

    @tool
    def restore_object(self, object_number: str) -> dict:
        """Reverses a mistaken retirement, returning the object to the catalogue unchanged.

        The same object_number and the same current attribution version are kept; no attribution
        version is created or changed. The retirement reason and note stay for audit, and both the
        retired and restored events remain visible. Refused while another record lists this number
        in its former_object_numbers, because a replaced identity cannot be revived beside its
        replacement.

        Args:
            object_number: The retired object to return to the catalogue.

        Returns:
            Dict with object (object_number, status 'catalogued', retired_at null, retained
            retirement reason and note, current_attribution_version,
            attribution_version_count, updated_at).
        """
        try:
            obj = self._find_object(object_number)
            if obj.status != "retired":
                raise Refusal(
                    "not_retired",
                    f"{obj.object_number} is {obj.status}, not retired.",
                    "object_number",
                )
            for other in sorted(
                self.config.objects.values(), key=lambda row: row.object_number
            ):
                if (
                    other.object_number != obj.object_number
                    and obj.object_number in other.former_object_numbers
                ):
                    raise Refusal(
                        "number_replaced",
                        f"{obj.object_number} is recorded as a former number of {other.object_number} ({other.status}); a replaced identity cannot be restored alongside its replacement. Correct the replacement's former_object_numbers with revise_object_details first, or leave this record retired.",
                        "object_number",
                    )
            now = self._now()
            updated = obj.model_copy(
                update={"status": "catalogued", "retired_at": None, "updated_at": now}
            )
            candidate = ObjectRecord(**updated.model_dump())
            self._validate_candidate(
                {**self.config.objects, candidate.object_number: candidate}
            )
            self.config.objects[obj.object_number] = candidate
            self._append_event(
                obj.object_number,
                "restored",
                reason_code=candidate.retirement_reason_code,
                note=candidate.retirement_note,
                changed_fields=[],
            )
            return {
                "object": {
                    "object_number": candidate.object_number,
                    "status": candidate.status,
                    "retired_at": candidate.retired_at,
                    "retirement_reason_code": candidate.retirement_reason_code,
                    "retirement_note": candidate.retirement_note,
                    "current_attribution_version": candidate.current_attribution_version,
                    "attribution_version_count": candidate.attribution_version_count,
                    "updated_at": candidate.updated_at,
                }
            }
        except Refusal as exc:
            return exc.payload


TOOL_CLASS = CollectionIndex

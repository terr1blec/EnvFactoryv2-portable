"""LibraryCatalog — Port Agnes Library's local-history bibliographic catalogue.

Reference librarian's staff console plus public catalogue reads. Holds works,
person-authority records and ISBN-bearing editions with stable identifiers.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (closed vocabularies)
# ---------------------------------------------------------------------------

VARIANT_TYPE_CODES: List[str] = [
    "earlier_name",
    "later_name",
    "married_name",
    "pseudonym",
    "initials_form",
    "transliteration",
    "fuller_form",
    "variant_spelling",
]

IDENTIFIER_SCHEME_CODES: List[str] = [
    "LCCN",
    "ISBN13",
    "ISBN10",
    "ISNI",
    "ORCID",
    "VIAF",
    "LCNAF_URI",
]

RELATOR_ROLE_CODES: List[str] = [
    "author",
    "editor",
    "compiler",
    "translator",
    "illustrator",
    "photographer",
    "contributor",
]

FORM_OF_WORK_CODES: List[str] = [
    "history",
    "local_history",
    "biography",
    "catalogue",
    "directory",
    "atlas",
    "guidebook",
    "exhibition_catalogue",
    "memoir",
]

PUBLICATION_DATE_PRECISIONS: List[str] = ["year", "month", "season", "circa", "unknown"]

PUBLICATION_STATUS_CODES: List[str] = [
    "single_known_date",
    "multiple_dates",
    "questionable",
    "unknown",
    "continuing",
]

LANGUAGE_CODES: List[str] = ["eng", "ger", "swe", "nor", "dan", "fre"]

LOCATION_CODES: List[str] = ["local_history_room", "main_stack"]

LENDING_TERMS: List[str] = ["library_use_only", "circulating"]

RECORD_STATUSES: List[str] = ["provisional", "established", "merged"]

CORRECTION_REASON_CODES: List[str] = [
    "mis_keyed_date",
    "mis_keyed_isbn",
    "wrong_publisher",
    "wrong_creator_order",
    "wrong_work_link",
    "wrong_authorized_form",
    "duplicate_record",
    "not_held",
    "reinstated_in_error",
    "name_variant_added",
    "merged",
]

WITHDRAWAL_REASON_CODES: List[str] = [
    "duplicate_record",
    "recorded_in_error",
    "not_held",
    "superseded",
]

MERGE_REASON_CODES: List[str] = ["duplicate_record", "wrong_authorized_form"]

MATCH_BASES: List[str] = [
    "isbn",
    "author_title_year_publisher",
    "title_year",
    "title_only",
]

EDITION_STATUSES: List[str] = ["active", "withdrawn"]
WORK_STATUSES: List[str] = ["active", "no_longer_used"]
ISBN_FORMS: List[str] = ["isbn13", "isbn10"]
ISBN_STATUSES: List[str] = ["valid", "canceled_or_invalid"]

VOCAB_LABELS: Dict[str, List[str]] = {
    "variant_type_codes": VARIANT_TYPE_CODES,
    "identifier_scheme_codes": IDENTIFIER_SCHEME_CODES,
    "relator_role_codes": RELATOR_ROLE_CODES,
    "form_of_work_codes": FORM_OF_WORK_CODES,
    "publication_date_precisions": PUBLICATION_DATE_PRECISIONS,
    "publication_status_codes": PUBLICATION_STATUS_CODES,
    "language_codes": LANGUAGE_CODES,
    "location_codes": LOCATION_CODES,
    "lending_terms": LENDING_TERMS,
    "record_statuses": RECORD_STATUSES,
    "correction_reason_codes": CORRECTION_REASON_CODES,
    "withdrawal_reason_codes": WITHDRAWAL_REASON_CODES,
    "match_bases": MATCH_BASES,
}

VOCAB_LABEL_TEXT: Dict[str, str] = {
    "earlier_name": "Earlier name",
    "later_name": "Later name",
    "married_name": "Married name",
    "pseudonym": "Pseudonym",
    "initials_form": "Initials form of name",
    "transliteration": "Transliteration",
    "fuller_form": "Fuller form of name",
    "variant_spelling": "Variant spelling",
    "LCCN": "Library of Congress Control Number",
    "ISBN13": "ISBN-13",
    "ISBN10": "ISBN-10",
    "ISNI": "International Standard Name Identifier",
    "ORCID": "Open Researcher and Contributor ID",
    "VIAF": "Virtual International Authority File cluster",
    "LCNAF_URI": "Library of Congress Name Authority File URI",
    "author": "Author",
    "editor": "Editor",
    "compiler": "Compiler",
    "translator": "Translator",
    "illustrator": "Illustrator",
    "photographer": "Photographer",
    "contributor": "Contributor",
    "history": "History",
    "local_history": "Local history",
    "biography": "Biography",
    "catalogue": "Catalogue",
    "directory": "Directory",
    "atlas": "Atlas",
    "guidebook": "Guidebook",
    "exhibition_catalogue": "Exhibition catalogue",
    "memoir": "Memoir",
    "year": "Year only",
    "month": "Year and month",
    "season": "Season",
    "circa": "Circa",
    "unknown": "Unknown",
    "single_known_date": "Single known date",
    "multiple_dates": "Multiple dates",
    "questionable": "Questionable date",
    "continuing": "Continuing resource",
    "eng": "English",
    "ger": "German",
    "swe": "Swedish",
    "nor": "Norwegian",
    "dan": "Danish",
    "fre": "French",
    "local_history_room": "Local history room",
    "main_stack": "Main stack",
    "library_use_only": "Library use only",
    "circulating": "Circulating",
    "provisional": "Provisional, staff only",
    "established": "Established",
    "merged": "Merged into a survivor record",
    "mis_keyed_date": "Mis-keyed date",
    "mis_keyed_isbn": "Mis-keyed ISBN",
    "wrong_publisher": "Wrong publisher",
    "wrong_creator_order": "Wrong creator order",
    "wrong_work_link": "Wrong work link",
    "wrong_authorized_form": "Wrong authorized form",
    "duplicate_record": "Duplicate record",
    "not_held": "Not held",
    "reinstated_in_error": "Reinstated in error",
    "name_variant_added": "Name variant added",
    "merged": "Records merged",
    "recorded_in_error": "Recorded in error",
    "superseded": "Superseded by a later edition",
    "isbn": "ISBN",
    "author_title_year_publisher": "Author, title, year and publisher",
    "title_year": "Title and year",
    "title_only": "Title only",
}

LOCAL_OFFSET = timezone(timedelta(hours=-5))
OPENING_HOURS_DAYS = "Monday-Saturday"
OPENING_HOURS_OPENS = "10:00"
OPENING_HOURS_CLOSES = "17:00"


# ---------------------------------------------------------------------------
# Nested value models
# ---------------------------------------------------------------------------


class VariantAccessPoint(BaseModel):
    variant_form: str = Field(description="See-from name form as printed or held.")
    variant_type_code: str = Field(description="Code from variant_type_codes.")
    source_note: str = Field(description="Where the form was found; required.")


class PersonIdentifier(BaseModel):
    scheme_code: str = Field(description="Code from identifier_scheme_codes.")
    value: str = Field(description="Identifier value as recorded.")


class CreatorLink(BaseModel):
    order: int = Field(description="Positive display order.")
    person_id: str = Field(description="Authority record person_id.")
    relator_role_code: str = Field(description="Code from relator_role_codes.")
    as_printed_name: str = Field(default="")


class CreatorAsPrinted(BaseModel):
    order: int = Field(description="Positive display order.")
    name_as_printed: str = Field(default="")
    relator_term: str = Field(default="")


class IsbnEntry(BaseModel):
    isbn: str = Field(description="ISBN as recorded, digits only plus optional X.")
    form: str = Field(default="isbn13", description="isbn13 or isbn10.")
    status: str = Field(default="valid", description="valid or canceled_or_invalid.")
    note: str = Field(default="")


class Holding(BaseModel):
    call_number: str = Field(default="")
    location_code: str = Field(default="local_history_room")
    copy_number: int = Field(default=1)
    copy_note: str = Field(default="")
    lending_terms: str = Field(default="library_use_only")


class Withdrawal(BaseModel):
    reason_code: str = Field(default="not_held")
    note: str = Field(default="")
    withdrawn_at: str = Field(default="")
    replaced_by_edition_id: Optional[str] = Field(default=None)


PriorValue = Union[
    str,
    int,
    bool,
    List[str],
    List[CreatorLink],
    List[CreatorAsPrinted],
    List[IsbnEntry],
    List[Holding],
    List[VariantAccessPoint],
    List[PersonIdentifier],
    Withdrawal,
    Dict[str, str],
    None,
]


class Revision(BaseModel):
    revision_number: int = Field(description="1-based revision number.")
    changed_fields: List[str] = Field(default_factory=list)
    prior_values: Dict[str, PriorValue] = Field(default_factory=dict)
    reason_code: str = Field(default="", description="Correction reason code.")
    note: str = Field(default="")
    recorded_at: str = Field(default="")


# ---------------------------------------------------------------------------
# Entity models
# ---------------------------------------------------------------------------


class AuthorPerson(BaseModel):
    person_id: str
    surname: str = Field(default="")
    forenames: str = Field(default="")
    fuller_form_of_name: str = Field(default="")
    dates_of_birth: str = Field(default="")
    dates_of_death: str = Field(default="")
    title_or_other_designation: str = Field(default="")
    numeral: str = Field(default="")
    authorized_form: str = Field(default="")
    variant_access_points: List[VariantAccessPoint] = Field(default_factory=list)
    identifiers: List[PersonIdentifier] = Field(default_factory=list)
    see_also_person_ids: List[str] = Field(default_factory=list)
    affiliation_note: str = Field(default="")
    biographical_note: str = Field(default="")
    record_status: str = Field(default="provisional")
    merged_into_person_id: Optional[str] = Field(default=None)
    merged_from_person_ids: List[str] = Field(default_factory=list)
    merge_reinstated_by_person_id: Optional[str] = Field(default=None)
    reinstated_from_person_id: Optional[str] = Field(default=None)
    revision_number: int = Field(default=0)
    revisions: List[Revision] = Field(default_factory=list)
    established_at: str = Field(default="")
    last_updated_at: str = Field(default="")


class Work(BaseModel):
    work_id: str
    preferred_title: str = Field(default="")
    form_of_work_code: str = Field(default="local_history")
    date_of_work: str = Field(default="")
    original_language_code: str = Field(default="eng")
    creator_links: List[CreatorLink] = Field(default_factory=list)
    subject_terms: List[str] = Field(default_factory=list)
    geographic_area_code: str = Field(default="")
    catalogue_note: str = Field(default="")
    status: str = Field(default="active")
    revision_number: int = Field(default=0)
    revisions: List[Revision] = Field(default_factory=list)
    created_at: str = Field(default="")
    last_updated_at: str = Field(default="")


class Edition(BaseModel):
    edition_id: str
    work_id: str = Field(default="")
    title_proper: str = Field(default="")
    statement_of_responsibility: str = Field(default="")
    edition_statement: str = Field(default="")
    place_of_publication: str = Field(default="")
    publisher: str = Field(default="")
    publication_date: str = Field(default="")
    publication_date_precision: str = Field(default="unknown")
    publication_date_inferred: bool = Field(default=False)
    publication_status_code: str = Field(default="single_known_date")
    copyright_date: str = Field(default="")
    impression_or_printing_note: str = Field(default="")
    isbns: List[IsbnEntry] = Field(default_factory=list)
    extent: str = Field(default="")
    dimensions: str = Field(default="")
    series_statement: str = Field(default="")
    language_code: str = Field(default="eng")
    general_notes: List[str] = Field(default_factory=list)
    creators_as_printed: List[CreatorAsPrinted] = Field(default_factory=list)
    held_by_library: bool = Field(default=True)
    holdings: List[Holding] = Field(default_factory=list)
    status: str = Field(default="active")
    withdrawal: Optional[Withdrawal] = Field(default=None)
    revision_number: int = Field(default=0)
    revisions: List[Revision] = Field(default_factory=list)
    created_at: str = Field(default="")
    last_updated_at: str = Field(default="")


# ---------------------------------------------------------------------------
# Main model
# ---------------------------------------------------------------------------


def _opening_state() -> dict:
    """Opening fixtures: one work with two editions, four authority records."""
    now = "2026-07-20T14:00:00+00:00"

    people = [
        AuthorPerson(
            person_id="pa-000012",
            surname="Sandberg",
            forenames="A. J.",
            fuller_form_of_name="Andrew John",
            dates_of_birth="1891",
            dates_of_death="1968",
            authorized_form="Sandberg, A. J., 1891-1968",
            variant_access_points=[
                VariantAccessPoint(
                    variant_form="A. J. Sandberg",
                    variant_type_code="initials_form",
                    source_note="Form printed on the 1987 title page",
                )
            ],
            identifiers=[PersonIdentifier(scheme_code="LCCN", value="n 87890123")],
            affiliation_note="Port Agnes boatbuilder",
            biographical_note="Boatbuilder and waterfront carpenter, Port Agnes.",
            record_status="established",
            established_at="2026-05-04T16:10:00+00:00",
            last_updated_at="2026-05-04T16:10:00+00:00",
        ),
        AuthorPerson(
            person_id="pa-000013",
            surname="Sandberg",
            forenames="Ingrid M.",
            fuller_form_of_name="Ingrid Marie",
            dates_of_birth="1948",
            authorized_form="Sandberg, Ingrid M., 1948-",
            identifiers=[PersonIdentifier(scheme_code="LCCN", value="n 2004056789")],
            affiliation_note="Port Agnes Historical Society",
            biographical_note="Local historian of the harbor trades.",
            record_status="established",
            established_at="2026-05-04T16:10:00+00:00",
            last_updated_at="2026-06-02T18:45:00+00:00",
        ),
        AuthorPerson(
            person_id="pa-000014",
            surname="Halvorsen",
            forenames="Peter",
            dates_of_birth="1873",
            dates_of_death="1940",
            authorized_form="Halvorsen, Peter, 1873-1940",
            affiliation_note="Port Agnes Tug and Barge Company",
            biographical_note="Harbor pilot and tug captain.",
            record_status="established",
            established_at="2026-05-11T15:00:00+00:00",
            last_updated_at="2026-05-11T15:00:00+00:00",
        ),
        AuthorPerson(
            person_id="pa-000015",
            surname="Nystrom",
            forenames="Elin",
            authorized_form="Nystrom, Elin",
            affiliation_note="Port Agnes Library local history room",
            biographical_note="Compiler of the harbor photograph inventory; heading unverified.",
            record_status="provisional",
            established_at="2026-07-06T16:30:00+00:00",
            last_updated_at="2026-07-06T16:30:00+00:00",
        ),
    ]

    works = [
        Work(
            work_id="wk-000041",
            preferred_title="Working the waterfront",
            form_of_work_code="local_history",
            date_of_work="1987",
            original_language_code="eng",
            creator_links=[
                CreatorLink(
                    order=1,
                    person_id="pa-000013",
                    relator_role_code="author",
                    as_printed_name="I. M. Sandberg",
                )
            ],
            subject_terms=["Harbors -- Minnesota -- Port Agnes -- History"],
            geographic_area_code="n-us-mn",
            status="active",
            created_at="2026-05-12T14:00:00+00:00",
            last_updated_at="2026-05-12T14:00:00+00:00",
        ),
        Work(
            work_id="wk-000042",
            preferred_title="Tugboats of the Port Agnes harbor",
            form_of_work_code="local_history",
            date_of_work="1974",
            original_language_code="eng",
            creator_links=[
                CreatorLink(
                    order=1,
                    person_id="pa-000014",
                    relator_role_code="author",
                    as_printed_name="Peter Halvorsen",
                )
            ],
            subject_terms=["Tugboats -- Minnesota -- Port Agnes"],
            geographic_area_code="n-us-mn",
            status="active",
            created_at="2026-05-13T15:30:00+00:00",
            last_updated_at="2026-05-13T15:30:00+00:00",
        ),
    ]

    editions = [
        Edition(
            edition_id="ed-000112",
            work_id="wk-000041",
            title_proper="Working the waterfront",
            statement_of_responsibility="by I. M. Sandberg",
            place_of_publication="Port Agnes, Minn.",
            publisher="Port Agnes Historical Society",
            publication_date="1987",
            publication_date_precision="year",
            publication_status_code="single_known_date",
            copyright_date="1987",
            isbns=[
                IsbnEntry(
                    isbn="9780961234508", form="isbn13", status="valid", note=""
                )
            ],
            extent="xii, 214 pages",
            dimensions="23 cm",
            language_code="eng",
            general_notes=["Library use only"],
            creators_as_printed=[
                CreatorAsPrinted(order=1, name_as_printed="I. M. Sandberg", relator_term="author")
            ],
            held_by_library=True,
            holdings=[
                Holding(
                    call_number="MN 977.6 Sandberg",
                    location_code="local_history_room",
                    copy_number=1,
                    copy_note="Reference copy",
                    lending_terms="library_use_only",
                )
            ],
            status="active",
            created_at="2026-05-12T14:05:00+00:00",
            last_updated_at="2026-05-12T14:05:00+00:00",
        ),
        Edition(
            edition_id="ed-000118",
            work_id="wk-000041",
            title_proper="Working the waterfront",
            statement_of_responsibility="by Ingrid M. Sandberg",
            edition_statement="Revised edition",
            place_of_publication="Duluth, Minn.",
            publisher="North Shore Press",
            publication_date="2004",
            publication_date_precision="year",
            publication_status_code="single_known_date",
            copyright_date="2004",
            isbns=[
                IsbnEntry(
                    isbn="9781898765431", form="isbn13", status="valid", note=""
                )
            ],
            extent="xviii, 246 pages",
            dimensions="24 cm",
            language_code="eng",
            creators_as_printed=[
                CreatorAsPrinted(
                    order=1, name_as_printed="Ingrid M. Sandberg", relator_term="author"
                )
            ],
            held_by_library=True,
            holdings=[
                Holding(
                    call_number="MN 977.6 Sandberg 2004",
                    location_code="local_history_room",
                    copy_number=1,
                    copy_note="",
                    lending_terms="library_use_only",
                )
            ],
            status="active",
            created_at="2026-05-12T14:10:00+00:00",
            last_updated_at="2026-05-12T14:10:00+00:00",
        ),
        Edition(
            edition_id="ed-000121",
            work_id="wk-000042",
            title_proper="Tugboats of the Port Agnes harbor",
            statement_of_responsibility="by Peter Halvorsen",
            place_of_publication="Port Agnes, Minn.",
            publisher="Harbor Press",
            publication_date="1974",
            publication_date_precision="year",
            publication_status_code="single_known_date",
            copyright_date="1974",
            isbns=[],
            extent="96 pages",
            dimensions="21 cm",
            language_code="eng",
            general_notes=["Privately printed, no ISBN"],
            creators_as_printed=[
                CreatorAsPrinted(order=1, name_as_printed="Peter Halvorsen", relator_term="author")
            ],
            held_by_library=True,
            holdings=[
                Holding(
                    call_number="MN 977.6 Halvorsen",
                    location_code="local_history_room",
                    copy_number=1,
                    copy_note="",
                    lending_terms="library_use_only",
                )
            ],
            status="active",
            created_at="2026-05-13T15:35:00+00:00",
            last_updated_at="2026-05-13T15:35:00+00:00",
        ),
        Edition(
            edition_id="ed-000124",
            work_id="wk-000042",
            title_proper="Tugboats of the Port Agnes harbor",
            statement_of_responsibility="by Peter Halvorsen",
            edition_statement="Second printing",
            place_of_publication="Duluth, Minn.",
            publisher="North Shore Press",
            publication_date="1991",
            publication_date_precision="year",
            publication_status_code="single_known_date",
            copyright_date="1974",
            isbns=[
                IsbnEntry(
                    isbn="9780912345673",
                    form="isbn13",
                    status="valid",
                    note="",
                )
            ],
            extent="104 pages",
            dimensions="21 cm",
            language_code="eng",
            creators_as_printed=[
                CreatorAsPrinted(order=1, name_as_printed="Peter Halvorsen", relator_term="author")
            ],
            held_by_library=False,
            holdings=[],
            status="active",
            created_at="2026-05-13T15:40:00+00:00",
            last_updated_at="2026-05-13T15:40:00+00:00",
        ),
    ]

    return {
        "current_time": now,
        "person_seq": 15,
        "work_seq": 42,
        "edition_seq": 124,
        "authors": {p.person_id: p for p in people},
        "works": {w.work_id: w for w in works},
        "editions": {e.edition_id: e for e in editions},
    }


class LibraryCatalogModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00")
    person_seq: int = Field(default=15)
    work_seq: int = Field(default=42)
    edition_seq: int = Field(default=124)
    authors: Dict[str, AuthorPerson] = Field(default_factory=dict)
    works: Dict[str, Work] = Field(default_factory=dict)
    editions: Dict[str, Edition] = Field(default_factory=dict)


def _empty_state() -> dict:
    return _opening_state()


DATABASE_SCHEMA = [
    VariantAccessPoint,
    PersonIdentifier,
    Revision,
    CreatorLink,
    CreatorAsPrinted,
    IsbnEntry,
    Holding,
    Withdrawal,
    AuthorPerson,
    Work,
    Edition,
    LibraryCatalogModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/authors",
        "/works",
        "/editions",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/person_seq",
        "/work_seq",
        "/edition_seq",
    ],
    "collections": {
        "/authors": {"key": "person_id", "counter": "/person_seq"},
        "/works": {"key": "work_id", "counter": "/work_seq"},
        "/editions": {"key": "edition_id", "counter": "/edition_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: links, ISBN uniqueness, revision chains."""
    authors = after.get("authors", {}) or {}
    works = after.get("works", {}) or {}
    editions = after.get("editions", {}) or {}

    for work_id, work in works.items():
        for link in work.get("creator_links", []) or []:
            if link.get("person_id") not in authors:
                raise ValueError(
                    f"work {work_id}: creator_links.person_id "
                    f"{link.get('person_id')!r} does not exist; "
                    f"accepted values are existing person_id values {sorted(authors)}"
                )
    for edition_id, edition in editions.items():
        if edition.get("work_id") not in works:
            raise ValueError(
                f"edition {edition_id}: work_id {edition.get('work_id')!r} does not exist; "
                f"accepted values are existing work_id values {sorted(works)}"
            )
    for person_id, person in authors.items():
        for target in person.get("see_also_person_ids", []) or []:
            if target not in authors:
                raise ValueError(
                    f"author {person_id}: see_also_person_ids references unknown "
                    f"person_id {target!r}; accepted values are {sorted(authors)}"
                )
        target = person.get("merged_into_person_id")
        if target is not None and target not in authors:
            raise ValueError(
                f"author {person_id}: merged_into_person_id {target!r} does not exist; "
                f"accepted values are {sorted(authors)}"
            )

    seen: Dict[str, str] = {}
    for edition_id, edition in editions.items():
        for entry in edition.get("isbns", []) or []:
            if entry.get("status") != "valid":
                continue
            key = (entry.get("isbn") or "").replace("-", "").replace(" ", "")
            if not key:
                continue
            owner = seen.get(key)
            if owner is not None and owner != edition_id:
                raise ValueError(
                    f"edition {edition_id}: isbns contains {key} already attached to "
                    f"edition {owner}; a valid ISBN belongs to one active edition, "
                    "record a superseded number as canceled_or_invalid"
                )
            if edition.get("status") == "active":
                seen[key] = edition_id

    for collection, id_field in (
        ("authors", "person_id"),
        ("works", "work_id"),
        ("editions", "edition_id"),
    ):
        for row_id, row in (after.get(collection, {}) or {}).items():
            if row.get(id_field) != row_id:
                raise ValueError(
                    f"{collection}[{row_id}]: {id_field} is {row.get(id_field)!r}; "
                    f"the row must be stored under exactly its {id_field} value"
                )


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _norm_isbn(value: str) -> str:
    return re.sub(r"[^0-9Xx]", "", value or "").upper()


def _isbn13_check_digit(first12: str) -> str:
    total = 0
    for index, char in enumerate(first12):
        total += int(char) * (1 if index % 2 == 0 else 3)
    return str((10 - total % 10) % 10)


def _isbn10_check_digit(first9: str) -> str:
    total = 0
    for index, char in enumerate(first9):
        total += int(char) * (10 - index)
    remainder = (11 - total % 11) % 11
    return "X" if remainder == 10 else str(remainder)


def _detect_scheme(normalized: str) -> str:
    if len(normalized) == 13 and normalized.isdigit() and normalized[:3] in ("978", "979"):
        return "isbn13"
    if len(normalized) == 10 and normalized[:9].isdigit() and (
        normalized[9].isdigit() or normalized[9] == "X"
    ):
        return "isbn10"
    return "other"


def _isbn13_of(normalized: str, scheme: str) -> Optional[str]:
    if scheme == "isbn13":
        return normalized
    if scheme == "isbn10":
        stem = "978" + normalized[:9]
        return stem + _isbn13_check_digit(stem)
    return None


def _isbn_entry_13(entry: IsbnEntry) -> Optional[str]:
    normalized = _norm_isbn(entry.isbn)
    scheme = _detect_scheme(normalized)
    return _isbn13_of(normalized, scheme)


def _norm_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").casefold()).strip()


def _tokens(value: str) -> List[str]:
    return [token for token in _norm_text(value).split(" ") if token]


def _name_matches(held: str, form: str) -> bool:
    held_tokens = _tokens(held)
    form_tokens = _tokens(form)
    if not held_tokens or not form_tokens:
        return False
    return all(token in form_tokens for token in held_tokens)


def _contains(haystack: str, needle: str) -> bool:
    left = _norm_text(haystack)
    right = _norm_text(needle)
    if not right:
        return False
    return right in left or left in right


_DATE_ATTEMPT_RE = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}$")


def _invalid_date_error(field: str, value: str) -> Optional[dict]:
    """Refuse an impossible calendar date supplied as a display value."""
    text = (value or "").strip()
    if not _DATE_ATTEMPT_RE.match(text):
        return None
    year_text, month_text, day_text = text.split("-")
    try:
        date(int(year_text), int(month_text), int(day_text))
    except ValueError:
        return _err(
            "invalid_date",
            f"{text!r} is not a real calendar date; supply a valid date such as "
            f"{year_text}-01-31, or the display value exactly as printed when it is "
            "not a calendar date.",
            field,
        )
    return None


try:  # pragma: no cover - zoneinfo is stdlib on supported runtimes
    from zoneinfo import ZoneInfo

    _CHICAGO = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CHICAGO = LOCAL_OFFSET


def _local_now(current_time: str) -> datetime:
    try:
        moment = datetime.fromisoformat(current_time)
    except (TypeError, ValueError):
        moment = datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(_CHICAGO)


_DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _availability_text(current_time: str) -> str:
    local = _local_now(current_time)
    weekday = local.weekday()
    minutes = local.hour * 60 + local.minute
    opens = 10 * 60
    closes = 17 * 60
    if weekday <= 5:
        if minutes < opens:
            return "Local history room: opens today at 10:00"
        if minutes < closes:
            return "Local history room: open now, closes at 17:00"
    for step in range(1, 8):
        candidate = (weekday + step) % 7
        if candidate <= 5:
            if step == 1:
                return "Local history room: closed now; opens tomorrow at 10:00"
            return f"Local history room: closed; opens {_DAY_NAMES[candidate]} at 10:00"
    return "Local history room: closed"


def _open_now(current_time: str) -> bool:
    local = _local_now(current_time)
    minutes = local.hour * 60 + local.minute
    return local.weekday() <= 5 and 10 * 60 <= minutes < 17 * 60


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class LibraryCatalog:
    """Port Agnes Library local-history bibliographic catalogue."""

    def __init__(self, config: dict):
        data = _empty_state()
        if config:
            data.update(dict(config))
        self.config = LibraryCatalogModel(**data)

    # -- internal helpers -------------------------------------------------

    def _copy_state(self) -> LibraryCatalogModel:
        return LibraryCatalogModel(**self.config.model_dump())

    def _install(self, candidate: LibraryCatalogModel) -> None:
        self.config = LibraryCatalogModel(**candidate.model_dump())

    def _alloc(self, candidate: LibraryCatalogModel, prefix: str, attr: str, width: int = 6) -> str:
        collection: Dict[str, Union[AuthorPerson, Work, Edition]]
        if prefix == "pa":
            collection = candidate.authors
        elif prefix == "wk":
            collection = candidate.works
        else:
            collection = candidate.editions
        sequence = getattr(candidate, attr)
        while True:
            sequence += 1
            candidate_id = f"{prefix}-{sequence:0{width}d}"
            if candidate_id not in collection:
                break
        setattr(candidate, attr, sequence)
        return candidate_id

    @staticmethod
    def _resolve_person(authors: Dict[str, AuthorPerson], person_id: str, depth: int = 0) -> str:
        person = authors.get(person_id)
        if person is None or depth > 10:
            return person_id
        if person.record_status == "merged":
            reinstated = person.merge_reinstated_by_person_id
            if reinstated and reinstated in authors:
                return LibraryCatalog._resolve_person(authors, reinstated, depth + 1)
            target = person.merged_into_person_id
            if target and target in authors:
                return LibraryCatalog._resolve_person(authors, target, depth + 1)
        return person_id

    @staticmethod
    def _authorized_form(authors: Dict[str, AuthorPerson], person_id: str) -> str:
        resolved = LibraryCatalog._resolve_person(authors, person_id)
        person = authors.get(resolved)
        return person.authorized_form if person else ""

    @staticmethod
    def _work_status(work_id: str, editions: Dict[str, Edition]) -> str:
        linked = [row for row in editions.values() if row.work_id == work_id]
        if linked and all(row.status == "withdrawn" for row in linked):
            return "no_longer_used"
        return "active"

    def _creator_rows(self, authors: Dict[str, AuthorPerson], links: List[CreatorLink]) -> List[dict]:
        rows = []
        for link in sorted(links, key=lambda item: item.order):
            resolved = self._resolve_person(authors, link.person_id)
            person = authors.get(resolved)
            rows.append(
                {
                    "order": link.order,
                    "person_id": link.person_id,
                    "resolved_person_id": resolved,
                    "authorized_form": person.authorized_form if person else "",
                    "relator_role_code": link.relator_role_code,
                    "as_printed_name": link.as_printed_name,
                }
            )
        return rows

    def _serialize_author(self, candidate: LibraryCatalogModel, person: AuthorPerson) -> dict:
        resolved = self._resolve_person(candidate.authors, person.person_id)
        return {
            "person_id": person.person_id,
            "authorized_form": person.authorized_form,
            "surname": person.surname,
            "forenames": person.forenames,
            "fuller_form_of_name": person.fuller_form_of_name,
            "dates_of_birth": person.dates_of_birth,
            "dates_of_death": person.dates_of_death,
            "title_or_other_designation": person.title_or_other_designation,
            "numeral": person.numeral,
            "variant_access_points": [row.model_dump() for row in person.variant_access_points],
            "identifiers": [row.model_dump() for row in person.identifiers],
            "see_also_person_ids": list(person.see_also_person_ids),
            "see_also": [
                {
                    "person_id": other,
                    "authorized_form": self._authorized_form(candidate.authors, other),
                }
                for other in person.see_also_person_ids
            ],
            "affiliation_note": person.affiliation_note,
            "biographical_note": person.biographical_note,
            "record_status": person.record_status,
            "merged_into_person_id": person.merged_into_person_id,
            "resolved_person_id": resolved,
            "merged_from_person_ids": list(person.merged_from_person_ids),
            "merge_reinstated_by_person_id": person.merge_reinstated_by_person_id,
            "reinstated_from_person_id": person.reinstated_from_person_id,
            "revision_number": person.revision_number,
            "revisions": [row.model_dump() for row in person.revisions],
            "established_at": person.established_at,
            "last_updated_at": person.last_updated_at,
        }

    def _serialize_work(self, candidate: LibraryCatalogModel, work: Work) -> dict:
        editions = [
            row
            for row in sorted(candidate.editions.values(), key=lambda item: item.edition_id)
            if row.work_id == work.work_id
        ]
        return {
            "work_id": work.work_id,
            "preferred_title": work.preferred_title,
            "form_of_work_code": work.form_of_work_code,
            "date_of_work": work.date_of_work,
            "original_language_code": work.original_language_code,
            "creator_links": self._creator_rows(candidate.authors, work.creator_links),
            "subject_terms": list(work.subject_terms),
            "geographic_area_code": work.geographic_area_code,
            "catalogue_note": work.catalogue_note,
            "status": self._work_status(work.work_id, candidate.editions),
            "revision_number": work.revision_number,
            "revisions": [row.model_dump() for row in work.revisions],
            "created_at": work.created_at,
            "last_updated_at": work.last_updated_at,
            "editions": [
                {
                    "edition_id": row.edition_id,
                    "title_proper": row.title_proper,
                    "edition_statement": row.edition_statement,
                    "publisher": row.publisher,
                    "publication_date": row.publication_date,
                    "status": row.status,
                    "held_by_library": row.held_by_library,
                }
                for row in editions
            ],
        }

    @staticmethod
    def _serialize_edition(edition: Edition) -> dict:
        return {
            "edition_id": edition.edition_id,
            "work_id": edition.work_id,
            "title_proper": edition.title_proper,
            "statement_of_responsibility": edition.statement_of_responsibility,
            "edition_statement": edition.edition_statement,
            "place_of_publication": edition.place_of_publication,
            "publisher": edition.publisher,
            "publication_date": edition.publication_date,
            "publication_date_precision": edition.publication_date_precision,
            "publication_date_inferred": edition.publication_date_inferred,
            "publication_status_code": edition.publication_status_code,
            "copyright_date": edition.copyright_date,
            "impression_or_printing_note": edition.impression_or_printing_note,
            "isbns": [row.model_dump() for row in edition.isbns],
            "extent": edition.extent,
            "dimensions": edition.dimensions,
            "series_statement": edition.series_statement,
            "language_code": edition.language_code,
            "general_notes": list(edition.general_notes),
            "creators_as_printed": [row.model_dump() for row in edition.creators_as_printed],
            "held_by_library": edition.held_by_library,
            "holdings": [row.model_dump() for row in edition.holdings],
            "status": edition.status,
            "withdrawal": edition.withdrawal.model_dump() if edition.withdrawal else None,
            "revision_number": edition.revision_number,
            "revisions": [row.model_dump() for row in edition.revisions],
            "created_at": edition.created_at,
            "last_updated_at": edition.last_updated_at,
        }

    @staticmethod
    def _append_revision(
        record: Union[AuthorPerson, Work, Edition],
        changed: List[str],
        prior: Dict[str, object],
        reason_code: str,
        note: str,
        recorded_at: str,
    ) -> None:
        record.revision_number = int(record.revision_number) + 1
        record.revisions = list(record.revisions) + [
            Revision(
                revision_number=record.revision_number,
                changed_fields=changed,
                prior_values=prior,
                reason_code=reason_code,
                note=note,
                recorded_at=recorded_at,
            )
        ]
        record.last_updated_at = recorded_at


# __APPEND__

    # -- discovery reads ---------------------------------------------------

    def _person_forms(self, candidate: LibraryCatalogModel, person_id: str) -> List[str]:
        resolved = self._resolve_person(candidate.authors, person_id)
        person = candidate.authors.get(resolved)
        if person is None:
            return []
        forms = [person.authorized_form]
        forms.extend(row.variant_form for row in person.variant_access_points)
        return [form for form in forms if form]

    def _edition_author_rows(self, candidate: LibraryCatalogModel, edition: Edition) -> List[dict]:
        work = candidate.works.get(edition.work_id)
        links = work.creator_links if work else []
        return self._creator_rows(candidate.authors, links)

    def _edition_author_matches(
        self, candidate: LibraryCatalogModel, edition: Edition, held: str
    ) -> bool:
        for printed in edition.creators_as_printed:
            if _name_matches(held, printed.name_as_printed):
                return True
        work = candidate.works.get(edition.work_id)
        if work is None:
            return False
        for link in work.creator_links:
            if _name_matches(held, link.as_printed_name):
                return True
            for form in self._person_forms(candidate, link.person_id):
                if _name_matches(held, form):
                    return True
        return False

    def _work_author_matches(
        self, candidate: LibraryCatalogModel, work: Work, held: str
    ) -> bool:
        for link in work.creator_links:
            if _name_matches(held, link.as_printed_name):
                return True
            for form in self._person_forms(candidate, link.person_id):
                if _name_matches(held, form):
                    return True
        return False

    def _edition_isbns_13(self, edition: Edition) -> List[str]:
        values = []
        for entry in edition.isbns:
            if entry.status != "valid":
                continue
            equivalent = _isbn_entry_13(entry)
            if equivalent:
                values.append(equivalent)
        return values

    @tool
    def search_catalogue(
        self,
        query: Optional[str] = None,
        title: Optional[str] = None,
        author_name: Optional[str] = None,
        isbn: Optional[str] = None,
        year: Optional[str] = None,
        resource_kind: Literal["work", "edition", "author", "all"] = "all",
        include_withdrawn: bool = False,
        include_provisional: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Search works, editions and person authority records.

        At least one of query, title, author_name, isbn or year is required. query is
        matched case-insensitively against titles, name forms, publisher and ISBN
        digits; isbn is normalised and its ISBN-10 mapped to the 978 equivalent.
        Withdrawn editions, merged and provisional person records are excluded unless
        include_withdrawn or include_provisional is true.

        Args:
            query: Free-text string matched against titles, name forms, publisher and
                ISBN digits.
            title: Title string matched against edition title_proper and work
                preferred_title.
            author_name: Name as held, matched against authorized and variant forms.
            isbn: ISBN-10 or ISBN-13 as printed; normalised before matching.
            year: Year or date fragment matched against publication_date and
                date_of_work.
            resource_kind: work, edition, author or all; defaults to all.
            include_withdrawn: Include withdrawn editions and merged person records;
                defaults to false.
            include_provisional: Include provisional staff-only authority records;
                defaults to false.
            limit: Maximum rows to return, 1-100; defaults to 20.
            offset: Rows to skip for paging; defaults to 0.

        Returns:
            total, limit, offset and results; each row is a brief record carrying
            work_id, edition_id or person_id for the full reads.
        """
        criteria = [query, title, author_name, isbn, year]
        if all(value is None for value in criteria):
            return _err(
                "missing_search_criterion",
                "Supply at least one of query, title, author_name, isbn or year.",
                "query",
            )
        for name, value in (
            ("query", query),
            ("title", title),
            ("author_name", author_name),
            ("isbn", isbn),
            ("year", year),
        ):
            if value is not None and not isinstance(value, str):
                return _err(
                    "invalid_parameter_type",
                    f"{name} must be a string.",
                    name,
                )
        if resource_kind not in ("work", "edition", "author", "all"):
            return _err(
                "invalid_resource_kind",
                "resource_kind must be work, edition, author or all.",
                "resource_kind",
            )
        if not isinstance(include_withdrawn, bool) or not isinstance(include_provisional, bool):
            return _err(
                "invalid_parameter_type",
                "include_withdrawn and include_provisional must be booleans.",
                "include_withdrawn",
            )
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            return _err("invalid_limit", "limit must be an integer from 1 to 100.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _err(
                "invalid_offset", "offset must be a non-negative integer.", "offset"
            )

        isbn13 = None
        if isbn is not None:
            normalized = _norm_isbn(isbn)
            scheme = _detect_scheme(normalized)
            if scheme != "other":
                isbn13 = _isbn13_of(normalized, scheme)
        isbn_digits = re.sub(r"[^0-9Xx]", "", isbn or "").upper()

        rows: List[dict] = []

        if resource_kind in ("work", "all"):
            for work in sorted(self.config.works.values(), key=lambda item: item.work_id):
                if title is not None and not (
                    _contains(work.preferred_title, title) or title.strip() == ""
                ):
                    if not _contains(work.preferred_title, title):
                        continue
                if isbn is not None:
                    continue
                if year is not None and not _contains(work.date_of_work, year):
                    continue
                if author_name is not None and not self._work_author_matches(
                    self.config, work, author_name
                ):
                    continue
                if query is not None:
                    haystack = [work.preferred_title, work.catalogue_note]
                    haystack.extend(work.subject_terms)
                    haystack.extend(
                        row["authorized_form"]
                        for row in self._creator_rows(self.config.authors, work.creator_links)
                    )
                    haystack.extend(
                        row.as_printed_name for row in work.creator_links
                    )
                    if not any(_contains(item, query) for item in haystack if item):
                        continue
                rows.append(
                    {
                        "resource_kind": "work",
                        "work_id": work.work_id,
                        "preferred_title": work.preferred_title,
                        "form_of_work_code": work.form_of_work_code,
                        "date_of_work": work.date_of_work,
                        "status": self._work_status(work.work_id, self.config.editions),
                    }
                )

        if resource_kind in ("edition", "all"):
            for edition in sorted(self.config.editions.values(), key=lambda item: item.edition_id):
                if edition.status == "withdrawn" and not include_withdrawn:
                    continue
                work = self.config.works.get(edition.work_id)
                preferred = work.preferred_title if work else ""
                if title is not None and not (
                    _contains(edition.title_proper, title) or _contains(preferred, title)
                ):
                    continue
                if isbn is not None:
                    if isbn13 is None:
                        if not isbn_digits:
                            continue
                        digit_hay = "".join(
                            _norm_isbn(entry.isbn) for entry in edition.isbns
                        )
                        if isbn_digits not in digit_hay:
                            continue
                    elif isbn13 not in self._edition_isbns_13(edition):
                        continue
                if year is not None and not _contains(edition.publication_date, year):
                    continue
                if author_name is not None and not self._edition_author_matches(
                    self.config, edition, author_name
                ):
                    continue
                if query is not None:
                    haystack = [
                        edition.title_proper,
                        edition.publisher,
                        edition.series_statement,
                        edition.statement_of_responsibility,
                        preferred,
                    ]
                    haystack.extend(entry.isbn for entry in edition.isbns)
                    haystack.extend(
                        row.name_as_printed for row in edition.creators_as_printed
                    )
                    haystack.extend(
                        row["authorized_form"]
                        for row in self._edition_author_rows(self.config, edition)
                    )
                    if not any(_contains(item, query) for item in haystack if item):
                        if not (isbn_digits and _contains("".join(haystack), isbn_digits)):
                            continue
                rows.append(
                    {
                        "resource_kind": "edition",
                        "edition_id": edition.edition_id,
                        "work_id": edition.work_id,
                        "title_proper": edition.title_proper,
                        "edition_statement": edition.edition_statement,
                        "publisher": edition.publisher,
                        "publication_date": edition.publication_date,
                        "isbn": [
                            entry.isbn for entry in edition.isbns if entry.status == "valid"
                        ],
                        "status": edition.status,
                        "authorized_creators": [
                            {
                                "person_id": row["resolved_person_id"],
                                "authorized_form": row["authorized_form"],
                            }
                            for row in self._edition_author_rows(self.config, edition)
                        ],
                    }
                )

        if resource_kind in ("author", "all"):
            if title is not None or isbn is not None or year is not None:
                pass
            else:
                for person in sorted(self.config.authors.values(), key=lambda item: item.person_id):
                    if person.record_status == "merged" and not include_withdrawn:
                        continue
                    if person.record_status == "provisional" and not include_provisional:
                        continue
                    if author_name is not None and not any(
                        _name_matches(author_name, form)
                        for form in self._person_forms(self.config, person.person_id)
                    ):
                        continue
                    if query is not None and not any(
                        _contains(form, query)
                        for form in self._person_forms(self.config, person.person_id)
                    ):
                        continue
                    rows.append(
                        {
                            "resource_kind": "author",
                            "person_id": person.person_id,
                            "authorized_form": person.authorized_form,
                            "record_status": person.record_status,
                            "dates_of_birth": person.dates_of_birth,
                            "dates_of_death": person.dates_of_death,
                        }
                    )

        rows.sort(key=lambda row: (row["resource_kind"], row.get("work_id") or row.get("edition_id") or row.get("person_id") or ""))
        total = len(rows)
        page = rows[offset : offset + limit]
        return {"total": total, "limit": limit, "offset": offset, "results": page}

    @tool
    def resolve_citation(
        self,
        title_as_held: str,
        author_as_held: Optional[str] = None,
        year_as_held: Optional[str] = None,
        publisher_as_held: Optional[str] = None,
        edition_statement_as_held: Optional[str] = None,
        isbn_as_held: Optional[str] = None,
    ) -> dict:
        """Resolve a printed citation to candidate work, edition and person identifiers.

        Read-only: never writes a record to make a citation true. Candidates are ranked
        by local match strength (ISBN, then author with title, year and publisher, then
        title with year, then title alone) and each states its match_basis plus a
        field-by-field comparison. Withdrawn editions are never candidates; a failing
        ISBN is reported in exceptions and ignored for matching.

        Args:
            title_as_held: Title as held; required.
            author_as_held: Creator name exactly as printed, including initials forms.
            year_as_held: Publication year or date as held.
            publisher_as_held: Publisher as held, compared case-insensitively.
            edition_statement_as_held: Edition or printing statement as held.
            isbn_as_held: ISBN as held; normalised and check-digit verified.

        Returns:
            resolution_status, match_basis, exceptions, authority_conflict and ranked
            candidates carrying work_id, edition_id, person_ids and field_comparison.
        """
        if not isinstance(title_as_held, str) or not title_as_held.strip():
            return _err(
                "missing_title",
                "title_as_held is required to resolve a citation.",
                "title_as_held",
            )
        for name, value in (
            ("author_as_held", author_as_held),
            ("year_as_held", year_as_held),
            ("publisher_as_held", publisher_as_held),
            ("edition_statement_as_held", edition_statement_as_held),
            ("isbn_as_held", isbn_as_held),
        ):
            if value is not None and not isinstance(value, str):
                return _err(
                    "invalid_parameter_type", f"{name} must be a string.", name
                )

        exceptions: List[dict] = []
        held13: Optional[str] = None
        if isbn_as_held is not None and isbn_as_held.strip():
            normalized = _norm_isbn(isbn_as_held)
            scheme = _detect_scheme(normalized)
            if scheme == "other":
                exceptions.append(
                    {
                        "code": "isbn_not_recognised",
                        "field": "isbn_as_held",
                        "message": "The held identifier is not an ISBN-10 or ISBN-13; it is ignored for matching.",
                    }
                )
            else:
                expected = (
                    _isbn13_check_digit(normalized[:12])
                    if scheme == "isbn13"
                    else _isbn10_check_digit(normalized[:9])
                )
                found = normalized[12] if scheme == "isbn13" else normalized[9]
                if expected != found:
                    exceptions.append(
                        {
                            "code": "isbn_check_digit_failed",
                            "field": "isbn_as_held",
                            "message": "The held ISBN fails its check digit and is ignored for matching.",
                            "check_digit_expected": expected,
                            "check_digit_found": found,
                        }
                    )
                else:
                    held13 = _isbn13_of(normalized, scheme)

        authority_conflict = None
        if author_as_held is not None and author_as_held.strip():
            matched = [
                person.person_id
                for person in sorted(
                    self.config.authors.values(), key=lambda item: item.person_id
                )
                if person.record_status != "provisional"
                and any(
                    _name_matches(author_as_held, form)
                    for form in self._person_forms(self.config, person.person_id)
                )
            ]
            resolved_ids = sorted({self._resolve_person(self.config.authors, pid) for pid in matched})
            if len(resolved_ids) > 1:
                authority_conflict = {
                    "name_as_held": author_as_held,
                    "person_ids": resolved_ids,
                }

        def comparison(edition: Edition, work: Optional[Work]) -> List[dict]:
            creators = self._edition_author_rows(self.config, edition)
            rows: List[dict] = []
            if author_as_held is not None:
                agrees = self._edition_author_matches(self.config, edition, author_as_held)
                recorded = creators[0]["authorized_form"] if creators else ""
                rows.append(
                    {"field": "author", "as_held": author_as_held, "as_recorded": recorded, "agrees": agrees}
                )
            preferred = work.preferred_title if work else ""
            title_agrees = _contains(edition.title_proper, title_as_held) or _contains(
                preferred, title_as_held
            )
            rows.append(
                {
                    "field": "title",
                    "as_held": title_as_held,
                    "as_recorded": edition.title_proper,
                    "agrees": bool(title_agrees),
                }
            )
            if year_as_held is not None:
                rows.append(
                    {
                        "field": "year",
                        "as_held": year_as_held,
                        "as_recorded": edition.publication_date,
                        "agrees": _contains(edition.publication_date, year_as_held),
                    }
                )
            if publisher_as_held is not None:
                rows.append(
                    {
                        "field": "publisher",
                        "as_held": publisher_as_held,
                        "as_recorded": edition.publisher,
                        "agrees": _norm_text(publisher_as_held) == _norm_text(edition.publisher),
                    }
                )
            if edition_statement_as_held is not None:
                recorded_statement = edition.edition_statement or edition.impression_or_printing_note
                rows.append(
                    {
                        "field": "edition_statement",
                        "as_held": edition_statement_as_held,
                        "as_recorded": recorded_statement,
                        "agrees": _norm_text(edition_statement_as_held) == _norm_text(recorded_statement),
                    }
                )
            if isbn_as_held is not None:
                valid = self._edition_isbns_13(edition)
                rows.append(
                    {
                        "field": "isbn",
                        "as_held": isbn_as_held,
                        "as_recorded": valid[0] if valid else "",
                        "agrees": bool(held13 and held13 in valid),
                    }
                )
            return rows

        def basis_of(edition: Edition, work: Optional[Work]) -> Optional[str]:
            if held13 and held13 in self._edition_isbns_13(edition):
                return "isbn"
            preferred = work.preferred_title if work else ""
            title_ok = _contains(edition.title_proper, title_as_held) or _contains(
                preferred, title_as_held
            )
            if not title_ok:
                return None
            year_ok = year_as_held is None or _contains(edition.publication_date, year_as_held)
            if (
                year_as_held is not None
                and year_ok
                and author_as_held is not None
                and publisher_as_held is not None
                and self._edition_author_matches(self.config, edition, author_as_held)
                and _norm_text(publisher_as_held) == _norm_text(edition.publisher)
            ):
                return "author_title_year_publisher"
            if year_as_held is not None and year_ok:
                return "title_year"
            return "title_only"

        tiers = ["isbn", "author_title_year_publisher", "title_year", "title_only"]
        found: List[dict] = []
        for edition in sorted(self.config.editions.values(), key=lambda item: item.edition_id):
            if edition.status == "withdrawn":
                continue
            work = self.config.works.get(edition.work_id)
            basis = basis_of(edition, work)
            if basis is None:
                continue
            creators = self._edition_author_rows(self.config, edition)
            found.append(
                {
                    "work_id": edition.work_id,
                    "edition_id": edition.edition_id,
                    "person_ids": [row["resolved_person_id"] for row in creators],
                    "authorized_creators": creators,
                    "printed_creator_order": [
                        row.model_dump() for row in edition.creators_as_printed
                    ],
                    "publication_date": edition.publication_date,
                    "publisher": edition.publisher,
                    "edition_statement": edition.edition_statement,
                    "match_basis": basis,
                    "field_comparison": comparison(edition, work),
                }
            )

        candidates: List[dict] = []
        for tier in tiers:
            matching = [row for row in found if row["match_basis"] == tier]
            if matching:
                candidates = matching
                break

        consequential = {"author", "year", "publisher", "edition_statement", "isbn"}
        fully_agreeing = [
            row
            for row in candidates
            if all(
                item["agrees"]
                for item in row["field_comparison"]
                if item["field"] in consequential
            )
        ]
        if not candidates:
            status = "identifier_exception" if exceptions else "no_match"
        elif authority_conflict is not None:
            status = "ambiguous"
        elif len(candidates) == 1:
            status = "resolved" if fully_agreeing else "conflict"
        else:
            status = "ambiguous" if fully_agreeing else "conflict"

        return {
            "resolution_status": status,
            "match_basis": candidates[0]["match_basis"] if candidates else None,
            "exceptions": exceptions,
            "authority_conflict": authority_conflict,
            "candidates": candidates,
        }

    @tool
    def resolve_name(
        self,
        name_as_held: str,
        dates_as_held: Optional[str] = None,
        fuller_form_as_held: Optional[str] = None,
        affiliation_as_held: Optional[str] = None,
        include_provisional: bool = False,
    ) -> dict:
        """Resolve a name form alone to one person_id or an explicit ambiguity.

        Matches the held name against authorized forms and every variant form, case- and
        punctuation-insensitively, and narrows by supplied dates, fuller form and
        affiliation. Merged records are followed to the root survivor unless the merge
        was reinstated, in which case the reinstated separate authority answers.

        Args:
            name_as_held: Name form as printed, in any order, initials or forenames.
            dates_as_held: Dates printed with the name; compared against birth and
                death dates.
            fuller_form_as_held: Fuller form as held.
            affiliation_as_held: Affiliation as held, compared against the affiliation
                note.
            include_provisional: Include provisional staff-only records; defaults to
                false.

        Returns:
            resolution_status, resolved_person_id, matched_record_person_id and
            candidates carrying each person's distinguishing components and matched_on.
        """
        if not isinstance(name_as_held, str) or not name_as_held.strip():
            return _err("missing_name", "name_as_held is required.", "name_as_held")
        for field_name, value in (
            ("dates_as_held", dates_as_held),
            ("fuller_form_as_held", fuller_form_as_held),
            ("affiliation_as_held", affiliation_as_held),
        ):
            if value is not None and not isinstance(value, str):
                return _err(
                    "invalid_parameter_type", f"{field_name} must be a string.", field_name
                )
        if not isinstance(include_provisional, bool):
            return _err(
                "invalid_parameter_type",
                "include_provisional must be a boolean.",
                "include_provisional",
            )

        candidates: List[dict] = []
        for person in sorted(self.config.authors.values(), key=lambda item: item.person_id):
            if person.record_status == "provisional" and not include_provisional:
                continue
            matched_on = None
            matched_variant = None
            if _name_matches(name_as_held, person.authorized_form):
                matched_on = "authorized_form"
            else:
                for variant in person.variant_access_points:
                    if _name_matches(name_as_held, variant.variant_form):
                        matched_on = "variant"
                        matched_variant = variant.variant_form
                        break
            if matched_on is None:
                continue
            if dates_as_held is not None and dates_as_held.strip():
                life = f"{person.dates_of_birth}-{person.dates_of_death}"
                if not (
                    _contains(life, dates_as_held)
                    or _contains(person.dates_of_birth, dates_as_held)
                    or _contains(person.dates_of_death, dates_as_held)
                ):
                    continue
            if fuller_form_as_held is not None and fuller_form_as_held.strip():
                if not _contains(person.fuller_form_of_name, fuller_form_as_held):
                    continue
            if affiliation_as_held is not None and affiliation_as_held.strip():
                if not _contains(person.affiliation_note, affiliation_as_held):
                    continue
            candidates.append(
                {
                    "person_id": person.person_id,
                    "authorized_form": person.authorized_form,
                    "surname": person.surname,
                    "forenames": person.forenames,
                    "dates_of_birth": person.dates_of_birth,
                    "dates_of_death": person.dates_of_death,
                    "fuller_form_of_name": person.fuller_form_of_name,
                    "title_or_other_designation": person.title_or_other_designation,
                    "record_status": person.record_status,
                    "matched_on": matched_on,
                    "matched_variant_form": matched_variant,
                    "merged_from_person_ids": list(person.merged_from_person_ids),
                    "resolved_person_id": self._resolve_person(
                        self.config.authors, person.person_id
                    ),
                }
            )

        if not candidates:
            status = "no_match"
            resolved = None
            matched_record = None
        elif len(candidates) == 1:
            status = "resolved"
            matched_record = candidates[0]["person_id"]
            resolved = candidates[0]["resolved_person_id"]
        else:
            resolved_ids = {row["resolved_person_id"] for row in candidates}
            matched_record = None
            if len(resolved_ids) == 1:
                status = "resolved"
                resolved = next(iter(resolved_ids))
            else:
                status = "ambiguous"
                resolved = None
        return {
            "resolution_status": status,
            "resolved_person_id": resolved,
            "matched_record_person_id": matched_record,
            "candidates": candidates,
        }

    @tool
    def get_work(self, work_id: str) -> dict:
        """Full staff read of one work with its creators, subjects and edition set.

        Args:
            work_id: Work identifier from search_catalogue, resolve_citation or an
                edition record.

        Returns:
            The work with ordered creator_links resolved to current survivors, subject
            terms, derived status, the append-only revisions chain and every linked
            edition including withdrawn ones.
        """
        if not isinstance(work_id, str) or not work_id.strip():
            return _err("unknown_work", "No work exists with that work_id.", "work_id")
        work = self.config.works.get(work_id)
        if work is None:
            return _err("unknown_work", "No work exists with that work_id.", "work_id")
        return self._serialize_work(self.config, work)

    @tool
    def get_edition(self, edition_id: str) -> dict:
        """Full staff read of one edition, withdrawn editions included.

        Args:
            edition_id: Edition identifier from search_catalogue, resolve_citation or
                get_work.

        Returns:
            The complete current field set with all ISBD areas, ISBNs and statuses,
            holdings, withdrawal facts and the append-only revisions chain whose
            prior_values show what the record said before each correction.
        """
        if not isinstance(edition_id, str) or not edition_id.strip():
            return _err(
                "unknown_edition", "No edition exists with that edition_id.", "edition_id"
            )
        edition = self.config.editions.get(edition_id)
        if edition is None:
            return _err(
                "unknown_edition", "No edition exists with that edition_id.", "edition_id"
            )
        return self._serialize_edition(edition)

    @tool
    def get_author(self, person_id: str) -> dict:
        """Full staff read of one personal-name authority record.

        Args:
            person_id: Authority control number from search_catalogue, resolve_name,
                resolve_citation or a work creator link.

        Returns:
            The authorized access point, variants with source notes, identifiers,
            see-also links, merge and reinstatement history, the append-only revisions
            chain and both timestamps. Merged and provisional records read normally.
        """
        if not isinstance(person_id, str) or not person_id.strip():
            return _err(
                "unknown_person", "No authority record exists with that person_id.", "person_id"
            )
        person = self.config.authors.get(person_id)
        if person is None:
            return _err(
                "unknown_person", "No authority record exists with that person_id.", "person_id"
            )
        return self._serialize_author(self.config, person)

    def _public_creator_rows(
        self, candidate: LibraryCatalogModel, links: List[CreatorLink]
    ) -> List[dict]:
        rows: List[dict] = []
        for link in sorted(links, key=lambda item: item.order):
            resolved = self._resolve_person(candidate.authors, link.person_id)
            person = candidate.authors.get(resolved)
            if person is None or person.record_status == "provisional":
                continue
            rows.append(
                {
                    "person_id": resolved,
                    "authorized_form": person.authorized_form,
                    "relator_role_code": link.relator_role_code,
                }
            )
        return rows

    @tool
    def get_public_entry(
        self, work_id: Optional[str] = None, edition_id: Optional[str] = None
    ) -> dict:
        """Public catalogue entry for one work or one edition.

        Supply exactly one identifier. Provisional headings are omitted, merged
        headings show the survivor's authorized form, canceled ISBNs and staff notes are
        hidden, and availability is derived from the local-history room's
        Monday-Saturday 10:00-17:00 schedule against the console clock.

        Args:
            work_id: Work identifier for the work-level public entry.
            edition_id: Edition identifier for the edition-level public entry.

        Returns:
            entry_type plus the public fields: title area, imprint and date, valid
            ISBNs, authorized creator headings, call number, location, lending terms and
            availability_text; work entries also list the active editions.
        """
        for name, value in (("work_id", work_id), ("edition_id", edition_id)):
            if value is not None and not isinstance(value, str):
                return _err("invalid_parameter_type", f"{name} must be a string.", name)
        supplied = [value for value in (work_id, edition_id) if value is not None and value.strip()]
        if len(supplied) != 1:
            return _err(
                "exactly_one_identifier",
                "Supply exactly one of work_id or edition_id.",
                "work_id",
            )
        availability = _availability_text(self.config.current_time)

        if edition_id is not None and edition_id.strip():
            edition = self.config.editions.get(edition_id)
            if edition is None:
                return _err(
                    "unknown_edition",
                    "No edition exists with that edition_id.",
                    "edition_id",
                )
            if edition.status == "withdrawn":
                return _err(
                    "edition_withdrawn",
                    "That edition is withdrawn from the catalogue and has no public entry.",
                    "edition_id",
                )
            work = self.config.works.get(edition.work_id)
            local_copy = None
            for holding in edition.holdings:
                if holding.location_code == "local_history_room":
                    local_copy = holding
                    break
            return {
                "entry_type": "edition",
                "edition_id": edition.edition_id,
                "work_id": edition.work_id,
                "title_proper": edition.title_proper,
                "statement_of_responsibility": edition.statement_of_responsibility,
                "edition_statement": edition.edition_statement,
                "place_of_publication": edition.place_of_publication,
                "publisher": edition.publisher,
                "publication_date": edition.publication_date,
                "publication_date_precision": edition.publication_date_precision,
                "isbns": [
                    entry.isbn for entry in edition.isbns if entry.status == "valid"
                ],
                "extent": edition.extent,
                "series_statement": edition.series_statement,
                "language_code": edition.language_code,
                "authorized_creators": self._public_creator_rows(
                    self.config, work.creator_links if work else []
                ),
                "call_number": local_copy.call_number if local_copy else "",
                "location_code": local_copy.location_code if local_copy else "",
                "lending_terms": local_copy.lending_terms if local_copy else "",
                "availability_text": availability,
            }

        work = self.config.works.get(work_id or "")
        if work is None:
            return _err("unknown_work", "No work exists with that work_id.", "work_id")
        public_editions = [
            {
                "edition_id": row.edition_id,
                "title_proper": row.title_proper,
                "edition_statement": row.edition_statement,
                "publisher": row.publisher,
                "publication_date": row.publication_date,
                "availability_text": availability,
            }
            for row in sorted(self.config.editions.values(), key=lambda item: item.edition_id)
            if row.work_id == work.work_id and row.status == "active"
        ]
        return {
            "entry_type": "work",
            "work_id": work.work_id,
            "preferred_title": work.preferred_title,
            "form_of_work_code": work.form_of_work_code,
            "date_of_work": work.date_of_work,
            "authorized_creators": self._public_creator_rows(
                self.config, work.creator_links
            ),
            "subject_terms": list(work.subject_terms),
            "editions": public_editions,
        }

    @tool
    def validate_identifier(self, identifier: str) -> dict:
        """Check and normalise a held ISBN before it is recorded or matched.

        Read-only. Hyphens and spaces are stripped, the scheme is detected, the ISO 2108
        check digit is verified, a valid ISBN-10 also returns its 978 equivalent, and
        editions already carrying the number are reported. Non-ISBN identifiers are
        directed to their own scheme desk rather than coerced.

        Args:
            identifier: ISBN-10 or ISBN-13 as printed, with or without hyphens.

        Returns:
            identifier_input, normalized, detected_scheme, valid, check digits,
            isbn13_equivalent and duplicate_check with matched_edition_id when present.
        """
        if not isinstance(identifier, str) or not identifier.strip():
            return _err("missing_identifier", "identifier is required.", "identifier")
        normalized = _norm_isbn(identifier)
        scheme = _detect_scheme(normalized)
        if scheme == "other":
            return {
                "identifier_input": identifier,
                "normalized": normalized,
                "detected_scheme": "other",
                "valid": False,
                "check_digit_expected": None,
                "check_digit_found": None,
                "isbn13_equivalent": None,
                "message": (
                    "Not an ISBN-10 or ISBN-13; LCCN, ISNI, ORCID, VIAF and LCNAF_URI "
                    "identifiers are validated by their own scheme desk."
                ),
                "duplicate_check": {"duplicate": False, "matched_edition_id": None},
            }
        if scheme == "isbn13":
            expected = _isbn13_check_digit(normalized[:12])
            found = normalized[12]
        else:
            expected = _isbn10_check_digit(normalized[:9])
            found = normalized[9]
        valid = expected == found
        equivalent = _isbn13_of(normalized, scheme) if valid else None

        duplicate: dict = {"duplicate": False, "matched_edition_id": None}
        for edition in sorted(self.config.editions.values(), key=lambda item: item.edition_id):
            for entry in edition.isbns:
                entry_normalized = _norm_isbn(entry.isbn)
                entry_scheme = _detect_scheme(entry_normalized)
                entry_13 = _isbn13_of(entry_normalized, entry_scheme)
                if not (
                    entry_normalized == normalized
                    or (equivalent is not None and entry_13 == equivalent)
                ):
                    continue
                other_valid = self._edition_isbns_13(edition)
                relationship = (
                    "same_edition_other_isbn"
                    if equivalent is not None and equivalent not in other_valid
                    else "duplicate_across_editions"
                )
                duplicate = {
                    "duplicate": True,
                    "matched_edition_id": edition.edition_id,
                    "matched_work_id": edition.work_id,
                    "edition_status": edition.status,
                    "isbn_status": entry.status,
                    "relationship": relationship,
                }
                break
            if duplicate["duplicate"]:
                break

        return {
            "identifier_input": identifier,
            "normalized": normalized,
            "detected_scheme": scheme,
            "valid": valid,
            "check_digit_expected": expected,
            "check_digit_found": found,
            "isbn13_equivalent": equivalent,
            "duplicate_check": duplicate,
        }

    @tool
    def get_reference_data(self) -> dict:
        """Return every closed vocabulary plus the console clock and opening context.

        Returns:
            Arrays of {code, label} for each vocabulary the writing tools validate
            against, plus current_time, local_time in America/Chicago and
            opening_hours with the computed open_now flag.
        """
        payload: Dict[str, object] = {}
        for key, codes in VOCAB_LABELS.items():
            payload[key] = [
                {"code": code, "label": VOCAB_LABEL_TEXT.get(code, code)} for code in codes
            ]
        local = _local_now(self.config.current_time)
        payload["current_time"] = self.config.current_time
        payload["local_time"] = local.isoformat()
        payload["opening_hours"] = {
            "timezone": "America/Chicago",
            "days": OPENING_HOURS_DAYS,
            "opens": OPENING_HOURS_OPENS,
            "closes": OPENING_HOURS_CLOSES,
            "open_now": _open_now(self.config.current_time),
        }
        return payload

    # -- author authority writes -------------------------------------------

    def _build_identifiers(
        self,
        candidate: LibraryCatalogModel,
        raw: Optional[List[Dict[str, str]]],
        owner_id: Optional[str] = None,
    ):
        if raw is None:
            return [], None
        if not isinstance(raw, list):
            return None, _err(
                "invalid_parameter_type", "identifiers must be a list of objects.", "identifiers"
            )
        entries: List[PersonIdentifier] = []
        seen: List[str] = []
        for item in raw:
            if not isinstance(item, dict):
                return None, _err(
                    "invalid_identifier_entry",
                    "Each identifiers entry must be an object {scheme_code, value}.",
                    "identifiers",
                )
            scheme = item.get("scheme_code")
            value = item.get("value")
            if not isinstance(scheme, str) or scheme not in IDENTIFIER_SCHEME_CODES:
                return None, _err(
                    "invalid_vocabulary_code",
                    f"scheme_code {scheme!r} is not an identifier scheme code.",
                    "identifiers",
                )
            if not isinstance(value, str) or not value.strip():
                return None, _err(
                    "missing_identifier_value",
                    "Each identifiers entry needs a non-blank value.",
                    "identifiers",
                )
            key = f"{scheme}|{value.strip().casefold()}"
            if key in seen:
                return None, _err(
                    "duplicate_identifier",
                    f"Identifier {value.strip()!r} is repeated in this request.",
                    "identifiers",
                )
            seen.append(key)
            for person in candidate.authors.values():
                if owner_id is not None and person.person_id == owner_id:
                    continue
                for existing in person.identifiers:
                    if (
                        existing.scheme_code == scheme
                        and existing.value.strip().casefold() == value.strip().casefold()
                    ):
                        return None, _err(
                            "duplicate_identifier",
                            f"Identifier {value.strip()!r} is already recorded on "
                            f"person_id {person.person_id}.",
                            "identifiers",
                        )
            entries.append(PersonIdentifier(scheme_code=scheme, value=value.strip()))
        return entries, None

    @tool
    def establish_author(
        self,
        surname: Optional[str] = None,
        forenames: Optional[str] = None,
        authorized_form: Optional[str] = None,
        fuller_form_of_name: Optional[str] = None,
        dates_of_birth: Optional[str] = None,
        dates_of_death: Optional[str] = None,
        title_or_other_designation: Optional[str] = None,
        numeral: Optional[str] = None,
        identifiers: Optional[List[Dict[str, str]]] = None,
        see_also_person_ids: Optional[List[str]] = None,
        affiliation_note: Optional[str] = None,
        biographical_note: Optional[str] = None,
        record_status: Literal["provisional", "established"] = "provisional",
        reinstates_person_id: Optional[str] = None,
    ) -> dict:
        """Create a person authority record with a new stable person_id.

        Supply authorized_form or the name components it is assembled from. An identical
        authorized access point on another non-merged record is refused. With
        reinstates_person_id the new record re-establishes a wrongly merged person and
        from then on answers for that person's name forms.

        Args:
            surname: Surname component of the heading.
            forenames: Forename component in direct order.
            authorized_form: Complete authorized heading; assembled from components when
                omitted.
            fuller_form_of_name: Fuller form used to distinguish the heading (MARC 100
                $q).
            dates_of_birth: Birth date or range as recorded.
            dates_of_death: Death date or range as recorded.
            title_or_other_designation: Title or other designation in the heading.
            numeral: Numeral associated with the name, such as III.
            identifiers: Objects {scheme_code, value}; scheme_code must be a reference
                data code and a value may not repeat elsewhere in the catalogue.
            see_also_person_ids: Existing person_id values for see-also links.
            affiliation_note: Staff note on affiliation.
            biographical_note: Staff note distinguishing this person from namesakes.
            record_status: provisional or established; defaults to provisional.
            reinstates_person_id: person_id of an existing merged record this new
                authority re-establishes as a separate person.

        Returns:
            The created authority record in get_author shape with an empty revisions
            list; person_id is the author identifier handed downstream.
        """
        for name, value in (
            ("surname", surname),
            ("forenames", forenames),
            ("authorized_form", authorized_form),
            ("fuller_form_of_name", fuller_form_of_name),
            ("dates_of_birth", dates_of_birth),
            ("dates_of_death", dates_of_death),
            ("title_or_other_designation", title_or_other_designation),
            ("numeral", numeral),
            ("affiliation_note", affiliation_note),
            ("biographical_note", biographical_note),
            ("reinstates_person_id", reinstates_person_id),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_parameter_type", f"{name} must be a string.", name)
        if record_status not in ("provisional", "established"):
            return _err(
                "invalid_vocabulary_code",
                "record_status must be provisional or established.",
                "record_status",
            )
        if see_also_person_ids is not None:
            if not isinstance(see_also_person_ids, list) or any(
                not isinstance(item, str) for item in see_also_person_ids
            ):
                return _err(
                    "invalid_parameter_type",
                    "see_also_person_ids must be a list of person_id strings.",
                    "see_also_person_ids",
                )

        candidate = self._copy_state()
        surname_value = (surname or "").strip()
        forenames_value = (forenames or "").strip()
        form = (authorized_form or "").strip()
        if not form:
            if not surname_value and not forenames_value:
                return _err(
                    "missing_authorized_form",
                    "Supply authorized_form, or surname and forenames to assemble it.",
                    "authorized_form",
                )
            if surname_value and forenames_value:
                form = f"{surname_value}, {forenames_value}"
            else:
                form = surname_value or forenames_value
            birth = (dates_of_birth or "").strip()
            death = (dates_of_death or "").strip()
            if birth or death:
                form = f"{form}, {birth}-{death}" if birth else f"{form}, -{death}"

        for person in candidate.authors.values():
            if person.record_status == "merged":
                continue
            if _norm_text(person.authorized_form) == _norm_text(form):
                return _err(
                    "duplicate_authorized_form",
                    f"An authority record with this authorized form already exists: "
                    f"person_id {person.person_id}.",
                    "authorized_form",
                )

        identifier_rows, error = self._build_identifiers(candidate, identifiers)
        if error is not None:
            return error

        for other in see_also_person_ids or []:
            if other not in candidate.authors:
                return _err(
                    "unknown_person",
                    f"see_also_person_ids references unknown person_id {other!r}.",
                    "see_also_person_ids",
                )

        merged_record: Optional[AuthorPerson] = None
        if reinstates_person_id is not None:
            merged_record = candidate.authors.get(reinstates_person_id)
            if merged_record is None:
                return _err(
                    "unknown_person",
                    f"reinstates_person_id {reinstates_person_id!r} does not exist.",
                    "reinstates_person_id",
                )
            if merged_record.record_status != "merged":
                return _err(
                    "reinstates_not_merged",
                    f"person_id {reinstates_person_id} is not a merged record; nothing to "
                    "re-establish.",
                    "reinstates_person_id",
                )
            if merged_record.merge_reinstated_by_person_id:
                return _err(
                    "merge_already_reinstated",
                    f"That merge was already reinstated by person_id "
                    f"{merged_record.merge_reinstated_by_person_id}.",
                    "reinstates_person_id",
                )

        new_id = self._alloc(candidate, "pa", "person_seq")
        now = candidate.current_time
        person = AuthorPerson(
            person_id=new_id,
            surname=surname_value,
            forenames=forenames_value,
            fuller_form_of_name=(fuller_form_of_name or "").strip(),
            dates_of_birth=(dates_of_birth or "").strip(),
            dates_of_death=(dates_of_death or "").strip(),
            title_or_other_designation=(title_or_other_designation or "").strip(),
            numeral=(numeral or "").strip(),
            authorized_form=form,
            identifiers=identifier_rows,
            see_also_person_ids=list(dict.fromkeys(see_also_person_ids or [])),
            affiliation_note=(affiliation_note or "").strip(),
            biographical_note=(biographical_note or "").strip(),
            record_status=record_status,
            reinstated_from_person_id=reinstates_person_id,
            established_at=now,
            last_updated_at=now,
        )
        candidate.authors[new_id] = person
        if merged_record is not None:
            merged_record.merge_reinstated_by_person_id = new_id
            self._append_revision(
                merged_record,
                ["merge_reinstated_by_person_id"],
                {"merge_reinstated_by_person_id": None},
                "reinstated_in_error",
                f"Separate authority re-established as person_id {new_id}.",
                now,
            )

        response = self._serialize_author(candidate, candidate.authors[new_id])
        self._install(candidate)
        return response

    @tool
    def add_name_variant(
        self,
        person_id: str,
        variant_form: str,
        variant_type_code: Literal[
            "earlier_name",
            "later_name",
            "married_name",
            "pseudonym",
            "initials_form",
            "transliteration",
            "fuller_form",
            "variant_spelling",
        ],
        source_note: str,
        evidence_note: Optional[str] = None,
    ) -> dict:
        """Append a source-noted see-from form to an authority record.

        The authorized heading is unchanged; the added form resolves to this person_id.
        A variant requires a non-blank source note, and a form identical to another
        person's heading or variant is refused unless evidence_note documents why.

        Args:
            person_id: Authority record receiving the see-from form.
            variant_form: The name form as printed or held.
            variant_type_code: Closed variant type code from the reference data.
            source_note: Where the form was found; cannot be blank.
            evidence_note: Documented evidence allowing a form that matches another
                person's heading.

        Returns:
            The updated authority record in get_author shape with the new variant and
            the appended revision.
        """
        for name, value in (
            ("person_id", person_id),
            ("variant_form", variant_form),
            ("variant_type_code", variant_type_code),
            ("source_note", source_note),
            ("evidence_note", evidence_note),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_parameter_type", f"{name} must be a string.", name)
        if variant_type_code not in VARIANT_TYPE_CODES:
            return _err(
                "invalid_vocabulary_code",
                "variant_type_code is not a reference data code.",
                "variant_type_code",
            )
        if not (source_note or "").strip():
            return _err(
                "missing_source_note",
                "A variant access point requires a source note.",
                "source_note",
            )
        if not (variant_form or "").strip():
            return _err(
                "missing_variant_form",
                "variant_form cannot be blank.",
                "variant_form",
            )

        candidate = self._copy_state()
        person = candidate.authors.get(person_id or "")
        if person is None:
            return _err(
                "unknown_person",
                f"No authority record exists with person_id {person_id!r}.",
                "person_id",
            )
        if person.record_status == "merged":
            reinstated = person.merge_reinstated_by_person_id
            if reinstated:
                return _err(
                    "merged_record",
                    f"person_id {person_id} is merged; add the variant to the reinstated "
                    f"authority person_id {reinstated}.",
                    "person_id",
                )
            return _err(
                "merged_record",
                f"person_id {person_id} is merged into "
                f"{person.merged_into_person_id}; add the variant to the survivor.",
                "person_id",
            )

        new_key = _norm_text(variant_form)
        if any(_norm_text(row.variant_form) == new_key for row in person.variant_access_points):
            return _err(
                "duplicate_variant",
                "That form is already a variant access point on this record.",
                "variant_form",
            )
        if _norm_text(person.authorized_form) == new_key:
            return _err(
                "duplicate_variant",
                "That form is already this record's authorized form.",
                "variant_form",
            )

        conflict_id = None
        for other in candidate.authors.values():
            if other.person_id == person.person_id or other.record_status == "merged":
                continue
            forms = [other.authorized_form] + [row.variant_form for row in other.variant_access_points]
            if any(_norm_text(form) == new_key for form in forms):
                conflict_id = other.person_id
                break
        if conflict_id is not None and not (evidence_note or "").strip():
            return _err(
                "variant_conflicts_with_person",
                f"That form already belongs to person_id {conflict_id}; supply evidence_note "
                "to record the conflict deliberately.",
                "variant_form",
            )

        now = candidate.current_time
        person.variant_access_points = list(person.variant_access_points) + [
            VariantAccessPoint(
                variant_form=variant_form.strip(),
                variant_type_code=variant_type_code,
                source_note=source_note.strip(),
            )
        ]
        note = source_note.strip()
        if conflict_id is not None:
            note = f"{note}; conflicts with person_id {conflict_id}: {(evidence_note or '').strip()}"
        self._append_revision(
            person,
            ["variant_access_points"],
            {"variant_access_points": [row.model_dump() for row in person.variant_access_points[:-1]]},
            "name_variant_added",
            note,
            now,
        )
        response = self._serialize_author(candidate, person)
        self._install(candidate)
        return response

    @tool
    def correct_author(
        self,
        person_id: str,
        reason_code: Literal[
            "mis_keyed_date",
            "mis_keyed_isbn",
            "wrong_publisher",
            "wrong_creator_order",
            "wrong_work_link",
            "wrong_authorized_form",
            "duplicate_record",
            "not_held",
            "reinstated_in_error",
        ],
        surname: Optional[str] = None,
        forenames: Optional[str] = None,
        authorized_form: Optional[str] = None,
        fuller_form_of_name: Optional[str] = None,
        dates_of_birth: Optional[str] = None,
        dates_of_death: Optional[str] = None,
        title_or_other_designation: Optional[str] = None,
        numeral: Optional[str] = None,
        identifiers: Optional[List[Dict[str, str]]] = None,
        see_also_person_ids: Optional[List[str]] = None,
        affiliation_note: Optional[str] = None,
        biographical_note: Optional[str] = None,
        record_status: Optional[Literal["provisional", "established"]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Append a correction to an authority record, preserving prior values.

        Only supplied fields change and each call appends a revision with prior_values,
        so an earlier citation stays explainable. Supplying record_status establishes a
        provisional heading. person_id never changes.

        Args:
            person_id: Authority record to correct.
            reason_code: Closed correction reason code.
            surname: Replacement surname component.
            forenames: Replacement forename component.
            authorized_form: Replacement authorized heading; cannot be blank.
            fuller_form_of_name: Replacement fuller form.
            dates_of_birth: Replacement birth date or range.
            dates_of_death: Replacement death date or range.
            title_or_other_designation: Replacement title or other designation.
            numeral: Replacement numeral.
            identifiers: Replacement identifier list, each {scheme_code, value}.
            see_also_person_ids: Replacement see-also person_id list.
            affiliation_note: Replacement affiliation note.
            biographical_note: Replacement biographical note.
            record_status: provisional or established; merged is not settable here.
            note: Free-text explanation stored in the revision.

        Returns:
            The updated authority record in get_author shape with the full append-only
            revision chain and the new last_updated_at.
        """
        if not isinstance(person_id, str) or not person_id.strip():
            return _err("unknown_person", "No authority record exists with that person_id.", "person_id")
        if reason_code not in CORRECTION_REASON_CODES:
            return _err(
                "invalid_vocabulary_code",
                "reason_code is not a correction reason code.",
                "reason_code",
            )
        if record_status is not None and record_status not in ("provisional", "established"):
            return _err(
                "invalid_vocabulary_code",
                "record_status must be provisional or established.",
                "record_status",
            )
        for name, value in (
            ("surname", surname),
            ("forenames", forenames),
            ("authorized_form", authorized_form),
            ("fuller_form_of_name", fuller_form_of_name),
            ("dates_of_birth", dates_of_birth),
            ("dates_of_death", dates_of_death),
            ("title_or_other_designation", title_or_other_designation),
            ("numeral", numeral),
            ("affiliation_note", affiliation_note),
            ("biographical_note", biographical_note),
            ("note", note),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_parameter_type", f"{name} must be a string.", name)

        candidate = self._copy_state()
        person = candidate.authors.get(person_id)
        if person is None:
            return _err(
                "unknown_person",
                f"No authority record exists with person_id {person_id!r}.",
                "person_id",
            )
        if person.record_status == "merged":
            return _err(
                "merged_record",
                f"person_id {person_id} is merged into {person.merged_into_person_id}; "
                "correct the survivor or re-establish a separate authority.",
                "person_id",
            )
        if authorized_form is not None:
            if not authorized_form.strip():
                return _err(
                    "blank_authorized_form",
                    "An authorized form cannot be blank.",
                    "authorized_form",
                )
            for other in candidate.authors.values():
                if other.person_id == person.person_id or other.record_status == "merged":
                    continue
                if _norm_text(other.authorized_form) == _norm_text(authorized_form):
                    return _err(
                        "duplicate_authorized_form",
                        f"That authorized form already belongs to person_id {other.person_id}.",
                        "authorized_form",
                    )
        identifier_rows = None
        if identifiers is not None:
            identifier_rows, error = self._build_identifiers(candidate, identifiers, person.person_id)
            if error is not None:
                return error
        if see_also_person_ids is not None:
            if not isinstance(see_also_person_ids, list) or any(
                not isinstance(item, str) for item in see_also_person_ids
            ):
                return _err(
                    "invalid_parameter_type",
                    "see_also_person_ids must be a list of person_id strings.",
                    "see_also_person_ids",
                )
            for other in see_also_person_ids:
                if other not in candidate.authors:
                    return _err(
                        "unknown_person",
                        f"see_also_person_ids references unknown person_id {other!r}.",
                        "see_also_person_ids",
                    )
                if other == person.person_id:
                    return _err(
                        "self_reference",
                        "A record cannot be its own see-also link.",
                        "see_also_person_ids",
                    )

        changed: List[str] = []
        prior: Dict[str, object] = {}
        simple_fields = {
            "surname": surname,
            "forenames": forenames,
            "authorized_form": authorized_form,
            "fuller_form_of_name": fuller_form_of_name,
            "dates_of_birth": dates_of_birth,
            "dates_of_death": dates_of_death,
            "title_or_other_designation": title_or_other_designation,
            "numeral": numeral,
            "affiliation_note": affiliation_note,
            "biographical_note": biographical_note,
            "record_status": record_status,
        }
        for field_name, value in simple_fields.items():
            if value is None:
                continue
            current = getattr(person, field_name)
            replacement = value.strip() if isinstance(value, str) and field_name != "authorized_form" else value
            if field_name == "authorized_form":
                replacement = value.strip()
            if current != replacement:
                changed.append(field_name)
                prior[field_name] = current
                setattr(person, field_name, replacement)
        if identifier_rows is not None:
            current_ids = [row.model_dump() for row in person.identifiers]
            if current_ids != [row.model_dump() for row in identifier_rows]:
                changed.append("identifiers")
                prior["identifiers"] = current_ids
                person.identifiers = identifier_rows
        if see_also_person_ids is not None:
            if list(person.see_also_person_ids) != list(see_also_person_ids):
                changed.append("see_also_person_ids")
                prior["see_also_person_ids"] = list(person.see_also_person_ids)
                person.see_also_person_ids = list(dict.fromkeys(see_also_person_ids))

        if not changed:
            return _err(
                "no_change",
                "No supplied field differs from the current record; nothing was revised.",
                "person_id",
            )

        self._append_revision(person, changed, prior, reason_code, (note or "").strip(), candidate.current_time)
        response = self._serialize_author(candidate, person)
        self._install(candidate)
        return response

    @tool
    def merge_authors(
        self,
        survivor_person_id: str,
        merged_person_id: str,
        reason_code: Literal["duplicate_record", "wrong_authorized_form"],
        evidence_note: str,
        resolution_note: Optional[str] = None,
    ) -> dict:
        """Merge two authority records for one person into a root survivor.

        The merged record keeps its identifiers, variants and history but gains
        record_status merged and merged_into_person_id; every later read answers with the
        survivor's authorized form. Only establish_author with reinstates_person_id can
        reverse the merge.

        Args:
            survivor_person_id: Root, non-merged authority record that stays
                authoritative.
            merged_person_id: Non-merged record to mark as merged into the survivor.
            reason_code: duplicate_record or wrong_authorized_form.
            evidence_note: Evidence that both records describe the same person; cannot
                be blank.
            resolution_note: Documented resolution when the records carry apparently
                conflicting life dates.

        Returns:
            survivor and merged records, each with its revision number, merge links and
            retained variants and identifiers.
        """
        for name, value in (
            ("survivor_person_id", survivor_person_id),
            ("merged_person_id", merged_person_id),
            ("evidence_note", evidence_note),
            ("resolution_note", resolution_note),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_parameter_type", f"{name} must be a string.", name)
        if reason_code not in MERGE_REASON_CODES:
            return _err(
                "invalid_vocabulary_code",
                "reason_code must be duplicate_record or wrong_authorized_form.",
                "reason_code",
            )
        if not (evidence_note or "").strip():
            return _err(
                "missing_evidence_note",
                "evidence_note is required and cannot be blank.",
                "evidence_note",
            )
        if survivor_person_id == merged_person_id:
            return _err(
                "self_merge",
                "survivor_person_id and merged_person_id must differ.",
                "merged_person_id",
            )

        candidate = self._copy_state()
        survivor = candidate.authors.get(survivor_person_id or "")
        merged = candidate.authors.get(merged_person_id or "")
        for label, person in (("survivor_person_id", survivor), ("merged_person_id", merged)):
            if person is None:
                return _err(
                    "unknown_person",
                    f"{label} does not name an existing authority record.",
                    label,
                )
        if survivor.record_status == "merged":
            root = self._resolve_person(candidate.authors, survivor.person_id)
            return _err(
                "non_root_survivor",
                f"That survivor is itself merged; name the root survivor "
                f"root_survivor_person_id {root}.",
                "survivor_person_id",
            )
        if merged.record_status == "merged":
            return _err(
                "already_merged",
                f"person_id {merged_person_id} is already merged into "
                f"{merged.merged_into_person_id}.",
                "merged_person_id",
            )

        conflicts: List[str] = []
        for field_name in ("dates_of_birth", "dates_of_death"):
            left = (getattr(survivor, field_name) or "").strip()
            right = (getattr(merged, field_name) or "").strip()
            if left and right and left != right:
                conflicts.append(f"{field_name} {left!r} vs {right!r}")
        if conflicts and not (resolution_note or "").strip():
            return _err(
                "conflicting_life_dates",
                "The records carry different life dates ("
                + "; ".join(conflicts)
                + "); supply resolution_note documenting the resolution.",
                "merged_person_id",
            )

        now = candidate.current_time
        prior_merged = {
            "record_status": merged.record_status,
            "merged_into_person_id": merged.merged_into_person_id,
        }
        merged.record_status = "merged"
        merged.merged_into_person_id = survivor.person_id
        self._append_revision(
            merged,
            ["record_status", "merged_into_person_id"],
            prior_merged,
            reason_code,
            f"Merged into {survivor.person_id}: {(evidence_note or '').strip()}",
            now,
        )
        prior_survivor = {"merged_from_person_ids": list(survivor.merged_from_person_ids)}
        if merged.person_id not in survivor.merged_from_person_ids:
            survivor.merged_from_person_ids = list(survivor.merged_from_person_ids) + [merged.person_id]
        self._append_revision(
            survivor,
            ["merged_from_person_ids"],
            prior_survivor,
            reason_code,
            f"Absorbed {merged.person_id}: {(evidence_note or '').strip()}",
            now,
        )

        response = {
            "survivor": self._serialize_author(candidate, survivor),
            "merged": self._serialize_author(candidate, merged),
        }
        self._install(candidate)
        return response

    # -- work writes -------------------------------------------------------

    def _build_creator_links(
        self, candidate: LibraryCatalogModel, raw: Optional[List[Dict[str, str]]]
    ):
        if raw is None:
            return [], None
        if not isinstance(raw, list):
            return None, _err(
                "invalid_parameter_type",
                "creator_links must be a list of objects.",
                "creator_links",
            )
        links: List[CreatorLink] = []
        orders: List[int] = []
        for item in raw:
            if not isinstance(item, dict):
                return None, _err(
                    "invalid_creator_entry",
                    "Each creator_links entry must be an object with order, person_id, "
                    "relator_role_code and as_printed_name.",
                    "creator_links",
                )
            order = item.get("order")
            person_id = item.get("person_id")
            role = item.get("relator_role_code")
            printed = item.get("as_printed_name", "")
            if isinstance(order, bool) or not isinstance(order, int) or order < 1:
                return None, _err(
                    "invalid_creator_order",
                    "Each creator_links entry needs a positive integer order.",
                    "creator_links",
                )
            if order in orders:
                return None, _err(
                    "duplicate_creator_order",
                    f"Creator order {order} is repeated in this request.",
                    "creator_links",
                )
            orders.append(order)
            if not isinstance(person_id, str) or person_id not in candidate.authors:
                return None, _err(
                    "unknown_person",
                    f"creator_links references person_id {person_id!r}, which does not "
                    "exist; accepted values are existing person_id values.",
                    "creator_links",
                )
            if not isinstance(role, str) or role not in RELATOR_ROLE_CODES:
                return None, _err(
                    "invalid_vocabulary_code",
                    f"relator_role_code {role!r} is not a reference data code.",
                    "creator_links",
                )
            if not isinstance(printed, str):
                return None, _err(
                    "invalid_parameter_type",
                    "as_printed_name must be a string.",
                    "creator_links",
                )
            resolved = self._resolve_person(candidate.authors, person_id)
            links.append(
                CreatorLink(
                    order=order,
                    person_id=resolved,
                    relator_role_code=role,
                    as_printed_name=printed.strip(),
                )
            )
        links.sort(key=lambda row: row.order)
        return links, None

    @tool
    def register_work(
        self,
        preferred_title: str,
        form_of_work_code: Literal[
            "history",
            "local_history",
            "biography",
            "catalogue",
            "directory",
            "atlas",
            "guidebook",
            "exhibition_catalogue",
            "memoir",
        ],
        date_of_work: Optional[str] = None,
        original_language_code: str = "eng",
        creator_links: Optional[List[Dict[str, str]]] = None,
        subject_terms: Optional[List[str]] = None,
        geographic_area_code: Optional[str] = None,
        catalogue_note: Optional[str] = None,
    ) -> dict:
        """Register the abstract work behind a printed source and mint a work_id.

        Every creator link must reference an existing person_id with a legal relator
        role and a unique positive order; a merged person_id is stored as its root
        survivor. date_of_work is the original date of the work, not a printing date, and
        the derived status starts active.

        Args:
            preferred_title: Preferred title of the work, independent of any printing.
            form_of_work_code: Closed form of work code from the reference data.
            date_of_work: Original date of the work, not a printing date.
            original_language_code: ISO 639-2/B code of the original work; defaults to
                eng.
            creator_links: Objects {order, person_id, relator_role_code,
                as_printed_name}.
            subject_terms: LCSH-style subject terms, optionally with a geographic
                subdivision.
            geographic_area_code: MARC 043-style geographic area code.
            catalogue_note: Staff note about the work's identity.

        Returns:
            The registered work in get_work shape with revision_number 0, an empty
            revisions list and its created_at.
        """
        if not isinstance(preferred_title, str) or not preferred_title.strip():
            return _err(
                "blank_preferred_title",
                "preferred_title is required and cannot be blank.",
                "preferred_title",
            )
        if form_of_work_code not in FORM_OF_WORK_CODES:
            return _err(
                "invalid_vocabulary_code",
                "form_of_work_code is not a reference data code.",
                "form_of_work_code",
            )
        if original_language_code not in LANGUAGE_CODES:
            return _err(
                "invalid_vocabulary_code",
                "original_language_code is not a locally held ISO 639-2/B code.",
                "original_language_code",
            )
        for name, value in (
            ("date_of_work", date_of_work),
            ("geographic_area_code", geographic_area_code),
            ("catalogue_note", catalogue_note),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_parameter_type", f"{name} must be a string.", name)
        if date_of_work is not None:
            error = _invalid_date_error("date_of_work", date_of_work)
            if error is not None:
                return error
        if subject_terms is not None:
            if not isinstance(subject_terms, list) or any(
                not isinstance(item, str) for item in subject_terms
            ):
                return _err(
                    "invalid_parameter_type",
                    "subject_terms must be a list of strings.",
                    "subject_terms",
                )

        candidate = self._copy_state()
        links, error = self._build_creator_links(candidate, creator_links)
        if error is not None:
            return error

        new_id = self._alloc(candidate, "wk", "work_seq")
        now = candidate.current_time
        work = Work(
            work_id=new_id,
            preferred_title=preferred_title.strip(),
            form_of_work_code=form_of_work_code,
            date_of_work=(date_of_work or "").strip(),
            original_language_code=original_language_code,
            creator_links=links,
            subject_terms=[item.strip() for item in (subject_terms or [])],
            geographic_area_code=(geographic_area_code or "").strip(),
            catalogue_note=(catalogue_note or "").strip(),
            status="active",
            created_at=now,
            last_updated_at=now,
        )
        candidate.works[new_id] = work
        response = self._serialize_work(candidate, work)
        self._install(candidate)
        return response

    @tool
    def correct_work(
        self,
        work_id: str,
        reason_code: Literal[
            "mis_keyed_date",
            "mis_keyed_isbn",
            "wrong_publisher",
            "wrong_creator_order",
            "wrong_work_link",
            "wrong_authorized_form",
            "duplicate_record",
            "not_held",
            "reinstated_in_error",
        ],
        preferred_title: Optional[str] = None,
        form_of_work_code: Optional[
            Literal[
                "history",
                "local_history",
                "biography",
                "catalogue",
                "directory",
                "atlas",
                "guidebook",
                "exhibition_catalogue",
                "memoir",
            ]
        ] = None,
        date_of_work: Optional[str] = None,
        original_language_code: Optional[str] = None,
        creator_links: Optional[List[Dict[str, str]]] = None,
        subject_terms: Optional[List[str]] = None,
        geographic_area_code: Optional[str] = None,
        catalogue_note: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Append a correction to a work record, preserving the previous values.

        Only supplied fields change; creator_links replaces the ordered list and must
        reference existing person_ids. The derived status is never caller-set, and
        work_id never changes.

        Args:
            work_id: Work to correct.
            reason_code: Closed correction reason code.
            preferred_title: Replacement preferred title; cannot be blank.
            form_of_work_code: Replacement form of work code.
            date_of_work: Replacement original date of the work.
            original_language_code: Replacement ISO 639-2/B language code.
            creator_links: Replacement ordered creators, each {order, person_id,
                relator_role_code, as_printed_name}.
            subject_terms: Replacement subject terms.
            geographic_area_code: Replacement geographic area code.
            catalogue_note: Replacement staff note.
            note: Free-text explanation stored in the revision.

        Returns:
            The corrected work in get_work shape with the full append-only revisions
            chain and the new last_updated_at.
        """
        if not isinstance(work_id, str) or not work_id.strip():
            return _err("unknown_work", "No work exists with that work_id.", "work_id")
        if reason_code not in CORRECTION_REASON_CODES:
            return _err(
                "invalid_vocabulary_code",
                "reason_code is not a correction reason code.",
                "reason_code",
            )
        if form_of_work_code is not None and form_of_work_code not in FORM_OF_WORK_CODES:
            return _err(
                "invalid_vocabulary_code",
                "form_of_work_code is not a reference data code.",
                "form_of_work_code",
            )
        if original_language_code is not None and original_language_code not in LANGUAGE_CODES:
            return _err(
                "invalid_vocabulary_code",
                "original_language_code is not a locally held ISO 639-2/B code.",
                "original_language_code",
            )
        if preferred_title is not None and not (
            isinstance(preferred_title, str) and preferred_title.strip()
        ):
            return _err(
                "blank_preferred_title",
                "preferred_title cannot be blank.",
                "preferred_title",
            )
        for name, value in (
            ("date_of_work", date_of_work),
            ("geographic_area_code", geographic_area_code),
            ("catalogue_note", catalogue_note),
            ("note", note),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_parameter_type", f"{name} must be a string.", name)
        if date_of_work is not None:
            error = _invalid_date_error("date_of_work", date_of_work)
            if error is not None:
                return error
        if subject_terms is not None:
            if not isinstance(subject_terms, list) or any(
                not isinstance(item, str) for item in subject_terms
            ):
                return _err(
                    "invalid_parameter_type",
                    "subject_terms must be a list of strings.",
                    "subject_terms",
                )

        candidate = self._copy_state()
        work = candidate.works.get(work_id)
        if work is None:
            return _err(
                "unknown_work",
                f"No work exists with work_id {work_id!r}.",
                "work_id",
            )
        links = None
        if creator_links is not None:
            links, error = self._build_creator_links(candidate, creator_links)
            if error is not None:
                return error

        changed: List[str] = []
        prior: Dict[str, object] = {}
        simple_fields = {
            "preferred_title": preferred_title,
            "form_of_work_code": form_of_work_code,
            "date_of_work": date_of_work,
            "original_language_code": original_language_code,
            "geographic_area_code": geographic_area_code,
            "catalogue_note": catalogue_note,
        }
        for field_name, value in simple_fields.items():
            if value is None:
                continue
            replacement = value.strip()
            current = getattr(work, field_name)
            if current != replacement:
                changed.append(field_name)
                prior[field_name] = current
                setattr(work, field_name, replacement)
        if subject_terms is not None:
            replacement_terms = [item.strip() for item in subject_terms]
            if list(work.subject_terms) != replacement_terms:
                changed.append("subject_terms")
                prior["subject_terms"] = list(work.subject_terms)
                work.subject_terms = replacement_terms
        if links is not None:
            current_links = [row.model_dump() for row in work.creator_links]
            if current_links != [row.model_dump() for row in links]:
                changed.append("creator_links")
                prior["creator_links"] = current_links
                work.creator_links = links

        if not changed:
            return _err(
                "no_change",
                "No supplied field differs from the current record; nothing was revised.",
                "work_id",
            )

        self._append_revision(work, changed, prior, reason_code, (note or "").strip(), candidate.current_time)
        work.status = self._work_status(work.work_id, candidate.editions)
        response = self._serialize_work(candidate, work)
        self._install(candidate)
        return response

    # -- edition writes ----------------------------------------------------

    def _build_isbns(
        self,
        candidate: LibraryCatalogModel,
        raw: Optional[List[Dict[str, str]]],
        exclude_edition_id: Optional[str] = None,
    ):
        if raw is None:
            return [], None
        if not isinstance(raw, list):
            return None, _err(
                "invalid_parameter_type", "isbns must be a list of objects.", "isbns"
            )
        entries: List[IsbnEntry] = []
        seen: List[str] = []
        for item in raw:
            if not isinstance(item, dict):
                return None, _err(
                    "invalid_isbn_entry",
                    "Each isbns entry must be an object {isbn, form, status, note}.",
                    "isbns",
                )
            raw_isbn = item.get("isbn")
            status = item.get("status", "valid")
            note = item.get("note", "")
            form = item.get("form")
            if not isinstance(raw_isbn, str) or not raw_isbn.strip():
                return None, _err(
                    "missing_isbn", "Each isbns entry needs a non-blank isbn.", "isbns"
                )
            if status not in ISBN_STATUSES:
                return None, _err(
                    "invalid_vocabulary_code",
                    f"isbn status {status!r} must be valid or canceled_or_invalid.",
                    "isbns",
                )
            if not isinstance(note, str):
                return None, _err(
                    "invalid_parameter_type", "isbn note must be a string.", "isbns"
                )
            normalized = _norm_isbn(raw_isbn)
            scheme = _detect_scheme(normalized)
            if form is None:
                form = scheme if scheme in ISBN_FORMS else None
            if form not in ISBN_FORMS:
                return None, _err(
                    "invalid_vocabulary_code",
                    "isbn form must be isbn13 or isbn10.",
                    "isbns",
                )
            if status == "valid":
                if scheme == "other" or scheme != form:
                    return None, _err(
                        "isbn_check_digit_failed",
                        f"{raw_isbn!r} is not a well-formed {form} number.",
                        "isbns",
                    )
                if scheme == "isbn13":
                    expected = _isbn13_check_digit(normalized[:12])
                    found = normalized[12]
                else:
                    expected = _isbn10_check_digit(normalized[:9])
                    found = normalized[9]
                if expected != found:
                    return None, _err(
                        "isbn_check_digit_failed",
                        f"{raw_isbn!r} fails its ISO 2108 check digit "
                        f"(expected {expected}, found {found}).",
                        "isbns",
                    )
                equivalent = _isbn13_of(normalized, scheme)
                if equivalent in seen:
                    return None, _err(
                        "duplicate_isbn_in_request",
                        f"ISBN {raw_isbn!r} appears more than once in this request.",
                        "isbns",
                    )
                seen.append(equivalent or normalized)
                for other in candidate.editions.values():
                    if other.edition_id == exclude_edition_id:
                        continue
                    if equivalent and equivalent in self._edition_isbns_13(other):
                        return None, _err(
                            "isbn_attached_to_other_edition",
                            f"That ISBN already belongs to edition {other.edition_id}; "
                            "record it as canceled_or_invalid if it is a superseded "
                            "number.",
                            "isbns",
                        )
            entries.append(
                IsbnEntry(
                    isbn=raw_isbn.strip(),
                    form=form,
                    status=status,
                    note=note.strip(),
                )
            )
        return entries, None

    def _build_holdings(self, raw: Optional[List[Dict[str, str]]]):
        if raw is None:
            return [], None
        if not isinstance(raw, list):
            return None, _err(
                "invalid_parameter_type", "holdings must be a list of objects.", "holdings"
            )
        rows: List[Holding] = []
        for item in raw:
            if not isinstance(item, dict):
                return None, _err(
                    "invalid_holding_entry",
                    "Each holdings entry must be an object with call_number, "
                    "location_code, copy_number, copy_note and lending_terms.",
                    "holdings",
                )
            call_number = item.get("call_number", "")
            location = item.get("location_code", "local_history_room")
            copy_number = item.get("copy_number", 1)
            copy_note = item.get("copy_note", "")
            lending = item.get("lending_terms", "library_use_only")
            # The declared holdings schema is List[Dict[str, str]], so a copy number
            # arrives as text. A positive decimal integer written as a decimal string
            # is stored as that integer; zero, negative and non-numeric values are
            # still refused below.
            if isinstance(copy_number, str):
                text = copy_number.strip()
                if re.fullmatch(r"[0-9]+", text):
                    copy_number = int(text)
            if not isinstance(call_number, str) or not isinstance(copy_note, str):
                return None, _err(
                    "invalid_parameter_type",
                    "call_number and copy_note must be strings.",
                    "holdings",
                )
            if location not in LOCATION_CODES:
                return None, _err(
                    "invalid_vocabulary_code",
                    f"location_code {location!r} is not a reference data code.",
                    "holdings",
                )
            if lending not in LENDING_TERMS:
                return None, _err(
                    "invalid_vocabulary_code",
                    f"lending_terms {lending!r} is not a reference data code.",
                    "holdings",
                )
            if isinstance(copy_number, bool) or not isinstance(copy_number, int) or copy_number < 1:
                return None, _err(
                    "invalid_copy_number",
                    "copy_number must be a positive integer.",
                    "holdings",
                )
            rows.append(
                Holding(
                    call_number=call_number.strip(),
                    location_code=location,
                    copy_number=copy_number,
                    copy_note=copy_note.strip(),
                    lending_terms=lending,
                )
            )
        return rows, None

    def _build_printed_creators(self, raw: Optional[List[Dict[str, str]]]):
        if raw is None:
            return [], None
        if not isinstance(raw, list):
            return None, _err(
                "invalid_parameter_type",
                "creators_as_printed must be a list of objects.",
                "creators_as_printed",
            )
        rows: List[CreatorAsPrinted] = []
        orders: List[int] = []
        for item in raw:
            if not isinstance(item, dict):
                return None, _err(
                    "invalid_creator_entry",
                    "Each creators_as_printed entry must be an object with order, "
                    "name_as_printed and relator_term.",
                    "creators_as_printed",
                )
            order = item.get("order")
            name = item.get("name_as_printed", "")
            term = item.get("relator_term", "")
            if isinstance(order, bool) or not isinstance(order, int) or order < 1:
                return None, _err(
                    "invalid_creator_order",
                    "Each creators_as_printed entry needs a positive integer order.",
                    "creators_as_printed",
                )
            if order in orders:
                return None, _err(
                    "duplicate_creator_order",
                    f"Printed creator order {order} is repeated in this request.",
                    "creators_as_printed",
                )
            orders.append(order)
            if not isinstance(name, str) or not isinstance(term, str):
                return None, _err(
                    "invalid_parameter_type",
                    "name_as_printed and relator_term must be strings.",
                    "creators_as_printed",
                )
            rows.append(
                CreatorAsPrinted(
                    order=order, name_as_printed=name.strip(), relator_term=term.strip()
                )
            )
        rows.sort(key=lambda row: row.order)
        return rows, None

    @tool
    def register_edition(
        self,
        work_id: str,
        title_proper: str,
        place_of_publication: str,
        publisher: str,
        publication_date: str,
        publication_date_precision: Literal["year", "month", "season", "circa", "unknown"],
        statement_of_responsibility: Optional[str] = None,
        edition_statement: Optional[str] = None,
        publication_date_inferred: bool = False,
        publication_status_code: Literal[
            "single_known_date", "multiple_dates", "questionable", "unknown", "continuing"
        ] = "single_known_date",
        copyright_date: Optional[str] = None,
        impression_or_printing_note: Optional[str] = None,
        isbns: Optional[List[Dict[str, str]]] = None,
        extent: Optional[str] = None,
        dimensions: Optional[str] = None,
        series_statement: Optional[str] = None,
        language_code: str = "eng",
        general_notes: Optional[List[str]] = None,
        creators_as_printed: Optional[List[Dict[str, str]]] = None,
        held_by_library: bool = True,
        holdings: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Register a printing under an existing work and mint an edition_id.

        Printed ISBD facts are recorded as printed; publication_date is a display string
        and always needs a precision code. Every valid ISBN is check-digit verified and
        may belong to only one active edition; a superseded number is recorded as
        canceled_or_invalid and retained. An edition with an empty isbns list is normal.

        Args:
            work_id: Existing work under which the printing is registered.
            title_proper: Title proper as printed (MARC 245 $a).
            place_of_publication: Place of publication as printed.
            publisher: Publisher or issuing body as printed.
            publication_date: Publication date display string, kept as printed.
            publication_date_precision: year, month, season, circa or unknown.
            statement_of_responsibility: Statement of responsibility as printed.
            edition_statement: Edition statement as printed (MARC 250 $a).
            publication_date_inferred: True when the date is bracketed or supplied;
                defaults to false.
            publication_status_code: MARC 008/06 code; defaults to single_known_date.
            copyright_date: Copyright date as printed.
            impression_or_printing_note: Printing or impression statement.
            isbns: Objects {isbn, form, status, note}; form is isbn13 or isbn10 and
                status is valid or canceled_or_invalid.
            extent: Extent as printed (MARC 300 $a).
            dimensions: Dimensions as printed (MARC 300 $c).
            series_statement: Series statement as printed.
            language_code: ISO 639-2/B code; defaults to eng.
            general_notes: Staff-readable general notes (MARC 5xx).
            creators_as_printed: Objects {order, name_as_printed, relator_term}.
            held_by_library: Whether the library holds this printing; defaults to true.
            holdings: Objects {call_number, location_code, copy_number, copy_note,
                lending_terms}; copy_number is a positive integer, supplied either as
                a number or as a decimal string such as "1".

        Returns:
            The new edition in get_edition shape with status active, revision_number 0
            and an empty revisions list; edition_id is the printing key handed
            downstream.
        """
        if not isinstance(work_id, str) or not work_id.strip():
            return _err("unknown_work", "work_id is required.", "work_id")
        for name, value in (
            ("title_proper", title_proper),
            ("place_of_publication", place_of_publication),
            ("publisher", publisher),
            ("publication_date", publication_date),
            ("statement_of_responsibility", statement_of_responsibility),
            ("edition_statement", edition_statement),
            ("copyright_date", copyright_date),
            ("impression_or_printing_note", impression_or_printing_note),
            ("extent", extent),
            ("dimensions", dimensions),
            ("series_statement", series_statement),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_parameter_type", f"{name} must be a string.", name)
        for name, value in (
            ("publication_date", publication_date),
            ("copyright_date", copyright_date),
        ):
            if value is not None:
                error = _invalid_date_error(name, value)
                if error is not None:
                    return error
        if not (title_proper or "").strip():
            return _err("blank_title_proper", "title_proper cannot be blank.", "title_proper")
        if publication_date_precision not in PUBLICATION_DATE_PRECISIONS:
            return _err(
                "invalid_vocabulary_code",
                "publication_date_precision is not a reference data code.",
                "publication_date_precision",
            )
        if not (publication_date or "").strip():
            return _err(
                "missing_publication_date_precision",
                "A publication_date is required and must be accompanied by its precision.",
                "publication_date",
            )
        if publication_status_code not in PUBLICATION_STATUS_CODES:
            return _err(
                "invalid_vocabulary_code",
                "publication_status_code is not a reference data code.",
                "publication_status_code",
            )
        if language_code not in LANGUAGE_CODES:
            return _err(
                "invalid_vocabulary_code",
                "language_code is not a locally held ISO 639-2/B code.",
                "language_code",
            )
        for name, value in (
            ("publication_date_inferred", publication_date_inferred),
            ("held_by_library", held_by_library),
        ):
            if not isinstance(value, bool):
                return _err("invalid_parameter_type", f"{name} must be a boolean.", name)
        if general_notes is not None:
            if not isinstance(general_notes, list) or any(
                not isinstance(item, str) for item in general_notes
            ):
                return _err(
                    "invalid_parameter_type",
                    "general_notes must be a list of strings.",
                    "general_notes",
                )

        candidate = self._copy_state()
        work = candidate.works.get(work_id)
        if work is None:
            return _err(
                "unknown_work",
                f"No work exists with work_id {work_id!r}.",
                "work_id",
            )
        isbn_rows, error = self._build_isbns(candidate, isbns)
        if error is not None:
            return error
        holding_rows, error = self._build_holdings(holdings)
        if error is not None:
            return error
        printed_rows, error = self._build_printed_creators(creators_as_printed)
        if error is not None:
            return error

        new_id = self._alloc(candidate, "ed", "edition_seq")
        now = candidate.current_time
        edition = Edition(
            edition_id=new_id,
            work_id=work.work_id,
            title_proper=title_proper.strip(),
            statement_of_responsibility=(statement_of_responsibility or "").strip(),
            edition_statement=(edition_statement or "").strip(),
            place_of_publication=place_of_publication.strip(),
            publisher=publisher.strip(),
            publication_date=publication_date.strip(),
            publication_date_precision=publication_date_precision,
            publication_date_inferred=publication_date_inferred,
            publication_status_code=publication_status_code,
            copyright_date=(copyright_date or "").strip(),
            impression_or_printing_note=(impression_or_printing_note or "").strip(),
            isbns=isbn_rows,
            extent=(extent or "").strip(),
            dimensions=(dimensions or "").strip(),
            series_statement=(series_statement or "").strip(),
            language_code=language_code,
            general_notes=[item.strip() for item in (general_notes or [])],
            creators_as_printed=printed_rows,
            held_by_library=held_by_library,
            holdings=holding_rows,
            status="active",
            created_at=now,
            last_updated_at=now,
        )
        candidate.editions[new_id] = edition
        work.status = self._work_status(work.work_id, candidate.editions)
        response = self._serialize_edition(edition)
        self._install(candidate)
        return response

    @tool
    def correct_edition(
        self,
        edition_id: str,
        reason_code: Literal[
            "mis_keyed_date",
            "mis_keyed_isbn",
            "wrong_publisher",
            "wrong_creator_order",
            "wrong_work_link",
            "wrong_authorized_form",
            "duplicate_record",
            "not_held",
            "reinstated_in_error",
        ],
        work_id: Optional[str] = None,
        title_proper: Optional[str] = None,
        statement_of_responsibility: Optional[str] = None,
        edition_statement: Optional[str] = None,
        place_of_publication: Optional[str] = None,
        publisher: Optional[str] = None,
        publication_date: Optional[str] = None,
        publication_date_precision: Optional[
            Literal["year", "month", "season", "circa", "unknown"]
        ] = None,
        publication_date_inferred: Optional[bool] = None,
        publication_status_code: Optional[
            Literal[
                "single_known_date", "multiple_dates", "questionable", "unknown", "continuing"
            ]
        ] = None,
        copyright_date: Optional[str] = None,
        impression_or_printing_note: Optional[str] = None,
        isbns: Optional[List[Dict[str, str]]] = None,
        extent: Optional[str] = None,
        dimensions: Optional[str] = None,
        series_statement: Optional[str] = None,
        language_code: Optional[str] = None,
        general_notes: Optional[List[str]] = None,
        creators_as_printed: Optional[List[Dict[str, str]]] = None,
        held_by_library: Optional[bool] = None,
        holdings: Optional[List[Dict[str, str]]] = None,
        reinstate: bool = False,
        note: Optional[str] = None,
    ) -> dict:
        """Append a correction to an edition, optionally reinstating a withdrawn one.

        Only supplied fields change and each call appends a revision with prior_values,
        so the curator can see exactly what changed since an earlier check. A withdrawn
        edition needs reinstate true, and its valid ISBN must then not also be carried by
        another active edition. edition_id never changes.

        Args:
            edition_id: Edition to correct; the identifier itself is immutable.
            reason_code: Closed correction reason code.
            work_id: Replacement work link for a mis-linked edition.
            title_proper: Replacement title proper.
            statement_of_responsibility: Replacement statement of responsibility.
            edition_statement: Replacement edition statement.
            place_of_publication: Replacement place of publication.
            publisher: Replacement publisher.
            publication_date: Replacement publication date display string.
            publication_date_precision: Precision for the supplied publication_date.
            publication_date_inferred: Replacement inferred flag.
            publication_status_code: Replacement MARC 008/06 status code.
            copyright_date: Replacement copyright date.
            impression_or_printing_note: Replacement printing note.
            isbns: Replacement ISBN list, each {isbn, form, status, note}.
            extent: Replacement extent.
            dimensions: Replacement dimensions.
            series_statement: Replacement series statement.
            language_code: Replacement ISO 639-2/B language code.
            general_notes: Replacement general notes.
            creators_as_printed: Replacement printed creators, each {order,
                name_as_printed, relator_term}.
            held_by_library: Replacement held flag.
            holdings: Replacement holdings, each {call_number, location_code,
                copy_number, copy_note, lending_terms}; copy_number is a positive
                integer, supplied either as a number or as a decimal string such as
                "1".
            reinstate: True to reinstate a withdrawn edition; defaults to false.
            note: Free-text explanation stored in the revision.

        Returns:
            The corrected edition in get_edition shape with the full append-only
            revisions chain and the new last_updated_at.
        """
        if not isinstance(edition_id, str) or not edition_id.strip():
            return _err(
                "unknown_edition", "No edition exists with that edition_id.", "edition_id"
            )
        if reason_code not in CORRECTION_REASON_CODES:
            return _err(
                "invalid_vocabulary_code",
                "reason_code is not a correction reason code.",
                "reason_code",
            )
        if publication_date_precision is not None and (
            publication_date_precision not in PUBLICATION_DATE_PRECISIONS
        ):
            return _err(
                "invalid_vocabulary_code",
                "publication_date_precision is not a reference data code.",
                "publication_date_precision",
            )
        if publication_status_code is not None and (
            publication_status_code not in PUBLICATION_STATUS_CODES
        ):
            return _err(
                "invalid_vocabulary_code",
                "publication_status_code is not a reference data code.",
                "publication_status_code",
            )
        if language_code is not None and language_code not in LANGUAGE_CODES:
            return _err(
                "invalid_vocabulary_code",
                "language_code is not a locally held ISO 639-2/B code.",
                "language_code",
            )
        if title_proper is not None and not (
            isinstance(title_proper, str) and title_proper.strip()
        ):
            return _err("blank_title_proper", "title_proper cannot be blank.", "title_proper")
        for name, value in (
            ("work_id", work_id),
            ("title_proper", title_proper),
            ("statement_of_responsibility", statement_of_responsibility),
            ("edition_statement", edition_statement),
            ("place_of_publication", place_of_publication),
            ("publisher", publisher),
            ("publication_date", publication_date),
            ("copyright_date", copyright_date),
            ("impression_or_printing_note", impression_or_printing_note),
            ("extent", extent),
            ("dimensions", dimensions),
            ("series_statement", series_statement),
            ("note", note),
        ):
            if value is not None and not isinstance(value, str):
                return _err("invalid_parameter_type", f"{name} must be a string.", name)
        for name, value in (
            ("publication_date", publication_date),
            ("copyright_date", copyright_date),
        ):
            if value is not None:
                error = _invalid_date_error(name, value)
                if error is not None:
                    return error
        for name, value in (
            ("publication_date_inferred", publication_date_inferred),
            ("held_by_library", held_by_library),
            ("reinstate", reinstate),
        ):
            if value is not None and not isinstance(value, bool):
                return _err("invalid_parameter_type", f"{name} must be a boolean.", name)
        if general_notes is not None:
            if not isinstance(general_notes, list) or any(
                not isinstance(item, str) for item in general_notes
            ):
                return _err(
                    "invalid_parameter_type",
                    "general_notes must be a list of strings.",
                    "general_notes",
                )
        if publication_date is not None and publication_date_precision is None:
            return _err(
                "missing_publication_date_precision",
                "A supplied publication_date needs its publication_date_precision.",
                "publication_date_precision",
            )

        candidate = self._copy_state()
        edition = candidate.editions.get(edition_id)
        if edition is None:
            return _err(
                "unknown_edition",
                f"No edition exists with edition_id {edition_id!r}.",
                "edition_id",
            )
        if edition.status == "withdrawn" and not reinstate:
            return _err(
                "edition_withdrawn",
                "This edition is withdrawn; supply reinstate true to correct and "
                "reinstate it.",
                "edition_id",
            )
        previous_work_id = edition.work_id
        new_work = None
        if work_id is not None:
            new_work = candidate.works.get(work_id)
            if new_work is None:
                return _err(
                    "unknown_work",
                    f"No work exists with work_id {work_id!r}.",
                    "work_id",
                )
        isbn_rows = None
        if isbns is not None:
            isbn_rows, error = self._build_isbns(candidate, isbns, edition.edition_id)
            if error is not None:
                return error
        holding_rows = None
        if holdings is not None:
            holding_rows, error = self._build_holdings(holdings)
            if error is not None:
                return error
        printed_rows = None
        if creators_as_printed is not None:
            printed_rows, error = self._build_printed_creators(creators_as_printed)
            if error is not None:
                return error

        changed: List[str] = []
        prior: Dict[str, object] = {}
        if reinstate and edition.status == "withdrawn":
            for entry in edition.isbns:
                if entry.status != "valid":
                    continue
                equivalent = _isbn_entry_13(entry)
                for other in candidate.editions.values():
                    if other.edition_id == edition.edition_id or other.status != "active":
                        continue
                    if equivalent and equivalent in self._edition_isbns_13(other):
                        return _err(
                            "duplicate_isbn_on_active_edition",
                            f"ISBN {entry.isbn} is now carried by active edition "
                            f"{other.edition_id}; correct the ISBN list before "
                            "reinstating.",
                            "isbns",
                        )
            changed.extend(["status", "withdrawal"])
            prior["status"] = edition.status
            prior["withdrawal"] = edition.withdrawal.model_dump() if edition.withdrawal else None
            edition.status = "active"
            edition.withdrawal = None

        simple_fields = {
            "title_proper": title_proper,
            "statement_of_responsibility": statement_of_responsibility,
            "edition_statement": edition_statement,
            "place_of_publication": place_of_publication,
            "publisher": publisher,
            "publication_date": publication_date,
            "publication_date_precision": publication_date_precision,
            "copyright_date": copyright_date,
            "impression_or_printing_note": impression_or_printing_note,
            "extent": extent,
            "dimensions": dimensions,
            "series_statement": series_statement,
            "language_code": language_code,
        }
        for field_name, value in simple_fields.items():
            if value is None:
                continue
            replacement = value.strip()
            current = getattr(edition, field_name)
            if current != replacement:
                changed.append(field_name)
                prior[field_name] = current
                setattr(edition, field_name, replacement)
        for field_name, value in (
            ("publication_date_inferred", publication_date_inferred),
            ("publication_status_code", publication_status_code),
            ("held_by_library", held_by_library),
        ):
            if value is None:
                continue
            current = getattr(edition, field_name)
            if current != value:
                changed.append(field_name)
                prior[field_name] = current
                setattr(edition, field_name, value)
        if new_work is not None and new_work.work_id != edition.work_id:
            changed.append("work_id")
            prior["work_id"] = edition.work_id
            edition.work_id = new_work.work_id
        if general_notes is not None:
            replacement_notes = [item.strip() for item in general_notes]
            if list(edition.general_notes) != replacement_notes:
                changed.append("general_notes")
                prior["general_notes"] = list(edition.general_notes)
                edition.general_notes = replacement_notes
        if isbn_rows is not None:
            current_isbns = [row.model_dump() for row in edition.isbns]
            if current_isbns != [row.model_dump() for row in isbn_rows]:
                changed.append("isbns")
                prior["isbns"] = current_isbns
                edition.isbns = isbn_rows
        if holding_rows is not None:
            current_holdings = [row.model_dump() for row in edition.holdings]
            if current_holdings != [row.model_dump() for row in holding_rows]:
                changed.append("holdings")
                prior["holdings"] = current_holdings
                edition.holdings = holding_rows
        if printed_rows is not None:
            current_printed = [row.model_dump() for row in edition.creators_as_printed]
            if current_printed != [row.model_dump() for row in printed_rows]:
                changed.append("creators_as_printed")
                prior["creators_as_printed"] = current_printed
                edition.creators_as_printed = printed_rows

        if not changed:
            return _err(
                "no_change",
                "No supplied field differs from the current record; nothing was revised.",
                "edition_id",
            )

        self._append_revision(
            edition, changed, prior, reason_code, (note or "").strip(), candidate.current_time
        )
        for work in candidate.works.values():
            work.status = self._work_status(work.work_id, candidate.editions)
        response = self._serialize_edition(edition)
        self._install(candidate)
        return response

    @tool
    def withdraw_edition(
        self,
        edition_id: str,
        reason_code: Literal["duplicate_record", "recorded_in_error", "not_held", "superseded"],
        note: str,
        replaced_by_edition_id: Optional[str] = None,
    ) -> dict:
        """Withdraw an edition so it stops being a citation candidate but stays readable.

        The identifier, ISBNs and revision history stay resolvable through get_edition
        and search_catalogue with include_withdrawn, while resolve_citation and
        get_public_entry stop offering it. Only correct_edition with reinstate true
        returns it to candidate status.

        Args:
            edition_id: Edition to withdraw.
            reason_code: duplicate_record, recorded_in_error, not_held or superseded.
            note: Why the edition is withdrawn; cannot be blank.
            replaced_by_edition_id: Existing non-withdrawn edition of the same work that
                supersedes this one.

        Returns:
            The withdrawn edition with its status, withdrawal block, revision_number and
            the appended revision chain.
        """
        if not isinstance(edition_id, str) or not edition_id.strip():
            return _err(
                "unknown_edition", "No edition exists with that edition_id.", "edition_id"
            )
        if reason_code not in WITHDRAWAL_REASON_CODES:
            return _err(
                "invalid_vocabulary_code",
                "reason_code must be duplicate_record, recorded_in_error, not_held or "
                "superseded.",
                "reason_code",
            )
        if not isinstance(note, str) or not note.strip():
            return _err(
                "missing_withdrawal_note",
                "A withdrawal requires a non-blank note.",
                "note",
            )
        if replaced_by_edition_id is not None and not isinstance(replaced_by_edition_id, str):
            return _err(
                "invalid_parameter_type",
                "replaced_by_edition_id must be a string.",
                "replaced_by_edition_id",
            )

        candidate = self._copy_state()
        edition = candidate.editions.get(edition_id)
        if edition is None:
            return _err(
                "unknown_edition",
                f"No edition exists with edition_id {edition_id!r}.",
                "edition_id",
            )
        if edition.status == "withdrawn":
            return _err(
                "already_withdrawn",
                f"Edition {edition_id} is already withdrawn.",
                "edition_id",
            )
        if replaced_by_edition_id is not None:
            replacement = candidate.editions.get(replaced_by_edition_id)
            if replacement is None:
                return _err(
                    "unknown_edition",
                    f"replaced_by_edition_id {replaced_by_edition_id!r} does not exist.",
                    "replaced_by_edition_id",
                )
            if replacement.work_id != edition.work_id:
                return _err(
                    "replacement_of_different_work",
                    f"replaced_by_edition_id {replaced_by_edition_id} belongs to work "
                    f"{replacement.work_id}, not {edition.work_id}.",
                    "replaced_by_edition_id",
                )
            if replacement.status == "withdrawn":
                return _err(
                    "replacement_withdrawn",
                    "replaced_by_edition_id must be an active edition.",
                    "replaced_by_edition_id",
                )

        now = candidate.current_time
        prior = {
            "status": edition.status,
            "withdrawal": edition.withdrawal.model_dump() if edition.withdrawal else None,
        }
        edition.status = "withdrawn"
        edition.withdrawal = Withdrawal(
            reason_code=reason_code,
            note=note.strip(),
            withdrawn_at=now,
            replaced_by_edition_id=replaced_by_edition_id,
        )
        self._append_revision(
            edition,
            ["status", "withdrawal"],
            prior,
            reason_code,
            note.strip(),
            now,
        )
        for work in candidate.works.values():
            work.status = self._work_status(work.work_id, candidate.editions)
        response = self._serialize_edition(edition)
        self._install(candidate)
        return response


TOOL_CLASS = LibraryCatalog

"""TitleIndex: Marston Library's bibliographic catalogue of record.

Works, editions and person authority records for the cataloguer at Marston
Library, Calder University, Ashbury, Wisconsin.
"""

from __future__ import annotations

import re
import json
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

DraftValue = Union[
    str, int, float, bool, List[str], List[Dict[str, Union[str, int]]], Dict[str, str]
]

# --------------------------------------------------------------------------
# Closed catalogues
# --------------------------------------------------------------------------

VARIANT_TYPE_CODES = [
    ("fuller_form", "Fuller form of name"),
    ("initials_expansion", "Expansion of initials"),
    ("pseudonym", "Pseudonym"),
    ("earlier_name", "Earlier name"),
    ("later_name", "Later name"),
    ("married_name", "Married name"),
    ("transliteration", "Transliteration"),
    ("title_of_nobility", "Title of nobility"),
    ("source_misspelling", "Misspelling in source"),
]
VARIANT_TYPE_VALUES = [c for c, _ in VARIANT_TYPE_CODES]

CREATOR_ROLE_CODES = [
    ("aut", "author"),
    ("edt", "editor"),
    ("trl", "translator"),
    ("ill", "illustrator"),
    ("com", "compiler"),
    ("aui", "author of introduction"),
]
CREATOR_ROLE_VALUES = [c for c, _ in CREATOR_ROLE_CODES]

IDENTIFIER_SCHEMES = [
    ("isbn13", "ISBN-13"),
    ("isbn10", "ISBN-10"),
    ("lc_control_number", "LC control number"),
    ("isni", "ISNI"),
    ("orcid", "ORCID iD"),
]
IDENTIFIER_SCHEME_VALUES = [c for c, _ in IDENTIFIER_SCHEMES]
PERSON_IDENTIFIER_SCHEMES = ["lc_control_number", "isni", "orcid", "local"]

RESOURCE_KIND_VALUES = [
    "monograph",
    "edited_volume",
    "reference_work",
    "thesis",
    "conference_proceedings",
    "serial_volume",
    "anthology",
]

EDITION_FORMAT_VALUES = [
    "print_hardback",
    "print_paperback",
    "ebook_pdf",
    "ebook_epub",
    "audiobook_cd",
]

ISBN_STATUS_VALUES = ["valid", "cancelled_invalid"]

PERSON_RECORD_STATUS_VALUES = ["established", "provisional", "deprecated_merged"]

CORRECTION_REASON_VALUES = [
    "wrong_publication_year",
    "wrong_copyright_year",
    "wrong_isbn",
    "wrong_edition_statement",
    "wrong_publisher",
    "wrong_creator_order",
    "mislinked_work",
    "mis_keyed_title",
    "withdrawn_in_error",
    "duplicate_record",
    "not_held",
]

LANGUAGE_CODES = [
    ("eng", "English"),
    ("fre", "French"),
    ("ger", "German"),
    ("spa", "Spanish"),
    ("lat", "Latin"),
    ("ita", "Italian"),
]
LANGUAGE_VALUES = [c for c, _ in LANGUAGE_CODES]

CATALOGUE_CURRENT_THROUGH = "2026-07-17"

# --------------------------------------------------------------------------
# Nested record models
# --------------------------------------------------------------------------


class VariantAccessPoint(BaseModel):
    variant_form: str = Field(description="The name form as found in a source.")
    variant_type_code: Literal[
        "fuller_form",
        "initials_expansion",
        "pseudonym",
        "earlier_name",
        "later_name",
        "married_name",
        "transliteration",
        "title_of_nobility",
        "source_misspelling",
    ] = Field(description="Closed variant type code.")
    source_note: str = Field(description="MARC 670-style source where the form was found.")
    added_at: str = Field(description="ISO 8601 timestamp with -05:00.")


class PersonIdentifier(BaseModel):
    scheme_code: Literal["lc_control_number", "isni", "orcid", "local"] = Field(
        description="Identifier scheme; no DOI or registry scheme exists here."
    )
    value: str = Field(description="Identifier value.")


class CreatorLink(BaseModel):
    person_id: str = Field(description="per_NNNNNN of an existing authority record.")
    role_code: Literal["aut", "edt", "trl", "ill", "com", "aui"] = Field(
        description="MARC relator code."
    )
    order: int = Field(ge=1, description="1-based attribution order; 1 is primary.")


class WorkRevision(BaseModel):
    revision_number: int = Field(ge=1, description="Revision sequence number.")
    at: str = Field(description="ISO 8601 timestamp with -05:00.")
    reason_code: Optional[str] = Field(default=None, description="Correction reason code.")
    note: str = Field(default="", description="What changed and the evidence.")
    changed_fields: List[str] = Field(default_factory=list, description="Fields changed.")
    previous_values: Dict[str, str] = Field(
        default_factory=dict, description="JSON-encoded previous values by field name."
    )


class IsbnEntry(BaseModel):
    isbn13: str = Field(description="Normalised ISBN-13, 13 digits.")
    isbn10: Optional[str] = Field(default=None, description="Paired ISBN-10, null for 979.")
    format_code: Literal[
        "print_hardback",
        "print_paperback",
        "ebook_pdf",
        "ebook_epub",
        "audiobook_cd",
    ] = Field(description="Edition format code.")
    status: Literal["valid", "cancelled_invalid"] = Field(
        description="valid blocks another active edition; cancelled_invalid is audit only."
    )


class HoldingsItem(BaseModel):
    shelfmark: str = Field(description="Internal shelfmark; never leaves get_edition.")
    copies: int = Field(ge=0, description="Number of copies held.")
    branch_code: str = Field(description="Internal branch code.")


class Withdrawal(BaseModel):
    reason_code: str = Field(description="Reason the edition was withdrawn.")
    note: str = Field(default="", description="Why the edition is withdrawn.")
    superseded_by_edition_id: Optional[str] = Field(
        default=None, description="Replacement edition, when the withdrawal is a supersession."
    )
    withdrawn_at: str = Field(description="ISO 8601 timestamp with -05:00.")


class EditionRevision(BaseModel):
    revision_number: int = Field(ge=1, description="Revision sequence number.")
    at: str = Field(description="ISO 8601 timestamp with -05:00.")
    reason_code: Optional[str] = Field(default=None, description="Correction reason code.")
    note: str = Field(default="", description="What changed and the evidence.")
    changed_fields: List[str] = Field(default_factory=list, description="Fields changed.")
    previous_values: Dict[str, str] = Field(
        default_factory=dict, description="JSON-encoded previous values by field name."
    )


# --------------------------------------------------------------------------
# Record models
# --------------------------------------------------------------------------


class AuthorPerson(BaseModel):
    person_id: str = Field(description="per_NNNNNN, stable and never reissued.")
    authorized_form: str = Field(description="Rendered authorized access point.")
    surname: str = Field(description="Family name component.")
    forenames: str = Field(default="", description="Forename(s) as established.")
    fuller_form_of_name: Optional[str] = Field(
        default=None, description="Spelled-out forenames (MARC 378)."
    )
    dates_of_birth: Optional[str] = Field(default=None, description="Birth year or date.")
    dates_of_death: Optional[str] = Field(default=None, description="Death year or date.")
    title_or_other_designation: Optional[str] = Field(
        default=None, description="Designation such as Sir or Sister."
    )
    numeral: Optional[str] = Field(default=None, description="Numeral such as III.")
    variant_access_points: List[VariantAccessPoint] = Field(
        default_factory=list, description="See-from tracings."
    )
    identifiers: List[PersonIdentifier] = Field(
        default_factory=list, description="Standard identifiers by scheme."
    )
    affiliation_note: Optional[str] = Field(default=None, description="Short affiliation note.")
    biographical_note: Optional[str] = Field(default=None, description="Short biographical note.")
    record_status: Literal["established", "provisional", "deprecated_merged"] = Field(
        default="established", description="Authority record status."
    )
    merged_into_person_id: Optional[str] = Field(
        default=None, description="Survivor person_id while deprecated_merged."
    )
    merged_from_person_ids: List[str] = Field(
        default_factory=list, description="person_ids merged into this survivor."
    )
    see_also_person_ids: List[str] = Field(
        default_factory=list, description="Related identities such as pseudonyms."
    )
    source_found: List[str] = Field(
        default_factory=list, description="MARC 670-style evidence notes."
    )
    established_at: str = Field(description="ISO 8601 timestamp with -05:00.")
    last_updated_at: str = Field(description="ISO 8601 timestamp with -05:00.")
    revision_number: int = Field(default=1, ge=1, description="Increments on every change.")


class Work(BaseModel):
    work_id: str = Field(description="wrk_NNNNNN, stable and never reissued.")
    preferred_title: str = Field(description="RDA preferred title for the work.")
    form_of_work_code: Literal[
        "monograph",
        "edited_volume",
        "reference_work",
        "thesis",
        "conference_proceedings",
        "serial_volume",
        "anthology",
    ] = Field(description="Form of work code.")
    date_of_work: str = Field(default="", description="Original date of the work.")
    original_language_code: Literal["eng", "fre", "ger", "spa", "lat", "ita"] = Field(
        default="eng", description="ISO 639-2/B original language."
    )
    creator_links: List[CreatorLink] = Field(
        default_factory=list, description="Ordered authority-controlled attribution."
    )
    subject_terms: List[str] = Field(default_factory=list, description="Free subject terms.")
    status: Literal["active", "suppressed"] = Field(
        default="active", description="Derived from whether any edition is active."
    )
    catalogue_note: Optional[str] = Field(default=None, description="Cataloguer note.")
    revision_number: int = Field(default=1, ge=1, description="Number of recorded revisions.")
    revisions: List[WorkRevision] = Field(
        default_factory=list, description="Append-only revision history."
    )
    last_updated_at: str = Field(description="ISO 8601 timestamp with -05:00.")


class Edition(BaseModel):
    edition_id: str = Field(description="ed_NNNNNN, retained after withdrawal.")
    work_id: str = Field(description="The Work this manifestation belongs to.")
    title_proper: str = Field(description="Title as printed (MARC 245 $a).")
    statement_of_responsibility: Optional[str] = Field(
        default=None, description="Responsibility statement as printed (245 $c)."
    )
    edition_statement: Optional[str] = Field(
        default=None, description="Edition statement as printed (250 $a)."
    )
    publisher: Optional[str] = Field(default=None, description="Publisher as printed.")
    place_of_publication: Optional[str] = Field(default=None, description="Place as printed.")
    publication_date: Optional[str] = Field(default=None, description="YYYY or YYYY-MM-DD.")
    publication_date_precision: Literal["year", "month", "day"] = Field(
        default="year", description="How much of publication_date is known."
    )
    publication_date_inferred: bool = Field(
        default=False, description="True when the date was supplied, not printed."
    )
    copyright_date: Optional[str] = Field(default=None, description="Copyright year only.")
    impression_or_printing_note: Optional[str] = Field(
        default=None, description="Reprint or printing note for this same edition."
    )
    isbns: List[IsbnEntry] = Field(default_factory=list, description="ISBNs of this edition.")
    extent: Optional[str] = Field(default=None, description="Extent statement (300 $a).")
    series_statement: Optional[str] = Field(default=None, description="Series statement.")
    language_code: Literal["eng", "fre", "ger", "spa", "lat", "ita"] = Field(
        default="eng", description="ISO 639-2/B language of this manifestation."
    )
    general_notes: List[str] = Field(default_factory=list, description="Free general notes.")
    creators_as_printed: List[str] = Field(
        default_factory=list, description="person_ids in printed title-page order."
    )
    held_by_library: bool = Field(
        default=False, description="The only holdings fact that leaves the catalogue."
    )
    holdings_internal: List[HoldingsItem] = Field(
        default_factory=list, description="Internal holdings; returned only by get_edition."
    )
    status: Literal["active", "withdrawn"] = Field(
        default="active", description="Edition record status."
    )
    withdrawal: Optional[Withdrawal] = Field(
        default=None, description="Withdrawal block, retained in revision history."
    )
    revision_number: int = Field(default=1, ge=1, description="Number of recorded revisions.")
    revisions: List[EditionRevision] = Field(
        default_factory=list, description="Append-only revision history."
    )
    last_updated_at: str = Field(description="ISO 8601 timestamp with -05:00.")


class CatalogueDraft(BaseModel):
    draft_id: str = Field(description="draft_NNNNNN identifier.")
    draft_type: Literal["work", "edition", "person"] = Field(
        description="Fixes which consuming tool may take the draft."
    )
    draft_fields: Dict[str, DraftValue] = Field(
        default_factory=dict, description="Partial target-record fields by key."
    )
    based_on_id: Optional[str] = Field(
        default=None, description="Record the draft proposes to correct; never applied."
    )
    created_at: str = Field(description="ISO 8601 timestamp with -05:00.")
    updated_at: str = Field(description="ISO 8601 timestamp with -05:00.")


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T15:00:00+00:00",
        description="The single clock; tools stamp records from it.",
    )
    people: Dict[str, AuthorPerson] = Field(default_factory=dict, description="Authority records.")
    works: Dict[str, Work] = Field(default_factory=dict, description="Work records.")
    editions: Dict[str, Edition] = Field(default_factory=dict, description="Edition records.")
    drafts: Dict[str, CatalogueDraft] = Field(default_factory=dict, description="Unsent drafts.")
    person_seq: int = Field(default=0, ge=0, description="Last issued person id number.")
    work_seq: int = Field(default=0, ge=0, description="Last issued work id number.")
    edition_seq: int = Field(default=0, ge=0, description="Last issued edition id number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft id number.")


# --------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/people", "/works", "/editions", "/drafts"],
    "advance": [],
    "protected": [
        "/current_time",
        "/person_seq",
        "/work_seq",
        "/edition_seq",
        "/draft_seq",
        "/people/*/person_id",
        "/works/*/work_id",
        "/editions/*/edition_id",
        "/drafts/*/draft_id",
    ],
    "collections": {
        "/people": {"key": "person_id", "counter": "/person_seq"},
        "/works": {"key": "work_id", "counter": "/work_seq"},
        "/editions": {"key": "edition_id", "counter": "/edition_seq"},
        "/drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


# --------------------------------------------------------------------------
# Normalisation and matching helpers
# --------------------------------------------------------------------------

_YEAR_RE = re.compile(r"\b\d{4}(?:-\d{0,4})?\b")
_PAREN_RE = re.compile(r"\([^)]*\)")


def _fold(text: str) -> str:
    """Lower-case and strip combining marks so matching is diacritic-insensitive."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _fold(text))


def _tokens(text: str) -> List[str]:
    folded = _PAREN_RE.sub(" ", _fold(text))
    folded = _YEAR_RE.sub(" ", folded)
    folded = re.sub(r"[^a-z0-9 ]+", " ", folded)
    return [tok for tok in folded.split() if tok]


def _token_compatible(left: str, right: str) -> bool:
    if left == right:
        return True
    if len(left) == 1 and right.startswith(left):
        return True
    if len(right) == 1 and left.startswith(right):
        return True
    return False


def _surname_of(person: "AuthorPerson") -> str:
    toks = _tokens(person.surname)
    return toks[-1] if toks else _compact(person.surname)


def _held_forenames(held: str, surname_tok: str) -> List[str]:
    return [tok for tok in _tokens(held) if tok != surname_tok]


def _components_match(held: str, person: "AuthorPerson") -> Optional[str]:
    """Return 'forenames' when held name form is compatible with the person's own
    name components (surname plus forenames/fuller form), else None."""
    surname_tok = _surname_of(person)
    if not surname_tok:
        return None
    if surname_tok not in _tokens(held):
        return None
    held_fore = _held_forenames(held, surname_tok)
    if not held_fore:
        return "surname"
    cand = _tokens(person.forenames) + _tokens(person.fuller_form_of_name or "")
    if not cand:
        return None
    index = 0
    for token in held_fore:
        found = False
        while index < len(cand):
            candidate = cand[index]
            index += 1
            if _token_compatible(token, candidate):
                found = True
                break
        if not found:
            return None
    return "forenames"


def _variant_match(held: str, person: "AuthorPerson", form: str) -> bool:
    surname_tok = _surname_of(person)
    if surname_tok and surname_tok not in _tokens(held):
        return False
    held_fore = _held_forenames(held, surname_tok)
    if not held_fore:
        return True
    form_fore = _held_forenames(form, surname_tok)
    if not form_fore:
        return False
    return all(
        any(_token_compatible(token, candidate) for candidate in form_fore)
        for token in held_fore
    )


def _name_matches(held: str, person: "AuthorPerson") -> Optional[str]:
    """Return the match basis of a held name form against one person, or None."""
    if not held.strip():
        return None
    if _compact(held) == _compact(person.authorized_form):
        return "exact_authorized_form"
    for variant in person.variant_access_points:
        if _variant_match(held, person, variant.variant_form):
            return "variant_form"
    if _components_match(held, person):
        return "surname_only_ambiguous"
    return None


def _split_name_forms(author_as_held: str) -> List[str]:
    forms: List[str] = []
    for chunk in re.split(r"\s+and\s+|;", author_as_held):
        chunk = chunk.strip().strip(".")
        if not chunk:
            continue
        if chunk.count(",") >= 2:
            forms.extend(part.strip() for part in chunk.split(",") if part.strip())
        else:
            forms.append(chunk)
    return forms


def _normalise_isbn(raw: str) -> str:
    return re.sub(r"[^0-9Xx]", "", raw or "").upper()


def _isbn13_check(first_twelve: str) -> str:
    total = sum((1 if index % 2 == 0 else 3) * int(digit) for index, digit in enumerate(first_twelve))
    return str((10 - total % 10) % 10)


def _isbn13_valid(value: str) -> bool:
    if len(value) != 13 or not value.isdigit():
        return False
    return _isbn13_check(value[:12]) == value[12]


def _isbn10_check(first_nine: str) -> str:
    total = sum((10 - index) * (10 if digit == "X" else int(digit)) for index, digit in enumerate(first_nine))
    check = (11 - total % 11) % 11
    return "X" if check == 10 else str(check)


def _isbn10_valid(value: str) -> bool:
    if len(value) != 10:
        return False
    if not value[:9].isdigit() or not (value[9].isdigit() or value[9] == "X"):
        return False
    return _isbn10_check(value[:9]) == value[9]


def _isbn13_to_isbn10(value: str) -> Optional[str]:
    if not value.startswith("978"):
        return None
    first_nine = value[3:12]
    return first_nine + _isbn10_check(first_nine)


def _isbn10_to_isbn13(value: str) -> Optional[str]:
    first_twelve = "978" + value[:9]
    return first_twelve + _isbn13_check(first_twelve)


def _render_authorized_form(
    surname: str,
    forenames: str,
    fuller_form: Optional[str],
    dates_of_birth: Optional[str],
    dates_of_death: Optional[str],
    designation: Optional[str],
    numeral: Optional[str],
) -> str:
    rendered = (surname or "").strip()
    fore = (forenames or "").strip()
    if fuller_form:
        fore = f"{fore} ({fuller_form})".strip() if fore else f"({fuller_form})"
    if fore:
        rendered += ", " + fore
    if dates_of_birth and dates_of_death:
        rendered += f", {dates_of_birth}-{dates_of_death}"
    elif dates_of_birth:
        rendered += f", {dates_of_birth}-"
    elif dates_of_death:
        rendered += f", -{dates_of_death}"
    if designation:
        rendered += ", " + designation
    if numeral:
        rendered += ", " + numeral
    return rendered


# --------------------------------------------------------------------------
# Authoring validation
# --------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants a Seed or Advance edit must not break."""
    people = after.get("people") or {}
    works = after.get("works") or {}
    editions = after.get("editions") or {}

    for work_id, work in works.items():
        for link in work.get("creator_links") or []:
            person_id = link.get("person_id")
            if person_id not in people:
                raise ValueError(
                    f"work {work_id} field creator_links references unknown person {person_id!r}; "
                    f"accepted values are existing person_id keys of /people, e.g. {sorted(people)[:1]}"
                )
    for edition_id, edition in editions.items():
        work_id = edition.get("work_id")
        if work_id not in works:
            raise ValueError(
                f"edition {edition_id} field work_id references unknown work {work_id!r}; "
                f"accepted values are existing work_id keys of /works, e.g. {sorted(works)[:1]}"
            )
        for person_id in edition.get("creators_as_printed") or []:
            if person_id not in people:
                raise ValueError(
                    f"edition {edition_id} field creators_as_printed references unknown person {person_id!r}; "
                    f"accepted values are existing person_id keys of /people"
                )

    forms: Dict[str, str] = {}
    for person_id, person in people.items():
        if person.get("record_status") == "deprecated_merged":
            continue
        key = _compact(person.get("authorized_form") or "")
        if key in forms:
            raise ValueError(
                f"person {person_id} field authorized_form duplicates {forms[key]!r}; "
                "add dates, a fuller form or a designation so each heading is unique"
            )
        forms[key] = person_id
    for person_id, person in people.items():
        for variant in person.get("variant_access_points") or []:
            key = _compact(variant.get("variant_form") or "")
            if key in forms and forms[key] != person_id:
                raise ValueError(
                    f"person {person_id} field variant_access_points repeats a name form already held by "
                    f"{forms[key]!r}; a name form resolves to exactly one person"
                )
            forms[key] = person_id

    registered: Dict[str, str] = {}
    for edition_id in sorted(editions):
        edition = editions[edition_id]
        if edition.get("status") != "active":
            continue
        for isbn in edition.get("isbns") or []:
            if isbn.get("status") != "valid":
                continue
            for value in (isbn.get("isbn13"), isbn.get("isbn10")):
                if not value:
                    continue
                if value in registered and registered[value] != edition_id:
                    raise ValueError(
                        f"edition {edition_id} field isbns repeats ISBN {value} already on active edition "
                        f"{registered[value]!r}; mark it cancelled_invalid or withdraw the other edition"
                    )
                registered[value] = edition_id


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _contains(haystack: str, needle: str) -> bool:
    return _fold(needle) in _fold(haystack or "")


STAMP_ESTABLISHED = "2026-07-13T14:30:00-05:00"
STAMP_WORK = "2026-07-14T09:05:00-05:00"
STAMP_ED2 = "2026-07-15T11:20:00-05:00"
STAMP_ED3 = "2026-07-16T15:40:00-05:00"


def _opening_state() -> dict:
    """The catalogue's opening world at 2026-07-20T15:00:00+00:00."""
    people = {
        "per_000001": {
            "person_id": "per_000001",
            "authorized_form": "Abernathy, Ruth E., 1958-",
            "surname": "Abernathy",
            "forenames": "Ruth E.",
            "fuller_form_of_name": "Ruth Ellen",
            "dates_of_birth": "1958",
            "dates_of_death": None,
            "title_or_other_designation": None,
            "numeral": None,
            "variant_access_points": [
                {
                    "variant_form": "Abernathy, R. E. (Ruth Ellen), 1958-",
                    "variant_type_code": "initials_expansion",
                    "source_note": "Civic memory and the post-industrial city, 2011: t.p. (Ruth E. Abernathy)",
                    "added_at": STAMP_WORK,
                },
                {
                    "variant_form": "Abernathy, Ruth Ellen, 1958-",
                    "variant_type_code": "fuller_form",
                    "source_note": "Civic memory and the post-industrial city, 2011: t.p. (Ruth E. Abernathy)",
                    "added_at": STAMP_WORK,
                },
            ],
            "identifiers": [
                {"scheme_code": "lc_control_number", "value": "n 2010012345"},
                {"scheme_code": "orcid", "value": "0000-0002-1825-0097"},
            ],
            "affiliation_note": "Urban historian, Calder University",
            "biographical_note": "Writes on deindustrialisation and civic memory.",
            "record_status": "established",
            "merged_into_person_id": None,
            "merged_from_person_ids": [],
            "see_also_person_ids": [],
            "source_found": [
                "Civic memory and the post-industrial city, 2011: t.p. (Ruth E. Abernathy)"
            ],
            "established_at": STAMP_ESTABLISHED,
            "last_updated_at": STAMP_WORK,
            "revision_number": 2,
        },
        "per_000002": {
            "person_id": "per_000002",
            "authorized_form": "Abernathy, Ruth, 1971-",
            "surname": "Abernathy",
            "forenames": "Ruth",
            "fuller_form_of_name": None,
            "dates_of_birth": "1971",
            "dates_of_death": None,
            "title_or_other_designation": None,
            "numeral": None,
            "variant_access_points": [],
            "identifiers": [],
            "affiliation_note": "Architectural historian",
            "biographical_note": "Writes on architectural archives and urban form.",
            "record_status": "established",
            "merged_into_person_id": None,
            "merged_from_person_ids": [],
            "see_also_person_ids": [],
            "source_found": ["Urban form and the archive, 2016: t.p. (Ruth Abernathy)"],
            "established_at": "2026-07-13T15:10:00-05:00",
            "last_updated_at": "2026-07-13T15:10:00-05:00",
            "revision_number": 1,
        },
        "per_000003": {
            "person_id": "per_000003",
            "authorized_form": "Okonkwo, Daniel Chukwu, 1966-",
            "surname": "Okonkwo",
            "forenames": "Daniel Chukwu",
            "fuller_form_of_name": "Daniel Chukwu",
            "dates_of_birth": "1966",
            "dates_of_death": None,
            "title_or_other_designation": None,
            "numeral": None,
            "variant_access_points": [
                {
                    "variant_form": "Okonkwo, Daniel C., 1966-",
                    "variant_type_code": "initials_expansion",
                    "source_note": "Civic memory and the post-industrial city, 2019: t.p. (Daniel C. Okonkwo)",
                    "added_at": STAMP_ED2,
                }
            ],
            "identifiers": [{"scheme_code": "isni", "value": "0000000123456789"}],
            "affiliation_note": "Urban sociologist, Calder University",
            "biographical_note": "Writes on civic institutions and urban sociology.",
            "record_status": "established",
            "merged_into_person_id": None,
            "merged_from_person_ids": [],
            "see_also_person_ids": [],
            "source_found": [
                "Civic memory and the post-industrial city, 2011: t.p. (Daniel C. Okonkwo)"
            ],
            "established_at": "2026-07-13T15:30:00-05:00",
            "last_updated_at": STAMP_ED2,
            "revision_number": 2,
        },
        "per_000004": {
            "person_id": "per_000004",
            "authorized_form": "Marchetti, Elena, 1954-",
            "surname": "Marchetti",
            "forenames": "Elena",
            "fuller_form_of_name": None,
            "dates_of_birth": "1954",
            "dates_of_death": None,
            "title_or_other_designation": None,
            "numeral": None,
            "variant_access_points": [
                {
                    "variant_form": "Serra, Elena",
                    "variant_type_code": "pseudonym",
                    "source_note": "Encyclopedia of urban studies, 2014: signed article (Elena Serra)",
                    "added_at": STAMP_ESTABLISHED,
                }
            ],
            "identifiers": [{"scheme_code": "local", "value": "marston-authority-4471"}],
            "affiliation_note": "Reference editor, Marston Library",
            "biographical_note": "Writes encyclopedia articles on urban studies under a pseudonym.",
            "record_status": "established",
            "merged_into_person_id": None,
            "merged_from_person_ids": [],
            "see_also_person_ids": [],
            "source_found": ["Encyclopedia of urban studies, 2014: t.p."],
            "established_at": STAMP_ESTABLISHED,
            "last_updated_at": STAMP_ESTABLISHED,
            "revision_number": 1,
        },
    }
    works = {
        "wrk_000001": {
            "work_id": "wrk_000001",
            "preferred_title": "Civic memory and the post-industrial city",
            "form_of_work_code": "monograph",
            "date_of_work": "2011",
            "original_language_code": "eng",
            "creator_links": [
                {"person_id": "per_000001", "role_code": "aut", "order": 1},
                {"person_id": "per_000003", "role_code": "aut", "order": 2},
            ],
            "subject_terms": ["urban history", "civic memory", "deindustrialization"],
            "status": "active",
            "catalogue_note": "Two same-surname authors exist in the authority file; attribution is authority-controlled.",
            "revision_number": 1,
            "revisions": [
                {
                    "revision_number": 1,
                    "at": STAMP_WORK,
                    "reason_code": None,
                    "note": "Work registered.",
                    "changed_fields": [],
                    "previous_values": {},
                }
            ],
            "last_updated_at": STAMP_WORK,
        },
        "wrk_000002": {
            "work_id": "wrk_000002",
            "preferred_title": "Urban form and the archive",
            "form_of_work_code": "monograph",
            "date_of_work": "2016",
            "original_language_code": "eng",
            "creator_links": [{"person_id": "per_000002", "role_code": "aut", "order": 1}],
            "subject_terms": ["archives", "urban form", "architectural history"],
            "status": "active",
            "catalogue_note": None,
            "revision_number": 1,
            "revisions": [
                {
                    "revision_number": 1,
                    "at": STAMP_ED3,
                    "reason_code": None,
                    "note": "Work registered.",
                    "changed_fields": [],
                    "previous_values": {},
                }
            ],
            "last_updated_at": STAMP_ED3,
        },
    }
    editions = {
        "ed_000001": {
            "edition_id": "ed_000001",
            "work_id": "wrk_000001",
            "title_proper": "Civic memory and the post-industrial city",
            "statement_of_responsibility": "Ruth E. Abernathy and Daniel C. Okonkwo.",
            "edition_statement": "1st ed.",
            "publisher": "Polity Press",
            "place_of_publication": "Cambridge",
            "publication_date": "2011",
            "publication_date_precision": "year",
            "publication_date_inferred": False,
            "copyright_date": None,
            "impression_or_printing_note": "Reprinted 2016",
            "isbns": [
                {
                    "isbn13": "9780300251234",
                    "isbn10": "0300251238",
                    "format_code": "print_hardback",
                    "status": "valid",
                }
            ],
            "extent": "xii, 412 pages",
            "series_statement": None,
            "language_code": "eng",
            "general_notes": ["Includes bibliographical references and index."],
            "creators_as_printed": ["per_000001", "per_000003"],
            "held_by_library": True,
            "holdings_internal": [
                {"shelfmark": "HN80.A2 A24 2011", "copies": 3, "branch_code": "MARSTON-MAIN"}
            ],
            "status": "active",
            "withdrawal": None,
            "revision_number": 1,
            "revisions": [
                {
                    "revision_number": 1,
                    "at": STAMP_WORK,
                    "reason_code": None,
                    "note": "Edition registered.",
                    "changed_fields": [],
                    "previous_values": {},
                }
            ],
            "last_updated_at": STAMP_WORK,
        },
        "ed_000002": {
            "edition_id": "ed_000002",
            "work_id": "wrk_000001",
            "title_proper": "Civic memory and the post-industrial city",
            "statement_of_responsibility": "Daniel C. Okonkwo and Ruth E. Abernathy.",
            "edition_statement": "2nd ed., revised",
            "publisher": "Polity Press",
            "place_of_publication": "Cambridge",
            "publication_date": "2019",
            "publication_date_precision": "year",
            "publication_date_inferred": False,
            "copyright_date": "2018",
            "impression_or_printing_note": None,
            "isbns": [
                {
                    "isbn13": "9781108412346",
                    "isbn10": None,
                    "format_code": "print_hardback",
                    "status": "valid",
                },
                {
                    "isbn13": "9781108412353",
                    "isbn10": None,
                    "format_code": "print_paperback",
                    "status": "valid",
                },
            ],
            "extent": "xii, 412 pages",
            "series_statement": "Urban studies series",
            "language_code": "eng",
            "general_notes": ["Revised edition of the 2011 monograph."],
            "creators_as_printed": ["per_000003", "per_000001"],
            "held_by_library": True,
            "holdings_internal": [
                {"shelfmark": "HN80.A2 A24 2019", "copies": 2, "branch_code": "MARSTON-MAIN"}
            ],
            "status": "active",
            "withdrawal": None,
            "revision_number": 1,
            "revisions": [
                {
                    "revision_number": 1,
                    "at": STAMP_ED2,
                    "reason_code": None,
                    "note": "Edition registered.",
                    "changed_fields": [],
                    "previous_values": {},
                }
            ],
            "last_updated_at": STAMP_ED2,
        },
        "ed_000003": {
            "edition_id": "ed_000003",
            "work_id": "wrk_000002",
            "title_proper": "Urban form and the archive",
            "statement_of_responsibility": "Ruth Abernathy.",
            "edition_statement": "1st ed.",
            "publisher": "University of Chicago Press",
            "place_of_publication": "Chicago",
            "publication_date": "2016",
            "publication_date_precision": "year",
            "publication_date_inferred": False,
            "copyright_date": "2016",
            "impression_or_printing_note": None,
            "isbns": [
                {
                    "isbn13": "9780226812342",
                    "isbn10": "0226812340",
                    "format_code": "print_hardback",
                    "status": "valid",
                }
            ],
            "extent": "xiv, 298 pages",
            "series_statement": None,
            "language_code": "eng",
            "general_notes": [],
            "creators_as_printed": ["per_000002"],
            "held_by_library": True,
            "holdings_internal": [
                {"shelfmark": "NA9050.A73 2016", "copies": 1, "branch_code": "MARSTON-MAIN"}
            ],
            "status": "active",
            "withdrawal": None,
            "revision_number": 1,
            "revisions": [
                {
                    "revision_number": 1,
                    "at": STAMP_ED3,
                    "reason_code": None,
                    "note": "Edition registered.",
                    "changed_fields": [],
                    "previous_values": {},
                }
            ],
            "last_updated_at": STAMP_ED3,
        },
    }
    return {
        "current_time": "2026-07-20T15:00:00+00:00",
        "people": people,
        "works": works,
        "editions": editions,
        "drafts": {},
        "person_seq": 4,
        "work_seq": 2,
        "edition_seq": 3,
        "draft_seq": 0,
    }


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------


class TitleIndex:
    """Marston Library's bibliographic catalogue of record."""

    def __init__(self, config: dict):
        merged = _opening_state()
        if config:
            merged.update(config)
        self.config = MainModel(**merged)

    # -- infrastructure -------------------------------------------------

    def _now(self) -> str:
        instant = datetime.fromisoformat(self.config.current_time)
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        return (
            instant.astimezone(timezone(timedelta(hours=-5)))
            .replace(microsecond=0)
            .isoformat()
        )

    def _error(self, code: str, message: str, field: Optional[str] = None) -> dict:
        body = {"success": False, "error": {"code": code, "message": message}}
        if field:
            body["error"]["field"] = field
        return body

    def _next_id(self, kind: str) -> str:
        attrs = {
            "person": ("person_seq", "per_", self.config.people),
            "work": ("work_seq", "wrk_", self.config.works),
            "edition": ("edition_seq", "ed_", self.config.editions),
            "draft": ("draft_seq", "draft_", self.config.drafts),
        }
        attr, prefix, collection = attrs[kind]
        number = getattr(self.config, attr) + 1
        while f"{prefix}{number:06d}" in collection:
            number += 1
        setattr(self.config, attr, number)
        return f"{prefix}{number:06d}"

    def _work_ids_for_person(self, person_id: str) -> List[str]:
        return [
            work_id
            for work_id in sorted(self.config.works)
            if any(link.person_id == person_id for link in self.config.works[work_id].creator_links)
        ]

    def _edition_years(self, edition: "Edition") -> List[int]:
        years: List[int] = []
        if edition.publication_date:
            match = re.match(r"^(\d{4})", edition.publication_date)
            if match:
                years.append(int(match.group(1)))
        if edition.copyright_date:
            match = re.match(r"^(\d{4})", edition.copyright_date)
            if match:
                years.append(int(match.group(1)))
        if edition.impression_or_printing_note:
            for found in re.findall(r"\b(\d{4})\b", edition.impression_or_printing_note):
                years.append(int(found))
        return years

    def _edition_has_isbn(self, edition: "Edition", raw: str) -> bool:
        wanted = _normalise_isbn(raw)
        if not wanted:
            return False
        for entry in edition.isbns:
            if wanted in {entry.isbn13, entry.isbn10 or ""}:
                return True
        return False

    def _person_matches_name(self, person_id: str, name: str) -> bool:
        person = self.config.people.get(person_id)
        if person is None:
            return False
        return _name_matches(name, person) is not None

    def _match_work(self, work: "Work", filters: dict) -> bool:
        if "title" in filters and not _contains(work.preferred_title, filters["title"]):
            return False
        if "isbn" in filters or "year" in filters:
            return False
        if "resource_kind" in filters and work.form_of_work_code != filters["resource_kind"]:
            return False
        if "author_name" in filters:
            if not any(
                self._person_matches_name(link.person_id, filters["author_name"])
                for link in work.creator_links
            ):
                return False
        if "query" in filters:
            needle = filters["query"]
            if not (
                _contains(work.preferred_title, needle)
                or any(_contains(term, needle) for term in work.subject_terms)
            ):
                return False
        return True

    def _match_edition(self, edition: "Edition", filters: dict, include_withdrawn: bool) -> bool:
        work = self.config.works.get(edition.work_id)
        if work is None:
            return False
        if edition.status == "withdrawn" and not include_withdrawn:
            return False
        if work.status == "suppressed" and not include_withdrawn:
            return False
        if "title" in filters and not (
            _contains(edition.title_proper, filters["title"])
            or _contains(work.preferred_title, filters["title"])
        ):
            return False
        if "isbn" in filters and not self._edition_has_isbn(edition, filters["isbn"]):
            return False
        if "year" in filters and filters["year"] not in self._edition_years(edition):
            return False
        if "resource_kind" in filters and work.form_of_work_code != filters["resource_kind"]:
            return False
        if "author_name" in filters:
            if not any(
                self._person_matches_name(person_id, filters["author_name"])
                for person_id in edition.creators_as_printed
            ):
                return False
        if "query" in filters:
            needle = filters["query"]
            haystacks = [
                edition.title_proper,
                edition.publisher or "",
                edition.edition_statement or "",
            ]
            if not any(_contains(text, needle) for text in haystacks):
                return False
        return True

    def _match_person(self, person: "AuthorPerson", filters: dict) -> bool:
        if person.record_status == "deprecated_merged":
            return False
        if any(key in filters for key in ("title", "isbn", "year")):
            return False
        if "resource_kind" in filters:
            kinds = [
                self.config.works[work_id].form_of_work_code
                for work_id in self._work_ids_for_person(person.person_id)
            ]
            if filters["resource_kind"] not in kinds:
                return False
        if "author_name" in filters and _name_matches(filters["author_name"], person) is None:
            return False
        if "query" in filters:
            needle = filters["query"]
            forms = [person.authorized_form] + [v.variant_form for v in person.variant_access_points]
            if not any(_contains(form, needle) for form in forms):
                return False
        return True

    def _work_card(self, work: "Work") -> dict:
        editions = [
            edition for edition in self.config.editions.values() if edition.work_id == work.work_id
        ]
        editions.sort(key=lambda edition: edition.edition_id)
        active_ids = [e.edition_id for e in editions if e.status == "active"]
        creators = []
        for link in sorted(work.creator_links, key=lambda item: item.order):
            person = self.config.people.get(link.person_id)
            creators.append(
                {
                    "person_id": link.person_id,
                    "authorized_form": person.authorized_form if person else None,
                    "role_code": link.role_code,
                    "order": link.order,
                }
            )
        return {
            "work_id": work.work_id,
            "preferred_title": work.preferred_title,
            "form_of_work_code": work.form_of_work_code,
            "date_of_work": work.date_of_work,
            "status": work.status,
            "creators": creators,
            "edition_count": len(editions),
            "active_edition_ids": active_ids,
        }

    def _edition_summary(self, edition: "Edition") -> dict:
        return {
            "edition_id": edition.edition_id,
            "work_id": edition.work_id,
            "title_proper": edition.title_proper,
            "edition_statement": edition.edition_statement,
            "publication_date": edition.publication_date,
            "publication_date_precision": edition.publication_date_precision,
            "copyright_date": edition.copyright_date,
            "isbns": [
                {
                    "isbn13": entry.isbn13,
                    "isbn10": entry.isbn10,
                    "format_code": entry.format_code,
                    "status": entry.status,
                }
                for entry in edition.isbns
            ],
            "held_by_library": edition.held_by_library,
            "status": edition.status,
        }

    def _person_match_detail(self, name: str, person: "AuthorPerson") -> Optional[dict]:
        basis = _name_matches(name, person)
        if basis is None:
            return None
        matched_form = person.authorized_form
        if basis == "variant_form":
            for variant in person.variant_access_points:
                if _variant_match(name, person, variant.variant_form):
                    matched_form = variant.variant_form
                    break
        elif basis == "surname_only_ambiguous":
            matched_form = name
        return {"basis": basis, "matched_form": matched_form}

    def _distinguishing(self, person: "AuthorPerson") -> str:
        parts: List[str] = []
        dates = ""
        if person.dates_of_birth:
            dates = f"{person.dates_of_birth}-"
            if person.dates_of_death:
                dates += person.dates_of_death
        elif person.dates_of_death:
            dates = f"-{person.dates_of_death}"
        if dates:
            parts.append(f"dates {dates}")
        if person.fuller_form_of_name:
            parts.append(f"fuller form {person.fuller_form_of_name}")
        if person.title_or_other_designation:
            parts.append(f"designation {person.title_or_other_designation}")
        if person.affiliation_note:
            parts.append(person.affiliation_note)
        return "; ".join(parts) if parts else "no distinguishing element recorded"

    # -- discovery and resolution ---------------------------------------

    @tool
    def search_catalogue(
        self,
        query: Optional[str] = None,
        title: Optional[str] = None,
        author_name: Optional[str] = None,
        isbn: Optional[str] = None,
        year: Optional[int] = None,
        resource_kind: Optional[str] = None,
        include_withdrawn: bool = False,
        page: int = 1,
        per_page: int = 25,
    ) -> dict:
        """Search works, editions and person authority records for a held citation.

        Field filters combine with AND; query is a free-text OR across all three record
        kinds. Withdrawn editions and suppressed works appear only when include_withdrawn
        is true. Holdings, shelfmarks and drafts are never returned.

        Args:
            query: Free text matched against work titles, subject terms, edition titles,
                publishers and person authorized and variant forms.
            title: Title fragment matched against work preferred titles and edition titles.
            author_name: Any name form, matched against authorized forms and every variant
                access point; a surname alone may return several persons.
            isbn: ISBN-13 or ISBN-10; hyphens and spaces are ignored, both statuses match.
            year: Four-digit year matched against publication, copyright and impression years.
            resource_kind: Restricts results to one form_of_work_code.
            include_withdrawn: Include withdrawn editions and suppressed works; default false.
            page: 1-based page of results; default 1.
            per_page: Results per page, 1-100; default 25.

        Returns:
            An SRU-style envelope: numberOfRecords, startRecord and maximumRecords plus the
            page's works, editions and persons. Each work card carries work_id and active
            edition ids; each person carries person_id and match_basis for the next read.
        """
        for name, value in (
            ("query", query),
            ("title", title),
            ("author_name", author_name),
            ("isbn", isbn),
        ):
            if value is not None and not isinstance(value, str):
                return self._error("invalid_argument", f"{name} must be a string.", name)
        if year is not None and not _is_int(year):
            return self._error("invalid_argument", "year must be an integer.", "year")
        if year is not None and not 1000 <= year <= 9999:
            return self._error("invalid_argument", "year must be a four-digit year.", "year")
        if resource_kind is not None and resource_kind not in RESOURCE_KIND_VALUES:
            return self._error(
                "invalid_resource_kind",
                "resource_kind is not a known form of work code; read get_reference_data.",
                "resource_kind",
            )
        if not isinstance(include_withdrawn, bool):
            return self._error(
                "invalid_argument", "include_withdrawn must be a boolean.", "include_withdrawn"
            )
        if not _is_int(page) or not _is_int(per_page):
            return self._error("invalid_argument", "page and per_page must be integers.", "page")
        if page < 1:
            return self._error("invalid_argument", "page must be 1 or greater.", "page")
        if per_page < 1 or per_page > 100:
            return self._error("invalid_argument", "per_page must be between 1 and 100.", "per_page")

        filters: Dict[str, object] = {}
        for key, value in (
            ("query", query),
            ("title", title),
            ("author_name", author_name),
            ("isbn", isbn),
        ):
            if isinstance(value, str) and value.strip():
                filters[key] = value.strip()
        if year is not None:
            filters["year"] = year
        if resource_kind:
            filters["resource_kind"] = resource_kind
        if not filters:
            return self._error(
                "no_fields_supplied", "Supply query or at least one field filter.", "query"
            )

        records: List[tuple] = []
        for work_id in sorted(self.config.works):
            work = self.config.works[work_id]
            if self._match_work(work, filters):
                records.append(("work", self._work_card(work)))
        for edition_id in sorted(self.config.editions):
            edition = self.config.editions[edition_id]
            if self._match_edition(edition, filters, include_withdrawn):
                records.append(("edition", self._edition_summary(edition)))
        name_for_match = str(filters.get("author_name") or filters.get("query") or "")
        for person_id in sorted(self.config.people):
            person = self.config.people[person_id]
            if not self._match_person(person, filters):
                continue
            detail = self._person_match_detail(name_for_match, person)
            records.append(
                (
                    "person",
                    {
                        "person_id": person.person_id,
                        "authorized_form": person.authorized_form,
                        "matched_form": detail["matched_form"] if detail else None,
                        "match_basis": detail["basis"] if detail else None,
                        "record_status": person.record_status,
                    },
                )
            )

        start = (page - 1) * per_page
        window = records[start : start + per_page]
        return {
            "numberOfRecords": len(records),
            "startRecord": start + 1,
            "maximumRecords": per_page,
            "works": [item for kind, item in window if kind == "work"],
            "editions": [item for kind, item in window if kind == "edition"],
            "persons": [item for kind, item in window if kind == "person"],
        }

    @tool
    def resolve_author_name(
        self,
        name_as_held: str,
        dates_as_held: Optional[str] = None,
        fuller_form_as_held: Optional[str] = None,
        affiliation_as_held: Optional[str] = None,
    ) -> dict:
        """Resolve one name form to person authority records, exposing ambiguity.

        Matches authorized forms and every variant access point. A surname shared by two
        people stays explicitly ambiguous; the supplied distinguishing values narrow but
        never silently exclude a candidate. Deprecated merged records are not returned.

        Args:
            name_as_held: The name form as held, e.g. 'R. Abernathy' or 'Abernathy, Ruth'.
            dates_as_held: Optional dates string, e.g. '1958-' or '1971'.
            fuller_form_as_held: Optional spelled-out forenames, e.g. 'Ruth Ellen'.
            affiliation_as_held: Optional affiliation, e.g. 'architectural historian'.

        Returns:
            matched, ambiguous and candidates; each candidate carries person_id,
            authorized_form, match_basis, matched variant forms, distinguishing attributes
            and work_ids. ambiguous is true when more than one person remains.
        """
        if not isinstance(name_as_held, str) or not name_as_held.strip():
            return self._error(
                "no_fields_supplied", "name_as_held must not be blank.", "name_as_held"
            )
        for label, value in (
            ("dates_as_held", dates_as_held),
            ("fuller_form_as_held", fuller_form_as_held),
            ("affiliation_as_held", affiliation_as_held),
        ):
            if value is not None and not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)

        narrowing = any(
            value and value.strip()
            for value in (dates_as_held, fuller_form_as_held, affiliation_as_held)
        )
        candidates = []
        distinguished = 0
        for person_id in sorted(self.config.people):
            person = self.config.people[person_id]
            if person.record_status == "deprecated_merged":
                continue
            detail = self._person_match_detail(name_as_held, person)
            if detail is None:
                continue
            matched_variants = [
                {
                    "variant_form": variant.variant_form,
                    "variant_type_code": variant.variant_type_code,
                    "source_note": variant.source_note,
                }
                for variant in person.variant_access_points
                if _variant_match(name_as_held, person, variant.variant_form)
            ]
            distinguished_by: List[str] = []
            if dates_as_held and dates_as_held.strip():
                wanted = re.sub(r"[^0-9]", "", dates_as_held)
                own = re.sub(
                    r"[^0-9]", "", (person.dates_of_birth or "") + (person.dates_of_death or "")
                )
                if wanted and own and (wanted in own or own in wanted):
                    distinguished_by.append("dates")
            if fuller_form_as_held and fuller_form_as_held.strip():
                if person.fuller_form_of_name and _contains(
                    person.fuller_form_of_name, fuller_form_as_held
                ):
                    distinguished_by.append("fuller_form_of_name")
            if affiliation_as_held and affiliation_as_held.strip():
                if person.affiliation_note and _contains(person.affiliation_note, affiliation_as_held):
                    distinguished_by.append("affiliation_note")
            if narrowing and not distinguished_by:
                basis = "surname_only_ambiguous"
            else:
                basis = detail["basis"]
                distinguished += 1
            candidates.append(
                {
                    "person_id": person.person_id,
                    "authorized_form": person.authorized_form,
                    "match_basis": basis,
                    "matched_variant_forms": matched_variants,
                    "dates_of_birth": person.dates_of_birth,
                    "dates_of_death": person.dates_of_death,
                    "fuller_form_of_name": person.fuller_form_of_name,
                    "title_or_other_designation": person.title_or_other_designation,
                    "affiliation_note": person.affiliation_note,
                    "distinguishing": self._distinguishing(person),
                    "distinguished_by": distinguished_by,
                    "work_ids": self._work_ids_for_person(person.person_id),
                    "record_status": person.record_status,
                }
            )

        if not candidates:
            return {
                "matched": False,
                "ambiguous": False,
                "candidates": [],
                "distinguishing_elements": [],
            }
        remaining = distinguished if narrowing else len(candidates)
        return {
            "matched": True,
            "ambiguous": remaining > 1,
            "candidates": candidates,
            "distinguishing_elements": [
                "dates_of_birth",
                "dates_of_death",
                "fuller_form_of_name",
                "affiliation_note",
            ],
        }

    @tool
    def resolve_citation(
        self,
        author_as_held: Optional[str] = None,
        title_as_held: Optional[str] = None,
        year_as_held: Optional[int] = None,
        publisher_as_held: Optional[str] = None,
        edition_statement_as_held: Optional[str] = None,
    ) -> dict:
        """Resolve a citation exactly as the reader holds it to edition records.

        Read-only. Candidates are active editions of active works, ranked by title, author,
        publisher and edition-statement agreement; a held year never excludes a candidate.
        No shelfmark, copies, branch, draft, DOI or registry identifier is returned.

        Args:
            author_as_held: The author string as held; split on ' and ', ';' and commas into
                name forms, each resolved to a person_id independently.
            title_as_held: The title as held, matched against work and edition titles.
            year_as_held: Four-digit year held; compared with publication, copyright and
                impression years and reported in year_check.
            publisher_as_held: Publisher as held, used to rank candidates.
            edition_statement_as_held: Edition statement as held, e.g. '2nd ed.'.

        Returns:
            matched, ranked candidates carrying work_id, edition_id, edition dates, ISBNs,
            held_by_library, revision_count and last_updated_at, plus author_resolution,
            year_check and author_order (printed order beside the work's creator order).
        """
        for label, value in (
            ("author_as_held", author_as_held),
            ("title_as_held", title_as_held),
            ("publisher_as_held", publisher_as_held),
            ("edition_statement_as_held", edition_statement_as_held),
        ):
            if value is not None and not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)
        if year_as_held is not None and not _is_int(year_as_held):
            return self._error("invalid_argument", "year_as_held must be an integer.", "year_as_held")
        if year_as_held is not None and not 1000 <= year_as_held <= 9999:
            return self._error(
                "invalid_argument", "year_as_held must be a four-digit year.", "year_as_held"
            )

        title = (title_as_held or "").strip()
        author = (author_as_held or "").strip()
        publisher = (publisher_as_held or "").strip()
        statement = (edition_statement_as_held or "").strip()
        if not title and not author:
            return self._error(
                "no_fields_supplied",
                "Supply title_as_held or author_as_held.",
                "title_as_held",
            )

        held_forms = _split_name_forms(author) if author else []
        author_resolution: List[dict] = []
        resolved_ids: List[str] = []
        for form in held_forms:
            matches = []
            for person_id in sorted(self.config.people):
                person = self.config.people[person_id]
                if person.record_status == "deprecated_merged":
                    continue
                detail = self._person_match_detail(form, person)
                if detail is not None:
                    matches.append((person, detail))
            exact = [item for item in matches if item[1]["basis"] == "exact_authorized_form"]
            variants = [item for item in matches if item[1]["basis"] == "variant_form"]
            if len(exact) == 1:
                resolved_ids.append(exact[0][0].person_id)
                author_resolution.append(
                    {
                        "name_as_held": form,
                        "person_id": exact[0][0].person_id,
                        "authorized_form": exact[0][0].authorized_form,
                        "match_basis": "exact_authorized_form",
                        "competing_persons": [],
                    }
                )
            elif not exact and len(variants) == 1:
                resolved_ids.append(variants[0][0].person_id)
                author_resolution.append(
                    {
                        "name_as_held": form,
                        "person_id": variants[0][0].person_id,
                        "authorized_form": variants[0][0].authorized_form,
                        "match_basis": "variant_form",
                        "competing_persons": [],
                    }
                )
            elif matches:
                author_resolution.append(
                    {
                        "name_as_held": form,
                        "person_id": None,
                        "authorized_form": None,
                        "match_basis": "surname_only_ambiguous",
                        "competing_persons": [
                            {
                                "person_id": person.person_id,
                                "authorized_form": person.authorized_form,
                                "distinguishing": self._distinguishing(person),
                                "work_ids": self._work_ids_for_person(person.person_id),
                            }
                            for person, _detail in matches
                        ],
                    }
                )
            else:
                author_resolution.append(
                    {
                        "name_as_held": form,
                        "person_id": None,
                        "authorized_form": None,
                        "match_basis": "no_match",
                        "competing_persons": [],
                    }
                )

        scored = []
        for edition_id in sorted(self.config.editions):
            edition = self.config.editions[edition_id]
            if edition.status != "active":
                continue
            work = self.config.works.get(edition.work_id)
            if work is None or work.status != "active":
                continue
            score = 0
            related = False
            if title:
                if _compact(edition.title_proper) == _compact(title) or _compact(
                    work.preferred_title
                ) == _compact(title):
                    score += 8
                    related = True
                elif _contains(edition.title_proper, title) or _contains(
                    work.preferred_title, title
                ):
                    score += 4
                    related = True
            if resolved_ids:
                printed = list(edition.creators_as_printed)
                work_person_ids = [link.person_id for link in work.creator_links]
                if any(
                    person_id in printed or person_id in work_person_ids
                    for person_id in resolved_ids
                ):
                    score += 4
                    related = True
            if publisher and edition.publisher and _contains(edition.publisher, publisher):
                score += 2
                related = True
            if statement and edition.edition_statement and _contains(
                edition.edition_statement, statement
            ):
                score += 2
                related = True
            if author and not resolved_ids:
                printed_names = [
                    self.config.people[person_id].authorized_form
                    for person_id in edition.creators_as_printed
                    if person_id in self.config.people
                ]
                if any(
                    _contains(name, form) or _contains(form, name)
                    for name in printed_names
                    for form in held_forms
                ):
                    score += 1
                    related = True
            if not related:
                continue
            scored.append((score, edition, work))

        scored.sort(key=lambda item: (-item[0], item[1].edition_id))
        if not scored:
            return {
                "matched": False,
                "candidates": [],
                "author_resolution": [],
                "year_check": None,
                "author_order": None,
                "note": "no_edition_record",
            }

        candidates = []
        for score, edition, work in scored:
            candidates.append(
                {
                    "work_id": work.work_id,
                    "edition_id": edition.edition_id,
                    "title_proper": edition.title_proper,
                    "edition_statement": edition.edition_statement,
                    "publisher": edition.publisher,
                    "publication_date": edition.publication_date,
                    "publication_date_precision": edition.publication_date_precision,
                    "publication_date_inferred": edition.publication_date_inferred,
                    "copyright_date": edition.copyright_date,
                    "date_of_work": work.date_of_work,
                    "isbns": [
                        {
                            "isbn13": entry.isbn13,
                            "isbn10": entry.isbn10,
                            "format_code": entry.format_code,
                            "status": entry.status,
                        }
                        for entry in edition.isbns
                    ],
                    "held_by_library": edition.held_by_library,
                    "revision_count": edition.revision_number,
                    "last_updated_at": edition.last_updated_at,
                    "match_rank": score,
                }
            )

        year_check = None
        if year_as_held is not None:
            candidate_years = []
            year_matches: List[str] = []
            for _score, edition, _work in scored:
                pub_year = None
                if edition.publication_date:
                    found = re.match(r"^(\d{4})", edition.publication_date)
                    pub_year = int(found.group(1)) if found else None
                copy_year = None
                if edition.copyright_date:
                    found = re.match(r"^(\d{4})", edition.copyright_date)
                    copy_year = int(found.group(1)) if found else None
                impression_year = None
                if edition.impression_or_printing_note:
                    found = re.search(r"\b(\d{4})\b", edition.impression_or_printing_note)
                    impression_year = int(found.group(1)) if found else None
                candidate_years.append(
                    {
                        "edition_id": edition.edition_id,
                        "publication_date_year": pub_year,
                        "copyright_date": copy_year,
                        "impression_year": impression_year,
                    }
                )
                if pub_year == year_as_held:
                    year_matches.append(f"publication_date of {edition.edition_id}")
                if copy_year == year_as_held:
                    year_matches.append(f"copyright_date of {edition.edition_id}")
                if impression_year == year_as_held:
                    year_matches.append(f"impression_or_printing_note of {edition.edition_id}")
            year_check = {
                "year_as_held": year_as_held,
                "matches": "; ".join(year_matches) if year_matches else "no_edition_date_matches",
                "mismatch": not year_matches,
                "candidate_years": candidate_years,
            }

        top_edition = scored[0][1]
        top_work = scored[0][2]
        printed = []
        for person_id in top_edition.creators_as_printed:
            person = self.config.people.get(person_id)
            printed.append(
                {
                    "person_id": person_id,
                    "authorized_form": person.authorized_form if person else None,
                }
            )
        work_links = []
        for link in sorted(top_work.creator_links, key=lambda item: item.order):
            person = self.config.people.get(link.person_id)
            work_links.append(
                {
                    "person_id": link.person_id,
                    "authorized_form": person.authorized_form if person else None,
                    "order": link.order,
                }
            )
        author_order = {
            "edition_id": top_edition.edition_id,
            "creators_as_printed": printed,
            "work_creator_links": work_links,
            "orders_differ": [item["person_id"] for item in printed]
            != [item["person_id"] for item in work_links],
        }

        return {
            "matched": True,
            "candidates": candidates,
            "author_resolution": author_resolution,
            "year_check": year_check,
            "author_order": author_order,
        }

    @tool
    def get_work(self, work_id: str, include_withdrawn: bool = False) -> dict:
        """Read the full work record with its authority-controlled creator order.

        Read-only. A suppressed work stays readable with status suppressed. Holdings,
        shelfmarks, copies, branch codes and drafts are never returned.

        Args:
            work_id: wrk_NNNNNN from search_catalogue, resolve_citation or register_work.
            include_withdrawn: When true, withdrawn editions are listed with their
                withdrawal reason and superseding edition; default false.

        Returns:
            The work with preferred title, form, date of work, status, catalogue note,
            creator_links expanded to authorized forms, edition summaries and
            edition_count, revision_count and last_updated_at for downstream citation.
        """
        if not isinstance(work_id, str):
            return self._error("invalid_argument", "work_id must be a string.", "work_id")
        if not isinstance(include_withdrawn, bool):
            return self._error(
                "invalid_argument", "include_withdrawn must be a boolean.", "include_withdrawn"
            )
        work = self.config.works.get(work_id)
        if work is None:
            return self._error("record_not_found", "No work with that work_id.", "work_id")

        editions = []
        for edition_id in sorted(self.config.editions):
            edition = self.config.editions[edition_id]
            if edition.work_id != work_id:
                continue
            if edition.status == "withdrawn" and not include_withdrawn:
                continue
            summary = self._edition_summary(edition)
            summary["withdrawal"] = (
                edition.withdrawal.model_dump() if edition.withdrawal else None
            )
            editions.append(summary)

        creators = []
        for link in sorted(work.creator_links, key=lambda item: item.order):
            person = self.config.people.get(link.person_id)
            creators.append(
                {
                    "person_id": link.person_id,
                    "authorized_form": person.authorized_form if person else None,
                    "role_code": link.role_code,
                    "order": link.order,
                }
            )

        all_editions = [
            edition for edition in self.config.editions.values() if edition.work_id == work_id
        ]
        return {
            "work_id": work.work_id,
            "preferred_title": work.preferred_title,
            "form_of_work_code": work.form_of_work_code,
            "date_of_work": work.date_of_work,
            "original_language_code": work.original_language_code,
            "status": work.status,
            "catalogue_note": work.catalogue_note,
            "subject_terms": list(work.subject_terms),
            "creator_links": creators,
            "editions": editions,
            "edition_count": len(all_editions),
            "active_edition_count": sum(
                1 for edition in all_editions if edition.status == "active"
            ),
            "revision_count": work.revision_number,
            "last_updated_at": work.last_updated_at,
        }

    @tool
    def get_edition(self, edition_id: str) -> dict:
        """Read the cataloguer's full edition record, including internal holdings.

        Read-only. Returns every edition field with the append-only revision list and the
        holdings block labelled internal_only, which no handoff read exposes. A withdrawn
        edition stays readable with its withdrawal block and its ISBNs.

        Args:
            edition_id: ed_NNNNNN from search_catalogue, resolve_citation or get_work.

        Returns:
            The edition with printed facts, ISBNs, creators_as_printed expanded to
            authorized forms, held_by_library, the internal-only holdings block,
            revision_count, the full revisions list and last_updated_at.
        """
        if not isinstance(edition_id, str):
            return self._error("invalid_argument", "edition_id must be a string.", "edition_id")
        edition = self.config.editions.get(edition_id)
        if edition is None:
            return self._error("record_not_found", "No edition with that edition_id.", "edition_id")

        printed = []
        for person_id in edition.creators_as_printed:
            person = self.config.people.get(person_id)
            printed.append(
                {
                    "person_id": person_id,
                    "authorized_form": person.authorized_form if person else None,
                }
            )
        return {
            "edition_id": edition.edition_id,
            "work_id": edition.work_id,
            "title_proper": edition.title_proper,
            "statement_of_responsibility": edition.statement_of_responsibility,
            "edition_statement": edition.edition_statement,
            "publisher": edition.publisher,
            "place_of_publication": edition.place_of_publication,
            "publication_date": edition.publication_date,
            "publication_date_precision": edition.publication_date_precision,
            "publication_date_inferred": edition.publication_date_inferred,
            "copyright_date": edition.copyright_date,
            "impression_or_printing_note": edition.impression_or_printing_note,
            "isbns": [entry.model_dump() for entry in edition.isbns],
            "extent": edition.extent,
            "series_statement": edition.series_statement,
            "language_code": edition.language_code,
            "general_notes": list(edition.general_notes),
            "creators_as_printed": printed,
            "held_by_library": edition.held_by_library,
            "holdings_internal": {
                "internal_only": True,
                "items": [item.model_dump() for item in edition.holdings_internal],
            },
            "status": edition.status,
            "withdrawal": edition.withdrawal.model_dump() if edition.withdrawal else None,
            "revision_number": edition.revision_number,
            "revisions": [revision.model_dump() for revision in edition.revisions],
            "last_updated_at": edition.last_updated_at,
        }

    @tool
    def get_author_authority(self, person_id: str) -> dict:
        """Read one person authority record, including merge and variant history.

        Read-only. A deprecated_merged record is returned in full with
        merged_into_person_id so the earlier heading stays readable; its work_ids are the
        works now attributed to the survivor. No DOI or registry identifier is returned.

        Args:
            person_id: per_NNNNNN from resolve_author_name, resolve_citation, search_catalogue
                or get_work.

        Returns:
            The authority record with authorized form and components, every variant with type
            and source note, identifiers by scheme, see-also identities, merged-from history,
            attached work_ids, revision_count and last_updated_at.
        """
        if not isinstance(person_id, str):
            return self._error("invalid_argument", "person_id must be a string.", "person_id")
        person = self.config.people.get(person_id)
        if person is None:
            return self._error("record_not_found", "No person with that person_id.", "person_id")

        attached_to = person.merged_into_person_id if person.merged_into_person_id else person.person_id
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
            "variant_access_points": [item.model_dump() for item in person.variant_access_points],
            "identifiers": [item.model_dump() for item in person.identifiers],
            "affiliation_note": person.affiliation_note,
            "biographical_note": person.biographical_note,
            "record_status": person.record_status,
            "merged_into_person_id": person.merged_into_person_id,
            "merged_from_person_ids": list(person.merged_from_person_ids),
            "see_also_person_ids": list(person.see_also_person_ids),
            "source_found": list(person.source_found),
            "work_ids": self._work_ids_for_person(attached_to),
            "revision_count": person.revision_number,
            "established_at": person.established_at,
            "last_updated_at": person.last_updated_at,
        }

    @tool
    def get_reference_data(self, catalogue: Optional[str] = None) -> dict:
        """Return the closed catalogues every catalogue write must choose from.

        Read-only. identifier_schemes deliberately omits any DOI or study-registration
        scheme, so this read shows that those identifiers belong to other desks.

        Args:
            catalogue: Optional single set to return: variant_type_codes,
                creator_role_codes, identifier_schemes, resource_kind_codes,
                edition_format_codes, isbn_status_codes, person_record_statuses,
                record_statuses, correction_reason_codes or language_codes.

        Returns:
            catalogue_current_through (2026-07-17) plus every closed set as code/label
            entries; with catalogue given, that one set plus the currency date.
        """
        sets = {
            "variant_type_codes": [{"code": code, "label": label} for code, label in VARIANT_TYPE_CODES],
            "creator_role_codes": [{"code": code, "label": label} for code, label in CREATOR_ROLE_CODES],
            "identifier_schemes": [{"code": code, "label": label} for code, label in IDENTIFIER_SCHEMES],
            "resource_kind_codes": list(RESOURCE_KIND_VALUES),
            "edition_format_codes": list(EDITION_FORMAT_VALUES),
            "isbn_status_codes": list(ISBN_STATUS_VALUES),
            "person_record_statuses": list(PERSON_RECORD_STATUS_VALUES),
            "record_statuses": {
                "work": ["active", "suppressed"],
                "edition": ["active", "withdrawn"],
            },
            "correction_reason_codes": list(CORRECTION_REASON_VALUES),
            "language_codes": [{"code": code, "label": label} for code, label in LANGUAGE_CODES],
        }
        if catalogue is None:
            payload = {"catalogue_current_through": CATALOGUE_CURRENT_THROUGH}
            payload.update(sets)
            return payload
        if not isinstance(catalogue, str) or catalogue not in sets:
            return self._error(
                "unknown_catalogue",
                "catalogue must be one of the closed catalogue names returned without an argument.",
                "catalogue",
            )
        return {
            "catalogue_current_through": CATALOGUE_CURRENT_THROUGH,
            catalogue: sets[catalogue],
        }

    @tool
    def validate_isbn(self, identifier: str) -> dict:
        """Verify and normalise a held ISBN, and route other identifier schemes elsewhere.

        Read-only; stores nothing. Hyphens and spaces are ignored. A DOI is reported as
        not_an_isbn belonging to ScholarIndex and a study registration identifier as
        belonging to StudyRegistry; neither is ever converted into an ISBN.

        Args:
            identifier: The identifier as held: an ISBN-13 or ISBN-10 with optional hyphens
                or spaces, or a DOI or study registration identifier to be reported as
                not_an_isbn.

        Returns:
            input, normalised, valid, scheme_detected, isbn13, isbn10 (null for 979),
            check_digit_expected and registered_on with edition_id, status and work_id when
            that ISBN is already on an edition record; or result not_an_isbn with owning_desk.
        """
        if not isinstance(identifier, str) or not identifier.strip():
            return self._error(
                "no_fields_supplied", "identifier must not be blank.", "identifier"
            )
        raw = identifier.strip()
        if re.match(r"^10\.\d{4,9}/\S+$", raw) or raw.lower().startswith("doi:"):
            return {
                "input": raw,
                "valid": False,
                "result": "not_an_isbn",
                "owning_desk": "ScholarIndex",
                "message": "A DOI is answered by ScholarIndex, not by TitleIndex.",
            }
        if re.match(r"^(NCT\d{8}|ISRCTN\d+|ACTRN\d+|EUCTR\S+|ChiCTR\S+)$", raw, re.IGNORECASE):
            return {
                "input": raw,
                "valid": False,
                "result": "not_an_isbn",
                "owning_desk": "StudyRegistry",
                "message": (
                    "A study registration identifier is answered by StudyRegistry, "
                    "not by TitleIndex."
                ),
            }

        compact = _normalise_isbn(raw)
        if not compact or not re.fullmatch(r"[0-9]{13}|[0-9]{9}[0-9X]", compact):
            return {
                "input": raw,
                "valid": False,
                "result": "not_an_isbn",
                "owning_desk": None,
                "message": (
                    "The value is neither an ISBN-13 nor an ISBN-10; supply 13 digits or "
                    "10 characters with an optional X check digit."
                ),
            }

        if len(compact) == 13:
            scheme = "isbn13"
            expected = _isbn13_check(compact[:12])
            valid = _isbn13_valid(compact)
            isbn13 = compact
            isbn10 = _isbn13_to_isbn10(compact)
            normalised = compact
        else:
            scheme = "isbn10"
            expected = _isbn10_check(compact[:9])
            valid = _isbn10_valid(compact)
            isbn13 = _isbn10_to_isbn13(compact) if compact[:9].isdigit() else None
            isbn10 = compact
            normalised = isbn13 or compact

        registered_on = None
        for edition_id in sorted(self.config.editions):
            edition = self.config.editions[edition_id]
            for entry in edition.isbns:
                if compact in {entry.isbn13, entry.isbn10 or ""} or (
                    isbn13 and isbn13 == entry.isbn13
                ):
                    registered_on = {
                        "edition_id": edition.edition_id,
                        "status": edition.status,
                        "work_id": edition.work_id,
                        "isbn_status": entry.status,
                    }
                    break
            if registered_on:
                break

        return {
            "input": raw,
            "normalised": normalised,
            "valid": valid,
            "scheme_detected": scheme,
            "isbn13": isbn13,
            "isbn10": isbn10,
            "check_digit_expected": expected,
            "registered_on": registered_on,
        }

    # -- write helpers ---------------------------------------------------

    def _authority_record(self, person: "AuthorPerson") -> dict:
        attached_to = (
            person.merged_into_person_id if person.merged_into_person_id else person.person_id
        )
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
            "variant_access_points": [item.model_dump() for item in person.variant_access_points],
            "identifiers": [item.model_dump() for item in person.identifiers],
            "affiliation_note": person.affiliation_note,
            "biographical_note": person.biographical_note,
            "record_status": person.record_status,
            "merged_into_person_id": person.merged_into_person_id,
            "merged_from_person_ids": list(person.merged_from_person_ids),
            "see_also_person_ids": list(person.see_also_person_ids),
            "source_found": list(person.source_found),
            "work_ids": self._work_ids_for_person(attached_to),
            "revision_count": person.revision_number,
            "established_at": person.established_at,
            "last_updated_at": person.last_updated_at,
        }

    def _load_draft(self, draft_id: str, expected_type: str):
        """Return (draft, error) for a draft of the expected type."""
        if not isinstance(draft_id, str):
            return None, self._error("invalid_argument", "draft_id must be a string.", "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return None, self._error(
                "record_not_found",
                "No draft with that draft_id; it may already be consumed or discarded.",
                "draft_id",
            )
        if draft.draft_type != expected_type:
            return None, self._error(
                "wrong_draft_type",
                f"{draft_id} is a {draft.draft_type} draft, not a {expected_type} draft.",
                "draft_type",
            )
        return draft, None

    def _identifier_owner(
        self, scheme: str, value: str, exclude: Optional[str] = None
    ) -> Optional[str]:
        wanted = _compact(value)
        for person_id in sorted(self.config.people):
            if person_id == exclude:
                continue
            for entry in self.config.people[person_id].identifiers:
                if entry.scheme_code == scheme and _compact(entry.value) == wanted:
                    return person_id
        return None

    def _form_owner(self, form: str, exclude: Optional[str] = None) -> Optional[str]:
        wanted = _compact(form)
        if not wanted:
            return None
        for person_id in sorted(self.config.people):
            if person_id == exclude:
                continue
            person = self.config.people[person_id]
            if person.record_status != "deprecated_merged" and _compact(person.authorized_form) == wanted:
                return person_id
            for variant in person.variant_access_points:
                if _compact(variant.variant_form) == wanted:
                    return person_id
        return None

    def _build_isbns(self, raw_entries) -> tuple:
        """Validate a caller-supplied isbns list; return (models, error)."""
        if raw_entries is None:
            return [], None
        if not isinstance(raw_entries, list):
            return None, self._error("invalid_argument", "isbns must be a list.", "isbns")
        models: List[IsbnEntry] = []
        for entry in raw_entries:
            if not isinstance(entry, dict):
                return None, self._error(
                    "invalid_argument", "Each isbns item must be an object.", "isbns"
                )
            raw13 = entry.get("isbn13")
            raw10 = entry.get("isbn10")
            format_code = entry.get("format_code")
            status = entry.get("status", "valid")
            if not isinstance(raw13, str) or not raw13.strip():
                return None, self._error(
                    "isbn_invalid", "Each isbns item needs a non-blank isbn13.", "isbns"
                )
            if format_code not in EDITION_FORMAT_VALUES:
                return None, self._error(
                    "invalid_format_code",
                    "format_code must be one of edition_format_codes from get_reference_data.",
                    "isbns",
                )
            if status not in ISBN_STATUS_VALUES:
                return None, self._error(
                    "invalid_isbn_status",
                    "status must be valid or cancelled_invalid.",
                    "isbns",
                )
            compact13 = _normalise_isbn(raw13)
            if not _isbn13_valid(compact13):
                return None, self._error(
                    "isbn_invalid",
                    f"ISBN {raw13} fails the ISO 2108 check digit; expected check digit "
                    f"{_isbn13_check(compact13[:12]) if len(compact13) >= 12 else 'unknown'}.",
                    "isbns",
                )
            compact10 = None
            if raw10 is not None:
                if not isinstance(raw10, str) or not raw10.strip():
                    return None, self._error(
                        "isbn_invalid", "isbn10 must be a string or null.", "isbns"
                    )
                compact10 = _normalise_isbn(raw10)
                if not _isbn10_valid(compact10):
                    return None, self._error(
                        "isbn_invalid",
                        f"ISBN-10 {raw10} fails the mod-11 check digit.",
                        "isbns",
                    )
                if compact13[:3] == "978" and _isbn10_to_isbn13(compact10) != compact13:
                    return None, self._error(
                        "isbn_invalid",
                        f"ISBN-10 {raw10} does not pair with ISBN-13 {compact13}.",
                        "isbns",
                    )
                if compact13[:3] == "979":
                    compact10 = None
            else:
                compact10 = _isbn13_to_isbn10(compact13)
            models.append(
                IsbnEntry(
                    isbn13=compact13,
                    isbn10=compact10,
                    format_code=format_code,
                    status=status,
                )
            )
        return models, None

    def _isbn_holder(self, isbns: List[IsbnEntry], exclude_edition_id: Optional[str]) -> Optional[tuple]:
        for entry in isbns:
            if entry.status != "valid":
                continue
            for edition_id in sorted(self.config.editions):
                if edition_id == exclude_edition_id:
                    continue
                other = self.config.editions[edition_id]
                if other.status != "active":
                    continue
                for other_entry in other.isbns:
                    if other_entry.status != "valid":
                        continue
                    if entry.isbn13 == other_entry.isbn13 or (
                        entry.isbn10 and entry.isbn10 == other_entry.isbn10
                    ):
                        return edition_id, entry.isbn13
        return None

    def _parse_date(self, value: str, precision: str) -> Optional[str]:
        """Return an error message when value does not match precision."""
        if precision == "year":
            if not re.fullmatch(r"\d{4}", value):
                return "publication_date_precision year requires YYYY."
            return None
        if precision == "month":
            if not re.fullmatch(r"\d{4}-\d{2}", value):
                return "publication_date_precision month requires YYYY-MM."
            month = int(value[5:7])
            if not 1 <= month <= 12:
                return "publication_date month must be 01-12."
            return None
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return "publication_date_precision day requires YYYY-MM-DD."
        try:
            parsed = datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            return "publication_date is not an impossible calendar date."
        if parsed.strftime("%Y-%m-%d") != value:
            return "publication_date must be a real calendar date in YYYY-MM-DD form."
        return None

    def _validate_creator_links(self, raw_links) -> tuple:
        if not isinstance(raw_links, list) or not raw_links:
            return None, self._error(
                "no_fields_supplied", "creator_links must be a non-empty list.", "creator_links"
            )
        models: List[CreatorLink] = []
        for entry in raw_links:
            if not isinstance(entry, dict):
                return None, self._error(
                    "invalid_argument", "Each creator_links item must be an object.", "creator_links"
                )
            person_id = entry.get("person_id")
            role_code = entry.get("role_code")
            order = entry.get("order")
            if not isinstance(person_id, str) or not person_id.strip():
                return None, self._error(
                    "unresolved_name",
                    "creator_links needs person_id values from resolve_author_name; "
                    "establish the person first.",
                    "creator_links",
                )
            if person_id not in self.config.people:
                return None, self._error(
                    "unresolved_name",
                    f"No person record matches {person_id!r}; establish the person first.",
                    "creator_links",
                )
            if role_code not in CREATOR_ROLE_VALUES:
                return None, self._error(
                    "invalid_role_code",
                    "role_code must be one of creator_role_codes from get_reference_data.",
                    "creator_links",
                )
            if not _is_int(order):
                return None, self._error(
                    "order_conflict", "order must be an integer starting at 1.", "creator_links"
                )
            models.append(CreatorLink(person_id=person_id, role_code=role_code, order=order))
        orders = sorted(link.order for link in models)
        if orders != list(range(1, len(models) + 1)):
            return None, self._error(
                "order_conflict",
                "order values must be 1-based and contiguous from 1.",
                "creator_links",
            )
        models.sort(key=lambda link: link.order)
        return models, None

    def _refresh_work_status(self, work_id: str) -> None:
        work = self.config.works.get(work_id)
        if work is None:
            return
        active = any(
            edition.work_id == work_id and edition.status == "active"
            for edition in self.config.editions.values()
        )
        work.status = "active" if active else "suppressed"

    # -- authority writes ------------------------------------------------

    @tool
    def establish_author(
        self,
        surname: Optional[str] = None,
        forenames: Optional[str] = None,
        fuller_form_of_name: Optional[str] = None,
        dates_of_birth: Optional[str] = None,
        dates_of_death: Optional[str] = None,
        title_or_other_designation: Optional[str] = None,
        numeral: Optional[str] = None,
        identifiers: Optional[List[Dict[str, str]]] = None,
        see_also_person_ids: Optional[List[str]] = None,
        affiliation_note: Optional[str] = None,
        biographical_note: Optional[str] = None,
        source_found: Optional[List[str]] = None,
        provisional: bool = False,
        reinstates_person_id: Optional[str] = None,
        draft_id: Optional[str] = None,
    ) -> dict:
        """Establish a person authority record, or reinstate a wrongly merged one.

        Mints per_NNNNNN and renders the authorized form from the access-point components.
        A heading identical to an existing person's is refused unless dates, a fuller form
        or a designation distinguishes it. A DOI or registry identifier cannot be stored.

        Args:
            surname: Family name; required unless a person draft supplies it.
            forenames: Forename(s) as established, e.g. 'Ruth E.'.
            fuller_form_of_name: Spelled-out forenames, e.g. 'Ruth Ellen'.
            dates_of_birth: Birth year or date, e.g. '1958'.
            dates_of_death: Death year or date; omit while living.
            title_or_other_designation: Optional designation such as 'Sir'.
            numeral: Optional numeral such as 'III'.
            identifiers: Objects {scheme_code, value} with scheme_code lc_control_number,
                isni, orcid or local; each must be unique across persons.
            see_also_person_ids: Existing person_ids of related identities such as pseudonyms.
            affiliation_note: Short affiliation note used to disambiguate later.
            biographical_note: Short note on the person's field of work.
            source_found: MARC 670-style evidence strings for the authorized form.
            provisional: Create the record with record_status provisional; default false.
            reinstates_person_id: person_id of a deprecated_merged record to restore as a
                separate established person with its retained variants and identifiers.
            draft_id: draft_NNNNNN of a person draft whose fields are used; call fields
                override matching keys and the draft is consumed on success.

        Returns:
            The full authority record with person_id, authorized_form, variants, identifiers,
            record_status, work_ids, revision_count and last_updated_at for the next read.
        """
        for label, value in (
            ("surname", surname),
            ("forenames", forenames),
            ("fuller_form_of_name", fuller_form_of_name),
            ("dates_of_birth", dates_of_birth),
            ("dates_of_death", dates_of_death),
            ("title_or_other_designation", title_or_other_designation),
            ("numeral", numeral),
            ("affiliation_note", affiliation_note),
            ("biographical_note", biographical_note),
        ):
            if value is not None and not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)
        if not isinstance(provisional, bool):
            return self._error("invalid_argument", "provisional must be a boolean.", "provisional")
        for label, value in (("source_found", source_found), ("see_also_person_ids", see_also_person_ids)):
            if value is not None and (
                not isinstance(value, list) or not all(isinstance(item, str) for item in value)
            ):
                return self._error(
                    "invalid_argument", f"{label} must be a list of strings.", label
                )
        if identifiers is not None and not isinstance(identifiers, list):
            return self._error("invalid_argument", "identifiers must be a list.", "identifiers")

        if reinstates_person_id is not None:
            if not isinstance(reinstates_person_id, str):
                return self._error(
                    "invalid_argument",
                    "reinstates_person_id must be a string.",
                    "reinstates_person_id",
                )
            merged = self.config.people.get(reinstates_person_id)
            if merged is None:
                return self._error(
                    "record_not_found",
                    "No person with that person_id.",
                    "reinstates_person_id",
                )
            if merged.record_status != "deprecated_merged":
                return self._error(
                    "not_merged",
                    f"{reinstates_person_id} is not a deprecated_merged record; nothing to reinstate.",
                    "reinstates_person_id",
                )
            survivor_id = merged.merged_into_person_id
            stamp = self._now()
            merged.record_status = "established"
            merged.merged_into_person_id = None
            merged.variant_access_points = [
                variant
                for variant in merged.variant_access_points
                if not variant.source_note.startswith("merged from ")
            ]
            merged.revision_number += 1
            merged.last_updated_at = stamp
            if survivor_id and survivor_id in self.config.people:
                survivor = self.config.people[survivor_id]
                survivor.merged_from_person_ids = [
                    item for item in survivor.merged_from_person_ids if item != merged.person_id
                ]
                # Remove the former_heading entry the merge added, so the reinstated
                # record's own authorized form is held by exactly one person again.
                merge_note = f"merged from {merged.person_id}:"
                kept_variants = [
                    variant
                    for variant in survivor.variant_access_points
                    if not variant.source_note.startswith(merge_note)
                ]
                if len(kept_variants) != len(survivor.variant_access_points):
                    survivor.variant_access_points = kept_variants
                    survivor.revision_number += 1
                    survivor.last_updated_at = stamp
            return self._authority_record(merged)

        fields: Dict[str, object] = {}
        if draft_id is not None:
            draft, error = self._load_draft(draft_id, "person")
            if error:
                return error
            fields.update(draft.draft_fields)
        for key, value in (
            ("surname", surname),
            ("forenames", forenames),
            ("fuller_form_of_name", fuller_form_of_name),
            ("dates_of_birth", dates_of_birth),
            ("dates_of_death", dates_of_death),
            ("title_or_other_designation", title_or_other_designation),
            ("numeral", numeral),
            ("identifiers", identifiers),
            ("see_also_person_ids", see_also_person_ids),
            ("affiliation_note", affiliation_note),
            ("biographical_note", biographical_note),
            ("source_found", source_found),
        ):
            if value is not None:
                fields[key] = value

        raw_surname = fields.get("surname")
        if not isinstance(raw_surname, str) or not raw_surname.strip():
            return self._error(
                "no_fields_supplied",
                "surname is required to build an authorized access point.",
                "surname",
            )
        str_fields = {}
        for key in (
            "forenames",
            "fuller_form_of_name",
            "dates_of_birth",
            "dates_of_death",
            "title_or_other_designation",
            "numeral",
            "affiliation_note",
            "biographical_note",
        ):
            value = fields.get(key)
            if value is not None and not isinstance(value, str):
                return self._error("invalid_argument", f"{key} must be a string.", key)
            str_fields[key] = value

        raw_identifiers = fields.get("identifiers") or []
        if not isinstance(raw_identifiers, list):
            return self._error("invalid_argument", "identifiers must be a list.", "identifiers")
        identifier_models: List[PersonIdentifier] = []
        for entry in raw_identifiers:
            if not isinstance(entry, dict):
                return self._error(
                    "invalid_argument", "Each identifiers item must be an object.", "identifiers"
                )
            scheme = entry.get("scheme_code")
            value = entry.get("value")
            if not isinstance(scheme, str) or scheme not in PERSON_IDENTIFIER_SCHEMES:
                return self._error(
                    "unsupported_identifier_scheme",
                    "scheme_code must be lc_control_number, isni, orcid or local; a DOI belongs to "
                    "ScholarIndex and a study registration identifier to StudyRegistry.",
                    "identifiers",
                )
            if not isinstance(value, str) or not value.strip():
                return self._error(
                    "invalid_argument", "Each identifiers item needs a non-blank value.", "identifiers"
                )
            owner = self._identifier_owner(scheme, value)
            if owner:
                return self._error(
                    "identifier_in_use",
                    f"{scheme} {value} is already attached to {owner}.",
                    "identifiers",
                )
            identifier_models.append(PersonIdentifier(scheme_code=scheme, value=value))

        see_also = fields.get("see_also_person_ids") or []
        if not isinstance(see_also, list) or not all(isinstance(item, str) for item in see_also):
            return self._error(
                "invalid_argument", "see_also_person_ids must be a list of strings.", "see_also_person_ids"
            )
        for person_id in see_also:
            if person_id not in self.config.people:
                return self._error(
                    "record_not_found",
                    f"No person with person_id {person_id!r} to link as a see-also identity.",
                    "see_also_person_ids",
                )
        raw_source = fields.get("source_found") or []
        if not isinstance(raw_source, list) or not all(isinstance(item, str) for item in raw_source):
            return self._error(
                "invalid_argument", "source_found must be a list of strings.", "source_found"
            )

        rendered = _render_authorized_form(
            raw_surname,
            str_fields["forenames"] or "",
            str_fields["fuller_form_of_name"],
            str_fields["dates_of_birth"],
            str_fields["dates_of_death"],
            str_fields["title_or_other_designation"],
            str_fields["numeral"],
        )
        existing = self._form_owner(rendered)
        if existing:
            return self._error(
                "aap_collision",
                f"An established person already has the authorized form {rendered!r} ({existing}); "
                "supply dates, a fuller form or a designation to distinguish.",
                "authorized_form",
            )

        stamp = self._now()
        person_id = self._next_id("person")
        person = AuthorPerson(
            person_id=person_id,
            authorized_form=rendered,
            surname=raw_surname.strip(),
            forenames=(str_fields["forenames"] or "").strip(),
            fuller_form_of_name=str_fields["fuller_form_of_name"],
            dates_of_birth=str_fields["dates_of_birth"],
            dates_of_death=str_fields["dates_of_death"],
            title_or_other_designation=str_fields["title_or_other_designation"],
            numeral=str_fields["numeral"],
            identifiers=identifier_models,
            affiliation_note=str_fields["affiliation_note"],
            biographical_note=str_fields["biographical_note"],
            record_status="provisional" if provisional else "established",
            see_also_person_ids=list(see_also),
            source_found=list(raw_source),
            established_at=stamp,
            last_updated_at=stamp,
            revision_number=1,
        )
        self.config.people[person_id] = person
        if draft_id is not None:
            self.config.drafts.pop(draft_id, None)
        return self._authority_record(person)

    @tool
    def add_name_variant(
        self,
        person_id: str,
        variant_form: str,
        variant_type_code: str,
        source_note: str,
    ) -> dict:
        """Add one variant access point to a person authority record.

        The variant becomes immediately resolvable by resolve_author_name,
        resolve_citation and search_catalogue author_name. A form already held by another
        person is refused so that a name form never resolves to two people.

        Args:
            person_id: per_NNNNNN of the established or provisional person.
            variant_form: The name form as found, e.g. 'Abernathy, R. E. (Ruth Ellen), 1958-'.
            variant_type_code: fuller_form, initials_expansion, pseudonym, earlier_name,
                later_name, married_name, transliteration, title_of_nobility or
                source_misspelling.
            source_note: Where the form was found, MARC 670 style.

        Returns:
            The updated authority record with the new variant, revision_count and
            last_updated_at, so the form can be resolved and cited straight away.
        """
        for label, value in (
            ("person_id", person_id),
            ("variant_form", variant_form),
            ("variant_type_code", variant_type_code),
            ("source_note", source_note),
        ):
            if not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)
        if not variant_form.strip():
            return self._error(
                "no_fields_supplied", "variant_form must not be blank.", "variant_form"
            )
        if not source_note.strip():
            return self._error("no_fields_supplied", "source_note must not be blank.", "source_note")
        if variant_type_code not in VARIANT_TYPE_VALUES:
            return self._error(
                "invalid_variant_type",
                "variant_type_code must come from variant_type_codes in get_reference_data.",
                "variant_type_code",
            )
        person = self.config.people.get(person_id)
        if person is None:
            return self._error("person_not_found", "No person with that person_id.", "person_id")
        if person.record_status == "deprecated_merged":
            return self._error(
                "merged_record",
                f"{person_id} is deprecated_merged; add the variant to "
                f"{person.merged_into_person_id} instead.",
                "person_id",
            )
        for variant in person.variant_access_points:
            if _compact(variant.variant_form) == _compact(variant_form):
                return self._error(
                    "duplicate_variant",
                    f"{person_id} already carries the variant form {variant.variant_form!r}.",
                    "variant_form",
                )
        if _compact(person.authorized_form) == _compact(variant_form):
            return self._error(
                "duplicate_variant",
                f"{variant_form!r} is already the authorized form of {person_id}.",
                "variant_form",
            )
        owner = self._form_owner(variant_form, exclude=person_id)
        if owner:
            other = self.config.people[owner]
            return self._error(
                "variant_conflict",
                f"That variant form already belongs to {owner} ({other.authorized_form}). "
                "Merge the records or qualify the form first.",
                "variant_form",
            )
        stamp = self._now()
        person.variant_access_points.append(
            VariantAccessPoint(
                variant_form=variant_form.strip(),
                variant_type_code=variant_type_code,
                source_note=source_note.strip(),
                added_at=stamp,
            )
        )
        person.revision_number += 1
        person.last_updated_at = stamp
        return self._authority_record(person)

    @tool
    def merge_author_records(
        self,
        survivor_person_id: str,
        merged_person_id: str,
        reason_code: str,
        evidence_note: str,
    ) -> dict:
        """Merge a wrongly separate person into a survivor, keeping the evidence readable.

        Variants and identifiers move to the survivor unless they would collide with a third
        person (reported in conflicts and left in place); every work creator link and every
        edition's printed order repoints to the survivor; the merged record becomes
        deprecated_merged with merged_into_person_id and stays fully readable. Reversal is
        establish_author(reinstates_person_id) followed by correct_work.

        Args:
            survivor_person_id: per_NNNNNN of the record that continues to exist.
            merged_person_id: per_NNNNNN of the record that becomes deprecated_merged.
            reason_code: duplicate_record, mis_keyed_title or source_misspelling.
            evidence_note: The sources establishing that both forms denote one person.

        Returns:
            The survivor with merged_from_person_ids, conflicts, repointed_work_ids,
            repointed_edition_ids, revision_count and merged_record, plus last_updated_at.
        """
        for label, value in (
            ("survivor_person_id", survivor_person_id),
            ("merged_person_id", merged_person_id),
            ("reason_code", reason_code),
            ("evidence_note", evidence_note),
        ):
            if not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)
        if not evidence_note.strip():
            return self._error(
                "no_fields_supplied", "evidence_note must not be blank.", "evidence_note"
            )
        if reason_code not in ("duplicate_record", "mis_keyed_title", "source_misspelling"):
            return self._error(
                "wrong_reason_code",
                "reason_code must be duplicate_record, mis_keyed_title or source_misspelling.",
                "reason_code",
            )
        if survivor_person_id == merged_person_id:
            return self._error(
                "same_person",
                "survivor_person_id and merged_person_id are the same record.",
                "merged_person_id",
            )
        survivor = self.config.people.get(survivor_person_id)
        merged = self.config.people.get(merged_person_id)
        for label, record in (("survivor_person_id", survivor), ("merged_person_id", merged)):
            if record is None:
                return self._error("record_not_found", "No person with that person_id.", label)
        if survivor.record_status == "deprecated_merged" or merged.record_status == "deprecated_merged":
            return self._error(
                "already_merged",
                "One of the records is already deprecated_merged; use "
                "establish_author(reinstates_person_id) to split it first.",
                "merged_person_id",
            )
        for field_name in ("dates_of_birth", "dates_of_death"):
            left = getattr(survivor, field_name)
            right = getattr(merged, field_name)
            if left and right and _compact(left) != _compact(right):
                return self._error(
                    "merge_date_conflict",
                    f"The two records carry different {field_name} ({left} vs {right}); "
                    "correct the erroneous date before merging.",
                    field_name,
                )

        stamp = self._now()
        conflicts: List[dict] = []
        existing_forms = {_compact(v.variant_form) for v in survivor.variant_access_points}
        existing_forms.add(_compact(survivor.authorized_form))
        moved_variants = []
        kept_variants = []
        for variant in merged.variant_access_points:
            owner = self._form_owner(variant.variant_form, exclude=merged_person_id)
            if owner and owner != survivor_person_id:
                conflicts.append(
                    {
                        "kind": "variant_access_point",
                        "value": variant.variant_form,
                        "conflicts_with": owner,
                    }
                )
                kept_variants.append(variant)
                continue
            if _compact(variant.variant_form) in existing_forms:
                continue
            existing_forms.add(_compact(variant.variant_form))
            moved_variants.append(variant)
        moved_identifiers = []
        kept_identifiers = []
        for identifier in merged.identifiers:
            owner = self._identifier_owner(
                identifier.scheme_code, identifier.value, exclude=merged_person_id
            )
            if owner and owner != survivor_person_id:
                conflicts.append(
                    {
                        "kind": "identifier",
                        "value": identifier.value,
                        "scheme_code": identifier.scheme_code,
                        "conflicts_with": owner,
                    }
                )
                kept_identifiers.append(identifier)
                continue
            moved_identifiers.append(identifier)

        survivor.variant_access_points.extend(moved_variants)
        survivor.identifiers.extend(moved_identifiers)
        if _compact(merged.authorized_form) not in existing_forms:
            survivor.variant_access_points.append(
                VariantAccessPoint(
                    variant_form=merged.authorized_form,
                    variant_type_code="later_name",
                    source_note=f"merged from {merged_person_id}: {stamp}",
                    added_at=stamp,
                )
            )
        if merged_person_id not in survivor.merged_from_person_ids:
            survivor.merged_from_person_ids.append(merged_person_id)
        survivor.source_found.append(f"merge {merged_person_id}: {evidence_note.strip()}")
        survivor.revision_number += 1
        survivor.last_updated_at = stamp

        merged.variant_access_points = kept_variants
        merged.identifiers = kept_identifiers
        merged.record_status = "deprecated_merged"
        merged.merged_into_person_id = survivor_person_id
        merged.revision_number += 1
        merged.last_updated_at = stamp

        repointed_works: List[str] = []
        for work_id in sorted(self.config.works):
            work = self.config.works[work_id]
            if not any(link.person_id == merged_person_id for link in work.creator_links):
                continue
            previous = [link.model_dump() for link in work.creator_links]
            rebuilt: List[CreatorLink] = []
            seen: List[str] = []
            for link in work.creator_links:
                person_id = survivor_person_id if link.person_id == merged_person_id else link.person_id
                if person_id in seen:
                    continue
                seen.append(person_id)
                rebuilt.append(
                    CreatorLink(
                        person_id=person_id, role_code=link.role_code, order=len(rebuilt) + 1
                    )
                )
            work.creator_links = rebuilt
            work.revision_number += 1
            work.last_updated_at = stamp
            work.revisions.append(
                WorkRevision(
                    revision_number=work.revision_number,
                    at=stamp,
                    reason_code=reason_code,
                    note=f"creator_links repointed from {merged_person_id} to {survivor_person_id}: "
                    f"{evidence_note.strip()}",
                    changed_fields=["creator_links"],
                    previous_values={"creator_links": json.dumps(previous)},
                )
            )
            repointed_works.append(work_id)

        repointed_editions: List[str] = []
        for edition_id in sorted(self.config.editions):
            edition = self.config.editions[edition_id]
            if merged_person_id not in edition.creators_as_printed:
                continue
            previous = list(edition.creators_as_printed)
            rebuilt_ids: List[str] = []
            for person_id in edition.creators_as_printed:
                mapped = survivor_person_id if person_id == merged_person_id else person_id
                if mapped in rebuilt_ids:
                    continue
                rebuilt_ids.append(mapped)
            edition.creators_as_printed = rebuilt_ids
            edition.revision_number += 1
            edition.last_updated_at = stamp
            edition.revisions.append(
                EditionRevision(
                    revision_number=edition.revision_number,
                    at=stamp,
                    reason_code=reason_code,
                    note=f"creators_as_printed repointed from {merged_person_id} to "
                    f"{survivor_person_id}: {evidence_note.strip()}",
                    changed_fields=["creators_as_printed"],
                    previous_values={"creators_as_printed": json.dumps(previous)},
                )
            )
            repointed_editions.append(edition_id)

        return {
            "survivor_person_id": survivor.person_id,
            "authorized_form": survivor.authorized_form,
            "record_status": survivor.record_status,
            "merged_from_person_ids": list(survivor.merged_from_person_ids),
            "variant_access_points": [item.model_dump() for item in survivor.variant_access_points],
            "identifiers": [item.model_dump() for item in survivor.identifiers],
            "conflicts": conflicts,
            "repointed_work_ids": repointed_works,
            "repointed_edition_ids": repointed_editions,
            "revision_count": survivor.revision_number,
            "last_updated_at": survivor.last_updated_at,
            "merged_record": {
                "person_id": merged.person_id,
                "authorized_form": merged.authorized_form,
                "record_status": merged.record_status,
                "merged_into_person_id": merged.merged_into_person_id,
            },
        }

    # -- work and edition writes -----------------------------------------

    def _edition_brief(self, edition: "Edition") -> dict:
        printed = []
        for person_id in edition.creators_as_printed:
            person = self.config.people.get(person_id)
            printed.append(
                {
                    "person_id": person_id,
                    "authorized_form": person.authorized_form if person else None,
                }
            )
        return {
            "edition_id": edition.edition_id,
            "work_id": edition.work_id,
            "title_proper": edition.title_proper,
            "statement_of_responsibility": edition.statement_of_responsibility,
            "edition_statement": edition.edition_statement,
            "publisher": edition.publisher,
            "place_of_publication": edition.place_of_publication,
            "publication_date": edition.publication_date,
            "publication_date_precision": edition.publication_date_precision,
            "publication_date_inferred": edition.publication_date_inferred,
            "copyright_date": edition.copyright_date,
            "impression_or_printing_note": edition.impression_or_printing_note,
            "isbns": [entry.model_dump() for entry in edition.isbns],
            "extent": edition.extent,
            "series_statement": edition.series_statement,
            "language_code": edition.language_code,
            "general_notes": list(edition.general_notes),
            "creators_as_printed": printed,
            "held_by_library": edition.held_by_library,
            "status": edition.status,
            "withdrawal": edition.withdrawal.model_dump() if edition.withdrawal else None,
            "revision_count": edition.revision_number,
            "last_updated_at": edition.last_updated_at,
        }

    def _work_brief(self, work: "Work") -> dict:
        creators = []
        for link in sorted(work.creator_links, key=lambda item: item.order):
            person = self.config.people.get(link.person_id)
            creators.append(
                {
                    "person_id": link.person_id,
                    "authorized_form": person.authorized_form if person else None,
                    "role_code": link.role_code,
                    "order": link.order,
                }
            )
        edition_ids = [
            edition_id
            for edition_id in sorted(self.config.editions)
            if self.config.editions[edition_id].work_id == work.work_id
        ]
        return {
            "work_id": work.work_id,
            "preferred_title": work.preferred_title,
            "form_of_work_code": work.form_of_work_code,
            "date_of_work": work.date_of_work,
            "original_language_code": work.original_language_code,
            "status": work.status,
            "creator_links": creators,
            "subject_terms": list(work.subject_terms),
            "catalogue_note": work.catalogue_note,
            "edition_count": len(edition_ids),
            "edition_ids": edition_ids,
            "revision_count": work.revision_number,
            "last_updated_at": work.last_updated_at,
        }

    def _build_holdings(self, raw_items, held: bool) -> tuple:
        if raw_items is None:
            return [], None
        if not isinstance(raw_items, list):
            return None, self._error(
                "invalid_argument", "holdings_internal must be a list.", "holdings_internal"
            )
        if raw_items and not held:
            return None, self._error(
                "invalid_holdings",
                "holdings_internal may be supplied only when held_by_library is true.",
                "holdings_internal",
            )
        models: List[HoldingsItem] = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                return None, self._error(
                    "invalid_argument", "Each holdings item must be an object.", "holdings_internal"
                )
            shelfmark = entry.get("shelfmark")
            copies = entry.get("copies")
            branch = entry.get("branch_code")
            if not isinstance(shelfmark, str) or not shelfmark.strip():
                return None, self._error(
                    "invalid_argument", "Each holdings item needs a shelfmark.", "holdings_internal"
                )
            if not _is_int(copies) or copies < 0:
                return None, self._error(
                    "invalid_argument", "copies must be a non-negative integer.", "holdings_internal"
                )
            if not isinstance(branch, str) or not branch.strip():
                return None, self._error(
                    "invalid_argument", "Each holdings item needs a branch_code.", "holdings_internal"
                )
            models.append(HoldingsItem(shelfmark=shelfmark, copies=copies, branch_code=branch))
        return models, None

    @tool
    def register_work(
        self,
        preferred_title: Optional[str] = None,
        form_of_work_code: Optional[str] = None,
        date_of_work: Optional[str] = None,
        original_language_code: Optional[str] = None,
        creator_links: Optional[List[Dict[str, object]]] = None,
        subject_terms: Optional[List[str]] = None,
        catalogue_note: Optional[str] = None,
        draft_id: Optional[str] = None,
    ) -> dict:
        """Register a new work with authority-controlled creator attribution.

        Mints wrk_NNNNNN with status active and revision_number 1. Every creator person_id
        must already exist in the authority file; a name string is refused as
        unresolved_name. role_code and form codes must come from get_reference_data, and
        creator orders must be 1-based and contiguous from 1.

        Args:
            preferred_title: RDA preferred title for the work.
            form_of_work_code: monograph, edited_volume, reference_work, thesis,
                conference_proceedings, serial_volume or anthology.
            date_of_work: Original date of the work as YYYY or YYYY-YYYY; never a
                publication date.
            original_language_code: ISO 639-2/B code such as eng, fre, ger, spa, lat or ita.
            creator_links: Ordered objects {person_id, role_code, order}; order 1 is primary.
            subject_terms: Optional free-text subject terms used by search_catalogue.
            catalogue_note: Optional note such as a same-titled work by another author.
            draft_id: draft_NNNNNN of a work draft; call fields override and the draft is
                consumed on success.

        Returns:
            The work with work_id, expanded creator_links, edition_count, revision_count and
            last_updated_at, ready for register_edition or a case citation.
        """
        for label, value in (
            ("preferred_title", preferred_title),
            ("form_of_work_code", form_of_work_code),
            ("date_of_work", date_of_work),
            ("original_language_code", original_language_code),
            ("catalogue_note", catalogue_note),
        ):
            if value is not None and not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)
        if subject_terms is not None and (
            not isinstance(subject_terms, list)
            or not all(isinstance(item, str) for item in subject_terms)
        ):
            return self._error(
                "invalid_argument", "subject_terms must be a list of strings.", "subject_terms"
            )

        fields: Dict[str, object] = {}
        if draft_id is not None:
            draft, error = self._load_draft(draft_id, "work")
            if error:
                return error
            fields.update(draft.draft_fields)
        for key, value in (
            ("preferred_title", preferred_title),
            ("form_of_work_code", form_of_work_code),
            ("date_of_work", date_of_work),
            ("original_language_code", original_language_code),
            ("creator_links", creator_links),
            ("subject_terms", subject_terms),
            ("catalogue_note", catalogue_note),
        ):
            if value is not None:
                fields[key] = value

        title = fields.get("preferred_title")
        if not isinstance(title, str) or not title.strip():
            return self._error(
                "no_fields_supplied",
                "preferred_title is required to register a work.",
                "preferred_title",
            )
        form = fields.get("form_of_work_code")
        if form not in RESOURCE_KIND_VALUES:
            return self._error(
                "invalid_resource_kind",
                "form_of_work_code must come from resource_kind_codes in get_reference_data.",
                "form_of_work_code",
            )
        language = fields.get("original_language_code", "eng")
        if language not in LANGUAGE_VALUES:
            return self._error(
                "invalid_language_code",
                "original_language_code must come from language_codes in get_reference_data.",
                "original_language_code",
            )
        work_date = fields.get("date_of_work", "")
        if work_date and not re.fullmatch(r"\d{4}(-\d{4})?", work_date):
            return self._error(
                "invalid_date_of_work",
                "date_of_work must be YYYY or YYYY-YYYY, the original date of the work.",
                "date_of_work",
            )
        raw_links = fields.get("creator_links") or []
        links: List[CreatorLink] = []
        if raw_links:
            links, error = self._validate_creator_links(raw_links)
            if error:
                return error
        raw_terms = fields.get("subject_terms") or []
        if not isinstance(raw_terms, list) or not all(isinstance(item, str) for item in raw_terms):
            return self._error(
                "invalid_argument", "subject_terms must be a list of strings.", "subject_terms"
            )
        note = fields.get("catalogue_note")
        if note is not None and not isinstance(note, str):
            return self._error("invalid_argument", "catalogue_note must be a string.", "catalogue_note")

        stamp = self._now()
        work_id = self._next_id("work")
        work = Work(
            work_id=work_id,
            preferred_title=title.strip(),
            form_of_work_code=form,
            date_of_work=work_date,
            original_language_code=language,
            creator_links=links,
            subject_terms=list(raw_terms),
            status="active",
            catalogue_note=note,
            revision_number=1,
            revisions=[
                WorkRevision(
                    revision_number=1,
                    at=stamp,
                    reason_code=None,
                    note="Work registered.",
                    changed_fields=[],
                    previous_values={},
                )
            ],
            last_updated_at=stamp,
        )
        self.config.works[work_id] = work
        if draft_id is not None:
            self.config.drafts.pop(draft_id, None)
        return self._work_brief(work)

    @tool
    def register_edition(
        self,
        work_id: str,
        title_proper: Optional[str] = None,
        statement_of_responsibility: Optional[str] = None,
        edition_statement: Optional[str] = None,
        publisher: Optional[str] = None,
        place_of_publication: Optional[str] = None,
        publication_date: Optional[str] = None,
        publication_date_precision: Optional[str] = None,
        publication_date_inferred: Optional[bool] = None,
        copyright_date: Optional[str] = None,
        impression_or_printing_note: Optional[str] = None,
        isbns: Optional[List[Dict[str, object]]] = None,
        extent: Optional[str] = None,
        series_statement: Optional[str] = None,
        language_code: Optional[str] = None,
        general_notes: Optional[List[str]] = None,
        creators_as_printed: Optional[List[str]] = None,
        held_by_library: Optional[bool] = None,
        holdings_internal: Optional[List[Dict[str, object]]] = None,
        draft_id: Optional[str] = None,
    ) -> dict:
        """Register one published manifestation under an existing work.

        Mints ed_NNNNNN with status active and revision_number 1. At least one of
        publication_date and copyright_date is required. Every ISBN is check-digit verified
        and a valid ISBN may sit on only one active edition; a cancelled_invalid ISBN is kept
        for audit and never blocks another edition. Holdings detail is stored internal-only
        and returned solely by get_edition.

        Args:
            work_id: wrk_NNNNNN the manifestation belongs to.
            title_proper: Title as printed on this edition.
            statement_of_responsibility: Responsibility statement as printed.
            edition_statement: Edition statement as printed, e.g. '2nd ed., revised'.
            publisher: Publisher as printed.
            place_of_publication: Place of publication as printed.
            publication_date: YYYY, YYYY-MM or YYYY-MM-DD.
            publication_date_precision: year, month or day; inferred from the date's shape
                when omitted.
            publication_date_inferred: True when the date was supplied rather than printed.
            copyright_date: Copyright year only from the (c) statement.
            impression_or_printing_note: Reprint note for this same edition, e.g.
                'Reprinted 2016'; a reprint is never a separate edition.
            isbns: Objects {isbn13, isbn10, format_code, status} with status valid or
                cancelled_invalid and format_code from edition_format_codes.
            extent: Extent statement, e.g. 'xii, 412 pages'.
            series_statement: Series statement, if any.
            language_code: ISO 639-2/B language code of this manifestation.
            general_notes: Free general notes.
            creators_as_printed: Ordered person_ids as printed on the title page.
            held_by_library: Whether Marston holds this manifestation.
            holdings_internal: Objects {shelfmark, copies, branch_code}; allowed only when
                held_by_library is true.
            draft_id: draft_NNNNNN of an edition draft; call fields override and the draft is
                consumed on success.

        Returns:
            The edition with edition_id, work_id, printed facts, ISBNs, expanded
            creators_as_printed, held_by_library, status, revision_count and last_updated_at.
        """
        if not isinstance(work_id, str):
            return self._error("invalid_argument", "work_id must be a string.", "work_id")
        for label, value in (
            ("title_proper", title_proper),
            ("statement_of_responsibility", statement_of_responsibility),
            ("edition_statement", edition_statement),
            ("publisher", publisher),
            ("place_of_publication", place_of_publication),
            ("publication_date", publication_date),
            ("publication_date_precision", publication_date_precision),
            ("copyright_date", copyright_date),
            ("impression_or_printing_note", impression_or_printing_note),
            ("extent", extent),
            ("series_statement", series_statement),
            ("language_code", language_code),
        ):
            if value is not None and not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)
        for label, value in (
            ("publication_date_inferred", publication_date_inferred),
            ("held_by_library", held_by_library),
        ):
            if value is not None and not isinstance(value, bool):
                return self._error("invalid_argument", f"{label} must be a boolean.", label)
        for label, value in (
            ("general_notes", general_notes),
            ("creators_as_printed", creators_as_printed),
        ):
            if value is not None and (
                not isinstance(value, list) or not all(isinstance(item, str) for item in value)
            ):
                return self._error(
                    "invalid_argument", f"{label} must be a list of strings.", label
                )

        fields: Dict[str, object] = {}
        if draft_id is not None:
            draft, error = self._load_draft(draft_id, "edition")
            if error:
                return error
            fields.update(draft.draft_fields)
        for key, value in (
            ("title_proper", title_proper),
            ("statement_of_responsibility", statement_of_responsibility),
            ("edition_statement", edition_statement),
            ("publisher", publisher),
            ("place_of_publication", place_of_publication),
            ("publication_date", publication_date),
            ("publication_date_precision", publication_date_precision),
            ("publication_date_inferred", publication_date_inferred),
            ("copyright_date", copyright_date),
            ("impression_or_printing_note", impression_or_printing_note),
            ("isbns", isbns),
            ("extent", extent),
            ("series_statement", series_statement),
            ("language_code", language_code),
            ("general_notes", general_notes),
            ("creators_as_printed", creators_as_printed),
            ("held_by_library", held_by_library),
            ("holdings_internal", holdings_internal),
        ):
            if value is not None:
                fields[key] = value

        if work_id not in self.config.works:
            return self._error(
                "edition_work_missing",
                f"No work with work_id {work_id!r}; register the work first.",
                "work_id",
            )
        title = fields.get("title_proper")
        if not isinstance(title, str) or not title.strip():
            return self._error(
                "no_fields_supplied",
                "title_proper is required to register an edition.",
                "title_proper",
            )
        held = fields.get("held_by_library", False)
        if not isinstance(held, bool):
            return self._error("invalid_argument", "held_by_library must be a boolean.", "held_by_library")

        pub = fields.get("publication_date")
        copyright_year = fields.get("copyright_date")
        if not pub and not copyright_year:
            return self._error(
                "missing_date",
                "Supply publication_date or copyright_date; at least one is required.",
                "publication_date",
            )
        precision = fields.get("publication_date_precision")
        if pub:
            if precision is None:
                if re.fullmatch(r"\d{4}", pub):
                    precision = "year"
                elif re.fullmatch(r"\d{4}-\d{2}", pub):
                    precision = "month"
                else:
                    precision = "day"
            if precision not in ("year", "month", "day"):
                return self._error(
                    "invalid_precision",
                    "publication_date_precision must be year, month or day.",
                    "publication_date_precision",
                )
            problem = self._parse_date(pub, precision)
            if problem:
                return self._error("invalid_publication_date", problem, "publication_date")
        else:
            precision = "year"
        if copyright_year and not re.fullmatch(r"\d{4}", copyright_year):
            return self._error(
                "invalid_copyright_date",
                "copyright_date must be a four-digit year from the (c) statement.",
                "copyright_date",
            )
        language = fields.get("language_code", "eng")
        if language not in LANGUAGE_VALUES:
            return self._error(
                "invalid_language_code",
                "language_code must come from language_codes in get_reference_data.",
                "language_code",
            )
        isbn_models, error = self._build_isbns(fields.get("isbns"))
        if error:
            return error
        holder = self._isbn_holder(isbn_models, None)
        if holder:
            return self._error(
                "isbn_in_use",
                f"ISBN {holder[1]} is already registered on active edition {holder[0]}.",
                "isbns",
            )
        printed_ids = fields.get("creators_as_printed") or []
        if not isinstance(printed_ids, list) or not all(isinstance(item, str) for item in printed_ids):
            return self._error(
                "invalid_argument", "creators_as_printed must be a list of person_ids.", "creators_as_printed"
            )
        for person_id in printed_ids:
            if person_id not in self.config.people:
                return self._error(
                    "unresolved_name",
                    f"No person record matches {person_id!r}; establish the person first.",
                    "creators_as_printed",
                )
        holdings, error = self._build_holdings(fields.get("holdings_internal"), held)
        if error:
            return error
        notes = fields.get("general_notes") or []
        if not isinstance(notes, list) or not all(isinstance(item, str) for item in notes):
            return self._error(
                "invalid_argument", "general_notes must be a list of strings.", "general_notes"
            )

        stamp = self._now()
        edition_id = self._next_id("edition")
        edition = Edition(
            edition_id=edition_id,
            work_id=work_id,
            title_proper=title.strip(),
            statement_of_responsibility=fields.get("statement_of_responsibility"),
            edition_statement=fields.get("edition_statement"),
            publisher=fields.get("publisher"),
            place_of_publication=fields.get("place_of_publication"),
            publication_date=pub,
            publication_date_precision=precision,
            publication_date_inferred=bool(fields.get("publication_date_inferred", False)),
            copyright_date=copyright_year,
            impression_or_printing_note=fields.get("impression_or_printing_note"),
            isbns=isbn_models,
            extent=fields.get("extent"),
            series_statement=fields.get("series_statement"),
            language_code=language,
            general_notes=list(notes),
            creators_as_printed=list(printed_ids),
            held_by_library=held,
            holdings_internal=holdings,
            status="active",
            withdrawal=None,
            revision_number=1,
            revisions=[
                EditionRevision(
                    revision_number=1,
                    at=stamp,
                    reason_code=None,
                    note="Edition registered.",
                    changed_fields=[],
                    previous_values={},
                )
            ],
            last_updated_at=stamp,
        )
        self.config.editions[edition_id] = edition
        self._refresh_work_status(work_id)
        if draft_id is not None:
            self.config.drafts.pop(draft_id, None)
        return self._edition_brief(edition)

    # -- corrections, withdrawal and drafts -------------------------------

    @tool
    def correct_work(
        self,
        work_id: str,
        reason_code: str,
        note: str,
        preferred_title: Optional[str] = None,
        form_of_work_code: Optional[str] = None,
        date_of_work: Optional[str] = None,
        creator_links: Optional[List[Dict[str, object]]] = None,
    ) -> dict:
        """Correct work-level facts, preserving the previous values in a revision.

        Appends a numbered revision holding changed_fields and previous_values, increments
        revision_count and stamps last_updated_at. A re-ordered creator_links list never
        alters any edition's printed order; a title or date carried by one manifestation
        only belongs in correct_edition instead.

        Args:
            work_id: wrk_NNNNNN of the work being corrected.
            reason_code: wrong_creator_order, mis_keyed_title, duplicate_record or
                mislinked_work from get_reference_data correction_reason_codes.
            note: What was wrong and the evidence for the correction; retained.
            preferred_title: Corrected RDA preferred title.
            form_of_work_code: Corrected form_of_work_code.
            date_of_work: Corrected original date of the work as YYYY or YYYY-YYYY.
            creator_links: The complete corrected ordered objects {person_id, role_code,
                order}; replacing the list is how a creator is re-assigned or re-ordered.

        Returns:
            The corrected work with expanded creator_links, revision_count, the full revisions
            list and last_updated_at for readback through get_work.
        """
        for label, value in (
            ("work_id", work_id),
            ("reason_code", reason_code),
            ("note", note),
        ):
            if not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)
        for label, value in (
            ("preferred_title", preferred_title),
            ("form_of_work_code", form_of_work_code),
            ("date_of_work", date_of_work),
        ):
            if value is not None and not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)
        if not note.strip():
            return self._error("no_fields_supplied", "note must not be blank.", "note")
        if reason_code not in CORRECTION_REASON_VALUES:
            return self._error(
                "wrong_reason_code",
                "reason_code must come from correction_reason_codes in get_reference_data.",
                "reason_code",
            )
        work = self.config.works.get(work_id)
        if work is None:
            return self._error("record_not_found", "No work with that work_id.", "work_id")
        if (
            preferred_title is None
            and form_of_work_code is None
            and date_of_work is None
            and creator_links is None
        ):
            return self._error(
                "no_fields_supplied",
                "Supply at least one work field to correct.",
                "preferred_title",
            )

        changes: Dict[str, object] = {}
        previous: Dict[str, str] = {}
        if preferred_title is not None:
            if not preferred_title.strip():
                return self._error(
                    "no_fields_supplied", "preferred_title must not be blank.", "preferred_title"
                )
            if preferred_title.strip() != work.preferred_title:
                changes["preferred_title"] = preferred_title.strip()
                previous["preferred_title"] = json.dumps(work.preferred_title)
        if form_of_work_code is not None and form_of_work_code != work.form_of_work_code:
            if form_of_work_code not in RESOURCE_KIND_VALUES:
                return self._error(
                    "invalid_resource_kind",
                    "form_of_work_code must come from resource_kind_codes.",
                    "form_of_work_code",
                )
            changes["form_of_work_code"] = form_of_work_code
            previous["form_of_work_code"] = json.dumps(work.form_of_work_code)
        if date_of_work is not None and date_of_work != work.date_of_work:
            if date_of_work and not re.fullmatch(r"\d{4}(-\d{4})?", date_of_work):
                return self._error(
                    "invalid_date_of_work",
                    "date_of_work must be YYYY or YYYY-YYYY.",
                    "date_of_work",
                )
            changes["date_of_work"] = date_of_work
            previous["date_of_work"] = json.dumps(work.date_of_work)
        if creator_links is not None:
            links, error = self._validate_creator_links(creator_links)
            if error:
                return error
            current = [
                link.model_dump() for link in sorted(work.creator_links, key=lambda item: item.order)
            ]
            if [link.model_dump() for link in links] != current:
                changes["creator_links"] = links
                previous["creator_links"] = json.dumps(current)
        if not changes:
            return self._error(
                "no_change_detected",
                "Supplied values equal the current record; nothing to correct.",
                "preferred_title",
            )

        stamp = self._now()
        for field_name, value in changes.items():
            setattr(work, field_name, value)
        work.revision_number += 1
        work.last_updated_at = stamp
        work.revisions.append(
            WorkRevision(
                revision_number=work.revision_number,
                at=stamp,
                reason_code=reason_code,
                note=note.strip(),
                changed_fields=sorted(changes),
                previous_values=previous,
            )
        )
        brief = self._work_brief(work)
        brief["revisions"] = [item.model_dump() for item in work.revisions]
        return brief

    @tool
    def correct_edition(
        self,
        edition_id: str,
        reason_code: str,
        note: str,
        title_proper: Optional[str] = None,
        statement_of_responsibility: Optional[str] = None,
        edition_statement: Optional[str] = None,
        publisher: Optional[str] = None,
        place_of_publication: Optional[str] = None,
        publication_date: Optional[str] = None,
        publication_date_precision: Optional[str] = None,
        publication_date_inferred: Optional[bool] = None,
        copyright_date: Optional[str] = None,
        impression_or_printing_note: Optional[str] = None,
        isbns: Optional[List[Dict[str, object]]] = None,
        extent: Optional[str] = None,
        series_statement: Optional[str] = None,
        language_code: Optional[str] = None,
        general_notes: Optional[List[str]] = None,
        creators_as_printed: Optional[List[str]] = None,
        work_id: Optional[str] = None,
        held_by_library: Optional[bool] = None,
        holdings_internal: Optional[List[Dict[str, object]]] = None,
        reinstate: bool = False,
    ) -> dict:
        """Correct printed edition facts or reinstate a mistaken withdrawal.

        Requires reason_code and note plus at least one changed field. ISBN check digits and
        uniqueness against other active editions are re-verified, and publication_date and
        copyright_date may not both end up empty. work_id is accepted only with reason_code
        mislinked_work. Each correction appends a revision holding previous_values.

        Args:
            edition_id: ed_NNNNNN of the edition being corrected.
            reason_code: One of correction_reason_codes, e.g. wrong_publication_year,
                wrong_isbn, mislinked_work or withdrawn_in_error.
            note: What was wrong and the evidence; retained in the revision.
            title_proper: Corrected title as printed.
            statement_of_responsibility: Corrected responsibility statement as printed.
            edition_statement: Corrected edition statement as printed.
            publisher: Corrected publisher as printed.
            place_of_publication: Corrected place of publication.
            publication_date: Corrected date as YYYY, YYYY-MM or YYYY-MM-DD.
            publication_date_precision: year, month or day matching the corrected date.
            publication_date_inferred: Corrected inferred flag.
            copyright_date: Corrected copyright year only.
            impression_or_printing_note: Corrected reprint note for the same edition.
            isbns: The complete corrected isbns list {isbn13, isbn10, format_code, status}.
            extent: Corrected extent statement.
            series_statement: Corrected series statement.
            language_code: Corrected ISO 639-2/B language code.
            general_notes: Corrected free general notes.
            creators_as_printed: The complete corrected ordered person_ids as printed.
            work_id: Corrected work link; accepted only with reason_code mislinked_work.
            held_by_library: Corrected holdings boolean, e.g. false with not_held.
            holdings_internal: Corrected internal holdings {shelfmark, copies, branch_code}.
            reinstate: With reason_code withdrawn_in_error, restore a withdrawn edition to
                active; default false.

        Returns:
            The corrected edition with status, withdrawal block, revision_count and
            last_updated_at; the full revision list is read back through get_edition.
        """
        for label, value in (
            ("edition_id", edition_id),
            ("reason_code", reason_code),
            ("note", note),
        ):
            if not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)
        if not note.strip():
            return self._error("no_fields_supplied", "note must not be blank.", "note")
        if not isinstance(reinstate, bool):
            return self._error("invalid_argument", "reinstate must be a boolean.", "reinstate")
        if reason_code not in CORRECTION_REASON_VALUES:
            return self._error(
                "wrong_reason_code",
                "reason_code must come from correction_reason_codes in get_reference_data.",
                "reason_code",
            )
        edition = self.config.editions.get(edition_id)
        if edition is None:
            return self._error("record_not_found", "No edition with that edition_id.", "edition_id")

        if reinstate:
            if reason_code != "withdrawn_in_error":
                return self._error(
                    "wrong_reason_code",
                    "reinstate requires reason_code withdrawn_in_error.",
                    "reason_code",
                )
            if edition.status != "withdrawn":
                return self._error(
                    "not_withdrawn",
                    f"Edition {edition_id} is not withdrawn; nothing to reinstate.",
                    "edition_id",
                )
            stamp = self._now()
            previous = {
                "status": json.dumps(edition.status),
                "withdrawal": json.dumps(
                    edition.withdrawal.model_dump() if edition.withdrawal else None
                ),
            }
            edition.status = "active"
            edition.withdrawal = None
            edition.revision_number += 1
            edition.last_updated_at = stamp
            edition.revisions.append(
                EditionRevision(
                    revision_number=edition.revision_number,
                    at=stamp,
                    reason_code=reason_code,
                    note=note.strip(),
                    changed_fields=["status", "withdrawal"],
                    previous_values=previous,
                )
            )
            self._refresh_work_status(edition.work_id)
            brief = self._edition_brief(edition)
            brief["work_status"] = self.config.works[edition.work_id].status
            return brief

        supplied = {
            "title_proper": title_proper,
            "statement_of_responsibility": statement_of_responsibility,
            "edition_statement": edition_statement,
            "publisher": publisher,
            "place_of_publication": place_of_publication,
            "publication_date": publication_date,
            "copyright_date": copyright_date,
            "impression_or_printing_note": impression_or_printing_note,
            "extent": extent,
            "series_statement": series_statement,
            "language_code": language_code,
        }
        for label, value in supplied.items():
            if value is not None and not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)
        if publication_date_precision is not None and not isinstance(
            publication_date_precision, str
        ):
            return self._error(
                "invalid_argument",
                "publication_date_precision must be a string.",
                "publication_date_precision",
            )
        if publication_date_inferred is not None and not isinstance(
            publication_date_inferred, bool
        ):
            return self._error(
                "invalid_argument",
                "publication_date_inferred must be a boolean.",
                "publication_date_inferred",
            )
        if held_by_library is not None and not isinstance(held_by_library, bool):
            return self._error(
                "invalid_argument", "held_by_library must be a boolean.", "held_by_library"
            )
        if work_id is not None and not isinstance(work_id, str):
            return self._error("invalid_argument", "work_id must be a string.", "work_id")
        for label, value in (
            ("general_notes", general_notes),
            ("creators_as_printed", creators_as_printed),
        ):
            if value is not None and (
                not isinstance(value, list) or not all(isinstance(item, str) for item in value)
            ):
                return self._error(
                    "invalid_argument", f"{label} must be a list of strings.", label
                )

        changes: Dict[str, object] = {}
        previous: Dict[str, str] = {}
        for field_name, value in supplied.items():
            if value is None or value == getattr(edition, field_name):
                continue
            changes[field_name] = value
            previous[field_name] = json.dumps(getattr(edition, field_name))
        if held_by_library is not None and held_by_library != edition.held_by_library:
            changes["held_by_library"] = held_by_library
            previous["held_by_library"] = json.dumps(edition.held_by_library)
        if (
            publication_date_inferred is not None
            and publication_date_inferred != edition.publication_date_inferred
        ):
            changes["publication_date_inferred"] = publication_date_inferred
            previous["publication_date_inferred"] = json.dumps(
                edition.publication_date_inferred
            )
        if general_notes is not None and list(general_notes) != list(edition.general_notes):
            changes["general_notes"] = list(general_notes)
            previous["general_notes"] = json.dumps(list(edition.general_notes))
        if creators_as_printed is not None and list(creators_as_printed) != list(
            edition.creators_as_printed
        ):
            for person_id in creators_as_printed:
                if person_id not in self.config.people:
                    return self._error(
                        "unresolved_name",
                        f"No person record matches {person_id!r}; establish the person first.",
                        "creators_as_printed",
                    )
            changes["creators_as_printed"] = list(creators_as_printed)
            previous["creators_as_printed"] = json.dumps(list(edition.creators_as_printed))
        if work_id is not None and work_id != edition.work_id:
            if reason_code != "mislinked_work":
                return self._error(
                    "wrong_reason_code",
                    "work_id may be changed only with reason_code mislinked_work.",
                    "work_id",
                )
            if work_id not in self.config.works:
                return self._error(
                    "edition_work_missing", f"No work with work_id {work_id!r}.", "work_id"
                )
            changes["work_id"] = work_id
            previous["work_id"] = json.dumps(edition.work_id)
        if holdings_internal is not None:
            held_flag = bool(changes.get("held_by_library", edition.held_by_library))
            holdings, error = self._build_holdings(holdings_internal, held_flag)
            if error:
                return error
            current_holdings = [item.model_dump() for item in edition.holdings_internal]
            if [item.model_dump() for item in holdings] != current_holdings:
                changes["holdings_internal"] = holdings
                previous["holdings_internal"] = json.dumps(current_holdings)
        if not changes:
            return self._error(
                "no_change_detected",
                "Supplied values equal the current record; nothing to correct.",
                "edition_statement",
            )

        new_publication = changes.get("publication_date", edition.publication_date)
        new_copyright = changes.get("copyright_date", edition.copyright_date)
        if not new_publication and not new_copyright:
            return self._error(
                "missing_date",
                "publication_date and copyright_date may not both be empty.",
                "publication_date",
            )
        if publication_date_precision is not None:
            precision = publication_date_precision
            if precision not in ("year", "month", "day"):
                return self._error(
                    "invalid_precision",
                    "publication_date_precision must be year, month or day.",
                    "publication_date_precision",
                )
            if precision != edition.publication_date_precision:
                changes["publication_date_precision"] = precision
                previous["publication_date_precision"] = json.dumps(
                    edition.publication_date_precision
                )
        else:
            precision = edition.publication_date_precision
        if new_publication:
            problem = self._parse_date(new_publication, precision)
            if problem:
                return self._error("invalid_publication_date", problem, "publication_date")
        if new_copyright and not re.fullmatch(r"\d{4}", new_copyright):
            return self._error(
                "invalid_copyright_date",
                "copyright_date must be a four-digit year.",
                "copyright_date",
            )
        if "language_code" in changes and changes["language_code"] not in LANGUAGE_VALUES:
            return self._error(
                "invalid_language_code",
                "language_code must come from language_codes in get_reference_data.",
                "language_code",
            )
        if "isbns" in changes:
            isbn_models, error = self._build_isbns(isbns)
            if error:
                return error
            holder = self._isbn_holder(isbn_models, edition_id)
            if holder:
                return self._error(
                    "isbn_in_use",
                    f"ISBN {holder[1]} is already registered on active edition {holder[0]}.",
                    "isbns",
                )
            changes["isbns"] = isbn_models

        stamp = self._now()
        for field_name, value in changes.items():
            setattr(edition, field_name, value)
        edition.revision_number += 1
        edition.last_updated_at = stamp
        edition.revisions.append(
            EditionRevision(
                revision_number=edition.revision_number,
                at=stamp,
                reason_code=reason_code,
                note=note.strip(),
                changed_fields=sorted(changes),
                previous_values=previous,
            )
        )
        self._refresh_work_status(edition.work_id)
        return self._edition_brief(edition)

    @tool
    def withdraw_edition(
        self,
        edition_id: str,
        reason_code: str,
        note: str,
        superseded_by_edition_id: Optional[str] = None,
    ) -> dict:
        """Withdraw an edition recorded in error, found duplicated or not held.

        The edition keeps its identifiers and the withdrawal block and stays readable through
        get_edition and search_catalogue with include_withdrawn, but drops out of
        resolve_citation candidates and default search. Its valid ISBNs stop blocking a
        replacement. Withdrawing a work's last active edition suppresses the work.

        Args:
            edition_id: ed_NNNNNN of the edition being withdrawn.
            reason_code: duplicate_record, not_held or mislinked_work.
            note: Why the edition is withdrawn; retained with the withdrawal block.
            superseded_by_edition_id: ed_NNNNNN of the replacing edition when the withdrawal
                is a supersession; optional.

        Returns:
            The withdrawn edition with its withdrawal block, status withdrawn, revision_count,
            last_updated_at and work_status so the work's suppression is observable.
        """
        for label, value in (
            ("edition_id", edition_id),
            ("reason_code", reason_code),
            ("note", note),
        ):
            if not isinstance(value, str):
                return self._error("invalid_argument", f"{label} must be a string.", label)
        if not note.strip():
            return self._error("no_fields_supplied", "note must not be blank.", "note")
        if superseded_by_edition_id is not None and not isinstance(superseded_by_edition_id, str):
            return self._error(
                "invalid_argument",
                "superseded_by_edition_id must be a string.",
                "superseded_by_edition_id",
            )
        if reason_code not in ("duplicate_record", "not_held", "mislinked_work"):
            return self._error(
                "wrong_reason_code",
                "reason_code must be duplicate_record, not_held or mislinked_work.",
                "reason_code",
            )
        edition = self.config.editions.get(edition_id)
        if edition is None:
            return self._error("record_not_found", "No edition with that edition_id.", "edition_id")
        if edition.status == "withdrawn":
            return self._error(
                "already_withdrawn", f"Edition {edition_id} is already withdrawn.", "edition_id"
            )
        if superseded_by_edition_id is not None:
            if superseded_by_edition_id not in self.config.editions:
                return self._error(
                    "record_not_found",
                    f"No edition with edition_id {superseded_by_edition_id!r} to supersede this one.",
                    "superseded_by_edition_id",
                )
            if superseded_by_edition_id == edition_id:
                return self._error(
                    "same_edition",
                    "An edition cannot supersede itself.",
                    "superseded_by_edition_id",
                )

        stamp = self._now()
        previous = {"status": json.dumps(edition.status), "withdrawal": json.dumps(None)}
        edition.status = "withdrawn"
        edition.withdrawal = Withdrawal(
            reason_code=reason_code,
            note=note.strip(),
            superseded_by_edition_id=superseded_by_edition_id,
            withdrawn_at=stamp,
        )
        edition.revision_number += 1
        edition.last_updated_at = stamp
        edition.revisions.append(
            EditionRevision(
                revision_number=edition.revision_number,
                at=stamp,
                reason_code=reason_code,
                note=note.strip(),
                changed_fields=["status", "withdrawal"],
                previous_values=previous,
            )
        )
        self._refresh_work_status(edition.work_id)
        brief = self._edition_brief(edition)
        brief["work_status"] = self.config.works[edition.work_id].status
        return brief

    @tool
    def save_catalogue_draft(
        self,
        draft_type: str,
        draft_fields: Dict[str, object],
        draft_id: Optional[str] = None,
        based_on_id: Optional[str] = None,
    ) -> dict:
        """Save or revise unsent work, edition or person cataloguing state.

        Upsert: without draft_id a draft_NNNNNN is minted; with a draft_id of the same type
        the fields are replaced. No work, edition or person identifier is minted, nothing is
        validated against ISBN uniqueness or heading collisions, and the draft stays
        invisible to every search, resolution and read.

        Args:
            draft_type: work, edition or person; fixes which tool may consume the draft.
            draft_fields: Partial target-record fields keyed like the consuming tool's
                parameters, e.g. {title_proper, publisher, isbns}.
            draft_id: Existing draft_NNNNNN to revise; omit to create a new draft.
            based_on_id: Optional work_id, edition_id or person_id the draft proposes to
                correct; recorded only and never applied automatically.

        Returns:
            The full draft with draft_id, draft_type, based_on_id, draft_fields, created_at
            and updated_at, for consumption by a register tool or by discard.
        """
        if not isinstance(draft_type, str):
            return self._error("invalid_argument", "draft_type must be a string.", "draft_type")
        if draft_type not in ("work", "edition", "person"):
            return self._error(
                "wrong_draft_type", "draft_type must be work, edition or person.", "draft_type"
            )
        if not isinstance(draft_fields, dict):
            return self._error(
                "invalid_argument", "draft_fields must be an object.", "draft_fields"
            )
        if not draft_fields:
            return self._error(
                "no_fields_supplied", "draft_fields must not be empty.", "draft_fields"
            )
        if based_on_id is not None and not isinstance(based_on_id, str):
            return self._error("invalid_argument", "based_on_id must be a string.", "based_on_id")
        for key in draft_fields:
            if not isinstance(key, str):
                return self._error(
                    "invalid_argument", "draft_fields keys must be strings.", "draft_fields"
                )

        stamp = self._now()
        if draft_id is None:
            new_id = self._next_id("draft")
            draft = CatalogueDraft(
                draft_id=new_id,
                draft_type=draft_type,
                draft_fields=dict(draft_fields),
                based_on_id=based_on_id,
                created_at=stamp,
                updated_at=stamp,
            )
            self.config.drafts[new_id] = draft
        else:
            if not isinstance(draft_id, str):
                return self._error("invalid_argument", "draft_id must be a string.", "draft_id")
            draft = self.config.drafts.get(draft_id)
            if draft is None:
                return self._error(
                    "record_not_found",
                    "No draft with that draft_id; it may already be consumed or discarded.",
                    "draft_id",
                )
            if draft.draft_type != draft_type:
                return self._error(
                    "wrong_draft_type",
                    f"{draft_id} is a {draft.draft_type} draft, not a {draft_type} draft.",
                    "draft_type",
                )
            draft.draft_fields = dict(draft_fields)
            if based_on_id is not None:
                draft.based_on_id = based_on_id
            draft.updated_at = stamp
        return {
            "draft_id": draft.draft_id,
            "draft_type": draft.draft_type,
            "based_on_id": draft.based_on_id,
            "draft_fields": dict(draft.draft_fields),
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    @tool
    def discard_catalogue_draft(self, draft_id: str, reason: str) -> dict:
        """Throw away an unsent draft with a stated reason.

        The draft is deleted and nothing enters the catalogue, so no work, edition or person
        identifier is consumed by it. A draft already consumed or discarded cannot be
        discarded again.

        Args:
            draft_id: draft_NNNNNN returned by save_catalogue_draft.
            reason: Why the draft is being thrown away.

        Returns:
            draft_id, draft_type, discarded true, discarded_at and the stated reason; a later
            save_catalogue_draft call mints a fresh draft_id.
        """
        if not isinstance(draft_id, str):
            return self._error("invalid_argument", "draft_id must be a string.", "draft_id")
        if not isinstance(reason, str) or not reason.strip():
            return self._error("no_fields_supplied", "reason must not be blank.", "reason")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return self._error(
                "record_not_found",
                "No draft with that draft_id; it may already be consumed or discarded.",
                "draft_id",
            )
        draft_type = draft.draft_type
        del self.config.drafts[draft_id]
        return {
            "draft_id": draft_id,
            "draft_type": draft_type,
            "discarded": True,
            "discarded_at": self._now(),
            "reason": reason.strip(),
        }


DATABASE_SCHEMA = [
    VariantAccessPoint,
    PersonIdentifier,
    CreatorLink,
    WorkRevision,
    IsbnEntry,
    HoldingsItem,
    Withdrawal,
    EditionRevision,
    AuthorPerson,
    Work,
    Edition,
    CatalogueDraft,
    MainModel,
]

TOOL_CLASS = TitleIndex


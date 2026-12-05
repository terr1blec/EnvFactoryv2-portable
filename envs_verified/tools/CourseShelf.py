"""CourseShelf — the Larkspur College bookshop edition-and-adoption catalogue.

The merchandising coordinator's catalogue of record: works, printed editions keyed by
ISBN-13, NEW/USED/RENTAL USD variant offers, and numbered course adoption lines that
alone decide which edition and variant may be sold for a course.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- constants

CURRENCY = "USD"
TIME_ZONE = "America/New_York"
LOCAL_OFFSET = timedelta(hours=-4)  # EDT on 2026-07-20

TERM_CODES: List[Tuple[str, str, Optional[str]]] = [
    ("FA26", "Fall 2026", "2026-08-31"),
    ("SU26", "Summer 2026", "2026-05-18"),
    ("SP27", "Spring 2027", "2027-01-11"),
]

COURSE_CODES: List[Tuple[str, str]] = [
    ("BIOL 201", "Cell Biology"),
    ("CHEM 101", "General Chemistry"),
    ("ENGL 105", "Composition"),
    ("MATH 121", "Calculus I"),
]

VARIANT_CODES: List[str] = ["NEW", "USED", "RENTAL"]

REQUIREMENT_STATUSES: List[str] = ["REQUIRED", "RECOMMENDED", "OPTIONAL"]

ADOPTION_STATUSES: List[str] = ["ACTIVE", "WITHDRAWN"]

ADOPTION_REVISION_REASONS: List[str] = [
    "OPENED",
    "ALTERNATE-APPROVED",
    "ALTERNATE-REVOKED",
    "EDITION-CORRECTION",
    "REQUIREMENT-CHANGE",
    "SECTION-ADDED",
    "COURSE-CANCELLED",
    "OPENED-IN-ERROR",
]

EDITION_CORRECTION_REASONS: List[str] = [
    "ISBN-CORRECTION",
    "EDITION-STATEMENT-CORRECTION",
    "PUBLISHER-CORRECTION",
    "PUBLICATION-YEAR-CORRECTION",
    "EXTENT-CORRECTION",
    "OTHER-CORRECTION",
]

EDITION_WITHDRAWAL_REASONS: List[str] = ["RECORDED-IN-ERROR", "DUPLICATE", "NOT-STOCKED"]

PRODUCT_FORM_CODES: List[Tuple[str, str]] = [
    ("BC", "Paperback/softback"),
    ("BB", "Hardback"),
]

SUBJECT_CODES: List[str] = ["BIOL", "CHEM", "ENGL", "MATH"]

SELLABILITY_VERDICTS: List[str] = [
    "SELLABLE_PRIMARY",
    "SELLABLE_ALTERNATE",
    "NOT_SELLABLE",
]

NOT_SELLABLE_REASONS: List[str] = [
    "EDITION_NOT_ADOPTED",
    "ALTERNATE_REFUSED",
    "ALTERNATE_NOT_APPROVED",
    "ADOPTION_WITHDRAWN",
    "EDITION_WITHDRAWN",
    "NO_VARIANT_OFFER",
    "UNKNOWN_ISBN",
]

PRICE_BASIS_NOTES: Dict[str, str] = {
    "NEW": "retail price per copy",
    "USED": "retail price per used copy",
    "RENTAL": "rental fee per term",
}

OMITTED_TEXT = "\x00omitted\x00"
OMITTED_INT = -999999999
OMITTED = OMITTED_TEXT


def _is_omitted(value) -> bool:
    """True when a string parameter was omitted rather than supplied (null included)."""
    return isinstance(value, str) and value == OMITTED_TEXT


def _is_omitted_int(value) -> bool:
    """True when an integer parameter was omitted rather than supplied (null included)."""
    return isinstance(value, int) and not isinstance(value, bool) and value == OMITTED_INT


# --------------------------------------------------------------------------- errors


class CourseShelfRefusal(Exception):
    """Raised internally to produce the sketch's refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise CourseShelfRefusal(code, message, field)


# --------------------------------------------------------------------------- models


class WorkRevision(BaseModel):
    revision_number: int = Field(description="1-based sequence number of the correction.")
    note: str = Field(description="Reason recorded for the correction.")
    changed_fields: Dict[str, Dict[str, Optional[Union[str, int]]]] = Field(
        default_factory=dict, description="Field name to from/to values."
    )
    corrected_at: str = Field(description="UTC instant the correction was recorded.")


class Work(BaseModel):
    work_id: str = Field(description="Stable work reference, e.g. wrk_001.")
    title: str = Field(description="Preferred title as printed.")
    subtitle: Optional[str] = Field(default=None, description="Printed subtitle.")
    creator_statement: str = Field(description="Creator statement as printed.")
    subject_code: str = Field(description="Discipline code from the reference catalogue.")
    created_at: str = Field(description="UTC instant the work was registered.")
    revisions: List[WorkRevision] = Field(
        default_factory=list, description="Append-only correction history."
    )


class EditionRevision(BaseModel):
    revision_number: int = Field(description="1-based sequence number of the correction.")
    reason_code: str = Field(description="Correction reason code.")
    note: str = Field(description="Evidence recorded for the correction.")
    changed_fields: Dict[str, Dict[str, Optional[Union[str, int]]]] = Field(
        default_factory=dict, description="Field name to from/to values."
    )
    corrected_at: str = Field(description="UTC instant the correction was recorded.")


class VariantOffer(BaseModel):
    offer_id: str = Field(description="Stable offer reference, e.g. off_001.")
    edition_id: str = Field(description="Edition the offer prices.")
    variant_code: Literal["NEW", "USED", "RENTAL"] = Field(description="Sellable variant.")
    price_usd: str = Field(description="USD price, fixed two decimal places.")
    currency: Literal["USD"] = Field(default="USD", description="ISO 4217 currency code.")
    price_basis_note: str = Field(description="Local pricing convention for the variant.")
    status: Literal["PUBLISHED", "SUPERSEDED", "WITHDRAWN"] = Field(
        description="Offer lifecycle status."
    )
    version_number: int = Field(description="Version of the offer for this edition and variant.")
    effective_from: str = Field(description="America/New_York local date the price applies from.")
    created_at: str = Field(description="UTC instant the offer version was written.")
    superseded_at: Optional[str] = Field(default=None, description="UTC instant superseded.")
    withdrawn_reason: Optional[str] = Field(default=None, description="Reason withdrawn.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant withdrawn.")


class Edition(BaseModel):
    edition_id: str = Field(description="Stable edition reference, e.g. edn_004.")
    work_id: str = Field(description="Owning work.")
    edition_number: int = Field(description="Integer edition number within the work.")
    edition_statement: str = Field(description="Printed edition statement.")
    isbn13: str = Field(description="Normalized printed ISBN-13 digits.")
    isbn10: Optional[str] = Field(default=None, description="Derived legacy ISBN-10.")
    publisher: str = Field(description="Publisher name as printed.")
    place_of_publication: Optional[str] = Field(default=None, description="Place of publication.")
    publication_year: int = Field(description="Year of publication.")
    copyright_year: Optional[int] = Field(default=None, description="Copyright year.")
    product_form_code: Optional[Literal["BC", "BB"]] = Field(
        default=None, description="ONIX-style product form."
    )
    extent_pages: Optional[int] = Field(default=None, description="Page extent.")
    language_code: str = Field(default="eng", description="Language of the text.")
    status: Literal["ACTIVE", "WITHDRAWN"] = Field(description="Edition status.")
    withdrawn_reason: Optional[str] = Field(default=None, description="Withdrawal reason code.")
    withdrawal_note: Optional[str] = Field(default=None, description="Withdrawal explanation.")
    superseded_by_edition_id: Optional[str] = Field(default=None, description="Duplicate target.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant withdrawn.")
    reinstated_at: Optional[str] = Field(default=None, description="UTC instant reinstated.")
    reinstatement_reason: Optional[str] = Field(default=None, description="Reinstatement note.")
    revision_number: int = Field(default=0, description="Latest correction revision number.")
    revisions: List[EditionRevision] = Field(
        default_factory=list, description="Append-only correction history."
    )
    variant_offers: List[VariantOffer] = Field(
        default_factory=list, description="Every variant offer version, oldest first."
    )


class AdoptionVersion(BaseModel):
    version_number: int = Field(description="1-based version number of the adoption line.")
    issued_at: str = Field(description="UTC instant the version was issued.")
    reason_code: str = Field(description="Revision reason code.")
    note: str = Field(description="Note carried on the version.")
    requirement_status: Literal["REQUIRED", "RECOMMENDED", "OPTIONAL"] = Field(
        description="Required/recommended/optional disclosure."
    )
    sections: List[str] = Field(description="Sections covered, or ALL.")
    adopted_edition_id: str = Field(description="The single primary adopted edition.")
    alternate_edition_approved: bool = Field(description="Whether alternates are approved.")
    alternate_edition_ids: List[str] = Field(
        default_factory=list, description="Approved alternate editions."
    )
    supersedes_version_number: Optional[int] = Field(
        default=None, description="Prior version this one supersedes."
    )


class AdoptionLine(BaseModel):
    adoption_id: str = Field(description="Stable adoption line reference, e.g. adp_001.")
    term_code: str = Field(description="Term code.")
    course_code: str = Field(description="Course code.")
    course_title: str = Field(description="Local course label.")
    status: Literal["ACTIVE", "WITHDRAWN"] = Field(description="Line status.")
    current_version_number: int = Field(description="Latest issued version number.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant withdrawn.")
    versions: List[AdoptionVersion] = Field(
        default_factory=list, description="Every issued version, oldest first."
    )


class AlternateDecision(BaseModel):
    decision_id: str = Field(description="Stable decision reference, e.g. dec_001.")
    adoption_id: str = Field(description="Adoption line the decision belongs to.")
    candidate_edition_id: str = Field(description="Non-adopted edition being decided.")
    decision: Literal["APPROVED", "REFUSED"] = Field(description="Instructor's answer.")
    evidence_note: str = Field(description="Instructor evidence for the decision.")
    decided_at: str = Field(description="UTC instant the decision was recorded.")
    resulting_version_number: Optional[int] = Field(
        default=None, description="Version issued by an approval, if any."
    )
    status: Literal["ACTIVE", "WITHDRAWN"] = Field(description="Decision status.")
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant withdrawn.")
    superseded_by_decision_id: Optional[str] = Field(
        default=None, description="Later decision on the same candidate."
    )


class AdoptionDraft(BaseModel):
    draft_id: str = Field(description="Stable draft reference, e.g. dft_001.")
    term_code: Optional[str] = Field(default=None, description="Staged term code.")
    course_code: Optional[str] = Field(default=None, description="Staged course code.")
    adopted_edition_id: Optional[str] = Field(default=None, description="Staged primary edition.")
    requirement_status: Optional[Literal["REQUIRED", "RECOMMENDED", "OPTIONAL"]] = Field(
        default=None, description="Staged requirement status."
    )
    sections: List[str] = Field(default_factory=list, description="Staged sections.")
    alternate_edition_approved: bool = Field(
        default=False, description="Staged alternate approval flag."
    )
    alternate_edition_ids: List[str] = Field(
        default_factory=list, description="Staged alternate editions."
    )
    note: Optional[str] = Field(default=None, description="Staged note.")
    saved_at: str = Field(description="UTC instant the draft was last saved.")


class CourseShelfState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00", description="Current UTC instant."
    )
    work_seq: int = Field(default=0, description="Work id counter.")
    edition_seq: int = Field(default=0, description="Edition id counter.")
    offer_seq: int = Field(default=0, description="Variant offer id counter.")
    adoption_seq: int = Field(default=0, description="Adoption line id counter.")
    decision_seq: int = Field(default=0, description="Alternate decision id counter.")
    draft_seq: int = Field(default=0, description="Adoption draft id counter.")
    works: Dict[str, Work] = Field(default_factory=dict, description="Works by id.")
    editions: Dict[str, Edition] = Field(default_factory=dict, description="Editions by id.")
    adoption_lines: Dict[str, AdoptionLine] = Field(
        default_factory=dict, description="Adoption lines by id."
    )
    alternate_decisions: Dict[str, AlternateDecision] = Field(
        default_factory=dict, description="Alternate decisions by id."
    )
    adoption_drafts: Dict[str, AdoptionDraft] = Field(
        default_factory=dict, description="Unsent adoption drafts by id."
    )


# --------------------------------------------------------------------------- helpers


def _local_date(instant: str) -> date:
    moment = datetime.fromisoformat(instant)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone(LOCAL_OFFSET)).date()


def _today(state: CourseShelfState) -> date:
    return _local_date(state.current_time)


def _parse_local_date(value: str, field: str) -> date:
    text = value.strip() if isinstance(value, str) else value
    try:
        parsed = date.fromisoformat(text)
    except (TypeError, ValueError):
        _refuse(
            "INVALID_DATE",
            "Dates must be calendar dates written YYYY-MM-DD.",
            field,
        )
    if parsed.isoformat() != text:
        _refuse("INVALID_DATE", "Dates must be calendar dates written YYYY-MM-DD.", field)
    return parsed


def _require_text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _refuse("INVALID_ARGUMENT", f"{field} must be a non-blank string.", field)
    return value


def _require_optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        _refuse("INVALID_ARGUMENT", f"{field} must be a string when supplied.", field)
    return value


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    return value


def _require_year(value, field: str) -> int:
    year = _require_int(value, field)
    if year < 1000 or year > 2200:
        _refuse("INVALID_ARGUMENT", f"{field} must be a four-digit year.", field)
    return year


def _require_positive_int(value, field: str) -> int:
    number = _require_int(value, field)
    if number < 1:
        _refuse("INVALID_ARGUMENT", f"{field} must be 1 or greater.", field)
    return number


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        _refuse("INVALID_ARGUMENT", f"{field} must be a boolean.", field)
    return value


def _require_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        _refuse("INVALID_ARGUMENT", f"{field} must be a list of strings.", field)
    out: List[str] = []
    for item in value:
        if not isinstance(item, str):
            _refuse("INVALID_ARGUMENT", f"{field} must be a list of strings.", field)
        out.append(item)
    return out


def _digits(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def _isbn13_check_digit(first12: str) -> str:
    total = 0
    for index, ch in enumerate(first12):
        digit = int(ch)
        total += digit if index % 2 == 0 else digit * 3
    return str((10 - (total % 10)) % 10)


def _isbn13_valid(digits13: str) -> bool:
    return _isbn13_check_digit(digits13[:12]) == digits13[12]


def _isbn10_to_13(digits10: str) -> str:
    first12 = "978" + digits10[:9]
    return first12 + _isbn13_check_digit(first12)


def _hyphenate(isbn13: str) -> str:
    """Display hyphenation of the simulator's 978-1-961234-04-8 shaped fixtures."""
    body = isbn13[3:]
    if len(body) == 10 and body.startswith("1") and body[1:7].isdigit():
        return f"{isbn13[:3]}-{body[0]}-{body[1:7]}-{body[7:9]}-{body[9]}"
    return f"{isbn13[:3]}-{isbn13[3:]}"


def _isbn10_of(isbn13: str) -> Optional[str]:
    if not isbn13.startswith("978"):
        return None
    core = isbn13[3:12]
    total = 0
    for index, ch in enumerate(core):
        total += (10 - index) * int(ch)
    check = (11 - (total % 11)) % 11
    return core + ("X" if check == 10 else str(check))


def _ordinal(number: int) -> str:
    if 10 <= number % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix} edition"


def _normalize_isbn(identifier: str) -> Tuple[str, Optional[str]]:
    """Return (isbn13 digits, isbn10 converted-from or None) or raise a refusal."""
    if not isinstance(identifier, str):
        _refuse("INVALID_IDENTIFIER", "The identifier must be an ISBN-13 or ISBN-10 string.", "identifier")
    stripped = identifier.strip()
    allowed = set("0123456789-Xx ")
    if not stripped or any(ch not in allowed for ch in stripped):
        _refuse(
            "INVALID_IDENTIFIER",
            "The identifier is not an ISBN: supply 10 or 13 digits, optionally hyphenated or spaced.",
            "identifier",
        )
    compact = "".join(ch for ch in stripped if ch not in "- ")
    if len(compact) == 13 and compact.isdigit():
        if not _isbn13_valid(compact):
            _refuse(
                "INVALID_ISBN_CHECK_DIGIT",
                "The identifier is not a valid ISBN: the check digit does not match.",
                "identifier",
            )
        return compact, None
    if (
        len(compact) == 10
        and compact[:9].isdigit()
        and (compact[9].isdigit() or compact[9] in ("X", "x"))
    ):
        core = compact[:9]
        check_char = compact[9].upper()
        total = 0
        for index, ch in enumerate(core):
            total += (10 - index) * int(ch)
        total += 10 if check_char == "X" else int(check_char)
        if total % 11 != 0:
            _refuse(
                "INVALID_ISBN_CHECK_DIGIT",
                "The identifier is not a valid ISBN: the check digit does not match.",
                "identifier",
            )
        return _isbn10_to_13(core), core + check_char
    _refuse(
        "INVALID_IDENTIFIER",
        "The identifier is not an ISBN: supply 10 or 13 digits, optionally hyphenated or spaced.",
        "identifier",
    )


def _price_text(value) -> str:
    from decimal import Decimal, InvalidOperation

    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        _refuse("INVALID_PRICE", "price_usd must be a number with at most two decimal places.", "price_usd")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        _refuse("INVALID_PRICE", "price_usd must be a number with at most two decimal places.", "price_usd")
    if not amount.is_finite() or amount < 0:
        _refuse("INVALID_PRICE", "price_usd must be 0 or more with at most two decimal places.", "price_usd")
    if amount != amount.quantize(Decimal("0.01")):
        _refuse("INVALID_PRICE", "price_usd must be 0 or more with at most two decimal places.", "price_usd")
    return str(amount.quantize(Decimal("0.01")))


def _money(text: str) -> float:
    return float(text)


def _term_label(term_code: str) -> Optional[str]:
    for code, label, _begin in TERM_CODES:
        if code == term_code:
            return label
    return None


def _course_title(course_code: str) -> Optional[str]:
    for code, title in COURSE_CODES:
        if code == course_code:
            return title
    return None


def _next_id(seq_name: str, prefix: str, taken) -> Tuple[str, int]:
    """Placeholder replaced by per-collection allocators on the class."""
    raise NotImplementedError


# --------------------------------------------------------------------------- initial world


def _opening_state() -> dict:
    isbn3 = "9781961234031"
    isbn4 = "9781961234048"
    work = Work(
        work_id="wrk_001",
        title="Cell Biology: Form and Function",
        subtitle=None,
        creator_statement="R. Alvarez and M. Chen",
        subject_code="BIOL",
        created_at="2026-07-20T14:00:00+00:00",
        revisions=[],
    )
    edition3 = Edition(
        edition_id="edn_003",
        work_id="wrk_001",
        edition_number=3,
        edition_statement="3rd edition",
        isbn13=isbn3,
        isbn10=_isbn10_of(isbn3),
        publisher="Larkspur Academic Press",
        place_of_publication="Burlington, VT",
        publication_year=2021,
        copyright_year=2021,
        product_form_code="BC",
        extent_pages=688,
        language_code="eng",
        status="ACTIVE",
        revision_number=0,
        revisions=[],
        variant_offers=[],
    )
    edition4 = Edition(
        edition_id="edn_004",
        work_id="wrk_001",
        edition_number=4,
        edition_statement="4th edition",
        isbn13=isbn4,
        isbn10=_isbn10_of(isbn4),
        publisher="Larkspur Academic Press",
        place_of_publication="Burlington, VT",
        publication_year=2025,
        copyright_year=2026,
        product_form_code="BC",
        extent_pages=720,
        language_code="eng",
        status="ACTIVE",
        revision_number=0,
        revisions=[],
        variant_offers=[],
    )
    offers: List[VariantOffer] = []
    offer_seq = 0
    for edition in (edition3, edition4):
        for variant_code, price in (
            ("NEW", "189.75" if edition.edition_number == 4 else "174.25"),
            ("USED", "142.50" if edition.edition_number == 4 else "131.00"),
            ("RENTAL", "67.50" if edition.edition_number == 4 else "62.25"),
        ):
            offer_seq += 1
            offer = VariantOffer(
                offer_id=f"off_{offer_seq:03d}",
                edition_id=edition.edition_id,
                variant_code=variant_code,
                price_usd=price,
                currency="USD",
                price_basis_note=PRICE_BASIS_NOTES[variant_code],
                status="PUBLISHED",
                version_number=1,
                effective_from="2026-07-20",
                created_at="2026-07-20T14:00:00+00:00",
            )
            offers.append(offer)
    for edition in (edition3, edition4):
        edition.variant_offers = [o for o in offers if o.edition_id == edition.edition_id]

    adoption = AdoptionLine(
        adoption_id="adp_001",
        term_code="FA26",
        course_code="BIOL 201",
        course_title="Cell Biology",
        status="ACTIVE",
        current_version_number=1,
        versions=[
            AdoptionVersion(
                version_number=1,
                issued_at="2026-07-20T14:00:00+00:00",
                reason_code="OPENED",
                note="FA26 BIOL 201 opened on the 4th edition; no alternate edition approved.",
                requirement_status="REQUIRED",
                sections=["ALL"],
                adopted_edition_id="edn_004",
                alternate_edition_approved=False,
                alternate_edition_ids=[],
                supersedes_version_number=None,
            )
        ],
    )

    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "work_seq": 1,
        "edition_seq": 4,
        "offer_seq": offer_seq,
        "adoption_seq": 1,
        "decision_seq": 0,
        "draft_seq": 0,
        "works": {work.work_id: work},
        "editions": {edition3.edition_id: edition3, edition4.edition_id: edition4},
        "adoption_lines": {adoption.adoption_id: adoption},
        "alternate_decisions": {},
        "adoption_drafts": {},
    }


DATABASE_SCHEMA = [
    WorkRevision,
    Work,
    EditionRevision,
    VariantOffer,
    Edition,
    AdoptionVersion,
    AdoptionLine,
    AlternateDecision,
    AdoptionDraft,
    CourseShelfState,
]

AUTHORING_POLICY = {
    "seed": [
        "/works",
        "/editions",
        "/adoption_lines",
        "/alternate_decisions",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/work_seq",
        "/edition_seq",
        "/offer_seq",
        "/adoption_seq",
        "/decision_seq",
        "/draft_seq",
    ],
    "collections": {
        "/works": {"key": "work_id", "counter": "/work_seq"},
        "/editions": {"key": "edition_id", "counter": "/edition_seq"},
        "/adoption_lines": {"key": "adoption_id", "counter": "/adoption_seq"},
        "/alternate_decisions": {"key": "decision_id", "counter": "/decision_seq"},
        "/adoption_drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: references, uniqueness and history."""
    works = after.get("works") or {}
    editions = after.get("editions") or {}
    lines = after.get("adoption_lines") or {}
    decisions = after.get("alternate_decisions") or {}

    seen_isbn: Dict[str, str] = {}
    seen_number: Dict[Tuple[str, int], str] = {}
    for edition_id, edition in editions.items():
        if edition.get("edition_id") != edition_id:
            raise ValueError(
                f"edition {edition_id}: edition_id must equal its dictionary key, got "
                f"{edition.get('edition_id')!r}"
            )
        work_id = edition.get("work_id")
        if work_id not in works:
            raise ValueError(
                f"edition {edition_id}: work_id {work_id!r} does not name a registered work; "
                f"accepted values are the keys of /works"
            )
        isbn = edition.get("isbn13")
        if isbn in seen_isbn:
            raise ValueError(
                f"edition {edition_id}: isbn13 {isbn!r} is already used by {seen_isbn[isbn]}; "
                f"each edition needs its own ISBN-13"
            )
        seen_isbn[isbn] = edition_id
        key = (work_id, edition.get("edition_number"))
        if key in seen_number:
            raise ValueError(
                f"edition {edition_id}: edition_number {key[1]!r} already exists for work {work_id}; "
                f"edition numbers are unique within a work"
            )
        seen_number[key] = edition_id
        offers = edition.get("variant_offers") or []
        published = [
            o.get("variant_code")
            for o in offers
            if o.get("status") == "PUBLISHED" and o.get("edition_id") == edition_id
        ]
        if len(published) != len(set(published)):
            raise ValueError(
                f"edition {edition_id}: variant_offers carries more than one PUBLISHED offer for "
                f"a variant; a reprice must supersede the earlier offer"
            )

    for work_id, work in works.items():
        if work.get("work_id") != work_id:
            raise ValueError(
                f"work {work_id}: work_id must equal its dictionary key, got {work.get('work_id')!r}"
            )

    active_keys: Dict[Tuple[str, str], str] = {}
    for adoption_id, line in lines.items():
        if line.get("adoption_id") != adoption_id:
            raise ValueError(
                f"adoption line {adoption_id}: adoption_id must equal its dictionary key, got "
                f"{line.get('adoption_id')!r}"
            )
        versions = line.get("versions") or []
        if not versions:
            raise ValueError(
                f"adoption line {adoption_id}: versions must hold at least version 1"
            )
        numbers = [v.get("version_number") for v in versions]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"adoption line {adoption_id}: versions must be numbered 1..n in order, got {numbers}"
            )
        if line.get("current_version_number") != len(numbers):
            raise ValueError(
                f"adoption line {adoption_id}: current_version_number must be {len(numbers)}, "
                f"got {line.get('current_version_number')!r}"
            )
        for version in versions:
            adopted = version.get("adopted_edition_id")
            if adopted not in editions:
                raise ValueError(
                    f"adoption line {adoption_id} version {version.get('version_number')}: "
                    f"adopted_edition_id {adopted!r} does not name a registered edition"
                )
            for alternate in version.get("alternate_edition_ids") or []:
                if alternate not in editions:
                    raise ValueError(
                        f"adoption line {adoption_id} version {version.get('version_number')}: "
                        f"alternate edition {alternate!r} does not name a registered edition"
                    )
                if alternate == adopted:
                    raise ValueError(
                        f"adoption line {adoption_id} version {version.get('version_number')}: "
                        f"alternate {alternate!r} is also the adopted edition"
                    )
            if version.get("alternate_edition_approved") and not version.get(
                "alternate_edition_ids"
            ):
                raise ValueError(
                    f"adoption line {adoption_id} version {version.get('version_number')}: "
                    f"alternate_edition_approved is true but alternate_edition_ids is empty"
                )
            if not version.get("alternate_edition_approved") and version.get(
                "alternate_edition_ids"
            ):
                raise ValueError(
                    f"adoption line {adoption_id} version {version.get('version_number')}: "
                    f"alternate_edition_ids requires alternate_edition_approved true"
                )
        if line.get("status") == "ACTIVE":
            key = (line.get("term_code"), line.get("course_code"))
            if key in active_keys:
                raise ValueError(
                    f"adoption line {adoption_id}: an ACTIVE line ({active_keys[key]}) already "
                    f"covers term {key[0]!r} and course {key[1]!r}; withdraw it first"
                )
            active_keys[key] = adoption_id

    for decision_id, decision in decisions.items():
        if decision.get("decision_id") != decision_id:
            raise ValueError(
                f"decision {decision_id}: decision_id must equal its dictionary key"
            )
        if decision.get("adoption_id") not in lines:
            raise ValueError(
                f"decision {decision_id}: adoption_id {decision.get('adoption_id')!r} does not "
                f"name a registered adoption line"
            )
        candidate = decision.get("candidate_edition_id")
        if candidate not in editions:
            raise ValueError(
                f"decision {decision_id}: candidate_edition_id {candidate!r} does not name a "
                f"registered edition"
            )

    if mode == "advance":
        for name, rows in (
            ("works", works),
            ("editions", editions),
            ("adoption_lines", lines),
            ("alternate_decisions", decisions),
        ):
            old = before.get(name) or {}
            for row_id, row in old.items():
                if rows.get(row_id) != row:
                    raise ValueError(
                        f"{name} {row_id}: committed catalogue history is append-only and cannot "
                        f"be rewritten; add a new revision instead"
                    )


class CourseShelf:
    """The Larkspur College bookshop edition-and-adoption catalogue."""

    def __init__(self, config: dict) -> None:
        if not config:
            self.config = CourseShelfState(**_opening_state())
        else:
            self.config = CourseShelfState(**config)

    # ---------------------------------------------------------------- internals

    def _now(self) -> str:
        return self.config.current_time

    def _refusal(self, error: CourseShelfRefusal) -> dict:
        return error.envelope()

    def _alloc(self, seq_name: str, prefix: str, width: int, taken) -> str:
        current = getattr(self.config, seq_name)
        while True:
            current += 1
            candidate = f"{prefix}{current:0{width}d}"
            if candidate not in taken:
                setattr(self.config, seq_name, current)
                return candidate

    def _edition_by_isbn(self, isbn13: str) -> Optional[Edition]:
        for edition in self.config.editions.values():
            if edition.isbn13 == isbn13:
                return edition
        return None

    def _work(self, work_id: str) -> Work:
        work = self.config.works.get(work_id)
        if work is None:
            _refuse("UNKNOWN_WORK", "No work exists with that reference.", "work_id")
        return work

    def _edition(self, edition_id: str) -> Edition:
        edition = self.config.editions.get(edition_id)
        if edition is None:
            _refuse("UNKNOWN_EDITION", "No edition exists with that reference.", "edition_id")
        return edition

    def _line(self, adoption_id: str) -> AdoptionLine:
        line = self.config.adoption_lines.get(adoption_id)
        if line is None:
            _refuse("UNKNOWN_ADOPTION", "No adoption line exists with that reference.", "adoption_id")
        return line

    def _current_version(self, line: AdoptionLine) -> AdoptionVersion:
        return line.versions[line.current_version_number - 1]

    def _published_offer(self, edition: Edition, variant_code: str) -> Optional[VariantOffer]:
        published = [
            offer
            for offer in edition.variant_offers
            if offer.variant_code == variant_code and offer.status == "PUBLISHED"
        ]
        if not published:
            return None
        return max(published, key=lambda offer: offer.version_number)

    def _published_variant_codes(self, edition: Edition) -> List[str]:
        return [code for code in VARIANT_CODES if self._published_offer(edition, code) is not None]

    def _active_line_for(self, term_code: str, course_code: str) -> Optional[AdoptionLine]:
        for line in self.config.adoption_lines.values():
            if (
                line.term_code == term_code
                and line.course_code == course_code
                and line.status == "ACTIVE"
            ):
                return line
        return None

    def _any_line_for(self, term_code: str, course_code: str) -> Optional[AdoptionLine]:
        matches = [
            line
            for line in self.config.adoption_lines.values()
            if line.term_code == term_code and line.course_code == course_code
        ]
        if not matches:
            return None
        return sorted(matches, key=lambda line: line.adoption_id)[-1]

    # ---------------------------------------------------------------- serializers

    def _work_payload(self, work: Work) -> dict:
        return {
            "work_id": work.work_id,
            "title": work.title,
            "subtitle": work.subtitle,
            "creator_statement": work.creator_statement,
            "subject_code": work.subject_code,
            "created_at": work.created_at,
            "revisions": [
                {
                    "revision_number": revision.revision_number,
                    "note": revision.note,
                    "changed_fields": revision.changed_fields,
                    "corrected_at": revision.corrected_at,
                }
                for revision in work.revisions
            ],
        }

    def _offer_payload(self, offer: VariantOffer) -> dict:
        return {
            "offer_id": offer.offer_id,
            "edition_id": offer.edition_id,
            "variant_code": offer.variant_code,
            "price_usd": _money(offer.price_usd),
            "currency": offer.currency,
            "price_basis_note": offer.price_basis_note,
            "status": offer.status,
            "version_number": offer.version_number,
            "effective_from": offer.effective_from,
            "created_at": offer.created_at,
            "superseded_at": offer.superseded_at,
            "withdrawn_reason": offer.withdrawn_reason,
            "withdrawn_at": offer.withdrawn_at,
        }

    def _edition_payload(self, edition: Edition) -> dict:
        work = self.config.works.get(edition.work_id)
        return {
            "edition_id": edition.edition_id,
            "work_id": edition.work_id,
            "work": None
            if work is None
            else {
                "work_id": work.work_id,
                "title": work.title,
                "subtitle": work.subtitle,
                "creator_statement": work.creator_statement,
                "subject_code": work.subject_code,
            },
            "edition_number": edition.edition_number,
            "edition_statement": edition.edition_statement,
            "isbn13": edition.isbn13,
            "isbn13_hyphenated": _hyphenate(edition.isbn13),
            "isbn10": edition.isbn10,
            "publisher": edition.publisher,
            "place_of_publication": edition.place_of_publication,
            "publication_year": edition.publication_year,
            "copyright_year": edition.copyright_year,
            "product_form_code": edition.product_form_code,
            "extent_pages": edition.extent_pages,
            "language_code": edition.language_code,
            "status": edition.status,
            "withdrawn_reason": edition.withdrawn_reason,
            "withdrawal_note": edition.withdrawal_note,
            "superseded_by_edition_id": edition.superseded_by_edition_id,
            "withdrawn_at": edition.withdrawn_at,
            "reinstated_at": edition.reinstated_at,
            "reinstatement_reason": edition.reinstatement_reason,
            "revision_number": edition.revision_number,
            "revisions": [
                {
                    "revision_number": revision.revision_number,
                    "reason_code": revision.reason_code,
                    "note": revision.note,
                    "changed_fields": revision.changed_fields,
                    "corrected_at": revision.corrected_at,
                }
                for revision in edition.revisions
            ],
            "variant_offers": [
                self._offer_payload(offer)
                for offer in sorted(
                    edition.variant_offers, key=lambda offer: offer.version_number
                )
            ],
        }

    def _edition_reference(self, edition: Edition) -> dict:
        work = self.config.works.get(edition.work_id)
        return {
            "edition_id": edition.edition_id,
            "isbn13": edition.isbn13,
            "isbn13_hyphenated": _hyphenate(edition.isbn13),
            "edition_number": edition.edition_number,
            "edition_statement": edition.edition_statement,
            "title": None if work is None else work.title,
            "status": edition.status,
            "edition_revision_number": edition.revision_number,
        }

    def _edition_summary(self, edition: Edition) -> dict:
        work = self.config.works.get(edition.work_id)
        return {
            "edition_id": edition.edition_id,
            "work_id": edition.work_id,
            "title": None if work is None else work.title,
            "edition_number": edition.edition_number,
            "edition_statement": edition.edition_statement,
            "isbn13": edition.isbn13,
            "status": edition.status,
            "revision_number": edition.revision_number,
            "published_variant_codes": self._published_variant_codes(edition),
        }

    def _decision_payload(self, decision: AlternateDecision) -> dict:
        return {
            "decision_id": decision.decision_id,
            "adoption_id": decision.adoption_id,
            "candidate_edition_id": decision.candidate_edition_id,
            "decision": decision.decision,
            "evidence_note": decision.evidence_note,
            "decided_at": decision.decided_at,
            "resulting_version_number": decision.resulting_version_number,
            "status": decision.status,
            "withdrawn_at": decision.withdrawn_at,
            "superseded_by_decision_id": decision.superseded_by_decision_id,
        }

    def _decisions_for(self, adoption_id: str) -> List[AlternateDecision]:
        rows = [
            decision
            for decision in self.config.alternate_decisions.values()
            if decision.adoption_id == adoption_id
        ]
        return sorted(rows, key=lambda decision: decision.decision_id)

    def _version_payload(self, line: AdoptionLine, version: AdoptionVersion) -> dict:
        adopted = self.config.editions.get(version.adopted_edition_id)
        alternates = []
        for alternate_id in version.alternate_edition_ids:
            edition = self.config.editions.get(alternate_id)
            if edition is None:
                continue
            alternates.append(
                {
                    "edition_id": edition.edition_id,
                    "isbn13": edition.isbn13,
                    "isbn13_hyphenated": _hyphenate(edition.isbn13),
                    "edition_number": edition.edition_number,
                    "edition_statement": edition.edition_statement,
                    "status": edition.status,
                    "edition_revision_number": edition.revision_number,
                }
            )
        is_current = version.version_number == line.current_version_number
        offers = []
        if adopted is not None:
            for variant_code in VARIANT_CODES:
                offer = self._published_offer(adopted, variant_code)
                if offer is None:
                    offers.append(
                        {
                            "variant_code": variant_code,
                            "price_usd": None,
                            "currency": CURRENCY,
                            "status": "NOT_PUBLISHED",
                            "offer_version_number": None,
                            "effective_from": None,
                        }
                    )
                else:
                    offers.append(
                        {
                            "variant_code": variant_code,
                            "price_usd": _money(offer.price_usd),
                            "currency": offer.currency,
                            "status": "PUBLISHED",
                            "offer_version_number": offer.version_number,
                            "effective_from": offer.effective_from,
                        }
                    )
        return {
            "version_number": version.version_number,
            "is_current": is_current,
            "superseded_by_version_number": None
            if is_current
            else line.current_version_number,
            "issued_at": version.issued_at,
            "reason_code": version.reason_code,
            "note": version.note,
            "requirement_status": version.requirement_status,
            "sections": list(version.sections),
            "adopted_edition": None
            if adopted is None
            else self._edition_reference(adopted),
            "alternate_edition_approved": version.alternate_edition_approved,
            "alternate_editions": alternates,
            "variant_offers": offers,
        }

    def _adoption_read(
        self, line: AdoptionLine, version_number: Optional[int] = None
    ) -> dict:
        if version_number is None:
            version = self._current_version(line)
        else:
            if version_number < 1 or version_number > len(line.versions):
                _refuse(
                    "VERSION_NOT_FOUND",
                    f"The line has versions 1 to {line.current_version_number}.",
                    "version_number",
                )
            version = line.versions[version_number - 1]
        payload = {
            "adoption_id": line.adoption_id,
            "term_code": line.term_code,
            "course_code": line.course_code,
            "course_title": line.course_title,
            "adoption_status": line.status,
            "current_version_number": line.current_version_number,
            "version": self._version_payload(line, version),
            "alternate_decisions": [
                self._decision_payload(decision)
                for decision in self._decisions_for(line.adoption_id)
            ],
        }
        if line.withdrawn_at is not None:
            payload["withdrawn_at"] = line.withdrawn_at
        return payload

    def _draft_payload(self, draft: AdoptionDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "term_code": draft.term_code,
            "course_code": draft.course_code,
            "adopted_edition_id": draft.adopted_edition_id,
            "requirement_status": draft.requirement_status,
            "sections": list(draft.sections),
            "alternate_edition_approved": draft.alternate_edition_approved,
            "alternate_edition_ids": list(draft.alternate_edition_ids),
            "note": draft.note,
            "saved_at": draft.saved_at,
        }

    def _paging(self, page, page_size) -> Tuple[int, int]:
        page_number = 1 if page is None else _require_int(page, "page")
        if page_number < 1:
            _refuse("INVALID_PAGE", "page must be 1 or greater.", "page")
        size = 20 if page_size is None else _require_int(page_size, "page_size")
        if size < 1 or size > 100:
            _refuse("INVALID_PAGE_SIZE", "page_size must be between 1 and 100.", "page_size")
        return page_number, size

    # ---------------------------------------------------------------- reads

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed code sets every write must select from.

        Returns the term codes with their classes-begin dates, course codes with their
        titles, sellable variant codes, requirement and adoption statuses, adoption
        revision, edition correction and edition withdrawal reason codes, product form
        codes, subject codes, sellability verdicts and not-sellable reasons, plus the
        currency and the current America/New_York local date derived from the state clock.
        """
        try:
            return {
                "currency": CURRENCY,
                "time_zone": TIME_ZONE,
                "current_local_date": _today(self.config).isoformat(),
                "term_codes": [
                    {"code": code, "label": label, "classes_begin": begin}
                    for code, label, begin in TERM_CODES
                ],
                "course_codes": [
                    {"code": code, "title": title} for code, title in COURSE_CODES
                ],
                "variant_codes": list(VARIANT_CODES),
                "requirement_statuses": list(REQUIREMENT_STATUSES),
                "adoption_statuses": list(ADOPTION_STATUSES),
                "adoption_revision_reason_codes": list(ADOPTION_REVISION_REASONS),
                "edition_correction_reason_codes": list(EDITION_CORRECTION_REASONS),
                "edition_withdrawal_reason_codes": list(EDITION_WITHDRAWAL_REASONS),
                "product_form_codes": [
                    {"code": code, "label": label} for code, label in PRODUCT_FORM_CODES
                ],
                "subject_codes": list(SUBJECT_CODES),
                "sellability_verdicts": list(SELLABILITY_VERDICTS),
                "not_sellable_reasons": list(NOT_SELLABLE_REASONS),
            }
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def resolve_isbn(self, identifier: str) -> dict:
        """Verify and normalize a printed ISBN and resolve it to exactly one edition.

        Accepts a 13- or 10-digit ISBN, optionally hyphenated or spaced. The ISO 2108 check
        digit is verified, separators are stripped, and a legacy ISBN-10 is converted to
        ISBN-13 by prefixing 978 and recomputing the check digit. The normalized ISBN-13 is
        matched exactly against the catalogue: a valid ISBN with no edition returns match
        null plus up to three candidate editions, never a nearest-edition substitution.

        Args:
            identifier: Printed ISBN-13, hyphenated ISBN or legacy ISBN-10, e.g.
                978-1-961234-04-8, 9781961234048 or 1961234045.

        Returns:
            The input, normalized_isbn13, isbn13_hyphenated, converted_from_isbn10, the
            matching edition summary or null, and any candidates with edition statements.
        """
        try:
            normalized, converted = _normalize_isbn(identifier)
            edition = self._edition_by_isbn(normalized)
            payload = {
                "input": identifier,
                "normalized_isbn13": normalized,
                "isbn13_hyphenated": _hyphenate(normalized),
                "converted_from_isbn10": converted,
                "match": None,
                "candidates": [],
            }
            if edition is not None:
                payload["match"] = {
                    "edition_id": edition.edition_id,
                    "work_id": edition.work_id,
                    "title": (
                        None
                        if edition.work_id not in self.config.works
                        else self.config.works[edition.work_id].title
                    ),
                    "edition_number": edition.edition_number,
                    "edition_statement": edition.edition_statement,
                    "isbn13": edition.isbn13,
                    "publisher": edition.publisher,
                    "publication_year": edition.publication_year,
                    "status": edition.status,
                    "revision_number": edition.revision_number,
                }
                return payload
            ordered = sorted(self.config.editions.values(), key=lambda row: row.edition_id)
            shared_prefix = normalized[:11]
            same_work = [
                row
                for row in ordered
                if row.isbn13[:11] == shared_prefix or row.isbn13[:9] == normalized[:9]
            ]
            for row in same_work[:3]:
                payload["candidates"].append(
                    {
                        "edition_id": row.edition_id,
                        "work_id": row.work_id,
                        "title": (
                            None
                            if row.work_id not in self.config.works
                            else self.config.works[row.work_id].title
                        ),
                        "edition_number": row.edition_number,
                        "edition_statement": row.edition_statement,
                        "isbn13": row.isbn13,
                        "status": row.status,
                    }
                )
            return payload
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def get_edition(
        self,
        edition_id: Optional[str] = None,
        isbn13: Optional[str] = None,
    ) -> dict:
        """Read one catalogue edition in full, with its corrections and offer history.

        Identifies the edition by edition_id or by ISBN-13; exactly one of the two is
        required. Nothing is ever resolved to a nearest edition.

        Args:
            edition_id: Local edition reference such as edn_004.
            isbn13: Printed ISBN-13, digits or hyphenated, used when edition_id is omitted.

        Returns:
            The edition's printed facts, work, status and withdrawal/reinstatement fields,
            its corrections in ascending revision order and every variant offer version in
            ascending version order with each offer's status and USD price.
        """
        try:
            edition_id = _require_optional_text(edition_id, "edition_id")
            isbn13 = _require_optional_text(isbn13, "isbn13")
            if (edition_id is None) == (isbn13 is None):
                _refuse(
                    "INVALID_ARGUMENT",
                    "Supply exactly one of edition_id or isbn13.",
                    "edition_id" if edition_id is None else "isbn13",
                )
            if edition_id is not None:
                edition = self._edition(edition_id)
            else:
                normalized, _converted = _normalize_isbn(isbn13)
                edition = self._edition_by_isbn(normalized)
                if edition is None:
                    _refuse(
                        "UNKNOWN_ISBN",
                        "No edition in the catalogue carries that ISBN-13.",
                        "isbn13",
                    )
            return self._edition_payload(edition)
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def list_editions(
        self,
        work_id: Optional[str] = None,
        status: Optional[str] = None,
        query: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Browse and search the edition catalogue with summary rows.

        Filters combine with AND. The query is matched case-insensitively against the work
        title, the edition statement and the ISBN digits.

        Args:
            work_id: Restrict to editions of one work, e.g. wrk_001.
            status: ACTIVE or WITHDRAWN; omit for both.
            query: Case-insensitive fragment of title, edition statement or ISBN digits.
            page: 1-based page number, default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            page, page_size, total_count, has_more and edition rows in ascending edition_id
            order carrying the printed ISBN, status, revision number and published variant
            codes; get_edition returns the full record.
        """
        try:
            work_id = _require_optional_text(work_id, "work_id")
            status = _require_optional_text(status, "status")
            query = _require_optional_text(query, "query")
            page_number, size = self._paging(page, page_size)
            if status is not None and status not in ADOPTION_STATUSES:
                _refuse(
                    "INVALID_STATUS_FILTER",
                    "status must be ACTIVE or WITHDRAWN.",
                    "status",
                )
            needle = None if query is None else query.strip().lower()
            rows = []
            for edition in sorted(self.config.editions.values(), key=lambda row: row.edition_id):
                if work_id is not None and edition.work_id != work_id:
                    continue
                if status is not None and edition.status != status:
                    continue
                if needle is not None:
                    work = self.config.works.get(edition.work_id)
                    haystack = [
                        "" if work is None else work.title,
                        "" if work is None or work.subtitle is None else work.subtitle,
                        edition.edition_statement,
                        edition.isbn13,
                    ]
                    if not any(needle in str(value).lower() for value in haystack):
                        continue
                rows.append(self._edition_summary(edition))
            start = (page_number - 1) * size
            window = rows[start : start + size]
            return {
                "page": page_number,
                "page_size": size,
                "total_count": len(rows),
                "has_more": start + size < len(rows),
                "editions": window,
            }
        except CourseShelfRefusal as err:
            return err.envelope()

    # ---------------------------------------------------------------- catalogue writes

    @tool
    def register_work(
        self,
        title: str,
        creator_statement: str,
        subject_code: str,
        subtitle: Optional[str] = None,
        confirm_separate_work: Optional[bool] = None,
        new_work_note: Optional[str] = None,
    ) -> dict:
        """Register a title-level work that editions hang from.

        A work whose case-insensitive title and subtitle already exist is refused unless
        confirm_separate_work is true, which registers it anyway and records the note as the
        work's first revision entry.

        Args:
            title: Preferred title as printed, e.g. Cell Biology: Form and Function.
            creator_statement: Author statement as printed, e.g. R. Alvarez and M. Chen.
            subject_code: Discipline code from get_reference_data subject_codes.
            subtitle: Printed subtitle, or omit when there is none.
            confirm_separate_work: Set true to register a deliberate duplicate, default false.
            new_work_note: Optional note stored as the work's first revision entry.

        Returns:
            The stored work record with its work_id, printed fields, created_at and revision
            list; the work_id is what register_edition needs next.
        """
        try:
            title = _require_text(title, "title")
            creator_statement = _require_text(creator_statement, "creator_statement")
            subject_code = _require_text(subject_code, "subject_code")
            subtitle = _require_optional_text(subtitle, "subtitle")
            new_work_note = _require_optional_text(new_work_note, "new_work_note")
            confirmed = False
            if confirm_separate_work is not None:
                confirmed = _require_bool(confirm_separate_work, "confirm_separate_work")
            if subject_code not in SUBJECT_CODES:
                _refuse(
                    "INVALID_SUBJECT_CODE",
                    "subject_code must be one of the reference subject codes.",
                    "subject_code",
                )
            signature = (title.strip().lower(), (subtitle or "").strip().lower())
            duplicate = None
            for work in self.config.works.values():
                if (
                    work.title.strip().lower(),
                    (work.subtitle or "").strip().lower(),
                ) == signature:
                    duplicate = work
                    break
            if duplicate is not None and not confirmed:
                _refuse(
                    "DUPLICATE_WORK_SUGGESTED",
                    "A work with this title already exists; resend with "
                    "confirm_separate_work true to register a separate work.",
                    "title",
                )
            work_id = self._alloc("work_seq", "wrk_", 3, self.config.works)
            revisions: List[WorkRevision] = []
            if new_work_note is not None:
                revisions.append(
                    WorkRevision(
                        revision_number=1,
                        note=new_work_note,
                        changed_fields={},
                        corrected_at=self._now(),
                    )
                )
            work = Work(
                work_id=work_id,
                title=title,
                subtitle=subtitle,
                creator_statement=creator_statement,
                subject_code=subject_code,
                created_at=self._now(),
                revisions=revisions,
            )
            candidate = CourseShelfState(
                **{**self.config.model_dump(), "works": {**self.config.works, work_id: work}}
            )
            self.config = candidate
            return self._work_payload(work)
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def correct_work(
        self,
        work_id: str,
        note: str,
        title: Optional[str] = None,
        subtitle: Optional[str] = OMITTED,
        creator_statement: Optional[str] = None,
        subject_code: Optional[str] = None,
    ) -> dict:
        """Correct a work's printed fields append-only, keeping earlier values readable.

        Args:
            work_id: Work to correct, e.g. wrk_001.
            note: Mandatory reason for the correction.
            title: Corrected preferred title, or omit to leave unchanged.
            subtitle: Corrected subtitle; send null to clear it, omit to leave unchanged.
            creator_statement: Corrected creator statement, or omit to leave unchanged.
            subject_code: Corrected discipline code from get_reference_data subject_codes.

        Returns:
            The updated work with its full revision list, each entry carrying the revision
            number, note, changed fields with from/to values and the correction instant.
        """
        try:
            work = self._work(_require_text(work_id, "work_id"))
            note = _require_text(note, "note")
            changes: Dict[str, Dict[str, Optional[str]]] = {}
            new_title = _require_optional_text(title, "title")
            new_creator = _require_optional_text(creator_statement, "creator_statement")
            new_subject = _require_optional_text(subject_code, "subject_code")
            if new_title is not None and new_title != work.title:
                changes["title"] = {"from": work.title, "to": new_title}
            if not _is_omitted(subtitle):
                if subtitle is None:
                    if work.subtitle is not None:
                        changes["subtitle"] = {"from": work.subtitle, "to": None}
                else:
                    new_subtitle = _require_optional_text(subtitle, "subtitle")
                    if new_subtitle != work.subtitle:
                        changes["subtitle"] = {"from": work.subtitle, "to": new_subtitle}
            if new_creator is not None and new_creator != work.creator_statement:
                changes["creator_statement"] = {
                    "from": work.creator_statement,
                    "to": new_creator,
                }
            if new_subject is not None and new_subject != work.subject_code:
                if new_subject not in SUBJECT_CODES:
                    _refuse(
                        "INVALID_SUBJECT_CODE",
                        "subject_code must be one of the reference subject codes.",
                        "subject_code",
                    )
                changes["subject_code"] = {"from": work.subject_code, "to": new_subject}
            if not changes:
                _refuse(
                    "NO_CHANGES",
                    "The supplied values match the current work record; nothing was corrected.",
                    None,
                )
            updated = work.model_copy(deep=True)
            for field_name, pair in changes.items():
                setattr(updated, field_name, pair["to"])
            updated.revisions.append(
                WorkRevision(
                    revision_number=len(work.revisions) + 1,
                    note=note,
                    changed_fields=changes,
                    corrected_at=self._now(),
                )
            )
            candidate = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "works": {**self.config.works, work.work_id: updated},
                }
            )
            self.config = candidate
            return self._work_payload(updated)
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def list_works(
        self,
        query: Optional[str] = None,
        subject_code: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Browse works with their editions and current adoption usage.

        Args:
            query: Case-insensitive fragment of title, subtitle or creator statement.
            subject_code: Discipline code from get_reference_data subject_codes.
            page: 1-based page number, default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            page, page_size, total_count, has_more and work rows in ascending work_id order;
            each row embeds its editions and the adoption lines naming them as primary or
            approved alternate, so a caller can pick a work_id for register_edition.
        """
        try:
            query = _require_optional_text(query, "query")
            subject_code = _require_optional_text(subject_code, "subject_code")
            page_number, size = self._paging(page, page_size)
            if subject_code is not None and subject_code not in SUBJECT_CODES:
                _refuse(
                    "INVALID_SUBJECT_CODE",
                    "subject_code must be one of the reference subject codes.",
                    "subject_code",
                )
            needle = None if query is None else query.strip().lower()
            rows = []
            for work in sorted(self.config.works.values(), key=lambda row: row.work_id):
                if subject_code is not None and work.subject_code != subject_code:
                    continue
                if needle is not None:
                    haystack = [work.title, work.subtitle or "", work.creator_statement]
                    if not any(needle in str(value).lower() for value in haystack):
                        continue
                editions = []
                edition_ids = []
                for edition in sorted(
                    self.config.editions.values(), key=lambda row: row.edition_id
                ):
                    if edition.work_id != work.work_id:
                        continue
                    edition_ids.append(edition.edition_id)
                    editions.append(
                        {
                            "edition_id": edition.edition_id,
                            "edition_number": edition.edition_number,
                            "edition_statement": edition.edition_statement,
                            "isbn13": edition.isbn13,
                            "status": edition.status,
                        }
                    )
                adoptions = []
                for line in sorted(
                    self.config.adoption_lines.values(), key=lambda row: row.adoption_id
                ):
                    current = self._current_version(line)
                    roles = []
                    if current.adopted_edition_id in edition_ids:
                        roles.append("PRIMARY")
                    if current.alternate_edition_approved and any(
                        alternate in edition_ids for alternate in current.alternate_edition_ids
                    ):
                        roles.append("ALTERNATE")
                    if not roles:
                        continue
                    adoptions.append(
                        {
                            "adoption_id": line.adoption_id,
                            "term_code": line.term_code,
                            "course_code": line.course_code,
                            "role": roles[0],
                            "version_number": line.current_version_number,
                            "status": line.status,
                        }
                    )
                rows.append(
                    {
                        "work_id": work.work_id,
                        "title": work.title,
                        "subtitle": work.subtitle,
                        "creator_statement": work.creator_statement,
                        "subject_code": work.subject_code,
                        "editions": editions,
                        "adoptions": adoptions,
                    }
                )
            start = (page_number - 1) * size
            window = rows[start : start + size]
            return {
                "page": page_number,
                "page_size": size,
                "total_count": len(rows),
                "has_more": start + size < len(rows),
                "works": window,
            }
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def register_edition(
        self,
        work_id: str,
        edition_number: int,
        isbn13: str,
        publisher: str,
        publication_year: int,
        edition_statement: Optional[str] = None,
        place_of_publication: Optional[str] = None,
        copyright_year: Optional[int] = None,
        product_form_code: Optional[str] = None,
        extent_pages: Optional[int] = None,
        language_code: Optional[str] = None,
    ) -> dict:
        """Register one printed edition under an existing work.

        The ISBN-13 is validated per ISO 2108 and normalized to digits; the hyphenated
        display form and derived ISBN-10 are computed, never supplied. The edition statement
        defaults to the ordinal of edition_number, the language to eng, and the edition
        starts ACTIVE with no variant offers.

        Args:
            work_id: Owning work from register_work or list_works, e.g. wrk_001.
            edition_number: Integer edition number, unique within the work, e.g. 4.
            isbn13: Printed ISBN-13, digits or hyphenated, e.g. 978-1-961234-04-8.
            publisher: Publisher name as printed, e.g. Larkspur Academic Press.
            publication_year: Four-digit year of publication, e.g. 2025.
            edition_statement: Printed statement such as 4th edition.
            place_of_publication: Place of publication, e.g. Burlington, VT.
            copyright_year: Copyright year when printed separately.
            product_form_code: BC paperback/softback or BB hardback.
            extent_pages: Page extent, e.g. 720.
            language_code: Language of the text, default eng.

        Returns:
            The stored edition with its edition_id, normalized and hyphenated ISBN, status
            ACTIVE, revision_number 0 and empty offer list; publish offers next.
        """
        try:
            work = self._work(_require_text(work_id, "work_id"))
            number = _require_int(edition_number, "edition_number")
            if number < 1:
                _refuse(
                    "INVALID_ARGUMENT",
                    "edition_number must be 1 or greater.",
                    "edition_number",
                )
            publisher = _require_text(publisher, "publisher")
            year = _require_int(publication_year, "publication_year")
            if year < 1400 or year > 2200:
                _refuse(
                    "INVALID_ARGUMENT",
                    "publication_year must be a four-digit year.",
                    "publication_year",
                )
            statement = _require_optional_text(edition_statement, "edition_statement")
            place = _require_optional_text(place_of_publication, "place_of_publication")
            language = _require_optional_text(language_code, "language_code")
            form = _require_optional_text(product_form_code, "product_form_code")
            if copyright_year is not None:
                _require_year(copyright_year, "copyright_year")
            if extent_pages is not None:
                _require_positive_int(extent_pages, "extent_pages")
            if form is not None and form not in [code for code, _label in PRODUCT_FORM_CODES]:
                _refuse(
                    "INVALID_PRODUCT_FORM",
                    "product_form_code must be BC or BB.",
                    "product_form_code",
                )
            normalized, _converted = _normalize_isbn(isbn13)
            if self._edition_by_isbn(normalized) is not None:
                _refuse(
                    "ISBN_ALREADY_REGISTERED",
                    "That ISBN-13 is already on another edition in the catalogue.",
                    "isbn13",
                )
            for existing in self.config.editions.values():
                if existing.work_id == work.work_id and existing.edition_number == number:
                    _refuse(
                        "DUPLICATE_EDITION_NUMBER",
                        f"Work {work.work_id} already has an edition numbered {number} "
                        f"({existing.edition_id}); edition numbers are unique within a work.",
                        "edition_number",
                    )
            edition_id = self._alloc("edition_seq", "edn_", 3, self.config.editions)
            edition = Edition(
                edition_id=edition_id,
                work_id=work.work_id,
                edition_number=number,
                edition_statement=statement if statement is not None else _ordinal(number),
                isbn13=normalized,
                isbn10=_isbn10_of(normalized),
                publisher=publisher,
                place_of_publication=place,
                publication_year=year,
                copyright_year=copyright_year,
                product_form_code=form,
                extent_pages=extent_pages,
                language_code=language if language is not None else "eng",
                status="ACTIVE",
                revision_number=0,
                revisions=[],
                variant_offers=[],
            )
            candidate = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "editions": {**self.config.editions, edition_id: edition},
                }
            )
            self.config = candidate
            payload = self._edition_payload(edition)
            payload.pop("work", None)
            return payload
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def correct_edition(
        self,
        edition_id: str,
        reason_code: str,
        note: str,
        isbn13: Optional[str] = None,
        edition_number: Optional[int] = None,
        edition_statement: Optional[str] = None,
        publisher: Optional[str] = None,
        place_of_publication: Optional[str] = None,
        publication_year: Optional[int] = None,
        copyright_year: Optional[int] = OMITTED_INT,
        product_form_code: Optional[str] = None,
        extent_pages: Optional[int] = OMITTED_INT,
        language_code: Optional[str] = None,
    ) -> dict:
        """Correct printed facts on an active edition append-only.

        A corrected ISBN-13 is re-validated and re-normalized, and a corrected edition
        number must stay unique within the work. The correction appends a revision with the
        from/to values and the current instant; it does not renumber or invalidate any
        adoption version, so consumers must re-read the edition.

        Args:
            edition_id: Edition to correct, e.g. edn_004.
            reason_code: Correction reason from get_reference_data
                edition_correction_reason_codes.
            note: Mandatory evidence for the correction.
            isbn13: Corrected printed ISBN-13, digits or hyphenated.
            edition_number: Corrected integer edition number, unique within the work.
            edition_statement: Corrected printed edition statement.
            publisher: Corrected publisher name.
            place_of_publication: Corrected place of publication.
            publication_year: Corrected four-digit publication year.
            copyright_year: Corrected copyright year; send null to clear it.
            product_form_code: Corrected product form, BC or BB.
            extent_pages: Corrected page extent; send null to clear it.
            language_code: Corrected language code.

        Returns:
            The updated edition with its new revision_number and full revision list; the
            adoption read for any line naming it keeps its version number but reports the
            higher edition_revision_number.
        """
        try:
            edition = self._edition(_require_text(edition_id, "edition_id"))
            reason_code = _require_text(reason_code, "reason_code")
            note = _require_text(note, "note")
            if edition.status == "WITHDRAWN":
                _refuse(
                    "EDITION_WITHDRAWN",
                    "A withdrawn edition cannot be corrected; reinstate it first with "
                    "reinstate_edition.",
                    "edition_id",
                )
            if reason_code not in EDITION_CORRECTION_REASONS:
                _refuse(
                    "INVALID_REASON_CODE",
                    "reason_code must be one of the edition correction reason codes.",
                    "reason_code",
                )
            changes: Dict[str, Dict[str, Optional[str]]] = {}
            updated = edition.model_copy(deep=True)

            def compare(field_name: str, new_value, current_value) -> None:
                if new_value is None:
                    return
                if new_value == current_value:
                    return
                changes[field_name] = {"from": current_value, "to": new_value}
                setattr(updated, field_name, new_value)

            if isbn13 is not None:
                normalized, _converted = _normalize_isbn(isbn13)
                holder = self._edition_by_isbn(normalized)
                if holder is not None and holder.edition_id != edition.edition_id:
                    _refuse(
                        "ISBN_ALREADY_REGISTERED",
                        f"ISBN {normalized} already belongs to edition {holder.edition_id}; "
                        "a corrected ISBN must be unused in the catalogue.",
                        "isbn13",
                    )
                compare("isbn13", normalized, edition.isbn13)
                if normalized != edition.isbn13:
                    updated.isbn10 = _isbn10_of(normalized)
            if edition_number is not None:
                number = _require_int(edition_number, "edition_number")
                if number < 1:
                    _refuse(
                        "INVALID_ARGUMENT",
                        "edition_number must be 1 or greater.",
                        "edition_number",
                    )
                for existing in self.config.editions.values():
                    if (
                        existing.edition_id != edition.edition_id
                        and existing.work_id == edition.work_id
                        and existing.edition_number == number
                    ):
                        _refuse(
                            "DUPLICATE_EDITION_NUMBER",
                            f"Work {edition.work_id} already has an edition numbered {number} "
                            f"({existing.edition_id}).",
                            "edition_number",
                        )
                compare("edition_number", number, edition.edition_number)
            compare(
                "edition_statement",
                _require_optional_text(edition_statement, "edition_statement"),
                edition.edition_statement,
            )
            compare("publisher", _require_optional_text(publisher, "publisher"), edition.publisher)
            compare(
                "place_of_publication",
                _require_optional_text(place_of_publication, "place_of_publication"),
                edition.place_of_publication,
            )
            if publication_year is not None:
                year = _require_int(publication_year, "publication_year")
                if year < 1400 or year > 2200:
                    _refuse(
                        "INVALID_ARGUMENT",
                        "publication_year must be a four-digit year.",
                        "publication_year",
                    )
                compare("publication_year", year, edition.publication_year)
            if not _is_omitted_int(copyright_year):
                if copyright_year is None:
                    if edition.copyright_year is not None:
                        changes["copyright_year"] = {
                            "from": edition.copyright_year,
                            "to": None,
                        }
                        updated.copyright_year = None
                else:
                    compare(
                        "copyright_year",
                        _require_year(copyright_year, "copyright_year"),
                        edition.copyright_year,
                    )
            if product_form_code is not None:
                form = _require_optional_text(product_form_code, "product_form_code")
                if form not in [code for code, _label in PRODUCT_FORM_CODES]:
                    _refuse(
                        "INVALID_PRODUCT_FORM",
                        "product_form_code must be BC or BB.",
                        "product_form_code",
                    )
                compare("product_form_code", form, edition.product_form_code)
            if not _is_omitted_int(extent_pages):
                if extent_pages is None:
                    if edition.extent_pages is not None:
                        changes["extent_pages"] = {
                            "from": edition.extent_pages,
                            "to": None,
                        }
                        updated.extent_pages = None
                else:
                    compare(
                        "extent_pages",
                        _require_positive_int(extent_pages, "extent_pages"),
                        edition.extent_pages,
                    )
            compare(
                "language_code",
                _require_optional_text(language_code, "language_code"),
                edition.language_code,
            )
            if not changes:
                _refuse(
                    "NO_CHANGES",
                    "The supplied values match the current edition record; nothing was corrected.",
                    None,
                )
            updated.revisions.append(
                EditionRevision(
                    revision_number=len(edition.revisions) + 1,
                    reason_code=reason_code,
                    note=note,
                    changed_fields=changes,
                    corrected_at=self._now(),
                )
            )
            updated.revision_number = len(edition.revisions) + 1
            candidate = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "editions": {**self.config.editions, edition.edition_id: updated},
                }
            )
            self.config = candidate
            payload = self._edition_payload(updated)
            payload.pop("work", None)
            return payload
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def withdraw_edition(
        self,
        edition_id: str,
        reason_code: str,
        note: str,
        superseded_by_edition_id: Optional[str] = None,
    ) -> dict:
        """Retire an edition so it stops being sellable, adoptable or approvable.

        The withdrawal is refused while the edition is the primary edition of an ACTIVE
        adoption line; that line must be corrected or withdrawn first. Variant offers are
        left in place but become inert.

        Args:
            edition_id: Edition to withdraw, e.g. edn_009.
            reason_code: RECORDED-IN-ERROR, DUPLICATE or NOT-STOCKED.
            note: Mandatory explanation of the withdrawal.
            superseded_by_edition_id: Replacement edition of the same work; required when
                reason_code is DUPLICATE.

        Returns:
            The updated edition record with status WITHDRAWN, its withdrawal reason, note,
            replacement reference and withdrawn_at instant; its history stays readable.
        """
        try:
            edition = self._edition(_require_text(edition_id, "edition_id"))
            reason_code = _require_text(reason_code, "reason_code")
            note = _require_text(note, "note")
            replacement = _require_optional_text(
                superseded_by_edition_id, "superseded_by_edition_id"
            )
            if reason_code not in EDITION_WITHDRAWAL_REASONS:
                _refuse(
                    "INVALID_REASON_CODE",
                    "reason_code must be RECORDED-IN-ERROR, DUPLICATE or NOT-STOCKED.",
                    "reason_code",
                )
            if edition.status == "WITHDRAWN":
                _refuse(
                    "EDITION_ALREADY_WITHDRAWN",
                    "The edition is already withdrawn.",
                    "edition_id",
                )
            if reason_code == "DUPLICATE":
                if replacement is None:
                    _refuse(
                        "SUPERSEDING_EDITION_REQUIRED",
                        "reason_code DUPLICATE requires superseded_by_edition_id naming the "
                        "replacement edition of the same work.",
                        "superseded_by_edition_id",
                    )
                other = self._edition(replacement)
                if other.work_id != edition.work_id:
                    _refuse(
                        "SUPERSEDING_EDITION_MISMATCH",
                        "superseded_by_edition_id must be another edition of the same work.",
                        "superseded_by_edition_id",
                    )
            for line in self.config.adoption_lines.values():
                if line.status != "ACTIVE":
                    continue
                if self._current_version(line).adopted_edition_id == edition.edition_id:
                    _refuse(
                        "EDITION_IN_USE_AS_PRIMARY",
                        "The edition is the primary edition of an active adoption line; correct "
                        "or withdraw that line first.",
                        "edition_id",
                    )
            updated = edition.model_copy(deep=True)
            updated.status = "WITHDRAWN"
            updated.withdrawn_reason = reason_code
            updated.withdrawal_note = note
            updated.superseded_by_edition_id = replacement
            updated.withdrawn_at = self._now()
            candidate = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "editions": {**self.config.editions, edition.edition_id: updated},
                }
            )
            self.config = candidate
            return {
                "edition_id": updated.edition_id,
                "work_id": updated.work_id,
                "isbn13": updated.isbn13,
                "edition_statement": updated.edition_statement,
                "status": updated.status,
                "withdrawn_reason": updated.withdrawn_reason,
                "withdrawal_note": updated.withdrawal_note,
                "superseded_by_edition_id": updated.superseded_by_edition_id,
                "withdrawn_at": updated.withdrawn_at,
                "reinstated_at": updated.reinstated_at,
                "reinstatement_reason": updated.reinstatement_reason,
                "revision_number": updated.revision_number,
            }
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def reinstate_edition(self, edition_id: str, note: str) -> dict:
        """Reverse an edition withdrawal that was itself recorded in error.

        Args:
            edition_id: Withdrawn edition to reinstate, e.g. edn_009.
            note: Mandatory reason for the reinstatement.

        Returns:
            The updated edition record with status ACTIVE, the reinstatement instant and
            reason, and the withdrawal fields cleared; offers and corrections are unaffected.
        """
        try:
            edition = self._edition(_require_text(edition_id, "edition_id"))
            note = _require_text(note, "note")
            if edition.status != "WITHDRAWN":
                _refuse(
                    "EDITION_NOT_WITHDRAWN",
                    "The edition is already active; there is nothing to reinstate.",
                    "edition_id",
                )
            updated = edition.model_copy(deep=True)
            updated.status = "ACTIVE"
            updated.reinstated_at = self._now()
            updated.reinstatement_reason = note
            updated.withdrawn_reason = None
            updated.withdrawal_note = None
            updated.superseded_by_edition_id = None
            updated.withdrawn_at = None
            candidate = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "editions": {**self.config.editions, edition.edition_id: updated},
                }
            )
            self.config = candidate
            return {
                "edition_id": updated.edition_id,
                "work_id": updated.work_id,
                "isbn13": updated.isbn13,
                "edition_statement": updated.edition_statement,
                "status": updated.status,
                "withdrawn_reason": updated.withdrawn_reason,
                "withdrawal_note": updated.withdrawal_note,
                "superseded_by_edition_id": updated.superseded_by_edition_id,
                "withdrawn_at": updated.withdrawn_at,
                "reinstated_at": updated.reinstated_at,
                "reinstatement_reason": updated.reinstatement_reason,
                "revision_number": updated.revision_number,
            }
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def publish_variant_offer(
        self,
        edition_id: str,
        variant_code: str,
        price_usd: float,
        effective_from: Optional[str] = None,
    ) -> dict:
        """Set the USD price for one edition and variant as the next offer version.

        An existing PUBLISHED offer for the same pair is marked SUPERSEDED and a new
        PUBLISHED offer is written one version higher. The price basis note is derived from
        the variant and is never caller-supplied.

        Args:
            edition_id: Active edition being priced, e.g. edn_004.
            variant_code: NEW, USED or RENTAL.
            price_usd: USD price with at most two decimals, 0 or more, e.g. 189.75.
            effective_from: America/New_York local date (YYYY-MM-DD) the price applies
                from; defaults to the current local date and may not be earlier.

        Returns:
            The new offer object with its offer_id, version_number and price, plus
            superseded_offer_id when an earlier published offer was replaced.
        """
        try:
            edition = self._edition(_require_text(edition_id, "edition_id"))
            variant_code = _require_text(variant_code, "variant_code")
            price = _price_text(price_usd)
            if edition.status == "WITHDRAWN":
                _refuse(
                    "EDITION_WITHDRAWN",
                    "A withdrawn edition cannot be priced.",
                    "edition_id",
                )
            if variant_code not in VARIANT_CODES:
                _refuse(
                    "INVALID_VARIANT_CODE",
                    "variant_code must be NEW, USED or RENTAL.",
                    "variant_code",
                )
            today = _today(self.config)
            if effective_from is None:
                effective = today
            else:
                effective = _parse_local_date(effective_from, "effective_from")
                if effective < today:
                    _refuse(
                        "EFFECTIVE_DATE_IN_PAST",
                        "effective_from may not be earlier than the current local date "
                        f"{today.isoformat()}.",
                        "effective_from",
                    )
            existing = self._published_offer(edition, variant_code)
            prior_versions = [
                offer.version_number
                for offer in edition.variant_offers
                if offer.variant_code == variant_code
            ]
            next_version = (max(prior_versions) + 1) if prior_versions else 1
            updated = edition.model_copy(deep=True)
            superseded_id = None
            if existing is not None:
                for offer in updated.variant_offers:
                    if offer.offer_id == existing.offer_id:
                        offer.status = "SUPERSEDED"
                        offer.superseded_at = self._now()
                        superseded_id = offer.offer_id
            taken = {
                offer.offer_id
                for row in self.config.editions.values()
                for offer in row.variant_offers
            }
            offer_id = self._alloc("offer_seq", "off_", 3, taken)
            offer = VariantOffer(
                offer_id=offer_id,
                edition_id=edition.edition_id,
                variant_code=variant_code,
                price_usd=price,
                currency="USD",
                price_basis_note=PRICE_BASIS_NOTES[variant_code],
                status="PUBLISHED",
                version_number=next_version,
                effective_from=effective.isoformat(),
                created_at=self._now(),
            )
            updated.variant_offers.append(offer)
            candidate = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "editions": {**self.config.editions, edition.edition_id: updated},
                }
            )
            self.config = candidate
            return {
                "offer": self._offer_payload(offer),
                "superseded_offer_id": superseded_id,
            }
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def withdraw_variant_offer(self, edition_id: str, variant_code: str, note: str) -> dict:
        """Retire a published variant price so that variant stops being sellable.

        The offer is marked WITHDRAWN rather than replaced, so the pair has no published
        offer until publish_variant_offer is called again and starts a higher version.

        Args:
            edition_id: Edition whose offer is being retired, e.g. edn_004.
            variant_code: NEW, USED or RENTAL.
            note: Mandatory reason for withdrawing the offer.

        Returns:
            The updated offer with status WITHDRAWN, the withdrawal reason and the
            withdrawn_at instant; the earlier price stays readable in the edition record.
        """
        try:
            edition = self._edition(_require_text(edition_id, "edition_id"))
            variant_code = _require_text(variant_code, "variant_code")
            note = _require_text(note, "note")
            if variant_code not in VARIANT_CODES:
                _refuse(
                    "INVALID_VARIANT_CODE",
                    "variant_code must be NEW, USED or RENTAL.",
                    "variant_code",
                )
            existing = self._published_offer(edition, variant_code)
            if existing is None:
                _refuse(
                    "NO_PUBLISHED_OFFER",
                    "There is no published offer for that edition and variant.",
                    "variant_code",
                )
            updated = edition.model_copy(deep=True)
            retired = None
            for offer in updated.variant_offers:
                if offer.offer_id == existing.offer_id:
                    offer.status = "WITHDRAWN"
                    offer.withdrawn_reason = note
                    offer.withdrawn_at = self._now()
                    retired = offer
            candidate = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "editions": {**self.config.editions, edition.edition_id: updated},
                }
            )
            self.config = candidate
            return self._offer_payload(retired)
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def get_adoption_line(
        self,
        adoption_id: Optional[str] = None,
        term_code: Optional[str] = None,
        course_code: Optional[str] = None,
        version_number: Optional[int] = None,
    ) -> dict:
        """Read the governing adoption version that decides what may be sold for a course.

        Identify the line by adoption_id, or by term_code together with course_code. A
        superseded version is returned labelled with is_current false and the version that
        superseded it, never silently as current.

        Args:
            adoption_id: Adoption line reference, e.g. adp_001.
            term_code: Term code used with course_code when adoption_id is omitted, e.g. FA26.
            course_code: Course code used with term_code, e.g. BIOL 201.
            version_number: Specific version to read; defaults to the current version.

        Returns:
            The line identity and status with the requested version's snapshot: adopted
            edition ISBN-13 and edition statement, requirement status, sections, alternate
            approval with alternate ISBNs, and NEW/USED/RENTAL USD offers, plus the line's
            alternate decisions.
        """
        try:
            adoption_id = _require_optional_text(adoption_id, "adoption_id")
            term_code = _require_optional_text(term_code, "term_code")
            course_code = _require_optional_text(course_code, "course_code")
            requested = None
            if version_number is not None:
                requested = _require_int(version_number, "version_number")
            if adoption_id is not None:
                line = self._line(adoption_id)
            else:
                if term_code is None or course_code is None:
                    _refuse(
                        "INVALID_ARGUMENT",
                        "Supply adoption_id, or both term_code and course_code.",
                        "adoption_id",
                    )
                line = self._any_line_for(term_code, course_code)
                if line is None:
                    _refuse(
                        "UNKNOWN_COURSE_FOR_TERM",
                        "No adoption line exists for that term and course.",
                        "course_code",
                    )
            return self._adoption_read(line, requested)
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def list_adoption_lines(
        self,
        term_code: Optional[str] = None,
        status: Optional[str] = None,
        course_code: Optional[str] = None,
        query: Optional[str] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Browse the adoption register with summary rows for one term.

        Args:
            term_code: Term code to list; defaults to FA26.
            status: ACTIVE or WITHDRAWN; omit for both.
            course_code: Restrict to one course, e.g. BIOL 201.
            query: Case-insensitive fragment of course code, course title, edition title or
                ISBN digits.
            page: 1-based page number, default 1.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            page, page_size, total_count, has_more and rows in ascending adoption_id order
            with the current version number, requirement status, adopted ISBN and edition
            statement, alternate approval flag and published variant codes.
        """
        try:
            term_code = _require_optional_text(term_code, "term_code")
            status = _require_optional_text(status, "status")
            course_code = _require_optional_text(course_code, "course_code")
            query = _require_optional_text(query, "query")
            page_number, size = self._paging(page, page_size)
            term = "FA26" if term_code is None else term_code
            if _term_label(term) is None:
                _refuse(
                    "UNKNOWN_TERM_CODE",
                    "term_code must be one of the reference term codes.",
                    "term_code",
                )
            if status is not None and status not in ADOPTION_STATUSES:
                _refuse(
                    "INVALID_STATUS_FILTER",
                    "status must be ACTIVE or WITHDRAWN.",
                    "status",
                )
            needle = None if query is None else query.strip().lower()
            rows = []
            for line in sorted(
                self.config.adoption_lines.values(), key=lambda row: row.adoption_id
            ):
                if line.term_code != term:
                    continue
                if status is not None and line.status != status:
                    continue
                if course_code is not None and line.course_code != course_code:
                    continue
                current = self._current_version(line)
                edition = self.config.editions.get(current.adopted_edition_id)
                work = None if edition is None else self.config.works.get(edition.work_id)
                if needle is not None:
                    haystack = [
                        line.course_code,
                        line.course_title,
                        "" if work is None else work.title,
                        "" if edition is None else edition.isbn13,
                    ]
                    if not any(needle in str(value).lower() for value in haystack):
                        continue
                rows.append(
                    {
                        "adoption_id": line.adoption_id,
                        "term_code": line.term_code,
                        "course_code": line.course_code,
                        "course_title": line.course_title,
                        "status": line.status,
                        "current_version_number": line.current_version_number,
                        "requirement_status": current.requirement_status,
                        "adopted_edition_id": current.adopted_edition_id,
                        "adopted_isbn13": None if edition is None else edition.isbn13,
                        "adopted_edition_statement": (
                            None if edition is None else edition.edition_statement
                        ),
                        "alternate_edition_approved": current.alternate_edition_approved,
                        "published_variant_codes": (
                            [] if edition is None else self._published_variant_codes(edition)
                        ),
                    }
                )
            start = (page_number - 1) * size
            window = rows[start : start + size]
            return {
                "page": page_number,
                "page_size": size,
                "total_count": len(rows),
                "has_more": start + size < len(rows),
                "adoption_lines": window,
            }
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def check_sellable_for_course(
        self,
        term_code: str,
        course_code: str,
        edition_id: Optional[str] = None,
        isbn13: Optional[str] = None,
    ) -> dict:
        """Answer whether one printed edition may be sold for a term and course.

        The verdict rests only on the current ACTIVE adoption version of the line, so an
        approval on a superseded version confers nothing. The edition is resolved exactly by
        ISBN with no nearest-edition fallback.

        Args:
            term_code: Term code, e.g. FA26.
            course_code: Course code, e.g. BIOL 201.
            edition_id: Edition to test, e.g. edn_003; alternative to isbn13.
            isbn13: Printed ISBN-13 to test, e.g. 978-1-961234-03-1.

        Returns:
            term_code, course_code, the verdict SELLABLE_PRIMARY, SELLABLE_ALTERNATE or
            NOT_SELLABLE with a reason_code, the governing adoption_id and version_number
            with is_current, the tested edition's ISBN and statement, and its published
            variant codes.
        """
        try:
            term_code = _require_text(term_code, "term_code")
            course_code = _require_text(course_code, "course_code")
            edition_id = _require_optional_text(edition_id, "edition_id")
            isbn13 = _require_optional_text(isbn13, "isbn13")
            if (edition_id is None) == (isbn13 is None):
                _refuse(
                    "INVALID_ARGUMENT",
                    "Supply exactly one of edition_id or isbn13.",
                    "edition_id" if edition_id is None else "isbn13",
                )
            line = self._any_line_for(term_code, course_code)
            if line is None:
                _refuse(
                    "UNKNOWN_COURSE_FOR_TERM",
                    "No adoption line exists for that term and course.",
                    "course_code",
                )
            current = self._current_version(line)
            edition: Optional[Edition] = None
            if edition_id is not None:
                edition = self.config.editions.get(edition_id)
            else:
                normalized, _converted = _normalize_isbn(isbn13)
                edition = self._edition_by_isbn(normalized)
            published_codes = [] if edition is None else self._published_variant_codes(edition)
            verdict = "NOT_SELLABLE"
            reason_code: Optional[str] = None
            if edition is None:
                reason_code = "UNKNOWN_ISBN"
            elif edition.status == "WITHDRAWN":
                reason_code = "EDITION_WITHDRAWN"
            elif line.status != "ACTIVE":
                reason_code = "ADOPTION_WITHDRAWN"
            elif not published_codes:
                reason_code = "NO_VARIANT_OFFER"
            elif edition.edition_id == current.adopted_edition_id:
                verdict = "SELLABLE_PRIMARY"
            elif (
                current.alternate_edition_approved
                and edition.edition_id in current.alternate_edition_ids
            ):
                verdict = "SELLABLE_ALTERNATE"
            else:
                refused = any(
                    decision.adoption_id == line.adoption_id
                    and decision.candidate_edition_id == edition.edition_id
                    and decision.decision == "REFUSED"
                    and decision.status == "ACTIVE"
                    for decision in self.config.alternate_decisions.values()
                )
                if refused:
                    reason_code = "ALTERNATE_REFUSED"
                elif edition.edition_id not in current.alternate_edition_ids:
                    reason_code = "ALTERNATE_NOT_APPROVED"
                else:
                    reason_code = "EDITION_NOT_ADOPTED"
            return {
                "term_code": term_code,
                "course_code": course_code,
                "verdict": verdict,
                "reason_code": reason_code,
                "adoption_id": line.adoption_id,
                "version_number": current.version_number,
                "is_current": True,
                "edition": None
                if edition is None
                else {
                    "edition_id": edition.edition_id,
                    "isbn13": edition.isbn13,
                    "edition_statement": edition.edition_statement,
                    "status": edition.status,
                },
                "published_variant_codes": published_codes,
            }
        except CourseShelfRefusal as err:
            return err.envelope()

    # ---------------------------------------------------------------- adoption writes

    @tool
    def open_adoption_line(
        self,
        term_code: str,
        course_code: str,
        requirement_status: str,
        note: str,
        adopted_edition_id: Optional[str] = None,
        isbn13: Optional[str] = None,
        sections: Optional[List[str]] = None,
        alternate_edition_approved: Optional[bool] = None,
        alternate_edition_ids: Optional[List[str]] = None,
        alternate_evidence_note: Optional[str] = None,
    ) -> dict:
        """Open a course adoption line against one printed edition, creating version 1.

        The line is the shop's only statement of which edition and variants may be sold for
        the course. An evidenced approval at opening records an APPROVED alternate decision
        and lists the alternates on version 1 while keeping the adopted edition primary.

        Args:
            term_code: Term from get_reference_data term_codes, e.g. FA26.
            course_code: Course from get_reference_data course_codes, e.g. BIOL 201.
            requirement_status: REQUIRED, RECOMMENDED or OPTIONAL.
            note: Mandatory note carried on version 1.
            adopted_edition_id: The single primary edition, e.g. edn_004.
            isbn13: Printed ISBN-13 of the primary edition, used instead of
                adopted_edition_id when only the printed number is known.
            sections: Section codes covered, or [ALL]; defaults to [ALL].
            alternate_edition_approved: Whether the instructor approved alternates, default
                false.
            alternate_edition_ids: Approved alternate edition ids; required non-empty when
                the flag is true.
            alternate_evidence_note: Instructor evidence; required when the flag is true.

        Returns:
            The version-1 adoption read with the new adoption_id, term and course identity,
            adopted edition ISBN-13 and statement, requirement status, alternate approval
            and the three USD variant offers, plus any alternate decisions.
        """
        try:
            term_code = _require_text(term_code, "term_code")
            course_code = _require_text(course_code, "course_code")
            requirement_status = _require_text(requirement_status, "requirement_status")
            note = _require_text(note, "note")
            adopted_edition_id = _require_optional_text(adopted_edition_id, "adopted_edition_id")
            isbn13 = _require_optional_text(isbn13, "isbn13")
            alternate_evidence_note = _require_optional_text(
                alternate_evidence_note, "alternate_evidence_note"
            )
            if _term_label(term_code) is None:
                _refuse(
                    "UNKNOWN_TERM_CODE",
                    "term_code must be one of the reference term codes.",
                    "term_code",
                )
            title = _course_title(course_code)
            if title is None:
                _refuse(
                    "UNKNOWN_COURSE_CODE",
                    "course_code must be one of the reference course codes.",
                    "course_code",
                )
            if requirement_status not in REQUIREMENT_STATUSES:
                _refuse(
                    "INVALID_REQUIREMENT_STATUS",
                    "requirement_status must be REQUIRED, RECOMMENDED or OPTIONAL.",
                    "requirement_status",
                )
            if (adopted_edition_id is None) == (isbn13 is None):
                _refuse(
                    "INVALID_ARGUMENT",
                    "Supply exactly one of adopted_edition_id or isbn13.",
                    "adopted_edition_id" if adopted_edition_id is None else "isbn13",
                )
            if adopted_edition_id is not None:
                edition = self._edition(adopted_edition_id)
            else:
                normalized, _converted = _normalize_isbn(isbn13)
                edition = self._edition_by_isbn(normalized)
                if edition is None:
                    _refuse(
                        "UNKNOWN_ISBN",
                        "No edition in the catalogue carries that ISBN-13.",
                        "isbn13",
                    )
            if edition.status == "WITHDRAWN":
                _refuse(
                    "EDITION_WITHDRAWN",
                    "A withdrawn edition cannot be adopted.",
                    "adopted_edition_id",
                )
            if self._active_line_for(term_code, course_code) is not None:
                existing = self._active_line_for(term_code, course_code)
                _refuse(
                    "ACTIVE_ADOPTION_EXISTS",
                    "An active adoption line already covers this term and course; revise "
                    f"{existing.adoption_id} instead.",
                    "course_code",
                )
            approved = False
            if alternate_edition_approved is not None:
                approved = _require_bool(alternate_edition_approved, "alternate_edition_approved")
            alternates = (
                []
                if alternate_edition_ids is None
                else _require_str_list(alternate_edition_ids, "alternate_edition_ids")
            )
            if not approved and alternates:
                _refuse(
                    "ALTERNATES_WITHOUT_APPROVAL",
                    "alternate_edition_approved is false but alternate_edition_ids were "
                    "supplied.",
                    "alternate_edition_ids",
                )
            if approved:
                if not alternates:
                    _refuse(
                        "ALTERNATES_WITHOUT_APPROVAL",
                        "alternate_edition_approved is true but alternate_edition_ids is empty.",
                        "alternate_edition_ids",
                    )
                if alternate_evidence_note is None:
                    _refuse(
                        "EVIDENCE_REQUIRED",
                        "An approval needs alternate_evidence_note recording the instructor's "
                        "instruction.",
                        "alternate_evidence_note",
                    )
                seen: List[str] = []
                for alternate in alternates:
                    if alternate == edition.edition_id:
                        _refuse(
                            "ADOPTED_EDITION_AS_ALTERNATE",
                            "The adopted edition cannot also be listed as an alternate.",
                            "alternate_edition_ids",
                        )
                    candidate = self._edition(alternate)
                    if candidate.status == "WITHDRAWN":
                        _refuse(
                            "EDITION_WITHDRAWN",
                            f"Alternate edition {alternate} is withdrawn and cannot be approved.",
                            "alternate_edition_ids",
                        )
                    if alternate not in seen:
                        seen.append(alternate)
                alternates = seen
            section_list = ["ALL"] if sections is None else _require_str_list(sections, "sections")
            if not section_list:
                _refuse("INVALID_SECTIONS", "sections must not be empty; use [ALL].", "sections")
            adoption_id = self._alloc("adoption_seq", "adp_", 3, self.config.adoption_lines)
            version = AdoptionVersion(
                version_number=1,
                issued_at=self._now(),
                reason_code="OPENED",
                note=note,
                requirement_status=requirement_status,
                sections=section_list,
                adopted_edition_id=edition.edition_id,
                alternate_edition_approved=approved,
                alternate_edition_ids=list(alternates),
                supersedes_version_number=None,
            )
            line = AdoptionLine(
                adoption_id=adoption_id,
                term_code=term_code,
                course_code=course_code,
                course_title=title,
                status="ACTIVE",
                current_version_number=1,
                versions=[version],
            )
            decisions = dict(self.config.alternate_decisions)
            if approved:
                for alternate in alternates:
                    decision_id = self._alloc("decision_seq", "dec_", 3, decisions)
                    decisions[decision_id] = AlternateDecision(
                        decision_id=decision_id,
                        adoption_id=adoption_id,
                        candidate_edition_id=alternate,
                        decision="APPROVED",
                        evidence_note=alternate_evidence_note,
                        decided_at=self._now(),
                        resulting_version_number=1,
                        status="ACTIVE",
                    )
            candidate_state = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "adoption_lines": {**self.config.adoption_lines, adoption_id: line},
                    "alternate_decisions": decisions,
                }
            )
            self.config = candidate_state
            return self._adoption_read(line, 1)
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def revise_adoption_line(
        self,
        adoption_id: str,
        reason_code: str,
        note: str,
        requirement_status: Optional[str] = None,
        sections: Optional[List[str]] = None,
        adopted_edition_id: Optional[str] = None,
        alternate_edition_approved: Optional[bool] = None,
        alternate_edition_ids: Optional[List[str]] = None,
    ) -> dict:
        """Issue the next numbered adoption version for a changed requirement or edition.

        The prior version stays readable and unchanged, and the new version records the
        version it supersedes. Approvals only enter through decide_alternate_edition; this
        call can revoke them with reason_code ALTERNATE-REVOKED, which also withdraws the
        matching APPROVED decision.

        Args:
            adoption_id: Active adoption line to revise, e.g. adp_001.
            reason_code: REQUIREMENT-CHANGE, SECTION-ADDED, EDITION-CORRECTION or
                ALTERNATE-REVOKED.
            note: Mandatory explanation of the revision.
            requirement_status: New requirement status: REQUIRED, RECOMMENDED or OPTIONAL.
            sections: New section list, or [ALL]; SECTION-ADDED may only extend the list.
            adopted_edition_id: Replacement primary edition id for an EDITION-CORRECTION.
            alternate_edition_approved: Set false together with ALTERNATE-REVOKED; true is
                refused here.
            alternate_edition_ids: Alternates retained on the new version; must be empty
                when approvals are not in force.

        Returns:
            The new current adoption read with the incremented current_version_number, the
            version's reason, adopted edition and alternate decisions after the revision.
        """
        try:
            line = self._line(_require_text(adoption_id, "adoption_id"))
            reason_code = _require_text(reason_code, "reason_code")
            note = _require_text(note, "note")
            if line.status != "ACTIVE":
                _refuse(
                    "ADOPTION_WITHDRAWN",
                    "The adoption line is already withdrawn.",
                    "adoption_id",
                )
            allowed = [
                "REQUIREMENT-CHANGE",
                "SECTION-ADDED",
                "EDITION-CORRECTION",
                "ALTERNATE-REVOKED",
            ]
            if reason_code not in allowed:
                _refuse(
                    "INVALID_REASON_CODE",
                    "reason_code must be REQUIREMENT-CHANGE, SECTION-ADDED, "
                    "EDITION-CORRECTION or ALTERNATE-REVOKED.",
                    "reason_code",
                )
            current = self._current_version(line)
            approved_flag = None
            if alternate_edition_approved is not None:
                approved_flag = _require_bool(
                    alternate_edition_approved, "alternate_edition_approved"
                )
                if approved_flag:
                    _refuse(
                        "USE_DECIDE_ALTERNATE_EDITION",
                        "Alternate approvals enter only through decide_alternate_edition.",
                        "alternate_edition_approved",
                    )
            supplied_alternates = (
                None
                if alternate_edition_ids is None
                else _require_str_list(alternate_edition_ids, "alternate_edition_ids")
            )
            new_status = current.requirement_status
            if requirement_status is not None:
                new_status = _require_text(requirement_status, "requirement_status")
                if new_status not in REQUIREMENT_STATUSES:
                    _refuse(
                        "INVALID_REQUIREMENT_STATUS",
                        "requirement_status must be REQUIRED, RECOMMENDED or OPTIONAL.",
                        "requirement_status",
                    )
            new_sections = list(current.sections)
            if sections is not None:
                new_sections = _require_str_list(sections, "sections")
                if not new_sections:
                    _refuse(
                        "INVALID_SECTIONS",
                        "sections must not be empty; use [ALL].",
                        "sections",
                    )
                if reason_code == "SECTION-ADDED":
                    missing = [code for code in current.sections if code not in new_sections]
                    if missing:
                        _refuse(
                            "SECTION_ADDED_NOT_EXTENSION",
                            "SECTION-ADDED may only extend the current section list; it would "
                            f"drop {missing}.",
                            "sections",
                        )
            new_adopted = current.adopted_edition_id
            if adopted_edition_id is not None:
                replacement = self._edition(_require_text(adopted_edition_id, "adopted_edition_id"))
                if replacement.status == "WITHDRAWN":
                    _refuse(
                        "EDITION_WITHDRAWN",
                        "A withdrawn edition cannot be adopted.",
                        "adopted_edition_id",
                    )
                new_adopted = replacement.edition_id
            new_approved = current.alternate_edition_approved
            new_alternates = list(current.alternate_edition_ids)
            if reason_code == "ALTERNATE-REVOKED":
                new_approved = False
                new_alternates = []
            elif supplied_alternates is not None:
                if not new_approved:
                    _refuse(
                        "ALTERNATES_WITHOUT_APPROVAL",
                        "alternate_edition_ids may only be supplied while approvals are in "
                        "force; approve through decide_alternate_edition.",
                        "alternate_edition_ids",
                    )
                for alternate in supplied_alternates:
                    self._edition(alternate)
                new_alternates = list(supplied_alternates)
            if new_adopted in new_alternates:
                _refuse(
                    "ADOPTED_EDITION_AS_ALTERNATE",
                    "The adopted edition cannot also be listed as an alternate.",
                    "alternate_edition_ids",
                )
            if (
                new_status == current.requirement_status
                and new_sections == list(current.sections)
                and new_adopted == current.adopted_edition_id
                and new_approved == current.alternate_edition_approved
                and new_alternates == list(current.alternate_edition_ids)
            ):
                _refuse(
                    "NO_CHANGES",
                    "The supplied values match the current adoption version; no revision was "
                    "issued.",
                    None,
                )
            next_number = line.current_version_number + 1
            version = AdoptionVersion(
                version_number=next_number,
                issued_at=self._now(),
                reason_code=reason_code,
                note=note,
                requirement_status=new_status,
                sections=new_sections,
                adopted_edition_id=new_adopted,
                alternate_edition_approved=new_approved,
                alternate_edition_ids=new_alternates,
                supersedes_version_number=current.version_number,
            )
            updated = line.model_copy(deep=True)
            updated.versions.append(version)
            updated.current_version_number = next_number
            decisions = dict(self.config.alternate_decisions)
            if reason_code == "ALTERNATE-REVOKED":
                for decision_id, decision in list(decisions.items()):
                    if (
                        decision.adoption_id == line.adoption_id
                        and decision.decision == "APPROVED"
                        and decision.status == "ACTIVE"
                    ):
                        retired = decision.model_copy(deep=True)
                        retired.status = "WITHDRAWN"
                        retired.withdrawn_at = self._now()
                        decisions[decision_id] = retired
            candidate_state = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "adoption_lines": {**self.config.adoption_lines, line.adoption_id: updated},
                    "alternate_decisions": decisions,
                }
            )
            self.config = candidate_state
            return self._adoption_read(updated)
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def decide_alternate_edition(
        self,
        adoption_id: str,
        candidate_edition_id: str,
        decision: str,
        evidence_note: str,
    ) -> dict:
        """Record the instructor's dated answer about a non-adopted edition.

        APPROVED issues the next adoption version that keeps the adopted edition primary and
        adds the candidate as an approved alternate. REFUSED issues no version, so the
        governing version is unchanged and sellability reports ALTERNATE_REFUSED.

        Args:
            adoption_id: Active adoption line, e.g. adp_001.
            candidate_edition_id: The non-adopted edition being decided, e.g. edn_003.
            decision: APPROVED or REFUSED.
            evidence_note: Mandatory instructor evidence, e.g. an email dated 2026-07-20.

        Returns:
            The decision record with its decision_id, status and resulting_version_number,
            plus the adoption read as it stands after the decision.
        """
        try:
            line = self._line(_require_text(adoption_id, "adoption_id"))
            candidate_id = _require_text(candidate_edition_id, "candidate_edition_id")
            decision_value = _require_text(decision, "decision")
            evidence = _require_text(evidence_note, "evidence_note")
            if decision_value not in ("APPROVED", "REFUSED"):
                _refuse(
                    "INVALID_DECISION",
                    "decision must be APPROVED or REFUSED.",
                    "decision",
                )
            if line.status != "ACTIVE":
                _refuse(
                    "ADOPTION_WITHDRAWN",
                    "The adoption line is withdrawn; no alternate decision may be recorded.",
                    "adoption_id",
                )
            candidate = self._edition(candidate_id)
            if candidate.status == "WITHDRAWN":
                _refuse(
                    "EDITION_WITHDRAWN",
                    "A withdrawn edition cannot be decided as an alternate.",
                    "candidate_edition_id",
                )
            current = self._current_version(line)
            if candidate.edition_id == current.adopted_edition_id:
                _refuse(
                    "ADOPTED_EDITION_AS_ALTERNATE",
                    "That edition is the adopted edition of this line and cannot be decided as "
                    "an alternate.",
                    "candidate_edition_id",
                )
            if (
                decision_value == "REFUSED"
                and current.alternate_edition_approved
                and candidate.edition_id in current.alternate_edition_ids
            ):
                _refuse(
                    "EDITION_CURRENTLY_APPROVED",
                    "The edition is currently an approved alternate; revoke with "
                    "revise_adoption_line ALTERNATE-REVOKED first.",
                    "candidate_edition_id",
                )
            decisions = dict(self.config.alternate_decisions)
            for prior_id, prior in list(decisions.items()):
                if (
                    prior.adoption_id == line.adoption_id
                    and prior.candidate_edition_id == candidate.edition_id
                    and prior.status == "ACTIVE"
                ):
                    retired = prior.model_copy(deep=True)
                    retired.status = "WITHDRAWN"
                    retired.withdrawn_at = self._now()
                    decisions[prior_id] = retired
            decision_id = self._alloc("decision_seq", "dec_", 3, decisions)
            updated_line = line.model_copy(deep=True)
            resulting_version: Optional[int] = None
            if decision_value == "APPROVED":
                next_number = line.current_version_number + 1
                alternates = list(current.alternate_edition_ids)
                if candidate.edition_id not in alternates:
                    alternates.append(candidate.edition_id)
                version = AdoptionVersion(
                    version_number=next_number,
                    issued_at=self._now(),
                    reason_code="ALTERNATE-APPROVED",
                    note=evidence,
                    requirement_status=current.requirement_status,
                    sections=list(current.sections),
                    adopted_edition_id=current.adopted_edition_id,
                    alternate_edition_approved=True,
                    alternate_edition_ids=alternates,
                    supersedes_version_number=current.version_number,
                )
                updated_line.versions.append(version)
                updated_line.current_version_number = next_number
                resulting_version = next_number
            record = AlternateDecision(
                decision_id=decision_id,
                adoption_id=line.adoption_id,
                candidate_edition_id=candidate.edition_id,
                decision=decision_value,
                evidence_note=evidence,
                decided_at=self._now(),
                resulting_version_number=resulting_version,
                status="ACTIVE",
            )
            decisions[decision_id] = record
            for prior_id, prior in list(decisions.items()):
                if (
                    prior.adoption_id == line.adoption_id
                    and prior.candidate_edition_id == candidate.edition_id
                    and prior.status == "WITHDRAWN"
                    and prior.superseded_by_decision_id is None
                    and prior_id != decision_id
                ):
                    linked = prior.model_copy(deep=True)
                    linked.superseded_by_decision_id = decision_id
                    decisions[prior_id] = linked
            candidate_state = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "adoption_lines": {
                        **self.config.adoption_lines,
                        line.adoption_id: updated_line,
                    },
                    "alternate_decisions": decisions,
                }
            )
            self.config = candidate_state
            return {
                "decision": self._decision_payload(record),
                "adoption_line": self._adoption_read(updated_line),
            }
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def withdraw_adoption_line(self, adoption_id: str, reason_code: str, note: str) -> dict:
        """Retire an adoption line when a course is cancelled or the line was opened in error.

        A terminal version is issued, so every earlier version and decision stays readable
        while no edition is sellable for the course afterwards. The term and course key is
        freed for a fresh line.

        Args:
            adoption_id: Active adoption line to withdraw, e.g. adp_002.
            reason_code: COURSE-CANCELLED or OPENED-IN-ERROR.
            note: Mandatory explanation, e.g. BIOL 201 dropped for FA26.

        Returns:
            The withdrawn adoption read with adoption_status WITHDRAWN, the terminal
            version's reason and note, and every alternate decision with its status.
        """
        try:
            line = self._line(_require_text(adoption_id, "adoption_id"))
            reason_code = _require_text(reason_code, "reason_code")
            note = _require_text(note, "note")
            if line.status != "ACTIVE":
                _refuse(
                    "ADOPTION_WITHDRAWN",
                    "The adoption line is already withdrawn.",
                    "adoption_id",
                )
            if reason_code not in ("COURSE-CANCELLED", "OPENED-IN-ERROR"):
                _refuse(
                    "INVALID_REASON_CODE",
                    "reason_code must be COURSE-CANCELLED or OPENED-IN-ERROR.",
                    "reason_code",
                )
            current = self._current_version(line)
            next_number = line.current_version_number + 1
            version = AdoptionVersion(
                version_number=next_number,
                issued_at=self._now(),
                reason_code=reason_code,
                note=note,
                requirement_status=current.requirement_status,
                sections=list(current.sections),
                adopted_edition_id=current.adopted_edition_id,
                alternate_edition_approved=False,
                alternate_edition_ids=[],
                supersedes_version_number=current.version_number,
            )
            updated = line.model_copy(deep=True)
            updated.versions.append(version)
            updated.current_version_number = next_number
            updated.status = "WITHDRAWN"
            updated.withdrawn_at = self._now()
            decisions = dict(self.config.alternate_decisions)
            for decision_id, decision in list(decisions.items()):
                if (
                    decision.adoption_id == line.adoption_id
                    and decision.decision == "APPROVED"
                    and decision.status == "ACTIVE"
                ):
                    retired = decision.model_copy(deep=True)
                    retired.status = "WITHDRAWN"
                    retired.withdrawn_at = self._now()
                    decisions[decision_id] = retired
            candidate_state = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "adoption_lines": {**self.config.adoption_lines, line.adoption_id: updated},
                    "alternate_decisions": decisions,
                }
            )
            self.config = candidate_state
            return self._adoption_read(updated)
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def save_adoption_draft(
        self,
        draft_id: Optional[str] = None,
        term_code: Optional[str] = None,
        course_code: Optional[str] = None,
        adopted_edition_id: Optional[str] = None,
        requirement_status: Optional[str] = None,
        sections: Optional[List[str]] = None,
        alternate_edition_approved: Optional[bool] = None,
        alternate_edition_ids: Optional[List[str]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Stage an unsent adoption line without consuming an adoption id or version.

        Every supplied term, course and edition reference is validated immediately, but
        nothing is published: no adoption id or version number is consumed and no read used
        by the buyer changes. Supply draft_id to merge into an existing draft.

        Args:
            draft_id: Existing draft to update, e.g. dft_001; omit to create a new draft.
            term_code: Staged term code from get_reference_data, e.g. FA26.
            course_code: Staged course code from get_reference_data, e.g. MATH 121.
            adopted_edition_id: Staged primary edition id.
            requirement_status: Staged REQUIRED, RECOMMENDED or OPTIONAL.
            sections: Staged section list, or [ALL].
            alternate_edition_approved: Staged alternate-approval flag, default false.
            alternate_edition_ids: Staged alternate editions; non-empty when the flag is true.
            note: Staged note carried onto the opening version.

        Returns:
            The draft record with its draft_id, staged fields and refreshed saved_at, plus
            consumes_adoption_id false so the caller knows nothing was published.
        """
        try:
            draft_id = _require_optional_text(draft_id, "draft_id")
            term_code = _require_optional_text(term_code, "term_code")
            course_code = _require_optional_text(course_code, "course_code")
            adopted_edition_id = _require_optional_text(adopted_edition_id, "adopted_edition_id")
            requirement_status = _require_optional_text(requirement_status, "requirement_status")
            note = _require_optional_text(note, "note")
            if term_code is not None and _term_label(term_code) is None:
                _refuse(
                    "UNKNOWN_TERM_CODE",
                    "term_code must be one of the reference term codes.",
                    "term_code",
                )
            if course_code is not None and _course_title(course_code) is None:
                _refuse(
                    "UNKNOWN_COURSE_CODE",
                    "course_code must be one of the reference course codes.",
                    "course_code",
                )
            if requirement_status is not None and requirement_status not in REQUIREMENT_STATUSES:
                _refuse(
                    "INVALID_REQUIREMENT_STATUS",
                    "requirement_status must be REQUIRED, RECOMMENDED or OPTIONAL.",
                    "requirement_status",
                )
            existing = None
            if draft_id is not None:
                existing = self.config.adoption_drafts.get(draft_id)
                if existing is None:
                    _refuse(
                        "UNKNOWN_DRAFT",
                        "No adoption draft exists with that reference.",
                        "draft_id",
                    )
            if adopted_edition_id is not None:
                edition = self._edition(adopted_edition_id)
                if edition.status == "WITHDRAWN":
                    _refuse(
                        "EDITION_WITHDRAWN",
                        "A withdrawn edition cannot be staged as the adopted edition.",
                        "adopted_edition_id",
                    )
            staged_alternates: Optional[List[str]] = (
                None
                if alternate_edition_ids is None
                else _require_str_list(alternate_edition_ids, "alternate_edition_ids")
            )
            approved = False
            if alternate_edition_approved is not None:
                approved = _require_bool(alternate_edition_approved, "alternate_edition_approved")
            staged_sections: Optional[List[str]] = (
                None if sections is None else _require_str_list(sections, "sections")
            )
            # Merge the supplied fields over the staged draft (or over the defaults) and
            # validate the complete result BEFORE allocating an id or touching state.
            merged_term = (
                term_code if term_code is not None else (None if existing is None else existing.term_code)
            )
            merged_course = (
                course_code
                if course_code is not None
                else (None if existing is None else existing.course_code)
            )
            merged_edition = (
                adopted_edition_id
                if adopted_edition_id is not None
                else (None if existing is None else existing.adopted_edition_id)
            )
            merged_status = (
                requirement_status
                if requirement_status is not None
                else (None if existing is None else existing.requirement_status)
            )
            merged_sections = (
                staged_sections
                if staged_sections is not None
                else ([] if existing is None else list(existing.sections))
            )
            merged_approved = (
                approved
                if alternate_edition_approved is not None
                else (False if existing is None else existing.alternate_edition_approved)
            )
            merged_alternates = (
                staged_alternates
                if staged_alternates is not None
                else ([] if existing is None else list(existing.alternate_edition_ids))
            )
            merged_note = note if note is not None else (None if existing is None else existing.note)
            if merged_approved:
                if not merged_alternates:
                    _refuse(
                        "ALTERNATES_WITHOUT_APPROVAL",
                        "alternate_edition_approved is true but alternate_edition_ids is empty.",
                        "alternate_edition_ids",
                    )
                for alternate in merged_alternates:
                    candidate_edition = self._edition(alternate)
                    if candidate_edition.status == "WITHDRAWN":
                        _refuse(
                            "EDITION_WITHDRAWN",
                            f"Alternate edition {alternate} is withdrawn.",
                            "alternate_edition_ids",
                        )
            elif merged_alternates:
                _refuse(
                    "ALTERNATES_WITHOUT_APPROVAL",
                    "alternate_edition_approved is false but alternate_edition_ids were "
                    "supplied.",
                    "alternate_edition_ids",
                )
            if existing is None:
                new_id = self._alloc(
                    "draft_seq", "dft_", 3, self.config.adoption_drafts
                )
                draft = AdoptionDraft(
                    draft_id=new_id,
                    term_code=merged_term,
                    course_code=merged_course,
                    adopted_edition_id=merged_edition,
                    requirement_status=merged_status,
                    sections=merged_sections,
                    alternate_edition_approved=merged_approved,
                    alternate_edition_ids=merged_alternates,
                    note=merged_note,
                    saved_at=self._now(),
                )
            else:
                draft = existing.model_copy(deep=True)
                draft.term_code = merged_term
                draft.course_code = merged_course
                draft.adopted_edition_id = merged_edition
                draft.requirement_status = merged_status
                draft.sections = merged_sections
                draft.alternate_edition_approved = merged_approved
                draft.alternate_edition_ids = merged_alternates
                draft.note = merged_note
                draft.saved_at = self._now()
            candidate_state = CourseShelfState(
                **{
                    **self.config.model_dump(),
                    "adoption_drafts": {
                        **self.config.adoption_drafts,
                        draft.draft_id: draft,
                    },
                }
            )
            self.config = candidate_state
            payload = self._draft_payload(draft)
            payload["consumes_adoption_id"] = False
            return payload
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def list_adoption_drafts(self) -> dict:
        """List the unsent adoption drafts held by the coordinator.

        Drafts never appear in the adoption reads the buyer uses.

        Returns:
            total_count and draft rows in ascending draft_id order, each with its staged
            term, course, edition, requirement, sections, alternate flag and saved_at.
        """
        try:
            rows = [
                self._draft_payload(draft)
                for draft in sorted(
                    self.config.adoption_drafts.values(), key=lambda row: row.draft_id
                )
            ]
            return {"total_count": len(rows), "drafts": rows}
        except CourseShelfRefusal as err:
            return err.envelope()

    @tool
    def discard_adoption_draft(self, draft_id: str) -> dict:
        """Throw away a staged adoption draft, consuming no adoption id or version.

        Args:
            draft_id: Draft to discard, e.g. dft_001, from save_adoption_draft or
                list_adoption_drafts.

        Returns:
            The draft_id with discarded true and null consumed_adoption_id and
            consumed_version_number; the term and course key stays free.
        """
        try:
            draft_id = _require_text(draft_id, "draft_id")
            if draft_id not in self.config.adoption_drafts:
                _refuse(
                    "UNKNOWN_DRAFT",
                    "No adoption draft exists with that reference.",
                    "draft_id",
                )
            remaining = {
                key: value
                for key, value in self.config.adoption_drafts.items()
                if key != draft_id
            }
            candidate_state = CourseShelfState(
                **{**self.config.model_dump(), "adoption_drafts": remaining}
            )
            self.config = candidate_state
            return {
                "draft_id": draft_id,
                "discarded": True,
                "consumed_adoption_id": None,
                "consumed_version_number": None,
            }
        except CourseShelfRefusal as err:
            return err.envelope()


TOOL_CLASS = CourseShelf

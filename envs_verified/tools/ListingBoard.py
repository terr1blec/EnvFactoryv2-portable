"""ListingBoard - Kestrel Property Management's versioned rental-listing registry."""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from functools import wraps
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


OPENING_TIME = "2026-07-20T14:00:00+00:00"

NEIGHBORHOODS: List[str] = ["Marquette", "Wingra"]
PROPERTIES: Dict[str, Dict[str, str]] = {
    "MARQUETTE_LOFTS": {"property_name": "Marquette Lofts", "neighborhood_name": "Marquette"},
    "WINGRA_TERRACE": {"property_name": "Wingra Terrace", "neighborhood_name": "Wingra"},
}
LEASE_TERM_OPTIONS: List[int] = [12]
LISTING_STATUSES: List[str] = ["published", "withdrawn"]
DRAFT_STATUSES: List[str] = ["open", "published", "discarded"]
VERSION_REASON_CODES: List[str] = [
    "initial_publication",
    "rent_change",
    "deposit_change",
    "availability_change",
    "term_change",
    "unit_correction",
    "neighborhood_correction",
    "description_correction",
    "listing_error",
    "reinstated",
]
REVISION_REASON_CODES: List[str] = [
    "rent_change",
    "deposit_change",
    "availability_change",
    "term_change",
    "unit_correction",
    "neighborhood_correction",
    "description_correction",
    "listing_error",
]
WITHDRAWAL_REASON_CODES: List[str] = ["leased", "owner_withdrew", "listing_error", "under_renovation"]
CURRENCY = "USD"
AMOUNT_DECIMALS = 2
TIME_ZONE = "America/Chicago"

ListingStatus = Literal["published", "withdrawn"]
DraftStatus = Literal["open", "published", "discarded"]
PropertyCode = Literal["MARQUETTE_LOFTS", "WINGRA_TERRACE"]
NeighborhoodName = Literal["Marquette", "Wingra"]
VersionReasonCode = Literal[
    "initial_publication",
    "rent_change",
    "deposit_change",
    "availability_change",
    "term_change",
    "unit_correction",
    "neighborhood_correction",
    "description_correction",
    "listing_error",
    "reinstated",
]
WithdrawalReasonCode = Literal["leased", "owner_withdrew", "listing_error", "under_renovation"]


class Listing(BaseModel):
    """Registry identity of one rental listing; peers cite it as reference plus version."""

    listing_reference: str = Field(description="Permanent opaque reference L-<year>-<4-digit sequence>, minted once at publication.")
    listing_status: ListingStatus = Field(description="'published' (searchable and publicly readable) or 'withdrawn'.")
    current_version_number: int = Field(ge=1, description="Highest published version number.")
    internal_notes: Optional[str] = Field(default=None, description="Agent-private remarks; never versioned and never public.")
    withdrawal_reason_code: Optional[WithdrawalReasonCode] = Field(default=None, description="Catalog reason for the current withdrawal; retained after reinstatement.")
    withdrawal_note: Optional[str] = Field(default=None, description="Operator-only withdrawal detail; retained after reinstatement.")
    withdrawn_at_utc: Optional[str] = Field(default=None, description="Instant of the current withdrawal, UTC ISO-8601; cleared on reinstatement.")
    created_at_utc: str = Field(description="Publication instant, UTC ISO-8601.")
    updated_at_utc: str = Field(description="Instant of the last lifecycle, version or note change, UTC ISO-8601.")


class ListingVersion(BaseModel):
    """Immutable terms snapshot; the only carrier of citable listing terms."""

    version_key: str = Field(description="Storage key '<listing_reference>#<version_number>'.")
    listing_reference: str = Field(description="Parent listing reference.")
    version_number: int = Field(ge=1, description="1-based, contiguous, strictly increasing per listing.")
    published_at_utc: str = Field(description="Instant the version was written, UTC ISO-8601.")
    property_code: PropertyCode = Field(description="Portfolio key driving property_name and neighborhood_name.")
    property_name: str = Field(description="Display name derived from property_code.")
    unit_code: str = Field(description="Unit identifier as advertised, e.g. '4C'.")
    neighborhood_name: NeighborhoodName = Field(description="Neighborhood derived from property_code, exact catalog spelling.")
    monthly_rent_usd: float = Field(gt=0, description="Advertised monthly rent in USD, two decimals.")
    deposit_usd: float = Field(ge=0, description="Advertised security deposit in USD, two decimals; a stated term.")
    available_date: str = Field(description="America/Chicago calendar date YYYY-MM-DD with no time component.")
    lease_term_months: int = Field(ge=1, description="Whole-month term from the catalog (currently 12).")
    public_description: Optional[str] = Field(default=None, description="Advertised description shown publicly.")
    version_reason_code: VersionReasonCode = Field(description="Catalog reason code for this version.")
    change_summary: str = Field(description="What this version changed.")
    supersedes_version_number: Optional[int] = Field(default=None, description="Version replaced by this one, or null on version 1.")


class ListingDraft(BaseModel):
    """Unsent staging record; has no listing reference and is never public."""

    draft_id: str = Field(description="Identifier DRF-<4-digit sequence>, unique and never reused.")
    draft_status: DraftStatus = Field(description="'open', 'published' or 'discarded'.")
    property_code: PropertyCode = Field(description="Catalog property key.")
    property_name: str = Field(description="Display name derived from property_code.")
    unit_code: str = Field(description="Unit identifier being prepared.")
    neighborhood_name: NeighborhoodName = Field(description="Neighborhood derived from property_code.")
    monthly_rent_usd: float = Field(gt=0, description="Proposed rent in USD, two decimals.")
    deposit_usd: float = Field(ge=0, description="Proposed deposit in USD, two decimals.")
    available_date: str = Field(description="Proposed availability date, YYYY-MM-DD.")
    lease_term_months: int = Field(ge=1, description="Proposed term from the catalog.")
    public_description: Optional[str] = Field(default=None, description="Proposed advertised description.")
    internal_notes: Optional[str] = Field(default=None, description="Private notes copied to the listing at publication.")
    published_listing_reference: Optional[str] = Field(default=None, description="Listing this draft became, or null while open or discarded.")
    created_at_utc: str = Field(description="Creation instant, UTC ISO-8601.")
    updated_at_utc: str = Field(description="Instant of the last edit, discard or publication, UTC ISO-8601.")


def _opening_fixtures():
    specs = [
        ("L-2026-0142", "MARQUETTE_LOFTS", "4C", 1845.0, 1845.0, "2026-08-15"),
        ("L-2026-0149", "WINGRA_TERRACE", "2A", 1720.0, 1720.0, "2026-08-01"),
    ]
    listings: Dict[str, Listing] = {}
    versions: Dict[str, ListingVersion] = {}
    for reference, code, unit, rent, deposit, available in specs:
        info = PROPERTIES[code]
        listings[reference] = Listing(
            listing_reference=reference,
            listing_status="published",
            current_version_number=1,
            internal_notes=None,
            withdrawal_reason_code=None,
            withdrawal_note=None,
            withdrawn_at_utc=None,
            created_at_utc=OPENING_TIME,
            updated_at_utc=OPENING_TIME,
        )
        key = "{}#1".format(reference)
        versions[key] = ListingVersion(
            version_key=key,
            listing_reference=reference,
            version_number=1,
            published_at_utc=OPENING_TIME,
            property_code=code,
            property_name=info["property_name"],
            unit_code=unit,
            neighborhood_name=info["neighborhood_name"],
            monthly_rent_usd=rent,
            deposit_usd=deposit,
            available_date=available,
            lease_term_months=12,
            public_description=None,
            version_reason_code="initial_publication",
            change_summary="Initial publication of {} Unit {}.".format(info["property_name"], unit),
            supersedes_version_number=None,
        )
    return listings, versions


class MainModel(BaseModel):
    """Complete ListingBoard state."""

    current_time: str = Field(default=OPENING_TIME, description="Current instant, UTC ISO-8601; the only clock the registry reads.")
    local_utc_offset_minutes: int = Field(default=-300, description="Offset from UTC for the America/Chicago local date, in minutes.")
    listing_seq: int = Field(default=149, ge=0, description="Last issued listing reference sequence number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft sequence number.")
    listings: Dict[str, Listing] = Field(default_factory=lambda: _opening_fixtures()[0], description="Registry listings keyed by listing_reference.")
    listing_versions: Dict[str, ListingVersion] = Field(default_factory=lambda: _opening_fixtures()[1], description="Immutable versions keyed by '<listing_reference>#<version_number>'.")
    drafts: Dict[str, ListingDraft] = Field(default_factory=dict, description="Listing drafts keyed by draft_id.")


DATABASE_SCHEMA = [Listing, ListingVersion, ListingDraft, MainModel]

AUTHORING_POLICY = {
    "seed": ["/listings", "/listing_versions", "/drafts"],
    "advance": [],
    "protected": [
        "/listings/*/listing_reference",
        "/listings/*/created_at_utc",
        "/listing_versions/*/listing_reference",
        "/listing_versions/*/version_number",
        "/drafts/*/draft_id",
        "/drafts/*/created_at_utc",
    ],
    "collections": {
        "/listings": {
            "key": "listing_reference",
            "counter": "/listing_seq",
            "counter_prefix": "L-2026-",
            "counter_offset": 0,
        },
        "/listing_versions": {"key": "version_key"},
        "/drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-",
            "counter_offset": 0,
        },
    },
}


def _fail(message: str) -> None:
    raise ValueError(message)


def _amount_decimal(value) -> Optional[Decimal]:
    """Normalize one JSON number to an exact two-decimal USD amount, or None when it is not one.

    Every accepted payload takes this single deterministic path: the number is read through its
    decimal text form, so the JSON integer 1845 and the JSON float 1845.0 are decided identically,
    and quantization runs under a private decimal context rather than the process-wide one.
    """
    if isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not dec.is_finite():
        return None
    if -dec.as_tuple().exponent > AMOUNT_DECIMALS:
        return None
    with localcontext() as ctx:
        ctx.prec = 40
        ctx.rounding = ROUND_HALF_UP
        try:
            return dec.quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            return None


def _amount_ok(value, positive: bool) -> bool:
    dec = _amount_decimal(value)
    if dec is None:
        return False
    return dec > 0 if positive else dec >= 0


def _date_ok(value) -> bool:
    if not isinstance(value, str) or len(value) != 10:
        return False
    if value[4] != "-" or value[7] != "-":
        return False
    if not (value[:4].isdigit() and value[5:7].isdigit() and value[8:].isdigit()):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the listing registry."""
    listings = after.get("listings") or {}
    versions = after.get("listing_versions") or {}
    drafts = after.get("drafts") or {}
    old_listings = before.get("listings") or {}
    old_versions = before.get("listing_versions") or {}
    old_drafts = before.get("drafts") or {}

    for reference in old_listings:
        if reference not in listings:
            _fail("Listing {} cannot be deleted; withdrawal keeps it readable.".format(reference))
    for key in old_versions:
        if key not in versions:
            _fail("Version {} cannot be deleted; earlier versions stay resolvable.".format(key))
        if versions[key] != old_versions[key]:
            _fail("Version {} is immutable; write a new numbered version instead.".format(key))
    for draft_id in old_drafts:
        if draft_id not in drafts:
            _fail("Draft {} cannot be deleted; set draft_status to 'discarded' instead.".format(draft_id))

    for reference, row in listings.items():
        if row.get("listing_reference") != reference:
            _fail("Listing stored under {} must carry listing_reference '{}', not '{}'.".format(reference, reference, row.get("listing_reference")))
        status = row.get("listing_status")
        if status not in LISTING_STATUSES:
            _fail("Listing {} listing_status must be one of {}.".format(reference, LISTING_STATUSES))
        number = row.get("current_version_number")
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            _fail("Listing {} current_version_number must be an integer >= 1.".format(reference))
        if "{}#{}".format(reference, number) not in versions:
            _fail("Listing {} points at current_version_number {} but no such version exists; publish that version or lower the pointer.".format(reference, number))
        if status == "withdrawn":
            if row.get("withdrawal_reason_code") not in WITHDRAWAL_REASON_CODES:
                _fail("Withdrawn listing {} needs withdrawal_reason_code one of {}.".format(reference, WITHDRAWAL_REASON_CODES))
            if not row.get("withdrawn_at_utc"):
                _fail("Withdrawn listing {} needs withdrawn_at_utc set.".format(reference))
        elif row.get("withdrawn_at_utc") is not None:
            _fail("Published listing {} must have withdrawn_at_utc null; reinstatement clears it.".format(reference))

    numbers_by_listing: Dict[str, List[int]] = {}
    for key, row in versions.items():
        reference = row.get("listing_reference")
        number = row.get("version_number")
        if reference not in listings:
            _fail("Version {} cites listing {} which is not in the registry.".format(key, reference))
        if key != "{}#{}".format(reference, number):
            _fail("Version stored under {} must be keyed '<listing_reference>#<version_number>', i.e. '{}#{}'.".format(key, reference, number))
        info = PROPERTIES.get(row.get("property_code"))
        if info is None:
            _fail("Version {} property_code must be one of {}.".format(key, sorted(PROPERTIES)))
        if row.get("property_name") != info["property_name"]:
            _fail("Version {} property_name must be '{}' for property_code {}.".format(key, info["property_name"], row.get("property_code")))
        if row.get("neighborhood_name") != info["neighborhood_name"]:
            _fail("Version {} neighborhood_name must be '{}' for property_code {}.".format(key, info["neighborhood_name"], row.get("property_code")))
        if not _amount_ok(row.get("monthly_rent_usd"), True):
            _fail("Version {} monthly_rent_usd must be a USD amount greater than 0 with at most 2 decimals.".format(key))
        if not _amount_ok(row.get("deposit_usd"), False):
            _fail("Version {} deposit_usd must be a USD amount of 0 or more with at most 2 decimals.".format(key))
        if not _date_ok(row.get("available_date")):
            _fail("Version {} available_date must be a YYYY-MM-DD calendar date.".format(key))
        if row.get("lease_term_months") not in LEASE_TERM_OPTIONS:
            _fail("Version {} lease_term_months must be one of {}.".format(key, LEASE_TERM_OPTIONS))
        expected_supersedes = None if number == 1 else number - 1
        if row.get("supersedes_version_number") != expected_supersedes:
            _fail("Version {} supersedes_version_number must be {}.".format(key, expected_supersedes))
        numbers_by_listing.setdefault(reference, []).append(number)

    for reference, numbers in numbers_by_listing.items():
        numbers.sort()
        if numbers != list(range(1, len(numbers) + 1)):
            _fail("Listing {} version numbers must be contiguous from 1; found {}.".format(reference, numbers))
        if listings[reference].get("current_version_number") != numbers[-1]:
            _fail("Listing {} current_version_number must equal its highest published version {}.".format(reference, numbers[-1]))

    for draft_id, row in drafts.items():
        if row.get("draft_id") != draft_id:
            _fail("Draft stored under {} must carry draft_id '{}'.".format(draft_id, draft_id))
        status = row.get("draft_status")
        if status not in DRAFT_STATUSES:
            _fail("Draft {} draft_status must be one of {}.".format(draft_id, DRAFT_STATUSES))
        reference = row.get("published_listing_reference")
        if status == "published":
            if reference not in listings:
                _fail("Draft {} says it became listing {} which is not in the registry; accepted values are an existing listing_reference.".format(draft_id, reference))
        elif reference is not None:
            _fail("Draft {} is {} and must have published_listing_reference null.".format(draft_id, status))


class _Refusal(Exception):
    def __init__(self, code: str, message: str, field: str):
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


def _guard(fn):
    @wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            return fn(self, *args, **kwargs)
        except _Refusal as exc:
            return exc.payload

    return wrapper


class ListingBoard:
    """Kestrel Property Management's versioned rental-listing registry."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    def _install(self, **updates) -> None:
        """Validate the complete candidate state, then install it atomically."""
        candidate = self.config.model_copy(update=updates)
        candidate = MainModel(**candidate.model_dump())
        self.config = candidate

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    @staticmethod
    def _parse_instant(text: str) -> datetime:
        raw = str(text)
        try:
            parsed = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
        except ValueError:
            return datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _local_date(self) -> str:
        shifted = self._parse_instant(self.config.current_time) + timedelta(minutes=self.config.local_utc_offset_minutes)
        return shifted.date().isoformat()

    def _check_str(self, value, field: str) -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_argument", "{} must be a string.".format(field), field)
        return value

    def _opt_str(self, value, field: str) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise _Refusal("invalid_argument", "{} must be a string or null.".format(field), field)
        return value

    def _check_money(self, value, field: str, positive: bool) -> float:
        dec = _amount_decimal(value)
        if dec is None:
            raise _Refusal(
                "invalid_amount",
                "{} must be a finite number of USD with at most {} decimal places, e.g. 1845 or 1845.50.".format(field, AMOUNT_DECIMALS),
                field,
            )
        if positive and dec <= 0:
            raise _Refusal("invalid_amount", "{} must be greater than 0.".format(field), field)
        if not positive and dec < 0:
            raise _Refusal("invalid_amount", "{} must be 0 or greater.".format(field), field)
        return float(dec)

    def _check_date(self, value, field: str, not_before_local: bool) -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_available_date", "{} must be a calendar date in YYYY-MM-DD form.".format(field), field)
        if not _date_ok(value):
            raise _Refusal("invalid_available_date", "{} must be a real calendar date written exactly as YYYY-MM-DD.".format(field), field)
        if not_before_local and value < self._local_date():
            raise _Refusal(
                "invalid_available_date",
                "{} must be a calendar date on or after the current local date {}.".format(field, self._local_date()),
                field,
            )
        return value

    def _check_term(self, value) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("invalid_lease_term", "lease_term_months must be one of the catalog options {}.".format(LEASE_TERM_OPTIONS), "lease_term_months")
        if value not in LEASE_TERM_OPTIONS:
            raise _Refusal("invalid_lease_term", "lease_term_months must be one of the catalog options {}.".format(LEASE_TERM_OPTIONS), "lease_term_months")
        return value

    def _check_property(self, value) -> Dict[str, str]:
        if not isinstance(value, str) or value not in PROPERTIES:
            raise _Refusal("invalid_property_code", "property_code must be one of {}.".format(sorted(PROPERTIES)), "property_code")
        info = PROPERTIES[value]
        return {
            "property_code": value,
            "property_name": info["property_name"],
            "neighborhood_name": info["neighborhood_name"],
        }

    def _check_neighborhood(self, value) -> str:
        if not isinstance(value, str) or value not in NEIGHBORHOODS:
            raise _Refusal("invalid_neighborhood", "neighborhood_name must be one of {}.".format(NEIGHBORHOODS), "neighborhood_name")
        return value

    def _page_args(self, limit, offset):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 200:
            raise _Refusal("invalid_pagination", "limit must be an integer between 1 and 200.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise _Refusal("invalid_pagination", "offset must be an integer of 0 or more.", "offset")
        return limit, offset

    def _require_listing(self, listing_reference) -> Listing:
        if not isinstance(listing_reference, str):
            raise _Refusal("invalid_argument", "listing_reference must be a string.", "listing_reference")
        listing = self.config.listings.get(listing_reference)
        if listing is None:
            raise _Refusal(
                "listing_not_found",
                "No listing exists with reference '{}'; use list_listings to find valid references.".format(listing_reference),
                "listing_reference",
            )
        return listing

    def _require_version(self, listing_reference: str, version_number) -> ListingVersion:
        if isinstance(version_number, bool) or not isinstance(version_number, int):
            raise _Refusal("version_not_found", "version_number must be a positive integer.", "version_number")
        version = self.config.listing_versions.get("{}#{}".format(listing_reference, version_number))
        if version is None:
            listing = self.config.listings[listing_reference]
            raise _Refusal(
                "version_not_found",
                "Version {} has never been published for listing {}; the current version is {}.".format(
                    version_number, listing_reference, listing.current_version_number
                ),
                "version_number",
            )
        return version

    def _versions_for(self, listing_reference: str) -> List[ListingVersion]:
        rows = [v for v in self.config.listing_versions.values() if v.listing_reference == listing_reference]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _next_listing_reference(self) -> str:
        highest = 0
        for reference in self.config.listings:
            parts = reference.split("-")
            if len(parts) == 3 and parts[0] == "L" and parts[2].isdigit():
                highest = max(highest, int(parts[2]))
        candidate = highest + 1
        year = self._local_date()[:4]
        reference = "L-{}-{:04d}".format(year, candidate)
        while reference in self.config.listings:
            candidate += 1
            reference = "L-{}-{:04d}".format(year, candidate)
        return reference

    def _next_draft_id(self) -> str:
        highest = 0
        for draft_id in self.config.drafts:
            if draft_id.startswith("DRF-") and draft_id[4:].isdigit():
                highest = max(highest, int(draft_id[4:]))
        candidate = highest + 1
        draft_id = "DRF-{:04d}".format(candidate)
        while draft_id in self.config.drafts:
            candidate += 1
            draft_id = "DRF-{:04d}".format(candidate)
        return draft_id

    @staticmethod
    def _version_snapshot(version: ListingVersion) -> dict:
        return {
            "version_number": version.version_number,
            "published_at_utc": version.published_at_utc,
            "property_code": version.property_code,
            "property_name": version.property_name,
            "unit_code": version.unit_code,
            "neighborhood_name": version.neighborhood_name,
            "monthly_rent_usd": version.monthly_rent_usd,
            "deposit_usd": version.deposit_usd,
            "available_date": version.available_date,
            "lease_term_months": version.lease_term_months,
            "public_description": version.public_description,
            "version_reason_code": version.version_reason_code,
            "change_summary": version.change_summary,
            "supersedes_version_number": version.supersedes_version_number,
        }

    @staticmethod
    def _public_row(version: ListingVersion) -> dict:
        return {
            "listing_reference": version.listing_reference,
            "version_number": version.version_number,
            "property_name": version.property_name,
            "unit_code": version.unit_code,
            "neighborhood_name": version.neighborhood_name,
            "monthly_rent_usd": version.monthly_rent_usd,
            "deposit_usd": version.deposit_usd,
            "available_date": version.available_date,
            "lease_term_months": version.lease_term_months,
            "listing_status": "published",
        }

    @staticmethod
    def _draft_row(draft: ListingDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "draft_status": draft.draft_status,
            "property_code": draft.property_code,
            "property_name": draft.property_name,
            "unit_code": draft.unit_code,
            "neighborhood_name": draft.neighborhood_name,
            "monthly_rent_usd": draft.monthly_rent_usd,
            "deposit_usd": draft.deposit_usd,
            "available_date": draft.available_date,
            "lease_term_months": draft.lease_term_months,
            "public_description": draft.public_description,
            "internal_notes": draft.internal_notes,
            "published_listing_reference": draft.published_listing_reference,
            "created_at_utc": draft.created_at_utc,
            "updated_at_utc": draft.updated_at_utc,
        }

    def _standing(self, listing: Listing, version: ListingVersion) -> dict:
        is_current = version.version_number == listing.current_version_number
        return {
            "version_standing": "current" if is_current else "superseded",
            "superseded_by_version_number": None if is_current else version.version_number + 1,
            "listing_status": listing.listing_status,
            "is_quotable_as_current": bool(is_current and listing.listing_status == "published"),
        }

    # ------------------------------------------------------------------- tools
    @tool
    def get_catalogs(self) -> dict:
        """Return the closed vocabularies and fixed rules needed before any write.

        Returns the neighborhood names, portfolio properties, lease-term options, listing and
        draft statuses, version and withdrawal reason codes, and the USD / America-Chicago
        rules that every listing write must satisfy.
        """
        return {
            "neighborhoods": list(NEIGHBORHOODS),
            "properties": [
                {
                    "property_code": code,
                    "property_name": info["property_name"],
                    "neighborhood_name": info["neighborhood_name"],
                }
                for code, info in PROPERTIES.items()
            ],
            "lease_term_options": list(LEASE_TERM_OPTIONS),
            "listing_statuses": list(LISTING_STATUSES),
            "draft_statuses": list(DRAFT_STATUSES),
            "version_reason_codes": list(VERSION_REASON_CODES),
            "revision_reason_codes": list(REVISION_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "rules": {
                "currency": CURRENCY,
                "amount_decimals": AMOUNT_DECIMALS,
                "time_zone": TIME_ZONE,
                "available_date_format": "YYYY-MM-DD",
                "neighborhood_derivation": "neighborhood_name and property_name are derived from property_code and never caller-supplied.",
                "current_local_date": self._local_date(),
            },
        }

    @tool
    @_guard
    def search_listings(
        self,
        neighborhood_name: Optional[str] = None,
        property_code: Optional[str] = None,
        available_on_or_after: Optional[str] = None,
        available_on_or_before: Optional[str] = None,
        min_monthly_rent_usd: Optional[float] = None,
        max_monthly_rent_usd: Optional[float] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Search published listings at their current versions.

        Args:
            neighborhood_name: Exact catalog neighborhood ('Marquette' or 'Wingra').
            property_code: Portfolio property key ('MARQUETTE_LOFTS' or 'WINGRA_TERRACE').
            available_on_or_after: Inclusive lower bound on available_date, YYYY-MM-DD.
            available_on_or_before: Inclusive upper bound on available_date, YYYY-MM-DD.
            min_monthly_rent_usd: Inclusive minimum monthly rent in USD.
            max_monthly_rent_usd: Inclusive maximum monthly rent in USD.
            limit: Page size, 1-200; defaults to 20.
            offset: Number of matching rows to skip; defaults to 0.

        Returns:
            Page object with limit, offset, total, has_more and public-safe listing rows
            ordered by available_date then listing_reference. Withdrawn and draft listings never appear.
        """
        limit, offset = self._page_args(limit, offset)
        if neighborhood_name is not None:
            self._check_neighborhood(neighborhood_name)
        if property_code is not None:
            self._check_property(property_code)
        if available_on_or_after is not None:
            self._check_date(available_on_or_after, "available_on_or_after", False)
        if available_on_or_before is not None:
            self._check_date(available_on_or_before, "available_on_or_before", False)
        if min_monthly_rent_usd is not None:
            min_monthly_rent_usd = self._check_money(min_monthly_rent_usd, "min_monthly_rent_usd", False)
        if max_monthly_rent_usd is not None:
            max_monthly_rent_usd = self._check_money(max_monthly_rent_usd, "max_monthly_rent_usd", False)
        if (
            min_monthly_rent_usd is not None
            and max_monthly_rent_usd is not None
            and min_monthly_rent_usd > max_monthly_rent_usd
        ):
            raise _Refusal("invalid_rent_band", "min_monthly_rent_usd cannot exceed max_monthly_rent_usd.", "min_monthly_rent_usd")
        if (
            available_on_or_after is not None
            and available_on_or_before is not None
            and available_on_or_after > available_on_or_before
        ):
            raise _Refusal("invalid_date_range", "available_on_or_after cannot be after available_on_or_before.", "available_on_or_after")

        matches: List[ListingVersion] = []
        for listing in self.config.listings.values():
            if listing.listing_status != "published":
                continue
            version = self.config.listing_versions.get(
                "{}#{}".format(listing.listing_reference, listing.current_version_number)
            )
            if version is None:
                continue
            if neighborhood_name is not None and version.neighborhood_name != neighborhood_name:
                continue
            if property_code is not None and version.property_code != property_code:
                continue
            if available_on_or_after is not None and version.available_date < available_on_or_after:
                continue
            if available_on_or_before is not None and version.available_date > available_on_or_before:
                continue
            if min_monthly_rent_usd is not None and version.monthly_rent_usd < min_monthly_rent_usd:
                continue
            if max_monthly_rent_usd is not None and version.monthly_rent_usd > max_monthly_rent_usd:
                continue
            matches.append(version)
        matches.sort(key=lambda v: (v.available_date, v.listing_reference))
        total = len(matches)
        page = matches[offset:offset + limit]
        return {
            "limit": limit,
            "offset": offset,
            "total": total,
            "has_more": offset + limit < total,
            "listings": [self._public_row(v) for v in page],
        }

    @tool
    @_guard
    def get_public_listing(self, listing_reference: str) -> dict:
        """Read one listing's current version through the public-safe projection.

        Args:
            listing_reference: Permanent listing reference such as 'L-2026-0142'.

        Returns:
            Public fields of the current version (reference, version, property, unit,
            neighborhood, rent, deposit, availability, term, description) with is_publicly_readable.
            A withdrawn listing returns is_publicly_readable false and its withdrawal reason
            instead of failing; an unknown reference is refused with listing_not_found.
        """
        listing = self._require_listing(listing_reference)
        version = self.config.listing_versions.get(
            "{}#{}".format(listing.listing_reference, listing.current_version_number)
        )
        payload = {
            "listing_reference": listing.listing_reference,
            "version_number": version.version_number if version else listing.current_version_number,
            "property_name": version.property_name if version else None,
            "unit_code": version.unit_code if version else None,
            "neighborhood_name": version.neighborhood_name if version else None,
            "monthly_rent_usd": version.monthly_rent_usd if version else None,
            "deposit_usd": version.deposit_usd if version else None,
            "available_date": version.available_date if version else None,
            "lease_term_months": version.lease_term_months if version else None,
            "public_description": version.public_description if version else None,
            "listing_status": listing.listing_status,
            "is_publicly_readable": listing.listing_status == "published",
        }
        if listing.listing_status != "published":
            payload["withdrawal_reason_code"] = listing.withdrawal_reason_code
        return payload

    @tool
    @_guard
    def list_listings(
        self,
        listing_status: Optional[str] = None,
        neighborhood_name: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Browse registry listings, including withdrawn ones, for reference recovery.

        Args:
            listing_status: Optional filter, 'published' or 'withdrawn'.
            neighborhood_name: Optional exact catalog neighborhood filter.
            limit: Page size, 1-200; defaults to 20.
            offset: Number of matching rows to skip; defaults to 0.

        Returns:
            Page object with limit, offset, total, has_more and current-version summary rows
            ordered by listing_reference; each row carries listing_status, current_version_number
            and withdrawn_at_utc. Drafts never appear.
        """
        limit, offset = self._page_args(limit, offset)
        if listing_status is not None and listing_status not in LISTING_STATUSES:
            raise _Refusal(
                "invalid_listing_status",
                "listing_status must be one of {}.".format(LISTING_STATUSES),
                "listing_status",
            )
        if neighborhood_name is not None:
            self._check_neighborhood(neighborhood_name)

        rows = []
        for reference in sorted(self.config.listings):
            listing = self.config.listings[reference]
            version = self.config.listing_versions.get(
                "{}#{}".format(reference, listing.current_version_number)
            )
            if listing_status is not None and listing.listing_status != listing_status:
                continue
            if neighborhood_name is not None and (version is None or version.neighborhood_name != neighborhood_name):
                continue
            rows.append(
                {
                    "listing_reference": reference,
                    "listing_status": listing.listing_status,
                    "current_version_number": listing.current_version_number,
                    "property_name": version.property_name if version else None,
                    "unit_code": version.unit_code if version else None,
                    "neighborhood_name": version.neighborhood_name if version else None,
                    "monthly_rent_usd": version.monthly_rent_usd if version else None,
                    "deposit_usd": version.deposit_usd if version else None,
                    "available_date": version.available_date if version else None,
                    "withdrawn_at_utc": listing.withdrawn_at_utc,
                }
            )
        total = len(rows)
        return {
            "limit": limit,
            "offset": offset,
            "total": total,
            "has_more": offset + limit < total,
            "listings": rows[offset:offset + limit],
        }

    @tool
    @_guard
    def get_listing(self, listing_reference: str) -> dict:
        """Read one registry listing as the operator: identity, status, notes and current version.

        Args:
            listing_reference: Permanent listing reference such as 'L-2026-0142'.

        Returns:
            The listing's status, current_version_number, agent-only internal_notes, the current
            withdrawal record and a current-version terms summary; works for withdrawn listings too.
            An unknown reference is refused with listing_not_found.
        """
        listing = self._require_listing(listing_reference)
        version = self.config.listing_versions.get(
            "{}#{}".format(listing.listing_reference, listing.current_version_number)
        )
        return {
            "listing_reference": listing.listing_reference,
            "listing_status": listing.listing_status,
            "current_version_number": listing.current_version_number,
            "internal_notes": listing.internal_notes,
            "withdrawal_reason_code": listing.withdrawal_reason_code,
            "withdrawal_note": listing.withdrawal_note,
            "withdrawn_at_utc": listing.withdrawn_at_utc,
            "created_at_utc": listing.created_at_utc,
            "updated_at_utc": listing.updated_at_utc,
            "current_version": self._version_snapshot(version) if version else None,
        }

    @tool
    @_guard
    def get_listing_version(self, listing_reference: str, version_number: int) -> dict:
        """Read one exact immutable listing version, even after correction or withdrawal.

        Args:
            listing_reference: Permanent listing reference such as 'L-2026-0142'.
            version_number: The published version number cited by a peer, starting at 1.

        Returns:
            The full term snapshot (property, unit, neighborhood, rent, deposit, available_date,
            term, description, reason code) plus version_standing, superseded_by_version_number,
            listing_status and is_quotable_as_current. Unpublished versions are refused.
        """
        listing = self._require_listing(listing_reference)
        version = self._require_version(listing.listing_reference, version_number)
        payload = {
            "listing_reference": listing.listing_reference,
            "version_number": version.version_number,
        }
        payload.update(self._standing(listing, version))
        payload.update(
            {
                "property_code": version.property_code,
                "property_name": version.property_name,
                "unit_code": version.unit_code,
                "neighborhood_name": version.neighborhood_name,
                "monthly_rent_usd": version.monthly_rent_usd,
                "deposit_usd": version.deposit_usd,
                "available_date": version.available_date,
                "lease_term_months": version.lease_term_months,
                "public_description": version.public_description,
                "version_reason_code": version.version_reason_code,
                "change_summary": version.change_summary,
                "supersedes_version_number": version.supersedes_version_number,
                "published_at_utc": version.published_at_utc,
            }
        )
        return payload

    @tool
    @_guard
    def check_version_standing(self, listing_reference: str, version_number: int) -> dict:
        """Check whether a cited listing version may still be quoted as current.

        Args:
            listing_reference: Permanent listing reference such as 'L-2026-0149'.
            version_number: The version number a peer intends to quote.

        Returns:
            current_version_number, version_standing ('current' or 'superseded'),
            superseded_by_version_number, listing_status, is_quotable_as_current and the cited
            version's available_date and monthly_rent_usd. Unpublished versions are refused.
        """
        listing = self._require_listing(listing_reference)
        version = self._require_version(listing.listing_reference, version_number)
        payload = {
            "listing_reference": listing.listing_reference,
            "version_number": version.version_number,
            "current_version_number": listing.current_version_number,
        }
        payload.update(self._standing(listing, version))
        payload["available_date"] = version.available_date
        payload["monthly_rent_usd"] = version.monthly_rent_usd
        return payload

    @tool
    @_guard
    def list_listing_versions(
        self,
        listing_reference: str,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List every version of one listing, ascending, with reasons and derived standing.

        Args:
            listing_reference: Permanent listing reference such as 'L-2026-0142'.
            limit: Page size, 1-200; defaults to 20.
            offset: Number of versions to skip; defaults to 0.

        Returns:
            Object with limit, offset, total, has_more and version rows carrying version_number,
            reason code, change summary, supersedes/superseded links, standing and term snapshot.
            Withdrawn listings keep their full history.
        """
        limit, offset = self._page_args(limit, offset)
        listing = self._require_listing(listing_reference)
        versions = self._versions_for(listing.listing_reference)
        rows = []
        for version in versions:
            row = {
                "version_number": version.version_number,
                "published_at_utc": version.published_at_utc,
                "version_reason_code": version.version_reason_code,
                "change_summary": version.change_summary,
                "supersedes_version_number": version.supersedes_version_number,
            }
            row.update(self._standing(listing, version))
            row.update(
                {
                    "property_name": version.property_name,
                    "unit_code": version.unit_code,
                    "neighborhood_name": version.neighborhood_name,
                    "monthly_rent_usd": version.monthly_rent_usd,
                    "deposit_usd": version.deposit_usd,
                    "available_date": version.available_date,
                    "lease_term_months": version.lease_term_months,
                }
            )
            rows.append(row)
        total = len(rows)
        return {
            "listing_reference": listing.listing_reference,
            "limit": limit,
            "offset": offset,
            "total": total,
            "has_more": offset + limit < total,
            "versions": rows[offset:offset + limit],
        }

    def _validated_terms(
        self,
        property_code,
        unit_code,
        monthly_rent_usd,
        deposit_usd,
        available_date,
        lease_term_months,
        public_description,
        check_available_date: bool,
    ) -> dict:
        info = self._check_property(property_code)
        unit = self._check_str(unit_code, "unit_code")
        if not unit.strip():
            raise _Refusal("invalid_unit_code", "unit_code must be a non-blank unit identifier such as '4C'.", "unit_code")
        rent = self._check_money(monthly_rent_usd, "monthly_rent_usd", True)
        deposit = self._check_money(deposit_usd, "deposit_usd", False)
        available = self._check_date(available_date, "available_date", check_available_date)
        term = self._check_term(lease_term_months)
        description = self._opt_str(public_description, "public_description")
        return {
            "property_code": info["property_code"],
            "property_name": info["property_name"],
            "unit_code": unit,
            "neighborhood_name": info["neighborhood_name"],
            "monthly_rent_usd": rent,
            "deposit_usd": deposit,
            "available_date": available,
            "lease_term_months": term,
            "public_description": description,
        }

    def _require_open_draft(self, draft_id) -> ListingDraft:
        if not isinstance(draft_id, str):
            raise _Refusal("invalid_argument", "draft_id must be a string such as 'DRF-0001'.", "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            raise _Refusal(
                "draft_not_found",
                "No draft exists with id '{}'; use list_drafts to find valid draft ids.".format(draft_id),
                "draft_id",
            )
        if draft.draft_status != "open":
            detail = (
                "was already published as {}".format(draft.published_listing_reference)
                if draft.draft_status == "published"
                else "was discarded"
            )
            raise _Refusal(
                "draft_not_open",
                "Draft {} {} and can no longer be edited.".format(draft_id, detail),
                "draft_id",
            )
        return draft

    @tool
    @_guard
    def create_draft(
        self,
        property_code: str,
        unit_code: str,
        monthly_rent_usd: float,
        deposit_usd: float,
        available_date: str,
        lease_term_months: int,
        public_description: Optional[str] = None,
        internal_notes: Optional[str] = None,
    ) -> dict:
        """Create an unsent listing draft; nothing becomes citable until it is published.

        Args:
            property_code: Portfolio property key, 'MARQUETTE_LOFTS' or 'WINGRA_TERRACE'.
            unit_code: Unit identifier such as '4C'.
            monthly_rent_usd: Advertised monthly rent in USD, greater than 0, at most 2 decimals.
            deposit_usd: Advertised security deposit in USD, 0 or more, at most 2 decimals.
            available_date: Availability date, YYYY-MM-DD, not before the current local date.
            lease_term_months: Whole-month term from the catalog (12).
            public_description: Optional advertised description.
            internal_notes: Optional agent-private notes copied to the listing at publication.

        Returns:
            The new draft with draft_id DRF-<sequence>, draft_status 'open', derived property_name
            and neighborhood_name, and published_listing_reference null. Use update_draft to fix it,
            then publish_draft to mint a reference.
        """
        terms = self._validated_terms(
            property_code,
            unit_code,
            monthly_rent_usd,
            deposit_usd,
            available_date,
            lease_term_months,
            public_description,
            True,
        )
        notes = self._opt_str(internal_notes, "internal_notes")
        draft_id = self._next_draft_id()
        now = self._now()
        draft = ListingDraft(
            draft_id=draft_id,
            draft_status="open",
            property_code=terms["property_code"],
            property_name=terms["property_name"],
            unit_code=terms["unit_code"],
            neighborhood_name=terms["neighborhood_name"],
            monthly_rent_usd=terms["monthly_rent_usd"],
            deposit_usd=terms["deposit_usd"],
            available_date=terms["available_date"],
            lease_term_months=terms["lease_term_months"],
            public_description=terms["public_description"],
            internal_notes=notes,
            published_listing_reference=None,
            created_at_utc=now,
            updated_at_utc=now,
        )
        drafts = dict(self.config.drafts)
        drafts[draft_id] = draft
        self._install(drafts=drafts, draft_seq=int(draft_id[4:]))
        return self._draft_row(draft)

    @tool
    @_guard
    def update_draft(
        self,
        draft_id: str,
        property_code: Optional[str] = None,
        unit_code: Optional[str] = None,
        monthly_rent_usd: Optional[float] = None,
        deposit_usd: Optional[float] = None,
        available_date: Optional[str] = None,
        lease_term_months: Optional[int] = None,
        public_description: Optional[str] = None,
        internal_notes: Optional[str] = None,
    ) -> dict:
        """Correct an open draft in place before anything becomes citable.

        Args:
            draft_id: Draft identifier such as 'DRF-0001'.
            property_code: Replacement portfolio property key; property_name and neighborhood_name follow it.
            unit_code: Replacement unit identifier.
            monthly_rent_usd: Replacement monthly rent in USD, greater than 0.
            deposit_usd: Replacement deposit in USD, 0 or more.
            available_date: Replacement availability date, YYYY-MM-DD, not before the current local date.
            lease_term_months: Replacement whole-month term from the catalog (12).
            public_description: Replacement advertised description.
            internal_notes: Replacement agent-private notes.

        Returns:
            The updated draft with refreshed timestamps and derived fields, or a refusal such as
            draft_not_open, no_changes or invalid_available_date; no other draft field is altered.
        """
        draft = self._require_open_draft(draft_id)
        changes = {
            "property_code": draft.property_code if property_code is None else property_code,
            "unit_code": draft.unit_code if unit_code is None else unit_code,
            "monthly_rent_usd": draft.monthly_rent_usd if monthly_rent_usd is None else monthly_rent_usd,
            "deposit_usd": draft.deposit_usd if deposit_usd is None else deposit_usd,
            "available_date": draft.available_date if available_date is None else available_date,
            "lease_term_months": draft.lease_term_months if lease_term_months is None else lease_term_months,
            "public_description": draft.public_description if public_description is None else public_description,
        }
        terms = self._validated_terms(
            changes["property_code"],
            changes["unit_code"],
            changes["monthly_rent_usd"],
            changes["deposit_usd"],
            changes["available_date"],
            changes["lease_term_months"],
            changes["public_description"],
            available_date is not None,
        )
        notes = draft.internal_notes if internal_notes is None else self._check_str(internal_notes, "internal_notes")
        updated = draft.model_copy(
            update={
                "property_code": terms["property_code"],
                "property_name": terms["property_name"],
                "unit_code": terms["unit_code"],
                "neighborhood_name": terms["neighborhood_name"],
                "monthly_rent_usd": terms["monthly_rent_usd"],
                "deposit_usd": terms["deposit_usd"],
                "available_date": terms["available_date"],
                "lease_term_months": terms["lease_term_months"],
                "public_description": terms["public_description"],
                "internal_notes": notes,
            }
        )
        if updated == draft:
            raise _Refusal(
                "no_changes",
                "Draft {} already carries those terms; supply at least one different value.".format(draft_id),
                "draft_id",
            )
        updated = updated.model_copy(update={"updated_at_utc": self._now()})
        drafts = dict(self.config.drafts)
        drafts[draft_id] = updated
        self._install(drafts=drafts)
        return self._draft_row(updated)

    @tool
    @_guard
    def list_drafts(
        self,
        draft_status: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List listing drafts in creation order, including published and discarded ones.

        Args:
            draft_status: Optional filter, 'open', 'published' or 'discarded'.
            limit: Page size, 1-200; defaults to 20.
            offset: Number of drafts to skip; defaults to 0.

        Returns:
            Object with limit, offset, total, has_more and draft rows; a published draft reports
            draft_status 'published' and the listing reference it became. Drafts never appear in
            search_listings or get_public_listing.
        """
        limit, offset = self._page_args(limit, offset)
        if draft_status is not None and draft_status not in DRAFT_STATUSES:
            raise _Refusal(
                "invalid_draft_status",
                "draft_status must be one of {}.".format(DRAFT_STATUSES),
                "draft_status",
            )
        rows = [d for d in self.config.drafts.values() if draft_status is None or d.draft_status == draft_status]
        rows.sort(key=lambda d: (d.created_at_utc, d.draft_id))
        total = len(rows)
        return {
            "limit": limit,
            "offset": offset,
            "total": total,
            "has_more": offset + limit < total,
            "drafts": [self._draft_row(d) for d in rows[offset:offset + limit]],
        }

    @tool
    @_guard
    def discard_draft(self, draft_id: str) -> dict:
        """Retire an open draft without minting a listing reference.

        Args:
            draft_id: Draft identifier such as 'DRF-0001'; must still be 'open'.

        Returns:
            The draft with draft_status 'discarded', published_listing_reference null and the new
            updated_at_utc; it stays readable through list_drafts. Refused if the draft was already
            published or discarded.
        """
        draft = self._require_open_draft(draft_id)
        updated = draft.model_copy(update={"draft_status": "discarded", "updated_at_utc": self._now()})
        drafts = dict(self.config.drafts)
        drafts[draft_id] = updated
        self._install(drafts=drafts)
        return {
            "draft_id": updated.draft_id,
            "draft_status": updated.draft_status,
            "published_listing_reference": updated.published_listing_reference,
            "updated_at_utc": updated.updated_at_utc,
        }

    @tool
    @_guard
    def publish_draft(self, draft_id: str) -> dict:
        """Publish an open draft, minting the listing reference and immutable version 1.

        Args:
            draft_id: Draft identifier such as 'DRF-0001'; its stored terms are revalidated first.

        Returns:
            The new listing_reference in registry sequence, status 'published',
            current_version_number 1, the current version terms snapshot, and the consumed draft
            reporting draft_status 'published' with published_listing_reference set.
        """
        draft = self._require_open_draft(draft_id)
        terms = self._validated_terms(
            draft.property_code,
            draft.unit_code,
            draft.monthly_rent_usd,
            draft.deposit_usd,
            draft.available_date,
            draft.lease_term_months,
            draft.public_description,
            True,
        )
        now = self._now()
        reference = self._next_listing_reference()
        listing = Listing(
            listing_reference=reference,
            listing_status="published",
            current_version_number=1,
            internal_notes=draft.internal_notes,
            withdrawal_reason_code=None,
            withdrawal_note=None,
            withdrawn_at_utc=None,
            created_at_utc=now,
            updated_at_utc=now,
        )
        key = "{}#1".format(reference)
        version = ListingVersion(
            version_key=key,
            listing_reference=reference,
            version_number=1,
            published_at_utc=now,
            property_code=terms["property_code"],
            property_name=terms["property_name"],
            unit_code=terms["unit_code"],
            neighborhood_name=terms["neighborhood_name"],
            monthly_rent_usd=terms["monthly_rent_usd"],
            deposit_usd=terms["deposit_usd"],
            available_date=terms["available_date"],
            lease_term_months=terms["lease_term_months"],
            public_description=terms["public_description"],
            version_reason_code="initial_publication",
            change_summary="Initial publication of {} Unit {}.".format(terms["property_name"], terms["unit_code"]),
            supersedes_version_number=None,
        )
        consumed = draft.model_copy(
            update={
                "draft_status": "published",
                "published_listing_reference": reference,
                "updated_at_utc": now,
            }
        )
        listings = dict(self.config.listings)
        listings[reference] = listing
        versions = dict(self.config.listing_versions)
        versions[key] = version
        drafts = dict(self.config.drafts)
        drafts[draft_id] = consumed
        sequence = int(reference.split("-")[2])
        self._install(listings=listings, listing_versions=versions, drafts=drafts, listing_seq=sequence)
        return {
            "listing_reference": reference,
            "listing_status": listing.listing_status,
            "current_version_number": 1,
            "draft_id": consumed.draft_id,
            "draft_status": consumed.draft_status,
            "published_listing_reference": reference,
            "current_version": self._version_snapshot(version),
        }

    @tool
    @_guard
    def revise_listing(
        self,
        listing_reference: str,
        expected_current_version: int,
        version_reason_code: str,
        change_summary: str,
        property_code: Optional[str] = None,
        unit_code: Optional[str] = None,
        monthly_rent_usd: Optional[float] = None,
        deposit_usd: Optional[float] = None,
        available_date: Optional[str] = None,
        lease_term_months: Optional[int] = None,
        public_description: Optional[str] = None,
    ) -> dict:
        """Correct advertised terms as a new numbered version without rewriting earlier citations.

        Args:
            listing_reference: Permanent reference of a published listing, e.g. 'L-2026-0142'.
            expected_current_version: The version the caller last read; a mismatch is refused as stale.
            version_reason_code: Catalog revision reason such as 'rent_change' or 'unit_correction'.
            change_summary: Short operator statement of what changed; required and non-blank.
            property_code: Replacement portfolio property key; neighborhood follows it.
            unit_code: Replacement unit identifier.
            monthly_rent_usd: Replacement monthly rent in USD, greater than 0, at most 2 decimals.
            deposit_usd: Replacement deposit in USD, 0 or more, at most 2 decimals.
            available_date: Replacement availability date YYYY-MM-DD, not before the current local date.
            lease_term_months: Replacement whole-month term from the catalog (12).
            public_description: Replacement advertised description.

        Returns:
            The listing at its new current_version_number with the appended snapshot carrying
            supersedes_version_number; the earlier version stays readable but is superseded. Refused
            when stale, withdrawn, unchanged, or given a non-catalog reason code.
        """
        listing = self._require_listing(listing_reference)
        if listing.listing_status != "published":
            raise _Refusal(
                "listing_withdrawn",
                "Listing {} is withdrawn; reinstate_listing it before revising terms.".format(listing.listing_reference),
                "listing_reference",
            )
        if isinstance(expected_current_version, bool) or not isinstance(expected_current_version, int):
            raise _Refusal("invalid_argument", "expected_current_version must be an integer.", "expected_current_version")
        if expected_current_version != listing.current_version_number:
            raise _Refusal(
                "stale_version",
                "expected_current_version {} is not current; the listing is at version {}.".format(
                    expected_current_version, listing.current_version_number
                ),
                "expected_current_version",
            )
        if not isinstance(version_reason_code, str) or version_reason_code not in REVISION_REASON_CODES:
            raise _Refusal(
                "invalid_version_reason_code",
                "version_reason_code must be one of {}.".format(REVISION_REASON_CODES),
                "version_reason_code",
            )
        if not isinstance(change_summary, str) or not change_summary.strip():
            raise _Refusal("invalid_change_summary", "change_summary must be a non-blank description of the change.", "change_summary")
        if all(
            value is None
            for value in (
                property_code,
                unit_code,
                monthly_rent_usd,
                deposit_usd,
                available_date,
                lease_term_months,
                public_description,
            )
        ):
            raise _Refusal(
                "no_changes",
                "No term was supplied; revise_listing needs at least one changed term such as monthly_rent_usd.",
                "monthly_rent_usd",
            )
        current = self.config.listing_versions[
            "{}#{}".format(listing.listing_reference, listing.current_version_number)
        ]
        terms = self._validated_terms(
            current.property_code if property_code is None else property_code,
            current.unit_code if unit_code is None else unit_code,
            current.monthly_rent_usd if monthly_rent_usd is None else monthly_rent_usd,
            current.deposit_usd if deposit_usd is None else deposit_usd,
            current.available_date if available_date is None else available_date,
            current.lease_term_months if lease_term_months is None else lease_term_months,
            current.public_description if public_description is None else public_description,
            available_date is not None,
        )
        unchanged = (
            terms["property_code"] == current.property_code
            and terms["unit_code"] == current.unit_code
            and terms["monthly_rent_usd"] == current.monthly_rent_usd
            and terms["deposit_usd"] == current.deposit_usd
            and terms["available_date"] == current.available_date
            and terms["lease_term_months"] == current.lease_term_months
            and terms["public_description"] == current.public_description
        )
        if unchanged:
            raise _Refusal(
                "no_changes",
                "The supplied values match version {} exactly; no revision is needed.".format(current.version_number),
                "version_reason_code",
            )
        now = self._now()
        number = listing.current_version_number + 1
        key = "{}#{}".format(listing.listing_reference, number)
        version = ListingVersion(
            version_key=key,
            listing_reference=listing.listing_reference,
            version_number=number,
            published_at_utc=now,
            property_code=terms["property_code"],
            property_name=terms["property_name"],
            unit_code=terms["unit_code"],
            neighborhood_name=terms["neighborhood_name"],
            monthly_rent_usd=terms["monthly_rent_usd"],
            deposit_usd=terms["deposit_usd"],
            available_date=terms["available_date"],
            lease_term_months=terms["lease_term_months"],
            public_description=terms["public_description"],
            version_reason_code=version_reason_code,
            change_summary=change_summary,
            supersedes_version_number=current.version_number,
        )
        updated_listing = listing.model_copy(
            update={"current_version_number": number, "updated_at_utc": now}
        )
        listings = dict(self.config.listings)
        listings[listing.listing_reference] = updated_listing
        versions = dict(self.config.listing_versions)
        versions[key] = version
        self._install(listings=listings, listing_versions=versions)
        return {
            "listing_reference": updated_listing.listing_reference,
            "listing_status": updated_listing.listing_status,
            "current_version_number": number,
            "current_version": self._version_snapshot(version),
        }

    @tool
    @_guard
    def withdraw_listing(
        self,
        listing_reference: str,
        withdrawal_reason_code: str,
        withdrawal_note: Optional[str] = None,
    ) -> dict:
        """Take a published listing off the market while keeping its reference and versions readable.

        Args:
            listing_reference: Permanent reference of a published listing, e.g. 'L-2026-0142'.
            withdrawal_reason_code: Catalog reason, 'leased', 'owner_withdrew', 'listing_error'
                or 'under_renovation'.
            withdrawal_note: Optional operator-only detail; never shown publicly.

        Returns:
            The listing with listing_status 'withdrawn', its withdrawal reason, note and
            withdrawn_at_utc, and current_version_number unchanged because withdrawal writes no
            version. It leaves search_listings and the public read; already-withdrawn is refused.
        """
        listing = self._require_listing(listing_reference)
        if listing.listing_status == "withdrawn":
            raise _Refusal(
                "listing_withdrawn",
                "Listing {} is already withdrawn; reinstate_listing it before withdrawing again.".format(
                    listing.listing_reference
                ),
                "listing_reference",
            )
        if not isinstance(withdrawal_reason_code, str) or withdrawal_reason_code not in WITHDRAWAL_REASON_CODES:
            raise _Refusal(
                "invalid_withdrawal_reason_code",
                "withdrawal_reason_code must be one of {}.".format(WITHDRAWAL_REASON_CODES),
                "withdrawal_reason_code",
            )
        note = self._opt_str(withdrawal_note, "withdrawal_note")
        now = self._now()
        updated_listing = listing.model_copy(
            update={
                "listing_status": "withdrawn",
                "withdrawal_reason_code": withdrawal_reason_code,
                "withdrawal_note": note,
                "withdrawn_at_utc": now,
                "updated_at_utc": now,
            }
        )
        listings = dict(self.config.listings)
        listings[listing.listing_reference] = updated_listing
        self._install(listings=listings)
        return {
            "listing_reference": updated_listing.listing_reference,
            "listing_status": updated_listing.listing_status,
            "current_version_number": updated_listing.current_version_number,
            "withdrawal_reason_code": updated_listing.withdrawal_reason_code,
            "withdrawal_note": updated_listing.withdrawal_note,
            "withdrawn_at_utc": updated_listing.withdrawn_at_utc,
        }

    @tool
    @_guard
    def reinstate_listing(self, listing_reference: str, change_summary: str) -> dict:
        """Return a withdrawn listing to the market as a new numbered version.

        Args:
            listing_reference: Permanent reference of a withdrawn listing, e.g. 'L-2026-0142'.
            change_summary: Short operator statement of why it is reinstated; required and non-blank.

        Returns:
            The listing back at listing_status 'published' with current_version_number raised by one,
            a version carrying reason 'reinstated' that copies the current terms, withdrawn_at_utc
            cleared, and the earlier withdrawal reason and note retained. Refused if not withdrawn.
        """
        listing = self._require_listing(listing_reference)
        if listing.listing_status != "withdrawn":
            raise _Refusal(
                "listing_not_withdrawn",
                "Listing {} is published, not withdrawn; nothing to reinstate.".format(listing.listing_reference),
                "listing_reference",
            )
        if not isinstance(change_summary, str) or not change_summary.strip():
            raise _Refusal("invalid_change_summary", "change_summary must be a non-blank description of the reinstatement.", "change_summary")
        current = self.config.listing_versions[
            "{}#{}".format(listing.listing_reference, listing.current_version_number)
        ]
        now = self._now()
        number = listing.current_version_number + 1
        key = "{}#{}".format(listing.listing_reference, number)
        version = ListingVersion(
            version_key=key,
            listing_reference=listing.listing_reference,
            version_number=number,
            published_at_utc=now,
            property_code=current.property_code,
            property_name=current.property_name,
            unit_code=current.unit_code,
            neighborhood_name=current.neighborhood_name,
            monthly_rent_usd=current.monthly_rent_usd,
            deposit_usd=current.deposit_usd,
            available_date=current.available_date,
            lease_term_months=current.lease_term_months,
            public_description=current.public_description,
            version_reason_code="reinstated",
            change_summary=change_summary,
            supersedes_version_number=current.version_number,
        )
        updated_listing = listing.model_copy(
            update={
                "listing_status": "published",
                "current_version_number": number,
                "withdrawn_at_utc": None,
                "updated_at_utc": now,
            }
        )
        listings = dict(self.config.listings)
        listings[listing.listing_reference] = updated_listing
        versions = dict(self.config.listing_versions)
        versions[key] = version
        self._install(listings=listings, listing_versions=versions)
        return {
            "listing_reference": updated_listing.listing_reference,
            "listing_status": updated_listing.listing_status,
            "current_version_number": number,
            "withdrawal_reason_code": updated_listing.withdrawal_reason_code,
            "withdrawal_note": updated_listing.withdrawal_note,
            "withdrawn_at_utc": updated_listing.withdrawn_at_utc,
            "current_version": self._version_snapshot(version),
        }

    @tool
    @_guard
    def update_listing_notes(self, listing_reference: str, internal_notes: str) -> dict:
        """Replace an agent-private note on a listing without writing a version.

        Args:
            listing_reference: Permanent listing reference, e.g. 'L-2026-0149'.
            internal_notes: New operator-only remarks; replaces the previous note wholesale.

        Returns:
            The listing's reference, status, unchanged current_version_number, the stored note and
            the new updated_at_utc. The note is readable only through get_listing and never appears
            in search_listings or get_public_listing.
        """
        listing = self._require_listing(listing_reference)
        notes = self._check_str(internal_notes, "internal_notes")
        now = self._now()
        updated_listing = listing.model_copy(update={"internal_notes": notes, "updated_at_utc": now})
        listings = dict(self.config.listings)
        listings[listing.listing_reference] = updated_listing
        self._install(listings=listings)
        return {
            "listing_reference": updated_listing.listing_reference,
            "listing_status": updated_listing.listing_status,
            "current_version_number": updated_listing.current_version_number,
            "internal_notes": updated_listing.internal_notes,
            "updated_at_utc": updated_listing.updated_at_utc,
        }


TOOL_CLASS = ListingBoard

"""PackageDesk: Bellwether Kitchen's prepaid dining package desk.

Numbered, menu-bound package offer versions with per-head USD prices, headcount
bounds and voucher terms, plus the package acceptance that fixes a supper club's
headcount, price and terms against a seated table reservation.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TIME_ZONE = "America/New_York"
CURRENCY = "USD"
# America/New_York observes EDT (UTC-4) for the whole of this scenario.
LOCAL_OFFSET = timezone(timedelta(hours=-4))
LOCAL_OFFSET_SUFFIX = "-04:00"
HEADCOUNT_FLOOR = 1

VERSION_STATUSES = ["draft", "published", "superseded", "withdrawn"]
WITHDRAWAL_REASON_CODES = [
    "wrong_price",
    "wrong_menu_base",
    "wrong_terms",
    "offer_no_longer_available",
]
ACCEPTANCE_STATUSES = ["accepted", "cancelled", "superseded", "void"]
ACCEPTANCE_REFUSAL_REASON_CODES = [
    "below_minimum_headcount",
    "above_maximum_headcount",
    "date_not_offered",
    "case_window_invalid",
    "version_not_current",
    "active_acceptance_exists",
    "reservation_required",
    "reservation_not_standing",
    "reservation_party_mismatch",
    "menu_version_withdrawn",
    "acceptance_not_superseded",
    "cancellation_deadline_passed",
    "acceptance_not_cancellable",
    "acceptance_not_voidable",
]
RECORD_ERROR_CODES = [
    "offer_not_found",
    "version_not_found",
    "draft_missing",
    "invalid_price",
    "invalid_headcount",
    "invalid_headcount_bounds",
    "invalid_voucher_terms",
    "invalid_standing",
    "invalid_reservation_status",
    "invalid_menu_price",
    "menu_version_not_recorded",
    "reservation_not_found",
    "reservation_facts_conflict",
    "acceptance_not_found",
    "invalid_service_date",
]
MENU_STANDINGS = ["published", "superseded", "withdrawn"]
RESERVATION_STATUSES = ["confirmed", "cancelled", "released"]

OFFER_REFERENCE = "pkg_bk_friday_family"
MENU_REFERENCE = "menu_bk_friday_family"
RESERVATION_REFERENCE = "tb_2026-07-24_1900_12"
SERVICE_DATE = "2026-07-24"
CANCELLABLE_UNTIL_LOCAL = "2026-07-22T17:00:00-04:00"
OPENING_TIME = "2026-07-20T14:00:00+00:00"


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class PackageOffer(BaseModel):
    offer_reference: str = Field(description="Stable public identifier of the package offer.")
    merchant_name: str = Field(description="Offering merchant; fixed to Bellwether Kitchen.")
    merchant_address: str = Field(description="Merchant address.")
    time_zone: str = Field(description="Local time zone for service dates and voucher deadlines.")
    currency: str = Field(description="Currency for all prices; fixed to USD.")
    current_version_number: Optional[int] = Field(
        default=None, description="Version number currently published and relied on."
    )
    open_draft_reference: Optional[str] = Field(
        default=None, description="Identifier of the single open draft version."
    )
    created_at: str = Field(description="UTC instant the offer identity was created.")


class PackageOfferVersion(BaseModel):
    offer_reference: str = Field(description="Owning PackageOffer identifier.")
    version_number: Optional[int] = Field(
        default=None, description="Sequential numbered version assigned at publication."
    )
    draft_reference: Optional[str] = Field(
        default=None, description="Draft-only identifier; null once published or discarded."
    )
    status: Literal["draft", "published", "superseded", "withdrawn"] = Field(
        description="Lifecycle status of this offer version."
    )
    is_current: bool = Field(
        default=False, description="True only for the published version currently relied on."
    )
    title: Optional[str] = Field(default=None, description="Human-readable package title.")
    service_date: Optional[str] = Field(default=None, description="Local service date YYYY-MM-DD.")
    arrival_time_local: Optional[str] = Field(default=None, description="Local arrival time HH:MM.")
    seating_time_local: Optional[str] = Field(
        default=None, description="Local seating time HH:MM."
    )
    menu_reference: Optional[str] = Field(
        default=None, description="Pinned MenuBoard menu identifier."
    )
    menu_version_number: Optional[int] = Field(
        default=None, description="Pinned MenuBoard menu version number."
    )
    price_per_head_usd: Optional[float] = Field(
        default=None, description="USD per-head package price, to cents."
    )
    minimum_headcount: Optional[int] = Field(
        default=None, description="Smallest party the package accepts."
    )
    maximum_headcount: Optional[int] = Field(
        default=None, description="Largest party the package accepts; null means no maximum."
    )
    service_included: bool = Field(default=False, description="Whether the price includes service.")
    gratuity_included: bool = Field(
        default=False, description="Whether the price includes gratuity."
    )
    tax_included: bool = Field(default=False, description="Whether the price includes tax.")
    voucher_valid_on: Optional[str] = Field(
        default=None, description="Single local date the voucher is valid."
    )
    voucher_transferable: bool = Field(
        default=False, description="Whether the voucher may be transferred."
    )
    voucher_transfer_limit: int = Field(
        default=0, description="Maximum number of permitted transfers."
    )
    voucher_cancellable_until_local: Optional[str] = Field(
        default=None, description="Local ISO 8601 instant before which venue cancellation is allowed."
    )
    published_at: Optional[str] = Field(default=None, description="UTC instant of publication.")
    supersedes_version_number: Optional[int] = Field(
        default=None, description="Prior version this publication replaces."
    )
    superseded_by_version_number: Optional[int] = Field(
        default=None, description="Later version that superseded this one."
    )
    withdrawn_at: Optional[str] = Field(default=None, description="UTC instant of withdrawal.")
    withdrawal_reason_code: Optional[
        Literal["wrong_price", "wrong_menu_base", "wrong_terms", "offer_no_longer_available"]
    ] = Field(default=None, description="Coded withdrawal reason.")


class PackageAcceptance(BaseModel):
    acceptance_reference: str = Field(description="Immutable acceptance identifier.")
    offer_reference: str = Field(description="PackageOffer the acceptance was issued against.")
    version_number: int = Field(description="Published version whose terms were snapshotted.")
    dinner_case_reference: str = Field(description="Opaque SupperDesk dinner-case identifier.")
    case_window_start_local: str = Field(description="Local ISO 8601 start of the case window.")
    case_window_end_local: str = Field(description="Local ISO 8601 end of the case window.")
    service_date: str = Field(description="Local service date copied from the offer version.")
    arrival_time_local: str = Field(description="Local arrival time copied from the offer version.")
    seating_time_local: str = Field(description="Local seating time copied from the offer version.")
    headcount: int = Field(description="Party size fixed by the acceptance.")
    price_per_head_usd: float = Field(description="USD per-head price snapshotted from the version.")
    total_usd: float = Field(description="USD total, price per head times headcount.")
    voucher_valid_on: str = Field(description="Snapshotted voucher validity date.")
    voucher_transferable: bool = Field(description="Snapshotted transferability flag.")
    voucher_transfer_limit: int = Field(description="Snapshotted transfer limit.")
    voucher_cancellable_until_local: str = Field(description="Snapshotted local cancellation cutoff.")
    service_included: bool = Field(description="Snapshotted service-inclusion flag.")
    gratuity_included: bool = Field(description="Snapshotted gratuity-inclusion flag.")
    tax_included: bool = Field(description="Snapshotted tax-inclusion flag.")
    reservation_reference: str = Field(description="TableBook reservation reference seated.")
    reservation_service_date: str = Field(description="Reservation service date at acceptance.")
    reservation_seating_time_local: str = Field(description="Reservation seating time at acceptance.")
    reservation_headcount: int = Field(description="Reservation headcount at acceptance.")
    reservation_party_room: str = Field(description="Room note copied from the reservation.")
    accepted_at: str = Field(description="UTC instant the acceptance was issued.")
    status: Literal["accepted", "cancelled", "superseded", "void"] = Field(
        description="Acceptance lifecycle status."
    )
    cancelled_at: Optional[str] = Field(default=None, description="UTC instant of cancellation.")
    cancellation_reason: Optional[str] = Field(default=None, description="Venue cancellation reason.")
    supersedes_acceptance_reference: Optional[str] = Field(
        default=None, description="Earlier acceptance this record replaces."
    )
    superseded_by_acceptance_reference: Optional[str] = Field(
        default=None, description="Replacement acceptance that superseded this one."
    )
    supersession_reason: Optional[str] = Field(
        default=None, description="Reason supplied when this record replaced another."
    )
    voided_at: Optional[str] = Field(default=None, description="UTC instant the acceptance was voided.")
    void_reason: Optional[str] = Field(default=None, description="Reason supplied to void_acceptance.")


class ReservationReference(BaseModel):
    reservation_reference: str = Field(description="TableBook-issued reservation identifier.")
    service_date: str = Field(description="Local service date the reservation fixes.")
    seating_time_local: str = Field(description="Local seating time the reservation fixes.")
    headcount: int = Field(description="Party size the reservation fixes.")
    party_room: str = Field(default="", description="Room or seating note reported by TableBook.")
    reservation_status: Literal["confirmed", "cancelled", "released"] = Field(
        description="TableBook's reported reservation status."
    )
    recorded_at: str = Field(description="UTC instant this mirror was first recorded.")
    status_updated_at: Optional[str] = Field(
        default=None, description="UTC instant of the most recent status update."
    )


class MenuVersionReference(BaseModel):
    menu_reference: str = Field(description="MenuBoard menu identifier.")
    version_number: int = Field(description="MenuBoard version number pinned by the package version.")
    service_date: str = Field(description="Local service date the menu version covers.")
    menu_price_per_head_usd: float = Field(
        description="MenuBoard's own per-head menu price in USD; reference only."
    )
    standing: Literal["published", "superseded", "withdrawn"] = Field(
        description="MenuBoard's stated standing for this version."
    )
    recorded_at: str = Field(description="UTC instant this mirror was first recorded.")
    standing_updated_at: Optional[str] = Field(
        default=None, description="UTC instant of the most recent standing update."
    )


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _default_offers() -> Dict[str, PackageOffer]:
    return {
        OFFER_REFERENCE: PackageOffer(
            offer_reference=OFFER_REFERENCE,
            merchant_name="Bellwether Kitchen",
            merchant_address="743 Haywood Road, West Asheville, Asheville, NC, USA",
            time_zone=TIME_ZONE,
            currency=CURRENCY,
            current_version_number=1,
            open_draft_reference=None,
            created_at="2026-07-13T16:00:00Z",
        )
    }


def _default_versions() -> Dict[str, PackageOfferVersion]:
    return {
        f"{OFFER_REFERENCE}#v1": PackageOfferVersion(
            offer_reference=OFFER_REFERENCE,
            version_number=1,
            draft_reference=None,
            status="published",
            is_current=True,
            title="Friday Family-Style Prepaid Package",
            service_date=SERVICE_DATE,
            arrival_time_local="18:45",
            seating_time_local="19:00",
            menu_reference=MENU_REFERENCE,
            menu_version_number=1,
            price_per_head_usd=42.0,
            minimum_headcount=8,
            maximum_headcount=12,
            service_included=True,
            gratuity_included=False,
            tax_included=False,
            voucher_valid_on=SERVICE_DATE,
            voucher_transferable=True,
            voucher_transfer_limit=1,
            voucher_cancellable_until_local=CANCELLABLE_UNTIL_LOCAL,
            published_at="2026-07-13T16:00:00Z",
            supersedes_version_number=None,
            superseded_by_version_number=None,
            withdrawn_at=None,
            withdrawal_reason_code=None,
        )
    }


def _default_menu_references() -> Dict[str, MenuVersionReference]:
    return {
        f"{MENU_REFERENCE}#1": MenuVersionReference(
            menu_reference=MENU_REFERENCE,
            version_number=1,
            service_date=SERVICE_DATE,
            menu_price_per_head_usd=38.0,
            standing="published",
            recorded_at="2026-07-20T14:00:00Z",
            standing_updated_at=None,
        )
    }


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Current UTC instant, ISO 8601.")
    package_offers: Dict[str, PackageOffer] = Field(default_factory=_default_offers)
    package_offer_versions: Dict[str, PackageOfferVersion] = Field(
        default_factory=_default_versions
    )
    package_acceptances: Dict[str, PackageAcceptance] = Field(default_factory=dict)
    reservation_references: Dict[str, ReservationReference] = Field(default_factory=dict)
    menu_version_references: Dict[str, MenuVersionReference] = Field(
        default_factory=_default_menu_references
    )


DATABASE_SCHEMA = [
    PackageOffer,
    PackageOfferVersion,
    PackageAcceptance,
    ReservationReference,
    MenuVersionReference,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/package_offers",
        "/package_offer_versions",
        "/menu_version_references",
        "/reservation_references",
        "/package_acceptances",
    ],
    "advance": [
        "/menu_version_references",
        "/reservation_references",
    ],
    "protected": [
        "/current_time",
        "/package_offer_versions/*/version_number",
        "/package_offer_versions/*/published_at",
        "/package_acceptances/*/acceptance_reference",
        "/package_acceptances/*/accepted_at",
        "/package_acceptances/*/total_usd",
    ],
    "collections": {
        "/package_offers": {"key": "offer_reference"},
        "/reservation_references": {"key": "reservation_reference"},
        "/package_acceptances": {"key": "acceptance_reference"},
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO 8601 instant that carries an offset; None when unusable."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_date_exact(value: str) -> Optional[date]:
    """Parse a strict YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_local_instant(value: str) -> Optional[datetime]:
    """Parse a local ISO 8601 instant that carries an offset, normalized to UTC."""
    return _parse_instant(value)


def _parse_hhmm(value: str) -> Optional[str]:
    """Validate an HH:MM wall-clock time and return it verbatim."""
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        return None
    hh, mm = value[:2], value[3:]
    if not (hh.isdigit() and mm.isdigit()):
        return None
    if int(hh) > 23 or int(mm) > 59:
        return None
    return value


def _cents(amount: Decimal) -> int:
    """Convert a USD amount to integer cents without a binary-float round trip."""
    return int((amount * 100).quantize(Decimal("1"), rounding="ROUND_HALF_UP"))


def _usd(amount: Decimal) -> float:
    """Render integer-safe cents-derived decimal as a JSON number."""
    return float(amount.quantize(Decimal("0.01")))


def _decimal_from_number(value: float) -> Optional[Decimal]:
    """Read a JSON number as an exact decimal, refusing bools and non-finite values."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite():
        return None
    return parsed


def _is_int(value: object) -> bool:
    """True only for a genuine JSON integer (bool is not an integer here)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _utc_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    err: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"success": False, "error": err}


class PackageDesk:
    """Bellwether Kitchen's prepaid dining package desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal utilities -------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        return parsed if parsed is not None else datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)

    def _now_iso(self) -> str:
        return _utc_iso(self._now())

    def _now_local_iso(self) -> str:
        return self._now().astimezone(LOCAL_OFFSET).isoformat()

    def _local_date(self) -> date:
        return self._now().astimezone(LOCAL_OFFSET).date()

    def _next_version_number(self, offer_reference: str) -> int:
        highest = 0
        for row in self.config.package_offer_versions.values():
            if row.offer_reference != offer_reference:
                continue
            if row.version_number is not None and row.version_number > highest:
                highest = row.version_number
        return highest + 1

    def _next_draft_reference(self, offer_reference: str) -> str:
        prefix = f"draft_{offer_reference}_"
        highest = 0
        for row in self.config.package_offer_versions.values():
            if row.offer_reference != offer_reference:
                continue
            if row.version_number is not None and row.version_number > highest:
                highest = row.version_number
            ref = row.draft_reference or ""
            if ref.startswith(prefix):
                suffix = ref[len(prefix):]
                if suffix.isdigit() and int(suffix) > highest:
                    highest = int(suffix)
        return f"{prefix}{highest + 1}"

    def _next_acceptance_reference(self, service_date: str) -> str:
        stem = "pkgacc_bk_%s_" % service_date.replace("-", "")
        highest = 0
        for ref in self.config.package_acceptances:
            if ref.startswith(stem):
                suffix = ref[len(stem):]
                if suffix.isdigit() and int(suffix) > highest:
                    highest = int(suffix)
        seq = highest + 1
        while f"{stem}{seq:04d}" in self.config.package_acceptances:
            seq += 1
        return f"{stem}{seq:04d}"

    def _menu_key(self, menu_reference: str, version_number: int) -> str:
        return f"{menu_reference}#{version_number}"

    def _find_menu(self, menu_reference: Optional[str], version_number: Optional[int]):
        if menu_reference is None or version_number is None:
            return None
        return self.config.menu_version_references.get(
            self._menu_key(menu_reference, version_number)
        )

    def _find_version(self, offer_reference: str, version_number: int):
        for row in self.config.package_offer_versions.values():
            if row.offer_reference == offer_reference and row.version_number == version_number:
                return row
        return None

    def _current_version(self, offer_reference: str):
        offer = self.config.package_offers.get(offer_reference)
        if offer is None or offer.current_version_number is None:
            return None
        return self._find_version(offer_reference, offer.current_version_number)

    def _version_key(self, offer_reference: str, version_number: int) -> str:
        return f"{offer_reference}#v{version_number}"

    def _draft_of(self, offer_reference: str):
        offer = self.config.package_offers.get(offer_reference)
        if offer is None or offer.open_draft_reference is None:
            return None
        return self.config.package_offer_versions.get(offer.open_draft_reference)

    def _other_active_acceptance(
        self, dinner_case_reference: str, exclude_reference: Optional[str]
    ):
        """Any acceptance still `accepted` for the case other than the excluded one."""
        for row in self.config.package_acceptances.values():
            if row.dinner_case_reference != dinner_case_reference:
                continue
            if row.status != "accepted":
                continue
            if exclude_reference is not None and row.acceptance_reference == exclude_reference:
                continue
            return row
        return None

    def _seating_standing(self, row: PackageAcceptance) -> str:
        reservation = self.config.reservation_references.get(row.reservation_reference)
        if reservation is None:
            return "not_standing"
        if reservation.reservation_status != "confirmed":
            return "not_standing"
        if (
            reservation.service_date != row.reservation_service_date
            or reservation.seating_time_local != row.reservation_seating_time_local
            or reservation.headcount != row.reservation_headcount
        ):
            return "not_standing"
        return "standing"

    def _pinned_menu_standing(self, row: PackageAcceptance) -> Optional[str]:
        version = self._find_version(row.offer_reference, row.version_number)
        if version is None:
            return None
        menu = self._find_menu(version.menu_reference, version.menu_version_number)
        if menu is None:
            return None
        return menu.standing

    def _cancellation_open(self, row: PackageAcceptance) -> bool:
        if row.status != "accepted":
            return False
        cutoff = _parse_local_instant(row.voucher_cancellable_until_local)
        if cutoff is None:
            return False
        return self._now() < cutoff

    # -- serializers --------------------------------------------------------

    def _version_payload(self, row: PackageOfferVersion) -> dict:
        return {
            "offer_reference": row.offer_reference,
            "version_number": row.version_number,
            "status": row.status,
            "is_current": row.is_current,
            "title": row.title,
            "service_date": row.service_date,
            "arrival_time_local": row.arrival_time_local,
            "seating_time_local": row.seating_time_local,
            "menu_reference": row.menu_reference,
            "menu_version_number": row.menu_version_number,
            "price_per_head_usd": row.price_per_head_usd,
            "minimum_headcount": row.minimum_headcount,
            "maximum_headcount": row.maximum_headcount,
            "service_included": row.service_included,
            "gratuity_included": row.gratuity_included,
            "tax_included": row.tax_included,
            "voucher_valid_on": row.voucher_valid_on,
            "voucher_transferable": row.voucher_transferable,
            "voucher_transfer_limit": row.voucher_transfer_limit,
            "voucher_cancellable_until_local": row.voucher_cancellable_until_local,
            "published_at": row.published_at,
            "supersedes_version_number": row.supersedes_version_number,
            "superseded_by_version_number": row.superseded_by_version_number,
            "withdrawn_at": row.withdrawn_at,
            "withdrawal_reason_code": row.withdrawal_reason_code,
        }

    def _draft_payload(self, row: PackageOfferVersion) -> dict:
        return {
            "draft_reference": row.draft_reference,
            "offer_reference": row.offer_reference,
            "status": row.status,
            "version_number": row.version_number,
            "title": row.title,
            "service_date": row.service_date,
            "arrival_time_local": row.arrival_time_local,
            "seating_time_local": row.seating_time_local,
            "menu_reference": row.menu_reference,
            "menu_version_number": row.menu_version_number,
            "price_per_head_usd": row.price_per_head_usd,
            "minimum_headcount": row.minimum_headcount,
            "maximum_headcount": row.maximum_headcount,
            "service_included": row.service_included,
            "gratuity_included": row.gratuity_included,
            "tax_included": row.tax_included,
            "voucher_valid_on": row.voucher_valid_on,
            "voucher_transferable": row.voucher_transferable,
            "voucher_transfer_limit": row.voucher_transfer_limit,
            "voucher_cancellable_until_local": row.voucher_cancellable_until_local,
        }

    def _acceptance_payload(self, row: PackageAcceptance) -> dict:
        return {
            "acceptance_reference": row.acceptance_reference,
            "offer_reference": row.offer_reference,
            "version_number": row.version_number,
            "dinner_case_reference": row.dinner_case_reference,
            "case_window_start_local": row.case_window_start_local,
            "case_window_end_local": row.case_window_end_local,
            "service_date": row.service_date,
            "arrival_time_local": row.arrival_time_local,
            "seating_time_local": row.seating_time_local,
            "headcount": row.headcount,
            "price_per_head_usd": row.price_per_head_usd,
            "total_usd": row.total_usd,
            "voucher_valid_on": row.voucher_valid_on,
            "voucher_transferable": row.voucher_transferable,
            "voucher_transfer_limit": row.voucher_transfer_limit,
            "voucher_cancellable_until_local": row.voucher_cancellable_until_local,
            "service_included": row.service_included,
            "gratuity_included": row.gratuity_included,
            "tax_included": row.tax_included,
            "reservation_reference": row.reservation_reference,
            "reservation_service_date": row.reservation_service_date,
            "reservation_seating_time_local": row.reservation_seating_time_local,
            "reservation_headcount": row.reservation_headcount,
            "reservation_party_room": row.reservation_party_room,
            "accepted_at": row.accepted_at,
            "status": row.status,
            "cancelled_at": row.cancelled_at,
            "cancellation_reason": row.cancellation_reason,
            "supersedes_acceptance_reference": row.supersedes_acceptance_reference,
            "superseded_by_acceptance_reference": row.superseded_by_acceptance_reference,
            "supersession_reason": row.supersession_reason,
            "voided_at": row.voided_at,
            "void_reason": row.void_reason,
        }

    def _acceptance_row(self, row: PackageAcceptance) -> dict:
        return {
            "acceptance_reference": row.acceptance_reference,
            "offer_reference": row.offer_reference,
            "version_number": row.version_number,
            "dinner_case_reference": row.dinner_case_reference,
            "status": row.status,
            "headcount": row.headcount,
            "price_per_head_usd": row.price_per_head_usd,
            "total_usd": row.total_usd,
            "service_date": row.service_date,
            "seating_time_local": row.seating_time_local,
            "reservation_reference": row.reservation_reference,
            "voucher_cancellable_until_local": row.voucher_cancellable_until_local,
            "accepted_at": row.accepted_at,
            "supersedes_acceptance_reference": row.supersedes_acceptance_reference,
            "superseded_by_acceptance_reference": row.superseded_by_acceptance_reference,
        }

    def _reservation_payload(self, row: ReservationReference) -> dict:
        return {
            "reservation_reference": row.reservation_reference,
            "service_date": row.service_date,
            "seating_time_local": row.seating_time_local,
            "headcount": row.headcount,
            "party_room": row.party_room,
            "reservation_status": row.reservation_status,
            "recorded_at": row.recorded_at,
            "status_updated_at": row.status_updated_at,
        }

    def _menu_payload(self, row: MenuVersionReference) -> dict:
        return {
            "menu_reference": row.menu_reference,
            "version_number": row.version_number,
            "service_date": row.service_date,
            "menu_price_per_head_usd": row.menu_price_per_head_usd,
            "standing": row.standing,
            "recorded_at": row.recorded_at,
            "standing_updated_at": row.standing_updated_at,
        }

    def _publish_blockers(self, row: PackageOfferVersion) -> List[str]:
        blockers: List[str] = []
        if not row.title:
            blockers.append("incomplete_title")
        if row.service_date is None:
            blockers.append("incomplete_service_date")
        if row.arrival_time_local is None:
            blockers.append("incomplete_arrival_time")
        if row.seating_time_local is None:
            blockers.append("incomplete_seating_time")
        if row.price_per_head_usd is None:
            blockers.append("incomplete_price")
        if row.minimum_headcount is None:
            blockers.append("incomplete_headcount_bounds")
        if row.voucher_valid_on is None or row.voucher_cancellable_until_local is None:
            blockers.append("incomplete_voucher_terms")
        if (
            row.voucher_valid_on is not None
            and row.service_date is not None
            and row.voucher_valid_on != row.service_date
        ):
            blockers.append("voucher_validity_mismatch")
        menu = self._find_menu(row.menu_reference, row.menu_version_number)
        if menu is None:
            blockers.append("menu_version_not_recorded")
        elif menu.standing != "published":
            blockers.append("menu_version_not_standing")
        return blockers

    def _acceptance_checks(
        self,
        version: PackageOfferVersion,
        dinner_case_reference: str,
        window_start: str,
        window_end: str,
        headcount: int,
        reservation_reference: str,
        excluding_acceptance_reference: Optional[str] = None,
    ):
        """Run every acceptance precondition; returns (acceptance_record_dict, error)."""
        menu = self._find_menu(version.menu_reference, version.menu_version_number)
        if menu is None or menu.standing != "published":
            return None, _error(
                "menu_version_withdrawn",
                "The menu version this package was published against is no longer standing as published, "
                "so the package cannot be accepted against it.",
                "version_number",
            )
        if version.minimum_headcount is not None and headcount < version.minimum_headcount:
            return None, _error(
                "below_minimum_headcount",
                "headcount is below this package's minimum headcount of %d."
                % version.minimum_headcount,
                "headcount",
            )
        if version.maximum_headcount is not None and headcount > version.maximum_headcount:
            return None, _error(
                "above_maximum_headcount",
                "headcount is above this package's maximum headcount of %d."
                % version.maximum_headcount,
                "headcount",
            )
        start = _parse_local_instant(window_start)
        end = _parse_local_instant(window_end)
        if start is None or end is None:
            return None, _error(
                "case_window_invalid",
                "case_window_start_local and case_window_end_local must be ISO 8601 instants with an offset.",
                "case_window_start_local",
            )
        if start.astimezone(LOCAL_OFFSET).date().isoformat() != version.service_date:
            return None, _error(
                "date_not_offered",
                "The case window does not fall on the service date this package version is offered for.",
                "case_window_start_local",
            )
        if start <= self._now():
            return None, _error(
                "case_window_invalid",
                "The case window start must be later than the current instant.",
                "case_window_start_local",
            )
        if end <= start:
            return None, _error(
                "case_window_invalid",
                "The case window end must be later than its start.",
                "case_window_end_local",
            )
        reservation = self.config.reservation_references.get(reservation_reference)
        if reservation is None:
            return None, _error(
                "reservation_required",
                "A package can only be accepted for a party with a recorded, confirmed TableBook "
                "reservation; record the reservation reference first.",
                "reservation_reference",
            )
        if reservation.reservation_status != "confirmed":
            return None, _error(
                "reservation_not_standing",
                "That TableBook reservation is not confirmed, so the package cannot seat the party.",
                "reservation_reference",
            )
        if (
            reservation.service_date != version.service_date
            or reservation.seating_time_local != version.seating_time_local
            or reservation.headcount != headcount
        ):
            return None, _error(
                "reservation_party_mismatch",
                "The recorded reservation does not fix the replacement's service date, seating time "
                "and headcount.",
                "reservation_reference",
            )
        existing = self._other_active_acceptance(
            dinner_case_reference, excluding_acceptance_reference
        )
        if existing is not None:
            return None, _error(
                "active_acceptance_exists",
                "This dinner case already has an accepted package; supersede or void it instead.",
                "dinner_case_reference",
            )
        return {
            "start": start,
            "end": end,
            "reservation": reservation,
            "version": version,
        }, None

    def _build_acceptance(
        self,
        version: PackageOfferVersion,
        dinner_case_reference: str,
        window_start: str,
        window_end: str,
        headcount: int,
        reservation: ReservationReference,
        supersedes: Optional[str],
        supersession_reason: Optional[str],
    ) -> PackageAcceptance:
        per_head = Decimal(str(version.price_per_head_usd))
        total = (per_head * Decimal(headcount)).quantize(Decimal("0.01"))
        return PackageAcceptance(
            acceptance_reference=self._next_acceptance_reference(version.service_date),
            offer_reference=version.offer_reference,
            version_number=version.version_number,
            dinner_case_reference=dinner_case_reference,
            case_window_start_local=window_start,
            case_window_end_local=window_end,
            service_date=version.service_date,
            arrival_time_local=version.arrival_time_local,
            seating_time_local=version.seating_time_local,
            headcount=headcount,
            price_per_head_usd=version.price_per_head_usd,
            total_usd=_usd(total),
            voucher_valid_on=version.voucher_valid_on,
            voucher_transferable=version.voucher_transferable,
            voucher_transfer_limit=version.voucher_transfer_limit,
            voucher_cancellable_until_local=version.voucher_cancellable_until_local,
            service_included=version.service_included,
            gratuity_included=version.gratuity_included,
            tax_included=version.tax_included,
            reservation_reference=reservation.reservation_reference,
            reservation_service_date=reservation.service_date,
            reservation_seating_time_local=reservation.seating_time_local,
            reservation_headcount=reservation.headcount,
            reservation_party_room=reservation.party_room,
            accepted_at=self._now_iso(),
            status="accepted",
            supersedes_acceptance_reference=supersedes,
            supersession_reason=supersession_reason,
        )

    # -- public tools: reference and discovery reads ------------------------

    @tool
    def get_package_desk_reference(self) -> dict:
        """Serves the closed catalogs and conventions this desk uses.

        Call it before staging or accepting a package: it lists the offer-version and
        acceptance statuses, the withdrawal, refusal and record error codes, the voucher-term
        vocabulary, and the USD/cent and America/New_York conventions including the current
        local time and the strictly-before cancellation boundary. It returns no menu content,
        allergen or diet facts, or any other member's codes.

        Returns:
            dict: catalog lists under their code names, `voucher_term_vocabulary`, and
            `conventions` with `current_time_local`, `headcount_floor` and `cancellation_boundary`.
        """
        return {
            "package_offer_version_statuses": list(VERSION_STATUSES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "acceptance_statuses": list(ACCEPTANCE_STATUSES),
            "acceptance_refusal_reason_codes": list(ACCEPTANCE_REFUSAL_REASON_CODES),
            "record_error_codes": list(RECORD_ERROR_CODES),
            "voucher_term_vocabulary": {
                "valid_on": "YYYY-MM-DD, one local date",
                "transferable": "boolean",
                "transfer_limit": "integer, 0 when not transferable",
                "cancellable_until_local": "ISO 8601 local instant with offset",
                "service_included": "boolean",
                "gratuity_included": "boolean",
                "tax_included": "boolean",
            },
            "conventions": {
                "currency": CURRENCY,
                "amount_precision": "cents",
                "price_basis": "per_head",
                "time_zone": TIME_ZONE,
                "current_time_local": self._now_local_iso(),
                "headcount_floor": HEADCOUNT_FLOOR,
                "cancellation_boundary": (
                    "venue cancellation allowed strictly before "
                    "voucher_cancellable_until_local; at or after it the acceptance keeps standing"
                ),
            },
        }

    @tool
    def list_package_offers(self) -> dict:
        """Lists the package offers held by this desk with their current version summary.

        Discovery for the offer reference to preview or accept. This desk serves one merchant,
        so there is no filtering; rows are ordered by `created_at` ascending.

        Returns:
            dict: `offers` rows carrying `offer_reference`, merchant, time zone, currency,
            `current_version_number`, a `current_version` summary or null, and
            `open_draft_reference`; plus `total_count`.
        """
        rows = sorted(self.config.package_offers.values(), key=lambda r: r.created_at)
        offers = []
        for offer in rows:
            current = None
            if offer.current_version_number is not None:
                version = self._find_version(offer.offer_reference, offer.current_version_number)
                if version is not None:
                    current = {
                        "version_number": version.version_number,
                        "title": version.title,
                        "service_date": version.service_date,
                        "seating_time_local": version.seating_time_local,
                        "price_per_head_usd": version.price_per_head_usd,
                        "minimum_headcount": version.minimum_headcount,
                        "maximum_headcount": version.maximum_headcount,
                    }
            offers.append(
                {
                    "offer_reference": offer.offer_reference,
                    "merchant_name": offer.merchant_name,
                    "merchant_address": offer.merchant_address,
                    "time_zone": offer.time_zone,
                    "currency": offer.currency,
                    "current_version_number": offer.current_version_number,
                    "current_version": current,
                    "open_draft_reference": offer.open_draft_reference,
                }
            )
        return {"offers": offers, "total_count": len(offers)}

    @tool
    def list_package_offer_versions(self, offer_reference: str) -> dict:
        """Lists every numbered version of a package offer with its status and price.

        Args:
            offer_reference: Offer whose versions are listed; from `list_package_offers`.

        Returns:
            dict: `offer_reference`, `current_version_number`, `versions` ordered by version
            number with status, price, headcount bounds, voucher terms and `not_current_reason`,
            plus `total_count`.
        """
        offer = self.config.package_offers.get(offer_reference)
        if offer is None:
            return _error(
                "offer_not_found",
                "No package offer with that reference is held by this desk.",
                "offer_reference",
            )
        rows = [
            row
            for row in self.config.package_offer_versions.values()
            if row.offer_reference == offer_reference and row.version_number is not None
        ]
        rows.sort(key=lambda r: r.version_number)
        versions = []
        for row in rows:
            payload = self._version_payload(row)
            if row.is_current:
                reason = None
            elif row.status == "superseded":
                reason = "superseded by version %s" % row.superseded_by_version_number
            elif row.status == "withdrawn":
                reason = "withdrawn: %s" % row.withdrawal_reason_code
            else:
                reason = "no version is currently relied on for new acceptances"
            payload["not_current_reason"] = reason
            versions.append(payload)
        return {
            "offer_reference": offer_reference,
            "current_version_number": offer.current_version_number,
            "versions": versions,
            "total_count": len(versions),
        }

    @tool
    def get_package_offer_version(self, offer_reference: str, version_number: int) -> dict:
        """Reads one frozen package version in full, including its voucher terms.

        Args:
            offer_reference: Offer owning the version; from `list_package_offers`.
            version_number: Version to read; from `list_package_offer_versions`.

        Returns:
            dict: `version` with the pinned menu reference and version, per-head USD price,
            headcount bounds, inclusion flags, voucher terms, publication metadata and
            `is_current`.
        """
        if not _is_int(version_number):
            return _error(
                "version_not_found",
                "version_number must be an integer version number.",
                "version_number",
            )
        if offer_reference not in self.config.package_offers:
            return _error(
                "offer_not_found",
                "No package offer with that reference is held by this desk.",
                "offer_reference",
            )
        row = self._find_version(offer_reference, version_number)
        if row is None:
            return _error(
                "version_not_found",
                "This offer has no version with that number.",
                "version_number",
            )
        return {"version": self._version_payload(row)}

    @tool
    def preview_package_price(
        self, offer_reference: str, version_number: int, headcount: int
    ) -> dict:
        """Prices a headcount against one package version without creating anything.

        The packaged-price comparison the coordinator records beside a delivery estimate. It
        reserves no seat, mints no acceptance and never restates menu, allergen or diet facts.

        Args:
            offer_reference: Offer owning the version; from `list_package_offers`.
            version_number: Version to price against; from `list_package_offer_versions`.
            headcount: Party size to price, an integer of at least 1.

        Returns:
            dict: `price_per_head_usd`, `total_usd`, `meets_headcount_bounds` with
            `bound_reason` when out of range, `service_date`, `seating_time_local` and
            `reserves_anything` false.
        """
        if offer_reference not in self.config.package_offers:
            return _error(
                "offer_not_found",
                "No package offer with that reference is held by this desk.",
                "offer_reference",
            )
        if not _is_int(version_number):
            return _error(
                "version_not_found",
                "version_number must be an integer version number.",
                "version_number",
            )
        row = self._find_version(offer_reference, version_number)
        if row is None:
            return _error(
                "version_not_found",
                "This offer has no version with that number.",
                "version_number",
            )
        if not _is_int(headcount) or headcount < HEADCOUNT_FLOOR:
            return _error(
                "invalid_headcount",
                "headcount must be an integer of at least 1.",
                "headcount",
            )
        per_head = Decimal(str(row.price_per_head_usd))
        total = (per_head * Decimal(headcount)).quantize(Decimal("0.01"))
        meets = True
        bound_reason = None
        if row.minimum_headcount is not None and headcount < row.minimum_headcount:
            meets = False
            bound_reason = "below_minimum_headcount"
        elif row.maximum_headcount is not None and headcount > row.maximum_headcount:
            meets = False
            bound_reason = "above_maximum_headcount"
        return {
            "offer_reference": offer_reference,
            "version_number": row.version_number,
            "version_status": row.status,
            "headcount": headcount,
            "price_per_head_usd": row.price_per_head_usd,
            "total_usd": _usd(total),
            "meets_headcount_bounds": meets,
            "minimum_headcount": row.minimum_headcount,
            "maximum_headcount": row.maximum_headcount,
            "bound_reason": bound_reason,
            "service_included": row.service_included,
            "gratuity_included": row.gratuity_included,
            "tax_included": row.tax_included,
            "service_date": row.service_date,
            "seating_time_local": row.seating_time_local,
            "reserves_anything": False,
        }

    # -- public tools: mirrored peer records --------------------------------

    @tool
    def record_menu_version_reference(
        self,
        menu_reference: str,
        version_number: int,
        service_date: str,
        menu_price_per_head_usd: float,
        standing: str,
    ) -> dict:
        """Records the MenuBoard menu version a package version will be priced against.

        The peer's menu record arrives as an operator-supplied mirror. Re-recording the same
        menu reference and version refreshes the row, keeping its original `recorded_at` and
        stamping `standing_updated_at`. Only the peer's stated values are stored; the menu price
        is reference only and is never reused as the package price.

        Args:
            menu_reference: MenuBoard menu identifier as published, e.g. `menu_bk_friday_family`.
            version_number: MenuBoard version number the package will pin, at least 1.
            service_date: Local service date the menu version covers, `YYYY-MM-DD`.
            menu_price_per_head_usd: MenuBoard's stated per-head menu price in USD to cents.
            standing: MenuBoard's stated standing: `published`, `superseded` or `withdrawn`.

        Returns:
            dict: `menu_version_reference` with the stored reference, version, service date,
            menu price, `standing`, `recorded_at` and `standing_updated_at`.
        """
        if not isinstance(menu_reference, str) or not menu_reference.strip():
            return _error(
                "menu_version_not_recorded",
                "menu_reference must be the MenuBoard menu identifier.",
                "menu_reference",
            )
        if not _is_int(version_number) or version_number < 1:
            return _error(
                "menu_version_not_recorded",
                "version_number must be an integer of at least 1.",
                "version_number",
            )
        parsed_date = _parse_date_exact(service_date)
        if parsed_date is None:
            return _error(
                "invalid_service_date",
                "service_date must be a calendar date formatted YYYY-MM-DD.",
                "service_date",
            )
        price = _decimal_from_number(menu_price_per_head_usd)
        if price is None or price < 0:
            return _error(
                "invalid_menu_price",
                "menu_price_per_head_usd must be a non-negative USD amount.",
                "menu_price_per_head_usd",
            )
        if -price.as_tuple().exponent > 2:
            return _error(
                "invalid_menu_price",
                "menu_price_per_head_usd must be stated to at most two decimals.",
                "menu_price_per_head_usd",
            )
        if standing not in MENU_STANDINGS:
            return _error(
                "invalid_standing",
                "standing must be published, superseded or withdrawn.",
                "standing",
            )
        key = self._menu_key(menu_reference, version_number)
        existing = self.config.menu_version_references.get(key)
        if existing is None:
            row = MenuVersionReference(
                menu_reference=menu_reference,
                version_number=version_number,
                service_date=service_date,
                menu_price_per_head_usd=_usd(price),
                standing=standing,
                recorded_at=self._now_iso(),
                standing_updated_at=None,
            )
        else:
            row = existing.model_copy(
                update={
                    "service_date": service_date,
                    "menu_price_per_head_usd": _usd(price),
                    "standing": standing,
                    "standing_updated_at": self._now_iso(),
                }
            )
        self.config.menu_version_references[key] = row
        return {"menu_version_reference": self._menu_payload(row)}

    @tool
    def update_menu_version_standing(
        self, menu_reference: str, version_number: int, standing: str
    ) -> dict:
        """Records a later MenuBoard standing change for a mirrored menu version.

        After a menu version stops standing as `published`, package versions pinned to it refuse
        new acceptances and issued acceptances report the new pinned menu standing.

        Args:
            menu_reference: Recorded menu identifier; from `list_menu_version_references`.
            version_number: Recorded menu version whose standing changed.
            standing: New stated standing: `published`, `superseded` or `withdrawn`.

        Returns:
            dict: `menu_version_reference` with the new `standing` and `standing_updated_at`.
        """
        if standing not in MENU_STANDINGS:
            return _error(
                "invalid_standing",
                "standing must be published, superseded or withdrawn.",
                "standing",
            )
        if not _is_int(version_number):
            return _error(
                "menu_version_not_recorded",
                "version_number must be an integer menu version number.",
                "version_number",
            )
        key = self._menu_key(menu_reference, version_number)
        existing = self.config.menu_version_references.get(key)
        if existing is None:
            return _error(
                "menu_version_not_recorded",
                "That menu version has not been recorded on this desk.",
                "version_number",
            )
        row = existing.model_copy(
            update={"standing": standing, "standing_updated_at": self._now_iso()}
        )
        self.config.menu_version_references[key] = row
        return {"menu_version_reference": self._menu_payload(row)}

    @tool
    def list_menu_version_references(
        self, menu_reference: Optional[str] = None, standing: Optional[str] = None
    ) -> dict:
        """Lists mirrored MenuBoard menu versions so a package can pin one exact version.

        Args:
            menu_reference: Optional filter to one menu identifier; omit to list all menus.
            standing: Optional filter: `published`, `superseded` or `withdrawn`.

        Returns:
            dict: `menu_version_references` ordered by `recorded_at` ascending, each with the
            peer's stated standing, plus `total_count`.
        """
        if standing is not None and standing not in MENU_STANDINGS:
            return _error(
                "invalid_standing",
                "standing must be published, superseded or withdrawn.",
                "standing",
            )
        rows = sorted(
            self.config.menu_version_references.values(), key=lambda r: r.recorded_at
        )
        out = []
        for row in rows:
            if menu_reference is not None and row.menu_reference != menu_reference:
                continue
            if standing is not None and row.standing != standing:
                continue
            out.append(self._menu_payload(row))
        return {"menu_version_references": out, "total_count": len(out)}

    @tool
    def get_menu_version_reference(self, menu_reference: str, version_number: int) -> dict:
        """Reads one mirrored MenuBoard menu version and its current stated standing.

        Args:
            menu_reference: Recorded menu identifier; from `list_menu_version_references`.
            version_number: Recorded menu version number.

        Returns:
            dict: `menu_version_reference` with service date, menu price, `standing`,
            `recorded_at` and `standing_updated_at`.
        """
        if not _is_int(version_number):
            return _error(
                "menu_version_not_recorded",
                "version_number must be an integer menu version number.",
                "version_number",
            )
        row = self.config.menu_version_references.get(
            self._menu_key(menu_reference, version_number)
        )
        if row is None:
            return _error(
                "menu_version_not_recorded",
                "That menu version has not been recorded on this desk.",
                "version_number",
            )
        return {"menu_version_reference": self._menu_payload(row)}

    # -- public tools: mirrored reservations --------------------------------

    @tool
    def record_reservation_reference(
        self,
        reservation_reference: str,
        service_date: str,
        seating_time_local: str,
        headcount: int,
        reservation_status: str,
        party_room: Optional[str] = None,
    ) -> dict:
        """Records the TableBook reservation a package must seat.

        The reservation arrives as an operator-supplied mirror; this desk never creates,
        reschedules or cancels it. Re-recording the same reference with identical party facts
        is a no-op refresh, while a different service date, seating time or headcount is
        refused because a changed party needs a new TableBook reservation reference.

        Args:
            reservation_reference: TableBook-issued reservation identifier as reported.
            service_date: Local service date the reservation fixes, `YYYY-MM-DD`.
            seating_time_local: Local seating time the reservation fixes, `HH:MM`.
            headcount: Party size the reservation fixes, an integer of at least 1.
            reservation_status: TableBook's reported status: `confirmed`, `cancelled` or `released`.
            party_room: Room or seating note reported by TableBook, e.g. `Private room`.

        Returns:
            dict: `reservation_reference` row with its party facts, `reservation_status`,
            `recorded_at` and `status_updated_at`.
        """
        if not isinstance(reservation_reference, str) or not reservation_reference.strip():
            return _error(
                "reservation_not_found",
                "reservation_reference must be the TableBook reservation identifier.",
                "reservation_reference",
            )
        parsed_date = _parse_date_exact(service_date)
        if parsed_date is None:
            return _error(
                "invalid_service_date",
                "service_date must be a calendar date formatted YYYY-MM-DD.",
                "service_date",
            )
        if parsed_date < self._local_date():
            return _error(
                "invalid_service_date",
                "service_date is in the past; a reservation mirror must cover a future service date.",
                "service_date",
            )
        if _parse_hhmm(seating_time_local) is None:
            return _error(
                "reservation_facts_conflict",
                "seating_time_local must be a local time formatted HH:MM.",
                "seating_time_local",
            )
        if not _is_int(headcount) or headcount < HEADCOUNT_FLOOR:
            return _error(
                "invalid_headcount",
                "headcount must be an integer of at least 1.",
                "headcount",
            )
        if reservation_status not in RESERVATION_STATUSES:
            return _error(
                "invalid_reservation_status",
                "reservation_status must be confirmed, cancelled or released.",
                "reservation_status",
            )
        if party_room is not None and not isinstance(party_room, str):
            return _error(
                "reservation_facts_conflict",
                "party_room must be a string room or seating note.",
                "party_room",
            )
        existing = self.config.reservation_references.get(reservation_reference)
        if existing is None:
            row = ReservationReference(
                reservation_reference=reservation_reference,
                service_date=service_date,
                seating_time_local=seating_time_local,
                headcount=headcount,
                party_room=party_room if party_room is not None else "",
                reservation_status=reservation_status,
                recorded_at=self._now_iso(),
                status_updated_at=None,
            )
        else:
            if (
                existing.service_date != service_date
                or existing.seating_time_local != seating_time_local
                or existing.headcount != headcount
            ):
                return _error(
                    "reservation_facts_conflict",
                    "This reservation reference is already recorded with a different date, seating "
                    "time or headcount; a changed party needs a new TableBook reservation reference.",
                    "headcount",
                )
            updates: Dict[str, object] = {"reservation_status": reservation_status}
            if party_room is not None and party_room != existing.party_room:
                updates["party_room"] = party_room
            if reservation_status != existing.reservation_status:
                updates["status_updated_at"] = self._now_iso()
            row = existing.model_copy(update=updates)
        self.config.reservation_references[reservation_reference] = row
        return {"reservation_reference": self._reservation_payload(row)}

    @tool
    def update_reservation_reference_status(
        self, reservation_reference: str, reservation_status: str
    ) -> dict:
        """Records a later TableBook status change for a mirrored reservation.

        After the seat is cancelled or released, acceptances seating that reservation report
        `seating_standing` `not_standing` and new acceptances are refused.

        Args:
            reservation_reference: Recorded reservation; from `list_reservation_references`.
            reservation_status: New reported status: `confirmed`, `cancelled` or `released`.

        Returns:
            dict: `reservation_reference` row with the new `reservation_status` and
            `status_updated_at`.
        """
        if reservation_status not in RESERVATION_STATUSES:
            return _error(
                "invalid_reservation_status",
                "reservation_status must be confirmed, cancelled or released.",
                "reservation_status",
            )
        existing = self.config.reservation_references.get(reservation_reference)
        if existing is None:
            return _error(
                "reservation_not_found",
                "That reservation reference is not recorded on this desk.",
                "reservation_reference",
            )
        row = existing.model_copy(
            update={
                "reservation_status": reservation_status,
                "status_updated_at": self._now_iso(),
            }
        )
        self.config.reservation_references[reservation_reference] = row
        return {"reservation_reference": self._reservation_payload(row)}

    @tool
    def list_reservation_references(
        self,
        service_date: Optional[str] = None,
        headcount: Optional[int] = None,
        reservation_status: Optional[str] = None,
    ) -> dict:
        """Lists mirrored TableBook reservations so the operator can pick the seating one.

        Args:
            service_date: Optional filter to one local service date, `YYYY-MM-DD`.
            headcount: Optional filter to reservations fixing that exact party size.
            reservation_status: Optional filter: `confirmed`, `cancelled` or `released`.

        Returns:
            dict: `reservations` ordered by `recorded_at` ascending, each with party facts and
            current status, plus `total_count`.
        """
        if reservation_status is not None and reservation_status not in RESERVATION_STATUSES:
            return _error(
                "invalid_reservation_status",
                "reservation_status must be confirmed, cancelled or released.",
                "reservation_status",
            )
        rows = sorted(self.config.reservation_references.values(), key=lambda r: r.recorded_at)
        out = []
        for row in rows:
            if service_date is not None and row.service_date != service_date:
                continue
            if headcount is not None and row.headcount != headcount:
                continue
            if reservation_status is not None and row.reservation_status != reservation_status:
                continue
            out.append(self._reservation_payload(row))
        return {"reservations": out, "total_count": len(out)}

    @tool
    def get_reservation_reference(self, reservation_reference: str) -> dict:
        """Reads one mirrored TableBook reservation and its current status.

        Args:
            reservation_reference: Recorded reservation; from `list_reservation_references`.

        Returns:
            dict: `reservation_reference` row with service date, seating time, headcount,
            `party_room`, `reservation_status` and timestamps.
        """
        row = self.config.reservation_references.get(reservation_reference)
        if row is None:
            return _error(
                "reservation_not_found",
                "That reservation reference is not recorded on this desk.",
                "reservation_reference",
            )
        return {"reservation_reference": self._reservation_payload(row)}

    # -- public tools: offer draft, publication and withdrawal ----------------

    @tool
    def update_package_offer_draft(
        self,
        offer_reference: str,
        title: Optional[str] = None,
        service_date: Optional[str] = None,
        arrival_time_local: Optional[str] = None,
        seating_time_local: Optional[str] = None,
        menu_reference: Optional[str] = None,
        menu_version_number: Optional[int] = None,
        price_per_head_usd: Optional[float] = None,
        minimum_headcount: Optional[int] = None,
        maximum_headcount: Optional[int] = None,
        service_included: Optional[bool] = None,
        gratuity_included: Optional[bool] = None,
        tax_included: Optional[bool] = None,
        voucher_valid_on: Optional[str] = None,
        voucher_transferable: Optional[bool] = None,
        voucher_transfer_limit: Optional[int] = None,
        voucher_cancellable_until_local: Optional[str] = None,
    ) -> dict:
        """Stages or edits the single open draft of a package offer.

        Opens a draft when none is open and otherwise applies only the supplied fields; omitted
        fields keep their draft values. Formats are validated on write, and nothing half-written
        is readable as published.

        Args:
            offer_reference: Package offer to stage; from `list_package_offers`.
            title: Package title shown on the offer and the acceptance.
            service_date: Local service date, `YYYY-MM-DD`; one date per package.
            arrival_time_local: Local arrival time `HH:MM`, e.g. `18:45`.
            seating_time_local: Local seating time `HH:MM`, e.g. `19:00`.
            menu_reference: MenuBoard menu identifier to pin, as recorded on this desk.
            menu_version_number: MenuBoard version number to pin, an integer of at least 1.
            price_per_head_usd: USD per-head package price to cents; must be positive.
            minimum_headcount: Smallest party accepted, an integer of at least 1.
            maximum_headcount: Largest party accepted, an integer not below the minimum.
            service_included: Whether the per-head price includes service.
            gratuity_included: Whether the per-head price includes gratuity.
            tax_included: Whether the per-head price includes tax.
            voucher_valid_on: The single local date the voucher is valid, `YYYY-MM-DD`; must
                equal `service_date` to publish.
            voucher_transferable: Whether the voucher may be transferred.
            voucher_transfer_limit: Permitted transfer count; 0 when not transferable.
            voucher_cancellable_until_local: Local ISO 8601 instant with offset before which the
                venue may cancel, e.g. `2026-07-22T17:00:00-04:00`.

        Returns:
            dict: `draft` with the staged terms, and `publish_blockers`, the codes that would
            still stop publication.
        """
        offer = self.config.package_offers.get(offer_reference)
        if offer is None:
            return _error(
                "offer_not_found",
                "No package offer with that reference is held by this desk.",
                "offer_reference",
            )
        draft = self._draft_of(offer_reference)
        if draft is None:
            draft_reference = self._next_draft_reference(offer_reference)
            draft = PackageOfferVersion(
                offer_reference=offer_reference,
                version_number=None,
                draft_reference=draft_reference,
                status="draft",
                is_current=False,
                service_included=False,
                gratuity_included=False,
                tax_included=False,
                voucher_transferable=False,
                voucher_transfer_limit=0,
            )
        updates: Dict[str, object] = {}

        if title is not None:
            if not isinstance(title, str) or not title.strip():
                return _error(
                    "invalid_voucher_terms",
                    "title must be a non-blank package title.",
                    "title",
                )
            updates["title"] = title
        if service_date is not None:
            if _parse_date_exact(service_date) is None:
                return _error(
                    "invalid_service_date",
                    "service_date must be a calendar date formatted YYYY-MM-DD.",
                    "service_date",
                )
            updates["service_date"] = service_date
        for field_name, value in (
            ("arrival_time_local", arrival_time_local),
            ("seating_time_local", seating_time_local),
        ):
            if value is not None:
                if _parse_hhmm(value) is None:
                    return _error(
                        "invalid_voucher_terms",
                        "%s must be a local time formatted HH:MM." % field_name,
                        field_name,
                    )
                updates[field_name] = value
        if menu_reference is not None:
            if not isinstance(menu_reference, str) or not menu_reference.strip():
                return _error(
                    "menu_version_not_recorded",
                    "menu_reference must be the MenuBoard menu identifier.",
                    "menu_reference",
                )
            updates["menu_reference"] = menu_reference
        if menu_version_number is not None:
            if not _is_int(menu_version_number) or menu_version_number < 1:
                return _error(
                    "menu_version_not_recorded",
                    "menu_version_number must be an integer of at least 1.",
                    "menu_version_number",
                )
            updates["menu_version_number"] = menu_version_number
        if price_per_head_usd is not None:
            price = _decimal_from_number(price_per_head_usd)
            if price is None or price <= 0:
                return _error(
                    "invalid_price",
                    "price_per_head_usd must be a positive USD amount.",
                    "price_per_head_usd",
                )
            if -price.as_tuple().exponent > 2:
                return _error(
                    "invalid_price",
                    "price_per_head_usd must be a positive USD amount with at most two decimals.",
                    "price_per_head_usd",
                )
            updates["price_per_head_usd"] = _usd(price)
        if minimum_headcount is not None:
            if not _is_int(minimum_headcount) or minimum_headcount < HEADCOUNT_FLOOR:
                return _error(
                    "invalid_headcount",
                    "minimum_headcount must be an integer of at least 1.",
                    "minimum_headcount",
                )
            updates["minimum_headcount"] = minimum_headcount
        if maximum_headcount is not None:
            if not _is_int(maximum_headcount) or maximum_headcount < HEADCOUNT_FLOOR:
                return _error(
                    "invalid_headcount",
                    "maximum_headcount must be an integer of at least 1.",
                    "maximum_headcount",
                )
            updates["maximum_headcount"] = maximum_headcount
        for field_name, value in (
            ("service_included", service_included),
            ("gratuity_included", gratuity_included),
            ("tax_included", tax_included),
            ("voucher_transferable", voucher_transferable),
        ):
            if value is not None:
                if not isinstance(value, bool):
                    return _error(
                        "invalid_voucher_terms",
                        "%s must be a boolean." % field_name,
                        field_name,
                    )
                updates[field_name] = value
        if voucher_valid_on is not None:
            if _parse_date_exact(voucher_valid_on) is None:
                return _error(
                    "invalid_voucher_terms",
                    "voucher_valid_on must be a calendar date formatted YYYY-MM-DD.",
                    "voucher_valid_on",
                )
            updates["voucher_valid_on"] = voucher_valid_on
        if voucher_transfer_limit is not None:
            if not _is_int(voucher_transfer_limit) or voucher_transfer_limit < 0:
                return _error(
                    "invalid_voucher_terms",
                    "voucher_transfer_limit must be an integer of at least 0.",
                    "voucher_transfer_limit",
                )
            updates["voucher_transfer_limit"] = voucher_transfer_limit
        if voucher_cancellable_until_local is not None:
            if _parse_instant(voucher_cancellable_until_local) is None:
                return _error(
                    "invalid_voucher_terms",
                    "voucher_cancellable_until_local must be an ISO 8601 instant with an offset.",
                    "voucher_cancellable_until_local",
                )
            updates["voucher_cancellable_until_local"] = voucher_cancellable_until_local

        candidate = draft.model_copy(update=updates)
        if (
            candidate.minimum_headcount is not None
            and candidate.maximum_headcount is not None
            and candidate.maximum_headcount < candidate.minimum_headcount
        ):
            return _error(
                "invalid_headcount_bounds",
                "maximum_headcount must be at least minimum_headcount.",
                "maximum_headcount",
            )
        if (
            candidate.voucher_transferable
            and candidate.voucher_transfer_limit is not None
            and candidate.voucher_transfer_limit < 1
        ):
            return _error(
                "invalid_voucher_terms",
                "A transferable voucher needs voucher_transfer_limit of at least 1.",
                "voucher_transfer_limit",
            )
        if (
            not candidate.voucher_transferable
            and candidate.voucher_transfer_limit
        ):
            return _error(
                "invalid_voucher_terms",
                "A non-transferable voucher needs voucher_transfer_limit of 0.",
                "voucher_transfer_limit",
            )
        if draft.version_number is None and draft.draft_reference is None:
            return _error(
                "draft_missing",
                "The offer draft could not be staged.",
                "offer_reference",
            )
        self.config.package_offer_versions[candidate.draft_reference] = candidate
        if offer.open_draft_reference is None:
            offer_row = offer.model_copy(
                update={"open_draft_reference": candidate.draft_reference}
            )
            self.config.package_offers[offer_reference] = offer_row
        return {
            "draft": self._draft_payload(candidate),
            "publish_blockers": self._publish_blockers(candidate),
        }

    @tool
    def discard_package_offer_draft(self, offer_reference: str) -> dict:
        """Drops an unsent or mistaken offer draft without consuming a version number.

        Published, superseded and withdrawn versions and every issued acceptance are untouched.

        Args:
            offer_reference: Offer whose open draft is discarded; from `list_package_offers`.

        Returns:
            dict: `discarded_draft` summary with its draft reference, title and price, the
            `offer_reference` and the cleared `open_draft_reference`.
        """
        offer = self.config.package_offers.get(offer_reference)
        if offer is None:
            return _error(
                "offer_not_found",
                "No package offer with that reference is held by this desk.",
                "offer_reference",
            )
        draft = self._draft_of(offer_reference)
        if draft is None:
            return _error(
                "draft_missing",
                "This offer has no open draft to discard.",
                "offer_reference",
            )
        summary = {
            "draft_reference": draft.draft_reference,
            "offer_reference": offer_reference,
            "title": draft.title,
            "price_per_head_usd": draft.price_per_head_usd,
        }
        self.config.package_offer_versions.pop(draft.draft_reference, None)
        self.config.package_offers[offer_reference] = offer.model_copy(
            update={"open_draft_reference": None}
        )
        return {
            "discarded_draft": summary,
            "offer_reference": offer_reference,
            "open_draft_reference": None,
        }

    @tool
    def publish_package_offer_version(self, offer_reference: str) -> dict:
        """Freezes the open draft as the next numbered, menu-bound package version.

        The version becomes current and supersedes the prior current version. Every
        precondition is checked before anything is written: a complete draft, positive price,
        headcount bounds, complete voucher terms whose validity equals the service date and
        whose cutoff falls strictly before the seating instant, a service date not in the past,
        and a pinned menu version recorded here with standing `published`.

        Args:
            offer_reference: Offer whose open draft is published; from `list_package_offers`.

        Returns:
            dict: `version`, the frozen published record, and `offer_current_version_number`.
        """
        offer = self.config.package_offers.get(offer_reference)
        if offer is None:
            return _error(
                "offer_not_found",
                "No package offer with that reference is held by this desk.",
                "offer_reference",
            )
        draft = self._draft_of(offer_reference)
        if draft is None:
            return _error(
                "draft_missing",
                "This offer has no open draft to publish.",
                "offer_reference",
            )
        if not draft.title:
            return _error(
                "invalid_voucher_terms",
                "The draft needs a title before it can be published.",
                "title",
            )
        if draft.service_date is None:
            return _error(
                "invalid_service_date",
                "The draft needs a service date before it can be published.",
                "service_date",
            )
        if draft.arrival_time_local is None or draft.seating_time_local is None:
            return _error(
                "invalid_voucher_terms",
                "The draft needs an arrival and a seating time before it can be published.",
                "seating_time_local",
            )
        if draft.price_per_head_usd is None or draft.price_per_head_usd <= 0:
            return _error(
                "invalid_price",
                "The draft needs a positive price_per_head_usd before it can be published.",
                "price_per_head_usd",
            )
        if draft.minimum_headcount is None or draft.minimum_headcount < HEADCOUNT_FLOOR:
            return _error(
                "invalid_headcount",
                "The draft needs a minimum_headcount of at least 1 before it can be published.",
                "minimum_headcount",
            )
        if (
            draft.maximum_headcount is not None
            and draft.maximum_headcount < draft.minimum_headcount
        ):
            return _error(
                "invalid_headcount_bounds",
                "maximum_headcount must be at least minimum_headcount.",
                "maximum_headcount",
            )
        if draft.voucher_valid_on is None or draft.voucher_cancellable_until_local is None:
            return _error(
                "invalid_voucher_terms",
                "The draft needs complete voucher terms: a validity date and a cancellation cutoff.",
                "voucher_cancellable_until_local",
            )
        if draft.voucher_valid_on != draft.service_date:
            return _error(
                "invalid_voucher_terms",
                "voucher_valid_on must equal the service date for this one-date package.",
                "voucher_valid_on",
            )
        seating = datetime.combine(
            _parse_date_exact(draft.service_date),
            datetime.strptime(draft.seating_time_local, "%H:%M").time(),
            tzinfo=LOCAL_OFFSET,
        )
        cutoff = _parse_instant(draft.voucher_cancellable_until_local)
        if cutoff is None or cutoff >= seating.astimezone(timezone.utc):
            return _error(
                "invalid_voucher_terms",
                "voucher_cancellable_until_local must be strictly before the seating instant of the "
                "service date.",
                "voucher_cancellable_until_local",
            )
        if draft.voucher_transferable and (draft.voucher_transfer_limit or 0) < 1:
            return _error(
                "invalid_voucher_terms",
                "A transferable voucher needs a transfer limit of at least 1.",
                "voucher_transfer_limit",
            )
        if not draft.voucher_transferable and (draft.voucher_transfer_limit or 0) != 0:
            return _error(
                "invalid_voucher_terms",
                "A non-transferable voucher needs a transfer limit of 0.",
                "voucher_transfer_limit",
            )
        if _parse_date_exact(draft.service_date) < self._local_date():
            return _error(
                "invalid_service_date",
                "The service date is in the past and cannot be published as an offer.",
                "service_date",
            )
        menu = self._find_menu(draft.menu_reference, draft.menu_version_number)
        if menu is None:
            return _error(
                "menu_version_not_recorded",
                "The pinned menu version is not recorded in the menu mirror, so the package cannot "
                "be published against it.",
                "menu_version_number",
            )
        if menu.standing != "published":
            return _error(
                "invalid_standing",
                "The pinned menu version is not standing as published, so the package cannot be "
                "published against it.",
                "menu_version_number",
            )

        version_number = self._next_version_number(offer_reference)
        previous_number = offer.current_version_number
        frozen = draft.model_copy(
            update={
                "version_number": version_number,
                "draft_reference": None,
                "status": "published",
                "is_current": True,
                "published_at": self._now_iso(),
                "supersedes_version_number": previous_number,
                "superseded_by_version_number": None,
                "withdrawn_at": None,
                "withdrawal_reason_code": None,
            }
        )
        new_rows = dict(self.config.package_offer_versions)
        new_rows.pop(draft.draft_reference, None)
        new_rows[self._version_key(offer_reference, version_number)] = frozen
        if previous_number is not None:
            previous = self._find_version(offer_reference, previous_number)
            if previous is not None:
                new_rows[self._version_key(offer_reference, previous_number)] = previous.model_copy(
                    update={
                        "status": "superseded",
                        "is_current": False,
                        "superseded_by_version_number": version_number,
                    }
                )
        self.config.package_offer_versions = new_rows
        self.config.package_offers[offer_reference] = offer.model_copy(
            update={
                "current_version_number": version_number,
                "open_draft_reference": None,
            }
        )
        return {
            "version": self._version_payload(frozen),
            "offer_current_version_number": version_number,
        }

    @tool
    def withdraw_package_offer_version(
        self, offer_reference: str, version_number: int, withdrawal_reason_code: str
    ) -> dict:
        """Withdraws the current published package version, keeping it readable.

        Only the offer's current published version can be withdrawn; a superseded or already
        withdrawn version is refused. No older version is revived, new acceptances are refused,
        and acceptances already issued keep their snapshotted terms.

        Args:
            offer_reference: Offer owning the version; from `list_package_offers`.
            version_number: Published current version to withdraw.
            withdrawal_reason_code: One of `wrong_price`, `wrong_menu_base`, `wrong_terms`,
                `offer_no_longer_available`.

        Returns:
            dict: `version`, the withdrawn record, and the cleared `offer_current_version_number`.
        """
        offer = self.config.package_offers.get(offer_reference)
        if offer is None:
            return _error(
                "offer_not_found",
                "No package offer with that reference is held by this desk.",
                "offer_reference",
            )
        if withdrawal_reason_code not in WITHDRAWAL_REASON_CODES:
            return _error(
                "invalid_standing",
                "withdrawal_reason_code must be one of wrong_price, wrong_menu_base, wrong_terms, "
                "offer_no_longer_available.",
                "withdrawal_reason_code",
            )
        if not _is_int(version_number):
            return _error(
                "version_not_found",
                "version_number must be an integer version number.",
                "version_number",
            )
        row = self._find_version(offer_reference, version_number)
        if row is None:
            return _error(
                "version_not_found",
                "This offer has no version with that number.",
                "version_number",
            )
        if row.status != "published" or not row.is_current:
            return _error(
                "version_not_current",
                "Only the current published version can be withdrawn.",
                "version_number",
            )
        withdrawn = row.model_copy(
            update={
                "status": "withdrawn",
                "is_current": False,
                "withdrawn_at": self._now_iso(),
                "withdrawal_reason_code": withdrawal_reason_code,
            }
        )
        self.config.package_offer_versions[
            self._version_key(offer_reference, version_number)
        ] = withdrawn
        self.config.package_offers[offer_reference] = offer.model_copy(
            update={"current_version_number": None}
        )
        return {
            "version": self._version_payload(withdrawn),
            "offer_current_version_number": None,
        }

    # -- public tools: acceptances -------------------------------------------

    @tool
    def accept_package(
        self,
        offer_reference: str,
        version_number: int,
        dinner_case_reference: str,
        case_window_start_local: str,
        case_window_end_local: str,
        headcount: int,
        reservation_reference: str,
    ) -> dict:
        """Issues the immutable package acceptance for one dinner case.

        The acceptance fixes the headcount, the per-head and total USD and the voucher terms,
        and seats one recorded TableBook reservation; it never re-prices silently. It is issued
        only when the version is the offer's current published version, its pinned menu version
        is still standing as published, the headcount is within bounds, the window falls on the
        offered service date, the reservation is confirmed and fixes exactly that date, seating
        time and headcount, and the dinner case holds no other accepted package. A refusal mints
        nothing.

        Args:
            offer_reference: Package offer being accepted; from `list_package_offers`.
            version_number: Current published version whose terms are snapshotted.
            dinner_case_reference: Opaque SupperDesk dinner-case identifier; stored, never
                interpreted.
            case_window_start_local: Local ISO 8601 window start with offset, e.g.
                `2026-07-24T18:45:00-04:00`.
            case_window_end_local: Local ISO 8601 window end with offset, e.g.
                `2026-07-24T21:30:00-04:00`.
            headcount: Party size being fixed, an integer of at least 1.
            reservation_reference: Recorded TableBook reservation the package seats; from
                `list_reservation_references`.

        Returns:
            dict: `acceptance` with `acceptance_reference`, `status` accepted, headcount, price
            per head, `total_usd`, the voucher-terms snapshot and the reservation facts.
        """
        offer = self.config.package_offers.get(offer_reference)
        if offer is None:
            return _error(
                "offer_not_found",
                "No package offer with that reference is held by this desk.",
                "offer_reference",
            )
        if not _is_int(version_number):
            return _error(
                "version_not_found",
                "version_number must be an integer version number.",
                "version_number",
            )
        version = self._find_version(offer_reference, version_number)
        if version is None:
            return _error(
                "version_not_found",
                "This offer has no version with that number.",
                "version_number",
            )
        if version.status != "published" or not version.is_current:
            return _error(
                "version_not_current",
                "Only the offer's current published version can be accepted.",
                "version_number",
            )
        if not isinstance(dinner_case_reference, str) or not dinner_case_reference.strip():
            return _error(
                "active_acceptance_exists",
                "dinner_case_reference must be the SupperDesk dinner-case identifier.",
                "dinner_case_reference",
            )
        if not _is_int(headcount) or headcount < HEADCOUNT_FLOOR:
            return _error(
                "invalid_headcount",
                "headcount must be an integer of at least 1.",
                "headcount",
            )
        if not isinstance(reservation_reference, str) or not reservation_reference.strip():
            return _error(
                "reservation_required",
                "A package can only be accepted for a party with a recorded, confirmed TableBook "
                "reservation; record the reservation reference first.",
                "reservation_reference",
            )
        checked, error = self._acceptance_checks(
            version,
            dinner_case_reference,
            case_window_start_local,
            case_window_end_local,
            headcount,
            reservation_reference,
        )
        if error is not None:
            return error
        acceptance = self._build_acceptance(
            version,
            dinner_case_reference,
            case_window_start_local,
            case_window_end_local,
            headcount,
            checked["reservation"],
            None,
            None,
        )
        self.config.package_acceptances[acceptance.acceptance_reference] = acceptance
        return {"acceptance": self._acceptance_payload(acceptance)}

    @tool
    def supersede_acceptance(
        self,
        acceptance_reference: str,
        supersession_reason: str,
        version_number: Optional[int] = None,
        dinner_case_reference: Optional[str] = None,
        case_window_start_local: Optional[str] = None,
        case_window_end_local: Optional[str] = None,
        headcount: Optional[int] = None,
        reservation_reference: Optional[str] = None,
    ) -> dict:
        """Replaces an issued acceptance, naming the earlier record it supersedes.

        Used when the headcount, reservation, case window, case reference or price base must
        change. The replacement re-checks every acceptance precondition against the named
        version (by default the original's, or the offer's newer current version after a
        withdrawal or re-price), takes a fresh snapshot of price and terms, and sets the
        original to `superseded` so its voucher stops standing while it stays readable.

        Args:
            acceptance_reference: Existing acceptance being replaced; from `list_acceptances`.
            supersession_reason: Why the replacement is issued, e.g. `corrected_headcount`.
            version_number: Package version to price the replacement against; omit to reuse the
                original's version.
            dinner_case_reference: Corrected dinner-case identifier; omit to keep the original.
            case_window_start_local: Corrected local ISO 8601 window start; omit to keep.
            case_window_end_local: Corrected local ISO 8601 window end; omit to keep.
            headcount: Corrected party size, an integer of at least 1; omit to keep.
            reservation_reference: Recorded reservation seating the corrected party; omit to keep.

        Returns:
            dict: `replacement`, the new accepted record, and `superseded`, the original's
            reference, status and replacement link.
        """
        original = self.config.package_acceptances.get(acceptance_reference)
        if original is None:
            return _error(
                "acceptance_not_found",
                "No package acceptance with that reference is held by this desk.",
                "acceptance_reference",
            )
        if original.status != "accepted":
            return _error(
                "acceptance_not_superseded",
                "Only an accepted package can be superseded; this acceptance is already terminal.",
                "acceptance_reference",
            )
        if not isinstance(supersession_reason, str) or not supersession_reason.strip():
            return _error(
                "acceptance_not_superseded",
                "supersession_reason must state why the replacement is issued.",
                "supersession_reason",
            )
        target_version_number = (
            original.version_number if version_number is None else version_number
        )
        if not _is_int(target_version_number):
            return _error(
                "version_not_found",
                "version_number must be an integer version number.",
                "version_number",
            )
        version = self._find_version(original.offer_reference, target_version_number)
        if version is None:
            return _error(
                "version_not_found",
                "This offer has no version with that number.",
                "version_number",
            )
        if version.status != "published" or not version.is_current:
            return _error(
                "version_not_current",
                "The replacement must be priced against the offer's current published version.",
                "version_number",
            )
        new_case = (
            original.dinner_case_reference
            if dinner_case_reference is None
            else dinner_case_reference
        )
        new_start = (
            original.case_window_start_local
            if case_window_start_local is None
            else case_window_start_local
        )
        new_end = (
            original.case_window_end_local
            if case_window_end_local is None
            else case_window_end_local
        )
        new_headcount = original.headcount if headcount is None else headcount
        new_reservation = (
            original.reservation_reference
            if reservation_reference is None
            else reservation_reference
        )
        if not isinstance(new_case, str) or not new_case.strip():
            return _error(
                "active_acceptance_exists",
                "dinner_case_reference must be the SupperDesk dinner-case identifier.",
                "dinner_case_reference",
            )
        if not _is_int(new_headcount) or new_headcount < HEADCOUNT_FLOOR:
            return _error(
                "invalid_headcount",
                "headcount must be an integer of at least 1.",
                "headcount",
            )
        if not isinstance(new_reservation, str) or not new_reservation.strip():
            return _error(
                "reservation_required",
                "A package can only be accepted for a party with a recorded, confirmed TableBook "
                "reservation; record the reservation reference first.",
                "reservation_reference",
            )
        checked, error = self._acceptance_checks(
            version,
            new_case,
            new_start,
            new_end,
            new_headcount,
            new_reservation,
            excluding_acceptance_reference=acceptance_reference,
        )
        if error is not None:
            return error
        replacement = self._build_acceptance(
            version,
            new_case,
            new_start,
            new_end,
            new_headcount,
            checked["reservation"],
            acceptance_reference,
            supersession_reason,
        )
        self.config.package_acceptances[replacement.acceptance_reference] = replacement
        self.config.package_acceptances[acceptance_reference] = original.model_copy(
            update={
                "status": "superseded",
                "superseded_by_acceptance_reference": replacement.acceptance_reference,
            }
        )
        return {
            "replacement": self._acceptance_payload(replacement),
            "superseded": {
                "acceptance_reference": original.acceptance_reference,
                "status": "superseded",
                "superseded_by_acceptance_reference": replacement.acceptance_reference,
            },
        }

    @tool
    def cancel_acceptance(self, acceptance_reference: str, cancellation_reason: str) -> dict:
        """Records the venue's cancellation of a contracted package before the cutoff.

        Cancellation is permitted strictly before the acceptance's snapshotted voucher
        cancellation cutoff in America/New_York; at or after that local instant it is refused
        and the acceptance keeps standing. The snapshotted price, total and terms stay intact and
        the dinner case is released for a fresh acceptance.

        Args:
            acceptance_reference: Acceptance to cancel; from `list_acceptances`.
            cancellation_reason: Venue's stated reason, stored on the acceptance.

        Returns:
            dict: `acceptance` with `status` cancelled, `cancelled_at`, `cancellation_reason`,
            headcount, `total_usd` and the cancellation cutoff.
        """
        row = self.config.package_acceptances.get(acceptance_reference)
        if row is None:
            return _error(
                "acceptance_not_found",
                "No package acceptance with that reference is held by this desk.",
                "acceptance_reference",
            )
        if row.status != "accepted":
            return _error(
                "acceptance_not_cancellable",
                "Only an accepted package can be cancelled; this acceptance is already terminal.",
                "acceptance_reference",
            )
        if not isinstance(cancellation_reason, str) or not cancellation_reason.strip():
            return _error(
                "acceptance_not_cancellable",
                "cancellation_reason must state why the venue is cancelling.",
                "cancellation_reason",
            )
        if not self._cancellation_open(row):
            return _error(
                "cancellation_deadline_passed",
                "The package cancellation cutoff has passed; the acceptance keeps standing.",
                "acceptance_reference",
            )
        cancelled = row.model_copy(
            update={
                "status": "cancelled",
                "cancelled_at": self._now_iso(),
                "cancellation_reason": cancellation_reason,
            }
        )
        self.config.package_acceptances[acceptance_reference] = cancelled
        return {
            "acceptance": {
                "acceptance_reference": cancelled.acceptance_reference,
                "status": cancelled.status,
                "headcount": cancelled.headcount,
                "price_per_head_usd": cancelled.price_per_head_usd,
                "total_usd": cancelled.total_usd,
                "voucher_cancellable_until_local": cancelled.voucher_cancellable_until_local,
                "cancelled_at": cancelled.cancelled_at,
                "cancellation_reason": cancelled.cancellation_reason,
                "reservation_reference": cancelled.reservation_reference,
            }
        }

    @tool
    def void_acceptance(self, acceptance_reference: str, void_reason: str) -> dict:
        """Retires an acceptance recorded in error without erasing it.

        Only an accepted package can be voided; cancelled, superseded and void records are
        terminal. The record stays readable with all snapshotted facts, and the dinner case is
        released so a correct acceptance can be issued.

        Args:
            acceptance_reference: Acceptance to retire; from `list_acceptances`.
            void_reason: Why the acceptance never contracted, e.g. `recorded_against_wrong_case`.

        Returns:
            dict: `acceptance` with `status` void, `voided_at`, `void_reason`, its dinner case,
            headcount and `total_usd`.
        """
        row = self.config.package_acceptances.get(acceptance_reference)
        if row is None:
            return _error(
                "acceptance_not_found",
                "No package acceptance with that reference is held by this desk.",
                "acceptance_reference",
            )
        if row.status != "accepted":
            return _error(
                "acceptance_not_voidable",
                "Only an accepted package can be voided; this acceptance is already terminal.",
                "acceptance_reference",
            )
        if not isinstance(void_reason, str) or not void_reason.strip():
            return _error(
                "acceptance_not_voidable",
                "void_reason must state why the acceptance never contracted.",
                "void_reason",
            )
        voided = row.model_copy(
            update={
                "status": "void",
                "voided_at": self._now_iso(),
                "void_reason": void_reason,
            }
        )
        self.config.package_acceptances[acceptance_reference] = voided
        return {
            "acceptance": {
                "acceptance_reference": voided.acceptance_reference,
                "status": voided.status,
                "dinner_case_reference": voided.dinner_case_reference,
                "headcount": voided.headcount,
                "total_usd": voided.total_usd,
                "voided_at": voided.voided_at,
                "void_reason": voided.void_reason,
            }
        }

    @tool
    def get_acceptance(self, acceptance_reference: str) -> dict:
        """Reads one acceptance with the standing the coordinator copies onto SupperDesk.

        Derived fields are computed at read time and never persisted, so a released seat or a
        withdrawn menu version is visible without rewriting the stored acceptance. Cancelled,
        superseded and void records stay readable with their reasons.

        Args:
            acceptance_reference: Acceptance to read; from `list_acceptances` or `accept_package`.

        Returns:
            dict: `acceptance` with status, headcount, per-head and `total_usd`, voucher terms as
            issued, the reservation it seats, and `derived` standing flags.
        """
        row = self.config.package_acceptances.get(acceptance_reference)
        if row is None:
            return _error(
                "acceptance_not_found",
                "No package acceptance with that reference is held by this desk.",
                "acceptance_reference",
            )
        return {
            "acceptance": self._acceptance_payload(row),
            "derived": {
                "seating_standing": self._seating_standing(row),
                "pinned_menu_standing": self._pinned_menu_standing(row),
                "cancellation_open": self._cancellation_open(row),
                "cancellation_deadline_local": row.voucher_cancellable_until_local,
            },
        }

    @tool
    def list_acceptances(
        self,
        dinner_case_reference: Optional[str] = None,
        offer_reference: Optional[str] = None,
        status: Optional[str] = None,
        include_standing: Optional[bool] = False,
    ) -> dict:
        """Lists package acceptances by dinner case, offer or status.

        Discovery of the live package for a case, the record to supersede, and the terminal
        history for the same party. Filters combine conjunctively; no filter lists everything.

        Args:
            dinner_case_reference: Optional filter to one SupperDesk dinner case.
            offer_reference: Optional filter to one package offer.
            status: Optional filter: `accepted`, `cancelled`, `superseded` or `void`.
            include_standing: When true, adds `seating_standing`, `pinned_menu_standing` and
                `cancellation_open` to each row; defaults to false.

        Returns:
            dict: `acceptances` ordered by `accepted_at` ascending, each with identity, status,
            headcount, per-head and `total_usd`, reservation and links, plus `total_count`.
        """
        if status is not None and status not in ACCEPTANCE_STATUSES:
            return _error(
                "acceptance_not_found",
                "status must be accepted, cancelled, superseded or void.",
                "status",
            )
        if include_standing is not None and not isinstance(include_standing, bool):
            return _error(
                "acceptance_not_found",
                "include_standing must be a boolean.",
                "include_standing",
            )
        rows = sorted(
            self.config.package_acceptances.values(),
            key=lambda r: (r.accepted_at, r.acceptance_reference),
        )
        out = []
        for row in rows:
            if dinner_case_reference is not None and row.dinner_case_reference != dinner_case_reference:
                continue
            if offer_reference is not None and row.offer_reference != offer_reference:
                continue
            if status is not None and row.status != status:
                continue
            payload = self._acceptance_row(row)
            if include_standing:
                payload["seating_standing"] = self._seating_standing(row)
                payload["pinned_menu_standing"] = self._pinned_menu_standing(row)
                payload["cancellation_open"] = self._cancellation_open(row)
            out.append(payload)
        return {"acceptances": out, "total_count": len(out)}


# ---------------------------------------------------------------------------
# Authoring validation and time advance hooks
# ---------------------------------------------------------------------------


def _frozen_fields() -> List[str]:
    return [
        "version_number",
        "title",
        "service_date",
        "arrival_time_local",
        "seating_time_local",
        "menu_reference",
        "menu_version_number",
        "price_per_head_usd",
        "minimum_headcount",
        "maximum_headcount",
        "service_included",
        "gratuity_included",
        "tax_included",
        "voucher_valid_on",
        "voucher_transferable",
        "voucher_transfer_limit",
        "voucher_cancellable_until_local",
        "published_at",
    ]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate the domain invariants Seed and Advance could break."""
    offers = after.get("package_offers") or {}
    versions = after.get("package_offer_versions") or {}
    acceptances = after.get("package_acceptances") or {}
    reservations = after.get("reservation_references") or {}
    menus = after.get("menu_version_references") or {}
    before_versions = before.get("package_offer_versions") or {}

    for key, version in versions.items():
        offer_reference = version.get("offer_reference")
        if offer_reference not in offers:
            raise ValueError(
                "package_offer_versions[%s].offer_reference names %r, but no package offer with that "
                "reference exists; use one of %s."
                % (key, offer_reference, sorted(offers))
            )
        status = version.get("status")
        if status in ("published", "superseded", "withdrawn") and version.get("version_number") is None:
            raise ValueError(
                "package_offer_versions[%s].version_number is null, but a %s version must carry its "
                "published number." % (key, status)
            )
        if status == "draft" and version.get("version_number") is not None:
            raise ValueError(
                "package_offer_versions[%s].version_number is %r, but a draft must not consume a "
                "version number." % (key, version.get("version_number"))
            )
        menu_key = "%s#%s" % (version.get("menu_reference"), version.get("menu_version_number"))
        if status in ("published", "superseded", "withdrawn") and menu_key not in menus:
            raise ValueError(
                "package_offer_versions[%s].menu_reference/menu_version_number (%s) is not recorded in "
                "menu_version_references; record the menu version first."
                % (key, menu_key)
            )
        previous = before_versions.get(key)
        if previous is not None and previous.get("status") in (
            "published",
            "superseded",
            "withdrawn",
        ):
            for field_name in _frozen_fields():
                if previous.get(field_name) != version.get(field_name):
                    raise ValueError(
                        "package_offer_versions[%s].%s was %r and is now %r, but a published version is "
                        "immutable; stage a new draft and publish the next version instead."
                        % (key, field_name, previous.get(field_name), version.get(field_name))
                    )

    for key, offer in offers.items():
        current = offer.get("current_version_number")
        if current is not None:
            match = [
                row
                for row in versions.values()
                if row.get("offer_reference") == key and row.get("version_number") == current
            ]
            if not match:
                raise ValueError(
                    "package_offers[%s].current_version_number is %r, but no version of that offer "
                    "carries that number; publish the version first." % (key, current)
                )
            if match[0].get("status") != "published":
                raise ValueError(
                    "package_offers[%s].current_version_number points at version %r whose status is %r; "
                    "the current version must be published."
                    % (key, current, match[0].get("status"))
                )
        draft = offer.get("open_draft_reference")
        if draft is not None and draft not in versions:
            raise ValueError(
                "package_offers[%s].open_draft_reference names %r, but no such draft row exists; use "
                "update_package_offer_draft to stage one." % (key, draft)
            )

    for key, acceptance in acceptances.items():
        offer_reference = acceptance.get("offer_reference")
        version_number = acceptance.get("version_number")
        match = [
            row
            for row in versions.values()
            if row.get("offer_reference") == offer_reference
            and row.get("version_number") == version_number
        ]
        if not match:
            raise ValueError(
                "package_acceptances[%s] names offer %r version %r, but that published version does "
                "not exist; an acceptance must snapshot a real version."
                % (key, offer_reference, version_number)
            )
        reservation_reference = acceptance.get("reservation_reference")
        if reservation_reference not in reservations:
            raise ValueError(
                "package_acceptances[%s].reservation_reference names %r, but no such reservation "
                "mirror exists; record the TableBook reservation first."
                % (key, reservation_reference)
            )
        headcount = acceptance.get("headcount")
        per_head = acceptance.get("price_per_head_usd")
        total = acceptance.get("total_usd")
        if not _is_int(headcount) or headcount < HEADCOUNT_FLOOR:
            raise ValueError(
                "package_acceptances[%s].headcount is %r; it must be an integer of at least 1."
                % (key, headcount)
            )
        expected = _usd(Decimal(str(per_head)) * Decimal(headcount))
        if total is None or abs(Decimal(str(total)) - Decimal(str(expected))) > Decimal("0.001"):
            raise ValueError(
                "package_acceptances[%s].total_usd is %r, but price_per_head_usd %r times headcount %r "
                "is %r." % (key, total, per_head, headcount, expected)
            )
        if acceptance.get("service_date") != match[0].get("service_date"):
            raise ValueError(
                "package_acceptances[%s].service_date is %r, but version %r serves on %r."
                % (key, acceptance.get("service_date"), version_number, match[0].get("service_date"))
            )


def advance(state: dict, new_time: str) -> dict:
    """Advance the desk clock; no time-driven package effect is applied early."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


TOOL_CLASS = PackageDesk

